//! Bins and sequences read for whole-project work (every clip by kind, moving media,
//! taking media in, relinking moved media) on a low-priority thread, waiting while the
//! picture moves: the controller merges what it parsed a few at a time between its other
//! work, and answers the work once every bin is in.

use std::path::PathBuf;
use std::sync::atomic::{AtomicBool, AtomicU64, Ordering};
use std::sync::mpsc::{Receiver, Sender, channel};
use std::sync::Arc;
use std::time::Duration;

use project::Parsed;
use timeline::units::Unit;

/// How nice the reading thread is: below playback, decoding and proxies.
const NICE: i32 = 15;

/// What it read: a job's serial, and the bin parsed or why not.
pub type Read = (u64, Unit, Result<Parsed, String>);

pub struct BinReader {
    jobs: Sender<(u64, Vec<(Unit, PathBuf)>)>,
    done: Receiver<Read>,
    /// The picture moves: the thread waits before reading the next file.
    paused: Arc<AtomicBool>,
    /// The job it works on now; an older one's files are passed over.
    current: Arc<AtomicU64>,
    serial: u64,
}

impl BinReader {
    pub fn start() -> Self {
        let (jobs, rx) = channel::<(u64, Vec<(Unit, PathBuf)>)>();
        let (tx, done) = channel();
        let paused = Arc::new(AtomicBool::new(false));
        let current = Arc::new(AtomicU64::new(0));
        let (p, c) = (paused.clone(), current.clone());
        std::thread::Builder::new()
            .name("bin-reader".into())
            .spawn(move || {
                platform::thread::set_nice(NICE); // failure only leaves the default
                while let Ok((serial, files)) = rx.recv() {
                    for (u, path) in files {
                        while p.load(Ordering::Relaxed) && c.load(Ordering::Relaxed) == serial {
                            std::thread::sleep(Duration::from_millis(20));
                        }
                        if c.load(Ordering::Relaxed) != serial {
                            break;
                        }
                        if tx.send((serial, u, project::Document::read_file(u, &path))).is_err() {
                            return;
                        }
                    }
                }
            })
            .expect("starting the bin reader");
        BinReader { jobs, done, paused, current, serial: 0 }
    }

    /// Read `files`, in place of any job before.
    pub fn read(&mut self, files: Vec<(Unit, PathBuf)>) {
        self.serial += 1;
        self.current.store(self.serial, Ordering::Relaxed);
        let _ = self.jobs.send((self.serial, files));
    }

    /// Stop reading for the job there is (the project closed).
    pub fn cancel(&mut self) {
        self.serial += 1;
        self.current.store(self.serial, Ordering::Relaxed);
    }

    pub fn set_paused(&self, on: bool) {
        self.paused.store(on, Ordering::Relaxed);
    }

    /// What it has read for the job there is now, up to `most`.
    pub fn take(&self, most: usize) -> Vec<Read> {
        let mut out = Vec::new();
        while out.len() < most {
            match self.done.try_recv() {
                Ok(r) if r.0 == self.serial => out.push(r),
                Ok(_) => {}
                Err(_) => break,
            }
        }
        out
    }
}
