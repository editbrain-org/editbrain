//! Scenes in a cut (docs/second-shells.md): the pieces of a sequence grouped by scene, and
//! a scene moved as a block. The arithmetic, with nothing of the project in it;
//! scenes_glue.rs asks it for the engine.
//!
//! Grouping. A piece's scene is its clip's, read from the take's name as an assistant
//! reads a slate ("12A-5" is scene 12), or the one it was given by hand. A scene is a run
//! of pieces on the lowest picture track, in cut order, with the same scene; gaps inside
//! a run belong to it. A few shots of another scene between two parts of one scene (as
//! many as the preference `scenes.absorb` says, 3 unless set; 0 never) are taken into
//! it, unless grouped by hand or kept as their own. Scenes named alike (A20, B20) are
//! never joined: `suggestions` names them. What is grouped by hand is the sequence's
//! property `editbrain.scenes` ({item id: scene name}), with `editbrain.scenes_kept`
//! ([item ids] kept out of the scene around them).
//!
//! Units. The cut from its start to the last picture is laid out as units, in order:
//! each scene, and between scenes the runs of pieces in no scene (with any gaps there).
//! Every item on a picture or sound track that is not locked belongs to one unit, whole:
//! the unit its clip is cut in, else the unit it overlaps most. The part of an item
//! outside its unit is its scene's overlapping sound (or picture): a lead-in before the
//! unit, a run-out after it. It moves with its unit.
//!
//! Moving. `plan` lays the units out in a new order and puts every item where its unit
//! goes, on its own track. An overlap that lands on something is a clash, and its answer
//! says where it goes: another track of its kind with room, over what is there, ended at
//! its unit's edge (a straight cut), or a new track. `steps` turns a plan into the edits
//! that make it. A locked track is in no unit and nothing on it moves.

use std::collections::{BTreeMap, BTreeSet};
use std::sync::LazyLock;

use serde_json::{Value, json};

/// The sequence's property: {item id: scene name}, grouped by hand.
pub const HAND: &str = "editbrain.scenes";
/// The sequence's property: [item ids] kept out of the scene around them.
pub const KEPT: &str = "editbrain.scenes_kept";
/// Preference: how many shots of another scene a scene takes in (3 unless set).
pub const ABSORB: &str = "scenes.absorb";

/// How many shots a scene takes in, from the preference's value.
pub fn absorb_of(kept: Option<&Value>) -> usize {
    match kept.and_then(Value::as_f64) {
        Some(v) if (0.0..=20.0).contains(&v) => v as usize,
        _ => 3,
    }
}

/// The scene a take's name is slated with ("12A-5" is scene 12, "A20-3" scene A20), or
/// "" when it reads as no slate.
pub fn scene_of_name(name: &str) -> String {
    let (scene, _, take) = crate::characters::slate(name);
    if take.is_empty() { String::new() } else { scene }
}

/// An item of a track as grouping sees it.
#[derive(Clone, Debug, PartialEq)]
pub struct Piece {
    pub id: u64,
    pub clip: Option<u64>,
    pub start: i64,
    pub dur: i64,
}

impl Piece {
    fn end(&self) -> i64 {
        self.start + self.dur
    }
}

/// A picture or sound track of the cut, its items in start order.
#[derive(Clone, Debug, PartialEq)]
pub struct Lane {
    pub id: u64,
    pub video: bool,
    pub number: u32,
    pub locked: bool,
    pub label: String,
    pub items: Vec<Piece>,
}

/// A sequence as scenes see it: its picture and sound tracks in the sequence's order,
/// its clips' names, and what was grouped by hand.
#[derive(Clone, Debug, Default)]
pub struct Cut {
    pub lanes: Vec<Lane>,
    pub names: BTreeMap<u64, String>,
    pub hand: BTreeMap<u64, String>,
    pub kept: BTreeSet<u64>,
}

/// A piece or a gap of the lowest picture track, in cut order.
#[derive(Clone, Debug, PartialEq)]
pub struct Entry {
    pub gap: bool,
    pub id: u64,
    pub clip: Option<u64>,
    pub name: String,
    pub start: i64,
    pub dur: i64,
}

/// A scene: a run of entries.
#[derive(Clone, Debug, PartialEq)]
pub struct Group {
    /// Its name, with "#2" after it for the second run of that name in the cut.
    pub key: String,
    pub name: String,
    /// Indices into the entries.
    pub members: Vec<usize>,
    pub start: i64,
    pub end: i64,
    pub takes: usize,
    /// Pieces of another scene taken in.
    pub borrowed: Vec<u64>,
    pub by_hand: bool,
}

/// A stretch of the cut that moves as one: a scene, or the pieces in no scene between two.
#[derive(Clone, Debug, PartialEq)]
pub struct Unit {
    /// Index into the groups; None: pieces in no scene.
    pub group: Option<usize>,
    pub start: i64,
    pub end: i64,
    pub clips: BTreeSet<u64>,
    /// The picture pieces in it, in cut order.
    pub pieces: Vec<u64>,
}

impl Cut {
    /// The lowest picture track.
    pub fn picture(&self) -> Option<&Lane> {
        self.lanes.iter().filter(|l| l.video).min_by_key(|l| l.number)
    }

    fn free(&self) -> impl Iterator<Item = &Lane> {
        self.lanes.iter().filter(|l| !l.locked)
    }

    /// The tracks top down, as a timeline draws them: picture from the highest, then
    /// sound from the first.
    pub fn top_down(&self) -> Vec<u64> {
        self.lanes.iter().filter(|l| l.video).rev().chain(self.lanes.iter().filter(|l| !l.video)).map(|l| l.id).collect()
    }

    /// The scene a piece is in by itself: given by hand, else its take's slate.
    fn scene(&self, en: &Entry) -> String {
        match self.hand.get(&en.id) {
            Some(n) if !n.is_empty() => n.clone(),
            _ => scene_of_name(&en.name),
        }
    }

    /// The lowest picture track's pieces and gaps in cut order.
    pub fn entries(&self) -> Vec<Entry> {
        let mut out = Vec::new();
        let mut at = 0;
        let Some(v1) = self.picture() else { return out };
        let mut items: Vec<&Piece> = v1.items.iter().collect();
        items.sort_by_key(|it| it.start);
        for it in items {
            if it.start > at {
                out.push(Entry { gap: true, id: 0, clip: None, name: String::new(), start: at, dur: it.start - at });
            }
            let name = it.clip.and_then(|c| self.names.get(&c)).cloned().unwrap_or_default();
            out.push(Entry { gap: false, id: it.id, clip: it.clip, name, start: it.start, dur: it.dur });
            at = it.end();
        }
        out
    }

    /// Runs of the entries that share a scene. A gap between two pieces of one scene is
    /// the scene's; at its edges it is none's. Up to `absorb` pieces of other scenes
    /// between two parts of one scene are taken into it, unless grouped by hand or kept.
    pub fn groups(&self, entries: &[Entry], absorb: usize) -> Vec<Group> {
        struct Run {
            name: Option<String>,
            members: Vec<usize>,
            pending: Vec<usize>,
        }
        let mut runs: Vec<Run> = Vec::new();
        let mut cur: Option<Run> = None;
        for (i, en) in entries.iter().enumerate() {
            if en.gap {
                if let Some(c) = cur.as_mut() {
                    c.pending.push(i);
                }
                continue;
            }
            let s = Some(self.scene(en)).filter(|s| !s.is_empty());
            match cur.as_mut() {
                Some(c) if c.name == s => {
                    c.members.append(&mut c.pending);
                    c.members.push(i);
                }
                _ => {
                    runs.extend(cur.take());
                    cur = Some(Run { name: s, members: vec![i], pending: Vec::new() });
                }
            }
        }
        runs.extend(cur.take());
        let pieces = |r: &Run| -> Vec<usize> { r.members.iter().copied().filter(|i| !entries[*i].gap).collect() };
        let mut changed = absorb > 0;
        while changed {
            changed = false;
            for i in 1..runs.len().saturating_sub(1) {
                let same = runs[i - 1].name.is_some() && runs[i - 1].name == runs[i + 1].name;
                let between = pieces(&runs[i]);
                if same && between.len() <= absorb && !between.iter().any(|k| self.hand.contains_key(&entries[*k].id) || self.kept.contains(&entries[*k].id)) {
                    let b = runs.remove(i + 1);
                    let x = runs.remove(i);
                    let a = &mut runs[i - 1];
                    let mut members = std::mem::take(&mut a.members);
                    members.append(&mut a.pending);
                    members.extend(x.members);
                    members.extend(x.pending);
                    members.extend(b.members);
                    a.members = members;
                    a.pending = b.pending;
                    changed = true;
                    break;
                }
            }
        }
        let mut out = Vec::new();
        let mut seen: BTreeMap<String, usize> = BTreeMap::new();
        for r in &runs {
            let Some(name) = r.name.clone() else { continue };
            let n = seen.entry(name.clone()).or_insert(0);
            *n += 1;
            let mine = pieces(r);
            let (first, last) = (&entries[r.members[0]], &entries[*r.members.last().expect("a run has a member")]);
            out.push(Group {
                key: if *n == 1 { name.clone() } else { format!("{name}#{n}") },
                members: r.members.clone(),
                start: first.start,
                end: last.start + last.dur,
                takes: mine.len(),
                borrowed: mine.iter().map(|k| &entries[*k]).filter(|en| self.scene(en) != name).map(|en| en.id).collect(),
                by_hand: mine.iter().any(|k| self.hand.contains_key(&entries[*k].id)),
                name,
            });
        }
        out
    }

    /// The cut laid out as units in order, covering it from 0 to its last picture.
    pub fn units(&self, entries: &[Entry], groups: &[Group]) -> Vec<Unit> {
        let end = entries.last().map_or(0, |e| e.start + e.dur);
        let mut order: Vec<usize> = (0..groups.len()).collect();
        order.sort_by_key(|g| groups[*g].start);
        let mut out = Vec::new();
        let mut at = 0;
        let unit = |group, start, end| Unit { group, start, end, clips: BTreeSet::new(), pieces: Vec::new() };
        for g in order {
            if groups[g].start > at {
                out.push(unit(None, at, groups[g].start));
            }
            out.push(unit(Some(g), groups[g].start, groups[g].end));
            at = groups[g].end;
        }
        if end > at {
            out.push(unit(None, at, end));
        }
        for u in &mut out {
            for en in entries.iter().filter(|en| !en.gap && u.start <= en.start && en.start < u.end) {
                u.clips.extend(en.clip);
                u.pieces.push(en.id);
            }
        }
        out
    }

    /// {item id: unit index} for every item on a track that is not locked.
    pub fn owners(&self, units: &[Unit]) -> BTreeMap<u64, usize> {
        let mut out = BTreeMap::new();
        for it in self.free().flat_map(|l| &l.items) {
            let (a, b) = (it.start, it.end());
            let over: Vec<(i64, usize)> = units.iter().enumerate().map(|(i, u)| (b.min(u.end) - a.max(u.start), i)).filter(|(o, _)| *o > 0).collect();
            if over.is_empty() {
                // Past the last picture: the last unit's.
                out.insert(it.id, units.len().saturating_sub(1));
                continue;
            }
            // Its clip's unit, else the unit it overlaps most; the earlier when as much.
            let mine: Vec<(i64, usize)> = over.iter().copied().filter(|(_, i)| it.clip.is_some_and(|c| units[*i].clips.contains(&c))).collect();
            let pick = if mine.is_empty() { &over } else { &mine };
            let best = pick.iter().map(|(o, _)| *o).max().unwrap_or(0);
            out.insert(it.id, pick.iter().filter(|(o, _)| *o == best).map(|(_, i)| *i).min().unwrap_or(0));
        }
        out
    }
}

static ALIKE: LazyLock<regex::Regex> = LazyLock::new(|| regex::Regex::new(r"^([A-Za-z]+)(\d+)$").expect("the pattern of scenes named alike"));

/// Scenes side by side named alike, letters before one number (A20, B20): pairs of
/// indices into the groups, to offer joining; never joined by themselves.
pub fn suggestions(groups: &[Group]) -> Vec<(usize, usize)> {
    let mut out = Vec::new();
    for i in 1..groups.len() {
        let (a, b) = (&groups[i - 1], &groups[i]);
        if let (Some(ma), Some(mb)) = (ALIKE.captures(&a.name), ALIKE.captures(&b.name))
            && ma[2] == mb[2]
            && a.end == b.start
        {
            out.push((i - 1, i));
        }
    }
    out
}

/// A joined scene's name: "A20–B20" for scenes named alike, else the first's.
pub fn joined_name(names: &[String]) -> String {
    let Some(first) = names.first() else { return String::new() };
    let last = &names[names.len() - 1];
    let nums: Vec<Option<String>> = names.iter().map(|n| ALIKE.captures(n).map(|m| m[2].to_string())).collect();
    if names.len() > 1 && nums.iter().all(Option::is_some) && nums.iter().all(|n| n == &nums[0]) && first != last {
        return format!("{first}\u{2013}{last}");
    }
    first.clone()
}

/// A part of an item outside its unit.
#[derive(Clone, Copy, Debug, PartialEq, Eq, PartialOrd, Ord)]
pub enum Edge {
    /// A lead-in, before its unit.
    In,
    /// A run-out, after it.
    Out,
}

impl Edge {
    pub fn name(self) -> &'static str {
        match self {
            Edge::In => "in",
            Edge::Out => "out",
        }
    }

    pub fn named(s: &str) -> Option<Edge> {
        match s {
            "in" => Some(Edge::In),
            "out" => Some(Edge::Out),
            _ => None,
        }
    }
}

/// Where an overlap with no room goes.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Answer {
    /// Onto another track of its kind.
    Track(u64),
    /// Over what is there.
    Over,
    /// Ended at its unit's edge.
    Straight,
    /// Onto a new track.
    New,
}

/// How an overlap lands in a plan.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum State {
    Ok,
    Clash,
    Track,
    Over,
    Straight,
    New,
}

impl State {
    pub fn name(self) -> &'static str {
        match self {
            State::Ok => "ok",
            State::Clash => "clash",
            State::Track => "track",
            State::Over => "over",
            State::Straight => "straight",
            State::New => "new",
        }
    }
}

/// An overlap as a plan places it: `a` to `b` where it lands, `track` where it goes
/// (None: a new track), `home` the track it is on, `free` (for a clash) the tracks of
/// its kind with room, the nearest first, above before below.
#[derive(Clone, Debug, PartialEq)]
pub struct Tab {
    pub item: u64,
    pub edge: Edge,
    pub unit: usize,
    pub a: i64,
    pub b: i64,
    pub home: u64,
    pub track: Option<u64>,
    pub state: State,
    pub free: Vec<u64>,
}

/// The cut with its units in a new order.
#[derive(Clone, Debug, Default, PartialEq)]
pub struct Plan {
    /// How far each unit moves.
    pub delta: BTreeMap<usize, i64>,
    /// Where each item goes: (track, start, end).
    pub items: BTreeMap<u64, (u64, i64, i64)>,
    pub tabs: Vec<Tab>,
    pub own: BTreeMap<u64, usize>,
}

impl Plan {
    pub fn clashes(&self) -> impl Iterator<Item = &Tab> {
        self.tabs.iter().filter(|t| t.state == State::Clash)
    }
}

impl Cut {
    /// Each item's parts outside its unit, as the cut is now: (item, track, edge, a, b,
    /// unit).
    fn overlaps(&self, units: &[Unit], own: &BTreeMap<u64, usize>) -> Vec<(u64, u64, Edge, i64, i64, usize)> {
        let mut out = Vec::new();
        for l in self.free() {
            for it in &l.items {
                let Some(u) = own.get(&it.id).and_then(|i| units.get(*i).map(|u| (*i, u))) else { continue };
                let (a, b) = (it.start, it.end());
                if a < u.1.start {
                    out.push((it.id, l.id, Edge::In, a, b.min(u.1.start), u.0));
                }
                if b > u.1.end {
                    out.push((it.id, l.id, Edge::Out, a.max(u.1.end), b, u.0));
                }
            }
        }
        out
    }

    /// The cut with its units in `order` (indices into `units`). `answers` say where the
    /// overlaps with no room go; `moving` is the unit moved, whose overlaps are placed
    /// last (so it is the one asked).
    pub fn plan(&self, units: &[Unit], order: &[usize], answers: &BTreeMap<(u64, Edge), Answer>, moving: Option<usize>) -> Plan {
        let own = self.owners(units);
        let mut delta = BTreeMap::new();
        let mut at = 0;
        for i in order {
            let Some(u) = units.get(*i) else { continue };
            delta.insert(*i, at - u.start);
            at += u.end - u.start;
        }
        let by = |unit: Option<&usize>| unit.and_then(|u| delta.get(u)).copied().unwrap_or(0);
        let mut items = BTreeMap::new();
        for l in self.free() {
            for it in &l.items {
                let d = by(own.get(&it.id));
                items.insert(it.id, (l.id, it.start + d, it.end() + d));
            }
        }
        let mut ovs = self.overlaps(units, &own);
        ovs.sort_by_key(|o| Some(o.5) == moving);
        let has: BTreeSet<(u64, Edge)> = ovs.iter().map(|o| (o.0, o.2)).collect();
        // What stays put on each track: every item less its overlapping parts.
        let mut busy: BTreeMap<u64, Vec<(i64, i64, u64)>> = self.free().map(|l| (l.id, Vec::new())).collect();
        for (id, (tid, a, b)) in &items {
            let (mut lo, mut hi) = (*a, *b);
            if let Some((i, u)) = own.get(id).and_then(|i| units.get(*i).map(|u| (i, u))) {
                let d = by(Some(i));
                if has.contains(&(*id, Edge::In)) {
                    lo = u.start + d;
                }
                if has.contains(&(*id, Edge::Out)) {
                    hi = u.end + d;
                }
            }
            if hi > lo {
                busy.entry(*tid).or_default().push((lo, hi, *id));
            }
        }
        let top_down = self.top_down();
        let place = |tid: u64| top_down.iter().position(|t| *t == tid).unwrap_or(0);
        let video = |tid: u64| self.lanes.iter().find(|l| l.id == tid).map(|l| l.video);
        let mut tabs = Vec::new();
        for (item, home, edge, a, b, unit) in ovs {
            let d = by(Some(&unit));
            let (a, b) = (a + d, b + d);
            let clear = |busy: &BTreeMap<u64, Vec<(i64, i64, u64)>>, tid: u64| !busy.get(&tid).is_some_and(|on| on.iter().any(|(x, y, k)| *x < b && *y > a && *k != item));
            let mut t = Tab { item, edge, unit, a, b, home, track: Some(home), state: State::Ok, free: Vec::new() };
            match answers.get(&(item, edge)) {
                Some(Answer::Track(to)) if self.free().any(|l| l.id == *to) && clear(&busy, *to) => {
                    t.track = Some(*to);
                    t.state = State::Track;
                }
                Some(Answer::Over) => t.state = State::Over,
                Some(Answer::Straight) => t.state = State::Straight,
                Some(Answer::New) => {
                    t.state = State::New;
                    t.track = None;
                }
                _ if !clear(&busy, home) => {
                    let here = place(home);
                    let mut room: Vec<u64> = top_down.iter().copied().filter(|tid| *tid != home && self.free().any(|l| l.id == *tid) && video(*tid) == video(home) && clear(&busy, *tid)).collect();
                    room.sort_by_key(|tid| (place(*tid).abs_diff(here), place(*tid) > here));
                    t.state = State::Clash;
                    t.free = room;
                }
                _ => {}
            }
            if let (State::Ok | State::Track | State::Over, Some(to)) = (t.state, t.track) {
                busy.entry(to).or_default().push((a, b, item));
            }
            tabs.push(t);
        }
        Plan { delta, items, tabs, own }
    }
}

/// The overlaps of a plan that are not left as they are, by (item, edge).
fn special(plan: &Plan) -> BTreeMap<(u64, Edge), &Tab> {
    plan.tabs.iter().filter(|t| matches!(t.state, State::Track | State::Straight | State::New | State::Over)).map(|t| ((t.item, t.edge), t)).collect()
}

/// The tracks a plan adds (one for each overlap answered with a new track): the
/// overlap, and whether it is a picture track.
pub fn new_tracks(cut: &Cut, plan: &Plan) -> Vec<((u64, Edge), bool)> {
    special(plan).into_iter().filter(|(_, t)| t.state == State::New).map(|(k, t)| (k, cut.lanes.iter().any(|l| l.id == t.home && l.video))).collect()
}

/// Where a plan adds edits first: [(time, tracks)], so an overlap going to another track
/// or ending at its unit's edge is a piece of its own.
pub fn splits(units: &[Unit], plan: &Plan) -> Vec<(i64, Vec<u64>)> {
    let mut cuts: BTreeMap<i64, BTreeSet<u64>> = BTreeMap::new();
    for t in special(plan).values().filter(|t| t.state != State::Over) {
        let u = &units[t.unit];
        cuts.entry(if t.edge == Edge::In { u.start } else { u.end }).or_default().insert(t.home);
    }
    cuts.into_iter().map(|(at, tracks)| (at, tracks.into_iter().collect())).collect()
}

/// What makes a plan once its tracks are added and its edits split.
#[derive(Clone, Debug, Default, PartialEq)]
pub struct Steps {
    /// Stretches lifted: (track, from, to).
    pub lifts: Vec<(u64, i64, i64)>,
    /// Items moved together: (by, from track, to track, items), what overwrites last.
    pub moves: Vec<(i64, u64, u64, Vec<u64>)>,
}

/// The lifts and moves that make `plan`, from the cut as it was (`before`), the cut with
/// the plan's edits added (`split`) and the tracks made for its new-track answers.
pub fn steps(before: &Cut, split: &Cut, units: &[Unit], plan: &Plan, made: &BTreeMap<(u64, Edge), u64>) -> Steps {
    let special = special(plan);
    let mut out = Steps::default();
    let mut moves: Vec<((bool, i64, u64, u64), Vec<u64>)> = Vec::new();
    for l in split.free() {
        let Some(was) = before.lanes.iter().find(|b| b.id == l.id && !b.locked) else { continue };
        for it in &l.items {
            let (a, b) = (it.start, it.end());
            let Some(orig) = was.items.iter().find(|o| o.start <= a && a < o.end()).map(|o| o.id) else { continue };
            let Some(unit) = plan.own.get(&orig).copied() else { continue };
            let Some(u) = units.get(unit) else { continue };
            let d = plan.delta.get(&unit).copied().unwrap_or(0);
            let edge = if b <= u.start {
                Some(Edge::In)
            } else if a >= u.end {
                Some(Edge::Out)
            } else {
                None
            };
            let over = |e: Edge| special.get(&(orig, e)).filter(|t| t.state == State::Over).copied();
            let t = edge.and_then(|e| special.get(&(orig, e)).copied()).or_else(|| over(Edge::In)).or_else(|| over(Edge::Out));
            if let (Some(t), Some(_)) = (t, edge)
                && t.state == State::Straight
            {
                out.lifts.push((l.id, a, b));
                continue;
            }
            let to = match (t, edge) {
                (Some(t), Some(_)) if t.state == State::Track => t.track.unwrap_or(l.id),
                (Some(t), Some(e)) if t.state == State::New => made.get(&(orig, e)).copied().unwrap_or(l.id),
                _ => l.id,
            };
            let last = t.is_some_and(|t| t.state == State::Over);
            if d == 0 && to == l.id && !last {
                continue;
            }
            let key = (last, d, l.id, to);
            match moves.iter_mut().find(|(k, _)| *k == key) {
                Some((_, ids)) => ids.push(it.id),
                None => moves.push((key, vec![it.id])),
            }
        }
    }
    moves.sort_by_key(|(k, _)| k.0);
    out.moves = moves.into_iter().map(|((_, d, from, to), ids)| (d, from, to, ids)).collect();
    out
}

/// The place in `said` (the words said in order, as tokens) where the words `want` are
/// said most nearly, as a take may say them a little differently: the first word matched
/// of the best stretch, if at least `least` of them are.
pub fn find_loose(said: &[(usize, String)], want: &[String], least: f64) -> Option<usize> {
    if want.is_empty() {
        return None;
    }
    let texts: Vec<&String> = said.iter().map(|(_, t)| t).collect();
    let want_refs: Vec<&String> = want.iter().collect();
    let span = want.len() + 2;
    let (mut best, mut at) = (0.0, None);
    for k in 0..said.len() {
        // A stretch begins at one of its first words.
        if !want.iter().take(3).any(|w| w == texts[k]) {
            continue;
        }
        let blocks = crate::performances::matching_blocks(&want_refs, &texts[k..(k + span).min(texts.len())]);
        let score = blocks.iter().map(|b| b.2).sum::<usize>() as f64 / want.len() as f64;
        if score > best + 1e-9 {
            best = score;
            at = blocks.first().map(|b| said[k + b.1].0);
        }
    }
    if best >= least { at } else { None }
}

/// The least part of a line's words the cut must say for the line to count as said.
pub const SAID_LEAST: f64 = 0.6;

impl Group {
    pub fn json(&self) -> Value {
        json!({"key": self.key, "name": self.name, "members": self.members, "start": self.start, "end": self.end, "takes": self.takes,
               "borrowed": self.borrowed, "by_hand": self.by_hand})
    }
}

impl Entry {
    pub fn json(&self) -> Value {
        if self.gap {
            json!({"kind": "gap", "start": self.start, "dur": self.dur})
        } else {
            json!({"kind": "item", "id": self.id, "clip": self.clip, "name": self.name, "start": self.start, "dur": self.dur})
        }
    }
}

impl Tab {
    pub fn json(&self) -> Value {
        json!({"item": self.item, "edge": self.edge.name(), "unit": self.unit, "a": self.a, "b": self.b, "home": self.home, "track": self.track,
               "state": self.state.name(), "free": self.free})
    }
}

impl Plan {
    pub fn json(&self) -> Value {
        let text = |k: &dyn std::fmt::Display| k.to_string();
        json!({
            "delta": self.delta.iter().map(|(k, v)| (text(k), json!(v))).collect::<serde_json::Map<_, _>>(),
            "items": self.items.iter().map(|(k, (t, a, b))| (text(k), json!([t, a, b]))).collect::<serde_json::Map<_, _>>(),
            "own": self.own.iter().map(|(k, v)| (text(k), json!(v))).collect::<serde_json::Map<_, _>>(),
            "tabs": self.tabs.iter().map(Tab::json).collect::<Vec<_>>(),
        })
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    const S: i64 = 705_600_000;

    /// A cut of takes on V1 with their sound on A1, each a second long, and music on A2.
    fn cut(names: &[&str]) -> Cut {
        let mut c = Cut::default();
        let mut v = Lane { id: 1, video: true, number: 1, locked: false, label: "V1".into(), items: Vec::new() };
        let mut a = Lane { id: 2, video: false, number: 1, locked: false, label: "A1".into(), items: Vec::new() };
        for (k, n) in names.iter().enumerate() {
            let k = k as u64;
            c.names.insert(100 + k, n.to_string());
            v.items.push(Piece { id: 10 + k, clip: Some(100 + k), start: k as i64 * S, dur: S });
            a.items.push(Piece { id: 50 + k, clip: Some(100 + k), start: k as i64 * S, dur: S });
        }
        c.lanes = vec![v, a, Lane { id: 3, video: false, number: 2, locked: false, label: "A2".into(), items: Vec::new() }];
        c
    }

    fn names(gs: &[Group]) -> Vec<&str> {
        gs.iter().map(|g| g.name.as_str()).collect()
    }

    #[test]
    fn slates() {
        assert_eq!(scene_of_name("12A-5"), "12");
        assert_eq!(scene_of_name("A20-2"), "A20");
        assert_eq!(scene_of_name("cam"), "");
        assert_eq!(absorb_of(None), 3);
        assert_eq!(absorb_of(Some(&json!(0))), 0);
        assert_eq!(absorb_of(Some(&json!(40))), 3);
    }

    #[test]
    fn grouping() {
        let c = cut(&["12A-1", "12B-2", "30A-1", "12C-1", "14A-1", "cam", "A20-1", "B20-1"]);
        let ents = c.entries();
        let gs = c.groups(&ents, 3);
        assert_eq!(names(&gs), ["12", "14", "A20", "B20"]);
        assert_eq!(gs[0].borrowed, vec![12]);
        assert_eq!((gs[0].takes, gs[0].start, gs[0].end, gs[0].by_hand), (4, 0, 4 * S, false));
        assert_eq!(names(&c.groups(&ents, 0)), ["12", "30", "12", "14", "A20", "B20"]);
        assert_eq!(c.groups(&ents, 0)[2].key, "12#2");
        assert_eq!(suggestions(&gs), vec![(2, 3)]);
        assert_eq!(joined_name(&["A20".into(), "B20".into()]), "A20\u{2013}B20");
        assert_eq!(joined_name(&["12".into(), "14".into()]), "12");
        // Kept as its own, the shot of scene 30 is taken in no more.
        let mut kept = c.clone();
        kept.kept.insert(12);
        assert_eq!(names(&kept.groups(&ents, 3))[..3], ["12", "30", "12"]);
        // By hand: the piece with no slate is scene 14's.
        let mut hand = c.clone();
        hand.hand.insert(15, "14".into());
        let gs = hand.groups(&ents, 3);
        assert_eq!((gs[1].name.as_str(), gs[1].takes, gs[1].by_hand), ("14", 2, true));
        let us = hand.units(&ents, &gs);
        assert_eq!(us.iter().map(|u| u.group).collect::<Vec<_>>(), [Some(0), Some(1), Some(2), Some(3)]);
        let us = c.units(&ents, &c.groups(&ents, 3));
        assert_eq!(us.iter().map(|u| (u.group, u.start / S, u.end / S)).collect::<Vec<_>>(), [(Some(0), 0, 4), (Some(1), 4, 5), (None, 5, 6), (Some(2), 6, 7), (Some(3), 7, 8)]);
        assert_eq!(us[0].pieces, vec![10, 11, 12, 13]);
    }

    #[test]
    fn a_gap_inside_a_scene_is_its_own() {
        let mut c = cut(&["12A-1", "12B-1", "14A-1"]);
        c.lanes[0].items[1].start += S / 2;
        c.lanes[0].items[1].dur -= S / 2;
        let ents = c.entries();
        assert_eq!(ents.iter().map(|e| e.gap).collect::<Vec<_>>(), [false, true, false, false]);
        let gs = c.groups(&ents, 3);
        assert_eq!(gs[0].members, vec![0, 1, 2]);
        assert_eq!(gs[1].members, vec![3]);
    }

    #[test]
    fn a_scene_moved_with_its_run_out() {
        // Scene 12 (2 s), scene 14 (1 s) whose sound runs on a second under scene 20 (2 s).
        let mut c = cut(&["12A-1", "12B-1", "14A-1", "20A-1", "20B-1"]);
        c.lanes[1].items[2].dur = 2 * S;
        c.lanes[1].items.remove(3);
        let ents = c.entries();
        let gs = c.groups(&ents, 3);
        let us = c.units(&ents, &gs);
        let none = BTreeMap::new();
        let as_is = c.plan(&us, &[0, 1, 2], &none, None);
        assert_eq!(as_is.tabs.len(), 1);
        assert_eq!((as_is.tabs[0].item, as_is.tabs[0].edge, as_is.tabs[0].state, as_is.tabs[0].a, as_is.tabs[0].b), (52, Edge::Out, State::Ok, 3 * S, 4 * S));
        assert_eq!(as_is.own[&52], 1);
        // Scene 14 first: its run-out lands on scene 12's sound, and A2 has room.
        let p = c.plan(&us, &[1, 0, 2], &none, Some(1));
        assert_eq!((p.delta[&0], p.delta[&1], p.delta[&2]), (S, -2 * S, 0));
        assert_eq!(p.items[&12], (1, 0, S));
        let t = p.clashes().next().expect("a clash");
        assert_eq!((t.item, t.a, t.b, t.free.clone()), (52, S, 2 * S, vec![3]));
        // Onto A2: an edit at the scene's end on A1, the run-out to A2.
        let answers = BTreeMap::from([((52, Edge::Out), Answer::Track(3))]);
        let p = c.plan(&us, &[1, 0, 2], &answers, Some(1));
        assert_eq!(p.clashes().count(), 0);
        assert_eq!(splits(&us, &p), vec![(3 * S, vec![2])]);
        let mut split = c.clone();
        split.lanes[1].items[2].dur = S;
        split.lanes[1].items.insert(3, Piece { id: 90, clip: Some(102), start: 3 * S, dur: S });
        let st = steps(&c, &split, &us, &p, &BTreeMap::new());
        assert!(st.lifts.is_empty());
        assert!(st.moves.contains(&(-2 * S, 2, 3, vec![90])));
        assert!(st.moves.contains(&(-2 * S, 2, 2, vec![52])));
        assert!(st.moves.contains(&(S, 1, 1, vec![10, 11])));
        assert!(!st.moves.iter().any(|m| m.3.contains(&13)));
        // A straight cut: the run-out lifted.
        let answers = BTreeMap::from([((52, Edge::Out), Answer::Straight)]);
        let p = c.plan(&us, &[1, 0, 2], &answers, Some(1));
        let st = steps(&c, &split, &us, &p, &BTreeMap::new());
        assert_eq!(st.lifts, vec![(2, 3 * S, 4 * S)]);
        // A new track.
        let answers = BTreeMap::from([((52, Edge::Out), Answer::New)]);
        let p = c.plan(&us, &[1, 0, 2], &answers, Some(1));
        assert_eq!(new_tracks(&c, &p), vec![((52, Edge::Out), false)]);
        let st = steps(&c, &split, &us, &p, &BTreeMap::from([((52, Edge::Out), 7)]));
        assert!(st.moves.contains(&(-2 * S, 2, 7, vec![90])));
        // Over what is there: it goes last.
        let answers = BTreeMap::from([((52, Edge::Out), Answer::Over)]);
        let p = c.plan(&us, &[1, 0, 2], &answers, Some(1));
        assert!(splits(&us, &p).is_empty());
        let st = steps(&c, &c, &us, &p, &BTreeMap::new());
        assert_eq!(st.moves.last(), Some(&(-2 * S, 2, 2, vec![52])));
    }

    #[test]
    fn a_line_said_a_little_differently() {
        let toks = |t: &str| crate::word_index::tokens(t);
        let said: Vec<(usize, String)> = toks("well I never said that you know it was him").into_iter().enumerate().map(|(i, t)| (i + 10, t)).collect();
        assert_eq!(find_loose(&said, &toks("I never said that"), SAID_LEAST), Some(11));
        assert_eq!(find_loose(&said, &toks("You know, it was her."), SAID_LEAST), Some(15));
        assert_eq!(find_loose(&said, &toks("Nothing of the kind was spoken"), SAID_LEAST), None);
        assert_eq!(find_loose(&said, &[], SAID_LEAST), None);
    }

    #[test]
    fn a_locked_track_stays() {
        let mut c = cut(&["12A-1", "14A-1"]);
        c.lanes[2].locked = true;
        c.lanes[2].items.push(Piece { id: 80, clip: None, start: 0, dur: 2 * S });
        let ents = c.entries();
        let us = c.units(&ents, &c.groups(&ents, 3));
        let p = c.plan(&us, &[1, 0], &BTreeMap::new(), Some(1));
        assert!(!p.items.contains_key(&80));
        assert_eq!(c.top_down(), vec![1, 2, 3]);
    }
}
