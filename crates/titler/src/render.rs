//! A title drawn (§4.4–4.7): each layer's outlines (glyphs from the layout, or a shape's
//! geometry) as vector paths, through its transform and the frame's, filled and stroked
//! with anti-aliasing (tiny-skia), its shadow and glow blurred under it, into
//! premultiplied 8-bit RGBA at the frame's size.

use tiny_skia::{FillRule, Mask, Paint as SkPaint, Path, PathBuilder, Pixmap, PixmapPaint, Rect, Stroke as SkStroke, Transform as Tf};

use crate::doc::{Anchor, Layer, Paint, ShapeKind, ShapeLayer, Stroke, StyledPaint, TextLayer, TitleDoc, Transform};
use crate::fonts;
use crate::layout::{Laid, lay_out};

/// A frame drawn: premultiplied R, G, B, A, 8 bits each, rows top to bottom.
#[derive(Clone, Debug, PartialEq)]
pub struct Frame {
    pub width: u32,
    pub height: u32,
    pub rgba: Vec<u8>,
}

impl Frame {
    /// The same frame at 16 bits a channel (premultiplied, little-endian).
    pub fn rgba16(&self) -> Vec<u16> {
        self.rgba.iter().map(|&v| (v as u16) * 257).collect()
    }
}

/// The frame's own transform: frame units (the origin at its center, y up, 1.0 high)
/// to pixels.
pub fn frame_tf(w: u32, h: u32) -> Tf {
    let k = h as f32;
    Tf::from_row(k, 0.0, 0.0, -k, w as f32 / 2.0, h as f32 / 2.0)
}

/// A layer's content box in its own units, [x0, y0, x1, y1]: a text's ink, a shape's
/// geometry.
pub fn content_box(layer: &Layer, laid: Option<&Laid>) -> [f64; 4] {
    match layer {
        Layer::Text(_) => laid.map(|l| l.ink).unwrap_or([0.0; 4]),
        Layer::Shape(s) => shape_box(s),
        Layer::Image(i) => crate::images::layer_size(i).map(|[w, h]| [-w / 2.0, -h / 2.0, w / 2.0, h / 2.0]).unwrap_or([0.0; 4]),
        _ => [0.0; 4],
    }
}

fn shape_box(s: &ShapeLayer) -> [f64; 4] {
    let g = &s.geometry;
    match s.shape {
        ShapeKind::Line => [g.from[0].min(g.to[0]), g.from[1].min(g.to[1]), g.from[0].max(g.to[0]), g.from[1].max(g.to[1])],
        ShapeKind::Path => path_from_d(&g.d).map(|p| {
            let b = p.bounds();
            [b.left() as f64, b.top() as f64, b.right() as f64, b.bottom() as f64]
        }).unwrap_or([0.0; 4]),
        _ => [-g.size[0] / 2.0, -g.size[1] / 2.0, g.size[0] / 2.0, g.size[1] / 2.0],
    }
}

/// An anchor's point in a layer's own units, given its content box.
pub fn anchor_point(anchor: &Anchor, b: [f64; 4], laid: Option<&Laid>) -> [f64; 2] {
    let [x0, y0, x1, y1] = b;
    let (cx, cy) = ((x0 + x1) / 2.0, (y0 + y1) / 2.0);
    match anchor {
        Anchor::Point(p) => *p,
        Anchor::Named(n) => match n.as_str() {
            "top_left" => [x0, y1],
            "top" | "top_center" => [cx, y1],
            "top_right" => [x1, y1],
            "left" | "center_left" => [x0, cy],
            "right" | "center_right" => [x1, cy],
            "bottom_left" => [x0, y0],
            "bottom" | "bottom_center" => [cx, y0],
            "bottom_right" => [x1, y0],
            "baseline_left" => [x0, laid.and_then(|l| l.lines.first()).map(|l| l.0).unwrap_or(y0)],
            "baseline_center" | "baseline" => [cx, laid.and_then(|l| l.lines.first()).map(|l| l.0).unwrap_or(y0)],
            "baseline_right" => [x1, laid.and_then(|l| l.lines.first()).map(|l| l.0).unwrap_or(y0)],
            _ => [cx, cy],
        },
    }
}

/// A layer's transform from its own units to its parent's: placed at its position,
/// turned and scaled about its anchor.
pub fn layer_tf(t: &Transform, anchor: [f64; 2]) -> Tf {
    let r = t.rotation.to_radians();
    let (c, s) = (r.cos(), r.sin());
    let (sx, sy) = (t.scale[0], t.scale[1]);
    // position + R * S * (p - anchor)
    let a = c * sx;
    let b = s * sx;
    let cc = -s * sy;
    let d = c * sy;
    let tx = t.position[0] - (a * anchor[0] + cc * anchor[1]);
    let ty = t.position[1] - (b * anchor[0] + d * anchor[1]);
    Tf::from_row(a as f32, b as f32, cc as f32, d as f32, tx as f32, ty as f32)
}

/// A glyph's outline into a path: font units scaled by `k`, turned by the glyph's angle
/// (`c`, `s`: its cosine and sine), at its pen position.
struct Outline<'a> {
    pb: &'a mut PathBuilder,
    x: f32,
    y: f32,
    k: f32,
    c: f32,
    s: f32,
}

impl Outline<'_> {
    fn new<'a>(pb: &'a mut PathBuilder, g: &crate::layout::Glyph) -> Outline<'a> {
        Outline { pb, x: g.x as f32, y: g.y as f32, k: g.scale as f32, c: g.angle.cos() as f32, s: g.angle.sin() as f32 }
    }

    fn at(&self, x: f32, y: f32) -> (f32, f32) {
        let (x, y) = (x * self.k, y * self.k);
        (self.x + self.c * x - self.s * y, self.y + self.s * x + self.c * y)
    }
}

impl ttf_parser::OutlineBuilder for Outline<'_> {
    fn move_to(&mut self, x: f32, y: f32) {
        let (x, y) = self.at(x, y);
        self.pb.move_to(x, y);
    }
    fn line_to(&mut self, x: f32, y: f32) {
        let (x, y) = self.at(x, y);
        self.pb.line_to(x, y);
    }
    fn quad_to(&mut self, x1: f32, y1: f32, x: f32, y: f32) {
        let ((x1, y1), (x, y)) = (self.at(x1, y1), self.at(x, y));
        self.pb.quad_to(x1, y1, x, y);
    }
    fn curve_to(&mut self, x1: f32, y1: f32, x2: f32, y2: f32, x: f32, y: f32) {
        let ((x1, y1), (x2, y2), (x, y)) = (self.at(x1, y1), self.at(x2, y2), self.at(x, y));
        self.pb.cubic_to(x1, y1, x2, y2, x, y);
    }
    fn close(&mut self) {
        self.pb.close();
    }
}

type OutlineKey = (fontdb::ID, u16, u16);
static OUTLINES: std::sync::OnceLock<std::sync::Mutex<std::collections::HashMap<OutlineKey, Option<Path>>>> = std::sync::OnceLock::new();

/// A glyph's outline in font units (read from its face once, then kept).
fn outline(face: fontdb::ID, id: u16, weight: u16) -> Option<Path> {
    let cache = OUTLINES.get_or_init(Default::default);
    if let Some(p) = cache.lock().ok().and_then(|m| m.get(&(face, id, weight)).cloned()) {
        return p;
    }
    let got = (|| {
        let (bytes, index) = fonts::data(face)?;
        let mut f = ttf_parser::Face::parse(&bytes, index).ok()?;
        let wght = ttf_parser::Tag::from_bytes(b"wght");
        if f.variation_axes().into_iter().any(|a| a.tag == wght) {
            f.set_variation(wght, weight as f32);
        }
        let mut pb = PathBuilder::new();
        let g = crate::layout::Glyph { face, id, x: 0.0, y: 0.0, scale: 1.0, char_index: 0, word_index: 0, line_index: 0, ink: [0.0; 4], weight, angle: 0.0 };
        let mut o = Outline::new(&mut pb, &g);
        f.outline_glyph(ttf_parser::GlyphId(id), &mut o)?;
        pb.finish()
    })();
    if let Ok(mut m) = cache.lock() {
        if m.len() > 20_000 {
            m.clear();
        }
        m.insert((face, id, weight), got.clone());
    }
    got
}

/// One glyph's outline as a path in its layer's units.
fn glyph_path(g: &crate::layout::Glyph) -> Option<Path> {
    let (k, c, s) = (g.scale as f32, g.angle.cos() as f32, g.angle.sin() as f32);
    outline(g.face, g.id, g.weight)?.transform(Tf::from_row(k * c, k * s, -k * s, k * c, g.x as f32, g.y as f32))
}

/// One thing drawn: its path, alpha, its own fill (an animator's), and the box its
/// gradient spans (None: the layer's).
type Piece = (Path, f32, Option<Paint>, Option<[f64; 4]>);

/// Each unit's box ("word" or "line": the union of its glyphs' ink), by glyph.
fn unit_boxes(laid: &Laid, per: &str) -> Vec<[f64; 4]> {
    let unit = |g: &crate::layout::Glyph| if per == "word" { g.word_index } else { g.line_index };
    let mut boxes: std::collections::HashMap<usize, [f64; 4]> = Default::default();
    for g in laid.glyphs.iter().filter(|g| g.ink[2] > g.ink[0]) {
        let b = boxes.entry(unit(g)).or_insert(g.ink);
        *b = [b[0].min(g.ink[0]), b[1].min(g.ink[1]), b[2].max(g.ink[2]), b[3].max(g.ink[3])];
    }
    laid.glyphs.iter().map(|g| boxes.get(&unit(g)).copied().unwrap_or(g.ink)).collect()
}

/// A text layer's glyphs as pieces drawn one by one where its animators move them, or its
/// gradient is spread over each letter, word or line (each its own path, alpha, fill and
/// gradient box), else as one path.
fn text_pieces(layer: &TextLayer, laid: &Laid, frame: i64) -> Vec<Piece> {
    let per = layer.fill.per();
    let looks = crate::animators::looks(layer, laid, frame);
    if looks.is_none() && per.is_none() {
        return text_path(laid).map(|p| vec![(p, 1.0, None, None)]).unwrap_or_default();
    }
    let units = per.filter(|p| *p != "glyph").map(|p| unit_boxes(laid, p));
    let looks = looks.unwrap_or_else(|| vec![crate::animators::Look::default(); laid.glyphs.len()]);
    // Tracking pushes along what follows it on its line.
    let mut order: Vec<usize> = (0..laid.glyphs.len()).collect();
    order.sort_by(|&a, &b| (laid.glyphs[a].line_index, laid.glyphs[a].x).partial_cmp(&(laid.glyphs[b].line_index, laid.glyphs[b].x)).unwrap_or(std::cmp::Ordering::Equal));
    let mut shift = vec![0.0f64; laid.glyphs.len()];
    let mut acc = 0.0;
    let mut line = usize::MAX;
    for &i in &order {
        if laid.glyphs[i].line_index != line {
            line = laid.glyphs[i].line_index;
            acc = 0.0;
        }
        shift[i] = acc;
        acc += looks[i].track;
    }
    let mut out = Vec::new();
    for (i, g) in laid.glyphs.iter().enumerate() {
        let l = &looks[i];
        if l.alpha <= 0.0 {
            continue;
        }
        let Some(p) = glyph_path(g) else { continue };
        let (cx, cy) = ((g.ink[0] + g.ink[2]) / 2.0, (g.ink[1] + g.ink[3]) / 2.0);
        let r = l.rotation.to_radians();
        let tf = Tf::from_translate((cx + l.offset[0] + shift[i]) as f32, (cy + l.offset[1]) as f32)
            .pre_concat(Tf::from_row(r.cos() as f32, r.sin() as f32, -r.sin() as f32, r.cos() as f32, 0.0, 0.0))
            .pre_concat(Tf::from_scale(l.scale[0] as f32, l.scale[1] as f32))
            .pre_concat(Tf::from_translate(-cx as f32, -cy as f32));
        let Some(p) = p.transform(tf) else { continue };
        let fill = l.fill.map(|c| Paint::Color(crate::doc::Color::Floats(c.to_vec())));
        // A letter's gradient moves with it; a word's or line's spans where it was laid.
        let gbox = per.map(|_| match &units {
            Some(u) => u[i],
            None => {
                let r = p.bounds();
                [r.left() as f64, r.top() as f64, r.right() as f64, r.bottom() as f64]
            }
        });
        out.push((p, l.alpha.clamp(0.0, 1.0) as f32, fill, gbox));
    }
    out
}

/// A text layer's glyphs as one path in its own units.
fn text_path(laid: &Laid) -> Option<Path> {
    let mut pb = PathBuilder::new();
    for g in &laid.glyphs {
        if let Some(p) = glyph_path(g) {
            pb.push_path(&p);
        }
    }
    pb.finish()
}

/// SVG path data (y up, in the layer's units) as a path: M L H V C Q Z, absolute or
/// relative.
pub fn path_from_d(d: &str) -> Option<Path> {
    let mut pb = PathBuilder::new();
    let mut nums: Vec<f32> = Vec::new();
    let mut cmd = 'M';
    let (mut x, mut y) = (0.0f32, 0.0f32);
    let (mut sx, mut sy) = (0.0f32, 0.0f32);
    let flush = |cmd: char, nums: &mut Vec<f32>, pb: &mut PathBuilder, x: &mut f32, y: &mut f32, sx: &mut f32, sy: &mut f32| {
        let rel = cmd.is_ascii_lowercase();
        match cmd.to_ascii_uppercase() {
            'M' => {
                for (i, c) in nums.chunks(2).enumerate() {
                    if c.len() < 2 {
                        break;
                    }
                    let (px, py) = if rel { (*x + c[0], *y + c[1]) } else { (c[0], c[1]) };
                    if i == 0 {
                        pb.move_to(px, py);
                        *sx = px;
                        *sy = py;
                    } else {
                        pb.line_to(px, py);
                    }
                    *x = px;
                    *y = py;
                }
            }
            'L' => {
                for c in nums.chunks(2) {
                    if c.len() < 2 {
                        break;
                    }
                    let (px, py) = if rel { (*x + c[0], *y + c[1]) } else { (c[0], c[1]) };
                    pb.line_to(px, py);
                    *x = px;
                    *y = py;
                }
            }
            'H' => {
                for &v in nums.iter() {
                    *x = if rel { *x + v } else { v };
                    pb.line_to(*x, *y);
                }
            }
            'V' => {
                for &v in nums.iter() {
                    *y = if rel { *y + v } else { v };
                    pb.line_to(*x, *y);
                }
            }
            'C' => {
                for c in nums.chunks(6) {
                    if c.len() < 6 {
                        break;
                    }
                    let (ox, oy) = if rel { (*x, *y) } else { (0.0, 0.0) };
                    pb.cubic_to(ox + c[0], oy + c[1], ox + c[2], oy + c[3], ox + c[4], oy + c[5]);
                    *x = ox + c[4];
                    *y = oy + c[5];
                }
            }
            'Q' => {
                for c in nums.chunks(4) {
                    if c.len() < 4 {
                        break;
                    }
                    let (ox, oy) = if rel { (*x, *y) } else { (0.0, 0.0) };
                    pb.quad_to(ox + c[0], oy + c[1], ox + c[2], oy + c[3]);
                    *x = ox + c[2];
                    *y = oy + c[3];
                }
            }
            'Z' => {
                pb.close();
                *x = *sx;
                *y = *sy;
            }
            _ => {}
        }
        nums.clear();
    };
    let mut token = String::new();
    let push_num = |token: &mut String, nums: &mut Vec<f32>| {
        if !token.is_empty() {
            if let Ok(v) = token.parse::<f32>() {
                nums.push(v);
            }
            token.clear();
        }
    };
    for ch in d.chars() {
        if ch.is_ascii_alphabetic() && ch != 'e' && ch != 'E' {
            push_num(&mut token, &mut nums);
            flush(cmd, &mut nums, &mut pb, &mut x, &mut y, &mut sx, &mut sy);
            cmd = ch;
            if ch == 'Z' || ch == 'z' {
                flush(cmd, &mut nums, &mut pb, &mut x, &mut y, &mut sx, &mut sy);
            }
        } else if ch == ',' || ch.is_whitespace() {
            push_num(&mut token, &mut nums);
        } else if ch == '-' && !token.is_empty() && !token.ends_with('e') && !token.ends_with('E') {
            push_num(&mut token, &mut nums);
            token.push(ch);
        } else {
            token.push(ch);
        }
    }
    push_num(&mut token, &mut nums);
    flush(cmd, &mut nums, &mut pb, &mut x, &mut y, &mut sx, &mut sy);
    pb.finish()
}

fn shape_path(s: &ShapeLayer) -> Option<Path> {
    let g = &s.geometry;
    let (w, h) = (g.size[0] as f32, g.size[1] as f32);
    match s.shape {
        ShapeKind::Rect => Rect::from_xywh(-w / 2.0, -h / 2.0, w, h).map(PathBuilder::from_rect),
        ShapeKind::Ellipse => Rect::from_xywh(-w / 2.0, -h / 2.0, w, h).and_then(PathBuilder::from_oval),
        ShapeKind::RoundedRect => {
            let r = (g.radius as f32).min(w / 2.0).min(h / 2.0).max(0.0);
            let (x0, y0, x1, y1) = (-w / 2.0, -h / 2.0, w / 2.0, h / 2.0);
            let k = 0.552_284_8 * r;
            let mut pb = PathBuilder::new();
            pb.move_to(x0 + r, y0);
            pb.line_to(x1 - r, y0);
            pb.cubic_to(x1 - r + k, y0, x1, y0 + r - k, x1, y0 + r);
            pb.line_to(x1, y1 - r);
            pb.cubic_to(x1, y1 - r + k, x1 - r + k, y1, x1 - r, y1);
            pb.line_to(x0 + r, y1);
            pb.cubic_to(x0 + r - k, y1, x0, y1 - r + k, x0, y1 - r);
            pb.line_to(x0, y0 + r);
            pb.cubic_to(x0, y0 + r - k, x0 + r - k, y0, x0 + r, y0);
            pb.close();
            pb.finish()
        }
        ShapeKind::Line => {
            let mut pb = PathBuilder::new();
            pb.move_to(g.from[0] as f32, g.from[1] as f32);
            pb.line_to(g.to[0] as f32, g.to[1] as f32);
            pb.finish()
        }
        ShapeKind::Path => path_from_d(&g.d),
    }
}

fn color(rgba: [f64; 4], opacity: f64) -> tiny_skia::Color {
    tiny_skia::Color::from_rgba(rgba[0] as f32, rgba[1] as f32, rgba[2] as f32, (rgba[3] * opacity).clamp(0.0, 1.0) as f32).unwrap_or(tiny_skia::Color::WHITE)
}

/// A paint as tiny-skia's, a gradient's points mapped from fractions of the content box.
fn sk_paint(p: &Paint, b: [f64; 4]) -> SkPaint<'static> {
    let mut out = SkPaint { anti_alias: true, ..SkPaint::default() };
    let at = |f: [f64; 2]| tiny_skia::Point::from_xy((b[0] + f[0] * (b[2] - b[0])) as f32, (b[1] + f[1] * (b[3] - b[1])) as f32);
    let stops = |ss: &[crate::doc::Stop]| ss.iter().map(|s| tiny_skia::GradientStop::new(s.at as f32, color(s.color.rgba(), 1.0))).collect::<Vec<_>>();
    match p {
        Paint::Color(c) | Paint::Styled(StyledPaint::Solid { color: c }) => out.set_color(color(c.rgba(), 1.0)),
        Paint::Styled(StyledPaint::Linear { from, to, stops: ss, .. }) => {
            if let Some(sh) = tiny_skia::LinearGradient::new(at(*from), at(*to), stops(ss), tiny_skia::SpreadMode::Pad, Tf::identity()) {
                out.shader = sh;
            }
        }
        Paint::Styled(StyledPaint::Radial { center, radius, stops: ss, .. }) => {
            let r = (*radius * (b[2] - b[0]).max(b[3] - b[1])) as f32;
            if let Some(sh) = tiny_skia::RadialGradient::new(at(*center), at(*center), r.max(1e-6), stops(ss), tiny_skia::SpreadMode::Pad, Tf::identity()) {
                out.shader = sh;
            }
        }
    }
    out
}

fn sk_stroke(s: &Stroke, width: f64) -> SkStroke {
    SkStroke {
        width: width as f32,
        line_join: match s.join.as_str() {
            "miter" => tiny_skia::LineJoin::Miter,
            "bevel" => tiny_skia::LineJoin::Bevel,
            _ => tiny_skia::LineJoin::Round,
        },
        line_cap: tiny_skia::LineCap::Round,
        ..SkStroke::default()
    }
}

/// One shape (a text's glyphs, or a shape) filled and stroked into `pm` through `tf`.
fn paint_shape(pm: &mut Pixmap, path: &Path, fill: Option<&Paint>, stroke: Option<&Stroke>, b: [f64; 4], tf: Tf, alpha: f32) {
    let sk_paint = |p: &Paint, b: [f64; 4]| {
        let mut sp = sk_paint(p, b);
        if alpha < 1.0 {
            sp.shader.apply_opacity(alpha);
        }
        sp
    };
    let outside = stroke.filter(|s| s.width > 0.0 && s.align == "outside");
    let inside = stroke.filter(|s| s.width > 0.0 && s.align == "inside");
    let centre = stroke.filter(|s| s.width > 0.0 && s.align != "outside" && s.align != "inside");
    if let Some(s) = outside {
        // Outside: stroked twice as wide, the fill over its inner half.
        pm.stroke_path(path, &sk_paint(&s.paint, b), &sk_stroke(s, s.width * 2.0), tf, None);
    }
    if let Some(f) = fill {
        pm.fill_path(path, &sk_paint(f, b), FillRule::Winding, tf, None);
    }
    if let Some(s) = inside {
        // Inside: stroked twice as wide, kept to the fill's shape.
        let mut mask = Mask::new(pm.width(), pm.height()).unwrap();
        mask.fill_path(path, FillRule::Winding, true, tf);
        pm.stroke_path(path, &sk_paint(&s.paint, b), &sk_stroke(s, s.width * 2.0), tf, Some(&mask));
    }
    if let Some(s) = centre {
        pm.stroke_path(path, &sk_paint(&s.paint, b), &sk_stroke(s, s.width), tf, None);
    }
}

/// A box blur three times over (close to a Gaussian), `r` pixels, of a premultiplied
/// pixmap, in place.
fn blur(pm: &mut Pixmap, r: usize) {
    if r == 0 {
        return;
    }
    let (w, h) = (pm.width() as usize, pm.height() as usize);
    let data = pm.data_mut();
    let mut buf = vec![0u32; w.max(h) * 4];
    for _ in 0..3 {
        for y in 0..h {
            pass(data, y * w * 4, 4, w, r, &mut buf);
        }
        for x in 0..w {
            pass(data, x * 4, w * 4, h, r, &mut buf);
        }
    }
}

/// As [`blur`], of one channel (`w` x `h`, a byte a pixel), in place.
fn blur_alpha(data: &mut [u8], w: usize, h: usize, r: usize) {
    if r == 0 || w == 0 || h == 0 {
        return;
    }
    let mut line = vec![0u8; w.max(h)];
    let win = (2 * r + 1) as u32;
    let run = |line: &mut [u8], n: usize| {
        let src: Vec<u8> = line[..n].to_vec();
        let last = n as isize - 1;
        let at = |i: isize| src[i.clamp(0, last) as usize] as u32;
        let mut acc: u32 = (-(r as isize)..=r as isize).map(at).sum();
        for i in 0..n as isize {
            line[i as usize] = ((acc + win / 2) / win) as u8;
            acc = acc + at(i + r as isize + 1) - at(i - r as isize);
        }
    };
    for _ in 0..3 {
        for y in 0..h {
            line[..w].copy_from_slice(&data[y * w..y * w + w]);
            run(&mut line, w);
            data[y * w..y * w + w].copy_from_slice(&line[..w]);
        }
        // Down the columns all at once, a row at a time (a running sum for each column).
        let src = data.to_vec();
        let last = h as isize - 1;
        let row = |i: isize| &src[(i.clamp(0, last) as usize) * w..(i.clamp(0, last) as usize) * w + w];
        let mut acc = vec![0u32; w];
        for i in -(r as isize)..=r as isize {
            for (a, &v) in acc.iter_mut().zip(row(i)) {
                *a += v as u32;
            }
        }
        for y in 0..h {
            let out = &mut data[y * w..y * w + w];
            for (o, &a) in out.iter_mut().zip(&acc) {
                *o = ((a + win / 2) / win) as u8;
            }
            let (add, sub) = (row(y as isize + r as isize + 1), row(y as isize - r as isize));
            for ((a, &p), &m) in acc.iter_mut().zip(add).zip(sub) {
                *a = *a + p as u32 - m as u32;
            }
        }
    }
}

fn pass(data: &mut [u8], start: usize, step: usize, n: usize, r: usize, buf: &mut [u32]) {
    for i in 0..n {
        for c in 0..4 {
            buf[i * 4 + c] = data[start + i * step + c] as u32;
        }
    }
    let win = (2 * r + 1) as u32;
    let last = n as isize - 1;
    for c in 0..4 {
        // Clamped at the ends: the first and last values carry on outside.
        let at = |i: isize| buf[(i.clamp(0, last) as usize) * 4 + c];
        let mut acc: u32 = (-(r as isize)..=r as isize).map(at).sum();
        for i in 0..n as isize {
            data[start + i as usize * step + c] = (acc / win) as u8;
            acc = acc + at(i + r as isize + 1) - at(i - r as isize);
        }
    }
}

/// Everything a layer needs drawn once laid out.
struct Prepared {
    path: Option<Path>,
    b: [f64; 4],
    tf: Tf,
}

fn prepare(layer: &Layer, parent: Tf) -> (Option<Prepared>, Option<Laid>) {
    let laid = if let Layer::Text(t) = layer { Some(lay_out(t)) } else { None };
    let b = content_box(layer, laid.as_ref());
    let t = layer.transform();
    let anchor = anchor_point(&t.anchor, b, laid.as_ref());
    let tf = parent.pre_concat(layer_tf(t, anchor));
    let path = match layer {
        Layer::Text(_) => laid.as_ref().and_then(text_path),
        Layer::Shape(s) => shape_path(s),
        _ => None,
    };
    (Some(Prepared { path, b, tf }), laid)
}

fn draw_layer(pm: &mut Pixmap, layer: &Layer, parent: Tf, scale_px: f64, notdef: &mut usize, frame: i64) {
    let t = layer.transform();
    if t.opacity <= 0.0 {
        return;
    }
    match layer {
        Layer::Group(g) => {
            let anchor = anchor_point(&t.anchor, [0.0; 4], None);
            let tf = parent.pre_concat(layer_tf(t, anchor));
            draw_children(pm, &g.children, tf, t.opacity, scale_px, notdef, frame);
        }
        Layer::Scroll(s) => draw_scroll(pm, s, parent, t.opacity, scale_px, notdef, frame),
        Layer::Image(i) => draw_image(pm, layer, i, parent),
        Layer::Text(_) | Layer::Shape(_) => {
            let (prep, laid) = prepare(layer, parent);
            if let Some(l) = &laid {
                *notdef += l.notdef;
            }
            let Some(prep) = prep else { return };
            // What is drawn: a shape's path, a text's glyphs (one by one where animators
            // move them), each with its own alpha and fill.
            let pieces: Vec<Piece> = match (layer, &laid) {
                (Layer::Text(tl), Some(ld)) => text_pieces(tl, ld, frame),
                _ => prep.path.clone().map(|p| vec![(p, 1.0, None, None)]).unwrap_or_default(),
            };
            if pieces.is_empty() {
                return;
            }
            let (fill, stroke, shadow, glow) = match layer {
                Layer::Text(TextLayer { fill, stroke, shadow, glow, .. }) => (Some(fill), stroke.as_ref(), shadow.as_ref(), glow.as_ref()),
                Layer::Shape(ShapeLayer { fill, stroke, shadow, .. }) => (fill.as_ref(), stroke.as_ref(), shadow.as_ref(), None),
                _ => (None, None, None, None),
            };
            // Drawn within its own box only (and room for its stroke, shadow and blur),
            // then laid onto the frame there: a title is mostly empty frame.
            let mut whole: Option<Rect> = None;
            for (p, _, _, _) in &pieces {
                if let Some(pb) = p.clone().transform(prep.tf) {
                    let r = pb.bounds();
                    whole = Some(match whole {
                        None => r,
                        Some(w) => Rect::from_ltrb(w.left().min(r.left()), w.top().min(r.top()), w.right().max(r.right()), w.bottom().max(r.bottom())).unwrap_or(w),
                    });
                }
            }
            let Some(pbx) = whole else { return };
            // Nothing under it and nothing to fade: drawn straight onto the frame (an
            // inside outline keeps to its own box, its mask the box's size).
            if glow.is_none() && shadow.is_none() && t.opacity >= 1.0 && !stroke.is_some_and(|s| s.width > 0.0 && s.align == "inside") {
                for (p, a, f, gb) in &pieces {
                    paint_shape(pm, p, f.as_ref().or(fill), stroke, gb.unwrap_or(prep.b), prep.tf, *a);
                }
                return;
            }
            let sc = {
                let (a, b, c, d) = (prep.tf.sx as f64, prep.tf.ky as f64, prep.tf.kx as f64, prep.tf.sy as f64);
                ((a * a + b * b).sqrt()).max((c * c + d * d).sqrt())
            };
            let sw = stroke.map(|s| s.width * if s.align == "outside" || s.align == "inside" { 2.0 } else { 1.0 }).unwrap_or(0.0) * sc;
            let mut margin = sw + 2.0;
            for sh in [glow, shadow].into_iter().flatten() {
                margin = margin.max(sw + 2.0 + sh.blur * scale_px * 1.5 + sh.offset[0].abs().max(sh.offset[1].abs()) * scale_px);
            }
            let x0 = ((pbx.left() as f64 - margin).floor() as i32).max(0);
            let y0 = ((pbx.top() as f64 - margin).floor() as i32).max(0);
            let x1 = ((pbx.right() as f64 + margin).ceil() as i32).min(pm.width() as i32);
            let y1 = ((pbx.bottom() as f64 + margin).ceil() as i32).min(pm.height() as i32);
            if x1 <= x0 || y1 <= y0 {
                return;
            }
            let (bw, bh) = ((x1 - x0) as u32, (y1 - y0) as u32);
            let local = Tf::from_translate(-x0 as f32, -y0 as f32).pre_concat(prep.tf);
            let mut own = Pixmap::new(bw, bh).unwrap();
            // Under it: its glow, then its shadow, each its shape blurred in its color.
            for sh in [glow, shadow].into_iter().flatten() {
                let mut s = Pixmap::new(bw, bh).unwrap();
                let moved = Tf::from_translate((sh.offset[0] * scale_px) as f32, (-sh.offset[1] * scale_px) as f32).pre_concat(local);
                let r = (sh.blur * scale_px / 2.0).round() as usize;
                if let Some(c) = sh.paint.solid() {
                    // One color: only its shape's coverage blurred (a quarter of the
                    // work), then colored.
                    let white = Paint::white();
                    for (p, a, _, _) in &pieces {
                        paint_shape(&mut s, p, Some(&white), stroke, prep.b, moved, *a);
                    }
                    let mut alpha: Vec<u8> = s.data().chunks_exact(4).map(|px| px[3]).collect();
                    blur_alpha(&mut alpha, bw as usize, bh as usize, r);
                    let k = color(c, 1.0).premultiply().to_color_u8();
                    let (cr, cg, cb, ca) = (k.red() as u32, k.green() as u32, k.blue() as u32, k.alpha() as u32);
                    for (px, &a) in s.data_mut().chunks_exact_mut(4).zip(&alpha) {
                        let a = a as u32;
                        px.copy_from_slice(&[((cr * a + 127) / 255) as u8, ((cg * a + 127) / 255) as u8, ((cb * a + 127) / 255) as u8, ((ca * a + 127) / 255) as u8]);
                    }
                } else {
                    for (p, a, _, gb) in &pieces {
                        paint_shape(&mut s, p, Some(&sh.paint), stroke, gb.unwrap_or(prep.b), moved, *a);
                    }
                    blur(&mut s, r);
                }
                own.draw_pixmap(0, 0, s.as_ref(), &PixmapPaint { opacity: sh.opacity.clamp(0.0, 1.0) as f32, ..PixmapPaint::default() }, Tf::identity(), None);
            }
            for (p, a, f, gb) in &pieces {
                paint_shape(&mut own, p, f.as_ref().or(fill), stroke, gb.unwrap_or(prep.b), local, *a);
            }
            pm.draw_pixmap(x0, y0, own.as_ref(), &PixmapPaint { opacity: t.opacity.clamp(0.0, 1.0) as f32, ..PixmapPaint::default() }, Tf::identity(), None);
        }
    }
}

/// A picture through its transform: a raster one filtered from its own pixels, an SVG
/// drawn at the size it shows.
fn draw_image(pm: &mut Pixmap, layer: &Layer, i: &crate::doc::ImageLayer, parent: Tf) {
    let Some(src) = crate::images::load(&i.src) else { return };
    let Some([w, h]) = crate::images::layer_size(i) else { return };
    let (Some(prep), _) = prepare(layer, parent) else { return };
    // Its size on the frame, in pixels (the larger of the transform's scales).
    let (a, b, c, d) = (prep.tf.sx as f64, prep.tf.ky as f64, prep.tf.kx as f64, prep.tf.sy as f64);
    let (kx, ky) = ((a * a + b * b).sqrt(), (c * c + d * d).sqrt());
    let (pw, ph) = ((w * kx).ceil().max(1.0) as u32, (h * ky).ceil().max(1.0) as u32);
    let Some(px) = crate::images::pixels(&i.src, &src, pw, ph) else { return };
    // Its pixels (top left first, y down) onto its box in its own units (y up).
    let to_box = Tf::from_row((w / px.width() as f64) as f32, 0.0, 0.0, (-h / px.height() as f64) as f32, (-w / 2.0) as f32, (h / 2.0) as f32);
    let paint = PixmapPaint { opacity: layer.transform().opacity.clamp(0.0, 1.0) as f32, quality: tiny_skia::FilterQuality::Bicubic, ..PixmapPaint::default() };
    pm.draw_pixmap(0, 0, px.as_ref().as_ref(), &paint, prep.tf.pre_concat(to_box), None);
}

/// A roll or crawl at `frame` (scroll.rs): its children in view moved along, a whole
/// number of pixels a frame, or (subpixel) drawn four times over in the way it moves
/// and filtered down.
fn draw_scroll(pm: &mut Pixmap, s: &crate::doc::ScrollLayer, parent: Tf, opacity: f64, scale_px: f64, notdef: &mut usize, frame: i64) {
    let (w, h) = (pm.width(), pm.height());
    let doc = TitleDoc { layers: vec![Layer::Scroll(s.clone())], ..TitleDoc::default() };
    let plan = crate::scroll::plan(&doc, s, w, h);
    let off = crate::scroll::shift(&plan, frame);
    let boxes = crate::scroll::child_boxes(s, w, h);
    let window = plan.window;
    // Only the children in view (and a margin) this frame.
    let kids: Vec<Layer> = s
        .children
        .iter()
        .zip(&boxes)
        .filter(|(_, b)| {
            b.is_some_and(|b| {
                let (a, z) = if plan.roll { (b[1], b[3]) } else { (b[0], b[2]) };
                z + off >= -64.0 && a + off <= window + 64.0
            })
        })
        .map(|(c, _)| c.clone())
        .collect();
    let base = parent.pre_concat(layer_tf(&s.transform, [0.0, 0.0]));
    // Moving up (a roll) is towards smaller pixel y; left (a crawl) towards smaller x.
    let (dx, dy) = if plan.roll { (0.0, off) } else { (off, 0.0) };
    if !plan.subpixel {
        let tf = Tf::from_translate(dx.round() as f32, dy.round() as f32).pre_concat(base);
        draw_children(pm, &kids, tf, opacity, scale_px, notdef, frame);
        return;
    }
    // Subpixel: four times the pixels the way it moves, then each four averaged.
    let (sw, sh) = if plan.roll { (w, h * 4) } else { (w * 4, h) };
    let mut big = Pixmap::new(sw, sh).unwrap();
    let up = if plan.roll { Tf::from_scale(1.0, 4.0) } else { Tf::from_scale(4.0, 1.0) };
    let tf = up.pre_concat(Tf::from_translate(dx as f32, dy as f32)).pre_concat(base);
    draw_children(&mut big, &kids, tf, 1.0, scale_px, notdef, frame);
    let mut small = Pixmap::new(w, h).unwrap();
    let (bd, sd) = (big.data(), small.data_mut());
    for y in 0..h as usize {
        for x in 0..w as usize {
            for c in 0..4 {
                let mut sum = 0u32;
                for k in 0..4usize {
                    let (bx, by) = if plan.roll { (x, y * 4 + k) } else { (x * 4 + k, y) };
                    sum += bd[(by * sw as usize + bx) * 4 + c] as u32;
                }
                sd[(y * w as usize + x) * 4 + c] = ((sum + 2) / 4) as u8;
            }
        }
    }
    pm.draw_pixmap(0, 0, small.as_ref(), &PixmapPaint { opacity: opacity as f32, ..PixmapPaint::default() }, Tf::identity(), None);
}

fn draw_children(pm: &mut Pixmap, kids: &[Layer], tf: Tf, opacity: f64, scale_px: f64, notdef: &mut usize, frame: i64) {
    if opacity >= 1.0 {
        for k in kids {
            draw_layer(pm, k, tf, scale_px, notdef, frame);
        }
    } else {
        let mut g = Pixmap::new(pm.width(), pm.height()).unwrap();
        for k in kids {
            draw_layer(&mut g, k, tf, scale_px, notdef, frame);
        }
        pm.draw_pixmap(0, 0, g.as_ref(), &PixmapPaint { opacity: opacity as f32, ..PixmapPaint::default() }, Tf::identity(), None);
    }
}

/// The document drawn at `width` x `height` as it is at frame `frame` (its keyframes
/// applied), and how many characters no face could draw.
pub fn draw(doc: &TitleDoc, frame: i64, width: u32, height: u32) -> (Frame, usize) {
    let doc = &crate::keys::at(doc, frame);
    let (w, h) = (width.max(1), height.max(1));
    let mut pm = Pixmap::new(w, h).unwrap();
    let mut notdef = 0;
    let tf = frame_tf(w, h);
    for l in &doc.layers {
        draw_layer(&mut pm, l, tf, h as f64, &mut notdef, frame);
    }
    (Frame { width: w, height: h, rgba: pm.take() }, notdef)
}

/// Where each layer's ink lands in pixels, for handles: [(id, [x0, y0, x1, y1], anchor
/// [x, y], units: [(char, word, line, [x0, y0, x1, y1])])] (boxes axis-aligned).
#[allow(clippy::type_complexity)]
pub fn bounds(doc: &TitleDoc, width: u32, height: u32) -> Vec<(String, [f64; 4], [f64; 2], Vec<(usize, usize, usize, [f64; 4])>)> {
    bounds_at(doc, 0, width, height)
}

/// As [`bounds`], at frame `frame` (its keyframes applied).
#[allow(clippy::type_complexity)]
pub fn bounds_at(doc: &TitleDoc, frame: i64, width: u32, height: u32) -> Vec<(String, [f64; 4], [f64; 2], Vec<(usize, usize, usize, [f64; 4])>)> {
    let doc = &crate::keys::at(doc, frame);
    let tf = frame_tf(width.max(1), height.max(1));
    let mut out = Vec::new();
    fn walk(ls: &[Layer], parent: Tf, out: &mut Vec<(String, [f64; 4], [f64; 2], Vec<(usize, usize, usize, [f64; 4])>)>) {
        for l in ls {
            match l {
                Layer::Group(g) => {
                    let t = layer_tf(&g.transform, anchor_point(&g.transform.anchor, [0.0; 4], None));
                    walk(&g.children, parent.pre_concat(t), out);
                }
                Layer::Scroll(s) => walk(&s.children, parent.pre_concat(layer_tf(&s.transform, [0.0, 0.0])), out),
                Layer::Text(_) | Layer::Shape(_) | Layer::Image(_) => {
                    let (prep, laid) = prepare(l, parent);
                    let Some(prep) = prep else { continue };
                    let pbox = |b: [f64; 4]| {
                        let mut pts = [tiny_skia::Point::from_xy(b[0] as f32, b[1] as f32), tiny_skia::Point::from_xy(b[2] as f32, b[1] as f32),
                                       tiny_skia::Point::from_xy(b[2] as f32, b[3] as f32), tiny_skia::Point::from_xy(b[0] as f32, b[3] as f32)];
                        prep.tf.map_points(&mut pts);
                        let xs = pts.iter().map(|p| p.x as f64);
                        let ys = pts.iter().map(|p| p.y as f64);
                        [xs.clone().fold(f64::MAX, f64::min), ys.clone().fold(f64::MAX, f64::min), xs.fold(f64::MIN, f64::max), ys.fold(f64::MIN, f64::max)]
                    };
                    let a = anchor_point(&l.transform().anchor, prep.b, laid.as_ref());
                    let mut ap = [tiny_skia::Point::from_xy(a[0] as f32, a[1] as f32)];
                    prep.tf.map_points(&mut ap);
                    let units = laid.as_ref().map(|ld| ld.glyphs.iter().map(|g| (g.char_index, g.word_index, g.line_index, pbox(g.ink))).collect()).unwrap_or_default();
                    out.push((l.id().to_string(), pbox(prep.b), [ap[0].x as f64, ap[0].y as f64], units));
                }
            }
        }
    }
    walk(&doc.layers, tf, &mut out);
    out
}
