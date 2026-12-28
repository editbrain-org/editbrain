//! The media tool's moves (docs/media-tool.md, "Moving", "Shared storage", "Long jobs"): which
//! drives a job may use (SetDriveAccess), a library's media lock, a library part copied to
//! another drive in the background with a journal (MoveLibraryPart), and the folders such
//! moves leave behind (DeleteLeftBehind).

use text::tx;
use std::collections::{BTreeMap, HashMap};
use std::io::{Read, Write};
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Mutex};
use std::time::Duration;

use anyhow::{Context, Result, anyhow, bail};
use serde_json::{Value, json};

// Drives, allowed per job.

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Access {
    Off,
    Look,
    Write,
}

/// None: every drive (editbrain itself); else the job's choices by location name.
static ACCESS: Mutex<Option<HashMap<String, Access>>> = Mutex::new(None);

pub fn set_access(drives: &HashMap<String, String>, clear: bool) -> Result<()> {
    if clear {
        *ACCESS.lock().unwrap() = None;
        return Ok(());
    }
    let mut m = HashMap::new();
    for (name, mode) in drives {
        let a = match mode.as_str() {
            "off" => Access::Off,
            "look" => Access::Look,
            "write" => Access::Write,
            other => bail!(tx!("a drive is \"off\", \"look\" or \"write\", not {other:?}")),
        };
        m.insert(name.clone(), a);
    }
    *ACCESS.lock().unwrap() = Some(m);
    Ok(())
}

/// The media location `path` is in (the deepest), by name.
pub fn location_of(path: &Path) -> Option<String> {
    ingest::locations::get()
        .into_iter()
        .filter(|(_, root)| platform::paths::starts_with(path, root))
        .max_by_key(|(_, root)| root.components().count())
        .map(|(n, _)| n)
}

fn access_of(path: &Path) -> (Access, String) {
    let g = ACCESS.lock().unwrap();
    let Some(m) = g.as_ref() else { return (Access::Write, String::new()) };
    match location_of(path) {
        Some(name) => (m.get(&name).copied().unwrap_or(Access::Off), name),
        None => (Access::Off, path.display().to_string()),
    }
}

/// Refused (naming the drive) unless this job may write where `path` is.
pub fn may_write(path: &Path) -> Result<()> {
    match access_of(path) {
        (Access::Write, _) => Ok(()),
        (a, name) => Err(crate::editing::Refused(format!(
            "{name} is set to {} for this job: set it to Can write to change anything there",
            if a == Access::Look { "Look only" } else { "Off" }
        ))
        .into()),
    }
}

/// Refused (naming the drive) unless this job may read where `path` is.
pub fn may_read(path: &Path) -> Result<()> {
    match access_of(path) {
        (Access::Off, name) => Err(crate::editing::Refused(format!("{name} is Off for this job")).into()),
        _ => Ok(()),
    }
}

// A library's media lock.

const LOCK_NAME: &str = ".editbrain-media.lock";

/// Where library `library`'s media lock is: in its first part's folder (else the first
/// part there now).
fn lock_file(library: &str) -> Option<PathBuf> {
    lock_among(&crate::libraries::parts_of(library), library)
}

/// lock_file, among library `library`'s parts as parts_of gives them.
fn lock_among(parts: &[crate::libraries::Part], library: &str) -> Option<PathBuf> {
    parts.iter().find(|p| p.online && p.id == library).or_else(|| parts.iter().find(|p| p.online)).map(|p| p.dir.join(LOCK_NAME))
}

/// Who holds library `library`'s media, and doing what: "MyFilm's media is being moved by
/// edit1 (Sam) since 14:02". None while it's free or this engine holds it.
pub fn held_by(library: &str) -> Option<String> {
    held_in(&lock_file(library)?)
}

/// held_by, among library `library`'s parts as parts_of gives them.
pub fn held_among(parts: &[crate::libraries::Part], library: &str) -> Option<String> {
    held_in(&lock_among(parts, library)?)
}

fn held_in(f: &Path) -> Option<String> {
    match crate::locks::state(&f) {
        crate::locks::State::Held { holder, stale: false } => {
            let what = std::fs::read_to_string(f.with_extension("what")).unwrap_or_default();
            Some(format!("its media is being {} by {}", if what.trim().is_empty() { "worked on" } else { what.trim() }, holder.said()))
        }
        _ => None,
    }
}

/// Refused while someone else holds library `library`'s media, or this engine is moving
/// a part of it (what is written into a part being copied would be left behind).
pub fn check_free(library: &str) -> Result<()> {
    if moving_in(library) {
        return Err(crate::editing::Refused("its media is being moved by this machine: wait for the move, or stop it".into()).into());
    }
    match held_by(library) {
        Some(why) => Err(crate::editing::Refused(why).into()),
        None => Ok(()),
    }
}

/// Library `library`'s media held by this engine until dropped (`what` is said to others:
/// "moved"); a stale holder is taken over.
pub struct MediaHold {
    file: PathBuf,
}

impl MediaHold {
    pub fn take(library: &str, what: &str) -> Result<MediaHold> {
        let file = lock_file(library).ok_or_else(|| anyhow!(tx!("no part of library {library} is there now")))?;
        crate::locks::take(&file, true).map_err(|e| anyhow!("{}", e.to_string().replace("open on", "its media is held on")))?;
        let _ = std::fs::write(file.with_extension("what"), what);
        Ok(MediaHold { file })
    }

    pub fn beat(&self) {
        let _ = crate::locks::beat(&self.file);
    }
}

impl Drop for MediaHold {
    fn drop(&mut self) {
        crate::locks::release(&self.file);
        let _ = std::fs::remove_file(self.file.with_extension("what"));
    }
}

// Part moves.

const JOURNAL: &str = ".editbrain-move.json";
pub const MOVED_NOTE: &str = "MOVED.json";
const PUT_ASIDE: &str = "catalog.db.moved";

pub struct Move {
    pub job: u64,
    pub part: String,
    pub library: String,
    pub from: PathBuf,
    pub to: PathBuf,
    pub state: String,
    pub files: usize,
    pub files_done: usize,
    pub bytes: u64,
    pub bytes_done: u64,
    pub note: String,
    pub by: String,
    stop: Arc<AtomicBool>,
    /// Done, and the engine not yet told (the controller forgets what it had of the part).
    pub unseen: bool,
}

static MOVES: Mutex<Vec<Arc<Mutex<Move>>>> = Mutex::new(Vec::new());

/// What part `from` (a folder) holds to move: every file, the catalog and anything of a
/// move or the lock left out (the catalog is written last, from the database). A folder
/// or file that can't be read is an error: a list short of what is there would be moved,
/// and later deleted, as if it were whole.
pub fn files_of(from: &Path) -> Result<Vec<(PathBuf, u64)>> {
    let mut out = Vec::new();
    let mut stack = vec![from.to_path_buf()];
    while let Some(d) = stack.pop() {
        for e in std::fs::read_dir(&d).with_context(|| tx!("listing {folder}", folder = d.display()))? {
            let e = e.with_context(|| tx!("listing {folder}", folder = d.display()))?;
            let p = e.path();
            let name = e.file_name().to_string_lossy().into_owned();
            // A link is what it leads to: a file is copied as one, a folder isn't followed.
            let m = std::fs::metadata(&p).with_context(|| tx!("reading {path}", path = p.display()))?;
            let linked = e.file_type().is_ok_and(|t| t.is_symlink());
            if m.is_dir() {
                anyhow::ensure!(!linked, tx!("{path} is a link to a folder: what it leads to wouldn't be moved", path = p.display()));
                stack.push(p);
            } else if m.is_file() {
                let top = d == from;
                if top && (name.starts_with("catalog.db") || name == JOURNAL || name == MOVED_NOTE || name.starts_with(".editbrain-media.")) {
                    continue;
                }
                out.push((p.strip_prefix(from).unwrap_or(&p).to_path_buf(), m.len()));
            }
        }
    }
    out.sort();
    Ok(out)
}

/// Where part `from` goes on media location `root`: a folder of its name there (one this
/// move began, kept by its journal, else a fresh name).
pub fn destination(from: &Path, root: &Path) -> PathBuf {
    let name = from.file_name().map(|n| n.to_string_lossy().into_owned()).unwrap_or_else(|| "library".into());
    let mut to = root.join(&name);
    let mut n = 2;
    while to.exists() && !journal_of(&to).is_some_and(|j| j["from"].as_str() == Some(&from.display().to_string())) {
        to = root.join(format!("{name}_{n}"));
        n += 1;
    }
    to
}

fn journal_of(to: &Path) -> Option<Value> {
    serde_json::from_str(&std::fs::read_to_string(to.join(JOURNAL)).ok()?).ok()
}

/// Start moving part `part` (folder `from`, of `library`) to folder `to`.
pub fn start(part: &str, library: &str, from: &Path, to: &Path, hold: MediaHold) -> Result<u64> {
    static NEXT: Mutex<u64> = Mutex::new(0);
    let job = {
        let mut n = NEXT.lock().unwrap();
        *n += 1;
        *n
    };
    let files = files_of(from)?;
    let me = crate::machine::this();
    let m = Arc::new(Mutex::new(Move {
        job,
        part: part.into(),
        library: library.into(),
        from: from.into(),
        to: to.into(),
        state: "copying".into(),
        files: files.len(),
        files_done: 0,
        bytes: files.iter().map(|f| f.1).sum(),
        bytes_done: 0,
        note: String::new(),
        by: format!("{} ({})", me.name, me.user),
        stop: Arc::new(AtomicBool::new(false)),
        unseen: false,
    }));
    MOVES.lock().unwrap().push(m.clone());
    std::thread::Builder::new().name(format!("move-part-{job}")).spawn(move || {
        let r = run(&m, &hold);
        let mut g = m.lock().unwrap();
        match r {
            Ok(true) => g.state = "done".into(),
            Ok(false) => {
                g.state = "stopped".into();
                g.note = "stopped: move it there again to carry on".into();
            }
            Err(e) => {
                g.state = "failed".into();
                g.note = format!("{e:#}");
            }
        }
        g.unseen = true;
        drop(hold);
    })?;
    Ok(job)
}

/// A file's bytes hashed (FNV-1a, 64 bits, eight bytes at a time; the last few one at a
/// time), the same however the reads came.
struct Hasher {
    h: u64,
    /// Bytes short of eight, kept for the next read.
    rest: Vec<u8>,
}

impl Hasher {
    fn new() -> Hasher {
        Hasher { h: 0xcbf2_9ce4_8422_2325, rest: Vec::with_capacity(8) }
    }
    fn word(&mut self, c: &[u8]) {
        self.h = (self.h ^ u64::from_le_bytes(c.try_into().unwrap())).wrapping_mul(0x100_0000_01b3);
    }
    fn add(&mut self, mut b: &[u8]) {
        if !self.rest.is_empty() {
            let n = (8 - self.rest.len()).min(b.len());
            self.rest.extend_from_slice(&b[..n]);
            b = &b[n..];
            if self.rest.len() < 8 {
                return;
            }
            let w = std::mem::take(&mut self.rest);
            self.word(&w);
        }
        let mut chunks = b.chunks_exact(8);
        for c in &mut chunks {
            self.word(c);
        }
        self.rest.extend_from_slice(chunks.remainder());
    }
    fn end(mut self) -> u64 {
        for x in std::mem::take(&mut self.rest) {
            self.h = (self.h ^ x as u64).wrapping_mul(0x100_0000_01b3);
        }
        self.h
    }
}

fn hash_file(p: &Path) -> Result<u64> {
    let mut f = std::fs::File::open(p).with_context(|| tx!("reading {path}", path = p.display()))?;
    let mut h = Hasher::new();
    let mut buf = vec![0u8; 4 << 20];
    loop {
        let n = f.read(&mut buf)?;
        if n == 0 {
            return Ok(h.end());
        }
        h.add(&buf[..n]);
    }
}

/// Copy `src` to `dst`, hashing what is read; the copy then read back and hashed.
/// Ok(false) if stopped part way (the partial copy removed).
pub(crate) fn copy_checked(src: &Path, dst: &Path, stop: &AtomicBool, progress: &mut dyn FnMut(u64)) -> Result<bool> {
    if let Some(d) = dst.parent() {
        std::fs::create_dir_all(d).with_context(|| tx!("making {folder}", folder = d.display()))?;
    }
    let part = dst.with_file_name(format!(".{}.part", dst.file_name().unwrap_or_default().to_string_lossy()));
    let mut r = std::fs::File::open(src).with_context(|| tx!("reading {source}", source = src.display()))?;
    let mut w = std::fs::File::create(&part).with_context(|| tx!("writing {part}", part = part.display()))?;
    let mut h = Hasher::new();
    let mut buf = vec![0u8; 4 << 20];
    loop {
        if stop.load(Ordering::Relaxed) {
            drop(w);
            let _ = std::fs::remove_file(&part);
            return Ok(false);
        }
        let n = r.read(&mut buf)?;
        if n == 0 {
            break;
        }
        h.add(&buf[..n]);
        w.write_all(&buf[..n]).with_context(|| tx!("writing {part}", part = part.display()))?;
        progress(n as u64);
    }
    w.sync_all()?;
    drop(w);
    let back = hash_file(&part)?;
    if back != h.end() {
        let _ = std::fs::remove_file(&part);
        bail!(tx!("{dst} read back different from {source}: not moved", dst = dst.display(), source = src.display()));
    }
    std::fs::rename(&part, dst)?;
    if let Ok(m) = std::fs::metadata(src).and_then(|m| m.modified()) {
        let _ = std::fs::File::options().write(true).open(dst).and_then(|f| f.set_modified(m));
    }
    Ok(true)
}

pub(crate) fn stamp(p: &Path) -> (u64, i64) {
    let m = std::fs::metadata(p).ok();
    let len = m.as_ref().map_or(0, |m| m.len());
    let t = m.and_then(|m| m.modified().ok()).and_then(|t| t.duration_since(std::time::UNIX_EPOCH).ok()).map_or(0, |d| d.as_secs() as i64);
    (len, t)
}

/// The move itself: Ok(true) done, Ok(false) stopped.
fn run(m: &Arc<Mutex<Move>>, hold: &MediaHold) -> Result<bool> {
    let (from, to, stop, part) = {
        let g = m.lock().unwrap();
        (g.from.clone(), g.to.clone(), g.stop.clone(), g.part.clone())
    };
    std::fs::create_dir_all(&to).with_context(|| tx!("making {to}", to = to.display()))?;
    // The journal: each file checked there, with its source's size and time then.
    let mut journal = journal_of(&to).filter(|j| j["from"].as_str() == Some(&from.display().to_string())).unwrap_or_else(|| json!({"from": from.display().to_string(), "part": part, "checked": {}}));
    let write_journal = |j: &Value| -> Result<()> {
        let tmp = to.join(format!("{JOURNAL}.part"));
        std::fs::write(&tmp, serde_json::to_string(j)?)?;
        std::fs::rename(&tmp, to.join(JOURNAL))?;
        Ok(())
    };
    write_journal(&journal)?;
    let mut last_beat = std::time::Instant::now();
    // The folder is listed again after each pass, until a pass finds nothing to copy: a
    // file that came, or changed, while the others were copied is moved too. (Nothing of
    // this engine's writes into a library it is moving: check_free.)
    let mut files;
    let mut pass = 0;
    loop {
        files = files_of(&from)?;
        pass += 1;
        anyhow::ensure!(pass <= 20, tx!("{from} keeps changing: something is writing into it. Not moved", from = from.display()));
        {
            let mut g = m.lock().unwrap();
            g.files = files.len();
            g.bytes = files.iter().map(|f| f.1).sum();
        }
        let mut copied = false;
        for (rel, len) in &files {
            let (src, dst) = (from.join(rel), to.join(rel));
            let key = rel.to_string_lossy().replace('\\', "/");
            let now = stamp(&src);
            let trusted = journal["checked"][&key].as_array().is_some_and(|a| a.len() == 2 && a[0].as_u64() == Some(now.0) && a[1].as_i64() == Some(now.1)) && stamp(&dst).0 == now.0;
            if !trusted {
                copied = true;
                let mm = m.clone();
                let ok = copy_checked(&src, &dst, &stop, &mut |n| {
                    mm.lock().unwrap().bytes_done += n;
                    // Within a file too: a big one takes longer than the lock stays fresh.
                    if last_beat.elapsed() > Duration::from_secs(10) {
                        hold.beat();
                        last_beat = std::time::Instant::now();
                    }
                })?;
                if !ok {
                    return Ok(false);
                }
                // Its size and time as they were before the copy: changed since, it is
                // copied again next pass.
                journal["checked"][&key] = json!([now.0, now.1]);
                write_journal(&journal)?;
            } else if pass == 1 {
                m.lock().unwrap().bytes_done += len;
            }
            if pass == 1 || !trusted {
                let mut g = m.lock().unwrap();
                g.files_done = (g.files_done + 1).min(g.files);
            }
            if last_beat.elapsed() > Duration::from_secs(10) {
                hold.beat();
                last_beat = std::time::Instant::now();
            }
        }
        if stop.load(Ordering::Relaxed) {
            return Ok(false);
        }
        if !copied {
            break;
        }
    }
    // The catalog, whole, from the database as it is now (its log in it).
    ingest::catalog::letting_go(&from)?;
    let db = from.join("catalog.db");
    let into = to.join("catalog.db");
    let _ = std::fs::remove_file(&into);
    rusqlite::Connection::open_with_flags(&db, rusqlite::OpenFlags::SQLITE_OPEN_READ_ONLY)?.execute("VACUUM INTO ?1", [into.to_string_lossy()])?;
    rusqlite::Connection::open(&into)?.pragma_update(None, "journal_mode", "DELETE")?;
    anyhow::ensure!(ingest::catalog::read_id(&to).as_deref() == Some(part.as_str()), tx!("the catalog written at {to} doesn't say it is part {part}", to = to.display()));
    // The old one put aside, with a note of where it went: the part is found there now.
    let checked: BTreeMap<String, u64> = files.iter().map(|(r, l)| (r.to_string_lossy().replace('\\', "/"), *l)).collect();
    let me = crate::machine::this();
    let note = json!({"to": to.display().to_string(), "part": part, "at": crate::about::date(chrono_now()), "by": format!("{} ({})", me.name, me.user), "files": checked});
    std::fs::write(from.join(MOVED_NOTE), serde_json::to_string_pretty(&note)?)?;
    std::fs::rename(&db, from.join(PUT_ASIDE))?;
    for log in ["catalog.db-wal", "catalog.db-shm"] {
        let _ = std::fs::remove_file(from.join(log));
    }
    let _ = std::fs::remove_file(to.join(JOURNAL));
    crate::libraries::moved(&part, &to);
    Ok(true)
}

pub(crate) fn chrono_now() -> i64 {
    std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).map_or(0, |d| d.as_secs() as i64)
}

/// Is a part of library `library` being moved by this engine now?
pub fn moving_in(library: &str) -> bool {
    MOVES.lock().unwrap().iter().any(|m| {
        let g = m.lock().unwrap();
        g.library == library && g.state == "copying"
    })
}

/// Is part `part` being moved now?
pub fn moving(part: &str) -> bool {
    MOVES.lock().unwrap().iter().any(|m| {
        let g = m.lock().unwrap();
        g.part == part && g.state == "copying"
    })
}

pub fn stop(job: u64) -> Result<()> {
    let moves = MOVES.lock().unwrap();
    let m = moves.iter().find(|m| m.lock().unwrap().job == job).ok_or_else(|| anyhow!(tx!("no move {job}")))?;
    m.lock().unwrap().stop.store(true, Ordering::Relaxed);
    Ok(())
}

/// Moves done since last asked: (part, old folder, library).
pub fn take_finished() -> Vec<(String, PathBuf, String)> {
    let moves = MOVES.lock().unwrap();
    let mut out = Vec::new();
    for m in moves.iter() {
        let mut g = m.lock().unwrap();
        if g.unseen {
            g.unseen = false;
            if g.state == "done" {
                out.push((g.part.clone(), g.from.clone(), g.library.clone()));
            }
        }
    }
    out
}

pub fn moves_json() -> Vec<Value> {
    MOVES
        .lock()
        .unwrap()
        .iter()
        .map(|m| {
            let g = m.lock().unwrap();
            json!({"job": g.job, "part": g.part, "library": g.library, "from": g.from.display().to_string(), "to": g.to.display().to_string(),
                   "state": g.state, "files": g.files, "files_done": g.files_done, "bytes": g.bytes, "bytes_done": g.bytes_done, "note": g.note, "by": g.by})
        })
        .collect()
}

/// Folders part moves left behind, in the media locations this job may read: each with
/// its note.
pub fn left_behind() -> Vec<Value> {
    let mut out = Vec::new();
    for (_, root) in ingest::locations::get() {
        if may_read(&root).is_err() {
            continue;
        }
        find_left(&root, 0, &mut out);
    }
    out
}

fn find_left(dir: &Path, depth: usize, out: &mut Vec<Value>) {
    if dir.join(MOVED_NOTE).is_file() && dir.join(PUT_ASIDE).is_file() {
        if let Ok(note) = std::fs::read_to_string(dir.join(MOVED_NOTE)).map_err(anyhow::Error::from).and_then(|t| Ok(serde_json::from_str::<Value>(&t)?)) {
            let files = note["files"].as_object().map_or(0, |f| f.len());
            let bytes: u64 = note["files"].as_object().map_or(0, |f| f.values().filter_map(Value::as_u64).sum());
            out.push(json!({"path": dir.display().to_string(), "to": note["to"], "part": note["part"], "at": note["at"], "by": note["by"], "files": files, "bytes": bytes}));
        }
        return;
    }
    if depth >= 6 || dir.join("catalog.db").is_file() {
        return;
    }
    let Ok(rd) = std::fs::read_dir(dir) else { return };
    for e in rd.flatten() {
        if !shared::passed_over(&e.file_name().to_string_lossy()) && e.file_type().is_ok_and(|t| t.is_dir()) {
            find_left(&e.path(), depth + 1, out);
        }
    }
}

/// A left-behind folder checked against where it went: (its note, files, bytes), or why not.
pub fn check_left(path: &Path) -> Result<(Value, usize, u64)> {
    anyhow::ensure!(path.join(PUT_ASIDE).is_file(), tx!("{path} is not a folder a move left behind", path = path.display()));
    let note: Value = serde_json::from_str(&std::fs::read_to_string(path.join(MOVED_NOTE)).with_context(|| tx!("{path} has no note of where it went", path = path.display()))?)?;
    // A note without all three says nothing was checked: the folder is kept.
    let (Some(to), Some(part), Some(files)) = (note["to"].as_str().filter(|t| !t.is_empty()), note["part"].as_str().filter(|p| !p.is_empty()), note["files"].as_object().cloned()) else {
        bail!(tx!("{path}'s note of where it went is damaged: kept", path = path.display()));
    };
    let to = PathBuf::from(to);
    anyhow::ensure!(ingest::catalog::read_id(&to).as_deref() == Some(part), tx!("where it went ({to}) isn't there now: kept", to = to.display()));
    // What is in the folder now, not only what the note lists: a file that came after
    // the move's list was made is nowhere else.
    for (rel, len) in files_of(path).with_context(|| tx!("{path} can't be read whole: kept", path = path.display()))? {
        let key = rel.to_string_lossy().replace('\\', "/");
        if files.get(&key).and_then(Value::as_u64) != Some(len) {
            bail!(tx!("{key} came, or changed, after the move: it isn't at {to}. Kept", to = to.display()));
        }
    }
    let mut bytes = 0;
    for (rel, len) in &files {
        let len = len.as_u64().unwrap_or(0);
        let there = std::fs::metadata(to.join(rel)).map(|m| m.len()).ok();
        if there != Some(len) {
            bail!(tx!("{rel} isn't at {to} as it was moved: kept", to = to.display()));
        }
        bytes += len;
    }
    Ok((note, files.len(), bytes))
}

/// A size as people read it: "1.4 TB", "220 GB".
pub fn size_text(n: u64) -> String {
    for (unit, k) in [("TB", 1e12), ("GB", 1e9), ("MB", 1e6), ("KB", 1e3)] {
        if n as f64 >= k {
            let v = n as f64 / k;
            return if v < 10.0 { format!("{v:.1} {unit}") } else { format!("{v:.0} {unit}") };
        }
    }
    format!("{n} bytes")
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_hash_is_the_same_however_the_reads_came() {
        let data: Vec<u8> = (0..1000u32).map(|i| (i * 7 + 3) as u8).collect();
        let mut whole = Hasher::new();
        whole.add(&data);
        let whole = whole.end();
        for sizes in [vec![1, 2, 3, 5, 989], vec![7; 143], vec![8; 125], vec![999, 1], vec![3, 0, 997]] {
            let (mut h, mut at) = (Hasher::new(), 0);
            for n in sizes {
                h.add(&data[at..(at + n).min(data.len())]);
                at += n;
            }
            assert_eq!(h.end(), whole);
        }
    }

    #[test]
    fn what_came_after_a_move_keeps_the_folder_it_left() {
        let dir = std::env::temp_dir().join(format!("editbrain-left-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&dir);
        std::fs::create_dir_all(dir.join("media")).unwrap();
        std::fs::write(dir.join(PUT_ASIDE), b"").unwrap();
        // A note that says nothing checks nothing: kept.
        std::fs::write(dir.join(MOVED_NOTE), "{}").unwrap();
        assert!(check_left(&dir).unwrap_err().to_string().contains("damaged"));
        std::fs::write(dir.join(MOVED_NOTE), r#"{"to": "", "part": "", "files": {}}"#).unwrap();
        assert!(check_left(&dir).unwrap_err().to_string().contains("damaged"));
        // A folder that can't be listed is an error, not an empty list.
        assert!(files_of(&dir.join("none")).is_err());
        assert_eq!(files_of(&dir).unwrap(), vec![]);
        std::fs::write(dir.join("media").join("late.mov"), b"12345").unwrap();
        assert_eq!(files_of(&dir).unwrap(), vec![(PathBuf::from("media/late.mov"), 5)]);
        let _ = std::fs::remove_dir_all(&dir);
    }
}
