//! Waveforms made in the background (MakeWaveforms): the peaks a file's sound tracks are
//! drawn from, for files whose peaks ingest didn't make (taken in by hand, brought from
//! another library, a failed run). One file at a time on a thread of its own, held while
//! the picture moves, so playback never waits on it.

use text::tx;
use std::collections::VecDeque;
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Condvar, Mutex};
use std::time::Duration;

struct Job {
    key: String,
    media: PathBuf,
    out: PathBuf,
}

#[derive(Default)]
struct State {
    queue: VecDeque<Job>,
    making: Option<String>,
    made: usize,
    problem: Option<String>,
    started: bool,
}

static STATE: Mutex<State> = Mutex::new(State { queue: VecDeque::new(), making: None, made: 0, problem: None, started: false });
static WAKE: Condvar = Condvar::new();
static MOVING: AtomicBool = AtomicBool::new(false);

/// Queue these files' peaks: (media key, the media file, where its peaks go). A key queued
/// or being made already is left as it is. Returns how many were queued.
pub fn add(jobs: Vec<(String, PathBuf, PathBuf)>) -> usize {
    let mut s = STATE.lock().unwrap_or_else(|e| e.into_inner());
    let mut n = 0;
    for (key, media, out) in jobs {
        if s.making.as_deref() == Some(key.as_str()) || s.queue.iter().any(|j| j.key == key) {
            continue;
        }
        s.queue.push_back(Job { key, media, out });
        n += 1;
    }
    if !s.started {
        s.started = true;
        let _ = std::thread::Builder::new().name("waveforms".into()).spawn(work);
    }
    WAKE.notify_all();
    n
}

/// Drop what is queued (the file being made is finished). Returns how many were dropped.
pub fn cancel() -> usize {
    let mut s = STATE.lock().unwrap_or_else(|e| e.into_inner());
    let n = s.queue.len();
    s.queue.clear();
    n
}

/// Whether the picture moves: nothing new is started while it does.
pub fn set_moving(moving: bool) {
    if MOVING.swap(moving, Ordering::SeqCst) && !moving {
        WAKE.notify_all();
    }
}

/// For the status: (files left, the one being made among them; made since the engine
/// started; held while the picture moves; the last failure).
pub fn status() -> (usize, usize, bool, Option<String>) {
    let s = STATE.lock().unwrap_or_else(|e| e.into_inner());
    let left = s.queue.len() + usize::from(s.making.is_some());
    (left, s.made, left > 0 && MOVING.load(Ordering::SeqCst), s.problem.clone())
}

/// The peaks folder of `out` (`<library>/peaks/<id>.peaks`) made if missing, only while
/// its library is there: a job for a library moved away while it waited fails, said as
/// the library being away, and is asked again once it is back (its peaks still missing).
fn ready(out: &Path) -> anyhow::Result<()> {
    let dir = out.parent().ok_or_else(|| anyhow::anyhow!(tx!("{file}: no folder", file = out.display())))?;
    let library = dir.parent().ok_or_else(|| anyhow::anyhow!(tx!("{file}: no library", file = out.display())))?;
    ingest::catalog::folder_in(library, dir)
}

fn work() {
    loop {
        let job = {
            let mut s = STATE.lock().unwrap_or_else(|e| e.into_inner());
            while s.queue.is_empty() || MOVING.load(Ordering::SeqCst) {
                s = WAKE.wait_timeout(s, Duration::from_millis(500)).unwrap_or_else(|e| e.into_inner()).0;
            }
            let j = s.queue.pop_front().expect("not empty");
            s.making = Some(j.key.clone());
            j
        };
        // Made beside, then swapped in: one stopped part way leaves no half file.
        let tmp = job.out.with_extension("peaks.part");
        let got = ready(&job.out).and_then(|_| ingest::peaks::make(&job.media, &tmp)).and_then(|_| {
            if tmp.exists() {
                std::fs::rename(&tmp, &job.out)?;
            }
            Ok(())
        });
        let mut s = STATE.lock().unwrap_or_else(|e| e.into_inner());
        s.making = None;
        match got {
            Ok(()) => s.made += 1,
            Err(e) => {
                let _ = std::fs::remove_file(&tmp);
                eprintln!("waveforms: {}: {e:#}", job.key);
                s.problem = Some(format!("{}: {e:#}", job.media.file_name().map(|n| n.to_string_lossy().into_owned()).unwrap_or_default()));
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_job_for_a_library_gone_makes_nothing() {
        let dir = std::env::temp_dir().join(format!("editbrain-waveforms-away-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&dir);
        std::fs::create_dir_all(&dir).unwrap();
        // Moved away while the job waited: its folder is no more.
        let away = dir.join("lib");
        let e = ready(&ingest::peaks::path(&away, 3)).expect_err("its library is away");
        assert!(format!("{e:#}").contains("library away"), "said as the library being away: {e:#}");
        assert!(!away.exists(), "no empty library made where it was");
        // Back: its peaks folder is made.
        std::fs::create_dir_all(&away).unwrap();
        std::fs::write(away.join("catalog.db"), b"").unwrap();
        ready(&ingest::peaks::path(&away, 3)).expect("its library is there");
        assert!(away.join("peaks").is_dir());
        let _ = std::fs::remove_dir_all(&dir);
    }
}
