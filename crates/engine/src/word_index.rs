//! This machine's index of the words said in transcripts, to find a line in every clip
//! at once: SQLite full-text search in the cache folder, never shared, rebuilt from the
//! transcripts if lost. Each transcript is indexed as overlapping windows of the words
//! said (fixes and all, as its file has them), each word as searching compares it (lower
//! case, no punctuation), with where each word is in the transcript. A thread keeps it
//! up to date: the transcripts of a project as it opens and every few minutes after,
//! those just transcribed, and those whose words were just fixed. It says which media's
//! transcripts it found changed (`take_changed`: a scene's takes are lined up again by
//! them). Now and then, never while the picture moves, it forgets what no library has any
//! more: the transcripts of a library deleted (as `libraries::presence` judges it: one on
//! a drive or share that is not here now is kept), and of media its library's catalog no
//! longer has.

use text::tx;
use std::collections::{HashMap, HashSet};
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::mpsc::{Receiver, RecvTimeoutError, Sender, TryRecvError, channel};
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant, UNIX_EPOCH};

use anyhow::{Context, Result};
use rusqlite::{Connection, OptionalExtension, params};

/// Words in a window, and how far each starts after the one before: a phrase of up to
/// WINDOW - STEP words is always inside one.
const WINDOW: usize = 32;
const STEP: usize = 20;

/// A word as searching compares it: lower case, letters, digits and inner apostrophes
/// (the shell's `words.token`).
pub fn token(text: &str) -> String {
    let t: String = text.to_lowercase().chars().filter(|c| c.is_alphanumeric() || *c == '\'').collect();
    t.trim_matches('\'').to_string()
}

pub fn tokens(text: &str) -> Vec<String> {
    text.split_whitespace().map(token).filter(|t| !t.is_empty()).collect()
}

/// A run of words found: the media key, and the first and last word's place in its
/// transcript.
#[derive(Clone, Debug, PartialEq)]
pub struct Hit {
    pub key: String,
    pub first: usize,
    pub last: usize,
}

enum Job {
    /// Index these (media key, transcript file) if their file changed since.
    Refresh(Vec<(String, PathBuf)>),
    Flush(Sender<()>),
    /// Forget what no library has any more now, saying when done how many were forgotten.
    #[cfg_attr(not(test), allow(dead_code))]
    Prune(Sender<usize>),
}

/// The first look for what no library has any more, after the index starts, and how
/// often after.
const PRUNE_FIRST: Duration = Duration::from_secs(120);
const PRUNE_EVERY: Duration = Duration::from_secs(6 * 3600);
/// How long a look waits, while the picture moves, before seeing whether it still does.
const PRUNE_PAUSE: Duration = Duration::from_millis(250);
/// Forgetting at least this many makes the index's file small again (VACUUM).
const SHRINK_FROM: usize = 1000;

/// What the index's thread and the engine share: what was found changed, and whether the
/// picture moves.
#[derive(Default)]
struct Shared {
    changed: Mutex<Vec<String>>,
    moving: AtomicBool,
}

#[derive(Default)]
struct Counts {
    indexed: u64,
    pending: u64,
}

pub struct WordIndex {
    path: PathBuf,
    jobs: Sender<Job>,
    counts: Arc<Mutex<Counts>>,
    shared: Arc<Shared>,
    read: Mutex<Option<Connection>>,
}

fn open(path: &Path) -> Result<Connection> {
    if let Some(d) = path.parent() {
        std::fs::create_dir_all(d)?;
    }
    let c = Connection::open(path).with_context(|| tx!("the word index at {path}", path = path.display()))?;
    c.busy_timeout(Duration::from_secs(5))?;
    c.execute_batch(
        "PRAGMA journal_mode = WAL;
         CREATE TABLE IF NOT EXISTS docs (path TEXT PRIMARY KEY, key TEXT NOT NULL, stamp TEXT NOT NULL);
         CREATE VIRTUAL TABLE IF NOT EXISTS windows USING fts5 (text, path UNINDEXED, idx UNINDEXED);",
    )?;
    Ok(c)
}

/// What a file is as last indexed: its time and size.
fn stamp(path: &Path) -> Option<String> {
    let m = std::fs::metadata(path).ok()?;
    let t = m.modified().ok()?.duration_since(UNIX_EPOCH).ok()?;
    Some(format!("{}.{:09}:{}", t.as_secs(), t.subsec_nanos(), m.len()))
}

/// How many transcripts of one folder are looked at before the folder is listed instead.
const LISTED_FROM: usize = 16;
/// The folder in a library where what machines have worked out of it is published for
/// the others (this index, transcribing's summaries).
pub const PUBLISHED_DIR: &str = "index";
/// The published copy's format (its user_version): one of another is not taken.
const PUBLISHED_FORMAT: i64 = 1;
/// How many of a folder's transcripts must be wanting here before a published copy is taken.
const IMPORT_FROM: usize = 32;
/// A published copy is written at once after this many transcripts were indexed, else
/// no oftener than PUBLISH_EVERY.
const PUBLISH_AT_ONCE: usize = 256;
const PUBLISH_EVERY: Duration = Duration::from_secs(600);
/// How many transcripts are indexed between commits.
const BATCH: usize = 256;

/// Every file in `dir` with its stamp, as `stamp` gives one.
fn stamps_in(dir: &Path) -> HashMap<std::ffi::OsString, String> {
    // (Where the listing itself says each file's time and length, they are taken from it.)
    if let Some(listed) = platform::fs::listed_with_times(dir) {
        return listed.into_iter().map(|(name, t, len)| (name, format!("{}.{:09}:{}", t.as_secs(), t.subsec_nanos(), len))).collect();
    }
    let Ok(rd) = std::fs::read_dir(dir) else { return HashMap::new() };
    rd.flatten()
        .filter_map(|e| {
            let m = e.metadata().ok()?;
            let t = m.modified().ok()?.duration_since(UNIX_EPOCH).ok()?;
            Some((e.file_name(), format!("{}.{:09}:{}", t.as_secs(), t.subsec_nanos(), m.len())))
        })
        .collect()
}

/// The index's thread, as any thread may ask it to index.
#[derive(Clone)]
pub struct Handle {
    jobs: Sender<Job>,
    counts: Arc<Mutex<Counts>>,
}

impl Handle {
    /// Index these (media key, transcript file) where they changed, in the background.
    pub fn refresh(&self, docs: Vec<(String, PathBuf)>) {
        self.counts.lock().unwrap().pending += docs.len() as u64;
        let _ = self.jobs.send(Job::Refresh(docs));
    }

    /// Wait (up to `wait`) for what was asked before this to be indexed.
    pub fn flush(&self, wait: Duration) -> bool {
        let (tx, rx) = channel();
        let _ = self.jobs.send(Job::Flush(tx));
        rx.recv_timeout(wait).is_ok()
    }
}

impl WordIndex {
    /// The index in this machine's cache folder (EDITBRAIN_CACHE moves it), with its thread.
    pub fn start() -> Result<WordIndex> {
        Self::start_at(shared::cache_root().join("words.sqlite"))
    }

    pub fn start_at(path: PathBuf) -> Result<WordIndex> {
        let c = open(&path)?;
        let indexed: u64 = c.query_row("SELECT count(*) FROM docs", [], |r| r.get::<_, i64>(0))? as u64;
        let counts = Arc::new(Mutex::new(Counts { indexed, pending: 0 }));
        let (jobs, rx) = channel();
        let k = counts.clone();
        let shared = Arc::new(Shared::default());
        let s = shared.clone();
        std::thread::Builder::new().name("word-index".into()).spawn(move || run(c, rx, k, s))?;
        Ok(WordIndex { path, jobs, counts, shared, read: Mutex::new(None) })
    }

    /// The media keys whose transcripts were found changed (made, fixed, gone) since last
    /// asked, each once: a refresh's are given together when it ends.
    pub fn take_changed(&self) -> Vec<String> {
        let mut keys = std::mem::take(&mut *self.shared.changed.lock().unwrap());
        keys.sort();
        keys.dedup();
        keys
    }

    /// Whether the picture moves: the look for what no library has waits while it does.
    pub fn set_moving(&self, moving: bool) {
        self.shared.moving.store(moving, Ordering::Relaxed);
    }

    /// Forget what no library has any more now (as it is done every few hours), waiting
    /// up to `wait`: how many transcripts were forgotten, None if not done by then.
    #[cfg(test)]
    pub fn prune(&self, wait: Duration) -> Option<usize> {
        let (tx, rx) = channel();
        let _ = self.jobs.send(Job::Prune(tx));
        rx.recv_timeout(wait).ok()
    }

    /// Index these (media key, transcript file) where they changed, in the background.
    pub fn refresh(&self, docs: Vec<(String, PathBuf)>) {
        self.handle().refresh(docs);
    }

    /// Wait (up to `wait`) for what was asked before this to be indexed.
    pub fn flush(&self, wait: Duration) -> bool {
        self.handle().flush(wait)
    }

    /// The index's thread, for another thread to ask of.
    pub fn handle(&self) -> Handle {
        Handle { jobs: self.jobs.clone(), counts: self.counts.clone() }
    }

    /// (transcripts indexed, still to look at).
    pub fn counts(&self) -> (u64, u64) {
        let c = self.counts.lock().unwrap();
        (c.indexed, c.pending)
    }

    /// Where `query` is said, at most `limit` runs: its words in order, the last a prefix
    /// (it may be typed still).
    #[cfg(test)]
    pub fn search(&self, query: &str, limit: usize) -> Result<Vec<Hit>> {
        self.search_in(query, limit, None)
    }

    /// As `search`, in the media of `only` alone when given: the index is this machine's,
    /// of every project's transcripts, and a run said often elsewhere never uses up the
    /// limit of the project asked about.
    pub fn search_in(&self, query: &str, limit: usize, only: Option<&std::collections::BTreeSet<String>>) -> Result<Vec<Hit>> {
        let want = tokens(query);
        if want.is_empty() {
            return Ok(Vec::new());
        }
        let mut g = self.read.lock().unwrap();
        if g.is_none() {
            *g = Some(open(&self.path)?);
        }
        let c = g.as_ref().unwrap();
        // The full-text match finds the windows; the words are then matched exactly.
        let fts = format!("\"{}\" *", want.join(" ").replace('"', ""));
        let mut st = c.prepare_cached("SELECT w.text, w.idx, d.key FROM windows w JOIN docs d ON d.path = w.path WHERE windows MATCH ?1")?;
        let mut rows = st.query(params![fts])?;
        let mut out: Vec<Hit> = Vec::new();
        while let Some(r) = rows.next()? {
            let (text, idx, key): (String, String, String) = (r.get(0)?, r.get(1)?, r.get(2)?);
            if only.is_some_and(|o| !o.contains(&key)) {
                continue;
            }
            let words: Vec<&str> = text.split(' ').collect();
            let idx: Vec<usize> = serde_json::from_str(&idx).unwrap_or_default();
            for k in 0..(words.len() + 1).saturating_sub(want.len()) {
                let n = want.len();
                if want[..n - 1].iter().enumerate().all(|(j, w)| words[k + j] == w) && words[k + n - 1].starts_with(want[n - 1].as_str()) {
                    let hit = Hit { key: key.clone(), first: idx[k], last: idx[k + n - 1] };
                    if !out.contains(&hit) {
                        out.push(hit);
                    }
                }
            }
            if out.len() >= limit {
                break;
            }
        }
        out.truncate(limit);
        Ok(out)
    }
}

fn run(c: Connection, rx: Receiver<Job>, counts: Arc<Mutex<Counts>>, sh: Arc<Shared>) {
    // Each shared folder's transcripts indexed here and not yet in its published copy,
    // and when that was last written.
    let mut owed: HashMap<PathBuf, (usize, Option<Instant>)> = HashMap::new();
    // A look for what no library has: going, and who waits for it.
    let mut pruning: Option<(Pruning, Vec<Sender<usize>>)> = None;
    let mut next_prune = Instant::now() + PRUNE_FIRST;
    let mut catalogs = Catalogs::new();
    loop {
        let moving = sh.moving.load(Ordering::Relaxed);
        let job = if pruning.is_some() && !moving {
            match rx.try_recv() {
                Ok(j) => Some(j),
                Err(TryRecvError::Empty) => None,
                Err(TryRecvError::Disconnected) => break,
            }
        } else {
            let wait = if pruning.is_some() { PRUNE_PAUSE } else { next_prune.saturating_duration_since(Instant::now()).max(PRUNE_PAUSE) };
            match rx.recv_timeout(wait) {
                Ok(j) => Some(j),
                Err(RecvTimeoutError::Timeout) => None,
                Err(RecvTimeoutError::Disconnected) => break,
            }
        };
        match job {
            Some(Job::Flush(tx)) => {
                let _ = tx.send(());
            }
            Some(Job::Refresh(docs)) => {
                let changed = refresh(&c, docs, &counts, &mut owed);
                sh.changed.lock().unwrap().extend(changed);
            }
            Some(Job::Prune(tx)) => match &mut pruning {
                Some((_, waiting)) => waiting.push(tx),
                None => pruning = Some((Pruning::start(&c), vec![tx])),
            },
            None => {}
        }
        if pruning.is_none() && Instant::now() >= next_prune {
            pruning = Some((Pruning::start(&c), Vec::new()));
        }
        if !sh.moving.load(Ordering::Relaxed)
            && let Some((p, _)) = &mut pruning
            && p.step(&mut catalogs)
        {
            let (p, waiting) = pruning.take().unwrap();
            let n = p.finish(&c, &counts);
            next_prune = Instant::now() + PRUNE_EVERY;
            for tx in waiting {
                let _ = tx.send(n);
            }
        }
    }
}

/// Index these (media key, transcript file) where they changed: the keys of those that did.
fn refresh(c: &Connection, docs: Vec<(String, PathBuf)>, counts: &Mutex<Counts>, owed: &mut HashMap<PathBuf, (usize, Option<Instant>)>) -> Vec<String> {
    let mut changed = Vec::new();
    // A folder many of them are in is listed once, each file's time and size
    // coming with the listing: asked a file at a time on shared storage, a
    // feature's 18,841 transcripts were as many round trips at each look.
    let mut many: HashMap<PathBuf, usize> = HashMap::new();
    for (_, path) in &docs {
        if let Some(d) = path.parent() {
            *many.entry(d.to_path_buf()).or_default() += 1;
        }
    }
    let listed: HashMap<PathBuf, HashMap<std::ffi::OsString, String>> = many.into_iter().filter(|(_, n)| *n >= LISTED_FROM).map(|(d, _)| (d.clone(), stamps_in(&d))).collect();
    // Where many of a shared folder's are not in this machine's index (its first
    // time on the project), what another machine published of them is taken
    // first: those then read are only the ones changed since.
    for (dir, listing) in &listed {
        if !shared::is_shared(dir) {
            continue;
        }
        let names: Vec<&std::ffi::OsStr> = docs.iter().filter(|(_, p)| p.parent() == Some(dir.as_path())).filter_map(|(_, p)| p.file_name()).collect();
        match take_published(c, dir, listing, &names) {
            Ok(keys) if keys.is_empty() => {}
            Ok(keys) => {
                eprintln!("word index: {} transcripts of {} taken from the copy published in its library", keys.len(), dir.display());
                changed.extend(keys);
            }
            Err(e) => eprintln!("word index: the copy published for {}: {e:#}", dir.display()),
        }
    }
    // Kept a few hundred at a time: a commit a transcript made a machine's first
    // reading of a feature's five minutes long.
    let mut batch = c.unchecked_transaction().ok();
    for (n, (key, path)) in docs.into_iter().enumerate() {
        if n % BATCH == BATCH - 1 {
            if let Some(tx) = batch.take() {
                let _ = tx.commit();
            }
            batch = c.unchecked_transaction().ok();
        }
        let now = match (path.parent().and_then(|d| listed.get(d)), path.file_name()) {
            (Some(l), Some(name)) => l.get(name).cloned(),
            _ => stamp(&path),
        };
        match index(c, &key, &path, now) {
            Ok(true) => {
                changed.push(key);
                if let Some(d) = path.parent().filter(|d| listed.contains_key(*d)) {
                    owed.entry(d.to_path_buf()).or_default().0 += 1;
                }
            }
            Ok(false) => {}
            Err(e) => eprintln!("word index: {}: {e:#}", path.display()),
        }
        counts.lock().unwrap().pending -= 1;
    }
    if let Some(tx) = batch.take() {
        let _ = tx.commit();
    }
    if let Ok(n) = c.query_row("SELECT count(*) FROM docs", [], |r| r.get::<_, i64>(0)) {
        counts.lock().unwrap().indexed = n as u64;
    }
    // What changed here published for the other machines: at once after a
    // large reading, else no oftener than PUBLISH_EVERY (a transcript fixed or
    // made is a look each; the copy is the whole folder's).
    for (dir, listing) in &listed {
        let Some((n, last)) = owed.get(dir).copied() else { continue };
        if n == 0 || !shared::is_shared(dir) || (n < PUBLISH_AT_ONCE && last.is_some_and(|t| t.elapsed() < PUBLISH_EVERY)) {
            continue;
        }
        if let Err(e) = publish(c, dir, listing) {
            eprintln!("word index: publishing {}'s: {e:#}", dir.display());
        }
        owed.insert(dir.clone(), (0, Some(Instant::now())));
    }
    changed
}

/// Each library folder's catalog as last read here: the files that say it changed, as
/// they were, and the ids of its media then.
type Catalogs = HashMap<PathBuf, (Vec<Option<std::time::SystemTime>>, HashSet<i64>)>;

/// A look through the index for what no library has any more: a library folder at a
/// step, so the thread still indexes between them and stops while the picture moves.
struct Pruning {
    /// Each library folder: its library's id (as the keys name it) and its transcripts
    /// indexed (path, media id).
    folders: Vec<(PathBuf, String, Vec<(String, i64)>)>,
    at: usize,
    gone: Vec<String>,
}

impl Pruning {
    fn start(c: &Connection) -> Pruning {
        let mut by: HashMap<PathBuf, (String, Vec<(String, i64)>)> = HashMap::new();
        if let Ok(mut st) = c.prepare("SELECT path, key FROM docs") {
            let rows = st.query_map([], |r| Ok((r.get::<_, String>(0)?, r.get::<_, String>(1)?)));
            for (path, key) in rows.into_iter().flatten().flatten() {
                let Some((lib, id)) = key.rsplit_once('#') else { continue };
                let Ok(id) = id.parse::<i64>() else { continue };
                let Some(folder) = Path::new(&path).parent().and_then(Path::parent) else { continue };
                by.entry(folder.to_path_buf()).or_insert_with(|| (lib.to_string(), Vec::new())).1.push((path, id));
            }
        }
        Pruning { folders: by.into_iter().map(|(f, (lib, docs))| (f, lib, docs)).collect(), at: 0, gone: Vec::new() }
    }

    /// One library folder looked at; true when every one has been.
    fn step(&mut self, catalogs: &mut Catalogs) -> bool {
        let Some((folder, lib, docs)) = self.folders.get(self.at) else { return true };
        self.at += 1;
        match crate::libraries::presence(folder, lib) {
            crate::libraries::Presence::Away => {}
            crate::libraries::Presence::Deleted => {
                catalogs.remove(folder);
                self.gone.extend(docs.iter().map(|(p, _)| p.clone()));
            }
            crate::libraries::Presence::There => {
                let stamp: Vec<Option<std::time::SystemTime>> = ingest::catalog::change_files(folder).iter().map(|f| std::fs::metadata(f).and_then(|m| m.modified()).ok()).collect();
                if catalogs.get(folder).is_none_or(|(s, _)| *s != stamp) {
                    match ingest::catalog::read_kept(folder) {
                        Ok(kept) => {
                            catalogs.insert(folder.clone(), (stamp, kept.into_iter().map(|(id, _)| id).collect()));
                        }
                        // Not read just now: nothing is judged by it.
                        Err(_) => return self.at >= self.folders.len(),
                    }
                }
                let ids = &catalogs[folder].1;
                self.gone.extend(docs.iter().filter(|(_, id)| !ids.contains(id)).map(|(p, _)| p.clone()));
            }
        }
        self.at >= self.folders.len()
    }

    /// What was found gone taken out of the index (the file made small again after
    /// many): how many transcripts.
    fn finish(self, c: &Connection, counts: &Mutex<Counts>) -> usize {
        if self.gone.is_empty() {
            return 0;
        }
        let out = (|| -> Result<()> {
            let tx = c.unchecked_transaction()?;
            tx.execute_batch("CREATE TEMP TABLE IF NOT EXISTS gone (path TEXT PRIMARY KEY); DELETE FROM gone;")?;
            {
                let mut put = tx.prepare("INSERT OR IGNORE INTO gone (path) VALUES (?1)")?;
                for p in &self.gone {
                    put.execute(params![p])?;
                }
            }
            // One pass over the windows for them all: the path is not indexed in them.
            tx.execute_batch("DELETE FROM windows WHERE path IN (SELECT path FROM gone); DELETE FROM docs WHERE path IN (SELECT path FROM gone); DELETE FROM gone;")?;
            tx.commit()?;
            Ok(())
        })();
        if let Err(e) = out {
            eprintln!("word index: forgetting what no library has: {e:#}");
            return 0;
        }
        if self.gone.len() >= SHRINK_FROM
            && let Err(e) = c.execute_batch("INSERT INTO windows (windows) VALUES ('optimize'); VACUUM;")
        {
            eprintln!("word index: making its file small again: {e:#}");
        }
        if let Ok(n) = c.query_row("SELECT count(*) FROM docs", [], |r| r.get::<_, i64>(0)) {
            counts.lock().unwrap().indexed = n as u64;
        }
        eprintln!("word index: {} transcripts no library has any more forgotten", self.gone.len());
        self.gone.len()
    }
}

/// Where the index of the transcripts folder `dir` is published: in its library, beside it.
fn published_at(dir: &Path) -> Option<PathBuf> {
    Some(dir.parent()?.join(PUBLISHED_DIR).join("words.sqlite"))
}

/// A published copy opened (this machine's copy of it, as any shared file is read), or
/// None if there is none or it is of another format.
fn open_published(dir: &Path) -> Option<Connection> {
    let local = shared::local(&published_at(dir)?)?;
    let p = Connection::open_with_flags(local, rusqlite::OpenFlags::SQLITE_OPEN_READ_ONLY).ok()?;
    (p.query_row("PRAGMA user_version", [], |r| r.get::<_, i64>(0)).ok()? == PUBLISHED_FORMAT).then_some(p)
}

/// This machine's stamps of the transcripts indexed in `dir`, by file name.
fn stamps_indexed(c: &Connection, dir: &Path) -> Result<HashMap<String, String>> {
    let prefix = format!("{}{}", dir.to_string_lossy(), std::path::MAIN_SEPARATOR);
    let mut st = c.prepare_cached("SELECT path, stamp FROM docs WHERE substr(path, 1, ?1) = ?2")?;
    let rows = st.query_map(params![prefix.chars().count() as i64, prefix], |r| Ok((r.get::<_, String>(0)?, r.get::<_, String>(1)?)))?;
    Ok(rows.flatten().map(|(p, s)| (p[prefix.len()..].to_string(), s)).collect())
}

/// What another machine published of the transcripts in `dir`, taken into this index:
/// each of `names` not indexed here as it now is (`listing`: every file there with its
/// stamp) and published as it now is. Only where IMPORT_FROM or more are wanting: a few
/// are as soon read. The media keys of those taken.
fn take_published(c: &Connection, dir: &Path, listing: &HashMap<std::ffi::OsString, String>, names: &[&std::ffi::OsStr]) -> Result<Vec<String>> {
    let have = stamps_indexed(c, dir)?;
    let wanting: std::collections::HashSet<String> = names
        .iter()
        .filter_map(|n| {
            let now = listing.get(*n)?;
            let name = n.to_string_lossy().into_owned();
            (have.get(&name) != Some(now)).then_some(name)
        })
        .collect();
    if wanting.len() < IMPORT_FROM {
        return Ok(Vec::new());
    }
    let Some(p) = open_published(dir) else { return Ok(Vec::new()) };
    let tx = c.unchecked_transaction()?;
    let mut taken = std::collections::HashSet::new();
    let mut keys = Vec::new();
    {
        let mut docs = p.prepare("SELECT name, key, stamp FROM docs")?;
        let mut rows = docs.query([])?;
        while let Some(r) = rows.next()? {
            let (name, key, stamp): (String, String, String) = (r.get(0)?, r.get(1)?, r.get(2)?);
            if !wanting.contains(&name) || listing.get(std::ffi::OsStr::new(&name)) != Some(&stamp) {
                continue;
            }
            let path = dir.join(&name).to_string_lossy().into_owned();
            tx.execute("DELETE FROM windows WHERE path = ?1", params![path])?;
            tx.execute("DELETE FROM docs WHERE path = ?1", params![path])?;
            tx.execute("INSERT INTO docs (path, key, stamp) VALUES (?1, ?2, ?3)", params![path, key, stamp])?;
            taken.insert(name);
            keys.push(key);
        }
        let mut windows = p.prepare("SELECT name, text, idx FROM windows")?;
        let mut rows = windows.query([])?;
        while let Some(r) = rows.next()? {
            let name: String = r.get(0)?;
            if taken.contains(&name) {
                tx.execute("INSERT INTO windows (text, path, idx) VALUES (?1, ?2, ?3)", params![r.get::<_, String>(1)?, dir.join(&name).to_string_lossy(), r.get::<_, String>(2)?])?;
            }
        }
    }
    tx.commit()?;
    Ok(keys)
}

/// This machine's index of the transcripts in `dir` written into their library for the
/// others: each by its file's name (a share is not at the same place on every machine),
/// with what a copy published before has of transcripts not indexed here and still as
/// they were (another project's, using the same library). Made here and put there
/// whole, under another name first, so no machine reads half of one; never opened where
/// it lies, since a database written over a share by several machines does not stay sound.
fn publish(c: &Connection, dir: &Path, listing: &HashMap<std::ffi::OsString, String>) -> Result<()> {
    let to = published_at(dir).context(tx!("a transcripts folder is in a library"))?;
    let made = shared::cache_root().join(format!("words-publish-{}.sqlite", std::process::id()));
    let _ = std::fs::remove_file(&made);
    let ours = stamps_indexed(c, dir)?;
    {
        let mut out = Connection::open(&made)?;
        out.execute_batch(&format!(
            "PRAGMA user_version = {PUBLISHED_FORMAT};
             CREATE TABLE docs (name TEXT PRIMARY KEY, key TEXT NOT NULL, stamp TEXT NOT NULL);
             CREATE TABLE windows (name TEXT NOT NULL, text TEXT NOT NULL, idx TEXT NOT NULL);"
        ))?;
        let tx = out.transaction()?;
        let prefix = format!("{}{}", dir.to_string_lossy(), std::path::MAIN_SEPARATOR);
        let cut = prefix.chars().count() as i64;
        {
            let mut st = c.prepare("SELECT path, key, stamp FROM docs WHERE substr(path, 1, ?1) = ?2")?;
            let mut rows = st.query(params![cut, prefix])?;
            while let Some(r) = rows.next()? {
                tx.execute("INSERT INTO docs (name, key, stamp) VALUES (?1, ?2, ?3)", params![&r.get::<_, String>(0)?[prefix.len()..], r.get::<_, String>(1)?, r.get::<_, String>(2)?])?;
            }
            let mut st = c.prepare("SELECT path, text, idx FROM windows WHERE substr(path, 1, ?1) = ?2")?;
            let mut rows = st.query(params![cut, prefix])?;
            while let Some(r) = rows.next()? {
                tx.execute("INSERT INTO windows (name, text, idx) VALUES (?1, ?2, ?3)", params![&r.get::<_, String>(0)?[prefix.len()..], r.get::<_, String>(1)?, r.get::<_, String>(2)?])?;
            }
        }
        if let Some(p) = open_published(dir) {
            let mut kept = std::collections::HashSet::new();
            let mut st = p.prepare("SELECT name, key, stamp FROM docs")?;
            let mut rows = st.query([])?;
            while let Some(r) = rows.next()? {
                let (name, key, stamp): (String, String, String) = (r.get(0)?, r.get(1)?, r.get(2)?);
                if !ours.contains_key(&name) && listing.get(std::ffi::OsStr::new(&name)) == Some(&stamp) {
                    tx.execute("INSERT INTO docs (name, key, stamp) VALUES (?1, ?2, ?3)", params![name, key, stamp])?;
                    kept.insert(name);
                }
            }
            let mut st = p.prepare("SELECT name, text, idx FROM windows")?;
            let mut rows = st.query([])?;
            while let Some(r) = rows.next()? {
                let name: String = r.get(0)?;
                if kept.contains(&name) {
                    tx.execute("INSERT INTO windows (name, text, idx) VALUES (?1, ?2, ?3)", params![name, r.get::<_, String>(1)?, r.get::<_, String>(2)?])?;
                }
            }
        }
        tx.commit()?;
    }
    let put = (|| -> Result<()> {
        let folder = to.parent().context(tx!("the library's folder"))?;
        std::fs::create_dir_all(folder)?;
        let part = folder.join(format!("words.sqlite.{:016x}-{}.part", shared::fnv(crate::machine::this().name.as_bytes()), std::process::id()));
        std::fs::copy(&made, &part)?;
        std::fs::rename(&part, &to).inspect_err(|_| {
            let _ = std::fs::remove_file(&part);
        })?;
        Ok(())
    })();
    let _ = std::fs::remove_file(&made);
    put
}

/// One transcript indexed again if its file changed; taken out if it's gone.
fn index(tx: &Connection, key: &str, path: &Path, now: Option<String>) -> Result<bool> {
    let p = path.to_string_lossy();
    let was: Option<String> = tx.query_row("SELECT stamp FROM docs WHERE path = ?1", params![p], |r| r.get(0)).optional()?;
    if now == was {
        return Ok(false);
    }
    tx.execute("DELETE FROM windows WHERE path = ?1", params![p])?;
    tx.execute("DELETE FROM docs WHERE path = ?1", params![p])?;
    if let Some(now) = now
        && let Some(t) = crate::edit_list::load(path)
    {
        let said: Vec<(usize, String)> = t.words.iter().enumerate().filter(|(_, w)| w.said).map(|(i, w)| (i, token(&w.text))).filter(|(_, t)| !t.is_empty()).collect();
        let mut at = 0;
        loop {
            let w = &said[at..said.len().min(at + WINDOW)];
            if !w.is_empty() {
                let text: Vec<&str> = w.iter().map(|(_, t)| t.as_str()).collect();
                let idx: Vec<usize> = w.iter().map(|(i, _)| *i).collect();
                tx.execute("INSERT INTO windows (text, path, idx) VALUES (?1, ?2, ?3)", params![text.join(" "), p, serde_json::to_string(&idx)?])?;
            }
            if at + WINDOW >= said.len() {
                break;
            }
            at += STEP;
        }
        tx.execute("INSERT INTO docs (path, key, stamp) VALUES (?1, ?2, ?3)", params![p, key, now])?;
    }
    Ok(true)
}

#[cfg(test)]
pub(crate) mod tests {
    use super::*;

    #[test]
    fn a_line_is_found_in_every_transcript_across_windows_fixes_and_all() {
        let dir = std::env::temp_dir().join(format!("word-index-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&dir);
        std::fs::create_dir_all(&dir).unwrap();
        let write = |name: &str, words: &[(&str, bool)]| {
            let ws: Vec<serde_json::Value> = words.iter().enumerate().map(|(i, (t, said))| serde_json::json!({"text": t, "start": i as f64, "end": i as f64 + 0.5, "removed": !said})).collect();
            let p = dir.join(name);
            std::fs::write(&p, serde_json::json!({"words": ws, "pauses": []}).to_string()).unwrap();
            p
        };
        // A long take: the line falls across the first two windows (words 18 to 22).
        let mut long: Vec<(String, bool)> = (0..60).map(|i| (format!("w{i}"), true)).collect();
        for (k, w) in ["Where's", "the", "money,", "Lebowski?"].iter().enumerate() {
            long[18 + k] = (w.to_string(), true);
        }
        let long: Vec<(&str, bool)> = long.iter().map(|(t, s)| (t.as_str(), *s)).collect();
        let a = write("1.json", &long);
        // A short one with "um" taken out between the words.
        let b = write("2.json", &[("So", true), ("where's", true), ("um", false), ("the", true), ("money", true)]);
        let ix = WordIndex::start_at(dir.join("words.sqlite")).unwrap();
        ix.refresh(vec![("lib#1".into(), a.clone()), ("lib#2".into(), b.clone())]);
        assert!(ix.flush(Duration::from_secs(5)));
        assert_eq!(ix.counts(), (2, 0));
        let mut hits = ix.search("where's the money", 10).unwrap();
        hits.sort_by(|x, y| x.key.cmp(&y.key));
        assert_eq!(hits, vec![Hit { key: "lib#1".into(), first: 18, last: 20 }, Hit { key: "lib#2".into(), first: 1, last: 4 }]);
        assert_eq!(ix.search("the money leb", 10).unwrap(), vec![Hit { key: "lib#1".into(), first: 19, last: 21 }], "the last word a prefix");
        for key in ["lib#1", "lib#2"] {
            let only = std::collections::BTreeSet::from([key.to_string()]);
            let got = ix.search_in("where's the money", 1, Some(&only)).unwrap();
            assert_eq!(got.iter().map(|h| h.key.as_str()).collect::<Vec<_>>(), vec![key], "in one media alone: the other's never uses up the limit");
        }
        assert!(ix.search("um the", 10).unwrap().is_empty(), "a word taken out isn't said");
        // A fix: the file changes, and is indexed again.
        std::thread::sleep(Duration::from_millis(20));
        write("2.json", &[("So", true), ("where", true), ("is", true), ("it", true)]);
        ix.refresh(vec![("lib#2".into(), b.clone())]);
        ix.flush(Duration::from_secs(5));
        assert_eq!(ix.search("where's the money", 10).unwrap().len(), 1);
        assert_eq!(ix.search("where is it", 10).unwrap(), vec![Hit { key: "lib#2".into(), first: 1, last: 3 }]);
        // Gone, it's taken out.
        std::fs::remove_file(&b).unwrap();
        ix.refresh(vec![("lib#2".into(), b)]);
        ix.flush(Duration::from_secs(5));
        assert!(ix.search("where is it", 10).unwrap().is_empty());
        assert_eq!(ix.counts().0, 1);
        let _ = std::fs::remove_dir_all(&dir);
    }

    #[test]
    fn many_transcripts_in_a_folder_are_looked_at_by_its_listing() {
        let dir = std::env::temp_dir().join(format!("word-index-many-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&dir);
        std::fs::create_dir_all(dir.join("t")).unwrap();
        let write = |n: usize, word: &str| {
            let p = dir.join("t").join(format!("{n}.json"));
            std::fs::write(&p, serde_json::json!({"words": [{"text": word, "start": 0.0, "end": 0.5}, {"text": format!("take{n}"), "start": 0.5, "end": 1.0}], "pauses": []}).to_string()).unwrap();
            p
        };
        let docs: Vec<(String, PathBuf)> = (0..LISTED_FROM * 2).map(|n| (format!("lib#{n}"), write(n, "rolling"))).collect();
        assert_eq!(stamps_in(&dir.join("t")).get(std::ffi::OsStr::new("3.json")), stamp(&docs[3].1).as_ref(), "a listing's stamp is the file's own");
        let ix = WordIndex::start_at(dir.join("words.sqlite")).unwrap();
        ix.refresh(docs.clone());
        assert!(ix.flush(Duration::from_secs(10)));
        assert_eq!(ix.counts(), (LISTED_FROM as u64 * 2, 0));
        assert_eq!(ix.search("rolling take7", 10).unwrap(), vec![Hit { key: "lib#7".into(), first: 0, last: 1 }]);
        // One changed and one gone: found by the listing at the next look.
        std::thread::sleep(Duration::from_millis(20));
        write(7, "cut");
        std::fs::remove_file(&docs[8].1).unwrap();
        ix.refresh(docs);
        assert!(ix.flush(Duration::from_secs(10)));
        assert!(ix.search("rolling take7", 10).unwrap().is_empty());
        assert_eq!(ix.search("cut take7", 10).unwrap().len(), 1);
        assert!(ix.search("rolling take8", 10).unwrap().is_empty());
        assert_eq!(ix.counts().0, LISTED_FROM as u64 * 2 - 1);
        let _ = std::fs::remove_dir_all(&dir);
    }

    /// A folder the tests take for shared storage (EDITBRAIN_SHARED_ROOTS), the same for
    /// every test that needs one: the variable is the whole process's.
    pub(crate) fn shared_root() -> PathBuf {
        let root = std::env::temp_dir().join("editbrain-shared-tests");
        std::fs::create_dir_all(&root).unwrap();
        unsafe { std::env::set_var("EDITBRAIN_SHARED_ROOTS", &root) };
        root
    }

    #[test]
    fn a_second_machine_takes_the_index_the_first_published_and_reads_only_what_changed() {
        let lib = shared_root().join(format!("words-lib-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&lib);
        let dir = lib.join("transcripts");
        std::fs::create_dir_all(&dir).unwrap();
        let write = |n: usize, word: &str| {
            let p = dir.join(format!("{n}.json"));
            std::fs::write(&p, serde_json::json!({"words": [{"text": word, "start": 0.0, "end": 0.5}, {"text": format!("take{n}"), "start": 0.5, "end": 1.0}], "pauses": []}).to_string()).unwrap();
            p
        };
        let n = PUBLISH_AT_ONCE + 8;
        let docs: Vec<(String, PathBuf)> = (0..n).map(|k| (format!("lib#{k}"), write(k, "rolling"))).collect();
        // The first machine reads them all, and publishes what it made into the library.
        let one = WordIndex::start_at(lib.join("machine-one.sqlite")).unwrap();
        one.refresh(docs.clone());
        assert!(one.flush(Duration::from_secs(30)));
        let published = lib.join(PUBLISHED_DIR).join("words.sqlite");
        assert!(published.is_file(), "published in the library");
        let p = Connection::open(&published).unwrap();
        assert_eq!(p.query_row("SELECT count(*) FROM docs WHERE name = '7.json' AND key = 'lib#7'", [], |r| r.get::<_, i64>(0)).unwrap(), 1, "each by its file's name, not this machine's path");
        drop(p);
        assert!(std::fs::read_dir(lib.join(PUBLISHED_DIR)).unwrap().flatten().all(|e| !e.file_name().to_string_lossy().ends_with(".part")), "nothing half written left");
        // One changes after; the second machine, with no index, takes the rest as
        // published and reads that one itself. The transcripts' own files are made
        // unreadable but for it, so anything else it has can only have been taken.
        std::thread::sleep(Duration::from_millis(20));
        write(7, "cut");
        for (k, (_, path)) in docs.iter().enumerate() {
            if k != 7 && k % 2 == 0 {
                let m = std::fs::metadata(path).unwrap();
                let t = m.modified().unwrap();
                std::fs::write(path, vec![b' '; m.len() as usize]).unwrap(); // the same size, not a transcript
                std::fs::File::options().write(true).open(path).unwrap().set_modified(t).unwrap();
            }
        }
        let two = WordIndex::start_at(lib.join("machine-two.sqlite")).unwrap();
        two.refresh(docs.clone());
        assert!(two.flush(Duration::from_secs(30)));
        assert_eq!(two.counts(), (n as u64, 0));
        assert_eq!(two.search("rolling take262", 10).unwrap(), vec![Hit { key: "lib#262".into(), first: 0, last: 1 }], "found in one it never read");
        assert_eq!(two.search("cut take7", 10).unwrap().len(), 1, "the one changed since was read");
        assert!(two.search("rolling take7", 1000).unwrap().iter().all(|h| h.key != "lib#7"), "not as it was published");
        let _ = std::fs::remove_dir_all(&lib);
    }

    #[test]
    fn what_no_library_has_is_forgotten_and_a_library_away_is_kept() {
        let root = std::env::temp_dir().join(format!("word-index-prune-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&root);
        // A library and its media, as ingest leaves them: the catalog's id and media ids.
        let library = |dir: &Path, media: &[i64]| -> String {
            let id = ingest::catalog::Catalog::open(dir).unwrap().id().unwrap();
            let c = Connection::open(dir.join("catalog.db")).unwrap();
            for m in media {
                c.execute(
                    "INSERT INTO media (id, path, source, source_hash, in_place, width, height, pix_fmt, profile, rate_num, rate_den, frames, timecode, drop_frame, primaries, transfer, matrix, audio_tracks, deinterlaced, frame_offsets, frame_sizes)
                     VALUES (?1, ?2, '', '', 0, 0, 0, '', '', 24, 1, 0, '', 0, 0, 0, 0, 1, 0, x'', x'')",
                    params![m, format!("media/{m}.mov")],
                )
                .unwrap();
            }
            id
        };
        let write = |dir: &Path, n: i64, word: &str| {
            let p = dir.join("transcripts").join(format!("{n}.json"));
            std::fs::create_dir_all(p.parent().unwrap()).unwrap();
            std::fs::write(&p, serde_json::json!({"words": [{"text": word, "start": 0.0, "end": 0.5}, {"text": format!("take{n}"), "start": 0.5, "end": 1.0}], "pauses": []}).to_string()).unwrap();
            p
        };
        let libs = root.join("libs");
        let (here, deleted, replaced) = (libs.join("here"), libs.join("deleted"), libs.join("replaced"));
        let a = library(&here, &[1, 2]);
        let b = library(&deleted, &[1]);
        let mut docs = vec![(format!("{a}#1"), write(&here, 1, "kept")), (format!("{a}#2"), write(&here, 2, "kept")), (format!("{a}#3"), write(&here, 3, "dropped"))];
        docs.push((format!("{b}#1"), write(&deleted, 1, "deleted")));
        // A library in a folder another was made in since: its old key is no library's.
        library(&replaced, &[1]);
        docs.push(("0123456789abcdef0123456789abcdef#1".into(), write(&replaced, 1, "replaced")));
        // On a drive not here now: the folder it was in empty (a mount point), or missing.
        let unplugged = root.join("mnt").join("drive").join("lib");
        let c_id = library(&unplugged, &[1]);
        docs.push((format!("{c_id}#1"), write(&unplugged, 1, "away")));
        let gone_drive = root.join("media").join("other").join("lib");
        let d_id = library(&gone_drive, &[1]);
        docs.push((format!("{d_id}#1"), write(&gone_drive, 1, "away")));
        let ix = WordIndex::start_at(root.join("words.sqlite")).unwrap();
        ix.refresh(docs.clone());
        assert!(ix.flush(Duration::from_secs(10)));
        assert_eq!(ix.counts(), (7, 0));
        let mut keys: Vec<String> = docs.iter().map(|(k, _)| k.clone()).collect();
        keys.sort();
        assert_eq!(ix.take_changed(), keys, "each transcript taken in is said to have changed");
        ix.refresh(docs.clone());
        assert!(ix.flush(Duration::from_secs(10)));
        assert!(ix.take_changed().is_empty(), "read again unchanged: none");
        // The library deleted; the drives taken away (one leaves its empty mount point).
        std::fs::remove_dir_all(&deleted).unwrap();
        std::fs::remove_dir_all(root.join("mnt").join("drive")).unwrap();
        std::fs::create_dir_all(root.join("mnt").join("drive")).unwrap();
        std::fs::remove_dir_all(root.join("media")).unwrap();
        // While the picture moves, nothing is looked at.
        ix.set_moving(true);
        assert_eq!(ix.prune(Duration::from_millis(600)), None, "not while the picture moves");
        ix.set_moving(false);
        assert_eq!(ix.prune(Duration::from_secs(10)), Some(3), "the media its catalog hasn't, the library deleted, the one made over");
        assert_eq!(ix.counts().0, 4);
        let found = |q: &str| -> Vec<String> {
            let mut k: Vec<String> = ix.search(q, 10).unwrap().into_iter().map(|h| h.key).collect();
            k.sort();
            k
        };
        assert_eq!(found("kept"), vec![format!("{a}#1"), format!("{a}#2")]);
        assert!(found("dropped").is_empty() && found("deleted").is_empty() && found("replaced").is_empty());
        let mut away = vec![format!("{c_id}#1"), format!("{d_id}#1")];
        away.sort();
        assert_eq!(found("away"), away, "a library on a drive not here now is kept");
        assert_eq!(ix.prune(Duration::from_secs(10)), Some(0), "looked at again: nothing more");
        let _ = std::fs::remove_dir_all(&root);
    }
}
