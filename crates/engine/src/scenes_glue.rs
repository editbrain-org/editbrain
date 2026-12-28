//! Scenes in a cut, asked of the engine (scenes.rs has the arithmetic): GetScenes reads
//! how a sequence's pieces group into scenes and plans a scene moved; NameScene,
//! JoinScenes, SplitScene and KeepSceneShots group by hand (the sequence's properties,
//! one undo step each); MoveScene moves a scene with everything under it as one undo
//! step, or changes nothing and says which overlaps have no room where they land.
//! Everything is read from the project in memory.

use text::{tx, tx_later};
use std::collections::{BTreeMap, BTreeSet};

use anyhow::{Result, anyhow, bail, ensure};
use api::v1::{self, command::Kind as K};
use serde_json::{Value, json};
use timeline::TrackKind;

use super::Controller;
use crate::scenes::{self, Answer, Cut, Edge, Entry, Group, Lane, Piece, Plan, Unit};

const NAME: &str = "editbrain.name";
/// Preference: what follows a scene moved cut through, for the sound it cut: "ask",
/// "point" (only point them out) or "extend" (let them run over again at once).
const SOUNDS: &str = "flow.scene_sounds";

/// A sequence's scenes as read: the cut, its entries, groups and units.
pub(super) struct Read {
    pub(super) cut: Cut,
    pub(super) entries: Vec<Entry>,
    pub(super) groups: Vec<Group>,
    pub(super) units: Vec<Unit>,
    absorb: usize,
    frame: i64,
    /// Where the last item of any track ends.
    end: i64,
}

impl Read {
    fn unit_of_scene(&self, key: &str) -> Option<usize> {
        let g = self.groups.iter().position(|g| g.key == key)?;
        self.units.iter().position(|u| u.group == Some(g))
    }

    fn group(&self, key: &str) -> Result<&Group> {
        self.groups.iter().find(|g| g.key == key).ok_or_else(|| anyhow!(tx!("no such scene in this cut")))
    }

    /// The picture pieces of a scene, in cut order.
    fn pieces(&self, g: &Group) -> Vec<u64> {
        g.members.iter().map(|i| &self.entries[*i]).filter(|e| !e.gap).map(|e| e.id).collect()
    }

    fn label(&self, track: u64) -> &str {
        self.cut.lanes.iter().find(|l| l.id == track).map_or("", |l| l.label.as_str())
    }

    /// The units in a new order: `unit` at place `to` among the others.
    fn order(&self, unit: usize, to: usize) -> Vec<usize> {
        let mut order: Vec<usize> = (0..self.units.len()).filter(|i| *i != unit).collect();
        order.insert(to.min(order.len()), unit);
        order
    }

    fn tab_json(&self, t: &scenes::Tab) -> Value {
        let mut v = t.json();
        v["home_label"] = json!(self.label(t.home));
        v["free_labels"] = json!(t.free.iter().map(|f| self.label(*f)).collect::<Vec<_>>());
        v["scene"] = json!(self.units.get(t.unit).and_then(|u| u.group).map(|g| self.groups[g].name.clone()));
        v
    }

    fn plan_json(&self, plan: &Plan) -> Value {
        let mut v = plan.json();
        v["tabs"] = plan.tabs.iter().map(|t| self.tab_json(t)).collect();
        v
    }
}

fn answers(given: &[v1::SceneAnswer]) -> Result<BTreeMap<(u64, Edge), Answer>> {
    let mut out = BTreeMap::new();
    for a in given {
        let edge = Edge::named(&a.edge).ok_or_else(|| anyhow!(tx!("an answer's edge is \"in\" or \"out\", not \"{edge}\"", edge = a.edge)))?;
        let how = match a.how.as_str() {
            "track" => Answer::Track(a.track),
            "over" => Answer::Over,
            "straight" => Answer::Straight,
            "new" => Answer::New,
            other => bail!(tx!("an answer is \"track\", \"over\", \"straight\" or \"new\", not \"{other}\"")),
        };
        out.insert((a.item, edge), how);
    }
    Ok(out)
}

impl Controller {
    /// A sequence's scenes, from the project as this connection sees it.
    pub(super) fn read_scenes(&mut self, sequence: u64) -> Result<Read> {
        ensure!(sequence != 0, tx!("name the sequence"));
        self.editing.ensure_named(&sequence.to_string(), false)?;
        let absorb = scenes::absorb_of(self.preference_json(scenes::ABSORB).as_ref());
        let p = self.editing.model()?;
        let s = p.sequence(sequence)?;
        let mut cut = Cut::default();
        let mut clips = BTreeSet::new();
        for t in s.tracks.iter().filter(|t| matches!(t.kind, TrackKind::Video | TrackKind::Audio)) {
            let items = t
                .items
                .iter()
                .map(|it| Piece {
                    id: it.id,
                    clip: match &it.source {
                        timeline::Source::Clip { clip, .. } => Some(*clip),
                        _ => None,
                    },
                    start: it.start,
                    dur: it.dur,
                })
                .collect();
            cut.lanes.push(Lane { id: t.id, video: t.kind == TrackKind::Video, number: t.number, locked: t.props.get(timeline::TRACK_LOCKED) == Some(&timeline::Value::Bool(true)), label: t.label(), items });
        }
        if let Some(timeline::Value::Map(hand)) = s.props.get(scenes::HAND) {
            for (k, v) in hand {
                if let (Ok(id), timeline::Value::Text(name)) = (k.parse::<u64>(), v) {
                    cut.hand.insert(id, name.clone());
                }
            }
        }
        if let Some(timeline::Value::List(kept)) = s.props.get(scenes::KEPT) {
            cut.kept = kept
                .iter()
                .filter_map(|v| match v {
                    timeline::Value::Int(i) => u64::try_from(*i).ok(),
                    timeline::Value::Float(f) if *f >= 0.0 => Some(*f as u64),
                    _ => None,
                })
                .collect();
        }
        let (frame, end) = (s.frame(), s.tracks.iter().filter_map(|t| t.items.last().map(|i| i.end())).max().unwrap_or(0));
        if let Some(v1) = cut.picture() {
            clips.extend(v1.items.iter().filter_map(|i| i.clip));
        }
        let clips: Vec<u64> = clips.into_iter().collect();
        let named = self.editing.model_with(&clips)?;
        for c in clips {
            if let Some(timeline::Value::Text(n)) = named.object(c).ok().and_then(|o| o.props.get(NAME)) {
                cut.names.insert(c, n.clone());
            }
        }
        let entries = cut.entries();
        let groups = cut.groups(&entries, absorb);
        let units = cut.units(&entries, &groups);
        Ok(Read { cut, entries, groups, units, absorb, frame, end })
    }

    /// The unit a request names: by its place among the units, or by its scene's key.
    fn scene_unit(r: &Read, unit: Option<u32>, scene: &str) -> Result<usize> {
        match (unit, scene) {
            (Some(u), _) => {
                ensure!((u as usize) < r.units.len(), tx!("the cut has {units} units, not a unit {u}", units = r.units.len()));
                Ok(u as usize)
            }
            (None, "") => bail!(tx!("name the scene, or the unit")),
            (None, key) => r.unit_of_scene(key).ok_or_else(|| anyhow!(tx!("no such scene in this cut"))),
        }
    }

    /// GetScenes' answer.
    pub(super) fn scenes_json(&mut self, q: &v1::GetScenes) -> Result<Value> {
        let r = self.read_scenes(q.sequence)?;
        let (order, moving) = if q.unit.is_some() || !q.scene.is_empty() {
            let unit = Self::scene_unit(&r, q.unit, &q.scene)?;
            (r.order(unit, q.to as usize), Some(unit))
        } else {
            ((0..r.units.len()).collect(), None)
        };
        let plan = r.cut.plan(&r.units, &order, &answers(&q.answers)?, moving);
        Ok(json!({
            "sequence": q.sequence,
            "absorb": r.absorb,
            "entries": r.entries.iter().map(Entry::json).collect::<Vec<_>>(),
            "groups": r.groups.iter().map(Group::json).collect::<Vec<_>>(),
            "units": r.units.iter().map(|u| json!({"group": u.group, "start": u.start, "end": u.end, "pieces": u.pieces})).collect::<Vec<_>>(),
            "suggestions": scenes::suggestions(&r.groups).into_iter().map(|(a, b)| json!([a, b])).collect::<Vec<_>>(),
            "order": order,
            "plan": r.plan_json(&plan),
        }))
    }

    /// The sequence's grouping by hand kept: one undo step.
    fn keep_by_hand(&mut self, sequence: u64, hand: Option<&BTreeMap<u64, String>>, kept: Option<&BTreeSet<u64>>, label: &str) -> Result<(u64, String)> {
        self.one_step(label, |c| {
            if let Some(hand) = hand {
                let v: serde_json::Map<String, Value> = hand.iter().map(|(k, v)| (k.to_string(), json!(v))).collect();
                c.sub(K::SetProperty(v1::SetProperty { target: sequence, key: scenes::HAND.into(), value_json: Value::Object(v).to_string(), remove: false }))?;
            }
            if let Some(kept) = kept {
                c.sub(K::SetProperty(v1::SetProperty { target: sequence, key: scenes::KEPT.into(), value_json: json!(kept).to_string(), remove: false }))?;
            }
            Ok(())
        })?;
        Ok((0, json!({"label": label}).to_string()))
    }

    /// Pieces given a scene by hand; no name: back to what their slates say, and no
    /// longer kept out of the scene around them.
    fn name_pieces(&mut self, sequence: u64, r: &Read, ids: &[u64], name: &str, label: &str) -> Result<(u64, String)> {
        ensure!(!ids.is_empty(), tx!("name the pieces, or the scene"));
        let (mut hand, mut kept) = (r.cut.hand.clone(), r.cut.kept.clone());
        for i in ids {
            if name.is_empty() {
                hand.remove(i);
                kept.remove(i);
            } else {
                hand.insert(*i, name.to_string());
            }
        }
        self.keep_by_hand(sequence, Some(&hand), Some(&kept), label)
    }

    /// NameScene.
    pub(super) fn name_scene(&mut self, n: &v1::NameScene) -> Result<(u64, String)> {
        let seq = self.sequence_into(n.sequence)?;
        let r = self.read_scenes(seq)?;
        let name = n.name.trim();
        let (ids, label) = if n.scene.is_empty() {
            (n.items.clone(), if name.is_empty() { text::tr(tx_later!("Back to the slates")) } else { tx!("Group as scene {name}").shown() })
        } else {
            let g = r.group(&n.scene)?;
            ensure!(name != g.name, tx!("the scene is named {name} already"));
            (r.pieces(g), if name.is_empty() { text::tr(tx_later!("Back to the slates")) } else { tx!("Rename scene {name}", name = g.name).shown() })
        };
        self.name_pieces(seq, &r, &ids, name, &label)
    }

    /// JoinScenes: the scenes named, the pieces named and every picture piece between
    /// them made one scene.
    pub(super) fn join_scenes(&mut self, j: &v1::JoinScenes) -> Result<(u64, String)> {
        let seq = self.sequence_into(j.sequence)?;
        let r = self.read_scenes(seq)?;
        // What is joined, in cut order: (start, end, its scene's name or "").
        let mut parts: Vec<(i64, i64, String)> = Vec::new();
        for key in &j.scenes {
            let g = r.group(key)?;
            parts.push((g.start, g.end, g.name.clone()));
        }
        for id in &j.items {
            let en = r.entries.iter().find(|e| !e.gap && e.id == *id).ok_or_else(|| anyhow!(tx!("{id} is not a piece of the cut's picture")))?;
            match r.groups.iter().find(|g| g.start <= en.start && en.start < g.end) {
                Some(g) => parts.push((g.start, g.end, g.name.clone())),
                None => parts.push((en.start, en.start + en.dur, String::new())),
            }
        }
        parts.sort();
        parts.dedup();
        let names: Vec<String> = parts.iter().map(|p| p.2.clone()).filter(|n| !n.is_empty()).collect();
        ensure!(parts.len() > 1 && !names.is_empty(), tx!("name two scenes side by side, or a scene and a piece beside it"));
        let (lo, hi) = (parts[0].0, parts.iter().map(|p| p.1).max().unwrap_or(0));
        let ids: Vec<u64> = r.entries.iter().filter(|e| !e.gap && lo <= e.start && e.start < hi).map(|e| e.id).collect();
        let label = if names.len() > 1 { tx!("Join scenes {scenes}", scenes = names.join(" and ")).shown() } else { tx!("Join with scene {scene}", scene = names[0]).shown() };
        self.name_pieces(seq, &r, &ids, &scenes::joined_name(&names), &label)
    }

    /// SplitScene: a new scene from a piece to the end of its scene, named after it.
    pub(super) fn split_scene(&mut self, s: &v1::SplitScene) -> Result<(u64, String)> {
        let seq = self.sequence_into(s.sequence)?;
        let r = self.read_scenes(seq)?;
        let g = r.groups.iter().find(|g| r.pieces(g).contains(&s.item)).ok_or_else(|| anyhow!(tx!("that piece is in no scene")))?;
        let ids = r.pieces(g);
        let at = ids.iter().position(|i| *i == s.item).unwrap_or(0);
        ensure!(at > 0, tx!("split at a piece after the scene's first"));
        self.name_pieces(seq, &r, &ids[at..], &format!("{} (2)", g.name), &tx!("Split scene {name}", name = g.name).shown())
    }

    /// KeepSceneShots: the pieces a scene took in from another kept as their own scene.
    pub(super) fn keep_scene_shots(&mut self, k: &v1::KeepSceneShots) -> Result<(u64, String)> {
        let seq = self.sequence_into(k.sequence)?;
        let r = self.read_scenes(seq)?;
        let g = r.group(&k.scene)?;
        ensure!(!g.borrowed.is_empty(), tx!("the scene took in no other scene's shots"));
        let mut kept = r.cut.kept.clone();
        kept.extend(g.borrowed.iter().copied());
        self.keep_by_hand(seq, None, Some(&kept), &text::tr(tx_later!("Keep as their own scene")))
    }

    /// MoveScene with `cut_through`: an edit added at the scene's first and last picture
    /// cut on every track with something across it, then everything between moved to
    /// `at`, the rest closing up and making room. The sound that ran over those cuts is
    /// said, and let run over again at once when that is asked or the preference says.
    fn move_scene_through(&mut self, seq: u64, r: &Read, m: &v1::MoveScene) -> Result<(u64, String)> {
        let g = r.group(&m.scene)?;
        let (s0, s1, at) = (g.start, g.end, m.at.unwrap_or(0));
        ensure!(at != s0 && at != s1, tx!("it is there in the cut already"));
        ensure!(at < s0 || at > s1, tx!("a scene is not moved into itself"));
        let by = at - s0 - if at > s0 { s1 - s0 } else { 0 };
        let label = tx!("Move scene {name}", name = g.name).shown();
        let how = match m.sounds.as_str() {
            "" => self.preference_choice(SOUNDS, &["ask", "point", "extend"], "ask"),
            "ask" | "point" | "extend" => m.sounds.clone(),
            other => bail!(tx!("sounds is \"ask\", \"point\" or \"extend\", not \"{other}\"")),
        };
        let crosses = |t: &timeline::Track, at: i64| t.items.iter().any(|i| i.start < at && at < i.end());
        // The sound that runs over the scene's edges, where each cut part will meet the cut.
        let (mut cut, mut across) = (Vec::new(), [Vec::new(), Vec::new()]);
        {
            let s = self.editing.model()?.sequence(seq)?;
            for t in &s.tracks {
                for (k, edge) in [s0, s1].into_iter().enumerate() {
                    if crosses(t, edge) {
                        across[k].push(t.id);
                    }
                }
                for i in t.items.iter().filter(|_| t.kind == TrackKind::Audio) {
                    if i.start < s0 && s0 < i.end() {
                        cut.push(json!({"track": t.id, "label": t.label(), "item": i.id, "edge": "in", "by": s0 - i.start, "at": s0, "now": s0 + by}));
                    }
                    if i.start < s1 && s1 < i.end() {
                        cut.push(json!({"track": t.id, "label": t.label(), "item": i.id, "edge": "out", "by": i.end() - s1, "at": s1, "now": s1 + by}));
                    }
                }
            }
        }
        self.one_step(&label, |c| {
            for (tracks, at) in across.into_iter().zip([s0, s1]) {
                if !tracks.is_empty() {
                    c.sub(K::AddEdit(v1::AddEdit { tracks, at, label: String::new() }))?;
                }
            }
            let inside: Vec<u64> = c.editing.model()?.sequence(seq)?.tracks.iter().flat_map(|t| &t.items).filter(|i| i.start >= s0 && i.end() <= s1).map(|i| i.id).collect();
            c.sub(K::Move(v1::Move { items: inside, by, mode: v1::MoveMode::Insert as i32, label: label.clone(), ..Default::default() }))?;
            Ok(())
        })?;
        let mut said = json!({"moved": true, "label": label, "by": by, "cut": cut, "sounds": how});
        if how == "extend" && !cut.is_empty() {
            let sounds: Vec<_> = cut.iter().map(|c| (c["track"].as_u64().unwrap_or(0), c["now"].as_i64().unwrap_or(0), c["edge"] == "out", c["by"].as_i64().unwrap_or(0))).collect();
            // The scene is moved whatever comes of this: one refused is said, not raised.
            said["ran_over"] = self.sounds_over(seq, &sounds).unwrap_or_else(|e| json!({"extended": [], "kept": [], "refused": format!("{e:#}")}));
        }
        Ok((0, said.to_string()))
    }

    /// Each sound cut at a scene's edge extended back over the cut by as much as it ran
    /// before, where its track has nothing there (and the sequence does not start
    /// sooner): one undo step. `sounds`: (track,
    /// where its cut part meets the cut, whether it ran out past it, by how much).
    fn sounds_over(&mut self, seq: u64, sounds: &[(u64, i64, bool, i64)]) -> Result<Value> {
        let (mut done, mut kept) = (Vec::new(), Vec::new());
        self.one_step(&text::tr(tx_later!("Let them run over again")), |c| {
            for (track, now, out, by) in sounds {
                let (a, b) = if *out { (*now, now + by) } else { (now - by, *now) };
                let Ok(t) = c.editing.model()?.sequence(seq)?.tracks.iter().find(|t| t.id == *track).ok_or(()) else { continue };
                let label = t.label();
                if a < 0 || t.items.iter().any(|i| i.start < b && i.end() > a) {
                    kept.push(label);
                    continue;
                }
                let side = if *out { v1::TrimSide::Out } else { v1::TrimSide::In };
                c.sub(K::Trim(v1::Trim { points: vec![v1::TrimPoint { track: *track, at: *now, side: side as i32 }], by: if *out { *by } else { -by }, overwrite: true, ..Default::default() }))?;
                done.push(label);
            }
            Ok(())
        })?;
        Ok(json!({"extended": done, "kept": kept}))
    }

    /// RunSoundsOver.
    pub(super) fn run_sounds_over(&mut self, o: &v1::RunSoundsOver) -> Result<(u64, String)> {
        let seq = self.sequence_into(o.sequence)?;
        ensure!(!o.sounds.is_empty(), tx!("name the sounds that were cut"));
        let mut sounds = Vec::new();
        for s in &o.sounds {
            let out = match s.edge.as_str() {
                "out" => true,
                "in" => false,
                other => bail!(tx!("a sound's edge is \"in\" or \"out\", not \"{other}\"")),
            };
            ensure!(s.by > 0, tx!("a sound ran over by more than nothing"));
            sounds.push((s.track, s.at, out, s.by));
        }
        Ok((0, self.sounds_over(seq, &sounds)?.to_string()))
    }

    /// MoveScene.
    pub(super) fn move_scene(&mut self, m: &v1::MoveScene) -> Result<(u64, String)> {
        let seq = self.sequence_into(m.sequence)?;
        let r = self.read_scenes(seq)?;
        if m.cut_through {
            return self.move_scene_through(seq, &r, m);
        }
        let unit = Self::scene_unit(&r, m.unit, &m.scene)?;
        let order = r.order(unit, m.to as usize);
        ensure!(order.iter().copied().ne(0..r.units.len()), tx!("it is there in the cut already"));
        let plan = r.cut.plan(&r.units, &order, &answers(&m.answers)?, Some(unit));
        let label = match r.units[unit].group {
            Some(g) => tx!("Move scene {name}", name = r.groups[g].name).shown(),
            None => text::tr(tx_later!("Move pieces")),
        };
        let ask: Vec<Value> = plan.clashes().map(|t| r.tab_json(t)).collect();
        if !ask.is_empty() {
            return Ok((0, json!({"moved": false, "ask": ask, "label": label}).to_string()));
        }
        // Everything that moves is first set aside past the end of the cut, then put
        // where it goes (what overwrites, last).
        let park = (r.end / r.frame + 240) * r.frame;
        let overwrite = v1::MoveMode::Overwrite as i32;
        self.one_step(&label, |c| {
            let mut made = BTreeMap::new();
            for (key, video) in scenes::new_tracks(&r.cut, &plan) {
                let kind = if video { v1::TrackKind::Video } else { v1::TrackKind::Audio };
                made.insert(key, c.sub(K::AddTrack(v1::AddTrack { sequence: seq, kind: kind as i32, name: String::new(), number: 0, close_gaps: false, ..Default::default() }))?.0);
            }
            for (at, tracks) in scenes::splits(&r.units, &plan) {
                c.sub(K::AddEdit(v1::AddEdit { tracks, at, label: String::new() }))?;
            }
            let split = c.read_scenes(seq)?.cut;
            let steps = scenes::steps(&r.cut, &split, &r.units, &plan, &made);
            for (track, from, to) in steps.lifts {
                c.sub(K::Lift(v1::Lift { tracks: vec![track], from, to, ..Default::default() }))?;
            }
            let aside: Vec<u64> = steps.moves.iter().flat_map(|m| m.3.iter().copied()).collect();
            if !aside.is_empty() {
                c.sub(K::Move(v1::Move { items: aside, by: park, mode: overwrite, ..Default::default() }))?;
            }
            for (by, from, to, items) in steps.moves {
                let to_tracks = if to == from { Default::default() } else { [(from, to)].into_iter().collect() };
                c.sub(K::Move(v1::Move { items, by: by - park, mode: overwrite, to_tracks, ..Default::default() }))?;
            }
            Ok(())
        })?;
        Ok((0, json!({"moved": true, "label": label, "unit": order.iter().position(|i| *i == unit)}).to_string()))
    }

    /// GetScriptSaid: the scenes and the cut's sound taken from the project now; the
    /// transcripts read, and the lines found, on the thread that answers.
    pub(super) fn script_said_job(&mut self, q: &v1::GetScriptSaid) -> Result<impl FnOnce() -> Result<Value> + Send + use<>> {
        let r = self.read_scenes(q.sequence)?;
        let script = self.script_scenes()?;
        let heard = crate::edit_list::heard(self.editing.model()?, q.sequence)?;
        Ok(move || {
            let Some(script) = script else { return Ok(json!({"script": false, "track": 0, "scenes": []})) };
            let (track, rows, trs) = crate::edit_list::words_heard(&heard, &crate::characters::transcript, None);
            let mut out = Vec::new();
            for g in &r.groups {
                let Some(sc) = script.iter().find(|sc| sc["number"].as_str().is_some_and(|n| n.to_uppercase() == g.name.to_uppercase())) else { continue };
                let said: Vec<(usize, String)> = rows
                    .iter()
                    .enumerate()
                    .filter(|(_, row)| g.start <= row.start && row.start < g.end)
                    .flat_map(|(n, row)| crate::word_index::tokens(&trs[&row.media].words[row.index].text).into_iter().map(move |t| (n, t)))
                    .collect();
                let lines: Vec<Value> = sc["lines"]
                    .as_array()
                    .into_iter()
                    .flatten()
                    .filter(|l| l["kind"] == "dialogue")
                    .map(|l| {
                        let text = l["text"].as_str().unwrap_or("");
                        let first = scenes::find_loose(&said, &crate::word_index::tokens(text), scenes::SAID_LEAST);
                        let word = first.map(|n| json!({"media": rows[n].media, "index": rows[n].index, "item": rows[n].item}));
                        json!({"text": text, "who": l["who"].as_str().unwrap_or(""), "said": first.is_some(), "first": first, "first_word": word})
                    })
                    .collect();
                out.push(json!({"scene": g.name, "start": g.start, "end": g.end, "lines": lines}));
            }
            Ok(json!({"script": true, "track": track.unwrap_or(0), "scenes": out}))
        })
    }
}
