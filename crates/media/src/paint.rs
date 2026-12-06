//! Painting (docs/compositing-audio-spec.md, "Painting"): quick fixes made on the cut, kept
//! as strokes (vector data) and replayed every frame, never baked pixels, so they survive a
//! re-conform and a proxy switch.
//!
//! A stroke is a polyline of points (x, y as shares of the picture, the pen's pressure), a
//! brush (size in the picture's pixels, hardness, opacity, spacing as a share of the size,
//! and what pressure changes), a tool and its settings. Its mask is a chain of round stamps
//! along the line, `spacing` apart, each all on within `hardness` of its radius and fading
//! straight to nothing at its edge (at least a pixel wide), the stroke's mask the most of
//! its stamps' times their opacity: so a stroke never builds up over itself.
//!
//! The tools, each taking the picture `pb` as it was before the stroke towards something
//! through the mask:
//! - **color**: a solid color;
//! - **clone**: the picture at an offset from each pixel (`offset`, shares of the picture);
//! - **smear**: as clone, the offset half the brush back along the stroke's way;
//! - **blur**: a Gaussian of a quarter of the brush (at most MAX_SIGMA pixels);
//! - **heal**: clone, its low frequencies (a Gaussian of a quarter of the brush) taken from the
//!   picture where it lands: the copy takes on the color and light round the spot (the
//!   spec's mean-and-variance ring, done as the difference of two blurs);
//! - **matte**: the item's painted matte towards 1, or with `subtract` 0;
//! - **erase**: the picture back towards how it was before any stroke, and the painted
//!   matte towards 0.
//!
//! `render` is the CPU reference; the compositor's paint passes do the same sums.

use crate::effects::{Image, blur};

/// The widest blur a stroke does, in pixels (the GPU's taps reach three of these).
pub const MAX_SIGMA: f32 = 20.0;

#[derive(Clone, Copy, Debug, Default, PartialEq, Eq, Hash)]
pub enum Tool {
    #[default]
    Colour,
    Clone,
    Blur,
    Smear,
    Heal,
    Matte,
    Erase,
}

impl Tool {
    pub const ALL: [Tool; 7] = [Tool::Colour, Tool::Clone, Tool::Blur, Tool::Smear, Tool::Heal, Tool::Matte, Tool::Erase];

    pub fn name(self) -> &'static str {
        match self {
            Tool::Colour => "colour",
            Tool::Clone => "clone",
            Tool::Blur => "blur",
            Tool::Smear => "smear",
            Tool::Heal => "heal",
            Tool::Matte => "matte",
            Tool::Erase => "erase",
        }
    }

    pub fn parse(s: &str) -> Option<Tool> {
        Tool::ALL.into_iter().find(|t| t.name() == s)
    }

    pub fn code(self) -> u32 {
        self as u32
    }
}

/// What the pen's pressure changes.
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq, Hash)]
pub enum Pressure {
    #[default]
    Size,
    Opacity,
    Both,
    Neither,
}

impl Pressure {
    pub const ALL: [Pressure; 4] = [Pressure::Size, Pressure::Opacity, Pressure::Both, Pressure::Neither];

    pub fn name(self) -> &'static str {
        match self {
            Pressure::Size => "size",
            Pressure::Opacity => "opacity",
            Pressure::Both => "both",
            Pressure::Neither => "neither",
        }
    }

    pub fn parse(s: &str) -> Option<Pressure> {
        Pressure::ALL.into_iter().find(|t| t.name() == s)
    }
}

/// A brush.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct Brush {
    /// Its diameter, in the picture's pixels.
    pub size: f32,
    /// How much of its radius is all on, 0 to 1.
    pub hardness: f32,
    pub opacity: f32,
    /// Between stamps, as a share of the diameter.
    pub spacing: f32,
    pub pressure: Pressure,
}

impl Default for Brush {
    fn default() -> Brush {
        Brush { size: 24.0, hardness: 0.6, opacity: 1.0, spacing: 0.15, pressure: Pressure::Size }
    }
}

/// One stroke.
#[derive(Clone, Debug, Default, PartialEq)]
pub struct Stroke {
    pub tool: Tool,
    pub brush: Brush,
    /// x, y as shares of the picture, and the pen's pressure (0 to 1).
    pub points: Vec<[f32; 3]>,
    /// The color tool's color, R'G'B'.
    pub colour: [f32; 3],
    /// Clone's and heal's source, from the pixel, in shares of the picture.
    pub offset: [f32; 2],
    /// The matte tool's black (taking away).
    pub subtract: bool,
}

impl Stroke {
    /// Its id: the same stroke, the same id.
    pub fn hash_into(&self, h: &mut impl std::hash::Hasher) {
        use std::hash::Hash;
        self.tool.hash(h);
        for x in [self.brush.size, self.brush.hardness, self.brush.opacity, self.brush.spacing, self.colour[0], self.colour[1], self.colour[2], self.offset[0], self.offset[1]] {
            x.to_bits().hash(h);
        }
        self.brush.pressure.hash(h);
        self.subtract.hash(h);
        for p in &self.points {
            for x in p {
                x.to_bits().hash(h);
            }
        }
    }

    /// Whether it changes the picture (not the painted matte).
    pub fn colours(&self) -> bool {
        self.tool != Tool::Matte
    }

    /// Whether it changes the painted matte.
    pub fn mattes(&self) -> bool {
        matches!(self.tool, Tool::Matte | Tool::Erase)
    }

    /// Its stamps on a picture `w` by `h` texels, `scale` texels a picture pixel (a
    /// proxy's fewer): centers in texels (pixel centers at .5), radius, opacity.
    pub fn stamps(&self, w: f32, h: f32, scale: f32) -> Vec<Stamp> {
        let b = &self.brush;
        let at = |p: &[f32; 3]| ([p[0] * w, p[1] * h], p[2].clamp(0.0, 1.0));
        let radius = |pr: f32| {
            let k = if matches!(b.pressure, Pressure::Size | Pressure::Both) { pr } else { 1.0 };
            (b.size * scale * k / 2.0).max(0.5)
        };
        let alpha = |pr: f32| b.opacity.clamp(0.0, 1.0) * if matches!(b.pressure, Pressure::Opacity | Pressure::Both) { pr } else { 1.0 };
        let mut out = Vec::new();
        let Some(first) = self.points.first() else { return out };
        let (mut prev, mut pp) = at(first);
        out.push(Stamp { c: prev, r: radius(pp), a: alpha(pp) });
        let step_at = |pr: f32| (b.spacing.max(0.01) * 2.0 * radius(pr)).max(1.0);
        // The way to the next stamp, carried from segment to segment.
        let mut next = step_at(pp);
        for q in &self.points[1..] {
            let (c, pr) = at(q);
            let seg = ((c[0] - prev[0]).powi(2) + (c[1] - prev[1]).powi(2)).sqrt();
            let mut s = 0.0f32;
            while s + next <= seg {
                s += next;
                let t = s / seg;
                let pr_at = pp + (pr - pp) * t;
                out.push(Stamp { c: [prev[0] + (c[0] - prev[0]) * t, prev[1] + (c[1] - prev[1]) * t], r: radius(pr_at), a: alpha(pr_at) });
                next = step_at(pr_at);
            }
            next -= seg - s;
            prev = c;
            pp = pr;
        }
        // The line's end, always stamped.
        if self.points.len() > 1 && out.last().is_some_and(|l| (l.c[0] - prev[0]).abs() + (l.c[1] - prev[1]).abs() > 1e-3) {
            out.push(Stamp { c: prev, r: radius(pp), a: alpha(pp) });
        }
        out
    }

    /// The box its stamps touch (left, top, right, bottom texels, whole), inside w by h.
    pub fn bounds(stamps: &[Stamp], w: u32, h: u32) -> Option<[u32; 4]> {
        let mut b = [f32::MAX, f32::MAX, f32::MIN, f32::MIN];
        for s in stamps {
            let r = s.r + 1.0;
            b = [b[0].min(s.c[0] - r), b[1].min(s.c[1] - r), b[2].max(s.c[0] + r), b[3].max(s.c[1] + r)];
        }
        if b[0] > b[2] {
            return None;
        }
        let x0 = b[0].floor().max(0.0) as u32;
        let y0 = b[1].floor().max(0.0) as u32;
        let x1 = (b[2].ceil().max(0.0) as u32).min(w);
        let y1 = (b[3].ceil().max(0.0) as u32).min(h);
        (x1 > x0 && y1 > y0).then_some([x0, y0, x1, y1])
    }

    /// Smear's offset (texels): half the brush back along the stroke's way.
    pub fn smear_offset(&self, w: f32, h: f32, scale: f32) -> [f32; 2] {
        let (Some(a), Some(b)) = (self.points.first(), self.points.last()) else { return [0.0; 2] };
        let d = [(b[0] - a[0]) * w, (b[1] - a[1]) * h];
        let len = (d[0] * d[0] + d[1] * d[1]).sqrt();
        if len < 1e-3 {
            return [0.0; 2];
        }
        let k = -self.brush.size * scale * 0.5 / len;
        [d[0] * k, d[1] * k]
    }

    /// The Gaussian blur's and heal's sigma, in texels: a quarter of the brush.
    pub fn sigma(&self, scale: f32) -> f32 {
        (self.brush.size * scale * 0.25).clamp(0.3, MAX_SIGMA * scale.max(1e-3))
    }
}

/// One stamp of a stroke.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct Stamp {
    pub c: [f32; 2],
    pub r: f32,
    pub a: f32,
}

impl Stamp {
    /// Its value at texel center `p`: 1 within hardness of the radius, fading straight to 0
    /// at the radius over at least a texel; times its opacity.
    pub fn value(&self, p: [f32; 2], hardness: f32) -> f32 {
        let d = ((p[0] - self.c[0]).powi(2) + (p[1] - self.c[1]).powi(2)).sqrt();
        let soft = (self.r * (1.0 - hardness.clamp(0.0, 1.0))).max(1.0);
        ((self.r - d) / soft).clamp(0.0, 1.0) * self.a
    }
}

/// A stroke's mask over a picture `w` by `h` texels (row by row), and its box.
pub fn mask(stroke: &Stroke, w: usize, h: usize, scale: f32) -> (Vec<f32>, Option<[u32; 4]>) {
    let stamps = stroke.stamps(w as f32, h as f32, scale);
    let mut m = vec![0.0f32; w * h];
    let bounds = Stroke::bounds(&stamps, w as u32, h as u32);
    let Some([x0, y0, x1, y1]) = bounds else { return (m, None) };
    for s in &stamps {
        let r = s.r + 1.0;
        let (sx0, sy0) = (((s.c[0] - r).floor().max(x0 as f32)) as usize, ((s.c[1] - r).floor().max(y0 as f32)) as usize);
        let (sx1, sy1) = (((s.c[0] + r).ceil().min(x1 as f32)) as usize, ((s.c[1] + r).ceil().min(y1 as f32)) as usize);
        for y in sy0..sy1 {
            for x in sx0..sx1 {
                let v = s.value([x as f32 + 0.5, y as f32 + 0.5], stroke.brush.hardness);
                let o = &mut m[y * w + x];
                if v > *o {
                    *o = v;
                }
            }
        }
    }
    (m, bounds)
}

fn lerp4(a: [f32; 4], b: [f32; 4], t: f32) -> [f32; 4] {
    [0, 1, 2, 3].map(|i| a[i] + (b[i] - a[i]) * t)
}

/// `strokes` (in order) on picture `img` (premultiplied R'G'B'A), `scale` texels a picture
/// pixel: the painted picture, and the painted matte (0 where nothing is painted).
pub fn render(img: &Image, strokes: &[Stroke], scale: f32) -> (Image, Vec<f32>) {
    let (w, h) = (img.w, img.h);
    let original = img.clone();
    let mut p = img.clone();
    let mut v = vec![0.0f32; w * h];
    for s in strokes {
        let (m, bounds) = mask(s, w, h, scale);
        let Some([x0, y0, x1, y1]) = bounds else { continue };
        let before = p.clone();
        let off = match s.tool {
            Tool::Smear => s.smear_offset(w as f32, h as f32, scale),
            _ => [s.offset[0] * w as f32, s.offset[1] * h as f32],
        };
        let blurred = matches!(s.tool, Tool::Blur | Tool::Heal).then(|| {
            let sg = s.sigma(scale);
            blur(&before, sg, sg)
        });
        for y in y0 as usize..y1 as usize {
            for x in x0 as usize..x1 as usize {
                let k = m[y * w + x];
                if k <= 0.0 {
                    continue;
                }
                let i = y * w + x;
                let (fx, fy) = (x as f32, y as f32);
                match s.tool {
                    Tool::Colour => p.px[i] = lerp4(before.px[i], [s.colour[0], s.colour[1], s.colour[2], 1.0], k),
                    Tool::Clone | Tool::Smear => p.px[i] = lerp4(before.px[i], before.sample(fx + off[0], fy + off[1]), k),
                    Tool::Blur => p.px[i] = lerp4(before.px[i], blurred.as_ref().expect("blurred").px[i], k),
                    Tool::Heal => {
                        let b = blurred.as_ref().expect("blurred");
                        let src = before.sample(fx + off[0], fy + off[1]);
                        let low_here = b.px[i];
                        let low_there = b.sample(fx + off[0], fy + off[1]);
                        let healed = [0, 1, 2, 3].map(|c| src[c] + low_here[c] - low_there[c]);
                        p.px[i] = lerp4(before.px[i], healed, k);
                    }
                    Tool::Matte => v[i] += ((if s.subtract { 0.0 } else { 1.0 }) - v[i]) * k,
                    Tool::Erase => {
                        p.px[i] = lerp4(before.px[i], original.px[i], k);
                        v[i] -= v[i] * k;
                    }
                }
            }
        }
    }
    (p, v)
}

/// Stroke sets (the strokes on one frame, followed), by id: what the compositor paints.
pub mod sets {
    use super::Stroke;
    use std::collections::HashMap;
    use std::hash::Hasher;
    use std::sync::{Arc, Mutex, OnceLock};

    struct Registry {
        by_id: HashMap<u64, (Arc<Vec<Stroke>>, u64)>,
        clock: u64,
    }

    fn registry() -> &'static Mutex<Registry> {
        static R: OnceLock<Mutex<Registry>> = OnceLock::new();
        R.get_or_init(|| Mutex::new(Registry { by_id: HashMap::new(), clock: 0 }))
    }

    /// The id `strokes` have (never 0; the same strokes, the same id).
    pub fn id_of(strokes: &[Stroke]) -> u64 {
        let mut h = std::collections::hash_map::DefaultHasher::new();
        h.write_usize(strokes.len());
        for s in strokes {
            s.hash_into(&mut h);
        }
        h.finish().max(1)
    }

    /// `strokes` kept; their id (0 for none).
    pub fn put(strokes: Vec<Stroke>) -> u64 {
        if strokes.is_empty() {
            return 0;
        }
        let id = id_of(&strokes);
        let mut r = registry().lock().unwrap_or_else(|e| e.into_inner());
        r.clock += 1;
        let now = r.clock;
        r.by_id.entry(id).or_insert_with(|| (Arc::new(strokes), now)).1 = now;
        if r.by_id.len() > 512 {
            let mut uses: Vec<u64> = r.by_id.values().map(|e| e.1).collect();
            uses.sort_unstable();
            let cut = uses[uses.len() / 2];
            r.by_id.retain(|_, e| e.1 > cut);
        }
        id
    }

    pub fn get(id: u64) -> Option<Arc<Vec<Stroke>>> {
        let mut r = registry().lock().unwrap_or_else(|e| e.into_inner());
        r.clock += 1;
        let now = r.clock;
        r.by_id.get_mut(&id).map(|e| {
            e.1 = now;
            e.0.clone()
        })
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn picture(w: usize, h: usize) -> Image {
        Image { w, h, px: (0..w * h).map(|i| [(i % w) as f32 / w as f32, (i / w) as f32 / h as f32, 0.3, 1.0]).collect() }
    }

    #[test]
    fn stamps_are_spaced_and_end_on_the_line() {
        let s = Stroke { brush: Brush { size: 10.0, spacing: 0.2, pressure: Pressure::Neither, ..Brush::default() }, points: vec![[0.1, 0.5, 1.0], [0.6, 0.5, 1.0]], ..Stroke::default() };
        let st = s.stamps(100.0, 100.0, 1.0);
        // 50 pixels at 2 apart: 26 stamps (the end too).
        assert_eq!(st.len(), 26, "{}", st.len());
        assert!((st[1].c[0] - st[0].c[0] - 2.0).abs() < 1e-4);
        assert_eq!(st.last().unwrap().c, [60.0, 50.0]);
    }

    #[test]
    fn tools_do_what_they_say() {
        let img = picture(64, 48);
        let colour = Stroke { tool: Tool::Colour, colour: [1.0, 0.0, 0.0], brush: Brush { size: 10.0, hardness: 1.0, ..Brush::default() }, points: vec![[0.5, 0.5, 1.0]], ..Stroke::default() };
        let (p, v) = render(&img, &[colour.clone()], 1.0);
        assert_eq!(p.px[24 * 64 + 32], [1.0, 0.0, 0.0, 1.0]);
        assert_eq!(p.px[5 * 64 + 5], img.px[5 * 64 + 5]);
        assert!(v.iter().all(|x| *x == 0.0));
        // Clone from 10 pixels to the right: the pixel there.
        let clone = Stroke { tool: Tool::Clone, offset: [10.0 / 64.0, 0.0], ..colour.clone() };
        let (p, _) = render(&img, &[clone], 1.0);
        assert!((p.px[24 * 64 + 32][0] - img.px[24 * 64 + 42][0]).abs() < 1e-6);
        // A matte stroke, then black over half of it, then erase gives the picture back.
        let white = Stroke { tool: Tool::Matte, ..colour.clone() };
        let (_, v) = render(&img, &[white.clone()], 1.0);
        assert_eq!(v[24 * 64 + 32], 1.0);
        let erase = Stroke { tool: Tool::Erase, ..colour.clone() };
        let (p, v) = render(&img, &[colour.clone(), white, erase], 1.0);
        assert_eq!(p.px[24 * 64 + 32], img.px[24 * 64 + 32]);
        assert_eq!(v[24 * 64 + 32], 0.0);
    }
}
