//! Generation's commands and queries (docs/generative-ai.md): a shot or a still made by a
//! model on this machine or by a service (Generate, CancelGenerate), what can make them
//! (GetGenerators), what one would cost and do (QuoteGenerate, GetGeneratePlan), the makes
//! of this session (GetGenerateJobs) and what made a clip (GetGenerated).
//!
//! A make is taken on the engine's thread as far as the project says (the sequence it is
//! for, its name, the frame or the piece of video it starts from, what the AI policy and
//! the month's limit allow); a frame or a piece of the cut it needs is rendered by the
//! render queue; then it runs on a thread of its own, which runs the worker
//! (python/gen_worker.py: the service's requests or ComfyUI, the service's key read
//! there) and conforms what it made to the sequence. What it made comes back to the
//! engine's loop (`follow_generate`), which counts what was paid, ingests the file into
//! the project's library and its Generated bin with what made it, cuts it in when asked
//! and removes the working folder. One at a time is made on this machine, the editing
//! held meanwhile; a service's are made side by side.

use text::{tx, tx_later};
use std::collections::HashSet;
use std::io::Write;
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::mpsc::{Receiver, Sender};
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant};

use anyhow::{Context, Result, anyhow, bail, ensure};
use api::v1::{self, command::Kind as K, query_reply};
use serde_json::{Value, json};

use super::dialogue_glue::{hex, media_path, month};
use super::{Controller, Request};
use crate::generate::{self as G, FLICKS};
use transport::Motion;
use crate::speech::{self, Said, Which, Worker};

/// Makes kept for GetGenerateJobs.
const KEPT: usize = 200;
/// How long what the worker said of this machine and the keys kept is taken as it was.
const FRESH: Duration = Duration::from_secs(60);
/// The worker that answers questions is let go once none has come for this long.
const IDLE: Duration = Duration::from_secs(5 * 60);

/// Working folders, each gone once its ingest is done.
fn work() -> PathBuf {
    shared::cache_root().join("generating")
}

fn now() -> f64 {
    std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).map_or(0.0, |d| d.as_secs_f64())
}

/// Now as a recipe says it: local time, "2026-10-30 14:05:09".
fn stamp() -> String {
    platform::time::local(platform::time::now_secs()).map_or_else(String::new, |l| format!("{:04}-{:02}-{:02} {:02}:{:02}:{:02}", l.year, l.month, l.day, l.hour, l.minute, l.second))
}

fn shot_id() -> String {
    format!("Gen_{}", hex(6).to_uppercase())
}

/// What the worker says of the models, this machine and the keys kept, and the worker
/// that answers questions (a make runs one of its own).
pub struct Facts {
    worker: Mutex<Option<(Worker, Instant)>>,
    /// When it was asked, the floor it was asked with, and what it said.
    cache: Mutex<Option<(Instant, Value, Arc<Value>)>>,
}

impl Facts {
    /// A question for the worker, started if it is not running.
    fn ask(&self, job: &Value) -> Result<Value> {
        let mut w = self.worker.lock().unwrap();
        if w.as_mut().is_none_or(|(w, _)| !w.alive()) {
            *w = Some((Worker::start(&speech::command(Which::Generation, None)?)?, Instant::now()));
        }
        let (worker, last) = w.as_mut().expect("started");
        *last = Instant::now();
        let r = worker.call(job, &mut |_| {}, &AtomicBool::new(false));
        if r.is_err() && !worker.alive() {
            *w = None;
        }
        r
    }

    /// The facts: as last said, or asked again (`fresh`, another floor, or none yet).
    fn get(&self, floor: &Value, fresh: bool) -> Result<Arc<Value>> {
        if !fresh
            && let Some((at, was, v)) = self.cache.lock().unwrap().as_ref()
            && at.elapsed() < FRESH
            && was == floor
        {
            return Ok(v.clone());
        }
        if fresh {
            // A worker of its own: one that has run a while may not know a model list read since.
            *self.worker.lock().unwrap() = None;
        }
        let v = Arc::new(self.ask(&json!({"op": "facts", "floor": floor}))?);
        ensure!(v["models"].is_object(), tx!("the generation worker gave no models"));
        *self.cache.lock().unwrap() = Some((Instant::now(), floor.clone(), v.clone()));
        Ok(v)
    }

    /// A service's model list read again by the worker: how many it holds. What was said
    /// before is forgotten, and the worker let go: one started now knows the new list.
    pub(super) fn refresh_models(&self) -> Result<Value> {
        let said = self.ask(&json!({"op": "models"}))?;
        *self.worker.lock().unwrap() = None;
        *self.cache.lock().unwrap() = None;
        Ok(said)
    }

    /// The facts as last said, however long ago: the models do not change while the
    /// engine runs.
    fn known(&self) -> Option<Arc<Value>> {
        self.cache.lock().unwrap().as_ref().map(|(_, _, v)| v.clone())
    }

    /// Whether they were said a moment ago, for this floor.
    fn fresh(&self, floor: &Value) -> bool {
        self.cache.lock().unwrap().as_ref().is_some_and(|(at, was, _)| at.elapsed() < FRESH && was == floor)
    }

    fn idle(&self) {
        if let Ok(mut w) = self.worker.try_lock()
            && w.as_ref().is_some_and(|(_, last)| last.elapsed() > IDLE)
        {
            *w = None;
        }
    }
}

#[derive(Clone, Copy, PartialEq, Eq)]
enum Phase {
    /// A frame or a piece of the cut is being rendered for it.
    Renders,
    /// Its thread runs.
    Thread,
    /// Made: its file is on its way into the bin.
    Ingest,
    Done,
}

/// A make as the engine keeps it.
struct Job {
    id: u64,
    name: String,
    model: String,
    title: String,
    service: bool,
    state: &'static str,
    stage: String,
    started: f64,
    began: Instant,
    took: Option<f64>,
    about: Value,
    usd: Option<f64>,
    error: String,
    clip: Option<u64>,
    format: String,
    cut: String,
    kept: Option<PathBuf>,
    request: Value,
    plan: Value,
    phase: Phase,
    stop: Arc<AtomicBool>,
    project: Option<String>,
    folder: PathBuf,
    /// The renders it waits for.
    renders: Vec<u64>,
    /// A frame given or kept, written out for it.
    image: Option<PathBuf>,
    /// The kept frame's file in the project, once put there.
    frame_file: Option<u64>,
    /// Its ingest and the token its clip comes back by.
    ingest: Option<((String, i64), u64)>,
}

/// What a make's thread made.
struct Made {
    out: Value,
    /// The frame it started from, to keep with its clip.
    frame: Option<Vec<u8>>,
    /// A service's price as it said it (None: it didn't), and what was paid once it
    /// made the shot.
    usd: Option<f64>,
    paid: Option<f64>,
    /// What went wrong after that.
    error: Option<String>,
}

enum Msg {
    Stage(String),
    Done(Result<Made>),
}

/// The makes: this session's jobs and what their threads say.
pub struct Generation {
    facts: Arc<Facts>,
    jobs: Vec<Job>,
    next: u64,
    tx: Sender<(u64, Msg)>,
    rx: Receiver<(u64, Msg)>,
    /// The facts are being asked for the first time.
    warming: Option<Receiver<std::result::Result<(), String>>>,
    /// Why they could not be had.
    cold: Option<String>,
    /// Generate commands that wait for them.
    waiting: Vec<Request>,
    looked: Option<Instant>,
}

impl Default for Generation {
    fn default() -> Self {
        let (tx, rx) = std::sync::mpsc::channel();
        Generation {
            facts: Arc::new(Facts { worker: Mutex::new(None), cache: Mutex::new(None) }),
            jobs: Vec::new(),
            next: 1,
            tx,
            rx,
            warming: None,
            cold: None,
            waiting: Vec::new(),
            looked: None,
        }
    }
}

impl Drop for Generation {
    fn drop(&mut self) {
        for j in &self.jobs {
            j.stop.store(true, Ordering::Relaxed);
        }
    }
}

fn job_json(j: &Job) -> Value {
    json!({"job": j.id, "name": j.name, "model": j.model, "title": j.title, "service": j.service, "state": j.state, "stage": j.stage, "started": j.started, "seconds": j.took,
           "about_s": j.about, "usd": j.usd, "error": j.error, "clip": j.clip, "format": j.format, "cut": j.cut, "kept": j.kept, "request": j.request})
}

impl Generation {
    fn job(&mut self, id: u64) -> Option<&mut Job> {
        self.jobs.iter_mut().find(|j| j.id == id)
    }

    /// Status's generating: the makes not finished.
    pub(super) fn progress(&self) -> Vec<v1::GenerateProgress> {
        self.jobs
            .iter()
            .filter(|j| j.phase != Phase::Done)
            .map(|j| v1::GenerateProgress {
                job: j.id,
                name: j.name.clone(),
                model: j.model.clone(),
                service: j.service,
                stage: j.stage.clone(),
                started: j.started.floor(),
            })
            .collect()
    }

    /// GetGenerateJobs.
    pub(super) fn jobs_json(&self, job: u64, took: &Value) -> Result<Value> {
        let mut rows: Vec<Value> = self.jobs.iter().rev().filter(|j| job == 0 || j.id == job).map(job_json).collect();
        // About how long a service's model takes: the median of its last makes, as it is now.
        for r in rows.iter_mut().filter(|r| r["service"] == true) {
            if let Some(about) = G::usual(took, r["model"].as_str().unwrap_or_default()) {
                r["about_s"] = about.into();
            }
        }
        ensure!(job == 0 || !rows.is_empty(), tx!("no generation job {job}"));
        Ok(Value::Array(rows))
    }

    /// Whether a shot is being made on this machine.
    fn making_here(&self) -> bool {
        self.jobs.iter().any(|j| !j.service && j.phase != Phase::Done)
    }

    /// A Generate that waits for the worker's facts.
    pub(super) fn wait(&mut self, req: Request) {
        self.waiting.push(req);
    }
}

// A make's thread.

fn ffmpeg(args: &[String], what: &str) -> Result<()> {
    let out = Command::new("ffmpeg").args(args).stdin(Stdio::null()).output().context(tx!("starting ffmpeg"))?;
    ensure!(out.status.success(), "{what}: {}", String::from_utf8_lossy(&out.stderr).trim().chars().rev().take(300).collect::<String>().chars().rev().collect::<String>());
    Ok(())
}

fn strs(args: &[&str]) -> Vec<String> {
    args.iter().map(|a| a.to_string()).collect()
}

fn probe(path: &str) -> Result<G::Probed> {
    let out = Command::new("ffprobe").args(["-v", "error", "-show_streams", "-print_format", "json", path]).output().context(tx!("starting ffprobe"))?;
    ensure!(out.status.success(), tx!("the made file can't be read: {stderr}", stderr = String::from_utf8_lossy(&out.stderr).trim()));
    G::probed(&serde_json::from_slice(&out.stdout)?)
}

/// A range as an MP4 a service takes (H.264 at most 1080 high), always without sound:
/// footage goes to a service silent, the production's sound stays here. A piece of the
/// cut is the render's file with its sound taken out; a clip's range is cut from its
/// file.
fn reference(video: &Value, folder: &Path) -> Result<PathBuf> {
    let out = folder.join("reference.mp4");
    let o = out.display().to_string();
    if video["sequence"].is_u64() {
        let rendered = folder.join("rendered.mp4");
        ensure!(rendered.exists(), tx!("the piece of the cut wasn't rendered"));
        ffmpeg(
            &[strs(&["-v", "error", "-y", "-i"]), vec![rendered.display().to_string()], strs(&["-map", "0:v:0", "-c:v", "copy", "-an", "-dn", "-write_tmcd", "0", "-movflags", "+faststart"]), vec![o]].concat(),
            "the piece of the cut couldn't be made ready",
        )?;
        let _ = std::fs::remove_file(rendered);
        return Ok(out);
    }
    let path = media_path(video["media"].as_str().unwrap_or_default())?;
    let (a, d) = (video["in_s"].as_f64().unwrap_or(0.0), video["dur_s"].as_f64().unwrap_or(0.0));
    ffmpeg(
        &[
            strs(&["-v", "error", "-y", "-ss"]),
            vec![format!("{a:.3}"), "-i".into(), path, "-t".into(), format!("{d:.3}")],
            strs(&["-map", "0:v:0", "-vf", "scale=-2:'min(1080,ih)'", "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p", "-an", "-dn", "-write_tmcd", "0", "-movflags", "+faststart"]),
            vec![o],
        ]
        .concat(),
        "the range couldn't be cut from its file",
    )?;
    Ok(out)
}

/// Made inside a plane: the shot's frames as an MP4 (silent, at most 720 high) and the
/// plane's mask as another (the same frames, the same size), each at least the model's
/// shortest (its last frame held).
fn inside_files(video: &Value, facts: &Value, folder: &Path) -> Result<(PathBuf, PathBuf)> {
    let path = media_path(video["media"].as_str().unwrap_or_default())?;
    let (first, last) = (video["first"].as_i64().unwrap_or(0), video["last"].as_i64().unwrap_or(0));
    let (num, den) = (video["rate"][0].as_i64().unwrap_or(24000), video["rate"][1].as_i64().unwrap_or(1001).max(1));
    let fps = num as f64 / den as f64;
    let n = (last - first + 1).max(1);
    let seconds = n as f64 / fps;
    let least = facts["inside"]["frames"][0].as_f64().unwrap_or(81.0) / facts["inside"]["fps"].as_f64().unwrap_or(16.0);
    let hold = if seconds < least { format!(",tpad=stop_mode=clone:stop_duration={:.3}", least - seconds + 0.1) } else { String::new() };
    let src = match (video["size"][0].as_u64(), video["size"][1].as_u64()) {
        (Some(w), Some(h)) if w > 0 && h > 0 => (w as u32, h as u32),
        _ => {
            let p = probe(&path)?;
            (p.width, p.height)
        }
    };
    let (w, h) = G::inside_size(src.0, src.1);
    let corners = G::corners(&video["corners"])?;
    ensure!(corners.iter().take(n as usize).any(Option::is_some), tx!("the plane isn't tracked over these frames: track it first"));
    let (shot, mask) = (folder.join("shot.mp4"), folder.join("mask.mp4"));
    ffmpeg(
        &[
            strs(&["-v", "error", "-y", "-ss"]),
            vec![format!("{:.6}", first as f64 / fps), "-i".into(), path, "-frames:v".into(), n.to_string(), "-map".into(), "0:v:0".into(), "-vf".into(), format!("scale={w}:{h}:flags=lanczos,setsar=1{hold}"), "-r".into(), format!("{num}/{den}")],
            strs(&["-c:v", "libx264", "-preset", "veryfast", "-crf", "16", "-pix_fmt", "yuv420p", "-an", "-dn", "-write_tmcd", "0", "-movflags", "+faststart"]),
            vec![shot.display().to_string()],
        ]
        .concat(),
        "the shot's frames couldn't be made ready",
    )?;
    let mut enc = Command::new("ffmpeg")
        .args(["-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "gray", "-s", &format!("{w}x{h}"), "-r", &format!("{num}/{den}"), "-i", "-", "-vf", &format!("format=yuv420p{hold}")])
        .args(["-c:v", "libx264", "-preset", "veryfast", "-crf", "8", "-an", "-movflags", "+faststart"])
        .arg(&mask)
        .stdin(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn()
        .context(tx!("starting ffmpeg"))?;
    {
        let mut pipe = enc.stdin.take().expect("piped");
        for k in 0..n as usize {
            let cs = corners.get(k).and_then(|c| c.as_deref());
            if pipe.write_all(&G::quad_mask(w as usize, h as usize, cs)).is_err() {
                break;
            }
        }
    }
    let done = enc.wait_with_output()?;
    ensure!(done.status.success(), tx!("the mask couldn't be made: {stderr}", stderr = String::from_utf8_lossy(&done.stderr).trim()));
    Ok((shot, mask))
}

/// One make, on its thread: what goes to the model made ready, the worker run (a
/// service's price asked first and held against the limit and the price agreed), and
/// what it made conformed to the sequence.
fn make(x: &Value, job: u64, stop: &AtomicBool, tx: &Sender<(u64, Msg)>) -> Result<Made> {
    let (plan, req, facts) = (&x["plan"], &x["req"], &x["facts"]);
    let folder = PathBuf::from(x["folder"].as_str().unwrap_or_default());
    let service = plan["service"] == true;
    let stage = |what: &str| {
        let _ = tx.send((job, Msg::Stage(what.to_string())));
    };
    let stopped = || if stop.load(Ordering::Relaxed) { Err(anyhow!(tx!("canceled"))) } else { Ok(()) };
    let (mut video, mut mask) = (None, None);
    if plan["video"]["where"] == "inside" {
        stage("preparing the shot and its mask");
        let (v, m) = inside_files(&plan["video"], facts, &folder)?;
        (video, mask) = (Some(v), Some(m));
    } else if plan["video"].is_object() {
        stage("cutting the video");
        video = Some(reference(&plan["video"], &folder)?);
    }
    stopped()?;
    // The frame: a file given, the kept one written out, or the one the render queue saved.
    let image = match x["image"].as_str() {
        Some(p) => Some(PathBuf::from(p)),
        None if plan["frame"]["at"].is_i64() => {
            let saved = std::fs::read_dir(folder.join("frame")).ok().into_iter().flatten().flatten().map(|e| e.path()).find(|p| p.extension().is_some_and(|e| e == "png"));
            Some(saved.ok_or_else(|| anyhow!(tx!("the frame wasn't saved")))?)
        }
        None => None,
    };
    if image.is_some() && service {
        stage("the frame saved");
    }
    let mut w = Worker::start(&speech::command(Which::Generation, None)?)?;
    let size = &plan["for"]["size"];
    let sound = req["sound"].as_str().filter(|s| !s.is_empty()).unwrap_or("no_music");
    let seconds = if plan["video"]["where"] == "inside" { plan["seconds"].clone() } else { req["seconds"].clone() };
    let mut usd = None;
    if service {
        let q = w.call(&json!({"op": "quote", "model": plan["model"], "size": size, "seconds": seconds, "prompt": req["prompt"], "sound": sound}), &mut |_| {}, stop)?;
        usd = q["usd"].as_f64();
        let over = G::over(x["limit"].as_f64(), x["spent"].as_f64().unwrap_or(0.0), usd);
        ensure!(over.is_empty(), tx!("not sent: {over}"));
        if let Some(why) = G::risen(usd, req["agreed_usd"].as_f64()) {
            bail!("{why}");
        }
    }
    stopped()?;
    let target = plan["for"].is_object();
    let base = x["base"].as_str().unwrap_or("Gen");
    let t0 = Instant::now();
    let asked = json!({"op": "make", "model": plan["model"], "prompt": req["prompt"], "seconds": seconds, "seed": req["seed"], "size": size, "rate": plan["for"]["rate"], "sound": sound,
                       "image": image, "video": video, "mask": mask, "width": req["width"], "height": req["height"], "floor": x["floor"], "folder": folder,
                       "file_name": if target { format!("{base} (as made)") } else { base.to_string() }});
    let out = w.call_asking(&asked, &mut |s| if let Said::Stage(what) = s { stage(what) }, stop)?;
    drop(w);
    if let Some(lost) = out["lost"].as_str() {
        return Ok(Made { out: Value::Null, frame: None, usd, paid: Some(usd.unwrap_or(0.0)), error: Some(lost.to_string()) });
    }
    let paid = service.then_some(usd.unwrap_or(0.0));
    let rest = || -> Result<Made> {
        let made = out["path"].as_str().ok_or_else(|| anyhow!(tx!("the worker made no file")))?.to_string();
        let (path, format) = if target {
            stage("bringing it in");
            let p = probe(&made)?;
            let sized = size[0].as_u64().zip(size[1].as_u64()).map(|(w, h)| (w as u32, h as u32));
            let rate = (plan["for"]["rate"][0].as_i64().unwrap_or(24000), plan["for"]["rate"][1].as_i64().unwrap_or(1001).max(1));
            let secs = if service { out["seconds"].as_f64() } else { out["used"]["seconds"].as_f64() };
            let to = folder.join(base).display().to_string();
            let (args, ext, mut said) = G::deliver(&made, &p, out["kind"] == "still", sized.unwrap_or((p.width, p.height)), rate, secs, &to);
            ffmpeg(&args, "the made file couldn't be conformed to the sequence")?;
            if sized.is_none() && !service {
                said += &format!("; {} has no size yet, so the model's was kept", plan["for"]["name"].as_str().filter(|n| !n.is_empty()).unwrap_or("the sequence"));
            }
            (format!("{to}.{ext}"), said)
        } else {
            (made.clone(), format!("kept as the {} made it (no sequence to match)", if service { "service" } else { "model" }))
        };
        // The frame a service's shot started from is kept with its clip.
        let frame = match &image {
            Some(i) if service && plan["started_from"].is_object() => Some(std::fs::read(i).with_context(|| tx!("reading {index}", index = i.display()))?),
            _ => None,
        };
        Ok(Made {
            out: json!({"worker": out, "path": path, "format": format, "took": t0.elapsed().as_secs_f64()}),
            frame,
            usd,
            paid,
            error: None,
        })
    };
    Ok(rest().unwrap_or_else(|e| Made { out: Value::Null, frame: None, usd, paid, error: Some(format!("{e:#}")) }))
}

fn why(e: &anyhow::Error) -> String {
    if e.is::<speech::Stopped>() { "canceled".into() } else { format!("{e:#}") }
}

impl Controller {
    fn gen_floor(&self) -> Value {
        self.preference_json(G::FLOOR).unwrap_or(Value::Null)
    }

    fn gen_money(&self) -> (Option<f64>, f64) {
        (G::limit_of(self.preference_json(G::LIMIT).as_ref()), G::spent_of(self.preference_json(G::SPENT).as_ref(), &month()))
    }

    fn set_pref(&mut self, key: &str, value: Option<Value>) {
        let r = self.sub(K::SetPreference(v1::SetPreference {
            key: key.into(),
            value_json: value.as_ref().map(Value::to_string).unwrap_or_default(),
            remove: value.is_none(),
        }));
        if let Err(e) = r {
            eprintln!("generate: setting {key}: {e:#}");
        }
    }

    fn spend(&mut self, usd: f64) {
        if usd > 0.0 {
            let spent = G::spent_with(self.preference_json(G::SPENT), &month(), usd);
            self.set_pref(G::SPENT, Some(spent));
        }
    }

    /// A Generate as JSON: what `plan` reads and a job keeps.
    fn gen_req(x: &v1::Generate) -> Result<Value> {
        let parsed = |text: &str, what: &str| -> Result<Value> {
            match text.trim() {
                "" => Ok(Value::Null),
                t => serde_json::from_str(t).map_err(|e| anyhow!("{what}: {e}")),
            }
        };
        ensure!((x.width == 0) == (x.height == 0), tx!("a size is a width and a height, or neither"));
        ensure!(matches!(x.sound.as_str(), "" | "no_music" | "music" | "silent"), tx!("sound is \"no_music\", \"music\" or \"silent\", not {sound:?}", sound = x.sound));
        ensure!(matches!(x.video_where.as_str(), "" | "record" | "source"), tx!("video_where is \"record\" or \"source\", not {video_where:?}", video_where = x.video_where));
        ensure!(matches!(x.offsite.as_str(), "" | "send" | "always"), tx!("offsite is \"send\" or \"always\", not {offsite:?}", offsite = x.offsite));
        let size = |v: u32| if v == 0 { Value::Null } else { v.into() };
        let mut req = json!({"model": x.model, "prompt": x.prompt.trim(), "seconds": x.seconds, "seed": x.seed, "sequence": x.sequence, "title": x.title.trim(), "sound": x.sound,
                             "agreed_usd": x.agreed_usd, "from_frame": x.from_frame, "image": x.image, "start_frame_file": x.start_frame_file,
                             "started_from": parsed(&x.started_from_json, "started_from_json")?, "video_where": x.video_where, "video_from": parsed(&x.video_from_json, "video_from_json")?,
                             "cut_in": x.cut_in, "width": size(x.width), "height": size(x.height), "by": x.by});
        if let Some(i) = &x.inside {
            req["inside"] = json!({"clip": i.clip, "first": i.first, "last": i.last, "plane": i.plane, "sequence": i.sequence, "above_track": i.above_track, "at": i.at});
        }
        Ok(req)
    }

    /// A sequence's format: {"sequence", "name", "size" (null until its first clip sets
    /// it), "rate"}.
    fn gen_sequence(&mut self, seq: u64) -> Result<Value> {
        self.editing.ensure_named(&seq.to_string(), false)?;
        let s = self.editing.model()?.sequence(seq)?;
        Ok(json!({"sequence": seq, "name": s.name, "size": s.props.get("editbrain.size").and_then(|v| serde_json::to_value(v).ok()).filter(Value::is_array), "rate": [s.rate.0, s.rate.1]}))
    }

    /// The format to deliver in: the given sequence's, else the record monitor's, else
    /// the project's first sequence's; null with no sequence at all.
    fn gen_target(&mut self, sequence: u64) -> Result<Value> {
        let mut seq = if sequence != 0 { sequence } else { self.monitor_of(v1::MonitorRole::Record).sequence };
        if seq == 0 {
            let p = self.editing.project(&v1::GetProject { header: true, sequence_names: true, ..Default::default() })?;
            let p: Value = serde_json::from_str(&p.json).unwrap_or(Value::Null);
            seq = p["sequence_names"][0]["id"].as_u64().unwrap_or(0);
        }
        if seq == 0 { Ok(Value::Null) } else { self.gen_sequence(seq) }
    }

    /// The name of the clip a sequence shows at `at`: the highest picture track's item
    /// there (else any track's), or "".
    fn shot_at(&mut self, sequence: u64, at: i64) -> String {
        let Ok(tl) = self.timeline_json(sequence, at, at + 1, &[]) else { return String::new() };
        let mut tracks: Vec<&Value> = tl["tracks"].as_array().into_iter().flatten().collect();
        let number = |t: &Value| t["name"].as_str().unwrap_or("").chars().filter(char::is_ascii_digit).collect::<String>().parse::<i64>().unwrap_or(0);
        let picture = |t: &Value| t["name"].as_str().is_some_and(|n| n.starts_with('V'));
        tracks.sort_by_key(|t| (!picture(t), -number(t)));
        let clips: Vec<u64> = tracks
            .iter()
            .flat_map(|t| t["items"].as_array().into_iter().flatten())
            .filter(|it| it["start"].as_i64().is_some_and(|s| s <= at && at < s + it["dur"].as_i64().unwrap_or(0)))
            .filter_map(|it| it["source"]["Clip"]["clip"].as_u64())
            .collect();
        for c in clips {
            if let Some(n) = self.object_props(c).ok().and_then(|p| p["editbrain.name"].as_str().filter(|n| !n.is_empty()).map(str::to_owned)) {
                return n;
            }
        }
        String::new()
    }

    /// A clip as a piece of video is taken from it: its name, its picture's media (else
    /// its first track's), its length, rate and size.
    fn gen_clip(&mut self, clip: u64) -> Result<Value> {
        let props = self.object_props(clip)?;
        let tracks = props["editbrain.tracks"].as_array().cloned().unwrap_or_default();
        let media = tracks.iter().find(|t| t["name"].as_str().is_some_and(|n| n.starts_with('V'))).or(tracks.first()).map(|t| t["media"].clone()).unwrap_or(Value::Null);
        let info = self.clips_info(&[clip]).ok().and_then(|v| v.into_iter().next()).unwrap_or(Value::Null);
        Ok(json!({"clip": clip, "name": props["editbrain.name"], "media": media, "length": info["length"], "rate": info["rate"], "size": [info["width"], info["height"]]}))
    }

    /// A plane's name and its corners on each of a clip's frames first to last (null where
    /// it is not tracked), from its track.
    fn gen_plane(&mut self, plane: u64, clip: u64, first: i64, last: i64) -> Result<(String, Value)> {
        let p = self.editing.playing()?;
        let a = p.annotations.get(&plane).ok_or_else(|| anyhow!(tx!("no track {plane}")))?;
        ensure!(a.kind == timeline::tracks::PLANE && a.target == clip, tx!("track {plane} isn't a plane on clip {clip}"));
        let props = serde_json::to_value(&a.props)?;
        let reference: Vec<[f64; 2]> = serde_json::from_value(props["track.corners"].clone()).map_err(|_| anyhow!(tx!("the plane has no corners")))?;
        ensure!(reference.len() == 4, tx!("the plane has no corners"));
        ensure!(last >= first && last - first < 100_000, tx!("made inside a plane needs the frames it is tracked over"));
        let samples = timeline::tracks::parse(&props[timeline::tracks::SAMPLES]);
        let corners: Vec<Value> = (first..=last).map(|f| timeline::tracks::at(&samples, f as f64).filter(|h| h.len() >= 9).map_or(Value::Null, |h| json!(G::plane_corners(&reference, &h)))).collect();
        Ok((props[timeline::tracks::NAME].as_str().unwrap_or("the plane").to_string(), corners.into()))
    }

    /// The project as a make finds it (generate.rs's plan reads it), and every clip's
    /// name in lower case.
    fn gen_snap(&mut self, req: &Value) -> Result<(Value, HashSet<String>)> {
        ensure!(self.editing.uid().is_some(), tx!("no project is open"));
        let target = self.gen_target(req["sequence"].as_u64().unwrap_or(0))?;
        let rec = self.monitor_of(v1::MonitorRole::Record);
        let record = if rec.sequence != 0 {
            let mut s = self.gen_sequence(rec.sequence)?;
            let (mi, mo) = self.editing.marks(rec.sequence)?;
            (s["frame"], s["marks"]) = (rec.frame.into(), json!([mi, mo]));
            s["shot_at_in"] = self.shot_at(rec.sequence, mi.unwrap_or(0).max(0)).into();
            s
        } else {
            Value::Null
        };
        let src = self.monitor_of(v1::MonitorRole::Source);
        let source = if src.clip != 0 && src.sequence == 0 {
            let mut c = self.gen_clip(src.clip)?;
            let (mi, mo) = self.editing.marks(src.clip)?;
            c["marks"] = json!([mi, mo]);
            c
        } else {
            Value::Null
        };
        // A made clip's piece of video, made again: what it names, as it is now.
        let from = &req["video_from"];
        let given = match (from["sequence"].as_u64().filter(|s| *s != 0), from["clip"].as_u64().filter(|c| *c != 0)) {
            (Some(seq), _) => match self.gen_sequence(seq) {
                Ok(mut s) => {
                    s["shot_at_in"] = self.shot_at(seq, (from["in_s"].as_f64().unwrap_or(0.0).max(0.0) * FLICKS as f64) as i64).into();
                    s
                }
                Err(_) => Value::Null,
            },
            (None, Some(clip)) => self.gen_clip(clip).unwrap_or(Value::Null),
            _ => Value::Null,
        };
        // The shot under the frame it starts from: a kept frame's own place, else the record monitor's.
        let kept = &req["started_from"];
        let started_shot = match (kept["sequence"].as_u64().filter(|s| *s != 0), kept["frame"].as_i64()) {
            (Some(seq), Some(frame)) if req["start_frame_file"].as_u64().is_some_and(|f| f != 0) => match self.gen_sequence(seq) {
                Ok(s) => self.shot_at(seq, frame * FLICKS * s["rate"][1].as_i64().unwrap_or(1001) / s["rate"][0].as_i64().unwrap_or(24000).max(1)),
                Err(_) => String::new(),
            },
            _ if rec.sequence != 0 => self.shot_at(rec.sequence, rec.frame * rec.frame_flicks),
            _ => String::new(),
        };
        let inside = match req["inside"]["clip"].as_u64() {
            Some(clip) => {
                let mut c = self.gen_clip(clip)?;
                let x = &req["inside"];
                let (name, corners) = self.gen_plane(x["plane"].as_u64().unwrap_or(0), clip, x["first"].as_i64().unwrap_or(0), x["last"].as_i64().unwrap_or(0))?;
                (c["plane_name"], c["corners"]) = (name.into(), corners);
                c
            }
            None => Value::Null,
        };
        let names: HashSet<String> = self
            .editing
            .every_object(&|o| o.kind == timeline::clip::CLIP)?
            .iter()
            .filter_map(|o| o.props.get("editbrain.name").and_then(|v| serde_json::to_value(v).ok()).and_then(|v| v.as_str().map(str::to_lowercase)))
            .collect();
        let snap = json!({"target": target, "record": record, "source": source, "active": if self.active == v1::MonitorRole::Source { "source" } else { "record" },
                          "given_video": given, "started_shot": started_shot, "inside": inside, "ask_offsite": self.preference_json(G::ASK_OFFSITE) != Some(Value::Bool(false)),
                          "took": self.preference_json(G::TOOK).unwrap_or(Value::Null)});
        Ok((snap, names))
    }

    /// Whether a Generate must wait for the worker's facts (asked for now, on a thread).
    pub(super) fn generate_waits(&mut self, x: &v1::Generate) -> bool {
        let floor = self.gen_floor();
        let g = &mut self.generation;
        if g.cold.is_some() {
            return false;
        }
        // What this machine may make is asked again when it was said a while ago (ComfyUI
        // set up since, another floor); a service's model is known for good.
        if g.facts.known().is_some_and(|f| f["models"][x.model.as_str()]["service"] == true || g.facts.fresh(&floor)) {
            return false;
        }
        if g.warming.is_none() {
            let (tx, rx) = std::sync::mpsc::channel();
            let facts = g.facts.clone();
            let started = std::thread::Builder::new().name("generation facts".into()).spawn(move || {
                let _ = tx.send(facts.get(&floor, false).map(|_| ()).map_err(|e| format!("{e:#}")));
            });
            match started {
                Ok(_) => self.generation.warming = Some(rx),
                Err(e) => {
                    self.generation.cold = Some(format!("{e:#}"));
                    return false;
                }
            }
        }
        true
    }

    /// The Generates that waited for the facts, served now that they are in (or can't be had).
    pub(super) fn serve_generates(&mut self, published: &mut Instant) {
        let Some(rx) = &self.generation.warming else { return };
        match rx.try_recv() {
            Ok(Ok(())) => {}
            Ok(Err(e)) => self.generation.cold = Some(e),
            Err(std::sync::mpsc::TryRecvError::Empty) => return,
            Err(std::sync::mpsc::TryRecvError::Disconnected) => self.generation.cold = Some("the generation worker stopped".into()),
        }
        self.generation.warming = None;
        for req in std::mem::take(&mut self.generation.waiting) {
            self.serve(req, published);
        }
    }

    /// Generate.
    pub(super) fn generate(&mut self, x: &v1::Generate) -> Result<(u64, String)> {
        ensure!(self.editing.uid().is_some(), tx!("no project is open"));
        let Some(facts) = self.generation.facts.known() else {
            let why = self.generation.cold.take();
            bail!("{}", why.unwrap_or_else(|| "the models aren't known yet: ask again outside a transaction".into()));
        };
        let mut req = Self::gen_req(x)?;
        let service = facts["models"][x.model.as_str()]["service"] == true;
        crate::ai_policy::check(if service { "service" } else { "local" }, if service { "Generating by a service" } else { "Generating a shot" })?;
        let (snap, names) = self.gen_snap(&req)?;
        let plan = G::plan(&req, &facts, &snap, &names, shot_id)?;
        if !service {
            let fits = &facts["local"];
            if !fits["workflows"].as_array().is_some_and(|w| w.iter().any(|n| *n == x.model.as_str())) {
                bail!("{}", fits["why"].as_str().filter(|w| !w.is_empty()).map_or_else(|| format!("this machine doesn't make {} itself", x.model), str::to_owned));
            }
            ensure!(fits["ready"] == true, tx!("no ComfyUI on this machine: set it up first (AI ▸ Set up ComfyUI)"));
        }
        ensure!(!x.prompt.trim().is_empty() || facts["models"][x.model.as_str()]["needs_prompt"] == false, tx!("say what to make"));
        if let Some(missing) = plan["missing"].as_str().filter(|m| !m.is_empty()) {
            bail!("{missing}");
        }
        if let Some(text) = plan["offsite"].as_str().filter(|t| !t.is_empty()) {
            match x.offsite.as_str() {
                "" => return Ok((0, json!({"ask": "offsite", "text": text, "choices": {"send": "Send it", "always": "Send, and don't ask again"}}).to_string())),
                "always" => self.set_pref(G::ASK_OFFSITE, Some(false.into())),
                _ => {}
            }
        }
        if !service {
            let other = self.preference_json(G::MAKING).filter(|m| m.is_object()).is_some_and(|m| m["pid"].as_u64().is_none_or(|p| platform::process::alive(p as u32)));
            ensure!(!self.generation.making_here() && !other, tx!("a shot is being made on this machine already: one at a time"));
        }
        if let Some(last) = plan["video"]["last"].as_i64() {
            req["inside"]["last"] = last.into();
        }
        let name = plan["name"].as_str().unwrap_or("Gen").to_string();
        let folder = work().join(hex(12));
        std::fs::create_dir_all(&folder).with_context(|| tx!("making {folder}", folder = folder.display()))?;
        let started = (|| -> Result<(Vec<u64>, Option<PathBuf>)> {
            let (mut renders, mut image) = (Vec::new(), None);
            let frame = &plan["frame"];
            if let Some(path) = frame["image"].as_str() {
                ensure!(Path::new(path).is_file(), tx!("the picture {path} isn't a file"));
                image = Some(PathBuf::from(path));
            } else if let Some(file) = frame["file"].as_u64() {
                let to = folder.join("start.png");
                std::fs::write(&to, self.editing.file(file)?.data)?;
                image = Some(to);
            } else if let Some(at) = frame["at"].as_i64() {
                let to = folder.join("frame");
                std::fs::create_dir_all(&to)?;
                renders.push(self.export_frames(&v1::ExportFrames {
                    sequence: frame["sequence"].as_u64().unwrap_or(0),
                    frames: vec![at],
                    folder: to.display().to_string(),
                    format: "png".into(),
                    name: "start".into(),
                    ..Default::default()
                })?);
            }
            let video = &plan["video"];
            if let Some(seq) = video["sequence"].as_u64() {
                let fps = video["rate"][0].as_f64().unwrap_or(24000.0) / video["rate"][1].as_f64().unwrap_or(1001.0);
                // A working file, not a delivery: its voices are not asked about.
                renders.push(self.queue_render(&v1::Render {
                    sequence: seq,
                    from: (video["in_s"].as_f64().unwrap_or(0.0) * fps).round() as i64,
                    to: (video["out_s"].as_f64().unwrap_or(0.0) * fps).round() as i64,
                    preset: "H.264".into(),
                    path: folder.join("rendered.mp4").display().to_string(),
                    unagreed_voices: "go".into(),
                    ..Default::default()
                })?);
            }
            Ok((renders, image))
        })();
        let (renders, image) = match started {
            Ok(v) => v,
            Err(e) => {
                let _ = std::fs::remove_dir_all(&folder);
                return Err(e);
            }
        };
        let g = &mut self.generation;
        let id = g.next;
        g.next += 1;
        while g.jobs.len() >= KEPT
            && let Some(old) = g.jobs.iter().position(|j| j.phase == Phase::Done)
        {
            g.jobs.remove(old);
        }
        g.jobs.push(Job {
            id,
            name: name.clone(),
            model: x.model.clone(),
            title: plan["title"].as_str().unwrap_or(&x.model).to_string(),
            service,
            state: "making",
            stage: if renders.is_empty() { String::new() } else if plan["video"]["sequence"].is_u64() { "cutting the video".into() } else { "saving the frame".into() },
            started: now(),
            began: Instant::now(),
            took: None,
            about: plan["about_s"].clone(),
            usd: x.agreed_usd,
            error: String::new(),
            clip: None,
            format: String::new(),
            cut: String::new(),
            kept: None,
            request: req,
            plan,
            phase: Phase::Renders,
            stop: Arc::new(AtomicBool::new(false)),
            project: self.editing.uid(),
            folder,
            renders,
            image,
            frame_file: None,
            ingest: None,
        });
        if !service {
            // The machine to the model: playback stopped, the decoded frames let go.
            let j = self.generation.job(id).expect("just made");
            let making = json!({"id": id, "label": j.name, "workflow": j.model, "by": if x.by.is_empty() { "editbrain" } else { x.by.as_str() }, "pid": std::process::id(),
                                "started": j.started, "about_s": j.about, "seconds": 0, "state": "starting ComfyUI"});
            self.set_pref(G::MAKING, Some(making));
            self.hold_playback();
            for s in [self.session.as_mut(), self.parked.session.as_mut()].into_iter().flatten() {
                let _ = s.transport.evict_caches();
            }
        }
        if self.generation.job(id).is_some_and(|j| j.renders.is_empty()) {
            self.gen_dispatch(id);
        }
        Ok((0, json!({"job": id, "name": name}).to_string()))
    }

    fn hold_playback(&mut self) {
        for s in [self.session.as_mut(), self.parked.session.as_mut()].into_iter().flatten() {
            if matches!(s.transport.motion(), Motion::Playing { num, .. } if num != 0) {
                let _ = s.transport.pause();
            }
        }
    }

    /// A make's thread started: everything it needs of the engine given to it.
    fn gen_dispatch(&mut self, id: u64) {
        let (limit, spent) = self.gen_money();
        let floor = self.gen_floor();
        let facts = self.generation.facts.known();
        let tx = self.generation.tx.clone();
        let Some(j) = self.generation.job(id) else { return };
        let req = j.request.clone();
        let facts = facts.map(|f| json!({"inside": f["inside"]})).unwrap_or(Value::Null);
        let input = json!({"plan": j.plan, "req": req, "facts": facts, "folder": j.folder, "base": G::file_name(&j.name), "limit": limit, "spent": spent, "floor": floor, "image": j.image});
        j.phase = Phase::Thread;
        let stop = j.stop.clone();
        let back = tx.clone();
        let started = std::thread::Builder::new().name("generate".into()).spawn(move || {
            let r = make(&input, id, &stop, &tx);
            let _ = tx.send((id, Msg::Done(r)));
        });
        if let Err(e) = started {
            let _ = back.send((id, Msg::Done(Err(e.into()))));
        }
    }

    /// A make ended without its shot: said, its working folder removed, the machine
    /// given back.
    fn gen_fail(&mut self, id: u64, why: String) {
        let Some(j) = self.generation.job(id) else { return };
        (j.state, j.error, j.phase, j.took) = ("failed", why, Phase::Done, Some(j.began.elapsed().as_secs_f64()));
        j.stage.clear();
        if j.kept.is_none() {
            let _ = std::fs::remove_dir_all(&j.folder);
        }
        let (local, renders) = (!j.service, std::mem::take(&mut j.renders));
        for r in renders {
            let _ = self.renderer.cancel(r);
        }
        if local {
            self.set_pref(G::MAKING, None);
        }
    }

    /// CancelGenerate.
    pub(super) fn cancel_generate(&mut self, x: &v1::CancelGenerate) -> Result<(u64, String)> {
        let mut told = 0;
        let mut ended = Vec::new();
        for j in self.generation.jobs.iter_mut().filter(|j| (x.job == 0 || j.id == x.job) && matches!(j.phase, Phase::Renders | Phase::Thread)) {
            j.stop.store(true, Ordering::Relaxed);
            told += 1;
            if j.phase == Phase::Renders {
                ended.push(j.id);
            }
        }
        ensure!(x.job == 0 || told > 0 || self.generation.jobs.iter().any(|j| j.id == x.job), tx!("no generation job {job}", job = x.job));
        for id in ended {
            self.gen_fail(id, "canceled".into());
        }
        Ok((0, json!({"cancelled": told}).to_string()))
    }

    /// Generation, each turn of the loop: what the makes' threads say taken in, each
    /// whose renders are done started, each whose clip is in its bin finished; and while
    /// one is made on this machine, playback kept stopped.
    pub(super) fn follow_generate(&mut self) {
        // "gen.making" left by a process that is gone (this engine before it was started
        // again, a shell that set it for a test shot) holds no one's editing.
        if self.generation.looked.is_none_or(|t| t.elapsed() > Duration::from_secs(2)) {
            let first = self.generation.looked.is_none();
            self.generation.looked = Some(Instant::now());
            self.generation.facts.idle();
            if !self.generation.making_here()
                && let Some(m) = self.preference_json(G::MAKING)
            {
                let pid = m["pid"].as_u64();
                if pid.is_some_and(|p| !platform::process::alive(p as u32) || (first && p == std::process::id() as u64)) {
                    self.set_pref(G::MAKING, None);
                }
            }
        }
        if self.generation.jobs.iter().all(|j| j.phase == Phase::Done) {
            return;
        }
        while let Ok((id, msg)) = self.generation.rx.try_recv() {
            match msg {
                Msg::Stage(what) => {
                    let Some(j) = self.generation.job(id) else { continue };
                    if j.stage == what {
                        continue;
                    }
                    j.stage = what.clone();
                    if !j.service
                        && let Some(mut m) = self.preference_json(G::MAKING).filter(Value::is_object)
                    {
                        m["state"] = what.into();
                        self.set_pref(G::MAKING, Some(m));
                    }
                }
                Msg::Done(Err(e)) => self.gen_fail(id, why(&e)),
                Msg::Done(Ok(made)) => {
                    if let Err(e) = self.gen_made(id, made) {
                        self.gen_fail(id, format!("{e:#}"));
                    }
                }
            }
        }
        // Renders done: the make's thread starts.
        let waiting: Vec<(u64, Vec<u64>, bool)> = self.generation.jobs.iter().filter(|j| j.phase == Phase::Renders).map(|j| (j.id, j.renders.clone(), j.plan["video"]["sequence"].is_u64())).collect();
        if !waiting.is_empty() {
            let renders = self.renderer.jobs();
            for (id, ids, cut) in waiting {
                let mine: Vec<_> = ids.iter().map(|r| renders.iter().find(|j| j.id == *r)).collect();
                if let Some(bad) = mine.iter().find_map(|j| match j {
                    None => Some("its render was cleared".to_string()),
                    Some(j) if matches!(j.state, "failed" | "cancelled") => Some(if j.note.is_empty() { j.state.to_string() } else { j.note.clone() }),
                    _ => None,
                }) {
                    self.gen_fail(id, format!("{}: {bad}", if cut { "the piece of the cut couldn't be rendered" } else { "the frame couldn't be saved" }));
                } else if mine.iter().all(|j| j.is_some_and(|j| j.state == "done")) {
                    if let Some(j) = self.generation.job(id) {
                        j.renders.clear();
                        self.gen_dispatch(id);
                    }
                }
            }
        }
        // Clips in their bin: each make finished.
        if self.generation.jobs.iter().any(|j| j.phase == Phase::Ingest) && !(self.editing.in_transaction() || self.editing.in_preview()) {
            let ingests = self.ingester.jobs();
            let coming: Vec<(u64, (String, i64), u64)> = self.generation.jobs.iter().filter(|j| j.phase == Phase::Ingest).filter_map(|j| j.ingest.clone().map(|(i, t)| (j.id, i, t))).collect();
            for (id, ingest, token) in coming {
                let r = match self.dialogue.brought.remove(&token) {
                    Some(r) => Some(r),
                    None => match ingests.iter().find(|i| i.library == ingest.0 && i.job == ingest.1) {
                        Some(i) if i.moved_to.is_some() => {
                            if let Some(j) = self.generation.job(id) {
                                j.ingest = Some((i.moved_to.clone().expect("some"), token));
                            }
                            None
                        }
                        Some(i) if matches!(i.state.as_str(), "queued" | "running" | "full" | "done") => None,
                        Some(i) => Some(Err(format!("{}: {}", i.state, i.note))),
                        None => Some(Err("its ingest was cleared".into())),
                    },
                };
                match r {
                    None => {}
                    Some(Ok(clip)) => self.gen_in(id, clip),
                    Some(Err(e)) => {
                        // The file is all there is of it: kept, and said.
                        let kept = self.generation.job(id).map(|j| {
                            j.kept = Some(j.folder.clone());
                            j.folder.display().to_string()
                        });
                        self.gen_fail(id, format!("made, but it didn't come into the library: {e} (kept in {})", kept.unwrap_or_default()));
                    }
                }
            }
        }
        if self.generation.making_here() {
            self.hold_playback();
        }
    }

    /// What a make's thread made, taken in: what was paid counted, the file ingested
    /// into the Generated bin with what made it.
    fn gen_made(&mut self, id: u64, made: Made) -> Result<()> {
        if let Some(paid) = made.paid {
            self.spend(paid);
            if let Some(j) = self.generation.job(id) {
                j.usd = made.usd;
            }
        }
        if let Some(e) = made.error {
            bail!("{e}");
        }
        let Some(j) = self.generation.job(id) else { return Ok(()) };
        ensure!(j.project == self.editing.uid(), tx!("another project is open"));
        let out = &made.out;
        let (took, format) = (out["took"].as_f64().unwrap_or(0.0), out["format"].as_str().unwrap_or_default().to_string());
        let usd = made.usd.filter(|_| j.service);
        let base = G::file_name(&j.name);
        let mut props = G::props(&j.plan, &j.request, &out["worker"], usd, took, &stamp(), &format, &base);
        (j.took, j.format, j.usd) = (Some(took), format, usd);
        j.stage = "bringing it in".into();
        let (started, path) = (j.plan["started_from"].clone(), out["path"].as_str().unwrap_or_default().to_string());
        if let Some(data) = made.frame {
            let name = format!("started from {} {}.png", started["name"].as_str().filter(|n| !n.is_empty()).unwrap_or("a frame"), started["timecode"].as_str().unwrap_or(""));
            let (file, _) = self.sub(K::PutFile(v1::PutFile { name: name.replace(" .png", ".png"), data }))?;
            let mut from = started.clone();
            from["file"] = file.into();
            props["gen.started_from"] = from;
            if let Some(j) = self.generation.job(id) {
                j.frame_file = Some(file);
            }
        }
        let (_, reply) = self.sub(K::Ingest(v1::Ingest {
            paths: vec![path.clone()],
            bin: G::BIN.into(),
            clip_props_json: props.to_string(),
            ..Default::default()
        }))?;
        let jobs: Value = serde_json::from_str(&reply)?;
        let (library, n) = (jobs[0]["library"].as_str().unwrap_or_default().to_string(), jobs[0]["job"].as_i64().unwrap_or(0));
        let keep = |s: &mut Self, why: String| {
            let kept = s.generation.job(id).map(|j| {
                j.kept = Some(j.folder.clone());
                j.folder.display().to_string()
            });
            anyhow!(tx!("made, but it didn't come into the library: {why} (kept in {kept})", kept = kept.unwrap_or_default()))
        };
        if matches!(jobs[0]["state"].as_str(), Some("rejected" | "failed")) {
            return Err(keep(self, format!("{}: {}", jobs[0]["state"].as_str().unwrap_or(""), jobs[0]["note"].as_str().unwrap_or_default())));
        }
        self.dialogue.token += 1;
        let token = self.dialogue.token;
        match self.into_bins.iter_mut().rev().find(|b| b.made.is_none() && b.ingest.as_ref().is_some_and(|(l, j)| *l == library && *j == n)) {
            Some(b) => b.made = Some(token),
            None => return Err(keep(self, "its ingest was not queued".into())),
        }
        if let Some(j) = self.generation.job(id) {
            (j.phase, j.ingest) = (Phase::Ingest, Some(((library, n), token)));
        }
        Ok(())
    }

    /// A make's clip is in its bin: the frame it started from kept with it, the clip cut
    /// in when asked, its working folder removed.
    fn gen_in(&mut self, id: u64, clip: u64) {
        let Some(j) = self.generation.job(id) else { return };
        j.clip = Some(clip);
        let (req, started, file, same) = (j.request.clone(), j.plan["started_from"].clone(), j.frame_file, j.project == self.editing.uid());
        let _ = std::fs::remove_dir_all(&j.folder);
        let mut said = String::new();
        if let Some(file) = file.filter(|_| same) {
            // The picture the clip holds, as one dropped on it is.
            let label = format!(
                "Started from: {}{}",
                started["name"].as_str().filter(|n| !n.is_empty()).unwrap_or("the record monitor"),
                started["timecode"].as_str().filter(|t| !t.is_empty()).map(|t| format!(", {t}")).unwrap_or_default()
            );
            let r = self.sub(K::AddAnnotation(v1::AddAnnotation {
                target: clip,
                kind: "editbrain.image".into(),
                start: 0,
                dur: 0,
                props_json: json!({"editbrain.file": file, "editbrain.name": label}).to_string(),
                label: text::tr(tx_later!("Keep the frame it started from")),
                replaces: 0,
            }));
            if let Err(e) = r {
                said = format!("the frame it started from wasn't kept with it: {e:#}");
            }
        }
        let cut = if req["cut_in"] == true {
            if same { self.gen_cut_in(&req, clip).unwrap_or_else(|e| format!("not cut in: {e:#}")) } else { "not cut in: another project is open".into() }
        } else {
            String::new()
        };
        let Some(j) = self.generation.job(id) else { return };
        (j.state, j.phase, j.cut, j.error) = ("made", Phase::Done, cut, said);
        j.stage.clear();
        let (service, model, took) = (j.service, j.model.clone(), j.took);
        if service {
            if let Some(t) = took {
                let kept = G::took_with(self.preference_json(G::TOOK), &model, t);
                self.set_pref(G::TOOK, Some(kept));
            }
        } else {
            self.set_pref(G::MAKING, None);
        }
    }

    /// The made clip's picture overwritten into the cut, one undo step; what was done.
    fn gen_cut_in(&mut self, req: &Value, clip: u64) -> Result<String> {
        let length = self.clips_info(&[clip])?.first().and_then(|c| c["length"].as_i64()).unwrap_or(0);
        let inside = &req["inside"];
        let (seq, at, dur) = if inside.is_object() {
            let seq = inside["sequence"].as_u64().filter(|s| *s != 0).ok_or_else(|| anyhow!(tx!("the shot is in no sequence")))?;
            (seq, inside["at"].as_i64().unwrap_or(0), length)
        } else {
            let rec = self.monitor_of(v1::MonitorRole::Record);
            ensure!(rec.sequence != 0, tx!("no sequence on the record monitor"));
            (rec.sequence, rec.frame * rec.frame_flicks, if length > 0 { length } else { 5 * FLICKS })
        };
        self.one_step(&text::tr(tx_later!("Cut in the made shot")), |s| {
            let tl = s.timeline_json(seq, 0, -1, &[])?;
            let mut video: Vec<&Value> = tl["tracks"].as_array().into_iter().flatten().filter(|t| t["kind"].as_str().is_some_and(|k| k.eq_ignore_ascii_case("video"))).collect();
            video.sort_by_key(|t| t["number"].as_u64().unwrap_or(0));
            let add = |s: &mut Self, name: String| -> Result<u64> {
                Ok(s.sub(K::AddTrack(v1::AddTrack {
                    sequence: seq,
                    kind: v1::TrackKind::Video as i32,
                    name,
                    number: 0,
                    close_gaps: false, ..Default::default()
                }))?
                .0)
            };
            let (track, said) = if inside.is_object() {
                let under = inside["above_track"].as_u64().unwrap_or(0);
                match video.iter().find(|t| t["number"].as_u64().unwrap_or(0) > under) {
                    Some(t) => (t["id"].as_u64().unwrap_or(0), format!("cut in on {}", t["name"].as_str().filter(|n| !n.is_empty()).unwrap_or("the track above"))),
                    None => {
                        let name = format!("V{}", video.len() + 1);
                        (add(s, name.clone())?, format!("cut in on {name}"))
                    }
                }
            } else {
                let v2 = match tl["tracks"].as_array().into_iter().flatten().find(|t| t["name"] == "V2") {
                    Some(t) => t["id"].as_u64().unwrap_or(0),
                    None => add(s, "V2".into())?,
                };
                (v2, "cut in at the playhead on V2".to_string())
            };
            let edit = json!({"kind": "overwrite", "sequence": seq, "clip": clip, "tracks": ["V1"], "source_in": 0, "dur": dur, "at": at, "patch": {"V1": track}, "precision": null,
                              "props": {}, "unpatched": null});
            s.sub(K::EditSource(v1::EditSource {
                edit_json: edit.to_string(),
                label: text::tr(tx_later!("Cut in the made shot")),
                rules: Some(v1::EditRules::default()),
            }))?;
            Ok(said)
        })
    }

    /// What the generation worker says, to ask it from another thread.
    pub(super) fn generation_facts(&self) -> Arc<Facts> {
        self.generation.facts.clone()
    }

    /// GetGenerators: asked of the worker on a thread of its own.
    pub(super) fn generators_job(&mut self, q: &v1::GetGenerators) -> Result<impl FnOnce() -> Result<Value> + Send + 'static> {
        let (facts, floor, fresh) = (self.generation.facts.clone(), self.gen_floor(), q.fresh);
        let (limit, spent) = self.gen_money();
        let why_local = crate::ai_policy::why_not("local", "Generating").unwrap_or_default();
        let why_service = crate::ai_policy::why_not("service", "Generating by a service").unwrap_or_default();
        Ok(move || {
            let f = facts.get(&floor, fresh)?;
            let row = |name: &str| {
                let mut m = f["models"][name].clone();
                m["name"] = name.into();
                m
            };
            let mut local = f["local"].clone();
            local["models"] = local["workflows"].as_array().into_iter().flatten().filter_map(Value::as_str).map(row).collect();
            let keyed: HashSet<&str> = f["vendors"].as_array().into_iter().flatten().filter(|v| v["key_kept"] == true).filter_map(|v| v["name"].as_str()).collect();
            let mut services: Vec<Value> = f["models"]
                .as_object()
                .into_iter()
                .flatten()
                .filter(|(_, m)| m["service"] == true && m["inside"] != true && m["vendor"].as_str().is_some_and(|v| keyed.contains(v)))
                .map(|(n, _)| row(n))
                .collect();
            services.sort_by_key(|m| (m["vendor"].as_str().unwrap_or("").to_string(), m["title"].as_str().unwrap_or("").to_lowercase()));
            Ok(json!({"local": local, "services": services, "vendors": f["vendors"], "sounds": f["sounds"], "inside": f["inside"], "limit": limit, "spent": spent,
                      "why_not": why_local, "why_not_service": why_service}))
        })
    }

    /// QuoteGenerate: asked of the service on a thread of its own.
    pub(super) fn quote_generate_job(&mut self, q: &v1::QuoteGenerate) -> Result<impl FnOnce() -> Result<Value> + Send + 'static> {
        crate::ai_policy::check("service", "Asking a service for a price")?;
        ensure!(self.editing.uid().is_some(), tx!("no project is open"));
        let to = self.gen_target(q.sequence)?;
        let (limit, spent) = self.gen_money();
        let facts = self.generation.facts.clone();
        let floor = self.gen_floor();
        let job = json!({"op": "quote", "model": q.model, "size": to["size"], "seconds": q.seconds, "prompt": q.prompt, "sound": q.sound});
        let model = q.model.clone();
        Ok(move || {
            ensure!(facts.get(&floor, false)?["models"][model.as_str()]["service"] == true, tx!("no service's model {model}: GetGenerators lists them"));
            // A worker of its own: the service takes its time, and other questions are not kept waiting.
            let mut w = Worker::start(&speech::command(Which::Generation, None)?)?;
            let got = w.call(&job, &mut |_| {}, &AtomicBool::new(false))?;
            Ok(json!({"usd": got["usd"], "body": got["body"], "for": to, "limit": limit, "spent": spent, "over": G::over(limit, spent, got["usd"].as_f64()), "worded": got["worded"]}))
        })
    }

    /// GetGeneratePlan: the project looked at here, the models and what would be asked of
    /// one on a thread of its own.
    pub(super) fn generate_plan_job(&mut self, q: &v1::GetGeneratePlan) -> Result<impl FnOnce() -> Result<Value> + Send + 'static> {
        let x = q.make.clone().unwrap_or_default();
        let req = Self::gen_req(&x)?;
        let (snap, names) = self.gen_snap(&req)?;
        let (facts, floor) = (self.generation.facts.clone(), self.gen_floor());
        let why = [crate::ai_policy::why_not("local", "Generating").unwrap_or_default(), crate::ai_policy::why_not("service", "Generating by a service").unwrap_or_default()];
        Ok(move || {
            let f = facts.get(&floor, false)?;
            let mut plan = G::plan(&req, &f, &snap, &names, shot_id)?;
            let service = plan["service"] == true;
            plan["why_not"] = why[service as usize].clone().into();
            if plan["why_not"] == "" && !service && !f["local"]["workflows"].as_array().is_some_and(|w| w.iter().any(|n| *n == plan["model"])) {
                plan["why_not"] = format!("This machine doesn't make shots itself: {}.", f["local"]["why"].as_str().filter(|w| !w.is_empty()).unwrap_or("nothing it runs fits")).into();
            }
            let seconds = if plan["video"]["where"] == "inside" { plan["seconds"].clone() } else { req["seconds"].clone() };
            let asked = facts.ask(&json!({"op": "ask", "model": plan["model"], "size": plan["for"]["size"], "rate": plan["for"]["rate"], "seconds": seconds, "prompt": "",
                                         "sound": req["sound"].as_str().filter(|s| !s.is_empty()).unwrap_or("no_music")}))?;
            plan["asks"] = if service { asked["body"].clone() } else { asked["asks"].clone() };
            if let Some(o) = plan.as_object_mut() {
                o.remove("frame");
            }
            if let Some(o) = plan["video"].as_object_mut() {
                o.remove("corners"); // thousands of numbers, the mask's own
            }
            Ok(plan)
        })
    }

    /// GetGenerated: the clip's properties read here, the model's name on a thread of its own.
    pub(super) fn generated_job(&mut self, q: &v1::GetGenerated) -> Result<impl FnOnce() -> Result<Value> + Send + 'static> {
        let props = self.object_props(q.clip)?;
        let (facts, floor) = (self.generation.facts.clone(), self.gen_floor());
        Ok(move || {
            if !props["gen.workflow"].is_string() {
                return Ok(Value::Null);
            }
            Ok(G::recipe_of(&props, &*facts.get(&floor, false)?).unwrap_or(Value::Null))
        })
    }
}

/// The answers of the generation queries worked out on threads of their own.
pub(super) fn generators_reply(v: Value) -> query_reply::Kind {
    query_reply::Kind::Generators(v1::Generators { json: v.to_string() })
}

pub(super) fn quote_reply(v: Value) -> query_reply::Kind {
    query_reply::Kind::QuoteGenerate(v1::GenerateQuote { json: v.to_string() })
}

pub(super) fn plan_reply(v: Value) -> query_reply::Kind {
    query_reply::Kind::GeneratePlan(v1::GeneratePlan { json: v.to_string() })
}

pub(super) fn generated_reply(v: Value) -> query_reply::Kind {
    query_reply::Kind::Generated(v1::Generated { json: v.to_string() })
}
