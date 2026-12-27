//! The worker processes dialogue runs (dialogue_glue.rs): python/speech.py in its own venv
//! (Chatterbox: a voice cut from a take, takes spoken, heard back, lined up and joined
//! into a line), python/voice_design.py in its venv (a voice from a description), and
//! python/voice_services.py in the app's own (takes made by a service, its key read from
//! the system keyring there, never here); and generation's, python/gen_worker.py, run the
//! same way (generate_glue.rs). Each takes a job a line of JSON on stdin and
//! answers "stage <what>" and "progress <0 to 1>" lines, then "result <JSON>" or "failed
//! <why>". Their own chatter goes to speech.log in the cache folder.

use text::tx;
use std::ffi::OsString;
use std::io::{BufRead, BufReader, Write};
use std::path::PathBuf;
use std::process::{Child, ChildStdin, Command, Stdio};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::mpsc::{Receiver, RecvTimeoutError};
use std::time::Duration;

use anyhow::{Context, Result, anyhow, bail, ensure};
use serde_json::Value;

/// Preferences: the speech worker's folder (its venv inside), and the voice designer's.
pub const TOOLS: &str = "speech.tools";
pub const DESIGN_TOOLS: &str = "speech.design_tools";

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Which {
    Speech,
    Design,
    Services,
    /// Generation's (python/gen_worker.py): the models, the services' requests, ComfyUI.
    Generation,
    /// The Titler's (python/title_script_worker.py): a title's Python scripts run.
    TitleScripts,
}

/// A job stopped by CancelDialogue.
#[derive(Debug)]
pub struct Stopped;

impl std::fmt::Display for Stopped {
    fn fmt(&self, f: &mut std::fmt::Formatter) -> std::fmt::Result {
        f.write_str("stopped")
    }
}

impl std::error::Error for Stopped {}

/// Where the workers' chatter goes.
pub fn log() -> PathBuf {
    shared::cache_root().join("speech.log")
}

/// The speech worker's folder, or the voice designer's: the environment's
/// ($EDITBRAIN_SPEECH, $EDITBRAIN_VOICEDESIGN), else the preference's (`set`), else the
/// data folder's.
pub fn folder(which: Which, set: Option<&str>) -> PathBuf {
    let (env, default) = if which == Which::Design { ("EDITBRAIN_VOICEDESIGN", "voicedesign") } else { ("EDITBRAIN_SPEECH", "speech") };
    if let Some(v) = std::env::var_os(env).filter(|v| !v.is_empty()) {
        return PathBuf::from(v);
    }
    match set.filter(|s| !s.is_empty()) {
        Some(s) => PathBuf::from(s),
        None => platform::paths::data_home().join("editbrain").join(default),
    }
}

fn beside_engine(script: &str) -> Result<PathBuf> {
    let exe = std::env::current_exe()?;
    exe.ancestors()
        .map(|a| a.join("python").join(script))
        .find(|p| p.exists())
        .ok_or_else(|| anyhow!(tx!("python/{script} not found beside the engine")))
}

/// How a worker is run: [python, script, "--serve"...]. An error says what to set up.
pub fn command(which: Which, set: Option<&str>) -> Result<Vec<OsString>> {
    let (python, script, idle) = match which {
        Which::Speech | Which::Design => {
            let at = folder(which, set);
            let python = platform::paths::venv_python(&at.join("venv"));
            if which == Which::Design {
                ensure!(python.exists(), tx!("Design a voice isn't set up: no venv in {folder} (scripts/voicedesign_setup.sh makes it)", folder = at.display()));
                (python, beside_engine("voice_design.py")?, "2")
            } else {
                ensure!(python.exists(), tx!("dialogue synthesis isn't set up: no venv in {folder} (scripts/speech_setup.sh makes it)", folder = at.display()));
                (python, beside_engine("speech.py")?, "10")
            }
        }
        Which::Services | Which::Generation | Which::TitleScripts => {
            let name = match which {
                Which::Services => "voice_services.py",
                Which::TitleScripts => "title_script_worker.py",
                _ => "gen_worker.py",
            };
            let script = beside_engine(name)?;
            let home = script.parent().and_then(|p| p.parent()).ok_or_else(|| anyhow!(tx!("python/{name} has no folder")))?;
            let python = platform::paths::own_python(home);
            ensure!(python.exists(), tx!("{python} is missing (the Python that asks the services and runs title scripts)", python = python.display()));
            (python, script, "1")
        }
    };
    Ok(vec![python.into_os_string(), script.into_os_string(), "--serve".into(), "--idle".into(), idle.into()])
}

/// The built-in voices (python/voices/voices.json): {"accents": {key: label}, "voices":
/// [{"id", "group", "group_title", "label", "title", "accents": {accent: file}, "made"}]}, each file a full path.
pub fn stock() -> Result<Value> {
    let list = beside_engine("voices/voices.json")?;
    let dir = list.parent().expect("in a folder").to_path_buf();
    let mut doc: Value = serde_json::from_str(&std::fs::read_to_string(&list).with_context(|| tx!("reading {list}", list = list.display()))?)?;
    for v in doc["voices"].as_array_mut().into_iter().flatten() {
        // Its name and its group in the engine's language, beside the ones it is known by.
        for (key, shown) in [("label", "title"), ("group", "group_title")] {
            if let Some(name) = v[key].as_str().map(text::tr) {
                v[shown] = name.into();
            }
        }
        for (_, file) in v["accents"].as_object_mut().into_iter().flatten() {
            if let Some(rel) = file.as_str() {
                *file = dir.join(rel).display().to_string().into();
            }
        }
    }
    Ok(doc)
}

/// A built-in voice's reference file in `accent` (its own when it has that, else its
/// first), and its label.
pub fn stock_voice(id: &str, accent: &str) -> Result<(String, String)> {
    let doc = stock()?;
    let v = doc["voices"].as_array().into_iter().flatten().find(|v| v["id"] == id).ok_or_else(|| anyhow!(tx!("no built-in voice {id:?}")))?;
    let a = v["accents"].as_object().ok_or_else(|| anyhow!(tx!("the built-in voice {id:?} has no file")))?;
    let file = a
        .get(accent)
        .or_else(|| a.get("own"))
        .or_else(|| a.values().next())
        .and_then(Value::as_str)
        .ok_or_else(|| anyhow!(tx!("the built-in voice {id:?} has no file")))?;
    Ok((file.to_string(), v["label"].as_str().unwrap_or(id).to_string()))
}

/// What a worker says while a job runs.
pub enum Said<'a> {
    Stage(&'a str),
    Progress(f64),
}

/// A worker process, given one job at a time.
pub struct Worker {
    child: Child,
    stdin: ChildStdin,
    lines: Receiver<String>,
    pub command: Vec<OsString>,
}

impl Worker {
    pub fn start(command: &[OsString]) -> Result<Worker> {
        let log = log();
        if let Some(dir) = log.parent() {
            let _ = std::fs::create_dir_all(dir);
        }
        let err = std::fs::OpenOptions::new().create(true).append(true).open(&log).map(Stdio::from).unwrap_or_else(|_| Stdio::null());
        // Ended with the engine, however it ends; let go of before that as it always was.
        let h = platform::process::Helper { die_with_parent: true, ..Default::default() };
        let mut cmd = Command::new(&command[0]);
        cmd.env(text::LANGUAGE_ENV, text::language());  // it says its stages and what goes wrong in the engine's language
        cmd.args(&command[1..]);
        platform::process::helper(&mut cmd, h);
        cmd.stdin(Stdio::piped()).stdout(Stdio::piped()).stderr(err);
        let mut child = platform::process::spawn(&mut cmd, h).with_context(|| tx!("starting {command}", command = PathBuf::from(&command[0]).display()))?;
        let (tx, lines) = std::sync::mpsc::channel();
        let stdout = child.stdout.take().expect("piped");
        std::thread::spawn(move || {
            // Read as bytes: a library printing something not UTF-8 mustn't end the job.
            let mut r = BufReader::new(stdout);
            let mut buf = Vec::new();
            loop {
                buf.clear();
                match r.read_until(b'\n', &mut buf) {
                    Ok(0) | Err(_) => break,
                    Ok(_) => {
                        if tx.send(String::from_utf8_lossy(&buf).trim_end_matches(['\n', '\r']).to_string()).is_err() {
                            break;
                        }
                    }
                }
            }
        });
        let stdin = child.stdin.take().expect("piped");
        Ok(Worker {
            child,
            stdin,
            lines,
            command: command.to_vec(),
        })
    }

    pub fn alive(&mut self) -> bool {
        matches!(self.child.try_wait(), Ok(None))
    }

    /// One job, its result. `said` hears how it goes; `stop` set stops it (the worker
    /// with it: the next job starts another).
    pub fn call(&mut self, job: &Value, said: &mut dyn FnMut(Said), stop: &AtomicBool) -> Result<Value> {
        self.call_how(job, said, stop, false)
    }

    /// As call, but a job to stop is asked to (a line "stop"): the worker ends it its own
    /// way (a request canceled at its service, a program it started stopped) and answers.
    pub fn call_asking(&mut self, job: &Value, said: &mut dyn FnMut(Said), stop: &AtomicBool) -> Result<Value> {
        self.call_how(job, said, stop, true)
    }

    fn call_how(&mut self, job: &Value, said: &mut dyn FnMut(Said), stop: &AtomicBool, ask: bool) -> Result<Value> {
        let gone = || anyhow!(tx!("the worker stopped: see {log}", log = log().display()));
        writeln!(self.stdin, "{job}").and_then(|_| self.stdin.flush()).map_err(|_| gone())?;
        let mut asked = false;
        loop {
            if stop.load(Ordering::Relaxed) && ask {
                if !asked {
                    asked = true;
                    writeln!(self.stdin, "stop").and_then(|_| self.stdin.flush()).map_err(|_| gone())?;
                }
            } else if stop.load(Ordering::Relaxed) {
                let _ = self.child.kill();
                return Err(Stopped.into());
            }
            let line = match self.lines.recv_timeout(Duration::from_millis(100)) {
                Ok(line) => line,
                Err(RecvTimeoutError::Timeout) => continue,
                Err(RecvTimeoutError::Disconnected) => return Err(gone()),
            };
            if let Some(json) = line.strip_prefix("result ") {
                return serde_json::from_str(json).context(tx!("the speech worker's answer"));
            }
            if let Some(why) = line.strip_prefix("failed ") {
                bail!("{why}");
            }
            if let Some(what) = line.strip_prefix("stage ") {
                said(Said::Stage(what));
            } else if let Some(p) = line.strip_prefix("progress ").and_then(|p| p.trim().parse::<f64>().ok()) {
                said(Said::Progress(p));
            }
        }
    }
}

impl Drop for Worker {
    fn drop(&mut self) {
        // Its stdin closed, the worker ends by itself; one still in a job is stopped.
        let _ = self.child.kill();
        let _ = self.child.wait();
    }
}
