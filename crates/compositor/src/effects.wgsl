// One pass of an item's effects (media::effects on the CPU): from one texture of its
// picture into another, color premultiplied by alpha. A blur is two passes (across,
// then down); a wide one is done on a smaller copy (halved one way or both, a few times)
// and scaled back up, so its cost stays near a narrow one's.

struct Pass {
    // What it does: 0 copy, 1 halve, 2 blur across, 3 blur down, 4 scale up, 5 sharpen,
    // 6 vignette, 7 mosaic's cells; then how much it halves or scales up across and down
    // (as powers of two), unused.
    kind: vec4<f32>,
    // Its settings: a blur's standard deviation in texels; sharpen's amount; the
    // vignette's amount, size, feather, roundness; the mosaic's cell in texels.
    p: vec4<f32>,
    // The output's width and height; the picture's full width and height.
    size: vec4<f32>,
    // A key's more settings: softness, saturation low and high; brightness low and
    // high, clip black and white.
    q0: vec4<f32>,
    q1: vec4<f32>,
}

@group(0) @binding(0) var<uniform> P: Pass;
@group(0) @binding(1) var src: texture_2d<f32>;
@group(0) @binding(2) var aux: texture_2d<f32>;

struct VsOut {
    @builtin(position) pos: vec4<f32>,
}

@vertex
fn effect_vs(@builtin(vertex_index) i: u32) -> VsOut {
    let c = quad_corner(i);
    return VsOut(vec4(c.x * 2.0 - 1.0, 1.0 - c.y * 2.0, 0.0, 1.0));
}

fn at(t: texture_2d<f32>, i: vec2<i32>) -> vec4<f32> {
    let size = vec2<i32>(textureDimensions(t));
    return textureLoad(t, clamp(i, vec2(0), size - 1), 0);
}

// Bilinear at index-space point q (texel centers at integers), edges clamped.
fn sample(t: texture_2d<f32>, q: vec2<f32>) -> vec4<f32> {
    let i = vec2<i32>(floor(q));
    let f = q - floor(q);
    let top = mix(at(t, i), at(t, i + vec2(1, 0)), f.x);
    let bottom = mix(at(t, i + vec2(0, 1)), at(t, i + vec2(1, 1)), f.x);
    return mix(top, bottom, f.y);
}

// A Gaussian of `sigma` texels along `dir`, taps out to three of them (at most 64).
fn gauss(p: vec2<i32>, dir: vec2<i32>, sigma: f32) -> vec4<f32> {
    let r = min(i32(ceil(3.0 * sigma)), 64);
    var acc = vec4(0.0);
    var total = 0.0;
    for (var k = -r; k <= r; k++) {
        let w = exp(-f32(k * k) / (2.0 * sigma * sigma));
        acc += at(src, p + dir * k) * w;
        total += w;
    }
    return acc / total;
}

// media::key's ramp: 0 below a, 1 from b, straight between.
fn ramp(x: f32, a: f32, b: f32) -> f32 {
    return clamp((x - a) / max(b - a, 1e-5), 0.0, 1.0);
}

const LUMA = vec3(0.2126, 0.7152, 0.0722);

fn chroma(c: vec3<f32>) -> vec2<f32> {
    let y = dot(c, LUMA);
    return vec2((c.z - y) / 1.8556, (c.x - y) / 1.5748);
}

// media::key::Key::value: the matte at this pixel before its refinement.
fn key_value(c4: vec4<f32>, r: vec3<f32>) -> f32 {
    let s = max(P.q0.x, 0.0);
    let tol = P.p.w;
    var v = 0.0;
    switch u32(P.kind.y) {
        case 0u: {
            if (c4.w <= 0.0) {
                return 0.0;
            }
            let c = c4.xyz / c4.w;
            let k = chroma(P.p.xyz);
            let strength = max(length(k), 1e-4);
            let p = chroma(c);
            let d = length(p - k) / strength;
            let near = 1.0 - ramp(d, tol, tol + s);
            let sat = length(p) / strength;
            let y = dot(c, LUMA);
            let ws = ramp(sat, P.q0.y - s, P.q0.y) * (1.0 - ramp(sat, P.q0.z, P.q0.z + s));
            let wy = ramp(y, P.q1.x - s, P.q1.x) * (1.0 - ramp(y, P.q1.y, P.q1.y + s));
            v = 1.0 - near * ws * wy;
        }
        case 1u: {
            let y = dot(c4.xyz, LUMA);
            v = ramp(y, P.q1.x, P.q1.x + s) * (1.0 - ramp(y, P.q1.y, P.q1.y + s));
        }
        default: {
            var d = 0.0;
            if (P.kind.z > 0.5) {
                d = abs(dot(c4.xyz, LUMA) - dot(r, LUMA));
            } else {
                d = length(c4.xyz - r) / sqrt(3.0);
            }
            v = ramp(d, tol, tol + s);
        }
    }
    return ramp(v, P.q1.z, P.q1.w);
}

// The most (or least) of x over the texels within `r` of p along `dir`, inside the picture
// (media::matte::images' extreme: a window cut at the edges).
fn extreme(p: vec2<i32>, dir: vec2<i32>, r: i32, most: bool, ch: i32) -> f32 {
    let size = vec2<i32>(textureDimensions(src));
    var best = textureLoad(src, p, 0)[ch];
    for (var k = -r; k <= r; k++) {
        let q = p + dir * k;
        if (any(q < vec2(0)) || any(q >= size)) {
            continue;
        }
        let v = textureLoad(src, q, 0)[ch];
        if (most) {
            best = max(best, v);
        } else {
            best = min(best, v);
        }
    }
    return best;
}

// A box of reach r along dir, edges held (media::matte::images' boxed).
fn boxed(p: vec2<i32>, dir: vec2<i32>, r: i32) -> f32 {
    var acc = 0.0;
    for (var k = -r; k <= r; k++) {
        acc += at(src, p + dir * k).x;
    }
    return acc / f32(2 * r + 1);
}

// media::effects::vignette_at, the picture `size` texels.
fn vignette_at(pos: vec2<f32>, size: vec2<f32>) -> f32 {
    let a = size.x / size.y;
    let sx = 1.0 + (a - 1.0) * P.p.w;
    let u = vec2((pos.x / size.x * 2.0 - 1.0) * sx, pos.y / size.y * 2.0 - 1.0);
    let d = length(u) / sqrt(sx * sx + 1.0);
    let t = clamp((d - P.p.y) / max(P.p.z, 1e-3), 0.0, 1.0);
    return t * t * (3.0 - 2.0 * t);
}

@fragment
fn effect_fs(in: VsOut) -> @location(0) vec4<f32> {
    let p = vec2<i32>(in.pos.xy);
    let kind = u32(P.kind.x);
    switch kind {
        case 1u: {
            // Halved: each output texel the mean of the two (or four) it covers.
            let f = vec2<i32>(i32(P.kind.y) + 1, i32(P.kind.z) + 1);
            let o = p * f;
            var acc = vec4(0.0);
            for (var y = 0; y < f.y; y++) {
                for (var x = 0; x < f.x; x++) {
                    acc += at(src, o + vec2(x, y));
                }
            }
            return acc / f32(f.x * f.y);
        }
        case 2u: {
            return gauss(p, vec2(1, 0), P.p.x);
        }
        case 3u: {
            return gauss(p, vec2(0, 1), P.p.x);
        }
        case 4u: {
            // Back up from a copy 2^kind.y across and 2^kind.z down smaller.
            let k = vec2(exp2(P.kind.y), exp2(P.kind.z));
            return sample(src, in.pos.xy / k - vec2(0.5));
        }
        case 5u: {
            let a = at(src, p);
            return a + P.p.x * (a - at(aux, p));
        }
        case 6u: {
            let c = at(src, p);
            if (c.w <= 0.0) {
                return c;
            }
            let t = vignette_at(in.pos.xy, P.size.zw);
            let k = P.p.x * t;
            var s = c.xyz / c.w;
            if (k < 0.0) {
                s = s * (1.0 + k);
            } else {
                s = s + (1.0 - s) * k;
            }
            return vec4(s * c.w, c.w);
        }
        case 7u: {
            // Each cell the softened picture at its center.
            let cell = P.p.x;
            let centre = (floor(in.pos.xy / cell) + 0.5) * cell - vec2(0.5);
            return sample(src, centre);
        }
        case 8u: {
            // media::effects::despilled.
            var c = at(src, p);
            let ch = i32(min(round(P.p.x), 2.0));
            let o1 = c[(ch + 1) % 3];
            let o2 = c[(ch + 2) % 3];
            var limit = (o1 + o2) / 2.0;
            if (P.p.z >= 0.5) {
                limit = max(o1, o2);
            }
            c[ch] = c[ch] - clamp(P.p.y, 0.0, 1.0) * max(c[ch] - limit, 0.0);
            return c;
        }
        case 9u: {
            let v = key_value(at(src, p), at(aux, p).xyz);
            return vec4(v, v, v, 1.0);
        }
        case 10u: {
            // The grow's whole reaches either side, across: x the lower, y the higher.
            let most = P.p.z > 0.5;
            return vec4(extreme(p, vec2(1, 0), i32(P.p.x), most, 0), extreme(p, vec2(1, 0), i32(P.p.y), most, 0), 0.0, 1.0);
        }
        case 11u: {
            // Then down, the two blended by the fraction.
            let most = P.p.z > 0.5;
            let v = mix(extreme(p, vec2(0, 1), i32(P.p.x), most, 0), extreme(p, vec2(0, 1), i32(P.p.y), most, 1), P.p.w);
            return vec4(v, v, v, 1.0);
        }
        case 12u: {
            let v = boxed(p, vec2(1, 0), i32(P.p.x));
            return vec4(v, v, v, 1.0);
        }
        case 13u: {
            let v = boxed(p, vec2(0, 1), i32(P.p.x));
            return vec4(v, v, v, 1.0);
        }
        case 14u: {
            var g = 1.0;
            if (P.p.x > 0.0) {
                g = 1.0 / P.p.x;
            }
            let v = pow(clamp(at(src, p).x, 0.0, 1.0), g);
            return vec4(v, v, v, 1.0);
        }
        default: {
            return at(src, p);
        }
    }
}

// Corner `i` of the two triangles covering a unit square, (0,0) (1,0) (0,1) (0,1) (1,0)
// (1,1): bit i of each mask. Not an array: naga gives an array held in a local or
// private variable a buffer layout (ArrayStride), which SPIR-V 1.6 (what wgpu writes on
// Vulkan 1.3) doesn't allow there (VUID-StandaloneSpirv-None-10684).
fn quad_corner(i: u32) -> vec2<f32> {
    return vec2(f32((0x32u >> i) & 1u), f32((0x2Cu >> i) & 1u));
}
