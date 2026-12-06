//! ACES: the AP0 and AP1 primaries, the ACEScct and ACEScc curves, and the ACES 1 output
//! transform (the RRT and the ODTs for ordinary video) forward and backward, after the
//! Academy's CTL (aces-dev 1.3). `tests/aces_reference.rs` holds each of these to what
//! OpenColorIO's ACES configuration gives.
//!
//! Scene light is linear, 0.18 mid gray, on AP0 (ACES2065-1) or AP1 (ACEScg); the
//! working values of an ACES project are ACEScct, AP1's light on a log curve. What a
//! display shows is 0 to 1 on the display's own curve.

use crate::spaces::{Gamut, Mat3, inverse, mul, mul_vec, npm};

type V3 = [f64; 3];

/// The ACES white point (near D60).
pub const WHITE: [f64; 2] = [0.32168, 0.33767];
pub const AP0: [[f64; 2]; 3] = [[0.7347, 0.2653], [0.0, 1.0], [0.0001, -0.0770]];
pub const AP1: [[f64; 2]; 3] = [[0.713, 0.293], [0.165, 0.830], [0.128, 0.044]];

pub fn ap0_to_xyz() -> Mat3 {
    npm(AP0, WHITE)
}

pub fn ap1_to_xyz() -> Mat3 {
    npm(AP1, WHITE)
}

pub fn ap0_to_ap1() -> Mat3 {
    mul(&inverse(&ap1_to_xyz()), &ap0_to_xyz())
}

pub fn ap1_to_ap0() -> Mat3 {
    inverse(&ap0_to_ap1())
}

/// The Bradford adaptation of XYZ from white `from` to white `to` (each x, y).
pub fn bradford(from: [f64; 2], to: [f64; 2]) -> Mat3 {
    const CONE: Mat3 = [[0.8951, 0.2664, -0.1614], [-0.7502, 1.7135, 0.0367], [0.0389, -0.0685, 1.0296]];
    adaptation(&CONE, from, to)
}

/// The CAT02 adaptation of XYZ from white `from` to white `to`.
pub fn cat02(from: [f64; 2], to: [f64; 2]) -> Mat3 {
    const CONE: Mat3 = [[0.7328, 0.4296, -0.1624], [-0.7036, 1.6975, 0.0061], [0.0030, 0.0136, 0.9834]];
    adaptation(&CONE, from, to)
}

fn adaptation(cone: &Mat3, from: [f64; 2], to: [f64; 2]) -> Mat3 {
    let xyz = |w: [f64; 2]| [w[0] / w[1], 1.0, (1.0 - w[0] - w[1]) / w[1]];
    let (a, b) = (mul_vec(cone, xyz(from)), mul_vec(cone, xyz(to)));
    let scale = [[b[0] / a[0], 0.0, 0.0], [0.0, b[1] / a[1], 0.0], [0.0, 0.0, b[2] / a[2]]];
    mul(&inverse(cone), &mul(&scale, cone))
}

/// Linear light on `gamut`'s primaries to linear AP1, white to white: adapted as the
/// camera's maker does in its own conversion to ACES (Sony, ARRI and Blackmagic by
/// CAT02), else by Bradford, ACES's own.
pub fn gamut_to_ap1(gamut: Gamut) -> Mat3 {
    use crate::spaces::D65;
    let to_ap1 = inverse(&ap1_to_xyz());
    match gamut {
        Gamut::Ap0 | Gamut::Ap1 => mul(&to_ap1, &npm(gamut.primaries(), WHITE)),
        Gamut::SGamut3 | Gamut::SGamut3Cine | Gamut::Awg3 | Gamut::Awg4 | Gamut::BmdWideGamut => mul(&to_ap1, &mul(&cat02(D65, WHITE), &npm(gamut.primaries(), D65))),
        _ => mul(&to_ap1, &mul(&bradford(D65, WHITE), &npm(gamut.primaries(), D65))),
    }
}

/// Linear AP1 to linear light on `gamut`'s primaries.
pub fn ap1_to_gamut(gamut: Gamut) -> Mat3 {
    inverse(&gamut_to_ap1(gamut))
}

/// Linear AP1 as ACEScct.
pub fn cct_encode(lin: f64) -> f64 {
    if lin <= 0.007_812_5 { 10.540_237_741_654_5 * lin + 0.072_905_534_195_835_5 } else { (lin.log2() + 9.72) / 17.52 }
}

pub fn cct_decode(v: f64) -> f64 {
    if v > 0.155_251_141_552_511 { 2f64.powf(v * 17.52 - 9.72) } else { (v - 0.072_905_534_195_835_5) / 10.540_237_741_654_5 }
}

/// Linear AP1 as ACEScc.
pub fn cc_encode(lin: f64) -> f64 {
    if lin <= 0.0 {
        (-16.0 + 9.72) / 17.52
    } else if lin < 2f64.powi(-15) {
        ((2f64.powi(-16) + lin * 0.5).log2() + 9.72) / 17.52
    } else {
        (lin.log2() + 9.72) / 17.52
    }
}

pub fn cc_decode(v: f64) -> f64 {
    if v < (9.72 - 15.0) / 17.52 { (2f64.powf(v * 17.52 - 9.72) - 2f64.powi(-16)) * 2.0 } else { 2f64.powf(v * 17.52 - 9.72) }
}

// The RRT's sweeteners.
const GLOW_GAIN: f64 = 0.05;
const GLOW_MID: f64 = 0.08;
const RED_SCALE: f64 = 0.82;
const RED_PIVOT: f64 = 0.03;
const RED_HUE: f64 = 0.0;
const RED_WIDTH: f64 = 135.0;
const RRT_SAT: f64 = 0.96;
const ODT_SAT: f64 = 0.93;
const DIM_SURROUND_GAMMA: f64 = 0.9811;
const CINEMA_WHITE: f64 = 48.0;
const CINEMA_BLACK: f64 = 0.02;
const TINY: f64 = 1e-10;

fn saturation(c: V3) -> f64 {
    let (mx, mn) = (c[0].max(c[1]).max(c[2]), c[0].min(c[1]).min(c[2]));
    (mx.max(TINY) - mn.max(TINY)) / mx.max(1e-2)
}

/// A luminance that grows with saturation.
fn yc(c: V3) -> f64 {
    let [r, g, b] = c;
    let chroma = (b * (b - g) + g * (g - r) + r * (r - b)).max(0.0).sqrt();
    (b + g + r + 1.75 * chroma) / 3.0
}

fn hue(c: V3) -> f64 {
    let [r, g, b] = c;
    if r == g && g == b {
        return 0.0;
    }
    let h = (3f64.sqrt() * (g - b)).atan2(2.0 * r - g - b).to_degrees();
    if h < 0.0 { h + 360.0 } else { h }
}

fn center_hue(h: f64, center: f64) -> f64 {
    let c = h - center;
    if c < -180.0 {
        c + 360.0
    } else if c > 180.0 {
        c - 360.0
    } else {
        c
    }
}

fn sigmoid_shaper(x: f64) -> f64 {
    let t = (1.0 - (x / 2.0).abs()).max(0.0);
    (1.0 + x.signum() * (1.0 - t * t)) / 2.0
}

fn cubic_basis_shaper(x: f64, w: f64) -> f64 {
    const M: [[f64; 4]; 4] = [[-1.0 / 6.0, 3.0 / 6.0, -3.0 / 6.0, 1.0 / 6.0], [3.0 / 6.0, -6.0 / 6.0, 3.0 / 6.0, 0.0], [-3.0 / 6.0, 0.0, 3.0 / 6.0, 0.0], [1.0 / 6.0, 4.0 / 6.0, 1.0 / 6.0, 0.0]];
    let (lo, hi) = (-w / 2.0, w / 2.0);
    if x <= lo || x >= hi {
        return 0.0;
    }
    let k = (x - lo) * 4.0 / w;
    let j = k as usize;
    let t = k - j as f64;
    let mono = [t * t * t, t * t, t, 1.0];
    let col = 3 - j.min(3);
    (0..4).map(|i| mono[i] * M[i][col]).sum::<f64>() * 1.5
}

fn glow_fwd(yc: f64, gain: f64, mid: f64) -> f64 {
    if yc <= 2.0 / 3.0 * mid {
        gain
    } else if yc >= 2.0 * mid {
        0.0
    } else {
        gain * (mid / yc - 0.5)
    }
}

fn glow_inv(yc: f64, gain: f64, mid: f64) -> f64 {
    if yc <= (1.0 + gain) * 2.0 / 3.0 * mid {
        -gain / (1.0 + gain)
    } else if yc >= 2.0 * mid {
        0.0
    } else {
        gain * (mid / yc - 0.5) / (gain / 2.0 - 1.0)
    }
}

/// A tone curve of the CTL's segmented splines: quadratic B-spline pieces in log-log,
/// `low` below the middle point and `high` above it.
struct Spline {
    low: Vec<f64>,
    high: Vec<f64>,
    min: (f64, f64),
    mid: (f64, f64),
    max: (f64, f64),
    slope_low: f64,
    slope_high: f64,
}

const SPLINE_M: [[f64; 3]; 3] = [[0.5, -1.0, 0.5], [-1.0, 1.0, 0.0], [0.5, 0.5, 0.0]];

impl Spline {
    fn piece(cf: &[f64], j: usize) -> [f64; 3] {
        let c = [cf[j], cf[j + 1], cf[j + 2]];
        std::array::from_fn(|i| SPLINE_M[i][0] * c[0] + SPLINE_M[i][1] * c[1] + SPLINE_M[i][2] * c[2])
    }

    fn fwd(&self, x: f64) -> f64 {
        let lx = x.max(f64::from(f32::MIN_POSITIVE)).log10();
        let (x0, x1, x2) = (self.min.0.log10(), self.mid.0.log10(), self.max.0.log10());
        let seg = |cf: &[f64], from: f64, to: f64| {
            let knots = cf.len() - 2;
            let k = (knots - 1) as f64 * (lx - from) / (to - from);
            let j = (k as usize).min(knots - 2);
            let t = k - j as f64;
            let p = Self::piece(cf, j);
            p[0] * t * t + p[1] * t + p[2]
        };
        let ly = if lx <= x0 {
            lx * self.slope_low + (self.min.1.log10() - self.slope_low * x0)
        } else if lx < x1 {
            seg(&self.low, x0, x1)
        } else if lx < x2 {
            seg(&self.high, x1, x2)
        } else {
            lx * self.slope_high + (self.max.1.log10() - self.slope_high * x2)
        };
        10f64.powf(ly)
    }

    fn rev(&self, y: f64) -> f64 {
        let ly = y.max(TINY).log10();
        let (x0, x1, x2) = (self.min.0.log10(), self.mid.0.log10(), self.max.0.log10());
        let seg = |cf: &[f64], from: f64, to: f64| {
            let knots = cf.len() - 2;
            let inc = (to - from) / (knots - 1) as f64;
            let knot_y = |i: usize| (cf[i] + cf[i + 1]) / 2.0;
            let j = (0..knots - 1).find(|&j| ly > knot_y(j) && ly <= knot_y(j + 1)).unwrap_or(if ly <= knot_y(0) { 0 } else { knots - 2 });
            let p = Self::piece(cf, j);
            let (a, b, c) = (p[0], p[1], p[2] - ly);
            let d = (b * b - 4.0 * a * c).max(0.0).sqrt();
            let t = 2.0 * c / (-d - b);
            from + (t + j as f64) * inc
        };
        let lx = if ly <= self.min.1.log10() {
            x0
        } else if ly <= self.mid.1.log10() {
            seg(&self.low, x0, x1)
        } else if ly < self.max.1.log10() {
            seg(&self.high, x1, x2)
        } else {
            x2
        };
        10f64.powf(lx)
    }
}

fn rrt_spline() -> &'static Spline {
    static S: std::sync::OnceLock<Spline> = std::sync::OnceLock::new();
    S.get_or_init(|| Spline {
        low: vec![-4.0, -4.0, -3.157_376_577_3, -0.485_249_995_8, 1.847_732_470_6, 1.847_732_470_6],
        high: vec![-0.718_548_242_5, 2.081_030_717_2, 3.668_124_123_7, 4.0, 4.0, 4.0],
        min: (0.18 * 0.000_030_517_578_125, 0.0001),
        mid: (0.18, 4.8),
        max: (0.18 * 262_144.0, 10_000.0),
        slope_low: 0.0,
        slope_high: 0.0,
    })
}

/// The single-stage tone scale of the HDR output transforms, from scene light to a
/// display of `min` to `max` cd/m² whose mid gray is at `mid`.
fn ssts(min: f64, mid: f64, max: f64) -> Spline {
    const MID_SLOPE: f64 = 1.55;
    let between = |x: f64, (x0, y0): (f64, f64), (x1, y1): (f64, f64)| y0 + (y1 - y0) * ((x - x0) / (x1 - x0)).clamp(0.0, 1.0);
    let make = |shift: f64| {
        let lo = 0.18 * 2f64.powf(between(min.log10(), (0.0001f64.log10(), -15.0), (0.02f64.log10(), -6.5)));
        let hi = 0.18 * 2f64.powf(between(max.log10(), (48f64.log10(), 6.5), (10_000f64.log10(), 18.0)));
        let (lx, mx, hx) = (lo.log10(), 0.18f64.log10(), hi.log10());
        let (ly, my, hy) = (min.log10(), 4.8f64.log10(), max.log10());
        let (kl, kh) = ((mx - lx) / 3.0, (hx - mx) / 3.0);
        let bend_low = between((lo / 0.18).log2(), (-15.0, 0.18), (-6.5, 0.35));
        let bend_high = between((hi / 0.18).log2(), (6.5, 0.89), (18.0, 0.90));
        let low = vec![ly, ly, ly + bend_low * (my - ly), MID_SLOPE * (mx - 0.5 * kl) + (my - MID_SLOPE * mx), MID_SLOPE * (mx + 0.5 * kl) + (my - MID_SLOPE * mx), 0.0];
        let high = vec![MID_SLOPE * (mx - 0.5 * kh) + (my - MID_SLOPE * mx), MID_SLOPE * (mx + 0.5 * kh) + (my - MID_SLOPE * mx), my + bend_high * (hy - my), hy, hy, 0.0];
        let moved = |x: f64| 2f64.powf(x.log2() - shift);
        Spline { low, high, min: (moved(lo), min), mid: (moved(0.18), 4.8), max: (moved(hi), max), slope_low: 0.0, slope_high: 0.0 }
    };
    let plain = make(0.0);
    make(plain.rev(mid).log2() - 0.18f64.log2())
}

fn odt_spline() -> &'static Spline {
    static S: std::sync::OnceLock<Spline> = std::sync::OnceLock::new();
    S.get_or_init(|| {
        let r = rrt_spline();
        Spline {
            low: vec![-1.698_970_004_3, -1.698_970_004_3, -1.4779, -1.2291, -0.8648, -0.4480, 0.005_18, 0.451_108_033_4, 0.911_374_441_4, 0.911_374_441_4],
            high: vec![0.515_438_696_5, 0.847_043_778_3, 1.1358, 1.3802, 1.5197, 1.5985, 1.6467, 1.674_609_135_7, 1.687_873_339, 1.687_873_339],
            min: (r.fwd(0.18 * 2f64.powf(-6.5)), CINEMA_BLACK),
            mid: (r.fwd(0.18), 4.8),
            max: (r.fwd(0.18 * 2f64.powf(6.5)), CINEMA_WHITE),
            slope_low: 0.0,
            slope_high: 0.04,
        }
    })
}

fn ap1_luma() -> V3 {
    ap1_to_xyz()[1]
}

fn saturate(c: V3, sat: f64) -> V3 {
    let l = ap1_luma();
    let y = l[0] * c[0] + l[1] * c[1] + l[2] * c[2];
    c.map(|v| sat * v + (1.0 - sat) * y)
}

/// The RRT's sweeteners: scene light (ACES2065-1) with its glow, red and saturation
/// changes, on AP1, before a tone curve.
fn sweetened(aces: V3) -> V3 {
    let mut c = aces;
    let sat = saturation(c);
    let s = sigmoid_shaper((sat - 0.4) / 0.2);
    let glow = 1.0 + glow_fwd(yc(c), GLOW_GAIN * s, GLOW_MID);
    c = c.map(|v| v * glow);
    let w = cubic_basis_shaper(center_hue(hue(c), RED_HUE), RED_WIDTH);
    c[0] += w * sat * (RED_PIVOT - c[0]) * (1.0 - RED_SCALE);
    c = c.map(|v| v.max(0.0));
    let pre = mul_vec(&ap0_to_ap1(), c).map(|v| v.max(0.0));
    saturate(pre, RRT_SAT)
}

/// `sweetened` backward.
fn unsweetened(pre: V3) -> V3 {
    let l = ap1_luma();
    let m: Mat3 = std::array::from_fn(|i| std::array::from_fn(|j| (1.0 - RRT_SAT) * l[j] + if i == j { RRT_SAT } else { 0.0 }));
    let pre = mul_vec(&inverse(&m), pre);
    let mut c = mul_vec(&ap1_to_ap0(), pre.map(|v| v.max(0.0))).map(|v| v.max(0.0));
    let h = center_hue(hue(c), RED_HUE);
    let w = cubic_basis_shaper(h, RED_WIDTH);
    let min_chan = if h < 0.0 { c[1] } else { c[2] };
    let a = w * (1.0 - RED_SCALE) - 1.0;
    let b = c[0] - w * (RED_PIVOT + min_chan) * (1.0 - RED_SCALE);
    let k = w * RED_PIVOT * min_chan * (1.0 - RED_SCALE);
    c[0] = (-b - (b * b - 4.0 * a * k).max(0.0).sqrt()) / (2.0 * a);
    let sat = saturation(c);
    let s = sigmoid_shaper((sat - 0.4) / 0.2);
    let glow = 1.0 + glow_inv(yc(c), GLOW_GAIN * s, GLOW_MID);
    c.map(|v| v * glow)
}

/// The Reference Rendering Transform: scene light (ACES2065-1) to the light of an ideal
/// output (OCES, AP0).
pub fn rrt(aces: V3) -> V3 {
    mul_vec(&ap1_to_ap0(), sweetened(aces).map(|v| rrt_spline().fwd(v)))
}

/// `rrt` backward.
pub fn rrt_inverse(oces: V3) -> V3 {
    unsweetened(mul_vec(&ap0_to_ap1(), oces).map(|v| rrt_spline().rev(v)))
}

fn surround(xyz: V3, gamma: f64) -> V3 {
    let y = xyz[1].max(0.0);
    if y <= 0.0 {
        return xyz;
    }
    let k = y.powf(gamma) / y;
    xyz.map(|v| v * k)
}

/// The ODT for ordinary video (100 cd/m², a dim room): the ideal output's light to
/// linear display light, 0 to 1, on `display`'s primaries (white D65).
pub fn odt_video(oces: V3, display: Gamut) -> V3 {
    odt_video_open(oces, display).map(|v| v.clamp(0.0, 1.0))
}

/// `odt_video` before what the display cannot show is cut off: below 0 and above 1 for
/// colors outside its primaries or brighter than its white. A table of the transform
/// holds these, which run on smoothly where the cut-off turns sharply.
pub fn odt_video_open(oces: V3, display: Gamut) -> V3 {
    let pre = mul_vec(&ap0_to_ap1(), oces);
    let post = pre.map(|v| odt_spline().fwd(v));
    let mut lin = post.map(|v| (v - CINEMA_BLACK) / (CINEMA_WHITE - CINEMA_BLACK));
    lin = mul_vec(&inverse(&ap1_to_xyz()), surround(mul_vec(&ap1_to_xyz(), lin), DIM_SURROUND_GAMMA));
    lin = saturate(lin, ODT_SAT);
    let xyz = mul_vec(&bradford(WHITE, crate::spaces::D65), mul_vec(&ap1_to_xyz(), lin));
    mul_vec(&inverse(&display.to_xyz()), xyz)
}

/// `odt_video` backward.
pub fn odt_video_inverse(lin: V3, display: Gamut) -> V3 {
    let xyz = mul_vec(&bradford(crate::spaces::D65, WHITE), mul_vec(&display.to_xyz(), lin));
    let mut c = mul_vec(&inverse(&ap1_to_xyz()), xyz);
    let l = ap1_luma();
    let m: Mat3 = std::array::from_fn(|i| std::array::from_fn(|j| (1.0 - ODT_SAT) * l[j] + if i == j { ODT_SAT } else { 0.0 }));
    c = mul_vec(&inverse(&m), c);
    c = mul_vec(&inverse(&ap1_to_xyz()), surround(mul_vec(&ap1_to_xyz(), c), 1.0 / DIM_SURROUND_GAMMA));
    let post = c.map(|v| v * (CINEMA_WHITE - CINEMA_BLACK) + CINEMA_BLACK);
    let pre = post.map(|v| odt_spline().rev(v));
    mul_vec(&ap1_to_ap0(), pre)
}

/// An HDR display the output transform is made for: its darkest, mid gray and brightest
/// in cd/m². The picture is kept inside `limit`'s primaries.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct Hdr {
    pub min: f64,
    pub mid: f64,
    pub max: f64,
    pub limit: Gamut,
}

impl Hdr {
    /// ACES 1.1's HDR video of 1000 cd/m², kept inside Rec. 2020.
    pub const VIDEO_1000: Hdr = Hdr { min: 0.0001, mid: 15.0, max: 1000.0, limit: Gamut::Bt2020 };

    fn curve(&self) -> std::sync::Arc<Spline> {
        type Made = std::sync::Mutex<Vec<(Hdr, std::sync::Arc<Spline>)>>;
        static MADE: std::sync::OnceLock<Made> = std::sync::OnceLock::new();
        let mut made = MADE.get_or_init(Default::default).lock().unwrap_or_else(|e| e.into_inner());
        if let Some((_, s)) = made.iter().find(|(h, _)| h == self) {
            return s.clone();
        }
        let s = std::sync::Arc::new(ssts(self.min, self.mid, self.max));
        made.push((*self, s.clone()));
        s
    }
}

/// The HDR output transform: scene light (ACES2065-1) to the light of display `hdr` in
/// cd/m², on `display`'s primaries (white D65).
pub fn output_hdr(aces: V3, hdr: Hdr, display: Gamut) -> V3 {
    let curve = hdr.curve();
    let post = sweetened(aces).map(|v| curve.fwd(v));
    let lin = post.map(|v| (v - hdr.min) / (hdr.max - hdr.min));
    // Kept inside the limiting primaries before the white is adapted, as the CTL does.
    let xyz = mul_vec(&ap1_to_xyz(), lin);
    let own = npm(hdr.limit.primaries(), crate::spaces::D65);
    let inside = mul_vec(&inverse(&own), xyz).map(|v| v.clamp(0.0, 1.0));
    let xyz = mul_vec(&bradford(WHITE, crate::spaces::D65), mul_vec(&own, inside));
    mul_vec(&inverse(&display.to_xyz()), xyz).map(|v| v.max(0.0) * hdr.max)
}

/// `output_hdr` backward.
pub fn output_hdr_inverse(nits: V3, hdr: Hdr, display: Gamut) -> V3 {
    let curve = hdr.curve();
    let lin = nits.map(|v| v.max(0.0) / hdr.max);
    let xyz = mul_vec(&bradford(crate::spaces::D65, WHITE), mul_vec(&display.to_xyz(), lin));
    let post = mul_vec(&inverse(&ap1_to_xyz()), xyz).map(|v| v * (hdr.max - hdr.min) + hdr.min);
    unsweetened(post.map(|v| curve.rev(v)))
}

/// The curve of an ordinary video display (BT.1886, gamma 2.4) or of sRGB.
#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash)]
pub enum DisplayCurve {
    Bt1886,
    Srgb,
}

impl DisplayCurve {
    fn encode(self, l: f64) -> f64 {
        match self {
            DisplayCurve::Bt1886 => l.max(0.0).powf(1.0 / 2.4),
            DisplayCurve::Srgb => crate::linear_to_srgb(l.max(0.0) as f32) as f64,
        }
    }

    fn decode(self, v: f64) -> f64 {
        match self {
            DisplayCurve::Bt1886 => v.max(0.0).powf(2.4),
            DisplayCurve::Srgb => crate::srgb_to_linear(v.max(0.0) as f32) as f64,
        }
    }
}

/// ACEScct to what an ordinary video display of `display`'s primaries is sent (0 to 1).
pub fn cct_to_video(cct: [f32; 3], display: Gamut, curve: DisplayCurve) -> [f32; 3] {
    let ap1 = cct.map(|v| cct_decode(v as f64));
    odt_video(rrt(mul_vec(&ap1_to_ap0(), ap1)), display).map(|v| curve.encode(v) as f32)
}

/// ACEScct as the linear light of an ordinary video display of `display`'s primaries,
/// not cut off at what it can show (`odt_video_open`).
pub fn cct_to_video_light(cct: [f32; 3], display: Gamut) -> [f32; 3] {
    let ap1 = cct.map(|v| cct_decode(v as f64));
    odt_video_open(rrt(mul_vec(&ap1_to_ap0(), ap1)), display).map(|v| v as f32)
}

/// What an ordinary video display shows (0 to 1) as the ACEScct that shows the same
/// through `cct_to_video`.
pub fn video_to_cct(v: [f32; 3], display: Gamut, curve: DisplayCurve) -> [f32; 3] {
    let back = |v: [f32; 3]| {
        let lin = v.map(|x| curve.decode((x as f64).clamp(0.0, 1.0)));
        let aces = rrt_inverse(odt_video_inverse(lin, display));
        mul_vec(&ap0_to_ap1(), aces).map(|x| cct_encode(x) as f32)
    };
    // The CTL's inverse is a little off for saturated reds (the red modifier is undone
    // from the color it gave, not the one it was given): aimed again by what comes back.
    let mut aim = v;
    for _ in 0..3 {
        let got = cct_to_video(back(aim), display, curve);
        aim = std::array::from_fn(|k| (aim[k] + v[k] - got[k]).clamp(0.0, 1.0));
    }
    back(aim)
}

/// What an ACES picture is made into for a screen or a file.
#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash)]
pub enum Output {
    /// Rec. 709 video (BT.1886).
    Rec709,
    /// sRGB, for a computer's screen.
    Srgb,
    /// Rec. 2100 PQ, 1000 cd/m².
    Pq1000,
    /// Rec. 2100 HLG, for a display of 1000 cd/m².
    Hlg1000,
}

/// ACEScct to `output`'s signal, 0 to 1.
pub fn cct_to_output(cct: [f32; 3], output: Output) -> [f32; 3] {
    let hdr = |cct: [f32; 3]| output_hdr(mul_vec(&ap1_to_ap0(), cct.map(|v| cct_decode(v as f64))), Hdr::VIDEO_1000, Gamut::Bt2020);
    match output {
        Output::Rec709 => cct_to_video(cct, Gamut::Bt709, DisplayCurve::Bt1886),
        Output::Srgb => cct_to_video(cct, Gamut::Bt709, DisplayCurve::Srgb),
        Output::Pq1000 => hdr(cct).map(|n| crate::pq_inverse_eotf((n / 10_000.0) as f32)),
        Output::Hlg1000 => {
            // Display light back to the scene's (BT.2100's inverse OOTF, gamma 1.2).
            let d = hdr(cct).map(|n| (n / 1000.0).clamp(0.0, 1.0));
            let l = Gamut::Bt2020.luma();
            let y = (l[0] * d[0] + l[1] * d[1] + l[2] * d[2]).max(1e-9);
            let g = y.powf(-1.0 / 6.0);
            d.map(|v| crate::hlg_oetf((v * g).clamp(0.0, 1.0) as f32))
        }
    }
}

/// A picture of `space`, as its decoder gives it (0 to 1 over `range`), as ACEScct.
/// A camera's log and linear files are scene light, taken as it is; what was made for a
/// display (Rec. 709, sRGB, PQ, HLG) goes backward through the output transform, so it
/// is shown again as it was.
pub fn space_to_cct(space: crate::ColorSpace, range: crate::Range) -> impl Fn([f32; 3]) -> [f32; 3] {
    use crate::spaces::Curve;
    let curve = space.curve();
    let gamut = space.gamut();
    let to_ap1 = gamut_to_ap1(gamut);
    let from_aces = |aces: V3| mul_vec(&ap0_to_ap1(), aces).map(|x| cct_encode(x) as f32);
    let pq = move |v: [f32; 3]| from_aces(output_hdr_inverse(v.map(|x| crate::pq_eotf(x.clamp(0.0, 1.0)) as f64 * 10_000.0), Hdr::VIDEO_1000, gamut));
    let hlg = move |v: [f32; 3]| {
        let s = v.map(|x| crate::hlg_inverse_oetf(x.clamp(0.0, 1.0)) as f64);
        let l = Gamut::Bt2020.luma();
        let y = (l[0] * s[0] + l[1] * s[1] + l[2] * s[2]).max(0.0);
        let g = 1000.0 * y.powf(0.2);
        from_aces(output_hdr_inverse(s.map(|x| x * g), Hdr::VIDEO_1000, gamut))
    };
    // As `video_to_cct`: aimed again by what comes back, where the picture is on the
    // display's own primaries (else there is no output to come back through).
    let aimed = move |v: [f32; 3], back: &dyn Fn([f32; 3]) -> [f32; 3], out: Output| {
        if gamut != Gamut::Bt2020 {
            return back(v);
        }
        let mut aim = v;
        for _ in 0..3 {
            let got = cct_to_output(back(aim), out);
            aim = std::array::from_fn(|k| (aim[k] + v[k] - got[k]).clamp(0.0, 1.0));
        }
        back(aim)
    };
    move |v: [f32; 3]| match curve {
        Curve::Sdr => video_to_cct(v, gamut, DisplayCurve::Bt1886),
        Curve::Srgb => video_to_cct(v, gamut, DisplayCurve::Srgb),
        Curve::Linear | Curve::Log(_) => {
            let lin = v.map(|x| crate::transform::decode_channel(x as f64, curve, range));
            mul_vec(&to_ap1, lin).map(|x| cct_encode(x) as f32)
        }
        Curve::Pq => aimed(v, &pq, Output::Pq1000),
        Curve::Hlg => aimed(v, &hlg, Output::Hlg1000),
    }
}

/// WGSL for the output transform, worked out for each pixel where a table of it is too
/// coarse (a color near the edge of what a display shows): `aces_rec709(cct)` gives
/// ACEScct as Rec. 709 video, as `cct_to_output` does. Written from this module's own
/// numbers.
pub fn wgsl() -> String {
    use std::fmt::Write;
    let f = |v: f64| format!("{v:e}");
    let v3 = |v: V3| format!("vec3<f32>({}, {}, {})", f(v[0]), f(v[1]), f(v[2]));
    // A matrix as its rows, to dot with.
    let rows = |name: &str, m: &Mat3| (0..3).map(|i| format!("const {name}{i}: vec3<f32> = {};\n", v3(m[i]))).collect::<String>();
    let mut s = String::new();
    s += &rows("ACES_AP1_AP0_", &ap1_to_ap0());
    s += &rows("ACES_AP0_AP1_", &ap0_to_ap1());
    s += &rows("ACES_AP1_XYZ_", &ap1_to_xyz());
    s += &rows("ACES_XYZ_AP1_", &inverse(&ap1_to_xyz()));
    s += &rows("ACES_XYZ_709_", &mul(&inverse(&Gamut::Bt709.to_xyz()), &bradford(WHITE, crate::spaces::D65)));
    let _ = writeln!(s, "const ACES_LUMA: vec3<f32> = {};", v3(ap1_luma()));
    // A tone curve, its pieces written out (no arrays: see blit.wgsl's quad_corner).
    let spline = |s: &mut String, name: &str, sp: &Spline| {
        let (x0, x1, x2) = (sp.min.0.log10(), sp.mid.0.log10(), sp.max.0.log10());
        let _ = writeln!(s, "fn {name}(x: f32) -> f32 {{\n    let lx = log2(max(x, 1.1754944e-38)) * 0.30102999566;\n    var ly = 0.0;");
        let _ = writeln!(s, "    if (lx <= {}) {{\n        ly = lx * {} + {};", f(x0), f(sp.slope_low), f(sp.min.1.log10() - sp.slope_low * x0));
        for (cf, from, to, last) in [(&sp.low, x0, x1, false), (&sp.high, x1, x2, true)] {
            let knots = cf.len() - 2;
            let _ = writeln!(s, "    }} else if (lx < {}) {{\n        let k = {} * (lx - {});", f(to), f((knots - 1) as f64 / (to - from)), f(from));
            for j in 0..knots - 1 {
                let p = Spline::piece(cf, j);
                let cond = if j == knots - 2 { " else {".to_string() } else { format!("{}if (k < {}.0) {{", if j == 0 { "" } else { " else " }, j + 1) };
                let _ = write!(s, "{}{cond}\n            let t = k - {j}.0;\n            ly = ({} * t + {}) * t + {};\n        }}", if j == 0 { "        " } else { "" }, f(p[0]), f(p[1]), f(p[2]));
            }
            s.push('\n');
            let _ = last;
        }
        let _ = writeln!(s, "    }} else {{\n        ly = lx * {} + {};\n    }}\n    return exp2(ly * 3.32192809489);\n}}", f(sp.slope_high), f(sp.max.1.log10() - sp.slope_high * x2));
    };
    spline(&mut s, "aces_rrt_curve", rrt_spline());
    spline(&mut s, "aces_odt_curve", odt_spline());
    let _ = write!(
        s,
        r#"
fn aces_dot3(a0: vec3<f32>, a1: vec3<f32>, a2: vec3<f32>, v: vec3<f32>) -> vec3<f32> {{
    return vec3(dot(a0, v), dot(a1, v), dot(a2, v));
}}

// The red modifier's weight by hue (degrees from red), a cubic B-spline bump.
fn aces_red_weight(h: f32) -> f32 {{
    let w = {red_width};
    if (h <= -w / 2.0 || h >= w / 2.0) {{
        return 0.0;
    }}
    let k = (h + w / 2.0) * 4.0 / w;
    let j = min(u32(k), 3u);
    let t = k - f32(j);
    let m = vec4(t * t * t, t * t, t, 1.0);
    var c = vec4(1.0, 0.0, 0.0, 0.0) / 6.0;
    if (j == 0u) {{
        c = vec4(1.0, 0.0, 0.0, 0.0) / 6.0;
    }} else if (j == 1u) {{
        c = vec4(-3.0, 3.0, 3.0, 1.0) / 6.0;
    }} else if (j == 2u) {{
        c = vec4(3.0, -6.0, 0.0, 4.0) / 6.0;
    }} else {{
        c = vec4(-1.0, 3.0, -3.0, 1.0) / 6.0;
    }}
    return dot(m, c) * 1.5;
}}

// ACEScct as Rec. 709 video (BT.1886): the RRT and the 100 cd/m² dim-surround ODT.
fn aces_rec709(cct: vec3<f32>) -> vec3<f32> {{
    let ap1 = select((cct - 0.072905534) / 10.540238, exp2(cct * 17.52 - 9.72), cct > vec3(0.15525114));
    var c = aces_dot3(ACES_AP1_AP0_0, ACES_AP1_AP0_1, ACES_AP1_AP0_2, ap1);
    // Glow.
    let mx = max(c.x, max(c.y, c.z));
    let mn = min(c.x, min(c.y, c.z));
    let sat = (max(mx, 1e-10) - max(mn, 1e-10)) / max(mx, 1e-2);
    let sx = (sat - 0.4) / 0.2;
    let st = max(1.0 - abs(sx / 2.0), 0.0);
    let shaped = (1.0 + sign(sx) * (1.0 - st * st)) / 2.0;
    let chroma = sqrt(max(c.z * (c.z - c.y) + c.y * (c.y - c.x) + c.x * (c.x - c.z), 0.0));
    let yc = (c.x + c.y + c.z + 1.75 * chroma) / 3.0;
    let gain = {glow_gain} * shaped;
    var glow = 0.0;
    if (yc <= 2.0 / 3.0 * {glow_mid}) {{
        glow = gain;
    }} else if (yc < 2.0 * {glow_mid}) {{
        glow = gain * ({glow_mid} / yc - 0.5);
    }}
    c = c * (1.0 + glow);
    // Reds.
    var hue = 0.0;
    if (!(c.x == c.y && c.y == c.z)) {{
        hue = degrees(atan2(1.7320508 * (c.y - c.z), 2.0 * c.x - c.y - c.z));
    }}
    let w = aces_red_weight(hue);
    c.x = c.x + w * sat * ({red_pivot} - c.x) * (1.0 - {red_scale});
    c = max(c, vec3(0.0));
    var pre = max(aces_dot3(ACES_AP0_AP1_0, ACES_AP0_AP1_1, ACES_AP0_AP1_2, c), vec3(0.0));
    pre = {rrt_sat} * pre + (1.0 - {rrt_sat}) * dot(ACES_LUMA, pre);
    // The two tone curves, then the display's black and white.
    let post = vec3(aces_odt_curve(aces_rrt_curve(pre.x)), aces_odt_curve(aces_rrt_curve(pre.y)), aces_odt_curve(aces_rrt_curve(pre.z)));
    var lin = (post - {black}) / ({white} - {black});
    // A dim room.
    var xyz = aces_dot3(ACES_AP1_XYZ_0, ACES_AP1_XYZ_1, ACES_AP1_XYZ_2, lin);
    let y = max(xyz.y, 0.0);
    if (y > 0.0) {{
        xyz = xyz * (pow(y, {surround}) / y);
    }}
    lin = aces_dot3(ACES_XYZ_AP1_0, ACES_XYZ_AP1_1, ACES_XYZ_AP1_2, xyz);
    lin = {odt_sat} * lin + (1.0 - {odt_sat}) * dot(ACES_LUMA, lin);
    let out = clamp(aces_dot3(ACES_XYZ_709_0, ACES_XYZ_709_1, ACES_XYZ_709_2, aces_dot3(ACES_AP1_XYZ_0, ACES_AP1_XYZ_1, ACES_AP1_XYZ_2, lin)), vec3(0.0), vec3(1.0));
    return pow(out, vec3(1.0 / 2.4));
}}
"#,
        red_width = f(RED_WIDTH),
        glow_gain = f(GLOW_GAIN),
        glow_mid = f(GLOW_MID),
        red_pivot = f(RED_PIVOT),
        red_scale = f(RED_SCALE),
        rrt_sat = f(RRT_SAT),
        odt_sat = f(ODT_SAT),
        black = f(CINEMA_BLACK),
        white = f(CINEMA_WHITE),
        surround = f(DIM_SURROUND_GAMMA),
    );
    s
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn matrices_are_the_published_ones() {
        // AP0 to AP1 and AP1 to XYZ, as the CTL's ACESlib.Utilities_Color prints them.
        let m = ap0_to_ap1();
        let want = [[1.451_439_316_1, -0.236_510_746_9, -0.214_928_569_3], [-0.076_553_773_4, 1.176_229_699_8, -0.099_675_926_4], [0.008_316_148_4, -0.006_032_449_8, 0.997_716_301_4]];
        let x = ap1_to_xyz();
        let want_x = [[0.662_454_181_1, 0.134_004_206_5, 0.156_187_687_0], [0.272_228_716_8, 0.674_081_765_8, 0.053_689_517_4], [-0.005_574_649_5, 0.004_060_733_5, 1.010_339_100_3]];
        for i in 0..3 {
            for j in 0..3 {
                assert!((m[i][j] - want[i][j]).abs() < 2e-6, "AP0 to AP1 {i}{j}: {}", m[i][j]);
                assert!((x[i][j] - want_x[i][j]).abs() < 2e-6, "AP1 to XYZ {i}{j}: {}", x[i][j]);
            }
        }
        let w = mul_vec(&gamut_to_ap1(Gamut::Bt709), [1.0; 3]);
        assert!(w.iter().all(|v| (v - 1.0).abs() < 1e-9), "white stays white: {w:?}");
    }

    #[test]
    fn curves_read_back() {
        for i in -20..=200 {
            let lin = 0.18 * 2f64.powf(i as f64 / 10.0 - 8.0);
            assert!((cct_decode(cct_encode(lin)) - lin).abs() < 1e-9 * lin.max(1.0));
            assert!((cc_decode(cc_encode(lin)) - lin).abs() < 1e-9 * lin.max(1.0));
        }
        assert!((cct_encode(0.18) - 0.413_588_402_5).abs() < 1e-9);
        assert!((cc_encode(0.18) - 0.413_588_402_5).abs() < 1e-9);
        assert!((cct_encode(0.0) - 0.072_905_534_2).abs() < 1e-9);
    }

    #[test]
    fn the_tone_curves_pass_their_points() {
        // Mid gray comes out at 4.8 cd/m² of the ideal output, and at 10% of a video
        // display's light.
        assert!((rrt_spline().fwd(0.18) - 4.8).abs() < 1e-6);
        let grey = odt_video(rrt([0.18; 3]), Gamut::Bt709);
        assert!(grey.iter().all(|v| (v - grey[0]).abs() < 1e-6) && (grey[0] - 0.1).abs() < 0.01, "{grey:?}");
        for x in [0.001, 0.02, 0.18, 1.0, 10.0, 200.0] {
            let y = rrt_spline().fwd(x);
            assert!((rrt_spline().rev(y) - x).abs() < 1e-6 * x, "the RRT's curve at {x}");
        }
        for x in [0.05, 0.5, 4.8, 20.0, 40.0] {
            let y = odt_spline().fwd(x);
            assert!((odt_spline().rev(y) - x).abs() < 1e-6 * x, "the ODT's curve at {x}");
        }
    }

    /// Colors the output transform can give: a deep blue with almost no red or green
    /// is not one, and comes back with the least red it gives.
    #[test]
    fn hdr_goes_in_and_comes_back() {
        for (space, out) in [(crate::ColorSpace::Rec2100Pq, Output::Pq1000), (crate::ColorSpace::Rec2100Hlg, Output::Hlg1000)] {
            let into = space_to_cct(space, crate::Range::Full);
            for c in [[0.5f32, 0.5, 0.5], [0.1, 0.1, 0.1], [0.7, 0.7, 0.7], [0.6, 0.3, 0.2], [0.2, 0.6, 0.3], [0.2, 0.2, 0.6], [0.3, 0.2, 0.6]] {
                let back = cct_to_output(into(c), out);
                let e = (0..3).map(|k| (back[k] - c[k]).abs()).fold(0.0, f32::max);
                assert!(e < 0.002, "{space:?}: {c:?} came back {back:?}");
            }
        }
    }

    #[test]
    fn video_goes_in_and_comes_back() {
        for c in [[0.5f32, 0.5, 0.5], [0.1, 0.1, 0.1], [0.9, 0.9, 0.9], [0.8, 0.3, 0.2], [0.2, 0.6, 0.3], [0.1, 0.2, 0.7], [0.02, 0.02, 0.02]] {
            let back = cct_to_video(video_to_cct(c, Gamut::Bt709, DisplayCurve::Bt1886), Gamut::Bt709, DisplayCurve::Bt1886);
            let e = (0..3).map(|k| (back[k] - c[k]).abs()).fold(0.0, f32::max);
            assert!(e < 0.002, "{c:?} came back {back:?}");
        }
    }
}
