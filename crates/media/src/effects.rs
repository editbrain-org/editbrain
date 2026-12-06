//! An item's effects and its mask: what is done to its picture after its correction and
//! before its Transform (effects, in list order), and how much of the moved picture is
//! kept (the mask). The contract between playback, which reads them off the item, and the
//! compositor, whose passes do on the GPU what this file does on the CPU (the reference
//! its checks compare against).
//!
//! Sizes are in the sequence's pixels as the picture is placed, before its Transform
//! scales it (a blur scales with the picture), whatever the size of the frames decoded
//! (a proxy's are smaller): `texels_per_px` converts. Images here are R'G'B'A with the
//! color premultiplied by alpha, so a blur doesn't bleed the color of what is
//! transparent. Each setting is one number now, kept so it can become a curve over time
//! when keyframes come.

/// The most effects an item has.
pub const MAX_EFFECTS: usize = 8;

/// The kinds of effect.
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq, Hash)]
pub enum EffectKind {
    /// A Gaussian blur: `radius` (its standard deviation), both ways, across or down.
    #[default]
    Blur,
    /// An unsharp mask: the picture plus `amount` of its difference from a blur of `radius`.
    Sharpen,
    /// The edges darkened (or lightened): `amount` -1 to 1, from `size` of the way out over
    /// `feather`, round as `roundness` (0 the frame's shape, 1 a circle).
    Vignette,
    /// Square cells of `size` pixels, each one color.
    Mosaic,
    /// Spill taken out of a keyed picture: the screen's `channel` (0 red, 1 green, 2 blue)
    /// held down to the average of the other two (`method` 0) or the larger of them (1),
    /// by `amount`.
    Despill,
}

impl EffectKind {
    pub const ALL: [EffectKind; 5] = [EffectKind::Blur, EffectKind::Sharpen, EffectKind::Vignette, EffectKind::Mosaic, EffectKind::Despill];

    pub fn name(self) -> &'static str {
        match self {
            EffectKind::Blur => "blur",
            EffectKind::Sharpen => "sharpen",
            EffectKind::Vignette => "vignette",
            EffectKind::Mosaic => "mosaic",
            EffectKind::Despill => "despill",
        }
    }

    pub fn parse(s: &str) -> Option<EffectKind> {
        EffectKind::ALL.into_iter().find(|k| k.name().eq_ignore_ascii_case(s))
    }

    /// Its settings: (name, default, lowest, highest), in the order of `Effect::p`.
    pub fn settings(self) -> &'static [(&'static str, f32, f32, f32)] {
        match self {
            EffectKind::Blur => &[("radius", 10.0, 0.0, 250.0), ("direction", 0.0, 0.0, 2.0)],
            EffectKind::Sharpen => &[("amount", 1.0, 0.0, 5.0), ("radius", 1.5, 0.1, 50.0)],
            EffectKind::Vignette => &[("amount", -0.5, -1.0, 1.0), ("size", 0.5, 0.0, 1.0), ("feather", 0.5, 0.0, 1.0), ("roundness", 0.0, 0.0, 1.0)],
            EffectKind::Mosaic => &[("size", 24.0, 2.0, 500.0)],
            EffectKind::Despill => &[("channel", 1.0, 0.0, 2.0), ("amount", 1.0, 0.0, 1.0), ("method", 0.0, 0.0, 1.0)],
        }
    }
}

/// A blur's direction (its `direction` setting).
pub const DIRECTIONS: [&str; 3] = ["both", "horizontal", "vertical"];

/// One effect: its kind, whether it is on, and its settings in `EffectKind::settings` order.
#[derive(Clone, Copy, Debug, Default, PartialEq)]
pub struct Effect {
    pub kind: EffectKind,
    pub on: bool,
    pub p: [f32; 4],
}

impl Effect {
    /// One of `kind` with its default settings, on.
    pub fn new(kind: EffectKind) -> Effect {
        let mut p = [0.0; 4];
        for (i, s) in kind.settings().iter().enumerate() {
            p[i] = s.1;
        }
        Effect { kind, on: true, p }
    }

    /// Whether it changes the picture at all.
    pub fn acts(&self) -> bool {
        self.on
            && match self.kind {
                EffectKind::Blur => self.p[0] > 0.0,
                EffectKind::Sharpen => self.p[0] > 0.0,
                EffectKind::Vignette => self.p[0] != 0.0,
                EffectKind::Mosaic => self.p[0] > 1.0,
                EffectKind::Despill => self.p[1] > 0.0,
            }
    }
}

/// An item's effects, in order (at most `MAX_EFFECTS`).
#[derive(Clone, Copy, Debug, Default, PartialEq)]
pub struct Effects {
    pub n: u8,
    pub list: [Effect; MAX_EFFECTS],
}

impl Effects {
    pub fn from_slice(list: &[Effect]) -> Effects {
        let mut e = Effects::default();
        for (i, x) in list.iter().take(MAX_EFFECTS).enumerate() {
            e.list[i] = *x;
        }
        e.n = list.len().min(MAX_EFFECTS) as u8;
        e
    }

    pub fn as_slice(&self) -> &[Effect] {
        &self.list[..self.n as usize]
    }

    /// Whether any of them changes the picture.
    pub fn acts(&self) -> bool {
        self.as_slice().iter().any(Effect::acts)
    }
}

/// A mask's shape.
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub enum MaskShape {
    #[default]
    None,
    Rectangle,
    Ellipse,
}

impl MaskShape {
    pub const ALL: [MaskShape; 3] = [MaskShape::None, MaskShape::Rectangle, MaskShape::Ellipse];

    pub fn name(self) -> &'static str {
        match self {
            MaskShape::None => "none",
            MaskShape::Rectangle => "rectangle",
            MaskShape::Ellipse => "ellipse",
        }
    }

    pub fn parse(s: &str) -> Option<MaskShape> {
        MaskShape::ALL.into_iter().find(|m| m.name().eq_ignore_ascii_case(s))
    }

    pub fn code(self) -> u32 {
        self as u32
    }
}

/// How a track matte is read: what of the matte track's picture keeps the item's.
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub enum MatteMode {
    /// Its alpha: where the matte track has a picture.
    #[default]
    Alpha,
    /// Where it hasn't.
    AlphaInverted,
    /// Its brightness (Rec. 709 luma), transparent counting as black.
    Luma,
    /// Its darkness.
    LumaInverted,
}

impl MatteMode {
    pub const ALL: [MatteMode; 4] = [MatteMode::Alpha, MatteMode::AlphaInverted, MatteMode::Luma, MatteMode::LumaInverted];

    pub fn name(self) -> &'static str {
        match self {
            MatteMode::Alpha => "alpha",
            MatteMode::AlphaInverted => "alpha_inverted",
            MatteMode::Luma => "luma",
            MatteMode::LumaInverted => "luma_inverted",
        }
    }

    pub fn parse(s: &str) -> Option<MatteMode> {
        MatteMode::ALL.into_iter().find(|m| m.name().eq_ignore_ascii_case(s))
    }

    /// The shader's code: 1 to 4 (0 is no matte).
    pub fn code(self) -> u32 {
        self as u32 + 1
    }

    /// How much a pixel of the matte track (color premultiplied by alpha, over
    /// transparent) keeps.
    pub fn of(self, px: [f32; 4]) -> f32 {
        let luma = || (px[0] * 0.2126 + px[1] * 0.7152 + px[2] * 0.0722).clamp(0.0, 1.0);
        match self {
            MatteMode::Alpha => px[3].clamp(0.0, 1.0),
            MatteMode::AlphaInverted => 1.0 - px[3].clamp(0.0, 1.0),
            MatteMode::Luma => luma(),
            MatteMode::LumaInverted => 1.0 - luma(),
        }
    }
}

/// Track mattes a sequence's picture can have at once.
pub const MAX_MATTES: usize = 4;

/// What of an item's picture is kept: a rectangle or ellipse on the picture, its edge
/// feathered, or all but it if inverted. It moves with the picture (after its Transform).
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct Mask {
    pub shape: MaskShape,
    /// Its center, as shares of the picture's width and height (0.5, 0.5 the middle).
    pub centre: [f32; 2],
    /// Its width and height, as shares of the picture's.
    pub size: [f32; 2],
    /// How wide its edge fades, in sequence pixels.
    pub feather: f32,
    pub invert: bool,
}

impl Default for Mask {
    fn default() -> Mask {
        Mask { shape: MaskShape::None, centre: [0.5, 0.5], size: [0.5, 0.5], feather: 20.0, invert: false }
    }
}

impl Mask {
    pub fn is_none(&self) -> bool {
        self.shape == MaskShape::None
    }

    /// How much of the picture it keeps at a point `p` pixels from the placed picture's
    /// top left, the picture `size` pixels.
    pub fn cover(&self, p: [f32; 2], size: [f32; 2]) -> f32 {
        if self.is_none() {
            return 1.0;
        }
        let c = [self.centre[0] * size[0], self.centre[1] * size[1]];
        let h = [(self.size[0] * size[0] / 2.0).max(1e-3), (self.size[1] * size[1] / 2.0).max(1e-3)];
        let d = [p[0] - c[0], p[1] - c[1]];
        let dist = match self.shape {
            MaskShape::Rectangle => {
                let q = [d[0].abs() - h[0], d[1].abs() - h[1]];
                (q[0].max(0.0).powi(2) + q[1].max(0.0).powi(2)).sqrt() + q[0].max(q[1]).min(0.0)
            }
            // The distance along the ray from the center, scaled to pixels: exact on the
            // axes, near enough round it for a feathered edge.
            _ => {
                let k = ((d[0] / h[0]).powi(2) + (d[1] / h[1]).powi(2)).sqrt();
                if k <= 0.0 { -h[0].min(h[1]) } else { (k - 1.0) * (d[0].powi(2) + d[1].powi(2)).sqrt() / k }
            }
        };
        let m = (0.5 - dist / self.feather.max(1.0)).clamp(0.0, 1.0);
        if self.invert { 1.0 - m } else { m }
    }
}

/// A picture: R'G'B'A, color premultiplied, row by row.
#[derive(Clone, Debug, PartialEq)]
pub struct Image {
    pub w: usize,
    pub h: usize,
    pub px: Vec<[f32; 4]>,
}

impl Image {
    pub fn at(&self, x: i64, y: i64) -> [f32; 4] {
        let x = x.clamp(0, self.w as i64 - 1) as usize;
        let y = y.clamp(0, self.h as i64 - 1) as usize;
        self.px[y * self.w + x]
    }

    /// Bilinear at index-space point (x, y), texel centers at integers, edges clamped.
    pub fn sample(&self, x: f32, y: f32) -> [f32; 4] {
        let (x0, y0) = (x.floor(), y.floor());
        let (fx, fy) = (x - x0, y - y0);
        let (i, j) = (x0 as i64, y0 as i64);
        let (a, b, c, d) = (self.at(i, j), self.at(i + 1, j), self.at(i, j + 1), self.at(i + 1, j + 1));
        [0, 1, 2, 3].map(|k| (a[k] * (1.0 - fx) + b[k] * fx) * (1.0 - fy) + (c[k] * (1.0 - fx) + d[k] * fx) * fy)
    }
}

/// Pixel `c` (premultiplied: the sums are the same on it) with its spill taken out.
pub fn despilled(c: [f32; 4], e: &Effect) -> [f32; 4] {
    let ch = (e.p[0].round() as usize).min(2);
    let (o1, o2) = ((ch + 1) % 3, (ch + 2) % 3);
    let limit = if e.p[2] >= 0.5 { c[o1].max(c[o2]) } else { (c[o1] + c[o2]) / 2.0 };
    let mut out = c;
    out[ch] = c[ch] - e.p[1].clamp(0.0, 1.0) * (c[ch] - limit).max(0.0);
    out
}

/// A Gaussian's taps from -r to r, r = ceil(3 sigma), summing to 1.
pub fn gaussian(sigma: f32) -> Vec<f32> {
    let r = (3.0 * sigma).ceil().max(1.0) as i32;
    let w: Vec<f32> = (-r..=r).map(|i| (-(i * i) as f32 / (2.0 * sigma * sigma)).exp()).collect();
    let s: f32 = w.iter().sum();
    w.into_iter().map(|v| v / s).collect()
}

/// Blurred by a Gaussian of `sx` texels across and `sy` down (under 0.3: not that way),
/// its edges repeated.
pub fn blur(img: &Image, sx: f32, sy: f32) -> Image {
    let pass = |img: &Image, sigma: f32, across: bool| -> Image {
        if sigma < 0.3 {
            return img.clone();
        }
        let w = gaussian(sigma);
        let r = (w.len() / 2) as i64;
        let mut out = img.clone();
        for y in 0..img.h {
            for x in 0..img.w {
                let mut acc = [0.0f32; 4];
                for (k, wk) in w.iter().enumerate() {
                    let o = k as i64 - r;
                    let s = if across { img.at(x as i64 + o, y as i64) } else { img.at(x as i64, y as i64 + o) };
                    for c in 0..4 {
                        acc[c] += s[c] * wk;
                    }
                }
                out.px[y * img.w + x] = acc;
            }
        }
        out
    };
    pass(&pass(img, sx, true), sy, false)
}

/// The vignette's factor at a pixel center: how far towards its edge color (0 to 1).
pub fn vignette_at(e: &Effect, x: f32, y: f32, w: f32, h: f32) -> f32 {
    let [_, size, feather, round] = e.p;
    let a = w / h;
    let sx = 1.0 + (a - 1.0) * round;
    let u = [((x + 0.5) / w * 2.0 - 1.0) * sx, (y + 0.5) / h * 2.0 - 1.0];
    let d = (u[0] * u[0] + u[1] * u[1]).sqrt() / (sx * sx + 1.0).sqrt();
    let t = ((d - size) / feather.max(1e-3)).clamp(0.0, 1.0);
    t * t * (3.0 - 2.0 * t)
}

/// Premultiplied color `c` (alpha `c[3]`) darkened by a negative `amount`, lightened by
/// a positive one, `t` of the way.
pub fn vignetted(c: [f32; 4], amount: f32, t: f32) -> [f32; 4] {
    let a = c[3];
    if a <= 0.0 {
        return c;
    }
    let k = amount * t;
    let f = |v: f32| {
        let s = v / a;
        let s = if k < 0.0 { s * (1.0 + k) } else { s + (1.0 - s) * k };
        s * a
    };
    [f(c[0]), f(c[1]), f(c[2]), a]
}

/// A mosaic's cells: each the color at its center of the picture blurred by a third of
/// a cell, cells of `cell` texels from the top left.
pub fn mosaic(img: &Image, cell: f32) -> Image {
    let soft = blur(img, cell / 3.0, cell / 3.0);
    let mut out = img.clone();
    for y in 0..img.h {
        for x in 0..img.w {
            let cx = ((x as f32 + 0.5) / cell).floor() * cell + cell / 2.0 - 0.5;
            let cy = ((y as f32 + 0.5) / cell).floor() * cell + cell / 2.0 - 0.5;
            out.px[y * img.w + x] = soft.sample(cx, cy);
        }
    }
    out
}

/// The effects done to `img`, in order; sizes in sequence pixels, `texels_per_px` of the
/// image to one.
pub fn apply(effects: &Effects, img: &Image, texels_per_px: f32) -> Image {
    let mut img = img.clone();
    for e in effects.as_slice().iter().filter(|e| e.acts()) {
        let k = texels_per_px;
        img = match e.kind {
            EffectKind::Blur => {
                let s = e.p[0] * k;
                match e.p[1] as u32 {
                    1 => blur(&img, s, 0.0),
                    2 => blur(&img, 0.0, s),
                    _ => blur(&img, s, s),
                }
            }
            EffectKind::Sharpen => {
                let soft = blur(&img, e.p[1] * k, e.p[1] * k);
                let mut out = img.clone();
                for (o, (a, b)) in out.px.iter_mut().zip(img.px.iter().zip(&soft.px)) {
                    for c in 0..4 {
                        o[c] = a[c] + e.p[0] * (a[c] - b[c]);
                    }
                }
                out
            }
            EffectKind::Vignette => {
                let mut out = img.clone();
                for y in 0..img.h {
                    for x in 0..img.w {
                        let t = vignette_at(e, x as f32, y as f32, img.w as f32, img.h as f32);
                        out.px[y * img.w + x] = vignetted(img.px[y * img.w + x], e.p[0], t);
                    }
                }
                out
            }
            EffectKind::Mosaic => mosaic(&img, e.p[0] * k),
            EffectKind::Despill => {
                let mut out = img.clone();
                for o in out.px.iter_mut() {
                    *o = despilled(*o, e);
                }
                out
            }
        };
    }
    img
}

#[cfg(test)]
mod tests {
    use super::*;

    fn ramp(w: usize, h: usize) -> Image {
        Image { w, h, px: (0..w * h).map(|i| [(i % w) as f32 / w as f32, (i / w) as f32 / h as f32, 0.5, 1.0]).collect() }
    }

    #[test]
    fn a_blur_keeps_a_ramp_and_softens_an_edge() {
        let g = gaussian(2.0);
        assert!((g.iter().sum::<f32>() - 1.0).abs() < 1e-6 && g.len() == 13);
        // A linear ramp blurred is the same ramp away from the edges.
        let img = ramp(40, 20);
        let b = blur(&img, 3.0, 3.0);
        let (x, y) = (20, 10);
        for c in 0..3 {
            assert!((b.px[y * 40 + x][c] - img.px[y * 40 + x][c]).abs() < 1e-4);
        }
        // A step: half way at the edge.
        let step = Image { w: 20, h: 1, px: (0..20).map(|i| if i < 10 { [0.0, 0.0, 0.0, 1.0] } else { [1.0, 1.0, 1.0, 1.0] }).collect() };
        let s = blur(&step, 2.0, 0.0);
        assert!((s.px[9][0] + s.px[10][0] - 1.0).abs() < 1e-4 && s.px[9][0] > 0.2 && s.px[9][0] < 0.5);
    }

    #[test]
    fn effects_in_order() {
        let img = ramp(32, 16);
        let none = Effects::default();
        assert_eq!(apply(&none, &img, 1.0), img);
        let mut e = Effect::new(EffectKind::Vignette);
        e.p = [-1.0, 0.0, 1.0, 1.0];
        let v = apply(&Effects::from_slice(&[e]), &img, 1.0);
        // Darker at a corner than in the middle, relative to before.
        let k = |im: &Image, i: usize| im.px[i][2];
        assert!(k(&v, 0) < 0.1 && (k(&v, 8 * 32 + 16) - 0.5).abs() < 0.05, "{} {}", k(&v, 0), k(&v, 8 * 32 + 16));
        let m = apply(&Effects::from_slice(&[Effect { p: [8.0, 0.0, 0.0, 0.0], ..Effect::new(EffectKind::Mosaic) }]), &img, 1.0);
        assert_eq!(m.px[0], m.px[7 * 32 + 7]);
        assert_ne!(m.px[0], m.px[8]);
        let off = Effects::from_slice(&[Effect { on: false, ..Effect::new(EffectKind::Blur) }]);
        assert!(!off.acts());
        let sh = apply(&Effects::from_slice(&[Effect::new(EffectKind::Sharpen)]), &img, 1.0);
        assert!((sh.px[8 * 32 + 16][0] - img.px[8 * 32 + 16][0]).abs() < 1e-4, "a ramp has nothing to sharpen");
    }

    #[test]
    fn masks_keep_their_shape() {
        let size = [200.0, 100.0];
        let m = Mask { shape: MaskShape::Rectangle, feather: 1.0, ..Mask::default() };
        assert_eq!(m.cover([100.0, 50.0], size), 1.0);
        assert_eq!(m.cover([10.0, 50.0], size), 0.0);
        assert_eq!(Mask { invert: true, ..m }.cover([10.0, 50.0], size), 1.0);
        let e = Mask { shape: MaskShape::Ellipse, size: [1.0, 1.0], feather: 1.0, ..Mask::default() };
        assert_eq!(e.cover([199.0, 50.0], size), 1.0);
        assert_eq!(e.cover([5.0, 5.0], size), 0.0, "a corner is outside the ellipse");
        let soft = Mask { feather: 40.0, ..m };
        let edge = soft.cover([50.0, 50.0], size);
        assert!((edge - 0.5).abs() < 1e-4, "{edge}");
        assert_eq!(Mask::default().cover([0.0, 0.0], size), 1.0);
    }
}
