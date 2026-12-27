//! Dialogue's commands and queries (docs/dialogue-synth-spec.md): a line of the cut fixed
//! (FixLine, JoinTakes, PutTakeIn), a temporary voice-over (MakeVoiceOver, SayAgain), the
//! project's voices and their consent (CheckVoice, KeepVoice, DesignVoice,
//! SetVoiceConsent, RemoveVoice), and what a sequence holds of synthetic speech
//! (GetSyntheticSpeech; Render and ExportInterchange ask about voices not agreed to).
//!
//! Each job is taken on the engine's thread as far as the project says (the line, the
//! voice, what the policy allows), then run on the dialogue thread, one after another:
//! the files found where they are now, the speech made by the workers (speech.rs). What
//! it made comes back to the engine's loop (`follow_dialogue`), which ingests it into
//! the project's library and, once its clip is in its bin, makes the edit as one undo
//! step. Jobs are told in status while they wait or run; the last sixteen are kept for
//! GetDialogueJobs.

use text::{tx, tx_later};
use std::collections::{HashMap, VecDeque};
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::mpsc::{Receiver, Sender};
use std::sync::{Arc, Condvar, Mutex};
use std::time::{Duration, Instant};

use anyhow::{Result, anyhow, bail, ensure};
use api::v1::{self, command::Kind as K, query_reply};
use serde_json::{Value, json};

use super::Controller;
use crate::dialogue::{self as D, FLICKS};
use crate::speech::{self, Said, Which, Worker};

/// Finished jobs kept for GetDialogueJobs.
const KEPT: usize = 16;
/// The workers are let go once nothing has been asked for this long.
const IDLE: Duration = Duration::from_secs(12 * 60);

fn flicks(seconds: f64) -> i64 {
    (seconds * FLICKS as f64).round() as i64
}

fn ceil_to(t: i64, frame: i64) -> i64 {
    -(-t).div_euclid(frame) * frame
}

pub(super) fn hex(n: usize) -> String {
    let mut b = vec![0u8; n.div_ceil(2)];
    if getrandom::fill(&mut b).is_err() {
        let t = std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).map_or(0, |d| d.as_nanos());
        b.iter_mut().enumerate().for_each(|(i, x)| *x = (t >> (8 * (i % 16))) as u8);
    }
    b.iter().map(|x| format!("{x:02x}")).collect::<String>()[..n].to_string()
}

/// Working folders: what the workers make before it is in the library.
fn work() -> PathBuf {
    shared::cache_root().join("dialogue")
}

/// Now as a recipe says it: local time with its offset, "2026-10-30T14:05:09-0400".
fn stamp() -> String {
    let now = platform::time::now_secs();
    let Some(l) = platform::time::local(now) else { return String::new() };
    // The days since 1970 of a date (Howard Hinnant's days_from_civil).
    let days = |y: i64, m: i64, d: i64| {
        let y = if m <= 2 { y - 1 } else { y };
        let era = y.div_euclid(400);
        let yoe = y - era * 400;
        let doy = (153 * (m + if m > 2 { -3 } else { 9 }) + 2) / 5 + d - 1;
        era * 146097 + yoe * 365 + yoe / 4 - yoe / 100 + doy - 719468
    };
    let as_utc = days(l.year as i64, l.month as i64, l.day as i64) * 86400 + l.hour as i64 * 3600 + l.minute as i64 * 60 + l.second as i64;
    let off = as_utc - now;
    format!(
        "{:04}-{:02}-{:02}T{:02}:{:02}:{:02}{}{:02}{:02}",
        l.year,
        l.month,
        l.day,
        l.hour,
        l.minute,
        l.second,
        if off < 0 { '-' } else { '+' },
        off.abs() / 3600,
        off.abs() % 3600 / 60
    )
}

pub(super) fn month() -> String {
    platform::time::local(platform::time::now_secs()).map_or_else(String::new, |l| format!("{:04}-{:02}", l.year, l.month))
}

/// The file of media key "<library>#<id>", where it is now.
pub(super) fn media_path(key: &str) -> Result<String> {
    let (lib, id) = key.rsplit_once('#').ok_or_else(|| anyhow!(tx!("{key}: not a media key")))?;
    let id: i64 = id.parse().map_err(|_| anyhow!(tx!("{key}: not a media key")))?;
    let got = super::list_media(&v1::ListMedia {
        library: lib.into(),
        ids: vec![id],
        as_kept: false,
    })?;
    got.media
        .into_iter()
        .find(|m| m.id == id)
        .map(|m| m.path)
        .filter(|p| !p.is_empty())
        .ok_or_else(|| anyhow!(tx!("the media {key} isn't in its library")))
}

fn stem(path: &str) -> String {
    Path::new(path).file_stem().map(|s| s.to_string_lossy().into_owned()).unwrap_or_default()
}

fn base(path: &str) -> String {
    Path::new(path).file_name().map(|s| s.to_string_lossy().into_owned()).unwrap_or_default()
}

fn capital(s: &str) -> String {
    let mut c = s.chars();
    c.next().map_or_else(String::new, |f| f.to_uppercase().chain(c).collect())
}

/// A job as the engine keeps it.
struct Job {
    id: u64,
    kind: &'static str,
    state: &'static str,
    stage: String,
    progress: f64,
    error: String,
    /// What GetDialogueJobs gives of it.
    result: Value,
    /// What later commands need of it (a fix's line, plan and takes in full).
    keep: Value,
    project: Option<String>,
}

/// Work for the dialogue thread: `what` done with `input` for a job.
struct Task {
    job: u64,
    what: &'static str,
    input: Value,
}

#[derive(Default)]
struct State {
    jobs: Vec<Job>,
    queue: VecDeque<Task>,
    next: u64,
    running: Option<u64>,
    over: bool,
}

struct Shared {
    state: Mutex<State>,
    wake: Condvar,
    /// The running job is to stop (CancelDialogue).
    stop: AtomicBool,
}

/// A file on its way into a bin as a clip.
struct Coming {
    ingest: (String, i64),
    token: u64,
    clip: Option<u64>,
}

/// What a job made, ingested, waiting for its clips to make its edit.
struct Bring {
    job: u64,
    then: &'static str,
    data: Value,
    files: Vec<Coming>,
}

/// Dialogue jobs: the queue, the thread and what waits on ingests.
pub struct Dialogue {
    shared: Arc<Shared>,
    started: bool,
    back: Receiver<(u64, &'static str, Result<Value>)>,
    back_tx: Sender<(u64, &'static str, Result<Value>)>,
    bringing: Vec<Bring>,
    pub(super) token: u64,
    /// Clips made of ingests asked for here, by token: the clip, or why not.
    pub(super) brought: HashMap<u64, std::result::Result<u64, String>>,
}

impl Default for Dialogue {
    fn default() -> Self {
        let (back_tx, back) = std::sync::mpsc::channel();
        Dialogue {
            shared: Arc::new(Shared {
                state: Mutex::new(State { next: 1, ..State::default() }),
                wake: Condvar::new(),
                stop: AtomicBool::new(false),
            }),
            started: false,
            back,
            back_tx,
            bringing: Vec::new(),
            token: 0,
            brought: HashMap::new(),
        }
    }
}

impl Drop for Dialogue {
    fn drop(&mut self) {
        self.shared.state.lock().unwrap().over = true;
        self.shared.stop.store(true, Ordering::Relaxed);
        self.shared.wake.notify_all();
    }
}

fn job_json(j: &Job) -> Value {
    json!({"job": j.id, "kind": j.kind, "state": j.state, "stage": j.stage, "progress": if j.progress > 0.0 { json!(j.progress) } else { Value::Null }, "error": j.error,
           "result": if j.state == "done" || !j.result.is_null() { j.result.clone() } else { Value::Null }})
}

impl Dialogue {
    fn add(&mut self, kind: &'static str, project: Option<String>, stage: &str) -> u64 {
        let mut st = self.shared.state.lock().unwrap();
        let id = st.next;
        st.next += 1;
        st.jobs.push(Job {
            id,
            kind,
            state: "queued",
            stage: stage.into(),
            progress: 0.0,
            error: String::new(),
            result: Value::Null,
            keep: Value::Null,
            project,
        });
        // The oldest finished go once more than a few are kept.
        while st.jobs.iter().filter(|j| matches!(j.state, "done" | "failed" | "cancelled")).count() > KEPT {
            let old = st.jobs.iter().position(|j| matches!(j.state, "done" | "failed" | "cancelled")).expect("one");
            st.jobs.remove(old);
        }
        id
    }

    fn queue(&mut self, job: u64, what: &'static str, input: Value) -> Result<()> {
        if !self.started {
            let (shared, tx) = (self.shared.clone(), self.back_tx.clone());
            std::thread::Builder::new().name("dialogue".into()).spawn(move || run(&shared, &tx))?;
            self.started = true;
        }
        self.shared.state.lock().unwrap().queue.push_back(Task { job, what, input });
        self.shared.wake.notify_all();
        Ok(())
    }

    fn with<T>(&self, job: u64, f: impl FnOnce(&mut Job) -> T) -> Option<T> {
        self.shared.state.lock().unwrap().jobs.iter_mut().find(|j| j.id == job).map(f)
    }

    fn end(&self, job: u64, r: std::result::Result<Value, String>) {
        self.with(job, |j| match r {
            Ok(v) => {
                (j.state, j.progress, j.result) = ("done", 0.0, v);
                j.error.clear();
            }
            Err(e) => {
                j.state = if e == "stopped" { "cancelled" } else { "failed" };
                j.error = if e == "stopped" { String::new() } else { e };
            }
        });
    }

    /// A job's last step failed: a take that didn't go in leaves its job's takes as they
    /// were (done, saying why); another job has failed.
    fn fail(&self, job: u64, then: &str, why: String) {
        if then == "fix" {
            self.with(job, |j| (j.state, j.error) = ("done", why));
        } else {
            self.end(job, Err(why));
        }
    }

    /// GetDialogueJobs.
    pub(super) fn jobs(&self, job: u64) -> Result<Value> {
        let st = self.shared.state.lock().unwrap();
        let rows: Vec<Value> = st.jobs.iter().filter(|j| job == 0 || j.id == job).map(job_json).collect();
        ensure!(job == 0 || !rows.is_empty(), tx!("no dialogue job {job} (the engine keeps the last {KEPT})"));
        Ok(Value::Array(rows))
    }

    /// Status's dialogue: the jobs queued or running.
    pub(super) fn progress(&self) -> Vec<v1::DialogueProgress> {
        let st = self.shared.state.lock().unwrap();
        st.jobs
            .iter()
            .filter(|j| matches!(j.state, "queued" | "running"))
            .map(|j| v1::DialogueProgress {
                job: j.id,
                kind: j.kind.into(),
                state: j.state.into(),
                stage: j.stage.clone(),
                progress: j.progress,
            })
            .collect()
    }

    fn cancel(&mut self, job: u64) -> usize {
        let mut st = self.shared.state.lock().unwrap();
        let mut n = 0;
        let waiting: Vec<u64> = st.queue.iter().map(|t| t.job).filter(|j| job == 0 || *j == job).collect();
        st.queue.retain(|t| !waiting.contains(&t.job));
        for j in st.jobs.iter_mut().filter(|j| waiting.contains(&j.id)) {
            j.state = "cancelled";
            n += 1;
        }
        if st.running.is_some_and(|r| job == 0 || r == job) {
            self.shared.stop.store(true, Ordering::Relaxed);
            n += 1;
        }
        n
    }
}

// The dialogue thread.

struct Tools<'a> {
    shared: &'a Shared,
    job: u64,
    speech: &'a mut Option<Worker>,
}

impl Tools<'_> {
    fn stage(&self, what: &str) {
        let what = capital(what);
        if let Some(j) = self.shared.state.lock().unwrap().jobs.iter_mut().find(|j| j.id == self.job) {
            (j.stage, j.progress) = (what, 0.0);
        }
    }

    fn hear(&self) -> impl FnMut(Said) + '_ {
        move |s| {
            if let Some(j) = self.shared.state.lock().unwrap().jobs.iter_mut().find(|j| j.id == self.job) {
                match s {
                    Said::Stage(w) => (j.stage, j.progress) = (capital(w), 0.0),
                    Said::Progress(p) => j.progress = p.clamp(0.0, 1.0),
                }
            }
        }
    }

    /// A job for the speech worker, started if it is not running (or was set up elsewhere since).
    fn speech(&mut self, tools: &Value, job: Value) -> Result<Value> {
        let command = speech::command(Which::Speech, tools["speech"].as_str())?;
        if self.speech.as_mut().is_none_or(|w| w.command != command || !w.alive()) {
            *self.speech = Some(Worker::start(&command)?);
        }
        let mut w = self.speech.take().expect("started");
        let r = w.call(&job, &mut self.hear(), &self.shared.stop);
        // One that stopped (or was stopped) is let go: the next job starts another.
        if w.alive() {
            *self.speech = Some(w);
        }
        r
    }

    /// A job for a worker of its own, let go after it: the voice designer, or the services.
    fn once(&mut self, which: Which, tools: &Value, job: Value) -> Result<Value> {
        let mut w = Worker::start(&speech::command(which, tools["design"].as_str())?)?;
        w.call(&job, &mut self.hear(), &self.shared.stop)
    }
}

fn run(shared: &Shared, back: &Sender<(u64, &'static str, Result<Value>)>) {
    let mut worker: Option<Worker> = None;
    let mut last = Instant::now();
    loop {
        let task = {
            let mut st = shared.state.lock().unwrap();
            loop {
                if st.over {
                    return;
                }
                if let Some(t) = st.queue.pop_front() {
                    st.running = Some(t.job);
                    if let Some(j) = st.jobs.iter_mut().find(|j| j.id == t.job) {
                        j.state = "running";
                    }
                    shared.stop.store(false, Ordering::Relaxed);
                    break t;
                }
                st = shared.wake.wait_timeout(st, Duration::from_secs(30)).unwrap().0;
                if worker.is_some() && last.elapsed() > IDLE {
                    worker = None;
                }
            }
        };
        let mut tools = Tools { shared, job: task.job, speech: &mut worker };
        let r = match task.what {
            "fix" => fix(&mut tools, task.input),
            "join" => join(&mut tools, task.input),
            "voice_over" => voice_over(&mut tools, task.input),
            "say_again" => say_again(&mut tools, task.input),
            "check_voice" => check_voice(&mut tools, task.input),
            "design_voice" => design_voice(&mut tools, task.input),
            other => Err(anyhow!(tx!("no dialogue job {other}"))),
        };
        last = Instant::now();
        shared.state.lock().unwrap().running = None;
        if back.send((task.job, task.what, r)).is_err() {
            return;
        }
    }
}

/// A voice as a command gave it (looked up on the engine's thread), found where it is:
/// (its reference file, None for the line's own take; what a recipe says of it).
fn voice_file(voice: &Value) -> Result<(Option<String>, Value)> {
    Ok(match voice["kind"].as_str() {
        Some("take") => (None, json!({"kind": "take", "name": "from the line's own take", "consent": voice["consent"] == true})),
        Some("project") => (
            Some(media_path(voice["media"].as_str().unwrap_or_default())?),
            json!({"kind": "project", "name": voice["name"], "clip": voice["clip"], "consent": voice["consent"] == true}),
        ),
        Some("built-in") => {
            let accent = voice["accent"].as_str().filter(|a| !a.is_empty()).unwrap_or("own");
            let (file, label) = speech::stock_voice(voice["id"].as_str().unwrap_or_default(), accent)?;
            (Some(file), json!({"kind": "built-in", "name": label, "id": voice["id"], "accent": accent}))
        }
        Some("file") => {
            let path = voice["path"].as_str().unwrap_or_default();
            ensure!(Path::new(path).is_file(), tx!("the voice's file {path} isn't there"));
            let mut info = json!({"kind": "file", "path": path});
            if voice["consent"] == true {
                info["consent"] = true.into();
            }
            (Some(path.to_string()), info)
        }
        _ => bail!(tx!("a voice is {{\"kind\": \"take\" | \"project\" | \"built-in\" | \"file\"}}")),
    })
}

/// A take joined into its line: the speech worker's splice.
fn splice(tools: &mut Tools, set: &Value, line: &Value, plan: &Value, take: &Value, opts: &Value, out: &Path) -> Result<Value> {
    let (k, l) = (plan["new_span"][0].as_u64().unwrap_or(0), plan["new_span"][1].as_u64().unwrap_or(0));
    ensure!(k < l && l as usize <= take["words"].as_array().map_or(0, Vec::len), tx!("the take's words don't match the new text"));
    tools.speech(
        set,
        json!({"op": "splice", "original": line["path"], "line": line["range"], "words": line["words"], "span": plan["span"], "candidate": take["path"], "cand_words": take["words"],
               "cand_span": [k, l], "out": out, "all_words": line["all_words"], "room_tone": opts["room_tone"], "loudness": opts["loudness"], "fit": opts["fit"]}),
    )
}

fn seed_of(take: &Value) -> i64 {
    take["seed"].as_i64().unwrap_or(0)
}

/// FixLine's work: the voice, the takes (made here, by a service, or a read turned into
/// the voice), each joined into the line.
fn fix(tools: &mut Tools, x: Value) -> Result<Value> {
    let (mut line, plan, set, opts) = (x["line"].clone(), &x["plan"], &x["tools"], &x["opts"]);
    if line["path"].as_str().is_none_or(str::is_empty) {
        line["path"] = media_path(line["media"].as_str().unwrap_or_default())?.into();
    }
    let folder = work().join(hex(12));
    std::fs::create_dir_all(&folder)?;
    let (voice, mut info) = voice_file(&x["voice"])?;
    let voice = match voice {
        Some(v) => v,
        None => {
            let (lo, hi) = D::voice_stretch(&line)?;
            let v = tools.speech(set, json!({"op": "voice", "media": line["path"], "start": lo, "end": hi, "out": folder.join("voice.wav")}))?;
            v["path"].as_str().unwrap_or_default().to_string()
        }
    };
    let (text, n, seed) = (plan["text"].as_str().unwrap_or_default(), x["n"].as_u64().unwrap_or(3), x["seed"].as_i64().unwrap_or(1));
    let said: Vec<&str> = text.split_whitespace().collect();
    let made_by = x["made_by"].as_str().filter(|m| !m.is_empty()).unwrap_or("here");
    let heard_back = |tools: &mut Tools, path: &Value| -> Result<(Value, String)> {
        let words = tools.speech(set, json!({"op": "align", "audio": path, "text": text}))?["words"].take();
        let heard = tools.speech(set, json!({"op": "hear", "audio": path}))?["text"].as_str().unwrap_or_default().to_string();
        Ok((words, heard))
    };
    let mut usd = 0.0;
    let mut takes: Vec<Value> = match x["read"].as_str().filter(|r| !r.is_empty()) {
        Some(read) => {
            tools.stage("turning the read into the voice");
            let out = folder.join("read.wav");
            let conv = if made_by == "here" {
                tools.speech(set, json!({"op": "convert", "audio": read, "voice": voice, "out": out}))?
            } else {
                tools.once(Which::Services, set, json!({"op": "convert", "engine": made_by, "voice": voice, "read": read, "out": out}))?
            };
            let (words, heard) = heard_back(tools, &conv["path"])?;
            let whole = D::changed(&said, &heard.split_whitespace().collect::<Vec<_>>()).is_none();
            info["read"] = base(read).into();
            vec![json!({"path": conv["path"], "seed": seed, "seconds": conv["seconds"], "words": words, "heard": heard, "match": if whole { 1.0 } else { 0.9 }, "read": read})]
        }
        None if made_by == "here" => {
            let got = tools.speech(set, json!({"op": "generate", "voice": voice, "text": text, "out_dir": folder.join("takes"), "n": n, "seed": seed}))?;
            got["candidates"].as_array().cloned().unwrap_or_default()
        }
        None => {
            // Its price asked first: one that would pass the month's limit is not sent.
            let q = tools.once(Which::Services, set, json!({"op": "quote", "engine": made_by, "text": text, "n": n}))?;
            let over = crate::generate::over(set["limit"].as_f64(), set["spent"].as_f64().unwrap_or(0.0), q["usd"].as_f64());
            ensure!(over.is_empty(), "{over}");
            let got = tools.once(
                Which::Services,
                set,
                json!({"op": "speak", "engine": made_by, "voice": voice, "text": text, "n": n, "seed": seed, "out_dir": folder.join("takes")}),
            )?;
            usd = got["usd"].as_f64().unwrap_or(0.0);
            let made = got["takes"].as_array().cloned().unwrap_or_default();
            let mut out = Vec::new();
            for (k, mut m) in made.iter().cloned().enumerate() {
                tools.stage(&format!("hearing take {} of {}", k + 1, made.len()));
                let (words, heard) = heard_back(tools, &m["path"])?;
                m["match"] = D::heard_match(&said, &heard.split_whitespace().collect::<Vec<_>>()).into();
                (m["words"], m["heard"], m["engine"]) = (words, heard.into(), made_by.into());
                out.push(m);
            }
            out.sort_by(|a, b| b["match"].as_f64().unwrap_or(0.0).total_cmp(&a["match"].as_f64().unwrap_or(0.0)));
            out
        }
    };
    for (k, t) in takes.iter_mut().enumerate() {
        (t["voice"], t["folder"]) = (voice.clone().into(), json!(folder));
        tools.stage(&format!("joining take {} into the line", k + 1));
        let out = folder.join(format!("line-{}.wav", seed_of(t)));
        t["made"] = splice(tools, set, &line, plan, t, opts, &out)?;
    }
    Ok(json!({"line": line, "plan": plan, "voice": info, "takes": takes, "usd": usd}))
}

/// JoinTakes's work: each take joined in again, under a name of its own.
fn join(tools: &mut Tools, x: Value) -> Result<Value> {
    let (line, plan, set, opts) = (&x["line"], &x["plan"], &x["tools"], &x["opts"]);
    let digit = |k: &str| if opts[k] == true { 1 } else { 0 };
    let mut takes = x["takes"].as_array().cloned().unwrap_or_default();
    for (k, t) in takes.iter_mut().enumerate() {
        tools.stage(&format!("joining take {} into the line", k + 1));
        let out = PathBuf::from(t["folder"].as_str().unwrap_or_default()).join(format!("line-{}-{}{}{}.wav", seed_of(t), digit("room_tone"), digit("loudness"), digit("fit")));
        t["made"] = splice(tools, set, line, plan, t, opts, &out)?;
    }
    Ok(json!({"takes": takes}))
}

/// MakeVoiceOver's work: the script spoken, a file a paragraph.
fn voice_over(tools: &mut Tools, x: Value) -> Result<Value> {
    let (voice, info) = voice_file(&x["voice"])?;
    let voice = voice.ok_or_else(|| anyhow!(tx!("a voice-over needs a voice: one of the project's, a built-in one or a file")))?;
    let folder = work().join(hex(12));
    let got = tools.speech(
        &x["tools"],
        json!({"op": "vo", "voice": voice, "paragraphs": x["paragraphs"], "out_dir": folder, "seed": x["seed"], "sentence_pause_ms": x["sentence_pause_ms"], "target_lufs": x["target_lufs"],
               "pace": x["pace"], "versions": x["versions"], "paragraph_pause_ms": x["paragraph_pause_ms"]}),
    )?;
    Ok(json!({"paragraphs": got["paragraphs"], "versions": got["versions"], "voice": info}))
}

/// SayAgain's work: the paragraph made anew with one sentence said again.
fn say_again(tools: &mut Tools, x: Value) -> Result<Value> {
    let v = &x["voice"];
    let voice = match (v["media"].as_str(), v["path"].as_str()) {
        (Some(media), _) => media_path(media)?,
        (None, Some(path)) if Path::new(path).exists() => path.to_string(),
        _ => bail!(tx!("the voice it was made in can't be found")),
    };
    let paragraph = media_path(x["paragraph"].as_str().unwrap_or_default())?;
    let out = work().join(hex(12)).join("para.wav");
    tools.speech(
        &x["tools"],
        json!({"op": "resay", "voice": voice, "paragraph": paragraph, "sentences": x["sentences"], "index": x["index"], "text": x["text"], "seed": x["seed"], "out": out, "pace": x["pace"]}),
    )
}

/// CheckVoice's work: the stretch cut out and looked at.
fn check_voice(tools: &mut Tools, x: Value) -> Result<Value> {
    let (file, start, end) = match x["media"].as_str() {
        Some(key) => (media_path(key)?, x["start"].clone(), x["end"].clone()),
        None => (x["path"].as_str().unwrap_or_default().to_string(), Value::Null, Value::Null),
    };
    let out = work().join(format!("voice-{}.wav", hex(8)));
    let v = tools.speech(&x["tools"], json!({"op": "voice", "media": file, "start": start, "end": end, "out": out}))?;
    let (name, about) = match (x["kind"].as_str(), start.as_f64(), end.as_f64()) {
        (Some("recorded"), _, _) => ("My voice".to_string(), "recorded with Record my voice".to_string()),
        (_, Some(a), Some(b)) => (stem(&file), format!("from {}, {a:.1} to {b:.1} s", base(&file))),
        _ => (stem(&file), format!("from {}", base(&file))),
    };
    Ok(json!({"path": v["path"], "seconds": v["seconds"], "warnings": v["warnings"], "name": name, "kind": x["kind"], "about": about}))
}

/// DesignVoice's work: the versions made by the designer, the voice model let go first
/// (the card holds one of them at a time beside a desktop).
fn design_voice(tools: &mut Tools, x: Value) -> Result<Value> {
    if tools.speech.as_mut().is_some_and(Worker::alive) {
        let _ = tools.speech(&x["tools"], json!({"op": "unload"}));
    }
    let folder = work().join(format!("design-{}", hex(8)));
    let got = tools.once(
        Which::Design,
        &x["tools"],
        json!({"op": "design", "description": x["description"], "accent": x["accent"], "n": x["n"], "seed": x["seed"], "out_dir": folder}),
    )?;
    Ok(json!({"versions": got["candidates"]}))
}

/// The services a key is kept for, as the services worker says: asked for at most once a
/// minute.
fn engines_offered() -> Value {
    static SEEN: Mutex<Option<(Instant, Value)>> = Mutex::new(None);
    if let Some((at, v)) = SEEN.lock().unwrap().as_ref()
        && at.elapsed() < Duration::from_secs(60)
    {
        return v.clone();
    }
    let asked = (|| -> Result<Value> {
        let mut w = Worker::start(&speech::command(Which::Services, None)?)?;
        Ok(w.call(&json!({"op": "offered"}), &mut |_| {}, &AtomicBool::new(false))?["engines"].take())
    })();
    let v = match asked {
        Ok(v) if v.is_array() => v,
        Ok(_) => json!([]),
        Err(e) => {
            eprintln!("dialogue: the voice services weren't asked: {e:#}");
            json!([])
        }
    };
    *SEEN.lock().unwrap() = Some((Instant::now(), v.clone()));
    v
}

/// What a take is as GetDialogueJobs gives it.
fn take_view(t: &Value, text: &str) -> Value {
    let whole = t["match"].as_f64().unwrap_or(1.0) >= 0.99;
    let missing = match t["heard"].as_str() {
        Some(heard) if !whole => D::left_out(text, heard),
        _ => Vec::new(),
    };
    let mut v = json!({"seed": t["seed"], "path": t["made"]["path"], "take": t["path"], "heard": t["heard"], "match": t["match"].as_f64().unwrap_or(1.0), "missing": missing,
                       "change": t["made"]["change"], "seconds": t["made"]["seconds"], "tone": t["made"]["tone"], "fit": t["made"]["fit"], "engine": t["engine"].as_str().unwrap_or("chatterbox")});
    if let Some(read) = t["read"].as_str() {
        v["read"] = base(read).into();
    }
    v
}

fn line_view(line: &Value) -> Value {
    let mut l = line.clone();
    if let Some(o) = l.as_object_mut() {
        o.remove("all_words");
    }
    l
}

fn fix_view(keep: &Value) -> Value {
    let text = keep["plan"]["text"].as_str().unwrap_or_default();
    let mut v = json!({"line": line_view(&keep["line"]), "plan": keep["plan"], "voice": keep["voice"], "takes": keep["takes"].as_array().into_iter().flatten().map(|t| take_view(t, text)).collect::<Vec<_>>()});
    if !keep["put"].is_null() {
        v["put"] = keep["put"].clone();
    }
    v
}

impl Controller {
    fn dialogue_tools(&self) -> Value {
        let limit = crate::generate::limit_of(self.preference_json(crate::generate::LIMIT).as_ref());
        let spent = crate::generate::spent_of(self.preference_json(crate::generate::SPENT).as_ref(), &month());
        json!({"speech": self.preference_json(speech::TOOLS), "design": self.preference_json(speech::DESIGN_TOOLS), "limit": limit, "spent": spent})
    }

    pub(super) fn timeline_json(&mut self, sequence: u64, from: i64, to: i64, kinds: &[String]) -> Result<Value> {
        Ok(serde_json::from_str(&self.editing.timeline(sequence, from, to, kinds, &[], false)?.json)?)
    }

    pub(super) fn object_props(&mut self, id: u64) -> Result<Value> {
        let got: Vec<Value> = serde_json::from_str(&self.editing.objects(&[], &[id])?.json)?;
        Ok(got.into_iter().next().map(|mut o| o["props"].take()).unwrap_or(Value::Null))
    }

    /// The media key a clip plays (its first track's).
    fn clip_media(&mut self, clip: u64) -> Result<String> {
        let props = self.object_props(clip)?;
        props["editbrain.tracks"][0]["media"].as_str().map(str::to_owned).ok_or_else(|| anyhow!(tx!("the clip has no file")))
    }

    /// The project's own voices, by name: clips that say they are one.
    fn project_voices(&mut self) -> Result<Vec<Value>> {
        let all: Vec<Value> = serde_json::from_str(&self.editing.objects(&["editbrain.clip".into()], &[])?.json)?;
        let mut out: Vec<Value> = all.iter().filter(|o| o["props"]["voice.name"].is_string()).map(voice_row).collect();
        out.sort_by_key(|v| v["name"].as_str().unwrap_or_default().to_lowercase());
        Ok(out)
    }

    /// A voice as a command names it (voice_json), with what the project says of it.
    fn voice_asked(&mut self, text: &str, or_take: bool) -> Result<Value> {
        let mut v: Value = match text.trim() {
            "" if or_take => json!({"kind": "take"}),
            "" => bail!(tx!("say which voice: {{\"kind\": \"project\", \"clip\"}}, {{\"kind\": \"built-in\", \"id\"}} or {{\"kind\": \"file\", \"path\"}}")),
            t => serde_json::from_str(t).map_err(|e| anyhow!(tx!("voice_json: {e}")))?,
        };
        match v["kind"].as_str() {
            Some("take") if or_take => {}
            Some("project") => {
                let clip = v["clip"].as_u64().ok_or_else(|| anyhow!(tx!("a project voice is named by its clip")))?;
                let props = self.object_props(clip)?;
                ensure!(props["voice.name"].is_string(), tx!("clip {clip} isn't one of the project's voices"));
                (v["name"], v["consent"]) = (props["voice.name"].clone(), (props["voice.consent"] == true).into());
                v["media"] = self.clip_media(clip)?.into();
            }
            Some("built-in") => ensure!(v["id"].is_string(), tx!("a built-in voice is named by its id")),
            Some("file") => ensure!(v["path"].as_str().is_some_and(|p| !p.is_empty()), tx!("a voice from a file needs its path")),
            Some("take") => bail!(tx!("a voice-over needs a voice: one of the project's, a built-in one or a file")),
            _ => bail!(tx!("a voice is {{\"kind\": \"take\" | \"project\" | \"built-in\" | \"file\"}}")),
        }
        Ok(v)
    }

    /// The line said at `at` in a sequence, as far as the project and the transcripts say
    /// (its file's path is found off this thread).
    fn dialogue_line(&mut self, sequence: u64, at: i64) -> Result<Value> {
        let got = self.words(&v1::GetWords { sequence, ..Default::default() })?;
        let rows = got["words"].as_array().cloned().unwrap_or_default();
        let rate = (got["rate"][0].as_i64().unwrap_or(24000), got["rate"][1].as_i64().unwrap_or(1001));
        let mut line = {
            let find = self.find_transcript();
            D::line_at(&rows, rate, &find, at)?
        };
        let (fa, b) = (line["start"].as_i64().unwrap_or(0), line["range"][1].as_f64().unwrap_or(0.0));
        let fb = line["base"].as_i64().unwrap_or(0) + flicks(b);
        let tl = self.timeline_json(sequence, fa, fb, &[])?;
        let track = tl["tracks"]
            .as_array()
            .into_iter()
            .flatten()
            .find(|t| t["items"].as_array().is_some_and(|its| its.iter().any(|it| it["id"] == line["item"])))
            .map(|t| t["id"].clone());
        (line["sequence"], line["track"]) = (sequence.into(), track.unwrap_or(Value::Null));
        Ok(line)
    }

    /// GetDialogueLine: the line found here, its file (and the line as it is, cut out of
    /// it) on a thread of its own.
    pub(super) fn dialogue_line_job(&mut self, q: &v1::GetDialogueLine) -> Result<impl FnOnce() -> Result<Value> + Send + 'static> {
        let mut line = self.dialogue_line(q.sequence, q.at)?;
        let (text, original) = (q.text.trim().to_string(), q.original);
        Ok(move || {
            let path = media_path(line["media"].as_str().unwrap_or_default())?;
            line["name"] = stem(&path).into();
            if original {
                let (a, b) = (line["range"][0].as_f64().unwrap_or(0.0), line["range"][1].as_f64().unwrap_or(0.0));
                let (lib, id) = line["media"].as_str().unwrap_or_default().rsplit_once('#').map(|(l, i)| (l.to_string(), i.to_string())).unwrap_or_default();
                let tag = blake3::hash(format!("{lib}#{id} {a:.4} {b:.4}").as_bytes()).to_hex()[..16].to_string();
                let out = work().join("lines").join(format!("line-{tag}.wav"));
                if !out.exists() {
                    std::fs::create_dir_all(out.parent().expect("in a folder"))?;
                    let made = std::process::Command::new("ffmpeg")
                        .args(["-v", "error", "-y", "-ss", &format!("{a:.4}"), "-t", &format!("{:.4}", b - a), "-i", &path, "-map", "0:a:0", "-ac", "1"])
                        .arg(&out)
                        .status();
                    ensure!(made.is_ok_and(|s| s.success()) && out.exists(), tx!("the line couldn't be cut out of {path}", path = base(&path)));
                }
                line["original"] = json!(out);
            }
            line["path"] = path.into();
            if !text.is_empty() {
                line["plan"] = D::plan(&D::texts(&line["words"]), &text).unwrap_or(Value::Null);
            }
            Ok(line_view(&line))
        })
    }

    /// GetVoices: the project's voices listed here, their files and the services asked
    /// on a thread of its own.
    pub(super) fn voices_job(&mut self) -> Result<impl FnOnce() -> Result<Value> + Send + 'static> {
        let mine = if self.editing.uid().is_some() { self.project_voices()? } else { Vec::new() };
        let tools = self.dialogue_tools();
        let why_local = crate::ai_policy::why_not("local", "Dialogue synthesis").unwrap_or_default();
        let why_service = crate::ai_policy::why_not("service", "it").unwrap_or_default();
        let why_by_service = crate::ai_policy::why_not("service", "Dialogue synthesis by a service").unwrap_or_default();
        Ok(move || {
            let mut voices = mine;
            for v in &mut voices {
                v["path"] = v["media"].as_str().and_then(|m| media_path(m).ok()).unwrap_or_default().into();
            }
            let stock = speech::stock().unwrap_or_else(|_| json!({"accents": {}, "voices": []}));
            let engines: Vec<Value> = engines_offered().as_array().into_iter().flatten().map(|e| json!({"id": e["id"], "title": e["title"], "why_not": why_service})).collect();
            let ready = speech::command(Which::Speech, tools["speech"].as_str()).map(|_| ()).map_err(|e| format!("{e:#}"));
            let design = speech::command(Which::Design, tools["design"].as_str()).map(|_| ()).map_err(|e| format!("{e:#}"));
            Ok(
                json!({"voices": voices, "built_in": stock["voices"], "accents": stock["accents"], "engines": engines, "ready": ready.is_ok(), "why": ready.err().unwrap_or_default(),
                      "design_ready": design.is_ok(), "design_why": design.err().unwrap_or_default(), "why_not": why_local, "why_not_service": why_by_service}),
            )
        })
    }

    /// QuoteVoice: asked of the service on a thread of its own.
    pub(super) fn quote_voice_job(&mut self, q: &v1::QuoteVoice) -> Result<impl FnOnce() -> Result<Value> + Send + 'static> {
        crate::ai_policy::check("service", "Asking a voice service for a price")?;
        ensure!(!q.made_by.is_empty() && q.made_by != "here", tx!("a price is a service's: made_by names one of GetVoices' engines"));
        let tools = self.dialogue_tools();
        let job = json!({"op": "quote", "engine": q.made_by, "text": q.text, "n": if q.takes == 0 { 3 } else { q.takes }});
        Ok(move || {
            let mut w = Worker::start(&speech::command(Which::Services, None)?)?;
            let mut got = w.call(&job, &mut |_| {}, &AtomicBool::new(false))?;
            // The plan's credits are the service's to say; the month's limit is held here.
            if got["over"].as_str().is_none_or(str::is_empty) {
                got["over"] = crate::generate::over(tools["limit"].as_f64(), tools["spent"].as_f64().unwrap_or(0.0), got["usd"].as_f64()).into();
            }
            Ok(got)
        })
    }

    /// The synthetic speech cut into a sequence, each piece with its clip's recipe, in
    /// time order, and the project's voices its recipes name.
    fn synthetic_items(&mut self, sequence: u64) -> Result<(Vec<Value>, Vec<Value>)> {
        let tl = self.timeline_json(sequence, 0, 0, &[])?;
        let mut clips: HashMap<u64, Value> = HashMap::new();
        let mut out = Vec::new();
        for t in tl["tracks"].as_array().into_iter().flatten() {
            for it in t["items"].as_array().into_iter().flatten() {
                let Some(c) = it["source"]["Clip"]["clip"].as_u64() else { continue };
                if !clips.contains_key(&c) {
                    let props = self.object_props(c).unwrap_or(Value::Null);
                    clips.insert(c, props);
                }
                let props = &clips[&c];
                if props["synth.recipe"].is_object() {
                    out.push(json!({"item": it["id"], "track": t["name"], "start": it["start"], "dur": it["dur"], "clip": c, "name": props["editbrain.name"].as_str().unwrap_or(""), "recipe": props["synth.recipe"]}));
                }
            }
        }
        out.sort_by_key(|x| (x["start"].as_i64().unwrap_or(0), x["track"].as_str().unwrap_or_default().to_string()));
        // The voices named: by their clips; one named only by its name is looked for
        // among all the project's.
        let mut mine = Vec::new();
        let mut by_name = false;
        for x in &out {
            let v = &x["recipe"]["voice"];
            if v["kind"] != "project" {
                continue;
            }
            match v["clip"].as_u64() {
                Some(clip) if !mine.iter().any(|m: &Value| m["clip"] == clip) => {
                    let props = self.object_props(clip).unwrap_or(Value::Null);
                    if props["voice.name"].is_string() {
                        mine.push(voice_row(&json!({"id": clip, "props": props})));
                    }
                }
                Some(_) => {}
                None => by_name = true,
            }
        }
        if by_name {
            mine.extend(self.project_voices().unwrap_or_default());
        }
        Ok((out, mine))
    }

    /// GetVoiceOverSentence.
    pub(super) fn voice_over_sentence(&mut self, q: &v1::GetVoiceOverSentence) -> Result<Value> {
        let props = self.object_props(q.clip)?;
        let rec = &props["synth.recipe"];
        Ok(match D::sentence_near(rec, q.source) {
            Some(n) => json!({"index": n, "text": rec["sentences"][n]["text"], "of": rec["sentences"].as_array().map_or(0, Vec::len)}),
            None => Value::Null,
        })
    }

    /// GetSyntheticSpeech.
    pub(super) fn synthetic_speech(&mut self, sequence: u64) -> Result<Value> {
        let (items, mine) = self.synthetic_items(sequence)?;
        let rate = self.editing.model()?.sequence(sequence)?.rate;
        let mut rows: Vec<Value> = items.iter().map(|x| D::report_row(x, &mine)).collect();
        for r in &mut rows {
            (r["in"], r["out"]) = (D::timecode(r["start"].as_i64().unwrap_or(0), rate).into(), D::timecode(r["end"].as_i64().unwrap_or(0), rate).into());
        }
        Ok(json!({"unagreed": D::unagreed(&rows), "rows": rows}))
    }

    /// WriteSyntheticSpeech.
    pub(super) fn write_synthetic_speech(&mut self, x: &v1::WriteSyntheticSpeech) -> Result<(u64, String)> {
        ensure!(!x.path.trim().is_empty(), tx!("say where to write the list"));
        let got = self.synthetic_speech(x.sequence)?;
        let rows = got["rows"].as_array().cloned().unwrap_or_default();
        let path = if x.path.to_lowercase().ends_with(".csv") { PathBuf::from(&x.path) } else { PathBuf::from(format!("{}.csv", x.path)) };
        std::fs::write(&path, D::report_csv(&rows)).map_err(|e| anyhow!(tx!("writing {path}: {e}", path = path.display())))?;
        Ok((0, json!({"path": path, "rows": rows.len()}).to_string()))
    }

    /// Before a render or an export: None to go on; else what to ask, synthetic speech in
    /// the sequence being in voices not agreed to and the choice not stated.
    pub(super) fn ask_unagreed(&mut self, sequence: u64, choice: &str, doing: &str) -> Result<Option<Value>> {
        ensure!(matches!(choice, "" | "go"), tx!("unagreed_voices is \"go\" or empty, not {choice:?}"));
        if choice == "go" {
            return Ok(None);
        }
        // Never stops a render over this: one whose speech can't be read goes on.
        let Ok(got) = self.synthetic_speech(sequence) else { return Ok(None) };
        let bad = got["unagreed"].as_array().cloned().unwrap_or_default();
        if bad.is_empty() {
            return Ok(None);
        }
        Ok(Some(json!({"ask": "unagreed_voices", "voices": bad, "text": D::unagreed_question(&bad, doing), "choices": ["go"]})))
    }

    fn new_job(&mut self, kind: &'static str, stage: &str) -> u64 {
        let project = self.editing.uid();
        self.dialogue.add(kind, project, stage)
    }

    fn job_reply(job: u64) -> Result<(u64, String)> {
        Ok((0, json!({"job": job}).to_string()))
    }

    fn fix_job(&self, job: u64) -> Result<Value> {
        self.dialogue
            .with(job, |j| {
                ensure!(j.kind == "fix", tx!("job {job} isn't a line's takes"));
                ensure!(j.state == "done", if j.state == "failed" { tx!("job {job} is failed: {error}", error = j.error) } else { tx!("job {job} is {state}", state = j.state) });
                Ok(j.keep.clone())
            })
            .ok_or_else(|| anyhow!(tx!("no dialogue job {job} (the engine keeps the last {KEPT})")))?
    }

    /// FixLine.
    pub(super) fn fix_line(&mut self, x: &v1::FixLine) -> Result<(u64, String)> {
        ensure!(self.editing.uid().is_some(), tx!("no project is open"));
        let made_by = if x.made_by.is_empty() { "here" } else { x.made_by.as_str() };
        let elsewhere = made_by != "here";
        let read = !x.read.is_empty();
        crate::ai_policy::check(
            if elsewhere { "service" } else { "local" },
            match (read, elsewhere) {
                (false, false) => "A voice made on this machine",
                (false, true) => "A voice made by a service",
                (true, false) => "A voice changed on this machine",
                (true, true) => "A voice changed by a service",
            },
        )?;
        let tools = self.dialogue_tools();
        if read {
            ensure!(Path::new(&x.read).is_file(), tx!("the read {read} isn't a file", read = x.read));
        }
        let opts = |had: &Value| json!({"room_tone": x.room_tone.unwrap_or(had["room_tone"] != false), "loudness": x.loudness.unwrap_or(had["loudness"] != false), "fit": x.fit});
        let (job, line, plan, voice, seed, opts) = if x.job != 0 {
            let keep = self.fix_job(x.job)?;
            let next = keep["takes"].as_array().into_iter().flatten().map(seed_of).max().unwrap_or(0) + 1;
            let voice = if x.voice_json.trim().is_empty() { keep["asked"].clone() } else { self.voice_asked(&x.voice_json, true)? };
            (x.job, keep["line"].clone(), keep["plan"].clone(), voice, if x.seed != 0 { x.seed } else { next }, opts(&keep["opts"]))
        } else {
            let line = self.dialogue_line(x.sequence, x.at)?;
            let plan = D::plan(&D::texts(&line["words"]), x.text.trim()).ok_or_else(|| anyhow!(tx!("the new words are the line's own")))?;
            let voice = self.voice_asked(&x.voice_json, true)?;
            (0, line, plan, voice, if x.seed != 0 { x.seed } else { 1 }, opts(&Value::Null))
        };
        let mut opts = opts;
        if plan["mode"] != "replace" {
            opts["fit"] = false.into();
        }
        // A service is sent the voice's sound: only one its speaker agreed to.
        if elsewhere && !(voice["kind"] == "built-in" || voice["consent"] == true) {
            return Err(crate::editing::Refused("That voice isn't sent anywhere until its speaker is marked as agreeing.".into()).into());
        }
        speech::command(Which::Speech, tools["speech"].as_str())?;
        let job = if job != 0 {
            self.dialogue.with(job, |j| (j.state, j.stage, j.progress) = ("queued", "Making takes".into(), 0.0));
            job
        } else {
            self.new_job("fix", if read { "Turning the read into the voice" } else { "Making takes" })
        };
        let input = json!({"line": line, "plan": plan, "voice": voice, "n": if read { 1 } else if x.takes == 0 { 3 } else { x.takes }, "seed": seed, "made_by": made_by, "read": x.read, "opts": opts, "tools": tools,
                           "put_in": x.put_in, "more": x.job != 0});
        self.dialogue.with(job, |j| {
            if j.keep.is_null() {
                j.keep = json!({"takes": []});
            }
            j.keep["pending"] = input.clone();
        });
        self.dialogue.queue(job, "fix", input)?;
        Self::job_reply(job)
    }

    /// JoinTakes.
    pub(super) fn join_takes(&mut self, x: &v1::JoinTakes) -> Result<(u64, String)> {
        let keep = self.fix_job(x.job)?;
        ensure!(keep["takes"].as_array().is_some_and(|t| !t.is_empty()), tx!("job {job} has no takes", job = x.job));
        let tools = self.dialogue_tools();
        speech::command(Which::Speech, tools["speech"].as_str())?;
        let opts = json!({"room_tone": x.room_tone.unwrap_or(true), "loudness": x.loudness.unwrap_or(true), "fit": x.fit && keep["plan"]["mode"] == "replace"});
        self.dialogue.with(x.job, |j| {
            (j.state, j.stage, j.progress) = ("queued", "Joining the takes in again".into(), 0.0);
            j.keep["opts"] = opts.clone();
        });
        self.dialogue.queue(x.job, "join", json!({"line": keep["line"], "plan": keep["plan"], "takes": keep["takes"], "opts": opts, "tools": tools}))?;
        Self::job_reply(x.job)
    }

    /// PutTakeIn.
    pub(super) fn put_take_in(&mut self, x: &v1::PutTakeIn) -> Result<(u64, String)> {
        let keep = self.fix_job(x.job)?;
        self.put_take(x.job, &keep, x.take)?;
        Self::job_reply(x.job)
    }

    /// A job's take on its way into the cut: the fixed line ingested, the edit made when
    /// its clip is in the Dialogue bin.
    fn put_take(&mut self, job: u64, keep: &Value, seed: i64) -> Result<()> {
        ensure!(self.dialogue.with(job, |j| j.project.clone()).flatten() == self.editing.uid(), tx!("another project is open"));
        let takes = keep["takes"].as_array().cloned().unwrap_or_default();
        let n = if seed == 0 {
            0
        } else {
            takes.iter().position(|t| seed_of(t) == seed).ok_or_else(|| anyhow!(tx!("job {job} has no take {seed}")))?
        };
        let take = takes.get(n).ok_or_else(|| anyhow!(tx!("job {job} has no takes")))?;
        let (line, plan, made) = (&keep["line"], &keep["plan"], &take["made"]);
        let engine = take["engine"].as_str().unwrap_or("chatterbox");
        let model = match engine {
            "elevenlabs" => "eleven_multilingual_v2",
            "fal_chatterbox" => "fal-ai/chatterbox/text-to-speech",
            _ => "chatterbox",
        };
        let (i, j) = (plan["span"][0].as_u64().unwrap_or(0) as usize, plan["span"][1].as_u64().unwrap_or(0) as usize);
        let replaced: Vec<&str> = D::texts(&line["words"]).into_iter().skip(i).take(j.saturating_sub(i)).collect();
        let voice = if keep["voice"].is_object() {
            keep["voice"].clone()
        } else {
            json!({"kind": "take", "name": "from the line's own take"})
        };
        let text = plan["text"].as_str().unwrap_or_default();
        let recipe = json!({
            "tool": "editbrain-speech", "engine": engine, "model": model, "mode": plan["mode"], "voice": voice, "source_media": line["media"], "source_range": line["range"],
            "original_text": line["text"], "generated_text": text, "replaced_words": replaced, "seed": take["seed"], "heard": take["heard"], "match": take["match"], "watermark": "none",
            "post": {"loudness_match": true, "room_tone": !made["tone"].is_null(), "gain_db": made["gain_db"]}, "created": stamp(),
        });
        let file = made["path"].as_str().ok_or_else(|| anyhow!(tx!("the take isn't joined into its line")))?.to_string();
        let data = json!({"line": line, "plan": plan, "made": made, "recipe": recipe, "engine": engine});
        self.dialogue.with(job, |j| {
            (j.state, j.stage, j.progress) = ("running", format!("Putting take {} in", n + 1), 0.0);
            j.error.clear();
        });
        let files = vec![(file, format!("Fix: {}", D::cut(text, 60)), json!({"synth.recipe": recipe}))];
        self.bring(job, "fix", data, D::BIN, files).inspect_err(|e| self.dialogue.fail(job, "fix", format!("{e:#}")))
    }

    /// Files ingested into `bin` as clips, each named and with its properties; `then` is
    /// done with their clips when they are in.
    fn bring(&mut self, job: u64, then: &'static str, data: Value, bin: &str, files: Vec<(String, String, Value)>) -> Result<()> {
        let mut coming = Vec::new();
        for (path, name, props) in files {
            let ingest = v1::Ingest {
                paths: vec![path.clone()],
                bin: bin.into(),
                clip_props_json: props.to_string(),
                ..Default::default()
            };
            let (_, reply) = self.sub(K::Ingest(ingest))?;
            let jobs: Value = serde_json::from_str(&reply)?;
            let (library, id) = (jobs[0]["library"].as_str().unwrap_or_default().to_string(), jobs[0]["job"].as_i64().unwrap_or(0));
            ensure!(
                !matches!(jobs[0]["state"].as_str(), Some("rejected" | "failed")),
                tx!("{path} didn't come in: {state}: {note}", path = base(&path), state = jobs[0]["state"].as_str().unwrap_or(""), note = jobs[0]["note"].as_str().unwrap_or_default()));
            self.dialogue.token += 1;
            let token = self.dialogue.token;
            let b = self
                .into_bins
                .iter_mut()
                .rev()
                .find(|b| b.made.is_none() && b.ingest.as_ref().is_some_and(|(l, j)| *l == library && *j == id))
                .ok_or_else(|| anyhow!(tx!("{path}'s ingest was not queued", path = base(&path))))?;
            (b.name, b.made) = (Some(name), Some(token));
            coming.push(Coming { ingest: (library, id), token, clip: None });
        }
        self.dialogue.bringing.push(Bring { job, then, data, files: coming });
        Ok(())
    }

    /// MakeVoiceOver.
    pub(super) fn make_voice_over(&mut self, x: &v1::MakeVoiceOver) -> Result<(u64, String)> {
        crate::ai_policy::check("local", "A voice-over made on this machine")?;
        let paragraphs = D::split_script(&x.script, D::SENTENCE_MOST);
        ensure!(!paragraphs.is_empty(), tx!("no words in the script"));
        self.editing.model()?.sequence(x.sequence)?;
        let voice = self.voice_asked(&x.voice_json, false)?;
        let tools = self.dialogue_tools();
        speech::command(Which::Speech, tools["speech"].as_str())?;
        ensure!(x.pace.is_none_or(|p| (D::PACE_LEAST..=D::PACE_MOST).contains(&p)), tx!("a voice-over's pace is from {least} to {most} times as fast as it is spoken", least = D::PACE_LEAST, most = D::PACE_MOST));
        ensure!(x.versions <= D::VERSIONS_MOST, tx!("at most {most} versions of a voice-over are made at once", most = D::VERSIONS_MOST));
        let job = self.new_job("voice_over", "Making the voice-over");
        let seed = if x.seed == 0 { 1 } else { x.seed };
        let lufs = x.target_lufs.unwrap_or(-23.0);
        let pace = x.pace.unwrap_or(1.0);
        let versions = x.versions.max(1);
        let between = x.paragraph_pause_ms.unwrap_or(700);
        let input = json!({"paragraphs": paragraphs, "voice": voice, "seed": seed, "sentence_pause_ms": x.sentence_pause_ms.unwrap_or(350), "target_lufs": lufs, "tools": tools,
                           "pace": pace, "versions": versions, "paragraph_pause_ms": between});
        self.dialogue.with(job, |j| {
            j.keep = json!({"sequence": x.sequence, "at": x.at, "track": x.track, "paragraph_pause_ms": between, "seed": seed, "target_lufs": lufs, "pace": pace, "versions": versions})
        });
        self.dialogue.queue(job, "voice_over", input)?;
        Self::job_reply(job)
    }

    /// SayAgain.
    pub(super) fn say_again(&mut self, x: &v1::SayAgain) -> Result<(u64, String)> {
        crate::ai_policy::check("local", "Saying it again")?;
        let props = self.object_props(x.clip)?;
        let rec = &props["synth.recipe"];
        let n = D::sentence_near(rec, x.source).ok_or_else(|| anyhow!(tx!("that marker isn't on a voice-over sentence")))?;
        let tl = self.timeline_json(x.sequence, 0, 0, &[])?;
        let found = tl["tracks"]
            .as_array()
            .into_iter()
            .flatten()
            .find_map(|t| t["items"].as_array().into_iter().flatten().find(|i| i["id"] == x.item).map(|i| (t["id"].clone(), i.clone())));
        let (track, it) = found.ok_or_else(|| anyhow!(tx!("its clip isn't in the sequence")))?;
        let used = rec["sentences"][n]["seed"].as_i64().or_else(|| rec["seed"].as_i64()).unwrap_or(1);
        let seed = x.seed.unwrap_or(used + 100 + n as i64);
        // The voice it was made in: a project voice, a built-in one or a file.
        let v = &rec["voice"];
        let voice = match v["kind"].as_str() {
            Some("project") => {
                let clip = match v["clip"].as_u64() {
                    Some(c) => Some(c),
                    None => self.project_voices()?.iter().find(|m| m["name"] == v["name"]).and_then(|m| m["clip"].as_u64()),
                };
                json!({"media": self.clip_media(clip.ok_or_else(|| anyhow!(tx!("the voice it was made in can't be found")))?)?})
            }
            Some("built-in") => json!({"path": speech::stock_voice(v["id"].as_str().unwrap_or_default(), v["accent"].as_str().filter(|a| !a.is_empty()).unwrap_or("english"))?.0}),
            _ => json!({"path": v["path"]}),
        };
        let tools = self.dialogue_tools();
        speech::command(Which::Speech, tools["speech"].as_str())?;
        let paragraph = self.clip_media(x.clip)?;
        let job = self.new_job("say_again", "Saying the sentence again");
        self.dialogue.with(
            job,
            |j| j.keep = json!({"sequence": x.sequence, "track": track, "start": it["start"], "dur": it["dur"], "recipe": rec, "name": props["editbrain.name"].as_str().unwrap_or("VO")}),
        );
        self.dialogue.queue(
            job,
            "say_again",
            json!({"voice": voice, "paragraph": paragraph, "sentences": rec["sentences"], "index": n, "text": x.text, "seed": seed, "tools": tools, "pace": rec["pace"]}),
        )?;
        Self::job_reply(job)
    }

    /// CheckVoice: what is to be looked at, from a file or from marks.
    pub(super) fn check_voice(&mut self, x: &v1::CheckVoice) -> Result<(u64, String)> {
        let tools = self.dialogue_tools();
        speech::command(Which::Speech, tools["speech"].as_str())?;
        let (mut clip, mut sequence) = (x.clip, x.sequence);
        if x.path.is_empty() && clip == 0 && sequence == 0 {
            // The monitor in use: a take in the source monitor, else the record monitor's sequence.
            let src = self.monitor_of(v1::MonitorRole::Source);
            if self.active == v1::MonitorRole::Source && src.clip != 0 && src.sequence == 0 {
                clip = src.clip;
            } else {
                sequence = self.monitor_of(v1::MonitorRole::Record).sequence;
                ensure!(sequence != 0, tx!("Mark the speech (5 to 15 s of one person) in a take in the source monitor, or in a sequence in the record monitor."));
            }
        }
        let secs = |t: i64| t as f64 / FLICKS as f64;
        let input = if !x.path.is_empty() {
            ensure!(Path::new(&x.path).is_file(), tx!("{path} isn't a file", path = x.path));
            json!({"path": x.path, "kind": if x.kind.is_empty() { "file" } else { x.kind.as_str() }})
        } else if clip != 0 {
            let (mi, mo) = match self.editing.marks(clip)? {
                (Some(i), Some(o)) if o > i => (i, o),
                _ => bail!(tx!("Mark in and out round 5 to 15 seconds of one person speaking, in the source monitor.")),
            };
            // A subclip's sound is the clip's it was made of.
            let (mut props, mut seen) = (self.object_props(clip)?, vec![clip]);
            while let Some(parent) = props["editbrain.subclip_of"].as_u64().filter(|p| *p != 0 && !seen.contains(p)) {
                seen.push(parent);
                props = self.object_props(parent)?;
            }
            let t = props["editbrain.tracks"]
                .as_array()
                .into_iter()
                .flatten()
                .find(|t| t["name"].as_str().is_some_and(|n| n.starts_with('A')) && t["media"].as_str().is_some_and(|m| m.contains('#')));
            let t = t.ok_or_else(|| anyhow!(tx!("The clip in the source monitor has no sound.")))?;
            let off = t["offset"].as_i64().unwrap_or(0);
            json!({"media": t["media"], "start": secs(mi + off).max(0.0), "end": secs(mo + off), "kind": if x.kind.is_empty() { "take" } else { x.kind.as_str() }})
        } else {
            let (mi, mo) = match self.editing.marks(sequence)? {
                (Some(i), Some(o)) if o > i => (i, o),
                _ => bail!(tx!("Mark in and out round 5 to 15 seconds of one person speaking, in the record monitor.")),
            };
            let tl = self.timeline_json(sequence, mi, mo, &[])?;
            let it = tl["tracks"]
                .as_array()
                .into_iter()
                .flatten()
                .filter(|t| matches!(t["kind"].as_str(), Some("audio" | "Audio")))
                .flat_map(|t| t["items"].as_array().into_iter().flatten())
                .find(|it| it["plays"]["media"].is_string());
            let it = it.ok_or_else(|| anyhow!(tx!("No sound between the marks.")))?;
            let (start, dur) = (it["start"].as_i64().unwrap_or(0), it["dur"].as_i64().unwrap_or(0));
            let base = start - it["source_in"].as_i64().unwrap_or(0) - it["plays"]["offset"].as_i64().unwrap_or(0);
            json!({"media": it["plays"]["media"], "start": secs(mi.max(start) - base), "end": secs(mo.min(start + dur) - base), "kind": if x.kind.is_empty() { "take" } else { x.kind.as_str() }})
        };
        let mut input = input;
        input["tools"] = tools;
        let job = self.new_job("check_voice", "Checking the voice");
        self.dialogue.queue(job, "check_voice", input)?;
        Self::job_reply(job)
    }

    /// KeepVoice.
    pub(super) fn keep_voice(&mut self, x: &v1::KeepVoice) -> Result<(u64, String)> {
        ensure!(self.editing.uid().is_some(), tx!("no project is open"));
        let name = x.name.trim();
        ensure!(!name.is_empty(), tx!("a voice needs a name"));
        let (path, kind, consent, about, seconds) = if x.job != 0 {
            let (job_kind, state, result) = self
                .dialogue
                .with(x.job, |j| (j.kind, j.state, j.result.clone()))
                .ok_or_else(|| anyhow!(tx!("no dialogue job {job} (the engine keeps the last {KEPT})", job = x.job)))?;
            ensure!(state == "done", tx!("job {job} is {state}", job = x.job));
            match job_kind {
                "check_voice" => (
                    result["path"].as_str().unwrap_or_default().to_string(),
                    result["kind"].as_str().unwrap_or("file").to_string(),
                    x.consent,
                    result["about"].as_str().unwrap_or_default().to_string(),
                    result["seconds"].as_f64(),
                ),
                "design_voice" => {
                    let c = &result["versions"][x.version.saturating_sub(1) as usize];
                    ensure!(c.is_object(), tx!("job {job} has no version {version}", job = x.job, version = x.version));
                    // No one's voice: made from a description.
                    (
                        c["path"].as_str().unwrap_or_default().to_string(),
                        "designed".to_string(),
                        true,
                        c["instruct"].as_str().unwrap_or_default().to_string(),
                        c["seconds"].as_f64(),
                    )
                }
                _ => bail!(tx!("job {job} is not a voice looked at or designed", job = x.job)),
            }
        } else {
            ensure!(!x.path.is_empty(), tx!("a voice is kept from a job or a file"));
            (
                x.path.clone(),
                if x.kind.is_empty() { "file".to_string() } else { x.kind.clone() },
                x.consent,
                x.about.clone(),
                Some(x.seconds).filter(|s| *s > 0.0),
            )
        };
        ensure!(
            matches!(kind.as_str(), "take" | "file" | "recorded" | "designed"),
            tx!("a voice's kind is \"take\", \"file\", \"recorded\" or \"designed\", not {kind:?}"));
        ensure!(Path::new(&path).is_file(), tx!("the voice's file {path} isn't there"));
        let mut props = json!({"voice.name": name, "voice.kind": kind, "voice.consent": consent, "voice.about": about});
        if let Some(s) = seconds {
            props["voice.seconds"] = s.into();
        }
        let job = self.new_job("keep_voice", &format!("Keeping {name}"));
        self.dialogue.with(job, |j| j.state = "running");
        self.bring(job, "voice", Value::Null, D::VOICES_BIN, vec![(path, format!("Voice: {name}"), props)])
            .inspect_err(|e| self.dialogue.end(job, Err(format!("{e:#}"))))?;
        Self::job_reply(job)
    }

    /// DesignVoice.
    pub(super) fn design_voice(&mut self, x: &v1::DesignVoice) -> Result<(u64, String)> {
        crate::ai_policy::check("local", "Designing a voice")?;
        ensure!(!x.description.trim().is_empty(), tx!("describe who is speaking"));
        ensure!(
            matches!(x.accent.as_str(), "" | "english" | "american" | "australian"),
            tx!("accent is \"english\", \"american\", \"australian\" or empty, not {accent:?}", accent = x.accent));
        let tools = self.dialogue_tools();
        speech::command(Which::Design, tools["design"].as_str())?;
        let job = self.new_job("design_voice", "Starting");
        let input = json!({"description": x.description, "accent": x.accent, "n": if x.versions == 0 { 3 } else { x.versions }, "seed": if x.seed == 0 { 1 } else { x.seed }, "tools": tools});
        self.dialogue.queue(job, "design_voice", input)?;
        Self::job_reply(job)
    }

    /// SetVoiceConsent.
    pub(super) fn set_voice_consent(&mut self, x: &v1::SetVoiceConsent) -> Result<(u64, String)> {
        ensure!(self.object_props(x.clip)?["voice.name"].is_string(), tx!("clip {clip} isn't one of the project's voices", clip = x.clip));
        self.sub(K::SetProperty(v1::SetProperty {
            target: x.clip,
            key: "voice.consent".into(),
            value_json: x.agreed.to_string(),
            remove: false,
        }))
    }

    /// RemoveVoice.
    pub(super) fn remove_voice(&mut self, x: &v1::RemoveVoice) -> Result<(u64, String)> {
        let props = self.object_props(x.clip)?;
        ensure!(props["voice.name"].is_string(), tx!("clip {clip} isn't one of the project's voices", clip = x.clip));
        let keys: Vec<String> = props.as_object().into_iter().flatten().map(|(k, _)| k.clone()).filter(|k| k.starts_with("voice.")).collect();
        self.one_step(&text::tr(tx_later!("Remove a voice")), |s| {
            for key in keys {
                s.sub(K::SetProperty(v1::SetProperty {
                    target: x.clip,
                    key,
                    value_json: String::new(),
                    remove: true,
                }))?;
            }
            Ok(())
        })?;
        Ok((0, String::new()))
    }

    /// CancelDialogue.
    pub(super) fn cancel_dialogue(&mut self, x: &v1::CancelDialogue) -> Result<(u64, String)> {
        Ok((0, json!({"cancelled": self.dialogue.cancel(x.job)}).to_string()))
    }

    /// Dialogue, each turn of the loop: what the thread made taken in (a fix's takes
    /// kept, a voice-over's paragraphs ingested), and each job whose clips are in their
    /// bin given its edit.
    pub(super) fn follow_dialogue(&mut self) {
        while let Ok((job, what, r)) = self.dialogue.back.try_recv() {
            let r = r.map_err(|e| if e.is::<speech::Stopped>() { "stopped".to_string() } else { format!("{e:#}") });
            let done = match r {
                Ok(out) => self.dialogue_made(job, what, out).map_err(|e| format!("{e:#}")),
                Err(e) => Err(e),
            };
            match done {
                Ok(Some(result)) => self.dialogue.end(job, Ok(result)),
                Ok(None) => {}
                Err(e) => {
                    // More takes that failed leave the takes there were.
                    let had = self.dialogue.with(job, |j| j.kind == "fix" && j.keep["takes"].as_array().is_some_and(|t| !t.is_empty())).unwrap_or(false);
                    if had && e != "stopped" {
                        self.dialogue.with(job, |j| (j.state, j.error) = ("done", e));
                    } else {
                        self.dialogue.end(job, Err(e));
                    }
                }
            }
        }
        if self.dialogue.bringing.is_empty() {
            return;
        }
        let ingests = self.ingester.jobs();
        let waits = self.editing.in_transaction() || self.editing.in_preview();
        for mut b in std::mem::take(&mut self.dialogue.bringing) {
            let mut failed = None;
            for f in &mut b.files {
                if f.clip.is_some() {
                    continue;
                }
                match self.dialogue.brought.remove(&f.token) {
                    Some(Ok(clip)) => f.clip = Some(clip),
                    Some(Err(e)) => failed = Some(e),
                    None => {
                        let i = ingests.iter().find(|i| i.library == f.ingest.0 && i.job == f.ingest.1);
                        match i {
                            Some(i) if i.moved_to.is_some() => f.ingest = i.moved_to.clone().expect("some"),
                            Some(i) if matches!(i.state.as_str(), "queued" | "running" | "full" | "done") => {}
                            Some(i) => failed = Some(format!("it didn't come in: {}: {}", i.state, i.note)),
                            None => failed = Some("its ingest was cleared".into()),
                        }
                    }
                }
            }
            if let Some(e) = failed {
                self.dialogue.fail(b.job, b.then, e);
                continue;
            }
            if b.files.iter().any(|f| f.clip.is_none()) || waits {
                self.dialogue.bringing.push(b);
                continue;
            }
            let clips: Vec<u64> = b.files.iter().filter_map(|f| f.clip).collect();
            let r = if self.dialogue.with(b.job, |j| j.project.clone()).flatten() != self.editing.uid() {
                Err(anyhow!(tx!("another project is open")))
            } else {
                match b.then {
                    "fix" => self.place_fix(&b.data, clips[0]),
                    "voice_over" if b.data["readings"].is_array() => self.hold_voice_overs(b.job, &b.data, &clips),
                    "voice_over" => self.place_voice_over(&b.data, &clips),
                    "say_again" => self.place_again(&b.data, clips[0]),
                    _ => Ok(json!({"clip": clips[0]})),
                }
            };
            match (b.then, r) {
                ("fix", Ok(put)) => {
                    self.dialogue.with(b.job, |j| {
                        j.keep["put"] = put;
                        (j.state, j.progress, j.result) = ("done", 0.0, fix_view(&j.keep));
                    });
                }
                (_, Ok(v)) => self.dialogue.end(b.job, Ok(v)),
                (then, Err(e)) => self.dialogue.fail(b.job, then, format!("{e:#}")),
            }
        }
    }

    /// What the thread made of a job, taken in: its result if the job is done with it.
    fn dialogue_made(&mut self, job: u64, what: &'static str, out: Value) -> Result<Option<Value>> {
        match what {
            "fix" => {
                if let Some(usd) = out["usd"].as_f64().filter(|u| *u > 0.0) {
                    let spent = crate::generate::spent_with(self.preference_json(crate::generate::SPENT), &month(), usd);
                    self.sub(K::SetPreference(v1::SetPreference {
                        key: crate::generate::SPENT.into(),
                        value_json: spent.to_string(),
                        remove: false,
                    }))?;
                }
                let (keep, put_in) = self
                    .dialogue
                    .with(job, |j| {
                        let asked = j.keep["pending"].take();
                        let mut takes = if asked["more"] == true { j.keep["takes"].as_array().cloned().unwrap_or_default() } else { Vec::new() };
                        let new = out["takes"].as_array().cloned().unwrap_or_default();
                        if asked["read"].as_str().is_some_and(|r| !r.is_empty()) {
                            // A read of one's own is heard first.
                            takes.splice(0..0, new);
                        } else {
                            takes.extend(new);
                            takes.sort_by(|a, b| b["match"].as_f64().unwrap_or(1.0).total_cmp(&a["match"].as_f64().unwrap_or(1.0)).then(seed_of(a).cmp(&seed_of(b))));
                        }
                        j.keep = json!({"line": out["line"], "plan": out["plan"], "voice": out["voice"], "takes": takes, "opts": asked["opts"], "asked": asked["voice"]});
                        j.result = fix_view(&j.keep);
                        (j.keep.clone(), asked["put_in"] == true)
                    })
                    .ok_or_else(|| anyhow!(tx!("the job is gone")))?;
                if put_in {
                    self.put_take(job, &keep, 0)?;
                    return Ok(None);
                }
                Ok(Some(fix_view(&keep)))
            }
            "join" => {
                let view = self.dialogue.with(job, |j| {
                    j.keep["takes"] = out["takes"].clone();
                    fix_view(&j.keep)
                });
                Ok(view)
            }
            "voice_over" => {
                let keep = self.dialogue.with(job, |j| j.keep.clone()).unwrap_or(Value::Null);
                let recipe = json!({"tool": "editbrain-speech", "engine": "chatterbox", "model": "chatterbox", "mode": "voice_over", "voice": out["voice"], "seed": keep["seed"], "watermark": "none",
                                    "target_lufs": keep["target_lufs"], "pace": keep["pace"], "created": stamp()});
                // Several versions asked for: each one's paragraphs come in, named for
                // their version, and wait to be chosen (PutVoiceOverIn).
                let versions: Vec<Value> = out["versions"].as_array().cloned().unwrap_or_default();
                let readings: Vec<(Option<usize>, Value)> =
                    if versions.len() > 1 { versions.iter().enumerate().map(|(v, r)| (Some(v + 1), r.clone())).collect() } else { vec![(None, json!({"paragraphs": out["paragraphs"]}))] };
                let mut files = Vec::new();
                for (version, reading) in &readings {
                    for (n, p) in reading["paragraphs"].as_array().into_iter().flatten().enumerate() {
                        let sentences = p["sentences"].as_array().cloned().unwrap_or_default();
                        let first = sentences.first().and_then(|s| s["text"].as_str()).unwrap_or("");
                        let mut rec = recipe.clone();
                        (rec["text"], rec["sentences"]) = (sentences.iter().map(|s| s["text"].clone()).collect(), sentences.clone().into());
                        if let Some(v) = version {
                            (rec["seed"], rec["version"]) = (reading["seed"].clone(), json!(v));
                        }
                        let name = match version {
                            Some(v) => format!("VO {} v{v}: {}", n + 1, D::cut(first, 50)),
                            None => format!("VO {}: {}", n + 1, D::cut(first, 50)),
                        };
                        files.push((p["path"].as_str().unwrap_or_default().to_string(), name, json!({"synth.recipe": rec})));
                    }
                }
                ensure!(!files.is_empty(), tx!("nothing was spoken"));
                let mut data = keep;
                data["paragraphs"] = out["paragraphs"].clone();
                if versions.len() > 1 {
                    data["readings"] = versions.into();
                }
                self.dialogue.with(job, |j| j.stage = "Bringing the voice-over in".into());
                self.bring(job, "voice_over", data, D::BIN, files)?;
                Ok(None)
            }
            "say_again" => {
                let mut keep = self.dialogue.with(job, |j| j.keep.clone()).unwrap_or(Value::Null);
                let mut rec = keep["recipe"].clone();
                (rec["sentences"], rec["created"]) = (out["sentences"].clone(), stamp().into());
                rec["text"] = out["sentences"].as_array().into_iter().flatten().map(|s| s["text"].clone()).collect();
                let name = keep["name"].as_str().unwrap_or("VO").to_string();
                keep["made"] = out.clone();
                self.bring(job, "say_again", keep, D::BIN, vec![(out["path"].as_str().unwrap_or_default().to_string(), name, json!({"synth.recipe": rec}))])?;
                Ok(None)
            }
            _ => Ok(Some(out)),
        }
    }

    fn audio_track_named(tl: &Value, name: &str) -> Option<u64> {
        tl["tracks"]
            .as_array()
            .into_iter()
            .flatten()
            .find(|t| matches!(t["kind"].as_str(), Some("audio" | "Audio")) && t["name"] == name)
            .and_then(|t| t["id"].as_u64())
    }

    /// A clip's A1 overwritten onto a sound track at `at`: the item placed.
    fn lay(&mut self, sequence: u64, clip: u64, track: u64, at: i64, dur: i64, fine: bool, label: &str) -> Result<Value> {
        let edit = json!({"kind": "overwrite", "sequence": sequence, "clip": clip, "tracks": ["A1"], "source_in": 0, "dur": dur, "at": at, "patch": {"A1": track},
                          "precision": if fine { json!("fine") } else { Value::Null }, "props": {}, "unpatched": null});
        let (_, reply) = self.sub(K::EditSource(v1::EditSource {
            edit_json: edit.to_string(),
            label: label.into(),
            rules: Some(v1::EditRules::default()),
        }))?;
        let got: Value = serde_json::from_str(&reply)?;
        Ok(got["source"]["placed"][0]["item"].clone())
    }

    /// The fixed line (its clip in the Dialogue bin) laid on the Synth track over the
    /// line, the original keyed silent under it and an annotation over the new words:
    /// one undo step.
    fn place_fix(&mut self, x: &Value, clip: u64) -> Result<Value> {
        let (line, plan, made, recipe) = (&x["line"], &x["plan"], &x["made"], &x["recipe"]);
        let seq = line["sequence"].as_u64().unwrap_or(0);
        let (a, b) = (line["range"][0].as_f64().unwrap_or(0.0), line["range"][1].as_f64().unwrap_or(0.0));
        let (at, frame) = (line["start"].as_i64().unwrap_or(0), line["frame"].as_i64().unwrap_or(1).max(1));
        let dur = flicks(made["seconds"].as_f64().unwrap_or(0.0)).div_euclid(frame) * frame; // whole frames of it
        let (syn0, syn1) = (made["synthetic"][0].as_f64().unwrap_or(0.0), made["synthetic"][1].as_f64().unwrap_or(0.0));
        let label = &text::tr(tx_later!("Fix a line"));
        self.one_step(label, |s| {
            let tl = s.timeline_json(seq, at, at + dur.max(flicks(b - a)), &[])?;
            let track = match Self::audio_track_named(&tl, D::TRACK) {
                Some(t) => t,
                None => {
                    s.sub(K::AddTrack(v1::AddTrack {
                        sequence: seq,
                        kind: v1::TrackKind::Audio as i32,
                        name: D::TRACK.into(),
                        number: 0,
                        close_gaps: false, ..Default::default()
                    }))?
                    .0
                }
            };
            let item = s.lay(seq, clip, track, at, dur, true, label)?;
            // The original silent under the line: every item of its file on a sound track there.
            for t in tl["tracks"].as_array().into_iter().flatten() {
                if !matches!(t["kind"].as_str(), Some("audio" | "Audio")) || t["id"] == track {
                    continue;
                }
                for it in t["items"].as_array().into_iter().flatten().filter(|it| it["plays"]["media"] == line["media"]) {
                    let off = it["plays"]["offset"].as_i64().unwrap_or(0);
                    let (s_a, s_b) = (flicks(a) - off, flicks(b) - off); // the clip's own time
                    let own = &it["props"];
                    let mut keys = if own["editbrain.keys"].is_object() { own["editbrain.keys"].clone() } else { json!({}) };
                    let gain = own["editbrain.gain"].as_f64().filter(|g| *g != 0.0).unwrap_or(1.0); // keys take its place (dB)
                    let had = keys["level"].as_array().cloned().unwrap_or_default();
                    keys["level"] = D::level_keys(&had, s_a, s_b, 20.0 * gain.max(1e-5).log10()).into();
                    s.sub(K::SetProperty(v1::SetProperty {
                        target: it["id"].as_u64().unwrap_or(0),
                        key: "editbrain.keys".into(),
                        value_json: keys.to_string(),
                        remove: false,
                    }))?;
                }
            }
            let props = json!({"clip": clip, "text": plan["text"], "replaced": recipe["replaced_words"], "engine": x["engine"]});
            let ann = s
                .sub(K::AddAnnotation(v1::AddAnnotation {
                    target: track,
                    kind: D::KIND.into(),
                    start: at + flicks(syn0),
                    dur: flicks(syn1 - syn0),
                    props_json: props.to_string(),
                    label: String::new(),
                    replaces: 0,
                }))?
                .0;
            Ok(json!({"clip": clip, "item": item, "track": track, "annotation": ann}))
        })
    }

    /// A voice-over's paragraphs (their clips in the Dialogue bin) laid one after another
    /// on the VO track, a marker on each clip at each sentence: one undo step.
    fn place_voice_over(&mut self, x: &Value, clips: &[u64]) -> Result<Value> {
        let paragraphs = x["paragraphs"].as_array().cloned().unwrap_or_default();
        let mut put = self.place_voice_overs(x, &[(clips.to_vec(), paragraphs.clone())])?;
        let one = put["versions"][0].take();
        Ok(json!({"clips": clips, "items": one["items"], "track": one["track"], "paragraphs": paragraphs}))
    }

    /// Several versions of a voice-over made (MakeVoiceOver's `versions`): their clips are
    /// in the Dialogue bin, and nothing is cut in until some are chosen (PutVoiceOverIn).
    /// The job's result says each: its seed, its length, the file to hear it by, its clips.
    fn hold_voice_overs(&mut self, job: u64, x: &Value, clips: &[u64]) -> Result<Value> {
        let mut at = 0;
        let mut versions = Vec::new();
        for (v, r) in x["readings"].as_array().into_iter().flatten().enumerate() {
            let n = r["paragraphs"].as_array().map_or(0, Vec::len);
            let own = clips.get(at..at + n).ok_or_else(|| anyhow!(tx!("a version's clips did not all come in")))?;
            at += n;
            versions.push(json!({"version": v + 1, "seed": r["seed"], "seconds": r["seconds"], "hear": r["hear"], "clips": own, "paragraphs": r["paragraphs"]}));
        }
        self.dialogue.with(job, |j| j.keep["versions_made"] = versions.clone().into());
        Ok(json!({"versions": versions, "waiting": true}))
    }

    /// PutVoiceOverIn: the chosen versions of a voice-over cut in, one undo step.
    pub(super) fn put_voice_over_in(&mut self, x: &v1::PutVoiceOverIn) -> Result<(u64, String)> {
        let keep = self
            .dialogue
            .with(x.job, |j| {
                ensure!(j.kind == "voice_over", tx!("job {job} isn't a voice-over", job = x.job));
                ensure!(j.state == "done", if j.state == "failed" { tx!("job {job} is failed: {error}", job = x.job, error = j.error) } else { tx!("job {job} is {state}", job = x.job, state = j.state) });
                ensure!(j.project == self.editing.uid(), tx!("another project is open"));
                Ok(j.keep.clone())
            })
            .ok_or_else(|| anyhow!(tx!("no dialogue job {job} (the engine keeps the last {KEPT})", job = x.job)))??;
        let made = keep["versions_made"].as_array().cloned().unwrap_or_default();
        ensure!(!made.is_empty(), tx!("job {job} made one voice-over, which is in already", job = x.job));
        ensure!(!x.versions.is_empty(), tx!("no version is chosen"));
        let mut sets = Vec::new();
        for n in &x.versions {
            ensure!(x.versions.iter().filter(|m| *m == n).count() == 1, tx!("version {n} is chosen twice"));
            let v = made.iter().find(|v| v["version"].as_u64() == Some(u64::from(*n))).ok_or_else(|| anyhow!(tx!("job {job} has no version {n}: it made {made}", job = x.job, made = made.len())))?;
            let clips: Vec<u64> = v["clips"].as_array().into_iter().flatten().filter_map(Value::as_u64).collect();
            sets.push((clips, v["paragraphs"].as_array().cloned().unwrap_or_default()));
        }
        let mut data = keep.clone();
        if x.at.is_some() {
            data["at"] = json!(x.at);
        }
        let mut put = self.place_voice_overs(&data, &sets)?;
        for (p, n) in put["versions"].as_array_mut().into_iter().flatten().zip(&x.versions) {
            p["version"] = json!(n);
        }
        Ok((0, put.to_string()))
    }

    /// Voice-overs cut in from the same place, each a set of paragraphs' clips laid one
    /// after another with a marker on each clip at each sentence. The first goes on the
    /// VO track (or the track asked for) and sounds; each one after goes on a VO track of
    /// its own under it ("VO 2", "VO 3": made if missing), turned off, so one reading is
    /// heard and the others are there to turn on in its place. One undo step.
    fn place_voice_overs(&mut self, x: &Value, sets: &[(Vec<u64>, Vec<Value>)]) -> Result<Value> {
        let seq = x["sequence"].as_u64().unwrap_or(0);
        let label = &text::tr(tx_later!("Temp voice-over"));
        let rate = self.editing.model()?.sequence(seq)?.rate;
        let frame = (FLICKS * rate.1 / rate.0.max(1)).max(1);
        let from = ceil_to(x["at"].as_i64().unwrap_or(0), frame);
        let pause = ceil_to(flicks(x["paragraph_pause_ms"].as_f64().unwrap_or(700.0) / 1000.0), frame);
        self.one_step(label, |s| {
            let mut out = Vec::new();
            for (k, (clips, paragraphs)) in sets.iter().enumerate() {
                let name = if k == 0 { D::VO_TRACK.to_string() } else { format!("{} {}", D::VO_TRACK, k + 1) };
                let track = match x["track"].as_u64().filter(|t| *t != 0 && k == 0) {
                    Some(t) => t,
                    None => {
                        let tl = s.timeline_json(seq, 0, -1, &[])?;
                        match Self::audio_track_named(&tl, &name) {
                            Some(t) => t,
                            None => {
                                s.sub(K::AddTrack(v1::AddTrack {
                                    sequence: seq,
                                    kind: v1::TrackKind::Audio as i32,
                                    name: name.clone(),
                                    number: 0,
                                    close_gaps: false, ..Default::default()
                                }))?
                                .0
                            }
                        }
                    }
                };
                let mut t = from;
                let mut items = Vec::new();
                for (clip, p) in clips.iter().zip(paragraphs) {
                    let dur = D::whole_frames_of(flicks(p["seconds"].as_f64().unwrap_or(0.0)), frame);
                    let item = s.lay(seq, *clip, track, t, dur, false, label)?;
                    if k > 0 {
                        if let Some(id) = item.as_u64() {
                            s.sub(K::SetProperty(v1::SetProperty { target: id, key: timeline::clip::OFF.into(), value_json: "true".into(), remove: false }))?;
                        }
                    }
                    items.push(item);
                    for sent in p["sentences"].as_array().into_iter().flatten() {
                        let text = sent["text"].as_str().unwrap_or_default();
                        s.sub(K::AddMarker(v1::AddMarker {
                            target: *clip,
                            at: flicks(sent["start"].as_f64().unwrap_or(0.0)),
                            colour: String::new(),
                            name: D::cut(text, 60),
                            note: text.into(),
                            label: label.into(),
                        }))?;
                    }
                    t += dur + pause;
                }
                out.push(json!({"clips": clips, "items": items, "track": track, "off": k > 0}));
            }
            Ok(json!({"versions": out}))
        })
    }

    /// A voice-over paragraph made anew put in the old one's place on its track, its
    /// markers with it: one undo step.
    fn place_again(&mut self, x: &Value, clip: u64) -> Result<Value> {
        let (seq, track) = (x["sequence"].as_u64().unwrap_or(0), x["track"].as_u64().unwrap_or(0));
        let (start, dur_was, made) = (x["start"].as_i64().unwrap_or(0), x["dur"].as_i64().unwrap_or(0), &x["made"]);
        let label = &text::tr(tx_later!("Say it again"));
        let rate = self.editing.model()?.sequence(seq)?.rate;
        let frame = (FLICKS * rate.1 / rate.0.max(1)).max(1);
        let dur = D::whole_frames_of(flicks(made["seconds"].as_f64().unwrap_or(0.0)), frame);
        self.one_step(label, |s| {
            s.sub(K::Lift(v1::Lift {
                track: 0,
                from: start,
                to: start + dur_was,
                label: label.into(),
                rules: Some(v1::EditRules::default()),
                tracks: vec![track],
                sound_from: None,
                sound_to: None,
                items: Vec::new(),
            }))?;
            let item = s.lay(seq, clip, track, start, dur, false, label)?;
            for sent in made["sentences"].as_array().into_iter().flatten() {
                let text = sent["text"].as_str().unwrap_or_default();
                s.sub(K::AddMarker(v1::AddMarker {
                    target: clip,
                    at: flicks(sent["start"].as_f64().unwrap_or(0.0)),
                    colour: String::new(),
                    name: D::cut(text, 60),
                    note: text.into(),
                    label: label.into(),
                }))?;
            }
            Ok(json!({"clip": clip, "item": item, "change": made["change"], "match": made["match"]}))
        })
    }
}

/// GetScriptParts: a script as a voice-over would speak it, and about how long that takes.
pub(super) fn script_parts(script: &str) -> Value {
    let paragraphs = D::split_script(script, D::SENTENCE_MOST);
    let sentences: usize = paragraphs.iter().map(Vec::len).sum();
    let words = script.split_whitespace().count();
    json!({"paragraphs": paragraphs, "sentences": sentences, "words": words, "seconds_spoken": (words as f64 / 2.6).round(), "seconds_to_make": (sentences as f64 * 2.5).round().max(5.0)})
}

/// A clip that is a voice, as GetVoices lists it (with the media its reference is).
fn voice_row(o: &Value) -> Value {
    let p = &o["props"];
    json!({"clip": o["id"], "name": p["voice.name"], "kind": p["voice.kind"].as_str().unwrap_or("file"), "consent": p["voice.consent"] == true, "about": p["voice.about"].as_str().unwrap_or(""),
           "seconds": p["voice.seconds"], "media": p["editbrain.tracks"][0]["media"]})
}

/// The answers of the dialogue queries worked out on threads of their own.
pub(super) fn line_reply(v: Value) -> query_reply::Kind {
    query_reply::Kind::DialogueLine(v1::DialogueLine { json: v.to_string() })
}

pub(super) fn voices_reply(v: Value) -> query_reply::Kind {
    query_reply::Kind::Voices(v1::Voices { json: v.to_string() })
}

pub(super) fn quote_reply(v: Value) -> query_reply::Kind {
    query_reply::Kind::QuoteVoice(v1::VoiceQuote { json: v.to_string() })
}
