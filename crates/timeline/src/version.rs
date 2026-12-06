//! Versions of a sequence, and where each item came from, so two versions can be
//! compared (and merged) by what is in them rather than by where it sits.
//!
//! Every item carries `editbrain.origin`: the id of the item it was first placed as,
//! kept for life through copies, moves, splits and new versions (an item made before
//! origins were kept has none: its own id stands for it). Every sequence carries
//! `editbrain.family`, the id of the first sequence of its line (its own, for one made
//! afresh), and a version made from another carries `editbrain.parent`: the sequence it
//! was made from and the point in the project's history it was made at, so a
//! three-way merge can find what both started from.

use std::collections::BTreeMap;

use crate::change::Change;
use crate::edit::{Applied, Edit};
use crate::model::{Id, Project, Sequence, Track};
use crate::transition::{self, TRANSITION};
use crate::value::Value;
use crate::Result;

pub const ORIGIN: &str = "editbrain.origin";
pub const FAMILY: &str = "editbrain.family";
pub const PARENT: &str = "editbrain.parent";
const LINK: &str = "editbrain.link";

/// An item's origin: the id it says, else its own.
pub fn origin(item: &crate::model::Item) -> Id {
    match item.props.get(ORIGIN) {
        Some(Value::Int(n)) if *n > 0 => *n as Id,
        _ => item.id,
    }
}

/// A sequence's family: the id it says, else its own.
pub fn family(s: &Sequence) -> Id {
    match s.props.get(FAMILY) {
        Some(Value::Int(n)) if *n > 0 => *n as Id,
        _ => s.id,
    }
}

/// What a version copies: the sequence, and the annotations and relationships on it and
/// its tracks and items.
pub struct Parts {
    s: Sequence,
    notes: Vec<crate::model::Annotation>,
    rels: Vec<crate::model::Relationship>,
}

impl Parts {
    fn of(p: &Project, sequence: Id) -> Result<Parts> {
        let s = p.sequence(sequence)?.clone();
        let mut ids: std::collections::BTreeSet<Id> = std::collections::BTreeSet::from([s.id]);
        for t in &s.tracks {
            ids.insert(t.id);
            ids.extend(t.items.iter().map(|i| i.id));
        }
        let notes = p.annotations.values().filter(|a| ids.contains(&a.target)).cloned().collect();
        let rels = p.relationships.values().filter(|r| !r.members.is_empty() && r.members.iter().all(|m| ids.contains(m))).cloned().collect();
        Ok(Parts { s, notes, rels })
    }
}

impl Project {
    /// A new version of `sequence`, named `name`: its tracks, items, transitions, links,
    /// and the annotations and relationships on them, under new ids, each item keeping
    /// its origin; the copy is of the same family, its parent the sequence and `at` (the
    /// project's history position it was made at). One edit, undone whole.
    pub fn new_version(&mut self, sequence: Id, name: &str, at: u64) -> Result<(Id, Applied)> {
        let parts = Parts::of(self, sequence)?;
        self.version_of(parts, name, at)
    }

    /// The same, of `sequence` as it is in `past` (this project as it was at history
    /// step `at`): what a version made then would have been, made now.
    pub fn new_version_from(&mut self, past: &Project, sequence: Id, name: &str, at: u64) -> Result<(Id, Applied)> {
        let parts = Parts::of(past, sequence)?;
        self.version_of(parts, name, at)
    }

    /// What a version of `sequence` made now would copy, to make it later with
    /// `new_version_of`: the sequence kept as it is while it goes on being changed.
    pub fn version_parts(&self, sequence: Id) -> Result<Parts> {
        Parts::of(self, sequence)
    }

    /// A new version from `parts` taken earlier.
    pub fn new_version_of(&mut self, parts: Parts, name: &str, at: u64) -> Result<(Id, Applied)> {
        self.version_of(parts, name, at)
    }

    fn version_of(&mut self, parts: Parts, name: &str, at: u64) -> Result<(Id, Applied)> {
        let Parts { s, notes, rels } = parts;
        let sequence = s.id;
        let id = self.alloc();
        let mut ids: BTreeMap<Id, Id> = BTreeMap::from([(sequence, id)]);
        for t in &s.tracks {
            let n = self.alloc();
            ids.insert(t.id, n);
            for it in &t.items {
                let n = self.alloc();
                ids.insert(it.id, n);
            }
        }
        // Pieces placed together share a link of their own in the copy.
        let mut links: BTreeMap<String, Value> = BTreeMap::new();
        let mut props = s.props.clone();
        props.remove(crate::media_use::NAME); // a name given by renaming would hide its own
        props.insert(FAMILY.into(), Value::Int(family(&s) as i64));
        props.insert(PARENT.into(), Value::Map(BTreeMap::from([("sequence".into(), Value::Int(sequence as i64)), ("at".into(), Value::Int(at as i64))])));
        let mut changes = vec![Change::AddSequence(Sequence { id, name: name.into(), rate: s.rate, tracks: Vec::new(), props })];
        for (index, t) in s.tracks.iter().enumerate() {
            let tid = ids[&t.id];
            changes.push(Change::AddTrack { sequence: id, index, track: Track { id: tid, items: Vec::new(), ..t.clone() } });
            for it in &t.items {
                let mut new = it.clone();
                new.id = ids[&it.id];
                new.props.insert(ORIGIN.into(), Value::Int(origin(it) as i64));
                if let Some(v) = it.props.get(LINK) {
                    let key = serde_json::to_string(v).unwrap_or_default();
                    let fresh = match links.get(&key) {
                        Some(f) => f.clone(),
                        None => {
                            let f = Value::Int(self.alloc() as i64);
                            links.insert(key, f.clone());
                            f
                        }
                    };
                    new.props.insert(LINK.into(), fresh);
                }
                if let Some(spec) = it.props.get(TRANSITION).and_then(transition::Spec::from_value) {
                    let from = if spec.from == 0 { 0 } else { ids.get(&spec.from).copied().unwrap_or(0) };
                    new.props.insert(TRANSITION.into(), transition::Spec { from, ..spec }.to_value());
                }
                changes.push(Change::AddItem { track: tid, item: new });
            }
        }
        let notes: Vec<_> = notes.into_iter().filter(|a| ids.contains_key(&a.target)).collect();
        let mut new_ids: BTreeMap<Id, Id> = BTreeMap::new();
        for a in &notes {
            new_ids.insert(a.id, self.alloc());
        }
        for mut a in notes {
            a.target = ids[&a.target];
            a.id = new_ids[&a.id];
            // A Boss's item is the copy's; a Worker's Boss is the copy's, and so are the
            // tracks sliding with it.
            if a.kind == crate::marker::BOSS
                && let Some(Value::Int(i)) = a.props.get("item")
            {
                let i = ids.get(&(*i as Id)).copied().unwrap_or(0);
                a.props.insert("item".into(), Value::Int(i as i64));
            }
            if a.kind == crate::marker::WORKER {
                if let Some(Value::Int(b)) = a.props.get("boss") {
                    let b = new_ids.get(&(*b as Id)).copied().unwrap_or(0);
                    a.props.insert("boss".into(), Value::Int(b as i64));
                }
                if let Some(Value::List(l)) = a.props.get("with") {
                    let l = l.iter().map(|v| if let Value::Int(t) = v { Value::Int(ids.get(&(*t as Id)).copied().unwrap_or(0) as i64) } else { v.clone() }).collect();
                    a.props.insert("with".into(), Value::List(l));
                }
            }
            changes.push(Change::AddAnnotation(a));
        }
        let rels: Vec<_> = rels.into_iter().filter(|r| !r.members.is_empty() && r.members.iter().all(|m| ids.contains_key(m))).collect();
        for mut r in rels {
            r.members = r.members.iter().map(|m| ids[m]).collect();
            r.id = self.alloc();
            changes.push(Change::AddRelationship(r));
        }
        let applied = Edit::run(self, |e| {
            for c in changes {
                e.apply(c)?;
            }
            Ok(())
        })?;
        Ok((id, applied))
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::edit::Place;
    use crate::model::{Source, TrackKind};
    use crate::transition::{Align, Curve, Kind, Spec};
    use crate::value::Props;

    const F: i64 = crate::time::FLICKS_PER_SECOND / 24;

    fn place(dur: i64) -> Place {
        Place { source: Source::Media { media: "m".into(), channel: 0 }, source_in: 0, dur, slip: 0, props: Props::new() }
    }

    #[test]
    fn ids_from_two_writers_never_meet() {
        let mut a = Project::new();
        a.set_writer(7);
        let mut b = a.clone();
        b.set_writer(8);
        let x: Vec<Id> = (0..100).map(|_| a.alloc()).collect();
        let y: Vec<Id> = (0..100).map(|_| b.alloc()).collect();
        assert!(x.iter().all(|i| !y.contains(i)));
        assert!(x.iter().chain(&y).all(|&i| i < 1 << 53));
        // Opened again as the same writer, its counter carries on past its ids.
        let (s, _) = a.add_sequence("s", (24, 1)).unwrap();
        let mut c = Project::restore(&a.snapshot()).unwrap();
        c.set_writer(7);
        assert!(c.alloc() > s);
    }

    #[test]
    fn a_new_version_keeps_origins_and_family() {
        let mut p = Project::new();
        p.set_writer(3);
        let (s, _) = p.add_sequence("cut", (24, 1)).unwrap();
        let (v1, _) = p.add_track(s, TrackKind::Video, "V1").unwrap();
        let (a, _) = p.overwrite(v1, 0, place(100 * F)).unwrap();
        let (b, _) = p.overwrite(v1, 100 * F, place(100 * F)).unwrap();
        let spec = Spec { kind: Kind::Dissolve, frames: 12, align: Align::Centre, from: a, curve: Curve::Linear };
        p.apply_changes(&[Change::SetProp { target: b, key: TRANSITION.into(), value: Some(spec.to_value()) }]).unwrap();
        p.add_edit(&[v1], 150 * F).unwrap();
        let first: Vec<(Id, Id)> = p.sequence(s).unwrap().tracks[0].items.iter().map(|i| (i.id, origin(i))).collect();
        assert_eq!(first[1].1, b);
        assert_eq!(first[2].1, b, "a split keeps its item's origin");
        p.apply_changes(&[Change::SetProp { target: s, key: crate::media_use::NAME.into(), value: Some(Value::from("renamed")) }]).unwrap();
        let (v, _) = p.new_version(s, "cut v2", 9).unwrap();
        assert_eq!((p.sequence(v).unwrap().name.as_str(), p.sequence(v).unwrap().props.get(crate::media_use::NAME)), ("cut v2", None));
        let copy = p.sequence(v).unwrap();
        assert_eq!(family(copy), s);
        assert_eq!(copy.props.get(PARENT), Some(&Value::Map(BTreeMap::from([("sequence".into(), Value::Int(s as i64)), ("at".into(), Value::Int(9))]))));
        let items = &copy.tracks[0].items;
        assert_eq!(items.iter().map(origin).collect::<Vec<_>>(), first.iter().map(|f| f.1).collect::<Vec<_>>());
        assert!(items.iter().all(|i| !first.iter().any(|f| f.0 == i.id)), "new ids");
        let t = Spec::from_value(items[1].props.get(TRANSITION).unwrap()).unwrap();
        assert_eq!(t.from, items[0].id, "its transition points at the copy's own item");
        // One more version of the copy is still of the first one's family.
        let (w, _) = p.new_version(v, "cut v3", 10).unwrap();
        assert_eq!(family(p.sequence(w).unwrap()), s);
    }
}
