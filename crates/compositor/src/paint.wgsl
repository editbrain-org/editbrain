// An item's strokes (media::paint) on the GPU, one stroke at a time, as media::paint::render
// reckons them. Each stroke: its region of the picture copied aside (`before`), blurred if
// its tool blurs (across into one texture, down into another), its stamps drawn into a mask
// (the most of them), then its tool through the mask over its box, into the picture or the
// painted matte.

struct Stroke {
    // The tool (media::paint::Tool's code), whether the matte tool takes away, the
    // hardness, the blur's sigma in texels.
    tool: vec4<f32>,
    // The color tool's color; the offset clone, smear and heal copy from (texels).
    colour: vec4<f32>,
    offset: vec4<f32>,
    // The box drawn over (left, top, right, bottom texels), and the texture's size.
    rect: vec4<f32>,
    size: vec4<f32>,
}

@group(0) @binding(0) var<uniform> S: Stroke;

fn clip_of(q: vec2<f32>) -> vec4<f32> {
    let u = q / S.size.xy;
    return vec4(u.x * 2.0 - 1.0, 1.0 - u.y * 2.0, 0.0, 1.0);
}

// The box, as two triangles.
@vertex
fn rect_vs(@builtin(vertex_index) i: u32) -> @builtin(position) vec4<f32> {
    let k = quad_corner(i);
    return clip_of(mix(S.rect.xy, S.rect.zw, k));
}

// Instance: a box to clear (each stroke's in a group).
@vertex
fn clear_vs(@builtin(vertex_index) i: u32, @location(0) r: vec4<f32>) -> @builtin(position) vec4<f32> {
    return clip_of(mix(r.xy, r.zw, quad_corner(i)));
}

@fragment
fn clear_fs(@builtin(position) pos: vec4<f32>) -> @location(0) vec4<f32> {
    return vec4(0.0);
}

struct StampOut {
    @builtin(position) pos: vec4<f32>,
    @location(0) @interpolate(flat) s: vec4<f32>,
    @location(1) @interpolate(flat) hard: f32,
}

// Instance: a stamp's center, radius and opacity, and its stroke's hardness; six corners
// of its square.
@vertex
fn stamp_vs(@builtin(vertex_index) i: u32, @location(0) s: vec4<f32>, @location(1) hard: f32) -> StampOut {
    let q = s.xy + (quad_corner(i) * 2.0 - 1.0) * (s.z + 1.0);
    return StampOut(clip_of(q), s, hard);
}

// media::paint::Stamp::value.
@fragment
fn stamp_fs(in: StampOut) -> @location(0) vec4<f32> {
    let d = length(in.pos.xy - in.s.xy);
    let soft = max(in.s.z * (1.0 - clamp(in.hard, 0.0, 1.0)), 1.0);
    let v = clamp((in.s.z - d) / soft, 0.0, 1.0) * in.s.w;
    return vec4(v, 0.0, 0.0, 0.0);
}

@group(1) @binding(0) var before: texture_2d<f32>;
@group(1) @binding(1) var original: texture_2d<f32>;
@group(1) @binding(2) var mask: texture_2d<f32>;
@group(1) @binding(3) var blurred: texture_2d<f32>;
@group(1) @binding(4) var matte_before: texture_2d<f32>;

fn at(t: texture_2d<f32>, i: vec2<i32>) -> vec4<f32> {
    let size = vec2<i32>(textureDimensions(t));
    return textureLoad(t, clamp(i, vec2(0), size - 1), 0);
}

// Bilinear at index-space point q (texel centers at integers), edges held.
fn sample(t: texture_2d<f32>, q: vec2<f32>) -> vec4<f32> {
    let i = vec2<i32>(floor(q));
    let f = q - floor(q);
    let top = mix(at(t, i), at(t, i + vec2(1, 0)), f.x);
    let bottom = mix(at(t, i + vec2(0, 1)), at(t, i + vec2(1, 1)), f.x);
    return mix(top, bottom, f.y);
}

// A Gaussian of sigma S.tool.w along `dir`, taps out to three of them (media::effects),
// its weights by recurrence (w(k+1) = w(k) q(k), q(k+1) = q(k) exp(-1/sigma^2)) and its
// taps in pairs either side.
fn gauss(p: vec2<i32>, dir: vec2<i32>) -> vec4<f32> {
    let sigma = S.tool.w;
    let r = max(i32(ceil(3.0 * sigma)), 1);
    let a = 1.0 / (2.0 * sigma * sigma);
    var acc = at(before, p);
    var total = 1.0;
    var w = 1.0;
    var q = exp(-a);
    let qq = exp(-2.0 * a);
    for (var k = 1; k <= r; k++) {
        w *= q;
        q *= qq;
        acc += (at(before, p + dir * k) + at(before, p - dir * k)) * w;
        total += 2.0 * w;
    }
    return acc / total;
}

@fragment
fn blur_across_fs(@builtin(position) pos: vec4<f32>) -> @location(0) vec4<f32> {
    return gauss(vec2<i32>(pos.xy), vec2(1, 0));
}

// The second pass reads the first's texture (bound as `before`).
@fragment
fn blur_down_fs(@builtin(position) pos: vec4<f32>) -> @location(0) vec4<f32> {
    return gauss(vec2<i32>(pos.xy), vec2(0, 1));
}

// The tool through the mask, into the picture.
@fragment
fn colour_fs(@builtin(position) pos: vec4<f32>) -> @location(0) vec4<f32> {
    let p = vec2<i32>(pos.xy);
    let b = at(before, p);
    let k = at(mask, p).x;
    if (k <= 0.0) {
        return b;
    }
    let q = vec2<f32>(p) + S.offset.xy;
    var to = b;
    switch u32(S.tool.x) {
        case 0u: { to = vec4(S.colour.xyz, 1.0); }
        case 1u, 3u: { to = sample(before, q); }
        case 2u: { to = at(blurred, p); }
        case 4u: { to = sample(before, q) + at(blurred, p) - sample(blurred, q); }
        case 6u: { to = at(original, p); }
        default: { to = b; }
    }
    return b + (to - b) * k;
}

// The tool through the mask, into the painted matte.
@fragment
fn matte_fs(@builtin(position) pos: vec4<f32>) -> @location(0) vec4<f32> {
    let p = vec2<i32>(pos.xy);
    let v = at(matte_before, p).x;
    let k = at(mask, p).x;
    var to = v;
    if (u32(S.tool.x) == 5u) {
        to = select(1.0, 0.0, S.tool.y > 0.5);
    } else if (u32(S.tool.x) == 6u) {
        to = 0.0;
    }
    let r = v + (to - v) * k;
    return vec4(r, 0.0, 0.0, 0.0);
}

// Corner `i` of the two triangles covering a unit square, (0,0) (1,0) (0,1) (0,1) (1,0)
// (1,1): bit i of each mask. Not an array: naga gives an array held in a local or
// private variable a buffer layout (ArrayStride), which SPIR-V 1.6 (what wgpu writes on
// Vulkan 1.3) doesn't allow there (VUID-StandaloneSpirv-None-10684).
fn quad_corner(i: u32) -> vec2<f32> {
    return vec2(f32((0x32u >> i) & 1u), f32((0x2Cu >> i) & 1u));
}
