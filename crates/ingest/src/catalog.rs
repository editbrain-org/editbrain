//! The catalog: a SQLite file holding the ingest job queue and every validated media
//! file with its frame index. Jobs survive a crash; finished jobs are never redone.

use text::tx;
use std::collections::HashSet;
use std::path::{Path, PathBuf};
use std::collections::HashMap;
use std::sync::{Mutex, OnceLock};
use std::time::{Duration, Instant};

use anyhow::{Context, Result};
use rusqlite::{Connection, OptionalExtension, params};

use crate::locations;

pub struct Catalog {
    pub conn: Connection,
    /// The library's folder, which paths kept inside it are relative to.
    pub library: PathBuf,
}

/// A missing file found again in the media locations: the catalog now keeps it there.
#[derive(Clone, Debug)]
pub struct Relink {
    pub library: String,
    pub media: i64,
    pub was: String,
    pub now: PathBuf,
}

/// Relinks made since the engine last asked, and the files searched for in vain (not
/// searched again until the locations change).
static RELINKED: Mutex<Vec<Relink>> = Mutex::new(Vec::new());
static NOT_FOUND: Mutex<Option<HashSet<(String, i64)>>> = Mutex::new(None);

/// The relinks made since the last call.
pub fn take_relinks() -> Vec<Relink> {
    std::mem::take(&mut *RELINKED.lock().unwrap())
}

/// Search again for files not found before (the media locations changed).
pub fn forget_not_found() {
    locations::forget_searches();
    *NOT_FOUND.lock().unwrap() = None;
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum JobState {
    Queued,
    Running,
    Done,
    Rejected,
    Failed,
}

impl JobState {
    pub fn as_str(self) -> &'static str {
        match self {
            JobState::Queued => "queued",
            JobState::Running => "running",
            JobState::Done => "done",
            JobState::Rejected => "rejected",
            JobState::Failed => "failed",
        }
    }
}

#[derive(Debug)]
pub struct Job {
    pub id: i64,
    pub source: PathBuf,
    /// Ingested again: the media it replaces, keeping its id (clips go on pointing at it).
    pub replaces: Option<i64>,
    /// A file that could be used where it is, is copied into the library as it is instead.
    pub copy: bool,
}

/// A library's catalog, by the name of its file in the library's folder.
pub const CATALOG_FILE: &str = "catalog.db";

/// A library's value saying its folder is a copy of it: the same library as its home, by
/// the same id and the same media ids, made to take a project elsewhere (whole files, or
/// pieces of them). A library can so be in two places at once; where both are, the home
/// is the one used, the copy when the home is away, and the copy's file for one the
/// home lacks.
pub const COPY: &str = "copy";

/// A cataloged file's location, picture format and frame index.
#[derive(Clone, Debug)]
pub struct Indexed {
    pub id: i64,
    pub path: PathBuf,
    pub width: u32,
    pub height: u32,
    pub pix_fmt: String,
    /// The codec its picture is in (from its profile: DNx, or ProRes cut where it is).
    pub codec: decode::PictureCodec,
    pub rate: (i64, i64),
    /// H.273 color primaries, transfer characteristics and matrix coefficients.
    pub color: (u8, u8, u8),
    /// What made it, as its original said (empty for media cataloged before).
    pub camera: crate::camera::Camera,
    pub offsets: Vec<u64>,
    pub sizes: Vec<u32>,
    /// Its alpha element, for a shot with its own transparency.
    pub alpha: Option<AlphaIndex>,
    /// A still: its one frame shows for as long as it is cut in.
    pub still: bool,
    /// Its file is a piece of the whole (a copy holding only what is used): the whole's
    /// frame and 48 kHz sample its first are. `offsets` and `sizes` are then the whole's
    /// length, a frame the piece doesn't hold having size 0.
    pub piece: Option<(i64, i64)>,
    /// What its pictures are, wherever its file is and whether whole or a piece: its
    /// source's hash and how it was made into media. "" if the catalog has no hash.
    pub ident: String,
}

impl Indexed {
    /// The index of the file itself: a piece's own frames, without the whole's around them.
    pub fn held(&self) -> (&[u64], &[u32]) {
        match self.piece {
            Some((first, _)) => {
                let a = (first.max(0) as usize).min(self.offsets.len());
                let b = self.sizes.iter().rposition(|s| *s != 0).map_or(a, |i| i + 1).max(a);
                (&self.offsets[a..b], &self.sizes[a..b])
            }
            None => (&self.offsets, &self.sizes),
        }
    }
}

/// A picture's alpha element: its transparency as a lossless gray file (FFV1) beside the
/// picture's own, frame for frame, as `media::frame::PixelFormat::alpha_ffmpeg` says.
#[derive(Clone, Debug, PartialEq)]
pub struct AlphaIndex {
    /// Where it is: beside the picture (the catalog keeps only its name).
    pub path: PathBuf,
    pub pix_fmt: String,
    pub offsets: Vec<u64>,
    pub sizes: Vec<u32>,
    /// Its codec configuration (FFV1's), which its decoder needs.
    pub extradata: Vec<u8>,
}

/// The name an alpha element of the picture at `path` has: beside it.
pub fn alpha_beside(path: &Path, name: &str) -> PathBuf {
    path.with_file_name(name)
}

/// What a bin shows of a cataloged file, without its frame index.
#[derive(Clone, Debug)]
pub struct Summary {
    pub width: u32,
    pub height: u32,
    pub rate: (i64, i64),
    /// 0 for sound only.
    pub frames: i64,
    pub timecode: String,
    pub reel: Option<String>,
    pub audio_tracks: u32,
    pub created: String,
    /// The file is where the catalog says (found again in the media locations or not).
    pub online: bool,
    /// It has an alpha element (its own transparency).
    pub alpha: bool,
    /// A still: its one frame shows for as long as it is cut in.
    pub still: bool,
    /// Each sound track's length in samples, once it has been measured (None: not yet;
    /// the file is opened for it, and it is kept here).
    pub samples: Option<Vec<i64>>,
}

/// A job as `status` lists it.
pub struct JobRow {
    pub id: i64,
    pub state: String,
    pub source: String,
    pub note: Option<String>,
    pub seconds: Option<f64>,
    pub media: Option<i64>,
}

/// One validated file, as stored in the catalog.
pub struct MediaRecord {
    pub path: PathBuf,
    pub source: PathBuf,
    pub source_hash: String,
    pub in_place: bool,
    pub width: u32,
    pub height: u32,
    pub pix_fmt: String,
    pub profile: String,
    pub rate: (i64, i64),
    pub frames: i64,
    pub timecode: String,
    pub drop_frame: bool,
    pub reel: Option<String>,
    pub color: (u8, u8, u8),
    pub audio_tracks: u32,
    pub conformed_from: Option<String>,
    pub deinterlaced: bool,
    pub offsets: Vec<u64>,
    pub sizes: Vec<u32>,
    /// Where the file starts, in 48 kHz samples since midnight, when known to the sample
    /// (a sound recorder's time reference); else its start timecode says.
    pub start_sample: Option<i64>,
    /// Each sound track's channel role and name.
    pub channels: Vec<crate::channels::Channel>,
    /// What made it, as its original said.
    pub camera: crate::camera::Camera,
    /// Its alpha element, beside `path`.
    pub alpha: Option<AlphaIndex>,
    /// A still picture, one frame.
    pub still: bool,
    /// Each sound track's length in samples, when known as it is ingested.
    pub samples: Option<Vec<i64>>,
}

/// A media file as deleting it needs (Catalog::file).
pub struct MediaFile {
    pub path: PathBuf,
    /// Its alpha element, if it has one: deleted with it.
    pub alpha: Option<PathBuf>,
    /// The original itself, indexed where it was: never deleted from the engine.
    pub in_place: bool,
    pub source: PathBuf,
}

/// Where a media file starts in the day.
#[derive(Clone, Debug, PartialEq)]
pub enum Start {
    /// Start timecode, its rate and whether it counts drop-frame.
    Timecode(String, (i64, i64), bool),
    /// 48 kHz samples since midnight.
    Samples(i64),
}

const SCHEMA: &str = "
CREATE TABLE IF NOT EXISTS jobs (
    id        INTEGER PRIMARY KEY,
    source    TEXT NOT NULL UNIQUE,
    state     TEXT NOT NULL,
    plan      TEXT,
    note      TEXT,
    media_id  INTEGER REFERENCES media(id),
    attempts  INTEGER NOT NULL DEFAULT 0,
    seconds   REAL,
    updated   TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS media (
    id             INTEGER PRIMARY KEY,
    path           TEXT NOT NULL UNIQUE,
    source         TEXT NOT NULL,
    source_hash    TEXT NOT NULL,
    in_place       INTEGER NOT NULL,
    width          INTEGER NOT NULL,
    height         INTEGER NOT NULL,
    pix_fmt        TEXT NOT NULL,
    profile        TEXT NOT NULL,
    rate_num       INTEGER NOT NULL,
    rate_den       INTEGER NOT NULL,
    frames         INTEGER NOT NULL,
    timecode       TEXT NOT NULL,
    drop_frame     INTEGER NOT NULL,
    reel           TEXT,
    primaries      INTEGER NOT NULL,
    transfer       INTEGER NOT NULL,
    matrix         INTEGER NOT NULL,
    audio_tracks   INTEGER NOT NULL,
    conformed_from TEXT,
    deinterlaced   INTEGER NOT NULL,
    frame_offsets  BLOB NOT NULL,  -- u64 little-endian per frame
    frame_sizes    BLOB NOT NULL,  -- u32 little-endian per frame
    created        TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS library (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
";

/// A catalog's media path that is a whole path, as this system writes one: from `/`, and on
/// Windows also from a drive (`Z:\` or `Z:/`) or a share (`\\host\share`).
#[cfg(not(windows))]
const ABSOLUTE: &str = "path LIKE '/%'";
#[cfg(windows)]
const ABSOLUTE: &str = r"(path LIKE '/%' OR path GLOB '[A-Za-z]:[\/]*' OR path LIKE '\\%')";

impl Catalog {
    pub fn open(library: &Path) -> Result<Catalog> {
        Self::open_how(library, true)
    }

    /// The catalog of a library that is there: nothing is made where there is none (a
    /// library moved or deleted while work on it was still waking is not made again,
    /// empty, where it was).
    pub fn open_existing(library: &Path) -> Result<Catalog> {
        Self::open_how(library, false)
    }

    fn open_how(library: &Path, make: bool) -> Result<Catalog> {
        if make {
            std::fs::create_dir_all(library.join("media"))?;
        } else {
            anyhow::ensure!(is_there(library), tx!("no library at {library}", library = library.display()));
        }
        // On shared storage the catalog is never a live database: the machine writing the
        // part works on a copy here, published whole as it changes; any other reads a
        // copy fetched when the shared one changes, and can't write to it.
        let reader = shared::is_shared(library) && !writes_here(library);
        let at = if !shared::is_shared(library) {
            library.join("catalog.db")
        } else if reader {
            shared::local(&library.join("catalog.db")).ok_or_else(|| anyhow::anyhow!(tx!("{library} has no catalog", library = library.display())))?
        } else {
            fetch(library)?
        };
        let conn = if make {
            Connection::open(&at)?
        } else {
            // Never made by the opening: gone between the look and here, it is refused.
            let mut flags = rusqlite::OpenFlags::default();
            flags.remove(rusqlite::OpenFlags::SQLITE_OPEN_CREATE);
            Connection::open_with_flags(&at, flags)?
        };
        conn.busy_timeout(Duration::from_secs(30))?;
        // A copy read from another machine stays one file in the read cache.
        conn.pragma_update(None, "journal_mode", if reader { "DELETE" } else { "WAL" })?;
        conn.pragma_update(None, "foreign_keys", true)?;
        conn.execute_batch(SCHEMA)?;
        // Added since: a column at a time, so older catalogs open as they are.
        let has = |c: &str| conn.query_row("SELECT COUNT(*) FROM pragma_table_info('media') WHERE name = ?1", [c], |r| r.get::<_, i64>(0));
        if has("start_sample")? == 0 {
            conn.execute_batch("ALTER TABLE media ADD COLUMN start_sample INTEGER")?;
        }
        if has("channels")? == 0 {
            conn.execute_batch("ALTER TABLE media ADD COLUMN channels TEXT")?;
        }
        if has("camera")? == 0 {
            conn.execute_batch("ALTER TABLE media ADD COLUMN camera TEXT")?;
        }
        if has("alpha_name")? == 0 {
            // An alpha element: its file's name (beside the picture), gray format, index.
            conn.execute_batch(
                "ALTER TABLE media ADD COLUMN alpha_name TEXT; ALTER TABLE media ADD COLUMN alpha_pix_fmt TEXT;
                 ALTER TABLE media ADD COLUMN alpha_offsets BLOB; ALTER TABLE media ADD COLUMN alpha_sizes BLOB;
                 ALTER TABLE media ADD COLUMN alpha_extra BLOB;",
            )?;
        }
        if has("still")? == 0 {
            conn.execute_batch("ALTER TABLE media ADD COLUMN still INTEGER NOT NULL DEFAULT 0")?;
        }
        if conn.query_row("SELECT COUNT(*) FROM pragma_table_info('jobs') WHERE name = 'copy'", [], |r| r.get::<_, i64>(0))? == 0 {
            // A job whose file, usable where it is, is copied into the library as it is.
            conn.execute_batch("ALTER TABLE jobs ADD COLUMN copy INTEGER NOT NULL DEFAULT 0")?;
        }
        if has("samples")? == 0 {
            // Each sound track's length, a JSON list, once measured: a listing of a feature's
            // clips opened every sound file for it (9 s of a feature reel's).
            conn.execute_batch("ALTER TABLE media ADD COLUMN samples TEXT")?;
        }
        if has("piece_first")? == 0 && !reader {
            // A file that is a piece of its whole (a copy holding only what is used): the
            // whole's frame and sample its first are. `frames` stays the whole's length.
            conn.execute_batch("ALTER TABLE media ADD COLUMN piece_first INTEGER; ALTER TABLE media ADD COLUMN piece_sample INTEGER;")?;
        }
        if has("served")? == 0 && !reader {
            // A long-GOP original whose picture the long-GOP helper serves while its copy
            // is made: where it is (as `path` is kept), `path` being its sound's file.
            conn.execute_batch("ALTER TABLE media ADD COLUMN served TEXT")?;
        }
        let cat = Catalog { conn, library: library.to_path_buf() };
        if reader {
            anyhow::ensure!(cat.info("id")?.is_some(), tx!("{library} has no id yet: open it on the machine that writes it", library = library.display()));
            cat.conn.pragma_update(None, "query_only", true)?;
            return Ok(cat);
        }
        cat.id()?;
        // A part naming no writer (made by opening a new folder, or from before parts had
        // writers) is this machine's from now on, so no other machine writes it too.
        if let Some((id, name)) = MACHINE.get()
            && cat.info("machine_id")?.is_none()
        {
            cat.keep_info("machine_id", id)?;
            if cat.info("machine")?.is_none() {
                cat.keep_info("machine", name)?;
            }
        }
        cat.keep_paths_portable()?;
        if shared::is_shared(library) {
            watch(library);
        }
        Ok(cat)
    }

    /// A new part of a library in `dir` (a folder holding none yet), with id `id`. A
    /// library's first part has the library's own id; a later part names the library
    /// it belongs to (`part_of`). Each keeps the machine that writes it and its number
    /// among that machine's parts, so a library spread over drives and machines is one.
    pub fn make_part(dir: &Path, id: &str, library: &str, machine: &str, number: u32) -> Result<Catalog> {
        let shared_at = dir.join("catalog.db");
        anyhow::ensure!(!shared_at.exists(), tx!("{dir} holds a library already", dir = dir.display()));
        std::fs::create_dir_all(dir)?;
        // On shared storage no database is ever live (SQLite can't lock a file on an
        // SMB share at all: it waits its five seconds and fails "database is locked"),
        // so the new catalog is made here and published whole, as every change to it
        // will be; Catalog::open then fetches it as this machine's part.
        let on_share = shared::is_shared(dir);
        let made = if on_share {
            let w = work(dir);
            std::fs::create_dir_all(&w)?;
            w.join(".make.db")
        } else {
            shared_at.clone()
        };
        let _ = std::fs::remove_file(&made);
        {
            let conn = Connection::open(&made)?;
            conn.execute_batch(SCHEMA)?;
            conn.execute("INSERT INTO library (key, value) VALUES ('id', ?1)", [id])?;
            // Which machine writes it, from the start: on shared storage the others
            // read it and never write.
            if let Some((me, _)) = MACHINE.get() {
                conn.execute("INSERT INTO library (key, value) VALUES ('machine_id', ?1)", [me])?;
            }
        }
        if on_share {
            let put = shared::publish(&made, &shared_at);
            let _ = std::fs::remove_file(&made);
            put.with_context(|| tx!("publishing the new catalog to {path}", path = shared_at.display()))?;
        }
        let cat = Catalog::open(dir)?;
        if library != id {
            cat.keep_info("part_of", library)?;
        }
        cat.keep_info("machine", machine)?;
        cat.keep_info("part", &number.to_string())?;
        Ok(cat)
    }

    /// A value the library keeps about itself ("project_id", "project_name": the project
    /// it was made for; "part_of", "machine", "part": which part of which library this is,
    /// and the machine writing it).
    pub fn info(&self, key: &str) -> Result<Option<String>> {
        Ok(self.conn.query_row("SELECT value FROM library WHERE key = ?1", [key], |r| r.get(0)).optional()?)
    }

    /// Set a value the library keeps about itself, whatever it had.
    pub fn put_info(&self, key: &str, value: &str) -> Result<()> {
        self.conn.execute("INSERT OR REPLACE INTO library (key, value) VALUES (?1, ?2)", [key, value])?;
        Ok(())
    }

    /// Set a value the library keeps about itself, unless it has one.
    pub fn keep_info(&self, key: &str, value: &str) -> Result<()> {
        self.conn.execute("INSERT OR IGNORE INTO library (key, value) VALUES (?1, ?2)", [key, value])?;
        Ok(())
    }

    /// The library's own id, made the first time: what projects know it by, wherever it is.
    pub fn id(&self) -> Result<String> {
        if let Some(id) = self.conn.query_row("SELECT value FROM library WHERE key = 'id'", [], |r| r.get(0)).optional()? {
            return Ok(id);
        }
        let id = new_id()?;
        self.conn.execute("INSERT OR IGNORE INTO library (key, value) VALUES ('id', ?1)", [&id])?;
        Ok(self.conn.query_row("SELECT value FROM library WHERE key = 'id'", [], |r| r.get(0))?)
    }

    /// Whether the library in this catalog's folder is still this one (not deleted, or
    /// replaced by another made there), for anyone keeping a catalog open.
    pub fn still_here(&self) -> bool {
        read_id(&self.library).is_some_and(|id| self.id().is_ok_and(|me| me == id))
    }

    /// Absolute paths kept before (older catalogs, or before a location covered them):
    /// relative inside the library, inside a location as `@name/rest`. A row whose new form
    /// another row already has (the same file kept twice, once from before its location was
    /// set) stays as it is: it still plays from where it says.
    fn keep_paths_portable(&self) -> Result<()> {
        let rows: Vec<(i64, String)> = {
            let mut st = self.conn.prepare(&format!("SELECT id, path FROM media WHERE {ABSOLUTE}"))?;
            st.query_map([], |r| Ok((r.get(0)?, r.get(1)?)))?.collect::<Result<_, _>>()?
        };
        let changes: Vec<(i64, String)> = rows.into_iter().filter_map(|(id, path)| Some((id, locations::store(Path::new(&path), &self.library))).filter(|(_, kept)| *kept != path)).collect();
        if changes.is_empty() {
            return Ok(());
        }
        // Many at once (a library converted before its drives were locations): the
        // catalog as it was is kept beside it first, once.
        let before = self.library.join("catalog.before-locations.db");
        // Written beside the working catalog and then copied over: SQLite cannot lock
        // a file it makes on a network share. One left empty by a copy that failed is
        // no copy.
        if changes.len() > 100 && !std::fs::metadata(&before).is_ok_and(|m| m.len() > 0) {
            let own = self.conn.path().map(PathBuf::from).and_then(|p| p.parent().map(Path::to_path_buf)).filter(|d| d.is_dir()).unwrap_or_else(std::env::temp_dir);
            let made = own.join(format!("catalog.before-locations.{}.db", std::process::id()));
            let _ = std::fs::remove_file(&made);
            let part = self.library.join(format!(".catalog.before-locations.db.{}.part", std::process::id()));
            let kept = self
                .conn
                .execute("VACUUM INTO ?1", params![made.to_string_lossy()])
                .map_err(anyhow::Error::from)
                .and_then(|_| Ok(std::fs::copy(&made, &part)?))
                .and_then(|_| Ok(std::fs::rename(&part, &before)?));
            let _ = std::fs::remove_file(&made);
            if kept.is_err() {
                let _ = std::fs::remove_file(&part);
            }
            kept.with_context(|| tx!("keeping {before}", before = before.display()))?;
        }
        let tx = self.conn.unchecked_transaction()?;
        for (id, kept) in changes {
            tx.execute("UPDATE OR IGNORE media SET path = ?2 WHERE id = ?1", params![id, kept])?;
        }
        tx.commit()?;
        Ok(())
    }

    /// Paths kept nowhere this machine can move: outside the library and every media
    /// location.
    pub fn outside_locations(&self) -> Result<Vec<(i64, String)>> {
        let mut st = self.conn.prepare(&format!("SELECT id, path FROM media WHERE {ABSOLUTE} ORDER BY id"))?;
        Ok(st.query_map([], |r| Ok((r.get(0)?, r.get(1)?)))?.collect::<Result<_, _>>()?)
    }

    /// Queue a source. Returns false if it's already in the catalog in any state.
    pub fn enqueue(&self, source: &Path) -> Result<bool> {
        let n = self.conn.execute(
            "INSERT OR IGNORE INTO jobs (source, state) VALUES (?1, 'queued')",
            params![source.to_string_lossy()],
        )?;
        Ok(n == 1)
    }

    /// Queue a source finished before (done, rejected or failed) to be ingested again: one
    /// done keeps its media id, so what it makes replaces that media. Whether it was.
    pub fn requeue(&self, source: &Path) -> Result<bool> {
        let n = self.conn.execute(
            "UPDATE jobs SET state = 'queued', note = NULL, updated = datetime('now')
             WHERE source = ?1 AND state IN ('done', 'rejected', 'failed')",
            params![source.to_string_lossy()],
        )?;
        Ok(n == 1)
    }

    /// Queue many sources at once, in one transaction (a catalog's every commit is a write
    /// to its disk: a few hundred files queued one by one held the engine for seconds).
    /// Each `(source, again)`: a source never queued is queued; one that failed is queued
    /// again (a failed ingest is tried again when ingested again);
    /// with `again`, one done or rejected is queued again too (as requeue). How many
    /// changed.
    pub fn enqueue_all(&self, sources: &[(PathBuf, bool)]) -> Result<usize> {
        let tx = self.conn.unchecked_transaction()?;
        let mut n = 0;
        {
            let mut add = tx.prepare_cached("INSERT OR IGNORE INTO jobs (source, state) VALUES (?1, 'queued')")?;
            let mut retry = tx.prepare_cached("UPDATE jobs SET state = 'queued', note = NULL, updated = datetime('now') WHERE source = ?1 AND state = 'failed'")?;
            let mut again = tx.prepare_cached(
                "UPDATE jobs SET state = 'queued', note = NULL, updated = datetime('now')
                 WHERE source = ?1 AND state IN ('done', 'rejected', 'failed')",
            )?;
            for (source, ag) in sources {
                let s = source.to_string_lossy();
                n += add.execute(params![s])?;
                n += if *ag { again.execute(params![s])? } else { retry.execute(params![s])? };
            }
        }
        tx.commit()?;
        Ok(n)
    }

    /// Whether each of `sources`' queued jobs copies a file usable where it is into the
    /// library as it is (Ingest.copy), or uses it there.
    pub fn set_copy(&self, sources: &[PathBuf], copy: bool) -> Result<()> {
        let tx = self.conn.unchecked_transaction()?;
        {
            let mut set = tx.prepare_cached("UPDATE jobs SET copy = ?1 WHERE source = ?2 AND state = 'queued'")?;
            for s in sources {
                set.execute(params![copy, s.to_string_lossy()])?;
            }
        }
        tx.commit()?;
        Ok(())
    }

    /// The media already made of `source` in this library: one ingested from that very
    /// file, else (a file taken in by hand, its record lost) one whose clip takes the
    /// source's name. (media id, the name its clip takes), or None.
    pub fn made_of(&self, source: &Path) -> Result<Option<(i64, String)>> {
        Ok(self.made_of_each(&[source])?.pop().flatten())
    }

    /// made_of for many sources, the media read once.
    pub fn made_of_each(&self, sources: &[&Path]) -> Result<Vec<Option<(i64, String)>>> {
        let mut st = self.conn.prepare("SELECT id, path, source FROM media ORDER BY id")?;
        let rows: Vec<(i64, String, String)> = st.query_map([], |r| Ok((r.get(0)?, r.get(1)?, r.get(2)?)))?.collect::<Result<_, _>>()?;
        let named: Vec<(i64, String, &str)> = rows.iter().map(|(id, path, src)| (*id, clip_name(Path::new(path), Path::new(src)), src.as_str())).collect();
        Ok(sources
            .iter()
            .map(|source| {
                let stem = source.file_stem().map(|s| s.to_string_lossy().into_owned()).unwrap_or_default();
                named
                    .iter()
                    .find(|(_, _, src)| Path::new(src) == *source)
                    .or_else(|| named.iter().find(|(_, n, _)| !stem.is_empty() && *n == stem))
                    .map(|(id, n, _)| (*id, n.clone()))
            })
            .collect())
    }

    /// Take a queued job out of the queue: forgotten, or one ingesting again put back as
    /// done with the media it was to replace. Whether it was still queued (not taken).
    pub fn unqueue(&self, job: i64) -> Result<bool> {
        let again = self.conn.execute(
            "UPDATE jobs SET state = 'done', note = 'ingesting again canceled: the one there kept', updated = datetime('now')
             WHERE id = ?1 AND state = 'queued' AND media_id IS NOT NULL",
            params![job],
        )?;
        let gone = self.conn.execute("DELETE FROM jobs WHERE id = ?1 AND state = 'queued' AND media_id IS NULL", params![job])?;
        Ok(again + gone == 1)
    }

    /// unqueue for many jobs, in one transaction: for each, whether it was still queued.
    pub fn unqueue_all(&self, jobs: &[i64]) -> Result<Vec<bool>> {
        let tx = self.conn.unchecked_transaction()?;
        let mut out = Vec::with_capacity(jobs.len());
        for &j in jobs {
            out.push(self.unqueue(j)?);
        }
        tx.commit()?;
        Ok(out)
    }

    /// A running job stopped part way: as unqueue does, once it has let go.
    pub fn stopped(&self, job: i64) -> Result<()> {
        self.conn.execute(
            "UPDATE jobs SET state = 'done', note = 'ingesting again canceled: the one there kept', updated = datetime('now')
             WHERE id = ?1 AND media_id IS NOT NULL",
            params![job],
        )?;
        self.conn.execute("DELETE FROM jobs WHERE id = ?1 AND media_id IS NULL", params![job])?;
        Ok(())
    }

    /// Put jobs that were running when the last run stopped back in the queue.
    pub fn recover(&self) -> Result<usize> {
        Ok(self.conn.execute(
            "UPDATE jobs SET state = 'queued', updated = datetime('now') WHERE state = 'running'",
            [],
        )?)
    }

    /// Take the next queued job. Safe to call from several connections at once.
    pub fn claim(&self) -> Result<Option<Job>> {
        Ok(self
            .conn
            .query_row(
                "UPDATE jobs SET state = 'running', attempts = attempts + 1, updated = datetime('now')
                 WHERE id = (SELECT id FROM jobs WHERE state = 'queued' ORDER BY id LIMIT 1)
                 RETURNING id, source, media_id, copy",
                [],
                |r| Ok(Job { id: r.get(0)?, source: PathBuf::from(r.get::<_, String>(1)?), replaces: r.get(2)?, copy: r.get(3)? }),
            )
            .optional()?)
    }

    /// Every media's (id, source, source hash), to look many files up at once.
    pub fn sources(&self) -> Result<Vec<(i64, String, String)>> {
        let mut st = self.conn.prepare("SELECT id, source, source_hash FROM media ORDER BY id")?;
        Ok(st.query_map([], |r| Ok((r.get(0)?, r.get(1)?, r.get(2)?)))?.collect::<Result<_, _>>()?)
    }

    /// The job that made media of the same file as `source`, ingested from wherever it was
    /// then: one with the same file name whose source hashed as `hash` does (asked once,
    /// and only if a name matches).
    pub fn same_file(&self, source: &Path, hash: &mut dyn FnMut() -> Result<String>) -> Result<Option<JobRow>> {
        let Some(name) = source.file_name() else { return Ok(None) };
        let name = name.to_os_string();
        let mut st = self.conn.prepare("SELECT id, source, source_hash FROM media")?;
        let named: Vec<(i64, String)> = st
            .query_map([], |r| Ok((r.get::<_, i64>(0)?, r.get::<_, String>(1)?, r.get::<_, String>(2)?)))?
            .filter_map(|r| r.ok())
            .filter(|(_, src, _)| locations::source_name(src).as_ref() == Some(&name))
            .map(|(id, _, h)| (id, h))
            .collect();
        if named.is_empty() {
            return Ok(None);
        }
        let h = hash()?;
        let Some((media, _)) = named.into_iter().find(|(_, mh)| *mh == h) else { return Ok(None) };
        Ok(self.jobs()?.into_iter().find(|j| j.state == "done" && j.media == Some(media)))
    }

    pub fn job(&self, source: &Path) -> Result<Option<JobRow>> {
        Ok(self.jobs()?.into_iter().find(|j| Path::new(&j.source) == source))
    }

    pub fn set_plan(&self, job: i64, plan: &str) -> Result<()> {
        self.conn.execute("UPDATE jobs SET plan = ?2 WHERE id = ?1", params![job, plan])?;
        Ok(())
    }

    pub fn finish(&self, job: i64, state: JobState, note: Option<&str>, media: Option<i64>, seconds: f64) -> Result<()> {
        self.conn.execute(
            "UPDATE jobs SET state = ?2, note = ?3, media_id = ?4, seconds = ?5, updated = datetime('now') WHERE id = ?1",
            params![job, state.as_str(), note, media, seconds],
        )?;
        Ok(())
    }

    pub fn insert_media(&self, m: &MediaRecord) -> Result<i64> {
        self.store_media(m, None)
    }

    /// Store a validated file: a new media id, or with `replaces`, in place of that
    /// media under its id (ingested again), so clips go on pointing at it. What was
    /// made of the one replaced (proxies, waveform, thumbnails) goes, and its own file
    /// if that was a copy in the library other than this one.
    pub fn store_media(&self, m: &MediaRecord, replaces: Option<i64>) -> Result<i64> {
        let offsets: Vec<u8> = m.offsets.iter().flat_map(|o| o.to_le_bytes()).collect();
        let sizes: Vec<u8> = m.sizes.iter().flat_map(|s| s.to_le_bytes()).collect();
        let channels = serde_json::to_string(&m.channels)?;
        let camera = (!m.camera.is_empty()).then(|| serde_json::to_string(&m.camera)).transpose()?;
        let path = locations::store(&m.path, &self.library);
        let source = m.source.to_string_lossy();
        let a = m.alpha.as_ref();
        let alpha_name = a.map(|a| a.path.file_name().unwrap_or_default().to_string_lossy().into_owned());
        let alpha_pix_fmt = a.map(|a| a.pix_fmt.clone());
        let alpha_offsets: Option<Vec<u8>> = a.map(|a| a.offsets.iter().flat_map(|o| o.to_le_bytes()).collect());
        let alpha_sizes: Option<Vec<u8>> = a.map(|a| a.sizes.iter().flat_map(|s| s.to_le_bytes()).collect());
        let alpha_extra = a.map(|a| a.extradata.clone());
        macro_rules! fields {
            ($($extra:expr),*) => {
                params![
                    path, source, m.source_hash, m.in_place, m.width, m.height, m.pix_fmt, m.profile, m.rate.0, m.rate.1, m.frames,
                    m.timecode, m.drop_frame, m.reel, m.color.0, m.color.1, m.color.2, m.audio_tracks, m.conformed_from,
                    m.deinterlaced, offsets, sizes, m.start_sample, channels, camera, alpha_name, alpha_pix_fmt, alpha_offsets, alpha_sizes, alpha_extra $(, $extra)*
                ]
            };
        }
        let Some(id) = replaces else {
            // The id claimed and used under one write lock: another connection ingesting
            // into this part at once waits, never taking the same id.
            return self.claiming(|| {
                let id = self.claim_id()?;
                self.conn.execute(
                "INSERT INTO media (path, source, source_hash, in_place, width, height, pix_fmt, profile,
                   rate_num, rate_den, frames, timecode, drop_frame, reel, primaries, transfer, matrix,
                   audio_tracks, conformed_from, deinterlaced, frame_offsets, frame_sizes, start_sample, channels, camera,
                   alpha_name, alpha_pix_fmt, alpha_offsets, alpha_sizes, alpha_extra, id)
                 VALUES (?1, ?2, ?3, ?4, ?5, ?6, ?7, ?8, ?9, ?10, ?11, ?12, ?13, ?14, ?15, ?16, ?17, ?18, ?19, ?20, ?21, ?22, ?23, ?24, ?25,
                   ?26, ?27, ?28, ?29, ?30, ?31)",
                fields!(id),
                )?;
                self.conn.execute("UPDATE media SET still = ?2, samples = ?3 WHERE id = ?1", params![id, m.still, m.samples.as_ref().map(serde_json::to_string).transpose()?])?;
                Ok(id)
            });
        };
        let was = self.file(id)?;
        self.ensure_proxies()?;
        self.remove_proxies(&self.library, id, None)?;
        let _ = std::fs::remove_dir_all(self.library.join("proxies").join(id.to_string()));
        let _ = std::fs::remove_file(crate::peaks::path(&self.library, id));
        let _ = std::fs::remove_dir_all(self.library.join("thumbs").join(id.to_string()));
        self.conn.execute(
            "UPDATE media SET path = ?1, source = ?2, source_hash = ?3, in_place = ?4, width = ?5, height = ?6, pix_fmt = ?7,
               profile = ?8, rate_num = ?9, rate_den = ?10, frames = ?11, timecode = ?12, drop_frame = ?13, reel = ?14,
               primaries = ?15, transfer = ?16, matrix = ?17, audio_tracks = ?18, conformed_from = ?19, deinterlaced = ?20,
               frame_offsets = ?21, frame_sizes = ?22, start_sample = ?23, channels = ?24, camera = ?25,
               alpha_name = ?26, alpha_pix_fmt = ?27, alpha_offsets = ?28, alpha_sizes = ?29, alpha_extra = ?30 WHERE id = ?31",
            fields!(id),
        )?;
        self.conn.execute("UPDATE media SET still = ?2, samples = ?3 WHERE id = ?1", params![id, m.still, m.samples.as_ref().map(serde_json::to_string).transpose()?])?;
        // Its picture is in the file now, served no more.
        self.conn.execute("UPDATE media SET served = NULL WHERE id = ?1", params![id])?;
        if !was.in_place && was.path != m.path {
            let _ = std::fs::remove_file(&was.path);
        }
        if let Some(old) = was.alpha.filter(|old| a.is_none_or(|a| &a.path != old)) {
            let _ = std::fs::remove_file(old);
        }
        Ok(id)
    }

    /// Media `id`'s picture served by the long-GOP helper from `original` while its copy is
    /// made (None: from its own file again).
    pub fn set_served(&self, id: i64, original: Option<&Path>) -> Result<()> {
        let at = original.map(|p| locations::store(p, &self.library));
        self.conn.execute("UPDATE media SET served = ?2 WHERE id = ?1", params![id, at])?;
        Ok(())
    }

    /// The long-GOP original media `id`'s picture is served from, while its copy is made;
    /// None for media whose picture is in its own file (and in a catalog from before).
    pub fn served(&self, id: i64) -> Option<PathBuf> {
        let at: Option<String> = self.conn.query_row("SELECT served FROM media WHERE id = ?1", params![id], |r| r.get(0)).ok().flatten();
        at.map(|a| locations::resolve(&a, &self.library).unwrap_or_else(|| PathBuf::from(&a)))
    }

    /// Ids of every cataloged media file, oldest first.
    /// A media file as deleting it needs: where it is, whether it is the original used
    /// in place, and the original a copy was made from.
    /// The hash of the file media `id` was ingested from: what files made of it (its
    /// thumbnails, its transcript) are tied to, so one moved in by hand from another
    /// library is never taken for this media's.
    pub fn source_hash(&self, id: i64) -> Result<String> {
        Ok(self.conn.query_row("SELECT source_hash FROM media WHERE id = ?1", params![id], |r| r.get(0))?)
    }

    pub fn file(&self, id: i64) -> Result<MediaFile> {
        let (kept, in_place, source, alpha): (String, bool, String, Option<String>) =
            self.conn.query_row("SELECT path, in_place, source, alpha_name FROM media WHERE id = ?1", params![id], |r| Ok((r.get(0)?, r.get(1)?, r.get(2)?, r.get(3)?)))?;
        let path = locations::resolve(&kept, &self.library).unwrap_or_else(|| PathBuf::from(&kept));
        let alpha = alpha.map(|n| alpha_beside(&path, &n));
        Ok(MediaFile { path, alpha, in_place, source: PathBuf::from(source) })
    }

    /// Forget a media file: its record and ingest job, and what was made from it (its
    /// proxies, waveform and thumbnails), which are deleted. The file itself is the
    /// caller's to move.
    pub fn forget_media(&self, id: i64) -> Result<()> {
        self.ensure_proxies()?;
        self.remove_proxies(&self.library, id, None)?;
        let _ = std::fs::remove_dir_all(self.library.join("proxies").join(id.to_string()));
        let _ = std::fs::remove_file(crate::peaks::path(&self.library, id));
        let _ = std::fs::remove_dir_all(self.library.join("thumbs").join(id.to_string()));
        self.conn.execute("DELETE FROM jobs WHERE media_id = ?1", params![id])?;
        self.conn.execute("DELETE FROM media WHERE id = ?1", params![id])?;
        Ok(())
    }

    /// Media `id` of the library `from`, put into this one under an id of its own: its
    /// file (and alpha element) into this library's media folder when it was in `from`'s
    /// (a file used in place stays where it is), its proxies, waveform, thumbnails and
    /// transcript (word fixes and all) renumbered with it, its catalog rows copied. Files
    /// are linked where both are on one drive, else copied; `from` keeps everything, for
    /// the caller to forget once nothing plays it from there. Returns the new id.
    pub fn take_media(&self, from: &Catalog, id: i64) -> Result<i64> {
        self.take_media_at(from, id, None)
    }

    /// take_media, the file already put in this library's folder at `at` (moved there by
    /// hand): cataloged where it is, nothing copied of it.
    pub fn take_media_at(&self, from: &Catalog, id: i64, at: Option<&Path>) -> Result<i64> {
        use rusqlite::types::Value;
        from.ensure_proxies()?;
        self.ensure_proxies()?;
        let put = |a: &Path, b: &Path| -> Result<()> {
            if let Some(d) = b.parent() {
                std::fs::create_dir_all(d)?;
            }
            if std::fs::hard_link(a, b).is_err() {
                std::fs::copy(a, b)?;
            }
            Ok(())
        };
        let put_dir = |a: &Path, b: &Path| -> Result<()> {
            for e in walk(a) {
                put(&e, &b.join(e.strip_prefix(a)?))?;
            }
            Ok(())
        };
        // The media row, every column but its id, read as it is.
        let cols: Vec<String> = from.conn.prepare("SELECT name FROM pragma_table_info('media')")?.query_map([], |r| r.get(0))?.collect::<Result<_, _>>()?;
        let mine: HashSet<String> = self.conn.prepare("SELECT name FROM pragma_table_info('media')")?.query_map([], |r| r.get(0))?.collect::<Result<_, _>>()?;
        let cols: Vec<String> = cols.into_iter().filter(|c| c != "id" && mine.contains(c)).collect();
        let mut row: Vec<Value> = from.conn.query_row(&format!("SELECT {} FROM media WHERE id = ?1", cols.join(", ")), params![id], |r| {
            (0..cols.len()).map(|i| r.get::<_, Value>(i)).collect::<rusqlite::Result<Vec<_>>>()
        })?;
        let f = from.file(id)?;
        let at_col = cols.iter().position(|c| c == "path").ok_or_else(|| anyhow::anyhow!("a catalog with no path column"))?;  // not text
        let inside = f.path.starts_with(&from.library);
        if let Some(t) = at {
            row[at_col] = Value::Text(locations::store(t, &self.library));
            if let Some(c) = cols.iter().position(|c| c == "in_place") {
                row[c] = Value::Integer(0);
            }
        } else if inside {
            let name = f.path.file_name().map(|n| n.to_string_lossy().into_owned()).unwrap_or_else(|| format!("{id}.mov"));
            let mut t = self.library.join("media").join(&name);
            let mut n = 2;
            while t.exists() {
                let p = Path::new(&name);
                let stem = p.file_stem().map(|s| s.to_string_lossy().into_owned()).unwrap_or_default();
                let ext = p.extension().map(|e| format!(".{}", e.to_string_lossy())).unwrap_or_default();
                t = self.library.join("media").join(format!("{stem} {n}{ext}"));
                n += 1;
            }
            put(&f.path, &t)?;
            if let Some(alpha) = &f.alpha
                && alpha.exists()
            {
                put(alpha, &t.with_file_name(alpha.file_name().unwrap_or_default()))?;
            }
            row[at_col] = Value::Text(locations::store(&t, &self.library));
        }
        let marks: Vec<String> = (1..=row.len() + 1).map(|i| format!("?{i}")).collect();
        let new = self.claiming(|| {
            let new = self.claim_id()?;
            row.push(Value::Integer(new));
            self.conn.execute(&format!("INSERT INTO media ({}, id) VALUES ({})", cols.join(", "), marks.join(", ")), rusqlite::params_from_iter(row.iter()))?;
            Ok(new)
        })?;
        // Proxies, renumbered: rows and files.
        let pcols: Vec<String> = from.conn.prepare("SELECT name FROM pragma_table_info('proxies')")?.query_map([], |r| r.get(0))?.collect::<Result<_, _>>()?;
        let rows: Vec<Vec<Value>> = {
            let mut st = from.conn.prepare(&format!("SELECT {} FROM proxies WHERE media_id = ?1", pcols.join(", ")))?;
            st.query_map(params![id], |r| (0..pcols.len()).map(|i| r.get::<_, Value>(i)).collect::<rusqlite::Result<Vec<_>>>())?.collect::<rusqlite::Result<_>>()?
        };
        let renumber = |v: &Value| match v {
            // Kept with `/`, or with `\` by Windows before paths were kept alike.
            Value::Text(t) if t.contains(&format!("proxies/{id}/")) => Value::Text(t.replacen(&format!("proxies/{id}/"), &format!("proxies/{new}/"), 1)),
            Value::Text(t) => Value::Text(t.replacen(&format!("proxies\\{id}\\"), &format!("proxies/{new}/"), 1)),
            v => v.clone(),
        };
        for mut r in rows {
            for (i, c) in pcols.iter().enumerate() {
                if c == "media_id" {
                    r[i] = Value::Integer(new);
                } else if c == "path" || c == "alpha_path" {
                    r[i] = renumber(&r[i]);
                }
            }
            let marks: Vec<String> = (1..=pcols.len()).map(|i| format!("?{i}")).collect();
            self.conn.execute(&format!("INSERT OR REPLACE INTO proxies ({}) VALUES ({})", pcols.join(", "), marks.join(", ")), rusqlite::params_from_iter(r))?;
        }
        put_dir(&from.library.join("proxies").join(id.to_string()), &self.library.join("proxies").join(new.to_string()))?;
        let peaks = crate::peaks::path(&from.library, id);
        if peaks.exists() {
            put(&peaks, &crate::peaks::path(&self.library, new))?;
        }
        put_dir(&from.library.join("thumbs").join(id.to_string()), &self.library.join("thumbs").join(new.to_string()))?;
        let tr = from.library.join("transcripts").join(format!("{id}.json"));
        if tr.exists() {
            // Copied, never linked: its words are fixed in place, here and there apart.
            let to = self.library.join("transcripts").join(format!("{new}.json"));
            std::fs::create_dir_all(to.parent().unwrap_or(&self.library))?;
            std::fs::copy(&tr, &to)?;
        }
        // Its ingest job, so the same file ingested here again is the media here.
        if let Some(j) = from.jobs()?.into_iter().find(|j| j.media == Some(id)) {
            self.conn.execute(
                "INSERT OR IGNORE INTO jobs (source, state, note, media_id, seconds) VALUES (?1, 'done', ?2, ?3, ?4)",
                params![j.source, j.note, new, j.seconds],
            )?;
        }
        Ok(new)
    }

    /// A media id never given out here before, kept as given: one that left (to the
    /// Trash, or moved to another library) is never another file's, so a key a project
    /// or bin still holds never plays something else.
    /// Run `f` (which claims a media id and uses it) under the database's write lock,
    /// taken at once, unless a transaction is open already (then it holds the lock).
    fn claiming<T>(&self, f: impl FnOnce() -> Result<T>) -> Result<T> {
        if !self.conn.is_autocommit() {
            return f();
        }
        self.conn.execute_batch("BEGIN IMMEDIATE")?;
        match f() {
            Ok(v) => {
                self.conn.execute_batch("COMMIT")?;
                Ok(v)
            }
            Err(e) => {
                let _ = self.conn.execute_batch("ROLLBACK");
                Err(e)
            }
        }
    }

    fn claim_id(&self) -> Result<i64> {
        let top: i64 = self.conn.query_row("SELECT COALESCE(MAX(id), 0) FROM media", [], |r| r.get(0))?;
        let given: i64 = self.info("last_media_id")?.and_then(|v| v.parse().ok()).unwrap_or(0);
        let has: i64 = self.conn.query_row("SELECT COUNT(*) FROM sqlite_master WHERE type = 'table' AND name = 'moved'", [], |r| r.get(0))?;
        let moved: i64 = if has > 0 { self.conn.query_row("SELECT COALESCE(MAX(id), 0) FROM moved", [], |r| r.get(0))? } else { 0 };
        let id = top.max(given).max(moved) + 1;
        self.put_info("last_media_id", &id.to_string())?;
        Ok(id)
    }

    /// Files in this library's media folder its catalog doesn't know: put there by hand,
    /// from another library or anywhere. Hidden files (ingest's partial ones) and alpha
    /// elements beside a known file are left out.
    pub fn strays(&self) -> Result<Vec<PathBuf>> {
        let dir = self.library.join("media");
        let Ok(rd) = std::fs::read_dir(&dir) else { return Ok(Vec::new()) };
        // Every file the catalog knows, read at once: asked a clip at a time, and each
        // file in the folder asked what it is, a feature's library on a NAS took ten
        // seconds of going back and forth.
        let mut known: HashSet<PathBuf> = HashSet::new();
        {
            let mut st = self.conn.prepare("SELECT path, alpha_name FROM media")?;
            let rows = st.query_map([], |r| Ok((r.get::<_, String>(0)?, r.get::<_, Option<String>>(1)?)))?;
            for row in rows {
                let (kept, alpha) = row?;
                let path = locations::resolve(&kept, &self.library).unwrap_or_else(|| PathBuf::from(&kept));
                known.extend(alpha.map(|n| alpha_beside(&path, &n)));
                known.insert(path);
            }
        }
        // Sources ingested from here (a file dropped in and transcoded beside itself).
        known.extend(self.jobs()?.into_iter().map(|j| PathBuf::from(&j.source)));
        let mut out: Vec<PathBuf> = rd
            .flatten()
            .filter(|e| {
                let name = e.file_name();
                let name = name.to_string_lossy();
                !name.starts_with('.') && !name.ends_with(".alpha.mov")
            })
            .map(|e| (e.path(), e.file_type().ok()))
            .filter(|(p, _)| !known.contains(p))
            // What kind it is from the listing itself; a link asked where it leads.
            .filter(|(p, t)| match t {
                Some(t) if t.is_file() => true,
                Some(t) if t.is_symlink() => p.is_file(),
                _ => false,
            })
            .map(|(p, _)| p)
            .collect();
        out.sort();
        Ok(out)
    }

    /// Note that media `id` went to `to` (a media key): projects not found when it moved
    /// are relinked to it as they open.
    pub fn keep_forward(&self, id: i64, to: &str) -> Result<()> {
        self.conn.execute_batch("CREATE TABLE IF NOT EXISTS moved (id INTEGER PRIMARY KEY, key TEXT NOT NULL)")?;
        self.conn.execute("INSERT OR REPLACE INTO moved (id, key) VALUES (?1, ?2)", params![id, to])?;
        Ok(())
    }

    /// Where media `id`, no longer here, went (a media key), if it was moved.
    pub fn forward(&self, id: i64) -> Result<Option<String>> {
        let has: i64 = self.conn.query_row("SELECT COUNT(*) FROM sqlite_master WHERE type = 'table' AND name = 'moved'", [], |r| r.get(0))?;
        if has == 0 {
            return Ok(None);
        }
        Ok(self.conn.query_row("SELECT key FROM moved WHERE id = ?1", params![id], |r| r.get(0)).optional()?)
    }

    /// The ids of the media with a picture (not sound only), in order.
    pub fn picture_ids(&self) -> Result<Vec<i64>> {
        let mut st = self.conn.prepare("SELECT id FROM media WHERE width > 0 ORDER BY id")?;
        let rows = st.query_map([], |r| r.get(0))?;
        Ok(rows.collect::<Result<_, _>>()?)
    }

    pub fn media_ids(&self) -> Result<Vec<i64>> {
        let mut st = self.conn.prepare("SELECT id FROM media ORDER BY id")?;
        let rows = st.query_map([], |r| r.get(0))?;
        Ok(rows.collect::<Result<_, _>>()?)
    }

    /// What the engine needs to read one media file: where it is and its frame index.
    /// A file not where the catalog keeps it is looked for in the media locations, and
    /// kept where it is found.
    /// A file's summary, cheaply: no frame index read, and not searched for if missing.
    pub fn summary(&self, id: i64) -> Result<Summary> {
        let (kept, mut s): (String, Summary) = self.conn.query_row(
            "SELECT path, width, height, rate_num, rate_den, frames, timecode, reel, audio_tracks, created, alpha_name IS NOT NULL, still, samples FROM media WHERE id = ?1",
            params![id],
            |r| {
                Ok((
                    r.get(0)?,
                    Summary {
                        width: r.get(1)?,
                        height: r.get(2)?,
                        rate: (r.get(3)?, r.get(4)?),
                        frames: r.get(5)?,
                        timecode: r.get(6)?,
                        reel: r.get(7)?,
                        audio_tracks: r.get(8)?,
                        created: r.get(9)?,
                        online: false,
                        alpha: r.get(10)?,
                        still: r.get(11)?,
                        samples: samples_of(r.get(12)?),
                    },
                ))
            },
        )
        .optional()?
        .ok_or_else(|| anyhow::anyhow!(tx!("its media was deleted from the library (ingest the file again to have it back)")))?;
        s.online = locations::resolve(&kept, &self.library).is_some_and(|p| p.exists()) || self.online_in_copy(&[id]).contains(&id);
        Ok(s)
    }

    /// `summary` and `start` of many at once: one read of the catalog, and whether each
    /// file is still there looked at on several threads (a look at a time took 6 s on
    /// every listing of a feature reel's 7,106 files on the NAS).
    pub fn summaries(&self, ids: &[i64]) -> Result<HashMap<i64, Result<(Summary, Start)>>> {
        let want: std::collections::HashSet<i64> = ids.iter().copied().collect();
        let mut rows: Vec<(i64, String, Summary, Start)> = Vec::with_capacity(want.len());
        {
            // A few asked for (a bin's clips, a page of their pictures): found by their ids.
            // Every row gone through for them was 40 ms of each asking in a feature's
            // catalog, however few; that is kept for when most are wanted.
            let only = if want.len() <= 2000 {
                let mut ids: Vec<i64> = want.iter().copied().collect();
                ids.sort_unstable();
                format!(" WHERE id IN ({})", ids.iter().map(i64::to_string).collect::<Vec<_>>().join(","))
            } else {
                String::new()
            };
            let mut st = self.conn.prepare(&format!(
                "SELECT id, path, width, height, rate_num, rate_den, frames, timecode, reel, audio_tracks, created, alpha_name IS NOT NULL, still, start_sample, drop_frame, samples FROM media{only}"
            ))?;
            let mut q = st.query([])?;
            while let Some(r) = q.next()? {
                let id: i64 = r.get(0)?;
                if !want.contains(&id) {
                    continue;
                }
                let s = Summary {
                    width: r.get(2)?,
                    height: r.get(3)?,
                    rate: (r.get(4)?, r.get(5)?),
                    frames: r.get(6)?,
                    timecode: r.get(7)?,
                    reel: r.get(8)?,
                    audio_tracks: r.get(9)?,
                    created: r.get(10)?,
                    online: false,
                    alpha: r.get(11)?,
                    still: r.get(12)?,
                    samples: samples_of(r.get(15)?),
                };
                let start = match r.get::<_, Option<i64>>(13)? {
                    Some(n) => Start::Samples(n),
                    None => Start::Timecode(s.timecode.clone(), s.rate, r.get(14)?),
                };
                rows.push((id, r.get(1)?, s, start));
            }
        }
        let library = &self.library;
        let threads = 8.min(rows.len().max(1));
        let chunk = rows.len().div_ceil(threads).max(1);
        std::thread::scope(|sc| {
            for part in rows.chunks_mut(chunk) {
                sc.spawn(move || {
                    for (_, kept, s, _) in part.iter_mut() {
                        s.online = locations::locate(kept, library, None).is_some();
                    }
                });
            }
        });
        let away: Vec<i64> = rows.iter().filter(|(_, _, s, _)| !s.online).map(|(id, ..)| *id).collect();
        let theirs = self.online_in_copy(&away);
        for (id, _, s, _) in rows.iter_mut() {
            s.online |= theirs.contains(id);
        }
        let mut out: HashMap<i64, Result<(Summary, Start)>> = rows.into_iter().map(|(id, _, s, st)| (id, Ok((s, st)))).collect();
        for id in want {
            out.entry(id).or_insert_with(|| Err(anyhow::anyhow!(tx!("its media was deleted from the library (ingest the file again to have it back)"))));
        }
        Ok(out)
    }

    /// Each sound track's length in samples, for media measured (the `samples` column):
    /// one write for them all. A catalog only read here takes none (its machine records them).
    pub fn set_samples(&self, measured: &[(i64, Vec<i64>)]) -> Result<()> {
        if measured.is_empty() || self.conn.pragma_query_value(None, "query_only", |r| r.get::<_, bool>(0))? {
            return Ok(());
        }
        let tx = self.conn.unchecked_transaction()?;
        {
            let mut st = tx.prepare("UPDATE media SET samples = ?2 WHERE id = ?1")?;
            for (id, n) in measured {
                st.execute(params![id, serde_json::to_string(n)?])?;
            }
        }
        tx.commit()?;
        Ok(())
    }

    pub fn indexed(&self, id: i64) -> Result<Indexed> {
        let kept: String = self.conn.query_row("SELECT path FROM media WHERE id = ?1", params![id], |r| r.get(0))?;
        let mut ix = self.read_indexed(id)?;
        // Recorded once proxies are made (the column comes with them).
        let size = || self.conn.query_row("SELECT file_size FROM media WHERE id = ?1", params![id], |r| r.get::<_, Option<i64>>(0)).ok().flatten().map(|s| s as u64);
        match locations::resolve(&kept, &self.library) {
            Some(p) if p.exists() => ix.path = p,
            at => {
                let size = size();
                if at.is_none() {
                    locations::wanted(&kept);
                }
                // In a copy of this library that is connected: its file, as that copy
                // holds it (a piece of the whole, with where it starts).
                // The same folders under one of this machine's media locations.
                let moved = locations::locate(&kept, &self.library, size);
                if moved.is_none()
                    && let Some(theirs) = self.in_copy(id)
                {
                    return Ok(theirs);
                }
                ix.path = at.unwrap_or_else(|| PathBuf::from(&kept));
                // Else anywhere in the media locations by its name and size.
                if let Some(found) = moved.or_else(|| self.find_again(id, &kept, size, &ix)) {
                    ix.path = found;
                }
            }
        }
        if let Some(a) = &mut ix.alpha {
            a.path = alpha_beside(&ix.path, &a.path.to_string_lossy());
        }
        if let Some((_, sample)) = ix.piece {
            crate::mov::place(&ix.path, sample.max(0) as u64);
        }
        Ok(ix)
    }

    /// The folders, among the catalogs a search of the media locations found, that hold a
    /// copy of this library (`COPY`: the same id, made to take a project elsewhere). None
    /// for a copy itself. Kept while the list of catalogs is as it was: a project whose
    /// media is all away asks for each of its files.
    fn copies(&self) -> Vec<PathBuf> {
        static KEPT: Mutex<Option<HashMap<PathBuf, (u64, Vec<PathBuf>)>>> = Mutex::new(None);
        let locations::Looked::Found(catalogs) = locations::look_for(CATALOG_FILE, None) else { return Vec::new() };
        let list = {
            use std::hash::{Hash, Hasher};
            let mut h = std::collections::hash_map::DefaultHasher::new();
            catalogs.hash(&mut h);
            h.finish()
        };
        if let Some((was, copies)) = KEPT.lock().unwrap().get_or_insert_with(HashMap::new).get(&self.library)
            && *was == list
        {
            return copies.clone();
        }
        let mut copies = Vec::new();
        if self.info(COPY).ok().flatten().is_none()
            && let Ok(id) = self.id()
        {
            for dir in catalogs.iter().filter_map(|p| p.parent()) {
                if dir != self.library && read_id(dir).as_deref() == Some(id.as_str()) && read_info(dir, COPY).is_some() {
                    copies.push(dir.to_path_buf());
                }
            }
        }
        KEPT.lock().unwrap().get_or_insert_with(HashMap::new).insert(self.library.clone(), (list, copies.clone()));
        copies
    }

    /// Media `id` as a connected copy of this library holds it, if its file is there: a
    /// file missing here (media used where it lies on a drive that is away, a file
    /// deleted) plays from the copy while the rest plays from here.
    fn in_copy(&self, id: i64) -> Option<Indexed> {
        self.copies().into_iter().find_map(|dir| {
            let ix = Catalog::open_existing(&dir).ok()?.indexed(id).ok()?;
            ix.path.exists().then_some(ix)
        })
    }

    /// Which of `ids` a connected copy of this library has the file of.
    fn online_in_copy(&self, ids: &[i64]) -> HashSet<i64> {
        let mut have = HashSet::new();
        if ids.is_empty() {
            return have;
        }
        for dir in self.copies() {
            let Ok(kept) = read_kept(&dir) else { continue };
            let want: HashSet<i64> = ids.iter().copied().filter(|id| !have.contains(id)).collect();
            have.extend(kept.into_iter().filter(|(id, kept)| want.contains(id) && locations::resolve(kept, &dir).is_some_and(|p| p.exists())).map(|(id, _)| id));
        }
        have
    }

    /// Look for a missing file in the media locations: the same name and size, and for
    /// picture the same frame index. Keeps it there and says so.
    fn find_again(&self, id: i64, kept: &str, size: Option<u64>, ix: &Indexed) -> Option<PathBuf> {
        let key = (self.library.to_string_lossy().into_owned(), id);
        if NOT_FOUND.lock().unwrap().as_ref().is_some_and(|s| s.contains(&key)) {
            return None;
        }
        let name = locations::file_name(kept)?;
        let same = |p: &Path| ix.offsets.is_empty() || crate::mov::video_index(p).is_ok_and(|v| (v.offsets.as_slice(), v.sizes.as_slice()) == ix.held());
        // Never one in another library's folder: moved there by hand, it is that
        // library's to take in (TakeInMedia), not this one's to play from.
        let theirs = |p: &Path| library_holding(p).is_some_and(|l| l != self.library);
        // Looked for on a thread of its own: while that goes on the file is missing, and
        // asked for again once the search says it found something.
        let candidates = match locations::look_for(name, size) {
            locations::Looked::Searching => return None,
            locations::Looked::Found(f) => f,
        };
        let Some(found) = candidates.into_iter().find(|p| !theirs(p) && same(p)) else {
            NOT_FOUND.lock().unwrap().get_or_insert_with(HashSet::new).insert(key);
            return None;
        };
        // A catalog only read here (another machine writes it) keeps its path: the file
        // plays from where it was found all the same.
        let now = locations::store(&found, &self.library);
        if self.conn.execute("UPDATE media SET path = ?2 WHERE id = ?1", params![id, now]).is_ok() {
            RELINKED.lock().unwrap().push(Relink { library: key.0, media: id, was: kept.to_string(), now: found.clone() });
        }
        Some(found)
    }

    /// Media `id`'s color tags (H.273 primaries, transfer, matrix) and what made it, as
    /// its original said (empty when not known).
    pub fn colour(&self, id: i64) -> Result<((u8, u8, u8), crate::camera::Camera)> {
        let (p, t, m, j): (u8, u8, u8, Option<String>) = self.conn.query_row("SELECT primaries, transfer, matrix, camera FROM media WHERE id = ?1", [id], |r| Ok((r.get(0)?, r.get(1)?, r.get(2)?, r.get(3)?)))?;
        Ok(((p, t, m), j.and_then(|j| serde_json::from_str(&j).ok()).unwrap_or_default()))
    }

    /// Whether a media's picture is R'G'B' planes: full-range values, where Y'CbCr's
    /// are video range.
    pub fn is_rgb(&self, id: i64) -> Result<bool> {
        let f: String = self.conn.query_row("SELECT pix_fmt FROM media WHERE id = ?1", [id], |r| r.get(0))?;
        Ok(f.starts_with("gbr") || f.starts_with("rgb"))
    }

    fn read_indexed(&self, id: i64) -> Result<Indexed> {
        let mut ix = self.conn.query_row(
            "SELECT path, width, height, pix_fmt, rate_num, rate_den, frame_offsets, frame_sizes, primaries, transfer, matrix, camera,
               alpha_name, alpha_pix_fmt, alpha_offsets, alpha_sizes, alpha_extra, still, profile, source_hash, frames, deinterlaced FROM media WHERE id = ?1",
            params![id],
            |r| {
                let offsets: Vec<u8> = r.get(6)?;
                let sizes: Vec<u8> = r.get(7)?;
                // Its name only, till `indexed` puts it beside the picture.
                let alpha = match (r.get::<_, Option<String>>(12)?, r.get::<_, Option<String>>(13)?, r.get::<_, Option<Vec<u8>>>(14)?, r.get::<_, Option<Vec<u8>>>(15)?) {
                    (Some(name), Some(pix_fmt), Some(o), Some(s)) => Some(AlphaIndex {
                        path: PathBuf::from(name),
                        pix_fmt,
                        offsets: o.as_chunks::<8>().0.iter().map(|c| u64::from_le_bytes(*c)).collect(),
                        sizes: s.as_chunks::<4>().0.iter().map(|c| u32::from_le_bytes(*c)).collect(),
                        extradata: r.get::<_, Option<Vec<u8>>>(16)?.unwrap_or_default(),
                    }),
                    _ => None,
                };
                Ok(Indexed {
                    id,
                    path: PathBuf::from(r.get::<_, String>(0)?),
                    width: r.get(1)?,
                    height: r.get(2)?,
                    pix_fmt: r.get(3)?,
                    codec: decode::PictureCodec::of_profile(&r.get::<_, String>(18)?),
                    rate: (r.get(4)?, r.get(5)?),
                    color: (r.get(8)?, r.get(9)?, r.get(10)?),
                    camera: r.get::<_, Option<String>>(11)?.and_then(|j| serde_json::from_str(&j).ok()).unwrap_or_default(),
                    offsets: offsets.as_chunks::<8>().0.iter().map(|c| u64::from_le_bytes(*c)).collect(),
                    sizes: sizes.as_chunks::<4>().0.iter().map(|c| u32::from_le_bytes(*c)).collect(),
                    alpha,
                    still: r.get(17)?,
                    piece: None,
                    ident: match r.get::<_, String>(19)? {
                        h if h.is_empty() => String::new(),
                        h => format!("{h}|{}x{}|{}|{}|{}|{}", r.get::<_, u32>(1)?, r.get::<_, u32>(2)?, r.get::<_, String>(3)?, r.get::<_, String>(18)?, r.get::<_, i64>(20)?, r.get::<_, i64>(21)?),
                    },
                })
            },
        )?;
        // A piece: its frames put at their place in the whole's, the rest not there.
        if let Some((first, sample, frames)) = self.piece(id) {
            let pad = |v: &mut Vec<u64>, s: &mut Vec<u32>| {
                let lead = (first.max(0) as usize).min(frames.max(0) as usize);
                v.splice(0..0, std::iter::repeat_n(0, lead));
                s.splice(0..0, std::iter::repeat_n(0, lead));
                v.resize((frames.max(0) as usize).max(v.len()), 0);
                s.resize(v.len(), 0);
            };
            if !ix.offsets.is_empty() {
                pad(&mut ix.offsets, &mut ix.sizes);
            }
            if let Some(a) = &mut ix.alpha {
                pad(&mut a.offsets, &mut a.sizes);
            }
            ix.piece = Some((first, sample));
        }
        Ok(ix)
    }

    /// Media `id` as a piece of its whole, if its file is one: the whole's frame and
    /// sample its first are, and the whole's length in frames.
    pub fn piece(&self, id: i64) -> Option<(i64, i64, i64)> {
        self.conn
            .query_row("SELECT piece_first, piece_sample, frames FROM media WHERE id = ?1 AND piece_first IS NOT NULL", params![id], |r| Ok((r.get(0)?, r.get::<_, Option<i64>>(1)?.unwrap_or(0), r.get(2)?)))
            .ok()
    }

    /// Each sound track's channel role and name; empty for media cataloged before they
    /// were kept.
    pub fn channels(&self, id: i64) -> Result<Vec<crate::channels::Channel>> {
        let j: Option<String> = self.conn.query_row("SELECT channels FROM media WHERE id = ?1", params![id], |r| r.get(0))?;
        Ok(match j {
            Some(j) => serde_json::from_str(&j)?,
            None => Vec::new(),
        })
    }

    /// Where media `id` starts: to the sample if known, else by its start timecode.
    pub fn start(&self, id: i64) -> Result<Start> {
        Ok(self.conn.query_row("SELECT start_sample, timecode, rate_num, rate_den, drop_frame FROM media WHERE id = ?1", params![id], |r| {
            Ok(match r.get::<_, Option<i64>>(0)? {
                Some(s) => Start::Samples(s),
                None => Start::Timecode(r.get(1)?, (r.get(2)?, r.get(3)?), r.get(4)?),
            })
        })?)
    }

    /// Every job, oldest first.
    pub fn jobs(&self) -> Result<Vec<JobRow>> {
        let mut st = self.conn.prepare("SELECT id, state, source, note, seconds, media_id FROM jobs ORDER BY id")?;
        let rows = st.query_map([], |r| {
            Ok(JobRow { id: r.get(0)?, state: r.get(1)?, source: r.get(2)?, note: r.get(3)?, seconds: r.get(4)?, media: r.get(5)? })
        })?;
        Ok(rows.collect::<Result<_, _>>()?)
    }
}

/// The name a clip of a library's file takes (as the Project media tab names it):
/// the file it was ingested from, else (one put in the library's folder by hand, its own
/// source) its file's name without the library's number in front ("00012_").
pub fn clip_name(path: &Path, source: &Path) -> String {
    let stem = |p: &Path| p.file_stem().map(|s| s.to_string_lossy().into_owned()).unwrap_or_default();
    // A source written on another system: its own last part (a Windows path read on Linux
    // is otherwise all one name).
    let src = source.to_string_lossy();
    let named = locations::source_name(&src);
    if !source.as_os_str().is_empty() && named.as_deref() != path.file_name() {
        return named.map_or_else(|| stem(source), |n| stem(Path::new(&n)));
    }
    let s = stem(path);
    match s.split_once('_') {
        Some((n, rest)) if n.len() == 5 && n.bytes().all(|b| b.is_ascii_digit()) => rest.to_string(),
        _ => s,
    }
}

/// A new library id: 16 random bytes in hex, never a path (no `/`), so a media key's
/// library part says which it is.
pub fn new_id() -> Result<String> {
    let mut b = [0u8; 16];
    platform::random::fill(&mut b)?;
    Ok(b.iter().map(|x| format!("{x:02x}")).collect())
}

/// What a list of libraries shows of the one in `dir`, read without changing anything:
/// its id, its files where the catalog says they are, and the library's own values
/// (the project it was made for).
pub struct Glance {
    pub id: String,
    pub files: Vec<PathBuf>,
    pub info: std::collections::BTreeMap<String, String>,
}

/// The catalog at `at` opened to read with nothing written beside it. A read-only
/// connection still writes a log's index (-shm) and makes the files a closed catalog has
/// none of, so: with an index there, it is read as it is (readonly_shm: what the log holds
/// read without it changing); with none and no log, nobody has the catalog open and the file
/// is all of it (immutable); a log left with no index (a writer that stopped without closing)
/// can be read only by making its index, the one file then written.
fn read_without_writing(at: &Path) -> Option<Connection> {
    let beside = |end: &str| PathBuf::from(format!("{}{end}", at.display()));
    let how = if beside("-shm").exists() {
        "mode=ro&readonly_shm=1"
    } else if std::fs::metadata(beside("-wal")).map_or(true, |m| m.len() == 0) {
        "mode=ro&immutable=1"
    } else {
        "mode=ro"
    };
    // The path as a URI's: every byte but the unreserved ones and / escaped.
    let path: String = at
        .to_string_lossy()
        .bytes()
        .map(|b| if b.is_ascii_alphanumeric() || b"-._~/".contains(&b) { (b as char).to_string() } else { format!("%{b:02X}") })
        .collect();
    let flags = rusqlite::OpenFlags::SQLITE_OPEN_READ_ONLY | rusqlite::OpenFlags::SQLITE_OPEN_URI | rusqlite::OpenFlags::SQLITE_OPEN_NO_MUTEX;
    Connection::open_with_flags(format!("file:{path}?{how}"), flags).ok()
}

/// Whether the library at `dir` has the same media as file `p`, a file put by hand in
/// another library's folder: a row of the same file name whose file (where the library
/// keeps it, or the size it noted, if gone) is as big, and whose frames' places, if it has
/// them, are the file's. Its catalog is read only (as `glance`), so nothing is written there
/// (no folder made, no log switched, no schema or columns added), and only with the columns
/// every catalog has (one added since, missing from a catalog an older version wrote,
/// counts as unknown). Asked of every library this machine can read, opening each to write
/// wrote to each one's catalog: seconds of a busy drive. Some((the library's id if it has one, the media,
/// whether its own file is still where the library keeps it)), or None: no such media, or
/// the catalog away or unreadable.
pub fn same_media_in(dir: &Path, p: &Path) -> Option<(Option<String>, i64, bool)> {
    let name = p.file_name().map(|n| n.to_string_lossy().into_owned()).unwrap_or_default();
    let size = std::fs::metadata(p).ok()?.len();
    let conn = read_without_writing(&readable(dir)?)?;
    conn.busy_timeout(Duration::from_secs(30)).ok()?;
    // Only rows whose path ends in the name: the exact test is file_name's, below.
    let rows: Vec<(i64, String)> = conn
        .prepare("SELECT id, path FROM media WHERE substr(path, -length(?1)) = ?1")
        .ok()?
        .query_map([&name], |r| Ok((r.get(0)?, r.get(1)?)))
        .ok()?
        .collect::<Result<_, _>>()
        .ok()?;
    for (id, kept) in rows {
        if locations::file_name(&kept) != Some(name.as_str()) {
            continue;
        }
        let own = locations::resolve(&kept, dir);
        let here = own.as_ref().is_some_and(|o| o.exists());
        let sized = if here { own.as_ref().and_then(|o| std::fs::metadata(o).ok()).map(|m| m.len()) } else {
            conn.query_row("SELECT file_size FROM media WHERE id = ?1", params![id], |r| r.get::<_, Option<i64>>(0)).ok().flatten().map(|s| s as u64)
        };
        if sized.is_some_and(|s| s != size) {
            continue;
        }
        // Its frames' places, as read_indexed has them (a piece's put at their place in the
        // whole's): compared with the file's own.
        let Ok((o, s)) = conn.query_row("SELECT frame_offsets, frame_sizes FROM media WHERE id = ?1", params![id], |r| Ok((r.get::<_, Vec<u8>>(0)?, r.get::<_, Vec<u8>>(1)?))) else { continue };
        let mut offsets: Vec<u64> = o.as_chunks::<8>().0.iter().map(|c| u64::from_le_bytes(*c)).collect();
        let mut sizes: Vec<u32> = s.as_chunks::<4>().0.iter().map(|c| u32::from_le_bytes(*c)).collect();
        let piece = conn
            .query_row("SELECT piece_first, piece_sample, frames FROM media WHERE id = ?1 AND piece_first IS NOT NULL", params![id], |r| Ok((r.get::<_, i64>(0)?, r.get::<_, i64>(2)?)))
            .ok();
        if let (Some((first, frames)), false) = (piece, offsets.is_empty()) {
            let lead = (first.max(0) as usize).min(frames.max(0) as usize);
            offsets.splice(0..0, std::iter::repeat_n(0, lead));
            sizes.splice(0..0, std::iter::repeat_n(0, lead));
            offsets.resize((frames.max(0) as usize).max(offsets.len()), 0);
            sizes.resize(offsets.len(), 0);
        }
        if !offsets.is_empty() && !crate::mov::video_index(p).is_ok_and(|v| v.offsets == offsets && v.sizes == sizes) {
            continue;
        }
        let library = conn.query_row("SELECT value FROM library WHERE key = 'id'", [], |r| r.get::<_, String>(0)).ok();
        return Some((library, id, here));
    }
    None
}

pub fn glance(dir: &Path) -> Option<Glance> {
    let conn = Connection::open_with_flags(readable(dir)?, rusqlite::OpenFlags::SQLITE_OPEN_READ_ONLY).ok()?;
    let mut info = std::collections::BTreeMap::new();
    let mut q = conn.prepare("SELECT key, value FROM library").ok()?;
    for r in q.query_map([], |r| Ok((r.get::<_, String>(0)?, r.get::<_, String>(1)?))).ok()?.flatten() {
        info.insert(r.0, r.1);
    }
    let id = info.get("id")?.clone();
    let mut q = conn.prepare("SELECT path FROM media ORDER BY id").ok()?;
    let files = q.query_map([], |r| r.get::<_, String>(0)).ok()?.flatten().map(|kept| locations::resolve(&kept, dir).unwrap_or_else(|| PathBuf::from(&kept))).collect();
    Some(Glance { id, files, info })
}

/// Whether a library is in folder `library`: its catalog there, or on shared storage the
/// working copy here of a part this machine writes (its catalog is kept here until its
/// first publish: its folder there and its working copy here are the library).
pub fn is_there(library: &Path) -> bool {
    library.join("catalog.db").is_file() || (shared::is_shared(library) && library.is_dir() && work(library).join("catalog.db").is_file())
}

/// Folder `dir` in the library at `library` made if missing, only while the library is
/// there: a job queued for a library moved away, or on a drive unplugged, fails ("library
/// away") and is made again once it is back, never making an empty library where it was.
pub fn folder_in(library: &Path, dir: &Path) -> Result<()> {
    anyhow::ensure!(is_there(library), tx!("library away: no library at {library}", library = library.display()));
    std::fs::create_dir_all(dir)?;
    Ok(())
}

/// The id of the library in `dir`, read without changing anything; None if it has no
/// catalog or one from before libraries had ids.
pub fn read_id(dir: &Path) -> Option<String> {
    let conn = Connection::open_with_flags(readable(dir)?, rusqlite::OpenFlags::SQLITE_OPEN_READ_ONLY).ok()?;
    conn.query_row("SELECT value FROM library WHERE key = 'id'", [], |r| r.get(0)).ok()
}

/// One of the values the library in `dir` keeps about itself, read without changing
/// anything; None if it has no catalog or no such value.
pub fn read_info(dir: &Path, key: &str) -> Option<String> {
    let conn = Connection::open_with_flags(readable(dir)?, rusqlite::OpenFlags::SQLITE_OPEN_READ_ONLY).ok()?;
    conn.query_row("SELECT value FROM library WHERE key = ?1", [key], |r| r.get(0)).ok()
}

/// The media of the library in `dir`, each file's id and its path as kept, read without
/// changing anything.
pub fn read_kept(dir: &Path) -> Result<Vec<(i64, String)>> {
    let from = readable(dir).ok_or_else(|| anyhow::anyhow!(tx!("no catalog in {dir}", dir = dir.display())))?;
    let conn = Connection::open_with_flags(from, rusqlite::OpenFlags::SQLITE_OPEN_READ_ONLY)?;
    let mut q = conn.prepare("SELECT id, path FROM media ORDER BY id")?;
    let rows = q.query_map([], |r| Ok((r.get::<_, i64>(0)?, r.get::<_, String>(1)?)))?.collect::<std::result::Result<Vec<_>, _>>()?;
    Ok(rows)
}

/// A media file that is, in a copy, a piece of its whole: the whole's frame and sample
/// its first are, and the piece file's own frame index.
pub struct PieceRow {
    pub media: i64,
    pub first: i64,
    pub sample: i64,
    pub offsets: Vec<u64>,
    pub sizes: Vec<u32>,
    /// Its alpha element's, cut with it.
    pub alpha: Option<(Vec<u64>, Vec<u32>)>,
}

/// The proxy chunks of the library in `dir`, read without changing anything: each one's
/// media id, first parent frame, frames, and its file's path as kept (relative to the
/// library) with its alpha element's.
pub fn read_proxy_chunks(dir: &Path) -> Result<Vec<(i64, i64, i64, String, Option<String>)>> {
    let from = readable(dir).ok_or_else(|| anyhow::anyhow!(tx!("no catalog in {dir}", dir = dir.display())))?;
    let conn = Connection::open_with_flags(from, rusqlite::OpenFlags::SQLITE_OPEN_READ_ONLY)?;
    let has = |c: &str| conn.query_row("SELECT COUNT(*) FROM pragma_table_info('proxies') WHERE name = ?1", [c], |r| r.get::<_, i64>(0)).map(|n| n > 0);
    if !has("media_id")? {
        return Ok(Vec::new());
    }
    let alpha = if has("alpha_path")? { "alpha_path" } else { "NULL" };
    let mut q = conn.prepare(&format!("SELECT media_id, start, frames, path, {alpha} FROM proxies"))?;
    let rows = q.query_map([], |r| Ok((r.get(0)?, r.get(1)?, r.get(2)?, r.get(3)?, r.get(4)?)))?.collect::<std::result::Result<Vec<_>, _>>()?;
    Ok(rows)
}

/// The catalog of the library in `dir` written whole to file `into` (its log in it), the
/// library itself untouched and still in use. Then, in the copy: each of `moved` (a
/// media id, its path as kept there) given that path as a file of the library's own,
/// each of `info` set among the values the library keeps about itself, each of `pieces`
/// said to be one, and with `proxies` only the proxy chunks at those paths kept (the
/// others' files are not copied).
pub fn copy_whole(dir: &Path, into: &Path, moved: &[(i64, String)], info: &[(&str, &str)], pieces: &[PieceRow], proxies: Option<&[String]>) -> Result<()> {
    let from = readable(dir).ok_or_else(|| anyhow::anyhow!(tx!("no catalog in {dir}", dir = dir.display())))?;
    let _ = std::fs::remove_file(into);
    Connection::open_with_flags(&from, rusqlite::OpenFlags::SQLITE_OPEN_READ_ONLY)?.execute("VACUUM INTO ?1", [into.to_string_lossy()])?;
    let mut conn = Connection::open(into)?;
    conn.pragma_update(None, "journal_mode", "DELETE")?;
    let tx = conn.transaction()?;
    for (id, kept) in moved {
        tx.execute("UPDATE media SET path = ?2, in_place = 0 WHERE id = ?1", params![id, kept])?;
    }
    for (k, v) in info {
        tx.execute("INSERT OR REPLACE INTO library (key, value) VALUES (?1, ?2)", [k, v])?;
    }
    let has = |t: &str, c: &str| tx.query_row(&format!("SELECT COUNT(*) FROM pragma_table_info('{t}') WHERE name = ?1"), [c], |r| r.get::<_, i64>(0)).map(|n| n > 0);
    if !pieces.is_empty() && !has("media", "piece_first")? {
        tx.execute_batch("ALTER TABLE media ADD COLUMN piece_first INTEGER; ALTER TABLE media ADD COLUMN piece_sample INTEGER;")?;
    }
    let identity = has("media", "file_size")?;
    for p in pieces {
        let offsets: Vec<u8> = p.offsets.iter().flat_map(|o| o.to_le_bytes()).collect();
        let sizes: Vec<u8> = p.sizes.iter().flat_map(|o| o.to_le_bytes()).collect();
        tx.execute("UPDATE media SET piece_first = ?2, piece_sample = ?3, frame_offsets = ?4, frame_sizes = ?5 WHERE id = ?1", params![p.media, p.first, p.sample, offsets, sizes])?;
        if let Some((o, s)) = &p.alpha {
            let offsets: Vec<u8> = o.iter().flat_map(|o| o.to_le_bytes()).collect();
            let sizes: Vec<u8> = s.iter().flat_map(|o| o.to_le_bytes()).collect();
            tx.execute("UPDATE media SET alpha_offsets = ?2, alpha_sizes = ?3 WHERE id = ?1", params![p.media, offsets, sizes])?;
        }
        if identity {
            tx.execute("UPDATE media SET file_size = NULL, index_hash = NULL WHERE id = ?1", params![p.media])?;
        }
    }
    if let Some(kept) = proxies
        && has("proxies", "media_id")?
    {
        tx.execute_batch("CREATE TEMP TABLE kept_proxies (path TEXT PRIMARY KEY)")?;
        for path in kept {
            tx.execute("INSERT OR IGNORE INTO kept_proxies (path) VALUES (?1)", [path])?;
        }
        tx.execute("DELETE FROM proxies WHERE path NOT IN (SELECT path FROM kept_proxies)", [])?;
        tx.execute_batch("DROP TABLE kept_proxies")?;
    }
    tx.commit()?;
    Ok(())
}

// Catalogs on shared storage.

/// This machine's id and name, as the engine knows them: a part on shared storage is
/// written only by the machine its catalog names (`machine_id`). One naming none (from
/// before parts had writers) is taken by the first machine to open it for writing.
static MACHINE: OnceLock<(String, String)> = OnceLock::new();

/// Say which machine this is (its id, and its name as parts show it), once, before any
/// catalog is opened.
pub fn set_machine(id: &str, name: &str) {
    let _ = MACHINE.set((id.to_string(), name.to_string()));
}

/// Where this machine works on the shared part in `library`: a folder in the cache
/// holding its copy (`catalog.db`) and `published` (Published).
fn work(library: &Path) -> PathBuf {
    let abs = std::path::absolute(library).unwrap_or_else(|_| library.to_path_buf());
    shared::cache_root().join("catalogs").join(format!("{:016x}", shared::fnv(abs.as_os_str().as_encoded_bytes())))
}

/// What `published` says, as of the last publish or fetch: the part's folder, the
/// shared file's stamp, and the copy's (its file and log).
#[derive(serde::Serialize, serde::Deserialize)]
struct Published {
    library: PathBuf,
    shared: Option<(u64, i64)>,
    copy: Vec<Option<(u64, i64)>>,
    /// What was published, by its contents (shared::fnv): a shared file whose stamp moved
    /// but whose contents are these is the one published from here. Older records have none.
    #[serde(default)]
    hash: Option<u64>,
}

fn copy_stamp(work: &Path) -> Vec<Option<(u64, i64)>> {
    ["catalog.db", "catalog.db-wal"].iter().map(|f| shared::stamp(&work.join(f))).collect()
}

/// Whether the copy here holds work not yet published: its file or its log changed since
/// `published` (an empty log, as SQLite leaves one, is no work).
fn unpublished(published: &[Option<(u64, i64)>], now: &[Option<(u64, i64)>]) -> bool {
    let plain = |s: &[Option<(u64, i64)>]| -> Vec<Option<(u64, i64)>> { s.iter().map(|x| x.filter(|(len, _)| *len > 0)).collect() };
    let (a, b) = (plain(published), plain(now));
    // The file itself by size and time; the log by whether it holds anything, and what.
    a != b
}

fn read_published(work: &Path) -> Option<Published> {
    serde_json::from_str(&std::fs::read_to_string(work.join("published")).ok()?).ok()
}

fn keep_published(work: &Path, s: &Published) -> std::io::Result<()> {
    shared::write_whole(&work.join("published"), serde_json::to_string(s).unwrap_or_default().as_bytes())
}

/// The machine that writes the part in `library`, if it is on shared storage and not
/// written here (by its name in the part, else "another machine"); None: this one may.
pub fn written_elsewhere(library: &Path) -> Option<String> {
    if !shared::is_shared(library) || !library.join("catalog.db").exists() || writes_here(library) {
        return None;
    }
    let copy = shared::local(&library.join("catalog.db"))?;
    let name: Option<String> = Connection::open_with_flags(&copy, rusqlite::OpenFlags::SQLITE_OPEN_READ_ONLY)
        .ok()
        .and_then(|c| c.query_row("SELECT value FROM library WHERE key = 'machine'", [], |r| r.get(0)).ok());
    Some(name.unwrap_or_else(|| "another machine".into()))
}

/// Whether this machine writes the shared part in `library`.
fn writes_here(library: &Path) -> bool {
    let w = work(library);
    // Last published from here and unchanged since: ours.
    if w.join("catalog.db").exists() && read_published(&w).is_some_and(|p| p.shared.is_some() && p.shared == shared::stamp(&library.join("catalog.db"))) {
        return true;
    }
    // No catalog there at all (a new part): this machine's to write. One that can't be
    // read just now (the share answering badly) is taken for another machine's: read
    // only, where taking it for ours could publish over its writer's.
    let shared_file = library.join("catalog.db");
    match std::fs::metadata(&shared_file) {
        Err(e) if e.kind() == std::io::ErrorKind::NotFound => return true,
        Err(_) => return false,
        Ok(_) => {}
    }
    let Some(copy) = shared::local(&shared_file) else { return false };
    let Ok(c) = Connection::open_with_flags(&copy, rusqlite::OpenFlags::SQLITE_OPEN_READ_ONLY) else { return false };
    let named: Option<String> = match c.query_row("SELECT value FROM library WHERE key = 'machine_id'", [], |r| r.get(0)).optional() {
        Ok(n) => n,
        // A catalog from before parts named their machine (no such table yet) names none.
        Err(rusqlite::Error::SqliteFailure(_, Some(m))) if m.contains("no such table") => None,
        Err(_) => return false,
    };
    named.is_none_or(|m| MACHINE.get().is_some_and(|(me, _)| *me == m))
}

/// The copy here of the shared part in `library` that this machine writes, fetched
/// first if there is none yet or the shared file changed since this machine last
/// published it (put back by hand, say).
fn fetch(library: &Path) -> Result<PathBuf> {
    let w = work(library);
    let db = w.join("catalog.db");
    let from = library.join("catalog.db");
    let fresh = || db.exists() && read_published(&w).is_some_and(|p| p.shared == shared::stamp(&from));
    if fresh() {
        return Ok(db);
    }
    std::fs::create_dir_all(&w)?;
    // Other processes here work on the same copy: one fetches or publishes at a time.
    let t0 = Instant::now();
    let _held = shared::Brief::take(&db, Duration::from_secs(10))?;
    if t0.elapsed() >= SLOW {
        eprintln!("slow: opening the catalog in {} waited {:.2} s for its turn (a publish or a fetch under way)", library.display(), t0.elapsed().as_secs_f64());
    }
    if fresh() {
        return Ok(db);
    }
    // Its stamp moved, but did the shared file change? A NAS can settle a file's time a
    // little after it is written over SMB (34 ms on a QNAP), and
    // taking that for a change fetched the shared file over this machine's work every
    // time, losing jobs claimed and finished and media taken in since the last publish.
    if db.exists()
        && let Some(mut p) = read_published(&w)
    {
        if p.hash.is_some() && std::fs::read(&from).ok().map(|b| shared::fnv(&b)) == p.hash {
            p.shared = shared::stamp(&from);
            keep_published(&w, &p)?;
            return Ok(db);
        }
        // Only this machine writes this part: work here not yet published is never
        // thrown away. It is kept, and published over the shared file next.
        if unpublished(&p.copy, &copy_stamp(&w)) {
            eprintln!("{}: the shared catalog changed, but this machine has work not yet published there: kept, and published over it", library.display());
            p.shared = shared::stamp(&from);
            keep_published(&w, &p)?;
            return Ok(db);
        }
    }
    if shared::stamp(&from).is_some() {
        if db.exists() {
            eprintln!("{}: the shared catalog changed somewhere else; fetching it again", library.display());
        }
        let tmp = w.join(".fetch.db");
        std::fs::copy(&from, &tmp)?;
        for f in ["catalog.db-wal", "catalog.db-shm"] {
            let _ = std::fs::remove_file(w.join(f));
        }
        std::fs::rename(&tmp, &db)?;
    }
    let hash = std::fs::read(&from).ok().map(|b| shared::fnv(&b));
    keep_published(&w, &Published { library: library.to_path_buf(), shared: shared::stamp(&from), copy: copy_stamp(&w), hash })?;
    Ok(db)
}

/// Where a catalog in `dir` is read from without changing it: this machine's copy of
/// a part it writes, else what `shared::local` gives.
fn readable(dir: &Path) -> Option<PathBuf> {
    let from = dir.join("catalog.db");
    if shared::is_shared(dir) && writes_here(dir) {
        let w = work(dir).join("catalog.db");
        if w.exists() {
            return Some(w);
        }
    }
    shared::local(&from)
}

/// The files whose change times say the catalog in `dir` changed: its own and its log,
/// and this machine's copy of a shared part it writes.
pub fn change_files(dir: &Path) -> Vec<PathBuf> {
    let mut v = vec![dir.join("catalog.db"), dir.join("catalog.db-wal")];
    if shared::is_shared(dir) {
        let w = work(dir);
        v.extend([w.join("catalog.db"), w.join("catalog.db-wal")]);
    }
    v
}

/// Shared parts this process writes, each with when its copy was first seen changed
/// since publishing and how it looked then.
static WATCHED: Mutex<Option<HashMap<PathBuf, Option<(Instant, Vec<Option<(u64, i64)>>)>>>> = Mutex::new(None);

/// A change is published once its copy stays the same for a look (a second), or after
/// this long however busy it is.
const LATEST: Duration = Duration::from_secs(5);

/// When each part's last publish ended and how long it took. A big catalog (a feature's
/// dailies: over a hundred megabytes) takes seconds to put on a NAS whole, and whoever
/// opens the catalog meanwhile waits for it: a part is published again no sooner than
/// PUBLISH_SHARE times what its last publish took, so a long ingest spends at most that
/// share of its time waiting on publishes. A small catalog's wait is too short to notice.
static TOOK: Mutex<Option<HashMap<PathBuf, (Instant, Duration)>>> = Mutex::new(None);
const PUBLISH_SHARE: u32 = 10;

/// Whether a part whose last publish ended `ago` and took `took` may be published again.
fn rested(last: Option<(Duration, Duration)>) -> bool {
    last.is_none_or(|(ago, took)| ago >= took * PUBLISH_SHARE)
}

/// Publish the part in `library` as its copy changes, from a thread that looks once a
/// second.
fn watch(library: &Path) {
    if shared::in_passed_over(library) {
        return; // a snapshot's copy is read-only: never published back (shared::passed_over)
    }
    let mut w = WATCHED.lock().unwrap();
    let first = w.is_none();
    w.get_or_insert_with(HashMap::new).entry(library.to_path_buf()).or_insert(None);
    if first {
        let _ = std::thread::Builder::new().name("publish-catalogs".into()).spawn(|| {
            loop {
                std::thread::sleep(Duration::from_secs(1));
                publish_due(false);
            }
        });
    }
}

/// Publish every watched part whose copy changed: those settled or waiting since
/// LATEST, or all of them (`now`).
fn publish_due(now: bool) {
    let libs: Vec<PathBuf> = WATCHED.lock().unwrap().as_ref().map(|w| w.keys().cloned().collect()).unwrap_or_default();
    for lib in libs {
        let w = work(&lib);
        let cur = copy_stamp(&w);
        // (an empty log, as opening the catalog leaves one, is no change: taken as one, a
        // feature's catalog was put on the share whole each time its project was opened)
        if read_published(&w).is_some_and(|p| !unpublished(&p.copy, &cur)) {
            WATCHED.lock().unwrap().as_mut().unwrap().insert(lib, None);
            continue;
        }
        let due = {
            let mut g = WATCHED.lock().unwrap();
            let seen = g.as_mut().unwrap().entry(lib.clone()).or_insert(None);
            match seen {
                _ if now => true,
                None => {
                    *seen = Some((Instant::now(), cur.clone()));
                    false
                }
                Some((since, last)) => {
                    let settled = *last == cur;
                    *last = cur.clone();
                    (settled || since.elapsed() >= LATEST) && rested(TOOK.lock().unwrap().as_ref().and_then(|t| t.get(&lib)).map(|(at, took)| (at.elapsed(), *took)))
                }
            }
        };
        if due {
            let t0 = Instant::now();
            match publish(&lib) {
                Ok(()) => {
                    TOOK.lock().unwrap().get_or_insert_with(HashMap::new).insert(lib.clone(), (Instant::now(), t0.elapsed()));
                    WATCHED.lock().unwrap().as_mut().unwrap().insert(lib, None);
                }
                // Read-only storage (a snapshot, a share mounted read-only) never takes it:
                // said once, then let go of, not tried again every second.
                Err(e) if shared::read_only_error(e.as_ref()) => {
                    eprintln!("the catalog in {} is on read-only storage: changes made here aren't published back (let go of)", lib.display());
                    WATCHED.lock().unwrap().as_mut().unwrap().remove(&lib);
                }
                Err(e) => eprintln!("publishing the catalog in {}: {e:#}", lib.display()),
            }
        }
    }
}

/// Put this machine's copy of the part in `library` back on shared storage whole: a
/// consistent snapshot of it, in one file with no log, renamed in.
fn publish(library: &Path) -> Result<()> {
    let t0 = Instant::now();
    let w = work(library);
    let db = w.join("catalog.db");
    let _held = shared::Brief::take(&db, Duration::from_secs(10))?;
    let waited = t0.elapsed();
    let before = copy_stamp(&w);
    let tmp = w.join(".publish.db");
    let _ = std::fs::remove_file(&tmp);
    Connection::open_with_flags(&db, rusqlite::OpenFlags::SQLITE_OPEN_READ_ONLY)?.execute("VACUUM INTO ?1", [tmp.to_string_lossy()])?;
    Connection::open(&tmp)?.pragma_update(None, "journal_mode", "DELETE")?;
    let to = library.join("catalog.db");
    let hash = std::fs::read(&tmp).ok().map(|b| shared::fnv(&b));
    let made = t0.elapsed();
    shared::publish(&tmp, &to)?;
    let _ = std::fs::remove_file(&tmp);
    keep_published(&w, &Published { library: library.to_path_buf(), shared: shared::stamp(&to), copy: before, hash })?;
    if t0.elapsed() >= SLOW {
        eprintln!(
            "slow: publishing the catalog in {} took {:.2} s (waiting its turn {:.2}, the snapshot {:.2}, putting it there {:.2})",
            library.display(),
            t0.elapsed().as_secs_f64(),
            waited.as_secs_f64(),
            (made - waited).as_secs_f64(),
            (t0.elapsed() - made).as_secs_f64()
        );
    }
    Ok(())
}

/// A step on a shared catalog said when it takes this long.
const SLOW: Duration = Duration::from_secs(1);

/// Publish every shared part this process changed, at once: before it exits.
pub fn publish_all() {
    publish_due(true);
}

/// Before the folder of the part in `library` is moved: on shared storage, its copy here
/// published now and let go of, so the part's catalog is whole where it goes and the
/// copy is fetched afresh from there. Elsewhere, nothing.
pub fn letting_go(library: &Path) -> Result<()> {
    if !shared::is_shared(library) || !writes_here(library) {
        return Ok(());
    }
    let w = work(library);
    if w.join("catalog.db").exists() && read_published(&w).is_none_or(|p| p.copy != copy_stamp(&w)) {
        publish(library)?;
    }
    if let Some(m) = WATCHED.lock().unwrap().as_mut() {
        m.remove(library);
    }
    let _ = std::fs::remove_dir_all(&w);
    Ok(())
}

/// Publish copies left changed by a process that ended first (killed, say): at start.
pub fn publish_left() {
    let Ok(rd) = std::fs::read_dir(shared::cache_root().join("catalogs")) else { return };
    for e in rd.flatten() {
        if let Some(p) = read_published(&e.path())
            && p.copy != copy_stamp(&e.path())
            && p.library.is_dir()
            && !shared::in_passed_over(&p.library)
            && writes_here(&p.library)
        {
            watch(&p.library);
        }
    }
}

/// The library folder `p` is inside (the nearest folder above it with a catalog).
pub fn library_holding(p: &Path) -> Option<PathBuf> {
    p.ancestors().skip(1).find(|d| d.join("catalog.db").exists()).map(Path::to_path_buf)
}

/// Every file under `dir` (none if it isn't there).
fn walk(dir: &Path) -> Vec<PathBuf> {
    let mut out = Vec::new();
    for e in std::fs::read_dir(dir).into_iter().flatten().flatten() {
        let p = e.path();
        if p.is_dir() {
            out.extend(walk(&p));
        } else {
            out.push(p);
        }
    }
    out
}

/// The `samples` column read: each sound track's length, if measured.
fn samples_of(v: Option<String>) -> Option<Vec<i64>> {
    v.and_then(|t| serde_json::from_str(&t).ok())
}

#[cfg(test)]
mod publish_tests {
    use super::*;

    #[test]
    fn a_folder_in_a_library_gone_is_not_made() {
        // As the proxy maker makes a chunk's folder: a library moved away (or its drive
        // unplugged) while the job waited makes nothing where it was.
        let root = std::env::temp_dir().join(format!("editbrain-folder-in-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&root);
        let (was, now) = (root.join("a"), root.join("b"));
        drop(Catalog::open(&was).unwrap());
        folder_in(&was, &was.join("proxies").join("1").join("half-lb")).expect("there: made");
        assert!(was.join("proxies").join("1").join("half-lb").is_dir());
        std::fs::rename(&was, &now).unwrap();
        let e = folder_in(&was, &was.join("proxies").join("2").join("half-lb")).expect_err("moved away");
        assert!(format!("{e:#}").contains("library away"), "said as the library being away: {e:#}");
        assert!(!was.exists(), "nothing made where it was");
        let _ = std::fs::remove_dir_all(&root);
    }

    #[test]
    fn a_library_gone_is_not_made_again_by_work_on_it() {
        let root = std::env::temp_dir().join(format!("editbrain-catalog-gone-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&root);
        let (was, now) = (root.join("a"), root.join("b"));
        let id = Catalog::open(&was).unwrap().id().unwrap();
        assert_eq!(Catalog::open_existing(&was).unwrap().id().unwrap(), id, "there: opened as it is");
        std::fs::rename(&was, &now).unwrap();
        assert!(Catalog::open_existing(&was).is_err(), "moved away: refused");
        assert!(!was.exists(), "and nothing made where it was");
        assert_eq!(Catalog::open_existing(&now).unwrap().id().unwrap(), id, "where it is now: the same library");
        let _ = std::fs::remove_dir_all(&root);
    }

    #[test]
    fn another_library_is_asked_about_a_stray_without_a_byte_written_to_it() {
        let root = std::env::temp_dir().join(format!("editbrain-same-media-in-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&root);
        std::fs::create_dir_all(&root).unwrap();
        let stray = root.join("clip.mov");
        std::fs::write(&stray, vec![7u8; 1000]).unwrap();
        // What is beside a catalog, and when each last changed.
        let beside = |dir: &Path| -> Vec<(String, Option<std::time::SystemTime>)> {
            let mut v: Vec<_> = std::fs::read_dir(dir).unwrap().flatten().map(|e| (e.file_name().to_string_lossy().into_owned(), e.metadata().ok().and_then(|m| m.modified().ok()))).collect();
            v.sort();
            v
        };
        let pause = || std::thread::sleep(Duration::from_millis(1100));

        // A catalog an older version wrote: only the columns every catalog has, a row of the
        // stray's name and no frame index, and no id. Closed: no log, no index beside it.
        let old = root.join("old");
        std::fs::create_dir_all(&old).unwrap();
        {
            let c = Connection::open(old.join("catalog.db")).unwrap();
            c.execute_batch(
                "PRAGMA journal_mode=WAL; CREATE TABLE library (key TEXT PRIMARY KEY, value TEXT NOT NULL);
                 CREATE TABLE media (id INTEGER PRIMARY KEY, path TEXT NOT NULL UNIQUE, frame_offsets BLOB NOT NULL, frame_sizes BLOB NOT NULL);
                 INSERT INTO media (id, path, frame_offsets, frame_sizes) VALUES (3, 'media/clip.mov', x'', x'');",
            )
            .unwrap();
        }
        let was = beside(&old);
        assert_eq!(was.iter().map(|f| f.0.as_str()).collect::<Vec<_>>(), ["catalog.db"], "closed: the catalog alone");
        pause();
        assert_eq!(same_media_in(&old, &stray), Some((None, 3, false)), "found in an older catalog: no id, its own file gone");
        assert_eq!(same_media_in(&old, &root.join("other.mov")), None, "a file of another name: none");
        assert_eq!(beside(&old), was, "nothing made or changed beside a closed catalog");

        // A catalog open in another process meanwhile (as a library's engine holds it): its
        // log and the log's index there, neither changed by the asking.
        let open = root.join("open");
        let held = Catalog::open(&open).unwrap();
        let id = held.id().unwrap();
        held.conn.execute(
            "INSERT INTO media (path, source, source_hash, in_place, width, height, pix_fmt, profile, rate_num, rate_den, frames, timecode, drop_frame,
               primaries, transfer, matrix, audio_tracks, deinterlaced, frame_offsets, frame_sizes)
             VALUES ('media/clip.mov', '', '', 0, 1, 1, '', '', 1, 1, 0, '', 0, 0, 0, 0, 0, 0, x'', x'')",
            [],
        )
        .unwrap();
        let media = held.conn.last_insert_rowid();
        std::fs::write(open.join("media").join("clip.mov"), vec![7u8; 1000]).unwrap();
        let was = beside(&open);
        assert!(was.iter().any(|f| f.0 == "catalog.db-shm"), "held: its log's index there ({was:?})");
        pause();
        assert_eq!(same_media_in(&open, &stray), Some((Some(id), media, true)), "found in a catalog held open, with its id; its own file there");
        assert_eq!(beside(&open), was, "nothing made or changed beside a catalog held open");
        drop(held);

        // A library away: none, nothing made where it was.
        let away = root.join("away");
        assert_eq!(same_media_in(&away, &stray), None, "a library away: none");
        assert!(!away.exists(), "and nothing made where it was");
        let _ = std::fs::remove_dir_all(&root);
    }

    #[test]
    fn a_part_rests_ten_times_its_last_publish_before_the_next() {
        let s = Duration::from_secs;
        assert!(rested(None), "never published: at once");
        assert!(!rested(Some((s(20), s(4)))), "a 4 s publish 20 s ago: not yet");
        assert!(rested(Some((s(40), s(4)))), "40 s ago: now");
        assert!(rested(Some((Duration::from_millis(300), Duration::from_millis(20)))), "a small catalog's rest is too short to notice");
    }
}
