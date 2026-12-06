//! Keyframes: an item's settings changing over time (drawn
//! in a drawer under each track).
//!
//! Kept as the item's `KEYS` property: a map from a setting's name to its keyframes,
//! each at a time in the item's clip (source time, in flicks), so trimming the item never
//! moves them and moving it carries them. A setting with keyframes takes its value from
//! them everywhere; before the first it holds the first's value, after the last the
//! last's. The names are those of the item's other settings: "opacity", "position",
//! "scale", "rotation", "anchor", "crop" and the rest of its Transform and compositing
//! (engine::compositing), "effect.<n>.<setting>" for the n-th effect's settings, and for
//! sound "level" (dB) and "pan" (-1 left to 1 right); on a sound track, also its place in a
//! surround mix: "pan_depth", "pan_center" and "lfe" (each 0 to 1).
//!
//! As JSON, each setting a list of keys in time order:
//! `{"at": flicks, "v": a number or a list of them, "i": how it moves, "in": slopes,
//! "out": slopes}`. "i" is linear (the default), hold (the value stays until the next
//! key), bezier (smooth, with the slopes "in" and "out" given: value a second, one for
//! each number in "v"), auto (smooth, its slopes made from its neighbors), ease_in
//! (arrives slowly) or ease_out (leaves slowly). How a stretch between two keys moves is
//! the first key's way out and the second's way in: two linear keys make a straight
//! line, so a curve of linear keys is the straight lines between them.

use serde::{Deserialize, Serialize};

use crate::Flicks;
use crate::time::FLICKS_PER_SECOND;
use crate::value::Value;

/// An item's keyframes, by setting (see the module).
pub const KEYS: &str = "editbrain.keys";

/// The most numbers one setting has (a corner pin: four corners, x and y each).
pub const MAX_PARTS: usize = 8;

/// The most a drawn mask's whole shape has ("matte.<id>.points": 256 points, 7 numbers
/// each; engine::matte).
pub const MAX_SHAPE_PARTS: usize = 256 * 7;

/// The most numbers setting `name` has.
pub fn max_parts(name: &str) -> usize {
    if name.starts_with("matte.") && name.ends_with(".points") { MAX_SHAPE_PARTS } else { MAX_PARTS }
}

/// How a key moves the value either side of it.
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum Interp {
    #[default]
    Linear,
    Hold,
    Bezier,
    Auto,
    EaseIn,
    EaseOut,
}

impl Interp {
    pub const ALL: [Interp; 6] = [Interp::Linear, Interp::Hold, Interp::Bezier, Interp::Auto, Interp::EaseIn, Interp::EaseOut];

    pub fn name(self) -> &'static str {
        match self {
            Interp::Linear => "linear",
            Interp::Hold => "hold",
            Interp::Bezier => "bezier",
            Interp::Auto => "auto",
            Interp::EaseIn => "ease_in",
            Interp::EaseOut => "ease_out",
        }
    }
}

fn is_linear(i: &Interp) -> bool {
    *i == Interp::Linear
}

/// One keyframe.
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct Key {
    /// Where it is in the item's clip (source time).
    pub at: Flicks,
    /// Its value: one number, or one for each part (position's x and y).
    #[serde(rename = "v", with = "numbers")]
    pub value: Vec<f64>,
    #[serde(rename = "i", default, skip_serializing_if = "is_linear")]
    pub interp: Interp,
    /// A bezier key's slopes arriving and leaving, value a second, one for each part.
    #[serde(rename = "in", default, skip_serializing_if = "Vec::is_empty")]
    pub slope_in: Vec<f64>,
    #[serde(rename = "out", default, skip_serializing_if = "Vec::is_empty")]
    pub slope_out: Vec<f64>,
}

impl Key {
    pub fn new(at: Flicks, value: Vec<f64>) -> Key {
        Key { at, value, interp: Interp::Linear, slope_in: Vec::new(), slope_out: Vec::new() }
    }
}

/// "v" as a number when it has one part, else a list.
mod numbers {
    use serde::{Deserialize, Deserializer, Serialize, Serializer};

    pub fn serialize<S: Serializer>(v: &[f64], s: S) -> Result<S::Ok, S::Error> {
        match v {
            [one] => one.serialize(s),
            _ => v.serialize(s),
        }
    }

    pub fn deserialize<'de, D: Deserializer<'de>>(d: D) -> Result<Vec<f64>, D::Error> {
        #[derive(Deserialize)]
        #[serde(untagged)]
        enum OneOrMany {
            One(f64),
            Many(Vec<f64>),
        }
        Ok(match OneOrMany::deserialize(d)? {
            OneOrMany::One(x) => vec![x],
            OneOrMany::Many(v) => v,
        })
    }
}

/// One setting's keyframes, in time order, at most one at any time.
#[derive(Clone, Debug, Default, PartialEq, Serialize, Deserialize)]
#[serde(transparent)]
pub struct Curve {
    pub keys: Vec<Key>,
}

/// Why keyframes can't be kept.
#[derive(Debug, Clone, PartialEq, thiserror::Error)]
pub enum KeyError {
    #[error("{0}")]
    Shape(String),
}

impl Curve {
    /// Checked: keys in time order, none at the same time, each with the same number of
    /// parts (1 to max_parts), finite, and a bezier key's slopes one for each part.
    pub fn check(&self, name: &str) -> Result<(), KeyError> {
        let bad = |why: String| Err(KeyError::Shape(format!("{name}'s keyframes: {why}")));
        let Some(first) = self.keys.first() else { return Ok(()) };
        let n = first.value.len();
        let most = max_parts(name);
        if n == 0 || n > most {
            return bad(format!("a value has 1 to {most} numbers, not {n}"));
        }
        for (i, k) in self.keys.iter().enumerate() {
            if k.value.len() != n {
                return bad(format!("every value has {n} numbers; the one at {} has {}", k.at, k.value.len()));
            }
            if k.value.iter().chain(&k.slope_in).chain(&k.slope_out).any(|x| !x.is_finite()) {
                return bad(format!("the one at {} isn't a finite number", k.at));
            }
            for (side, s) in [("in", &k.slope_in), ("out", &k.slope_out)] {
                if !s.is_empty() && s.len() != n {
                    return bad(format!("the one at {} has {} \"{side}\" slopes, not {n}", k.at, s.len()));
                }
            }
            if i > 0 && self.keys[i - 1].at >= k.at {
                return bad(format!("in time order, one at a time ({} then {})", self.keys[i - 1].at, k.at));
            }
        }
        Ok(())
    }

    /// The value at `t` (source time): None with no keys.
    pub fn value_at(&self, t: Flicks) -> Option<Vec<f64>> {
        let keys = &self.keys;
        let first = keys.first()?;
        if t <= first.at {
            return Some(first.value.clone());
        }
        let last = keys.last()?;
        if t >= last.at {
            return Some(last.value.clone());
        }
        // The stretch t is in: keys[i] <= t < keys[i + 1].
        let i = keys.partition_point(|k| k.at <= t) - 1;
        let (a, b) = (&keys[i], &keys[i + 1]);
        if a.interp == Interp::Hold {
            return Some(a.value.clone());
        }
        let span = (b.at - a.at) as f64;
        let u = (t - a.at) as f64 / span;
        let secs = span / FLICKS_PER_SECOND as f64;
        let mut out = Vec::with_capacity(a.value.len());
        for p in 0..a.value.len() {
            let (v0, v1) = (a.value[p], b.value[p]);
            let line = (v1 - v0) / secs; // the straight line's slope, value a second
            let m0 = self.slope(i, p, false).unwrap_or(line) * secs;
            let m1 = self.slope(i + 1, p, true).unwrap_or(line) * secs;
            // Cubic Hermite over the stretch: with both slopes the straight line's, the
            // straight line itself.
            let (u2, u3) = (u * u, u * u * u);
            let v = (2.0 * u3 - 3.0 * u2 + 1.0) * v0 + (u3 - 2.0 * u2 + u) * m0 + (-2.0 * u3 + 3.0 * u2) * v1 + (u3 - u2) * m1;
            out.push(v);
        }
        Some(out)
    }

    /// Key `i`'s slope for part `p`, value a second, arriving (`incoming`) or leaving; None:
    /// the straight line's.
    fn slope(&self, i: usize, p: usize, incoming: bool) -> Option<f64> {
        let k = &self.keys[i];
        match k.interp {
            Interp::Linear | Interp::Hold => None,
            Interp::EaseIn if incoming => Some(0.0),
            Interp::EaseOut if !incoming => Some(0.0),
            Interp::EaseIn | Interp::EaseOut => None,
            Interp::Bezier => {
                let s = if incoming { &k.slope_in } else { &k.slope_out };
                s.get(p).copied().or_else(|| self.auto_slope(i, p))
            }
            Interp::Auto => self.auto_slope(i, p),
        }
    }

    /// The smooth slope through key `i` from its neighbors (flat at the ends, and at a
    /// key that is a peak or a trough, so it never overshoots there).
    pub fn auto_slope(&self, i: usize, p: usize) -> Option<f64> {
        let keys = &self.keys;
        if i == 0 || i + 1 >= keys.len() {
            return Some(0.0);
        }
        let (a, k, b) = (&keys[i - 1], &keys[i], &keys[i + 1]);
        let (va, vk, vb) = (a.value[p], k.value[p], b.value[p]);
        if (vk - va) * (vb - vk) <= 0.0 {
            return Some(0.0);
        }
        Some((vb - va) / ((b.at - a.at) as f64 / FLICKS_PER_SECOND as f64))
    }

    /// The key at exactly `t`, if any.
    pub fn key_at(&self, t: Flicks) -> Option<usize> {
        self.keys.iter().position(|k| k.at == t)
    }

    /// With a key of `value` at `t`: the one there changed (keeping how it moves), else a
    /// new one taking the way of the key before it (linear if none).
    pub fn set(&mut self, t: Flicks, value: Vec<f64>) {
        match self.keys.binary_search_by_key(&t, |k| k.at) {
            Ok(i) => self.keys[i].value = value,
            Err(i) => {
                let mut k = Key::new(t, value);
                if let Some(before) = i.checked_sub(1).map(|j| &self.keys[j]) {
                    k.interp = if before.interp == Interp::Bezier { Interp::Auto } else { before.interp };
                }
                self.keys.insert(i, k);
            }
        }
    }

    /// Without the key at `t`; true if there was one.
    pub fn remove(&mut self, t: Flicks) -> bool {
        match self.key_at(t) {
            Some(i) => {
                self.keys.remove(i);
                true
            }
            None => false,
        }
    }

    /// Key `i`'s slopes as it moves now, (arriving, leaving), value a second, one for each
    /// part: its own, an ease's flat side, a smooth key's from its neighbors; 0 where it
    /// has none (a straight line's side). A smooth key's handles lie along these.
    pub fn slopes(&self, i: usize) -> (Vec<f64>, Vec<f64>) {
        let n = self.keys[i].value.len();
        let side = |incoming: bool| (0..n).map(|p| self.slope(i, p, incoming).unwrap_or(0.0)).collect();
        (side(true), side(false))
    }

    /// The key at `t` made Bezier with its slope for `part` arriving (`incoming`) or
    /// leaving set to `slope` (value a second), both sides alike with `both`; its other
    /// slopes stay as it moves now. False if there is no key there, or no such part.
    pub fn set_handle(&mut self, t: Flicks, part: usize, incoming: bool, slope: f64, both: bool) -> bool {
        let Some(i) = self.key_at(t) else { return false };
        if part >= self.keys[i].value.len() {
            return false;
        }
        let (now_in, now_out) = self.slopes(i);
        let k = &mut self.keys[i];
        let n = k.value.len();
        if k.interp != Interp::Bezier || k.slope_in.len() != n {
            k.slope_in = (0..n).map(|p| if k.interp == Interp::Bezier { k.slope_in.get(p).copied().unwrap_or(now_in[p]) } else { now_in[p] }).collect();
        }
        if k.interp != Interp::Bezier || k.slope_out.len() != n {
            k.slope_out = (0..n).map(|p| if k.interp == Interp::Bezier { k.slope_out.get(p).copied().unwrap_or(now_out[p]) } else { now_out[p] }).collect();
        }
        k.interp = Interp::Bezier;
        if both || incoming {
            k.slope_in[part] = slope;
        }
        if both || !incoming {
            k.slope_out[part] = slope;
        }
        true
    }

    /// The key at `t` given the way `interp`: any but Bezier lets its own slopes go.
    /// False if there is no key there.
    pub fn set_interp(&mut self, t: Flicks, interp: Interp) -> bool {
        let Some(i) = self.key_at(t) else { return false };
        let k = &mut self.keys[i];
        k.interp = interp;
        if interp != Interp::Bezier {
            k.slope_in.clear();
            k.slope_out.clear();
        }
        true
    }

    /// With the keys at `ats` moved `dt` later and, with `dv` not 0, their `parts` (none:
    /// every part) `dv` up, kept inside `lo` to `hi` where given. A key moved onto
    /// another's time takes its place. Also each moved key's time before and after.
    pub fn moved(&self, ats: &[Flicks], dt: Flicks, dv: f64, parts: &[usize], lo: Option<f64>, hi: Option<f64>) -> (Curve, Vec<(Flicks, Flicks)>) {
        let (mut gone, mut kept, mut trail) = (Vec::new(), Vec::new(), Vec::new());
        for k in &self.keys {
            if !ats.contains(&k.at) {
                kept.push(k.clone());
                continue;
            }
            let mut k = k.clone();
            trail.push((k.at, k.at + dt));
            k.at += dt;
            if dv != 0.0 {
                for (p, x) in k.value.iter_mut().enumerate() {
                    if parts.is_empty() || parts.contains(&p) {
                        *x += dv;
                        if let Some(lo) = lo {
                            *x = x.max(lo);
                        }
                        if let Some(hi) = hi {
                            *x = x.min(hi);
                        }
                    }
                }
            }
            gone.push(k);
        }
        kept.retain(|k| !gone.iter().any(|g| g.at == k.at));
        kept.extend(gone);
        kept.sort_by_key(|k| k.at);
        (Curve { keys: kept }, trail)
    }

    /// The nearest key after `t`, and before it.
    pub fn next_after(&self, t: Flicks) -> Option<Flicks> {
        self.keys.iter().map(|k| k.at).find(|&a| a > t)
    }

    pub fn previous_before(&self, t: Flicks) -> Option<Flicks> {
        self.keys.iter().rev().map(|k| k.at).find(|&a| a < t)
    }
}

/// An item's keyframes, by setting.
pub type Keys = std::collections::BTreeMap<String, Curve>;

/// An item's keyframes from its props (none if it has none; settings whose keys can't be
/// read are left out).
pub fn of(props: &crate::value::Props) -> Keys {
    match props.get(KEYS) {
        Some(v @ Value::Map(_)) => {
            let Ok(json) = serde_json::to_value(v) else { return Keys::new() };
            let Some(m) = json.as_object() else { return Keys::new() };
            m.iter()
                .filter_map(|(name, list)| {
                    let c: Curve = serde_json::from_value(list.clone()).ok()?;
                    (c.check(name).is_ok() && !c.keys.is_empty()).then(|| (name.clone(), c))
                })
                .collect()
        }
        _ => Keys::new(),
    }
}

/// Keyframes as the property's value (None: none left, so the property goes).
pub fn to_value(keys: &Keys) -> Option<Value> {
    let kept: Keys = keys.iter().filter(|(_, c)| !c.keys.is_empty()).map(|(n, c)| (n.clone(), c.clone())).collect();
    if kept.is_empty() {
        return None;
    }
    serde_json::to_value(&kept).ok().and_then(|j| serde_json::from_value(j).ok())
}

/// Keyframes read from JSON and checked: refused if a setting's can't be read or are out
/// of order (the names themselves are the engine's to check).
pub fn parse(json: &serde_json::Value) -> Result<Keys, KeyError> {
    let Some(m) = json.as_object() else { return Err(KeyError::Shape("keyframes are a JSON object: {setting: [keys]}".into())) };
    let mut out = Keys::new();
    for (name, list) in m {
        let c: Curve = serde_json::from_value(list.clone()).map_err(|e| KeyError::Shape(format!("{name}'s keyframes: {e}")))?;
        c.check(name)?;
        out.insert(name.clone(), c);
    }
    Ok(out)
}

#[cfg(test)]
mod tests {
    use super::*;

    const S: Flicks = FLICKS_PER_SECOND;

    fn curve(keys: &[(Flicks, f64, Interp)]) -> Curve {
        Curve { keys: keys.iter().map(|&(at, v, i)| Key { interp: i, ..Key::new(at, vec![v]) }).collect() }
    }

    fn at(c: &Curve, t: Flicks) -> f64 {
        c.value_at(t).unwrap()[0]
    }

    #[test]
    fn linear_keys_are_straight_lines_and_hold_at_the_ends() {
        let c = curve(&[(S, 0.0, Interp::Linear), (3 * S, 1.0, Interp::Linear), (4 * S, 0.0, Interp::Linear)]);
        assert_eq!(at(&c, 0), 0.0, "before the first: the first's value");
        assert!((at(&c, 2 * S) - 0.5).abs() < 1e-12);
        assert!((at(&c, S + S / 2) - 0.25).abs() < 1e-12);
        assert!((at(&c, 3 * S + S / 2) - 0.5).abs() < 1e-12);
        assert_eq!(at(&c, 10 * S), 0.0, "after the last: the last's");
        assert_eq!(Curve::default().value_at(0), None);
    }

    #[test]
    fn hold_keeps_its_value_till_the_next() {
        let c = curve(&[(0, 2.0, Interp::Hold), (S, 5.0, Interp::Linear)]);
        assert_eq!(at(&c, S - 1), 2.0);
        assert_eq!(at(&c, S), 5.0);
    }

    #[test]
    fn eases_arrive_and_leave_flat() {
        let c = curve(&[(0, 0.0, Interp::EaseOut), (S, 1.0, Interp::EaseIn)]);
        let early = at(&c, S / 100);
        let late = 1.0 - at(&c, S - S / 100);
        assert!(early < 0.001 && late < 0.001, "flat at both ends: {early} {late}");
        assert!((at(&c, S / 2) - 0.5).abs() < 1e-12, "symmetric");
        // Ease out on the first only: leaves flat, arrives on the straight line's slope.
        let c = curve(&[(0, 0.0, Interp::EaseOut), (S, 1.0, Interp::Linear)]);
        assert!(at(&c, S / 100) < 0.001);
        assert!(at(&c, S / 2) < 0.5, "slow, then quicker");
    }

    #[test]
    fn bezier_takes_its_slopes_and_auto_is_smooth_without_overshoot() {
        let mut c = curve(&[(0, 0.0, Interp::Bezier), (S, 1.0, Interp::Linear)]);
        c.keys[0].slope_out = vec![0.0];
        assert!(at(&c, S / 100) < 0.001, "a flat slope out");
        let c = curve(&[(0, 0.0, Interp::Auto), (S, 1.0, Interp::Auto), (2 * S, 0.0, Interp::Auto)]);
        let peak = (0..=200).map(|n| at(&c, n * S / 100)).fold(f64::MIN, f64::max);
        assert!((peak - 1.0).abs() < 1e-9, "a peak key is the top: {peak}");
        let c = curve(&[(0, 0.0, Interp::Auto), (S, 1.0, Interp::Auto), (2 * S, 2.0, Interp::Auto)]);
        assert!((at(&c, S + S / 2) - 1.5).abs() < 0.2);
    }

    #[test]
    fn parts_move_together_and_bad_shapes_are_refused() {
        let c = Curve { keys: vec![Key::new(0, vec![0.0, 10.0]), Key::new(S, vec![100.0, 20.0])] };
        assert_eq!(c.value_at(S / 2), Some(vec![50.0, 15.0]));
        let bad = Curve { keys: vec![Key::new(0, vec![0.0, 1.0]), Key::new(S, vec![1.0])] };
        assert!(bad.check("position").is_err());
        let bad = Curve { keys: vec![Key::new(S, vec![0.0]), Key::new(S, vec![1.0])] };
        assert!(bad.check("opacity").is_err());
        assert!(parse(&serde_json::json!({"opacity": [{"at": 0, "v": "x"}]})).is_err());
    }

    #[test]
    fn json_reads_and_writes_as_documented() {
        let j = serde_json::json!({"opacity": [{"at": 0, "v": 1.0}, {"at": S, "v": 0.0, "i": "ease_in"}], "position": [{"at": 0, "v": [0.0, 5.0]}]});
        let keys = parse(&j).unwrap();
        assert_eq!(keys["opacity"].keys[1].interp, Interp::EaseIn);
        assert_eq!(keys["position"].keys[0].value, vec![0.0, 5.0]);
        let v = to_value(&keys).unwrap();
        let mut props = crate::value::Props::new();
        props.insert(KEYS.into(), v);
        assert_eq!(of(&props), keys, "through the property and back");
        assert_eq!(serde_json::to_value(&keys).unwrap(), j, "one part written as a number, linear left out");
    }

    #[test]
    fn a_new_key_takes_the_way_of_the_one_before_it() {
        let mut c = curve(&[(0, 0.0, Interp::Hold), (2 * S, 1.0, Interp::Bezier)]);
        c.set(S, vec![0.5]);
        assert_eq!(c.keys[1].interp, Interp::Hold);
        c.set(3 * S, vec![0.0]);
        assert_eq!(c.keys[3].interp, Interp::Auto, "after a Bezier key: smooth, with no slopes of its own");
        c.set(2 * S, vec![0.25]);
        assert_eq!((c.keys.len(), c.keys[2].interp, c.keys[2].value.clone()), (4, Interp::Bezier, vec![0.25]), "one at a key's time changes it");
    }

    #[test]
    fn moved_keys_take_the_place_of_one_they_land_on_and_stay_in_range() {
        let c = Curve { keys: vec![Key::new(0, vec![0.0, 0.0]), Key::new(S, vec![0.5, 0.5]), Key::new(2 * S, vec![1.0, 1.0])] };
        let (m, trail) = c.moved(&[S], S, 0.0, &[], None, None);
        assert_eq!(m.keys.iter().map(|k| (k.at, k.value[0])).collect::<Vec<_>>(), vec![(0, 0.0), (2 * S, 0.5)]);
        assert_eq!(trail, vec![(S, 2 * S)]);
        let (m, _) = c.moved(&[0, S], 0, 0.75, &[1], Some(0.0), Some(1.0));
        assert_eq!(m.keys[0].value, vec![0.0, 0.75], "its chosen part alone");
        assert_eq!(m.keys[1].value, vec![0.5, 1.0], "kept inside the range");
        assert_eq!(m.keys[2].value, vec![1.0, 1.0]);
        assert!(m.check("position").is_ok());
    }

    #[test]
    fn a_handle_makes_a_key_bezier_and_a_way_lets_its_slopes_go() {
        let mut c = curve(&[(0, 0.0, Interp::Auto), (S, 1.0, Interp::Auto), (2 * S, 2.0, Interp::Auto)]);
        assert_eq!(c.slopes(1), (vec![1.0], vec![1.0]), "smooth: from its neighbors");
        assert_eq!(c.slopes(0), (vec![0.0], vec![0.0]), "flat at an end");
        assert!(c.set_handle(S, 0, false, 3.0, false));
        assert_eq!((c.keys[1].interp, c.keys[1].slope_in.clone(), c.keys[1].slope_out.clone()), (Interp::Bezier, vec![1.0], vec![3.0]), "the other side as it moved");
        assert!(c.set_handle(S, 0, true, -2.0, true));
        assert_eq!((c.keys[1].slope_in.clone(), c.keys[1].slope_out.clone()), (vec![-2.0], vec![-2.0]), "both sides alike");
        assert!(!c.set_handle(S + 1, 0, true, 0.0, true) && !c.set_handle(S, 1, true, 0.0, true));
        assert!(c.set_interp(S, Interp::EaseIn));
        assert!(c.keys[1].slope_in.is_empty() && c.keys[1].slope_out.is_empty());
        let lin = curve(&[(0, 0.0, Interp::Linear), (S, 4.0, Interp::Linear)]);
        assert_eq!(lin.slopes(0), (vec![0.0], vec![0.0]), "a straight line's side has no slope of its own");
    }

    #[test]
    fn set_and_remove_keep_order() {
        let mut c = Curve::default();
        c.set(2 * S, vec![1.0]);
        c.set(0, vec![0.0]);
        c.set(S, vec![0.5]);
        assert_eq!(c.keys.iter().map(|k| k.at).collect::<Vec<_>>(), vec![0, S, 2 * S]);
        c.set(S, vec![0.7]);
        assert_eq!(c.keys.len(), 3);
        assert_eq!(c.keys[1].value, vec![0.7]);
        assert_eq!(c.next_after(S), Some(2 * S));
        assert_eq!(c.previous_before(S), Some(0));
        assert!(c.remove(S) && !c.remove(S));
        assert!(c.check("x").is_ok());
    }
}
