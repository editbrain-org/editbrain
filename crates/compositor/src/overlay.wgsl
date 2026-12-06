// Marks over the picture in a window (overlay.rs): triangles already in normalized
// device coordinates, each vertex its color, blended over what is there.

struct VsIn {
    @location(0) pos: vec2<f32>,
    @location(1) colour: vec4<f32>,
}

struct VsOut {
    @builtin(position) pos: vec4<f32>,
    @location(0) colour: vec4<f32>,
}

@vertex
fn overlay_vs(v: VsIn) -> VsOut {
    return VsOut(vec4(v.pos, 0.0, 1.0), v.colour);
}

@fragment
fn overlay_fs(in: VsOut) -> @location(0) vec4<f32> {
    return in.colour;
}
