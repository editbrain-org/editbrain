// Layer conversion: integer planes of any bit depth and subsampling into the float
// working space, placed on the canvas. Samples are read with textureLoad and filtered
// here, so the planes can stay integer and the conversion is exact where no
// interpolation happens (1:1 placement, luma and co-sited chroma).

struct Layer {
    // Placement on the canvas, in canvas pixels: x, y, width, height.
    dst: vec4<f32>,
    // Luma plane width and height, then the chroma divisors in x and y.
    src: vec4<f32>,
    // Code value to normalized: luma (or G, B, R) offset and scale, chroma offset and scale.
    norm: vec4<f32>,
    // Rows of the Y'CbCr to R'G'B' matrix; w of m0 is the kind: 0 Y'CbCr, 1 G'B'R',
    // 2 one packed plane of 8-bit R'G'B'A, straight alpha (what the engine draws), 3 one
    // of 32-bit float R'G'B'A in the working space's own values, premultiplied (a finished picture); w of
    // m1 is 1 when the picture then goes through the layer's color LUT, 2 or 3 when
    // what the LUT gives is then encoded as PQ or HLG (lut::Then).
    m0: vec4<f32>,
    m1: vec4<f32>,
    m2: vec4<f32>,
    // Canvas width and height in x and y; the color LUT's range in z, w.
    canvas: vec4<f32>,
    // In a transition (media::blend::Look): alpha, fade, wipe (0 none, 1 left, 2 right,
    // 3 up, 4 down), how far its edge has traveled.
    look: vec4<f32>,
    // The color a dip fades to, and the wipe's softness in w.
    fade: vec4<f32>,
    // The item's correction in 0 to 5, the track's in 6 to 11 (media::correct::Grade):
    // white balance and on, offset and contrast, lift and pivot, gain and saturation,
    // gamma's exponents and look-on, the look LUT's range.
    grade: array<vec4<f32>, 18>,
    // The rectangle drawn (the placed picture moved by its Transform, whole pixels round
    // it), in canvas pixels.
    bbox: vec4<f32>,
    // The Transform's inverse (media::composite::Mapping): placed = m (canvas - t) + c,
    // m row-major in xm, t and c in xt.
    xm: vec4<f32>,
    xt: vec4<f32>,
    // What is left of the placed picture once cropped: x0, y0, x1, y1 in canvas pixels.
    crop: vec4<f32>,
    // Opacity, blend mode code (media::composite::BlendMode::code), alpha mode code,
    // flags: 1 transformed (soft cut edges), 2 blend in linear light, 4 that light is ACEScct's.
    comp: vec4<f32>,
    // The Transform's smallest scale, for the soft edge's width.
    comp2: vec4<f32>,
    // The frame (media::composite::Frame): the cropped, moved picture's center and half
    // size; its turn's cos and sin, the corners' radius, flags (1 border, 2 shadow, 4 framed);
    // the border's color and opacity; its band's inner and outer edge and the shadow's
    // offset; the shadow's color and opacity; its softness.
    fshape: vec4<f32>,
    fturn: vec4<f32>,
    fborder: vec4<f32>,
    fband: vec4<f32>,
    fshadow: vec4<f32>,
    fsoft: vec4<f32>,
    // The matte stack (media::matte::MatteStack): its count, how it is shown (0 as it
    // lands, 1 its matte, 2 its matte over it), 1 if it has a track source and that
    // source's mode; then three a source: kind (1 rectangle, 2 ellipse, 3 track, 4 a drawn
    // shape), combine (0 intersect, 1 union, 2 subtract, 3 replace), 1 if inverted,
    // opacity; a rectangle's or ellipse's center and half size in placed canvas pixels (a
    // drawn shape's layer in the shape texture); inner and outer feather, rotation in
    // radians, corner radius.
    stack: array<vec4<f32>, 25>,
    // Its drawn shapes' texture: its top left in canvas pixels, 1 if it has one.
    shapes: vec4<f32>,
    // Its item's correction kept to a window: that matte source, packed as a stack's
    // (kind 0: none); grade[12..18] the correction outside it.
    iso: array<vec4<f32>, 3>,
    // Through its effects (comp.w & 4): the effects' texture's size, and its texels to a
    // placed canvas pixel.
    fx: vec4<f32>,
    // Its track matte: how it is read in x (media::effects::MatteMode::code; 0 none).
    matte: vec4<f32>,
    // A corner pin (comp.w & 16): canvas to placed, a homography's rows in xyz.
    hom0: vec4<f32>,
    hom1: vec4<f32>,
    hom2: vec4<f32>,
    // The ranges, secondaries and solo of its item's correction (rows 0 to 55), then its
    // track's (media::curves::Finer::uniform): what is soloed and on; the ranges' two
    // fades (start, length); the three ranges' grades, six rows each; then four
    // secondaries, nine rows each: the qualifier's three and its grade's six.
    fine: array<vec4<f32>, 112>,
}

// Set for the half-float working space. The GPU truncates when it writes a float into
// a half-float target, which doubles the worst-case error; rounding to the nearest half
// here first makes the write exact.
override half_space: bool = false;

fn out(c: vec3<f32>) -> vec4<f32> {
    if (half_space) {
        return vec4(quantizeToF16(c), 1.0);
    }
    return vec4(c, 1.0);
}

// The layer's color as drawn at canvas pixel `pos`, with how much of what is below it
// covers: its own alpha `a`, which a transition's cover multiplies. As
// media::blend::Look does on the CPU. Outside a transition it is the color as it is.
fn looked_alpha(c: vec3<f32>, a: f32, pos: vec2<f32>) -> vec4<f32> {
    if (L.look.x == 1.0 && L.look.y == 0.0 && L.look.z == 0.0) {
        return vec4(out(c).xyz, a);
    }
    let shown = out(c + (L.fade.xyz - c) * L.look.y);
    let xy = pos / L.canvas.xy;
    var cover = L.look.x;
    if (L.look.z != 0.0) {
        var u = xy.x;
        if (L.look.z == 1.0) { u = 1.0 - xy.x; }
        if (L.look.z == 3.0) { u = 1.0 - xy.y; }
        if (L.look.z == 4.0) { u = xy.y; }
        cover = cover * clamp((L.look.w - u) / L.fade.w + L.look.w, 0.0, 1.0);
    }
    return vec4(shown.xyz, cover * a);
}

@group(0) @binding(0) var<uniform> L: Layer;
@group(0) @binding(1) var p0: texture_2d<u32>;
@group(0) @binding(2) var p1: texture_2d<u32>;
@group(0) @binding(3) var p2: texture_2d<u32>;
// An alpha element's plane (comp2.y: 1 straight, 2 premultiplied; comp2.z its opaque code).
@group(0) @binding(4) var p3: texture_2d<u32>;
// The color LUT: the clip's input space to the working space, R'G'B' to R'G'B'.
@group(1) @binding(0) var lut: texture_3d<f32>;
// The look LUTs of the item's correction and the track's.
@group(1) @binding(1) var look0: texture_3d<f32>;
@group(1) @binding(2) var look1: texture_3d<f32>;
// The curves of the item's correction and the track's: a row a curve
// (media::curves::ROWS), 256 values across.
@group(1) @binding(3) var curves0: texture_2d<f32>;
@group(1) @binding(4) var curves1: texture_2d<f32>;

// Entry i of LUT k: 0 the input's, 1 and 2 the looks.
fn lut_at(k: i32, i: vec3<i32>) -> vec3<f32> {
    if (k == 1) {
        return textureLoad(look0, i, 0).xyz;
    }
    if (k == 2) {
        return textureLoad(look1, i, 0).xyz;
    }
    return textureLoad(lut, i, 0).xyz;
}

fn lut_size(k: i32) -> i32 {
    if (k == 1) {
        return i32(textureDimensions(look0).x);
    }
    if (k == 2) {
        return i32(textureDimensions(look1).x);
    }
    return i32(textureDimensions(lut).x);
}

// The input conversion, if the layer has one.
fn graded(c: vec3<f32>) -> vec3<f32> {
    if (L.m1.w < 0.5) {
        return c;
    }
    let e = through(0, c, L.canvas.z, L.canvas.w);
    if (L.m1.w < 1.5) {
        return e;
    }
    // As compositor::lut::Then::encode on the CPU.
    let v = max(e, vec3(0.0));
    let part = 0.0203 * select(pow((v + 0.055) / 1.055, vec3(2.4)), v / 12.92, v <= vec3(0.04045));
    if (L.m1.w < 2.5) {
        let p = pow(part, vec3(0.15930176));
        return pow((0.8359375 + 18.851563 * p) / (1.0 + 18.6875 * p), vec3(78.84375));
    }
    let d = min(part * 10.0, vec3(1.0));
    let g = pow(max(dot(d, vec3(0.2627, 0.6780, 0.0593)), 1e-9), -1.0 / 6.0);
    let s = min(d * g, vec3(1.0));
    return select(0.17883277 * log(max(12.0 * s - 0.28466892, vec3(1e-6))) + 0.55991073, sqrt(3.0 * s), s <= vec3(1.0 / 12.0));
}

// The layer's corrections, the item's then the track's; the item's kept to its window
// (iso_v how much of this pixel is inside it), the one outside it elsewhere.
fn corrected(c: vec3<f32>) -> vec3<f32> {
    // A solo shows in place of the picture, with nothing after it.
    if (L.fine[0].x != 0.0) {
        return soloed(0, c);
    }
    var v = correct(c, 0);
    if (L.iso[0].x != 0.0) {
        v = mix(correct(c, 12), v, iso_v);
    }
    if (L.fine[56].x != 0.0) {
        return soloed(1, v);
    }
    return correct(v, 6);
}

// R'G'B' as Rec. 709 luma and its color differences; a hue as a share of once round
// and how colorful (media::curves::split, hue_of).
fn luma_of(c: vec3<f32>) -> f32 {
    return dot(c, vec3(0.2126, 0.7152, 0.0722));
}

fn hue_chroma(c: vec3<f32>) -> vec2<f32> {
    let y = luma_of(c);
    let cb = (c.z - y) / 1.8556;
    let cr = (c.x - y) / 1.5748;
    let chroma = sqrt(cb * cb + cr * cr);
    if (chroma < 1e-6) {
        return vec2(0.0, 0.0);
    }
    return vec2(fract(atan2(cr, cb) / 6.283185307179586 + 1.0), chroma);
}

// 1 inside a to b, 0 past the ramp each side (media::curves's window).
fn inside_of(x: f32, a: f32, b: f32, soft: f32) -> f32 {
    var up = select(0.0, 1.0, x >= a);
    var down = select(0.0, 1.0, x <= b);
    if (soft > 0.0) {
        up = clamp((x - (a - soft)) / soft, 0.0, 1.0);
        down = clamp(((b + soft) - x) / soft, 0.0, 1.0);
    }
    return up * down;
}

// How much of the color `came` the secondary at fine[o] takes (Qualifier::value).
fn picked(o: i32, came: vec3<f32>) -> f32 {
    let q0 = L.fine[o];
    let q1 = L.fine[o + 1];
    let q2 = L.fine[o + 2];
    if (q1.w != 1.0) {
        return 0.0;
    }
    let hc = hue_chroma(came);
    var h = 1.0;
    if (q0.y < 0.5) {
        if (hc.y < 1e-6) {
            h = 0.0;
        } else {
            let away = abs(fract(hc.x - q0.x + 0.5) - 0.5);
            h = inside_of(away, -1.0, q0.y, q0.z);
        }
    }
    let v = h * inside_of(hc.y / 0.5, q1.x, q1.y, q1.z) * inside_of(luma_of(came), q2.x, q2.y, q2.z);
    return select(v, 1.0 - v, q0.w == 1.0);
}

// The shares of a pixel of brightness y that are shadow, midtone and highlight
// (media::curves::Ranges::shares), from the ranges' row.
fn shares(r: vec4<f32>, y: f32) -> vec3<f32> {
    var low = select(0.0, 1.0, y >= r.x);
    var high = select(0.0, 1.0, y >= r.z);
    if (r.y > 0.0) {
        low = clamp((y - r.x) / r.y, 0.0, 1.0);
    }
    if (r.w > 0.0) {
        high = clamp((y - r.z) / r.w, 0.0, 1.0);
    }
    let shadow = min(1.0 - low, 1.0 - high);
    return vec3(shadow, max(1.0 - shadow - high, 0.0), high);
}

// A grade's basic controls from its rows in `fine` (as correct's, with no look).
fn fine_grade(c: vec3<f32>, o: i32) -> vec3<f32> {
    let wb = L.fine[o];
    if (wb.w != 1.0) {
        return c;
    }
    return controls(c, wb, L.fine[o + 1], L.fine[o + 2], L.fine[o + 3], L.fine[o + 4]);
}

fn curve_texel(k: i32, row: i32, i: i32) -> f32 {
    if (k == 1) {
        return textureLoad(curves1, vec2(i, row), 0).x;
    }
    return textureLoad(curves0, vec2(i, row), 0).x;
}

// Curve `row` of correction k at x, straight between its samples
// (media::curves::Tables::read): a hue row once round, the others 0 to 1.
fn curve_at(k: i32, row: i32, x: f32) -> f32 {
    if (row >= 4 && row <= 6) {
        let f = fract(x) * 256.0;
        let i = i32(floor(f)) % 256;
        return mix(curve_texel(k, row, i), curve_texel(k, row, (i + 1) % 256), f - floor(f));
    }
    let f = clamp(x, 0.0, 1.0) * 255.0;
    let i = min(i32(floor(f)), 254);
    return mix(curve_texel(k, row, i), curve_texel(k, row, i + 1), f - f32(i));
}

// A value curve past black and white runs on straight.
fn value_curve(k: i32, row: i32, v: f32) -> f32 {
    if (v < 0.0) {
        return curve_texel(k, row, 0) + v;
    }
    if (v > 1.0) {
        return curve_texel(k, row, 255) + (v - 1.0);
    }
    return curve_at(k, row, v);
}

// A color through correction k's curves (media::curves::Tables::apply): `value` its
// master and channel curves, `hue` its hue and luma ones.
fn curved(k: i32, c: vec3<f32>, value: bool, hue: bool) -> vec3<f32> {
    var v = c;
    if (value) {
        v = vec3(value_curve(k, 1, value_curve(k, 0, v.x)), value_curve(k, 2, value_curve(k, 0, v.y)), value_curve(k, 3, value_curve(k, 0, v.z)));
    }
    if (hue) {
        let y = luma_of(v);
        let cb = (v.z - y) / 1.8556;
        let cr = (v.x - y) / 1.5748;
        let hc = hue_chroma(v);
        let turn = (curve_at(k, 4, hc.x) - 0.5) * 2.0 * 1.5707963267948966;
        let scale = curve_at(k, 5, hc.x) * 2.0 * curve_at(k, 7, y) * 2.0;
        let lift = 1.0 + (curve_at(k, 6, hc.x) - 0.5) * 2.0 * min(hc.y / 0.5, 1.0);
        let s = sin(turn);
        let co = cos(turn);
        let y2 = y * lift;
        let cb2 = (cb * co - cr * s) * scale;
        let cr2 = (cb * s + cr * co) * scale;
        let r = y2 + 1.5748 * cr2;
        let b = y2 + 1.8556 * cb2;
        v = vec3(r, (y2 - 0.2126 * r - 0.0722 * b) / 0.7152, b);
    }
    return v;
}

// What correction k shows soloed of the color that came to it: a range's or a
// secondary's share as a gray, or (99) that color itself, the correction not applied.
fn soloed(k: i32, came: vec3<f32>) -> vec3<f32> {
    let o = k * 56;
    let solo = i32(L.fine[o].x);
    if (solo >= 1 && solo <= 3) {
        return vec3(shares(L.fine[o + 1], luma_of(came))[solo - 1]);
    }
    if (solo >= 4 && solo < 8) {
        return vec3(picked(o + 20 + (solo - 4) * 9, came));
    }
    return came;
}

// What correction k (0 the item's, 1 the track's) has past its basic controls: `v` as
// they left it and `came` as it came to them, through its ranges and secondaries
// (media::curves::Finer::apply); a solo's share as a gray.
fn finer(k: i32, v: vec3<f32>, came: vec3<f32>) -> vec3<f32> {
    let o = k * 56;
    let head = L.fine[o];
    if (head.y != 1.0 && head.z != 1.0 && head.w != 1.0) {
        return v;
    }
    let part = shares(L.fine[o + 1], luma_of(came));
    let through = curved(k, v, head.z == 1.0, head.w == 1.0);
    if (head.y != 1.0) {
        return through;
    }
    var out = through;
    for (var i = 0; i < 3; i++) {
        if (part[i] > 0.0) {
            out += (fine_grade(through, o + 2 + i * 6) - through) * part[i];
        }
    }
    for (var i = 0; i < 4; i++) {
        let at = o + 20 + i * 9;
        let take = picked(at, came);
        if (take > 0.0) {
            out += (fine_grade(out, at + 3) - out) * take;
        }
    }
    return out;
}

// How much of the pixel being shaded is inside its correction's window (iso_at).
var<private> iso_v: f32 = 1.0;

// Its window's value at placed canvas point p (1: no window).
fn iso_at(p: vec2<f32>) -> f32 {
    if (L.iso[0].x == 0.0) {
        return 1.0;
    }
    return source_value(L.iso[0], L.iso[1], L.iso[2], p);
}

// Correction at grade[o..o + 6], as media::correct::Grade::apply, then its look LUT.
fn correct(c: vec3<f32>, o: i32) -> vec3<f32> {
    let wb = L.grade[o];
    let k3 = L.grade[o + 4];
    var v = c;
    if (wb.w == 1.0) {
        v = controls(c, wb, L.grade[o + 1], L.grade[o + 2], L.grade[o + 3], k3);
    }
    // The item's (0) and the track's (6) have ranges and secondaries; the one outside
    // a window (12) has none.
    if (o < 12) {
        v = finer(o / 6, v, c);
    }
    if (wb.w == 1.0 && k3.w == 1.0) {
        let r = L.grade[o + 5];
        v = through(1 + o / 6, v, r.x, r.y);
    }
    return v;
}

// A grade's basic controls, as media::correct::Grade::apply: white balance, offset,
// lift and gain, gamma, contrast about its pivot, saturation.
fn controls(c: vec3<f32>, wb: vec4<f32>, k0: vec4<f32>, k1: vec4<f32>, k2: vec4<f32>, k3: vec4<f32>) -> vec3<f32> {
    var v = c * wb.xyz + k0.xyz;
    v = k2.xyz * (v + k1.xyz * (1.0 - v));
    v = select(v, pow(max(v, vec3(1e-30)), k3.xyz), v > vec3(0.0));
    v = (v - k1.w) * k0.w + k1.w;
    let y = dot(v, vec3(0.2126, 0.7152, 0.0722));
    return y + (v - y) * k2.w;
}

// A color through LUT k: tetrahedral between the four entries around it, which keeps
// grays gray, the input clamped to its range (entry i at lo + i (hi - lo) / (n - 1)).
// As compositor::lut::Cube::apply on the CPU.
fn through(k: i32, c: vec3<f32>, lo: f32, hi: f32) -> vec3<f32> {
    let n = lut_size(k);
    let p = clamp((c - lo) / (hi - lo), vec3(0.0), vec3(1.0)) * f32(n - 1);
    let i = min(vec3<i32>(floor(p)), vec3(n - 2));
    let f = p - vec3<f32>(i);
    let c000 = lut_at(k, i);
    let c111 = lut_at(k, i + vec3(1, 1, 1));
    if (f.x > f.y) {
        if (f.y > f.z) {
            return (1.0 - f.x) * c000 + (f.x - f.y) * lut_at(k, i + vec3(1, 0, 0)) + (f.y - f.z) * lut_at(k, i + vec3(1, 1, 0)) + f.z * c111;
        }
        if (f.x > f.z) {
            return (1.0 - f.x) * c000 + (f.x - f.z) * lut_at(k, i + vec3(1, 0, 0)) + (f.z - f.y) * lut_at(k, i + vec3(1, 0, 1)) + f.y * c111;
        }
        return (1.0 - f.z) * c000 + (f.z - f.x) * lut_at(k, i + vec3(0, 0, 1)) + (f.x - f.y) * lut_at(k, i + vec3(1, 0, 1)) + f.y * c111;
    }
    if (f.z > f.y) {
        return (1.0 - f.z) * c000 + (f.z - f.y) * lut_at(k, i + vec3(0, 0, 1)) + (f.y - f.x) * lut_at(k, i + vec3(0, 1, 1)) + f.x * c111;
    }
    if (f.z > f.x) {
        return (1.0 - f.y) * c000 + (f.y - f.z) * lut_at(k, i + vec3(0, 1, 0)) + (f.z - f.x) * lut_at(k, i + vec3(0, 1, 1)) + f.x * c111;
    }
    return (1.0 - f.y) * c000 + (f.y - f.x) * lut_at(k, i + vec3(0, 1, 0)) + (f.x - f.z) * lut_at(k, i + vec3(1, 1, 0)) + f.z * c111;
}

struct VsOut {
    @builtin(position) pos: vec4<f32>,
}

// Two triangles covering a rectangle given in target pixels. `size` is the target size.
fn quad(i: u32, rect: vec4<f32>, size: vec2<f32>) -> vec4<f32> {
    let px = rect.xy + quad_corner(i) * rect.zw;
    let ndc = vec2(px.x / size.x * 2.0 - 1.0, 1.0 - px.y / size.y * 2.0);
    return vec4(ndc, 0.0, 1.0);
}

@vertex
fn layer_vs(@builtin(vertex_index) i: u32) -> VsOut {
    return VsOut(quad(i, L.bbox, L.canvas.xy));
}

@vertex
fn layer_blend_vs(@builtin(vertex_index) i: u32) -> VsOut {
    return VsOut(quad(i, L.bbox, L.canvas.xy));
}

// Bilinear read of an integer plane at index-space position q (texel centers at
// integers), edges clamped. Returns the code value as a float.
fn plane(t: texture_2d<u32>, q: vec2<f32>) -> f32 {
    let size = vec2<i32>(textureDimensions(t));
    let i0 = vec2<i32>(floor(q));
    let f = q - floor(q);
    let a = vec2<i32>(clamp(i0, vec2(0), size - 1));
    let b = vec2<i32>(clamp(i0 + 1, vec2(0), size - 1));
    let v00 = f32(textureLoad(t, vec2(a.x, a.y), 0).x);
    let v10 = f32(textureLoad(t, vec2(b.x, a.y), 0).x);
    let v01 = f32(textureLoad(t, vec2(a.x, b.y), 0).x);
    let v11 = f32(textureLoad(t, vec2(b.x, b.y), 0).x);
    if (f.x == 0.0 && f.y == 0.0) {
        return v00;
    }
    let top = mix(v00, v10, f.x);
    let bottom = mix(v01, v11, f.x);
    return mix(top, bottom, f.y);
}

// One texel of the packed plane, its alpha straight: 8-bit values as 0 to 1, or (kind
// 3) 32-bit float values as they are, carried in the texture as their bits. A float
// picture is a finished one, premultiplied as the canvas is: its color is divided by
// its alpha here, and lands multiplied by it again.
fn packed_texel(i: vec2<i32>) -> vec4<f32> {
    let t = textureLoad(p0, i, 0);
    if (L.m0.w == 3.0) {
        let v = bitcast<vec4<f32>>(t);
        return vec4(select(vec3(0.0), v.xyz / v.w, v.w > 0.0), v.w);
    }
    return vec4<f32>(t) / 255.0;
}

// The texel of the packed plane under canvas position q (index space), as 0 to 1.
// Drawn pictures are placed 1:1 on whole pixels, so q is a texel center unless the
// layer is transformed; then it is read bilinearly, alpha weighting the color.
fn packed(q: vec2<f32>) -> vec4<f32> {
    let size = vec2<i32>(textureDimensions(p0));
    if (!transformed()) {
        let i = clamp(vec2<i32>(round(q)), vec2(0), size - 1);
        return packed_texel(i);
    }
    let i0 = vec2<i32>(floor(q));
    let f = q - floor(q);
    let a = clamp(i0, vec2(0), size - 1);
    let b = clamp(i0 + 1, vec2(0), size - 1);
    let t00 = packed_texel(vec2(a.x, a.y));
    let t10 = packed_texel(vec2(b.x, a.y));
    let t01 = packed_texel(vec2(a.x, b.y));
    let t11 = packed_texel(vec2(b.x, b.y));
    let w = vec4((1.0 - f.x) * (1.0 - f.y), f.x * (1.0 - f.y), (1.0 - f.x) * f.y, f.x * f.y);
    let alpha = w.x * t00.w + w.y * t10.w + w.z * t01.w + w.w * t11.w;
    if (alpha <= 0.0) {
        return vec4(0.0);
    }
    let rgb = (w.x * t00.w * t00.xyz + w.y * t10.w * t10.xyz + w.z * t01.w * t01.xyz + w.w * t11.w * t11.xyz) / alpha;
    return vec4(rgb, alpha);
}

fn transformed() -> bool {
    return (u32(L.comp.w) & 1u) != 0u;
}

// The placed-picture point under canvas point p (media::composite::Mapping::placed).
fn placed(p: vec2<f32>) -> vec2<f32> {
    if (!transformed()) {
        return p;
    }
    if ((u32(L.comp.w) & 16u) != 0u) {
        let q = vec3(p, 1.0);
        let w = dot(L.hom2.xyz, q);
        return vec2(dot(L.hom0.xyz, q), dot(L.hom1.xyz, q)) / w;
    }
    let d = p - L.xt.xy;
    return vec2(L.xm.x * d.x + L.xm.y * d.y, L.xm.z * d.x + L.xm.w * d.y) + L.xt.zw;
}

// How much of the pixel the cropped picture covers (Mapping::coverage).
fn coverage(q: vec2<f32>) -> f32 {
    if (!transformed()) {
        return 1.0;
    }
    let d = min(min(q.x - L.crop.x, L.crop.z - q.x), min(q.y - L.crop.y, L.crop.w - q.y));
    return clamp(d * L.comp2.x + 0.5, 0.0, 1.0);
}

// How much of the pixel at placed point p is inside the cropped picture, untransformed
// (`coverage` does this once it is moved): for a title, whose frame reaches past it.
fn inside(p: vec2<f32>) -> f32 {
    if (transformed()) {
        return 1.0;
    }
    let d = min(min(p.x - L.crop.x, L.crop.z - p.x), min(p.y - L.crop.y, L.crop.w - p.y));
    return clamp(d + 0.5, 0.0, 1.0);
}

// The layer's alpha as its alpha mode reads it (media::composite::AlphaMode::of).
fn alpha_of(a: f32) -> f32 {
    let mode = u32(L.comp.z);
    if (mode == 1u) {
        return 1.0;
    }
    if (mode == 2u) {
        return 1.0 - a;
    }
    return a;
}

// The layer at canvas pixel `pos`: its color as drawn, and how much it covers (alpha,
// a transition's cover and its cut edges; not yet its opacity).
fn shade(pos: vec2<f32>) -> vec4<f32> {
    let p = placed(pos);
    iso_v = iso_at(p);
    // Canvas pixel center to source luma index space.
    let q = (p - L.dst.xy) * (L.src.xy / L.dst.zw) - vec2(0.5);
    let c = raw(q);
    let s = looked_alpha(c.xyz, c.w, pos);
    return shown(s, cover_at(p, pos), stack_cover(p));
}

// How much of canvas pixel `pos` (placed point p) the picture covers: its cut edges or
// rounded frame (its matte stack apart).
fn cover_at(p: vec2<f32>, pos: vec2<f32>) -> f32 {
    var cover = coverage(p);
    if (letters()) {
        cover = cover * inside(p);
    }
    if (framed() && !letters()) {
        cover = edge(frame_distance(pos, 0.0));
    }
    return cover;
}

// Color and alpha `s` covering `cov` of the pixel, its matte stack keeping `st`: as it
// lands, or (on a monitor) its matte in black and white, or its matte over it (what isn't
// kept tinted red).
fn shown(s: vec4<f32>, cov: f32, st: f32) -> vec4<f32> {
    let show = u32(L.stack[0].y);
    if (show == 1u) {
        return vec4(vec3(s.w * cov * st), 1.0);
    }
    if (show == 2u) {
        return vec4(mix(s.xyz, vec3(1.0, 0.0, 0.0), 0.5 * (1.0 - st)), s.w * cov);
    }
    return vec4(s.xyz, s.w * cov * st);
}

// The picture at source index position q, converted and corrected, its alpha read as its
// alpha mode says: before effects, Transform and a transition.
fn raw(q: vec2<f32>) -> vec4<f32> {
    if (L.m0.w >= 2.0) {
        let t = packed(q);
        return vec4(corrected(t.xyz), alpha_of(t.w));
    }
    return picture(q);
}

// What the layer's track matte reads at this pixel, for a track source in its stack
// (layer_blend_fs and layer_fx_blend_fs read it; elsewhere 1).
var<private> track_t: f32 = 1.0;

// What its drawn shapes keep at this pixel, by their layer (read by stack_shapes in the
// same entry points: a layer with drawn shapes is always drawn by them).
// The 8 shapes' values as two vectors, not an array (see quad_corner): shape_get, shape_set.
var<private> shape_lo: vec4<f32>;
var<private> shape_hi: vec4<f32>;

fn shape_get(k: u32) -> f32 {
    if k < 4u {
        return shape_lo[k];
    }
    return shape_hi[k - 4u];
}

fn shape_set(k: u32, v: f32) {
    if k < 4u {
        shape_lo[k] = v;
    } else {
        shape_hi[k - 4u] = v;
    }
}

// media::matte::MatteStack::cover at placed canvas point p.
fn stack_cover(p: vec2<f32>) -> f32 {
    let n = u32(L.stack[0].x);
    var m = 1.0;
    for (var i = 0u; i < n; i = i + 1u) {
        let a = L.stack[1u + 3u * i];
        let v = source_value(a, L.stack[2u + 3u * i], L.stack[3u + 3u * i], p);
        var to = v;
        switch u32(a.y) {
            case 0u: { to = m * v; }
            case 1u: { to = m + v - m * v; }
            case 2u: { to = m * (1.0 - v); }
            default: { to = v; }
        }
        m = m + (to - m) * clamp(a.w, 0.0, 1.0);
    }
    return clamp(m, 0.0, 1.0);
}

// media::matte::MatteSource::value of a source packed as a, g, f, at placed point p.
fn source_value(a: vec4<f32>, g: vec4<f32>, f: vec4<f32>, p: vec2<f32>) -> f32 {
        let kind = u32(a.x);
        var v = 1.0;
        if (kind == 3u) {
            v = clamp(track_t, 0.0, 1.0);
        } else if (kind == 4u) {
            v = shape_get(min(u32(g.x), 7u));
        } else {
            let d0 = p - g.xy;
            // Turned back by its rotation: its own axes.
            let cs = cos(f.z);
            let sn = sin(f.z);
            let d = vec2(cs * d0.x + sn * d0.y, -sn * d0.x + cs * d0.y);
            let h = max(g.zw, vec2(1e-3));
            var dist = 0.0;
            if (kind == 1u) {
                let r = clamp(f.w, 0.0, min(h.x, h.y));
                let q = abs(d) - h + vec2(r);
                dist = length(max(q, vec2(0.0))) + min(max(q.x, q.y), 0.0) - r;
            } else {
                let k = length(d / h);
                if (k <= 0.0) {
                    dist = -min(h.x, h.y);
                } else {
                    dist = (k - 1.0) * length(d) / k;
                }
            }
            v = clamp((f.y - dist) / (f.x + f.y), 0.0, 1.0);
        }
        if (a.z == 1.0) {
            v = 1.0 - v;
        }
        return v;
}

// The effects' result at canvas pixel `pos`: premultiplied in the texture, read
// bilinearly and taken back to straight color, then as `shade`.
fn shade_fx(pos: vec2<f32>) -> vec4<f32> {
    let p = placed(pos);
    let q = (p - L.dst.xy) * L.fx.zw - vec2(0.5);
    let t = fx_sample(q);
    var c = vec3(0.0);
    if (t.w > 0.0) {
        c = t.xyz / t.w;
    }
    let s = looked_alpha(c, clamp(t.w, 0.0, 1.0), pos);
    return shown(s, cover_at(p, pos), stack_cover(p));
}

// The effects' texture, made by the passes in effects.wgsl, and a title's shadow (its
// picture after them, blurred; the same texture when it has none).
@group(3) @binding(0) var fxt: texture_2d<f32>;
@group(3) @binding(1) var fxs: texture_2d<f32>;

fn fx_sample(q: vec2<f32>) -> vec4<f32> {
    return bilinear(fxt, q);
}

// Texture t at index point q, bilinear, its edges repeated.
fn bilinear(t: texture_2d<f32>, q: vec2<f32>) -> vec4<f32> {
    let size = vec2<i32>(textureDimensions(t));
    let i0 = vec2<i32>(floor(q));
    let f = q - floor(q);
    let a = clamp(i0, vec2(0), size - 1);
    let b = clamp(i0 + 1, vec2(0), size - 1);
    let t00 = textureLoad(t, vec2(a.x, a.y), 0);
    let t10 = textureLoad(t, vec2(b.x, a.y), 0);
    let t01 = textureLoad(t, vec2(a.x, b.y), 0);
    let t11 = textureLoad(t, vec2(b.x, b.y), 0);
    return mix(mix(t00, t10, f.x), mix(t01, t11, f.x), f.y);
}

// A title's shadow at canvas pixel `pos`: its blurred alpha where the picture would be
// moved back by the shadow's offset, cut as the picture is, at the shadow's opacity.
fn letters_shadow(pos: vec2<f32>) -> f32 {
    if (!letters()) {
        return -1.0;
    }
    let p = placed(pos - L.fband.zw);
    let q = (p - L.dst.xy) * L.fx.zw - vec2(0.5);
    // Outside the texture (past its edges, which repeat) nothing casts a shadow.
    let size = L.fx.xy;
    if (q.x < -1.0 || q.y < -1.0 || q.x > size.x || q.y > size.y) {
        return 0.0;
    }
    let a = clamp(bilinear(fxs, q).w, 0.0, 1.0);
    return a * coverage(p) * inside(p) * stack_cover(p) * L.fshadow.w;
}

@vertex
fn fx_prepare_vs(@builtin(vertex_index) i: u32) -> VsOut {
    return VsOut(quad(i, vec4(0.0, 0.0, L.fx.xy), L.fx.xy));
}

// The picture corrected, before its effects, premultiplied: what the effects work on.
@fragment
fn fx_prepare_fs(in: VsOut) -> @location(0) vec4<f32> {
    // Its window: at the placed point this texel of its picture lands on.
    let p = L.dst.xy + in.pos.xy / L.fx.zw;
    stack_shapes_at(p);
    iso_v = iso_at(p);
    let c = raw(in.pos.xy - vec2(0.5));
    return vec4(c.xyz * c.w, c.w);
}

@vertex
fn fx_adjust_vs(@builtin(vertex_index) i: u32) -> VsOut {
    return VsOut(quad(i, vec4(0.0, 0.0, L.fx.xy), L.fx.xy));
}

// An adjustment layer's picture: the canvas below it (the size of its effects' texture),
// corrected, solid.
@fragment
fn fx_adjust_fs(in: VsOut) -> @location(0) vec4<f32> {
    let p = placed(in.pos.xy);
    stack_shapes_at(p);
    iso_v = iso_at(p);
    let b = textureLoad(below, vec2<i32>(in.pos.xy), 0).xyz;
    return vec4(corrected(b), 1.0);
}

@vertex
fn layer_fx_blend_vs(@builtin(vertex_index) i: u32) -> VsOut {
    return VsOut(quad(i, L.bbox, L.canvas.xy));
}

@fragment
fn layer_fx_blend_fs(in: VsOut) -> @location(0) vec4<f32> {
    track_t = stack_track(in.pos.xy);
    stack_shapes(in.pos.xy);
    let b = textureLoad(below, vec2<i32>(in.pos.xy), 0);
    return landed(b, shade_fx(in.pos.xy), in.pos.xy, letters_shadow(in.pos.xy));
}

@fragment
fn layer_fs(in: VsOut) -> @location(0) vec4<f32> {
    let s = shade(in.pos.xy);
    return vec4(s.xyz, s.w * L.comp.x);
}

// What is below, read back for the blend modes (a copy of the canvas under the layer),
// and the layer's track matte (the matte track drawn alone, over transparent).
@group(2) @binding(0) var below: texture_2d<f32>;
@group(2) @binding(1) var matte: texture_2d<f32>;
// Its drawn shapes (shapes.wgsl), a layer each: an outside piece's most cover in x, an
// inside piece's most taken away in y, the winding in z.
@group(2) @binding(2) var shape_tex: texture_2d_array<f32>;

// Each drawn shape's value at canvas pixel `pos`, into shape_lo and shape_hi (shape_set).
fn stack_shapes(pos: vec2<f32>) {
    stack_shapes_at(placed(pos));
}

// The same at placed canvas point p.
fn stack_shapes_at(p: vec2<f32>) {
    if (L.shapes.z != 1.0) {
        return;
    }
    let size = vec2<i32>(textureDimensions(shape_tex));
    let at = vec2<i32>(floor(p - L.shapes.xy));
    let inside_tex = all(at >= vec2(0)) && all(at < size);
    let layers = i32(textureNumLayers(shape_tex));
    for (var k = 0; k < min(layers, 8); k = k + 1) {
        var v = 0.0;
        if (inside_tex) {
            let t = textureLoad(shape_tex, at, k, 0);
            if (abs(t.z) >= 0.5) {
                v = 1.0 - t.y;
            } else {
                v = t.x;
            }
        }
        shape_set(u32(k), clamp(v, 0.0, 1.0));
    }
}

// media::effects::MatteMode::of at canvas pixel `pos`.
fn matte_at(pos: vec2<f32>) -> f32 {
    return matte_read(u32(L.matte.x), pos);
}

// What the stack's track source reads at canvas pixel `pos` (1 without one).
fn stack_track(pos: vec2<f32>) -> f32 {
    if (L.stack[0].z != 1.0) {
        return 1.0;
    }
    return matte_read(u32(L.stack[0].w), pos);
}

// The layer's track matte at canvas pixel `pos`, read as `mode` (0: all kept).
fn matte_read(mode: u32, pos: vec2<f32>) -> f32 {
    if (mode == 0u) {
        return 1.0;
    }
    let t = textureLoad(matte, vec2<i32>(pos), 0);
    let luma = clamp(dot(t.xyz, vec3(0.2126, 0.7152, 0.0722)), 0.0, 1.0);
    switch mode {
        case 1u: { return clamp(t.w, 0.0, 1.0); }
        case 2u: { return 1.0 - clamp(t.w, 0.0, 1.0); }
        case 3u: { return luma; }
        default: { return 1.0 - luma; }
    }
}

@fragment
fn layer_blend_fs(in: VsOut) -> @location(0) vec4<f32> {
    track_t = stack_track(in.pos.xy);
    stack_shapes(in.pos.xy);
    let b = textureLoad(below, vec2<i32>(in.pos.xy), 0);
    return landed(b, shade(in.pos.xy), in.pos.xy, -1.0);
}

// The layer's color and cover `s` landed on `b` (and its alpha, 1 on the canvas; over
// transparent in a track matte's picture): its frame's shadow and border too, all kept
// where its track matte says. `letter_shadow` is a title's shadow there (below 0: its
// frame's is its rectangle's).
fn landed(below4: vec4<f32>, s0: vec4<f32>, pos: vec2<f32>, letter_shadow: f32) -> vec4<f32> {
    let linear = (u32(L.comp.w) & 2u) != 0u;
    let m = matte_at(pos);
    let s = vec4(s0.xyz, s0.w * m);
    let b = below4.xyz;
    let k = L.comp.x;
    if (!framed()) {
        return vec4(out(blended(b, s, pos, linear)).xyz, over_alpha(below4.w, s.w * k));
    }
    // media::composite::Frame::over: the shadow under the picture, the border over it,
    // both landing as Normal.
    let sh = select(frame_shadow(pos), letter_shadow, letter_shadow >= 0.0) * k * m;
    let bo = frame_border(pos) * k * m;
    var r = mixed(b, L.fshadow.xyz, sh, linear);
    r = blended(r, s, pos, linear);
    r = mixed(r, L.fborder.xyz, bo, linear);
    return vec4(out(r).xyz, over_alpha(over_alpha(over_alpha(below4.w, sh), s.w * k), bo));
}

// Alpha `a` with something covering `c` of it laid over.
fn over_alpha(a: f32, c: f32) -> f32 {
    return a + (1.0 - a) * clamp(c, 0.0, 1.0);
}

// The layer's color and cover `s` landing on `b` by its blend mode and opacity
// (media::composite::Compositing::over).
fn blended(b: vec3<f32>, s: vec4<f32>, pos: vec2<f32>, linear: bool) -> vec3<f32> {
    var a = s.w * L.comp.x;
    let mode = u32(L.comp.y);
    if (mode == 1u) {
        a = select(0.0, 1.0, a > dissolve_threshold(vec2<u32>(pos)));
    }
    if (a <= 0.0) {
        return b;
    }
    var bl = b;
    var sl = s.xyz;
    if (linear) {
        bl = to_linear(b);
        sl = to_linear(s.xyz);
    }
    var r = bl + (blend(mode, bl, sl) - bl) * a;
    if (linear) {
        r = from_linear(r);
    }
    return r;
}

// `a` towards `c` by `t`, in linear light if `linear`.
fn mixed(a: vec3<f32>, c: vec3<f32>, t: f32, linear: bool) -> vec3<f32> {
    if (t <= 0.0) {
        return a;
    }
    if (linear) {
        let al = to_linear(a);
        return from_linear(al + (to_linear(c) - al) * t);
    }
    return a + (c - a) * t;
}

fn framed() -> bool {
    return (u32(L.fturn.w) & 4u) != 0u;
}

// A title's frame: a shadow following its letters, not its rectangle's.
fn letters() -> bool {
    return (u32(L.fturn.w) & 8u) != 0u;
}

fn edge(d: f32) -> f32 {
    return clamp(0.5 - d, 0.0, 1.0);
}

// media::composite::Frame::distance: from canvas point p to the picture's rounded
// rectangle grown by `grow`, negative inside.
fn frame_distance(p: vec2<f32>, grow: f32) -> f32 {
    let d = p - L.fshape.xy;
    let c = L.fturn.x;
    let s = L.fturn.y;
    let l = vec2(c * d.x + s * d.y, -s * d.x + c * d.y);
    let r = max(min(L.fturn.z, min(L.fshape.z, L.fshape.w)), 0.0);
    let q = abs(l) - L.fshape.zw + vec2(r);
    return length(max(q, vec2(0.0))) + min(max(q.x, q.y), 0.0) - r - grow;
}

fn frame_border(p: vec2<f32>) -> f32 {
    if ((u32(L.fturn.w) & 1u) == 0u) {
        return 0.0;
    }
    return max(edge(frame_distance(p, L.fband.y)) - edge(frame_distance(p, L.fband.x)), 0.0) * L.fborder.w;
}

fn frame_shadow(p: vec2<f32>) -> f32 {
    if ((u32(L.fturn.w) & 2u) == 0u) {
        return 0.0;
    }
    let d = frame_distance(p - L.fband.zw, L.fsoft.y);
    let soft = max(L.fsoft.x, 0.5);
    return (0.5 - 0.5 * erf(d / (soft * 0.5))) * L.fshadow.w;
}

// media::composite::erf.
fn erf(x: f32) -> f32 {
    let t = 1.0 / (1.0 + 0.3275911 * abs(x));
    let y = 1.0 - (((((1.061405429 * t - 1.453152027) * t) + 1.421413741) * t - 0.284496736) * t + 0.254829592) * t * exp(-x * x);
    return select(-y, y, x >= 0.0);
}

// media::composite::dissolve_threshold.
fn dissolve_threshold(p: vec2<u32>) -> f32 {
    var v = (p.x * 1973u + p.y * 9277u + 26699u) | 1u;
    v = v * 747796405u + 2891336453u;
    let w = ((v >> ((v >> 28u) + 4u)) ^ v) * 277803737u;
    let h = (w >> 22u) ^ w;
    return f32(h >> 8u) / 16777216.0;
}

// The light a layer's values stand for and back (media::composite::Light): a display's
// 2.4 power, or ACEScct's curve.
fn to_linear(c: vec3<f32>) -> vec3<f32> {
    if ((u32(L.comp.w) & 4u) != 0u) {
        return select((c - 0.072905534) / 10.540238, exp2(c * 17.52 - 9.72), c > vec3(0.15525114));
    }
    return sign(c) * pow(abs(c), vec3(2.4));
}

fn from_linear(c: vec3<f32>) -> vec3<f32> {
    if ((u32(L.comp.w) & 4u) != 0u) {
        return select((log2(max(c, vec3(0.0078125))) + 9.72) / 17.52, 10.540238 * c + 0.072905534, c <= vec3(0.0078125));
    }
    return sign(c) * pow(abs(c), vec3(1.0 / 2.4));
}

fn screen1(b: f32, s: f32) -> f32 {
    return b + s - b * s;
}

fn hard_light1(b: f32, s: f32) -> f32 {
    if (s <= 0.5) {
        return b * 2.0 * s;
    }
    return screen1(b, 2.0 * s - 1.0);
}

fn dodge1(b: f32, s: f32) -> f32 {
    if (b <= 0.0) {
        return 0.0;
    }
    if (s >= 1.0) {
        return 1.0;
    }
    return min(b / (1.0 - s), 1.0);
}

fn burn1(b: f32, s: f32) -> f32 {
    if (b >= 1.0) {
        return 1.0;
    }
    if (s <= 0.0) {
        return 0.0;
    }
    return 1.0 - min((1.0 - b) / s, 1.0);
}

fn soft_light1(b: f32, s: f32) -> f32 {
    if (s <= 0.5) {
        return b - (1.0 - 2.0 * s) * b * (1.0 - b);
    }
    var d = sqrt(max(b, 0.0));
    if (b <= 0.25) {
        d = ((16.0 * b - 12.0) * b + 4.0) * b;
    }
    return b + (2.0 * s - 1.0) * (d - b);
}

fn vivid1(b: f32, s: f32) -> f32 {
    if (s <= 0.5) {
        return burn1(b, 2.0 * s);
    }
    return dodge1(b, 2.0 * s - 1.0);
}

fn pin1(b: f32, s: f32) -> f32 {
    if (s <= 0.5) {
        return min(b, 2.0 * s);
    }
    return max(b, 2.0 * s - 1.0);
}

fn divide1(b: f32, s: f32) -> f32 {
    if (s > 0.0) {
        return min(b / s, 1.0);
    }
    return select(0.0, 1.0, b > 0.0);
}

fn lum(c: vec3<f32>) -> f32 {
    return 0.3 * c.x + 0.59 * c.y + 0.11 * c.z;
}

fn clip_colour(c0: vec3<f32>) -> vec3<f32> {
    var c = c0;
    let l = lum(c);
    let n = min(min(c.x, c.y), c.z);
    let x = max(max(c.x, c.y), c.z);
    if (n < 0.0) {
        c = l + (c - l) * l / (l - n);
    }
    if (x > 1.0) {
        c = l + (c - l) * (1.0 - l) / (x - l);
    }
    return c;
}

fn set_lum(c: vec3<f32>, l: f32) -> vec3<f32> {
    return clip_colour(c + (l - lum(c)));
}

fn sat(c: vec3<f32>) -> f32 {
    return max(max(c.x, c.y), c.z) - min(min(c.x, c.y), c.z);
}

fn set_sat(c: vec3<f32>, s: f32) -> vec3<f32> {
    let x = max(max(c.x, c.y), c.z);
    let n = min(min(c.x, c.y), c.z);
    if (x <= n) {
        return vec3(0.0);
    }
    return (c - n) * s / (x - n);
}

// media::composite::BlendMode::apply, by its code.
fn blend(mode: u32, b: vec3<f32>, s: vec3<f32>) -> vec3<f32> {
    switch mode {
        case 2u: { return min(b, s); }
        case 3u: { return b * s; }
        case 4u: { return vec3(burn1(b.x, s.x), burn1(b.y, s.y), burn1(b.z, s.z)); }
        case 5u: { return max(b + s - 1.0, vec3(0.0)); }
        case 6u: { return select(b, s, s.x + s.y + s.z < b.x + b.y + b.z); }
        case 7u: { return max(b, s); }
        case 8u: { return b + s - b * s; }
        case 9u: { return vec3(dodge1(b.x, s.x), dodge1(b.y, s.y), dodge1(b.z, s.z)); }
        case 10u: { return b + s; }
        case 11u: { return select(b, s, s.x + s.y + s.z > b.x + b.y + b.z); }
        case 12u: { return vec3(hard_light1(s.x, b.x), hard_light1(s.y, b.y), hard_light1(s.z, b.z)); }
        case 13u: { return vec3(soft_light1(b.x, s.x), soft_light1(b.y, s.y), soft_light1(b.z, s.z)); }
        case 14u: { return vec3(hard_light1(b.x, s.x), hard_light1(b.y, s.y), hard_light1(b.z, s.z)); }
        case 15u: { return vec3(vivid1(b.x, s.x), vivid1(b.y, s.y), vivid1(b.z, s.z)); }
        case 16u: { return clamp(b + 2.0 * s - 1.0, vec3(0.0), vec3(1.0)); }
        case 17u: { return vec3(pin1(b.x, s.x), pin1(b.y, s.y), pin1(b.z, s.z)); }
        case 18u: { return select(vec3(0.0), vec3(1.0), b + s >= vec3(1.0)); }
        case 19u: { return abs(b - s); }
        case 20u: { return b + s - 2.0 * b * s; }
        case 21u: { return max(b - s, vec3(0.0)); }
        case 22u: { return vec3(divide1(b.x, s.x), divide1(b.y, s.y), divide1(b.z, s.z)); }
        case 23u: { return set_lum(set_sat(s, sat(b)), lum(b)); }
        case 24u: { return set_lum(set_sat(b, sat(s)), lum(b)); }
        case 25u: { return set_lum(s, lum(b)); }
        case 26u: { return set_lum(b, lum(s)); }
        default: { return s; }
    }
}

// A planar picture at source index position q, converted and corrected.
// The picture's R'G'B' at luma index point q, before its correction.
fn picture_rgb(q: vec2<f32>) -> vec3<f32> {
    // Chroma is co-sited with the even luma samples (Rec. 709 / 2020 4:2:2).
    let qc = q / L.src.zw;
    let a = plane(p0, q);
    let b = plane(p1, qc);
    let c = plane(p2, qc);
    if (L.m0.w == 1.0) {
        // G'B'R' planes: no matrix, every plane at full resolution.
        let g = (a - L.norm.x) / L.norm.y;
        let bl = (b - L.norm.x) / L.norm.y;
        let r = (c - L.norm.x) / L.norm.y;
        return vec3(r, g, bl);
    }
    let y = (a - L.norm.x) / L.norm.y;
    let cb = (b - L.norm.z) / L.norm.w;
    let cr = (c - L.norm.z) / L.norm.w;
    let v = vec3(y, cb, cr);
    return vec3(dot(L.m0.xyz, v), dot(L.m1.xyz, v), dot(L.m2.xyz, v));
}

// The alpha element's alpha at texel i, 0 to 1, its edges repeated.
fn alpha_texel(i: vec2<i32>) -> f32 {
    let size = vec2<i32>(textureDimensions(p3));
    return f32(textureLoad(p3, clamp(i, vec2(0), size - 1), 0).x) / L.comp2.z;
}

// A picture with an alpha element at luma index point q: straight color and alpha.
// Between texels, each of the four nearest is weighted by its own alpha (premultiplied),
// so color under clear texels never bleeds into an edge as it is scaled or moved.
fn picture_alpha(q: vec2<f32>) -> vec4<f32> {
    let premultiplied = L.comp2.y == 2.0;
    let i0 = vec2<i32>(floor(q));
    let f = q - floor(q);
    if (f.x == 0.0 && f.y == 0.0) {
        let a = alpha_texel(i0);
        var c = picture_rgb(q);
        if (premultiplied) {
            c = select(vec3(0.0), c / a, a > 0.0);
        }
        return vec4(c, a);
    }
    var acc = vec3(0.0);
    var cover = 0.0;
    // The four texels' weights and offsets (0,0) (1,0) (0,1) (1,1): a vector and k's bits,
    // not arrays (see quad_corner).
    let w = vec4((1.0 - f.x) * (1.0 - f.y), f.x * (1.0 - f.y), (1.0 - f.x) * f.y, f.x * f.y);
    for (var k = 0; k < 4; k++) {
        if (w[k] == 0.0) {
            continue;
        }
        let at = i0 + vec2(k & 1, k >> 1u);
        let a = alpha_texel(at);
        let c = picture_rgb(vec2<f32>(at));
        acc += w[k] * select(c * a, c, premultiplied);
        cover += w[k] * a;
    }
    if (cover <= 0.0) {
        return vec4(0.0);
    }
    return vec4(acc / cover, cover);
}

fn picture(q: vec2<f32>) -> vec4<f32> {
    if (L.comp2.y != 0.0) {
        let t = picture_alpha(q);
        return vec4(corrected(graded(t.xyz)), alpha_of(t.w));
    }
    return vec4(corrected(graded(picture_rgb(q))), alpha_of(1.0));
}

// Corner `i` of the two triangles covering a unit square, (0,0) (1,0) (0,1) (0,1) (1,0)
// (1,1): bit i of each mask. Not an array: naga gives an array held in a local or
// private variable a buffer layout (ArrayStride), which SPIR-V 1.6 (what wgpu writes on
// Vulkan 1.3) doesn't allow there (VUID-StandaloneSpirv-None-10684).
fn quad_corner(i: u32) -> vec2<f32> {
    return vec2(f32((0x32u >> i) & 1u), f32((0x2Cu >> i) & 1u));
}
