//! Marks drawn over the picture in a window, after it is shown and never on the canvas,
//! so nothing of them reaches a render or a read of the canvas: guides (safe areas, a
//! center cross, an aspect's frame and the mask outside it), a title's box, handles and
//! text cursor.
//!
//! Marks are placed in canvas pixels and sized in screen pixels (a line's width, a
//! handle's size), so they stay crisp at any size the picture is shown.

use bytemuck::{Pod, Zeroable};

#[derive(Clone, Debug, PartialEq)]
pub enum Shape {
    /// A line from `a` to `b`, `width` screen pixels wide.
    Line { a: [f32; 2], b: [f32; 2], width: f32 },
    /// A filled convex polygon.
    Fill(Vec<[f32; 2]>),
    /// A filled square `size` screen pixels a side, centered on `at`.
    Square { at: [f32; 2], size: f32 },
}

#[derive(Clone, Debug, PartialEq)]
pub struct Mark {
    pub shape: Shape,
    /// R'G'B'A, straight alpha.
    pub colour: [f32; 4],
    /// Shown only while the picture is still (a title's handles: edited only stopped).
    pub still_only: bool,
    /// Shown only while the frame shown is in this span, start to end (an item's
    /// handles: only over its own picture).
    pub frames: Option<(i64, i64)>,
}

impl Mark {
    pub fn line(a: [f32; 2], b: [f32; 2], width: f32, colour: [f32; 4]) -> Mark {
        Mark { shape: Shape::Line { a, b, width }, colour, still_only: false, frames: None }
    }

    pub fn fill(points: Vec<[f32; 2]>, colour: [f32; 4]) -> Mark {
        Mark { shape: Shape::Fill(points), colour, still_only: false, frames: None }
    }

    pub fn square(at: [f32; 2], size: f32, colour: [f32; 4]) -> Mark {
        Mark { shape: Shape::Square { at, size }, colour, still_only: false, frames: None }
    }

    pub fn still(self) -> Mark {
        Mark { still_only: true, ..self }
    }

    /// Shown only while the frame shown is from `start` up to `end`.
    pub fn during(self, start: i64, end: i64) -> Mark {
        Mark { frames: Some((start, end)), ..self }
    }

    /// Whether it shows over frame `frame` (None: no frame shown yet).
    pub fn shows_at(&self, frame: Option<i64>) -> bool {
        self.frames.is_none_or(|(a, b)| frame.is_some_and(|f| f >= a && f < b))
    }
}

/// Sound tracks' waveforms over the bottom of the picture, scrolling past a playhead
/// fixed at its middle: one lane per track, each its peaks by column of `per` frames.
#[derive(Clone, Debug, Default, PartialEq)]
pub struct Waves {
    /// Per lane, each column's least and greatest sample (-1 to 1).
    pub lanes: Vec<(Vec<f32>, Vec<f32>)>,
    /// The frame column 0 starts at.
    pub first: f64,
    /// Frames a column covers.
    pub per: f64,
    /// The clip's frames, 0 to `end`: no wave past either end.
    pub end: i64,
    /// Frames across the picture's width.
    pub span: f64,
    /// Share of the picture's height the lanes take, from its bottom.
    pub height: f32,
}

const WAVE_GROUND: [f32; 4] = [0.0, 0.0, 0.0, 0.45];
const WAVE: [f32; 4] = [0.45, 0.85, 0.55, 0.9];
const WAVE_AXIS: [f32; 4] = [1.0, 1.0, 1.0, 0.18];
const WAVE_PLAYHEAD: [f32; 4] = [1.0, 0.3, 0.3, 0.9];

impl Waves {
    /// Columns a span is drawn with, whatever its length.
    pub const COLUMNS: f64 = 640.0;

    /// The frames its columns cover, `first` up to this.
    pub fn last(&self) -> f64 {
        self.first + self.lanes.first().map_or(0, |l| l.0.len()) as f64 * self.per
    }

    /// The marks over a `canvas`-pixel picture at frame `frame` (the frame's middle at
    /// the picture's middle).
    pub fn marks(&self, frame: i64, canvas: (u32, u32)) -> Vec<Mark> {
        let (w, h) = (canvas.0 as f32, canvas.1 as f32);
        let n = self.lanes.len();
        if n == 0 || self.span <= 0.0 || self.per <= 0.0 {
            return Vec::new();
        }
        let top = h * (1.0 - self.height.clamp(0.05, 1.0));
        let lane_h = (h - top) / n as f32;
        let mut out = vec![Mark::fill(vec![[0.0, top], [w, top], [w, h], [0.0, h]], WAVE_GROUND)];
        let centre = frame as f64 + 0.5;
        let x_of = |f: f64| (w as f64 / 2.0 + (f - centre) / self.span * w as f64) as f32;
        // The columns in view, and only within the clip.
        let (lo, hi) = ((centre - self.span / 2.0).max(0.0), (centre + self.span / 2.0).min(self.end as f64));
        let c0 = ((lo - self.first) / self.per).floor().max(0.0) as usize;
        for (k, (min, max)) in self.lanes.iter().enumerate() {
            let mid = top + lane_h * (k as f32 + 0.5);
            let half = lane_h * 0.45;
            out.push(Mark::line([x_of(0.0).max(0.0), mid], [x_of(self.end as f64).min(w), mid], 1.0, WAVE_AXIS));
            for c in c0..min.len() {
                let (a, b) = (self.first + c as f64 * self.per, self.first + (c + 1) as f64 * self.per);
                if a >= hi {
                    break;
                }
                let (x0, x1) = (x_of(a.max(lo)), x_of(b.min(hi)));
                // A column a hair wide at least, so quiet stretches still show their line.
                let (y0, y1) = (mid - max[c].clamp(-1.0, 1.0) * half, mid - min[c].clamp(-1.0, 1.0) * half);
                let (y0, y1) = if y1 - y0 < 1.0 { (mid - 0.5, mid + 0.5) } else { (y0, y1) };
                out.push(Mark::fill(vec![[x0, y0], [x1, y0], [x1, y1], [x0, y1]], WAVE));
            }
        }
        out.push(Mark::line([w / 2.0, top], [w / 2.0, h], 2.0, WAVE_PLAYHEAD));
        out
    }
}

/// The safe areas: action and title safe, as shares of the frame.
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub enum Safe {
    #[default]
    None,
    /// 93% and 90% (SMPTE ST 2046-1, for HD and beyond).
    Modern,
    /// 90% and 80%, as for standard definition.
    Classic,
}

impl Safe {
    pub fn name(self) -> &'static str {
        match self {
            Safe::None => "",
            Safe::Modern => "93/90",
            Safe::Classic => "90/80",
        }
    }

    pub fn parse(s: &str) -> Option<Safe> {
        Some(match s {
            "" | "none" => Safe::None,
            "93/90" => Safe::Modern,
            "90/80" => Safe::Classic,
            _ => return None,
        })
    }
}

/// How the picture outside an aspect's frame is shown.
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub enum Mask {
    #[default]
    None,
    Dim,
    Solid,
}

impl Mask {
    pub fn name(self) -> &'static str {
        match self {
            Mask::None => "",
            Mask::Dim => "dim",
            Mask::Solid => "solid",
        }
    }

    pub fn parse(s: &str) -> Option<Mask> {
        Some(match s {
            "" | "none" => Mask::None,
            "dim" => Mask::Dim,
            "solid" => Mask::Solid,
            _ => return None,
        })
    }
}

/// The aspects a guide frames, by name, as width over height.
pub const ASPECTS: [(&str, f64); 6] = [("2.39", 2.39), ("1.85", 1.85), ("4:3", 4.0 / 3.0), ("9:16", 9.0 / 16.0), ("4:5", 0.8), ("1:1", 1.0)];

/// A monitor's guides.
#[derive(Clone, Debug, Default, PartialEq)]
pub struct Guides {
    pub safe: Safe,
    pub centre: bool,
    /// An aspect's name (one of `ASPECTS`); empty for none.
    pub aspect: String,
    pub mask: Mask,
}

const GUIDE: [f32; 4] = [1.0, 1.0, 1.0, 0.55];
const TITLE_SAFE: [f32; 4] = [1.0, 0.85, 0.2, 0.7];
const ASPECT: [f32; 4] = [0.35, 0.8, 1.0, 0.85];

impl Guides {
    pub fn is_empty(&self) -> bool {
        self.safe == Safe::None && !self.centre && self.aspect.is_empty()
    }

    /// The marks for a canvas of `canvas` pixels.
    pub fn marks(&self, canvas: (u32, u32)) -> Vec<Mark> {
        let (w, h) = (canvas.0 as f32, canvas.1 as f32);
        let mut out = Vec::new();
        let rect = |share: f32| {
            let (dx, dy) = (w * (1.0 - share) / 2.0, h * (1.0 - share) / 2.0);
            [dx, dy, w - dx, h - dy]
        };
        if let Some((name, aspect)) = ASPECTS.iter().find(|(n, _)| *n == self.aspect) {
            let _ = name;
            let a = *aspect as f32;
            // The largest frame of that aspect inside the canvas, centered.
            let [x0, y0, x1, y1] = if a > w / h {
                let fh = w / a;
                [0.0, (h - fh) / 2.0, w, (h + fh) / 2.0]
            } else {
                let fw = h * a;
                [(w - fw) / 2.0, 0.0, (w + fw) / 2.0, h]
            };
            let shade = match self.mask {
                Mask::None => None,
                Mask::Dim => Some([0.0, 0.0, 0.0, 0.6]),
                Mask::Solid => Some([0.0, 0.0, 0.0, 1.0]),
            };
            if let Some(c) = shade {
                for [a0, b0, a1, b1] in [[0.0, 0.0, w, y0], [0.0, y1, w, h], [0.0, y0, x0, y1], [x1, y0, w, y1]] {
                    if a1 > a0 && b1 > b0 {
                        out.push(Mark::fill(vec![[a0, b0], [a1, b0], [a1, b1], [a0, b1]], c));
                    }
                }
            }
            out.extend(outline([x0, y0, x1, y1], 1.0, ASPECT));
        }
        let (action, title) = match self.safe {
            Safe::None => (None, None),
            Safe::Modern => (Some(0.93), Some(0.90)),
            Safe::Classic => (Some(0.90), Some(0.80)),
        };
        if let Some(s) = action {
            out.extend(outline(rect(s), 1.0, GUIDE));
        }
        if let Some(s) = title {
            out.extend(outline(rect(s), 1.0, TITLE_SAFE));
        }
        if self.centre {
            let (cx, cy, arm) = (w / 2.0, h / 2.0, h * 0.03);
            out.push(Mark::line([cx - arm, cy], [cx + arm, cy], 1.0, GUIDE));
            out.push(Mark::line([cx, cy - arm], [cx, cy + arm], 1.0, GUIDE));
        }
        out
    }
}

/// A rectangle's four sides.
pub fn outline([x0, y0, x1, y1]: [f32; 4], width: f32, colour: [f32; 4]) -> Vec<Mark> {
    polygon(&[[x0, y0], [x1, y0], [x1, y1], [x0, y1]], width, colour)
}

/// A closed polygon's sides.
pub fn polygon(points: &[[f32; 2]], width: f32, colour: [f32; 4]) -> Vec<Mark> {
    (0..points.len()).map(|i| Mark::line(points[i], points[(i + 1) % points.len()], width, colour)).collect()
}

#[repr(C)]
#[derive(Clone, Copy, Debug, Pod, Zeroable)]
pub struct Vertex {
    pub pos: [f32; 2],
    pub colour: [f32; 4],
}

/// The marks as triangles in a `target`-sized window, the canvas drawn at `dst` (x, y,
/// width, height) in it, as normalized device coordinates.
pub fn triangles(marks: &[Mark], canvas: (u32, u32), dst: [f32; 4], target: (u32, u32), still: bool) -> Vec<Vertex> {
    let (sx, sy) = (dst[2] / canvas.0 as f32, dst[3] / canvas.1 as f32);
    let screen = |p: [f32; 2]| [dst[0] + p[0] * sx, dst[1] + p[1] * sy];
    let ndc = |p: [f32; 2]| [p[0] / target.0 as f32 * 2.0 - 1.0, 1.0 - p[1] / target.1 as f32 * 2.0];
    let mut out = Vec::new();
    let mut tri = |a: [f32; 2], b: [f32; 2], c: [f32; 2], colour: [f32; 4]| {
        out.extend([a, b, c].map(|p| Vertex { pos: ndc(p), colour }));
    };
    for m in marks.iter().filter(|m| still || !m.still_only) {
        match &m.shape {
            Shape::Line { a, b, width } => {
                let (a, b) = (screen(*a), screen(*b));
                let (dx, dy) = (b[0] - a[0], b[1] - a[1]);
                let len = (dx * dx + dy * dy).sqrt();
                if len < 1e-3 {
                    continue;
                }
                // Half a width either side, and half a width past each end so corners meet.
                let (ux, uy) = (dx / len * width / 2.0, dy / len * width / 2.0);
                let (nx, ny) = (-uy, ux);
                let (a, b) = ([a[0] - ux, a[1] - uy], [b[0] + ux, b[1] + uy]);
                let q = [[a[0] + nx, a[1] + ny], [b[0] + nx, b[1] + ny], [b[0] - nx, b[1] - ny], [a[0] - nx, a[1] - ny]];
                tri(q[0], q[1], q[2], m.colour);
                tri(q[0], q[2], q[3], m.colour);
            }
            Shape::Fill(points) => {
                let p: Vec<[f32; 2]> = points.iter().map(|&p| screen(p)).collect();
                for i in 1..p.len().saturating_sub(1) {
                    tri(p[0], p[i], p[i + 1], m.colour);
                }
            }
            Shape::Square { at, size } => {
                let c = screen(*at);
                let r = size / 2.0;
                let q = [[c[0] - r, c[1] - r], [c[0] + r, c[1] - r], [c[0] + r, c[1] + r], [c[0] - r, c[1] + r]];
                tri(q[0], q[1], q[2], m.colour);
                tri(q[0], q[2], q[3], m.colour);
            }
        }
    }
    out
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn waves_scroll_past_a_playhead_fixed_at_the_middle() {
        // One lane, a column a frame, loud from frame 10 on.
        let n = 100;
        let lane = ((0..n).map(|f| if f >= 10 { -0.5 } else { 0.0 }).collect(), (0..n).map(|f| if f >= 10 { 0.5 } else { 0.0 }).collect());
        let w = Waves { lanes: vec![lane], first: 0.0, per: 1.0, end: n as i64, span: 20.0, height: 0.25 };
        let cols = |m: &[Mark]| -> Vec<[f32; 2]> {
            m.iter().filter(|m| m.colour == WAVE).map(|m| if let Shape::Fill(p) = &m.shape { [p[0][0], p[2][1] - p[0][1]] } else { unreachable!() }).collect()
        };
        let at10 = w.marks(10, (2000, 1000));
        let c = cols(&at10);
        // Frame 10's column starts at the middle (frame 10's middle there: half a frame left).
        let x10 = c.iter().position(|p| p[1] > 10.0).map(|i| c[i][0]).unwrap();
        assert!((x10 - 950.0).abs() < 1e-3, "{x10}");
        // Before frame 0 nothing: the picture's left half shows frames 0 to 10 only.
        assert!((c[0][0] - (1000.0f32 - 10.5 * 100.0).max(0.0)).abs() < 1e-3, "{:?}", c[0]);
        let at11 = cols(&w.marks(11, (2000, 1000)));
        let x10b = at11.iter().position(|p| p[1] > 10.0).map(|i| at11[i][0]).unwrap();
        assert!((x10 - x10b - 100.0).abs() < 1e-3, "a frame on, it is a frame further left");
        // The ground covers the bottom quarter, the playhead a line at the middle.
        assert!(matches!(&at10[0].shape, Shape::Fill(p) if p[0][1] == 750.0));
        assert!(matches!(at10.last().unwrap().shape, Shape::Line { a, .. } if a[0] == 1000.0));
    }

    #[test]
    fn guides_frame_their_aspect_and_mask_outside_it() {
        let g = Guides { aspect: "2.39".into(), mask: Mask::Solid, ..Guides::default() };
        let marks = g.marks((1920, 1080));
        let fills: Vec<&Vec<[f32; 2]>> = marks.iter().filter_map(|m| if let Shape::Fill(p) = &m.shape { Some(p) } else { None }).collect();
        // Letterboxed: bars above and below, none at the sides.
        assert_eq!(fills.len(), 2);
        let bar = 1080.0 / 2.0 - 1920.0 / 2.39 / 2.0;
        assert!((fills[0][2][1] - bar).abs() < 1e-3, "{:?}", fills[0]);
        let tall = Guides { aspect: "9:16".into(), mask: Mask::Dim, ..Guides::default() }.marks((1920, 1080));
        let sides = tall.iter().filter(|m| matches!(m.shape, Shape::Fill(_))).count();
        assert_eq!(sides, 2, "pillarboxed: bars at the sides");
        let safe = Guides { safe: Safe::Modern, centre: true, ..Guides::default() }.marks((1920, 1080));
        assert_eq!(safe.len(), 10, "two rectangles and a cross");
        assert!(Guides::default().marks((1920, 1080)).is_empty());
    }

    #[test]
    fn marks_land_where_the_canvas_is_shown() {
        // A 1920x1080 canvas shown at half size, 10 pixels in: a square at the canvas
        // center lands at the window's 490, 280 (its first corner 2 up and left).
        let m = [Mark::square([960.0, 540.0], 4.0, [1.0; 4])];
        let v = triangles(&m, (1920, 1080), [10.0, 10.0, 960.0, 540.0], (1000, 600), true);
        assert_eq!(v.len(), 6);
        let x = (v[0].pos[0] + 1.0) / 2.0 * 1000.0;
        let y = (1.0 - v[0].pos[1]) / 2.0 * 600.0;
        assert!((x - 488.0).abs() < 1e-3 && (y - 278.0).abs() < 1e-3, "{x}, {y}");
        assert!(triangles(&[m[0].clone().still()], (1920, 1080), [10.0, 10.0, 960.0, 540.0], (1000, 600), false).is_empty(), "hidden while moving");
    }
}
