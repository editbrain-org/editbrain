//! What plays where (docs/speed-spec.md; docs/engine.md, "What plays where"): which clip
//! time plays at a moment of an item and when a clip time or a file frame plays, through
//! its speed (GetItemTimes, and "retime" on GetTimeline's items); the shot a monitor is
//! on, for tracking, masks and stabilizing (GetShot), and a pass started by naming the
//! item (StartPass's `item` and `range`); what plays at a time as a clip and its time
//! (GetPlaying), Match frame and Reverse match frame; a picture pinned to a tracked
//! plane (PinToPlane).

use text::{tx, tx_later};
use anyhow::{Result, anyhow, bail, ensure};
use api::v1::{self, command::Kind as K};
use serde_json::{Value, json};
use timeline::speed::{Sound, Speed};
use timeline::{Flicks, Item, Project, Props, TrackKind};

use super::Controller;

/// Frames a stabilize pass looks at past each end of its item, where the file has them.
const HANDLES: i64 = 12;

/// The clip time playing at sequence time `t` of an item (outside it: as if it went on).
pub fn clip_at(props: &Props, start: Flicks, source_in: Flicks, t: Flicks) -> Flicks {
    source_in + timeline::speed::offset(props, source_in, t - start)
}

/// The sequence time clip time `at` plays at (a freeze: the item's start).
pub fn at_clip(props: &Props, start: Flicks, source_in: Flicks, at: Flicks) -> Flicks {
    match Speed::of(props) {
        Some(s) => start + s.duration_for(source_in, at - source_in).unwrap_or(0),
        None => start + (at - source_in),
    }
}

/// A percentage as it is said: two places at most, no trailing zeros.
fn percent_text(p: f64) -> String {
    let t = format!("{p:.2}");
    t.trim_end_matches('0').trim_end_matches('.').to_string()
}

/// What a retimed item says beside its name: "50%", "← 100%" backwards, "Freeze", a
/// ramp's range; with `sound`, how its sound goes after it.
fn label(s: &Speed, sound: bool) -> String {
    if let Some(r) = &s.ramp {
        let (lo, hi) = r.range();
        let (lo, hi) = (lo * 100.0, hi * 100.0);
        let mut text = if lo.round() != hi.round() { format!("Ramp {hi:.0}–{lo:.0}%") } else { format!("Ramp {lo:.0}%") };
        if sound {
            text += if s.sound == Sound::LeftOut { " sound left out" } else { " varispeed" };
        }
        return text;
    }
    if s.is_freeze() {
        return "Freeze".into();
    }
    let mut text = format!("{}%", percent_text(s.as_percent().abs()));
    if s.num < 0 {
        text = format!("\u{2190} {text}");
    }
    if sound {
        text += match s.sound {
            Sound::LeftOut => " sound left out",
            Sound::Varispeed => " varispeed",
            Sound::PitchKept => " pitch kept",
        };
    }
    text
}

/// "retime" of an item with a speed change, as GetTimeline and GetItemTimes give it;
/// None at 100%. `frame`: the sequence's.
pub fn retime(props: &Props, source_in: Flicks, dur: Flicks, frame: Flicks) -> Option<Value> {
    let s = Speed::of(props)?;
    let (lo, hi) = timeline::speed::span(props, source_in, dur, frame);
    let percent = match &s.ramp {
        Some(r) => r.speed_at(source_in as f64) * 100.0,
        None => s.as_percent(),
    };
    Some(json!({
        "rate": if s.num == 1 && s.den == 1 { Value::Null } else { json!([s.num, s.den]) },
        "ramp": s.ramp.is_some(),
        "percent": percent,
        "label": label(&s, false),
        "label_sound": label(&s, true),
        "silent": s.sound == Sound::LeftOut || s.is_freeze(),
        "span": [lo, hi],
    }))
}

/// The clip a subclip was made from, through every level, and the subclip's start in it.
fn root_of(p: &Project, clip: u64) -> (u64, Flicks) {
    let (mut clip, mut off) = (clip, 0);
    for _ in 0..32 {
        let Ok(o) = p.object(clip) else { break };
        let Some(timeline::Value::Int(parent)) = o.props.get(timeline::clip::SUBCLIP_OF) else { break };
        if *parent == 0 {
            break;
        }
        if let Some(timeline::Value::List(r)) = o.props.get(timeline::clip::RANGE)
            && let Some(timeline::Value::Int(s)) = r.first()
        {
            off += *s;
        }
        clip = *parent as u64;
    }
    (clip, off)
}

/// (the clip whose file an item plays, the offset from the item's source time to that
/// clip's time): a multicam piece's is its angle's clip; else its own.
fn played(p: &Project, item: &Item) -> Result<(u64, Flicks)> {
    let timeline::Source::Clip { clip, .. } = &item.source else { bail!(tx!("item {id} plays no clip", id = item.id)) };
    Ok(match p.item_angle_clip(item) {
        Ok(Some((c, offset, _))) => (c, offset),
        Ok(None) => (*clip, 0),
        Err(e) if p.is_multicam(*clip) => bail!("{e}"),
        Err(_) => (*clip, 0),
    })
}

fn name_of(p: &Project, id: u64) -> String {
    p.object(id).ok().and_then(|o| match o.props.get("editbrain.name") {
        Some(timeline::Value::Text(t)) => Some(t.clone()),
        _ => None,
    }).unwrap_or_default()
}

/// A shot: what GetShot answers, before its times are asked.
struct ShotOf {
    role: &'static str,
    clip: u64,
    item: Option<Item>,
    sequence: u64,
    track: u64,
    number: u32,
    t: Flicks,
    frame: i64,
    first: i64,
    last: i64,
    frames: i64,
    path: String,
    size: (u32, u32),
    rate: (i64, i64),
    /// The offset from clip (item source) time to the file's.
    offset: Flicks,
    /// The monitor's frame, flicks.
    monitor_frame: Flicks,
    marks: (Option<Flicks>, Option<Flicks>),
}

impl ShotOf {
    /// A file frame's length, flicks.
    fn file_frame(&self) -> Flicks {
        timeline::time::frame_flicks(self.rate.0, self.rate.1).unwrap_or(1).max(1)
    }

    /// The file frame playing at clip (item source) time `ct`.
    fn frame_of(&self, ct: Flicks) -> i64 {
        ((ct + self.offset) as f64 / self.file_frame() as f64 + 1e-6).floor() as i64
    }

    /// The last file frame playing before clip (item source) time `ct`.
    fn frame_before(&self, ct: Flicks) -> i64 {
        ((ct + self.offset) as f64 / self.file_frame() as f64 - 1e-6).ceil() as i64 - 1
    }

    /// The time file frame `f` starts playing at: the sequence's, or on the source
    /// monitor the clip's.
    fn time_of(&self, f: i64) -> Flicks {
        let ct = f * self.file_frame() - self.offset;
        match &self.item {
            Some(it) => at_clip(&it.props, it.start, it.source_in, ct),
            None => ct,
        }
    }

    fn monitor_frame_of(&self, f: i64) -> i64 {
        (self.time_of(f) as f64 / self.monitor_frame.max(1) as f64).round() as i64
    }

    /// The file frames in play between the monitor's marks.
    fn marked(&self) -> Option<(i64, i64)> {
        let (lo, hi) = (self.marks.0?, self.marks.1?);
        let (lo, hi) = (lo / self.monitor_frame.max(1), hi / self.monitor_frame.max(1));
        let mut inside = (self.first..=self.last).filter(|f| (lo..hi).contains(&self.monitor_frame_of(*f)));
        let first = inside.next()?;
        Some((first, inside.last().unwrap_or(first)))
    }

    fn json(&self, frames: &[i64]) -> Value {
        json!({
            "role": self.role, "clip": self.clip, "item": self.item.as_ref().map_or(0, |i| i.id), "sequence": self.sequence, "track": self.track, "number": self.number,
            "t": self.t, "frame": self.frame, "first": self.first, "last": self.last, "frames": self.frames, "path": self.path, "size": [self.size.0, self.size.1],
            "rate": [self.rate.0, self.rate.1], "marked": self.marked().map(|(a, b)| json!([a, b])),
            "at": frames.iter().map(|f| self.time_of(*f)).collect::<Vec<_>>(), "monitor_frames": frames.iter().map(|f| self.monitor_frame_of(*f)).collect::<Vec<_>>(),
        })
    }
}

impl Controller {
    /// The picture file a media key plays: (path, size, rate, frames); None for one that
    /// is no picture file.
    fn picture_file(&mut self, key: &str) -> Option<(String, (u32, u32), (i64, i64), i64)> {
        if !key.contains('#') {
            return None;
        }
        let c = self.media.clip(key).ok()?;
        (c.descriptor.width > 0).then(|| (c.path.to_string_lossy().into_owned(), (c.descriptor.width, c.descriptor.height), (c.rate.num as i64, c.rate.den as i64), c.frames()))
    }

    /// The picture file of a clip (a subclip's: its clip's): its media key and the
    /// offset from the clip's time to the file's.
    fn clip_picture_key(&self, clip: u64) -> Result<(String, Flicks)> {
        let p = self.editing.playing()?;
        let (root, off) = root_of(p, clip);
        let tracks = p.clip_tracks(root).map_err(|_| anyhow!(tx!("no clip {clip}")))?;
        let t = tracks.iter().find(|t| t.name.starts_with('V') && t.media.contains('#')).ok_or_else(|| anyhow!(tx!("clip {clip} has no picture")))?;
        Ok((t.media.clone(), t.offset + off))
    }

    /// A clip's picture file, whole: clip `clip`'s, or the one the source monitor has.
    fn clip_shot(&mut self, clip: u64) -> Result<Option<ShotOf>> {
        let m = if clip == 0 { self.monitor_of(v1::MonitorRole::Source) } else { super::marks_edit::Monitor::default() };
        let of = if clip == 0 { m.clip } else { clip };
        if of == 0 {
            return Ok(None);
        }
        let Ok((key, offset)) = self.clip_picture_key(of) else { return Ok(None) };
        let Some((path, size, rate, frames)) = self.picture_file(&key) else { return Ok(None) };
        let t = m.frame * m.frame_flicks;
        let marks = if clip == 0 { self.editing.marks(of).unwrap_or((None, None)) } else { (None, None) };
        let monitor_frame = if clip == 0 { m.frame_flicks } else { timeline::time::frame_flicks(rate.0, rate.1).unwrap_or(1) };
        let mut s = ShotOf {
            role: if clip == 0 { "source" } else { "clip" }, clip: of, item: None, sequence: 0, track: 0, number: 0, t, frame: 0, first: 0, last: (frames - 1).max(0), frames, path, size, rate, offset,
            monitor_frame, marks,
        };
        s.frame = s.frame_of(t);
        Ok(Some(s))
    }

    /// The shot a monitor is on, or sequence item `item`'s.
    fn shot(&mut self, role: v1::MonitorRole, item: u64) -> Result<Option<ShotOf>> {
        let role = if role == v1::MonitorRole::MonitorActive { self.active } else { role };
        if item == 0 && role == v1::MonitorRole::Source {
            return self.clip_shot(0);
        }
        // The item named, else the highest picture item under the record playhead that
        // plays a file (a title or a particle clip over the shot plays none).
        let rec = self.monitor_of(v1::MonitorRole::Record);
        let found: Vec<(u64, u64, u32, Item, String, Flicks)> = {
            let p = self.editing.playing()?;
            let of = |seq: u64, track: &timeline::Track, it: &Item| crate::playback::item_file(p, it).map(|(key, offset)| (seq, track.id, track.number, it.clone(), key, offset));
            if item != 0 {
                let (track, it) = p.item(item)?;
                let seq = p.track_sequence(track.id).unwrap_or(0);
                ensure!(track.kind == TrackKind::Video, tx!("item {item} isn't a picture"));
                of(seq, track, it).into_iter().collect()
            } else {
                if rec.sequence == 0 {
                    return Ok(None);
                }
                let t = rec.frame * rec.frame_flicks;
                let mut tracks: Vec<&timeline::Track> = p.sequence(rec.sequence)?.tracks.iter().filter(|t| t.kind == TrackKind::Video).collect();
                tracks.sort_by_key(|t| std::cmp::Reverse(t.number));
                tracks.into_iter().filter_map(|tr| tr.item_at(t).filter(|i| matches!(i.source, timeline::Source::Clip { .. })).and_then(|i| of(rec.sequence, tr, i))).collect()
            }
        };
        for (sequence, track, number, it, key, offset) in found {
            let Some((path, size, rate, frames)) = self.picture_file(&key) else { continue };
            let p = self.editing.playing()?;
            let seq = p.sequence(sequence)?;
            let frame_flicks = seq.frame();
            let clip = played(p, &it)?.0;
            let on_it = rec.sequence == sequence;
            let t = if on_it { rec.frame * rec.frame_flicks } else { it.start };
            let (lo, hi) = timeline::speed::span(&it.props, it.source_in, it.dur, frame_flicks);
            let marks = self.editing.marks(sequence).unwrap_or((None, None));
            let mut s = ShotOf { role: "record", clip, sequence, track, number, t, frame: 0, first: 0, last: 0, frames, path, size, rate, offset, monitor_frame: frame_flicks, marks, item: None };
            s.first = s.frame_of(lo).max(0);
            s.last = s.frame_before(hi).max(s.first);
            s.frame = s.frame_of(clip_at(&it.props, it.start, it.source_in, t.clamp(it.start, it.start + it.dur - 1)));
            s.item = Some(it);
            return Ok(Some(s));
        }
        Ok(None)
    }

    /// GetShot's answer.
    pub(super) fn shot_json(&mut self, q: &v1::GetShot) -> Result<Value> {
        let shot = if q.clip != 0 { self.clip_shot(q.clip)? } else { self.shot(q.monitor(), q.item)? };
        Ok(shot.map_or(Value::Null, |s| s.json(&q.frames)))
    }

    /// GetItemTimes's answer.
    pub(super) fn item_times_json(&mut self, q: &v1::GetItemTimes) -> Result<Value> {
        let (it, frame, file) = {
            let p = self.editing.playing()?;
            let (track, it) = p.item(q.item)?;
            let frame = p.track_sequence(track.id).ok().and_then(|s| p.sequence(s).ok()).map_or(1, |s| s.frame());
            (it.clone(), frame, if q.frames.is_empty() && q.at.is_empty() { None } else { crate::playback::item_file(p, it) })
        };
        let (start, source_in) = (q.start.unwrap_or(it.start), q.source_in.unwrap_or(it.source_in));
        // The file's frame length and the offset from the item's source time to the file's.
        let file = file.and_then(|(key, offset): (String, Flicks)| {
            let c = self.media.clip(&key).ok()?;
            Some((timeline::time::frame_flicks(c.rate.num as i64, c.rate.den as i64)?, offset))
        });
        let clip_times: Vec<Flicks> = q.at.iter().map(|t| clip_at(&it.props, start, source_in, *t)).collect();
        let frames = |of: &dyn Fn(Flicks, Flicks) -> Vec<Flicks>| file.map_or(Value::Null, |(cf, offset)| json!(of(cf, offset)));
        Ok(json!({
            "item": it.id, "start": start, "dur": it.dur, "source_in": source_in,
            "clip_at": clip_times,
            "at_clip": q.clip.iter().map(|s| at_clip(&it.props, start, source_in, *s)).collect::<Vec<_>>(),
            "at_frame": frames(&|cf, offset| q.frames.iter().map(|f| at_clip(&it.props, start, source_in, f * cf - offset)).collect()),
            "frame_at": frames(&|cf, offset| clip_times.iter().map(|ct| ((ct + offset) as f64 / cf as f64 + 1e-6).floor() as i64).collect()),
            "file_at": file.map_or(Value::Null, |(cf, offset)| json!(clip_times.iter().map(|ct| (ct + offset) as f64 / cf as f64).collect::<Vec<_>>())),
            "retime": retime(&it.props, source_in, it.dur, frame),
        }))
    }

    /// StartPass naming an item, or no file: the clip, the picture file and the frames
    /// found; a stabilize pass's track and model from the item's settings.
    pub(super) fn pass_found(&mut self, x: &v1::StartPass) -> Result<v1::StartPass> {
        let mut x = x.clone();
        if x.item == 0 {
            ensure!(x.range.is_empty(), tx!("a range ({range:?}) is an item's: name the item", range = x.range));
            if x.path.is_empty() && x.clip != 0 && x.kind != "constant" && x.kind != "segment" {
                x.path = self.clip_shot(x.clip)?.ok_or_else(|| anyhow!(tx!("clip {clip} has no picture", clip = x.clip)))?.path;
            }
            return Ok(x);
        }
        ensure!(matches!(x.range.as_str(), "" | "item" | "clip" | "marks"), tx!("range is \"item\", \"clip\" or \"marks\", not {range:?}", range = x.range));
        let s = self.shot(v1::MonitorRole::Record, x.item)?.ok_or_else(|| anyhow!(if x.kind == "stabilize" { tx!("Stabilize: choose a picture item that plays a clip") } else { tx!("a pass: choose a picture item that plays a clip") }))?;
        ensure!(x.clip == 0 || x.clip == s.clip, tx!("item {item} plays clip {clip}, not {asked}", item = x.item, clip = s.clip, asked = x.clip));
        x.clip = s.clip;
        if x.path.is_empty() {
            x.path = s.path.clone();
        }
        let handles = if x.kind == "stabilize" { HANDLES } else { 0 };
        match x.range.as_str() {
            "item" => (x.from_frame, x.to_frame) = ((s.first - handles).max(0), (s.last + handles).min((s.frames - 1).max(s.last))),
            "clip" => (x.from_frame, x.to_frame) = (0, (s.frames - 1).max(0)),
            "marks" => (x.from_frame, x.to_frame) = s.marked().ok_or_else(|| anyhow!(tx!("no frames of the item between the record monitor's marks: set marks first")))?,
            _ => {}
        }
        if x.kind == "stabilize" {
            let kept = crate::stabilize::Settings::of(&s.item.as_ref().expect("an item's shot").props);
            let mut params: Value = if x.params_json.trim().is_empty() { json!({}) } else { serde_json::from_str(&x.params_json).map_err(|e| anyhow!(tx!("params_json must be JSON: {e}")))? };
            if params.get("model").and_then(Value::as_str).is_none_or(str::is_empty) {
                params["model"] = kept.as_ref().map(|k| k.to_json()["model"].clone()).filter(|m| m.as_str().is_some_and(|m| !m.is_empty())).unwrap_or_else(|| json!("similarity"));
            }
            x.params_json = params.to_string();
            if x.track == 0 {
                x.track = kept.map_or(0, |k| k.track);
            }
            if x.name.is_empty() {
                x.name = "Stabilize".into();
            }
        }
        Ok(x)
    }

    /// A stabilize pass started on an item: the item set to use the pass's track, on.
    pub(super) fn pass_started(&mut self, x: &v1::StartPass, track: u64) -> Result<()> {
        if x.kind != "stabilize" || x.item == 0 {
            return Ok(());
        }
        let model = serde_json::from_str::<Value>(&x.params_json).ok().and_then(|p| p["model"].as_str().map(str::to_owned)).unwrap_or_else(|| "similarity".into());
        self.sub(K::SetStabilize(v1::SetStabilize { item: x.item, settings_json: json!({"track": track, "model": model, "on": true}).to_string(), label: text::tr(tx_later!("Stabilize")) }))?;
        Ok(())
    }

    /// The clip item at `at` of a sequence on the topmost track whose selector is on:
    /// picture from the highest, then sound from A1.
    fn item_under(&self, sequence: u64, at: Flicks) -> Result<Option<(u64, Item)>> {
        let on: Vec<u64> = self.record_tracks(sequence)?.iter().filter(|t| t.selected).map(|t| t.id).collect();
        let s = self.editing.playing()?.sequence(sequence)?;
        let chosen = |kind: TrackKind| s.tracks.iter().filter(|t| t.kind == kind && on.contains(&t.id)).collect::<Vec<_>>();
        let order = chosen(TrackKind::Video).into_iter().rev().chain(chosen(TrackKind::Audio));
        Ok(order.filter_map(|t| t.item_at(at).filter(|i| matches!(i.source, timeline::Source::Clip { .. })).map(|i| (t.id, i.clone()))).next())
    }

    /// The first bin (no scene's takes) each object is listed in.
    fn bins_holding(&mut self) -> Result<std::collections::BTreeMap<u64, (u64, String)>> {
        let bins: Vec<Value> = serde_json::from_str(&self.editing.objects(&["editbrain.bin".to_string()], &[])?.json)?;
        let mut out = std::collections::BTreeMap::new();
        for b in &bins {
            let props = &b["props"];
            if props.get("editbrain.scene_of").is_some_and(|v| !v.is_null() && v.as_u64() != Some(0) && v.as_str() != Some("")) {
                continue;
            }
            for i in props["editbrain.contents"].as_array().into_iter().flatten().filter_map(Value::as_u64) {
                out.entry(i).or_insert_with(|| (b["id"].as_u64().unwrap_or(0), props["editbrain.name"].as_str().unwrap_or("").to_string()));
            }
        }
        Ok(out)
    }

    /// GetPlaying's answer.
    pub(super) fn playing_json(&mut self, q: &v1::GetPlaying) -> Result<Value> {
        let m = self.monitor_of(self.active);
        let nothing = json!({"item": 0, "track": 0, "clip": 0, "time": 0, "played": null, "root": null, "in": []});
        let (item, track, clip, time, played_as) = if q.clip != 0 {
            (0, 0, q.clip, 0, (q.clip, 0))
        } else if q.item != 0 || q.sequence != 0 || m.sequence != 0 {
            let (track, it, at) = if q.item != 0 {
                let (track, it) = self.editing.playing()?.item(q.item)?;
                (track.id, it.clone(), q.at.unwrap_or(it.start))
            } else {
                let seq = if q.sequence != 0 { q.sequence } else { m.sequence };
                let at = q.at.unwrap_or(if m.sequence == seq { m.frame * m.frame_flicks } else { 0 });
                let Some((track, it)) = self.item_under(seq, at)? else { return Ok(nothing) };
                (track, it, at)
            };
            let p = self.editing.playing()?;
            let timeline::Source::Clip { clip, .. } = &it.source else { return Ok(nothing) };
            let time = clip_at(&it.props, it.start, it.source_in, at);
            let (pc, shift) = played(p, &it)?;
            (it.id, track, *clip, time, (pc, time + shift))
        } else if m.clip != 0 {
            let at = q.at.unwrap_or(m.frame * m.frame_flicks);
            (0, 0, m.clip, at, (m.clip, at))
        } else {
            bail!(tx!("nothing is loaded in the monitor"));
        };
        let holding = self.bins_holding()?;
        let p = self.editing.playing()?;
        let (root, off) = root_of(p, played_as.0);
        let mut tries = vec![clip, played_as.0];
        for c in tries.clone() {
            tries.push(root_of(p, c).0);
        }
        let mut seen = Vec::new();
        tries.retain(|c| !seen.contains(c) && { seen.push(*c); true });
        let within: Vec<Value> = tries.iter().map(|c| json!({"clip": c, "name": name_of(p, *c), "bins": holding.get(c).map(|(id, name)| json!({"id": id, "name": name})).into_iter().collect::<Vec<_>>()})).collect();
        Ok(json!({"item": item, "track": track, "clip": clip, "time": time, "played": {"clip": played_as.0, "time": played_as.1},
                  "root": {"clip": root, "time": played_as.1 + off}, "in": within}))
    }

    /// MatchFrame.
    pub(super) fn match_frame(&mut self, x: &v1::MatchFrame) -> Result<(u64, String)> {
        let m = self.monitor_of(self.active);
        let (clip, time) = if x.item != 0 || m.sequence != 0 {
            let got = self.playing_json(&v1::GetPlaying { item: x.item, at: x.at, ..Default::default() })?;
            ensure!(got["clip"].as_u64() != Some(0), "{}", if x.item != 0 { "that item plays no clip" } else { "no clip under the playhead on the selected tracks" });
            (got["played"]["clip"].as_u64().unwrap_or(0), got["played"]["time"].as_i64().unwrap_or(0))
        } else {
            ensure!(m.clip != 0, tx!("nothing is loaded in the monitor"));
            let (root, off) = root_of(self.editing.playing()?, m.clip);
            ensure!(root != m.clip, tx!("this is the clip itself, not a subclip: Match frame works from a sequence or a subclip"));
            (root, off + m.frame * m.frame_flicks)
        };
        // Opened parked there, so that frame is the only one decoded; marked in at it,
        // its mark out kept unless before it.
        self.sub(K::SetMonitor(v1::SetMonitor { monitor: v1::MonitorRole::Source as i32 }))?;
        self.sub(K::OpenSession(v1::OpenSession { clip, start_at: time.max(0), ..Default::default() }))?;
        let src = self.monitor_of(v1::MonitorRole::Source);
        let mark_in = src.frame * src.frame_flicks;
        let out = self.editing.marks(clip)?.1;
        self.sub(K::SetMarks(v1::SetMarks { target: clip, r#in: Some(mark_in), out: None, clear_in: false, clear_out: out.is_some_and(|o| o <= mark_in) }))?;
        Ok((0, json!({"clip": clip, "time": time, "frame": src.frame}).to_string()))
    }

    /// ReverseMatchFrame.
    pub(super) fn reverse_match_frame(&mut self) -> Result<(u64, String)> {
        let (src, rec) = (self.monitor_of(v1::MonitorRole::Source), self.monitor_of(v1::MonitorRole::Record));
        ensure!(src.clip != 0, tx!("load a clip in the source monitor"));
        ensure!(rec.sequence != 0, tx!("load a sequence in the record monitor"));
        let on: Vec<u64> = self.record_tracks(rec.sequence)?.iter().filter(|t| t.selected).map(|t| t.id).collect();
        let p = self.editing.playing()?;
        let (root, off) = root_of(p, src.clip);
        let want = off + src.frame * src.frame_flicks; // the frame's time in the clip it was made from
        let seq = p.sequence(rec.sequence)?;
        let frame = seq.frame();
        let mut found = std::collections::BTreeSet::new();
        for t in seq.tracks.iter().filter(|t| on.contains(&t.id)) {
            for it in t.items.iter().filter(|i| matches!(i.source, timeline::Source::Clip { .. })) {
                let Ok((c, shift)) = played(p, it) else { continue };
                let (r, o) = root_of(p, c);
                if r != root {
                    continue;
                }
                // The frame's time as the item's source has it, if the item plays it.
                let at = want - o - shift;
                let (lo, hi) = timeline::speed::span(&it.props, it.source_in, it.dur, frame);
                if (lo..hi).contains(&at) {
                    found.insert(at_clip(&it.props, it.start, it.source_in, at).clamp(it.start, it.start + it.dur - 1) / frame);
                }
            }
        }
        let to = found.iter().copied().find(|n| *n > rec.frame).or_else(|| found.first().copied()).ok_or_else(|| anyhow!(tx!("that frame is not in the record monitor's sequence on the selected tracks")))?;
        self.sub(K::SetMonitor(v1::SetMonitor { monitor: v1::MonitorRole::Record as i32 }))?;
        self.sub(K::SeekFrame(v1::SeekFrame { frame: to }))?;
        Ok((0, json!({"frame": to, "frames": found}).to_string()))
    }

    /// PinToPlane.
    pub(super) fn pin_to_plane(&mut self, x: &v1::PinToPlane) -> Result<(u64, String)> {
        let (name, corners, samples, clip) = {
            let p = self.editing.playing()?;
            let a = p.annotations.get(&x.track).ok_or_else(|| anyhow!(tx!("no track {track}", track = x.track)))?;
            ensure!(a.kind == timeline::tracks::PLANE, tx!("track {track} isn't a plane", track = x.track));
            let props = serde_json::to_value(&a.props)?;
            let corners: Vec<[f64; 2]> = serde_json::from_value(props["track.corners"].clone()).map_err(|_| anyhow!(tx!("the plane has no corners")))?;
            ensure!(corners.len() == 4, tx!("the plane has no corners"));
            (props[timeline::tracks::NAME].as_str().unwrap_or("the plane").to_string(), corners, timeline::tracks::parse(&props[timeline::tracks::SAMPLES]), a.target)
        };
        // The picture to pin, and the shot under it: the plane's clip's.
        let (item, shot) = if x.item != 0 {
            let (pin, seq_tracks): (Item, Vec<(u32, Option<Item>)>) = {
                let p = self.editing.playing()?;
                let (track, it) = p.item(x.item)?;
                ensure!(track.kind == TrackKind::Video, tx!("item {item} isn't a picture", item = x.item));
                let seq = p.sequence(p.track_sequence(track.id)?)?;
                let mut below: Vec<&timeline::Track> = seq.tracks.iter().filter(|t| t.kind == TrackKind::Video && t.number < track.number).collect();
                below.sort_by_key(|t| std::cmp::Reverse(t.number));
                (it.clone(), below.iter().map(|t| (t.number, t.items_in(it.start, it.start + it.dur).iter().find(|i| played(p, i).is_ok_and(|(c, _)| c == clip)).cloned())).collect())
            };
            let under = seq_tracks.into_iter().find_map(|(_, i)| i).ok_or_else(|| anyhow!(tx!("Pin a picture: the plane's shot isn't under that picture")))?;
            (pin, self.shot(v1::MonitorRole::Record, under.id)?.ok_or_else(|| anyhow!(tx!("the plane's shot plays no picture file")))?)
        } else {
            let shot = self.shot(v1::MonitorRole::Record, 0)?.filter(|s| s.clip == clip).ok_or_else(|| anyhow!(tx!("Pin a picture: put the record monitor on the plane's shot")))?;
            let p = self.editing.playing()?;
            let mut above: Vec<&timeline::Track> = p.sequence(shot.sequence)?.tracks.iter().filter(|t| t.kind == TrackKind::Video && t.number > shot.number).collect();
            above.sort_by_key(|t| t.number);
            let pin = above.iter().find_map(|t| t.item_at(shot.t)).cloned().ok_or_else(|| anyhow!(tx!("Pin a picture: cut the picture onto the track above the shot first")))?;
            (pin, shot)
        };
        let mut keys: Vec<(Flicks, Vec<f64>)> = Vec::new();
        for s in &samples {
            let f = s[0] as i64;
            let at = shot.time_of(f);
            if !(item.start..item.start + item.dur).contains(&at) {
                continue;
            }
            let Some(h) = timeline::tracks::at(&samples, f as f64).filter(|h| h.len() >= 9) else { continue };
            let v: Vec<f64> = corners
                .iter()
                .flat_map(|c| {
                    let w = h[6] * c[0] + h[7] * c[1] + h[8];
                    [(h[0] * c[0] + h[1] * c[1] + h[2]) / w, (h[3] * c[0] + h[4] * c[1] + h[5]) / w]
                })
                .map(|v| (v * 1e6).round() / 1e6)
                .collect();
            keys.push((clip_at(&item.props, item.start, item.source_in, at), v));
        }
        ensure!(!keys.is_empty(), tx!("Pin a picture: the plane isn't tracked over that clip's frames"));
        keys.sort_by_key(|k| k.0);
        keys.dedup_by_key(|k| k.0);
        let mut all = serde_json::to_value(item.props.get(timeline::keys::KEYS)).ok().filter(Value::is_object).unwrap_or_else(|| json!({}));
        all["corners"] = keys.iter().map(|(at, v)| json!({"at": at, "v": v})).collect();
        let label = if x.label.is_empty() { tx!("Pin to {name}").shown() } else { x.label.clone() };
        let n = keys.len();
        self.one_step(&label, |c| c.sub(K::SetProperty(v1::SetProperty { target: item.id, key: timeline::keys::KEYS.into(), value_json: all.to_string(), remove: false })))?;
        Ok((0, json!({"item": item.id, "keys": n, "plane": name}).to_string()))
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    const S: i64 = timeline::time::FLICKS_PER_SECOND;

    fn props(v: Value) -> Props {
        serde_json::from_value(v).unwrap()
    }

    #[test]
    fn an_item_says_its_speed() {
        assert_eq!(retime(&props(json!({})), 0, S, S / 24), None, "100%: nothing to say");
        let half = retime(&props(json!({"editbrain.speed": {"rate": [1, 2]}})), 3 * S, 4 * S, S / 24).unwrap();
        assert_eq!((half["label"].as_str(), half["label_sound"].as_str(), half["silent"].as_bool()), (Some("50%"), Some("50% sound left out"), Some(true)));
        assert_eq!((half["rate"].clone(), half["percent"].as_f64(), half["span"].clone(), half["ramp"].as_bool()), (json!([1, 2]), Some(50.0), json!([3 * S, 5 * S]), Some(false)));
        let back = retime(&props(json!({"editbrain.speed": {"rate": [-1, 1], "sound": "varispeed"}})), 3 * S, S, S / 24).unwrap();
        assert_eq!((back["label"].as_str(), back["label_sound"].as_str(), back["silent"].as_bool()), (Some("\u{2190} 100%"), Some("\u{2190} 100% varispeed"), Some(false)));
        assert_eq!(back["span"], json!([3 * S - (S - S / 24), 3 * S + S / 24]), "backwards: the clip before its source in, to the frame at it");
        let freeze = retime(&props(json!({"editbrain.speed": {"rate": [0, 1], "sound": "pitch_kept"}})), S, S, S / 24).unwrap();
        assert_eq!((freeze["label"].as_str(), freeze["silent"].as_bool(), freeze["span"].clone()), (Some("Freeze"), Some(true), json!([S, S + S / 24])));
        let odd = retime(&props(json!({"editbrain.speed": {"rate": [1001, 1000], "sound": "pitch_kept"}})), 0, S, S / 24).unwrap();
        assert_eq!(odd["label_sound"].as_str(), Some("100.1% pitch kept"));
        let ramp = retime(&props(json!({"editbrain.keys": {"speed": [{"at": 0, "v": [100.0]}, {"at": 2 * S, "v": [25.0]}]}})), 0, S, S / 24).unwrap();
        assert_eq!((ramp["label"].as_str(), ramp["rate"].clone(), ramp["ramp"].as_bool(), ramp["percent"].as_f64()), (Some("Ramp 100–25%"), Value::Null, Some(true), Some(100.0)));
    }

    #[test]
    fn clip_times_and_sequence_times_through_a_speed() {
        let plain = props(json!({}));
        assert_eq!((clip_at(&plain, 10 * S, 3 * S, 11 * S), at_clip(&plain, 10 * S, 3 * S, 4 * S)), (4 * S, 11 * S));
        let half = props(json!({"editbrain.speed": {"rate": [1, 2]}}));
        assert_eq!((clip_at(&half, 10 * S, 3 * S, 12 * S), at_clip(&half, 10 * S, 3 * S, 4 * S)), (4 * S, 12 * S));
        let back = props(json!({"editbrain.speed": {"rate": [-1, 1]}}));
        assert_eq!((clip_at(&back, 10 * S, 3 * S, 11 * S), at_clip(&back, 10 * S, 3 * S, 2 * S)), (2 * S, 11 * S));
        let freeze = props(json!({"editbrain.speed": {"rate": [0, 1]}}));
        assert_eq!((clip_at(&freeze, 10 * S, 3 * S, 11 * S), at_clip(&freeze, 10 * S, 3 * S, 5 * S)), (3 * S, 10 * S), "a freeze: one clip time, played from its start");
    }

    #[test]
    fn a_subclips_root() {
        let mut p = Project::default();
        p.add_object("editbrain.bin", Props::new()).unwrap(); // a first object: no clip's id is 0
        let clip = p.add_object(timeline::clip::CLIP, Props::new()).unwrap().0;
        let sub = |p: &mut Project, of: u64, from: i64| {
            p.add_object(timeline::clip::CLIP, props(json!({"editbrain.subclip_of": of, "editbrain.range": [from, S]}))).unwrap().0
        };
        let a = sub(&mut p, clip, 5 * S);
        let b = sub(&mut p, a, 2 * S);
        assert_eq!((root_of(&p, clip), root_of(&p, a), root_of(&p, b)), ((clip, 0), (clip, 5 * S), (clip, 7 * S)));
    }
}
