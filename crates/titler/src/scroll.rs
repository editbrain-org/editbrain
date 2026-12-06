//! Rolls and crawls (docs/titler-spec.md §6, phase 4): a scroll layer's children laid out
//! as one tall (a roll, "up") or wide (a crawl, "left") page, moved across the frame
//! frame by frame.
//!
//! `speed` says how fast: `{"mode": "duration", "frames": n}` fits it to n frames (else the
//! title's `duration_frames`, else 10 seconds at 24), from just off the frame (a roll's
//! top below its bottom edge, a crawl's start past its right) until it has all gone;
//! `{"mode": "rate", "px_per_frame": 2}` moves it that many pixels of the output each
//! frame; `{"mode": "rate", "lines_per_sec": 2.5, "line": 0.06, "fps": 24}` that many
//! lines (`line` high, frame units) a second. By default it steps a whole number of
//! pixels every frame, the same each time, so it never judders: a rate that comes out
//! fractional is rounded (and said so: `snapped`). With `"subpixel": true` it moves by
//! the exact amount, drawn four times over in the direction it moves and filtered down,
//! so fractional positions come out smooth rather than jittered. Only the children in
//! view (and a margin) are drawn each frame.

use serde_json::Value;

use crate::doc::{Layer, ScrollLayer, TitleDoc};

/// How a scroll moves at a frame size: pixels a frame, frames it lasts, where it starts.
#[derive(Clone, Debug, PartialEq)]
pub struct Plan {
    /// Pixels it moves each frame (whole unless subpixel).
    pub step: f64,
    /// Frames from its first appearing to its last leaving.
    pub frames: i64,
    /// Its content's extent in pixels along the way it moves, unmoved: (start, end).
    pub extent: (f64, f64),
    /// The frame's size along the way it moves, in pixels.
    pub window: f64,
    pub snapped: bool,
    pub subpixel: bool,
    pub roll: bool,
}

type Boxes = Vec<Option<[f64; 4]>>;
static BOXES: std::sync::OnceLock<std::sync::Mutex<std::collections::HashMap<(u64, u32, u32), Boxes>>> = std::sync::OnceLock::new();

/// Each child's box in pixels at this frame size, unmoved: [x0, y0, x1, y1] (worked out
/// once for each content and size, then kept: a long roll is laid out once, not each
/// frame).
pub fn child_boxes(s: &ScrollLayer, w: u32, h: u32) -> Vec<Option<[f64; 4]>> {
    use std::hash::{Hash, Hasher};
    let mut hs = std::collections::hash_map::DefaultHasher::new();
    serde_json::to_string(&s.children).unwrap_or_default().hash(&mut hs);
    let key = (hs.finish(), w, h);
    let cache = BOXES.get_or_init(Default::default);
    if let Some(b) = cache.lock().ok().and_then(|m| m.get(&key).cloned()) {
        return b;
    }
    let got = laid_boxes(s, w, h);
    if let Ok(mut m) = cache.lock() {
        if m.len() > 64 {
            m.clear();
        }
        m.insert(key, got.clone());
    }
    got
}

fn laid_boxes(s: &ScrollLayer, w: u32, h: u32) -> Vec<Option<[f64; 4]>> {
    s.children
        .iter()
        .map(|c| {
            let doc = TitleDoc { layers: vec![c.clone()], ..TitleDoc::default() };
            let bs = crate::render::bounds(&doc, w, h);
            bs.iter().map(|b| b.1).filter(|b| b[2] > b[0] || b[3] > b[1]).reduce(|a, b| [a[0].min(b[0]), a[1].min(b[1]), a[2].max(b[2]), a[3].max(b[3])])
        })
        .collect()
}

fn num(v: &Value, k: &str) -> Option<f64> {
    v.get(k).and_then(Value::as_f64)
}

/// How scroll layer `s` of `doc` moves at `w` x `h`.
pub fn plan(doc: &TitleDoc, s: &ScrollLayer, w: u32, h: u32) -> Plan {
    let roll = s.direction != "left";
    let boxes: Vec<[f64; 4]> = child_boxes(s, w, h).into_iter().flatten().collect();
    let (lo, hi) = if roll {
        (boxes.iter().map(|b| b[1]).fold(f64::MAX, f64::min), boxes.iter().map(|b| b[3]).fold(f64::MIN, f64::max))
    } else {
        (boxes.iter().map(|b| b[0]).fold(f64::MAX, f64::min), boxes.iter().map(|b| b[2]).fold(f64::MIN, f64::max))
    };
    let (lo, hi) = if boxes.is_empty() { (0.0, 0.0) } else { (lo, hi) };
    let window = if roll { h as f64 } else { w as f64 };
    // From its start just past the frame's far edge to its end past the near one (a pixel
    // more each way, so no anti-aliased edge shows on its first or last frame).
    let travel = (window - lo) + hi + 2.0;
    let sp = &s.speed;
    let subpixel = sp.get("subpixel").and_then(Value::as_bool).unwrap_or(false);
    let mode = sp.get("mode").and_then(Value::as_str).unwrap_or("duration");
    let exact = if mode == "rate" {
        if let Some(px) = num(sp, "px_per_frame") {
            px
        } else {
            let line = num(sp, "line").unwrap_or(0.072) * h as f64;
            let fps = num(sp, "fps").unwrap_or(24.0).max(1.0);
            num(sp, "lines_per_sec").unwrap_or(2.0) * line / fps
        }
    } else {
        let frames = num(sp, "frames").or(doc.duration_frames.map(|d| d as f64)).unwrap_or(240.0).max(1.0);
        travel / frames
    };
    let step = if subpixel { exact.max(1e-3) } else { exact.round().max(1.0) };
    let snapped = !subpixel && (step - exact).abs() > 1e-9;
    Plan { step, frames: (travel / step).ceil() as i64, extent: (lo, hi), window, snapped, subpixel, roll }
}

/// How far (pixels, along the way it moves: up for a roll, left for a crawl) the content
/// is moved at `frame`: from just off the far edge, a step a frame.
pub fn shift(p: &Plan, frame: i64) -> f64 {
    let f = frame.clamp(0, p.frames) as f64;
    (p.window - p.extent.0 + 1.0) - p.step * f
}

/// Whether the document has a roll or crawl in it.
pub fn has_scroll(doc: &TitleDoc) -> bool {
    fn any(ls: &[Layer]) -> bool {
        ls.iter().any(|l| match l {
            Layer::Scroll(_) => true,
            Layer::Group(g) => any(&g.children),
            _ => false,
        })
    }
    any(&doc.layers)
}

/// Every scroll layer's plan at `w` x `h`: [(id, plan)].
pub fn plans(doc: &TitleDoc, w: u32, h: u32) -> Vec<(String, Plan)> {
    fn walk(doc: &TitleDoc, ls: &[Layer], w: u32, h: u32, out: &mut Vec<(String, Plan)>) {
        for l in ls {
            match l {
                Layer::Scroll(s) => out.push((s.id.clone(), plan(doc, s, w, h))),
                Layer::Group(g) => walk(doc, &g.children, w, h, out),
                _ => {}
            }
        }
    }
    let mut out = Vec::new();
    walk(doc, &doc.layers, w, h, &mut out);
    out
}
