//! Passes (docs/tracking-particles-spec.md, "the Pass primitive"): background jobs that
//! work over a clip's frames one by one, carrying their state from frame to frame, and
//! write what they find into a track annotation on the clip (timeline::tracks).
//!
//! The work runs in a worker process (python/pass_worker.py, in the face finder's venv,
//! which has OpenCV; EDITBRAIN_PASS_WORKER, a command line, stands in for checks), so a
//! tracker's heavy lifting never touches the engine. It is told what to do in one line
//! of JSON on its stdin ({"kind", "path", "from", "to", "params", "start", "checkpoint"})
//! and answers a line of JSON for each frame ({"frame", "s": [values...]}), now and then
//! {"checkpoint": {"frame", "state"}} (where a later run may pick up), {"total": n},
//! {"error": "..."} and finally {"done": true}.
//!
//! The engine holds it still (SIGSTOP) while a monitor plays and lets it go again when
//! play stops, so tracking never steals the picture's time. When it ends, or is
//! stopped, what it found is written into its track as one undo step, replacing the
//! samples of the frames it covered; until then Track reads them from here. Its recipe
//! (kind, params, range) is kept on the track. Checkpoints are kept here by track, for
//! the engine's life: a new run starts from the nearest one before its first frame
//! (after it, going back).

use text::tx;
use std::collections::{BTreeMap, HashMap};
use std::io::{BufRead, BufReader, Write};
use std::path::PathBuf;
use std::process::{Child, Command, Stdio};
use std::sync::mpsc::{Receiver, channel};

use anyhow::{Context, Result, anyhow, bail, ensure};
use platform::process::Signal;
use api::v1;
use serde_json::{Value, json};
use timeline::tracks;

pub const KINDS: [&str; 7] = ["point", "plane", "constant", "solve", "learned", "segment", "stabilize"];
/// Passes kept in Status once ended.
const ENDED_KEPT: usize = 16;

pub struct Job {
    pub id: u64,
    pub kind: String,
    pub clip: u64,
    pub track: u64,
    pub from: i64,
    pub to: i64,
    pub state: &'static str,
    pub done: i64,
    pub at: i64,
    pub note: String,
    pub recipe: Value,
    child: Option<Child>,
    lines: Option<Receiver<String>>,
    /// What it has found so far, by frame.
    samples: BTreeMap<i64, Vec<f64>>,
    held: bool,
    written: bool,
    /// An automatic mask's run (kind "segment"): written into its source, not a track.
    pub segment: Option<crate::automask::SegmentJob>,
    started: std::time::Instant,
    /// A camera solve's folder of frames and databases (`<out>/work`, as
    /// python/solve_worker.py makes it): the worker clears it when it ends, and the
    /// engine does when it had to end the worker itself.
    work: Option<std::path::PathBuf>,
}

impl Job {
    fn total(&self) -> i64 {
        (self.to - self.from).abs() + 1
    }

    fn view(&self) -> v1::PassState {
        v1::PassState { id: self.id, kind: self.kind.clone(), clip: self.clip, track: self.track, state: self.state.into(), done: self.done, total: self.total(), at: self.at, note: self.note.clone() }
    }

    fn running(&self) -> bool {
        matches!(self.state, "running" | "held")
    }

    /// The samples found so far, as a track holds them.
    pub fn found(&self) -> tracks::Samples {
        self.samples.iter().map(|(f, v)| std::iter::once(*f as f64).chain(v.iter().copied()).collect()).collect()
    }

    fn signal(&self, sig: Signal) {
        if let Some(c) = &self.child {
            let _ = platform::process::signal_tree(c.id(), sig);
        }
    }

    /// The worker ended here and now, with everything it started (a solve runs its
    /// tools as processes of their own), and what it worked in cleared: stopped deep in
    /// a tool it does not end within the second it is given, and killed it clears
    /// nothing itself.
    fn end(&mut self) {
        self.signal(Signal::Kill);
        if let Some(mut c) = self.child.take() {
            let _ = c.kill();
            let _ = c.wait();
        }
        if let Some(w) = &self.work
            && w.file_name().is_some_and(|n| n == "work")
            && w.is_dir()
        {
            if let Err(e) = std::fs::remove_dir_all(w) {
                eprintln!("a solve's work folder {} was not cleared: {e}", w.display());
            }
        }
    }
}

#[derive(Default)]
pub struct Passes {
    pub jobs: Vec<Job>,
    next: u64,
    /// Checkpoints by track: frame -> the pass's state there.
    checkpoints: HashMap<u64, BTreeMap<i64, Value>>,
}

impl Passes {
    pub fn views(&self) -> Vec<v1::PassState> {
        self.jobs.iter().map(Job::view).collect()
    }

    /// The pass writing `track` now, if any.
    pub fn writing(&self, track: u64) -> Option<&Job> {
        self.jobs.iter().find(|j| j.track == track && j.running())
    }
}

/// The worker's command line: EDITBRAIN_PASS_WORKER, else the face finder's Python (it
/// has OpenCV and numpy) running python/pass_worker.py beside the engine; a camera solve
/// ("solve"), EDITBRAIN_SOLVE_WORKER, else the solve's own Python (COLMAP:
/// scripts/solve_setup.sh) running python/solve_worker.py.
fn worker(kind: &str) -> Result<Vec<String>> {
    let data = || platform::paths::data_home();
    // A camera solve (COLMAP) and the learned point tracker (BootsTAPIR, PyTorch) each
    // have a venv of their own, set up once.
    let own = match kind {
        "solve" => Some(("EDITBRAIN_SOLVE_WORKER", "EDITBRAIN_SOLVE", "editbrain/solve", "solve_worker.py", "the camera solve needs its tools set up once: run scripts/solve_setup.sh (COLMAP, about 150 MB)")),
        "learned" => Some(("EDITBRAIN_TRACKER_WORKER", "EDITBRAIN_TRACKER", "editbrain/tracker", "tapir_worker.py", "the learned tracker needs its tools set up once: run scripts/tracker_setup.sh (PyTorch and BootsTAPIR, about 3 GB)")),
        "segment" => Some(("EDITBRAIN_SEGMENT_WORKER", "EDITBRAIN_SEGMENT", "editbrain/segment", "segment_worker.py", "automatic masks need their tools set up once: run scripts/segment_setup.sh (PyTorch and SAM 2.1, about 3.5 GB)")),
        _ => None,
    };
    if let Some((given, home_var, home_dir, script, unset)) = own {
        if let Ok(w) = std::env::var(given)
            && !w.trim().is_empty()
        {
            return Ok(w.split_whitespace().map(String::from).collect());
        }
        let home = std::env::var(home_var).map(PathBuf::from).unwrap_or_else(|_| data().join(home_dir));
        let python = platform::paths::venv_python(&home.join("venv"));
        ensure!(python.exists(), "{unset}");
        let exe = std::env::current_exe()?;
        let path = exe.ancestors().map(|a| a.join("python").join(script)).find(|p| p.exists()).ok_or_else(|| anyhow!(tx!("python/{script} not found beside the engine")))?;
        return Ok(vec![python.display().to_string(), path.display().to_string()]);
    }
    if let Ok(w) = std::env::var("EDITBRAIN_PASS_WORKER")
        && !w.trim().is_empty()
    {
        return Ok(w.split_whitespace().map(String::from).collect());
    }
    let home = std::env::var("EDITBRAIN_FACES").map(PathBuf::from).unwrap_or_else(|_| {
        let data = platform::paths::data_home();
        data.join("editbrain/faces")
    });
    let python = platform::paths::venv_python(&home.join("venv"));
    ensure!(python.exists(), tx!("tracking needs its tools set up once: run scripts/faces_setup.sh (OpenCV, about 250 MB)"));
    let exe = std::env::current_exe()?;
    let script = exe.ancestors().map(|a| a.join("python/pass_worker.py")).find(|p| p.exists()).ok_or_else(|| anyhow!(tx!("python/pass_worker.py not found beside the engine")))?;
    Ok(vec![python.display().to_string(), script.display().to_string()])
}

/// The automatic mask worker's command line (python/segment_worker.py in its venv).
pub(crate) fn segment_worker() -> Result<Vec<String>> {
    worker("segment")
}

impl super::Controller {
    /// StartPass: a pass begun on its track (made if new); its id.
    pub(crate) fn start_pass(&mut self, x: &v1::StartPass) -> Result<(u64, String)> {
        use api::v1::command::Kind as K;
        ensure!(KINDS.contains(&x.kind.as_str()), tx!("a pass is point, learned, plane, stabilize, solve, segment or constant, not {kind:?}", kind = x.kind));
        if x.kind == "segment" {
            return self.start_segment_pass(x);
        }
        let found = self.pass_found(x)?;
        let x = &found;
        ensure!(x.clip != 0, tx!("StartPass needs the clip"));
        ensure!(x.from_frame >= 0 && x.to_frame >= 0, tx!("frames start at 0"));
        let params: Value = if x.params_json.trim().is_empty() { json!({}) } else { serde_json::from_str(&x.params_json).context(tx!("params_json must be JSON"))? };
        let akind = match x.kind.as_str() {
            "plane" | "stabilize" => tracks::PLANE,
            "solve" => tracks::CAMERA,
            _ => tracks::POINT,
        };
        let p = self.editing.model()?;
        ensure!(p.object(x.clip).is_ok(), tx!("no clip {clip}", clip = x.clip));
        let track = if x.track != 0 {
            let a = p.annotations.get(&x.track).ok_or_else(|| anyhow!(tx!("no track {track}", track = x.track)))?;
            ensure!(a.kind == akind && a.target == x.clip, tx!("track {track} isn't a {akind} of clip {clip}", track = x.track, clip = x.clip));
            x.track
        } else {
            let n = p.annotations.values().filter(|a| a.target == x.clip && a.kind == akind).count() + 1;
            let word = match x.kind.as_str() {
                "plane" => "Plane",
                "stabilize" => "Stabilize",
                "solve" => "Camera",
                _ => "Point",
            };
            let name = if x.name.trim().is_empty() { format!("{word} {n}") } else { x.name.trim().to_string() };
            let props = json!({tracks::NAME: name, tracks::SAMPLES: []});
            let label = tx!("add the track {name}").shown();
            self.command(v1::Command { kind: Some(K::AddAnnotation(v1::AddAnnotation { target: x.clip, kind: akind.into(), start: 0, dur: 0, props_json: props.to_string(), label, replaces: 0 })), ..Default::default() })?.0
        };
        ensure!(self.passes.writing(track).is_none(), tx!("a pass is writing that track already: stop it first"));
        // A point put right by hand: its sample set, and the pass goes on from there.
        let mut params = params;
        if !x.correct_json.trim().is_empty() {
            let (px, py) = self.correct_track(track, x.from_frame, &x.correct_json)?;
            if x.to_frame == x.from_frame {
                return Ok((0, json!({"clip": x.clip, "track": track, "from": x.from_frame, "to": x.to_frame}).to_string()));
            }
            if params.get("x").is_none() && params.is_object() {
                params["x"] = px.into();
                params["y"] = py.into();
            }
        }
        let forward = x.to_frame >= x.from_frame;
        let samples = self.track_samples(track)?;
        let start = tracks::nearest(&samples, x.from_frame as f64, forward).filter(|s| s[0] as i64 == x.from_frame).cloned();
        let checkpoint = self.passes.checkpoints.get(&track).and_then(|m| {
            if forward { m.range(..=x.from_frame).next_back() } else { m.range(x.from_frame..).next() }.map(|(f, s)| json!({"frame": f, "state": s}))
        });
        let recipe = json!({"kind": x.kind, "params": params, "from": x.from_frame, "to": x.to_frame});
        let hello = json!({"kind": x.kind, "path": x.path, "from": x.from_frame, "to": x.to_frame, "params": params, "start": start, "checkpoint": checkpoint});
        let id = self.spawn_pass(&x.kind, x.clip, track, x.from_frame, x.to_frame, recipe, &hello, None)?;
        self.pass_started(x, track)?;
        Ok((id, json!({"clip": x.clip, "track": track, "from": x.from_frame, "to": x.to_frame}).to_string()))
    }

    /// A pass's worker started, told `hello`: its job kept; its id.
    #[allow(clippy::too_many_arguments)]
    pub(crate) fn spawn_pass(&mut self, kind: &str, clip: u64, track: u64, from: i64, to: i64, recipe: Value, hello: &Value, segment: Option<crate::automask::SegmentJob>) -> Result<u64> {
        let cmd = worker(kind)?;
        let h = platform::process::Helper { die_with_parent: true, ..Default::default() };
        let mut c = Command::new(&cmd[0]);
        c.env(text::LANGUAGE_ENV, text::language());  // it says its stages and what goes wrong in the engine's language
        c.args(&cmd[1..]);
        platform::process::helper(&mut c, h);
        c.stdin(Stdio::piped()).stdout(Stdio::piped()).stderr(Stdio::inherit());
        let mut child = platform::process::spawn(&mut c, h).with_context(|| tx!("starting the pass worker ({command})", command = cmd.join(" ")))?;
        writeln!(child.stdin.take().expect("a piped stdin"), "{hello}").context(tx!("telling the pass worker its work"))?;
        let out = child.stdout.take().expect("a piped stdout");
        let (tx, rx) = channel();
        std::thread::Builder::new().name("pass reader".into()).spawn(move || {
            for line in BufReader::new(out).lines().map_while(std::result::Result::ok) {
                if tx.send(line).is_err() {
                    return;
                }
            }
        })?;
        // A solve's work folder, where its worker makes it (solve_worker.py main).
        let work = (kind == "solve").then(|| {
            let out = hello["params"]["out"].as_str().filter(|o| !o.is_empty()).map(std::path::PathBuf::from).unwrap_or_else(|| {
                std::path::Path::new(hello["path"].as_str().unwrap_or_default()).parent().unwrap_or(std::path::Path::new("")).join("solve")
            });
            out.join("work")
        });
        self.passes.next += 1;
        let id = self.passes.next;
        self.passes.jobs.push(Job {
            id, kind: kind.to_string(), clip, track, from, to, state: "running", done: 0, at: from, note: String::new(),
            recipe, child: Some(child), lines: Some(rx), samples: BTreeMap::new(), held: false, written: false, segment, started: std::time::Instant::now(), work,
        });
        let ended: Vec<usize> = self.passes.jobs.iter().enumerate().filter(|(_, j)| !j.running()).map(|(i, _)| i).collect();
        if ended.len() > ENDED_KEPT {
            self.passes.jobs.remove(ended[0]);
        }
        Ok(id)
    }

    /// The pass running for item `item`'s source `source`, if any.
    pub(crate) fn segment_pass(&self, item: u64, source: u32) -> Option<&Job> {
        self.passes.jobs.iter().find(|j| j.running() && j.segment.as_ref().is_some_and(|s| s.item == item && s.source == source))
    }

    /// StopPass: the pass stopped, what it found so far written into its track.
    pub(crate) fn stop_pass(&mut self, id: u64) -> Result<(u64, String)> {
        let j = self.passes.jobs.iter_mut().find(|j| j.id == id).ok_or_else(|| anyhow!(tx!("no pass {id}")))?;
        if !j.running() {
            bail!(tx!("pass {id} is {state} already", state = j.state));
        }
        j.signal(Signal::Continue);
        // Asked to end first, so a worker can clear up what it worked in (the solve's
        // frames and databases); ended outright if it hasn't within a second.
        j.signal(Signal::Terminate);
        if let Some(c) = j.child.as_mut() {
            let t0 = std::time::Instant::now();
            while t0.elapsed() < std::time::Duration::from_secs(1) && matches!(c.try_wait(), Ok(None)) {
                std::thread::sleep(std::time::Duration::from_millis(10));
            }
        }
        j.end();
        j.state = "stopped";
        self.follow_passes(false);
        Ok((0, String::new()))
    }

    /// A track annotation's samples as kept.
    pub(crate) fn track_samples(&self, track: u64) -> Result<tracks::Samples> {
        let p = self.editing.model()?;
        let a = p.annotations.get(&track).ok_or_else(|| anyhow!(tx!("no track {track}")))?;
        Ok(a.props.get(tracks::SAMPLES).and_then(|v| serde_json::to_value(v).ok()).map(|v| tracks::parse(&v)).unwrap_or_default())
    }

    /// Track: a track's samples, with what a pass writing it has found so far.
    pub(crate) fn track_query(&self, q: &v1::TrackQuery) -> Result<v1::Track> {
        let p = self.editing.model()?;
        let a = p.annotations.get(&q.track).ok_or_else(|| anyhow!(tx!("no track {track}", track = q.track)))?;
        ensure!(a.kind == tracks::POINT || a.kind == tracks::PLANE || a.kind == tracks::CAMERA, tx!("{track} isn't a track", track = q.track));
        let mut samples = self.track_samples(q.track)?;
        let mut pass = 0;
        if let Some(j) = self.passes.writing(q.track) {
            samples = tracks::merge(&samples, &j.found());
            pass = j.id;
        }
        let name = a.props.get(tracks::NAME).and_then(|v| serde_json::to_value(v).ok()).and_then(|v| v.as_str().map(String::from)).unwrap_or_default();
        Ok(v1::Track { track: q.track, kind: a.kind.clone(), clip: a.target, name, samples_json: serde_json::to_string(&samples)?, pass })
    }

    /// Every tick: each running pass's lines read, held still while a monitor moves (and
    /// let go when it stops), and one that has ended written into its track.
    pub(crate) fn follow_passes(&mut self, moving: bool) {
        let mut finished = Vec::new();
        let mut segments = Vec::new();
        for j in self.passes.jobs.iter_mut() {
            if j.written {
                continue;
            }
            if let Some(rx) = &j.lines {
                while let Ok(line) = rx.try_recv() {
                    let Ok(v) = serde_json::from_str::<Value>(&line) else { continue };
                    if let (Some(f), Some(s)) = (v.get("frame").and_then(Value::as_i64), v.get("s").and_then(Value::as_array)) {
                        j.samples.insert(f, s.iter().filter_map(Value::as_f64).collect());
                        j.done = j.samples.len() as i64;
                        j.at = f;
                    } else if let Some(c) = v.get("checkpoint") {
                        if let Some(f) = c.get("frame").and_then(Value::as_i64) {
                            self.passes.checkpoints.entry(j.track).or_default().insert(f, c.get("state").cloned().unwrap_or(Value::Null));
                        }
                    } else if let Some(n) = v.get("note").and_then(Value::as_str) {
                        // What it is doing now (a solve's stages).
                        j.note = n.to_string();
                    } else if let Some(e) = v.get("error").and_then(Value::as_str) {
                        j.note = e.to_string();
                        j.state = "failed";
                    } else if v.get("done").and_then(Value::as_bool) == Some(true) && j.state != "failed" {
                        j.state = "done";
                    }
                }
            }
            if j.running() {
                // Ended without saying so: what it wrote stands, and why is said.
                if let Some(c) = j.child.as_mut()
                    && let Ok(Some(status)) = c.try_wait()
                    && j.lines.as_ref().is_some_and(|rx| rx.try_recv().is_err())
                {
                    j.state = if status.success() { "done" } else { "failed" };
                    if !status.success() && j.note.is_empty() {
                        j.note = format!("the pass worker stopped ({status})");
                    }
                }
            }
            if j.running() {
                if moving && !j.held {
                    j.signal(Signal::Stop);
                    j.held = true;
                    j.state = "held";
                } else if !moving && j.held {
                    j.signal(Signal::Continue);
                    j.held = false;
                    j.state = "running";
                }
                continue;
            }
            j.end();
            j.lines = None;
            j.written = true;
            if let Some(seg) = j.segment.clone() {
                let secs = j.started.elapsed().as_secs_f64();
                segments.push((seg, j.id, j.done, secs));
                continue;
            }
            finished.push((j.track, j.found(), j.recipe.clone(), j.id));
        }
        for (seg, id, done, secs) in segments {
            if let Err(e) = self.finish_segment(&seg, done, secs) {
                if let Some(j) = self.passes.jobs.iter_mut().find(|j| j.id == id) {
                    j.note = format!("couldn't keep the automatic mask's frames: {e:#}");
                    j.state = "failed";
                }
            }
        }
        for (track, found, recipe, id) in finished {
            if let Err(e) = self.write_track(track, &found, recipe) {
                if let Some(j) = self.passes.jobs.iter_mut().find(|j| j.id == id) {
                    j.note = format!("couldn't write the track: {e:#}");
                    j.state = "failed";
                }
            }
        }
    }

    /// What a pass found put into its track, the frames it covers replaced: one undo step.
    fn write_track(&mut self, track: u64, found: &tracks::Samples, recipe: Value) -> Result<()> {
        use api::v1::command::Kind as K;
        if found.is_empty() {
            return Ok(());
        }
        let merged = tracks::merge(&self.track_samples(track)?, found);
        let name = self.editing.model()?.annotations.get(&track).and_then(|a| a.props.get(tracks::NAME).and_then(|v| serde_json::to_value(v).ok())).and_then(|v| v.as_str().map(String::from)).unwrap_or_default();
        let changes = json!([
            {"SetProp": {"target": track, "key": tracks::SAMPLES, "value": merged}},
            {"SetProp": {"target": track, "key": tracks::RECIPE, "value": recipe}},
        ]);
        self.command(v1::Command { kind: Some(K::ApplyChanges(v1::ApplyChanges { label: tx!("track {name}").shown(), changes_json: changes.to_string() })), ..Default::default() })?;
        Ok(())
    }
}
