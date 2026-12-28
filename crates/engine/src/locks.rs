//! Locks: who is working in a project, and who holds each bin and sequence. A lock is a
//! small file saying the machine, the user, the engine's process, when it was taken, and a
//! heartbeat counted up every BEAT while it is held. They are kept in the project's folder,
//! `MyFilm Bins/Locks`: `open-<machine>-<process>.lock` for each engine with the project
//! open (anyone may open it), and `bin-<id>.lock` or `sequence-<id>.lock` for each bin and
//! sequence someone holds. Only the holder changes a bin or sequence; everyone else reads
//! it as they write it. Locking is always on; on one machine it is never seen.
//!
//! A lock is stale when the engine that holds it is gone: on this machine, its process
//! is not running; from another, its heartbeat has not changed for STALE as this
//! machine's own clock counts (so machines' clocks never need to agree). A stale lock on
//! this machine is taken over by itself; one from another machine is taken over only
//! when asked.

use text::tx;
use std::collections::HashMap;
use std::path::{Path, PathBuf};
use std::sync::Mutex;
use std::time::{Duration, Instant};

use anyhow::{Context, Result};
use serde::{Deserialize, Serialize};

/// Who holds a lock.
#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct Holder {
    pub machine_id: String,
    pub machine: String,
    pub user: String,
    pub pid: u32,
    /// When it was opened, unix seconds by the holder's clock (for people to read).
    pub since: i64,
    /// Counted up every BEAT while held.
    pub beat: u64,
}

impl Holder {
    /// "edit1 (Sam) since 14:02", for a person to read.
    pub fn said(&self) -> String {
        format!("{} ({}) since {}", self.machine, self.user, crate::about::date(self.since))
    }

    fn here(&self) -> bool {
        self.machine_id == crate::machine::this().id
    }

    pub fn ours(&self) -> bool {
        self.here() && self.pid == std::process::id()
    }
}

/// How often a held lock's heartbeat counts up.
pub fn beat_every() -> Duration {
    Duration::from_secs_f64(env_secs("EDITBRAIN_LOCK_BEAT_S", 30.0))
}

/// How long a heartbeat stays the same before its lock is stale.
pub fn stale_after() -> Duration {
    Duration::from_secs_f64(env_secs("EDITBRAIN_LOCK_STALE_S", 120.0))
}

/// A minute, as idle release and asks count them (shorter for the checks).
pub fn minute() -> Duration {
    Duration::from_secs_f64(env_secs("EDITBRAIN_IDLE_MINUTE_S", 60.0))
}

fn env_secs(name: &str, default: f64) -> f64 {
    std::env::var(name).ok().and_then(|v| v.parse().ok()).filter(|s: &f64| *s > 0.0).unwrap_or(default)
}

/// The lock beside a project file left by an engine before bins had locks of their own:
/// removed with the project.
pub fn file(project: &Path) -> PathBuf {
    let mut name = project.as_os_str().to_owned();
    name.push(".lock");
    PathBuf::from(name)
}

/// The folder of a project's locks.
pub fn dir(project: &Path) -> PathBuf {
    project::store::folder(project).join("Locks")
}

/// The lock saying this engine has `project` open.
pub fn here(project: &Path) -> PathBuf {
    let me = crate::machine::this();
    dir(project).join(format!("open-{}-{}.lock", me.id.get(..12).unwrap_or(&me.id), std::process::id()))
}

/// The lock on a bin or sequence.
pub fn unit(project: &Path, u: timeline::units::Unit) -> PathBuf {
    use timeline::units::Unit;
    dir(project).join(match u {
        Unit::Bin(id) => format!("bin-{id:x}.lock"),
        Unit::Sequence(id) => format!("sequence-{id:x}.lock"),
        Unit::Project => "project.lock".into(),
    })
}

/// Which bin or sequence a lock file in `dir` is on (None: an engine's open lock).
pub fn unit_named(lock: &Path) -> Option<timeline::units::Unit> {
    use timeline::units::Unit;
    let stem = lock.file_stem()?.to_str()?;
    let (kind, hex) = stem.split_once('-')?;
    let id = u64::from_str_radix(hex, 16).ok()?;
    match kind {
        "bin" => Some(Unit::Bin(id)),
        "sequence" => Some(Unit::Sequence(id)),
        _ => None,
    }
}

/// The lock in file `lock`, if it can be read.
pub fn read(lock: &Path) -> Option<Holder> {
    serde_json::from_str(&std::fs::read_to_string(lock).ok()?).ok()
}

fn write(lock: &Path, h: &Holder) -> Result<()> {
    if let Some(d) = lock.parent() {
        std::fs::create_dir_all(d).with_context(|| tx!("making {folder}", folder = d.display()))?;
    }
    let to = lock.to_path_buf();
    let tmp = to.with_file_name(format!(".{}.part", to.file_name().map(|n| n.to_string_lossy().into_owned()).unwrap_or_default()));
    std::fs::write(&tmp, serde_json::to_string_pretty(h)?).with_context(|| tx!("writing {tmp}", tmp = tmp.display()))?;
    std::fs::rename(&tmp, &to).with_context(|| tx!("writing {to}", to = to.display()))?;
    Ok(())
}

fn alive(pid: u32) -> bool {
    platform::process::alive(pid)
}

/// Each lock seen held by another machine: its heartbeat, and when this machine first saw
/// it at that count.
static SEEN: Mutex<Option<HashMap<PathBuf, (u64, Instant)>>> = Mutex::new(None);

/// What is known of the lock on `project` now, looked at again.
#[derive(Clone, Debug, PartialEq, Eq)]
pub enum State {
    /// No lock, or one left by an engine on this machine that has stopped.
    Free,
    /// This engine's own.
    Ours,
    /// Someone else's; `stale` once its engine is known to be gone.
    Held { holder: Holder, stale: bool },
}

/// The lock in file `lock` as it is now. Each call notes its heartbeat, so a lock from
/// another machine turns stale once STALE has passed with no change.
pub fn state(lock: &Path) -> State {
    let Some(h) = read(lock) else { return State::Free };
    if h.ours() {
        return State::Ours;
    }
    if h.here() {
        return if alive(h.pid) { State::Held { holder: h, stale: false } } else { State::Free };
    }
    let mut g = SEEN.lock().unwrap();
    let seen = g.get_or_insert_with(HashMap::new);
    let e = seen.entry(lock.to_path_buf()).or_insert((h.beat, Instant::now()));
    if e.0 != h.beat {
        *e = (h.beat, Instant::now());
    }
    let stale = e.1.elapsed() >= stale_after();
    State::Held { holder: h, stale }
}

/// Take the lock in file `lock` for this engine: refused, naming the holder ("open on
/// edit1 (Sam) since 14:02"), while someone else holds it, unless `take_over` and their
/// lock is stale. Returns the lock taken over, if one was.
pub fn take(lock: &Path, take_over: bool) -> Result<Option<Holder>> {
    let over = match state(lock) {
        State::Ours => return Ok(None),
        State::Free => read(lock),
        State::Held { holder, stale } if take_over && stale => Some(holder),
        State::Held { holder, stale } => {
            return Err(crate::editing::Refused(format!(
                "open on {}{}",
                holder.said(),
                if stale { ": its engine seems to have stopped; take it over to edit" } else { "" }
            ))
            .into());
        }
    };
    let me = crate::machine::this();
    let now = std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).map_or(0, |d| d.as_secs() as i64);
    let h = Holder { machine_id: me.id, machine: me.name, user: me.user, pid: std::process::id(), since: now, beat: 0 };
    write(lock, &h)?;
    // Read back: another taking it at the same moment may have written last.
    match read(lock) {
        Some(got) if got == h => {}
        Some(got) => return Err(crate::editing::Refused(format!("open on {}", got.said())).into()),
        None => anyhow::bail!(tx!("the lock {lock} could not be read back", lock = lock.display())),
    }
    SEEN.lock().unwrap().get_or_insert_with(HashMap::new).remove(lock);
    Ok(over)
}

/// Count this engine's lock in `lock` up one beat (re-made if it went missing).
pub fn beat(lock: &Path) -> Result<()> {
    match read(lock) {
        Some(mut h) if h.ours() => {
            h.beat += 1;
            write(lock, &h)
        }
        Some(h) => anyhow::bail!(tx!("{lock} was taken over by {holder}", lock = lock.display(), holder = h.said())),
        None => take(lock, false).map(|_| ()),
    }
}

/// The lock the beater's thread is counting up right now: a release of that one waits for
/// it, so a lock let go of is never written again after it.
static BEATING: (Mutex<Option<PathBuf>>, std::sync::Condvar) = (Mutex::new(None), std::sync::Condvar::new());

/// Free this engine's lock in `lock`, if it holds it.
pub fn release(lock: &Path) {
    {
        let mut now = BEATING.0.lock().unwrap();
        while now.as_deref() == Some(lock) {
            now = BEATING.1.wait(now).unwrap();
        }
    }
    if read(lock).is_some_and(|h| h.ours()) {
        let _ = std::fs::remove_file(lock);
    }
}

/// Free a stale lock someone else left: refused while its engine may still be running.
pub fn free(lock: &Path) -> Result<()> {
    match state(lock) {
        State::Free => {
            let _ = std::fs::remove_file(lock);
            Ok(())
        }
        State::Ours => anyhow::bail!(tx!("this engine holds it: close it instead")),
        State::Held { holder, stale: true } => {
            std::fs::remove_file(lock).with_context(|| tx!("freeing {machine}'s lock", machine = holder.machine))?;
            Ok(())
        }
        State::Held { holder, stale: false } => Err(crate::editing::Refused(format!(
            "held on {}, its engine still running (it is stale after {} s with no heartbeat)",
            holder.said(),
            stale_after().as_secs()
        ))
        .into()),
    }
}

/// Every lock in a project's folder as it is now: each engine with it open (unit None),
/// and each bin and sequence held, by whom. A stopped engine on this machine is left out,
/// and its file removed.
pub fn all(project: &Path) -> Vec<(Option<timeline::units::Unit>, PathBuf, State)> {
    let Ok(rd) = std::fs::read_dir(dir(project)) else { return Vec::new() };
    let mut out = Vec::new();
    for p in rd.filter_map(|e| e.ok()).map(|e| e.path()).filter(|p| p.extension().is_some_and(|x| x == "lock")) {
        match state(&p) {
            State::Free => {
                // A stopped engine's here: gone with it.
                if read(&p).is_some_and(|h| h.here()) {
                    let _ = std::fs::remove_file(&p);
                }
            }
            st => out.push((unit_named(&p), p, st)),
        }
    }
    out.sort_by(|a, b| a.1.cmp(&b.1));
    out
}

/// `all`, for the project's own locks alone (who has it open, not its bins and sequences):
/// a bin's lock file isn't read. GetProjects read every one, 405 over SMB for a feature project,
/// to say who had each project open.
pub fn project_locks(project: &Path) -> Vec<(PathBuf, State)> {
    let Ok(rd) = std::fs::read_dir(dir(project)) else { return Vec::new() };
    let mut out = Vec::new();
    for p in rd.filter_map(|e| e.ok()).map(|e| e.path()).filter(|p| p.extension().is_some_and(|x| x == "lock") && unit_named(p).is_none()) {
        match state(&p) {
            State::Free => {
                if read(&p).is_some_and(|h| h.here()) {
                    let _ = std::fs::remove_file(&p);
                }
            }
            st => out.push((p, st)),
        }
    }
    out.sort_by(|a, b| a.0.cmp(&b.0));
    out
}

/// Free every lock an engine left in a project (its open lock and each bin and sequence it
/// held), once it is stale: the People list's Free … locks.
pub fn free_engine(project: &Path, machine_id: &str, pid: u32) -> Result<usize> {
    let mine: Vec<PathBuf> = all(project)
        .into_iter()
        .filter(|(_, _, st)| matches!(st, State::Held { holder, .. } if holder.machine_id == machine_id && holder.pid == pid))
        .map(|(_, p, _)| p)
        .collect();
    for p in &mine {
        free(p)?;
    }
    Ok(mine.len())
}

/// What this engine holds in its open project: shared with the project's guard, which
/// takes each bin and sequence an edit changes.
#[derive(Default)]
pub struct Holding {
    pub project: Option<PathBuf>,
    pub units: std::collections::BTreeSet<Unit>,
    /// What is held changed since Status last looked.
    pub changed: bool,
}

pub type Shared = std::sync::Arc<Mutex<Holding>>;

use timeline::units::Unit;

/// A bin's or sequence's name in the project, for a person to read.
pub fn name_of(p: &timeline::Project, u: Unit) -> String {
    match u {
        Unit::Bin(id) => match p.objects.get(&id).and_then(|o| o.props.get("editbrain.name")) {
            Some(timeline::Value::Text(t)) => t.clone(),
            _ => "a bin".into(),
        },
        Unit::Sequence(id) => p.sequences.get(&id).map_or_else(|| "a sequence".into(), |s| s.name.clone()),
        Unit::Project => "the project".into(),
    }
}

/// The guard for a project open here: every bin and sequence an edit changes is taken
/// for this engine if nobody holds it; one someone else holds refuses the edit.
pub fn guard(shared: Shared) -> project::Guard {
    Box::new(move |p, changes, units| {
        let mut h = shared.lock().unwrap();
        let Some(path) = h.project.clone() else { return Ok(()) };
        // A bin renamed, recolored, moved or deleted (the bins tree's): not while someone
        // else holds it.
        for c in changes {
            let bin = match c {
                timeline::Change::SetProp { target, key, .. } if key != "editbrain.contents" => *target,
                timeline::Change::RemoveObject(o) if o.kind == "editbrain.bin" => o.id,
                _ => continue,
            };
            let u = Unit::Bin(bin);
            if h.units.contains(&u) || !(p.objects.get(&bin).is_some_and(|o| o.kind == "editbrain.bin") || matches!(c, timeline::Change::RemoveObject(_))) {
                continue;
            }
            if let State::Held { holder, .. } = state(&unit(&path, u)) {
                // Its name as it was, not as this change would make it.
                let renamed = matches!(c, timeline::Change::SetProp { key, .. } if key == "editbrain.name");
                return Err(format!("{} is open on {}", if renamed { "that bin".into() } else { name_of(p, u) }, holder.said()));
            }
        }
        for &u in units {
            if u == Unit::Project || h.units.contains(&u) {
                continue;
            }
            match take(&unit(&path, u), false) {
                Ok(_) => {
                    h.units.insert(u);
                    h.changed = true;
                }
                Err(e) => return Err(format!("{} is {e}", name_of(p, u))),
            }
        }
        Ok(())
    })
}

/// Hold `u` for this engine (Hold).
pub fn hold(shared: &Shared, u: Unit, take_over: bool) -> Result<Option<Holder>> {
    let mut h = shared.lock().unwrap();
    let path = h.project.clone().ok_or_else(|| anyhow::anyhow!(tx!("no project is open")))?;
    let over = take(&unit(&path, u), take_over)?;
    h.units.insert(u);
    h.changed = true;
    Ok(over)
}

/// Let go of `u`, if this engine holds it (LetGo).
pub fn let_go(shared: &Shared, u: Unit) {
    let mut h = shared.lock().unwrap();
    if let Some(path) = h.project.clone() {
        release(&unit(&path, u));
    }
    h.changed |= h.units.remove(&u);
}

/// Let go of everything held, and say this engine no longer has the project open.
pub fn leave(shared: &Shared) {
    let mut h = shared.lock().unwrap();
    if let Some(path) = h.project.take() {
        for u in std::mem::take(&mut h.units) {
            release(&unit(&path, u));
        }
        release(&here(&path));
        for (a, f) in asks(&path) {
            if a.asker.ours() {
                let _ = std::fs::remove_file(f);
            }
        }
    }
    h.units.clear();
}

/// Let go of everything held (idle release): the project stays open.
pub fn let_go_all(shared: &Shared) -> usize {
    let mut h = shared.lock().unwrap();
    let Some(path) = h.project.clone() else { return 0 };
    let n = h.units.len();
    for u in std::mem::take(&mut h.units) {
        release(&unit(&path, u));
    }
    n
}

/// Someone asking for a bin or sequence (AskFor): a file beside the locks,
/// `ask-<id>-<machine>-<process>.json`.
#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct Asking {
    pub id: u64,
    pub asker: Holder,
    /// "" waiting, "kept", or "given".
    #[serde(default)]
    pub answer: String,
}

fn ask_file(project: &Path, id: u64, machine_id: &str, pid: u32) -> PathBuf {
    dir(project).join(format!("ask-{id:x}-{}-{pid}.json", machine_id.get(..12).unwrap_or(machine_id)))
}

/// Every ask in a project, with its file.
pub fn asks(project: &Path) -> Vec<(Asking, PathBuf)> {
    let Ok(rd) = std::fs::read_dir(dir(project)) else { return Vec::new() };
    let mut out: Vec<(Asking, PathBuf)> = rd
        .filter_map(|e| e.ok())
        .map(|e| e.path())
        .filter(|p| p.extension().is_some_and(|x| x == "json") && p.file_name().is_some_and(|n| n.to_string_lossy().starts_with("ask-")))
        .filter_map(|p| Some((serde_json::from_str(&std::fs::read_to_string(&p).ok()?).ok()?, p)))
        .collect();
    out.sort_by(|a, b| a.1.cmp(&b.1));
    out
}

/// Ask for `id` as this engine.
pub fn ask(project: &Path, id: u64) -> Result<()> {
    let me = crate::machine::this();
    let now = std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).map_or(0, |d| d.as_secs() as i64);
    let a = Asking { id, asker: Holder { machine_id: me.id.clone(), machine: me.name, user: me.user, pid: std::process::id(), since: now, beat: 0 }, answer: String::new() };
    write_ask(&ask_file(project, id, &me.id, std::process::id()), &a)
}

pub fn write_ask(f: &Path, a: &Asking) -> Result<()> {
    if let Some(d) = f.parent() {
        std::fs::create_dir_all(d)?;
    }
    let tmp = f.with_file_name(format!(".{}.part", f.file_name().map(|n| n.to_string_lossy().into_owned()).unwrap_or_default()));
    std::fs::write(&tmp, serde_json::to_string_pretty(a)?)?;
    std::fs::rename(&tmp, f)?;
    Ok(())
}

/// This engine's own asks for `id` taken away.
pub fn forget_ask(project: &Path, id: u64) {
    let me = crate::machine::this();
    let _ = std::fs::remove_file(ask_file(project, id, &me.id, std::process::id()));
}

/// The file of someone's ask for `id`.
pub fn ask_of(project: &Path, id: u64, machine_id: &str, pid: u32) -> PathBuf {
    ask_file(project, id, machine_id, pid)
}

/// What a project's lock folder says: each lock (its unit, file, state, and its holder when
/// it is this engine's own) and each ask.
#[derive(Clone, Debug, Default)]
pub struct Scan {
    /// When its reading began.
    pub at: Option<Instant>,
    pub all: Vec<(Option<timeline::units::Unit>, PathBuf, State, Option<Holder>)>,
    pub asks: Vec<(Asking, PathBuf)>,
}

/// The lock folder read now (on the caller's thread).
pub fn scan(project: &Path) -> Scan {
    let at = Instant::now();
    let all = all(project)
        .into_iter()
        .map(|(u, f, s)| {
            let own = if s == State::Ours { read(&f) } else { None };
            (u, f, s, own)
        })
        .collect();
    Scan { at: Some(at), all, asks: asks(project) }
}

/// How often the scanner reads the lock folder.
const SCAN_EVERY: Duration = Duration::from_millis(500);

/// The heartbeats of what this engine holds, on a thread of their own: each is a small
/// file written whole, and over SMB the control loop was held a third of a second to over
/// a second every beat with a few hundred bins and sequences held. Stopped when dropped.
pub struct Beater {
    turned: std::sync::Arc<Mutex<Instant>>,
    stop: std::sync::Arc<std::sync::atomic::AtomicBool>,
}

impl Beater {
    pub fn start(shared: Shared) -> Beater {
        let turned = std::sync::Arc::new(Mutex::new(Instant::now()));
        let stop = std::sync::Arc::new(std::sync::atomic::AtomicBool::new(false));
        let (t, st) = (turned.clone(), stop.clone());
        let _ = std::thread::Builder::new().name("lock beats".into()).spawn(move || {
            let mut last = Instant::now();
            while !st.load(std::sync::atomic::Ordering::Relaxed) {
                std::thread::sleep((beat_every() / 4).min(Duration::from_millis(250)));
                if last.elapsed() < beat_every() {
                    continue;
                }
                last = Instant::now();
                // A control loop that no longer turns answers no one: its locks are left
                // to go stale, for someone else to take over.
                if t.lock().unwrap().elapsed() > stale_after() / 2 {
                    continue;
                }
                let (path, units) = {
                    let h = shared.lock().unwrap();
                    match h.project.clone() {
                        Some(p) => (p, h.units.iter().copied().collect::<Vec<Unit>>()),
                        None => continue,
                    }
                };
                beat_held(&shared, &path, None);
                for u in units {
                    beat_held(&shared, &path, Some(u));
                }
            }
        });
        Beater { turned, stop }
    }

    /// The control loop says it turns.
    pub fn turned(&self) {
        *self.turned.lock().unwrap() = Instant::now();
    }
}

impl Drop for Beater {
    fn drop(&mut self) {
        self.stop.store(true, std::sync::atomic::Ordering::Relaxed);
    }
}

/// One beat of the project's own lock (`u` None) or of a bin's or sequence's, if it is
/// still held when its turn comes.
fn beat_held(shared: &Shared, path: &Path, u: Option<Unit>) {
    let f = u.map_or_else(|| here(path), |u| unit(path, u));
    {
        let h = shared.lock().unwrap();
        if h.project.as_deref() != Some(path) || u.is_some_and(|u| !h.units.contains(&u)) {
            return;
        }
        *BEATING.0.lock().unwrap() = Some(f.clone());
    }
    let beaten = beat(&f);
    *BEATING.0.lock().unwrap() = None;
    BEATING.1.notify_all();
    if let Err(e) = beaten {
        eprintln!("lock: {e:#}");
        // Taken over by someone else (this engine looked stopped to them, a long stall
        // say): no longer held here, so the next edit of it is refused naming them,
        // rather than made over theirs.
        if let Some(u) = u {
            let mut h = shared.lock().unwrap();
            if h.project.as_deref() == Some(path) && h.units.contains(&u) && matches!(state(&f), State::Held { .. }) {
                h.changed |= h.units.remove(&u);
            }
        }
    }
}

/// The lock folder of a project read on a thread of its own, over and over, the latest
/// read kept: the control loop read every lock file itself every half second, and on a
/// NAS (405 locks of a feature project over SMB) that held it 0.3 to 0.7 s each time, 1,410 times
/// in one session, every click waiting behind it. Stopped when dropped.
pub struct Scanner {
    path: PathBuf,
    latest: std::sync::Arc<Mutex<Option<Scan>>>,
    stop: std::sync::Arc<std::sync::atomic::AtomicBool>,
}

impl Scanner {
    pub fn start(project: &Path) -> Scanner {
        let path = project.to_path_buf();
        let latest = std::sync::Arc::new(Mutex::new(None));
        let stop = std::sync::Arc::new(std::sync::atomic::AtomicBool::new(false));
        let (p, l, st) = (path.clone(), latest.clone(), stop.clone());
        let _ = std::thread::Builder::new().name("lock scan".into()).spawn(move || {
            while !st.load(std::sync::atomic::Ordering::Relaxed) {
                let got = scan(&p);
                *l.lock().unwrap() = Some(got);
                std::thread::sleep(SCAN_EVERY);
            }
        });
        Scanner { path, latest, stop }
    }

    pub fn path(&self) -> &Path {
        &self.path
    }

    /// The latest read, if one has been made.
    pub fn latest(&self) -> Option<Scan> {
        self.latest.lock().unwrap().clone()
    }
}

/// The open project's files looked at for what someone else wrote, on a thread of its
/// own, the latest look kept for the control loop to follow: on shared storage a look is
/// a round trip for the project file, a listing of its folder of bins, and a copy of the
/// file when it changed, and made on the control loop twice a second it held every
/// command for as long as the share took (0.3 s at best with a feature project, seconds
/// while files were ingested onto the same share). Stopped when dropped.
pub struct Looks {
    path: PathBuf,
    latest: std::sync::Arc<Mutex<Option<anyhow::Result<project::Look>>>>,
    stop: std::sync::Arc<std::sync::atomic::AtomicBool>,
    rest: std::sync::Arc<std::sync::atomic::AtomicBool>,
}

impl Looks {
    pub fn start(looker: project::Looker, every: Duration) -> Looks {
        let path = looker.path().to_path_buf();
        let latest = std::sync::Arc::new(Mutex::new(None));
        let stop = std::sync::Arc::new(std::sync::atomic::AtomicBool::new(false));
        let rest = std::sync::Arc::new(std::sync::atomic::AtomicBool::new(false));
        let (l, st, r) = (latest.clone(), stop.clone(), rest.clone());
        let _ = std::thread::Builder::new().name("project look".into()).spawn(move || {
            use std::sync::atomic::Ordering::Relaxed;
            while !st.load(Relaxed) {
                if !r.load(Relaxed) {
                    let got = looker.look().map_err(anyhow::Error::from);
                    if !st.load(Relaxed) {
                        *l.lock().unwrap() = Some(got);
                    }
                }
                std::thread::sleep(every);
            }
        });
        Looks { path, latest, stop, rest }
    }

    pub fn path(&self) -> &Path {
        &self.path
    }

    /// No looks for now (the picture moves: nothing is read back until it stops), or
    /// again; a look made before is let go of.
    pub fn rest(&self, rest: bool) {
        if rest && !self.rest.swap(true, std::sync::atomic::Ordering::Relaxed) {
            *self.latest.lock().unwrap() = None;
        } else if !rest {
            self.rest.store(false, std::sync::atomic::Ordering::Relaxed);
        }
    }

    /// The latest look not yet taken.
    pub fn take(&self) -> Option<anyhow::Result<project::Look>> {
        self.latest.lock().unwrap().take()
    }
}

impl Drop for Looks {
    fn drop(&mut self) {
        self.stop.store(true, std::sync::atomic::Ordering::Relaxed);
    }
}

impl Drop for Scanner {
    fn drop(&mut self) {
        self.stop.store(true, std::sync::atomic::Ordering::Relaxed);
    }
}
