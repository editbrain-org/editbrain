//! An item's strokes on the GPU (media::paint; paint.wgsl): run on its picture after its
//! correction, before its effects and keys (the picture its effects' passes start from,
//! painted in place), as media::paint::render does on the CPU. Each stroke is drawn only
//! over the box its stamps (and what it copies or blurs from) touch: that box of the
//! picture copied aside, blurred if its tool blurs, its stamps drawn into a mask, then its
//! tool through the mask. The painted matte (matte and erase strokes) is a texture of its
//! own, drawn into the Paint source's layer of the shape texture after.
//!
//! So that many small strokes (a clean-up of hundreds of dust spots) cost little, strokes
//! one after another that don't touch what each other reads and writes are drawn as a
//! group: one pass for their masks, one each for their blurs, one for their tools; their
//! settings are one buffer read at offsets, their stamps one buffer.

use bytemuck::{Pod, Zeroable};
use media::paint::{Stroke, Tool};

/// The mask's and the painted matte's format.
pub const MATTE_FORMAT: wgpu::TextureFormat = wgpu::TextureFormat::R16Float;

#[repr(C)]
#[derive(Clone, Copy, Pod, Zeroable)]
struct Uniform {
    tool: [f32; 4],
    colour: [f32; 4],
    offset: [f32; 4],
    rect: [f32; 4],
    size: [f32; 4],
}

/// The pipelines every layer's strokes are drawn with.
pub struct PaintShared {
    stroke_layout: wgpu::BindGroupLayout,
    tex_layout: wgpu::BindGroupLayout,
    clear: wgpu::RenderPipeline,
    stamp: wgpu::RenderPipeline,
    blur_across: wgpu::RenderPipeline,
    blur_down: wgpu::RenderPipeline,
    colour: wgpu::RenderPipeline,
    matte: wgpu::RenderPipeline,
}

impl PaintShared {
    pub fn new(d: &wgpu::Device, format: wgpu::TextureFormat) -> PaintShared {
        let module = d.create_shader_module(wgpu::ShaderModuleDescriptor { label: Some("paint"), source: wgpu::ShaderSource::Wgsl(include_str!("paint.wgsl").into()) });
        let stroke_layout = d.create_bind_group_layout(&wgpu::BindGroupLayoutDescriptor {
            label: Some("paint stroke"),
            entries: &[wgpu::BindGroupLayoutEntry {
                binding: 0,
                visibility: wgpu::ShaderStages::VERTEX_FRAGMENT,
                ty: wgpu::BindingType::Buffer { ty: wgpu::BufferBindingType::Uniform, has_dynamic_offset: true, min_binding_size: wgpu::BufferSize::new(std::mem::size_of::<Uniform>() as u64) },
                count: None,
            }],
        });
        let tex = |binding| wgpu::BindGroupLayoutEntry {
            binding,
            visibility: wgpu::ShaderStages::FRAGMENT,
            ty: wgpu::BindingType::Texture { sample_type: wgpu::TextureSampleType::Float { filterable: false }, view_dimension: wgpu::TextureViewDimension::D2, multisampled: false },
            count: None,
        };
        let tex_layout = d.create_bind_group_layout(&wgpu::BindGroupLayoutDescriptor { label: Some("paint textures"), entries: &[tex(0), tex(1), tex(2), tex(3), tex(4)] });
        let one = d.create_pipeline_layout(&wgpu::PipelineLayoutDescriptor { label: Some("paint"), bind_group_layouts: &[Some(&stroke_layout)], immediate_size: 0 });
        let two = d.create_pipeline_layout(&wgpu::PipelineLayoutDescriptor { label: Some("paint"), bind_group_layouts: &[Some(&stroke_layout), Some(&tex_layout)], immediate_size: 0 });
        let most = wgpu::BlendState {
            color: wgpu::BlendComponent { src_factor: wgpu::BlendFactor::One, dst_factor: wgpu::BlendFactor::One, operation: wgpu::BlendOperation::Max },
            alpha: wgpu::BlendComponent { src_factor: wgpu::BlendFactor::One, dst_factor: wgpu::BlendFactor::One, operation: wgpu::BlendOperation::Max },
        };
        let stamp_attrs = wgpu::vertex_attr_array![0 => Float32x4, 1 => Float32];
        let rect_attrs = wgpu::vertex_attr_array![0 => Float32x4];
        let make = |name: &str, layout: &wgpu::PipelineLayout, vs: &str, fs: &str, target: wgpu::TextureFormat, blend: Option<wgpu::BlendState>, buffers: &[Option<wgpu::VertexBufferLayout>]| {
            d.create_render_pipeline(&wgpu::RenderPipelineDescriptor {
                label: Some(name),
                layout: Some(layout),
                vertex: wgpu::VertexState { module: &module, entry_point: Some(vs), compilation_options: Default::default(), buffers },
                primitive: wgpu::PrimitiveState::default(),
                depth_stencil: None,
                multisample: wgpu::MultisampleState::default(),
                fragment: Some(wgpu::FragmentState {
                    module: &module,
                    entry_point: Some(fs),
                    compilation_options: Default::default(),
                    targets: &[Some(wgpu::ColorTargetState { format: target, blend, write_mask: wgpu::ColorWrites::ALL })],
                }),
                multiview_mask: None,
                cache: None,
            })
        };
        let stamp_buf = wgpu::VertexBufferLayout { array_stride: 20, step_mode: wgpu::VertexStepMode::Instance, attributes: &stamp_attrs };
        let rect_buf = wgpu::VertexBufferLayout { array_stride: 16, step_mode: wgpu::VertexStepMode::Instance, attributes: &rect_attrs };
        PaintShared {
            clear: make("paint clear", &one, "clear_vs", "clear_fs", MATTE_FORMAT, None, &[Some(rect_buf)]),
            stamp: make("paint stamps", &one, "stamp_vs", "stamp_fs", MATTE_FORMAT, Some(most), &[Some(stamp_buf)]),
            blur_across: make("paint blur across", &two, "rect_vs", "blur_across_fs", format, None, &[]),
            blur_down: make("paint blur down", &two, "rect_vs", "blur_down_fs", format, None, &[]),
            colour: make("paint color", &two, "rect_vs", "colour_fs", format, None, &[]),
            matte: make("paint matte", &two, "rect_vs", "matte_fs", MATTE_FORMAT, None, &[]),
            stroke_layout,
            tex_layout,
        }
    }
}

struct Tex {
    tex: wgpu::Texture,
    view: wgpu::TextureView,
}

fn texture(d: &wgpu::Device, label: &str, size: (u32, u32), format: wgpu::TextureFormat) -> Tex {
    let tex = d.create_texture(&wgpu::TextureDescriptor {
        label: Some(label),
        size: wgpu::Extent3d { width: size.0, height: size.1, depth_or_array_layers: 1 },
        mip_level_count: 1,
        sample_count: 1,
        dimension: wgpu::TextureDimension::D2,
        format,
        usage: wgpu::TextureUsages::RENDER_ATTACHMENT | wgpu::TextureUsages::TEXTURE_BINDING | wgpu::TextureUsages::COPY_DST | wgpu::TextureUsages::COPY_SRC,
        view_formats: &[],
    });
    let view = tex.create_view(&Default::default());
    Tex { tex, view }
}

struct Textures {
    size: (u32, u32),
    format: wgpu::TextureFormat,
    original: Tex,
    before: Tex,
    blur1: Tex,
    blur2: Tex,
    mask: Tex,
    matte: Tex,
    matte_before: Tex,
}

/// One layer's paint textures.
#[derive(Default)]
pub struct PaintState {
    t: Option<Textures>,
}

fn buffer(d: &wgpu::Device, usage: wgpu::BufferUsages, data: &[u8]) -> wgpu::Buffer {
    let b = d.create_buffer(&wgpu::BufferDescriptor { label: Some("paint"), size: (data.len() as u64).max(16).next_multiple_of(4), usage, mapped_at_creation: true });
    if let Ok(mut view) = b.slice(..data.len() as u64).get_mapped_range_mut() {
        view.copy_from_slice(data);
    }
    b.unmap();
    b
}

/// A box (left, top, right, bottom) grown by `by` and kept inside w by h.
fn grown(r: [u32; 4], bx: i64, by: i64, w: u32, h: u32) -> [u32; 4] {
    [
        (r[0] as i64 - bx).clamp(0, w as i64) as u32,
        (r[1] as i64 - by).clamp(0, h as i64) as u32,
        (r[2] as i64 + bx).clamp(0, w as i64) as u32,
        (r[3] as i64 + by).clamp(0, h as i64) as u32,
    ]
}

fn union(a: [u32; 4], b: [u32; 4]) -> [u32; 4] {
    [a[0].min(b[0]), a[1].min(b[1]), a[2].max(b[2]), a[3].max(b[3])]
}

fn copy(enc: &mut wgpu::CommandEncoder, from: &wgpu::Texture, to: &wgpu::Texture, r: [u32; 4]) {
    if r[2] <= r[0] || r[3] <= r[1] {
        return;
    }
    enc.copy_texture_to_texture(
        wgpu::TexelCopyTextureInfo { texture: from, mip_level: 0, origin: wgpu::Origin3d { x: r[0], y: r[1], z: 0 }, aspect: wgpu::TextureAspect::All },
        wgpu::TexelCopyTextureInfo { texture: to, mip_level: 0, origin: wgpu::Origin3d { x: r[0], y: r[1], z: 0 }, aspect: wgpu::TextureAspect::All },
        wgpu::Extent3d { width: r[2] - r[0], height: r[3] - r[1], depth_or_array_layers: 1 },
    );
}

/// A stroke's place in a run: what it reads and writes, its settings' offsets.
struct Planned {
    stamps: std::ops::Range<u32>,
    bb: [u32; 4],
    copy: [u32; 4],
    blur_rect: Option<[u32; 4]>,
    /// Where its blur is read (its box, and for heal where it copies from), each with its
    /// across pass's box: their settings' places, and the boxes (across's, down's).
    blurs: Vec<u32>,
    blur_boxes: Vec<[u32; 4]>,
    colours: bool,
    mattes: bool,
    /// Its three settings' places in the buffer: over its box, the blur across's box,
    /// the blur down's.
    at: u32,
}

fn meets(a: [u32; 4], b: [u32; 4]) -> bool {
    a[0] < b[2] && b[0] < a[2] && a[1] < b[3] && b[1] < a[3]
}

/// The space between settings in the buffer (the device's least offset alignment).
const STRIDE: u32 = 256;

impl PaintState {
    /// The painted matte's view after `run` (None before it has run).
    pub fn matte(&self) -> Option<&wgpu::TextureView> {
        self.t.as_ref().map(|t| &t.matte.view)
    }

    /// `strokes` painted on the picture in `main` (`size` texels, `format`), `scale` texels a
    /// picture pixel; the painted matte made too if `matte` (cleared first).
    #[allow(clippy::too_many_arguments)]
    pub fn run(&mut self, shared: &PaintShared, d: &wgpu::Device, enc: &mut wgpu::CommandEncoder, format: wgpu::TextureFormat, size: (u32, u32), scale: f32, strokes: &[Stroke], main: (&wgpu::Texture, &wgpu::TextureView), matte: bool) {
        if self.t.as_ref().is_none_or(|t| t.size != size || t.format != format) {
            self.t = Some(Textures {
                size,
                format,
                original: texture(d, "paint original", size, format),
                before: texture(d, "paint before", size, format),
                blur1: texture(d, "paint blur across", size, format),
                blur2: texture(d, "paint blur down", size, format),
                mask: texture(d, "paint mask", size, MATTE_FORMAT),
                matte: texture(d, "painted matte", size, MATTE_FORMAT),
                matte_before: texture(d, "painted matte before", size, MATTE_FORMAT),
            });
        }
        let t = self.t.as_ref().expect("textures");
        let (w, h) = size;
        copy(enc, main.0, &t.original.tex, [0, 0, w, h]);
        if matte {
            let _ = enc.begin_render_pass(&wgpu::RenderPassDescriptor {
                label: Some("painted matte cleared"),
                color_attachments: &[Some(wgpu::RenderPassColorAttachment {
                    view: &t.matte.view,
                    depth_slice: None,
                    resolve_target: None,
                    ops: wgpu::Operations { load: wgpu::LoadOp::Clear(wgpu::Color::TRANSPARENT), store: wgpu::StoreOp::Store },
                })],
                depth_stencil_attachment: None,
                timestamp_writes: None,
                occlusion_query_set: None,
                multiview_mask: None,
            });
        }
        // Each stroke planned: its stamps, boxes and settings.
        let mut uniforms: Vec<u8> = Vec::new();
        let mut stamps: Vec<u8> = Vec::new();
        let mut planned: Vec<Planned> = Vec::new();
        let sz = [w as f32, h as f32, 0.0, 0.0];
        let rectf = |r: [u32; 4]| [r[0] as f32, r[1] as f32, r[2] as f32, r[3] as f32];
        for s in strokes {
            let colours = s.colours();
            let mattes = s.mattes() && matte;
            if !colours && !mattes {
                continue;
            }
            let st = s.stamps(w as f32, h as f32, scale);
            let Some(bb) = Stroke::bounds(&st, w, h) else { continue };
            let off = match s.tool {
                Tool::Smear => s.smear_offset(w as f32, h as f32, scale),
                Tool::Clone | Tool::Heal => [s.offset[0] * w as f32, s.offset[1] * h as f32],
                _ => [0.0, 0.0],
            };
            let blurs = colours && matches!(s.tool, Tool::Blur | Tool::Heal);
            let sigma = if blurs { s.sigma(scale) } else { 0.0 };
            let reach = if blurs { (3.0 * sigma).ceil().max(1.0) as i64 } else { 0 };
            let moved = [
                (bb[0] as f32 + off[0]).floor().max(0.0) as u32,
                (bb[1] as f32 + off[1]).floor().max(0.0) as u32,
                ((bb[2] as f32 + off[0]).ceil().max(0.0) as u32).min(w),
                ((bb[3] as f32 + off[1]).ceil().max(0.0) as u32).min(h),
            ];
            let near = grown(if off == [0.0, 0.0] { bb } else { union(bb, moved) }, 2, 2, w, h);
            let copy_r = if colours { grown(near, reach + 1, reach + 1, w, h) } else { bb };
            let blur_rect = blurs.then(|| grown(near, 0, reach + 1, w, h));
            let at = (uniforms.len() as u32) / STRIDE;
            let mut push = |r: [u32; 4]| {
                let u = Uniform {
                    tool: [s.tool.code() as f32, if s.subtract { 1.0 } else { 0.0 }, s.brush.hardness, sigma],
                    colour: [s.colour[0], s.colour[1], s.colour[2], 1.0],
                    offset: [off[0], off[1], 0.0, 0.0],
                    rect: rectf(r),
                    size: sz,
                };
                uniforms.extend_from_slice(bytemuck::bytes_of(&u));
                uniforms.resize(uniforms.len().next_multiple_of(STRIDE as usize), 0);
                (uniforms.len() as u32) / STRIDE - 1
            };
            push(bb);
            let mut blur_at = Vec::new();
            let mut blur_boxes = Vec::new();
            if blurs {
                // Down over each place read (two texels round it, bilinear); across over that
                // and the blur's reach up and down.
                let reads = if s.tool == Tool::Heal && off != [0.0, 0.0] { vec![grown(bb, 2, 2, w, h), grown(moved, 2, 2, w, h)] } else { vec![grown(bb, 2, 2, w, h)] };
                for r in reads {
                    let across = grown(r, 0, reach + 1, w, h);
                    blur_at.push(push(across));
                    push(r);
                    blur_boxes.push(across);
                }
            }
            let first = (stamps.len() / 20) as u32;
            for p in &st {
                stamps.extend_from_slice(bytemuck::cast_slice(&[p.c[0], p.c[1], p.r, p.a, s.brush.hardness]));
            }
            let last = (stamps.len() / 20) as u32;
            planned.push(Planned { stamps: first..last, bb, copy: copy_r, blur_rect, blurs: blur_at, blur_boxes, colours, mattes, at });
        }
        if planned.is_empty() {
            return;
        }
        let ubuf = buffer(d, wgpu::BufferUsages::UNIFORM, &uniforms);
        let sbuf = buffer(d, wgpu::BufferUsages::VERTEX, &stamps);
        let ub = d.create_bind_group(&wgpu::BindGroupDescriptor {
            label: Some("paint strokes"),
            layout: &shared.stroke_layout,
            entries: &[wgpu::BindGroupEntry {
                binding: 0,
                resource: wgpu::BindingResource::Buffer(wgpu::BufferBinding { buffer: &ubuf, offset: 0, size: wgpu::BufferSize::new(std::mem::size_of::<Uniform>() as u64) }),
            }],
        });
        let textures = |before: &wgpu::TextureView, blurred: &wgpu::TextureView| {
            d.create_bind_group(&wgpu::BindGroupDescriptor {
                label: Some("paint textures"),
                layout: &shared.tex_layout,
                entries: &[
                    wgpu::BindGroupEntry { binding: 0, resource: wgpu::BindingResource::TextureView(before) },
                    wgpu::BindGroupEntry { binding: 1, resource: wgpu::BindingResource::TextureView(&t.original.view) },
                    wgpu::BindGroupEntry { binding: 2, resource: wgpu::BindingResource::TextureView(&t.mask.view) },
                    wgpu::BindGroupEntry { binding: 3, resource: wgpu::BindingResource::TextureView(blurred) },
                    wgpu::BindGroupEntry { binding: 4, resource: wgpu::BindingResource::TextureView(&t.matte_before.view) },
                ],
            })
        };
        let tb_main = textures(&t.before.view, &t.blur2.view);
        let tb_down = textures(&t.blur1.view, &t.before.view);
        // Groups: strokes in order, each joining the group unless what it reads meets what
        // one there writes (all of a group's copies are taken before any of it is drawn), or
        // its blur's boxes meet another's there (they share the blur's textures).
        let mut groups: Vec<std::ops::Range<usize>> = Vec::new();
        let mut start = 0;
        for i in 0..planned.len() {
            let b = &planned[i];
            let clash = planned[start..i].iter().any(|a| meets(b.copy, a.bb) || a.blur_boxes.iter().any(|x| b.blur_boxes.iter().any(|y| meets(*x, *y))));
            if clash {
                groups.push(start..i);
                start = i;
            }
        }
        groups.push(start..planned.len());
        fn open<'e>(enc: &'e mut wgpu::CommandEncoder, target: &wgpu::TextureView) -> wgpu::RenderPass<'e> {
            enc.begin_render_pass(&wgpu::RenderPassDescriptor {
                label: Some("paint"),
                color_attachments: &[Some(wgpu::RenderPassColorAttachment {
                    view: target,
                    depth_slice: None,
                    resolve_target: None,
                    ops: wgpu::Operations { load: wgpu::LoadOp::Load, store: wgpu::StoreOp::Store },
                })],
                depth_stencil_attachment: None,
                timestamp_writes: None,
                occlusion_query_set: None,
                multiview_mask: None,
            })
        }
        let off = |at: u32, k: u32| (at + k) * STRIDE;
        for g in groups {
            let ps = &planned[g];
            // What they read, copied aside: the boxes they cover, or the whole picture when
            // that is fewer copies (one is cheaper than many on the card).
            let some = |f: &dyn Fn(&Planned) -> bool| ps.iter().filter(|p| f(p)).count();
            let (nc, nm) = (some(&|p| p.colours), some(&|p| p.mattes));
            if nc > 4 {
                copy(enc, main.0, &t.before.tex, [0, 0, w, h]);
            } else {
                for p in ps.iter().filter(|p| p.colours) {
                    copy(enc, main.0, &t.before.tex, p.copy);
                }
            }
            if nm > 4 {
                copy(enc, &t.matte.tex, &t.matte_before.tex, [0, 0, w, h]);
            } else {
                for p in ps.iter().filter(|p| p.mattes) {
                    copy(enc, &t.matte.tex, &t.matte_before.tex, p.bb);
                }
            }
            // Their masks: their boxes cleared, then their stamps.
            {
                let rects: Vec<[f32; 4]> = ps.iter().map(|p| rectf(p.bb)).collect();
                let rb = buffer(d, wgpu::BufferUsages::VERTEX, bytemuck::cast_slice(&rects));
                let mut rp = open(enc, &t.mask.view);
                rp.set_bind_group(0, &ub, &[off(ps[0].at, 0)]);
                rp.set_pipeline(&shared.clear);
                rp.set_vertex_buffer(0, rb.slice(..));
                rp.draw(0..6, 0..rects.len() as u32);
                let range = ps[0].stamps.start..ps[ps.len() - 1].stamps.end;
                if !range.is_empty() {
                    rp.set_pipeline(&shared.stamp);
                    rp.set_vertex_buffer(0, sbuf.slice(..));
                    rp.draw(0..6, range);
                }
            }
            if ps.iter().any(|p| p.blur_rect.is_some()) {
                {
                    let mut rp = open(enc, &t.blur1.view);
                    rp.set_pipeline(&shared.blur_across);
                    rp.set_bind_group(1, &tb_main, &[]);
                    for p in ps {
                        for &b in &p.blurs {
                            rp.set_bind_group(0, &ub, &[off(b, 0)]);
                            rp.draw(0..6, 0..1);
                        }
                    }
                }
                let mut rp = open(enc, &t.blur2.view);
                rp.set_pipeline(&shared.blur_down);
                rp.set_bind_group(1, &tb_down, &[]);
                for p in ps {
                    for &b in &p.blurs {
                        rp.set_bind_group(0, &ub, &[off(b, 1)]);
                        rp.draw(0..6, 0..1);
                    }
                }
            }
            if ps.iter().any(|p| p.colours) {
                let mut rp = open(enc, main.1);
                rp.set_pipeline(&shared.colour);
                rp.set_bind_group(1, &tb_main, &[]);
                for p in ps.iter().filter(|p| p.colours) {
                    rp.set_bind_group(0, &ub, &[off(p.at, 0)]);
                    rp.draw(0..6, 0..1);
                }
            }
            if ps.iter().any(|p| p.mattes) {
                let mut rp = open(enc, &t.matte.view);
                rp.set_pipeline(&shared.matte);
                rp.set_bind_group(1, &tb_main, &[]);
                for p in ps.iter().filter(|p| p.mattes) {
                    rp.set_bind_group(0, &ub, &[off(p.at, 0)]);
                    rp.draw(0..6, 0..1);
                }
            }
        }
    }
}
