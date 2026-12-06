//! Keyframes (docs/titler-spec.md §3.4, phase 2): any number or color of a layer
//! changing over the title's frames.
//!
//! A layer's `keyframes` map a property's path within the layer ("transform.opacity",
//! "transform.position", "transform.scale", "transform.rotation", "fill", "style.size",
//! "style.tracking", "stroke.width", "shadow.opacity", "geometry.size", ...) to its keys,
//! in time order: `{"t": frame, "v": value, "ease": how it leaves, "bez": [x1, y1, x2,
//! y2], "spring": {"damping", "stiffness"}}`. `t` counts frames from the clip's start (a
//! title longer than its design holds its last value; before its first key, its first).
//! Between two keys the value moves as the first's `ease` says: linear, hold (stays till
//! the next), ease_in, ease_out, ease_in_out (CSS's curves), cubic_bezier (`bez`, CSS's
//! control points) or spring (overshooting and settling by the next key). Numbers and
//! lists of numbers are interpolated part by part; colors in linear light.
//!
//! [`at`] gives the document as it is at a frame, every keyframed property set to its
//! value there, for drawing; documents with no keyframes come back as they are.

use serde_json::Value;

use crate::doc::{Color, TitleDoc};

/// Where a cubic Bézier from (0, 0) to (1, 1) with these control points is at x = u.
fn bezier(u: f64, x1: f64, y1: f64, x2: f64, y2: f64) -> f64 {
    let curve = |t: f64, a: f64, b: f64| 3.0 * (1.0 - t) * (1.0 - t) * t * a + 3.0 * (1.0 - t) * t * t * b + t * t * t;
    // Solve x(t) = u by bisection (x is monotonic for x1, x2 in [0, 1]).
    let (mut lo, mut hi) = (0.0, 1.0);
    for _ in 0..40 {
        let mid = (lo + hi) / 2.0;
        if curve(mid, x1.clamp(0.0, 1.0), x2.clamp(0.0, 1.0)) < u {
            lo = mid;
        } else {
            hi = mid;
        }
    }
    curve((lo + hi) / 2.0, y1, y2)
}

/// How far between two keys a value has gone at u (0 to 1 of the time between them).
pub fn eased(u: f64, key: &Value) -> f64 {
    let u = u.clamp(0.0, 1.0);
    match key.get("ease").and_then(Value::as_str).unwrap_or("linear") {
        "hold" => 0.0,
        "ease_in" => bezier(u, 0.42, 0.0, 1.0, 1.0),
        "ease_out" => bezier(u, 0.0, 0.0, 0.58, 1.0),
        "ease_in_out" => bezier(u, 0.42, 0.0, 0.58, 1.0),
        "cubic_bezier" => {
            let b: Vec<f64> = key.get("bez").and_then(Value::as_array).map(|a| a.iter().filter_map(Value::as_f64).collect()).unwrap_or_default();
            if b.len() == 4 { bezier(u, b[0], b[1], b[2], b[3]) } else { u }
        }
        "spring" => {
            let s = key.get("spring");
            let d = s.and_then(|s| s.get("damping")).and_then(Value::as_f64).unwrap_or(6.0);
            let k = s.and_then(|s| s.get("stiffness")).and_then(Value::as_f64).unwrap_or(14.0);
            let x = |u: f64| 1.0 - (-d * u).exp() * (k * u).cos();
            // Settled exactly by the next key.
            x(u) + (1.0 - x(1.0)) * u
        }
        _ => u,
    }
}

fn to_linear(c: f64) -> f64 {
    if c <= 0.04045 { c / 12.92 } else { ((c + 0.055) / 1.055).powf(2.4) }
}

fn to_srgb(c: f64) -> f64 {
    if c <= 0.003_130_8 { c * 12.92 } else { 1.055 * c.powf(1.0 / 2.4) - 0.055 }
}

fn colour(v: &Value) -> Option<[f64; 4]> {
    match v {
        Value::String(s) if s.starts_with('#') => Some(Color::Hex(s.clone()).rgba()),
        _ => None,
    }
}

/// Two values `w` of the way from `a` to `b`: numbers and lists part by part, colors
/// ("#rrggbb") in linear light (returned as sRGB floats), anything else held at `a`.
pub fn mix(a: &Value, b: &Value, w: f64) -> Value {
    if let (Some(x), Some(y)) = (a.as_f64(), b.as_f64()) {
        return Value::from(x + (y - x) * w);
    }
    if let (Some(x), Some(y)) = (colour(a), colour(b)) {
        let out: Vec<f64> = (0..4)
            .map(|i| if i == 3 { x[3] + (y[3] - x[3]) * w } else { to_srgb(to_linear(x[i]) + (to_linear(y[i]) - to_linear(x[i])) * w) })
            .collect();
        return Value::from(out);
    }
    if let (Value::Array(x), Value::Array(y)) = (a, b)
        && x.len() == y.len()
    {
        return Value::Array(x.iter().zip(y).map(|(p, q)| mix(p, q, w)).collect());
    }
    a.clone()
}

/// A property's value at `frame` from its keys (in time order).
pub fn value_at(keys: &[Value], frame: f64) -> Option<Value> {
    let t = |k: &Value| k.get("t").and_then(Value::as_f64).unwrap_or(0.0);
    let first = keys.first()?;
    if frame <= t(first) {
        return first.get("v").cloned();
    }
    let last = keys.last()?;
    if frame >= t(last) {
        return last.get("v").cloned();
    }
    let i = keys.windows(2).position(|w| t(&w[0]) <= frame && frame < t(&w[1]))?;
    let (a, b) = (&keys[i], &keys[i + 1]);
    let u = (frame - t(a)) / (t(b) - t(a)).max(1e-9);
    Some(mix(a.get("v")?, b.get("v")?, eased(u, a)))
}

/// Set `path` ("transform.position") within a layer's JSON to `v`.
fn set_path(layer: &mut Value, path: &str, v: Value) {
    let mut cur = layer;
    let parts: Vec<&str> = path.split('.').collect();
    for (k, p) in parts.iter().enumerate() {
        if k == parts.len() - 1 {
            if let Value::Object(m) = cur {
                m.insert((*p).to_string(), v);
            }
            return;
        }
        if !cur.get(*p).is_some_and(Value::is_object) {
            if let Value::Object(m) = cur {
                m.insert((*p).to_string(), Value::Object(Default::default()));
            } else {
                return;
            }
        }
        cur = cur.get_mut(*p).unwrap();
    }
}

fn apply(layer: &mut Value, frame: f64) {
    if let Some(Value::Object(keys)) = layer.get("keyframes").cloned() {
        for (path, ks) in keys {
            if let Some(arr) = ks.as_array()
                && let Some(v) = value_at(arr, frame)
            {
                set_path(layer, &path, v);
            }
        }
    }
    if let Some(Value::Array(kids)) = layer.get_mut("children") {
        for k in kids {
            apply(k, frame);
        }
    }
}

/// Whether anything in the document is keyframed.
pub fn animated(doc: &TitleDoc) -> bool {
    fn any(v: &Value) -> bool {
        v.get("keyframes").and_then(Value::as_object).is_some_and(|m| !m.is_empty())
            || v.get("animators").and_then(Value::as_array).is_some_and(|a| {
                a.iter().any(|an| an.get("keyframes").and_then(Value::as_object).is_some_and(|m| !m.is_empty()) || an.get("baked").is_some())
            })
            || v.get("children").and_then(Value::as_array).is_some_and(|c| c.iter().any(any))
    }
    baked_layers(doc).is_some_and(|m| !m.is_empty())
        || serde_json::to_value(&doc.layers).ok().and_then(|v| v.as_array().map(|ls| ls.iter().any(any))).unwrap_or(false)
}

/// The document as it is at `frame`: every keyframed property at its value there.
pub fn at(doc: &TitleDoc, frame: i64) -> TitleDoc {
    if !animated(doc) {
        return doc.clone();
    }
    let Ok(mut v) = serde_json::to_value(doc) else { return doc.clone() };
    if let Some(Value::Array(ls)) = v.get_mut("layers") {
        for l in ls.iter_mut() {
            apply(l, frame as f64);
        }
        // A title script's values for this frame, over its layers' own.
        if let Some(m) = baked_layers(doc) {
            let from = doc.script.get("baked").and_then(|b| b.get("from")).and_then(Value::as_i64).unwrap_or(0);
            for (id, props) in m {
                let Some(props) = props.as_object() else { continue };
                for (path, frames) in props {
                    let Some(frames) = frames.as_array().filter(|f| !f.is_empty()) else { continue };
                    let i = (frame - from).clamp(0, frames.len() as i64 - 1) as usize;
                    if !frames[i].is_null() {
                        set_in(ls, id, path, frames[i].clone());
                    }
                }
            }
        }
    }
    serde_json::from_value(v).unwrap_or_else(|_| doc.clone())
}

/// A title script's worked-out values, by layer id.
fn baked_layers(doc: &TitleDoc) -> Option<&serde_json::Map<String, Value>> {
    doc.script.get("baked")?.get("layers")?.as_object()
}

/// Property `path` of the layer with id `id` (anywhere among `ls`) set to `v`.
fn set_in(ls: &mut [Value], id: &str, path: &str, v: Value) -> bool {
    for l in ls {
        if l.get("id").and_then(Value::as_str) == Some(id) {
            set_path(l, path, v);
            return true;
        }
        if let Some(Value::Array(kids)) = l.get_mut("children")
            && set_in(kids, id, path, v.clone())
        {
            return true;
        }
    }
    false
}

/// The last frame anything moves on (its last key), or 0.
pub fn last_key(doc: &TitleDoc) -> i64 {
    fn keyed(m: Option<&serde_json::Map<String, Value>>, best: &mut f64) {
        for ks in m.into_iter().flat_map(|m| m.values()) {
            for k in ks.as_array().into_iter().flatten() {
                *best = best.max(k.get("t").and_then(Value::as_f64).unwrap_or(0.0));
            }
        }
    }
    fn walk(v: &Value, best: &mut f64) {
        keyed(v.get("keyframes").and_then(Value::as_object), best);
        for an in v.get("animators").and_then(Value::as_array).into_iter().flatten() {
            keyed(an.get("keyframes").and_then(Value::as_object), best);
            if let Some(b) = an.get("baked") {
                *best = best.max(baked_end(b));
            }
        }
        for k in v.get("children").and_then(Value::as_array).into_iter().flatten() {
            walk(k, best);
        }
    }
    fn baked_end(b: &Value) -> f64 {
        let from = b.get("from").and_then(Value::as_f64).unwrap_or(0.0);
        let n = b.get("values").or_else(|| b.get("layers")).and_then(Value::as_object).map(|m| {
            m.values().map(|v| v.as_array().map(|a| a.len()).unwrap_or_else(|| v.as_object().map(|o| o.values().filter_map(Value::as_array).map(Vec::len).max().unwrap_or(0)).unwrap_or(0))).max().unwrap_or(0)
        });
        from + n.unwrap_or(0).saturating_sub(1) as f64
    }
    let mut best = 0.0;
    if let Some(b) = doc.script.get("baked") {
        best = baked_end(b);
    }
    if let Ok(Value::Array(ls)) = serde_json::to_value(&doc.layers) {
        for l in &ls {
            walk(l, &mut best);
        }
    }
    best.ceil() as i64
}
