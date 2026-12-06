//! How an item's picture lands on what is below it: its Transform (where it is, its
//! size, turn, flip and crop) and its compositing (opacity, blend mode, what its alpha
//! means). The contract between playback, which reads them off the item, and the
//! compositor, whose shader does what this file does on the CPU (the reference its
//! checks compare against). Each setting is one number now, kept so it can become a
//! curve over time when keyframes come.
//!
//! Blends work on the working space's R'G'B' (gamma-encoded) values by default, so
//! Multiply and Overlay look as editors expect; a sequence can blend in linear light
//! instead: both sides are taken to linear light by a 2.4 power (BT.1886, black at
//! 0), blended, and taken back.

/// A blend mode: how a layer's color combines with what is below where it covers.
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq, Hash)]
pub enum BlendMode {
    #[default]
    Normal,
    /// Each pixel all or nothing, by its coverage against a fixed pattern.
    Dissolve,
    Darken,
    Multiply,
    ColourBurn,
    LinearBurn,
    DarkerColour,
    Lighten,
    Screen,
    ColourDodge,
    /// Linear dodge.
    Add,
    LighterColour,
    Overlay,
    SoftLight,
    HardLight,
    VividLight,
    LinearLight,
    PinLight,
    HardMix,
    Difference,
    Exclusion,
    Subtract,
    Divide,
    Hue,
    Saturation,
    Colour,
    Luminosity,
}

impl BlendMode {
    /// Every mode, in the menu's order (its groups as in Photoshop).
    pub const ALL: [BlendMode; 27] = [
        BlendMode::Normal,
        BlendMode::Dissolve,
        BlendMode::Darken,
        BlendMode::Multiply,
        BlendMode::ColourBurn,
        BlendMode::LinearBurn,
        BlendMode::DarkerColour,
        BlendMode::Lighten,
        BlendMode::Screen,
        BlendMode::ColourDodge,
        BlendMode::Add,
        BlendMode::LighterColour,
        BlendMode::Overlay,
        BlendMode::SoftLight,
        BlendMode::HardLight,
        BlendMode::VividLight,
        BlendMode::LinearLight,
        BlendMode::PinLight,
        BlendMode::HardMix,
        BlendMode::Difference,
        BlendMode::Exclusion,
        BlendMode::Subtract,
        BlendMode::Divide,
        BlendMode::Hue,
        BlendMode::Saturation,
        BlendMode::Colour,
        BlendMode::Luminosity,
    ];

    /// Its name in the API and the project.
    pub fn name(self) -> &'static str {
        match self {
            BlendMode::Normal => "normal",
            BlendMode::Dissolve => "dissolve",
            BlendMode::Darken => "darken",
            BlendMode::Multiply => "multiply",
            BlendMode::ColourBurn => "colour_burn",
            BlendMode::LinearBurn => "linear_burn",
            BlendMode::DarkerColour => "darker_colour",
            BlendMode::Lighten => "lighten",
            BlendMode::Screen => "screen",
            BlendMode::ColourDodge => "colour_dodge",
            BlendMode::Add => "add",
            BlendMode::LighterColour => "lighter_colour",
            BlendMode::Overlay => "overlay",
            BlendMode::SoftLight => "soft_light",
            BlendMode::HardLight => "hard_light",
            BlendMode::VividLight => "vivid_light",
            BlendMode::LinearLight => "linear_light",
            BlendMode::PinLight => "pin_light",
            BlendMode::HardMix => "hard_mix",
            BlendMode::Difference => "difference",
            BlendMode::Exclusion => "exclusion",
            BlendMode::Subtract => "subtract",
            BlendMode::Divide => "divide",
            BlendMode::Hue => "hue",
            BlendMode::Saturation => "saturation",
            BlendMode::Colour => "colour",
            BlendMode::Luminosity => "luminosity",
        }
    }

    /// A mode by name; "color" spellings and "linear_dodge" are taken too.
    pub fn parse(s: &str) -> Option<BlendMode> {
        let s = s.trim().to_ascii_lowercase().replace([' ', '-'], "_").replace("color", "colour");
        let s = if s == "linear_dodge" { "add".to_string() } else { s };
        BlendMode::ALL.into_iter().find(|m| m.name() == s)
    }

    /// The code the shader switches on: its place in ALL.
    pub fn code(self) -> u32 {
        BlendMode::ALL.iter().position(|&m| m == self).unwrap() as u32
    }

    /// The blended color where the layer covers fully: `b` below, `s` the layer.
    pub fn apply(self, b: [f32; 3], s: [f32; 3]) -> [f32; 3] {
        let each = |f: fn(f32, f32) -> f32| [f(b[0], s[0]), f(b[1], s[1]), f(b[2], s[2])];
        match self {
            BlendMode::Normal | BlendMode::Dissolve => s,
            BlendMode::Darken => each(f32::min),
            BlendMode::Multiply => each(|b, s| b * s),
            BlendMode::ColourBurn => each(colour_burn),
            BlendMode::LinearBurn => each(|b, s| (b + s - 1.0).max(0.0)),
            BlendMode::DarkerColour => {
                if sum(s) < sum(b) {
                    s
                } else {
                    b
                }
            }
            BlendMode::Lighten => each(f32::max),
            BlendMode::Screen => each(screen),
            BlendMode::ColourDodge => each(colour_dodge),
            BlendMode::Add => each(|b, s| b + s),
            BlendMode::LighterColour => {
                if sum(s) > sum(b) {
                    s
                } else {
                    b
                }
            }
            BlendMode::Overlay => each(|b, s| hard_light(s, b)),
            BlendMode::SoftLight => each(soft_light),
            BlendMode::HardLight => each(hard_light),
            BlendMode::VividLight => each(|b, s| if s <= 0.5 { colour_burn(b, 2.0 * s) } else { colour_dodge(b, 2.0 * s - 1.0) }),
            BlendMode::LinearLight => each(|b, s| (b + 2.0 * s - 1.0).clamp(0.0, 1.0)),
            BlendMode::PinLight => each(|b, s| if s <= 0.5 { b.min(2.0 * s) } else { b.max(2.0 * s - 1.0) }),
            BlendMode::HardMix => each(|b, s| if b + s >= 1.0 { 1.0 } else { 0.0 }),
            BlendMode::Difference => each(|b, s| (b - s).abs()),
            BlendMode::Exclusion => each(|b, s| b + s - 2.0 * b * s),
            BlendMode::Subtract => each(|b, s| (b - s).max(0.0)),
            BlendMode::Divide => each(|b, s| if s > 0.0 { (b / s).min(1.0) } else if b > 0.0 { 1.0 } else { 0.0 }),
            BlendMode::Hue => set_lum(set_sat(s, sat(b)), lum(b)),
            BlendMode::Saturation => set_lum(set_sat(b, sat(s)), lum(b)),
            BlendMode::Colour => set_lum(s, lum(b)),
            BlendMode::Luminosity => set_lum(b, lum(s)),
        }
    }
}

fn sum(c: [f32; 3]) -> f32 {
    c[0] + c[1] + c[2]
}

fn screen(b: f32, s: f32) -> f32 {
    b + s - b * s
}

fn hard_light(b: f32, s: f32) -> f32 {
    if s <= 0.5 { b * 2.0 * s } else { screen(b, 2.0 * s - 1.0) }
}

fn colour_dodge(b: f32, s: f32) -> f32 {
    if b <= 0.0 {
        0.0
    } else if s >= 1.0 {
        1.0
    } else {
        (b / (1.0 - s)).min(1.0)
    }
}

fn colour_burn(b: f32, s: f32) -> f32 {
    if b >= 1.0 {
        1.0
    } else if s <= 0.0 {
        0.0
    } else {
        1.0 - ((1.0 - b) / s).min(1.0)
    }
}

/// The W3C compositing spec's soft light.
fn soft_light(b: f32, s: f32) -> f32 {
    if s <= 0.5 {
        b - (1.0 - 2.0 * s) * b * (1.0 - b)
    } else {
        let d = if b <= 0.25 { ((16.0 * b - 12.0) * b + 4.0) * b } else { b.max(0.0).sqrt() };
        b + (2.0 * s - 1.0) * (d - b)
    }
}

// The non-separable modes, as the W3C compositing spec defines them (its weights).

fn lum(c: [f32; 3]) -> f32 {
    0.3 * c[0] + 0.59 * c[1] + 0.11 * c[2]
}

fn clip_colour(c: [f32; 3]) -> [f32; 3] {
    let l = lum(c);
    let n = c[0].min(c[1]).min(c[2]);
    let x = c[0].max(c[1]).max(c[2]);
    let mut c = c;
    if n < 0.0 {
        c = c.map(|v| l + (v - l) * l / (l - n));
    }
    if x > 1.0 {
        c = c.map(|v| l + (v - l) * (1.0 - l) / (x - l));
    }
    c
}

fn set_lum(c: [f32; 3], l: f32) -> [f32; 3] {
    let d = l - lum(c);
    clip_colour(c.map(|v| v + d))
}

fn sat(c: [f32; 3]) -> f32 {
    c[0].max(c[1]).max(c[2]) - c[0].min(c[1]).min(c[2])
}

fn set_sat(c: [f32; 3], s: f32) -> [f32; 3] {
    let x = c[0].max(c[1]).max(c[2]);
    let n = c[0].min(c[1]).min(c[2]);
    if x <= n {
        return [0.0; 3];
    }
    c.map(|v| (v - n) * s / (x - n))
}

/// What a layer's alpha means.
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq, Hash)]
pub enum AlphaMode {
    /// As it is (the default).
    #[default]
    Use,
    /// The layer is solid wherever its picture is.
    Ignore,
    /// Clear where it was opaque and opaque where it was clear.
    Invert,
}

impl AlphaMode {
    pub fn name(self) -> &'static str {
        match self {
            AlphaMode::Use => "use",
            AlphaMode::Ignore => "ignore",
            AlphaMode::Invert => "invert",
        }
    }

    pub fn parse(s: &str) -> Option<AlphaMode> {
        [AlphaMode::Use, AlphaMode::Ignore, AlphaMode::Invert].into_iter().find(|m| m.name() == s.trim())
    }

    pub fn code(self) -> u32 {
        match self {
            AlphaMode::Use => 0,
            AlphaMode::Ignore => 1,
            AlphaMode::Invert => 2,
        }
    }

    /// The alpha a layer composites with, from its picture's.
    pub fn of(self, a: f32) -> f32 {
        match self {
            AlphaMode::Use => a,
            AlphaMode::Ignore => 1.0,
            AlphaMode::Invert => 1.0 - a,
        }
    }
}

/// How a layer lands on what is below.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct Compositing {
    /// 0 to 1, applied after the blend: a Multiply at 0.5 is half of one.
    pub opacity: f32,
    pub blend: BlendMode,
    pub alpha: AlphaMode,
}

impl Default for Compositing {
    fn default() -> Compositing {
        Compositing { opacity: 1.0, blend: BlendMode::Normal, alpha: AlphaMode::Use }
    }
}

/// What a blend is worked out on: the picture's values as they are encoded, or the light
/// they stand for.
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq, Hash)]
pub enum Light {
    #[default]
    Encoded,
    /// Light by a display's 2.4 power.
    Display,
    /// Light by ACEScct's curve: the scene's own, in an ACES project.
    Aces,
}

impl Light {
    /// An encoded value as what is blended.
    pub fn decode(self, v: f32) -> f32 {
        match self {
            Light::Encoded => v,
            Light::Display => to_linear(v),
            Light::Aces => {
                if v > 0.155_251_14 {
                    2f32.powf(v * 17.52 - 9.72)
                } else {
                    (v - 0.072_905_53) / 10.540_238
                }
            }
        }
    }

    /// What was blended as an encoded value again.
    pub fn encode(self, v: f32) -> f32 {
        match self {
            Light::Encoded => v,
            Light::Display => from_linear(v),
            Light::Aces => {
                if v <= 0.007_812_5 {
                    10.540_238 * v + 0.072_905_53
                } else {
                    (v.log2() + 9.72) / 17.52
                }
            }
        }
    }
}

/// The 2.4 power the linear-light blend takes values through (negatives kept odd).
pub fn to_linear(v: f32) -> f32 {
    v.signum() * v.abs().powf(2.4)
}

pub fn from_linear(v: f32) -> f32 {
    v.signum() * v.abs().powf(1.0 / 2.4)
}

/// The fixed pattern Dissolve compares coverage against at canvas pixel (x, y), 0 to 1
/// (a PCG hash, as the shader computes it).
pub fn dissolve_threshold(x: u32, y: u32) -> f32 {
    let mut v = x.wrapping_mul(1_973).wrapping_add(y.wrapping_mul(9_277)).wrapping_add(26_699) | 1;
    v = v.wrapping_mul(747_796_405).wrapping_add(2_891_336_453);
    let w = ((v >> ((v >> 28) + 4)) ^ v).wrapping_mul(277_803_737);
    let h = (w >> 22) ^ w;
    (h >> 8) as f32 / (1u32 << 24) as f32
}

impl Compositing {
    /// What the canvas shows at pixel (x, y) with a layer of color `s` covering
    /// `cover` of it (its alpha after the alpha mode, times a transition's cover) over
    /// `b`, blending on `light`.
    pub fn over(&self, b: [f32; 3], s: [f32; 3], cover: f32, x: u32, y: u32, light: Light) -> [f32; 3] {
        let mut a = cover * self.opacity;
        if self.blend == BlendMode::Dissolve {
            a = if a > dissolve_threshold(x, y) { 1.0 } else { 0.0 };
        }
        let (bl, sl) = (b.map(|v| light.decode(v)), s.map(|v| light.decode(v)));
        let m = self.blend.apply(bl, sl);
        let out = [bl[0] + (m[0] - bl[0]) * a, bl[1] + (m[1] - bl[1]) * a, bl[2] + (m[2] - bl[2]) * a];
        out.map(|v| light.encode(v))
    }

    pub fn is_default(&self) -> bool {
        *self == Compositing::default()
    }
}

/// Where an item's picture goes, against where it would be placed (fitted to the frame,
/// say). Positions and the anchor are in sequence pixels; the anchor is the point it
/// scales and turns about, measured from the placed picture's center. Scale is a factor
/// (1 is as placed), rotation degrees clockwise, crop a fraction of the picture off each
/// edge (before it is scaled or turned).
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct Transform {
    pub position: [f32; 2],
    pub scale: [f32; 2],
    pub rotation: f32,
    pub anchor: [f32; 2],
    pub flip: [bool; 2],
    /// Left, right, top, bottom.
    pub crop: [f32; 4],
    /// A corner pin: where the placed picture's corners land (top left, top right, bottom
    /// right, bottom left), as fractions of the canvas from its top left; the picture
    /// drawn in perspective onto them (a planar track's plane, a screen, a sign). When
    /// set, it replaces position, scale, rotation and flip.
    pub corners: Option<[[f32; 2]; 4]>,
}

impl Default for Transform {
    fn default() -> Transform {
        Transform { position: [0.0; 2], scale: [1.0; 2], rotation: 0.0, anchor: [0.0; 2], flip: [false; 2], crop: [0.0; 4], corners: None }
    }
}

/// A transform as the shader takes it: canvas pixel to placed-picture pixel, and back.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct Mapping {
    /// The inverse: placed = m * (canvas - t) + c, m row-major 2x2.
    pub m: [f32; 4],
    pub t: [f32; 2],
    pub c: [f32; 2],
    /// The smallest scale, for the width of a cut edge's soft pixel.
    pub min_scale: f32,
}

impl Transform {
    pub fn is_identity(&self) -> bool {
        *self == Transform::default()
    }

    /// The point it scales and turns about, in canvas pixels, for a picture placed at
    /// `rect` (x, y, w, h).
    fn pivot(&self, rect: [f32; 4]) -> [f32; 2] {
        [rect[0] + rect[2] / 2.0 + self.anchor[0], rect[1] + rect[3] / 2.0 + self.anchor[1]]
    }

    /// Canvas point of a point of the placed picture.
    pub fn forward(&self, rect: [f32; 4], p: [f32; 2]) -> [f32; 2] {
        let a = self.pivot(rect);
        let f = [if self.flip[0] { -1.0 } else { 1.0 }, if self.flip[1] { -1.0 } else { 1.0 }];
        let d = [(p[0] - a[0]) * self.scale[0] * f[0], (p[1] - a[1]) * self.scale[1] * f[1]];
        let (s, c) = self.rotation.to_radians().sin_cos();
        // Clockwise on screen, y down.
        [a[0] + self.position[0] + c * d[0] - s * d[1], a[1] + self.position[1] + s * d[0] + c * d[1]]
    }

    /// The inverse, as the shader takes it.
    pub fn mapping(&self, rect: [f32; 4]) -> Mapping {
        let a = self.pivot(rect);
        let f = [if self.flip[0] { -1.0 } else { 1.0 }, if self.flip[1] { -1.0 } else { 1.0 }];
        let (s, c) = self.rotation.to_radians().sin_cos();
        let (kx, ky) = (f[0] / self.scale[0], f[1] / self.scale[1]);
        // Undo the turn (its transpose), then the scale and flip.
        Mapping { m: [kx * c, kx * s, -ky * s, ky * c], t: [a[0] + self.position[0], a[1] + self.position[1]], c: a, min_scale: self.scale[0].abs().min(self.scale[1].abs()) }
    }

    /// The cropped picture's corners on the canvas, for a picture placed at `rect`: its
    /// top left, top right, bottom right and bottom left as they were placed.
    pub fn corners(&self, rect: [f32; 4]) -> [[f32; 2]; 4] {
        let [l, r, t, b] = self.crop;
        let (x0, x1) = (rect[0] + l * rect[2], rect[0] + (1.0 - r) * rect[2]);
        let (y0, y1) = (rect[1] + t * rect[3], rect[1] + (1.0 - b) * rect[3]);
        [[x0, y0], [x1, y0], [x1, y1], [x0, y1]].map(|p| self.forward(rect, p))
    }

    /// Where the point it scales and turns about is on the canvas.
    pub fn anchor_at(&self, rect: [f32; 4]) -> [f32; 2] {
        let a = self.pivot(rect);
        [a[0] + self.position[0], a[1] + self.position[1]]
    }

    /// The canvas rectangle (x, y, w, h) the picture placed at `rect` covers once cropped
    /// and moved, whole pixels round it.
    pub fn bounds(&self, rect: [f32; 4]) -> [f32; 4] {
        let [l, r, t, b] = self.crop;
        let (x0, x1) = (rect[0] + l * rect[2], rect[0] + (1.0 - r) * rect[2]);
        let (y0, y1) = (rect[1] + t * rect[3], rect[1] + (1.0 - b) * rect[3]);
        let pts = [[x0, y0], [x1, y0], [x0, y1], [x1, y1]].map(|p| self.forward(rect, p));
        let lo = [pts.iter().map(|p| p[0]).fold(f32::MAX, f32::min).floor() - 1.0, pts.iter().map(|p| p[1]).fold(f32::MAX, f32::min).floor() - 1.0];
        let hi = [pts.iter().map(|p| p[0]).fold(f32::MIN, f32::max).ceil() + 1.0, pts.iter().map(|p| p[1]).fold(f32::MIN, f32::max).ceil() + 1.0];
        [lo[0], lo[1], hi[0] - lo[0], hi[1] - lo[1]]
    }
}

impl Mapping {
    /// The placed-picture point under canvas point `p`.
    pub fn placed(&self, p: [f32; 2]) -> [f32; 2] {
        let d = [p[0] - self.t[0], p[1] - self.t[1]];
        [self.m[0] * d[0] + self.m[1] * d[1] + self.c[0], self.m[2] * d[0] + self.m[3] * d[1] + self.c[1]]
    }

    /// How much of canvas pixel `p` (its center) the cropped picture placed at `rect`
    /// covers: 1 inside, 0 outside, a pixel-wide soft edge between (scaled with it).
    pub fn coverage(&self, rect: [f32; 4], crop: [f32; 4], p: [f32; 2]) -> f32 {
        let q = self.placed(p);
        let [l, r, t, b] = crop;
        let d = (q[0] - (rect[0] + l * rect[2]))
            .min(rect[0] + (1.0 - r) * rect[2] - q[0])
            .min(q[1] - (rect[1] + t * rect[3]))
            .min(rect[1] + (1.0 - b) * rect[3] - q[1]);
        (d * self.min_scale + 0.5).clamp(0.0, 1.0)
    }
}

/// Where a border sits on the picture's edge.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum BorderPlace {
    /// Round the picture, covering none of it (the default).
    Outside,
    /// Half over the picture, half round it.
    Centre,
    /// Over the picture's edge, inside it.
    Inside,
}

impl BorderPlace {
    pub const ALL: [BorderPlace; 3] = [BorderPlace::Outside, BorderPlace::Centre, BorderPlace::Inside];

    pub fn name(self) -> &'static str {
        match self {
            BorderPlace::Outside => "outside",
            BorderPlace::Centre => "centre",
            BorderPlace::Inside => "inside",
        }
    }

    pub fn parse(s: &str) -> Option<BorderPlace> {
        let s = if s.eq_ignore_ascii_case("center") { "centre" } else { s };
        BorderPlace::ALL.into_iter().find(|p| p.name().eq_ignore_ascii_case(s))
    }

    /// The band's inner and outer edges, in pixels from the picture's edge (out positive),
    /// for a border `width` wide.
    pub fn band(self, width: f32) -> (f32, f32) {
        match self {
            BorderPlace::Outside => (0.0, width),
            BorderPlace::Centre => (-width / 2.0, width / 2.0),
            BorderPlace::Inside => (-width, 0.0),
        }
    }
}

/// A picture's frame: rounded corners, a border and a drop shadow, all in sequence pixels
/// whatever its scale. The shadow is cast by the picture and its border, offset on the
/// canvas (so it stays put as the picture turns, as from a light), and lands as Normal
/// under the picture; the border too, over it; the item's blend mode is the picture's.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct Frame {
    /// The corners' radius.
    pub radius: f32,
    pub border: bool,
    pub border_width: f32,
    pub border_colour: [f32; 3],
    pub border_opacity: f32,
    pub border_place: BorderPlace,
    pub shadow: bool,
    pub shadow_colour: [f32; 3],
    pub shadow_opacity: f32,
    /// How far it falls from the picture, at `shadow_angle` degrees clockwise from the
    /// right (45: down and right).
    pub shadow_distance: f32,
    pub shadow_angle: f32,
    /// How soft its edge is: the width it fades over.
    pub shadow_softness: f32,
}

impl Default for Frame {
    fn default() -> Frame {
        Frame {
            radius: 0.0,
            border: false,
            border_width: 4.0,
            border_colour: [1.0; 3],
            border_opacity: 1.0,
            border_place: BorderPlace::Outside,
            shadow: false,
            shadow_colour: [0.0; 3],
            shadow_opacity: 0.6,
            shadow_distance: 10.0,
            shadow_angle: 45.0,
            shadow_softness: 12.0,
        }
    }
}

/// The cropped, moved picture's rectangle on the canvas, as a frame shapes it.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct Shape {
    pub centre: [f32; 2],
    /// Half its width and height.
    pub half: [f32; 2],
    /// Its turn: cos and sin.
    pub turn: [f32; 2],
}

/// What a frame puts at a canvas point: the shadow's and the border's cover (0 to 1, their
/// opacity in it) and how much of the point the picture covers.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct FrameCover {
    pub shadow: f32,
    pub border: f32,
    pub picture: f32,
}

/// erf, to within 2e-4 (Abramowitz and Stegun 7.1.26), the same sums as the shader's.
pub fn erf(x: f32) -> f32 {
    let t = 1.0 / (1.0 + 0.3275911 * x.abs());
    let y = 1.0 - (((((1.061405429 * t - 1.453152027) * t) + 1.421413741) * t - 0.284496736) * t + 0.254829592) * t * (-x * x).exp();
    y.copysign(x)
}

impl Frame {
    /// Whether it draws anything: rounded, a border or a shadow.
    pub fn is_plain(&self) -> bool {
        self.radius <= 0.0 && !self.border && !self.shadow
    }

    /// The band's outer edge from the picture's: what casts the shadow and bounds the frame.
    pub fn outer(&self) -> f32 {
        if self.border { self.border_place.band(self.border_width).1.max(0.0) } else { 0.0 }
    }

    /// How far beyond the picture's rectangle anything it draws reaches.
    pub fn reach(&self) -> f32 {
        let s = if self.shadow { self.shadow_distance.abs() + 2.0 * self.shadow_softness } else { 0.0 };
        self.outer() + s
    }

    /// The shadow's offset on the canvas.
    pub fn shadow_offset(&self) -> [f32; 2] {
        let (s, c) = self.shadow_angle.to_radians().sin_cos();
        [c * self.shadow_distance, s * self.shadow_distance]
    }

    /// Signed distance from canvas point `p` to the rounded rectangle `shape` grown by
    /// `grow` (negative inside).
    pub fn distance(&self, shape: &Shape, p: [f32; 2], grow: f32) -> f32 {
        let d = [p[0] - shape.centre[0], p[1] - shape.centre[1]];
        let [c, s] = shape.turn;
        // Into the rectangle's own axes: the turn undone.
        let l = [c * d[0] + s * d[1], -s * d[0] + c * d[1]];
        let r = self.radius.min(shape.half[0]).min(shape.half[1]).max(0.0);
        let q = [l[0].abs() - shape.half[0] + r, l[1].abs() - shape.half[1] + r];
        let outside = (q[0].max(0.0).powi(2) + q[1].max(0.0).powi(2)).sqrt();
        outside + q[0].max(q[1]).min(0.0) - r - grow
    }

    /// What it puts at canvas pixel center `p`.
    pub fn cover(&self, shape: &Shape, p: [f32; 2]) -> FrameCover {
        let edge = |d: f32| (0.5 - d).clamp(0.0, 1.0);
        let picture = edge(self.distance(shape, p, 0.0));
        let border = if self.border {
            let (inner, outer) = self.border_place.band(self.border_width);
            (edge(self.distance(shape, p, outer)) - edge(self.distance(shape, p, inner))).max(0.0) * self.border_opacity
        } else {
            0.0
        };
        let shadow = if self.shadow {
            let o = self.shadow_offset();
            let d = self.distance(shape, [p[0] - o[0], p[1] - o[1]], self.outer());
            let soft = self.shadow_softness.max(0.5);
            (0.5 - 0.5 * erf(d / (soft * 0.5))) * self.shadow_opacity
        } else {
            0.0
        };
        FrameCover { shadow, border, picture }
    }

    /// The color at a pixel: `b` below, the picture `s` covering `cover` of the pixel
    /// (its alpha in it) by `comp`, as the compositor draws a framed layer.
    pub fn over(&self, comp: &Compositing, b: [f32; 3], s: [f32; 3], f: FrameCover, alpha: f32, x: u32, y: u32, light: Light) -> [f32; 3] {
        let k = comp.opacity;
        let mix = |a: [f32; 3], c: [f32; 3], t: f32| {
            let (a, c) = (a.map(|v| light.decode(v)), c.map(|v| light.decode(v)));
            [0, 1, 2].map(|i| light.encode(a[i] + (c[i] - a[i]) * t))
        };
        let r = mix(b, self.shadow_colour, f.shadow * k);
        let r = comp.over(r, s, f.picture * alpha, x, y, light);
        mix(r, self.border_colour, f.border * k)
    }
}

impl Transform {
    /// The cropped, moved picture's rectangle on the canvas, for a picture placed at `rect`.
    pub fn shape(&self, rect: [f32; 4]) -> Shape {
        let [l, r, t, b] = self.crop;
        let (x0, x1) = (rect[0] + l * rect[2], rect[0] + (1.0 - r) * rect[2]);
        let (y0, y1) = (rect[1] + t * rect[3], rect[1] + (1.0 - b) * rect[3]);
        let centre = self.forward(rect, [(x0 + x1) / 2.0, (y0 + y1) / 2.0]);
        let (s, c) = self.rotation.to_radians().sin_cos();
        Shape { centre, half: [(x1 - x0) / 2.0 * self.scale[0].abs(), (y1 - y0) / 2.0 * self.scale[1].abs()], turn: [c, s] }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn close(a: [f32; 3], b: [f32; 3]) -> bool {
        a.iter().zip(b).all(|(x, y)| (x - y).abs() < 1e-5)
    }

    #[test]
    fn modes_by_name_and_code() {
        for (i, m) in BlendMode::ALL.into_iter().enumerate() {
            assert_eq!(BlendMode::parse(m.name()), Some(m));
            assert_eq!(m.code(), i as u32);
        }
        assert_eq!(BlendMode::parse("Color Dodge"), Some(BlendMode::ColourDodge));
        assert_eq!(BlendMode::parse("linear dodge"), Some(BlendMode::Add));
        assert_eq!(BlendMode::parse("sparkle"), None);
    }

    #[test]
    fn the_usual_modes_give_the_usual_answers() {
        let (b, s) = ([0.25, 0.5, 0.75], [0.5, 0.5, 0.5]);
        assert!(close(BlendMode::Multiply.apply(b, s), [0.125, 0.25, 0.375]));
        assert!(close(BlendMode::Screen.apply(b, s), [0.625, 0.75, 0.875]));
        assert!(close(BlendMode::Difference.apply(b, s), [0.25, 0.0, 0.25]));
        assert!(close(BlendMode::Overlay.apply(b, s), [0.25, 0.5, 0.75]), "overlay with mid gray changes nothing");
        assert!(close(BlendMode::SoftLight.apply(b, s), b), "so does soft light");
        assert!(close(BlendMode::Add.apply(b, s), [0.75, 1.0, 1.25]), "add is light added, not clipped in float");
        assert!(close(BlendMode::Luminosity.apply([1.0, 0.0, 0.0], [0.5; 3]), set_lum([1.0, 0.0, 0.0], 0.5)));
        let grey = BlendMode::Colour.apply([0.5; 3], [0.9, 0.1, 0.1]);
        assert!((lum(grey) - 0.5).abs() < 1e-5, "color keeps what is below's brightness");
    }

    #[test]
    fn opacity_is_after_the_blend() {
        let c = Compositing { opacity: 0.5, blend: BlendMode::Multiply, ..Compositing::default() };
        let out = c.over([0.8; 3], [0.5; 3], 1.0, 0, 0, Light::Encoded);
        assert!(close(out, [0.6; 3]), "half way from 0.8 to 0.4: {out:?}");
        let normal = Compositing { opacity: 0.25, ..Compositing::default() };
        assert!(close(normal.over([0.0; 3], [1.0; 3], 1.0, 0, 0, Light::Encoded), [0.25; 3]));
    }

    #[test]
    fn linear_light_dissolves_keep_brightness() {
        let half = Compositing { opacity: 0.5, ..Compositing::default() };
        let g = half.over([0.0; 3], [1.0; 3], 1.0, 0, 0, Light::Encoded)[0];
        let l = half.over([0.0; 3], [1.0; 3], 1.0, 0, 0, Light::Display)[0];
        assert!((g - 0.5).abs() < 1e-6 && l > 0.7, "gamma {g}, linear {l} (half the light)");
    }

    #[test]
    fn dissolve_shows_about_its_coverage() {
        let c = Compositing { opacity: 0.3, blend: BlendMode::Dissolve, ..Compositing::default() };
        let n = 64 * 64;
        let shown = (0..n).filter(|i| c.over([0.0; 3], [1.0; 3], 1.0, i % 64, i / 64, Light::Encoded)[0] == 1.0).count();
        assert!((shown as f32 / n as f32 - 0.3).abs() < 0.03, "{shown} of {n}");
    }

    #[test]
    fn a_transform_and_its_mapping_undo_each_other() {
        let t = Transform { position: [40.0, -12.0], scale: [0.5, 0.75], rotation: 30.0, anchor: [10.0, 5.0], flip: [true, false], crop: [0.1, 0.0, 0.0, 0.2], corners: None };
        let rect = [0.0, 0.0, 1920.0, 1080.0];
        let m = t.mapping(rect);
        for p in [[0.0, 0.0], [960.0, 540.0], [1500.0, 200.0]] {
            let back = m.placed(t.forward(rect, p));
            assert!((back[0] - p[0]).abs() < 1e-2 && (back[1] - p[1]).abs() < 1e-2, "{p:?} -> {back:?}");
        }
        let id = Transform::default().mapping(rect);
        assert_eq!(id.placed([123.5, 77.5]), [123.5, 77.5]);
        assert_eq!(Transform::default().mapping(rect).coverage(rect, [0.0; 4], [0.5, 0.5]), 1.0);
    }

    #[test]
    fn rotation_is_clockwise_and_crop_cuts_before_moving() {
        let rect = [0.0, 0.0, 100.0, 100.0];
        let t = Transform { rotation: 90.0, ..Transform::default() };
        let p = t.forward(rect, [100.0, 50.0]);
        assert!((p[0] - 50.0).abs() < 1e-3 && (p[1] - 100.0).abs() < 1e-3, "the right edge's middle turns to the bottom: {p:?}");
        let crop = Transform { crop: [0.5, 0.0, 0.0, 0.0], position: [10.0, 0.0], ..Transform::default() };
        let m = crop.mapping(rect);
        assert_eq!(m.coverage(rect, crop.crop, [40.5, 50.0]), 0.0, "cropped half, moved right 10");
        assert_eq!(m.coverage(rect, crop.crop, [70.5, 50.0]), 1.0);
    }

    #[test]
    fn a_frame_rounds_borders_and_shadows() {
        let t = Transform { scale: [0.5, 0.5], ..Transform::default() };
        let shape = t.shape([0.0, 0.0, 200.0, 100.0]);
        assert_eq!((shape.centre, shape.half), ([100.0, 50.0], [50.0, 25.0]));
        let f = Frame { radius: 10.0, border: true, border_width: 4.0, shadow: true, shadow_distance: 0.0, shadow_softness: 1.0, ..Frame::default() };
        // The middle is picture; a corner's very tip is cut away by the rounding.
        let mid = f.cover(&shape, [100.0, 50.0]);
        assert_eq!((mid.picture, mid.border), (1.0, 0.0));
        let tip = f.cover(&shape, [50.5, 25.5]);
        assert_eq!(tip.picture, 0.0);
        // The border is round the picture, outside it.
        let edge = f.cover(&shape, [100.0, 23.0]);
        assert_eq!((edge.picture, edge.border), (0.0, 1.0));
        let inside = Frame { border_place: BorderPlace::Inside, ..f }.cover(&shape, [100.0, 27.0]);
        assert_eq!((inside.picture, inside.border), (1.0, 1.0));
        // Far off, nothing; the shadow fades out beyond the border.
        let far = f.cover(&shape, [100.0, 0.0]);
        assert_eq!((far.picture, far.border), (0.0, 0.0));
        assert!(far.shadow < 1e-3, "{far:?}");
        let soft = Frame { shadow_softness: 20.0, ..f };
        let near = soft.cover(&shape, [100.0, 20.0]);
        assert!(near.shadow > 0.05 && near.shadow < soft.shadow_opacity, "{near:?}");
        assert!(Frame::default().is_plain() && !f.is_plain());
        assert!((erf(0.5) - 0.5205).abs() < 3e-4 && (erf(-1.0) + 0.8427).abs() < 3e-4);
    }
}

/// The homography taking the four points `from` to the four points `to` (row-major 3x3,
/// h[8] = 1), or None if they are degenerate.
pub fn homography(from: [[f64; 2]; 4], to: [[f64; 2]; 4]) -> Option<[f64; 9]> {
    // Eight equations in h0..h7: x' (h6 x + h7 y + 1) = h0 x + h1 y + h2, likewise y'.
    let mut a = [[0.0f64; 9]; 8];
    for i in 0..4 {
        let ([x, y], [u, v]) = (from[i], to[i]);
        a[2 * i] = [x, y, 1.0, 0.0, 0.0, 0.0, -u * x, -u * y, u];
        a[2 * i + 1] = [0.0, 0.0, 0.0, x, y, 1.0, -v * x, -v * y, v];
    }
    // Gaussian elimination with partial pivoting.
    for c in 0..8 {
        let p = (c..8).max_by(|&i, &j| a[i][c].abs().total_cmp(&a[j][c].abs()))?;
        if a[p][c].abs() < 1e-12 {
            return None;
        }
        a.swap(c, p);
        for r in 0..8 {
            if r != c {
                let f = a[r][c] / a[c][c];
                for k in c..9 {
                    a[r][k] -= f * a[c][k];
                }
            }
        }
    }
    let h: Vec<f64> = (0..8).map(|i| a[i][8] / a[i][i]).collect();
    Some([h[0], h[1], h[2], h[3], h[4], h[5], h[6], h[7], 1.0])
}

#[cfg(test)]
mod corner_tests {
    use super::*;

    #[test]
    fn a_homography_takes_the_corners_where_asked() {
        let from = [[0.0, 0.0], [100.0, 0.0], [100.0, 50.0], [0.0, 50.0]];
        let to = [[10.0, 5.0], [90.0, 20.0], [80.0, 60.0], [5.0, 45.0]];
        let h = homography(from, to).unwrap();
        for (p, q) in from.iter().zip(to) {
            let w = h[6] * p[0] + h[7] * p[1] + h[8];
            let (x, y) = ((h[0] * p[0] + h[1] * p[1] + h[2]) / w, (h[3] * p[0] + h[4] * p[1] + h[5]) / w);
            assert!((x - q[0]).abs() < 1e-9 && (y - q[1]).abs() < 1e-9);
        }
        assert!(homography([[0.0, 0.0]; 4], to).is_none());
    }
}
