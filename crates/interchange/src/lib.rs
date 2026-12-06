//! Edit interchange: a cut as other edit systems read it, and theirs as ours.
//!
//! One model of a cut (`Timeline`): tracks of clips placed in record time, each a range
//! of a piece of media, with transitions at cuts and markers. Every format is a
//! converter to and from this model, never from the engine's own timeline: OTIO
//! (`otio`), the model's own serialization and the richest, CMX 3600 EDLs (`edl`),
//! Final Cut Pro 7 XML (`fcp7`), FCPXML (`fcpx`) and AAF (`aaf`), which carries sound for
//! Pro Tools. An
//! ALE (`ale`) is a log of the clips a cut uses, written from the model.
//! The engine builds a `Timeline` from a sequence and a sequence from a `Timeline`
//! (crates/engine/src/interchange.rs).
//!
//! Times are flicks (705,600,000 a second: every frame rate and sample rate in use is a
//! whole number of them, so nothing drifts), with the rate each was counted at kept
//! beside them; a format's own units (OTIO's RationalTime, an EDL's timecode) are
//! converted at its edge. Source times are as other systems count them: from midnight,
//! the media's start timecode included (a clip whose file starts at 10:00:00:00 and is
//! used from its first frame has source_in 10 hours).
//!
//! Whatever a format cannot carry is said in a `Report`, returned with every write and
//! read for the user to see: never dropped in silence.

use serde::{Deserialize, Serialize};
use serde_json::Value;

pub mod aaf;
pub mod ale;
pub mod captions;
pub mod edl;
pub mod fcp7;
pub mod fcpx;
pub mod otio;
pub mod timecode;

pub type Flicks = i64;
pub const FLICKS: Flicks = 705_600_000;

/// Frames a second as num/den.
#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct Rate {
    pub num: i64,
    pub den: i64,
}

impl Rate {
    pub const fn new(num: i64, den: i64) -> Rate {
        Rate { num, den }
    }

    /// One frame in flicks.
    pub fn frame(self) -> Flicks {
        FLICKS * self.den / self.num
    }

    pub fn fps(self) -> f64 {
        self.num as f64 / self.den as f64
    }

    /// The rate a float names (23.976 → 24000/1001), the NTSC ones by their 1001.
    pub fn from_f64(r: f64) -> Rate {
        for whole in [24, 30, 48, 60, 120] {
            let ntsc = whole as f64 * 1000.0 / 1001.0;
            if (r - ntsc).abs() < 0.01 {
                return Rate::new(whole * 1000, 1001);
            }
        }
        if (r - r.round()).abs() < 0.001 && r >= 1.0 {
            return Rate::new(r.round() as i64, 1);
        }
        Rate::new((r * 1000.0).round() as i64, 1000)
    }

    /// Time `t` as frames of this rate, to the nearest.
    pub fn frames(self, t: Flicks) -> i64 {
        (t as f64 / self.frame() as f64).round() as i64
    }

    pub fn flicks(self, frames: i64) -> Flicks {
        frames * self.frame()
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub enum Kind {
    Video,
    Audio,
}

/// A cut.
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct Timeline {
    pub name: String,
    pub rate: Rate,
    /// Where it starts, in time of day (its first frame's timecode, from midnight).
    pub start: Flicks,
    /// Picture tracks first (V1 up), then sound (A1 up).
    pub tracks: Vec<Track>,
    /// Its own markers, at times from its start.
    pub markers: Vec<Marker>,
    /// What only editbrain reads (under "editbrain"), or what another system wrote.
    pub metadata: Value,
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct Track {
    pub name: String,
    pub kind: Kind,
    /// In start order, never overlapping: a gap is where there is none.
    pub clips: Vec<Clip>,
    pub metadata: Value,
}

/// A range of media placed in record time.
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct Clip {
    pub name: String,
    /// From the timeline's start.
    pub start: Flicks,
    pub dur: Flicks,
    /// The media's time at the clip's start: from midnight, its start timecode included.
    pub source_in: Flicks,
    pub media: Media,
    /// Its transition from the clip before (or from nothing), at its start.
    pub transition: Option<Transition>,
    /// Its transition to nothing at its end (a fade out).
    pub transition_out: Option<Transition>,
    /// Markers on it, at times from its start.
    pub markers: Vec<Marker>,
    pub enabled: bool,
    /// Plays at this speed (2.0 twice as fast), if not 1.
    pub speed: Option<f64>,
    pub metadata: Value,
}

/// A piece of media, as a file and as a tape.
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct Media {
    pub name: String,
    /// The file, whole, if known.
    pub path: Option<String>,
    /// Its tape or reel name, as EDLs and Avid know it.
    pub reel: Option<String>,
    /// Which of its tracks this is: "V1", "A2" (editbrain's clip tracks).
    pub track: Option<String>,
    pub rate: Rate,
    /// What there is of it: start (from midnight) and length.
    pub available: Option<(Flicks, Flicks)>,
    pub metadata: Value,
}

/// A transition at a cut: `before` it runs into the outgoing side's handle, `after` into
/// the incoming side.
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct Transition {
    /// editbrain's kind names: "dissolve", "dip_black", "wipe_left"...
    pub kind: String,
    pub before: Flicks,
    pub after: Flicks,
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct Marker {
    pub at: Flicks,
    pub dur: Flicks,
    pub name: String,
    /// OTIO's color names: RED, PINK, ORANGE, YELLOW, GREEN, CYAN, BLUE, PURPLE,
    /// MAGENTA, BLACK, WHITE.
    pub colour: String,
    pub comment: String,
    pub metadata: Value,
}

/// What a write or read could not carry, for the user to see: each kind of thing once,
/// with how many and the first few where.
#[derive(Clone, Debug, Default, PartialEq, Serialize, Deserialize)]
pub struct Report {
    pub notes: Vec<Note>,
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct Note {
    pub what: String,
    pub count: usize,
    pub examples: Vec<String>,
}

const EXAMPLES: usize = 5;

impl Report {
    /// One more of `what`, at `example` (a clip's name and where it is, say).
    pub fn add(&mut self, what: impl Into<String>, example: impl Into<String>) {
        let what = what.into();
        let example = example.into();
        match self.notes.iter_mut().find(|n| n.what == what) {
            Some(n) => {
                n.count += 1;
                if n.examples.len() < EXAMPLES && !example.is_empty() && !n.examples.contains(&example) {
                    n.examples.push(example);
                }
            }
            None => self.notes.push(Note { what, count: 1, examples: if example.is_empty() { vec![] } else { vec![example] } }),
        }
    }

    pub fn extend(&mut self, other: Report) {
        for n in other.notes {
            for _ in 0..n.count.saturating_sub(n.examples.len()) {
                self.add(n.what.clone(), "");
            }
            for e in n.examples {
                self.add(n.what.clone(), e);
            }
        }
    }

    pub fn is_empty(&self) -> bool {
        self.notes.is_empty()
    }
}

impl Timeline {
    /// Its length: the end of its last clip.
    pub fn length(&self) -> Flicks {
        self.tracks.iter().filter_map(|t| t.clips.last().map(|c| c.start + c.dur)).max().unwrap_or(0)
    }

    /// Time `t` from its start as record timecode.
    pub fn record_tc(&self, t: Flicks, drop: bool) -> String {
        timecode::format(self.rate.frames(self.start + t), self.rate, drop)
    }
}

/// A short name for where something is in a timeline: "V1 01:00:04:12".
pub fn place(tl: &Timeline, track: &str, t: Flicks) -> String {
    format!("{track} {}", tl.record_tc(t, false))
}
