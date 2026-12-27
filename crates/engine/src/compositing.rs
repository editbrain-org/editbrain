//! An item's Transform and compositing: where its picture goes and how it lands on what
//! is below. Kept as the `COMPOSITE` property, a map of the settings not at their
//! default (as a correction is); playback turns it into the compositor's
//! media::composite::Transform and Compositing. A sequence's `BLEND_LINEAR` property
//! makes its blends work in linear light.
//!
//! Settings, as JSON: "position" [x, y] in sequence pixels from where the picture is
//! placed; "scale" a factor, or [x, y]; "rotation" degrees clockwise; "anchor" [x, y],
//! the point it scales and turns about, from the placed picture's center; "flip" [h, v];
//! "crop" [left, right, top, bottom] as fractions of the picture; "opacity" 0 to 1;
//! "blend" a mode's name (media::composite::BlendMode); "alpha" use, ignore or invert;
//! the frame (media::composite::Frame): "corner_radius" pixels; "border" on or off,
//! "border_width" pixels, "border_colour" [r, g, b], "border_opacity", "border_place"
//! outside, centre or inside; "shadow" on or off, "shadow_colour", "shadow_opacity",
//! "shadow_distance" pixels at "shadow_angle" degrees clockwise from the right,
//! "shadow_softness" pixels. Its effects (media::effects), in order: "effects" a list
//! of {"effect": blur, sharpen, vignette, mosaic or despill, "on": true or false, and its
//! settings by name (a blur's "direction" both, horizontal or vertical)}, the whole list
//! set at once. Its mask: "mask_shape" none, rectangle or ellipse; "mask_centre" [x, y]
//! and "mask_size" [width, height] as shares of the picture; "mask_feather" pixels;
//! "mask_invert" true or false. Its track matte: "matte_track" a picture track's id in
//! its sequence (0 none), whose picture, drawn alone, keeps it where "matte" says: alpha,
//! alpha_inverted, luma or luma_inverted. A track something takes its matte from is not
//! shown itself, unless its `MATTE_SHOWN` property says to show it too.

use text::tx;
use std::collections::BTreeMap;

use anyhow::{Result, bail, ensure};
use media::composite::{AlphaMode, BlendMode, BorderPlace, Compositing, Frame, Transform};
use media::effects::{DIRECTIONS, Effect, EffectKind, Effects, MAX_EFFECTS, Mask, MaskShape, MatteMode};
use timeline::clip::COMPOSITE;
use timeline::{Props, Value};

/// A sequence's property: blend in linear light (true), else on gamma-encoded values.
pub const BLEND_LINEAR: &str = "editbrain.blend_linear";

/// An item's settings.
#[derive(Clone, Copy, Debug, Default, PartialEq)]
pub struct ItemComposite {
    pub transform: Transform,
    pub comp: Compositing,
    pub frame: Frame,
    pub effects: Effects,
    pub mask: Mask,
    /// The track its matte is from (0: none), and how it is read.
    pub matte_track: u64,
    pub matte: MatteMode,
    /// Its matte stack (crate::matte, the item's `MATTE` property): when it has sources,
    /// in place of the one mask above; its track source, if any, is `matte_track`.
    pub stack: media::matte::MatteStack,
}

/// The settings keyframes can move, with how many numbers each has and its range (scale
/// may have one, for both ways); an effect's settings are "effect.<n>.<setting>".
pub const KEYABLE: [(&str, usize, f64, f64); 19] = [
    ("corners", 8, -2.0, 3.0),
    ("position", 2, -100_000.0, 100_000.0),
    ("scale", 2, 0.001, 100.0),
    ("rotation", 1, -36_000.0, 36_000.0),
    ("anchor", 2, -100_000.0, 100_000.0),
    ("crop", 4, 0.0, 1.0),
    ("opacity", 1, 0.0, 1.0),
    ("corner_radius", 1, 0.0, 10_000.0),
    ("border_width", 1, 0.0, 1_000.0),
    ("border_colour", 3, 0.0, 1.0),
    ("border_opacity", 1, 0.0, 1.0),
    ("shadow_colour", 3, 0.0, 1.0),
    ("shadow_opacity", 1, 0.0, 1.0),
    ("shadow_distance", 1, 0.0, 10_000.0),
    ("shadow_angle", 1, -36_000.0, 36_000.0),
    ("shadow_softness", 1, 0.0, 1_000.0),
    ("mask_centre", 2, -10.0, 10.0),
    ("mask_size", 2, 0.0, 10.0),
    ("mask_feather", 1, 0.0, 1_000.0),
];

/// What a picture track's own keys (its montage: the whole track, across its cuts) may
/// move: its opacity, multiplied with each item's own, and its position, scale (one
/// number, the same both ways, so it never skews a turned picture) and rotation, about
/// the frame's center, on top of each item's own Transform.
pub const TRACK_PICTURE_KEYS: [&str; 4] = ["opacity", "position", "scale", "rotation"];

/// `c` (an item's settings at a moment) with its picture track's keys at sequence time
/// `t` on top: its opacity times the track's; its Transform composed with the track's, as
/// if the track's pictures, composited, were moved, scaled and turned about the canvas's
/// center. `centre` is where the item's picture is placed before its own Transform.
pub fn on_track(c: ItemComposite, track_keys: &timeline::keys::Keys, t: timeline::Flicks, canvas: (u32, u32), centre: (f32, f32)) -> ItemComposite {
    let at = |name: &str| track_keys.get(name).and_then(|k| k.value_at(t));
    let mut c = c;
    if let Some(v) = at("opacity") {
        c.comp.opacity = (c.comp.opacity * v[0].clamp(0.0, 1.0) as f32).clamp(0.0, 1.0);
    }
    let pt = at("position").filter(|v| v.len() == 2).map_or([0.0, 0.0], |v| [v[0] as f32, v[1] as f32]);
    let st = at("scale").map_or(1.0, |v| v[0].clamp(0.001, 100.0) as f32);
    let rt = at("rotation").map_or(0.0, |v| v[0].clamp(-36_000.0, 36_000.0) as f32);
    if pt == [0.0, 0.0] && st == 1.0 && rt == 0.0 {
        return c;
    }
    let tr = &mut c.transform;
    let o = (canvas.0 as f32 / 2.0, canvas.1 as f32 / 2.0);
    // Where the item's anchor lands on the canvas, from the canvas's center, turned
    // (clockwise, y down) and scaled by the track's; the item's own scale and turn after it.
    let (ax, ay) = (centre.0 + tr.position[0] + tr.anchor[0] - o.0, centre.1 + tr.position[1] + tr.anchor[1] - o.1);
    let (sin, cos) = rt.to_radians().sin_cos();
    let (nx, ny) = (st * (cos * ax - sin * ay), st * (sin * ax + cos * ay));
    tr.position = [o.0 + pt[0] + nx - centre.0 - tr.anchor[0], o.1 + pt[1] + ny - centre.1 - tr.anchor[1]];
    tr.scale = [tr.scale[0] * st, tr.scale[1] * st];
    tr.rotation += rt;
    c
}

/// The settings a clip's own Transform has (`SOURCE_TRANSFORM`): where its picture goes,
/// nothing of how it lands on what is below, which only a cut has.
pub const SOURCE_NAMES: [&str; 6] = ["position", "scale", "rotation", "anchor", "flip", "crop"];

/// A clip's own Transform from its props: None if it has none (or all at their default).
pub fn source_of(props: &Props) -> Option<Transform> {
    let Some(Value::Map(m)) = props.get(timeline::clip::SOURCE_TRANSFORM) else { return None };
    let json = serde_json::to_value(m).ok()?;
    let t = source_merged(Transform::default(), &json).ok()?;
    (!t.is_identity()).then_some(t)
}

/// A clip's Transform `from` with the settings `json` names set. Refused: a setting only
/// an item in a cut has, a value of the wrong shape or out of its range.
pub fn source_merged(from: Transform, json: &serde_json::Value) -> Result<Transform> {
    let Some(m) = json.as_object() else { bail!(tx!("a clip's Transform is a JSON object of settings")) };
    if let Some(k) = m.keys().find(|k| !SOURCE_NAMES.contains(&k.as_str())) {
        ensure!(!NAMES.contains(&k.as_str()), tx!("a clip's own Transform takes only {settings}: {k} is set on an item in a sequence", settings = SOURCE_NAMES.join(", ")));
        bail!(tx!("no setting {k:?}: a clip's own Transform takes {settings}", settings = SOURCE_NAMES.join(", ")));
    }
    Ok(ItemComposite { transform: from, ..ItemComposite::default() }.merged(json)?.transform)
}

/// A clip's Transform as JSON, every setting.
pub fn source_json(t: &Transform) -> serde_json::Value {
    serde_json::json!({"position": t.position, "scale": t.scale, "rotation": t.rotation, "anchor": t.anchor, "flip": t.flip, "crop": t.crop})
}

/// The property to keep for a clip's Transform: the settings not at their default (None:
/// all are).
pub fn source_value(t: &Transform) -> Option<Value> {
    ItemComposite { transform: Transform { corners: None, ..*t }, ..ItemComposite::default() }.to_value()
}

/// Clip `clip`'s own Transform, a subclip's own else its clip's: None if there is none.
pub fn clip_source(project: &timeline::Project, mut clip: timeline::Id) -> Option<Transform> {
    for _ in 0..8 {
        let o = project.object(clip).ok()?;
        if let Some(t) = source_of(&o.props) {
            return Some(t);
        }
        match o.props.get(timeline::clip::SUBCLIP_OF) {
            Some(Value::Int(of)) if *of > 0 => clip = *of as timeline::Id,
            _ => return None,
        }
    }
    None
}

/// The Transform under item `item`'s own: its clip's (a multicam piece's, its angle's
/// clip's). None for anything not cut from a clip, or a clip with none.
pub fn item_source(project: &timeline::Project, item: &timeline::Item) -> Option<Transform> {
    let timeline::Source::Clip { clip, .. } = &item.source else { return None };
    let of = project.item_angle_clip(item).ok().flatten().map_or(*clip, |(c, _, _)| c);
    clip_source(project, of)
}

/// Item Transform `own` with its clip's `source` under it, for a picture of `size` (the
/// clip's own frame, which `source`'s position and anchor are in pixels of) placed at
/// `rect`: the picture moved by the clip's, then by the item's as ever. The crops are
/// both of the picture, the item's of what the clip's leaves. A turn off the square under
/// an uneven item scale would shear, which a Transform can't: it keeps its right angles.
/// A corner pin lands the clip's moved picture where it lands the placed one.
pub fn over_source(own: Transform, source: &Transform, rect: [f32; 4], size: (u32, u32)) -> Transform {
    let k = if size.0 > 0 { rect[2] / size.0 as f32 } else { 1.0 };
    let src = Transform { position: [source.position[0] * k, source.position[1] * k], anchor: [source.anchor[0] * k, source.anchor[1] * k], crop: [0.0; 4], corners: None, ..*source };
    let mut out = own;
    // The crops, in the picture's own axes: the item's off what the clip's leaves.
    let [sl, sr, st, sb] = source.crop;
    let (w, h) = ((1.0 - sl - sr).max(0.0), (1.0 - st - sb).max(0.0));
    out.crop = [sl + own.crop[0] * w, sr + own.crop[1] * w, st + own.crop[2] * h, sb + own.crop[3] * h];
    if let Some(cs) = own.corners {
        // The pin takes the placed picture's corners to `cs`: the moved picture's corners
        // go where that takes them.
        let from = [[rect[0], rect[1]], [rect[0] + rect[2], rect[1]], [rect[0] + rect[2], rect[1] + rect[3]], [rect[0], rect[1] + rect[3]]];
        let h = media::composite::homography(from.map(|p| [p[0] as f64, p[1] as f64]), cs.map(|p| [p[0] as f64, p[1] as f64]));
        if let Some(h) = h {
            out.corners = Some(from.map(|p| {
                let q = src.forward(rect, p);
                let (x, y) = (q[0] as f64, q[1] as f64);
                let d = h[6] * x + h[7] * y + h[8];
                [((h[0] * x + h[1] * y + h[2]) / d) as f32, ((h[3] * x + h[4] * y + h[5]) / d) as f32]
            }));
        }
        return out;
    }
    // The two as matrices (a turn after a scale and flip), the item's after the clip's.
    let mat = |t: &Transform| {
        let (s, c) = t.rotation.to_radians().sin_cos();
        let (a, b) = (t.scale[0] * if t.flip[0] { -1.0 } else { 1.0 }, t.scale[1] * if t.flip[1] { -1.0 } else { 1.0 });
        [c * a, -s * b, s * a, c * b]
    };
    let (mi, ms) = (mat(&own), mat(&src));
    let m = [mi[0] * ms[0] + mi[1] * ms[2], mi[0] * ms[1] + mi[1] * ms[3], mi[2] * ms[0] + mi[3] * ms[2], mi[2] * ms[1] + mi[3] * ms[3]];
    // Back to a turn after a scale: the turn its first column's, the second's length
    // along the turned upright (negative: flipped top to bottom).
    let sx = (m[0] * m[0] + m[2] * m[2]).sqrt();
    let (cos, sin) = if sx > 0.0 { (m[0] / sx, m[2] / sx) } else { (1.0, 0.0) };
    let sy = -sin * m[1] + cos * m[3];
    out.scale = [sx.max(0.001), sy.abs().max(0.001)];
    out.flip = [false, sy < 0.0];
    out.rotation = sin.atan2(cos).to_degrees();
    // The item's anchor kept: where the two take it is where the one must.
    let a = [rect[0] + rect[2] / 2.0 + own.anchor[0], rect[1] + rect[3] / 2.0 + own.anchor[1]];
    let to = own.forward(rect, src.forward(rect, a));
    out.position = [to[0] - a[0], to[1] - a[1]];
    out
}

/// Keyframes checked before they are kept (`timeline::keys::KEYS`): each setting one
/// that can move (KEYABLE, an effect's "effect.<n>.<setting>", or sound's "level" in dB
/// and "pan" -1 to 1), its values with the numbers it has.
pub fn check_keys(keys: &timeline::keys::Keys) -> Result<()> {
    for (name, curve) in keys {
        let Some(first) = curve.keys.first() else { continue };
        let n = first.value.len();
        let fits = match name.as_str() {
            "level" | "pan" => n == 1,
            // A track's place in a surround mix (buses.rs): each 0 to 1.
            _ if crate::buses::PLACE_KEYS.iter().any(|(k, _)| *k == name) => {
                ensure!(curve.keys.iter().all(|k| k.value.len() == 1 && (0.0..=1.0).contains(&k.value[0])), tx!("{name}'s keyframes run from 0 to 1"));
                true
            }
            // Variable speed (docs/speed-spec.md, step 6): percent, forwards, at times in the
            // clip as every key is.
            "speed" => {
                ensure!(curve.keys.iter().all(|k| k.value.len() == 1 && (1.0..=10000.0).contains(&k.value[0])), tx!("speed's keyframes run from 1% to 10000% (forwards: backwards and freezes are constant speeds)"));
                true
            }
            "scale" => n == 1 || n == 2,
            // Stabilization's strength (stabilize.rs), 0 to 1.
            crate::stabilize::STRENGTH_KEY => {
                ensure!(curve.keys.iter().all(|k| k.value.len() == 1 && (0.0..=1.0).contains(&k.value[0])), tx!("stabilize.strength's keyframes run from 0 to 1"));
                true
            }
            // An audio insert's setting (inserts.rs): its range is its effect's, clamped there.
            _ if name.starts_with("insert.") => {
                ensure!(crate::inserts::key_name_ok(name), tx!("{name}: an insert's setting is \"insert.<id>.<setting>\""));
                n == 1
            }
            _ if name.starts_with("matte.") => {
                let parts = crate::matte::key_parts(name);
                ensure!(parts.is_some(), tx!("{name}: a matte source's setting is \"matte.<id>.<setting>\", setting {settings} or points", settings = crate::matte::KEYED.map(|k| k.0).join(", ")));
                // A drawn shape's "points": the whole shape a key, the same count in each.
                crate::matte::key_fits(name, n) && curve.keys.iter().all(|k| k.value.len() == n)
            }
            _ if name.starts_with("effect.") => {
                let ok = name.split('.').nth(1).is_some_and(|i| i.parse::<usize>().is_ok_and(|i| i < MAX_EFFECTS)) && name.split('.').count() == 3;
                ensure!(ok, tx!("{name}: an effect's setting is \"effect.<n>.<setting>\", n from 0 to {last}", last = MAX_EFFECTS - 1));
                n == 1
            }
            _ => {
                let Some(k) = KEYABLE.iter().find(|k| k.0 == name) else {
                    bail!(tx!("no setting {name:?} has keyframes: {settings}, level, pan, effect.<n>.<setting>, or matte.<id>.<setting>", settings = KEYABLE.map(|k| k.0).join(", ")))
                };
                n == k.1
            }
        };
        ensure!(fits, tx!("{name}'s keyframes have {n} numbers each: not what {name} has"));
        if name == "pan" {
            ensure!(curve.keys.iter().all(|k| (-1.0..=1.0).contains(&k.value[0])), tx!("pan's keyframes run from -1 (left) to 1 (right)"));
        }
    }
    Ok(())
}

/// The names `merged` takes.
const NAMES: [&str; 30] = [
    "corners", "position", "scale", "rotation", "anchor", "flip", "crop", "opacity", "blend", "alpha", "corner_radius", "border", "border_width", "border_colour",
    "border_opacity", "border_place", "shadow", "shadow_colour", "shadow_opacity", "shadow_distance", "shadow_angle", "shadow_softness", "effects",
    "mask_shape", "mask_centre", "mask_size", "mask_feather", "mask_invert", "matte_track", "matte",
];

/// An effect from its JSON: {"effect": kind, "on", and its settings by name}.
fn effect(v: &serde_json::Value) -> Result<Effect> {
    let Some(m) = v.as_object() else { bail!(tx!("an effect is {{\"effect\": its kind, \"on\", its settings}}")) };
    let kinds = || EffectKind::ALL.map(|k| k.name()).join(", ");
    let name = m.get("effect").and_then(|k| k.as_str()).ok_or_else(|| anyhow::anyhow!(tx!("an effect needs \"effect\": {kinds}", kinds = kinds())))?;
    let kind = EffectKind::parse(name).ok_or_else(|| anyhow::anyhow!(tx!("no effect {name:?}: {kinds}", kinds = kinds())))?;
    let mut e = Effect::new(kind);
    for (k, x) in m {
        if k == "effect" {
            continue;
        }
        if k == "on" {
            e.on = yes(k, x)?;
            continue;
        }
        let settings = kind.settings();
        let Some(i) = settings.iter().position(|s| s.0 == k) else {
            bail!(tx!("{name} has no setting {k:?}: on, {settings}", settings = settings.iter().map(|s| s.0).collect::<Vec<_>>().join(", ")))
        };
        e.p[i] = if kind == EffectKind::Blur && k == "direction" {
            let d = x.as_str().and_then(|d| DIRECTIONS.iter().position(|n| n.eq_ignore_ascii_case(d))).ok_or_else(|| anyhow::anyhow!(tx!("a blur's direction is both, horizontal or vertical, not {x}")))?;
            d as f32
        } else {
            let (_, _, lo, hi) = settings[i];
            number(&format!("{name}'s {k}"), x, lo as f64, hi as f64)?
        };
    }
    Ok(e)
}

/// An effect as JSON.
fn effect_json(e: &Effect) -> serde_json::Value {
    let mut m = serde_json::Map::new();
    m.insert("effect".into(), e.kind.name().into());
    m.insert("on".into(), e.on.into());
    for (i, s) in e.kind.settings().iter().enumerate() {
        let v = if e.kind == EffectKind::Blur && s.0 == "direction" { DIRECTIONS[(e.p[i] as usize).min(2)].into() } else { serde_json::json!(e.p[i]) };
        m.insert(s.0.into(), v);
    }
    serde_json::Value::Object(m)
}

fn yes(k: &str, v: &serde_json::Value) -> Result<bool> {
    v.as_bool().ok_or_else(|| anyhow::anyhow!(tx!("{k} is true or false")))
}

fn number(k: &str, v: &serde_json::Value, lo: f64, hi: f64) -> Result<f32> {
    let Some(x) = v.as_f64() else { bail!(tx!("{k} is a number")) };
    if !(lo..=hi).contains(&x) {
        bail!(tx!("{k} runs from {lo} to {hi}, not {x}"));
    }
    Ok(x as f32)
}

fn numbers<const N: usize>(k: &str, v: &serde_json::Value, lo: f64, hi: f64, what: &str) -> Result<[f32; N]> {
    let Some(a) = v.as_array().filter(|a| a.len() == N) else { bail!(tx!("{k} is {what}")) };
    let mut out = [0.0; N];
    for (i, x) in a.iter().enumerate() {
        out[i] = number(k, x, lo, hi)?;
    }
    Ok(out)
}

impl ItemComposite {
    /// An item's, from its props (the default if none, or not readable).
    pub fn of(props: &Props) -> ItemComposite {
        let mut c = match props.get(COMPOSITE) {
            Some(Value::Map(m)) => {
                let json = serde_json::to_value(m).unwrap_or_default();
                ItemComposite::default().merged(&json).unwrap_or_default()
            }
            _ => ItemComposite::default(),
        };
        c.stack = crate::matte::of(props);
        if let Some((track, mode)) = c.stack.track() {
            c.matte_track = track;
            c.matte = mode;
        }
        c
    }

    /// What keeps its picture: its matte stack, else its one mask as a stack.
    pub fn matte_stack(&self) -> media::matte::MatteStack {
        if self.stack.is_empty() {
            // Its one mask, as a stack: the frame's strokes kept with it.
            let mut st = media::matte::MatteStack::from_mask(&self.mask);
            st.paint = self.stack.paint;
            st
        } else {
            self.stack
        }
    }

    /// With the settings `json` names set, the rest kept. Refused: an unknown name, a
    /// value of the wrong shape or out of its range.
    pub fn merged(&self, json: &serde_json::Value) -> Result<ItemComposite> {
        let Some(m) = json.as_object() else { bail!(tx!("a Transform and compositing is a JSON object of settings")) };
        let mut c = *self;
        let t = &mut c.transform;
        for (k, v) in m {
            match k.as_str() {
                "position" => t.position = numbers(k, v, -100_000.0, 100_000.0, "[x, y] in pixels")?,
                "scale" => {
                    t.scale = if v.is_number() {
                        [number(k, v, 0.001, 100.0)?; 2]
                    } else {
                        numbers(k, v, 0.001, 100.0, "a factor, or [x, y] factors")?
                    }
                }
                "rotation" => t.rotation = number(k, v, -36_000.0, 36_000.0)?,
                "anchor" => t.anchor = numbers(k, v, -100_000.0, 100_000.0, "[x, y] in pixels from the picture's center")?,
                "flip" => {
                    let Some(a) = v.as_array().filter(|a| a.len() == 2 && a.iter().all(|b| b.is_boolean())) else { bail!(tx!("flip is [horizontal, vertical], each true or false")) };
                    t.flip = [a[0].as_bool().unwrap(), a[1].as_bool().unwrap()];
                }
                "corners" => {
                    t.corners = if v.is_null() {
                        None
                    } else {
                        let a = numbers::<8>(k, v, -2.0, 3.0, "[x0, y0, x1, y1, x2, y2, x3, y3]: the corners (top left first, going round) as fractions of the canvas")?;
                        Some([[a[0], a[1]], [a[2], a[3]], [a[4], a[5]], [a[6], a[7]]])
                    };
                }
                "crop" => {
                    let [l, r, top, b] = numbers::<4>(k, v, 0.0, 1.0, "[left, right, top, bottom] fractions of the picture")?;
                    if l + r >= 1.0 || top + b >= 1.0 {
                        bail!(tx!("crop leaves nothing of the picture: {l} + {r} across, {top} + {b} down"));
                    }
                    t.crop = [l, r, top, b];
                }
                "opacity" => c.comp.opacity = number(k, v, 0.0, 1.0)?,
                "blend" => {
                    let name = v.as_str().unwrap_or_default();
                    c.comp.blend = BlendMode::parse(name).ok_or_else(|| anyhow::anyhow!(tx!("no blend mode {v}: {modes}", modes = BlendMode::ALL.map(|m| m.name()).join(", "))))?;
                }
                "alpha" => {
                    let name = v.as_str().unwrap_or_default();
                    c.comp.alpha = AlphaMode::parse(name).ok_or_else(|| anyhow::anyhow!(tx!("no alpha mode {v}: use, ignore or invert")))?;
                }
                "corner_radius" => c.frame.radius = number(k, v, 0.0, 10_000.0)?,
                "border" => c.frame.border = yes(k, v)?,
                "border_width" => c.frame.border_width = number(k, v, 0.0, 1_000.0)?,
                "border_colour" | "border_color" => c.frame.border_colour = numbers(k, v, 0.0, 1.0, "[red, green, blue], each 0 to 1")?,
                "border_opacity" => c.frame.border_opacity = number(k, v, 0.0, 1.0)?,
                "border_place" => {
                    let name = v.as_str().unwrap_or_default();
                    c.frame.border_place = BorderPlace::parse(name).ok_or_else(|| anyhow::anyhow!(tx!("no border place {v}: outside, centre or inside")))?;
                }
                "shadow" => c.frame.shadow = yes(k, v)?,
                "shadow_colour" | "shadow_color" => c.frame.shadow_colour = numbers(k, v, 0.0, 1.0, "[red, green, blue], each 0 to 1")?,
                "shadow_opacity" => c.frame.shadow_opacity = number(k, v, 0.0, 1.0)?,
                "shadow_distance" => c.frame.shadow_distance = number(k, v, 0.0, 10_000.0)?,
                "shadow_angle" => c.frame.shadow_angle = number(k, v, -36_000.0, 36_000.0)?,
                "shadow_softness" => c.frame.shadow_softness = number(k, v, 0.0, 1_000.0)?,
                "effects" => {
                    let Some(a) = v.as_array() else { bail!(tx!("effects is a list of effects")) };
                    if a.len() > MAX_EFFECTS {
                        bail!(tx!("an item has at most {MAX_EFFECTS} effects, not {count}", count = a.len()));
                    }
                    c.effects = Effects::from_slice(&a.iter().map(effect).collect::<Result<Vec<_>>>()?);
                }
                "mask_shape" => {
                    let name = v.as_str().unwrap_or_default();
                    c.mask.shape = MaskShape::parse(name).ok_or_else(|| anyhow::anyhow!(tx!("no mask shape {v}: none, rectangle or ellipse")))?;
                }
                "mask_centre" | "mask_center" => c.mask.centre = numbers(k, v, -10.0, 10.0, "[x, y] as shares of the picture")?,
                "mask_size" => c.mask.size = numbers(k, v, 0.0, 10.0, "[width, height] as shares of the picture")?,
                "mask_feather" => c.mask.feather = number(k, v, 0.0, 1_000.0)?,
                "mask_invert" => c.mask.invert = yes(k, v)?,
                "matte_track" => c.matte_track = v.as_u64().ok_or_else(|| anyhow::anyhow!(tx!("matte_track is a picture track's id, or 0 for none")))?,
                "matte" => {
                    let name = v.as_str().unwrap_or_default();
                    c.matte = MatteMode::parse(name).ok_or_else(|| anyhow::anyhow!(tx!("no matte {v}: {modes}", modes = MatteMode::ALL.map(|m| m.name()).join(", "))))?;
                }
                _ => bail!(tx!("no setting {k:?}: {settings}", settings = NAMES.join(", "))),
            }
        }
        Ok(c)
    }

    /// With the settings `keys` has keyframes for, at `t` in the item's clip (source
    /// time): each value kept inside its setting's range (a smooth curve may overshoot);
    /// a setting whose keys don't fit it (another number of parts, an effect it hasn't)
    /// stays as it was. Sound's "level" and "pan" are left to playback's mix.
    pub fn keyed(&self, keys: &timeline::keys::Keys, t: timeline::Flicks) -> ItemComposite {
        let mut c = *self;
        for (name, curve) in keys {
            let Some(v) = curve.value_at(t) else { continue };
            if let Some(rest) = name.strip_prefix("effect.") {
                c.key_effect(rest, &v);
                continue;
            }
            if let Some(rest) = name.strip_prefix("matte.") {
                crate::matte::key(&mut c.stack, rest, &v);
                continue;
            }
            let Some(&(_, parts, lo, hi)) = KEYABLE.iter().find(|k| k.0 == name) else { continue };
            let v: Vec<f64> = v.iter().map(|x| x.clamp(lo, hi)).collect();
            let json = match (name.as_str(), v.len()) {
                (_, 1) if parts == 1 || name == "scale" => serde_json::json!(v[0]),
                (_, n) if n == parts => serde_json::json!(v),
                _ => continue,
            };
            if let Ok(m) = c.merged(&serde_json::json!({ name.as_str(): json })) {
                c = m;
            }
        }
        c
    }

    /// Effect setting "<n>.<setting>" set to `v`'s one number, inside its range.
    fn key_effect(&mut self, rest: &str, v: &[f64]) {
        let Some((n, setting)) = rest.split_once('.') else { return };
        let (Ok(n), [x]) = (n.parse::<usize>(), v) else { return };
        if n >= self.effects.n as usize || setting == "direction" {
            return;
        }
        let e = &mut self.effects.list[n];
        if let Some(i) = e.kind.settings().iter().position(|s| s.0 == setting) {
            let (_, _, lo, hi) = e.kind.settings()[i];
            e.p[i] = (*x as f32).clamp(lo, hi);
        }
    }

    /// Every setting, as JSON.
    pub fn to_json(&self) -> serde_json::Value {
        let t = &self.transform;
        let f = &self.frame;
        serde_json::json!({
            "position": t.position, "scale": t.scale, "rotation": t.rotation, "anchor": t.anchor,
            "flip": t.flip, "crop": t.crop, "corners": t.corners.map(|c| c.iter().flatten().copied().collect::<Vec<f32>>()),
            "opacity": self.comp.opacity, "blend": self.comp.blend.name(), "alpha": self.comp.alpha.name(),
            "corner_radius": f.radius, "border": f.border, "border_width": f.border_width, "border_colour": f.border_colour,
            "border_opacity": f.border_opacity, "border_place": f.border_place.name(), "shadow": f.shadow, "shadow_colour": f.shadow_colour,
            "shadow_opacity": f.shadow_opacity, "shadow_distance": f.shadow_distance, "shadow_angle": f.shadow_angle, "shadow_softness": f.shadow_softness,
            "effects": self.effects.as_slice().iter().map(effect_json).collect::<Vec<_>>(),
            "mask_shape": self.mask.shape.name(), "mask_centre": self.mask.centre, "mask_size": self.mask.size,
            "mask_feather": self.mask.feather, "mask_invert": self.mask.invert,
            "matte_track": self.matte_track, "matte": self.matte.name(),
        })
    }

    /// The property to keep: the settings not at their default (None: all are).
    pub fn to_value(&self) -> Option<Value> {
        let d = ItemComposite::default().to_json();
        let m: BTreeMap<String, Value> = self
            .to_json()
            .as_object()?
            .iter()
            .filter(|(k, v)| d[k.as_str()] != **v)
            .filter_map(|(k, v)| Some((k.clone(), serde_json::from_value(v.clone()).ok()?)))
            .collect();
        (!m.is_empty()).then_some(Value::Map(m))
    }

    pub fn is_default(&self) -> bool {
        *self == ItemComposite::default()
    }
}

/// Whether a sequence blends in linear light.
pub fn linear(props: &Props) -> bool {
    matches!(props.get(BLEND_LINEAR), Some(Value::Bool(true)))
}

/// A picture track's property: shown as well as used as a track matte (true), else
/// only used, not shown (the default).
pub const MATTE_SHOWN: &str = "editbrain.matte_shown";

pub fn matte_shown(props: &Props) -> bool {
    matches!(props.get(MATTE_SHOWN), Some(Value::Bool(true)))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_clips_transform_goes_under_its_items() {
        let rect = [240.0, 0.0, 1440.0, 1080.0];
        let size = (2880, 2160); // the clip's frame, twice the placed picture
        let points = [[240.0, 0.0], [1680.0, 0.0], [960.0, 540.0], [300.0, 1000.0]];
        let scaled = |s: &Transform| Transform { position: [s.position[0] / 2.0, s.position[1] / 2.0], anchor: [s.anchor[0] / 2.0, s.anchor[1] / 2.0], ..*s };
        let check = |own: Transform, src: Transform, what: &str| {
            let got = over_source(own, &src, rect, size);
            for p in points {
                let want = own.forward(rect, scaled(&src).forward(rect, p));
                let is = got.forward(rect, p);
                assert!((want[0] - is[0]).abs() < 0.05 && (want[1] - is[1]).abs() < 0.05, "{what}: {p:?} to {is:?}, not {want:?}");
            }
            got
        };
        let none = Transform::default();
        let src = Transform { position: [200.0, -80.0], scale: [1.5, 1.5], rotation: 20.0, anchor: [100.0, 40.0], ..none };
        check(none, src, "the clip's alone");
        let own = Transform { position: [-60.0, 30.0], scale: [0.5, 0.5], rotation: -35.0, anchor: [20.0, -10.0], ..none };
        let got = check(own, src, "an item's on top");
        assert_eq!(got.anchor, own.anchor, "the item's anchor is kept");
        check(Transform { scale: [2.0, 0.5], rotation: 15.0, ..none }, Transform { position: [10.0, 0.0], scale: [1.2, 0.8], ..none }, "uneven scales, the clip unturned");
        check(Transform { flip: [true, false], rotation: 10.0, ..none }, Transform { flip: [false, true], rotation: 25.0, scale: [1.1, 1.1], ..none }, "flips both ways");
        check(Transform { scale: [2.0, 0.5], ..none }, Transform { rotation: 90.0, ..none }, "a quarter turn under an uneven scale");
        // The crops: the item's off what the clip's leaves.
        let c = over_source(Transform { crop: [0.5, 0.0, 0.0, 0.25], ..none }, &Transform { crop: [0.2, 0.2, 0.0, 0.2], ..none }, rect, size);
        let want = [0.5, 0.2, 0.0, 0.4];
        assert!(c.crop.iter().zip(want).all(|(a, b)| (a - b).abs() < 1e-6), "{:?}", c.crop);
        // A corner pin: the moved picture's corners where the pin takes them.
        let pin = Transform { corners: Some([[0.1, 0.1], [0.9, 0.2], [0.8, 0.9], [0.2, 0.8]]), ..none };
        assert_eq!(over_source(pin, &none, rect, size).corners.map(|c| c.map(|p| p.map(|v| (v * 1e4).round()))), pin.corners.map(|c| c.map(|p| p.map(|v| (v * 1e4).round()))), "nothing under it: the pin as it was");
        assert_ne!(over_source(pin, &src, rect, size).corners, pin.corners);
    }

    #[test]
    fn a_clips_transform_is_kept_and_refuses_what_only_a_cut_has() {
        let t = source_merged(Transform::default(), &serde_json::json!({"position": [10, -4], "scale": 1.25, "flip": [true, false]})).unwrap();
        let mut props = Props::new();
        props.insert(timeline::clip::SOURCE_TRANSFORM.into(), source_value(&t).unwrap());
        assert_eq!(source_of(&props), Some(t));
        assert!(source_value(&Transform::default()).is_none(), "nothing kept when all is as it was");
        let e = source_merged(t, &serde_json::json!({"opacity": 0.5})).unwrap_err().to_string();
        assert!(e.contains("item in a sequence"), "{e}");
        assert!(source_merged(t, &serde_json::json!({"corners": null})).is_err() && source_merged(t, &serde_json::json!({"wobble": 1})).is_err());
    }

    #[test]
    fn a_tracks_transform_goes_on_top_of_its_items() {
        let tk = timeline::keys::parse(&serde_json::json!({"rotation": [{"at": 0, "v": 180}], "scale": [{"at": 0, "v": 2.0}], "opacity": [{"at": 0, "v": 0.5}]})).unwrap();
        // An item moved 50 right at half size, its anchor 10 down, placed in the middle of a 640x360 canvas.
        let item = ItemComposite::default().merged(&serde_json::json!({"position": [50, 0], "scale": 0.5, "anchor": [0, 10], "opacity": 0.8})).unwrap();
        let c = on_track(item, &tk, 0, (640, 360), (320.0, 180.0));
        // Its anchor was at (50, 10) from the center: turned 180 and doubled, (-100, -20).
        assert!((c.transform.position[0] - (-100.0 - 0.0)).abs() < 1e-3 && (c.transform.position[1] - (-20.0 - 10.0)).abs() < 1e-3, "{:?}", c.transform.position);
        assert_eq!((c.transform.scale, c.transform.rotation), ([1.0, 1.0], 180.0));
        assert!((c.comp.opacity - 0.4).abs() < 1e-6, "opacities multiply");
        assert_eq!(on_track(item, &timeline::keys::Keys::new(), 0, (640, 360), (320.0, 180.0)), item, "no track keys: as it is");
    }

    #[test]
    fn keyframes_move_settings_inside_their_ranges() {
        const S: i64 = timeline::time::FLICKS_PER_SECOND;
        let keys = timeline::keys::parse(&serde_json::json!({
            "opacity": [{"at": 0, "v": 0.0}, {"at": S, "v": 1.0}],
            "position": [{"at": 0, "v": [0.0, 0.0]}, {"at": 2 * S, "v": [200.0, -100.0]}],
            "scale": [{"at": 0, "v": 1.0}, {"at": S, "v": 2.0}],
            "rotation": [{"at": 0, "v": 1.0, "i": "bezier", "out": [100000.0]}, {"at": S, "v": 2.0}],
            "effect.0.radius": [{"at": 0, "v": 0.0}, {"at": S, "v": 200.0}, {"at": 2 * S, "v": 1000.0}],
            "crop": [{"at": 0, "v": [0.1, 0.1]}],
            "nonsense": [{"at": 0, "v": 3.0}],
        }))
        .unwrap();
        let base = ItemComposite::default().merged(&serde_json::json!({"effects": [{"effect": "blur", "radius": 4}], "blend": "Screen"})).unwrap();
        let c = base.keyed(&keys, S / 2);
        assert!((c.comp.opacity - 0.5).abs() < 1e-6, "{}", c.comp.opacity);
        assert_eq!(c.transform.position, [50.0, -25.0]);
        assert_eq!(c.transform.scale, [1.5, 1.5], "one number scales both ways");
        assert_eq!(c.comp.blend, BlendMode::Screen, "what has no keys stays");
        assert_eq!(c.effects.list[0].p[0], 100.0, "an effect's setting");
        assert_eq!(c.transform.crop, [0.0; 4], "a setting whose keys don't fit it stays");
        assert!(c.transform.rotation <= 36_000.0, "an overshoot kept inside the range");
        let end = base.keyed(&keys, 10 * S);
        assert_eq!((end.comp.opacity, end.effects.list[0].p[0]), (1.0, 250.0), "after the last key its value, inside the range");
        assert_eq!(base.keyed(&timeline::keys::Keys::new(), S), base);
    }

    #[test]
    fn only_what_is_changed_is_kept() {
        let c = ItemComposite::default().merged(&serde_json::json!({"scale": 0.5, "rotation": 15, "blend": "Multiply", "opacity": 0.8})).unwrap();
        assert_eq!((c.transform.scale, c.transform.rotation, c.comp.blend, c.comp.opacity), ([0.5, 0.5], 15.0, BlendMode::Multiply, 0.8));
        let Some(Value::Map(m)) = c.to_value() else { panic!() };
        assert_eq!(m.keys().cloned().collect::<Vec<_>>(), ["blend", "opacity", "rotation", "scale"]);
        let mut props = Props::new();
        props.insert(COMPOSITE.into(), Value::Map(m));
        assert_eq!(ItemComposite::of(&props), c, "read back as set");
        assert_eq!(ItemComposite::default().to_value(), None);
        let f = c.merged(&serde_json::json!({"corner_radius": 12, "border": true, "border_place": "Center", "shadow": true, "shadow_angle": 90})).unwrap();
        assert_eq!((f.frame.radius, f.frame.border, f.frame.border_place, f.frame.shadow, f.frame.shadow_angle), (12.0, true, BorderPlace::Centre, true, 90.0));
        let e = c
            .merged(&serde_json::json!({"effects": [{"effect": "blur", "radius": 4, "direction": "vertical"}, {"effect": "Vignette", "on": false}], "mask_shape": "ellipse", "mask_feather": 3}))
            .unwrap();
        assert_eq!((e.effects.n, e.effects.list[0].p[..2].to_vec(), e.effects.list[1].on, e.mask.shape), (2, vec![4.0, 2.0], false, MaskShape::Ellipse));
        let Some(Value::Map(m)) = e.to_value() else { panic!() };
        let mut props = Props::new();
        props.insert(COMPOSITE.into(), Value::Map(m));
        assert_eq!(ItemComposite::of(&props), e, "effects and mask read back as set");
        let d = c.merged(&serde_json::json!({"position": [10, -4], "blend": "normal"})).unwrap();
        assert_eq!((d.transform.position, d.transform.scale, d.comp.blend), ([10.0, -4.0], [0.5, 0.5], BlendMode::Normal));
    }

    #[test]
    fn wrong_values_are_refused() {
        let d = ItemComposite::default();
        for bad in [
            serde_json::json!({"scale": 0}),
            serde_json::json!({"position": 3}),
            serde_json::json!({"opacity": 2}),
            serde_json::json!({"blend": "sparkle"}),
            serde_json::json!({"alpha": "maybe"}),
            serde_json::json!({"crop": [0.6, 0.5, 0, 0]}),
            serde_json::json!({"flip": [1, 0]}),
            serde_json::json!({"skew": 1}),
            serde_json::json!({"effects": [{"effect": "glow"}]}),
            serde_json::json!({"effects": [{"effect": "blur", "radius": 900}]}),
            serde_json::json!({"effects": [{"effect": "blur", "amount": 1}]}),
            serde_json::json!({"effects": [{"effect": "blur", "direction": "sideways"}]}),
            serde_json::json!({"mask_shape": "star"}),
            serde_json::json!({"border": 1}),
            serde_json::json!({"border_colour": [2, 0, 0]}),
            serde_json::json!({"border_place": "around"}),
            serde_json::json!({"shadow_softness": -1}),
            serde_json::json!([1]),
        ] {
            assert!(d.merged(&bad).is_err(), "{bad}");
        }
    }
}
