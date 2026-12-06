//! Markers, and the relative sync pair (Boss and Worker).
//!
//! A clip marker is an `editbrain.marker` annotation on a clip, at a time in the clip's
//! own time. It belongs to the clip, not to one use of it: every item playing that part
//! of the clip shows it, in any sequence, and a marker put on a subclip is kept on the
//! clip it came from (a subclip shows those inside its range). Trimming an item never
//! moves or removes one; trimmed past, it is only out of sight.
//!
//! A sequence marker is the same annotation on a sequence, at a sequence time. It keeps
//! sync like a locked track (the sync rules move it): an insert pushes it on, a cut or
//! ripple pulls it back, and one inside a stretch cut out is removed with it.
//!
//! The relative sync pair ties a Worker to a Boss. The Boss (`editbrain.boss`) is kept
//! on its sequence, naming an item (`item`) and a time in that item's source (so a trim
//! of the item's head moves it with the picture); it carries the item's origin, so it
//! is found again after a split. (On the sequence, not the item, so undoing an edit
//! that took the item away and broke the pair puts it back in any order.) The
//! Worker (`editbrain.worker`) is on a track, at a track time, with the other tracks
//! that slide with it (`with`) and how far it sits from its Boss (`offset`). After
//! every edit the sync rules slide the Worker's tracks whole to keep that distance; they
//! are never cut, and edits on them are refused. Worker tracks carry `editbrain.worker`
//! so their items may sit before the sequence's start (music hanging off the front).
//! One pair in a sequence at most; if the Boss's item goes, the pair breaks.

use std::collections::BTreeMap;

use serde::Serialize;

use crate::change::Change;
use crate::edit::{Applied, Edit};
use crate::model::{Annotation, Id, Project, Source};
use crate::time::Flicks;
use crate::value::{Props, Value};
use crate::version::origin;
use crate::{Error, Result};

pub const MARKER: &str = "editbrain.marker";
pub const BOSS: &str = "editbrain.boss";
pub const WORKER: &str = "editbrain.worker";
/// On a Worker track: true while it is one, or while its items still sit before 0.
pub const WORKER_TRACK: &str = "editbrain.worker";
/// The colors a marker can be, Avid's eight and gold; the first is a marker's default,
/// gold the relative sync pair's.
pub const COLOURS: [&str; 9] = ["red", "green", "blue", "cyan", "magenta", "yellow", "white", "black", "gold"];
pub const PAIR_COLOUR: &str = "gold";
/// On a clip marker: the item origins of the uses it was trimmed out of while trimming
/// was set to remove it there (sync's `trim_hides_markers`), which no longer show it.
pub const HIDDEN: &str = "hidden";

/// A marker as a sequence or clip shows it.
#[derive(Clone, Debug, PartialEq, Serialize)]
pub struct Shown {
    pub id: Id,
    /// "clip" or "sequence".
    pub kind: &'static str,
    /// Where it shows: sequence time in a sequence, the clip's own time in a clip.
    pub at: Flicks,
    /// A clip marker in a sequence: the item and track it shows on (one row each).
    pub item: Id,
    pub track: Id,
    /// The clip it is kept on, and its time there (the clip marker's own place).
    pub clip: Id,
    pub source: Flicks,
    pub colour: String,
    pub name: String,
    pub note: String,
}

/// A sequence's relative sync pair, where each end is now.
#[derive(Clone, Debug, PartialEq, Serialize)]
pub struct Pair {
    pub boss: Id,
    pub worker: Id,
    /// Both ends' color (one of `COLOURS`, gold unless changed).
    pub colour: String,
    /// The Boss's item and track, and its place in sequence time.
    pub boss_item: Id,
    pub boss_track: Id,
    pub boss_at: Flicks,
    /// The Worker's track and place, and every track that slides with it (its own first).
    pub worker_track: Id,
    pub worker_at: Flicks,
    pub tracks: Vec<Id>,
    /// How far the Worker is kept from its Boss.
    pub offset: Flicks,
}

fn text(props: &Props, key: &str) -> String {
    match props.get(key) {
        Some(Value::Text(s)) => s.clone(),
        _ => String::new(),
    }
}

fn int(props: &Props, key: &str) -> Option<i64> {
    match props.get(key) {
        Some(Value::Int(i)) => Some(*i),
        _ => None,
    }
}

/// A marker's color, checked: one of `COLOURS`.
pub fn colour(c: &str) -> Result<String> {
    let c = c.trim().to_lowercase();
    if c.is_empty() {
        return Ok(COLOURS[0].into());
    }
    if !COLOURS.contains(&c.as_str()) {
        return Err(Error::Invalid(format!("a marker's color is one of {}, not {c:?}", COLOURS.join(", "))));
    }
    Ok(c)
}

impl Project {
    /// The clip a clip's time is kept in, and where the clip's time 0 falls there: a
    /// subclip's clip it came from (all the way down), else the clip itself at 0.
    pub fn root_clip(&self, clip: Id) -> Result<(Id, Flicks)> {
        let (mut c, mut off) = (clip, 0);
        for _ in 0..16 {
            match self.subclip(c)? {
                Some((of, start, _)) => {
                    off += start;
                    c = of;
                }
                None => return Ok((c, off)),
            }
        }
        Err(Error::Invalid(format!("clip {clip} is a subclip too many deep")))
    }

    /// A new marker, one edit. `target` is a clip or subclip (`at` in its own time), an
    /// item (`at` in sequence time: the marker goes on the clip it plays, there), or a
    /// sequence (`at` in its time).
    pub fn add_marker(&mut self, target: Id, at: Flicks, colour_name: &str, name: &str, note: &str) -> Result<(Id, Applied)> {
        let (on, start) = self.marker_place(target, at)?;
        let props = Props::from([
            ("colour".into(), Value::Text(colour(colour_name)?)),
            ("name".into(), Value::Text(name.into())),
            ("note".into(), Value::Text(note.into())),
        ]);
        self.add_annotation(on, MARKER, start, 0, props)
    }

    /// Where a marker for `target` at `at` is kept: (the clip or sequence, its time there).
    fn marker_place(&self, target: Id, at: Flicks) -> Result<(Id, Flicks)> {
        if self.sequences.contains_key(&target) {
            return Ok((target, at));
        }
        if let Ok((_, item)) = self.item(target) {
            let Source::Clip { clip, .. } = &item.source else {
                return Err(Error::Invalid(format!("item {target} plays no clip, so a marker on it has nowhere to be kept: put it on the sequence")));
            };
            let (root, off) = self.root_clip(*clip)?;
            return Ok((root, off + item.source_at(at)));
        }
        if self.objects.contains_key(&target) {
            let (root, off) = self.root_clip(target)?;
            return Ok((root, off + at));
        }
        Err(Error::NotFound(target))
    }

    /// Change a marker, one edit: what is given of its color, name and note, and its
    /// place (`at`, in the time it is kept in: its clip's own, or its sequence's). The
    /// Boss or Worker of a pair takes a color (both ends at once), a name and a note.
    pub fn set_marker(&mut self, id: Id, colour_name: Option<&str>, name: Option<&str>, note: Option<&str>, at: Option<Flicks>) -> Result<Applied> {
        let a = self.annotations.get(&id).filter(|a| [MARKER, BOSS, WORKER].contains(&a.kind.as_str())).cloned().ok_or(Error::NotFound(id))?;
        if a.kind != MARKER {
            if at.is_some() {
                return Err(Error::Invalid("a Boss or Worker is moved by tying the pair again, not by SetMarker's at".into()));
            }
            let other = self.pair_other(&a);
            let mut changes = Vec::new();
            for end in std::iter::once(a.clone()).chain(other) {
                let mut new = end.clone();
                if let Some(c) = colour_name {
                    new.props.insert("colour".into(), Value::Text(colour(c)?));
                }
                for (key, v) in [("name", name), ("note", note)] {
                    if let (Some(v), true) = (v, end.id == a.id) {
                        new.props.insert(key.into(), Value::Text(v.into()));
                    }
                }
                changes.push(Change::RemoveAnnotation(end));
                changes.push(Change::AddAnnotation(new));
            }
            return Edit::run(self, |e| changes.into_iter().try_for_each(|c| e.apply(c)));
        }
        let mut new = a.clone();
        if let Some(c) = colour_name {
            new.props.insert("colour".into(), Value::Text(colour(c)?));
        }
        for (key, v) in [("name", name), ("note", note)] {
            if let Some(v) = v {
                new.props.insert(key.into(), Value::Text(v.into()));
            }
        }
        if let Some(t) = at {
            new.start = t;
        }
        Edit::run(self, |e| {
            e.apply(Change::RemoveAnnotation(a))?;
            e.apply(Change::AddAnnotation(new))
        })
    }

    fn shown(a: &Annotation, kind: &'static str, at: Flicks) -> Shown {
        Shown {
            id: a.id,
            kind,
            at,
            item: 0,
            track: 0,
            clip: 0,
            source: a.start,
            colour: match text(&a.props, "colour") {
                c if c.is_empty() => COLOURS[0].into(),
                c => c,
            },
            name: text(&a.props, "name"),
            note: text(&a.props, "note"),
        }
    }

    /// The other end of a Boss or Worker.
    fn pair_other(&self, a: &Annotation) -> Option<Annotation> {
        match a.kind.as_str() {
            WORKER => int(&a.props, "boss").and_then(|b| self.annotations.get(&(b as Id)).cloned()),
            BOSS => self.annotations.values().find(|w| w.kind == WORKER && int(&w.props, "boss") == Some(a.id as i64)).cloned(),
            _ => None,
        }
    }

    /// Clip markers by the clip they are kept on, in time order.
    fn clip_markers(&self) -> BTreeMap<Id, Vec<&Annotation>> {
        let mut by: BTreeMap<Id, Vec<&Annotation>> = BTreeMap::new();
        for a in self.annotations.values().filter(|a| a.kind == MARKER && self.objects.contains_key(&a.target)) {
            by.entry(a.target).or_default().push(a);
        }
        for v in by.values_mut() {
            v.sort_by_key(|a| (a.start, a.id));
        }
        by
    }

    /// What a sequence shows: its own markers, and each clip marker inside an item's
    /// part of its clip (one row per item, so linked pieces each show it); by time.
    pub fn sequence_markers(&self, sequence: Id) -> Result<Vec<Shown>> {
        let s = self.sequence(sequence)?;
        let mut out: Vec<Shown> = self.annotations.values().filter(|a| a.kind == MARKER && a.target == sequence).map(|a| Self::shown(a, "sequence", a.start)).collect();
        let clips = self.clip_markers();
        if !clips.is_empty() {
            for t in &s.tracks {
                for i in &t.items {
                    let Source::Clip { clip, .. } = &i.source else { continue };
                    let Ok((root, off)) = self.root_clip(*clip) else { continue };
                    let Some(ms) = clips.get(&root) else { continue };
                    let use_ = origin(i) as i64;
                    let hidden = |m: &Annotation| matches!(m.props.get(HIDDEN), Some(Value::List(l)) if l.contains(&Value::Int(use_)));
                    for m in ms.iter().filter(|m| i.shows_source(m.start - off, s.frame()) && !hidden(m)) {
                        let mut row = Self::shown(m, "clip", i.time_of(m.start - off));
                        (row.item, row.track, row.clip) = (i.id, t.id, root);
                        out.push(row);
                    }
                }
            }
        }
        out.sort_by_key(|m| (m.at, m.kind != "sequence", m.id, m.track));
        Ok(out)
    }

    /// A clip's markers in its own time (a subclip's inside its range), by time.
    pub fn markers_of_clip(&self, clip: Id) -> Result<Vec<Shown>> {
        let (root, off) = self.root_clip(clip)?;
        let len = self.clip_limit(clip)?.unwrap_or(Flicks::MAX);
        let clips = self.clip_markers();
        Ok(clips
            .get(&root)
            .map(|ms| {
                ms.iter()
                    .filter(|m| m.start >= off && m.start - off < len)
                    .map(|m| {
                        let mut row = Self::shown(m, "clip", m.start - off);
                        row.clip = root;
                        row
                    })
                    .collect()
            })
            .unwrap_or_default())
    }

    /// The Worker in `sequence`, if it has one.
    pub fn worker_of(&self, sequence: Id) -> Option<&Annotation> {
        let s = self.sequence(sequence).ok()?;
        self.annotations.values().find(|a| a.kind == WORKER && s.tracks.iter().any(|t| t.id == a.target))
    }

    /// Every track a Worker slides: its own, then those with it.
    pub fn worker_tracks(w: &Annotation) -> Vec<Id> {
        let mut tracks = vec![w.target];
        if let Some(Value::List(l)) = w.props.get("with") {
            tracks.extend(l.iter().filter_map(|v| if let Value::Int(i) = v { Some(*i as Id) } else { None }).filter(|t| *t != w.target));
        }
        tracks
    }

    /// Where a Boss is now in `sequence`: (item, track, sequence time). Its own item if
    /// it is still there, else the item of the same origin holding its source time (a
    /// split's other half); None once neither is in the sequence.
    pub fn boss_place(&self, boss: &Annotation, sequence: Id) -> Option<(Id, Id, Flicks)> {
        let s = self.sequence(sequence).ok()?;
        let want = int(&boss.props, "origin").map(|o| o as Id);
        let target = int(&boss.props, "item").unwrap_or(0) as Id;
        let mut own = None;
        for t in &s.tracks {
            for i in &t.items {
                let at = i.time_of(boss.start);
                let inside = i.shows_source(boss.start, s.frame());
                let same = Some(origin(i)) == want || i.id == target;
                if same && inside {
                    return Some((i.id, t.id, at));
                }
                if i.id == target {
                    own = Some((i.id, t.id, at));
                }
            }
        }
        own
    }

    /// A sequence's relative sync pair as it is now, if it has one whose Boss is there.
    pub fn relative_sync(&self, sequence: Id) -> Option<Pair> {
        let w = self.worker_of(sequence)?;
        let boss = self.annotations.get(&(int(&w.props, "boss")? as Id)).filter(|b| b.kind == BOSS)?;
        let (boss_item, boss_track, boss_at) = self.boss_place(boss, sequence)?;
        Some(Pair {
            colour: match text(&w.props, "colour") {
                c if c.is_empty() => PAIR_COLOUR.into(),
                c => c,
            },
            boss: boss.id,
            worker: w.id,
            boss_item,
            boss_track,
            boss_at,
            worker_track: w.target,
            worker_at: w.start,
            tracks: Self::worker_tracks(w),
            offset: int(&w.props, "offset").unwrap_or(0),
        })
    }

    /// Tie a Worker on `worker_track` at `worker_at` to a Boss on item `boss_item` at
    /// `boss_at` (both sequence times), `with` sliding along; one edit. The Worker is
    /// kept as far from its Boss as it is now. Refused while the sequence has a pair.
    pub fn set_relative_sync(&mut self, boss_item: Id, boss_at: Flicks, worker_track: Id, worker_at: Flicks, with: &[Id]) -> Result<Applied> {
        let (bt, item) = self.item(boss_item)?;
        let (bt, item) = (bt.id, item.clone());
        let sequence = self.track_sequence(bt)?;
        if self.track_sequence(worker_track)? != sequence {
            return Err(Error::Invalid("the Worker's track is not in the Boss's sequence".into()));
        }
        if self.worker_of(sequence).is_some() {
            return Err(Error::Refused("this sequence has a relative sync pair already, and one is all it can have. Instead: break that pair first".into()));
        }
        if boss_at < item.start || boss_at >= item.end() {
            return Err(Error::Invalid(format!("the Boss at {boss_at} is not inside item {boss_item}")));
        }
        let mut tracks = vec![worker_track];
        for &t in with {
            if self.track_sequence(t)? != sequence {
                return Err(Error::Invalid(format!("track {t} is not in the Boss's sequence")));
            }
            if !tracks.contains(&t) {
                tracks.push(t);
            }
        }
        if tracks.contains(&bt) {
            return Err(Error::Invalid("the Boss's own track cannot slide with the Worker".into()));
        }
        let (bid, wid) = (self.alloc(), self.alloc());
        let boss = Annotation {
            id: bid,
            kind: BOSS.into(),
            target: sequence,
            start: item.source_at(boss_at),
            dur: 0,
            props: Props::from([("item".into(), Value::Int(boss_item as i64)), ("origin".into(), Value::Int(origin(&item) as i64))]),
        };
        let worker = Annotation {
            id: wid,
            kind: WORKER.into(),
            target: worker_track,
            start: worker_at,
            dur: 0,
            props: Props::from([
                ("boss".into(), Value::Int(bid as i64)),
                ("offset".into(), Value::Int(worker_at - boss_at)),
                ("with".into(), Value::List(tracks[1..].iter().map(|t| Value::Int(*t as i64)).collect())),
            ]),
        };
        Edit::run(self, |e| {
            e.apply(Change::AddAnnotation(boss))?;
            e.apply(Change::AddAnnotation(worker))?;
            for t in tracks {
                e.apply(Change::SetProp { target: t, key: WORKER_TRACK.into(), value: Some(Value::Bool(true)) })?;
            }
            Ok(())
        })
    }

    /// Break a sequence's pair, one edit: its Boss and Worker go, and its tracks are
    /// ordinary again unless their items sit before 0. Refused when it has none.
    pub fn break_relative_sync(&mut self, sequence: Id) -> Result<Applied> {
        let w = self.worker_of(sequence).cloned().ok_or_else(|| Error::Invalid("this sequence has no relative sync pair".into()))?;
        Edit::run(self, |e| break_pair(e, &w))
    }
}

/// Take a pair apart inside an edit (`w` its Worker).
pub(crate) fn break_pair(e: &mut Edit, w: &Annotation) -> Result<()> {
    let boss = int(&w.props, "boss").and_then(|b| e.p.annotations.get(&(b as Id)).cloned());
    e.apply(Change::RemoveAnnotation(w.clone()))?;
    if let Some(b) = boss {
        e.apply(Change::RemoveAnnotation(b))?;
    }
    for t in Project::worker_tracks(w) {
        let before_zero = e.p.track(t).is_ok_and(|tr| tr.items.first().is_some_and(|i| i.start < 0));
        if !before_zero && e.p.track(t).is_ok_and(|tr| tr.props.contains_key(WORKER_TRACK)) {
            e.apply(Change::SetProp { target: t, key: WORKER_TRACK.into(), value: None })?;
        }
    }
    Ok(())
}

impl Project {
    /// Whether `track` may hold items before 0: a Worker track's may.
    pub(crate) fn before_zero_allowed(&self, track: Id) -> bool {
        self.track(track).is_ok_and(|t| matches!(t.props.get(WORKER_TRACK), Some(Value::Bool(true))))
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::edit::Place;
    use crate::model::TrackKind;

    const F: i64 = crate::time::FLICKS_PER_SECOND / 24;

    fn clip(p: &mut Project) -> Id {
        let tracks = Value::List(vec![Value::Map(BTreeMap::from([("name".into(), Value::from("V1")), ("media".into(), Value::from("m")), ("channel".into(), Value::Int(0))]))]);
        p.add_object(crate::clip::CLIP, Props::from([(crate::clip::TRACKS.into(), tracks)])).unwrap().0
    }

    fn place(c: Id, source_in: i64, dur: i64) -> Place {
        Place { source: Source::Clip { clip: c, track: "V1".into() }, source_in, dur, slip: 0, props: Props::new() }
    }

    #[test]
    fn a_clip_marker_shows_wherever_its_part_plays() {
        let mut p = Project::new();
        let c = clip(&mut p);
        let (s, _) = p.add_sequence("s", (24, 1)).unwrap();
        let (v1, _) = p.add_track(s, TrackKind::Video, "V1").unwrap();
        let (m, _) = p.add_marker(c, 50 * F, "blue", "look", "great look").unwrap();
        p.overwrite(v1, 0, place(c, 40 * F, 20 * F)).unwrap();
        p.overwrite(v1, 100 * F, place(c, 0, 30 * F)).unwrap();
        let shown = p.sequence_markers(s).unwrap();
        assert_eq!(shown.len(), 1, "only the item holding clip time 50 shows it");
        assert_eq!((shown[0].id, shown[0].at, shown[0].colour.as_str()), (m, 10 * F, "blue"));
        // Trimmed past, it is out of sight but kept; trimmed back, there again.
        let item = shown[0].item;
        p.trim(v1, 20 * F, crate::trim::Side::Out, -12 * F).unwrap();
        assert!(p.sequence_markers(s).unwrap().is_empty());
        assert_eq!(p.markers_of_clip(c).unwrap().len(), 1);
        p.trim(v1, 8 * F, crate::trim::Side::Out, 12 * F).unwrap();
        assert_eq!(p.sequence_markers(s).unwrap()[0].item, item);
        // One put on an item goes on its clip, at the clip's time there.
        let (n, _) = p.add_marker(item, 2 * F, "", "", "").unwrap();
        assert_eq!(p.annotations[&n].target, c);
        assert_eq!(p.annotations[&n].start, 42 * F);
        // A subclip shows those in its range, in its own time.
        let (sub, _) = p
            .add_object(crate::clip::CLIP, Props::from([(crate::clip::SUBCLIP_OF.into(), Value::Int(c as i64)), (crate::clip::RANGE.into(), Value::List(vec![Value::Int(45 * F), Value::Int(10 * F)]))]))
            .unwrap();
        let in_sub = p.markers_of_clip(sub).unwrap();
        assert_eq!(in_sub.iter().map(|m| (m.id, m.at)).collect::<Vec<_>>(), vec![(m, 5 * F)]);
        let (o, _) = p.add_marker(sub, F, "", "", "").unwrap();
        assert_eq!((p.annotations[&o].target, p.annotations[&o].start), (c, 46 * F));
        assert!(p.add_marker(c, 0, "mauve", "", "").is_err());
    }

    #[test]
    fn a_pair_is_one_to_a_sequence() {
        let mut p = Project::new();
        let c = clip(&mut p);
        let (s, _) = p.add_sequence("s", (24, 1)).unwrap();
        let (v1, _) = p.add_track(s, TrackKind::Video, "V1").unwrap();
        let (a1, _) = p.add_track(s, TrackKind::Audio, "A1").unwrap();
        let (a2, _) = p.add_track(s, TrackKind::Audio, "A2").unwrap();
        let (it, _) = p.overwrite(v1, 10 * F, place(c, 0, 50 * F)).unwrap();
        p.set_relative_sync(it, 20 * F, a1, 20 * F, &[a2]).unwrap();
        let pair = p.relative_sync(s).unwrap();
        assert_eq!((pair.boss_at, pair.worker_at, pair.tracks.clone(), pair.offset), (20 * F, 20 * F, vec![a1, a2], 0));
        assert!(p.before_zero_allowed(a2));
        assert!(matches!(p.set_relative_sync(it, 20 * F, a2, 0, &[]), Err(Error::Refused(_))));
        // A split keeps the Boss, found in the half holding its time.
        p.add_edit(&[v1], 15 * F).unwrap();
        let pair = p.relative_sync(s).unwrap();
        assert_ne!(pair.boss_item, it);
        assert_eq!(pair.boss_at, 20 * F);
        p.break_relative_sync(s).unwrap();
        assert!(p.relative_sync(s).is_none() && !p.before_zero_allowed(a2));
    }
}
