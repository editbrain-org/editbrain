//! A particle clip's settings changed by what a person does to them (ChangeParticles),
//! and what is under the playhead to change (GetParticlesHere): the rules that turn a
//! control's value into the clip's document (particles::PROP). A setting kept as a range
//! keeps its width when its middle is set; a simulated clip starts with a floor, a
//! bounce and friction; an emitter bound to a tracked point keeps the map from the
//! particle clip's frames to the shot's file frames; a burst goes on the frame shown; a
//! performed take replaces each control's keys over the frames it covered.

use text::tx;
use anyhow::{Context, Result, anyhow, bail, ensure};
use api::v1;
use serde_json::{Map, Value, json};

use super::Controller;

/// The settings that are numbers, by name.
const NUMBERS: [&str; 9] = ["rate", "life", "speed", "direction", "spread", "gravity", "wind", "size", "opacity"];
/// Those kept as [low, high]: a value sets their middle, the spread kept.
const RANGED: [&str; 3] = ["life", "speed", "size"];
/// How many particles a burst throws.
const BURST: i64 = 120;

fn number(v: &Value, what: &str) -> Result<f64> {
    v.as_f64().ok_or_else(|| anyhow!(tx!("{what} is a number")))
}

fn object<'a>(doc: &'a mut Value, key: &str) -> &'a mut Map<String, Value> {
    if !doc[key].is_object() {
        doc[key] = json!({});
    }
    doc[key].as_object_mut().expect("just made an object")
}

/// A take's moves ({control: {frame: value}}) put into the document's keys: each control
/// touched replaced over the frames the take covered, its other keys as they were.
fn merge_take(doc: &mut Value, take: &Map<String, Value>) -> Result<()> {
    for (name, moves) in take {
        let mut new: Vec<(i64, f64)> = Vec::new();
        for (frame, v) in moves.as_object().ok_or_else(|| anyhow!(tx!("a take's moves are {{frame: value}} for each control")))? {
            new.push((frame.parse().with_context(|| tx!("a take's frame is a whole number, not {frame:?}"))?, number(v, "a take's value")?));
        }
        let (Some(lo), Some(hi)) = (new.iter().map(|m| m.0).min(), new.iter().map(|m| m.0).max()) else { continue };
        let keys = object(doc, "keys");
        let mut kept: Vec<Value> = keys.get(name).and_then(Value::as_array).into_iter().flatten().filter(|k| !k["t"].as_i64().is_some_and(|t| lo <= t && t <= hi)).cloned().collect();
        kept.extend(new.iter().map(|(t, v)| json!({"t": t, "v": v})));
        kept.sort_by_key(|k| k["t"].as_i64().unwrap_or(0));
        keys.insert(name.clone(), Value::Array(kept));
    }
    Ok(())
}

/// A lane drawn ({frame: value}: the control's keys are these) or cleared (null).
fn set_lane(doc: &mut Value, name: &str, drawn: &Value) -> Result<()> {
    let keys = object(doc, "keys");
    match drawn {
        Value::Null => {
            keys.remove(name);
        }
        Value::Object(m) => {
            let mut ks: Vec<(i64, f64)> = Vec::new();
            for (frame, v) in m {
                ks.push((frame.parse().with_context(|| tx!("a lane's frame is a whole number, not {frame:?}"))?, number(v, "a lane's value")?));
            }
            ks.sort_by_key(|k| k.0);
            keys.insert(name.into(), ks.into_iter().map(|(t, v)| json!({"t": t, "v": v})).collect());
        }
        _ => bail!(tx!("a lane is {{frame: value}}, or null to clear it")),
    }
    Ok(())
}

/// A burst on frame `p`: one a frame, the frames in order.
fn burst(doc: &mut Value, p: i64, count: i64) {
    let mut bursts: Vec<(i64, i64)> = doc["bursts"].as_array().into_iter().flatten().filter_map(|b| Some((b[0].as_i64()?, b[1].as_i64().unwrap_or(BURST)))).filter(|b| b.0 != p).collect();
    bursts.push((p, count));
    bursts.sort();
    doc["bursts"] = bursts.into_iter().map(|(f, n)| json!([f, n])).collect();
}

/// The settings a form sets, put into the document. What needs the cut (a tracked
/// point's map, the frame shown) is not here.
fn apply(doc: &mut Value, changes: &Map<String, Value>) -> Result<()> {
    for (what, v) in changes {
        match what.as_str() {
            "from" => {
                let kind = v.as_str().ok_or_else(|| anyhow!(tx!("from is where the particles come from, by name")))?;
                object(doc, "emitter").insert("kind".into(), kind.into());
            }
            "where" => {
                let (x, y) = (number(&v[0], "where")?, number(&v[1], "where")?);
                let em = object(doc, "emitter");
                em.insert("x".into(), x.into());
                em.insert("y".into(), y.into());
                // A line's other end, until it is set.
                if em.get("kind").and_then(Value::as_str) == Some("line") {
                    em.entry("x2").or_insert(json!((x + 0.2).min(1.0)));
                    em.entry("y2").or_insert(json!(y));
                }
            }
            name if NUMBERS.contains(&name) => {
                let value = number(v, name)?;
                let range = doc[name].as_array().filter(|r| r.len() >= 2).and_then(|r| Some((r[0].as_f64()?, r[1].as_f64()?)));
                doc[name] = match range {
                    Some((lo, hi)) if RANGED.contains(&name) => {
                        let half = (hi - lo) / 2.0;
                        json!([(value - half).max(0.0), value + half])
                    }
                    _ => json!(value),
                };
            }
            "kind" => match v.as_str() {
                Some("sim") => {
                    if !doc["sim"].is_object() {
                        doc["sim"] = json!({"floor": 0.85, "bounce": 0.4, "friction": 0.2});
                    }
                }
                _ => {
                    if let Some(d) = doc.as_object_mut() {
                        d.remove("sim");
                    }
                }
            },
            "sim" => {
                let set = v.as_object().ok_or_else(|| anyhow!(tx!("sim is {{\"floor\", \"bounce\", \"repel\", \"attract\"}}")))?;
                let sim = object(doc, "sim");
                match set.get("floor") {
                    Some(Value::Null) => {
                        sim.remove("floor");
                    }
                    Some(f) => {
                        sim.insert("floor".into(), number(f, "a floor")?.into());
                    }
                    None => {}
                }
                if let Some(b) = set.get("bounce") {
                    sim.insert("bounce".into(), number(b, "a bounce")?.into());
                }
                for (key, start) in [("repel", json!({"radius": 0.015, "strength": 0.6})), ("attract", json!({"x": 0.5, "y": 0.5, "strength": 0.4}))] {
                    match set.get(key).and_then(Value::as_bool) {
                        Some(true) => {
                            sim.entry(key).or_insert(start);
                        }
                        Some(false) => {
                            sim.remove(key);
                        }
                        None => {}
                    }
                }
            }
            "spin" => {
                let s = number(v, "spin")?;
                if doc["sprite"].is_object() {
                    doc["sprite"]["spin"] = json!([s * 0.5, s * 1.5]);
                }
            }
            "tint" => {
                if doc["sprite"].is_object() {
                    doc["sprite"]["tint"] = v.as_bool().unwrap_or(false).into();
                }
            }
            "react" => {
                let set = v.as_object().ok_or_else(|| anyhow!(tx!("react is {{name: value}}")))?;
                let react = object(doc, "react");
                for (k, v) in set {
                    react.insert(k.clone(), v.clone());
                }
            }
            "colour" | "shape" | "blend" => doc[what] = v.clone(),
            "next_seed" => doc["seed"] = (doc["seed"].as_i64().unwrap_or(1) + 1).into(),
            "take" => merge_take(doc, v.as_object().ok_or_else(|| anyhow!(tx!("take is {{control: {{frame: value}}}}")))?)?,
            "lane" => {
                for (name, drawn) in v.as_object().ok_or_else(|| anyhow!(tx!("lane is {{control: {{frame: value}} or null}}")))? {
                    set_lane(doc, name, drawn)?;
                }
            }
            "track" | "burst" => {}
            other => bail!(tx!("no particle setting {other:?}")),
        }
    }
    Ok(())
}

impl Controller {
    /// The particle clip's item under the record playhead (or `item`) with the picture
    /// under it there that is no particle clip: (the particle item, the shot's item and
    /// the time looked at).
    fn particles_and_shot(&mut self, item: u64) -> Result<(super::particle_glue::Found, Option<(u64, i64)>)> {
        let found = self.particle_item(item)?;
        let rec = self.monitor_of(v1::MonitorRole::Record);
        let at = rec.frame * found.frame;
        let tl = self.timeline_json(found.sequence, at, at + 1, &[])?;
        let mut video: Vec<&Value> = tl["tracks"].as_array().into_iter().flatten().filter(|t| t["kind"].as_str().is_some_and(|k| k.eq_ignore_ascii_case("video"))).collect();
        video.sort_by_key(|t| std::cmp::Reverse(t["number"].as_u64().unwrap_or(0)));
        let here: Vec<(u64, u64)> = video
            .iter()
            .flat_map(|t| t["items"].as_array().into_iter().flatten())
            .filter(|it| it["start"].as_i64().unwrap_or(0) <= at && at < it["start"].as_i64().unwrap_or(0) + it["dur"].as_i64().unwrap_or(0))
            .filter_map(|it| Some((it["id"].as_u64()?, it["source"]["Clip"]["clip"].as_u64()?)))
            .collect();
        let mut shot = None;
        if let Some(k) = here.iter().position(|(id, _)| *id == found.item) {
            for (id, clip) in &here[k + 1..] {
                if !self.object_props(*clip)?[particles::PROP].is_object() {
                    shot = Some((*id, at));
                    break;
                }
            }
        }
        Ok((found, shot))
    }

    /// The tracked points of the clip whose file plays in the shot: (the clip, [(id, name)]).
    fn shot_points(&mut self, shot: u64, at: i64) -> Result<(u64, Vec<(u64, String)>)> {
        let played = self.playing_json(&v1::GetPlaying { item: shot, at: Some(at), ..Default::default() })?;
        let clip = played["played"]["clip"].as_u64().unwrap_or(0);
        let p = self.editing.model()?;
        let points = p
            .annotations
            .values()
            .filter(|a| a.target == clip && a.kind == "track.point")
            .map(|a| {
                let name = match a.props.get("editbrain.name") {
                    Some(timeline::Value::Text(t)) => t.clone(),
                    _ => format!("Point {}", a.id),
                };
                (a.id, name)
            })
            .collect();
        Ok((clip, points))
    }

    /// GetParticlesHere's answer.
    pub(super) fn particles_here(&mut self, q: &v1::GetParticlesHere) -> Result<Value> {
        let nothing = json!({"clip": 0, "item": 0, "name": "", "doc": null, "frame": 0, "shot": null});
        let rec = self.monitor_of(v1::MonitorRole::Record);
        if rec.sequence != 0 || q.item != 0 {
            match self.particles_and_shot(q.item) {
                Ok((f, shot)) => {
                    let shot = match shot {
                        Some((id, at)) => {
                            let (clip, points) = self.shot_points(id, at)?;
                            json!({"item": id, "clip": clip, "tracks": points.into_iter().map(|(id, name)| json!({"id": id, "name": name})).collect::<Vec<_>>()})
                        }
                        None => Value::Null,
                    };
                    let frame = ((rec.frame * f.frame - f.start + f.source_in) as f64 / f.frame as f64).round() as i64;
                    return Ok(json!({"clip": f.clip, "item": f.item, "name": f.name, "doc": f.doc, "frame": frame, "start": f.start, "dur": f.dur, "source_in": f.source_in, "shot": shot}));
                }
                Err(e) if q.item != 0 => return Err(e),
                Err(_) => {}
            }
        }
        // None in the cut there: a particle clip in the source monitor.
        let src = self.monitor_of(v1::MonitorRole::Source).clip;
        if src != 0 {
            let mut props = self.object_props(src)?;
            if props[particles::PROP].is_object() {
                let name = props["editbrain.name"].as_str().filter(|n| !n.is_empty()).unwrap_or("Particles").to_string();
                return Ok(json!({"clip": src, "item": 0, "name": name, "doc": props[particles::PROP].take(), "frame": 0, "shot": null}));
            }
        }
        Ok(nothing)
    }

    /// ChangeParticles.
    pub(super) fn change_particles(&mut self, x: &v1::ChangeParticles) -> Result<(u64, String)> {
        let changes: Map<String, Value> = serde_json::from_str(&x.changes_json).context(tx!("changes_json must be a JSON object"))?;
        let in_cut = changes.contains_key("burst") || changes.get("from").and_then(Value::as_str) == Some("track") || changes.contains_key("track");
        let (clip, mut doc, here) = if in_cut || x.clip == 0 {
            let (f, shot) = self.particles_and_shot(x.item)?;
            ensure!(x.clip == 0 || x.clip == f.clip, tx!("clip {clip} is not the particle clip there", clip = x.clip));
            (f.clip, f.doc.clone(), Some((f, shot)))
        } else {
            (x.clip, self.particles_doc(x.clip)?, None)
        };
        apply(&mut doc, &changes)?;
        if let Some((f, shot)) = &here {
            if changes.contains_key("burst") {
                let rec = self.monitor_of(v1::MonitorRole::Record);
                let p = ((rec.frame * f.frame - f.start + f.source_in) as f64 / f.frame as f64).round() as i64;
                let count = changes["burst"].as_i64().filter(|n| *n > 0).unwrap_or(BURST);
                burst(&mut doc, p, count);
            }
            let bind = changes.get("from").and_then(Value::as_str) == Some("track") || changes.contains_key("track");
            if bind {
                let track = changes.get("track").and_then(Value::as_u64).or_else(|| doc["emitter"]["track"].as_u64()).unwrap_or(0);
                // The file frame of the shot playing where the particle clip's frame 0 and
                // its frame 1000 do: the map is a line through the two.
                let zero = f.start - f.source_in;
                let map = match shot {
                    Some((shot, _)) if track != 0 => {
                        let times = self.item_times_json(&v1::GetItemTimes { item: *shot, at: vec![zero, zero + f.frame * 1000], ..Default::default() })?;
                        match (times["file_at"][0].as_f64(), times["file_at"][1].as_f64()) {
                            (Some(a), Some(b)) => Some([a, (b - a) / 1000.0]),
                            _ => None,
                        }
                    }
                    _ => None,
                };
                let Some(map) = map else { bail!(tx!("track a point in the shot under the particle clip first")) };
                let em = object(&mut doc, "emitter");
                em.insert("kind".into(), "track".into());
                em.insert("track".into(), track.into());
                em.insert("map".into(), json!(map));
                em.entry("offset").or_insert(json!([0.0, 0.0]));
                em.remove("samples");
            }
        }
        self.set_particles(clip, &doc)?;
        Ok((0, json!({"clip": clip, "doc": doc}).to_string()))
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn changed(doc: Value, changes: Value) -> Value {
        let mut doc = doc;
        apply(&mut doc, changes.as_object().unwrap()).unwrap();
        doc
    }

    #[test]
    fn a_range_keeps_its_width_and_a_number_is_set() {
        let d = changed(json!({"life": [1.0, 3.0], "rate": 10, "size": [0.01, 0.02]}), json!({"life": 5, "rate": 200, "size": 0.001}));
        assert_eq!(d["life"], json!([4.0, 6.0]));
        assert_eq!(d["rate"], json!(200.0));
        // Never under nothing.
        assert_eq!(d["size"][0], json!(0.0));
        assert!((d["size"][1].as_f64().unwrap() - 0.006).abs() < 1e-12);
        assert_eq!(changed(json!({"life": 2}), json!({"life": 5}))["life"], json!(5.0));
    }

    #[test]
    fn a_simulated_clip_starts_with_a_floor() {
        let d = changed(json!({}), json!({"kind": "sim"}));
        assert_eq!(d["sim"], json!({"floor": 0.85, "bounce": 0.4, "friction": 0.2}));
        let d = changed(d, json!({"sim": {"floor": null, "bounce": 0.1, "repel": true, "attract": true}}));
        assert_eq!(d["sim"], json!({"bounce": 0.1, "friction": 0.2, "repel": {"radius": 0.015, "strength": 0.6}, "attract": {"x": 0.5, "y": 0.5, "strength": 0.4}}));
        let d = changed(d, json!({"sim": {"repel": false, "floor": 0.7}}));
        assert_eq!(d["sim"], json!({"bounce": 0.1, "friction": 0.2, "floor": 0.7, "attract": {"x": 0.5, "y": 0.5, "strength": 0.4}}));
        assert!(changed(d, json!({"kind": ""})).get("sim").is_none());
    }

    #[test]
    fn where_they_come_from() {
        let d = changed(json!({"emitter": {"kind": "point"}}), json!({"from": "line", "where": [0.9, 0.5]}));
        assert_eq!(d["emitter"], json!({"kind": "line", "x": 0.9, "y": 0.5, "x2": 1.0, "y2": 0.5}));
        // The other end stays where it was put.
        assert_eq!(changed(d, json!({"where": [0.1, 0.2]}))["emitter"]["x2"], json!(1.0));
    }

    #[test]
    fn a_sprite_s_spin_and_what_reacts() {
        let d = changed(json!({"sprite": {"kind": "leaf"}, "seed": 4}), json!({"spin": 2, "tint": true, "react": {"level": 0.5, "beat": 30}, "next_seed": true, "blend": "add"}));
        assert_eq!(d["sprite"], json!({"kind": "leaf", "spin": [1.0, 3.0], "tint": true}));
        assert_eq!((d["react"].clone(), d["seed"].clone(), d["blend"].clone()), (json!({"level": 0.5, "beat": 30}), json!(5), json!("add")));
        // With no sprite, a spin sets nothing.
        assert!(changed(json!({}), json!({"spin": 2})).get("sprite").is_none());
        assert!(apply(&mut json!({}), json!({"sparkle": 1}).as_object().unwrap()).unwrap_err().to_string().contains("no particle setting"));
    }

    #[test]
    fn a_take_replaces_what_it_covered() {
        let mut d = json!({"keys": {"rate": [{"t": 0, "v": 1.0}, {"t": 10, "v": 2.0}, {"t": 20, "v": 3.0}, {"t": 40, "v": 4.0}], "wind": [{"t": 5, "v": 0.5}]}});
        merge_take(&mut d, json!({"rate": {"8": 9.0, "25": 8.0}}).as_object().unwrap()).unwrap();
        assert_eq!(d["keys"]["rate"], json!([{"t": 0, "v": 1.0}, {"t": 8, "v": 9.0}, {"t": 25, "v": 8.0}, {"t": 40, "v": 4.0}]));
        assert_eq!(d["keys"]["wind"], json!([{"t": 5, "v": 0.5}]));
        let d = changed(d, json!({"lane": {"wind": null, "speed": {"12": 2.0, "3": 1.0}}}));
        assert!(d["keys"].get("wind").is_none());
        assert_eq!(d["keys"]["speed"], json!([{"t": 3, "v": 1.0}, {"t": 12, "v": 2.0}]));
    }

    #[test]
    fn a_burst_on_a_frame() {
        let mut d = json!({"bursts": [[30, 120], [10, 50]]});
        burst(&mut d, 10, 120);
        burst(&mut d, 20, 120);
        assert_eq!(d["bursts"], json!([[10, 120], [20, 120], [30, 120]]));
    }
}
