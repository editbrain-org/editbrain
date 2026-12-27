//! Final Cut Pro 7 XML (xmeml, .xml): Premiere's door, and Resolve's surest XML.
//! Written as xmeml version 4 (what Premiere and OTIO write); read from 4 and 5.
//!
//! A sequence of tracks of clipitems and transitionitems. A clipitem's start and end
//! are record frames, its in and out frames of its file from the file's first frame
//! (the file's own timecode is beside it in <file>). A clip that runs into a transition
//! has -1 for that end, its in or out reaching into its handle to cover it, and the
//! transitionitem holds where it starts and ends and how it sits on the cut (center,
//! start, end; start-black and end-black for a fade from or to nothing). A file is
//! written whole once and named by id after. Audio levels and pan are the Audio Levels
//! and Audio Pan filters; sequence markers are <marker>s.

use text::tx;
use std::collections::HashMap;
use std::fmt::Write as _;

use anyhow::{Context, Result, anyhow, bail};
use serde_json::{Value, json};

use crate::otio::{file_url, url_path};
use crate::timecode;
use crate::{Clip, Flicks, Kind, Marker, Media, Rate, Report, Timeline, Track, Transition, place};

fn esc(s: &str) -> String {
    s.replace('&', "&amp;").replace('<', "&lt;").replace('>', "&gt;").replace('"', "&quot;")
}

fn rate_xml(r: Rate, pad: &str) -> String {
    let ntsc = r.den == 1001;
    format!("{pad}<rate>\n{pad}  <timebase>{}</timebase>\n{pad}  <ntsc>{}</ntsc>\n{pad}</rate>\n", timecode::fps(r), if ntsc { "TRUE" } else { "FALSE" })
}

fn tc_xml(frame: i64, r: Rate, drop: bool, pad: &str) -> String {
    format!(
        "{pad}<timecode>\n{}{pad}  <string>{}</string>\n{pad}  <frame>{frame}</frame>\n{pad}  <displayformat>{}</displayformat>\n{pad}</timecode>\n",
        rate_xml(r, &format!("{pad}  ")),
        timecode::format(frame, r, drop),
        if drop { "DF" } else { "NDF" }
    )
}

fn transition_effect(kind: &str, media: &str) -> (String, &'static str) {
    let (name, id, cat) = match (kind, media) {
        ("dip_black", "video") => ("Dip to Color Dissolve", "Dip to Color Dissolve", "Dissolve"),
        (_, "audio") => ("Cross Fade (+3dB)", "KGAudioTransCrossFade3dB", "audiotransition"),
        _ => ("Cross Dissolve", "Cross Dissolve", "Dissolve"),
    };
    (format!("<name>{name}</name><effectid>{id}</effectid><effectcategory>{cat}</effectcategory><effecttype>transition</effecttype><mediatype>{media}</mediatype>"), name)
}

/// The number in a track label: 2 for "A2".
fn track_number(name: &str) -> usize {
    name.trim_start_matches(|c: char| !c.is_ascii_digit()).parse().unwrap_or(1).max(1)
}

/// The timeline as FCP 7 XML.
pub fn write(tl: &Timeline) -> (String, Report) {
    let mut report = Report::default();
    let r = tl.rate;
    let fr = |t: Flicks| r.frames(t);
    let drop = tl.metadata["edl"]["drop_frame"].as_bool().unwrap_or(false);
    let size = tl.metadata["editbrain"]["props"]["editbrain.size"].as_array().map(|a| (a[0].as_i64().unwrap_or(1920), a.get(1).and_then(Value::as_i64).unwrap_or(1080)));
    let mut files: HashMap<String, usize> = HashMap::new();
    let mut ids = 0usize;
    // Each clip's clipitem id, by (track index, clip index), and links between them:
    // picture and sound of one clip at one place.
    let mut item_ids: HashMap<(usize, usize), usize> = HashMap::new();
    let mut groups: HashMap<(String, Flicks, Flicks), Vec<(usize, usize)>> = HashMap::new();
    for (ti, t) in tl.tracks.iter().enumerate() {
        for (ci, c) in t.clips.iter().enumerate() {
            ids += 1;
            item_ids.insert((ti, ci), ids);
            let who = c.media.path.clone().unwrap_or_else(|| c.media.name.clone());
            groups.entry((who, c.start, c.dur)).or_default().push((ti, ci));
        }
    }
    let mut out = String::from("<?xml version=\"1.0\" encoding=\"UTF-8\"?>\n<!DOCTYPE xmeml>\n<xmeml version=\"4\">\n");
    let _ = writeln!(out, "  <sequence id=\"sequence-1\">\n    <name>{}</name>\n    <duration>{}</duration>", esc(&tl.name), fr(tl.length()));
    out.push_str(&rate_xml(r, "    "));
    out.push_str(&tc_xml(fr(tl.start), r, drop, "    "));
    out.push_str("    <media>\n");
    for kind in [Kind::Video, Kind::Audio] {
        let media = if kind == Kind::Video { "video" } else { "audio" };
        let _ = writeln!(out, "      <{media}>");
        if kind == Kind::Video {
            out.push_str("        <format>\n          <samplecharacteristics>\n");
            out.push_str(&rate_xml(r, "            "));
            if let Some((w, h)) = size {
                let _ = writeln!(out, "            <width>{w}</width>\n            <height>{h}</height>");
            }
            out.push_str("          </samplecharacteristics>\n        </format>\n");
        }
        for (ti, t) in tl.tracks.iter().enumerate().filter(|(_, t)| t.kind == kind) {
            out.push_str("        <track>\n");
            let clips = &t.clips;
            for (ci, c) in clips.iter().enumerate() {
                let p = "          ";
                let prev = ci.checked_sub(1).map(|k| &clips[k]).filter(|pc| pc.start + pc.dur == c.start);
                let next = clips.get(ci + 1).filter(|n| c.start + c.dur == n.start);
                // The transition at its start, before it.
                if let Some(tr) = &c.transition {
                    let (b, a) = (fr(tr.before), fr(tr.after));
                    let alignment = match (prev.is_some(), b, a) {
                        (false, _, _) => "start-black",
                        (true, 0, _) => "start",
                        (true, _, 0) => "end",
                        (true, b, a) if b == a => "center",
                        _ => {
                            report.add("Transitions not centered, at or before their cut written centered on it", place(tl, &t.name, c.start));
                            "center"
                        }
                    };
                    let (s, e) = if prev.is_some() { (fr(c.start) - b, fr(c.start) + a) } else { (fr(c.start), fr(c.start) + b + a) };
                    let (effect, name) = transition_effect(&tr.kind, media);
                    if !matches!(tr.kind.as_str(), "dissolve" | "dip_black") {
                        report.add(format!("Wipes and dips written as {name}"), place(tl, &t.name, c.start));
                    }
                    let _ = writeln!(out, "{p}<transitionitem>\n{p}  <start>{s}</start>\n{p}  <end>{e}</end>\n{p}  <alignment>{alignment}</alignment>");
                    out.push_str(&rate_xml(r, &format!("{p}  ")));
                    let _ = writeln!(out, "{p}  <effect>{effect}</effect>\n{p}</transitionitem>");
                }
                let id = item_ids[&(ti, ci)];
                let file_start = c.media.available.map_or(0, |a| a.0);
                let mrate = c.media.rate;
                let mut in_ = mrate.frames(c.source_in - file_start);
                let mut out_ = in_ + mrate.frames(c.dur);
                let mut start = fr(c.start);
                let mut end = fr(c.start + c.dur);
                if let (Some(tr), Some(_)) = (&c.transition, prev) {
                    start = -1;
                    in_ -= mrate.frames(tr.before);
                }
                if let Some(n) = next {
                    if let Some(tr) = &n.transition {
                        end = -1;
                        out_ += mrate.frames(tr.after);
                    }
                }
                let _ = writeln!(out, "{p}<clipitem id=\"clipitem-{id}\">\n{p}  <name>{}</name>\n{p}  <enabled>{}</enabled>", esc(&c.name), if c.enabled { "TRUE" } else { "FALSE" });
                let _ = writeln!(out, "{p}  <duration>{}</duration>", c.media.available.map_or(out_.max(0), |a| mrate.frames(a.1)));
                out.push_str(&rate_xml(mrate, &format!("{p}  ")));
                let _ = writeln!(out, "{p}  <start>{start}</start>\n{p}  <end>{end}</end>\n{p}  <in>{in_}</in>\n{p}  <out>{out_}</out>");
                // The file: whole the first time, by id after.
                let who = c.media.path.clone().unwrap_or_else(|| format!("missing:{}", c.media.name));
                match files.get(&who) {
                    Some(fid) => {
                        let _ = writeln!(out, "{p}  <file id=\"file-{fid}\"/>");
                    }
                    None => {
                        let fid = files.len() + 1;
                        files.insert(who, fid);
                        let fname = c.media.path.as_deref().and_then(|x| std::path::Path::new(x).file_name()).map_or_else(|| c.media.name.clone(), |n| n.to_string_lossy().into_owned());
                        let _ = writeln!(out, "{p}  <file id=\"file-{fid}\">\n{p}    <name>{}</name>", esc(&fname));
                        match &c.media.path {
                            Some(path) => {
                                let url = file_url(path).replacen("file://", "file://localhost", 1);
                                let _ = writeln!(out, "{p}    <pathurl>{}</pathurl>", esc(&url));
                            }
                            None => report.add("Clips with no file written offline", format!("{} at {}", c.name, place(tl, &t.name, c.start))),
                        }
                        out.push_str(&rate_xml(mrate, &format!("{p}    ")));
                        if let Some((s, d)) = c.media.available {
                            let _ = writeln!(out, "{p}    <duration>{}</duration>", mrate.frames(d));
                            out.push_str(&tc_xml(mrate.frames(s), mrate, false, &format!("{p}    ")));
                        }
                        if let Some(reel) = &c.media.reel {
                            let _ = writeln!(out, "{p}    <reel><name>{}</name></reel>", esc(reel));
                        }
                        let _ = writeln!(out, "{p}    <media>\n{p}      <video/>\n{p}      <audio><channelcount>2</channelcount></audio>\n{p}    </media>\n{p}  </file>");
                    }
                }
                if kind == Kind::Audio {
                    let n = c.media.track.as_deref().map_or(1, track_number);
                    let _ = writeln!(out, "{p}  <sourcetrack>\n{p}    <mediatype>audio</mediatype>\n{p}    <trackindex>{n}</trackindex>\n{p}  </sourcetrack>");
                    let props = &c.metadata["editbrain"]["props"];
                    if let Some(g) = props["editbrain.gain"].as_f64() {
                        let _ = writeln!(out, "{p}  <filter><effect><name>Audio Levels</name><effectid>audiolevels</effectid><effectcategory>audiolevels</effectcategory><effecttype>audiolevels</effecttype><mediatype>audio</mediatype><parameter><parameterid>level</parameterid><name>Level</name><valuemin>0</valuemin><valuemax>3.98109</valuemax><value>{g}</value></parameter></effect></filter>");
                    }
                    if let Some(pan) = props["editbrain.pan"].as_f64() {
                        let _ = writeln!(out, "{p}  <filter><effect><name>Audio Pan</name><effectid>audiopan</effectid><effectcategory>audiopan</effectcategory><effecttype>audiopan</effecttype><mediatype>audio</mediatype><parameter><parameterid>pan</parameterid><name>Pan</name><valuemin>-1</valuemin><valuemax>1</valuemax><value>{pan}</value></parameter></effect></filter>");
                    }
                }
                if let Some(props) = c.metadata["editbrain"]["props"].as_object() {
                    if props.contains_key("editbrain.keys") {
                        report.add("Keyframes left out (an XML carries one level and pan for each clip)", format!("{} at {}", c.name, place(tl, &t.name, c.start)));
                    }
                    if props.keys().any(|k| matches!(k.as_str(), "editbrain.composite" | "editbrain.correction" | "editbrain.effects")) {
                        report.add("Picture settings, color and effects left out", format!("{} at {}", c.name, place(tl, &t.name, c.start)));
                    }
                }
                if c.speed.is_some_and(|s| (s - 1.0).abs() > 1e-9) {
                    report.add("Speed changes left out", format!("{} at {}", c.name, place(tl, &t.name, c.start)));
                }
                // Links: the other tracks' clipitems of this clip at this place.
                let who = c.media.path.clone().unwrap_or_else(|| c.media.name.clone());
                let group = &groups[&(who, c.start, c.dur)];
                if group.len() > 1 {
                    for (gti, gci) in group {
                        let gt = &tl.tracks[*gti];
                        let tracks_of_kind: Vec<usize> = tl.tracks.iter().enumerate().filter(|(_, x)| x.kind == gt.kind).map(|(i, _)| i).collect();
                        let index = tracks_of_kind.iter().position(|i| i == gti).unwrap_or(0) + 1;
                        let _ = writeln!(
                            out,
                            "{p}  <link><linkclipref>clipitem-{}</linkclipref><mediatype>{}</mediatype><trackindex>{index}</trackindex><clipindex>{}</clipindex></link>",
                            item_ids[&(*gti, *gci)],
                            if gt.kind == Kind::Video { "video" } else { "audio" },
                            gci + 1
                        );
                    }
                }
                let _ = writeln!(out, "{p}</clipitem>");
                if let Some(tr) = &c.transition_out {
                    if next.is_none() {
                        let (e, d) = (fr(c.start + c.dur), fr(tr.before + tr.after));
                        let (effect, _) = transition_effect(&tr.kind, media);
                        let _ = writeln!(out, "{p}<transitionitem>\n{p}  <start>{}</start>\n{p}  <end>{e}</end>\n{p}  <alignment>end-black</alignment>", e - d);
                        out.push_str(&rate_xml(r, &format!("{p}  ")));
                        let _ = writeln!(out, "{p}  <effect>{effect}</effect>\n{p}</transitionitem>");
                    }
                }
            }
            out.push_str("        </track>\n");
        }
        let _ = writeln!(out, "      </{media}>");
    }
    out.push_str("    </media>\n");
    for m in &tl.markers {
        let _ = writeln!(out, "    <marker>\n      <name>{}</name>\n      <comment>{}</comment>\n      <in>{}</in>\n      <out>-1</out>\n    </marker>", esc(&m.name), esc(&m.comment), fr(m.at));
    }
    out.push_str("  </sequence>\n</xmeml>\n");
    (out, report)
}

// Reading.

fn child<'a>(n: roxmltree::Node<'a, 'a>, name: &str) -> Option<roxmltree::Node<'a, 'a>> {
    n.children().find(|c| c.has_tag_name(name))
}

fn text<'a>(n: roxmltree::Node<'a, 'a>, name: &str) -> Option<&'a str> {
    child(n, name).and_then(|c| c.text()).map(str::trim)
}

fn int(n: roxmltree::Node, name: &str) -> Option<i64> {
    text(n, name).and_then(|t| t.parse::<f64>().ok()).map(|v| v.round() as i64)
}

fn read_rate(n: roxmltree::Node) -> Option<Rate> {
    let r = child(n, "rate")?;
    let tb = int(r, "timebase")?;
    let ntsc = text(r, "ntsc").is_some_and(|t| t.eq_ignore_ascii_case("TRUE"));
    Some(if ntsc && matches!(tb, 24 | 30 | 48 | 60 | 120) { Rate::new(tb * 1000, 1001) } else { Rate::new(tb.max(1), 1) })
}

struct FileInfo {
    name: String,
    path: Option<String>,
    reel: Option<String>,
    rate: Option<Rate>,
    start: i64, // frames of its rate, from midnight
    duration: Option<i64>,
}

struct Pending {
    start: i64,
    end: i64,
    alignment: String,
    kind: String,
}

/// FCP 7 XML as a timeline: its first sequence.
pub fn read(xml: &str) -> Result<(Timeline, Report)> {
    let doc = roxmltree::Document::parse_with_options(xml, roxmltree::ParsingOptions { allow_dtd: true, ..Default::default() }).context(tx!("not XML"))?;
    let root = doc.root_element();
    if !root.has_tag_name("xmeml") {
        bail!(tx!("not a Final Cut Pro XML file (no xmeml)"));
    }
    let mut report = Report::default();
    let seqs: Vec<_> = root.descendants().filter(|n| n.has_tag_name("sequence") && n.parent().is_some_and(|p| !p.has_tag_name("clipitem"))).collect();
    let seq = *seqs.first().ok_or_else(|| anyhow!(tx!("this XML holds no sequence")))?;
    if seqs.len() > 1 {
        report.add(format!("The file holds {} sequences: the first brought in", seqs.len()), "");
    }
    let rate = read_rate(seq).unwrap_or(Rate::new(24000, 1001));
    // Every file defined anywhere, by id.
    let mut files: HashMap<String, FileInfo> = HashMap::new();
    for f in root.descendants().filter(|n| n.has_tag_name("file") && n.children().any(|c| c.is_element())) {
        let Some(id) = f.attribute("id") else { continue };
        let frate = read_rate(f);
        let tc = child(f, "timecode");
        let start = tc
            .and_then(|tc| int(tc, "frame").or_else(|| text(tc, "string").and_then(|s| timecode::parse(s, read_rate(tc).or(frate).unwrap_or(rate)).ok().map(|x| x.0))))
            .unwrap_or(0);
        files.insert(id.to_string(), FileInfo {
            name: text(f, "name").unwrap_or_default().to_string(),
            path: text(f, "pathurl").map(url_path),
            reel: child(f, "reel").and_then(|r| text(r, "name")).map(String::from).or_else(|| tc.and_then(|tc| child(tc, "reel")).and_then(|r| text(r, "name")).map(String::from)),
            rate: frate,
            start,
            duration: int(f, "duration"),
        });
    }
    let tc_start = child(seq, "timecode").and_then(|tc| int(tc, "frame")).unwrap_or(0);
    let drop = child(seq, "timecode").and_then(|tc| text(tc, "displayformat")).is_some_and(|d| d == "DF");
    let mut tl = Timeline {
        name: text(seq, "name").unwrap_or("Imported XML").to_string(),
        rate,
        start: rate.flicks(tc_start),
        tracks: Vec::new(),
        markers: Vec::new(),
        metadata: json!({"edl": {"drop_frame": drop}}),
    };
    for m in seq.children().filter(|c| c.has_tag_name("marker")) {
        tl.markers.push(Marker {
            at: rate.flicks(int(m, "in").unwrap_or(0)),
            dur: 0,
            name: text(m, "name").unwrap_or_default().into(),
            colour: "RED".into(),
            comment: text(m, "comment").unwrap_or_default().into(),
            metadata: json!({}),
        });
    }
    let media = child(seq, "media").ok_or_else(|| anyhow!(tx!("the sequence has no media")))?;
    for (kind, tag) in [(Kind::Video, "video"), (Kind::Audio, "audio")] {
        let Some(m) = child(media, tag) else { continue };
        for (n, t) in m.children().filter(|c| c.has_tag_name("track")).enumerate() {
            let name = format!("{}{}", if kind == Kind::Video { "V" } else { "A" }, n + 1);
            let track = read_track(t, &name, kind, &files, &tl, &mut report)?;
            tl.tracks.push(track);
        }
    }
    Ok((tl, report))
}

fn read_track(t: roxmltree::Node, name: &str, kind: Kind, files: &HashMap<String, FileInfo>, tl: &Timeline, report: &mut Report) -> Result<Track> {
    let rate = tl.rate;
    let mut clips: Vec<Clip> = Vec::new();
    let mut pending: Option<Pending> = None;
    for it in t.children().filter(|c| c.is_element()) {
        match it.tag_name().name() {
            "transitionitem" => {
                let effect = child(it, "effect");
                let id = effect.and_then(|e| text(e, "effectid")).unwrap_or_default().to_string();
                let ename = effect.and_then(|e| text(e, "name")).unwrap_or_default().to_string();
                let kind = if id.contains("Dip") || ename.contains("Dip") {
                    "dip_black"
                } else {
                    if !(id.contains("Dissolve") || id.contains("CrossFade") || ename.contains("Dissolve") || ename.contains("Cross Fade") || id.is_empty()) {
                        report.add(format!("Transitions other than dissolves ({ename}) brought in as dissolves"), place(tl, name, rate.flicks(int(it, "start").unwrap_or(0))));
                    }
                    "dissolve"
                };
                let p = Pending { start: int(it, "start").unwrap_or(0), end: int(it, "end").unwrap_or(0), alignment: text(it, "alignment").unwrap_or("center").to_string(), kind: kind.into() };
                if p.alignment == "end-black" {
                    if let Some(last) = clips.last_mut() {
                        last.transition_out = Some(Transition { kind: p.kind, before: rate.flicks(p.end - p.start), after: 0 });
                    }
                } else {
                    pending = Some(p);
                }
            }
            "clipitem" => {
                let cname = text(it, "name").unwrap_or_default().to_string();
                if child(it, "sequence").is_some() {
                    report.add("Nested sequences left out: a gap where each was", format!("{cname} in {name}"));
                    continue;
                }
                let file = child(it, "file").and_then(|f| f.attribute("id")).and_then(|id| files.get(id));
                let mrate = read_rate(it).or(file.and_then(|f| f.rate)).unwrap_or(rate);
                let (mut start, mut end) = (int(it, "start").unwrap_or(0), int(it, "end").unwrap_or(0));
                let mut in_ = int(it, "in").unwrap_or(0);
                let mut transition = None;
                if let Some(p) = pending.take() {
                    let cut = match p.alignment.as_str() {
                        "start" | "start-black" => p.start,
                        "end" => p.end,
                        _ => p.start + (p.end - p.start) / 2,
                    };
                    if start < 0 {
                        // Its in is where the transition starts: at the cut, that much on.
                        in_ += cut - p.start;
                        start = cut;
                    }
                    let (before, after) = if p.alignment == "start-black" { (0, p.end - p.start) } else { (cut - p.start, p.end - cut) };
                    transition = Some(Transition { kind: p.kind, before: rate.flicks(before), after: rate.flicks(after) });
                    if p.alignment == "start-black" && clips.last().is_some_and(|c| c.start + c.dur == rate.flicks(start)) {
                        transition = transition.map(|t| Transition { before: 0, ..t });
                    }
                }
                if start < 0 {
                    report.add("Clips whose start the file didn't say left out", format!("{cname} in {name}"));
                    continue;
                }
                if end < 0 {
                    // Into a transition after it: it ends at that transition's cut; found
                    // when the transition comes. Until then, as long as its in to out.
                    end = start + (int(it, "out").unwrap_or(in_) - in_);
                }
                let fi = file.map_or_else(|| (cname.clone(), None, None, 0, None), |f| (if f.name.is_empty() { cname.clone() } else { f.name.clone() }, f.path.clone(), f.reel.clone(), f.start, f.duration));
                let n = child(it, "sourcetrack").and_then(|s| int(s, "trackindex")).unwrap_or(1).max(1);
                let mut props = serde_json::Map::new();
                for e in it.descendants().filter(|d| d.has_tag_name("effect") && d.parent().is_some_and(|p| p.has_tag_name("filter"))) {
                    let eid = text(e, "effectid").unwrap_or_default();
                    let value = e.children().filter(|c| c.has_tag_name("parameter")).find_map(|p| text(p, "value").and_then(|v| v.parse::<f64>().ok()));
                    let keyed = e.descendants().any(|d| d.has_tag_name("keyframe"));
                    match (eid, value) {
                        ("audiolevels", Some(v)) => drop(props.insert("editbrain.gain".into(), json!(v))),
                        ("audiopan", Some(v)) => drop(props.insert("editbrain.pan".into(), json!(v))),
                        _ => report.add(format!("Filters left out ({})", text(e, "name").unwrap_or(eid)), format!("{cname} in {name}")),
                    }
                    if keyed {
                        report.add("Keyframed filters brought in at one value", format!("{cname} in {name}"));
                    }
                }
                let media = Media {
                    name: fi.0,
                    path: fi.1,
                    reel: fi.2,
                    track: Some(format!("{}{}", if kind == Kind::Video { "V" } else { "A" }, if kind == Kind::Video { 1 } else { n })),
                    rate: mrate,
                    available: fi.4.map(|d| (mrate.flicks(fi.3), mrate.flicks(d))),
                    metadata: json!({}),
                };
                // A clip before this one that ran into its transition ends at its cut.
                if let Some(prev) = clips.last_mut() {
                    if prev.start + prev.dur > rate.flicks(start) {
                        prev.dur = rate.flicks(start) - prev.start;
                    }
                }
                clips.push(Clip {
                    name: cname,
                    start: rate.flicks(start),
                    dur: rate.flicks(end - start),
                    source_in: mrate.flicks(fi.3 + in_),
                    media,
                    transition,
                    transition_out: None,
                    markers: vec![],
                    enabled: text(it, "enabled").is_none_or(|e| !e.eq_ignore_ascii_case("FALSE")),
                    speed: None,
                    metadata: if props.is_empty() { json!({}) } else { json!({"editbrain": {"props": props}}) },
                });
            }
            "generatoritem" => report.add("Generated items (color mattes, bars, titles) left out", format!("{} in {name}", text(it, "name").unwrap_or_default())),
            "enabled" | "locked" | "outputchannelindex" => {}
            other => {
                if !matches!(other, "name" | "rate" | "duration") {
                    report.add(format!("Track items editbrain doesn't know ({other}) left out"), name.to_string());
                }
            }
        }
    }
    clips.retain(|c| c.dur > 0);
    Ok(Track { name: name.into(), kind, clips, metadata: json!({}) })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn round_trips() {
        let tl = crate::otio::tests_sample();
        let (xml, report) = write(&tl);
        let (back, r2) = read(&xml).unwrap();
        assert_eq!(back.rate, tl.rate);
        assert_eq!(back.start, tl.start);
        assert_eq!(back.markers.len(), 1);
        for (a, b) in back.tracks.iter().zip(&tl.tracks) {
            assert_eq!(a.clips.len(), b.clips.len(), "{xml}");
            for (x, y) in a.clips.iter().zip(&b.clips) {
                assert_eq!((x.start, x.dur, x.source_in), (y.start, y.dur, y.source_in), "{}\n{xml}", y.name);
                assert_eq!(x.transition, y.transition, "{}", y.name);
                assert_eq!(x.transition_out, y.transition_out, "{}", y.name);
                assert_eq!(x.media.path, y.media.path);
            }
        }
        assert_eq!(back.tracks[1].clips[0].metadata["editbrain"]["props"]["editbrain.gain"], 0.5);
        assert!(xml.contains("<pathurl>file://localhost/media/B%202%23.mov</pathurl>"));
        assert!(xml.contains("<alignment>center</alignment>") && xml.contains("<start>-1</start>") && xml.contains("<end>-1</end>"), "{xml}");
        assert!(report.notes.is_empty() || report.notes.iter().all(|n| !n.what.contains("Transitions not centered")), "{report:?}");
        let _ = r2;
    }

    /// What OpenTimelineIO's FCP 7 XML adapter writes (its fcp_xml, 2026), read.
    #[test]
    fn reads_otio_xml() {
        let xml = r#"<?xml version="1.0" ?>
<xmeml version="4"><project><name>cut</name><children><sequence id="sequence-1"><name>cut</name><duration>2400</duration>
<rate><timebase>24</timebase><ntsc>TRUE</ntsc></rate><media><video><format/><track>
<clipitem frameBlend="FALSE" id="clipitem-1"><file id="file-1"><pathurl>file:///m/cam.mov</pathurl><name>cam</name><rate><timebase>24</timebase><ntsc>TRUE</ntsc></rate>
<duration>2878</duration><timecode><rate><timebase>24</timebase><ntsc>TRUE</ntsc></rate><string>01:00:01:00</string><frame>86424</frame><displayformat>NDF</displayformat></timecode>
<media><video/><audio/></media></file><name>cam</name><rate><timebase>24</timebase><ntsc>TRUE</ntsc></rate><duration>1200</duration><start>0</start><end>-1</end><in>100</in><out>1306</out></clipitem>
<transitionitem><start>1194</start><end>1206</end><alignment>center</alignment><rate><timebase>24</timebase><ntsc>TRUE</ntsc></rate><effect><name>dissolve</name><effectid>Cross Dissolve</effectid><effecttype>transition</effecttype><mediatype>video</mediatype></effect></transitionitem>
<clipitem frameBlend="FALSE" id="clipitem-2"><file id="file-1"/><name>cam</name><rate><timebase>24</timebase><ntsc>TRUE</ntsc></rate><duration>600</duration><start>-1</start><end>1800</end><in>394</in><out>1000</out></clipitem>
<clipitem frameBlend="FALSE" id="clipitem-3"><file id="file-1"/><name>cam</name><rate><timebase>24</timebase><ntsc>TRUE</ntsc></rate><duration>600</duration><start>1800</start><end>2400</end><in>1900</in><out>2500</out></clipitem>
</track></video><audio><track><clipitem frameBlend="FALSE" id="clipitem-4"><file id="file-1"/><name>cam</name><rate><timebase>24</timebase><ntsc>TRUE</ntsc></rate><duration>1200</duration><start>0</start><end>1200</end><in>100</in><out>1300</out></clipitem></track></audio></media>
<marker><name>look</name><in>300</in><out>300</out></marker><timecode><string>01:00:00:00</string><frame>86400</frame><displayformat>NDF</displayformat></timecode></sequence></children></project></xmeml>"#;
        let (tl, report) = read(xml).unwrap();
        let r = Rate::new(24000, 1001);
        assert_eq!(tl.start, r.flicks(86400));
        let v = &tl.tracks[0].clips;
        let f = |n: i64| r.flicks(n);
        assert_eq!(v.iter().map(|c| (c.start, c.dur, c.source_in)).collect::<Vec<_>>(), vec![(0, f(1200), f(86524)), (f(1200), f(600), f(86824)), (f(1800), f(600), f(88324))]);
        assert_eq!(v[1].transition, Some(Transition { kind: "dissolve".into(), before: f(6), after: f(6) }));
        assert_eq!(v[0].media.path.as_deref(), Some("/m/cam.mov"));
        assert_eq!(tl.tracks[1].clips.len(), 1);
        assert_eq!(tl.markers[0].name, "look");
        assert!(report.is_empty(), "{report:?}");
    }
}
