//! OpenTimelineIO's JSON (.otio): the model's own serialization. Written as OTIO 0.17
//! writes it (Timeline.1, Stack.1, Track.1, Clip.2 with media_references, Gap.1,
//! Transition.1, Marker.2, ExternalReference.1, MissingReference.1, LinearTimeWarp.1);
//! read from that and from older files (Clip.1's single media_reference). What OTIO has
//! no word for (gain, pan, keyframes, transforms, an editbrain clip's id) goes under
//! metadata.editbrain, so editbrain reads its own files back whole while others ignore
//! it. Resolve, Avid (2025.6 on), Kdenlive, Hiero and RV read and write these.

use text::tx;
use anyhow::{Context, Result, anyhow, bail};
use serde_json::{Map, Value, json};

use crate::{Clip, FLICKS, Flicks, Kind, Marker, Media, Rate, Report, Timeline, Track, Transition, place};

/// A time as OTIO writes it: a value counted at a rate (frames of it).
fn rt(t: Flicks, rate: Rate) -> Value {
    json!({"OTIO_SCHEMA": "RationalTime.1", "rate": rate.fps(), "value": t as f64 / rate.frame() as f64})
}

fn range(start: Flicks, dur: Flicks, rate: Rate) -> Value {
    json!({"OTIO_SCHEMA": "TimeRange.1", "start_time": rt(start, rate), "duration": rt(dur, rate)})
}

/// A RationalTime read as flicks, and the rate it was counted at.
fn read_rt(v: &Value) -> Result<(Flicks, f64)> {
    let rate = v.get("rate").and_then(Value::as_f64).ok_or_else(|| anyhow!("a time with no rate"))?;  // not text
    let value = v.get("value").and_then(Value::as_f64).ok_or_else(|| anyhow!("a time with no value"))?;  // not text
    if rate <= 0.0 {
        bail!("a time at rate {rate}");  // not text
    }
    Ok(((value * FLICKS as f64 / rate).round() as Flicks, rate))
}

/// A TimeRange: start, duration (flicks) and the start's rate.
fn read_range(v: &Value) -> Result<Option<(Flicks, Flicks, f64)>> {
    if v.is_null() {
        return Ok(None);
    }
    let (s, rate) = read_rt(&v["start_time"])?;
    let (d, _) = read_rt(&v["duration"])?;
    Ok(Some((s, d, rate)))
}

/// A file's path as a file:// URL, what must be escaped escaped. A Windows path is written
/// as file URLs have it (RFC 8089): a drive's C:\x\y as file:///C:/x/y, a share's
/// \\server\share\y as file://server/share/y; any other path (Linux's, from /) as it is.
pub fn file_url(path: &str) -> String {
    let b = path.as_bytes();
    let path: std::borrow::Cow<str> = if b.len() >= 2 && b[0].is_ascii_alphabetic() && b[1] == b':' {
        format!("/{}", path.replace('\\', "/")).into()
    } else if let Some(share) = path.strip_prefix("\\\\") {
        // The share's server is the URL's host, after the two slashes.
        share.replace('\\', "/").into()
    } else {
        path.into()
    };
    let mut out = String::from("file://");
    for b in path.bytes() {
        match b {
            b'A'..=b'Z' | b'a'..=b'z' | b'0'..=b'9' | b'/' | b'-' | b'_' | b'.' | b'~' | b'(' | b')' | b'+' | b',' | b'=' | b'@' | b'&' | b'\'' | b':' => out.push(b as char),
            _ => out.push_str(&format!("%{b:02X}")),
        }
    }
    out
}

/// A target_url as a path: file:// URLs unescaped (file://localhost/ and Windows drive
/// letters too); anything else as it is.
pub fn url_path(url: &str) -> String {
    let rest = url.strip_prefix("file://").map(|r| r.strip_prefix("localhost").unwrap_or(r));
    let Some(rest) = rest else { return url.to_string() };
    let bytes = rest.as_bytes();
    let mut out = Vec::with_capacity(bytes.len());
    let mut i = 0;
    while i < bytes.len() {
        if bytes[i] == b'%' && i + 2 < bytes.len() {
            if let Ok(b) = u8::from_str_radix(&rest[i + 1..i + 3], 16) {
                out.push(b);
                i += 3;
                continue;
            }
        }
        out.push(bytes[i]);
        i += 1;
    }
    let s = String::from_utf8_lossy(&out).into_owned();
    // file:///C:/x → C:/x
    if s.len() > 3 && s.as_bytes()[0] == b'/' && s.as_bytes()[2] == b':' {
        s[1..].to_string()
    } else if !s.is_empty() && !s.starts_with('/') {
        // file://server/share/y: a share's path, //server/share/y (Windows takes it as
        // \\server\share\y).
        format!("//{s}")
    } else {
        s
    }
}

fn editbrain(meta: &Value) -> Option<&Map<String, Value>> {
    meta.get("editbrain").and_then(Value::as_object)
}

/// `meta` with `extra` set under metadata.editbrain.
fn with_editbrain(meta: &Value, extra: Map<String, Value>) -> Value {
    let mut m = meta.as_object().cloned().unwrap_or_default();
    if !extra.is_empty() {
        let mut e = m.get("editbrain").and_then(Value::as_object).cloned().unwrap_or_default();
        e.extend(extra);
        m.insert("editbrain".into(), Value::Object(e));
    }
    Value::Object(m)
}

fn transition_json(t: &Transition, rate: Rate) -> Value {
    let kind = match t.kind.as_str() {
        "dissolve" => "SMPTE_Dissolve",
        _ => "Custom_Transition",
    };
    json!({
        "OTIO_SCHEMA": "Transition.1", "name": t.kind, "transition_type": kind,
        "in_offset": rt(t.before, rate), "out_offset": rt(t.after, rate),
        "metadata": {"editbrain": {"kind": t.kind}},
    })
}

fn transition_meta(t: &Transition) -> Value {
    json!({"kind": t.kind, "before": t.before, "after": t.after})
}

fn read_transition_meta(v: &Value) -> Option<Transition> {
    Some(Transition { kind: v.get("kind")?.as_str()?.into(), before: v.get("before")?.as_i64()?, after: v.get("after")?.as_i64()? })
}

fn marker_json(m: &Marker, rate: Rate) -> Value {
    json!({
        "OTIO_SCHEMA": "Marker.2", "name": m.name, "color": m.colour, "comment": m.comment,
        "marked_range": range(m.at, m.dur, rate), "metadata": m.metadata,
    })
}

fn read_marker(v: &Value, offset: Flicks) -> Result<Marker> {
    let (at, dur, _) = read_range(&v["marked_range"])?.ok_or_else(|| anyhow!("a marker with no range"))?;  // not text
    Ok(Marker {
        at: at - offset,
        dur,
        name: v.get("name").and_then(Value::as_str).unwrap_or_default().into(),
        colour: v.get("color").and_then(Value::as_str).unwrap_or("RED").into(),
        comment: v.get("comment").and_then(Value::as_str).unwrap_or_default().into(),
        metadata: v.get("metadata").cloned().unwrap_or(json!({})),
    })
}

fn media_json(m: &Media, rate: Rate) -> Value {
    let mut extra = Map::new();
    if let Some(t) = &m.track {
        extra.insert("track".into(), json!(t));
    }
    if let Some(r) = &m.reel {
        extra.insert("reel".into(), json!(r));
    }
    let mut meta = with_editbrain(&m.metadata, extra);
    if let Some(r) = &m.reel {
        // Where OTIO's own CMX adapter keeps a reel.
        meta.as_object_mut().expect("an object").insert("cmx_3600".into(), json!({"reel": r}));
    }
    let available = m.available.map_or(Value::Null, |(s, d)| range(s, d, rate));
    match &m.path {
        Some(p) => json!({
            "OTIO_SCHEMA": "ExternalReference.1", "name": m.name, "target_url": file_url(p),
            "available_range": available, "available_image_bounds": null, "metadata": meta,
        }),
        None => json!({"OTIO_SCHEMA": "MissingReference.1", "name": m.name, "available_range": available, "available_image_bounds": null, "metadata": meta}),
    }
}

/// The timeline as an OTIO document.
pub fn write(tl: &Timeline) -> (Value, Report) {
    let mut report = Report::default();
    let rate = tl.rate;
    let mut tracks = Vec::new();
    for t in &tl.tracks {
        let mut children: Vec<Value> = Vec::new();
        let mut cursor = 0;
        for c in &t.clips {
            if c.start > cursor {
                children.push(json!({
                    "OTIO_SCHEMA": "Gap.1", "name": "", "source_range": range(0, c.start - cursor, rate),
                    "effects": [], "markers": [], "metadata": {}, "enabled": true,
                }));
            }
            let mut extra = Map::new();
            match &c.transition {
                // A transition needs something before it; from nothing at the very start
                // it is kept for editbrain alone.
                Some(tr) if !children.is_empty() => children.push(transition_json(tr, rate)),
                Some(tr) => drop(extra.insert("transition_in".into(), transition_meta(tr))),
                None => {}
            }
            if let Some(tr) = &c.transition_out {
                extra.insert("transition_out".into(), transition_meta(tr));
                report.add("Fades to nothing at a clip's end kept for editbrain only (other systems see a cut)", place(tl, &t.name, c.start + c.dur));
            }
            let mrate = if c.media.rate.num > 0 { c.media.rate } else { rate };
            let effects = match c.speed {
                // A freeze as OTIO's own (a LinearTimeWarp of 0 means the same to it).
                Some(s) if s == 0.0 => vec![json!({"OTIO_SCHEMA": "FreezeFrame.1", "name": "", "effect_name": "FreezeFrame", "time_scalar": 0.0, "metadata": {}})],
                Some(s) if (s - 1.0).abs() > 1e-9 => {
                    vec![json!({"OTIO_SCHEMA": "LinearTimeWarp.1", "name": "", "effect_name": "LinearTimeWarp", "time_scalar": s, "metadata": {}})]
                }
                _ => vec![],
            };
            children.push(json!({
                "OTIO_SCHEMA": "Clip.2",
                "name": c.name,
                "source_range": {"OTIO_SCHEMA": "TimeRange.1", "start_time": rt(c.source_in, mrate), "duration": rt(c.dur, rate)},
                "media_references": {"DEFAULT_MEDIA": media_json(&c.media, mrate)},
                "active_media_reference_key": "DEFAULT_MEDIA",
                "effects": effects,
                "markers": c.markers.iter().map(|m| marker_json(m, rate)).collect::<Vec<_>>(),
                "enabled": c.enabled,
                "metadata": with_editbrain(&c.metadata, extra),
            }));
            cursor = c.start + c.dur;
        }
        tracks.push(json!({
            "OTIO_SCHEMA": "Track.1", "name": t.name, "kind": if t.kind == Kind::Video { "Video" } else { "Audio" },
            "source_range": null, "effects": [], "markers": [], "metadata": t.metadata, "children": children, "enabled": true,
        }));
    }
    let doc = json!({
        "OTIO_SCHEMA": "Timeline.1",
        "name": tl.name,
        "global_start_time": rt(tl.start, rate),
        "metadata": tl.metadata,
        "tracks": {
            "OTIO_SCHEMA": "Stack.1", "name": "tracks", "source_range": null, "effects": [], "enabled": true,
            "markers": tl.markers.iter().map(|m| marker_json(m, rate)).collect::<Vec<_>>(),
            "metadata": {}, "children": tracks,
        },
    });
    (doc, report)
}

fn schema(v: &Value) -> (&str, u32) {
    let s = v.get("OTIO_SCHEMA").and_then(Value::as_str).unwrap_or("");
    let (name, ver) = s.rsplit_once('.').unwrap_or((s, "1"));
    (name, ver.parse().unwrap_or(1))
}

/// How long an item lasts in its parent: its source_range, else (a stack or track
/// placed inside a track) what is in it.
fn item_length(v: &Value) -> Result<Flicks> {
    if let Some((_, d, _)) = read_range(v.get("source_range").unwrap_or(&Value::Null))? {
        return Ok(d);
    }
    match schema(v).0 {
        "Stack" => {
            let mut most = 0;
            for c in v["children"].as_array().map(Vec::as_slice).unwrap_or_default() {
                most = most.max(item_length(c)?);
            }
            Ok(most)
        }
        "Track" => {
            let mut sum = 0;
            for c in v["children"].as_array().map(Vec::as_slice).unwrap_or_default() {
                if schema(c).0 != "Transition" {
                    sum += item_length(c)?;
                }
            }
            Ok(sum)
        }
        "Clip" => {
            let m = active_media(v);
            Ok(read_range(m.and_then(|m| m.get("available_range")).unwrap_or(&Value::Null))?.map_or(0, |r| r.1))
        }
        _ => Ok(0),
    }
}

fn active_media(v: &Value) -> Option<&Value> {
    if let Some(refs) = v.get("media_references").and_then(Value::as_object) {
        let key = v.get("active_media_reference_key").and_then(Value::as_str).unwrap_or("DEFAULT_MEDIA");
        return refs.get(key).or_else(|| refs.values().next());
    }
    v.get("media_reference").filter(|m| !m.is_null())
}

fn read_media(v: Option<&Value>, name: &str, rate: Rate, report: &mut Report, at: &str) -> Result<Option<Media>> {
    let Some(m) = v else {
        return Ok(Some(Media { name: name.into(), path: None, reel: None, track: None, rate, available: None, metadata: json!({}) }));
    };
    let meta = m.get("metadata").cloned().unwrap_or(json!({}));
    let eb = editbrain(&meta);
    let reel = eb
        .and_then(|e| e.get("reel"))
        .or_else(|| meta.get("cmx_3600").and_then(|c| c.get("reel")))
        .and_then(Value::as_str)
        .map(String::from);
    let track = eb.and_then(|e| e.get("track")).and_then(Value::as_str).map(String::from);
    let available = read_range(m.get("available_range").unwrap_or(&Value::Null))?;
    let mrate = available.map(|a| a.2).filter(|r| *r < 1000.0).map_or(rate, Rate::from_f64);
    let mname = m.get("name").and_then(Value::as_str).filter(|n| !n.is_empty()).unwrap_or(name).to_string();
    let path = match schema(m).0 {
        "ExternalReference" => m.get("target_url").and_then(Value::as_str).map(url_path),
        "MissingReference" => None,
        "ImageSequenceReference" => {
            report.add("Image sequences brought in offline (relink them by hand)", at.to_string());
            None
        }
        "GeneratorReference" => {
            report.add("Generated clips (color bars, solids, titles) left out", at.to_string());
            return Ok(None);
        }
        other => {
            report.add(format!("Media of a kind editbrain doesn't know ({other}) brought in offline"), at.to_string());
            None
        }
    };
    Ok(Some(Media { name: mname, path, reel, track, rate: mrate, available: available.map(|a| (a.0, a.1)), metadata: meta }))
}

/// An OTIO document as a timeline: the first timeline in it.
pub fn read(doc: &Value) -> Result<(Timeline, Report)> {
    let mut report = Report::default();
    let tl_json = match schema(doc).0 {
        "Timeline" => doc,
        "SerializableCollection" => {
            let all: Vec<&Value> = doc["children"].as_array().map(|a| a.iter().filter(|c| schema(c).0 == "Timeline").collect()).unwrap_or_default();
            let first = all.first().copied().ok_or_else(|| anyhow!(tx!("this OTIO collection holds no timeline")))?;
            if all.len() > 1 {
                report.add(format!("The file holds {} timelines: the first brought in", all.len()), "");
            }
            first
        }
        "" => bail!(tx!("not an OTIO file (no OTIO_SCHEMA)")),
        other => bail!(tx!("an OTIO {other}, not a timeline")),
    };
    let stack = &tl_json["tracks"];
    // The timeline's rate: its start time's, else its first clip's.
    let start_rt = tl_json.get("global_start_time").filter(|v| !v.is_null());
    let first_rate = start_rt.and_then(|v| v.get("rate")).and_then(Value::as_f64).or_else(|| first_clip_rate(stack));
    // A rate that is none (0, or not a number) isn't taken: a clip saying so is refused
    // where its times are read, not divided by here.
    let rate = Rate::from_f64(first_rate.filter(|r| r.is_finite() && *r >= 0.001).unwrap_or(24.0));
    let start = match start_rt {
        Some(v) => read_rt(v)?.0,
        None => 0,
    };
    let mut tl = Timeline {
        name: tl_json.get("name").and_then(Value::as_str).unwrap_or("Imported").into(),
        rate,
        start,
        tracks: Vec::new(),
        markers: Vec::new(),
        metadata: tl_json.get("metadata").cloned().unwrap_or(json!({})),
    };
    for m in stack.get("markers").and_then(Value::as_array).map(Vec::as_slice).unwrap_or_default() {
        tl.markers.push(read_marker(m, 0)?);
    }
    let mut counts = (0, 0);
    for t in stack["children"].as_array().map(Vec::as_slice).unwrap_or_default() {
        if schema(t).0 != "Track" {
            report.add("Something other than a track at the top of the stack left out", "");
            continue;
        }
        let kind = match t.get("kind").and_then(Value::as_str) {
            Some("Audio") => Kind::Audio,
            Some("Video") | None => Kind::Video,
            Some(other) => {
                report.add(format!("Tracks of a kind editbrain doesn't know ({other}) left out"), t.get("name").and_then(Value::as_str).unwrap_or_default().to_string());
                continue;
            }
        };
        let n = if kind == Kind::Video { &mut counts.0 } else { &mut counts.1 };
        *n += 1;
        let default_name = format!("{}{n}", if kind == Kind::Video { "V" } else { "A" });
        let name = t.get("name").and_then(Value::as_str).filter(|s| !s.is_empty()).map(String::from).unwrap_or(default_name);
        if read_range(t.get("source_range").unwrap_or(&Value::Null))?.is_some() {
            report.add("A track's own trim left out (the whole track brought in)", name.clone());
        }
        for m in t.get("markers").and_then(Value::as_array).map(Vec::as_slice).unwrap_or_default() {
            tl.markers.push(read_marker(m, 0)?);
        }
        let track = read_track(t, &name, kind, &tl, &mut report).with_context(|| tx!("track {name}"))?;
        tl.tracks.push(track);
    }
    // Picture tracks first, then sound, each in its order.
    tl.tracks.sort_by_key(|t| t.kind == Kind::Audio);
    Ok((tl, report))
}

fn first_clip_rate(v: &Value) -> Option<f64> {
    if schema(v).0 == "Clip" {
        return v.get("source_range")?.get("duration")?.get("rate")?.as_f64();
    }
    v.get("children")?.as_array()?.iter().find_map(first_clip_rate)
}

fn read_track(t: &Value, name: &str, kind: Kind, tl: &Timeline, report: &mut Report) -> Result<Track> {
    let rate = tl.rate;
    let mut clips: Vec<Clip> = Vec::new();
    let mut cursor = 0;
    let mut pending: Option<Transition> = None;
    let kids = t["children"].as_array().map(Vec::as_slice).unwrap_or_default();
    for (i, c) in kids.iter().enumerate() {
        let at = place(tl, name, cursor);
        match schema(c).0 {
            "Transition" => {
                let (before, _) = read_rt(&c["in_offset"])?;
                let (after, _) = read_rt(&c["out_offset"])?;
                let meta = c.get("metadata").cloned().unwrap_or(json!({}));
                let kind = editbrain(&meta).and_then(|e| e.get("kind")).and_then(Value::as_str).map(String::from).unwrap_or_else(|| {
                    let ty = c.get("transition_type").and_then(Value::as_str).unwrap_or("");
                    if ty != "SMPTE_Dissolve" && !ty.is_empty() {
                        report.add(format!("Transitions other than dissolves ({ty}) brought in as dissolves"), at.clone());
                    }
                    "dissolve".into()
                });
                let tr = Transition { kind, before, after };
                let next_is_clip = kids.get(i + 1).is_some_and(|n| schema(n).0 == "Clip");
                match clips.last_mut() {
                    // Before a gap, or at the end: a fade out of the clip before.
                    Some(prev) if !next_is_clip && prev.start + prev.dur == cursor => prev.transition_out = Some(tr),
                    _ => pending = Some(tr),
                }
            }
            "Gap" => {
                cursor += item_length(c)?;
                pending = None;
            }
            "Clip" => {
                let cname = c.get("name").and_then(Value::as_str).unwrap_or_default().to_string();
                let dur = item_length(c)?;
                let range = read_range(c.get("source_range").unwrap_or(&Value::Null))?;
                let media = read_media(active_media(c), &cname, rate, report, &at)?;
                let Some(media) = media else {
                    cursor += dur;
                    continue;
                };
                let source_in = match range {
                    Some((s, _, _)) => s,
                    None => media.available.map_or(0, |a| a.0),
                };
                let meta = c.get("metadata").cloned().unwrap_or(json!({}));
                let eb = editbrain(&meta);
                let mut speed = None;
                for e in c.get("effects").and_then(Value::as_array).map(Vec::as_slice).unwrap_or_default() {
                    match schema(e).0 {
                        "LinearTimeWarp" => speed = e.get("time_scalar").and_then(Value::as_f64),
                        "FreezeFrame" => speed = Some(0.0),
                        other => report.add(format!("Effects left out ({})", e.get("effect_name").and_then(Value::as_str).unwrap_or(other)), format!("{cname} at {at}")),
                    }
                }
                let mut markers = Vec::new();
                for m in c.get("markers").and_then(Value::as_array).map(Vec::as_slice).unwrap_or_default() {
                    // A clip's markers are in its source's time.
                    markers.push(read_marker(m, source_in)?);
                }
                let transition = pending.take().or_else(|| eb.and_then(|e| e.get("transition_in")).and_then(read_transition_meta));
                let transition_out = eb.and_then(|e| e.get("transition_out")).and_then(read_transition_meta);
                clips.push(Clip {
                    name: cname,
                    start: cursor,
                    dur,
                    source_in,
                    media,
                    transition,
                    transition_out,
                    markers,
                    enabled: c.get("enabled").and_then(Value::as_bool).unwrap_or(true),
                    speed,
                    metadata: meta,
                });
                cursor += dur;
            }
            "Stack" | "Track" => {
                report.add("Nested timelines (compound clips) left out: a gap where each was", at);
                cursor += item_length(c)?;
            }
            other => {
                report.add(format!("Items of a kind editbrain doesn't know ({other}) left out"), at);
                cursor += item_length(c).unwrap_or(0);
            }
        }
    }
    Ok(Track { name: name.into(), kind, clips, metadata: t.get("metadata").cloned().unwrap_or(json!({})) })
}

#[cfg(test)]
pub(crate) fn tests_sample() -> Timeline {
    tests::sample()
}

#[cfg(test)]
mod tests {
    /// A Windows path written as file URLs have it, and read back; Linux's as it was.
    #[test]
    fn windows_paths_as_file_urls() {
        assert_eq!(file_url(r"C:\editbrain-test-media\m 7\a#.mov"), "file:///C:/editbrain-test-media/m%207/a%23.mov");
        assert_eq!(url_path("file:///C:/editbrain-test-media/m%207/a%23.mov"), "C:/editbrain-test-media/m 7/a#.mov");
        assert_eq!(file_url(r"\\pinehat5\nas\cam.mov"), "file://pinehat5/nas/cam.mov");
        assert_eq!(url_path("file://pinehat5/nas/cam.mov"), "//pinehat5/nas/cam.mov");
        assert_eq!(file_url("/media/B 2#.mov"), "file:///media/B%202%23.mov");
        assert_eq!(url_path("file://localhost/Volumes/m/x.mxf"), "/Volumes/m/x.mxf");
        // A Linux file named with a backslash keeps it, escaped.
        assert_eq!(file_url("/m/a\\b.mov"), "file:///m/a%5Cb.mov");
    }

    use super::*;

    pub(crate) fn sample() -> Timeline {
        let rate = Rate::new(24000, 1001);
        let f = rate.frame();
        let media = |name: &str, path: Option<&str>, track: &str| Media {
            name: name.into(),
            path: path.map(String::from),
            reel: Some(name.chars().take(8).collect()),
            track: Some(track.into()),
            rate,
            available: Some((f * 24 * 3600, f * 2000)),
            metadata: json!({}),
        };
        let clip = |name: &str, start: i64, dur: i64, src: i64, m: Media| Clip {
            name: name.into(),
            start: start * f,
            dur: dur * f,
            source_in: f * 24 * 3600 + src * f,
            media: m,
            transition: None,
            transition_out: None,
            markers: vec![],
            enabled: true,
            speed: None,
            metadata: json!({"editbrain": {"props": {"editbrain.gain": 0.5}}}),
        };
        let mut b = clip("B 2", 48, 24, 100, media("B 2", Some("/media/B 2#.mov"), "V1"));
        b.transition = Some(Transition { kind: "dissolve".into(), before: 6 * f, after: 6 * f });
        let mut a2 = clip("A", 100, 10, 0, media("A", None, "A1"));
        a2.transition_out = Some(Transition { kind: "dissolve".into(), before: 4 * f, after: 0 });
        Timeline {
            name: "Cut".into(),
            rate,
            start: f * 24 * 3600,
            tracks: vec![
                Track { name: "V1".into(), kind: Kind::Video, clips: vec![clip("A", 0, 48, 10, media("A", Some("/media/a.mov"), "V1")), b], metadata: json!({}) },
                Track { name: "A1".into(), kind: Kind::Audio, clips: vec![clip("A", 0, 48, 10, media("A", Some("/media/a.mov"), "A1")), a2], metadata: json!({}) },
            ],
            markers: vec![Marker { at: 30 * f, dur: 0, name: "look".into(), colour: "RED".into(), comment: "here".into(), metadata: json!({}) }],
            metadata: json!({"editbrain": {"sequence": 7}}),
        }
    }

    #[test]
    fn round_trips() {
        let tl = sample();
        let (doc, _) = write(&tl);
        let text = serde_json::to_string_pretty(&doc).unwrap();
        let back: Value = serde_json::from_str(&text).unwrap();
        let (got, report) = read(&back).unwrap();
        assert!(report.is_empty(), "{report:?}");
        assert_eq!(got.name, tl.name);
        assert_eq!(got.rate, tl.rate);
        assert_eq!(got.start, tl.start);
        assert_eq!(got.markers, tl.markers);
        for (a, b) in got.tracks.iter().zip(&tl.tracks) {
            assert_eq!(a.clips.len(), b.clips.len());
            for (x, y) in a.clips.iter().zip(&b.clips) {
                assert_eq!((x.start, x.dur, x.source_in, &x.transition, &x.transition_out), (y.start, y.dur, y.source_in, &y.transition, &y.transition_out), "{}", y.name);
                assert_eq!(x.media.path, y.media.path);
                assert_eq!(x.media.reel, y.media.reel);
                assert_eq!(x.media.track, y.media.track);
                assert_eq!(x.media.available, y.media.available);
                assert_eq!(x.metadata["editbrain"]["props"], y.metadata["editbrain"]["props"]);
            }
        }
        assert!(text.contains("file:///media/B%202%23.mov"), "escaped url");
        assert!(text.contains("\"MissingReference.1\""));
    }

    #[test]
    fn reads_clip_1_and_a_collection() {
        let doc = json!({"OTIO_SCHEMA": "SerializableCollection.1", "children": [{
            "OTIO_SCHEMA": "Timeline.1", "name": "Old", "global_start_time": null, "metadata": {},
            "tracks": {"OTIO_SCHEMA": "Stack.1", "children": [{"OTIO_SCHEMA": "Track.1", "kind": "Video", "name": "", "children": [
                {"OTIO_SCHEMA": "Gap.1", "source_range": {"start_time": {"rate": 25.0, "value": 0.0}, "duration": {"rate": 25.0, "value": 10.0}}},
                {"OTIO_SCHEMA": "Clip.1", "name": "x", "source_range": {"start_time": {"rate": 25.0, "value": 90000.0}, "duration": {"rate": 25.0, "value": 50.0}},
                 "media_reference": {"OTIO_SCHEMA": "ExternalReference.1", "target_url": "file://localhost/Volumes/m/x.mxf", "metadata": {"cmx_3600": {"reel": "X01"}}},
                 "effects": [{"OTIO_SCHEMA": "LinearTimeWarp.1", "effect_name": "LinearTimeWarp", "time_scalar": 2.0}, {"OTIO_SCHEMA": "Effect.1", "effect_name": "Blur"}]}
            ]}]}
        }]});
        let (tl, report) = read(&doc).unwrap();
        assert_eq!(tl.rate, Rate::new(25, 1));
        let c = &tl.tracks[0].clips[0];
        assert_eq!(tl.tracks[0].name, "V1");
        assert_eq!((c.start, c.dur, c.source_in), (10 * FLICKS / 25, 2 * FLICKS, 3600 * FLICKS));
        assert_eq!(c.media.path.as_deref(), Some("/Volumes/m/x.mxf"));
        assert_eq!(c.media.reel.as_deref(), Some("X01"));
        assert_eq!(c.speed, Some(2.0));
        assert!(report.notes.iter().any(|n| n.what.contains("Blur")), "{report:?}");
    }
}

#[cfg(test)]
mod files {
    /// With OTIO_SAMPLE_OUT set, the sample written there (for OpenTimelineIO itself to
    /// read); with OTIO_SAMPLE_IN, a file OpenTimelineIO wrote read and printed.
    #[test]
    fn sample_files() {
        if let Ok(out) = std::env::var("OTIO_SAMPLE_OUT") {
            let (doc, _) = super::write(&super::tests_sample());
            std::fs::write(out, serde_json::to_string_pretty(&doc).unwrap()).unwrap();
        }
        if let Ok(inp) = std::env::var("OTIO_SAMPLE_IN") {
            let doc: serde_json::Value = serde_json::from_str(&std::fs::read_to_string(inp).unwrap()).unwrap();
            let (tl, report) = super::read(&doc).unwrap();
            println!("READ {} rate {:?} start {}", tl.name, tl.rate, tl.start);
            for t in &tl.tracks {
                for c in &t.clips {
                    println!("CLIP {} {} {} {} {} {:?} {:?} {:?}", t.name, c.name, c.start, c.dur, c.source_in, c.media.path, c.transition, c.speed);
                }
            }
            for m in &tl.markers {
                println!("MARKER {} {} {}", m.at, m.name, m.colour);
            }
            println!("REPORT {:?}", report);
        }
    }
}
