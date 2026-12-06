//! An item's effects on the GPU: its corrected picture drawn into a texture of its own
//! (premultiplied), each effect a pass or a few from one texture into another
//! (effects.wgsl), and the last texture drawn on the canvas by the layer's Transform, mask
//! and compositing (layer.wgsl's `layer_fx_blend`). As media::effects does on the CPU.
//!
//! A key (media::key) is passes too, after the effects, from the picture they leave: the
//! pull into a texture of its own, then its refinement as media::matte::images::
//! refine_values does it (the square's most or least across then down, for the whole
//! reaches either side of the grow, blended; three box blurs across and down; the gamma),
//! each key in two textures of its own; the compositor then draws the result into the
//! key's layer of the shape texture. Despill is a pass of the effects.
//!
//! A blur is two passes, across then down, with taps out to three standard deviations.
//! A wide one is done on a copy halved a few times (that way only, for a blur one way)
//! and scaled back up, its deviation there made smaller by what halving and scaling up
//! add, so a blur of 200 pixels costs about what one of 8 does.

use std::collections::HashMap;

use bytemuck::{Pod, Zeroable};
use media::effects::{EffectKind, Effects};
use media::key::{Key, Keyer};

/// One of the textures an item's passes use: halved `lx` times across and `ly` times
/// down (0, 0: the picture's own size), and which of a few at that size.
#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash)]
pub struct Tex {
    pub lx: u8,
    pub ly: u8,
    pub slot: u8,
}

impl Tex {
    pub const fn full(slot: u8) -> Tex {
        Tex { lx: 0, ly: 0, slot }
    }

    /// Its size for a picture `size` texels.
    pub fn size(&self, size: (u32, u32)) -> (u32, u32) {
        (size.0.div_ceil(1 << self.lx).max(1), size.1.div_ceil(1 << self.ly).max(1))
    }
}

/// What the picture is drawn into before its effects.
pub const START: Tex = Tex::full(0);
/// A title's shadow: its picture after its effects, blurred (its alpha is the shadow).
pub const SHADOW: Tex = Tex::full(3);

/// One pass: what it does (effects.wgsl's Pass), from `src` (and `aux`) into `dst`.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct Pass {
    pub kind: [f32; 4],
    pub p: [f32; 4],
    /// More settings (a key's).
    pub q: [[f32; 4]; 2],
    pub src: Tex,
    pub aux: Tex,
    pub dst: Tex,
}

const COPY: f32 = 0.0;
const HALVE: f32 = 1.0;
const ACROSS: f32 = 2.0;
const DOWN: f32 = 3.0;
const UP: f32 = 4.0;
const SHARPEN: f32 = 5.0;
const VIGNETTE: f32 = 6.0;
const CELLS: f32 = 7.0;
const DESPILL: f32 = 8.0;
const KEY: f32 = 9.0;
const MOST_ACROSS: f32 = 10.0;
const MOST_DOWN: f32 = 11.0;
const BOX_ACROSS: f32 = 12.0;
const BOX_DOWN: f32 = 13.0;
const GAMMA: f32 = 14.0;

/// Key `j`'s two textures, and its clean plate's.
pub fn key_tex(j: usize) -> (Tex, Tex) {
    (Tex::full(8 + 2 * j as u8), Tex::full(9 + 2 * j as u8))
}
pub fn plate_tex(j: usize) -> Tex {
    Tex::full(40 + j as u8)
}

/// The deviation in texels a blur does at full size before it is done on a halved copy.
const NARROW: f32 = 8.0;
const MOST_HALVINGS: u8 = 6;

fn pass(kind: f32, src: Tex, dst: Tex) -> Pass {
    Pass { kind: [kind, 0.0, 0.0, 0.0], p: [0.0; 4], q: [[0.0; 4]; 2], src, aux: src, dst }
}

/// How many times to halve for a blur of `sigma` texels.
fn halvings(sigma: f32) -> u8 {
    if sigma <= NARROW { 0 } else { ((sigma / NARROW).log2().ceil() as u8).min(MOST_HALVINGS) }
}

/// A blur of `sx` across and `sy` down (texels; under 0.3 none that way) from `src` into
/// `dst`, `tmp` a third full-size texture it may use.
fn blur(out: &mut Vec<Pass>, src: Tex, dst: Tex, tmp: Tex, sx: f32, sy: f32) {
    let (bx, by) = (sx >= 0.3, sy >= 0.3);
    if !bx && !by {
        out.push(pass(COPY, src, dst));
        return;
    }
    let (lx, ly) = (if bx { halvings(sx) } else { 0 }, if by { halvings(sy) } else { 0 });
    // Halving adds a two-tap box at each size, scaling up a tent: their variance comes
    // off the blur done.
    let at = |s: f32, l: u8| {
        let k = 4f32.powi(l as i32);
        ((s * s - (k - 1.0) / 12.0 - if l > 0 { k / 6.0 } else { 0.0 }).max(0.09)).sqrt() / 2f32.powi(l as i32)
    };
    let (ax, ay) = (at(sx, lx), at(sy, ly));
    let blur_pass = |kind: f32, s: f32, src: Tex, dst: Tex| Pass { p: [s, 0.0, 0.0, 0.0], ..pass(kind, src, dst) };
    if lx == 0 && ly == 0 {
        match (bx, by) {
            (true, true) => {
                out.push(blur_pass(ACROSS, ax, src, tmp));
                out.push(blur_pass(DOWN, ay, tmp, dst));
            }
            (true, false) => out.push(blur_pass(ACROSS, ax, src, dst)),
            _ => out.push(blur_pass(DOWN, ay, src, dst)),
        }
        return;
    }
    let mut cur = src;
    let (mut cx, mut cy) = (0u8, 0u8);
    while cx < lx || cy < ly {
        let (hx, hy) = (cx < lx, cy < ly);
        cx += hx as u8;
        cy += hy as u8;
        let next = Tex { lx: cx, ly: cy, slot: 0 };
        out.push(Pass { kind: [HALVE, hx as u8 as f32, hy as u8 as f32, 0.0], ..pass(HALVE, cur, next) });
        cur = next;
    }
    let other = Tex { slot: 1, ..cur };
    let mut last = cur;
    if bx {
        out.push(blur_pass(ACROSS, ax, cur, other));
        last = other;
    }
    if by {
        let to = if last == other { cur } else { other };
        out.push(blur_pass(DOWN, ay, last, to));
        last = to;
    }
    out.push(Pass { kind: [UP, lx as f32, ly as f32, 0.0], ..pass(UP, last, dst) });
}

/// What keys pull from: the picture before its first despill (a despilled screen is no
/// longer the screen), kept here when there is a despill.
pub const KEY_FROM: Tex = Tex::full(7);

/// The passes for `effects` on a picture with `texels_per_px` texels to a sequence pixel,
/// starting from `START`, and the texture that ends with the result.
pub fn plan(effects: &Effects, texels_per_px: f32) -> (Vec<Pass>, Tex) {
    let (out, cur, _) = plan_keyed(effects, texels_per_px);
    (out, cur)
}

/// As `plan`, and the texture keys pull from: the picture after its effects up to the
/// first despill (copied into KEY_FROM there, as later passes may reuse its texture).
pub fn plan_keyed(effects: &Effects, texels_per_px: f32) -> (Vec<Pass>, Tex, Tex) {
    let mut out = Vec::new();
    let mut cur = START;
    let mut key_from = None;
    for e in effects.as_slice().iter().filter(|e| e.acts()) {
        if e.kind == EffectKind::Despill && key_from.is_none() {
            out.push(pass(COPY, cur, KEY_FROM));
            key_from = Some(KEY_FROM);
        }
        let free: Vec<Tex> = (0..3).map(Tex::full).filter(|t| *t != cur).collect();
        let k = texels_per_px;
        cur = match e.kind {
            EffectKind::Blur => {
                let s = e.p[0] * k;
                let (sx, sy) = match e.p[1] as u32 {
                    1 => (s, 0.0),
                    2 => (0.0, s),
                    _ => (s, s),
                };
                blur(&mut out, cur, free[0], free[1], sx, sy);
                free[0]
            }
            EffectKind::Sharpen => {
                let s = e.p[1] * k;
                blur(&mut out, cur, free[0], free[1], s, s);
                out.push(Pass { p: [e.p[0], 0.0, 0.0, 0.0], aux: free[0], ..pass(SHARPEN, cur, free[1]) });
                free[1]
            }
            EffectKind::Vignette => {
                out.push(Pass { p: e.p, ..pass(VIGNETTE, cur, free[0]) });
                free[0]
            }
            EffectKind::Mosaic => {
                let cell = e.p[0] * k;
                blur(&mut out, cur, free[0], free[1], cell / 3.0, cell / 3.0);
                out.push(Pass { p: [cell, 0.0, 0.0, 0.0], ..pass(CELLS, free[0], free[1]) });
                free[1]
            }
            EffectKind::Despill => {
                out.push(Pass { p: e.p, ..pass(DESPILL, cur, free[0]) });
                free[0]
            }
        };
    }
    let from = key_from.unwrap_or(cur);
    (out, cur, from)
}

/// The passes that pull key `j` (`key`) from the picture in `from` and refine it, its
/// refinement's pixels `scale` texels each (a proxy's picture is smaller); the texture
/// holding the matte at the end.
pub fn plan_key(out: &mut Vec<Pass>, from: Tex, j: usize, key: &Key, scale: f32) -> Tex {
    let (a, b) = key_tex(j);
    let k = key;
    out.push(Pass {
        kind: [KEY, k.keyer.code() as f32, if k.luma_only { 1.0 } else { 0.0 }, 0.0],
        p: [k.colour[0], k.colour[1], k.colour[2], k.tolerance],
        q: [[k.softness, k.saturation[0], k.saturation[1], 0.0], [k.brightness[0], k.brightness[1], k.clip[0], k.clip[1]]],
        src: from,
        aux: if k.keyer == Keyer::Difference { plate_tex(j) } else { from },
        dst: a,
    });
    let mut cur = a;
    let other = |t: Tex| if t == a { b } else { a };
    if k.grow != 0.0 {
        let r = k.grow.abs() * scale;
        let (lo, hi) = (r.floor(), r.ceil());
        let most = if k.grow > 0.0 { 1.0 } else { 0.0 };
        out.push(Pass { p: [lo, hi, most, r - lo], ..pass(MOST_ACROSS, cur, other(cur)) });
        cur = other(cur);
        out.push(Pass { p: [lo, hi, most, r - lo], ..pass(MOST_DOWN, cur, other(cur)) });
        cur = other(cur);
    }
    if k.blur > 0.0 {
        let r = media::matte::images::soften_reach(k.blur * scale) as f32;
        for _ in 0..3 {
            out.push(Pass { p: [r, 0.0, 0.0, 0.0], ..pass(BOX_ACROSS, cur, other(cur)) });
            cur = other(cur);
            out.push(Pass { p: [r, 0.0, 0.0, 0.0], ..pass(BOX_DOWN, cur, other(cur)) });
            cur = other(cur);
        }
    }
    if (k.gamma - 1.0).abs() > 1e-6 {
        out.push(Pass { p: [k.gamma, 0.0, 0.0, 0.0], ..pass(GAMMA, cur, other(cur)) });
        cur = other(cur);
    }
    cur
}

/// The passes that blur the picture as it is in `from` (after its effects) into
/// `SHADOW` by `sigma` texels: a shadow that follows a title's letters.
pub fn plan_shadow(out: &mut Vec<Pass>, from: Tex, sigma: f32) {
    blur(out, from, SHADOW, Tex::full(4), sigma, sigma);
}

/// effects.wgsl's Pass.
#[repr(C)]
#[derive(Clone, Copy, Pod, Zeroable)]
struct PassUniform {
    kind: [f32; 4],
    p: [f32; 4],
    size: [f32; 4],
    q: [[f32; 4]; 2],
}

/// The pipelines and layouts every layer's effects share.
pub struct FxShared {
    pub pass_layout: wgpu::BindGroupLayout,
    /// The last texture and the shadow's (the last again if none), as layer.wgsl's
    /// group 3 reads them.
    pub result_layout: wgpu::BindGroupLayout,
    pub effect: wgpu::RenderPipeline,
}

impl FxShared {
    pub fn new(d: &wgpu::Device, format: wgpu::TextureFormat) -> FxShared {
        let tex = |binding| wgpu::BindGroupLayoutEntry {
            binding,
            visibility: wgpu::ShaderStages::FRAGMENT,
            ty: wgpu::BindingType::Texture { sample_type: wgpu::TextureSampleType::Float { filterable: false }, view_dimension: wgpu::TextureViewDimension::D2, multisampled: false },
            count: None,
        };
        let pass_layout = d.create_bind_group_layout(&wgpu::BindGroupLayoutDescriptor {
            label: Some("effect"),
            entries: &[
                wgpu::BindGroupLayoutEntry {
                    binding: 0,
                    visibility: wgpu::ShaderStages::FRAGMENT,
                    ty: wgpu::BindingType::Buffer { ty: wgpu::BufferBindingType::Uniform, has_dynamic_offset: false, min_binding_size: None },
                    count: None,
                },
                tex(1),
                tex(2),
            ],
        });
        let result_layout = d.create_bind_group_layout(&wgpu::BindGroupLayoutDescriptor { label: Some("effects result"), entries: &[tex(0), tex(1)] });
        let module = d.create_shader_module(wgpu::ShaderModuleDescriptor { label: Some("effects"), source: wgpu::ShaderSource::Wgsl(include_str!("effects.wgsl").into()) });
        let effect = crate::pipeline(d, &[&pass_layout], &module, "effect", format);
        FxShared { pass_layout, result_layout, effect }
    }
}

/// One layer's textures and pass uniforms, kept between composites.
#[derive(Default)]
pub struct FxState {
    textures: HashMap<((u32, u32), Tex), (wgpu::Texture, wgpu::TextureView)>,
    uniforms: Vec<wgpu::Buffer>,
    binds: HashMap<(usize, (u32, u32), Tex, Tex), wgpu::BindGroup>,
    results: HashMap<((u32, u32), Tex, Tex), wgpu::BindGroup>,
    /// The clean plate in each plate texture (its id and the picture's size).
    plates: HashMap<Tex, (u64, (u32, u32))>,
}

impl FxState {
    pub fn view(&mut self, d: &wgpu::Device, format: wgpu::TextureFormat, size: (u32, u32), t: Tex) -> &wgpu::TextureView {
        &self
            .textures
            .entry((size, t))
            .or_insert_with(|| {
                let (w, h) = t.size(size);
                let tex = d.create_texture(&wgpu::TextureDescriptor {
                    label: Some("effects"),
                    size: wgpu::Extent3d { width: w, height: h, depth_or_array_layers: 1 },
                    mip_level_count: 1,
                    sample_count: 1,
                    dimension: wgpu::TextureDimension::D2,
                    format,
                    usage: wgpu::TextureUsages::RENDER_ATTACHMENT | wgpu::TextureUsages::TEXTURE_BINDING | wgpu::TextureUsages::COPY_DST | wgpu::TextureUsages::COPY_SRC,
                    view_formats: &[],
                });
                let v = tex.create_view(&Default::default());
                (tex, v)
            })
            .1
    }

    /// Clean plate `id` (media::key::plates) in texture `t` for a picture `size` texels
    /// (taken nearest to that size if it is another), uploaded if it isn't there.
    pub fn put_plate(&mut self, gpu: &crate::Gpu, format: wgpu::TextureFormat, size: (u32, u32), t: Tex, id: u64) {
        if self.plates.get(&t) == Some(&(id, size)) {
            return;
        }
        let Some(plate) = media::key::plates::get(id) else { return };
        self.view(&gpu.device, format, size, t);
        let (w, h) = (size.0 as usize, size.1 as usize);
        let mut px = Vec::with_capacity(w * h);
        for y in 0..h {
            for x in 0..w {
                let (sx, sy) = ((x * plate.w / w.max(1)).min(plate.w.saturating_sub(1)), (y * plate.h / h.max(1)).min(plate.h.saturating_sub(1)));
                px.push(plate.px.get(sy * plate.w + sx).copied().unwrap_or([0.0; 4]));
            }
        }
        let bytes: Vec<u8> = if format == wgpu::TextureFormat::Rgba16Float {
            px.iter().flat_map(|p| p.iter().flat_map(|v| f16_bits(*v).to_le_bytes())).collect()
        } else {
            px.iter().flat_map(|p| p.iter().flat_map(|v| v.to_le_bytes())).collect()
        };
        let bpp = if format == wgpu::TextureFormat::Rgba16Float { 8 } else { 16 };
        gpu.queue.write_texture(
            wgpu::TexelCopyTextureInfo { texture: &self.textures[&(size, t)].0, mip_level: 0, origin: wgpu::Origin3d::ZERO, aspect: wgpu::TextureAspect::All },
            &bytes,
            wgpu::TexelCopyBufferLayout { offset: 0, bytes_per_row: Some(size.0 * bpp), rows_per_image: Some(size.1) },
            wgpu::Extent3d { width: size.0, height: size.1, depth_or_array_layers: 1 },
        );
        self.plates.insert(t, (id, size));
    }

    /// Texture `t`, if it has been made for a picture `size` texels.
    pub fn texture(&self, size: (u32, u32), t: Tex) -> Option<&wgpu::Texture> {
        self.textures.get(&(size, t)).map(|x| &x.0)
    }

    /// Texture `t`'s view, if it has been made for a picture `size` texels.
    pub fn made(&self, size: (u32, u32), t: Tex) -> Option<&wgpu::TextureView> {
        self.textures.get(&(size, t)).map(|x| &x.1)
    }

    /// The bind group of `result` and `shadow` after `run`.
    pub fn result(&self, size: (u32, u32), result: Tex, shadow: Tex) -> Option<&wgpu::BindGroup> {
        self.results.get(&(size, result, shadow))
    }

    /// Encode `passes` on a picture `size` texels (its start already drawn into
    /// `START`); the bind group of the textures holding the result and the shadow (the
    /// result again for none).
    #[allow(clippy::too_many_arguments)]
    pub fn run(&mut self, shared: &FxShared, gpu: &crate::Gpu, format: wgpu::TextureFormat, enc: &mut wgpu::CommandEncoder, size: (u32, u32), passes: &[Pass], result: Tex, shadow: Tex) -> &wgpu::BindGroup {
        let d = &gpu.device;
        while self.uniforms.len() < passes.len() {
            self.uniforms.push(d.create_buffer(&wgpu::BufferDescriptor {
                label: Some("effect"),
                size: std::mem::size_of::<PassUniform>() as u64,
                usage: wgpu::BufferUsages::UNIFORM | wgpu::BufferUsages::COPY_DST,
                mapped_at_creation: false,
            }));
        }
        for (i, p) in passes.iter().enumerate() {
            for t in [p.src, p.aux, p.dst] {
                self.view(d, format, size, t);
            }
            let out = p.dst.size(size);
            let u = PassUniform { kind: p.kind, p: p.p, size: [out.0 as f32, out.1 as f32, size.0 as f32, size.1 as f32], q: p.q };
            gpu.queue.write_buffer(&self.uniforms[i], 0, bytemuck::bytes_of(&u));
            let key = (i, size, p.src, p.aux);
            if !self.binds.contains_key(&key) {
                let (s, a) = (&self.textures[&(size, p.src)].1, &self.textures[&(size, p.aux)].1);
                let b = d.create_bind_group(&wgpu::BindGroupDescriptor {
                    label: Some("effect"),
                    layout: &shared.pass_layout,
                    entries: &[
                        wgpu::BindGroupEntry { binding: 0, resource: self.uniforms[i].as_entire_binding() },
                        wgpu::BindGroupEntry { binding: 1, resource: wgpu::BindingResource::TextureView(s) },
                        wgpu::BindGroupEntry { binding: 2, resource: wgpu::BindingResource::TextureView(a) },
                    ],
                });
                self.binds.insert(key, b);
            }
            let mut rp = enc.begin_render_pass(&wgpu::RenderPassDescriptor {
                label: Some("effect"),
                color_attachments: &[Some(wgpu::RenderPassColorAttachment {
                    view: &self.textures[&(size, p.dst)].1,
                    depth_slice: None,
                    resolve_target: None,
                    ops: wgpu::Operations { load: wgpu::LoadOp::Clear(wgpu::Color::TRANSPARENT), store: wgpu::StoreOp::Store },
                })],
                depth_stencil_attachment: None,
                timestamp_writes: None,
                occlusion_query_set: None,
                multiview_mask: None,
            });
            rp.set_pipeline(&shared.effect);
            rp.set_bind_group(0, &self.binds[&key], &[]);
            rp.draw(0..6, 0..1);
        }
        self.view(d, format, size, result);
        self.view(d, format, size, shadow);
        if !self.results.contains_key(&(size, result, shadow)) {
            let b = d.create_bind_group(&wgpu::BindGroupDescriptor {
                label: Some("effects result"),
                layout: &shared.result_layout,
                entries: &[
                    wgpu::BindGroupEntry { binding: 0, resource: wgpu::BindingResource::TextureView(&self.textures[&(size, result)].1) },
                    wgpu::BindGroupEntry { binding: 1, resource: wgpu::BindingResource::TextureView(&self.textures[&(size, shadow)].1) },
                ],
            });
            self.results.insert((size, result, shadow), b);
        }
        &self.results[&(size, result, shadow)]
    }
}

/// A float's nearest half float's bits.
fn f16_bits(v: f32) -> u16 {
    let b = v.to_bits();
    let sign = ((b >> 16) & 0x8000) as u16;
    let exp = ((b >> 23) & 0xff) as i32 - 127 + 15;
    let man = b & 0x7f_ffff;
    if exp <= 0 {
        if exp < -10 {
            return sign;
        }
        let m = (man | 0x80_0000) >> (1 - exp);
        return sign | ((m + 0x1000) >> 13) as u16;
    }
    if exp >= 31 {
        return sign | 0x7c00;
    }
    let r = (((exp as u32) << 10) | (man >> 13)) + ((man >> 12) & 1);
    sign | r as u16
}

#[cfg(test)]
mod tests {
    use super::*;
    use media::effects::Effect;

    #[test]
    fn plans() {
        let blur = |r: f32, dir: f32| Effects::from_slice(&[Effect { p: [r, dir, 0.0, 0.0], ..Effect::new(EffectKind::Blur) }]);
        let (p, last) = plan(&blur(4.0, 0.0), 1.0);
        assert_eq!(p.len(), 2, "narrow: across then down at full size");
        assert_eq!(last, Tex::full(1));
        // 100 pixels: halved four times (100 / 8 needs 16), then up.
        let (p, last) = plan(&blur(100.0, 0.0), 1.0);
        assert_eq!(p.iter().filter(|x| x.kind[0] == HALVE).count(), 4);
        assert_eq!(p.last().unwrap().kind[0], UP);
        assert_eq!(p.last().unwrap().dst, last);
        // Across only: halved across only.
        let (p, _) = plan(&blur(100.0, 1.0), 1.0);
        assert!(p.iter().filter(|x| x.kind[0] == HALVE).all(|x| x.kind[1] == 1.0 && x.kind[2] == 0.0));
        assert!(!p.iter().any(|x| x.kind[0] == DOWN));
        // A proxy at half size: the same blur is half as many texels.
        let (a, _) = plan(&blur(12.0, 0.0), 0.5);
        assert_eq!(a.len(), 2);
        // Two effects: the second starts where the first ended.
        let two = Effects::from_slice(&[Effect::new(EffectKind::Vignette), Effect::new(EffectKind::Sharpen)]);
        let (p, last) = plan(&two, 1.0);
        assert_eq!(p[0].dst, p[1].src);
        assert_eq!(p.last().unwrap().dst, last);
        assert!(p.iter().all(|x| x.src != x.dst && x.aux != x.dst));
        assert_eq!(plan(&Effects::default(), 1.0), (vec![], START));
    }
}
