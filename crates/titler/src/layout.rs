//! Text laid out (§4.1–4.3): a text layer's characters shaped into placed glyphs, in the
//! layer's own units (the frame 1.0 high, y up, the first baseline at y = 0).
//!
//! Each paragraph (split at newlines) is split into lines: where the text breaks, and,
//! with a box, where the next word would pass its width (Unicode line breaking). Each
//! line is put in display order by the Unicode bidirectional algorithm, each run of one
//! direction split where the face drawing it changes (a character the asked-for face
//! lacks drawn from the fallback chain) or its script does, and each piece shaped
//! (rustybuzz: HarfBuzz's shaping) with the run's direction, kerning and ligatures as
//! the style says, tracking added after each character. Lines are aligned left, centered,
//! right or justified (within the box, else about x = 0) and set a leading apart.

use std::ops::Range;

use rustybuzz::ttf_parser::Tag;
use unicode_bidi::BidiInfo;
use unicode_script::{Script, UnicodeScript};

use crate::doc::TextLayer;
use crate::fonts;

/// A glyph placed: its face and id, its pen position (the baseline, layer units), the
/// scale from font units, and which character, word and line it is.
#[derive(Clone, Debug, PartialEq)]
pub struct Glyph {
    pub face: fontdb::ID,
    pub id: u16,
    pub x: f64,
    pub y: f64,
    pub scale: f64,
    pub char_index: usize,
    pub word_index: usize,
    pub line_index: usize,
    /// Its ink, [x0, y0, x1, y1] in layer units (empty for a space).
    pub ink: [f64; 4],
    pub weight: u16,
    /// Turned this far (radians, counterclockwise) about its pen position: on a path.
    pub angle: f64,
}

#[derive(Clone, Debug, Default)]
pub struct Laid {
    pub glyphs: Vec<Glyph>,
    /// The union of the glyphs' ink, [x0, y0, x1, y1]; zero if none.
    pub ink: [f64; 4],
    /// Each line's baseline y and its first and last glyph's x extent.
    pub lines: Vec<(f64, f64, f64)>,
    /// Characters no face here could draw (each a .notdef box).
    pub notdef: usize,
}

fn cased(text: &str, case: &str) -> String {
    match case {
        "upper" => text.to_uppercase(),
        "lower" => text.to_lowercase(),
        "title" => {
            let mut out = String::with_capacity(text.len());
            let mut start = true;
            for c in text.chars() {
                if start && c.is_alphabetic() {
                    out.extend(c.to_uppercase());
                    start = false;
                } else {
                    out.push(c);
                    if c.is_whitespace() {
                        start = true;
                    }
                }
            }
            out
        }
        _ => text.to_string(),
    }
}

/// A character that stays with the face of the one before it: a combining mark, a
/// joiner, a variation selector.
fn clings(c: char) -> bool {
    matches!(c, '\u{200C}' | '\u{200D}' | '\u{FE00}'..='\u{FE0F}' | '\u{E0100}'..='\u{E01EF}') || matches!(c.script(), Script::Inherited)
}

struct Shaped {
    /// (face, glyph id, advance, x offset, y offset, cluster, units per em) in font units.
    glyphs: Vec<(fontdb::ID, u16, f64, f64, f64, usize, f64)>,
}

/// Pieces of `range` of `text` (logical order) that one face and one script draw.
fn pieces(text: &str, range: Range<usize>, chain: &[fontdb::ID]) -> Vec<(Range<usize>, fontdb::ID)> {
    let mut out: Vec<(Range<usize>, fontdb::ID, Script)> = Vec::new();
    for (i, c) in text[range.clone()].char_indices() {
        let at = range.start + i;
        let end = at + c.len_utf8();
        let script = c.script();
        if let Some(last) = out.last_mut()
            && (clings(c) || (fonts::has(last.1, c) && (script == last.2 || matches!(script, Script::Common | Script::Inherited) || matches!(last.2, Script::Common))))
        {
            last.0.end = end;
            if matches!(last.2, Script::Common) && !matches!(script, Script::Common | Script::Inherited) {
                last.2 = script;
            }
            continue;
        }
        let face = fonts::for_char(chain, c).unwrap_or_else(|| chain[0]);
        out.push((at..end, face, script));
    }
    out.into_iter().map(|(r, f, _)| (r, f)).collect()
}

fn shape(text: &str, range: Range<usize>, face_id: fontdb::ID, rtl: bool, layer: &TextLayer) -> Option<Shaped> {
    let (bytes, index) = fonts::data(face_id)?;
    let mut face = rustybuzz::Face::from_slice(&bytes, index)?;
    // A variable face drawn at the weight asked for.
    let wght = Tag::from_bytes(b"wght");
    if face.variation_axes().into_iter().any(|a| a.tag == wght) {
        face.set_variation(wght, layer.style.font_weight as f32);
    }
    let mut buf = rustybuzz::UnicodeBuffer::new();
    buf.push_str(&text[range.clone()]);
    buf.set_direction(if rtl { rustybuzz::Direction::RightToLeft } else { rustybuzz::Direction::LeftToRight });
    buf.guess_segment_properties();
    let mut feats = Vec::new();
    if !layer.style.kerning {
        feats.push(rustybuzz::Feature::new(Tag::from_bytes(b"kern"), 0, ..));
    }
    if !layer.style.ligatures {
        feats.push(rustybuzz::Feature::new(Tag::from_bytes(b"liga"), 0, ..));
        feats.push(rustybuzz::Feature::new(Tag::from_bytes(b"clig"), 0, ..));
    }
    let out = rustybuzz::shape(&face, &feats, buf);
    let upem = face.units_per_em() as f64;
    let glyphs = out
        .glyph_infos()
        .iter()
        .zip(out.glyph_positions())
        .map(|(i, p)| (face_id, i.glyph_id as u16, p.x_advance as f64, p.x_offset as f64, p.y_offset as f64, range.start + i.cluster as usize, upem))
        .collect();
    Some(Shaped { glyphs })
}

/// A stretch of a paragraph shaped in display order, its glyphs with advances in layer
/// units: [(face, id, x advance, x offset, y offset, char index, scale)].
fn shape_line(text: &str, bidi: &BidiInfo, para: &unicode_bidi::ParagraphInfo, line: Range<usize>, chain: &[fontdb::ID], layer: &TextLayer)
    -> Vec<(fontdb::ID, u16, f64, f64, f64, usize, f64)> {
    let size = layer.style.size;
    let (levels, runs) = bidi.visual_runs(para, line.clone());
    let mut out = Vec::new();
    for run in runs {
        let rtl = levels[run.start].is_rtl();
        let mut ps = pieces(text, run.clone(), chain);
        if rtl {
            ps.reverse();
        }
        for (r, face) in ps {
            if let Some(s) = shape(text, r, face, rtl, layer) {
                for (f, id, adv, xo, yo, cl, upem) in s.glyphs {
                    let k = size / upem;
                    out.push((f, id, adv * k, xo * k, yo * k, cl, k));
                }
            }
        }
    }
    // Tracking: after each character (each cluster's last glyph), but the line's last.
    let track = layer.style.tracking * size;
    if track != 0.0 && out.len() > 1 {
        for k in 0..out.len() - 1 {
            if out[k].5 != out[k + 1].5 {
                out[k].2 += track;
            }
        }
    }
    out
}

fn width(gs: &[(fontdb::ID, u16, f64, f64, f64, usize, f64)]) -> f64 {
    gs.iter().map(|g| g.2).sum()
}

/// Lay out a text layer (see the module).
pub fn lay_out(layer: &TextLayer) -> Laid {
    let text = cased(&layer.content, &layer.style.case);
    let chain = fonts::chain(&layer.style.font_family, layer.style.font_weight, &layer.style.font_style);
    if chain.is_empty() {
        return Laid::default();
    }
    let size = layer.style.size;
    let lead = layer.style.leading * size;
    let wrap = layer.paragraph.wrap.filter(|w| *w > 0.0);
    let align = layer.paragraph.align.as_str();
    let default_level = match layer.paragraph.direction.as_str() {
        "rtl" => Some(unicode_bidi::Level::rtl()),
        "ltr" => Some(unicode_bidi::Level::ltr()),
        _ => None,
    };
    let mut laid = Laid::default();
    let mut line_no = 0usize;
    let mut word_no = 0usize;
    let mut offset = 0usize;
    for para_text in text.split('\n') {
        let bidi = BidiInfo::new(para_text, default_level);
        let Some(para) = bidi.paragraphs.first() else {
            line_no += 1;
            offset += para_text.len() + 1;
            continue;
        };
        // Lines: greedily as many words as fit the box.
        let mut lines: Vec<Range<usize>> = Vec::new();
        if let Some(w) = wrap {
            let measure = |r: Range<usize>| {
                let end = para_text[r.clone()].trim_end().len() + r.start;
                width(&shape_line(para_text, &bidi, para, r.start..end.max(r.start), &chain, layer))
            };
            let mut start = 0;
            let mut fit: Option<usize> = None;
            for (b, _) in unicode_linebreak::linebreaks(para_text) {
                if fit.is_none() || measure(start..b) <= w {
                    fit = Some(b); // it fits (or is the line's first word: taken however long)
                } else {
                    let f = fit.unwrap_or(b);
                    lines.push(start..f);
                    start = f;
                    fit = Some(b);
                }
            }
            if start < para_text.len() || lines.is_empty() {
                lines.push(start..para_text.len());
            }
        } else {
            lines.push(0..para_text.len());
        }
        let last = lines.len().saturating_sub(1);
        for (li, line) in lines.into_iter().enumerate() {
            let end = para_text[line.clone()].trim_end().len() + line.start;
            let gs = shape_line(para_text, &bidi, para, line.start..end.max(line.start), &chain, layer);
            let w = width(&gs);
            let y = -(line_no as f64) * lead;
            let justify = align == "justify" && li != last && wrap.is_some();
            let x0 = match (align, wrap) {
                ("left", Some(bw)) | ("justify", Some(bw)) => -bw / 2.0,
                ("right", Some(bw)) => bw / 2.0 - w,
                ("left", None) | ("justify", None) => 0.0,
                ("right", None) => -w,
                _ => -w / 2.0,
            };
            // Justified: the room left shared out between the spaces.
            let spaces = gs.iter().filter(|g| para_text[g.5..].starts_with(' ')).count();
            let gap = if justify && spaces > 0 { (wrap.unwrap() - w) / spaces as f64 } else { 0.0 };
            let mut pen = x0;
            let mut prev_space = true;
            for (face, id, adv, xo, yo, cl, k) in gs {
                let is_space = para_text[cl..].starts_with(char::is_whitespace);
                if !is_space && prev_space {
                    word_no += 1;
                }
                prev_space = is_space;
                let gx = pen + xo;
                let gy = y + yo;
                let ink = glyph_ink(face, id, layer.style.font_weight).map(|[a, b, c, d]| [gx + a * k, gy + b * k, gx + c * k, gy + d * k]).unwrap_or([gx, gy, gx, gy]);
                if id == 0 {
                    laid.notdef += 1;
                }
                laid.glyphs.push(Glyph { face, id, x: gx, y: gy, scale: k, char_index: offset + cl, word_index: word_no.saturating_sub(1), line_index: line_no, ink, weight: layer.style.font_weight, angle: 0.0 });
                pen += adv + if is_space { gap } else { 0.0 };
            }
            laid.lines.push((y, x0, pen));
            line_no += 1;
        }
        offset += para_text.len() + 1;
    }
    if let Some(op) = &layer.on_path {
        bend(&mut laid, op, align);
    }
    let inked: Vec<&Glyph> = laid.glyphs.iter().filter(|g| g.ink[2] > g.ink[0] && g.ink[3] > g.ink[1]).collect();
    if let Some(first) = inked.first() {
        let mut b = first.ink;
        for g in &inked {
            b = [b[0].min(g.ink[0]), b[1].min(g.ink[1]), b[2].max(g.ink[2]), b[3].max(g.ink[3])];
        }
        laid.ink = b;
    }
    laid
}

/// A path as a polyline: its first subpath, curves in short steps.
fn polyline(d: &str) -> Option<Vec<(f64, f64)>> {
    use tiny_skia::PathSegment as S;
    let path = crate::render::path_from_d(d)?;
    let mut pts: Vec<(f64, f64)> = Vec::new();
    let mut last = (0.0f64, 0.0f64);
    for seg in path.segments() {
        match seg {
            S::MoveTo(p) => {
                if !pts.is_empty() {
                    break;
                }
                last = (p.x as f64, p.y as f64);
                pts.push(last);
            }
            S::LineTo(p) => {
                last = (p.x as f64, p.y as f64);
                pts.push(last);
            }
            S::QuadTo(c, p) => {
                let (a, c, p) = (last, (c.x as f64, c.y as f64), (p.x as f64, p.y as f64));
                for i in 1..=24 {
                    let t = i as f64 / 24.0;
                    let u = 1.0 - t;
                    pts.push((u * u * a.0 + 2.0 * u * t * c.0 + t * t * p.0, u * u * a.1 + 2.0 * u * t * c.1 + t * t * p.1));
                }
                last = p;
            }
            S::CubicTo(c1, c2, p) => {
                let (a, b, c, p) = (last, (c1.x as f64, c1.y as f64), (c2.x as f64, c2.y as f64), (p.x as f64, p.y as f64));
                for i in 1..=32 {
                    let t = i as f64 / 32.0;
                    let u = 1.0 - t;
                    pts.push((
                        u * u * u * a.0 + 3.0 * u * u * t * b.0 + 3.0 * u * t * t * c.0 + t * t * t * p.0,
                        u * u * u * a.1 + 3.0 * u * u * t * b.1 + 3.0 * u * t * t * c.1 + t * t * t * p.1,
                    ));
                }
                last = p;
            }
            S::Close => {
                if let Some(&f) = pts.first() {
                    pts.push(f);
                }
                break;
            }
        }
    }
    pts.dedup_by(|a, b| (a.0 - b.0).abs() < 1e-9 && (a.1 - b.1).abs() < 1e-9);
    (pts.len() >= 2).then_some(pts)
}

/// The point at distance `s` along a polyline and its direction (radians); past either
/// end it carries on straight.
fn along(pts: &[(f64, f64)], len: &[f64], s: f64) -> ((f64, f64), f64) {
    let n = pts.len();
    let i = len.partition_point(|&l| l <= s).clamp(1, n - 1);
    let (a, b) = (pts[i - 1], pts[i]);
    let seg = (len[i] - len[i - 1]).max(1e-12);
    let t = (s - len[i - 1]) / seg;
    ((a.0 + (b.0 - a.0) * t, a.1 + (b.1 - a.1) * t), (b.1 - a.1).atan2(b.0 - a.0))
}

/// Every glyph moved onto path `op`: the point of its baseline under its ink's middle
/// set on the path (lines after the first a leading out from it), the glyph turned to it.
fn bend(laid: &mut Laid, op: &crate::doc::OnPath, align: &str) {
    let Some(mut pts) = polyline(&op.d) else { return };
    if op.flip {
        pts.reverse();
    }
    let mut len = vec![0.0];
    for w in pts.windows(2) {
        len.push(len.last().unwrap() + ((w[1].0 - w[0].0).powi(2) + (w[1].1 - w[0].1).powi(2)).sqrt());
    }
    let total = *len.last().unwrap();
    let at = op.at.unwrap_or(match align {
        "left" => 0.0,
        "right" => 1.0,
        _ => 0.5,
    }) * total;
    let lines = laid.lines.clone();
    for g in laid.glyphs.iter_mut() {
        let (_, x0, x1) = lines.get(g.line_index.min(lines.len().saturating_sub(1))).copied().unwrap_or((0.0, 0.0, 0.0));
        let inked = g.ink[2] > g.ink[0];
        let cx = if inked { (g.ink[0] + g.ink[2]) / 2.0 } else { g.x };
        let from = match align {
            "left" | "justify" => x0,
            "right" => x1,
            _ => (x0 + x1) / 2.0,
        };
        let ((px, py), th) = along(&pts, &len, at + (cx - from));
        let (c, s) = (th.cos(), th.sin());
        // Its line's baseline (and its own offset from it) out along the path's left (up)
        // side: the first line's baseline on the path.
        let off = g.y;
        let (qx, qy) = (px - s * off, py + c * off);
        // Its pen position: from its ink's middle, back along the path.
        let (dx, dy) = (g.x - cx, 0.0);
        let (ox, oy) = (qx + c * dx - s * dy, qy + s * dx + c * dy);
        if inked {
            let corners = [(g.ink[0], g.ink[1]), (g.ink[2], g.ink[1]), (g.ink[2], g.ink[3]), (g.ink[0], g.ink[3])];
            let moved: Vec<(f64, f64)> = corners.iter().map(|&(x, y)| (x - g.x, y - g.y)).map(|(x, y)| (ox + c * x - s * y, oy + s * x + c * y)).collect();
            g.ink = [
                moved.iter().map(|p| p.0).fold(f64::MAX, f64::min),
                moved.iter().map(|p| p.1).fold(f64::MAX, f64::min),
                moved.iter().map(|p| p.0).fold(f64::MIN, f64::max),
                moved.iter().map(|p| p.1).fold(f64::MIN, f64::max),
            ];
        } else {
            g.ink = [ox, oy, ox, oy];
        }
        g.x = ox;
        g.y = oy;
        g.angle = th;
    }
}

/// A glyph's ink box in font units, [x0, y0, x1, y1], at a weight.
fn glyph_ink(face: fontdb::ID, id: u16, weight: u16) -> Option<[f64; 4]> {
    let (bytes, index) = fonts::data(face)?;
    let mut f = ttf_parser::Face::parse(&bytes, index).ok()?;
    let wght = ttf_parser::Tag::from_bytes(b"wght");
    if f.variation_axes().into_iter().any(|a| a.tag == wght) {
        f.set_variation(wght, weight as f32);
    }
    let mut b = Bounds::default();
    f.outline_glyph(ttf_parser::GlyphId(id), &mut b)?;
    b.got.then_some([b.x0, b.y0, b.x1, b.y1])
}

#[derive(Default)]
struct Bounds {
    got: bool,
    x0: f64,
    y0: f64,
    x1: f64,
    y1: f64,
}

impl Bounds {
    fn add(&mut self, x: f32, y: f32) {
        let (x, y) = (x as f64, y as f64);
        if !self.got {
            *self = Bounds { got: true, x0: x, y0: y, x1: x, y1: y };
        } else {
            self.x0 = self.x0.min(x);
            self.y0 = self.y0.min(y);
            self.x1 = self.x1.max(x);
            self.y1 = self.y1.max(y);
        }
    }
}

impl ttf_parser::OutlineBuilder for Bounds {
    fn move_to(&mut self, x: f32, y: f32) {
        self.add(x, y);
    }
    fn line_to(&mut self, x: f32, y: f32) {
        self.add(x, y);
    }
    fn quad_to(&mut self, x1: f32, y1: f32, x: f32, y: f32) {
        self.add(x1, y1);
        self.add(x, y);
    }
    fn curve_to(&mut self, x1: f32, y1: f32, x2: f32, y2: f32, x: f32, y: f32) {
        self.add(x1, y1);
        self.add(x2, y2);
        self.add(x, y);
    }
    fn close(&mut self) {}
}
