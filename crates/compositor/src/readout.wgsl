// Output: the canvas placed on a frame of the render's size, scaled with an area filter
// (cropped, fitted with black bars, or fitted over a blurred fill of itself), then made
// BT.709 limited-range Y'CbCr code values in the planes the encoder takes. Every read is
// textureLoad, so a full-float canvas needs no filtering feature.

struct Place {
    // Where the canvas lands on the target, in target pixels: x, y, width, height.
    dst: vec4<f32>,
    // Where the blurred fill lands: the canvas filled over the target.
    fill: vec4<f32>,
    // Canvas width and height, then the source's (canvas or blurred) width and height.
    size: vec4<f32>,
    // x: 1 to draw the blurred fill behind the canvas.
    opts: vec4<f32>,
}

@group(0) @binding(0) var<uniform> P: Place;
@group(0) @binding(1) var canvas: texture_2d<f32>;
@group(0) @binding(2) var blurred: texture_2d<f32>;

// The output frame, for the conversion passes.
@group(0) @binding(3) var rgb: texture_2d<f32>;

// Set for a half-float target: round to the nearest half first, as layer.wgsl does.
override half_target: bool = false;
// Planes of 10-bit samples rather than 8.
override ten_bit: bool = false;
// Chroma halved vertically too (4:2:0), not only across (4:2:2).
override half_height: bool = false;
// Full-range R'G'B' planes (G in the first, then B and R, all full size), not Y'CbCr.
override rgb_planes: bool = false;
// Y'CbCr by BT.2020's weights (an HDR sequence's), not BT.709's.
override bt2020: bool = false;
// The canvas's alpha kept in the output frame (an item render's), not made opaque.
override keep_alpha: bool = false;

struct VsOut {
    @builtin(position) pos: vec4<f32>,
}

// One triangle covering the whole target.
@vertex
fn full_vs(@builtin(vertex_index) i: u32) -> VsOut {
    let p = vec2(f32((i << 1u) & 2u), f32(i & 2u));
    return VsOut(vec4(p * 2.0 - 1.0, 0.0, 1.0));
}

// Bilinear read at index-space position q (texel centers at integers), edges clamped.
fn bilinear(t: texture_2d<f32>, q: vec2<f32>) -> vec4<f32> {
    let last = vec2<i32>(textureDimensions(t)) - 1;
    let f = floor(q);
    let w = q - f;
    let i = vec2<i32>(f);
    let top = mix(textureLoad(t, clamp(i, vec2(0), last), 0), textureLoad(t, clamp(i + vec2(1, 0), vec2(0), last), 0), w.x);
    let bottom = mix(textureLoad(t, clamp(i + vec2(0, 1), vec2(0), last), 0), textureLoad(t, clamp(i + vec2(1, 1), vec2(0), last), 0), w.x);
    return mix(top, bottom, w.y);
}

// The mean of `t` over one target pixel's footprint: `p` its center in t's pixels
// (centers at .5), `k` t's pixels a target pixel. Up to 8 by 8 bilinear taps; one where
// the target is the larger (enlarging).
fn area(t: texture_2d<f32>, p: vec2<f32>, k: vec2<f32>) -> vec4<f32> {
    let n = clamp(ceil(k), vec2(1.0), vec2(8.0));
    var sum = vec4(0.0);
    for (var y = 0.0; y < n.y; y += 1.0) {
        for (var x = 0.0; x < n.x; x += 1.0) {
            let q = p + ((vec2(x, y) + 0.5) / n - 0.5) * k;
            sum += bilinear(t, q - 0.5);
        }
    }
    return sum / (n.x * n.y);
}

fn out(c: vec3<f32>) -> vec4<f32> {
    if (half_target) {
        return vec4(quantizeToF16(c), 1.0);
    }
    return vec4(c, 1.0);
}

// The blurred fill's source: the canvas shrunk with the area filter.
@fragment
fn shrink_fs(v: VsOut) -> @location(0) vec4<f32> {
    let k = P.size.xy / P.size.zw;
    return out(area(canvas, v.pos.xy * k, k).rgb);
}

// The output frame in R'G'B'.
@fragment
fn place_fs(v: VsOut) -> @location(0) vec4<f32> {
    let p = v.pos.xy;
    if (all(p >= P.dst.xy) && all(p < P.dst.xy + P.dst.zw)) {
        let k = P.size.xy / P.dst.zw;
        let c = area(canvas, (p - P.dst.xy) * k, k);
        if (keep_alpha) {
            return vec4(out(c.rgb).rgb, c.a);
        }
        return out(c.rgb);
    }
    if (keep_alpha) {
        return vec4(0.0);
    }
    if (P.opts.x > 0.5) {
        // The shrunk canvas enlarged, smoothed by a 3 by 3 tent of its own texels.
        let s = (p - P.fill.xy) * P.size.zw / P.fill.zw - 0.5;
        var sum = vec3(0.0);
        for (var y = -1.0; y <= 1.0; y += 1.0) {
            for (var x = -1.0; x <= 1.0; x += 1.0) {
                let w = (2.0 - abs(x)) * (2.0 - abs(y));
                sum += w * bilinear(blurred, s + vec2(x, y)).rgb;
            }
        }
        return out(sum / 16.0);
    }
    return vec4(0.0, 0.0, 0.0, 1.0);
}

fn code(v: f32, lo: f32, range: f32) -> u32 {
    let s = select(1.0, 4.0, ten_bit);
    return u32(clamp(round((lo + range * v) * s), 0.0, select(255.0, 1023.0, ten_bit)));
}

fn luma(c: vec3<f32>) -> f32 {
    return dot(c, select(vec3(0.2126, 0.7152, 0.0722), vec3(0.2627, 0.6780, 0.0593), bt2020));
}

// A full-range code value.
fn full(v: f32) -> u32 {
    let top = select(255.0, 1023.0, ten_bit);
    return u32(clamp(round(v * top), 0.0, top));
}

@fragment
fn y_fs(v: VsOut) -> @location(0) u32 {
    let c = textureLoad(rgb, vec2<i32>(v.pos.xy), 0).rgb;
    if (rgb_planes) {
        return full(c.g);
    }
    return code(luma(c), 16.0, 219.0);
}

struct Chroma {
    @location(0) cb: u32,
    @location(1) cr: u32,
}

// Cb and Cr of the mean of the two (4:2:2) or four (4:2:0) pixels a chroma sample covers.
@fragment
fn c_fs(v: VsOut) -> Chroma {
    if (rgb_planes) {
        let p = textureLoad(rgb, vec2<i32>(v.pos.xy), 0).rgb;
        return Chroma(full(p.b), full(p.r));
    }
    let i = vec2<i32>(v.pos.xy) * vec2(2, select(1, 2, half_height));
    var c = textureLoad(rgb, i, 0).rgb + textureLoad(rgb, i + vec2(1, 0), 0).rgb;
    var n = 2.0;
    if (half_height) {
        c += textureLoad(rgb, i + vec2(0, 1), 0).rgb + textureLoad(rgb, i + vec2(1, 1), 0).rgb;
        n = 4.0;
    }
    c /= n;
    let y = luma(c);
    // Over 2 (1 - Kb) and 2 (1 - Kr).
    return Chroma(code((c.b - y) / select(1.8556, 1.8814, bt2020), 128.0, 224.0), code((c.r - y) / select(1.5748, 1.4746, bt2020), 128.0, 224.0));
}

// The output frame's alpha as a full-range 16-bit gray (FFmpeg's gray16le).
@fragment
fn a_fs(v: VsOut) -> @location(0) u32 {
    let a = textureLoad(rgb, vec2<i32>(v.pos.xy), 0).a;
    return u32(clamp(round(a * 65535.0), 0.0, 65535.0));
}
