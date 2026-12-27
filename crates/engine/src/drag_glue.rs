//! Dragging on a timeline, worked out by the engine (BeginDrag, UpdateDrag, CommitDrag,
//! CancelDrag). Every rule of where
//! a drag lands, whether it may, what snaps, what moves along and what goes out of sync
//! is here, so any interface gets the same drag from the API alone: it sends where the
//! pointer is and the keys held, and draws the Proposal that comes back.
//!
//! - The pointer decides where: the track under it takes the piece taken hold of (the
//!   first source track of its kind, for clips), the rest keep their places relative to
//!   it; the patch, the track selectors and the marks of the sequence never enter.
//! - Two modes: overwrite (what is under is replaced, nothing moves; a move leaves a
//!   gap where it was) and insert (room opens where it lands, on its tracks and every
//!   sync-locked one; a move closes up where it was). The sync lock alone decides what
//!   moves along.
//! - A duplicate copies (Move with copy); hold time keeps it where it is in time.
//! - Snapping to the edges of the other pieces, the sequence's markers, the playhead,
//!   its start and end, and where a piece moved to another track was.
//! - Each update makes the edit in the engine's preview, so playback and GetTimeline
//!   (preview) show it as it would be, and a refusal (a locked track) comes back with
//!   its reason before the drop. CommitDrag keeps it as one undo step.
//!
//! A child module of the controller, so it reaches its insides.

use text::{tx, tx_later, txn};
use std::collections::{BTreeMap, BTreeSet};

use anyhow::{Result, anyhow, bail, ensure};
use api::v1;
use api::v1::command::Kind as K;
use serde_json::{Value, json};
use timeline::TrackKind;

use super::Controller;

/// A track as the drag began.
#[derive(Clone, Debug)]
struct Lane {
    id: u64,
    kind: TrackKind,
    number: u32,
    name: String,
    locked: bool,
    sync_locked: bool,
    /// Where its last piece ends (not counting what is dragged).
    end: i64,
}

/// What is dragged.
#[derive(Clone, Debug)]
enum What {
    /// Pieces of the sequence: (item, track, start, dur).
    Items(Vec<(u64, u64, i64, i64)>),
    /// Clips (or sequences) from outside, end to end: each with its source tracks, its
    /// source in and how long.
    Clips(Vec<Piece>),
}

#[derive(Clone, Debug)]
struct Piece {
    object: u64,
    sequence: bool,
    tracks: Vec<String>,
    source_in: i64,
    dur: i64,
}

/// A drag under way.
pub(super) struct Session {
    id: u64,
    sequence: u64,
    what: What,
    grab: i64,
    grab_track: u64,
    duplicate: bool,
    frame: i64,
    lanes: Vec<Lane>,
    /// Edges of everything not dragged, the sequence's markers, its end.
    edges: Vec<(i64, &'static str)>,
    /// Pieces out of sync before the drag (not the drag's doing).
    out_of_sync: BTreeSet<u64>,
    /// The preview is open with this drag's edit.
    open: bool,
    /// What was last made in it, and the proposal it gave.
    made: Option<(String, Value)>,
    /// The drag as it was begun and last updated: clips dropped into an empty sequence
    /// matched to the first are dropped again as they were (CommitDrag).
    begun: v1::BeginDrag,
    last: Option<v1::UpdateDrag>,
    /// The sequence had nothing in it when the drag began.
    empty: bool,
}

#[derive(Default)]
pub(super) struct Drags {
    pub session: Option<Session>,
    next: u64,
}

/// What an update asks: where the pointer is and the keys.
struct Want {
    at: i64,
    track: u64,
    beyond: i32,
    beyond_kind: Option<TrackKind>,
    insert: bool,
    hold_time: bool,
    snap: bool,
    reach: i64,
    playhead: Option<i64>,
}

impl Controller {
    /// BeginDrag: a drag taking hold; any other drag under way is dropped.
    pub(super) fn begin_drag(&mut self, x: &v1::BeginDrag) -> Result<Value> {
        if self.drags.session.is_some() {
            self.cancel_drag()?;
        }
        ensure!(!self.editing.in_preview(), tx!("an edit is being previewed: finish it first"));
        let p = self.editing.model()?.clone();
        let seq = p.sequence(x.sequence).map_err(|_| anyhow!(tx!("no sequence {sequence}", sequence = x.sequence)))?;
        let frame = timeline::time::frame_flicks(seq.rate.0, seq.rate.1).ok_or_else(|| anyhow!(tx!("the sequence's rate is not one editbrain plays")))?;
        let seq_lock = seq.props.get(sync::LOCK).cloned();
        let lanes: Vec<Lane> = seq
            .tracks
            .iter()
            .map(|t| Lane {
                id: t.id,
                kind: t.kind,
                number: t.number,
                name: t.name.clone(),
                locked: t.props.get(timeline::TRACK_LOCKED) == Some(&timeline::Value::Bool(true)),
                sync_locked: !matches!(t.props.get(sync::LOCK).or(seq_lock.as_ref()), Some(timeline::Value::Bool(false))),
                end: t.items.iter().filter(|i| !x.items.contains(&i.id)).map(|i| i.end()).max().unwrap_or(0),
            })
            .collect();
        let (what, dragged): (What, BTreeSet<u64>) = if !x.items.is_empty() {
            ensure!(x.clips.is_empty(), tx!("drag items or clips, not both"));
            let mut got = Vec::new();
            for &i in &x.items {
                let (t, item) = p.item(i).map_err(|_| anyhow!(tx!("no item {i}")))?;
                ensure!(lanes.iter().any(|l| l.id == t.id), tx!("item {i} is not in sequence {sequence}", sequence = x.sequence));
                got.push((i, t.id, item.start, item.dur));
            }
            (What::Items(got), x.items.iter().copied().collect())
        } else {
            ensure!(!x.clips.is_empty(), tx!("nothing to drag: name items or clips"));
            ensure!(!x.duplicate, tx!("clips from outside the sequence are always copies: duplicate is for its own pieces"));
            let mut pieces = Vec::new();
            for c in &x.clips {
                pieces.push(self.drag_piece(&p, c, frame)?);
            }
            (What::Clips(pieces), BTreeSet::new())
        };
        if let What::Items(items) = &what {
            ensure!(lanes.iter().any(|l| l.id == x.grab_track) || x.grab_track == 0, tx!("track {track} is not in the sequence", track = x.grab_track));
            let _ = items;
        }
        let mut edges: Vec<(i64, &'static str)> = vec![(0, "start")];
        let mut end = 0;
        for t in &seq.tracks {
            for it in t.items.iter().filter(|i| !dragged.contains(&i.id)) {
                edges.push((it.start, "edge"));
                edges.push((it.end(), "edge"));
            }
            end = end.max(t.end());
        }
        edges.push((end, "end"));
        for m in p.annotations.values().filter(|a| a.kind == timeline::marker::MARKER && a.target == x.sequence) {
            edges.push((m.start, "marker"));
        }
        edges.sort();
        let out_of_sync = seq.tracks.iter().flat_map(|t| t.items.iter()).filter(|i| i.props.contains_key(sync::OUT_OF_SYNC)).map(|i| i.id).collect();
        self.drags.next += 1;
        let id = self.drags.next;
        let (dur, pieces) = match &what {
            What::Items(items) => {
                let lo = items.iter().map(|i| i.2).min().unwrap_or(0);
                let hi = items.iter().map(|i| i.2 + i.3).max().unwrap_or(0);
                (hi - lo, items.iter().map(|i| json!({"item": i.0, "track": i.1, "start": i.2, "dur": i.3})).collect::<Vec<_>>())
            }
            What::Clips(ps) => (ps.iter().map(|p| p.dur).sum(), ps.iter().map(|p| json!({"clip": p.object, "tracks": p.tracks, "source_in": p.source_in, "dur": p.dur})).collect()),
        };
        let empty = seq.is_empty();
        self.drags.session = Some(Session { id, sequence: x.sequence, what, grab: x.grab, grab_track: x.grab_track, duplicate: x.duplicate, frame, lanes, edges, out_of_sync, open: false, made: None, begun: x.clone(), last: None, empty });
        Ok(json!({"drag": id, "dur": dur, "pieces": pieces}))
    }

    /// A clip or sequence dragged in from outside: its tracks, and the range it brings.
    fn drag_piece(&mut self, p: &timeline::Project, c: &v1::DragClip, frame: i64) -> Result<Piece> {
        let (sequence, tracks, length) = if let Ok(s) = p.sequence(c.clip) {
            let names: Vec<String> = s.tracks.iter().map(|t| format!("{}{}", t.kind.letter(), t.number)).collect();
            (true, names, s.tracks.iter().map(|t| t.end()).max().unwrap_or(0))
        } else {
            let o = p.object(c.clip).map_err(|_| anyhow!(tx!("no clip or sequence {clip}", clip = c.clip)))?;
            ensure!(o.kind == "editbrain.clip", tx!("{clip} is a {kind}, not a clip or a sequence", clip = c.clip, kind = o.kind));
            let info = self.clips_info(&[c.clip])?.into_iter().next().ok_or_else(|| anyhow!(tx!("clip {clip} not found", clip = c.clip)))?;
            if let Some(e) = info.get("error").and_then(|e| e.as_str()) {
                bail!(tx!("clip {clip}: {e}", clip = c.clip));
            }
            let tracks = info["tracks"].as_array().map(|a| a.iter().filter_map(|t| t.as_str().map(String::from)).collect()).unwrap_or_default();
            (false, tracks, info["length"].as_i64().unwrap_or(0))
        };
        let (mut a, mut b) = (c.source_in, if c.source_out > 0 { c.source_out } else { length });
        if c.marks {
            let (i, o) = self.editing.marks(c.clip)?;
            a = i.unwrap_or(0);
            b = o.unwrap_or(length);
        }
        let dur = (b - a) / frame * frame;
        ensure!(dur > 0, tx!("{clip} brings nothing: its out is not after its in", clip = c.clip));
        ensure!(!tracks.is_empty(), tx!("{clip} has no tracks to bring", clip = c.clip));
        Ok(Piece { object: c.clip, sequence, tracks, source_in: a, dur })
    }

    /// UpdateDrag: where it would land as the pointer and keys say, made in the preview.
    pub(super) fn update_drag(&mut self, x: &v1::UpdateDrag) -> Result<Value> {
        let s = self.drags.session.as_mut().ok_or_else(|| anyhow!(tx!("no drag under way: BeginDrag first")))?;
        ensure!(s.id == x.drag, tx!("drag {drag} is over (drag {id} is under way)", drag = x.drag, id = s.id));
        s.last = Some(x.clone());
        let s = &*s;
        let mode = match x.mode.as_str() {
            "" | "overwrite" => false,
            "insert" => true,
            m => bail!(tx!("mode {m:?}: overwrite or insert")),
        };
        let want = Want {
            at: x.at,
            track: x.track,
            beyond: x.beyond,
            beyond_kind: match x.beyond_kind.as_str() {
                "video" => Some(TrackKind::Video),
                "audio" => Some(TrackKind::Audio),
                _ => None,
            },
            insert: mode,
            hold_time: x.hold_time,
            snap: x.snap,
            reach: x.snap_reach.max(0),
            playhead: x.has_playhead.then_some(x.playhead),
        };
        let (key, mut proposal, plan) = plan(s, &want);
        if let Some((k, v)) = &s.made
            && *k == key
        {
            return Ok(v.clone());
        }
        let Some(plan) = plan else {
            // Not possible from where it is: nothing in the preview.
            self.drag_abort_preview()?;
            self.drags.session.as_mut().unwrap().made = Some((key, proposal.clone()));
            return Ok(proposal);
        };
        match self.drag_make(&plan) {
            Ok(r) => {
                proposal["warnings"] = r.0.into();
                proposal["sync_breaks"] = r.1.into();
                proposal["placed"] = r.2.into();
            }
            Err(e) => {
                self.drag_abort_preview()?;
                proposal["valid"] = false.into();
                proposal["reason"] = refusal(&e).into();
            }
        }
        self.drags.session.as_mut().unwrap().made = Some((key, proposal.clone()));
        Ok(proposal)
    }

    /// The preview emptied (opened again, with nothing in it).
    fn drag_abort_preview(&mut self) -> Result<()> {
        let s = self.drags.session.as_mut().expect("session");
        if s.open {
            s.open = false;
            self.command(v1::Command { kind: Some(K::Abort(v1::AbortTransaction { reopen: false })), ..Default::default() })?;
        }
        Ok(())
    }

    /// The plan's edit made in the preview (opened, or emptied and opened again): its
    /// warnings, the pieces it put out of sync, and where the pieces went.
    fn drag_make(&mut self, plan: &Plan) -> Result<(Vec<Value>, Vec<Value>, Vec<Value>)> {
        let run = |c: &mut Self, k: K| c.command(v1::Command { kind: Some(k), ..Default::default() });
        let open = self.drags.session.as_ref().unwrap().open;
        if open {
            run(self, K::Abort(v1::AbortTransaction { reopen: true }))?;
        } else {
            run(self, K::Begin(v1::BeginTransaction { label: plan.label.clone(), preview: true }))?;
            self.drags.session.as_mut().unwrap().open = true;
        }
        let seq = self.drags.session.as_ref().unwrap().sequence;
        // New tracks first, where a piece goes past the last of its kind.
        let mut made: BTreeMap<(TrackKind, u32), u64> = BTreeMap::new();
        for &(kind, nth, number) in &plan.new_tracks {
            let name = format!("{}{number}", letter(kind));
            let k = match kind {
                TrackKind::Video => v1::TrackKind::Video,
                TrackKind::Audio => v1::TrackKind::Audio,
                TrackKind::Caption => v1::TrackKind::Caption,
            };
            let (id, _) = run(self, K::AddTrack(v1::AddTrack { sequence: seq, kind: k as i32, name, number, close_gaps: false, ..Default::default() }))?;
            made.insert((kind, nth), id);
        }
        let track_id = |t: &Target| match t {
            Target::Track(id) => *id,
            Target::New(kind, n) => made[&(*kind, *n)],
        };
        let mut warnings = Vec::new();
        let mut placed = Vec::new();
        match &plan.edit {
            Edit::Move { items, by, to_tracks, insert, copy } => {
                let to: std::collections::HashMap<u64, u64> = to_tracks.iter().map(|(f, t)| (*f, track_id(t))).collect();
                let mode = if *insert { v1::MoveMode::Insert } else { v1::MoveMode::Overwrite };
                let (_, r) = run(
                    self,
                    K::Move(v1::Move { items: items.clone(), tracks: vec![], from: 0, by: *by, to_tracks: to.clone(), mode: mode as i32, label: plan.label.clone(), rules: None, copy: *copy }),
                )?;
                let r: Value = serde_json::from_str(&r).unwrap_or_default();
                warnings.extend(r["warnings"].as_array().cloned().unwrap_or_default());
            }
            Edit::Clips { pieces, at, insert } => {
                let mut at = *at;
                for (piece, patch) in pieces {
                    let patch: serde_json::Map<String, Value> = patch.iter().map(|(n, t)| (n.clone(), track_id(t).into())).collect();
                    let tracks: Vec<&String> = patch.keys().collect();
                    let mut edit = json!({"kind": if *insert { "insert" } else { "overwrite" }, "sequence": seq, "tracks": tracks, "source_in": piece.source_in,
                                          "dur": piece.dur, "at": at, "patch": patch, "props": {}, "unpatched": "leave_out"});
                    if piece.sequence {
                        edit["media"] = "".into();
                        edit["from_sequence"] = piece.object.into();
                    } else {
                        edit["clip"] = piece.object.into();
                    }
                    let (_, r) = run(self, K::EditSource(v1::EditSource { edit_json: edit.to_string(), label: plan.label.clone(), rules: None }))?;
                    let r: Value = serde_json::from_str(&r).unwrap_or_default();
                    warnings.extend(r["warnings"].as_array().cloned().unwrap_or_default());
                    for pl in r["source"]["placed"].as_array().cloned().unwrap_or_default() {
                        placed.push(pl);
                    }
                    at += piece.dur;
                }
            }
        }
        // Pieces the edit put out of sync (flagged now, not before).
        let p = self.editing.model()?;
        let mut breaks = Vec::new();
        if let Ok(s) = p.sequence(seq) {
            for t in &s.tracks {
                for i in &t.items {
                    if let Some(timeline::Value::Int(off)) = i.props.get(sync::OUT_OF_SYNC)
                        && !plan.out_of_sync_before.contains(&i.id)
                    {
                        breaks.push(json!({"item": i.id, "track": t.id, "offset": off}));
                    }
                }
            }
        }
        Ok((warnings, breaks, placed))
    }

    /// CommitDrag: what the last update made kept, one undo step; nothing if it was
    /// refused.
    pub(super) fn commit_drag(&mut self, x: &v1::CommitDrag) -> Result<Value> {
        let s = self.drags.session.as_ref().ok_or_else(|| anyhow!(tx!("no drag under way")))?;
        ensure!(s.id == x.drag, tx!("drag {drag} is over", drag = x.drag));
        let made = s.made.clone();
        let open = s.open;
        let Some((_, proposal)) = made else {
            self.cancel_drag()?;
            bail!(tx!("the drag was let go before it went anywhere: UpdateDrag first"));
        };
        // A sequence of another frame rate dropped into an empty one (its preview refused:
        // a sequence is cut only into one of its own rate): the empty one takes its rate and
        // size first, asked or as stated, and the drop is made again; as EditByMarks.
        let other_rate = match &s.what {
            What::Clips(ps) if s.empty => ps.iter().find(|p| p.sequence).map(|p| (s.sequence, p.object, s.begun.clone(), s.last.clone())),
            _ => None,
        };
        if let Some((seq, from, begun, Some(last))) = other_rate {
            let m = self.editing.model()?;
            let (source, to) = (m.sequence(from)?, m.sequence(seq)?);
            let (ff, tf) = (source.format(), to.format());
            if ff.rate.0 * tf.rate.1 != tf.rate.0 * ff.rate.1 {
                let (said_from, said_to) = (super::marks_edit::fps(ff.rate), super::marks_edit::fps(tf.rate));
                match x.match_first.as_str() {
                    "match" => {
                        self.cancel_drag()?;
                        let format = v1::SequenceFormat { width: ff.size.map(|s| s.0), height: ff.size.map(|s| s.1), rate_num: Some(ff.rate.0), rate_den: Some(ff.rate.1), ..Default::default() };
                        self.sub(K::SetSequenceFormat(v1::SetSequenceFormat { sequence: seq, format: Some(format), name: String::new() }))?;
                        let matched = super::marks_edit::describe(ff.size.or(tf.size), ff.rate);
                        let drag = self.begin_drag(&begun)?["drag"].as_u64().unwrap_or(0);
                        self.update_drag(&v1::UpdateDrag { drag, ..last })?;
                        let mut kept = self.commit_drag(&v1::CommitDrag { drag, match_first: "keep".into() })?;
                        kept["matched"] = matched.into();
                        return Ok(kept);
                    }
                    "" => {
                        return Ok(json!({"committed": false, "ask": "match_rate",
                            "source": super::marks_edit::describe(ff.size, ff.rate), "sequence": super::marks_edit::describe(tf.size, tf.rate),
                            "text": format!("{} is {said_from} fps; {} is {said_to} fps.\nA sequence is cut only into one of its own frame rate. {} is empty: make it {said_from} fps and cut?",
                                            source.name, to.name, to.name),
                            "choices": {"match": format!("Make it {said_from} fps and cut")}}));
                    }
                    _ => {}
                }
            }
        }
        if !proposal["valid"].as_bool().unwrap_or(false) || !open {
            self.cancel_drag()?;
            return Ok(json!({"committed": false, "reason": proposal["reason"].clone(), "proposal": proposal}));
        }
        // The first clip into an empty sequence of another format: the sequence matched
        // to it or kept, or the question to ask (the drag stays as it is meanwhile).
        let first = match &s.what {
            What::Clips(ps) if s.empty && !ps[0].sequence => Some((s.sequence, ps[0].object, s.begun.clone(), s.last.clone())),
            _ => None,
        };
        if let Some((seq, clip, begun, Some(last))) = first {
            let row = self.clip_row(clip)?;
            match self.first_clip_into(seq, &row, &x.match_first, true)? {
                super::marks_edit::First::Nothing => {}
                super::marks_edit::First::Ask { clip, sequence } => {
                    let mut ask: Value = serde_json::from_str(&Self::ask_match(&clip, &sequence))?;
                    ask["committed"] = false.into();
                    return Ok(ask);
                }
                super::marks_edit::First::Match { size, rate } => {
                    self.cancel_drag()?;
                    let matched = self.match_to(seq, size, rate)?;
                    let drag = self.begin_drag(&begun)?["drag"].as_u64().unwrap_or(0);
                    self.update_drag(&v1::UpdateDrag { drag, ..last })?;
                    let mut kept = self.commit_drag(&v1::CommitDrag { drag, match_first: "keep".into() })?;
                    kept["matched"] = matched.into();
                    return Ok(kept);
                }
            }
        }
        self.drags.session.as_mut().unwrap().open = false;
        self.command(v1::Command { kind: Some(K::Commit(v1::CommitTransaction {})), ..Default::default() })?;
        self.drags.session = None;
        Ok(json!({"committed": true, "label": proposal["label"].clone(), "proposal": proposal}))
    }

    /// CancelDrag: nothing changed.
    pub(super) fn cancel_drag(&mut self) -> Result<Value> {
        if self.drags.session.is_some() {
            self.drag_abort_preview()?;
        }
        Ok(json!({"cancelled": self.drags.session.take().is_some()}))
    }
}

impl Controller {
    /// IntoSync: each piece still out of sync moved (or its content slipped) by its
    /// offset into line with its linked pieces, as one undo step.
    pub(super) fn into_sync(&mut self, x: &v1::IntoSync) -> Result<Value> {
        ensure!(!x.items.is_empty(), tx!("name the pieces to put back in sync"));
        let run = |c: &mut Self, k: K| c.command(v1::Command { kind: Some(k), ..Default::default() });
        let label = if !x.label.is_empty() {
            x.label.clone()
        } else if x.slip {
            text::tr(tx_later!("Slip into sync"))
        } else {
            text::tr(tx_later!("Move into sync"))
        };
        run(self, K::Begin(v1::BeginTransaction { label: label.clone(), preview: false }))?;
        let mut fixed = Vec::new();
        let mut skipped = Vec::new();
        let done = (|| -> Result<()> {
            for &i in &x.items {
                let out = match self.editing.model()?.item(i).map_err(|_| anyhow!(tx!("no item {i}")))?.1.props.get(sync::OUT_OF_SYNC) {
                    Some(timeline::Value::Int(o)) if *o != 0 => *o,
                    _ => {
                        skipped.push(i);
                        continue;
                    }
                };
                if x.slip {
                    run(self, K::SlipContent(v1::SlipContent { items: vec![i], by: out, label: label.clone(), rules: None, as_far_as_it_goes: false }))?;
                } else {
                    let mode = v1::MoveMode::Overwrite as i32;
                    run(self, K::Move(v1::Move { items: vec![i], tracks: vec![], from: 0, by: -out, to_tracks: Default::default(), mode, label: label.clone(), rules: None, copy: false }))?;
                }
                fixed.push(i);
            }
            Ok(())
        })();
        match done {
            Ok(()) => {
                run(self, K::Commit(v1::CommitTransaction {}))?;
                Ok(json!({"fixed": fixed, "skipped": skipped}))
            }
            Err(e) => {
                let _ = run(self, K::Abort(v1::AbortTransaction { reopen: false }));
                bail!("{}", refusal(&e))
            }
        }
    }
}

/// A refusal as one line: the engine's reason, without its context chain.
fn refusal(e: &anyhow::Error) -> String {
    e.root_cause().to_string()
}

/// Where a piece goes: a track there is, or the nth new one of a kind.
#[derive(Clone, Debug, PartialEq, Eq, Hash, PartialOrd, Ord)]
enum Target {
    Track(u64),
    New(TrackKind, u32),
}

enum Edit {
    Move { items: Vec<u64>, by: i64, to_tracks: Vec<(u64, Target)>, insert: bool, copy: bool },
    /// Each piece with its source tracks' targets, end to end from `at`.
    Clips { pieces: Vec<(Piece, Vec<(String, Target)>)>, at: i64, insert: bool },
}

struct Plan {
    label: String,
    /// (kind, which new one of its kind, its number)
    new_tracks: Vec<(TrackKind, u32, u32)>,
    edit: Edit,
    out_of_sync_before: BTreeSet<u64>,
}

fn letter(k: TrackKind) -> &'static str {
    k.letter()
}

/// The proposal for a want: (its key, the proposal, the edit to make or None when it
/// cannot go there). Pure: from what the drag began with.
fn plan(s: &Session, w: &Want) -> (String, Value, Option<Plan>) {
    let of = |k: TrackKind| s.lanes.iter().filter(|l| l.kind == k).collect::<Vec<_>>();
    let index = |l: &Lane| of(l.kind).iter().position(|x| x.id == l.id).unwrap_or(0) as i64;
    let lane = |id: u64| s.lanes.iter().find(|l| l.id == id);
    let mode = if w.insert { "insert" } else { "overwrite" };
    // The pointer's kind and its place among the tracks of that kind (past the last: as
    // many places on as it says).
    let pointer: Option<(TrackKind, i64)> = match lane(w.track) {
        Some(l) => Some((l.kind, index(l))),
        None => w.beyond_kind.filter(|_| w.beyond > 0).map(|k| (k, of(k).len() as i64 + w.beyond as i64 - 1)),
    };
    let target_of = |kind: TrackKind, i: i64| -> Target {
        let lanes = of(kind);
        if (i as usize) < lanes.len() { Target::Track(lanes[i as usize].id) } else { Target::New(kind, i as u32 - lanes.len() as u32 + 1) }
    };
    let invalid = |reason: String, key: String| {
        let v = json!({"valid": false, "reason": reason, "mode": mode, "items": [], "ripple": [], "new_tracks": [], "snap": null, "by": 0, "at": null});
        (key, v, None)
    };
    let Some((pkind, pidx)) = pointer else {
        return invalid("drop it on a track".into(), format!("none|{mode}"));
    };
    // The pieces' heads and tails, and how far in time they go.
    let (lo, hi, grab_kind_idx) = match &s.what {
        What::Items(items) => {
            let lo = items.iter().map(|i| i.2).min().unwrap_or(0);
            let hi = items.iter().map(|i| i.2 + i.3).max().unwrap_or(0);
            let g = lane(s.grab_track).or_else(|| items.first().and_then(|i| lane(i.1))).map(|l| (l.kind, index(l)));
            (lo, hi, g)
        }
        What::Clips(ps) => (0, ps.iter().map(|p| p.dur).sum(), None),
    };
    let mut by = match &s.what {
        What::Items(_) if w.hold_time => 0,
        What::Items(_) => w.at - s.grab,
        What::Clips(_) => (w.at - s.grab) - lo,
    };
    // Track steps (items): as many places as the pointer is from where it took hold, for
    // every piece of the kind taken hold of; the other kind's linked pieces stay on their
    // own tracks (picture moved up, its sound stays where it is).
    let mut step = 0i64;
    if let What::Items(items) = &s.what {
        let Some((gk, gi)) = grab_kind_idx else {
            return invalid("the track taken hold of is gone".into(), format!("gone|{mode}"));
        };
        if pkind != gk {
            let what = if gk == TrackKind::Video { "picture" } else { "sound" };
            let onto = if pkind == TrackKind::Video { "a picture" } else { "a sound" };
            return invalid(format!("{what} can't go on {onto} track"), format!("kind|{mode}|{}", w.track));
        }
        step = pidx - gi;
        // None below the first of its kind.
        let lowest = items.iter().filter_map(|i| lane(i.1)).filter(|l| l.kind == gk).map(index).min().unwrap_or(0);
        step = step.max(-lowest);
    }
    // Snapping: the dragged heads and tails to the nearest edge within reach.
    let mut snap = Value::Null;
    if w.snap && w.reach > 0 {
        let mut ends: Vec<(i64, &str)> = match &s.what {
            What::Items(items) => items.iter().flat_map(|i| [(i.2, "head"), (i.2 + i.3, "tail")]).collect(),
            What::Clips(_) => vec![(lo, "head"), (hi, "tail")],
        };
        ends.dedup();
        let mut targets: Vec<(i64, &str)> = s.edges.clone();
        if let Some(ph) = w.playhead {
            targets.push((ph, "playhead"));
        }
        if step != 0
            && let What::Items(items) = &s.what
        {
            targets.extend(items.iter().flat_map(|i| [(i.2, "where it was"), (i.2 + i.3, "where it was")]));
        }
        let mut best: Option<(i64, i64, &str, &str)> = None;
        for &(e, which) in &ends {
            for &(t, kind) in &targets {
                let d = t - (e + by);
                if d.abs() <= w.reach && best.is_none_or(|b| d.abs() < b.0.abs()) {
                    best = Some((d, t, kind, which));
                }
            }
        }
        if let Some((d, t, kind, which)) = best {
            by += d;
            snap = json!({"at": t, "to": kind, "edge": which});
        }
    }
    by = (by as f64 / s.frame as f64).round() as i64 * s.frame;
    by = by.max(-lo);
    let head = lo + by;
    let key = format!("{mode}|{by}|{step}|{}|{}", pkind == TrackKind::Video, pidx);
    let mut new_tracks: BTreeSet<(TrackKind, u32)> = BTreeSet::new();
    let mut targets_json = Vec::new();
    let mut receiving: BTreeSet<Target> = BTreeSet::new();
    let edit = match &s.what {
        What::Items(items) => {
            let mut to_tracks: BTreeMap<u64, Target> = BTreeMap::new();
            for &(item, track, start, dur) in items {
                let Some(l) = lane(track) else { continue };
                let t = target_of(l.kind, index(l) + if l.kind == pkind { step } else { 0 });
                if let Target::New(k, n) = &t {
                    new_tracks.insert((*k, *n));
                }
                receiving.insert(t.clone());
                to_tracks.insert(track, t.clone());
                targets_json.push(json!({"item": item, "from_track": track, "track": target_json(&t), "start": if w.insert { head + (start - lo) } else { start + by }, "dur": dur}));
            }
            Edit::Move {
                items: items.iter().map(|i| i.0).collect(),
                by,
                to_tracks: to_tracks.into_iter().filter(|(f, t)| *t != Target::Track(*f)).collect(),
                insert: w.insert,
                copy: s.duplicate,
            }
        }
        What::Clips(ps) => {
            let mut pieces = Vec::new();
            let mut at = head;
            for piece in ps {
                // The first source track of the pointer's kind onto the pointer's track;
                // every other track, picture and sound, as many tracks on from its own
                // number (dropped on V2: V1 to V2, A1 to A2), as a move steps them all.
                let kind_of = |n: &str| if n.starts_with('V') { TrackKind::Video } else { TrackKind::Audio };
                let num = |n: &str| n.get(1..).and_then(|d| d.parse::<i64>().ok()).unwrap_or(1);
                let Some(first) = piece.tracks.iter().filter(|n| kind_of(n) == pkind).map(|n| num(n)).min() else {
                    let has = if pkind == TrackKind::Video { "no picture to put on a picture track" } else { "no sound to put on a sound track" };
                    return invalid(format!("it has {has}"), format!("nokind|{mode}|{}", w.track));
                };
                let offset = pidx - (first - 1);
                let mut patch = Vec::new();
                for name in &piece.tracks {
                    let kind = kind_of(name);
                    let t = target_of(kind, (num(name) - 1 + offset).max(0));
                    if let Target::New(k, nn) = &t {
                        new_tracks.insert((*k, *nn));
                    }
                    receiving.insert(t.clone());
                    targets_json.push(json!({"clip": piece.object, "source_track": name, "track": target_json(&t), "start": at, "dur": piece.dur}));
                    patch.push((name.clone(), t));
                }
                pieces.push((piece.clone(), patch));
                at += piece.dur;
            }
            Edit::Clips { pieces, at: head, insert: w.insert }
        }
    };
    // New tracks are made in order, none skipped (the second new one needs the first),
    // numbered on from the highest of their kind.
    let mut fill: BTreeSet<(TrackKind, u32)> = BTreeSet::new();
    for &(k, n) in &new_tracks {
        for m in 1..=n {
            fill.insert((k, m));
        }
    }
    let top = |k: TrackKind| of(k).iter().map(|l| l.number).max().unwrap_or(0);
    // Locked tracks a piece would land on, or leave: refused before trying.
    let landing_locked = receiving.iter().find_map(|t| match t {
        Target::Track(id) => lane(*id).filter(|l| l.locked),
        _ => None,
    });
    let leaving_locked = match &s.what {
        What::Items(items) if !s.duplicate => items.iter().filter_map(|i| lane(i.1)).find(|l| l.locked),
        _ => None,
    };
    // What moves along with an insert: the tracks it lands on, and every other track
    // the sync lock holds (the engine refuses one that is locked and has media after).
    let ripple: Vec<Value> = if w.insert {
        let mut r: BTreeSet<u64> = receiving.iter().filter_map(|t| if let Target::Track(id) = t { Some(*id) } else { None }).collect();
        r.extend(s.lanes.iter().filter(|l| l.sync_locked).map(|l| l.id));
        r.into_iter().map(Value::from).collect()
    } else {
        Vec::new()
    };
    let count = match &s.what {
        What::Items(items) => items.len(),
        What::Clips(ps) => ps.len(),
    };
    let noun = match &s.what {
        What::Items(_) => "piece",
        What::Clips(ps) if ps.iter().all(|p| p.sequence) => "sequence",
        What::Clips(_) => "clip",
    };
    let label = match (&s.what, s.duplicate, w.insert) {
        (What::Items(_), true, false) => txn!("Duplicate {n} piece by overwrite", "Duplicate {n} pieces by overwrite", count),
        (What::Items(_), true, true) => txn!("Duplicate {n} piece by insert", "Duplicate {n} pieces by insert", count),
        (What::Items(_), false, false) => txn!("Move {n} piece by overwrite", "Move {n} pieces by overwrite", count),
        (What::Items(_), false, true) => txn!("Move {n} piece by insert", "Move {n} pieces by insert", count),
        (What::Clips(_), _, false) if noun == "sequence" => txn!("Overwrite {n} sequence", "Overwrite {n} sequences", count),
        (What::Clips(_), _, false) => txn!("Overwrite {n} clip", "Overwrite {n} clips", count),
        (What::Clips(_), _, true) if noun == "sequence" => txn!("Insert {n} sequence", "Insert {n} sequences", count),
        (What::Clips(_), _, true) => txn!("Insert {n} clip", "Insert {n} clips", count),
    }
    .shown();
    let mut v = json!({
        "valid": true, "reason": "", "mode": mode, "label": label, "by": by, "at": head, "dur": hi - lo,
        "track_step": step, "items": targets_json, "ripple": ripple,
        "new_tracks": fill.iter().map(|(k, n)| json!({"kind": kind_word(*k), "number": top(*k) + n, "name": format!("{}{}", letter(*k), top(*k) + n)})).collect::<Vec<_>>(),
        "snap": snap, "warnings": [], "sync_breaks": [], "placed": [],
    });
    if let Some(l) = landing_locked.or(leaving_locked) {
        v["valid"] = false.into();
        v["reason"] = format!("{} is locked: unlock it to change it", l.name).into();
        return (key, v, None);
    }
    // An insert would push every sync-locked track with something after where it lands:
    // a locked one can't move, so the drop is refused, saying so
    // (the reason given before the drop), rather than leaving it out of step.
    if w.insert
        && let Some(l) = s.lanes.iter().find(|l| l.locked && l.sync_locked && l.end > head && !receiving.contains(&Target::Track(l.id)))
    {
        v["valid"] = false.into();
        v["reason"] = format!("{} is locked: inserting here would push what is on it. Unlock it, or drop by overwrite", l.name).into();
        return (key, v, None);
    }
    let out_of_sync_before = s.out_of_sync.clone();
    let new_tracks = fill.into_iter().map(|(k, n)| (k, n, top(k) + n)).collect();
    (key, v, Some(Plan { label, new_tracks, edit, out_of_sync_before }))
}

fn target_json(t: &Target) -> Value {
    match t {
        Target::Track(id) => json!(id),
        Target::New(k, n) => json!(format!("new {} {n}", kind_word(*k))),
    }
}

/// A track kind in words, as the drag's JSON says it.
fn kind_word(k: TrackKind) -> &'static str {
    match k {
        TrackKind::Video => "video",
        TrackKind::Audio => "audio",
        TrackKind::Caption => "caption",
    }
}
