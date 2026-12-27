//! SolveSync and BuildGroups (docs/sync-multicam-spec.md, "Sync solver" and "Groups:
//! building and changing"): every source placed on one event clock by its sound, with
//! drift, then the sources clustered into event groups.
//!
//! SolveSync reads each source's analysis channel (the sync report's loudest clean one)
//! at 8 kHz, takes the master recorder as the reference (the longest sound file, else
//! the longest clip with sound; its own timecode or time reference, if it has one, makes
//! the event clock time of day), and places the rest against what is placed already:
//! the master first, then any source placed, so a camera that only overlaps other
//! cameras is still placed. Each match is searched around the timecode estimate where
//! the report says it can be trusted, else over the whole overlap; drift is the line
//! fitted through windows along the overlap (audio_dsp::sync_solve::pair). Once placed,
//! every other overlapping pair is matched too, and the offsets are solved together by
//! least squares over all the matches (the master and locked sources fixed). Ambiguous
//! matches (a loop of music) are flagged and never written. Picture with no sound is
//! placed by its timecode when that can be trusted, else left for a mark. Self-synced
//! clips are skipped. Locked sources are kept as they are. What it finds is written as
//! each clip's sync entry, one undo step; the reply says what happened to every clip.

use text::tx;
use std::collections::BTreeMap;

use anyhow::{Context, Result, ensure};
use audio_dsp::sync_solve::{PairFit, RATE, analysis, pair};
use serde_json::{Value as J, json};
use timeline::{Change, Project, SyncEntry, Value};

use crate::playback::MediaCache;

const SEC: i64 = 705_600_000;

/// A source's analysis channel at 8 kHz.
fn signal(p: &Project, media: &mut MediaCache, clip: u64, track: &str) -> Result<Vec<f32>> {
    let t = p.clip_tracks(clip)?.into_iter().find(|t| t.name == track).with_context(|| tx!("clip {clip} has no {track}"))?;
    let file = media.audio(&t.media)?;
    let ch = t.channel as usize;
    ensure!(ch < file.tracks.len(), tx!("{media} has no channel {ch}", media = t.media, ch = ch + 1));
    let n = file.tracks[ch].samples as i64;
    let chunk = 48_000 * 60;
    let mut out = Vec::with_capacity((n / 6) as usize + 8);
    let mut buf = vec![0f32; chunk as usize];
    let mut scratch = Vec::new();
    let mut at = 0i64;
    while at < n {
        let len = chunk.min(n - at) as usize;
        file.read(ch, at, &mut buf[..len], &mut scratch)?;
        out.extend(analysis(&buf[..len]));
        at += len as i64;
    }
    Ok(out)
}

struct Source {
    clip: u64,
    name: String,
    sig: Vec<f32>,
    /// Where it starts by its timecode, flicks from midnight, if usable.
    start: Option<i64>,
    /// Where its timecode says it starts, usable or not (to say how far off it was).
    said: Option<i64>,
    length: i64,
}

#[derive(Clone)]
struct Placed {
    /// Event-clock seconds from the master's start at the source's time 0.
    off: f64,
    rate: f64,
    confidence: f64,
    method: &'static str,
    against: Option<u64>,
    fit: Option<PairFit>,
    fixed: bool,
}

/// Windows a clip's own fit needs for its rate to stand on its own.
const RATE_WINDOWS: usize = 6;
/// Further than this from its device session's rate, a well-matched clip is another
/// session (a power cycle, a jam): it keeps its own.
const SESSION_PPM: f64 = 50.0;

/// For each placed clip (its device, its rate, its fit's windows, fixed): the rate it
/// takes from its device's session, or None to keep its own. A device's well-matched
/// clips (enough windows) fall into sessions of rates within SESSION_PPM of each other
/// (another session: a power cycle, a jam); a session's rate is its clips' window-weighted
/// mean, and a clip with too few windows takes the rate of its device's biggest session.
fn session_rates(entries: &[(&str, f64, usize, bool)]) -> Vec<Option<f64>> {
    // device -> sessions as (sum of rate * windows, windows)
    let mut sessions: BTreeMap<&str, Vec<(f64, f64)>> = BTreeMap::new();
    let mut good: Vec<&(&str, f64, usize, bool)> = entries.iter().filter(|(d, _, w, fixed)| !d.is_empty() && !*fixed && *w >= RATE_WINDOWS).collect();
    good.sort_by(|a, b| b.2.cmp(&a.2));
    for &&(d, r, w, _) in &good {
        let list = sessions.entry(d).or_default();
        match list.iter_mut().find(|(sum, n)| (sum / n - r).abs() * 1e6 <= SESSION_PPM) {
            Some(s) => {
                s.0 += r * w as f64;
                s.1 += w as f64;
            }
            None => list.push((r * w as f64, w as f64)),
        }
    }
    entries
        .iter()
        .map(|&(d, _, w, fixed)| {
            if fixed || w >= RATE_WINDOWS {
                return None;
            }
            let (sum, n) = sessions.get(d)?.iter().copied().max_by(|a, b| a.1.total_cmp(&b.1))?;
            Some(sum / n)
        })
        .collect()
}

/// Solve: see the module's notes. `options`: {"master": clip id, "window": seconds
/// searched around a timecode estimate (3)}. Returns (the changes to make, the reply).
pub fn solve(p: &Project, media: &mut MediaCache, clips: &[u64], options: &J) -> Result<(Vec<Change>, J)> {
    let t0 = std::time::Instant::now();
    let report = crate::sync_report::check(p, media, clips)?;
    let t_report = t0.elapsed();
    let window = options.get("window").and_then(J::as_f64).unwrap_or(3.0);
    // Self-synced clips matched too: the cameras of a take, each with its own sound.
    let all = options.get("all").and_then(J::as_bool).unwrap_or(false);
    let place = options.get("place").and_then(J::as_bool).unwrap_or(true);
    // Locked sources matched afresh too (the multicam asked for is by their sound).
    let locks = options.get("locks").and_then(J::as_bool).unwrap_or(true);
    let role = |id: u64| -> String {
        p.sync_role(id).unwrap_or_else(|| report["roles"].get(id.to_string()).and_then(J::as_str).unwrap_or("").to_string())
    };
    let mut out_clips: BTreeMap<u64, J> = BTreeMap::new();
    let mut sources: Vec<Source> = Vec::new();
    let mut picture_only = Vec::new();
    for c in report["clips"].as_array().into_iter().flatten() {
        let id = c["id"].as_u64().unwrap_or(0);
        let name = c["name"].as_str().unwrap_or("").to_string();
        let r = role(id);
        if r == "self" && !all {
            out_clips.insert(id, json!({"id": id, "name": name, "placed": false, "why": "self-synced: nothing to sync"}));
            continue;
        }
        let start = if c["timecode_usable"] == true { c["start"].as_i64() } else { None };
        let length = c["length"].as_i64().unwrap_or(0);
        match c["analysis_channel"].as_str() {
            Some(track) => match signal(p, media, id, track) {
                Ok(sig) => sources.push(Source { clip: id, name, sig, start, said: c["start"].as_i64(), length }),
                Err(e) => {
                    out_clips.insert(id, json!({"id": id, "name": name, "placed": false, "why": format!("its sound could not be read: {e:#}")}));
                }
            },
            None => picture_only.push((id, name, start, length)),
        }
    }
    ensure!(!sources.is_empty(), tx!("no clip with sound to sync"));
    let t_read = t0.elapsed();
    // The master: chosen, else the longest sound file, else the longest with sound.
    let master = options
        .get("master")
        .and_then(J::as_u64)
        .and_then(|m| sources.iter().position(|s| s.clip == m))
        .or_else(|| sources.iter().enumerate().filter(|(_, s)| role(s.clip) == "sound").max_by_key(|(_, s)| s.sig.len()).map(|(i, _)| i))
        .or_else(|| sources.iter().enumerate().max_by_key(|(_, s)| s.sig.len()).map(|(i, _)| i))
        .expect("some");
    let m_clip = sources[master].clip;
    // The event clock: the master's own entry if it has one, else its start time of day.
    let m_entry = p.sync_entry(m_clip).ok().flatten();
    let m_offset = m_entry.as_ref().map(|e| e.offset).or(sources[master].start).unwrap_or(0);
    let m_start = sources[master].start;
    let mut placed: BTreeMap<usize, Placed> = BTreeMap::new();
    placed.insert(master, Placed { off: 0.0, rate: m_entry.as_ref().map_or(1.0, |e| e.rate), confidence: 1.0, method: "reference", against: None, fit: None, fixed: true });
    // Locked sources are fixed where they are.
    for (i, s) in sources.iter().enumerate() {
        if i != master
            && locks
            && let Ok(Some(e)) = p.sync_entry(s.clip)
            && e.locked
        {
            placed.insert(i, Placed { off: (e.offset - m_offset) as f64 / SEC as f64, rate: e.rate, confidence: e.confidence, method: "locked", against: None, fit: None, fixed: true });
        }
    }
    // Place the rest against what is placed: first every source against the master, all
    // at once on as many threads as there are; then the rest against any placed.
    let mut ambiguous: BTreeMap<usize, PairFit> = BTreeMap::new();
    let mut edges: Vec<(usize, usize, PairFit)> = Vec::new();
    let estimate = |u: usize, v: usize, rate: f64| match (sources[u].start, sources[v].start) {
        (Some(su), Some(sv)) => Some((su - sv) as f64 / SEC as f64 / rate),
        _ => None,
    };
    let todo: Vec<usize> = (0..sources.len()).filter(|u| !placed.contains_key(u)).collect();
    let m_rate = placed[&master].rate;
    let firsts: Vec<(usize, Option<PairFit>)> = std::thread::scope(|sc| {
        let hs: Vec<_> = todo
            .iter()
            .map(|&u| {
                let (a, b, est) = (&sources[master].sig, &sources[u].sig, estimate(u, master, m_rate));
                sc.spawn(move || (u, pair(a, b, est, window).filter(|f| !f.ambiguous && f.confidence >= 0.35).or_else(|| est.and_then(|_| pair(a, b, None, 0.0)))))
            })
            .collect();
        hs.into_iter().map(|h| h.join().expect("a match thread")).collect()
    });
    for (u, fit) in firsts {
        let Some(fit) = fit else { continue };
        if fit.ambiguous {
            ambiguous.insert(u, fit);
        } else if fit.confidence >= 0.35 {
            placed.insert(u, Placed { off: m_rate * fit.offset, rate: m_rate * fit.rate, confidence: fit.confidence, method: "audio", against: Some(m_clip), fit: Some(fit.clone()), fixed: false });
            edges.push((u, master, fit));
        }
    }
    loop {
        let mut progress = false;
        for u in 0..sources.len() {
            // Ambiguous against the master is its sound's doing: no other match is trusted.
            if placed.contains_key(&u) || ambiguous.contains_key(&u) {
                continue;
            }
            let mut order: Vec<usize> = placed.keys().copied().collect();
            order.retain(|&v| v != master);
            order.sort();
            for v in order {
                let pv = placed[&v].clone();
                // Estimate: where u's 0 falls in v's time, by timecode, if both can be trusted.
                let est = match (sources[u].start, sources[v].start) {
                    (Some(su), Some(sv)) => Some((su - sv) as f64 / SEC as f64 / pv.rate),
                    _ => None,
                };
                let Some(fit) = pair(&sources[v].sig, &sources[u].sig, est, window).or_else(|| est.and_then(|_| pair(&sources[v].sig, &sources[u].sig, None, 0.0))) else { continue };
                if fit.ambiguous || fit.confidence < 0.35 {
                    if fit.ambiguous {
                        ambiguous.insert(u, fit);
                    }
                    continue;
                }
                placed.insert(u, Placed { off: pv.off + pv.rate * fit.offset, rate: pv.rate * fit.rate, confidence: fit.confidence, method: "audio", against: Some(sources[v].clip), fit: Some(fit.clone()), fixed: false });
                edges.push((u, v, fit));
                ambiguous.remove(&u);
                progress = true;
                break;
            }
        }
        if !progress || placed.len() == sources.len() {
            break;
        }
    }
    let t_place = t0.elapsed();
    // Every other overlapping pair matched too, then the offsets solved together.
    let keys: Vec<usize> = placed.keys().copied().collect();
    let mut jobs = Vec::new();
    for (a, &u) in keys.iter().enumerate() {
        for &v in &keys[..a] {
            if edges.iter().any(|(x, y, _)| (*x == u && *y == v) || (*x == v && *y == u)) {
                continue;
            }
            let (pu, pv) = (&placed[&u], &placed[&v]);
            let (su, eu) = (pu.off, pu.off + sources[u].sig.len() as f64 / RATE as f64 * pu.rate);
            let (sv, ev) = (pv.off, pv.off + sources[v].sig.len() as f64 / RATE as f64 * pv.rate);
            if eu.min(ev) - su.max(sv) >= 5.0 {
                jobs.push((u, v, (pu.off - pv.off) / pv.rate));
            }
        }
    }
    let more: Vec<(usize, usize, Option<PairFit>)> = std::thread::scope(|sc| {
        let hs: Vec<_> = jobs
            .iter()
            .map(|&(u, v, est)| {
                let (a, b) = (&sources[v].sig, &sources[u].sig);
                sc.spawn(move || (u, v, pair(a, b, Some(est), 0.5)))
            })
            .collect();
        hs.into_iter().map(|h| h.join().expect("a match thread")).collect()
    });
    for (u, v, fit) in more {
        if let Some(fit) = fit.filter(|f| !f.ambiguous && f.confidence >= 0.35) {
            edges.push((u, v, fit));
        }
    }
    for _ in 0..100 {
        let mut moved = 0.0f64;
        for &u in &keys {
            if placed[&u].fixed {
                continue;
            }
            let (mut sum, mut w) = (0.0, 0.0);
            for (x, y, fit) in &edges {
                let c = fit.confidence.max(0.05);
                if *x == u {
                    let pv = &placed[y];
                    sum += c * (pv.off + pv.rate * fit.offset);
                    w += c;
                } else if *y == u {
                    let pv = &placed[x];
                    // u's 0 in x's time: x's 0 is at fit.offset in u's: u's 0 at -offset/rate.
                    sum += c * (pv.off - pv.rate * fit.offset / fit.rate);
                    w += c;
                }
            }
            if w > 0.0 {
                let new = sum / w;
                let pu = placed.get_mut(&u).unwrap();
                moved = moved.max((new - pu.off).abs());
                pu.off = new;
            }
        }
        if moved < 1e-7 {
            break;
        }
    }
    eprintln!("solve sync: report {:?}, read {:?}, placed {:?}, all {:?}", t_report, t_read - t_report, t_place - t_read, t0.elapsed() - t_place);
    // A device's clips with too few matches for a rate of their own take their device
    // session's (the spec: the rate is a device session's, between jams or power cycles).
    let device_of: BTreeMap<u64, String> = report["clips"].as_array().into_iter().flatten().filter_map(|c| Some((c["id"].as_u64()?, c["device"].as_str()?.to_string()))).collect();
    let entries: Vec<(usize, String, f64, usize, bool)> = placed
        .iter()
        .map(|(&i, pl)| (i, device_of.get(&sources[i].clip).cloned().unwrap_or_default(), pl.rate, pl.fit.as_ref().map_or(0, |f| f.windows), pl.fixed || pl.method == "timecode"))
        .collect();
    let pooled = session_rates(&entries.iter().map(|(_, d, r, w, f)| (d.as_str(), *r, *w, *f)).collect::<Vec<_>>());
    let mut from_session: std::collections::BTreeSet<usize> = Default::default();
    for ((i, ..), r) in entries.iter().zip(pooled) {
        if let Some(r) = r {
            placed.get_mut(i).expect("placed").rate = r;
            from_session.insert(*i);
        }
    }
    // Write each placed source; say what happened to every one.
    let mut changes = Vec::new();
    let frame = 1.0 / 24.0;
    for (i, s) in sources.iter().enumerate() {
        let Some(pl) = placed.get(&i) else {
            let why = match ambiguous.get(&i) {
                // A few seconds of sound fit a long take in more than one place.
                Some(f) if s.length < 20 * SEC => {
                    format!("it is {:.0} s long, too short to place for sure by its sound (it fits more than one place: peak {:.1}, next {:.2}×): line it up by marks or timecode", s.length as f64 / SEC as f64, f.peak, f.distinct)
                }
                Some(f) => format!("its sound matches more than one place (a repeating sound?): not accepted (peak {:.1}, next {:.2}×)", f.peak, f.distinct),
                None => "its sound matched nothing placed".into(),
            };
            out_clips.insert(s.clip, json!({"id": s.clip, "name": s.name, "placed": false, "ambiguous": ambiguous.contains_key(&i), "why": why}));
            continue;
        };
        let offset = m_offset + (pl.off * SEC as f64).round() as i64;
        let drift_ms = (pl.rate - 1.0).abs() * s.length as f64 / SEC as f64 * 1000.0;
        out_clips.insert(
            s.clip,
            json!({"id": s.clip, "name": s.name, "placed": true, "method": pl.method, "offset": offset, "rate": pl.rate, "ppm": (pl.rate - 1.0) * 1e6,
                   "confidence": (pl.confidence * 1000.0).round() / 1000.0, "against": pl.against,
                   "windows": pl.fit.as_ref().map(|f| f.windows), "residual_ms": pl.fit.as_ref().map(|f| (f.residual_ms * 100.0).round() / 100.0),
                   "drift_over_clip_frames": drift_ms / 1000.0 / frame, "rate_from": if from_session.contains(&i) { "its device session" } else { "its own matches" },
                   "timecode_differs_ms": s.said.zip(m_start).map(|(st, ms)| ((offset - m_offset) as f64 - (st - ms) as f64) / SEC as f64 * 1000.0)}),
        );
        if pl.method == "locked" {
            continue;
        }
        let e = SyncEntry { offset, rate: pl.rate, confidence: pl.confidence, method: if pl.method == "reference" { "audio".into() } else { pl.method.into() }, locked: false };
        changes.push(Change::SetProp { target: s.clip, key: timeline::syncmap::SYNC.into(), value: Some(timeline::syncmap::to_value(&e)) });
    }
    for (id, name, start, _) in picture_only {
        match (start, m_start) {
            (Some(st), Some(_)) => {
                let e = SyncEntry::new(st, "timecode", 0.7);
                changes.push(Change::SetProp { target: id, key: timeline::syncmap::SYNC.into(), value: Some(timeline::syncmap::to_value(&e)) });
                out_clips.insert(id, json!({"id": id, "name": name, "placed": true, "method": "timecode", "offset": st, "rate": 1.0, "confidence": 0.7}));
            }
            _ => {
                out_clips.insert(id, json!({"id": id, "name": name, "placed": false, "why": "no sound and no timecode to trust: line it up by a mark (SlipSource)"}));
            }
        }
    }
    let reply = json!({"master": m_clip, "event_clock": if m_start.is_some() { "time of day" } else { "the master's start" },
                       "clips": out_clips.into_values().collect::<Vec<_>>(), "matches": edges.len()});
    Ok((if place { changes } else { Vec::new() }, reply))
}

/// How long each of `clips` runs (flicks), by its first track's file: what BuildGroups
/// clusters by.
pub fn lengths(p: &Project, media: &mut MediaCache, clips: &[u64]) -> BTreeMap<u64, i64> {
    clips
        .iter()
        .map(|&c| {
            let len = p.clip_tracks(c).ok().and_then(|ts| ts.first().cloned()).map(|t| -> i64 {
                if let Ok(clip) = media.clip(&t.media) {
                    clip.frames() * SEC * clip.rate.den / clip.rate.num.max(1)
                } else if let Ok(a) = media.audio(&t.media) {
                    a.tracks.first().map_or(0, |t| t.samples as i64 * SEC / 48_000)
                } else {
                    0
                }
            });
            (c, len.unwrap_or(0))
        })
        .collect()
}

/// The clips BuildGroups takes when none is named: every one with a place on the event clock.
pub fn placed(p: &Project) -> Vec<u64> {
    p.objects.values().filter(|o| o.kind == timeline::clip::CLIP && o.props.contains_key(timeline::syncmap::SYNC)).map(|o| o.id).collect()
}

/// BuildGroups: clips with places on the event clock clustered into events (a gap of
/// more than `max_gap` seconds between them starts another), each a group of its
/// devices (cameras first, then recorders, each by name), its origin the event's start,
/// gaps kept. Clips with no device are given one each, named after them. Returns the
/// groups' ids and the changes to make them (ids taken from `p`, a copy of the project:
/// the project skips ids already used when it makes its own).
pub fn build_groups(p: &mut Project, lengths: &BTreeMap<u64, i64>, name: &str, max_gap: f64) -> Result<(Vec<u64>, Vec<Change>)> {
    let mut spans: Vec<(i64, i64, u64)> = Vec::new();
    for (&clip, &len) in lengths {
        if let Ok(Some(e)) = p.sync_entry(clip) {
            spans.push((e.offset, e.event_time(len.max(1)), clip));
        }
    }
    ensure!(!spans.is_empty(), tx!("no clips have a place on the event clock: solve sync first"));
    spans.sort();
    let gap = (max_gap * SEC as f64) as i64;
    let mut events: Vec<(i64, i64, Vec<u64>)> = Vec::new();
    for (s, e, c) in spans {
        match events.last_mut() {
            Some(ev) if s <= ev.1 + gap => {
                ev.1 = ev.1.max(e);
                ev.2.push(c);
            }
            _ => events.push((s, e, vec![c])),
        }
    }
    let kind_of = |p: &Project, c: u64| if p.clip_tracks(c).map(|t| t.iter().any(|t| t.name.starts_with('V'))).unwrap_or(false) { "camera" } else { "recorder" };
    let text = |p: &Project, id: u64, k: &str| match p.objects.get(&id).and_then(|o| o.props.get(k)) {
        Some(Value::Text(t)) => t.clone(),
        _ => String::new(),
    };
    // Devices to make: one per clip with none.
    let mut new_devices: Vec<(u64, u64, timeline::Props)> = Vec::new();
    for ev in &events {
        for &c in &ev.2 {
            if p.device_of(c).is_none() {
                let mut props = timeline::Props::new();
                let n = text(p, c, "editbrain.name");
                props.insert("editbrain.name".into(), Value::Text(if n.is_empty() { format!("clip {c}") } else { n }));
                props.insert("editbrain.device_kind".into(), Value::Text(kind_of(p, c).into()));
                let id = p.alloc();
                new_devices.push((c, id, props));
            }
        }
    }
    let dev_of: BTreeMap<u64, u64> = events
        .iter()
        .flat_map(|ev| ev.2.iter().copied())
        .map(|c| (c, p.device_of(c).or_else(|| new_devices.iter().find(|d| d.0 == c).map(|d| d.1)).expect("every clip has one")))
        .collect();
    let device = |c: u64| dev_of[&c];
    let mut groups = Vec::new();
    for (k, ev) in events.iter().enumerate() {
        let mut devs: Vec<(bool, String, u64)> = Vec::new();
        for &c in &ev.2 {
            let d = device(c);
            if devs.iter().any(|x| x.2 == d) {
                continue;
            }
            let (dname, dkind) = match new_devices.iter().find(|x| x.1 == d) {
                Some((_, _, props)) => (
                    match props.get("editbrain.name") {
                        Some(Value::Text(t)) => t.clone(),
                        _ => String::new(),
                    },
                    match props.get("editbrain.device_kind") {
                        Some(Value::Text(t)) => t.clone(),
                        _ => String::new(),
                    },
                ),
                None => (text(p, d, "editbrain.name"), text(p, d, "editbrain.device_kind")),
            };
            devs.push((dkind == "recorder", if dname.is_empty() { format!("device {d}") } else { dname }, d));
        }
        devs.sort();
        let mut names: Vec<String> = Vec::new();
        let angles: Vec<timeline::Angle> = devs
            .into_iter()
            .map(|(_, n, d)| {
                let mut nm = n.clone();
                let mut i = 2;
                while names.contains(&nm) {
                    nm = format!("{n} {i}");
                    i += 1;
                }
                names.push(nm.clone());
                timeline::Angle { name: nm, clip: 0, offset: 0, device: Some(d) }
            })
            .collect();
        let gid = p.alloc();
        let mut props = timeline::Props::new();
        props.insert("editbrain.name".into(), Value::Text(if events.len() == 1 { name.to_string() } else { format!("{name} {}", k + 1) }));
        props.insert(timeline::multicam::ANGLES.into(), timeline::multicam::angles_value(&angles));
        props.insert(timeline::multicam::ORIGIN.into(), Value::Int(ev.0));
        props.insert(timeline::multicam::RANGE.into(), Value::List(vec![Value::Int(0), Value::Int(ev.1 - ev.0)]));
        groups.push((gid, props));
    }
    let mut changes = Vec::new();
    for (c, d, props) in &new_devices {
        changes.push(Change::AddObject(timeline::Object { id: *d, kind: timeline::syncmap::DEVICE.into(), props: props.clone() }));
        changes.push(Change::SetProp { target: *c, key: timeline::syncmap::DEVICE.into(), value: Some(Value::Int(*d as i64)) });
    }
    for (gid, props) in &groups {
        changes.push(Change::AddObject(timeline::Object { id: *gid, kind: timeline::multicam::MULTICAM.into(), props: props.clone() }));
    }
    // Each group listed in the bins of its first camera's first clip, right after it.
    let beside: Vec<(u64, u64)> = events
        .iter()
        .zip(&groups)
        .map(|(ev, (gid, _))| (ev.2.iter().copied().find(|&c| kind_of(p, c) == "camera").unwrap_or(ev.2[0]), *gid))
        .collect();
    changes.extend(p.filed_beside(&beside));
    Ok((groups.into_iter().map(|g| g.0).collect(), changes))
}

#[cfg(test)]
mod session_tests {
    use super::session_rates;

    #[test]
    fn a_short_clip_takes_its_device_sessions_rate() {
        let got = session_rates(&[
            ("cam", 1.000150, 20, false),  // a long clip: its own
            ("cam", 1.000148, 10, false),  // another, well matched
            ("cam", 1.000400, 3, false),   // a short one: too few windows, the session's
            ("cam", 1.000000, 12, false),  // well matched and far off: its own (another session)
            ("rec", 1.0, 0, true),         // fixed: kept
            ("other", 1.0002, 2, false),   // no session with a rate of its own: kept
        ]);
        assert_eq!(got[0], None);
        assert_eq!(got[1], None);
        assert_eq!(got[3], None);
        assert_eq!(got[4], None);
        assert_eq!(got[5], None);
        let r = got[2].expect("from the session");
        assert!((r - (1.000150 * 20.0 + 1.000148 * 10.0) / 30.0).abs() < 1e-12, "the biggest session's, the far-off clip left out: {r}");
    }
}
