//! Clips: containers that hold media and anything else about it. A clip is a project
//! object of kind `editbrain.clip`; its `editbrain.tracks` property says which file and
//! channel each of its tracks ("V1", "A1"...) plays, so picture and separately recorded
//! sound can be one clip, and relinking it moves every item that plays it. Everything
//! else a clip holds is its own properties (name, color, fields) and annotations on it
//! (notes, document links, images), so a new kind of content needs no change here.
//!
//! A subclip is a clip that plays a range of another: `editbrain.subclip_of` names that
//! clip and `editbrain.range` is `[in, dur]` in its time. It has no tracks of its own:
//! it plays the other's, its time 0 at `in`, so relinking the clip it came from moves
//! it too.
//!
//! A title clip plays no file: its one track (V1) has the media `TITLE_MEDIA`, and the
//! engine draws the title kept in its `editbrain.title` property (an item cut in from it
//! keeps its own copy). Its `editbrain.length` and `editbrain.rate` say how long it is.
//! An adjustment layer's clip is the same with the media `ADJUST_MEDIA` and no title.

use serde::{Deserialize, Serialize};

use crate::model::{Id, Project, Source};
use crate::time::Flicks;
use crate::value::Value;
use crate::{Error, Result};

pub const CLIP: &str = "editbrain.clip";
pub const TRACKS: &str = "editbrain.tracks";
pub const SUBCLIP_OF: &str = "editbrain.subclip_of";
/// A clip's own level and pan for each sound track, set on the source side of the Audio
/// Mixer: {"A1": {"gain": linear, "pan": -1 to 1}, ...}. A cut of the clip starts its
/// items with them; items already cut keep their own.
pub const SOURCE_LEVELS: &str = "editbrain.source_levels";
/// An item turned off: kept in its place, not played (and a clip's sound track's
/// "off" in SOURCE_LEVELS: its cuts start so).
pub const OFF: &str = "editbrain.off";
pub const RANGE: &str = "editbrain.range";
/// The media of a title clip's track.
pub const TITLE_MEDIA: &str = "editbrain:title";
/// The media of an adjustment layer's clip: no picture of its own, its item's correction
/// and effects done to what is below it.
pub const ADJUST_MEDIA: &str = "editbrain:adjustment";
/// Media keys the engine makes rather than reads start so: titles' pictures, generated
/// sound ("editbrain:sound:tone:1000:-20").
pub const GENERATED_PREFIX: &str = "editbrain:";

/// Whether a media key is made by the engine, no file behind it.
pub fn is_generated_media(key: &str) -> bool {
    key.starts_with(GENERATED_PREFIX)
}
/// A title's spec (the title crate's), on its clip and on the items cut in from it.
pub const TITLE: &str = "editbrain.title";
/// A title clip's length in flicks, and the rate [num, den] it is measured in.
pub const LENGTH: &str = "editbrain.length";
pub const RATE: &str = "editbrain.rate";
/// What a clip's picture was recorded as, when it is not what its file's tags say: a
/// color space's id ("slog3-sgamut3cine"), or "lut:" and a LUT file in its library's
/// luts folder. Absent: automatic. A subclip follows its clip.
pub const INPUT_COLOUR: &str = "editbrain.input_colour";

/// How a clip's alpha element is read, for a shot with its own transparency: "straight"
/// (the default), "premultiplied" (its color already multiplied by its alpha) or
/// "ignore" (solid). A subclip follows its clip.
pub const ALPHA: &str = "editbrain.alpha";

/// A clip's alpha turned inside out (clear where it was solid): true, or absent. A
/// subclip follows its clip.
pub const ALPHA_INVERT: &str = "editbrain.alpha_invert";

/// A clip's own Transform (engine::compositing: position, scale, rotation, anchor, flip
/// and crop, the ones not at their default), in its own frame's pixels: its picture
/// moved everywhere it is used, under its items' own Transforms. A subclip follows its
/// clip unless it has its own.
pub const SOURCE_TRANSFORM: &str = "editbrain.source_transform";

/// A clip's gain, a linear factor (absent: 1, 0 dB): its sound lifted or lowered
/// everywhere it is used, before its items' and tracks' levels. A subclip follows its
/// clip, its own (if any) on top.
pub const CLIP_GAIN: &str = "editbrain.clip_gain";
/// An item's or a track's color correction: a map of the controls that are not at
/// their default (engine::correction says which), and the look LUT by name.
pub const CORRECTION: &str = "editbrain.correction";
/// An item's Transform and compositing (where its picture goes, its opacity, blend mode
/// and alpha): a map of the settings not at their default (engine::compositing says which).
pub const COMPOSITE: &str = "editbrain.composite";
/// How many subclips deep a subclip may be made of subclips.
const DEPTH: usize = 8;

/// One of a clip's tracks: which file and channel it plays, and where the clip's time
/// 0 falls in that file (`offset` later for sound recorded starting earlier). A sound
/// track's `role` is the speaker its channel was meant for, by FFmpeg's channel names
/// (FL, FR, FC, LFE, SL...), which pans it by default; `label` is what a recorder
/// called it ("Boom").
#[derive(Clone, Debug, Default, PartialEq, Serialize, Deserialize)]
pub struct ClipTrack {
    pub name: String,
    pub media: String,
    #[serde(default)]
    pub channel: u32,
    #[serde(default)]
    pub offset: Flicks,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub role: Option<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub label: Option<String>,
}

/// A clip's tracks as a property value.
pub fn tracks_value(tracks: &[ClipTrack]) -> Value {
    serde_json::from_value(serde_json::to_value(tracks).expect("tracks serialize")).expect("tracks are a value")
}

impl Project {
    /// Whether `clip` is a title clip (a subclip of one is too).
    pub fn is_title(&self, clip: Id) -> bool {
        self.clip_tracks(clip).is_ok_and(|ts| ts.iter().any(|t| t.media == TITLE_MEDIA))
    }

    /// Whether `clip` is an adjustment layer's (a subclip of one is too).
    pub fn is_adjustment(&self, clip: Id) -> bool {
        self.clip_tracks(clip).is_ok_and(|ts| ts.iter().any(|t| t.media == ADJUST_MEDIA))
    }

    /// Whether `clip` is made by the engine, not read from files: a title, bars and tone,
    /// a leader, silence (a subclip of one is too). Its length and rate are its own.
    pub fn is_generated(&self, clip: Id) -> bool {
        self.clip_tracks(clip).is_ok_and(|ts| !ts.is_empty() && ts.iter().all(|t| is_generated_media(&t.media)))
    }

    /// The level and pan a cut of `clip`'s sound track `track` ("A1") starts with, as
    /// item properties (editbrain.gain, editbrain.pan): the clip's own source levels,
    /// else (a subclip) those of the clip it plays.
    pub fn source_levels(&self, clip: Id, track: &str) -> Vec<(String, Value)> {
        let mut at = clip;
        for _ in 0..=DEPTH {
            let Ok(o) = self.object(at) else { break };
            if let Some(Value::Map(m)) = o.props.get(SOURCE_LEVELS)
                && let Some(Value::Map(t)) = m.get(track)
            {
                let mut out = Vec::new();
                for (key, prop) in [("gain", "editbrain.gain"), ("pan", "editbrain.pan")] {
                    if let Some(v @ (Value::Float(_) | Value::Int(_))) = t.get(key) {
                        out.push((prop.to_string(), v.clone()));
                    }
                }
                // A track that doesn't play by default (SetClipAudio): its cuts start off.
                if let Some(Value::Bool(true)) = t.get("off") {
                    out.push((OFF.to_string(), Value::Bool(true)));
                }
                return out;
            }
            match self.subclip(at) {
                Ok(Some((of, _, _))) => at = of,
                _ => break,
            }
        }
        Vec::new()
    }

    /// The keyframes a cut of `clip` onto a track of `kind` starts with: the clip's own
    /// (`keys::KEYS` on the clip, in its own time, set in the source view), sound's level
    /// and pan for a sound track, the rest for a picture track; None if it has none. Taken
    /// when the cut is made and never again: changing a clip's keys changes no cut already
    /// made (forward only).
    pub fn clip_keys(&self, clip: Id, kind: crate::TrackKind) -> Option<Value> {
        let o = self.object(clip).ok()?;
        let sound = |n: &str| n == "level" || n == "pan";
        let keys: crate::keys::Keys = crate::keys::of(&o.props).into_iter().filter(|(n, _)| sound(n) == (kind == crate::TrackKind::Audio)).collect();
        crate::keys::to_value(&keys)
    }

    /// A clip's tracks (a subclip's: those of the clip it plays, from its in point).
    pub fn clip_tracks(&self, clip: Id) -> Result<Vec<ClipTrack>> {
        self.clip_tracks_within(clip, 0)
    }

    fn clip_tracks_within(&self, clip: Id, depth: usize) -> Result<Vec<ClipTrack>> {
        let o = self.object(clip)?;
        if o.kind != CLIP {
            return Err(Error::WrongKind(clip, "clip"));
        }
        if let Some((of, start, _)) = self.subclip(clip)? {
            if depth >= DEPTH {
                return Err(Error::Invalid(format!("clip {clip} is a subclip of a subclip more than {DEPTH} deep")));
            }
            let mut tracks = self.clip_tracks_within(of, depth + 1)?;
            for t in &mut tracks {
                t.offset += start;
            }
            return Ok(tracks);
        }
        match o.props.get(TRACKS) {
            None => Ok(Vec::new()),
            Some(v) => serde_json::to_value(v)
                .and_then(serde_json::from_value)
                .map_err(|e| Error::Invalid(format!("clip {clip}'s {TRACKS} is not a list of tracks: {e}"))),
        }
    }

    /// A subclip's (clip it plays, in, dur), or None for a clip that is not one.
    pub fn subclip(&self, clip: Id) -> Result<Option<(Id, Flicks, Flicks)>> {
        let o = self.object(clip)?;
        let Some(of) = o.props.get(SUBCLIP_OF) else { return Ok(None) };
        let bad = || Error::Invalid(format!("subclip {clip} needs {SUBCLIP_OF} (a clip id) and {RANGE} ([in, dur], flicks)"));
        let of = match of {
            Value::Int(i) if *i > 0 => *i as Id,
            _ => return Err(bad()),
        };
        match o.props.get(RANGE) {
            Some(Value::List(r)) => match r.as_slice() {
                [Value::Int(start), Value::Int(dur)] if *start >= 0 && *dur > 0 => Ok(Some((of, *start, *dur))),
                _ => Err(bad()),
            },
            _ => Err(bad()),
        }
    }

    /// How long a clip may play at most: a subclip's range, else no limit.
    pub fn clip_limit(&self, clip: Id) -> Result<Option<Flicks>> {
        Ok(self.subclip(clip)?.map(|(_, _, dur)| dur))
    }

    /// What a source plays: (media key, channel, where its time 0 is in the file).
    /// None for a nested sequence; an error for a clip track that is not there.
    pub fn resolve(&self, source: &Source) -> Result<Option<(String, u32, Flicks)>> {
        Ok(match source {
            Source::Media { media, channel } => Some((media.clone(), *channel, 0)),
            Source::Sequence { .. } | Source::Caption { .. } => None,
            Source::Clip { clip, track } => {
                let t = self.clip_tracks(*clip)?.into_iter().find(|t| t.name == *track);
                let t = t.ok_or_else(|| Error::Invalid(format!("clip {clip} has no track {track}")))?;
                Some((t.media, t.channel, t.offset))
            }
        })
    }
}
