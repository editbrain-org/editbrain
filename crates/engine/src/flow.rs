//! Optical flow for speed changes (docs/speed-spec.md, step 5): a retimed item set to
//! Optical flow plays from a picture file of its own frames, made in the background from
//! its clip by python/flow_worker.py (RIFE, or FILM for large motion), in the open
//! project's render folder (`flow/<name>.mov`, DNxHR HQX at the sequence's rate). Until
//! the file is made the item shows the nearest frame.
//!
//! The files are renders: in the render cache (renders.rs reads them with the rest), the
//! render bar says an item waiting for its file is queued or rendering and one played from
//! it rendered, a sequence claims the files its cut plays (so a clean-up never takes one in
//! use, and one let go of stays as recent, for undo), and RenderTimeline makes those of its
//! range first. Made in the background as renders are (only when asked for with background
//! rendering off).
//!
//! A file holds the item's frames and, where a transition plays into its handles, those
//! too. An item played backwards has its file made forwards (the clip is read forwards)
//! and plays it backwards. A file is named by every frame's place in its clip, the clip,
//! the way of making them and the sequence's rate; so a trim, another speed or another
//! transition asks for a new one and undo finds the old one again. Playback (playback.rs)
//! asks `made` for each such item and notes the ones it lacks (`want`); the controller's
//! tick calls `follow`, which makes one at a time while nothing plays (held still while
//! something does, as passes are) and says when one is made, so what plays is built again.

use std::collections::HashMap;
use std::io::{BufRead, BufReader, Write};
use std::path::{Path, PathBuf};
use std::process::{Child, Command, Stdio};
use std::sync::mpsc::{Receiver, channel};
use std::sync::{Arc, Mutex};

use cache::clip::Clip;
use transport::pacer::Timed;

/// Bumped when what a file holds changes, so old ones are not used.
const VERSION: &str = "flow2";

/// A file to make: its name, the clip's file, each output frame's place in the clip (in
/// its frames, never going backwards), the sequence's rate and the way.
#[derive(Clone)]
pub struct Wanted {
    pub name: String,
    pub path: PathBuf,
    pub at: Vec<f64>,
    pub rate: (i64, i64),
    pub method: &'static str,
}

/// An item playing from a file, or waiting for one, in what a sequence plays: its file's
/// name, its track, the timeline frames [from, to) it covers (handles a transition plays
/// counted) and whether the file is made.
#[derive(Clone, Debug, PartialEq)]
pub struct Use {
    pub name: String,
    pub track: u64,
    pub from: i64,
    pub to: i64,
    pub made: bool,
}

struct Making {
    name: String,
    child: Child,
    lines: Receiver<String>,
    held: bool,
    out: PathBuf,
    error: Option<String>,
}

#[derive(Default)]
struct State {
    dirs: Vec<PathBuf>,
    made: HashMap<String, PathBuf>,
    open: HashMap<PathBuf, Arc<Clip>>,
    /// In the order they are made; asked for (RenderTimeline) first.
    wanted: Vec<(Wanted, bool)>,
    failed: HashMap<String, String>,
    making: Option<Making>,
    done: usize,
}

static STATE: Mutex<Option<State>> = Mutex::new(None);

fn with<T>(f: impl FnOnce(&mut State) -> T) -> T {
    let mut g = STATE.lock().unwrap_or_else(|e| e.into_inner());
    f(g.get_or_insert_with(State::default))
}

/// "rife" or "film" for an item's way of making frames, if it is optical flow.
pub fn method(frames: timeline::speed::Frames) -> Option<&'static str> {
    match frames {
        timeline::speed::Frames::Flow => Some("rife"),
        timeline::speed::Frames::FlowLarge => Some("film"),
        _ => None,
    }
}

/// The place in its clip (in the clip's frames) of each of a timed piece's frames from
/// `from` to `to` (0 is its first; before it and past its length are its handles).
pub fn places(t: &Timed, from: i64, to: i64) -> Vec<f64> {
    (from..to).map(|k| (t.start + t.offset(k * t.frame)) as f64 / t.clip_frame as f64).collect()
}

/// A file's name: the hash of what makes its frames.
pub fn name(clip: &Clip, at: &[f64], method: &str, rate: (i64, i64)) -> String {
    let mut h = blake3::Hasher::new();
    h.update(format!("{VERSION}|{}|{}|{method}|{}/{}|", clip.key, clip.path.display(), rate.0, rate.1).as_bytes());
    for x in at {
        h.update(&x.to_le_bytes());
    }
    h.finalize().to_hex()[..32].to_string()
}

fn file_in(dir: &Path, name: &str) -> PathBuf {
    dir.join("flow").join(format!("{name}.mov"))
}

/// The render folders of the open project (the render cache's), where files go and are
/// found. Another project's: everything known of the last one let go of (the file being
/// made for it stopped).
pub fn set_dirs(dirs: &[PathBuf]) {
    with(|s| {
        if s.dirs == dirs {
            return;
        }
        if let Some(mut m) = s.making.take() {
            let _ = m.child.kill();
            let _ = m.child.wait();
            let _ = std::fs::remove_file(m.out.with_extension("mov.part.mov"));
        }
        let done = s.done;
        *s = State { dirs: dirs.to_vec(), done, ..State::default() };
    })
}

/// The made file's clip for `name`, opened once (at the clip's own size), if it is made.
pub fn made(name: &str, size: (u32, u32), rate: media::time::Rate, id: impl FnOnce() -> i64) -> Option<Arc<Clip>> {
    with(|s| {
        // One deleted since (by hand, or a clean-up elsewhere): not made.
        if let Some(p) = s.made.get(name).cloned()
            && !p.exists()
        {
            s.made.remove(name);
            s.open.remove(&p);
        }
        let path = match s.made.get(name) {
            Some(p) => p.clone(),
            None => {
                let p = s.dirs.iter().map(|d| file_in(d, name)).find(|p| p.exists())?;
                s.made.insert(name.to_string(), p.clone());
                p
            }
        };
        if let Some(c) = s.open.get(&path) {
            return Some(c.clone());
        }
        match crate::renders::open(&path, id(), rate, size) {
            Ok(c) => {
                let c = Arc::new(c);
                s.open.insert(path, c.clone());
                Some(c)
            }
            Err(e) => {
                eprintln!("optical flow {}: {e:#}", path.display());
                None
            }
        }
    })
}

/// A file playback wants and there isn't (once failed, not asked for again this run).
pub fn want(w: Wanted) {
    with(|s| {
        let busy = s.making.as_ref().is_some_and(|m| m.name == w.name);
        if !busy && !s.made.contains_key(&w.name) && !s.failed.contains_key(&w.name) && !s.wanted.iter().any(|(x, _)| x.name == w.name) {
            s.wanted.push((w, false));
        }
    })
}

/// Files asked for (RenderTimeline over where they play): made next, in the order given,
/// with background rendering off too. How many of them are still to make.
pub fn hurry(names: &[String]) -> usize {
    with(|s| {
        let (mut asked, rest): (Vec<_>, Vec<_>) = s.wanted.drain(..).partition(|(w, _)| names.contains(&w.name));
        asked.sort_by_key(|(w, _)| names.iter().position(|n| *n == w.name));
        for a in &mut asked {
            a.1 = true;
        }
        let n = asked.len() + usize::from(s.making.as_ref().is_some_and(|m| names.contains(&m.name)));
        s.wanted = asked.into_iter().chain(rest).collect();
        n
    })
}

/// The file being made now, if one is.
pub fn making() -> Option<String> {
    with(|s| s.making.as_ref().map(|m| m.name.clone()))
}

/// Every file made or found, by name (for the render cache).
pub fn made_files() -> Vec<(String, PathBuf)> {
    with(|s| s.made.iter().map(|(n, p)| (n.clone(), p.clone())).collect())
}

/// A file the render cache let go of (deleted): no longer made, nor open.
pub fn forget(path: &Path) {
    with(|s| {
        s.made.retain(|_, p| p != path);
        s.open.remove(path);
    })
}

/// The made files opened for playing let go of (the project closed): opened again when
/// next played. One being made keeps what it has.
pub fn let_go() {
    with(|s| s.open.clear())
}

/// What it is doing, for the status: (files left to make, made this run, the one being made
/// held or not, the last failure).
pub fn status() -> (usize, usize, bool, Option<String>) {
    with(|s| (s.wanted.len() + usize::from(s.making.is_some()), s.done, s.making.as_ref().is_some_and(|m| m.held), s.failed.values().last().cloned()))
}

/// The worker's command line: EDITBRAIN_FLOW_WORKER (checks), else the flow venv's Python
/// running python/flow_worker.py beside the engine; None until scripts/flow_setup.sh ran.
fn worker() -> Option<Vec<String>> {
    if let Ok(w) = std::env::var("EDITBRAIN_FLOW_WORKER")
        && !w.trim().is_empty()
    {
        return Some(w.split_whitespace().map(String::from).collect());
    }
    let data = platform::paths::data_home();
    let home = std::env::var("EDITBRAIN_FLOW").map(PathBuf::from).unwrap_or_else(|_| data.join("editbrain/flow"));
    let python = platform::paths::venv_python(&home.join("venv"));
    let exe = std::env::current_exe().ok()?;
    let script = exe.ancestors().map(|a| a.join("python/flow_worker.py")).find(|p| p.exists())?;
    python.exists().then(|| vec![python.display().to_string(), script.display().to_string()])
}

/// What a tick of `follow` did.
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub struct Followed {
    /// A file was made (or found): what plays is built again.
    pub made: bool,
    /// One started or stopped: the render bar says so.
    pub changed: bool,
}

/// The controller's tick: the file being made followed (held while `moving`), the next
/// one started while nothing plays (only those asked for unless `background`), in the
/// render folders (`set_dirs`).
pub fn follow(moving: bool, background: bool) -> Followed {
    let made = |made| Followed { made, changed: true };
    let mut g = STATE.lock().unwrap_or_else(|e| e.into_inner());
    let s = g.get_or_insert_with(State::default);
    let next = s.wanted.iter().position(|(_, asked)| background || *asked);
    if s.making.is_none() && (next.is_none() || moving) {
        return Followed::default();
    }
    if let Some(m) = s.making.as_mut() {
        if moving != m.held {
            let sig = if moving { platform::process::Signal::Stop } else { platform::process::Signal::Continue };
            let _ = platform::process::signal_tree(m.child.id(), sig);
            m.held = moving;
        }
        let mut finished = None;
        while let Ok(line) = m.lines.try_recv() {
            let Ok(v) = serde_json::from_str::<serde_json::Value>(&line) else { continue };
            if let Some(e) = v.get("error").and_then(|e| e.as_str()) {
                m.error = Some(e.to_string());
            } else if v.get("finished").is_some() {
                finished = Some(true);
            }
        }
        let ended = matches!(m.child.try_wait(), Ok(Some(_)));
        if finished.is_none() && !ended {
            return Followed::default();
        }
        let m = s.making.take().expect("being made");
        let ok = finished.is_some() && m.out.exists();
        if ok {
            s.made.insert(m.name.clone(), m.out.clone());
            s.done += 1;
        } else {
            let why = m.error.unwrap_or_else(|| "the optical flow worker stopped".into());
            eprintln!("optical flow {}: {why}", m.name);
            s.failed.insert(m.name.clone(), why);
        }
        return made(ok);
    }
    // Start the next, in the first render folder.
    let Some(dir) = s.dirs.first().cloned() else { return Followed::default() };
    let Some(cmd) = worker() else { return Followed::default() };
    // One made already (an earlier run, another machine on shared storage): used.
    let dirs = s.dirs.clone();
    let found = |n: &str| dirs.iter().map(|d| file_in(d, n)).find(|p| p.exists());
    let before = s.wanted.len();
    let mut kept = Vec::new();
    for (w, asked) in std::mem::take(&mut s.wanted) {
        match found(&w.name) {
            Some(p) => {
                s.made.insert(w.name, p);
            }
            None => kept.push((w, asked)),
        }
    }
    s.wanted = kept;
    if s.wanted.len() != before {
        return made(true);
    }
    let Some(i) = next else { return Followed::default() };
    let (w, _) = s.wanted.remove(i);
    let name = w.name.clone();
    let out = file_in(&dir, &name);
    if let Some(parent) = out.parent() {
        let _ = std::fs::create_dir_all(parent);
    }
    let job = serde_json::json!({"path": w.path, "at": w.at, "out": out, "rate": [w.rate.0, w.rate.1], "method": w.method});
    let h = platform::process::Helper { die_with_parent: true, ..Default::default() };
    let mut c = Command::new(&cmd[0]);
    c.env(text::LANGUAGE_ENV, text::language());  // it says its stages and what goes wrong in the engine's language
    c.args(&cmd[1..]);
    platform::process::helper(&mut c, h);
    c.stdin(Stdio::piped()).stdout(Stdio::piped()).stderr(Stdio::inherit());
    let child = platform::process::spawn(&mut c, h);
    let mut child = match child {
        Ok(c) => c,
        Err(e) => {
            s.failed.insert(name, format!("couldn't start the optical flow worker: {e}"));
            return made(false);
        }
    };
    if let Some(mut stdin) = child.stdin.take() {
        let _ = writeln!(stdin, "{job}");
    }
    let (tx, rx) = channel();
    if let Some(out) = child.stdout.take() {
        std::thread::spawn(move || {
            for line in BufReader::new(out).lines().map_while(Result::ok) {
                if tx.send(line).is_err() {
                    break;
                }
            }
        });
    }
    s.making = Some(Making { name, child, lines: rx, held: false, out, error: None });
    made(false)
}
