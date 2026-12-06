//! Pictures in titles (§3.3 image layers; logos in credits, §6): a PNG, JPEG or SVG file
//! read once and kept, drawn through the layer's transform. A raster picture is drawn
//! from its own pixels, filtered; an SVG is drawn afresh at the size it shows, so a logo
//! stays sharp at any size.

use std::collections::HashMap;
use std::sync::{Arc, Mutex, OnceLock};

use tiny_skia::Pixmap;

/// A picture as read from its file.
pub enum Source {
    Raster(Arc<Pixmap>),
    Svg(resvg::usvg::Tree),
}

impl Source {
    /// Its own size in pixels.
    pub fn size(&self) -> (f64, f64) {
        match self {
            Source::Raster(p) => (p.width() as f64, p.height() as f64),
            Source::Svg(t) => (t.size().width() as f64, t.size().height() as f64),
        }
    }
}

type Key = (String, Option<std::time::SystemTime>);
static SOURCES: OnceLock<Mutex<HashMap<Key, Option<Arc<Source>>>>> = OnceLock::new();
static DRAWN: OnceLock<Mutex<HashMap<(Key, u32, u32), Arc<Pixmap>>>> = OnceLock::new();

fn key(src: &str) -> Key {
    let path = expand(src);
    let mtime = std::fs::metadata(&path).and_then(|m| m.modified()).ok();
    (path, mtime)
}

/// A path as written: `~/` for the home folder.
fn expand(src: &str) -> String {
    match (src.strip_prefix("~/"), std::env::var("HOME")) {
        (Some(rest), Ok(home)) => format!("{home}/{rest}"),
        _ => src.to_string(),
    }
}

/// The picture at `src` (read once, read again when the file changes), or None if it
/// can't be read.
pub fn load(src: &str) -> Option<Arc<Source>> {
    if src.is_empty() {
        return None;
    }
    let k = key(src);
    let cache = SOURCES.get_or_init(Default::default);
    if let Some(s) = cache.lock().ok().and_then(|m| m.get(&k).cloned()) {
        return s;
    }
    let got = read(&k.0).map(Arc::new);
    if let Ok(mut m) = cache.lock() {
        if m.len() > 256 {
            m.clear();
        }
        m.insert(k, got.clone());
    }
    got
}

fn read(path: &str) -> Option<Source> {
    let bytes = std::fs::read(path).ok()?;
    let lower = path.to_ascii_lowercase();
    if lower.ends_with(".svg") || lower.ends_with(".svgz") {
        let opt = resvg::usvg::Options { resources_dir: std::path::Path::new(path).parent().map(|p| p.to_path_buf()), ..Default::default() };
        return resvg::usvg::Tree::from_data(&bytes, &opt).ok().map(Source::Svg);
    }
    if bytes.starts_with(&[0x89, b'P', b'N', b'G']) {
        return Pixmap::decode_png(&bytes).ok().map(|p| Source::Raster(Arc::new(p)));
    }
    if bytes.starts_with(&[0xFF, 0xD8]) {
        return jpeg(&bytes).map(|p| Source::Raster(Arc::new(p)));
    }
    None
}

fn jpeg(bytes: &[u8]) -> Option<Pixmap> {
    use zune_jpeg::zune_core::colorspace::ColorSpace;
    use zune_jpeg::zune_core::options::DecoderOptions;
    let mut d = zune_jpeg::JpegDecoder::new_with_options(bytes, DecoderOptions::default().jpeg_set_out_colorspace(ColorSpace::RGBA));
    let px = d.decode().ok()?;
    let (w, h) = d.dimensions()?;
    let mut pm = Pixmap::new(w as u32, h as u32)?;
    // Opaque: premultiplied is the same.
    pm.data_mut().copy_from_slice(px.get(..(w * h * 4))?);
    Some(pm)
}

/// The picture's pixels to draw it `w` x `h` pixels on the frame: a raster picture's own
/// (the frame's transform filters it), an SVG drawn at that size (kept for next time).
pub fn pixels(src: &str, s: &Source, w: u32, h: u32) -> Option<Arc<Pixmap>> {
    match s {
        Source::Raster(p) => Some(p.clone()),
        Source::Svg(t) => {
            let (w, h) = (w.clamp(1, 8192), h.clamp(1, 8192));
            let k = (key(src), w, h);
            let cache = DRAWN.get_or_init(Default::default);
            if let Some(p) = cache.lock().ok().and_then(|m| m.get(&k).cloned()) {
                return Some(p);
            }
            let mut pm = Pixmap::new(w, h)?;
            let sz = t.size();
            resvg::render(t, tiny_skia::Transform::from_scale(w as f32 / sz.width(), h as f32 / sz.height()), &mut pm.as_mut());
            let pm = Arc::new(pm);
            if let Ok(mut m) = cache.lock() {
                if m.len() > 64 {
                    m.clear();
                }
                m.insert(k, pm.clone());
            }
            Some(pm)
        }
    }
}

/// When the file at `src` last changed (None if it isn't there).
pub fn stamp(src: &str) -> Option<std::time::SystemTime> {
    key(src).1
}

/// Every picture file the document draws.
pub fn sources(doc: &crate::TitleDoc) -> Vec<String> {
    use crate::doc::Layer;
    fn walk(ls: &[Layer], out: &mut Vec<String>) {
        for l in ls {
            match l {
                Layer::Image(i) if !i.src.is_empty() => out.push(i.src.clone()),
                Layer::Group(g) => walk(&g.children, out),
                Layer::Scroll(s) => walk(&s.children, out),
                _ => {}
            }
        }
    }
    let mut out = Vec::new();
    walk(&doc.layers, &mut out);
    out
}

/// A picture layer's size in frame units, [w, h] (none if its file can't be read).
pub fn layer_size(l: &crate::doc::ImageLayer) -> Option<[f64; 2]> {
    let s = load(&l.src)?;
    let (pw, ph) = s.size();
    if pw <= 0.0 || ph <= 0.0 {
        return None;
    }
    let h = if l.height > 0.0 { l.height } else { ph / 1080.0 };
    Some([h * pw / ph, h])
}
