//! Several things changed by one command, one undo step: properties set on many objects
//! (SetProperties), tracks removed (RemoveTrack with tracks), chosen items lifted or cut
//! out (Lift and Cut with items), through edits joined at several cuts (JoinEdit with
//! points), a track made with properties (AddTrack with
//! props_json), a sync point set or taken off with its reference's (SetSyncPoint).

use text::{tx, tx_later};
use std::collections::BTreeMap;

use anyhow::{Context, Result, anyhow, bail, ensure};
use api::v1::{self, command::Kind as K};
use serde_json::{Map, Value, json};
use timeline::TrackKind;

use super::Controller;

/// The annotation a sync point is kept as, on its track and on the reference's.
const POINT: &str = "editbrain.sync_point";

/// A map of maps with the member at `path` set to `value` (None: taken off). A map left
/// empty goes with it; None when nothing is left of the whole.
pub fn with_member(whole: Option<Value>, path: &[String], value: Option<Value>) -> Result<Option<Value>> {
    let Some((first, rest)) = path.split_first() else { return Ok(value) };
    let mut map = match whole {
        None | Some(Value::Null) => Map::new(),
        Some(Value::Object(m)) => m,
        Some(other) => bail!(tx!("{first} is a member of a map, and what is there is {other}")),
    };
    match with_member(map.remove(first), rest, value)? {
        Some(v) => {
            map.insert(first.clone(), v);
        }
        None => {}
    }
    Ok((!map.is_empty()).then_some(Value::Object(map)))
}

impl Controller {
    /// SetProperties.
    pub(super) fn set_properties(&mut self, x: &v1::SetProperties) -> Result<(u64, String)> {
        ensure!(!x.sets.is_empty(), tx!("name the properties to set"));
        // Members of one property are set together: the property is written once.
        let mut sets: Vec<v1::SetProperty> = Vec::new();
        let mut members: BTreeMap<(u64, String), usize> = BTreeMap::new();
        for s in &x.sets {
            ensure!(!s.key.is_empty(), tx!("a property has a name: key"));
            let value = if s.remove { None } else { Some(serde_json::from_str::<Value>(&s.value_json).context(tx!("value_json must be JSON"))?) };
            if s.path.is_empty() {
                sets.push(v1::SetProperty { target: s.target, key: s.key.clone(), value_json: s.value_json.clone(), remove: s.remove });
                continue;
            }
            let at = match members.get(&(s.target, s.key.clone())) {
                Some(&i) => i,
                None => {
                    let now = self.editing.model_with(&[s.target])?.props(s.target).map_err(|_| anyhow!(tx!("nothing has the id {target}", target = s.target)))?.get(&s.key).map(serde_json::to_value).transpose()?;
                    sets.push(v1::SetProperty { target: s.target, key: s.key.clone(), value_json: now.map(|v| v.to_string()).unwrap_or_default(), remove: false });
                    members.insert((s.target, s.key.clone()), sets.len() - 1);
                    sets.len() - 1
                }
            };
            let whole = if sets[at].value_json.is_empty() { None } else { Some(serde_json::from_str(&sets[at].value_json)?) };
            let whole = with_member(whole, &s.path, value)?;
            sets[at].value_json = whole.map(|v| v.to_string()).unwrap_or_default();
        }
        for &i in members.values() {
            sets[i].remove = sets[i].value_json.is_empty();
        }
        // What is already so is left out, and with nothing left there is no undo step
        // (inside a transaction or a preview already open, every set goes through).
        let whole_step = !(self.editing.in_transaction() || self.editing.in_preview());
        let mut changed = Vec::with_capacity(sets.len());
        for s in sets {
            if !whole_step {
                changed.push(s);
                continue;
            }
            let now = self.editing.model_with(&[s.target])?.props(s.target).map_err(|_| anyhow!(tx!("nothing has the id {target}", target = s.target)))?.get(&s.key).map(serde_json::to_value).transpose()?;
            let to = if s.remove { None } else { Some(serde_json::from_str::<Value>(&s.value_json).context(tx!("value_json must be JSON"))?) };
            if now != to {
                changed.push(s);
            }
        }
        let sets = changed;
        if sets.is_empty() {
            return Ok((0, String::new()));
        }
        let label = &crate::editing::step_name(&x.label, tx_later!("set properties"));
        self.one_step(label, |c| {
            for s in sets {
                c.sub(K::SetProperty(s))?;
            }
            Ok(())
        })?;
        Ok((0, String::new()))
    }

    /// RemoveTrack with tracks: each removed, one undo step.
    pub(super) fn remove_tracks(&mut self, x: &v1::RemoveTrack) -> Result<(u64, String)> {
        ensure!(x.track == 0, tx!("name the tracks in tracks, or one in track"));
        let label = &crate::editing::step_name(&x.label, tx_later!("remove tracks"));
        self.one_step(label, |c| {
            for &track in &x.tracks {
                c.sub(K::RemoveTrack(v1::RemoveTrack { sequence: x.sequence, track, close_gaps: x.close_gaps, ..Default::default() }))?;
            }
            Ok(())
        })?;
        Ok((0, String::new()))
    }

    /// Lift or Cut with items: each one's stretch out of its track (those at the same
    /// time together, the later first, so closing up leaves the rest where they were).
    pub(super) fn remove_items(&mut self, items: &[u64], close: bool, label: &str, rules: Option<v1::EditRules>) -> Result<(u64, String)> {
        let mut spans: BTreeMap<(i64, i64), Vec<u64>> = BTreeMap::new();
        {
            let p = self.editing.model()?;
            for &i in items {
                let (track, item) = p.item(i).map_err(|_| anyhow!(tx!("no item {i}")))?;
                let tracks = spans.entry((item.start, item.end())).or_default();
                if !tracks.contains(&track.id) {
                    tracks.push(track.id);
                }
            }
        }
        let label = &crate::editing::step_name(label, if close { tx_later!("cut") } else { tx_later!("lift") });
        self.one_step(label, |c| {
            for ((from, to), tracks) in spans.into_iter().rev() {
                let kind = match close {
                    true => K::Cut(v1::Cut { tracks, from, to, label: label.into(), rules: rules.clone(), ..Default::default() }),
                    false => K::Lift(v1::Lift { tracks, from, to, label: label.into(), rules: rules.clone(), ..Default::default() }),
                };
                c.sub(kind)?;
            }
            Ok(())
        })?;
        Ok((0, String::new()))
    }

    /// JoinEdit with points: the through edits at each time joined, one undo step.
    pub(super) fn join_edits(&mut self, x: &v1::JoinEdit) -> Result<(u64, String)> {
        ensure!(x.tracks.is_empty(), tx!("name the through edits in points, or the tracks of one time in tracks"));
        let mut by_time: BTreeMap<i64, Vec<u64>> = BTreeMap::new();
        for p in &x.points {
            by_time.entry(p.at).or_default().push(p.track);
        }
        let label = &crate::editing::step_name(&x.label, tx_later!("join edit"));
        self.one_step(label, |c| {
            for (at, tracks) in by_time {
                c.sub(K::JoinEdit(v1::JoinEdit { tracks, at, label: label.into(), ..Default::default() }))?;
            }
            Ok(())
        })?;
        Ok((0, String::new()))
    }

    /// AddTrack with props_json: the track made with its properties, one undo step.
    pub(super) fn add_track_with(&mut self, x: &v1::AddTrack) -> Result<(u64, String)> {
        let props: Map<String, Value> = serde_json::from_str(&x.props_json).context(tx!("props_json must be a JSON object"))?;
        let label = if x.name.trim().is_empty() { text::tr(tx_later!("new track")) } else { tx!("new track {name}", name = x.name.trim()).shown() };
        let id = self.one_step(&label, |c| {
            let id = c.sub(K::AddTrack(v1::AddTrack { props_json: String::new(), ..x.clone() }))?.0;
            for (key, v) in props {
                c.sub(K::SetProperty(v1::SetProperty { target: id, key, value_json: v.to_string(), remove: false }))?;
            }
            Ok(id)
        })?;
        Ok((id, String::new()))
    }

    /// SetSyncPoint.
    pub(super) fn set_sync_point(&mut self, x: &v1::SetSyncPoint) -> Result<(u64, String)> {
        if x.remove != 0 {
            let reference = {
                let p = self.editing.model()?;
                let a = p.annotations.get(&x.remove).filter(|a| a.kind == POINT).ok_or_else(|| anyhow!(tx!("{remove} is not a sync point", remove = x.remove)))?;
                match a.props.get("against") {
                    Some(timeline::Value::Int(r)) => Some(*r as u64).filter(|r| p.annotations.get(r).is_some_and(|a| a.kind == POINT)),
                    _ => None,
                }
            };
            let label = &crate::editing::step_name(&x.label, tx_later!("remove sync point"));
            self.one_step(label, |c| {
                c.sub(K::RemoveAnnotation(v1::RemoveAnnotation { id: x.remove, ..Default::default() }))?;
                if let Some(id) = reference {
                    c.sub(K::RemoveAnnotation(v1::RemoveAnnotation { id, ..Default::default() }))?;
                }
                Ok(())
            })?;
            return Ok((0, json!({"removed": x.remove, "reference": reference}).to_string()));
        }
        let reference = {
            let p = self.editing.model()?;
            let seq = p.track_sequence(x.track).map_err(|_| anyhow!(tx!("{track} is not a track", track = x.track)))?;
            match x.reference {
                0 => p.sequence(seq)?.tracks.iter().find(|t| t.kind == TrackKind::Video).map(|t| t.id).ok_or_else(|| anyhow!(tx!("the sequence has no picture track to hold the point against: name the reference")))?,
                r => {
                    ensure!(p.track_sequence(r).ok() == Some(seq), tx!("the reference is a track of the same sequence"));
                    r
                }
            }
        };
        ensure!(reference != x.track, tx!("a sync point holds a track against another track"));
        let label = &crate::editing::step_name(&x.label, tx_later!("set sync point"));
        let (point, against) = self.one_step(label, |c| {
            let against = c.sub(K::AddAnnotation(v1::AddAnnotation { target: reference, kind: POINT.into(), start: x.at, props_json: "{}".into(), ..Default::default() }))?.0;
            let point = c.sub(K::AddAnnotation(v1::AddAnnotation { target: x.track, kind: POINT.into(), start: x.at, props_json: json!({"against": against}).to_string(), ..Default::default() }))?.0;
            Ok((point, against))
        })?;
        Ok((point, json!({"point": point, "reference": against}).to_string()))
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn path(p: &[&str]) -> Vec<String> {
        p.iter().map(|s| s.to_string()).collect()
    }

    #[test]
    fn a_member_is_set_inside_its_map_and_the_rest_left() {
        let whole = json!({"A1": {"gain": 0.5}, "A2": {"pan": -1.0}});
        assert_eq!(with_member(Some(whole.clone()), &path(&["A1", "pan"]), Some(json!(0.25))).unwrap(), Some(json!({"A1": {"gain": 0.5, "pan": 0.25}, "A2": {"pan": -1.0}})));
        assert_eq!(with_member(None, &path(&["A3", "gain"]), Some(json!(2.0))).unwrap(), Some(json!({"A3": {"gain": 2.0}})));
        assert_eq!(with_member(Some(whole), &path(&[]), Some(json!(1))).unwrap(), Some(json!(1)));
    }

    #[test]
    fn a_member_taken_off_leaves_no_empty_map() {
        let whole = json!({"A1": {"gain": 0.5}, "A2": {"pan": -1.0}});
        assert_eq!(with_member(Some(whole), &path(&["A1", "gain"]), None).unwrap(), Some(json!({"A2": {"pan": -1.0}})));
        assert_eq!(with_member(Some(json!({"A1": {"gain": 0.5}})), &path(&["A1", "gain"]), None).unwrap(), None);
        assert_eq!(with_member(None, &path(&["A1", "gain"]), None).unwrap(), None);
        assert!(with_member(Some(json!(3)), &path(&["A1"]), None).is_err());
    }
}
