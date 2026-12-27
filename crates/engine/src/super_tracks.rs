//! Super tracks (docs/super-tracks.md): two or more of a sequence's tracks kept together
//! and, collapsed, shown as one lane whose edits are made to every one of them. The
//! arithmetic, with nothing of the project in it; super_tracks_glue.rs asks it for the
//! engine.
//!
//! The tracks stay real tracks. A sequence keeps its super tracks in its property
//! `editbrain.super_tracks`, [{"id", "name", "tracks": [track ids]}]; which are collapsed
//! is each person's view of the sequence (`timeline.super_collapsed`). A track is in one
//! super track at most.
//!
//! Collapsed, the lane is where its top track was; its other tracks have no lane. Sound
//! joined to the sample may be cut up to half a frame from its picture: cuts that near
//! each other on a lane's tracks are one cut.

use text::tx;
use std::collections::{BTreeMap, BTreeSet};

use anyhow::{Result, ensure};
use serde_json::{Value, json};

/// The sequence's property: [{"id", "name", "tracks"}].
pub const PROP: &str = "editbrain.super_tracks";
/// The sequence's view value: the ids of the super tracks collapsed.
pub const COLLAPSED: &str = "timeline.super_collapsed";
/// Preference: what a lane's trim does at a cut only some of its tracks have, when the
/// trim would go past it: "trim" (the clip beyond it is trimmed too) or "stop".
pub const PARTIAL: &str = "timeline.super_partial_cut";

/// A super track as kept.
#[derive(Clone, Debug, PartialEq)]
pub struct Group {
    pub id: u64,
    pub name: String,
    pub tracks: Vec<u64>,
}

impl Group {
    pub fn json(&self) -> Value {
        json!({"id": self.id, "name": self.name, "tracks": self.tracks})
    }

    /// What a lane's header says: its name, else its tracks' ("V1 A1 A2").
    pub fn label(&self, names: &BTreeMap<u64, String>) -> String {
        if !self.name.is_empty() {
            return self.name.clone();
        }
        self.tracks.iter().map(|t| names.get(t).map_or("?", String::as_str)).collect::<Vec<_>>().join(" ")
    }
}

fn unique(tracks: impl IntoIterator<Item = u64>) -> Vec<u64> {
    let mut out = Vec::new();
    for t in tracks {
        if !out.contains(&t) {
            out.push(t);
        }
    }
    out
}

/// A sequence's super tracks as kept (`kept`, its property), made sound: each of two or
/// more tracks the sequence has (`have`), a track in the first that names it only.
pub fn read(kept: Option<&Value>, have: &[u64]) -> Vec<Group> {
    let mut out = Vec::new();
    let mut taken: BTreeSet<u64> = BTreeSet::new();
    for g in kept.and_then(Value::as_array).into_iter().flatten().filter(|g| g.is_object()) {
        let tracks: Vec<u64> = unique(g["tracks"].as_array().into_iter().flatten().filter_map(Value::as_u64)).into_iter().filter(|t| have.contains(t) && !taken.contains(t)).collect();
        if tracks.len() < 2 {
            continue;
        }
        taken.extend(tracks.iter().copied());
        out.push(Group { id: g["id"].as_u64().unwrap_or(0), name: g["name"].as_str().unwrap_or("").to_string(), tracks });
    }
    out
}

/// `groups` with a new super track of `tracks` (two or more): each leaves the one it was
/// in, and one left with a single track is dissolved. The groups, and the new one's id.
pub fn made(groups: &[Group], tracks: &[u64], name: &str) -> Result<(Vec<Group>, u64)> {
    let tracks = unique(tracks.iter().copied());
    ensure!(tracks.len() >= 2, tx!("a super track is two or more tracks"));
    let mut kept: Vec<Group> = Vec::new();
    for g in groups {
        let rest: Vec<u64> = g.tracks.iter().copied().filter(|t| !tracks.contains(t)).collect();
        if rest.len() >= 2 {
            kept.push(Group { tracks: rest, ..g.clone() });
        }
    }
    let new = groups.iter().map(|g| g.id).max().unwrap_or(0) + 1;
    kept.push(Group { id: new, name: name.to_string(), tracks });
    Ok((kept, new))
}

/// `groups` with one dissolved.
pub fn without(groups: &[Group], group: u64) -> Vec<Group> {
    groups.iter().filter(|g| g.id != group).cloned().collect()
}

pub fn renamed(groups: &[Group], group: u64, name: &str) -> Vec<Group> {
    groups.iter().map(|g| if g.id == group { Group { name: name.to_string(), ..g.clone() } } else { g.clone() }).collect()
}

pub fn group_of(groups: &[Group], track: u64) -> Option<&Group> {
    groups.iter().find(|g| g.tracks.contains(&track))
}

/// How a sequence's tracks fold into lanes: from `order` (the track ids top down as they
/// would be drawn one by one), its super tracks and the ids of those collapsed.
#[derive(Clone, Debug, Default)]
pub struct Fold {
    /// A track of a collapsed super track: the top track of its lane.
    pub lead: BTreeMap<u64, u64>,
    /// The tracks with no lane of their own.
    pub hidden: BTreeSet<u64>,
    /// Each collapsed super track by its top track, with its tracks top down.
    pub by_lead: BTreeMap<u64, (Group, Vec<u64>)>,
}

impl Fold {
    pub fn new(groups: &[Group], collapsed: &BTreeSet<u64>, order: &[u64]) -> Fold {
        let mut f = Fold::default();
        let place = |t: &u64| order.iter().position(|o| o == t);
        for g in groups.iter().filter(|g| collapsed.contains(&g.id)) {
            let mut ms: Vec<u64> = g.tracks.iter().copied().filter(|t| place(t).is_some()).collect();
            ms.sort_by_key(place);
            if ms.len() < 2 {
                continue;
            }
            for t in &ms {
                f.lead.insert(*t, ms[0]);
            }
            f.hidden.extend(ms[1..].iter().copied());
            f.by_lead.insert(ms[0], (g.clone(), ms));
        }
        f
    }

    /// The collapsed super track `track` is in, if any.
    pub fn group(&self, track: u64) -> Option<&Group> {
        self.lead.get(&track).map(|l| &self.by_lead[l].0)
    }

    /// The tracks an edit on `track` is made to: its collapsed super track's, top down,
    /// else itself alone.
    pub fn members(&self, track: u64) -> Vec<u64> {
        self.lead.get(&track).map_or_else(|| vec![track], |l| self.by_lead[l].1.clone())
    }

    /// Tracks, each with the rest of its collapsed super track.
    pub fn expand(&self, tracks: &[u64]) -> Vec<u64> {
        unique(tracks.iter().flat_map(|t| self.members(*t)))
    }

    /// The selectors' "off" set with `track`'s lane turned the other way (or `on`, as
    /// said): all of a collapsed super track's go together, as its top track's goes.
    pub fn toggled(&self, off: &BTreeSet<u64>, track: u64, on: Option<bool>) -> BTreeSet<u64> {
        let ms = self.members(track);
        let lead = self.lead.get(&track).copied().unwrap_or(track);
        let mut out = off.clone();
        if on.unwrap_or(off.contains(&lead)) {
            out.retain(|t| !ms.contains(t));
        } else {
            out.extend(ms);
        }
        out
    }

    /// The selectors' "off" set with every lane's selectors as its top track's is.
    pub fn together(&self, off: &BTreeSet<u64>) -> BTreeSet<u64> {
        let mut out = off.clone();
        for (lead, (_, ms)) in &self.by_lead {
            if out.contains(lead) {
                out.extend(ms.iter().copied());
            } else {
                out.retain(|t| !ms.contains(t));
            }
        }
        out
    }
}

/// A track's items as a lane's arithmetic sees them: (id, start, end), in start order.
#[derive(Clone, Debug, PartialEq)]
pub struct Lane {
    pub id: u64,
    pub items: Vec<(u64, i64, i64)>,
}

impl Lane {
    /// Its edit points: each time an item starts or ends.
    pub fn cuts(&self) -> BTreeSet<i64> {
        self.items.iter().flat_map(|(_, a, b)| [*a, *b]).collect()
    }
}

/// Whether two times are one place on a lane: within half a frame (`frame` flicks; 0:
/// the same time only).
fn near(a: i64, b: i64, frame: i64) -> bool {
    2 * (a - b).abs() <= frame
}

/// A lane's cuts, from its tracks' (top down): (time, the tracks that have it), in time
/// order. Cuts within half a frame of each other on different tracks are one, at the
/// top-most track's time.
pub fn lane_cuts(tracks: &[Lane], frame: i64) -> Vec<(i64, Vec<u64>)> {
    let mut out: Vec<(i64, Vec<u64>)> = Vec::new();
    for t in tracks {
        for at in t.cuts() {
            match out.iter_mut().find(|(k, _)| near(*k, at, frame)) {
                Some((_, have)) => {
                    if !have.contains(&t.id) {
                        have.push(t.id);
                    }
                }
                None => out.push((at, vec![t.id])),
            }
        }
    }
    out.sort_by_key(|(at, _)| *at);
    out
}

/// The cuts of a lane that only some of its tracks have: their times. A track with
/// nothing on either side of the place (filler through it, or past its end) is not
/// counted as lacking the cut.
pub fn partial(tracks: &[Lane], frame: i64) -> Vec<i64> {
    lane_cuts(tracks, frame)
        .into_iter()
        .filter(|(at, have)| tracks.iter().any(|t| !have.contains(&t.id) && t.items.iter().any(|(_, a, b)| 2 * a < 2 * at - frame && 2 * at + frame < 2 * b)))
        .map(|(at, _)| at)
        .collect()
}

/// What a collapsed lane shows at a time: (track, item) of its top-most track playing
/// there, or None in filler.
pub fn piece_at(tracks: &[Lane], at: i64) -> Option<(u64, u64)> {
    tracks.iter().find_map(|t| t.items.iter().find(|(_, a, b)| *a <= at && at < *b).map(|(id, _, _)| (t.id, *id)))
}

/// A collapsed lane as it is drawn: (start, end, track, item) between each pair of its
/// cuts where anything plays, named by the top-most track's piece there.
pub fn segments(tracks: &[Lane], frame: i64) -> Vec<(i64, i64, u64, u64)> {
    let edges: Vec<i64> = lane_cuts(tracks, frame).into_iter().map(|(at, _)| at).collect();
    edges.windows(2).filter_map(|w| piece_at(tracks, (w[0] + w[1]).div_euclid(2)).map(|(t, it)| (w[0], w[1], t, it))).collect()
}

/// A side of a cut.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Side {
    /// The end of the piece before it.
    Out,
    /// The start of the piece after it.
    In,
}

/// How far the cut at `at` on `track` can be trimmed toward shortening its `side` (out:
/// earlier; in: later) before the piece it shortens is used up: that piece's length, or
/// None if the track has no such cut.
pub fn room(track: &Lane, at: i64, side: Side, frame: i64) -> Option<i64> {
    track.items.iter().find(|(_, a, b)| near(if side == Side::Out { *b } else { *a }, at, frame)).map(|(_, a, b)| b - a)
}

/// Whether trimming `points` ((track, at, side)) by `by` flicks would use up a piece on
/// one of them: a shortening trim that goes past the next cut on some track, which only
/// that track (or some) has. The amount it can go before then, or None when it does not
/// come to that.
pub fn past_partial(tracks: &[Lane], points: &[(u64, i64, Side)], by: i64, frame: i64) -> Option<i64> {
    let mut least: Option<i64> = None;
    for (track, at, side) in points {
        let shortens = (*side == Side::Out && by < 0) || (*side == Side::In && by > 0);
        let Some(t) = tracks.iter().find(|t| t.id == *track).filter(|_| shortens) else { continue };
        if let Some(r) = room(t, *at, *side, frame)
            && by.abs() >= r
            && least.is_none_or(|l| r < l)
        {
            least = Some(r);
        }
    }
    least
}

/// For each item of a lane's tracks, the items beside it (playing anywhere while it
/// does) on the lane's other tracks: {item: [items]}, those with none left out. What a
/// piece picked on a collapsed lane takes with it.
pub fn beside_all(tracks: &[Lane]) -> BTreeMap<u64, Vec<u64>> {
    let mut out = BTreeMap::new();
    for t in tracks {
        let others: Vec<&Lane> = tracks.iter().filter(|o| o.id != t.id).collect();
        for (id, a, b) in &t.items {
            let with: Vec<u64> = others
                .iter()
                .flat_map(|o| {
                    let from = o.items.partition_point(|(_, _, e)| *e <= *a);
                    o.items[from..].iter().take_while(|(_, s, _)| *s < *b).map(|(i, _, _)| *i)
                })
                .collect();
            if !with.is_empty() {
                out.insert(*id, with);
            }
        }
    }
    out
}

/// For each cut of a lane's tracks, the cuts at the same place (under half a frame
/// away) on the lane's other tracks, by the side they are of: ((track, at), the ends of
/// pieces there, the starts of pieces there), each (track, at). What a cut trimmed on a
/// collapsed lane takes with it.
#[allow(clippy::type_complexity)]
pub fn same_cuts(tracks: &[Lane], frame: i64) -> Vec<((u64, i64), Vec<(u64, i64)>, Vec<(u64, i64)>)> {
    let mut out = Vec::new();
    let close = |a: i64, b: i64| if frame == 0 { a == b } else { 2 * (a - b).abs() < frame };
    for t in tracks {
        for at in t.cuts() {
            let (mut outs, mut ins) = (Vec::new(), Vec::new());
            for o in tracks.iter().filter(|o| o.id != t.id) {
                for (_, a, b) in &o.items {
                    if close(*b, at) {
                        outs.push((o.id, *b));
                    }
                    if close(*a, at) {
                        ins.push((o.id, *a));
                    }
                }
            }
            if !outs.is_empty() || !ins.is_empty() {
                out.push(((t.id, at), outs, ins));
            }
        }
    }
    out
}

/// The super tracks a cut's tracks make by their kinds: Picture (every picture track),
/// Music (sound tracks named for music: Music, MX, Score) and Dialogue (the other sound
/// tracks); those of two or more. `tracks`: (id, picture, its name and label).
pub fn by_kind(tracks: &[(u64, bool, String)]) -> Vec<(&'static str, Vec<u64>)> {
    let musical = |n: &str| {
        let n = n.to_lowercase();
        ["music", "mx", "score"].iter().any(|w| n.split_whitespace().any(|x| x == *w) || n.starts_with(w))
    };
    let of = |want: &dyn Fn(&(u64, bool, String)) -> bool| -> Vec<u64> { tracks.iter().filter(|t| want(t)).map(|t| t.0).collect() };
    [("Picture", of(&|t| t.1)), ("Dialogue", of(&|t| !t.1 && !musical(&t.2))), ("Music", of(&|t| !t.1 && musical(&t.2)))].into_iter().filter(|(_, ids)| ids.len() >= 2).collect()
}

#[cfg(test)]
mod tests {
    use super::*;

    fn track(id: u64, items: &[(i64, i64)]) -> Lane {
        Lane { id, items: items.iter().enumerate().map(|(n, (a, b))| (id * 100 + n as u64, *a, *b)).collect() }
    }

    fn tracks_of(groups: &[Group]) -> Vec<Vec<u64>> {
        groups.iter().map(|g| g.tracks.clone()).collect()
    }

    #[test]
    fn what_a_sequence_keeps() {
        let (groups, a) = made(&[], &[1, 2, 3], "Dialog").unwrap();
        assert_eq!((groups.clone(), a), (vec![Group { id: 1, name: "Dialog".into(), tracks: vec![1, 2, 3] }], 1));
        let (groups, b) = made(&groups, &[3, 4], "").unwrap();
        assert_eq!((tracks_of(&groups), b), (vec![vec![1, 2], vec![3, 4]], 2));
        // One left with a single track is dissolved.
        assert_eq!(tracks_of(&made(&groups, &[2, 5], "").unwrap().0), vec![vec![3, 4], vec![2, 5]]);
        assert!(made(&groups, &[7], "").is_err());
        // Read back: tracks the sequence has not are left out, and a track is in one only.
        let mut kept: Vec<Value> = groups.iter().map(Group::json).collect();
        kept.push(json!({"id": 9, "tracks": [1, 8]}));
        kept.push(json!("junk"));
        assert_eq!(read(Some(&Value::Array(kept)), &[1, 2, 3]), vec![Group { id: 1, name: "Dialog".into(), tracks: vec![1, 2] }]);
        assert_eq!(read(None, &[1, 2]), vec![]);
        assert_eq!(without(&groups, 1), vec![groups[1].clone()]);
        assert_eq!(renamed(&groups, 2, "Music")[1].name, "Music");
        let names = |ns: &[(u64, &str)]| ns.iter().map(|(k, v)| (*k, v.to_string())).collect::<BTreeMap<_, _>>();
        assert_eq!(groups[0].label(&names(&[(1, "V1"), (2, "A1")])), "Dialog");
        assert_eq!(groups[1].label(&names(&[(3, "A2"), (4, "A3")])), "A2 A3");
        assert_eq!(group_of(&groups, 4).map(|g| g.id), Some(2));
    }

    #[test]
    fn folding_into_lanes() {
        let (groups, _) = made(&[], &[1, 2, 3], "Dialog").unwrap();
        let (groups, _) = made(&groups, &[3, 4], "").unwrap();
        let f = Fold::new(&groups, &BTreeSet::from([1]), &[5, 1, 2, 3, 4]);
        assert_eq!(f.hidden, BTreeSet::from([2]));
        assert_eq!((f.members(1), f.members(2), f.members(3)), (vec![1, 2], vec![1, 2], vec![3]));
        assert_eq!((f.group(2).map(|g| g.id), f.group(3).map(|g| g.id)), (Some(1), None));
        assert_eq!(f.expand(&[2, 5]), vec![1, 2, 5]);
        // A lane's selectors go together, as its top track's goes.
        assert_eq!(f.toggled(&BTreeSet::from([5]), 2, None), BTreeSet::from([1, 2, 5]));
        assert_eq!(f.toggled(&BTreeSet::from([1, 2, 5]), 1, None), BTreeSet::from([5]));
        assert_eq!(f.toggled(&BTreeSet::new(), 3, None), BTreeSet::from([3]));
        assert_eq!(f.toggled(&BTreeSet::from([2]), 2, Some(false)), BTreeSet::from([1, 2]));
        assert_eq!(f.together(&BTreeSet::from([2, 3])), BTreeSet::from([3]));
        assert_eq!(f.together(&BTreeSet::from([1])), BTreeSet::from([1, 2]));
    }

    #[test]
    fn a_lanes_cuts_and_pieces() {
        let v = track(1, &[(0, 100), (100, 300)]);
        let s = track(2, &[(0, 100), (100, 180), (180, 300), (300, 360)]);
        let lane = [v.clone(), s];
        assert_eq!(lane_cuts(&lane, 0), vec![(0, vec![1, 2]), (100, vec![1, 2]), (180, vec![2]), (300, vec![1, 2]), (360, vec![2])]);
        // 180, which the picture plays through; not 360, past the picture's end.
        assert_eq!(partial(&lane, 0), vec![180]);
        // Sound cut within half a frame of its picture is the same cut.
        assert_eq!(lane_cuts(&[v.clone(), track(2, &[(0, 102), (102, 300)])], 6), vec![(0, vec![1, 2]), (100, vec![1, 2]), (300, vec![1, 2])]);
        // The lane is drawn by its top track, and by another where the top has none.
        assert_eq!(segments(&lane, 0), vec![(0, 100, 1, 100), (100, 180, 1, 101), (180, 300, 1, 101), (300, 360, 2, 203)]);
        assert_eq!(piece_at(&lane, 320), Some((2, 203)));
        let all = beside_all(&lane);
        assert_eq!((all[&101].clone(), all[&100].clone(), all[&201].clone(), all.get(&203)), (vec![201, 202], vec![200], vec![101], None));
        let same = same_cuts(&[v, track(2, &[(0, 102), (102, 300)])], 6);
        assert!(same.contains(&((1, 100), vec![(2, 102)], vec![(2, 102)])));
        assert!(same.contains(&((2, 102), vec![(1, 100)], vec![(1, 100)])));
        assert!(same.contains(&((1, 300), vec![(2, 300)], vec![])));
    }

    #[test]
    fn a_trim_past_a_cut_only_some_tracks_have() {
        let v = track(1, &[(0, 100), (100, 300)]);
        let s = track(2, &[(0, 100), (100, 180), (180, 300), (300, 360)]);
        let lane = [v.clone(), s];
        let pts = [(1, 300, Side::Out), (2, 300, Side::Out)];
        // Shortened by less than the shortest piece beside it: an ordinary trim.
        assert_eq!(past_partial(&lane, &pts, -50, 0), None);
        // By more: the sound's piece (120 long) would be used up.
        assert_eq!(past_partial(&lane, &pts, -150, 0), Some(120));
        // Lengthening an end is never that.
        assert_eq!(past_partial(&lane, &pts, 150, 0), None);
        // A start trimmed later past the sound's next cut.
        assert_eq!(past_partial(&lane, &[(1, 100, Side::In), (2, 100, Side::In)], 90, 0), Some(80));
        assert_eq!((room(&v, 300, Side::Out, 0), room(&v, 250, Side::Out, 0)), (Some(200), None));
    }

    #[test]
    fn tracks_by_their_kinds() {
        let t = |id: u64, pic: bool, n: &str| (id, pic, n.to_string());
        let got = by_kind(&[t(1, true, "V1 V1"), t(2, true, "V2 V2"), t(3, false, "A1 A1"), t(4, false, "Dia A2"), t(5, false, "Music A3"), t(6, false, "mx2 A4"), t(7, false, "The Score A5")]);
        assert_eq!(got, vec![("Picture", vec![1, 2]), ("Dialogue", vec![3, 4]), ("Music", vec![5, 6, 7])]);
        assert!(by_kind(&[t(1, true, "V1"), t(3, false, "A1")]).is_empty());
    }
}
