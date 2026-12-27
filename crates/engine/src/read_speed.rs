//! How fast each media location reads, measured on this machine: Auto moves the
//! originals a slow location can't feed onto proxies, and the Output panel says how long
//! a render will spend reading. One file of the location is read, 64 MB from its middle
//! with the system's cached copy dropped first, on a thread of its own.

use text::tx;
use std::collections::BTreeMap;
use std::fs::File;
use std::io::{Read, Seek, SeekFrom};
use std::path::{Path, PathBuf};
use std::sync::{Arc, Mutex};
use std::time::Instant;

use anyhow::{Context, Result, ensure};

/// How much of a file a measure reads.
const SAMPLE: u64 = 64 << 20;
/// Files smaller than this say little about a location's speed.
const LEAST: u64 = 8 << 20;

#[derive(Default)]
struct State {
    /// Locations being measured now.
    measuring: Vec<String>,
    /// Measured, not yet taken by the controller: (location, MB/s or why not).
    done: Vec<(String, Result<f64, String>)>,
    /// Locations given a speed by hand while being measured: that measure is dropped.
    dropped: Vec<String>,
}

#[derive(Clone, Default)]
pub struct ReadSpeeds {
    state: Arc<Mutex<State>>,
}

impl ReadSpeeds {
    /// Measure `location` by reading `file`, unless it is being measured.
    pub fn measure(&self, location: &str, file: PathBuf) {
        let mut s = self.state.lock().unwrap();
        if s.measuring.iter().any(|l| l == location) {
            return;
        }
        s.measuring.push(location.into());
        drop(s);
        let (state, location) = (self.state.clone(), location.to_owned());
        std::thread::Builder::new()
            .name("read-speed".into())
            .spawn(move || {
                let got = read_speed(&file).map_err(|e| format!("{e:#}"));
                let mut s = state.lock().unwrap();
                s.measuring.retain(|l| *l != location);
                if let Some(i) = s.dropped.iter().position(|l| *l == location) {
                    s.dropped.remove(i);
                } else {
                    s.done.push((location, got));
                }
            })
            .expect("starting a read measure");
    }

    /// Locations being measured, or measured and not yet taken: a speed shown beside
    /// one not in this list is the one that stays.
    pub fn measuring(&self) -> Vec<String> {
        let s = self.state.lock().unwrap();
        let mut l = s.measuring.clone();
        l.extend(s.done.iter().map(|d| d.0.clone()).filter(|d| !s.measuring.contains(d)));
        l
    }

    /// A speed given by hand: a measure of `location` under way or not yet taken is dropped.
    pub fn drop_measure(&self, location: &str) {
        let mut s = self.state.lock().unwrap();
        s.done.retain(|d| d.0 != location);
        if s.measuring.iter().any(|l| l == location) && !s.dropped.iter().any(|l| l == location) {
            s.dropped.push(location.into());
        }
    }

    /// What has been measured since last asked.
    pub fn take(&self) -> Vec<(String, Result<f64, String>)> {
        std::mem::take(&mut self.state.lock().unwrap().done)
    }
}

/// MB/s reading `path` from its middle, the system's cached copy of that part dropped.
pub fn read_speed(path: &Path) -> Result<f64> {
    let mut f = File::open(path).with_context(|| tx!("opening {path}", path = path.display()))?;
    let size = f.metadata()?.len();
    ensure!(size >= LEAST, tx!("{path} is too small to measure by", path = path.display()));
    let len = SAMPLE.min(size);
    let at = (size - len) / 2 & !4095;
    platform::fs::advise(&f, at, len, platform::fs::Advice::DontNeed);
    f.seek(SeekFrom::Start(at))?;
    let mut buf = vec![0u8; 4 << 20];
    let t0 = Instant::now();
    let mut left = len;
    while left > 0 {
        let want = left.min(buf.len() as u64) as usize;
        let n = f.read(&mut buf[..want])?;
        ensure!(n > 0, tx!("{path} ended early", path = path.display()));
        left -= n as u64;
    }
    let secs = t0.elapsed().as_secs_f64().max(1e-6);
    Ok(len as f64 / 1e6 / secs)
}

/// The biggest file among the first few hundred under `dir`, to measure it by. Past those it
/// goes on until one is big enough (the order a folder is read in differs from drive to
/// drive, so the first few hundred can all be small), and gives up after some thousands.
pub fn a_file_in(dir: &Path) -> Option<PathBuf> {
    let mut best: Option<(u64, PathBuf)> = None;
    let mut seen = 0;
    let mut stack = vec![(dir.to_path_buf(), 0)];
    while let Some((d, depth)) = stack.pop() {
        let Ok(rd) = std::fs::read_dir(&d) else { continue };
        for e in rd.flatten() {
            let Ok(t) = e.file_type() else { continue };
            if t.is_dir() && depth < 4 {
                stack.push((e.path(), depth + 1));
            } else if t.is_file() {
                seen += 1;
                let n = e.metadata().map_or(0, |m| m.len());
                if n >= LEAST && best.as_ref().is_none_or(|b| n > b.0) {
                    best = Some((n, e.path()));
                }
            }
            if (seen > 400 && best.is_some()) || seen > 20_000 {
                return best.map(|b| b.1);
            }
        }
    }
    best.map(|b| b.1)
}

/// The media location holding `path`: the deepest whose folder it is in.
pub fn location_of<'a>(at: &'a BTreeMap<String, PathBuf>, path: &Path) -> Option<&'a str> {
    at.iter().filter(|(_, d)| platform::paths::starts_with(path, d)).max_by_key(|(_, d)| d.as_os_str().len()).map(|(n, _)| n.as_str())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_path_is_in_the_deepest_location_whatever_the_names() {
        // A whole drive's location and one inside it: the inner one holds what is in it,
        // though the drive's name sorts first.
        let at = BTreeMap::from([("4TB".to_string(), PathBuf::from("/media/d")), ("test-media".to_string(), PathBuf::from("/media/d/test"))]);
        assert_eq!(location_of(&at, Path::new("/media/d/test/m7h/lib")), Some("test-media"));
        assert_eq!(location_of(&at, Path::new("/media/d/other")), Some("4TB"));
        assert_eq!(location_of(&at, Path::new("/elsewhere")), None);
    }
}
