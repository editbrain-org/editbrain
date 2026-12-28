//! Mixer automation (docs/audio-engine.md, Automation): a sound track's level, pan and
//! place in a surround mix written as its own keys (in the sequence's time) from a
//! control's moves while the record monitor plays, the way a mixing desk does; and
//! keyframes reduced to the few their shape needs.
//!
//! A track's mode is a view value of its sequence (`playback::AUTOMATION`, read when
//! absent): Off leaves its keys out of what plays; Read plays them; Touch writes while a
//! control is held and glides back to the keys in `GLIDE` when it is let go; Latch
//! writes on from where it was let go until playback stops; Write replaces everything
//! played over by the control's value, held or not.
//!
//! A pass (RecordAutomation) is held here: a client says a control is held, where it is
//! as it moves, and that it is let go; the engine takes the control's value at its own
//! record playhead as it plays (or at the times the client gives), shows the keys so far
//! in a preview so that they are heard, and keeps the whole pass as one undo step when
//! playback stops. With In and Out marked on the sequence, writing stays between them.
//! Stopped, a control moved on a track that has keys sets the one key at the playhead.

use text::tx;
use std::collections::{BTreeMap, BTreeSet};
use std::time::Instant;

use anyhow::{Result, anyhow, bail, ensure};
use serde_json::{Value, json};
use timeline::keys::{Curve, Key, Keys};
use timeline::time::FLICKS_PER_SECOND;

use super::{Controller, v1};

/// After letting go, back to the keys in a quarter second.
pub const GLIDE: i64 = FLICKS_PER_SECOND / 4;
/// While writing, what plays next follows the control this far on.
pub const AHEAD: i64 = FLICKS_PER_SECOND * 3 / 20;
/// The preference: how hard what is recorded is reduced ("light", "medium", "heavy").
pub const REDUCE: &str = "audio.automation_reduce";
/// dB a reduced level may stray at full level (medium), growing to `QUIET_TOL` by
/// `QUIET_DB`, where little is heard.
const LEVEL_TOL: f64 = 0.75;
const QUIET_TOL: f64 = 6.0;
const LOUD_DB: f64 = -12.0;
const QUIET_DB: f64 = -60.0;
/// Recorded points are averaged over 100 ms: the hand's wobble.
pub const SMOOTH: i64 = FLICKS_PER_SECOND / 10;
/// On a slope, a line as near as 50 ms (medium) is as good as exact.
const TIME_TOL: i64 = FLICKS_PER_SECOND / 20;
/// Keys no nearer than this unless the move turns there.
const MIN_GAP: i64 = FLICKS_PER_SECOND / 8;
/// What a track's controls write.
pub const SETTINGS: [&str; 5] = ["level", "pan", "pan_depth", "pan_center", "lfe"];
/// How often the keys so far are shown while a pass plays.
const SEND_EVERY_MS: u128 = 100;

/// A recorded point: when, and the value (one number for each part).
pub type Point = (i64, Vec<f64>);

/// How hard a strength reduces: the tolerances times this. None: not a strength.
pub fn strength(name: &str) -> Option<f64> {
    match name {
        "light" => Some(0.5),
        "medium" => Some(1.0),
        "heavy" => Some(2.0),
        _ => None,
    }
}

/// How far a reduced line may stray from value `v` of setting `name`: level more the
/// quieter it is, a place a fixed share of its travel, anything else a share of its
/// keys' `span`.
pub fn tolerance(name: &str, v: f64, k: f64, span: f64) -> f64 {
    match name {
        "level" => {
            let db = v.clamp(QUIET_DB, LOUD_DB);
            let f = (LOUD_DB - db) / (LOUD_DB - QUIET_DB); // 0 loud, 1 quiet
            k * (LEVEL_TOL + (QUIET_TOL - LEVEL_TOL) * f)
        }
        "pan" | "pan_depth" | "pan_center" | "lfe" => k * 0.03,
        _ => k * 0.01 * if span == 0.0 { 1.0 } else { span },
    }
}

/// Points in time order, one at a time (the last given at a time kept).
fn ordered(points: &[Point]) -> Vec<Point> {
    let by: BTreeMap<i64, Vec<f64>> = points.iter().cloned().collect();
    by.into_iter().collect()
}

fn lerp(a: &[f64], b: &[f64], f: f64) -> Vec<f64> {
    a.iter().zip(b).map(|(x, y)| x + (y - x) * f).collect()
}

/// Recorded points averaged over `window` around each, the first and last as they were.
pub fn smooth(points: &[Point], window: i64) -> Vec<Point> {
    let pts = ordered(points);
    if pts.len() <= 2 || window <= 0 {
        return pts;
    }
    let mut out = vec![pts[0].clone()];
    for (t, v) in &pts[1..pts.len() - 1] {
        let near: Vec<&Vec<f64>> = pts.iter().filter(|(u, _)| ((u - t).abs() as f64) <= window as f64 / 2.0).map(|(_, v)| v).collect();
        let mean = (0..v.len()).map(|p| near.iter().map(|n| n[p]).sum::<f64>() / near.len() as f64).collect();
        out.push((*t, mean));
    }
    out.push(pts[pts.len() - 1].clone());
    out
}

/// How far over the points between `a` and `b` lie from the line a-b (1: at the
/// tolerance), and the worst's index (None: none between, or all on the line). Measured
/// square to the line with time in units of the time tolerance and value in units of
/// the value's: a point on a steep slope a frame or two from the line is near it, though
/// its value differs a lot.
pub fn fits(pts: &[Point], a: usize, b: usize, name: &str, k: f64, span: f64, slack: f64) -> (f64, Option<usize>) {
    let ((t0, v0), (t1, v1)) = (&pts[a], &pts[b]);
    let (mut worst, mut at) = (0.0, None);
    for (i, (t, v)) in pts.iter().enumerate().take(b).skip(a + 1) {
        let line = if t1 != t0 { lerp(v0, v1, (t - t0) as f64 / (t1 - t0) as f64) } else { v0.clone() };
        let loud = if name == "level" { v[0].max(line[0]) } else { 0.0 };
        let tol = tolerance(name, loud, k, span) * slack;
        let tt = TIME_TOL as f64 * k * slack;
        let mut over: f64 = 0.0;
        for p in 0..v.len().min(v0.len()).min(v1.len()) {
            let (dx, dy) = ((t1 - t0) as f64 / tt, (v1[p] - v0[p]) / tol);
            let (px, py) = ((t - t0) as f64 / tt, (v[p] - v0[p]) / tol);
            let length = dx.hypot(dy);
            over = over.max(if length != 0.0 { (dx * py - dy * px).abs() / length } else { px.hypot(py) });
        }
        if over > worst {
            (worst, at) = (over, Some(i));
        }
    }
    (worst, at)
}

/// Points as the few keys their shape needs: smoothed (`smoothing`: recorded moves), then
/// only those kept that the lines between the others stray from by more than the
/// tolerance (`fits`), then keys nearer than `MIN_GAP` dropped where the line without
/// them still fits at twice the tolerance. The first and last are kept.
pub fn reduce(points: &[Point], name: &str, k: f64, smoothing: bool) -> Vec<Point> {
    let pts = if smoothing { smooth(points, SMOOTH) } else { ordered(points) };
    if pts.len() <= 2 {
        return pts;
    }
    let flat = || pts.iter().flat_map(|(_, v)| v.iter().copied());
    let span = flat().fold(f64::MIN, f64::max) - flat().fold(f64::MAX, f64::min);
    let span = if span == 0.0 { 1.0 } else { span };
    let mut keep: BTreeSet<usize> = [0, pts.len() - 1].into();
    let mut stack = vec![(0, pts.len() - 1)];
    while let Some((a, b)) = stack.pop() {
        if let (worst, Some(at)) = fits(&pts, a, b, name, k, span, 1.0)
            && worst > 1.0
        {
            keep.insert(at);
            stack.push((a, at));
            stack.push((at, b));
        }
    }
    let mut kept: Vec<usize> = keep.into_iter().collect();
    let mut changed = true;
    while changed && kept.len() > 2 {
        changed = false;
        for j in 1..kept.len() - 1 {
            let near = (pts[kept[j]].0 - pts[kept[j - 1]].0).min(pts[kept[j + 1]].0 - pts[kept[j]].0);
            if near < MIN_GAP && fits(&pts, kept[j - 1], kept[j + 1], name, k, span, 2.0).0 <= 1.0 {
                kept.remove(j);
                changed = true;
                break;
            }
        }
    }
    kept.into_iter().map(|i| pts[i].clone()).collect()
}

/// A setting's keys reduced (no smoothing: they are keys already), those from `lo` to
/// `hi` only where given (the ends of that stretch kept); each kept key as it was (its
/// way of moving and its slopes).
pub fn reduce_keys(curve: &Curve, name: &str, k: f64, lo: Option<i64>, hi: Option<i64>) -> Curve {
    let inside = |key: &Key| lo.is_none_or(|lo| key.at >= lo) && hi.is_none_or(|hi| key.at <= hi);
    let points: Vec<Point> = curve.keys.iter().filter(|key| inside(key)).map(|key| (key.at, key.value.clone())).collect();
    if points.len() <= 2 {
        return curve.clone();
    }
    let kept: BTreeSet<i64> = reduce(&points, name, k, false).into_iter().map(|(t, _)| t).collect();
    Curve { keys: curve.keys.iter().filter(|key| !inside(key) || kept.contains(&key.at)).cloned().collect() }
}

/// A stretch a control wrote: from `start` to `end` (None while it still writes), the
/// control's value at each moment, and whether it glides back to the keys after its end.
#[derive(Clone, Debug, PartialEq)]
pub struct Segment {
    pub start: i64,
    pub end: Option<i64>,
    pub points: Vec<(i64, f64)>,
    pub glide: bool,
}

/// One setting's keys after a pass: `original` (the keys when the pass began) with each
/// segment's stretch replaced by its recorded points, reduced. A finished segment that
/// glides goes back to the original keys `GLIDE` after its end (`base`: what it glides
/// back to where there were no keys). While one still writes (`now`, the playhead, and
/// `live`, the control's value), a key `AHEAD` of the playhead carries that value into
/// what plays next.
pub fn merged(original: &Curve, segments: &[Segment], name: &str, now: Option<i64>, live: Option<f64>, base: Option<f64>, k: f64) -> Curve {
    let mut out = original.clone();
    for seg in segments {
        let mut pts: Vec<Point> = seg.points.iter().map(|(t, v)| (*t, vec![*v])).collect();
        if seg.end.is_none()
            && let (Some(now), Some(live)) = (now, live)
        {
            pts.push((now + AHEAD, vec![live]));
        }
        if pts.is_empty() {
            continue;
        }
        let mut pts = if seg.end.is_some() { reduce(&pts, name, k, true) } else { ordered(&pts) };
        let start = seg.start.min(pts[0].0);
        let mut end = pts[pts.len() - 1].0.max(seg.end.unwrap_or(0));
        if seg.end.is_some() && seg.glide {
            let back_at = end + GLIDE;
            if let Some(v) = original.value_at(back_at).map(|v| v[0]).or(base) {
                pts.push((back_at, vec![v]));
                end = back_at;
            }
        }
        out.keys.retain(|key| !(start <= key.at && key.at <= end));
        for (t, v) in pts {
            out.set(t, vec![(v[0] * 1000.0).round() / 1000.0]);
        }
    }
    out
}

/// Whether time `at` is where a pass may write: between In and Out when marked.
pub fn within(at: i64, marks: (Option<i64>, Option<i64>)) -> bool {
    marks.0.is_none_or(|a| at >= a) && marks.1.is_none_or(|b| at < b)
}

/// A control: a track's setting.
type Control = (u64, String);

/// A pass being recorded.
pub struct Pass {
    pub sequence: u64,
    /// The connection whose pass it is: its preview, seen and heard as it goes.
    client: u64,
    /// The record monitor played when it began (or its times are the client's): stretches
    /// are written. Stopped, the pass sets one key at the playhead.
    moving: bool,
    /// Its times are the client's own, not the record playhead's.
    timed: bool,
    /// The last time it was at.
    at: i64,
    segments: BTreeMap<Control, Vec<Segment>>,
    /// Each written track's keys when the pass began.
    original: BTreeMap<u64, Keys>,
    /// Each control's value when it began to write: what it glides back to with no keys.
    base: BTreeMap<Control, f64>,
    held: BTreeSet<Control>,
    /// Let go before the In on Latch: written from the In on.
    latched: BTreeSet<Control>,
    /// Controls on a track in Write whose value is known: written while it plays.
    write: BTreeSet<Control>,
    /// Each control's value now.
    live: BTreeMap<Control, f64>,
    k: f64,
    /// The preview is open: its label was made from the tracks written then.
    open: bool,
    sent: Instant,
}

impl Pass {
    fn writing(&self, c: &Control) -> bool {
        self.segments.get(c).is_some_and(|s| s.iter().any(|s| s.end.is_none()))
    }

    fn json(&self) -> Value {
        let list = |s: &BTreeSet<Control>| s.iter().map(|(t, n)| json!([t, n])).collect::<Vec<_>>();
        let writing: Vec<Value> = self.segments.keys().filter(|c| self.writing(c)).map(|(t, n)| json!([t, n])).collect();
        json!({"sequence": self.sequence, "moving": self.moving, "timed": self.timed, "held": list(&self.held), "latched": list(&self.latched), "writing": writing})
    }
}

impl Controller {
    fn automation_mode(&self, seq: u64, track: u64) -> String {
        let m = self.editing.view_value(seq, crate::playback::AUTOMATION).and_then(|v| v.get(track.to_string()).and_then(|m| m.as_str().map(str::to_owned)));
        m.filter(|m| ["off", "read", "touch", "latch", "write"].contains(&m.as_str())).unwrap_or_else(|| "read".into())
    }

    fn automation_marks(&self, seq: u64) -> (Option<i64>, Option<i64>) {
        let mark = |key: &str| self.editing.view_value(seq, key).and_then(|v| v.as_i64());
        (mark(crate::editing::MARK_IN), mark(crate::editing::MARK_OUT))
    }

    /// Whether the record monitor plays `seq`.
    fn record_plays(&self, seq: u64) -> bool {
        let s = if self.active == v1::MonitorRole::Record { self.session.as_ref() } else { self.parked.session.as_ref() };
        s.is_some_and(|s| s.sequence == Some(seq) && matches!(s.transport.motion(), transport::Motion::Playing { num, .. } if num != 0))
    }

    /// GetAutomation's answer, and RecordAutomation's result: the pass, if one is on.
    pub(super) fn automation_json(&mut self) -> Value {
        let said = std::mem::take(&mut self.automation_said);
        match &self.automation {
            Some(p) => {
                let mut j = p.json();
                j["pass"] = json!(true);
                j["said"] = json!(said);
                j
            }
            None => json!({"pass": false, "said": said}),
        }
    }

    /// RecordAutomation: a step of a pass.
    pub(super) fn record_automation(&mut self, r: &v1::RecordAutomation) -> Result<(u64, String)> {
        let seq = self.sequence_into(r.sequence)?;
        if let Some(p) = self.automation.as_ref().filter(|p| p.client != self.editing.client) {
            // Another connection's pass: one with keys in a preview is theirs to finish; one
            // left held with nothing playing is over.
            ensure!(!p.open, tx!("another connection is recording an automation pass"));
            self.automation = None;
        }
        ensure!(self.automation.as_ref().is_none_or(|p| p.sequence == seq), tx!("a pass is being recorded on another sequence"));
        let mut refused: Vec<Value> = Vec::new();
        for c in &r.controls {
            ensure!(SETTINGS.contains(&c.setting.as_str()), tx!("automation writes a track's {settings}, not {setting:?}", settings = SETTINGS.join(", "), setting = c.setting));
            let p = self.editing.model()?;
            let t = p.track(c.track).map_err(|_| anyhow!(tx!("{track} is not a track", track = c.track)))?;
            ensure!(p.track_sequence(c.track)? == seq && t.kind == timeline::TrackKind::Audio, tx!("{track} is not a sound track of the sequence", track = c.track));
            ensure!(c.value.is_none_or(f64::is_finite), tx!("a control's value is a number"));
        }
        let playhead = self.record_playhead(seq);
        let out = match r.step.as_str() {
            "touch" => self.automation_touch(seq, r, playhead, &mut refused),
            "values" => self.automation_values(seq, r, playhead, &mut refused),
            "release" => self.automation_release(seq, r, playhead),
            "end" => {
                let at = self.automation.as_ref().map(|p| r.at.unwrap_or(if p.timed { p.at } else { playhead }));
                at.map_or(Ok(()), |at| self.automation_end(at))
            }
            s => bail!(tx!("step is \"touch\", \"values\", \"release\" or \"end\", not {s:?}")),
        };
        if let Err(e) = out {
            self.automation_drop();
            return Err(e);
        }
        let mut j = self.automation_json();
        j["refused"] = json!(refused);
        let marks = self.automation_marks(seq);
        let at = r.at.unwrap_or(playhead);
        j["outside"] = match marks {
            _ if within(at, marks) => Value::Null,
            (Some(a), _) if at < a => json!("before_in"),
            _ => json!("past_out"),
        };
        Ok((0, j.to_string()))
    }

    /// The pass a step joins, begun if there is none.
    fn automation_pass(&mut self, seq: u64, timed: bool) -> &mut Pass {
        let moving = timed || self.record_plays(seq);
        let k = strength(&self.preference_choice(REDUCE, &["light", "medium", "heavy"], "medium")).unwrap_or(1.0);
        let client = self.editing.client;
        let at = self.record_playhead(seq);
        self.automation.get_or_insert_with(|| Pass {
            sequence: seq,
            client,
            moving,
            timed,
            at,
            segments: BTreeMap::new(),
            original: BTreeMap::new(),
            base: BTreeMap::new(),
            held: BTreeSet::new(),
            latched: BTreeSet::new(),
            write: BTreeSet::new(),
            live: BTreeMap::new(),
            k,
            open: false,
            sent: Instant::now(),
        })
    }

    /// Whether a control writes its track's keys rather than its one level: its mode not
    /// Off, and playing in a mode that writes, or stopped on a track that has keys (a
    /// move then sets the key at the playhead). Else why not.
    fn automating(&self, seq: u64, track: u64, moving: bool) -> Result<std::result::Result<(), String>> {
        let mode = self.automation_mode(seq, track);
        let t = self.editing.model()?.track(track)?;
        let name = t.label();
        Ok(match (mode.as_str(), moving) {
            ("off", _) => Err(format!("{name}'s automation is Off")),
            ("read", true) => Err(format!("{name} is on Read: choose Touch, Latch or Write to record keyframes")),
            (_, false) if timeline::keys::of(&t.props).is_empty() => Err(format!("{name} has no keyframes: play to record them")),
            _ => Ok(()),
        })
    }

    fn automation_touch(&mut self, seq: u64, r: &v1::RecordAutomation, playhead: i64, refused: &mut Vec<Value>) -> Result<()> {
        for c in &r.controls {
            let value = c.value.ok_or_else(|| anyhow!(tx!("a control held says where it is: its value")))?;
            let moving = self.automation.as_ref().map_or(r.at.is_some() || self.record_plays(seq), |p| p.moving);
            if let Err(why) = self.automating(seq, c.track, moving)? {
                refused.push(json!({"track": c.track, "setting": c.setting, "why": why}));
                continue;
            }
            let pass = self.automation_pass(seq, r.at.is_some());
            let at = r.at.unwrap_or(playhead);
            let control = (c.track, c.setting.clone());
            pass.held.insert(control.clone());
            pass.live.insert(control.clone(), value);
            pass.at = at;
            self.automation_write(&control, at)?;
        }
        if self.automation.as_ref().is_some_and(|p| p.timed) {
            self.automation_send(false, r.at.unwrap_or(playhead))?;
        }
        Ok(())
    }

    /// A stretch of `control` begun at `at`, if it may be written there.
    fn automation_write(&mut self, control: &Control, at: i64) -> Result<()> {
        let Some(pass) = self.automation.as_ref() else { return Ok(()) };
        if pass.moving && !within(at, self.automation_marks(pass.sequence)) {
            return Ok(()); // outside In and Out: it begins once the playhead gets there
        }
        let keys = timeline::keys::of(&self.editing.playing()?.track(control.0)?.props);
        let Some(pass) = self.automation.as_mut() else { return Ok(()) };
        let Some(&value) = pass.live.get(control) else { return Ok(()) };
        pass.original.entry(control.0).or_insert(keys);
        pass.base.entry(control.clone()).or_insert(value);
        let segments = pass.segments.entry(control.clone()).or_default();
        if !segments.iter().any(|s| s.end.is_none()) {
            segments.push(Segment { start: at, end: None, points: vec![(at, value)], glide: true });
        }
        Ok(())
    }

    fn automation_values(&mut self, seq: u64, r: &v1::RecordAutomation, playhead: i64, refused: &mut Vec<Value>) -> Result<()> {
        for c in &r.controls {
            let value = c.value.ok_or_else(|| anyhow!(tx!("a control's value is missing")))?;
            let control = (c.track, c.setting.clone());
            let known = self.automation.as_ref().is_some_and(|p| p.held.contains(&control) || p.latched.contains(&control) || p.write.contains(&control) || p.writing(&control));
            if !known {
                // A control not held writes on a track in Write alone, while it plays.
                let moving = self.automation.as_ref().map_or(r.at.is_some() || self.record_plays(seq), |p| p.moving);
                if self.automation_mode(seq, c.track) != "write" || !moving {
                    refused.push(json!({"track": c.track, "setting": c.setting, "why": "the control is not held, and its track is not in Write while it plays"}));
                    continue;
                }
                self.automation_pass(seq, r.at.is_some()).write.insert(control.clone());
            }
            if let Some(p) = self.automation.as_mut() {
                p.live.insert(control, value);
            }
        }
        let timed = self.automation.as_ref().is_some_and(|p| p.timed);
        if timed {
            let at = r.at.unwrap_or(playhead);
            self.automation_step(at)?;
            self.automation_send(false, at)?;
        }
        Ok(())
    }

    fn automation_release(&mut self, seq: u64, r: &v1::RecordAutomation, playhead: i64) -> Result<()> {
        let Some(pass) = self.automation.as_mut() else { return Ok(()) };
        let at = r.at.unwrap_or(if pass.timed { pass.at } else { playhead });
        let let_go: Vec<Control> = if r.controls.is_empty() { pass.held.iter().cloned().collect() } else { r.controls.iter().map(|c| (c.track, c.setting.clone())).filter(|c| pass.held.contains(c)).collect() };
        for c in r.controls.iter().filter(|c| c.value.is_some()) {
            pass.live.insert((c.track, c.setting.clone()), c.value.unwrap_or_default());
        }
        for c in &let_go {
            pass.held.remove(c);
        }
        if !pass.moving {
            return self.automation_end(at);
        }
        if pass.timed {
            self.automation_step(at)?;
        }
        for c in let_go {
            let mode = self.automation_mode(seq, c.0);
            let Some(pass) = self.automation.as_mut() else { break };
            match mode.as_str() {
                "touch" => pass.stop(&c, at, true),
                "latch" if pass.segments.get(&c).is_none_or(Vec::is_empty) => {
                    pass.latched.insert(c); // let go before the In: it writes from there on
                }
                _ => {}
            }
        }
        self.automation_send(false, at)
    }

    /// The pass at time `at` while it plays: controls that write begin once inside the
    /// marks, each writing stretch takes its control's value, and one that reaches the Out
    /// ends there.
    fn automation_step(&mut self, at: i64) -> Result<()> {
        let Some(pass) = self.automation.as_mut() else { return Ok(()) };
        let seq = pass.sequence;
        pass.at = at;
        let marks = self.automation_marks(seq);
        let inside = within(at, marks);
        if inside {
            let pass = self.automation.as_ref().expect("a pass");
            let want: Vec<Control> = pass.write.iter().chain(&pass.held).chain(&pass.latched).cloned().collect();
            for c in want {
                let write = self.automation_mode(seq, c.0) == "write";
                let pass = self.automation.as_ref().expect("a pass");
                let written = pass.segments.get(&c).is_some_and(|s| !s.is_empty());
                if !pass.writing(&c) && !(written && write) {
                    self.automation_write(&c, at)?;
                }
                let pass = self.automation.as_mut().expect("a pass");
                if pass.segments.get(&c).is_some_and(|s| !s.is_empty()) {
                    pass.latched.remove(&c); // begun: it writes on till stopped or the Out
                }
            }
        }
        let pass = self.automation.as_mut().expect("a pass");
        for (c, segments) in pass.segments.iter_mut() {
            let Some(&value) = pass.live.get(c) else { continue };
            for s in segments.iter_mut().filter(|s| s.end.is_none()) {
                if inside {
                    s.points.push((at, value));
                } else if let Some(out) = marks.1.filter(|out| !s.points.is_empty() && at >= *out) {
                    // Out of the marks: that stretch ends at the Out, at the value the
                    // control had on its way there.
                    let end = s.start.max(out);
                    if let Some(&(t, v)) = s.points.last().filter(|p| p.0 < end) {
                        s.points.push((end, v + (value - v) * (end - t) as f64 / (at - t) as f64));
                    }
                    s.end = Some(end);
                }
            }
        }
        Ok(())
    }

    /// Each turn of the engine's loop: a pass that follows the record playhead takes its
    /// controls' values there, shows the keys so far now and then, and is made when
    /// playback stops.
    pub(super) fn follow_automation(&mut self) {
        let Some(pass) = self.automation.as_ref() else { return };
        if pass.timed || !pass.moving {
            return;
        }
        let (seq, client, was) = (pass.sequence, pass.client, self.editing.client);
        let (pass_at, begun) = (pass.at, !pass.segments.is_empty());
        if pass.open && !self.editing.in_preview() {
            self.automation = None; // its preview was kept or dropped by someone: the pass is over
            return;
        }
        self.editing.client = client;
        let at = self.record_playhead(seq);
        let out = if !self.record_plays(seq) {
            self.automation_end(at)
        } else {
            let step = if at != pass_at || !begun { self.automation_step(at) } else { Ok(()) };
            step.and_then(|_| if self.automation.as_ref().is_some_and(|p| p.sent.elapsed().as_millis() > SEND_EVERY_MS) { self.automation_send(false, at) } else { Ok(()) })
        };
        if let Err(e) = out {
            self.automation_said = format!("{e:#}");
            self.automation_drop();
        }
        self.editing.client = was;
    }

    /// The pass given up: its preview dropped, nothing kept.
    fn automation_drop(&mut self) {
        if let Some(p) = self.automation.take()
            && p.open
            && self.editing.in_preview()
        {
            let _ = self.sub(v1::command::Kind::Abort(v1::AbortTransaction::default()));
        }
    }

    /// The written tracks' keys as the pass has them now, set in its preview (opened at
    /// the first, named after the tracks written then).
    fn automation_send(&mut self, last: bool, at: i64) -> Result<()> {
        use v1::command::Kind as K;
        let mut by_track: BTreeMap<u64, Keys> = BTreeMap::new();
        let open = {
            let Some(pass) = self.automation.as_mut() else { return Ok(()) };
            pass.sent = Instant::now();
            if pass.segments.is_empty() {
                return Ok(());
            }
            for (c, segments) in &pass.segments {
                let keys = by_track.entry(c.0).or_insert_with(|| pass.original.get(&c.0).cloned().unwrap_or_default());
                let live = if last { None } else { pass.live.get(c).copied() };
                let curve = merged(&keys.get(&c.1).cloned().unwrap_or_default(), segments, &c.1, (!last).then_some(at), live, pass.base.get(c).copied(), pass.k);
                if curve.keys.is_empty() {
                    keys.remove(&c.1);
                } else {
                    keys.insert(c.1.clone(), curve);
                }
            }
            pass.open
        };
        if !open {
            let p = self.editing.model()?;
            let names: Vec<String> = by_track
                .keys()
                .filter_map(|t| p.track(*t).ok())
                .map(|t| if t.name == t.label() || t.name.is_empty() { t.label() } else { format!("{} {}", t.label(), t.name) })
                .collect();
            let label = tx!("Automation {tracks}", tracks = names.join(", ")).shown().trim().to_string();
            self.sub(K::Begin(v1::BeginTransaction { label, preview: true }))?;
            if let Some(p) = self.automation.as_mut() {
                p.open = true;
            }
        }
        for (track, keys) in by_track {
            let value = timeline::keys::to_value(&keys).map(|v| serde_json::to_string(&v)).transpose()?;
            self.sub(K::SetProperty(v1::SetProperty { target: track, key: timeline::keys::KEYS.into(), remove: value.is_none(), value_json: value.unwrap_or_default() }))?;
        }
        Ok(())
    }

    /// The pass made: every stretch ended (gliding back if it played), reduced, set, and
    /// kept as one undo step. Stopped, each control sets one key at `at`.
    fn automation_end(&mut self, at: i64) -> Result<()> {
        let Some(pass) = self.automation.as_mut() else { return Ok(()) };
        let moving = pass.moving;
        let controls: Vec<Control> = pass.segments.keys().cloned().collect();
        for c in &controls {
            pass.stop(c, at, moving);
            if !moving {
                let value = pass.live.get(c).copied();
                for s in pass.segments.get_mut(c).into_iter().flatten() {
                    (s.points, s.start, s.end) = (value.map(|v| (at, v)).into_iter().collect(), at, Some(at));
                }
            }
        }
        let out = self.automation_send(true, at);
        let open = self.automation.take().is_some_and(|p| p.open);
        if open && self.editing.in_preview() {
            match &out {
                Ok(()) => {
                    self.sub(v1::command::Kind::Commit(v1::CommitTransaction {}))?;
                }
                Err(_) => {
                    let _ = self.sub(v1::command::Kind::Abort(v1::AbortTransaction::default()));
                }
            }
        }
        out
    }
}

impl Pass {
    /// A control's writing stretch ended at `at`, its value held to there.
    fn stop(&mut self, c: &Control, at: i64, glide: bool) {
        let value = self.live.get(c).copied();
        for s in self.segments.get_mut(c).into_iter().flatten().filter(|s| s.end.is_none()) {
            let end = at.max(s.start);
            if let Some(v) = value.filter(|_| s.points.last().is_some_and(|p| p.0 < end)) {
                s.points.push((end, v));
            }
            (s.end, s.glide) = (Some(end), glide);
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    const S: i64 = FLICKS_PER_SECOND;
    const F: i64 = FLICKS_PER_SECOND / 24;

    fn one(points: &[(i64, f64)]) -> Vec<Point> {
        points.iter().map(|(t, v)| (*t, vec![*v])).collect()
    }

    fn curve(keys: &[(i64, f64)]) -> Curve {
        Curve { keys: keys.iter().map(|(t, v)| Key::new(*t, vec![*v])).collect() }
    }

    /// A hand's pass, a point a frame: a fade from 0 to -30 dB over two seconds with a
    /// wobble on it, held a second, and a quick move back to -6.
    fn wobble() -> Vec<Point> {
        let mut pts = Vec::new();
        for f in 0..=96 {
            let t = f as f64 / 24.0;
            let shape = if t <= 2.0 {
                -15.0 * t
            } else if t <= 3.0 {
                -30.0
            } else {
                -30.0 + 24.0 * (t - 3.0)
            };
            pts.push((f * F, vec![shape + 0.3 * ((f * 7 % 5) as f64 - 2.0) / 2.0]));
        }
        pts
    }

    #[test]
    fn level_may_stray_more_the_quieter_it_is() {
        assert_eq!(tolerance("level", 0.0, 1.0, 1.0), 0.75);
        assert_eq!(tolerance("level", -12.0, 1.0, 1.0), 0.75);
        assert_eq!(tolerance("level", -60.0, 1.0, 1.0), 6.0);
        assert_eq!(tolerance("level", -90.0, 2.0, 1.0), 12.0);
        assert!((tolerance("level", -36.0, 1.0, 1.0) - 3.375).abs() < 1e-12, "half way down: half way between");
        assert_eq!(tolerance("pan", 0.5, 0.5, 9.0), 0.015);
        assert_eq!(tolerance("opacity", 0.5, 1.0, 0.0), 0.01, "no span: as one");
        assert_eq!(tolerance("position", 0.0, 1.0, 400.0), 4.0);
    }

    #[test]
    fn smoothing_averages_around_each_point_and_keeps_the_ends() {
        let pts = one(&[(0, 0.0), (F, 3.0), (2 * F, 0.0), (3 * F, 3.0), (4 * F, 9.0)]);
        let sm = smooth(&pts, SMOOTH);
        assert_eq!((sm[0].clone(), sm[4].clone()), (pts[0].clone(), pts[4].clone()));
        assert_eq!(sm[1].1, vec![1.0], "100 ms about a point at 24 a second: it and its neighbors");
        assert_eq!(sm[2].1, vec![2.0]);
        assert_eq!(smooth(&pts, 0), pts);
        let twice = one(&[(F, 1.0), (0, 0.0), (F, 5.0)]);
        assert_eq!(smooth(&twice, SMOOTH), one(&[(0, 0.0), (F, 5.0)]), "in time order, the last given at a time");
    }

    #[test]
    fn a_wobbly_pass_reduces_to_its_shape_harder_by_strength() {
        let pts = wobble();
        let count = |name: &str| reduce(&pts, "level", strength(name).unwrap(), true).len();
        let (light, medium, heavy) = (count("light"), count("medium"), count("heavy"));
        assert!(heavy <= medium && medium <= light && light < pts.len() / 4, "{light} {medium} {heavy} of {}", pts.len());
        assert!((4..=8).contains(&medium), "a fade, a hold and a move back: four corners or so, not {medium}");
        // Every smoothed point lies within the tolerance of the lines kept.
        for name in ["light", "medium", "heavy"] {
            let k = strength(name).unwrap();
            let sm = smooth(&pts, SMOOTH);
            let kept: Vec<usize> = reduce(&pts, "level", k, true).iter().map(|(t, _)| sm.iter().position(|p| p.0 == *t).unwrap()).collect();
            let worst = kept.windows(2).map(|w| fits(&sm, w[0], w[1], "level", k, 1.0, 2.0).0).fold(0.0, f64::max);
            assert!(worst <= 1.0, "{name}: {worst} over");
            assert_eq!((kept[0], *kept.last().unwrap()), (0, sm.len() - 1), "the first and last kept");
        }
    }

    #[test]
    fn a_straight_line_reduces_to_its_ends_and_a_corner_is_kept() {
        let line: Vec<Point> = (0..=48).map(|f| (f * F, vec![-(f as f64) / 4.0])).collect();
        assert_eq!(reduce(&line, "level", 1.0, false).len(), 2);
        let mut corner = line.clone();
        corner.extend((49..=96).map(|f| (f * F, vec![-12.0])));
        let kept = reduce(&corner, "level", 1.0, false);
        assert_eq!(kept.iter().map(|p| p.0 / F).collect::<Vec<_>>(), vec![0, 48, 96]);
        let pair: Vec<Point> = (0..=24).map(|f| (f * F, vec![f as f64, 24.0 - f as f64])).collect();
        assert_eq!(reduce(&pair, "position", 1.0, false).len(), 2, "every part on its line");
    }

    #[test]
    fn keys_reduce_between_the_chosen_ends_and_keep_their_way() {
        let mut c = Curve { keys: (0..=8).map(|n| Key::new(n * S, vec![-(n as f64)])).collect() };
        c.keys[8].interp = timeline::keys::Interp::Hold;
        let all = reduce_keys(&c, "level", 1.0, None, None);
        assert_eq!(all.keys.iter().map(|k| k.at / S).collect::<Vec<_>>(), vec![0, 8]);
        assert_eq!(all.keys[1].interp, timeline::keys::Interp::Hold, "a kept key as it was");
        let part = reduce_keys(&c, "level", 1.0, Some(2 * S), Some(6 * S));
        assert_eq!(part.keys.iter().map(|k| k.at / S).collect::<Vec<_>>(), vec![0, 1, 2, 6, 7, 8], "outside the stretch untouched, its ends kept");
        let two = reduce_keys(&c, "level", 1.0, Some(2 * S), Some(3 * S));
        assert_eq!(two, c, "two keys: nothing to take away");
    }

    #[test]
    fn a_touch_replaces_what_it_played_over_and_glides_back() {
        let original = curve(&[(0, -10.0), (2 * S, -10.0), (3 * S, -20.0), (10 * S, -20.0)]);
        let points: Vec<(i64, f64)> = (48..=96).map(|f| (f * F, -3.0)).collect();
        let seg = Segment { start: 2 * S, end: Some(4 * S), points, glide: true };
        let m = merged(&original, &[seg.clone()], "level", None, None, None, 1.0);
        let at: Vec<(i64, f64)> = m.keys.iter().map(|k| (k.at, k.value[0])).collect();
        assert_eq!(at, vec![(0, -10.0), (2 * S, -3.0), (4 * S, -3.0), (4 * S + GLIDE, -20.0), (10 * S, -20.0)], "the keys played over gone, back on the keys a quarter second on");
        // Without a glide the value stays to the end of the stretch.
        let m = merged(&original, &[Segment { glide: false, ..seg.clone() }], "level", None, None, None, 1.0);
        assert_eq!(m.keys.iter().map(|k| k.at).collect::<Vec<_>>(), vec![0, 2 * S, 4 * S, 10 * S]);
        // With no keys before, it glides back to where the control was.
        let m = merged(&Curve::default(), &[seg.clone()], "level", None, None, Some(-6.0), 1.0);
        assert_eq!(m.keys.last().map(|k| (k.at, k.value[0])), Some((4 * S + GLIDE, -6.0)));
        let m = merged(&Curve::default(), &[seg], "level", None, None, None, 1.0);
        assert_eq!(m.keys.len(), 2, "nothing to glide back to");
    }

    #[test]
    fn while_writing_a_key_ahead_carries_the_control() {
        let original = curve(&[(0, -10.0), (10 * S, -10.0)]);
        let seg = Segment { start: 2 * S, end: None, points: vec![(2 * S, -10.0), (2 * S + F, -8.0)], glide: true };
        let m = merged(&original, &[seg], "level", Some(2 * S + F), Some(-8.0), None, 1.0);
        let at: Vec<(i64, f64)> = m.keys.iter().map(|k| (k.at, k.value[0])).collect();
        assert_eq!(at, vec![(0, -10.0), (2 * S, -10.0), (2 * S + F, -8.0), (2 * S + F + AHEAD, -8.0), (10 * S, -10.0)], "as recorded so far, not reduced");
    }

    #[test]
    fn stopped_a_move_sets_the_one_key_there() {
        let original = curve(&[(0, -10.0), (2 * S, -10.0), (4 * S, -20.0)]);
        let seg = Segment { start: 2 * S, end: Some(2 * S), points: vec![(2 * S, -4.0004)], glide: false };
        let m = merged(&original, &[seg], "level", None, None, None, 1.0);
        assert_eq!(m.keys.iter().map(|k| (k.at, k.value[0])).collect::<Vec<_>>(), vec![(0, -10.0), (2 * S, -4.0), (4 * S, -20.0)], "to a thousandth");
    }

    #[test]
    fn writing_stays_between_the_marks() {
        assert!(within(5, (None, None)) && within(5, (Some(5), Some(6))) && !within(6, (Some(5), Some(6))) && !within(4, (Some(5), None)));
    }
}
