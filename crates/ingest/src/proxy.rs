//! Proxies: smaller DNxHR copies of a cataloged clip, kept in its library beside it.
//!
//! A proxy is never separate media. It belongs to its parent: frame N of a proxy is
//! frame N of the parent, its color tags are the parent's, and its sound is always the
//! parent's (a proxy has none). Proxies are made in chunks of `CHUNK` parent frames on a
//! fixed grid, so the frames around a playhead can be made first and edits never make
//! one stale; a clip's proxies only grow. Each chunk is encoded from the parent's own
//! frame packets, read through its frame index and piped to FFmpeg at the lowest CPU
//! priority, so its frames are the parent's frames by construction.
//!
//! A proxy is rebuilt only when its parent's content changes, judged by the parent
//! file's size plus a hash of its frame index: copying or relinking a parent keeps its
//! proxies. Proxies are removed only when asked, or when their parent has changed.
//!
//! A parent with an alpha element gives each chunk one too (`<start>.alpha.mov` beside
//! it): its alpha decoded exactly, area-averaged to the proxy's size and kept lossless.

use text::tx;
use std::fs::File;
use std::io::Write;
use platform::fs::ReadAt;
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::sync::atomic::{AtomicBool, AtomicI32, Ordering};
use std::time::Instant;

use anyhow::{Context, Result, bail, ensure};
use platform::process::Signal;
use rusqlite::{OptionalExtension, params};

use crate::catalog::{AlphaIndex, Catalog, Indexed};
use crate::mov;

/// Parent frames per chunk: 4 seconds at 23.976.
pub const CHUNK: i64 = 96;

/// DNxHR will not encode a picture smaller than this.
const MIN_SIZE: (u32, u32) = (256, 120);

#[derive(Clone, Copy, Debug, PartialEq, Eq, PartialOrd, Ord, Hash)]
pub enum Size {
    Full,
    Half,
    Quarter,
    Eighth,
}

impl Size {
    pub const ALL: [Size; 4] = [Size::Full, Size::Half, Size::Quarter, Size::Eighth];

    pub fn divisor(self) -> u32 {
        match self {
            Size::Full => 1,
            Size::Half => 2,
            Size::Quarter => 4,
            Size::Eighth => 8,
        }
    }

    pub fn name(self) -> &'static str {
        match self {
            Size::Full => "full",
            Size::Half => "half",
            Size::Quarter => "quarter",
            Size::Eighth => "eighth",
        }
    }

    pub fn parse(s: &str) -> Result<Size> {
        Size::ALL.into_iter().find(|z| z.name() == s).with_context(|| tx!("proxy size {s:?} is not one of full, half, quarter, eighth"))
    }

    /// The picture size of this proxy of a parent, rounded down to an even width (for
    /// 4:2:2), or an error if DNxHR cannot make one that small.
    pub fn dims(self, parent: (u32, u32)) -> Result<(u32, u32)> {
        let d = self.divisor();
        let (w, h) = (parent.0 / d / 2 * 2, parent.1 / d);
        if w < MIN_SIZE.0 || h < MIN_SIZE.1 {
            bail!(if self == Size::Eighth {
                tx!("an {name} proxy of {width}x{height} would be {w}x{h}, smaller than DNxHR's least, {least_width}x{least_height}", name = self.name(), width = parent.0, height = parent.1, least_width = MIN_SIZE.0, least_height = MIN_SIZE.1)
            } else {
                tx!("a {name} proxy of {width}x{height} would be {w}x{h}, smaller than DNxHR's least, {least_width}x{least_height}", name = self.name(), width = parent.0, height = parent.1, least_width = MIN_SIZE.0, least_height = MIN_SIZE.1)
            });
        }
        Ok((w, h))
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, PartialOrd, Ord, Hash)]
pub enum Profile {
    Lb,
    Sq,
    Hq,
    Hqx,
    P444,
}

impl Profile {
    pub const ALL: [Profile; 5] = [Profile::Lb, Profile::Sq, Profile::Hq, Profile::Hqx, Profile::P444];

    pub fn name(self) -> &'static str {
        match self {
            Profile::Lb => "lb",
            Profile::Sq => "sq",
            Profile::Hq => "hq",
            Profile::Hqx => "hqx",
            Profile::P444 => "444",
        }
    }

    pub fn parse(s: &str) -> Result<Profile> {
        Profile::ALL.into_iter().find(|p| p.name() == s).with_context(|| tx!("proxy profile {s:?} is not one of lb, sq, hq, hqx, 444"))
    }

    fn ffmpeg(self) -> (&'static str, &'static str) {
        match self {
            Profile::Lb => ("dnxhr_lb", "yuv422p"),
            Profile::Sq => ("dnxhr_sq", "yuv422p"),
            Profile::Hq => ("dnxhr_hq", "yuv422p"),
            Profile::Hqx => ("dnxhr_hqx", "yuv422p10le"),
            Profile::P444 => ("dnxhr_444", "yuv444p10le"),
        }
    }
}

/// One kind of proxy: a size and a profile. The default is half-size LB.
#[derive(Clone, Copy, Debug, PartialEq, Eq, PartialOrd, Ord, Hash)]
pub struct Spec {
    pub size: Size,
    pub profile: Profile,
}

impl Default for Spec {
    fn default() -> Spec {
        Spec { size: Size::Half, profile: Profile::Lb }
    }
}

impl std::fmt::Display for Spec {
    fn fmt(&self, f: &mut std::fmt::Formatter) -> std::fmt::Result {
        write!(f, "{}-{}", self.size.name(), self.profile.name())
    }
}

impl std::str::FromStr for Spec {
    type Err = anyhow::Error;

    /// "half", "half-lb", "quarter-sq": the profile defaults to LB.
    fn from_str(s: &str) -> Result<Spec> {
        let (size, profile) = s.split_once('-').unwrap_or((s, "lb"));
        Ok(Spec { size: Size::parse(size)?, profile: Profile::parse(profile)? })
    }
}

/// What a parent's content is judged by: its file's size and a hash of its frame index.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Identity {
    pub size: u64,
    pub index_hash: String,
}

pub fn index_hash(offsets: &[u64], sizes: &[u32]) -> String {
    let mut h = blake3::Hasher::new();
    for o in offsets {
        h.update(&o.to_le_bytes());
    }
    for s in sizes {
        h.update(&s.to_le_bytes());
    }
    h.finalize().to_hex().to_string()
}

/// The parent file's identity as it is on disk now, and its frame index.
pub fn identity_on_disk(path: &Path) -> Result<(Identity, mov::VideoIndex)> {
    let size = std::fs::metadata(path).with_context(|| tx!("{path} is offline", path = path.display()))?.len();
    let ix = mov::video_index(path)?;
    Ok((Identity { size, index_hash: index_hash(&ix.offsets, &ix.sizes) }, ix))
}

/// One made chunk, as stored.
#[derive(Clone, Debug)]
pub struct Chunk {
    pub media: i64,
    pub spec: Spec,
    /// The parent frame it starts at (a multiple of CHUNK) and how many it holds.
    pub start: i64,
    pub frames: i64,
    pub path: PathBuf,
    pub width: u32,
    pub height: u32,
    pub pix_fmt: String,
    pub offsets: Vec<u64>,
    pub sizes: Vec<u32>,
    pub bytes: u64,
    /// Its alpha element (its path relative to the library), for a parent with one.
    pub alpha: Option<AlphaIndex>,
}

const SCHEMA: &str = "
CREATE TABLE IF NOT EXISTS proxies (
    media_id      INTEGER NOT NULL REFERENCES media(id),
    size          TEXT NOT NULL,
    profile       TEXT NOT NULL,
    start         INTEGER NOT NULL,   -- first parent frame
    frames        INTEGER NOT NULL,
    path          TEXT NOT NULL,      -- relative to the library
    width         INTEGER NOT NULL,
    height        INTEGER NOT NULL,
    pix_fmt       TEXT NOT NULL,
    frame_offsets BLOB NOT NULL,
    frame_sizes   BLOB NOT NULL,
    bytes         INTEGER NOT NULL,
    parent_size   INTEGER NOT NULL,   -- the parent's identity when it was made
    parent_index  TEXT NOT NULL,
    seconds       REAL NOT NULL,
    created       TEXT NOT NULL DEFAULT (datetime('now')),
    PRIMARY KEY (media_id, size, profile, start)
);
";

fn blob64(v: &[u64]) -> Vec<u8> {
    v.iter().flat_map(|o| o.to_le_bytes()).collect()
}

fn blob32(v: &[u32]) -> Vec<u8> {
    v.iter().flat_map(|o| o.to_le_bytes()).collect()
}

impl Catalog {
    /// Add what proxies need to a catalog made before them: the proxies table, and each
    /// parent's identity.
    pub fn ensure_proxies(&self) -> Result<()> {
        self.conn.execute_batch(SCHEMA)?;
        let cols: Vec<String> = self.conn.prepare("SELECT name FROM pragma_table_info('media')")?.query_map([], |r| r.get(0))?.collect::<Result<_, _>>()?;
        if !cols.iter().any(|c| c == "file_size") {
            self.conn.execute_batch("ALTER TABLE media ADD COLUMN file_size INTEGER; ALTER TABLE media ADD COLUMN index_hash TEXT;")?;
        }
        let cols: Vec<String> = self.conn.prepare("SELECT name FROM pragma_table_info('proxies')")?.query_map([], |r| r.get(0))?.collect::<Result<_, _>>()?;
        if !cols.iter().any(|c| c == "alpha_path") {
            self.conn.execute_batch(
                "ALTER TABLE proxies ADD COLUMN alpha_path TEXT; ALTER TABLE proxies ADD COLUMN alpha_pix_fmt TEXT;
                 ALTER TABLE proxies ADD COLUMN alpha_offsets BLOB; ALTER TABLE proxies ADD COLUMN alpha_sizes BLOB;
                 ALTER TABLE proxies ADD COLUMN alpha_extra BLOB;",
            )?;
        }
        Ok(())
    }

    /// The identity recorded for a parent, filling it in from the catalog's own index
    /// and the file's size the first time.
    pub fn identity(&self, media: i64) -> Result<Identity> {
        self.ensure_proxies()?;
        let got: (Option<i64>, Option<String>) =
            self.conn.query_row("SELECT file_size, index_hash FROM media WHERE id = ?1", params![media], |r| Ok((r.get(0)?, r.get(1)?)))?;
        if let (Some(size), Some(index_hash)) = got {
            return Ok(Identity { size: size as u64, index_hash });
        }
        let ix = self.indexed(media)?;
        let id = Identity { size: std::fs::metadata(&ix.path)?.len(), index_hash: index_hash(&ix.offsets, &ix.sizes) };
        self.conn.execute("UPDATE media SET file_size = ?2, index_hash = ?3 WHERE id = ?1", params![media, id.size as i64, id.index_hash])?;
        Ok(id)
    }

    /// Look at the parent file as it is now. If its content has changed (a new size or
    /// frame index), take the new index into the catalog, remove every proxy made from
    /// the old one, and say how many went. Copying or relinking keeps them.
    pub fn check_parent(&self, library: &Path, media: i64) -> Result<usize> {
        // A piece of its whole is not the file its proxies were made from, and is never
        // taken for a changed one.
        if self.piece(media).is_some() {
            return Ok(0);
        }
        let was = self.identity(media)?;
        let path = self.indexed(media)?.path;
        let (now, ix) = identity_on_disk(&path)?;
        if now == was {
            return Ok(0);
        }
        self.conn.execute(
            "UPDATE media SET file_size = ?2, index_hash = ?3, frame_offsets = ?4, frame_sizes = ?5, frames = ?6 WHERE id = ?1",
            params![media, now.size as i64, now.index_hash, blob64(&ix.offsets), blob32(&ix.sizes), ix.offsets.len() as i64],
        )?;
        let stale: Vec<Chunk> = self.chunks(media)?;
        for c in &stale {
            let _ = std::fs::remove_file(library.join(&c.path));
            if let Some(a) = &c.alpha {
                let _ = std::fs::remove_file(library.join(&a.path));
            }
        }
        self.conn.execute("DELETE FROM proxies WHERE media_id = ?1", params![media])?;
        Ok(stale.len())
    }

    /// Every made chunk of a clip, by spec then start.
    pub fn chunks(&self, media: i64) -> Result<Vec<Chunk>> {
        self.ensure_proxies()?;
        let mut st = self.conn.prepare(
            "SELECT size, profile, start, frames, path, width, height, pix_fmt, frame_offsets, frame_sizes, bytes,
               alpha_path, alpha_pix_fmt, alpha_offsets, alpha_sizes, alpha_extra
             FROM proxies WHERE media_id = ?1 ORDER BY size, profile, start",
        )?;
        let rows = st.query_map(params![media], |r| {
            let offsets: Vec<u8> = r.get(8)?;
            let sizes: Vec<u8> = r.get(9)?;
            let alpha = match (r.get::<_, Option<String>>(11)?, r.get::<_, Option<String>>(12)?, r.get::<_, Option<Vec<u8>>>(13)?, r.get::<_, Option<Vec<u8>>>(14)?) {
                (Some(path), Some(pix_fmt), Some(o), Some(s)) => Some(AlphaIndex {
                    path: PathBuf::from(path),
                    pix_fmt,
                    offsets: o.as_chunks::<8>().0.iter().map(|c| u64::from_le_bytes(*c)).collect(),
                    sizes: s.as_chunks::<4>().0.iter().map(|c| u32::from_le_bytes(*c)).collect(),
                    extradata: r.get::<_, Option<Vec<u8>>>(15)?.unwrap_or_default(),
                }),
                _ => None,
            };
            Ok((
                r.get::<_, String>(0)?,
                r.get::<_, String>(1)?,
                Chunk {
                    media,
                    spec: Spec::default(),
                    start: r.get(2)?,
                    frames: r.get(3)?,
                    path: PathBuf::from(r.get::<_, String>(4)?),
                    width: r.get(5)?,
                    height: r.get(6)?,
                    pix_fmt: r.get(7)?,
                    offsets: offsets.as_chunks::<8>().0.iter().map(|c| u64::from_le_bytes(*c)).collect(),
                    sizes: sizes.as_chunks::<4>().0.iter().map(|c| u32::from_le_bytes(*c)).collect(),
                    bytes: r.get::<_, i64>(10)? as u64,
                    alpha,
                },
            ))
        })?;
        let mut out = Vec::new();
        for row in rows {
            let (size, profile, mut c) = row?;
            c.spec = Spec { size: Size::parse(&size)?, profile: Profile::parse(&profile)? };
            out.push(c);
        }
        Ok(out)
    }

    fn has_chunk(&self, media: i64, spec: Spec, start: i64) -> Result<bool> {
        Ok(self
            .conn
            .query_row(
                "SELECT 1 FROM proxies WHERE media_id = ?1 AND size = ?2 AND profile = ?3 AND start = ?4",
                params![media, spec.size.name(), spec.profile.name(), start],
                |_| Ok(()),
            )
            .optional()?
            .is_some())
    }

    /// Remove a clip's proxies of one spec, or of every spec, and the part files a maker
    /// that died left there (`clear_parts`: a day old; a live maker's are newer, or held
    /// still that long only while the picture plays). Returns how many chunks went.
    pub fn remove_proxies(&self, library: &Path, media: i64, spec: Option<Spec>) -> Result<usize> {
        clear_parts(library, media, spec, &[], PART_AGE);
        let gone: Vec<Chunk> = self.chunks(media)?.into_iter().filter(|c| spec.is_none_or(|s| s == c.spec)).collect();
        for c in &gone {
            let _ = std::fs::remove_file(library.join(&c.path));
            if let Some(a) = &c.alpha {
                let _ = std::fs::remove_file(library.join(&a.path));
            }
            self.conn.execute(
                "DELETE FROM proxies WHERE media_id = ?1 AND size = ?2 AND profile = ?3 AND start = ?4",
                params![media, c.spec.size.name(), c.spec.profile.name(), c.start],
            )?;
        }
        Ok(gone.len())
    }
}

/// Where a chunk lives, relative to the library.
pub fn chunk_path(media: i64, spec: Spec, start: i64) -> PathBuf {
    // Kept with `/` on every system (a catalog's paths are read by others).
    PathBuf::from(format!("proxies/{media}/{spec}/{start:07}.mov"))
}

/// The chunk starts covering parent frames [from, to), on the CHUNK grid.
pub fn chunk_starts(from: i64, to: i64) -> impl Iterator<Item = i64> {
    (from.div_euclid(CHUNK)..(to + CHUNK - 1).div_euclid(CHUNK)).map(|k| k * CHUNK)
}

/// Holds a running FFmpeg still, lets it go on, or stops it: so a player can take the
/// CPU back the moment it needs it.
#[derive(Default)]
pub struct Gate {
    /// The running FFmpeg's process group, 0 when none.
    group: AtomicI32,
    paused: AtomicBool,
}

impl Gate {
    fn signal(&self, sig: Signal) {
        let g = self.group.load(Ordering::SeqCst);
        if g > 0 {
            let _ = platform::process::signal_group(g as u32, sig);
        }
    }

    pub fn pause(&self) {
        if !self.paused.swap(true, Ordering::SeqCst) {
            self.signal(Signal::Stop);
        }
    }

    pub fn resume(&self) {
        if self.paused.swap(false, Ordering::SeqCst) {
            self.signal(Signal::Continue);
        }
    }

    pub fn is_paused(&self) -> bool {
        self.paused.load(Ordering::SeqCst)
    }

    /// Stop the chunk being made; it is left unmade.
    pub fn cancel(&self) {
        self.signal(Signal::Kill);
        self.signal(Signal::Continue);
    }

    /// FFmpeg started as process group `group`: held still at once if the gate is.
    pub fn started(&self, group: i32) {
        self.group.store(group, Ordering::SeqCst);
        if self.is_paused() {
            self.signal(Signal::Stop);
        }
    }

    pub fn finished(&self) {
        self.group.store(0, Ordering::SeqCst);
    }
}

/// What making one chunk did.
pub struct Made {
    pub start: i64,
    pub frames: i64,
    pub specs: Vec<Spec>,
    pub seconds: f64,
}

/// Make the chunk at `start` (a multiple of CHUNK) in every spec of `specs` it is still
/// missing, in one FFmpeg pass at the lowest CPU priority. None if nothing was missing.
/// `gate` can pause or stop the FFmpeg while it runs.
pub fn make_chunk(cat: &Catalog, library: &Path, media: i64, start: i64, specs: &[Spec], threads: usize, gate: Option<&Gate>) -> Result<Option<Made>> {
    ensure!(start % CHUNK == 0, "chunks start on multiples of {CHUNK}");  // not text
    // Cut at once, its file holds only its sound: its proxies are made from its copy.
    ensure!(cat.served(media).is_none(), tx!("media {media} is cut at once and its copy not made yet: its proxies wait for the copy"));
    let ix = cat.indexed(media)?;
    let total = ix.offsets.len() as i64;
    ensure!(start < total, "frame {start} is past the end of media {media} ({total} frames)");  // not text
    let mut todo = Vec::new();
    for &s in specs {
        if !cat.has_chunk(media, s, start)? {
            todo.push((s, s.size.dims((ix.width, ix.height))?));
        }
    }
    if todo.is_empty() {
        return Ok(None);
    }
    let identity = cat.identity(media)?;
    let n = (total - start).min(CHUNK);
    let t0 = Instant::now();
    let parts = encode(library, &ix, media, start, n, &todo, threads, gate)?;
    let alphas = match &ix.alpha {
        Some(a) => match encode_alpha(library, &ix, a, media, start, n, &todo, threads, gate) {
            Ok(made) => made.into_iter().map(Some).collect(),
            Err(e) => {
                for (part, _) in &parts {
                    let _ = std::fs::remove_file(part);
                }
                return Err(e);
            }
        },
        None => vec![None; todo.len()],
    };
    let seconds = t0.elapsed().as_secs_f64();
    for (((spec, (w, h)), (part, path)), alpha) in todo.iter().zip(parts).zip(alphas) {
        let got = mov::video_index(&part)?;
        ensure!(got.offsets.len() as i64 == n, "the {spec} proxy of media {media} at {start} has {offsets} frames, not {n}", offsets = got.offsets.len());  // not text
        let mut bytes = std::fs::metadata(&part)?.len();
        let alpha = match alpha {
            Some((apart, apath, grey)) => {
                let (ai, extradata) = crate::validate::validate_alpha(&apart, *w, *h, n as usize, grey)?;
                bytes += std::fs::metadata(&apart)?.len();
                std::fs::rename(&apart, library.join(&apath))?;
                Some(AlphaIndex { path: apath, pix_fmt: grey.into(), offsets: ai.offsets, sizes: ai.sizes, extradata })
            }
            None => None,
        };
        std::fs::rename(&part, library.join(&path))?;
        let a = alpha.as_ref();
        cat.conn.execute(
            "INSERT OR REPLACE INTO proxies (media_id, size, profile, start, frames, path, width, height, pix_fmt,
               frame_offsets, frame_sizes, bytes, parent_size, parent_index, seconds, alpha_path, alpha_pix_fmt, alpha_offsets, alpha_sizes, alpha_extra)
             VALUES (?1, ?2, ?3, ?4, ?5, ?6, ?7, ?8, ?9, ?10, ?11, ?12, ?13, ?14, ?15, ?16, ?17, ?18, ?19, ?20)",
            params![
                media,
                spec.size.name(),
                spec.profile.name(),
                start,
                n,
                path.to_string_lossy(),
                w,
                h,
                spec.profile.ffmpeg().1,
                blob64(&got.offsets),
                blob32(&got.sizes),
                bytes as i64,
                identity.size as i64,
                identity.index_hash,
                seconds,
                a.map(|a| a.path.to_string_lossy().into_owned()),
                a.map(|a| a.pix_fmt.clone()),
                a.map(|a| blob64(&a.offsets)),
                a.map(|a| blob32(&a.sizes)),
                a.map(|a| a.extradata.clone()),
            ],
        )?;
    }
    Ok(Some(Made { start, frames: n, specs: todo.iter().map(|t| t.0).collect(), seconds }))
}

/// Where a chunk's alpha element lives, relative to the library: beside it.
pub fn alpha_chunk_path(media: i64, spec: Spec, start: i64) -> PathBuf {
    PathBuf::from(format!("proxies/{media}/{spec}/{start:07}.alpha.mov"))
}

/// How old a chunk's part file is before it is taken for one a maker left when it died. A
/// maker held still while the picture plays leaves its part file unchanged for as long, so
/// not less than a day; and the makers' own live chunks are never taken, whatever their age.
pub const PART_AGE: std::time::Duration = std::time::Duration::from_secs(24 * 3600);

/// The files a maker writes a chunk into, before it is swapped in (absolute).
pub fn part_paths(library: &Path, media: i64, spec: Spec, start: i64) -> [PathBuf; 2] {
    let dir = library.join(chunk_path(media, spec, start).parent().unwrap());
    [dir.join(format!(".{start:07}.mov.part")), dir.join(format!(".{start:07}.alpha.mov.part"))]
}

/// A clip's part files left by a maker that died part way (`.<start>.mov.part`, and its
/// alpha's, in its proxy folders: of `spec`, or of every spec), modified more than `older`
/// ago and not in `held` (the live chunks of the makers asking): removed. How many went.
pub fn clear_parts(library: &Path, media: i64, spec: Option<Spec>, held: &[PathBuf], older: std::time::Duration) -> usize {
    let top = library.join("proxies").join(media.to_string());
    let dirs: Vec<PathBuf> = match spec {
        Some(s) => vec![top.join(s.to_string())],
        None => std::fs::read_dir(&top).into_iter().flatten().flatten().map(|e| e.path()).filter(|p| p.is_dir()).collect(),
    };
    let mut gone = 0;
    for d in dirs {
        for e in std::fs::read_dir(&d).into_iter().flatten().flatten() {
            let p = e.path();
            let name = e.file_name().to_string_lossy().into_owned();
            if !(name.starts_with('.') && name.ends_with(".mov.part")) || held.contains(&p) {
                continue;
            }
            let old = e.metadata().and_then(|m| m.modified()).ok().and_then(|t| t.elapsed().ok()).is_some_and(|age| age > older);
            if old && std::fs::remove_file(&p).is_ok() {
                gone += 1;
            }
        }
    }
    gone
}

/// Decode the parent's alpha frames [start, start + n) exactly and pipe them into one
/// FFmpeg that area-averages them to each spec's size and keeps them lossless (FFV1, the
/// gray its picture's plane takes). Returns (temporary file, final path, gray) per spec.
#[allow(clippy::too_many_arguments)]
fn encode_alpha(library: &Path, ix: &Indexed, alpha: &AlphaIndex, media: i64, start: i64, n: i64, todo: &[(Spec, (u32, u32))], threads: usize, gate: Option<&Gate>) -> Result<Vec<(PathBuf, PathBuf, &'static str)>> {
    let grey: &'static str = if alpha.pix_fmt == "gray" { "gray" } else { "gray16le" };
    let mut dec = decode::AlphaDecoder::new(ix.width, ix.height, grey, &alpha.extradata, threads).map_err(|e| anyhow::anyhow!("{e}"))?;
    let mut args: Vec<String> = ["-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", grey, "-s"].map(String::from).to_vec();
    args.push(format!("{}x{}", ix.width, ix.height));
    args.push("-framerate".into());
    args.push(format!("{}/{}", ix.rate.0, ix.rate.1));
    args.extend(["-threads", &crate::plan::ffmpeg_threads(threads), "-i", "-"].map(String::from));
    let split: String = (0..todo.len()).map(|k| format!("[s{k}]")).collect();
    let grey_of = |spec: &Spec| -> &'static str { media::frame::PixelFormat::from_ffmpeg(spec.profile.ffmpeg().1).map_or("gray16le", |f| f.alpha_ffmpeg()) };
    // Area-averaged and taken to the proxy's depth in one undithered step: swscale's
    // dither, taking 16-bit alpha to 8, makes clear pixels not quite.
    let scales: Vec<String> = todo
        .iter()
        .enumerate()
        .map(|(k, (spec, (w, h)))| format!("[s{k}]scale={w}:{h}:flags=area+accurate_rnd:sws_dither=none,format={}[o{k}]", grey_of(spec)))
        .collect();
    args.extend(["-filter_complex".into(), format!("split={}{split};{}", todo.len(), scales.join(";"))]);
    let mut out = Vec::new();
    for (k, (spec, _)) in todo.iter().enumerate() {
        let path = alpha_chunk_path(media, *spec, start);
        let dir = library.join(path.parent().unwrap());
        crate::catalog::folder_in(library, &dir)?;
        let part = dir.join(format!(".{start:07}.alpha.mov.part"));
        let pg = grey_of(spec);
        args.extend(["-map".into(), format!("[o{k}]")]);
        args.extend(["-c:v", "ffv1", "-level", "3", "-g", "1", "-slices", "4", "-slicecrc", "0", "-pix_fmt", pg, "-f", "mov"].map(String::from));
        args.push(part.to_string_lossy().into_owned());
        out.push((part, path, pg));
    }
    let mut cmd = Command::new("ffmpeg");
    cmd.args(&args);
    let h = platform::process::Helper { low_priority: true, own_group: true, die_with_parent: true, fd3: None };
    platform::process::helper(&mut cmd, h);
    cmd.stdin(Stdio::piped()).stdout(Stdio::null()).stderr(Stdio::piped());
    let mut child = platform::process::spawn(&mut cmd, h).context(tx!("starting ffmpeg"))?;
    if let Some(g) = gate {
        g.started(child.id() as i32);
    }
    let mut stdin = child.stdin.take().unwrap();
    let file = File::open(&alpha.path).with_context(|| tx!("its alpha element {path} is missing", path = alpha.path.display()))?;
    let range = start as usize..(start + n) as usize;
    let (offsets, sizes) = (&alpha.offsets[range.clone()], &alpha.sizes[range]);
    let feed = std::thread::scope(|s| {
        let h = s.spawn(move || -> Result<()> {
            let (mut packet, mut frame) = (Vec::new(), vec![0u8; dec.bytes()]);
            for (k, (&o, &z)) in offsets.iter().zip(sizes).enumerate() {
                packet.resize(z as usize, 0);
                file.read_exact_at(&mut packet, o)?;
                dec.decode(start + k as i64, &packet, &mut frame).map_err(|e| anyhow::anyhow!("{e}"))?;
                stdin.write_all(&frame)?;
            }
            Ok(())
        });
        h.join().unwrap()
    });
    let done = child.wait_with_output();
    if let Some(g) = gate {
        g.finished();
    }
    let done = done?;
    if !done.status.success() || feed.is_err() {
        for (part, _, _) in &out {
            let _ = std::fs::remove_file(part);
        }
        let err = String::from_utf8_lossy(&done.stderr);
        let tail: Vec<&str> = err.lines().rev().take(4).collect();
        let said = tail.into_iter().rev().collect::<Vec<_>>().join(" | ");
        bail!(match feed.err() {
            Some(why) => tx!("ffmpeg failed making the alpha of proxies of media {media} at {start} ({status}): {said} (feeding it: {why})", status = done.status),
            None => tx!("ffmpeg failed making the alpha of proxies of media {media} at {start} ({status}): {said}", status = done.status),
        });
    }
    Ok(out)
}

/// Pipe the parent's frames [start, start + n) into one FFmpeg that scales and encodes
/// each spec. Returns (temporary file, final path relative to the library) per spec.
#[allow(clippy::too_many_arguments)]
fn encode(library: &Path, ix: &Indexed, media: i64, start: i64, n: i64, todo: &[(Spec, (u32, u32))], threads: usize, gate: Option<&Gate>) -> Result<Vec<(PathBuf, PathBuf)>> {
    // DNx frames are piped in as a bare stream, read here at their offsets. FFmpeg reads
    // no bare ProRes stream, so a ProRes original is read by FFmpeg from its own file,
    // from just before frame `start` (half a frame: the first frame kept is `start`).
    let piped = ix.codec == decode::PictureCodec::Dnx;
    let mut args: Vec<String> = ["-v", "error", "-y"].map(String::from).to_vec();
    if piped {
        args.extend(["-f", "dnxhd", "-framerate"].map(String::from));
        args.push(format!("{}/{}", ix.rate.0, ix.rate.1));
        args.extend(["-threads", &crate::plan::ffmpeg_threads(threads), "-i", "-"].map(String::from));
    } else {
        let at = ((start as f64 - 0.5) * ix.rate.1 as f64 / ix.rate.0 as f64).max(0.0);
        args.extend(["-threads".into(), crate::plan::ffmpeg_threads(threads), "-ss".into(), format!("{at:.6}"), "-i".into(), ix.path.to_string_lossy().into_owned()]);
        args.extend(["-frames:v".into(), n.to_string(), "-an".into()]);
    }
    let split: String = (0..todo.len()).map(|k| format!("[s{k}]")).collect();
    let scales: Vec<String> = todo.iter().enumerate().map(|(k, (_, (w, h)))| format!("[s{k}]scale={w}:{h}:flags=bicubic[o{k}]")).collect();
    args.extend(["-filter_complex".into(), format!("split={}{split};{}", todo.len(), scales.join(";"))]);
    let mut out = Vec::new();
    for (k, (spec, _)) in todo.iter().enumerate() {
        let path = chunk_path(media, *spec, start);
        let dir = library.join(path.parent().unwrap());
        crate::catalog::folder_in(library, &dir)?;
        let part = dir.join(format!(".{start:07}.mov.part"));
        let (profile, pix_fmt) = spec.profile.ffmpeg();
        args.extend(["-map".into(), format!("[o{k}]"), "-c:v".into(), "dnxhd".into(), "-profile:v".into(), profile.into()]);
        args.extend(["-pix_fmt", pix_fmt, "-color_range", "tv"].map(String::from));
        args.extend(["-color_primaries".into(), ix.color.0.to_string(), "-color_trc".into(), ix.color.1.to_string()]);
        args.extend(["-colorspace".into(), ix.color.2.to_string(), "-threads".into(), crate::plan::ffmpeg_threads(threads), "-f".into(), "mov".into()]);
        args.push(part.to_string_lossy().into_owned());
        out.push((part, path));
    }
    let mut cmd = Command::new("ffmpeg");
    cmd.args(&args);
    let h = platform::process::Helper { low_priority: true, own_group: true, die_with_parent: true, fd3: None };
    platform::process::helper(&mut cmd, h);
    cmd.stdin(Stdio::piped()).stdout(Stdio::null()).stderr(Stdio::piped());
    let mut child = platform::process::spawn(&mut cmd, h).context(tx!("starting ffmpeg"))?;
    if let Some(g) = gate {
        g.started(child.id() as i32);
    }
    let mut stdin = child.stdin.take().unwrap();
    let file = File::open(&ix.path).with_context(|| tx!("{path} is offline", path = ix.path.display()))?;
    let (offsets, sizes) = (&ix.offsets[start as usize..(start + n) as usize], &ix.sizes[start as usize..(start + n) as usize]);
    let feed = std::thread::scope(|s| {
        let h = s.spawn(move || -> Result<()> {
            if !piped {
                return Ok(()); // FFmpeg reads the file itself (stdin closed as this ends)
            }
            let mut buf = Vec::new();
            for (&o, &z) in offsets.iter().zip(sizes) {
                buf.resize(z as usize, 0);
                file.read_exact_at(&mut buf, o)?;
                stdin.write_all(&buf)?;
            }
            Ok(())
        });
        h.join().unwrap()
    });
    let done = child.wait_with_output();
    if let Some(g) = gate {
        g.finished();
    }
    let done = done?;
    if !done.status.success() || feed.is_err() {
        for (part, _) in &out {
            let _ = std::fs::remove_file(part);
        }
        let err = String::from_utf8_lossy(&done.stderr);
        let tail: Vec<&str> = err.lines().rev().take(4).collect();
        let said = tail.into_iter().rev().collect::<Vec<_>>().join(" | ");
        bail!(match feed.err() {
            Some(why) => tx!("ffmpeg failed making proxies of media {media} at {start} ({status}): {said} (feeding it: {why})", status = done.status),
            None => tx!("ffmpeg failed making proxies of media {media} at {start} ({status}): {said}", status = done.status),
        });
    }
    Ok(out)
}

#[cfg(test)]
mod tests {
    use super::*;

    /// A part file a maker that died left, a day old, goes; a fresh one stays; one a live
    /// maker holds stays whatever its age (held still while the picture plays, it doesn't
    /// change); and a chunk made is never one.
    #[test]
    fn part_files_left_by_a_dead_maker_are_cleared() {
        let lib = std::env::temp_dir().join(format!("editbrain-parts-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&lib);
        let half: Spec = "half".parse().unwrap();
        let quarter: Spec = "quarter".parse().unwrap();
        let [old, old_alpha] = part_paths(&lib, 7, half, 96);
        let [fresh, _] = part_paths(&lib, 7, half, 192);
        let [held, _] = part_paths(&lib, 7, quarter, 0);
        let made = lib.join(chunk_path(7, half, 0));
        std::fs::create_dir_all(old.parent().unwrap()).unwrap();
        std::fs::create_dir_all(held.parent().unwrap()).unwrap();
        let long_ago = std::time::SystemTime::now() - PART_AGE - std::time::Duration::from_secs(60);
        for p in [&old, &old_alpha, &fresh, &held, &made] {
            std::fs::write(p, b"x").unwrap();
        }
        for p in [&old, &old_alpha, &held, &made] {
            std::fs::File::options().write(true).open(p).unwrap().set_modified(long_ago).unwrap();
        }
        assert_eq!(clear_parts(&lib, 7, None, std::slice::from_ref(&held), PART_AGE), 2);
        assert!(!old.exists() && !old_alpha.exists(), "a day-old part file and its alpha's removed");
        assert!(fresh.exists(), "a fresh one kept");
        assert!(held.exists(), "a live maker's kept, however old");
        assert!(made.exists(), "a made chunk is not a part file");
        // Unheld, of one spec only: the quarter's goes, nothing else.
        assert_eq!(clear_parts(&lib, 7, Some(quarter), &[], PART_AGE), 1);
        assert!(!held.exists() && fresh.exists());
        let _ = std::fs::remove_dir_all(&lib);
    }

    #[test]
    fn sizes_divide_the_parent_and_refuse_what_dnxhr_cannot_make() {
        assert_eq!(Size::Half.dims((3840, 2160)).unwrap(), (1920, 1080));
        assert_eq!(Size::Eighth.dims((3840, 2160)).unwrap(), (480, 270));
        assert_eq!(Size::Quarter.dims((1920, 1080)).unwrap(), (480, 270));
        let e = Size::Eighth.dims((1920, 1080)).unwrap_err().to_string();
        assert!(e.contains("240x135") && e.contains("256x120"), "{e}");
    }

    #[test]
    fn specs_parse_with_lb_by_default() {
        assert_eq!("half".parse::<Spec>().unwrap(), Spec::default());
        assert_eq!("quarter-hqx".parse::<Spec>().unwrap(), Spec { size: Size::Quarter, profile: Profile::Hqx });
        assert!("tiny".parse::<Spec>().is_err());
        assert!("half-xq".parse::<Spec>().is_err());
    }

    #[test]
    fn chunks_sit_on_a_fixed_grid_of_parent_frames() {
        assert_eq!(chunk_starts(0, 1).collect::<Vec<_>>(), vec![0]);
        assert_eq!(chunk_starts(95, 97).collect::<Vec<_>>(), vec![0, 96]);
        assert_eq!(chunk_starts(100, 400).collect::<Vec<_>>(), vec![96, 192, 288, 384]);
        assert_eq!(chunk_path(8, Spec::default(), 96), PathBuf::from("proxies/8/half-lb/0000096.mov"));
    }
}
