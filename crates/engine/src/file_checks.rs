//! Check files: whether a library's media is where the library keeps it, looked at when
//! asked (CheckFiles) and not before.
//!
//! Looking is the slow part of a library on shared storage: its media can be spread over
//! hundreds of folders, and storage that answers one request at a time is slow for
//! everything else while they are listed. So it runs on a thread of its own, one library
//! at a time: each folder the media is in is listed once (never a file at a time); after
//! each folder it waits as long as that folder took, within limits, so whatever else
//! reads the same storage gets its turn; and it waits while the picture moves. Status
//! says how far it has got (`file_check`), and it can be stopped.
//!
//! What a check found is kept on this machine (whether a file is there is a fact about
//! this machine's drives, not the project's): `<cache>/editbrain/file-checks/<library>.json`,
//! {"at" (seconds since 1970), "files", "folders", "missing": [media key]}.

use text::tx;
use std::collections::{BTreeMap, BTreeSet, HashSet};
use std::ffi::OsString;
use std::path::{Path, PathBuf};
use std::sync::Mutex;
use std::sync::atomic::{AtomicBool, Ordering};
use std::time::{Duration, Instant};

use anyhow::{Result, ensure};
use api::v1;
use serde_json::{Value, json};

use super::Controller;

/// The longest and the shortest wait after one folder.
const MOST_PAUSE: Duration = Duration::from_millis(500);
const LEAST_PAUSE: Duration = Duration::from_millis(10);
/// How often a check waiting for the picture to stop looks again.
const PLAYING_WAIT: Duration = Duration::from_millis(250);

/// The check that is going.
#[derive(Clone, Default)]
struct Going {
    library: String,
    name: String,
    done: usize,
    total: usize,
    missing: usize,
}

#[derive(Default)]
struct State {
    going: Option<Going>,
    /// The last check that ended: {"library", "name", "found" (null when stopped or
    /// failed), "error"}.
    ended: Option<Value>,
}

static STATE: Mutex<State> = Mutex::new(State { going: None, ended: None });
static STOP: AtomicBool = AtomicBool::new(false);
static MOVING: AtomicBool = AtomicBool::new(false);

/// The checking thread told whether the picture moves: it waits while it does.
pub(super) fn set_moving(moving: bool) {
    MOVING.store(moving, Ordering::Relaxed);
}

/// What a check found.
#[derive(Debug, PartialEq)]
struct Found {
    files: usize,
    folders: usize,
    missing: BTreeSet<String>,
}

fn folder() -> PathBuf {
    shared::cache_root().join("file-checks")
}

/// Where the last check of `library` (its id, or its folder) is kept.
fn path_of(library: &str) -> PathBuf {
    let base = Path::new(library.trim_end_matches(['/', '\\'])).file_name().map(|n| n.to_string_lossy().into_owned()).unwrap_or_default();
    folder().join(ingest::names::file_name(&format!("{base}.json"), "library.json"))
}

/// What the last check of `library` found, if it was ever checked here.
pub(super) fn last(library: &str) -> Option<Value> {
    let got: Value = serde_json::from_slice(&std::fs::read(path_of(library)).ok()?).ok()?;
    got.is_object().then_some(got)
}

fn keep(library: &str, found: &Found, at: i64) -> Result<()> {
    std::fs::create_dir_all(folder())?;
    let path = path_of(library);
    let part = path.with_extension("json.part");
    std::fs::write(&part, json!({"at": at, "files": found.files, "folders": found.folders, "missing": found.missing}).to_string())?;
    std::fs::rename(&part, &path)?;
    Ok(())
}

/// `files` (media key, path) looked for, a folder at a time; None if `stopped` said so
/// part way. `said(done, total, missing)` after each folder; `list` a folder's names
/// (None: the folder gone, or its drive not here: none of its files are there); `took`
/// how long the listing just made took.
fn look(
    files: &[(String, PathBuf)],
    playing: &dyn Fn() -> bool,
    stopped: &dyn Fn() -> bool,
    said: &mut dyn FnMut(usize, usize, usize),
    list: &mut dyn FnMut(&Path) -> (Option<HashSet<OsString>>, Duration),
    sleep: &mut dyn FnMut(Duration),
) -> Option<Found> {
    let mut by_folder: BTreeMap<PathBuf, Vec<(&String, OsString)>> = BTreeMap::new();
    for (key, path) in files {
        by_folder.entry(path.parent().map(Path::to_path_buf).unwrap_or_default()).or_default().push((key, path.file_name().map(OsString::from).unwrap_or_default()));
    }
    let total = by_folder.len();
    let mut missing = BTreeSet::new();
    for (done, (place, wanted)) in by_folder.iter().enumerate() {
        while playing() && !stopped() {
            sleep(PLAYING_WAIT);
        }
        if stopped() {
            return None;
        }
        let (names, took) = list(place);
        for (key, name) in wanted {
            if !names.as_ref().is_some_and(|n| n.contains(name)) {
                missing.insert((*key).clone());
            }
        }
        said(done + 1, total, missing.len());
        // Its turn given back: as long as this folder took, within limits.
        sleep(took.clamp(LEAST_PAUSE, MOST_PAUSE));
    }
    Some(Found { files: files.len(), folders: total, missing })
}

/// A folder's names, and how long listing it took.
fn list_folder(place: &Path) -> (Option<HashSet<OsString>>, Duration) {
    let t0 = Instant::now();
    let names = std::fs::read_dir(place).ok().map(|rd| rd.flatten().map(|e| e.file_name()).collect());
    (names, t0.elapsed())
}

/// The whole library `part` belongs to and the name it is said by: its project's, else
/// its folder's.
fn named(part: &str) -> Result<(String, String)> {
    let id = crate::libraries::id(part)?;
    let dir = crate::libraries::dir(&id)?;
    let whole = crate::libraries::library_of(&id)?;
    let project = crate::libraries::glance(&dir).and_then(|g| g.info.get("project_name").cloned()).filter(|n| !n.is_empty());
    Ok((whole, project.unwrap_or_else(|| dir.file_name().map(|n| n.to_string_lossy().into_owned()).unwrap_or_else(|| id.clone()))))
}

/// One check, on its thread: the parts' media listed from their catalogs, looked for,
/// and what was found kept.
fn run(parts: &[String]) -> Value {
    let named = named(&parts[0]);
    let (whole, name) = named.as_ref().map(|(w, n)| (w.clone(), n.clone())).unwrap_or_else(|_| (parts[0].clone(), parts[0].clone()));
    if let Some(g) = STATE.lock().unwrap().going.as_mut() {
        (g.library, g.name) = (whole.clone(), name.clone());
    }
    let found = (|| -> Result<Option<Found>> {
        named?;
        let mut files = Vec::new();
        for part in parts {
            let listed = super::list_media(&v1::ListMedia { library: part.clone(), as_kept: true, ..Default::default() })?;
            files.extend(listed.media.into_iter().map(|m| (m.key, PathBuf::from(m.path))));
        }
        let mut said = |done: usize, total: usize, missing: usize| {
            if let Some(g) = STATE.lock().unwrap().going.as_mut() {
                (g.done, g.total, g.missing) = (done, total, missing);
            }
        };
        let found = look(&files, &|| MOVING.load(Ordering::Relaxed), &|| STOP.load(Ordering::Relaxed), &mut said, &mut list_folder, &mut |d| std::thread::sleep(d));
        if let Some(f) = &found {
            keep(&whole, f, crate::media_moves::chrono_now())?;
        }
        Ok(found)
    })();
    match found {
        Ok(f) => json!({"library": whole, "name": name, "found": f.map(|f| json!({"files": f.files, "folders": f.folders, "missing": f.missing})), "error": ""}),
        Err(e) => json!({"library": whole, "name": name, "found": null, "error": format!("{e:#}")}),
    }
}

impl Controller {
    /// CheckFiles.
    pub(super) fn check_files(&mut self, c: &v1::CheckFiles) -> Result<(u64, String)> {
        let mut st = STATE.lock().unwrap();
        if c.stop {
            let was = st.going.is_some();
            STOP.store(was, Ordering::Relaxed);
            return Ok((0, json!({"started": false, "stopping": was}).to_string()));
        }
        ensure!(!c.libraries.is_empty(), tx!("name the library to check (a part's id or folder; several for a library's parts)"));
        if st.going.is_some() {
            return Ok((0, json!({"started": false, "stopping": false}).to_string()));
        }
        STOP.store(false, Ordering::Relaxed);
        st.going = Some(Going { library: c.libraries[0].clone(), ..Going::default() });
        st.ended = None;
        drop(st);
        let parts = c.libraries.clone();
        let started = std::thread::Builder::new().name("check files".into()).spawn(move || {
            let ended = run(&parts);
            let mut st = STATE.lock().unwrap();
            st.ended = Some(ended);
            st.going = None;
        });
        if let Err(e) = started {
            STATE.lock().unwrap().going = None;
            return Err(e.into());
        }
        Ok((0, json!({"started": true, "stopping": false}).to_string()))
    }

    /// GetFileCheck's answer.
    pub(super) fn file_check_json(&self, library: &str) -> Value {
        let st = STATE.lock().unwrap();
        let going = st.going.as_ref().map(|g| json!({"library": g.library, "name": g.name, "done": g.done, "total": g.total, "missing": g.missing}));
        json!({"last": if library.is_empty() { None } else { last(library) }, "going": going, "ended": st.ended})
    }

    /// The check that is going, for status.
    pub(super) fn file_check_progress(&self) -> Option<v1::FileCheckProgress> {
        STATE.lock().unwrap().going.as_ref().map(|g| v1::FileCheckProgress { library: g.library.clone(), name: g.name.clone(), done: g.done as u64, total: g.total as u64, missing: g.missing as u64 })
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn files() -> Vec<(String, PathBuf)> {
        let mut files = Vec::new();
        for d in 0..3 {
            for n in 0..40 {
                files.push((format!("lib#{}", d * 100 + n), PathBuf::from(format!("/media/day{d}/clip{n}.mov"))));
            }
        }
        files.push(("lib#900".into(), "/media/gone/clip.mov".into()));
        files.push(("lib#901".into(), "/media/gone/other.mov".into()));
        files
    }

    /// The folders as a drive would list them: day0 to day2 with their clips but
    /// day0's clip5, and no folder "gone".
    fn listing(place: &Path, took: Duration) -> (Option<HashSet<OsString>>, Duration) {
        let day = place.file_name().unwrap().to_string_lossy().into_owned();
        if !day.starts_with("day") {
            return (None, took);
        }
        (Some((0..40).filter(|n| !(day == "day0" && *n == 5)).map(|n| OsString::from(format!("clip{n}.mov"))).collect()), took)
    }

    #[test]
    fn a_folder_at_a_time() {
        let files = files();
        let (mut listed, mut slept, mut said) = (Vec::new(), Vec::new(), Vec::new());
        let found = look(
            &files,
            &|| false,
            &|| false,
            &mut |d, t, m| said.push((d, t, m)),
            &mut |p| {
                listed.push(p.to_path_buf());
                listing(p, Duration::from_millis(200))
            },
            &mut |d| slept.push(d),
        )
        .unwrap();
        // 122 files in 4 folders: each folder listed once.
        assert_eq!(listed.len(), 4);
        assert_eq!(listed.iter().collect::<HashSet<_>>().len(), 4);
        // A file not in its folder is missing, and a folder that is gone is missing whole.
        assert_eq!(found, Found { files: 122, folders: 4, missing: ["lib#5", "lib#900", "lib#901"].map(String::from).into() });
        // It says how far it has got after each folder, and waits as long as the folder took.
        assert_eq!(said.iter().map(|s| s.0).collect::<Vec<_>>(), [1, 2, 3, 4]);
        assert_eq!(said[3], (4, 4, 3));
        assert_eq!(slept, [Duration::from_millis(200); 4]);
    }

    #[test]
    fn the_wait_after_a_folder_has_limits() {
        let files = files();
        let mut slept = Vec::new();
        look(&files[..40], &|| false, &|| false, &mut |_, _, _| {}, &mut |p| listing(p, Duration::from_secs(30)), &mut |d| slept.push(d));
        assert_eq!(slept, [MOST_PAUSE]);
        slept.clear();
        look(&files[..40], &|| false, &|| false, &mut |_, _, _| {}, &mut |p| listing(p, Duration::ZERO), &mut |d| slept.push(d));
        assert_eq!(slept, [LEAST_PAUSE]);
    }

    #[test]
    fn it_waits_while_the_picture_moves_and_stops_when_asked() {
        let files = files();
        let plays = std::cell::RefCell::new(vec![false, true, true, true]);
        let (mut listed, mut waits) = (0, Vec::new());
        look(&files[..40], &|| plays.borrow_mut().pop().unwrap_or(false), &|| false, &mut |_, _, _| {}, &mut |p| {
            listed += 1;
            listing(p, Duration::ZERO)
        }, &mut |d| waits.push(d));
        // Playing, it waits, and looks once play has stopped.
        assert_eq!(&waits[..3], [PLAYING_WAIT; 3]);
        assert_eq!(listed, 1);
        // Asked to stop, it stops part way and finds nothing.
        let asked = std::cell::Cell::new(0);
        let mut listed = 0;
        let got = look(
            &files,
            &|| false,
            &|| {
                asked.set(asked.get() + 1);
                asked.get() > 3
            },
            &mut |_, _, _| {},
            &mut |p| {
                listed += 1;
                listing(p, Duration::ZERO)
            },
            &mut |_| {},
        );
        assert!(got.is_none() && listed < 4);
    }

    #[test]
    fn a_check_is_kept_under_the_library_s_name() {
        assert_eq!(path_of("lib-1a2b").file_name().unwrap(), "lib-1a2b.json");
        assert_eq!(path_of("/mnt/media/MyFilm_59a60d_edit1/").file_name().unwrap(), "MyFilm_59a60d_edit1.json");
    }
}
