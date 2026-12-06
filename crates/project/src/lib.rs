//! A project: the project file (`MyFilm.ebp`, one SQLite database) and a folder beside
//! it (`MyFilm Bins`) with a file for each bin and each sequence (see `store`), so two
//! people can each change their own bins of one project at once. The project file holds
//! the bin tree, the project's own properties and anything in no bin, its id, its people
//! and the files copied into it. Everything is written as each edit is made: there is no
//! save, and a crash loses nothing that was committed.
//!
//! Each person's undo steps are a journal of their own in the folder's `History`. Each
//! committed edit (or transaction of edits) is one entry holding its changes and the
//! changes that undo it; entries past `head` are what redo brings back, and a named
//! version is a name for a point in the journal. Undo survives closing and reopening.
//!
//! No edit waits for the disk. An edit is made in memory, and its journal entry and the
//! bin and sequence files it changed are handed to a writer thread that owns the files,
//! writes whatever has queued in one go (a file changed by many edits once, as it is
//! now), and folds the journal's write-ahead log in only while the picture is still
//! (`set_moving`), unless the log passes `WAL_MAX`. Undo and redo read the last `CACHE`
//! entries from memory. A crash loses at most what was still queued, normally the last
//! few milliseconds.
//!
//! `follow` reads back what someone else wrote (another machine's engine on shared
//! storage, or another engine here) and makes the project here the same.
//!
//! A preview is a transaction kept apart: its edits change a working copy of the
//! project that only `working` shows (what a playback session plays while a trim is
//! tried), while `project`, the journal and the published updates stay as committed
//! until it commits, as one undo step, or is dropped, leaving nothing.
//!
//! Beside the journal each person's history keeps their view (how bins, timelines and
//! panels were left: kept per object, out of undo).
//!
//! The project file's format has a version. The format grows by adding: new kinds of
//! object, annotation and property, never a changed meaning for an existing one, and data
//! of kinds this engine does not know is kept as it is. A project kept in one file (format
//! 2) is split into its bins the first time it opens, the file as it was kept beside it as
//! "MyFilm (before bins).ebp"; any other format is refused with both versions named.

pub mod bring_back;
pub mod store;

use std::collections::{BTreeMap, VecDeque};
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicBool, AtomicUsize, Ordering};
use std::sync::mpsc::{Receiver, RecvTimeoutError, Sender, channel};
use std::sync::{Arc, Mutex};
use std::thread::JoinHandle;
use std::time::Duration;

use rusqlite::{Connection, OptionalExtension, params};
use timeline::units::{self, Content, Row, Unit, Units};
use timeline::{Applied, Change, Project, Snapshot};

/// The project file's format: a project in its own files. A file of any other format but
/// SINGLE is refused.
pub const FORMAT: i64 = 3;
/// A project kept in one file, its journal in it: split into files as it opens.
pub const SINGLE: i64 = 2;

/// Who this engine is in a project's history: "<machine id>-<user>", set by the engine.
static WHO: Mutex<String> = Mutex::new(String::new());

pub fn set_identity(who: &str) {
    *WHO.lock().unwrap() = who.into();
}

fn who() -> String {
    let w = WHO.lock().unwrap().clone();
    if w.is_empty() { "local".into() } else { w }
}

/// Change sets kept in memory for `changes_since`.
const RECENT: usize = 10_000;

/// Journal entries kept in memory for undo and redo.
const CACHE: usize = 10_000;

/// The log is folded into the database once it is this big and the picture is still...
const WAL_FOLD: u64 = 4 << 20;
/// ...or once it is this big, moving or not.
const WAL_MAX: u64 = 64 << 20;
/// How often the writer looks at the log when nothing is being written.
const WRITER_POLL: Duration = Duration::from_millis(250);

#[derive(Debug, thiserror::Error)]
pub enum Error {
    #[error(transparent)]
    Timeline(#[from] timeline::Error),
    #[error("project file: {0}")]
    Db(#[from] rusqlite::Error),
    #[error("project file: {0}")]
    Json(#[from] serde_json::Error),
    #[error("{0}")]
    State(String),
}

pub type Result<T> = std::result::Result<T, Error>;

/// What may be changed: given the bins and sequences an edit changes (the project's own
/// part too), why it may not, if it may not.
pub type Guard = Box<dyn FnMut(&Project, &[Change], &std::collections::BTreeSet<Unit>) -> std::result::Result<(), String> + Send>;

/// One state change as clients see it: the version it produced and the changes that
/// took the project there (an edit's, or an undo's inverse ones).
#[derive(Clone, Debug, PartialEq, serde::Serialize)]
pub struct Update {
    pub version: u64,
    pub label: String,
    pub changes: Vec<Change>,
}

/// What an edit function returns: what it did, and optionally a value (a new id).
pub trait Edited {
    type Out;
    fn split(self) -> (Self::Out, Applied);
}

impl Edited for Applied {
    type Out = ();
    fn split(self) -> ((), Applied) {
        ((), self)
    }
}

impl<T> Edited for (T, Applied) {
    type Out = T;
    fn split(self) -> (T, Applied) {
        self
    }
}

struct Pending {
    label: String,
    applied: Applied,
    /// Edits made in it.
    steps: u32,
}

/// One of a person's steps, as a list of them shows it.
#[derive(Clone, Debug, PartialEq)]
pub struct Step {
    pub n: u64,
    pub label: String,
    /// When it was made, seconds since 1970.
    pub at: Option<i64>,
    /// The bins and sequences it wrote.
    pub units: Vec<Unit>,
    /// Made (at or before head); else undone, and redo brings it back.
    pub made: bool,
}

/// A journal entry as undo and redo need it.
struct Entry {
    n: u64,
    label: String,
    changes: Vec<Change>,
    undo: Vec<Change>,
    /// When it was made and what it wrote, for one made in this run (Step).
    note: Option<(i64, Vec<Unit>)>,
}

/// What the writer thread is asked to do, in order.
enum Write {
    /// A new entry after head; entries from `n` on (redo's) are dropped first if `drop_redo`.
    /// `at` (seconds since 1970) and `units` (the bins and sequences it wrote, JSON) are
    /// what a list of the steps shows of it.
    Entry { n: u64, label: String, changes: String, undo: String, drop_redo: bool, version: u64, at: i64, units: String },
    /// Undo or redo moved head.
    Head { head: u64, version: u64 },
    /// Journal entries written again where they are: (n, label, changes, undo), JSON.
    Rewrite(Vec<(u64, String, String, String)>),
    Version { name: String, n: u64 },
    /// A view value set, or removed with None.
    View { target: u64, key: String, value: Option<String> },
    /// Into the project file.
    File { id: u64, name: String, data: Vec<u8> },
    /// What a list of projects shows of it (JSON), kept without opening the project.
    Summary(String),
    /// One of the project's settings (JSON), or removed with None: in the project file,
    /// beside the journal, never undone.
    Setting { key: String, value: Option<String> },
    /// Changes committed (an edit, undo or redo): the files they touched are written as
    /// they are once these are made.
    Apply(Vec<Change>),
    /// Changes read back from someone else's files, made here too but not written, with
    /// the files they came from (None: removed) and the project unit as read.
    Absorb { changes: Vec<Change>, files: Vec<(Unit, Option<PathBuf>)>, tree: Option<Box<Content>>, index: Option<Box<Index>> },
    /// Units read in (or let go, with `dropped`): their changes made to the writer's
    /// copy too, which writes nothing of them; `away` objects held as copies from now on,
    /// `gone` held as copies no longer.
    /// `rows`: index rows found not to be what the files read hold (or with no stamp of
    /// the file they were made from), put right in the index.
    Load { changes: Vec<Change>, loaded: Vec<Unit>, dropped: Vec<Unit>, away: Vec<(timeline::Id, Unit)>, gone: Vec<timeline::Id>, rows: Vec<(Unit, Row, Option<FileStamp>)> },
    /// Every unit read (all are, once): its row put in the index, which is whole from now.
    Reindex,
    /// Answer once everything before this is in the files.
    Flush(Sender<()>),
    /// Everything before this in the files and the log folded in, synced to the disk.
    Save(Sender<std::result::Result<(), String>>),
    /// A consistent copy of the project as it stands after everything before this.
    CopyTo(PathBuf, Sender<std::result::Result<(), String>>),
}

/// What the writer thread wrote, so `follow` knows its own writes from someone else's.
#[derive(Default)]
struct Written {
    /// Each bin or sequence file as written here (its stamp None: removed here).
    units: std::collections::HashMap<PathBuf, (Unit, store::Stamp)>,
    /// The project unit's count after this engine's last write of it, when nobody else's
    /// change was merged in.
    tree_n: u64,
    /// The index's count after this engine's last write of it, the same way.
    index_n: u64,
}

/// A project's index: each bin's and sequence's row (timeline::units::Row), kept in the
/// project file, so a project opens reading only it and its bin tree, and each bin or
/// sequence is read when it is needed.
#[derive(Clone, Default)]
struct Index {
    rows: BTreeMap<Unit, Row>,
    /// The unit holding each id (a bin's and a sequence's own id too).
    of: std::collections::HashMap<timeline::Id, Unit>,
    /// Each row's file as it was when the row was made (its size and time): a file not
    /// like that now may hold more than its row says, so it is read before anything is
    /// answered from the row. A row without one is taken as not known.
    stamps: std::collections::HashMap<Unit, FileStamp>,
}

/// A file's size and modified time (nanoseconds since 1970), as the index keeps it.
pub type FileStamp = (u64, i64);

fn stamp_key(s: &store::Stamp) -> Option<FileStamp> {
    s.map(|(n, t)| (n, t.duration_since(std::time::UNIX_EPOCH).map(|d| d.as_nanos() as i64).unwrap_or(0)))
}

impl Index {
    fn read(db: &Connection) -> Result<Index> {
        let mut ix = Index::default();
        let has: i64 = db.query_row("SELECT COUNT(*) FROM sqlite_master WHERE type = 'table' AND name = 'units'", [], |r| r.get(0))?;
        if has == 0 {
            return Ok(ix);
        }
        let mut q = db.prepare("SELECT unit, row FROM units")?;
        for r in q.query_map([], |r| Ok((r.get::<_, String>(0)?, r.get::<_, String>(1)?)))? {
            let (k, j) = r?;
            if let (Some(u), Ok(row)) = (store::unit_of_key(&k), serde_json::from_str::<Row>(&j)) {
                ix.set(u, Some(row));
            }
        }
        let has: i64 = db.query_row("SELECT COUNT(*) FROM sqlite_master WHERE type = 'table' AND name = 'unit_stamps'", [], |r| r.get(0))?;
        if has > 0 {
            let mut q = db.prepare("SELECT unit, size, mtime FROM unit_stamps")?;
            for r in q.query_map([], |r| Ok((r.get::<_, String>(0)?, r.get::<_, i64>(1)?, r.get::<_, i64>(2)?)))? {
                let (k, n, t) = r?;
                if let Some(u) = store::unit_of_key(&k).filter(|u| ix.rows.contains_key(u)) {
                    ix.stamps.insert(u, (n as u64, t));
                }
            }
        }
        Ok(ix)
    }

    fn set(&mut self, u: Unit, row: Option<Row>) {
        self.stamps.remove(&u);
        let mut left: std::collections::HashSet<timeline::Id> = Default::default();
        if let Some(old) = self.rows.remove(&u) {
            for id in &old.ids {
                if self.of.get(id) == Some(&u) {
                    self.of.remove(id);
                    left.insert(*id);
                }
            }
        }
        let own = match u {
            Unit::Bin(id) | Unit::Sequence(id) => id,
            Unit::Project => return,
        };
        match row {
            Some(r) => {
                for &id in &r.ids {
                    self.of.insert(id, u);
                    left.remove(&id);
                }
                self.of.insert(own, u);
                self.rows.insert(u, r);
            }
            None => {
                self.of.remove(&own);
            }
        }
        // What this row held and no longer does is another's, if another's row holds it:
        // never unknown while some row says where it is.
        left.remove(&own);
        if !left.is_empty() {
            for (v, r) in &self.rows {
                for id in r.ids.iter().filter(|id| left.contains(id)) {
                    self.of.entry(*id).or_insert(*v);
                }
            }
        }
    }
}

/// Whether the project file's index is whole (every bin and sequence has its row).
/// Now, for the log: "2026-11-01 09:41:18 UTC" (the engine's log lines carry no time of
/// their own; the shell's log says its local time).
fn when() -> String {
    let secs = std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).map(|d| d.as_secs() as i64).unwrap_or(0);
    let (days, rem) = (secs.div_euclid(86_400), secs.rem_euclid(86_400));
    // Days to a civil date (Howard Hinnant's days_from_civil, inverted).
    let z = days + 719_468;
    let era = z.div_euclid(146_097);
    let doe = z - era * 146_097;
    let yoe = (doe - doe / 1460 + doe / 36_524 - doe / 146_096) / 365;
    let doy = doe - (365 * yoe + yoe / 4 - yoe / 100);
    let mp = (5 * doy + 2) / 153;
    let d = doy - (153 * mp + 2) / 5 + 1;
    let m = if mp < 10 { mp + 3 } else { mp - 9 };
    let y = yoe + era * 400 + i64::from(m <= 2);
    format!("{y:04}-{m:02}-{d:02} {:02}:{:02}:{:02} UTC", rem / 3600, rem % 3600 / 60, rem % 60)
}

fn indexed(db: &Connection) -> Result<bool> {
    Ok(db.query_row("SELECT value FROM meta WHERE key = 'indexed'", [], |r| r.get::<_, i64>(0)).optional()?.unwrap_or(0) == 1)
}

fn index_n(db: &Connection) -> Result<u64> {
    Ok(db.query_row("SELECT value FROM meta WHERE key = 'index_n'", [], |r| r.get::<_, i64>(0)).optional()?.unwrap_or(0) as u64)
}

/// The thread that owns the project's writes.
struct Writer {
    tx: Option<Sender<Write>>,
    moving: Arc<AtomicBool>,
    /// The first write that failed: no more edits are taken once one has.
    failed: Arc<Mutex<Option<String>>>,
    written: Arc<Mutex<Written>>,
    /// Messages sent and not yet written.
    queued: Arc<AtomicUsize>,
    /// Messages sent, ever: a look at the files begun before the last is not followed.
    sent: Arc<AtomicUsize>,
    thread: Option<JoinHandle<()>>,
}

/// What the writer thread keeps of the project: a copy of its own, kept in step by the
/// changes the engine sends, so making a file's content never holds the engine up.
struct Mirror {
    project: Project,
    units: Units,
    /// Each bin's and sequence's file.
    files: BTreeMap<Unit, PathBuf>,
    /// The project unit as last written or read.
    tree_base: Content,
    path: PathBuf,
    folder: PathBuf,
    history: PathBuf,
    /// On shared storage: the history's place there, where it is published whole (the
    /// one here is worked on).
    history_share: Option<PathBuf>,
    uid: String,
    who: String,
    /// The units read: only those are ever written (the project's own always is).
    loaded: std::collections::BTreeSet<Unit>,
    /// The index as last written or read here: the sequences playing a clip, among those
    /// not read, have their copies of it written again when it changes.
    index: Index,
}

impl Writer {
    fn start(mut db: Connection, mut ebp: Option<Connection>, mut mirror: Mirror) -> Writer {
        let (tx, rx) = channel();
        let moving = Arc::new(AtomicBool::new(false));
        let failed = Arc::new(Mutex::new(None));
        let written = Arc::new(Mutex::new(Written::default()));
        let queued = Arc::new(AtomicUsize::new(0));
        let (m, f, w, q) = (moving.clone(), failed.clone(), written.clone(), queued.clone());
        let wal = PathBuf::from(format!("{}-wal", mirror.history.display()));
        let thread = std::thread::Builder::new()
            .name("project-writer".into())
            .spawn(move || {
                Writer::run(&mut db, &mut ebp, rx, &wal, &m, &f, &w, &q, &mut mirror);
                // Fold everything in on the way out, leaving no log behind.
                let _ = db.query_row("PRAGMA wal_checkpoint(TRUNCATE)", [], |_| Ok(()));
                drop(db);
                if let Err(e) = mirror.publish_history() {
                    eprintln!("project: publishing the history: {e}");
                }
            })
            .expect("starting the project writer");
        Writer { tx: Some(tx), moving, failed, written, queued, sent: Arc::new(AtomicUsize::new(0)), thread: Some(thread) }
    }

    #[allow(clippy::too_many_arguments)]
    fn run(db: &mut Connection, ebp: &mut Option<Connection>, rx: Receiver<Write>, wal: &Path, moving: &AtomicBool, failed: &Mutex<Option<String>>, written: &Mutex<Written>, queued: &AtomicUsize, mirror: &mut Mirror) {
        loop {
            let first = match rx.recv_timeout(WRITER_POLL) {
                Ok(w) => Some(w),
                Err(RecvTimeoutError::Timeout) => None,
                Err(RecvTimeoutError::Disconnected) => return,
            };
            if let Some(first) = first {
                // Everything queued goes in one transaction.
                let mut batch = vec![first];
                batch.extend(rx.try_iter());
                let mut flushes = Vec::new();
                let mut after = Vec::new();
                let n = batch.len();
                if let Err(e) = Writer::write(db, ebp, batch, &mut flushes, &mut after, written, mirror) {
                    let mut f = failed.lock().unwrap();
                    if f.is_none() {
                        eprintln!("project file: {e}");
                        *f = Some(e.to_string());
                    }
                }
                queued.fetch_sub(n, Ordering::SeqCst);
                for f in flushes {
                    let _ = f.send(());
                }
                for w in after {
                    match w {
                        Write::Save(done) => {
                            let r = db
                                .query_row("PRAGMA wal_checkpoint(TRUNCATE)", [], |r| r.get::<_, i64>(0))
                                .map_err(|e| e.to_string())
                                .and_then(|busy| if busy == 0 { Ok(()) } else { Err("the project's history is busy".into()) })
                                .and_then(|_| mirror.publish_history().map_err(|e| e.to_string()));
                            let _ = done.send(r);
                        }
                        Write::CopyTo(to, done) => {
                            let _ = done.send(Writer::copy(db, ebp, mirror, &to).map_err(|e| e.to_string()));
                        }
                        _ => {}
                    }
                }
            }
            let size = std::fs::metadata(wal).map(|m| m.len()).unwrap_or(0);
            if size >= WAL_MAX || (size >= WAL_FOLD && !moving.load(Ordering::Relaxed)) {
                // The only writer, so this always finishes and the log starts over.
                if let Err(e) = db.query_row("PRAGMA wal_checkpoint(TRUNCATE)", [], |_| Ok(())) {
                    eprintln!("project file: checkpoint failed: {e}");
                }
            }
        }
    }

    /// A copy of the whole project at `to`: the project file, its bins and sequences, and
    /// this person's history as it stands (the others' as last written).
    fn copy(db: &Connection, ebp: &Option<Connection>, mirror: &Mirror, to: &Path) -> Result<()> {
        match ebp {
            Some(ebp) => ebp.execute("VACUUM INTO ?1", [to.display().to_string()])?,
            None => read_file(&mirror.path)?.execute("VACUUM INTO ?1", [to.display().to_string()])?,
        };
        let mine = mirror.history.file_name().map(|n| n.to_owned());
        store::copy_folder(&mirror.path, to, &|from, into| {
            let r = if Some(from.file_name().unwrap().to_owned()) == mine {
                db.execute("VACUUM INTO ?1", [into.display().to_string()]).map(|_| ())
            } else {
                Connection::open_with_flags(from, rusqlite::OpenFlags::SQLITE_OPEN_READ_ONLY).and_then(|c| c.execute("VACUUM INTO ?1", [into.display().to_string()]).map(|_| ()))
            };
            r.map_err(std::io::Error::other)
        })
        .map_err(|e| Error::State(format!("copying {}: {e}", mirror.folder.display())))?;
        Ok(())
    }

    fn write(
        db: &mut Connection,
        ebp: &mut Option<Connection>,
        batch: Vec<Write>,
        flushes: &mut Vec<Sender<()>>,
        after: &mut Vec<Write>,
        written: &Mutex<Written>,
        mirror: &mut Mirror,
    ) -> Result<()> {
        let tx = db.transaction()?;
        // The files the batch touched: each written once, as it is after all of it.
        let mut touched: std::collections::BTreeSet<Unit> = std::collections::BTreeSet::new();
        let mut into_ebp = Vec::new();
        // Objects changed, for the copies sequences not read keep of them.
        let mut changed: std::collections::BTreeSet<timeline::Id> = std::collections::BTreeSet::new();
        let mut reindex = false;
        // Index rows put right from units read (Write::Load), written with the rest.
        let mut repaired: Vec<(Unit, Option<Row>, Option<FileStamp>)> = Vec::new();
        // Units changed and then let go of later in the same batch: each as it was when
        // let go (its row and what it held), written with the rest. Written only from
        // what is here at the batch's end, its change was never written: it was "changed
        // without being read", and what was put in the bin was gone when it was read again.
        let mut let_go: Vec<(Unit, Option<Row>, Option<Content>)> = Vec::new();
        for w in batch {
            match w {
                Write::Entry { n, label, changes, undo, drop_redo, version, at, units } => {
                    if drop_redo {
                        tx.execute("DELETE FROM journal WHERE n >= ?1", [n as i64])?;
                        tx.execute("DELETE FROM versions WHERE n >= ?1", [n as i64])?;
                        tx.execute("DELETE FROM journal_notes WHERE n >= ?1", [n as i64])?;
                    }
                    tx.execute("INSERT INTO journal VALUES (?1, ?2, ?3, ?4)", params![n as i64, label, changes, undo])?;
                    tx.execute("INSERT OR REPLACE INTO journal_notes VALUES (?1, ?2, ?3)", params![n as i64, at, units])?;
                    tx.execute("UPDATE meta SET value = CASE key WHEN 'head' THEN ?1 ELSE ?2 END WHERE key IN ('head', 'version')", params![n as i64, version as i64])?;
                }
                Write::Rewrite(entries) => {
                    for (n, label, changes, undo) in entries {
                        tx.execute("INSERT OR REPLACE INTO journal VALUES (?1, ?2, ?3, ?4)", params![n as i64, label, changes, undo])?;
                    }
                }
                Write::Head { head, version } => {
                    tx.execute("UPDATE meta SET value = CASE key WHEN 'head' THEN ?1 ELSE ?2 END WHERE key IN ('head', 'version')", params![head as i64, version as i64])?;
                }
                Write::Version { name, n } => {
                    tx.execute("INSERT OR REPLACE INTO versions VALUES (?1, ?2)", params![name, n as i64])?;
                }
                Write::View { target, key, value: Some(v) } => {
                    tx.execute("INSERT OR REPLACE INTO view VALUES (?1, ?2, ?3)", params![target as i64, key, v])?;
                }
                Write::View { target, key, value: None } => {
                    tx.execute("DELETE FROM view WHERE target = ?1 AND key = ?2", params![target as i64, key])?;
                }
                Write::Apply(changes) => {
                    mirror.project.apply_changes(&changes).map_err(|e| Error::State(format!("keeping the project's files up to date: {e}")))?;
                    touched.extend(mirror.units.update(&mirror.project, &changes));
                    changed.extend(changed_objects(&changes));
                }
                Write::Load { changes, loaded, dropped, away, gone, rows } => {
                    for (u, r, st) in rows {
                        mirror.index.set(u, Some(r.clone()));
                        if let Some(st) = st {
                            mirror.index.stamps.insert(u, st);
                        }
                        repaired.push((u, Some(r), st));
                    }
                    for u in dropped.iter().filter(|u| **u != Unit::Project) {
                        if touched.remove(u) {
                            let_go.retain(|(was, _, _)| was != u);
                            let_go.push((*u, units::row(&mirror.project, &mirror.units, *u), mirror.units.content(&mirror.project, *u)));
                        }
                    }
                    let (_, errors) = units::apply_loosely(&mut mirror.project, changes.clone());
                    if let Some(e) = errors.first() {
                        eprintln!("project: the writer's copy did not take a unit read or let go: {e}");
                    }
                    mirror.units.set_away(&mirror.project, away.into_iter().collect(), &gone);
                    mirror.units.update(&mirror.project, &changes);
                    mirror.loaded.extend(loaded);
                    for u in dropped {
                        mirror.loaded.remove(&u);
                    }
                }
                Write::Reindex => reindex = true,
                Write::Absorb { changes, files, tree, index } => {
                    if let Some(ix) = index {
                        mirror.index = *ix;
                    }
                    let (_, errors) = units::apply_loosely(&mut mirror.project, changes);
                    if let Some(e) = errors.first() {
                        eprintln!("project: the writer's copy did not take what was read back: {e}");
                    }
                    mirror.units = Units::build_with(&mirror.project, mirror.units.away());
                    for (u, f) in files {
                        match f {
                            Some(f) => mirror.files.insert(u, f),
                            None => mirror.files.remove(&u),
                        };
                    }
                    if let Some(t) = tree {
                        mirror.tree_base = *t;
                    }
                }
                w @ (Write::File { .. } | Write::Summary(_) | Write::Setting { .. }) => into_ebp.push(w),
                Write::Flush(f) => flushes.push(f),
                // Outside the transaction, once it is in.
                w @ (Write::Save(_) | Write::CopyTo(..)) => after.push(w),
            }
        }
        tx.commit()?;
        let mut tree: Option<(Content, Content)> = None;
        let mut rows: Vec<(Unit, Option<Row>, Option<FileStamp>)> = repaired;
        if reindex {
            touched.extend(mirror.loaded.iter().copied().filter(|u| *u != Unit::Project));
        }
        // Those let go of first (as they were then), then the rest as they are now: one
        // read and changed again since is written last, as it is.
        let kept = let_go.into_iter().map(|(u, row, content)| (u, Some((row, content))));
        for (unit, as_let_go) in kept.chain(touched.into_iter().map(|u| (u, None))).collect::<Vec<_>>() {
            if as_let_go.is_none() && unit != Unit::Project && !mirror.loaded.contains(&unit) {
                if mirror.index.rows.contains_key(&unit) {
                    // Never written from what isn't here: that would lose what it holds.
                    eprintln!("project: {unit:?} was changed without being read; its file is left as it is");
                    continue;
                }
                mirror.loaded.insert(unit); // a new one
            }
            let (row, content) = match as_let_go {
                Some((row, content)) => (row, content),
                None => (units::row(&mirror.project, &mirror.units, unit), mirror.units.content(&mirror.project, unit)),
            };
            if unit != Unit::Project {
                rows.push((unit, row, None));
            }
            match (unit, content) {
                (Unit::Project, Some(c)) => {
                    if c != mirror.tree_base {
                        tree = Some((std::mem::replace(&mut mirror.tree_base, c.clone()), c));
                    }
                }
                (Unit::Project, None) => {}
                (u, Some(c)) => {
                    let path = match mirror.files.get(&u) {
                        Some(p) => p.clone(),
                        None => {
                            let p = mirror.folder.join(store::file_name(u, &unit_name(&mirror.project, u)));
                            mirror.files.insert(u, p.clone());
                            p
                        }
                    };
                    store::write_unit(&path, u, &mirror.uid, &mirror.who, &c).map_err(|e| Error::State(format!("writing {}: {e}", path.display())))?;
                    let st = store::stamp(&path);
                    written.lock().unwrap().units.insert(path.clone(), (u, st));
                    // Its row stamped with the file as written.
                    if let Some(r) = rows.iter_mut().rev().find(|r| r.0 == u) {
                        r.2 = stamp_key(&st);
                    }
                }
                (u, None) => {
                    mirror.loaded.remove(&u);
                    if let Some(path) = mirror.files.remove(&u) {
                        let _ = std::fs::remove_file(&path);
                        written.lock().unwrap().units.insert(path, (u, None));
                    }
                }
            }
        }
        // The sequences not read that play something changed: their copies written again.
        if !changed.is_empty() {
            let stale: Vec<Unit> = mirror
                .index
                .rows
                .iter()
                .filter(|(u, r)| matches!(u, Unit::Sequence(_)) && !mirror.loaded.contains(u) && r.plays.iter().any(|c| changed.contains(c)))
                .map(|(u, _)| *u)
                .collect();
            for u in stale {
                let Some(path) = mirror.files.get(&u).cloned() else { continue };
                match Writer::copies_again(mirror, u, &path, &changed) {
                    Ok(row) => {
                        let st = store::stamp(&path);
                        written.lock().unwrap().units.insert(path.clone(), (u, st));
                        rows.push((u, Some(row), stamp_key(&st)));
                    }
                    Err(e) => eprintln!("project: keeping {}'s copies up to date: {e}", path.display()),
                }
            }
        }
        for (u, r, st) in &rows {
            mirror.index.set(*u, r.clone());
            if let Some(st) = st {
                mirror.index.stamps.insert(*u, *st);
            }
        }
        if tree.is_some() || !into_ebp.is_empty() || !rows.is_empty() || reindex {
            let write_ebp = |ebp: &mut Connection| -> Result<()> { Writer::write_ebp(ebp, into_ebp, tree, rows, reindex, written) };
            return match ebp {
                Some(ebp) => write_ebp(ebp),
                None => edit_file(&mirror.path, write_ebp),
            };
        }
        Ok(())
    }

    /// The project file's part of a batch: files and the summary, and the bins tree merged
    /// with what anyone else wrote since it was read.
    /// Sequence `u`'s file at `path`, not read here: its copies of the `changed` objects
    /// made as they are now (one deleted is kept as it was, so the sequence still plays).
    /// Returns its index row as it is then.
    fn copies_again(mirror: &Mirror, u: Unit, path: &Path, changed: &std::collections::BTreeSet<timeline::Id>) -> Result<Row> {
        // Read, changed and put back only if no one wrote it meanwhile (another machine
        // cutting in it): read again then, so their cut is never put back as it was.
        for _ in 0..5 {
            let read_as = store::stamp(path);
            let (unit, mut content) = store::read_unit(path).map_err(Error::State)?;
            if unit != u {
                return Err(Error::State(format!("{} is not {u:?}", path.display())));
            }
            let mut differs = false;
            for id in changed {
                if let Some(o) = mirror.project.objects.get(id)
                    && content.copies.get(id).is_some_and(|c| c != o)
                {
                    content.copies.insert(*id, o.clone());
                    differs = true;
                }
            }
            if !differs || store::write_unit_if(path, u, &mirror.uid, &mirror.who, &content, read_as).map_err(|e| Error::State(format!("writing {}: {e}", path.display())))? {
                return Ok(row_of_file(u, &content));
            }
        }
        Err(Error::State(format!("{} kept being written by someone else", path.display())))
    }

    fn write_ebp(ebp: &mut Connection, into_ebp: Vec<Write>, tree: Option<(Content, Content)>, rows: Vec<(Unit, Option<Row>, Option<FileStamp>)>, reindex: bool, written: &Mutex<Written>) -> Result<()> {
        {
            // Taken for writing at once: one that reads the tree first and then writes could
            // never wait its turn behind another machine's.
            let tx = ebp.transaction_with_behavior(rusqlite::TransactionBehavior::Immediate)?;
            for w in into_ebp {
                match w {
                    Write::File { id, name, data } => {
                        tx.execute("INSERT INTO files VALUES (?1, ?2, ?3)", params![id as i64, name, data])?;
                    }
                    Write::Summary(json) => {
                        tx.execute("INSERT OR REPLACE INTO summary VALUES ('summary', ?1)", [json])?;
                    }
                    Write::Setting { key, value: Some(json) } => {
                        tx.execute("INSERT OR REPLACE INTO summary VALUES (?1, ?2)", params![format!("setting.{key}"), json])?;
                    }
                    Write::Setting { key, value: None } => {
                        tx.execute("DELETE FROM summary WHERE key = ?1", [format!("setting.{key}")])?;
                    }
                    _ => {}
                }
            }
            if let Some((base, new)) = tree {
                let (disk, n) = read_tree(&tx)?;
                let (out, merged) = if disk == base { (new, false) } else { (store::merge(&disk, &base, &new), true) };
                tx.execute("INSERT OR REPLACE INTO tree VALUES ('project', ?1)", [serde_json::to_string(&out)?])?;
                tx.execute("INSERT OR REPLACE INTO meta VALUES ('tree_n', ?1)", [(n + 1) as i64])?;
                if !merged {
                    written.lock().unwrap().tree_n = n + 1;
                }
            }
            if !rows.is_empty() || reindex {
                tx.execute_batch(
                    "CREATE TABLE IF NOT EXISTS units (unit TEXT PRIMARY KEY, row TEXT NOT NULL);
                     CREATE TABLE IF NOT EXISTS unit_stamps (unit TEXT PRIMARY KEY, size INTEGER NOT NULL, mtime INTEGER NOT NULL)",
                )?;
                for (u, r, st) in rows {
                    match r {
                        Some(r) => tx.execute("INSERT OR REPLACE INTO units VALUES (?1, ?2)", params![store::unit_key(u), serde_json::to_string(&r)?])?,
                        None => tx.execute("DELETE FROM units WHERE unit = ?1", [store::unit_key(u)])?,
                    };
                    match st {
                        Some((n, t)) => tx.execute("INSERT OR REPLACE INTO unit_stamps VALUES (?1, ?2, ?3)", params![store::unit_key(u), n as i64, t])?,
                        None => tx.execute("DELETE FROM unit_stamps WHERE unit = ?1", [store::unit_key(u)])?,
                    };
                }
                if reindex {
                    tx.execute("INSERT OR REPLACE INTO meta VALUES ('indexed', 1)", [])?;
                }
                let n = index_n(&tx)?;
                tx.execute("INSERT OR REPLACE INTO meta VALUES ('index_n', ?1)", [(n + 1) as i64])?;
                let mut w = written.lock().unwrap();
                if w.index_n == n {
                    w.index_n = n + 1;
                }
            }
            tx.commit()?;
        }
        Ok(())
    }

    fn send(&self, w: Write) -> Result<()> {
        if let Some(e) = self.failed.lock().unwrap().as_ref() {
            return Err(Error::State(format!("the project can no longer be written: {e}")));
        }
        self.queued.fetch_add(1, Ordering::SeqCst);
        self.sent.fetch_add(1, Ordering::SeqCst);
        self.tx.as_ref().expect("writer running").send(w).map_err(|_| Error::State("the project writer has stopped".into()))
    }

    fn ask(&self, w: impl FnOnce(Sender<std::result::Result<(), String>>) -> Write) -> Result<()> {
        let (tx, rx) = channel();
        self.send(w(tx))?;
        rx.recv().map_err(|_| Error::State("the project writer has stopped".into()))?.map_err(Error::State)
    }

    /// Wait until everything sent so far is in the files.
    fn flush(&self) -> Result<()> {
        let (tx, rx) = channel();
        self.send(Write::Flush(tx))?;
        rx.recv().map_err(|_| Error::State("the project writer has stopped".into()))
    }
}

/// The project unit as the project file holds it, and how many times it has been written.
fn read_tree(db: &Connection) -> Result<(Content, u64)> {
    let json: Option<String> = db.query_row("SELECT value FROM tree WHERE key = 'project'", [], |r| r.get(0)).optional()?;
    let n: Option<i64> = db.query_row("SELECT value FROM meta WHERE key = 'tree_n'", [], |r| r.get(0)).optional()?;
    Ok((json.map(|j| serde_json::from_str(&j)).transpose()?.unwrap_or_default(), n.unwrap_or(0) as u64))
}

impl Drop for Document {
    /// Closing keeps what a list of projects shows of it up to date.
    fn drop(&mut self) {
        if self.read_only.is_none() {
            let _ = self.write_summary();
        }
    }
}

/// Where a project on shared storage is worked on, on this machine: the project file's
/// copy written before publishing, and each person's history.
fn work_dir(path: &Path) -> PathBuf {
    let abs = std::path::absolute(path).unwrap_or_else(|_| path.to_path_buf());
    shared::cache_root().join("projects").join(format!("{:016x}", shared::fnv(abs.as_os_str().as_encoded_bytes())))
}

/// Make `f`'s changes to the project file at `path`. In place; on shared storage (which
/// no database is safe on) on a copy here instead, taken while holding the file's short
/// write lock and published whole, so every machine reads a whole file and none loses
/// another's changes.
fn edit_file<T>(path: &Path, f: impl FnOnce(&mut Connection) -> Result<T>) -> Result<T> {
    if !shared::is_shared(path) {
        let mut db = Connection::open(path)?;
        db.busy_timeout(Duration::from_secs(5))?;
        return f(&mut db);
    }
    let _lock = shared::Brief::take(path, Duration::from_secs(10)).map_err(|e| Error::State(e.to_string()))?;
    let dir = work_dir(path);
    std::fs::create_dir_all(&dir).map_err(|e| Error::State(format!("making {}: {e}", dir.display())))?;
    let name = path.file_name().map(|n| n.to_string_lossy().into_owned()).unwrap_or_default();
    let copy = dir.join(format!("{name}.{}.writing", std::process::id()));
    let _ = std::fs::remove_file(&copy);
    if path.exists() {
        std::fs::copy(path, &copy).map_err(|e| Error::State(format!("copying {}: {e}", path.display())))?;
    }
    let out = {
        let mut db = Connection::open(&copy)?;
        db.pragma_update(None, "journal_mode", "DELETE")?;
        f(&mut db)?
    };
    let done = shared::publish(&copy, path).map_err(|e| Error::State(format!("publishing {}: {e}", path.display())));
    let _ = std::fs::remove_file(&copy);
    done?;
    Ok(out)
}

/// The project file at `path`, to read: on shared storage, this machine's copy of it as
/// last published (fetched again whenever it changes).
fn read_file(path: &Path) -> Result<Connection> {
    let at = if shared::is_shared(path) { shared::local(path).ok_or_else(|| Error::State(format!("{} is not there", path.display())))? } else { path.to_path_buf() };
    let db = Connection::open_with_flags(at, rusqlite::OpenFlags::SQLITE_OPEN_READ_ONLY | rusqlite::OpenFlags::SQLITE_OPEN_NO_MUTEX)?;
    db.busy_timeout(Duration::from_secs(5))?;
    Ok(db)
}

impl Mirror {
    /// On shared storage, this person's history put back there whole.
    fn publish_history(&self) -> std::io::Result<()> {
        match &self.history_share {
            Some(to) => {
                shared::publish(&self.history, to)?;
                // What the share holds now is what is here: noted, so opening again knows
                // the copy here needn't be fetched (history_here).
                let _ = std::fs::write(published_note(&self.history), stamp_note(to));
                Ok(())
            }
            None => Ok(()),
        }
    }
}

/// Where the copy of a history at `here` notes the shared file it was last the same as.
fn published_note(here: &Path) -> PathBuf {
    PathBuf::from(format!("{}.published", here.display()))
}

/// A shared file's size and change time, as published_note keeps them ("" if not there).
fn stamp_note(share: &Path) -> String {
    shared::stamp(share).map_or_else(String::new, |(len, t)| format!("{len} {t}"))
}

/// A consistent copy of a closed project at `to` (which must not exist): its file, with
/// anything still in its log folded in, and its folder of bins, sequences and histories.
pub fn copy_file(from: &Path, to: &Path) -> Result<()> {
    if to.exists() {
        return Err(Error::State(format!("{} already exists", to.display())));
    }
    read_summary(from)?;
    read_file(from)?.execute("VACUUM INTO ?1", [to.display().to_string()])?;
    store::copy_folder(from, to, &|a, b| {
        Connection::open_with_flags(a, rusqlite::OpenFlags::SQLITE_OPEN_READ_ONLY).and_then(|c| c.execute("VACUUM INTO ?1", [b.display().to_string()]).map(|_| ())).map_err(std::io::Error::other)
    })
    .map_err(|e| Error::State(format!("copying {}: {e}", store::folder(from).display())))?;
    Ok(())
}

/// Someone who has worked on a project: the machine (its id and name) and the user, and
/// when they first and last opened it for editing (unix seconds).
#[derive(Clone, Debug, serde::Serialize)]
pub struct Person {
    pub machine_id: String,
    pub machine: String,
    pub user: String,
    pub first: i64,
    pub last: i64,
}

/// Who made a bin: the user's name as people lists say it. A bin without it is
/// everyone's (made before bins were stamped).
pub const MADE_BY: &str = "editbrain.made_by";
/// On a bin, set by whoever made it: hidden from everyone else unless they show all.
pub const HIDE_FROM_OTHERS: &str = "editbrain.hide_from_others";

const PEOPLE: &str = "CREATE TABLE IF NOT EXISTS people (machine_id TEXT NOT NULL, user TEXT NOT NULL, machine TEXT NOT NULL, first INTEGER NOT NULL, last INTEGER NOT NULL, PRIMARY KEY (machine_id, user))";

/// Note in the project file at `path` that this person has it open for editing now: added
/// the first time, their machine's name and the time brought up to date after.
pub fn meet(path: &Path, machine_id: &str, machine: &str, user: &str, now: i64) -> Result<()> {
    edit_file(path, |db| {
        db.execute(PEOPLE, [])?;
        db.execute(
            "INSERT INTO people VALUES (?1, ?2, ?3, ?4, ?4) ON CONFLICT (machine_id, user) DO UPDATE SET machine = ?3, last = ?4",
            params![machine_id, user, machine, now],
        )?;
        Ok(())
    })
}

/// The people who have worked on the project file at `path`, the latest first; none for
/// a file from before people were kept.
pub fn people(path: &Path) -> Result<Vec<Person>> {
    let db = read_file(path)?;
    let has: bool = db.query_row("SELECT COUNT(*) FROM sqlite_master WHERE type = 'table' AND name = 'people'", [], |r| r.get::<_, i64>(0))? > 0;
    if !has {
        return Ok(Vec::new());
    }
    let mut q = db.prepare("SELECT machine_id, machine, user, first, last FROM people ORDER BY last DESC")?;
    let rows = q.query_map([], |r| Ok(Person { machine_id: r.get(0)?, machine: r.get(1)?, user: r.get(2)?, first: r.get(3)?, last: r.get(4)? }))?;
    Ok(rows.collect::<rusqlite::Result<_>>()?)
}

const BIN_VIEWS: &str = "CREATE TABLE IF NOT EXISTS bin_views (user TEXT PRIMARY KEY, view TEXT NOT NULL)";

/// A user's view of the bins (which they hide), as kept in the project file at `path`
/// under their name, so it follows them to every machine; None if never set.
pub fn bin_view(path: &Path, user: &str) -> Result<Option<String>> {
    let db = read_file(path)?;
    let has: bool = db.query_row("SELECT COUNT(*) FROM sqlite_master WHERE type = 'table' AND name = 'bin_views'", [], |r| r.get::<_, i64>(0))? > 0;
    if !has {
        return Ok(None);
    }
    Ok(db.query_row("SELECT view FROM bin_views WHERE user = ?1", params![user], |r| r.get(0)).optional()?)
}

/// Keep a user's view of the bins in the project file at `path`.
pub fn set_bin_view(path: &Path, user: &str, view: &str) -> Result<()> {
    edit_file(path, |db| {
        db.execute(BIN_VIEWS, [])?;
        db.execute("INSERT OR REPLACE INTO bin_views VALUES (?1, ?2)", params![user, view])?;
        Ok(())
    })
}

/// Take someone off the project file's list of people.
pub fn forget_person(path: &Path, machine_id: &str, user: &str) -> Result<bool> {
    edit_file(path, |db| {
        db.execute(PEOPLE, [])?;
        Ok(db.execute("DELETE FROM people WHERE machine_id = ?1 AND user = ?2", params![machine_id, user])? > 0)
    })
}


/// What a list of projects shows of the project file at `path` without opening it as a
/// project: its summary as last saved or closed (None from before summaries were kept),
/// or why it is not a project this engine reads.
pub fn read_summary(path: &Path) -> Result<Option<serde_json::Value>> {
    let db = read_file(path)?;
    let format: Option<i64> = db.query_row("SELECT value FROM meta WHERE key = 'schema'", [], |r| r.get(0)).optional().unwrap_or(None);
    match format {
        Some(FORMAT | SINGLE) => {}
        other => return Err(other_format(path, other.unwrap_or(0))),
    }
    let has: bool = db.query_row("SELECT COUNT(*) FROM sqlite_master WHERE type = 'table' AND name = 'summary'", [], |r| r.get::<_, i64>(0))? > 0;
    if !has {
        return Ok(None);
    }
    let json: Option<String> = db.query_row("SELECT value FROM summary WHERE key = 'summary'", [], |r| r.get(0)).optional()?;
    Ok(json.and_then(|j| serde_json::from_str(&j).ok()))
}

/// The project's settings in an open project file (none in one from before they were kept).
fn read_settings(db: &Connection) -> Result<BTreeMap<String, serde_json::Value>> {
    let has: bool = db.query_row("SELECT COUNT(*) FROM sqlite_master WHERE type = 'table' AND name = 'summary'", [], |r| r.get::<_, i64>(0))? > 0;
    if !has {
        return Ok(BTreeMap::new());
    }
    let mut q = db.prepare("SELECT key, value FROM summary WHERE key LIKE 'setting.%'")?;
    let rows = q.query_map([], |r| Ok((r.get::<_, String>(0)?, r.get::<_, String>(1)?)))?;
    let mut out = BTreeMap::new();
    for row in rows {
        let (k, v) = row?;
        if let Ok(v) = serde_json::from_str(&v) {
            out.insert(k.trim_start_matches("setting.").to_string(), v);
        }
    }
    Ok(out)
}

/// One of a project file's settings, read without opening it as a project (for lists).
pub fn read_setting(path: &Path, key: &str) -> Result<Option<serde_json::Value>> {
    let db = read_file(path)?;
    Ok(read_settings(&db)?.remove(key))
}

impl Drop for Writer {
    fn drop(&mut self) {
        self.tx = None;
        if let Some(t) = self.thread.take() {
            let _ = t.join();
        }
    }
}

/// Reads a project's files for `Document::follow_with`: on any thread.
#[derive(Clone)]
pub struct Looker {
    path: PathBuf,
    folder: PathBuf,
    /// The document reads the project file through a connection of its own (not on
    /// shared storage): none is opened here.
    own_ebp: bool,
    queued: Arc<AtomicUsize>,
    sent: Arc<AtomicUsize>,
}

/// What a look at a project's files found (`Looker::look`).
pub struct Look {
    of: Arc<AtomicUsize>,
    /// The document's writes sent when the look began, and whether any were on their way.
    sent: usize,
    busy: bool,
    ebp: Option<Connection>,
    /// The folder's bins and sequences, each with its size and time.
    listed: std::io::Result<Vec<(PathBuf, store::Stamp)>>,
}

impl Looker {
    pub fn path(&self) -> &Path {
        &self.path
    }

    /// The project file (on shared storage this machine's copy of it, made again if the
    /// file changed) and its folder's listing.
    pub fn look(&self) -> Result<Look> {
        let (sent, busy) = (self.sent.load(Ordering::SeqCst), self.queued.load(Ordering::SeqCst) > 0);
        let ebp = if self.own_ebp { None } else { Some(read_file(&self.path)?) };
        let listed = store::try_list(&self.folder).map(|l| l.into_iter().map(|f| { let st = store::stamp(&f); (f, st) }).collect());
        Ok(Look { of: self.sent.clone(), sent, busy, ebp, listed })
    }
}

pub struct Document {
    project: Project,
    /// For reading back entries older than the cache; the writer owns the writing.
    reader: Connection,
    /// The project file, for reading what others wrote to it (None on shared storage:
    /// read from this machine's copy each time).
    ebp: Option<Connection>,
    path: PathBuf,
    writer: Writer,
    /// The newest journal entries, oldest first, numbered without a gap.
    cache: VecDeque<Entry>,
    versions: BTreeMap<String, u64>,
    /// Journal entries 1..=head are applied.
    head: u64,
    /// The last journal entry; past head are entries redo brings back.
    top: u64,
    /// Journal entries 1..=on_file are in the file as they were when it was opened: read
    /// from it without waiting for the writer.
    on_file: u64,
    /// Bumped by every edit, undo and redo.
    version: u64,
    recent: VecDeque<Update>,
    open: Option<Pending>,
    /// An open preview: its edits so far (made to `project`, the working copy), and the
    /// project as committed.
    preview: Option<(Pending, Box<Project>)>,
    /// The project's settings (the AI policy...): in the project file, shared by everyone
    /// who opens it, and never in undo.
    settings: BTreeMap<String, serde_json::Value>,
    /// The view, by object: how it was left, kept out of undo.
    view: BTreeMap<u64, BTreeMap<String, serde_json::Value>>,
    uid: i64,
    /// Why nothing may change it, if nothing may: someone else holds it.
    /// Asked before each edit, undo or redo with the bins and sequences it changes: an
    /// error refuses it, saying why (someone else holds one).
    guard: Option<Guard>,
    /// Where everything lives, kept up to date while there is a guard.
    units: Option<Units>,
    read_only: Option<String>,
    /// The project's folder of bins and sequences.
    folder: PathBuf,
    /// Each bin's and sequence's file as last read or seen written here.
    seen: std::collections::HashMap<PathBuf, (Unit, store::Stamp)>,
    /// Files read that did not all go in (see `follow`), and how often each was tried again.
    again: std::collections::HashMap<PathBuf, u32>,
    /// The project unit's count as last read or written here.
    tree_n: u64,
    /// Each bin's and sequence's file.
    files: BTreeMap<Unit, PathBuf>,
    /// The bins and sequences read (the project's own unit always is).
    loaded: std::collections::BTreeSet<Unit>,
    index: Index,
    /// The index's count as last read here.
    index_n: u64,
    /// When each bin and sequence read was last needed.
    used: std::collections::HashMap<Unit, std::time::Instant>,
    /// Who a new bin is made by (MADE_BY): the user working here.
    maker: Option<String>,
    _history: store::HistoryLock,
}

/// What an older or newer project file says when it is refused.
fn other_format(path: &Path, format: i64) -> Error {
    let made = if format < FORMAT { "an earlier" } else { "a later" };
    Error::State(format!(
        "{} is a format {format} project, made by {made} editbrain; this engine reads formats {SINGLE} and {FORMAT}: open it with the editbrain that made it",
        path.display()
    ))
}

fn random_id() -> Result<i64> {
    let mut b = [0u8; 8];
    platform::random::fill(&mut b).map_err(|e| Error::State(format!("no random id: {e}")))?;
    Ok((u64::from_le_bytes(b) >> 1) as i64)
}

const HISTORY_TABLES: &str = "CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value INTEGER NOT NULL);
     CREATE TABLE IF NOT EXISTS journal (n INTEGER PRIMARY KEY, label TEXT NOT NULL, changes TEXT NOT NULL, undo TEXT NOT NULL);
     CREATE TABLE IF NOT EXISTS journal_notes (n INTEGER PRIMARY KEY, at INTEGER NOT NULL, units TEXT NOT NULL);
     CREATE TABLE IF NOT EXISTS versions (name TEXT PRIMARY KEY, n INTEGER NOT NULL);
     CREATE TABLE IF NOT EXISTS view (target INTEGER NOT NULL, key TEXT NOT NULL, value TEXT NOT NULL, PRIMARY KEY (target, key));
     INSERT OR IGNORE INTO meta VALUES ('head', 0), ('version', 0);";

const PROJECT_TABLES: &str = "CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value INTEGER NOT NULL);
     CREATE TABLE IF NOT EXISTS tree (key TEXT PRIMARY KEY, value TEXT NOT NULL);
     CREATE TABLE IF NOT EXISTS files (id INTEGER PRIMARY KEY, name TEXT NOT NULL, data BLOB NOT NULL);
     CREATE TABLE IF NOT EXISTS summary (key TEXT PRIMARY KEY, value TEXT NOT NULL);";

/// A project kept in one file, as its journal says it is at head.
fn load_single(db: &Connection) -> Result<Project> {
    let head = db.query_row("SELECT value FROM meta WHERE key = 'head'", [], |r| r.get::<_, i64>(0)).optional()?.unwrap_or(0) as u64;
    let snap: Option<(i64, String)> =
        db.query_row("SELECT n, state FROM snapshots WHERE n <= ?1 ORDER BY n DESC LIMIT 1", [head as i64], |r| Ok((r.get(0)?, r.get(1)?))).optional()?;
    let (mut project, from) = match snap {
        Some((n, s)) => (Project::restore(&serde_json::from_str::<Snapshot>(&s)?)?, n as u64),
        None => (Project::new(), 0),
    };
    let mut q = db.prepare("SELECT changes FROM journal WHERE n > ?1 AND n <= ?2 ORDER BY n")?;
    let rows = q.query_map(params![from as i64, head as i64], |r| r.get::<_, String>(0))?;
    for row in rows {
        let changes: Vec<Change> = serde_json::from_str(&row?)?;
        project.apply_changes(&changes)?;
    }
    project.settle_numbers();
    Ok(project)
}

/// Give everything one home before a project is split: a clip listed in more than one
/// bin is copied into each after the first (no clip is shared), a sequence in more than
/// one stays in the first, and clips, multicams and sequences in no bin go into a new bin,
/// "Unbinned".
fn one_home_each(p: &mut Project) -> Result<()> {
    use timeline::media_use::{BIN, CONTENTS, NAME};
    let mut owned: std::collections::HashSet<u64> = std::collections::HashSet::new();
    let bins: Vec<timeline::Object> = p.objects.values().filter(|o| o.kind == BIN).cloned().collect();
    for b in bins {
        let mut out = Vec::new();
        let mut changed = false;
        for id in units::contents_of(&b) {
            if !p.contains(id) || owned.insert(id) {
                out.push(id);
                continue;
            }
            changed = true;
            if let Some(o) = p.objects.get(&id).cloned() {
                let copy = p.alloc();
                p.apply(Change::AddObject(timeline::Object { id: copy, ..o }))?;
                let marks: Vec<timeline::Annotation> = p.annotations.values().filter(|a| a.target == id).cloned().collect();
                for a in marks {
                    let aid = p.alloc();
                    p.apply(Change::AddAnnotation(timeline::Annotation { id: aid, target: copy, ..a }))?;
                }
                owned.insert(copy);
                out.push(copy);
            }
        }
        if changed {
            let list = timeline::Value::List(out.into_iter().map(|i| timeline::Value::Int(i as i64)).collect());
            p.apply(Change::SetProp { target: b.id, key: CONTENTS.into(), value: Some(list) })?;
        }
    }
    let loose: Vec<u64> = p
        .objects
        .values()
        .filter(|o| o.kind == timeline::clip::CLIP || o.kind == timeline::multicam::MULTICAM)
        .map(|o| o.id)
        .chain(p.sequences.keys().copied())
        .filter(|id| !owned.contains(id))
        .collect();
    if !loose.is_empty() {
        let id = p.alloc();
        let list = timeline::Value::List(loose.into_iter().map(|i| timeline::Value::Int(i as i64)).collect());
        let props = BTreeMap::from([(NAME.to_string(), timeline::Value::from("Unbinned")), (CONTENTS.to_string(), list)]);
        p.apply(Change::AddObject(timeline::Object { id, kind: BIN.into(), props }))?;
    }
    Ok(())
}

/// The project a backup was kept of, if `path` is one: the copy of a project in one file
/// kept as it was split into bins ("MyFilm (before bins)"), marked so as it is made, and
/// one named so from before backups were marked. None once restored (`restore_backup`)
/// or for any other project.
pub fn backup_of(path: &Path) -> Option<String> {
    let db = read_file(path).ok()?;
    let format: Option<i64> = db.query_row("SELECT value FROM meta WHERE key = 'schema'", [], |r| r.get(0)).optional().ok()?;
    if format != Some(SINGLE) {
        return None;
    }
    backup_in(&db, path)
}

fn backup_in(db: &Connection, path: &Path) -> Option<String> {
    let meta = |k: &str| db.query_row("SELECT value FROM meta WHERE key = ?1", [k], |r| r.get::<_, rusqlite::types::Value>(0)).optional().ok().flatten();
    if meta("restored").is_some() {
        return None;
    }
    match meta("backup_of") {
        Some(rusqlite::types::Value::Text(of)) => return Some(of),
        Some(rusqlite::types::Value::Integer(n)) => return Some(n.to_string()),  // a name of digits
        _ => {}
    }
    let stem = path.file_stem()?.to_string_lossy().into_owned();
    stem.strip_suffix(" (before bins)").map(str::to_owned)
}

/// A backup (`backup_of`) copied to `to` as a project of its own: opened, it is split into
/// bins like any project in one file, keeping no backup of itself.
pub fn restore_backup(from: &Path, to: &Path) -> Result<()> {
    if backup_of(from).is_none() {
        return Err(Error::State(format!("{} is not a backup", from.display())));
    }
    if to.exists() {
        return Err(Error::State(format!("there is already a project at {}", to.display())));
    }
    read_file(from)?.execute("VACUUM INTO ?1", [to.display().to_string()])?;
    let db = Connection::open(to)?;
    // A project of its own: given its own id as it opens.
    db.execute_batch("DELETE FROM meta WHERE key IN ('backup_of', 'uid'); INSERT OR REPLACE INTO meta VALUES ('restored', 1);")?;
    Ok(())
}

/// Split a project kept in one file (format SINGLE) into its files: the file as it was
/// is kept beside it first, and its journal becomes this person's history.
fn convert(path: &Path, ebp: &Connection, uid: &str, who: &str) -> Result<()> {
    let stem = path.file_stem().map(|s| s.to_string_lossy().into_owned()).unwrap_or_default();
    let ext = path.extension().map(|s| s.to_string_lossy().into_owned()).unwrap_or_else(|| "ebp".into());
    let before = path.with_file_name(format!("{stem} (before bins).{ext}"));
    // A backup opened as a project of its own (restore_backup) keeps no backup of itself.
    let restored = ebp.query_row("SELECT COUNT(*) FROM meta WHERE key = 'restored'", [], |r| r.get::<_, i64>(0))? > 0;
    if !restored && !before.exists() {
        ebp.execute("VACUUM INTO ?1", [before.display().to_string()])?;
        // Marked, so it is listed as a backup and never opened (and split) by mistake.
        Connection::open(&before)?.execute("INSERT OR REPLACE INTO meta VALUES ('backup_of', ?1)", [&stem])?;
    }
    let mut p = load_single(ebp)?;
    p.set_writer(Project::random_writer());
    one_home_each(&mut p)?;
    let folder = store::folder(path);
    store::claim_folder(&folder, uid, false).map_err(|e| Error::State(format!("making {}: {e}", folder.display())))?;
    // The journal, views and versions become this person's history.
    let (history, _lock) = store::history(&folder, who).map_err(|e| Error::State(format!("making the history: {e}")))?;
    if !history.exists() {
        ebp.execute("VACUUM INTO ?1", [history.display().to_string()])?;
        let h = Connection::open(&history)?;
        h.execute_batch("DROP TABLE IF EXISTS snapshots; DROP TABLE IF EXISTS files; DROP TABLE IF EXISTS summary; DROP TABLE IF EXISTS people; DELETE FROM meta WHERE key NOT IN ('head', 'version'); VACUUM;")?;
    }
    let u = Units::build(&p);
    let mut tree = Content::default();
    for unit in u.all(&p) {
        let Some(c) = u.content(&p, unit) else { continue };
        match unit {
            Unit::Project => tree = c,
            _ => {
                let name = unit_name(&p, unit);
                let file = folder.join(store::file_name(unit, &name));
                store::write_unit(&file, unit, uid, who, &c).map_err(|e| Error::State(format!("writing {}: {e}", file.display())))?;
            }
        }
    }
    ebp.execute_batch(PROJECT_TABLES)?;
    ebp.execute("INSERT OR REPLACE INTO tree VALUES ('project', ?1)", [serde_json::to_string(&tree)?])?;
    ebp.execute_batch(&format!(
        "DROP TABLE IF EXISTS journal; DROP TABLE IF EXISTS snapshots; DROP TABLE IF EXISTS versions; DROP TABLE IF EXISTS view;
         DELETE FROM meta WHERE key IN ('head', 'version');
         INSERT OR REPLACE INTO meta VALUES ('schema', {FORMAT}), ('tree_n', 1);"
    ))?;
    ebp.execute_batch("VACUUM")?;
    ebp.pragma_update(None, "journal_mode", "DELETE")?;
    eprintln!("project: {} split into its bins and sequences in {}; as it was: {}", path.display(), folder.display(), before.display());
    Ok(())
}

/// What a new bin's or sequence's file is named after.
fn unit_name(p: &Project, unit: Unit) -> String {
    match unit {
        Unit::Bin(b) => match p.objects.get(&b).and_then(|o| o.props.get(timeline::media_use::NAME)) {
            Some(timeline::Value::Text(t)) => t.clone(),
            _ => "Bin".into(),
        },
        Unit::Sequence(s) => p.sequences.get(&s).map_or_else(|| "Sequence".into(), |s| s.name.clone()),
        Unit::Project => String::new(),
    }
}

impl Document {
    /// Open the project at `path`, creating it with an empty project if missing.
    pub fn open(path: &Path) -> Result<Document> {
        Document::open_as(path, &who())
    }

    /// Open the project at `path` as `who` ("<machine id>-<user>"): whose history it keeps.
    pub fn open_as(path: &Path, who: &str) -> Result<Document> {
        let existed = path.exists();
        // On shared storage the project file is never a live database: read from this
        // machine's copy, changed on a copy and published whole (see edit_file).
        let on_share = shared::is_shared(path);
        let uid = edit_file(path, |ebp| Document::start_file(path, ebp, who))?;
        let folder = store::folder(path);
        store::claim_folder(&folder, &uid.to_string(), !existed).map_err(|e| Error::State(format!("making {}: {e}", folder.display())))?;
        // Everything, from the project file and each bin's and sequence's file.
        let db = read_file(path)?;
        let (tree, tree_n) = read_tree(&db)?;
        let index = if indexed(&db)? { Some((Index::read(&db)?, index_n(&db)?)) } else { None };
        let settings = read_settings(&db)?;
        drop(db);
        let mut doc = Document::open_parts(path, who, on_share, uid, folder, tree, tree_n, index)?;
        doc.settings = settings;
        Ok(doc)
    }

    /// The project file made ready: made if new, its format looked at (and an older one
    /// converted), given an id if it has none. Returns the id.
    fn start_file(path: &Path, ebp: &mut Connection, who: &str) -> Result<i64> {
        // Look at the format before touching the file, so a refused one is left as it was.
        let has_meta: bool = ebp.query_row("SELECT COUNT(*) FROM sqlite_master WHERE type = 'table' AND name = 'meta'", [], |r| r.get::<_, i64>(0))? > 0;
        let meta = |db: &Connection, k: &str| -> Result<Option<i64>> { Ok(db.query_row("SELECT value FROM meta WHERE key = ?1", [k], |r| r.get(0)).optional()?) };
        let format = if has_meta { meta(&ebp, "schema")? } else { None };
        if has_meta && format != Some(FORMAT) && format != Some(SINGLE) {
            return Err(other_format(path, format.unwrap_or(0)));
        }
        if !has_meta {
            ebp.pragma_update(None, "journal_mode", "DELETE")?;
            ebp.execute_batch(PROJECT_TABLES)?;
            ebp.execute("INSERT INTO meta VALUES ('schema', ?1), ('tree_n', 0)", [FORMAT])?;
        }
        // The project's own id, the same wherever its file goes: what a library made for
        // it remembers it by. Older files are given one as they open.
        let uid = match meta(&ebp, "uid")? {
            Some(u) => u,
            None => {
                let u = random_id()?;
                ebp.execute("INSERT INTO meta VALUES ('uid', ?1)", [u])?;
                u
            }
        };
        if format == Some(SINGLE) {
            if let Some(of) = backup_in(ebp, path) {
                return Err(Error::State(format!("{} is the copy of {of} kept from before it was split into bins: open it as a project of its own (RestoreBackup)", path.display())));
            }
            convert(path, ebp, &uid.to_string(), who)?;
        }
        Ok(uid)
    }

    #[allow(clippy::too_many_arguments)]
    #[allow(clippy::too_many_arguments)]
    fn open_parts(path: &Path, who: &str, on_share: bool, uid: i64, folder: PathBuf, tree: Content, tree_n: u64, index: Option<(Index, u64)>) -> Result<Document> {
        // The bin tree only: each bin and sequence is read when it is needed (`load`).
        // Without a whole index (a project from before it was kept), every one is read
        // now and the index made.
        let mut files: BTreeMap<Unit, PathBuf> = BTreeMap::new();
        let mut seen = std::collections::HashMap::new();
        let whole = index.is_some();
        let (index, index_n) = index.unwrap_or_default();
        let mut unread = Vec::new();
        for f in store::list(&folder) {
            let st = store::stamp(&f);
            let unit = match store::unit_named(&f) {
                Some(u) => u,
                None => match store::read_unit(&f) {
                    Ok((u, _)) => u,
                    Err(e) => {
                        eprintln!("project: {e}");
                        continue;
                    }
                },
            };
            if let Some(other) = files.insert(unit, f.clone()) {
                eprintln!("project: {} and {} are the same {unit:?}; reading the second", other.display(), f.display());
            }
            seen.insert(f, (unit, st));
            if !whole || !index.rows.contains_key(&unit) {
                unread.push(unit); // read at once: not in the index
            }
        }
        let mut project = Project::new();
        let (_, errors) = units::apply_loosely(&mut project, units::changes_to(None, &[(Unit::Project, Content::default(), Some(tree.clone()))]));
        for e in errors.iter().take(20) {
            eprintln!("project: reading {}: {e}", path.display());
        }
        // New ids this time round under a tag of its own: see timeline::Project::alloc.
        project.set_writer(Project::random_writer());
        project.note_ids(index.of.keys().copied());
        // This person's history: undo steps, versions and the view.
        let (history, lock) = store::history(&folder, who).map_err(|e| Error::State(format!("opening the history: {e}")))?;
        // On shared storage it's worked on here and published whole (on saving and closing).
        let (history, history_share) = if on_share { (Document::history_here(path, &history)?, Some(history)) } else { (history, None) };
        let db = Connection::open(&history)?;
        db.pragma_update(None, "journal_mode", "WAL")?;
        db.pragma_update(None, "synchronous", "NORMAL")?;
        // Checkpoints are the writer's, made when the picture is still.
        db.pragma_update(None, "wal_autocheckpoint", 0)?;
        db.execute_batch(HISTORY_TABLES)?;
        let meta = |db: &Connection, k: &str| -> Result<Option<i64>> { Ok(db.query_row("SELECT value FROM meta WHERE key = ?1", [k], |r| r.get(0)).optional()?) };
        let head = meta(&db, "head")?.unwrap_or(0) as u64;
        let version = meta(&db, "version")?.unwrap_or(0) as u64;
        let top: u64 = db.query_row("SELECT COALESCE(MAX(n), 0) FROM journal", [], |r| r.get::<_, i64>(0))? as u64;
        let versions = {
            let mut q = db.prepare("SELECT name, n FROM versions")?;
            let rows = q.query_map([], |r| Ok((r.get::<_, String>(0)?, r.get::<_, i64>(1)? as u64)))?;
            rows.collect::<rusqlite::Result<_>>()?
        };
        let mut view: BTreeMap<u64, BTreeMap<String, serde_json::Value>> = BTreeMap::new();
        {
            let mut q = db.prepare("SELECT target, key, value FROM view")?;
            let rows = q.query_map([], |r| Ok((r.get::<_, i64>(0)? as u64, r.get::<_, String>(1)?, r.get::<_, String>(2)?)))?;
            for row in rows {
                let (target, key, value) = row?;
                view.entry(target).or_default().insert(key, serde_json::from_str(&value)?);
            }
        }
        let reader = Connection::open(&history)?;
        let open_ebp = || -> Result<Connection> {
            let c = Connection::open(path)?;
            c.busy_timeout(Duration::from_secs(5))?;
            Ok(c)
        };
        let (ebp, reader_ebp) = if on_share { (None, None) } else { (Some(open_ebp()?), Some(open_ebp()?)) };
        let mirror = Mirror {
            units: Units::build(&project),
            loaded: std::collections::BTreeSet::from([Unit::Project]),
            index: index.clone(),
            project: project.clone(),
            files: files.clone(),
            tree_base: tree,
            path: path.to_path_buf(),
            folder: folder.clone(),
            history: history.clone(),
            history_share,
            uid: uid.to_string(),
            who: who.into(),
        };
        let writer = Writer::start(db, ebp, mirror);
        {
            let mut w = writer.written.lock().unwrap();
            w.tree_n = tree_n;
            w.index_n = index_n;
        }
        let units = Some(Units::build(&project));
        let mut doc = Document {
            project,
            reader,
            ebp: reader_ebp,
            path: path.to_path_buf(),
            writer,
            cache: VecDeque::with_capacity(CACHE + 1),
            versions,
            head,
            top,
            on_file: top,
            version,
            recent: VecDeque::with_capacity(RECENT + 1),
            open: None,
            preview: None,
            view,
            settings: BTreeMap::new(),
            uid,
            read_only: None,
            guard: None,
            units: None,
            folder,
            seen,
            again: Default::default(),
            tree_n,
            files,
            loaded: std::collections::BTreeSet::from([Unit::Project]),
            index,
            index_n,
            used: std::collections::HashMap::new(),
            maker: None,
            _history: lock,
        };
        let _ = &units;
        doc.units = units;
        doc.load(&unread)?;
        doc.project.settle_numbers();
        if !whole {
            doc.writer.send(Write::Reindex)?;
        }
        Ok(doc)
    }

    /// Read bins and sequences not read yet: what they hold made part of the project as
    /// it is (no undo step; nothing is written). A sequence's copies of the clips it plays
    /// come with it, held as copies while their own bins aren't read; one whose clip is
    /// in no bin now is the sequence's own. Returns how many were read.
    pub fn load(&mut self, units: &[Unit]) -> Result<usize> {
        let mut want: Vec<Unit> = units.iter().copied().filter(|u| *u != Unit::Project && !self.loaded.contains(u)).collect();
        want.sort();
        want.dedup();
        if want.is_empty() {
            return Ok(0);
        }
        let mut got = Vec::new();
        for &u in &want {
            if !self.can_load(u) {
                continue;
            }
            let path = &self.files[&u];
            // Stamped before it is read: a file changed meanwhile is taken as not known.
            let stamp = store::stamp(path);
            let (unit, content) = store::read_unit(path).map_err(Error::State)?;
            if unit != u {
                return Err(Error::State(format!("{} holds {unit:?}, not {u:?}", path.display())));
            }
            got.push((u, content, stamp));
        }
        // A sequence read that plays a clip it holds no copy of (its file written while
        // the clip was taken for another bin's): the clip's own bin is read with it, so
        // none of its items is left out for want of its clip.
        loop {
            let have: std::collections::HashSet<timeline::Id> = got.iter().flat_map(|(_, c, _)| c.objects.keys().chain(c.copies.keys())).copied().collect();
            let mut more: std::collections::BTreeSet<Unit> = Default::default();
            for (_, c, _) in &got {
                for it in c.sequences.values().flat_map(|q| &q.tracks).flat_map(|t| &t.items) {
                    if let timeline::Source::Clip { clip, .. } = &it.source
                        && !have.contains(clip)
                        && !self.project.objects.contains_key(clip)
                        && let Some(&b) = self.index.of.get(clip).filter(|u| matches!(u, Unit::Bin(_)))
                        && !self.loaded.contains(&b)
                        && self.can_load(b)
                        && !got.iter().any(|(u, ..)| *u == b)
                    {
                        more.insert(b);
                    }
                }
            }
            if more.is_empty() {
                break;
            }
            for u in more {
                let path = &self.files[&u];
                let stamp = store::stamp(path);
                let (unit, content) = store::read_unit(path).map_err(Error::State)?;
                if unit != u {
                    return Err(Error::State(format!("{} holds {unit:?}, not {u:?}", path.display())));
                }
                got.push((u, content, stamp));
            }
        }
        // Which bins are read, and why, for looking into it (EDITBRAIN_LOG_READS=1).
        if std::env::var_os("EDITBRAIN_LOG_READS").is_some() && !got.is_empty() {
            let names: Vec<String> = got.iter().map(|(u, ..)| self.index.rows.get(u).map(|r| r.name.clone()).unwrap_or_else(|| format!("{u:?}"))).collect();
            eprintln!("{} project: read {}: {}", when(), names.len(), names.join(", "));
        }
        self.merge_read(got)
    }

    /// Whether unit `u`, not read, may hold more than its index row says: its file is not
    /// as it was when the row was made (or that isn't known), so the row isn't answered
    /// from until it is read.
    fn suspect(&self, u: Unit) -> bool {
        if self.loaded.contains(&u) || !self.can_load(u) {
            return false;
        }
        let now = self.files.get(&u).and_then(|f| self.seen.get(f)).and_then(|s| stamp_key(&s.1));
        now.is_none() || self.index.stamps.get(&u) != now.as_ref()
    }

    /// The bins (with `bins_only`) or bins and sequences not read whose index rows may be
    /// behind their files.
    pub fn suspect_units(&self, bins_only: bool) -> Vec<Unit> {
        self.files.keys().copied().filter(|u| (!bins_only || matches!(u, Unit::Bin(_))) && self.suspect(*u)).collect()
    }

    /// Read the bins (or bins and sequences) whose index rows may be behind their files,
    /// so nothing is answered from a row that lacks what is there. Returns how many.
    pub fn read_suspect(&mut self, bins_only: bool) -> Result<usize> {
        let want = self.suspect_units(bins_only);
        self.load(&want)
    }

    /// Whether unit `u` can be read now: not written yet (someone else's, still on its
    /// way), it is left unread, so it is read once its file is there; nor a bin not yet
    /// in the tree here (someone else's, the tree still to be read back), whose contents
    /// would have nowhere to go.
    fn can_load(&self, u: Unit) -> bool {
        self.files.contains_key(&u) && !matches!(u, Unit::Bin(b) if !self.project.objects.contains_key(&b))
    }

    /// The bins and sequences not read yet that can be, and their files: for reading
    /// elsewhere (`read_file`) and merging here (`merge_parsed`).
    pub fn unread_files(&self) -> Vec<(Unit, PathBuf)> {
        self.files.iter().filter(|(u, _)| !self.loaded.contains(u) && self.can_load(**u)).map(|(u, p)| (*u, p.clone())).collect()
    }

    /// A bin's or sequence's file read and parsed, on any thread, with its stamp (size
    /// and time) when read: what `merge_parsed` takes.
    pub fn read_file(u: Unit, path: &Path) -> std::result::Result<Parsed, String> {
        let stamp = file_stamp(path);
        let (unit, content) = store::read_unit(path)?;
        if unit != u {
            return Err(format!("{} holds {unit:?}, not {u:?}", path.display()));
        }
        Ok(Parsed { unit: u, path: path.to_path_buf(), stamp, content })
    }

    /// Bins and sequences read elsewhere (`read_file`) made part of the project as `load`
    /// makes them; one read already, or no longer readable, is passed over, and one whose
    /// file changed since it was read is read again here. Returns how many were read.
    pub fn merge_parsed(&mut self, parsed: Vec<Parsed>) -> Result<usize> {
        let mut got = Vec::new();
        for p in parsed {
            if self.loaded.contains(&p.unit) || !self.can_load(p.unit) || self.files[&p.unit] != p.path {
                continue;
            }
            if file_stamp(&p.path) == p.stamp {
                got.push((p.unit, p.content, p.stamp));
            } else {
                let stamp = store::stamp(&p.path);
                let (_, content) = store::read_unit(&p.path).map_err(Error::State)?;
                got.push((p.unit, content, stamp));
            }
        }
        self.merge_read(got)
    }

    fn merge_read(&mut self, got: Vec<(Unit, Content, store::Stamp)>) -> Result<usize> {
        if got.is_empty() {
            return Ok(0);
        }
        let want: Vec<Unit> = got.iter().map(|(u, ..)| *u).collect();
        let stamps: Vec<(Unit, store::Stamp)> = got.iter().map(|(u, _, s)| (*u, *s)).collect();
        let mut read: Vec<(Unit, Content, Option<Content>)> = Vec::new();
        let mut copies: BTreeMap<timeline::Id, (timeline::Object, Unit)> = BTreeMap::new();
        for (u, mut content, _) in got {
            for (id, o) in std::mem::take(&mut content.copies) {
                copies.entry(id).or_insert((o, u));
            }
            read.push((u, Content::default(), Some(content)));
        }
        let mut changes = units::changes_to(Some(&self.project), &read);
        // What the units read hold themselves is theirs, never a copy.
        let theirs: std::collections::BTreeSet<timeline::Id> = read.iter().flat_map(|(_, _, c)| c.as_ref().map(|c| c.objects.keys().copied().collect::<Vec<_>>()).unwrap_or_default()).collect();
        let mut away: Vec<(timeline::Id, Unit)> = Vec::new();
        for (id, (o, seq)) in copies {
            if theirs.contains(&id) {
                continue;
            }
            // Its own bin's (from the index) if that isn't read; else, being read or held,
            // the copy isn't needed.
            let owner = self.index.of.get(&id).copied().filter(|u| matches!(u, Unit::Bin(_)));
            match owner {
                Some(b) if self.loaded.contains(&b) || read.iter().any(|(u, ..)| *u == b) => continue,
                Some(b) => away.push((id, b)),
                None if self.project.objects.contains_key(&id) => continue,
                None => away.push((id, seq)),
            }
            if !self.project.objects.contains_key(&id) {
                changes.insert(0, Change::AddObject(o));
            }
        }
        let gone: Vec<timeline::Id> = theirs.iter().copied().filter(|id| self.units().is_away(*id)).collect();
        let (done, errors) = units::apply_loosely(&mut self.project, changes);
        for e in errors.iter().take(20) {
            eprintln!("project: reading {want:?}: {e}");
        }
        if let Some((_, committed)) = &mut self.preview {
            let _ = units::apply_loosely(committed, done.clone());
        }
        let p = &self.project;
        if let Some(u) = &mut self.units {
            u.set_away(p, away.iter().copied().collect(), &gone);
            u.update(p, &done);
        }
        let want: Vec<Unit> = read.iter().map(|(u, ..)| *u).collect();
        self.loaded.extend(want.iter().copied());
        let now = std::time::Instant::now();
        for &u in &want {
            self.used.insert(u, now);
        }
        // Each one's index row as what was read makes it: one that was behind (a clip its
        // file holds that its row lacked, which answered "no object") is put
        // right here and in the project file, with the file's stamp.
        let mut rows = Vec::new();
        for (u, stamp) in stamps {
            if let Some(f) = self.files.get(&u).cloned() {
                self.seen.insert(f, (u, stamp));
            }
            let Some(row) = units::row(&self.project, self.units(), u) else { continue };
            let st = stamp_key(&stamp);
            if self.index.rows.get(&u) == Some(&row) && st.is_some() && self.index.stamps.get(&u) == st.as_ref() {
                continue;
            }
            self.index.set(u, Some(row.clone()));
            if let Some(st) = st {
                self.index.stamps.insert(u, st);
            }
            if self.read_only.is_none() {
                rows.push((u, row, st));
            }
        }
        self.writer.send(Write::Load { changes: done, loaded: want.clone(), dropped: Vec::new(), away, gone, rows })?;
        Ok(want.len())
    }

    /// Read what `ids` need: each id the project doesn't hold (in a bin or sequence not
    /// read), each bin named (for its contents), and with `edit` each held only as a copy
    /// (it is changed in its own bin). Returns how many bins and sequences were read.
    /// An id nobody knows, while some bin's or sequence's row may be behind its file,
    /// has those read first: it may be in one of them.
    pub fn ensure(&mut self, ids: &[timeline::Id], edit: bool) -> Result<usize> {
        let mut want = Vec::new();
        let mut unknown = false;
        let now = std::time::Instant::now();
        for &id in ids {
            // Held already: its unit kept from being let go of, nothing read; but a bin
            // named is read (its contents), and one held as a copy is read to be changed.
            let home = self.units().unit_of(id);
            if let Some(u) = home.filter(|u| self.loaded.contains(u)) {
                self.used.insert(u, now);
            }
            let u = if let Some(o) = self.project.objects.get(&id) {
                if o.kind == timeline::media_use::BIN {
                    Some(Unit::Bin(id))
                } else if edit && self.units().is_away(id) {
                    self.index.of.get(&id).copied()
                } else {
                    None
                }
            } else if self.project.contains(id) {
                None
            } else {
                let of = self.index.of.get(&id).copied();
                unknown |= of.is_none();
                of
            };
            if let Some(u) = u.filter(|u| *u != Unit::Project && !self.loaded.contains(u)) {
                want.push(u);
            } else if let Some(u) = u {
                self.used.insert(u, now);
            }
        }
        if unknown {
            want.extend(self.suspect_units(false));
        }
        let mut n = self.load(&want)?;
        // A row read may put an id elsewhere (the row answered from was behind its
        // file): read where the index has it now.
        for _ in 0..3 {
            let more: Vec<Unit> = ids
                .iter()
                .filter(|id| !self.project.objects.contains_key(id) && !self.project.contains(**id))
                .filter_map(|id| self.index.of.get(id).copied())
                .filter(|u| *u != Unit::Project && !self.loaded.contains(u) && self.can_load(*u))
                .collect();
            if more.is_empty() {
                break;
            }
            n += self.load(&more)?;
        }
        self.missing_after_ensure(ids);
        Ok(n)
    }

    /// Ids the index puts in a bin or sequence that still aren't in the project once
    /// `ensure` has read what it could: each said once, with why its unit wasn't read, so
    /// a clip a bin shows but the engine can't find ("no object") leaves its
    /// trail in the log.
    fn missing_after_ensure(&self, ids: &[timeline::Id]) {
        static SAID: Mutex<Option<std::collections::HashSet<timeline::Id>>> = Mutex::new(None);
        for &id in ids {
            let Some(&u) = self.index.of.get(&id) else { continue };
            if u == Unit::Project || self.project.objects.contains_key(&id) || self.project.contains(id) {
                continue;
            }
            if matches!(u, Unit::Bin(b) | Unit::Sequence(b) if b == id) {
                continue; // a bin or sequence itself: in the tree, or gone with it
            }
            let mut said = SAID.lock().unwrap();
            if !said.get_or_insert_with(Default::default).insert(id) {
                continue;
            }
            let in_tree = match u {
                Unit::Bin(b) => self.project.objects.contains_key(&b).to_string(),
                _ => "-".into(),
            };
            eprintln!(
                "{} project: {id} is in {u:?} by the index but not in the project after reading: {u:?} read {}, its file {}, the bin in the tree {in_tree}, in its row {}",
                when(),
                self.loaded.contains(&u),
                self.files.get(&u).map(|p| format!("{} ({})", p.display(), if p.exists() { "there" } else { "not there" })).unwrap_or_else(|| "not known".into()),
                self.index.rows.get(&u).is_some_and(|r| r.ids.contains(&id)),
            );
        }
    }

    /// Read every bin and sequence not read yet, one at a time with `between` called
    /// after each (a whole-project job: it may wait, while something plays).
    pub fn load_all(&mut self, between: &mut dyn FnMut()) -> Result<usize> {
        let mut n = 0;
        let all: Vec<Unit> = self.files.keys().copied().filter(|u| !self.loaded.contains(u)).collect();
        for u in all {
            n += self.load(&[u])?;
            between();
        }
        Ok(n)
    }

    /// A bin's or sequence's name as the index keeps it (a sequence not read).
    pub fn indexed_name(&self, u: Unit) -> Option<&str> {
        self.index.rows.get(&u).map(|r| r.name.as_str())
    }

    /// Every sequence's unit, read or not: those with a file (but one read and removed
    /// here since, its file still to go) and those made here whose file is still to be
    /// written.
    pub fn sequence_units(&self) -> Vec<Unit> {
        let mut all: std::collections::BTreeSet<Unit> =
            self.files.keys().copied().filter(|u| matches!(u, Unit::Sequence(s) if !self.loaded.contains(u) || self.project.sequences.contains_key(s))).collect();
        all.extend(self.project.sequences.keys().map(|&s| Unit::Sequence(s)));
        all.into_iter().collect()
    }

    /// A bin's contents list as the index keeps it, while the bin isn't read (None once
    /// it is: the project has it).
    pub fn unread_contents(&self, bin: timeline::Id) -> Option<&[timeline::Id]> {
        let u = Unit::Bin(bin);
        if self.loaded.contains(&u) {
            return None;
        }
        self.index.rows.get(&u).map(|r| r.contents.as_slice())
    }

    /// Whether unit `u`, not read, can be answered from its row: the row keeps its
    /// objects and its file is as it was when the row was made.
    fn answers_from_row(&self, u: Unit) -> bool {
        !self.loaded.contains(&u) && !self.suspect(u) && self.index.rows.get(&u).is_some_and(|r| !r.objects.is_empty())
    }

    /// The bins and sequences not read that can't be answered from their rows (`every_object`
    /// reads them first).
    pub fn unanswered(&self) -> Vec<Unit> {
        self.files.keys().copied().filter(|u| !self.loaded.contains(u) && !self.answers_from_row(*u) && self.can_load(*u)).collect()
    }

    /// Every object `want` takes, read or not: those read from the project, the rest from
    /// the index rows (a bin is read only when it is opened). Only a
    /// bin or sequence that can't be answered from its row is read first: its file changed
    /// since (someone else's edit), or its row is an older engine's, without its objects
    /// (read once; its row is then written with them).
    pub fn every_object(&mut self, want: &dyn Fn(&timeline::Object) -> bool) -> Result<Vec<timeline::Object>> {
        let first = self.unanswered();
        if !first.is_empty() {
            self.load(&first)?;
        }
        let mut out: Vec<timeline::Object> = self.project.objects.values().filter(|o| want(o)).cloned().collect();
        let mut have: std::collections::HashSet<timeline::Id> = self.project.objects.keys().copied().collect();
        for (u, r) in &self.index.rows {
            if self.loaded.contains(u) || r.objects.is_empty() {
                continue;
            }
            let list: Vec<timeline::Object> = serde_json::from_str(&r.objects).map_err(|e| Error::State(format!("the index row of {u:?}: {e}")))?;
            for o in list {
                if want(&o) && have.insert(o.id) {
                    out.push(o);
                }
            }
        }
        out.sort_by_key(|o| o.id);
        Ok(out)
    }

    /// The objects of `ids` the project doesn't hold, from the rows of the bins and
    /// sequences holding them, those that can be answered from their rows: so a bin
    /// opened shows its clips kept in other bins without reading those.
    pub fn objects_from_rows(&self, ids: &[timeline::Id]) -> Vec<timeline::Object> {
        let mut by_unit: BTreeMap<Unit, Vec<timeline::Id>> = BTreeMap::new();
        for &id in ids {
            if self.project.objects.contains_key(&id) {
                continue;
            }
            if let Some(&u) = self.index.of.get(&id).filter(|u| self.answers_from_row(**u)) {
                by_unit.entry(u).or_default().push(id);
            }
        }
        let mut out = Vec::new();
        for (u, want) in by_unit {
            let Ok(list) = serde_json::from_str::<Vec<timeline::Object>>(&self.index.rows[&u].objects) else { continue };
            out.extend(list.into_iter().filter(|o| want.contains(&o.id)));
        }
        out
    }

    /// The units `ensure` would read for `ids` (to look at them, not to change them),
    /// less those answered from their rows (`objects_from_rows`): for asking about clips.
    /// With `sequences` false (asking for objects, which a sequence isn't), no sequence is
    /// read either: a bin opened lists its sequences from the project's list of them.
    pub fn ensure_to_look(&mut self, ids: &[timeline::Id], sequences: bool) -> Result<usize> {
        // Only objects a row keeps: a sequence, its tracks and items, are read as before.
        let found: std::collections::HashSet<timeline::Id> = self.objects_from_rows(ids).iter().map(|o| o.id).collect();
        let in_sequence = |id: &timeline::Id| matches!(self.index.of.get(id), Some(u @ Unit::Sequence(_)) if !self.loaded.contains(u));
        let keep: Vec<timeline::Id> = ids.iter().copied().filter(|id| !found.contains(id) && (sequences || !in_sequence(id))).collect();
        self.ensure(&keep, false)
    }

    /// The media keys the project uses (by the index, for what isn't read).
    pub fn media_keys(&self) -> std::collections::BTreeSet<String> {
        self.summary()["media"].as_object().map(|m| m.keys().cloned().collect()).unwrap_or_default()
    }

    /// The bins whose clips use media `key`, by the index (read or not).
    pub fn bins_using(&self, key: &str) -> Vec<timeline::Id> {
        self.index.rows.iter().filter_map(|(u, r)| match u {
            Unit::Bin(id) if r.media.iter().any(|m| m == key) => Some(*id),
            _ => None,
        }).collect()
    }

    /// Whether every bin and sequence is read.
    pub fn all_loaded(&self) -> bool {
        self.files.keys().all(|u| self.loaded.contains(u))
    }

    /// The bins and sequences read now.
    pub fn loaded(&self) -> Vec<Unit> {
        self.loaded.iter().copied().filter(|u| *u != Unit::Project).collect()
    }

    /// Let go of bins and sequences read and not needed since `idle` ago: what they hold
    /// leaves memory (read again when it is needed), but not what a sequence still read
    /// plays, held as a copy. Never while a transaction or preview is open, or for those
    /// in `keep`. Returns how many were let go.
    pub fn let_go_idle(&mut self, idle: Duration, keep: &[Unit]) -> Result<usize> {
        self.let_go_some(idle, keep, usize::MAX)
    }

    /// `let_go_idle`, of `most` at most: those left longest first. A project's worth
    /// going at once holds whoever asked for a third of a second and more; a few at a
    /// time are each over in a few thousandths.
    pub fn let_go_some(&mut self, idle: Duration, keep: &[Unit], most: usize) -> Result<usize> {
        // Writes on their way are made from the writer's own copy, which lets go after them.
        if self.open.is_some() || self.preview.is_some() {
            return Ok(0);
        }
        let now = std::time::Instant::now();
        let go: Vec<Unit> = self
            .loaded
            .iter()
            .copied()
            .filter(|u| *u != Unit::Project && !keep.contains(u) && self.files.contains_key(u) && self.index.rows.contains_key(u))
            .filter(|u| self.used.get(u).is_none_or(|t| now.duration_since(*t) >= idle))
            .collect();
        let go: Vec<Unit> = if go.len() > most {
            let mut by_age: Vec<(Option<std::time::Instant>, Unit)> = go.into_iter().map(|u| (self.used.get(&u).copied(), u)).collect();
            by_age.sort();
            by_age.into_iter().take(most).map(|(_, u)| u).collect()
        } else {
            go
        };
        if go.is_empty() {
            return Ok(0);
        }
        let mut lap = std::time::Instant::now();
        let mut laps: Vec<(&str, f64)> = Vec::new();
        let mut mark = |what: &'static str, laps: &mut Vec<(&str, f64)>| {
            laps.push((what, lap.elapsed().as_secs_f64()));
            lap = std::time::Instant::now();
        };
        // Taken for the while, not copied: a copy of where everything is was a tenth of a
        // second of each letting go on a feature. Put back below, before anything can fail.
        let mut units = self.units.take().expect("units kept");
        // Each one's index row as it is now, so what is answered from the index while it
        // isn't read has every change made here (a shot added to Generated and let go was
        // missing from it when bins were listed). Stamped with its file as
        // this engine last wrote it, else as last seen; a write still on its way leaves
        // it not known, so it is read again before its row is answered from.
        {
            let written = self.writer.written.lock().unwrap().units.clone();
            for &u in &go {
                let row = units::row(&self.project, &units, u);
                let file = self.files.get(&u).cloned();
                let st = file.as_ref().and_then(|f| written.get(f).filter(|w| w.0 == u).map(|w| w.1).or_else(|| self.seen.get(f).map(|s| s.1)));
                self.index.set(u, row);
                if let (Some(f), Some(st)) = (file, st) {
                    if let Some(k) = stamp_key(&st) {
                        self.index.stamps.insert(u, k);
                    }
                    self.seen.insert(f, (u, st));
                }
            }
        }
        mark("clone", &mut laps);
        let pairs: Vec<(Unit, Content, Option<Content>)> = go.iter().filter_map(|&u| Some((u, units.content(&self.project, u)?, None))).collect();
        mark("rows", &mut laps);
        let changes = units::changes_to(Some(&self.project), &pairs);
        mark("pairs", &mut laps);
        // A clip a sequence that stays plays is not removed (held as a copy, below): asked
        // of what is kept of who plays what, not of every sequence's items.
        let stays = |id: timeline::Id| units.played_by(id).iter().any(|s| !go.contains(&Unit::Sequence(*s)));
        let (done, _) = units::apply_loosely_where(&mut self.project, changes, Some(&stays));
        mark("changes", &mut laps);
        // What couldn't go (a clip a sequence still read plays): held as a copy of its unit.
        let mut away = Vec::new();
        for (u, c, _) in &pairs {
            for id in c.objects.keys() {
                if self.project.objects.contains_key(id) {
                    away.push((*id, *u));
                }
            }
        }
        mark("apply", &mut laps);
        // A sequence's copies nothing read plays now.
        let mut drop_copies = Vec::new();
        for (u, _, _) in &pairs {
            if let Unit::Sequence(s) = u {
                for id in units.plays_of(*s) {
                    if units.is_away(id) && units.played_by(id).iter().all(|q| go.contains(&Unit::Sequence(*q))) {
                        if let Some(o) = self.project.objects.get(&id) {
                            drop_copies.push(Change::RemoveObject(o.clone()));
                        }
                    }
                }
            }
        }
        mark("away", &mut laps);
        let (dropped_copies, _) = units::apply_loosely(&mut self.project, drop_copies);
        mark("copies", &mut laps);
        let mut all = done;
        all.extend(dropped_copies);
        units.update(&self.project, &all);
        units.set_away(&self.project, away.iter().copied().collect(), &[]);
        self.units = Some(units);
        mark("drop", &mut laps);
        for u in &go {
            self.loaded.remove(u);
            self.used.remove(u);
        }
        mark("update", &mut laps);
        self.writer.send(Write::Load { changes: all, loaded: Vec::new(), dropped: go.clone(), away, gone: Vec::new(), rows: Vec::new() })?;
        mark("send", &mut laps);
        let total: f64 = laps.iter().map(|l| l.1).sum();
        if total > 0.5 || std::env::var_os("EDITBRAIN_LET_GO_LOG").is_some() {
            eprintln!("letting go of {} took {total:.2} s: {}", go.len(), laps.iter().map(|(w, t)| format!("{w} {t:.2}")).collect::<Vec<_>>().join(", "));
        }
        Ok(go.len())
    }

    fn units(&self) -> &Units {
        self.units.as_ref().expect("units kept")
    }

    /// Where this person's history is worked on, for a project on shared storage: here,
    /// fetched from `share` when that's newer (they worked on another machine since).
    fn history_here(path: &Path, share: &Path) -> Result<PathBuf> {
        let dir = work_dir(path).join("History");
        std::fs::create_dir_all(&dir).map_err(|e| Error::State(format!("making {}: {e}", dir.display())))?;
        let here = dir.join(share.file_name().unwrap_or_default());
        Document::history_fetched(&here, share)?;
        Ok(here)
    }

    /// history_here's fetch. The copy at `here` is kept while the shared file is the one
    /// last published from it (by its size and time as noted then: the share's clock is
    /// never compared with this machine's), so steps not yet published when the engine
    /// stopped are still here. Fetched when there is no copy here, or the shared file is
    /// another than the one published; a copy here it replaces is put aside
    /// (`<name>.aside.ebh`), never deleted.
    fn history_fetched(here: &Path, share: &Path) -> Result<()> {
        let there = stamp_note(share);
        if there.is_empty() {
            return Ok(());
        }
        let note = published_note(here);
        if here.exists() {
            match std::fs::read_to_string(&note) {
                Ok(was) if was == there => return Ok(()),
                // No note (a copy from before notes were kept): the newer of the two, the
                // copy's log counted, as it was then.
                Err(_) => {
                    let when = |p: &Path| std::fs::metadata(p).and_then(|m| m.modified()).ok();
                    let mine = when(here).max(when(Path::new(&format!("{}-wal", here.display()))));
                    if when(share) <= mine {
                        return Ok(());
                    }
                }
                Ok(_) => {}
            }
            let aside = here.with_extension(format!("aside.{}", store::HISTORY_EXT));
            for x in ["", "-wal", "-shm"] {
                let (from, to) = (format!("{}{x}", here.display()), format!("{}{x}", aside.display()));
                let _ = std::fs::remove_file(&to);
                if Path::new(&from).exists() {
                    std::fs::rename(&from, &to).map_err(|e| Error::State(format!("putting {from} aside: {e}")))?;
                }
            }
            eprintln!("project: {} changed since it was published from here: fetched, the copy here put aside as {}", share.display(), aside.display());
        }
        std::fs::copy(share, here).map_err(|e| Error::State(format!("fetching {}: {e}", share.display())))?;
        let _ = std::fs::write(&note, &there);
        Ok(())
    }

    /// Write what `changes` (just committed, undone or redone) touched: the writer makes
    /// them to its own copy and writes each bin's and sequence's file they changed, and
    /// the project file's part, merged with anyone else's.
    fn persist(&mut self, changes: &[Change]) -> Result<()> {
        self.writer.send(Write::Apply(changes.to_vec()))
    }

    /// Read back what someone else wrote since this last looked (a bin or sequence file,
    /// one made or removed, or the project file's part) and make the project here the
    /// same, published as one update. Waits while a transaction or preview is open.
    /// Returns the changes made.
    pub fn follow(&mut self) -> Result<Vec<Change>> {
        if self.open.is_some() || self.preview.is_some() || self.writer.queued.load(Ordering::SeqCst) > 0 {
            return Ok(Vec::new());
        }
        let look = self.looker().look()?;
        self.follow_with(look)
    }

    /// What reads the project's files for `follow_with`, on any thread.
    pub fn looker(&self) -> Looker {
        Looker { path: self.path.clone(), folder: self.folder.clone(), own_ebp: self.ebp.is_some(), queued: self.writer.queued.clone(), sent: self.writer.sent.clone() }
    }

    /// `follow`, with the files already looked at (`Looker::look`, made on a thread of
    /// its own by an engine: on shared storage the look is a round trip for the project
    /// file, a listing of its folder and a copy of the file when it changed, and made
    /// on the engine's own thread twice a second it held every command up for as long as
    /// the share took, seconds when it was busy). A look of another document, or one
    /// begun while this engine's writes were on their way or before its last, is let go.
    pub fn follow_with(&mut self, look: Look) -> Result<Vec<Change>> {
        if self.open.is_some() || self.preview.is_some() {
            return Ok(Vec::new());
        }
        // Not while this engine's own writes are on their way, so they are never read back
        // as someone else's, and nothing here waits for the disk: looked at next time.
        if self.writer.queued.load(Ordering::SeqCst) > 0 {
            return Ok(Vec::new());
        }
        if !Arc::ptr_eq(&look.of, &self.writer.sent) || look.busy || look.sent != self.writer.sent.load(Ordering::SeqCst) {
            return Ok(Vec::new());
        }
        let (written, written_n) = {
            let w = self.writer.written.lock().unwrap();
            (w.units.clone(), w.tree_n)
        };
        let mut read: Vec<(Unit, Option<Content>)> = Vec::new();
        let mut files: Vec<(Unit, Option<PathBuf>)> = Vec::new();
        let mut tree = None;
        let mut read_now: Vec<PathBuf> = Vec::new();
        let ebp = match (&self.ebp, &look.ebp) {
            (Some(c), _) => c,
            (None, Some(c)) => c,
            (None, None) => return Err(Error::State(format!("{} was not read", self.path.display()))),
        };
        // The project's settings, as anyone last set them (its owner, the AI policy): with
        // none of this engine's own writes on their way, the file's are the latest.
        let settings = read_settings(ebp)?;
        if settings != self.settings {
            self.settings = settings;
        }
        // The index, if someone else wrote it.
        let ixn = index_n(ebp)?;
        let mut index = None;
        if ixn != self.index_n {
            if ixn != self.writer.written.lock().unwrap().index_n {
                self.index = Index::read(ebp)?;
                index = Some(Box::new(self.index.clone()));
            }
            self.index_n = ixn;
        }
        let n = ebp.query_row("SELECT value FROM meta WHERE key = 'tree_n'", [], |r| r.get::<_, i64>(0)).optional()?.unwrap_or(0) as u64;
        if n != self.tree_n {
            if n == written_n {
                self.tree_n = n;
            } else {
                let (disk, n) = read_tree(ebp)?;
                self.tree_n = n;
                read.push((Unit::Project, Some(disk.clone())));
                tree = Some(Box::new(disk));
            }
        }
        // A folder that can't be listed (a network share answering badly) is no news: no
        // file is taken as gone, and it is looked at again next time.
        let (listed, stamps): (Vec<PathBuf>, Vec<store::Stamp>) = match look.listed {
            Ok(l) => l.into_iter().unzip(),
            Err(e) => {
                eprintln!("{} project: {} couldn't be listed ({e}); nothing taken as gone, looked at again next time", when(), self.folder.display());
                if !read.is_empty() || index.is_some() {
                    // As they were seen: none is new, none gone.
                    self.seen.iter().map(|(f, (_, st))| (f.clone(), *st)).unzip()
                } else {
                    return Ok(Vec::new());
                }
            }
        };
        for (f, st) in listed.iter().zip(stamps) {
            if self.seen.get(f).is_some_and(|s| s.1 == st) {
                continue;
            }
            if let Some(&(u, w)) = written.get(f)
                && w == st
            {
                self.seen.insert(f.clone(), (u, st));
                self.files.insert(u, f.clone());
                continue;
            }
            // One not read here stays unread: noted, read when it is needed.
            if let Some(u) = store::unit_named(f).filter(|u| !self.loaded.contains(u) && self.index.rows.contains_key(u)) {
                self.seen.insert(f.clone(), (u, st));
                self.files.insert(u, f.clone());
                files.push((u, Some(f.clone())));
                continue;
            }
            match store::read_unit(f) {
                Ok((unit, content)) => {
                    self.seen.insert(f.clone(), (unit, st));
                    self.files.insert(unit, f.clone());
                    files.push((unit, Some(f.clone())));
                    self.loaded.insert(unit);
                    read.push((unit, Some(content)));
                    read_now.push(f.clone());
                }
                Err(e) => eprintln!("project: {e}"),
            }
        }
        let gone: Vec<(PathBuf, Unit)> = self.seen.iter().filter(|(f, _)| !listed.contains(f)).map(|(f, (u, _))| (f.clone(), *u)).collect();
        for (f, u) in gone {
            self.seen.remove(&f);
            if written.get(&f).is_some_and(|w| w.1.is_none()) {
                // Removed here: forgotten as well. Kept in `files`, a sequence deleted here
                // was listed as one still to read once let go of, and every GetProject
                // after failed on its missing file (a sequence deleted during
                // Compare: bins, project tree and timeline empty after Done).
                if self.files.get(&u) == Some(&f) {
                    self.files.remove(&u);
                    self.loaded.remove(&u);
                }
                continue;
            }
            let was_read = self.loaded.contains(&u);
            eprintln!("{} project: {} is gone from the folder: {u:?} let go{}", when(), f.display(), if was_read { ", with what it held" } else { "" });
            self.files.remove(&u);
            files.push((u, None));
            if self.loaded.remove(&u) {
                read.push((u, None));
            }
        }
        if read.is_empty() {
            if !files.is_empty() || index.is_some() {
                self.writer.send(Write::Absorb { changes: Vec::new(), files, tree: None, index })?;
            }
            return Ok(Vec::new());
        }
        let built;
        let units = match &self.units {
            Some(u) => u,
            None => {
                built = Units::build(&self.project);
                &built
            }
        };
        let pairs: Vec<(Unit, Content, Option<Content>)> = read.into_iter().map(|(u, c)| (u, units.content(&self.project, u).unwrap_or_default(), c)).collect();
        let mut changes = units::changes_to(Some(&self.project), &pairs);
        // Copies in the sequences read: those held as copies made as the files say.
        for (_, _, c) in &pairs {
            for (id, o) in c.iter().flat_map(|c| &c.copies) {
                if !units.is_away(*id) {
                    continue;
                }
                if let Some(cur) = self.project.objects.get(id) {
                    for (k, v) in &o.props {
                        if cur.props.get(k) != Some(v) {
                            changes.push(Change::SetProp { target: *id, key: k.clone(), value: Some(v.clone()) });
                        }
                    }
                    for k in cur.props.keys().filter(|k| !o.props.contains_key(*k)) {
                        changes.push(Change::SetProp { target: *id, key: k.clone(), value: None });
                    }
                }
            }
        }
        let (done, errors) = units::apply_loosely(&mut self.project, changes);
        self.placed(&done);
        for e in errors.iter().take(20) {
            eprintln!("project: following what was written elsewhere: {e}");
        }
        // A bin's or sequence's file is written before the project file's part naming it,
        // and one seen between the two does not all go in (its bin is not in the tree
        // yet): read again at the next look, a few times, not taken as seen. Left as
        // seen, a new bin stayed empty here, its clips "no object", until its file changed.
        if errors.is_empty() {
            for f in &read_now {
                self.again.remove(f);
            }
        } else {
            for f in read_now {
                let n = self.again.entry(f.clone()).or_insert(0);
                if *n < 10 {
                    *n += 1;
                    self.seen.remove(&f);
                }
            }
        }
        self.writer.send(Write::Absorb { changes: done.clone(), files, tree, index })?;
        if !done.is_empty() {
            self.publish("changed elsewhere", done.clone());
        }
        Ok(done)
    }

    /// Refuse every change from now on, saying `why` (None: changes allowed again). The
    /// view still changes: it is the reader's own.
    pub fn set_read_only(&mut self, why: Option<String>) {
        self.read_only = why;
    }

    pub fn read_only(&self) -> Option<&str> {
        self.read_only.as_deref()
    }

    /// Ask `guard` before every edit, undo and redo from now on (None: no longer).
    pub fn set_guard(&mut self, guard: Option<Guard>) {
        self.guard = guard;
    }

    /// The bin or sequence `id` is in, or is: what its lock is on.
    pub fn unit_of(&self, id: timeline::Id) -> Option<Unit> {
        self.units().home(&self.project, id).or_else(|| self.index.of.get(&id).copied())
    }

    /// The index brought up to date with `changes`, just applied.
    fn placed(&mut self, changes: &[Change]) -> std::collections::BTreeSet<Unit> {
        match &mut self.units {
            Some(u) => u.update(&self.project, changes),
            None => Default::default(),
        }
    }

    /// `applied`, just made to the project, asked of the guard: taken back if refused.
    fn guarded(&mut self, changes: &[Change], undo: &[Change], what: &str) -> Result<()> {
        let mut touched = self.placed(changes);
        // An edit that reached a bin not read (a clip held as a copy): taken back, the bin
        // read, and made again, so it is made in the bin itself.
        let missing: Vec<Unit> = touched.iter().copied().filter(|u| *u != Unit::Project && !self.loaded.contains(u) && self.index.rows.contains_key(u)).collect();
        if !missing.is_empty() {
            self.project.apply_changes(undo).expect("undo of an edit just made applies");
            self.placed(undo);
            self.load(&missing)?;
            self.project.apply_changes(changes)?;
            touched = self.placed(changes);
        }
        for u in &touched {
            if *u != Unit::Project && !self.index.rows.contains_key(u) {
                self.loaded.insert(*u); // a new one
            }
        }
        if self.guard.is_none() {
            return Ok(());
        }
        let g = self.guard.as_mut().expect("a guard");
        if let Err(why) = g(&self.project, changes, &touched) {
            self.project.apply_changes(undo).expect("undo of an edit just made applies");
            self.placed(undo);
            return Err(timeline::Error::Refused(if what.is_empty() { why } else { format!("can't {what}: {why}") }).into());
        }
        Ok(())
    }

    fn writable(&self) -> Result<()> {
        match &self.read_only {
            Some(why) => Err(timeline::Error::Refused(why.clone()).into()),
            None => Ok(()),
        }
    }

    /// Set (or with None remove) one view value of an object: how a bin, timeline or
    /// panel was left. Kept in the file, never in undo. Ids that are not objects (a
    /// layout, a user) are allowed: the view belongs to whoever names it.
    pub fn set_view(&mut self, target: u64, key: &str, value: Option<serde_json::Value>) -> Result<()> {
        let text = value.as_ref().map(serde_json::to_string).transpose()?;
        self.writer.send(Write::View { target, key: key.into(), value: text })?;
        match value {
            Some(v) => {
                self.view.entry(target).or_default().insert(key.into(), v);
            }
            None => {
                if let Some(m) = self.view.get_mut(&target) {
                    m.remove(key);
                    if m.is_empty() {
                        self.view.remove(&target);
                    }
                }
            }
        }
        Ok(())
    }

    /// An object's view values (all objects' with None).
    pub fn view(&self, target: Option<u64>) -> BTreeMap<u64, BTreeMap<String, serde_json::Value>> {
        match target {
            Some(t) => self.view.get(&t).map(|m| BTreeMap::from([(t, m.clone())])).unwrap_or_default(),
            None => self.view.clone(),
        }
    }

    /// One of the project's settings, as last set (by anyone).
    pub fn setting(&self, key: &str) -> Option<&serde_json::Value> {
        self.settings.get(key)
    }

    /// Set (or with None remove) one of the project's settings: written to the project
    /// file at once, for everyone who opens it, and never undone.
    pub fn set_setting(&mut self, key: &str, value: Option<serde_json::Value>) -> Result<()> {
        self.writable()?;
        let text = value.as_ref().map(serde_json::to_string).transpose()?;
        self.writer.send(Write::Setting { key: key.into(), value: text })?;
        match value {
            Some(v) => self.settings.insert(key.into(), v),
            None => self.settings.remove(key),
        };
        Ok(())
    }

    /// Copy a file into the project (an image attached to a clip); returns its id.
    /// Files are kept whatever refers to them, so undo never loses one.
    pub fn put_file(&mut self, name: &str, data: Vec<u8>) -> Result<u64> {
        self.writable()?;
        // At random: someone else may be putting files into the project at once.
        let id = (random_id()? as u64) >> 11;
        self.writer.send(Write::File { id, name: name.into(), data })?;
        Ok(id)
    }

    /// A file copied into the project: its name and bytes.
    pub fn file(&self, id: u64) -> Result<(String, Vec<u8>)> {
        self.writer.flush()?;
        let fresh;
        let ebp = match &self.ebp {
            Some(c) => c,
            None => {
                fresh = read_file(&self.path)?;
                &fresh
            }
        };
        ebp.query_row("SELECT name, data FROM files WHERE id = ?1", [id as i64], |r| Ok((r.get(0)?, r.get(1)?)))
            .optional()?
            .ok_or_else(|| Error::State(format!("no file {id} in the project")))
    }

    /// Whether the picture is moving: the project file is tidied only while it is not.
    pub fn set_moving(&self, moving: bool) {
        self.writer.moving.store(moving, Ordering::Relaxed);
    }

    /// Wait until every edit made so far is in the file.
    pub fn flush(&self) -> Result<()> {
        self.writer.flush()
    }

    /// Save now: every edit so far into the file, the log folded in and synced, so the
    /// file alone holds the project (no edit ever waits for this; it is for peace of mind
    /// before a drive is taken away, or a copy made by other means).
    pub fn save(&self) -> Result<()> {
        if self.read_only.is_none() {
            self.write_summary()?;
        }
        self.writer.ask(Write::Save)
    }

    /// A copy of the project as it stands, at `to` (which must not exist), with its folder,
    /// while the project stays open here. The copy has no log beside it.
    pub fn copy_to(&self, to: &Path) -> Result<()> {
        if to.exists() {
            return Err(Error::State(format!("{} already exists", to.display())));
        }
        self.write_summary()?;
        self.writer.ask(|tx| Write::CopyTo(to.into(), tx))
    }

    /// The project's own id (as text: it is 63 bits), kept in its file.
    pub fn uid(&self) -> String {
        self.uid.to_string()
    }

    /// What a list of projects shows of this one: its id, how many sequences, clips and
    /// bins, and the media it uses (each file's sequences and bins, by name).
    pub fn summary(&self) -> serde_json::Value {
        self.summary_with(true)
    }

    /// `summary`, with or without its "media": on a feature that is megabytes (which bins
    /// and sequences use each of twenty thousand files), made for each asking.
    pub fn summary_with(&self, with_media: bool) -> serde_json::Value {
        let p = self.project();
        let units = self.units();
        // Each bin's and sequence's row: of those read, as they are now; the rest, from
        // the index.
        let mut rows: BTreeMap<Unit, Row> = self.index.rows.iter().filter(|(u, _)| !self.loaded.contains(u)).map(|(u, r)| (*u, r.clone())).collect();
        for u in self.loaded.iter().copied().chain(p.sequences.keys().map(|&s| Unit::Sequence(s))) {
            if let Some(r) = units::row(p, units, u) {
                rows.insert(u, r);
            }
        }
        // Each file the project uses: the sequences it is cut into and the bins holding it.
        let mut media: BTreeMap<String, (Vec<String>, Vec<String>)> = BTreeMap::new();
        let mut rendered: std::collections::BTreeSet<String> = std::collections::BTreeSet::new();
        let (mut sequences, mut clips) = (0, 0);
        for (u, r) in &rows {
            clips += r.clips;
            rendered.extend(r.rendered.iter().cloned());
            for k in r.media.iter().filter(|_| with_media) {
                let e = media.entry(k.clone()).or_default();
                match u {
                    Unit::Sequence(_) => e.0.push(r.name.clone()),
                    Unit::Bin(b) => e.1.push(p.name_of(*b)),
                    Unit::Project => {}
                }
            }
            if matches!(u, Unit::Sequence(_)) {
                sequences += 1;
            }
        }
        // Clips in no bin, in the project's own unit.
        for id in units.members_of(Unit::Project) {
            if let Some(o) = p.objects.get(&id).filter(|o| o.kind == timeline::clip::CLIP) {
                clips += 1;
                // Its media is used, if by no bin or sequence.
                if with_media {
                    for k in p.media_of(id) {
                        media.entry(k).or_default();
                    }
                }
                if o.props.get("editbrain.rendered") == Some(&timeline::Value::Bool(true)) {
                    rendered.extend(p.clip_tracks(id).unwrap_or_default().into_iter().map(|t| t.media));
                }
            }
        }
        let media: serde_json::Map<String, serde_json::Value> = media.into_iter().map(|(k, (s, b))| (k, serde_json::json!({"sequences": s, "bins": b}))).collect();
        let bins = p.objects.values().filter(|o| o.kind == timeline::media_use::BIN).count();
        // Where each sequence is: the bins listing it, by name (a sequence in none, none),
        // so what names a sequence can say where to find it.
        let mut sequence_bins: BTreeMap<String, Vec<String>> = BTreeMap::new();
        for (u, r) in &rows {
            match u {
                Unit::Sequence(_) => {
                    sequence_bins.entry(r.name.clone()).or_default();
                }
                Unit::Bin(b) => {
                    for id in &r.contents {
                        if let Some(s) = rows.get(&Unit::Sequence(*id)) {
                            let held = sequence_bins.entry(s.name.clone()).or_default();
                            let name = p.name_of(*b);
                            if !held.contains(&name) {
                                held.push(name);
                            }
                        }
                    }
                }
                Unit::Project => {}
            }
        }
        let mut out = serde_json::json!({"id": self.uid.to_string(), "sequences": sequences, "clips": clips, "bins": bins, "rendered": rendered, "sequence_bins": sequence_bins});
        if with_media {
            out["media"] = serde_json::Value::Object(media);
        }
        out
    }

    fn write_summary(&self) -> Result<()> {
        self.writer.send(Write::Summary(self.summary().to_string()))
    }

    /// Journal entry `n`: from memory if recent, else from the file once the writer
    /// has caught up.
    fn entry(&self, n: u64) -> Result<Entry> {
        if let Some(first) = self.cache.front()
            && n >= first.n
            && let Some(e) = self.cache.get((n - first.n) as usize)
        {
            return Ok(Entry { n, label: e.label.clone(), changes: e.changes.clone(), undo: e.undo.clone(), note: e.note.clone() });
        }
        // One written since opening may still be on its way to the file. One from before is
        // there: waiting for the writer to read its label took 0.16 s of every undo back to
        // where a session began, with the project on shared storage.
        if n > self.on_file {
            self.writer.flush()?;
        }
        let (label, changes, undo): (String, String, String) =
            self.reader.query_row("SELECT label, changes, undo FROM journal WHERE n = ?1", [n as i64], |r| Ok((r.get(0)?, r.get(1)?, r.get(2)?)))?;
        Ok(Entry { n, label, changes: serde_json::from_str(&changes)?, undo: serde_json::from_str(&undo)?, note: None })
    }

    fn label(&self, n: u64) -> Result<String> {
        if let Some(first) = self.cache.front()
            && n >= first.n
            && let Some(e) = self.cache.get((n - first.n) as usize)
        {
            return Ok(e.label.clone());
        }
        Ok(self.entry(n)?.label)
    }

    /// The project as committed.
    pub fn project(&self) -> &Project {
        self.preview.as_ref().map_or(&self.project, |(_, c)| c)
    }

    /// The project with an open preview's edits in it: what plays.
    pub fn working(&self) -> &Project {
        &self.project
    }

    /// The history step the project is at: the number of undo steps behind it.
    pub fn head(&self) -> u64 {
        self.head
    }

    pub fn version(&self) -> u64 {
        self.version
    }

    /// Make an edit. Inside a transaction it joins the transaction; otherwise it is
    /// committed to the file at once as its own undo step.
    pub fn edit<E: Edited>(&mut self, label: &str, f: impl FnOnce(&mut Project) -> timeline::Result<E>) -> Result<E::Out> {
        self.writable()?;
        let (out, mut applied) = f(&mut self.project)?.split();
        self.stamp(&mut applied.changes);
        self.guarded(&applied.changes, &applied.undo, "")?;
        self.version_up(&mut applied)?;
        if let Some((p, _)) = &mut self.preview {
            p.steps += 1;
            p.applied.changes.extend(applied.changes);
            let mut undo = applied.undo;
            undo.append(&mut p.applied.undo);
            p.applied.undo = undo;
            return Ok(out);
        }
        let changes = applied.changes.clone();
        match &mut self.open {
            Some(p) => {
                p.applied.changes.extend(applied.changes);
                let mut undo = applied.undo;
                undo.append(&mut p.applied.undo);
                p.applied.undo = undo;
            }
            None => {
                if let Err(e) = self.commit_entry(label, &applied) {
                    // Not on disk, so not done either.
                    self.project.apply_changes(&applied.undo).expect("undo of an edit just made applies");
                    self.placed(&applied.undo);
                    return Err(e);
                }
                self.persist(&changes)?;
            }
        }
        self.publish(label, changes);
        Ok(out)
    }

    /// Make an edit and take it straight back: what it would do, with nothing changed,
    /// written or published.
    pub fn preview<E: Edited>(&mut self, f: impl FnOnce(&mut Project) -> timeline::Result<E>) -> Result<(E::Out, Applied)> {
        let (out, applied) = f(&mut self.project)?.split();
        self.project.apply_changes(&applied.undo).expect("undo of an edit just made applies");
        Ok((out, applied))
    }

    /// Who new bins are made by from now on (None: nobody is named).
    pub fn set_maker(&mut self, user: Option<String>) {
        self.maker = user;
    }

    /// A bin made by this edit, naming nobody: made by the user working here, in the
    /// change itself so redo makes it the same.
    fn stamp(&mut self, changes: &mut [Change]) {
        let Some(user) = &self.maker else { return };
        for c in changes {
            if let Change::AddObject(o) = c
                && o.kind == timeline::media_use::BIN
                && !o.props.contains_key(MADE_BY)
            {
                o.props.insert(MADE_BY.into(), timeline::Value::Text(user.clone()));
                if let Some(live) = self.project.objects.get_mut(&o.id) {
                    live.props.insert(MADE_BY.into(), timeline::Value::Text(user.clone()));
                }
            }
        }
    }

    /// A project that versions up (its setting `VERSION_UP` on: a travel copy): a
    /// sequence that was there when it was turned on, changed for the first time since,
    /// is given its next version's name and marked (`TRAVEL_VERSION`), in the same step
    /// as that change, so undoing the change makes it the original again. What comes
    /// back with the project is then a new version beside the one left at home, which
    /// nothing has changed. A sequence made since, and one marked already, is not an
    /// original, so versions never pile up on versions.
    ///
    /// The original as it was is kept beside it in the same step: a copy under its old
    /// name, marked `TRAVEL_ORIGINAL`, listed after it in each bin that lists it. It is
    /// what is at home, so it is not brought back; changed, it loses its mark in that
    /// step and is a sequence made away like any other. It is not kept where its bin
    /// can't be changed (held by someone else).
    fn version_up(&mut self, applied: &mut timeline::Applied) -> Result<()> {
        let Some(v) = self.settings.get(VERSION_UP) else { return Ok(()) };
        if v["on"] != serde_json::Value::Bool(true) {
            return Ok(());
        }
        let originals: std::collections::BTreeSet<timeline::Id> = v["originals"].as_array().into_iter().flatten().filter_map(|i| i.as_str().and_then(|t| t.parse().ok())).collect();
        if originals.is_empty() {
            return Ok(());
        }
        // The sequences this step changed: those holding what its changes name (looked up
        // in the units' index: nothing is gone through).
        let mut touched = std::collections::BTreeSet::new();
        let mut kept = std::collections::BTreeSet::new();
        if self.units.is_some() {
            for id in named_ids(&applied.changes) {
                if let Some(Unit::Sequence(q)) = self.unit_of(id) {
                    if originals.contains(&q) {
                        touched.insert(q);
                    } else if self.project.sequences.get(&q).is_some_and(|s| s.props.contains_key(TRAVEL_ORIGINAL)) {
                        kept.insert(q);
                    }
                }
            }
        }
        let mut more = (Vec::new(), Vec::new());
        // A kept original changed is no longer the one at home.
        for id in kept {
            more.0.push(Change::SetProp { target: id, key: TRAVEL_ORIGINAL.into(), value: None });
            more.1.push(Change::SetProp { target: id, key: TRAVEL_ORIGINAL.into(), value: Some(timeline::Value::Bool(true)) });
        }
        let mut fresh = Vec::new();
        for id in &touched {
            let Some(q) = self.project.sequences.get(id) else { continue };
            if q.props.contains_key(TRAVEL_VERSION) || applied.changes.iter().any(|c| matches!(c, Change::AddSequence(a) if a.id == *id)) {
                continue;
            }
            fresh.push(*id);
            let name = match q.props.get(timeline::media_use::NAME) {
                Some(timeline::Value::Text(t)) => t.clone(),
                _ => q.name.clone(),
            };
            more.0.push(Change::SetProp { target: *id, key: timeline::media_use::NAME.into(), value: Some(timeline::Value::Text(next_version_name(&name))) });
            more.0.push(Change::SetProp { target: *id, key: TRAVEL_VERSION.into(), value: Some(timeline::Value::Bool(true)) });
            more.1.push(Change::SetProp { target: *id, key: TRAVEL_VERSION.into(), value: None });
            // (A sequence's name is its editbrain.name: undone by naming it as it was.)
            more.1.push(Change::SetProp { target: *id, key: timeline::media_use::NAME.into(), value: Some(timeline::Value::Text(name.clone())) });
        }
        if more.0.is_empty() {
            return Ok(());
        }
        let keep = self.keep_originals(applied, &fresh)?;
        self.project.apply_changes(&more.0)?;
        self.placed(&more.0);
        applied.changes.extend(more.0);
        more.1.append(&mut applied.undo);
        applied.undo = more.1;
        if let Some(mut keep) = keep {
            applied.changes.extend(keep.changes);
            keep.undo.append(&mut applied.undo);
            applied.undo = keep.undo;
        }
        Ok(())
    }

    /// Each of `originals`, as it was before `applied` (just made), copied beside itself
    /// under the name it has: the changes that did it, made. None where there is nothing
    /// to keep or a bin can't be changed.
    fn keep_originals(&mut self, applied: &timeline::Applied, originals: &[timeline::Id]) -> Result<Option<timeline::Applied>> {
        if originals.is_empty() {
            return Ok(None);
        }
        // The bins listing each, read where they are not: by the index's rows, and by
        // the bins held.
        let mut bins: BTreeMap<timeline::Id, Vec<timeline::Id>> = BTreeMap::new();
        for (u, row) in &self.index.rows {
            if let Unit::Bin(b) = u {
                for id in originals.iter().filter(|id| row.contents.contains(id)) {
                    bins.entry(*id).or_default().push(*b);
                }
            }
        }
        let unread: Vec<Unit> = bins.values().flatten().map(|b| Unit::Bin(*b)).filter(|u| !self.loaded.contains(u) && self.can_load(*u)).collect();
        // As it was: the step taken back while what a version copies is taken.
        self.project.apply_changes(&applied.undo)?;
        self.placed(&applied.undo);
        let read = if unread.is_empty() { Ok(0) } else { self.load(&unread) };
        let name = |q: &timeline::Sequence| match q.props.get(timeline::media_use::NAME) {
            Some(timeline::Value::Text(t)) => t.clone(),
            _ => q.name.clone(),
        };
        let parts: Vec<_> = originals.iter().filter_map(|id| Some((*id, name(self.project.sequences.get(id)?), self.project.version_parts(*id).ok()?))).collect();
        self.project.apply_changes(&applied.changes)?;
        self.placed(&applied.changes);
        read?;
        let mut keep = timeline::Applied::default();
        let at = self.head + 1;
        for (id, name, parts) in parts {
            let (copy, a) = self.project.new_version_of(parts, &name, at)?;
            let mut more = (vec![Change::SetProp { target: copy, key: TRAVEL_ORIGINAL.into(), value: Some(timeline::Value::Bool(true)) }], vec![Change::SetProp { target: copy, key: TRAVEL_ORIGINAL.into(), value: None }]);
            let listing: Vec<(timeline::Id, Vec<timeline::Id>)> =
                self.project.objects.values().filter(|o| o.kind == timeline::media_use::BIN).map(|o| (o.id, timeline::units::contents_of(o))).filter(|(_, l)| l.contains(&id)).collect();
            for (bin, mut list) in listing {
                let was = self.project.objects[&bin].props.get(timeline::media_use::CONTENTS).cloned();
                let i = list.iter().position(|x| *x == id).map_or(list.len(), |i| i + 1);
                list.insert(i, copy);
                more.0.push(Change::SetProp { target: bin, key: timeline::media_use::CONTENTS.into(), value: Some(timeline::Value::List(list.into_iter().map(|i| timeline::Value::Int(i as i64)).collect())) });
                more.1.insert(0, Change::SetProp { target: bin, key: timeline::media_use::CONTENTS.into(), value: was });
            }
            self.project.apply_changes(&more.0)?;
            keep.changes.extend(a.changes);
            keep.changes.extend(more.0);
            let mut undo = more.1;
            undo.extend(a.undo);
            undo.append(&mut keep.undo);
            keep.undo = undo;
        }
        if keep.changes.is_empty() {
            return Ok(None);
        }
        // Asked of the guard like any edit: refused (a bin someone else holds), it is
        // taken back and the edit goes on without it.
        match self.guarded(&keep.changes, &keep.undo, "") {
            Ok(()) => Ok(Some(keep)),
            Err(e) => Err(e),
        }
    }

    /// Apply literal changes made elsewhere (a sync model, a script).
    pub fn apply(&mut self, label: &str, changes: &[Change]) -> Result<()> {
        self.ensure(&named_ids(changes), true)?;
        self.edit(label, |p| p.apply_changes(changes))
    }

    /// Group the edits that follow into one undo step until `commit`.
    pub fn begin(&mut self, label: &str) -> Result<()> {
        self.writable()?;
        if self.open.is_some() {
            return Err(Error::State("a transaction is already open".into()));
        }
        self.no_preview("begin a transaction")?;
        self.open = Some(Pending { label: label.into(), applied: Applied::default(), steps: 0 });
        Ok(())
    }

    /// Open a preview: the edits that follow change only the working copy until
    /// `commit` makes them one undo step or `abort` drops them.
    pub fn begin_preview(&mut self, label: &str) -> Result<()> {
        self.writable()?;
        if self.open.is_some() {
            return Err(Error::State("a transaction is open".into()));
        }
        self.no_preview("open another")?;
        self.preview = Some((Pending { label: label.into(), applied: Applied::default(), steps: 0 }, Box::new(self.project.clone())));
        Ok(())
    }

    pub fn in_preview(&self) -> bool {
        self.preview.is_some()
    }

    /// An open preview's label and its changes so far, over the project as committed.
    pub fn preview_state(&self) -> Option<(&str, &[Change])> {
        self.preview.as_ref().map(|(p, _)| (p.label.as_str(), p.applied.changes.as_slice()))
    }

    /// Edits made in an open preview so far.
    pub fn preview_steps(&self) -> u32 {
        self.preview.as_ref().map_or(0, |(p, _)| p.steps)
    }

    pub fn commit(&mut self) -> Result<()> {
        if let Some((p, committed)) = self.preview.take() {
            if p.applied.changes.is_empty() {
                return Ok(());
            }
            if let Err(e) = self.commit_entry(&p.label, &p.applied) {
                self.project = *committed;
                self.placed(&p.applied.undo);
                return Err(e);
            }
            self.persist(&p.applied.changes)?;
            self.publish(&p.label, p.applied.changes);
            return Ok(());
        }
        let p = self.open.take().ok_or_else(|| Error::State("no transaction is open".into()))?;
        if p.applied.changes.is_empty() {
            return Ok(());
        }
        if let Err(e) = self.commit_entry(&p.label, &p.applied) {
            self.project.apply_changes(&p.applied.undo).expect("undo of a transaction just made applies");
            self.placed(&p.applied.undo);
            self.publish(&format!("abandon {}", p.label), p.applied.undo);
            return Err(e);
        }
        self.persist(&p.applied.changes)
    }

    /// Drop an open transaction, undoing its edits.
    pub fn abort(&mut self) -> Result<()> {
        if let Some((p, committed)) = self.preview.take() {
            // Nobody else saw it, so nothing is published.
            self.project = *committed;
            self.placed(&p.applied.undo);
            return Ok(());
        }
        let p = self.open.take().ok_or_else(|| Error::State("no transaction is open".into()))?;
        self.project.apply_changes(&p.applied.undo)?;
        self.placed(&p.applied.undo);
        self.publish(&format!("abort {}", p.label), p.applied.undo);
        Ok(())
    }

    /// Drop an open preview's edits and keep it open, as if aborted and begun again.
    pub fn reopen_preview(&mut self) -> Result<()> {
        let (p, _) = self.preview.as_mut().ok_or_else(|| Error::State("no preview is open".into()))?;
        // Its own edits taken back: far less than copying the project again.
        let applied = std::mem::take(&mut p.applied);
        p.steps += 1;
        self.project.apply_changes(&applied.undo)?;
        self.placed(&applied.undo);
        Ok(())
    }

    pub fn in_transaction(&self) -> bool {
        self.open.is_some()
    }

    /// Labels of the step undo would take back and the one redo would bring back.
    pub fn undo_redo_labels(&self) -> Result<(Option<String>, Option<String>)> {
        Ok((if self.head > 0 { Some(self.label(self.head)?) } else { None }, if self.top > self.head { Some(self.label(self.head + 1)?) } else { None }))
    }

    /// Take back your last step. One that touches a bin or sequence someone else holds
    /// now (the guard refuses it) is skipped: the latest step before it that touches
    /// none of the files of the steps after it, and that the guard lets through, is
    /// undone instead. It is moved past them in the history first (they touch other
    /// files, so the project is the same either way), so redo brings it back, and the
    /// label says what was skipped and why. Never past a named version.
    pub fn undo(&mut self) -> Result<String> {
        self.writable()?;
        self.no_transaction("undo")?;
        if self.head == 0 {
            return Err(Error::State("nothing to undo".into()));
        }
        let why = match self.undo_head() {
            Err(Error::Timeline(timeline::Error::Refused(why))) => why,
            r => return r,
        };
        let refused = || Error::Timeline(timeline::Error::Refused(why.clone()));
        let top = self.entry(self.head)?;
        let Some(mut after) = self.step_reach(&top) else { return Err(refused()) };
        let lowest = self.head.saturating_sub(SKIP_BACK).max(1);
        let mut k = self.head;
        while k > lowest {
            k -= 1;
            if self.versions.values().any(|&v| v >= k && v < self.head) {
                break;
            }
            let e = self.entry(k)?;
            let Some(reach) = self.step_reach(&e) else { break };
            if reach.apart_from(&after) {
                self.move_to_head(k)?;
                match self.undo_head() {
                    Ok(label) => {
                        let reason = why.strip_prefix(&format!("can't undo {}: ", top.label)).unwrap_or(&why);
                        return Ok(format!("{label} (skipping \"{}\": {reason})", top.label));
                    }
                    Err(Error::Timeline(timeline::Error::Refused(_))) => self.move_back(k)?,
                    Err(e) => return Err(e),
                }
            }
            after.extend(reach);
        }
        Err(refused())
    }

    /// What a step reaches: the files it writes (the units of what it names, not the
    /// clips its items play, only read), what it makes or removes, and what it refers to.
    /// None when a file can't be told.
    fn step_reach(&self, e: &Entry) -> Option<Reach> {
        let both = || e.changes.iter().chain(&e.undo);
        let units = both().flat_map(|c| written_ids(std::slice::from_ref(c))).map(|id| self.unit_of(id)).collect::<Option<_>>()?;
        let made = both().filter_map(made_id).collect();
        let mut refs: std::collections::BTreeSet<timeline::Id> = named_ids(&both().cloned().collect::<Vec<_>>()).into_iter().collect();
        for c in both() {
            referred(c, &mut refs);
        }
        Some(Reach { units, made, refs })
    }

    /// Entry `k` moved to head, those after it down one: the same project, as they touch
    /// other files.
    fn move_to_head(&mut self, k: u64) -> Result<()> {
        let mut es: Vec<Entry> = (k..=self.head).map(|n| self.entry(n)).collect::<Result<_>>()?;
        es.rotate_left(1);
        self.rewrite(k, es)
    }

    /// move_to_head(k) taken back.
    fn move_back(&mut self, k: u64) -> Result<()> {
        let mut es: Vec<Entry> = (k..=self.head).map(|n| self.entry(n)).collect::<Result<_>>()?;
        es.rotate_right(1);
        self.rewrite(k, es)
    }

    fn rewrite(&mut self, from: u64, es: Vec<Entry>) -> Result<()> {
        let mut rows = Vec::new();
        for (i, e) in es.into_iter().enumerate() {
            rows.push((from + i as u64, e.label, serde_json::to_string(&e.changes)?, serde_json::to_string(&e.undo)?));
        }
        self.cache.clear();
        // Rewritten: no longer in the file as they were when it was opened.
        if let Some(least) = rows.iter().map(|r| r.0).min() {
            self.on_file = self.on_file.min(least.saturating_sub(1));
        }
        self.writer.send(Write::Rewrite(rows))?;
        Ok(())
    }

    fn undo_head(&mut self) -> Result<String> {
        let Entry { label, undo, changes, .. } = self.entry(self.head)?;
        self.ensure(&named_ids(&undo), true)?;
        self.project.apply_changes(&undo)?;
        self.guarded(&undo, &changes, &format!("undo {label}"))?;
        self.set_head(self.head - 1)?;
        self.persist(&undo)?;
        self.publish(&format!("undo {label}"), undo);
        Ok(label)
    }

    pub fn redo(&mut self) -> Result<String> {
        self.writable()?;
        self.no_transaction("redo")?;
        if self.top == self.head {
            return Err(Error::State("nothing to redo".into()));
        }
        let Entry { label, changes, undo, .. } = self.entry(self.head + 1)?;
        self.ensure(&named_ids(&changes), true)?;
        self.project.apply_changes(&changes)?;
        self.guarded(&changes, &undo, &format!("redo {label}"))?;
        self.set_head(self.head + 1)?;
        self.persist(&changes)?;
        self.publish(&format!("redo {label}"), changes);
        Ok(label)
    }

    /// The newest `most` of this person's steps, oldest first: those up to `head` are
    /// made, those after it are what redo brings back. A step from before steps kept
    /// when they were made and what they wrote has neither.
    pub fn history(&self, most: usize) -> Result<Vec<Step>> {
        let from = self.top.saturating_sub(most as u64);
        // Steps made in this run are answered from memory, so nothing waits for the
        // disk; those before them are in the file already.
        let kept = self.cache.front().map(|e| e.n).filter(|_| self.cache.iter().all(|e| e.note.is_some()));
        if kept.is_none() {
            self.writer.flush()?;
        }
        let below = kept.unwrap_or(u64::MAX);
        let mut out = Vec::new();
        if from + 1 < below {
            let mut q = self.reader.prepare("SELECT j.n, j.label, o.at, o.units FROM journal j LEFT JOIN journal_notes o ON o.n = j.n WHERE j.n > ?1 AND j.n < ?2 AND j.n <= ?3 ORDER BY j.n")?;
            let rows = q.query_map(params![from as i64, below.min(i64::MAX as u64) as i64, self.top as i64], |r| {
                Ok((r.get::<_, i64>(0)? as u64, r.get::<_, String>(1)?, r.get::<_, Option<i64>>(2)?, r.get::<_, Option<String>>(3)?))
            })?;
            for row in rows {
                let (n, label, at, units) = row?;
                let units = units.and_then(|u| serde_json::from_str(&u).ok()).unwrap_or_default();
                out.push(Step { n, label, at, units, made: n <= self.head });
            }
        }
        if kept.is_some() {
            for e in self.cache.iter().filter(|e| e.n > from && e.n <= self.top) {
                let (at, units) = e.note.clone().expect("noted");
                out.push(Step { n: e.n, label: e.label.clone(), at: Some(at), units, made: e.n <= self.head });
            }
        }
        Ok(out)
    }

    /// Undo or redo until the project is as it was after step `n` (0: before any). An
    /// undo that is refused (someone else holds what its step wrote, and no earlier step
    /// can go in its place) stops there, saying so.
    pub fn go_to_step(&mut self, n: u64) -> Result<()> {
        self.writable()?;
        if n > self.top {
            return Err(Error::State(format!("there is no step {n} (the last is {})", self.top)));
        }
        while self.head > n {
            self.undo()?;
        }
        while self.head < n {
            self.redo()?;
        }
        Ok(())
    }

    /// Name the current point in the history.
    pub fn mark_version(&mut self, name: &str) -> Result<()> {
        self.writable()?;
        self.no_transaction("mark a version")?;
        self.writer.send(Write::Version { name: name.into(), n: self.head })?;
        self.versions.insert(name.into(), self.head);
        Ok(())
    }

    /// The project as it was after journal entry `n` (0: before any), on the current
    /// line of history: the project as committed with the undo of each entry after it
    /// applied. Nothing changes.
    pub fn project_at(&self, n: u64) -> Result<Project> {
        if n > self.head {
            return Err(Error::State(format!("step {n} is not in the history before now (step {})", self.head)));
        }
        let mut p = match &self.preview {
            Some((_, committed)) => (**committed).clone(),
            None => self.project.clone(),
        };
        if let Some(open) = &self.open {
            p.apply_changes(&open.applied.undo)?;
        }
        for e in (n + 1..=self.head).rev() {
            p.apply_changes(&self.entry(e)?.undo)?;
        }
        Ok(p)
    }

    /// The journal entry a named version names.
    pub fn version_step(&self, name: &str) -> Result<u64> {
        self.versions.get(name).copied().ok_or_else(|| Error::State(format!("no version named {name:?}")))
    }

    /// Named versions and the journal entry each names, oldest first.
    pub fn versions(&self) -> Result<Vec<(String, u64)>> {
        let mut v: Vec<(String, u64)> = self.versions.iter().map(|(k, &n)| (k.clone(), n)).collect();
        v.sort_by(|a, b| (a.1, &a.0).cmp(&(b.1, &b.0)));
        Ok(v)
    }

    /// Undo or redo to a named version, if it is on the current line of history.
    pub fn go_to_version(&mut self, name: &str) -> Result<()> {
        self.writable()?;
        let n = *self.versions.get(name).ok_or_else(|| Error::State(format!("no version named {name:?}")))?;
        if n > self.top {
            return Err(Error::State(format!("version {name:?} was on a line of history since replaced")));
        }
        while self.head > n {
            self.undo()?;
        }
        while self.head < n {
            self.redo()?;
        }
        Ok(())
    }

    /// Updates after `version`, oldest first, or None if they are no longer kept (the
    /// client should read the whole project again).
    pub fn changes_since(&self, version: u64) -> Option<Vec<Update>> {
        if version == self.version {
            return Some(Vec::new());
        }
        let first = self.recent.front()?.version;
        if version + 1 < first || version > self.version {
            return None;
        }
        Some(self.recent.iter().filter(|u| u.version > version).cloned().collect())
    }

    fn no_transaction(&self, what: &str) -> Result<()> {
        if self.open.is_some() {
            return Err(Error::State(format!("cannot {what} while a transaction is open")));
        }
        self.no_preview(what)
    }

    fn no_preview(&self, what: &str) -> Result<()> {
        if self.preview.is_some() {
            return Err(Error::State(format!("cannot {what} while a preview is open: commit or drop it first")));
        }
        Ok(())
    }

    fn publish(&mut self, label: &str, changes: Vec<Change>) {
        self.version += 1;
        self.recent.push_back(Update { version: self.version, label: label.into(), changes });
        while self.recent.len() > RECENT {
            self.recent.pop_front();
        }
    }

    /// Move head (undo or redo), recording the version the step about to be published
    /// will have.
    fn set_head(&mut self, head: u64) -> Result<()> {
        self.writer.send(Write::Head { head, version: self.version + 1 })?;
        self.head = head;
        Ok(())
    }

    /// Write a new journal entry after head, dropping the redo entries past it.
    fn commit_entry(&mut self, label: &str, applied: &Applied) -> Result<()> {
        let n = self.head + 1;
        let drop_redo = self.top > self.head;
        let at = std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).map_or(0, |d| d.as_secs() as i64);
        let units: Vec<Unit> = {
            let both: Vec<Change> = applied.changes.iter().chain(&applied.undo).cloned().collect();
            // (a bin made, renamed or filled is its own bin's step, though the bin tree holds it)
            let is_bin = |id: &timeline::Id| self.project.objects.get(id).is_some_and(|o| o.kind == "editbrain.bin");
            let set: std::collections::BTreeSet<Unit> = written_ids(&both).into_iter().filter_map(|id| if is_bin(&id) { Some(Unit::Bin(id)) } else { self.unit_of(id) }).collect();
            set.into_iter().collect()
        };
        self.writer.send(Write::Entry {
            n,
            label: label.into(),
            changes: serde_json::to_string(&applied.changes)?,
            undo: serde_json::to_string(&applied.undo)?,
            drop_redo,
            version: self.version + 1,
            at,
            units: serde_json::to_string(&units)?,
        })?;
        if drop_redo {
            while self.cache.back().is_some_and(|e| e.n >= n) {
                self.cache.pop_back();
            }
            self.versions.retain(|_, v| *v < n);
        }
        if self.cache.back().is_some_and(|e| e.n + 1 != n) {
            self.cache.clear(); // keep it without gaps
        }
        self.cache.push_back(Entry { n, label: label.into(), changes: applied.changes.clone(), undo: applied.undo.clone(), note: Some((at, units)) });
        while self.cache.len() > CACHE {
            self.cache.pop_front();
        }
        self.head = n;
        self.top = n;
        self.on_file = self.on_file.min(n.saturating_sub(1));
        Ok(())
    }
}

/// The objects `changes` change, add or remove.
fn changed_objects(changes: &[Change]) -> Vec<timeline::Id> {
    changes
        .iter()
        .filter_map(|c| match c {
            Change::SetProp { target, .. } => Some(*target),
            Change::AddObject(o) | Change::RemoveObject(o) => Some(o.id),
            _ => None,
        })
        .collect()
}

/// Every id `changes` name: what each changes, and the track or sequence it is in.
/// What a step reaches, for undo to tell whether it can be moved past others.
#[derive(Default)]
struct Reach {
    units: std::collections::BTreeSet<Unit>,
    made: std::collections::BTreeSet<timeline::Id>,
    refs: std::collections::BTreeSet<timeline::Id>,
}

impl Reach {
    /// Steps apart: no file in common, and neither makes or removes what the other refers to.
    fn apart_from(&self, o: &Reach) -> bool {
        self.units.is_disjoint(&o.units) && self.made.is_disjoint(&o.refs) && self.refs.is_disjoint(&o.made)
    }

    fn extend(&mut self, o: Reach) {
        self.units.extend(o.units);
        self.made.extend(o.made);
        self.refs.extend(o.refs);
    }
}

/// What a change makes or removes.
fn made_id(c: &Change) -> Option<timeline::Id> {
    Some(match c {
        Change::AddSequence(s) | Change::RemoveSequence(s) => s.id,
        Change::AddTrack { track, .. } | Change::RemoveTrack { track, .. } => track.id,
        Change::AddItem { item, .. } | Change::RemoveItem { item, .. } => item.id,
        Change::AddRelationship(r) | Change::RemoveRelationship(r) => r.id,
        Change::AddAnnotation(a) | Change::RemoveAnnotation(a) => a.id,
        Change::AddObject(o) | Change::RemoveObject(o) => o.id,
        _ => return None,
    })
}

/// The whole numbers in a change's values (a bin's contents, say), as ids it may refer to.
fn referred(c: &Change, out: &mut std::collections::BTreeSet<timeline::Id>) {
    fn walk(v: &timeline::Value, out: &mut std::collections::BTreeSet<timeline::Id>) {
        match v {
            timeline::Value::Int(i) => {
                out.insert(*i as timeline::Id);
            }
            timeline::Value::List(l) => l.iter().for_each(|v| walk(v, out)),
            timeline::Value::Map(m) => m.values().for_each(|v| walk(v, out)),
            _ => {}
        }
    }
    match c {
        Change::SetProp { value: Some(v), .. } => walk(v, out),
        Change::AddObject(o) | Change::RemoveObject(o) => o.props.values().for_each(|v| walk(v, out)),
        Change::AddItem { item, .. } | Change::RemoveItem { item, .. } => item.props.values().for_each(|v| walk(v, out)),
        _ => {}
    }
}

/// How far back undo looks for a step to take back past ones it can't.
const SKIP_BACK: u64 = 50;

/// What `changes` write: what they name, less the clips items play.
fn written_ids(changes: &[Change]) -> Vec<timeline::Id> {
    let mut out = Vec::new();
    for c in changes {
        match c {
            Change::AddItem { track, item } | Change::RemoveItem { track, item } => out.extend([*track, item.id]),
            c => out.extend(named_ids(std::slice::from_ref(c))),
        }
    }
    out
}

/// A project's setting: whether a sequence is versioned up when it is first changed, and
/// the sequences that were there when that was turned on: {"on", "originals": [ids as text]}.
pub const VERSION_UP: &str = "version_up";
/// On a sequence versioned up while its project was away: it is the travel's version of
/// the one left at home under the same id.
pub const TRAVEL_VERSION: &str = "editbrain.travel_version";
/// On the copy kept of a sequence as it was before it was versioned up away: it is what
/// is at home, and is not brought back while it carries this.
pub const TRAVEL_ORIGINAL: &str = "editbrain.travel_original";

/// The name of the version after `name`: its number moved on ("Reel 5 v12" to "Reel 5
/// v13", "cut_v009" to "cut_v010"), v2 for a name with none.
pub fn next_version_name(name: &str) -> String {
    let digits = name.chars().rev().take_while(|c| c.is_ascii_digit()).count();
    let head = &name[..name.len() - digits];
    let marked = head.ends_with(['v', 'V']) && head[..head.len() - 1].chars().last().is_none_or(|c| !c.is_alphanumeric());
    if digits > 0 && marked {
        if let Ok(n) = name[name.len() - digits..].parse::<u64>() {
            return format!("{head}{:0width$}", n + 1, width = digits);
        }
    }
    format!("{name} v2")
}

fn named_ids(changes: &[Change]) -> Vec<timeline::Id> {
    let mut out = Vec::new();
    for c in changes {
        match c {
            Change::AddSequence(s) | Change::RemoveSequence(s) => out.push(s.id),
            Change::AddTrack { sequence, track, .. } | Change::RemoveTrack { sequence, track, .. } => out.extend([*sequence, track.id]),
            Change::RenameTrack { sequence, .. } | Change::RenumberTrack { sequence, .. } | Change::SetRate { sequence, .. } => out.push(*sequence),
            Change::AddItem { track, item } | Change::RemoveItem { track, item } => {
                out.extend([*track, item.id]);
                if let timeline::Source::Clip { clip, .. } = &item.source {
                    out.push(*clip);
                }
            }
            Change::Shift { track, .. } => out.push(*track),
            Change::SetProp { target, .. } => out.push(*target),
            Change::AddRelationship(r) | Change::RemoveRelationship(r) => {
                out.push(r.id);
                out.extend(r.members.iter().copied());
            }
            Change::AddAnnotation(a) | Change::RemoveAnnotation(a) => out.extend([a.id, a.target]),
            Change::AddObject(o) | Change::RemoveObject(o) => out.push(o.id),
        }
    }
    out
}

/// The index row of a unit as its file holds it (a sequence with its copies), read on
/// its own: what is held as a copy is not its.
fn row_of_file(u: Unit, content: &Content) -> Row {
    let mut p = Project::new();
    let mut whole = content.clone();
    for (id, o) in &content.copies {
        whole.objects.entry(*id).or_insert_with(|| o.clone());
    }
    let (_, _) = units::apply_loosely(&mut p, units::changes_to(None, &[(u, Content::default(), Some(whole))]));
    let mut row = units::row(&p, &Units::build(&p), u).unwrap_or_default();
    row.ids.retain(|id| !content.copies.contains_key(id) || content.objects.contains_key(id));
    row.objects = units::objects_json(&p, row.ids.iter().copied().filter(|id| content.objects.contains_key(id)));
    row
}
/// A bin's or sequence's file read and parsed (`Document::read_file`), to merge.
pub struct Parsed {
    pub unit: Unit,
    pub path: PathBuf,
    stamp: Option<(u64, std::time::SystemTime)>,
    content: Content,
}

fn file_stamp(path: &Path) -> Option<(u64, std::time::SystemTime)> {
    let m = std::fs::metadata(path).ok()?;
    Some((m.len(), m.modified().ok()?))
}
