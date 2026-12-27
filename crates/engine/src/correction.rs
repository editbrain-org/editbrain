//! Basic color correction: an item's (one use of a clip), and a track's, an
//! adjustment for everything on it. Each is kept as the `CORRECTION` property, a map of
//! the controls not at their default; playback turns them into the compositor's grades
//! (media::correct::Grade), applied on the GPU after the input conversion and before the
//! blend, the item's first. A look LUT is named by its file in the library's luts
//! folder, found in the library of the media each picture plays.
//!
//! An item's correction can be kept to a window (docs/compositing-audio-spec.md, step 5:
//! "mask as correction isolation"): `inside` names one of its matte sources, its controls
//! applied where that source keeps and `outside`'s (a second set of controls, no look of
//! its own) where it doesn't, mixed by the source's value. The source named is the
//! window only: it no longer cuts the picture.

use text::tx;
use std::collections::BTreeMap;
use std::path::PathBuf;

use anyhow::{Result, bail};
use std::sync::{Arc, Mutex};

use media::correct::{Grade, PIVOT};
use media::curves::{Curve, Curves, Finer, Qualifier, Ranges, SECONDARIES, Secondary, Solo, Tonal};
use timeline::clip::CORRECTION;
use timeline::{Props, Value};

/// The controls, as set. `bypass` keeps them but plays the picture as it is.
#[derive(Clone, Debug, PartialEq)]
pub struct Correction {
    pub lift: [f32; 3],
    pub gamma: [f32; 3],
    pub gain: [f32; 3],
    pub offset: [f32; 3],
    pub contrast: f32,
    pub pivot: f32,
    pub saturation: f32,
    pub temperature: f32,
    pub tint: f32,
    pub look: Option<String>,
    pub bypass: bool,
    /// An item's: the matte source its controls are kept inside (0: everywhere), and the
    /// controls outside it.
    pub inside: u32,
    pub outside: Option<Box<Correction>>,
    /// Its curves (media::curves), by name.
    pub curves: Curves,
    /// Where its shadows end and its highlights begin, and the three ranges' own
    /// controls (None: none set).
    pub ranges: Ranges,
    pub shadows: Option<Box<Correction>>,
    pub midtones: Option<Box<Correction>>,
    pub highlights: Option<Box<Correction>>,
    /// Its secondaries, in their places (up to media::curves::SECONDARIES).
    pub secondaries: Vec<Picked>,
}

/// A secondary as set: what it picks, its controls, and whether it is switched off.
#[derive(Clone, Debug, PartialEq)]
pub struct Picked {
    pub pick: Qualifier,
    pub controls: Box<Correction>,
    pub off: bool,
}

/// What is soloed on the monitors (the object whose correction it is of, and which
/// range or secondary): a way of looking, not part of the project, so never saved or
/// undone, and gone when the project closes.
static SOLO: Mutex<Option<(u64, Solo)>> = Mutex::new(None);

/// Solo a range or a secondary of `target`'s correction, or (Solo::None) nothing.
pub fn set_solo(target: u64, which: Solo) {
    *SOLO.lock().unwrap() = (which != Solo::None).then_some((target, which));
}

pub fn solo() -> Option<(u64, Solo)> {
    *SOLO.lock().unwrap()
}

/// What a secondary picks, as SetCorrection's "secondaries" name it (hues in degrees).
pub fn qualifier_json(q: &Qualifier) -> serde_json::Value {
    serde_json::json!({"hue": q.hue * 360.0, "hue_width": q.hue_width * 360.0, "hue_soft": q.hue_soft * 360.0, "saturation": q.saturation, "saturation_soft": q.saturation_soft,
        "luma": q.luma, "luma_soft": q.luma_soft, "invert": q.invert})
}

/// What is soloed of `target`'s correction, as GetCorrection says it: {"part",
/// "secondary"} or null.
pub fn solo_json(target: u64) -> serde_json::Value {
    match solo().filter(|s| s.0 == target).map(|s| s.1) {
        Some(Solo::Shadows) => serde_json::json!({"part": "shadows", "secondary": 0}),
        Some(Solo::Midtones) => serde_json::json!({"part": "midtones", "secondary": 0}),
        Some(Solo::Highlights) => serde_json::json!({"part": "highlights", "secondary": 0}),
        Some(Solo::Secondary(n)) => serde_json::json!({"part": "secondary", "secondary": n + 1}),
        _ => serde_json::Value::Null,
    }
}

/// The curves each object's correction holds for the compositor (curve_tables), the
/// last read of each: a table is let go when its object's curves change.
static HELD: Mutex<BTreeMap<u64, Arc<compositor::curve_tables::Held>>> = Mutex::new(BTreeMap::new());

/// The curves let go of last, held a little longer: a layer described with them may
/// still be on its way to the picture (the render thread draws what it was last told,
/// the other monitor follows an edit after this one) when its object's curves change.
static LATELY: Mutex<std::collections::VecDeque<Arc<compositor::curve_tables::Held>>> = Mutex::new(std::collections::VecDeque::new());
const KEPT_LATELY: usize = 64;

fn let_go(old: Option<Arc<compositor::curve_tables::Held>>) {
    if let Some(old) = old {
        let mut lately = LATELY.lock().unwrap();
        lately.push_back(old);
        while lately.len() > KEPT_LATELY {
            lately.pop_front();
        }
    }
}

/// Nothing soloed and no curves held: a project closed.
pub fn forget() {
    *SOLO.lock().unwrap() = None;
    HELD.lock().unwrap().clear();
    LATELY.lock().unwrap().clear();
}

/// The names a part of a correction (outside a window, a range, a secondary) cannot
/// have: it is basic controls only.
const WHOLE_ONLY: [&str; 9] = ["look", "inside", "outside", "curves", "ranges", "shadows", "midtones", "highlights", "secondaries"];

impl Default for Correction {
    fn default() -> Correction {
        let g = Grade::default();
        Correction { lift: g.lift, gamma: g.gamma, gain: g.gain, offset: g.offset, contrast: g.contrast, pivot: PIVOT, saturation: g.saturation, temperature: 0.0, tint: 0.0, look: None, bypass: false, inside: 0, outside: None, curves: Curves::default(), ranges: Ranges::default(), shadows: None, midtones: None, highlights: None, secondaries: Vec::new() }
    }
}

/// The controls by name: per channel ones, then single numbers. Each one's range.
const RGB: [(&str, f32, f32); 4] = [("lift", -1.0, 1.0), ("gamma", -2.0, 2.0), ("gain", 0.0, 4.0), ("offset", -1.0, 1.0)];
const ONE: [(&str, f32, f32); 5] = [("contrast", 0.0, 4.0), ("pivot", 0.0, 1.0), ("saturation", 0.0, 4.0), ("temperature", -1.0, 1.0), ("tint", -1.0, 1.0)];

impl Correction {
    fn rgb(&mut self, name: &str) -> &mut [f32; 3] {
        match name {
            "lift" => &mut self.lift,
            "gamma" => &mut self.gamma,
            "gain" => &mut self.gain,
            _ => &mut self.offset,
        }
    }

    fn one(&mut self, name: &str) -> &mut f32 {
        match name {
            "contrast" => &mut self.contrast,
            "pivot" => &mut self.pivot,
            "saturation" => &mut self.saturation,
            "temperature" => &mut self.temperature,
            _ => &mut self.tint,
        }
    }

    /// An object's, from its props (the default if none, or not readable).
    pub fn of(props: &Props) -> Correction {
        match props.get(CORRECTION) {
            Some(Value::Map(m)) => {
                let json = serde_json::to_value(m).unwrap_or_default();
                Correction::default().merged(&json).unwrap_or_default()
            }
            _ => Correction::default(),
        }
    }

    /// With the controls `json` names set ({"gain": [1.1, 1, 1], "look": "warm.cube",
    /// "look": null, "bypass": true, ...}), the rest kept. Refused: an unknown name, a
    /// value of the wrong shape or out of its range.
    pub fn merged(&self, json: &serde_json::Value) -> Result<Correction> {
        let Some(m) = json.as_object() else { bail!(tx!("a correction is a JSON object of controls")) };
        let mut c = self.clone();
        for (k, v) in m {
            if let Some(&(name, lo, hi)) = RGB.iter().find(|r| r.0 == k) {
                let Some(a) = v.as_array().filter(|a| a.len() == 3) else { bail!(tx!("{k} is [red, green, blue]")) };
                for (i, x) in a.iter().enumerate() {
                    let Some(x) = x.as_f64() else { bail!(tx!("{k} is [red, green, blue] numbers")) };
                    if !(lo as f64..=hi as f64).contains(&x) {
                        bail!(tx!("{k} runs from {lo} to {hi}, not {x}"));
                    }
                    c.rgb(name)[i] = x as f32;
                }
            } else if let Some(&(name, lo, hi)) = ONE.iter().find(|r| r.0 == k) {
                let Some(x) = v.as_f64() else { bail!(tx!("{k} is a number")) };
                if !(lo as f64..=hi as f64).contains(&x) {
                    bail!(tx!("{k} runs from {lo} to {hi}, not {x}"));
                }
                *c.one(name) = x as f32;
            } else if k == "look" {
                c.look = match v {
                    serde_json::Value::Null => None,
                    serde_json::Value::String(s) if s.is_empty() => None,
                    serde_json::Value::String(s) if !s.contains('/') && !s.contains('\\') => Some(s.clone()),
                    _ => bail!(tx!("look is a LUT file's name in the library's {luts} folder, or null", luts = crate::colour::LUTS)),
                };
            } else if k == "bypass" {
                let Some(b) = v.as_bool() else { bail!(tx!("bypass is true or false")) };
                c.bypass = b;
            } else if k == "inside" {
                c.inside = match v {
                    serde_json::Value::Null => 0,
                    _ => v.as_u64().filter(|i| *i <= u32::MAX as u64).ok_or_else(|| anyhow::anyhow!(tx!("inside is a matte source's id, or 0 for everywhere")))? as u32,
                };
            } else if k == "outside" {
                c.outside = match v {
                    serde_json::Value::Null => None,
                    serde_json::Value::Object(_) => Some(Box::new(part(c.outside.as_deref(), v, "outside")?)),
                    _ => bail!(tx!("outside is the controls outside the window, or null")),
                };
            } else if k == "curves" {
                match v {
                    serde_json::Value::Null => c.curves = Curves::default(),
                    serde_json::Value::Object(o) => {
                        for (name, points) in o {
                            let Some(curve) = c.curves.curve_mut(name) else { bail!(tx!("no curve {name:?}: {curves}", curves = media::curves::ROWS.join(", "))) };
                            *curve = match points {
                                serde_json::Value::Null => Curve::default(),
                                serde_json::Value::Array(a) => {
                                    let mut pts = Vec::with_capacity(a.len());
                                    for q in a {
                                        let xy: Vec<f64> = q.as_array().map(|q| q.iter().filter_map(|n| n.as_f64()).collect()).unwrap_or_default();
                                        if xy.len() != 2 || q.as_array().is_none_or(|q| q.len() != 2) || xy.iter().any(|n| !(0.0..=1.0).contains(n)) {
                                            bail!(tx!("curve {name}'s points are [x, y], each 0 to 1"));
                                        }
                                        pts.push([xy[0] as f32, xy[1] as f32]);
                                    }
                                    if pts.len() > 32 {
                                        bail!(tx!("curve {name} has {count} points: 32 at most", count = pts.len()));
                                    }
                                    Curve::new(&pts)
                                }
                                _ => bail!(tx!("curve {name} is a list of [x, y] points, or null for none")),
                            };
                        }
                    }
                    _ => bail!(tx!("curves is {{name: [[x, y], ...]}}, or null for none")),
                }
            } else if k == "ranges" {
                match v {
                    serde_json::Value::Null => c.ranges = Ranges::default(),
                    serde_json::Value::Object(o) => {
                        for (name, x) in o {
                            let Some(x) = x.as_f64().filter(|x| (0.0..=1.0).contains(x)) else { bail!(tx!("ranges' {name} is a number 0 to 1")) };
                            match name.as_str() {
                                "shadows" => c.ranges.shadows = x as f32,
                                "shadows_soft" => c.ranges.shadows_soft = x as f32,
                                "highlights" => c.ranges.highlights = x as f32,
                                "highlights_soft" => c.ranges.highlights_soft = x as f32,
                                _ => bail!(tx!("ranges has shadows, shadows_soft, highlights and highlights_soft, not {name:?}")),
                            }
                        }
                        if c.ranges.highlights < c.ranges.shadows {
                            bail!(tx!("the highlights begin ({highlights}) below where the shadows end ({shadows})", highlights = c.ranges.highlights, shadows = c.ranges.shadows));
                        }
                    }
                    _ => bail!(tx!("ranges is {{shadows, shadows_soft, highlights, highlights_soft}}, or null for the usual")),
                }
            } else if let Some(range) = ["shadows", "midtones", "highlights"].into_iter().find(|r| r == k) {
                let now = match range {
                    "shadows" => &mut c.shadows,
                    "midtones" => &mut c.midtones,
                    _ => &mut c.highlights,
                };
                *now = match v {
                    serde_json::Value::Null => None,
                    serde_json::Value::Object(_) => Some(Box::new(part(now.as_deref(), v, range)?)).filter(|p: &Box<Correction>| !p.is_default()),
                    _ => bail!(tx!("{range} is that range's controls, or null")),
                };
            } else if k == "secondaries" {
                c.secondaries = match v {
                    serde_json::Value::Null => Vec::new(),
                    serde_json::Value::Array(a) => {
                        if a.len() > SECONDARIES {
                            bail!(tx!("{count} secondaries: a correction has {SECONDARIES} at most", count = a.len()));
                        }
                        a.iter().map(picked).collect::<Result<_>>()?
                    }
                    _ => bail!(tx!("secondaries is a list of them, or null for none")),
                };
            } else {
                bail!(tx!("no control {k:?}: {controls}, look, bypass, inside, outside, curves, ranges, shadows, midtones, highlights or secondaries", controls = RGB.iter().map(|r| r.0).chain(ONE.iter().map(|r| r.0)).collect::<Vec<_>>().join(", ")));
            }
        }
        Ok(c)
    }

    /// Every control, as JSON.
    pub fn to_json(&self) -> serde_json::Value {
        serde_json::json!({
            "lift": self.lift, "gamma": self.gamma, "gain": self.gain, "offset": self.offset,
            "contrast": self.contrast, "pivot": self.pivot, "saturation": self.saturation,
            "temperature": self.temperature, "tint": self.tint, "look": self.look, "bypass": self.bypass,
            "inside": self.inside, "outside": self.outside.as_ref().map(|o| o.to_json()),
            "curves": media::curves::ROWS.iter().filter_map(|name| self.curves.curve(name).filter(|c| !c.is_empty()).map(|c| (name.to_string(), serde_json::json!(c.points)))).collect::<serde_json::Map<_, _>>(),
            "ranges": {"shadows": self.ranges.shadows, "shadows_soft": self.ranges.shadows_soft, "highlights": self.ranges.highlights, "highlights_soft": self.ranges.highlights_soft},
            "shadows": self.shadows.as_ref().map(|o| o.part_json()), "midtones": self.midtones.as_ref().map(|o| o.part_json()), "highlights": self.highlights.as_ref().map(|o| o.part_json()),
            "secondaries": self.secondaries.iter().map(|s| {
                let mut j = qualifier_json(&s.pick);
                j["off"] = serde_json::json!(s.off);
                j["controls"] = s.controls.part_json();
                j
            }).collect::<Vec<_>>(),
        })
    }

    /// A part's (outside a window, a range, a secondary) basic controls not at their
    /// default, as JSON.
    fn part_json(&self) -> serde_json::Value {
        let (d, j) = (Correction::default().to_json(), self.to_json());
        serde_json::Value::Object(j.as_object().into_iter().flatten().filter(|(k, v)| !WHOLE_ONLY.contains(&k.as_str()) && d[k.as_str()] != **v).map(|(k, v)| (k.clone(), v.clone())).collect())
    }

    /// The property to keep: the controls not at their default (None: all are).
    pub fn to_value(&self) -> Option<Value> {
        let d = Correction::default().to_json();
        let mut j = self.to_json();
        // Outside: only what it changes, as for the controls themselves.
        if let Some(o) = &self.outside {
            j["outside"] = o.to_value().and_then(|v| serde_json::to_value(v).ok()).unwrap_or(serde_json::json!({}));
        }
        let m: BTreeMap<String, Value> = j.as_object()?.iter().filter(|(k, v)| d[k.as_str()] != **v).filter_map(|(k, v)| Some((k.clone(), serde_json::from_value(v.clone()).ok()?))).collect();
        (!m.is_empty()).then_some(Value::Map(m))
    }

    pub fn is_default(&self) -> bool {
        *self == Correction::default()
    }

    /// What the compositor applies, its look LUT `look` (0: none). Bypassed: nothing.
    pub fn grade(&self, look: u32) -> Grade {
        if self.bypass {
            return Grade::default();
        }
        Grade { lift: self.lift, gamma: self.gamma, gain: self.gain, offset: self.offset, contrast: self.contrast, pivot: self.pivot, saturation: self.saturation, temperature: self.temperature, tint: self.tint, look }
    }

    /// Its ranges, secondaries and what is soloed of it (`target` the object it is of),
    /// as the compositor applies them. Bypassed: nothing.
    pub fn finer(&self, target: u64) -> Finer {
        if self.bypass {
            return Finer::default();
        }
        let of = |c: &Option<Box<Correction>>| c.as_deref().map_or(Grade::default(), |c| c.grade(0));
        let mut secondaries = [None; SECONDARIES];
        for (place, s) in self.secondaries.iter().enumerate().take(SECONDARIES) {
            if !s.off {
                secondaries[place] = Some(Secondary { pick: s.pick, grade: s.controls.grade(0) });
            }
        }
        let solo = solo().filter(|s| s.0 == target).map_or(Solo::None, |s| s.1);
        // A soloed secondary shows what it picks whether it is switched off or not.
        if let Solo::Secondary(n) = solo
            && let Some(s) = self.secondaries.get(n)
        {
            secondaries[n] = Some(Secondary { pick: s.pick, grade: s.controls.grade(0) });
        }
        Finer { tonal: Tonal { ranges: self.ranges, grades: [of(&self.shadows), of(&self.midtones), of(&self.highlights)] }, secondaries, solo }
    }

    /// Its curves as the compositor names them (0: none, or bypassed), held for
    /// `target` until its curves next change.
    pub fn curves_id(&self, target: u64) -> u32 {
        let mut held = HELD.lock().unwrap();
        if self.bypass || self.curves.is_neutral() {
            let_go(held.remove(&target));
            return 0;
        }
        let h = compositor::curve_tables::register(self.curves.tables());
        let id = h.id;
        if let Some(old) = held.insert(target, h)
            && old.id != id
        {
            let_go(Some(old));
        }
        id
    }

    /// Kept to a window: the matte source, and the grade outside it (None: everywhere).
    pub fn isolate(&self) -> Option<(u32, Grade)> {
        (self.inside != 0).then(|| (self.inside, if self.bypass { Grade::default() } else { self.outside.as_deref().map_or(Grade::default(), |o| o.grade(0)) }))
    }

    /// Its grade for a picture whose look LUT is in one of `libraries` (its media's; the
    /// project's own for an adjustment layer; none for a title), in a project that works
    /// in ACES or not. A look that cannot be found or used is left off, the problem
    /// returned.
    pub fn resolve(&self, libraries: &[PathBuf], aces: bool) -> (Grade, Option<String>) {
        let Some(name) = self.look.as_ref().filter(|_| !self.bypass) else { return (self.grade(0), None) };
        let at = |lib: &PathBuf| lib.join(crate::colour::LUTS).join(name);
        let Some(lib) = libraries.iter().find(|l| at(l).is_file()).or(libraries.first()) else { return (self.grade(0), Some(format!("look {name} is not applied to a title"))) };
        match crate::colour::look_id(&at(lib), aces) {
            Ok(id) => (self.grade(id), None),
            Err(e) => (self.grade(0), Some(format!("{e:#}"))),
        }
    }
}

/// A part of a correction (outside its window, a range, a secondary's controls) with
/// the controls `json` names set: basic controls only.
fn part(now: Option<&Correction>, json: &serde_json::Value, what: &str) -> Result<Correction> {
    for bad in WHOLE_ONLY {
        if json.get(bad).is_some() {
            bail!(tx!("{what} has no {bad}: its controls only"));
        }
    }
    now.cloned().unwrap_or_default().merged(json)
}

/// A secondary from its JSON: what it picks (hues in degrees) and its controls.
fn picked(j: &serde_json::Value) -> Result<Picked> {
    let Some(o) = j.as_object() else { bail!(tx!("a secondary is an object: what it picks and its controls")) };
    let mut q = Qualifier::default();
    let (mut controls, mut off) = (Correction::default(), false);
    let number = |name: &str, v: &serde_json::Value, lo: f64, hi: f64| v.as_f64().filter(|x| (lo..=hi).contains(x)).map(|x| x as f32).ok_or_else(|| anyhow::anyhow!(tx!("a secondary's {name} runs from {lo} to {hi}")));
    let pair = |name: &str, v: &serde_json::Value| -> Result<[f32; 2]> {
        let a: Vec<f64> = v.as_array().map(|a| a.iter().filter_map(|x| x.as_f64()).collect()).unwrap_or_default();
        if a.len() != 2 || a.iter().any(|x| !(0.0..=1.0).contains(x)) || a[0] > a[1] {
            bail!(tx!("a secondary's {name} is [from, to], each 0 to 1"));
        }
        Ok([a[0] as f32, a[1] as f32])
    };
    for (k, v) in o {
        match k.as_str() {
            "hue" => q.hue = number(k, v, 0.0, 360.0)? / 360.0,
            "hue_width" => q.hue_width = number(k, v, 0.0, 180.0)? / 360.0,
            "hue_soft" => q.hue_soft = number(k, v, 0.0, 180.0)? / 360.0,
            "saturation" => q.saturation = pair(k, v)?,
            "saturation_soft" => q.saturation_soft = number(k, v, 0.0, 1.0)?,
            "luma" => q.luma = pair(k, v)?,
            "luma_soft" => q.luma_soft = number(k, v, 0.0, 1.0)?,
            "invert" => q.invert = v.as_bool().ok_or_else(|| anyhow::anyhow!(tx!("a secondary's invert is true or false")))?,
            "off" => off = v.as_bool().ok_or_else(|| anyhow::anyhow!(tx!("a secondary's off is true or false")))?,
            "controls" => controls = part(None, v, "a secondary's controls")?,
            _ => bail!(tx!("a secondary has hue, hue_width, hue_soft, saturation, saturation_soft, luma, luma_soft, invert, off and controls, not {k:?}")),
        }
    }
    Ok(Picked { pick: q, controls: Box::new(controls), off })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn only_what_is_changed_is_kept() {
        let c = Correction::default().merged(&serde_json::json!({"gain": [1.1, 1.0, 0.9], "saturation": 1.2, "look": "warm.cube"})).unwrap();
        let Some(Value::Map(m)) = c.to_value() else { panic!() };
        assert_eq!(m.keys().cloned().collect::<Vec<_>>(), ["gain", "look", "saturation"]);
        let mut props = Props::new();
        props.insert(CORRECTION.into(), Value::Map(m));
        assert_eq!(Correction::of(&props), c, "read back as set");
        assert_eq!(Correction::default().to_value(), None);
        // Setting some keeps the rest; a look of null takes it off.
        let d = c.merged(&serde_json::json!({"lift": [0.1, 0.1, 0.1], "look": null})).unwrap();
        assert_eq!((d.gain, d.lift, d.look), (c.gain, [0.1; 3], None));
    }

    #[test]
    fn wrong_values_are_refused() {
        let d = Correction::default();
        for bad in [serde_json::json!({"gain": 1.0}), serde_json::json!({"gain": [1, 1]}), serde_json::json!({"saturation": 9}), serde_json::json!({"hue": 1}), serde_json::json!({"look": "../x.cube"}), serde_json::json!([1])] {
            assert!(d.merged(&bad).is_err(), "{bad}");
        }
    }

    #[test]
    fn a_window_and_what_is_outside_it() {
        let c = Correction::default().merged(&serde_json::json!({"gain": [1.5, 1.5, 1.5], "inside": 2, "outside": {"saturation": 0}})).unwrap();
        let (id, out) = c.isolate().unwrap();
        assert_eq!((id, out.saturation), (2, 0.0));
        let mut props = Props::new();
        props.insert(CORRECTION.into(), c.to_value().unwrap());
        assert_eq!(Correction::of(&props), c, "read back as set");
        assert!(Correction::default().merged(&serde_json::json!({"outside": {"look": "x.cube"}})).is_err());
        let off = c.merged(&serde_json::json!({"inside": 0, "outside": null})).unwrap();
        assert!(off.isolate().is_none() && off.outside.is_none());
    }

    #[test]
    fn bypassed_it_plays_as_it_is() {
        let c = Correction { saturation: 0.0, bypass: true, ..Correction::default() };
        assert!(c.grade(0).is_neutral());
        assert!(!Correction { bypass: false, ..c }.grade(0).is_neutral());
    }

    #[test]
    fn curves_ranges_and_secondaries_are_kept_and_read_back() {
        let set = serde_json::json!({
            "curves": {"master": [[0.75, 0.9], [0.25, 0.2]], "hue_saturation": [[0.3, 0.1]]},
            "ranges": {"shadows": 0.25, "highlights_soft": 0.1},
            "shadows": {"offset": [0.05, 0.0, -0.05]},
            "secondaries": [{"hue": 120.0, "hue_width": 30.0, "hue_soft": 15.0, "saturation": [0.2, 1.0], "luma": [0.1, 0.9], "controls": {"saturation": 0.5}}, {"invert": true, "off": true}],
        });
        let c = Correction::default().merged(&set).unwrap();
        assert_eq!(c.curves.master.points, vec![[0.25, 0.2], [0.75, 0.9]], "sorted");
        assert_eq!((c.ranges.shadows, c.ranges.shadows_soft, c.ranges.highlights_soft), (0.25, Ranges::default().shadows_soft, 0.1));
        assert_eq!(c.secondaries.len(), 2);
        let mut props = Props::new();
        props.insert(CORRECTION.into(), c.to_value().unwrap());
        assert_eq!(Correction::of(&props), c, "read back as set");
        let Some(Value::Map(m)) = c.to_value() else { panic!() };
        assert_eq!(m.keys().cloned().collect::<Vec<_>>(), ["curves", "ranges", "secondaries", "shadows"], "only what is changed is kept");
        // What the compositor is given: the shadows' grade, the first secondary (the
        // second is off), nothing soloed.
        let f = c.finer(7);
        assert!(f.tonal.grades[0].offset == [0.05, 0.0, -0.05] && f.tonal.grades[1].is_neutral());
        assert!(f.secondaries[0].is_some_and(|s| s.grade.saturation == 0.5 && (s.pick.hue - 1.0 / 3.0).abs() < 1e-6) && f.secondaries[1].is_none() && f.solo == Solo::None);
        // Soloed, for its own object alone, a secondary switched off shown all the same.
        set_solo(7, Solo::Secondary(1));
        assert!(c.finer(7).solo == Solo::Secondary(1) && c.finer(7).secondaries[1].is_some() && c.finer(8).solo == Solo::None);
        set_solo(7, Solo::None);
        assert_eq!(c.finer(7).solo, Solo::None);
        // Its curves held by number while they are its curves.
        let id = c.curves_id(7);
        assert!(id != 0 && compositor::curve_tables::get(id).is_some() && c.curves_id(7) == id);
        let off = c.merged(&serde_json::json!({"curves": null, "shadows": null, "secondaries": null, "ranges": null})).unwrap();
        // Let go of, they are held a little longer: a layer described with them may still
        // be on its way to the picture.
        assert!(off.is_default() && off.curves_id(7) == 0 && compositor::curve_tables::get(id).is_some(), "let go, and held for frames on their way");
        let other = c.merged(&serde_json::json!({"curves": {"master": [[0.5, 0.6]]}})).unwrap();
        let (a, b) = (c.curves_id(9), other.curves_id(9));
        assert!(a != b && compositor::curve_tables::get(a).is_some() && compositor::curve_tables::get(b).is_some(), "changed: the ones before are there for the frame in flight");
        assert!(Correction { bypass: true, ..c.clone() }.finer(7) == Finer::default() && Correction { bypass: true, ..c }.curves_id(7) == 0);
        for bad in [
            serde_json::json!({"curves": {"purple": []}}),
            serde_json::json!({"curves": {"red": [[0.5, 1.5]]}}),
            serde_json::json!({"ranges": {"shadows": 0.8, "highlights": 0.2}}),
            serde_json::json!({"shadows": {"look": "x.cube"}}),
            serde_json::json!({"shadows": {"curves": {}}}),
            serde_json::json!({"secondaries": [{}, {}, {}, {}, {}]}),
            serde_json::json!({"secondaries": [{"hue": 400}]}),
            serde_json::json!({"secondaries": [{"luma": [0.8, 0.2]}]}),
            serde_json::json!({"secondaries": [{"controls": {"secondaries": []}}]}),
        ] {
            assert!(Correction::default().merged(&bad).is_err(), "{bad}");
        }
    }
}
