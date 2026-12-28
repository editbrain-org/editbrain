//! Libraries by id. A media key is `<library>#<media id>`, the library named by the id
//! its catalog keeps (projects are saved that way), or, in keys from before or from a
//! client that knows only a folder, by its path. Either way the engine finds the folder:
//! where the library was last seen, else by searching the media locations for a catalog
//! with that id. Every folder a library was seen in is remembered (in libraries.json
//! beside the settings), so an old path key still finds a library that has moved.

use text::tx;
use std::collections::HashMap;
use std::path::{Path, PathBuf};
use std::sync::Mutex;

use anyhow::{Result, anyhow, bail};
use serde_json::{Value, json};

struct Known {
    /// Where each library id was last found.
    at: HashMap<String, PathBuf>,
    /// Every folder a library was seen in, to its id.
    seen: HashMap<String, String>,
}

static KNOWN: Mutex<Option<Known>> = Mutex::new(None);

/// Libraries already found, by how they were named: the folder and its catalog file's
/// device and inode. Reading a catalog's id opens its database (a few hundred
/// microseconds, more while ingest writes to it); a stat says it is the same file.
static FOUND: Mutex<Option<HashMap<String, (PathBuf, (u64, u64))>>> = Mutex::new(None);

fn catalog_file(dir: &Path) -> Option<(u64, u64)> {
    platform::fs::file_identity(&dir.join("catalog.db"))
}

fn file() -> PathBuf {
    #[cfg(test)]
    if let Some(f) = TEST_FILE.get() {
        return f.clone();
    }
    crate::settings::path().with_file_name("libraries.json")
}

/// A test's own libraries.json, never the user's.
#[cfg(test)]
static TEST_FILE: std::sync::OnceLock<PathBuf> = std::sync::OnceLock::new();

fn load() -> Known {
    let mut k = Known { at: HashMap::new(), seen: HashMap::new() };
    let Ok(v) = std::fs::read_to_string(file()).map_err(anyhow::Error::from).and_then(|t| Ok(serde_json::from_str::<Value>(&t)?)) else { return k };
    for (id, l) in v.as_object().into_iter().flatten() {
        if let Some(at) = l["at"].as_str() {
            k.at.insert(id.clone(), at.into());
        }
        for p in l["seen"].as_array().into_iter().flatten().filter_map(|p| p.as_str()) {
            k.seen.insert(p.into(), id.clone());
        }
    }
    k
}

fn save(k: &Known) {
    let mut seen: HashMap<&String, Vec<&String>> = HashMap::new();
    for (p, id) in &k.seen {
        seen.entry(id).or_default().push(p);
    }
    let mut out = serde_json::Map::new();
    for (id, at) in &k.at {
        out.insert(id.clone(), json!({"at": at, "seen": seen.remove(id).unwrap_or_default()}));
    }
    // Where it is now forgotten (its media location removed), the folders it was in kept:
    // an old key naming one still says which library it was.
    for (id, folders) in seen {
        out.insert(id.clone(), json!({"seen": folders}));
    }
    let tmp = file().with_extension("json.part");
    let wrote = std::fs::write(&tmp, serde_json::to_string_pretty(&Value::Object(out)).unwrap_or_default()).and_then(|_| std::fs::rename(&tmp, file()));
    if let Err(e) = wrote {
        eprintln!("remembering where libraries are: {e}");
    }
}

fn with<T>(f: impl FnOnce(&mut Known) -> T) -> T {
    let mut g = KNOWN.lock().unwrap();
    f(g.get_or_insert_with(load))
}

/// A library id, as catalogs make them: 32 hex digits.
pub fn is_id(lib: &str) -> bool {
    lib.len() == 32 && lib.bytes().all(|b| b.is_ascii_hexdigit())
}

/// Note a library found at `dir`.
/// The parts found somewhere other than where they were (a copy in place of its home
/// gone away, the home back): each part's id and the folder it was in, for what is open
/// from there to be let go of (`take_moved`).
static MOVED: Mutex<Vec<(String, PathBuf)>> = Mutex::new(Vec::new());

pub fn take_moved() -> Vec<(String, PathBuf)> {
    std::mem::take(&mut *MOVED.lock().unwrap())
}

fn found(id: &str, dir: &Path) {
    with(|k| {
        let key = dir.to_string_lossy().into_owned();
        if let Some(was) = k.at.get(id).filter(|was| was.as_path() != dir) {
            MOVED.lock().unwrap().push((id.to_string(), was.clone()));
        }
        if k.at.get(id).map(PathBuf::as_path) != Some(dir) || k.seen.get(&key).map(String::as_str) != Some(id) {
            k.at.insert(id.into(), dir.into());
            k.seen.insert(key, id.into());
            save(k);
        }
    })
}

/// The id of the library in folder `dir` (made the first time), noting where it is.
pub fn id_at(dir: &Path) -> Result<String> {
    let dir = platform::paths::canonical(dir).unwrap_or_else(|_| dir.into());
    // Read without opening it for writing, when it has one (a round trip less on shared storage).
    let id = match ingest::catalog::read_id(&dir) {
        Some(id) => id,
        None => ingest::catalog::Catalog::open(&dir)?.id()?,
    };
    found(&id, &dir);
    Ok(id)
}

/// The id of the library already in folder `dir`, noting where it is; an error when none
/// is there. What reads a library's files asks this: only ingesting and making a library
/// make one (id_at), so a key naming a folder that holds none makes nothing there.
pub fn id_in(dir: &Path) -> Result<String> {
    let dir = platform::paths::canonical(dir).unwrap_or_else(|_| dir.into());
    let id = match ingest::catalog::read_id(&dir) {
        Some(id) => id,
        None => ingest::catalog::Catalog::open_existing(&dir)?.id()?,
    };
    found(&id, &dir);
    Ok(id)
}

/// The key of media `media` in the library at folder `dir`, as kept.
pub fn key_at(dir: &str, media: i64) -> String {
    canonical_or_given(format!("{dir}#{media}"))
}

/// The id of library `lib` (an id or a folder).
pub fn id(lib: &str) -> Result<String> {
    if is_id(lib) {
        return Ok(lib.into());
    }
    // A folder holding a library says which (another may have been made where one was).
    if let Some(id) = ingest::catalog::read_id(Path::new(lib)) {
        found(&id, Path::new(lib));
        return Ok(id);
    }
    if Path::new(lib).join("catalog.db").exists() {
        return id_in(Path::new(lib));
    }
    // A library moved away: the one last seen there.
    with(|k| k.seen.get(lib).cloned()).ok_or_else(|| anyhow!(tx!("no library at {lib}, and none known to have been there")))
}

/// The folder library `lib` (an id or a folder) is in on this machine.
pub fn dir(lib: &str) -> Result<PathBuf> {
    let known = FOUND.lock().unwrap().get_or_insert_with(HashMap::new).get(lib).cloned();
    if let Some((at, _)) = &known
        && !platform::fs::answers_soon(at)
    {
        bail!(tx!("the drive holding library {lib} ({at}) is not answering: unplugged, or busy", at = at.display()));
    }
    if let Some((at, file)) = known
        && catalog_file(&at) == Some(file)
    {
        // A copy is played from only while its home is away: looked for again now and then.
        let seek_home = is_copy(&at)
            && id(lib).is_ok_and(|id| HOME_SOUGHT.lock().unwrap().get_or_insert_with(HashMap::new).get(&id).is_none_or(|t| t.elapsed() >= HOME_AGAIN));
        if !seek_home {
            return Ok(at);
        }
    }
    // Not held while finding it: a search of the media locations can take a while.
    let at = find_dir(lib)?;
    if let Some(file) = catalog_file(&at) {
        FOUND.lock().unwrap().get_or_insert_with(HashMap::new).insert(lib.into(), (at.clone(), file));
    }
    Ok(at)
}

pub use ingest::catalog::COPY;

/// Whether the library in `dir` is a copy of it (`COPY`). Read once for a catalog file:
/// a copy is marked as it is made, before anything looks for it (`forget_copy` after
/// marking one already looked at).
pub fn is_copy(dir: &Path) -> bool {
    static SAID: Mutex<Option<HashMap<PathBuf, ((u64, u64), bool)>>> = Mutex::new(None);
    let Some(file) = catalog_file(dir) else { return false };
    if let Some((f, copy)) = SAID.lock().unwrap().get_or_insert_with(HashMap::new).get(dir)
        && *f == file
    {
        return *copy;
    }
    let copy = ingest::catalog::read_info(dir, COPY).is_some();
    SAID.lock().unwrap().get_or_insert_with(HashMap::new).insert(dir.to_path_buf(), (file, copy));
    copy
}

/// When each library found only as a copy was last looked for at its home.
static HOME_SOUGHT: Mutex<Option<HashMap<String, std::time::Instant>>> = Mutex::new(None);
const HOME_AGAIN: std::time::Duration = std::time::Duration::from_secs(30);

fn find_dir(lib: &str) -> Result<PathBuf> {
    let id = id(lib)?;
    let remembered = with(|k| k.at.get(&id).cloned())
        .filter(|at| !shared::in_passed_over(at)) // never a snapshot's copy, though once remembered
        // (a drive that has stopped answering is not read: away, as if unplugged)
        .filter(|at| platform::fs::answers_soon(at))
        .filter(|at| ingest::catalog::read_id(at).as_deref() == Some(id.as_str()));
    if let Some(at) = &remembered
        && !is_copy(at)
    {
        return Ok(at.clone());
    }
    // Not where it was, or only a copy of it is: its home is looked for (a search
    // prefers it). With a copy to play from meanwhile, the list of catalogs is made
    // afresh aside, for a home mounted since.
    match search(&id) {
        Some(at) => {
            if is_copy(&at) {
                HOME_SOUGHT.lock().unwrap().get_or_insert_with(HashMap::new).insert(id.clone(), std::time::Instant::now());
                ingest::locations::look_again("catalog.db", None);
            }
            found(&id, &at);
            Ok(at)
        }
        None => remembered.ok_or_else(|| anyhow!(tx!("library {lib} is in none of this machine's media locations"))),
    }
}

thread_local! {
    /// On this thread a library looked for is waited for (`patiently`).
    static PATIENT: std::cell::Cell<Option<std::time::Duration>> = const { std::cell::Cell::new(None) };
}
/// How long `patiently` waits for a search of the media locations.
const PATIENT_FOR: std::time::Duration = std::time::Duration::from_secs(5);

/// `f` with a library it looks for waited for, not given up on after a moment: for a
/// command a person asked for on a library by name, who waits for its answer. Not for
/// what opens or draws, which goes on without a library still being looked for.
pub fn patiently<T>(f: impl FnOnce() -> T) -> T {
    patiently_for(PATIENT_FOR, f)
}

/// `patiently`, for no longer than `wait`: for a command that should not keep a script
/// waiting long for a library that is not on this machine.
pub fn patiently_for<T>(wait: std::time::Duration, f: impl FnOnce() -> T) -> T {
    let was = PATIENT.with(|p| p.replace(Some(wait)));
    let out = f();
    PATIENT.with(|p| p.set(was));
    out
}

/// A library with id `id` in the media locations: found among the catalogs a search of
/// them turned up. The search runs on a thread of its own (`ingest::locations::look_for`)
/// and is waited for only a moment: one over a network drive goes on by itself, and the
/// library is not here until it is done, when what was missing is opened again. A
/// library not among the catalogs found is not looked for again in the same list; every
/// half minute the list is made afresh aside, for a drive mounted or a folder moved in
/// since. (Looked for here, on the engine's own thread, once for each of a project's
/// files, a project whose library was not on this machine never finished opening.)
fn search(id: &str) -> Option<PathBuf> {
    static NOT_AMONG: Mutex<Option<HashMap<String, (u64, std::time::Instant)>>> = Mutex::new(None);
    const AGAIN: std::time::Duration = std::time::Duration::from_secs(30);
    let wait = PATIENT.with(|p| p.get());
    let ingest::locations::Looked::Found(catalogs) = ingest::locations::look_for_within("catalog.db", None, wait) else { return None };
    let list = {
        use std::hash::{Hash, Hasher};
        let mut h = std::collections::hash_map::DefaultHasher::new();
        catalogs.hash(&mut h);
        h.finish()
    };
    {
        let mut not = NOT_AMONG.lock().unwrap();
        if let Some((was, when)) = not.get_or_insert_with(HashMap::new).get_mut(id)
            && *was == list
        {
            if when.elapsed() >= AGAIN {
                *when = std::time::Instant::now();
                ingest::locations::look_again("catalog.db", None);
            }
            return None;
        }
    }
    // Its home before a copy of it.
    let among = |catalogs: &[PathBuf]| {
        let mut copy = None;
        for dir in catalogs.iter().filter_map(|p| p.parent()).filter(|dir| ingest::catalog::read_id(dir).as_deref() == Some(id)) {
            if !is_copy(dir) {
                return Some(dir.to_path_buf());
            }
            copy.get_or_insert_with(|| dir.to_path_buf());
        }
        copy
    };
    if let Some(hit) = among(&catalogs) {
        return Some(hit);
    }
    // Not among those a search before this found: it may have been made since (a new
    // library, one just moved in). Looked for afresh once, waited for as a first search is.
    ingest::locations::look_again("catalog.db", None);
    let ingest::locations::Looked::Found(fresh) = ingest::locations::look_for_within("catalog.db", None, wait) else { return None };
    let hit = among(&fresh);
    if hit.is_none() {
        let list = {
            use std::hash::{Hash, Hasher};
            let mut h = std::collections::hash_map::DefaultHasher::new();
            fresh.hash(&mut h);
            h.finish()
        };
        // Said once: it is looked for again every half minute from now on.
        if NOT_AMONG.lock().unwrap().get_or_insert_with(HashMap::new).insert(id.to_string(), (list, std::time::Instant::now())).is_none() {
            eprintln!("library {id} is in none of this machine's media locations ({} libraries found in them): looked for again every half minute", fresh.len());
        }
    }
    hit
}

/// What a list of libraries shows of one: its id, how many files and their size, and
/// the library's own values (the project it was made for).
#[derive(Clone)]
pub struct Glance {
    pub id: String,
    pub files: usize,
    pub bytes: u64,
    pub info: std::collections::BTreeMap<String, String>,
    /// The files it uses where they are, outside its own folder, by place (`place_of`):
    /// how many in each. From the catalog alone: no drive is touched.
    pub outside: Vec<(String, usize)>,
}

/// The place a file used where it is lies in, as a person would name it: the media
/// location holding it, else its drive or share (the folder under /mnt, /media/<user>
/// or /Volumes; a Windows drive or share), else its first folder.
fn place_of(f: &Path, locations: &std::collections::BTreeMap<String, PathBuf>) -> String {
    if let Some((name, _)) = locations.iter().filter(|(_, at)| platform::paths::starts_with(f, at)).max_by_key(|(_, at)| at.as_os_str().len()) {
        return name.clone();
    }
    let parts: Vec<String> = f.components().filter_map(|c| match c {
        std::path::Component::Normal(n) => Some(n.to_string_lossy().into_owned()),
        std::path::Component::Prefix(p) => Some(p.as_os_str().to_string_lossy().into_owned()),
        _ => None,
    }).collect();
    let skip = match parts.first().map(String::as_str) {
        Some("mnt" | "Volumes") => 1,
        Some("media" | "run") => parts.iter().take(4).take_while(|p| matches!(p.as_str(), "media" | "run")).count() + 1,
        _ => 0,
    };
    parts.get(skip).or(parts.first()).cloned().unwrap_or_else(|| f.display().to_string())
}

/// `files` outside `dir`, counted by place.
fn outside_places(files: &[PathBuf], dir: &Path) -> Vec<(String, usize)> {
    let locations = ingest::locations::get();
    let mut by: std::collections::BTreeMap<String, usize> = Default::default();
    for f in files.iter().filter(|f| !f.starts_with(dir)) {
        *by.entry(place_of(f, &locations)).or_default() += 1;
    }
    by.into_iter().collect()
}

/// Glances by folder, kept while the catalog (and its log) are unchanged: listing the
/// libraries again then costs a few stats each, not a catalog read and a file stat per
/// file.
static GLANCES: Mutex<Option<HashMap<PathBuf, (Vec<Option<std::time::SystemTime>>, Glance)>>> = Mutex::new(None);

/// A library of this many files or more has its files' sizes added up on a thread of its
/// own, never by whoever asks: files used where they are lie in folders holding much
/// else (a feature's 24,030 in folders of 178,663 on a NAS), and reading that many
/// files' sizes from a share that has not read them lately takes minutes, the share
/// answering nothing else quickly meanwhile. Until they are added up the size from
/// before is shown: the one of this run, else the one kept on this machine from the last
/// (`kept_size`), else none (0).
const SIZED_ASIDE_FROM: usize = 2000;

/// The libraries whose sizes are being added up on their own thread.
static SIZING: Mutex<Option<std::collections::HashSet<PathBuf>>> = Mutex::new(None);

/// One library's sizes added up at a time: two at once ask a share twice as much.
static SIZING_TURN: Mutex<()> = Mutex::new(());

/// The library in `dir` at a glance, or None if it has no catalog with an id.
pub fn glance(dir: &Path) -> Option<Glance> {
    let stamp = glance_stamp(dir);
    stamp[0]?;
    let before = match GLANCES.lock().unwrap().get_or_insert_with(HashMap::new).get(dir) {
        Some((s, g)) if *s == stamp => return Some(g.clone()),
        Some((_, g)) => Some(g.bytes),
        None => None,
    };
    let g = ingest::catalog::glance(dir)?;
    let big = g.files.len() >= SIZED_ASIDE_FROM;
    // (its size, and whether that is of the catalog as it is now)
    let (bytes, current) = match (big, before) {
        (false, _) => (bytes_of(&g.files, dir), true),
        (true, Some(b)) => (b, false),
        (true, None) => kept_size(dir).map_or((0, false), |(of, b)| (b, of == stamp_text(&stamp))),
    };
    let out = Glance { id: g.id, files: g.files.len(), bytes, info: g.info, outside: outside_places(&g.files, dir) };
    GLANCES.lock().unwrap().get_or_insert_with(HashMap::new).insert(dir.to_path_buf(), (stamp.clone(), out.clone()));
    if !current && SIZING.lock().unwrap().get_or_insert_with(Default::default).insert(dir.to_path_buf()) {
        let (dir, files) = (dir.to_path_buf(), g.files);
        let started = std::thread::Builder::new().name("library sizes".into()).spawn({
            let dir = dir.clone();
            move || size_aside(dir, stamp, files)
        });
        if started.is_err() {
            SIZING.lock().unwrap().get_or_insert_with(Default::default).remove(&dir);
        }
    }
    Some(out)
}

/// When the catalog in `dir` last changed, file by file (ingest::catalog::change_files).
/// An empty log counts as none: opening a catalog leaves one, new each time, and the
/// catalog is as it was.
fn glance_stamp(dir: &Path) -> Vec<Option<std::time::SystemTime>> {
    ingest::catalog::change_files(dir).iter().map(|f| std::fs::metadata(f).ok().filter(|m| m.len() > 0).and_then(|m| m.modified().ok())).collect()
}

/// A catalog's stamp as text, for the size kept of it.
fn stamp_text(stamp: &[Option<std::time::SystemTime>]) -> String {
    let nanos = |t: &Option<std::time::SystemTime>| t.and_then(|t| t.duration_since(std::time::UNIX_EPOCH).ok()).map_or("-".to_string(), |d| d.as_nanos().to_string());
    stamp.iter().map(nanos).collect::<Vec<_>>().join(" ")
}

/// Where this machine keeps what the big library in `dir`'s files added up to.
fn size_file(dir: &Path) -> PathBuf {
    let mut h: u64 = 0xcbf29ce484222325;
    for b in dir.as_os_str().as_encoded_bytes() {
        h = (h ^ *b as u64).wrapping_mul(0x100000001b3);
    }
    shared::cache_root().join("library-sizes").join(format!("{h:016x}.json"))
}

/// The size kept of the library in `dir`, and the catalog stamp it was added up for.
fn kept_size(dir: &Path) -> Option<(String, u64)> {
    let v: serde_json::Value = serde_json::from_str(&std::fs::read_to_string(size_file(dir)).ok()?).ok()?;
    Some((v.get("catalog")?.as_str()?.to_string(), v.get("bytes")?.as_u64()?))
}

fn keep_size(dir: &Path, stamp: &[Option<std::time::SystemTime>], bytes: u64) {
    let f = size_file(dir);
    if let Some(d) = f.parent() {
        let _ = std::fs::create_dir_all(d);
    }
    let _ = std::fs::write(f, serde_json::json!({"library": dir.display().to_string(), "catalog": stamp_text(stamp), "bytes": bytes}).to_string());
}

/// The sizes of `files`, the library in `dir`'s as its catalog stood at `stamp`, added up
/// and kept in its glance; again for as long as its catalog has changed meanwhile, so the
/// last size kept is of the files it ends with.
fn size_aside(dir: PathBuf, mut stamp: Vec<Option<std::time::SystemTime>>, mut files: Vec<PathBuf>) {
    loop {
        let t0 = std::time::Instant::now();
        let bytes = {
            let _turn = SIZING_TURN.lock().unwrap();
            bytes_of(&files, &dir)
        };
        if t0.elapsed().as_secs() >= 5 {
            eprintln!("library sizes: {} files of {} added up in {:.0} s", files.len(), dir.display(), t0.elapsed().as_secs_f64());
        }
        {
            let mut all = GLANCES.lock().unwrap();
            let Some((now, g)) = all.get_or_insert_with(HashMap::new).get_mut(&dir) else { break };
            g.bytes = bytes;
            // Looked at with the glances held, as glance() looks before it asks for this:
            // a change after this is one it starts a thread for.
            if *now == stamp {
                keep_size(&dir, &stamp, bytes);
                SIZING.lock().unwrap().get_or_insert_with(Default::default).remove(&dir);
                return;
            }
            stamp = now.clone();
        }
        match ingest::catalog::glance(&dir) {
            Some(g) => files = g.files,
            None => break,
        }
    }
    SIZING.lock().unwrap().get_or_insert_with(Default::default).remove(&dir);
}

/// The files' sizes added up. Those in the library's own folder (`own`), each folder
/// listed once: a stat of each was 20 s for a feature project's 23,297 on a NAS, listing
/// its media folder under a second. Those used where they are, each asked for itself:
/// their folders hold much that is not the library's, and a listing reads every file's
/// size in them. A file not in its folder's listing (or a folder that can't be listed) is
/// asked for itself.
fn bytes_of(files: &[PathBuf], own: &Path) -> u64 {
    let mut by_dir: HashMap<&Path, Vec<&PathBuf>> = HashMap::new();
    for f in files {
        by_dir.entry(f.parent().unwrap_or(Path::new(""))).or_default().push(f);
    }
    let mut total = 0;
    for (dir, want) in by_dir {
        let mut sizes: HashMap<std::ffi::OsString, u64> = HashMap::new();
        if want.len() > 1
            && dir.starts_with(own)
            && let Ok(rd) = std::fs::read_dir(dir)
        {
            for e in rd.flatten() {
                if let Ok(m) = e.metadata() {
                    sizes.insert(e.file_name(), m.len());
                }
            }
        }
        for f in want {
            total += f.file_name().and_then(|n| sizes.get(n).copied()).unwrap_or_else(|| std::fs::metadata(f).map_or(0, |m| m.len()));
        }
    }
    total
}

/// Stop knowing library `id`: one taken away.
/// The hash of the file media `key` was ingested from (Catalog::source_hash), remembered
/// while its catalog is unchanged.
pub fn source_hash(key: &str) -> Option<String> {
    source_hashes(&[key]).remove(key)
}

/// `source_hash` of many at once: each library's catalog looked at once and opened once
/// for those not known yet (one at a time it was opened for each file, 2.5 ms a clip of
/// a bin's first pictures over a network).
pub fn source_hashes(keys: &[&str]) -> HashMap<String, String> {
    type Stamp = Vec<Option<std::time::SystemTime>>;
    static SEEN: Mutex<Option<HashMap<String, (Stamp, String)>>> = Mutex::new(None);
    let mut by_lib: HashMap<&str, Vec<(&str, i64)>> = HashMap::new();
    for &key in keys {
        if let Some((lib, id)) = key.rsplit_once('#')
            && let Ok(id) = id.parse::<i64>()
        {
            by_lib.entry(lib).or_default().push((key, id));
        }
    }
    let mut out = HashMap::new();
    for (lib, wanted) in by_lib {
        let Some(dir) = (if is_id(lib) { dir(lib).ok() } else { Some(PathBuf::from(lib)) }) else { continue };
        let stamp: Stamp = ingest::catalog::change_files(&dir).iter().map(|f| platform::fs::modified_soon(f)).collect();
        let mut catalog = None;
        for (key, id) in wanted {
            if out.contains_key(key) {
                continue;
            }
            let known = SEEN.lock().unwrap().get_or_insert_with(HashMap::new).get(key).filter(|(s, _)| *s == stamp).map(|(_, h)| h.clone());
            let h = match known {
                Some(h) => Some(h),
                None => {
                    if catalog.is_none() {
                        catalog = Some(ingest::catalog::Catalog::open(&dir).ok());
                    }
                    let h = catalog.as_ref().and_then(|c| c.as_ref()).and_then(|c| c.source_hash(id).ok());
                    if let Some(h) = &h {
                        SEEN.lock().unwrap().get_or_insert_with(HashMap::new).insert(key.into(), (stamp.clone(), h.clone()));
                    }
                    h
                }
            };
            if let Some(h) = h {
                out.insert(key.to_string(), h);
            }
        }
    }
    out
}

/// Library part `id` moved from `from` to `to` (its folder renamed): found there now,
/// and still known as the one that was at `from`.
pub fn moved(id: &str, to: &Path) {
    FOUND.lock().unwrap().get_or_insert_with(HashMap::new).remove(id);
    found(id, to);
}

/// The libraries remembered in folder `at` (a media location being removed) forgotten
/// there: each is looked for in the media locations left the next time it is wanted, and
/// what is open from it is let go of. The folders each was seen in are kept, so an old
/// key still names it. The ids forgotten.
pub fn forget_under(at: &Path) -> Vec<String> {
    // A library's folder may be remembered as its canonical path (adopt_beside) and the
    // location by the path it was given, through a link (macOS's /var is /private/var's):
    // a folder under either is under the location.
    let real = platform::paths::canonical(at).ok().filter(|r| r != at);
    let under = |dir: &Path| platform::paths::starts_with(dir, at) || real.as_deref().is_some_and(|r| platform::paths::starts_with(dir, r));
    let gone: Vec<(String, PathBuf)> = with(|k| {
        let gone: Vec<(String, PathBuf)> = k.at.iter().filter(|(_, dir)| under(dir)).map(|(i, d)| (i.clone(), d.clone())).collect();
        for (id, _) in &gone {
            k.at.remove(id);
        }
        if !gone.is_empty() {
            save(k);
        }
        gone
    });
    FOUND.lock().unwrap().get_or_insert_with(HashMap::new).retain(|_, (dir, _)| !under(dir));
    MOVED.lock().unwrap().extend(gone.iter().cloned());
    gone.into_iter().map(|(id, _)| id).collect()
}

/// Of libraries `ids`, those in a folder beside project file `project` (in its own
/// folder, named as a library's folder is, with its id's first six digits), each noted as
/// where it is now: a project opened from a copy on another drive or share uses the
/// library beside it, not one remembered elsewhere that can still be read. A library
/// marked as a copy is not (its home wins while it is there). Only folders named for one
/// of `ids` are read: on shared storage reading a catalog fetches it whole. The ids found
/// somewhere other than where they were remembered.
pub fn adopt_beside(project: &Path, ids: &[String]) -> Vec<String> {
    let Some(dir) = project.parent() else { return vec![] };
    let Ok(rd) = std::fs::read_dir(dir) else { return vec![] };
    let names: Vec<(PathBuf, String)> = rd.flatten().filter_map(|e| Some((e.path(), e.file_name().into_string().ok()?))).collect();
    let mut out = vec![];
    for id in ids.iter().filter(|id| is_id(id)) {
        let mark = format!("_{}", &id[..6]);
        for (folder, _) in names.iter().filter(|(_, n)| n.contains(&mark)) {
            if !folder.join("catalog.db").is_file() || ingest::catalog::read_id(folder).as_deref() != Some(id.as_str()) || is_copy(folder) {
                continue;
            }
            let folder = platform::paths::canonical(folder).unwrap_or_else(|_| folder.clone());
            let was = with(|k| k.at.get(id).cloned());
            if was.as_ref() != Some(&folder) {
                {
                    let mut g = FOUND.lock().unwrap();
                    let f = g.get_or_insert_with(HashMap::new);
                    f.remove(id);
                    if let Some(was) = &was {
                        f.retain(|_, (d, _)| d != was);
                    }
                }
                found(id, &folder);
                out.push(id.clone());
            }
            break;
        }
    }
    out
}

pub fn forget(id: &str) {
    FOUND.lock().unwrap().get_or_insert_with(HashMap::new).remove(id);
    with(|k| {
        k.at.remove(id);
        k.seen.retain(|_, i| i != id);
        save(k);
    });
}

/// No library in folder `dir` and none to come back: neither it nor its catalog is
/// there, and the folder it was in is there and holds something. A library whose folder's
/// parent is empty or missing (a share's mount point with nothing mounted, a drive
/// unplugged) is away, not gone.
fn gone_from(dir: &Path) -> bool {
    !dir.join("catalog.db").exists() && dir.parent().is_some_and(|p| std::fs::read_dir(p).is_ok_and(|mut rd| rd.next().is_some()))
}

/// What is of library `id` in folder `dir`, judged as `all` judges a library it remembers.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Presence {
    /// Its catalog is there and says it is this library.
    There,
    /// Its catalog is there but can't be read just now, or the folder it was in is empty
    /// or missing: on a drive or share that is not here now.
    Away,
    /// Another library is there, or nothing is and the folder it was in is (`gone_from`).
    Deleted,
}

pub fn presence(dir: &Path, id: &str) -> Presence {
    match ingest::catalog::read_id(dir) {
        Some(there) if there == id => Presence::There,
        Some(_) => Presence::Deleted,
        None if gone_from(dir) => Presence::Deleted,
        None => Presence::Away,
    }
}

/// Every library this machine knows, by id: where each was last seen (None if it is
/// not there now; left out if the folder it was in is there, as it was deleted), and
/// every one in the media locations (which wins: it is where the
/// library is now).
/// A media location that takes this long to go through for libraries is named in the log.
const SLOW_WALK: std::time::Duration = std::time::Duration::from_secs(1);

pub fn all() -> Vec<(String, PathBuf, Option<Glance>)> {
    let mut out: std::collections::BTreeMap<String, (PathBuf, Option<Glance>)> =
        with(|k| k.at.iter().map(|(i, p)| (i.clone(), (p.clone(), None))).collect());
    // Not there, with the folder it was in there: deleted, not away on a drive; forgotten,
    // so listing never stats it again (thousands, where checks make and delete them).
    // Away, not deleted: its folder's parent is empty (a share's mount point with nothing
    // mounted), or its catalog is there and couldn't be read just now.
    let mut gone = std::collections::HashSet::new();
    for (id, (dir, g)) in out.iter_mut() {
        // On a drive that has stopped answering (unplugged, not yet given up on by the
        // system, which can take minutes): away, not looked at, nor taken for gone.
        if !platform::fs::answers_soon(dir) {
            continue;
        }
        let there = glance(dir);
        let another = there.as_ref().is_some_and(|g| &g.id != id);
        *g = there.filter(|g| &g.id == id);
        if g.is_some() {
            continue;
        }
        if another || gone_from(dir) {
            gone.insert(id.clone());
        }
    }
    if !gone.is_empty() {
        with(|k| {
            for id in &gone {
                k.at.remove(id);
            }
            k.seen.retain(|_, id| !gone.contains(id));
            save(k);
        });
        out.retain(|id, _| !gone.contains(id));
    }
    // Not the read-only locations: a library is written to, so none is in one, and they
    // are where media is only used (a converted show's twelve shares of camera files,
    // gone through folder by folder over the network at each asking, were the 24 s a
    // feature took to open: 8 s, three times).
    let locations = ingest::locations::all();
    let remembered: std::collections::HashSet<String> = out.keys().cloned().collect();
    let mut walked_in = Vec::new();
    for (name, root) in locations.at.iter().filter(|(name, _)| !locations.read_only.contains(*name)) {
        if !platform::fs::answers_soon(root) {
            eprintln!("media location {name} ({}) is not answering: passed over until it does", root.display());
            continue;
        }
        let t0 = std::time::Instant::now();
        find_libraries(root, 0, &mut |g, dir| {
            // Listed where it is used from (`dir`): where it was last found, while it is
            // there, over another folder holding it; a copy only while its home is away.
            let keep = out.get(&g.id).is_some_and(|(at, have)| have.is_some() && at != dir && (!is_copy(at) || is_copy(dir)));
            if !keep {
                if !remembered.contains(&g.id) {
                    walked_in.push((g.id.clone(), dir.to_path_buf()));
                }
                out.insert(g.id.clone(), (dir.to_path_buf(), Some(g)));
            }
        });
        // Said with the location's name: the one to mark read-only, if nothing of the
        // engine's is kept there.
        if t0.elapsed() >= SLOW_WALK {
            eprintln!("slow: looking for libraries in the media location {name} ({}) took {:.2} s; a location only read from can be marked read-only, and is not gone through", root.display(), t0.elapsed().as_secs_f64());
        }
    }
    // A library the walk found that wasn't remembered (back from a drive plugged in again,
    // or moved in): remembered where it is now, so asked for by its id (a clip played, a
    // project opened) it is found at once, as the list shows it, not after the half
    // minute in which a search by id looks again.
    for (id, dir) in walked_in {
        if out.get(&id).is_some_and(|(at, _)| *at == dir) {
            found(&id, &dir);
        }
    }
    out.into_iter().map(|(id, (dir, g))| (id, dir, g)).collect()
}

/// Libraries under `dir`, a few folders deep: a folder with a catalog is one, and not
/// looked into further; hidden folders and a NAS's snapshot and recycle folders are
/// left out (shared::passed_over).
fn find_libraries(dir: &Path, depth: usize, each: &mut dyn FnMut(Glance, &Path)) {
    if dir.join("catalog.db").is_file() {
        if let Some(g) = glance(dir) {
            each(g, dir);
        }
        return;
    }
    if depth >= 6 {
        return;
    }
    let Ok(rd) = std::fs::read_dir(dir) else { return };
    for e in rd.flatten() {
        if !shared::passed_over(&e.file_name().to_string_lossy()) && e.file_type().is_ok_and(|t| t.is_dir()) {
            find_libraries(&e.path(), depth + 1, each);
        }
    }
}

/// Whether a library is kept in `dir` or a folder under it, as deep as libraries are
/// looked for; the first found answers.
pub fn any_in(dir: &Path) -> bool {
    fn look(dir: &Path, depth: usize) -> bool {
        if dir.join("catalog.db").is_file() {
            return true;
        }
        if depth >= 6 {
            return false;
        }
        let Ok(rd) = std::fs::read_dir(dir) else { return false };
        rd.flatten().any(|e| !shared::passed_over(&e.file_name().to_string_lossy()) && e.file_type().is_ok_and(|t| t.is_dir()) && look(&e.path(), depth + 1))
    }
    look(dir, 0)
}

/// A media key as kept: the library by its id.
pub fn canonical_key(key: &str) -> Result<String> {
    let (lib, media) = key.rsplit_once('#').ok_or_else(|| anyhow!(tx!("media key {key:?} is not <library>#<media id>")))?;
    Ok(format!("{}#{media}", id(lib)?))
}

/// A key kept as given when its library can't be found yet: playing it says why.
pub fn canonical_or_given(key: String) -> String {
    canonical_key(&key).unwrap_or(key)
}

/// A clip's tracks property (`editbrain.tracks`, a list of {media, channel, ...}) with
/// every media key in its kept form.
pub fn canonical_tracks(tracks: &mut Value) {
    for t in tracks.as_array_mut().into_iter().flatten() {
        if let Some(m) = t.get("media").and_then(Value::as_str).map(String::from) {
            t["media"] = canonical_or_given(m).into();
        }
    }
}

/// JSON object of properties with a clip's tracks property in its kept form.
pub fn canonical_props(json: &str) -> String {
    let Ok(mut v) = serde_json::from_str::<Value>(json) else { return json.into() };
    match v.get_mut(timeline::clip::TRACKS) {
        Some(t) => {
            canonical_tracks(t);
            v.to_string()
        }
        None => json.into(),
    }
}

/// One part of a library: a folder with a catalog of its own. A library from before parts
/// is its own only part, written by whichever machine has it.
#[derive(Clone, Debug)]
pub struct Part {
    pub id: String,
    pub dir: PathBuf,
    /// The library it belongs to: its first part's id.
    pub library: String,
    /// The machine writing it (None for a library from before parts).
    pub machine: Option<String>,
    /// Its number among that machine's parts, from 1.
    pub number: u32,
    pub online: bool,
}

/// The files `parts` use where they are, outside every part's own folder, by folder: from
/// the catalogs alone (no drive touched). (folder, its files).
pub fn outside(parts: &[Part]) -> std::collections::BTreeMap<PathBuf, Vec<PathBuf>> {
    let mut by: std::collections::BTreeMap<PathBuf, Vec<PathBuf>> = Default::default();
    for p in parts {
        for f in outside_own(&p.dir).iter() {
            if !parts.iter().any(|q| f.starts_with(&q.dir)) {
                by.entry(f.parent().map(Path::to_path_buf).unwrap_or_default()).or_default().push(f.clone());
            }
        }
    }
    by
}

/// The files the part in `dir` uses outside its own folder, kept while its catalog is
/// as it was (a feature's catalog on a NAS, read whole at each asking, was seconds of
/// each time its library was shown).
fn outside_own(dir: &Path) -> std::sync::Arc<Vec<PathBuf>> {
    type Kept = HashMap<PathBuf, (Vec<Option<std::time::SystemTime>>, std::sync::Arc<Vec<PathBuf>>)>;
    static KEPT: Mutex<Option<Kept>> = Mutex::new(None);
    let stamp = glance_stamp(dir);
    if let Some((s, files)) = KEPT.lock().unwrap().get_or_insert_with(HashMap::new).get(dir)
        && *s == stamp
    {
        return files.clone();
    }
    let files: Vec<PathBuf> = ingest::catalog::glance(dir).map(|g| g.files).unwrap_or_default().into_iter().filter(|f| !f.starts_with(dir)).collect();
    let files = std::sync::Arc::new(files);
    KEPT.lock().unwrap().get_or_insert_with(HashMap::new).insert(dir.to_path_buf(), (stamp, files.clone()));
    files
}

fn part_of(id: &str, dir: &Path, g: Option<&Glance>) -> Part {
    let info = g.map(|g| &g.info);
    Part {
        id: id.into(),
        dir: dir.into(),
        library: info.and_then(|i| i.get("part_of").cloned()).unwrap_or_else(|| id.into()),
        machine: info.and_then(|i| i.get("machine").cloned()),
        number: info.and_then(|i| i.get("part").and_then(|n| n.parse().ok())).unwrap_or(1),
        online: g.is_some(),
    }
}

/// Every part this machine knows (as `all` finds them).
pub fn parts() -> Vec<Part> {
    all().iter().map(|(id, dir, g)| part_of(id, dir, g.as_ref())).collect()
}

/// The library part `part` (an id or a folder) belongs to: the id of its first part.
pub fn library_of(part: &str) -> Result<String> {
    let id = id(part)?;
    let dir = dir(&id)?;
    Ok(part_of(&id, &dir, glance(&dir).as_ref()).library)
}

/// The parts of library `library`, this machine's own first and by number.
pub fn parts_of(library: &str) -> Vec<Part> {
    let mut ps: Vec<Part> = parts().into_iter().filter(|p| p.library == library).collect();
    sort_parts(&mut ps);
    ps
}

/// Every library's parts at once, each in parts_of's order: for listing them all without
/// going through every part for each.
/// Of the libraries `all` found: a listing has them already, and does not look at every
/// library a second time.
pub fn parts_by_library_among(all: &[(String, PathBuf, Option<Glance>)]) -> std::collections::HashMap<String, Vec<Part>> {
    let mut by: std::collections::HashMap<String, Vec<Part>> = std::collections::HashMap::new();
    for p in all.iter().map(|(id, dir, g)| part_of(id, dir, g.as_ref())) {
        by.entry(p.library.clone()).or_default().push(p);
    }
    for ps in by.values_mut() {
        sort_parts(ps);
    }
    by
}

/// This machine's parts first, then by machine and number.
fn sort_parts(ps: &mut [Part]) {
    let me = &crate::machine::this().name;
    ps.sort_by_key(|p| (p.machine.as_ref() != Some(me), p.machine.clone(), p.number));
}

#[cfg(test)]
mod walk_tests {
    use super::*;

    /// A library taken out of every location and asked for by its id there (not found),
    /// then put back: once a walk of the locations lists it, it is found by its id at once,
    /// not after the half minute a search by id waits to look again.
    #[test]
    fn a_library_back_in_a_location_is_found_by_its_id_once_listed() {
        let base = std::env::temp_dir().join(format!("eb-walk-found-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&base);
        let (loc, out) = (base.join("loc"), base.join("out"));
        std::fs::create_dir_all(&loc).unwrap();
        std::fs::create_dir_all(&out).unwrap();
        TEST_FILE.set(base.join("libraries.json")).unwrap();
        let mut l = ingest::locations::Locations::default();
        l.put("walk-test", loc.clone());
        ingest::locations::set(l);
        let home = loc.join("lib");
        std::fs::create_dir_all(&home).unwrap();
        // Something else beside it, so its going is a library taken away (forgotten), not a
        // drive unplugged (gone_from).
        std::fs::write(loc.join("beside.txt"), b"x").unwrap();
        let id = id_at(&home).unwrap();
        assert!(all().iter().any(|(i, _, _)| *i == id), "listed in its location");
        // Taken out of every location: forgotten, and not found by its id.
        std::fs::rename(&home, out.join("lib")).unwrap();
        assert!(!all().iter().any(|(i, _, _)| *i == id), "not listed while away");
        assert!(find_dir(&id).is_err(), "not found by its id while away");
        // Back: listed, and found by its id at once.
        std::fs::rename(out.join("lib"), &home).unwrap();
        assert!(all().iter().any(|(i, _, _)| *i == id), "listed again");
        let at = find_dir(&id).expect("found by its id right after it is listed");
        assert_eq!(platform::paths::canonical(&at).unwrap(), platform::paths::canonical(&home).unwrap());
        let _ = std::fs::remove_dir_all(&base);
    }
}
