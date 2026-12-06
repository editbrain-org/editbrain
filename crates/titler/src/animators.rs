//! Range animators (docs/titler-spec.md §5.2, phase 3): a text layer's characters, words
//! or lines changed by how far inside a selected range each one is.
//!
//! An animator: `{"name", "selector": {"unit": "chars" | "words" | "lines", "start": 0,
//! "end": 1, "offset": 0, "shape": "square" | "ramp_up" | "ramp_down" | "triangle" |
//! "smooth", "randomize": false, "seed": 7}, "properties": {"opacity", "position": [dx,
//! dy], "scale": [sx, sy], "rotation", "tracking", "fill"}, "keyframes": {"selector.offset":
//! [...]}}`. The units are numbered 0 to n-1 in reading order (shuffled with a seed if
//! `randomize`); unit k spans [k/n, (k+1)/n] of the range 0 to 1. Its amount, 0 to 1: with
//! "square", how much of it lies between start + offset and end + offset; with the other
//! shapes, where its middle lies across that range (ramp_up rising from 0 to 1 over it,
//! ramp_down falling, triangle up then down, smooth a rounded hump), 0 outside it. Each
//! property is moved that far from the unit's own toward the animator's value: opacity
//! from 1, position from no offset, scale from 1 (about the unit's middle), rotation from
//! 0, tracking from none (extra space after it, pushing what follows), fill from the
//! layer's. Animators stack, each on what the last made. Their keyframes animate the
//! selector (start, end, offset) or any property, as a layer's do.
//!
//! A scripted animator (§5.3) carries the Python that made it (`"script": {"code"}`) and
//! what it worked out (`"baked": {"unit", "from", "values": {"opacity": [[per unit] per
//! frame], ...}}`): eb runs the script ahead of time (editbrain.title_scripts), so the
//! engine only reads values, a null leaving that unit as it is. Before its first frame
//! the first values hold, after its last the last.

use serde_json::Value;

use crate::doc::{Paint, TextLayer};
use crate::keys;
use crate::layout::Laid;

/// What the animators make of one glyph.
#[derive(Clone, Debug, PartialEq)]
pub struct Look {
    pub alpha: f64,
    pub offset: [f64; 2],
    pub scale: [f64; 2],
    pub rotation: f64,
    pub fill: Option<[f64; 4]>,
    /// Extra space after this glyph's unit, in layer units (already times the size).
    pub track: f64,
}

impl Default for Look {
    fn default() -> Self {
        Look { alpha: 1.0, offset: [0.0, 0.0], scale: [1.0, 1.0], rotation: 0.0, fill: None, track: 0.0 }
    }
}

/// An animator's field at `frame`: its keyframed value if it has keys for `path`, else its own.
fn field(an: &Value, path: &str, frame: i64) -> Option<Value> {
    if let Some(ks) = an.get("keyframes").and_then(|k| k.get(path)).and_then(Value::as_array)
        && let Some(v) = keys::value_at(ks, frame as f64)
    {
        return Some(v);
    }
    let mut cur = an;
    for p in path.split('.') {
        cur = cur.get(p)?;
    }
    Some(cur.clone())
}

fn num(v: Option<Value>, d: f64) -> f64 {
    v.and_then(|v| v.as_f64()).unwrap_or(d)
}

fn pair(v: Option<Value>, d: [f64; 2]) -> [f64; 2] {
    match v {
        Some(Value::Array(a)) if a.len() >= 2 => [a[0].as_f64().unwrap_or(d[0]), a[1].as_f64().unwrap_or(d[1])],
        Some(Value::Number(n)) => {
            let x = n.as_f64().unwrap_or(d[0]);
            [x, x]
        }
        _ => d,
    }
}

fn colour(v: &Value) -> Option<[f64; 4]> {
    match v {
        Value::String(s) => Some(crate::doc::Color::Hex(s.clone()).rgba()),
        Value::Array(a) => Some(crate::doc::Color::Floats(a.iter().filter_map(Value::as_f64).collect()).rgba()),
        _ => None,
    }
}

/// A seeded shuffle of 0..n: the order units are taken in when randomized.
fn shuffled(n: usize, seed: u64) -> Vec<usize> {
    let mut order: Vec<usize> = (0..n).collect();
    let mut s = seed.wrapping_mul(6364136223846793005).wrapping_add(1442695040888963407);
    for i in (1..n).rev() {
        s = s.wrapping_mul(6364136223846793005).wrapping_add(1442695040888963407);
        let j = ((s >> 33) % (i as u64 + 1)) as usize;
        order.swap(i, j);
    }
    order
}

/// Unit k's amount (0 to 1) of n, for a selector from `a` to `b` of `shape`.
pub fn amount(k: usize, n: usize, a: f64, b: f64, shape: &str) -> f64 {
    if n == 0 {
        return 0.0;
    }
    let (lo, hi) = (a.min(b), a.max(b));
    let (u0, u1) = (k as f64 / n as f64, (k + 1) as f64 / n as f64);
    if shape == "square" {
        return ((u1.min(hi) - u0.max(lo)).max(0.0) * n as f64).clamp(0.0, 1.0);
    }
    let c = (u0 + u1) / 2.0;
    if c < lo || c > hi || hi <= lo {
        return 0.0;
    }
    let t = (c - lo) / (hi - lo);
    match shape {
        "ramp_up" => t,
        "ramp_down" => 1.0 - t,
        "triangle" => 1.0 - (2.0 * t - 1.0).abs(),
        "smooth" => 0.5 - 0.5 * (2.0 * std::f64::consts::PI * t).cos(),
        _ => 1.0,
    }
}

/// Each glyph's look at `frame` from the layer's animators, in the layout's glyph order;
/// None if it has none.
pub fn looks(layer: &TextLayer, laid: &Laid, frame: i64) -> Option<Vec<Look>> {
    if layer.animators.is_empty() || laid.glyphs.is_empty() {
        return None;
    }
    let base_fill = layer.fill.solid().unwrap_or([1.0; 4]);
    let size = layer.style.size;
    let mut out = vec![Look::default(); laid.glyphs.len()];
    for an in &layer.animators {
        if let Some(baked) = an.get("baked") {
            apply_baked(baked, laid, frame, size, base_fill, &mut out);
            continue;
        }
        let unit = field(an, "selector.unit", frame).and_then(|v| v.as_str().map(str::to_string)).unwrap_or_else(|| "chars".into());
        // Each glyph's unit number, in reading order.
        let key = |g: &crate::layout::Glyph| match unit.as_str() {
            "words" => g.word_index,
            "lines" => g.line_index,
            _ => g.char_index,
        };
        let mut ids: Vec<usize> = laid.glyphs.iter().map(key).collect();
        ids.sort_unstable();
        ids.dedup();
        let n = ids.len();
        let order = if field(an, "selector.randomize", frame).and_then(|v| v.as_bool()).unwrap_or(false) {
            shuffled(n, num(field(an, "selector.seed", frame), 7.0) as u64)
        } else {
            (0..n).collect()
        };
        let off = num(field(an, "selector.offset", frame), 0.0);
        let a = num(field(an, "selector.start", frame), 0.0) + off;
        let b = num(field(an, "selector.end", frame), 1.0) + off;
        let shape = field(an, "selector.shape", frame).and_then(|v| v.as_str().map(str::to_string)).unwrap_or_else(|| "square".into());
        let op = field(an, "properties.opacity", frame).and_then(|v| v.as_f64());
        let pos = field(an, "properties.position", frame).map(|v| pair(Some(v), [0.0, 0.0]));
        let sc = field(an, "properties.scale", frame).map(|v| pair(Some(v), [1.0, 1.0]));
        let rot = field(an, "properties.rotation", frame).and_then(|v| v.as_f64());
        let tr = field(an, "properties.tracking", frame).and_then(|v| v.as_f64());
        let fill = field(an, "properties.fill", frame).and_then(|v| colour(&v));
        for (gi, g) in laid.glyphs.iter().enumerate() {
            let k = ids.binary_search(&key(g)).unwrap_or(0);
            let w = amount(order[k], n, a, b, &shape);
            if w <= 0.0 {
                continue;
            }
            let l = &mut out[gi];
            if let Some(o) = op {
                l.alpha *= 1.0 + (o - 1.0) * w;
            }
            if let Some(p) = pos {
                l.offset = [l.offset[0] + p[0] * w, l.offset[1] + p[1] * w];
            }
            if let Some(s) = sc {
                l.scale = [l.scale[0] * (1.0 + (s[0] - 1.0) * w), l.scale[1] * (1.0 + (s[1] - 1.0) * w)];
            }
            if let Some(r) = rot {
                l.rotation += r * w;
            }
            if let Some(t) = tr {
                l.track += t * size * w;
            }
            if let Some(f) = fill {
                let from = l.fill.unwrap_or(base_fill);
                l.fill = Some([0, 1, 2, 3].map(|i| from[i] + (f[i] - from[i]) * w));
            }
        }
    }
    Some(out)
}

/// A glyph's unit number of `unit` ("chars", "words" or "lines").
fn unit_of(g: &crate::layout::Glyph, unit: &str) -> usize {
    match unit {
        "words" => g.word_index,
        "lines" => g.line_index,
        _ => g.char_index,
    }
}

/// A scripted animator's worked-out values at `frame`, onto each glyph's look.
fn apply_baked(baked: &Value, laid: &Laid, frame: i64, size: f64, base_fill: [f64; 4], out: &mut [Look]) {
    let unit = baked.get("unit").and_then(Value::as_str).unwrap_or("chars");
    let from = baked.get("from").and_then(Value::as_i64).unwrap_or(0);
    let Some(values) = baked.get("values").and_then(Value::as_object) else { return };
    let mut ids: Vec<usize> = laid.glyphs.iter().map(|g| unit_of(g, unit)).collect();
    ids.sort_unstable();
    ids.dedup();
    // Each property's values for this frame, per unit.
    let row = |prop: &str| -> Option<&Vec<Value>> {
        let frames = values.get(prop)?.as_array()?;
        if frames.is_empty() {
            return None;
        }
        let i = (frame - from).clamp(0, frames.len() as i64 - 1) as usize;
        frames[i].as_array()
    };
    let rows: Vec<(&str, &Vec<Value>)> = ["opacity", "position", "scale", "rotation", "tracking", "fill"].iter().filter_map(|p| row(p).map(|r| (*p, r))).collect();
    for (gi, g) in laid.glyphs.iter().enumerate() {
        let k = ids.binary_search(&unit_of(g, unit)).unwrap_or(0);
        let l = &mut out[gi];
        for (prop, r) in &rows {
            let Some(v) = r.get(k).filter(|v| !v.is_null()) else { continue };
            match *prop {
                "opacity" => l.alpha *= v.as_f64().unwrap_or(1.0),
                "position" => {
                    let p = pair(Some(v.clone()), [0.0, 0.0]);
                    l.offset = [l.offset[0] + p[0], l.offset[1] + p[1]];
                }
                "scale" => {
                    let s = pair(Some(v.clone()), [1.0, 1.0]);
                    l.scale = [l.scale[0] * s[0], l.scale[1] * s[1]];
                }
                "rotation" => l.rotation += v.as_f64().unwrap_or(0.0),
                "tracking" => l.track += v.as_f64().unwrap_or(0.0) * size,
                "fill" => {
                    if let Some(c) = colour(v) {
                        let _ = base_fill;
                        l.fill = Some(c);
                    }
                }
                _ => {}
            }
        }
    }
}

/// A text layer's characters, words and lines, for a script: {"chars": [{"index", "text",
/// "bounds": [x0, y0, x1, y1]}], "words": [...], "lines": [...]}, bounds in the layer's
/// units (frame heights), in reading order: the units a scripted animator is given.
pub fn units(layer: &TextLayer, laid: &Laid) -> Value {
    let content = &layer.content;
    let ch = |ci: usize| content.get(ci..).and_then(|s| s.chars().next()).unwrap_or(' ');
    let mut out = serde_json::Map::new();
    for unit in ["chars", "words", "lines"] {
        let mut groups: std::collections::BTreeMap<usize, (Vec<usize>, [f64; 4])> = Default::default();
        for g in &laid.glyphs {
            let e = groups.entry(unit_of(g, unit)).or_insert((Vec::new(), [f64::MAX, f64::MAX, f64::MIN, f64::MIN]));
            if !e.0.contains(&g.char_index) {
                e.0.push(g.char_index);
            }
            if g.ink[2] > g.ink[0] {
                e.1 = [e.1[0].min(g.ink[0]), e.1[1].min(g.ink[1]), e.1[2].max(g.ink[2]), e.1[3].max(g.ink[3])];
            }
        }
        let list: Vec<Value> = groups
            .into_values()
            .enumerate()
            .map(|(i, (mut cs, b))| {
                cs.sort_unstable();
                let text: String = if unit == "chars" {
                    cs.iter().map(|&c| ch(c)).collect()
                } else {
                    let (a, z) = (cs[0], *cs.last().unwrap());
                    let end = z + ch(z).len_utf8();
                    content.get(a..end).unwrap_or("").to_string()
                };
                let b = if b[0] == f64::MAX { [0.0; 4] } else { b };
                serde_json::json!({"index": i, "text": text, "bounds": b})
            })
            .collect();
        out.insert(unit.into(), Value::Array(list));
    }
    Value::Object(out)
}

/// Whether a layer's fill can be replaced glyph by glyph (a solid color), and with what.
pub fn solid_fill(p: &Paint) -> Option<[f64; 4]> {
    p.solid()
}
