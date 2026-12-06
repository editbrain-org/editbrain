//! Two versions of a cut compared by what is in them, as an editor reads a recut: what
//! was added, taken out, trimmed, slipped, moved or replaced, and what changed in its
//! sound, transitions and finishing.
//!
//! Each side is one sequence or a set of them (the reels of a film, in order: the
//! first of one side is compared with the first of the other), so a scene moved from
//! one reel to another is a move, not a removal and an addition.
//!
//! Material is matched by origin (`editbrain.origin`, kept for life through copies,
//! moves, splits and new versions), so a trimmed shot is the same shot wherever it went.
//! Pieces one Add Edit made of a shot, playing on as one (the same source running on,
//! nothing of their own set apart), are read as the one shot they play as. What has no
//! origin in common (a scene cut again from scratch from the same clips) is matched by
//! source and overlapping source range, and said to be only likely the same.
//!
//! Whether a matched piece moved is read as a text diff reads lines: on each track, the
//! longest run of pieces keeping their order stays in place, and the others moved; so a
//! trim upstream moving everything after it is not a move. What is on one side only,
//! between the same two pieces in place, is a replacement when the other side has
//! something there too, else an addition or a removal.
//!
//! Changes that belong together are grouped into blocks so a list reads like the story:
//! a run of shots (and their sound) that moved together is one move; changes over the
//! same stretch (a shot's picture and sound) are one; and in a sequence with markers, the changes under one marker
//! (up to the next) are one block, named by it.

use std::collections::{BTreeMap, BTreeSet};

use serde::Serialize;
use serde_json::json;

use crate::marker::MARKER;
use crate::model::{Id, Project, Sequence, Source};
use crate::time::Flicks;
use crate::transition::{Spec, TRANSITION, TRANSITION_OUT};
use crate::value::{Props, Value};
use crate::version::{origin, ORIGIN};
use crate::{Error, Result};

const LINK: &str = "editbrain.link";
/// An item's own sound: its level, pan and clip gain.
const SOUND: [&str; 3] = ["editbrain.gain", "editbrain.pan", "editbrain.clip_gain"];
const OFF: &str = "editbrain.off";
/// Kept about an item by the engine, not chosen by the editor: never a difference.
const KEPT: [&str; 3] = [ORIGIN, LINK, "editbrain.out_of_sync"];

/// Where a piece is on its side.
#[derive(Clone, Debug, PartialEq, Serialize)]
pub struct Span {
    pub sequence: Id,
    /// "V1", "A2".
    pub track: String,
    /// Its items, in order: more than one where Add Edits split a shot that plays on.
    pub items: Vec<Id>,
    pub start: Flicks,
    pub end: Flicks,
    pub source_in: Flicks,
    pub source_out: Flicks,
    /// Its first item's origin.
    pub origin: Id,
}

/// One difference: a matched piece that changed (`a` and `b`), or a piece on one side
/// only, or two in each other's place (replaced).
#[derive(Clone, Debug, Serialize)]
pub struct Difference {
    /// Its number in the list, in block order.
    pub id: usize,
    /// What finds it again in another comparison with the same other side (after some
    /// changes were taken): "b:" and its first item on side b, or for a removal "a:" and
    /// the origin, track and reel of what was removed.
    pub key: String,
    /// "added", "removed", "replaced", "moved", "trimmed", "slipped", "sound",
    /// "transition", "off", "finishing": one or more; or "shifted" alone (the gap before
    /// a piece in place differs, so the track sits earlier or later from there: `a` and
    /// `b` that piece, detail "by" the flicks b has more).
    pub kinds: Vec<&'static str>,
    pub a: Option<Span>,
    pub b: Option<Span>,
    /// Matched by source and range only, having no origin in common.
    pub likely: bool,
    /// By kind: "head" and "tail" (frames the source's in and out moved, b less a);
    /// "sound" and "off" ({key: [a, b]}, "slip" in samples); "transition" ({"in", "out":
    /// [a, b]}); "finishing" (the properties that differ).
    pub detail: serde_json::Map<String, serde_json::Value>,
    pub block: usize,
    /// In a three-way comparison, the keys of the changes on side a (`ours`) to the same
    /// material: a conflict, to be decided by watching.
    #[serde(skip_serializing_if = "Vec::is_empty")]
    pub conflicts: Vec<String>,
}

/// Differences that belong together.
#[derive(Clone, Debug, Serialize)]
pub struct Block {
    pub id: usize,
    /// The differences in it, by id, in order.
    pub changes: Vec<usize>,
    /// How many of each kind ("moved": 3 for a scene's three shots and their sound).
    pub kinds: BTreeMap<&'static str, usize>,
    /// The marker it is under, in the sequence it is in (b's, or a's for a sequence
    /// with nothing to compare it with).
    pub marker: Option<String>,
    pub sequence: Id,
    pub start: Flicks,
    pub end: Flicks,
}

/// A piece both sides have, its sync different: flicks out of sync on each (0: in sync).
#[derive(Clone, Debug, PartialEq, Serialize)]
pub struct SyncDifference {
    pub sequence: Id,
    pub track: String,
    pub item: Id,
    pub start: Flicks,
    pub a: Flicks,
    pub b: Flicks,
}

/// A track on one side only.
#[derive(Clone, Debug, PartialEq, Serialize)]
pub struct TrackDifference {
    /// "added" or "removed".
    pub kind: &'static str,
    pub sequence: Id,
    pub track: String,
}

/// A matched piece, changed or not: what a ribbon joins.
#[derive(Clone, Debug, PartialEq, Serialize)]
pub struct Matched {
    pub a: Vec<Id>,
    pub b: Vec<Id>,
    pub likely: bool,
    /// Its difference's id; none when it is the same.
    pub change: Option<usize>,
}

#[derive(Clone, Debug, Serialize)]
pub struct Comparison {
    pub a: Vec<Id>,
    pub b: Vec<Id>,
    pub changes: Vec<Difference>,
    pub blocks: Vec<Block>,
    pub tracks: Vec<TrackDifference>,
    pub pairs: Vec<Matched>,
    /// Pieces both have whose sync differs: out of sync on side a but not as b has it, or
    /// otherwise (`insync`); a result made by taking some changes and not others shows
    /// here where it broke sync and, once mended, no longer does.
    pub sync: Vec<SyncDifference>,
    /// In a three-way comparison (`compare_three`): what changed from the base to side a,
    /// as `changes` holds what changed from the base to side b.
    #[serde(skip_serializing_if = "Option::is_none")]
    pub ours: Option<Box<Comparison>>,
}

/// A shot on a track, as it plays: one item, or pieces of one split by Add Edits.
struct Run<'a> {
    side: usize,
    seq: usize,
    track: String,
    items: Vec<Id>,
    start: Flicks,
    end: Flicks,
    source: &'a Source,
    source_in: Flicks,
    slip: i64,
    origin: Id,
    props: &'a Props,
    /// The last piece's, for its transition out.
    last: &'a Props,
}

impl Run<'_> {
    /// Where its source ends: past its last frame, at its speed (backwards: before it).
    fn source_out(&self) -> Flicks {
        self.source_in + crate::speed::offset(self.props, self.source_in, self.end - self.start)
    }

    fn span(&self, seqs: &[&Sequence]) -> Span {
        Span {
            sequence: seqs[self.seq].id,
            track: self.track.clone(),
            items: self.items.clone(),
            start: self.start,
            end: self.end,
            source_in: self.source_in,
            source_out: self.source_out(),
            origin: self.origin,
        }
    }

    fn kind(&self) -> char {
        self.track.chars().next().unwrap_or(' ')
    }
}

/// The two props the same but for what the engine keeps.
fn same_props(x: &Props, y: &Props) -> bool {
    let keys: BTreeSet<&String> = x.keys().chain(y.keys()).collect();
    keys.into_iter().filter(|k| !KEPT.contains(&k.as_str())).all(|k| x.get(k) == y.get(k))
}

fn runs<'a>(side: usize, seqs: &[&'a Sequence]) -> Vec<Run<'a>> {
    let mut out: Vec<Run<'a>> = Vec::new();
    for (n, s) in seqs.iter().enumerate() {
        for t in &s.tracks {
            let label = t.label();
            let first = out.len();
            for it in &t.items {
                if out.len() > first {
                    let r = out.last_mut().unwrap();
                    if r.end == it.start && *r.source == it.source && r.source_out() == it.source_in && r.slip == it.slip && r.origin == origin(it) && same_props(r.last, &it.props) {
                        r.items.push(it.id);
                        r.end = it.end();
                        r.last = &it.props;
                        continue;
                    }
                }
                out.push(Run {
                    side,
                    seq: n,
                    track: label.clone(),
                    items: vec![it.id],
                    start: it.start,
                    end: it.end(),
                    source: &it.source,
                    source_in: it.source_in,
                    slip: it.slip,
                    origin: origin(it),
                    props: &it.props,
                    last: &it.props,
                });
            }
        }
    }
    out
}

fn overlap(a: &Run, b: &Run) -> Flicks {
    a.source_out().min(b.source_out()) - a.source_in.max(b.source_in)
}

fn same_place(a: &Run, b: &Run) -> bool {
    a.seq == b.seq && a.track == b.track
}

/// Indices of the longest strictly increasing run of `xs`.
fn longest_increasing(xs: &[Flicks]) -> Vec<usize> {
    let mut tails: Vec<usize> = Vec::new();
    let mut prev = vec![usize::MAX; xs.len()];
    for i in 0..xs.len() {
        let k = tails.partition_point(|&t| xs[t] < xs[i]);
        if k > 0 {
            prev[i] = tails[k - 1];
        }
        if k == tails.len() {
            tails.push(i);
        } else {
            tails[k] = i;
        }
    }
    let mut out = Vec::new();
    let mut at = tails.last().copied().unwrap_or(usize::MAX);
    while at != usize::MAX {
        out.push(at);
        at = prev[at];
    }
    out.reverse();
    out
}

fn transition(p: &Props, key: &str) -> Option<Spec> {
    p.get(key).and_then(Spec::from_value).map(|s| Spec { from: 0, ..s })
}

fn shown(s: Option<Spec>) -> serde_json::Value {
    s.map_or(serde_json::Value::Null, |s| json!({ "kind": s.kind.name(), "frames": s.frames, "align": s.align.name(), "curve": s.curve.name() }))
}

fn value(v: Option<&Value>) -> serde_json::Value {
    v.map_or(serde_json::Value::Null, |v| serde_json::to_value(v).unwrap_or_default())
}

/// What changed between two matched pieces, `moved` already known.
fn differences(a: &Run, b: &Run, moved: bool, frame: Flicks) -> (Vec<&'static str>, serde_json::Map<String, serde_json::Value>) {
    let mut kinds = Vec::new();
    let mut detail = serde_json::Map::new();
    if a.source != b.source {
        kinds.push("replaced");
    }
    if moved {
        kinds.push("moved");
    }
    let (head, tail) = (b.source_in - a.source_in, b.source_out() - a.source_out());
    if a.source == b.source && (head != 0 || tail != 0) {
        kinds.push(if head == tail { "slipped" } else { "trimmed" });
        detail.insert("head".into(), json!(head / frame));
        detail.insert("tail".into(), json!(tail / frame));
    }
    let mut sound = serde_json::Map::new();
    for k in SOUND {
        if a.props.get(k) != b.props.get(k) {
            sound.insert(k.into(), json!([value(a.props.get(k)), value(b.props.get(k))]));
        }
    }
    if a.slip != b.slip {
        sound.insert("slip".into(), json!([a.slip, b.slip]));
    }
    if !sound.is_empty() {
        kinds.push("sound");
        detail.insert("sound".into(), sound.into());
    }
    let (tin, tout) = ((transition(a.props, TRANSITION), transition(b.props, TRANSITION)), (transition(a.last, TRANSITION_OUT), transition(b.last, TRANSITION_OUT)));
    if tin.0 != tin.1 || tout.0 != tout.1 {
        kinds.push("transition");
        let mut t = serde_json::Map::new();
        if tin.0 != tin.1 {
            t.insert("in".into(), json!([shown(tin.0), shown(tin.1)]));
        }
        if tout.0 != tout.1 {
            t.insert("out".into(), json!([shown(tout.0), shown(tout.1)]));
        }
        detail.insert("transition".into(), t.into());
    }
    if a.props.get(OFF) != b.props.get(OFF) {
        kinds.push("off");
        detail.insert("off".into(), json!([value(a.props.get(OFF)), value(b.props.get(OFF))]));
    }
    let skip = |k: &str| KEPT.contains(&k) || SOUND.contains(&k) || k == OFF || k == TRANSITION || k == TRANSITION_OUT;
    let keys: BTreeSet<&String> = a.props.keys().chain(b.props.keys()).filter(|k| !skip(k)).collect();
    let finishing: Vec<&String> = keys.into_iter().filter(|k| a.props.get(*k) != b.props.get(*k)).collect();
    if !finishing.is_empty() {
        kinds.push("finishing");
        detail.insert("finishing".into(), json!(finishing));
    }
    (kinds, detail)
}

/// A difference before it has its number: where it sits for grouping (side, sequence
/// index, start, end: b's place, or where a removed piece would have been in b).
struct Found {
    kinds: Vec<&'static str>,
    a: Option<usize>,
    b: Option<usize>,
    likely: bool,
    detail: serde_json::Map<String, serde_json::Value>,
    at: (usize, usize, Flicks, Flicks),
    pair: Option<usize>,
}

/// Pieces of a and of b, by index.
type Sides = (Vec<usize>, Vec<usize>);

/// Union-find, for blocks.
fn root(up: &mut [usize], i: usize) -> usize {
    let mut r = i;
    while up[r] != r {
        r = up[r];
    }
    let mut i = i;
    while up[i] != r {
        let n = up[i];
        up[i] = r;
        i = n;
    }
    r
}

fn join(up: &mut [usize], i: usize, j: usize) {
    let (a, b) = (root(up, i), root(up, j));
    if a != b {
        up[a.max(b)] = a.min(b);
    }
}

/// Two stretches over the same time: overlapping, or starting at one place (a picture
/// and its sound taken out leave the same point). Neighbors meeting at a cut do not.
fn touch(a: (Flicks, Flicks), b: (Flicks, Flicks)) -> bool {
    (a.0 < b.1 && b.0 < a.1) || a.0 == b.0
}

/// Over one another or meeting: shots moved together sit end to end.
fn near(a: (Flicks, Flicks), b: (Flicks, Flicks)) -> bool {
    a.0 <= b.1 && b.0 <= a.1
}

/// The material a difference touches: its pieces' origins, by track.
fn touches(d: &Difference) -> BTreeSet<(Id, String)> {
    [&d.a, &d.b].into_iter().flatten().map(|s| (s.origin, s.track.clone())).collect()
}

impl Project {
    /// Two versions made from one base: what changed from `base` to `b` (`changes`, as
    /// `compare(base, b)` has them, keys to take with into a version of `a`), what changed
    /// from `base` to `a` (`ours`), and on each of b's changes the keys of a's changes to
    /// the same material (`conflicts`).
    pub fn compare_three(&self, base: &[Id], a: &[Id], b: &[Id]) -> Result<Comparison> {
        let mut theirs = self.compare(base, b)?;
        let ours = self.compare(base, a)?;
        for d in &mut theirs.changes {
            let mine = touches(d);
            d.conflicts = ours.changes.iter().filter(|o| !touches(o).is_disjoint(&mine)).map(|o| o.key.clone()).collect();
        }
        theirs.a = a.to_vec();
        theirs.ours = Some(Box::new(ours));
        Ok(theirs)
    }

    /// Compare side `a` with side `b`, each a sequence or a set of them in order.
    pub fn compare(&self, a: &[Id], b: &[Id]) -> Result<Comparison> {
        if a.is_empty() || b.is_empty() {
            return Err(Error::Invalid("compare needs a sequence on each side".into()));
        }
        let sides: [Vec<&Sequence>; 2] = [a.iter().map(|&s| self.sequence(s)).collect::<Result<_>>()?, b.iter().map(|&s| self.sequence(s)).collect::<Result<_>>()?];
        let mut all = runs(0, &sides[0]);
        let first_b = all.len();
        all.extend(runs(1, &sides[1]));
        let (ra, rb) = (0..first_b, first_b..all.len());

        // Matched by origin: the same place first, then the most source in common.
        let mut matched: Vec<(usize, usize, bool)> = Vec::new();
        let mut taken = vec![false; all.len()];
        let mut by_origin: BTreeMap<Id, (Vec<usize>, Vec<usize>)> = BTreeMap::new();
        for i in ra.clone() {
            by_origin.entry(all[i].origin).or_default().0.push(i);
        }
        for i in rb.clone() {
            by_origin.entry(all[i].origin).or_default().1.push(i);
        }
        let greedy = |cands: &mut Vec<((bool, bool, Flicks), usize, usize)>, likely: bool, taken: &mut Vec<bool>, matched: &mut Vec<(usize, usize, bool)>| {
            cands.sort_by(|x, y| y.0.cmp(&x.0).then(x.1.cmp(&y.1)).then(x.2.cmp(&y.2)));
            for &(_, i, j) in cands.iter() {
                if !taken[i] && !taken[j] {
                    taken[i] = true;
                    taken[j] = true;
                    matched.push((i, j, likely));
                }
            }
        };
        let mut cands = Vec::new();
        for (xs, ys) in by_origin.values() {
            for &i in xs {
                for &j in ys {
                    if all[i].kind() == all[j].kind() {
                        cands.push(((all[i].source == all[j].source, same_place(&all[i], &all[j]), overlap(&all[i], &all[j])), i, j));
                    }
                }
            }
        }
        greedy(&mut cands, false, &mut taken, &mut matched);
        // Then what is left by source and range.
        let mut cands = Vec::new();
        for i in ra.clone().filter(|&i| !taken[i]) {
            for j in rb.clone().filter(|&j| !taken[j]) {
                let (x, y) = (&all[i], &all[j]);
                if x.kind() == y.kind() && x.source == y.source && overlap(x, y) > 0 {
                    cands.push(((true, same_place(x, y), overlap(x, y)), i, j));
                }
            }
        }
        greedy(&mut cands, true, &mut taken, &mut matched);

        // In place: on each track, the longest run keeping its order.
        let mut in_place = vec![false; matched.len()];
        let mut groups: BTreeMap<(usize, &str), Vec<usize>> = BTreeMap::new();
        for (m, &(i, j, _)) in matched.iter().enumerate() {
            if same_place(&all[i], &all[j]) {
                groups.entry((all[i].seq, all[i].track.as_str())).or_default().push(m);
            }
        }
        let mut anchors: BTreeMap<(usize, String), Vec<(usize, usize)>> = BTreeMap::new();
        for ((seq, track), mut ms) in groups {
            ms.sort_by_key(|&m| all[matched[m].0].start);
            let keep = longest_increasing(&ms.iter().map(|&m| all[matched[m].1].start).collect::<Vec<_>>());
            for &k in &keep {
                in_place[ms[k]] = true;
            }
            anchors.insert((seq, track.to_string()), keep.iter().map(|&k| (matched[ms[k]].0, matched[ms[k]].1)).collect());
        }

        let frame = |side: usize, seq: usize| sides[side][seq].frame();
        let mut found: Vec<Found> = Vec::new();
        let mut pairs: Vec<Matched> = Vec::new();
        for (m, &(i, j, likely)) in matched.iter().enumerate() {
            let (x, y) = (&all[i], &all[j]);
            let (kinds, detail) = differences(x, y, !in_place[m], frame(1, y.seq));
            pairs.push(Matched { a: x.items.clone(), b: y.items.clone(), likely, change: None });
            if !kinds.is_empty() {
                found.push(Found { kinds, a: Some(i), b: Some(j), likely, detail, at: (1, y.seq, y.start, y.end), pair: Some(m) });
            }
        }

        // What is on one side only: between the same two pieces in place, a replacement
        // when both sides have something there.
        // By sequence, track and gap: a's pieces and b's.
        let mut gaps: BTreeMap<(usize, String, usize), Sides> = BTreeMap::new();
        let mut lone = Vec::new();
        for i in (0..all.len()).filter(|&i| !taken[i]) {
            let r = &all[i];
            let other = 1 - r.side;
            let paired = r.seq < sides[other].len() && sides[other][r.seq].tracks.iter().any(|t| t.label() == r.track);
            if !paired {
                lone.push(i);
                continue;
            }
            let anc = anchors.get(&(r.seq, r.track.clone())).map(Vec::as_slice).unwrap_or(&[]);
            let gap = anc.partition_point(|&(ai, bi)| all[if r.side == 0 { ai } else { bi }].start < r.start);
            let e = gaps.entry((r.seq, r.track.clone(), gap)).or_default();
            if r.side == 0 { e.0.push(i) } else { e.1.push(i) }
        }
        for ((seq, track, gap), (xs, ys)) in &gaps {
            let anc = anchors.get(&(*seq, track.clone())).map(Vec::as_slice).unwrap_or(&[]);
            let (mut xs, mut ys) = (xs.clone(), ys.clone());
            xs.sort_by_key(|&i| all[i].start);
            ys.sort_by_key(|&i| all[i].start);
            for k in 0..xs.len().max(ys.len()) {
                match (xs.get(k), ys.get(k)) {
                    (Some(&i), Some(&j)) => {
                        let (_, mut detail) = differences(&all[i], &all[j], false, frame(1, *seq));
                        detail.remove("head");
                        detail.remove("tail");
                        found.push(Found { kinds: vec!["replaced"], a: Some(i), b: Some(j), likely: false, detail, at: (1, *seq, all[j].start, all[j].end), pair: None });
                    }
                    (None, Some(&j)) => found.push(Found { kinds: vec!["added"], a: None, b: Some(j), likely: false, detail: Default::default(), at: (1, *seq, all[j].start, all[j].end), pair: None }),
                    (Some(&i), None) => {
                        // Where it would have been in b: as far after the piece in place
                        // before it as it was in a, short of the next.
                        let x = &all[i];
                        let after = gap.checked_sub(1).map(|g| anc[g]);
                        let mut t = after.map_or(x.start, |(ai, bi)| all[bi].end + (x.start - all[ai].end));
                        if let Some(&(_, bi)) = anc.get(*gap) {
                            t = t.min(all[bi].start);
                        }
                        found.push(Found { kinds: vec!["removed"], a: Some(i), b: None, likely: false, detail: Default::default(), at: (1, *seq, t, t), pair: None });
                    }
                    (None, None) => {}
                }
            }
        }
        // Filler: two pieces in place next to each other on a track, nothing between them
        // on either side, with a different gap between them (the first from the reel's
        // start): the track sits earlier or later from there than b has it. Matching by
        // order alone missed it (a whole track 104 frames late after a literal take).
        for ((seq, track), anc) in &anchors {
            for k in 0..anc.len() {
                if gaps.get(&(*seq, track.clone(), k)).is_some_and(|(x, y)| !x.is_empty() || !y.is_empty()) {
                    continue;
                }
                let (ai, bi) = anc[k];
                let (pa, pb) = if k == 0 { (0, 0) } else { (all[anc[k - 1].0].end, all[anc[k - 1].1].end) };
                let by = (all[bi].start - pb) - (all[ai].start - pa);
                if by == 0 {
                    continue;
                }
                // Something moved between them (matched, but not in place) is its own change.
                let between = |side: usize, lo: Flicks, hi: Flicks| all.iter().any(|r| r.side == side && r.seq == *seq && &r.track == track && r.start >= lo && r.start < hi);
                if between(0, pa, all[ai].start) || between(1, pb, all[bi].start) {
                    continue;
                }
                let mut detail = serde_json::Map::new();
                detail.insert("by".into(), by.into());
                found.push(Found { kinds: vec!["shifted"], a: Some(ai), b: Some(bi), likely: false, detail, at: (1, *seq, all[bi].start, all[bi].start), pair: None });
            }
        }
        for i in lone {
            let r = &all[i];
            let (kind, a, b) = if r.side == 0 { ("removed", Some(i), None) } else { ("added", None, Some(i)) };
            let side = if r.side == 0 && r.seq >= sides[1].len() { 0 } else { 1 };
            let (start, end) = if side == r.side { (r.start, r.end) } else { (r.start, r.start) };
            found.push(Found { kinds: vec![kind], a, b, likely: false, detail: Default::default(), at: (side, r.seq, start, end), pair: None });
        }

        // Blocks: moves next to or over one another on both sides; the rest over the same
        // stretch in b, then under one marker.
        let mut up: Vec<usize> = (0..found.len()).collect();
        let moved = |f: &Found| f.kinds.contains(&"moved");
        for x in 0..found.len() {
            for y in x + 1..found.len() {
                let (f, g) = (&found[x], &found[y]);
                let together = if moved(f) && moved(g) {
                    let (fa, fb, ga, gb) = (&all[f.a.unwrap()], &all[f.b.unwrap()], &all[g.a.unwrap()], &all[g.b.unwrap()]);
                    fa.seq == ga.seq && fb.seq == gb.seq && near((fa.start, fa.end), (ga.start, ga.end)) && near((fb.start, fb.end), (gb.start, gb.end))
                } else {
                    !moved(f) && !moved(g) && f.at.0 == g.at.0 && f.at.1 == g.at.1 && touch((f.at.2, f.at.3), (g.at.2, g.at.3))
                };
                if together {
                    join(&mut up, x, y);
                }
            }
        }
        let markers: [Vec<Vec<(Flicks, String)>>; 2] = [0, 1].map(|side| {
            sides[side]
                .iter()
                .map(|s| {
                    let mut ms: Vec<(Flicks, String)> = self.annotations.values().filter(|n| n.kind == MARKER && n.target == s.id).map(|n| (n.start, match n.props.get("name") { Some(Value::Text(t)) => t.clone(), _ => String::new() })).collect();
                    ms.sort();
                    ms
                })
                .collect()
        });
        let section = |f: &Found| -> Option<(usize, String)> {
            let ms = &markers[f.at.0][f.at.1];
            let n = ms.partition_point(|m| m.0 <= f.at.2);
            n.checked_sub(1).map(|k| (k, ms[k].1.clone()))
        };
        let mut by_section: BTreeMap<(usize, usize, usize), usize> = BTreeMap::new();
        for (x, f) in found.iter().enumerate() {
            if moved(f) {
                continue;
            }
            if let Some((k, _)) = section(f) {
                let key = (f.at.0, f.at.1, k);
                match by_section.get(&key) {
                    Some(&y) => join(&mut up, x, y),
                    None => {
                        by_section.insert(key, x);
                    }
                }
            }
        }
        let mut members: BTreeMap<usize, Vec<usize>> = BTreeMap::new();
        for x in 0..found.len() {
            let r = root(&mut up, x);
            members.entry(r).or_default().push(x);
        }
        let mut blocks: Vec<Vec<usize>> = members.into_values().collect();
        for b in &mut blocks {
            b.sort_by_key(|&x| (found[x].at, all[found[x].a.or(found[x].b).unwrap()].track.clone()));
        }
        blocks.sort_by_key(|b| found[b[0]].at);

        let mut changes = Vec::new();
        let mut out_blocks = Vec::new();
        for (n, b) in blocks.iter().enumerate() {
            let first = &found[b[0]];
            let mut kinds: BTreeMap<&'static str, usize> = BTreeMap::new();
            let mut ids = Vec::new();
            for &x in b {
                let f = &found[x];
                let id = changes.len();
                ids.push(id);
                for k in &f.kinds {
                    *kinds.entry(k).or_default() += 1;
                }
                if let Some(m) = f.pair {
                    pairs[m].change = Some(id);
                }
                let key = match (f.a, f.b) {
                    (_, Some(j)) if f.kinds == ["shifted"] => format!("s:{}", all[j].items[0]),
                    (_, Some(j)) => format!("b:{}", all[j].items[0]),
                    (Some(i), None) => format!("a:{}:{}:{}", all[i].origin, all[i].track, all[i].seq),
                    (None, None) => unreachable!("a difference is on one side at least"),
                };
                changes.push(Difference {
                    id,
                    key,
                    kinds: f.kinds.clone(),
                    a: f.a.map(|i| all[i].span(&sides[0])),
                    b: f.b.map(|i| all[i].span(&sides[1])),
                    likely: f.likely,
                    detail: f.detail.clone(),
                    block: n,
                    conflicts: Vec::new(),
                });
            }
            let (side, seq) = (first.at.0, first.at.1);
            out_blocks.push(Block {
                id: n,
                changes: ids,
                kinds,
                marker: if moved(first) { None } else { section(first).map(|s| s.1) },
                sequence: sides[side][seq].id,
                start: b.iter().map(|&x| found[x].at.2).min().unwrap_or(0),
                end: b.iter().map(|&x| found[x].at.3).max().unwrap_or(0),
            });
        }

        let mut tracks = Vec::new();
        for n in 0..sides[0].len().max(sides[1].len()) {
            let labels = |side: usize| -> BTreeSet<String> { sides[side].get(n).map(|s| s.tracks.iter().map(|t| t.label()).collect()).unwrap_or_default() };
            let (x, y) = (labels(0), labels(1));
            if n < sides[0].len() && n < sides[1].len() {
                tracks.extend(x.difference(&y).map(|t| TrackDifference { kind: "removed", sequence: sides[0][n].id, track: t.clone() }));
                tracks.extend(y.difference(&x).map(|t| TrackDifference { kind: "added", sequence: sides[1][n].id, track: t.clone() }));
            }
        }
        let sync = sync_differences(&sides, &pairs);
        Ok(Comparison { a: a.to_vec(), b: b.to_vec(), changes, blocks: out_blocks, tracks, pairs, sync, ours: None })
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::edit::Place;
    use crate::model::TrackKind;

    const F: i64 = crate::time::FLICKS_PER_SECOND / 24;

    /// A shot: its media, origin, source in and length (frames), and props of its own.
    struct Shot(&'static str, i64, i64, i64, Props);

    fn shot(media: &'static str, origin: i64, from: i64, len: i64) -> Shot {
        Shot(media, origin, from, len, Props::new())
    }

    /// A sequence of `shots` end to end on V1, and on A1 too with `sound`.
    fn cut(p: &mut Project, name: &str, shots: &[Shot], sound: bool) -> Id {
        let (s, _) = p.add_sequence(name, (24, 1)).unwrap();
        let (v1, _) = p.add_track(s, TrackKind::Video, "V1").unwrap();
        let a1 = sound.then(|| p.add_track(s, TrackKind::Audio, "A1").unwrap().0);
        let mut at = 0;
        for Shot(media, o, from, len, props) in shots {
            for t in [Some(v1), a1].into_iter().flatten() {
                let mut props = props.clone();
                props.insert(ORIGIN.into(), Value::Int(*o + if Some(t) == a1 { 1000 } else { 0 }));
                p.overwrite(t, at * F, Place { source: Source::Media { media: (*media).into(), channel: 0 }, source_in: from * F, dur: len * F, slip: 0, props }).unwrap();
            }
            at += len;
        }
        s
    }

    fn kinds(c: &Comparison) -> Vec<Vec<&'static str>> {
        c.changes.iter().map(|d| d.kinds.clone()).collect()
    }

    fn reel(p: &mut Project, name: &str) -> Id {
        cut(p, name, &[shot("x", 1, 0, 100), shot("y", 2, 0, 100), shot("z", 3, 0, 100), shot("w", 4, 0, 100)], false)
    }

    #[test]
    fn the_same_cut_has_no_differences_and_an_add_edit_is_none() {
        let mut p = Project::new();
        let a = reel(&mut p, "v1");
        let b = cut(&mut p, "v2", &[shot("x", 1, 0, 50), shot("x", 1, 50, 50), shot("y", 2, 0, 100), shot("z", 3, 0, 100), shot("w", 4, 0, 100)], false);
        let c = p.compare(&[a], &[b]).unwrap();
        assert!(c.changes.is_empty() && c.blocks.is_empty() && c.tracks.is_empty(), "{:?}", kinds(&c));
        assert_eq!(c.pairs.len(), 4);
        assert_eq!(c.pairs[0].b.len(), 2, "the split shot is one piece");
    }

    #[test]
    fn a_trim_is_a_trim_and_what_follows_has_not_moved() {
        let mut p = Project::new();
        let a = reel(&mut p, "v1");
        let b = cut(&mut p, "v2", &[shot("x", 1, 0, 98), shot("y", 2, 3, 97), shot("z", 3, 10, 100), shot("w", 4, 0, 100)], false);
        let c = p.compare(&[a], &[b]).unwrap();
        assert_eq!(kinds(&c), vec![vec!["trimmed"], vec!["trimmed"], vec!["slipped"]]);
        let d: Vec<_> = c.changes.iter().map(|d| (d.detail["head"].as_i64().unwrap(), d.detail["tail"].as_i64().unwrap())).collect();
        assert_eq!(d, vec![(0, -2), (3, 0), (10, 10)]);
        assert_eq!(c.blocks.len(), 3, "neighbors, not over one another: apart");
    }

    #[test]
    fn shots_moved_together_with_their_sound_are_one_move() {
        let mut p = Project::new();
        let shots = |order: &[i64]| order.iter().map(|&o| shot(["x", "y", "z", "w"][o as usize - 1], o, 0, 100)).collect::<Vec<_>>();
        let a = cut(&mut p, "v1", &shots(&[1, 2, 3, 4]), true);
        let b = cut(&mut p, "v2", &shots(&[1, 3, 4, 2]), true);
        let c = p.compare(&[a], &[b]).unwrap();
        assert_eq!(kinds(&c), vec![vec!["moved"], vec!["moved"]], "y on V1 and A1");
        assert_eq!(c.blocks.len(), 1);
        assert_eq!(c.blocks[0].kinds, BTreeMap::from([("moved", 2)]));
        let v3 = cut(&mut p, "v3", &shots(&[3, 4, 1, 2]), true);
        let c = p.compare(&[a], &[v3]).unwrap();
        assert_eq!(c.changes.len(), 4, "two shots on two tracks");
        assert_eq!(c.blocks.len(), 1, "a scene moved is one move");
    }

    #[test]
    fn replaced_added_removed() {
        let mut p = Project::new();
        let a = reel(&mut p, "v1");
        let b = cut(&mut p, "v2", &[shot("r", 10, 0, 50), shot("x", 1, 0, 100), shot("q", 9, 0, 80), shot("z", 3, 0, 100)], false);
        let c = p.compare(&[a], &[b]).unwrap();
        let got: Vec<_> = c.changes.iter().map(|d| (d.kinds.clone(), d.a.as_ref().map(|s| s.start / F), d.b.as_ref().map(|s| s.start / F))).collect();
        assert_eq!(got, vec![(vec!["added"], None, Some(0)), (vec!["replaced"], Some(100), Some(150)), (vec!["removed"], Some(300), None)]);
        assert_eq!(c.blocks[2].start / F, 330, "removed where it would have been");
        // Something else in its place at the end is a replacement too.
        let b = cut(&mut p, "v3", &[shot("x", 1, 0, 100), shot("y", 2, 0, 100), shot("z", 3, 0, 100), shot("r", 10, 0, 50)], false);
        assert_eq!(kinds(&p.compare(&[a], &[b]).unwrap()), vec![vec!["replaced"]]);
    }

    #[test]
    fn a_level_a_transition_and_finishing() {
        let mut p = Project::new();
        let a = cut(&mut p, "v1", &[shot("x", 1, 0, 100), shot("y", 2, 0, 100)], true);
        let mut loud = shot("y", 2, 0, 100);
        loud.4.insert("editbrain.gain".into(), Value::Float(0.5));
        loud.4.insert("editbrain.correction".into(), Value::Map(Default::default()));
        loud.4.insert(TRANSITION.into(), Spec { kind: crate::transition::Kind::Dissolve, frames: 12, align: crate::transition::Align::Centre, from: 77, curve: crate::transition::Curve::Linear }.to_value());
        let b = cut(&mut p, "v2", &[shot("x", 1, 0, 100), loud], true);
        let c = p.compare(&[a], &[b]).unwrap();
        assert_eq!(kinds(&c), vec![vec!["sound", "transition", "finishing"]; 2]);
        assert_eq!(c.changes[0].detail["sound"]["editbrain.gain"], json!([null, 0.5]));
        assert_eq!(c.changes[0].detail["finishing"], json!(["editbrain.correction"]));
        assert_eq!(c.changes[0].detail["transition"]["in"][1]["frames"], json!(12));
    }

    #[test]
    fn a_scene_moved_between_reels_is_a_move() {
        let mut p = Project::new();
        let r1 = cut(&mut p, "r1", &[shot("x", 1, 0, 100), shot("y", 2, 0, 100)], false);
        let r2 = cut(&mut p, "r2", &[shot("z", 3, 0, 100)], false);
        let s1 = cut(&mut p, "r1 v2", &[shot("x", 1, 0, 100)], false);
        let s2 = cut(&mut p, "r2 v2", &[shot("z", 3, 0, 100), shot("y", 2, 0, 100)], false);
        let c = p.compare(&[r1, r2], &[s1, s2]).unwrap();
        assert_eq!(kinds(&c), vec![vec!["moved"]]);
        let d = &c.changes[0];
        assert_eq!((d.a.as_ref().unwrap().sequence, d.b.as_ref().unwrap().sequence), (r1, s2));
    }

    #[test]
    fn no_origin_in_common_is_likely_the_same() {
        let mut p = Project::new();
        let a = cut(&mut p, "v1", &[shot("x", 1, 0, 100)], false);
        let b = cut(&mut p, "v2", &[shot("x", 50, 10, 100)], false);
        let c = p.compare(&[a], &[b]).unwrap();
        assert_eq!(kinds(&c), vec![vec!["slipped"]]);
        assert!(c.changes[0].likely && c.pairs[0].likely);
    }

    #[test]
    fn changes_under_one_marker_are_one_block_named_by_it() {
        let mut p = Project::new();
        let a = reel(&mut p, "v1");
        let b = cut(&mut p, "v2", &[shot("x", 1, 0, 98), shot("y", 2, 0, 100), shot("z", 3, 0, 97), shot("w", 4, 5, 95)], false);
        let c = p.compare(&[a], &[b]).unwrap();
        assert_eq!(c.blocks.len(), 3, "apart, no markers");
        p.add_marker(b, 0, "red", "Scene 4", "").unwrap();
        let c = p.compare(&[a], &[b]).unwrap();
        let blocks: Vec<_> = c.blocks.iter().map(|k| (k.marker.clone(), k.changes.len())).collect();
        assert_eq!(blocks, vec![(Some("Scene 4".into()), 3)]);
        p.add_marker(b, 150 * F, "red", "Scene 5", "").unwrap();
        let c = p.compare(&[a], &[b]).unwrap();
        let blocks: Vec<_> = c.blocks.iter().map(|k| (k.marker.clone(), k.changes.len())).collect();
        assert_eq!(blocks, vec![(Some("Scene 4".into()), 1), (Some("Scene 5".into()), 2)]);
    }

    #[test]
    fn a_long_reel_compares_quickly() {
        let mut p = Project::new();
        let n = 1000;
        let a = cut(&mut p, "v1", &(1..=n).map(|o| shot("m", o, o * 10, 20)).collect::<Vec<_>>(), true);
        // Every third shot trimmed, every tenth taken out, and the reel's halves swapped.
        let mut order: Vec<i64> = (n / 2 + 1..=n).chain(1..=n / 2).filter(|o| o % 10 != 0).collect();
        order.swap(5, 400);
        let b = cut(&mut p, "v2", &order.iter().map(|&o| shot("m", o, o * 10, if o % 3 == 0 { 18 } else { 20 })).collect::<Vec<_>>(), true);
        let t = std::time::Instant::now();
        let c = p.compare(&[a], &[b]).unwrap();
        let ms = t.elapsed().as_millis();
        assert!(ms < 1000, "{ms} ms for {} changes", c.changes.len());
        assert_eq!(c.pairs.len(), 2 * 900);
        assert_eq!(c.changes.iter().filter(|d| d.kinds == ["removed"]).count(), 200);
    }

    #[test]
    fn three_way_finds_the_conflicts() {
        let mut p = Project::new();
        let base = reel(&mut p, "base");
        // Ours trims x and moves nothing; theirs trims x too, and takes w out.
        let ours = cut(&mut p, "ours", &[shot("x", 1, 0, 90), shot("y", 2, 0, 100), shot("z", 3, 0, 100), shot("w", 4, 0, 100)], false);
        let theirs = cut(&mut p, "theirs", &[shot("x", 1, 0, 95), shot("y", 2, 0, 100), shot("z", 3, 0, 100)], false);
        let c = p.compare_three(&[base], &[ours], &[theirs]).unwrap();
        assert_eq!(kinds(&c), vec![vec!["trimmed"], vec!["removed"]]);
        assert_eq!(kinds(c.ours.as_ref().unwrap()), vec![vec!["trimmed"]]);
        assert_eq!(c.changes[0].conflicts, vec![c.ours.as_ref().unwrap().changes[0].key.clone()], "both trimmed x");
        assert!(c.changes[1].conflicts.is_empty(), "only theirs took w out");
    }

    #[test]
    fn tracks_on_one_side() {
        let mut p = Project::new();
        let a = cut(&mut p, "v1", &[shot("x", 1, 0, 100)], true);
        let b = cut(&mut p, "v2", &[shot("x", 1, 0, 100)], false);
        let c = p.compare(&[a], &[b]).unwrap();
        assert_eq!(c.tracks, vec![TrackDifference { kind: "removed", sequence: a, track: "A1".into() }]);
        assert_eq!(kinds(&c), vec![vec!["removed"]]);
    }
}

/// Matched pieces whose sync differs between the sides (see `Comparison::sync`).
fn sync_differences(sides: &[Vec<&Sequence>; 2], pairs: &[Matched]) -> Vec<SyncDifference> {
    let offsets = |side: usize| -> BTreeMap<Id, Flicks> { sides[side].iter().flat_map(|s| crate::insync::offsets(s)).map(|(id, (off, _))| (id, off)).collect() };
    let (oa, ob) = (offsets(0), offsets(1));
    let mut at: BTreeMap<Id, (Id, String, Flicks)> = BTreeMap::new();
    for s in &sides[0] {
        for t in &s.tracks {
            for i in &t.items {
                at.insert(i.id, (s.id, t.label(), i.start));
            }
        }
    }
    let mut out = Vec::new();
    for m in pairs {
        for (n, &x) in m.a.iter().enumerate() {
            let y = m.b.get(n).or(m.b.last()).copied().unwrap_or(0);
            let (a, b) = (oa.get(&x).copied().unwrap_or(0), ob.get(&y).copied().unwrap_or(0));
            if a != b && let Some((sequence, track, start)) = at.get(&x) {
                out.push(SyncDifference { sequence: *sequence, track: track.clone(), item: x, start: *start, a, b });
            }
        }
    }
    out.sort_by_key(|d| (d.sequence, d.start));
    out
}
