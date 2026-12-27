//! Edit interchange in the engine (ExportInterchange, ImportInterchange): a sequence as
//! the interchange crate's Timeline, written as OTIO or EDLs; and a Timeline read from a
//! file made into a new sequence of this project's clips, one undo step. Formats: OTIO,
//! CMX 3600 EDL, Final Cut Pro 7 XML and AAF.
//!
//! Export: each item's clip gives its file (the library's copy that plays; the original
//! it was ingested from kept in editbrain's notes), its tape or reel, its start
//! timecode (source times are written from midnight, as other systems count them) and
//! its name. Everything else an item holds (levels, pan, keyframes, transforms, color)
//! goes under metadata.editbrain in OTIO, for editbrain to read back whole; an EDL has
//! no room for it, and the report says what was left.
//!
//! Import: each clip in the file is found among the project's clips: by editbrain's own
//! note of the clip (a file editbrain wrote), else by its file's whole path, else its
//! file name, else the clip's name, else its reel. Picture and sound of one clip at the
//! same place are cut in together (linked). A clip found nowhere is left out with a red
//! marker where it was, named for it; the report lists them, with their files, to be
//! ingested and the import run again.
//!
//! AAF carries sound as media: the engine gives the writer each sound clip's samples as
//! it plays them (its file, channel and place, through multicam angles and slips), and
//! its level and pan as it hears them, its clip's and track's gain and keyframes mixed
//! in (`sound_mix`).
//!
//! A child module of the controller, so it reaches its insides.

use text::tx;
use std::collections::{BTreeSet, HashMap};
use std::path::{Path, PathBuf};
use std::sync::Arc;

use audio::source::AudioFile;
use timeline::time::FLICKS_PER_SAMPLE;

use anyhow::{Context, Result, anyhow, bail, ensure};
use api::v1::{self, command};
use interchange::{Clip, Kind, Marker, Media, Rate, Report, Timeline, Track, Transition};
use serde_json::{Value, json};

use super::Controller;

/// Item properties that name other objects of this project by id: not carried.
const LOCAL_PROPS: [&str; 5] = ["editbrain.link", "editbrain.origin", "editbrain.transition", "editbrain.transition_out", "editbrain.out_of_sync"];
/// Item properties other systems cannot read from OTIO (kept for editbrain).
const OWN_PROPS: [(&str, &str); 6] = [
    ("editbrain.gain", "levels"),
    ("editbrain.pan", "pan"),
    ("editbrain.keys", "keyframes"),
    ("editbrain.composite", "picture settings (transform, crop, opacity)"),
    ("editbrain.correction", "color correction"),
    ("editbrain.effects", "effects"),
];
pub const OFF: &str = "editbrain.off";

/// Marker colors: editbrain's, OTIO's.
const COLOURS: [(&str, &str); 9] = [
    ("red", "RED"),
    ("green", "GREEN"),
    ("blue", "BLUE"),
    ("cyan", "CYAN"),
    ("magenta", "MAGENTA"),
    ("yellow", "YELLOW"),
    ("white", "WHITE"),
    ("black", "BLACK"),
    ("gold", "ORANGE"),
];

fn otio_colour(c: &str) -> String {
    COLOURS.iter().find(|(e, _)| *e == c).map_or("RED", |(_, o)| o).to_string()
}

fn our_colour(c: &str) -> String {
    let c = c.to_ascii_uppercase();
    match c.as_str() {
        "PINK" => "magenta".into(),
        "PURPLE" => "blue".into(),
        "ORANGE" => "yellow".into(),
        _ => COLOURS.iter().find(|(_, o)| *o == c).map_or("red", |(e, _)| e).to_string(),
    }
}

fn text_prop(props: &timeline::value::Props, key: &str) -> Option<String> {
    match props.get(key) {
        Some(timeline::Value::Text(t)) => Some(t.clone()),
        _ => None,
    }
}

/// A reel name for a file-based clip with none of its own: its name, as an EDL takes it.
fn reel_from(name: &str) -> String {
    interchange::edl::reel_of(name)
}

/// What export knows of a clip.
#[derive(Clone)]
struct ClipFacts {
    name: String,
    /// Each of its tracks: (name, media key, file, original file).
    tracks: Vec<(String, String, Option<PathBuf>, Option<PathBuf>)>,
    start: i64,
    length: i64,
    rate: Rate,
    reel: Option<String>,
    generated: bool,
    /// Made by dialogue synthesis (its `synth.recipe`): said in the exported lists.
    synth: Option<serde_json::Value>,
}

/// What other systems are told of a clip made by dialogue synthesis (its `synth.recipe`):
/// plain metadata beside editbrain's own, and a marker over it they show.
fn synthetic_speech(recipe: &serde_json::Value) -> (serde_json::Value, String) {
    let voice = recipe["voice"]["name"].as_str().unwrap_or("").to_string();
    let said = match &recipe["generated_text"] {
        serde_json::Value::String(t) => t.clone(),
        _ => recipe["text"].as_array().map(|a| a.iter().filter_map(|x| x.as_str()).collect::<Vec<_>>().join(" ")).unwrap_or_default(),
    };
    let meta = json!({
        "synthetic": true, "tool": recipe["tool"], "engine": recipe["engine"], "model": recipe["model"], "mode": recipe["mode"],
        "voice": voice, "said": said, "original_text": recipe["original_text"], "replaced_words": recipe["replaced_words"],
        "created": recipe["created"], "watermark": recipe["watermark"],
    });
    let mut comment = format!("made by {}", recipe["engine"].as_str().unwrap_or("dialogue synthesis"));
    if !voice.is_empty() {
        comment.push_str(&format!(" in the voice {voice}"));
    }
    if !said.is_empty() {
        comment.push_str(&format!(": \"{}\"", said.chars().take(120).collect::<String>()));
    }
    (meta, comment)
}

impl Controller {
    /// A media key's file on this machine and the original it was ingested from.
    fn interchange_file(&self, catalogs: &mut HashMap<PathBuf, ingest::catalog::Catalog>, key: &str) -> Option<(PathBuf, PathBuf)> {
        let (dir, id) = crate::playback::locate_key(key).ok()?;
        if !catalogs.contains_key(&dir) {
            catalogs.insert(dir.clone(), ingest::catalog::Catalog::open(&dir).ok()?);
        }
        let f = catalogs[&dir].file(id).ok()?;
        Some((f.path, f.source))
    }

    fn clip_facts(&mut self, ids: &[u64]) -> Result<HashMap<u64, ClipFacts>> {
        let p = self.editing.model()?.clone();
        let infos = self.clips_info(ids)?;
        let mut catalogs = HashMap::new();
        let mut out = HashMap::new();
        for info in infos {
            let Some(id) = info["id"].as_u64() else { continue };
            if info.get("error").is_some() {
                continue;
            }
            let Ok(obj) = p.object(id) else { continue };
            let name = text_prop(&obj.props, "editbrain.name").unwrap_or_else(|| format!("clip {id}"));
            let mut tracks = Vec::new();
            let mut generated = false;
            for t in p.clip_tracks(id).unwrap_or_default() {
                if timeline::clip::is_generated_media(&t.media) {
                    generated = true;
                    tracks.push((t.name.clone(), t.media.clone(), None, None));
                    continue;
                }
                let f = self.interchange_file(&mut catalogs, &t.media);
                tracks.push((t.name.clone(), t.media.clone(), f.as_ref().map(|f| f.0.clone()), f.map(|f| f.1)));
            }
            let rate = info["rate"].as_array().map_or(Rate::new(24000, 1001), |r| Rate::new(r[0].as_i64().unwrap_or(24000), r[1].as_i64().unwrap_or(1001).max(1)));
            out.insert(id, ClipFacts {
                name,
                tracks,
                start: info["start"].as_i64().unwrap_or(0),
                length: info["length"].as_i64().unwrap_or(0),
                rate,
                reel: info["reel"].as_str().filter(|r| !r.is_empty()).map(String::from),
                generated: generated || info["title"].as_bool().unwrap_or(false),
                synth: obj.props.get("synth.recipe").and_then(|v| serde_json::to_value(v).ok()),
            });
        }
        Ok(out)
    }

    /// A sequence as a Timeline, and what it could not say.
    fn sequence_timeline(&mut self, seq_id: u64, start_tc: &str, drop: bool) -> Result<(Timeline, Report)> {
        self.editing.load_all()?;
        let p = self.editing.model()?.clone();
        let seq = p.sequence(seq_id)?.clone();
        let rate = Rate::new(seq.rate.0, seq.rate.1);
        let mut report = Report::default();
        let clip_ids: Vec<u64> = seq
            .tracks
            .iter()
            .flat_map(|t| &t.items)
            .filter_map(|i| match &i.source {
                // A multicam's piece goes as its angle's clip (flattened).
                timeline::Source::Clip { clip, .. } if p.is_multicam(*clip) => p.item_angle_clip(i).ok().flatten().map(|(c, _, _)| c),
                timeline::Source::Clip { clip, .. } => Some(*clip),
                _ => None,
            })
            .collect::<std::collections::BTreeSet<_>>()
            .into_iter()
            .collect();
        let facts = self.clip_facts(&clip_ids)?;
        let start_frames = if start_tc.trim().is_empty() { 0 } else { interchange::timecode::parse(start_tc, rate).with_context(|| tx!("the record start {start_tc:?}"))?.0 };
        let mut tl = Timeline {
            name: seq.name.clone(),
            rate,
            start: rate.flicks(start_frames),
            tracks: Vec::new(),
            markers: Vec::new(),
            metadata: json!({"editbrain": {"sequence": seq_id, "props": serde_json::to_value(&seq.props)?}}),
        };
        let mut tracks: Vec<&timeline::Track> = seq.tracks.iter().collect();
        tracks.sort_by_key(|t| (t.kind == timeline::TrackKind::Audio, t.number));
        let frame = rate.frame();
        let mut own: std::collections::BTreeSet<&str> = Default::default();
        // Caption tracks go out as caption files (ExportCaptions), not in an edit list.
        for t in tracks.into_iter().filter(|t| t.kind != timeline::TrackKind::Caption) {
            let label = t.label();
            let kind = if t.kind == timeline::TrackKind::Video { Kind::Video } else { Kind::Audio };
            let mut clips = Vec::new();
            for it in &t.items {
                let at = interchange::place(&tl, &label, it.start);
                let props = serde_json::to_value(&it.props)?;
                for (k, what) in OWN_PROPS {
                    if it.props.contains_key(k) {
                        own.insert(what);
                    }
                }
                let (name, media, source_in, extra) = match &it.source {
                    timeline::Source::Clip { clip: mc, track } if p.is_multicam(*mc) => {
                        // Flattened: the clip its angle plays, at that clip's own time; the
                        // group and its time kept in editbrain's notes for the way back.
                        let Ok(Some((clip, offset, angle))) = p.item_angle_clip(it) else {
                            report.add("Multicam pieces with no angle there written offline", at);
                            continue;
                        };
                        let Some(f) = facts.get(&clip) else {
                            report.add("Clips that couldn't be read written offline", at);
                            continue;
                        };
                        report.add("Multicam pieces sent as the clips of their angles (editbrain reads the groups back from its own files)", format!("{angle} at {at}"));
                        let tr = f.tracks.iter().find(|x| &x.0 == track);
                        let path = tr.and_then(|x| x.2.as_ref()).map(|p| p.to_string_lossy().into_owned());
                        let original = tr.and_then(|x| x.3.as_ref()).map(|p| p.to_string_lossy().into_owned());
                        let media = Media {
                            name: f.name.clone(),
                            path,
                            reel: Some(f.reel.clone().unwrap_or_else(|| reel_from(&f.name))),
                            track: Some(track.clone()),
                            rate: f.rate,
                            available: Some((f.start, f.length)),
                            metadata: json!({"editbrain": {"clip": clip, "media": tr.map(|x| x.1.clone()), "original": original}}),
                        };
                        (f.name.clone(), media, f.start + it.source_in + offset, json!({"clip": clip, "track": track, "multicam": mc, "group_in": it.source_in, "angle": angle}))
                    }
                    timeline::Source::Clip { clip, track } => {
                        let Some(f) = facts.get(clip) else {
                            report.add("Clips that couldn't be read written offline", at);
                            continue;
                        };
                        let tr = f.tracks.iter().find(|x| &x.0 == track);
                        if f.generated {
                            report.add("Titles and generated clips written offline (render them to media first to send them)", format!("{} at {at}", f.name));
                        }
                        let path = tr.and_then(|x| x.2.as_ref()).map(|p| p.to_string_lossy().into_owned());
                        let original = tr.and_then(|x| x.3.as_ref()).map(|p| p.to_string_lossy().into_owned());
                        let media = Media {
                            name: f.name.clone(),
                            path: if f.generated { None } else { path },
                            reel: Some(f.reel.clone().unwrap_or_else(|| reel_from(&f.name))),
                            track: Some(track.clone()),
                            rate: f.rate,
                            available: Some((f.start, f.length)),
                            metadata: json!({"editbrain": {"clip": clip, "media": tr.map(|x| x.1.clone()), "original": original}}),
                        };
                        (f.name.clone(), media, f.start + it.source_in, json!({"clip": clip, "track": track}))
                    }
                    // Captions go out as caption files (ExportCaptions), not in an edit list.
                    timeline::Source::Caption { .. } => continue,
                    timeline::Source::Media { media, channel } => {
                        let mut catalogs = HashMap::new();
                        let file = self.interchange_file(&mut catalogs, media);
                        let start = self.media.start(media).unwrap_or(0);
                        let name = file.as_ref().and_then(|f| f.0.file_stem()).map_or_else(|| media.clone(), |s| s.to_string_lossy().into_owned());
                        let m = Media {
                            name: name.clone(),
                            path: file.as_ref().map(|f| f.0.to_string_lossy().into_owned()),
                            reel: Some(reel_from(&name)),
                            track: None,
                            rate,
                            available: None,
                            metadata: json!({"editbrain": {"media": media, "channel": channel}}),
                        };
                        (name, m, start + it.source_in, json!({"media": media, "channel": channel}))
                    }
                    timeline::Source::Sequence { sequence } => {
                        let name = p.sequence(*sequence).map(|s| s.name.clone()).unwrap_or_else(|_| "sequence".into());
                        report.add("Nested sequences written offline (other systems can't open them: render the nest to media first)", format!("{name} at {at}"));
                        let m = Media { name: name.clone(), path: None, reel: Some(reel_from(&name)), track: None, rate, available: None, metadata: json!({"editbrain": {"sequence": sequence}}) };
                        (name, m, it.source_in, json!({"sequence": sequence}))
                    }
                };
                let transition = it.props.get(timeline::transition::TRANSITION).and_then(timeline::transition::Spec::from_value).map(|s| {
                    let (b, a) = s.align.split(s.frames);
                    Transition { kind: s.kind.name().into(), before: b * frame, after: a * frame }
                });
                let transition_out = it.props.get(timeline::transition::TRANSITION_OUT).and_then(timeline::transition::Spec::from_value).map(|s| {
                    let (b, a) = s.align.split(s.frames);
                    Transition { kind: s.kind.name().into(), before: b * frame, after: a * frame }
                });
                let mut kept = props.as_object().cloned().unwrap_or_default();
                for k in LOCAL_PROPS {
                    kept.remove(k);
                }
                // Synthetic speech said so, for whoever opens the list next (spec §7).
                let synth = match &it.source {
                    timeline::Source::Clip { clip, .. } => facts.get(clip).and_then(|f| f.synth.as_ref()).map(synthetic_speech),
                    _ => None,
                };
                let mut markers = vec![];
                let mut metadata = json!({"editbrain": {"props": kept, "source": extra, "item": it.id, "slip": it.slip}});
                if let Some((meta, comment)) = synth {
                    report.add("Synthetic speech, marked on each clip (a marker over it, and synthetic_speech in its metadata)", format!("{name} at {at}"));
                    markers.push(Marker { at: 0, dur: it.dur, name: "SYNTHETIC SPEECH".into(), colour: "ORANGE".into(), comment, metadata: json!({}) });
                    metadata["synthetic_speech"] = meta;
                }
                // Its speed change (docs/speed-spec.md) as the formats carry it: a number of
                // times its own speed, negative backwards, 0 a freeze; a ramp (variable speed)
                // as its average, said.
                let speed = it.speed().map(|s| match s.ramp {
                    Some(_) => {
                        let (lo, hi) = it.source_span(1);
                        report.add("Variable speed written as its average speed (editbrain keeps the ramp in its own files)", format!("{name} at {at}"));
                        (hi - lo) as f64 / it.dur.max(1) as f64
                    }
                    None => s.num as f64 / s.den as f64,
                });
                clips.push(Clip {
                    name,
                    start: it.start,
                    dur: it.dur,
                    source_in,
                    media,
                    transition,
                    transition_out,
                    markers,
                    enabled: !matches!(it.props.get(OFF), Some(timeline::Value::Bool(true))),
                    speed,
                    metadata,
                });
            }
            tl.tracks.push(Track { name: label, kind, clips, metadata: json!({"editbrain": {"name": t.name, "number": t.number, "props": serde_json::to_value(&t.props)?}}) });
        }
        for m in p.sequence_markers(seq_id)?.into_iter().filter(|m| m.kind == "sequence") {
            tl.markers.push(Marker { at: m.at, dur: 0, name: m.name.clone(), colour: otio_colour(&m.colour), comment: m.note.clone(), metadata: json!({}) });
        }
        if !own.is_empty() {
            report.add(
                "Kept in editbrain's own notes in the file, which other systems ignore",
                own.into_iter().collect::<Vec<_>>().join(", "),
            );
        }
        let _ = drop;
        Ok((tl, report))
    }

    /// ExportInterchange: the files written and the report.
    pub(super) fn export_interchange(&mut self, x: &v1::ExportInterchange) -> Result<Value> {
        let path = PathBuf::from(&x.path);
        ensure!(path.is_absolute(), tx!("export to a whole path, not {path:?}", path = x.path));
        let dir = path.parent().ok_or_else(|| anyhow!(tx!("{path:?} has no folder", path = x.path)))?;
        ensure!(dir.is_dir(), tx!("the folder {dir:?} is not there", dir = dir.display()));
        let start = if x.start_timecode.is_empty() { "01:00:00:00" } else { x.start_timecode.as_str() };
        let (mut tl, mut report) = self.sequence_timeline(x.sequence, start, x.drop_frame)?;
        if !x.tracks.is_empty() {
            let before = tl.tracks.len();
            tl.tracks.retain(|t| x.tracks.contains(&t.name));
            ensure!(!tl.tracks.is_empty(), tx!("none of the tracks asked for ({tracks}) is in the sequence", tracks = x.tracks.join(", ")));
            let _ = before;
        }
        let format = if x.format.is_empty() { path.extension().and_then(|e| e.to_str()).unwrap_or("").to_ascii_lowercase() } else { x.format.to_ascii_lowercase() };
        let mut files = Vec::new();
        match format.as_str() {
            "otio" => {
                let (doc, r) = interchange::otio::write(&tl);
                report.extend(r);
                write_file(&path, &serde_json::to_string_pretty(&doc)?)?;
                files.push(path.clone());
            }
            "edl" => {
                // Levels and the rest have nowhere to go in a list.
                report.notes.retain(|n| !n.what.starts_with("Kept in editbrain's own notes"));
                let video: Vec<usize> = tl.tracks.iter().enumerate().filter(|(_, t)| t.kind == Kind::Video && !t.clips.is_empty()).map(|(i, _)| i).collect();
                let audio: Vec<usize> = tl.tracks.iter().enumerate().filter(|(_, t)| t.kind == Kind::Audio && !t.clips.is_empty()).map(|(i, _)| i).collect();
                let has_own = tl.tracks.iter().flat_map(|t| &t.clips).any(|c| c.metadata["editbrain"]["props"].as_object().is_some_and(|p| OWN_PROPS.iter().any(|(k, _)| p.contains_key(*k))));
                if has_own {
                    report.add("Levels, pan, keyframes, picture settings and color left out (a list can't carry them; send OTIO or AAF for those)", "");
                }
                let lists: Vec<(Option<usize>, Vec<usize>)> = if video.is_empty() {
                    vec![(None, audio.clone())]
                } else {
                    video.iter().enumerate().map(|(k, &v)| (Some(v), if k == 0 { audio.clone() } else { vec![] })).collect()
                };
                let many = lists.len() > 1;
                for (v, a) in lists {
                    let file = match (many, v) {
                        (true, Some(v)) => {
                            let stem = path.file_stem().map(|s| s.to_string_lossy().into_owned()).unwrap_or_else(|| "cut".into());
                            let stem = ingest::names::file_stem(&format!("{stem} {}", tl.tracks[v].name), "cut");
                            dir.join(format!("{stem}.edl"))
                        }
                        _ => path.clone(),
                    };
                    let (text, r) = interchange::edl::write(&tl, &interchange::edl::Options { video: v, audio: a, drop: x.drop_frame });
                    report.extend(r);
                    write_file(&file, &text)?;
                    files.push(file);
                }
                if many {
                    report.add("One list for each picture track (a list carries one), the sound with V1's", "");
                }
            }
            "ale" => {
                // A log of the cut's clips: nothing of the cut itself is in it.
                report.notes.clear();
                let (ale, r) = interchange::ale::from_timeline(&tl, x.drop_frame);
                ensure!(!ale.rows.is_empty(), tx!("the sequence uses no media to log"));
                report.extend(r);
                report.add("An ALE is a log of the clips the cut uses, not the cut: send an EDL, XML or AAF for that", "");
                write_file(&path, &interchange::ale::write(&ale))?;
                files.push(path.clone());
            }
            "xml" => {
                report.notes.retain(|n| !n.what.starts_with("Kept in editbrain's own notes"));
                let (text, r) = interchange::fcp7::write(&tl);
                report.extend(r);
                write_file(&path, &text)?;
                files.push(path.clone());
            }
            "aaf" => {
                report.notes.retain(|n| !n.what.starts_with("Kept in editbrain's own notes"));
                let sound = match x.sound.as_str() {
                    "" | "embed" => interchange::aaf::SoundMedia::Embed,
                    "beside" => {
                        let stem = path.file_stem().map(|s| s.to_string_lossy().into_owned()).unwrap_or_else(|| "cut".into());
                        interchange::aaf::SoundMedia::Beside(dir.join(ingest::names::file_stem(&format!("{stem} sound"), "sound")))
                    }
                    "link" => interchange::aaf::SoundMedia::Link,
                    s => bail!(tx!("an AAF's sound is embed, beside or link, not {s:?}")),
                };
                ensure!(x.handles >= 0.0 && x.handles <= 600.0, tx!("handles of {handles} seconds: give 0 to 600", handles = x.handles));
                let handles = if x.handles == 0.0 { 2.0 } else { x.handles };
                tl.metadata["drop_frame"] = json!(x.drop_frame);
                let mut sounds = self.sound_pieces(x.sequence, &mut tl)?;
                let has_own = tl.tracks.iter().flat_map(|t| &t.clips).any(|c| c.metadata["editbrain"]["props"].as_object().is_some_and(|p| ["editbrain.composite", "editbrain.correction", "editbrain.effects"].iter().any(|k| p.contains_key(*k))));
                if has_own {
                    report.add("Picture settings, color and effects kept in editbrain's own notes in the file, which other systems ignore", "");
                }
                let stem_rule = |s: &str| ingest::names::file_stem(s, "sound");
                let opts = interchange::aaf::Options { sound, handles: (handles * interchange::FLICKS as f64).round() as i64, file_stem: &stem_rule };
                let (r, wavs) = interchange::aaf::write(&tl, &path, &opts, Some(&mut sounds))?;
                report.extend(r);
                files.push(path.clone());
                files.extend(wavs);
            }
            "fcpxml" => {
                report.notes.retain(|n| !n.what.starts_with("Kept in editbrain's own notes"));
                let has_own = tl.tracks.iter().flat_map(|t| &t.clips).any(|c| c.metadata["editbrain"]["props"].as_object().is_some_and(|p| OWN_PROPS.iter().any(|(k, _)| p.contains_key(*k))));
                if has_own {
                    report.add("Levels, pan, keyframes, picture settings and color left out (send OTIO or AAF for those)", "");
                }
                let (text, r) = interchange::fcpx::write(&tl);
                report.extend(r);
                write_file(&path, &text)?;
                files.push(path.clone());
            }
            "" => bail!(tx!("say which format: otio, edl, xml, fcpxml, aaf or ale")),
            f => bail!(tx!("editbrain writes otio, edl, xml, fcpxml, aaf and ale, not {f:?}")),
        }
        Ok(json!({"files": files, "report": report, "format": format, "sequence": x.sequence}))
    }

    /// ImportInterchange: the new sequence, and what was found and what not.
    pub(super) fn import_interchange(&mut self, x: &v1::ImportInterchange) -> Result<(u64, Value)> {
        let path = Path::new(&x.path);
        let format = if x.format.is_empty() { path.extension().and_then(|e| e.to_str()).unwrap_or("").to_ascii_lowercase() } else { x.format.to_ascii_lowercase() };
        // Final Cut's bundle is a folder with the cut in Info.fcpxml.
        let bundled = path.join("Info.fcpxml");
        let (path, format) = if path.is_dir() && bundled.is_file() { (bundled.as_path(), "fcpxml".to_string()) } else { (path, format) };
        let text = if format == "aaf" { String::new() } else { std::fs::read_to_string(path).with_context(|| tx!("reading {path}", path = path.display()))? };
        // An .xml may be either Final Cut's: told by what it holds.
        let format = if format == "xml" && text.contains("<fcpxml") { "fcpxml".to_string() } else { format };
        let (tl, mut report) = match format.as_str() {
            "aaf" => interchange::aaf::read(path)?,
            "otio" | "json" => {
                let doc: Value = serde_json::from_str(&text).with_context(|| tx!("{path} is not OTIO's JSON", path = path.display()))?;
                interchange::otio::read(&doc)?
            }
            "fcpxml" => interchange::fcpx::read(&text)?,
            "edl" => {
                ensure!(x.rate_num > 0 && x.rate_den > 0, tx!("an EDL carries no frame rate: say which it was made at"));
                interchange::edl::read(&text, Rate::new(x.rate_num, x.rate_den))?
            }
            "xml" => interchange::fcp7::read(&text)?,
            f => bail!(tx!("editbrain reads otio, edl, xml, fcpxml and aaf, not {f:?}")),
        };
        ensure!(timeline::time::frame_flicks(tl.rate.num, tl.rate.den).is_some(), tx!("{num}/{den} is not a frame rate editbrain can cut at", num = tl.rate.num, den = tl.rate.den));
        let name = if x.name.trim().is_empty() { tl.name.clone() } else { x.name.trim().to_string() };
        ensure!(!name.is_empty(), tx!("the new sequence needs a name"));
        self.editing.load_all()?;
        let found = self.find_clips(&tl)?;
        self.command(v1::Command { kind: Some(command::Kind::Begin(v1::BeginTransaction { label: tx!("Import {name}").shown(), preview: false })), ..Default::default() })?;
        match self.sequence_from_timeline(&tl, &name, x.bin, &found, &mut report) {
            Ok((seq, placed, missing)) => {
                self.command(v1::Command { kind: Some(command::Kind::Commit(v1::CommitTransaction {})), ..Default::default() })?;
                Ok((seq, json!({"sequence": seq, "report": report, "placed": placed, "missing": missing, "format": format})))
            }
            Err(e) => {
                self.command(v1::Command { kind: Some(command::Kind::Abort(v1::AbortTransaction { reopen: false })), ..Default::default() })?;
                Err(e)
            }
        }
    }

    /// For each clip of the timeline (by track and index), the project's clip it is, its
    /// track to cut from, and its time in that clip's own time; None when not found.
    fn find_clips(&mut self, tl: &Timeline) -> Result<Vec<Vec<Option<(u64, String, i64)>>>> {
        let facts = self.clip_facts(&[])?;
        let lower = |s: &str| s.to_lowercase();
        let file_name = |p: &str| Path::new(p).file_name().map(|n| n.to_string_lossy().to_lowercase()).unwrap_or_default();
        let mut by_path: HashMap<String, u64> = HashMap::new();
        let mut by_file: HashMap<String, u64> = HashMap::new();
        let mut by_name: HashMap<String, u64> = HashMap::new();
        let mut by_reel: HashMap<String, u64> = HashMap::new();
        // Smaller ids first: the first clip made of a file wins over its later copies.
        let mut ids: Vec<&u64> = facts.keys().collect();
        ids.sort();
        for &id in ids.iter().rev() {
            let f = &facts[id];
            for (_, _, file, original) in &f.tracks {
                for p in [file, original].into_iter().flatten() {
                    let s = p.to_string_lossy();
                    by_path.insert(s.to_string(), *id);
                    by_file.insert(file_name(&s), *id);
                }
            }
            by_name.insert(lower(&f.name), *id);
            by_reel.insert(lower(f.reel.as_deref().unwrap_or(&reel_from(&f.name))), *id);
        }
        let p = self.editing.model()?.clone();
        let mut out = Vec::new();
        for t in &tl.tracks {
            let mut row = Vec::new();
            for c in &t.clips {
                // A multicam's piece editbrain flattened: its group again, at its group time.
                let src = &c.metadata["editbrain"]["source"];
                if let (Some(mc), Some(g), Some(track)) = (src["multicam"].as_u64(), src["group_in"].as_i64(), src["track"].as_str())
                    && p.is_multicam(mc)
                {
                    row.push(Some((mc, track.to_string(), g)));
                    continue;
                }
                let own = c.metadata["editbrain"]["source"]["clip"].as_u64().or_else(|| c.media.metadata["editbrain"]["clip"].as_u64()).filter(|id| facts.contains_key(id));
                let id = own
                    .or_else(|| c.media.path.as_ref().and_then(|p| by_path.get(p.as_str()).copied()))
                    .or_else(|| c.media.path.as_ref().and_then(|p| by_file.get(&file_name(p)).copied()))
                    .or_else(|| by_name.get(&lower(&c.name)).copied())
                    .or_else(|| by_name.get(&lower(&c.media.name)).copied())
                    .or_else(|| c.media.reel.as_ref().and_then(|r| by_reel.get(&lower(r)).copied()));
                let Some(id) = id else {
                    row.push(None);
                    continue;
                };
                let f = &facts[&id];
                let names: Vec<&str> = f.tracks.iter().map(|x| x.0.as_str()).collect();
                let letter = if t.kind == Kind::Video { "V" } else { "A" };
                let want = c.media.track.clone().filter(|n| names.contains(&n.as_str()) && n.starts_with(letter)).or_else(|| {
                    // The same number as the track it is on, else the clip's first of its kind.
                    let same = format!("{letter}{}", t.name.trim_start_matches(|ch: char| !ch.is_ascii_digit()));
                    if names.contains(&same.as_str()) { Some(same) } else { names.iter().find(|n| n.starts_with(letter)).map(|n| n.to_string()) }
                });
                let Some(track) = want else {
                    row.push(None);
                    continue;
                };
                // Times from midnight as written; a file whose times are from its own
                // start (no timecode, or a writer that counts so) is taken as it is.
                let mut src = c.source_in - f.start;
                if src < 0 && c.source_in >= 0 && c.source_in < f.length.max(1) {
                    src = c.source_in;
                }
                row.push(Some((id, track, src)));
            }
            out.push(row);
        }
        Ok(out)
    }

    /// The edits making the new sequence, inside the import's transaction: its id, how
    /// many items were placed, and the clips not found.
    fn sequence_from_timeline(&mut self, tl: &Timeline, name: &str, bin: u64, found: &[Vec<Option<(u64, String, i64)>>], report: &mut Report) -> Result<(u64, usize, Vec<Value>)> {
        use command::Kind as K;
        let run = |c: &mut Self, k: K| c.command(v1::Command { kind: Some(k), ..Default::default() });
        let (seq, _) = run(self, K::AddSequence(v1::AddSequence { name: name.into(), rate_num: tl.rate.num, rate_den: tl.rate.den, format: None }))?;
        // The sequence's own settings editbrain wrote (its size, its fit).
        if let Some(props) = tl.metadata["editbrain"]["props"].as_object() {
            for (k, v) in props {
                if k == "editbrain.name" || k == "editbrain.family" || k == "editbrain.patch" {
                    continue;
                }
                run(self, K::SetProperty(v1::SetProperty { target: seq, key: k.clone(), value_json: v.to_string(), remove: false }))?;
            }
        }
        let mut track_ids = Vec::new();
        let mut counts = (0u32, 0u32);
        for t in &tl.tracks {
            let (kind, n) = if t.kind == Kind::Video {
                counts.0 += 1;
                (v1::TrackKind::Video, counts.0)
            } else {
                counts.1 += 1;
                (v1::TrackKind::Audio, counts.1)
            };
            let label = format!("{}{n}", if t.kind == Kind::Video { "V" } else { "A" });
            let tname = t.metadata["editbrain"]["name"].as_str().map(String::from).unwrap_or_else(|| if t.name.is_empty() { label.clone() } else { t.name.clone() });
            let (id, _) = run(self, K::AddTrack(v1::AddTrack { sequence: seq, kind: kind as i32, name: tname, number: n, close_gaps: false, ..Default::default() }))?;
            track_ids.push(id);
        }
        // Picture and sound of one clip at one place cut in together, linked.
        let mut groups: Vec<((u64, i64, i64, i64), Vec<(usize, usize, String)>)> = Vec::new();
        let mut missing = Vec::new();
        for (ti, t) in tl.tracks.iter().enumerate() {
            for (ci, c) in t.clips.iter().enumerate() {
                match &found[ti][ci] {
                    Some((clip, track, src)) => {
                        let key = (*clip, c.start, c.dur, *src);
                        match groups.iter_mut().find(|(k, members)| *k == key && !members.iter().any(|m| m.2 == *track)) {
                            Some((_, members)) => members.push((ti, ci, track.clone())),
                            None => groups.push((key, vec![(ti, ci, track.clone())])),
                        }
                    }
                    None => {
                        let at = interchange::place(tl, &t.name, c.start);
                        report.add("Clips not found in this project, left out: a red marker where each was (ingest their files, then import again)", format!("{} ({at})", c.name));
                        missing.push(json!({"name": c.name, "path": c.media.path, "reel": c.media.reel, "track": t.name, "at": c.start}));
                        run(self, K::AddMarker(v1::AddMarker { target: seq, at: c.start, colour: "red".into(), name: format!("Missing: {}", c.name), note: c.media.path.clone().unwrap_or_else(|| c.media.reel.clone().unwrap_or_default()), label: String::new() }))?;
                    }
                }
            }
        }
        let mut placed = 0;
        // (track index, clip index) -> the item made
        let mut made: HashMap<(usize, usize), u64> = HashMap::new();
        for ((clip, start, dur, src), members) in &groups {
            let patch: serde_json::Map<String, Value> = members.iter().map(|(ti, _, tr)| (tr.clone(), json!(track_ids[*ti]))).collect();
            let tracks: Vec<&String> = members.iter().map(|m| &m.2).collect();
            let edit = json!({"kind": "overwrite", "sequence": seq, "clip": clip, "tracks": tracks, "source_in": src, "dur": dur, "at": start,
                              "patch": patch, "precision": "fine", "props": {}, "unpatched": "leave_out"});
            let (_, got) = match run(self, K::EditSource(v1::EditSource { edit_json: edit.to_string(), label: String::new(), rules: None })) {
                Ok(r) => r,
                Err(e) => {
                    let (ti, ci, _) = &members[0];
                    report.add("Clips that couldn't be cut in, left out", format!("{} ({}): {e:#}", tl.tracks[*ti].clips[*ci].name, interchange::place(tl, &tl.tracks[*ti].name, *start)));
                    continue;
                }
            };
            let got: Value = serde_json::from_str(&got).unwrap_or(json!({}));
            let got = if got["source"].is_object() { got["source"].clone() } else { got };
            for p in got["placed"].as_array().map(Vec::as_slice).unwrap_or_default() {
                let (Some(st), Some(item)) = (p["source_track"].as_str(), p["item"].as_u64()) else { continue };
                if let Some((ti, ci, _)) = members.iter().find(|m| m.2 == st) {
                    made.insert((*ti, *ci), item);
                    placed += 1;
                }
            }
        }
        // What each item held: its levels and the rest (editbrain's own files), off,
        // and its transitions.
        let frame = tl.rate.frame();
        for (ti, t) in tl.tracks.iter().enumerate() {
            for (ci, c) in t.clips.iter().enumerate() {
                let Some(&item) = made.get(&(ti, ci)) else { continue };
                if let Some(props) = c.metadata["editbrain"]["props"].as_object() {
                    // Keys another system's file gave at times from the clip's start: in
                    // the item's clip's own time.
                    let shift = if c.metadata["editbrain"]["keys_relative"].as_bool() == Some(true) { found[ti][ci].as_ref().map_or(0, |f| f.2) } else { 0 };
                    for (k, v) in props {
                        if LOCAL_PROPS.contains(&k.as_str()) {
                            continue;
                        }
                        let mut v = v.clone();
                        if k == timeline::keys::KEYS && shift != 0 {
                            for list in v.as_object_mut().into_iter().flat_map(|m| m.values_mut()) {
                                for key in list.as_array_mut().into_iter().flatten() {
                                    if let Some(at) = key["at"].as_i64() {
                                        key["at"] = json!(at + shift);
                                    }
                                }
                            }
                        }
                        run(self, K::SetProperty(v1::SetProperty { target: item, key: k.clone(), value_json: v.to_string(), remove: false }))?;
                    }
                }
                if !c.enabled {
                    run(self, K::SetProperty(v1::SetProperty { target: item, key: OFF.into(), value_json: "true".into(), remove: false }))?;
                }
                // A speed change the file gave (docs/speed-spec.md), kept as a fraction to a
                // hundredth of a percent, its source in where the file put it; editbrain's own
                // files carry theirs exactly in the item's properties.
                if let Some(sp) = c.speed.filter(|s| (s - 1.0).abs() > 1e-9)
                    && c.metadata["editbrain"]["props"].get(timeline::speed::SPEED).is_none()
                {
                    match timeline::Speed::percent(sp * 100.0) {
                        Some(speed) => {
                            run(self, K::SetProperty(v1::SetProperty { target: item, key: timeline::speed::SPEED.into(), value_json: serde_json::to_string(&speed.value())?, remove: false }))?;
                        }
                        None => report.add("Speed changes out of range, left out (the clip at its own speed)", format!("{} ({sp}×)", c.name)),
                    }
                }
                for (tr, at_end) in [(&c.transition, false), (&c.transition_out, true)] {
                    let Some(tr) = tr else { continue };
                    let frames = (tr.before + tr.after) / frame;
                    if frames <= 0 {
                        continue;
                    }
                    let (b, a) = (tr.before / frame, tr.after / frame);
                    let align = if b == 0 {
                        "start"
                    } else if a == 0 {
                        "end"
                    } else {
                        if (b - frames / 2).abs() > 0 {
                            report.add("Transitions not on, before or after their cut placed centered", interchange::place(tl, &t.name, c.start));
                        }
                        "centre"
                    };
                    let kind = if t.kind == Kind::Audio || timeline::transition::Kind::parse(&tr.kind).is_none() { "dissolve" } else { tr.kind.as_str() };
                    let at = if at_end { c.start + c.dur } else { c.start };
                    if let Err(e) = run(self, K::SetTransition(v1::SetTransition { tracks: vec![track_ids[ti]], at, kind: kind.into(), frames, align: align.into(), remove: false, label: String::new(), curve: String::new() })) {
                        report.add("Transitions that couldn't be made (not enough of the clips beyond the cut)", format!("{} ({e:#})", interchange::place(tl, &t.name, at)));
                    }
                }
            }
        }
        for m in &tl.markers {
            run(self, K::AddMarker(v1::AddMarker { target: seq, at: m.at, colour: our_colour(&m.colour), name: m.name.clone(), note: m.comment.clone(), label: String::new() }))?;
        }
        if bin != 0 {
            let contents = self.editing.model()?.object(bin)?.props.get("editbrain.contents").map(serde_json::to_value).transpose()?;
            let mut list: Vec<Value> = contents.and_then(|v| v.as_array().cloned()).unwrap_or_default();
            list.push(seq.into());
            run(self, K::SetProperty(v1::SetProperty { target: bin, key: "editbrain.contents".into(), value_json: Value::Array(list).to_string(), remove: false }))?;
        }
        Ok((seq, placed, missing))
    }
}

/// Each sound clip of a Timeline as it plays: its file, the file's track, the file's
/// sample at the clip's first, and how many it plays.
struct Sounds {
    pieces: Vec<Vec<Option<(Arc<AudioFile>, usize, i64, i64)>>>,
    scratch: Vec<u8>,
}

impl interchange::aaf::SoundSource for Sounds {
    fn read(&mut self, track: usize, clip: usize, first: i64, out: &mut [f32]) -> Result<bool> {
        let Some(Some((file, channel, s0, _))) = self.pieces.get(track).and_then(|t| t.get(clip)) else { return Ok(false) };
        file.read(*channel, s0 + first, out, &mut self.scratch).with_context(|| tx!("reading the sound of {path}", path = file.path.display()))?;
        Ok(true)
    }

    fn room(&mut self, track: usize, clip: usize) -> Option<(i64, i64)> {
        let Some(Some((file, channel, s0, n))) = self.pieces.get(track).and_then(|t| t.get(clip)) else { return None };
        let total = file.tracks.get(*channel)?.samples as i64;
        Some(((*s0).max(0), (total - s0 - n).max(0)))
    }
}

fn number(v: Option<&timeline::Value>, default: f64) -> f64 {
    match v {
        Some(timeline::Value::Float(f)) => *f,
        Some(timeline::Value::Int(i)) => *i as f64,
        _ => default,
    }
}

/// Times a curve's keys are at (`to_clip` from a key's time to the clip's, from its
/// start), within `lo..=hi`, with more between keys that don't move in straight lines.
fn key_times(c: &timeline::keys::Curve, to_clip: impl Fn(i64) -> i64, lo: i64, hi: i64, out: &mut BTreeSet<i64>) {
    let step = interchange::FLICKS / 4;
    for (i, k) in c.keys.iter().enumerate() {
        let t = to_clip(k.at);
        if (lo..=hi).contains(&t) {
            out.insert(t);
        }
        if let Some(n) = c.keys.get(i + 1)
            && (k.interp != timeline::keys::Interp::Linear || n.interp != timeline::keys::Interp::Linear)
        {
            let (a, b) = (t, to_clip(n.at));
            let mut x = a + step;
            while x < b {
                if (lo..=hi).contains(&x) {
                    out.insert(x);
                }
                x += step;
            }
        }
    }
}

impl Controller {
    /// An item's sound as it is heard: its gain (a multiple) and pan (-1 to 1), each one
    /// value or points [flicks from the item's start, value], its clip's and track's gain
    /// and keys mixed in as playback mixes them (see playback::keyed_sound).
    fn sound_mix(p: &timeline::Project, t: &timeline::Track, it: &timeline::Item) -> Value {
        let keys = timeline::keys::of(&it.props);
        let track_keys = timeline::keys::of(&t.props);
        let (level, track_level) = (keys.get("level"), track_keys.get("level"));
        let item_gain = if level.is_some() { 1.0 } else { number(it.props.get("editbrain.gain"), 1.0) };
        let track_gain = if track_level.is_some() { 1.0 } else { number(t.props.get("editbrain.gain"), 1.0) };
        let clip_gain = match &it.source {
            timeline::Source::Clip { clip, .. } => crate::playback::clip_gain(p, *clip) as f64,
            _ => 1.0,
        };
        let base = item_gain * track_gain * clip_gain;
        // Room either side for the handles and transitions the AAF may give it.
        let margin = 12 * interchange::FLICKS;
        let (lo, hi) = (-margin, it.dur + margin);
        let from_item = |at: i64| at - it.source_in;
        let from_seq = |at: i64| at - it.start;
        let gain = if level.is_none() && track_level.is_none() {
            json!(base)
        } else {
            let mut times = BTreeSet::from([lo, 0, it.dur, hi]);
            if let Some(c) = level {
                key_times(c, from_item, lo, hi, &mut times);
            }
            if let Some(c) = track_level {
                key_times(c, from_seq, lo, hi, &mut times);
            }
            let at = |r: i64| {
                let own = level.and_then(|c| c.value_at(it.source_in + r)).map_or(1.0, |v| crate::playback::db_gain(v[0]) as f64);
                let mix = track_level.and_then(|c| c.value_at(it.start + r)).map_or(1.0, |v| crate::playback::db_gain(v[0]) as f64);
                base * own * mix
            };
            Value::Array(times.into_iter().map(|r| json!([r, at(r)])).collect())
        };
        // Pan: the item's keys or its own, else its track's.
        let own_pan = matches!(it.props.get("editbrain.pan"), Some(timeline::Value::Float(_) | timeline::Value::Int(_)));
        let pan = if let Some(c) = keys.get("pan") {
            let mut times = BTreeSet::from([lo, 0, it.dur, hi]);
            key_times(c, from_item, lo, hi, &mut times);
            Value::Array(times.into_iter().map(|r| json!([r, c.value_at(it.source_in + r).map_or(0.0, |v| v[0])])).collect())
        } else if own_pan {
            json!(number(it.props.get("editbrain.pan"), 0.0))
        } else if let Some(c) = track_keys.get("pan") {
            let mut times = BTreeSet::from([lo, 0, it.dur, hi]);
            key_times(c, from_seq, lo, hi, &mut times);
            Value::Array(times.into_iter().map(|r| json!([r, c.value_at(it.start + r).map_or(0.0, |v| v[0])])).collect())
        } else {
            json!(number(t.props.get("editbrain.pan"), 0.0))
        };
        json!({"gain": gain, "pan": pan})
    }

    /// The sound clips of `tl` (made from sequence `seq_id`) as the engine plays them,
    /// each one's mix put in its metadata["mix"] for the AAF writer.
    fn sound_pieces(&mut self, seq_id: u64, tl: &mut Timeline) -> Result<Sounds> {
        let p = self.editing.model()?.clone();
        let seq = p.sequence(seq_id)?.clone();
        let mut items: HashMap<u64, (&timeline::Track, &timeline::Item)> = HashMap::new();
        for t in &seq.tracks {
            for it in &t.items {
                items.insert(it.id, (t, it));
            }
        }
        let mut pieces = Vec::new();
        for t in &mut tl.tracks {
            let mut row = Vec::new();
            for c in &mut t.clips {
                let found = c.metadata["editbrain"]["item"].as_u64().and_then(|id| items.get(&id));
                let Some((track, it)) = found.filter(|_| t.kind == Kind::Audio) else {
                    row.push(None);
                    continue;
                };
                c.metadata["mix"] = Self::sound_mix(&p, track, it);
                let piece = (|| -> Result<Option<(Arc<AudioFile>, usize, i64, i64)>> {
                    let Some((key, channel, offset)) = p.resolve_item(it)? else { return Ok(None) };
                    let file = self.media.audio(&key)?;
                    if channel as usize >= file.tracks.len() {
                        return Ok(None);
                    }
                    let s0 = (it.source_in + offset).div_euclid(FLICKS_PER_SAMPLE) + it.slip;
                    Ok(Some((file, channel as usize, s0, it.dur / FLICKS_PER_SAMPLE)))
                })()
                .unwrap_or(None);
                row.push(piece);
            }
            pieces.push(row);
        }
        Ok(Sounds { pieces, scratch: Vec::new() })
    }
}

fn write_file(path: &Path, text: &str) -> Result<()> {
    std::fs::write(path, text).with_context(|| tx!("writing {path}", path = path.display()))
}
