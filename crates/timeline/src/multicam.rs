//! Multicam clips: a project object of kind `editbrain.multicam` holding angles, each an
//! existing clip and where it sits against the others (`editbrain.angles`). An item
//! plays a multicam's track ("V1", "A1") like a clip's, from the angle its
//! `editbrain.angle` property names (the first angle without one), so switching angle
//! is an edit to that item. How the angles were synced (timecode, marks, later sound)
//! is only how their offsets were worked out: the offsets are what is kept.

use serde::{Deserialize, Serialize};

use crate::change::Change;
use crate::clip::ClipTrack;
use crate::edit::Applied;
use crate::model::{Id, Item, Project, Source};
use crate::time::Flicks;
use crate::value::Value;
use crate::{Error, Result};

pub const MULTICAM: &str = "editbrain.multicam";
pub const ANGLES: &str = "editbrain.angles";
/// The item property naming the angle an item plays.
pub const ANGLE: &str = "editbrain.angle";
/// A group's fixed place on the event clock: group time 0 is this event time. Set when
/// it is made and never moved, so adding an angle that starts earlier, re-syncing or
/// slipping a source never moves a cut (its items keep their group times).
pub const ORIGIN: &str = "editbrain.event_origin";
/// A group's event range, [start, end] in group time (flicks), if trimmed or split.
pub const RANGE: &str = "editbrain.event_range";
/// A group's audio policy: {"scope": "video" (switching moves picture only, the default)
/// | "audio" | "both", "reference": an angle's name whose sound is the group's, "follow":
/// sound follows picture}.
pub const AUDIO_POLICY: &str = "editbrain.audio_policy";
/// The angle an item with none of its own plays: the first angle when the group was made,
/// kept when the tiles are reordered (so reordering them never changes a cut).
pub const DEFAULT_ANGLE: &str = "editbrain.default_angle";
/// The angle whose sound a group plays and cuts in, when it is not the picture's: an
/// item on a sound track with no angle of its own plays this one. Not set: the sound
/// follows the picture (the default angle).
pub const SOUND_ANGLE: &str = "editbrain.sound_angle";

/// One angle: a clip, and its clip time at the multicam's time 0 (negative for an angle
/// that starts after the multicam does).
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct Angle {
    pub name: String,
    /// A clip (an angle of one clip, lined up by `offset`); 0 for a device's angle.
    #[serde(default, skip_serializing_if = "is_zero")]
    pub clip: Id,
    #[serde(default, skip_serializing_if = "is_zero_flicks")]
    pub offset: Flicks,
    /// A device (syncmap.rs): its clips, each where the sync map puts it on the event
    /// clock, a gap where it wasn't recording.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub device: Option<Id>,
}

fn is_zero(v: &Id) -> bool {
    *v == 0
}

fn is_zero_flicks(v: &Flicks) -> bool {
    *v == 0
}

/// Angles as a property value.
pub fn angles_value(angles: &[Angle]) -> Value {
    serde_json::from_value(serde_json::to_value(angles).expect("angles serialize")).expect("angles are a value")
}

/// Offsets that line the angles up: `points` gives, per angle, the clip time that must
/// fall at the same moment in all of them (a mark, or where a shared timecode falls).
/// The angle starting earliest starts at the multicam's time 0.
pub fn sync_offsets(points: &[Flicks]) -> Vec<Flicks> {
    let latest = points.iter().copied().max().unwrap_or(0);
    points.iter().map(|p| p - latest).collect()
}

impl Project {
    /// A multicam's angles.
    pub fn angles(&self, id: Id) -> Result<Vec<Angle>> {
        let o = self.object(id)?;
        if o.kind != MULTICAM {
            return Err(Error::WrongKind(id, "multicam"));
        }
        match o.props.get(ANGLES) {
            None => Ok(Vec::new()),
            Some(v) => serde_json::to_value(v)
                .and_then(serde_json::from_value)
                .map_err(|e| Error::Invalid(format!("multicam {id}'s {ANGLES} is not a list of angles: {e}"))),
        }
    }

    pub fn is_multicam(&self, id: Id) -> bool {
        self.objects.get(&id).is_some_and(|o| o.kind == MULTICAM)
    }

    /// The angle of multicam `id` called `name`, or its first for None.
    pub fn angle(&self, id: Id, name: Option<&str>) -> Result<Angle> {
        let angles = self.angles(id)?;
        match name {
            Some(n) => angles.into_iter().find(|a| a.name == n).ok_or_else(|| Error::Invalid(format!("multicam {id} has no angle {n:?}"))),
            None => angles.into_iter().next().ok_or_else(|| Error::Invalid(format!("multicam {id} has no angles"))),
        }
    }

    /// The tracks a clip has, or a multicam's: every track any angle's clips have.
    pub fn track_names(&self, clip: Id) -> Result<Vec<String>> {
        if self.is_multicam(clip) {
            let mut names = Vec::new();
            for a in self.angles(clip)? {
                for c in self.angle_clips(&a) {
                    for t in self.clip_tracks(c)? {
                        if !names.contains(&t.name) {
                            names.push(t.name);
                        }
                    }
                }
            }
            return Ok(names);
        }
        Ok(self.clip_tracks(clip)?.into_iter().map(|t| t.name).collect())
    }

    /// Every clip an angle can play: its clip, or its device's clips.
    pub fn angle_clips(&self, a: &Angle) -> Vec<Id> {
        match a.device {
            Some(d) => self.device_clips(d).into_iter().map(|(c, _)| c).collect(),
            None => vec![a.clip],
        }
    }

    /// A multicam's fixed origin on the event clock (0 if it has none: one of clips).
    pub fn event_origin(&self, id: Id) -> Flicks {
        match self.objects.get(&id).and_then(|o| o.props.get(ORIGIN)) {
            Some(Value::Int(t)) => *t,
            _ => 0,
        }
    }

    /// Where angle `a` of multicam `mc` plays at group time `g`: the clip, and the offset
    /// from group time to that clip's time there (clip time = group time + offset). A
    /// device's angle takes the clip that started latest at or before that moment (the
    /// first one before any), on its sync line at `g`: so each cut is re-anchored where it
    /// starts and drift never builds up across cuts.
    pub fn angle_at(&self, mc: Id, a: &Angle, g: Flicks) -> Result<(Id, Flicks)> {
        let Some(d) = a.device else { return Ok((a.clip, a.offset)) };
        let e = self.event_origin(mc) + g;
        let clips = self.device_clips(d);
        let (clip, s) = clips
            .iter()
            .rev()
            .find(|(_, s)| s.offset <= e)
            .or_else(|| clips.first())
            .cloned()
            .ok_or_else(|| Error::Invalid(format!("angle {} has no clips on the event clock", a.name)))?;
        Ok((clip, s.clip_time(e) - g))
    }

    /// The angle whose sound group `mc` plays apart from its picture (SOUND_ANGLE), if
    /// one is set and the group still has it.
    pub fn sound_angle(&self, mc: Id) -> Option<String> {
        match self.objects.get(&mc)?.props.get(SOUND_ANGLE) {
            Some(Value::Text(t)) if self.angles(mc).ok()?.iter().any(|a| &a.name == t) => Some(t.clone()),
            _ => None,
        }
    }

    fn item_angle(&self, item: &Item, mc: Id) -> Result<Angle> {
        let group = self.objects.get(&mc);
        let sound = matches!(&item.source, Source::Clip { track, .. } if track.starts_with('A'));
        let own = item.props.get(ANGLE);
        // A sound track's piece with no angle of its own: the group's sound angle, if it
        // has one that is still an angle of it.
        let chosen = if own.is_none() && sound { self.sound_angle(mc) } else { None };
        let name = match own.or_else(|| group.and_then(|o| o.props.get(DEFAULT_ANGLE))) {
            _ if chosen.is_some() => chosen.as_deref(),
            Some(Value::Text(t)) => Some(t.as_str()),
            _ => None,
        };
        self.angle(mc, name)
    }

    /// What an item plays: (media key, channel, offset from the item's source time to the
    /// media's), through a multicam's angle (at the item's in point) where it plays one.
    pub fn resolve_item(&self, item: &Item) -> Result<Option<(String, u32, Flicks)>> {
        match &item.source {
            Source::Clip { clip, track } if self.is_multicam(*clip) => {
                let a = self.item_angle(item, *clip)?;
                let (c, offset) = self.angle_at(*clip, &a, item.source_in)?;
                let r = self.resolve(&Source::Clip { clip: c, track: track.clone() })?;
                Ok(r.map(|(media, channel, o)| (media, channel, o + offset)))
            }
            s => self.resolve(s),
        }
    }

    /// For an item playing a multicam: the clip its angle plays at its in point, the
    /// offset from the item's (group) time to that clip's time, and the angle's name. What
    /// export flattens it to; None for any other item.
    pub fn item_angle_clip(&self, item: &Item) -> Result<Option<(Id, Flicks, String)>> {
        match &item.source {
            Source::Clip { clip, .. } if self.is_multicam(*clip) => {
                let a = self.item_angle(item, *clip)?;
                let (c, offset) = self.angle_at(*clip, &a, item.source_in)?;
                Ok(Some((c, offset, a.name)))
            }
            _ => Ok(None),
        }
    }

    /// The clip track an item plays (through a multicam's angle where it plays one).
    pub fn item_track(&self, item: &Item) -> Result<Option<ClipTrack>> {
        match &item.source {
            Source::Clip { clip, track } => {
                let clip = if self.is_multicam(*clip) {
                    let a = self.item_angle(item, *clip)?;
                    self.angle_at(*clip, &a, item.source_in)?.0
                } else {
                    *clip
                };
                Ok(self.clip_tracks(clip)?.into_iter().find(|t| t.name == *track))
            }
            _ => Ok(None),
        }
    }

    /// Switch item `id`, which plays a multicam, to `angle`: from `at` on when `at` falls
    /// inside it (splitting it there), else all of it. Returns the item now playing the
    /// angle. One edit.
    pub fn switch_angle(&mut self, id: Id, angle: &str, at: Option<Flicks>) -> Result<(Id, Applied)> {
        let (t, item) = self.item(id)?;
        let (track, item) = (t.id, item.clone());
        let Source::Clip { clip, .. } = item.source else {
            return Err(Error::Invalid(format!("item {id} does not play a multicam")));
        };
        self.angle(clip, Some(angle))?;
        let at = at.filter(|&t| t > item.start && t < item.end());
        let mut on = id;
        let applied = crate::edit::run(self, |e| {
            let mut whole = item.clone();
            if let Some(t) = at {
                let right = Item { id: e.alloc(), start: t, dur: item.end() - t, source_in: item.source_at(t), ..item.clone() };
                e.apply(Change::RemoveItem { track, item: item.clone() })?;
                e.apply(Change::AddItem { track, item: Item { dur: t - item.start, ..item.clone() } })?;
                on = right.id;
                whole = right;
            } else {
                e.apply(Change::RemoveItem { track, item: item.clone() })?;
            }
            whole.props.insert(ANGLE.into(), Value::Text(angle.into()));
            e.apply(Change::AddItem { track, item: whole })
        })?;
        Ok((on, applied))
    }

    fn set_angles(&mut self, id: Id, angles: &[Angle]) -> Result<Applied> {
        let v = angles_value(angles);
        crate::edit::run(self, |e| e.apply(Change::SetProp { target: id, key: ANGLES.into(), value: Some(v) }))
    }

    /// A multicam group made of devices' angles, `origin` its time 0 on the event clock.
    pub fn add_group(&mut self, name: &str, angles: &[(String, Id)], origin: Flicks, mut props: crate::value::Props) -> Result<(Id, Applied)> {
        let mut seen = Vec::new();
        for (n, d) in angles {
            if !self.is_device(*d) {
                return Err(Error::WrongKind(*d, "device"));
            }
            if seen.contains(n) {
                return Err(Error::Invalid(format!("two angles are called {n}")));
            }
            seen.push(n.clone());
        }
        let list: Vec<Angle> = angles.iter().map(|(n, d)| Angle { name: n.clone(), clip: 0, offset: 0, device: Some(*d) }).collect();
        props.insert("editbrain.name".into(), Value::Text(name.into()));
        props.insert(ANGLES.into(), angles_value(&list));
        props.insert(ORIGIN.into(), Value::Int(origin));
        self.add_object(MULTICAM, props)
    }

    /// Device `device` added to group `id` as angle `name` (the device's own name if
    /// empty), last in the tile order. No cut moves: the group's origin stays.
    pub fn add_angle(&mut self, id: Id, device: Id, name: &str) -> Result<Applied> {
        let mut angles = self.angles(id)?;
        if !self.is_device(device) {
            return Err(Error::WrongKind(device, "device"));
        }
        if angles.iter().any(|a| a.device == Some(device)) {
            return Err(Error::Invalid(format!("device {device} is an angle of this group already")));
        }
        let name = if name.is_empty() {
            match self.object(device)?.props.get("editbrain.name") {
                Some(Value::Text(t)) => t.clone(),
                _ => format!("{}", (b'A' + angles.len() as u8 % 26) as char),
            }
        } else {
            name.to_string()
        };
        if angles.iter().any(|a| a.name == name) {
            return Err(Error::Invalid(format!("the group has an angle called {name} already")));
        }
        angles.push(Angle { name, clip: 0, offset: 0, device: Some(device) });
        self.set_angles(id, &angles)
    }

    /// Angle `name` taken out of group `id`. Items playing it stay where they are and say
    /// they have lost their angle (they play nothing until switched), never silently.
    pub fn remove_angle(&mut self, id: Id, name: &str) -> Result<Applied> {
        let mut angles = self.angles(id)?;
        let before = angles.len();
        angles.retain(|a| a.name != name);
        if angles.len() == before {
            return Err(Error::Invalid(format!("multicam {id} has no angle {name:?}")));
        }
        self.set_angles(id, &angles)
    }

    /// Group `id`'s angles put in the order `names` (the tiles' order); every angle once.
    pub fn set_angle_order(&mut self, id: Id, names: &[String]) -> Result<Applied> {
        let angles = self.angles(id)?;
        if names.len() != angles.len() || angles.iter().any(|a| !names.contains(&a.name)) {
            return Err(Error::Invalid(format!("name every angle once: {}", angles.iter().map(|a| a.name.as_str()).collect::<Vec<_>>().join(", "))));
        }
        let ordered: Vec<Angle> = names.iter().map(|n| angles.iter().find(|a| &a.name == n).cloned().expect("named")).collect();
        let keep = match self.object(id)?.props.get(DEFAULT_ANGLE) {
            Some(_) => None,
            None => angles.first().map(|a| Value::Text(a.name.clone())),
        };
        let v = angles_value(&ordered);
        crate::edit::run(self, |e| {
            if let Some(k) = keep {
                e.apply(Change::SetProp { target: id, key: DEFAULT_ANGLE.into(), value: Some(k) })?;
            }
            e.apply(Change::SetProp { target: id, key: ANGLES.into(), value: Some(v) })
        })
    }

    /// Group `id`'s audio policy set (see AUDIO_POLICY).
    pub fn set_audio_policy(&mut self, id: Id, policy: Value) -> Result<Applied> {
        self.angles(id)?;
        if let Value::Map(m) = &policy {
            if let Some(Value::Text(sc)) = m.get("scope")
                && !matches!(sc.as_str(), "video" | "audio" | "both")
            {
                return Err(Error::Invalid(format!("an audio policy's scope is video, audio or both, not {sc:?}")));
            }
            if let Some(Value::Text(r)) = m.get("reference")
                && !self.angles(id)?.iter().any(|a| &a.name == r)
            {
                return Err(Error::Invalid(format!("the group has no angle {r:?} to take its sound from")));
            }
        } else {
            return Err(Error::Invalid("an audio policy is a map: {\"scope\", \"reference\", \"follow\"}".into()));
        }
        crate::edit::run(self, |e| e.apply(Change::SetProp { target: id, key: AUDIO_POLICY.into(), value: Some(policy) }))
    }

    /// Group `id`'s event range set to [start, end] in group time (trimmed or extended).
    /// Items keep their group times.
    pub fn set_event_range(&mut self, id: Id, start: Flicks, end: Flicks) -> Result<Applied> {
        self.angles(id)?;
        if end <= start {
            return Err(Error::Invalid("an event range ends after it starts".into()));
        }
        crate::edit::run(self, |e| e.apply(Change::SetProp { target: id, key: RANGE.into(), value: Some(Value::List(vec![Value::Int(start), Value::Int(end)])) }))
    }

    /// Group `id` split at group time `at`: a new group with the same angles from there
    /// on (its origin `at` later), the old one ending there; items playing the old one
    /// from `at` on moved onto the new one at the same moment, so nothing on any timeline
    /// moves or changes. Returns the new group. One edit.
    pub fn split_group(&mut self, id: Id, at: Flicks) -> Result<(Id, Applied)> {
        let o = self.object(id)?.clone();
        self.angles(id)?;
        let (start, end) = match o.props.get(RANGE) {
            Some(Value::List(r)) if r.len() == 2 => {
                let int = |v: &Value, d| if let Value::Int(n) = v { *n } else { d };
                (int(&r[0], Flicks::MIN), int(&r[1], Flicks::MAX))
            }
            _ => (Flicks::MIN, Flicks::MAX),
        };
        if at <= start || at >= end {
            return Err(Error::Invalid("split a group inside its event range".into()));
        }
        let new = self.alloc();
        let mut props = o.props.clone();
        props.insert(ORIGIN.into(), Value::Int(self.event_origin(id) + at));
        if end != Flicks::MAX {
            props.insert(RANGE.into(), Value::List(vec![Value::Int(0), Value::Int(end - at)]));
        } else {
            props.remove(RANGE);
        }
        if let Some(Value::Text(n)) = o.props.get("editbrain.name") {
            props.insert("editbrain.name".into(), Value::Text(format!("{n} (2)")));
        }
        let moves: Vec<(Id, Item)> = self
            .sequences
            .values()
            .flat_map(|s| s.tracks.iter())
            .flat_map(|t| t.items.iter().map(move |i| (t.id, i.clone())))
            .filter(|(_, i)| matches!(&i.source, Source::Clip { clip, .. } if *clip == id) && i.source_in >= at)
            .collect();
        let first_end = if start == Flicks::MIN { 0 } else { start };
        let applied = crate::edit::run(self, |e| {
            e.apply(Change::AddObject(crate::model::Object { id: new, kind: MULTICAM.into(), props: props.clone() }))?;
            e.apply(Change::SetProp { target: id, key: RANGE.into(), value: Some(Value::List(vec![Value::Int(first_end), Value::Int(at)])) })?;
            for (track, item) in &moves {
                e.apply(Change::RemoveItem { track: *track, item: item.clone() })?;
                let Source::Clip { track: name, .. } = &item.source else { continue };
                e.apply(Change::AddItem {
                    track: *track,
                    item: Item { source: Source::Clip { clip: new, track: name.clone() }, source_in: item.source_in - at, ..item.clone() },
                })?;
            }
            Ok(())
        })?;
        Ok((new, applied))
    }

    /// A multicam group from clips, each `(clip, angle name, event time of its time 0)`,
    /// lined up by `method`: each clip given a device (named after its angle, unless it has
    /// one), its sync entry (unless locked), and a group of those devices whose origin is
    /// the earliest start. One edit; returns the group.
    pub fn add_multicam_clips(&mut self, name: &str, angles: &[(Id, String, Flicks)], method: &str, props: crate::value::Props) -> Result<(Id, Applied)> {
        self.add_multicam_rated(name, angles, &[], method, props)
    }

    /// As add_multicam_clips, each angle's clock rate against the event clock in `rates`
    /// (1.0 for one not given: a match by sound gives each its drift).
    ///
    /// The angles are what was chosen, so each clip is an angle of its own: one sharing
    /// a device with an earlier angle (two cameras told apart by nothing but their
    /// folder) is given a device of its own. And the alignment is what was asked for:
    /// only the clip the others are placed against keeps its entry, a locked one too.
    /// The group is listed in every bin its first angle's clip is in, right after it.
    pub fn add_multicam_rated(&mut self, name: &str, angles: &[(Id, String, Flicks)], rates: &[f64], method: &str, mut props: crate::value::Props) -> Result<(Id, Applied)> {
        use crate::syncmap::{DEVICE, SYNC, SyncEntry, to_value};
        if angles.is_empty() {
            return Err(Error::Invalid("a multicam needs at least one angle".into()));
        }
        let mut devices: Vec<Option<Id>> = Vec::new();
        for (i, (clip, n, _)) in angles.iter().enumerate() {
            let tracks = self.clip_tracks(*clip)?;
            if tracks.is_empty() {
                return Err(Error::Invalid(format!("clip {clip} has no tracks")));
            }
            if angles[..i].iter().any(|a| a.0 == *clip) {
                return Err(Error::Invalid(format!("angle {n}'s clip is another angle's too: one angle a clip")));
            }
            let d = self.device_of(*clip).filter(|d| !devices.contains(&Some(*d)));
            devices.push(d);
        }
        // Clips already on the event clock: the new alignment is put in that clock, the
        // first with a place (a locked one first) keeping it and the rest placed against
        // it, so groups already made from them stay right (a re-sync, not a new clock).
        let existing: Vec<Option<SyncEntry>> = angles.iter().map(|(c, _, _)| self.sync_entry(*c).ok().flatten()).collect();
        let anchored = existing.iter().position(|s| s.as_ref().is_some_and(|s| s.locked)).or_else(|| existing.iter().position(|s| s.is_some()));
        let anchor = anchored.map(|i| existing[i].as_ref().expect("some").offset - angles[i].2).unwrap_or(0);
        let angles: Vec<(Id, String, Flicks)> = angles.iter().map(|(c, n, o)| (*c, n.clone(), o + anchor)).collect();
        let angles = &angles[..];
        let origin = angles.iter().map(|a| a.2).min().unwrap_or(0);
        let mut made = Vec::new();
        for ((clip, n, _), d) in angles.iter().zip(&devices) {
            made.push(match d {
                Some(d) => (*d, None),
                None => {
                    let kind = if self.clip_tracks(*clip)?.iter().any(|t| t.name.starts_with('V')) { "camera" } else { "recorder" };
                    let mut dp = crate::value::Props::new();
                    dp.insert("editbrain.name".into(), Value::Text(n.clone()));
                    dp.insert("editbrain.device_kind".into(), Value::Text(kind.into()));
                    (self.alloc(), Some(dp))
                }
            });
        }
        let group = self.alloc();
        let list: Vec<Angle> = angles.iter().zip(&made).map(|((_, n, _), (d, _))| Angle { name: n.clone(), clip: 0, offset: 0, device: Some(*d) }).collect();
        props.insert("editbrain.name".into(), Value::Text(name.into()));
        props.insert(ANGLES.into(), angles_value(&list));
        props.insert(ORIGIN.into(), Value::Int(origin));
        let entries: Vec<(Id, Option<SyncEntry>)> = angles
            .iter()
            .enumerate()
            .map(|(i, (clip, _, off))| {
                if anchored == Some(i) {
                    return (*clip, None);
                }
                let mut e = SyncEntry::new(*off, method, 1.0);
                e.rate = rates.get(i).copied().filter(|r| *r > 0.0).unwrap_or(1.0);
                e.locked = existing[i].as_ref().is_some_and(|s| s.locked);
                (*clip, Some(e))
            })
            .collect();
        let filed = self.filed_beside(&[(angles[0].0, group)]);
        let applied = crate::edit::run(self, |e| {
            for ((clip, _, _), (d, dp)) in angles.iter().zip(&made) {
                if let Some(dp) = dp {
                    e.apply(Change::AddObject(crate::model::Object { id: *d, kind: DEVICE.into(), props: dp.clone() }))?;
                    e.apply(Change::SetProp { target: *clip, key: DEVICE.into(), value: Some(Value::Int(*d as i64)) })?;
                }
            }
            for (clip, s) in &entries {
                if let Some(s) = s {
                    e.apply(Change::SetProp { target: *clip, key: SYNC.into(), value: Some(to_value(s)) })?;
                }
            }
            e.apply(Change::AddObject(crate::model::Object { id: group, kind: MULTICAM.into(), props: props.clone() }))?;
            for c in &filed {
                e.apply(c.clone())?;
            }
            Ok(())
        })?;
        Ok((group, applied))
    }

    /// The changes that list each `new` object in every bin listing its `beside`, right
    /// after it (several into one bin: each after its own).
    pub fn filed_beside(&self, pairs: &[(Id, Id)]) -> Vec<Change> {
        use crate::media_use::CONTENTS;
        let is = |v: &Value, id: Id| matches!(v, Value::Int(i) if *i as Id == id);
        let mut lists: std::collections::BTreeMap<Id, Vec<Value>> = Default::default();
        for &(beside, new) in pairs {
            for o in self.objects.values() {
                let Some(Value::List(l)) = o.props.get(CONTENTS) else { continue };
                let l = lists.get(&o.id).unwrap_or(l);
                let Some(at) = l.iter().position(|v| is(v, beside)) else { continue };
                if l.iter().any(|v| is(v, new)) {
                    continue;
                }
                let mut l = l.clone();
                l.insert(at + 1, Value::Int(new as i64));
                lists.insert(o.id, l);
            }
        }
        lists.into_iter().map(|(bin, l)| Change::SetProp { target: bin, key: CONTENTS.into(), value: Some(Value::List(l)) }).collect()
    }

    /// The tracks of sequence `seq` a switch of `scope` ("video", "audio" or "both")
    /// touches: its picture tracks, its sound tracks, or both.
    fn scope_tracks(&self, seq: Id, scope: &str) -> Result<Vec<Id>> {
        let s = self.sequence(seq)?;
        // "tracks:<id>,<id>…": those tracks and no others (the ones whose selectors are on).
        if let Some(list) = scope.strip_prefix("tracks:") {
            let ids: Vec<Id> = list.split(',').filter(|x| !x.trim().is_empty()).map(|x| x.trim().parse::<Id>().map_err(|_| Error::Invalid(format!("{x:?} in a scope is not a track's id")))).collect::<Result<_>>()?;
            return Ok(s.tracks.iter().filter(|t| ids.contains(&t.id)).map(|t| t.id).collect());
        }
        let (v, a) = match scope {
            "video" | "" => (true, false),
            "audio" => (false, true),
            "both" => (true, true),
            other => return Err(Error::Invalid(format!("a scope is video, audio, both or tracks:<ids>, not {other:?}"))),
        };
        Ok(s.tracks
            .iter()
            .filter(|t| (v && t.kind == crate::model::TrackKind::Video) || (a && t.kind == crate::model::TrackKind::Audio))
            .map(|t| t.id)
            .collect())
    }

    fn plays_multicam(&self, i: &Item) -> bool {
        matches!(&i.source, Source::Clip { clip, .. } if self.is_multicam(*clip))
    }

    /// Cut sequence `seq` at `at` and switch to angle `angle` from there, on every track
    /// of `scope` whose piece at `at` plays a multicam (which has that angle): one edit.
    /// At a piece's start it is switched whole, with no cut. Pieces that play no multicam
    /// are left alone; none at all is refused.
    pub fn cut_and_switch(&mut self, seq: Id, at: Flicks, angle: &str, scope: &str) -> Result<Applied> {
        self.switch_range(seq, at, None, angle, scope)
    }

    /// Every multicam piece of sequence `seq` from `from` to `to` (None: to the end of the
    /// piece at `from`) on the tracks of `scope` switched to `angle`, cut at `from` and `to`
    /// where they fall inside pieces: one edit. Pieces that play no multicam, or one
    /// without that angle, are skipped, not refused; none switched at all is refused.
    pub fn switch_range(&mut self, seq: Id, from: Flicks, to: Option<Flicks>, angle: &str, scope: &str) -> Result<Applied> {
        let tracks = self.scope_tracks(seq, scope)?;
        let mut plan: Vec<(Id, Item)> = Vec::new();
        for t in &tracks {
            let track = self.track(*t)?;
            for i in &track.items {
                let hit = match to {
                    None => i.start <= from && from < i.end(),
                    Some(to) => i.start < to && from < i.end(),
                };
                if hit && self.plays_multicam(i) {
                    let Source::Clip { clip, .. } = &i.source else { continue };
                    if self.angles(*clip)?.iter().any(|a| a.name == angle) {
                        plan.push((*t, i.clone()));
                    }
                }
            }
        }
        if plan.is_empty() {
            return Err(Error::Invalid(format!("nothing there plays a multicam with an angle {angle:?}")));
        }
        crate::edit::run(self, |e| {
            for (track, item) in &plan {
                let a = from.max(item.start);
                let b = to.map_or(item.end(), |t| t.min(item.end()));
                e.apply(Change::RemoveItem { track: *track, item: item.clone() })?;
                if a > item.start {
                    e.apply(Change::AddItem { track: *track, item: Item { dur: a - item.start, ..item.clone() } })?;
                }
                let mut mid = Item { id: if a > item.start { e.alloc() } else { item.id }, start: a, dur: b - a, source_in: item.source_at(a), ..item.clone() };
                mid.props.insert(ANGLE.into(), Value::Text(angle.into()));
                e.apply(Change::AddItem { track: *track, item: mid })?;
                if b < item.end() {
                    let id = e.alloc();
                    e.apply(Change::AddItem { track: *track, item: Item { id, start: b, dur: item.end() - b, source_in: item.source_at(b), ..item.clone() } })?;
                }
            }
            Ok(())
        })
    }

    /// The multicam pieces of sequence `seq` cut at `at` on the tracks of `scope`, each
    /// side keeping its angle (a punch-in's edges): one edit; nothing to cut is no edit.
    pub fn cut_multicam(&mut self, seq: Id, at: Flicks, scope: &str) -> Result<Applied> {
        let tracks = self.scope_tracks(seq, scope)?;
        let mut plan = Vec::new();
        for t in &tracks {
            for i in &self.track(*t)?.items {
                if i.start < at && at < i.end() && self.plays_multicam(i) {
                    plan.push((*t, i.clone()));
                }
            }
        }
        crate::edit::run(self, |e| {
            for (track, item) in &plan {
                e.apply(Change::RemoveItem { track: *track, item: item.clone() })?;
                e.apply(Change::AddItem { track: *track, item: Item { dur: at - item.start, ..item.clone() } })?;
                let id = e.alloc();
                e.apply(Change::AddItem { track: *track, item: Item { id, start: at, dur: item.end() - at, source_in: item.source_at(at), ..item.clone() } })?;
            }
            Ok(())
        })
    }

    /// Which angle each stretch of sequence `seq`'s first track of `scope` plays, as
    /// (start, end, angle) runs of its multicam pieces: a take's shape, for comparing.
    pub fn angle_runs(&self, seq: Id, scope: &str) -> Result<Vec<(Flicks, Flicks, String)>> {
        let Some(t) = self.scope_tracks(seq, scope)?.first().copied() else { return Ok(Vec::new()) };
        let mut out: Vec<(Flicks, Flicks, String)> = Vec::new();
        for i in &self.track(t)?.items {
            let Source::Clip { clip, .. } = &i.source else { continue };
            if !self.is_multicam(*clip) {
                continue;
            }
            let name = self.item_angle(i, *clip).map(|a| a.name).unwrap_or_default();
            match out.last_mut() {
                Some(l) if l.1 == i.start && l.2 == name => l.1 = i.end(),
                _ => out.push((i.start, i.end(), name)),
            }
        }
        Ok(out)
    }
}
