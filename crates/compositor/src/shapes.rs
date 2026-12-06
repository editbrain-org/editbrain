//! A layer's drawn shapes (media::matte: splines and polygons) and matte pictures
//! (automatic masks, rendered mattes) on the GPU. A matte picture is drawn into its layer
//! of the texture as it lies over the placed picture. Each drawn
//! source of its matte stack is flattened on the CPU (media::matte::outline_of, the same
//! outline the CPU reference reads) and drawn into a layer of a texture of the layer's own
//! (shapes.wgsl): the outline's winding from a fan of triangles, and each straight piece's
//! feathered edge as a band. layer.wgsl reads it where the stack names the shape. The
//! texture covers the placed picture (before its Transform) a texel a canvas pixel, so
//! with no Transform a canvas pixel reads its own texel.
//!
//! Drawn again only when what it draws changes (the outlines, where the picture is placed).

use bytemuck::{Pod, Zeroable};
use media::matte::{MatteStack, Outline, images};

/// The format of a shape texture: x and y the edge's cover, z the winding.
pub const FORMAT: wgpu::TextureFormat = wgpu::TextureFormat::Rgba16Float;

/// The shape texture's top left, in canvas pixels, for a picture placed at `dst`.
pub fn origin(dst: [f32; 4]) -> [f32; 2] {
    [dst[0].floor(), dst[1].floor()]
}

/// Its size for a picture placed at `dst`, inside `max` across and down.
pub fn extent(dst: [f32; 4], max: u32) -> (u32, u32) {
    let at = origin(dst);
    let w = ((dst[0] + dst[2]).ceil() - at[0]).max(1.0) as u32;
    let h = ((dst[1] + dst[3]).ceil() - at[1]).max(1.0) as u32;
    (w.min(max), h.min(max))
}

#[repr(C)]
#[derive(Clone, Copy, Pod, Zeroable)]
struct FrameUniform {
    at: [f32; 2],
    size: [f32; 2],
}

#[repr(C)]
#[derive(Clone, Copy, Pod, Zeroable)]
struct TurnVertex {
    q: [f32; 2],
    sign: f32,
}

#[repr(C)]
#[derive(Clone, Copy, Pod, Zeroable)]
struct Piece {
    ab: [f32; 4],
    f: [f32; 4],
}

/// The pipelines every layer's shapes are drawn with.
pub struct ShapeShared {
    layout: wgpu::BindGroupLayout,
    winding: wgpu::RenderPipeline,
    band: wgpu::RenderPipeline,
    picture_layout: wgpu::BindGroupLayout,
    picture: wgpu::RenderPipeline,
}

impl ShapeShared {
    pub fn new(d: &wgpu::Device) -> ShapeShared {
        let module = d.create_shader_module(wgpu::ShaderModuleDescriptor { label: Some("shapes"), source: wgpu::ShaderSource::Wgsl(include_str!("shapes.wgsl").into()) });
        let layout = d.create_bind_group_layout(&wgpu::BindGroupLayoutDescriptor {
            label: Some("shapes"),
            entries: &[wgpu::BindGroupLayoutEntry {
                binding: 0,
                visibility: wgpu::ShaderStages::VERTEX_FRAGMENT,
                ty: wgpu::BindingType::Buffer { ty: wgpu::BufferBindingType::Uniform, has_dynamic_offset: false, min_binding_size: None },
                count: None,
            }],
        });
        let pl = d.create_pipeline_layout(&wgpu::PipelineLayoutDescriptor { label: Some("shapes"), bind_group_layouts: &[Some(&layout)], immediate_size: 0 });
        let add = wgpu::BlendState {
            color: wgpu::BlendComponent { src_factor: wgpu::BlendFactor::One, dst_factor: wgpu::BlendFactor::One, operation: wgpu::BlendOperation::Add },
            alpha: wgpu::BlendComponent::REPLACE,
        };
        let most = wgpu::BlendState {
            color: wgpu::BlendComponent { src_factor: wgpu::BlendFactor::One, dst_factor: wgpu::BlendFactor::One, operation: wgpu::BlendOperation::Max },
            alpha: wgpu::BlendComponent::REPLACE,
        };
        let turn_attrs = wgpu::vertex_attr_array![0 => Float32x2, 1 => Float32];
        let piece_attrs = wgpu::vertex_attr_array![0 => Float32x4, 1 => Float32x4];
        let make = |name: &str, buffer: wgpu::VertexBufferLayout, blend, mask| {
            d.create_render_pipeline(&wgpu::RenderPipelineDescriptor {
                label: Some(name),
                layout: Some(&pl),
                vertex: wgpu::VertexState { module: &module, entry_point: Some(&format!("{name}_vs")), compilation_options: Default::default(), buffers: &[Some(buffer)] },
                primitive: wgpu::PrimitiveState::default(),
                depth_stencil: None,
                multisample: wgpu::MultisampleState::default(),
                fragment: Some(wgpu::FragmentState {
                    module: &module,
                    entry_point: Some(&format!("{name}_fs")),
                    compilation_options: Default::default(),
                    targets: &[Some(wgpu::ColorTargetState { format: FORMAT, blend: Some(blend), write_mask: mask })],
                }),
                multiview_mask: None,
                cache: None,
            })
        };
        let winding = make(
            "winding",
            wgpu::VertexBufferLayout { array_stride: std::mem::size_of::<TurnVertex>() as u64, step_mode: wgpu::VertexStepMode::Vertex, attributes: &turn_attrs },
            add,
            wgpu::ColorWrites::BLUE,
        );
        let band = make(
            "band",
            wgpu::VertexBufferLayout { array_stride: std::mem::size_of::<Piece>() as u64, step_mode: wgpu::VertexStepMode::Instance, attributes: &piece_attrs },
            most,
            wgpu::ColorWrites::RED | wgpu::ColorWrites::GREEN,
        );
        let picture_layout = d.create_bind_group_layout(&wgpu::BindGroupLayoutDescriptor {
            label: Some("matte picture"),
            entries: &[
                wgpu::BindGroupLayoutEntry {
                    binding: 0,
                    visibility: wgpu::ShaderStages::FRAGMENT,
                    ty: wgpu::BindingType::Texture { sample_type: wgpu::TextureSampleType::Float { filterable: false }, view_dimension: wgpu::TextureViewDimension::D2, multisampled: false },
                    count: None,
                },
                wgpu::BindGroupLayoutEntry {
                    binding: 1,
                    visibility: wgpu::ShaderStages::FRAGMENT,
                    ty: wgpu::BindingType::Buffer { ty: wgpu::BufferBindingType::Uniform, has_dynamic_offset: false, min_binding_size: None },
                    count: None,
                },
            ],
        });
        let ppl = d.create_pipeline_layout(&wgpu::PipelineLayoutDescriptor { label: Some("matte picture"), bind_group_layouts: &[Some(&layout), Some(&picture_layout)], immediate_size: 0 });
        let picture = d.create_render_pipeline(&wgpu::RenderPipelineDescriptor {
            label: Some("picture"),
            layout: Some(&ppl),
            vertex: wgpu::VertexState { module: &module, entry_point: Some("picture_vs"), compilation_options: Default::default(), buffers: &[] },
            primitive: wgpu::PrimitiveState::default(),
            depth_stencil: None,
            multisample: wgpu::MultisampleState::default(),
            fragment: Some(wgpu::FragmentState {
                module: &module,
                entry_point: Some("picture_fs"),
                compilation_options: Default::default(),
                targets: &[Some(wgpu::ColorTargetState { format: FORMAT, blend: None, write_mask: wgpu::ColorWrites::ALL })],
            }),
            multiview_mask: None,
            cache: None,
        });
        ShapeShared { layout, winding, band, picture_layout, picture }
    }
}

/// What one layer of a shape texture holds: a drawn shape's outline, or a matte picture
/// (its recipe's id, 0 for none).
#[derive(Clone, Debug, PartialEq)]
enum Layered {
    Outline(Outline),
    Picture(u64),
    /// A key's: drawn after the item's effects (ShapeState::draw_from).
    Key(u32),
}

/// What a layer's shape texture was last drawn from.
#[derive(Clone, Debug, PartialEq)]
struct Drawn {
    outlines: Vec<Layered>,
    at: [f32; 2],
    size: (u32, u32),
}

/// One layer's shape texture.
#[derive(Default)]
pub struct ShapeState {
    texture: Option<(wgpu::Texture, wgpu::TextureView, (u32, u32), u32)>,
    drawn: Option<Drawn>,
    /// Matte pictures uploaded, by recipe id (those of the last draw).
    pictures: Vec<(u64, wgpu::Texture)>,
}

impl ShapeState {
    /// The texture's view, all its layers (None before it is drawn).
    pub fn view(&self) -> Option<&wgpu::TextureView> {
        self.texture.as_ref().map(|t| &t.1)
    }

    /// Stack `stack`'s drawn shapes, on the picture placed at `dst`, drawn into the
    /// layer's texture (if they changed): a layer each, in order.
    pub fn draw(&mut self, shared: &ShapeShared, d: &wgpu::Device, q: &wgpu::Queue, enc: &mut wgpu::CommandEncoder, stack: &MatteStack, dst: [f32; 4]) {
        let max = d.limits().max_texture_dimension_2d;
        let at = origin(dst);
        let size = extent(dst, max);
        let outlines: Vec<Layered> = stack
            .sources()
            .filter(|s| s.kind.is_layered())
            .map(|s| {
                if s.kind.is_pulled() {
                    Layered::Key(s.id)
                } else if s.kind.is_image() {
                    Layered::Picture(s.shape)
                } else {
                    Layered::Outline(s.outline([dst[0], dst[1]], [dst[2], dst[3]]).unwrap_or_default())
                }
            })
            .collect();
        let now = Drawn { outlines, at, size };
        if self.drawn.as_ref() == Some(&now) && self.texture.is_some() {
            return;
        }
        let layers = (now.outlines.len() as u32).max(1);
        if self.texture.as_ref().is_none_or(|t| t.2 != size || t.3 < layers) {
            let texture = d.create_texture(&wgpu::TextureDescriptor {
                label: Some("shapes"),
                size: wgpu::Extent3d { width: size.0, height: size.1, depth_or_array_layers: layers },
                mip_level_count: 1,
                sample_count: 1,
                dimension: wgpu::TextureDimension::D2,
                format: FORMAT,
                usage: wgpu::TextureUsages::RENDER_ATTACHMENT | wgpu::TextureUsages::TEXTURE_BINDING,
                view_formats: &[],
            });
            let view = texture.create_view(&wgpu::TextureViewDescriptor { dimension: Some(wgpu::TextureViewDimension::D2Array), ..Default::default() });
            self.texture = Some((texture, view, size, layers));
        }
        let Some((texture, _, _, _)) = &self.texture else { return };
        let uniform = buffer(d, "shapes frame", wgpu::BufferUsages::UNIFORM, bytemuck::bytes_of(&FrameUniform { at, size: [size.0 as f32, size.1 as f32] }));
        let bind = d.create_bind_group(&wgpu::BindGroupDescriptor {
            label: Some("shapes"),
            layout: &shared.layout,
            entries: &[wgpu::BindGroupEntry { binding: 0, resource: uniform.as_entire_binding() }],
        });
        let mut pictures = Vec::new();
        for (k, layered) in now.outlines.iter().enumerate() {
            let view = texture.create_view(&wgpu::TextureViewDescriptor {
                dimension: Some(wgpu::TextureViewDimension::D2),
                base_array_layer: k as u32,
                array_layer_count: Some(1),
                ..Default::default()
            });
            let o = match layered {
                Layered::Outline(o) => o,
                Layered::Key(_) => continue,
                Layered::Picture(id) => {
                    let pic = self.pictures.iter().position(|p| p.0 == *id).map(|i| self.pictures.swap_remove(i)).or_else(|| upload(d, q, *id).map(|t| (*id, t)));
                    let mut pass = enc.begin_render_pass(&wgpu::RenderPassDescriptor {
                        label: Some("matte picture"),
                        color_attachments: &[Some(wgpu::RenderPassColorAttachment {
                            view: &view,
                            depth_slice: None,
                            resolve_target: None,
                            ops: wgpu::Operations { load: wgpu::LoadOp::Clear(wgpu::Color::TRANSPARENT), store: wgpu::StoreOp::Store },
                        })],
                        depth_stencil_attachment: None,
                        timestamp_writes: None,
                        occlusion_query_set: None,
                        multiview_mask: None,
                    });
                    if let Some((_, tex)) = &pic {
                        let placed = buffer(d, "matte picture placed", wgpu::BufferUsages::UNIFORM, bytemuck::cast_slice(&dst));
                        let tv = tex.create_view(&Default::default());
                        let pb = d.create_bind_group(&wgpu::BindGroupDescriptor {
                            label: Some("matte picture"),
                            layout: &shared.picture_layout,
                            entries: &[wgpu::BindGroupEntry { binding: 0, resource: wgpu::BindingResource::TextureView(&tv) }, wgpu::BindGroupEntry { binding: 1, resource: placed.as_entire_binding() }],
                        });
                        pass.set_pipeline(&shared.picture);
                        pass.set_bind_group(0, &bind, &[]);
                        pass.set_bind_group(1, &pb, &[]);
                        pass.draw(0..3, 0..1);
                    }
                    drop(pass);
                    if let Some(p) = pic {
                        pictures.push(p);
                    }
                    continue;
                }
            };
            let n = o.points.len();
            // A fan off the first corner: each triangle its turn's sign, so each pixel adds
            // up the outline's winding round it.
            let mut turns = Vec::with_capacity(3 * n.saturating_sub(2));
            for j in 1..n.saturating_sub(1) {
                let (a, b, c) = (o.points[0], o.points[j], o.points[j + 1]);
                let cross = (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0]);
                let sign = if cross > 0.0 { 1.0 } else if cross < 0.0 { -1.0 } else { 0.0 };
                turns.extend([a, b, c].map(|q| TurnVertex { q, sign }));
            }
            let pieces: Vec<Piece> = (0..n)
                .map(|j| {
                    let (a, b) = (o.points[j], o.points[(j + 1) % n]);
                    let (fa, fb) = (o.feathers[j], o.feathers[(j + 1) % n]);
                    Piece { ab: [a[0], a[1], b[0], b[1]], f: [fa[0], fa[1], fb[0], fb[1]] }
                })
                .collect();
            let mut pass = enc.begin_render_pass(&wgpu::RenderPassDescriptor {
                label: Some("shape"),
                color_attachments: &[Some(wgpu::RenderPassColorAttachment {
                    view: &view,
                    depth_slice: None,
                    resolve_target: None,
                    ops: wgpu::Operations { load: wgpu::LoadOp::Clear(wgpu::Color::TRANSPARENT), store: wgpu::StoreOp::Store },
                })],
                depth_stencil_attachment: None,
                timestamp_writes: None,
                occlusion_query_set: None,
                multiview_mask: None,
            });
            if n >= 3 {
                pass.set_bind_group(0, &bind, &[]);
                let tb = buffer(d, "shape turns", wgpu::BufferUsages::VERTEX, bytemuck::cast_slice(&turns));
                pass.set_pipeline(&shared.winding);
                pass.set_vertex_buffer(0, tb.slice(..));
                pass.draw(0..turns.len() as u32, 0..1);
                let pb = buffer(d, "shape pieces", wgpu::BufferUsages::VERTEX, bytemuck::cast_slice(&pieces));
                pass.set_pipeline(&shared.band);
                pass.set_vertex_buffer(0, pb.slice(..));
                pass.draw(0..6, 0..pieces.len() as u32);
            }
        }
        self.pictures = pictures;
        self.drawn = Some(now);
    }
}

impl ShapeState {
    /// A key's matte (`view`: the picture's size, its value in x) drawn into layer
    /// `layer` over the picture placed at `dst`, as a matte picture is.
    pub fn draw_from(&mut self, shared: &ShapeShared, d: &wgpu::Device, enc: &mut wgpu::CommandEncoder, layer: u32, view: &wgpu::TextureView, dst: [f32; 4]) {
        let Some((texture, _, size, layers)) = &self.texture else { return };
        if layer >= *layers {
            return;
        }
        let at = origin(dst);
        let target = texture.create_view(&wgpu::TextureViewDescriptor { dimension: Some(wgpu::TextureViewDimension::D2), base_array_layer: layer, array_layer_count: Some(1), ..Default::default() });
        let uniform = buffer(d, "shapes frame", wgpu::BufferUsages::UNIFORM, bytemuck::bytes_of(&FrameUniform { at, size: [size.0 as f32, size.1 as f32] }));
        let bind = d.create_bind_group(&wgpu::BindGroupDescriptor { label: Some("shapes"), layout: &shared.layout, entries: &[wgpu::BindGroupEntry { binding: 0, resource: uniform.as_entire_binding() }] });
        let placed = buffer(d, "key placed", wgpu::BufferUsages::UNIFORM, bytemuck::cast_slice(&dst));
        let pb = d.create_bind_group(&wgpu::BindGroupDescriptor {
            label: Some("key matte"),
            layout: &shared.picture_layout,
            entries: &[wgpu::BindGroupEntry { binding: 0, resource: wgpu::BindingResource::TextureView(view) }, wgpu::BindGroupEntry { binding: 1, resource: placed.as_entire_binding() }],
        });
        let mut pass = enc.begin_render_pass(&wgpu::RenderPassDescriptor {
            label: Some("key matte"),
            color_attachments: &[Some(wgpu::RenderPassColorAttachment {
                view: &target,
                depth_slice: None,
                resolve_target: None,
                ops: wgpu::Operations { load: wgpu::LoadOp::Clear(wgpu::Color::TRANSPARENT), store: wgpu::StoreOp::Store },
            })],
            depth_stencil_attachment: None,
            timestamp_writes: None,
            occlusion_query_set: None,
            multiview_mask: None,
        });
        pass.set_pipeline(&shared.picture);
        pass.set_bind_group(0, &bind, &[]);
        pass.set_bind_group(1, &pb, &[]);
        pass.draw(0..3, 0..1);
    }
}

/// Matte picture `id` (media::matte::images) as a texture, None if it can't be made.
fn upload(d: &wgpu::Device, q: &wgpu::Queue, id: u64) -> Option<wgpu::Texture> {
    let g = images::get(id)?;
    let max = d.limits().max_texture_dimension_2d;
    if g.width == 0 || g.height == 0 || g.width > max || g.height > max {
        return None;
    }
    let size = wgpu::Extent3d { width: g.width, height: g.height, depth_or_array_layers: 1 };
    let t = d.create_texture(&wgpu::TextureDescriptor {
        label: Some("matte picture"),
        size,
        mip_level_count: 1,
        sample_count: 1,
        dimension: wgpu::TextureDimension::D2,
        format: wgpu::TextureFormat::R8Unorm,
        usage: wgpu::TextureUsages::TEXTURE_BINDING | wgpu::TextureUsages::COPY_DST,
        view_formats: &[],
    });
    q.write_texture(
        wgpu::TexelCopyTextureInfo { texture: &t, mip_level: 0, origin: wgpu::Origin3d::ZERO, aspect: wgpu::TextureAspect::All },
        &g.data,
        wgpu::TexelCopyBufferLayout { offset: 0, bytes_per_row: Some(g.width), rows_per_image: Some(g.height) },
        size,
    );
    Some(t)
}

/// A buffer holding `data`.
fn buffer(d: &wgpu::Device, label: &str, usage: wgpu::BufferUsages, data: &[u8]) -> wgpu::Buffer {
    let b = d.create_buffer(&wgpu::BufferDescriptor { label: Some(label), size: (data.len() as u64).max(16).next_multiple_of(4), usage, mapped_at_creation: true });
    if let Ok(mut view) = b.slice(..data.len() as u64).get_mapped_range_mut() {
        view.copy_from_slice(data);
    }
    b.unmap();
    b
}
