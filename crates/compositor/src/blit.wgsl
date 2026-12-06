// Display: the canvas into a window, letterboxed, bilinear; through the view LUT when
// there is one (an HDR sequence shown on an ordinary screen, tone mapped).

struct VsOut {
    @builtin(position) pos: vec4<f32>,
}

// Two triangles covering a rectangle given in target pixels. `size` is the target size.
fn quad(i: u32, rect: vec4<f32>, size: vec2<f32>) -> vec4<f32> {
    let px = rect.xy + quad_corner(i) * rect.zw;
    let ndc = vec2(px.x / size.x * 2.0 - 1.0, 1.0 - px.y / size.y * 2.0);
    return vec4(ndc, 0.0, 1.0);
}

struct Blit {
    // Where the canvas goes in the target, in target pixels.
    dst: vec4<f32>,
    // Target width and height, canvas width and height.
    size: vec4<f32>,
    // The view LUT: x 1 when the picture goes through it, y and z the range its
    // entries run over. x 2: through the ACES output transform for Rec. 709 instead
    // (`aces_rec709`, which the color crate writes after this file's own code). x 3:
    // through that transform, then the LUT (a viewing LUT made for Rec. 709).
    view: vec4<f32>,
}

// Off for a float target: a scope's sample keeps values past black and white.
override clamped: bool = true;

@group(0) @binding(0) var<uniform> B: Blit;
@group(0) @binding(1) var canvas_tex: texture_2d<f32>;
@group(0) @binding(2) var view_lut: texture_3d<f32>;

// A color through the view LUT: tetrahedral, as layer.wgsl's `through` and
// compositor::lut::Cube::apply on the CPU.
fn viewed(c: vec3<f32>, lo: f32, hi: f32) -> vec3<f32> {
    let n = i32(textureDimensions(view_lut).x);
    let p = clamp((c - lo) / (hi - lo), vec3(0.0), vec3(1.0)) * f32(n - 1);
    let i = min(vec3<i32>(floor(p)), vec3(n - 2));
    let f = p - vec3<f32>(i);
    let c000 = textureLoad(view_lut, i, 0).xyz;
    let c111 = textureLoad(view_lut, i + vec3(1, 1, 1), 0).xyz;
    if (f.x > f.y) {
        if (f.y > f.z) {
            return (1.0 - f.x) * c000 + (f.x - f.y) * textureLoad(view_lut, i + vec3(1, 0, 0), 0).xyz + (f.y - f.z) * textureLoad(view_lut, i + vec3(1, 1, 0), 0).xyz + f.z * c111;
        }
        if (f.x > f.z) {
            return (1.0 - f.x) * c000 + (f.x - f.z) * textureLoad(view_lut, i + vec3(1, 0, 0), 0).xyz + (f.z - f.y) * textureLoad(view_lut, i + vec3(1, 0, 1), 0).xyz + f.y * c111;
        }
        return (1.0 - f.z) * c000 + (f.z - f.x) * textureLoad(view_lut, i + vec3(0, 0, 1), 0).xyz + (f.x - f.y) * textureLoad(view_lut, i + vec3(1, 0, 1), 0).xyz + f.y * c111;
    }
    if (f.z > f.y) {
        return (1.0 - f.z) * c000 + (f.z - f.y) * textureLoad(view_lut, i + vec3(0, 0, 1), 0).xyz + (f.y - f.x) * textureLoad(view_lut, i + vec3(0, 1, 1), 0).xyz + f.x * c111;
    }
    if (f.z > f.x) {
        return (1.0 - f.y) * c000 + (f.y - f.z) * textureLoad(view_lut, i + vec3(0, 1, 0), 0).xyz + (f.z - f.x) * textureLoad(view_lut, i + vec3(0, 1, 1), 0).xyz + f.x * c111;
    }
    return (1.0 - f.y) * c000 + (f.y - f.x) * textureLoad(view_lut, i + vec3(0, 1, 0), 0).xyz + (f.x - f.z) * textureLoad(view_lut, i + vec3(1, 1, 0), 0).xyz + f.z * c111;
}

@vertex
fn blit_vs(@builtin(vertex_index) i: u32) -> VsOut {
    return VsOut(quad(i, B.dst, B.size.xy));
}

@fragment
fn blit_fs(in: VsOut) -> @location(0) vec4<f32> {
    let q = (in.pos.xy - B.dst.xy) * (B.size.zw / B.dst.zw) - vec2(0.5);
    let size = vec2<i32>(textureDimensions(canvas_tex));
    let i0 = vec2<i32>(floor(q));
    let f = q - floor(q);
    let a = clamp(i0, vec2(0), size - 1);
    let b = clamp(i0 + 1, vec2(0), size - 1);
    let top = mix(textureLoad(canvas_tex, vec2(a.x, a.y), 0), textureLoad(canvas_tex, vec2(b.x, a.y), 0), f.x);
    let bottom = mix(textureLoad(canvas_tex, vec2(a.x, b.y), 0), textureLoad(canvas_tex, vec2(b.x, b.y), 0), f.x);
    var c = mix(top, bottom, f.y);
    if (B.view.x > 2.5) {
        c = vec4(viewed(aces_rec709(c.rgb), B.view.y, B.view.z), c.a);
    } else if (B.view.x > 1.5) {
        c = vec4(aces_rec709(c.rgb), c.a);
    } else if (B.view.x > 0.5) {
        c = vec4(viewed(c.rgb, B.view.y, B.view.z), c.a);
    }
    if (clamped) {
        return clamp(c, vec4(0.0), vec4(1.0));
    }
    return c;
}

// Corner `i` of the two triangles covering a unit square, (0,0) (1,0) (0,1) (0,1) (1,0)
// (1,1): bit i of each mask. Not an array: naga gives an array held in a local or
// private variable a buffer layout (ArrayStride), which SPIR-V 1.6 (what wgpu writes on
// Vulkan 1.3) doesn't allow there (VUID-StandaloneSpirv-None-10684).
fn quad_corner(i: u32) -> vec2<f32> {
    return vec2(f32((0x32u >> i) & 1u), f32((0x2Cu >> i) & 1u));
}
