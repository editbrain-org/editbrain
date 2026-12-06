//! The Titler (docs/titler-spec.md): titles as vector documents the engine draws, at any
//! frame size, premultiplied RGBA a compositor lays over the pictures below like any
//! other picture.
//!
//! Phase 1 (static vector titles): [`doc`], the document model; [`fonts`], built-in OFL
//! families and the machine's, fallback character by character; [`layout`], shaping
//! (rustybuzz), bidi and line breaking; [`render`], tiny-skia drawing with strokes,
//! shadows, glows and gradients. [`render_cached`] keeps frames by what made them;
//! [`set_anchor`] moves a layer's anchor without moving what it draws.

pub mod animators;
pub mod doc;
pub mod fonts;
pub mod images;
pub mod keys;
pub mod layout;
pub mod render;
pub mod scroll;

use std::collections::{HashMap, VecDeque};
use std::hash::{Hash, Hasher};
use std::sync::{Arc, Mutex, OnceLock};

pub use doc::TitleDoc;

/// The property a title clip keeps its Titler document in (JSON). Items cut from the
/// clip read it from there, never a copy, so editing it changes every use (§2.1).
pub const PROP: &str = "editbrain.titler";
pub use render::Frame;

/// A document's hash: what a cached frame was made from.
pub fn doc_hash(doc: &TitleDoc) -> u64 {
    let mut h = std::collections::hash_map::DefaultHasher::new();
    doc.to_json().hash(&mut h);
    // Its pictures as their files are now: one changed draws the title again.
    for src in images::sources(doc) {
        images::stamp(&src).hash(&mut h);
    }
    h.finish()
}

/// Frame `frame` of `doc` at `width` x `height`: a pure function of them (the same bytes
/// every time), and how many characters no face could draw.
pub fn render(doc: &TitleDoc, frame: i64, width: u32, height: u32) -> (Frame, usize) {
    render::draw(doc, frame, width, height)
}

/// Frames kept, at most this many bytes of them.
const CACHE_BYTES: usize = 512 << 20;

type Key = (u64, i64, u32, u32);

struct Cache {
    frames: HashMap<Key, Arc<Frame>>,
    order: VecDeque<Key>,
    bytes: usize,
}

static CACHE: OnceLock<Mutex<Cache>> = OnceLock::new();

/// As [`render`], kept by (document, frame, size): asked again, the same frame at once.
/// A document changed is another hash, so nothing is ever stale.
pub fn render_cached(doc: &TitleDoc, frame: i64, width: u32, height: u32) -> Arc<Frame> {
    let key = (doc_hash(doc), frame, width, height);
    let cache = CACHE.get_or_init(|| Mutex::new(Cache { frames: HashMap::new(), order: VecDeque::new(), bytes: 0 }));
    if let Ok(c) = cache.lock()
        && let Some(f) = c.frames.get(&key)
    {
        return f.clone();
    }
    let f = Arc::new(render(doc, frame, width, height).0);
    if let Ok(mut c) = cache.lock() {
        c.bytes += f.rgba.len();
        c.frames.insert(key, f.clone());
        c.order.push_back(key);
        while c.bytes > CACHE_BYTES {
            let Some(old) = c.order.pop_front() else { break };
            if let Some(gone) = c.frames.remove(&old) {
                c.bytes -= gone.rgba.len();
            }
        }
    }
    f
}

/// One layer's place in pixels, for the interface's handles.
#[derive(Clone, Debug, serde::Serialize)]
pub struct LayerBounds {
    pub id: String,
    /// Its ink (a text's) or geometry (a shape's), [x0, y0, x1, y1], axis-aligned.
    pub ink: [f64; 4],
    pub anchor: [f64; 2],
    /// A text's units: (char, word, line, [x0, y0, x1, y1]).
    pub units: Vec<(usize, usize, usize, [f64; 4])>,
}

/// Where each layer lands at `width` x `height`, without drawing (§8 Title.Layout).
pub fn layout(doc: &TitleDoc, width: u32, height: u32) -> Vec<LayerBounds> {
    layout_at(doc, 0, width, height)
}

/// As [`layout`], at frame `frame`.
pub fn layout_at(doc: &TitleDoc, frame: i64, width: u32, height: u32) -> Vec<LayerBounds> {
    render::bounds_at(doc, frame, width, height).into_iter().map(|(id, ink, anchor, units)| LayerBounds { id, ink, anchor, units }).collect()
}

/// Layer `id`'s anchor set to `anchor`, its position moved to make up for it, so what it
/// draws stays exactly where it was (§3.3: an anchor change never moves the text).
pub fn set_anchor(doc: &mut TitleDoc, id: &str, anchor: doc::Anchor) -> Result<(), String> {
    let layer = doc.layer_mut(id).ok_or_else(|| format!("no layer {id}"))?;
    let laid = if let doc::Layer::Text(t) = &*layer { Some(layout::lay_out(t)) } else { None };
    let b = render::content_box(layer, laid.as_ref());
    let t = layer.transform().clone();
    let old = render::anchor_point(&t.anchor, b, laid.as_ref());
    let new = render::anchor_point(&anchor, b, laid.as_ref());
    // position + R S (p - anchor): moving the anchor by d moves the position by R S d.
    let (dx, dy) = (new[0] - old[0], new[1] - old[1]);
    let r = t.rotation.to_radians();
    let (c, s) = (r.cos(), r.sin());
    let (sx, sy) = (dx * t.scale[0], dy * t.scale[1]);
    let tm = layer.transform_mut();
    tm.position = [t.position[0] + c * sx - s * sy, t.position[1] + s * sx + c * sy];
    tm.anchor = anchor;
    Ok(())
}

/// Every text layer's characters, words and lines (animators::units), by layer id, as the
/// document is at `frame`: what a script is given.
pub fn units(doc: &TitleDoc, frame: i64) -> serde_json::Value {
    fn walk(ls: &[doc::Layer], out: &mut serde_json::Map<String, serde_json::Value>) {
        for l in ls {
            match l {
                doc::Layer::Text(t) => {
                    out.insert(t.id.clone(), animators::units(t, &layout::lay_out(t)));
                }
                doc::Layer::Group(g) => walk(&g.children, out),
                doc::Layer::Scroll(s) => walk(&s.children, out),
                _ => {}
            }
        }
    }
    let d = keys::at(doc, frame);
    let mut out = serde_json::Map::new();
    walk(&d.layers, &mut out);
    serde_json::Value::Object(out)
}
