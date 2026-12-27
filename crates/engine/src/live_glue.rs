//! Live passes, takes and stepping for multicam groups (docs/sync-multicam-spec.md,
//! "Editing with groups"; docs/engine.md "Live passes and takes").
//!
//! A live pass is an open transaction: each RecordSwitch cuts and switches at once (so
//! the timeline shows it as it plays), moved back by the latency offset; EndLivePass keeps
//! the pass as a take (an `editbrain.mc_take` object: its sequence, scope, punch-in and
//! events) and commits it, one undo step, or drops it. A punch-in cuts the multicam pieces
//! at its edges first, so switches inside it stop there and nothing outside changes. A
//! take is a list of (time, angle, scope) events, so it can be applied again over any
//! range (ApplyTake, in editing.rs) and compared with another (TakesQuery's diff). StepAngle opens a
//! preview of the next or previous angle with coverage under a piece, kept with Commit
//! and dropped with Abort.

use text::tx;
use anyhow::{Context, Result, ensure};
use api::v1;
use serde_json::{Value, json};

use super::Controller;

pub const TAKE: &str = "editbrain.mc_take";
/// The latency offset, frames: live switches land that much earlier (SetPreference).
pub const LATENCY: &str = "multicam.latency_frames";

/// A live pass under way.
pub struct LivePass {
    pub sequence: u64,
    pub scope: String,
    pub from: i64,
    pub punch: Option<(i64, i64)>,
    pub events: Vec<(i64, String, String)>,
    pub latency: i64,
    pub label: String,
}

/// What a take makes: from its events, each angle from its switch until the next (or
/// `stop`), within [from, stop): (start, end, angle, scope) runs.
pub fn take_runs(events: &[(i64, String, String)], from: i64, stop: i64) -> Vec<(i64, i64, String, String)> {
    let mut ev: Vec<&(i64, String, String)> = events.iter().filter(|e| e.0 < stop).collect();
    ev.sort_by_key(|e| e.0);
    let mut out: Vec<(i64, i64, String, String)> = Vec::new();
    for (k, e) in ev.iter().enumerate() {
        let a = e.0.max(from);
        let b = ev.get(k + 1).map_or(stop, |n| n.0.min(stop));
        if b > a {
            out.push((a, b, e.1.clone(), e.2.clone()));
        }
    }
    out
}

/// A sequence's end, flicks.
fn sequence_end(p: &timeline::Project, seq: u64) -> i64 {
    p.sequence(seq).map(|s| s.tracks.iter().flat_map(|t| t.items.iter().map(|i| i.end())).max().unwrap_or(0)).unwrap_or(0)
}

impl Controller {
    /// The record playhead in sequence `seq`'s time, if it plays that sequence.
    fn playhead_in(&self, seq: u64) -> Option<i64> {
        let s = self.session.as_ref().filter(|s| s.sequence == Some(seq))?;
        let ff = 705_600_000 * s.rate.den / s.rate.num.max(1);
        Some(s.transport.shown_frame() * ff)
    }

    fn frame_of(&mut self, seq: u64) -> Result<i64> {
        let r = self.editing.model()?.sequence(seq)?.rate;
        Ok(705_600_000 * r.1 / r.0.max(1))
    }

    pub(super) fn begin_live_pass(&mut self, x: &v1::BeginLivePass) -> Result<Value> {
        ensure!(self.live.is_none(), tx!("a live pass is under way: end it first"));
        self.editing.model()?.sequence(x.sequence)?;
        let scope = if x.scope.is_empty() { "video".to_string() } else { x.scope.clone() };
        let latency = self.preferences.get(LATENCY).get(LATENCY).and_then(|v| v.trim().parse::<f64>().ok()).unwrap_or(0.0).round() as i64;
        let n = self.editing.model()?.objects.values().filter(|o| o.kind == TAKE && matches!(o.props.get("editbrain.take_of"), Some(timeline::Value::Int(s)) if *s as u64 == x.sequence)).count();
        let label = if x.label.is_empty() { tx!("Take {n}", n = n + 1).shown() } else { x.label.clone() };
        let punch = x.punch_out.filter(|&o| x.punch_in.is_some_and(|i| o > i)).map(|o| (x.punch_in.unwrap(), o));
        self.command_kind(0, 0, v1::command::Kind::Begin(v1::BeginTransaction { label: tx!("live pass: {label}").shown(), preview: false }))?;
        let from = x.from.or_else(|| self.playhead_in(x.sequence)).unwrap_or(0);
        self.live = Some(LivePass { sequence: x.sequence, scope, from, punch, events: Vec::new(), latency, label: label.clone() });
        Ok(json!({"take": label, "from": from, "punch": punch.map(|(a, b)| [a, b]), "latency_frames": latency}))
    }

    pub(super) fn record_switch(&mut self, x: &v1::RecordSwitch) -> Result<Value> {
        // The first switch of a pass begins it, when it says on which sequence.
        let begun = match (self.live.is_none(), x.sequence) {
            (true, seq) if seq != 0 => Some(self.begin_live_pass(&v1::BeginLivePass { sequence: seq, scope: x.scope.clone(), ..Default::default() })?),
            _ => None,
        };
        let mut said = self.record_switch_in_pass(x)?;
        if let Some(pass) = begun {
            said["pass"] = pass;
        }
        Ok(said)
    }

    fn record_switch_in_pass(&mut self, x: &v1::RecordSwitch) -> Result<Value> {
        let (seq, scope0, latency, punch) = {
            let l = self.live.as_ref().context(tx!("no live pass under way: BeginLivePass first"))?;
            (l.sequence, l.scope.clone(), l.latency, l.punch)
        };
        let frame = self.frame_of(seq)?;
        let pressed = match x.time {
            Some(t) => t,
            None => self.playhead_in(seq).context(tx!("the record monitor isn't playing the pass's sequence: give the time"))?,
        };
        // Moved back by the latency, onto the sequence's frame grid.
        let at = ((pressed - latency * frame).max(0) / frame) * frame;
        let scope = if x.scope.is_empty() { scope0 } else { x.scope.clone() };
        let inside = punch.is_none_or(|(a, b)| at >= a && at < b);
        // Shown as it plays: this angle from here to the punch-out (or the end), the next
        // switch taking over where it falls; laid down exactly when the pass ends.
        let limit = punch.map(|p| p.1).unwrap_or_else(|| self.editing.model().map(|p| sequence_end(p, seq)).unwrap_or(at + frame));
        let applied = if inside && limit > at {
            let k = v1::command::Kind::SwitchRange(v1::SwitchRange { sequence: seq, from: at, to: limit, angle: x.angle.clone(), scope: scope.clone(), label: String::new() });
            self.command_kind(0, 0, k).map_err(|e| e.context(tx!("switching to {angle} at frame {frame}", angle = x.angle, frame = at / frame)))?;
            true
        } else {
            false
        };
        self.live.as_mut().expect("checked").events.push((at, x.angle.clone(), scope.clone()));
        Ok(json!({"at": at, "applied": applied, "why": if applied { "" } else { "outside the punch-in" }}))
    }

    pub(super) fn end_live_pass(&mut self, x: &v1::EndLivePass) -> Result<(u64, Value)> {
        let l = self.live.take().context(tx!("no live pass under way"))?;
        // Where it stopped: as said, else the playhead, else the end; within a punch-in.
        let stop = x.at.or_else(|| self.playhead_in(l.sequence)).unwrap_or_else(|| self.editing.model().map(|p| sequence_end(p, l.sequence)).unwrap_or(0));
        let (from, stop) = match l.punch {
            Some((a, b)) => (a, b),
            None => (l.from, stop.max(l.from)),
        };
        // What it showed while playing is undone either way; kept, it is laid down exactly.
        self.command_kind(0, 0, v1::command::Kind::Abort(v1::AbortTransaction::default()))?;
        if !x.keep {
            return Ok((0, json!({"kept": false})));
        }
        let runs = take_runs(&l.events, from, stop);
        let events: Vec<Value> = l.events.iter().map(|(t, a, s)| json!({"t": t, "angle": a, "scope": s})).collect();
        let props = json!({
            "editbrain.name": l.label, "editbrain.take_of": l.sequence, "editbrain.scope": l.scope, "editbrain.from": from, "editbrain.stop": stop,
            "editbrain.punch": l.punch.map(|(a, b)| json!([a, b])), "editbrain.events": events,
        });
        self.command_kind(0, 0, v1::command::Kind::Begin(v1::BeginTransaction { label: tx!("live pass: {label}", label = l.label).shown(), preview: false }))?;
        let r = (|| -> Result<u64> {
            for (a, b, angle, scope) in &runs {
                self.command_kind(0, 0, v1::command::Kind::SwitchRange(v1::SwitchRange { sequence: l.sequence, from: *a, to: *b, angle: angle.clone(), scope: scope.clone(), label: String::new() }))?;
            }
            Ok(self.command_kind(0, 0, v1::command::Kind::AddObject(v1::AddObject { kind: TAKE.into(), props_json: props.to_string(), label: String::new() }))?.0)
        })();
        match r {
            Ok(take) => {
                self.command_kind(0, 0, v1::command::Kind::Commit(v1::CommitTransaction {}))?;
                Ok((take, json!({"kept": true, "take": take, "events": l.events.len(), "from": from, "stop": stop, "runs": runs.len()})))
            }
            Err(e) => {
                let _ = self.command_kind(0, 0, v1::command::Kind::Abort(v1::AbortTransaction::default()));
                Err(e)
            }
        }
    }

    /// Takes of a sequence, and where two differ.
    pub(super) fn takes(&mut self, q: &v1::TakesQuery) -> Result<Value> {
        let p = self.editing.model()?;
        let mut takes = Vec::new();
        for o in p.objects.values().filter(|o| o.kind == TAKE) {
            let j = serde_json::to_value(&o.props)?;
            if q.sequence != 0 && j["editbrain.take_of"].as_u64() != Some(q.sequence) {
                continue;
            }
            takes.push(json!({"id": o.id, "name": j["editbrain.name"], "sequence": j["editbrain.take_of"], "scope": j["editbrain.scope"],
                              "from": j["editbrain.from"], "stop": j["editbrain.stop"], "punch": j["editbrain.punch"], "events": j["editbrain.events"]}));
        }
        // Where takes a and b differ: each one's angle over time, from its events.
        let mut diff = Vec::new();
        if q.a != 0 && q.b != 0 {
            // Each take's runs (what it lays down); compared only where both lay one down.
            let runs = |id: u64| -> Vec<(i64, i64, String)> {
                let Some(t) = takes.iter().find(|t| t["id"].as_u64() == Some(id)) else { return Vec::new() };
                let ev: Vec<(i64, String, String)> = t["events"]
                    .as_array()
                    .into_iter()
                    .flatten()
                    .filter_map(|e| Some((e["t"].as_i64()?, e["angle"].as_str()?.to_string(), String::new())))
                    .collect();
                let (from, stop) = match t["punch"].as_array() {
                    Some(p) if p.len() == 2 => (p[0].as_i64().unwrap_or(0), p[1].as_i64().unwrap_or(i64::MAX)),
                    _ => (t["from"].as_i64().unwrap_or(0), i64::MAX / 2),
                };
                take_runs(&ev, from, stop).into_iter().map(|r| (r.0, r.1, r.2)).collect()
            };
            let (ra, rb) = (runs(q.a), runs(q.b));
            let mut cuts: Vec<i64> = ra.iter().chain(rb.iter()).flat_map(|r| [r.0, r.1]).collect();
            cuts.sort();
            cuts.dedup();
            let at = |r: &[(i64, i64, String)], t: i64| r.iter().find(|x| x.0 <= t && t < x.1).map(|x| x.2.clone());
            for (k, &t) in cuts.iter().enumerate() {
                let (Some(x), Some(y)) = (at(&ra, t), at(&rb, t)) else { continue };
                if x != y {
                    let end = cuts.get(k + 1).copied();
                    match diff.last_mut() {
                        Some(Value::Object(m)) if m.get("to").and_then(Value::as_i64) == Some(t) && m["a"] == x && m["b"] == y => {
                            m.insert("to".into(), json!(end));
                        }
                        _ => diff.push(json!({"from": t, "to": end, "a": x, "b": y})),
                    }
                }
            }
        }
        Ok(json!({"takes": takes, "diff": diff}))
    }

    /// The next (`delta` 1) or previous (-1) angle in tile order with coverage under item
    /// `item`'s piece, opened as a preview of the switch (Commit keeps it, Abort drops it).
    pub(super) fn step_angle(&mut self, x: &v1::StepAngle) -> Result<Value> {
        let p = self.editing.model()?.clone();
        let (_, item) = p.item(x.item)?;
        let item = item.clone();
        let timeline::Source::Clip { clip: mc, track } = &item.source else { anyhow::bail!(tx!("item {item} plays no multicam", item = x.item)) };
        ensure!(p.is_multicam(*mc), tx!("item {item} plays no multicam", item = x.item));
        let angles = p.angles(*mc)?;
        let now = match item.props.get(timeline::multicam::ANGLE) {
            Some(timeline::Value::Text(t)) => t.clone(),
            _ => match p.objects[mc].props.get(timeline::multicam::DEFAULT_ANGLE) {
                Some(timeline::Value::Text(t)) => t.clone(),
                _ => angles.first().map(|a| a.name.clone()).unwrap_or_default(),
            },
        };
        let k = angles.iter().position(|a| a.name == now).unwrap_or(0) as i64;
        let n = angles.len() as i64;
        let mut skipped = Vec::new();
        let mut pick = None;
        for step in 1..n {
            let dir = if x.delta < 0 { -1 } else { 1 };
            let a = &angles[(k + step * dir).rem_euclid(n) as usize];
            // Coverage: the angle has the track, and its clip has media at the piece's start.
            let (c, off) = p.angle_at(*mc, a, item.source_in)?;
            let has_track = p.clip_tracks(c).map(|ts| ts.iter().any(|t| &t.name == track)).unwrap_or(false);
            let clip_t = item.source_in + off;
            let len = p.clip_tracks(c).ok().and_then(|ts| ts.first().cloned()).map(|t| -> i64 {
                if let Ok(cl) = self.media.clip(&t.media) {
                    cl.frames() * 705_600_000 * cl.rate.den / cl.rate.num.max(1)
                } else if let Ok(au) = self.media.audio(&t.media) {
                    au.tracks.first().map_or(0, |t| t.samples as i64 * 705_600_000 / 48_000)
                } else {
                    0
                }
            });
            if has_track && clip_t >= 0 && len.is_some_and(|l| clip_t < l) {
                pick = Some(a.name.clone());
                break;
            }
            skipped.push(a.name.clone());
        }
        let to = pick.context(tx!("no other angle has anything under this piece"))?;
        self.command_kind(0, 0, v1::command::Kind::Begin(v1::BeginTransaction { label: tx!("switch to angle {to}").shown(), preview: true }))?;
        if let Err(e) = self.command_kind(0, 0, v1::command::Kind::SwitchAngle(v1::SwitchAngle { item: x.item, angle: to.clone(), at: None, label: String::new() })) {
            let _ = self.command_kind(0, 0, v1::command::Kind::Abort(v1::AbortTransaction::default()));
            return Err(e);
        }
        Ok(json!({"preview": to, "from": now, "skipped": skipped}))
    }
}
