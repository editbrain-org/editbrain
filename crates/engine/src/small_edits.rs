//! Small jobs that are one command each: an item's settings read in groups and pasted
//! onto other items (GetItemSettings, PasteSettings), a delivery matte over a sequence
//! (DeliveryMatte), a key added with its screen's color found (AddKey), a keyed item's
//! despill (SetDespill), and many clips' input color from a LUT file (SetClipColour
//! with lut_file).

use text::{tx, tx_later};
use std::collections::BTreeMap;

use anyhow::{Context, Result, anyhow, bail, ensure};
use api::v1::{self, command::Kind as K};
use serde_json::{Map, Value, json};
use timeline::TrackKind;

use super::Controller;

const GAIN: &str = "editbrain.gain";
const PAN: &str = "editbrain.pan";

/// A picture's groups of settings, each with the compositing settings in it.
const PICTURE_GROUPS: [(&str, &[&str]); 5] = [
    ("transform", &["position", "scale", "rotation", "anchor", "flip", "crop"]),
    ("mask", &["mask_shape", "mask_centre", "mask_size", "mask_feather", "mask_invert"]),
    (
        "frame",
        &["corner_radius", "border", "border_width", "border_colour", "border_opacity", "border_place", "shadow", "shadow_colour", "shadow_opacity", "shadow_distance", "shadow_angle", "shadow_softness"],
    ),
    ("effects", &["effects"]),
    ("compositing", &["opacity", "blend", "alpha"]),
];
/// Every group, in the order they are said.
const GROUPS: [&str; 7] = ["transform", "mask", "frame", "effects", "compositing", "correction", "sound"];

/// The aspects a delivery matte is offered in.
const ASPECTS: [&str; 6] = ["2.39", "1.85", "4:3", "9:16", "4:5", "1:1"];

/// A picture's compositing settings as its groups.
fn picture_groups(compositing: &Value) -> Map<String, Value> {
    PICTURE_GROUPS.iter().map(|(g, keys)| (g.to_string(), Value::Object(keys.iter().map(|k| (k.to_string(), compositing[*k].clone())).collect()))).collect()
}

/// The groups to paste: those asked for (all the copy holds when none is), in the order
/// they are said; one that is no group is refused.
fn groups_to_paste(asked: &[String], copy: &Map<String, Value>) -> Result<Vec<&'static str>> {
    if let Some(g) = asked.iter().find(|g| !GROUPS.contains(&g.as_str())) {
        bail!(tx!("no settings {g:?}: {groups}", groups = GROUPS.join(", ")));
    }
    Ok(GROUPS.iter().copied().filter(|g| copy.contains_key(*g) && (asked.is_empty() || asked.iter().any(|a| a == g))).collect())
}

/// "2.39" or "4:3" as width over height.
fn aspect_of(aspect: &str) -> Result<f64> {
    ensure!(ASPECTS.contains(&aspect), tx!("a matte's aspect is one of {aspects}", aspects = ASPECTS.join(", ")));
    Ok(match aspect.split_once(':') {
        Some((w, h)) => w.parse::<f64>()? / h.parse::<f64>()?,
        None => aspect.parse()?,
    })
}

/// The name a new title gets: "Title <n>", the first number no clip has.
fn title_name(taken: &std::collections::BTreeSet<String>) -> String {
    (1..).map(|n| tx!("Title {n}").shown()).find(|n| !taken.contains(n)).unwrap_or_default()
}

/// Eight boxes round a canvas's edges: its corners and the middle of each side.
fn edge_boxes(w: f32, h: f32) -> Vec<[f32; 4]> {
    let (side, inset) = (40.0, 12.0);
    let xs = [inset, (w - side) / 2.0, w - side - inset];
    let ys = [inset, (h - side) / 2.0, h - side - inset];
    let mut out = Vec::new();
    for (j, y) in ys.iter().enumerate() {
        for (i, x) in xs.iter().enumerate() {
            if !(i == 1 && j == 1) {
                out.push([*x, *y, x + side, y + side]);
            }
        }
    }
    out
}

/// How much like a screen a color is: its chroma, as the keyer measures it; None for
/// one that is no green or blue.
fn screen_strength(c: [f64; 3]) -> Option<f64> {
    if c[1].max(c[2]) <= c[0] {
        return None;
    }
    let y = 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2];
    Some(((c[2] - y) / 1.8556).powi(2) + ((c[0] - y) / 1.5748).powi(2))
}

/// The channel a despill of a key of `colour` holds down: its strongest.
fn despill_channel(c: [f64; 3]) -> u8 {
    if c[1] >= c[0] && c[1] >= c[2] {
        1
    } else if c[2] >= c[0] {
        2
    } else {
        0
    }
}

impl Controller {
    /// GetItemSettings.
    pub(super) fn item_settings(&mut self, item: u64) -> Result<Value> {
        self.editing.ensure_named(&item.to_string(), false)?;
        let p = self.editing.playing()?;
        let (t, it) = p.item(item).map_err(|_| anyhow!(tx!("{item} is not an item of a sequence")))?;
        let kind = t.kind;
        let clip = match &it.source {
            timeline::Source::Clip { clip, .. } => Some(*clip),
            _ => None,
        };
        let props = serde_json::to_value(&it.props)?;
        let name = clip.and_then(|c| self.object_props(c).ok()).and_then(|p| p["editbrain.name"].as_str().map(str::to_owned)).unwrap_or_else(|| "the item".into());
        let (kind, groups) = match kind {
            TrackKind::Audio => ("Audio", json!({"sound": {GAIN: props[GAIN], PAN: props[PAN]}})),
            TrackKind::Video => {
                let mut groups = picture_groups(&self.compositing(item)?["compositing"]);
                groups.insert("correction".into(), self.correction(item)?["correction"].clone());
                ("Video", Value::Object(groups))
            }
            _ => bail!(tx!("item {item} is a caption: it has no settings to copy")),
        };
        Ok(json!({"item": item, "kind": kind, "name": name, "groups": groups}))
    }

    /// PasteSettings.
    pub(super) fn paste_settings(&mut self, x: &v1::PasteSettings) -> Result<(u64, String)> {
        let copy: Value = serde_json::from_str(&x.settings_json).context(tx!("settings_json must be JSON"))?;
        let copy = copy.as_object().ok_or_else(|| anyhow!(tx!("settings_json is the groups GetItemSettings gave")))?.clone();
        let groups = groups_to_paste(&x.groups, &copy)?;
        ensure!(!x.items.is_empty(), tx!("name the items to paste onto"));
        self.editing.ensure_named(&x.items.iter().map(u64::to_string).collect::<Vec<_>>().join(" "), true)?;
        let (mut pics, mut sounds) = (Vec::new(), Vec::new());
        {
            let p = self.editing.playing()?;
            for &i in &x.items {
                match p.item(i).map_err(|_| anyhow!(tx!("{i} is not an item of a sequence")))?.0.kind {
                    TrackKind::Video => pics.push(i),
                    TrackKind::Audio => sounds.push(i),
                    _ => {}
                }
            }
        }
        let label = &text::tr(tx_later!("Paste settings"));
        let (changed, notes) = self.one_step(label, |c| {
            let mut changed = std::collections::BTreeSet::new();
            let mut notes: Vec<String> = Vec::new();
            let mut settings = Map::new();
            for (g, _) in PICTURE_GROUPS {
                if let (true, Some(Value::Object(m))) = (groups.contains(&g), copy.get(g)) {
                    settings.extend(m.clone());
                }
            }
            if !settings.is_empty() && !pics.is_empty() {
                c.sub(K::SetCompositing(v1::SetCompositing { targets: pics.clone(), compositing_json: Value::Object(settings).to_string(), replace: false, label: label.into(), ..Default::default() }))?;
                changed.extend(pics.iter().copied());
            }
            if groups.contains(&"correction") && !pics.is_empty() {
                let mut corr = copy["correction"].clone();
                let set = |c: &mut Self, corr: &Value| c.sub(K::SetCorrection(v1::SetCorrection { targets: pics.clone(), correction_json: corr.to_string(), replace: true, label: label.into() }));
                if let Err(e) = set(c, &corr) {
                    // A look in another library: pasted without it.
                    if corr.get("look").is_none_or(|l| l.is_null() || l == "") {
                        return Err(e);
                    }
                    corr["look"] = Value::Null;
                    set(c, &corr)?;
                    notes.push("the look LUT left off: it isn't in every item's library".into());
                }
                changed.extend(pics.iter().copied());
            }
            if groups.contains(&"sound") && !sounds.is_empty() {
                for &t in &sounds {
                    for key in [GAIN, PAN] {
                        let v = &copy["sound"][key];
                        c.sub(K::SetProperty(v1::SetProperty { target: t, key: key.into(), value_json: v.to_string(), remove: v.is_null() }))?;
                    }
                }
                changed.extend(sounds.iter().copied());
            }
            Ok((changed.len(), notes))
        })?;
        Ok((0, json!({"changed": changed, "groups": groups, "notes": notes}).to_string()))
    }

    /// DeliveryMatte.
    pub(super) fn delivery_matte(&mut self, x: &v1::DeliveryMatte) -> Result<(u64, String)> {
        let seq = if x.sequence != 0 { x.sequence } else { self.monitor_of(v1::MonitorRole::Record).sequence };
        ensure!(seq != 0, tx!("load a sequence in the record monitor"));
        self.editing.ensure_named(&seq.to_string(), true)?;
        let tl = self.timeline_json(seq, 0, i64::MAX, &[])?;
        let tracks = tl["tracks"].as_array().cloned().unwrap_or_default();
        // The mattes cut in: (track, item, start, dur).
        let have: Vec<(u64, u64, i64, i64)> = tracks
            .iter()
            .flat_map(|t| t["items"].as_array().into_iter().flatten().map(move |it| (t, it)))
            .filter(|(_, it)| it["props"]["editbrain.title"].get("matte").is_some())
            .map(|(t, it)| (t["id"].as_u64().unwrap_or(0), it["id"].as_u64().unwrap_or(0), it["start"].as_i64().unwrap_or(0), it["dur"].as_i64().unwrap_or(0)))
            .collect();
        if x.aspect.is_empty() {
            ensure!(!have.is_empty(), tx!("the sequence has no delivery matte"));
            let label = &text::tr(tx_later!("Remove delivery matte"));
            self.one_step(label, |c| {
                for (track, _, start, dur) in &have {
                    c.sub(K::Lift(v1::Lift { track: *track, from: *start, to: start + dur, label: label.into(), ..Default::default() }))?;
                }
                Ok(())
            })?;
            return Ok((0, json!({"sequence": seq, "item": 0, "clip": 0, "aspect": "", "made": false}).to_string()));
        }
        let spec = json!({"matte": {"aspect": aspect_of(&x.aspect)?}});
        if !have.is_empty() {
            let targets: Vec<u64> = have.iter().map(|h| h.1).collect();
            self.sub(K::SetTitle(v1::SetTitle { targets: targets.clone(), changes_json: spec.to_string(), label: tx!("Delivery matte {aspect}", aspect = x.aspect).shown() }))?;
            return Ok((0, json!({"sequence": seq, "item": targets[0], "clip": 0, "aspect": x.aspect, "made": false}).to_string()));
        }
        let end = tracks.iter().filter_map(|t| t["end"].as_i64()).max().unwrap_or(0);
        ensure!(end > 0, tx!("the sequence is empty: cut something in first"));
        let rate = self.editing.model()?.sequence(seq)?.rate;
        let (aspect, bin) = (x.aspect.clone(), x.bin);
        let (clip, item) = self.one_step(&tx!("Delivery matte {aspect}").shown(), |c| {
            let (clip, _) = c.sub(K::AddTitle(v1::AddTitle { name: format!("Matte {aspect}"), title_json: spec.to_string(), length: end, rate_num: rate.0, rate_den: rate.1, ..Default::default() }))?;
            if bin != 0 {
                c.put_in_bin(&v1::PutInBin { bin, ids: vec![clip], ..Default::default() })?;
            }
            let (track, _) = c.sub(K::AddTrack(v1::AddTrack { sequence: seq, kind: v1::TrackKind::Video as i32, name: String::new(), number: 0, close_gaps: false, ..Default::default() }))?;
            let edit = json!({"kind": "overwrite", "sequence": seq, "clip": clip, "tracks": ["V1"], "source_in": 0, "dur": end, "at": 0, "patch": {"V1": track}, "precision": null, "props": {}, "unpatched": null});
            let (_, said) = c.sub(K::EditSource(v1::EditSource { edit_json: edit.to_string(), label: text::tr(tx_later!("Delivery matte")), rules: Some(v1::EditRules::default()) }))?;
            let said: Value = serde_json::from_str(&said)?;
            Ok((clip, said["source"]["placed"][0]["item"].as_u64().unwrap_or(0)))
        })?;
        Ok((item, json!({"sequence": seq, "item": item, "clip": clip, "aspect": x.aspect, "made": true}).to_string()))
    }

    /// NewTitle.
    pub(super) fn new_title(&mut self, x: &v1::NewTitle) -> Result<(u64, String)> {
        if x.bin != 0 {
            self.bin_must_be(x.bin)?;
        }
        let taken: std::collections::BTreeSet<String> = self.every_clip()?.iter().filter_map(|o| o["props"]["editbrain.name"].as_str().map(str::to_owned)).collect();
        let name = title_name(&taken);
        let spec = match &x.text {
            Some(t) => json!({"text": t}),
            None => json!({}),
        };
        let rec = self.monitor_of(v1::MonitorRole::Record);
        let bin = x.bin;
        if !x.cut_in || rec.sequence == 0 {
            let (clip, _) = self.one_step(&text::tr(tx_later!("new title")), |c| {
                let made = c.sub(K::AddTitle(v1::AddTitle { name: name.clone(), title_json: spec.to_string(), ..Default::default() }))?;
                if bin != 0 {
                    c.put_in_bin(&v1::PutInBin { bin, ids: vec![made.0], ..Default::default() })?;
                }
                Ok(made)
            })?;
            return Ok((clip, json!({"clip": clip, "name": name, "item": 0, "track": 0, "at": 0, "dur": 0}).to_string()));
        }
        let seq = rec.sequence;
        let rate = self.editing.model()?.sequence(seq)?.rate;
        let frame = rec.frame_flicks.max(1);
        let at = rec.frame * frame;
        let dur = (5.0 * rate.0 as f64 / rate.1 as f64).round() as i64 * frame;
        let called = name.clone();
        let (clip, item, track) = self.one_step(&tx!("New title {name}").shown(), |c| {
            let (clip, _) = c.sub(K::AddTitle(v1::AddTitle { name: called.clone(), title_json: spec.to_string(), length: dur, rate_num: rate.0, rate_den: rate.1, ..Default::default() }))?;
            if bin != 0 {
                c.put_in_bin(&v1::PutInBin { bin, ids: vec![clip], ..Default::default() })?;
            }
            // The track above the highest with picture there; one added if there is none.
            let tl = c.timeline_json(seq, at, at + dur, &[])?;
            let video: Vec<&Value> = tl["tracks"].as_array().into_iter().flatten().filter(|t| t["kind"].as_str().is_some_and(|k| k.eq_ignore_ascii_case("video"))).collect();
            let busy = |t: &Value| t["items"].as_array().into_iter().flatten().any(|it| it["start"].as_i64().unwrap_or(0) < at + dur && at < it["start"].as_i64().unwrap_or(0) + it["dur"].as_i64().unwrap_or(0));
            let above = video.iter().rposition(|t| busy(t)).map_or(0, |k| k + 1);
            let track = match video.get(above) {
                Some(t) => t["id"].as_u64().unwrap_or(0),
                None => {
                    let number = video.iter().filter_map(|t| t["number"].as_u64()).max().unwrap_or(0) + 1;
                    c.sub(K::AddTrack(v1::AddTrack { sequence: seq, kind: v1::TrackKind::Video as i32, name: format!("V{number}"), number: 0, close_gaps: false, ..Default::default() }))?.0
                }
            };
            let edit = json!({"kind": "overwrite", "sequence": seq, "clip": clip, "tracks": ["V1"], "source_in": 0, "dur": dur, "at": at, "patch": {"V1": track}, "precision": null, "props": {}, "unpatched": null});
            let (_, said) = c.sub(K::EditSource(v1::EditSource { edit_json: edit.to_string(), label: text::tr(tx_later!("Title")), rules: Some(v1::EditRules::default()) }))?;
            let said: Value = serde_json::from_str(&said)?;
            Ok((clip, said["source"]["placed"][0]["item"].as_u64().unwrap_or(0), track))
        })?;
        Ok((clip, json!({"clip": clip, "name": name, "item": item, "track": track, "at": at, "dur": dur}).to_string()))
    }

    /// The box round the canvas's edges that looks most like a screen, for item `item`
    /// (which has a key) on the active monitor.
    fn screen_box(&mut self, item: u64) -> Result<Option<[f32; 4]>> {
        let canvas = &self.compositing(item)?["canvas"];
        let (w, h) = (canvas[0].as_f64().unwrap_or(0.0) as f32, canvas[1].as_f64().unwrap_or(0.0) as f32);
        ensure!(w > 0.0 && h > 0.0, tx!("the item is not showing on the monitor"));
        let mut best: Option<(f64, [f32; 4])> = None;
        for b in edge_boxes(w, h) {
            // Off the picture, or transparent there: not a box to read.
            let Ok((_, said)) = self.pick_key_colour(&v1::PickKeyColour { item, source: 0, monitor: 0, x0: b[0], y0: b[1], x1: b[2], y1: b[3], label: String::new() }) else { continue };
            let said: Value = serde_json::from_str(&said)?;
            let c = [0, 1, 2].map(|k| said["colour"][k].as_f64().unwrap_or(0.0));
            if let Some(s) = screen_strength(c)
                && best.is_none_or(|(most, _)| s > most)
            {
                best = Some((s, b));
            }
        }
        Ok(best.map(|(_, b)| b))
    }

    /// AddKey.
    pub(super) fn add_key(&mut self, x: &v1::AddKey) -> Result<(u64, String)> {
        ensure!(matches!(x.keyer.as_str(), "chroma" | "luma" | "difference"), tx!("a key is \"chroma\", \"luma\" or \"difference\", not {keyer:?}", keyer = x.keyer));
        let (source, _) = self.add_matte_source(&v1::AddMatteSource { item: x.item, source_json: json!({"kind": "key", "keyer": x.keyer}).to_string(), at: -1, label: text::tr(match x.keyer.as_str() {
            "chroma" => tx_later!("Add a chroma key"),
            "luma" => tx_later!("Add a luma key"),
            _ => tx_later!("Add a difference key"),
        }) })?;
        let mut said = json!({"source": source, "colour": null, "box": null, "note": ""});
        if x.keyer == "chroma" {
            let found = self.screen_box(x.item).and_then(|b| match b {
                Some(b) => {
                    let pick = v1::PickKeyColour { item: x.item, source: source as u32, monitor: 0, x0: b[0], y0: b[1], x1: b[2], y1: b[3], label: text::tr(tx_later!("Pick the screen's color")) };
                    let got: Value = serde_json::from_str(&self.pick_key_colour(&pick)?.1)?;
                    Ok(Some((got["colour"].clone(), b)))
                }
                None => Ok(None),
            });
            match found {
                Ok(Some((colour, b))) => {
                    said["colour"] = colour;
                    said["box"] = json!(b);
                }
                Ok(None) => {}
                Err(e) => said["note"] = format!("{e:#}").into(),
            }
        }
        Ok((source, said.to_string()))
    }

    /// SetDespill.
    pub(super) fn set_despill(&mut self, x: &v1::SetDespill) -> Result<(u64, String)> {
        let fields: Map<String, Value> = if x.fields_json.trim().is_empty() { Map::new() } else { serde_json::from_str(&x.fields_json).context(tx!("fields_json must be a JSON object"))? };
        let mut fx: Vec<Value> = self.compositing(x.item)?["compositing"]["effects"].as_array().cloned().unwrap_or_default();
        let at = fx.iter().position(|e| e["effect"] == "despill");
        let is_on = at.is_some_and(|k| fx[k]["on"].as_bool().unwrap_or(true));
        let want = match (x.on, fields.is_empty()) {
            (Some(on), _) => on,
            (None, true) => !is_on,
            (None, false) => is_on,
        };
        let mut added = false;
        match at {
            None => {
                if !want || (x.on.is_none() && !fields.is_empty()) {
                    return Ok((0, json!({"on": false, "added": false, "despill": null}).to_string()));
                }
                let sources = self.get_matte(x.item)?["sources"].as_array().cloned().unwrap_or_default();
                let key = sources.iter().find(|s| s["kind"] == "key" && (x.source == 0 || s["id"].as_u64() == Some(x.source as u64))).ok_or_else(|| anyhow!(tx!("This item has no key: add one in the Keyer")))?;
                let c = match key["colour"].as_array() {
                    Some(c) if c.len() == 3 => [0, 1, 2].map(|k| c[k].as_f64().unwrap_or(0.0)),
                    _ => [0.0, 1.0, 0.0],
                };
                let mut new = json!({"effect": "despill", "on": true, "channel": despill_channel(c), "amount": 1.0, "method": 0});
                for (k, v) in &fields {
                    new[k] = v.clone();
                }
                fx.push(new);
                added = true;
            }
            Some(k) => {
                fx[k]["on"] = want.into();
                for (key, v) in &fields {
                    fx[k][key] = v.clone();
                }
            }
        }
        let label = match (x.label.is_empty(), x.on.is_none() && !fields.is_empty()) {
            (false, _) => x.label.clone(),
            (true, true) => text::tr(tx_later!("Despill")),
            (true, false) => text::tr(if want { tx_later!("Despill on") } else { tx_later!("Despill off") }),
        };
        self.sub(K::SetCompositing(v1::SetCompositing { targets: vec![x.item], compositing_json: json!({"effects": fx}).to_string(), replace: false, label, ..Default::default() }))?;
        let now = self.compositing(x.item)?["compositing"]["effects"].as_array().and_then(|l| l.iter().find(|e| e["effect"] == "despill").cloned());
        Ok((0, json!({"on": want, "added": added, "despill": now}).to_string()))
    }

    /// SetClipColour with a LUT file: the file into each clip's library, the clips of
    /// each name it got set together, one undo step.
    pub(super) fn set_clips_lut_file(&mut self, c: &v1::SetClipColour) -> Result<(u64, String)> {
        ensure!(!c.clips.is_empty(), tx!("SetClipColour needs clips"));
        let mut names: BTreeMap<String, Vec<u64>> = BTreeMap::new();
        for &clip in &c.clips {
            let takes = if c.gives.is_empty() { String::new() } else { self.lut_takes(clip)? };
            let (_, said) = self.import_lut(&v1::ImportLut { path: c.lut_file.clone(), clip, takes, gives: c.gives.clone(), ..Default::default() })?;
            let said: Value = serde_json::from_str(&said)?;
            names.entry(said["name"].as_str().unwrap_or_default().to_string()).or_default().push(clip);
        }
        let label = crate::editing::step_name(&c.label, tx_later!("color"));
        self.one_step(&label, |s| {
            for (name, group) in &names {
                s.set_clip_colour(&v1::SetClipColour { clips: group.clone(), input: format!("lut:{name}"), label: label.clone(), ..Default::default() })?;
            }
            Ok(())
        })?;
        Ok((0, self.clip_colour(c.clips[0])?.to_string()))
    }

    /// What an input LUT of a clip takes, for what is kept of it: its camera's log
    /// ("" when what was detected is no log).
    pub(super) fn lut_takes(&mut self, clip: u64) -> Result<String> {
        let info = self.clip_colour(clip)?;
        let detected = info["detected"].as_str().unwrap_or_default();
        let log = info["spaces"].as_array().into_iter().flatten().any(|s| s["id"] == detected && s["log"] == true);
        Ok(if log { detected.to_string() } else { String::new() })
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn the_groups_pasted_are_those_asked_for_that_the_copy_holds() {
        let copy: Map<String, Value> = serde_json::from_value(json!({"transform": {}, "correction": {}, "effects": {}})).unwrap();
        assert_eq!(groups_to_paste(&[], &copy).unwrap(), ["transform", "effects", "correction"]);
        assert_eq!(groups_to_paste(&["correction".into(), "sound".into(), "transform".into()], &copy).unwrap(), ["transform", "correction"]);
        assert!(groups_to_paste(&["colour".into()], &copy).unwrap_err().to_string().contains("no settings"));
    }

    #[test]
    fn a_picture_s_settings_in_their_groups() {
        let g = picture_groups(&json!({"position": [1, 2], "opacity": 0.5, "effects": [], "border": true}));
        assert_eq!(g["transform"]["position"], json!([1, 2]));
        assert_eq!(g["compositing"]["opacity"], json!(0.5));
        assert_eq!(g["frame"]["border"], json!(true));
        assert_eq!(g["effects"]["effects"], json!([]));
        assert_eq!(g.len(), 5);
    }

    #[test]
    fn a_new_title_s_name() {
        let taken = ["Title 1", "Title 2", "Title 4"].map(String::from).into();
        assert_eq!(title_name(&taken), "Title 3");
        assert_eq!(title_name(&Default::default()), "Title 1");
    }

    #[test]
    fn a_matte_s_aspect() {
        assert!((aspect_of("2.39").unwrap() - 2.39).abs() < 1e-9);
        assert!((aspect_of("9:16").unwrap() - 0.5625).abs() < 1e-9);
        assert!(aspect_of("3:1").is_err());
    }

    #[test]
    fn the_screen_is_the_strongest_green_or_blue_of_eight_boxes() {
        let b = edge_boxes(1920.0, 1080.0);
        assert_eq!(b.len(), 8);
        assert_eq!(b[0], [12.0, 12.0, 52.0, 52.0]);
        assert_eq!(b[7], [1868.0, 1028.0, 1908.0, 1068.0]);
        assert!(screen_strength([0.5, 0.4, 0.3]).is_none());
        assert!(screen_strength([0.1, 0.8, 0.1]).unwrap() > screen_strength([0.3, 0.5, 0.3]).unwrap());
        assert_eq!((despill_channel([0.1, 0.8, 0.1]), despill_channel([0.1, 0.2, 0.9]), despill_channel([0.9, 0.2, 0.1])), (1, 2, 0));
    }
}
