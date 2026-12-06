//! The editing rules that keep sync, enforced by the engine for every client: an
//! intended edit (insert, overwrite, lift, cut, or an edit from a source) becomes the
//! literal edits that keep each track's kind of sync, all as one undo step. A rule that
//! cannot keep sync refuses the edit and nothing changes.
//!
//! The timeline's own edits stay literal; these rules are a layer over them, on by
//! default and switched off by an interface whose editing clashes with them (the
//! engine's `sync_rules` setting, a sequence's `editbrain.sync_rules`, or one edit's
//! `literal`).
//!
//! Sync locks (Avid's), on for every track unless its `editbrain.sync_lock` is false
//! (the sequence's sets the default). Overwrite and lift change no length and touch only
//! their own tracks. An insert adds filler to every other locked track at the same
//! point; a cut takes the same length out of every other locked track.
//!
//! Sync points: an `editbrain.sync_point` annotation on a track whose `against` names
//! another one on a reference track ties the two points together. After an edit that
//! moves them apart, the track is put back in line at its nearest gap before its point,
//! giving up filler there or taking filler at the nearest clip boundary, so none of its
//! media is split or cut. A track with a sync point is kept by it, not by its lock.
//!
//! When sync cannot be kept without touching media, the edit's `on_conflict` (else the
//! sequence's `editbrain.sync_conflict`) says what happens: "refuse" (the default),
//! "cut_through" the media anyway, or "skip" the track, leaving it out of step and
//! saying so.
//!
//! After every edit that moves anything, pieces whose picture and sound no longer line
//! up are warned about and flagged with `editbrain.out_of_sync` (in flicks), and the
//! flag goes once they are back in sync (`timeline::insync`): linked pieces (placed
//! together by one source edit, sharing `editbrain.link`) against each other, others as
//! Avid does, picture against sound of the same source overlapping it. `check_sync`
//! does the whole sequence, for edits made literally (a Compare take).
//!
//! Trims keep sync the same way. A ripple trim (one side of an edit point) changes the
//! length of its tracks as an insert or cut would, so every other locked track gets or
//! gives up filler at the edit point, refused where it has media there; the sides
//! trimmed together must all change their tracks' length alike. A roll, an overwrite
//! trim, a slip and a slide change no length; like every trim they flag linked pieces
//! they put out of sync. Made as far as it goes, a trim, slip or slide refused whole
//! is made as far toward its `by` as it can be, in whole frames.
//!
//! Moves keep sync by mode. A safe move goes only into filler and changes no length;
//! an overwrite move lifts its items and replaces what is where they land, changing no
//! length; an insert move takes its stretch out and opens room where it lands, so the
//! other locked tracks give up and get filler as with a cut and an insert. Each flags
//! linked pieces it puts out of sync.
//!
//! Markers and the relative sync pair (the timeline's `marker`): a sequence's own
//! markers keep sync like one more locked track, going on with an insert, back with a
//! cut, removed with a stretch cut out from under them, and along with a stretch an
//! insert move takes elsewhere. A Worker's tracks are kept by their Boss alone: after
//! every edit they slide whole (into the time before the sequence's start, or past its
//! end, if that is where the Boss puts them) to keep the Worker its distance from the
//! Boss; no lock touches them and an edit on them is refused. When the Boss's item has
//! gone the pair breaks, said in the warnings.
//!
//! Cuts and lifts can join sound to the sample: sound tracks are cut at `sound.0` by
//! the picture's length, so everything after stays in step, and the piece after the
//! join is slipped (by under half a frame) so its sound starts at `sound.1`.

pub mod merge;

use std::collections::{BTreeMap, BTreeSet};

use serde::Serialize;
use timeline::time::FLICKS_PER_SAMPLE;
use timeline::marker::MARKER;
use timeline::{Annotation, Applied, Change, Error, Flicks, Id, Place, Project, Result, Side, SourceEdit, SourceResult, TrackKind, Value};

pub const LINK: &str = "editbrain.link";
pub const OUT_OF_SYNC: &str = "editbrain.out_of_sync";
pub const LOCK: &str = "editbrain.sync_lock";
pub const CONFLICT: &str = "editbrain.sync_conflict";
pub const POINT: &str = "editbrain.sync_point";
/// A sequence's own switch for these rules (true or false), over the engine's setting.
pub const RULES: &str = "editbrain.sync_rules";

/// What to do when sync cannot be kept without touching media.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Conflict {
    Refuse,
    CutThrough,
    Skip,
}

impl Conflict {
    pub fn parse(s: &str) -> Result<Conflict> {
        match s {
            "refuse" => Ok(Conflict::Refuse),
            "cut_through" => Ok(Conflict::CutThrough),
            "skip" => Ok(Conflict::Skip),
            _ => Err(Error::Invalid(format!("sync conflict choice {s:?} is not one of refuse, cut_through, skip"))),
        }
    }
}

/// How a move treats what is where its items land.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum MoveMode {
    /// Only into filler: as far toward the move asked for as it goes without touching
    /// anything (on their own tracks, stopping at the first thing in the way).
    Safe,
    /// Take the items' stretch out, closing up, and open room for it where it lands
    /// (Avid's extract and splice).
    Insert,
    /// Take the items out, leaving filler, and replace what is where they land (lift
    /// and overwrite).
    Overwrite,
}

/// An edit as asked for.
#[derive(Clone)]
pub enum Intent {
    Insert { track: Id, at: Flicks, what: Place },
    Overwrite { track: Id, at: Flicks, what: Place },
    /// Remove [from, to) from each track and leave a hole; sound tracks remove exactly
    /// `sound` if given.
    Lift { tracks: Vec<Id>, from: Flicks, to: Flicks, sound: Option<(Flicks, Flicks)> },
    /// Remove [from, to) from each track and close up; sound tracks join `sound.0` to
    /// `sound.1` to the sample if given.
    Cut { tracks: Vec<Id>, from: Flicks, to: Flicks, sound: Option<(Flicks, Flicks)> },
    Source(SourceEdit),
    /// Move each edit point's side (track, point, side) by `by`; with `overwrite`,
    /// changing only the item on that side (an overwrite trim), not what follows. With
    /// `asymmetric` (the side `by` is told for, Out or In), points on the other side
    /// move the opposite way, so every track changes length alike (Avid's asymmetric
    /// trim); rolls move by `by`.
    Trim { points: Vec<(Id, Flicks, Side)>, by: Flicks, overwrite: bool, asymmetric: Option<Side> },
    /// Show `by` later of the source in each item, where it is.
    SlipContent { items: Vec<Id>, by: Flicks },
    /// Move each item by `by` between its neighbors.
    Slide { items: Vec<Id>, by: Flicks },
    /// Move the items by `by`, each from its track to the one `to_tracks` names for it
    /// (its own if none); with `copy`, copies of them go there and they stay (new ids,
    /// linked among themselves as the originals are).
    Move { items: Vec<Id>, by: Flicks, to_tracks: BTreeMap<Id, Id>, mode: MoveMode, copy: bool },
}

/// How to make it.
#[derive(Clone, Debug, Default)]
pub struct Options {
    /// Keep sync by the rules; false makes the edit literal.
    pub rules: bool,
    pub on_conflict: Option<Conflict>,
    /// A trim that takes a clip marker out of an item removes it from that use of the
    /// clip (the marker's `hidden` list), not just out of sight; other uses keep it.
    pub trim_hides_markers: bool,
}

/// What an edit did.
#[derive(Clone, Debug, Default, Serialize)]
pub struct Outcome {
    /// The new item (insert, overwrite), else 0.
    pub created: Id,
    /// A source edit's placements.
    pub source: Option<SourceResult>,
    /// Tracks left out of step, pieces out of sync.
    pub warnings: Vec<String>,
    /// How far a move moved its items (a safe move can go less far than asked), or a
    /// trim, slip or slide made as far as it goes went.
    pub moved: Option<Flicks>,
    /// Why a trim, slip or slide made as far as it goes stopped short.
    pub stopped: Option<String>,
}

impl Intent {
    /// How far a trim, slip or slide goes.
    fn by(&self) -> Option<Flicks> {
        match self {
            Intent::Trim { by, .. } | Intent::SlipContent { by, .. } | Intent::Slide { by, .. } => Some(*by),
            _ => None,
        }
    }

    fn with_by(&self, n: Flicks) -> Intent {
        let mut i = self.clone();
        if let Intent::Trim { by, .. } | Intent::SlipContent { by, .. } | Intent::Slide { by, .. } = &mut i {
            *by = n;
        }
        i
    }
}

/// A trim, slip or slide made as far toward its `by` as it goes, in whole `step`s:
/// where all of it is refused (at the end of media, trimming an item to nothing, a
/// sync lock with media in the way), the most of it that is not, found by trying.
/// `make` makes the edit, or refuses it changing nothing. Refused only if not one step
/// is made.
pub fn as_far_as_it_goes(
    p: &mut Project,
    intent: Intent,
    step: Flicks,
    mut make: impl FnMut(&mut Project, Intent) -> Result<(Outcome, Applied)>,
) -> Result<(Outcome, Applied)> {
    let Some(by) = intent.by() else { return make(p, intent) };
    let why = match make(p, intent.clone()) {
        Ok((mut out, a)) => {
            out.moved = Some(by);
            return Ok((out, a));
        }
        Err(e) => e,
    };
    let (sign, steps) = (by.signum(), by.abs() / step.max(1));
    // Steps known to go (lo) and not to (hi).
    let (mut lo, mut hi) = (0, if steps * step == by.abs() { steps } else { steps + 1 });
    while hi - lo > 1 {
        let mid = (lo + hi) / 2;
        match make(p, intent.with_by(sign * mid * step)) {
            Ok((_, a)) => {
                p.apply_changes(&a.undo).expect("undo of an edit just made applies");
                lo = mid;
            }
            Err(_) => hi = mid,
        }
    }
    if lo == 0 {
        return Err(why);
    }
    let (mut out, a) = make(p, intent.with_by(sign * lo * step))?;
    out.moved = Some(sign * lo * step);
    out.stopped = Some(match why {
        Error::Refused(m) | Error::Invalid(m) => m,
        e => e.to_string(),
    });
    Ok((out, a))
}

/// The sequence an edit is in.
pub fn sequence_of(p: &Project, intent: &Intent) -> Result<Id> {
    match intent {
        Intent::Insert { track, .. } | Intent::Overwrite { track, .. } => p.track_sequence(*track),
        Intent::Lift { tracks, .. } | Intent::Cut { tracks, .. } => {
            let first = *tracks.first().ok_or_else(|| Error::Invalid("no tracks to edit".into()))?;
            let seq = p.track_sequence(first)?;
            for &t in tracks {
                if p.track_sequence(t)? != seq {
                    return Err(Error::Invalid(format!("track {t} is not in the same sequence as track {first}")));
                }
            }
            Ok(seq)
        }
        Intent::Source(e) => Ok(e.sequence),
        Intent::Trim { points, .. } => same_sequence(p, points.iter().map(|x| x.0)),
        Intent::SlipContent { items, .. } | Intent::Slide { items, .. } => {
            let tracks: Vec<Id> = items.iter().map(|&i| p.item(i).map(|(t, _)| t.id)).collect::<Result<_>>()?;
            same_sequence(p, tracks.into_iter())
        }
        Intent::Move { items, to_tracks, .. } => {
            let tracks: Vec<Id> = items.iter().map(|&i| p.item(i).map(|(t, _)| t.id)).collect::<Result<_>>()?;
            same_sequence(p, tracks.into_iter().chain(to_tracks.values().copied()))
        }
    }
}

/// Before a trim: the clip items near its points, as (item id, origin, clip kept on,
/// the clip time range it plays there).
fn trimmed_uses(p: &Project, intent: &Intent) -> Vec<(Id, i64, Id, Flicks, Flicks)> {
    let (Intent::Trim { by, .. } | Intent::Slide { by, .. } | Intent::SlipContent { by, .. }) = intent else { return Vec::new() };
    let mut out = Vec::new();
    let mut seen = BTreeSet::new();
    let mut take = |i: &timeline::Item| {
        if let timeline::Source::Clip { clip, .. } = &i.source
            && let Ok((root, off)) = p.root_clip(*clip)
            && seen.insert(i.id)
        {
            // The clip it shows, at its speed (docs/speed-spec.md).
            let (lo, hi) = i.source_span(1);
            out.push((i.id, timeline::version::origin(i) as i64, root, off + lo, off + hi));
        }
    };
    match intent {
        Intent::Trim { points, .. } => {
            for &(track, at, _) in points {
                let Ok(t) = p.track(track) else { continue };
                for i in t.items_in(at - by.abs() - 1, at + by.abs() + 1) {
                    take(i);
                }
            }
        }
        Intent::Slide { items, .. } | Intent::SlipContent { items, .. } => {
            for &id in items {
                let Ok((t, it)) = p.item(id) else { continue };
                for i in t.items_in(it.start - by.abs() - 1, it.end() + by.abs() + 1) {
                    take(i);
                }
            }
        }
        _ => {}
    }
    out
}

/// The tracks an edit changes (a source edit's: those it places on, known once made).
fn touched(p: &Project, intent: &Intent) -> Result<Vec<Id>> {
    let of_items = |items: &[Id]| items.iter().map(|&i| p.item(i).map(|(t, _)| t.id)).collect::<Result<Vec<Id>>>();
    Ok(match intent {
        Intent::Insert { track, .. } | Intent::Overwrite { track, .. } => vec![*track],
        Intent::Lift { tracks, .. } | Intent::Cut { tracks, .. } => tracks.clone(),
        Intent::Source(_) => Vec::new(),
        Intent::Trim { points, .. } => points.iter().map(|x| x.0).collect(),
        Intent::SlipContent { items, .. } | Intent::Slide { items, .. } => of_items(items)?,
        Intent::Move { items, to_tracks, .. } => of_items(items)?.into_iter().chain(to_tracks.values().copied()).collect(),
    })
}

/// An edit across several tracks (a lift, a cut, a trim) leaves a Worker's tracks out:
/// they slide instead. Left with none, it is refused as an edit on them.
fn without_workers(p: &Project, sequence: Id, mut intent: Intent) -> Result<Intent> {
    let Some(w) = p.worker_of(sequence) else { return Ok(intent) };
    let workers = Project::worker_tracks(w);
    let first = match &mut intent {
        Intent::Lift { tracks, .. } | Intent::Cut { tracks, .. } => {
            let first = tracks.first().copied();
            tracks.retain(|t| !workers.contains(t));
            first.filter(|_| tracks.is_empty())
        }
        Intent::Trim { points, .. } => {
            let first = points.first().map(|x| x.0);
            points.retain(|x| !workers.contains(&x.0));
            first.filter(|_| points.is_empty())
        }
        _ => None,
    };
    match first {
        Some(t) => workers_untouched(p, sequence, &[t]).map(|()| intent),
        None => Ok(intent),
    }
}

/// Refused when any of `tracks` is a Worker's: they only slide, kept by their Boss.
fn workers_untouched(p: &Project, sequence: Id, tracks: &[Id]) -> Result<()> {
    let Some(w) = p.worker_of(sequence) else { return Ok(()) };
    let workers = Project::worker_tracks(w);
    match tracks.iter().find(|t| workers.contains(t)) {
        Some(&t) => {
            let name = p.track(t).map(|x| x.name.clone()).unwrap_or_default();
            Err(Error::Refused(format!(
                "{name} is a Worker track, locked to its Boss: it only slides as the picture is cut, and is never cut itself. Instead: break the relative sync pair to edit {name}"
            )))
        }
        None => Ok(()),
    }
}

fn same_sequence(p: &Project, mut tracks: impl Iterator<Item = Id>) -> Result<Id> {
    let first = tracks.next().ok_or_else(|| Error::Invalid("nothing to trim".into()))?;
    let seq = p.track_sequence(first)?;
    for t in tracks {
        if p.track_sequence(t)? != seq {
            return Err(Error::Invalid(format!("track {t} is not in the same sequence as track {first}")));
        }
    }
    Ok(seq)
}

/// Whether the rules apply to a sequence, given the engine's setting.
pub fn rules_on(p: &Project, sequence: Id, setting: bool) -> bool {
    match p.sequence(sequence).ok().and_then(|s| s.props.get(RULES)) {
        Some(Value::Bool(b)) => *b,
        _ => setting,
    }
}

/// Make an edit, keeping sync by the rules when asked: all of it, or nothing.
pub fn edit(p: &mut Project, intent: Intent, opts: &Options) -> Result<(Outcome, Applied)> {
    let sequence = sequence_of(p, &intent)?;
    let trimming = matches!(intent, Intent::Trim { .. });
    let intent = if opts.rules { without_workers(p, sequence, intent)? } else { intent };
    if opts.rules {
        workers_untouched(p, sequence, &touched(p, &intent)?)?;
    }
    let before = if opts.trim_hides_markers { trimmed_uses(p, &intent) } else { Vec::new() };
    let mut run = Run { p, sequence, done: Applied::default(), shifts: Vec::new(), warnings: Vec::new(), on_conflict: opts.on_conflict, trimming };
    let made = run.go(intent, opts.rules).and_then(|out| {
        if opts.rules {
            run.keep_pair()?;
        }
        if !before.is_empty() {
            run.hide_trimmed(&before)?;
        }
        Ok(out)
    });
    match made {
        Ok(mut out) => {
            out.warnings = std::mem::take(&mut run.warnings);
            Ok((out, run.done))
        }
        Err(e) => {
            let undo = std::mem::take(&mut run.done.undo);
            run.p.apply_changes(&undo).expect("undo of an edit just made applies");
            Err(e)
        }
    }
}

/// One edit in progress: everything it has changed so far, so a refusal can take it
/// all back.
struct Run<'a> {
    p: &'a mut Project,
    sequence: Id,
    done: Applied,
    /// Every shift the edit and the rules made: (track, from, delta).
    shifts: Vec<(Id, Flicks, Flicks)>,
    warnings: Vec<String>,
    on_conflict: Option<Conflict>,
    /// A trim, which refusals word as one.
    trimming: bool,
}

/// How far frames apart something is, as Python's `{:+g}` writes it.
fn frames(n: Flicks, frame: Flicks) -> String {
    let x = n as f64 / frame as f64;
    if x.fract() == 0.0 { format!("{:+}", x as i64) } else { format!("{:+}", (x * 1e4).round() / 1e4) }
}

fn refusal(what: String, track: &str, instead: &str) -> Error {
    Error::Refused(format!("{what} would break sync on {track}. Instead: {instead}."))
}

impl Run<'_> {
    fn step(&mut self, a: Applied) {
        self.done.changes.extend(a.changes);
        let mut undo = a.undo;
        undo.append(&mut self.done.undo);
        self.done.undo = undo;
    }

    fn frame(&self) -> Result<Flicks> {
        Ok(self.p.sequence(self.sequence)?.frame())
    }

    fn is_sound(&self, track: Id) -> bool {
        self.p.track(track).is_ok_and(|t| t.kind == TrackKind::Audio)
    }

    fn conflict(&self) -> Result<Conflict> {
        if let Some(c) = self.on_conflict {
            return Ok(c);
        }
        match self.p.sequence(self.sequence)?.props.get(CONFLICT) {
            Some(Value::Text(t)) => Conflict::parse(t),
            Some(v) => Err(Error::Invalid(format!("the sequence's {CONFLICT} is {v:?}, not refuse, cut_through or skip"))),
            None => Ok(Conflict::Refuse),
        }
    }

    fn locked(&self, track: Id) -> bool {
        let own = self.p.track(track).ok().and_then(|t| t.props.get(LOCK));
        let seq = self.p.sequence(self.sequence).ok().and_then(|s| s.props.get(LOCK));
        !matches!(own.or(seq), Some(Value::Bool(false)))
    }

    /// (point, reference) annotations of the sequence's sync points: (track, start) of each.
    fn sync_points(&self) -> Vec<((Id, Flicks), (Id, Flicks))> {
        let Ok(seq) = self.p.sequence(self.sequence) else { return Vec::new() };
        let tracks: BTreeSet<Id> = seq.tracks.iter().map(|t| t.id).collect();
        let points: BTreeMap<Id, &timeline::Annotation> = self.p.annotations.values().filter(|a| a.kind == POINT && tracks.contains(&a.target)).map(|a| (a.id, a)).collect();
        points
            .values()
            .filter_map(|a| match a.props.get("against") {
                Some(Value::Int(r)) => points.get(&(*r as Id)).map(|r| ((a.target, a.start), (r.target, r.start))),
                _ => None,
            })
            .collect()
    }

    fn go(&mut self, intent: Intent, rules: bool) -> Result<Outcome> {
        let mut out = Outcome::default();
        // (tracks the edit touches, where it changes their length, by how much)
        let (tracks, point, delta) = match intent {
            Intent::Insert { track, at, what } => {
                let dur = what.dur;
                let (id, a) = self.p.insert(track, at, what)?;
                self.step(a);
                out.created = id;
                (vec![track], at, dur)
            }
            Intent::Overwrite { track, at, what } => {
                let (id, a) = self.p.overwrite(track, at, what)?;
                self.step(a);
                out.created = id;
                (vec![track], at, 0)
            }
            Intent::Lift { tracks, from, to, sound } => {
                for &t in &tracks {
                    let (a, b) = match sound {
                        Some(s) if self.is_sound(t) => s,
                        _ => (from, to),
                    };
                    let done = self.p.lift(t, a, b)?;
                    self.step(done);
                }
                (tracks, from, 0)
            }
            Intent::Cut { tracks, from, to, sound } => {
                for &t in &tracks {
                    match sound {
                        Some(s) if self.is_sound(t) => self.join(t, s, to - from)?,
                        _ => {
                            let done = self.p.cut(t, from, to)?;
                            self.step(done);
                        }
                    }
                }
                (tracks, from, from - to)
            }
            Intent::Source(e) => {
                let (at, dur, insert) = (e.at, e.dur, e.kind == timeline::EditKind::Insert);
                let (r, a) = self.p.edit_source(&e)?;
                self.step(a);
                let tracks: Vec<Id> = r.placed.iter().map(|p| p.track).collect();
                if rules {
                    workers_untouched(self.p, self.sequence, &tracks)?;
                }
                out.created = r.placed.first().map(|p| p.item).unwrap_or(0);
                out.source = Some(r);
                (tracks, at, if insert { dur } else { 0 })
            }
            Intent::Trim { points, by, overwrite, asymmetric } => return self.trim(points, by, overwrite, asymmetric, rules).map(|()| out),
            Intent::SlipContent { items, by } => {
                let range = self.items_range(&items, 0)?;
                for &i in &items {
                    let done = self.p.slip_content(i, by)?;
                    self.step(done);
                }
                return self.check_local(rules, range).map(|()| out);
            }
            Intent::Slide { items, by } => {
                let range = self.items_range(&items, by.abs())?;
                // Those in a row on a track slide as one (each by itself would give to and
                // take from the next); each run first in the direction it moves, so none
                // slides into another.
                let mut order: Vec<(Id, Flicks, Flicks, Id)> = items.iter().map(|&i| self.p.item(i).map(|(t, x)| (t.id, x.start, x.end(), i))).collect::<Result<_>>()?;
                order.sort();
                let mut runs: Vec<(Id, Flicks, Vec<Id>)> = Vec::new();
                for (track, start, end, i) in order {
                    match runs.last_mut() {
                        Some((t, e, ids)) if *t == track && *e == start => {
                            *e = end;
                            ids.push(i);
                        }
                        _ => runs.push((track, end, vec![i])),
                    }
                }
                if by > 0 {
                    runs.reverse();
                }
                for (_, _, ids) in runs {
                    let done = self.p.slide_run(&ids, by)?;
                    self.step(done);
                }
                return self.check_local(rules, range).map(|()| out);
            }
            Intent::Move { items, by, to_tracks, mode, copy } => {
                out.moved = Some(self.move_items(items, by, &to_tracks, mode, copy, rules)?);
                return Ok(out);
            }
        };
        if !rules || delta == 0 {
            return Ok(out);
        }
        self.sync_locks(&tracks, point, delta)?;
        self.relative_sync()?;
        if let Some((lo, hi)) = self.check_range(&tracks, point, delta)? {
            let w = self.check_links(lo, hi)?;
            self.warnings.extend(w);
        }
        Ok(out)
    }

    /// Trim each point's side by `by` (with `asymmetric`, the other side's by `-by`). The
    /// sides change their tracks' length alike (or the trim is refused; a roll among them
    /// is let be), and every other
    /// locked track gets or gives up that much filler at the earliest point.
    fn trim(&mut self, points: Vec<(Id, Flicks, Side)>, by: Flicks, overwrite: bool, asymmetric: Option<Side>, rules: bool) -> Result<()> {
        let n = by.abs();
        let by_of = |side: Side| match (asymmetric, side) {
            (Some(Side::Out), Side::In) | (Some(Side::In), Side::Out) => -by,
            _ => by,
        };
        let changes: BTreeSet<Flicks> = points.iter().map(|p| if overwrite { 0 } else { p.2.length_change(by_of(p.2)) }).collect();
        // A roll beside one-sided trims is allowed, as Avid allows it: the rolled track
        // keeps its length and goes out of step with the others from the cut on, which
        // its items then say (trim as close to Avid's as it can be).
        let with_rolls = changes.len() == 2 && changes.contains(&0) && points.iter().any(|p| p.2 == Side::Both);
        if rules && changes.len() > 1 && !with_rolls {
            return Err(Error::Refused(
                "the sides trimmed change their tracks' length by different amounts, which would put them out of step with each other. Instead: trim them apart, or make the trim literal".into(),
            ));
        }
        let delta = changes.into_iter().find(|c| *c != 0).unwrap_or(0);
        for &(t, at, side) in &points {
            let by = by_of(side);
            let done = if overwrite { self.p.trim_over(t, at, side, by)? } else { self.p.trim(t, at, side, by)? };
            self.step(done);
        }
        let lo = points.iter().map(|p| p.1).min().unwrap_or(0);
        let hi = points.iter().map(|p| p.1).max().unwrap_or(0);
        if delta == 0 {
            return self.check_local(rules, (lo - n, hi + n));
        }
        if !rules {
            return Ok(());
        }
        let tracks: Vec<Id> = points.iter().map(|p| p.0).collect();
        // Filler goes in at the point, or comes out of the stretch the trim took away.
        let a = points.iter().map(|p| if delta < 0 && p.2 == Side::Out { p.1 - n } else { p.1 }).min().unwrap_or(lo);
        self.sync_locks(&tracks, a, delta)?;
        self.relative_sync()?;
        if let Some((lo, hi)) = self.check_range(&tracks, a, delta)? {
            let w = self.check_links(lo, hi)?;
            self.warnings.extend(w);
        }
        Ok(())
    }

    /// Move items by `by`, each to its track in `to_tracks` (else its own), as `mode`
    /// says; how far they went.
    fn move_items(&mut self, items: Vec<Id>, by: Flicks, to_tracks: &BTreeMap<Id, Id>, mode: MoveMode, copy: bool, rules: bool) -> Result<Flicks> {
        let ids: BTreeSet<Id> = items.into_iter().collect();
        if ids.is_empty() {
            return Err(Error::Invalid("nothing to move".into()));
        }
        // (from track, to track, the item as it is)
        let mut moved: Vec<(Id, Id, timeline::Item)> = Vec::new();
        for &i in &ids {
            let (t, item) = self.p.item(i)?;
            let to = to_tracks.get(&t.id).copied().unwrap_or(t.id);
            let kind = self.p.track(to)?.kind;
            if kind != t.kind {
                return Err(Error::Invalid(format!("item {i} is on a {:?} track and cannot go to {}, a {kind:?} track", t.kind, self.p.track(to)?.name)));
            }
            moved.push((t.id, to, item.clone()));
        }
        let lo = moved.iter().map(|m| m.2.start).min().unwrap_or(0);
        let hi = moved.iter().map(|m| m.2.end()).max().unwrap_or(0);
        let none = BTreeSet::new();
        let by = match mode {
            // A copy's originals stay, in the way like anything else.
            MoveMode::Safe => self.safe_by(&moved, if copy { &none } else { &ids }, by)?,
            _ if lo + by < 0 => return Err(Error::Invalid(format!("moving by {by} would put item {} before the start", moved[0].2.id))),
            _ => by,
        };
        if by == 0 && moved.iter().all(|m| m.0 == m.1) && !copy {
            return Ok(0);
        }
        if copy {
            moved = self.copies(moved);
        } else {
            let out: Vec<Change> = moved.iter().map(|(t, _, item)| Change::RemoveItem { track: *t, item: item.clone() }).collect();
            let done = self.p.apply_changes(&out)?;
            self.step(done);
        }
        let (from, to): (BTreeSet<Id>, BTreeSet<Id>) = (moved.iter().map(|m| m.0).collect(), moved.iter().map(|m| m.1).collect());
        let (at, n) = (lo + by, hi - lo);
        match mode {
            MoveMode::Safe => {}
            MoveMode::Overwrite => {
                for (_, t, item) in &moved {
                    let done = self.p.lift(*t, item.start + by, item.end() + by)?;
                    self.step(done);
                }
            }
            MoveMode::Insert => {
                // The sequence's markers over the stretch go with it (a copy leaves them).
                let carried: Vec<Annotation> = if copy {
                    Vec::new()
                } else {
                    self.p.annotations.values().filter(|m| m.kind == MARKER && m.target == self.sequence && m.start >= lo && m.start < hi).cloned().collect()
                };
                if !carried.is_empty() {
                    let done = self.p.apply_changes(&carried.iter().map(|m| Change::RemoveAnnotation(m.clone())).collect::<Vec<_>>())?;
                    self.step(done);
                }
                // The stretch from the first item to the end of the last comes out of
                // every track they are on: it must hold nothing else. A copy takes
                // nothing out.
                for &t in from.iter().filter(|_| !copy) {
                    let track = self.p.track(t)?;
                    if let Some(other) = track.items_in(lo, hi).first() {
                        return Err(Error::Refused(format!(
                            "moving these by insert would take item {} on {} along. Instead: select it too, or move by overwrite",
                            other.id, track.name
                        )));
                    }
                    let done = self.p.cut(t, lo, hi)?;
                    self.step(done);
                }
                if rules && !copy {
                    self.sync_locks(&from.iter().copied().collect::<Vec<_>>(), lo, -n)?;
                }
                for &t in &to {
                    let done = self.p.insert_filler(t, at, n)?;
                    self.step(done);
                }
                if rules {
                    self.sync_locks(&to.iter().copied().collect::<Vec<_>>(), at, n)?;
                }
                if !carried.is_empty() {
                    let back: Vec<Change> = carried.into_iter().map(|m| Change::AddAnnotation(Annotation { start: at + (m.start - lo), ..m })).collect();
                    let done = self.p.apply_changes(&back)?;
                    self.step(done);
                }
            }
        }
        let back: Vec<Change> = moved
            .iter()
            .map(|(_, t, item)| {
                let start = if mode == MoveMode::Insert { at + (item.start - lo) } else { item.start + by };
                Change::AddItem { track: *t, item: timeline::Item { start, ..item.clone() } }
            })
            .collect();
        let done = self.p.apply_changes(&back)?;
        self.step(done);
        if mode == MoveMode::Insert {
            if rules {
                self.relative_sync()?;
                // Past where the stretch was and where it went, nothing moved against
                // anything else.
                let w = self.check_links(lo.min(at) - n, hi.max(at + n) + n)?;
                self.warnings.extend(w);
            }
        } else {
            self.check_local(rules, (lo.min(lo + by), hi.max(hi + by)))?;
        }
        Ok(by)
    }

    /// Copies of moved items, to place in their stead: fresh ids, linked among themselves
    /// as the originals are, each its own origin, a transition kept only from another
    /// copy.
    fn copies(&mut self, moved: Vec<(Id, Id, timeline::Item)>) -> Vec<(Id, Id, timeline::Item)> {
        let ids: BTreeMap<Id, Id> = moved.iter().map(|m| (m.2.id, self.p.alloc())).collect();
        let mut links: BTreeMap<String, Value> = BTreeMap::new();
        moved
            .into_iter()
            .map(|(from, to, item)| {
                let mut new = item.clone();
                new.id = ids[&item.id];
                new.props.remove(timeline::version::ORIGIN);
                new.props.remove(OUT_OF_SYNC);
                if let Some(v) = item.props.get(LINK) {
                    let key = serde_json::to_string(v).unwrap_or_default();
                    let fresh = links.entry(key).or_insert_with(|| Value::Int(self.p.alloc() as i64)).clone();
                    new.props.insert(LINK.into(), fresh);
                }
                if let Some(spec) = item.props.get(timeline::transition::TRANSITION).and_then(timeline::transition::Spec::from_value) {
                    if spec.from == 0 || ids.contains_key(&spec.from) {
                        let from = if spec.from == 0 { 0 } else { ids[&spec.from] };
                        new.props.insert(timeline::transition::TRANSITION.into(), timeline::transition::Spec { from, ..spec }.to_value());
                    } else {
                        new.props.remove(timeline::transition::TRANSITION);
                    }
                }
                (from, to, new)
            })
            .collect()
    }

    /// How far a safe move goes: on their own tracks, as far toward `by` as the items go
    /// before the first thing in their way; moving to other tracks, `by` if they fit
    /// there, else the nearest place back toward where they were that they do.
    fn safe_by(&self, moved: &[(Id, Id, timeline::Item)], ids: &BTreeSet<Id>, by: Flicks) -> Result<Flicks> {
        let floor = -moved.iter().map(|m| m.2.start).min().unwrap_or(0);
        // Each pair of a moved item and something else on its new track rules out the
        // moves that would overlap them: open intervals of `by`.
        let mut out: Vec<(Flicks, Flicks)> = Vec::new();
        for (_, to, item) in moved {
            for o in self.p.track(*to)?.items.iter().filter(|o| !ids.contains(&o.id)) {
                out.push((o.start - item.end(), o.end() - item.start));
            }
        }
        out.sort();
        let mut merged: Vec<(Flicks, Flicks)> = Vec::new();
        for (a, b) in out {
            match merged.last_mut() {
                Some(m) if a < m.1 => m.1 = m.1.max(b),
                _ => merged.push((a, b)),
            }
        }
        // Picture moves by whole frames: a limit is rounded toward where it holds.
        let frame = self.frame()?;
        let picture = moved.iter().any(|m| self.p.track(m.1).is_ok_and(|t| t.kind == TrackKind::Video));
        let floor_to = |x: Flicks| if picture { x.div_euclid(frame) * frame } else { x };
        let ceil_to = |x: Flicks| if picture { -((-x).div_euclid(frame) * frame) } else { x };
        let blocked = |x: Flicks| merged.iter().find(|m| m.0 < x && x < m.1).copied();
        if moved.iter().all(|m| m.0 == m.1) {
            // Where they are is free: the free stretch around it, which `by` is held to.
            let lo = merged.iter().filter(|m| m.1 <= 0).map(|m| m.1).max().unwrap_or(floor).max(floor);
            let hi = merged.iter().filter(|m| m.0 >= 0).map(|m| m.0).min().unwrap_or(Flicks::MAX);
            return Ok(by.clamp(ceil_to(lo), floor_to(hi)));
        }
        if by >= floor && blocked(by).is_none() {
            return Ok(by);
        }
        let (a, b) = blocked(by).unwrap_or((floor, floor));
        let (a, b) = (floor_to(a), ceil_to(b));
        let fits = |x: Flicks| x >= floor && blocked(x).is_none();
        let choice = if by > 0 { [a, b] } else { [b, a] };
        choice.into_iter().find(|&x| fits(x)).ok_or_else(|| Error::Refused("the items do not fit there without overwriting anything. Instead: move them by overwrite".into()))
    }

    /// The stretch items cover, widened by `n` either side.
    fn items_range(&self, items: &[Id], n: Flicks) -> Result<(Flicks, Flicks)> {
        let mut r = (Flicks::MAX, Flicks::MIN);
        for &i in items {
            let (_, x) = self.p.item(i)?;
            r = (r.0.min(x.start - n), r.1.max(x.end() + n));
        }
        Ok(r)
    }

    /// After an edit that changes no length: flag linked pieces in `range` it put out
    /// of sync, or back in.
    fn check_local(&mut self, rules: bool, (lo, hi): (Flicks, Flicks)) -> Result<()> {
        if rules {
            let w = self.check_links(lo.max(0), hi.max(1))?;
            self.warnings.extend(w);
        }
        Ok(())
    }

    /// Cut n from sound track `track` at sound.0, then slip what follows so its sound
    /// starts at sound.1.
    fn join(&mut self, track: Id, (a, b): (Flicks, Flicks), n: Flicks) -> Result<()> {
        if a % FLICKS_PER_SAMPLE != 0 || b % FLICKS_PER_SAMPLE != 0 {
            return Err(Error::Invalid(format!("sound=({a}, {b}) is not on the sample grid")));
        }
        let frame = self.frame()?;
        let d = (b - (a + n)) / FLICKS_PER_SAMPLE;
        if d.abs() * FLICKS_PER_SAMPLE * 2 > frame {
            return Err(Error::Invalid(format!("the sound join moves {d} samples, more than half a frame from the picture's cut")));
        }
        let done = self.p.cut(track, a, a + n)?;
        self.step(done);
        let after = self.p.track(track)?.items.iter().find(|i| i.start == a).map(|i| (i.id, i.slip));
        if let Some((id, slip)) = after
            && d != 0
        {
            let slip = slip + d;
            if slip.abs() * FLICKS_PER_SAMPLE >= frame {
                return Err(Error::Invalid(format!("the piece after the join would have its sound {slip} samples off its picture, a frame or more")));
            }
            let done = self.p.slip(id, slip)?;
            self.step(done);
        }
        Ok(())
    }

    /// An insert or cut keeps every other locked track in step.
    fn sync_locks(&mut self, edited: &[Id], a: Flicks, delta: Flicks) -> Result<()> {
        let n = delta.abs();
        let frame = self.frame()?;
        self.sequence_markers(a, delta)?;
        let mut pointed: BTreeSet<Id> = self.sync_points().iter().map(|(p, _)| p.0).collect();
        if let Some(w) = self.p.worker_of(self.sequence) {
            pointed.extend(Project::worker_tracks(w));
        }
        let tracks: Vec<Id> = self.p.sequence(self.sequence)?.tracks.iter().map(|t| t.id).collect();
        for t in tracks {
            let track = self.p.track(t)?;
            if edited.contains(&t) || pointed.contains(&t) || !self.locked(t) || track.end() <= a {
                continue;
            }
            // A track locked against edits stays put: an insert or
            // cut elsewhere leaves it as it was, out of step, and says so; never refused.
            if matches!(track.props.get(timeline::TRACK_LOCKED), Some(timeline::Value::Bool(true))) {
                let name = track.name.clone();
                self.warnings.push(format!("{name} is locked: left as it was, now {} frames out of step after frame {}", frames(n, frame), a / frame));
                continue;
            }
            if delta > 0 {
                let done = self.p.insert_filler(t, a, n)?;
                self.step(done);
                self.shifts.push((t, a, n));
                continue;
            }
            if !track.items_in(a, a + n).is_empty() {
                let name = track.name.clone();
                match self.conflict()? {
                    Conflict::Refuse if self.trimming => {
                        return Err(refusal(
                            format!("trimming {} frames at frame {}: {name} has media there, not filler to take out, so this", n / frame, a / frame),
                            &name,
                            &format!("trim {name} too, unlock it, or choose cut_through or skip"),
                        ));
                    }
                    Conflict::Refuse => {
                        return Err(refusal(
                            format!("cutting {} frames at frame {}: {name} has media there, not filler to take out, so this", n / frame, a / frame),
                            &name,
                            &format!("include {name} in the cut, unlock it, or choose cut_through or skip"),
                        ));
                    }
                    Conflict::Skip => {
                        self.warnings.push(format!("{name} left as it was: it is now {} frames out of step after frame {}", frames(n, frame), a / frame));
                        continue;
                    }
                    Conflict::CutThrough => {}
                }
            }
            let done = self.p.cut(t, a, a + n)?;
            self.step(done);
            self.shifts.push((t, a, -n));
        }
        Ok(())
    }

    /// After a trim with `trim_hides_markers`: each clip marker an item played before
    /// and no longer does is removed from that use (its origin added to `hidden`).
    fn hide_trimmed(&mut self, before: &[(Id, i64, Id, Flicks, Flicks)]) -> Result<()> {
        let mut changes = Vec::new();
        let mut hidden: BTreeMap<Id, Annotation> = BTreeMap::new();
        for &(id, use_, root, a, b) in before {
            let now = self.p.item(id).ok().and_then(|(_, i)| self.p.root_clip(match &i.source {
                timeline::Source::Clip { clip, .. } => *clip,
                _ => return None,
            }).ok().map(|(_, off)| {
                let (lo, hi) = i.source_span(1);
                (off + lo, off + hi)
            }));
            let (na, nb) = now.unwrap_or((0, 0));
            let gone: Vec<Annotation> = self.p.annotations.values().filter(|m| m.kind == MARKER && m.target == root && m.start >= a && m.start < b && !(m.start >= na && m.start < nb)).cloned().collect();
            for m in gone {
                let entry = hidden.entry(m.id).or_insert_with(|| m.clone());
                let mut list = match entry.props.get(timeline::marker::HIDDEN) {
                    Some(Value::List(l)) => l.clone(),
                    _ => Vec::new(),
                };
                if !list.contains(&Value::Int(use_)) {
                    list.push(Value::Int(use_));
                }
                entry.props.insert(timeline::marker::HIDDEN.into(), Value::List(list));
            }
        }
        for (id, new) in hidden {
            let old = self.p.annotations[&id].clone();
            if old != new {
                changes.push(Change::RemoveAnnotation(old));
                changes.push(Change::AddAnnotation(new));
            }
        }
        if !changes.is_empty() {
            let done = self.p.apply_changes(&changes)?;
            self.step(done);
        }
        Ok(())
    }

    /// The sequence's own markers, as a locked track's would go: on by `delta` from `a`,
    /// or back, those in the stretch taken out removed.
    fn sequence_markers(&mut self, a: Flicks, delta: Flicks) -> Result<()> {
        let n = delta.abs();
        let marks: Vec<Annotation> = self.p.annotations.values().filter(|m| m.kind == MARKER && m.target == self.sequence && m.start >= a).cloned().collect();
        let mut changes = Vec::new();
        for m in marks {
            changes.push(Change::RemoveAnnotation(m.clone()));
            if delta > 0 {
                changes.push(Change::AddAnnotation(Annotation { start: m.start + n, ..m }));
            } else if m.start >= a + n {
                changes.push(Change::AddAnnotation(Annotation { start: m.start - n, ..m }));
            }
        }
        if !changes.is_empty() {
            let done = self.p.apply_changes(&changes)?;
            self.step(done);
        }
        Ok(())
    }

    /// The relative sync pair after an edit: the Worker's tracks slid whole to keep it
    /// its distance from the Boss, or the pair broken if the Boss's item has gone.
    fn keep_pair(&mut self) -> Result<()> {
        let Some(w) = self.p.worker_of(self.sequence).cloned() else { return Ok(()) };
        let Some(pair) = self.p.relative_sync(self.sequence) else {
            let names: Vec<String> = Project::worker_tracks(&w).iter().filter_map(|t| self.p.track(*t).ok().map(|x| x.name.clone())).collect();
            let done = self.p.break_relative_sync(self.sequence)?;
            self.step(done);
            let slide = if names.len() == 1 { "slides" } else { "slide" };
            self.warnings.push(format!("the Boss's clip is gone, so the relative sync pair is broken: {} no longer {slide} with it (undo brings the pair back)", names.join(" and ")));
            return Ok(());
        };
        let delta = pair.boss_at + pair.offset - pair.worker_at;
        if delta == 0 {
            return Ok(());
        }
        // Each track whole, and its keyframes (a level ride, say) with what they are on.
        let mut shifts: Vec<Change> = Vec::new();
        for &track in &pair.tracks {
            shifts.push(Change::Shift { track, from: Flicks::MIN / 4, delta, held: Vec::new() });
            let keys = timeline::keys::of(&self.p.track(track)?.props);
            if keys.values().any(|c| !c.keys.is_empty()) {
                let moved: timeline::keys::Keys = keys
                    .iter()
                    .map(|(name, c)| (name.clone(), timeline::keys::Curve { keys: c.keys.iter().map(|k| timeline::keys::Key { at: k.at + delta, ..k.clone() }).collect() }))
                    .collect();
                shifts.push(Change::SetProp { target: track, key: timeline::keys::KEYS.into(), value: timeline::keys::to_value(&moved) });
            }
        }
        let done = self.p.apply_changes(&shifts)?;
        self.step(done);
        Ok(())
    }

    /// Sync points: each point put back in line with its reference.
    fn relative_sync(&mut self) -> Result<()> {
        for ((track, at), (_, ref_at)) in self.sync_points() {
            let delta = ref_at - at;
            if delta != 0 {
                self.align(track, at, delta)?;
            }
        }
        Ok(())
    }

    fn align(&mut self, track: Id, at: Flicks, delta: Flicks) -> Result<()> {
        if delta > 0 {
            // Filler at the nearest clip boundary at or before the point: the start of a
            // clip spanning it, else the point itself, which is in a gap.
            let b = self.p.track(track)?.item_at(at).filter(|i| i.start < at).map_or(at, |i| i.start);
            let done = self.p.insert_filler(track, b, delta)?;
            self.step(done);
            self.shifts.push((track, b, delta));
            return Ok(());
        }
        let n = -delta;
        // Gaps before the point, nearest first: the nearest one big enough gives up the filler.
        let t = self.p.track(track)?;
        let mut gaps = Vec::new();
        let mut prev_end = 0;
        for i in t.items.iter().take_while(|i| i.start < at) {
            if i.start > prev_end {
                gaps.push((prev_end, i.start));
            }
            prev_end = i.end();
        }
        if prev_end < at {
            gaps.push((prev_end, at));
        }
        if let Some(g1) = gaps.iter().filter(|g| g.1 - g.0 >= n).map(|g| g.1).max() {
            let done = self.p.cut(track, g1 - n, g1)?;
            self.step(done);
            self.shifts.push((track, g1 - n, -n));
            return Ok(());
        }
        let name = t.name.clone();
        let frame = self.frame()?;
        match self.conflict()? {
            Conflict::Refuse => Err(refusal(
                format!("{name}'s sync point at frame {} needs {} frames of filler before it and has no gap that big, so this", at / frame, n / frame),
                &name,
                "make room before the point, remove the sync point, or choose cut_through or skip",
            )),
            Conflict::Skip => {
                self.warnings.push(format!("{name}'s sync point at frame {} is {} frames off its reference", at / frame, frames(-n, frame)));
                Ok(())
            }
            Conflict::CutThrough => {
                let done = self.p.cut(track, at - n, at)?;
                self.step(done);
                self.shifts.push((track, at - n, -n));
                Ok(())
            }
        }
    }

    /// Where an edit can have changed linked pieces' sync: from the first place anything
    /// moved to the last, if every track with anything after that ended up moved by the
    /// same amount, since beyond it nothing moved relative to anything else; or on to the
    /// end (hi 0) if they did not. Narrowed further when the only tracks that moved
    /// otherwise have no linked pieces there.
    fn check_range(&self, edited: &[Id], point: Flicks, delta: Flicks) -> Result<Option<(Flicks, Flicks)>> {
        let n = delta.abs();
        let shifts: Vec<(Id, Flicks, Flicks)> = edited.iter().map(|&t| (t, point, delta)).chain(self.shifts.iter().copied()).collect();
        let lo = shifts.iter().map(|s| s.1).min().unwrap_or(point) - n;
        let hi = shifts.iter().map(|s| s.1).max().unwrap_or(point) + 2 * n;
        let mut moves: BTreeMap<Id, Vec<(Flicks, Flicks)>> = BTreeMap::new();
        for &(t, at, d) in &shifts {
            moves.entry(t).or_default().push((at, d));
        }
        let seq = self.p.sequence(self.sequence)?;
        let moved = |t: Id| moves.get(&t).map_or(0, |m| m.iter().map(|x| x.1).sum::<Flicks>());
        if !seq.tracks.iter().filter(|t| t.end() > hi).all(|t| moved(t.id) == delta) {
            return Ok(Some((lo, 0)));
        }
        let sorted = |t: Id| {
            let mut m = moves.get(&t).cloned().unwrap_or_default();
            m.sort();
            m
        };
        let mine = edited.first().map(|&t| sorted(t)).unwrap_or_default();
        let odd: Vec<&timeline::Track> = seq.tracks.iter().filter(|t| t.end() > lo && sorted(t.id) != mine).collect();
        if !odd.is_empty() && !odd.iter().any(|t| t.items_in(lo.max(0), hi).iter().any(|i| i.props.contains_key(LINK))) {
            return Ok(Some((lo, lo + 3 * n)));
        }
        Ok(Some((lo, hi)))
    }

    /// Flag every piece in [start, end) (end 0: to the end) whose picture and sound no
    /// longer line up, clear the flag where they do again, and say which. Linked pieces
    /// (cut in together) are checked against each other; others as Avid does: picture
    /// and sound of the same source overlapping in the sequence, each against the other
    /// kind (a converted Avid reel has no links).
    fn check_links(&mut self, start: Flicks, end: Flicks) -> Result<Vec<String>> {
        let (a, b) = (start.max(0), if end == 0 { Flicks::MAX } else { end });
        let frame = self.frame()?;
        let seq = self.p.sequence(self.sequence)?;
        let out = timeline::insync::offsets_in(seq, a, b);
        let mut warnings = Vec::new();
        let mut changes = Vec::new();
        for t in &seq.tracks {
            for i in t.items_in(a, b) {
                let was = i.props.get(OUT_OF_SYNC);
                match out.get(&i.id) {
                    Some(&(off, picture)) => {
                        let with = if i.props.contains_key(LINK) { "its linked pieces" } else if picture { "its sound" } else { "its picture" };
                        warnings.push(format!("{} at frame {} is {} frames out of sync with {with}", t.name, i.start / frame, frames(off, frame)));
                        if was != Some(&Value::Int(off)) {
                            changes.push(Change::SetProp { target: i.id, key: OUT_OF_SYNC.into(), value: Some(Value::Int(off)) });
                        }
                    }
                    None if was.is_some() => changes.push(Change::SetProp { target: i.id, key: OUT_OF_SYNC.into(), value: None }),
                    None => {}
                }
            }
        }
        if !changes.is_empty() {
            let done = self.p.apply_changes(&changes)?;
            self.step(done);
        }
        Ok(warnings)
    }
}

/// Flag pieces out of sync across the whole of `sequence` (and clear flags where they
/// are back): for edits made literally, such as a Compare take. Returns what it said
/// and what it changed.
pub fn check_sync(p: &mut Project, sequence: Id) -> Result<(Vec<String>, Applied)> {
    let mut run = Run { p, sequence, done: Applied::default(), shifts: Vec::new(), warnings: Vec::new(), on_conflict: None, trimming: false };
    let w = run.check_links(0, 0)?;
    Ok((w, run.done))
}
