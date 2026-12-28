//! Editing by the marks and the selectors (docs/engine.md): Splice-in, Overwrite and Fit
//! to fill from the source to the record monitor (EditByMarks), Lift and Extract of the
//! record marks' range (RemoveByMarks), clips cut in one after another (Storyboard), the
//! first clip into an empty sequence of another format (MatchSequence), a new sequence
//! with its tracks in a bin (NewSequence), a transition on the cut nearest a time with
//! the defaults (TransitionAtCut), a speed keyframe (AddSpeedKey) and a freeze frame
//! (FreezeFrame).
//!
//! The rules are here: which three marks place an edit, which source tracks go to which
//! record tracks through the patch, the selectors and the locks, and what the defaults
//! mean. A question an interface would put to the person is answered by the command's
//! own choice, else by the preference; where that says "ask" and no choice came, the
//! command changes nothing and its reply's result_json says what to ask ("ask").

use text::{tx, tx_later, txn};
use std::collections::{BTreeMap, BTreeSet};

use anyhow::{Result, anyhow, bail, ensure};
use serde_json::{Value, json};
use timeline::TrackKind;
use timeline::time::FLICKS_PER_SECOND;

use super::{Controller, v1};

/// View values on a sequence: its tracks whose selectors are off, its patch ({source
/// track: record track id, 0 for none}) and the source tracks turned off.
pub const TRACKS_OFF: &str = "timeline.tracks_off";
pub const PATCH: &str = "timeline.patch";
pub const SOURCE_OFF: &str = "timeline.source_off";
/// Preferences: a source track with nowhere to go ("leave_out", "add" or "ask"); the
/// first clip into an empty sequence of another format ("ask", "match" or "keep"); an
/// edit with no out marked ("refuse" or "playhead"); a freeze's length in seconds and
/// how it is cut in; the transition defaults.
pub const UNPATCHED: &str = "shell.unpatched";
pub const MATCH_FIRST: &str = "shell.match_first_clip";
pub const UNMARKED: &str = "shell.unmarked_edit";
pub const FREEZE_HOLD: &str = "speed.freeze_hold";
pub const FREEZE_HOW: &str = "speed.freeze_how";
pub const TRANSITION_DEFAULTS: &str = "transitions.defaults";

/// `d` as whole frames of `rf` flicks, to the nearest (a half to the even one).
pub fn whole_frames(d: i64, rf: i64) -> i64 {
    let (q, r) = (d.div_euclid(rf), d.rem_euclid(rf));
    let up = match (2 * r).cmp(&rf) {
        std::cmp::Ordering::Less => false,
        std::cmp::Ordering::Greater => true,
        std::cmp::Ordering::Equal => q % 2 != 0,
    };
    (q + i64::from(up)) * rf
}

/// Where a three-point edit goes, by Avid's rules, from the marks set (flicks) and the
/// two playheads: (source in, length, record in), the length in whole frames of the
/// sequence (`rf` flicks a frame). The length is the record in to out when both are set
/// (with all four marks, the source out is not used), else the source in to out. A
/// source in not set is backtimed from the source out when the record marks give the
/// length, else it is the source playhead; a record in not set is backtimed from the
/// record out, else it is the record playhead. With no out at all, `src_end` (the
/// source's end, given when edits with no out run to it) is the source out, else it is
/// refused.
#[allow(clippy::too_many_arguments)]
pub fn three_point(si: Option<i64>, so: Option<i64>, ri: Option<i64>, ro: Option<i64>, src_at: i64, rec_at: i64, rf: i64, src_end: Option<i64>) -> Result<(i64, i64, i64)> {
    let so = match (so, src_end) {
        (None, Some(end)) if ri.is_none() || ro.is_none() => Some(end),
        _ => so,
    };
    let (si, dur) = match (ri, ro, so) {
        (Some(ri), Some(ro), _) => {
            let dur = ro - ri;
            (si.unwrap_or_else(|| so.map_or(src_at, |so| so - dur)), dur)
        }
        (_, _, Some(so)) => {
            let si = si.unwrap_or(src_at);
            (si, whole_frames(so - si, rf))
        }
        _ => bail!(tx!("mark an out: on the source, or on the record with an in")),
    };
    ensure!(dur > 0, tx!("the out is before the in"));
    ensure!(si >= 0, tx!("backtimed to before the start of the clip"));
    let ri = ri.unwrap_or_else(|| ro.map_or(rec_at.div_euclid(rf) * rf, |ro| ro - dur));
    ensure!(ri >= 0, tx!("backtimed to before the start of the sequence"));
    Ok((si, dur, ri))
}

/// Where a sync point overwrite goes: the source playhead's frame lands on the record
/// playhead's, and that alone places the source. Each end of what is replaced is the
/// record mark there, else the source mark there carried across by the sync, else the
/// record edit on that side of the playhead (`edits`: the one at or before it, the one
/// after it), kept inside what the source has (`src_len` flicks of it). (source in,
/// length, record in, whether the source ran short of an end), the length in whole
/// frames of the sequence.
#[allow(clippy::too_many_arguments)]
pub fn sync_point(si: Option<i64>, so: Option<i64>, ri: Option<i64>, ro: Option<i64>, src_at: i64, rec_at: i64, rf: i64, edits: (Option<i64>, Option<i64>), src_len: i64) -> Result<(i64, i64, i64, bool)> {
    let rec_at = rec_at.div_euclid(rf) * rf;
    let off = rec_at - src_at; // a source time and this is its record time
    let start = ri.or(si.map(|s| s + off)).or(edits.0).ok_or_else(|| anyhow!(tx!("nothing says where it starts: mark an in, or park the record playhead on a clip")))?;
    let end = ro.or(so.map(|s| s + off)).or(edits.1).ok_or_else(|| anyhow!(tx!("nothing says where it ends: mark an out, or park the record playhead on a clip")))?;
    ensure!(end > start, tx!("the out is before the in"));
    let up = |t: i64| -(-t).div_euclid(rf) * rf;
    let (first, last) = (up(off.max(0)), (off + src_len).div_euclid(rf) * rf);
    let (from, to) = (whole_frames(start, rf).max(first), whole_frames(end, rf).min(last));
    ensure!(to > from, tx!("the source has nothing there: with its playhead on the record playhead it does not reach what is marked"));
    Ok((from - off, to - from, from, from > whole_frames(start, rf) || to < whole_frames(end, rf)))
}

/// A record track as placing sees it.
#[derive(Clone, Debug)]
pub struct RecTrack {
    pub id: u64,
    pub kind: TrackKind,
    /// Its selector is on.
    pub selected: bool,
    pub locked: bool,
}

/// What placing answers: the question to put, or where the edit goes.
#[derive(Clone, Debug, PartialEq)]
pub enum Placing {
    /// These source tracks have no record track, and nothing says what to do with them.
    Ask(Vec<String>),
    /// The source tracks cut in, the record track of each that has one, and whether
    /// tracks are added for the rest.
    Go { tracks: Vec<String>, patch: BTreeMap<String, u64>, add: bool },
}

fn kind_of(name: &str) -> TrackKind {
    if name.starts_with('V') { TrackKind::Video } else { TrackKind::Audio }
}

/// The patch with the first source track of a dropped-on record track's kind going onto
/// it, if that track is on and not locked (anything else patched there lets go).
pub fn patch_onto(mut patch: BTreeMap<String, u64>, names: &[String], rec: &[RecTrack], onto: u64) -> BTreeMap<String, u64> {
    let Some(t) = rec.iter().find(|t| t.id == onto && onto != 0 && t.selected && !t.locked) else { return patch };
    if let Some(first) = names.iter().find(|n| kind_of(n) == t.kind) {
        patch.retain(|_, v| *v != onto);
        patch.insert(first.clone(), onto);
    }
    patch
}

/// Which of `names` (the source tracks that are on) an edit puts in, through the patch as
/// planned (`placed`, and `left_out`: those with no record track): a source track goes in
/// if the record track it is patched to is selected and not locked. One patched to a
/// locked track goes to the next selected, unlocked track of its kind instead; `dropped`
/// (dragged onto the timeline), so does one patched to a track whose selector is off.
/// Those with nowhere to go get tracks added (`how` "add"), are left out ("leave_out"),
/// or are asked about ("ask").
pub fn place(names: &[String], patch: &BTreeMap<String, u64>, rec: &[RecTrack], dropped: bool, how: &str, placed: &BTreeMap<String, u64>, left_out: &[String]) -> Result<Placing> {
    let dest: Vec<&RecTrack> = rec.iter().filter(|t| t.selected && !t.locked).collect();
    let is_dest = |id: &u64| dest.iter().any(|t| t.id == *id);
    let locked = |id: &u64| rec.iter().any(|t| t.id == *id && t.locked);
    let mut placed = placed.clone();
    let mut taken: BTreeSet<u64> = names.iter().filter_map(|n| placed.get(n).copied()).filter(|id| is_dest(id)).collect();
    for n in names {
        let Some(to) = placed.get(n).copied() else { continue };
        if is_dest(&to) || patch.get(n) == Some(&0) || !(locked(&to) || dropped) {
            continue;
        }
        match dest.iter().find(|t| t.kind == kind_of(n) && !taken.contains(&t.id)) {
            Some(free) => {
                placed.insert(n.clone(), free.id);
                taken.insert(free.id);
            }
            None => {
                placed.remove(n);
            }
        }
    }
    let nowhere: Vec<String> = left_out.iter().filter(|n| patch.get(*n) != Some(&0)).cloned().collect();
    if !nowhere.is_empty() && how == "ask" {
        return Ok(Placing::Ask(nowhere));
    }
    let add = how == "add";
    let tracks: Vec<String> = names.iter().filter(|n| placed.get(*n).is_some_and(is_dest) || (add && nowhere.contains(n))).cloned().collect();
    ensure!(!tracks.is_empty(), tx!("no source track is on and patched to a record track that is on and not locked"));
    let patch = tracks.iter().filter_map(|n| placed.get(n).map(|t| (n.clone(), *t))).collect();
    Ok(Placing::Go { tracks, patch, add })
}

/// A rate as said: 23.976, 25, 29.97.
pub fn fps(rate: (i64, i64)) -> String {
    let s = format!("{:.3}", rate.0 as f64 / rate.1 as f64);
    s.trim_end_matches('0').trim_end_matches('.').to_string()
}

/// A format as said: "1920×1080 at 25".
pub fn describe(size: Option<(u32, u32)>, rate: (i64, i64)) -> String {
    match size {
        Some((w, h)) => format!("{w}×{h} at {}", fps(rate)),
        None => format!("no size of its own, at {}", fps(rate)),
    }
}

fn same_rate(a: (i64, i64), b: (i64, i64)) -> bool {
    a.0 as i128 * b.1 as i128 == b.0 as i128 * a.1 as i128
}

/// Where a track takes a transition, from its items as (start, length) in order: its
/// cuts, and each item's start or end with nothing against it.
pub fn edits_of(items: &[(i64, i64)]) -> BTreeSet<i64> {
    let starts: BTreeSet<i64> = items.iter().map(|i| i.0).collect();
    let ends: BTreeSet<i64> = items.iter().map(|i| i.0 + i.1).collect();
    starts.union(&ends).copied().collect()
}

/// The edit nearest `here` (the earlier of two as near).
pub fn nearest(edits: &BTreeSet<i64>, here: i64) -> Option<i64> {
    edits.iter().copied().min_by_key(|c| ((c - here).abs(), *c))
}

/// The transition kinds, with their names as said.
pub const TRANSITION_KINDS: [(&str, &str); 7] = [
    ("dissolve", tx_later!("Dissolve")),
    ("dip_black", tx_later!("Dip to black")),
    ("dip_white", tx_later!("Dip to white")),
    ("wipe_left", tx_later!("Wipe left")),
    ("wipe_right", tx_later!("Wipe right")),
    ("wipe_up", tx_later!("Wipe up")),
    ("wipe_down", tx_later!("Wipe down")),
];

/// What Quick Transition puts on a cut: the preference "transitions.defaults" over a
/// dissolve centered on the cut, 1 s on picture, 6 frames on sound, equal power.
#[derive(Clone, Debug, PartialEq)]
pub struct TransitionDefaults {
    pub kind: String,
    pub align: String,
    /// {"seconds": n} or {"frames": n}.
    pub picture: Value,
    pub sound: Value,
    pub curve: String,
}

impl TransitionDefaults {
    pub fn of(kept: Option<&Value>) -> TransitionDefaults {
        let text = |k: &str, among: &[&str], or: &str| match kept.and_then(|v| v.get(k)).and_then(|v| v.as_str()) {
            Some(t) if among.contains(&t) => t.to_string(),
            _ => or.to_string(),
        };
        let length = |k: &str, or: Value| kept.and_then(|v| v.get(k)).filter(|v| v.is_object()).cloned().unwrap_or(or);
        let kinds: Vec<&str> = TRANSITION_KINDS.iter().map(|k| k.0).collect();
        TransitionDefaults {
            kind: text("kind", &kinds, "dissolve"),
            align: text("align", &["centre", "start", "end"], "centre"),
            picture: length("picture", json!({"seconds": 1})),
            sound: length("sound", json!({"frames": 6})),
            curve: text("curve", &["equal_power", "linear"], "equal_power"),
        }
    }

    pub fn json(&self, rate: (i64, i64)) -> Value {
        json!({"kind": self.kind, "align": self.align, "picture": self.picture, "sound": self.sound, "curve": self.curve,
               "picture_frames": length_frames(&self.picture, rate), "sound_frames": length_frames(&self.sound, rate)})
    }
}

/// A length ({"seconds"} or {"frames"}) in frames of `rate`, at least 1.
pub fn length_frames(length: &Value, rate: (i64, i64)) -> i64 {
    if let Some(f) = length.get("frames") {
        return f.as_f64().map_or(1, |f| f as i64).max(1);
    }
    let seconds = length.get("seconds").and_then(|s| s.as_f64()).unwrap_or(1.0);
    ((seconds * rate.0 as f64 / rate.1 as f64).round_ties_even() as i64).max(1)
}

/// The first name of `base`, `base 2`, `base 3`… that is not among `taken`.
pub fn untitled(base: &str, taken: &BTreeSet<String>) -> String {
    if !taken.contains(base) {
        return base.to_string();
    }
    (2..).map(|n| format!("{base} {n}")).find(|n| !taken.contains(n)).expect("a number is free")
}

/// A monitor as an edit by the marks reads it.
#[derive(Clone, Copy, Debug, Default)]
pub(super) struct Monitor {
    pub(super) clip: u64,
    pub(super) sequence: u64,
    pub(super) frame: i64,
    pub(super) end: i64,
    /// Flicks a frame.
    pub(super) frame_flicks: i64,
}

/// What the first-clip rule decides.
pub(super) enum First {
    /// Nothing to match: no picture, the sequence has items, or the formats agree.
    Nothing,
    Ask { clip: String, sequence: String },
    Match { size: (u32, u32), rate: (i64, i64) },
}

/// A clip cut in by Storyboard: its range and where its tracks go.
struct Cut {
    clip: u64,
    tracks: Vec<String>,
    patch: BTreeMap<String, u64>,
    source_in: i64,
    dur: i64,
}

fn frame_of(rate: (i64, i64)) -> i64 {
    FLICKS_PER_SECOND * rate.1 / rate.0.max(1)
}

fn kind_name(kind: &str) -> Result<&'static str> {
    match kind {
        "insert" => Ok("insert"),
        "overwrite" => Ok("overwrite"),
        k => bail!(tx!("kind is \"insert\" or \"overwrite\", not {k:?}")),
    }
}

impl Controller {
    pub(super) fn sub(&mut self, kind: v1::command::Kind) -> Result<(u64, String)> {
        self.command(v1::Command { kind: Some(kind), ..Default::default() })
    }

    /// `f`'s edits as one undo step named `label` (inside a transaction or a preview
    /// already open: part of it).
    pub(super) fn one_step<T>(&mut self, label: &str, f: impl FnOnce(&mut Self) -> Result<T>) -> Result<T> {
        use v1::command::Kind as K;
        if self.editing.in_transaction() || self.editing.in_preview() {
            return f(self);
        }
        self.sub(K::Begin(v1::BeginTransaction { label: label.into(), preview: false }))?;
        match f(self) {
            Ok(v) => {
                self.sub(K::Commit(v1::CommitTransaction {}))?;
                Ok(v)
            }
            Err(e) => {
                let _ = self.sub(K::Abort(v1::AbortTransaction::default()));
                Err(e)
            }
        }
    }

    pub(super) fn monitor_of(&self, role: v1::MonitorRole) -> Monitor {
        let s = if self.active == role { self.session.as_ref() } else { self.parked.session.as_ref() };
        s.map_or(Monitor::default(), |s| Monitor {
            clip: s.clip.unwrap_or(0),
            sequence: s.sequence.unwrap_or(0),
            frame: s.transport.frame(),
            end: s.transport.end().unwrap_or(0),
            frame_flicks: frame_of((s.rate.num, s.rate.den)),
        })
    }

    /// A preference that is one of `among`, else `or`.
    pub(super) fn preference_choice(&self, key: &str, among: &[&str], or: &str) -> String {
        let kept = self.preferences.get(key).get(key).and_then(|v| serde_json::from_str::<String>(v).ok());
        kept.filter(|k| among.contains(&k.as_str())).unwrap_or_else(|| or.to_string())
    }

    pub(super) fn preference_json(&self, key: &str) -> Option<Value> {
        self.preferences.get(key).get(key).and_then(|v| serde_json::from_str(v).ok())
    }

    /// The record sequence a command names, else the record monitor's.
    pub(super) fn sequence_into(&mut self, named: u64) -> Result<u64> {
        let seq = if named != 0 { named } else { self.monitor_of(v1::MonitorRole::Record).sequence };
        ensure!(seq != 0, tx!("load a sequence in the record monitor"));
        self.editing.ensure_named(&seq.to_string(), false)?;
        self.editing.model()?.sequence(seq)?;
        Ok(seq)
    }

    /// The sequence the record monitor has (0: none).
    pub(super) fn record_monitor_sequence(&self) -> u64 {
        self.monitor_of(v1::MonitorRole::Record).sequence
    }

    /// The record playhead in `seq`, flicks: 0 when the record monitor has another.
    pub(super) fn record_playhead(&self, seq: u64) -> i64 {
        let m = self.monitor_of(v1::MonitorRole::Record);
        if m.sequence == seq { m.frame * m.frame_flicks } else { 0 }
    }

    /// The record monitor made active at `frame`, if it has `seq`.
    fn record_to(&mut self, seq: u64, frame: i64) -> Result<()> {
        use v1::command::Kind as K;
        if self.monitor_of(v1::MonitorRole::Record).sequence != seq {
            return Ok(());
        }
        self.sub(K::SetMonitor(v1::SetMonitor { monitor: v1::MonitorRole::Record as i32 }))?;
        self.sub(K::SeekFrame(v1::SeekFrame { frame }))?;
        Ok(())
    }

    fn sequence_rate(&self, seq: u64) -> Result<(i64, i64)> {
        Ok(self.editing.model()?.sequence(seq)?.rate)
    }

    /// A sequence's tracks as placing sees them.
    pub(super) fn record_tracks(&self, seq: u64) -> Result<Vec<RecTrack>> {
        let off: Vec<u64> = self.editing.view_value(seq, TRACKS_OFF).and_then(|v| serde_json::from_value(v).ok()).unwrap_or_default();
        let s = self.editing.model()?.sequence(seq)?;
        Ok(s.tracks
            .iter()
            .map(|t| RecTrack { id: t.id, kind: t.kind, selected: !off.contains(&t.id), locked: matches!(t.props.get("editbrain.locked"), Some(timeline::Value::Bool(true))) })
            .collect())
    }

    /// A sequence's tracks as a source edit names them, by number: "V1", "A2".
    fn sequence_track_names(&self, seq: u64) -> Result<Vec<String>> {
        Ok(self.editing.model()?.sequence(seq)?.tracks.iter().filter(|t| t.kind != TrackKind::Caption).map(|t| t.label()).collect())
    }

    /// What GetClips says of one clip.
    pub(super) fn clip_row(&mut self, clip: u64) -> Result<Value> {
        self.editing.ensure_named(&clip.to_string(), false)?;
        self.clips_info(&[clip])?.into_iter().next().ok_or_else(|| anyhow!(tx!("no clip {clip}")))
    }

    /// A clip's picture as a sequence would take it: its size made even, and its rate.
    fn clip_format(row: &Value) -> Option<((u32, u32), (i64, i64))> {
        if row.get("error").is_some() {
            return None;
        }
        let (w, h) = (row["width"].as_u64()? as u32, row["height"].as_u64()? as u32);
        if w == 0 {
            return None;
        }
        Some(((w + w % 2, h + h % 2), (row["rate"][0].as_i64()?, row["rate"][1].as_i64()?)))
    }

    /// Where an edit's source tracks go in `seq`: `names` (a clip's tracks, or a source
    /// sequence's) through the sequence's patch, its selectors and its locks.
    fn placing(&mut self, seq: u64, names: &[String], onto: u64, dropped: bool, how: &str) -> Result<Placing> {
        let rec = self.record_tracks(seq)?;
        let kept = self.editing.view_value(seq, PATCH);
        // One patched to a track since taken away goes where it would by default.
        let mut patch: BTreeMap<String, u64> = BTreeMap::new();
        for (k, v) in kept.as_ref().and_then(|v| v.as_object()).into_iter().flatten() {
            let Some(t) = v.as_u64().or_else(|| v.as_str().and_then(|s| s.parse().ok())) else { continue };
            if t == 0 || rec.iter().any(|r| r.id == t) {
                patch.insert(k.clone(), t);
            }
        }
        let off: Vec<String> = self.editing.view_value(seq, SOURCE_OFF).and_then(|v| serde_json::from_value(v).ok()).unwrap_or_default();
        let names: Vec<String> = names.iter().filter(|n| !off.contains(n)).cloned().collect();
        let patch = patch_onto(patch, &names, &rec, onto);
        let plan = self.editing.patch(v1::GetPatch { sequence: seq, tracks: names.clone(), patch_json: serde_json::to_string(&patch)?, unpatched: "leave_out".into() })?;
        let plan: timeline::PatchPlan = serde_json::from_str(&plan.json)?;
        let left: Vec<String> = plan.left_out.iter().map(|l| l.source_track.clone()).collect();
        place(&names, &patch, &rec, dropped, how, &plan.placed, &left)
    }

    /// What to do with source tracks that have no record track: as stated, else as the
    /// preference says.
    fn unpatched_choice(&self, stated: &str) -> Result<String> {
        match stated {
            "" => Ok(self.preference_choice(UNPATCHED, &["leave_out", "add", "ask"], "leave_out")),
            "add" | "leave_out" => Ok(stated.into()),
            s => bail!(tx!("unpatched is \"add\" or \"leave_out\", not {s:?}")),
        }
    }

    fn ask_unpatched(nowhere: &[String]) -> String {
        json!({"ask": "unpatched", "tracks": nowhere,
               "text": format!("{} {} no record track to go to.", nowhere.join(", "), if nowhere.len() == 1 { "has" } else { "have" }),
               "choices": {"add": "Add tracks", "leave_out": "Leave out"}})
        .to_string()
    }

    pub(super) fn ask_match(clip: &str, sequence: &str) -> String {
        json!({"ask": "match_first", "clip": clip, "sequence": sequence,
               "text": format!("The clip is {clip}; the sequence is {sequence}.\nMatch the sequence to the clip?"),
               "choices": {"match": "Match", "keep": "Keep"}})
        .to_string()
    }

    /// The first clip into an empty sequence of another format: match the sequence to
    /// it, keep the sequence's, or ask, as `stated` (else the preference) says.
    fn first_clip(&mut self, seq: u64, row: &Value, stated: &str) -> Result<First> {
        let empty = self.editing.model()?.sequence(seq)?.is_empty();
        self.first_clip_into(seq, row, stated, empty)
    }

    /// The same, of a sequence that is `empty` or not as said (a drop's, whose preview
    /// has the clip in it already).
    pub(super) fn first_clip_into(&mut self, seq: u64, row: &Value, stated: &str, empty: bool) -> Result<First> {
        let Some((size, rate)) = Self::clip_format(row) else { return Ok(First::Nothing) };
        let s = self.editing.model()?.sequence(seq)?;
        let f = s.format();
        if !empty || (f.size == Some(size) && same_rate(f.rate, rate)) {
            return Ok(First::Nothing);
        }
        let how = match stated {
            "" => self.preference_choice(MATCH_FIRST, &["ask", "match", "keep"], "ask"),
            "match" | "keep" => stated.to_string(),
            s => bail!(tx!("match_first is \"match\" or \"keep\", not {s:?}")),
        };
        Ok(match how.as_str() {
            "ask" => First::Ask { clip: describe(Some(size), rate), sequence: describe(f.size, f.rate) },
            "match" => First::Match { size, rate },
            _ => First::Nothing,
        })
    }

    /// The sequence's size and rate set to a clip's picture, one undo step; the rate only
    /// while the sequence is empty. What it is now, as said.
    pub(super) fn match_to(&mut self, seq: u64, size: (u32, u32), rate: (i64, i64)) -> Result<String> {
        let s = self.editing.model()?.sequence(seq)?;
        let f = s.format();
        let new_rate = !same_rate(rate, f.rate);
        ensure!(!new_rate || s.is_empty(), tx!("the sequence has items, so its rate stays {rate} (the clip is {clip_rate}): nothing changed", rate = fps(f.rate), clip_rate = fps(rate)));
        if f.size != Some(size) || new_rate {
            let format = v1::SequenceFormat { width: Some(size.0), height: Some(size.1), rate_num: new_rate.then_some(rate.0), rate_den: new_rate.then_some(rate.1), ..Default::default() };
            self.sub(v1::command::Kind::SetSequenceFormat(v1::SetSequenceFormat { sequence: seq, format: Some(format), name: String::new() }))?;
        }
        Ok(describe(Some(size), rate))
    }

    /// MatchSequence: a sequence takes a clip's size and rate, or (`first`) the
    /// first-clip rule is applied before a clip goes into it.
    pub(super) fn match_sequence(&mut self, m: &v1::MatchSequence) -> Result<(u64, String)> {
        let seq = self.sequence_into(m.sequence)?;
        ensure!(m.clip != 0, tx!("MatchSequence needs a clip"));
        let row = self.clip_row(m.clip)?;
        if m.first {
            return Ok(match self.first_clip(seq, &row, &m.choice)? {
                First::Nothing => (0, json!({}).to_string()),
                First::Ask { clip, sequence } => (0, Self::ask_match(&clip, &sequence)),
                First::Match { size, rate } => (0, json!({"matched": self.match_to(seq, size, rate)?}).to_string()),
            });
        }
        let (size, rate) = Self::clip_format(&row).ok_or_else(|| anyhow!(tx!("the clip has no picture to match")))?;
        Ok((0, json!({"matched": self.match_to(seq, size, rate)?}).to_string()))
    }

    fn source_edit(&mut self, kind: &str, seq: u64, clip: u64, from_sequence: u64, cut: &Cut, at: i64, add: bool, props: Value, label: &str) -> Result<Value> {
        let mut edit = json!({"kind": kind, "sequence": seq, "tracks": cut.tracks, "source_in": cut.source_in, "dur": cut.dur, "at": at, "patch": cut.patch,
                              "precision": null, "props": props, "unpatched": if add { "add" } else { "leave_out" }});
        if from_sequence != 0 {
            edit["media"] = "".into();
            edit["from_sequence"] = from_sequence.into();
        } else {
            edit["clip"] = clip.into();
        }
        let (_, out) = self.sub(v1::command::Kind::EditSource(v1::EditSource { edit_json: edit.to_string(), label: label.into(), rules: None }))?;
        Ok(serde_json::from_str::<Value>(&out).ok().map(|v| v["source"].clone()).unwrap_or(Value::Null))
    }

    fn clear_marks(&mut self, seq: u64) -> Result<()> {
        self.sub(v1::command::Kind::SetMarks(v1::SetMarks { target: seq, r#in: None, out: None, clear_in: true, clear_out: true }))?;
        Ok(())
    }

    /// EditByMarks: Splice-in, Overwrite or Fit to fill of the source into the record
    /// sequence by their marks.
    pub(super) fn edit_by_marks(&mut self, e: &v1::EditByMarks) -> Result<(u64, String)> {
        let (fit, sync) = (e.kind == "fit", e.kind == "sync");
        let kind = if fit || sync { "overwrite" } else { kind_name(&e.kind).map_err(|_| anyhow!(tx!("kind is \"insert\", \"overwrite\", \"fit\" or \"sync\", not {kind:?}", kind = e.kind)))? };
        let mut short = false;
        let src = self.monitor_of(v1::MonitorRole::Source);
        // What is cut from: the one named, else the source monitor's clip, else its sequence.
        let (clip, from_seq) = if e.source != 0 {
            self.editing.ensure_named(&e.source.to_string(), false)?;
            if self.editing.model()?.sequences.contains_key(&e.source) { (0, e.source) } else { (e.source, 0) }
        } else if src.clip != 0 {
            (src.clip, 0)
        } else {
            (0, src.sequence)
        };
        if fit {
            ensure!(clip != 0, tx!("load a clip in the source monitor"));
        } else {
            ensure!(clip != 0 || from_seq != 0, tx!("load a clip or a sequence in the source monitor"));
        }
        let seq = self.sequence_into(e.sequence)?;
        ensure!(from_seq != seq, tx!("the source monitor has the record monitor's own sequence: load another"));
        if from_seq != 0 {
            self.editing.ensure_named(&from_seq.to_string(), false)?;
        }
        let row = if clip != 0 { self.clip_row(clip)? } else { Value::Null };
        // The first clip into an empty sequence of another format, decided before anything changes.
        let first = if clip != 0 && !fit { self.first_clip(seq, &row, &e.match_first)? } else { First::Nothing };
        if let First::Ask { clip, sequence } = &first {
            return Ok((0, Self::ask_match(clip, sequence)));
        }
        // A source sequence of another frame rate goes only into an empty sequence, which
        // takes its rate (and its size, if it has one) first: asked, or as stated.
        let mut from_format = None;
        if from_seq != 0 {
            let m = self.editing.model()?;
            let (from, to) = (m.sequence(from_seq)?, m.sequence(seq)?);
            let (ff, tf) = (from.format(), to.format());
            if !same_rate(ff.rate, tf.rate) {
                ensure!(to.is_empty(),
                        tx!("{sequence} is {rate} fps and has items, so its rate stays; {source} is {source_rate} fps: cutting from a sequence of another frame rate is not built yet", sequence = to.name, rate = fps(tf.rate), source = from.name, source_rate = fps(ff.rate)));
                match e.match_first.as_str() {
                    "match" => from_format = Some((ff.size, ff.rate)),
                    "" => {
                        return Ok((0, json!({"ask": "match_rate", "source": describe(ff.size, ff.rate), "sequence": describe(tf.size, tf.rate),
                            "text": format!("{} is {} fps; {} is {} fps.\nA sequence is cut only into one of its own frame rate. {} is empty: make it {} fps and cut?",
                                            from.name, fps(ff.rate), to.name, fps(tf.rate), to.name, fps(ff.rate)),
                            "choices": {"match": format!("Make it {} fps and cut", fps(ff.rate))}}).to_string()));
                    }
                    "keep" => bail!(tx!("{sequence} is {rate} fps and {source} is {source_rate} fps: cutting from a sequence of another frame rate is not built yet", sequence = to.name, rate = fps(tf.rate), source = from.name, source_rate = fps(ff.rate))),
                    s => bail!(tx!("match_first is \"match\" or \"keep\", not {s:?}")),
                }
            }
        }
        let rate = match (&first, from_format) {
            (First::Match { rate, .. }, _) => *rate,
            (_, Some((_, rate))) => rate,
            _ => self.sequence_rate(seq)?,
        };
        let rf = frame_of(rate);
        let source = if from_seq != 0 { from_seq } else { clip };
        let ((si, so), (ri, ro)) = (self.editing.marks(source)?, self.editing.marks(seq)?);
        // The source's playhead and end: its monitor's when it is loaded there.
        let loaded = (clip != 0 && src.clip == clip) || (from_seq != 0 && src.clip == 0 && src.sequence == from_seq);
        let (src_at, src_len) = if loaded {
            (src.frame * src.frame_flicks, src.end * src.frame_flicks)
        } else if clip != 0 {
            (0, row["length"].as_i64().unwrap_or(0))
        } else {
            (0, self.editing.model()?.sequence(from_seq)?.tracks.iter().map(|t| t.end()).max().unwrap_or(0))
        };
        let rec_at = self.record_playhead(seq);
        let (source_in, dur, at, speed) = if fit {
            let (Some(si), Some(so), Some(ri), Some(ro)) = (si, so, ri, ro) else { bail!(tx!("Fit to fill needs an in and an out on both monitors")) };
            let (sl, rl) = (so - si, ro - ri);
            ensure!(sl > 0 && rl > 0, tx!("the out is before the in"));
            let g = gcd(sl, rl);
            (si, rl / rf * rf, ri, Some((sl / g, rl / g, sl, rl)))
        } else if sync {
            // The edits of the tracks whose selectors are on, either side of the record playhead.
            let on: Vec<u64> = self.record_tracks(seq)?.iter().filter(|t| t.selected).map(|t| t.id).collect();
            let here = rec_at.div_euclid(rf) * rf;
            let ends: Vec<i64> = self.editing.model()?.sequence(seq)?.tracks.iter().filter(|t| on.contains(&t.id)).flat_map(|t| t.items.iter().flat_map(|i| [i.start, i.start + i.dur])).collect();
            let edits = (ends.iter().copied().filter(|&b| b <= here).max(), ends.iter().copied().filter(|&b| b > here).min());
            let (si, dur, ri, s) = sync_point(si, so, ri, ro, src_at, rec_at, rf, edits, src_len)?;
            short = s;
            (si, dur, ri, None)
        } else {
            // Dropped: the drop point is the record in, unless both record marks are set.
            let (ri, ro) = match e.at {
                Some(at) if ri.is_none() || ro.is_none() => (Some(at), None),
                _ => (ri, ro),
            };
            let src_end = (self.preference_choice(UNMARKED, &["refuse", "playhead"], "refuse") == "playhead").then_some(src_len);
            let (si, dur, ri) = three_point(si, so, ri, ro, src_at, rec_at, rf, src_end)?;
            (si, dur, ri, None)
        };
        let names: Vec<String> = if from_seq != 0 {
            self.sequence_track_names(from_seq)?
        } else {
            row["tracks"].as_array().into_iter().flatten().filter_map(|t| t.as_str().map(str::to_owned)).collect()
        };
        let how = self.unpatched_choice(&e.unpatched)?;
        let (tracks, patch, add) = match self.placing(seq, &names, e.track, e.dropped, &how)? {
            Placing::Ask(nowhere) => return Ok((0, Self::ask_unpatched(&nowhere))),
            Placing::Go { tracks, patch, add } => (tracks, patch, add),
        };
        let matched = match (first, from_format) {
            (First::Match { size, rate }, _) => Some(self.match_to(seq, size, rate)?),
            (_, Some((size, rate))) => {
                let format = v1::SequenceFormat { width: size.map(|s| s.0), height: size.map(|s| s.1), rate_num: Some(rate.0), rate_den: Some(rate.1), ..Default::default() };
                self.sub(v1::command::Kind::SetSequenceFormat(v1::SetSequenceFormat { sequence: seq, format: Some(format), name: String::new() }))?;
                Some(describe(size.or(self.editing.model()?.sequence(seq)?.format().size), rate))
            }
            _ => None,
        };
        let cut = Cut { clip, tracks, patch, source_in, dur };
        let props = match speed {
            Some((n, d, ..)) if n != d => json!({timeline::speed::SPEED: {"rate": [n, d]}}),
            _ => json!({}),
        };
        let label = text::tr(if fit { tx_later!("Fit to fill") } else if sync { tx_later!("Sync point overwrite") } else if kind == "insert" { tx_later!("Splice-in") } else { tx_later!("Overwrite") });
        let placed = self.one_step(&label, |c| {
            let placed = c.source_edit(kind, seq, cut.clip, from_seq, &cut, at, add, props, if fit || sync { label.as_str() } else { "" })?;
            c.clear_marks(seq)?;
            Ok(placed)
        })?;
        let end = match speed {
            Some((.., rl)) => at + rl,
            None => at + dur,
        };
        self.record_to(seq, end / rf)?;
        let mut out = json!({"sequence": seq, "source_in": source_in, "dur": dur, "at": at, "end": end, "tracks": cut.tracks, "patch": cut.patch,
                             "unpatched": if add { "add" } else { "leave_out" }, "matched": matched, "source": placed});
        if sync {
            out["short"] = short.into();
        }
        if let Some((n, d, sl, rl)) = speed {
            out["speed"] = json!([n, d]);
            out["source_length"] = sl.into();
            out["record_length"] = rl.into();
        }
        Ok((0, out.to_string()))
    }

    /// RemoveByMarks: the record marks' range out of the selected tracks, a hole left
    /// (Lift) or closed up (Extract).
    pub(super) fn remove_by_marks(&mut self, r: &v1::RemoveByMarks) -> Result<(u64, String)> {
        use v1::command::Kind as K;
        let seq = self.sequence_into(r.sequence)?;
        let (Some(i), Some(o)) = self.editing.marks(seq)? else { bail!(tx!("mark an in and an out in the record monitor")) };
        let tracks: Vec<u64> = self.record_tracks(seq)?.iter().filter(|t| t.selected).map(|t| t.id).collect();
        ensure!(!tracks.is_empty(), if r.close { tx!("select the tracks to extract from") } else { tx!("select the tracks to lift from") });
        let close = r.close;
        self.one_step(&text::tr(if close { tx_later!("Extract") } else { tx_later!("Lift") }), |c| {
            if close {
                c.sub(K::Cut(v1::Cut { from: i, to: o, tracks: tracks.clone(), ..Default::default() }))?;
            } else {
                c.sub(K::Lift(v1::Lift { from: i, to: o, tracks: tracks.clone(), ..Default::default() }))?;
            }
            c.clear_marks(seq)
        })?;
        let rf = frame_of(self.sequence_rate(seq)?);
        self.record_to(seq, i / rf)?;
        Ok((0, json!({"sequence": seq, "from": i, "to": o, "tracks": tracks}).to_string()))
    }

    /// GetPauses: the pauses between a clip's or a sequence's words.
    pub(super) fn pauses(&mut self, q: &v1::GetPauses) -> Result<Value> {
        use crate::edit_list::{self as el, Of};
        let of = match (q.clip, q.sequence) {
            (0, 0) => bail!(tx!("GetPauses takes a clip or a sequence")),
            (_, 0) => Of::Clip(q.clip),
            _ => Of::Sequence(q.sequence),
        };
        let least = q.least.unwrap_or(el::PAUSE);
        let rate = self.source_rate(of)?;
        let frame = timeline::time::frame_flicks(rate[0], rate[1]).ok_or_else(|| anyhow!(tx!("{num}/{den} is not a supported frame rate", num = rate[0], den = rate[1])))?;
        let pads = self.word_pads();
        let find = self.find_transcript();
        let (track, rows, trs) = el::words(self.editing.model()?, &find, of, None)?;
        let pauses: Vec<Value> = el::pause_rows(&rows, least)
            .into_iter()
            .map(|n| {
                let span = el::pause_span(&trs, &rows, n, frame, pads);
                json!({"row": n, "from": rows[n - 1].end, "to": rows[n].start, "in": span.map(|s| s.0), "out": span.map(|s| s.1)})
            })
            .collect();
        Ok(json!({"track": track.unwrap_or(0), "rate": rate, "least": least, "pauses": pauses}))
    }

    /// RemovePauses: pauses between a sequence's words lifted or cut out of the selected
    /// tracks, from the last back, one undo step.
    pub(super) fn remove_pauses(&mut self, r: &v1::RemovePauses) -> Result<(u64, String)> {
        use crate::edit_list::{self as el, Of};
        use v1::command::Kind as K;
        let seq = self.sequence_into(r.sequence)?;
        let frame = frame_of(self.sequence_rate(seq)?);
        let pads = self.word_pads();
        let (rows, trs) = {
            let find = self.find_transcript();
            let (_, rows, trs) = el::words(self.editing.model()?, &find, Of::Sequence(seq), None)?;
            (rows, trs)
        };
        let least = r.least.unwrap_or(el::PAUSE);
        let mut named: Vec<usize> = if r.rows.is_empty() {
            let all = el::pause_rows(&rows, least);
            ensure!(!all.is_empty(), tx!("no pauses of {secs} s or more here", secs = least as f64 / timeline::time::FLICKS_PER_SECOND as f64));
            all
        } else {
            r.rows.iter().map(|&n| usize::try_from(n).ok().filter(|n| (1..rows.len()).contains(n)).ok_or_else(|| anyhow!(tx!("no pause before word {n}: the sequence shows {words} words", words = rows.len())))).collect::<Result<_>>()?
        };
        named.sort_unstable();
        named.dedup();
        let spans: Vec<(i64, i64)> = named.iter().filter_map(|&n| el::pause_span(&trs, &rows, n, frame, pads)).collect();
        ensure!(!spans.is_empty(), tx!("the padding round the words fills these pauses: nothing left to take out"));
        let close = r.close;
        let tracks: Vec<u64> = self.record_tracks(seq)?.iter().filter(|t| t.selected).map(|t| t.id).collect();
        ensure!(!tracks.is_empty(), if close { tx!("select the tracks to delete from") } else { tx!("select the tracks to lift from") });
        self.one_step(&text::tr(if close { tx_later!("Delete pauses") } else { tx_later!("Lift pauses") }), |c| {
            for &(i, o) in spans.iter().rev() {
                if close {
                    c.sub(K::Cut(v1::Cut { from: i, to: o, tracks: tracks.clone(), ..Default::default() }))?;
                } else {
                    c.sub(K::Lift(v1::Lift { from: i, to: o, tracks: tracks.clone(), ..Default::default() }))?;
                }
            }
            c.clear_marks(seq)
        })?;
        let total: i64 = spans.iter().map(|s| s.1 - s.0).sum();
        Ok((0, json!({"sequence": seq, "pauses": spans.len(), "flicks": total, "spans": spans, "tracks": tracks}).to_string()))
    }

    /// Storyboard: clips into the record sequence one after another, in the order given.
    pub(super) fn storyboard(&mut self, s: &v1::Storyboard) -> Result<(u64, String)> {
        let kind = kind_name(&s.kind)?;
        let seq = self.sequence_into(s.sequence)?;
        ensure!(!s.clips.is_empty(), tx!("choose clips in a bin"));
        let ids: Vec<u64> = s.clips.iter().map(|c| c.clip).collect();
        let text = ids.iter().map(|i| i.to_string()).collect::<Vec<_>>().join(" ");
        self.editing.ensure_named(&text, false)?;
        let rows = self.clips_info(&ids)?;
        let first = self.first_clip(seq, &rows[0], &s.match_first)?;
        if let First::Ask { clip, sequence } = &first {
            return Ok((0, Self::ask_match(clip, sequence)));
        }
        let rate = match &first {
            First::Match { rate, .. } => *rate,
            _ => self.sequence_rate(seq)?,
        };
        let rf = frame_of(rate);
        let at = match s.at {
            Some(at) => at,
            None => self.editing.marks(seq)?.0.unwrap_or_else(|| self.record_playhead(seq)),
        };
        let mut at = at.div_euclid(rf) * rf;
        let from = at;
        let how = self.unpatched_choice(&s.unpatched)?;
        let mut plan = Vec::new();
        let mut add = false;
        for (c, row) in s.clips.iter().zip(&rows) {
            if let Some(why) = row.get("error").and_then(|e| e.as_str()) {
                bail!(tx!("clip {clip}: {why}", clip = c.clip));
            }
            let (mi, mo) = self.editing.marks(c.clip)?;
            let si = c.source_in.or(mi).unwrap_or(0);
            let so = c.source_out.or(mo).unwrap_or_else(|| row["length"].as_i64().unwrap_or(0));
            // Whole frames of the sequence, so each starts where the last ended.
            let dur = whole_frames(so - si, rf);
            ensure!(dur > 0, tx!("clip {clip}: its out is not after its in", clip = c.clip));
            let names: Vec<String> = row["tracks"].as_array().into_iter().flatten().filter_map(|t| t.as_str().map(str::to_owned)).collect();
            match self.placing(seq, &names, 0, s.dropped, &how)? {
                Placing::Ask(nowhere) => return Ok((0, Self::ask_unpatched(&nowhere))),
                Placing::Go { tracks, patch, add: a } => {
                    add = a;
                    plan.push(Cut { clip: c.clip, tracks, patch, source_in: si, dur });
                }
            }
        }
        let matched = match first {
            First::Match { size, rate } => Some(self.match_to(seq, size, rate)?),
            _ => None,
        };
        let n = plan.len();
        let label = if !s.label.is_empty() {
            s.label.clone()
        } else if kind == "insert" {
            txn!("Storyboard splice-in of {n} clip", "Storyboard splice-in of {n} clips", n).shown()
        } else {
            txn!("Storyboard overwrite of {n} clip", "Storyboard overwrite of {n} clips", n).shown()
        };
        let keep_marks = s.keep_marks;
        self.one_step(&label, |c| {
            for cut in &plan {
                c.source_edit(kind, seq, cut.clip, 0, cut, at, add, json!({}), "")?;
                at += cut.dur;
            }
            if !keep_marks {
                c.clear_marks(seq)?;
            }
            Ok(())
        })?;
        self.record_to(seq, at / rf)?;
        Ok((0, json!({"sequence": seq, "at": from, "end": at, "clips": n, "unpatched": if add { "add" } else { "leave_out" }, "matched": matched}).to_string()))
    }

    /// The format a new sequence starts at, as json {"size", "rate", "fit", "color"}: that
    /// of the record monitor's sequence, else of a sequence in the source monitor (a new
    /// sequence is most often cut with or from those, and a sequence is cut only into one
    /// of its own rate); else the format one was last made in on this machine (the
    /// preference "shell.new_sequence"); else empty.
    pub(super) fn new_sequence_format(&mut self) -> String {
        let src = self.monitor_of(v1::MonitorRole::Source);
        let of = [self.record_monitor_sequence(), if src.clip == 0 { src.sequence } else { 0 }];
        for seq in of {
            if seq == 0 || self.editing.ensure_named(&seq.to_string(), false).is_err() {
                continue;
            }
            if let Some(f) = self.editing.model().ok().and_then(|m| m.sequence(seq).ok()).map(|s| s.format()) {
                return json!({"size": f.size.map(|(w, h)| [w, h]), "rate": [f.rate.0, f.rate.1], "fit": f.fit, "color": f.color, "of": seq}).to_string();
            }
        }
        self.preference_json("shell.new_sequence").filter(|v| v.is_object()).map(|v| v.to_string()).unwrap_or_default()
    }

    /// A name no sequence of the open project has: "Untitled sequence", then numbered.
    pub(super) fn new_sequence_name(&mut self) -> Result<String> {
        self.editing.model()?;
        let taken: BTreeSet<String> = self.editing.sequence_ids().into_iter().map(|id| self.editing.unit_name(timeline::units::Unit::Sequence(id))).collect();
        Ok(untitled(&text::tr(tx_later!("Untitled sequence")), &taken))
    }

    /// NewSequence: a sequence with its name, format and tracks, in a bin, one undo step.
    pub(super) fn new_sequence(&mut self, n: &v1::NewSequence) -> Result<(u64, String)> {
        use v1::command::Kind as K;
        let name = match n.name.trim() {
            "" => self.new_sequence_name()?,
            t => t.to_string(),
        };
        let tracks: Vec<String> = if n.tracks.is_empty() { ["V1", "A1", "A2"].map(String::from).to_vec() } else { n.tracks.clone() };
        for t in &tracks {
            ensure!(t.starts_with('V') || t.starts_with('A'), tx!("a track is named as \"V1\" or \"A1\", not {t:?}"));
        }
        if n.bin != 0 {
            self.editing.ensure_named(&n.bin.to_string(), true)?;
            ensure!(self.editing.model()?.object(n.bin)?.kind == "editbrain.bin", tx!("{bin} is not a bin", bin = n.bin));
        }
        let (bin, rate, format) = (n.bin, (n.rate_num, n.rate_den), n.format.clone());
        let called = name.clone();
        let seq = self.one_step(&tx!("New sequence {name}").shown(), |c| {
            let (seq, _) = c.sub(K::AddSequence(v1::AddSequence { name: called.clone(), rate_num: rate.0, rate_den: rate.1, format }))?;
            c.sub(K::SetProperty(v1::SetProperty { target: seq, key: "editbrain.name".into(), value_json: Value::String(called.clone()).to_string(), remove: false }))?;
            for t in &tracks {
                let kind = if t.starts_with('V') { v1::TrackKind::Video } else { v1::TrackKind::Audio };
                c.sub(K::AddTrack(v1::AddTrack { sequence: seq, kind: kind as i32, name: t.clone(), number: 0, close_gaps: false, ..Default::default() }))?;
            }
            if bin != 0 {
                let contents = c.editing.model()?.object(bin)?.props.get("editbrain.contents").map(serde_json::to_value).transpose()?;
                let mut list: Vec<Value> = contents.and_then(|v| v.as_array().cloned()).unwrap_or_default();
                list.push(seq.into());
                c.sub(K::SetProperty(v1::SetProperty { target: bin, key: "editbrain.contents".into(), value_json: Value::Array(list).to_string(), remove: false }))?;
            }
            Ok(seq)
        })?;
        let s = self.editing.model()?.sequence(seq)?;
        let f = s.format();
        Ok((seq, json!({"sequence": seq, "name": name, "format": describe(f.size, f.rate), "bin": bin}).to_string()))
    }

    pub(super) fn transition_defaults(&self, rate: (i64, i64)) -> Value {
        TransitionDefaults::of(self.preference_json(TRANSITION_DEFAULTS).as_ref()).json(rate)
    }

    /// The edit nearest a time on a sequence's selected tracks, and those tracks with
    /// one there: (sequence, rate, where, picture tracks, sound tracks).
    fn nearest_cut(&mut self, sequence: u64, at: Option<i64>) -> Result<(u64, (i64, i64), i64, Vec<u64>, Vec<u64>)> {
        let seq = self.sequence_into(sequence)?;
        let here = at.unwrap_or_else(|| self.record_playhead(seq));
        let selected: Vec<u64> = self.record_tracks(seq)?.iter().filter(|t| t.selected).map(|t| t.id).collect();
        let s = self.editing.model()?.sequence(seq)?;
        let mut by_track = Vec::new();
        let mut all = BTreeSet::new();
        for t in s.tracks.iter().filter(|t| selected.contains(&t.id)) {
            let edits = edits_of(&t.items.iter().map(|i| (i.start, i.dur)).collect::<Vec<_>>());
            all.extend(edits.iter().copied());
            by_track.push((t.id, t.kind, edits));
        }
        let cut = nearest(&all, here).ok_or_else(|| anyhow!(tx!("nothing on the selected tracks to put a transition on")))?;
        let of = |kind: TrackKind| by_track.iter().filter(|t| t.1 == kind && t.2.contains(&cut)).map(|t| t.0).collect::<Vec<u64>>();
        Ok((seq, s.rate, cut, of(TrackKind::Video), of(TrackKind::Audio)))
    }

    /// GetNearestCut's answer.
    pub(super) fn nearest_cut_json(&mut self, q: &v1::GetNearestCut) -> Result<Value> {
        let (seq, rate, at, picture, sound) = self.nearest_cut(q.sequence, q.at)?;
        Ok(json!({"sequence": seq, "rate": [rate.0, rate.1], "at": at, "picture": picture, "sound": sound, "defaults": self.transition_defaults(rate)}))
    }

    /// TransitionAtCut: a transition (else the defaults') on the cut nearest a time on
    /// the selected tracks, or none there, one undo step.
    pub(super) fn transition_at_cut(&mut self, t: &v1::TransitionAtCut) -> Result<(u64, String)> {
        use v1::command::Kind as K;
        let (seq, rate, at, picture, mut sound) = self.nearest_cut(t.sequence, t.at)?;
        let d = TransitionDefaults::of(self.preference_json(TRANSITION_DEFAULTS).as_ref());
        let kind = if t.kind.is_empty() { d.kind.clone() } else { t.kind.clone() };
        let title = TRANSITION_KINDS.iter().find(|k| k.0 == kind).map(|k| k.1).ok_or_else(|| anyhow!(tx!("no transition '{kind}'")))?;
        if kind != "dissolve" && !t.remove {
            ensure!(!picture.is_empty(), tx!("a sound track takes dissolves, not a {transition}", transition = title.to_lowercase()));
            sound.clear();
        }
        ensure!(!picture.is_empty() || !sound.is_empty(), tx!("no cut on the selected tracks"));
        let label = text::tr(if t.remove { tx_later!("Remove transition") } else { title });
        let (remove, align, curve) = (t.remove, d.align.clone(), d.curve.clone());
        let (pf, sf) = (length_frames(&d.picture, rate), length_frames(&d.sound, rate));
        let rows = |out: String| serde_json::from_str::<Value>(&out).unwrap_or_else(|_| json!([]));
        let both = !picture.is_empty() && !sound.is_empty();
        let make = |c: &mut Self| -> Result<(Value, Value)> {
            let mut got = (json!([]), json!([]));
            if !picture.is_empty() {
                let set = v1::SetTransition { tracks: picture.clone(), at, kind: kind.clone(), frames: pf, align: align.clone(), remove, label: label.clone(), curve: String::new() };
                got.0 = rows(c.sub(K::SetTransition(set))?.1);
            }
            if !sound.is_empty() {
                let set = v1::SetTransition { tracks: sound.clone(), at, kind: "dissolve".into(), frames: sf, align: align.clone(), remove, label: label.clone(), curve: curve.clone() };
                got.1 = rows(c.sub(K::SetTransition(set))?.1);
            }
            Ok(got)
        };
        let (p, s) = if both { self.one_step(&label, make)? } else { make(self)? };
        Ok((0, json!({"sequence": seq, "rate": [rate.0, rate.1], "at": at, "kind": kind, "picture": p, "sound": s}).to_string()))
    }

    /// The picture a command acts on at `at` in `seq`: the item named, else what plays
    /// on the top picture track whose selector is on. (track, item).
    fn picture_at(&self, seq: u64, at: i64, item: u64) -> Result<Option<(timeline::Track, timeline::Item)>> {
        let rec = self.record_tracks(seq)?;
        let s = self.editing.model()?.sequence(seq)?;
        let video = s.tracks.iter().filter(|t| t.kind == TrackKind::Video);
        if item != 0 {
            return Ok(video.filter_map(|t| t.items.iter().find(|i| i.id == item).map(|i| (t.clone(), i.clone()))).next());
        }
        let on = |id: u64| rec.iter().any(|r| r.id == id && r.selected);
        Ok(video.rev().filter(|t| on(t.id)).find_map(|t| t.item_at(at).map(|i| (t.clone(), i.clone()))))
    }

    /// AddSpeedKey: a speed keyframe at a time on items, at the speed each plays at there.
    pub(super) fn add_speed_key(&mut self, k: &v1::AddSpeedKey) -> Result<(u64, String)> {
        let seq = self.sequence_into(k.sequence)?;
        let at = k.at.unwrap_or_else(|| self.record_playhead(seq));
        let s = self.editing.model()?.sequence(seq)?;
        let mut items: Vec<timeline::Item> = Vec::new();
        if k.items.is_empty() {
            // The picture there, and the pieces placed with it on the tracks that are on.
            let rec = self.record_tracks(seq)?;
            if let Some((track, it)) = self.picture_at(seq, at, 0)? {
                let link = it.props.get("editbrain.link").cloned();
                for t in s.tracks.iter().filter(|t| t.id != track.id && rec.iter().any(|r| r.id == t.id && r.selected)) {
                    items.extend(t.items.iter().filter(|o| link.is_some() && o.props.get("editbrain.link") == link.as_ref() && o.start < it.end() && it.start < o.end()).cloned());
                }
                items.insert(0, it);
            }
            ensure!(!items.is_empty(), tx!("choose items in the timeline, or park the record monitor on a picture in the sequence"));
        } else {
            for t in &s.tracks {
                items.extend(t.items.iter().filter(|i| k.items.contains(&i.id)).cloned());
            }
            ensure!(!items.is_empty(), tx!("the items are not in the sequence"));
        }
        let inside: Vec<timeline::Item> = items.into_iter().filter(|i| i.start <= at && at < i.end()).collect();
        ensure!(!inside.is_empty(), tx!("park the playhead on the piece to ramp"));
        let mut sets = Vec::new();
        for it in &inside {
            let (value, clip_time, percent) = speed_key(it, at)?;
            sets.push((it.id, value, clip_time, percent));
        }
        self.one_step(&text::tr(tx_later!("Add a speed keyframe")), |c| {
            for (id, value, ..) in &sets {
                c.sub(v1::command::Kind::SetProperty(v1::SetProperty { target: *id, key: timeline::keys::KEYS.into(), value_json: value.to_string(), remove: false }))?;
            }
            Ok(())
        })?;
        let keys: Vec<Value> = sets.iter().map(|(id, _, s, p)| json!({"item": id, "at": s, "percent": p})).collect();
        Ok((0, json!({"sequence": seq, "at": at, "keys": keys}).to_string()))
    }

    /// FreezeFrame: the picture at a time held, cut in there on its track.
    pub(super) fn freeze_frame(&mut self, f: &v1::FreezeFrame) -> Result<(u64, String)> {
        let seq = self.sequence_into(f.sequence)?;
        let frame = frame_of(self.sequence_rate(seq)?);
        let at = f.at.unwrap_or_else(|| self.record_playhead(seq)).div_euclid(frame) * frame;
        let (track, it) = self.picture_at(seq, at, f.item)?.ok_or_else(|| anyhow!(tx!("park the record monitor on a picture in the sequence")))?;
        let timeline::Source::Clip { clip, track: clip_track } = &it.source else { bail!(tx!("only a clip's picture can be frozen")) };
        let src = (it.source_in + timeline::speed::offset(&it.props, it.source_in, at - it.start)).div_euclid(frame) * frame;
        let seconds = match f.seconds {
            Some(s) => s,
            None => self.preference_json(FREEZE_HOLD).and_then(|v| v.as_f64()).filter(|s| *s > 0.0).unwrap_or(2.0),
        };
        ensure!(seconds > 0.0, tx!("a freeze needs a length"));
        let how = match f.how.as_str() {
            "" => self.preference_choice(FREEZE_HOW, &["overwrite", "insert"], "overwrite"),
            "overwrite" | "insert" => f.how.clone(),
            h => bail!(tx!("how is \"overwrite\" or \"insert\", not {h:?}")),
        };
        let dur = ((seconds * FLICKS_PER_SECOND as f64 / frame as f64).round_ties_even() as i64).max(1) * frame;
        let cut = Cut { clip: *clip, tracks: vec![clip_track.clone()], patch: [(clip_track.clone(), track.id)].into(), source_in: src, dur };
        let placed = self.source_edit(&how, seq, *clip, 0, &cut, at, false, json!({timeline::speed::SPEED: {"rate": [0, 1]}}), "Freeze frame")?;
        Ok((0, json!({"sequence": seq, "at": at, "dur": dur, "source_in": src, "track": track.id, "how": how, "seconds": seconds, "source": placed}).to_string()))
    }
}

fn gcd(a: i64, b: i64) -> i64 {
    let (mut a, mut b) = (a.abs(), b.abs());
    while b != 0 {
        (a, b) = (b, a % b);
    }
    a.max(1)
}

/// The speed an item with no ramp plays at, percent to a hundredth (100 with no speed
/// change); None played backwards or frozen.
pub fn steady_percent(props: &timeline::Props) -> Option<f64> {
    let rate = match props.get(timeline::speed::SPEED) {
        Some(timeline::Value::Map(m)) => match m.get("rate") {
            Some(timeline::Value::List(v)) if v.len() == 2 => match (&v[0], &v[1]) {
                (timeline::Value::Int(n), timeline::Value::Int(d)) if *d != 0 => Some(if *d > 0 { (*n, *d) } else { (-*n, -*d) }),
                _ => None,
            },
            _ => None,
        },
        _ => None,
    }
    .filter(|(n, d)| n != d);
    match rate {
        Some(r) if r.0 <= 0 => None,
        Some(r) => Some((r.0 as f64 * 100.0 / r.1 as f64 * 100.0).round_ties_even() / 100.0),
        None => Some(100.0),
    }
}

/// An item's keyframes with a speed key at timeline time `at`, at the speed it plays at
/// there: (the keys as its property holds them, the key's clip time, its percent).
pub fn speed_key(it: &timeline::Item, at: i64) -> Result<(Value, i64, f64)> {
    let ramp = timeline::speed::Ramp::of(&it.props);
    let steady = steady_percent(&it.props);
    ensure!(ramp.is_some() || steady.is_some(), tx!("a ramp goes forwards: take Backwards or the freeze off first"));
    let s = it.source_in + timeline::speed::offset(&it.props, it.source_in, at - it.start);
    let percent = match &ramp {
        Some(r) => r.speed_at(s as f64) * 100.0,
        None => steady.unwrap_or(100.0),
    };
    let percent = (percent * 100.0).round_ties_even() / 100.0;
    let mut keys = timeline::keys::of(&it.props);
    keys.entry("speed".into()).or_default().set(s, vec![percent]);
    Ok((serde_json::to_value(&keys)?, s, percent))
}

#[cfg(test)]
mod tests {
    use super::*;

    const F: i64 = FLICKS_PER_SECOND / 24;
    // Marks in frames: source in 100, out 150; record in 1000, out 1040; playheads
    // source 120, record 2000.
    const SI: i64 = 100;
    const SO: i64 = 150;
    const RI: i64 = 1000;
    const RO: i64 = 1040;
    const SP: i64 = 120;
    const RP: i64 = 2000;

    fn marks(flags: [bool; 4]) -> [Option<i64>; 4] {
        let v = [SI, SO, RI, RO];
        std::array::from_fn(|i| flags[i].then_some(v[i] * F))
    }

    fn frames(r: Result<(i64, i64, i64)>) -> Option<(i64, i64, i64)> {
        r.ok().map(|(a, b, c)| (a / F, b / F, c / F))
    }

    /// (si set, so set, ri set, ro set): (source in, length, record in), or refused.
    fn want(flags: [bool; 4]) -> Option<(i64, i64, i64)> {
        match flags.map(u8::from) {
            [0, 1, 0, 0] => Some((SP, SO - SP, RP)), // source playhead to its out, at the record playhead
            [1, 1, 0, 0] => Some((SI, SO - SI, RP)),
            [0, 1, 1, 0] => Some((SP, SO - SP, RI)),
            [0, 1, 0, 1] => Some((SP, SO - SP, RO - (SO - SP))),
            [1, 1, 1, 0] => Some((SI, SO - SI, RI)),
            [1, 1, 0, 1] => Some((SI, SO - SI, RO - (SO - SI))), // backtimed on the record
            [0, 0, 1, 1] => Some((SP, RO - RI, RI)),
            [1, 0, 1, 1] => Some((SI, RO - RI, RI)),
            [0, 1, 1, 1] => Some((SO - (RO - RI), RO - RI, RI)), // backtimed on the source: ends at its out
            [1, 1, 1, 1] => Some((SI, RO - RI, RI)),             // all four: the record marks give the length
            _ => None,
        }
    }

    fn every() -> Vec<[bool; 4]> {
        (0..16).map(|n| std::array::from_fn(|i| n >> i & 1 == 1)).collect()
    }

    #[test]
    fn sync_point_places_by_the_playheads() {
        let f = |n: i64| n * F;
        // No marks: the record edits either side of the playhead give the ends.
        assert_eq!(sync_point(None, None, None, None, f(SP), f(RP), F, (Some(f(1990)), Some(f(2030))), f(500)).unwrap(), (f(110), f(40), f(1990), false));
        // Source marks, carried across by the sync.
        assert_eq!(sync_point(Some(f(SI)), Some(f(SO)), None, None, f(SP), f(RP), F, (None, None), f(500)).unwrap(), (f(100), f(50), f(1980), false));
        // Record marks win over the source's, and the playhead need not be between them.
        assert_eq!(sync_point(Some(f(SI)), Some(f(SO)), Some(f(RI)), Some(f(RO)), f(1100), f(RP), F, (None, None), f(5000)).unwrap(), (f(100), f(40), f(RI), false));
        // One of each: a record in, a source out.
        assert_eq!(sync_point(None, Some(f(SO)), Some(f(1995)), None, f(SP), f(RP), F, (Some(0), None), f(500)).unwrap(), (f(115), f(35), f(1995), false));
        // The source too short at both ends: what it has, said short.
        assert_eq!(sync_point(None, None, None, None, f(5), f(RP), F, (Some(f(1900)), Some(f(2100))), f(20)).unwrap(), (0, f(20), f(1995), true));
        // Nothing to say an end; and a source that never reaches what is marked.
        assert!(sync_point(None, None, None, None, f(SP), f(RP), F, (Some(0), None), f(500)).is_err());
        assert!(sync_point(None, None, Some(f(RI)), Some(f(RO)), f(SP), f(RP), F, (None, None), f(500)).is_err());
    }

    #[test]
    fn every_combination_of_marks() {
        for flags in every() {
            let [si, so, ri, ro] = marks(flags);
            assert_eq!(frames(three_point(si, so, ri, ro, SP * F, RP * F, F, None)), want(flags), "{flags:?}");
        }
    }

    #[test]
    fn no_out_marked_runs_to_the_source_end() {
        const END: i64 = 400;
        for flags in every() {
            let [si, so, ri, ro] = marks(flags);
            let played = match flags.map(u8::from) {
                [0, 0, 0, 0] => Some((SP, END - SP, RP)),
                [1, 0, 0, 0] => Some((SI, END - SI, RP)),
                [0, 0, 1, 0] => Some((SP, END - SP, RI)),
                [0, 0, 0, 1] => Some((SP, END - SP, RO - (END - SP))),
                [1, 0, 1, 0] => Some((SI, END - SI, RI)),
                [1, 0, 0, 1] => Some((SI, END - SI, RO - (END - SI))),
                _ => want(flags),
            };
            assert_eq!(frames(three_point(si, so, ri, ro, SP * F, RP * F, F, Some(END * F))), played, "{flags:?}");
        }
    }

    #[test]
    fn refusals_say_why() {
        let why = |r: Result<(i64, i64, i64)>| r.unwrap_err().to_string();
        assert_eq!(why(three_point(None, Some(10 * F), Some(100 * F), Some(140 * F), 0, 0, F, None)), "backtimed to before the start of the clip");
        assert_eq!(why(three_point(Some(0), Some(50 * F), None, Some(10 * F), 0, 0, F, None)), "backtimed to before the start of the sequence");
        assert_eq!(why(three_point(Some(50 * F), Some(10 * F), None, None, 0, 0, F, None)), "the out is before the in");
        assert_eq!(why(three_point(Some(50 * F), None, None, None, 0, 0, F, None)), "mark an out: on the source, or on the record with an in");
    }

    #[test]
    fn lengths_are_whole_frames_of_the_sequence() {
        // A source of another rate: 50 of its frames at 25 a second are 48 at 24.
        let f25 = FLICKS_PER_SECOND / 25;
        assert_eq!(three_point(Some(0), Some(50 * f25), None, None, 0, 7 * F + 5, F, None).unwrap(), (0, 48 * F, 7 * F));
        assert_eq!(whole_frames(F / 2, F), 0); // a half goes to the even frame
        assert_eq!(whole_frames(F + F / 2, F), 2 * F);
        assert_eq!(whole_frames(F / 2 + 1, F), F);
    }

    fn rec() -> Vec<RecTrack> {
        // V2 21, V1 11, A1 12, A2 22: all on, none locked.
        [(21, TrackKind::Video), (11, TrackKind::Video), (12, TrackKind::Audio), (22, TrackKind::Audio)].map(|(id, kind)| RecTrack { id, kind, selected: true, locked: false }).to_vec()
    }

    fn names(n: &[&str]) -> Vec<String> {
        n.iter().map(|s| s.to_string()).collect()
    }

    fn map(m: &[(&str, u64)]) -> BTreeMap<String, u64> {
        m.iter().map(|(k, v)| (k.to_string(), *v)).collect()
    }

    fn go(tracks: &[&str], patch: &[(&str, u64)], add: bool) -> Placing {
        Placing::Go { tracks: names(tracks), patch: map(patch), add }
    }

    #[test]
    fn tracks_go_through_the_patch_to_tracks_that_are_on() {
        let n = names(&["V1", "A1", "A2"]);
        let placed = map(&[("V1", 11), ("A1", 12), ("A2", 22)]);
        assert_eq!(place(&n, &map(&[]), &rec(), false, "leave_out", &placed, &[]).unwrap(), go(&["V1", "A1", "A2"], &[("V1", 11), ("A1", 12), ("A2", 22)], false));
        // A selector off means "not there": from the keys the track is left out.
        let mut r = rec();
        r[3].selected = false;
        assert_eq!(place(&n, &map(&[]), &r, false, "leave_out", &placed, &[]).unwrap(), go(&["V1", "A1"], &[("V1", 11), ("A1", 12)], false));
        // Dropped, it lands on the tracks that are on: A2 has none free, and is left out.
        assert_eq!(place(&n, &map(&[]), &r, true, "leave_out", &placed, &[]).unwrap(), go(&["V1", "A1"], &[("V1", 11), ("A1", 12)], false));
        // Dropped with V1 off: its picture goes to V2, the next that is on.
        let mut r = rec();
        r[1].selected = false;
        assert_eq!(place(&n, &map(&[]), &r, true, "leave_out", &placed, &[]).unwrap(), go(&["V1", "A1", "A2"], &[("V1", 21), ("A1", 12), ("A2", 22)], false));
    }

    #[test]
    fn a_locked_track_moves_its_source_track_on() {
        let n = names(&["V1", "A1"]);
        let placed = map(&[("V1", 11), ("A1", 12)]);
        let mut r = rec();
        r[1].locked = true;
        r[2].locked = true;
        assert_eq!(place(&n, &map(&[]), &r, false, "leave_out", &placed, &[]).unwrap(), go(&["V1", "A1"], &[("V1", 21), ("A1", 22)], false));
        // With nowhere else of its kind, it is left out; with nothing left, refused.
        r[0].locked = true;
        assert_eq!(place(&n, &map(&[]), &r, false, "leave_out", &placed, &[]).unwrap(), go(&["A1"], &[("A1", 22)], false));
        r[3].selected = false;
        assert!(place(&n, &map(&[]), &r, false, "leave_out", &placed, &[]).unwrap_err().to_string().starts_with("no source track is on"));
    }

    #[test]
    fn tracks_with_nowhere_to_go() {
        let n = names(&["V1", "A1", "A3"]);
        let placed = map(&[("V1", 11), ("A1", 12)]);
        let left = names(&["A3"]);
        assert_eq!(place(&n, &map(&[]), &rec(), false, "ask", &placed, &left).unwrap(), Placing::Ask(names(&["A3"])));
        assert_eq!(place(&n, &map(&[]), &rec(), false, "add", &placed, &left).unwrap(), go(&["V1", "A1", "A3"], &[("V1", 11), ("A1", 12)], true));
        assert_eq!(place(&n, &map(&[]), &rec(), false, "leave_out", &placed, &left).unwrap(), go(&["V1", "A1"], &[("V1", 11), ("A1", 12)], false));
        // Patched to none: never asked about, never added.
        let none = map(&[("A3", 0)]);
        assert_eq!(place(&n, &none, &rec(), false, "ask", &placed, &left).unwrap(), go(&["V1", "A1"], &[("V1", 11), ("A1", 12)], false));
        assert_eq!(place(&n, &none, &rec(), false, "add", &placed, &left).unwrap(), go(&["V1", "A1"], &[("V1", 11), ("A1", 12)], true));
    }

    #[test]
    fn a_track_dropped_on_takes_the_first_of_its_kind() {
        let n = names(&["V1", "A1", "A2"]);
        assert_eq!(patch_onto(map(&[("A2", 22)]), &n, &rec(), 22), map(&[("A1", 22)]));
        assert_eq!(patch_onto(map(&[]), &n, &rec(), 21), map(&[("V1", 21)]));
        // Off or locked, the track dropped on changes nothing.
        let mut r = rec();
        r[0].locked = true;
        assert_eq!(patch_onto(map(&[]), &n, &r, 21), map(&[]));
        assert_eq!(patch_onto(map(&[]), &n, &rec(), 0), map(&[]));
    }

    #[test]
    fn formats_as_said() {
        assert_eq!(fps((24000, 1001)), "23.976");
        assert_eq!(fps((25, 1)), "25");
        assert_eq!(fps((30000, 1001)), "29.97");
        assert_eq!(describe(Some((1920, 1080)), (25, 1)), "1920×1080 at 25");
        assert_eq!(describe(None, (24, 1)), "no size of its own, at 24");
        assert!(same_rate((24000, 1001), (48000, 2002)) && !same_rate((24, 1), (24000, 1001)));
    }

    #[test]
    fn the_nearest_edit() {
        // Two items joined at 100, a gap, one alone from 300 to 400.
        let edits = edits_of(&[(0, 100), (100, 100), (300, 100)]);
        assert_eq!(edits.iter().copied().collect::<Vec<_>>(), [0, 100, 200, 300, 400]);
        assert_eq!(nearest(&edits, 120), Some(100));
        assert_eq!(nearest(&edits, 150), Some(100)); // as near to two: the earlier
        assert_eq!(nearest(&edits, 9999), Some(400));
        assert_eq!(nearest(&BTreeSet::new(), 0), None);
    }

    #[test]
    fn transition_defaults() {
        let d = TransitionDefaults::of(None);
        assert_eq!((d.kind.as_str(), d.align.as_str(), d.curve.as_str()), ("dissolve", "centre", "equal_power"));
        assert_eq!(length_frames(&d.picture, (24, 1)), 24);
        assert_eq!(length_frames(&d.picture, (24000, 1001)), 24);
        assert_eq!(length_frames(&d.sound, (25, 1)), 6);
        let kept = json!({"kind": "wipe_left", "align": "sideways", "picture": {"seconds": 1.5}, "sound": {"frames": 0}, "curve": "linear", "other": 1});
        let d = TransitionDefaults::of(Some(&kept));
        assert_eq!((d.kind.as_str(), d.align.as_str(), d.curve.as_str()), ("wipe_left", "centre", "linear"));
        assert_eq!(length_frames(&d.picture, (25, 1)), 38); // 37.5: a half to the even frame
        assert_eq!(length_frames(&d.sound, (25, 1)), 1);
        assert_eq!(d.json((25, 1))["picture_frames"], 38);
        assert_eq!([1.0, 1.5, 2.0].map(|s| length_frames(&json!({"seconds": s}), (24000, 1001))), [24, 36, 48]);
    }

    #[test]
    fn untitled_names() {
        let taken: BTreeSet<String> = ["Untitled sequence", "Untitled sequence 2", "Cut"].map(String::from).into();
        assert_eq!(untitled("Untitled sequence", &taken), "Untitled sequence 3");
        assert_eq!(untitled("Untitled sequence", &BTreeSet::new()), "Untitled sequence");
    }

    fn item(props: Value) -> timeline::Item {
        let props: timeline::Props = serde_json::from_value(props).unwrap();
        timeline::Item { id: 1, start: 100 * F, dur: 48 * F, source: timeline::Source::Clip { clip: 9, track: "V1".into() }, source_in: 10 * F, slip: 0, props }
    }

    #[test]
    fn a_speed_key_at_the_speed_playing() {
        // At 100%: a key of 100 at the clip time under the playhead.
        let (keys, s, pct) = speed_key(&item(json!({})), 124 * F).unwrap();
        assert_eq!((s, pct), (34 * F, 100.0));
        assert_eq!(keys, json!({"speed": [{"at": 34 * F, "v": 100.0}]}));
        // At 50%: half as far into the clip, a key of 50.
        let half = item(json!({"editbrain.speed": {"rate": [1, 2]}}));
        let (_, s, pct) = speed_key(&half, 124 * F).unwrap();
        assert_eq!((s, pct), (22 * F, 50.0));
        // Backwards or frozen: refused.
        for rate in [[-1, 1], [0, 1]] {
            let why = speed_key(&item(json!({"editbrain.speed": {"rate": rate}})), 124 * F).unwrap_err().to_string();
            assert_eq!(why, "a ramp goes forwards: take Backwards or the freeze off first");
        }
        // On a ramp already: another key at the ramp's speed there, the first kept.
        let ramp = item(json!({"editbrain.keys": {"speed": [{"at": 10 * F, "v": 100.0}, {"at": 58 * F, "v": 200.0}]}}));
        let (keys, s, pct) = speed_key(&ramp, 110 * F).unwrap();
        assert!(s > 10 * F && s < 58 * F && pct > 100.0 && pct < 200.0, "{s} {pct}");
        assert_eq!(keys["speed"].as_array().unwrap().len(), 3);
    }
}
