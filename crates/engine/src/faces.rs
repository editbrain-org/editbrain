//! Faces found by the engine (FindFaces): picture files queued to python/faces_worker.py
//! in its own venv (OpenCV's YuNet and SFace, on the processor), several at once, each
//! its own worker process. A file's faces are written into its library,
//! `<library>/faces/<media id>.json`, so a take is read once whichever project uses it.
//! Each face is then given one of the open project's people: the nearest if alike
//! enough, else a new one; people who come out alike are made one. The people are a view
//! value of the project (`PEOPLE_KEY` on `PEOPLE_TARGET`), kept with it and never an
//! edit.
//!
//! No file is started while the picture moves or a fast-tracked ingest holds. What is
//! still to read is kept (the preference `WAITING`) and carried on with at the next
//! start (not by the library worker's engine: `carries_on`). Faces found while a project was closed (another project's on a shared
//! library, another machine's) are given its people when it opens.
//!
//! The people are the project's, which only the engine's own thread changes: the people
//! thread asks it for them as they are (`Snapshot`), works out the file's people aside,
//! and hands back the whole value with the hash of what it started from; the engine's
//! thread keeps it only if the people have not changed meanwhile, else it is worked out
//! again.

use text::tx;
use std::collections::{BTreeMap, BTreeSet, VecDeque};
use std::ffi::OsString;
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Condvar, Mutex};
use std::time::{Duration, Instant};

use anyhow::{Context, Result, anyhow, bail, ensure};
use ingest::catalog::Catalog;
use platform::process::Signal;
use serde_json::{Value, json};

/// The project's people: a view value of a number of the interface's own.
pub const PEOPLE_TARGET: u64 = 0x7EA0_0000_0001;
pub const PEOPLE_KEY: &str = "editbrain.people";
/// Preference: the files still to read for faces, carried on with after a restart.
pub const WAITING: &str = "faces.waiting";
/// Preference: how many files are read for faces at once.
pub const WORKERS: &str = "faces.workers";
/// Preference: find faces in each file as its ingest is done (Ingest.faces unset); on unless set off.
pub const ON_INGEST: &str = "faces.on_ingest";
/// Faces this alike (cosine) are the same person (SFace's own line is 0.363).
const SAME: f32 = 0.40;
/// People whose averages come out this alike are one (a face found twice, as light or
/// angle changed).
const MERGE: f32 = 0.55;
const DIM: usize = 128;
/// The most files read at once, whatever is asked.
const MOST: usize = 16;

/// Whether this engine keeps the files still to read (`WAITING`) and carries on with them
/// at its start. Not the library worker's engine: what it has to do is worked out from
/// the library each time, and what editbrain left waiting is editbrain's to carry on with.
static CARRIES_ON: AtomicBool = AtomicBool::new(true);

pub fn carries_on() -> bool {
    CARRIES_ON.load(Ordering::Relaxed)
}

/// For the library worker's engine, before it starts.
pub fn leave_waiting_alone() {
    CARRIES_ON.store(false, Ordering::Relaxed);
}

/// Where the face tools are: $EDITBRAIN_FACES, else the data folder's.
pub fn home() -> PathBuf {
    std::env::var_os("EDITBRAIN_FACES").filter(|v| !v.is_empty()).map(PathBuf::from).unwrap_or_else(|| platform::paths::data_home().join("editbrain").join("faces"))
}

/// How the worker is run: [python, faces_worker.py], or a check's stand-in
/// ($EDITBRAIN_FACES_WORKER, a command line). An error says what to set up.
pub fn worker_command() -> Result<Vec<OsString>> {
    if let Some(fake) = std::env::var("EDITBRAIN_FACES_WORKER").ok().filter(|v| !v.trim().is_empty()) {
        return Ok(fake.split_whitespace().map(OsString::from).collect());
    }
    let python = platform::paths::venv_python(&home().join("venv"));
    ensure!(python.exists(), tx!("Finding faces needs its tools set up once: run scripts/faces_setup.sh (about 250 MB)"));
    for m in ["face_detection_yunet_2023mar.onnx", "face_recognition_sface_2021dec.onnx"] {
        ensure!(home().join("models").join(m).exists(), tx!("Finding faces is missing its model {m}: run scripts/faces_setup.sh again"));
    }
    let exe = std::env::current_exe()?;
    let script = exe.ancestors().map(|a| a.join("python/faces_worker.py")).find(|p| p.exists()).ok_or_else(|| anyhow!(tx!("python/faces_worker.py not found beside the engine")))?;
    Ok(vec![python.into_os_string(), script.into_os_string()])
}

/// Files read at once unless set: a face worker keeps about 12 cores busy.
pub fn default_workers() -> usize {
    (std::thread::available_parallelism().map_or(8, |n| n.get()) / 12).clamp(1, 6)
}

/// Where a file's faces are kept, and its key by its library's id.
pub fn path_of(key: &str) -> Result<(PathBuf, String)> {
    let (lib, id) = key.rsplit_once('#').ok_or_else(|| anyhow!(tx!("{key}: not a media key")))?;
    let id: i64 = id.parse().with_context(|| tx!("{key}: not a media key"))?;
    let dir = if crate::libraries::is_id(lib) { crate::libraries::dir(lib)? } else { PathBuf::from(lib) };
    let lib_id = if crate::libraries::is_id(lib) { lib.to_string() } else { crate::libraries::id_in(&dir)? };
    Ok((dir.join("faces").join(format!("{id}.json")), format!("{lib_id}#{id}")))
}

/// How far finding faces has got, as status says it.
#[derive(Clone, Debug, Default, PartialEq)]
pub struct Progress {
    /// Files waiting their turn.
    pub queued: u64,
    /// The files being read now, by name.
    pub running: Vec<String>,
    /// Read, and their faces given people, since the batch began.
    pub done: u64,
    pub failed: u64,
    /// Left out: sound only, or read already.
    pub skipped: u64,
    /// Nothing starts while the picture moves or a fast-tracked ingest holds.
    pub waiting: bool,
    /// About how long the rest takes at the pace so far (0: not known yet).
    pub seconds_left: f64,
    /// Files read at once.
    pub workers: u32,
    /// A library is being gone through for the files to read.
    pub listing: bool,
}

#[derive(Clone, Debug)]
enum Item {
    Key { key: String, again: bool },
    /// Every picture file of a library part not read yet (all with `again`).
    Library { library: String, again: bool },
}

/// The people as the engine's thread has them, for the people thread to work from.
#[derive(Clone, Debug)]
pub struct Snapshot {
    /// The open project's file; None with none open.
    pub project: Option<PathBuf>,
    pub people: Value,
    pub hash: u64,
}

/// The people worked out, to keep if they are still as `hash` says they were.
#[derive(Clone, Debug)]
pub struct Outcome {
    pub project: PathBuf,
    pub hash: u64,
    pub people: Value,
}

#[derive(Default)]
struct State {
    queue: VecDeque<Item>,
    /// The keys queued, for telling one asked for twice.
    queued: BTreeSet<String>,
    /// Being read: key to (its worker's process, 0 before it starts; the file's name).
    running: BTreeMap<String, (u32, String)>,
    /// Read, waiting to be given people.
    found: VecDeque<String>,
    /// Libraries of a project just opened, to be gone through for faces found while it was closed.
    opened: Option<Vec<String>>,
    /// Faces files in which one person's faces become another's: (media key, gone, keep).
    rewrites: VecDeque<(String, i64, i64)>,
    failed: Vec<(String, String)>,
    done: u64,
    skipped: u64,
    listing: u32,
    limit: usize,
    moving: bool,
    stopping: BTreeSet<String>,
    stop: bool,
    /// When this batch began, and how long of it nothing could start.
    started: Option<Instant>,
    paused: Duration,
    paused_since: Option<Instant>,
    /// What is still to read changed since `take_waiting`.
    waiting_changed: bool,
    // The exchange with the engine's thread.
    ask: bool,
    snapshot: Option<Snapshot>,
    outcome: Option<Outcome>,
    verdict: Option<bool>,
    /// Something to say in the engine's log and to clients, once.
    said: Vec<String>,
}

impl State {
    fn busy(&self) -> bool {
        !self.queue.is_empty() || !self.running.is_empty() || !self.found.is_empty() || self.listing > 0
    }
}

struct Shared {
    state: Mutex<State>,
    wake: Condvar,
    fast: Arc<crate::fast_track::FastTrack>,
}

pub struct Finder {
    shared: Arc<Shared>,
}

impl Finder {
    pub fn start(fast: Arc<crate::fast_track::FastTrack>) -> Result<Finder> {
        let shared = Arc::new(Shared { state: Mutex::new(State { limit: default_workers(), ..Default::default() }), wake: Condvar::new(), fast });
        for n in 0..MOST {
            let s = shared.clone();
            std::thread::Builder::new().name(format!("faces-{n}")).spawn(move || work(&s, n))?;
        }
        let s = shared.clone();
        std::thread::Builder::new().name("faces-people".into()).spawn(move || people_thread(&s))?;
        Ok(Finder { shared })
    }

    /// Queue these media keys (one queued or being read already is left as it is) and
    /// every picture file of these library parts not read yet (all with `again`), as one
    /// batch: with nothing going, what is counted starts afresh, once, before any of
    /// them can fail. How many keys were queued.
    pub fn add(&self, keys: &[String], libraries: &[String], again: bool) -> usize {
        let mut st = self.shared.state.lock().unwrap();
        if !st.busy() {
            // A new batch: counted afresh.
            st.started = Some(Instant::now());
            st.paused = Duration::ZERO;
            st.paused_since = None;
            st.done = 0;
            st.skipped = 0;
            st.failed.clear();
        }
        let mut n = 0;
        for key in keys {
            if st.queued.contains(key) || st.running.contains_key(key) {
                continue;
            }
            st.queued.insert(key.clone());
            st.queue.push_back(Item::Key { key: key.clone(), again });
            n += 1;
        }
        for library in libraries {
            st.queue.push_back(Item::Library { library: library.clone(), again });
        }
        st.waiting_changed |= n > 0;
        self.shared.wake.notify_all();
        n
    }

    /// Stop what is not finished: these media (all if none). How many.
    pub fn cancel(&self, keys: &[String]) -> usize {
        let mut st = self.shared.state.lock().unwrap();
        let hit = |k: &str| keys.is_empty() || keys.iter().any(|x| x == k);
        let before = st.queue.len();
        st.queue.retain(|i| match i {
            Item::Key { key, .. } => !hit(key),
            Item::Library { .. } => !keys.is_empty(),
        });
        let mut n = before - st.queue.len();
        let gone: Vec<String> = st.queued.iter().filter(|k| hit(k)).cloned().collect();
        for k in gone {
            st.queued.remove(&k);
        }
        let running: Vec<(String, u32)> = st.running.iter().filter(|(k, _)| hit(k)).map(|(k, (pid, _))| (k.clone(), *pid)).collect();
        for (key, pid) in running {
            st.stopping.insert(key);
            n += 1;
            if pid != 0 {
                // The child this engine started, still running (it is cleared once reaped).
                let _ = platform::process::signal_tree(pid, Signal::Terminate);
            }
        }
        st.waiting_changed = true;
        self.shared.wake.notify_all();
        n
    }

    pub fn set_workers(&self, n: usize) {
        let mut st = self.shared.state.lock().unwrap();
        let n = n.clamp(1, MOST);
        if st.limit != n {
            st.limit = n;
            self.shared.wake.notify_all();
        }
    }

    /// Told each turn of the engine's loop whether the picture moves.
    pub fn set_moving(&self, moving: bool) {
        let mut st = self.shared.state.lock().unwrap();
        if st.moving != moving {
            st.moving = moving;
            if !moving {
                self.shared.wake.notify_all();
            }
        }
    }

    pub fn progress(&self) -> Progress {
        let st = self.shared.state.lock().unwrap();
        let held = st.moving || self.shared.fast.holds();
        let left = (st.queue.len() + st.running.len()) as f64;
        let finished = st.done + st.failed.len() as u64;
        let seconds_left = match st.started {
            Some(t) if finished >= 3 && left > 0.0 => {
                let paused = st.paused + st.paused_since.map_or(Duration::ZERO, |p| p.elapsed());
                let spent = t.elapsed().saturating_sub(paused).as_secs_f64();
                spent / finished as f64 * left
            }
            _ => 0.0,
        };
        Progress {
            // With those just taken whose file is not opened yet: `running` names files.
            queued: (st.queue.iter().filter(|i| matches!(i, Item::Key { .. })).count() + st.running.values().filter(|(_, name)| name.is_empty()).count()) as u64,
            running: st.running.values().map(|(_, name)| name.clone()).filter(|n| !n.is_empty()).collect(),
            done: st.done,
            failed: st.failed.len() as u64,
            skipped: st.skipped,
            waiting: held && (!st.queue.is_empty() || !st.found.is_empty()),
            seconds_left,
            workers: st.limit as u32,
            listing: st.listing > 0 || st.queue.iter().any(|i| matches!(i, Item::Library { .. })),
        }
    }

    /// Each file's state, for a listing: {"queued": [key], "running": [key], "failed": [[key, why]]}.
    pub fn jobs(&self) -> Value {
        let st = self.shared.state.lock().unwrap();
        let queued: Vec<&str> = st.queue.iter().filter_map(|i| if let Item::Key { key, .. } = i { Some(key.as_str()) } else { None }).collect();
        json!({"queued": queued, "running": st.running.keys().collect::<Vec<_>>(), "naming": st.found, "failed": st.failed})
    }

    /// What is still to read, if that changed since this was last asked.
    pub fn take_waiting(&self) -> Option<Vec<String>> {
        let mut st = self.shared.state.lock().unwrap();
        if !std::mem::take(&mut st.waiting_changed) {
            return None;
        }
        Some(st.running.keys().cloned().chain(st.queue.iter().filter_map(|i| if let Item::Key { key, .. } = i { Some(key.clone()) } else { None })).collect())
    }

    /// A project opened with these libraries: faces found in them while it was closed
    /// are given its people.
    pub fn opened(&self, libraries: Vec<String>) {
        self.shared.state.lock().unwrap().opened = Some(libraries);
        self.shared.wake.notify_all();
    }

    /// One person's faces become another's in these files (MergePeople).
    pub fn rewrite(&self, media: &[String], gone: i64, keep: i64) {
        let mut st = self.shared.state.lock().unwrap();
        st.rewrites.extend(media.iter().map(|m| (m.clone(), gone, keep)));
        self.shared.wake.notify_all();
    }

    /// The people thread wants the people as they are.
    pub fn asks(&self) -> bool {
        self.shared.state.lock().unwrap().ask
    }

    pub fn give(&self, snapshot: Snapshot) {
        let mut st = self.shared.state.lock().unwrap();
        st.ask = false;
        st.snapshot = Some(snapshot);
        self.shared.wake.notify_all();
    }

    /// The people worked out, for the engine's thread to keep or refuse (`verdict`).
    pub fn outcome(&self) -> Option<Outcome> {
        self.shared.state.lock().unwrap().outcome.take()
    }

    pub fn verdict(&self, kept: bool) {
        self.shared.state.lock().unwrap().verdict = Some(kept);
        self.shared.wake.notify_all();
    }

    pub fn take_said(&self) -> Vec<String> {
        std::mem::take(&mut self.shared.state.lock().unwrap().said)
    }
}

impl Drop for Finder {
    fn drop(&mut self) {
        let mut st = self.shared.state.lock().unwrap();
        st.stop = true;
        for (pid, _) in st.running.values() {
            if *pid != 0 {
                let _ = platform::process::signal_tree(*pid, Signal::Terminate);
            }
        }
        self.shared.wake.notify_all();
    }
}

/// One of the threads that read files: the first `limit` of them take from the queue.
fn work(shared: &Shared, n: usize) {
    loop {
        let item = {
            let mut st = shared.state.lock().unwrap();
            loop {
                if st.stop {
                    return;
                }
                let held = st.moving || shared.fast.holds();
                let waiting = !st.queue.is_empty();
                match (held && waiting, st.paused_since) {
                    (true, None) => st.paused_since = Some(Instant::now()),
                    (false, Some(since)) => {
                        st.paused += since.elapsed();
                        st.paused_since = None;
                    }
                    _ => {}
                }
                if waiting && !held && n < st.limit && st.running.len() < st.limit {
                    break;
                }
                st = shared.wake.wait_timeout(st, Duration::from_millis(250)).unwrap().0;
            }
            let item = st.queue.pop_front().expect("not empty");
            match &item {
                Item::Key { key, .. } => {
                    st.queued.remove(key);
                    st.running.insert(key.clone(), (0, String::new()));
                }
                Item::Library { .. } => st.listing += 1,
            }
            st.waiting_changed = true;
            item
        };
        match item {
            Item::Library { library, again } => {
                let found = list_library(&library, again);
                let mut st = shared.state.lock().unwrap();
                st.listing -= 1;
                match found {
                    Ok(keys) => {
                        for key in keys {
                            if !st.queued.contains(&key) && !st.running.contains_key(&key) {
                                st.queued.insert(key.clone());
                                st.queue.push_back(Item::Key { key, again });
                            }
                        }
                    }
                    Err(e) => st.failed.push((library, format!("{e:#}"))),
                }
                st.waiting_changed = true;
                shared.wake.notify_all();
            }
            Item::Key { key, again } => {
                let got = read_one(shared, &key, again);
                let mut st = shared.state.lock().unwrap();
                st.running.remove(&key);
                let stopped = st.stopping.remove(&key);
                match got {
                    _ if stopped => {}
                    Ok(Read::Found(canonical)) => st.found.push_back(canonical),
                    Ok(Read::Skipped) => st.skipped += 1,
                    Err(e) => st.failed.push((key, format!("{e:#}"))),
                }
                st.waiting_changed = true;
                shared.wake.notify_all();
            }
        }
    }
}

enum Read {
    /// Its faces are in its library, to be given people: the key by its library's id.
    Found(String),
    /// Sound only.
    Skipped,
}

/// The picture files of a library part whose faces are not found yet (all with `again`).
fn list_library(library: &str, again: bool) -> Result<Vec<String>> {
    let dir = if crate::libraries::is_id(library) { crate::libraries::dir(library)? } else { PathBuf::from(library) };
    let cat = Catalog::open_existing(&dir)?;
    let lib_id = cat.id()?;
    let have = found_in(&dir);
    let mut keys = Vec::new();
    for id in cat.picture_ids()? {
        if again || !have.contains(&id) {
            keys.push(format!("{lib_id}#{id}"));
        }
    }
    Ok(keys)
}

/// The media ids whose faces are in a library part's faces folder.
pub fn found_in(dir: &Path) -> BTreeSet<i64> {
    std::fs::read_dir(dir.join("faces"))
        .map(|d| d.flatten().filter_map(|e| e.file_name().to_str().and_then(|n| n.strip_suffix(".json")).and_then(|n| n.parse().ok())).collect())
        .unwrap_or_default()
}

fn read_one(shared: &Shared, key: &str, again: bool) -> Result<Read> {
    let (lib, id) = key.rsplit_once('#').ok_or_else(|| anyhow!(tx!("{key}: not a media key")))?;
    let id: i64 = id.parse().with_context(|| tx!("{key}: not a media key"))?;
    let dir = if crate::libraries::is_id(lib) { crate::libraries::dir(lib)? } else { PathBuf::from(lib) };
    let cat = Catalog::open_existing(&dir)?;
    let canonical = format!("{}#{id}", cat.id()?);
    let ix = cat.indexed(id).with_context(|| tx!("{key}: not in its library"))?;
    // Cut at once, its library file holds only its sound: the faces are read from the
    // original it is served from, the same pictures.
    let picture = cat.served(id).unwrap_or_else(|| ix.path.clone());
    drop(cat);
    if ix.width == 0 {
        return Ok(Read::Skipped);
    }
    let out = dir.join("faces").join(format!("{id}.json"));
    if out.exists() && !again {
        // Read already (another machine's, or one left running): only its people are wanted.
        return Ok(Read::Found(canonical));
    }
    let name = picture.file_name().map(|n| n.to_string_lossy().into_owned()).unwrap_or_default();
    if let Some(r) = shared.state.lock().unwrap().running.get_mut(key) {
        r.1 = name;
    }
    std::fs::create_dir_all(dir.join("faces"))?;
    let command = worker_command()?;
    let mut child = Command::new(&command[0])
        .args(&command[1..])
        .env(text::LANGUAGE_ENV, text::language())
        .arg(&picture)
        .arg("--out")
        .arg(&out)
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::piped())
        .spawn()
        .with_context(|| tx!("starting the face worker {command}", command = Path::new(&command[0]).display()))?;
    if let Some(r) = shared.state.lock().unwrap().running.get_mut(key) {
        r.0 = child.id();
    }
    // Its progress lines read as they come, so the pipe never fills; the last other line
    // is why it failed, if it does.
    let mut last = String::new();
    if let Some(err) = child.stderr.take() {
        use std::io::BufRead;
        for line in std::io::BufReader::new(err).lines().map_while(Result::ok) {
            if !line.starts_with("progress ") && !line.trim().is_empty() {
                last = line;
            }
        }
    }
    let status = child.wait()?;
    if shared.state.lock().unwrap().stopping.contains(key) {
        let _ = std::fs::remove_file(&out);
        bail!(tx!("stopped"));
    }
    if !status.success() || !out.exists() {
        bail!("{}", if last.is_empty() { "the face worker failed".to_string() } else { last });
    }
    Ok(Read::Found(canonical))
}

/// The thread that gives faces their people, one file at a time: they share the project's.
fn people_thread(shared: &Shared) {
    loop {
        enum Todo {
            Name(String),
            Opened(Vec<String>),
            Rewrite(String, i64, i64),
        }
        let todo = {
            let mut st = shared.state.lock().unwrap();
            loop {
                if st.stop {
                    return;
                }
                if let Some((m, gone, keep)) = st.rewrites.pop_front() {
                    break Todo::Rewrite(m, gone, keep);
                }
                if !st.moving {
                    if let Some(key) = st.found.front().cloned() {
                        break Todo::Name(key);
                    }
                    if let Some(libs) = st.opened.take() {
                        break Todo::Opened(libs);
                    }
                }
                st = shared.wake.wait_timeout(st, Duration::from_millis(250)).unwrap().0;
            }
        };
        match todo {
            Todo::Rewrite(media, gone, keep) => {
                if let Err(e) = rewrite_file(&media, gone, keep) {
                    eprintln!("faces: {media}: {e:#}");
                }
            }
            Todo::Name(key) => {
                let got = name_file(shared, &key);
                let mut st = shared.state.lock().unwrap();
                if st.found.front() == Some(&key) {
                    st.found.pop_front();
                }
                match got {
                    Ok(()) => st.done += 1,
                    Err(e) => st.failed.push((key, format!("{e:#}"))),
                }
                st.waiting_changed = true;
            }
            Todo::Opened(libs) => {
                if let Err(e) = name_found_while_closed(shared, &libs) {
                    eprintln!("giving people to faces found while the project was closed: {e:#}");
                }
            }
        }
    }
}

/// The people as the engine's thread has them now. None when the engine is stopping.
fn snapshot(shared: &Shared) -> Option<Snapshot> {
    let mut st = shared.state.lock().unwrap();
    st.snapshot = None;
    st.ask = true;
    loop {
        if st.stop {
            return None;
        }
        if let Some(s) = st.snapshot.take() {
            return Some(s);
        }
        st = shared.wake.wait_timeout(st, Duration::from_millis(100)).unwrap().0;
    }
}

/// Hand the people back; whether they were kept. None when the engine is stopping.
fn hand_back(shared: &Shared, outcome: Outcome) -> Option<bool> {
    let mut st = shared.state.lock().unwrap();
    st.verdict = None;
    st.outcome = Some(outcome);
    loop {
        if st.stop {
            return None;
        }
        if let Some(v) = st.verdict.take() {
            return Some(v);
        }
        st = shared.wake.wait_timeout(st, Duration::from_millis(100)).unwrap().0;
    }
}

/// A file's faces given the open project's people, and kept in both. With no project
/// open they wait for one (`name_found_while_closed`).
fn name_file(shared: &Shared, key: &str) -> Result<()> {
    let (path, key) = path_of(key)?;
    let mut file: Value = serde_json::from_slice(&std::fs::read(&path).with_context(|| tx!("reading {path}", path = path.display()))?).with_context(|| tx!("{path} is not a faces file", path = path.display()))?;
    for _ in 0..8 {
        let Some(snap) = snapshot(shared) else { return Ok(()) };
        let Some(project) = snap.project else { return Ok(()) };
        let mut people = snap.people;
        let already = file.get("people").and_then(Value::as_array).is_some_and(|p| !p.is_empty());
        let (given, merged) = if already {
            // Given before (by this project on another machine): only remembered.
            remember(&mut people, &key);
            (None, Vec::new())
        } else {
            let (given, merged) = assign(&mut people, &key, &file)?;
            (Some(given), merged)
        };
        match hand_back(shared, Outcome { project, hash: snap.hash, people }) {
            None => return Ok(()),
            Some(false) => continue,
            Some(true) => {}
        }
        if let Some(given) = given {
            file["people"] = json!(given);
            write_json(&path, &file)?;
        }
        for (media, gone, keep) in merged {
            if media == key {
                continue;
            }
            if let Err(e) = rewrite_file(&media, gone, keep) {
                eprintln!("faces: {media}: {e:#}");
            }
        }
        return Ok(());
    }
    bail!(tx!("the project's people kept changing while its faces were given theirs"))
}

/// Faces found in a project's libraries while it was closed, given its people: each
/// such file once, remembered in the people's "given".
fn name_found_while_closed(shared: &Shared, libraries: &[String]) -> Result<()> {
    let Some(snap) = snapshot(shared) else { return Ok(()) };
    if snap.project.is_none() {
        return Ok(());
    }
    let given: BTreeSet<&str> = snap.people.get("given").and_then(Value::as_array).map(|g| g.iter().filter_map(Value::as_str).collect()).unwrap_or_default();
    let mut todo = Vec::new();
    for lib in libraries {
        let Ok(dir) = crate::libraries::dir(lib) else { continue };
        todo.extend(found_in(&dir).into_iter().map(|id| format!("{lib}#{id}")).filter(|k| !given.contains(k.as_str())));
    }
    if todo.is_empty() {
        return Ok(());
    }
    shared.state.lock().unwrap().said.push(format!("Giving people to the faces found in {} file{} while the project was closed", todo.len(), if todo.len() == 1 { "" } else { "s" }));
    let mut n = 0;
    for key in todo {
        // Out of the way of editing: none while the picture moves, a breath between files.
        loop {
            let st = shared.state.lock().unwrap();
            if st.stop || st.opened.is_some() {
                return Ok(());
            }
            if !st.moving {
                break;
            }
            drop(st);
            std::thread::sleep(Duration::from_millis(250));
        }
        std::thread::sleep(Duration::from_millis(10));
        match name_file(shared, &key) {
            Ok(()) => n += 1,
            Err(e) => eprintln!("faces: {key}: {e:#}"),
        }
    }
    if n > 0 {
        shared.state.lock().unwrap().said.push(format!("People given to the faces in {n} file{}", if n == 1 { "" } else { "s" }));
    }
    Ok(())
}

fn write_json(path: &Path, v: &Value) -> Result<()> {
    let tmp = path.with_extension("json.part");
    std::fs::write(&tmp, serde_json::to_vec(v)?)?;
    std::fs::rename(&tmp, path)?;
    Ok(())
}

/// In a file's faces, person `gone`'s become `keep`'s.
fn rewrite_file(media: &str, gone: i64, keep: i64) -> Result<()> {
    let (path, _) = path_of(media)?;
    let Ok(bytes) = std::fs::read(&path) else { return Ok(()) };
    let mut file: Value = serde_json::from_slice(&bytes)?;
    let Some(people) = file.get_mut("people").and_then(Value::as_array_mut) else { return Ok(()) };
    let mut changed = false;
    for p in people.iter_mut() {
        if p.as_i64() == Some(gone) {
            *p = json!(keep);
            changed = true;
        }
    }
    if changed {
        write_json(&path, &file)?;
    }
    Ok(())
}

/// The hash the people are told apart by, between asking for them and handing them back.
pub fn hash_of(people: &Value) -> u64 {
    use std::hash::{Hash, Hasher};
    let mut h = std::collections::hash_map::DefaultHasher::new();
    people.to_string().hash(&mut h);
    h.finish()
}

/// The people of a project that has none yet.
pub fn no_people() -> Value {
    json!({"people": [], "next": 1})
}

fn people_of(data: &mut Value) -> &mut Vec<Value> {
    if !data.get("people").is_some_and(Value::is_array) {
        data["people"] = json!([]);
    }
    data["people"].as_array_mut().expect("made above")
}

/// A file's faces have their people: not looked at again when the project opens.
fn remember(data: &mut Value, media: &str) {
    if !data.get("given").is_some_and(Value::is_array) {
        data["given"] = json!([]);
    }
    let given = data["given"].as_array_mut().expect("made above");
    if !given.iter().any(|g| g.as_str() == Some(media)) {
        given.push(json!(media));
    }
}

fn dot(a: &[f32], b: &[f32]) -> f32 {
    a.iter().zip(b).map(|(x, y)| x * y).sum()
}

fn unit(v: &mut [f32]) {
    let n = dot(v, v).sqrt();
    if n > 0.0 {
        for x in v.iter_mut() {
            *x /= n;
        }
    }
}

/// Each of a file's faces given a person: the nearest of the project's people if alike
/// enough (`SAME`), else a new person, their averages kept up to date; then people who
/// come out alike (`MERGE`) made one, the most alike first, a name given winning over a
/// number. `data` is changed in place. Gives the person of each face, and for each
/// person made another's, the files where their faces are: (media, gone, keep).
pub fn assign(data: &mut Value, media: &str, file: &Value) -> Result<(Vec<i64>, Vec<(String, i64, i64)>)> {
    let emb = floats(file.get("embeddings").and_then(Value::as_str).unwrap_or(""))?;
    let faces = file.get("faces").and_then(Value::as_array).cloned().unwrap_or_default();
    let crops = file.get("crops").and_then(Value::as_object);
    let mut next = data.get("next").and_then(Value::as_i64).unwrap_or(1);
    let ps = people_of(data);
    let mut cents: Vec<Vec<f32>> = ps.iter().map(|p| floats(p.get("centroid").and_then(Value::as_str).unwrap_or("")).map(|mut c| { c.resize(DIM, 0.0); c })).collect::<Result<_>>()?;
    let mut changed = BTreeSet::new();
    let mut given = Vec::with_capacity(faces.len());
    let mut here: BTreeMap<i64, u64> = BTreeMap::new();
    let mut best_face: BTreeMap<i64, (f64, i64)> = BTreeMap::new();
    for f in &faces {
        let num = |k: usize| f.get(k).and_then(Value::as_f64).unwrap_or(0.0);
        let i = f.get(6).and_then(Value::as_i64).unwrap_or(-1);
        ensure!(i >= 0 && (i as usize + 1) * DIM <= emb.len(), tx!("a face names numbers the file does not have"));
        let e = &emb[i as usize * DIM..(i as usize + 1) * DIM];
        let best = cents.iter().enumerate().map(|(j, c)| (j, dot(c, e))).fold(None, |b: Option<(usize, f32)>, x| if b.is_none_or(|b| x.1 > b.1) { Some(x) } else { b });
        let j = match best {
            Some((j, sim)) if sim >= SAME => {
                let n = ps[j].get("n").and_then(Value::as_f64).unwrap_or(1.0) as f32;
                for (c, x) in cents[j].iter_mut().zip(e) {
                    *c = (*c * n + x) / (n + 1.0);
                }
                unit(&mut cents[j]);
                ps[j]["n"] = json!(n as i64 + 1);
                j
            }
            _ => {
                ps.push(json!({"id": next, "name": format!("Person {next}"), "n": 1, "face": null, "media": []}));
                next += 1;
                cents.push(e.to_vec());
                cents.len() - 1
            }
        };
        changed.insert(j);
        let id = ps[j].get("id").and_then(Value::as_i64).unwrap_or(0);
        given.push(id);
        *here.entry(id).or_default() += 1;
        let score = num(5) * num(3) * num(4);
        if crops.is_some_and(|c| c.contains_key(&i.to_string())) && best_face.get(&id).is_none_or(|b| score > b.0) {
            best_face.insert(id, (score, i));
        }
    }
    for (j, p) in ps.iter_mut().enumerate() {
        if changed.contains(&j) {
            p["centroid"] = json!(packed(&cents[j]));
        }
        let id = p.get("id").and_then(Value::as_i64).unwrap_or(0);
        if p.get("face").is_none_or(Value::is_null)
            && let Some((_, i)) = best_face.get(&id)
        {
            p["face"] = json!({"media": media, "i": i});
        }
        if here.contains_key(&id) {
            if !p.get("media").is_some_and(Value::is_array) {
                p["media"] = json!([]);
            }
            let m = p["media"].as_array_mut().expect("made above");
            if !m.iter().any(|x| x.as_str() == Some(media)) {
                m.push(json!(media));
            }
        }
    }
    data["next"] = json!(next);
    remember(data, media);
    // People found twice made one. Compared as kept (rounded), which is what is compared
    // the next time.
    let mut merged = Vec::new();
    loop {
        let ps = people_of(data);
        if ps.len() < 2 {
            break;
        }
        let kept: Vec<Vec<f32>> = ps.iter().map(|p| floats(p.get("centroid").and_then(Value::as_str).unwrap_or("")).unwrap_or_default()).collect();
        let mut best: Option<(usize, usize, f32)> = None;
        for a in 0..kept.len() {
            for b in a + 1..kept.len() {
                let s = dot(&kept[a], &kept[b]);
                if best.is_none_or(|x| s > x.2) {
                    best = Some((a, b, s));
                }
            }
        }
        let Some((a, b, s)) = best else { break };
        if s < MERGE {
            break;
        }
        let numbered = |p: &Value| p.get("name").and_then(Value::as_str).unwrap_or("").starts_with("Person ");
        let (keep, gone) = if numbered(&ps[a]) && !numbered(&ps[b]) { (b, a) } else { (a, b) };
        let keep_id = ps[keep].get("id").and_then(Value::as_i64).unwrap_or(0);
        let gone_id = ps[gone].get("id").and_then(Value::as_i64).unwrap_or(0);
        for m in merge_into(data, keep_id, gone_id) {
            merged.push((m, gone_id, keep_id));
        }
        for g in given.iter_mut() {
            if *g == gone_id {
                *g = keep_id;
            }
        }
    }
    Ok((given, merged))
}

/// Person `gone`'s faces given to person `keep`, `gone` off the list. Gives the files
/// `gone` was seen in, whose faces are to be rewritten (`Finder::rewrite`); none if
/// either is not there.
pub fn merge_into(data: &mut Value, keep: i64, gone: i64) -> Vec<String> {
    let ps = people_of(data);
    let at = |ps: &[Value], id: i64| ps.iter().position(|p| p.get("id").and_then(Value::as_i64) == Some(id));
    let (Some(a), Some(b)) = (at(ps, keep), at(ps, gone)) else { return Vec::new() };
    if a == b {
        return Vec::new();
    }
    let b_val = ps[b].clone();
    let n = |p: &Value| p.get("n").and_then(Value::as_f64).unwrap_or(1.0) as f32;
    let cent = |p: &Value| floats(p.get("centroid").and_then(Value::as_str).unwrap_or("")).unwrap_or_default();
    let (ca, cb) = (cent(&ps[a]), cent(&b_val));
    let (na, nb) = (n(&ps[a]), n(&b_val));
    let mut c: Vec<f32> = (0..DIM).map(|k| ca.get(k).copied().unwrap_or(0.0) * na + cb.get(k).copied().unwrap_or(0.0) * nb).collect();
    unit(&mut c);
    let gone_media: Vec<String> = b_val.get("media").and_then(Value::as_array).map(|m| m.iter().filter_map(|x| x.as_str().map(String::from)).collect()).unwrap_or_default();
    let p = &mut ps[a];
    p["centroid"] = json!(packed(&c));
    p["n"] = json!((na + nb) as i64);
    if p.get("face").is_none_or(Value::is_null) {
        p["face"] = b_val.get("face").cloned().unwrap_or(Value::Null);
    }
    let mut media: BTreeSet<String> = p.get("media").and_then(Value::as_array).map(|m| m.iter().filter_map(|x| x.as_str().map(String::from)).collect()).unwrap_or_default();
    media.extend(gone_media.iter().cloned());
    p["media"] = json!(media);
    ps.remove(b);
    gone_media
}

/// A person named (SetPerson). False if there is no such person.
pub fn rename(data: &mut Value, id: i64, name: &str) -> bool {
    let name = name.trim();
    match people_of(data).iter_mut().find(|p| p.get("id").and_then(Value::as_i64) == Some(id)) {
        Some(p) => {
            if !name.is_empty() {
                p["name"] = json!(name);
            }
            true
        }
        None => false,
    }
}

/// Bytes kept as base64 in a faces file (a small picture).
pub fn bytes_of(b64: &str) -> Result<Vec<u8>> {
    unbase64(b64)
}

const B64: &[u8; 64] = b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";

fn unbase64(s: &str) -> Result<Vec<u8>> {
    let mut out = Vec::with_capacity(s.len() / 4 * 3);
    let (mut acc, mut bits) = (0u32, 0u32);
    for c in s.bytes() {
        let v = match c {
            b'A'..=b'Z' => c - b'A',
            b'a'..=b'z' => c - b'a' + 26,
            b'0'..=b'9' => c - b'0' + 52,
            b'+' => 62,
            b'/' => 63,
            b'=' | b'\n' | b'\r' => continue,
            _ => bail!(tx!("not base64")),
        };
        acc = (acc << 6) | v as u32;
        bits += 6;
        if bits >= 8 {
            bits -= 8;
            out.push((acc >> bits) as u8);
            acc &= (1 << bits) - 1;
        }
    }
    Ok(out)
}

fn base64(bytes: &[u8]) -> String {
    let mut out = String::with_capacity(bytes.len().div_ceil(3) * 4);
    for chunk in bytes.chunks(3) {
        let b = [chunk[0], *chunk.get(1).unwrap_or(&0), *chunk.get(2).unwrap_or(&0)];
        let n = (b[0] as u32) << 16 | (b[1] as u32) << 8 | b[2] as u32;
        out.push(B64[(n >> 18) as usize & 63] as char);
        out.push(B64[(n >> 12) as usize & 63] as char);
        out.push(if chunk.len() > 1 { B64[(n >> 6) as usize & 63] as char } else { '=' });
        out.push(if chunk.len() > 2 { B64[n as usize & 63] as char } else { '=' });
    }
    out
}

/// Half-precision numbers (little-endian, base64), as the worker and the people keep them.
fn floats(b64: &str) -> Result<Vec<f32>> {
    let bytes = unbase64(b64)?;
    Ok(bytes.chunks_exact(2).map(|b| half_to_f32(u16::from_le_bytes([b[0], b[1]]))).collect())
}

fn packed(v: &[f32]) -> String {
    let bytes: Vec<u8> = v.iter().flat_map(|x| f32_to_half(*x).to_le_bytes()).collect();
    base64(&bytes)
}

fn half_to_f32(h: u16) -> f32 {
    let sign = if h & 0x8000 != 0 { -1.0f32 } else { 1.0 };
    let exp = (h >> 10) & 0x1f;
    let frac = (h & 0x3ff) as f32;
    match exp {
        0 => sign * frac * 2f32.powi(-24),
        31 => {
            if frac == 0.0 {
                sign * f32::INFINITY
            } else {
                f32::NAN
            }
        }
        e => sign * (1.0 + frac / 1024.0) * 2f32.powi(e as i32 - 15),
    }
}

/// The nearest half-precision number, ties to even (as numpy rounds).
fn f32_to_half(x: f32) -> u16 {
    let bits = x.to_bits();
    let sign = ((bits >> 16) & 0x8000) as u16;
    let exp = ((bits >> 23) & 0xff) as i32;
    let man = bits & 0x7f_ffff;
    if exp == 255 {
        return sign | 0x7c00 | if man != 0 { 0x200 } else { 0 };
    }
    let e = exp - 127 + 15;
    if e >= 31 {
        return sign | 0x7c00;
    }
    if e <= 0 {
        if e < -10 {
            return sign;
        }
        // Subnormal: the hidden bit put back, shifted down, rounded to even.
        let m = man | 0x80_0000;
        let shift = (14 - e) as u32;
        let half = m >> shift;
        let rest = m & ((1 << shift) - 1);
        let mid = 1 << (shift - 1);
        let up = rest > mid || (rest == mid && half & 1 == 1);
        return sign | (half + up as u32) as u16;
    }
    let half = ((e as u32) << 10) | (man >> 13);
    let rest = man & 0x1fff;
    let up = rest > 0x1000 || (rest == 0x1000 && half & 1 == 1);
    sign | (half + up as u32) as u16
}

#[cfg(test)]
mod tests {
    use super::*;

    fn face_file(vectors: &[Vec<f32>], crops: &[usize]) -> Value {
        let mut all = Vec::new();
        for v in vectors {
            let mut v = v.clone();
            v.resize(DIM, 0.0);
            unit(&mut v);
            all.extend(v);
        }
        let faces: Vec<Value> = (0..vectors.len()).map(|i| json!([i as f64 * 0.5, 0.4, 0.3, 0.2, 0.3, 0.95, i])).collect();
        let crops: serde_json::Map<String, Value> = crops.iter().map(|i| (i.to_string(), json!("anVzdCBhIGNyb3A="))).collect();
        json!({"faces": faces, "embeddings": packed(&all), "crops": crops})
    }

    #[test]
    fn half_precision_goes_round() {
        for x in [0.0f32, 1.0, -1.0, 0.5, 0.1, -0.33333, 1e-5, 6.1e-5, 65504.0, 3.0e-8] {
            let back = half_to_f32(f32_to_half(x));
            assert!((back - x).abs() <= x.abs() * 0.001 + 1e-7, "{x} came back {back}");
        }
        assert_eq!(f32_to_half(1.0), 0x3c00);
        assert_eq!(f32_to_half(-2.0), 0xc000);
        let v = vec![0.25f32, -0.5, 0.125];
        assert_eq!(floats(&packed(&v)).unwrap(), v);
        assert_eq!(base64(b"just a crop"), "anVzdCBhIGNyb3A=");
        assert_eq!(unbase64("anVzdCBhIGNyb3A=").unwrap(), b"just a crop");
    }

    #[test]
    fn faces_alike_are_one_person_and_others_are_new() {
        let mut data = no_people();
        // Two faces of one person (nearly the same direction) and one of another.
        let file = face_file(&[vec![1.0, 0.0, 0.0], vec![0.98, 0.2, 0.0], vec![0.0, 0.0, 1.0]], &[0, 2]);
        let (given, merged) = assign(&mut data, "lib#1", &file).unwrap();
        assert_eq!(given, vec![1, 1, 2], "the two alike are person 1, the third person 2");
        assert!(merged.is_empty());
        let ps = data["people"].as_array().unwrap();
        assert_eq!(ps.len(), 2);
        assert_eq!(ps[0]["n"], 2);
        assert_eq!(ps[0]["name"], "Person 1");
        assert_eq!(ps[0]["face"], json!({"media": "lib#1", "i": 0}), "the clearest face with a picture kept");
        assert_eq!(ps[0]["media"], json!(["lib#1"]));
        assert_eq!(data["next"], 3);
        assert_eq!(data["given"], json!(["lib#1"]));
        // Another file: the first person again, found as theirs.
        let file2 = face_file(&[vec![0.99, 0.1, 0.0]], &[0]);
        let (given, _) = assign(&mut data, "lib#2", &file2).unwrap();
        assert_eq!(given, vec![1]);
        assert_eq!(data["people"][0]["n"], 3);
        assert_eq!(data["people"][0]["media"], json!(["lib#1", "lib#2"]));
    }

    #[test]
    fn people_who_come_out_alike_are_made_one_a_name_kept_over_a_number() {
        let mut data = no_people();
        // Far enough apart to be two people as they are found (under SAME)...
        let file = face_file(&[vec![1.0, 0.0], vec![0.3, 0.954]], &[0, 1]);
        let (given, _) = assign(&mut data, "lib#1", &file).unwrap();
        assert_eq!(given, vec![1, 2]);
        assert!(rename(&mut data, 2, "Ana"));
        // ...then a file whose faces draw person 1's average toward Ana's (over MERGE).
        let near = vec![0.62, 0.785];
        let file2 = face_file(&[near.clone(), near.clone(), near.clone(), near], &[]);
        let (given, merged) = assign(&mut data, "lib#2", &file2).unwrap();
        let ps = data["people"].as_array().unwrap();
        assert_eq!(ps.len(), 1, "made one: {ps:?}");
        assert_eq!(ps[0]["name"], "Ana", "the name given wins over the number");
        assert!(given.iter().all(|g| *g == 2), "this file's faces are Ana's: {given:?}");
        assert!(merged.iter().any(|(m, gone, keep)| m == "lib#1" && *gone == 1 && *keep == 2), "the other file's faces are to be rewritten: {merged:?}");
        assert_eq!(ps[0]["n"], 6);
    }

    #[test]
    fn a_key_naming_a_folder_with_no_library_makes_none() {
        // A key's library part that isn't an id is a folder: one not there, and one with no
        // library in it, each looked up for its faces and its transcript. (A folder by its
        // full path: the working directory is the test process's, shared by every test.)
        let dir = std::env::temp_dir().join(format!("editbrain-no-library-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&dir);
        std::fs::create_dir_all(dir.join("empty")).unwrap();
        for lib in [dir.join("x"), dir.join("empty")] {
            let key = format!("{}#0", lib.display());
            assert!(path_of(&key).is_err(), "{key}: no library there");
            assert!(crate::word_fixes::locate(&key).is_none(), "{key}: no transcript");
        }
        assert!(!dir.join("x").exists(), "nothing made where there was nothing");
        assert_eq!(std::fs::read_dir(dir.join("empty")).unwrap().count(), 0, "nothing written in the empty folder");
        let _ = std::fs::remove_dir_all(&dir);
    }

    #[test]
    fn merging_by_hand_gives_the_files_to_rewrite() {
        let mut data = json!({"people": [
            {"id": 1, "name": "Person 1", "n": 2, "centroid": packed(&[1.0, 0.0]), "face": null, "media": ["a#1"]},
            {"id": 2, "name": "Person 2", "n": 1, "centroid": packed(&[0.0, 1.0]), "face": {"media": "a#2", "i": 0}, "media": ["a#2", "a#3"]},
        ], "next": 3, "voices": {"kept": true}});
        assert_eq!(merge_into(&mut data, 1, 2), vec!["a#2".to_string(), "a#3".to_string()]);
        let ps = data["people"].as_array().unwrap();
        assert_eq!(ps.len(), 1);
        assert_eq!(ps[0]["n"], 3);
        assert_eq!(ps[0]["face"], json!({"media": "a#2", "i": 0}), "the face of the one gone, where the one kept had none");
        assert_eq!(ps[0]["media"], json!(["a#1", "a#2", "a#3"]));
        assert_eq!(data["voices"], json!({"kept": true}), "what else is kept with the people is left alone");
        assert!(merge_into(&mut data, 1, 9).is_empty());
    }
}
