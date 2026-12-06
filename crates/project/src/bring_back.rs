//! A project brought back: what was made and changed in a travel copy of a project put
//! into the project at home.
//!
//! Three projects are read: the one at home (open), the travel copy as it is now, and
//! the travel copy as it left (kept beside it when the copy was made). What differs
//! between the last two is what was done away; only that is brought, so a change made
//! at home meanwhile stays. Nothing at home is removed or replaced:
//!
//! - a sequence changed away comes as a new version beside the one at home (which
//!   nothing changes), under new ids, its parent the one at home;
//! - sequences, bins and clips made away come as they are, under their own ids;
//! - a property changed away (a clip renamed, marked, given a color) is set at home;
//!   where home changed it too the travel's value is taken, and said;
//! - what was put in a bin away is put in it at home, and what was moved to another bin
//!   away is moved; a thing taken out of a bin away stays in it at home;
//! - a marker on a clip added, changed or removed away is at home too.
//!
//! Every change brought is kept as a number in the home project (`BROUGHT`), in the same
//! undo step, so the same copy brought again brings only what is new since: nothing in
//! the travel copy is written. Each bin something came into is marked (`CAME_BACK`).

use std::collections::{BTreeMap, BTreeSet, HashMap};
use std::path::Path;

use timeline::media_use::{BIN, CONTENTS, NAME};
use timeline::units::{self, Content, Unit};
use timeline::{Change, Id, Project, Source, Value};

use crate::{Document, Error, Result};

/// On the home project: what has been brought back already, a number for each change.
pub const BROUGHT: &str = "editbrain.brought_back";
/// On a bin something came back into, and on a sequence that came back: when, and the
/// travel copy's name ({"at", "from"}).
pub const CAME_BACK: &str = "editbrain.came_back";
/// The folder beside a travel copy that keeps the project as it left.
pub const AS_COPIED: &str = ".editbrain-as-copied";

/// A project read whole from its files, nothing written and nothing held open.
pub struct Whole {
    pub uid: String,
    pub project: Project,
    pub settings: BTreeMap<String, serde_json::Value>,
}

/// The project at `path` read whole: its file, and every bin's and sequence's.
pub fn read_whole(path: &Path) -> Result<Whole> {
    if !path.is_file() {
        return Err(Error::State(format!("{} is not there", path.display())));
    }
    let db = crate::read_file(path)?;
    let uid: i64 = db.query_row("SELECT value FROM meta WHERE key = 'uid'", [], |r| r.get(0)).map_err(|_| Error::State(format!("{} is not a project", path.display())))?;
    let (tree, _) = crate::read_tree(&db)?;
    let settings = crate::read_settings(&db)?;
    drop(db);
    let mut all = vec![(Unit::Project, Content::default(), Some(tree))];
    for f in crate::store::list(&crate::store::folder(path)) {
        match crate::store::read_unit(&f) {
            Ok((u, mut c)) => {
                c.copies.clear();
                all.push((u, Content::default(), Some(c)));
            }
            Err(e) => return Err(Error::State(format!("reading {}: {e}", f.display()))),
        }
    }
    let mut project = Project::new();
    let (_, errors) = units::apply_loosely(&mut project, units::changes_to(None, &all));
    for e in errors.iter().take(20) {
        eprintln!("project: reading {}: {e}", path.display());
    }
    Ok(Whole { uid: uid.to_string(), project, settings })
}

/// Where the project as it left is kept, for the travel copy at `travel`.
pub fn as_copied(travel: &Path) -> std::path::PathBuf {
    let dir = travel.parent().unwrap_or(Path::new(".")).join(AS_COPIED);
    dir.join(travel.file_name().unwrap_or_default())
}

/// The number a change is kept by. A copy brought up to date goes on another trip
/// (`trip` over 0): a change made on it is not one of the same words brought before.
fn number(trip: u64, text: &str) -> i64 {
    if trip == 0 {
        return (shared::fnv(text.as_bytes()) >> 2) as i64;
    }
    (shared::fnv(format!("trip {trip} {text}").as_bytes()) >> 2) as i64
}

/// A project file's id and its `copied` setting (what CopyProjectOut wrote in a copy),
/// read from the file alone.
pub fn read_copied(path: &Path) -> Result<(String, Option<serde_json::Value>)> {
    let db = crate::read_file(path)?;
    let uid: i64 = db.query_row("SELECT value FROM meta WHERE key = 'uid'", [], |r| r.get(0)).map_err(|_| Error::State(format!("{} is not a project", path.display())))?;
    let copied = crate::read_settings(&db)?.remove("copied");
    Ok((uid.to_string(), copied))
}

fn json<T: serde::Serialize>(v: &T) -> String {
    serde_json::to_string(v).unwrap_or_default()
}

fn ints(v: Option<&Value>) -> Vec<i64> {
    match v {
        Some(Value::List(l)) => l.iter().filter_map(|v| if let Value::Int(i) = v { Some(*i) } else { None }).collect(),
        _ => Vec::new(),
    }
}

fn contents(p: &Project, bin: Id) -> Vec<Id> {
    p.objects.get(&bin).map(units::contents_of).unwrap_or_default()
}

fn list(ids: &[Id]) -> Value {
    Value::List(ids.iter().map(|i| Value::Int(*i as i64)).collect())
}

/// A sequence's own ids: itself, its tracks and its items.
fn ids_of(s: &timeline::Sequence) -> Vec<Id> {
    let mut out = vec![s.id];
    for t in &s.tracks {
        out.push(t.id);
        out.extend(t.items.iter().map(|i| i.id));
    }
    out
}

/// A sequence as text, with the annotations and relationships on it: two that say the
/// same are the same cut.
fn said(p: &Project, s: &timeline::Sequence) -> String {
    let ids: BTreeSet<Id> = ids_of(s).into_iter().collect();
    let notes: Vec<_> = p.annotations.values().filter(|a| ids.contains(&a.target)).collect();
    let rels: Vec<_> = p.relationships.values().filter(|r| !r.members.is_empty() && r.members.iter().all(|m| ids.contains(m))).collect();
    format!("{}{}{}", json(s), json(&notes), json(&rels))
}

fn name_of(s: &timeline::Sequence) -> String {
    match s.props.get(NAME) {
        Some(Value::Text(t)) => t.clone(),
        _ => s.name.clone(),
    }
}

/// `p` without the originals kept beside their versions (`TRAVEL_ORIGINAL`): they are
/// what is at home, so nothing of them is a change made away.
fn without_kept(mut p: Project) -> Project {
    let kept: Vec<Id> = p.sequences.values().filter(|s| s.props.contains_key(crate::TRAVEL_ORIGINAL)).map(|s| s.id).collect();
    if kept.is_empty() {
        return p;
    }
    let ids: BTreeSet<Id> = kept.iter().filter_map(|id| p.sequences.get(id)).flat_map(ids_of).collect();
    p.annotations.retain(|_, a| !ids.contains(&a.target));
    p.relationships.retain(|_, r| !r.members.iter().any(|m| ids.contains(m)));
    for id in &kept {
        p.sequences.remove(id);
    }
    for o in p.objects.values_mut().filter(|o| o.kind == BIN) {
        let l = units::contents_of(o);
        if l.iter().any(|i| ids.contains(i)) {
            o.props.insert(CONTENTS.into(), list(&l.into_iter().filter(|i| !ids.contains(i)).collect::<Vec<_>>()));
        }
    }
    p
}

/// What was done away: the travel copy as it left and as it is, and what differs.
pub struct Away {
    pub base: Project,
    pub away: Project,
    /// The changes that make the first into the second.
    changes: Vec<Change>,
    /// Every id inside a sequence that was there when the copy left.
    inside: BTreeSet<Id>,
    /// The sequences changed away, each with its number.
    versions: Vec<(Id, i64)>,
    /// The bin each thing is in, away.
    bin_of: HashMap<Id, Id>,
    /// Which trip of the copy this is (0 the first).
    trip: u64,
}

impl Away {
    pub fn of(base: Project, away: Project) -> Away {
        Away::of_trip(base, away, 0)
    }

    /// `of`, for a copy on its `trip`th trip after the first (the `trip` its `copied`
    /// setting says).
    pub fn of_trip(base: Project, away: Project, trip: u64) -> Away {
        let (base, away) = (without_kept(base), without_kept(away));
        let whole = |p: &Project| Content { props: p.props.clone(), objects: p.objects.clone(), sequences: p.sequences.clone(), annotations: p.annotations.clone(), relationships: p.relationships.clone(), copies: Default::default() };
        let changes = units::changes_to(None, &[(Unit::Project, whole(&base), Some(whole(&away)))]);
        let inside = base.sequences.values().flat_map(ids_of).chain(away.sequences.values().filter(|s| base.sequences.contains_key(&s.id)).flat_map(ids_of)).collect();
        let mut versions = Vec::new();
        for (id, s) in &away.sequences {
            if let Some(was) = base.sequences.get(id) {
                let now = said(&away, s);
                if now != said(&base, was) {
                    versions.push((*id, number(trip, &format!("version {id} {now}"))));
                }
            }
        }
        let mut bin_of = HashMap::new();
        for b in away.objects.values().filter(|o| o.kind == BIN) {
            for id in units::contents_of(b) {
                bin_of.insert(id, b.id);
            }
        }
        Away { base, away, changes, inside, versions, bin_of, trip }
    }

    /// What the home project has to have read before `plan`: bins, and the ids of what
    /// is changed or played.
    pub fn needs(&self) -> (Vec<Unit>, Vec<Id>) {
        let mut bins = BTreeSet::new();
        let mut ids = BTreeSet::new();
        let held = |id: Id, bins: &mut BTreeSet<Id>| {
            if let Some(b) = self.bin_of.get(&id) {
                bins.insert(*b);
            }
        };
        for c in &self.changes {
            for id in crate::named_ids(std::slice::from_ref(c)) {
                if self.base.objects.contains_key(&id) {
                    ids.insert(id);
                    held(id, &mut bins);
                }
            }
        }
        for b in self.away.objects.values().filter(|o| o.kind == BIN) {
            if self.base.objects.get(&b.id).map(units::contents_of) != Some(units::contents_of(b)) {
                bins.insert(b.id);
            }
        }
        for (s, _) in &self.versions {
            held(*s, &mut bins);
            for i in self.away.sequences[s].tracks.iter().flat_map(|t| &t.items) {
                if let Source::Clip { clip, .. } = &i.source {
                    ids.insert(*clip);
                }
            }
        }
        (bins.into_iter().filter(|b| self.base.objects.contains_key(b)).map(Unit::Bin).collect(), ids.into_iter().collect())
    }
}

/// A sequence to bring as a new version.
struct Version {
    sequence: Id,
    name: String,
    /// The bin at home it goes in, if that is there.
    bin: Option<Id>,
}

/// What bringing back would do to the home project as it is now.
pub struct Plan {
    first: Vec<Change>,
    versions: Vec<Version>,
    /// Each home bin's contents as they will be (but for the versions put in after).
    lists: BTreeMap<Id, Vec<Id>>,
    numbers: Vec<i64>,
    marked: BTreeSet<Id>,
    came: Vec<Id>,
    pub report: serde_json::Value,
}

impl Plan {
    pub fn nothing(&self) -> bool {
        self.first.is_empty() && self.versions.is_empty() && self.lists.is_empty()
    }
}

/// The plan for `home` as it is: `known` says whether home has an id anywhere (read or
/// not), `names` are its sequences' names.
pub fn plan(a: &Away, home: &Project, known: &dyn Fn(Id) -> bool, names: &BTreeSet<String>) -> Plan {
    let done: BTreeSet<i64> = ints(home.props.get(BROUGHT)).into_iter().collect();
    let (base, away) = (&a.base, &a.away);
    let mut first = Vec::new();
    let mut numbers = Vec::new();
    let mut marked: BTreeSet<Id> = BTreeSet::new();
    let mut came = Vec::new();
    // Ids this plan adds, and annotations it takes away first.
    let mut added: BTreeSet<Id> = BTreeSet::new();
    let mut lifted: BTreeSet<Id> = BTreeSet::new();
    let mut passed: BTreeSet<Id> = BTreeSet::new();
    let mut new_seqs: BTreeSet<Id> = BTreeSet::new();
    // The tracks of sequences made away.
    let fresh: HashMap<Id, Id> = away.sequences.values().filter(|s| !base.sequences.contains_key(&s.id)).flat_map(|s| s.tracks.iter().map(|t| (t.id, s.id))).collect();
    let fresh_ids: BTreeSet<Id> = away.sequences.values().filter(|s| !base.sequences.contains_key(&s.id)).flat_map(ids_of).collect();
    let (mut bins, mut sequences, mut both, mut versions_said) = (Vec::new(), Vec::new(), Vec::new(), Vec::new());
    let (mut changed, mut notes, mut moved, mut left) = (BTreeSet::new(), 0usize, 0usize, 0usize);
    let has = |id: Id, added: &BTreeSet<Id>| added.contains(&id) || known(id);
    // A clip something plays that home no longer has comes with it.
    let with_clip = |source: &Source, first: &mut Vec<Change>, added: &mut BTreeSet<Id>| {
        if let Source::Clip { clip, .. } = source
            && !has(*clip, added)
            && let Some(o) = away.objects.get(clip)
        {
            first.push(Change::AddObject(o.clone()));
            added.insert(*clip);
        }
    };
    let mark = |id: Id, marked: &mut BTreeSet<Id>| {
        if let Some(b) = a.bin_of.get(&id) {
            marked.insert(*b);
        }
    };
    for c in &a.changes {
        match c {
            Change::AddObject(o) => {
                if known(o.id) {
                    continue;
                }
                let mut o = o.clone();
                if o.kind == BIN {
                    o.props.remove(CONTENTS);
                    bins.push(away.name_of(o.id));
                    marked.insert(o.id);
                }
                added.insert(o.id);
                first.push(Change::AddObject(o));
            }
            Change::SetProp { target, key, value } => {
                if a.inside.contains(target) || key == BROUGHT || key == CAME_BACK {
                    continue;
                }
                let n = number(a.trip, &format!("prop {target} {key} {}", json(value)));
                if done.contains(&n) {
                    continue;
                }
                let (cur, was) = if *target == base.id {
                    // The project's own: taken only where home left it as it was.
                    if home.props.get(key) != base.props.get(key) {
                        continue;
                    }
                    (home.props.get(key), base.props.get(key))
                } else {
                    let Some(o) = base.objects.get(target) else { continue };
                    if o.kind == BIN && key == CONTENTS {
                        continue;
                    }
                    let Some(h) = home.objects.get(target) else {
                        left += 1;
                        continue;
                    };
                    (h.props.get(key), o.props.get(key))
                };
                if cur == value.as_ref() {
                    continue;
                }
                if cur != was && both.len() < 50 {
                    both.push(serde_json::json!({"name": away.name_of(*target), "what": key.trim_start_matches("editbrain.")}));
                }
                let target = if *target == base.id { home.id } else { *target };
                first.push(Change::SetProp { target, key: key.clone(), value: value.clone() });
                numbers.push(n);
                changed.insert(target);
                mark(target, &mut marked);
            }
            Change::RemoveAnnotation(n) => {
                if a.inside.contains(&n.target) {
                    continue;
                }
                let now = away.annotations.get(&n.id);
                let num = number(a.trip, &format!("note {} {}", n.id, json(&now)));
                if done.contains(&num) {
                    passed.insert(n.id);
                    continue;
                }
                let Some(h) = home.annotations.get(&n.id) else { continue };
                if h != n && now.is_none() {
                    continue; // taken away there, changed here: it stays
                }
                if now == Some(h) {
                    passed.insert(n.id);
                    continue;
                }
                first.push(Change::RemoveAnnotation(h.clone()));
                lifted.insert(n.id);
                numbers.push(num);
                notes += 1;
                mark(n.target, &mut marked);
            }
            Change::AddAnnotation(n) => {
                if a.inside.contains(&n.target) || passed.contains(&n.id) {
                    continue;
                }
                let fresh_one = fresh_ids.contains(&n.target);
                if fresh_one {
                    // On a sequence made away: it comes with it.
                    if added.contains(&n.target) && !known(n.id) {
                        added.insert(n.id);
                        first.push(Change::AddAnnotation(n.clone()));
                    }
                    continue;
                }
                if home.annotations.contains_key(&n.id) && !lifted.contains(&n.id) {
                    continue;
                }
                if !lifted.contains(&n.id) && known(n.id) {
                    continue;
                }
                if !(home.objects.contains_key(&n.target) || added.contains(&n.target)) {
                    left += 1;
                    continue;
                }
                if !lifted.contains(&n.id) {
                    let num = number(a.trip, &format!("note {} {}", n.id, json(&Some(n))));
                    if done.contains(&num) {
                        continue;
                    }
                    numbers.push(num);
                    notes += 1;
                }
                first.push(Change::AddAnnotation(n.clone()));
                mark(n.target, &mut marked);
            }
            Change::AddRelationship(r) => {
                if r.members.iter().any(|m| a.inside.contains(m)) || !r.members.iter().all(|m| added.contains(m) || home.objects.contains_key(m)) {
                    continue;
                }
                let Some(was) = base.relationships.get(&r.id) else {
                    if !known(r.id) {
                        first.push(Change::AddRelationship(r.clone()));
                    }
                    continue;
                };
                // One changed away takes the place of home's, as a property does; one home
                // took away stays away.
                let n = number(a.trip, &format!("relationship {} {}", r.id, json(r)));
                if done.contains(&n) {
                    continue;
                }
                let Some(cur) = home.relationships.get(&r.id) else {
                    left += 1;
                    continue;
                };
                if cur == r {
                    continue;
                }
                if cur != was && both.len() < 50 {
                    both.push(serde_json::json!({"name": r.members.first().map(|m| away.name_of(*m)).unwrap_or_default(), "what": r.kind.trim_start_matches("editbrain.")}));
                }
                first.push(Change::RemoveRelationship(cur.clone()));
                first.push(Change::AddRelationship(r.clone()));
                numbers.push(n);
                changed.insert(r.id);
                for m in &r.members {
                    mark(*m, &mut marked);
                }
            }
            Change::AddSequence(s) => {
                if base.sequences.contains_key(&s.id) || known(s.id) {
                    continue;
                }
                let mut s = s.clone();
                s.props.remove(crate::TRAVEL_VERSION);
                sequences.push(name_of(&s));
                new_seqs.insert(s.id);
                added.insert(s.id);
                came.push(s.id);
                first.push(Change::AddSequence(s));
            }
            Change::AddTrack { sequence, track, .. } => {
                if new_seqs.contains(sequence) {
                    added.insert(track.id);
                    first.push(c.clone());
                }
            }
            Change::RenameTrack { sequence, .. } | Change::RenumberTrack { sequence, .. } | Change::SetRate { sequence, .. } => {
                if new_seqs.contains(sequence) {
                    first.push(c.clone());
                }
            }
            Change::AddItem { track, item } => {
                if fresh.get(track).is_some_and(|s| new_seqs.contains(s)) {
                    with_clip(&item.source, &mut first, &mut added);
                    added.insert(item.id);
                    first.push(c.clone());
                }
            }
            Change::Shift { track, .. } => {
                if fresh.get(track).is_some_and(|s| new_seqs.contains(s)) {
                    first.push(c.clone());
                }
            }
            Change::RemoveSequence(_) | Change::RemoveTrack { .. } | Change::RemoveItem { .. } | Change::RemoveObject(_) | Change::RemoveRelationship(_) => {}
        }
    }
    // The sequences changed away: each a new version, named as it is away (and on, past
    // a name home has).
    let mut versions = Vec::new();
    let mut taken = names.clone();
    for (s, n) in &a.versions {
        if done.contains(n) {
            continue;
        }
        let q = &away.sequences[s];
        for i in q.tracks.iter().flat_map(|t| &t.items) {
            with_clip(&i.source, &mut first, &mut added);
        }
        let mut name = name_of(q);
        while taken.contains(&name) {
            name = crate::next_version_name(&name);
        }
        taken.insert(name.clone());
        let bin = a.bin_of.get(s).copied().filter(|b| home.objects.contains_key(b) || added.contains(b));
        versions_said.push(serde_json::json!({"name": name, "of": base.sequences.get(s).map(|b| name_of(b)).unwrap_or_default()}));
        versions.push(Version { sequence: *s, name, bin });
        numbers.push(*n);
        if let Some(b) = bin {
            marked.insert(b);
        }
    }
    // What each bin holds: what was put in it away put in, what was moved out moved.
    let mut lists: BTreeMap<Id, Vec<Id>> = BTreeMap::new();
    for b in away.objects.values().filter(|o| o.kind == BIN) {
        let there = units::contents_of(b);
        if added.contains(&b.id) {
            let l: Vec<Id> = there.into_iter().filter(|id| has(*id, &added)).collect();
            if !l.is_empty() {
                lists.insert(b.id, l);
            }
            continue;
        }
        if !home.objects.contains_key(&b.id) {
            left += usize::from(!base.objects.contains_key(&b.id) && !there.is_empty());
            continue;
        }
        let was = contents(base, b.id);
        let mut here = contents(home, b.id);
        let before = here.clone();
        for id in there.iter().filter(|id| !was.contains(id)) {
            let n = number(a.trip, &format!("in {} {id}", b.id));
            if done.contains(&n) || here.contains(id) || !has(*id, &added) {
                continue;
            }
            // A sequence changed away is already here: only its new version comes.
            here.push(*id);
            numbers.push(n);
        }
        for id in was.iter().filter(|id| !there.contains(id)) {
            let n = number(a.trip, &format!("out {} {id}", b.id));
            if done.contains(&n) || !here.contains(id) || a.bin_of.get(id).is_none_or(|to| *to == b.id) {
                continue;
            }
            here.retain(|x| x != id);
            numbers.push(n);
            moved += 1;
        }
        if here != before {
            marked.insert(b.id);
            lists.insert(b.id, here);
        }
    }
    marked.retain(|b| home.objects.contains_key(b) || added.contains(b));
    // Every clip that comes, those brought only because something plays them too.
    let clips = first.iter().filter(|c| matches!(c, Change::AddObject(o) if o.kind == timeline::clip::CLIP || o.kind == timeline::multicam::MULTICAM)).count();
    let report = serde_json::json!({
        "versions": versions_said,
        "sequences": sequences,
        "bins": bins,
        "clips": clips,
        "changed": changed.len(),
        "both": both,
        "marks": notes,
        "moved": moved,
        "left": left,
        "marked": marked.len(),
        "nothing": first.is_empty() && versions.is_empty() && lists.is_empty(),
    });
    Plan { first, versions, lists, numbers, marked, came, report }
}

impl Document {
    /// What `a` would bring into this project (`apply` false), or bring it: one undo
    /// step. `mark` is what each bin something came into is marked with.
    pub fn bring_back(&mut self, a: &Away, mark: Value, apply: bool) -> Result<serde_json::Value> {
        let (bins, ids) = a.needs();
        self.load(&bins)?;
        self.ensure(&ids, true)?;
        let names: BTreeSet<String> = self.sequence_units().into_iter().filter_map(|u| self.indexed_name(u).map(str::to_owned)).chain(self.project.sequences.values().map(|s| name_of(s))).collect();
        let plan = {
            let known = |id: Id| self.project.contains(id) || self.project.objects.contains_key(&id) || self.project.sequences.contains_key(&id) || self.unit_of(id).is_some();
            plan(a, &self.project, &known, &names)
        };
        if !apply || plan.nothing() {
            return Ok(plan.report);
        }
        self.begin("bring project back")?;
        let made = self.bring(a, &plan, mark);
        match made {
            Ok(()) => self.commit()?,
            Err(e) => {
                self.abort()?;
                return Err(e);
            }
        }
        Ok(plan.report)
    }

    fn bring(&mut self, a: &Away, plan: &Plan, mark: Value) -> Result<()> {
        if !plan.first.is_empty() {
            self.edit("bring project back", |p| p.apply_changes(&plan.first))?;
        }
        let mut lists = plan.lists.clone();
        let mut last = Vec::new();
        for v in &plan.versions {
            let at = self.head() + 1;
            let id = self.edit("bring project back", |p| p.new_version_from(&a.away, v.sequence, &v.name, at))?;
            last.push(Change::SetProp { target: id, key: crate::TRAVEL_VERSION.into(), value: None });
            last.push(Change::SetProp { target: id, key: CAME_BACK.into(), value: Some(mark.clone()) });
            if let Some(b) = v.bin {
                // Beside the one it is a version of.
                let l = lists.entry(b).or_insert_with(|| contents(&self.project, b));
                let at = l.iter().position(|x| *x == v.sequence).map_or(l.len(), |i| i + 1);
                l.insert(at, id);
            }
        }
        for (b, l) in &lists {
            last.push(Change::SetProp { target: *b, key: CONTENTS.into(), value: Some(list(l)) });
        }
        for b in &plan.marked {
            last.push(Change::SetProp { target: *b, key: CAME_BACK.into(), value: Some(mark.clone()) });
        }
        for s in &plan.came {
            last.push(Change::SetProp { target: *s, key: CAME_BACK.into(), value: Some(mark.clone()) });
        }
        let mut all = ints(self.project.props.get(BROUGHT));
        all.extend(&plan.numbers);
        last.push(Change::SetProp { target: self.project.id, key: BROUGHT.into(), value: Some(Value::List(all.into_iter().map(Value::Int).collect())) });
        self.edit("bring project back", |p| p.apply_changes(&last))?;
        Ok(())
    }
}
