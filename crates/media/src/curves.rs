//! Curves and secondaries of a correction (docs/color-curves-secondaries.md): the
//! contract between playback, which reads them from an item's or track's correction, and
//! the compositor, which applies them on the GPU. Everything here works on the working
//! space's R'G'B' values, as the basic controls do (crate::correct), and is the CPU
//! reference the shader is held to.
//!
//! A correction is applied in this order: its basic controls (correct::Grade), its
//! curves, its three ranges' corrections (shadows, midtones, highlights), each of its
//! secondaries (a correction of its own where a qualifier picks the
//! picture), then its look LUT.

use crate::correct::{Grade, LUMA};

/// How many values a curve is carried to the compositor as, evenly spaced over 0 to 1
/// (a hue curve: once round), read with straight lines between.
pub const SAMPLES: usize = 256;

/// The curves of one correction, in the order their tables are carried.
pub const ROWS: [&str; 8] = ["master", "red", "green", "blue", "hue_hue", "hue_saturation", "hue_luma", "luma_saturation"];

/// How far a hue against hue curve turns a hue at its top or bottom, degrees.
pub const HUE_TURN: f32 = 90.0;

/// A curve drawn through points (x, y), each 0 to 1, by a smooth line that never turns
/// back between two points (a monotone cubic), so a curve drawn rising stays rising.
/// No points: the curve that changes nothing.
#[derive(Clone, Debug, Default, PartialEq)]
pub struct Curve {
    /// Sorted by x, no two at the same x.
    pub points: Vec<[f32; 2]>,
}

impl Curve {
    /// From points as set: kept inside 0 to 1, sorted, the later of two at one x kept.
    pub fn new(points: &[[f32; 2]]) -> Curve {
        let mut p: Vec<[f32; 2]> = points.iter().filter(|q| q[0].is_finite() && q[1].is_finite()).map(|q| [q[0].clamp(0.0, 1.0), q[1].clamp(0.0, 1.0)]).collect();
        p.sort_by(|a, b| a[0].total_cmp(&b[0]));
        let mut out: Vec<[f32; 2]> = Vec::with_capacity(p.len());
        for q in p {
            match out.last_mut() {
                Some(last) if (last[0] - q[0]).abs() < 1e-6 => *last = q,
                _ => out.push(q),
            }
        }
        Curve { points: out }
    }

    pub fn is_empty(&self) -> bool {
        self.points.is_empty()
    }

    /// The curve's value at x in 0 to 1. `rest`: what a curve with no points gives
    /// (x itself for a value curve, 0.5 for a hue curve). Before the first point and
    /// after the last the curve is level for a hue curve's kind (`wraps`: it joins round
    /// instead) and runs on to the corners (0, 0) and (1, 1) for a value curve.
    fn at(&self, x: f32, kind: Kind) -> f32 {
        let p = &self.points;
        if p.is_empty() {
            return kind.rest(x);
        }
        // The points the line is drawn through: a value curve's corners where it has
        // none there; a hue curve's last and first again, a turn before and after.
        let mut q: Vec<[f32; 2]> = Vec::with_capacity(p.len() + 2);
        match kind {
            Kind::Value => {
                if p[0][0] > 0.0 {
                    q.push([0.0, 0.0]);
                }
                q.extend_from_slice(p);
                if p[p.len() - 1][0] < 1.0 {
                    q.push([1.0, 1.0]);
                }
            }
            Kind::Hue => {
                let last = p[p.len() - 1];
                q.push([last[0] - 1.0, last[1]]);
                q.extend_from_slice(p);
                q.push([p[0][0] + 1.0, p[0][1]]);
            }
            Kind::Level => {
                if p[0][0] > 0.0 {
                    q.push([0.0, p[0][1]]);
                }
                q.extend_from_slice(p);
                if p[p.len() - 1][0] < 1.0 {
                    q.push([1.0, p[p.len() - 1][1]]);
                }
            }
        }
        if q.len() == 1 {
            return q[0][1];
        }
        monotone(&q, x)
    }

    /// The curve as `SAMPLES` values.
    fn table(&self, kind: Kind) -> [f32; SAMPLES] {
        // A hue curve's last sample is one step short of once round: the first follows it.
        let span = if kind == Kind::Hue { SAMPLES as f32 } else { (SAMPLES - 1) as f32 };
        std::array::from_fn(|i| self.at(i as f32 / span, kind))
    }
}

/// What a curve is of: a value against itself (master, red, green, blue), something
/// against hue (joins round), or something against luma (level past its ends).
#[derive(Clone, Copy, PartialEq, Eq)]
enum Kind {
    Value,
    Hue,
    Level,
}

impl Kind {
    fn rest(self, x: f32) -> f32 {
        if self == Kind::Value { x } else { 0.5 }
    }
}

/// A monotone cubic (Fritsch and Carlson) through `p` (two or more, rising in x) at x.
fn monotone(p: &[[f32; 2]], x: f32) -> f32 {
    let n = p.len();
    let x = x.clamp(p[0][0], p[n - 1][0]);
    let d: Vec<f32> = (0..n - 1).map(|i| (p[i + 1][1] - p[i][1]) / (p[i + 1][0] - p[i][0])).collect();
    let mut m: Vec<f32> = (0..n).map(|i| if i == 0 { d[0] } else if i == n - 1 { d[n - 2] } else if d[i - 1] * d[i] <= 0.0 { 0.0 } else { (d[i - 1] + d[i]) / 2.0 }).collect();
    for i in 0..n - 1 {
        if d[i] == 0.0 {
            (m[i], m[i + 1]) = (0.0, 0.0);
            continue;
        }
        let (a, b) = (m[i] / d[i], m[i + 1] / d[i]);
        let s = a * a + b * b;
        if s > 9.0 {
            let t = 3.0 / s.sqrt();
            (m[i], m[i + 1]) = (t * a * d[i], t * b * d[i]);
        }
    }
    let i = (0..n - 1).rev().find(|&i| x >= p[i][0]).unwrap_or(0);
    let h = p[i + 1][0] - p[i][0];
    let t = (x - p[i][0]) / h;
    let (t2, t3) = (t * t, t * t * t);
    (2.0 * t3 - 3.0 * t2 + 1.0) * p[i][1] + (t3 - 2.0 * t2 + t) * h * m[i] + (-2.0 * t3 + 3.0 * t2) * p[i + 1][1] + (t3 - t2) * h * m[i + 1]
}

/// One correction's curves. The value curves map a channel's value (master: each of
/// the three alike; then red, green and blue their own). The hue curves read the
/// pixel's hue: `hue_hue` turns it (0.5 none, 1 by `HUE_TURN`, 0 back by it),
/// `hue_saturation` scales its color (0.5 as it is, 1 twice, 0 gray), `hue_luma` scales
/// its brightness the more colorful it is (0.5 as it is). `luma_saturation` scales color
/// by the pixel's brightness (0.5 as it is).
#[derive(Clone, Debug, Default, PartialEq)]
pub struct Curves {
    pub master: Curve,
    pub red: Curve,
    pub green: Curve,
    pub blue: Curve,
    pub hue_hue: Curve,
    pub hue_saturation: Curve,
    pub hue_luma: Curve,
    pub luma_saturation: Curve,
}

impl Curves {
    pub fn is_neutral(&self) -> bool {
        self.each().iter().all(|c| c.is_empty())
    }

    fn each(&self) -> [&Curve; 8] {
        [&self.master, &self.red, &self.green, &self.blue, &self.hue_hue, &self.hue_saturation, &self.hue_luma, &self.luma_saturation]
    }

    pub fn curve_mut(&mut self, name: &str) -> Option<&mut Curve> {
        Some(match name {
            "master" => &mut self.master,
            "red" => &mut self.red,
            "green" => &mut self.green,
            "blue" => &mut self.blue,
            "hue_hue" => &mut self.hue_hue,
            "hue_saturation" => &mut self.hue_saturation,
            "hue_luma" => &mut self.hue_luma,
            "luma_saturation" => &mut self.luma_saturation,
            _ => return None,
        })
    }

    pub fn curve(&self, name: &str) -> Option<&Curve> {
        ROWS.iter().position(|r| *r == name).map(|i| self.each()[i])
    }

    /// The curves as the compositor carries them: `ROWS` tables of `SAMPLES`.
    pub fn tables(&self) -> Tables {
        let e = self.each();
        let kinds = [Kind::Value, Kind::Value, Kind::Value, Kind::Value, Kind::Hue, Kind::Hue, Kind::Hue, Kind::Level];
        Tables { rows: std::array::from_fn(|i| e[i].table(kinds[i])), value: !e[..4].iter().all(|c| c.is_empty()), hue: !e[4..].iter().all(|c| c.is_empty()) }
    }
}

/// Curves sampled (Curves::tables), and which halves of them change anything.
#[derive(Clone, Debug, PartialEq)]
pub struct Tables {
    pub rows: [[f32; SAMPLES]; 8],
    /// The value curves (rows 0 to 3) change something; the hue and luma ones (4 to 7).
    pub value: bool,
    pub hue: bool,
}

impl Tables {
    /// Row `row` read at x (0 to 1; a hue row: once round), straight between samples.
    pub fn read(&self, row: usize, x: f32) -> f32 {
        let r = &self.rows[row];
        if (4..7).contains(&row) {
            let f = x.rem_euclid(1.0) * SAMPLES as f32;
            let i = f.floor() as usize % SAMPLES;
            return r[i] + (r[(i + 1) % SAMPLES] - r[i]) * (f - f.floor());
        }
        let f = x.clamp(0.0, 1.0) * (SAMPLES - 1) as f32;
        let i = (f.floor() as usize).min(SAMPLES - 2);
        r[i] + (r[i + 1] - r[i]) * (f - i as f32)
    }

    /// A value curve at v: past 0 and 1 (values over white, under black) it runs on
    /// straight, so what the curve does at its ends carries on.
    fn value_at(&self, row: usize, v: f32) -> f32 {
        if v < 0.0 {
            self.rows[row][0] + v
        } else if v > 1.0 {
            self.rows[row][SAMPLES - 1] + (v - 1.0)
        } else {
            self.read(row, v)
        }
    }

    /// The color `c` through the curves: the reference the shader is held to.
    pub fn apply(&self, c: [f32; 3]) -> [f32; 3] {
        let mut v = c;
        if self.value {
            v = std::array::from_fn(|i| self.value_at(1 + i, self.value_at(0, v[i])));
        }
        if self.hue {
            let (y, cb, cr) = split(v);
            let (hue, chroma) = hue_of(cb, cr);
            let turn = (self.read(4, hue) - 0.5) * 2.0 * HUE_TURN.to_radians();
            let scale = self.read(5, hue) * 2.0 * self.read(7, y) * 2.0;
            // Brightness follows its hue's curve by how colorful the pixel is: a gray,
            // which has no hue, is left alone.
            let lift = 1.0 + (self.read(6, hue) - 0.5) * 2.0 * (chroma / FULL_CHROMA).min(1.0);
            let (s, k) = turn.sin_cos();
            v = join(y * lift, (cb * k - cr * s) * scale, (cb * s + cr * k) * scale);
        }
        v
    }
}

/// The chroma of the most colorful primaries, about: a pixel this colorful takes all
/// of a hue against luma curve.
pub const FULL_CHROMA: f32 = 0.5;

/// R'G'B' as Rec. 709 luma and its two color differences.
pub fn split(c: [f32; 3]) -> (f32, f32, f32) {
    let y = LUMA[0] * c[0] + LUMA[1] * c[1] + LUMA[2] * c[2];
    (y, (c[2] - y) / 1.8556, (c[0] - y) / 1.5748)
}

pub fn join(y: f32, cb: f32, cr: f32) -> [f32; 3] {
    let (r, b) = (y + 1.5748 * cr, y + 1.8556 * cb);
    [r, (y - LUMA[0] * r - LUMA[2] * b) / LUMA[1], b]
}

/// A pixel's hue, as a share of once round (0 to 1, red near 0.29, as a vectorscope
/// lays hues out from its right going counterclockwise), and how colorful it is.
pub fn hue_of(cb: f32, cr: f32) -> (f32, f32) {
    let chroma = (cb * cb + cr * cr).sqrt();
    if chroma < 1e-6 {
        return (0.0, 0.0);
    }
    ((cr.atan2(cb) / std::f32::consts::TAU).rem_euclid(1.0), chroma)
}

/// What a secondary corrects: the pixels whose hue, color and brightness are all inside
/// their ranges, each range's edges ramped over its softness, so the correction fades in.
/// Read from the picture as it comes to the correction (after its input conversion,
/// before any control), so what is picked stays picked as the controls move.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct Qualifier {
    /// The hue at the range's middle (a share of once round, as `hue_of`), how wide the
    /// range is each side of it, and the ramp past that. A width of 0.5 is every hue.
    pub hue: f32,
    pub hue_width: f32,
    pub hue_soft: f32,
    /// How colorful (`hue_of`'s chroma over `FULL_CHROMA`): from, to, and the ramp.
    pub saturation: [f32; 2],
    pub saturation_soft: f32,
    /// Rec. 709 luma: from, to, and the ramp.
    pub luma: [f32; 2],
    pub luma_soft: f32,
    /// Everything but what is picked.
    pub invert: bool,
}

impl Default for Qualifier {
    /// Every pixel.
    fn default() -> Qualifier {
        Qualifier { hue: 0.0, hue_width: 0.5, hue_soft: 0.0, saturation: [0.0, 1.0], saturation_soft: 0.0, luma: [0.0, 1.0], luma_soft: 0.0, invert: false }
    }
}

/// 1 inside a to b, 0 past the ramp each side.
fn window(x: f32, a: f32, b: f32, soft: f32) -> f32 {
    let up = if soft > 0.0 { ((x - (a - soft)) / soft).clamp(0.0, 1.0) } else if x >= a { 1.0 } else { 0.0 };
    let down = if soft > 0.0 { (((b + soft) - x) / soft).clamp(0.0, 1.0) } else if x <= b { 1.0 } else { 0.0 };
    up * down
}

impl Qualifier {
    /// The ranges about a color picked from the picture: its hue 30° either side, and
    /// its color and brightness a fifth either side, each softly.
    pub fn about(c: [f32; 3]) -> Qualifier {
        let (y, cb, cr) = split(c);
        let (hue, chroma) = hue_of(cb, cr);
        let s = chroma / FULL_CHROMA;
        Qualifier {
            hue,
            hue_width: 30.0 / 360.0,
            hue_soft: 15.0 / 360.0,
            saturation: [(s - 0.2).max(0.0), (s + 0.2).min(1.0)],
            saturation_soft: 0.1,
            luma: [(y - 0.2).max(0.0), (y + 0.2).min(1.0)],
            luma_soft: 0.1,
            invert: false,
        }
    }

    /// How much of the secondary the color `c` takes, 0 to 1. Ranges that reach an end
    /// (color to 1, brightness from 0 or to 1) take everything past it: values over
    /// white are not left out of "the bright half".
    pub fn value(&self, c: [f32; 3]) -> f32 {
        let (y, cb, cr) = split(c);
        let (hue, chroma) = hue_of(cb, cr);
        let s = chroma / FULL_CHROMA;
        // A gray has no hue: it is inside a hue range only if that is every hue.
        let h = if self.hue_width >= 0.5 {
            1.0
        } else if chroma < 1e-6 {
            0.0
        } else {
            let away = ((hue - self.hue + 0.5).rem_euclid(1.0) - 0.5).abs();
            window(away, -1.0, self.hue_width, self.hue_soft)
        };
        let open = |r: [f32; 2]| [if r[0] <= 0.0 { -1e9 } else { r[0] }, if r[1] >= 1.0 { 1e9 } else { r[1] }];
        let (sr, lr) = (open(self.saturation), open(self.luma));
        let v = h * window(s, sr[0], sr[1], self.saturation_soft) * window(y, lr[0], lr[1], self.luma_soft);
        if self.invert { 1.0 - v } else { v }
    }

    /// As the layer uniform carries it: hue, its width and ramp, invert (w: 1 or 0);
    /// color from, to, ramp, on (w: 1); brightness from, to, ramp.
    pub fn uniform(&self) -> [[f32; 4]; 3] {
        let open = |r: [f32; 2]| [if r[0] <= 0.0 { -1e9 } else { r[0] }, if r[1] >= 1.0 { 1e9 } else { r[1] }];
        let (s, l) = (open(self.saturation), open(self.luma));
        [
            [self.hue, self.hue_width, self.hue_soft, if self.invert { 1.0 } else { 0.0 }],
            [s[0], s[1], self.saturation_soft, 1.0],
            [l[0], l[1], self.luma_soft, 0.0],
        ]
    }
}

/// A secondary: the basic controls (no look LUT of its own) applied where its
/// qualifier picks the picture, mixed in by the qualifier's value.
#[derive(Clone, Copy, Debug, PartialEq, Default)]
pub struct Secondary {
    pub pick: Qualifier,
    pub grade: Grade,
}

/// The picture's brightness split in three, shadows, midtones and highlights, each
/// with a correction of its own. Where shadows end and where highlights begin are set,
/// each with the stretch over which one fades into the next; a pixel's three shares
/// always add up to one, so the three corrections set alike are one correction.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct Ranges {
    /// The brightness (Rec. 709 luma) where shadows and midtones are half each, and the
    /// stretch the fade takes, centred on it.
    pub shadows: f32,
    pub shadows_soft: f32,
    /// The same between midtones and highlights.
    pub highlights: f32,
    pub highlights_soft: f32,
}

impl Default for Ranges {
    fn default() -> Ranges {
        Ranges { shadows: 0.33, shadows_soft: 0.3, highlights: 0.67, highlights_soft: 0.3 }
    }
}

impl Ranges {
    /// How much of a pixel of brightness y is shadow, midtone and highlight.
    pub fn shares(&self, y: f32) -> [f32; 3] {
        let fade = |at: f32, soft: f32| if soft > 0.0 { ((y - (at - soft / 2.0)) / soft).clamp(0.0, 1.0) } else if y >= at { 1.0 } else { 0.0 };
        let high = fade(self.highlights.max(self.shadows), self.highlights_soft);
        // Where the two fades overlap the highlights have theirs first.
        let shadow = (1.0 - fade(self.shadows, self.shadows_soft)).min(1.0 - high);
        [shadow, (1.0 - shadow - high).max(0.0), high]
    }

    /// As the layer uniform carries it: each fade's start and length.
    pub fn uniform(&self) -> [f32; 4] {
        [self.shadows - self.shadows_soft / 2.0, self.shadows_soft, self.highlights.max(self.shadows) - self.highlights_soft / 2.0, self.highlights_soft]
    }
}

/// The corrections of the three ranges: shadows, midtones, highlights.
#[derive(Clone, Copy, Debug, PartialEq, Default)]
pub struct Tonal {
    pub ranges: Ranges,
    pub grades: [Grade; 3],
}

impl Tonal {
    pub fn is_neutral(&self) -> bool {
        self.grades.iter().all(Grade::is_neutral)
    }
}

/// What the monitor shows in place of the picture while a range or a secondary is
/// soloed: how much of each pixel it takes, white all of it and black none, so what a
/// control is about to change is seen before it is moved.
#[derive(Clone, Copy, Debug, PartialEq, Eq, Default)]
pub enum Solo {
    #[default]
    None,
    Shadows,
    Midtones,
    Highlights,
    Secondary(usize),
    /// The picture as it came to the correction, the correction not applied: what its
    /// ranges and secondaries read (the engine's histogram is taken of it).
    Came,
}

/// How many secondaries one correction carries.
pub const SECONDARIES: usize = 4;

/// What a correction has past its basic controls and curves, as the compositor's layer
/// uniform carries it: its ranges, its secondaries, and what is soloed.
#[derive(Clone, Copy, Debug, PartialEq, Default)]
pub struct Finer {
    pub tonal: Tonal,
    pub secondaries: [Option<Secondary>; SECONDARIES],
    pub solo: Solo,
}

/// Rows of the layer uniform one correction's `Finer` takes.
pub const FINER_ROWS: usize = 2 + 3 * 6 + SECONDARIES * 9;

impl Finer {
    pub fn is_neutral(&self) -> bool {
        self.solo == Solo::None && self.tonal.is_neutral() && self.secondaries.iter().flatten().all(|s| s.grade.is_neutral())
    }

    /// The secondaries there are, in their places' order.
    pub fn picked(&self) -> Vec<Secondary> {
        self.secondaries.iter().flatten().copied().collect()
    }

    /// Row 0: what is soloed (0 none, 1 shadows, 2 midtones, 3 highlights, 4 on a
    /// secondary by its place) and 1 if any of it does anything; row 1 the ranges; then
    /// the three ranges' grades, six rows each (Grade::uniform); then each secondary's
    /// place: its qualifier's three rows (the second's w 1 if there is one) and its grade.
    pub fn uniform(&self) -> [[f32; 4]; FINER_ROWS] {
        let mut u = [[0.0; 4]; FINER_ROWS];
        if self.is_neutral() {
            return u;
        }
        let solo = match self.solo {
            Solo::None => 0,
            Solo::Shadows => 1,
            Solo::Midtones => 2,
            Solo::Highlights => 3,
            Solo::Secondary(n) => 4 + n,
            Solo::Came => 99,
        };
        u[0] = [solo as f32, 1.0, 0.0, 0.0];
        u[1] = self.tonal.ranges.uniform();
        for (i, g) in self.tonal.grades.iter().enumerate() {
            u[2 + i * 6..8 + i * 6].copy_from_slice(&g.uniform(None));
        }
        for (i, s) in self.secondaries.iter().enumerate() {
            if let Some(s) = s {
                let o = 20 + i * 9;
                u[o..o + 3].copy_from_slice(&s.pick.uniform());
                u[o + 3..o + 9].copy_from_slice(&s.grade.uniform(None));
            }
        }
        u
    }

    /// The color `came` (as it came to the correction) whose basic controls and curves
    /// made it `v`, through the ranges and secondaries; or the soloed share, as a gray.
    pub fn apply(&self, v: [f32; 3], came: [f32; 3]) -> [f32; 3] {
        let picked = self.picked();
        if self.solo == Solo::Came {
            return came;
        }
        if let Some(k) = match self.solo {
            Solo::Secondary(n) => Some(self.secondaries.get(n).copied().flatten().map_or(0.0, |s| s.pick.value(came))),
            other => solo(other, &self.tonal, &[], came),
        } {
            return [k; 3];
        }
        let mut v = v;
        if !self.tonal.is_neutral() {
            let shares = self.tonal.ranges.shares(split(came).0);
            let was = v;
            for (g, k) in self.tonal.grades.iter().zip(shares) {
                if k > 0.0 && !g.is_neutral() {
                    let c = g.apply(was);
                    v = std::array::from_fn(|i| v[i] + (c[i] - was[i]) * k);
                }
            }
        }
        for s in picked {
            let k = s.pick.value(came);
            if k > 0.0 {
                let g = s.grade.apply(v);
                v = std::array::from_fn(|i| v[i] + (g[i] - v[i]) * k);
            }
        }
        v
    }
}

/// A layer's two corrections (its item's, then its track's) whole, up to their look
/// LUTs: each one's basic controls, curves, ranges and secondaries. A solo of either
/// shows in place of the picture, with nothing applied after it.
pub fn layer(grades: &[Grade; 2], tables: [Option<&Tables>; 2], finer: &[Finer; 2], came: [f32; 3]) -> [f32; 3] {
    let one = |k: usize, c: [f32; 3]| {
        let mut v = grades[k].apply(c);
        if let Some(t) = tables[k] {
            v = t.apply(v);
        }
        finer[k].apply(v, c)
    };
    let after_item = one(0, came);
    if finer[0].solo != Solo::None {
        return after_item;
    }
    one(1, after_item)
}

/// What a solo shows of the color `came`: the share of it the soloed range or
/// secondary takes.
pub fn solo(which: Solo, tonal: &Tonal, secondaries: &[Secondary], came: [f32; 3]) -> Option<f32> {
    let shares = tonal.ranges.shares(split(came).0);
    match which {
        Solo::None => None,
        Solo::Shadows => Some(shares[0]),
        Solo::Midtones => Some(shares[1]),
        Solo::Highlights => Some(shares[2]),
        Solo::Secondary(n) => secondaries.get(n).map(|s| s.pick.value(came)),
        Solo::Came => None,
    }
}

/// One correction whole, up to its look LUT: the reference for the shader. `came` is
/// the color as it came to the correction, which the secondaries' qualifiers read.
pub fn apply(grade: &Grade, curves: Option<&Tables>, tonal: Option<&Tonal>, secondaries: &[Secondary], came: [f32; 3]) -> [f32; 3] {
    let mut v = grade.apply(came);
    if let Some(t) = curves {
        v = t.apply(v);
    }
    if let Some(t) = tonal.filter(|t| !t.is_neutral()) {
        let shares = t.ranges.shares(split(came).0);
        let was = v;
        for (g, k) in t.grades.iter().zip(shares) {
            if k > 0.0 && !g.is_neutral() {
                let c = g.apply(was);
                v = std::array::from_fn(|i| v[i] + (c[i] - was[i]) * k);
            }
        }
    }
    for s in secondaries {
        let k = s.pick.value(came);
        if k > 0.0 {
            let g = s.grade.apply(v);
            v = std::array::from_fn(|i| v[i] + (g[i] - v[i]) * k);
        }
    }
    v
}

#[cfg(test)]
mod tests {
    use super::*;

    fn close(a: f32, b: f32) -> bool {
        (a - b).abs() < 2e-3
    }

    #[test]
    fn no_points_change_nothing() {
        let t = Curves::default().tables();
        assert!(Curves::default().is_neutral() && !t.value && !t.hue);
        for c in [[0.1, 0.5, 0.9], [-0.05, 1.2, 0.3]] {
            assert_eq!(t.apply(c), c);
        }
    }

    #[test]
    fn a_value_curve_goes_through_its_points_and_never_turns_back() {
        let c = Curve::new(&[[0.75, 0.9], [0.25, 0.15], [0.25, 0.2]]);
        assert_eq!(c.points, vec![[0.25, 0.2], [0.75, 0.9]], "sorted, the later of two at one x kept");
        let t = Curves { master: c, ..Default::default() }.tables();
        assert!(close(t.read(0, 0.25), 0.2) && close(t.read(0, 0.75), 0.9) && close(t.read(0, 0.0), 0.0) && close(t.read(0, 1.0), 1.0));
        assert!(t.rows[0].windows(2).all(|w| w[1] >= w[0] - 1e-6), "rising all the way");
        // Master goes to every channel; past white it runs on straight.
        let v = t.apply([0.25, 0.75, 1.5]);
        assert!(close(v[0], 0.2) && close(v[1], 0.9) && close(v[2], 1.5), "{v:?}");
        // A channel's own curve after it.
        let t = Curves { red: Curve::new(&[[0.5, 0.25]]), ..Default::default() }.tables();
        let v = t.apply([0.5, 0.5, 0.5]);
        assert!(close(v[0], 0.25) && v[1] == 0.5 && v[2] == 0.5);
    }

    #[test]
    fn hue_curves_take_a_hue_and_leave_the_rest() {
        let red = [0.8, 0.2, 0.2];
        let blue = [0.2, 0.2, 0.8];
        let (_, cb, cr) = split(red);
        let (hue, _) = hue_of(cb, cr);
        // Red's color taken away, a narrow curve about its hue.
        let narrow = |y: f32| Curve::new(&[[(hue - 0.08).rem_euclid(1.0), 0.5], [hue, y], [(hue + 0.08).rem_euclid(1.0), 0.5]]);
        let t = Curves { hue_saturation: narrow(0.0), ..Default::default() }.tables();
        let v = t.apply(red);
        assert!(close(v[0], v[1]) && close(v[1], v[2]), "red goes gray: {v:?}");
        let b = t.apply(blue);
        assert!(close(b[0], blue[0]) && close(b[2], blue[2]), "blue as it was: {b:?}");
        assert_eq!(t.apply([0.5; 3]), [0.5; 3], "a gray has no hue");
        // Its hue turned: as colorful, as bright, another hue.
        let t = Curves { hue_hue: narrow(1.0), ..Default::default() }.tables();
        let v = t.apply(red);
        let (y0, ..) = split(red);
        let (y1, cb1, cr1) = split(v);
        let (h1, c1) = hue_of(cb1, cr1);
        assert!(close(y0, y1) && close(c1, hue_of(cb, cr).1) && close((h1 - hue).rem_euclid(1.0), 0.25), "a quarter turn: {h1} from {hue}");
        // Darker where red.
        let t = Curves { hue_luma: narrow(0.25), ..Default::default() }.tables();
        assert!(split(t.apply(red)).0 < y0 - 0.05 && t.apply([0.5; 3]) == [0.5; 3]);
        // Color by brightness: the shadows gray, the rest as it was.
        let t = Curves { luma_saturation: Curve::new(&[[0.0, 0.0], [0.2, 0.5]]), ..Default::default() }.tables();
        let dark = t.apply([0.1, 0.02, 0.02]);
        assert!((dark[0] - dark[1]).abs() < 0.05 && close(t.apply(red)[0], red[0]), "{dark:?}");
    }

    #[test]
    fn a_qualifier_picks_a_color_softly() {
        let skin = [0.8, 0.55, 0.45];
        let q = Qualifier::about(skin);
        assert!(close(q.value(skin), 1.0));
        assert_eq!(q.value([0.2, 0.3, 0.8]), 0.0, "another hue");
        assert_eq!(q.value([0.5; 3]), 0.0, "a gray");
        assert_eq!(q.value([0.3, 0.1, 0.05]), 0.0, "its hue, far darker");
        let near = q.value([0.8, 0.62, 0.42]);
        assert!(near > 0.0 && near <= 1.0, "a hue beside it fades in: {near}");
        assert!(close(Qualifier { invert: true, ..q }.value(skin), 0.0));
        let all = Qualifier::default();
        assert!(all.value(skin) == 1.0 && all.value([0.5; 3]) == 1.0 && all.value([1.4, 1.3, 1.2]) == 1.0, "the default is every pixel, over white too");
        // The bright half takes what is over white.
        let bright = Qualifier { luma: [0.5, 1.0], ..all };
        assert!(bright.value([1.3; 3]) == 1.0 && bright.value([0.2; 3]) == 0.0);
    }

    #[test]
    fn a_secondary_corrects_only_what_it_picks() {
        let skin = [0.8, 0.55, 0.45];
        let sky = [0.3, 0.5, 0.9];
        let s = Secondary { pick: Qualifier::about(sky), grade: Grade { saturation: 0.0, ..Grade::default() } };
        let primary = Grade { gain: [1.1; 3], ..Grade::default() };
        let out = apply(&primary, None, None, &[s], sky);
        assert!(close(out[0], out[1]) && close(out[1], out[2]), "the sky gray: {out:?}");
        assert_eq!(apply(&primary, None, None, &[s], skin), primary.apply(skin), "skin has the primary alone");
        // Picked from the picture as it came: a primary that changes the sky's color
        // does not lose the pick.
        let cooler = Grade { temperature: -1.0, ..Grade::default() };
        let out = apply(&cooler, None, None, &[s], sky);
        assert!(close(out[0], out[1]) && close(out[1], out[2]));
    }

    #[test]
    fn three_ranges_share_every_pixel_and_a_solo_shows_the_share() {
        let r = Ranges::default();
        for y in [-0.1, 0.0, 0.2, 0.33, 0.5, 0.67, 0.9, 1.3] {
            let s = r.shares(y);
            assert!(close(s[0] + s[1] + s[2], 1.0) && s.iter().all(|k| (0.0..=1.0).contains(k)), "{y}: {s:?}");
        }
        assert_eq!(r.shares(0.0), [1.0, 0.0, 0.0]);
        assert_eq!(r.shares(0.5), [0.0, 1.0, 0.0]);
        assert_eq!(r.shares(1.2), [0.0, 0.0, 1.0], "over white is highlight");
        assert!(close(r.shares(0.33)[0], 0.5) && close(r.shares(0.33)[1], 0.5), "half each where they meet");
        // The shadows warmed: black moves, white does not, the three set alike are one.
        let warm = Grade { offset: [0.05, 0.0, -0.05], ..Grade::default() };
        let t = Tonal { ranges: r, grades: [warm, Grade::default(), Grade::default()] };
        let d = Grade::default();
        assert_eq!(apply(&d, None, Some(&t), &[], [0.9; 3]), [0.9; 3]);
        assert_eq!(apply(&d, None, Some(&t), &[], [0.05; 3]), warm.apply([0.05; 3]));
        let all = Tonal { ranges: r, grades: [warm; 3] };
        let v = apply(&d, None, Some(&all), &[], [0.4; 3]);
        assert!(close(v[0], 0.45) && close(v[2], 0.35), "{v:?}");
        assert_eq!(solo(Solo::Shadows, &t, &[], [0.05; 3]), Some(1.0));
        assert_eq!(solo(Solo::Highlights, &t, &[], [0.05; 3]), Some(0.0));
        assert_eq!(solo(Solo::None, &t, &[], [0.05; 3]), None);
    }
}
