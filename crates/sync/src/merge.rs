//! Taking changes from one version of a cut into another: the merge a Compare page
//! makes, change by change, into its result (a version of side a).
//!
//! Each change is made with the edits an editor would make by hand, literally: an edit
//! b already made is never refused for sync. What a take puts out of sync, or back in,
//! is flagged on the pieces after it (`check_sync`), so taking some changes and not
//! others shows where sync breaks and where it mends. What is on side b only, moved or in
//! another's place is cut out of the result where it is and spliced in from b where b
//! has it (keeping its origin, levels and links), a trimmed piece too (a ripple at both
//! edges, on its own tracks); a slip is a slip; sound, transitions, turning off and finishing are b's
//! properties set on the result's pieces.
//!
//! Changes are found again by key (`compare::Difference::key`) in a fresh comparison
//! before each is made, since every edit moves what follows it. Pieces of one change on
//! several tracks (a shot and its sound) are made together, as one edit: taking one
//! takes the others when it changes timing. The whole take is one undo step.

use std::collections::BTreeMap;

use timeline::compare::{Comparison, Difference, Span};
use timeline::model::label_number;
use timeline::transition::{Spec, TRANSITION, TRANSITION_OUT};
use timeline::{Applied, Change, EditKind, Error, Flicks, Id, Project, Result, SourceEdit, Value};

use crate::{Intent, Options, Outcome, edit};

/// Kept by the engine about an item, never taken from the other side.
const KEPT: [&str; 3] = [timeline::version::ORIGIN, "editbrain.link", "editbrain.out_of_sync"];

/// What a change asks of the result: its place (cut out and spliced in), its edges
/// (trimmed or slipped), or only its properties.
#[derive(Clone, Copy, PartialEq, Eq, Debug)]
enum Class {
    /// A track sitting earlier or later than b has it: filler put in or taken out.
    Filler,
    Place,
    Edges,
    Props,
}

fn class(d: &Difference) -> Class {
    if d.kinds == ["shifted"] {
        return Class::Filler;
    }
    // A trim too: b's piece spliced in for the result's, on its own tracks (a ripple at
    // both edges, as b has it), sturdier than trimming by the difference in source in,
    // which goes wrong once earlier takes have moved things.
    if d.kinds.iter().any(|k| matches!(*k, "moved" | "replaced" | "added" | "removed" | "trimmed")) {
        Class::Place
    } else if d.kinds.iter().any(|k| matches!(*k, "slipped")) {
        Class::Edges
    } else {
        Class::Props
    }
}

fn place(s: &Option<Span>) -> Option<(Id, Flicks, Flicks, Flicks, Flicks)> {
    s.as_ref().map(|s| (s.sequence, s.start, s.end, s.source_in, s.source_out))
}

/// Pieces of one change on several tracks: the same kind of change over the same
/// stretches on both sides.
fn together(d: &Difference, e: &Difference) -> bool {
    class(d) == class(e) && place(&d.a) == place(&e.a) && place(&d.b) == place(&e.b)
}

fn track_id(p: &Project, sequence: Id, label: &str) -> Option<Id> {
    p.sequence(sequence).ok()?.tracks.iter().find(|t| t.label() == label).map(|t| t.id)
}

/// Add `more` to what was done so far: its changes after, its undo before.
fn join(done: &mut Applied, mut more: Applied) {
    done.changes.append(&mut more.changes);
    more.undo.append(&mut done.undo);
    done.undo = more.undo;
}

/// Take the changes `keys` names from side `from` into `into` (each a sequence or reels
/// in order, as CompareSequences has them). Keys not found (already the same) are passed
/// over.
pub fn take(p: &mut Project, into: &[Id], from: &[Id], keys: &[String], opts: &Options) -> Result<(Outcome, Applied)> {
    let mut done = Applied::default();
    let mut out = Outcome::default();
    // Literal: an edit b already made, never refused for sync; what it puts out of sync
    // (or back in) is flagged after, so a page can show which takes break sync and which
    // mend it.
    let literal = Options { rules: false, on_conflict: None, trim_hides_markers: opts.trim_hides_markers };
    let opts = &literal;
    let made = (|| -> Result<()> {
        let mut pending: Vec<String> = Vec::new();
        for k in keys {
            if !pending.contains(k) {
                pending.push(k.clone());
            }
        }
        loop {
            let c = p.compare(into, from)?;
            let Some(first) = pending.iter().find_map(|k| c.changes.iter().find(|d| &d.key == k)) else { break };
            // A change in time (a place or an edge) brings its pieces on other tracks along,
            // asked for or not, as cutting by hand keeps a shot's sound with it.
            let group: Vec<Difference> = c.changes.iter().filter(|d| together(first, d) && (class(d) != Class::Props || pending.contains(&d.key))).cloned().collect();
            pending.retain(|k| !group.iter().any(|d| &d.key == k));
            let (o, applied) = take_one(p, &group, into, from, opts)?;
            out.warnings.extend(o.warnings);
            join(&mut done, applied);
        }
        for &seq in into {
            let (w, applied) = crate::check_sync(p, seq)?;
            out.warnings.extend(w);
            join(&mut done, applied);
        }
        Ok(())
    })();
    match made {
        Ok(()) => Ok((out, done)),
        Err(e) => {
            p.apply_changes(&done.undo).expect("undo of edits just made applies");
            Err(e)
        }
    }
}

fn run(p: &mut Project, intent: Intent, opts: &Options, done: &mut Applied, out: &mut Outcome) -> Result<()> {
    let (o, applied) = edit(p, intent, opts)?;
    out.warnings.extend(o.warnings);
    join(done, applied);
    Ok(())
}

/// One change, on all its tracks.
fn take_one(p: &mut Project, group: &[Difference], into: &[Id], from: &[Id], opts: &Options) -> Result<(Outcome, Applied)> {
    let mut done = Applied::default();
    let mut out = Outcome::default();
    let made = (|| -> Result<()> {
        let d = &group[0];
        let a_tracks = |p: &Project| -> Vec<Id> { group.iter().filter_map(|g| g.a.as_ref()).filter_map(|s| track_id(p, s.sequence, &s.track)).collect() };
        match class(d) {
            Class::Place => {
                if let Some(a) = &d.a {
                    run(p, Intent::Cut { tracks: a_tracks(p), from: a.start, to: a.end, sound: None }, opts, &mut done, &mut out)?;
                }
                if let Some(b) = &d.b {
                    // Where b has it, read again: the cut moved what follows.
                    let c = p.compare(into, from)?;
                    let reel = from.iter().position(|&s| s == b.sequence).ok_or_else(|| Error::Invalid(format!("sequence {} is not on the side taken from", b.sequence)))?;
                    let target = *into.get(reel).ok_or_else(|| Error::Refused(format!("there is no reel {} to take it into", reel + 1)))?;
                    let at = where_in(p, &c, b, target);
                    let mut patch = BTreeMap::new();
                    let labels: Vec<String> = group.iter().filter_map(|g| g.b.as_ref()).map(|s| s.track.clone()).collect();
                    for label in &labels {
                        let id = match track_id(p, target, label) {
                            Some(id) => id,
                            None => {
                                let (kind, n) = label_number(label).ok_or_else(|| Error::Invalid(format!("no track {label}")))?;
                                let (id, applied) = p.add_track_numbered(target, kind, label, n, false)?;
                                join(&mut done, applied);
                                id
                            }
                        };
                        patch.insert(label.clone(), id);
                    }
                    let splice = SourceEdit {
                        kind: EditKind::Insert,
                        sequence: target,
                        media: String::new(),
                        clip: None,
                        tracks: labels,
                        source_in: b.start,
                        dur: b.end - b.start,
                        at,
                        patch,
                        precision: None,
                        props: Default::default(),
                        sound_props: Default::default(),
                        unpatched: None,
                        picture_grid: None,
                        from_sequence: Some(b.sequence),
                    };
                    run(p, Intent::Source(splice), opts, &mut done, &mut out)?;
                }
            }
            Class::Edges => {
                // A slip, exactly: it moves no cut, and a part of a sample is still a change.
                let (a, b) = (d.a.as_ref().expect("an edge change has both sides"), d.b.as_ref().expect("an edge change has both sides"));
                let items = group.iter().filter_map(|g| g.a.as_ref()).flat_map(|s| s.items.clone()).collect();
                run(p, Intent::SlipContent { items, by: b.source_in - a.source_in }, opts, &mut done, &mut out)?;
                for g in group {
                    join(&mut done, take_props(p, g)?);
                }
            }
            Class::Filler => {
                // Before the piece, on its own track: a hole put in, or taken out of the
                // gap, as long as b's differs.
                let by = d.detail.get("by").and_then(|v| v.as_i64()).unwrap_or(0);
                for g in group {
                    let Some(a) = &g.a else { continue };
                    let Some(track) = track_id(p, a.sequence, &a.track) else { continue };
                    if by > 0 {
                        join(&mut done, p.insert_filler(track, a.start, by)?);
                    } else if by < 0 {
                        run(p, Intent::Cut { tracks: vec![track], from: a.start + by, to: a.start, sound: None }, opts, &mut done, &mut out)?;
                    }
                }
            }
            Class::Props => {
                for g in group {
                    join(&mut done, take_props(p, g)?);
                }
            }
        }
        Ok(())
    })();
    match made {
        Ok(()) => Ok((out, done)),
        Err(e) => {
            p.apply_changes(&done.undo).expect("undo of edits just made applies");
            Err(e)
        }
    }
}

/// Where b's piece goes in `target`: as far after the piece in place before it as it is
/// in b; at its own time if nothing in place is before it.
fn where_in(p: &Project, c: &Comparison, b: &Span, target: Id) -> Flicks {
    let Some(track) = p.sequence(b.sequence).ok().and_then(|s| s.tracks.iter().find(|t| t.label() == b.track)) else { return b.start };
    let in_place = |id: Id| -> Option<Id> {
        c.pairs.iter().find(|m| m.b.contains(&id) && m.change.is_none_or(|n| !c.changes[n].kinds.contains(&"moved"))).and_then(|m| m.a.last().copied())
    };
    for it in track.items.iter().rev().filter(|i| i.end() <= b.start) {
        if let Some(a) = in_place(it.id)
            && let Ok((t, item)) = p.item(a)
            && p.sequence(target).is_ok_and(|s| s.tracks.iter().any(|x| x.id == t.id))
        {
            return item.end() + (b.start - it.end());
        }
    }
    b.start
}

/// b's properties on the result's pieces: everything but what the engine keeps; a
/// transition in from the piece before it on its track.
fn take_props(p: &mut Project, d: &Difference) -> Result<Applied> {
    let (Some(a), Some(b)) = (&d.a, &d.b) else { return Ok(Applied::default()) };
    let first = p.item(b.items[0])?.1.props.clone();
    let last = p.item(*b.items.last().expect("a span has items"))?.1.props.clone();
    let mut changes = Vec::new();
    for (n, &id) in a.items.iter().enumerate() {
        let (track, item) = p.item(id)?;
        let mut want = first.clone();
        want.remove(TRANSITION_OUT);
        if n > 0 {
            want.remove(TRANSITION);
        }
        if n + 1 == a.items.len() {
            match last.get(TRANSITION_OUT) {
                Some(v) => want.insert(TRANSITION_OUT.into(), v.clone()),
                None => want.remove(TRANSITION_OUT),
            };
        }
        if let Some(spec) = want.get(TRANSITION).and_then(Spec::from_value) {
            let before = track.items.iter().find(|i| i.end() == item.start).map_or(0, |i| i.id);
            want.insert(TRANSITION.into(), Spec { from: before, ..spec }.to_value());
        }
        let keys: std::collections::BTreeSet<String> = item.props.keys().chain(want.keys()).filter(|k| !KEPT.contains(&k.as_str())).cloned().collect();
        for k in keys {
            let value: Option<Value> = want.get(&k).cloned();
            if item.props.get(&k) != value.as_ref() {
                changes.push(Change::SetProp { target: id, key: k, value });
            }
        }
    }
    p.apply_changes(&changes)
}
