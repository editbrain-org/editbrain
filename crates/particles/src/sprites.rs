//! Sprites (docs/tracking-particles-spec.md, step 9): each particle drawn as a picture
//! instead of a soft dot: one built in, drawn here (a smoke puff, a star, a snowflake, a
//! leaf, a ring), any PNG with alpha, or a short clip's frames (`frames`, extracted by the
//! shell), played per particle from its own start (a flicker of flame, a spinning leaf).
//!
//! `sprite`: {"kind": "puff" | "star" | "flake" | "leaf" | "ring" | "file", "src": a PNG,
//! "frames": [PNGs], "fps": the clip's, "spin": [lo, hi] degrees a second, "tint": true}.
//! Tinted, the picture is multiplied by the particle's color; else drawn as it is, at
//! the particle's opacity.

use std::collections::HashMap;
use std::sync::{Arc, Mutex, OnceLock};

/// A sprite's picture: straight RGBA, `size` x `size` (built in) or its own.
#[derive(Clone, Debug)]
pub struct Tex {
    pub w: usize,
    pub h: usize,
    pub rgba: Vec<f32>,
}

impl Tex {
    /// Its color and alpha at (u, v) in 0..1 (straight), bilinear.
    pub fn at(&self, u: f64, v: f64) -> [f32; 4] {
        let x = (u * self.w as f64 - 0.5).clamp(0.0, self.w as f64 - 1.0);
        let y = (v * self.h as f64 - 0.5).clamp(0.0, self.h as f64 - 1.0);
        let (x0, y0) = (x.floor() as usize, y.floor() as usize);
        let (x1, y1) = ((x0 + 1).min(self.w - 1), (y0 + 1).min(self.h - 1));
        let (fx, fy) = ((x - x0 as f64) as f32, (y - y0 as f64) as f32);
        let p = |xx: usize, yy: usize, c: usize| self.rgba[(yy * self.w + xx) * 4 + c];
        let mut out = [0.0; 4];
        for (c, o) in out.iter_mut().enumerate() {
            let a = p(x0, y0, c) * (1.0 - fx) + p(x1, y0, c) * fx;
            let b = p(x0, y1, c) * (1.0 - fx) + p(x1, y1, c) * fx;
            *o = a * (1.0 - fy) + b * fy;
        }
        out
    }
}

const SIZE: usize = 64;

/// A built-in sprite, drawn once.
fn built_in(kind: &str) -> Option<Tex> {
    let mut rgba = vec![0.0f32; SIZE * SIZE * 4];
    let c = (SIZE as f64 - 1.0) / 2.0;
    for y in 0..SIZE {
        for x in 0..SIZE {
            let (dx, dy) = ((x as f64 - c) / c, (y as f64 - c) / c);
            let r = dx.hypot(dy);
            let ang = dy.atan2(dx);
            let a = match kind {
                // Lumpy and soft: a smoke puff.
                "puff" => {
                    let wob = 0.75 + 0.12 * (3.0 * ang).sin() + 0.08 * (5.0 * ang + 1.0).cos();
                    ((1.0 - r / wob).max(0.0)).powf(1.5) * (0.7 + 0.3 * ((x * 7 + y * 13) % 17) as f64 / 17.0)
                }
                // Four points and a glow.
                "star" => {
                    let spike = (1.0 - (dx.abs() * 9.0).min(1.0)) * (1.0 - dy.abs()) + (1.0 - (dy.abs() * 9.0).min(1.0)) * (1.0 - dx.abs());
                    (spike.max(0.0) + (1.0 - r).max(0.0).powi(4)).min(1.0)
                }
                // Six arms.
                "flake" => {
                    let arm = (0..6).map(|k| {
                        let t = k as f64 * std::f64::consts::PI / 3.0;
                        let (along, across) = (dx * t.cos() + dy * t.sin(), -dx * t.sin() + dy * t.cos());
                        if along > 0.0 && along < 0.95 { (1.0 - (across.abs() * 14.0)).max(0.0) } else { 0.0 }
                    }).fold(0.0, f64::max);
                    arm.max((1.0 - r * 6.0).max(0.0))
                }
                // A leaf: pointed ends, a vein.
                "leaf" => {
                    let half = 0.45 * (1.0 - dx * dx).max(0.0).sqrt();
                    let body = if dy.abs() < half { 1.0 - (dy.abs() / half.max(1e-6)).powi(4) * 0.3 } else { 0.0 };
                    if dy.abs() < 0.03 && dx.abs() < 0.9 { body * 0.6 } else { body }
                }
                "ring" => (1.0 - ((r - 0.75).abs() * 8.0)).max(0.0),
                _ => return None,
            };
            let i = (y * SIZE + x) * 4;
            let shade = if kind == "leaf" { [0.55, 0.75, 0.3] } else { [1.0, 1.0, 1.0] };
            rgba[i..i + 3].copy_from_slice(&shade.map(|s| s as f32));
            rgba[i + 3] = a.clamp(0.0, 1.0) as f32;
        }
    }
    Some(Tex { w: SIZE, h: SIZE, rgba })
}

/// A PNG (straight RGBA), or None if it can't be read.
fn read_png(path: &str) -> Option<Tex> {
    let f = std::fs::File::open(path).ok()?;
    let mut d = png::Decoder::new(std::io::BufReader::new(f));
    d.set_transformations(png::Transformations::EXPAND | png::Transformations::STRIP_16);
    let mut r = d.read_info().ok()?;
    let mut buf = vec![0; r.output_buffer_size()];
    let info = r.next_frame(&mut buf).ok()?;
    let (w, h) = (info.width as usize, info.height as usize);
    let px = &buf[..info.buffer_size()];
    let ch = match info.color_type {
        png::ColorType::Rgba => 4,
        png::ColorType::Rgb => 3,
        png::ColorType::GrayscaleAlpha => 2,
        png::ColorType::Grayscale => 1,
        _ => return None,
    };
    let mut rgba = vec![0.0f32; w * h * 4];
    for i in 0..w * h {
        let s = &px[i * ch..i * ch + ch];
        let (r, g, b, a) = match ch {
            4 => (s[0], s[1], s[2], s[3]),
            3 => (s[0], s[1], s[2], 255),
            2 => (s[0], s[0], s[0], s[1]),
            _ => (s[0], s[0], s[0], 255),
        };
        rgba[i * 4..i * 4 + 4].copy_from_slice(&[r, g, b, a].map(|v| v as f32 / 255.0));
    }
    Some(Tex { w, h, rgba })
}

static CACHE: OnceLock<Mutex<HashMap<String, Option<Arc<Tex>>>>> = OnceLock::new();

/// A sprite picture by name ("built:puff") or path, read once and kept.
pub fn get(key: &str) -> Option<Arc<Tex>> {
    let cache = CACHE.get_or_init(Default::default);
    if let Some(t) = cache.lock().ok().and_then(|m| m.get(key).cloned()) {
        return t;
    }
    let t = match key.strip_prefix("built:") {
        Some(kind) => built_in(kind),
        None => read_png(key),
    }
    .map(Arc::new);
    if let Ok(mut m) = cache.lock() {
        if m.len() > 512 {
            m.clear();
        }
        m.insert(key.to_string(), t.clone());
    }
    t
}

pub const BUILT_IN: [&str; 5] = ["puff", "star", "flake", "leaf", "ring"];
