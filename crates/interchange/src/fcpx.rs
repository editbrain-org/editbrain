//! FCPXML (.fcpxml): Final Cut Pro's own interchange, which Resolve reads and writes too.
//! Written as version 1.9; read from 1.6 on.
//!
//! Its cut is not tracks but a spine, a row of clips and gaps one after another, with
//! every other clip connected to the spine element it starts under, in a lane: above
//! the spine for picture (1, 2...), below for sound (-1, -2...). Here V1 is the spine
//! (the first sound track, for a cut with no picture), each other track a lane. A clip's
//! `offset` is where it starts in its parent's time (the sequence's for the spine, the
//! parent clip's source time for a connected clip), its `start` the source time it
//! starts at; times are whole frames as fractions of a second ("1001/24000s").
//!
//! A transition sits between two spine clips that both run under all of it, centered
//! on their cut. Media is an asset in <resources>, named by id.

use text::tx;
use std::collections::{BTreeMap, HashMap};
use std::fmt::Write as _;

use anyhow::{Context, Result, anyhow, bail};
use serde_json::json;

use crate::otio::{file_url, url_path};
use crate::{Clip, FLICKS, Flicks, Kind, Marker, Media, Rate, Report, Timeline, Track, Transition, place};

fn esc(s: &str) -> String {
    s.replace('&', "&amp;").replace('<', "&lt;").replace('>', "&gt;").replace('"', "&quot;")
}

fn gcd(a: i64, b: i64) -> i64 {
    if b == 0 { a.abs().max(1) } else { gcd(b, a % b) }
}

/// A time as FCPXML writes it: a fraction of a second, "3600s" or "1001/24000s".
pub fn time(t: Flicks) -> String {
    let g = gcd(t, FLICKS);
    let (n, d) = (t / g, FLICKS / g);
    if d == 1 { format!("{n}s") } else { format!("{n}/{d}s") }
}

/// "1001/24000s", "3600s" or "10.5s" as flicks.
pub fn parse_time(s: &str) -> Result<Flicks> {
    let v = s.trim().strip_suffix('s').ok_or_else(|| anyhow!(tx!("{s:?} is not a time (\"1001/24000s\")")))?;
    if let Some((n, d)) = v.split_once('/') {
        let (n, d): (i128, i128) = (n.trim().parse().with_context(|| tx!("the time {s:?}"))?, d.trim().parse().with_context(|| tx!("the time {s:?}"))?);
        if d <= 0 {
            bail!(tx!("{s:?} is not a time"));
        }
        return Ok(((n * FLICKS as i128 + d / 2) / d) as Flicks);
    }
    match v.parse::<i64>() {
        Ok(n) => Ok(n * FLICKS),
        Err(_) => Ok((v.parse::<f64>().with_context(|| tx!("the time {s:?}"))? * FLICKS as f64).round() as Flicks),
    }
}

/// The number in a track label: 2 for "A2".
fn track_number(name: &str) -> usize {
    name.trim_start_matches(|c: char| !c.is_ascii_digit()).parse().unwrap_or(1).max(1)
}

fn transition_name(kind: &str) -> &'static str {
    if kind == "dip_black" { "Fade To Color" } else { "Cross Dissolve" }
}

/// The timeline as FCPXML.
pub fn write(tl: &Timeline) -> (String, Report) {
    let mut report = Report::default();
    let r = tl.rate;
    let drop = tl.metadata["edl"]["drop_frame"].as_bool().unwrap_or(false);
    let tc_format = if drop { "DF" } else { "NDF" };
    let (w, h) = (tl.metadata["editbrain"]["size"][0].as_i64().unwrap_or(1920), tl.metadata["editbrain"]["size"][1].as_i64().unwrap_or(1080));

    // Formats by rate (r1 the sequence's), then an asset for each piece of media.
    let mut formats: Vec<Rate> = vec![r];
    struct Asset {
        id: String,
        name: String,
        src: Option<String>,
        rate: Rate,
        available: Option<(Flicks, Flicks)>,
        video: bool,
        audio: usize,
    }
    let mut assets: Vec<Asset> = Vec::new();
    let mut by: HashMap<String, usize> = HashMap::new();
    let key = |m: &Media| m.path.clone().unwrap_or_else(|| format!("name:{}", m.name));
    for t in &tl.tracks {
        for c in &t.clips {
            let i = *by.entry(key(&c.media)).or_insert_with(|| {
                assets.push(Asset { id: String::new(), name: c.media.name.clone(), src: c.media.path.clone(), rate: c.media.rate, available: c.media.available, video: false, audio: 0 });
                assets.len() - 1
            });
            match t.kind {
                Kind::Video => assets[i].video = true,
                Kind::Audio => assets[i].audio = assets[i].audio.max(c.media.track.as_deref().map_or(1, track_number)),
            }
            if !formats.contains(&c.media.rate) {
                formats.push(c.media.rate);
            }
        }
    }
    let format_id = |rate: Rate| format!("r{}", formats.iter().position(|f| *f == rate).unwrap_or(0) + 1);
    for (i, a) in assets.iter_mut().enumerate() {
        a.id = format!("r{}", formats.len() + i + 1);
    }

    let mut x = String::new();
    x.push_str("<?xml version=\"1.0\" encoding=\"UTF-8\"?>\n<!DOCTYPE fcpxml>\n<fcpxml version=\"1.9\">\n  <resources>\n");
    for (i, f) in formats.iter().enumerate() {
        let _ = writeln!(x, "    <format id=\"r{}\" frameDuration=\"{}\" width=\"{w}\" height=\"{h}\"/>", i + 1, time(f.frame()));
    }
    for a in &assets {
        let (start, dur) = a.available.unwrap_or((0, 0));
        let _ = write!(x, "    <asset id=\"{}\" name=\"{}\" start=\"{}\"", a.id, esc(&a.name), time(start));
        if dur > 0 {
            let _ = write!(x, " duration=\"{}\"", time(dur));
        }
        if a.video {
            let _ = write!(x, " hasVideo=\"1\" format=\"{}\"", format_id(a.rate));
        }
        if a.audio > 0 {
            let _ = write!(x, " hasAudio=\"1\" audioSources=\"1\" audioChannels=\"{}\" audioRate=\"48000\"", a.audio);
        }
        match &a.src {
            Some(p) => {
                let _ = writeln!(x, ">\n      <media-rep kind=\"original-media\" src=\"{}\"/>\n    </asset>", esc(&file_url(p)));
            }
            None => x.push_str("/>\n"),
        }
    }
    x.push_str("  </resources>\n");

    // The spine: the first picture track, else the first sound track.
    let spine = tl.tracks.iter().position(|t| t.kind == Kind::Video && !t.clips.is_empty()).or_else(|| tl.tracks.iter().position(|t| !t.clips.is_empty()));
    let length = tl.length();
    // Each other track's lane: picture above the spine, sound below.
    let mut lanes: BTreeMap<usize, i64> = BTreeMap::new();
    let (mut up, mut down) = (0, 0);
    for (i, t) in tl.tracks.iter().enumerate() {
        if Some(i) == spine {
            continue;
        }
        match t.kind {
            Kind::Video => {
                up += 1;
                lanes.insert(i, up);
            }
            Kind::Audio => {
                down -= 1;
                lanes.insert(i, down);
            }
        }
    }

    // One clip as an element: `offset` in its parent's time, `shorter` the handles it
    // gives to transitions on either side (it runs under them).
    let clip_xml = |c: &Clip, t: &Track, offset: Flicks, lane: Option<i64>, (lead, tail): (Flicks, Flicks), kids: &str, report: &mut Report, pad: &str| -> String {
        let a = &assets[by[&key(&c.media)]];
        let mut s = String::new();
        let _ = write!(s, "{pad}<asset-clip ref=\"{}\"", a.id);
        if let Some(l) = lane {
            let _ = write!(s, " lane=\"{l}\"");
        }
        let _ = write!(s, " name=\"{}\" offset=\"{}\" start=\"{}\" duration=\"{}\" tcFormat=\"{tc_format}\"", esc(&c.name), time(offset - lead), time(c.source_in - lead), time(c.dur + lead + tail));
        let _ = write!(s, " srcEnable=\"{}\"", if t.kind == Kind::Video { "video" } else { "audio" });
        if t.kind == Kind::Video && c.media.rate != r {
            let _ = write!(s, " format=\"{}\"", format_id(c.media.rate));
        }
        if !c.enabled {
            s.push_str(" enabled=\"0\"");
        }
        if c.speed.is_some_and(|v| (v - 1.0).abs() > 1e-9) {
            report.add("Speed changes left out: the clip plays at normal speed from its first frame", place(tl, &t.name, c.start));
        }
        let mut inner = String::from(kids);
        for m in &c.markers {
            let _ = writeln!(inner, "{pad}  <marker start=\"{}\" duration=\"{}\" value=\"{}\"{}/>", time(c.source_in + m.at), time(m.dur.max(r.frame())), esc(&m.name), if m.comment.is_empty() { String::new() } else { format!(" note=\"{}\"", esc(&m.comment)) });
        }
        if t.kind == Kind::Audio {
            let _ = writeln!(inner, "{pad}  <audio-channel-source srcCh=\"{}\" role=\"dialogue\"/>", c.media.track.as_deref().map_or(1, track_number));
        }
        if inner.is_empty() {
            s.push_str("/>\n");
        } else {
            let _ = write!(s, ">\n{inner}{pad}</asset-clip>\n");
        }
        s
    };

    // What is connected to a spine element covering [from, to): the clips of every other
    // track that start in it, their offsets in its source time (`base` at `from`).
    let connected = |from: Flicks, to: Flicks, base: Flicks, report: &mut Report, pad: &str| -> String {
        let mut s = String::new();
        for (&i, &lane) in &lanes {
            let t = &tl.tracks[i];
            for c in t.clips.iter().filter(|c| c.start >= from && c.start < to) {
                if c.transition.is_some() || c.transition_out.is_some() {
                    report.add("Transitions off the first picture track left out (a cut there)", place(tl, &t.name, c.start));
                }
                s.push_str(&clip_xml(c, t, base + (c.start - from), Some(lane), (0, 0), "", report, pad));
            }
        }
        s
    };

    let mut body = String::new();
    let pad = "            ";
    let mut at: Flicks = 0;
    let mut markers: Vec<&Marker> = tl.markers.iter().collect();
    let gap = |from: Flicks, to: Flicks, body: &mut String, markers: &mut Vec<&Marker>, report: &mut Report| {
        let mut kids = connected(from, to, 0, report, &format!("{pad}  "));
        markers.retain(|m| {
            let here = m.at >= from && m.at < to;
            if here {
                let _ = writeln!(kids, "{pad}  <marker start=\"{}\" duration=\"{}\" value=\"{}\"{}/>", time(m.at - from), time(m.dur.max(r.frame())), esc(&m.name), if m.comment.is_empty() { String::new() } else { format!(" note=\"{}\"", esc(&m.comment)) });
            }
            !here
        });
        if kids.is_empty() {
            let _ = writeln!(body, "{pad}<gap name=\"Gap\" offset=\"{}\" start=\"0s\" duration=\"{}\"/>", time(tl.start + from), time(to - from));
        } else {
            let _ = write!(body, "{pad}<gap name=\"Gap\" offset=\"{}\" start=\"0s\" duration=\"{}\">\n{kids}{pad}</gap>\n", time(tl.start + from), time(to - from));
        }
    };
    if let Some(si) = spine {
        let t = &tl.tracks[si];
        // A transition as the spine has it: centered on its cut, whole frames a side.
        let half = |tr: &Transition| ((tr.before + tr.after) / 2 / r.frame()).max(1) * r.frame();
        for (k, c) in t.clips.iter().enumerate() {
            if c.start > at {
                gap(at, c.start, &mut body, &mut markers, &mut report);
            }
            // Its transition in: from the clip before when they touch, else from nothing.
            let lead = match &c.transition {
                Some(tr) => {
                    if !matches!(tr.kind.as_str(), "dissolve" | "dip_black") {
                        report.add(format!("{} sent as a cross dissolve of the same length", tr.kind), place(tl, &t.name, c.start));
                    }
                    if tr.before != tr.after {
                        report.add("Transitions not centered on their cut sent centered, the same length", place(tl, &t.name, c.start));
                    }
                    let touching = k > 0 && t.clips[k - 1].start + t.clips[k - 1].dur == c.start;
                    let h = half(tr);
                    if touching {
                        let _ = writeln!(body, "{pad}<transition name=\"{}\" offset=\"{}\" duration=\"{}\"/>", transition_name(&tr.kind), time(tl.start + c.start - h), time(2 * h));
                        h
                    } else {
                        report.add("Fades in from nothing left out (a cut there)", place(tl, &t.name, c.start));
                        0
                    }
                }
                None => 0,
            };
            let tail = match t.clips.get(k + 1) {
                Some(n) if n.start == c.start + c.dur => n.transition.as_ref().map_or(0, &half),
                _ => 0,
            };
            if c.transition_out.is_some() {
                report.add("Fades out to nothing left out (a cut there)", place(tl, &t.name, c.start + c.dur));
            }
            let mut kids = connected(c.start, c.start + c.dur, c.source_in, &mut report, &format!("{pad}  "));
            markers.retain(|m| {
                let here = m.at >= c.start && m.at < c.start + c.dur;
                if here {
                    let _ = writeln!(kids, "{pad}  <marker start=\"{}\" duration=\"{}\" value=\"{}\"{}/>", time(c.source_in + m.at - c.start), time(m.dur.max(r.frame())), esc(&m.name), if m.comment.is_empty() { String::new() } else { format!(" note=\"{}\"", esc(&m.comment)) });
                }
                !here
            });
            body.push_str(&clip_xml(c, t, tl.start + c.start, None, (lead, tail), &kids, &mut report, pad));
            at = c.start + c.dur;
        }
    }
    if at < length {
        gap(at, length, &mut body, &mut markers, &mut report);
    }
    for m in markers {
        report.add("Markers past the end of the cut left out", m.name.clone());
    }

    let _ = write!(
        x,
        "  <library>\n    <event name=\"{name}\">\n      <project name=\"{name}\">\n        <sequence format=\"r1\" duration=\"{dur}\" tcStart=\"{start}\" tcFormat=\"{tc_format}\" audioLayout=\"stereo\" audioRate=\"48k\">\n          <spine>\n{body}          </spine>\n        </sequence>\n      </project>\n    </event>\n  </library>\n</fcpxml>\n",
        name = esc(&tl.name),
        dur = time(length),
        start = time(tl.start),
    );
    (x, report)
}

struct AssetInfo {
    name: String,
    path: Option<String>,
    rate: Option<Rate>,
    available: Option<(Flicks, Flicks)>,
    video: bool,
    audio: bool,
}

/// One clip read, before it is put in a track: where it goes and what it is.
struct Read {
    video: bool,
    /// The spine is 0; connected clips their lane.
    lane: i64,
    clip: Clip,
    /// A spine clip's place in the spine's row, for its transitions.
    spine: Option<usize>,
}

fn attr_time(n: roxmltree::Node, name: &str) -> Result<Option<Flicks>> {
    n.attribute(name).map(parse_time).transpose()
}

/// FCPXML as a timeline: its first sequence.
pub fn read(xml: &str) -> Result<(Timeline, Report)> {
    let doc = roxmltree::Document::parse_with_options(xml, roxmltree::ParsingOptions { allow_dtd: true, ..Default::default() }).context(tx!("not XML"))?;
    let root = doc.root_element();
    if !root.has_tag_name("fcpxml") {
        bail!(tx!("not an FCPXML file (no fcpxml)"));
    }
    let mut report = Report::default();
    let mut formats: HashMap<String, (Option<Rate>, Option<(i64, i64)>)> = HashMap::new();
    let mut assets: HashMap<String, AssetInfo> = HashMap::new();
    for n in root.descendants().filter(|n| n.has_tag_name("format")) {
        let Some(id) = n.attribute("id") else { continue };
        let rate = match attr_time(n, "frameDuration")? {
            Some(d) if d > 0 => Some(Rate::from_f64(FLICKS as f64 / d as f64)),
            _ => None,
        };
        let size = n.attribute("width").and_then(|w| w.parse().ok()).zip(n.attribute("height").and_then(|h| h.parse().ok()));
        formats.insert(id.to_string(), (rate, size));
    }
    for n in root.descendants().filter(|n| n.has_tag_name("asset")) {
        let Some(id) = n.attribute("id") else { continue };
        let src = n.children().find(|c| c.has_tag_name("media-rep")).and_then(|m| m.attribute("src")).or_else(|| n.attribute("src"));
        let dur = attr_time(n, "duration")?.unwrap_or(0);
        assets.insert(id.to_string(), AssetInfo {
            name: n.attribute("name").unwrap_or_default().to_string(),
            path: src.map(url_path),
            rate: n.attribute("format").and_then(|f| formats.get(f)).and_then(|f| f.0),
            available: (dur > 0).then_some((attr_time(n, "start")?.unwrap_or(0), dur)),
            video: n.attribute("hasVideo") == Some("1"),
            audio: n.attribute("hasAudio") == Some("1"),
        });
    }
    let seqs: Vec<_> = root.descendants().filter(|n| n.has_tag_name("sequence")).collect();
    let seq = *seqs.first().ok_or_else(|| anyhow!(tx!("this FCPXML holds no sequence (a project's cut)")))?;
    if seqs.len() > 1 {
        report.add(format!("The file holds {} sequences: the first brought in", seqs.len()), "");
    }
    let (rate, size) = seq.attribute("format").and_then(|f| formats.get(f)).cloned().unwrap_or((None, None));
    let rate = rate.unwrap_or(Rate::new(24000, 1001));
    let name = seq.parent().and_then(|p| p.attribute("name")).unwrap_or("cut").to_string();
    let mut tl = Timeline {
        name,
        rate,
        start: attr_time(seq, "tcStart")?.unwrap_or(0),
        tracks: Vec::new(),
        markers: Vec::new(),
        metadata: json!({"edl": {"drop_frame": seq.attribute("tcFormat") == Some("DF")}, "editbrain": {"size": size.map(|(w, h)| json!([w, h]))}}),
    };
    let spine = seq.children().find(|c| c.has_tag_name("spine")).ok_or_else(|| anyhow!(tx!("the sequence has no spine")))?;

    let mut found: Vec<Read> = Vec::new();
    // (where it starts, its length, kind) of each spine transition, with the spine
    // clips' count before it.
    let mut transitions: Vec<(usize, Flicks, Flicks, String)> = Vec::new();
    let mut spine_n = 0usize;
    // An element at `at` (from the cut's start); connected clips under it by its source time.
    fn element(n: roxmltree::Node, at: Flicks, lane: i64, spine: Option<usize>, assets: &HashMap<String, AssetInfo>, rate: Rate, tl: &mut Timeline, found: &mut Vec<Read>, report: &mut Report) -> Result<()> {
        let tag = n.tag_name().name();
        let dur = attr_time(n, "duration")?.unwrap_or(0);
        let start = attr_time(n, "start")?.unwrap_or(0);
        let label = n.attribute("name").unwrap_or_default().to_string();
        // What it plays: itself for an asset-clip, its first video or audio for a clip.
        let reference = match tag {
            "asset-clip" => n.attribute("ref"),
            "clip" => n.descendants().find(|c| (c.has_tag_name("video") || c.has_tag_name("audio")) && c.attribute("ref").is_some()).and_then(|c| c.attribute("ref")),
            "video" | "audio" => n.attribute("ref"),
            _ => None,
        };
        match (tag, reference.and_then(|r| assets.get(r))) {
            ("gap", _) => {}
            ("asset-clip" | "clip" | "video" | "audio", Some(a)) => {
                let enable = n.attribute("srcEnable").unwrap_or("all");
                let video = enable != "audio" && tag != "audio" && (a.video || !a.audio);
                let audio = enable != "video" && tag != "video" && a.audio;
                let channel = n.children().find(|c| c.has_tag_name("audio-channel-source")).and_then(|c| c.attribute("srcCh")).and_then(|s| s.split(',').next()?.trim().parse::<usize>().ok()).unwrap_or(1);
                if n.children().any(|c| c.has_tag_name("timeMap")) {
                    report.add("Speed changes left out: the clip plays at normal speed from its first frame", format!("{label} {}", tl.record_tc(at, false)));
                }
                if n.children().any(|c| c.has_tag_name("adjust-volume")) {
                    report.add("Levels left out", format!("{label} {}", tl.record_tc(at, false)));
                }
                let markers: Vec<Marker> = n
                    .children()
                    .filter(|c| c.has_tag_name("marker") || c.has_tag_name("chapter-marker"))
                    .filter_map(|m| {
                        let t = attr_time(m, "start").ok()??;
                        Some(Marker { at: t - start, dur: 0, name: m.attribute("value").unwrap_or_default().to_string(), colour: "RED".into(), comment: m.attribute("note").unwrap_or_default().to_string(), metadata: json!({}) })
                    })
                    .collect();
                let make = |video: bool, markers: Vec<Marker>| Clip {
                    name: if label.is_empty() { a.name.clone() } else { label.clone() },
                    start: at,
                    dur,
                    source_in: start,
                    media: Media { name: a.name.clone(), path: a.path.clone(), reel: None, track: Some(if video { "V1".into() } else { format!("A{channel}") }), rate: a.rate.unwrap_or(rate), available: a.available, metadata: json!({}) },
                    transition: None,
                    transition_out: None,
                    markers,
                    enabled: n.attribute("enabled") != Some("0"),
                    speed: None,
                    metadata: json!({}),
                };
                if video {
                    found.push(Read { video: true, lane, clip: make(true, markers.clone()), spine });
                }
                if audio {
                    found.push(Read { video: false, lane, clip: make(false, if video { Vec::new() } else { markers }), spine });
                }
            }
            ("asset-clip" | "clip" | "video" | "audio", None) => report.add("Clips whose media the file does not describe left out", format!("{label} {}", tl.record_tc(at, false))),
            (other, _) => report.add(format!("{other} elements left out (a gap there): compound clips, multicam, titles and generators are not read"), format!("{label} {}", tl.record_tc(at, false))),
        }
        // A gap's markers are the cut's own.
        if tag == "gap" {
            for m in n.children().filter(|c| c.has_tag_name("marker")) {
                if let Some(t) = attr_time(m, "start")? {
                    tl.markers.push(Marker { at: at + t - start, dur: 0, name: m.attribute("value").unwrap_or_default().to_string(), colour: "RED".into(), comment: m.attribute("note").unwrap_or_default().to_string(), metadata: json!({}) });
                }
            }
        }
        // What is connected to it.
        for c in n.children().filter(|c| c.is_element() && c.attribute("lane").is_some() && c.attribute("offset").is_some()) {
            let l: i64 = c.attribute("lane").and_then(|l| l.parse().ok()).unwrap_or(1);
            let off = attr_time(c, "offset")?.unwrap_or(start);
            element(c, at + (off - start), if lane == 0 { l } else { lane + l }, None, assets, rate, tl, found, report)?;
        }
        Ok(())
    }
    let mut running: Flicks = 0;
    for n in spine.children().filter(|c| c.is_element()) {
        let at = attr_time(n, "offset")?.map_or(running, |o| o - tl.start);
        let dur = attr_time(n, "duration")?.unwrap_or(0);
        if n.has_tag_name("transition") {
            let kind = if n.attribute("name").is_some_and(|x| x.contains("Color") || x.contains("Dip") || x.contains("Black")) { "dip_black" } else { "dissolve" };
            transitions.push((spine_n, at, dur, kind.to_string()));
            continue;
        }
        element(n, at, 0, Some(spine_n), &assets, rate, &mut tl, &mut found, &mut report)?;
        spine_n += 1;
        running = at + dur;
    }
    // Each transition: the clips either side run under all of it (trimmed back to the
    // cut at its middle), or meet at a cut inside it.
    for (k, t_at, t_dur, kind) in transitions {
        if k == 0 {
            report.add("Fades in from nothing left out (a cut there)", tl.record_tc(t_at, false));
            continue;
        }
        let end = t_at + t_dur;
        for video in [true, false] {
            let a = found.iter().position(|f| f.spine == Some(k - 1) && f.video == video);
            let b = found.iter().position(|f| f.spine == Some(k) && f.video == video);
            let (Some(a), Some(b)) = (a, b) else { continue };
            let (a_end, b_start) = (found[a].clip.start + found[a].clip.dur, found[b].clip.start);
            let cut = if a_end > b_start {
                // Both run under it: the cut is its middle, on a frame.
                let mid = t_at + (t_dur / 2 / rate.frame()) * rate.frame();
                found[a].clip.dur = mid - found[a].clip.start;
                found[b].clip.source_in += mid - b_start;
                found[b].clip.dur -= mid - b_start;
                found[b].clip.start = mid;
                mid
            } else {
                b_start
            };
            if cut > t_at && cut < end {
                found[b].clip.transition = Some(Transition { kind: kind.clone(), before: cut - t_at, after: end - cut });
            }
        }
    }
    // Lanes to tracks: picture from the lowest lane up, sound from the spine down.
    let mut video: BTreeMap<i64, Vec<Clip>> = BTreeMap::new();
    let mut audio: BTreeMap<i64, Vec<Clip>> = BTreeMap::new();
    for f in found {
        if f.video {
            video.entry(f.lane).or_default().push(f.clip);
        } else {
            // Sound below the spine first (-1, -2...), then any above it.
            audio.entry(if f.lane <= 0 { -f.lane } else { 1000 + f.lane }).or_default().push(f.clip);
        }
    }
    for (kind, lanes, letter) in [(Kind::Video, video, 'V'), (Kind::Audio, audio, 'A')] {
        for (i, (_, mut clips)) in lanes.into_iter().enumerate() {
            clips.sort_by_key(|c| c.start);
            let name = format!("{letter}{}", i + 1);
            // Clips of one lane never overlap in a file Final Cut wrote; one that does is cut short.
            for j in 1..clips.len() {
                let end = clips[j - 1].start + clips[j - 1].dur;
                if end > clips[j].start {
                    report.add("Clips overlapping in one lane cut short where the next starts", place(&tl, &name, clips[j].start));
                    clips[j - 1].dur = clips[j].start - clips[j - 1].start;
                }
            }
            clips.retain(|c| c.dur > 0);
            tl.tracks.push(Track { name, kind, clips, metadata: json!({}) });
        }
    }
    Ok((tl, report))
}

#[cfg(test)]
mod tests {
    use super::*;

    fn clip(name: &str, start: i64, dur: i64, source_in: i64, track: &str, r: Rate) -> Clip {
        Clip {
            name: name.into(),
            start: r.flicks(start),
            dur: r.flicks(dur),
            source_in: r.flicks(source_in),
            media: Media { name: name.into(), path: Some(format!("/media/{name}.mov")), reel: None, track: Some(track.into()), rate: r, available: Some((r.flicks(86400), r.flicks(2400))), metadata: json!({}) },
            transition: None,
            transition_out: None,
            markers: vec![],
            enabled: true,
            speed: None,
            metadata: json!({}),
        }
    }

    fn cut() -> Timeline {
        let r = Rate::new(24000, 1001);
        let mut b = clip("B", 100, 50, 86600, "V1", r);
        b.transition = Some(Transition { kind: "dissolve".into(), before: r.flicks(6), after: r.flicks(6) });
        let mut a = clip("A", 0, 100, 86500, "V1", r);
        a.markers.push(Marker { at: r.flicks(10), dur: 0, name: "look".into(), colour: "RED".into(), comment: "here".into(), metadata: json!({}) });
        Timeline {
            name: "cut & paste".into(),
            rate: r,
            start: r.flicks(86400),
            tracks: vec![
                // A gap on V1 from 150 to 200, then C; V2 over the gap and over C.
                Track { name: "V1".into(), kind: Kind::Video, clips: vec![a, b, clip("C", 200, 40, 86700, "V1", r)], metadata: json!({}) },
                Track { name: "V2".into(), kind: Kind::Video, clips: vec![clip("T", 160, 20, 86400, "V1", r), clip("T", 210, 10, 86450, "V1", r)], metadata: json!({}) },
                Track { name: "A1".into(), kind: Kind::Audio, clips: vec![clip("A", 0, 100, 86500, "A1", r), clip("B", 100, 50, 86600, "A1", r)], metadata: json!({}) },
                Track { name: "A2".into(), kind: Kind::Audio, clips: vec![clip("A", 0, 100, 86500, "A2", r), clip("M", 120, 120, 86400, "A1", r)], metadata: json!({}) },
            ],
            markers: vec![Marker { at: r.flicks(170), dur: 0, name: "gap".into(), colour: "RED".into(), comment: String::new(), metadata: json!({}) }],
            metadata: json!({}),
        }
    }

    fn shape(tl: &Timeline) -> Vec<(String, Vec<(String, i64, i64, i64, Option<String>, Option<(i64, i64)>)>)> {
        let r = tl.rate;
        tl.tracks
            .iter()
            .map(|t| (t.name.clone(), t.clips.iter().map(|c| (c.media.name.clone(), r.frames(c.start), r.frames(c.dur), r.frames(c.source_in), c.media.track.clone(), c.transition.as_ref().map(|x| (r.frames(x.before), r.frames(x.after))))).collect()))
            .collect()
    }

    #[test]
    fn times_are_fractions_of_a_second_on_frames() {
        let r = Rate::new(24000, 1001);
        assert_eq!(time(r.frame()), "1001/24000s");
        assert_eq!(time(3600 * FLICKS), "3600s");
        assert_eq!(time(r.flicks(86400)), "18018/5s");
        for t in [0, r.frame(), r.flicks(86400), r.flicks(1234567)] {
            assert_eq!(parse_time(&time(t)).unwrap(), t);
        }
        assert_eq!(parse_time("10.5s").unwrap(), FLICKS * 21 / 2);
        assert!(parse_time("10").is_err());
    }

    #[test]
    fn a_cut_goes_out_and_comes_back_the_same() {
        let tl = cut();
        let (xml, report) = write(&tl);
        assert!(report.is_empty(), "{report:?}");
        assert!(xml.contains("<fcpxml version=\"1.9\">") && xml.contains("<project name=\"cut &amp; paste\">"), "{xml}");
        // The dissolve: 12 frames centered on the cut at 100, both clips running under it.
        assert!(xml.contains(&format!("<transition name=\"Cross Dissolve\" offset=\"{}\" duration=\"{}\"/>", time(tl.rate.flicks(86400 + 94)), time(tl.rate.flicks(12)))), "{xml}");
        assert!(xml.contains(&format!("name=\"A\" offset=\"{}\" start=\"{}\" duration=\"{}\"", time(tl.rate.flicks(86400)), time(tl.rate.flicks(86500)), time(tl.rate.flicks(106)))), "{xml}");
        assert!(xml.contains(&format!("name=\"B\" offset=\"{}\" start=\"{}\" duration=\"{}\"", time(tl.rate.flicks(86400 + 94)), time(tl.rate.flicks(86594)), time(tl.rate.flicks(56)))), "{xml}");
        // V2's first clip is connected to the gap, 10 frames into it.
        assert!(xml.contains(&format!("<asset-clip ref=\"r3\" lane=\"1\" name=\"T\" offset=\"{}\"", time(tl.rate.flicks(10)))) || xml.contains("lane=\"1\" name=\"T\""), "{xml}");
        let (back, report) = read(&xml).unwrap();
        assert!(report.is_empty(), "{report:?}");
        assert_eq!(shape(&back), shape(&tl));
        assert_eq!((back.name.as_str(), back.rate, back.start), ("cut & paste", tl.rate, tl.start));
        assert_eq!(back.tracks[0].clips[0].markers.iter().map(|m| (tl.rate.frames(m.at), m.name.as_str(), m.comment.as_str())).collect::<Vec<_>>(), [(10, "look", "here")]);
        assert_eq!(back.markers.iter().map(|m| (tl.rate.frames(m.at), m.name.as_str())).collect::<Vec<_>>(), [(170, "gap")]);
        assert_eq!(back.tracks[0].clips[0].media.path.as_deref(), Some("/media/A.mov"));
        assert_eq!(back.tracks[0].clips[0].media.available, Some((tl.rate.flicks(86400), tl.rate.flicks(2400))));
    }

    #[test]
    fn reads_a_clip_with_its_picture_and_sound_as_final_cut_writes_it() {
        // One asset-clip with picture and sound, a title over it, and a cut inside a transition.
        let xml = r#"<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE fcpxml>
<fcpxml version="1.10">
  <resources>
    <format id="r1" name="FFVideoFormat1080p25" frameDuration="100/2500s" width="1920" height="1080"/>
    <asset id="r2" name="shot" start="0s" duration="100s" hasVideo="1" hasAudio="1" format="r1" audioChannels="2"><media-rep kind="original-media" src="file:///Volumes/x/shot%201.mov"/></asset>
    <effect id="r3" name="Basic Title" uid=".../Titles.localized/Basic Title.moti"/>
  </resources>
  <library><event name="e"><project name="p">
    <sequence format="r1" duration="20s" tcStart="3600s" tcFormat="NDF">
      <spine>
        <asset-clip ref="r2" offset="3600s" name="shot" start="10s" duration="10s">
          <title ref="r3" lane="1" offset="12s" name="Hello" duration="3s"/>
          <asset-clip ref="r2" lane="-1" offset="11s" name="wild" start="50s" duration="4s" srcEnable="audio"/>
        </asset-clip>
        <transition name="Cross Dissolve" offset="3609s" duration="2s"/>
        <asset-clip ref="r2" offset="3610s" name="shot" start="30s" duration="10s" enabled="0"/>
      </spine>
    </sequence>
  </project></event></library>
</fcpxml>"#;
        let (tl, report) = read(xml).unwrap();
        assert_eq!(tl.rate, Rate::new(25, 1));
        assert_eq!(tl.start, 3600 * FLICKS);
        let names: Vec<&str> = tl.tracks.iter().map(|t| t.name.as_str()).collect();
        assert_eq!(names, ["V1", "A1", "A2"]);
        let s = shape(&tl);
        assert_eq!(s[0].1, [("shot".to_string(), 0, 250, 250, Some("V1".to_string()), None), ("shot".to_string(), 250, 250, 750, Some("V1".to_string()), Some((25, 25)))]);
        assert_eq!(s[1].1.len(), 2, "the spine's sound beside its picture");
        assert_eq!(s[2].1, [("shot".to_string(), 25, 100, 1250, Some("A1".to_string()), None)]);
        assert!(!tl.tracks[0].clips[1].enabled);
        assert_eq!(tl.tracks[0].clips[0].media.path.as_deref(), Some("/Volumes/x/shot 1.mov"));
        let whats: Vec<&str> = report.notes.iter().map(|n| n.what.as_str()).collect();
        assert!(whats.iter().any(|w| w.starts_with("title elements left out")), "{whats:?}");
        assert!(read("<xmeml version=\"4\"/>").is_err());
    }
}
