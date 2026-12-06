//! IngestCheck: the sync report made before anything is synced (docs/sync-multicam-spec.md,
//! "Ingest checks before sync" and "Clips that arrive with audio attached").
//!
//! For each clip it reads what its library's catalog knows (timecode, rate, start), what
//! its source file says (camera serial, make and model, reel, when it was made, the sound's
//! own sample rate; a recorder's iXML timecode rate) and what its sound sounds like (each
//! channel's level, whether it is silent or clipped, LTC on it). From those it suggests
//! a device for each clip (by serial, else the reel's camera letter, else make and model
//! in a folder, else the folder) and a sync role, and lists what needs a person's eye,
//! each with a severity ("warning", "info" or "ask") and what to do. Nothing changes:
//! the person (or a script) applies what they accept with AddDevice, SetDevice and
//! SetSyncRole.

use std::collections::BTreeMap;
use std::path::Path;

use anyhow::Result;
use serde_json::{Value as J, json};
use timeline::Project;

use crate::playback::MediaCache;

const SEC: i64 = 705_600_000;

/// What one clip is, as the report reads it.
#[derive(Clone, Debug, Default)]
struct Seen {
    clip: u64,
    name: String,
    picture: bool,
    sound_tracks: usize,
    key: String,
    source: String,
    timecode: String,
    drop: bool,
    rate: (i64, i64),
    tc_rate: Option<(i64, i64, bool)>,
    start: Option<i64>,
    length: i64,
    created: Option<i64>,
    sample_rate: u32,
    serial: String,
    make: String,
    model: String,
    reel: String,
    folder: String,
    channels: Vec<J>,
    ltc: Option<String>,
    analysis: Option<usize>,
}

/// Seconds since 1970 from an ISO 8601 time ("2026-11-03T10:00:00.000000Z").
fn iso_seconds(t: &str) -> Option<i64> {
    let d = t.get(0..10)?;
    let (y, m, day): (i64, i64, i64) = (d.get(0..4)?.parse().ok()?, d.get(5..7)?.parse().ok()?, d.get(8..10)?.parse().ok()?);
    let tm = t.get(11..19).unwrap_or("00:00:00");
    let (h, mi, s): (i64, i64, i64) = (tm.get(0..2)?.parse().ok()?, tm.get(3..5)?.parse().ok()?, tm.get(6..8)?.parse().ok()?);
    // Days from civil (Howard Hinnant's).
    let y2 = if m <= 2 { y - 1 } else { y };
    let era = y2.div_euclid(400);
    let yoe = y2 - era * 400;
    let doy = (153 * (if m > 2 { m - 3 } else { m + 9 }) + 2) / 5 + day - 1;
    let doe = yoe * 365 + yoe / 4 - yoe / 100 + doy;
    Some((era * 146097 + doe - 719468) * 86400 + h * 3600 + mi * 60 + s)
}

/// A timecode ("10:00:50:00") as the time of day it says, flicks from midnight, its
/// frames at `fps` (the whole rate).
fn wall_clock(tc: &str, fps: i64) -> Option<i64> {
    let p: Vec<i64> = tc.split([':', ';', '.']).map(|x| x.parse().ok()).collect::<Option<Vec<_>>>()?;
    if p.len() != 4 || fps <= 0 {
        return None;
    }
    Some((p[0] * 3600 + p[1] * 60 + p[2]) * SEC + p[3] * SEC / fps)
}

fn tag<'a>(tags: &'a BTreeMap<String, String>, names: &[&str]) -> &'a str {
    for n in names {
        if let Some((_, v)) = tags.iter().find(|(k, _)| k.eq_ignore_ascii_case(n) || k.to_ascii_lowercase().ends_with(&n.to_ascii_lowercase())) {
            if !v.trim().is_empty() {
                return v.trim();
            }
        }
    }
    ""
}

/// The letters a reel name starts with (A001C003 → "A"): a camera's, as cards are numbered.
fn reel_camera(reel: &str) -> String {
    reel.chars().take_while(|c| c.is_ascii_alphabetic()).collect::<String>().to_uppercase()
}

fn db(x: f64) -> f64 {
    if x <= 1e-9 { -180.0 } else { 20.0 * x.log10() }
}

/// What was seen of each clip, kept while its name and tracks are as they were: looking
/// at one reads its source file and minutes of each sound track (0.1 to 0.3 s a clip on
/// shared storage). The Sync panel asks a clip at a time, so the engine answers others
/// between clips and the panel can say how far it is and be canceled, then asks for the
/// report of them all, which finds every clip here (7,067 clips
/// checked in one query held the engine for six minutes, nothing else answered).
static SEEN: std::sync::Mutex<Option<std::collections::HashMap<u64, (String, Seen)>>> = std::sync::Mutex::new(None);

/// What looking at a clip needs of the engine, taken on its thread (`prepare`: the
/// clip's name and tracks, where its media starts, its sound files open); the rest
/// (`finish`: the source file probed, minutes of each sound track read, LTC decoded)
/// needs nothing of the engine's and is done on a thread of its own for a clip asked
/// about alone (`Controller::serve`): 0.85 s a clip on a feature project over a NAS, others
/// waiting up to 1.5 s behind each when it was done on the engine's thread.
pub struct Prep {
    clip: u64,
    name: String,
    as_it_is: String,
    tracks: Vec<timeline::clip::ClipTrack>,
    start: Option<i64>,
    sound: Vec<Option<std::result::Result<std::sync::Arc<audio::source::AudioFile>, std::path::PathBuf>>>, // one for each sound track, in their order: open, or where to open it
}

/// What is known of a clip already, or what looking at it needs.
pub enum Looked {
    Seen(Box<SeenClip>),
    Todo(Box<Prep>),
}

/// A clip as the report read it (opaque outside this module).
pub struct SeenClip(Seen);

pub fn prepare(p: &Project, media: &mut MediaCache, clip: u64) -> Result<Looked> {
    let o = p.object(clip)?;
    let name = match o.props.get("editbrain.name") {
        Some(timeline::Value::Text(t)) => t.clone(),
        _ => format!("clip {clip}"),
    };
    let tracks = p.clip_tracks(clip)?;
    let as_it_is = format!("{name}|{}", tracks.iter().map(|t| format!("{}={}", t.name, t.media)).collect::<Vec<_>>().join(","));
    if let Some((was, s)) = SEEN.lock().unwrap().as_ref().and_then(|m| m.get(&clip))
        && *was == as_it_is
    {
        return Ok(Looked::Seen(Box::new(SeenClip(s.clone()))));
    }
    let pic = tracks.iter().find(|t| t.name.starts_with('V'));
    let key = pic.or(tracks.first()).map(|t| t.media.clone()).unwrap_or_default();
    let real = !(key.is_empty() || key.contains(':') && !key.contains('#'));
    let start = if real { media.start(&key).ok() } else { None };
    let sound: Vec<_> = tracks.iter().filter(|t| t.name.starts_with('A')).map(|t| if real { media.audio_or_path(&t.media).ok() } else { None }).collect();
    Ok(Looked::Todo(Box::new(Prep { clip, name, as_it_is, tracks, start, sound })))
}

/// The looking itself: on any thread.
pub fn finish(prep: Prep) -> Result<SeenClip> {
    let s = look_at(&prep)?;
    SEEN.lock().unwrap().get_or_insert_with(Default::default).insert(prep.clip, (prep.as_it_is.clone(), s.clone()));
    Ok(SeenClip(s))
}

fn look(p: &Project, media: &mut MediaCache, clip: u64) -> Result<Seen> {
    Ok(match prepare(p, media, clip)? {
        Looked::Seen(s) => s.0,
        Looked::Todo(prep) => finish(*prep)?.0,
    })
}

/// The report of one clip looked at alone (as `check` gives it for that clip).
pub fn report_of_one(s: SeenClip) -> J {
    report(vec![s.0], Vec::new())
}

fn look_at(prep: &Prep) -> Result<Seen> {
    let (clip, name, tracks) = (prep.clip, prep.name.clone(), &prep.tracks);
    let pic = tracks.iter().find(|t| t.name.starts_with('V'));
    let key = pic.or(tracks.first()).map(|t| t.media.clone()).unwrap_or_default();
    let mut s = Seen { clip, name, picture: pic.is_some(), sound_tracks: tracks.iter().filter(|t| t.name.starts_with('A')).count(), key: key.clone(), ..Seen::default() };
    if key.is_empty() || key.contains(':') && !key.contains('#') {
        return Ok(s);
    }
    let (lib, id) = crate::playback::locate_key(&key)?;
    let cat = ingest::catalog::Catalog::open(&lib)?;
    let (timecode, source): (String, String) = cat.conn.query_row("SELECT timecode, source FROM media WHERE id = ?1", [id], |r| Ok((r.get(0)?, r.get(1)?)))?;
    let ix = cat.indexed(id)?;
    s.timecode = timecode.clone();
    s.drop = timecode.contains(';');
    s.rate = ix.rate;
    s.source = source.clone();
    s.start = prep.start.filter(|_| !timecode.is_empty() || matches!(cat.start(id), Ok(ingest::catalog::Start::Samples(_))));
    // Timecode at 23.976 or 29.97 counted non-drop runs slow against the clock: its
    // hours, minutes and seconds are the time of day a camera's clock was jammed to, so
    // read them as that (and its frames at the whole rate), not as a count of frames.
    if s.picture && ix.rate.1 == 1001 && !s.drop
        && let Some(wall) = wall_clock(&timecode, (ix.rate.0 as f64 / 1000.0).round() as i64)
    {
        s.start = Some(wall);
    }
    let fr = if ix.rate.0 > 0 { SEC * ix.rate.1 / ix.rate.0 } else { 0 };
    s.length = ix.offsets.len() as i64 * fr;
    s.folder = Path::new(&source).parent().and_then(|d| d.file_name()).map(|d| d.to_string_lossy().into_owned()).unwrap_or_default();
    // The source file, where it still is.
    let src = Path::new(&source);
    if src.exists() {
        if let Ok(pr) = ingest::probe::probe(src) {
            // A file with no timecode of its own is cataloged as starting at 00:00:00:00:
            // that is no timecode, not midnight.
            if s.picture && pr.timecode.is_none() {
                s.start = None;
                s.timecode.clear();
            }
            s.sample_rate = pr.audio.first().map(|a| a.sample_rate).unwrap_or(0);
            s.serial = tag(&pr.tags, &["camera_serial_number", "com.apple.quicktime.camera.identifier", "serial_number", "serial", "com.android.serial"]).into();
            s.make = tag(&pr.tags, &["com.apple.quicktime.make", "com.android.manufacturer", "make"]).into();
            s.model = tag(&pr.tags, &["com.apple.quicktime.model", "com.android.model", "model"]).into();
            s.reel = pr.reel.clone().unwrap_or_default();
            s.created = iso_seconds(tag(&pr.tags, &["creation_time", "com.apple.quicktime.creationdate"]));
            if s.length == 0 {
                s.length = pr.duration.map(|d| (d * SEC as f64) as i64).unwrap_or(0);
            }
        }
        if !s.picture
            && let Ok(Some(b)) = ingest::bwf::start(src)
        {
            s.tc_rate = b.rate.map(|(r, d)| (r.num, r.den, d));
            if s.sample_rate == 0 {
                s.sample_rate = b.sample_rate;
            }
        }
    }
    // Each sound track: its level from three minutes spread across it, LTC from its start.
    let mut best: Option<(usize, f64)> = None;
    for (k, t) in tracks.iter().filter(|t| t.name.starts_with('A')).enumerate() {
        let file = match prep.sound.get(k) {
            Some(Some(Ok(f))) => f.clone(),
            Some(Some(Err(path))) => match audio::source::AudioFile::open(path) {
                Ok(f) => std::sync::Arc::new(f),
                Err(_) => continue,
            },
            _ => continue,
        };
        let ch = t.channel as usize;
        if ch >= file.tracks.len() {
            continue;
        }
        let n = file.tracks[ch].samples as i64;
        if s.length == 0 {
            s.length = n * SEC / 48_000;
        }
        let win = (48_000 * 60).min(n.max(1)) as usize;
        let mut buf = vec![0f32; win];
        let mut scratch = Vec::new();
        let (mut sum, mut count, mut peak, mut clipped) = (0f64, 0usize, 0f32, 0usize);
        for at in [0, (n - win as i64) / 2, n - win as i64] {
            if file.read(ch, at.max(0), &mut buf, &mut scratch).is_err() {
                continue;
            }
            for &x in &buf {
                sum += (x as f64) * (x as f64);
                peak = peak.max(x.abs());
                clipped += (x.abs() >= 0.999) as usize;
            }
            count += buf.len();
        }
        let rms = (sum / count.max(1) as f64).sqrt();
        let silent = db(rms) < -60.0;
        let clip_frac = clipped as f64 / count.max(1) as f64;
        let mut ltc = None;
        let ten = (48_000 * 10).min(n.max(0)) as usize;
        if ten > 0 {
            let mut head = vec![0f32; ten];
            if file.read(ch, 0, &mut head, &mut scratch).is_ok() {
                let frames = audio_dsp::ltc::decode(&head);
                if let Some(fps) = audio_dsp::ltc::fps_of(&frames, 48_000)
                    && let Some(st) = audio_dsp::ltc::start(&frames, fps, 48_000)
                {
                    ltc = Some(st.text());
                }
            }
        }
        if ltc.is_some() {
            s.ltc = ltc.clone();
        }
        if !silent && clip_frac < 0.001 && ltc.is_none() && best.is_none_or(|(_, r)| rms > r) {
            best = Some((k, rms));
        }
        s.channels.push(json!({"track": t.name, "rms_db": (db(rms) * 10.0).round() / 10.0, "peak_db": (db(peak as f64) * 10.0).round() / 10.0,
                                 "silent": silent, "clipped": clip_frac >= 0.001, "ltc": ltc}));
    }
    s.analysis = best.map(|(k, _)| k);
    Ok(s)
}

/// The device a clip is suggested: (key, name, identity).
fn device_for(s: &Seen) -> (String, String, J) {
    let kind = if s.picture { "camera" } else { "recorder" };
    if !s.serial.is_empty() {
        let name = if s.model.is_empty() { s.serial.clone() } else { format!("{} {}", s.model, &s.serial[s.serial.len().saturating_sub(4)..]) };
        return (format!("serial:{}", s.serial), name, json!({"kind": kind, "serial": s.serial}));
    }
    let cam = reel_camera(&s.reel);
    if !cam.is_empty() {
        return (format!("reel:{cam}"), format!("Camera {cam}"), json!({"kind": kind, "reel": cam}));
    }
    if !s.make.is_empty() || !s.model.is_empty() {
        let mm = format!("{} {}", s.make, s.model).trim().to_string();
        return (format!("model:{mm}|{}", s.folder), format!("{mm} ({})", s.folder), json!({"kind": kind, "folder": s.folder}));
    }
    (format!("folder:{}|{kind}", s.folder), if s.folder.is_empty() { kind.to_string() } else { s.folder.clone() }, json!({"kind": kind, "folder": s.folder}))
}

/// The sync report for clips `clips` (none: every clip in the project).
pub fn check(p: &Project, media: &mut MediaCache, clips: &[u64]) -> Result<J> {
    let ids: Vec<u64> = if clips.is_empty() {
        p.objects.values().filter(|o| o.kind == timeline::clip::CLIP && !o.props.contains_key(timeline::clip::SUBCLIP_OF)).map(|o| o.id).collect()
    } else {
        clips.to_vec()
    };
    let mut seen = Vec::new();
    let mut items: Vec<J> = Vec::new();
    for id in ids {
        match look(p, media, id) {
            Ok(s) => seen.push(s),
            Err(e) => items.push(json!({"check": "unreadable", "severity": "warning", "clips": [id], "detail": format!("{e:#}"), "action": "relink or leave it out"})),
        }
    }
    Ok(report(seen, items))
}

/// The report of the clips seen (and what couldn't be read of the others).
fn report(seen: Vec<Seen>, mut items: Vec<J>) -> J {
    // Devices.
    let mut devices: BTreeMap<String, (String, J, Vec<usize>)> = BTreeMap::new();
    for (i, s) in seen.iter().enumerate() {
        let (k, name, ident) = device_for(s);
        devices.entry(k).or_insert((name, ident, Vec::new())).2.push(i);
    }
    for (k, (name, _, members)) in &devices {
        if k.starts_with("folder:") {
            let sizes: std::collections::BTreeSet<(i64, i64)> = members.iter().map(|&i| seen[i].rate).collect();
            let cl: Vec<u64> = members.iter().map(|&i| seen[i].clip).collect();
            items.push(if sizes.len() > 1 {
                json!({"check": "no device identity", "severity": "ask", "clips": cl,
                       "detail": format!("no serial, reel or camera model; {} share the folder {name} but run at {} different rates, so may be more than one device", cl.len(), sizes.len()),
                       "action": "assign each clip its device"})
            } else {
                json!({"check": "no device identity", "severity": "info", "clips": cl,
                       "detail": format!("no serial, reel or camera model: grouped by the folder {name}"), "action": "check the grouping, or assign devices"})
            });
        }
    }
    // Drop-frame mixed, within a device and across devices at the same rate.
    for (name, _, members) in devices.values() {
        let drops: std::collections::BTreeSet<bool> = members.iter().filter(|&&i| !seen[i].timecode.is_empty()).map(|&i| seen[i].drop).collect();
        if drops.len() > 1 {
            items.push(json!({"check": "drop-frame mixed", "severity": "warning", "clips": members.iter().map(|&i| seen[i].clip).collect::<Vec<_>>(),
                              "detail": format!("{name}'s files mix drop-frame and non-drop timecode"), "action": "counted as each file says; check the camera's setting"}));
        }
    }
    let mut by_rate: BTreeMap<(i64, i64), std::collections::BTreeSet<bool>> = BTreeMap::new();
    for s in seen.iter().filter(|s| s.picture && !s.timecode.is_empty() && s.rate.1 == 1001) {
        by_rate.entry(s.rate).or_default().insert(s.drop);
    }
    for (rate, drops) in by_rate {
        if drops.len() > 1 {
            let cl: Vec<u64> = seen.iter().filter(|s| s.picture && s.rate == rate && !s.timecode.is_empty()).map(|s| s.clip).collect();
            items.push(json!({"check": "drop-frame mixed", "severity": "warning", "clips": cl,
                              "detail": format!("at {:.3} fps some devices count drop-frame and some don't", rate.0 as f64 / rate.1 as f64), "action": "normalized to real time for the estimate"}));
        }
    }
    // Record-run cameras: timecode running on across files while real time passed between them.
    let mut record_run = std::collections::BTreeSet::new();
    for (name, _, members) in devices.values() {
        let mut pics: Vec<&Seen> = members.iter().map(|&i| &seen[i]).filter(|s| s.picture && s.start.is_some() && s.created.is_some()).collect();
        pics.sort_by_key(|s| s.start);
        for w in pics.windows(2) {
            let (a, b) = (w[0], w[1]);
            let tc_gap = b.start.unwrap() - (a.start.unwrap() + a.length);
            let real_gap = (b.created.unwrap() - a.created.unwrap()) * SEC - a.length;
            let frame = if a.rate.0 > 0 { SEC * a.rate.1 / a.rate.0 } else { SEC / 24 };
            if tc_gap.abs() <= 2 * frame && real_gap > 5 * SEC {
                record_run.insert(a.clip);
                record_run.insert(b.clip);
                let _ = name;
            }
        }
    }
    if !record_run.is_empty() {
        items.push(json!({"check": "record-run camera", "severity": "warning", "clips": record_run.iter().collect::<Vec<_>>(),
                          "detail": "timecode runs on from one file to the next though real time passed between them: it only counts while recording",
                          "action": "its timecode is not used as the starting estimate; matched by sound"}));
    }
    // Picture and recorder rates.
    let recorders: Vec<&Seen> = seen.iter().filter(|s| !s.picture && s.sound_tracks > 0).collect();
    for r in &recorders {
        if let Some((n, d, _)) = r.tc_rate {
            let pics: Vec<u64> = seen.iter().filter(|s| s.picture && s.rate.0 > 0 && s.rate.0 * d != n * s.rate.1).map(|s| s.clip).collect();
            if !pics.is_empty() {
                items.push(json!({"check": "rates differ", "severity": "info", "clips": [r.clip],
                                  "detail": format!("{} ran its timecode at {:.3} fps, the picture at another rate", r.name, n as f64 / d as f64),
                                  "action": "the estimate converted; expect drift"}));
            }
        }
    }
    let wall_pics: Vec<u64> = seen.iter().filter(|s| s.picture && s.rate.1 == 1001 && !s.drop && !s.timecode.is_empty()).map(|s| s.clip).collect();
    if !wall_pics.is_empty() && recorders.iter().any(|r| r.start.is_some()) {
        items.push(json!({"check": "rates differ", "severity": "info", "clips": wall_pics,
                          "detail": "picture timecode at 23.976 or 29.97 non-drop runs slow against the recorder's real-time clock",
                          "action": "the estimate read as time of day; drift expected and fitted"}));
    }
    // Sample rates.
    let rates: std::collections::BTreeSet<u32> = seen.iter().filter(|s| s.sample_rate > 0).map(|s| s.sample_rate).collect();
    if rates.len() > 1 {
        items.push(json!({"check": "sample rates differ", "severity": "info",
                          "clips": seen.iter().filter(|s| s.sample_rate > 0).map(|s| s.clip).collect::<Vec<_>>(),
                          "detail": format!("sound recorded at {}", rates.iter().map(|r| format!("{:.1} kHz", *r as f64 / 1000.0)).collect::<Vec<_>>().join(" and ")),
                          "action": "resampled for analysis only"}));
    }
    // Channels: silent or clipped; LTC.
    for s in &seen {
        let silent: Vec<&str> = s.channels.iter().filter(|c| c["silent"] == true).filter_map(|c| c["track"].as_str()).collect();
        let clipped: Vec<&str> = s.channels.iter().filter(|c| c["clipped"] == true).filter_map(|c| c["track"].as_str()).collect();
        if !silent.is_empty() || !clipped.is_empty() {
            let pick = s.analysis.and_then(|k| s.channels.get(k)).and_then(|c| c["track"].as_str()).unwrap_or("none");
            items.push(json!({"check": "silent or clipped channels", "severity": "info", "clips": [s.clip],
                              "detail": format!("{}: {}{}", s.name, if silent.is_empty() { String::new() } else { format!("silent {}", silent.join(", ")) },
                                                if clipped.is_empty() { String::new() } else { format!("{}clipped {}", if silent.is_empty() { "" } else { "; " }, clipped.join(", ")) }),
                              "action": format!("matched by {pick}, the loudest clean channel")}));
        }
        if let Some(t) = &s.ltc {
            items.push(json!({"check": "LTC on a sound channel", "severity": "info", "clips": [s.clip],
                              "detail": format!("{} has timecode recorded as sound: {t} at its start", s.name), "action": "offered as its timecode"}));
        }
        if s.timecode.is_empty() && s.start.is_none() && s.ltc.is_none() {
            items.push(json!({"check": "no timecode", "severity": "info", "clips": [s.clip],
                              "detail": format!("{} has no timecode", s.name), "action": "no estimate: matched by sound over the whole overlap"}));
        }
    }
    // Roles: picture with sound and no recorder rolling at the same time is self-synced.
    let overlaps = |a: &Seen, b: &Seen| match (a.start, b.start) {
        (Some(x), Some(y)) => x < y + b.length && y < x + a.length,
        _ => true, // unknown: assume a recorder may have been rolling
    };
    let mut roles = serde_json::Map::new();
    for s in &seen {
        let role = if !s.picture {
            "sound"
        } else if s.sound_tracks == 0 {
            "picture"
        } else if recorders.iter().any(|r| overlaps(s, r) && !record_run.contains(&s.clip)) || (record_run.contains(&s.clip) && !recorders.is_empty()) {
            "scratch"
        } else {
            "self"
        };
        roles.insert(s.clip.to_string(), role.into());
    }
    let clips_out: Vec<J> = seen
        .iter()
        .map(|s| {
            json!({"id": s.clip, "name": s.name, "picture": s.picture, "timecode": s.timecode, "drop": s.drop, "rate": [s.rate.0, s.rate.1],
                   "start": s.start, "length": s.length, "sample_rate": s.sample_rate, "created": s.created, "source": s.source,
                   "identity": {"serial": s.serial, "make": s.make, "model": s.model, "reel": s.reel, "folder": s.folder},
                   "channels": s.channels, "analysis_channel": s.analysis.and_then(|k| s.channels.get(k)).and_then(|c| c["track"].as_str()),
                   "ltc": s.ltc, "key": s.key, "device": device_for(s).0, "record_run": record_run.contains(&s.clip),
                   "timecode_usable": s.start.is_some() && !record_run.contains(&s.clip)})
        })
        .collect();
    let devices_out: Vec<J> = devices
        .iter()
        .map(|(k, (name, ident, members))| json!({"key": k, "name": name, "identity": ident, "clips": members.iter().map(|&i| seen[i].clip).collect::<Vec<_>>()}))
        .collect();
    json!({"clips": clips_out, "devices": devices_out, "roles": roles, "items": items})
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn timecode_as_time_of_day() {
        assert_eq!(wall_clock("10:00:50:12", 24), Some((36050 * SEC) + SEC / 2));
        assert_eq!(wall_clock("bad", 24), None);
    }

    #[test]
    fn dates_and_reels() {
        assert_eq!(iso_seconds("1970-01-02T00:00:01.000000Z"), Some(86401));
        assert_eq!(iso_seconds("2026-11-03T10:00:00Z").unwrap() - iso_seconds("2026-11-03T09:59:00Z").unwrap(), 60);
        assert_eq!(reel_camera("A001C003_221103"), "A");
        assert_eq!(reel_camera("b002"), "B");
        assert_eq!(reel_camera("0042"), "");
    }
}
