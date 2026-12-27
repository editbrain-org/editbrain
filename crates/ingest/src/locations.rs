//! Where media lives, without absolute paths. A catalog keeps each file's path in one of
//! three forms:
//!
//! - inside the library (what ingest wrote there): relative, `media/00003_phone.mov`;
//! - inside a media location (linked where it lies): `@name/rest`, the location's
//!   folder looked up on this machine;
//! - anywhere else: absolute, as it was, until a location covers it.
//!
//! Media locations are named folders, one set per machine (the engine's settings), so
//! the same library opens on another machine whose locations point at its own copies,
//! and moving media to another drive means changing one location. A location remembers
//! the folders it was in before, so a path kept whole from before (an older catalog)
//! that lay in one of them is taken as inside the location now.

use text::tx;
use std::collections::{BTreeMap, BTreeSet, HashMap, HashSet};
use std::path::{Path, PathBuf};
use std::sync::{Condvar, Mutex, RwLock};
use std::time::{Duration, Instant};

/// This machine's media locations, by name, and the folders they were in before.
#[derive(Clone, Debug, Default, PartialEq)]
pub struct Locations {
    pub at: BTreeMap<String, PathBuf>,
    pub formerly: Vec<(String, PathBuf)>,
    /// Locations only read from: media someone else keeps (another program's, an
    /// archive's), which the engine plays where it lies and never writes beside.
    pub read_only: BTreeSet<String>,
    /// Locations made for media used where it lies (`adopt`): never where ingest puts
    /// media, since the folder is someone's own; otherwise written to like any folder
    /// (a project or a render beside the footage) unless read-only too.
    pub linked: BTreeSet<String>,
}

static LOCATIONS: RwLock<Option<Locations>> = RwLock::new(None);

/// Set this machine's media locations (the engine, from its settings).
pub fn set(locations: Locations) {
    UNKNOWN.lock().unwrap().clear();
    WANTED.lock().unwrap().clear();
    *LOCATIONS.write().unwrap() = Some(locations);
}

/// This machine's media locations. Until someone sets them (a tool run on its own), the
/// engine's saved ones.
pub fn all() -> Locations {
    if let Some(l) = &*LOCATIONS.read().unwrap() {
        return l.clone();
    }
    let l = from_engine_conf();
    *LOCATIONS.write().unwrap() = Some(l.clone());
    l
}

/// Where each location is now.
pub fn get() -> BTreeMap<String, PathBuf> {
    all().at
}

impl Locations {
    /// Move or make location `name`; the folder it was in is remembered.
    pub fn put(&mut self, name: &str, at: PathBuf) {
        if let Some(was) = self.at.insert(name.into(), at.clone())
            && was != at
            && !self.formerly.contains(&(name.into(), was.clone()))
        {
            self.formerly.push((name.into(), was));
        }
        self.formerly.retain(|(n, p)| !(n == name && *p == at));
    }

    /// Remove location `name` and what it remembers.
    pub fn remove(&mut self, name: &str) -> bool {
        self.formerly.retain(|(n, _)| n != name);
        self.read_only.remove(name);
        self.linked.remove(name);
        self.at.remove(name).is_some()
    }

    /// The settings lines: `location <name> = <path>`, `location_was <name> = <path>`,
    /// `location_read_only <name>`.
    pub fn to_text(&self) -> String {
        let mut t = String::new();
        for n in self.read_only.iter().filter(|n| self.at.contains_key(*n)) {
            t += &format!("location_read_only {n}\n");
        }
        for n in self.linked.iter().filter(|n| self.at.contains_key(*n)) {
            t += &format!("location_linked {n}\n");
        }
        for (n, p) in &self.at {
            t += &format!("location {n} = {}\n", p.display());
        }
        for (n, p) in &self.formerly {
            t += &format!("location_was {n} = {}\n", p.display());
        }
        t
    }
}

/// `location <name> = <path>`, `location_was <name> = <path>` and
/// `location_read_only <name>` lines of the engine's settings file.
pub fn parse(text: &str) -> Locations {
    let mut l = Locations::default();
    for line in text.lines().map(str::trim) {
        if let Some(n) = line.strip_prefix("location_read_only ") {
            if valid_name(n.trim()) {
                l.read_only.insert(n.trim().to_string());
            }
            continue;
        }
        if let Some(n) = line.strip_prefix("location_linked ") {
            if valid_name(n.trim()) {
                l.linked.insert(n.trim().to_string());
            }
            continue;
        }
        let (was, rest) = match (line.strip_prefix("location "), line.strip_prefix("location_was ")) {
            (Some(r), _) => (false, r),
            (_, Some(r)) => (true, r),
            _ => continue,
        };
        let Some((n, p)) = rest.split_once('=') else { continue };
        let (n, p) = (n.trim().to_string(), PathBuf::from(p.trim()));
        if !valid_name(&n) || !p.is_absolute() {
            continue;
        }
        if was {
            l.formerly.push((n, p));
        } else {
            l.at.insert(n, p);
        }
    }
    l
}

/// Locations catalogs name that this machine has not, and could not find by itself:
/// not looked for again until the locations change.
static UNKNOWN: Mutex<BTreeSet<String>> = Mutex::new(BTreeSet::new());
/// Those of them a file being opened was in (`wanted`): what the person is asked about.
static WANTED: Mutex<BTreeSet<String>> = Mutex::new(BTreeSet::new());

/// The unknown locations media that was asked for is in: the person is asked where
/// each is, once. A library only listed, none of its media opened, asks nothing.
pub fn unknown() -> Vec<String> {
    WANTED.lock().unwrap().iter().cloned().collect()
}

/// A file kept as `kept` is being opened (to play, to draw): if its location is one
/// this machine does not know, it is one to ask about.
pub fn wanted(kept: &str) {
    if let Some(rest) = kept.strip_prefix('@') {
        let name = rest.split_once('/').map_or(rest, |(n, _)| n);
        if UNKNOWN.lock().unwrap().contains(name) {
            WANTED.lock().unwrap().insert(name.to_string());
        }
    }
}

/// Nothing is asked about any more: another project is open.
pub fn forget_wanted() {
    WANTED.lock().unwrap().clear();
}

/// A location another machine named, found on this one without asking: a drive or
/// share mounted under that name, or a folder of that name beside one of this
/// machine's locations (shares of one server mounted side by side), holding the file
/// `rest` asked for. It is made a read-only location here. Else the name is kept as
/// unknown, and not looked for again until the locations change.
fn known_by_name(name: &str, rest: &str) -> Option<PathBuf> {
    if !ADOPTING.load(std::sync::atomic::Ordering::Relaxed) || !valid_name(name) || UNKNOWN.lock().unwrap().contains(name) {
        return None;
    }
    let beside: Vec<PathBuf> = get().values().filter_map(|p| p.parent().map(|d| d.join(name))).collect();
    let found = mounts().into_iter().map(|(m, _)| m).filter(|m| m.file_name().is_some_and(|n| n == name)).chain(beside).find(|root| root.join(rest).is_file());
    let Some(root) = found else {
        UNKNOWN.lock().unwrap().insert(name.to_string());
        return None;
    };
    let mut guard = LOCATIONS.write().unwrap();
    let l = guard.get_or_insert_with(from_engine_conf);
    // Read-only where it is a share, as on the machine that named it.
    let read_only = mounts().iter().filter(|(m, _)| platform::paths::starts_with(&root, m)).max_by_key(|(m, _)| m.components().count()).is_some_and(|(_, network)| *network);
    l.at.insert(name.to_string(), root.clone());
    l.linked.insert(name.to_string());
    if read_only {
        l.read_only.insert(name.to_string());
    }
    ADOPTED.lock().unwrap().push(Adopted { name: name.to_string(), at: root.clone(), read_only });
    Some(root)
}

static ADOPTING: std::sync::atomic::AtomicBool = std::sync::atomic::AtomicBool::new(false);
/// Locations made by `adopt`, for the engine to keep in its settings.
static ADOPTED: Mutex<Vec<Adopted>> = Mutex::new(Vec::new());

/// A location `adopt` made: never where ingest puts media; read-only when it is a
/// network share.
#[derive(Clone, Debug, PartialEq)]
pub struct Adopted {
    pub name: String,
    pub at: PathBuf,
    pub read_only: bool,
}
/// Folders asked to be ingested: what a location is made at for a file on this
/// machine's own drive.
static GIVEN: Mutex<Vec<PathBuf>> = Mutex::new(Vec::new());

/// Whether `store` makes a location for a file outside every one (the engine: yes; a
/// tool or a test reading catalogs by itself: no).
pub fn set_adopting(on: bool) {
    ADOPTING.store(on, std::sync::atomic::Ordering::Relaxed);
}

/// The locations `adopt` made since this was last asked.
pub fn take_adopted() -> Vec<Adopted> {
    std::mem::take(&mut *ADOPTED.lock().unwrap())
}

/// Folders (or files, for their folders) about to be ingested, where they lie.
pub fn given(paths: &[PathBuf]) {
    let mut g = GIVEN.lock().unwrap();
    for p in paths {
        let dir = if p.is_dir() { p.clone() } else { p.parent().map(Path::to_path_buf).unwrap_or_default() };
        if dir.is_absolute() && !g.contains(&dir) {
            g.push(dir);
        }
    }
    let over = g.len().saturating_sub(256);
    g.drain(..over);
}

/// Where the drive or share holding `path` is mounted, if it is one of its own: not
/// the system's drive, nor the one the home folder is on. A share mounted at
/// `/mnt/media3` is the whole of what another machine mounts somewhere else.
///
/// With it, whether it is a network share: media on one is someone else's to keep (a
/// production's server), so a location made there is read-only until told otherwise.
pub fn mount_of(path: &Path) -> Option<(PathBuf, bool)> {
    let mounts = mounts();
    let of = |p: &Path| mounts.iter().filter(|(m, _)| platform::paths::starts_with(p, m)).max_by_key(|(m, _)| m.components().count()).cloned();
    let at = of(path)?;
    let home = std::env::var_os("HOME").or_else(|| std::env::var_os("USERPROFILE")).map(PathBuf::from);
    let system = at.0.parent().is_none() || home.is_some_and(|h| of(&h).is_some_and(|m| m.0 == at.0));
    (!system).then_some(at)
}

/// Filesystems held in memory.
const MEMORY: [&str; 2] = ["tmpfs", "ramfs"];

/// Filesystems that are another machine's drive.
const NETWORK: [&str; 9] = ["cifs", "smb3", "smbfs", "nfs", "nfs4", "afpfs", "fuse.sshfs", "ceph", "9p"];

/// Every mount point: Linux's from the kernel, macOS's volumes; on Windows a path's own
/// drive or share is read from the path (`mount_of` then finds none here).
fn mounts() -> Vec<(PathBuf, bool)> {
    let mut out = Vec::new();
    if let Ok(text) = std::fs::read_to_string("/proc/self/mountinfo") {
        // Field 5 is the mount point, with spaces and such written as \040; the
        // filesystem's kind is the first word after " - ". A share mounted on demand
        // is listed twice (autofs, then the share): the last one said decides.
        for line in text.lines() {
            let Some(field) = line.split(' ').nth(4) else { continue };
            let kind = line.split_once(" - ").and_then(|(_, r)| r.split(' ').next()).unwrap_or("");
            let network = NETWORK.contains(&kind);
            let mut bytes = Vec::new();
            let b = field.as_bytes();
            let mut i = 0;
            while i < b.len() {
                if b[i] == b'\\' && i + 3 < b.len() && let Ok(v) = u8::from_str_radix(&field[i + 1..i + 4], 8) {
                    bytes.push(v);
                    i += 4;
                } else {
                    bytes.push(b[i]);
                    i += 1;
                }
            }
            let at = PathBuf::from(String::from_utf8_lossy(&bytes).into_owned());
            out.retain(|(m, _)| *m != at);
            // Held in memory, emptied at every start (/tmp on many systems): no drive
            // of its own, so no place for a location.
            if !MEMORY.contains(&kind) {
                out.push((at, network));
            }
        }
    } else if let Ok(rd) = std::fs::read_dir("/Volumes") {
        out.push((PathBuf::from("/"), false));
        // (macOS: a volume's kind is asked of the system, a share's being another machine's.)
        out.extend(rd.flatten().map(|e| (e.path(), cfg!(target_os = "macos") && platform::fs::on_network(&e.path()))));
    }
    out
}

/// A media location made to hold `file`, which lies outside every one: at its drive's
/// or share's mount if that is one of its own, else at the folder it was asked to be
/// ingested from (`given`), else its own folder. Named for the folder. Never where
/// ingest puts media, and read-only on a network share. The name it is in afterwards;
/// none if the file is not there to be looked at.
pub fn adopt(file: &Path) -> Option<String> {
    if let Some((name, _)) = within(file, false) {
        return Some(name);
    }
    if !file.exists() {
        return None;
    }
    // The folder asked from and the file are compared as they really are as well as as
    // given: one may be named through a symlink (macOS's /var and /tmp are /private's), and
    // the other not.
    let real = |p: &Path| platform::paths::canonical(p).unwrap_or_else(|_| p.to_path_buf());
    let file_real = real(file);
    let holds = |g: &PathBuf| platform::paths::starts_with(file, g) || platform::paths::starts_with(&file_real, &real(g));
    let (root, read_only) = mount_of(file)
        .or_else(|| GIVEN.lock().unwrap().iter().filter(|g| holds(g)).max_by_key(|g| g.components().count()).map(|g| (g.clone(), false)))
        .or_else(|| file.parent().map(|d| (d.to_path_buf(), false)))?;
    let mut guard = LOCATIONS.write().unwrap();
    let l = guard.get_or_insert_with(from_engine_conf);
    let base: String = root.file_name().map(|n| n.to_string_lossy().chars().map(|c| if c.is_ascii_alphanumeric() || "-_.".contains(c) { c } else { '_' }).collect()).unwrap_or_default();
    let base = if base.is_empty() { "media".to_string() } else { base };
    let name = (1..).map(|n| if n == 1 { base.clone() } else { format!("{base}_{n}") }).find(|n| !l.at.contains_key(n)).expect("a free name");
    l.at.insert(name.clone(), root.clone());
    l.linked.insert(name.clone());
    if read_only {
        l.read_only.insert(name.clone());
    }
    ADOPTED.lock().unwrap().push(Adopted { name: name.clone(), at: root, read_only });
    Some(name)
}

/// The read-only media location `path` is in or is, by name: nothing is written there.
/// The deepest location holding it decides, so a writable one inside a read-only one
/// stays writable.
pub fn read_only_holding(path: &Path) -> Option<String> {
    let l = all();
    l.at.iter()
        .filter(|(_, root)| platform::paths::starts_with(path, root))
        .max_by_key(|(_, root)| root.components().count())
        .filter(|(name, _)| l.read_only.contains(*name))
        .map(|(name, _)| name.clone())
}

/// Refuse to write at `path` if it is in a read-only media location.
pub fn ensure_writable(path: &Path) -> anyhow::Result<()> {
    match read_only_holding(path) {
        Some(name) => anyhow::bail!(tx!("{path} is in the media location {name}, which is read-only: nothing is written there", path = path.display())),
        None => Ok(()),
    }
}

/// A location name: letters, digits, `-`, `_` and `.`, so `@name/rest` parses one way.
pub fn valid_name(name: &str) -> bool {
    !name.is_empty() && name.chars().all(|c| c.is_ascii_alphanumeric() || "-_.".contains(c))
}

/// The engine's settings: in `$EDITBRAIN_CONFIG` if set (the checks' own), else
/// `$XDG_CONFIG_HOME/editbrain`, as the engine finds them.
fn from_engine_conf() -> Locations {
    let dir = std::env::var_os("EDITBRAIN_CONFIG").map(PathBuf::from).unwrap_or_else(|| {
        platform::paths::config_home().join("editbrain")
    });
    std::fs::read_to_string(dir.join("engine.conf")).map(|t| parse(&t)).unwrap_or_default()
}

/// A relative path as kept in a catalog, in the form every system reads: separated by `/`.
/// Linux's own form already; Windows' `\` turned round.
pub fn portable(p: &Path) -> String {
    let s = p.to_string_lossy();
    if cfg!(windows) { s.replace('\\', "/") } else { s.into_owned() }
}

/// Whether a path kept as text (a catalog's path or source) was written by Windows: a
/// drive's (`Z:\…`) or a share's (`\\host\share\…`) whole path, or, from before paths were
/// kept with `/` everywhere, one separated by `\` alone (`media\x.mov`, `@nas/Footage\x.mov`
/// after the location's name). Linux's own are never taken so, but for a file whose name
/// has a `\` in it at the very top of a location (`@name/a\b.mov`).
pub fn windows_written(kept: &str) -> bool {
    let b = kept.as_bytes();
    if b.len() >= 3 && b[0].is_ascii_alphabetic() && b[1] == b':' && (b[2] == b'\\' || b[2] == b'/') {
        return true;
    }
    if kept.starts_with(r"\\") {
        return true;
    }
    let rest = match kept.strip_prefix('@') {
        Some(r) => r.split_once('/').map_or("", |(_, rest)| rest),
        None => kept,
    };
    rest.contains('\\') && !rest.contains('/')
}

/// The file name a path kept as text ends in, written on either system.
pub fn kept_file_name(kept: &str) -> &str {
    if cfg!(windows) || windows_written(kept) { kept.rsplit(['/', '\\']).next().unwrap_or("") } else { kept.rsplit('/').next().unwrap_or("") }
}

/// A source's file name as the catalog has it: Path's own for this system's paths, the
/// last part of another system's (a Windows path read on Linux is otherwise one name).
pub fn source_name(source: &str) -> Option<std::ffi::OsString> {
    if !cfg!(windows) && windows_written(source) {
        let n = kept_file_name(source);
        return (!n.is_empty()).then(|| n.into());
    }
    Path::new(source).file_name().map(|n| n.to_os_string())
}

/// The form to keep `file` in, for the catalog of `library`: relative inside the
/// library, `@name/rest` inside a location (the deepest that holds it, now or in a
/// folder it was in before), else as given.
///
/// With `set_adopting` on (the engine), "as given" does not happen for a file that is
/// there: a location is made to hold it (`adopt`), so no catalog keeps one machine's
/// whole path.
pub fn store(file: &Path, library: &Path) -> String {
    if let Some(rest) = platform::paths::strip_prefix(file, library) {
        return portable(rest);
    }
    if within(file, true).is_none() && ADOPTING.load(std::sync::atomic::Ordering::Relaxed) {
        adopt(file);
    }
    let Some((name, rest)) = within(file, true) else { return file.to_string_lossy().into_owned() };
    // A file that was inside this library when it lay in a location's former folder.
    if let Some((lib_in, lib_rest)) = within(library, false)
        && lib_in == name
        && let Some(inside) = platform::paths::strip_prefix(&rest, &lib_rest)
    {
        return portable(inside);
    }
    format!("@{name}/{}", portable(&rest))
}

/// The location `file` is in, and its path inside: the deepest folder holding it, of
/// where locations are now and, with `former`, where they were.
fn within(file: &Path, former: bool) -> Option<(String, PathBuf)> {
    let l = all();
    let roots = l.at.into_iter().chain(if former { l.formerly } else { Vec::new() });
    roots
        .filter_map(|(name, root)| Some((root.components().count(), name, platform::paths::strip_prefix(file, &root)?.to_path_buf())))
        .max_by_key(|(depth, _, _)| *depth)
        .map(|(_, n, r)| (n, r))
}

/// Whether `file` is inside one of this machine's media locations (so its place is kept by
/// the location's name and moves with it).
pub fn in_location(file: &Path) -> bool {
    within(file, false).is_some()
}

/// Where a kept path is on this machine; None for a location this machine doesn't have.
pub fn resolve(kept: &str, library: &Path) -> Option<PathBuf> {
    // One Windows kept with `\`, read here: its parts, as this system separates them.
    let turned;
    let kept = if !cfg!(windows) && windows_written(kept) && !kept.starts_with(r"\\") && kept.as_bytes().get(1) != Some(&b':') {
        turned = kept.replace('\\', "/");
        turned.as_str()
    } else {
        kept
    };
    if let Some(rest) = kept.strip_prefix('@') {
        let (name, rest) = rest.split_once('/').unwrap_or((rest, ""));
        if let Some(root) = get().get(name) {
            return Some(root.join(&*native(rest)));
        }
        return known_by_name(name, &native(rest)).map(|root| root.join(&*native(rest)));
    }
    let p = Path::new(kept);
    Some(if p.is_absolute() { p.to_path_buf() } else { library.join(&*native(kept)) })
}

/// A kept path's parts (always `/`-separated) as this system separates them: on Windows
/// with `\`, so a path made from one reads as Windows' own (`C:\m\src\a.mov`, not
/// `C:\m\src/a.mov`) and is the same as one written there; elsewhere as it is.
fn native(rest: &str) -> std::borrow::Cow<'_, str> {
    if cfg!(windows) { rest.replace('/', "\\").into() } else { rest.into() }
}

/// The file name a kept path ends in, for finding it again.
pub fn file_name(kept: &str) -> Option<&str> {
    Some(kept_file_name(kept)).filter(|n| !n.is_empty())
}

/// Files called `name` of `size` bytes anywhere in the media locations, nearest the top
/// first. Only names and sizes are looked at; the caller confirms a candidate.
pub fn find(name: &str, size: Option<u64>) -> Vec<PathBuf> {
    let mut found = Vec::new();
    for root in get().into_values() {
        walk(&root, 0, &mut |p| {
            if p.file_name().is_some_and(|n| n == name) && size.is_none_or(|s| std::fs::metadata(p).is_ok_and(|m| m.len() == s)) {
                found.push(p.to_path_buf());
            }
        });
    }
    found
}

/// A missing file looked for without holding up whoever asks. Every file wanted while a
/// walk of the media locations runs is looked for in the next one, all together: a
/// sequence with a thousand files missing costs a walk or two, not a thousand, and
/// they run on a thread of their own.
#[derive(Default)]
struct Search {
    wanted: HashSet<Want>,
    /// What each walk found, kept: an empty list is "not there".
    found: HashMap<Want, Vec<PathBuf>>,
    running: bool,
    /// A walk outlasted `PATIENCE`: nobody waits again until the walks are done.
    slow: bool,
    /// A walk found something since `take_found` was last asked.
    news: bool,
    /// What a want looked for again had found before: news only if that changed.
    again: HashMap<Want, Vec<PathBuf>>,
}

type Want = (String, Option<u64>);

static SEARCH: Mutex<Option<Search>> = Mutex::new(None);
static SEARCHED: Condvar = Condvar::new();

/// How long `look_for` waits for a walk before answering that it is still looking: long
/// enough for media locations on this machine's own drives, so a file moved there is
/// found at once, as it always was.
const PATIENCE: Duration = Duration::from_millis(300);

/// What `look_for` knows of a file.
pub enum Looked {
    /// Where files of that name and size are (none: not in any media location).
    Found(Vec<PathBuf>),
    /// Being looked for: ask again once `take_found` says a search found something.
    Searching,
}

/// Files called `name` of `size` bytes in the media locations, as `find` gives them,
/// without waiting longer than a moment: a walk that takes longer (locations on a
/// network drive) goes on by itself, and the answer is `Searching` until it is done.
pub fn look_for(name: &str, size: Option<u64>) -> Looked {
    look_for_within(name, size, WAITED_UNTIL.with(|u| u.get()).map(|u| u.saturating_duration_since(Instant::now())))
}

thread_local! {
    /// Until when this thread's `look_for` waits for a walk (`waited_for`).
    static WAITED_UNTIL: std::cell::Cell<Option<Instant>> = const { std::cell::Cell::new(None) };
}

/// `f`, with every `look_for` in it waiting for the walk until `wait` from now is up,
/// all of them together. For a command a person waits on that names one file (a clip
/// made from it): a file just moved within its location, on a busy machine, is found a
/// little after a moment, and the command was refused as if the file could not be played.
pub fn waited_for<T>(wait: Duration, f: impl FnOnce() -> T) -> T {
    let was = WAITED_UNTIL.with(|u| u.replace(Some(Instant::now() + wait)));
    let out = f();
    WAITED_UNTIL.with(|u| u.set(was));
    out
}

/// `look_for`, waiting as long as `wait` for the walk (None: a moment, and not at all
/// while a walk is known to be slow). For what a person asked for by name and waits on:
/// answered `Searching` after a moment, a library whose folder was just renamed read as
/// not on this machine whenever the walk took a little longer than usual.
pub fn look_for_within(name: &str, size: Option<u64>, wait: Option<Duration>) -> Looked {
    let want = (name.to_string(), size);
    let mut guard = SEARCH.lock().unwrap();
    let s = guard.get_or_insert_with(Search::default);
    if let Some(f) = s.found.get(&want) {
        return Looked::Found(f.clone());
    }
    s.wanted.insert(want.clone());
    if !s.running {
        s.running = true;
        s.slow = false;
        std::thread::Builder::new().name("media search".into()).spawn(search).expect("a thread");
    }
    let until = Instant::now() + wait.unwrap_or(PATIENCE);
    loop {
        let s = guard.as_mut().expect("made above");
        if let Some(f) = s.found.get(&want) {
            return Looked::Found(f.clone());
        }
        let left = until.saturating_duration_since(Instant::now());
        if (s.slow && wait.is_none()) || left.is_zero() {
            s.slow = true;
            return Looked::Searching;
        }
        guard = SEARCHED.wait_timeout(guard, left).unwrap().0;
    }
}

/// Whether a search of the media locations is walking now (a library or file asked for
/// may yet be found by it).
pub fn searching() -> bool {
    SEARCH.lock().unwrap().as_ref().is_some_and(|s| s.running)
}

/// Files called `name` looked for afresh, by themselves: what a search found of them
/// before is forgotten and another walk started, with nobody waiting. For what may have
/// come since (a drive mounted, a folder moved in): `take_found` says when it has.
pub fn look_again(name: &str, size: Option<u64>) {
    let want = (name.to_string(), size);
    if name != crate::catalog::CATALOG_FILE {
        forget_held();
    }
    let mut guard = SEARCH.lock().unwrap();
    let s = guard.get_or_insert_with(Search::default);
    if let Some(before) = s.found.remove(&want) {
        s.again.insert(want.clone(), before);
    }
    s.wanted.insert(want);
    if !s.running {
        s.running = true;
        s.slow = false;
        std::thread::Builder::new().name("media search".into()).spawn(search).expect("a thread");
    }
}

/// What a read-only location holds: every file's name and folder, from one walk. Kept
/// while the engine runs and in the cache folder between runs, for `HELD_FOR`; a file
/// looked for is then found, or known not to be there, without the location being read.
struct Held {
    made: std::time::SystemTime,
    dirs: Vec<PathBuf>,
    /// (name, its folder's place in `dirs`), by name.
    files: Vec<(Box<str>, u32)>,
}

/// How long what a read-only location holds is believed. Such a location is someone
/// else's archive, changed seldom; `look_again` for a media file forgets it at once.
const HELD_FOR: Duration = Duration::from_secs(24 * 3600);

static HELD: Mutex<Option<HashMap<PathBuf, std::sync::Arc<Held>>>> = Mutex::new(None);
static BUSY: std::sync::atomic::AtomicBool = std::sync::atomic::AtomicBool::new(false);

/// While `busy` (the picture is moving), a walk of a read-only location waits: on a
/// share every request of this machine waits its turn behind the walk's.
pub fn set_busy(busy: bool) {
    BUSY.store(busy, std::sync::atomic::Ordering::Relaxed);
}

impl Held {
    fn called(&self, name: &str) -> Vec<PathBuf> {
        let from = self.files.partition_point(|(n, _)| &**n < name);
        self.files[from..].iter().take_while(|(n, _)| &**n == name).map(|(n, d)| self.dirs[*d as usize].join(&**n)).collect()
    }

    fn fresh(&self) -> bool {
        self.made.elapsed().is_ok_and(|age| age < HELD_FOR)
    }

    fn walked(root: &Path) -> Held {
        let mut dirs: Vec<PathBuf> = Vec::new();
        let mut files = Vec::new();
        walk(root, 0, &mut |p| {
            while BUSY.load(std::sync::atomic::Ordering::Relaxed) {
                std::thread::sleep(Duration::from_millis(100));
            }
            let (Some(dir), Some(name)) = (p.parent(), p.file_name().and_then(|n| n.to_str())) else { return };
            if name.contains(['\n', '\r']) {
                return;
            }
            if dirs.last().is_none_or(|d| d != dir) {
                dirs.push(dir.to_path_buf());
            }
            files.push((name.into(), (dirs.len() - 1) as u32));
        });
        files.sort();
        Held { made: std::time::SystemTime::now(), dirs, files }
    }

    fn file(root: &Path) -> PathBuf {
        shared::cache_root().join("locations").join(format!("{:016x}.txt", shared::fnv(root.to_string_lossy().as_bytes())))
    }

    /// As kept in the cache folder: a line for the location and when it was walked,
    /// then each folder (`D`, below the location) with its files (`F`) after it.
    fn save(&self, root: &Path) -> std::io::Result<()> {
        use std::io::Write;
        let at = Held::file(root);
        std::fs::create_dir_all(at.parent().expect("in a folder"))?;
        let tmp = at.with_extension("part");
        let mut out = std::io::BufWriter::new(std::fs::File::create(&tmp)?);
        let made = self.made.duration_since(std::time::UNIX_EPOCH).map(|d| d.as_secs()).unwrap_or(0);
        writeln!(out, "editbrain location 1\t{made}\t{}", root.display())?;
        let mut by_dir: Vec<Vec<&str>> = vec![Vec::new(); self.dirs.len()];
        for (name, d) in &self.files {
            by_dir[*d as usize].push(name);
        }
        for (d, names) in self.dirs.iter().zip(by_dir) {
            writeln!(out, "D{}", d.strip_prefix(root).unwrap_or(d).display())?;
            for n in names {
                writeln!(out, "F{n}")?;
            }
        }
        out.flush()?;
        drop(out);
        std::fs::rename(tmp, at)
    }

    fn load(root: &Path) -> Option<Held> {
        let text = std::fs::read_to_string(Held::file(root)).ok()?;
        let mut lines = text.lines();
        let mut head = lines.next()?.splitn(3, '\t');
        if head.next()? != "editbrain location 1" {
            return None;
        }
        let made = std::time::UNIX_EPOCH + Duration::from_secs(head.next()?.parse().ok()?);
        if Path::new(head.next()?) != root {
            return None;
        }
        let (mut dirs, mut files) = (Vec::new(), Vec::new());
        for l in lines {
            if let Some(d) = l.strip_prefix('D') {
                dirs.push(if d.is_empty() { root.to_path_buf() } else { root.join(d) });
            } else if let Some(n) = l.strip_prefix('F') {
                files.push((n.into(), u32::try_from(dirs.len().checked_sub(1)?).ok()?));
            }
        }
        files.sort();
        Some(Held { made, dirs, files })
    }
}

/// What the read-only location at `root` holds: as kept, else as kept in the cache
/// folder, else walked now (and kept in both).
fn held(root: &Path) -> std::sync::Arc<Held> {
    if let Some(h) = HELD.lock().unwrap().get_or_insert_with(HashMap::new).get(root).filter(|h| h.fresh()) {
        return h.clone();
    }
    let h = match Held::load(root).filter(Held::fresh) {
        Some(h) => h,
        None => {
            let h = Held::walked(root);
            // Nothing found may be the share away just now: not kept, so asked again.
            if !h.files.is_empty()
                && let Err(e) = h.save(root)
            {
                eprintln!("keeping what {} holds: {e}", root.display());
            }
            h
        }
    };
    let h = std::sync::Arc::new(h);
    if !h.files.is_empty() {
        HELD.lock().unwrap().get_or_insert_with(HashMap::new).insert(root.to_path_buf(), h.clone());
    }
    h
}

/// What the read-only locations hold, forgotten: the next search walks them again.
pub fn forget_held() {
    let held: Vec<PathBuf> = HELD.lock().unwrap().take().into_iter().flatten().map(|(root, _)| root).collect();
    for root in held.iter().chain(all().at.values()) {
        let _ = std::fs::remove_file(Held::file(root));
    }
}

/// The search thread: a walk for everything wanted so far, again while more is wanted.
fn search() {
    loop {
        let batch: Vec<Want> = {
            let mut guard = SEARCH.lock().unwrap();
            let s = guard.get_or_insert_with(Search::default);
            if s.wanted.is_empty() {
                s.running = false;
                s.slow = false;
                return;
            }
            s.wanted.drain().collect()
        };
        let mut by_name: HashMap<&str, Vec<Option<u64>>> = HashMap::new();
        for (name, size) in &batch {
            by_name.entry(name).or_default().push(*size);
        }
        let mut found: HashMap<Want, Vec<PathBuf>> = batch.iter().map(|w| (w.clone(), Vec::new())).collect();
        let t0 = Instant::now();
        let mut looked = 0usize;
        let mut slowest: (f64, PathBuf) = (0.0, PathBuf::new());
        // A library's catalog is never in a read-only location (a library is written
        // to), nor inside another library: looked for only where one can be. Looked
        // for everywhere, a library new to this machine sent a walk through a converted
        // show's twelve shares of camera files (295,000 files, over seven minutes), and
        // everything else read from that server waited its turn all the while.
        let only_catalogs = by_name.keys().all(|n| *n == crate::catalog::CATALOG_FILE);
        let locations = all();
        for (place, root) in locations.at {
            if only_catalogs && locations.read_only.contains(&place) {
                continue;
            }
            let t = Instant::now();
            // A read-only location is walked once and what it holds kept (`held`): a
            // converted show's shares took over seven minutes a walk, once for each
            // sequence opened with a file missing.
            if locations.read_only.contains(&place) {
                let held = held(&root);
                looked += held.files.len();
                for (name, sizes) in &by_name {
                    for p in held.called(name) {
                        let len = sizes.iter().any(Option::is_some).then(|| std::fs::metadata(&p).map(|m| m.len()).ok()).flatten();
                        for size in sizes {
                            if size.is_none() || *size == len {
                                found.entry((name.to_string(), *size)).or_default().push(p.clone());
                            }
                        }
                    }
                }
                if t.elapsed().as_secs_f64() > slowest.0 {
                    slowest = (t.elapsed().as_secs_f64(), root);
                }
                continue;
            }
            walk_some(&root, 0, !only_catalogs, &mut |p| {
                looked += 1;
                let Some(name) = p.file_name().and_then(|n| n.to_str()) else { return };
                let Some(sizes) = by_name.get(name) else { return };
                let len = sizes.iter().any(Option::is_some).then(|| std::fs::metadata(p).map(|m| m.len()).ok()).flatten();
                for size in sizes {
                    if size.is_none() || *size == len {
                        found.entry((name.to_string(), *size)).or_default().push(p.to_path_buf());
                    }
                }
            });
            if t.elapsed().as_secs_f64() > slowest.0 {
                slowest = (t.elapsed().as_secs_f64(), root);
            }
        }
        // A walk that took long is said, with what it was for: each one reads every
        // folder of every media location, and on a share everything else read from it
        // waits its turn meanwhile.
        if t0.elapsed() >= Duration::from_secs(2) {
            let mut names: Vec<&str> = by_name.keys().copied().collect();
            names.sort_unstable();
            eprintln!(
                "slow: looking through the media locations for {} missing file{} ({}{}) took {:.1} s, {looked} files looked at; {} alone {:.1} s",
                names.len(),
                if names.len() == 1 { "" } else { "s" },
                names.iter().take(3).copied().collect::<Vec<_>>().join(", "),
                if names.len() > 3 { ", …" } else { "" },
                t0.elapsed().as_secs_f64(),
                slowest.1.display(),
                slowest.0
            );
        }
        let mut guard = SEARCH.lock().unwrap();
        let s = guard.get_or_insert_with(Search::default);
        let mut news = false;
        for (want, now) in &found {
            news |= match s.again.remove(want) {
                Some(before) => before != *now,
                None => !now.is_empty(),
            };
        }
        s.news |= news;
        s.found.extend(found);
        // Nothing more wanted: the walks are done, and the next asker waits its moment.
        if s.wanted.is_empty() {
            s.slow = false;
        }
        SEARCHED.notify_all();
    }
}

/// Whether a search has found a file since this was last asked: what is shown as
/// missing is worth opening again.
pub fn take_found() -> bool {
    SEARCH.lock().unwrap().as_mut().is_some_and(|s| std::mem::take(&mut s.news))
}

/// Forget what searches found and did not: the media locations changed, or files were
/// put back.
pub fn forget_searches() {
    if let Some(s) = SEARCH.lock().unwrap().as_mut() {
        s.found.clear();
    }
    *ELSEWHERE.lock().unwrap() = None;
}

/// Folders mapped from another machine's whole paths to this machine's, and folders
/// tried with no luck.
#[derive(Default)]
struct Elsewhere {
    mapped: Vec<(PathBuf, PathBuf)>,
    no_luck: HashSet<PathBuf>,
}

static ELSEWHERE: Mutex<Option<Elsewhere>> = Mutex::new(None);

/// A file kept by its whole path on another machine (`/mnt/FS/a/b.mxf`), where this
/// machine has the same folders inside a media location (`/mnt/nas/FS`, or `/mnt/nas`):
/// the path's tail, a folder and the file at least, found under a location's folder,
/// and of `size` bytes when that is known. The folder it was found for is remembered,
/// so its other files cost one look each, and a folder with no luck is not tried again.
/// Nothing is written: the catalog keeps the path its own machine gave it.
pub fn elsewhere(kept: &Path, size: Option<u64>) -> Option<PathBuf> {
    let is_it = |p: &Path| std::fs::metadata(p).is_ok_and(|m| m.is_file() && size.is_none_or(|s| m.len() == s));
    let dir = kept.parent()?.to_path_buf();
    {
        let guard = ELSEWHERE.lock().unwrap();
        if let Some(e) = guard.as_ref() {
            for (from, to) in &e.mapped {
                if let Some(rest) = platform::paths::strip_prefix(kept, from) {
                    let p = to.join(rest);
                    if is_it(&p) {
                        return Some(p);
                    }
                }
            }
            if e.no_luck.contains(&dir) {
                return None;
            }
        }
    }
    let parts: Vec<_> = kept.components().filter(|c| matches!(c, std::path::Component::Normal(_))).collect();
    let mut hit = None;
    'roots: for root in get().into_values() {
        // The longest tail first: the most of the path the same.
        for k in 0..parts.len().saturating_sub(1) {
            let tail: PathBuf = parts[k..].iter().collect();
            let p = root.join(&tail);
            if p != kept && is_it(&p) {
                // What the tail was under there, and what it is under here.
                let from: PathBuf = kept.components().take(kept.components().count() - (parts.len() - k)).collect();
                hit = Some((from, root.clone(), p));
                break 'roots;
            }
        }
    }
    let mut guard = ELSEWHERE.lock().unwrap();
    let e = guard.get_or_insert_with(Elsewhere::default);
    match hit {
        Some((from, to, p)) => {
            if !e.mapped.contains(&(from.clone(), to.clone())) {
                e.mapped.push((from, to));
            }
            Some(p)
        }
        None => {
            e.no_luck.insert(dir);
            None
        }
    }
}

/// Where a kept path's file is on this machine, if it is there: where `resolve` says,
/// else (a whole path from another machine) where `elsewhere` finds it.
pub fn locate(kept: &str, library: &Path, size: Option<u64>) -> Option<PathBuf> {
    let p = resolve(kept, library)?;
    if p.exists() {
        return Some(p);
    }
    if kept.starts_with('@') || !p.is_absolute() || platform::paths::strip_prefix(&p, library).is_some() {
        return None;
    }
    elsewhere(&p, size)
}

/// How deep a search goes below a location's folder.
const SEARCH_DEPTH: usize = 8;

/// Every file under `dir`, breadth first, skipping hidden entries and libraries' own
/// proxy and peak folders.
pub fn walk(dir: &Path, depth: usize, each: &mut dyn FnMut(&Path)) {
    walk_some(dir, depth, true, each)
}

/// `walk`; without `libraries`, a library's folder gives only its catalog, and is not
/// gone into (its media, a feature's tens of thousands of files, hold no library).
fn walk_some(dir: &Path, depth: usize, libraries: bool, each: &mut dyn FnMut(&Path)) {
    if !libraries {
        let catalog = dir.join(crate::catalog::CATALOG_FILE);
        if catalog.is_file() {
            each(&catalog);
            return;
        }
    }
    let Ok(rd) = std::fs::read_dir(dir) else { return };
    let mut dirs = Vec::new();
    for e in rd.flatten() {
        let name = e.file_name();
        if shared::passed_over(&name.to_string_lossy()) {
            continue; // hidden, or a NAS's snapshot or recycle folder
        }
        match e.file_type() {
            Ok(t) if t.is_dir() => {
                if !(dir.join("catalog.db").exists() && (name == "proxies" || name == "peaks")) {
                    dirs.push(e.path());
                }
            }
            Ok(t) if t.is_file() => each(&e.path()),
            _ => {}
        }
    }
    if depth < SEARCH_DEPTH {
        for d in dirs {
            walk_some(&d, depth + 1, libraries, each);
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    /// With Linux's paths (`/drive/…` isn't a whole path on Windows): Windows' are
    /// `windows_paths_kept_portable`'s.
    #[test]
    #[cfg(unix)]
    fn kept_forms_go_both_ways() {
        let mut l = Locations { at: BTreeMap::from([("media".into(), PathBuf::from("/old/media")), ("shoot".into(), PathBuf::from("/drive/media/shoot"))]), formerly: Vec::new(), ..Default::default() };
        l.put("media", PathBuf::from("/drive/media"));
        assert_eq!(l.formerly, vec![("media".into(), PathBuf::from("/old/media"))]);
        assert_eq!(parse(&l.to_text()), l);
        set(l);
        let lib = Path::new("/drive/lib");
        assert_eq!(store(Path::new("/drive/lib/media/00001_a.mov"), lib), "media/00001_a.mov");
        assert_eq!(store(Path::new("/drive/media/x/b.mov"), lib), "@media/x/b.mov");
        // The deepest location holding it.
        assert_eq!(store(Path::new("/drive/media/shoot/c.wav"), lib), "@shoot/c.wav");
        assert_eq!(store(Path::new("/elsewhere/d.mov"), lib), "/elsewhere/d.mov");
        // Kept whole while the location was in its old folder.
        assert_eq!(store(Path::new("/old/media/x/b.mov"), lib), "@media/x/b.mov");
        // A library in a location, copied with it: its own files stay its own.
        let moved = Path::new("/drive/media/proj/lib");
        assert_eq!(store(Path::new("/old/media/proj/lib/media/00002_f.mov"), moved), "media/00002_f.mov");
        for (kept, at) in [("media/00001_a.mov", "/drive/lib/media/00001_a.mov"), ("@media/x/b.mov", "/drive/media/x/b.mov"), ("@shoot/c.wav", "/drive/media/shoot/c.wav"), ("/elsewhere/d.mov", "/elsewhere/d.mov")] {
            assert_eq!(resolve(kept, lib), Some(PathBuf::from(at)));
        }
        assert_eq!(resolve("@gone/e.mov", lib), None);
        assert_eq!(parse("location a = /x\nlocation b c = /y\nlocation d = relative\nother = 1").at, BTreeMap::from([("a".into(), PathBuf::from("/x"))]));
    }

    /// A catalog row written on Linux, read on Windows, and the other way: relative paths
    /// kept with `/` by both now, Windows' older `\` ones and whole paths read on Linux, and a
    /// source's file name the same either way.
    #[test]
    fn rows_written_on_one_system_read_on_the_other() {
        // What each system writes now.
        assert_eq!(portable(&Path::new("media").join("00003_x.mov")), "media/00003_x.mov");
        assert_eq!(portable(&Path::new("Footage").join("A001.mov")), "Footage/A001.mov");
        assert_eq!(crate::proxy::chunk_path(8, crate::proxy::Spec::default(), 96).to_string_lossy(), "proxies/8/half-lb/0000096.mov");
        // Which kept paths are Windows': whole ones, and the older ones kept with `\`.
        for w in [r"media\00003_x.mov", r"@nas/Footage\A001.mov", r"Z:\Footage\36A-2.mov", "Z:/Footage/36A-2.mov", r"\\nas\share\x.mov", r"proxies\12\half-lb\0000000.mov"] {
            assert!(windows_written(w), "{w}");
        }
        for l in ["media/00003_x.mov", "@nas/Footage/A001.mov", "/mnt/nas/Footage/36A-2.mov", "@nas/A001.mov", "proxies/12/half-lb/0000000.mov"] {
            assert!(!windows_written(l), "{l}");
        }
        // A source's file name, whichever system wrote it.
        for s in [r"Z:\Footage\36A-2.mov", "/mnt/nas/Footage/36A-2.mov", r"\\nas\share\Footage\36A-2.mov"] {
            assert_eq!(source_name(s).as_deref(), Some(std::ffi::OsStr::new("36A-2.mov")), "{s}");
            assert_eq!(file_name(s), Some("36A-2.mov"), "{s}");
        }
        // Relative rows from either system, resolved here, name the same file.
        let lib = std::env::temp_dir().join("eb-portable-lib");
        let want = lib.join("media").join("00003_x.mov");
        for kept in ["media/00003_x.mov", r"media\00003_x.mov"] {
            assert_eq!(resolve(kept, &lib), Some(want.clone()), "{kept}");
        }
    }

    /// Media outside every location, ingested from a folder named through a symlink (or
    /// the folder named plainly and the file through one): the location is made at that
    /// folder, not at the file's own, as when both are named the same way.
    #[test]
    #[cfg(unix)]
    fn a_folder_asked_from_through_a_symlink_holds_its_files() {
        let base = std::env::temp_dir().join(format!("eb-adopt-symlink-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&base);
        let real = base.join("real");
        let card = real.join("card 7");
        std::fs::create_dir_all(card.join("day 1")).unwrap();
        let file = card.join("day 1").join("shot.mov");
        std::fs::write(&file, b"x").unwrap();
        std::os::unix::fs::symlink(&real, base.join("link")).unwrap();
        let linked_card = base.join("link").join("card 7");
        let linked_file = linked_card.join("day 1").join("shot.mov");
        // On a drive of its own the drive's mount decides, not the folder asked from.
        if mount_of(&file).is_some() {
            let _ = std::fs::remove_dir_all(&base);
            return;
        }
        let made_at = |name: &str| all().at.get(name).cloned();
        for (asked, used) in [(&linked_card, &file), (&card, &linked_file)] {
            given(std::slice::from_ref(asked));
            let name = adopt(used).expect("a location made");
            let at = made_at(&name).expect("the location kept");
            assert_eq!(platform::paths::canonical(&at).unwrap(), platform::paths::canonical(&card).unwrap(), "asked {asked:?}, used {used:?}");
            // Forgotten, so the next round makes its own.
            let mut guard = LOCATIONS.write().unwrap();
            if let Some(l) = guard.as_mut() {
                l.at.remove(&name);
                l.linked.remove(&name);
            }
            drop(guard);
            GIVEN.lock().unwrap().retain(|g| g != asked);
        }
        let _ = std::fs::remove_dir_all(&base);
    }

    /// Windows' own paths kept, with case ignored as Windows' filesystems do.
    #[test]
    #[cfg(windows)]
    fn windows_paths_kept_portable() {
        let mut l = Locations { at: BTreeMap::new(), formerly: Vec::new(), ..Default::default() };
        l.put("nas", PathBuf::from(r"Z:\Footage"));
        set(l);
        let lib = Path::new(r"C:\eb\lib");
        assert_eq!(store(Path::new(r"C:\eb\lib\media\00001_a.mov"), lib), "media/00001_a.mov");
        assert_eq!(store(Path::new(r"c:\EB\Lib\media\00001_a.mov"), lib), "media/00001_a.mov");
        assert_eq!(store(Path::new(r"Z:\Footage\Day 1\A001.mov"), lib), "@nas/Day 1/A001.mov");
        assert_eq!(store(Path::new(r"z:\footage\A002.mov"), lib), "@nas/A002.mov");
        assert_eq!(resolve("@nas/Day 1/A001.mov", lib), Some(PathBuf::from(r"Z:\Footage\Day 1\A001.mov")));
    }
}
