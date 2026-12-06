// A layer's drawn shapes (media::matte, splines and polygons) and matte pictures, each
// into a layer of its shape texture; a drawn shape as media::matte::Outline::value reckons them: the winding (z) from a fan
// of triangles off the outline's first corner, each adding its turn's sign; and each
// straight piece of the outline drawn as a band as wide as its feather, keeping the most
// an outside piece covers (x) and the most an inside piece takes away (y). layer.wgsl
// reads x outside the outline, 1 - y inside it.

struct Frame {
    // The texture's top left in canvas pixels, and its size.
    at: vec2<f32>,
    size: vec2<f32>,
}

@group(0) @binding(0) var<uniform> F: Frame;

fn clip(q: vec2<f32>) -> vec4<f32> {
    let u = (q - F.at) / F.size;
    return vec4(u.x * 2.0 - 1.0, 1.0 - u.y * 2.0, 0.0, 1.0);
}

struct Turn {
    @builtin(position) pos: vec4<f32>,
    @location(0) @interpolate(flat) sign: f32,
}

@vertex
fn winding_vs(@location(0) q: vec2<f32>, @location(1) sign: f32) -> Turn {
    return Turn(clip(q), sign);
}

@fragment
fn winding_fs(in: Turn) -> @location(0) vec4<f32> {
    return vec4(0.0, 0.0, in.sign, 0.0);
}

struct Band {
    @builtin(position) pos: vec4<f32>,
    @location(0) @interpolate(flat) ab: vec4<f32>,
    // Inner and outer feather at a, then at b.
    @location(1) @interpolate(flat) f: vec4<f32>,
}

// Instance: a piece from a to b, its feathers at each end; six corners of the band round
// it, as wide as its widest feather and a pixel.
@vertex
fn band_vs(@builtin(vertex_index) i: u32, @location(0) ab: vec4<f32>, @location(1) f: vec4<f32>) -> Band {
    let a = ab.xy;
    let b = ab.zw;
    let r = max(max(f.x, f.y), max(f.z, f.w)) + 1.0;
    var along = b - a;
    let len = length(along);
    if (len > 0.0) {
        along = along / len;
    } else {
        along = vec2(1.0, 0.0);
    }
    let across = vec2(-along.y, along.x);
    // (0,-1) (1,-1) (1,1) (0,-1) (1,1) (0,1): bit i of each mask, y to -1..1 (not an array:
    // see quad_corner in blit.wgsl, VUID-StandaloneSpirv-None-10684).
    let c = vec2(f32((0x16u >> i) & 1u), f32((0x34u >> i) & 1u) * 2.0 - 1.0);
    let start = a - along * r;
    let q = start + along * (len + 2.0 * r) * c.x + across * r * c.y;
    return Band(clip(q), ab, f);
}

@fragment
fn band_fs(in: Band) -> @location(0) vec4<f32> {
    let p = F.at + in.pos.xy;
    let a = in.ab.xy;
    let b = in.ab.zw;
    let ab = b - a;
    let len2 = dot(ab, ab);
    var t = 0.0;
    if (len2 > 0.0) {
        t = clamp(dot(p - a, ab) / len2, 0.0, 1.0);
    }
    let d = length(p - a - ab * t);
    let i = mix(in.f.x, in.f.z, t);
    let o = mix(in.f.y, in.f.w, t);
    let outside = clamp((o - d) / (i + o), 0.0, 1.0);
    let inside = 1.0 - clamp((o + d) / (i + o), 0.0, 1.0);
    return vec4(outside, inside, 0.0, 0.0);
}

// A matte's picture (an automatic mask's, a rendered matte's) over the placed picture,
// read between its pixels' centers as media::matte::images::Grey::at reads it: its value
// in x (z 0, so layer.wgsl reads x).
struct Placed {
    // The placed picture: x, y, width, height in canvas pixels.
    dst: vec4<f32>,
}

@group(1) @binding(0) var picture: texture_2d<f32>;
@group(1) @binding(1) var<uniform> P: Placed;

@vertex
fn picture_vs(@builtin(vertex_index) i: u32) -> @builtin(position) vec4<f32> {
    // (-1,-1) (3,-1) (-1,3), one triangle over the whole target (not an array: see
    // quad_corner in blit.wgsl).
    return vec4(select(-1.0, 3.0, i == 1u), select(-1.0, 3.0, i == 2u), 0.0, 1.0);
}

@fragment
fn picture_fs(@builtin(position) pos: vec4<f32>) -> @location(0) vec4<f32> {
    let p = F.at + pos.xy;
    let uv = (p - P.dst.xy) / P.dst.zw;
    let size = vec2<i32>(textureDimensions(picture));
    let x = uv * vec2<f32>(size) - vec2(0.5);
    let x0 = floor(x);
    let f = x - x0;
    let i0 = vec2<i32>(x0);
    let hi = size - vec2(1);
    let a = textureLoad(picture, clamp(i0, vec2(0), hi), 0).x;
    let b = textureLoad(picture, clamp(i0 + vec2(1, 0), vec2(0), hi), 0).x;
    let c = textureLoad(picture, clamp(i0 + vec2(0, 1), vec2(0), hi), 0).x;
    let d = textureLoad(picture, clamp(i0 + vec2(1, 1), vec2(0), hi), 0).x;
    let v = mix(mix(a, b, f.x), mix(c, d, f.x), f.y);
    return vec4(v, 0.0, 0.0, 0.0);
}
