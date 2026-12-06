//! FindFootage: one search over the footage, by the words said (the project's word
//! index), clips' names, people and shots (a character's name, a shot's size or count,
//! as FindShots finds them) and the markers and notes of a sequence and of the clips cut
//! into it. Each result is a stretch of a clip. What reads the takes' faces runs on the
//! query's own thread.

use std::collections::BTreeSet;

use anyhow::Result;
use api::v1;
use serde_json::{Value, json};

use super::Controller;
use crate::characters as ch;

/// At most this many rows in a group.
const MOST: usize = 40;
/// A marker's stretch: this much either side of it.
const AROUND: i64 = 2 * timeline::time::FLICKS_PER_SECOND;

/// The words typed, as they are matched: whatever their capitals.
fn typed(text: &str) -> Vec<String> {
    text.split_whitespace().map(str::to_lowercase).collect()
}

/// The clips whose name holds every word typed: (name, id).
fn by_name(clips: &[Value], words: &[String]) -> Vec<Value> {
    clips
        .iter()
        .filter_map(|o| {
            let name = o["props"]["editbrain.name"].as_str().filter(|n| !n.is_empty())?;
            let low = name.to_lowercase();
            words.iter().all(|w| low.contains(w)).then(|| json!({"label": name, "clip": o["id"], "in": null, "dur": null}))
        })
        .take(MOST)
        .collect()
}

/// The people a word typed names (a word of their name), by id; and the shots a word
/// names (a size's or a count's key, name, short name, or a word of its name).
fn people_and_shots(people: &Value, words: &[String]) -> (Vec<String>, Vec<String>) {
    let who = people["people"]
        .as_array()
        .into_iter()
        .flatten()
        .filter(|p| p["name"].as_str().is_some_and(|n| !n.is_empty() && n.to_lowercase().split_whitespace().any(|part| words.iter().any(|w| w == part))))
        .filter_map(|p| p["id"].as_i64().map(|id| id.to_string()))
        .collect();
    let names = ch::SIZES.iter().map(|s| (s.0, s.1, s.2)).chain(ch::COUNTS.iter().map(|s| (s.0, s.1, s.2)));
    let shots = names
        .filter(|(key, name, short)| {
            let (name, short) = (name.to_lowercase(), short.to_lowercase());
            words.iter().any(|w| w == key || *w == name || *w == short || name.split_whitespace().any(|part| part == w))
        })
        .map(|s| s.0.to_string())
        .collect();
    (who, shots)
}

/// The markers whose name and note hold every word typed, each once, as a stretch round
/// it in its clip.
fn by_marker(markers: &[Value], words: &[String]) -> Vec<Value> {
    let mut seen = BTreeSet::new();
    let mut out = Vec::new();
    for m in markers {
        let text = |k: &str| m[k].as_str().unwrap_or_default();
        let said = format!("{} {}", text("name"), text("note")).to_lowercase();
        let clip = m["clip"].as_u64().unwrap_or(0);
        if clip == 0 || !words.iter().all(|w| said.contains(w)) || !seen.insert(m["id"].as_u64().unwrap_or(0)) {
            continue;
        }
        let at = m["source"].as_i64().or_else(|| m["at"].as_i64()).unwrap_or(0);
        let label = [text("name"), text("note"), "marker"].into_iter().find(|t| !t.is_empty()).unwrap_or("marker").trim().to_string();
        out.push(json!({"label": label, "clip": clip, "in": (at - AROUND).max(0), "dur": 2 * AROUND}));
        if out.len() >= MOST {
            break;
        }
    }
    out
}

/// The groups that found something, in the order they are shown.
fn groups(found: [(&str, Vec<Value>); 4]) -> Value {
    found.into_iter().filter(|(_, rows)| !rows.is_empty()).map(|(title, rows)| json!({"title": title, "rows": rows})).collect()
}

impl Controller {
    /// FindFootage: what the project says now, and the work that reads the takes' faces.
    pub(super) fn find_footage_job(&mut self, q: &v1::FindFootage) -> Result<impl FnOnce() -> Result<Value> + Send + use<>> {
        let text = q.text.trim().to_string();
        let words = typed(&text);
        let (mut said, mut named, mut marked, mut shots) = (Vec::new(), Vec::new(), Vec::new(), None);
        if !words.is_empty() {
            // No word index here: nothing found by words.
            if let Ok(found) = self.search_words(&v1::SearchWords { text: text.clone(), limit: MOST as u32, speaker: String::new() }) {
                for h in found["hits"].as_array().into_iter().flatten().filter(|h| h["clip"].as_u64().unwrap_or(0) != 0) {
                    let (i, o) = (h["in"].as_i64().unwrap_or(0), h["out"].as_i64().unwrap_or(0));
                    said.push(json!({"label": format!("{} · “{}”", h["name"].as_str().unwrap_or_default(), h["text"].as_str().unwrap_or_default()), "clip": h["clip"], "in": i, "dur": (o - i).max(1)}));
                }
            }
            named = by_name(&self.every_clip()?, &words);
            let (who, kinds) = people_and_shots(&self.people_value(), &words);
            if !who.is_empty() || !kinds.is_empty() {
                // Someone found by name who is no character: no shots of theirs to find.
                shots = self.find_shots_job(&v1::FindShots { who, shots: kinds, ..Default::default() }).ok();
            }
            if q.sequence != 0
                && let Ok(of_sequence) = self.markers(q.sequence, 0)
            {
                let mut all: Vec<Value> = of_sequence["markers"].as_array().cloned().unwrap_or_default();
                let clips: BTreeSet<u64> = all.iter().filter_map(|m| m["clip"].as_u64()).filter(|c| *c != 0).collect();
                for c in clips {
                    for mut m in self.markers(0, c).ok().and_then(|v| v["markers"].as_array().cloned()).unwrap_or_default() {
                        m["clip"] = c.into();
                        all.push(m);
                    }
                }
                marked = by_marker(&all, &words);
            }
        }
        Ok(move || {
            let mut people = Vec::new();
            if let Some(Ok(got)) = shots.map(|job| job()) {
                for t in got["takes"].as_array().into_iter().flatten().take(MOST) {
                    let (i, o) = (t["in"].as_i64().unwrap_or(0), t["out"].as_i64().unwrap_or(0));
                    people.push(json!({"label": format!("{} · {}", t["name"].as_str().unwrap_or_default(), t["label"].as_str().unwrap_or_default()), "clip": t["clip"], "in": i, "dur": (o - i).max(1)}));
                }
            }
            Ok(groups([("Words said", said), ("Bins", named), ("People and shots", people), ("Markers and notes", marked)]))
        })
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn clips_by_every_word_typed() {
        let clips = [json!({"id": 1, "props": {"editbrain.name": "16B-3 A cam"}}), json!({"id": 2, "props": {"editbrain.name": "16B-3 sound"}}), json!({"id": 3, "props": {}})];
        let got = by_name(&clips, &typed("CAM 16b"));
        assert_eq!(got, [json!({"label": "16B-3 A cam", "clip": 1, "in": null, "dur": null})]);
        assert_eq!(by_name(&clips, &typed("16b")).len(), 2);
    }

    #[test]
    fn a_name_and_a_shot_typed() {
        let people = json!({"people": [{"id": 1, "name": "Mara Lee"}, {"id": 2, "name": ""}, {"id": 3, "name": "Tom"}]});
        assert_eq!(people_and_shots(&people, &typed("mara close-up")), (vec!["1".to_string()], vec!["ecu".to_string(), "cu".to_string(), "mcu".to_string()]));
        assert_eq!(people_and_shots(&people, &typed("Mara close")), (vec!["1".to_string()], vec![]));
        assert_eq!(people_and_shots(&people, &typed("two-shot")), (vec![], vec!["two".to_string()]));
        assert_eq!(people_and_shots(&people, &typed("wide tom")), (vec!["3".to_string()], vec!["wide".to_string()]));
        assert_eq!(people_and_shots(&people, &typed("mar")), (vec![], vec![]));
    }

    #[test]
    fn markers_round_where_they_are() {
        let f = timeline::time::FLICKS_PER_SECOND;
        let markers = [
            json!({"id": 5, "name": "Door slam", "note": "", "clip": 9, "source": 10 * f, "at": 99 * f}),
            json!({"id": 5, "name": "Door slam", "note": "", "clip": 9, "source": 10 * f}),
            json!({"id": 6, "name": "", "note": "the door again", "clip": 9, "at": f}),
            json!({"id": 7, "name": "door", "note": "", "clip": 0, "at": f}),
        ];
        let got = by_marker(&markers, &typed("door"));
        assert_eq!(got, [json!({"label": "Door slam", "clip": 9, "in": 8 * f, "dur": 4 * f}), json!({"label": "the door again", "clip": 9, "in": 0, "dur": 4 * f})]);
    }

    #[test]
    fn groups_with_nothing_are_left_out() {
        let got = groups([("Words said", vec![]), ("Bins", vec![json!(1)]), ("People and shots", vec![]), ("Markers and notes", vec![])]);
        assert_eq!(got, json!([{"title": "Bins", "rows": [1]}]));
    }
}
