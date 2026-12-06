//! Laying a title out and drawing it.
//!
//! The text is laid out in its block (lines down from the font's ascender, each aligned
//! in the block's width), then the block is placed on the canvas by the transform:
//! `canvas = pos + R(rotation) S(scale) (block - anchor)`. Glyph outlines go through the
//! transform before they are filled, so a rotated or scaled title is as sharp as a
//! straight one. Layers are put together bottom up: the box, the shadow, the outline,
//! the text; then the whole is faded by the title's opacity.

use ab_glyph_rasterizer::{Point, Rasterizer, point};
use ttf_parser::{Face, GlyphId, OutlineBuilder};

use crate::{Align, LINES, Title, fonts};

/// The slant of a synthetic italic, for a face with no italic of its own: 12 degrees,
/// as browsers and most renderers draw one.
const SLANT_DEGREES: f64 = 12.0;
/// How much a synthetic bold thickens a face with no bold of its own (a static face with
/// neither a bold file nor a weight axis): this share of the em on every side.
const EMBOLDEN: f64 = 0.02;

/// The face to draw a title in, styled as asked: a weight axis set (700 for bold, 400
/// otherwise), else the face as found; and whether bold or italic must be made here
/// because the face has neither (synthetic: thickened, slanted).
fn styled<'a>(t: &Title, data: &'a [u8], index: u32, family: &str) -> Result<(Face<'a>, bool, bool), String> {
    let mut face = Face::parse(data, index).map_err(|e| format!("{family}: {e}"))?;
    let has = |face: &Face, tag: &[u8; 4]| face.variation_axes().into_iter().any(|a| a.tag == ttf_parser::Tag::from_bytes(tag));
    let mut bold_done = face.is_bold();
    if has(&face, b"wght") {
        face.set_variation(ttf_parser::Tag::from_bytes(b"wght"), if t.bold { 700.0 } else { 400.0 });
        bold_done = true;
    }
    let mut italic_done = face.is_italic() || face.is_oblique();
    if t.italic && !italic_done && has(&face, b"ital") {
        face.set_variation(ttf_parser::Tag::from_bytes(b"ital"), 1.0);
        italic_done = true;
    } else if t.italic && !italic_done && has(&face, b"slnt") {
        face.set_variation(ttf_parser::Tag::from_bytes(b"slnt"), -SLANT_DEGREES as f32);
        italic_done = true;
    }
    Ok((face, t.bold && !bold_done, t.italic && !italic_done))
}

/// Where a drawn title's parts land on the canvas, in canvas pixels.
#[derive(Clone, Debug, Default, PartialEq)]
pub struct Layout {
    /// The text block's corners: top left, top right, bottom right, bottom left.
    pub block: [[f64; 2]; 4],
    /// The box's corners (the block grown by the padding), in the same order.
    pub backing: [[f64; 2]; 4],
    /// The anchor, which the title is placed, scaled and rotated by.
    pub anchor: [f64; 2],
    /// A text cursor's line (top, bottom) before each character of the text and after
    /// its last: one more than the characters.
    pub carets: Vec<[[f64; 2]; 2]>,
    /// The character each line starts at (the one after a newline), first line first.
    pub lines: Vec<usize>,
    /// The family it is drawn in (the default sans if its own is missing).
    pub family: String,
}

/// A drawn title: `rgba` (8-bit R'G'B'A, straight alpha, rows top down) is `width` by
/// `height` with its top left at canvas pixel `x`, `y`. Empty (0 by 0) when it covers
/// nothing on the canvas.
#[derive(Clone, Debug, Default)]
pub struct Drawn {
    pub x: i32,
    pub y: i32,
    pub width: u32,
    pub height: u32,
    pub rgba: Vec<u8>,
    pub layout: Layout,
}

/// The block to canvas transform: canvas = m · block + t.
#[derive(Clone, Copy, Debug)]
struct Affine {
    m: [[f64; 2]; 2],
    t: [f64; 2],
}

impl Affine {
    fn apply(&self, p: [f64; 2]) -> [f64; 2] {
        [self.m[0][0] * p[0] + self.m[0][1] * p[1] + self.t[0], self.m[1][0] * p[0] + self.m[1][1] * p[1] + self.t[1]]
    }
}

struct Line {
    /// Where the line starts in the block, and its baseline.
    x: f64,
    baseline: f64,
    /// Its glyphs and where each one's origin is along the line.
    glyphs: Vec<(GlyphId, f64)>,
    /// The cursor's place before each character and after the last, along the line.
    stops: Vec<f64>,
}

struct Geometry {
    /// Font units to block pixels.
    k: f64,
    ascender: f64,
    descender: f64,
    lines: Vec<Line>,
    width: f64,
    height: f64,
    /// The box's padding, in block pixels.
    padding: f64,
    place: Affine,
    /// Canvas pixels a frame pixel of 1080 lines is.
    unit: f64,
}

fn geometry(t: &Title, face: &Face, canvas: (u32, u32)) -> Geometry {
    let unit = canvas.1 as f64 / LINES;
    let k = t.size * unit / face.units_per_em() as f64;
    let (ascender, descender) = (face.ascender() as f64, face.descender() as f64);
    let line_height = (ascender - descender + face.line_gap() as f64) * k * t.line_spacing;
    let kern = |l: GlyphId, r: GlyphId| -> f64 {
        let Some(table) = face.tables().kern else {
            return 0.0;
        };
        table.subtables.into_iter().filter(|s| s.horizontal && !s.variable).find_map(|s| s.glyphs_kerning(l, r)).unwrap_or(0) as f64
    };
    let mut lines: Vec<Line> = Vec::new();
    for (i, text) in t.text.split('\n').enumerate() {
        let mut pen = 0.0;
        let mut glyphs = Vec::new();
        let mut stops = vec![0.0];
        let mut last: Option<GlyphId> = None;
        for c in text.chars() {
            let c = if c == '\t' { ' ' } else { c };
            let g = face.glyph_index(c).unwrap_or(GlyphId(0));
            if let Some(l) = last {
                pen += kern(l, g) * k;
            }
            glyphs.push((g, pen));
            pen += face.glyph_hor_advance(g).unwrap_or(0) as f64 * k;
            stops.push(pen);
            last = Some(g);
        }
        lines.push(Line { x: 0.0, baseline: ascender * k + i as f64 * line_height, glyphs, stops });
    }
    let width = lines.iter().map(|l| l.stops.last().copied().unwrap_or(0.0)).fold(0.0, f64::max);
    for l in &mut lines {
        let w = l.stops.last().copied().unwrap_or(0.0);
        l.x = match t.align {
            Align::Left => 0.0,
            Align::Centre => (width - w) / 2.0,
            Align::Right => width - w,
        };
    }
    let height = (lines.len() as f64 - 1.0) * line_height + (ascender - descender) * k;
    let tr = &t.transform;
    let (s, c) = tr.rotation.to_radians().sin_cos();
    let m = [[c * tr.scale_x, -s * tr.scale_y], [s * tr.scale_x, c * tr.scale_y]];
    let anchor = [tr.anchor_x * width, tr.anchor_y * height];
    let pos = [tr.x * canvas.0 as f64, tr.y * canvas.1 as f64];
    let t_ = [pos[0] - (m[0][0] * anchor[0] + m[0][1] * anchor[1]), pos[1] - (m[1][0] * anchor[0] + m[1][1] * anchor[1])];
    Geometry { k, ascender, descender, lines, width, height, padding: t.backing.padding * unit, place: Affine { m, t: t_ }, unit }
}

fn corners(g: &Geometry, grow: f64) -> [[f64; 2]; 4] {
    let (x0, y0, x1, y1) = (-grow, -grow, g.width + grow, g.height + grow);
    [[x0, y0], [x1, y0], [x1, y1], [x0, y1]].map(|p| g.place.apply(p))
}

fn layout_of(t: &Title, face: &Face, family: String, g: &Geometry) -> Layout {
    let mut carets = Vec::new();
    let mut lines = Vec::new();
    for l in &g.lines {
        lines.push(carets.len());
        let (top, bottom) = (l.baseline - g.ascender * g.k, l.baseline - g.descender * g.k);
        for &x in &l.stops {
            carets.push([g.place.apply([l.x + x, top]), g.place.apply([l.x + x, bottom])]);
        }
    }
    let _ = face;
    let tr = &t.transform;
    Layout { block: corners(g, 0.0), backing: corners(g, g.padding), anchor: g.place.apply([tr.anchor_x * g.width, tr.anchor_y * g.height]), carets, lines, family }
}

/// Where a title's parts would land on a canvas of `canvas` pixels.
pub fn layout(t: &Title, canvas: (u32, u32)) -> Result<Layout, String> {
    if t.fill.is_some() || t.bars.is_some() || t.leader.is_some() {
        let (w, h) = (canvas.0 as f64, canvas.1 as f64);
        let frame = [[0.0, 0.0], [w, 0.0], [w, h], [0.0, h]];
        return Ok(Layout { block: frame, backing: frame, anchor: [w / 2.0, h / 2.0], carets: Vec::new(), lines: vec![0], family: String::new() });
    }
    if let Some(m) = &t.matte {
        let [x0, y0, x1, y1] = m.frame(canvas).map(f64::from);
        let frame = [[x0, y0], [x1, y0], [x1, y1], [x0, y1]];
        return Ok(Layout { block: frame, backing: frame, anchor: [(x0 + x1) / 2.0, (y0 + y1) / 2.0], carets: Vec::new(), lines: vec![0], family: String::new() });
    }
    let (data, index, family) = fonts::face(&t.font, t.bold, t.italic).ok_or("no fonts on this machine")?;
    let (face, _, _) = styled(t, &data, index, &family)?;
    let g = geometry(t, &face, canvas);
    Ok(layout_of(t, &face, family, &g))
}

/// Feeds a glyph's outline, through a transform, to a rasterizer.
struct Pen<'a> {
    r: &'a mut Rasterizer,
    to: &'a dyn Fn(f32, f32) -> Point,
    start: Point,
    at: Point,
}

impl OutlineBuilder for Pen<'_> {
    fn move_to(&mut self, x: f32, y: f32) {
        self.at = (self.to)(x, y);
        self.start = self.at;
    }
    fn line_to(&mut self, x: f32, y: f32) {
        let p = (self.to)(x, y);
        self.r.draw_line(self.at, p);
        self.at = p;
    }
    fn quad_to(&mut self, x1: f32, y1: f32, x: f32, y: f32) {
        let (c, p) = ((self.to)(x1, y1), (self.to)(x, y));
        self.r.draw_quad(self.at, c, p);
        self.at = p;
    }
    fn curve_to(&mut self, x1: f32, y1: f32, x2: f32, y2: f32, x: f32, y: f32) {
        let (c1, c2, p) = ((self.to)(x1, y1), (self.to)(x2, y2), (self.to)(x, y));
        self.r.draw_cubic(self.at, c1, c2, p);
        self.at = p;
    }
    fn close(&mut self) {
        if self.at != self.start {
            self.r.draw_line(self.at, self.start);
        }
        self.at = self.start;
    }
}

fn coverage(r: &Rasterizer, n: usize) -> Vec<f32> {
    let mut out = vec![0f32; n];
    r.for_each_pixel(|i, a| out[i] = a.min(1.0));
    out
}

/// Squared distance to the nearest zero of `f` (0 or infinity) along a line, in place
/// (Felzenszwalb and Huttenlocher).
fn edt_1d(f: &mut [f32], v: &mut [usize], z: &mut [f32], d: &mut [f32]) {
    let n = f.len();
    let mut k = 0usize;
    v[0] = 0;
    z[0] = f32::NEG_INFINITY;
    z[1] = f32::INFINITY;
    for q in 1..n {
        loop {
            let p = v[k];
            let s = ((f[q] + (q * q) as f32) - (f[p] + (p * p) as f32)) / (2.0 * (q as f32 - p as f32));
            if s <= z[k] && k > 0 {
                k -= 1;
                continue;
            }
            if s <= z[k] {
                // k is 0: q replaces it.
                v[0] = q;
                z[1] = f32::INFINITY;
                break;
            }
            k += 1;
            v[k] = q;
            z[k] = s;
            z[k + 1] = f32::INFINITY;
            break;
        }
    }
    k = 0;
    for q in 0..n {
        while z[k + 1] < q as f32 {
            k += 1;
        }
        let p = v[k];
        let dq = q as f32 - p as f32;
        d[q] = dq * dq + f[p];
    }
    f.copy_from_slice(&d[..n]);
}

/// Run `f` on bands of whole rows of `data` (`w` wide) at once, one band a core: each
/// call gets its band and the index of its first row.
fn bands<T: Send>(data: &mut [T], w: usize, f: impl Fn(&mut [T], usize) + Sync) {
    let h = data.len() / w.max(1);
    let cores = std::thread::available_parallelism().map_or(4, |n| n.get()).min(16);
    let rows = h.div_ceil(cores).max(16);
    if h <= rows {
        f(data, 0);
        return;
    }
    std::thread::scope(|s| {
        for (k, band) in data.chunks_mut(rows * w).enumerate() {
            let f = &f;
            s.spawn(move || f(band, k * rows));
        }
    });
}

/// `src` (`w` by `h`, rows) turned so its columns are rows: `h` by `w`.
fn transposed<T: Copy + Default>(src: &[T], w: usize, h: usize) -> Vec<T> {
    let mut out = vec![T::default(); src.len()];
    const B: usize = 32;
    for by in (0..h).step_by(B) {
        for bx in (0..w).step_by(B) {
            for y in by..(by + B).min(h) {
                for x in bx..(bx + B).min(w) {
                    out[x * h + y] = src[y * w + x];
                }
            }
        }
    }
    out
}

/// Far from anything covered.
const FAR: f32 = 1e20;

/// Squared distances along each row, in place; a row all far stays so.
fn edt_rows(g: &mut [f32], w: usize, h: usize) {
    bands(&mut g[..w * h], w, |band, _| {
        let (mut v, mut z, mut d) = (vec![0usize; w], vec![0.0; w + 1], vec![0.0; w]);
        for row in band.chunks_mut(w) {
            if row.iter().any(|&x| x < FAR) {
                edt_1d(row, &mut v, &mut z, &mut d);
            }
        }
    });
}

/// Each pixel's distance to the nearest pixel at least half covered, as far as
/// `reach`; further is `reach`. Worked out only round what is covered.
fn distance(mask: &[f32], w: usize, h: usize, reach: f32) -> Vec<f32> {
    let mut out = vec![reach; mask.len()];
    // The covered pixels' rectangle, grown by the reach.
    let (mut x0, mut y0, mut x1, mut y1) = (w, h, 0, 0);
    for y in 0..h {
        for x in 0..w {
            if mask[y * w + x] >= 0.5 {
                (x0, y0, x1, y1) = (x0.min(x), y0.min(y), x1.max(x + 1), y1.max(y + 1));
            }
        }
    }
    if x1 == 0 {
        return out;
    }
    let r = reach.ceil() as usize + 1;
    let (x0, y0, x1, y1) = (x0.saturating_sub(r), y0.saturating_sub(r), (x1 + r).min(w), (y1 + r).min(h));
    let (rw, rh) = (x1 - x0, y1 - y0);
    let mut g: Vec<f32> = Vec::with_capacity(rw * rh);
    for y in y0..y1 {
        g.extend(mask[y * w + x0..y * w + x1].iter().map(|&a| if a >= 0.5 { 0.0 } else { FAR }));
    }
    edt_rows(&mut g, rw, rh);
    let mut t = transposed(&g, rw, rh);
    edt_rows(&mut t, rh, rw);
    let g = transposed(&t, rh, rw);
    for y in 0..rh {
        for (o, &d2) in out[(y0 + y) * w + x0..(y0 + y) * w + x1].iter_mut().zip(&g[y * rw..(y + 1) * rw]) {
            *o = d2.sqrt().min(reach);
        }
    }
    out
}

/// Widths of three box blurs that together approximate a gaussian of `sigma`.
fn boxes(sigma: f64) -> [usize; 3] {
    let ideal = (12.0 * sigma * sigma / 3.0 + 1.0).sqrt();
    let mut wl = ideal.floor() as i64;
    if wl % 2 == 0 {
        wl -= 1;
    }
    let wu = wl + 2;
    let m = ((12.0 * sigma * sigma - 3.0 * (wl * wl) as f64 - 12.0 * wl as f64 - 9.0) / (-4.0 * wl as f64 - 4.0)).round() as i64;
    [0, 1, 2].map(|i| (if (i as i64) < m { wl } else { wu }).max(1) as usize)
}

/// A box blur `width` wide (odd) along each row of `src` into `dst`; outside is clear.
fn box_rows(src: &[f32], dst: &mut [f32], w: usize, width: usize) {
    let r = width / 2;
    let scale = 1.0 / width as f32;
    bands(dst, w, |band, first| {
        for (s, d) in src[first * w..].chunks(w).zip(band.chunks_mut(w)) {
            box_row(s, d, r, scale);
        }
    });
}

fn box_row(s: &[f32], d: &mut [f32], r: usize, scale: f32) {
    let w = s.len();
    {
        let mut sum: f32 = s[..=r.min(w - 1)].iter().sum();
        for i in 0..w {
            d[i] = sum * scale;
            if i + r + 1 < w {
                sum += s[i + r + 1];
            }
            if i >= r {
                sum -= s[i - r];
            }
        }
    }
}

fn blur(mask: &mut Vec<f32>, w: usize, h: usize, sigma: f64) {
    if sigma < 0.3 {
        return;
    }
    let bs = boxes(sigma);
    let mut tmp = vec![0f32; mask.len()];
    for &b in &bs {
        box_rows(mask, &mut tmp, w, b);
        std::mem::swap(mask, &mut tmp);
    }
    let mut t = transposed(mask, w, h);
    let mut tmp = vec![0f32; t.len()];
    for &b in &bs {
        box_rows(&t, &mut tmp, h, b);
        std::mem::swap(&mut t, &mut tmp);
    }
    *mask = transposed(&t, h, w);
}

/// `mask` moved by whole pixels; what comes in is clear.
fn shifted(mask: &[f32], w: usize, h: usize, dx: i64, dy: i64) -> Vec<f32> {
    let mut out = vec![0f32; mask.len()];
    let (wi, hi) = (w as i64, h as i64);
    if dx.abs() >= wi || dy.abs() >= hi {
        return out;
    }
    // Columns sx..sx + n of a source row land at tx..tx + n.
    let (sx, tx, n) = if dx >= 0 { (0, dx as usize, (wi - dx) as usize) } else { ((-dx) as usize, 0, (wi + dx) as usize) };
    for y in 0..hi {
        let sy = y - dy;
        if (0..hi).contains(&sy) {
            let (s, t) = (sy as usize * w, y as usize * w);
            out[t + tx..t + tx + n].copy_from_slice(&mask[s + sx..s + sx + n]);
        }
    }
    out
}

/// 0 to 1 as 0 to 255, to the nearest (adding a half and truncating: `round` is a call
/// into libm on a baseline x86-64 build, three of them a pixel).
/// A delivery matte: the whole canvas, its bars `colour` and the frame between clear.
fn matte(t: &Title, m: &crate::Matte, canvas: (u32, u32)) -> Drawn {
    let layout = layout(t, canvas).expect("a matte's layout needs no font");
    let [x0, y0, x1, y1] = m.frame(canvas);
    let a = byte((m.opacity * t.opacity) as f32);
    if a == 0 || (x0 == 0 && y0 == 0 && x1 == canvas.0 && y1 == canvas.1) {
        return Drawn { layout, ..Drawn::default() };
    }
    let (w, h) = canvas;
    let [r, g, b] = m.colour.0;
    let bar = [r, g, b, a];
    let mut rgba = vec![0u8; (w * h * 4) as usize];
    for (y, row) in rgba.chunks_exact_mut((w * 4) as usize).enumerate() {
        let y = y as u32;
        for (x, px) in row.chunks_exact_mut(4).enumerate() {
            let x = x as u32;
            if y < y0 || y >= y1 || x < x0 || x >= x1 {
                px.copy_from_slice(&bar);
            }
        }
    }
    Drawn { x: 0, y: 0, width: w, height: h, rgba, layout }
}

fn byte(v: f32) -> u8 {
    (v.clamp(0.0, 1.0) * 255.0 + 0.5) as u8
}

/// Draw `t` for a canvas of `canvas` pixels.
pub fn draw(t: &Title, canvas: (u32, u32)) -> Result<Drawn, String> {
    if t.bars.is_some() {
        return Ok(crate::generated::bars(canvas));
    }
    if let Some(l) = &t.leader {  // its first still; playback draws each (generated::leader)
        return crate::generated::leader(t, canvas, Some(l.from));
    }
    if let Some(f) = &t.fill {
        let layout = layout(t, canvas)?;
        let a = byte(t.opacity as f32);
        if a == 0 || canvas.0 == 0 || canvas.1 == 0 {
            return Ok(Drawn { layout, ..Drawn::default() });
        }
        return Ok(Drawn { x: 0, y: 0, width: canvas.0, height: canvas.1, rgba: f.draw(canvas, a), layout });
    }
    if let Some(m) = &t.matte {
        return Ok(matte(t, m, canvas));
    }
    let (data, index, family) = fonts::face(&t.font, t.bold, t.italic).ok_or("no fonts on this machine")?;
    let (face, fake_bold, fake_italic) = styled(t, &data, index, &family)?;
    let g = geometry(t, &face, canvas);
    let layout = layout_of(t, &face, family, &g);
    let scale = (t.transform.scale_x * t.transform.scale_y).abs().sqrt();
    let outline = if t.outline.on { t.outline.width * g.unit * scale } else { 0.0 };
    // A synthetic bold's thickening, in canvas pixels; a synthetic italic's slant, as the
    // run along x for each unit up.
    let embolden = if fake_bold { EMBOLDEN * face.units_per_em() as f64 * g.k * scale } else { 0.0 };
    let slant = if fake_italic { SLANT_DEGREES.to_radians().tan() } else { 0.0 };
    let (sin, cos) = t.shadow.angle.to_radians().sin_cos();
    let offset = if t.shadow.on { [(t.shadow.distance * g.unit * cos).round(), (t.shadow.distance * g.unit * sin).round()] } else { [0.0; 2] };
    let sigma = if t.shadow.on { t.shadow.softness * g.unit / 2.0 } else { 0.0 };

    // What it covers: the glyphs' boxes and the box behind, grown by the outline, and
    // that again moved and blurred for the shadow; within the canvas.
    let mut pts: Vec<[f64; 2]> = Vec::new();
    for l in &g.lines {
        for &(id, x) in &l.glyphs {
            if let Some(b) = face.glyph_bounding_box(id) {
                for (u, v) in [(b.x_min, b.y_min), (b.x_max, b.y_min), (b.x_max, b.y_max), (b.x_min, b.y_max)] {
                    pts.push(g.place.apply([l.x + x + (u as f64 + v as f64 * slant) * g.k, l.baseline - v as f64 * g.k]));
                }
            }
        }
    }
    let text_drawn = !pts.is_empty();
    // The box is behind text: with none, nothing shows.
    if t.backing.on && text_drawn {
        pts.extend(layout.backing);
    }
    if pts.is_empty() {
        return Ok(Drawn { layout, ..Drawn::default() });
    }
    let grow = outline + embolden + 1.0;
    let (mut x0, mut y0, mut x1, mut y1) = (f64::MAX, f64::MAX, f64::MIN, f64::MIN);
    for p in &pts {
        x0 = x0.min(p[0] - grow);
        y0 = y0.min(p[1] - grow);
        x1 = x1.max(p[0] + grow);
        y1 = y1.max(p[1] + grow);
    }
    if t.shadow.on && text_drawn {
        let spread = 3.0 * sigma + 1.0;
        let (a0, b0, a1, b1) = (x0 + offset[0] - spread, y0 + offset[1] - spread, x1 + offset[0] + spread, y1 + offset[1] + spread);
        (x0, y0, x1, y1) = (x0.min(a0), y0.min(b0), x1.max(a1), y1.max(b1));
    }
    let (cx0, cy0) = (x0.floor().max(0.0), y0.floor().max(0.0));
    let (cx1, cy1) = (x1.ceil().min(canvas.0 as f64), y1.ceil().min(canvas.1 as f64));
    if cx1 <= cx0 || cy1 <= cy0 {
        return Ok(Drawn { layout, ..Drawn::default() });
    }
    let (w, h) = ((cx1 - cx0) as usize, (cy1 - cy0) as usize);
    let n = w * h;
    let local = |p: [f64; 2]| point((p[0] - cx0) as f32, (p[1] - cy0) as f32);

    let mut text = vec![0f32; n];
    if text_drawn {
        let mut r = Rasterizer::new(w, h);
        for l in &g.lines {
            for &(id, x) in &l.glyphs {
                let (ox, base, k, place) = (l.x + x, l.baseline, g.k, g.place);
                let to = move |u: f32, v: f32| local(place.apply([ox + (u as f64 + v as f64 * slant) * k, base - v as f64 * k]));
                let mut pen = Pen { r: &mut r, to: &to, start: point(0.0, 0.0), at: point(0.0, 0.0) };
                face.outline_glyph(id, &mut pen);
            }
        }
        text = coverage(&r, n);
        if embolden > 0.0 {
            // Thickened on every side by `embolden` pixels, as an outline of its own colour.
            let o = embolden as f32;
            let d = distance(&text, w, h, o + 1.0);
            text = text.iter().zip(&d).map(|(&a, &d)| a.max((o - d + 0.5).clamp(0.0, 1.0))).collect();
        }
    }
    let backing = if t.backing.on {
        let mut r = Rasterizer::new(w, h);
        let c = layout.backing.map(local);
        for i in 0..4 {
            r.draw_line(c[i], c[(i + 1) % 4]);
        }
        coverage(&r, n)
    } else {
        Vec::new()
    };
    let lined = if outline > 0.0 && text_drawn {
        let o = outline as f32;
        let d = distance(&text, w, h, o + 1.0);
        text.iter().zip(&d).map(|(&a, &d)| a.max((o - d + 0.5).clamp(0.0, 1.0))).collect()
    } else {
        Vec::new()
    };
    let shadow = if t.shadow.on && text_drawn {
        let from = if lined.is_empty() { &text } else { &lined };
        let mut s = shifted(from, w, h, offset[0] as i64, offset[1] as i64);
        blur(&mut s, w, h, sigma);
        s
    } else {
        Vec::new()
    };

    // Bottom up, straight alpha: the box, the shadow, the outline, the text.
    let mut parts: Vec<(&[f32], [f32; 3], f32)> = Vec::new();
    if !backing.is_empty() {
        parts.push((&backing, t.backing.colour.unit(), t.backing.opacity as f32));
    }
    if !shadow.is_empty() {
        parts.push((&shadow, t.shadow.colour.unit(), t.shadow.opacity as f32));
    }
    if !lined.is_empty() {
        parts.push((&lined, t.outline.colour.unit(), t.outline.opacity as f32));
    }
    if text_drawn {
        parts.push((&text, t.colour.unit(), t.text_opacity as f32));
    }
    // Premultiplied while layering: each layer over is c = color s + c (1 - s).
    let opacity = t.opacity as f32;
    let mut rgba = vec![0u8; n * 4];
    bands(&mut rgba, w * 4, |band, first| {
        for (j, px) in band.chunks_exact_mut(4).enumerate() {
            let i = first * w + j;
            let mut p = [0f32; 4];
            for (mask, colour, op) in &parts {
                let s = mask[i] * op;
                let k = 1.0 - s;
                p = [colour[0] * s + p[0] * k, colour[1] * s + p[1] * k, colour[2] * s + p[2] * k, s + p[3] * k];
            }
            if p[3] > 0.0 {
                for k in 0..3 {
                    px[k] = byte(p[k] / p[3]);
                }
                px[3] = byte(p[3] * opacity);
            }
        }
    });
    Ok(Drawn { x: cx0 as i32, y: cy0 as i32, width: w as u32, height: h as u32, rgba, layout })
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::{Colour, Transform};

    fn title(text: &str) -> Title {
        Title { text: text.into(), ..Title::default() }
    }

    fn alpha_at(d: &Drawn, x: i32, y: i32) -> u8 {
        if x < d.x || y < d.y || x >= d.x + d.width as i32 || y >= d.y + d.height as i32 {
            return 0;
        }
        d.rgba[(((y - d.y) as u32 * d.width + (x - d.x) as u32) * 4 + 3) as usize]
    }

    /// The ink a drawing holds (its alpha summed), and how far right its top third's ink
    /// lies of its bottom third's (a slant), in pixels.
    fn ink_and_lean(d: &Drawn) -> (f64, f64) {
        let (w, h) = (d.width as usize, d.height as usize);
        let (mut ink, mut top, mut top_x, mut bottom, mut bottom_x) = (0.0, 0.0, 0.0, 0.0, 0.0);
        for y in 0..h {
            for x in 0..w {
                let a = d.rgba[(y * w + x) * 4 + 3] as f64;
                ink += a;
                if y < h / 3 {
                    top += a;
                    top_x += a * x as f64;
                } else if y >= 2 * h / 3 {
                    bottom += a;
                    bottom_x += a * x as f64;
                }
            }
        }
        (ink, top_x / top.max(1.0) - bottom_x / bottom.max(1.0))
    }

    /// Bold and Italic visibly change a title: in the default (Inter, a variable face: its
    /// weight axis for bold, slanted for italic, having no italic) and in Anton (static,
    /// with neither: thickened and slanted here). On every system, the faces being shipped.
    #[test]
    fn bold_and_italic_show_in_the_default_and_in_a_static_face() {
        for font in ["Inter", "Anton"] {
            let plain = Title { text: "Hillside".into(), font: font.into(), size: 120.0, ..Title::default() };
            let (ink, lean) = ink_and_lean(&draw(&plain, (1920, 1080)).unwrap());
            let (bold_ink, _) = ink_and_lean(&draw(&Title { bold: true, ..plain.clone() }, (1920, 1080)).unwrap());
            let (_, italic_lean) = ink_and_lean(&draw(&Title { italic: true, ..plain.clone() }, (1920, 1080)).unwrap());
            assert!(bold_ink > ink * 1.15, "{font}: bold inks more ({bold_ink:.0} against {ink:.0})");
            assert!(italic_lean > lean + 8.0, "{font}: italic leans right ({italic_lean:.1} px against {lean:.1})");
        }
    }

    /// A new title's Italic is Inter's own italic face (shipped), not the slant made for a
    /// face with none; its Bold Italic is that face's weight axis at 700.
    #[test]
    fn a_default_titles_italic_is_inters_own() {
        let italic = Title { text: "Hillside".into(), italic: true, size: 120.0, ..Title::default() };
        let (data, index, family) = fonts::face(&italic.font, false, true).expect("a face");
        let (face, fake_bold, fake_italic) = styled(&italic, &data, index, &family).unwrap();
        assert!(face.is_italic() && !fake_italic && !fake_bold, "{family}: its own italic ({}, slanted here {fake_italic})", face.is_italic());
        let (ink, lean) = ink_and_lean(&draw(&italic, (1920, 1080)).unwrap());
        let (_, upright) = ink_and_lean(&draw(&Title { italic: false, ..italic.clone() }, (1920, 1080)).unwrap());
        let (bold_ink, _) = ink_and_lean(&draw(&Title { bold: true, ..italic.clone() }, (1920, 1080)).unwrap());
        assert!(lean > upright + 8.0, "it leans right of the upright ({lean:.1} px against {upright:.1})");
        assert!(bold_ink > ink * 1.15, "bold italic inks more ({bold_ink:.0} against {ink:.0})");
    }

    #[test]
    fn a_title_is_drawn_round_its_anchor_and_scales_with_the_frame() {
        let t = title("HHHH");
        let hd = draw(&t, (1920, 1080)).unwrap();
        assert!(hd.width > 100 && hd.height > 40, "{}x{}", hd.width, hd.height);
        // Centered: the block's middle is the frame's.
        let b = hd.layout.block;
        let mid = [(b[0][0] + b[2][0]) / 2.0, (b[0][1] + b[2][1]) / 2.0];
        assert!((mid[0] - 960.0).abs() < 1e-9 && (mid[1] - 540.0).abs() < 1e-9, "{mid:?}");
        assert_eq!(hd.layout.carets.len(), 5);
        // White text, opaque inside a stroke of the H.
        let solid = hd.rgba.chunks(4).filter(|p| p[3] == 255).count();
        assert!(solid > 500, "{solid} opaque pixels");
        assert!(hd.rgba.chunks(4).filter(|p| p[3] > 0).all(|p| p[..3] == [255, 255, 255]), "plain text is its color wherever it shows");
        // Twice the lines, twice the size.
        let uhd = draw(&t, (3840, 2160)).unwrap();
        assert!((uhd.width as f64 / hd.width as f64 - 2.0).abs() < 0.05, "{} vs {}", uhd.width, hd.width);
    }

    #[test]
    fn rotation_turns_the_block_about_the_anchor() {
        let mut t = title("Wide title");
        t.transform = Transform { rotation: 90.0, ..Transform::default() };
        let d = draw(&t, (1920, 1080)).unwrap();
        let straight = draw(&title("Wide title"), (1920, 1080)).unwrap();
        assert!(d.height > d.width && (d.height as i64 - straight.width as i64).abs() < 4, "{}x{} vs {}x{}", d.width, d.height, straight.width, straight.height);
        let b = d.layout.block;
        // Turned clockwise: the block's top left is now at its top right.
        assert!(b[0][0] > b[2][0] && b[0][1] < b[2][1], "{b:?}");
    }

    #[test]
    fn outline_shadow_and_box_lie_under_the_text() {
        let mut t = title("O");
        t.size = 200.0;
        t.outline.on = true;
        t.outline.colour = Colour([255, 0, 0]);
        t.outline.width = 8.0;
        let d = draw(&t, (1920, 1080)).unwrap();
        // Red where only the outline is: just outside the letter's edge.
        assert!(d.rgba.chunks(4).any(|p| p[3] == 255 && p[..3] == [255, 0, 0]), "an opaque red outline");
        assert!(d.rgba.chunks(4).any(|p| p[3] == 255 && p[..3] == [255, 255, 255]), "white text over it");
        // A shadow down and right: covers below right of the text where nothing else does.
        let mut s = title("O");
        s.size = 200.0;
        s.shadow = crate::Shadow { on: true, distance: 40.0, angle: 45.0, softness: 0.0, opacity: 1.0, colour: Colour::BLACK };
        let ds = draw(&s, (1920, 1080)).unwrap();
        let plain = draw(&title("O"), (1920, 1080)).unwrap();
        assert!(ds.x + ds.width as i32 > plain.x + plain.width as i32 + 20 && ds.y + ds.height as i32 > plain.y + plain.height as i32 + 20);
        assert!(ds.rgba.chunks(4).any(|p| p[3] == 255 && p[..3] == [0, 0, 0]), "a hard black shadow");
        // A box behind: its corners covered at its opacity.
        let mut b = title("O");
        b.backing.on = true;
        b.backing.opacity = 0.5;
        let db = draw(&b, (1920, 1080)).unwrap();
        let c = db.layout.backing[0];
        assert_eq!(alpha_at(&db, c[0].ceil() as i32 + 2, c[1].ceil() as i32 + 2), 128);
        // The whole title's opacity over everything.
        b.opacity = 0.5;
        let half = draw(&b, (1920, 1080)).unwrap();
        assert_eq!(alpha_at(&half, c[0].ceil() as i32 + 2, c[1].ceil() as i32 + 2), 64);
    }

    #[test]
    fn nothing_to_draw_is_empty_and_off_the_canvas_is_cropped() {
        let d = draw(&title(""), (1920, 1080)).unwrap();
        assert_eq!((d.width, d.height), (0, 0));
        let mut boxed = title("  ");
        boxed.backing.on = true;
        assert_eq!(draw(&boxed, (1920, 1080)).unwrap().width, 0, "a box with no text in it shows nothing");
        assert_eq!(d.layout.carets.len(), 1, "an empty title still has a place for the cursor");
        let mut t = title("Edge");
        t.transform.x = 1.0;
        let e = draw(&t, (1920, 1080)).unwrap();
        assert!(e.x + e.width as i32 == 1920, "cropped at the right edge: {} + {}", e.x, e.width);
        t.transform.x = 3.0;
        assert_eq!(draw(&t, (1920, 1080)).unwrap().width, 0);
    }

    #[test]
    fn lines_align_in_the_block() {
        let mut t = title("A long first line\nshort");
        for (align, want) in [(Align::Left, 0.0), (Align::Right, 1.0)] {
            t.align = align;
            let l = layout(&t, (1920, 1080)).unwrap();
            let first_of_second = l.carets[18][0][0];
            let b = l.block;
            let frac = (first_of_second - b[0][0]) / (b[1][0] - b[0][0]);
            if want == 0.0 {
                assert!(frac.abs() < 1e-9, "{align:?}: {frac}");
            } else {
                assert!(frac > 0.5, "{align:?}: {frac}");
            }
        }
    }

    #[test]
    fn the_box_blur_keeps_what_it_spreads() {
        let (w, h) = (64, 64);
        let mut m = vec![0f32; w * h];
        m[32 * w + 32] = 1.0;
        blur(&mut m, w, h, 4.0);
        let sum: f32 = m.iter().sum();
        assert!((sum - 1.0).abs() < 1e-4, "{sum}");
        let mut z = vec![0f32; w * h];
        z[10 * w + 10] = 1.0;
        let d = distance(&z, w, h, 8.0);
        assert_eq!(d[10 * w + 13], 3.0);
        assert!((d[14 * w + 13] - 5.0).abs() < 1e-6);
        assert_eq!(d[40 * w + 40], 8.0, "beyond the reach is the reach");
    }

    #[test]
    fn a_matte_bars_outside_its_aspect() {
        let t = Title { matte: Some(crate::Matte::default()), ..Title::default() };
        let d = draw(&t, (1920, 1080)).unwrap();
        assert_eq!((d.x, d.y, d.width, d.height), (0, 0, 1920, 1080));
        let alpha = |x: usize, y: usize| d.rgba[(y * 1920 + x) * 4 + 3];
        // (1080 - 1920 / 2.39) / 2 = 138.3: 138 lines either side.
        assert_eq!((alpha(0, 0), alpha(960, 137), alpha(960, 138), alpha(960, 941), alpha(960, 942)), (255, 255, 0, 0, 255));
        assert_eq!(layout(&t, (1920, 1080)).unwrap().block[0], [0.0, 138.0]);
        let tall = Title { matte: Some(crate::Matte { aspect: 9.0 / 16.0, opacity: 0.5, ..Default::default() }), ..Title::default() };
        let d = draw(&tall, (1920, 1080)).unwrap();
        let alpha = |x: usize, y: usize| d.rgba[(y * 1920 + x) * 4 + 3];
        // 1080 * 9 / 16 = 607.5 wide: 656 columns either side.
        assert_eq!((alpha(655, 540), alpha(656, 540), alpha(1263, 540), alpha(1264, 540)), (128, 0, 0, 128));
        let none = Title { matte: Some(crate::Matte { aspect: 16.0 / 9.0, ..Default::default() }), ..Title::default() };
        assert_eq!(draw(&none, (1920, 1080)).unwrap().width, 0, "the canvas's own aspect: nothing to draw");
        assert!(Title::from_json(&serde_json::json!({"matte": {"aspect": 0.0}})).is_err());
        assert!(Title::default().to_json().get("matte").is_none(), "a title has none");
    }
}