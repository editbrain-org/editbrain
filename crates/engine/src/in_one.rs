//! What a person does in one go, as one command: a generated clip made, listed and cut in
//! (NewGenerated), a second window to correct (Isolate), settings on several items that
//! each keep something of their own (SetCompositing with also, flip, add_effect and
//! no_mask), several strokes changed or taken away (SetStroke and RemoveStroke with
//! also), a look LUT copied in and chosen (ImportLut with look_of), a title made and cut
//! in (AddTitle with cut_in), an automatic mask made by its first click (SegmentAt with
//! no source), a tracked point put right and tracked on (StartPass with correct_json).

use text::{tx, tx_later};
use anyhow::{Context, Result, anyhow, bail, ensure};
use api::v1::{self, command::Kind as K};
use media::effects::MAX_EFFECTS;
use serde_json::{Map, Value, json};

use super::Controller;

/// The colors a color clip is named after.
const NAMED: [(&str, &str); 4] = [("Black", "#000000"), ("White", "#ffffff"), ("Gray", "#808080"), ("Slate", "#708090")];
/// How long a color clip is cut in for, seconds.
const COLOR_SECONDS: f64 = 5.0;
/// The one mask's settings at their defaults.
const NO_MASK: &str = r#"{"mask_shape": "none", "mask_centre": [0.5, 0.5], "mask_size": [0.5, 0.5], "mask_feather": 20.0, "mask_invert": false}"#;

/// What a color clip of `fill` is called before it is numbered: its color's name, its
/// color, or "Gradient".
pub fn color_name(fill: &Value) -> String {
    if fill["kind"].as_str().is_some_and(|k| k != "solid") {
        return "Gradient".into();
    }
    let hex = fill["stops"][0]["colour"].as_str().unwrap_or("#000000").to_lowercase();
    NAMED.iter().find(|(_, h)| *h == hex).map_or(hex.clone(), |(n, _)| n.to_string())
}

/// `base`, or "base 2", "base 3"...: the first that no clip has.
pub fn numbered(base: &str, taken: &std::collections::BTreeSet<String>) -> String {
    if !taken.contains(base) {
        return base.to_string();
    }
    (2..).map(|n| format!("{base} {n}")).find(|n| !taken.contains(n)).unwrap_or_default()
}

/// What a kind of generated clip is called in its undo step.
fn kind_words(kind: &str) -> Result<&'static str> {
    Ok(match kind {
        "bars" => "bars and tone",
        "leader" => "countdown leader",
        "silence" => "silence",
        "adjustment" => "adjustment layer",
        k => bail!(tx!("no generated clip {k:?}: color, bars, leader, silence or adjustment")),
    })
}

/// A track's number as its label says it ("V3": 3).
fn label_number(t: &Value) -> u64 {
    t["label"].as_str().and_then(|l| l.get(1..)).and_then(|n| n.parse().ok()).unwrap_or(0)
}

fn is_video(t: &Value) -> bool {
    t["kind"].as_str().is_some_and(|k| k.eq_ignore_ascii_case("video"))
}

/// Whether a track has something on it in [at, at + dur).
fn busy(t: &Value, at: i64, dur: i64) -> bool {
    t["items"].as_array().into_iter().flatten().any(|it| {
        let (s, d) = (it["start"].as_i64().unwrap_or(0), it["dur"].as_i64().unwrap_or(0));
        s < at + dur && at < s + d
    })
}

/// The first picture track above `track` (0: the lowest) with nothing in [at, at + dur),
/// of a timeline's tracks as GetTimeline gives them; None if none is free.
pub fn free_above(tracks: &[Value], track: u64, at: i64, dur: i64) -> Option<u64> {
    let mut video: Vec<&Value> = tracks.iter().filter(|t| is_video(t)).collect();
    video.sort_by_key(|t| label_number(t));
    let k = video.iter().position(|t| t["id"].as_u64() == Some(track)).unwrap_or(0);
    video.iter().skip(k + 1).find(|t| !busy(t, at, dur)).and_then(|t| t["id"].as_u64())
}

/// An item's effects with one of `kind` at their end; refused when it has all it can take.
pub fn with_effect(effects: &Value, kind: &str) -> Result<Value> {
    let mut fx = effects.as_array().cloned().unwrap_or_default();
    ensure!(fx.len() < MAX_EFFECTS, tx!("An item has at most {MAX_EFFECTS} effects"));
    fx.push(json!({"effect": kind}));
    Ok(Value::Array(fx))
}

/// A flip [left to right, upside down] turned over one way.
pub fn flipped(flip: &Value, way: &str) -> Result<Value> {
    let axis = match way {
        "horizontal" => 0,
        "vertical" => 1,
        w => bail!(tx!("flip is \"horizontal\" or \"vertical\", not {w:?}")),
    };
    let mut f = [flip[0].as_bool().unwrap_or(false), flip[1].as_bool().unwrap_or(false)];
    f[axis] = !f[axis];
    Ok(json!(f))
}

/// A point track's samples with the one on `frame` put at (x, y), sure.
pub fn corrected(mut samples: Vec<Vec<f64>>, frame: i64, x: f64, y: f64) -> Vec<Vec<f64>> {
    samples.retain(|s| s.first().is_none_or(|f| *f as i64 != frame));
    samples.push(vec![frame as f64, x, y, 1.0]);
    samples.sort_by(|a, b| a[0].total_cmp(&b[0]));
    samples
}

impl Controller {
    fn overwrite(&mut self, seq: u64, clip: u64, tracks: &[String], dur: i64, at: i64, patch: &Map<String, Value>, label: &str) -> Result<Vec<u64>> {
        let edit = json!({"kind": "overwrite", "sequence": seq, "clip": clip, "tracks": tracks, "source_in": 0, "dur": dur, "at": at, "patch": patch, "precision": null, "props": {}, "unpatched": null});
        let (_, said) = self.sub(K::EditSource(v1::EditSource { edit_json: edit.to_string(), label: label.into(), rules: Some(v1::EditRules::default()) }))?;
        let said: Value = serde_json::from_str(&said)?;
        Ok(said["source"]["placed"].as_array().into_iter().flatten().filter_map(|p| p["item"].as_u64()).collect())
    }

    fn add_video_track(&mut self, seq: u64, name: &str) -> Result<u64> {
        Ok(self.sub(K::AddTrack(v1::AddTrack { sequence: seq, kind: v1::TrackKind::Video as i32, name: name.into(), ..Default::default() }))?.0)
    }

    /// NewGenerated.
    pub(super) fn new_generated(&mut self, x: &v1::NewGenerated) -> Result<(u64, String)> {
        if x.bin != 0 {
            self.bin_must_be(x.bin)?;
        }
        let patch: Map<String, Value> = if x.patch_json.trim().is_empty() { Map::new() } else { serde_json::from_str(&x.patch_json).context(tx!("patch_json must be a JSON object"))? };
        let rec = self.monitor_of(v1::MonitorRole::Record);
        let seq = rec.sequence;
        let cut = x.cut_in && seq != 0;
        let rate = if seq != 0 { Some(self.editing.model()?.sequence(seq)?.rate) } else { None };
        let frame = rec.frame_flicks.max(1);
        let at = rec.frame * frame;
        let bin = x.bin;
        if x.kind == "color" {
            let fill: Value = if x.fill_json.trim().is_empty() { json!({"kind": "solid", "stops": [{"colour": "#000000", "at": 0.0}]}) } else { serde_json::from_str(&x.fill_json).context(tx!("fill_json must be JSON"))? };
            let name = match x.name.trim() {
                "" => {
                    let taken = self.every_clip()?.iter().filter_map(|o| o["props"]["editbrain.name"].as_str().map(str::to_owned)).collect();
                    numbered(&color_name(&fill), &taken)
                }
                n => n.to_string(),
            };
            let spec = json!({"fill": fill}).to_string();
            let (called, label) = (name.clone(), tx!("New color {name}").shown());
            let (clip, items, dur) = self.one_step(&label, |c| {
                let (rate, dur) = match rate.filter(|_| cut) {
                    Some(r) => (r, (COLOR_SECONDS * r.0 as f64 / r.1 as f64).round() as i64 * frame),
                    None => ((0, 0), 0),
                };
                let (clip, _) = c.sub(K::AddTitle(v1::AddTitle { name: called.clone(), title_json: spec.clone(), length: dur, rate_num: rate.0, rate_den: rate.1, ..Default::default() }))?;
                if bin != 0 {
                    c.put_in_bin(&v1::PutInBin { bin, ids: vec![clip], ..Default::default() })?;
                }
                if !cut {
                    return Ok((clip, Vec::new(), 0));
                }
                // The track the source's V1 is patched to, else the sequence's first picture track.
                let tl = c.timeline_json(seq, at, at + dur, &[])?;
                let first = tl["tracks"].as_array().into_iter().flatten().find(|t| is_video(t)).and_then(|t| t["id"].as_u64());
                let track = match patch.get("V1").and_then(Value::as_u64).filter(|t| *t != 0).or(first) {
                    Some(t) => t,
                    None => c.add_video_track(seq, "V1")?,
                };
                let items = c.overwrite(seq, clip, &["V1".to_string()], dur, at, json!({"V1": track}).as_object().expect("an object"), "Color")?;
                Ok((clip, items, dur))
            })?;
            return Ok((clip, json!({"clip": clip, "name": name, "items": items, "at": at, "dur": dur}).to_string()));
        }
        let words = kind_words(&x.kind)?;
        let (kind, name) = (x.kind.clone(), x.name.trim().to_string());
        let (clip, items, dur) = self.one_step(&tx!("New {words}").shown(), |c| {
            let rate = rate.unwrap_or((0, 0));
            let (clip, _) = c.sub(K::AddGenerated(v1::AddGenerated { kind: kind.clone(), name: name.clone(), rate_num: rate.0, rate_den: rate.1, ..Default::default() }))?;
            if bin != 0 {
                c.put_in_bin(&v1::PutInBin { bin, ids: vec![clip], ..Default::default() })?;
            }
            if !cut {
                return Ok((clip, Vec::new(), 0));
            }
            let row = c.clips_info(&[clip])?.into_iter().next().unwrap_or_default();
            let names: Vec<String> = row["tracks"].as_array().into_iter().flatten().filter_map(|t| t.as_str().map(str::to_owned)).collect();
            let dur = row["length"].as_i64().unwrap_or(0);
            let tl = c.timeline_json(seq, at, at + dur, &[])?;
            let tracks = tl["tracks"].as_array().cloned().unwrap_or_default();
            let mut patch: Map<String, Value> = patch.iter().filter(|(n, _)| names.contains(n)).map(|(n, t)| (n.clone(), t.clone())).collect();
            if kind == "adjustment" {
                let below = patch.get("V1").and_then(Value::as_u64).unwrap_or(0);
                let track = match free_above(&tracks, below, at, dur) {
                    Some(t) => t,
                    None => c.add_video_track(seq, "")?,
                };
                patch = Map::from_iter([("V1".to_string(), json!(track))]);
            }
            // A track of the clip's with none of its name in the sequence: one added.
            for n in &names {
                if !patch.contains_key(n) && !tracks.iter().any(|t| t["label"].as_str() == Some(n)) {
                    let kind = if n.starts_with('V') { v1::TrackKind::Video } else { v1::TrackKind::Audio };
                    c.sub(K::AddTrack(v1::AddTrack { sequence: seq, kind: kind as i32, name: n.clone(), ..Default::default() }))?;
                }
            }
            let items = c.overwrite(seq, clip, &names, dur, at, &patch, &kind)?;
            Ok((clip, items, dur))
        })?;
        let name = self.object_props(clip)?["editbrain.name"].as_str().unwrap_or_default().to_string();
        Ok((clip, json!({"clip": clip, "name": name, "items": items, "at": at, "dur": dur}).to_string()))
    }

    /// Isolate.
    pub(super) fn isolate(&mut self, x: &v1::Isolate) -> Result<(u64, String)> {
        self.editing.ensure_named(&x.item.to_string(), true)?;
        let (seq, below, at, dur, rate) = {
            let p = self.editing.playing()?;
            let (t, it) = p.item(x.item).map_err(|_| anyhow!(tx!("{item} is not an item of a sequence", item = x.item)))?;
            ensure!(t.kind == timeline::TrackKind::Video, tx!("item {item} is not a picture: a window goes over a picture", item = x.item));
            let seq = p.track_sequence(t.id)?;
            (seq, t.id, it.start, it.end() - it.start, p.sequence(seq)?.rate)
        };
        let (layer, source, clip, track) = self.one_step(&text::tr(tx_later!("Isolate")), |c| {
            let (clip, _) = c.sub(K::AddGenerated(v1::AddGenerated { kind: "adjustment".into(), name: "Window".into(), rate_num: rate.0, rate_den: rate.1, ..Default::default() }))?;
            let tl = c.timeline_json(seq, at, at + dur, &[])?;
            let track = match free_above(tl["tracks"].as_array().map_or(&[][..], Vec::as_slice), below, at, dur) {
                Some(t) => t,
                None => c.add_video_track(seq, "")?,
            };
            let placed = c.overwrite(seq, clip, &["V1".to_string()], dur, at, json!({"V1": track}).as_object().expect("an object"), "Isolate")?;
            let layer = *placed.first().ok_or_else(|| anyhow!(tx!("the window could not be cut in")))?;
            let ellipse = json!({"kind": "ellipse", "centre": [0.5, 0.5], "size": [0.4, 0.5], "feather": 40});
            let (source, _) = c.add_matte_source(&v1::AddMatteSource { item: layer, source_json: ellipse.to_string(), at: -1, label: text::tr(tx_later!("Isolate")) })?;
            Ok((layer, source, clip, track))
        })?;
        Ok((layer, json!({"item": layer, "source": source, "clip": clip, "track": track}).to_string()))
    }

    /// SetCompositing with also, flip, add_effect or no_mask: each item's own settings
    /// worked out from how it is, all of it one undo step.
    pub(super) fn set_compositing_more(&mut self, x: &v1::SetCompositing) -> Result<(u64, String)> {
        ensure!(!x.targets.is_empty(), tx!("SetCompositing needs items, picture tracks or sequences"));
        let base: Map<String, Value> = if x.compositing_json.trim().is_empty() { Map::new() } else { serde_json::from_str(&x.compositing_json).context(tx!("compositing_json"))? };
        let clips = x.targets.iter().all(|&t| self.is_clip(t));
        let label = crate::editing::step_name(&x.label, if clips { tx_later!("Source transform") } else { tx_later!("Transform") });
        let each = !x.flip.is_empty() || !x.add_effect.is_empty();
        self.one_step(&label, |c| {
            let mut base = base;
            if x.no_mask {
                for &t in &x.targets {
                    // (A title has no stack: its one mask is all there is.)
                    let _ = c.set_matte_stack(&v1::SetMatteStack { item: t, stack_json: String::new(), label: label.clone() });
                }
                base.extend(serde_json::from_str::<Map<String, Value>>(NO_MASK)?);
            }
            let plain = |targets: Vec<u64>, settings: Value| v1::SetCompositing { targets, compositing_json: settings.to_string(), replace: x.replace, label: label.clone(), key_at: x.key_at, ..Default::default() };
            if each {
                for &t in &x.targets {
                    let now = c.compositing(t)?;
                    let mut mine = base.clone();
                    // (A clip's own Transform flips too; only an item has effects.)
                    if now["kind"] == "clip" && !x.flip.is_empty() {
                        mine.insert("flip".into(), flipped(&now["compositing"]["flip"], &x.flip)?);
                    }
                    if now["kind"] == "item" {
                        if !x.flip.is_empty() {
                            mine.insert("flip".into(), flipped(&now["compositing"]["flip"], &x.flip)?);
                        }
                        if !x.add_effect.is_empty() {
                            mine.insert("effects".into(), with_effect(&now["compositing"]["effects"], &x.add_effect)?);
                        }
                    }
                    c.set_compositing(&plain(vec![t], Value::Object(mine)))?;
                }
            } else {
                c.set_compositing(&plain(x.targets.clone(), Value::Object(base)))?;
            }
            for a in &x.also {
                let mut a = a.clone();
                a.label = label.clone();
                c.sub(K::SetCompositing(a))?;
            }
            Ok(())
        })?;
        Ok((0, self.compositing(x.targets[0])?.to_string()))
    }

    /// SetStroke with also.
    pub(super) fn set_strokes(&mut self, x: &v1::SetStroke) -> Result<(u64, String)> {
        let label = crate::editing::step_name(&x.label, tx_later!("Stroke"));
        self.one_step(&label, |c| {
            let first = c.set_stroke(&v1::SetStroke { also: Vec::new(), label: label.clone(), ..x.clone() })?;
            for a in &x.also {
                c.set_stroke(&v1::SetStroke { item: a.item, id: a.id, fields_json: a.fields_json.clone(), label: label.clone(), also: Vec::new() })?;
            }
            Ok(first)
        })
    }

    /// RemoveStroke with also.
    pub(super) fn remove_strokes(&mut self, x: &v1::RemoveStroke) -> Result<(u64, String)> {
        let label = crate::editing::step_name(&x.label, tx_later!("Remove strokes"));
        self.one_step(&label, |c| {
            for (item, id) in std::iter::once((x.item, x.id)).chain(x.also.iter().map(|a| (a.item, a.id))) {
                c.remove_stroke(&v1::RemoveStroke { item, id, label: label.clone(), also: Vec::new() })?;
            }
            Ok((0, String::new()))
        })
    }

    /// ImportLut with look_of: the LUT copied in, then the corrections' look.
    pub(super) fn import_look(&mut self, x: &v1::ImportLut) -> Result<(u64, String)> {
        ensure!(!x.viewing, tx!("a LUT copied in is a look or the viewing LUT, not both"));
        // Refused before anything is copied: what cannot take a look.
        for &t in &x.look_of {
            self.correction(t)?;
        }
        let (_, said) = self.import_lut(&v1::ImportLut { look_of: Vec::new(), ..x.clone() })?;
        let name = serde_json::from_str::<Value>(&said)?["name"].as_str().unwrap_or_default().to_string();
        self.sub(K::SetCorrection(v1::SetCorrection { targets: x.look_of.clone(), correction_json: json!({"look": name}).to_string(), replace: false, label: text::tr(tx_later!("Color look")) }))?;
        Ok((0, said))
    }

    /// AddTitle with cut_in.
    pub(super) fn add_title_cut_in(&mut self, x: &v1::AddTitle) -> Result<(u64, String)> {
        let label = if x.label.is_empty() { tx!("new title {name}", name = x.name).shown() } else { x.label.clone() };
        self.one_step(&label, |c| {
            let (clip, _) = c.sub(K::AddTitle(v1::AddTitle { cut_in: false, ..x.clone() }))?;
            let (_, said) = c.cut_title_in(&v1::CutTitleIn { clip })?;
            Ok((clip, said))
        })
    }

    /// SegmentAt with no source: an automatic mask made, these clicks its first.
    pub(super) fn segment_new(&mut self, x: &v1::SegmentAt) -> Result<(u64, String)> {
        crate::automask::allowed()?;
        let label = crate::editing::step_name(&x.label, tx_later!("Automatic mask"));
        self.one_step(&label, |c| {
            let (source, _) = c.add_matte_source(&v1::AddMatteSource { item: x.item, source_json: json!({"kind": "auto"}).to_string(), at: -1, label: label.clone() })?;
            c.segment_at(&v1::SegmentAt { source: source as u32, label: label.clone(), ..x.clone() })
        })
    }

    /// StartPass's correct_json: the track's sample on the pass's first frame put there,
    /// one undo step; the place, for the pass to start from.
    pub(super) fn correct_track(&mut self, track: u64, frame: i64, correct_json: &str) -> Result<(f64, f64)> {
        let at: Vec<f64> = serde_json::from_str(correct_json).map_err(|e| anyhow!(tx!("correct_json is [x, y]: {e}")))?;
        ensure!(at.len() == 2 && at.iter().all(|v| v.is_finite()), tx!("correct_json is [x, y], shares of the picture"));
        {
            let p = self.editing.model()?;
            let a = p.annotations.get(&track).ok_or_else(|| anyhow!(tx!("no track {track}")))?;
            ensure!(a.kind == timeline::tracks::POINT, tx!("track {track} is not a point track: only a point is put right by hand"));
        }
        let samples = corrected(self.track_samples(track)?, frame, at[0], at[1]);
        self.sub(K::SetProperty(v1::SetProperty { target: track, key: timeline::tracks::SAMPLES.into(), value_json: json!(samples).to_string(), remove: false }))?;
        Ok((at[0], at[1]))
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_color_clip_is_named_after_its_color() {
        assert_eq!(color_name(&json!({"kind": "solid", "stops": [{"colour": "#000000", "at": 0}]})), "Black");
        assert_eq!(color_name(&json!({"kind": "solid", "stops": [{"colour": "#FFFFFF", "at": 0}]})), "White");
        assert_eq!(color_name(&json!({"stops": [{"colour": "#C02010", "at": 0}]})), "#c02010");
        assert_eq!(color_name(&json!({"kind": "linear", "stops": [{"colour": "#000000", "at": 0}, {"colour": "#ffffff", "at": 1}]})), "Gradient");
        assert_eq!(color_name(&json!({})), "Black");
    }

    #[test]
    fn a_name_taken_is_numbered() {
        let taken = ["Black", "Black 2", "Gray"].iter().map(|s| s.to_string()).collect();
        assert_eq!(numbered("Black", &taken), "Black 3");
        assert_eq!(numbered("Gray", &taken), "Gray 2");
        assert_eq!(numbered("White", &taken), "White");
    }

    fn track(id: u64, label: &str, items: &[(i64, i64)]) -> Value {
        let kind = if label.starts_with('V') { "Video" } else { "Audio" };
        json!({"id": id, "kind": kind, "label": label, "items": items.iter().map(|(s, d)| json!({"start": s, "dur": d})).collect::<Vec<_>>()})
    }

    #[test]
    fn the_first_free_picture_track_above() {
        let tracks = vec![track(3, "V3", &[]), track(1, "V1", &[(0, 100)]), track(2, "V2", &[(50, 100)]), track(9, "A1", &[])];
        // Above V1: V2 is busy over 60..90, V3 is free.
        assert_eq!(free_above(&tracks, 1, 60, 30), Some(3));
        // V2 is free before its item starts.
        assert_eq!(free_above(&tracks, 1, 0, 50), Some(2));
        // A track not named: above the lowest.
        assert_eq!(free_above(&tracks, 0, 0, 50), Some(2));
        // Above the top one: none.
        assert_eq!(free_above(&tracks, 3, 0, 50), None);
        // A sound track is never where a picture goes.
        assert_eq!(free_above(&[track(9, "A1", &[])], 0, 0, 50), None);
    }

    #[test]
    fn an_effect_goes_at_the_end_until_there_is_no_room() {
        let fx = with_effect(&json!([{"effect": "blur"}]), "mosaic").unwrap();
        assert_eq!(fx, json!([{"effect": "blur"}, {"effect": "mosaic"}]));
        assert_eq!(with_effect(&Value::Null, "blur").unwrap(), json!([{"effect": "blur"}]));
        let full = Value::Array(vec![json!({"effect": "blur"}); MAX_EFFECTS]);
        assert!(with_effect(&full, "blur").unwrap_err().to_string().contains("at most"));
    }

    #[test]
    fn a_flip_is_turned_over_one_way() {
        assert_eq!(flipped(&json!([false, false]), "horizontal").unwrap(), json!([true, false]));
        assert_eq!(flipped(&json!([true, false]), "horizontal").unwrap(), json!([false, false]));
        assert_eq!(flipped(&json!([true, false]), "vertical").unwrap(), json!([true, true]));
        assert!(flipped(&json!([false, false]), "sideways").is_err());
    }

    #[test]
    fn a_sample_put_right_replaces_the_one_on_its_frame() {
        let s = corrected(vec![vec![10.0, 0.1, 0.1, 0.8], vec![12.0, 0.3, 0.3, 0.9], vec![11.0, 0.2, 0.2, 0.7]], 11, 0.5, 0.6);
        assert_eq!(s, vec![vec![10.0, 0.1, 0.1, 0.8], vec![11.0, 0.5, 0.6, 1.0], vec![12.0, 0.3, 0.3, 0.9]]);
        assert_eq!(corrected(Vec::new(), 4, 0.5, 0.5), vec![vec![4.0, 0.5, 0.5, 1.0]]);
    }

    #[test]
    fn the_kinds_made() {
        assert_eq!(kind_words("bars").unwrap(), "bars and tone");
        assert!(kind_words("colour").is_err());
    }
}
