//! Placement on the canvas and the per-layer conversion parameters.

use bytemuck::{Pod, Zeroable};
use media::composite::{Compositing, Frame, Light, Transform};
use media::matte::{MAX_SOURCES, MatteStack, SourceKind};
use media::correct::Grade;
use media::frame::{FrameDescriptor, PixelFormat};

/// How a layer of one size sits on a canvas of another. Pixels are square.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Placement {
    /// No scaling, its top left at this canvas pixel: a picture the engine drew for
    /// its place on this canvas (a title).
    At(i32, i32),
    /// Scale to fit inside the canvas, centered; the rest of the canvas shows through.
    Fit,
    /// Scale to cover the canvas, centered; the overflow is cropped.
    Fill,
    /// No scaling, centered.
    OneToOne,
}

impl Placement {
    /// Where a `src`-sized layer lands on a `dst`-sized target: x, y, width, height.
    /// 1:1 rectangles are snapped to whole pixels so sampling stays on texel centers.
    pub fn rect(self, src: (u32, u32), dst: (u32, u32)) -> [f32; 4] {
        let (sw, sh) = (src.0 as f64, src.1 as f64);
        let (dw, dh) = (dst.0 as f64, dst.1 as f64);
        if let Placement::At(x, y) = self {
            return [x as f32, y as f32, sw as f32, sh as f32];
        }
        let scale = match self {
            Placement::At(..) => 1.0,
            Placement::Fit => (dw / sw).min(dh / sh),
            Placement::Fill => (dw / sw).max(dh / sh),
            Placement::OneToOne => 1.0,
        };
        let (w, h) = (sw * scale, sh * scale);
        let (mut x, mut y) = ((dw - w) / 2.0, (dh - h) / 2.0);
        if self == Placement::OneToOne {
            x = x.floor();
            y = y.floor();
        }
        [x as f32, y as f32, w as f32, h as f32]
    }

    pub fn name(self) -> &'static str {
        match self {
            Placement::Fit => "fit",
            Placement::Fill => "fill",
            Placement::OneToOne | Placement::At(..) => "1:1",
        }
    }

    pub fn parse(s: &str) -> Option<Placement> {
        match s {
            "fit" => Some(Placement::Fit),
            "fill" => Some(Placement::Fill),
            "1:1" | "one_to_one" | "none" => Some(Placement::OneToOne),
            _ => None,
        }
    }
}

/// The layer uniform, laid out as `struct Layer` in layer.wgsl.
#[repr(C)]
#[derive(Clone, Copy, Debug, Pod, Zeroable)]
pub struct LayerParams {
    pub dst: [f32; 4],
    pub src: [f32; 4],
    pub norm: [f32; 4],
    pub m0: [f32; 4],
    pub m1: [f32; 4],
    pub m2: [f32; 4],
    pub canvas: [f32; 4],
    pub look: [f32; 4],
    pub fade: [f32; 4],
    /// The item's correction, then the track's (media::correct::Grade::uniform), then the
    /// item's outside its window (`iso`).
    pub grade: [[f32; 4]; 18],
    /// The rectangle drawn: the placed picture as its Transform moves it.
    pub bbox: [f32; 4],
    /// The Transform's inverse (media::composite::Mapping): m, then t and c.
    pub xm: [f32; 4],
    pub xt: [f32; 4],
    /// The cropped picture, x0, y0, x1, y1 in canvas pixels before it is moved.
    pub crop: [f32; 4],
    /// Opacity, blend mode code, alpha mode code, flags (1 transformed, 2 linear light).
    pub comp: [f32; 4],
    /// The Transform's smallest scale.
    pub comp2: [f32; 4],
    /// The frame (media::composite::Frame), as layer.wgsl lays it out.
    pub fshape: [f32; 4],
    pub fturn: [f32; 4],
    pub fborder: [f32; 4],
    pub fband: [f32; 4],
    pub fshadow: [f32; 4],
    pub fsoft: [f32; 4],
    /// The matte stack (media::matte::MatteStack), as layer.wgsl lays it out: first its
    /// count, how it is shown (SHOW_*), whether it has a track source and that source's
    /// mode code; then three a source: kind, combine, invert, opacity; a rectangle's or
    /// ellipse's center and half size in canvas pixels (a drawn shape's: its layer in the
    /// shape texture); inner and outer feather, rotation in radians, corner radius.
    pub stack: [[f32; 4]; 1 + 3 * MAX_SOURCES],
    /// Its drawn shapes' texture (shapes.rs): its top left in canvas pixels, and 1 if it
    /// has one.
    pub shapes: [f32; 4],
    /// Its item's correction kept to a window: that matte source, packed as a stack's
    /// (kind 0: no window).
    pub iso: [[f32; 4]; 3],
    /// The effects' texture's size, and its texels to a placed canvas pixel across and down.
    pub fx: [f32; 4],
    /// Its track matte: how it is read (media::effects::MatteMode::code, 0 none).
    pub matte: [f32; 4],
    /// A corner pin (comp[3] & CORNERS): canvas pixel to placed pixel, a homography's rows.
    pub hom0: [f32; 4],
    pub hom1: [f32; 4],
    pub hom2: [f32; 4],
    /// The ranges, secondaries and solo of its item's correction, then its track's
    /// (media::curves::Finer::uniform).
    pub fine: [[f32; 4]; 2 * media::curves::FINER_ROWS],
}

/// How a layer is shown (`with_show`): as it lands, as its matte, or its matte over it.
pub const SHOW_PICTURE: u32 = 0;
pub const SHOW_MATTE: u32 = 1;
pub const SHOW_OVERLAY: u32 = 2;

/// Set in `fturn[3]`'s flags for a title's frame (`with_letters`).
pub const LETTERS: u32 = 8;

/// Set in `comp[3]` for a layer with a Transform.
pub const TRANSFORMED: u32 = 1;
/// Set in `comp[3]` to blend in linear light.
pub const LINEAR: u32 = 2;
/// Set in `comp[3]` with LINEAR: the light is ACEScct's, not a display's.
pub const ACES_LIGHT: u32 = 4;
/// Set in `comp[3]` (with TRANSFORMED) for a corner pin: `hom` maps canvas to placed.
pub const CORNERS: u32 = 16;

/// Luma and chroma weights (Kr, Kb) for an H.273 matrix code.
fn weights(matrix: u8) -> (f64, f64) {
    match matrix {
        5 | 6 => (0.299, 0.114),       // BT.601
        9 | 10 => (0.2627, 0.0593),    // BT.2020
        _ => (0.2126, 0.0722),         // BT.709, and unspecified
    }
}

/// Y'CbCr to R'G'B' rows for weights (Kr, Kb).
pub fn ycbcr_matrix(kr: f64, kb: f64) -> [[f64; 3]; 3] {
    let kg = 1.0 - kr - kb;
    [
        [1.0, 0.0, 2.0 * (1.0 - kr)],
        [1.0, -2.0 * kb * (1.0 - kb) / kg, -2.0 * kr * (1.0 - kr) / kg],
        [1.0, 2.0 * (1.0 - kb), 0.0],
    ]
}

/// Code value to normalized: (luma offset, luma scale, chroma offset, chroma scale).
pub fn normalization(bits: u32, full_range: bool) -> (f64, f64, f64, f64) {
    let k = (1u64 << (bits - 8)) as f64;
    let max = ((1u64 << bits) - 1) as f64;
    if full_range {
        (0.0, max, (1u64 << (bits - 1)) as f64, max)
    } else {
        (16.0 * k, 219.0 * k, 128.0 * k, 224.0 * k)
    }
}

/// The kind of planes a layer reads, as `m0.w` tells the shader: 0 Y'CbCr, 1 G'B'R',
/// 2 packed 8-bit R'G'B'A with straight alpha, 3 packed 32-bit float R'G'B'A, premultiplied.
fn kind(f: PixelFormat) -> f32 {
    match f {
        PixelFormat::Gbrp10 | PixelFormat::Gbrp12 | PixelFormat::Gbrap10 => 1.0,
        PixelFormat::Rgba8 => 2.0,
        PixelFormat::RgbaF32 => 3.0,
        _ => 0.0,
    }
}

pub fn is_gbr(f: PixelFormat) -> bool {
    matches!(f, PixelFormat::Gbrp10 | PixelFormat::Gbrp12 | PixelFormat::Gbrap10)
}

impl LayerParams {
    /// For frames shaped `desc` on a layer placed as a picture of `size` (the original's,
    /// which a proxy's frames are scaled up to fill).
    pub fn new(desc: FrameDescriptor, size: (u32, u32), placement: Placement, canvas: (u32, u32)) -> LayerParams {
        let dst = placement.rect(size, canvas);
        let planes = desc.format.planes();
        let (dx, dy) = planes.get(1).copied().unwrap_or((1, 1));
        let bits = desc.format.bit_depth() as u32;
        let gbr = is_gbr(desc.format);
        // G'B'R' (and what the engine draws) is full range unless the file says otherwise; Y'CbCr is limited unless it says full.
        let (yo, ys, co, cs) = normalization(bits, desc.color.full_range || gbr || desc.format == PixelFormat::Rgba8);
        let m = ycbcr_matrix(weights(desc.color.matrix).0, weights(desc.color.matrix).1);
        let row = |r: [f64; 3], w: f32| [r[0] as f32, r[1] as f32, r[2] as f32, w];
        LayerParams {
            dst,
            src: [desc.width as f32, desc.height as f32, dx as f32, dy as f32],
            norm: [yo as f32, ys as f32, co as f32, cs as f32],
            m0: row(m[0], kind(desc.format)),
            m1: row(m[1], 0.0),
            m2: row(m[2], 0.0),
            canvas: [canvas.0 as f32, canvas.1 as f32, 0.0, 0.0],
            look: [1.0, 0.0, 0.0, 0.0],
            fade: [0.0, 0.0, 0.0, media::blend::WIPE_SOFT],
            grade: [[0.0; 4]; 18],
            bbox: dst,
            xm: [1.0, 0.0, 0.0, 1.0],
            xt: [0.0; 4],
            crop: [dst[0], dst[1], dst[0] + dst[2], dst[1] + dst[3]],
            comp: [1.0, 0.0, 0.0, 0.0],
            // An alpha element's plane: 1 straight (2 premultiplied, `with_alpha_plane`),
            // and its code for opaque.
            comp2: [1.0, if desc.format.has_alpha_plane() { 1.0 } else { 0.0 }, desc.format.alpha_max() as f32, 0.0],
            fshape: [0.0; 4],
            fturn: [1.0, 0.0, 0.0, 0.0],
            fborder: [0.0; 4],
            fband: [0.0; 4],
            fshadow: [0.0; 4],
            fsoft: [0.0; 4],
            stack: [[0.0; 4]; 1 + 3 * MAX_SOURCES],
            shapes: [0.0; 4],
            iso: [[0.0; 4]; 3],
            fx: [desc.width as f32, desc.height as f32, desc.width as f32 / dst[2], desc.height as f32 / dst[3]],
            matte: [0.0; 4],
            hom0: [1.0, 0.0, 0.0, 0.0],
            hom1: [0.0, 1.0, 0.0, 0.0],
            hom2: [0.0, 0.0, 1.0, 0.0],
            fine: [[0.0; 4]; 2 * media::curves::FINER_ROWS],
        }
    }

    /// Kept where its track matte, read as `mode`, says (None: no matte).
    pub fn with_matte(mut self, mode: Option<media::effects::MatteMode>) -> LayerParams {
        self.matte = [mode.map_or(0, |m| m.code()) as f32, 0.0, 0.0, 0.0];
        self
    }

    /// Kept where matte stack `m` says, on the picture placed at `dst`; its drawn shapes
    /// read from their texture (shapes.rs, top left at `shapes_at`), a layer each in order.
    /// The source with id `window` (if any) is its correction's window, not part of what
    /// keeps the picture.
    pub fn with_mask(mut self, m: &MatteStack, window: Option<u32>) -> LayerParams {
        let d = self.dst;
        let show = self.stack[0][1];
        self.stack = [[0.0; 4]; 1 + 3 * MAX_SOURCES];
        self.iso = [[0.0; 4]; 3];
        let track = m.track();
        let mut layer = 0.0;
        let mut i = 0;
        for s in m.sources() {
            let [inner, outer] = media::matte::widened(s.inner, s.outer);
            let packed = [
                // A matte picture not made at this frame takes no part.
                [s.kind.code() as f32, s.combine.code() as f32, if s.invert { 1.0 } else { 0.0 }, if s.kind.is_image() && (s.shape == 0 || !media::matte::images::has(s.shape)) { 0.0 } else { s.opacity }],
                if s.kind.is_layered() {
                    layer += 1.0;
                    [layer - 1.0, 0.0, 0.0, 0.0]
                } else {
                    [d[0] + s.centre[0] * d[2], d[1] + s.centre[1] * d[3], s.size[0] * d[2] / 2.0, s.size[1] * d[3] / 2.0]
                },
                if let SourceKind::Track { .. } = s.kind { [0.0; 4] } else { [inner, outer, s.rotation.to_radians(), s.roundness] },
            ];
            if window == Some(s.id) && s.kind.on_picture() {
                self.iso = packed;
                continue;
            }
            self.stack[1 + 3 * i..4 + 3 * i].copy_from_slice(&packed);
            i += 1;
        }
        self.stack[0] = [i as f32, show, if track.is_some() { 1.0 } else { 0.0 }, track.map_or(0, |t| t.1.code()) as f32];
        let at = crate::shapes::origin(d);
        self.shapes = [at[0], at[1], if m.has_layers() { 1.0 } else { 0.0 }, 0.0];
        self
    }

    /// Shown as its matte (SHOW_MATTE: black and white over the whole canvas, what it
    /// keeps white) or over its picture (SHOW_OVERLAY: what it doesn't keep tinted red),
    /// for a monitor only; SHOW_PICTURE as it lands.
    pub fn with_show(mut self, show: u32, canvas: (u32, u32)) -> LayerParams {
        self.stack[0][1] = show as f32;
        if show == SHOW_MATTE {
            self.bbox = [0.0, 0.0, canvas.0 as f32, canvas.1 as f32];
        }
        self
    }

    /// Framed by `f` (rounded, a border, a shadow), its picture placed at `rect` and moved
    /// by `t`: what it draws grows to hold them. A plain frame changes nothing.
    pub fn with_frame(mut self, f: &Frame, t: &Transform, rect: [f32; 4]) -> LayerParams {
        if f.is_plain() {
            self.fturn = [1.0, 0.0, 0.0, 0.0];
            return self;
        }
        let shape = t.shape(rect);
        let flags = 4 | if f.border { 1 } else { 0 } | if f.shadow { 2 } else { 0 };
        let (inner, outer) = f.border_place.band(f.border_width);
        let o = f.shadow_offset();
        self.fshape = [shape.centre[0], shape.centre[1], shape.half[0], shape.half[1]];
        self.fturn = [shape.turn[0], shape.turn[1], f.radius, flags as f32];
        self.fborder = [f.border_colour[0], f.border_colour[1], f.border_colour[2], f.border_opacity];
        self.fband = [inner, outer, o[0], o[1]];
        self.fshadow = [f.shadow_colour[0], f.shadow_colour[1], f.shadow_colour[2], f.shadow_opacity];
        self.fsoft = [f.shadow_softness, f.outer(), 0.0, 0.0];
        let m = f.reach() + 2.0;
        let b = self.bbox;
        self.bbox = [(b[0] - m).floor(), (b[1] - m).floor(), (b[2] + 2.0 * m).ceil(), (b[3] + 2.0 * m).ceil()];
        self
    }

    /// Its alpha element's picture is premultiplied, not straight.
    pub fn with_premultiplied(mut self, on: bool) -> LayerParams {
        if self.comp2[1] != 0.0 {
            self.comp2[1] = if on { 2.0 } else { 1.0 };
        }
        self
    }

    /// Its frame is a title's: a shadow following its letters (a blur of its alpha, in
    /// the effects' second texture), not its rectangle's.
    pub fn with_letters(mut self) -> LayerParams {
        self.fturn[3] = (self.fturn[3] as u32 | LETTERS) as f32;
        self
    }

    /// Moved, scaled, turned, flipped and cropped by `t`. The identity draws exactly
    /// the placed rectangle, as before there were Transforms.
    pub fn with_transform(mut self, t: &Transform) -> LayerParams {
        let r = self.dst;
        let [l, rr, top, b] = t.crop;
        self.crop = [r[0] + l * r[2], r[1] + top * r[3], r[0] + (1.0 - rr) * r[2], r[1] + (1.0 - b) * r[3]];
        if let Some(cs) = t.corners {
            // A corner pin: the placed picture (its rectangle at `r`) onto four canvas
            // points; the shader takes the inverse (canvas to placed).
            let (cw, ch) = (self.canvas[0] as f64, self.canvas[1] as f64);
            let to = cs.map(|p| [p[0] as f64 * cw, p[1] as f64 * ch]);
            let from = [[r[0], r[1]], [r[0] + r[2], r[1]], [r[0] + r[2], r[1] + r[3]], [r[0], r[1] + r[3]]].map(|p| [p[0] as f64, p[1] as f64]);
            if let Some(h) = media::composite::homography(to, from) {
                self.hom0 = [h[0] as f32, h[1] as f32, h[2] as f32, 0.0];
                self.hom1 = [h[3] as f32, h[4] as f32, h[5] as f32, 0.0];
                self.hom2 = [h[6] as f32, h[7] as f32, h[8] as f32, 0.0];
                let xs = to.map(|p| p[0]);
                let ys = to.map(|p| p[1]);
                let (x0, x1) = (xs.iter().cloned().fold(f64::MAX, f64::min).floor(), xs.iter().cloned().fold(f64::MIN, f64::max).ceil());
                let (y0, y1) = (ys.iter().cloned().fold(f64::MAX, f64::min).floor(), ys.iter().cloned().fold(f64::MIN, f64::max).ceil());
                self.bbox = [x0 as f32 - 1.0, y0 as f32 - 1.0, (x1 - x0) as f32 + 2.0, (y1 - y0) as f32 + 2.0];
                self.comp2[0] = 1.0;
                self.comp[3] = (self.comp[3] as u32 | TRANSFORMED | CORNERS) as f32;
                return self;
            }
        }
        if t.is_identity() {
            self.comp[3] = (self.comp[3] as u32 & !TRANSFORMED) as f32;
            return self;
        }
        let m = t.mapping(r);
        self.bbox = t.bounds(r);
        self.xm = m.m;
        self.xt = [m.t[0], m.t[1], m.c[0], m.c[1]];
        self.comp2[0] = m.min_scale;
        self.comp[3] = (self.comp[3] as u32 | TRANSFORMED) as f32;
        self
    }

    /// Landing on what is below by `c`, blending on `light`.
    pub fn with_compositing(mut self, c: &Compositing, light: Light) -> LayerParams {
        let flags = (self.comp[3] as u32 & !(LINEAR | ACES_LIGHT))
            | match light {
                Light::Encoded => 0,
                Light::Display => LINEAR,
                Light::Aces => LINEAR | ACES_LIGHT,
            };
        self.comp = [c.opacity, c.blend.code() as f32, c.alpha.code() as f32, flags as f32];
        self
    }

    /// Corrected by `grades` (the item's, then the track's), each look LUT over the range given.
    pub fn with_grades(mut self, grades: &[Grade; 2], looks: [Option<(f32, f32)>; 2]) -> LayerParams {
        for (k, g) in grades.iter().enumerate() {
            self.grade[k * 6..k * 6 + 6].copy_from_slice(&g.uniform(looks[k]));
        }
        self
    }

    /// With each correction's ranges, secondaries and solo (the item's, then the track's).
    pub fn with_finer(mut self, finer: &[media::curves::Finer; 2]) -> LayerParams {
        let n = media::curves::FINER_ROWS;
        for (k, f) in finer.iter().enumerate() {
            self.fine[k * n..(k + 1) * n].copy_from_slice(&f.uniform());
        }
        self
    }

    /// Which of each correction's curves change anything: (the value curves, the hue
    /// and luma ones), in its `fine` head row's z and w.
    pub fn with_curves(mut self, on: [(bool, bool); 2]) -> LayerParams {
        for (k, (value, hue)) in on.into_iter().enumerate() {
            let head = &mut self.fine[k * media::curves::FINER_ROWS];
            head[2] = if value { 1.0 } else { 0.0 };
            head[3] = if hue { 1.0 } else { 0.0 };
        }
        self
    }

    /// Corrected by `outside` outside its window (with_mask's), its own grade inside.
    pub fn with_outside(mut self, outside: Option<Grade>) -> LayerParams {
        self.grade[12..18].copy_from_slice(&outside.unwrap_or_default().uniform(None));
        self
    }

    /// The same, drawn with `look` (in a transition).
    /// Through a color LUT over `lo` to `hi` (m1.w set, its range in canvas.zw) or not.
    /// `then` is the cube's (`lut::Then::code`, in m1.w).
    pub fn with_lut(mut self, domain: Option<(f32, f32, f32)>) -> LayerParams {
        self.m1[3] = domain.map_or(0.0, |d| d.2);
        let (lo, hi, _) = domain.unwrap_or((0.0, 1.0, 0.0));
        self.canvas[2] = lo;
        self.canvas[3] = hi;
        self
    }

    pub fn with_look(self, look: &media::blend::Look) -> LayerParams {
        let c = look.colour;
        LayerParams {
            look: [look.alpha, look.fade, look.wipe.map(|w| w.code()).unwrap_or(0) as f32, look.edge],
            fade: [c[0], c[1], c[2], media::blend::WIPE_SOFT],
            ..self
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn placement_rects() {
        // HD on UHD: fit fills it exactly; 1:1 sits in the middle.
        assert_eq!(Placement::Fit.rect((1920, 1080), (3840, 2160)), [0.0, 0.0, 3840.0, 2160.0]);
        assert_eq!(Placement::OneToOne.rect((1920, 1080), (3840, 2160)), [960.0, 540.0, 1920.0, 1080.0]);
        // 4:3 on 16:9: fit pillarboxes, fill crops top and bottom.
        assert_eq!(Placement::Fit.rect((1440, 1080), (1920, 1080)), [240.0, 0.0, 1440.0, 1080.0]);
        assert_eq!(Placement::Fill.rect((1440, 1080), (1920, 1080)), [0.0, -180.0, 1920.0, 1440.0]);
    }

    #[test]
    fn rec709_matrix_maps_white_and_red() {
        let m = ycbcr_matrix(0.2126, 0.0722);
        let apply = |v: [f64; 3]| m.map(|r| r[0] * v[0] + r[1] * v[1] + r[2] * v[2]);
        let white = apply([1.0, 0.0, 0.0]);
        assert!(white.iter().all(|&c| (c - 1.0).abs() < 1e-12));
        // Pure red in Rec. 709: Y' = Kr, Cb = -Kr/(2(1-Kb)), Cr = 0.5.
        let red = apply([0.2126, -0.2126 / (2.0 * (1.0 - 0.0722)), 0.5]);
        assert!((red[0] - 1.0).abs() < 1e-12 && red[1].abs() < 1e-12 && red[2].abs() < 1e-12, "{red:?}");
    }
}
