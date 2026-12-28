//! Keyframes changed one at a time (docs/engine.md, Keyframes): a key set (SetKey),
//! keys moved (MoveKeys), deleted (DeleteKeys), given a way of moving (SetKeyInterp) or a
//! handle (SetKeyHandle), reduced (ReduceKeys), and what a setting is at a time
//! (GetKeyValues).
//!
//! Keys are kept as `timeline::keys::KEYS` on what they move: an item (at times in its
//! clip, so a trim never moves them), a track (in its sequence's time) or a clip (in its
//! own). A command or query that says its times are the sequence's has the engine work
//! out an item's clip time there, at its speed. Each command is one undo step, or part
//! of the transaction or preview it is sent in.

use text::{tx, tx_later};
use std::collections::BTreeMap;

use anyhow::{Result, anyhow, bail, ensure};
use serde_json::{Value, json};
use timeline::keys::{Curve, Interp, KEYS, Keys};

use super::{Controller, automation, v1};

/// The bottom of a level in dB: silence is kept as this.
const BOTTOM_DB: f64 = -60.0;

/// What keys are kept on, as a command needs it.
struct Owner {
    props: timeline::Props,
    /// An item's (start, length, source in): its keys are at times in its clip.
    item: Option<(i64, i64, i64)>,
    /// A track (its scale one number), and whether a picture track.
    track: bool,
}

impl Owner {
    /// Sequence time `t` as the owner's own time.
    fn own(&self, t: i64) -> i64 {
        match self.item {
            Some((start, _, source_in)) => source_in + timeline::speed::offset(&self.props, source_in, t - start),
            None => t,
        }
    }

    /// The owner's time `at` as the sequence time it plays at (a freeze: its start).
    fn sequence(&self, at: i64) -> i64 {
        match self.item {
            Some((start, _, source_in)) => match timeline::speed::Speed::of(&self.props) {
                Some(s) => start + s.duration_for(source_in, at - source_in).unwrap_or(0),
                None => start + (at - source_in),
            },
            None => at,
        }
    }

    fn covers(&self, t: i64) -> bool {
        match self.item {
            Some((start, dur, _)) => start <= t && t < start + dur,
            None => t >= 0,
        }
    }

    /// A setting as it is without keys (one number for each part): a mask's from its
    /// source in the item's matte stack (a drawn shape's points as it is drawn); an item's
    /// speed as the percent it plays at (None played backwards or frozen: a ramp goes
    /// forwards); None for one the engine has no single value of.
    fn base(&self, name: &str) -> Option<Vec<f64>> {
        let number = |key: &str, or: f64| match self.props.get(key) {
            Some(timeline::Value::Float(f)) => *f,
            Some(timeline::Value::Int(i)) => *i as f64,
            _ => or,
        };
        match name {
            "level" => {
                let gain = number("editbrain.gain", 1.0);
                return Some(vec![if gain > 0.0 { (20.0 * gain.log10()).max(BOTTOM_DB) } else { BOTTOM_DB }]);
            }
            "pan" => return Some(vec![number("editbrain.pan", 0.0)]),
            "speed" => return self.item.and_then(|_| super::marks_edit::steady_percent(&self.props)).map(|p| vec![p]),
            crate::stabilize::STRENGTH_KEY => return crate::stabilize::Settings::of(&self.props).map(|s| vec![s.strength]),
            _ => {}
        }
        if let Some((_, prop)) = crate::buses::PLACE_KEYS.iter().find(|(k, _)| *k == name) {
            return Some(vec![number(prop, 0.0)]);
        }
        let comp = crate::compositing::ItemComposite::of(&self.props).to_json();
        let numbers = |v: &Value| -> Option<Vec<f64>> {
            match v {
                Value::Number(n) => Some(vec![n.as_f64()?]),
                Value::Array(a) => a.iter().map(Value::as_f64).collect(),
                _ => None,
            }
        };
        if let Some((id, n, _, _)) = crate::matte::key_parts(name) {
            // The item's stack, or its one mask taken as a stack.
            let own = crate::matte::of(&self.props);
            let stack = if own.is_empty() { crate::compositing::ItemComposite::of(&self.props).matte_stack() } else { own };
            let s = stack.get(id)?;
            if n == 0 {
                return media::matte::shapes::get(s.shape).map(|shape| crate::matte::point_numbers(&shape)).filter(|v| !v.is_empty());
            }
            return numbers(crate::matte::source_json(s).get(name.rsplit('.').next()?)?).filter(|v| v.len() == n);
        }
        if let Some(rest) = name.strip_prefix("effect.") {
            let (n, setting) = rest.split_once('.')?;
            return numbers(comp.get("effects")?.get(n.parse::<usize>().ok()?)?.get(setting)?).filter(|v| v.len() == 1);
        }
        if !crate::compositing::KEYABLE.iter().any(|k| k.0 == name) {
            return None;
        }
        let v = numbers(comp.get(name)?)?;
        Some(if self.track && name == "scale" { vec![v[0]] } else { v })
    }
}

fn interp_named(name: &str) -> Result<Interp> {
    Interp::ALL.into_iter().find(|i| i.name() == name).ok_or_else(|| anyhow!(tx!("keyframes move {ways}, not {name:?}", ways = Interp::ALL.map(Interp::name).join(", "))))
}

/// How a way of moving is named in the undo history.
fn interp_title(i: Interp) -> &'static str {
    match i {
        Interp::Linear => tx_later!("Linear"),
        Interp::Hold => tx_later!("Hold"),
        Interp::Bezier => tx_later!("Bezier"),
        Interp::Auto => tx_later!("Auto Bezier"),
        Interp::EaseIn => tx_later!("Ease in"),
        Interp::EaseOut => tx_later!("Ease out"),
    }
}

fn keys_json(keys: &Keys) -> Value {
    let kept: Keys = keys.iter().filter(|(_, c)| !c.keys.is_empty()).map(|(n, c)| (n.clone(), c.clone())).collect();
    serde_json::to_value(kept).unwrap_or_default()
}

impl Controller {
    fn key_owner(&self, id: u64) -> Result<Owner> {
        let p = self.editing.model()?;
        if let Ok((_, it)) = p.item(id) {
            return Ok(Owner { props: it.props.clone(), item: Some((it.start, it.dur, it.source_in)), track: false });
        }
        let track = p.track(id).is_ok();
        let props = p.props(id).map_err(|_| anyhow!(tx!("nothing has the id {id}")))?.clone();
        Ok(Owner { props, item: None, track })
    }

    /// Owners' keys kept, each a SetProperty (which checks the settings' names and
    /// shapes), as one undo step named `label`.
    fn keep_keys(&mut self, label: &str, by: &BTreeMap<u64, Keys>) -> Result<()> {
        self.one_step(label, |c| {
            for (target, keys) in by {
                let value = timeline::keys::to_value(keys).map(|v| serde_json::to_string(&v)).transpose()?;
                c.sub(v1::command::Kind::SetProperty(v1::SetProperty { target: *target, key: KEYS.into(), remove: value.is_none(), value_json: value.unwrap_or_default() }))?;
            }
            Ok(())
        })
    }

    /// The settings `json` names (as SetCompositing takes them: a setting's name, or
    /// "effects" [{setting}]) that have keyframes on a picture item of `targets` playing
    /// at sequence time `at`: (the item, the setting).
    pub(super) fn keyed_among(&self, targets: &[u64], json: &Value, at: i64) -> Vec<(u64, String)> {
        let mut out = Vec::new();
        for &target in targets {
            let Ok(o) = self.key_owner(target) else { continue };
            if o.item.is_none() || !o.covers(at) {
                continue;
            }
            for name in timeline::keys::of(&o.props).keys() {
                let named = match name.strip_prefix("effect.") {
                    Some(rest) => rest.split_once('.').is_some_and(|(n, setting)| n.parse::<usize>().ok().and_then(|n| json.get("effects")?.get(n)?.get(setting)).is_some()),
                    None => json.get(name).is_some(),
                };
                if named && o.base(name).is_some() {
                    out.push((target, name.clone()));
                }
            }
        }
        out
    }

    /// A key at sequence time `at` for each of `keyed` (keyed_among), at the value the
    /// setting now has.
    pub(super) fn key_changed(&mut self, keyed: &[(u64, String)], at: i64, label: &str) -> Result<()> {
        for (target, name) in keyed {
            if let Some(value) = self.key_owner(*target)?.base(name) {
                self.set_key(&v1::SetKey { target: *target, setting: name.clone(), at, sequence_time: true, value, label: label.into(), ..Default::default() })?;
            }
        }
        Ok(())
    }

    /// SetKey: a key of a setting at a time, added or changed.
    pub(super) fn set_key(&mut self, k: &v1::SetKey) -> Result<(u64, String)> {
        if !k.also.is_empty() {
            // The same key on several settings: each as one SetKey, the whole one undo step.
            let label = &crate::editing::step_name(&k.label, tx_later!("Add keyframes"));
            let one = |target: u64, setting: &str| v1::command::Kind::SetKey(v1::SetKey { target, setting: setting.into(), also: Vec::new(), ..k.clone() });
            let mut all = self.one_step(label, |c| {
                let mut all = vec![c.sub(one(k.target, &k.setting))?.1];
                for o in &k.also {
                    all.push(c.sub(one(o.target, &o.setting))?.1);
                }
                Ok(all)
            })?;
            let also: Vec<Value> = all.drain(1..).map(|j| serde_json::from_str(&j)).collect::<Result<_, _>>()?;
            let mut first: Value = serde_json::from_str(&all[0])?;
            first["also"] = also.into();
            return Ok((0, first.to_string()));
        }
        ensure!(!k.setting.is_empty(), tx!("name the setting"));
        let o = self.key_owner(k.target)?;
        ensure!(!k.sequence_time || o.covers(k.at), tx!("put the playhead on the item to key it"));
        let at = if k.sequence_time { o.own(k.at) } else { k.at };
        let mut keys = timeline::keys::of(&o.props);
        let curve = keys.entry(k.setting.clone()).or_default();
        let mut value = match k.value.is_empty() {
            false => k.value.clone(),
            true => curve.value_at(at).or_else(|| o.base(&k.setting)).ok_or_else(|| match k.setting.as_str() {
                "speed" if o.item.is_some() => anyhow!(tx!("a ramp goes forwards: take Backwards or the freeze off first")),
                _ => anyhow!(tx!("{setting} has no keyframes yet: give its first one a value", setting = k.setting)),
            })?,
        };
        if let Some(first) = curve.keys.first()
            && k.setting == "scale"
            && value.len() == 1
            && first.value.len() == 2
        {
            value = vec![value[0], value[0]];
        }
        let added = curve.key_at(at).is_none();
        curve.set(at, value.clone());
        let i = curve.key_at(at).expect("the key set");
        if !k.interp.is_empty() {
            curve.set_interp(at, interp_named(&k.interp)?);
        }
        if !k.slope_in.is_empty() || !k.slope_out.is_empty() {
            ensure!(curve.keys[i].interp == Interp::Bezier, tx!("a key with slopes of its own is a bezier one"));
            (curve.keys[i].slope_in, curve.keys[i].slope_out) = (k.slope_in.clone(), k.slope_out.clone());
        }
        let key = serde_json::to_value(&curve.keys[i])?;
        let label = crate::editing::step_name(&k.label, if added { tx_later!("Add keyframe") } else { tx_later!("Change keyframe") });
        let by: BTreeMap<u64, Keys> = [(k.target, keys)].into();
        self.keep_keys(&label, &by)?;
        Ok((0, json!({"target": k.target, "setting": k.setting, "at": at, "value": value, "added": added, "key": key, "keys": {k.target.to_string(): keys_json(&by[&k.target])}}).to_string()))
    }

    /// MoveKeys: keys moved in time and value.
    pub(super) fn move_keys(&mut self, m: &v1::MoveKeys) -> Result<(u64, String)> {
        ensure!(!m.moves.is_empty(), tx!("name the keys to move"));
        let mut by: BTreeMap<u64, Keys> = BTreeMap::new();
        let mut trail = Vec::new();
        for mv in &m.moves {
            if !by.contains_key(&mv.target) {
                by.insert(mv.target, timeline::keys::of(&self.key_owner(mv.target)?.props));
            }
            let keys = by.get_mut(&mv.target).expect("the target's keys");
            let Some(curve) = keys.get(&mv.setting) else { bail!(tx!("{target} has no keyframes of {setting}", target = mv.target, setting = mv.setting)) };
            let parts: Vec<usize> = mv.parts.iter().map(|p| *p as usize).collect();
            let (moved, went) = curve.moved(&mv.at, m.dt, mv.dv, &parts, mv.lo, mv.hi);
            trail.extend(went.into_iter().map(|(from, to)| json!({"target": mv.target, "setting": mv.setting, "from": from, "to": to})));
            keys.insert(mv.setting.clone(), moved);
        }
        self.keep_keys(&crate::editing::step_name(&m.label, tx_later!("Move keyframes")), &by)?;
        let keys: serde_json::Map<String, Value> = by.iter().map(|(t, k)| (t.to_string(), keys_json(k))).collect();
        Ok((0, json!({"keys": keys, "moved": trail}).to_string()))
    }

    /// DeleteKeys: keys taken off.
    pub(super) fn delete_keys(&mut self, d: &v1::DeleteKeys) -> Result<(u64, String)> {
        ensure!(!d.keys.is_empty(), tx!("name the keys to delete"));
        let mut by: BTreeMap<u64, Keys> = BTreeMap::new();
        let mut n = 0;
        for pick in &d.keys {
            if !by.contains_key(&pick.target) {
                by.insert(pick.target, timeline::keys::of(&self.key_owner(pick.target)?.props));
            }
            let keys = by.get_mut(&pick.target).expect("the target's keys");
            if pick.setting.is_empty() {
                n += keys.values().map(|c| c.keys.len()).sum::<usize>();
                keys.clear();
            } else if pick.at.is_empty() {
                n += keys.remove(&pick.setting).map_or(0, |c| c.keys.len());
            } else if let Some(curve) = keys.get_mut(&pick.setting) {
                n += pick.at.iter().filter(|at| curve.remove(**at)).count();
            }
        }
        if n > 0 {
            let label = crate::editing::step_name(&d.label, if n == 1 { tx_later!("Delete keyframe") } else { tx_later!("Delete keyframes") });
            self.keep_keys(&label, &by)?;
        }
        let keys: serde_json::Map<String, Value> = by.iter().map(|(t, k)| (t.to_string(), keys_json(k))).collect();
        Ok((0, json!({"deleted": n, "keys": keys}).to_string()))
    }

    /// SetKeyInterp: keys given a way of moving.
    pub(super) fn set_key_interp(&mut self, s: &v1::SetKeyInterp) -> Result<(u64, String)> {
        let interp = interp_named(&s.interp)?;
        ensure!(!s.keys.is_empty(), tx!("name the keys"));
        let mut by: BTreeMap<u64, Keys> = BTreeMap::new();
        let mut n = 0;
        for pick in &s.keys {
            if !by.contains_key(&pick.target) {
                by.insert(pick.target, timeline::keys::of(&self.key_owner(pick.target)?.props));
            }
            let Some(curve) = by.get_mut(&pick.target).and_then(|k| k.get_mut(&pick.setting)) else { continue };
            let ats: Vec<i64> = if pick.at.is_empty() { curve.keys.iter().map(|k| k.at).collect() } else { pick.at.clone() };
            n += ats.into_iter().filter(|at| curve.set_interp(*at, interp)).count();
        }
        ensure!(n > 0, tx!("none of those keyframes is there"));
        self.keep_keys(&crate::editing::step_name(&s.label, interp_title(interp)), &by)?;
        let keys: serde_json::Map<String, Value> = by.iter().map(|(t, k)| (t.to_string(), keys_json(k))).collect();
        Ok((0, json!({"changed": n, "keys": keys}).to_string()))
    }

    /// SetKeyHandle: a key's slope on one side, or both.
    pub(super) fn set_key_handle(&mut self, h: &v1::SetKeyHandle) -> Result<(u64, String)> {
        let incoming = match h.side.as_str() {
            "in" => true,
            "out" => false,
            s => bail!(tx!("side is \"in\" or \"out\", not {s:?}")),
        };
        ensure!(h.slope.is_finite(), tx!("a slope is a number"));
        let mut keys = timeline::keys::of(&self.key_owner(h.target)?.props);
        let curve = keys.get_mut(&h.setting).ok_or_else(|| anyhow!(tx!("{target} has no keyframes of {setting}", target = h.target, setting = h.setting)))?;
        ensure!(curve.set_handle(h.at, h.part as usize, incoming, h.slope, h.both), tx!("no such keyframe, or no such part of it"));
        let by: BTreeMap<u64, Keys> = [(h.target, keys)].into();
        self.keep_keys(&crate::editing::step_name(&h.label, tx_later!("Bezier handle")), &by)?;
        Ok((0, json!({"keys": {h.target.to_string(): keys_json(&by[&h.target])}}).to_string()))
    }

    /// ReduceKeys: fewer keys, the shape kept.
    pub(super) fn reduce_keys(&mut self, r: &v1::ReduceKeys) -> Result<(u64, String)> {
        let strength = match r.strength.as_str() {
            "" => self.preference_choice(automation::REDUCE, &["light", "medium", "heavy"], "medium"),
            s => s.to_string(),
        };
        let k = automation::strength(&strength).ok_or_else(|| anyhow!(tx!("strength is \"light\", \"medium\" or \"heavy\", not {strength:?}")))?;
        ensure!(!r.spans.is_empty(), tx!("name the keys to reduce"));
        let mut by: BTreeMap<u64, Keys> = BTreeMap::new();
        let (mut before, mut after) = (0, 0);
        for span in &r.spans {
            if !by.contains_key(&span.target) {
                by.insert(span.target, timeline::keys::of(&self.key_owner(span.target)?.props));
            }
            let keys = by.get_mut(&span.target).expect("the target's keys");
            let names: Vec<String> = if span.setting.is_empty() { keys.keys().cloned().collect() } else { vec![span.setting.clone()] };
            for name in names {
                let Some(curve) = keys.get(&name) else { continue };
                let new = automation::reduce_keys(curve, &name, k, span.lo, span.hi);
                (before, after) = (before + curve.keys.len(), after + new.keys.len());
                keys.insert(name, new);
            }
        }
        if before != after {
            self.keep_keys(&text::tr(tx_later!("Reduce keyframes")), &by)?;
        }
        let keys: serde_json::Map<String, Value> = by.iter().map(|(t, k)| (t.to_string(), keys_json(k))).collect();
        Ok((0, json!({"before": before, "after": after, "strength": strength, "keys": keys}).to_string()))
    }

    /// GetKeyValues's answer: each asked setting at each asked time, and its keys.
    pub(super) fn key_values_json(&self, q: &v1::GetKeyValues) -> Result<Value> {
        let mut owners: BTreeMap<u64, (Owner, Keys)> = BTreeMap::new();
        let mut out = Vec::new();
        for ask in &q.curves {
            if !owners.contains_key(&ask.target) {
                let o = self.key_owner(ask.target)?;
                let keys = timeline::keys::of(&o.props);
                owners.insert(ask.target, (o, keys));
            }
            let (o, keys) = &owners[&ask.target];
            let curve: Option<&Curve> = keys.get(&ask.setting);
            let base = if curve.is_some() { None } else { o.base(&ask.setting) };
            let own: Vec<i64> = ask.times.iter().map(|t| if ask.sequence_time { o.own(*t) } else { *t }).collect();
            let values: Vec<Value> = own.iter().map(|t| json!(curve.and_then(|c| c.value_at(*t)).or_else(|| base.clone()))).collect();
            let list: Vec<Value> = curve
                .map(|c| {
                    c.keys
                        .iter()
                        .enumerate()
                        .map(|(i, k)| {
                            let (slope_in, slope_out) = c.slopes(i);
                            json!({"at": k.at, "time": o.sequence(k.at), "v": k.value, "i": k.interp.name(), "in": slope_in, "out": slope_out})
                        })
                        .collect()
                })
                .unwrap_or_default();
            out.push(json!({"target": ask.target, "setting": ask.setting, "keyed": curve.is_some(), "at": own, "values": values, "keys": list}));
        }
        Ok(json!({"curves": out, "settings": owners.iter().map(|(t, (_, k))| (t.to_string(), json!(k.keys().collect::<Vec<_>>()))).collect::<serde_json::Map<String, Value>>()}))
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn owner(props: Value, item: Option<(i64, i64, i64)>, track: bool) -> Owner {
        Owner { props: serde_json::from_value(props).unwrap(), item, track }
    }

    const S: i64 = timeline::time::FLICKS_PER_SECOND;

    #[test]
    fn a_setting_without_keys_is_as_it_is_set() {
        let o = owner(json!({"editbrain.gain": 0.5, "editbrain.pan": -0.25, "editbrain.pan_depth": 0.5}), None, true);
        assert!((o.base("level").unwrap()[0] + 6.0206).abs() < 1e-3);
        assert_eq!(o.base("pan"), Some(vec![-0.25]));
        assert_eq!(o.base("pan_depth"), Some(vec![0.5]));
        assert_eq!(o.base("lfe"), Some(vec![0.0]));
        assert_eq!(owner(json!({"editbrain.gain": 0.0}), None, true).base("level"), Some(vec![BOTTOM_DB]), "silence: the bottom");
        assert_eq!(owner(json!({}), None, true).base("level"), Some(vec![0.0]));
        let o = owner(json!({"editbrain.composite": {"opacity": 0.5, "position": [10.0, -20.0]}}), Some((0, S, 0)), false);
        assert_eq!(o.base("opacity"), Some(vec![0.5]));
        assert_eq!(o.base("position"), Some(vec![10.0, -20.0]));
        assert_eq!(o.base("scale"), Some(vec![1.0, 1.0]), "not set: its default, both ways");
        assert_eq!(o.base("speed"), Some(vec![100.0]), "an item's speed: the percent it plays at");
        assert_eq!(owner(json!({"editbrain.speed": {"rate": [1, 2]}}), Some((0, S, 0)), false).base("speed"), Some(vec![50.0]));
        assert_eq!(owner(json!({"editbrain.speed": {"rate": [-1, 1]}}), Some((0, S, 0)), false).base("speed"), None, "backwards: a ramp goes forwards");
        assert_eq!(owner(json!({"editbrain.speed": {"rate": [0, 1]}}), Some((0, S, 0)), false).base("speed"), None, "frozen");
        assert_eq!(owner(json!({}), None, true).base("speed"), None, "a track has no speed");
        // A mask's setting: its source's, when the item has that source.
        assert_eq!(o.base("matte.1.centre"), None);
        let masked = owner(json!({"editbrain.matte": {"sources": [{"id": 1, "kind": "ellipse", "centre": [0.25, 0.5], "size": [0.5, 0.25], "feather": 20}]}}), None, false);
        assert_eq!(masked.base("matte.1.centre"), Some(vec![0.25, 0.5]));
        assert_eq!(masked.base("matte.1.size"), Some(vec![0.5, 0.25]));
        assert_eq!(masked.base("matte.2.centre"), None);
        assert_eq!(owner(json!({}), None, true).base("scale"), Some(vec![1.0]), "a track's scale is one number");
    }

    #[test]
    fn an_items_keys_are_at_times_in_its_clip() {
        // An item at 10 s of its sequence playing its clip from 3 s.
        let o = owner(json!({}), Some((10 * S, 4 * S, 3 * S)), false);
        assert_eq!((o.own(11 * S), o.sequence(4 * S)), (4 * S, 11 * S));
        assert!(o.covers(10 * S) && o.covers(14 * S - 1) && !o.covers(14 * S) && !o.covers(10 * S - 1));
        // At half speed a second of the sequence is half a second of the clip.
        let slow = owner(json!({"editbrain.speed": {"rate": [1, 2]}}), Some((10 * S, 4 * S, 3 * S)), false);
        assert_eq!((slow.own(12 * S), slow.sequence(4 * S)), (4 * S, 12 * S));
        // A freeze shows one moment: its keys' times all play at its start.
        let still = owner(json!({"editbrain.speed": {"rate": [0, 1]}}), Some((10 * S, 4 * S, 3 * S)), false);
        assert_eq!((still.own(12 * S), still.sequence(3 * S)), (3 * S, 10 * S));
        // A track's keys are in the sequence's own time.
        let t = owner(json!({}), None, true);
        assert_eq!((t.own(5 * S), t.sequence(5 * S)), (5 * S, 5 * S));
    }
}
