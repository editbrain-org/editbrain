//! The literal edits. Each touches only the track it names and is all or nothing;
//! each returns the changes it made, in order, for the undo journal and the project
//! file. Keeping other tracks in sync is for the sync models that call these.

use crate::change::Change;
use crate::model::{Id, Item, Project, Sequence, Source, Track, TrackKind};
use crate::time::Flicks;
use crate::transition::{self, TRANSITION, TRANSITION_OUT};
use crate::value::{Props, Value};
use crate::{Error, Result};

/// What to place: a range of a source, and the properties the new item starts with.
#[derive(Clone, Debug, PartialEq)]
pub struct Place {
    pub source: Source,
    pub source_in: Flicks,
    pub dur: Flicks,
    /// Samples the sound sits off `source_in` (a fine audio edit); 0 otherwise.
    pub slip: i64,
    pub props: Props,
}

/// What an edit did: its changes in order, and the changes that undo it, in the order
/// to apply them.
#[derive(Clone, Debug, Default, PartialEq)]
pub struct Applied {
    pub changes: Vec<Change>,
    pub undo: Vec<Change>,
}

/// Changes applied so far in one edit; undone if the edit fails part way.
pub(crate) struct Edit<'a> {
    pub(crate) p: &'a mut Project,
    done: Vec<Change>,
    inverses: Vec<Change>,
}

impl<'a> Edit<'a> {
    fn new(p: &'a mut Project) -> Edit<'a> {
        Edit {
            p,
            done: Vec::new(),
            inverses: Vec::new(),
        }
    }

    pub(crate) fn apply(&mut self, c: Change) -> Result<()> {
        let inv = self.p.apply(c.clone())?;
        self.done.push(c);
        self.inverses.push(inv);
        Ok(())
    }

    /// Move everything on `track` from `from` on by `delta` (a ripple), and the track's
    /// keyframes with it: keys from `from` on move by `delta`, and when it moves earlier,
    /// keys in the stretch closed up (`[from + delta, from)`) go, as the material there
    /// does. The keys change as their own property change, so undo puts back exactly what
    /// was there; a list of changes replayed (undo, redo, a sync model) is applied as is.
    pub(crate) fn shift(&mut self, track: Id, from: Flicks, delta: Flicks) -> Result<()> {
        self.apply(Change::Shift { track, from, delta, held: Vec::new() })?;
        let props = &self.p.track(track)?.props;
        let keys = crate::keys::of(props);
        if keys.is_empty() || delta == 0 {
            return Ok(());
        }
        let gone = (from + delta.min(0), from);
        let moved: crate::keys::Keys = keys
            .iter()
            .map(|(name, c)| {
                let keys = c
                    .keys
                    .iter()
                    .filter(|k| !(delta < 0 && k.at >= gone.0 && k.at < gone.1))
                    .map(|k| crate::keys::Key { at: if k.at >= from { k.at + delta } else { k.at }, ..k.clone() })
                    .collect();
                (name.clone(), crate::keys::Curve { keys })
            })
            .collect();
        if moved != keys {
            self.apply(Change::SetProp { target: track, key: crate::keys::KEYS.into(), value: crate::keys::to_value(&moved) })?;
        }
        Ok(())
    }

    pub(crate) fn alloc(&mut self) -> Id {
        self.p.alloc()
    }

    /// Run `f`; keep its changes if it succeeds, otherwise undo them.
    pub(crate) fn run(p: &'a mut Project, f: impl FnOnce(&mut Edit) -> Result<()>) -> Result<Applied> {
        let mut e = Edit::new(p);
        match f(&mut e) {
            Ok(()) => {
                let mut undo = e.inverses;
                undo.reverse();
                Ok(Applied {
                    changes: e.done,
                    undo,
                })
            }
            Err(err) => {
                let inv = std::mem::take(&mut e.inverses);
                e.p.revert(inv);
                Err(err)
            }
        }
    }

    /// Split the item spanning `t` on `track` (if any) into two at `t`. The right half
    /// is a new item with the same source, properties and slip, except transitions:
    /// one at the item's start stays with the left half, one to nothing at its end goes
    /// with the right, and one at its end (on the item after it) now comes from the
    /// right half.
    fn split(&mut self, track: Id, t: Flicks) -> Result<()> {
        let Some(item) = self
            .p
            .track(track)?
            .item_at(t)
            .filter(|i| i.start < t)
            .cloned()
        else {
            return Ok(());
        };
        let mut right = Item {
            id: self.p.alloc(),
            start: t,
            dur: item.end() - t,
            source_in: item.source_at(t),
            ..item.clone()
        };
        right.props.remove(TRANSITION);
        let mut left = Item {
            dur: t - item.start,
            ..item.clone()
        };
        left.props.remove(TRANSITION_OUT);
        let next = {
            let tr = self.p.track(track)?;
            let n = tr.first_from(item.end());
            tr.items.get(n).filter(|_| n > 0 && tr.items[n - 1].id == item.id).and_then(|_| transition::at_cut(tr, n).map(|s| (tr.items[n].id, s)))
        };
        let right_id = right.id;
        self.apply(Change::RemoveItem { track, item })?;
        self.apply(Change::AddItem { track, item: left })?;
        self.apply(Change::AddItem { track, item: right })?;
        if let Some((next, spec)) = next {
            let value = transition::Spec { from: right_id, ..spec }.to_value();
            self.apply(Change::SetProp { target: next, key: TRANSITION.into(), value: Some(value) })?;
        }
        Ok(())
    }

    /// Remove everything on `track` in `[a, b)`, splitting items at the ends.
    pub(crate) fn clear(&mut self, track: Id, a: Flicks, b: Flicks) -> Result<()> {
        self.split(track, a)?;
        self.split(track, b)?;
        let t = self.p.track(track)?;
        let gone: Vec<Item> = t.items[t.first_from(a)..t.first_from(b)].to_vec();
        for item in gone {
            self.apply(Change::RemoveItem { track, item })?;
        }
        Ok(())
    }

    fn place(&mut self, track: Id, at: Flicks, what: Place) -> Result<Id> {
        let id = self.p.alloc();
        let mut what = what;
        // Placed afresh, an item is its own origin; a copy keeps the one it carries.
        what.props.entry(crate::version::ORIGIN.into()).or_insert(Value::Int(id as i64));
        let item = Item {
            id,
            start: at,
            dur: what.dur,
            source: what.source,
            source_in: what.source_in,
            slip: what.slip,
            props: what.props,
        };
        self.apply(Change::AddItem { track, item })?;
        Ok(id)
    }
}

/// Run an edit made of changes, for edits defined beside their kind of object.
pub(crate) fn run(p: &mut Project, f: impl FnOnce(&mut Edit) -> Result<()>) -> Result<Applied> {
    Edit::run(p, f)
}

/// Whether `right` plays on from `left` with nothing changed at the cut between: one
/// item split (a through edit), joinable back into one. Where each came from (their
/// origins) is not a setting: halves placed apart, as an Avid cut brought in has them,
/// are a through edit too (none of a converted reel's 24 were), and the
/// joined item keeps the left one's.
pub fn through(left: &Item, right: &Item) -> bool {
    let setting = |k: &&String| *k != TRANSITION_OUT && *k != crate::version::ORIGIN;
    left.end() == right.start
        && left.source == right.source
        && right.source_in == left.source_at(right.start)
        && left.slip == right.slip
        && !right.props.contains_key(TRANSITION)
        && left.props.iter().filter(|(k, _)| setting(k) && *k != TRANSITION).eq(right.props.iter().filter(|(k, _)| setting(k)))
}

fn range(a: Flicks, b: Flicks) -> Result<()> {
    if a < 0 || b <= a {
        return Err(Error::Invalid(format!(
            "range {a}..{b} is empty or before 0"
        )));
    }
    Ok(())
}

/// Give a track a new number; a track still named by its label ("V3") is renamed to
/// the new one, a name of the user's own stays.
fn renumber(e: &mut Edit<'_>, sequence: Id, track: Id, kind: TrackKind, was: u32, name: &str, number: u32) -> Result<()> {
    e.apply(Change::RenumberTrack { sequence, track, number })?;
    if *name == format!("{}{was}", kind.letter()) {
        e.apply(Change::RenameTrack { sequence, track, name: format!("{}{number}", kind.letter()) })?;
    }
    Ok(())
}

impl Project {
    /// A new empty sequence.
    pub fn add_sequence(&mut self, name: &str, rate: (i64, i64)) -> Result<(Id, Applied)> {
        let id = self.alloc();
        let s = Sequence {
            id,
            name: name.into(),
            rate,
            tracks: Vec::new(),
            props: Props::from([(crate::version::FAMILY.into(), Value::Int(id as i64))]),
        };
        Ok((id, Edit::run(self, |e| e.apply(Change::AddSequence(s)))?))
    }

    /// A new empty track, numbered from `name` if that is a label of its kind not taken
    /// ("V3"), else the next above the highest.
    pub fn add_track(&mut self, sequence: Id, kind: TrackKind, name: &str) -> Result<(Id, Applied)> {
        let number = match crate::model::label_number(name) {
            Some((k, n)) if k == kind && !self.sequence(sequence)?.tracks.iter().any(|t| t.kind == kind && t.number == n) => n,
            _ => 0,
        };
        self.add_track_numbered(sequence, kind, name, number, false)
    }

    /// A new empty track with `number` among its kind (0: the next above the highest),
    /// named `name`, or its label ("V3") if that is empty. Placed below the first track
    /// of its kind with a higher number, else after the sequence's last track. A number
    /// taken is refused, unless `close_gaps`: then those from it up move up one to make
    /// room (V3 becomes V4), as they are kept with no gaps, and a number past the next
    /// above the highest is refused.
    pub fn add_track_numbered(&mut self, sequence: Id, kind: TrackKind, name: &str, number: u32, close_gaps: bool) -> Result<(Id, Applied)> {
        let s = self.sequence(sequence)?;
        let same: Vec<(Id, u32, String)> = s.tracks.iter().filter(|t| t.kind == kind).map(|t| (t.id, t.number, t.name.clone())).collect();
        let next = same.iter().map(|t| t.1).max().unwrap_or(0) + 1;
        let number = if number == 0 { next } else { number };
        let letter = kind.letter();
        if close_gaps && number > next {
            return Err(Error::Invalid(format!("{letter}{number}: with numbers kept with no gaps, the next is {letter}{next}")));
        }
        let taken = same.iter().any(|t| t.1 == number);
        if taken && !close_gaps {
            return Err(Error::Invalid(format!("{letter}{number} is there already")));
        }
        let id = self.alloc();
        let name = if name.trim().is_empty() { format!("{letter}{number}") } else { name.trim().to_string() };
        let mut track = Track::new(id, kind, &name);
        track.number = number;
        Ok((
            id,
            Edit::run(self, |e| {
                if taken {
                    // Highest first, so no two share a number on the way.
                    let mut up: Vec<_> = same.iter().filter(|t| t.1 >= number).collect();
                    up.sort_by_key(|t| std::cmp::Reverse(t.1));
                    for (tid, n, tname) in up {
                        renumber(e, sequence, *tid, kind, *n, tname, n + 1)?;
                    }
                }
                let tracks = &e.p.sequence(sequence)?.tracks;
                let index = tracks.iter().position(|t| t.kind == kind && t.number > number).unwrap_or(tracks.len());
                e.apply(Change::AddTrack { sequence, index, track })
            })?,
        ))
    }

    /// Remove a track with everything on it (its items and the annotations on it), as
    /// one edit. With `close_gaps`, those of its kind numbered above it move down one
    /// (V3 becomes V2), as Avid does; otherwise every number stays (V1, V3).
    pub fn remove_track(&mut self, sequence: Id, track: Id, close_gaps: bool) -> Result<Applied> {
        let s = self.sequence(sequence)?;
        let index = s.tracks.iter().position(|t| t.id == track).ok_or(Error::NotFound(track))?;
        let (kind, gone) = (s.tracks[index].kind, s.tracks[index].number);
        Edit::run(self, |e| {
            let t = e.p.track(track)?.clone();
            for item in t.items.iter().rev() {
                e.apply(Change::RemoveItem { track, item: item.clone() })?;
            }
            let marks: Vec<_> = e.p.annotations.values().filter(|n| n.target == track).cloned().collect();
            for n in marks {
                e.apply(Change::RemoveAnnotation(n))?;
            }
            e.apply(Change::RemoveTrack { sequence, index, track: Track { items: Vec::new(), ..t } })?;
            if close_gaps {
                let mut down: Vec<(Id, u32, String)> =
                    e.p.sequence(sequence)?.tracks.iter().filter(|t| t.kind == kind && t.number > gone).map(|t| (t.id, t.number, t.name.clone())).collect();
                down.sort_by_key(|t| t.1);
                for (tid, n, name) in down {
                    renumber(e, sequence, tid, kind, n, &name, n - 1)?;
                }
            }
            Ok(())
        })
    }

    /// Rename a track.
    pub fn rename_track(&mut self, sequence: Id, track: Id, name: &str) -> Result<Applied> {
        if name.trim().is_empty() {
            return Err(Error::Invalid("a track's name can't be empty".into()));
        }
        Edit::run(self, |e| e.apply(Change::RenameTrack { sequence, track, name: name.trim().into() }))
    }

    /// Place `what` at `at`, replacing whatever was there. Nothing moves.
    pub fn overwrite(&mut self, track: Id, at: Flicks, what: Place) -> Result<(Id, Applied)> {
        let mut id = 0;
        let changes = Edit::run(self, |e| {
            range(at, at + what.dur)?;
            e.clear(track, at, at + what.dur)?;
            id = e.place(track, at, what)?;
            Ok(())
        })?;
        Ok((id, changes))
    }

    /// Place `what` at `at`, moving everything from `at` on later by its length.
    pub fn insert(&mut self, track: Id, at: Flicks, what: Place) -> Result<(Id, Applied)> {
        let mut id = 0;
        let changes = Edit::run(self, |e| {
            range(at, at + what.dur)?;
            e.split(track, at)?;
            e.shift(track, at, what.dur)?;
            id = e.place(track, at, what)?;
            Ok(())
        })?;
        Ok((id, changes))
    }

    /// Push everything on `track` from `at` on later by `dur`, splitting an item that
    /// spans `at`: a hole of filler opens at `at`. What a sync lock does to the tracks an
    /// insert does not touch.
    pub fn insert_filler(&mut self, track: Id, at: Flicks, dur: Flicks) -> Result<Applied> {
        Edit::run(self, |e| {
            range(at, at + dur)?;
            e.split(track, at)?;
            e.shift(track, at, dur)
        })
    }

    /// Remove `[a, b)` and leave a hole. Nothing moves.
    pub fn lift(&mut self, track: Id, a: Flicks, b: Flicks) -> Result<Applied> {
        Edit::run(self, |e| {
            range(a, b)?;
            e.clear(track, a, b)
        })
    }

    /// Remove `[a, b)` and close the hole: everything after moves earlier by its length.
    pub fn cut(&mut self, track: Id, a: Flicks, b: Flicks) -> Result<Applied> {
        Edit::run(self, |e| {
            range(a, b)?;
            e.clear(track, a, b)?;
            // The track's annotations go with the material they mark: those inside the
            // cut go, those reaching into it are shortened by the part cut out.
            let marks: Vec<_> = e.p.annotations.values().filter(|n| n.target == track && n.start < b && (n.start >= a || n.start + n.dur > a)).cloned().collect();
            for n in marks {
                e.apply(Change::RemoveAnnotation(n.clone()))?;
                let (s0, s1) = (n.start, n.start + n.dur);
                let kept = (a - s0).max(0) + (s1 - b).max(0);
                if s0 < a || s1 > b {
                    let start = if s0 < a { s0 } else { b };
                    e.apply(Change::AddAnnotation(crate::model::Annotation { start, dur: kept, ..n }))?;
                }
            }
            e.shift(track, b, a - b)
        })
    }

    /// Avid's Add Edit: split the item spanning `t` on each of `tracks` into two at `t`,
    /// as one edit; each half plays on as before (a through edit). Refused when no track
    /// has an item that `t` falls inside.
    pub fn add_edit(&mut self, tracks: &[Id], t: Flicks) -> Result<Applied> {
        let inside = tracks.iter().filter_map(|&tr| self.track(tr).ok().and_then(|x| x.item_at(t)).filter(|i| i.start < t)).count();
        if inside == 0 {
            return Err(Error::Invalid("no item to split there on the tracks given".into()));
        }
        Edit::run(self, |e| {
            for &track in tracks {
                e.split(track, t)?;
            }
            Ok(())
        })
    }

    /// Join the through edits at `t` on `tracks` back into one item each: where the item
    /// ending at `t` and the one starting there play on from each other (the same source,
    /// in point, slip and properties, and no transition between). Refused when none is.
    pub fn join_edit(&mut self, tracks: &[Id], t: Flicks) -> Result<Applied> {
        let joins: Vec<(Id, Item, Item)> = tracks
            .iter()
            .filter_map(|&tr| {
                let track = self.track(tr).ok()?;
                let n = track.first_from(t);
                let (left, right) = (track.items.get(n.checked_sub(1)?)?, track.items.get(n)?);
                through(left, right).then(|| (tr, left.clone(), right.clone()))
            })
            .collect();
        if joins.is_empty() {
            return Err(Error::Invalid("no through edit there to join on the tracks given".into()));
        }
        Edit::run(self, |e| {
            for (track, left, right) in joins {
                // A transition into the item after the right half now comes from the joined one.
                let next = {
                    let tr = e.p.track(track)?;
                    let n = tr.first_from(right.end());
                    tr.items.get(n).filter(|_| n > 0 && tr.items[n - 1].id == right.id).and_then(|_| transition::at_cut(tr, n).map(|s| (tr.items[n].id, s)))
                };
                // A transition to nothing at the right half's end stays at the joined one's.
                let mut joined = Item { dur: right.end() - left.start, ..left.clone() };
                joined.props.remove(TRANSITION_OUT);
                if let Some(v) = right.props.get(TRANSITION_OUT) {
                    joined.props.insert(TRANSITION_OUT.into(), v.clone());
                }
                e.apply(Change::RemoveItem { track, item: right })?;
                e.apply(Change::RemoveItem { track, item: left })?;
                let id = joined.id;
                e.apply(Change::AddItem { track, item: joined })?;
                if let Some((next, spec)) = next {
                    let value = transition::Spec { from: id, ..spec }.to_value();
                    e.apply(Change::SetProp { target: next, key: TRANSITION.into(), value: Some(value) })?;
                }
            }
            Ok(())
        })
    }

    /// Set how far item `id`'s sound is moved against its picture, in samples (less than
    /// a frame either way; sound only).
    pub fn slip(&mut self, id: Id, samples: i64) -> Result<Applied> {
        let (t, item) = self.item(id)?;
        let (track, old) = (t.id, item.clone());
        Edit::run(self, |e| {
            e.apply(Change::RemoveItem { track, item: old.clone() })?;
            e.apply(Change::AddItem { track, item: Item { slip: samples, ..old } })
        })
    }

    /// A new annotation on `target` (a track, item or anything else), with an id of its own.
    pub fn add_annotation(&mut self, target: Id, kind: &str, start: Flicks, dur: Flicks, props: Props) -> Result<(Id, Applied)> {
        let id = self.alloc();
        let a = crate::model::Annotation { id, kind: kind.into(), target, start, dur, props };
        Ok((id, Edit::run(self, |e| e.apply(Change::AddAnnotation(a)))?))
    }

    /// Remove annotation `id`.
    pub fn remove_annotation(&mut self, id: Id) -> Result<Applied> {
        let a = self.annotations.get(&id).cloned().ok_or(Error::NotFound(id))?;
        Edit::run(self, |e| e.apply(Change::RemoveAnnotation(a)))
    }

    /// A new project object of any kind (a clip, a bin, a folder...).
    pub fn add_object(&mut self, kind: &str, props: Props) -> Result<(Id, Applied)> {
        let id = self.alloc();
        let o = crate::model::Object { id, kind: kind.into(), props };
        Ok((id, Edit::run(self, |e| e.apply(Change::AddObject(o)))?))
    }

    /// Remove object `id`: refused while an annotation is on it or an item plays it.
    /// Delete a sequence: its items, its tracks' markers, its tracks, the sequence, and it
    /// out of every bin holding it (an object listing it in `editbrain.contents`), as one
    /// edit. Refused while another sequence plays it as an item (a nest), naming it.
    pub fn remove_sequence(&mut self, id: Id) -> Result<Applied> {
        let s = self.sequence(id)?.clone();
        if let Some(by) = self.sequences.values().find(|o| {
            o.id != id && o.tracks.iter().any(|t| t.items.iter().any(|i| matches!(i.source, Source::Sequence { sequence } if sequence == id)))
        }) {
            return Err(Error::Invalid(format!("\"{}\" is cut into \"{}\": take it out of that sequence first", s.name, by.name)));
        }
        let lists = |v: &Value| -> bool { matches!(v, Value::Int(n) if *n as u64 == id) };
        let bins: Vec<(Id, Vec<Value>)> = self
            .objects
            .values()
            .filter_map(|o| match o.props.get("editbrain.contents") {
                Some(Value::List(a)) if a.iter().any(lists) => Some((o.id, a.clone())),
                _ => None,
            })
            .collect();
        Edit::run(self, |e| {
            for t in s.tracks.iter() {
                for item in t.items.iter().rev() {
                    e.apply(Change::RemoveItem { track: t.id, item: item.clone() })?;
                }
                let marks: Vec<_> = e.p.annotations.values().filter(|n| n.target == t.id).cloned().collect();
                for n in marks {
                    e.apply(Change::RemoveAnnotation(n))?;
                }
            }
            let marks: Vec<_> = e.p.annotations.values().filter(|n| n.target == id).cloned().collect();
            for n in marks {
                e.apply(Change::RemoveAnnotation(n))?;
            }
            for t in s.tracks.iter().rev() {
                let index = e.p.sequence(id)?.tracks.iter().position(|x| x.id == t.id).ok_or(Error::NotFound(t.id))?;
                let track = e.p.track(t.id)?.clone();
                e.apply(Change::RemoveTrack { sequence: id, index, track: Track { items: Vec::new(), ..track } })?;
            }
            for (bin, contents) in &bins {
                let kept: Vec<Value> = contents.iter().filter(|v| !lists(v)).cloned().collect();
                e.apply(Change::SetProp { target: *bin, key: "editbrain.contents".into(), value: Some(Value::List(kept)) })?;
            }
            let cur = e.p.sequence(id)?.clone();
            e.apply(Change::RemoveSequence(cur))
        })
    }

    pub fn remove_object(&mut self, id: Id) -> Result<Applied> {
        let o = self.objects.get(&id).cloned().ok_or(Error::NotFound(id))?;
        Edit::run(self, |e| e.apply(Change::RemoveObject(o)))
    }

    /// Apply a list of changes made elsewhere (a sync model, a script, redo).
    pub fn apply_changes(&mut self, changes: &[Change]) -> Result<Applied> {
        Edit::run(self, |e| {
            changes.iter().try_for_each(|c| e.apply(c.clone()))
        })
    }
}
