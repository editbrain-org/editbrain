//! Speed changes (docs/speed-spec.md): which source
//! time plays at each moment of an item, when that isn't one to one.
//!
//! Kept as the item's `SPEED` property. An item without it plays its source at 100%:
//! `source_in` at its start, then on second for second. With it, `source_in` is still
//! the source time at the item's first frame, and the rate says how far the source
//! moves for each second of the item: 1/2 is 50% (each source frame shown twice at the
//! sequence's rate), 2/1 is 200%, -1/1 plays it backwards from `source_in`, 0 holds the
//! frame at `source_in` (a freeze). The rate is a fraction, so 50% of 23.976 lands on
//! the same frames however long it runs, and undo, comparing and renders' names stay
//! exact.
//!
//! As JSON: `{"rate": [num, den], "frames": "nearest" | "blend" | "flow" | "flow_large",
//! "sound": "left_out" | "varispeed" | "pitch_kept"}`; only "rate" is needed. "frames"
//! is how the picture makes the frames that fall between two of the clip's (nearest by
//! default), "sound" what a sound item does while its speed isn't 100% (left out by
//! default; varispeed: as tape, slower is lower; pitch kept: time
//! stretched).

use std::sync::Arc;

use serde::{Deserialize, Serialize};

use crate::Flicks;
use crate::value::{Props, Value};

/// An item's speed change (see the module).
pub const SPEED: &str = "editbrain.speed";

/// How the frames that fall between two of the clip's are made.
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum Frames {
    /// The nearest of the clip's frames (each shown twice at 50%).
    #[default]
    Nearest,
    /// The two either side mixed, by how near each is.
    Blend,
    /// Made by following the motion between the two (the learned interpolator).
    Flow,
    /// As Flow, by the interpolator for large motion.
    FlowLarge,
}

/// What a sound item does while its speed isn't 100%.
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum Sound {
    /// Silent (the default).
    #[default]
    LeftOut,
    /// Played faster or slower, as tape: slower is lower.
    Varispeed,
    /// Time stretched: the pitch kept.
    PitchKept,
}

/// An item's speed change.
#[derive(Clone, Debug, PartialEq)]
pub struct Speed {
    /// Source flicks for each flick of the item: `num / den`, `den` > 0, in lowest terms.
    pub num: i64,
    pub den: i64,
    pub frames: Frames,
    pub sound: Sound,
    /// Variable speed (step 6): the item's "speed" keyframes, which then say the speed
    /// in place of `num / den`.
    pub ramp: Option<Arc<Ramp>>,
}

impl Default for Speed {
    fn default() -> Speed {
        Speed { num: 1, den: 1, frames: Frames::Nearest, sound: Sound::LeftOut, ramp: None }
    }
}

/// Variable speed (docs/speed-spec.md, step 6): the speed as keyframes, in percent, at
/// times in the item's clip (as every keyframe is: so trims, splits and moves leave the
/// ramp with the picture it slows). Between two keys the speed changes in a straight line
/// along the clip (a hold keeps the first key's), a curved key's way cut into straight
/// pieces; so where the clip is at each moment is worked out exactly: a stretch of clip
/// ds at speed r takes ds / r of the item, and along a straight change of speed that
/// integrates to a logarithm, turned back with an exponential. Speeds from 1% to 10000%,
/// forwards only (backwards and freezes are constant speeds).
#[derive(Debug)]
pub struct Ramp {
    /// (clip time, speed as a times) at each breakpoint, in clip time order.
    pts: Vec<(f64, f64)>,
    /// Item time taken from the first breakpoint to each.
    cum: Vec<f64>,
    /// Its keys' hash, to tell two ramps apart (renders' names, comparing).
    pub id: u64,
}

impl PartialEq for Ramp {
    fn eq(&self, o: &Ramp) -> bool {
        self.id == o.id
    }
}

/// A curved key's way between two keys, cut into this many straight pieces.
const CURVE_PIECES: usize = 16;

impl Ramp {
    /// The ramp an item's "speed" keyframes make, if it has any (and they can be read).
    pub fn of(props: &Props) -> Option<Arc<Ramp>> {
        let keys = crate::keys::of(props);
        let curve = keys.get("speed")?;
        Ramp::from_curve(curve).map(Arc::new)
    }

    pub fn from_curve(curve: &crate::keys::Curve) -> Option<Ramp> {
        let ks = &curve.keys;
        if ks.is_empty() || ks.iter().any(|k| k.value.len() != 1 || !k.value[0].is_finite()) {
            return None;
        }
        let r = |v: f64| (v / 100.0).clamp(0.01, 100.0);
        let mut pts: Vec<(f64, f64)> = vec![(ks[0].at as f64, r(ks[0].value[0]))];
        for w in ks.windows(2) {
            let (a, b) = (&w[0], &w[1]);
            let sb = b.at as f64;
            match (a.interp, b.interp) {
                (crate::keys::Interp::Hold, _) => {
                    pts.push((sb, r(a.value[0])));
                    pts.push((sb, r(b.value[0])));
                }
                (crate::keys::Interp::Linear, crate::keys::Interp::Linear | crate::keys::Interp::Hold) => pts.push((sb, r(b.value[0]))),
                _ => {
                    for k in 1..=CURVE_PIECES {
                        let t = a.at + ((b.at - a.at) as i128 * k as i128 / CURVE_PIECES as i128) as Flicks;
                        let v = curve.value_at(t).map_or(b.value[0], |v| v[0]);
                        pts.push((t as f64, r(v)));
                    }
                }
            }
        }
        let mut cum = vec![0.0];
        for j in 0..pts.len() - 1 {
            let c = cum[j] + Ramp::piece(&pts, j, pts[j + 1].0);
            cum.push(c);
        }
        let mut h = std::collections::hash_map::DefaultHasher::new();
        std::hash::Hash::hash(&format!("{:?}", ks.iter().map(|k| (k.at, k.value[0].to_bits(), k.interp.name())).collect::<Vec<_>>()), &mut h);
        Some(Ramp { pts, cum, id: std::hash::Hasher::finish(&h) })
    }

    /// Item time from breakpoint j to clip time s (within its piece).
    fn piece(pts: &[(f64, f64)], j: usize, s: f64) -> f64 {
        let ((s0, r0), (s1, r1)) = (pts[j], pts[j + 1]);
        let d = s - s0;
        if s1 <= s0 || d <= 0.0 {
            return 0.0;
        }
        let slope = (r1 - r0) / (s1 - s0);
        if slope.abs() < 1e-15 { d / r0 } else { ((r0 + slope * d) / r0).ln() / slope }
    }

    /// Item time from the first breakpoint to clip time s (before it at the first speed,
    /// after the last at the last).
    pub fn time_at(&self, s: f64) -> f64 {
        let (p, c) = (&self.pts, &self.cum);
        let (s0, r0) = p[0];
        if s <= s0 {
            return (s - s0) / r0;
        }
        let last = p.len() - 1;
        if s >= p[last].0 {
            return c[last] + (s - p[last].0) / p[last].1;
        }
        let j = p.partition_point(|q| q.0 <= s) - 1;
        let j = j.min(last - 1);
        c[j] + Ramp::piece(p, j, s)
    }

    /// The clip time reached `u` of item time after the first breakpoint (time_at's inverse).
    pub fn clip_at(&self, u: f64) -> f64 {
        let (p, c) = (&self.pts, &self.cum);
        let (s0, r0) = p[0];
        if u <= 0.0 {
            return s0 + u * r0;
        }
        let last = p.len() - 1;
        if u >= c[last] {
            return p[last].0 + (u - c[last]) * p[last].1;
        }
        let j = (c.partition_point(|&x| x <= u) - 1).min(last - 1);
        let ((sa, ra), (sb, rb)) = (p[j], p[j + 1]);
        let w = u - c[j];
        if sb <= sa {
            return sa;
        }
        let slope = (rb - ra) / (sb - sa);
        if slope.abs() < 1e-15 { sa + w * ra } else { sa + (ra * (w * slope).exp() - ra) / slope }
    }

    /// The clip time gone by `u` into an item that starts at clip time `from`.
    pub fn offset(&self, from: Flicks, u: Flicks) -> Flicks {
        (self.clip_at(self.time_at(from as f64) + u as f64) - from as f64).floor() as Flicks
    }

    /// The item time it takes from clip time `from` to `from + s`.
    pub fn duration(&self, from: Flicks, s: Flicks) -> Flicks {
        (self.time_at((from + s) as f64) - self.time_at(from as f64)).floor() as Flicks
    }

    /// Its slowest and fastest speed (as times), at its breakpoints.
    pub fn range(&self) -> (f64, f64) {
        self.pts.iter().fold((f64::INFINITY, 0.0), |(lo, hi): (f64, f64), p| (lo.min(p.1), hi.max(p.1)))
    }

    /// The speed (as a times) at clip time s.
    pub fn speed_at(&self, s: f64) -> f64 {
        let p = &self.pts;
        if s <= p[0].0 {
            return p[0].1;
        }
        let last = p.len() - 1;
        if s >= p[last].0 {
            return p[last].1;
        }
        let j = (p.partition_point(|q| q.0 <= s) - 1).min(last - 1);
        let ((sa, ra), (sb, rb)) = (p[j], p[j + 1]);
        if sb <= sa { rb } else { ra + (rb - ra) * (s - sa) / (sb - sa) }
    }
}

fn gcd(a: i64, b: i64) -> i64 {
    let (mut a, mut b) = (a.unsigned_abs(), b.unsigned_abs());
    while b != 0 {
        (a, b) = (b, a % b);
    }
    a.max(1) as i64
}

/// The most a rate's numerator or denominator may be: 10000% to 1/100 of a percent,
/// with room for exact fractions of the usual rates.
pub const MOST: i64 = 1_000_000;

impl Speed {
    /// A speed at `num / den` (the usual ways of making frames and sound), put in lowest
    /// terms; None if `den` is 0 or either part is out of range.
    pub fn rate(num: i64, den: i64) -> Option<Speed> {
        if den == 0 {
            return None;
        }
        let (num, den) = if den < 0 { (-num, -den) } else { (num, den) };
        let g = gcd(num, den);
        let (num, den) = (num / g, den / g);
        if num.abs() > MOST || den > MOST {
            return None;
        }
        Some(Speed { num: if num == 0 { 0 } else { num }, den: if num == 0 { 1 } else { den }, ..Speed::default() })
    }

    /// A speed as a percentage (50.0 is half speed, -100.0 backwards, 0 a freeze), made
    /// a fraction to a hundredth of a percent.
    pub fn percent(p: f64) -> Option<Speed> {
        if !p.is_finite() {
            return None;
        }
        Speed::rate((p * 100.0).round() as i64, 10_000)
    }

    /// The item's speed change, if it has one that isn't plain 100% (a property that
    /// can't be read is no speed change).
    pub fn of(props: &Props) -> Option<Speed> {
        let ramp = Ramp::of(props);
        let empty = std::collections::BTreeMap::new();
        let m = match props.get(SPEED) {
            Some(Value::Map(m)) => m,
            _ if ramp.is_some() => &empty,
            _ => return None,
        };
        let (num, den) = match m.get("rate") {
            Some(Value::List(v)) if v.len() == 2 => match (&v[0], &v[1]) {
                (Value::Int(n), Value::Int(d)) => (*n, *d),
                _ => return None,
            },
            _ if ramp.is_some() => (1, 1),
            _ => return None,
        };
        let mut s = Speed::rate(num, den)?;
        s.ramp = ramp;
        let text = |k: &str| match m.get(k) {
            Some(Value::Text(t)) => Some(t.clone()),
            _ => None,
        };
        if let Some(f) = text("frames").and_then(|t| serde_json::from_value(serde_json::Value::String(t)).ok()) {
            s.frames = f;
        }
        if let Some(f) = text("sound").and_then(|t| serde_json::from_value(serde_json::Value::String(t)).ok()) {
            s.sound = f;
        }
        (!s.is_normal()).then_some(s)
    }

    /// As the property holds it.
    pub fn value(&self) -> Value {
        let mut m = std::collections::BTreeMap::new();
        m.insert("rate".into(), Value::List(vec![Value::Int(self.num), Value::Int(self.den)]));
        if self.frames != Frames::default() {
            m.insert("frames".into(), Value::Text(serde_json::to_value(self.frames).unwrap().as_str().unwrap().into()));
        }
        if self.sound != Sound::default() {
            m.insert("sound".into(), Value::Text(serde_json::to_value(self.sound).unwrap().as_str().unwrap().into()));
        }
        Value::Map(m)
    }

    /// Plain 100%: no speed change.
    pub fn is_normal(&self) -> bool {
        self.num == 1 && self.den == 1 && self.ramp.is_none()
    }

    pub fn is_freeze(&self) -> bool {
        self.num == 0 && self.ramp.is_none()
    }

    pub fn is_reverse(&self) -> bool {
        self.num < 0 && self.ramp.is_none()
    }

    /// As a percentage.
    pub fn as_percent(&self) -> f64 {
        self.num as f64 * 100.0 / self.den as f64
    }

    /// The source time that has gone by `u` into an item starting at clip time `from`
    /// (negative backwards), on the floor of the exact fraction (a ramp's: of its curve).
    pub fn offset(&self, from: Flicks, u: Flicks) -> Flicks {
        match &self.ramp {
            Some(r) => r.offset(from, u),
            None => (u as i128 * self.num as i128).div_euclid(self.den as i128) as Flicks,
        }
    }

    /// The item time it takes the source to go by `s` from clip time `from` (the inverse
    /// of `offset`, for a speed that isn't a freeze; s's sign is the speed's), on the floor.
    pub fn duration_for(&self, from: Flicks, s: Flicks) -> Option<Flicks> {
        if let Some(r) = &self.ramp {
            return Some(r.duration(from, s));
        }
        (self.num != 0).then(|| (s as i128 * self.den as i128).div_euclid(self.num as i128) as Flicks)
    }
}

/// Source time gone by `u` into an item with these properties starting at clip time
/// `source_in` (one to one without a speed).
pub fn offset(props: &Props, source_in: Flicks, u: Flicks) -> Flicks {
    match Speed::of(props) {
        Some(s) => s.offset(source_in, u),
        None => u,
    }
}

/// The source an item `dur` long uses from `source_in`, as [low, high): forward from it,
/// backwards to it, or the one frame at it for a freeze. `frame` is the sequence's frame:
/// a backwards item's last frame shows the source at `source_in` plus the speed's
/// offset one frame before its end, and its first frame is the one starting at
/// `source_in`.
pub fn span(props: &Props, source_in: Flicks, dur: Flicks, frame: Flicks) -> (Flicks, Flicks) {
    let frame = frame.max(1);
    match Speed::of(props) {
        None => (source_in, source_in + dur),
        Some(s) if s.is_freeze() => (source_in, source_in + frame),
        Some(s) if s.is_reverse() => (source_in + s.offset(source_in, (dur - frame).max(0)), source_in + frame),
        Some(s) => (source_in, source_in + s.offset(source_in, dur).max(1)),
    }
}

/// What a speed change keeps (the Speed box's choice; the item's length by default).
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Keep {
    /// The item stays where it is and as long: more or less of its clip plays.
    Length,
    /// The same stretch of the clip plays, so the item grows or shrinks (to whole
    /// frames): what follows on its track moves with its end (`ripple`), or is
    /// overwritten as it grows and left as filler as it shrinks.
    Content { ripple: bool },
}

/// Which way an item plays: 1 forward, -1 backwards, 0 held.
fn way(s: Option<&Speed>) -> i64 {
    s.map_or(1, |s| if s.ramp.is_some() { 1 } else { s.num.signum() })
}

impl crate::model::Project {
    /// Give items a speed (None, or plain 100%: their speed change taken off), keeping
    /// their length or what they play. Turned round (forward to backwards or back), an
    /// item plays the same frames the other way: its first frame is the one it ended on.
    /// `frame` is the sequence's frame. One edit, all or nothing.
    pub fn set_speed(&mut self, ids: &[crate::model::Id], speed: Option<Speed>, keep: Keep, frame: Flicks) -> crate::Result<crate::edit::Applied> {
        use crate::change::Change;
        // Plain 100% with nothing else set is no speed change; 100% with a way of making
        // frames or a sound kept is (a ramp's keys take those).
        let speed = speed.filter(|s| !(s.is_normal() && s.frames == Frames::default() && s.sound == Sound::default()));
        let frame = frame.max(1);
        crate::edit::run(self, |e| {
            for &id in ids {
                let (track, old) = {
                    let (t, i) = e.p.item(id)?;
                    (t.id, i.clone())
                };
                let mut new = old.clone();
                match &speed {
                    Some(s) => {
                        new.props.insert(SPEED.into(), s.value());
                    }
                    None => {
                        new.props.remove(SPEED);
                    }
                }
                // A constant speed (or none) set: a ramp's keys go.
                let mut keys = crate::keys::of(&new.props);
                if keys.remove("speed").is_some() {
                    match crate::keys::to_value(&keys) {
                        Some(v) => {
                            new.props.insert(crate::keys::KEYS.into(), v);
                        }
                        None => {
                            new.props.remove(crate::keys::KEYS);
                        }
                    }
                }
                let (was, now) = (way(old.speed().as_ref()), way(speed.as_ref()));
                if was * now < 0 {
                    new.source_in = old.source_at(old.end() - frame.min(old.dur));
                }
                let Keep::Content { ripple } = keep else {
                    e.apply(Change::RemoveItem { track, item: old })?;
                    e.apply(Change::AddItem { track, item: new })?;
                    continue;
                };
                let Some(rate) = speed.clone().or(Some(Speed::default())).filter(|s| !s.is_freeze()) else {
                    return Err(crate::Error::Invalid("a freeze holds one frame: it keeps the item's length".into()));
                };
                if old.speed().is_some_and(|s| s.is_freeze()) {
                    return Err(crate::Error::Invalid(format!("item {id} is a freeze: it plays one frame, so there is no stretch of its clip to keep")));
                }
                let (lo, hi) = old.source_span(frame);
                let used = if old.speed().is_none() { old.dur } else { hi - lo };
                let dur = ((used as i128 * rate.den as i128) / rate.num.unsigned_abs() as i128) as Flicks;
                let dur = ((dur + frame / 2) / frame * frame).max(frame);
                new.dur = dur;
                let delta = dur - old.dur;
                let end = old.end();
                if ripple && delta > 0 {
                    e.shift(track, end, delta)?;
                } else if !ripple && delta > 0 {
                    e.clear(track, end, old.start + dur)?;
                }
                e.apply(Change::RemoveItem { track, item: old })?;
                e.apply(Change::AddItem { track, item: new })?;
                if ripple && delta < 0 {
                    e.shift(track, end, delta)?;
                }
            }
            Ok(())
        })
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::time::FLICKS_PER_SECOND;

    fn props(s: Speed) -> Props {
        let mut p = Props::new();
        p.insert(SPEED.into(), s.value());
        p
    }

    #[test]
    fn fractions_in_lowest_terms() {
        let s = Speed::rate(50, 100).unwrap();
        assert_eq!((s.num, s.den), (1, 2));
        let s = Speed::rate(3, -6).unwrap();
        assert_eq!((s.num, s.den), (-1, 2));
        let s = Speed::rate(0, 7).unwrap();
        assert_eq!((s.num, s.den), (0, 1));
        assert!(Speed::rate(1, 0).is_none());
        assert!(Speed::rate(MOST * 2, 1).is_none());
        let s = Speed::percent(33.33).unwrap();
        assert_eq!((s.num, s.den), (3333, 10000));
    }

    #[test]
    fn kept_and_read_back() {
        let mut s = Speed::rate(-1, 2).unwrap();
        s.sound = Sound::Varispeed;
        s.frames = Frames::Flow;
        let p = props(s.clone());
        assert_eq!(Speed::of(&p), Some(s.clone()));
        let j = serde_json::to_string(&p).unwrap();
        assert_eq!(j, r#"{"editbrain.speed":{"frames":"flow","rate":[-1,2],"sound":"varispeed"}}"#);
        assert_eq!(Speed::of(&serde_json::from_str(&j).unwrap()), Some(s));
        // 100% is no speed change; a property that can't be read is none.
        assert_eq!(Speed::of(&props(Speed::default())), None);
        let mut bad = Props::new();
        bad.insert(SPEED.into(), Value::Text("fast".into()));
        assert_eq!(Speed::of(&bad), None);
    }

    #[test]
    fn half_speed_of_23976_stays_on_frames_for_an_hour() {
        let frame = FLICKS_PER_SECOND * 1001 / 24000; // 29,429,400
        let s = Speed::rate(1, 2).unwrap();
        let hour = 86_314; // frames in an hour at 23.976
        for k in [0i64, 1, 2, 3, 1001, hour - 1, hour] {
            let src = s.offset(0, k * frame);
            assert_eq!(src.div_euclid(frame), k / 2, "frame {k}");
        }
        // Every record frame shows the source frame it should, exactly.
        assert_eq!(s.offset(0, hour * frame), hour * frame / 2);
    }

    #[test]
    fn backwards_freeze_and_spans() {
        let f = 1000;
        let rev = props(Speed::rate(-1, 1).unwrap());
        assert_eq!(offset(&rev, 0, 3 * f), -3 * f);
        // 10 frames backwards from source 100 frames in: frames 91..=100 of the clip.
        assert_eq!(span(&rev, 100 * f, 10 * f, f), (91 * f, 101 * f));
        // The whole of a 10-frame clip backwards: its first frame is the last shown.
        assert_eq!(span(&rev, 9 * f, 10 * f, f), (0, 10 * f));
        let freeze = props(Speed::rate(0, 1).unwrap());
        assert_eq!(offset(&freeze, 0, 50 * f), 0);
        assert_eq!(span(&freeze, 7 * f, 50 * f, f), (7 * f, 8 * f));
        let half = props(Speed::rate(1, 2).unwrap());
        assert_eq!(span(&half, 0, 10 * f, f), (0, 5 * f));
        let none = Props::new();
        assert_eq!(span(&none, 4 * f, 10 * f, f), (4 * f, 14 * f));
        let twice = Speed::rate(2, 1).unwrap();
        assert_eq!(twice.duration_for(0, 10 * f), Some(5 * f));
        assert_eq!(Speed::rate(0, 1).unwrap().duration_for(0, f), None);
    }

    fn ramp(keys: &str) -> Arc<Ramp> {
        let curve: crate::keys::Curve = serde_json::from_str(keys).unwrap();
        Arc::new(Ramp::from_curve(&curve).unwrap())
    }

    #[test]
    fn a_ramp_held_at_one_speed_is_that_constant_speed() {
        let s = FLICKS_PER_SECOND;
        let r = ramp(&format!(r#"[{{"at": 0, "v": 50}}, {{"at": {}, "v": 50}}]"#, 10 * s));
        let c = Speed::rate(1, 2).unwrap();
        for u in [0, s / 3, s, 7 * s, 20 * s] {
            assert!((r.offset(0, u) - c.offset(0, u)).abs() <= 1, "{u}");
        }
    }

    #[test]
    fn a_ramp_from_100_to_50_percent() {
        let s = FLICKS_PER_SECOND;
        // Over the clip's first second the speed falls straight from 100% to 50%; after, 50%.
        let r = ramp(&format!(r#"[{{"at": 0, "v": 100}}, {{"at": {s}, "v": 50}}]"#));
        // That second of clip takes ln(2)/0.5 = 1.386 s of the item.
        let took = r.duration(0, s);
        assert!((took as f64 / s as f64 - 2.0 * std::f64::consts::LN_2).abs() < 1e-6, "{took}");
        // And the item reaches it then; then on at 50%.
        assert!((r.offset(0, took) - s).abs() <= 1);
        assert!((r.offset(0, took + 2 * s) - 2 * s).abs() <= 1);
        // Inverse both ways, from anywhere.
        for from in [0, s / 2, 3 * s] {
            for u in [1, s / 10, s, 5 * s] {
                let o = r.offset(from, u);
                assert!((r.duration(from, o) - u).abs() <= 2, "from {from} u {u}");
            }
        }
        // It only moves forwards, slower and slower.
        let mut last = -1;
        for k in 0..100 {
            let o = r.offset(0, k * s / 20);
            assert!(o > last);
            last = o;
        }
        assert!((r.speed_at(0.5 * s as f64) - 0.75).abs() < 1e-9);
    }

    #[test]
    fn a_hold_steps_and_a_ramp_is_kept_with_the_item() {
        let s = FLICKS_PER_SECOND;
        let mut p = Props::new();
        p.insert(crate::keys::KEYS.into(), serde_json::from_str(&format!(r#"{{"speed": [{{"at": 0, "v": 200, "i": "hold"}}, {{"at": {}, "v": 25}}]}}"#, 4 * s)).unwrap());
        let sp = Speed::of(&p).expect("a ramp is a speed change");
        assert!(sp.ramp.is_some() && !sp.is_normal());
        // 4 s of clip at 200% take 2 s; then 25%.
        assert!((offset(&p, 0, 2 * s) - 4 * s).abs() <= 1);
        assert!((offset(&p, 0, 3 * s) - (4 * s + s / 4)).abs() <= 1);
        assert_eq!(span(&p, 0, 2 * s, 1).1, offset(&p, 0, 2 * s));
    }
}
