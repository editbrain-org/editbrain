//! Fast-track ingest: "I'm not editing". Measured on a machine of 8 threads with an
//! RTX 2080 Ti and 10 Gb to the NAS, the processor was what held an ingest back: two DNxHR transcodes and the
//! transcriber, the card and the network nearly idle. So while it is on:
//! - camera files are decoded on the graphics card (ingest::worker::How::fast);
//! - the transcodes run at normal priority, and more of them at once while the
//!   processor has cores idle (ingesting.rs);
//! - transcription, proxy making and thumbnails wait until the transcodes are done;
//! - the shell holds playback and the timeline, as it does for a shot made here.
//!
//! The engine keeps it (FastTrackIngest, status `ingest_fast_track`), so it outlives the
//! shell. It goes off when asked, or by itself once the ingest it was on for is done
//! (nothing queued or running, having had something to do); everything is then as it
//! was. Ingest otherwise stays gentle.

use std::sync::atomic::{AtomicBool, Ordering};

#[derive(Default)]
pub struct FastTrack {
    on: AtomicBool,
    /// Some ingest has run since it went on: once nothing is left, it goes off.
    worked: AtomicBool,
}

impl FastTrack {
    pub fn set(&self, on: bool) {
        self.worked.store(false, Ordering::SeqCst);
        self.on.store(on, Ordering::SeqCst);
    }

    pub fn on(&self) -> bool {
        self.on.load(Ordering::SeqCst)
    }

    /// Transcription, proxies and thumbnails wait while it is on for an ingest that has
    /// started. On with nothing to ingest ("I'm not editing" for a batch of transcripts),
    /// nothing waits: transcription then fetches more clips' sound at once.
    pub fn holds(&self) -> bool {
        self.on() && self.worked.load(Ordering::SeqCst)
    }

    /// An ingest job was taken while on.
    pub fn worked(&self) {
        if self.on() {
            self.worked.store(true, Ordering::SeqCst);
        }
    }

    /// A batch of transcription (or finding speakers) is done with no ingest started
    /// while on: off, as for an ingest done. Whether it went off now.
    pub fn transcribed(&self) -> bool {
        if self.on() && !self.worked.load(Ordering::SeqCst) {
            self.set(false);
            eprintln!("fast-track: the transcribing is done, back to normal");
            return true;
        }
        false
    }

    /// Nothing is left to ingest: off, if anything was ingested while on. Whether it
    /// went off now.
    pub fn idle(&self) -> bool {
        if self.on() && self.worked.load(Ordering::SeqCst) {
            self.set(false);
            eprintln!("fast-track ingest: the ingest is done, back to normal");
            return true;
        }
        false
    }
}

/// The share of the processor idle since the last call, 0 to 1 (from /proc/stat's
/// first line); None the first time or where it can't be read.
pub struct Idle {
    last: Option<(u64, u64)>,
}

impl Idle {
    pub fn new() -> Idle {
        Idle { last: None }
    }

    pub fn sample(&mut self) -> Option<f64> {
        let (idle, total) = platform::system::cpu_ticks()?;
        let was = self.last.replace((idle, total));
        let (i0, t0) = was?;
        let dt = total.saturating_sub(t0);
        (dt > 0).then(|| idle.saturating_sub(i0) as f64 / dt as f64)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn goes_off_once_an_ingest_is_done() {
        let f = FastTrack::default();
        assert!(!f.idle(), "off: nothing to do");
        f.set(true);
        assert!(!f.holds(), "on with nothing ingested yet: nothing held (a batch of transcripts runs)");
        assert!(!f.idle(), "on, nothing ingested yet: stays on");
        f.worked();
        assert!(f.holds(), "an ingest started: transcription and the rest wait");
        assert!(f.idle(), "the ingest done: off");
        assert!(!f.on() && !f.holds());
        f.worked();
        assert!(!f.idle(), "off: a job taken does not count");
    }

    #[test]
    fn idle_is_a_share() {
        let mut i = Idle::new();
        let _ = i.sample();
        std::thread::sleep(std::time::Duration::from_millis(50));
        if let Some(x) = i.sample() {
            assert!((0.0..=1.0).contains(&x));
        }
    }
}
