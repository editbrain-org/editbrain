//! The small reversible changes every edit is made of. Applying one returns its
//! inverse; undo applies the inverses in reverse order. A change that would break the
//! timeline (overlapping items, a missing object) is refused and changes nothing.

use serde::{Deserialize, Serialize};

use crate::model::{Annotation, Id, Item, Loc, Object, Project, Relationship, Sequence, Source, Track, TrackKind};
use crate::time::{self, Flicks};
use crate::value::Value;
use crate::{Error, Result};

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub enum Change {
    /// A sequence with no tracks.
    AddSequence(Sequence),
    RemoveSequence(Sequence),
    /// An empty track, at `index` in its sequence's track list.
    AddTrack {
        sequence: Id,
        index: usize,
        track: Track,
    },
    RemoveTrack {
        sequence: Id,
        index: usize,
        track: Track,
    },
    /// A track's name: its label ("V2") until it is given one of its own.
    RenameTrack {
        sequence: Id,
        track: Id,
        name: String,
    },
    /// A track's number among those of its kind (closing a gap, or making room).
    RenumberTrack {
        sequence: Id,
        track: Id,
        number: u32,
    },
    AddItem {
        track: Id,
        item: Item,
    },
    RemoveItem {
        track: Id,
        item: Item,
    },
    /// Move everything on the track from `from` on by `delta`: its items, and the
    /// annotations on the track itself, but for those in `held`. Moving earlier, the
    /// annotations in the stretch closed up (`[from + delta, from)`) stay where they are,
    /// and the change that undoes it holds them: by where they are then they can't be
    /// told from the ones that moved in beside them.
    Shift {
        track: Id,
        from: Flicks,
        delta: Flicks,
        #[serde(default, skip_serializing_if = "Vec::is_empty")]
        held: Vec<Id>,
    },
    /// A sequence's frame rate, changed only while nothing is on its tracks: items are
    /// on its frame grid, and a new grid would move them.
    SetRate {
        sequence: Id,
        rate: (i64, i64),
    },
    /// Set (Some) or remove (None) a property.
    SetProp {
        target: Id,
        key: String,
        value: Option<Value>,
    },
    AddRelationship(Relationship),
    RemoveRelationship(Relationship),
    AddAnnotation(Annotation),
    RemoveAnnotation(Annotation),
    /// An object of any kind (a clip, a bin, a folder...).
    AddObject(Object),
    /// Refused while an annotation is on it, an item plays it or a multicam holds it.
    RemoveObject(Object),
}

fn invalid<T>(msg: String) -> Result<T> {
    Err(Error::Invalid(msg))
}

impl Project {
    /// Objects removed one after another, as `apply(RemoveObject)` each would, with what
    /// may still use one (an annotation on it, an item playing it, a multicam holding it
    /// as an angle, a subclip of it) worked out once for them all, then kept as each goes:
    /// letting go of a project's bins checked the whole project for each of its clips
    /// (a feature reel's 3,905: 3.3 s on one machine, half a minute on another).
    /// Each result is what `apply` would have given.
    pub fn remove_objects(&mut self, objs: Vec<Object>) -> Vec<Result<Change>> {
        self.remove_objects_where(objs, None)
    }

    /// `remove_objects`, with `still_played` saying whether a clip is played by an item
    /// still here, for a caller that keeps that (which sequences play each clip): every
    /// sequence's items are then not gone through, which on a feature with hundreds of
    /// sequences read was most of the time a few bins took to leave memory.
    pub fn remove_objects_where(&mut self, objs: Vec<Object>, still_played: Option<&dyn Fn(Id) -> bool>) -> Vec<Result<Change>> {
        use std::collections::{HashMap, HashSet};
        let annotated: HashMap<Id, Id> = self.annotations.values().map(|a| (a.target, a.id)).collect();
        let mut played: HashMap<Id, Id> = HashMap::new();
        if still_played.is_none() {
            for i in self.sequences.values().flat_map(|s| &s.tracks).flat_map(|t| &t.items) {
                if let Source::Clip { clip, .. } = &i.source {
                    played.entry(*clip).or_insert(i.id);
                }
            }
        }
        // Each multicam's angle clips, and how many multicams hold each clip.
        let devices = self.devices_clips();
        let mut angle_clips: HashMap<Id, Vec<Id>> = HashMap::new();
        let mut held: HashMap<Id, Vec<Id>> = HashMap::new();
        for m in self.objects.values().filter(|m| m.kind == crate::multicam::MULTICAM) {
            // Angles are read where they lie (a converted show has a group for every
            // multicamera take, and making each one's list of angles to ask it was most of
            // what a bin's leaving memory cost); a camera's clips come from what the
            // project keeps of them.
            let mut clips: Vec<Id> = Vec::new();
            let mut read = true;
            match m.props.get(crate::multicam::ANGLES) {
                None => {}
                Some(Value::List(list)) => {
                    for a in list {
                        let Value::Map(a) = a else {
                            read = false;
                            break;
                        };
                        match a.get("device") {
                            Some(Value::Int(d)) => clips.extend(devices.get(&(*d as Id)).into_iter().flatten().map(|(c, _)| *c)),
                            None | Some(Value::Null) => clips.push(match a.get("clip") {
                                Some(Value::Int(c)) => *c as Id,
                                _ => 0,
                            }),
                            _ => {
                                read = false;
                                break;
                            }
                        }
                    }
                }
                _ => read = false,
            }
            if !read {
                clips = self.angles(m.id).map(|a| a.iter().flat_map(|a| self.angle_clips(a)).collect()).unwrap_or_default();
            }
            for &c in &clips {
                held.entry(c).or_default().push(m.id);
            }
            angle_clips.insert(m.id, clips);
        }
        let parent = |o: &Object| match o.props.get(crate::clip::SUBCLIP_OF) {
            Some(Value::Int(i)) => Some(*i as Id),
            _ => None,
        };
        let mut subclips: HashMap<Id, Vec<Id>> = HashMap::new();
        for o in self.objects.values() {
            if let Some(p) = parent(o) {
                subclips.entry(p).or_default().push(o.id);
            }
        }
        let mut gone: HashSet<Id> = HashSet::new();
        let mut out = Vec::with_capacity(objs.len());
        for o in objs {
            if !self.objects.contains_key(&o.id) {
                out.push(Err(Error::NotFound(o.id)));
                continue;
            }
            if let Some(a) = annotated.get(&o.id) {
                out.push(invalid(format!("object {} still has annotation {a} on it", o.id)));
                continue;
            }
            if let Some(i) = played.get(&o.id) {
                out.push(invalid(format!("clip {} is still played by item {i}", o.id)));
                continue;
            }
            if still_played.is_some_and(|f| f(o.id)) {
                out.push(invalid(format!("clip {} is still played by a sequence", o.id)));
                continue;
            }
            if let Some(m) = held.get(&o.id).and_then(|ms| ms.iter().find(|m| !gone.contains(m))) {
                out.push(invalid(format!("clip {} is still an angle of multicam {m}", o.id)));
                continue;
            }
            if let Some(s) = subclips.get(&o.id).and_then(|ss| ss.iter().find(|s| !gone.contains(s))) {
                out.push(invalid(format!("clip {} still has subclip {s}", o.id)));
                continue;
            }
            let cur = self.objects.remove(&o.id).expect("checked");
            self.index.remove(&o.id);
            self.forget_devices();
            gone.insert(o.id);
            out.push(Ok(Change::AddObject(cur)));
        }
        out
    }

    /// Apply one change; returns its inverse.
    pub fn apply(&mut self, c: Change) -> Result<Change> {
        // Anything that changes an object may change which clips a device has.
        if matches!(c, Change::AddObject(_) | Change::RemoveObject(_) | Change::SetProp { .. }) {
            self.forget_devices();
        }
        Ok(match c {
            Change::AddSequence(s) => {
                if !s.tracks.is_empty() {
                    return invalid("a sequence is added empty; add its tracks after".into());
                }
                if time::frame_flicks(s.rate.0, s.rate.1).is_none() {
                    return invalid(format!(
                        "frame rate {}/{} is not a whole number of flicks a frame",
                        s.rate.0, s.rate.1
                    ));
                }
                self.claim(s.id, Loc::Sequence)?;
                let mut s = s;
                // One name: a sequence renamed (its editbrain.name) is called that
                // everywhere, a project saved before this tidied as it loads.
                if let Some(Value::Text(n)) = s.props.get(crate::media_use::NAME)
                    && !n.is_empty()
                {
                    s.name = n.clone();
                }
                self.sequences.insert(s.id, s.clone());
                Change::RemoveSequence(s)
            }
            Change::RemoveSequence(s) => {
                let cur = self.sequence(s.id)?;
                if !cur.tracks.is_empty() {
                    return invalid(format!("sequence {} still has tracks", s.id));
                }
                let cur = self.sequences.remove(&s.id).unwrap();
                self.index.remove(&s.id);
                Change::AddSequence(cur)
            }
            Change::AddTrack {
                sequence,
                index,
                mut track,
            } => {
                if track.number == 0 {
                    // Saved before numbers were kept: its label's, else the next one up.
                    self.unnumbered = true;
                    let s = self.sequence(sequence)?;
                    let taken = |n: u32| s.tracks.iter().any(|t| t.kind == track.kind && t.number == n);
                    track.number = match crate::model::label_number(&track.name) {
                        Some((k, n)) if k == track.kind && !taken(n) => n,
                        _ => s.tracks.iter().filter(|t| t.kind == track.kind).map(|t| t.number).max().unwrap_or(0) + 1,
                    };
                }
                if !track.items.is_empty() {
                    return invalid("a track is added empty; add its items after".into());
                }
                let n = self.sequence(sequence)?.tracks.len();
                if index > n {
                    return invalid(format!(
                        "track index {index} is past the {n} tracks of sequence {sequence}"
                    ));
                }
                self.claim(track.id, Loc::Track(sequence))?;
                self.sequences
                    .get_mut(&sequence)
                    .unwrap()
                    .tracks
                    .insert(index, track.clone());
                Change::RemoveTrack {
                    sequence,
                    index,
                    track,
                }
            }
            Change::RemoveTrack {
                sequence,
                index,
                track,
            } => {
                let s = self.sequence(sequence)?;
                match s.tracks.get(index) {
                    Some(t) if t.id == track.id && t.items.is_empty() => {}
                    Some(t) if t.id == track.id => {
                        return invalid(format!("track {} still has items", track.id));
                    }
                    _ => {
                        return invalid(format!(
                            "track {} is not at index {index} of sequence {sequence}",
                            track.id
                        ));
                    }
                }
                let cur = self
                    .sequences
                    .get_mut(&sequence)
                    .unwrap()
                    .tracks
                    .remove(index);
                self.index.remove(&cur.id);
                Change::AddTrack {
                    sequence,
                    index,
                    track: cur,
                }
            }
            Change::RenameTrack { sequence, track, name } => {
                if self.track_sequence(track)? != sequence {
                    return invalid(format!("track {track} is not in sequence {sequence}"));
                }
                let t = self.track_mut(track)?;
                let was = std::mem::replace(&mut t.name, name);
                Change::RenameTrack { sequence, track, name: was }
            }
            Change::RenumberTrack { sequence, track, number } => {
                if self.track_sequence(track)? != sequence {
                    return invalid(format!("track {track} is not in sequence {sequence}"));
                }
                if number == 0 {
                    return invalid("a track's number is 1 or more".into());
                }
                let t = self.track_mut(track)?;
                let was = std::mem::replace(&mut t.number, number);
                Change::RenumberTrack { sequence, track, number: was }
            }
            Change::AddItem { track, item } => {
                self.check_item(track, &item)?;
                self.claim(item.id, Loc::Item(track))?;
                let t = self.track_mut(track)?;
                let n = t.first_from(item.start);
                t.items.insert(n, item.clone());
                Change::RemoveItem { track, item }
            }
            Change::RemoveItem { track, item } => {
                let t = self.track_mut(track)?;
                let n = t.first_from(item.start);
                match t.items.get(n) {
                    Some(i) if i.id == item.id && i.start == item.start => {}
                    _ => return invalid(format!("item {} is not at {} on track {track}", item.id, item.start)),
                }
                let cur = t.items.remove(n);
                self.index.remove(&cur.id);
                Change::AddItem { track, item: cur }
            }
            Change::Shift { track, from, delta, held } => {
                let t = self.track(track)?;
                if delta < 0 {
                    // Only into empty space: nothing may end after from + delta.
                    if let Some(prev) = t.last_before(from)
                        && prev.end() > from + delta
                    {
                        return invalid(format!("shifting track {track} by {delta} from {from} would overlap item {}", prev.id));
                    }
                    if from + delta < 0 && t.first_from(from) < t.items.len() && !self.before_zero_allowed(track) {
                        return invalid(format!("shifting track {track} by {delta} from {from} would move items before 0"));
                    }
                }
                self.check_grid(track, delta)?;
                let t = self.track_mut(track)?;
                let n = t.first_from(from);
                for i in &mut t.items[n..] {
                    i.start += delta;
                }
                let mut stay: Vec<Id> = if delta < 0 { self.annotations.values().filter(|a| a.target == track && a.start >= from + delta && a.start < from).map(|a| a.id).collect() } else { Vec::new() };
                stay.sort_unstable();
                for a in self.annotations.values_mut().filter(|a| a.target == track && a.start >= from && !held.contains(&a.id)) {
                    a.start += delta;
                }
                Change::Shift { track, from: from + delta, delta: -delta, held: stay }
            }
            Change::SetRate { sequence, rate } => {
                if time::frame_flicks(rate.0, rate.1).is_none() {
                    return invalid(format!("frame rate {}/{} is not a whole number of flicks a frame", rate.0, rate.1));
                }
                let s = self.sequences.get_mut(&sequence).ok_or(Error::NotFound(sequence))?;
                if s.tracks.iter().any(|t| !t.items.is_empty()) {
                    return invalid(format!("sequence {} has items: its rate changes only while it is empty", s.name));
                }
                let was = std::mem::replace(&mut s.rate, rate);
                Change::SetRate { sequence, rate: was }
            }
            Change::SetProp { target, key, value } => {
                // A sequence's name is its editbrain.name: renaming changes both, and
                // undo gives back the name it had (as the property, when it had none).
                let renamed = match (&value, self.index.get(&target)) {
                    (Some(Value::Text(n)), Some(Loc::Sequence)) if key == crate::media_use::NAME && !n.is_empty() => Some(n.clone()),
                    _ => None,
                };
                let props = self.props_mut(target)?;
                let mut old = match value {
                    Some(v) => props.insert(key.clone(), v),
                    None => props.remove(&key),
                };
                if let Some(n) = renamed {
                    let s = self.sequences.get_mut(&target).expect("index matches sequences");
                    let was = std::mem::replace(&mut s.name, n);
                    if old.is_none() {
                        old = Some(Value::Text(was));
                    }
                }
                Change::SetProp {
                    target,
                    key,
                    value: old,
                }
            }
            Change::AddRelationship(r) => {
                self.claim(r.id, Loc::Relationship)?;
                self.relationships.insert(r.id, r.clone());
                Change::RemoveRelationship(r)
            }
            Change::RemoveRelationship(r) => {
                let cur = self
                    .relationships
                    .remove(&r.id)
                    .ok_or(Error::NotFound(r.id))?;
                self.index.remove(&r.id);
                Change::AddRelationship(cur)
            }
            Change::AddAnnotation(a) => {
                if !self.index.contains_key(&a.target) {
                    return Err(Error::NotFound(a.target));
                }
                if a.dur < 0 {
                    return invalid(format!("annotation {} has a negative duration", a.id));
                }
                self.claim(a.id, Loc::Annotation)?;
                self.annotations.insert(a.id, a.clone());
                Change::RemoveAnnotation(a)
            }
            Change::RemoveAnnotation(a) => {
                let cur = self
                    .annotations
                    .remove(&a.id)
                    .ok_or(Error::NotFound(a.id))?;
                self.index.remove(&a.id);
                Change::AddAnnotation(cur)
            }
            Change::AddObject(o) => {
                if o.kind.is_empty() {
                    return invalid(format!("object {} has no kind", o.id));
                }
                self.claim(o.id, Loc::Object)?;
                self.objects.insert(o.id, o.clone());
                Change::RemoveObject(o)
            }
            Change::RemoveObject(o) => {
                if !self.objects.contains_key(&o.id) {
                    return Err(Error::NotFound(o.id));
                }
                if let Some(a) = self.annotations.values().find(|a| a.target == o.id) {
                    return invalid(format!("object {} still has annotation {} on it", o.id, a.id));
                }
                let used = self.sequences.values().flat_map(|s| &s.tracks).flat_map(|t| &t.items).find(|i| matches!(&i.source, Source::Clip { clip, .. } if *clip == o.id));
                if let Some(i) = used {
                    return invalid(format!("clip {} is still played by item {}", o.id, i.id));
                }
                let holds = self.objects.values().filter(|m| m.kind == crate::multicam::MULTICAM).find(|m| self.angles(m.id).is_ok_and(|a| a.iter().any(|a| self.angle_clips(a).contains(&o.id))));
                if let Some(m) = holds {
                    return invalid(format!("clip {} is still an angle of multicam {}", o.id, m.id));
                }
                let of = |s: &Object| matches!(s.props.get(crate::clip::SUBCLIP_OF), Some(Value::Int(i)) if *i as Id == o.id);
                if let Some(s) = self.objects.values().find(|s| of(s)) {
                    return invalid(format!("clip {} still has subclip {}", o.id, s.id));
                }
                let cur = self.objects.remove(&o.id).expect("checked");
                self.index.remove(&o.id);
                Change::AddObject(cur)
            }
        })
    }

    /// Apply inverses returned by `apply` (newest first), which cannot fail.
    pub(crate) fn revert(&mut self, mut inverses: Vec<Change>) {
        while let Some(c) = inverses.pop() {
            self.apply(c).expect("an inverse always applies");
        }
    }

    /// Items sit on the sequence's frame grid on video tracks and on whole samples on
    /// audio tracks, inside the track, without overlapping.
    fn check_item(&self, track: Id, item: &Item) -> Result<()> {
        let t = self.track(track)?;
        if item.dur <= 0 || (item.start < 0 && !self.before_zero_allowed(track)) {
            return invalid(format!(
                "item {} needs a positive duration at or after 0",
                item.id
            ));
        }
        if let Source::Clip { clip, .. } = &item.source
            && !self.objects.contains_key(clip)
        {
            return invalid(format!("item {} plays clip {clip}, which is not in the project", item.id));
        }
        // Captions only on caption tracks, and nothing else there; a cue has no source time.
        let caption = matches!(item.source, Source::Caption { .. });
        if caption != (t.kind == TrackKind::Caption) {
            return invalid(format!("item {}: {}", item.id, if caption { "a caption goes on a caption track" } else { "only captions go on a caption track" }));
        }
        if caption && item.source_in != 0 {
            return invalid(format!("item {}: a caption has no source time (source_in 0)", item.id));
        }
        self.check_grid(track, item.start)?;
        self.check_grid(track, item.dur)?;
        if item.slip != 0 {
            let frame = self.sequences[&self.track_sequence(track)?].frame() / time::FLICKS_PER_SAMPLE;
            if t.kind != TrackKind::Audio || item.slip.abs() >= frame {
                return invalid(format!("item {} has a slip of {} samples: only sound slips, by less than a frame ({frame})", item.id, item.slip));
            }
        }
        if let Some(prev) = t.item_at(item.start).or(t.last_before(item.start))
            && prev.end() > item.start
        {
            return invalid(format!(
                "item {} would overlap item {} on track {track}",
                item.id, prev.id
            ));
        }
        if let Some(next) = t.items.get(t.first_from(item.start))
            && next.start < item.end()
        {
            return invalid(format!(
                "item {} would overlap item {} on track {track}",
                item.id, next.id
            ));
        }
        Ok(())
    }

    /// A time on a track's grid: a picture's on a whole frame of its sequence; sound's on
    /// a whole sample or a whole frame. At 29.97 a frame is 1,601.6 samples (59.94: 800.8),
    /// so sound cut to the picture's frames falls between samples; playback takes each
    /// item to the sample its start and end fall in (playback.rs, audio_piece).
    fn check_grid(&self, track: Id, t: Flicks) -> Result<()> {
        let s = &self.sequences[&self.track_sequence(track)?];
        let tr = self.track(track)?;
        let on = match tr.kind {
            TrackKind::Video | TrackKind::Caption => t % s.frame() == 0,
            TrackKind::Audio => t % time::FLICKS_PER_SAMPLE == 0 || t % s.frame() == 0,
        };
        if !on {
            return invalid(format!(
                "{t} is not on the {} grid of track {track}",
                if tr.kind != TrackKind::Audio {
                    "frame"
                } else {
                    "sample"
                }
            ));
        }
        Ok(())
    }
}
