//! Transcription run by the engine (Transcribe): media queued one at a time to
//! python/transcribe.py in the tools venv (whisper on the GPU, one take at a time is all
//! it has room for). One transcriber process takes the whole batch (`--serve`, a job a
//! line), so whisper, the aligner and the voice model load once, not once a clip; it is
//! let go once nothing has been queued for a while, freeing the card. Each clip's sound
//! is taken out of its media ahead of its turn, a few files at once, into a 16 kHz WAV
//! in the cache: a camera master on the NAS is read end to end for its sound, which took
//! longer than finding its speakers. Its transcript is written into the library's transcripts folder,
//! `<library>/transcripts/<media id>.json`. Each job's progress is kept here for status
//! and so the state stream. Only ever asked for: nothing is transcribed on its own.
//!
//! The transcriber also finds who speaks each word. A transcript made before that (or
//! whose speakers are wanted again) can have only its speakers found: the script hears
//! the voices, not the words, and only "speakers", "diarized" and each word's "speaker"
//! are taken from what it writes into the transcript as it is then, so its words and any
//! fixes made meanwhile are kept.
//!
//! Fast-tracked ingest (fast_track.rs) holds it: no job starts, no sound is fetched, and
//! the one running is stopped where it is (SIGSTOP) and carries on (SIGCONT) when the
//! ingest is done. Fast-track on with no ingest to do ("I'm not editing") fetches more
//! clips' sound at once.

use text::tx;
use std::collections::{BTreeMap, BTreeSet};
use std::io::{BufRead, BufReader, Write};
use std::path::{Path, PathBuf};
use std::process::{Child, ChildStdin, Command, Stdio};
use std::sync::mpsc::{Receiver, RecvTimeoutError};
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::{Arc, Condvar, Mutex};
use std::time::{Duration, Instant};

use anyhow::{Context, Result, bail, ensure};
use platform::process::Signal;

/// One transcription asked for, as status shows it.
#[derive(Clone, Debug, Default, PartialEq)]
pub struct JobView {
    /// The media key, "<library id>#<media id>".
    pub key: String,
    /// queued, running, done, failed, cancelled.
    pub state: String,
    /// Why it failed, or what to know.
    pub note: String,
    /// How far it has got while running, 0 to 1 (1 once done).
    pub progress: f64,
    /// The time it should take yet, at its speed so far (0 if not known).
    pub seconds_left: f64,
    /// The words it heard, once done.
    pub words: i64,
    pub seconds: f64,
    /// Only finding who speaks in a transcript already made.
    pub speakers_only: bool,
    /// The voices found, once done.
    pub speakers: i64,
    /// What it is doing while running: "reading its sound", "loading whisper", "hearing
    /// the words", "placing the words", "finding who speaks" ("" otherwise).
    pub stage: String,
}

/// What a job runs: the file, where its transcript goes, and the tools' Python.
#[derive(Clone, Debug)]
pub struct Work {
    pub key: String,
    /// The hash of the file it was ingested from, which the transcript is stamped with.
    pub source_hash: String,
    pub media: PathBuf,
    pub out: PathBuf,
    pub python: PathBuf,
    pub script: PathBuf,
    /// Only find who speaks in the transcript at `out`, its words kept.
    pub speakers_only: bool,
    /// The language it is heard in ("en"), or None for whisper to guess.
    pub language: Option<String>,
}

#[derive(Default)]
struct State {
    queue: Vec<Work>,
    jobs: Vec<JobView>,
    /// The job running and its transcriber's process (0 while its sound is fetched), to
    /// stop it.
    running: Option<(String, u32)>,
    /// Sound being taken out of media ahead of its turn (media keys), and what was got:
    /// the WAV, or None where it couldn't be (the transcriber then reads the media).
    fetching: BTreeSet<String>,
    fetched: BTreeMap<String, Option<PathBuf>>,
    stopping: BTreeSet<String>,
    stop: bool,
    /// The running job's process, stopped where it is for a fast-tracked ingest.
    frozen: Option<u32>,
}

struct Shared {
    state: Mutex<State>,
    wake: Condvar,
    fast: Arc<crate::fast_track::FastTrack>,
}

pub struct Transcriber {
    shared: Arc<Shared>,
}

impl Transcriber {
    pub fn start(fast: Arc<crate::fast_track::FastTrack>) -> Result<Transcriber> {
        let shared = Arc::new(Shared { state: Mutex::new(State::default()), wake: Condvar::new(), fast });
        clear_old_sound();
        let (s, s2, s3) = (shared.clone(), shared.clone(), shared.clone());
        std::thread::Builder::new().name("transcribe".into()).spawn(move || work(&s))?;
        std::thread::Builder::new().name("transcribe-hold".into()).spawn(move || hold(&s2))?;
        std::thread::Builder::new().name("transcribe-sound".into()).spawn(move || prefetch(&s3))?;
        Ok(Transcriber { shared })
    }


    /// Queue `work`; one already queued or running is left as it is. Returns the jobs.
    pub fn add(&self, work: Vec<Work>) -> Vec<JobView> {
        let mut st = self.shared.state.lock().unwrap();
        let mut out = Vec::new();
        for w in work {
            let busy = st.jobs.iter().any(|j| j.key == w.key && (j.state == "queued" || j.state == "running"));
            if !busy {
                st.jobs.retain(|j| j.key != w.key);
                st.jobs.push(JobView { key: w.key.clone(), state: "queued".into(), speakers_only: w.speakers_only, ..Default::default() });
                st.queue.push(w.clone());
            }
            out.push(st.jobs.iter().find(|j| j.key == w.key).cloned().expect("a job just queued"));
        }
        self.shared.wake.notify_all();
        out
    }

    /// The jobs this engine was asked for, oldest first.
    pub fn jobs(&self) -> Vec<JobView> {
        self.shared.state.lock().unwrap().jobs.clone()
    }

    /// Cancel the jobs of these media keys (all if none) not finished: one queued leaves
    /// the queue, the one running is stopped and nothing kept of it. How many.
    pub fn cancel(&self, keys: &[String]) -> usize {
        let mut st = self.shared.state.lock().unwrap();
        let hit = |k: &str| keys.is_empty() || keys.iter().any(|x| x == k);
        let mut n = 0;
        st.queue.retain(|w| !hit(&w.key));
        let gone: Vec<String> = st.fetched.keys().filter(|k| hit(k)).cloned().collect();
        for k in gone {
            if let Some(Some(p)) = st.fetched.remove(&k) {
                let _ = std::fs::remove_file(p);
            }
        }
        let running = st.running.clone();
        for j in st.jobs.iter_mut() {
            if hit(&j.key) && j.state == "queued" {
                j.state = "cancelled".into();
                n += 1;
            }
        }
        if let Some((key, pid)) = running
            && hit(&key)
        {
            st.stopping.insert(key);
            n += 1;
            if pid == 0 {
                // Its sound still being fetched: it stops before it starts.
                return n;
            }
            // A signal to the child this engine started, still running (woken first if a
            // fast-tracked ingest stopped it where it was).
            let _ = platform::process::signal_tree(pid as u32, Signal::Terminate);
            if st.frozen.take() == Some(pid) {
                let _ = platform::process::signal_tree(pid as u32, Signal::Continue);
            }
        }
        n
    }

    /// Forget finished jobs, so status lists only what is still to do.
    pub fn clear_finished(&self) {
        self.shared.state.lock().unwrap().jobs.retain(|j| j.state == "queued" || j.state == "running");
    }
}

impl Drop for Transcriber {
    fn drop(&mut self) {
        self.cancel(&[]);
        self.shared.state.lock().unwrap().stop = true;
        self.shared.wake.notify_all();
    }
}

fn set(shared: &Shared, key: &str, f: impl FnOnce(&mut JobView)) {
    if let Some(j) = shared.state.lock().unwrap().jobs.iter_mut().find(|j| j.key == key) {
        f(j);
    }
}

/// Follow a fast-tracked ingest: the running job stopped where it is while it holds,
/// carried on after.
fn hold(shared: &Shared) {
    loop {
        std::thread::sleep(std::time::Duration::from_millis(200));
        let held = shared.fast.holds();
        let mut st = shared.state.lock().unwrap();
        if st.stop {
            if let Some(pid) = st.frozen.take() {
                let _ = platform::process::signal_tree(pid as u32, Signal::Continue);
            }
            return;
        }
        let running = st.running.as_ref().map(|r| r.1).filter(|&p| p != 0);
        match (held, st.frozen, running) {
            (true, None, Some(pid)) => {
                // The child this engine started, still running (it is cleared once reaped).
                let _ = platform::process::signal_tree(pid as u32, Signal::Stop);
                st.frozen = Some(pid);
            }
            (false, Some(pid), _) => {
                let _ = platform::process::signal_tree(pid as u32, Signal::Continue);
                st.frozen = None;
                shared.wake.notify_all();
            }
            (false, None, _) => shared.wake.notify_all(),
            _ => {}
        }
    }
}

/// The transcriber is let go once nothing has been queued for this long.
const IDLE: Duration = Duration::from_secs(45);

/// The transcriber process taking a batch's jobs (`--serve`).
struct Server {
    child: Child,
    stdin: ChildStdin,
    lines: Receiver<String>,
    /// Its last lines on stderr, for why it stopped.
    tail: Arc<Mutex<Vec<String>>>,
    python: PathBuf,
    script: PathBuf,
}

impl Server {
    fn start(python: &Path, script: &Path) -> Result<Server> {
        let h = platform::process::Helper { die_with_parent: true, ..Default::default() };
        let mut cmd = Command::new(python);
        cmd.env(text::LANGUAGE_ENV, text::language());  // it says its stages and what goes wrong in the engine's language
        cmd.arg(script).arg("--serve");
        platform::process::helper(&mut cmd, h);
        cmd.stdin(Stdio::piped()).stdout(Stdio::piped()).stderr(Stdio::piped());
        let mut child = platform::process::spawn(&mut cmd, h).with_context(|| tx!("starting {python}", python = python.display()))?;
        let tail = Arc::new(Mutex::new(Vec::new()));
        let (t, stderr) = (tail.clone(), child.stderr.take().expect("piped"));
        std::thread::spawn(move || {
            for line in BufReader::new(stderr).lines().map_while(Result::ok) {
                let mut t = t.lock().unwrap();
                t.push(line);
                if t.len() > 6 {
                    t.remove(0);
                }
            }
        });
        let (tx, lines) = std::sync::mpsc::channel();
        let stdout = child.stdout.take().expect("piped");
        std::thread::spawn(move || {
            // Read as bytes: a library printing something not UTF-8 mustn't end the batch.
            let mut r = BufReader::new(stdout);
            let mut buf = Vec::new();
            loop {
                buf.clear();
                match r.read_until(b'\n', &mut buf) {
                    Ok(0) | Err(_) => break,
                    Ok(_) => {
                        let line = String::from_utf8_lossy(&buf).trim_end().to_string();
                        if !line.starts_with("progress ") && !line.starts_with("job ") && !line.starts_with("stage ") {
                            eprintln!("transcriber: {line}");
                        }
                        if tx.send(line).is_err() {
                            break;
                        }
                    }
                }
            }
        });
        let stdin = child.stdin.take().expect("piped");
        eprintln!("transcribing: transcriber started (process {})", child.id());
        Ok(Server { child, stdin, lines, tail, python: python.into(), script: script.into() })
    }

    fn last_error(&self) -> String {
        self.tail.lock().unwrap().last().cloned().unwrap_or_else(|| "the transcriber stopped".into())
    }
}

impl Drop for Server {
    fn drop(&mut self) {
        eprintln!("transcribing: transcriber {} let go ({})", self.child.id(), self.last_error());
        // The child this engine started; reaped just after.
        let _ = platform::process::signal_tree(self.child.id(), Signal::Continue);
        let _ = self.child.kill();
        let _ = self.child.wait();
    }
}

fn work(shared: &Shared) {
    let mut server: Option<Server> = None;
    let mut last = Instant::now();
    loop {
        let w = {
            let mut st = shared.state.lock().unwrap();
            while (st.queue.is_empty() || shared.fast.holds()) && !st.stop {
                if server.is_some() && st.queue.is_empty() && last.elapsed() > IDLE {
                    drop(st);
                    eprintln!("transcribing: nothing queued for a while"); server = None;
                    st = shared.state.lock().unwrap();
                    continue;
                }
                st = shared.wake.wait_timeout(st, Duration::from_millis(250)).unwrap().0;
            }
            if st.stop {
                return;
            }
            let w = st.queue.remove(0);
            st.running = Some((w.key.clone(), 0));
            w
        };
        set(shared, &w.key, |j| {
            j.state = "running".into();
            j.stage = "reading its sound".into();
        });
        eprintln!("transcribing: {} ({})", w.key, if w.speakers_only { "speakers only" } else { "words and speakers" });
        let t0 = Instant::now();
        let sound = sound_for(shared, &w);
        let got = if shared.state.lock().unwrap().stopping.contains(&w.key) { Err(anyhow::anyhow!(tx!("canceled"))) } else { run(shared, &w, sound.as_deref(), &mut server, t0) };
        if let Some(p) = &sound {
            let _ = std::fs::remove_file(p);
        }
        // A fetch for it that finished late is let go too.
        if let Some(Some(p)) = shared.state.lock().unwrap().fetched.remove(&w.key) {
            let _ = std::fs::remove_file(p);
        }
        last = Instant::now();
        let stopped = shared.state.lock().unwrap().stopping.remove(&w.key);
        let secs = t0.elapsed().as_secs_f64();
        set(shared, &w.key, |j| {
            j.seconds = secs;
            j.seconds_left = 0.0;
            j.stage = String::new();
            match got {
                _ if stopped => j.state = "cancelled".into(),
                Ok((words, speakers)) => {
                    j.state = "done".into();
                    j.progress = 1.0;
                    j.words = words;
                    j.speakers = speakers;
                }
                Err(e) => {
                    j.state = "failed".into();
                    j.note = format!("{e:#}");
                }
            }
        });
        let mut st = shared.state.lock().unwrap();
        st.running = None;
        st.frozen = None;
        // Fast-tracked for this batch alone (nothing ingested meanwhile): off once it's done.
        if st.queue.is_empty() {
            shared.fast.transcribed();
        }
    }
}

/// Transcribe one file into a file beside its transcript, then swap it in: one stopped
/// or failed part way leaves the transcript there was. (The words, the speakers found.)
fn run(shared: &Shared, w: &Work, sound: Option<&Path>, server: &mut Option<Server>, t0: Instant) -> Result<(i64, i64)> {
    if let Some(d) = w.out.parent() {
        std::fs::create_dir_all(d).with_context(|| format!("{}", d.display()))?;
    }
    let tmp = w.out.with_extension("json.part");
    if server.as_ref().is_some_and(|s| s.python != w.python || s.script != w.script) {
        eprintln!("transcribing: other tools set"); *server = None;
    }
    if server.is_none() {
        *server = Some(Server::start(&w.python, &w.script)?);
    }
    let sv = server.as_mut().expect("just started");
    {
        let mut st = shared.state.lock().unwrap();
        if st.stopping.contains(&w.key) {
            bail!(tx!("canceled"));
        }
        st.running = Some((w.key.clone(), sv.child.id()));
    }
    let job = serde_json::json!({"media": w.media, "out": tmp, "sound": sound,
                                 "speakers_only": if w.speakers_only { Some(&w.out) } else { None },
                                 "language": w.language.as_deref().unwrap_or("auto")});
    // Its sound is in: what it does next, until the transcriber says (loading a model first).
    set(shared, &w.key, |j| j.stage = if w.speakers_only { "finding who speaks" } else { "hearing the words" }.into());
    let sent = writeln!(sv.stdin, "{job}").and_then(|_| sv.stdin.flush());
    let mut ended: Option<std::result::Result<(), String>> = None;
    if sent.is_ok() {
        loop {
            match sv.lines.recv_timeout(Duration::from_millis(500)) {
                Ok(line) => {
                    if line == "job done" {
                        ended = Some(Ok(()));
                        break;
                    }
                    if let Some(why) = line.strip_prefix("job failed") {
                        ended = Some(Err(why.trim().to_string()));
                        break;
                    }
                    if let Some(what) = line.strip_prefix("stage ") {
                        let what = what.trim().to_string();
                        set(shared, &w.key, |j| j.stage = what);
                        continue;
                    }
                    if let Some(p) = line.strip_prefix("progress ").and_then(|p| p.trim().parse::<f64>().ok()) {
                        let p = p.clamp(0.0, 1.0);
                        let el = t0.elapsed().as_secs_f64();
                        set(shared, &w.key, |j| {
                            j.progress = p;
                            j.seconds_left = if p > 0.05 && el > 2.0 { el * (1.0 - p) / p } else { 0.0 };
                        });
                    }
                }
                Err(RecvTimeoutError::Timeout) => continue,
                Err(RecvTimeoutError::Disconnected) => break,
            }
        }
    }
    let got = match ended {
        Some(Ok(())) => Ok(()),
        Some(Err(why)) => Err(if why.is_empty() { sv.last_error() } else { why }),
        None => {
            // It stopped (stopped by Cancel, or it broke): the next job starts another.
            let why = sv.last_error();
            eprintln!("transcribing: it stopped mid-job"); *server = None;
            Err(why)
        }
    };
    if let Err(why) = got {
        let _ = std::fs::remove_file(&tmp);
        bail!("{why}");
    }
    if w.speakers_only {
        let got = add_speakers(&tmp, &w.out);
        let _ = std::fs::remove_file(&tmp);
        return got;
    }
    let got = count(&tmp)?;
    stamp(&tmp, &w.source_hash)?;
    std::fs::rename(&tmp, &w.out).with_context(|| format!("{}", w.out.display()))?;
    Ok(got)
}

/// Where a job's sound is fetched to: the cache's sound folder, named for its media.
fn sound_path(w: &Work) -> PathBuf {
    // Each fetch its own file, so a job's sound let go is never another's.
    static N: std::sync::atomic::AtomicU64 = std::sync::atomic::AtomicU64::new(0);
    let n = N.fetch_add(1, std::sync::atomic::Ordering::Relaxed);
    let name = format!("{}\0{}\0{}\0{n}", w.media.display(), w.source_hash, std::process::id());
    shared::cache_root().join("sound").join(format!("{:016x}.wav", shared::fnv(name.as_bytes())))
}

/// Take the sound out of `w`'s media into its WAV (16 kHz mono, as the transcriber
/// hears it). Its path, or None if it has no sound FFmpeg can read.
fn fetch_sound(w: &Work) -> Option<PathBuf> {
    let path = sound_path(w);
    std::fs::create_dir_all(path.parent()?).ok()?;
    let part = path.with_extension("wav.part");
    let t0 = Instant::now();
    let ok = Command::new("ffmpeg")
        .args(["-v", "error", "-nostdin", "-y", "-i"])
        .arg(&w.media)
        .args(["-map", "0:a:0", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", "-f", "wav"])
        .arg(&part)
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::null())
        .status()
        .is_ok_and(|s| s.success());
    if !ok || std::fs::rename(&part, &path).is_err() {
        let _ = std::fs::remove_file(&part);
        eprintln!("transcribing: no sound taken out of {} (the transcriber reads it itself)", w.media.display());
        return None;
    }
    eprintln!("transcribing: sound of {} taken out in {:.1} s", w.media.display(), t0.elapsed().as_secs_f64());
    Some(path)
}

/// The job's sound: fetched ahead already (waited for while it is being), else now.
fn sound_for(shared: &Shared, w: &Work) -> Option<PathBuf> {
    let mut st = shared.state.lock().unwrap();
    while st.fetching.contains(&w.key) && !st.stop {
        st = shared.wake.wait_timeout(st, Duration::from_millis(250)).unwrap().0;
    }
    if let Some(got) = st.fetched.remove(&w.key)
        && got.as_ref().is_none_or(|p| p.exists())
    {
        return got;
    }
    drop(st);
    fetch_sound(w)
}

/// Fetch the sound of the next few jobs queued while the one before runs: a few files
/// at once, more while fast-track is on with no ingest holding it.
fn prefetch(shared: &Arc<Shared>) {
    loop {
        let mut st = shared.state.lock().unwrap();
        if st.stop {
            return;
        }
        if !shared.fast.holds() {
            let ahead = if shared.fast.on() { 6 } else { 3 };
            let next: Vec<Work> = st
                .queue
                .iter()
                .take(ahead)
                .filter(|w| !st.fetching.contains(&w.key) && !st.fetched.contains_key(&w.key))
                .take(ahead.saturating_sub(st.fetching.len()))
                .cloned()
                .collect();
            for w in next {
                st.fetching.insert(w.key.clone());
                let s = shared.clone();
                std::thread::spawn(move || {
                    let got = fetch_sound(&w);
                    let mut st = s.state.lock().unwrap();
                    st.fetching.remove(&w.key);
                    let wanted = st.queue.iter().any(|q| q.key == w.key) || st.running.as_ref().is_some_and(|r| r.0 == w.key);
                    if wanted {
                        st.fetched.insert(w.key.clone(), got);
                    } else if let Some(p) = got {
                        let _ = std::fs::remove_file(p);
                    }
                    s.wake.notify_all();
                });
            }
        }
        let _ = shared.wake.wait_timeout(st, Duration::from_millis(250)).unwrap();
    }
}

/// Sound left in the cache by an engine that stopped part way (a day old or more).
fn clear_old_sound() {
    let Ok(dir) = std::fs::read_dir(shared::cache_root().join("sound")) else { return };
    for e in dir.flatten() {
        let old = e.metadata().and_then(|m| m.modified()).ok().and_then(|t| t.elapsed().ok()).is_some_and(|a| a > Duration::from_secs(86400));
        if old {
            let _ = std::fs::remove_file(e.path());
        }
    }
}

/// The speakers found in `found` put into the transcript at `out` as it is now: its
/// "speakers", "diarized" and each word's "speaker", nothing else, so fixes made while
/// they were being found are kept. Refused if its words are no longer the ones heard (it
/// was transcribed again meanwhile). (The words, the speakers.)
pub fn add_speakers(found: &Path, out: &Path) -> Result<(i64, i64)> {
    let f: serde_json::Value = serde_json::from_str(&std::fs::read_to_string(found)?)?;
    let mut t: serde_json::Value = serde_json::from_str(&std::fs::read_to_string(out).with_context(|| format!("{}", out.display()))?)?;
    let (Some(fw), Some(tw)) = (f["words"].as_array(), t["words"].as_array_mut()) else { bail!(tx!("a transcript without words")) };
    ensure!(fw.len() == tw.len(), tx!("its transcript changed while its speakers were found: find them again"));
    for (a, b) in fw.iter().zip(tw.iter_mut()) {
        match (a.get("speaker"), b.as_object_mut()) {
            (Some(s), Some(o)) => {
                o.insert("speaker".into(), s.clone());
            }
            (None, Some(o)) => {
                o.remove("speaker");
            }
            _ => {}
        }
    }
    for k in ["speakers", "diarized"] {
        t[k] = f[k].clone();
    }
    let tmp = out.with_extension("json.speakers");
    std::fs::write(&tmp, serde_json::to_vec(&t)?)?;
    std::fs::rename(&tmp, out).with_context(|| format!("{}", out.display()))?;
    Ok((words_in(&t), speakers_in(&t)))
}

fn words_in(v: &serde_json::Value) -> i64 {
    v["words"].as_array().map_or(0, |w| w.len() as i64)
}

fn speakers_in(v: &serde_json::Value) -> i64 {
    v["speakers"].as_array().map_or(0, |s| s.len() as i64)
}

/// Tie the transcript at `path` to the file it was made from: its "source_hash".
fn stamp(path: &Path, hash: &str) -> Result<()> {
    let mut v: serde_json::Value = serde_json::from_str(&std::fs::read_to_string(path)?)?;
    v["source_hash"] = hash.into();
    std::fs::write(path, serde_json::to_vec(&v)?)?;
    Ok(())
}

/// (The words, the speakers) in the transcript at `path`.
fn count(path: &Path) -> Result<(i64, i64)> {
    let v: serde_json::Value = serde_json::from_str(&std::fs::read_to_string(path)?)?;
    Ok((words_in(&v), speakers_in(&v)))
}

/// What a transcript says, for listing media.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct Summary {
    pub words: i64,
    /// Words taken out or typed over.
    pub fixed: i64,
    /// The voices found in it (0 if none were looked for).
    pub speakers: i64,
}

/// What a transcript in a library says, for listing media, or
/// None if there is none, or it is another file's (made from a file whose hash isn't
/// `hash`: moved in by hand from another library, say; one from before transcripts were
/// stamped is taken as it is). Read again only when its file changes.
pub fn summary(path: &Path, hash: &str) -> Option<Summary> {
    let (s, of) = read(path)?;
    of.is_none_or(|h| h == hash).then_some(s)
}

/// The summaries of many transcripts in one library's transcripts folder `dir`, by media
/// id: `wanted` is (id, its source hash), as `summary` takes them one at a time. The
/// folder is listed once (on a NAS a file's time then comes with the listing, not a round
/// trip each), and what each file says is kept on this machine's disk
/// (<cache>/transcript-summaries/), read again only when its time or size moved. Listing
/// a feature project's 23,298 files read its 18,841 transcripts from a
/// NAS each time, 140 s cold, the interface waiting all that while.
pub fn summaries(dir: &Path, wanted: &[(i64, String)]) -> BTreeMap<i64, Summary> {
    let names: Vec<String> = wanted.iter().map(|(id, _)| format!("{id}.json")).collect();
    let mut out = BTreeMap::new();
    with_kept(dir, Some(&names), |kept, here| {
        for ((id, hash), name) in wanted.iter().zip(&names) {
            if here.contains_key(name)
                && let Some((_, _, s, of)) = kept.get(name)
                && of.as_deref().is_none_or(|h| h == hash)
            {
                out.insert(*id, *s);
            }
        }
    });
    out
}

/// Every transcript in each of `dirs` (libraries' transcripts folders) read into the
/// kept summaries, on a thread: begun as a project opens, so that a machine's first
/// listing of its media has them. `summaries_reading` says how many are still to read.
pub fn warm(dirs: Vec<PathBuf>) {
    if dirs.is_empty() {
        return;
    }
    WARMING.fetch_add(1, Ordering::SeqCst);
    let made = std::thread::Builder::new().name("transcript summaries".into()).spawn(move || {
        for dir in dirs {
            with_kept(&dir, None, |_, _| {});
        }
        WARMING.fetch_sub(1, Ordering::SeqCst);
    });
    if made.is_err() {
        WARMING.fetch_sub(1, Ordering::SeqCst);
    }
}

/// How many transcripts are still to be read for their summaries (Status); at least 1
/// while a project's are being gone through, before they are counted.
pub fn summaries_reading() -> u64 {
    READING.load(Ordering::SeqCst).max(WARMING.load(Ordering::SeqCst).min(1))
}

static READING: AtomicU64 = AtomicU64::new(0);
static WARMING: AtomicU64 = AtomicU64::new(0);

type Kept = BTreeMap<String, (i128, u64, Summary, Option<String>)>;
/// A published copy of a folder's summaries is written at once after this many were
/// read, else no oftener than PUBLISH_EVERY.
const PUBLISH_AT_ONCE: usize = 256;
const PUBLISH_EVERY: Duration = Duration::from_secs(600);

/// The summaries kept in the file at `file` (this machine's, or a library's published
/// copy): by transcript file name, with the time and size it was read at.
fn kept_in(file: &Path) -> Kept {
    let v: serde_json::Value = std::fs::read_to_string(file).ok().and_then(|t| serde_json::from_str(&t).ok()).unwrap_or_default();
    let mut k = Kept::new();
    for (name, e) in v.as_object().into_iter().flatten() {
        let n = |i: usize| e.get(i).and_then(|x| x.as_i64());
        if let (Some(t), Some(len), Some(words), Some(fixed), Some(speakers)) = (e.get(0).and_then(|x| x.as_str()).and_then(|x| x.parse::<i128>().ok()), n(1), n(2), n(3), n(4)) {
            k.insert(name.clone(), (t, len as u64, Summary { words, fixed, speakers }, e.get(5).and_then(|x| x.as_str()).map(str::to_owned)));
        }
    }
    k
}
type Here = std::collections::HashMap<String, (i128, u64)>;

/// The kept summaries of the transcripts folder `dir`, brought up to date for `names`
/// (None: every transcript there) and handed to `then` with the folder's listing.
fn with_kept(dir: &Path, names: Option<&[String]>, then: impl FnOnce(&Kept, &Here)) {
    static KEPT: Mutex<Option<BTreeMap<PathBuf, Kept>>> = Mutex::new(None);
    let mut here = Here::new();
    // (Where the listing itself says each file's time and length, they are taken from it.)
    let listed = platform::fs::listed_with_times(dir);
    for (name, t, len) in listed.iter().flatten() {
        let name = name.to_string_lossy();
        if name.ends_with(".json") {
            here.insert(name.into_owned(), (t.as_nanos() as i128, *len));
        }
    }
    let rd = if listed.is_some() { None } else { Some(std::fs::read_dir(dir)) };
    if let Some(Err(_)) = rd {
        return;
    }
    for e in rd.into_iter().flatten().flatten().flatten() {
        let name = e.file_name().to_string_lossy().into_owned();
        if !name.ends_with(".json") {
            continue;
        }
        if let Ok(m) = e.metadata() {
            let t = m.modified().ok().and_then(|t| t.duration_since(std::time::UNIX_EPOCH).ok()).map_or(0, |d| d.as_nanos() as i128);
            here.insert(name, (t, m.len()));
        }
    }
    let file = shared::cache_root().join("transcript-summaries").join(format!("{:016x}.json", shared::fnv(dir.to_string_lossy().as_bytes())));
    let mut all = KEPT.lock().unwrap();
    let all = all.get_or_insert_with(BTreeMap::new);
    let shared = shared::is_shared(dir);
    let published = dir.parent().map(|l| l.join(crate::word_index::PUBLISHED_DIR).join("transcript-summaries.json"));
    let kept = all.entry(dir.to_path_buf()).or_insert_with(|| {
        let mut k = kept_in(&file);
        // What another machine published of them, where this one has nothing of a
        // transcript as it now is: a machine's first time on a project reads only the
        // ones changed since.
        if shared && let Some(p) = &published {
            for (name, theirs) in kept_in(p) {
                let now = here.get(&name);
                if now.is_some_and(|&(t, len)| theirs.0 == t && theirs.1 == len) && !k.get(&name).is_some_and(|ours| now == Some(&(ours.0, ours.1))) {
                    k.insert(name, theirs);
                }
            }
        }
        k
    });
    let stale = |name: &String| here.get(name).is_some_and(|&(t, len)| !kept.get(name).is_some_and(|k| k.0 == t && k.1 == len));
    let to_read: Vec<String> = match names {
        Some(names) => names.iter().filter(|n| stale(n)).cloned().collect(),
        None => here.keys().filter(|n| stale(n)).cloned().collect(),
    };
    READING.fetch_add(to_read.len() as u64, Ordering::SeqCst);
    let changed = !to_read.is_empty();
    let n_read = to_read.len();
    for name in to_read {
        let (t, len) = here[&name];
        let path = dir.join(&name);
        if let Some(v) = shared::local(&path).and_then(|p| std::fs::read_to_string(p).ok()).and_then(|t| serde_json::from_str::<serde_json::Value>(&t).ok())
            && let Some(ws) = v["words"].as_array()
        {
            let fixed = ws.iter().filter(|w| w.get("removed").is_some() || w.get("was").is_some()).count() as i64;
            let s = Summary { words: ws.len() as i64, fixed, speakers: speakers_in(&v) };
            kept.insert(name.clone(), (t, len, s, v["source_hash"].as_str().map(str::to_owned)));
        }
        READING.fetch_sub(1, Ordering::SeqCst);
    }
    if changed {
        let v: serde_json::Map<String, serde_json::Value> = kept
            .iter()
            .map(|(name, (t, len, s, of))| (name.clone(), serde_json::json!([t.to_string(), len, s.words, s.fixed, s.speakers, of])))
            .collect();
        if let Some(d) = file.parent() {
            let _ = std::fs::create_dir_all(d);
        }
        let tmp = file.with_extension("part");
        if std::fs::write(&tmp, serde_json::Value::Object(v).to_string()).is_ok() {
            let _ = std::fs::rename(&tmp, &file);
        }
        // Published for the other machines, with what a copy there has of transcripts
        // not looked at here: no oftener than PUBLISH_EVERY but after a large reading.
        static LAST: Mutex<Option<BTreeMap<PathBuf, Instant>>> = Mutex::new(None);
        let due = n_read >= PUBLISH_AT_ONCE || !LAST.lock().unwrap().get_or_insert_with(BTreeMap::new).get(dir).is_some_and(|t| t.elapsed() < PUBLISH_EVERY);
        if shared && due && let Some(p) = &published {
            LAST.lock().unwrap().get_or_insert_with(BTreeMap::new).insert(dir.to_path_buf(), Instant::now());
            let mut out = kept_in(p);
            out.retain(|name, theirs| here.get(name).is_some_and(|&(t, len)| theirs.0 == t && theirs.1 == len));
            for (name, ours) in kept.iter().filter(|(name, ours)| here.get(*name) == Some(&(ours.0, ours.1))) {
                out.insert(name.clone(), ours.clone());
            }
            let v: serde_json::Map<String, serde_json::Value> = out.iter().map(|(name, (t, len, s, of))| (name.clone(), serde_json::json!([t.to_string(), len, s.words, s.fixed, s.speakers, of]))).collect();
            if let Some(d) = p.parent() {
                let _ = std::fs::create_dir_all(d);
            }
            let part = p.with_file_name(format!("transcript-summaries.json.{:016x}-{}.part", shared::fnv(crate::machine::this().name.as_bytes()), std::process::id()));
            if std::fs::write(&part, serde_json::Value::Object(v).to_string()).is_err() || std::fs::rename(&part, p).is_err() {
                let _ = std::fs::remove_file(&part);
            }
        }
    }
    then(kept, &here);
}

/// Whether a transcript at `path` is the one of the media whose source hashes as `hash`
/// (there being none counts as yes: nothing there to mistake).
pub fn belongs(path: &Path, hash: &str) -> bool {
    read(path).is_none_or(|(_, of)| of.is_none_or(|h| h == hash))
}

fn read(path: &Path) -> Option<(Summary, Option<String>)> {
    use std::collections::HashMap;
    type Seen = HashMap<PathBuf, (std::time::SystemTime, (Summary, Option<String>))>;
    static SEEN: Mutex<Option<Seen>> = Mutex::new(None);
    let stamp = platform::fs::modified_soon(path)?;
    if let Some((s, got)) = SEEN.lock().unwrap().get_or_insert_with(HashMap::new).get(path)
        && *s == stamp
    {
        return Some(got.clone());
    }
    // Read with the list let go of: a read on shared storage waits as long as it does.
    let v: serde_json::Value = serde_json::from_str(&std::fs::read_to_string(shared::local(path)?).ok()?).ok()?;
    let ws = v["words"].as_array()?;
    let fixed = ws.iter().filter(|w| w.get("removed").is_some() || w.get("was").is_some()).count() as i64;
    let got = (Summary { words: ws.len() as i64, fixed, speakers: speakers_in(&v) }, v["source_hash"].as_str().map(str::to_owned));
    SEEN.lock().unwrap().get_or_insert_with(HashMap::new).insert(path.to_path_buf(), (stamp, got.clone()));
    Some(got)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn speakers_join_the_transcript_as_it_is_now_its_fixes_kept() {
        let dir = std::env::temp_dir().join(format!("speakers-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&dir);
        std::fs::create_dir_all(&dir).unwrap();
        let (out, found) = (dir.join("1.json"), dir.join("1.json.part"));
        // The transcript as it is now: a word typed over and one taken out while the
        // speakers were being found.
        let now = serde_json::json!({"source_hash": "abc", "words": [
            {"text": "Hello", "start": 0.0, "end": 0.4},
            {"text": "there", "was": "the air", "start": 0.5, "end": 0.9},
            {"text": "um", "removed": true, "start": 1.0, "end": 1.1, "speaker": 0}]});
        std::fs::write(&out, now.to_string()).unwrap();
        let heard = serde_json::json!({"words": [
            {"text": "Hello", "start": 0.0, "end": 0.4, "speaker": 0},
            {"text": "the air", "start": 0.5, "end": 0.9, "speaker": 1},
            {"text": "um", "start": 1.0, "end": 1.1}],
            "speakers": [{"name": "Speaker 1"}, {"name": "Speaker 2"}], "diarized": {"threshold": 0.65}});
        std::fs::write(&found, heard.to_string()).unwrap();
        assert_eq!(add_speakers(&found, &out).unwrap(), (3, 2));
        let got: serde_json::Value = serde_json::from_str(&std::fs::read_to_string(&out).unwrap()).unwrap();
        let ws = got["words"].as_array().unwrap();
        assert_eq!((ws[0]["speaker"].as_u64(), ws[1]["speaker"].as_u64()), (Some(0), Some(1)));
        assert!(ws[2].get("speaker").is_none(), "a word given no speaker has none");
        assert_eq!((ws[1]["text"].as_str(), ws[1]["was"].as_str(), ws[2]["removed"].as_bool()), (Some("there"), Some("the air"), Some(true)), "the fixes kept");
        assert_eq!(got["source_hash"], "abc");
        assert_eq!(got["speakers"][1]["name"], "Speaker 2");
        assert_eq!(summary(&out, "abc").map(|s| (s.words, s.fixed, s.speakers)), Some((3, 2, 2)));
        // Transcribed again meanwhile (other words): refused, the transcript left as it is.
        std::fs::write(&found, serde_json::json!({"words": [{"text": "Hi", "start": 0.0, "end": 0.2, "speaker": 0}], "speakers": [{"name": "Speaker 1"}]}).to_string()).unwrap();
        assert!(add_speakers(&found, &out).is_err());
        let _ = std::fs::remove_dir_all(&dir);
    }

    #[test]
    fn a_folders_transcripts_are_read_as_a_project_opens_and_listed_from_what_was_kept() {
        let dir = std::env::temp_dir().join(format!("summaries-warm-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&dir);
        std::fs::create_dir_all(&dir).unwrap();
        for n in 1..=5 {
            let words: Vec<serde_json::Value> = (0..n).map(|i| serde_json::json!({"text": format!("w{i}"), "start": i as f64, "end": i as f64 + 0.5})).collect();
            std::fs::write(dir.join(format!("{n}.json")), serde_json::json!({"source_hash": format!("h{n}"), "words": words}).to_string()).unwrap();
        }
        warm(vec![dir.clone()]);
        let t0 = Instant::now();
        while summaries_reading() > 0 && t0.elapsed() < Duration::from_secs(10) {
            std::thread::sleep(Duration::from_millis(5));
        }
        assert_eq!(summaries_reading(), 0, "read, and said so");
        // Listed after, nothing is read again: a file taken away unseen is still listed
        // only if it is there, and one of another file's hash is left out.
        std::fs::remove_file(dir.join("4.json")).unwrap();
        let got = summaries(&dir, &[(2, "h2".into()), (3, "other".into()), (4, "h4".into()), (5, "h5".into())]);
        assert_eq!(got.keys().copied().collect::<Vec<_>>(), vec![2, 5]);
        assert_eq!(got[&5].words, 5);
        let _ = std::fs::remove_file(shared::cache_root().join("transcript-summaries").join(format!("{:016x}.json", shared::fnv(dir.to_string_lossy().as_bytes()))));
        let _ = std::fs::remove_dir_all(&dir);
    }

    #[test]
    fn summaries_published_in_a_shared_library_are_taken_by_a_machine_that_has_none() {
        let lib = crate::word_index::tests::shared_root().join(format!("summaries-lib-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&lib);
        let dir = lib.join("transcripts");
        std::fs::create_dir_all(&dir).unwrap();
        let cache = shared::cache_root().join("transcript-summaries").join(format!("{:016x}.json", shared::fnv(dir.to_string_lossy().as_bytes())));
        let _ = std::fs::remove_file(&cache);
        for n in 1..=3 {
            let words: Vec<serde_json::Value> = (0..n).map(|i| serde_json::json!({"text": format!("w{i}"), "start": i as f64, "end": i as f64 + 0.5})).collect();
            std::fs::write(dir.join(format!("{n}.json")), serde_json::json!({"source_hash": format!("h{n}"), "words": words}).to_string()).unwrap();
        }
        let wanted = [(1, "h1".to_string()), (2, "h2".to_string()), (3, "h3".to_string())];
        assert_eq!(summaries(&dir, &wanted).len(), 3);
        let published = lib.join(crate::word_index::PUBLISHED_DIR).join("transcript-summaries.json");
        assert_eq!(kept_in(&published).len(), 3, "published in the library");
        // Another machine's copy there says more than the files do: taken as it is where
        // a transcript is as it was published, never where the file has changed since.
        let mut theirs = kept_in(&published);
        theirs.get_mut("2.json").unwrap().2.words = 222;
        theirs.get_mut("3.json").unwrap().2.words = 333;
        theirs.get_mut("3.json").unwrap().1 += 1; // of a 3.json of another size
        let v: serde_json::Map<String, serde_json::Value> = theirs.iter().map(|(name, (t, len, s, of))| (name.clone(), serde_json::json!([t.to_string(), len, s.words, s.fixed, s.speakers, of]))).collect();
        std::fs::write(&published, serde_json::Value::Object(v).to_string()).unwrap();
        let fresh = lib.join("another-machine");
        std::fs::create_dir_all(&fresh).unwrap();
        // As a machine with nothing kept: this one's file gone, and the folder asked
        // for by another spelling of its path, which this process has not listed.
        let _ = std::fs::remove_file(&cache);
        let again = lib.join("another-machine").join("..").join("transcripts");
        let got = summaries(&again, &wanted);
        assert_eq!((got[&1].words, got[&2].words, got[&3].words), (1, 222, 3), "2 as published, 3 read again");
        let _ = std::fs::remove_file(shared::cache_root().join("transcript-summaries").join(format!("{:016x}.json", shared::fnv(again.to_string_lossy().as_bytes()))));
        let _ = std::fs::remove_dir_all(&lib);
    }
}
