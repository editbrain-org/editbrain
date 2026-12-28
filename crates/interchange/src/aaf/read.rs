//! An AAF file as a Timeline: its top-level sequence, each clip followed down through
//! its master clip and file to its tape, for the media's name, file, reel and timecode.
//!
//! Effects are read for what editbrain can carry (Audio Gain and Audio Pan as levels
//! and pan, a speed change as speed) and passed through otherwise, the clip under them
//! kept and the effect named in the report. Nested sequences and subclips are followed
//! to the clip where each use starts.

use text::tx;
use std::collections::HashMap;
use std::path::Path;

use anyhow::{Result, bail};
use serde_json::{Map, Value, json};

use super::ids::*;
use super::store::{Auid, MobId, RObj, Reader, from_utf16z};
use crate::{Clip, FLICKS, Flicks, Kind, Marker, Media, Rate, Report, Timeline, Track, Transition, place};

/// What a source clip comes to, followed down to its tape.
#[derive(Clone, Debug, Default)]
struct Found {
    name: Option<String>,
    path: Option<String>,
    reel: Option<String>,
    /// Its track in its master clip ("A2").
    track: Option<String>,
    /// From midnight if its timecode was found, else from the file's start.
    source: Flicks,
    available: Option<(Flicks, Flicks)>,
    rate: Option<Rate>,
    /// `source` is a time of day (a timecode was found down the chain).
    timed: bool,
}

/// What effects above a clip say of it.
#[derive(Clone, Debug, Default)]
struct Fx {
    gain: Option<f64>,
    gain_points: Option<Vec<(f64, f64)>>,
    pan: Option<f64>,
    pan_points: Option<Vec<(f64, f64)>>,
    speed: Option<f64>,
    /// editbrain's own JSON about the clip (from a file editbrain wrote).
    keep: Option<Value>,
    /// The length of the effect the clip plays in (its time in the sequence).
    length: Option<i64>,
}

struct Ctx {
    r: Reader,
    /// Whether editbrain's own notes in the file are read (only tests read as another
    /// system's file would be).
    notes: bool,
    mobs: HashMap<MobId, RObj>,
    report: Report,
    op_names: HashMap<Auid, String>,
}

fn rate_of(o: &RObj, pid: u16) -> Option<Rate> {
    o.rational(pid).filter(|r| r.0 > 0 && r.1 > 0).map(|(n, d)| Rate::from_f64(n as f64 / d as f64))
}

fn slot_rate(slot: &RObj) -> Option<(i64, i64)> {
    slot.rational(P_EDIT_RATE.0).or_else(|| slot.rational(P_EVENT_EDIT_RATE.0)).filter(|r| r.0 > 0 && r.1 > 0)
}

/// Edit units at `rate` (num/den a second) as flicks.
fn units(n: i64, rate: (i64, i64)) -> Flicks {
    ((n as i128 * FLICKS as i128 * rate.1 as i128) / rate.0 as i128) as Flicks
}

/// A value from a parameter's indirect: a Rational, an int or a float.
fn number(t: &Auid, d: &[u8]) -> Option<f64> {
    match *t {
        T_RATIONAL if d.len() >= 8 => {
            let (n, den) = (i32::from_le_bytes(d[..4].try_into().ok()?), i32::from_le_bytes(d[4..8].try_into().ok()?));
            (den != 0).then(|| n as f64 / den as f64)
        }
        T_INT32 | T_UINT32 if d.len() >= 4 => Some(i32::from_le_bytes(d[..4].try_into().ok()?) as f64),
        T_INT64 if d.len() >= 8 => Some(i64::from_le_bytes(d[..8].try_into().ok()?) as f64),
        _ if d.len() == 8 => Some(f64::from_le_bytes(d.try_into().ok()?)),
        _ if d.len() == 4 => Some(f32::from_le_bytes(d.try_into().ok()?) as f64),
        _ => None,
    }
}

impl Ctx {
    fn is(&self, o: &RObj, class: &Auid) -> bool {
        self.r.is_a(&o.class, class)
    }

    fn kind(&self, o: &RObj) -> Essence {
        o.weak_auid(P_DATADEF.0).map_or(Essence::Other, |d| media_of(&d))
    }

    /// The editbrain JSON in an object's Attributes (or a mob's), if any.
    fn keep(&mut self, o: &RObj, pid: u16) -> Result<Option<Value>> {
        if !self.notes {
            return Ok(None);
        }
        let mut parts: Vec<(usize, String)> = Vec::new();
        for tv in self.r.vector(o, pid)? {
            let Some(name) = tv.string(P_TAG_NAME.0) else { continue };
            let k = if name == "editbrain" { 1 } else if let Some(n) = name.strip_prefix("editbrain ") { n.parse().unwrap_or(0) } else { 0 };
            if k == 0 {
                continue;
            }
            if let Some((T_STRING, d)) = tv.indirect(P_TAG_VALUE.0) {
                parts.push((k, from_utf16z(&d)));
            }
        }
        if parts.is_empty() {
            return Ok(None);
        }
        parts.sort();
        Ok(serde_json::from_str(&parts.into_iter().map(|p| p.1).collect::<String>()).ok())
    }

    fn slot_of(&mut self, mob: &RObj, id: u32) -> Result<Option<RObj>> {
        Ok(self.r.vector(mob, P_SLOTS.0)?.into_iter().find(|s| s.u32(P_SLOT_ID.0) == Some(id)))
    }

    /// A mob's timecode: its first frame's, in flicks from midnight, and its length.
    fn timecode(&mut self, mob: &RObj) -> Result<Option<(Flicks, Flicks)>> {
        for slot in self.r.vector(mob, P_SLOTS.0)? {
            let Some(rate) = slot_rate(&slot) else { continue };
            let Some(seg) = self.r.strong(&slot, P_SEGMENT.0)? else { continue };
            let tc = if self.is(&seg, &TIMECODE) {
                Some(seg)
            } else if self.is(&seg, &SEQUENCE) {
                self.r.vector(&seg, P_COMPONENTS.0)?.into_iter().find(|c| self.r.is_a(&c.class, &TIMECODE))
            } else {
                None
            };
            if let Some(tc) = tc {
                let start = tc.i64(P_TC_START.0).unwrap_or(0);
                let len = tc.i64(P_LENGTH.0).unwrap_or(0);
                return Ok(Some((units(start, rate), units(len, rate))));
            }
        }
        Ok(None)
    }

    fn locator(&mut self, desc: &RObj) -> Result<Option<String>> {
        for l in self.r.vector(desc, P_LOCATOR.0)? {
            if let Some(u) = l.string(P_URL.0).filter(|u| !u.is_empty()) {
                return Ok(Some(crate::otio::url_path(&u)));
            }
            if let Some(n) = l.string(P_TEXT_LOCATOR_NAME.0).filter(|u| !u.is_empty()) {
                return Ok(Some(n));
            }
        }
        Ok(None)
    }

    /// Where time `t` of segment `seg` (counted at `rate`) comes from.
    fn at(&mut self, seg: &RObj, rate: (i64, i64), t: Flicks, depth: usize) -> Result<Option<Found>> {
        if depth > 32 {
            bail!("source clips refer round in a loop");  // not text
        }
        if self.is(seg, &SOURCE_CLIP) {
            let Some(id) = seg.mob_id(P_SOURCE_ID.0).filter(|id| id.iter().any(|b| *b != 0)) else { return Ok(None) };
            let start = units(seg.i64(P_START_TIME.0).unwrap_or(0), rate);
            let slot = seg.u32(P_SOURCE_SLOT_ID.0).unwrap_or(1);
            let Some(mob) = self.mobs.get(&id).cloned() else { return Ok(None) };
            return self.follow(&mob, slot, start + t, depth + 1);
        }
        if self.is(seg, &SEQUENCE) {
            let mut pos = 0;
            for c in self.r.vector(seg, P_COMPONENTS.0)? {
                let len = units(c.i64(P_LENGTH.0).unwrap_or(0), rate);
                if self.is(&c, &TRANSITION) {
                    pos -= len;
                    continue;
                }
                if t >= pos && t < pos + len.max(1) {
                    return self.at(&c, rate, t - pos, depth + 1);
                }
                pos += len;
            }
            return Ok(None);
        }
        let next = if self.is(seg, &OPERATION_GROUP) {
            self.r.vector(seg, P_INPUT_SEGMENTS.0)?.into_iter().next()
        } else if self.is(seg, &ESSENCE_GROUP) {
            self.r.vector(seg, P_CHOICES.0)?.into_iter().next()
        } else if self.is(seg, &SELECTOR) {
            self.r.strong(seg, P_SELECTED.0)?
        } else if self.is(seg, &PULLDOWN) {
            self.r.strong(seg, P_PULLDOWN_INPUT.0)?
        } else {
            None
        };
        match next {
            Some(n) => self.at(&n, rate, t, depth + 1),
            None => Ok(None),
        }
    }

    /// Time `t` of slot `slot_id` of `mob`, followed down.
    fn follow(&mut self, mob: &RObj, slot_id: u32, t: Flicks, depth: usize) -> Result<Option<Found>> {
        let Some(slot) = self.slot_of(mob, slot_id)? else { return Ok(None) };
        let rate = slot_rate(&slot).unwrap_or((25, 1));
        let t = t - units(slot.i64(P_ORIGIN.0).unwrap_or(0), rate);
        let Some(seg) = self.r.strong(&slot, P_SEGMENT.0)? else { return Ok(None) };
        let below = self.at(&seg, rate, t, depth)?;
        let name = mob.string(P_MOB_NAME.0).filter(|n| !n.is_empty());
        let mut f = match below {
            Some(f) => f,
            None => {
                // The bottom of the chain: its timecode makes times of day.
                let tc = self.timecode(mob)?;
                Found { source: tc.map_or(0, |tc| tc.0) + t, available: tc.filter(|tc| tc.1 > 0), timed: tc.is_some(), ..Default::default() }
            }
        };
        // No timecode below: this mob's, if it has one (Media Composer keeps a rendered
        // mixdown's on its master clip).
        if !f.timed
            && let Some(tc) = self.timecode(mob)?
        {
            f.source = tc.0 + t;
            f.available = Some(tc).filter(|tc| tc.1 > 0).or(f.available);
            f.timed = true;
        }
        if self.is(mob, &MASTER_MOB) || self.is(mob, &COMPOSITION_MOB) {
            if let Some(n) = name {
                f.name = Some(n);
            }
            if f.track.is_none() {
                let letter = if self.kind(&seg) == Essence::Picture { "V" } else { "A" };
                let n = slot.u32(P_TRACK_NUMBER.0).unwrap_or(slot_id);
                f.track = Some(format!("{letter}{n}"));
            }
        } else if self.is(mob, &SOURCE_MOB) {
            let desc = self.r.strong(mob, P_ESSENCE_DESCRIPTION.0)?;
            if let Some(desc) = desc {
                let tape = self.is(&desc, &TAPE_DESCRIPTOR) || self.is(&desc, &IMPORT_DESCRIPTOR) || self.is(&desc, &PHYSICAL_DESCRIPTOR);
                if tape {
                    if f.reel.is_none() {
                        f.reel = name.clone();
                    }
                    if f.path.is_none() {
                        f.path = self.locator(&desc)?;
                    }
                } else {
                    if let Some(p) = self.locator(&desc)? {
                        f.path = Some(p);
                    }
                    if self.is(&desc, &DIGITAL_IMAGE_DESCRIPTOR) {
                        f.rate = rate_of(&desc, P_SAMPLE_RATE.0);
                    }
                    if f.name.is_none() {
                        f.name = name;
                    }
                }
            }
        }
        Ok(Some(f))
    }

    /// The parameters of an effect: (definition, constant value, points).
    fn params(&mut self, og: &RObj) -> Result<Vec<(Auid, Option<f64>, Option<Vec<(f64, f64)>>)>> {
        let mut out = Vec::new();
        for p in self.r.vector(og, P_PARAMETERS.0)? {
            let Some(def) = p.auid(P_PARAM_DEFINITION.0) else { continue };
            if let Some((t, d)) = p.indirect(P_CONSTANT_VALUE.0) {
                out.push((def, number(&t, &d), None));
            } else {
                let mut pts = Vec::new();
                for cp in self.r.vector(&p, P_POINT_LIST.0)? {
                    let time = cp.rational(P_CP_TIME.0).filter(|r| r.1 != 0).map(|r| r.0 as f64 / r.1 as f64);
                    let value = cp.indirect(P_CP_VALUE.0).and_then(|(t, d)| number(&t, &d));
                    if let (Some(time), Some(value)) = (time, value) {
                        pts.push((time, value));
                    }
                }
                out.push((def, None, Some(pts)));
            }
        }
        Ok(out)
    }
}

/// Clips laid down by walking a track.
struct Lay {
    rate: (i64, i64),
    clips: Vec<Clip>,
    track: String,
    picture: bool,
}

impl Lay {
    fn frames_end(c: &Clip) -> Flicks {
        c.start + c.dur
    }
}

impl Ctx {
    /// Lays segment `seg` down at `pos` (flicks); its length.
    fn segment(&mut self, lay: &mut Lay, seg: &RObj, pos: Flicks, fx: &Fx, depth: usize) -> Result<Flicks> {
        let len = units(seg.i64(P_LENGTH.0).unwrap_or(0), lay.rate);
        let mut fx = fx.clone();
        if fx.keep.is_none() {
            fx.keep = self.keep(seg, P_COMP_ATTRIBUTES.0)?;
        }
        if depth > 64 {
            bail!("effects nested too deep");  // not text
        }
        if self.is(seg, &SEQUENCE) {
            self.sequence(lay, seg, pos, &fx, depth)?;
            return Ok(len);
        }
        if self.is(seg, &SOURCE_CLIP) {
            let dur = fx.length.map_or(len, |l| units(l, lay.rate));
            self.clip(lay, seg, pos, dur, &fx)?;
            return Ok(dur);
        }
        if self.is(seg, &OPERATION_GROUP) {
            let op = seg.weak_auid(P_OPERATION.0).unwrap_or_default();
            let params = self.params(seg)?;
            let mut known = false;
            for (def, v, pts) in &params {
                match *def {
                    PD_AMPLITUDE => {
                        known = true;
                        if let Some(v) = v {
                            fx.gain = Some(fx.gain.unwrap_or(1.0) * v);
                        }
                        if let Some(p) = pts {
                            fx.gain_points = Some(p.clone());
                        }
                    }
                    PD_PAN => {
                        known = true;
                        if let Some(v) = v {
                            fx.pan = Some(v * 2.0 - 1.0);
                        }
                        if let Some(p) = pts {
                            fx.pan_points = Some(p.iter().map(|(t, v)| (*t, v * 2.0 - 1.0)).collect());
                        }
                    }
                    PD_SPEED_RATIO => {
                        known = true;
                        // Record time over source time: a freeze frame's is its length.
                        if let Some(v) = v.filter(|v| *v != 0.0) {
                            fx.speed = Some(fx.speed.unwrap_or(1.0) / v);
                        }
                    }
                    _ => {}
                }
            }
            known |= [OP_MONO_AUDIO_GAIN, OP_STEREO_AUDIO_GAIN, OP_MONO_AUDIO_PAN, OP_SPEED_CONTROL, OP_SUBMASTER].contains(&op);
            let inputs = self.r.vector(seg, P_INPUT_SEGMENTS.0)?;
            let at = place_of(lay, pos);
            if !known {
                let name = self.op_names.get(&op).cloned().unwrap_or_else(|| "an effect".into());
                self.report.add("Effects left out, the clips under them kept", format!("{name} ({at})"));
            }
            if fx.length.is_none() && op != OP_SUBMASTER {
                fx.length = seg.i64(P_LENGTH.0);
            }
            // The input with a clip in it: a blend's first is the layer below it.
            let mut pick = None;
            for i in &inputs {
                if !self.hollow(i, 0)? {
                    pick = Some(i.clone());
                    break;
                }
            }
            match pick.as_ref().or(inputs.first()) {
                Some(i) => {
                    self.segment(lay, i, pos, &fx, depth + 1)?;
                }
                None => self.report.add("Effects with no clip under them (titles, generators) left out", at),
            }
            return Ok(len);
        }
        if self.is(seg, &SELECTOR) {
            let selected = self.r.strong(seg, P_SELECTED.0)?;
            let alternates = self.r.vector(seg, P_ALTERNATES.0)?;
            // Avid mutes a clip by selecting nothing over it: the clip is the alternate.
            let muted = selected.as_ref().is_none_or(|s| self.is(s, &FILLER) || self.is(s, &SCOPE_REFERENCE));
            let (pick, off) = match (muted, alternates.into_iter().next()) {
                (true, Some(alt)) => (Some(alt), true),
                _ => (selected, false),
            };
            if let Some(p) = pick {
                if fx.length.is_none() {
                    fx.length = seg.i64(P_LENGTH.0);
                }
                let before = lay.clips.len();
                self.segment(lay, &p, pos, &fx, depth + 1)?;
                if off {
                    for c in &mut lay.clips[before..] {
                        c.enabled = false;
                    }
                }
            }
            return Ok(len);
        }
        let next = if self.is(seg, &ESSENCE_GROUP) {
            self.r.vector(seg, P_CHOICES.0)?.into_iter().next()
        } else if self.is(seg, &PULLDOWN) {
            self.r.strong(seg, P_PULLDOWN_INPUT.0)?
        } else if self.is(seg, &NESTED_SCOPE) {
            self.report.add("Nested scopes brought in as their top layer", place_of(lay, pos));
            self.r.vector(seg, P_NESTED_SLOTS.0)?.into_iter().last()
        } else {
            // A scope reference shows the layer below: nothing of its own, a gap.
            None
        };
        if let Some(n) = next {
            if fx.length.is_none() {
                fx.length = seg.i64(P_LENGTH.0);
            }
            self.segment(lay, &n, pos, &fx, depth + 1)?;
        }
        Ok(len)
    }

    /// Whether a segment shows nothing of its own: a filler, a reference to the layer
    /// below, or a sequence of those.
    fn hollow(&mut self, seg: &RObj, depth: usize) -> Result<bool> {
        if self.is(seg, &FILLER) || self.is(seg, &SCOPE_REFERENCE) {
            return Ok(true);
        }
        if self.is(seg, &SEQUENCE) && depth < 8 {
            for c in self.r.vector(seg, P_COMPONENTS.0)? {
                if !self.is(&c, &TRANSITION) && !self.hollow(&c, depth + 1)? {
                    return Ok(false);
                }
            }
            return Ok(true);
        }
        Ok(false)
    }

    fn sequence(&mut self, lay: &mut Lay, seg: &RObj, start: Flicks, fx: &Fx, depth: usize) -> Result<()> {
        let mut pos = start;
        // A transition waiting for what follows: (where it starts, length, cut point).
        let mut pending: Option<(Flicks, Flicks, Flicks)> = None;
        let comps = self.r.vector(seg, P_COMPONENTS.0)?;
        // A sequence of one (as Avid wraps a clip in an effect) is that clip: what is said
        // of the sequence is said of it.
        let mut inner = fx.clone();
        if comps.len() != 1 {
            inner.length = None;
            inner.keep = None;
        }
        for c in comps {
            let len = units(c.i64(P_LENGTH.0).unwrap_or(0), lay.rate);
            if self.is(&c, &TRANSITION) {
                let cut = units(c.i64(P_CUT_POINT.0).unwrap_or(0), lay.rate);
                pos -= len;
                let cut_at = pos + cut;
                // The outgoing clip ends at the cut.
                if let Some(prev) = lay.clips.last_mut()
                    && Lay::frames_end(prev) == pos + len
                {
                    prev.dur = (cut_at - prev.start).max(0);
                }
                pending = Some((pos, len, cut));
                continue;
            }
            let before = lay.clips.len();
            let used = self.segment(lay, &c, pos, &inner, depth + 1)?;
            if let Some((tstart, tlen, cut)) = pending.take() {
                let tr = Transition { kind: "dissolve".into(), before: cut, after: tlen - cut };
                if lay.clips.len() > before && lay.clips[before].start == tstart {
                    // The incoming clip starts at the cut.
                    let n = &mut lay.clips[before];
                    n.start += cut;
                    n.dur -= cut;
                    n.source_in += (cut as f64 * n.speed.unwrap_or(1.0)) as Flicks;
                    n.transition = n.transition.take().or(Some(tr));
                } else if let Some(prev) = lay.clips[..before].last_mut()
                    && prev.start + prev.dur == tstart + cut
                {
                    prev.transition_out = prev.transition_out.take().or(Some(tr));
                }
            }
            pos += used.max(len);
        }
        Ok(())
    }

    fn clip(&mut self, lay: &mut Lay, sc: &RObj, pos: Flicks, dur: Flicks, fx: &Fx) -> Result<()> {
        let at = place_of(lay, pos);
        let Some(id) = sc.mob_id(P_SOURCE_ID.0).filter(|id| id.iter().any(|b| *b != 0)) else { return Ok(()) };
        if !self.mobs.contains_key(&id) {
            self.report.add("Clips whose master clips aren't in the file, left out", at);
            return Ok(());
        }
        let found = self.at(sc, lay.rate, 0, 0)?.unwrap_or_default();
        if self.mobs.get(&id).is_some_and(|m| self.r.is_a(&m.class, &COMPOSITION_MOB)) {
            self.report.add("Nested sequences brought in as the clip where each use starts", at.clone());
        }
        let keep = fx.keep.clone();
        let name = keep.as_ref().and_then(|k| k["name"].as_str().map(String::from)).or_else(|| found.name.clone()).unwrap_or_else(|| "clip".into());
        let rate = Rate::new(lay.rate.0, lay.rate.1);
        let mut media = Media {
            name: found.name.clone().unwrap_or_else(|| name.clone()),
            path: found.path.clone(),
            reel: found.reel.clone(),
            track: found.track.clone(),
            rate: found.rate.unwrap_or(rate),
            available: found.available,
            metadata: json!({}),
        };
        let mut metadata = json!({});
        let mut transition = None;
        let mut transition_out = None;
        let mut markers = Vec::new();
        let mut enabled = true;
        let mut speed = fx.speed.filter(|s| (*s - 1.0).abs() > 1e-9);
        if let Some(k) = &keep {
            if let Ok(m) = serde_json::from_value::<Media>(k["media"].clone()) {
                media.metadata = m.metadata;
                media.track = m.track.or(media.track);
                if media.reel.is_none() {
                    media.reel = m.reel;
                }
            }
            metadata = k["metadata"].clone();
            transition = serde_json::from_value(k["transition"].clone()).ok().flatten();
            transition_out = serde_json::from_value(k["transition_out"].clone()).ok().flatten();
            markers = serde_json::from_value(k["markers"].clone()).unwrap_or_default();
            enabled = k["enabled"].as_bool().unwrap_or(true);
            speed = k["speed"].as_f64().or(speed);
        } else if !lay.picture {
            metadata = foreign_mix(fx, dur);
        }
        // Transitions from editbrain's notes stand; the sequence's own fill in the rest.
        lay.clips.push(Clip { name, start: pos, dur, source_in: found.source, media, transition, transition_out, markers, enabled, speed, metadata });
        Ok(())
    }
}

/// A foreign clip's gain and pan as editbrain's item properties; keys at times from the
/// clip's start (the engine moves them to the clip's own time, "keys_relative").
fn foreign_mix(fx: &Fx, dur: Flicks) -> Value {
    let mut props = Map::new();
    let mut keys = Map::new();
    if let Some(g) = fx.gain.filter(|g| (g - 1.0).abs() > 1e-6) {
        props.insert("editbrain.gain".into(), json!(g));
    }
    if let Some(p) = fx.pan.filter(|p| p.abs() > 1e-6) {
        props.insert("editbrain.pan".into(), json!(p));
    }
    let at = |t: f64| (t.clamp(0.0, 1.0) * dur as f64).round() as i64;
    if let Some(pts) = &fx.gain_points
        && !pts.is_empty()
    {
        let base = fx.gain.unwrap_or(1.0);
        let list: Vec<Value> = pts.iter().map(|(t, v)| json!({"at": at(*t), "v": db(v * base)})).collect();
        keys.insert("level".into(), Value::Array(list));
        props.remove("editbrain.gain");
    }
    if let Some(pts) = &fx.pan_points
        && pts.iter().any(|p| p.1.abs() > 1e-6)
    {
        let list: Vec<Value> = pts.iter().map(|(t, v)| json!({"at": at(*t), "v": v})).collect();
        keys.insert("pan".into(), Value::Array(list));
        props.remove("editbrain.pan");
    }
    let relative = !keys.is_empty();
    if relative {
        props.insert("editbrain.keys".into(), Value::Object(keys));
    }
    if props.is_empty() {
        return json!({});
    }
    json!({"editbrain": {"props": props, "keys_relative": relative}})
}

fn db(g: f64) -> f64 {
    if g <= 0.0 { -96.0 } else { (20.0 * g.log10() * 100.0).round() / 100.0 }
}

fn place_of(lay: &Lay, pos: Flicks) -> String {
    let rate = Rate::new(lay.rate.0, lay.rate.1);
    format!("{} {}", lay.track, crate::timecode::format(rate.frames(pos), rate, false))
}

/// Avid's marker color (red, green, blue in 0..65535) as OTIO's name.
fn colour_name(r: u16, g: u16, b: u16) -> &'static str {
    const NAMED: [(&str, (u16, u16, u16)); 9] = [
        ("RED", (65535, 0, 0)),
        ("GREEN", (0, 65535, 0)),
        ("BLUE", (0, 0, 65535)),
        ("CYAN", (0, 65535, 65535)),
        ("MAGENTA", (65535, 0, 65535)),
        ("YELLOW", (65535, 65535, 0)),
        ("WHITE", (65535, 65535, 65535)),
        ("BLACK", (0, 0, 0)),
        ("ORANGE", (65535, 32768, 0)),
    ];
    let d = |c: (u16, u16, u16)| (r as i64 - c.0 as i64).pow(2) + (g as i64 - c.1 as i64).pow(2) + (b as i64 - c.2 as i64).pow(2);
    NAMED.iter().min_by_key(|(_, c)| d(*c)).map_or("RED", |(n, _)| n)
}

/// Reads the AAF at `path`: its sequence as a Timeline, and what couldn't come in.
pub fn read(path: &Path) -> Result<(Timeline, Report)> {
    read_with(path, true)
}

/// `read`, editbrain's own notes in the file read or not (`notes`).
pub(crate) fn read_with(path: &Path, notes: bool) -> Result<(Timeline, Report)> {
    let r = Reader::open(path)?;
    let mut ctx = Ctx { r, notes, mobs: HashMap::new(), report: Report::default(), op_names: HashMap::new() };
    let root = ctx.r.obj("")?;
    let Some(header) = ctx.r.strong(&root, P_ROOT_HEADER.0)? else { bail!(tx!("{path} has no AAF header", path = path.display())) };
    let Some(content) = ctx.r.strong(&header, P_CONTENT.0)? else { bail!(tx!("{path} has no content", path = path.display())) };
    if let Some(dict) = ctx.r.strong(&header, P_DICTIONARY.0)? {
        for od in ctx.r.set(&dict, P_OPERATION_DEFS.0)? {
            if let (Some(id), Some(name)) = (od.auid(P_DEF_ID.0), od.string(P_DEF_NAME.0)) {
                ctx.op_names.insert(id, name);
            }
        }
    }
    let mut comps = Vec::new();
    for m in ctx.r.set(&content, P_MOBS.0)? {
        if let Some(id) = m.mob_id(P_MOB_ID.0) {
            if ctx.is(&m, &COMPOSITION_MOB) {
                comps.push(m.clone());
            }
            ctx.mobs.insert(id, m);
        }
    }
    // A file of one clip (a master clip sent alone) comes in as a sequence of it.
    let clip_only = comps.is_empty();
    if clip_only {
        let masters: Vec<RObj> = ctx.mobs.values().filter(|m| ctx.r.is_a(&m.class, &MASTER_MOB)).cloned().collect();
        let Some(first) = masters.into_iter().min_by_key(|m| m.string(P_MOB_NAME.0).unwrap_or_default()) else {
            bail!(tx!("{path} has no sequence or clip in it", path = path.display()));
        };
        ctx.report.add("The file holds a clip, not a sequence: brought in as a sequence of that clip", first.string(P_MOB_NAME.0).unwrap_or_default());
        comps.push(first);
    }
    let top: Vec<RObj> = comps.iter().filter(|m| m.auid(P_USAGE.0) == Some(USAGE_TOP_LEVEL)).cloned().collect();
    let mut choices = if top.is_empty() { comps.iter().filter(|m| ![Some(USAGE_LOWER_LEVEL), Some(USAGE_SUBCLIP)].contains(&m.auid(P_USAGE.0))).cloned().collect::<Vec<_>>() } else { top };
    if choices.is_empty() {
        choices = comps.clone();
    }
    // The sequence with the most tracks, then the longest.
    let mut best = None;
    let mut best_score = (0usize, 0i64);
    for m in &choices {
        let slots = ctx.r.vector(m, P_SLOTS.0)?;
        let mut len = 0;
        for s in &slots {
            if let Some(seg) = ctx.r.strong(s, P_SEGMENT.0)? {
                len = len.max(seg.i64(P_LENGTH.0).unwrap_or(0));
            }
        }
        let score = (slots.len(), len);
        if best.is_none() || score > best_score {
            best = Some(m.clone());
            best_score = score;
        }
    }
    let comp = best.expect("a sequence");
    let others: Vec<String> = choices.iter().filter(|m| m.mob_id(P_MOB_ID.0) != comp.mob_id(P_MOB_ID.0)).map(|m| m.string(P_MOB_NAME.0).unwrap_or_default()).collect();
    for o in others {
        ctx.report.add("Other sequences in the file, not brought in (one at a time)", o);
    }
    let keep = ctx.keep(&comp, P_MOB_ATTRIBUTES.0)?;
    let slots = ctx.r.vector(&comp, P_SLOTS.0)?;
    // The rate: the first picture track's, else the first sound's.
    let mut rate = None;
    for want in [Essence::Picture, Essence::Sound] {
        for s in &slots {
            if rate.is_some() {
                break;
            }
            if let (Some(r), Some(seg)) = (s.rational(P_EDIT_RATE.0), ctx.r.strong(s, P_SEGMENT.0)?)
                && ctx.kind(&seg) == want
            {
                rate = Some(r);
            }
        }
    }
    let rate_units = rate.or_else(|| slots.iter().find_map(slot_rate)).unwrap_or((25, 1));
    let tl_rate = Rate::new(rate_units.0, rate_units.1);
    let mut tl = Timeline {
        name: comp.string(P_MOB_NAME.0).unwrap_or_else(|| "Sequence".into()),
        rate: tl_rate,
        start: 0,
        tracks: Vec::new(),
        markers: Vec::new(),
        metadata: keep.as_ref().map_or(json!({}), |k| k["timeline"].clone()),
    };
    let mut have_tc = false;
    let (mut v, mut a) = (0, 0);
    let mut event_slots = Vec::new();
    for s in &slots {
        if ctx.is(s, &EVENT_MOB_SLOT) {
            event_slots.push(s.clone());
            continue;
        }
        let Some(srate) = slot_rate(s) else { continue };
        let Some(seg) = ctx.r.strong(s, P_SEGMENT.0)? else { continue };
        let kind = ctx.kind(&seg);
        if kind == Essence::Timecode || ctx.is(&seg, &TIMECODE) {
            if !have_tc {
                let tc = if ctx.is(&seg, &TIMECODE) { Some(seg.clone()) } else { ctx.r.vector(&seg, P_COMPONENTS.0)?.into_iter().find(|c| ctx.r.is_a(&c.class, &TIMECODE)) };
                if let Some(tc) = tc {
                    tl.start = units(tc.i64(P_TC_START.0).unwrap_or(0), srate);
                    have_tc = true;
                }
            }
            continue;
        }
        if kind != Essence::Picture && kind != Essence::Sound {
            continue;
        }
        let picture = kind == Essence::Picture;
        // Avid stacks a sequence's picture tracks as the layers of a nested scope, the
        // bottom first: each is a track.
        let scope = if ctx.is(&seg, &NESTED_SCOPE) {
            Some(seg.clone())
        } else if ctx.is(&seg, &SEQUENCE) {
            let comps = ctx.r.vector(&seg, P_COMPONENTS.0)?;
            (comps.len() == 1 && ctx.is(&comps[0], &NESTED_SCOPE)).then(|| comps[0].clone())
        } else {
            None
        };
        let layers = match scope {
            Some(ns) => ctx.r.vector(&ns, P_NESTED_SLOTS.0)?,
            None => vec![seg.clone()],
        };
        for layer in layers {
            let n = if picture {
                v += 1;
                v
            } else {
                a += 1;
                a
            };
            let label = format!("{}{n}", if picture { "V" } else { "A" });
            if srate.0 * rate_units.1 != rate_units.0 * srate.1 {
                ctx.report.add("Tracks at another frame rate than the sequence's, brought in at their own times", label.clone());
            }
            let mut lay = Lay { rate: srate, clips: Vec::new(), track: label.clone(), picture };
            let fx = Fx::default();
            ctx.segment(&mut lay, &layer, 0, &fx, 0)?;
            let mut clips = lay.clips;
            clips.retain(|c| c.dur > 0);
            clips.sort_by_key(|c| c.start);
            if clip_only {
                let name = comp.string(P_MOB_NAME.0).unwrap_or_default();
                for c in &mut clips {
                    c.name = name.clone();
                    c.media.name = name.clone();
                }
            }
            tl.tracks.push(Track { name: label, kind: if picture { Kind::Video } else { Kind::Audio }, clips, metadata: json!({}) });
        }
    }
    if let Some(k) = &keep {
        if let Some(st) = k["start"].as_i64() {
            tl.start = st;
        }
        if let Some(ts) = k["tracks"].as_array() {
            for (t, kt) in tl.tracks.iter_mut().zip(ts) {
                if let Some(n) = kt["name"].as_str() {
                    t.name = n.to_string();
                }
                t.metadata = kt["metadata"].clone();
            }
        }
    }
    // Markers: editbrain's own exactly, else the file's.
    if let Some(ms) = keep.as_ref().and_then(|k| serde_json::from_value::<Vec<Marker>>(k["markers"].clone()).ok()) {
        tl.markers = ms;
    } else {
        let colour_pid = ctx.r.dynamic.get("CommentMarkerColor").copied();
        for s in &event_slots {
            let Some(srate) = slot_rate(s) else { continue };
            let Some(seg) = ctx.r.strong(s, P_SEGMENT.0)? else { continue };
            let events = if ctx.is(&seg, &SEQUENCE) { ctx.r.vector(&seg, P_COMPONENTS.0)? } else { vec![seg] };
            for e in events {
                if !ctx.is(&e, &EVENT) {
                    continue;
                }
                let colour = colour_pid
                    .and_then(|pid| e.raw(pid).filter(|d| d.len() >= 6).map(|d| colour_name(u16::from_le_bytes([d[0], d[1]]), u16::from_le_bytes([d[2], d[3]]), u16::from_le_bytes([d[4], d[5]]))))
                    .unwrap_or("RED");
                let dur = units(e.i64(P_LENGTH.0).unwrap_or(0), srate);
                tl.markers.push(Marker {
                    at: units(e.i64(P_POSITION.0).unwrap_or(0), srate),
                    dur: if dur <= tl_rate.frame() { 0 } else { dur },
                    name: e.string(P_COMMENT.0).unwrap_or_default(),
                    colour: colour.into(),
                    comment: String::new(),
                    metadata: json!({}),
                });
            }
        }
    }
    tl.markers.sort_by_key(|m| m.at);
    for t in &tl.tracks {
        for c in &t.clips {
            if c.media.path.is_none() && c.media.reel.is_none() {
                ctx.report.add("Clips with no file or reel to find them by", format!("{} ({})", c.name, place(&tl, &t.name, c.start)));
            }
        }
    }
    Ok((tl, ctx.report))
}
