//! GetSyncMap: the sync map as the API gives it (docs/sync-multicam-spec.md).

use serde_json::{Value as J, json};
use timeline::{Project, Value};

fn text(p: &timeline::Props, k: &str) -> String {
    match p.get(k) {
        Some(Value::Text(t)) => t.clone(),
        _ => String::new(),
    }
}

fn to_json(v: Option<&Value>) -> J {
    v.and_then(|v| serde_json::to_value(v).ok()).unwrap_or(J::Null)
}

/// Text to sort by with its numbers as numbers, letters' case aside.
fn natural(text: &str) -> Vec<(bool, u64, String)> {
    let mut out: Vec<(bool, u64, String)> = Vec::new();
    let mut run = String::new();
    let mut digits = false;
    let mut push = |run: &mut String, digits: bool| {
        if !run.is_empty() {
            out.push(if digits { (false, run.parse().unwrap_or(u64::MAX), String::new()) } else { (true, 0, run.to_lowercase()) });
            run.clear();
        }
    };
    for c in text.chars() {
        if c.is_ascii_digit() != digits {
            push(&mut run, digits);
            digits = c.is_ascii_digit();
        }
        run.push(c);
    }
    push(&mut run, digits);
    out
}

/// What a clip's name sorts by so a take's clips sit together: its scene, setup and take
/// as a slate reads them (numbers as numbers), then the whole name (the camera's letter,
/// the sound's roll).
fn take_order(name: &str) -> impl Ord + use<> {
    let (scene, setup, take) = crate::characters::slate(name);
    (natural(&scene), natural(&setup), natural(&take), natural(name))
}

/// Clips `clips` (none: every clip with a device or a place on the event clock; with
/// `sources`, those that play a file of their own, placed or not), each with its place
/// in take order, every device and every multicam group.
pub fn get(p: &Project, clips: &[u64], sources: bool) -> J {
    let mut out_clips = Vec::new();
    for o in p.objects.values().filter(|o| o.kind == timeline::clip::CLIP) {
        let has = o.props.contains_key(timeline::syncmap::DEVICE) || o.props.contains_key(timeline::syncmap::SYNC);
        if !clips.is_empty() && !clips.contains(&o.id) {
            continue;
        }
        if sources {
            let lists = |k: &str| matches!(o.props.get(k), Some(Value::List(l)) if !l.is_empty());
            let set = |k: &str| o.props.get(k).is_some_and(|v| !matches!(v, Value::Bool(false) | Value::Int(0)));
            if !has && !(lists(timeline::clip::TRACKS) && !set("editbrain.title") && !set("editbrain.subclip_of")) {
                continue;
            }
        } else if clips.is_empty() && !has {
            continue;
        }
        out_clips.push(json!({
            "id": o.id, "name": text(&o.props, "editbrain.name"), "device": p.device_of(o.id),
            "role": p.sync_role(o.id).unwrap_or_default(), "sync": to_json(o.props.get(timeline::syncmap::SYNC)),
        }));
    }
    let mut order: Vec<usize> = (0..out_clips.len()).collect();
    order.sort_by_cached_key(|&i| take_order(out_clips[i]["name"].as_str().unwrap_or("")));
    for (place, i) in order.into_iter().enumerate() {
        out_clips[i]["order"] = place.into();
    }
    let devices: Vec<J> = p
        .objects
        .values()
        .filter(|o| o.kind == timeline::syncmap::DEVICE)
        .map(|o| {
            json!({"id": o.id, "name": text(&o.props, "editbrain.name"), "kind": text(&o.props, "editbrain.device_kind"),
                   "serial": text(&o.props, "editbrain.serial"), "reel": text(&o.props, "editbrain.reel"),
                   "folder": text(&o.props, "editbrain.folder"), "role": text(&o.props, timeline::syncmap::ROLE)})
        })
        .collect();
    let groups: Vec<J> = p
        .objects
        .values()
        .filter(|o| o.kind == timeline::multicam::MULTICAM)
        .map(|o| {
            json!({"id": o.id, "name": text(&o.props, "editbrain.name"), "origin": p.event_origin(o.id),
                   "angles": p.angles(o.id).unwrap_or_default().iter().map(|a| json!({"name": a.name, "device": a.device, "clip": (a.clip != 0).then_some(a.clip)})).collect::<Vec<_>>(),
                   "range": to_json(o.props.get(timeline::multicam::RANGE)), "audio_policy": to_json(o.props.get(timeline::multicam::AUDIO_POLICY))})
        })
        .collect();
    json!({"clips": out_clips, "devices": devices, "groups": groups})
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_takes_clips_sort_together_numbers_as_numbers() {
        let mut names = vec!["16B-10 A", "16B-3 sound", "9-1", "16B-3 A", "16-2", "16A-1", "wild track", "16B-3 B"];
        names.sort_by_key(|n| take_order(n));
        assert_eq!(names, vec!["9-1", "16-2", "16A-1", "16B-3 A", "16B-3 B", "16B-3 sound", "16B-10 A", "wild track"]);
    }
}
