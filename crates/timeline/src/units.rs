//! Where each thing in a project lives when the project is kept as files of its own: the
//! project file (the bin tree, project properties and anything in no bin), a file per
//! bin (the clips and other objects it holds, and its contents list), and a file per
//! sequence (its tracks and items). Annotations live with what they are on.
//!
//! A unit's content is what its file holds. `Units` keeps track of which unit each
//! object, sequence, annotation and relationship is in, so an edit says which files it
//! changed; `changes_to` turns what the project holds of some units into what those
//! units' files say now (another machine's edit read back), in an order that applies.

use std::collections::{BTreeMap, BTreeSet, HashMap};

use serde::{Deserialize, Serialize};

use crate::media_use::{BIN, CONTENTS};
use crate::model::{Annotation, Id, Loc, Object, Relationship, Sequence, Track};
use crate::{Change, Project, Props, Value};

/// A folder in the bin tree: it holds bins, never clips.
pub const FOLDER: &str = "editbrain.folder";

/// One file of a project.
#[derive(Clone, Copy, Debug, PartialEq, Eq, PartialOrd, Ord, Hash, Serialize, Deserialize)]
pub enum Unit {
    /// The project file: the bin tree, project properties, anything in no bin.
    Project,
    /// A bin's file, by the bin's id: what it holds, and its contents list.
    Bin(Id),
    /// A sequence's file, by its id.
    Sequence(Id),
}

/// What one unit holds.
#[derive(Clone, Debug, Default, PartialEq, Serialize, Deserialize)]
pub struct Content {
    /// The project's own properties (the project unit), or a bin's contents list (a
    /// bin's unit, as `editbrain.contents`).
    #[serde(default, skip_serializing_if = "BTreeMap::is_empty")]
    pub props: Props,
    #[serde(default, skip_serializing_if = "BTreeMap::is_empty")]
    pub objects: BTreeMap<Id, Object>,
    #[serde(default, skip_serializing_if = "BTreeMap::is_empty")]
    pub sequences: BTreeMap<Id, Sequence>,
    #[serde(default, skip_serializing_if = "BTreeMap::is_empty")]
    pub annotations: BTreeMap<Id, Annotation>,
    #[serde(default, skip_serializing_if = "BTreeMap::is_empty")]
    pub relationships: BTreeMap<Id, Relationship>,
    /// A sequence's unit: a copy of each clip it plays (and each clip those play: a
    /// subclip's clip, a multicam's angles), kept up to date by whoever changes one, so
    /// the sequence opens and plays without reading their bins.
    #[serde(default, skip_serializing_if = "BTreeMap::is_empty")]
    pub copies: BTreeMap<Id, Object>,
}

impl Content {
    pub fn is_empty(&self) -> bool {
        self.props.is_empty() && self.objects.is_empty() && self.sequences.is_empty() && self.annotations.is_empty() && self.relationships.is_empty()
    }
}

/// The clips sequence `s` plays: each its items name, and each those play (a subclip's
/// clip, a multicam's angles), as far as the project holds them.
pub fn plays(p: &Project, s: Id) -> BTreeSet<Id> {
    let mut out = BTreeSet::new();
    let Some(seq) = p.sequences.get(&s) else { return out };
    let mut todo: Vec<Id> = seq
        .tracks
        .iter()
        .flat_map(|t| &t.items)
        .filter_map(|it| if let crate::Source::Clip { clip, .. } = &it.source { Some(*clip) } else { None })
        .collect();
    while let Some(id) = todo.pop() {
        if !out.insert(id) {
            continue;
        }
        let Some(o) = p.objects.get(&id) else { continue };
        if let Some(Value::Int(of)) = o.props.get(crate::clip::SUBCLIP_OF)
            && let Ok(of) = u64::try_from(*of)
        {
            todo.push(of);
        }
        if o.kind == crate::multicam::MULTICAM {
            todo.extend(p.angles(id).unwrap_or_default().iter().flat_map(|a| p.angle_clips(a)));
        }
    }
    out
}

/// The ids a bin's contents list names.
pub fn contents_of(o: &Object) -> Vec<Id> {
    match o.props.get(CONTENTS) {
        Some(Value::List(ids)) => ids.iter().filter_map(|v| if let Value::Int(i) = v { u64::try_from(*i).ok() } else { None }).collect(),
        _ => Vec::new(),
    }
}

fn is_tree(o: &Object) -> bool {
    o.kind == BIN || o.kind == FOLDER
}

/// What a project's index keeps of one bin or sequence, so the project opens without
/// reading it: what it holds, what it plays, what media it uses.
#[derive(Clone, Debug, Default, PartialEq, Serialize, Deserialize)]
pub struct Row {
    pub name: String,
    /// Every id it holds: objects, annotations, relationships; a sequence's tracks and
    /// items too, so a change naming one finds it.
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    pub ids: Vec<Id>,
    /// A bin's contents list, in order.
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    pub contents: Vec<Id>,
    /// A sequence's clips played (`plays`).
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    pub plays: Vec<Id>,
    /// The media keys it uses: a bin's by the clips it lists, a sequence's by its items.
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    pub media: Vec<String>,
    /// How many clips it holds.
    #[serde(default)]
    pub clips: usize,
    /// The media of rendered clips it holds (Render.bin), which a delete offers to keep.
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    pub rendered: Vec<String>,
    /// The objects it holds itself (not a sequence's copies), as a JSON list, so what is
    /// asked of every clip is answered without reading a bin (a bin
    /// is read only when it is opened). Empty: not kept (a row an older engine wrote),
    /// so the bin is read before it is answered from; "[]" when it holds none.
    #[serde(default, skip_serializing_if = "String::is_empty")]
    pub objects: String,
}

/// `ids`' objects, those the project holds, as the JSON list a row keeps (`Row::objects`).
pub fn objects_json(p: &Project, ids: impl IntoIterator<Item = Id>) -> String {
    let list: Vec<&Object> = ids.into_iter().filter_map(|id| p.objects.get(&id)).collect();
    serde_json::to_string(&list).unwrap_or_else(|_| "[]".into())
}

/// The index row of `unit` as the project holds it now (None: not a bin or sequence it
/// has).
pub fn row(p: &Project, units: &Units, unit: Unit) -> Option<Row> {
    let mut r = Row::default();
    let held: Vec<Id> = units.members.get(&unit).map(|m| m.iter().copied().collect()).unwrap_or_default();
    let mut media: BTreeSet<String> = BTreeSet::new();
    match unit {
        Unit::Project => return None,
        Unit::Bin(b) => {
            let bin = p.objects.get(&b).filter(|o| o.kind == BIN)?;
            r.name = p.name_of(b);
            r.contents = contents_of(bin);
            for &id in &r.contents {
                media.extend(p.media_of(id));
            }
        }
        Unit::Sequence(s) => {
            let seq = p.sequences.get(&s)?;
            r.name = seq.name.clone();
            for t in &seq.tracks {
                r.ids.push(t.id);
                for it in &t.items {
                    r.ids.push(it.id);
                    match &it.source {
                        crate::Source::Media { media: m, .. } => {
                            media.insert(m.clone());
                        }
                        crate::Source::Clip { clip, .. } => media.extend(p.media_of(*clip)),
                        crate::Source::Sequence { .. } | crate::Source::Caption { .. } => {}
                    }
                }
            }
            r.plays = plays(p, s).into_iter().collect();
        }
    }
    r.objects = objects_json(p, held.iter().copied().filter(|&id| !units.is_away(id)));
    for id in held {
        if let Some(o) = p.objects.get(&id) {
            if o.kind == crate::clip::CLIP {
                r.clips += 1;
                if o.props.get("editbrain.rendered") == Some(&Value::Bool(true)) {
                    r.rendered.extend(p.clip_tracks(id).unwrap_or_default().into_iter().map(|t| t.media));
                }
            }
        }
        r.ids.push(id);
    }
    r.media = media.into_iter().collect();
    Some(r)
}

/// Which unit each thing is in, kept up to date as edits are made.
#[derive(Clone, Debug, Default)]
pub struct Units {
    /// The bin each object or sequence is listed in (the first bin, by id, when more
    /// than one lists it).
    bin_of: HashMap<Id, Id>,
    /// Objects, sequences, annotations and relationships, by unit.
    of: HashMap<Id, Unit>,
    members: HashMap<Unit, BTreeSet<Id>>,
    /// Objects held only as a sequence's copies, their own unit (a bin not read): where
    /// they belong though nothing here lists them.
    away: HashMap<Id, Unit>,
    /// The sequences playing each clip (as `plays` says), so a clip changed rewrites
    /// their copies.
    played_by: HashMap<Id, BTreeSet<Id>>,
    plays_of: HashMap<Id, BTreeSet<Id>>,
}

fn bins(p: &Project) -> HashMap<Id, Id> {
    let mut out = HashMap::new();
    for b in p.objects.values().filter(|o| o.kind == BIN) {
        for id in contents_of(b) {
            out.entry(id).or_insert(b.id);
        }
    }
    out
}

impl Units {
    pub fn build(p: &Project) -> Units {
        Units::build_with(p, HashMap::new())
    }

    /// build, with `away`: objects held as copies, and the unit each belongs to.
    pub fn build_with(p: &Project, away: HashMap<Id, Unit>) -> Units {
        let mut u = Units { bin_of: bins(p), away, ..Default::default() };
        let ids: Vec<Id> = p.objects.keys().chain(p.sequences.keys()).chain(p.annotations.keys()).chain(p.relationships.keys()).copied().collect();
        for id in ids {
            let h = u.home(p, id);
            u.place(id, h);
        }
        for &s in p.sequences.keys() {
            u.replay(p, s);
        }
        u
    }

    /// Note again which clips sequence `s` plays.
    fn replay(&mut self, p: &Project, s: Id) {
        for id in self.plays_of.remove(&s).unwrap_or_default() {
            if let Some(b) = self.played_by.get_mut(&id) {
                b.remove(&s);
                if b.is_empty() {
                    self.played_by.remove(&id);
                }
            }
        }
        if !p.sequences.contains_key(&s) {
            return;
        }
        let now = plays(p, s);
        for &id in &now {
            self.played_by.entry(id).or_default().insert(s);
        }
        self.plays_of.insert(s, now);
    }

    /// The sequences (of those the project holds) playing clip `id`.
    pub fn played_by(&self, id: Id) -> BTreeSet<Id> {
        self.played_by.get(&id).cloned().unwrap_or_default()
    }

    /// The clips sequence `s` plays, as last noted.
    pub fn plays_of(&self, s: Id) -> BTreeSet<Id> {
        self.plays_of.get(&s).cloned().unwrap_or_default()
    }

    /// The unit `id` is in by what the project holds now: anything inside a sequence is
    /// in the sequence's; None for an id the project does not have.
    pub fn home(&self, p: &Project, id: Id) -> Option<Unit> {
        self.home_in(p, id, 0)
    }

    fn home_in(&self, p: &Project, id: Id, depth: u32) -> Option<Unit> {
        if depth > 8 {
            return Some(Unit::Project);
        }
        Some(match *p.index.get(&id)? {
            Loc::Project => Unit::Project,
            Loc::Sequence => Unit::Sequence(id),
            Loc::Track(s) => Unit::Sequence(s),
            Loc::Item(t) => Unit::Sequence(p.track_sequence(t).ok()?),
            Loc::Annotation => return self.home_in(p, p.annotations.get(&id)?.target, depth + 1),
            Loc::Relationship => match p.relationships.get(&id)?.members.first() {
                Some(&m) => self.home_in(p, m, depth + 1).unwrap_or(Unit::Project),
                None => Unit::Project,
            },
            Loc::Object => {
                let o = p.objects.get(&id)?;
                if is_tree(o) {
                    Unit::Project
                } else if let Some(&u) = self.away.get(&id) {
                    // Held as a copy: its own unit's (not read), whichever bin read lists it too.
                    u
                } else {
                    match self.bin_of.get(&id).filter(|b| p.objects.get(b).is_some_and(|b| b.kind == BIN)) {
                        Some(&b) => Unit::Bin(b),
                        None => Unit::Project,
                    }
                }
            }
        })
    }

    fn place(&mut self, id: Id, unit: Option<Unit>) {
        if let Some(old) = self.of.remove(&id)
            && let Some(m) = self.members.get_mut(&old)
        {
            m.remove(&id);
            if m.is_empty() {
                self.members.remove(&old);
            }
        }
        if let Some(u) = unit {
            self.of.insert(id, u);
            self.members.entry(u).or_default().insert(id);
        }
    }

    /// Objects now held as copies only, each with the unit it belongs to; and those whose
    /// unit is read again, held as copies no longer.
    pub fn set_away(&mut self, p: &Project, add: HashMap<Id, Unit>, gone: &[Id]) {
        for id in gone {
            self.away.remove(id);
        }
        let ids: Vec<Id> = add.keys().chain(gone.iter()).copied().collect();
        self.away.extend(add);
        for id in ids {
            let h = self.home(p, id);
            self.place(id, h);
        }
    }

    /// Every object held only as a copy, with the unit it belongs to.
    pub fn away(&self) -> HashMap<Id, Unit> {
        self.away.clone()
    }

    /// What `unit` holds, by id.
    pub fn members_of(&self, unit: Unit) -> Vec<Id> {
        self.members.get(&unit).map(|m| m.iter().copied().collect()).unwrap_or_default()
    }

    /// Whether `id` is held only as a copy.
    pub fn is_away(&self, id: Id) -> bool {
        self.away.contains_key(&id)
    }

    /// The unit an object, sequence, annotation or relationship was last placed in.
    pub fn unit_of(&self, id: Id) -> Option<Unit> {
        self.of.get(&id).copied()
    }

    /// Every unit the project has: the project, each bin and each sequence.
    pub fn all(&self, p: &Project) -> BTreeSet<Unit> {
        let mut out = BTreeSet::from([Unit::Project]);
        out.extend(p.objects.values().filter(|o| o.kind == BIN).map(|o| Unit::Bin(o.id)));
        out.extend(p.sequences.keys().map(|&s| Unit::Sequence(s)));
        out
    }

    /// What `unit` holds of the project as it is now; None for a bin or sequence the
    /// project no longer has.
    pub fn content(&self, p: &Project, unit: Unit) -> Option<Content> {
        let mut c = Content::default();
        match unit {
            Unit::Project => c.props = p.props.clone(),
            Unit::Bin(b) => {
                let bin = p.objects.get(&b).filter(|o| o.kind == BIN)?;
                if let Some(v) = bin.props.get(CONTENTS) {
                    c.props.insert(CONTENTS.into(), v.clone());
                }
            }
            Unit::Sequence(s) => {
                c.sequences.insert(s, p.sequences.get(&s)?.clone());
                for id in plays(p, s) {
                    if let Some(o) = p.objects.get(&id) {
                        c.copies.insert(id, o.clone());
                    }
                }
            }
        }
        for &id in self.members.get(&unit).into_iter().flatten() {
            if let Some(o) = p.objects.get(&id) {
                let mut o = o.clone();
                if o.kind == BIN {
                    o.props.remove(CONTENTS); // in the bin's own unit
                }
                c.objects.insert(id, o);
            } else if let Some(a) = p.annotations.get(&id) {
                c.annotations.insert(id, a.clone());
            } else if let Some(r) = p.relationships.get(&id) {
                c.relationships.insert(id, r.clone());
            }
        }
        Some(c)
    }

    /// After `changes` were applied to `p`: place what they touched, and return the units
    /// they changed, as those were before and are now.
    pub fn update(&mut self, p: &Project, changes: &[Change]) -> BTreeSet<Unit> {
        let mut touched = BTreeSet::new();
        // Things changed themselves, and things a contents list change may have moved.
        let mut again: BTreeSet<Id> = BTreeSet::new();
        let mut listed: BTreeSet<Id> = BTreeSet::new();
        let mut rebin = false;
        // Objects changed: the sequences playing them have copies to write again.
        let mut changed: BTreeSet<Id> = BTreeSet::new();
        // A track's sequence, from the project or from a change that removed the track: the
        // changes' tracks found once (each item's search of them all, when bins and
        // sequences were let go, was most of the 2.5 s a feature project's 102 took).
        let mut changed_tracks: HashMap<Id, Id> = HashMap::new();
        for c in changes {
            if let Change::RemoveTrack { sequence, track: t, .. } | Change::AddTrack { sequence, track: t, .. } = c {
                changed_tracks.entry(t.id).or_insert(*sequence);
            }
        }
        let seq_of_track = |track: Id| -> Option<Id> { p.track_sequence(track).ok().or_else(|| changed_tracks.get(&track).copied()) };
        for c in changes {
            match c {
                Change::AddSequence(s) | Change::RemoveSequence(s) => {
                    touched.insert(Unit::Sequence(s.id));
                    again.insert(s.id);
                }
                Change::AddTrack { sequence, .. }
                | Change::RemoveTrack { sequence, .. }
                | Change::RenameTrack { sequence, .. }
                | Change::RenumberTrack { sequence, .. }
                | Change::SetRate { sequence, .. } => {
                    touched.insert(Unit::Sequence(*sequence));
                }
                Change::AddItem { track, .. } | Change::RemoveItem { track, .. } | Change::Shift { track, .. } => {
                    if let Some(s) = seq_of_track(*track) {
                        touched.insert(Unit::Sequence(s));
                    }
                }
                Change::SetProp { target, key, .. } => {
                    // A bin's contents list (of a bin still here, or one this removed).
                    if key == CONTENTS && (p.objects.get(target).is_some_and(|o| o.kind == BIN) || !p.contains(*target)) {
                        touched.insert(Unit::Bin(*target));
                        rebin = true;
                        // What it listed before and lists now may have moved.
                        listed.extend(self.bin_of.iter().filter(|(_, b)| *b == target).map(|(&id, _)| id));
                        if let Some(o) = p.objects.get(target) {
                            listed.extend(contents_of(o));
                        }
                        continue;
                    }
                    changed.insert(*target);
                    match p.index.get(target) {
                        Some(Loc::Project) => {
                            touched.insert(Unit::Project);
                        }
                        Some(Loc::Track(s)) => {
                            touched.insert(Unit::Sequence(*s));
                        }
                        Some(Loc::Item(t)) => {
                            if let Some(s) = seq_of_track(*t) {
                                touched.insert(Unit::Sequence(s));
                            }
                        }
                        Some(Loc::Sequence) => {
                            touched.insert(Unit::Sequence(*target));
                        }
                        _ => match self.unit_of(*target) {
                            Some(u) => {
                                touched.insert(u);
                            }
                            None => {
                                again.insert(*target);
                            }
                        },
                    }
                }
                Change::AddAnnotation(a) | Change::RemoveAnnotation(a) => {
                    again.insert(a.id);
                }
                Change::AddRelationship(r) | Change::RemoveRelationship(r) => {
                    again.insert(r.id);
                }
                Change::AddObject(o) | Change::RemoveObject(o) => {
                    // A copy gone is held as one no longer: made again, it is where it is made.
                    if matches!(c, Change::RemoveObject(_)) && !p.objects.contains_key(&o.id) {
                        self.away.remove(&o.id);
                    }
                    again.insert(o.id);
                    changed.insert(o.id);
                    if o.kind == BIN {
                        touched.insert(Unit::Bin(o.id));
                        rebin = true;
                        listed.extend(contents_of(o));
                        listed.extend(self.bin_of.iter().filter(|(_, b)| **b == o.id).map(|(&id, _)| id));
                    }
                }
            }
        }
        if rebin {
            self.bin_of = bins(p);
        }
        let mut moved = BTreeSet::new();
        for &id in again.iter().chain(listed.difference(&again)) {
            let old = self.unit_of(id);
            let new = self.home(p, id);
            if again.contains(&id) || old != new {
                touched.extend(old);
                touched.extend(new);
            }
            if old != new {
                self.place(id, new);
                if p.objects.contains_key(&id) {
                    moved.insert(id);
                }
            }
        }
        for id in &changed {
            touched.extend(self.played_by(*id).into_iter().map(Unit::Sequence));
        }
        for u in &touched {
            if let Unit::Sequence(s) = u {
                self.replay(p, *s);
            }
        }
        // Annotations go with what they are on.
        if !moved.is_empty() {
            let on: Vec<Id> = p.annotations.values().filter(|a| moved.contains(&a.target)).map(|a| a.id).collect();
            for id in on {
                let (old, new) = (self.unit_of(id), self.home(p, id));
                if old != new {
                    touched.extend(old);
                    touched.extend(new);
                    self.place(id, new);
                }
            }
        }
        touched
    }
}

/// Order objects so each is removed before what it depends on: multicams before their
/// angles, subclips before their clips.
fn removal_rank(o: &Object) -> u8 {
    if o.kind == crate::multicam::MULTICAM {
        0
    } else if o.props.contains_key(crate::clip::SUBCLIP_OF) {
        1
    } else {
        2
    }
}

fn prop_changes(target: Id, old: &Props, new: &Props, skip: Option<&str>, out: &mut Vec<Change>) {
    for (k, v) in new {
        if Some(k.as_str()) != skip && old.get(k) != Some(v) {
            out.push(Change::SetProp { target, key: k.clone(), value: Some(v.clone()) });
        }
    }
    for k in old.keys() {
        if Some(k.as_str()) != skip && !new.contains_key(k) {
            out.push(Change::SetProp { target, key: k.clone(), value: None });
        }
    }
}

fn empty_track(t: &Track) -> Track {
    Track { items: Vec::new(), ..t.clone() }
}

/// The changes that make what the project holds of each unit (`old`, as `Units::content`
/// gives it, or an empty content for a unit the project does not have) into `new` (None:
/// the unit is gone). Removals come before additions, objects before the items that play
/// them, and annotations after what they are on.
///
/// The units are compared as one, so something moved from one to another (a clip moved
/// between bins) is changed where it is, not removed and made again. With `p`, something
/// a new content has that the project holds in a unit not among these (the bin a clip
/// moved from, not yet read back) is compared with what the project holds of it.
pub fn changes_to(p: Option<&Project>, units: &[(Unit, Content, Option<Content>)]) -> Vec<Change> {
    let (mut drop_marks, mut drop_items, mut add_objects, mut props, mut add_seqs, mut add_items, mut drop_objects, mut add_marks) =
        (vec![], vec![], vec![], vec![], vec![], vec![], vec![], vec![]);
    let mut dropping: Vec<Object> = Vec::new();
    let (mut old, mut new) = (Content::default(), Content::default());
    for (unit, was, now) in units {
        match unit {
            Unit::Project => prop_changes(1, &was.props, now.as_ref().map_or(&Props::new(), |n| &n.props), None, &mut props),
            Unit::Bin(b) => match (was.props.get(CONTENTS), now.as_ref().and_then(|n| n.props.get(CONTENTS))) {
                (a, Some(v)) if a != Some(v) => props.push(Change::SetProp { target: *b, key: CONTENTS.into(), value: Some(v.clone()) }),
                (Some(_), None) => props.push(Change::SetProp { target: *b, key: CONTENTS.into(), value: None }),
                _ => {}
            },
            Unit::Sequence(_) => {}
        }
        old.objects.extend(was.objects.clone());
        old.sequences.extend(was.sequences.clone());
        old.annotations.extend(was.annotations.clone());
        old.relationships.extend(was.relationships.clone());
        if let Some(n) = now {
            new.objects.extend(n.objects.clone());
            new.sequences.extend(n.sequences.clone());
            new.annotations.extend(n.annotations.clone());
            new.relationships.extend(n.relationships.clone());
        }
    }
    if let Some(p) = p {
        for id in new.objects.keys() {
            if !old.objects.contains_key(id)
                && let Some(o) = p.objects.get(id)
            {
                let mut o = o.clone();
                if o.kind == BIN {
                    o.props.remove(CONTENTS);
                }
                old.objects.insert(*id, o);
            }
        }
        for id in new.sequences.keys() {
            if !old.sequences.contains_key(id)
                && let Some(s) = p.sequences.get(id)
            {
                old.sequences.insert(*id, s.clone());
            }
        }
        for id in new.annotations.keys() {
            if !old.annotations.contains_key(id)
                && let Some(a) = p.annotations.get(id)
            {
                old.annotations.insert(*id, a.clone());
            }
        }
        for id in new.relationships.keys() {
            if !old.relationships.contains_key(id)
                && let Some(r) = p.relationships.get(id)
            {
                old.relationships.insert(*id, r.clone());
            }
        }
    }
    {
        let (old, new) = (&old, &new);
        // Annotations and relationships: removed or changed ones go first, back after.
        for (id, a) in &old.annotations {
            if new.annotations.get(id) != Some(a) {
                drop_marks.push(Change::RemoveAnnotation(a.clone()));
            }
        }
        for (id, a) in &new.annotations {
            if old.annotations.get(id) != Some(a) {
                add_marks.push(Change::AddAnnotation(a.clone()));
            }
        }
        for (id, r) in &old.relationships {
            if new.relationships.get(id) != Some(r) {
                drop_marks.push(Change::RemoveRelationship(r.clone()));
            }
        }
        for (id, r) in &new.relationships {
            if old.relationships.get(id) != Some(r) {
                add_marks.push(Change::AddRelationship(r.clone()));
            }
        }
        // Objects: a bin's contents list is its own unit's, never its object's.
        for (id, o) in &new.objects {
            match old.objects.get(id) {
                None => add_objects.push(Change::AddObject(o.clone())),
                Some(was) if was.kind != o.kind => {
                    dropping.push(was.clone());
                    add_objects.push(Change::AddObject(o.clone()));
                }
                Some(was) => prop_changes(*id, &was.props, &o.props, (o.kind == BIN).then_some(CONTENTS), &mut add_objects),
            }
        }
        for (id, o) in &old.objects {
            if !new.objects.contains_key(id) {
                dropping.push(o.clone());
            }
        }
        // Sequences.
        for (id, s) in &old.sequences {
            match new.sequences.get(id) {
                Some(n) if n == s => {}
                Some(n) if n.rate == s.rate && n.name == s.name && same_order(s, n) => {
                    // Changed in place: tracks gone, items gone or changed, out first.
                    for t in s.tracks.iter() {
                        let nt = n.tracks.iter().find(|x| x.id == t.id);
                        for i in &t.items {
                            let keep = nt.and_then(|nt| nt.items.iter().find(|x| x.id == i.id));
                            if keep.is_none_or(|k| !same_but_props(k, i)) {
                                drop_items.push(Change::RemoveItem { track: t.id, item: i.clone() });
                            }
                        }
                    }
                    for (index, t) in s.tracks.iter().enumerate().rev() {
                        if !n.tracks.iter().any(|x| x.id == t.id) {
                            drop_items.push(Change::RemoveTrack { sequence: *id, index, track: empty_track(t) });
                        }
                    }
                    prop_changes(*id, &s.props, &n.props, None, &mut add_seqs);
                    for (index, t) in n.tracks.iter().enumerate() {
                        match s.tracks.iter().find(|x| x.id == t.id) {
                            None => {
                                add_seqs.push(Change::AddTrack { sequence: *id, index, track: empty_track(t) });
                                add_items.extend(t.items.iter().map(|i| Change::AddItem { track: t.id, item: i.clone() }));
                            }
                            Some(was) => {
                                if was.name != t.name {
                                    add_seqs.push(Change::RenameTrack { sequence: *id, track: t.id, name: t.name.clone() });
                                }
                                if was.number != t.number {
                                    add_seqs.push(Change::RenumberTrack { sequence: *id, track: t.id, number: t.number });
                                }
                                prop_changes(t.id, &was.props, &t.props, None, &mut add_seqs);
                                for i in &t.items {
                                    match was.items.iter().find(|x| x.id == i.id) {
                                        Some(w) if same_but_props(w, i) => prop_changes(i.id, &w.props, &i.props, None, &mut add_items),
                                        _ => add_items.push(Change::AddItem { track: t.id, item: i.clone() }),
                                    }
                                }
                            }
                        }
                    }
                }
                other => {
                    // Gone, or made again from nothing.
                    remove_sequence(s, &mut drop_items);
                    if let Some(n) = other {
                        add_sequence(n, &mut add_seqs, &mut add_items);
                    }
                }
            }
        }
        for (id, n) in &new.sequences {
            if !old.sequences.contains_key(id) {
                add_sequence(n, &mut add_seqs, &mut add_items);
            }
        }
    }
    dropping.sort_by_key(|o| (removal_rank(o), o.id));
    drop_objects.extend(dropping.into_iter().map(Change::RemoveObject));
    [drop_marks, drop_items, add_objects, props, add_seqs, add_items, drop_objects, add_marks].concat()
}

/// The tracks both have, in the same order: then removing the tracks only `a` has and
/// adding those only `b` has, each at its index, makes `a`'s tracks into `b`'s.
fn same_order(a: &Sequence, b: &Sequence) -> bool {
    let ka = a.tracks.iter().map(|t| t.id).filter(|id| b.tracks.iter().any(|t| t.id == *id));
    let kb = b.tracks.iter().map(|t| t.id).filter(|id| a.tracks.iter().any(|t| t.id == *id));
    ka.eq(kb)
}

fn same_but_props(a: &crate::Item, b: &crate::Item) -> bool {
    a.start == b.start && a.dur == b.dur && a.source == b.source && a.source_in == b.source_in && a.slip == b.slip
}

fn remove_sequence(s: &Sequence, out: &mut Vec<Change>) {
    for t in &s.tracks {
        out.extend(t.items.iter().map(|i| Change::RemoveItem { track: t.id, item: i.clone() }));
    }
    for (index, t) in s.tracks.iter().enumerate().rev() {
        out.push(Change::RemoveTrack { sequence: s.id, index, track: empty_track(t) });
    }
    out.push(Change::RemoveSequence(Sequence { tracks: Vec::new(), ..s.clone() }));
}

fn add_sequence(s: &Sequence, seqs: &mut Vec<Change>, items: &mut Vec<Change>) {
    seqs.push(Change::AddSequence(Sequence { tracks: Vec::new(), ..s.clone() }));
    for (index, t) in s.tracks.iter().enumerate() {
        seqs.push(Change::AddTrack { sequence: s.id, index, track: empty_track(t) });
        items.extend(t.items.iter().map(|i| Change::AddItem { track: t.id, item: i.clone() }));
    }
}

/// Objects removed in a row checked together from this many on.
const TOGETHER: usize = 64;

/// Apply `changes` one at a time, going on past any that do not apply (what another
/// machine wrote may not fit what this one holds); returns those applied and the errors.
pub fn apply_loosely(p: &mut Project, changes: Vec<Change>) -> (Vec<Change>, Vec<String>) {
    apply_loosely_where(p, changes, None)
}

/// `apply_loosely`, with `still_played` saying whether a clip is played by a sequence
/// that stays (`Project::remove_objects_where`): objects removed are then always checked
/// together, which with it costs nothing that grows with the sequences read.
pub fn apply_loosely_where(p: &mut Project, changes: Vec<Change>, still_played: Option<&dyn Fn(Id) -> bool>) -> (Vec<Change>, Vec<String>) {
    let (mut done, mut errors) = (Vec::new(), Vec::new());
    let mut run: Vec<Object> = Vec::new();
    // Objects removed one after another: checked together (Project::remove_objects).
    // A few at a time (as reading a bin makes them) one by one: the checks together are
    // worked out for the whole project, worth it only for many (reading bins took 354 s
    // in place of 0.3 when every one was checked so).
    let flush = |p: &mut Project, run: &mut Vec<Object>, done: &mut Vec<Change>, errors: &mut Vec<String>| {
        let objs = std::mem::take(run);
        let results = match still_played {
            Some(_) if objs.is_empty() => Vec::new(),
            Some(f) => p.remove_objects_where(objs.clone(), Some(f)),
            None if objs.len() < TOGETHER => objs.iter().map(|o| p.apply(Change::RemoveObject(o.clone()))).collect(),
            None => p.remove_objects(objs.clone()),
        };
        for (o, r) in objs.into_iter().zip(results) {
            match r {
                Ok(_) => done.push(Change::RemoveObject(o)),
                Err(e) => errors.push(e.to_string()),
            }
        }
    };
    for c in changes {
        if let Change::RemoveObject(o) = c {
            run.push(o);
            continue;
        }
        flush(p, &mut run, &mut done, &mut errors);
        match p.apply(c.clone()) {
            Ok(_) => done.push(c),
            Err(e) => errors.push(e.to_string()),
        }
    }
    flush(p, &mut run, &mut done, &mut errors);
    (done, errors)
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::{Item, Source, TrackKind};

    fn obj(id: Id, kind: &str, props: &[(&str, Value)]) -> Object {
        Object { id, kind: kind.into(), props: props.iter().map(|(k, v)| ((*k).into(), v.clone())).collect() }
    }

    fn list(ids: &[Id]) -> Value {
        Value::List(ids.iter().map(|&i| Value::Int(i as i64)).collect())
    }

    /// A project with a folder, two bins, clips in each, one loose, and a sequence.
    fn sample() -> Project {
        let mut p = Project::new();
        let rate = (24, 1);
        let frame = crate::time::frame_flicks(24, 1).unwrap();
        let ch = vec![
            Change::AddObject(obj(10, FOLDER, &[])),
            Change::AddObject(obj(11, BIN, &[("editbrain.name", "Dailies".into()), ("editbrain.parent", Value::Int(10))])),
            Change::AddObject(obj(12, BIN, &[("editbrain.name", "Reels".into())])),
            Change::AddObject(obj(20, crate::clip::CLIP, &[("editbrain.name", "A".into())])),
            Change::AddObject(obj(21, crate::clip::CLIP, &[("editbrain.name", "B".into())])),
            Change::AddObject(obj(22, crate::clip::CLIP, &[("editbrain.name", "loose".into())])),
            Change::SetProp { target: 11, key: CONTENTS.into(), value: Some(list(&[20, 21])) },
            Change::SetProp { target: 12, key: CONTENTS.into(), value: Some(list(&[30])) },
            Change::SetProp { target: 1, key: "editbrain.library".into(), value: Some("lib".into()) },
            Change::AddSequence(Sequence { id: 30, name: "Reel 1".into(), rate, tracks: vec![], props: Props::new() }),
            Change::AddTrack { sequence: 30, index: 0, track: Track { id: 31, kind: TrackKind::Video, name: "V1".into(), number: 1, items: vec![], props: Props::new() } },
            Change::AddItem { track: 31, item: Item { id: 32, start: 0, dur: frame * 10, source: Source::Clip { clip: 20, track: "V1".into() }, source_in: 0, slip: 0, props: Props::new() } },
            Change::AddAnnotation(Annotation { id: 40, kind: "editbrain.marker".into(), target: 20, start: 0, dur: 0, props: Props::new() }),
            Change::AddAnnotation(Annotation { id: 41, kind: "editbrain.marker".into(), target: 31, start: 0, dur: 0, props: Props::new() }),
        ];
        for c in ch {
            p.apply(c).unwrap();
        }
        p
    }

    fn rebuild(p: &Project) -> Project {
        let u = Units::build(p);
        let all: Vec<(Unit, Content, Option<Content>)> = u.all(p).into_iter().map(|k| (k, Content::default(), u.content(p, k))).collect();
        let mut q = Project::new();
        let (_, errors) = apply_loosely(&mut q, changes_to(None, &all));
        assert!(errors.is_empty(), "{errors:?}");
        q
    }

    #[test]
    fn homes() {
        let p = sample();
        let u = Units::build(&p);
        assert_eq!(u.unit_of(10), Some(Unit::Project));
        assert_eq!(u.unit_of(11), Some(Unit::Project));
        assert_eq!(u.unit_of(20), Some(Unit::Bin(11)));
        assert_eq!(u.unit_of(22), Some(Unit::Project));
        assert_eq!(u.unit_of(30), Some(Unit::Sequence(30)));
        assert_eq!(u.unit_of(40), Some(Unit::Bin(11)));
        assert_eq!(u.unit_of(41), Some(Unit::Sequence(30)));
        let b = u.content(&p, Unit::Bin(11)).unwrap();
        assert_eq!(b.props.get(CONTENTS), Some(&list(&[20, 21])));
        assert_eq!(b.objects.len(), 2);
        let pc = u.content(&p, Unit::Project).unwrap();
        assert!(!pc.objects[&11].props.contains_key(CONTENTS));
    }

    #[test]
    fn round_trip() {
        let p = sample();
        assert!(rebuild(&p) == p);
    }

    #[test]
    fn a_move_touches_both_bins_and_moves_the_annotation() {
        let mut p = sample();
        let mut u = Units::build(&p);
        let ch = vec![
            Change::SetProp { target: 11, key: CONTENTS.into(), value: Some(list(&[21])) },
            Change::SetProp { target: 12, key: CONTENTS.into(), value: Some(list(&[30, 20])) },
        ];
        for c in &ch {
            p.apply(c.clone()).unwrap();
        }
        let t = u.update(&p, &ch);
        assert_eq!(t, BTreeSet::from([Unit::Bin(11), Unit::Bin(12)]));
        assert_eq!(u.unit_of(20), Some(Unit::Bin(12)));
        assert_eq!(u.unit_of(40), Some(Unit::Bin(12)));
        assert!(u.content(&p, Unit::Bin(12)).unwrap().objects.contains_key(&20));
    }

    #[test]
    fn changes_to_follows_another_machine() {
        let p = sample();
        // Another machine: trims the item, adds a track, renames a clip, deletes the loose clip.
        let mut q = p.clone();
        let frame = crate::time::frame_flicks(24, 1).unwrap();
        let item = q.sequences[&30].tracks[0].items[0].clone();
        for c in [
            Change::RemoveItem { track: 31, item: item.clone() },
            Change::AddItem { track: 31, item: Item { dur: frame * 5, ..item } },
            Change::AddTrack { sequence: 30, index: 1, track: Track { id: 33, kind: TrackKind::Audio, name: "A1".into(), number: 1, items: vec![], props: Props::new() } },
            Change::SetProp { target: 21, key: "editbrain.name".into(), value: Some("B2".into()) },
            Change::RemoveObject(q.objects[&22].clone()),
        ] {
            q.apply(c).unwrap();
        }
        let (uq, up) = (Units::build(&q), Units::build(&p));
        let mut mine = p.clone();
        let pairs: Vec<_> = up.all(&p).into_iter().map(|k| (k, up.content(&p, k).unwrap(), uq.content(&q, k))).collect();
        let (_, errors) = apply_loosely(&mut mine, changes_to(Some(&p), &pairs));
        assert!(errors.is_empty(), "{errors:?}");
        assert!(mine == q);
    }

    #[test]
    fn objects_removed_together_go_or_stay_as_one_at_a_time() {
        // A played clip, an annotated one, a multicam's angle, a subclip's clip, loose ones;
        // in orders where one going first lets another go.
        let mut p = sample();
        let angles = serde_json::from_value::<Value>(serde_json::json!([{"name": "A", "clip": 50}, {"name": "B", "clip": 51}])).unwrap();
        let more = vec![
            Change::AddObject(obj(50, crate::clip::CLIP, &[])),
            Change::AddObject(obj(51, crate::clip::CLIP, &[])),
            Change::AddObject(obj(52, crate::multicam::MULTICAM, &[(crate::multicam::ANGLES, angles)])),
            Change::AddObject(obj(53, crate::clip::CLIP, &[])),
            Change::AddObject(obj(54, crate::clip::CLIP, &[(crate::clip::SUBCLIP_OF, Value::Int(53))])),
            Change::AddObject(obj(55, crate::clip::CLIP, &[])),
        ];
        for c in more {
            p.apply(c).unwrap();
        }
        let order = [50, 52, 51, 53, 54, 53, 20, 21, 55, 99];
        let objs: Vec<Object> = order.iter().map(|id| p.objects.get(id).cloned().unwrap_or_else(|| obj(*id, crate::clip::CLIP, &[]))).collect();
        let mut one = p.clone();
        let each: Vec<std::result::Result<Change, String>> = objs.iter().map(|o| one.apply(Change::RemoveObject(o.clone())).map_err(|e| e.to_string())).collect();
        let mut all = p.clone();
        let together: Vec<std::result::Result<Change, String>> = all.remove_objects(objs).into_iter().map(|r| r.map_err(|e| e.to_string())).collect();
        assert_eq!(together, each);
        assert_eq!(all.objects, one.objects);
        // 50 refused while its multicam holds it, 51 goes after it; 53 refused, then goes
        // after its subclip; 20 played, 21 and 55 go; 99 was never there.
        let gone: Vec<Id> = order.iter().zip(&each).filter(|(_, r)| r.is_ok()).map(|(i, _)| *i).collect();
        assert_eq!(gone, vec![52, 51, 54, 53, 21, 55]);
    }

    /// Clips leaving memory are asked about of who plays what, as kept, not of every
    /// sequence's items: the same answers, in a time that does not grow with the cuts read.
    #[test]
    fn clips_let_go_of_are_not_checked_against_every_item() {
        let mut p = Project::new();
        let frame = crate::time::frame_flicks(24, 1).unwrap();
        let mut clips = Vec::new();
        for n in 0..2000 {
            let id = p.alloc();
            p.apply(Change::AddObject(obj(id, crate::clip::CLIP, &[("editbrain.name", format!("c{n}").as_str().into())]))).unwrap();
            clips.push(id);
        }
        for s in 0..40 {
            let (seq, _) = p.add_sequence(&format!("cut {s}"), (24, 1)).unwrap();
            let (v1, _) = p.add_track(seq, TrackKind::Video, "V1").unwrap();
            for i in 0..2000 {
                let item = Item { id: p.alloc(), start: i as i64 * frame, dur: frame, source: Source::Clip { clip: clips[(s * 31 + i) % 1900], track: "V1".into() }, source_in: 0, slip: 0, props: Props::new() };
                p.apply(Change::AddItem { track: v1, item }).unwrap();
            }
        }
        // The last hundred clips are in no cut; one of the first is in many.
        let loose: Vec<Object> = clips[1900..1950].iter().map(|id| p.objects[id].clone()).collect();
        let played = p.objects[&clips[5]].clone();
        let u = Units::build(&p);
        let still = |id: Id| !u.played_by(id).is_empty();

        let mut one = p.clone();
        let t = std::time::Instant::now();
        for o in &loose {
            one.apply(Change::RemoveObject(o.clone())).unwrap();
        }
        let by_one = t.elapsed();
        assert!(one.apply(Change::RemoveObject(played.clone())).is_err(), "a clip a cut plays stays");

        let mut asked = p.clone();
        let t = std::time::Instant::now();
        let results = asked.remove_objects_where(loose.clone(), Some(&still));
        let by_asking = t.elapsed();
        assert!(results.iter().all(|r| r.is_ok()), "each goes");
        assert!(asked.remove_objects_where(vec![played], Some(&still))[0].is_err(), "a clip a cut plays stays, asked the kept way");
        assert!(one == asked, "the same project either way");
        assert!(by_asking * 5 < by_one, "asking who plays a clip ({by_asking:?}) is far under going through 80,000 items for each ({by_one:?})");

        // And through apply_loosely_where, a few at a time: together, whatever their number.
        let mut few = p.clone();
        let (done, errors) = apply_loosely_where(&mut few, loose.iter().take(3).map(|o| Change::RemoveObject(o.clone())).collect(), Some(&still));
        assert!(done.len() == 3 && errors.is_empty());
    }

}
