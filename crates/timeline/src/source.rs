//! Editing from a source: a range of a clip's tracks into a sequence's tracks through a
//! patch, as one edit of literal inserts or overwrites, one per patched track.
//!
//! Source tracks are named as on a clip: `V1` its picture, `A1`, `A2`... its sound
//! channels. With no patch given, each source track goes where it went last time in
//! this sequence, else to the same-numbered timeline track of its kind (A2 to the
//! track numbered A2, whatever it is called). The patch used is kept on the sequence
//! as `editbrain.patch`, with the edit, so undo takes it back too.
//!
//! A source track with nowhere to go (no patch, none last time, and no same-numbered
//! track) is handled as the project's `editbrain.unpatched` says (or the edit's own
//! `unpatched`): "leave_out" (the default) leaves it out of the edit, listed in its
//! result as left out, so it is never dropped silently; "add" adds timeline tracks of
//! its kind numbered up to its number, as part of the edit; "ask" and "refuse" refuse the edit,
//! naming the tracks, for an interface to ask and make it again with the answer. An
//! edit with every source track left out is refused.
//!
//! The items one source edit places on more than one track are linked: each carries
//! the same `editbrain.link` property (an id of its own), which their pieces
//! keep through splits. Nothing in the timeline acts on it; sync models and checks
//! use it to tell when linked picture and sound have come apart.
//!
//! Audio is coarse or fine. Every item lands on whole frames, picture and sound from
//! the same frame-aligned source time, so the sound fills its frame-based space. Coarse
//! puts the sound in on that frame; fine puts it in on the exact sample asked for, and
//! the sub-frame difference is the audio item's slip, kept on that timeline item only.
//! The default is the project's `editbrain.audio_precision` ("coarse" or "fine"),
//! coarse when unset.

use std::collections::BTreeMap;

use serde::{Deserialize, Serialize};

use crate::change::Change;
use crate::edit::{Applied, Place};
use crate::model::{Id, Project, Source, TrackKind};
use crate::time::{FLICKS_PER_SAMPLE, Flicks};
use crate::value::{Props, Value};
use crate::{Error, Result};

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "lowercase")]
pub enum Precision {
    Coarse,
    Fine,
}

/// What happens to a source track with nowhere to go.
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum Unpatched {
    #[default]
    LeaveOut,
    /// Timeline tracks of its kind are added, numbered up to its number.
    Add,
    /// The edit is refused, for the interface to ask.
    Ask,
    Refuse,
}

impl Unpatched {
    fn parse(s: &str) -> Option<Unpatched> {
        serde_json::from_value(serde_json::Value::String(s.into())).ok()
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "lowercase")]
pub enum Kind {
    Insert,
    Overwrite,
}

/// An edit from a source clip into a sequence.
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct SourceEdit {
    pub kind: Kind,
    pub sequence: Id,
    /// A media file, by its key, or (when `clip` is set) ignored.
    #[serde(default)]
    pub media: String,
    /// A clip: its tracks name the files, and the new items refer to the clip, so
    /// relinking it moves them.
    #[serde(default)]
    pub clip: Option<Id>,
    /// Source tracks to edit in: "V1", "A1", "A2"...
    pub tracks: Vec<String>,
    /// Source in point. The picture goes in on the frame it falls in; the sound too, or
    /// on this exact sample when fine.
    pub source_in: Flicks,
    /// Length, whole frames.
    pub dur: Flicks,
    /// Timeline time, on a frame.
    pub at: Flicks,
    /// Source track name to timeline track id, for some or all of `tracks`; the rest
    /// are patched by default. 0 patches one to nothing: it goes nowhere.
    #[serde(default)]
    pub patch: BTreeMap<String, Id>,
    #[serde(default)]
    pub precision: Option<Precision>,
    /// Properties every new item starts with.
    #[serde(default)]
    pub props: Props,
    /// Properties the new items on sound tracks start with, over `props` (a multicam's
    /// sound cut in from another angle than its picture).
    #[serde(default, skip_serializing_if = "Props::is_empty")]
    pub sound_props: Props,
    /// For a source track with nowhere to go, over the project's `editbrain.unpatched`.
    #[serde(default)]
    pub unpatched: Option<Unpatched>,
    /// The picture's own frame grid when its rate is not the sequence's: a frame and
    /// the media time at source time 0, in flicks. The picture then goes in on the
    /// frame of its own it falls in. Filled in by the engine, which knows the media.
    #[serde(default)]
    pub picture_grid: Option<(Flicks, Flicks)>,
    /// A sequence to cut from instead of a clip or file: its pieces inside the range
    /// (`source_in` for `dur`, in its own time) come in as items of their own, trimmed
    /// at the range's edges, each keeping its levels, effects and origin; `tracks` name
    /// its tracks ("V1", "A2" ...). Transitions come with them where both sides do, or
    /// an edge's where it is not trimmed. Never nested: there is nothing to step into.
    #[serde(default)]
    pub from_sequence: Option<Id>,
}

/// What a source edit made: per source track, the timeline track and the new item.
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct Placed {
    pub source_track: String,
    pub track: Id,
    pub item: Id,
}

/// A source track the edit did not use, and why.
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct LeftOut {
    pub source_track: String,
    pub reason: String,
}

/// Everything a source edit did.
#[derive(Clone, Debug, Default, PartialEq, Serialize, Deserialize)]
pub struct SourceResult {
    pub placed: Vec<Placed>,
    pub left_out: Vec<LeftOut>,
}

/// Where each source track goes, and the ones with nowhere to go.
pub type Patch = (BTreeMap<String, Id>, Vec<LeftOut>);

/// Where each source track would go, as an interface shows it before an edit.
#[derive(Clone, Debug, Default, PartialEq, Serialize, Deserialize)]
pub struct PatchPlan {
    /// Source track to timeline track.
    pub placed: BTreeMap<String, Id>,
    /// Those with nowhere to go, left out (or, asked or refused, the edit refused).
    pub left_out: Vec<LeftOut>,
    /// Those with nowhere to go for which the edit would add tracks.
    pub added: Vec<String>,
    /// What happens to those with nowhere to go.
    pub unpatched: Unpatched,
}

fn invalid<T>(msg: String) -> Result<T> {
    Err(Error::Invalid(msg))
}

/// (kind, channel) of a source track name.
fn parse_track(name: &str) -> Result<(TrackKind, u32)> {
    let (kind, n) = match name.split_at_checked(1) {
        Some(("V", n)) => (TrackKind::Video, n),
        Some(("A", n)) => (TrackKind::Audio, n),
        _ => return invalid(format!("source track {name:?} is not V1, A1, A2...")),
    };
    match n.parse::<u32>() {
        Ok(n) if n >= 1 => Ok((kind, n - 1)),
        _ => invalid(format!("source track {name:?} is not V1, A1, A2...")),
    }
}

impl Project {
    /// The project's default audio precision.
    pub fn audio_precision(&self) -> Precision {
        match self.props.get("editbrain.audio_precision") {
            Some(Value::Text(t)) if t == "fine" => Precision::Fine,
            _ => Precision::Coarse,
        }
    }

    /// What happens to a source track with nowhere to go, by the project's
    /// `editbrain.unpatched` (left out when unset).
    pub fn unpatched(&self) -> Unpatched {
        match self.props.get("editbrain.unpatched") {
            Some(Value::Text(t)) => Unpatched::parse(t).unwrap_or_default(),
            _ => Unpatched::default(),
        }
    }

    /// Where each of `tracks` would go in `sequence` through `given`, and what happens
    /// to those with nowhere to go, without editing: for an interface to show the patch.
    pub fn plan_patch(&self, sequence: Id, tracks: &[String], given: &BTreeMap<String, Id>, unpatched: Option<Unpatched>) -> Result<PatchPlan> {
        let unpatched = unpatched.unwrap_or_else(|| self.unpatched());
        let (placed, left_out) = self.resolve_patch(sequence, tracks, given, Unpatched::LeaveOut, true)?;
        let (added, left_out) = if unpatched == Unpatched::Add {
            let (none, add): (Vec<_>, Vec<_>) = left_out.into_iter().partition(|l| given.get(&l.source_track) == Some(&0));
            (add.into_iter().map(|l| l.source_track).collect(), none)
        } else {
            (Vec::new(), left_out)
        };
        Ok(PatchPlan { placed, left_out, added, unpatched })
    }

    /// Where each of `tracks` would go in `sequence`: the patch given, else the last
    /// one used there (if its track is still there), else the same-numbered track of its
    /// kind. One with none of those
    /// is left out, or refused if `unpatched` says so (for "add", left out here: the
    /// edit adds its tracks and looks again). With `empty_ok`, none going anywhere is
    /// not refused.
    pub fn resolve_patch(&self, sequence: Id, tracks: &[String], given: &BTreeMap<String, Id>, unpatched: Unpatched, empty_ok: bool) -> Result<Patch> {
        let seq = self.sequence(sequence)?;
        let last = match seq.props.get("editbrain.patch") {
            Some(Value::Map(m)) => m.clone(),
            _ => BTreeMap::new(),
        };
        let mut out = BTreeMap::new();
        let mut left_out = Vec::new();
        for name in tracks {
            let (kind, n) = parse_track(name)?;
            if given.get(name) == Some(&0) {
                // Patched to nothing: left out, as asked, whatever the setting.
                left_out.push(LeftOut { source_track: name.clone(), reason: format!("{name} is patched to no timeline track") });
                continue;
            }
            // The last patch used, unless its track has gone since (or is now another kind).
            let remembered = match last.get(name) {
                Some(Value::Int(id)) => Some(*id as Id).filter(|id| seq.tracks.iter().any(|t| t.id == *id && t.kind == kind)),
                _ => None,
            };
            let track = match given.get(name).copied().or(remembered) {
                Some(id) => id,
                None => match seq.tracks.iter().find(|t| t.kind == kind && t.number == n + 1) {
                    Some(t) => t.id,
                    None => {
                        let reason = format!("{name} has no timeline track to go to: it is not patched and the sequence has no {name} of its own");
                        if matches!(unpatched, Unpatched::Ask | Unpatched::Refuse) {
                            return invalid(reason);
                        }
                        left_out.push(LeftOut { source_track: name.clone(), reason });
                        continue;
                    }
                },
            };
            let t = seq.tracks.iter().find(|t| t.id == track);
            match t {
                Some(t) if t.kind == kind => {}
                Some(_) => return invalid(format!("{name} is patched to track {track}, which is not {}", if kind == TrackKind::Video { "video" } else { "audio" })),
                None => return invalid(format!("{name} is patched to track {track}, which is not in sequence {sequence}")),
            }
            if let Some((other, _)) = out.iter().find(|(_, t)| **t == track) {
                return invalid(format!("{other} and {name} are both patched to track {track}"));
            }
            out.insert(name.clone(), track);
        }
        if out.is_empty() && !empty_ok {
            return invalid(format!("none of {} has a timeline track to go to", tracks.join(", ")));
        }
        Ok((out, left_out))
    }

    /// Edit a range of a source into a sequence through a patch: one insert or
    /// overwrite per source track, as one edit.
    pub fn edit_source(&mut self, e: &SourceEdit) -> Result<(SourceResult, Applied)> {
        if e.tracks.is_empty() {
            return invalid("a source edit needs at least one source track".into());
        }
        let frame = self.sequence(e.sequence)?.frame();
        if e.dur <= 0 || e.dur % frame != 0 || e.at % frame != 0 {
            return invalid("a source edit's length and destination must be whole frames".into());
        }
        let unpatched = e.unpatched.unwrap_or_else(|| self.unpatched());
        let mut changes = Vec::new();
        let mut undo = Vec::new();
        let (mut patch, mut left_out) = self.resolve_patch(e.sequence, &e.tracks, &e.patch, unpatched, unpatched == Unpatched::Add)?;
        if unpatched == Unpatched::Add && !left_out.is_empty() {
            // Tracks of each kind numbered up to the highest left out, then patched again.
            for l in left_out.iter().filter(|l| e.patch.get(&l.source_track) != Some(&0)) {
                let (kind, n) = parse_track(&l.source_track)?;
                for k in 1..=n + 1 {
                    if !self.sequence(e.sequence)?.tracks.iter().any(|t| t.kind == kind && t.number == k) {
                        let (_, a) = self.add_track_numbered(e.sequence, kind, "", k, false)?;
                        changes.extend(a.changes);
                        undo.splice(0..0, a.undo);
                    }
                }
            }
            match self.resolve_patch(e.sequence, &e.tracks, &e.patch, Unpatched::Refuse, false) {
                Ok(p) => (patch, left_out) = p,
                Err(err) => {
                    for c in undo {
                        self.apply(c).expect("an undo always applies");
                    }
                    return Err(err);
                }
            }
        }
        let precision = e.precision.unwrap_or_else(|| self.audio_precision());
        let base = e.source_in.div_euclid(frame) * frame;
        let fine = (e.source_in - base) / FLICKS_PER_SAMPLE;
        let mut placed = Vec::new();
        let link = (patch.len() > 1).then(|| Value::Int(self.alloc() as i64));
        if let Some(from) = e.from_sequence {
            let (from_rate, to_rate) = (self.sequence(from)?.rate, self.sequence(e.sequence)?.rate);
            if from_rate != to_rate {
                return invalid("cutting from a sequence of another frame rate is not built yet".into());
            }
            if from == e.sequence {
                return invalid("a sequence can't be cut into itself from the source monitor".into());
            }
            if e.source_in % frame != 0 {
                return invalid("a cut from a sequence starts on a frame".into());
            }
        }
        let mut run = |p: &mut Project| -> Result<()> {
            if let Some(from) = e.from_sequence {
                let mut ids: BTreeMap<Id, Id> = BTreeMap::new();
                let mut links: BTreeMap<String, Value> = BTreeMap::new();
                let mut later: Vec<(Id, crate::model::Item, bool, bool)> = Vec::new(); // new id, the piece, head kept, tail kept
                let (lo, hi) = (e.source_in, e.source_in + e.dur);
                for name in e.tracks.iter().filter(|n| patch.contains_key(*n)) {
                    let (kind, channel) = parse_track(name)?;
                    let number = channel + 1; // A1 is channel 0
                    let track = patch[name];
                    let src = p.sequence(from)?.tracks.iter().find(|t| t.kind == kind && t.number == number).cloned();
                    let Some(src) = src else {
                        return invalid(format!("sequence {from} has no track {name}"));
                    };
                    let a = match e.kind {
                        Kind::Insert => p.insert_filler(track, e.at, e.dur)?,
                        Kind::Overwrite => p.lift(track, e.at, e.at + e.dur)?,
                    };
                    changes.extend(a.changes);
                    undo.splice(0..0, a.undo);
                    let mut first = None;
                    for it in src.items.iter().filter(|it| it.start < hi && it.end() > lo) {
                        let (a0, b0) = (it.start.max(lo), it.end().min(hi));
                        let mut props = it.props.clone();
                        props.remove(crate::transition::TRANSITION);
                        props.remove(crate::transition::TRANSITION_OUT);
                        props.insert(crate::version::ORIGIN.into(), Value::Int(crate::version::origin(it) as i64));
                        if let Some(v) = it.props.get("editbrain.link") {
                            let key = serde_json::to_string(v).unwrap_or_default();
                            let fresh = match links.get(&key) {
                                Some(f) => f.clone(),
                                None => {
                                    let f = Value::Int(p.alloc() as i64);
                                    links.insert(key, f.clone());
                                    f
                                }
                            };
                            props.insert("editbrain.link".into(), fresh);
                        }
                        let what = Place { source: it.source.clone(), source_in: it.source_at(a0), dur: b0 - a0, slip: it.slip, props };
                        let (item, a) = p.overwrite(track, e.at + (a0 - lo), what)?;
                        changes.extend(a.changes);
                        undo.splice(0..0, a.undo);
                        ids.insert(it.id, item);
                        later.push((item, it.clone(), a0 == it.start, b0 == it.end()));
                        first.get_or_insert(item);
                    }
                    if let Some(item) = first {
                        placed.push(Placed { source_track: name.clone(), track, item });
                    }
                }
                // Transitions: at a cut both of whose sides came, or at an untrimmed edge.
                let mut sets = Vec::new();
                for (item, it, head, tail) in &later {
                    if let Some(spec) = it.props.get(crate::transition::TRANSITION).and_then(crate::transition::Spec::from_value) {
                        let from = if spec.from == 0 { head.then_some(0) } else { ids.get(&spec.from).copied().filter(|_| *head) };
                        if let Some(from) = from {
                            sets.push(Change::SetProp { target: *item, key: crate::transition::TRANSITION.into(), value: Some(crate::transition::Spec { from, ..spec }.to_value()) });
                        }
                    }
                    if *tail && let Some(v) = it.props.get(crate::transition::TRANSITION_OUT) {
                        sets.push(Change::SetProp { target: *item, key: crate::transition::TRANSITION_OUT.into(), value: Some(v.clone()) });
                    }
                }
                let a = p.apply_changes(&sets)?;
                changes.extend(a.changes);
                undo.splice(0..0, a.undo);
            }
            for name in e.tracks.iter().filter(|n| e.from_sequence.is_none() && patch.contains_key(*n)) {
                let (kind, channel) = parse_track(name)?;
                let track = patch[name];
                let source = match e.clip {
                    Some(clip) => {
                        if !p.track_names(clip)?.iter().any(|t| t == name) {
                            return invalid(format!("clip {clip} has no track {name}"));
                        }
                        Source::Clip { clip, track: name.clone() }
                    }
                    None => Source::Media { media: e.media.clone(), channel },
                };
                let source_in = match e.picture_grid {
                    Some((f, offset)) if kind == TrackKind::Video && f > 0 => (e.source_in + offset).div_euclid(f) * f - offset,
                    _ => base,
                };
                let what = Place {
                    source,
                    source_in,
                    dur: e.dur,
                    slip: if kind == TrackKind::Audio && precision == Precision::Fine { fine } else { 0 },
                    props: {
                        let mut props = e.props.clone();
                        if kind == TrackKind::Audio {
                            props.extend(e.sound_props.clone());
                        }
                        if let (Some(clip), TrackKind::Audio) = (e.clip, kind) {
                            for (k, v) in p.source_levels(clip, name) {
                                props.entry(k).or_insert(v); // the edit's own props first
                            }
                        }
                        // The clip's own keyframes, copied into the cut as it is made.
                        if let Some(keys) = e.clip.and_then(|clip| p.clip_keys(clip, kind)) {
                            props.entry(crate::keys::KEYS.into()).or_insert(keys);
                        }
                        if let Some(l) = &link {
                            props.insert("editbrain.link".into(), l.clone());
                        }
                        props
                    },
                };
                let (item, a) = match e.kind {
                    Kind::Insert => p.insert(track, e.at, what)?,
                    Kind::Overwrite => p.overwrite(track, e.at, what)?,
                };
                changes.extend(a.changes);
                undo.splice(0..0, a.undo);
                placed.push(Placed { source_track: name.clone(), track, item });
            }
            // Remember the patch for the next edit into this sequence.
            let mut kept = match self_patch(p, e.sequence)? {
                Some(m) => m,
                None => BTreeMap::new(),
            };
            for (k, v) in &patch {
                kept.insert(k.clone(), Value::Int(*v as i64));
            }
            let a = p.apply_changes(&[Change::SetProp { target: e.sequence, key: "editbrain.patch".into(), value: Some(Value::Map(kept)) }])?;
            changes.extend(a.changes);
            undo.splice(0..0, a.undo);
            Ok(())
        };
        let r = run(self);
        if let Err(err) = r {
            // Undo the tracks already edited: all or nothing.
            for c in undo {
                self.apply(c).expect("an undo always applies");
            }
            return Err(err);
        }
        Ok((SourceResult { placed, left_out }, Applied { changes, undo }))
    }
}

fn self_patch(p: &Project, sequence: Id) -> Result<Option<BTreeMap<String, Value>>> {
    Ok(match p.sequence(sequence)?.props.get("editbrain.patch") {
        Some(Value::Map(m)) => Some(m.clone()),
        _ => None,
    })
}
