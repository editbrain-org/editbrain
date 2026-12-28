//! wgpu compositor: layers of any size and bit depth into one float working space.
//!
//! Each layer's decoded planes are uploaded as integer textures (8 bits as `R8Uint`,
//! 10 to 16 bits as `R16Uint`) and converted in a shader: code values to normalized,
//! Y'CbCr to R'G'B' by the clip's matrix, placed on the canvas by fit, fill or 1:1. The
//! canvas is `Rgba16Float` or `Rgba32Float` (the working space), chosen at run time.
//! Values stay as encoded R'G'B'; color management comes later.

pub mod fx;
pub mod gpu;
pub mod layer;
pub mod curve_tables;
pub mod lut;
pub mod overlay;
pub mod paint;
pub mod readout;
pub mod shapes;
// The Linux backend of the shared display (memory and semaphores as file descriptors,
// through wgpu's Vulkan); Windows' is shared_win (D3D11 textures and a D3D11 fence imported
// into it, docs/shared-display.md). macOS's has the same calls as Linux's and refuses each
// until its IOSurface backend is built (shared_mac.rs).
#[cfg(target_os = "linux")]
pub mod shared;
#[cfg(windows)]
pub mod shared_win;
#[cfg(target_os = "macos")]
#[path = "shared_mac.rs"]
pub mod shared;
pub mod stage;

use std::sync::Arc;
use std::time::{Duration, Instant};

use anyhow::{Result, bail, ensure};
use bytemuck::{Pod, Zeroable};
use media::blend::Look;
use media::composite::{BlendMode, Compositing, Frame, Light, Transform};
use media::correct::Grade;
use media::effects::{Effects, MatteMode};
use media::matte::MatteStack;
use media::frame::{FrameDescriptor, PixelFormat};

pub use gpu::Gpu;
pub use layer::{LayerParams, Placement};
pub use readout::{Planes, Readout, Reframe};
pub use stage::{Stager, StagerStats};

/// The float format layers are converted into.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum WorkingSpace {
    /// RGBA 16-bit float: exact for sources up to 10 bits, half the memory and bandwidth.
    Half,
    /// RGBA 32-bit float: exact for 12-bit sources and beyond.
    Full,
}

impl WorkingSpace {
    pub fn format(self) -> wgpu::TextureFormat {
        match self {
            WorkingSpace::Half => wgpu::TextureFormat::Rgba16Float,
            WorkingSpace::Full => wgpu::TextureFormat::Rgba32Float,
        }
    }

    pub fn bytes_per_pixel(self) -> u32 {
        match self {
            WorkingSpace::Half => 8,
            WorkingSpace::Full => 16,
        }
    }

    pub fn name(self) -> &'static str {
        match self {
            WorkingSpace::Half => "half",
            WorkingSpace::Full => "full",
        }
    }

    pub fn parse(s: &str) -> Option<WorkingSpace> {
        match s {
            "half" | "f16" | "rgba16f" => Some(WorkingSpace::Half),
            "full" | "f32" | "rgba32f" => Some(WorkingSpace::Full),
            _ => None,
        }
    }
}

/// A layer as the compositor sees it: what its frames look like and where they go.
/// `descriptor` is the original's: its size places the layer on the canvas. Frames of
/// other sizes (proxies) may be uploaded too, and fill the same rectangle.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct LayerSpec {
    pub descriptor: FrameDescriptor,
    pub placement: Placement,
    /// The color LUT its picture goes through ([`lut::register`]); 0 for none.
    pub lut: u32,
    /// Its corrections: its item's, then its track's (each look LUT by id).
    pub grades: [Grade; 2],
    /// Each correction's ranges, secondaries and solo (media::curves).
    pub finer: [media::curves::Finer; 2],
    /// Each correction's curves ([`curve_tables::register`]); 0 for none.
    pub curves: [u32; 2],
    /// A step the engine applies to the layer's finished picture outside the
    /// compositor (its OpenFX effects), by the engine's number for it; 0 for none. The
    /// compositor draws nothing for it: it is here so two layers that differ in it are
    /// two layers, and a render's name tells them apart.
    pub after: u32,
    /// Where its item's Transform moves it from where it is placed.
    pub transform: Transform,
    /// How it lands on what is below (opacity, blend mode, alpha).
    pub comp: Compositing,
    /// Its rounded corners, border and drop shadow.
    pub frame: Frame,
    /// What its blend is worked out on: its values as encoded, or their light (its
    /// sequence's setting; ACEScct's light in an ACES project).
    pub linear: Light,
    /// What is done to its picture after its correction, before its Transform.
    pub effects: Effects,
    /// What of its moved picture is kept.
    pub mask: MatteStack,
    /// An adjustment layer: no picture of its own, its correction and effects done to
    /// everything below it as composited so far, the whole canvas. Its frames are
    /// anything (a texel of Rgba8, as the engine sends): only that one is shown matters.
    pub adjust: bool,
    /// Where it is drawn: 0 the canvas; k the picture of track matte k only (1 to
    /// media::effects::MAX_MATTES), which is not shown itself.
    pub group: u8,
    /// Kept where track matte k (as `group` above), read as the mode, says.
    pub matte: Option<(u8, MatteMode)>,
    /// Its alpha element's picture is premultiplied (its color already multiplied by its
    /// alpha), not straight: for frames with an alpha plane only.
    pub premultiplied: bool,
    /// Its item's correction kept to a window: the matte source in `mask` it is kept inside
    /// (which then keeps nothing of the picture itself), and the grade outside it.
    pub isolate: Option<(u32, Grade)>,
    /// How a monitor shows it (layer::SHOW_PICTURE, SHOW_MATTE, SHOW_OVERLAY): never set
    /// for output.
    pub show: u32,
}

impl LayerSpec {
    /// A layer placed as `placement`, nothing else done to it.
    pub fn plain(descriptor: FrameDescriptor, placement: Placement) -> LayerSpec {
        LayerSpec { descriptor, placement, lut: 0, grades: Default::default(), finer: Default::default(), curves: [0; 2], after: 0, transform: Transform::default(), comp: Compositing::default(), frame: Frame::default(), linear: Light::Encoded, effects: Effects::default(), mask: MatteStack::default(), adjust: false, group: 0, matte: None, premultiplied: false, show: 0, isolate: None }
    }
}

/// Whether frames of `f` have their own alpha: what the engine draws (titles), or a
/// picture with its alpha element's plane.
fn own_alpha(f: PixelFormat) -> bool {
    f == PixelFormat::Rgba8 || f == PixelFormat::RgbaF32 || f.has_alpha_plane()
}

/// What is on one layer's textures: (clip id, frame number).
pub type Shown = Option<(i64, i64)>;

/// Textures for one shape of frame a layer has been sent: the original's, or a proxy's.
struct Variant {
    desc: FrameDescriptor,
    /// Its planes, and the alpha plane's texture (a texel of nothing without one).
    planes: [wgpu::Texture; 4],
    uniform: wgpu::Buffer,
    bind: wgpu::BindGroup,
}

struct GpuLayer {
    spec: LayerSpec,
    /// Its LUT's bind group (group 1): the cube, or the identity for none.
    lut: Arc<wgpu::BindGroup>,
    variants: Vec<Variant>,
    /// The variant holding the shown frame.
    current: usize,
    shown: Shown,
    /// How it is drawn (in a transition: blended, faded, wiped).
    look: Look,
    /// Its effects' textures.
    fx: fx::FxState,
    /// Its drawn shapes' texture.
    shapes: shapes::ShapeState,
    /// Its strokes' textures.
    paint: paint::PaintState,
    /// Where its keys pull from, after the last composite: its picture's size and the
    /// texture (PickKeyColour reads it).
    key_from: Option<((u32, u32), fx::Tex)>,
}

impl GpuLayer {
    /// The settings it is drawn with this frame: its own, or its item's keyframed ones.
    fn drawn(&self) -> LayerSpec {
        keyed(self.spec, &self.look)
    }
}

/// `spec` with the Transform, compositing, frame, effects and mask `look` has from its
/// item's keyframes this frame, if any.
fn keyed(spec: LayerSpec, look: &Look) -> LayerSpec {
    match look.keyed {
        Some(k) => LayerSpec { transform: k.transform, comp: k.comp, frame: k.frame, effects: k.effects, mask: k.mask, ..spec },
        None => spec,
    }
}

#[derive(Clone, Copy, Debug, Default)]
pub struct CompositorStats {
    pub composites: u64,
    pub uploads: u64,
    pub upload_bytes: u64,
    pub max_upload_us: u64,
    pub max_composite_us: u64,
    /// Uploads that had to copy frame data on the calling thread (not staged ahead).
    pub direct_uploads: u64,
}

#[repr(C)]
#[derive(Clone, Copy, Pod, Zeroable)]
struct BlitUniform {
    dst: [f32; 4],
    size: [f32; 4],
    view: [f32; 4],
}

pub struct Compositor {
    gpu: Arc<Gpu>,
    space: WorkingSpace,
    canvas_size: (u32, u32),
    canvas: wgpu::Texture,
    canvas_view: wgpu::TextureView,
    layer_layout: wgpu::BindGroupLayout,
    lut_layout: wgpu::BindGroupLayout,
    /// Each LUT uploaded, by id; 0 the identity a layer without one binds.
    luts: std::collections::HashMap<u32, wgpu::TextureView>,
    /// The LUT the picture is shown through (`set_view_lut`); 0 for none.
    view_lut: u32,
    /// The monitors' own LUT (`set_monitor_lut`).
    monitor_lut: Option<(u32, bool)>,
    /// The picture as shown through it (`view`), for a readout.
    viewed: Option<(wgpu::Texture, wgpu::TextureView)>,
    /// Bind groups of the input LUT and the two look LUTs, by their ids.
    lut_binds: std::collections::HashMap<[u32; 5], Arc<wgpu::BindGroup>>,
    /// Curves' textures by number (curve_tables), dropped once nothing holds the curves.
    curve_views: std::collections::HashMap<u32, wgpu::TextureView>,
    layer_pipeline: wgpu::RenderPipeline,
    /// For a layer that reads what is below it (a blend mode, or linear light): drawn
    /// over a copy of the canvas, no fixed blending.
    blend_pipeline: wgpu::RenderPipeline,
    below_layout: wgpu::BindGroupLayout,
    /// Drawn shapes' pipelines (shapes.rs).
    shapes: shapes::ShapeShared,
    /// A layer through effects: its picture drawn into a texture of its own, the effects'
    /// passes, and the result drawn over a copy of the canvas.
    fx_shared: fx::FxShared,
    paint_shared: paint::PaintShared,
    fx_prepare: wgpu::RenderPipeline,
    fx_blend: wgpu::RenderPipeline,
    /// An adjustment layer's start: the canvas below it corrected.
    fx_adjust: wgpu::RenderPipeline,
    /// The copy of the canvas a blend reads, and the track mattes' pictures.
    below: Below,
    layer_module: wgpu::ShaderModule,
    blit_layout: wgpu::BindGroupLayout,
    blit_module: wgpu::ShaderModule,
    blit_pipelines: Vec<(wgpu::TextureFormat, wgpu::RenderPipeline)>,
    blit_uniform: wgpu::Buffer,
    /// The canvas starts each frame transparent rather than black: a picture drawn alone,
    /// its alpha kept (an item render, renders.rs).
    transparent: bool,
    overlay_module: wgpu::ShaderModule,
    overlay_pipelines: Vec<(wgpu::TextureFormat, wgpu::RenderPipeline)>,
    /// The overlay's triangles, grown as needed.
    overlay_buffer: Option<wgpu::Buffer>,
    layers: Vec<GpuLayer>,
    stats: CompositorStats,
}

impl Compositor {
    /// Start each frame from a transparent canvas, not black: what is drawn keeps its
    /// alpha (premultiplied, as layers land on it), for a readout with alpha.
    pub fn set_transparent(&mut self, on: bool) {
        self.transparent = on;
    }

    pub fn new(gpu: Arc<Gpu>, canvas_size: (u32, u32), space: WorkingSpace) -> Result<Compositor> {
        ensure!(canvas_size.0 > 0 && canvas_size.1 > 0, "canvas must not be empty");
        let max = gpu.device.limits().max_texture_dimension_2d;
        ensure!(canvas_size.0 <= max && canvas_size.1 <= max, "canvas {canvas_size:?} exceeds the GPU's {max}");
        let d = &gpu.device;
        let layer_module = d.create_shader_module(wgpu::ShaderModuleDescriptor {
            label: Some("layer"),
            source: wgpu::ShaderSource::Wgsl(include_str!("layer.wgsl").into()),
        });
        let blit_module = d.create_shader_module(wgpu::ShaderModuleDescriptor {
            label: Some("blit"),
            source: wgpu::ShaderSource::Wgsl(blit_source().into()),
        });
        let overlay_module = d.create_shader_module(wgpu::ShaderModuleDescriptor {
            label: Some("overlay"),
            source: wgpu::ShaderSource::Wgsl(include_str!("overlay.wgsl").into()),
        });
        let uint_tex = |binding| wgpu::BindGroupLayoutEntry {
            binding,
            visibility: wgpu::ShaderStages::FRAGMENT,
            ty: wgpu::BindingType::Texture {
                sample_type: wgpu::TextureSampleType::Uint,
                view_dimension: wgpu::TextureViewDimension::D2,
                multisampled: false,
            },
            count: None,
        };
        let uniform = |binding| wgpu::BindGroupLayoutEntry {
            binding,
            visibility: wgpu::ShaderStages::VERTEX_FRAGMENT,
            ty: wgpu::BindingType::Buffer { ty: wgpu::BufferBindingType::Uniform, has_dynamic_offset: false, min_binding_size: None },
            count: None,
        };
        let layer_layout = d.create_bind_group_layout(&wgpu::BindGroupLayoutDescriptor {
            label: Some("layer"),
            entries: &[uniform(0), uint_tex(1), uint_tex(2), uint_tex(3), uint_tex(4)],
        });
        let lut_layout = d.create_bind_group_layout(&wgpu::BindGroupLayoutDescriptor {
            label: Some("lut"),
            // The color LUT and the two look LUTs, cubes; then the two corrections' curves.
            entries: &[0, 1, 2, 3, 4].map(|binding| wgpu::BindGroupLayoutEntry {
                binding,
                visibility: wgpu::ShaderStages::FRAGMENT,
                ty: wgpu::BindingType::Texture {
                    sample_type: wgpu::TextureSampleType::Float { filterable: false },
                    view_dimension: if binding < 3 { wgpu::TextureViewDimension::D3 } else { wgpu::TextureViewDimension::D2 },
                    multisampled: false,
                },
                count: None,
            }),
        });
        let blit_layout = d.create_bind_group_layout(&wgpu::BindGroupLayoutDescriptor {
            label: Some("blit"),
            entries: &[
                uniform(0),
                wgpu::BindGroupLayoutEntry {
                    binding: 1,
                    visibility: wgpu::ShaderStages::FRAGMENT,
                    ty: wgpu::BindingType::Texture {
                        sample_type: wgpu::TextureSampleType::Float { filterable: false },
                        view_dimension: wgpu::TextureViewDimension::D2,
                        multisampled: false,
                    },
                    count: None,
                },
                wgpu::BindGroupLayoutEntry {
                    binding: 2,
                    visibility: wgpu::ShaderStages::FRAGMENT,
                    ty: wgpu::BindingType::Texture {
                        sample_type: wgpu::TextureSampleType::Float { filterable: false },
                        view_dimension: wgpu::TextureViewDimension::D3,
                        multisampled: false,
                    },
                    count: None,
                },
            ],
        });
        let below_layout = d.create_bind_group_layout(&wgpu::BindGroupLayoutDescriptor {
            label: Some("below"),
            entries: &[0, 1, 2].map(|binding| wgpu::BindGroupLayoutEntry {
                binding,
                visibility: wgpu::ShaderStages::FRAGMENT,
                ty: wgpu::BindingType::Texture {
                    sample_type: wgpu::TextureSampleType::Float { filterable: false },
                    view_dimension: if binding == 2 { wgpu::TextureViewDimension::D2Array } else { wgpu::TextureViewDimension::D2 },
                    multisampled: false,
                },
                count: None,
            }),
        });
        let (canvas, canvas_view) = make_canvas(d, canvas_size, space);
        let below = Below::new(d, &below_layout, canvas_size, space);
        let layer_pipeline = pipeline(d, &[&layer_layout, &lut_layout], &layer_module, "layer", space.format());
        let blend_pipeline = pipeline(d, &[&layer_layout, &lut_layout, &below_layout], &layer_module, "layer_blend", space.format());
        let fx_shared = fx::FxShared::new(d, space.format());
        let paint_shared = paint::PaintShared::new(d, space.format());
        let fx_prepare = pipeline(d, &[&layer_layout, &lut_layout, &below_layout], &layer_module, "fx_prepare", space.format());
        let fx_blend = pipeline(d, &[&layer_layout, &lut_layout, &below_layout, &fx_shared.result_layout], &layer_module, "layer_fx_blend", space.format());
        let fx_adjust = pipeline(d, &[&layer_layout, &lut_layout, &below_layout], &layer_module, "fx_adjust", space.format());
        let blit_uniform = d.create_buffer(&wgpu::BufferDescriptor {
            label: Some("blit"),
            size: std::mem::size_of::<BlitUniform>() as u64,
            usage: wgpu::BufferUsages::UNIFORM | wgpu::BufferUsages::COPY_DST,
            mapped_at_creation: false,
        });
        let shape_shared = shapes::ShapeShared::new(d);
        Ok(Compositor {
            gpu,
            space,
            canvas_size,
            canvas,
            canvas_view,
            layer_layout,
            lut_layout,
            luts: std::collections::HashMap::new(),
            view_lut: 0,
            monitor_lut: None,
            viewed: None,
            lut_binds: std::collections::HashMap::new(),
            curve_views: std::collections::HashMap::new(),
            layer_pipeline,
            blend_pipeline,
            below_layout,
            shapes: shape_shared,
            fx_shared,
            paint_shared,
            fx_prepare,
            fx_blend,
            fx_adjust,
            below,
            layer_module,
            blit_layout,
            blit_module,
            blit_pipelines: Vec::new(),
            blit_uniform,
            transparent: false,
            overlay_module,
            overlay_pipelines: Vec::new(),
            overlay_buffer: None,
            layers: Vec::new(),
            stats: CompositorStats::default(),
        })
    }

    pub fn gpu(&self) -> &Arc<Gpu> {
        &self.gpu
    }

    pub fn working_space(&self) -> WorkingSpace {
        self.space
    }

    /// The canvas, for passes that read it (the readout).
    pub fn canvas_view(&self) -> &wgpu::TextureView {
        &self.canvas_view
    }

    pub fn canvas_size(&self) -> (u32, u32) {
        self.canvas_size
    }

    pub fn stats(&self) -> CompositorStats {
        self.stats
    }

    pub fn reset_stats(&mut self) {
        self.stats = CompositorStats::default();
    }

    /// Switch working space or canvas size. Layers keep their uploaded frames.
    pub fn reconfigure(&mut self, canvas_size: (u32, u32), space: WorkingSpace) -> Result<()> {
        if canvas_size == self.canvas_size && space == self.space {
            return Ok(());
        }
        ensure!(canvas_size.0 > 0 && canvas_size.1 > 0, "canvas must not be empty");
        let d = &self.gpu.device;
        let (canvas, view) = make_canvas(d, canvas_size, space);
        self.canvas = canvas;
        self.canvas_view = view;
        self.viewed = (self.view_lut != 0).then(|| make_canvas(d, canvas_size, WorkingSpace::Half));
        self.below = Below::new(d, &self.below_layout, canvas_size, space);
        if space != self.space {
            self.layer_pipeline = pipeline(d, &[&self.layer_layout, &self.lut_layout], &self.layer_module, "layer", space.format());
            self.blend_pipeline = pipeline(d, &[&self.layer_layout, &self.lut_layout, &self.below_layout], &self.layer_module, "layer_blend", space.format());
            self.fx_shared = fx::FxShared::new(d, space.format());
            self.paint_shared = paint::PaintShared::new(d, space.format());
            self.fx_prepare = pipeline(d, &[&self.layer_layout, &self.lut_layout, &self.below_layout], &self.layer_module, "fx_prepare", space.format());
            self.fx_blend = pipeline(d, &[&self.layer_layout, &self.lut_layout, &self.below_layout, &self.fx_shared.result_layout], &self.layer_module, "layer_fx_blend", space.format());
            self.fx_adjust = pipeline(d, &[&self.layer_layout, &self.lut_layout, &self.below_layout], &self.layer_module, "fx_adjust", space.format());
            for l in &mut self.layers {
                l.fx = fx::FxState::default();
            }
        }
        self.space = space;
        self.canvas_size = canvas_size;
        let specs: Vec<LayerSpec> = self.layers.iter().map(|l| l.spec).collect();
        for (i, s) in specs.into_iter().enumerate() {
            self.write_layer_uniform(i, s);
        }
        Ok(())
    }

    /// Replace the layer stack, bottom first. Textures are kept for layers whose frame
    /// shape is unchanged.
    pub fn set_layers(&mut self, specs: &[LayerSpec]) -> Result<()> {
        let mut old: Vec<Option<GpuLayer>> = std::mem::take(&mut self.layers).into_iter().map(Some).collect();
        for spec in specs {
            let reuse = old.iter_mut().find(|l| l.as_ref().is_some_and(|l| l.spec.descriptor == spec.descriptor && l.spec.adjust == spec.adjust)).and_then(|l| l.take());
            // A layer keeps the textures of every frame shape it was sent (its proxies).
            let layer = match reuse {
                Some(mut l) => {
                    l.spec = *spec;
                    l.lut = self.lut_bind(*spec)?;
                    l.look = Look::default();
                    l
                }
                None => self.make_layer(*spec)?,
            };
            self.layers.push(layer);
        }
        for i in 0..self.layers.len() {
            let s = self.layers[i].spec;
            self.write_layer_uniform(i, s);
        }
        Ok(())
    }

    pub fn set_placement(&mut self, layer: usize, placement: Placement) -> Result<()> {
        ensure!(layer < self.layers.len(), "no layer {layer}");
        self.layers[layer].spec.placement = placement;
        let s = self.layers[layer].spec;
        self.write_layer_uniform(layer, s);
        Ok(())
    }

    /// Correct layer `layer` with `grades` (its item's and its track's), its item's kept
    /// to a window as `isolate` says, from the next composite on.
    pub fn set_grades(&mut self, layer: usize, grades: [Grade; 2], isolate: Option<(u32, Grade)>) -> Result<()> {
        ensure!(layer < self.layers.len(), "no layer {layer}");
        let mut s = self.layers[layer].spec;
        s.grades = grades;
        s.isolate = isolate;
        self.layers[layer].lut = self.lut_bind(s)?;
        self.layers[layer].spec = s;
        self.write_layer_uniform(layer, s);
        Ok(())
    }

    /// Layer `layer`'s corrections' curves, ranges, secondaries and solo (its item's and
    /// its track's), from the next composite on.
    pub fn set_finer(&mut self, layer: usize, finer: [media::curves::Finer; 2], curves: [u32; 2]) -> Result<()> {
        ensure!(layer < self.layers.len(), "no layer {layer}");
        let mut s = self.layers[layer].spec;
        s.finer = finer;
        s.curves = curves;
        self.layers[layer].lut = self.lut_bind(s)?;
        self.layers[layer].spec = s;
        self.write_layer_uniform(layer, s);
        Ok(())
    }

    /// Move, scale, turn and crop layer `layer` by `transform` from the next composite on.
    pub fn set_transform(&mut self, layer: usize, transform: Transform) -> Result<()> {
        ensure!(layer < self.layers.len(), "no layer {layer}");
        self.layers[layer].spec.transform = transform;
        let s = self.layers[layer].spec;
        self.write_layer_uniform(layer, s);
        Ok(())
    }

    /// Frame layer `layer` by `frame` (rounded corners, a border, a shadow) from the next
    /// composite on.
    pub fn set_frame(&mut self, layer: usize, frame: Frame) -> Result<()> {
        ensure!(layer < self.layers.len(), "no layer {layer}");
        self.layers[layer].spec.frame = frame;
        let s = self.layers[layer].spec;
        self.write_layer_uniform(layer, s);
        Ok(())
    }

    /// Put layer `layer` through `effects` and keep what `mask` says of it, from the next
    /// composite on.
    pub fn set_effects(&mut self, layer: usize, effects: Effects, mask: MatteStack) -> Result<()> {
        ensure!(layer < self.layers.len(), "no layer {layer}");
        self.layers[layer].spec.effects = effects;
        self.layers[layer].spec.mask = mask;
        let s = self.layers[layer].spec;
        self.write_layer_uniform(layer, s);
        Ok(())
    }

    /// Show layer `layer` as it lands, as its matte, or its matte over it (layer::SHOW_*),
    /// from the next composite on: for a monitor, never for output.
    pub fn set_show(&mut self, layer: usize, show: u32) -> Result<()> {
        ensure!(layer < self.layers.len(), "no layer {layer}");
        self.layers[layer].spec.show = show;
        let s = self.layers[layer].spec;
        self.write_layer_uniform(layer, s);
        Ok(())
    }

    /// Land layer `layer` on what is below by `comp`, in linear light if `linear`, from
    /// the next composite on.
    pub fn set_compositing(&mut self, layer: usize, comp: Compositing, linear: Light) -> Result<()> {
        ensure!(layer < self.layers.len(), "no layer {layer}");
        self.layers[layer].spec.comp = comp;
        self.layers[layer].spec.linear = linear;
        let s = self.layers[layer].spec;
        self.write_layer_uniform(layer, s);
        Ok(())
    }

    pub fn layer_count(&self) -> usize {
        self.layers.len()
    }

    /// Where layer `i` lands on the canvas: x, y, width, height in canvas pixels.
    pub fn layer_rect(&self, i: usize) -> Option<[f32; 4]> {
        let l = self.layers.get(i)?;
        let size = if l.spec.adjust { self.canvas_size } else { (l.spec.descriptor.width, l.spec.descriptor.height) };
        let r = if l.spec.adjust { Placement::Fit.rect(size, self.canvas_size) } else { l.spec.placement.rect(size, self.canvas_size) };
        let t = l.drawn().transform;
        Some(if t.is_identity() { r } else { t.bounds(r) })
    }

    /// What frame each layer's textures hold.
    pub fn shown(&self) -> Vec<Shown> {
        self.layers.iter().map(|l| l.shown).collect()
    }

    fn make_layer(&mut self, spec: LayerSpec) -> Result<GpuLayer> {
        let lut = self.lut_bind(spec)?;
        Ok(GpuLayer { spec, lut, variants: vec![self.make_variant(spec.descriptor)?], current: 0, shown: None, look: Look::default(), fx: fx::FxState::default(), shapes: shapes::ShapeState::default(), paint: paint::PaintState::default(), key_from: None })
    }

    /// The cube's range for layer uniforms, None for no LUT.
    fn lut_domain(&self, id: u32) -> Option<(f32, f32, f32)> {
        (id != 0).then(|| lut::get(id).map(|c| (c.lo, c.hi, c.then.code())).unwrap_or((0.0, 1.0, 1.0)))
    }

    /// The uniform of a layer of `spec` for frames shaped `desc`, drawn with `look`.
    fn params(&self, desc: FrameDescriptor, spec: LayerSpec, look: &Look) -> LayerParams {
        let spec = keyed(spec, look);
        // An adjustment layer is the canvas, whatever its frames are.
        let (desc, spec) = if spec.adjust {
            let (width, height) = self.canvas_size;
            let canvas = FrameDescriptor { width, height, ..desc };
            (canvas, LayerSpec { descriptor: canvas, placement: Placement::Fit, ..spec })
        } else {
            (desc, spec)
        };
        let looks = spec.grades.map(|g| self.lut_domain(g.look).map(|d| (d.0, d.1)));
        let p = LayerParams::new(desc, (spec.descriptor.width, spec.descriptor.height), spec.placement, self.canvas_size)
            .with_look(look)
            .with_lut(self.lut_domain(spec.lut))
            .with_grades(&spec.grades, looks)
            .with_finer(&spec.finer)
            .with_curves(spec.curves.map(|id| curve_tables::get(id).map_or((false, false), |t| (t.value, t.hue))))
            .with_outside(spec.isolate.map(|i| i.1))
            .with_transform(&spec.transform)
            .with_compositing(&spec.comp, spec.linear)
            .with_mask(&spec.mask, spec.isolate.map(|i| i.0))
            // A track source in its stack reads the track matte there, not after it.
            .with_matte(spec.matte.filter(|_| spec.group == 0 && spec.mask.track().is_none()).map(|m| m.1))
            .with_premultiplied(spec.premultiplied);
        let rect = p.dst;
        let canvas = self.canvas_size;
        // A title (anything with its own alpha) is framed by its letters: only a shadow, a
        // blur of its alpha (`letters`).
        if own_alpha(desc.format) {
            if spec.adjust || !spec.frame.shadow {
                return p.with_show(spec.show, canvas);
            }
            let f = Frame { border: false, radius: 0.0, ..spec.frame };
            return p.with_frame(&f, &spec.transform, rect).with_letters().with_show(spec.show, canvas);
        }
        p.with_frame(&spec.frame, &spec.transform, rect).with_show(spec.show, canvas)
    }

    /// Whether layer `l` reads what is below it: a blend mode other than Normal, or
    /// blending in linear light where it does not cover what is below completely.
    fn reads_below(&self, l: &GpuLayer) -> bool {
        let d = l.drawn();
        let c = d.comp;
        let framed = !d.frame.is_plain() && !own_alpha(l.variants[l.current].desc.format);
        // Drawn shapes are read from their texture, bound with what is below.
        if c.blend != BlendMode::Normal || framed || Self::through_fx(l) || (l.spec.matte.is_some() && l.spec.group == 0) || d.mask.has_layers() {
            return true;
        }
        let solid = c.opacity >= 1.0 && Look { keyed: None, ..l.look } == Look::default() && (!own_alpha(l.variants[l.current].desc.format) || c.alpha == media::composite::AlphaMode::Ignore) && c.alpha != media::composite::AlphaMode::Invert;
        l.spec.linear != Light::Encoded && !solid
    }

    /// Whether layer `l` is drawn from a texture of its own made first: through its
    /// effects, or an adjustment layer.
    fn through_fx(l: &GpuLayer) -> bool {
        l.spec.adjust || l.drawn().effects.acts() || Self::letters(l) || (!l.spec.adjust && (l.drawn().mask.paint != 0 || l.drawn().mask.sources().any(|s| s.kind == media::matte::SourceKind::Key)))
    }

    /// Whether layer `l` is a title (a drawn picture with its own alpha) with a shadow,
    /// which follows its letters: a blur of its alpha.
    fn letters(l: &GpuLayer) -> bool {
        !l.spec.adjust && l.drawn().frame.shadow && own_alpha(l.variants[l.current].desc.format)
    }

    /// The bind group of a layer's input LUT and look LUTs.
    fn lut_bind(&mut self, spec: LayerSpec) -> Result<Arc<wgpu::BindGroup>> {
        let mut ids = [spec.lut, spec.grades[0].look, spec.grades[1].look, spec.curves[0], spec.curves[1]];
        // Curves let go since the layer was described (a correction changed while its
        // frame was on the way): drawn without them, as the shader is told (LayerParams
        // with_curves), until the layer's next description names the ones it has now.
        for id in &mut ids[3..] {
            if *id != 0 && !self.curve_views.contains_key(id) && curve_tables::get(*id).is_none() {
                *id = 0;
            }
        }
        if let Some(b) = self.lut_binds.get(&ids) {
            return Ok(b.clone());
        }
        // Curves nothing holds any more: their textures and what bound them go.
        if self.curve_views.len() > 16 {
            self.curve_views.retain(|id, _| *id == 0 || curve_tables::get(*id).is_some());
            let have = &self.curve_views;
            self.lut_binds.retain(|k, _| have.contains_key(&k[3]) && have.contains_key(&k[4]));
        }
        for id in &ids[..3] {
            self.lut_view(*id)?;
        }
        for id in &ids[3..] {
            self.curve_view(*id)?;
        }
        let bind = Arc::new(self.gpu.device.create_bind_group(&wgpu::BindGroupDescriptor {
            label: Some("lut"),
            layout: &self.lut_layout,
            entries: &[0, 1, 2, 3, 4].map(|k| wgpu::BindGroupEntry {
                binding: k,
                resource: wgpu::BindingResource::TextureView(if k < 3 { &self.luts[&ids[k as usize]] } else { &self.curve_views[&ids[k as usize]] }),
            }),
        }));
        self.lut_binds.insert(ids, bind.clone());
        Ok(bind)
    }

    /// Curves `id`'s texture, a row a curve (media::curves::ROWS), uploaded the first
    /// time (0: one the shader never reads).
    fn curve_view(&mut self, id: u32) -> Result<()> {
        use media::curves::SAMPLES;
        if self.curve_views.contains_key(&id) {
            return Ok(());
        }
        let rows: Vec<f32> = if id == 0 { vec![0.0; SAMPLES * 8] } else { curve_tables::get(id).ok_or_else(|| anyhow::anyhow!("no curves {id}"))?.rows.iter().flatten().copied().collect() };
        let size = wgpu::Extent3d { width: SAMPLES as u32, height: 8, depth_or_array_layers: 1 };
        let texture = self.gpu.device.create_texture(&wgpu::TextureDescriptor {
            label: Some("curves"),
            size,
            mip_level_count: 1,
            sample_count: 1,
            dimension: wgpu::TextureDimension::D2,
            format: wgpu::TextureFormat::R32Float,
            usage: wgpu::TextureUsages::TEXTURE_BINDING | wgpu::TextureUsages::COPY_DST,
            view_formats: &[],
        });
        self.gpu.queue.write_texture(
            wgpu::TexelCopyTextureInfo { texture: &texture, mip_level: 0, origin: wgpu::Origin3d::ZERO, aspect: wgpu::TextureAspect::All },
            bytemuck::cast_slice(&rows),
            wgpu::TexelCopyBufferLayout { offset: 0, bytes_per_row: Some(SAMPLES as u32 * 4), rows_per_image: Some(8) },
            size,
        );
        self.curve_views.insert(id, texture.create_view(&Default::default()));
        Ok(())
    }

    /// LUT `id`'s texture, its cube uploaded the first time (0: the identity, a cube of
    /// two that the shader never reads).
    fn lut_view(&mut self, id: u32) -> Result<()> {
        if self.luts.contains_key(&id) {
            return Ok(());
        }
        let cube = if id == 0 { lut::Cube::from_fn(2, (0.0, 1.0), |c| c) } else { (*lut::get(id).ok_or_else(|| anyhow::anyhow!("no LUT {id}"))?).clone() };
        let d = &self.gpu.device;
        let n = cube.size;
        let texture = d.create_texture(&wgpu::TextureDescriptor {
            label: Some("lut"),
            size: wgpu::Extent3d { width: n, height: n, depth_or_array_layers: n },
            mip_level_count: 1,
            sample_count: 1,
            dimension: wgpu::TextureDimension::D3,
            format: wgpu::TextureFormat::Rgba16Float,
            usage: wgpu::TextureUsages::TEXTURE_BINDING | wgpu::TextureUsages::COPY_DST,
            view_formats: &[],
        });
        let texels: Vec<u16> = cube.data.iter().flat_map(|c| [half(c[0]), half(c[1]), half(c[2]), half(1.0)]).collect();
        self.gpu.queue.write_texture(
            wgpu::TexelCopyTextureInfo { texture: &texture, mip_level: 0, origin: wgpu::Origin3d::ZERO, aspect: wgpu::TextureAspect::All },
            bytemuck::cast_slice(&texels),
            wgpu::TexelCopyBufferLayout { offset: 0, bytes_per_row: Some(n * 8), rows_per_image: Some(n) },
            wgpu::Extent3d { width: n, height: n, depth_or_array_layers: n },
        );
        let view = texture.create_view(&wgpu::TextureViewDescriptor { dimension: Some(wgpu::TextureViewDimension::D3), ..Default::default() });
        self.luts.insert(id, view);
        Ok(())
    }

    /// The variant of layer `i` for frames shaped `desc`, made the first time it is needed.
    fn variant(&mut self, i: usize, desc: &FrameDescriptor) -> Result<usize> {
        let layer = self.layers.get(i).ok_or_else(|| anyhow::anyhow!("no layer {i}"))?;
        if let Some(v) = layer.variants.iter().position(|v| v.desc == *desc) {
            return Ok(v);
        }
        let spec = layer.spec;
        let v = self.make_variant(*desc)?;
        let p = self.params(v.desc, spec, &layer.look);
        self.gpu.queue.write_buffer(&v.uniform, 0, bytemuck::bytes_of(&p));
        self.layers[i].variants.push(v);
        Ok(self.layers[i].variants.len() - 1)
    }

    fn make_variant(&self, desc: FrameDescriptor) -> Result<Variant> {
        let d = &self.gpu.device;
        let fmt = desc.format;
        let texture = |label, (width, height), format| {
            d.create_texture(&wgpu::TextureDescriptor {
                label: Some(label),
                size: wgpu::Extent3d { width, height, depth_or_array_layers: 1 },
                mip_level_count: 1,
                sample_count: 1,
                dimension: wgpu::TextureDimension::D2,
                format,
                usage: wgpu::TextureUsages::TEXTURE_BINDING | wgpu::TextureUsages::COPY_DST,
                view_formats: &[],
            })
        };
        let planes: Vec<wgpu::Texture> = if fmt == PixelFormat::Rgba8 || fmt == PixelFormat::RgbaF32 {
            // One packed plane; the other bindings are left a texel each. Float values
            // are carried as their bits (the layer's planes are read as whole numbers).
            vec![
                texture("plane0", (desc.width, desc.height), if fmt == PixelFormat::Rgba8 { wgpu::TextureFormat::Rgba8Uint } else { wgpu::TextureFormat::Rgba32Uint }),
                texture("plane1", (1, 1), wgpu::TextureFormat::R8Uint),
                texture("plane2", (1, 1), wgpu::TextureFormat::R8Uint),
                texture("plane3", (1, 1), wgpu::TextureFormat::R8Uint),
            ]
        } else {
            ensure!(matches!(fmt.planes().len(), 3 | 4), "{fmt:?} is not a planar format the compositor reads yet");
            let texel = match fmt.sample_bytes() {
                1 => wgpu::TextureFormat::R8Uint,
                2 => wgpu::TextureFormat::R16Uint,
                n => bail!("{n}-byte samples are not supported"),
            };
            let mut planes: Vec<wgpu::Texture> = fmt
                .planes()
                .iter()
                .enumerate()
                .map(|(i, &(dx, dy))| texture(["plane0", "plane1", "plane2", "plane3"][i], (desc.width.div_ceil(dx), desc.height.div_ceil(dy)), texel))
                .collect();
            if planes.len() == 3 {
                planes.push(texture("plane3", (1, 1), texel));
            }
            planes
        };
        let planes: [wgpu::Texture; 4] = planes.try_into().map_err(|_| anyhow::anyhow!("plane count"))?;
        let uniform = d.create_buffer(&wgpu::BufferDescriptor {
            label: Some("layer"),
            size: std::mem::size_of::<LayerParams>() as u64,
            usage: wgpu::BufferUsages::UNIFORM | wgpu::BufferUsages::COPY_DST,
            mapped_at_creation: false,
        });
        let views: Vec<wgpu::TextureView> = planes.iter().map(|t| t.create_view(&Default::default())).collect();
        let bind = d.create_bind_group(&wgpu::BindGroupDescriptor {
            label: Some("layer"),
            layout: &self.layer_layout,
            entries: &[
                wgpu::BindGroupEntry { binding: 0, resource: uniform.as_entire_binding() },
                wgpu::BindGroupEntry { binding: 1, resource: wgpu::BindingResource::TextureView(&views[0]) },
                wgpu::BindGroupEntry { binding: 2, resource: wgpu::BindingResource::TextureView(&views[1]) },
                wgpu::BindGroupEntry { binding: 3, resource: wgpu::BindingResource::TextureView(&views[2]) },
                wgpu::BindGroupEntry { binding: 4, resource: wgpu::BindingResource::TextureView(&views[3]) },
            ],
        });
        Ok(Variant { desc, planes, uniform, bind })
    }

    fn write_layer_uniform(&self, i: usize, spec: LayerSpec) {
        let look = self.layers[i].look;
        for v in &self.layers[i].variants {
            let p = self.params(v.desc, spec, &look);
            self.gpu.queue.write_buffer(&v.uniform, 0, bytemuck::bytes_of(&p));
        }
    }

    /// Draw layer `i` with `look` from the next composite on. True if that changes it.
    pub fn set_look(&mut self, i: usize, look: Look) -> bool {
        let Some(l) = self.layers.get_mut(i) else { return false };
        if l.look == look {
            return false;
        }
        l.look = look;
        let s = l.spec;
        self.write_layer_uniform(i, s);
        true
    }

    /// Upload one decoded frame to layer `i`, unless it is already there. `data` holds
    /// the planes back to back, as the decoder packs them.
    pub fn upload(&mut self, i: usize, id: (i64, i64), desc: &FrameDescriptor, data: &[u8]) -> Result<bool> {
        if self.layers.get(i).ok_or_else(|| anyhow::anyhow!("no layer {i}"))?.shown == Some(id) {
            return Ok(false);
        }
        let v = self.variant(i, desc)?;
        let layer = &mut self.layers[i];
        let t0 = Instant::now();
        let bps = desc.format.texel_bytes();
        let mut offset = 0usize;
        for (tex, &(dx, dy)) in layer.variants[v].planes.iter().zip(desc.format.planes()) {
            let (w, h) = (desc.width.div_ceil(dx), desc.height.div_ceil(dy));
            let len = (w * h * bps) as usize;
            ensure!(offset + len <= data.len(), "frame data is {} bytes, too short for its planes", data.len());
            self.gpu.queue.write_texture(
                wgpu::TexelCopyTextureInfo { texture: tex, mip_level: 0, origin: wgpu::Origin3d::ZERO, aspect: wgpu::TextureAspect::All },
                &data[offset..offset + len],
                wgpu::TexelCopyBufferLayout { offset: 0, bytes_per_row: Some(w * bps), rows_per_image: Some(h) },
                wgpu::Extent3d { width: w, height: h, depth_or_array_layers: 1 },
            );
            offset += len;
        }
        layer.shown = Some(id);
        layer.current = v;
        self.stats.uploads += 1;
        self.stats.direct_uploads += 1;
        self.stats.upload_bytes += offset as u64;
        self.stats.max_upload_us = self.stats.max_upload_us.max(t0.elapsed().as_micros() as u64);
        Ok(true)
    }

    /// Put a frame the stager already holds on layer `i`: the GPU copies it, the CPU only
    /// records the copy. Ok(None) if the stager doesn't have it.
    pub fn upload_staged(&mut self, i: usize, id: (i64, i64), stager: &Stager) -> Result<Option<bool>> {
        if self.layers.get(i).ok_or_else(|| anyhow::anyhow!("no layer {i}"))?.shown == Some(id) {
            return Ok(Some(false));
        }
        let Some(desc) = stager.ready_desc(i, id) else { return Ok(None) };
        let v = self.variant(i, &desc)?;
        let layer = &mut self.layers[i];
        let t0 = Instant::now();
        let mut enc = self.gpu.device.create_command_encoder(&wgpu::CommandEncoderDescriptor { label: Some("staged upload") });
        let t1 = Instant::now();
        let Some(buffer) = stager.copy_into(&mut enc, i, id, &layer.variants[v].planes) else { return Ok(None) };
        let t2 = Instant::now();
        self.gpu.queue.submit([enc.finish()]);
        let t3 = Instant::now();
        stager.release(i, &buffer);
        // Each is a moment's work: one that takes milliseconds waited for something
        // another thread held, and which says what.
        if t0.elapsed() > Duration::from_millis(4) {
            let ms = |a: Instant, b: Instant| b.duration_since(a).as_secs_f64() * 1e3;
            eprintln!(
                "slow staged upload, layer {i}: its encoder {:.1} ms, the copy recorded {:.1}, submitted {:.1}, its buffer asked back {:.1}",
                ms(t0, t1), ms(t1, t2), ms(t2, t3), ms(t3, Instant::now())
            );
        }
        layer.shown = Some(id);
        layer.current = v;
        self.stats.uploads += 1;
        self.stats.upload_bytes += buffer.size();
        self.stats.max_upload_us = self.stats.max_upload_us.max(t0.elapsed().as_micros() as u64);
        Ok(Some(true))
    }

    /// Forget what layer `i` holds, so it is skipped until the next upload.
    pub fn clear_layer(&mut self, i: usize) {
        if let Some(l) = self.layers.get_mut(i) {
            l.shown = None;
        }
    }

    /// Draw every layer that holds a frame, bottom first, onto a black canvas. Layers
    /// that only lay themselves over what is below are drawn together in one pass with
    /// fixed blending (as every layer was before blend modes); a layer that reads what
    /// is below has the canvas under it copied first and gets a pass of its own.
    pub fn composite(&mut self) {
        let t0 = Instant::now();
        let mut enc = self.gpu.device.create_command_encoder(&wgpu::CommandEncoderDescriptor { label: Some("composite") });
        let shown: Vec<usize> = (0..self.layers.len()).filter(|&i| self.layers[i].shown.is_some()).collect();
        // Each track matte's picture first, alone over transparent; then the canvas.
        // One with nothing on it now is cleared: it keeps nothing (or, inverted, all).
        let groups = shown
            .iter()
            .map(|&i| (self.layers[i].spec.group as usize).max(self.layers[i].spec.matte.map_or(0, |m| m.0 as usize)))
            .max()
            .unwrap_or(0)
            .min(media::effects::MAX_MATTES);
        self.below.ensure(&self.gpu.device, &self.below_layout, groups);
        for g in (1..=groups).chain([0]) {
            let in_group: Vec<usize> = shown.iter().copied().filter(|&i| self.layers[i].spec.group as usize == g).collect();
            self.draw(&mut enc, g, &in_group);
        }
        self.gpu.queue.submit([enc.finish()]);
        self.stats.composites += 1;
        self.stats.max_composite_us = self.stats.max_composite_us.max(t0.elapsed().as_micros() as u64);
    }

    /// Draw layers `shown`, bottom first, onto target `g`: the canvas (0, over black) or
    /// track matte g's picture (over transparent).
    fn draw(&mut self, enc: &mut wgpu::CommandEncoder, g: usize, shown: &[usize]) {
        let (cw, ch) = self.canvas_size;
        let clear = if g == 0 && !self.transparent { wgpu::Color::BLACK } else { wgpu::Color::TRANSPARENT };
        let mut k = 0;
        let mut first = true;
        loop {
            // The next run: one layer that reads below, or as many as follow that don't.
            let reads = k < shown.len() && self.reads_below(&self.layers[shown[k]]);
            let end = if reads { k + 1 } else { (k..shown.len()).find(|&j| self.reads_below(&self.layers[shown[j]])).unwrap_or(shown.len()) };
            if reads && first {
                // Nothing drawn yet: clear it so there is black (or nothing) below to read.
                clear_pass(enc, self.target(g).1, clear);
                first = false;
            }
            let mut through = None;
            if reads {
                let i = shown[k];
                let l = &self.layers[i];
                let p = self.params(l.variants[l.current].desc, l.spec, &l.look);
                let adjust = l.spec.adjust;
                let x0 = p.bbox[0].floor().clamp(0.0, cw as f32) as u32;
                let y0 = p.bbox[1].floor().clamp(0.0, ch as f32) as u32;
                let x1 = (p.bbox[0] + p.bbox[2]).ceil().clamp(0.0, cw as f32) as u32;
                let y1 = (p.bbox[1] + p.bbox[3]).ceil().clamp(0.0, ch as f32) as u32;
                // An adjustment layer's effects read past what it covers: all of it.
                let (x0, y0, x1, y1) = if adjust { (0, 0, cw, ch) } else { (x0, y0, x1, y1) };
                if x1 > x0 && y1 > y0 {
                    enc.copy_texture_to_texture(
                        wgpu::TexelCopyTextureInfo { texture: self.target(g).0, mip_level: 0, origin: wgpu::Origin3d { x: x0, y: y0, z: 0 }, aspect: wgpu::TextureAspect::All },
                        wgpu::TexelCopyTextureInfo { texture: &self.below.copy, mip_level: 0, origin: wgpu::Origin3d { x: x0, y: y0, z: 0 }, aspect: wgpu::TextureAspect::All },
                        wgpu::Extent3d { width: x1 - x0, height: y1 - y0, depth_or_array_layers: 1 },
                    );
                }
                // Its drawn shapes into their texture, before the pass that reads them.
                let drawn_mask = l.drawn().mask;
                if drawn_mask.has_layers() {
                    let dst = p.dst;
                    let l = &mut self.layers[i];
                    l.shapes.draw(&self.shapes, &self.gpu.device, &self.gpu.queue, enc, &drawn_mask, dst);
                }
                let l = &self.layers[i];
                if Self::through_fx(l) {
                    // Its picture (or, adjusting, the canvas below corrected) into a
                    // texture, then its effects' passes. After what is below is drawn,
                    // so an adjustment layer sees it.
                    let l = &mut self.layers[i];
                    let v = &l.variants[l.current];
                    let (size, rect) = if adjust {
                        (self.canvas_size, [0.0, 0.0, cw as f32, ch as f32])
                    } else {
                        ((v.desc.width, v.desc.height), l.spec.placement.rect((l.spec.descriptor.width, l.spec.descriptor.height), self.canvas_size))
                    };
                    let drawn = l.drawn();
                    let (mut passes, result, key_from) = fx::plan_keyed(&drawn.effects, size.0 as f32 / rect[2]);
                    l.key_from = Some((size, key_from));
                    // Its keys, pulled from the picture its effects leave (before a despill), each into its
                    // layer of the shape texture after the passes (its refinement in the
                    // original's pixels: a proxy's are fewer).
                    let mut keys = Vec::new();
                    let mut paint_layer = None;
                    let scale = v.desc.width as f32 / l.spec.descriptor.width.max(1) as f32;
                    if !adjust {
                        let mut layer = 0u32;
                        for s in drawn.mask.sources() {
                            if !s.kind.is_layered() {
                                continue;
                            }
                            if s.kind == media::matte::SourceKind::Key {
                                let j = keys.len();
                                let t = fx::plan_key(&mut passes, key_from, j, &s.key, scale);
                                keys.push((layer, t, j, s.key.plate));
                            }
                            if s.kind == media::matte::SourceKind::Paint {
                                paint_layer = Some(layer);
                            }
                            layer += 1;
                        }
                    }
                    // A title's shadow: its softness (as a picture's: an erf edge of that
                    // width) in its own texels, before its Transform scales it.
                    let shadow = if Self::letters(l) {
                        let t = &drawn.transform;
                        let scale = ((t.scale[0].abs() + t.scale[1].abs()) / 2.0).max(1e-3);
                        let sigma = drawn.frame.shadow_softness / (2.0 * std::f32::consts::SQRT_2) * size.0 as f32 / rect[2] / scale;
                        fx::plan_shadow(&mut passes, result, sigma);
                        fx::SHADOW
                    } else {
                        result
                    };
                    let format = self.space.format();
                    {
                        let view = l.fx.view(&self.gpu.device, format, size, fx::START);
                        let mut pass = enc.begin_render_pass(&wgpu::RenderPassDescriptor {
                            label: Some("effects start"),
                            color_attachments: &[Some(wgpu::RenderPassColorAttachment {
                                view,
                                depth_slice: None,
                                resolve_target: None,
                                ops: wgpu::Operations { load: wgpu::LoadOp::Clear(wgpu::Color::TRANSPARENT), store: wgpu::StoreOp::Store },
                            })],
                            depth_stencil_attachment: None,
                            timestamp_writes: None,
                            occlusion_query_set: None,
                            multiview_mask: None,
                        });
                        pass.set_pipeline(if adjust { &self.fx_adjust } else { &self.fx_prepare });
                        pass.set_bind_group(0, &v.bind, &[]);
                        pass.set_bind_group(1, &*l.lut, &[]);
                        // With its drawn shapes (its correction's window may be one).
                        match l.shapes.view().filter(|_| drawn.mask.has_layers()) {
                            Some(sv) => {
                                let b = self.below.bind_shapes(&self.gpu.device, &self.below_layout, 0, sv);
                                pass.set_bind_group(2, &b, &[]);
                            }
                            None => pass.set_bind_group(2, &self.below.binds[0], &[]),
                        }
                        pass.draw(0..6, 0..1);
                    }
                    // Its strokes, on the picture its effects start from (after its
                    // correction), and its painted matte.
                    let strokes = if adjust { None } else { media::paint::sets::get(drawn.mask.paint) };
                    if let Some(strokes) = &strokes {
                        l.fx.view(&self.gpu.device, format, size, fx::START);
                        if let (Some(tex), Some(view)) = (l.fx.texture(size, fx::START), l.fx.made(size, fx::START)) {
                            l.paint.run(&self.paint_shared, &self.gpu.device, enc, format, size, scale, strokes, (tex, view), paint_layer.is_some());
                        }
                    }
                    for &(_, _, j, plate) in &keys {
                        if plate != 0 {
                            l.fx.put_plate(&self.gpu, format, size, fx::plate_tex(j), plate);
                        } else {
                            l.fx.view(&self.gpu.device, format, size, fx::plate_tex(j));
                        }
                    }
                    l.fx.run(&self.fx_shared, &self.gpu, format, enc, size, &passes, result, shadow);
                    let dst = p.dst;
                    let (fxs, shapes) = (&l.fx, &mut l.shapes);
                    for (layer, t, _, _) in keys {
                        if let Some(view) = fxs.made(size, t) {
                            shapes.draw_from(&self.shapes, &self.gpu.device, enc, layer, view, dst);
                        }
                    }
                    if let (Some(layer), Some(view)) = (paint_layer, strokes.as_ref().and_then(|_| l.paint.matte())) {
                        l.shapes.draw_from(&self.shapes, &self.gpu.device, enc, layer, view, dst);
                    }
                    through = Some((size, result, shadow));
                }
            }
            if end > k || first {
                let mut pass = enc.begin_render_pass(&wgpu::RenderPassDescriptor {
                    label: Some("composite"),
                    color_attachments: &[Some(wgpu::RenderPassColorAttachment {
                        view: self.target(g).1,
                        depth_slice: None,
                        resolve_target: None,
                        ops: wgpu::Operations { load: if first { wgpu::LoadOp::Clear(clear) } else { wgpu::LoadOp::Load }, store: wgpu::StoreOp::Store },
                    })],
                    depth_stencil_attachment: None,
                    timestamp_writes: None,
                    occlusion_query_set: None,
                    multiview_mask: None,
                });
                let through = through.and_then(|(size, t, sh)| self.layers[shown[k]].fx.result(size, t, sh));
                pass.set_pipeline(if through.is_some() {
                    &self.fx_blend
                } else if reads {
                    &self.blend_pipeline
                } else {
                    &self.layer_pipeline
                });
                if reads {
                    // With its track matte's picture (drawn already), on the canvas.
                    let m = if g == 0 { self.layers[shown[k]].spec.matte.map_or(0, |m| m.0 as usize) } else { 0 };
                    let m = m.min(self.below.mattes.len());
                    match self.layers[shown[k]].shapes.view().filter(|_| self.layers[shown[k]].drawn().mask.has_layers()) {
                        Some(v) => {
                            let b = self.below.bind_shapes(&self.gpu.device, &self.below_layout, m, v);
                            pass.set_bind_group(2, &b, &[]);
                        }
                        None => pass.set_bind_group(2, &self.below.binds[m], &[]),
                    }
                }
                if let Some(b) = through {
                    pass.set_bind_group(3, b, &[]);
                }
                for &i in &shown[k..end] {
                    let l = &self.layers[i];
                    pass.set_bind_group(0, &l.variants[l.current].bind, &[]);
                    pass.set_bind_group(1, &*l.lut, &[]);
                    pass.draw(0..6, 0..1);
                }
                first = false;
            }
            if end >= shown.len() {
                break;
            }
            k = end;
        }
    }

    /// Target `g`'s texture and view: the canvas (0), else track matte g's picture.
    fn target(&self, g: usize) -> (&wgpu::Texture, &wgpu::TextureView) {
        if g == 0 { (&self.canvas, &self.canvas_view) } else { (&self.below.mattes[g - 1].0, &self.below.mattes[g - 1].1) }
    }

    /// Draw the canvas into `target` (a window's surface texture), fitted and letterboxed,
    /// and `marks` over it (those only for a still picture if `still`).
    /// Show the picture through LUT `id` ([`lut::register`]; 0: as it is) wherever it is
    /// presented: an HDR sequence's on an ordinary screen. What is sampled for scopes
    /// and read back stays as composited.
    pub fn set_view_lut(&mut self, id: u32) -> Result<()> {
        self.lut_view(if id == lut::ACES_REC709 { 0 } else { id })?;
        self.view_lut = id;
        if id != 0 && self.viewed.is_none() {
            self.viewed = Some(make_canvas(&self.gpu.device, self.canvas_size, WorkingSpace::Half));
        }
        Ok(())
    }

    /// The picture a readout reads: as shown through the view LUT where there is one
    /// (drawn by `view`), else the canvas.
    pub fn shown_view(&self) -> &wgpu::TextureView {
        match (&self.viewed, self.view_lut) {
            (Some((_, v)), id) if id != 0 => v,
            _ => &self.canvas_view,
        }
    }

    /// Draw the canvas through the view LUT for a readout to read. Nothing without one.
    pub fn view(&mut self) {
        if self.view_lut == 0 {
            return;
        }
        if let Some((t, _)) = self.viewed.take() {
            self.draw_canvas(&t, &[], true, true, true, false);
            let v = t.create_view(&Default::default());
            self.viewed = Some((t, v));
        }
    }

    pub fn view_lut(&self) -> u32 {
        self.view_lut
    }

    pub fn present_to(&mut self, target: &wgpu::Texture, marks: &[overlay::Mark], still: bool) {
        self.draw_canvas(target, marks, still, false, true, true);
    }

    /// A LUT the picture is shown through where it is presented to a window, and nowhere
    /// else (a viewing LUT; readouts and scope samples never see it): `id`, and whether
    /// it comes after the ACES output transform (else it takes the canvas as it is, in
    /// place of the view LUT). None: no such LUT.
    pub fn set_monitor_lut(&mut self, monitor: Option<(u32, bool)>) -> Result<()> {
        if let Some((id, _)) = monitor {
            self.lut_view(id)?;
        }
        self.monitor_lut = monitor;
        Ok(())
    }

    /// Draw the canvas over all of `target`, an `Rgba16Float` texture smaller than it (for
    /// scopes): sampled, not filtered, values past black and white kept.
    /// `shown`: an ACES canvas through its output transform, as the monitors show it. An
    /// HDR canvas is sampled as composited either way: its scopes measure the signal.
    pub fn sample_to(&mut self, target: &wgpu::Texture, shown: bool) {
        self.draw_canvas(target, &[], true, true, shown && self.view_lut == lut::ACES_REC709, false);
    }

    /// `view`: through the view LUT; `monitor`: and the monitors' own (`set_monitor_lut`).
    fn draw_canvas(&mut self, target: &wgpu::Texture, marks: &[overlay::Mark], still: bool, whole: bool, view: bool, monitor: bool) {
        let format = target.format();
        if !self.blit_pipelines.iter().any(|(f, _)| *f == format) {
            let p = pipeline(&self.gpu.device, &[&self.blit_layout], &self.blit_module, "blit", format);
            self.blit_pipelines.push((format, p));
        }
        let (tw, th) = (target.width(), target.height());
        let dst = if whole { [0.0, 0.0, tw as f32, th as f32] } else { Placement::Fit.rect(self.canvas_size, (tw, th)) };
        let viewed = if view { self.view_lut } else { 0 };
        // 1: through a LUT; 2: the ACES output transform; 3: that, then a LUT.
        let (mode, viewed) = match (self.monitor_lut.filter(|_| monitor), viewed) {
            (Some((id, true)), lut::ACES_REC709) => (3.0, id),
            (Some((id, _)), _) => (1.0, id),
            (None, lut::ACES_REC709) => (2.0, 0),
            (None, 0) => (0.0, 0),
            (None, id) => (1.0, id),
        };
        let (lo, hi) = lut::get(viewed).map_or((0.0, 1.0), |c| (c.lo, c.hi));
        let _ = self.lut_view(0);
        let u = BlitUniform { dst, size: [tw as f32, th as f32, self.canvas_size.0 as f32, self.canvas_size.1 as f32], view: [mode, lo, hi, 0.0] };
        self.gpu.queue.write_buffer(&self.blit_uniform, 0, bytemuck::bytes_of(&u));
        let bind = self.gpu.device.create_bind_group(&wgpu::BindGroupDescriptor {
            label: Some("blit"),
            layout: &self.blit_layout,
            entries: &[
                wgpu::BindGroupEntry { binding: 0, resource: self.blit_uniform.as_entire_binding() },
                wgpu::BindGroupEntry { binding: 1, resource: wgpu::BindingResource::TextureView(&self.canvas_view) },
                wgpu::BindGroupEntry { binding: 2, resource: wgpu::BindingResource::TextureView(&self.luts[&viewed]) },
            ],
        });
        let view = target.create_view(&Default::default());
        let mut enc = self.gpu.device.create_command_encoder(&wgpu::CommandEncoderDescriptor { label: Some("blit") });
        {
            let mut pass = enc.begin_render_pass(&wgpu::RenderPassDescriptor {
                label: Some("blit"),
                color_attachments: &[Some(wgpu::RenderPassColorAttachment {
                    view: &view,
                    depth_slice: None,
                    resolve_target: None,
                    ops: wgpu::Operations { load: wgpu::LoadOp::Clear(wgpu::Color::BLACK), store: wgpu::StoreOp::Store },
                })],
                depth_stencil_attachment: None,
                timestamp_writes: None,
                occlusion_query_set: None,
                multiview_mask: None,
            });
            let pipe = &self.blit_pipelines.iter().find(|(f, _)| *f == format).unwrap().1;
            pass.set_pipeline(pipe);
            pass.set_bind_group(0, &bind, &[]);
            pass.draw(0..6, 0..1);
            let tris = overlay::triangles(marks, self.canvas_size, dst, (tw, th), still);
            if !tris.is_empty() {
                if !self.overlay_pipelines.iter().any(|(f, _)| *f == format) {
                    let p = overlay_pipeline(&self.gpu.device, &self.overlay_module, format);
                    self.overlay_pipelines.push((format, p));
                }
                let bytes: &[u8] = bytemuck::cast_slice(&tris);
                if self.overlay_buffer.as_ref().is_none_or(|b| b.size() < bytes.len() as u64) {
                    self.overlay_buffer = Some(self.gpu.device.create_buffer(&wgpu::BufferDescriptor {
                        label: Some("overlay"),
                        size: (bytes.len() as u64).next_power_of_two().max(4096),
                        usage: wgpu::BufferUsages::VERTEX | wgpu::BufferUsages::COPY_DST,
                        mapped_at_creation: false,
                    }));
                }
                let buf = self.overlay_buffer.as_ref().unwrap();
                self.gpu.queue.write_buffer(buf, 0, bytes);
                pass.set_pipeline(&self.overlay_pipelines.iter().find(|(f, _)| *f == format).unwrap().1);
                pass.set_vertex_buffer(0, buf.slice(..bytes.len() as u64));
                pass.draw(0..tris.len() as u32, 0..1);
            }
        }
        self.gpu.queue.submit([enc.finish()]);
    }

    /// Read a rectangle of the canvas back as RGBA floats, row by row. Waits for the GPU.
    pub fn read_pixels(&self, x: u32, y: u32, w: u32, h: u32) -> Result<Vec<[f32; 4]>> {
        let (cw, ch) = self.canvas_size;
        ensure!(w > 0 && h > 0 && x + w <= cw && y + h <= ch, "rectangle {x},{y} {w}x{h} is outside the {cw}x{ch} canvas");
        self.read_texture(&self.canvas, x, y, w, h)
    }

    /// The average color (premultiplied R'G'B'A) of layer `layer`'s picture as its keys
    /// pull from it (after its correction and effects, before a despill), over the box
    /// `uv` (left, top, right, bottom as shares of the picture) at the last composite;
    /// None if it has no key (nothing kept to read).
    pub fn pick_colour(&self, layer: usize, uv: [f32; 4]) -> Result<Option<[f32; 4]>> {
        let Some(l) = self.layers.get(layer) else { return Ok(None) };
        let Some((size, t)) = l.key_from else { return Ok(None) };
        let Some(tex) = l.fx.texture(size, t) else { return Ok(None) };
        let (w, h) = (size.0 as f32, size.1 as f32);
        let x0 = (uv[0].min(uv[2]) * w).floor().clamp(0.0, w - 1.0) as u32;
        let y0 = (uv[1].min(uv[3]) * h).floor().clamp(0.0, h - 1.0) as u32;
        let x1 = ((uv[0].max(uv[2]) * w).ceil() as u32).clamp(x0 + 1, size.0);
        let y1 = ((uv[1].max(uv[3]) * h).ceil() as u32).clamp(y0 + 1, size.1);
        let px = self.read_texture(tex, x0, y0, x1 - x0, y1 - y0)?;
        let n = px.len().max(1) as f32;
        let mut sum = [0.0f32; 4];
        for p in &px {
            for c in 0..4 {
                sum[c] += p[c];
            }
        }
        Ok(Some(sum.map(|v| v / n)))
    }

    /// Layer `layer`'s whole picture as its keys pull from it, at the last composite:
    /// (width, height, premultiplied R'G'B'A); None if it has no key.
    pub fn key_picture(&self, layer: usize) -> Result<Option<(u32, u32, Vec<[f32; 4]>)>> {
        let Some(l) = self.layers.get(layer) else { return Ok(None) };
        let Some((size, t)) = l.key_from else { return Ok(None) };
        let Some(tex) = l.fx.texture(size, t) else { return Ok(None) };
        Ok(Some((size.0, size.1, self.read_texture(tex, 0, 0, size.0, size.1)?)))
    }

    /// A rectangle of `texture` (the working space's format) read back.
    fn read_texture(&self, texture: &wgpu::Texture, x: u32, y: u32, w: u32, h: u32) -> Result<Vec<[f32; 4]>> {
        let bpp = self.space.bytes_per_pixel();
        let row = (w * bpp).next_multiple_of(wgpu::COPY_BYTES_PER_ROW_ALIGNMENT);
        let d = &self.gpu.device;
        let buf = d.create_buffer(&wgpu::BufferDescriptor {
            label: Some("readback"),
            size: (row * h) as u64,
            usage: wgpu::BufferUsages::COPY_DST | wgpu::BufferUsages::MAP_READ,
            mapped_at_creation: false,
        });
        let mut enc = d.create_command_encoder(&wgpu::CommandEncoderDescriptor { label: Some("readback") });
        enc.copy_texture_to_buffer(
            wgpu::TexelCopyTextureInfo { texture, mip_level: 0, origin: wgpu::Origin3d { x, y, z: 0 }, aspect: wgpu::TextureAspect::All },
            wgpu::TexelCopyBufferInfo { buffer: &buf, layout: wgpu::TexelCopyBufferLayout { offset: 0, bytes_per_row: Some(row), rows_per_image: Some(h) } },
            wgpu::Extent3d { width: w, height: h, depth_or_array_layers: 1 },
        );
        self.gpu.queue.submit([enc.finish()]);
        let (tx, rx) = std::sync::mpsc::channel();
        buf.slice(..).map_async(wgpu::MapMode::Read, move |r| {
            let _ = tx.send(r);
        });
        // wgpu panics on polling a lost device.
        anyhow::ensure!(!self.gpu.lost(), "the GPU device was lost");
        d.poll(wgpu::PollType::Wait { submission_index: None, timeout: None })?;
        rx.recv()??;
        let data = buf.slice(..).get_mapped_range().map_err(|e| anyhow::anyhow!("mapping readback: {e:?}"))?;
        let mut out = Vec::with_capacity((w * h) as usize);
        for r in 0..h as usize {
            let line = &data[r * row as usize..][..(w * bpp) as usize];
            match self.space {
                WorkingSpace::Full => {
                    for px in line.as_chunks::<16>().0 {
                        let f = |i: usize| f32::from_le_bytes([px[i], px[i + 1], px[i + 2], px[i + 3]]);
                        out.push([f(0), f(4), f(8), f(12)]);
                    }
                }
                WorkingSpace::Half => {
                    for px in line.as_chunks::<8>().0 {
                        let f = |i: usize| f16_to_f32(u16::from_le_bytes([px[i], px[i + 1]]));
                        out.push([f(0), f(2), f(4), f(6)]);
                    }
                }
            }
        }
        Ok(out)
    }

    /// Wait for all submitted GPU work to finish.
    pub fn wait_idle(&self) -> Result<()> {
        // wgpu panics on polling a lost device.
        anyhow::ensure!(!self.gpu.lost(), "the GPU device was lost");
        self.gpu.device.poll(wgpu::PollType::Wait { submission_index: None, timeout: None })?;
        Ok(())
    }
}

/// A pass that only clears the canvas to black.
fn clear_pass(enc: &mut wgpu::CommandEncoder, view: &wgpu::TextureView, colour: wgpu::Color) {
    enc.begin_render_pass(&wgpu::RenderPassDescriptor {
        label: Some("clear"),
        color_attachments: &[Some(wgpu::RenderPassColorAttachment {
            view,
            depth_slice: None,
            resolve_target: None,
            ops: wgpu::Operations { load: wgpu::LoadOp::Clear(colour), store: wgpu::StoreOp::Store },
        })],
        depth_stencil_attachment: None,
        timestamp_writes: None,
        occlusion_query_set: None,
        multiview_mask: None,
    });
}

/// The texture a blend reads what is below from: the canvas's size and format.
/// The copy of the canvas (or of a track matte's picture) a blend reads; the track
/// mattes' pictures, made when first needed; and a bind group of the copy with each
/// (0: with a transparent texel, for no matte).
struct Below {
    copy: wgpu::Texture,
    copy_view: wgpu::TextureView,
    mattes: Vec<(wgpu::Texture, wgpu::TextureView)>,
    binds: Vec<wgpu::BindGroup>,
    size: (u32, u32),
    space: WorkingSpace,
    /// A layer of nothing, for a layer without drawn shapes.
    no_shapes: wgpu::TextureView,
    no_matte: wgpu::TextureView,
}

impl Below {
    fn new(d: &wgpu::Device, layout: &wgpu::BindGroupLayout, (w, h): (u32, u32), space: WorkingSpace) -> Below {
        let texture = |label, (width, height), usage| {
            d.create_texture(&wgpu::TextureDescriptor {
                label: Some(label),
                size: wgpu::Extent3d { width, height, depth_or_array_layers: 1 },
                mip_level_count: 1,
                sample_count: 1,
                dimension: wgpu::TextureDimension::D2,
                format: space.format(),
                usage,
                view_formats: &[],
            })
        };
        let copy = texture("below", (w, h), wgpu::TextureUsages::TEXTURE_BINDING | wgpu::TextureUsages::COPY_DST);
        let copy_view = copy.create_view(&Default::default());
        // Never written: zeros, transparent.
        let none = texture("no matte", (1, 1), wgpu::TextureUsages::TEXTURE_BINDING).create_view(&Default::default());
        let no_shapes = d
            .create_texture(&wgpu::TextureDescriptor {
                label: Some("no shapes"),
                size: wgpu::Extent3d { width: 1, height: 1, depth_or_array_layers: 1 },
                mip_level_count: 1,
                sample_count: 1,
                dimension: wgpu::TextureDimension::D2,
                format: shapes::FORMAT,
                usage: wgpu::TextureUsages::TEXTURE_BINDING,
                view_formats: &[],
            })
            .create_view(&wgpu::TextureViewDescriptor { dimension: Some(wgpu::TextureViewDimension::D2Array), ..Default::default() });
        let bind = Below::bind(d, layout, &copy_view, &none, &no_shapes);
        Below { copy, copy_view, mattes: Vec::new(), binds: vec![bind], size: (w, h), space, no_shapes, no_matte: none }
    }

    fn bind(d: &wgpu::Device, layout: &wgpu::BindGroupLayout, copy: &wgpu::TextureView, matte: &wgpu::TextureView, shapes: &wgpu::TextureView) -> wgpu::BindGroup {
        d.create_bind_group(&wgpu::BindGroupDescriptor {
            label: Some("below"),
            layout,
            entries: &[
                wgpu::BindGroupEntry { binding: 0, resource: wgpu::BindingResource::TextureView(copy) },
                wgpu::BindGroupEntry { binding: 1, resource: wgpu::BindingResource::TextureView(matte) },
                wgpu::BindGroupEntry { binding: 2, resource: wgpu::BindingResource::TextureView(shapes) },
            ],
        })
    }

    /// The copy with track matte `m`'s picture (0 none) and a layer's drawn shapes.
    fn bind_shapes(&self, d: &wgpu::Device, layout: &wgpu::BindGroupLayout, m: usize, shapes: &wgpu::TextureView) -> wgpu::BindGroup {
        let matte = if m == 0 { &self.no_matte } else { &self.mattes[m - 1].1 };
        Below::bind(d, layout, &self.copy_view, matte, shapes)
    }

    /// Track mattes 1 to `n` made, if they aren't.
    fn ensure(&mut self, d: &wgpu::Device, layout: &wgpu::BindGroupLayout, n: usize) {
        while self.mattes.len() < n {
            let (canvas, view) = make_canvas(d, self.size, self.space);
            self.binds.push(Below::bind(d, layout, &self.copy_view, &view, &self.no_shapes));
            self.mattes.push((canvas, view));
        }
    }
}

/// The display shader: its own code, then the ACES output transform's.
fn blit_source() -> String {
    format!("{}\n{}", include_str!("blit.wgsl"), color::aces::wgsl())
}

fn make_canvas(d: &wgpu::Device, (w, h): (u32, u32), space: WorkingSpace) -> (wgpu::Texture, wgpu::TextureView) {
    let t = d.create_texture(&wgpu::TextureDescriptor {
        label: Some("canvas"),
        size: wgpu::Extent3d { width: w, height: h, depth_or_array_layers: 1 },
        mip_level_count: 1,
        sample_count: 1,
        dimension: wgpu::TextureDimension::D2,
        format: space.format(),
        usage: wgpu::TextureUsages::RENDER_ATTACHMENT | wgpu::TextureUsages::TEXTURE_BINDING | wgpu::TextureUsages::COPY_SRC,
        view_formats: &[],
    });
    let v = t.create_view(&Default::default());
    (t, v)
}

/// A layer over what is below: color by its alpha, the canvas's alpha kept at 1.
const OVER: wgpu::BlendState = wgpu::BlendState {
    color: wgpu::BlendComponent { src_factor: wgpu::BlendFactor::SrcAlpha, dst_factor: wgpu::BlendFactor::OneMinusSrcAlpha, operation: wgpu::BlendOperation::Add },
    alpha: wgpu::BlendComponent { src_factor: wgpu::BlendFactor::One, dst_factor: wgpu::BlendFactor::OneMinusSrcAlpha, operation: wgpu::BlendOperation::Add },
};

fn blendable(d: &wgpu::Device, format: wgpu::TextureFormat) -> bool {
    format != wgpu::TextureFormat::Rgba32Float || d.features().contains(wgpu::Features::FLOAT32_BLENDABLE)
}

fn pipeline(
    d: &wgpu::Device,
    layouts: &[&wgpu::BindGroupLayout],
    module: &wgpu::ShaderModule,
    name: &str,
    format: wgpu::TextureFormat,
) -> wgpu::RenderPipeline {
    let layouts: Vec<Option<&wgpu::BindGroupLayout>> = layouts.iter().map(|&l| Some(l)).collect();
    let pl = d.create_pipeline_layout(&wgpu::PipelineLayoutDescriptor { label: Some(name), bind_group_layouts: &layouts, immediate_size: 0 });
    let vs = format!("{name}_vs");
    let fs = format!("{name}_fs");
    let half = [("half_space", if format == wgpu::TextureFormat::Rgba16Float { 1.0 } else { 0.0 })];
    // A float target (a scope's sample) keeps values past black and white.
    let clamped = [("clamped", if format == wgpu::TextureFormat::Rgba16Float { 0.0 } else { 1.0 })];
    let constants: &[(&str, f64)] = match name {
        "layer" | "layer_blend" | "layer_fx_blend" => &half,
        "blit" => &clamped,
        _ => &[],
    };
    d.create_render_pipeline(&wgpu::RenderPipelineDescriptor {
        label: Some(name),
        layout: Some(&pl),
        vertex: wgpu::VertexState { module, entry_point: Some(&vs), compilation_options: Default::default(), buffers: &[] },
        primitive: wgpu::PrimitiveState::default(),
        depth_stencil: None,
        multisample: wgpu::MultisampleState::default(),
        fragment: Some(wgpu::FragmentState {
            module,
            entry_point: Some(&fs),
            compilation_options: wgpu::PipelineCompilationOptions { constants, ..Default::default() },
            // Layers are blended over what is below: drawn as they are (alpha 1) they
            // replace it exactly; in a transition, their alpha mixes them in.
            // A GPU that can't blend full floats draws them as they are: transitions cut.
            targets: &[Some(wgpu::ColorTargetState { format, blend: (name == "layer" && blendable(d, format)).then_some(OVER), write_mask: wgpu::ColorWrites::ALL })],
        }),
        multiview_mask: None,
        cache: None,
    })
}

/// The overlay's pipeline for a window of `format`: colored triangles blended over.
fn overlay_pipeline(d: &wgpu::Device, module: &wgpu::ShaderModule, format: wgpu::TextureFormat) -> wgpu::RenderPipeline {
    let pl = d.create_pipeline_layout(&wgpu::PipelineLayoutDescriptor { label: Some("overlay"), bind_group_layouts: &[], immediate_size: 0 });
    let attributes = wgpu::vertex_attr_array![0 => Float32x2, 1 => Float32x4];
    d.create_render_pipeline(&wgpu::RenderPipelineDescriptor {
        label: Some("overlay"),
        layout: Some(&pl),
        vertex: wgpu::VertexState {
            module,
            entry_point: Some("overlay_vs"),
            compilation_options: Default::default(),
            buffers: &[Some(wgpu::VertexBufferLayout { array_stride: std::mem::size_of::<overlay::Vertex>() as u64, step_mode: wgpu::VertexStepMode::Vertex, attributes: &attributes })],
        },
        primitive: wgpu::PrimitiveState::default(),
        depth_stencil: None,
        multisample: wgpu::MultisampleState::default(),
        fragment: Some(wgpu::FragmentState {
            module,
            entry_point: Some("overlay_fs"),
            compilation_options: Default::default(),
            targets: &[Some(wgpu::ColorTargetState { format, blend: Some(wgpu::BlendState::ALPHA_BLENDING), write_mask: wgpu::ColorWrites::ALL })],
        }),
        multiview_mask: None,
        cache: None,
    })
}

/// IEEE half to single precision.
pub fn f16_to_f32(h: u16) -> f32 {
    let sign = ((h >> 15) as u32) << 31;
    let exp = ((h >> 10) & 0x1f) as u32;
    let man = (h & 0x3ff) as u32;
    let bits = match exp {
        0 if man == 0 => sign,
        0 => {
            // Subnormal: normalize.
            let shift = man.leading_zeros() - 21;
            sign | ((113 - shift) << 23) | ((man << shift) & 0x3ff) << 13
        }
        31 => sign | 0x7f80_0000 | (man << 13),
        _ => sign | ((exp + 112) << 23) | (man << 13),
    };
    f32::from_bits(bits)
}

/// Single precision to the nearest IEEE half (a LUT's entries: well within its range;
/// too small ones are 0).
fn half(v: f32) -> u16 {
    let b = v.to_bits();
    let sign = ((b >> 16) & 0x8000) as u16;
    let exp = ((b >> 23) & 0xff) as i32 - 127 + 15;
    if exp <= 0 {
        return sign;
    }
    if exp >= 31 {
        return sign | 0x7c00;
    }
    let man = b & 0x7f_ffff;
    // Round to nearest, ties to even, carrying into the exponent when it overflows.
    let mut h = ((exp as u32) << 10) | (man >> 13);
    let rest = man & 0x1fff;
    if rest > 0x1000 || (rest == 0x1000 && h & 1 == 1) {
        h += 1;
    }
    sign | h as u16
}

#[cfg(test)]
mod tests {
    use super::*;

    /// Every shader, as wgpu writes it for this Vulkan (SPIR-V 1.6 on Vulkan 1.3 and
    /// later; overrides at their defaults), is valid SPIR-V by `spirv-val` (spirv-tools,
    /// what the Khronos validation layers run): naga gives any array held in a local or
    /// private variable a buffer layout, which 1.6 forbids (VUID-StandaloneSpirv-None-10684),
    /// so the shaders keep such things in vectors or bit masks. Skipped,
    /// saying so, where spirv-val isn't installed.
    #[test]
    fn every_shader_is_valid_spirv() {
        let blit = blit_source();
        let shaders = [
            ("blit", blit.as_str()),
            ("effects", include_str!("effects.wgsl")),
            ("layer", include_str!("layer.wgsl")),
            ("overlay", include_str!("overlay.wgsl")),
            ("paint", include_str!("paint.wgsl")),
            ("readout", include_str!("readout.wgsl")),
            ("shapes", include_str!("shapes.wgsl")),
        ];
        let listed = std::fs::read_dir(concat!(env!("CARGO_MANIFEST_DIR"), "/src")).unwrap().filter(|f| f.as_ref().unwrap().path().extension().is_some_and(|x| x == "wgsl")).count();
        assert_eq!(listed, shaders.len(), "a shader in src/ not in this list");
        if std::process::Command::new("spirv-val").arg("--version").output().is_err() {
            eprintln!("spirv-val not installed (spirv-tools): shaders not checked");
            return;
        }
        let dir = std::env::temp_dir().join(format!("editbrain-spirv-{}", std::process::id()));
        std::fs::create_dir_all(&dir).unwrap();
        let mut bad = Vec::new();
        for (name, src) in shaders {
            let module = naga::front::wgsl::parse_str(src).unwrap_or_else(|e| panic!("{name}: {e}"));
            let info = naga::valid::Validator::new(naga::valid::ValidationFlags::all(), naga::valid::Capabilities::all()).validate(&module).unwrap_or_else(|e| panic!("{name}: {e:?}"));
            let (module, info) = naga::back::pipeline_constants::process_overrides(&module, &info, None, &Default::default()).unwrap();
            let opts = naga::back::spv::Options { lang_version: (1, 6), ..Default::default() };
            let words = naga::back::spv::write_vec(&module, &info, &opts, None).unwrap();
            let path = dir.join(format!("{name}.spv"));
            std::fs::write(&path, words.iter().flat_map(|w| w.to_le_bytes()).collect::<Vec<u8>>()).unwrap();
            let out = std::process::Command::new("spirv-val").args(["--target-env", "vulkan1.3", "--relax-block-layout"]).arg(&path).output().unwrap();
            if !out.status.success() {
                bad.push(format!("{name}: {}", String::from_utf8_lossy(&out.stderr).lines().next().unwrap_or("")));
            }
        }
        let _ = std::fs::remove_dir_all(&dir);
        assert!(bad.is_empty(), "invalid SPIR-V:\n{}", bad.join("\n"));
    }

    #[test]
    fn half_floats_decode() {
        assert_eq!(f16_to_f32(0x3c00), 1.0);
        assert_eq!(f16_to_f32(0xc000), -2.0);
        assert_eq!(f16_to_f32(0x3555), 0.333_251_95);
        assert_eq!(f16_to_f32(0x0001), 2f32.powi(-24));
        assert_eq!(f16_to_f32(0x7bff), 65504.0);
    }

    /// Two flat gray layers (8-bit luma codes) on a full-float canvas.
    fn two_greys(size: (u32, u32), below: u8, above: u8) -> Compositor {
        use media::frame::{ColorInfo, PixelFormat};
        let (_turn, gpu) = crate::gpu::test_gpu();
        let gpu = Arc::new(gpu);
        let desc = FrameDescriptor { width: size.0, height: size.1, format: PixelFormat::Yuv422p8, color: ColorInfo::REC709 };
        let mut comp = Compositor::new(gpu, size, WorkingSpace::Full).unwrap();
        let spec = LayerSpec::plain(desc, Placement::Fit);
        comp.set_layers(&[spec, spec]).unwrap();
        let px = (size.0 * size.1) as usize;
        for (i, y) in [below, above].into_iter().enumerate() {
            let mut data = vec![y; px];
            data.extend(std::iter::repeat_n(128u8, px));
            comp.upload(i, (i as i64 + 1, 0), &desc, &data).unwrap();
        }
        comp
    }

    /// Two flat colors (8-bit Y'CbCr codes), each its own layer, on a full-float canvas:
    /// what each looks like alone, read back, and the compositor holding both.
    fn two_colours(size: (u32, u32), below: [u8; 3], above: [u8; 3]) -> (Compositor, [f32; 3], [f32; 3]) {
        use media::frame::{ColorInfo, PixelFormat};
        let (_turn, gpu) = crate::gpu::test_gpu();
        let gpu = Arc::new(gpu);
        let desc = FrameDescriptor { width: size.0, height: size.1, format: PixelFormat::Yuv422p8, color: ColorInfo::REC709 };
        let mut comp = Compositor::new(gpu, size, WorkingSpace::Full).unwrap();
        let spec = LayerSpec::plain(desc, Placement::Fit);
        let px = (size.0 * size.1) as usize;
        let frame = |c: [u8; 3]| {
            let mut d = vec![c[0]; px];
            d.extend(std::iter::repeat_n(c[1], px / 2));
            d.extend(std::iter::repeat_n(c[2], px / 2));
            d
        };
        let alone = |comp: &mut Compositor, c: [u8; 3]| {
            comp.set_layers(&[spec]).unwrap();
            comp.upload(0, (9, c[0] as i64), &desc, &frame(c)).unwrap();
            comp.composite();
            let p = comp.read_pixels(0, 0, 1, 1).unwrap()[0];
            [p[0], p[1], p[2]]
        };
        let (b, a) = (alone(&mut comp, below), alone(&mut comp, above));
        comp.set_layers(&[spec, spec]).unwrap();
        for (i, c) in [below, above].into_iter().enumerate() {
            comp.upload(i, (i as i64 + 1, 0), &desc, &frame(c)).unwrap();
        }
        (comp, b, a)
    }

    /// Every blend mode, at full and part opacity, on gamma-encoded values and in linear
    /// light, draws as media::composite does on the CPU.
    #[test]
    fn blend_modes_draw_as_the_cpu_reference_says() {
        use media::composite::{BlendMode, Compositing};
        let size = (32, 8);
        // A warm mid color under a cool brighter one: every mode does something.
        let (mut comp, b, s) = two_colours(size, [110, 100, 170], [160, 170, 100]);
        for mode in BlendMode::ALL {
            for opacity in [1.0, 0.6] {
                for linear in [Light::Encoded, Light::Display, Light::Aces] {
                    let c = Compositing { opacity, blend: mode, ..Compositing::default() };
                    comp.set_compositing(1, c, linear).unwrap();
                    comp.composite();
                    let px = comp.read_pixels(0, 0, size.0, size.1).unwrap();
                    for (x, y) in [(0, 0), (5, 3), (17, 6), (31, 7)] {
                        let want = c.over(b, s, 1.0, x, y, linear);
                        let got = px[(y * size.0 + x) as usize];
                        for k in 0..3 {
                            // In linear light, compared as light: the 1/2.4 power back makes
                            // float rounding of a value near 0 large.
                            let (g, w) = if linear == Light::Display { (media::composite::to_linear(got[k]), media::composite::to_linear(want[k])) } else { (got[k], want[k]) };
                            assert!((g - w).abs() < 2e-4, "{} at {opacity} ({linear:?}) at ({x}, {y}): {got:?}, want {want:?}", mode.name());
                        }
                        assert_eq!(got[3], 1.0, "the canvas stays opaque");
                    }
                }
            }
        }
        // Normal at full opacity is drawn as before blend modes: the layer exactly.
        comp.set_compositing(1, Compositing::default(), Light::Encoded).unwrap();
        comp.composite();
        let p = comp.read_pixels(3, 3, 1, 1).unwrap()[0];
        assert_eq!([p[0], p[1], p[2]], s);
    }

    /// A framed layer (turned, rounded, a border, a soft shadow) draws as
    /// media::composite::Frame does on the CPU, every pixel; Screen applies to its picture
    /// alone, the shadow and border landing as Normal.
    #[test]
    fn frames_draw_as_the_cpu_reference_says() {
        use media::composite::{BlendMode, BorderPlace, Compositing, Frame, Transform};
        let size = (96u32, 64u32);
        let (mut comp, b, s) = two_colours(size, [110, 100, 170], [160, 170, 100]);
        let t = Transform { scale: [0.5, 0.4], rotation: 20.0, position: [-6.0, 3.0], crop: [0.1, 0.0, 0.0, 0.1], ..Transform::default() };
        let rect = [0.0, 0.0, size.0 as f32, size.1 as f32];
        let frames = [
            Frame { radius: 6.0, ..Frame::default() },
            Frame { radius: 6.0, border: true, border_width: 3.0, border_colour: [1.0, 0.9, 0.2], border_opacity: 0.8, ..Frame::default() },
            Frame { border: true, border_place: BorderPlace::Centre, shadow: true, shadow_distance: 5.0, shadow_softness: 6.0, ..Frame::default() },
            Frame { radius: 10.0, border: true, border_place: BorderPlace::Inside, shadow: true, shadow_colour: [0.1, 0.0, 0.3], shadow_angle: 135.0, ..Frame::default() },
        ];
        comp.set_transform(1, t).unwrap();
        for (k, f) in frames.into_iter().enumerate() {
            for (c, linear) in [(Compositing::default(), Light::Encoded), (Compositing { opacity: 0.7, blend: BlendMode::Screen, ..Compositing::default() }, Light::Encoded), (Compositing::default(), Light::Display), (Compositing::default(), Light::Aces)] {
                comp.set_frame(1, f).unwrap();
                comp.set_compositing(1, c, linear).unwrap();
                comp.composite();
                let px = comp.read_pixels(0, 0, size.0, size.1).unwrap();
                let shape = t.shape(rect);
                for y in 0..size.1 {
                    for x in 0..size.0 {
                        let cov = f.cover(&shape, [x as f32 + 0.5, y as f32 + 0.5]);
                        let want = f.over(&c, b, s, cov, 1.0, x, y, linear);
                        let got = px[(y * size.0 + x) as usize];
                        for i in 0..3 {
                            let (g, w) = if linear == Light::Display { (media::composite::to_linear(got[i]), media::composite::to_linear(want[i])) } else { (got[i], want[i]) };
                            assert!((g - w).abs() < 5e-4, "frame {k} {c:?} {linear:?} at ({x}, {y}): {got:?}, want {want:?} ({cov:?})");
                        }
                    }
                }
            }
        }
        // A plain frame draws as before frames.
        comp.set_frame(1, Frame::default()).unwrap();
        comp.set_transform(1, Transform::default()).unwrap();
        comp.set_compositing(1, Compositing::default(), Light::Encoded).unwrap();
        comp.composite();
        let p = comp.read_pixels(3, 3, 1, 1).unwrap()[0];
        assert_eq!([p[0], p[1], p[2]], s);
    }

    /// A test picture with edges and gradients, as 8-bit R'G'B'A (opaque) and as the
    /// CPU reference's image.
    fn busy(w: u32, h: u32) -> (Vec<u8>, media::effects::Image) {
        let mut bytes = Vec::new();
        let mut px = Vec::new();
        for y in 0..h {
            for x in 0..w {
                let disc = ((x as f32 - 30.0).powi(2) + (y as f32 - 30.0).powi(2)) < 300.0;
                let r = (x * 255 / w) as u8;
                let g = if disc { 240 } else { ((y * 7) % 256) as u8 };
                let b = if (x / 8 + y / 8) % 2 == 0 { 30 } else { 200 };
                bytes.extend([r, g, b, 255]);
                px.push([r as f32 / 255.0, g as f32 / 255.0, b as f32 / 255.0, 1.0]);
            }
        }
        (bytes, media::effects::Image { w: w as usize, h: h as usize, px })
    }

    /// A picture with an alpha element's plane lands by its alpha: exactly at 1:1, and
    /// scaled up its alpha is bilinear with no color from under clear texels at its edges
    /// (each texel weighted by its own alpha); a premultiplied copy lands the same.
    #[test]
    fn an_alpha_element_lands_exactly_and_scales_without_fringes() {
        let (pw, ph) = (64u32, 48u32);
        let (_turn, gpu) = crate::gpu::test_gpu();
        let gpu = Arc::new(gpu);
        let pic = FrameDescriptor { width: pw, height: ph, format: PixelFormat::Gbrap10, color: media::frame::ColorInfo::REC709 };
        // A soft-edged disc, every level of a 16-bit alpha across its rim.
        let alpha = |x: u32, y: u32| -> u16 {
            let d = ((x as f32 - 30.5).powi(2) + (y as f32 - 22.5).powi(2)).sqrt();
            ((1.0 - (d - 14.0) / 5.0).clamp(0.0, 1.0) * 65535.0).round() as u16
        };
        // Its color (G, B, R codes of 1023), and bright green wherever it is clear.
        let colour = [600u16, 200, 900];
        let frame = |premultiplied: bool| -> Vec<u8> {
            let mut planes = vec![Vec::new(); 4];
            for y in 0..ph {
                for x in 0..pw {
                    let a = alpha(x, y);
                    let c = if a == 0 { [1023, 0, 0] } else { colour };
                    for k in 0..3 {
                        let v = if premultiplied { (c[k] as f64 * a as f64 / 65535.0).round() as u16 } else { c[k] };
                        planes[k].extend(v.to_le_bytes());
                    }
                    planes[3].extend(a.to_le_bytes());
                }
            }
            planes.concat()
        };
        let rgb = [colour[2] as f32 / 1023.0, colour[0] as f32 / 1023.0, colour[1] as f32 / 1023.0];
        for (cw, ch) in [(pw, ph), (pw * 2, ph * 2)] {
            for premultiplied in [false, true] {
                let canvas = FrameDescriptor { width: cw, height: ch, format: PixelFormat::Rgba8, color: media::frame::ColorInfo::REC709 };
                let mut comp = Compositor::new(gpu.clone(), (cw, ch), WorkingSpace::Full).unwrap();
                let (bytes, img) = busy(cw, ch);
                comp.set_layers(&[LayerSpec::plain(canvas, Placement::Fit), LayerSpec { premultiplied, ..LayerSpec::plain(pic, Placement::Fit) }]).unwrap();
                comp.upload(0, (1, 1), &canvas, &bytes).unwrap();
                comp.upload(1, (2, 1), &pic, &frame(premultiplied)).unwrap();
                comp.composite();
                let got = comp.read_pixels(0, 0, cw, ch).unwrap();
                let k = pw as f32 / cw as f32;
                let at = |x: i32, y: i32| alpha(x.clamp(0, pw as i32 - 1) as u32, y.clamp(0, ph as i32 - 1) as u32) as f32 / 65535.0;
                let (mut worst, mut rim) = (0f32, 0);
                for y in 0..ch as usize {
                    for x in 0..cw as usize {
                        // The canvas pixel's center in the picture's texels, bilinear.
                        let q = ((x as f32 + 0.5) * k - 0.5, (y as f32 + 0.5) * k - 0.5);
                        let (fx, fy) = (q.0 - q.0.floor(), q.1 - q.1.floor());
                        let (ix, iy) = (q.0.floor() as i32, q.1.floor() as i32);
                        let a = (1.0 - fx) * (1.0 - fy) * at(ix, iy) + fx * (1.0 - fy) * at(ix + 1, iy) + (1.0 - fx) * fy * at(ix, iy + 1) + fx * fy * at(ix + 1, iy + 1);
                        rim += (a > 0.0 && a < 1.0) as usize;
                        let n = y * cw as usize + x;
                        // Premultiplied codes are rounded: their color is near, by a code over its alpha.
                        let slack = if premultiplied && a > 0.0 { 1.5 / 1023.0 / a.max(1.0 / 1023.0) * a } else { 0.0 };
                        for c in 0..3 {
                            let b = img.px[n][c];
                            let want = b + (rgb[c] - b) * a;
                            worst = worst.max(((got[n][c] - want).abs() - slack).max(0.0));
                        }
                    }
                }
                assert!(rim > 100, "a soft rim to look at");
                assert!(worst < 2e-4, "{cw}x{ch} premultiplied {premultiplied}: worst {worst}");
            }
        }
    }

    /// Each effect, narrow and wide, and two in a row, draws as media::effects does on
    /// the CPU: exactly where the GPU blurs at full size, near it where a wide blur is
    /// done on a halved copy.
    #[test]
    fn effects_draw_as_the_cpu_reference_says() {
        use media::effects::{Effect, EffectKind, Effects};
        let (w, h) = (128u32, 96u32);
        let (_turn, gpu) = crate::gpu::test_gpu();
        let gpu = Arc::new(gpu);
        let desc = FrameDescriptor { width: w, height: h, format: PixelFormat::Rgba8, color: media::frame::ColorInfo::REC709 };
        let mut comp = Compositor::new(gpu, (w, h), WorkingSpace::Full).unwrap();
        comp.set_layers(&[LayerSpec::plain(desc, Placement::Fit)]).unwrap();
        let (bytes, img) = busy(w, h);
        comp.upload(0, (1, 1), &desc, &bytes).unwrap();
        let e = |kind, p: [f32; 4]| Effect { p, ..Effect::new(kind) };
        let cases: Vec<(&str, Vec<Effect>, f32, f32)> = vec![
            ("blur 3", vec![e(EffectKind::Blur, [3.0, 0.0, 0.0, 0.0])], 1e-4, 1e-4),
            ("blur 6 across", vec![e(EffectKind::Blur, [6.0, 1.0, 0.0, 0.0])], 1e-4, 1e-4),
            ("blur 30 (halved twice)", vec![e(EffectKind::Blur, [30.0, 0.0, 0.0, 0.0])], 0.04, 0.006),
            ("blur 20 down (halved down)", vec![e(EffectKind::Blur, [20.0, 2.0, 0.0, 0.0])], 0.05, 0.008),
            ("sharpen", vec![e(EffectKind::Sharpen, [1.5, 1.5, 0.0, 0.0])], 1e-4, 1e-4),
            ("vignette", vec![e(EffectKind::Vignette, [-0.8, 0.2, 0.6, 1.0])], 1e-4, 1e-4),
            ("lighter vignette", vec![e(EffectKind::Vignette, [0.6, 0.3, 0.5, 0.0])], 1e-4, 1e-4),
            ("mosaic 12", vec![e(EffectKind::Mosaic, [12.0, 0.0, 0.0, 0.0])], 1e-3, 1e-4),
            ("vignette then blur", vec![e(EffectKind::Vignette, [-0.8, 0.2, 0.6, 1.0]), e(EffectKind::Blur, [2.0, 0.0, 0.0, 0.0])], 1e-4, 1e-4),
        ];
        for (name, list, worst_ok, mean_ok) in cases {
            let fx = Effects::from_slice(&list);
            comp.set_effects(0, fx, MatteStack::default()).unwrap();
            comp.composite();
            let got = comp.read_pixels(0, 0, w, h).unwrap();
            let want = media::effects::apply(&fx, &img, 1.0);
            let (mut worst, mut total) = (0f32, 0f32);
            for (g, wnt) in got.iter().zip(&want.px) {
                for c in 0..3 {
                    let d = (g[c] - wnt[c]).abs();
                    worst = worst.max(d);
                    total += d;
                }
            }
            let mean = total / (w * h * 3) as f32;
            assert!(worst <= worst_ok && mean <= mean_ok, "{name}: worst {worst}, mean {mean}");
        }
        // Off, nothing is done.
        comp.set_effects(0, Effects::from_slice(&[Effect { on: false, ..Effect::new(EffectKind::Blur) }]), MatteStack::default()).unwrap();
        comp.composite();
        let got = comp.read_pixels(0, 0, w, h).unwrap();
        assert!(got.iter().zip(&img.px).all(|(g, i)| (0..3).all(|c| (g[c] - i[c]).abs() < 1e-6)));
    }

    /// A mask keeps what media::effects::Mask::cover says, with or without effects.
    #[test]
    fn masks_draw_as_the_cpu_reference_says() {
        use media::effects::{Effect, EffectKind, Mask, MaskShape};
        let (w, h) = (128u32, 96u32);
        let (_turn, gpu) = crate::gpu::test_gpu();
        let gpu = Arc::new(gpu);
        let desc = FrameDescriptor { width: w, height: h, format: PixelFormat::Rgba8, color: media::frame::ColorInfo::REC709 };
        let mut comp = Compositor::new(gpu, (w, h), WorkingSpace::Full).unwrap();
        comp.set_layers(&[LayerSpec::plain(desc, Placement::Fit)]).unwrap();
        let (bytes, img) = busy(w, h);
        comp.upload(0, (1, 1), &desc, &bytes).unwrap();
        let masks = [
            Mask { shape: MaskShape::Rectangle, centre: [0.4, 0.5], size: [0.5, 0.6], feather: 10.0, invert: false },
            Mask { shape: MaskShape::Ellipse, centre: [0.5, 0.5], size: [0.8, 0.7], feather: 1.0, invert: true },
        ];
        for m in masks {
            for fx in [Effects::default(), Effects::from_slice(&[Effect { p: [-0.5, 0.3, 0.5, 0.0], ..Effect::new(EffectKind::Vignette) }])] {
                comp.set_effects(0, fx, MatteStack::from_mask(&m)).unwrap();
                comp.composite();
                let got = comp.read_pixels(0, 0, w, h).unwrap();
                let src = media::effects::apply(&fx, &img, 1.0);
                for y in 0..h as usize {
                    for x in 0..w as usize {
                        let k = m.cover([x as f32 + 0.5, y as f32 + 0.5], [w as f32, h as f32]);
                        let g = got[y * w as usize + x];
                        let s = src.px[y * w as usize + x];
                        for c in 0..3 {
                            assert!((g[c] - s[c] * k).abs() < 1e-4, "{m:?} at ({x}, {y}): {g:?}, want {:?} x {k}", s);
                        }
                    }
                }
            }
        }
    }

    /// A matte stack keeps what media::matte::MatteStack::cover says: shapes combined
    /// every way, inverted, feathered, at part opacity; a track source read in its place in
    /// the stack; and on a monitor, shown as its matte (black and white over the canvas)
    /// and as its matte over the picture (what isn't kept tinted red).
    #[test]
    fn matte_stacks_draw_as_the_cpu_reference_says() {
        use media::effects::MatteMode;
        use media::matte::{Combine, MatteSource, SourceKind};
        let (w, h) = (128u32, 96u32);
        let (_turn, gpu) = crate::gpu::test_gpu();
        let gpu = Arc::new(gpu);
        let desc = FrameDescriptor { width: w, height: h, format: PixelFormat::Rgba8, color: media::frame::ColorInfo::REC709 };
        let mut comp = Compositor::new(gpu, (w, h), WorkingSpace::Full).unwrap();
        let (bytes, img) = busy(w, h);
        let size = [w as f32, h as f32];
        let rect = MatteSource { id: 1, kind: SourceKind::Rectangle, centre: [0.45, 0.5], size: [0.6, 0.7], ..MatteSource::default() }.with_feather(6.0);
        let disc = MatteSource { id: 2, kind: SourceKind::Ellipse, centre: [0.55, 0.45], size: [0.3, 0.4], ..MatteSource::default() }.with_feather(9.0);
        let corner = MatteSource { id: 3, kind: SourceKind::Rectangle, centre: [0.1, 0.1], size: [0.15, 0.2], ..MatteSource::default() }.with_feather(1.0);
        let stacks = [
            MatteStack::from_slice(&[rect, MatteSource { combine: Combine::Subtract, ..disc }]),
            MatteStack::from_slice(&[rect, MatteSource { combine: Combine::Union, opacity: 0.6, ..corner }, MatteSource { combine: Combine::Intersect, invert: true, ..disc }]),
            MatteStack::from_slice(&[MatteSource { invert: true, ..disc }, MatteSource { combine: Combine::Replace, opacity: 0.3, ..corner }]),
            MatteStack::from_slice(&[rect, disc, corner, MatteSource { id: 4, combine: Combine::Union, ..disc }, MatteSource { id: 5, combine: Combine::Subtract, opacity: 0.25, ..corner },
                                     MatteSource { id: 6, combine: Combine::Intersect, ..rect }, MatteSource { id: 7, invert: true, opacity: 0.5, ..corner }, MatteSource { id: 8, combine: Combine::Union, opacity: 0.1, ..rect }]),
        ];
        comp.set_layers(&[LayerSpec::plain(desc, Placement::Fit)]).unwrap();
        comp.upload(0, (1, 1), &desc, &bytes).unwrap();
        for st in stacks {
            comp.set_effects(0, Effects::default(), st).unwrap();
            comp.composite();
            let got = comp.read_pixels(0, 0, w, h).unwrap();
            for y in 0..h as usize {
                for x in 0..w as usize {
                    let k = st.cover([x as f32 + 0.5, y as f32 + 0.5], size, 1.0);
                    let (g, s) = (got[y * w as usize + x], img.px[y * w as usize + x]);
                    for c in 0..3 {
                        assert!((g[c] - s[c] * k).abs() < 1e-4, "{} sources at ({x}, {y}): {g:?}, want {:?} x {k}", st.len(), s);
                    }
                }
            }
        }
        // A track source, read where the stack has it: its matte gray rising across.
        let mut matte = Vec::new();
        let mut matte_px = Vec::new();
        for _y in 0..h {
            for x in 0..w {
                let g = (x * 255 / (w - 1)) as u8;
                matte.extend([g, g, g, 255]);
                matte_px.push([g as f32 / 255.0, g as f32 / 255.0, g as f32 / 255.0, 1.0]);
            }
        }
        let fill_colour = [200u8, 40, 90, 255];
        let fill: Vec<u8> = std::iter::repeat_n(fill_colour, (w * h) as usize).flatten().collect();
        let fc = fill_colour.map(|v| v as f32 / 255.0);
        let track = MatteSource { id: 9, kind: SourceKind::Track { track: 7, mode: MatteMode::Luma }, ..MatteSource::default() }.with_feather(0.0);
        let st = MatteStack::from_slice(&[rect, MatteSource { combine: Combine::Union, ..track }, MatteSource { combine: Combine::Subtract, ..disc }]);
        let layers = [
            LayerSpec::plain(desc, Placement::Fit),
            LayerSpec { group: 1, ..LayerSpec::plain(desc, Placement::Fit) },
            LayerSpec { matte: Some((1, MatteMode::Luma)), mask: st, ..LayerSpec::plain(desc, Placement::Fit) },
        ];
        comp.set_layers(&layers).unwrap();
        comp.upload(0, (1, 1), &desc, &bytes).unwrap();
        comp.upload(1, (2, 1), &desc, &matte).unwrap();
        comp.upload(2, (3, 1), &desc, &fill).unwrap();
        comp.composite();
        let got = comp.read_pixels(0, 0, w, h).unwrap();
        for y in 0..h as usize {
            for x in 0..w as usize {
                let n = y * w as usize + x;
                let k = st.cover([x as f32 + 0.5, y as f32 + 0.5], size, MatteMode::Luma.of(matte_px[n]));
                for c in 0..3 {
                    let want = img.px[n][c] + (fc[c] - img.px[n][c]) * k;
                    assert!((got[n][c] - want).abs() < 1e-4, "the track source at ({x}, {y}): {:?}, want {want} in {c} (keeps {k})", got[n]);
                }
            }
        }
        // On a monitor: its matte, then its matte over its picture.
        let st = stacks_one();
        for show in [layer::SHOW_MATTE, layer::SHOW_OVERLAY] {
            comp.set_layers(&[LayerSpec { show, mask: st, ..LayerSpec::plain(desc, Placement::Fit) }]).unwrap();
            comp.upload(0, (1, 1), &desc, &bytes).unwrap();
            comp.composite();
            let got = comp.read_pixels(0, 0, w, h).unwrap();
            for y in 0..h as usize {
                for x in 0..w as usize {
                    let k = st.cover([x as f32 + 0.5, y as f32 + 0.5], size, 1.0);
                    let (g, s) = (got[y * w as usize + x], img.px[y * w as usize + x]);
                    for c in 0..3 {
                        let want = if show == layer::SHOW_MATTE { k } else { s[c] + ([1.0, 0.0, 0.0][c] - s[c]) * 0.5 * (1.0 - k) };
                        assert!((g[c] - want).abs() < 1e-4, "show {show} at ({x}, {y}): {g:?}, want {want} in {c} (keeps {k})");
                    }
                }
            }
        }
    }

    /// Drawn shapes (splines and polygons) land as the CPU reference reckons them, among
    /// rectangles (turned, rounded) and ellipses, inner and outer feathers apart: within
    /// the shape texture's half-float precision.
    #[test]
    fn drawn_shapes_draw_as_the_cpu_reference_says() {
        use media::matte::{Combine, MatteSource, Shape, ShapePoint, SourceKind, shapes};
        let (w, h) = (160u32, 120u32);
        let (_turn, gpu) = crate::gpu::test_gpu();
        let gpu = Arc::new(gpu);
        let desc = FrameDescriptor { width: w, height: h, format: PixelFormat::Rgba8, color: media::frame::ColorInfo::REC709 };
        let mut comp = Compositor::new(gpu, (w, h), WorkingSpace::Full).unwrap();
        let (bytes, img) = busy(w, h);
        let size = [w as f32, h as f32];
        let pt = |x: f32, y: f32, hx: f32, hy: f32, f: f32| ShapePoint { at: [x, y], h_in: [-hx, -hy], h_out: [hx, hy], feather: f, smooth: true };
        // A blob of five points, one with a wide feather of its own; a star of ten; a
        // spline that crosses itself (a figure of eight: non-zero winding fills both loops).
        let blob = shapes::put(Shape { points: vec![pt(0.3, 0.0, 0.0, 0.15, 0.0), pt(0.05, 0.3, -0.12, 0.0, 12.0), pt(-0.3, 0.1, 0.0, -0.1, 0.0), pt(-0.2, -0.25, 0.1, -0.05, 0.0), pt(0.1, -0.3, 0.12, 0.05, 0.0)] });
        let star = shapes::put(Shape {
            points: (0..10)
                .map(|i| {
                    let a = i as f32 * std::f32::consts::PI / 5.0;
                    let r = if i % 2 == 0 { 0.3 } else { 0.12 };
                    pt(r * a.cos(), r * a.sin(), 0.0, 0.0, 0.0)
                })
                .collect(),
        });
        let eight = shapes::put(Shape { points: vec![pt(-0.3, -0.2, 0.0, 0.0, 0.0), pt(0.3, 0.2, 0.0, 0.0, 0.0), pt(0.3, -0.2, 0.0, 0.0, 0.0), pt(-0.3, 0.2, 0.0, 0.0, 0.0)] });
        let spline = MatteSource { id: 1, kind: SourceKind::Spline, centre: [0.45, 0.5], size: [1.0, 1.0], shape: blob, inner: 3.0, outer: 9.0, ..MatteSource::default() };
        let polygon = MatteSource { id: 2, kind: SourceKind::Polygon, centre: [0.6, 0.45], size: [0.8, 1.1], rotation: 20.0, shape: star, ..MatteSource::default() }.with_feather(4.0);
        let crossed = MatteSource { id: 3, kind: SourceKind::Polygon, centre: [0.5, 0.5], size: [1.0, 1.0], shape: eight, ..MatteSource::default() }.with_feather(0.0);
        let turned = MatteSource { id: 4, kind: SourceKind::Rectangle, centre: [0.4, 0.55], size: [0.5, 0.3], rotation: -25.0, roundness: 8.0, inner: 0.0, outer: 6.0, ..MatteSource::default() };
        let disc = MatteSource { id: 5, kind: SourceKind::Ellipse, centre: [0.6, 0.4], size: [0.3, 0.5], rotation: 40.0, inner: 5.0, outer: 1.0, ..MatteSource::default() };
        let stacks = [
            MatteStack::from_slice(&[spline]),
            MatteStack::from_slice(&[polygon]),
            MatteStack::from_slice(&[crossed]),
            MatteStack::from_slice(&[turned, MatteSource { combine: Combine::Subtract, ..disc }]),
            MatteStack::from_slice(&[spline, MatteSource { combine: Combine::Subtract, opacity: 0.7, ..polygon }, MatteSource { combine: Combine::Union, ..turned }]),
            MatteStack::from_slice(&[MatteSource { invert: true, ..crossed }, MatteSource { combine: Combine::Union, opacity: 0.5, ..spline }, disc, MatteSource { combine: Combine::Replace, opacity: 0.2, ..polygon }]),
        ];
        comp.set_layers(&[LayerSpec::plain(desc, Placement::Fit)]).unwrap();
        comp.upload(0, (1, 1), &desc, &bytes).unwrap();
        for (n, st) in stacks.iter().enumerate() {
            comp.set_effects(0, Effects::default(), *st).unwrap();
            comp.composite();
            let got = comp.read_pixels(0, 0, w, h).unwrap();
            let r = st.prepared(size);
            let mut worst = 0.0f32;
            for y in 0..h as usize {
                for x in 0..w as usize {
                    let k = r.cover([x as f32 + 0.5, y as f32 + 0.5], 1.0);
                    let (g, s) = (got[y * w as usize + x], img.px[y * w as usize + x]);
                    for c in 0..3 {
                        worst = worst.max((g[c] - s[c] * k).abs());
                    }
                }
            }
            assert!(worst < 2e-3, "stack {n}: worst {worst}");
        }
        // The figure of eight keeps both its loops and not the gap between them.
        let r = stacks[2].prepared(size);
        assert_eq!(r.cover([0.5 * w as f32 - 30.0, 0.5 * h as f32], 1.0), 1.0);
        assert_eq!(r.cover([0.5 * w as f32 + 30.0, 0.5 * h as f32], 1.0), 1.0);
        assert_eq!(r.cover([0.5 * w as f32, 0.5 * h as f32 - 20.0], 1.0), 0.0);
    }

    /// Matte pictures (automatic masks, rendered mattes): drawn over the placed picture as
    /// media::matte::images reads them, at another size than the picture's, refined, with
    /// shapes in the same stack; one with no picture made takes no part.
    #[test]
    fn matte_pictures_draw_as_the_cpu_reference_says() {
        use media::matte::images::{Frame, Grey, Recipe};
        use media::matte::{Combine, MatteSource, SourceKind, images};
        let (w, h) = (160u32, 120u32);
        let (_turn, gpu) = crate::gpu::test_gpu();
        let gpu = Arc::new(gpu);
        let desc = FrameDescriptor { width: w, height: h, format: PixelFormat::Rgba8, color: media::frame::ColorInfo::REC709 };
        let mut comp = Compositor::new(gpu, (w, h), WorkingSpace::Full).unwrap();
        let (bytes, img) = busy(w, h);
        let size = [w as f32, h as f32];
        // A soft disc on a picture of 64 by 48 (stretched over the 160 by 120), and a hard
        // square on one of the picture's own size.
        let disc = |cx: f32, cy: f32| Grey {
            width: 64,
            height: 48,
            data: (0..64 * 48).map(|i| {
                let (x, y) = ((i % 64) as f32 + 0.5, (i / 64) as f32 + 0.5);
                let d = ((x - cx).powi(2) + (y - cy).powi(2)).sqrt();
                ((14.0 - d) / 4.0).clamp(0.0, 1.0) * 255.0
            } as u8).collect(),
        };
        let square = Grey { width: w, height: h, data: (0..w * h).map(|i| if (40..100).contains(&(i % w)) && (30..80).contains(&(i / w)) { 255 } else { 0 }).collect() };
        let frame = |key: u64, g: Grey, weight: f32| Frame { key, load: Arc::new(move || Some(g.clone())), weight };
        let one = images::put(Recipe { frames: vec![frame(9001, disc(30.0, 24.0), 1.0)], grow: 0.0, soften: 0.0, gamma: 1.0 });
        let steadied = images::put(Recipe { frames: vec![frame(9001, disc(30.0, 24.0), 1.0), frame(9002, disc(36.0, 22.0), 0.5)], grow: 2.0, soften: 1.5, gamma: 1.4 });
        let hard = images::put(Recipe { frames: vec![frame(9003, square, 1.0)], grow: -3.0, soften: 0.0, gamma: 1.0 });
        let auto = MatteSource { id: 1, kind: SourceKind::Auto, shape: one, ..MatteSource::default() };
        let media = MatteSource { id: 2, kind: SourceKind::Media, shape: hard, ..MatteSource::default() };
        let ellipse = MatteSource { id: 3, kind: SourceKind::Ellipse, centre: [0.5, 0.5], size: [0.6, 0.6], ..MatteSource::default() }.with_feather(6.0);
        let none = MatteSource { id: 4, kind: SourceKind::Auto, shape: 0, combine: Combine::Replace, ..MatteSource::default() };
        let stacks = [
            MatteStack::from_slice(&[auto]),
            MatteStack::from_slice(&[MatteSource { shape: steadied, ..auto }]),
            MatteStack::from_slice(&[media]),
            MatteStack::from_slice(&[ellipse, MatteSource { combine: Combine::Subtract, invert: true, opacity: 0.8, ..auto }, MatteSource { combine: Combine::Union, ..media }]),
            MatteStack::from_slice(&[ellipse, none]),
        ];
        comp.set_layers(&[LayerSpec::plain(desc, Placement::Fit)]).unwrap();
        comp.upload(0, (1, 1), &desc, &bytes).unwrap();
        for (n, st) in stacks.iter().enumerate() {
            comp.set_effects(0, Effects::default(), *st).unwrap();
            comp.composite();
            let got = comp.read_pixels(0, 0, w, h).unwrap();
            let r = st.prepared(size);
            let mut worst = 0.0f32;
            for y in 0..h as usize {
                for x in 0..w as usize {
                    let k = r.cover([x as f32 + 0.5, y as f32 + 0.5], 1.0);
                    let (g, s) = (got[y * w as usize + x], img.px[y * w as usize + x]);
                    for c in 0..3 {
                        worst = worst.max((g[c] - s[c] * k).abs());
                    }
                }
            }
            assert!(worst < 2e-3, "stack {n}: worst {worst}");
        }
        // Shrunk by 3, the square keeps 43 to 96 across; with no picture, the ellipse alone.
        let r = stacks[2].prepared(size);
        assert_eq!(r.cover([43.5, 50.0], 1.0), 1.0);
        assert_eq!(r.cover([42.5, 50.0], 1.0), 0.0);
        let (a, b) = (stacks[4].prepared(size), MatteStack::from_slice(&[ellipse]).prepared(size));
        assert_eq!(a.cover([30.0, 60.0], 1.0), b.cover([30.0, 60.0], 1.0));
    }

    /// Keys (media::key) on the GPU as the CPU reference pulls and refines them, within
    /// 1/255 (the spec's): a chroma key alone and refined (grown, blurred, its gamma), a
    /// luma key clipped, a difference key against a clean plate, a key inverted under a
    /// shape; and despill as media::effects does it.
    #[test]
    fn keys_pull_as_the_cpu_reference_says() {
        use media::effects::{Effect, EffectKind};
        use media::key::{Key, Keyer, plates};
        use media::matte::{Combine, MatteSource, Pulled, SourceKind};
        let (w, h) = (160u32, 120u32);
        let (_turn, gpu) = crate::gpu::test_gpu();
        let gpu = Arc::new(gpu);
        let desc = FrameDescriptor { width: w, height: h, format: PixelFormat::Rgba8, color: media::frame::ColorInfo::REC709 };
        let mut comp = Compositor::new(gpu, (w, h), WorkingSpace::Full).unwrap();
        // A soft disc of a skin color over the screen, a gray bar for the luma key.
        let screen = [0u8, 177, 64];
        let subject = [217u8, 115, 77];
        let mut bytes = Vec::new();
        let mut px = Vec::new();
        let mut plate = Vec::new();
        for y in 0..h {
            for x in 0..w {
                let d = ((x as f32 + 0.5 - 70.0).powi(2) + (y as f32 + 0.5 - 60.0).powi(2)).sqrt();
                let a = ((32.0 - d) / 2.0 + 0.5).clamp(0.0, 1.0);
                let mut c = [0, 1, 2].map(|i| (subject[i] as f32 * a + screen[i] as f32 * (1.0 - a)).round() as u8);
                if x >= 130 {
                    c = [(y * 2) as u8; 3];
                }
                bytes.extend([c[0], c[1], c[2], 255]);
                px.push([c[0] as f32 / 255.0, c[1] as f32 / 255.0, c[2] as f32 / 255.0, 1.0]);
                let q = if x >= 130 { c } else { screen };
                plate.push([q[0] as f32 / 255.0, q[1] as f32 / 255.0, q[2] as f32 / 255.0, 1.0]);
            }
        }
        let plate_id = plates::put("test plate", plates::Plate { w: w as usize, h: h as usize, px: plate.clone() });
        let sc = [0, 1, 2].map(|i| screen[i] as f32 / 255.0);
        let k = media::key::chroma(sc);
        let p = media::key::chroma([0, 1, 2].map(|i| subject[i] as f32 / 255.0));
        let dist = ((p[0] - k[0]).powi(2) + (p[1] - k[1]).powi(2)).sqrt() / (k[0] * k[0] + k[1] * k[1]).sqrt();
        let chroma = Key { colour: sc, tolerance: 0.0, softness: dist, ..Key::default() };
        let source = |id: u32, key: Key| MatteSource { id, kind: SourceKind::Key, key, ..MatteSource::default() };
        let refined = Key { grow: 2.5, blur: 1.5, gamma: 1.3, ..chroma };
        let shrunk = Key { grow: -1.0, ..chroma };
        let luma = Key { keyer: Keyer::Luma, brightness: [0.3, 0.8], softness: 0.1, clip: [0.1, 0.9], ..Key::default() };
        let diff = Key { keyer: Keyer::Difference, tolerance: 0.05, softness: 0.2, plate: plate_id, ..Key::default() };
        let rect = MatteSource { id: 9, kind: SourceKind::Rectangle, centre: [0.4, 0.5], size: [0.6, 0.8], ..MatteSource::default() }.with_feather(4.0);
        let cases: Vec<(&str, MatteStack, Effects)> = vec![
            ("chroma", MatteStack::from_slice(&[source(1, chroma)]), Effects::default()),
            ("refined", MatteStack::from_slice(&[source(1, refined)]), Effects::default()),
            ("shrunk", MatteStack::from_slice(&[source(1, shrunk)]), Effects::default()),
            ("luma", MatteStack::from_slice(&[source(2, luma)]), Effects::default()),
            ("difference", MatteStack::from_slice(&[source(3, diff)]), Effects::default()),
            ("under a shape", MatteStack::from_slice(&[rect, MatteSource { combine: Combine::Subtract, invert: true, ..source(1, refined) }]), Effects::default()),
            ("despill", MatteStack::from_slice(&[source(1, chroma)]), Effects::from_slice(&[Effect { p: [1.0, 0.8, 0.0, 0.0], ..Effect::new(EffectKind::Despill) }])),
            ("blurred, despilled", MatteStack::from_slice(&[source(1, refined)]),
             Effects::from_slice(&[Effect { p: [1.5, 0.0, 0.0, 0.0], ..Effect::new(EffectKind::Blur) }, Effect { p: [1.0, 1.0, 1.0, 0.0], ..Effect::new(EffectKind::Despill) }, Effect::new(EffectKind::Vignette)])),
        ];
        comp.set_layers(&[LayerSpec::plain(desc, Placement::Fit)]).unwrap();
        comp.upload(0, (1, 1), &desc, &bytes).unwrap();
        let size = [w as f32, h as f32];
        for (name, st, fx) in cases {
            comp.set_effects(0, fx, st).unwrap();
            comp.composite();
            let got = comp.read_pixels(0, 0, w, h).unwrap();
            let img = media::effects::apply(&fx, &media::effects::Image { w: w as usize, h: h as usize, px: px.clone() }, 1.0);
            // Keys pull from the picture before its first despill.
            let upto: Vec<media::effects::Effect> = fx.as_slice().iter().take_while(|e| e.kind != EffectKind::Despill).copied().collect();
            let from = media::effects::apply(&Effects::from_slice(&upto), &media::effects::Image { w: w as usize, h: h as usize, px: px.clone() }, 1.0);
            let pulled: Vec<(u32, Arc<Pulled>)> = st
                .sources()
                .filter(|s| s.kind == SourceKind::Key)
                .map(|s| {
                    let pl = (s.key.keyer == Keyer::Difference).then_some(plate.as_slice());
                    (s.id, Arc::new(Pulled { w: w as usize, h: h as usize, v: s.key.pull(&from.px, w as usize, h as usize, pl) }))
                })
                .collect();
            let r = st.prepared_keyed(size, &pulled);
            let mut worst = 0.0f32;
            for y in 0..h as usize {
                for x in 0..w as usize {
                    let k = r.cover([x as f32 + 0.5, y as f32 + 0.5], 1.0);
                    let (g, c) = (got[y * w as usize + x], img.px[y * w as usize + x]);
                    for i in 0..3 {
                        worst = worst.max((g[i] - c[i] * k).abs());
                    }
                }
            }
            assert!(worst < 1.0 / 255.0, "{name}: worst {worst}");
        }
        // The chroma key takes the screen and keeps the subject; at the edge, its share.
        let st = MatteStack::from_slice(&[source(1, chroma)]);
        let v = chroma.pull(&px, w as usize, h as usize, None);
        let r = st.prepared_keyed(size, &[(1, Arc::new(Pulled { w: w as usize, h: h as usize, v }))]);
        assert!(r.cover([5.5, 5.5], 1.0) < 0.01 && r.cover([70.5, 60.5], 1.0) > 0.99);
        // The eyedropper reads the picture before the key: the screen in a box of it.
        comp.set_effects(0, Effects::default(), st).unwrap();
        comp.composite();
        let c = comp.pick_colour(0, [0.0, 0.0, 0.1, 0.1]).unwrap().expect("a keyed layer");
        assert!((0..3).all(|i| (c[i] - sc[i]).abs() < 1e-4) && (c[3] - 1.0).abs() < 1e-6, "picked {c:?}");
    }

    /// Strokes (media::paint) on the GPU as the CPU reference paints them, within 1/255
    /// (the spec's): each tool alone, a mixed run of them in order, and a painted matte
    /// as a source of the stack.
    #[test]
    fn strokes_paint_as_the_cpu_reference_says() {
        use media::matte::{Combine, MatteSource, Pulled, SourceKind};
        use media::paint::{Brush, Pressure, Stroke, Tool, sets};
        let (w, h) = (160u32, 120u32);
        let (_turn, gpu) = crate::gpu::test_gpu();
        let gpu = Arc::new(gpu);
        let desc = FrameDescriptor { width: w, height: h, format: PixelFormat::Rgba8, color: media::frame::ColorInfo::REC709 };
        let mut comp = Compositor::new(gpu, (w, h), WorkingSpace::Full).unwrap();
        let (bytes, img) = busy(w, h);
        comp.set_layers(&[LayerSpec::plain(desc, Placement::Fit)]).unwrap();
        comp.upload(0, (1, 1), &desc, &bytes).unwrap();
        let line = |a: [f32; 2], b: [f32; 2], n: usize| -> Vec<[f32; 3]> {
            (0..=n).map(|i| {
                let t = i as f32 / n as f32;
                [a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t, 0.4 + 0.6 * t]
            }).collect()
        };
        let brush = Brush { size: 14.0, hardness: 0.5, opacity: 0.9, spacing: 0.2, pressure: Pressure::Size };
        let st = |tool: Tool, a: [f32; 2], b: [f32; 2]| Stroke { tool, brush, points: line(a, b, 6), colour: [0.9, 0.2, 0.1], offset: [0.12, -0.05], subtract: false };
        let colour = st(Tool::Colour, [0.2, 0.3], [0.7, 0.4]);
        let clone = st(Tool::Clone, [0.3, 0.6], [0.6, 0.7]);
        let smear = st(Tool::Smear, [0.2, 0.8], [0.5, 0.75]);
        let blur = Stroke { brush: Brush { size: 30.0, ..brush }, ..st(Tool::Blur, [0.6, 0.2], [0.8, 0.6]) };
        let heal = Stroke { brush: Brush { size: 20.0, ..brush }, ..st(Tool::Heal, [0.1, 0.1], [0.3, 0.2]) };
        let matte = st(Tool::Matte, [0.2, 0.5], [0.8, 0.5]);
        let black = Stroke { subtract: true, ..st(Tool::Matte, [0.5, 0.2], [0.5, 0.8]) };
        let erase = Stroke { brush: Brush { size: 24.0, opacity: 0.6, ..brush }, ..st(Tool::Erase, [0.4, 0.3], [0.5, 0.6]) };
        let runs: Vec<(&str, Vec<Stroke>)> = vec![
            ("colour", vec![colour.clone()]),
            ("clone", vec![clone.clone()]),
            ("smear", vec![smear.clone()]),
            ("blur", vec![blur.clone()]),
            ("heal", vec![heal.clone()]),
            ("all in order", vec![colour, clone, smear, blur, heal, matte.clone(), black.clone(), erase.clone()]),
            ("a painted matte", vec![matte, black, erase]),
        ];
        let size = [w as f32, h as f32];
        for (name, strokes) in runs {
            let id = sets::put(strokes.clone());
            let paint_src = MatteSource { id: 1, kind: SourceKind::Paint, combine: Combine::Intersect, ..MatteSource::default() };
            let mut stack = if name == "a painted matte" { MatteStack::from_slice(&[paint_src]) } else { MatteStack::default() };
            stack.paint = id;
            comp.set_effects(0, Effects::default(), stack).unwrap();
            comp.composite();
            let got = comp.read_pixels(0, 0, w, h).unwrap();
            let (painted, v) = media::paint::render(&img, &strokes, 1.0);
            let r = stack.prepared_keyed(size, &[(1, Arc::new(Pulled { w: w as usize, h: h as usize, v }))]);
            let mut worst = 0.0f32;
            for y in 0..h as usize {
                for x in 0..w as usize {
                    let k = r.cover([x as f32 + 0.5, y as f32 + 0.5], 1.0);
                    let (g, c) = (got[y * w as usize + x], painted.px[y * w as usize + x]);
                    for i in 0..3 {
                        worst = worst.max((g[i] - c[i] * k).abs());
                    }
                }
            }
            assert!(worst < 1.0 / 255.0, "{name}: worst {worst}");
        }
    }

    /// A canvas of ACEScct is shown through the ACES output transform as the color crate
    /// works it out: grays, saturated colors and colors at random, to under a tenth of
    /// an 8-bit step in the middle and half a step at worst.
    #[test]
    fn the_aces_view_is_the_colour_crates_transform() {
        let (w, h) = (64u32, 64u32);
        let (_turn, gpu) = crate::gpu::test_gpu();
        let gpu = Arc::new(gpu);
        let desc = FrameDescriptor { width: w, height: h, format: PixelFormat::Rgba8, color: media::frame::ColorInfo::REC709 };
        let mut comp = Compositor::new(gpu.clone(), (w, h), WorkingSpace::Half).unwrap();
        let mut r = 7u32;
        let mut rnd = || {
            r = r.wrapping_mul(1_664_525).wrapping_add(1_013_904_223);
            (r >> 24) as u8
        };
        let mut bytes = Vec::with_capacity((w * h * 4) as usize);
        for i in 0..w * h {
            let v = (i % 256) as u8;
            let c = match i / 256 {
                0 => [v, v, v],
                1 => [v, 20, 20],
                2 => [20, v, 20],
                3 => [20, 20, v],
                4 => [v, v, 30],
                5 => [200, v, v],
                _ => [rnd(), rnd(), rnd()],
            };
            bytes.extend_from_slice(&[c[0], c[1], c[2], 255]);
        }
        comp.set_layers(&[LayerSpec::plain(desc, Placement::Fit)]).unwrap();
        comp.upload(0, (1, 1), &desc, &bytes).unwrap();
        comp.set_view_lut(lut::ACES_REC709).unwrap();
        comp.composite();
        comp.view();
        let (t, _) = comp.viewed.as_ref().unwrap();
        let got = comp.read_texture(t, 0, 0, w, h).unwrap();
        let (mut worst, mut sum, mut at) = (0.0f32, 0.0f32, [0u8; 3]);
        // From the canvas as it holds them (half floats).
        let held = comp.read_pixels(0, 0, w, h).unwrap();
        for ((px, g), c) in bytes.chunks(4).zip(&got).zip(&held) {
            let cct = [c[0], c[1], c[2]];
            let want = color::aces::cct_to_output(cct, color::aces::Output::Rec709);
            let e = (0..3).map(|k| (g[k] - want[k]).abs()).fold(0.0, f32::max);
            sum += e;
            if e > worst {
                (worst, at) = (e, [px[0], px[1], px[2]]);
            }
        }
        let mean = sum / got.len() as f32;
        eprintln!("ACES view: worst {worst} at {at:?}, mean {mean}");
        assert!(worst < 0.002 && mean < 0.0004, "worst {worst} at {at:?}, mean {mean}");
        // A scope's sample: as shown, or the working values.
        let (sample, _) = make_canvas(&gpu.device, (w, h), WorkingSpace::Half);
        for (shown, want) in [(true, &got), (false, &held)] {
            comp.sample_to(&sample, shown);
            let s = comp.read_texture(&sample, 0, 0, w, h).unwrap();
            let off = s.iter().zip(want.iter()).flat_map(|(a, b)| (0..3).map(move |k| (a[k] - b[k]).abs())).fold(0.0, f32::max);
            assert!(off < 0.002, "a sample {} is {off} off", if shown { "as shown" } else { "as worked on" });
        }
        // A viewing LUT is on what a window is given alone: after the output transform,
        // or in its place; the readout's picture and a scope's sample stay as they were.
        let invert = lut::register(lut::Cube::from_fn(2, (0.0, 1.0), |c| c.map(|v| 1.0 - v)));
        for (after, of) in [(true, &got), (false, &held)] {
            comp.set_monitor_lut(Some((invert, after))).unwrap();
            comp.present_to(&sample, &[], true);
            let s = comp.read_texture(&sample, 0, 0, w, h).unwrap();
            let off = s.iter().zip(of.iter()).flat_map(|(a, b)| (0..3).map(move |k| (a[k] - (1.0 - b[k].clamp(0.0, 1.0))).abs())).fold(0.0, f32::max);
            assert!(off < 0.002, "a window's picture through a viewing LUT {} is {off} off", if after { "after the output transform" } else { "in its place" });
        }
        comp.view();
        let (t, _) = comp.viewed.as_ref().unwrap();
        assert_eq!(comp.read_texture(t, 0, 0, w, h).unwrap(), got, "the readout's picture has no viewing LUT");
        comp.sample_to(&sample, true);
        let s = comp.read_texture(&sample, 0, 0, w, h).unwrap();
        assert!(s.iter().zip(&got).all(|(a, b)| (0..3).all(|k| (a[k] - b[k]).abs() < 0.002)), "nor has a scope's sample");
    }

    /// The spec's speed: a clean-up of 500 strokes on one 1080p frame is painted in under
    /// 4 ms (the GPU waited for; the composite with them against without, medians).
    #[test]
    fn five_hundred_strokes_are_quick() {
        use media::paint::{Brush, Pressure, Stroke, Tool, sets};
        if cfg!(debug_assertions) {
            return; // timed in release only
        }
        let (w, h) = (1920u32, 1080u32);
        let (_turn, gpu) = crate::gpu::test_gpu();
        let gpu = Arc::new(gpu);
        let desc = FrameDescriptor { width: w, height: h, format: PixelFormat::Rgba8, color: media::frame::ColorInfo::REC709 };
        let mut comp = Compositor::new(gpu.clone(), (w, h), WorkingSpace::Half).unwrap();
        let (bytes, _) = busy(w, h);
        comp.set_layers(&[LayerSpec::plain(desc, Placement::Fit)]).unwrap();
        comp.upload(0, (1, 1), &desc, &bytes).unwrap();
        // Dust spots and short wire touches: clones and heals and a few blurs and colors,
        // each a short stroke of a 10 to 40 pixel brush, spread over the frame.
        let tools = [Tool::Clone, Tool::Heal, Tool::Clone, Tool::Blur, Tool::Colour];
        let strokes: Vec<Stroke> = (0..500)
            .map(|i| {
                let (x, y) = (((i * 37) % 97) as f32 / 97.0, ((i * 53) % 89) as f32 / 89.0);
                Stroke {
                    tool: tools[i % 5],
                    brush: Brush { size: 10.0 + (i % 4) as f32 * 10.0, hardness: 0.5, opacity: 1.0, spacing: 0.2, pressure: Pressure::Neither },
                    points: vec![[x, y, 1.0], [x + 0.01, y + 0.005, 1.0], [x + 0.02, y, 1.0]],
                    colour: [0.5, 0.5, 0.5],
                    offset: [0.02, 0.0],
                    subtract: false,
                }
            })
            .collect();
        let id = sets::put(strokes);
        let frame = |comp: &mut Compositor, paint: u64| -> f64 {
            let mut st = MatteStack::default();
            st.paint = paint;
            comp.set_effects(0, Effects::default(), st).unwrap();
            let t0 = Instant::now();
            comp.composite();
            gpu.device.poll(wgpu::PollType::Wait { submission_index: None, timeout: None }).unwrap();
            t0.elapsed().as_secs_f64() * 1e3
        };
        let median = |mut v: Vec<f64>| {
            v.sort_by(|a, b| a.partial_cmp(b).unwrap());
            v[v.len() / 2]
        };
        // Without: the same effects path (a stroke set of nothing still draws through it).
        let one = sets::put(vec![Stroke { points: vec![[0.0, 0.0, 1.0]], brush: Brush { size: 1.0, opacity: 0.0, ..Brush::default() }, ..Stroke::default() }]);
        // A few frames of each case first, not timed: a graphics card that was idle runs
        // its first frames slower than it then does (it and its driver come up to speed),
        // and that is no part of what the strokes cost.
        const WARM: usize = 20;
        let timed = |comp: &mut Compositor, paint: u64| -> Vec<f64> {
            for _ in 0..WARM {
                frame(comp, paint);
            }
            (0..30).map(|_| frame(comp, paint)).collect()
        };
        let plain = timed(&mut comp, one);
        let painted = timed(&mut comp, id);
        let (p, m) = (median(plain), median(painted));
        eprintln!("500 strokes on a 1080p frame: {m:.2} ms a frame, {p:.2} without");
        assert!(m - p < 4.0, "500 strokes take {:.2} ms (under 4 asked)", m - p);
    }

    /// The spec's speed: a 12-point spline keyed to move every frame, over 240 frames at
    /// 1080p, costs under 0.5 ms a frame more than the same picture without it (the GPU
    /// waited for each frame, so its time is in what is measured; the medians compared).
    #[test]
    fn a_moving_spline_is_quick() {
        use media::matte::{MatteSource, Shape, ShapePoint, SourceKind, shapes};
        if cfg!(debug_assertions) {
            return; // timed in release only
        }
        let (w, h) = (1920u32, 1080u32);
        let (_turn, gpu) = crate::gpu::test_gpu();
        let gpu = Arc::new(gpu);
        let desc = FrameDescriptor { width: w, height: h, format: PixelFormat::Rgba8, color: media::frame::ColorInfo::REC709 };
        let mut comp = Compositor::new(gpu.clone(), (w, h), WorkingSpace::Half).unwrap();
        let (bytes, _) = busy(w, h);
        comp.set_layers(&[LayerSpec::plain(desc, Placement::Fit)]).unwrap();
        comp.upload(0, (1, 1), &desc, &bytes).unwrap();
        let frame = |comp: &mut Compositor, st: MatteStack| -> f64 {
            comp.set_effects(0, Effects::default(), st).unwrap();
            let t0 = Instant::now();
            comp.composite();
            gpu.device.poll(wgpu::PollType::Wait { submission_index: None, timeout: None }).unwrap();
            t0.elapsed().as_secs_f64() * 1e3
        };
        let median = |mut v: Vec<f64>| {
            v.sort_by(|a, b| a.partial_cmp(b).unwrap());
            v[v.len() / 2]
        };
        // A plain stack that still takes the pass a drawn one does: an ellipse, its picture
        // read below the same way (a blend mode would; here the drawn shape's own pass).
        let plain: Vec<f64> = (0..240).map(|_| frame(&mut comp, MatteStack::default())).collect();
        let moving: Vec<f64> = (0..240)
            .map(|f| {
                let a = f as f32 * 0.02;
                let points = (0..12)
                    .map(|k| {
                        let ang = k as f32 * std::f32::consts::TAU / 12.0 + a;
                        let r = 0.3 + 0.05 * (3.0 * ang).sin();
                        ShapePoint { at: [r * ang.cos(), r * ang.sin()], h_in: [0.06 * ang.sin(), -0.06 * ang.cos()], h_out: [-0.06 * ang.sin(), 0.06 * ang.cos()], feather: 0.0, smooth: true }
                    })
                    .collect();
                let shape = shapes::put(Shape { points });
                let s = MatteSource { kind: SourceKind::Spline, size: [1.0, 1.0], shape, ..MatteSource::default() }.with_feather(16.0);
                frame(&mut comp, MatteStack::from_slice(&[s]))
            })
            .collect();
        let (p, m) = (median(plain), median(moving));
        eprintln!("a moving 12-point spline at 1080p: {m:.3} ms a frame, {p:.3} without");
        assert!(m - p < 0.5, "a moving 12-point spline costs {:.3} ms a frame more ({m:.3} against {p:.3})", m - p);
    }

    /// An item's correction kept to a window (one of its matte sources: an ellipse, then a
    /// spline): its grade inside, the outside one elsewhere, mixed by the window's value as
    /// the CPU reference says; the window keeps all of the picture, the rest of the stack
    /// still cuts it.
    #[test]
    fn a_correction_kept_to_a_window() {
        use media::correct::Grade;
        use media::matte::{Combine, MatteSource, Shape, ShapePoint, SourceKind, shapes};
        let (w, h) = (128u32, 96u32);
        let (_turn, gpu) = crate::gpu::test_gpu();
        let gpu = Arc::new(gpu);
        let desc = FrameDescriptor { width: w, height: h, format: PixelFormat::Rgba8, color: media::frame::ColorInfo::REC709 };
        let mut comp = Compositor::new(gpu, (w, h), WorkingSpace::Full).unwrap();
        let (bytes, img) = busy(w, h);
        let size = [w as f32, h as f32];
        let inside = Grade { gain: [1.4, 1.1, 0.8], ..Grade::default() };
        let outside = Grade { saturation: 0.0, lift: [0.05; 3], ..Grade::default() };
        let disc = MatteSource { id: 3, kind: SourceKind::Ellipse, centre: [0.4, 0.5], size: [0.5, 0.6], ..MatteSource::default() }.with_feather(12.0);
        let pt = |x: f32, y: f32| ShapePoint { at: [x, y], h_in: [0.0, -0.08], h_out: [0.0, 0.08], smooth: true, feather: 0.0 };
        let blob = MatteSource { id: 3, kind: SourceKind::Spline, centre: [0.55, 0.5], size: [1.0, 1.0], shape: shapes::put(Shape { points: vec![pt(0.25, 0.0), pt(0.0, 0.3), pt(-0.25, 0.0), pt(0.0, -0.3)] }), ..MatteSource::default() }.with_feather(10.0);
        let cut = MatteSource { id: 1, kind: SourceKind::Rectangle, centre: [0.5, 0.5], size: [0.9, 0.8], combine: Combine::Intersect, ..MatteSource::default() }.with_feather(4.0);
        for window in [disc, blob] {
            let st = MatteStack::from_slice(&[cut, window]);
            let spec = LayerSpec { mask: st, grades: [inside, Grade::default()], isolate: Some((3, outside)), ..LayerSpec::plain(desc, Placement::Fit) };
            comp.set_layers(&[spec]).unwrap();
            comp.upload(0, (1, 1), &desc, &bytes).unwrap();
            comp.composite();
            let got = comp.read_pixels(0, 0, w, h).unwrap();
            let keep = MatteStack::from_slice(&[cut]).prepared(size);
            let win = MatteStack::from_slice(&[MatteSource { combine: Combine::Replace, ..window }]).prepared(size);
            let mut worst = 0.0f32;
            for y in 0..h as usize {
                for x in 0..w as usize {
                    let at = [x as f32 + 0.5, y as f32 + 0.5];
                    let (k, v) = (keep.cover(at, 1.0), win.cover(at, 1.0));
                    let s = img.px[y * w as usize + x];
                    let (gi, go) = (inside.apply([s[0], s[1], s[2]]), outside.apply([s[0], s[1], s[2]]));
                    for c in 0..3 {
                        let want = (go[c] + (gi[c] - go[c]) * v) * k;
                        worst = worst.max((got[y * w as usize + x][c] - want).abs());
                    }
                }
            }
            let tol = if window.kind.is_drawn() { 2e-3 } else { 1e-4 };
            assert!(worst < tol, "{} window: worst {worst}", window.kind.name());
        }
    }

    fn stacks_one() -> MatteStack {
        use media::matte::{Combine, MatteSource, SourceKind};
        MatteStack::from_slice(&[
            MatteSource { id: 1, kind: SourceKind::Ellipse, centre: [0.5, 0.5], size: [0.7, 0.6], ..MatteSource::default() }.with_feather(8.0),
            MatteSource { id: 2, kind: SourceKind::Rectangle, centre: [0.5, 0.5], size: [0.2, 0.2], combine: Combine::Subtract, ..MatteSource::default() }.with_feather(2.0),
        ])
    }

    /// An adjustment layer corrects, blurs and masks what is below it as composited so
    /// far, as the CPU reference does to a picture of it; at half opacity, half of it.
    #[test]
    fn adjustment_layers_work_on_what_is_below() {
        use media::correct::Grade;
        use media::effects::{Effect, EffectKind, Effects, Image, Mask, MaskShape};
        let (w, h) = (128u32, 96u32);
        let (_turn, gpu) = crate::gpu::test_gpu();
        let gpu = Arc::new(gpu);
        let desc = FrameDescriptor { width: w, height: h, format: PixelFormat::Rgba8, color: media::frame::ColorInfo::REC709 };
        let small = FrameDescriptor { width: w / 2, height: h / 2, ..desc };
        let mut comp = Compositor::new(gpu, (w, h), WorkingSpace::Full).unwrap();
        let grade = Grade { gain: [1.2, 0.9, 1.0], saturation: 0.7, ..Grade::default() };
        let blur = Effects::from_slice(&[Effect { p: [3.0, 0.0, 0.0, 0.0], ..Effect::new(EffectKind::Blur) }]);
        let mask = Mask { shape: MaskShape::Ellipse, centre: [0.5, 0.5], size: [0.7, 0.8], feather: 8.0, invert: false };
        let texel = FrameDescriptor { width: 1, height: 1, ..desc };
        let adjust = LayerSpec { grades: [grade, Grade::default()], effects: blur, mask: MatteStack::from_mask(&mask), adjust: true, ..LayerSpec::plain(texel, Placement::OneToOne) };
        // Two pictures below it, the small one over the big one's corner.
        let below = [LayerSpec::plain(desc, Placement::Fit), LayerSpec { placement: Placement::OneToOne, ..LayerSpec::plain(small, Placement::OneToOne) }];
        comp.set_layers(&[below[0], below[1], adjust]).unwrap();
        let (bytes, _) = busy(w, h);
        let (sbytes, _) = busy(w / 2, h / 2);
        comp.upload(0, (1, 1), &desc, &bytes).unwrap();
        comp.upload(1, (2, 1), &small, &sbytes).unwrap();
        comp.composite();
        let under = Image { w: w as usize, h: h as usize, px: comp.read_pixels(0, 0, w, h).unwrap() };
        comp.upload(2, (3, 1), &texel, &[0, 0, 0, 255]).unwrap();
        for opacity in [1.0f32, 0.5] {
            comp.set_compositing(2, Compositing { opacity, ..Compositing::default() }, Light::Encoded).unwrap();
            comp.composite();
            let got = comp.read_pixels(0, 0, w, h).unwrap();
            let graded = Image { px: under.px.iter().map(|p| { let c = grade.apply([p[0], p[1], p[2]]); [c[0], c[1], c[2], 1.0] }).collect(), ..under };
            let want = media::effects::apply(&blur, &graded, 1.0);
            for y in 0..h as usize {
                for x in 0..w as usize {
                    let k = mask.cover([x as f32 + 0.5, y as f32 + 0.5], [w as f32, h as f32]) * opacity;
                    let (g, b, a) = (got[y * w as usize + x], under.px[y * w as usize + x], want.px[y * w as usize + x]);
                    for c in 0..3 {
                        let e = b[c] + (a[c] - b[c]) * k;
                        assert!((g[c] - e).abs() < 1e-4, "opacity {opacity} at ({x}, {y}): {g:?}, want {e} in {c}");
                    }
                }
            }
        }
        // Nothing to do: what is below as it was.
        comp.set_layers(&[below[0], below[1], LayerSpec { adjust: true, ..LayerSpec::plain(texel, Placement::OneToOne) }]).unwrap();
        comp.upload(0, (1, 1), &desc, &bytes).unwrap();
        comp.upload(1, (2, 1), &small, &sbytes).unwrap();
        comp.upload(2, (3, 1), &texel, &[0, 0, 0, 255]).unwrap();
        comp.composite();
        let got = comp.read_pixels(0, 0, w, h).unwrap();
        assert!(got.iter().zip(&under.px).all(|(g, u)| (0..3).all(|c| (g[c] - u[c]).abs() < 1e-6)));
    }

    /// A track matte keeps its fill where media::effects::MatteMode::of says of the
    /// matte track's picture drawn alone over transparent; the matte track itself is not
    /// shown; with nothing on it, it keeps nothing (all, inverted).
    #[test]
    fn track_mattes_keep_what_the_cpu_reference_says() {
        let (w, h) = (128u32, 96u32);
        let (_turn, gpu) = crate::gpu::test_gpu();
        let gpu = Arc::new(gpu);
        let desc = FrameDescriptor { width: w, height: h, format: PixelFormat::Rgba8, color: media::frame::ColorInfo::REC709 };
        let mut comp = Compositor::new(gpu, (w, h), WorkingSpace::Full).unwrap();
        let (bytes, img) = busy(w, h);
        // The matte: gray rising across, alpha rising down.
        let mut matte = Vec::new();
        let mut matte_px = Vec::new();
        for y in 0..h {
            for x in 0..w {
                let (g, a) = ((x * 255 / (w - 1)) as u8, (y * 255 / (h - 1)) as u8);
                matte.extend([g, g, g, a]);
                let (gf, af) = (g as f32 / 255.0, a as f32 / 255.0);
                matte_px.push([gf * af, gf * af, gf * af, af]);
            }
        }
        let fill_colour = [200u8, 40, 90, 255];
        let fill: Vec<u8> = std::iter::repeat_n(fill_colour, (w * h) as usize).flatten().collect();
        let fc = fill_colour.map(|v| v as f32 / 255.0);
        for mode in MatteMode::ALL {
            let layers = [
                LayerSpec::plain(desc, Placement::Fit),
                LayerSpec { group: 1, ..LayerSpec::plain(desc, Placement::Fit) },
                LayerSpec { matte: Some((1, mode)), ..LayerSpec::plain(desc, Placement::Fit) },
            ];
            comp.set_layers(&layers).unwrap();
            comp.upload(0, (1, 1), &desc, &bytes).unwrap();
            comp.upload(1, (2, 1), &desc, &matte).unwrap();
            comp.upload(2, (3, 1), &desc, &fill).unwrap();
            comp.composite();
            let got = comp.read_pixels(0, 0, w, h).unwrap();
            for (n, g) in got.iter().enumerate() {
                let k = mode.of(matte_px[n]);
                for c in 0..3 {
                    let want = img.px[n][c] + (fc[c] - img.px[n][c]) * k;
                    assert!((g[c] - want).abs() < 1e-4, "{mode:?} at {n}: {g:?}, want {want} in {c} (matte keeps {k})");
                }
            }
            // Nothing on the matte track: nothing kept, or all.
            comp.clear_layer(1);
            comp.composite();
            let got = comp.read_pixels(0, 0, w, h).unwrap();
            let k = mode.of([0.0; 4]);
            assert!(got.iter().zip(&img.px).all(|(g, b)| (0..3).all(|c| (g[c] - (b[c] + (fc[c] - b[c]) * k)).abs() < 1e-4)), "{mode:?} with an empty matte");
        }
    }

    /// A title's drop shadow follows its letters: its alpha blurred (as the frame's erf
    /// edge of the same softness), moved by the shadow's offset, at its opacity, under it.
    #[test]
    fn a_titles_shadow_follows_its_letters() {
        use media::effects::Image;
        let (w, h) = (128u32, 96u32);
        let (_turn, gpu) = crate::gpu::test_gpu();
        let gpu = Arc::new(gpu);
        let desc = FrameDescriptor { width: w, height: h, format: PixelFormat::Rgba8, color: media::frame::ColorInfo::REC709 };
        let mut comp = Compositor::new(gpu.clone(), (w, h), WorkingSpace::Full).unwrap();
        let (bytes, img) = busy(w, h);
        // The "letters": a white disc and a bar, nothing round them.
        let shape = |x: u32, y: u32| ((x as f32 - 50.0).powi(2) + (y as f32 - 40.0).powi(2) < 400.0) || ((80..100).contains(&x) && (20..70).contains(&y));
        let mut title = Vec::new();
        let mut alpha = Vec::new();
        for y in 0..h {
            for x in 0..w {
                let a = if shape(x, y) { 255u8 } else { 0 };
                title.extend([240, 240, 240, a]);
                alpha.push([0.0, 0.0, 0.0, a as f32 / 255.0]);
            }
        }
        let frame = Frame { shadow: true, shadow_distance: 10.0, shadow_angle: 0.0, shadow_softness: 8.0, shadow_opacity: 0.6, shadow_colour: [0.1, 0.0, 0.2], ..Frame::default() };
        comp.set_layers(&[LayerSpec::plain(desc, Placement::Fit), LayerSpec { frame, ..LayerSpec::plain(desc, Placement::Fit) }]).unwrap();
        comp.upload(0, (1, 1), &desc, &bytes).unwrap();
        comp.upload(1, (2, 1), &desc, &title).unwrap();
        comp.composite();
        let got = comp.read_pixels(0, 0, w, h).unwrap();
        let soft = media::effects::blur(&Image { w: w as usize, h: h as usize, px: alpha.clone() }, 8.0 / (2.0 * std::f32::consts::SQRT_2), 8.0 / (2.0 * std::f32::consts::SQRT_2));
        let (mut worst, mut darker) = (0f32, 0);
        for y in 0..h as usize {
            for x in 0..w as usize {
                let n = y * w as usize + x;
                let sh = if x >= 10 { soft.px[n - 10][3] * 0.6 } else { 0.0 };
                let a = alpha[n][3];
                for c in 0..3 {
                    let b = img.px[n][c];
                    let under = b + (frame.shadow_colour[c] - b) * sh;
                    let want = under + (240.0 / 255.0 - under) * a;
                    worst = worst.max((got[n][c] - want).abs());
                }
                darker += (sh > 0.3 && a == 0.0) as usize;
            }
        }
        assert!(worst < 1e-4 && darker > 200, "worst {worst}, {darker} pixels well in its shadow");
        // Placed as the engine places titles, smaller than the canvas, a hard shadow.
        let small = FrameDescriptor { width: 64, height: 64, ..desc };
        let piece: Vec<u8> = (0..64u32).flat_map(|y| (0..64u32).flat_map(move |x| { let a = if shape(x + 20, y + 10) { 255u8 } else { 0 }; [240, 240, 240, a] })).collect();
        let hard = Frame { shadow_softness: 0.0, shadow_opacity: 1.0, shadow_colour: [0.0; 3], ..frame };
        comp.set_layers(&[LayerSpec::plain(desc, Placement::Fit), LayerSpec { frame: hard, ..LayerSpec::plain(small, Placement::At(20, 10)) }]).unwrap();
        comp.upload(0, (1, 1), &desc, &bytes).unwrap();
        comp.upload(1, (2, 2), &small, &piece).unwrap();
        comp.composite();
        let got = comp.read_pixels(0, 0, w, h).unwrap();
        // (50, 40) is in the disc; 20 right of its edge at x 70, (75, 40) is in its shadow.
        let at = |x: usize, y: usize| got[y * w as usize + x];
        assert!(at(75, 40)[0] < 0.01, "a hard black shadow right of the disc: {:?}", at(75, 40));
        // In the half-float working space, as the monitors composite.
        let mut half = Compositor::new(gpu, (w, h), WorkingSpace::Half).unwrap();
        half.set_layers(&[LayerSpec::plain(desc, Placement::Fit), LayerSpec { frame: hard, ..LayerSpec::plain(small, Placement::At(20, 10)) }]).unwrap();
        half.upload(0, (1, 1), &desc, &bytes).unwrap();
        half.upload(1, (2, 2), &small, &piece).unwrap();
        half.composite();
        let got = half.read_pixels(0, 0, w, h).unwrap();
        assert!(got[40 * w as usize + 75][0] < 0.01, "half: a hard black shadow right of the disc: {:?}", got[40 * w as usize + 75]);
        comp.set_layers(&[LayerSpec::plain(desc, Placement::Fit), LayerSpec { frame, ..LayerSpec::plain(desc, Placement::Fit) }]).unwrap();
        comp.upload(0, (1, 1), &desc, &bytes).unwrap();
        comp.upload(1, (2, 1), &desc, &title).unwrap();
        // Without a shadow, the title as it was.
        comp.set_frame(1, Frame::default()).unwrap();
        comp.composite();
        let plain = comp.read_pixels(0, 0, w, h).unwrap();
        assert!(plain.iter().enumerate().all(|(n, g)| (0..3).all(|c| (g[c] - (img.px[n][c] + (240.0 / 255.0 - img.px[n][c]) * alpha[n][3])).abs() < 1e-4)));
    }

    /// How long effects take on a UHD picture (run by hand: cargo test -p compositor --release -- --ignored --nocapture effects_cost).
    #[test]
    #[ignore]
    fn effects_cost() {
        use media::effects::{Effect, EffectKind, Effects};
        let (w, h) = (3840u32, 2160u32);
        let (_turn, gpu) = crate::gpu::test_gpu();
        let gpu = Arc::new(gpu);
        let desc = FrameDescriptor { width: w, height: h, format: PixelFormat::Yuv422p10, color: media::frame::ColorInfo::REC709 };
        let mut comp = Compositor::new(gpu, (w, h), WorkingSpace::Half).unwrap();
        comp.set_layers(&[LayerSpec::plain(desc, Placement::Fit)]).unwrap();
        let px = (w * h) as usize;
        comp.upload(0, (1, 1), &desc, &vec![0u8; px * 4]).unwrap();
        let e = |kind, p: [f32; 4]| Effect { p, ..Effect::new(kind) };
        for (name, list) in [
            ("none", vec![]),
            ("blur 5", vec![e(EffectKind::Blur, [5.0, 0.0, 0.0, 0.0])]),
            ("blur 30", vec![e(EffectKind::Blur, [30.0, 0.0, 0.0, 0.0])]),
            ("blur 200", vec![e(EffectKind::Blur, [200.0, 0.0, 0.0, 0.0])]),
            ("sharpen", vec![e(EffectKind::Sharpen, [1.0, 1.5, 0.0, 0.0])]),
            ("mosaic 40", vec![e(EffectKind::Mosaic, [40.0, 0.0, 0.0, 0.0])]),
            ("all four", vec![e(EffectKind::Blur, [30.0, 0.0, 0.0, 0.0]), e(EffectKind::Sharpen, [1.0, 1.5, 0.0, 0.0]), Effect::new(EffectKind::Vignette), e(EffectKind::Mosaic, [40.0, 0.0, 0.0, 0.0])]),
        ] {
            comp.set_effects(0, Effects::from_slice(&list), MatteStack::default()).unwrap();
            comp.composite();
            comp.wait_idle().unwrap();
            let t0 = Instant::now();
            for _ in 0..20 {
                comp.composite();
            }
            comp.wait_idle().unwrap();
            println!("{name}: {:.2} ms a frame", t0.elapsed().as_secs_f64() * 1000.0 / 20.0);
        }
    }

    /// A blend mode on the bottom layer blends with black.
    #[test]
    fn a_blend_on_the_bottom_layer_reads_black() {
        use media::composite::{BlendMode, Compositing};
        let (mut comp, b, _) = two_colours((16, 4), [110, 100, 170], [160, 170, 100]);
        comp.set_compositing(0, Compositing { blend: BlendMode::Screen, ..Compositing::default() }, Light::Encoded).unwrap();
        comp.clear_layer(1);
        comp.composite();
        let p = comp.read_pixels(2, 2, 1, 1).unwrap()[0];
        // Screen over black is the color itself.
        let want = BlendMode::Screen.apply([0.0; 3], b);
        for k in 0..3 {
            assert!((p[k] - want[k]).abs() < 2e-4, "drawn over black: {p:?}, want {want:?}");
        }
    }

    /// A Transform moves, scales, turns, flips and crops as media::composite says: away
    /// from the cut edges and the picture's own edges, each pixel shows the layer's
    /// color where the reference puts the picture and what is below elsewhere.
    #[test]
    fn transforms_place_as_the_cpu_reference_says() {
        use media::composite::Transform;
        use media::frame::{ColorInfo, PixelFormat};
        let size = (96u32, 64u32);
        let (_turn, gpu) = crate::gpu::test_gpu();
        let gpu = Arc::new(gpu);
        let desc = FrameDescriptor { width: size.0, height: size.1, format: PixelFormat::Yuv422p8, color: ColorInfo::REC709 };
        let mut comp = Compositor::new(gpu, size, WorkingSpace::Full).unwrap();
        let spec = LayerSpec::plain(desc, Placement::Fit);
        comp.set_layers(&[spec, spec]).unwrap();
        let px = (size.0 * size.1) as usize;
        // Below: flat dark gray. Above: its left half bright, its right half mid gray,
        // so a flip or turn shows.
        let mut below = vec![40u8; px];
        below.extend(std::iter::repeat_n(128u8, px));
        let mut above: Vec<u8> = (0..px).map(|i| if (i as u32 % size.0) < size.0 / 2 { 220 } else { 120 }).collect();
        above.extend(std::iter::repeat_n(128u8, px));
        comp.upload(0, (1, 0), &desc, &below).unwrap();
        comp.upload(1, (2, 0), &desc, &above).unwrap();
        let grey = |y: f32| (y - 16.0) / 219.0;
        let rect = [0.0, 0.0, size.0 as f32, size.1 as f32];
        let ts = [
            Transform { position: [10.0, -6.0], ..Transform::default() },
            Transform { scale: [0.5, 0.5], ..Transform::default() },
            Transform { rotation: 90.0, scale: [0.5, 0.5], ..Transform::default() },
            Transform { flip: [true, false], scale: [0.75, 0.75], anchor: [8.0, 4.0], ..Transform::default() },
            Transform { crop: [0.25, 0.1, 0.2, 0.0], position: [4.0, 0.0], rotation: 30.0, ..Transform::default() },
        ];
        for t in ts {
            comp.set_transform(1, t).unwrap();
            comp.composite();
            let got = comp.read_pixels(0, 0, size.0, size.1).unwrap();
            let m = t.mapping(rect);
            let mut checked = 0;
            for y in 0..size.1 {
                for x in 0..size.0 {
                    let p = [x as f32 + 0.5, y as f32 + 0.5];
                    let q = m.placed(p);
                    let cover = m.coverage(rect, t.crop, p);
                    // Clear of the soft edge and of the picture's own middle line.
                    let near_middle = (q[0] - size.0 as f32 / 2.0).abs() < 2.0 / t.scale[0].abs().min(t.scale[1].abs());
                    if (cover > 0.0 && cover < 1.0) || near_middle {
                        continue;
                    }
                    let want = if cover == 0.0 { grey(40.0) } else if q[0] < size.0 as f32 / 2.0 { grey(220.0) } else { grey(120.0) };
                    let g = got[(y * size.0 + x) as usize][1];
                    // Inside, bilinear filtering only blurs the middle line skipped above.
                    if (g - want).abs() > 2e-3 {
                        panic!("{t:?} at ({x}, {y}): {g}, want {want} (placed {q:?}, cover {cover})");
                    }
                    checked += 1;
                }
            }
            assert!(checked > (size.0 * size.1) as usize / 2, "{t:?}: {checked} pixels checked");
        }
        // The identity draws as before Transforms.
        comp.set_transform(1, Transform::default()).unwrap();
        comp.composite();
        let g = comp.read_pixels(0, 0, 1, 1).unwrap()[0][1];
        assert!((g - grey(220.0)).abs() < 1e-6, "{g}");
    }

    /// The GPU draws each look as media::blend does on the CPU (the reference).
    #[test]
    fn looks_draw_as_the_cpu_reference_says() {
        use media::blend::{Look, Wipe};
        let size = (64, 16);
        let (below, above) = (60u8, 180u8);
        let grey = |y: u8| (y as f32 - 16.0) / 219.0;
        let mut comp = two_greys(size, below, above);
        let looks = [
            Look::default(),
            Look { alpha: 0.25, ..Look::default() },
            Look { fade: 0.5, colour: [1.0; 3], ..Look::default() },
            Look { alpha: 0.0, fade: 0.75, colour: [0.0; 3], ..Look::default() },
            Look { wipe: Some(Wipe::Left), edge: 0.5, ..Look::default() },
            Look { wipe: Some(Wipe::Down), edge: 0.3, ..Look::default() },
        ];
        for look in looks {
            comp.set_look(1, look);
            comp.composite();
            let px = comp.read_pixels(0, 0, size.0, size.1).unwrap();
            for (x, y) in [(0, 0), (6, 3), (31, 8), (32, 8), (33, 2), (40, 15), (63, 15)] {
                let (u, v) = ((x as f32 + 0.5) / size.0 as f32, (y as f32 + 0.5) / size.1 as f32);
                let want = look.over([grey(above); 3], [grey(below); 3], u, v);
                let got = px[(y * size.0 + x) as usize];
                for c in 0..3 {
                    assert!((got[c] - want[c]).abs() < 1e-4, "{look:?} at ({x}, {y}): {got:?}, want {want:?}");
                }
                assert_eq!(got[3], 1.0, "the canvas stays opaque");
            }
        }
        assert!(!comp.set_look(1, *looks.last().unwrap()), "the same look again changes nothing");
    }

    /// A layer through a color LUT is drawn as the cube's CPU reference says of the same
    /// picture drawn without it.
    #[test]
    fn a_lut_grades_a_layer_as_the_cpu_reference_says() {
        use media::frame::ColorInfo;
        let (_turn, gpu) = crate::gpu::test_gpu();
        let gpu = Arc::new(gpu);
        let size = (32u32, 32u32);
        let desc = FrameDescriptor { width: size.0, height: size.1, format: PixelFormat::Yuv422p8, color: ColorInfo::REC709 };
        let px = (size.0 * size.1) as usize;
        // Luma across, chroma down and across in pairs: colors all over the cube.
        let mut data: Vec<u8> = (0..px).map(|i| (16 + (i % 32) * 7) as u8).collect();
        data.extend((0..px / 2).map(|i| (16 + (i / 16) * 7) as u8));
        data.extend((0..px / 2).map(|i| (240 - (i % 16) * 14) as u8));
        let draw = |lut: u32| {
            let mut comp = Compositor::new(gpu.clone(), size, WorkingSpace::Full).unwrap();
            comp.set_layers(&[LayerSpec { lut, ..LayerSpec::plain(desc, Placement::OneToOne) }]).unwrap();
            comp.upload(0, (1, 0), &desc, &data).unwrap();
            comp.composite();
            comp.read_pixels(0, 0, size.0, size.1).unwrap()
        };
        let plain = draw(0);
        let cube = lut::Cube::from_fn(17, (-0.1, 1.1), |c| [c[0].max(0.0).sqrt(), 1.0 - c[1], c[2] * c[0]]);
        let id = lut::register(cube.clone());
        let graded = draw(id);
        let mut worst = 0.0f32;
        for (p, g) in plain.iter().zip(&graded) {
            let want = cube.apply([p[0], p[1], p[2]]);
            for c in 0..3 {
                worst = worst.max((g[c] - want[c]).abs());
            }
        }
        assert!(worst < 2e-3, "worst {worst}");
        // Grays stay gray through any cube whose grays are.
        let grey = lut::Cube::from_fn(9, (-0.1, 1.1), |c| [c[0].max(0.0).powf(0.6), c[1].max(0.0).powf(0.6), c[2].max(0.0).powf(0.6)]);
        let g = grey.apply([0.37, 0.37, 0.37]);
        assert!(g[0] == g[1] && g[1] == g[2], "{g:?}");
        assert!(plain.iter().zip(&graded).any(|(p, g)| (p[1] - g[1]).abs() > 0.1), "it changed the picture");
        assert_eq!(half(1.0), 0x3c00);
        assert_eq!(half(-2.0), 0xc000);
        assert_eq!(f16_to_f32(half(0.333_333)), 0.333_251_95);
    }

    /// The item's correction then the track's, each with its look LUT, as the CPU
    /// reference says, on a Y'CbCr layer and on a drawn picture.
    #[test]
    fn corrections_grade_a_layer_as_the_cpu_reference_says() {
        use media::frame::ColorInfo;
        let (_turn, gpu) = crate::gpu::test_gpu();
        let gpu = Arc::new(gpu);
        let size = (32u32, 32u32);
        let px = (size.0 * size.1) as usize;
        let yuv = FrameDescriptor { width: size.0, height: size.1, format: PixelFormat::Yuv422p8, color: ColorInfo::REC709 };
        let mut planes: Vec<u8> = (0..px).map(|i| (16 + (i % 32) * 7) as u8).collect();
        planes.extend((0..px / 2).map(|i| (16 + (i / 16) * 7) as u8));
        planes.extend((0..px / 2).map(|i| (240 - (i % 16) * 14) as u8));
        let rgba = FrameDescriptor { format: PixelFormat::Rgba8, ..yuv };
        let packed: Vec<u8> = (0..px).flat_map(|i| [(i % 32 * 8) as u8, (i / 32 * 8) as u8, ((i * 37) % 256) as u8, 255]).collect();
        let look = lut::Cube::from_fn(17, (0.0, 1.0), |c| [c[1], c[2], c[0].powf(0.8)]);
        let look_id = lut::register(look.clone());
        let item = Grade { lift: [0.05, 0.0, -0.03], gain: [1.1, 0.95, 1.0], gamma: [0.2, -0.1, 0.0], offset: [0.0, 0.01, 0.0], contrast: 1.3, saturation: 1.4, temperature: 0.4, tint: -0.2, look: look_id, ..Grade::default() };
        let track = Grade { saturation: 0.6, contrast: 0.9, pivot: 0.5, ..Grade::default() };
        for (desc, data) in [(yuv, &planes), (rgba, &packed)] {
            let draw = |grades: [Grade; 2]| {
                let mut comp = Compositor::new(gpu.clone(), size, WorkingSpace::Full).unwrap();
                comp.set_layers(&[LayerSpec { grades, ..LayerSpec::plain(desc, Placement::OneToOne) }]).unwrap();
                comp.upload(0, (1, 0), &desc, data).unwrap();
                comp.composite();
                comp.read_pixels(0, 0, size.0, size.1).unwrap()
            };
            let plain = draw(Default::default());
            let graded = draw([item, track]);
            let mut worst = 0.0f32;
            for (p, g) in plain.iter().zip(&graded) {
                let mut want = item.apply([p[0], p[1], p[2]]);
                want = look.apply(want);
                want = track.apply(want);
                for c in 0..3 {
                    worst = worst.max((g[c] - want[c]).abs());
                }
            }
            assert!(worst < 2e-3, "{:?}: worst {worst}", desc.format);
            assert!(plain.iter().zip(&graded).any(|(p, g)| (p[0] - g[0]).abs() > 0.1), "it changed the picture");
        }
    }

    /// A correction's ranges and secondaries change the pixels they take as the CPU
    /// reference says, the item's and the track's each reading the picture as it came
    /// to it; a solo shows the share taken as a gray.
    #[test]
    fn ranges_and_secondaries_correct_what_they_take_as_the_cpu_reference_says() {
        use media::curves::{Finer, Qualifier, Ranges, Secondary, Solo, Tonal};
        use media::frame::ColorInfo;
        let (_turn, gpu) = crate::gpu::test_gpu();
        let gpu = Arc::new(gpu);
        let size = (32u32, 32u32);
        let desc = FrameDescriptor { width: size.0, height: size.1, format: PixelFormat::Rgba8, color: ColorInfo::REC709 };
        let px = (size.0 * size.1) as usize;
        let packed: Vec<u8> = (0..px).flat_map(|i| [(i % 32 * 8) as u8, (i / 32 * 8) as u8, ((i * 37) % 256) as u8, 255]).collect();
        let warm = Grade { offset: [0.06, 0.0, -0.06], ..Grade::default() };
        let tonal = Tonal { ranges: Ranges { shadows: 0.3, shadows_soft: 0.2, highlights: 0.7, highlights_soft: 0.25 }, grades: [warm, Grade::default(), Grade { gain: [0.9, 1.0, 1.15], saturation: 0.7, ..Grade::default() }] };
        let reds = Secondary { pick: Qualifier::about([0.8, 0.3, 0.25]), grade: Grade { saturation: 0.2, gamma: [0.3; 3], ..Grade::default() } };
        let not_dark = Secondary { pick: Qualifier { luma: [0.0, 0.25], luma_soft: 0.1, invert: true, ..Qualifier::default() }, grade: Grade { contrast: 1.2, ..Grade::default() } };
        let item = Finer { tonal, secondaries: [Some(reds), None, Some(not_dark), None], solo: Solo::None };
        let track = Finer { secondaries: [Some(Secondary { pick: Qualifier::about([0.2, 0.4, 0.8]), grade: Grade { offset: [0.0, 0.05, 0.0], ..Grade::default() } }), None, None, None], ..Finer::default() };
        let basic = Grade { gain: [1.1, 0.95, 1.0], contrast: 1.1, ..Grade::default() };
        // The item's correction has curves of every kind; the track's a blue curve.
        let shaped = media::curves::Curves {
            master: media::curves::Curve::new(&[[0.25, 0.2], [0.75, 0.82]]),
            green: media::curves::Curve::new(&[[0.5, 0.45]]),
            hue_hue: media::curves::Curve::new(&[[0.2, 0.5], [0.3, 0.8], [0.4, 0.5]]),
            hue_saturation: media::curves::Curve::new(&[[0.6, 0.5], [0.7, 0.1], [0.8, 0.5]]),
            hue_luma: media::curves::Curve::new(&[[0.0, 0.4], [0.5, 0.6]]),
            luma_saturation: media::curves::Curve::new(&[[0.0, 0.2], [0.3, 0.5]]),
            ..Default::default()
        }
        .tables();
        let blue = media::curves::Curves { blue: media::curves::Curve::new(&[[0.4, 0.6]]), ..Default::default() }.tables();
        let held = [curve_tables::register(shaped.clone()), curve_tables::register(blue.clone())];
        let none = media::curves::Curves::default().tables();
        let draw_curved = |grades: [Grade; 2], finer: [Finer; 2], curves: [u32; 2]| {
            let mut comp = Compositor::new(gpu.clone(), size, WorkingSpace::Full).unwrap();
            comp.set_layers(&[LayerSpec { grades, finer, curves, ..LayerSpec::plain(desc, Placement::OneToOne) }]).unwrap();
            comp.upload(0, (1, 0), &desc, &packed).unwrap();
            comp.composite();
            comp.read_pixels(0, 0, size.0, size.1).unwrap()
        };
        let draw = |grades: [Grade; 2], finer: [Finer; 2]| {
            let mut comp = Compositor::new(gpu.clone(), size, WorkingSpace::Full).unwrap();
            comp.set_layers(&[LayerSpec { grades, finer, ..LayerSpec::plain(desc, Placement::OneToOne) }]).unwrap();
            comp.upload(0, (1, 0), &desc, &packed).unwrap();
            comp.composite();
            comp.read_pixels(0, 0, size.0, size.1).unwrap()
        };
        let plain = draw(Default::default(), Default::default());
        // Curves named that nothing holds any more (let go while the layer's description
        // was on its way): the layer is drawn without them, never refused.
        assert!(curve_tables::get(4_000_000).is_none());
        let gone = draw_curved(Default::default(), Default::default(), [4_000_000, 0]);
        assert!(gone == plain, "a layer naming curves let go draws as it is");
        // With basic controls before them, and with none (the ranges and secondaries alone).
        for grades in [[basic, Grade::default()], [Grade::default(); 2]] {
            let got = draw(grades, [item, track]);
            let mut worst = 0.0f32;
            for (p, g) in plain.iter().zip(&got) {
                let came = [p[0], p[1], p[2]];
                let after_item = item.apply(grades[0].apply(came), came);
                let want = track.apply(grades[1].apply(after_item), after_item);
                for c in 0..3 {
                    worst = worst.max((g[c] - want[c]).abs());
                }
            }
            assert!(worst < 2e-3, "worst {worst}");
            assert!(plain.iter().zip(&got).any(|(p, g)| (p[0] - g[0]).abs() > 0.03), "it changed the picture");
        }
        // Curves: alone, and before the ranges and secondaries.
        for (grades, finer, ids, tables) in [
            ([Grade::default(); 2], [Finer::default(); 2], [held[0].id, 0], [&shaped, &none]),
            ([Grade::default(); 2], [Finer::default(); 2], [0, held[1].id], [&none, &blue]),
            ([basic, Grade::default()], [item, track], [held[0].id, held[1].id], [&shaped, &blue]),
        ] {
            let got = draw_curved(grades, finer, ids);
            let mut worst = 0.0f32;
            for (p, g) in plain.iter().zip(&got) {
                let came = [p[0], p[1], p[2]];
                let after_item = finer[0].apply(tables[0].apply(grades[0].apply(came)), came);
                let want = finer[1].apply(tables[1].apply(grades[1].apply(after_item)), after_item);
                for c in 0..3 {
                    worst = worst.max((g[c] - want[c]).abs());
                }
            }
            assert!(worst < 2e-3, "curves {ids:?}: worst {worst}");
            assert!(plain.iter().zip(&got).any(|(p, g)| (p[2] - g[2]).abs() > 0.03), "curves {ids:?} changed the picture");
        }
                // Soloed, with a track's correction after it that must not touch the gray.
        let after = Grade { offset: [0.2, 0.0, -0.1], saturation: 1.5, ..Grade::default() };
        for solo in [Solo::Shadows, Solo::Midtones, Solo::Highlights, Solo::Secondary(0), Solo::Secondary(2), Solo::Secondary(1)] {
            let got = draw([basic, after], [Finer { solo, ..item }, track]);
            let (mut worst, mut some, mut none) = (0.0f32, false, false);
            for (p, g) in plain.iter().zip(&got) {
                let want = media::curves::layer(&[basic, after], [None, None], &[Finer { solo, ..item }, track], [p[0], p[1], p[2]])[0];
                worst = worst.max((g[0] - want).abs()).max((g[1] - want).abs()).max((g[2] - want).abs());
                some |= want > 0.9;
                none |= want < 0.1;
            }
            assert!(worst < 2e-3, "{solo:?}: worst {worst}");
            assert!(none && (some || solo == Solo::Secondary(1)), "{solo:?}: a gray picture of what it takes");
        }
        // The picture as it came to a correction: the item's not applied, and nothing
        // after it; the track's not applied, the item's still.
        let got = draw([basic, after], [Finer { solo: Solo::Came, ..item }, track]);
        assert!(plain.iter().zip(&got).all(|(p, g)| (0..3).all(|c| (p[c] - g[c]).abs() < 2e-3)), "the item's correction not applied");
        let got = draw([basic, after], [item, Finer { solo: Solo::Came, ..track }]);
        let worst = plain.iter().zip(&got).map(|(p, g)| { let w = item.apply(basic.apply([p[0], p[1], p[2]]), [p[0], p[1], p[2]]); (0..3).map(|c| (w[c] - g[c]).abs()).fold(0.0f32, f32::max) }).fold(0.0f32, f32::max);
        assert!(worst < 2e-3, "the track's not applied, the item's still: worst {worst}");
    }

    /// A finished picture in 32-bit float lands as its own values, over white and under
    /// black kept, premultiplied over what is below.
    #[test]
    fn a_float_picture_lands_as_its_own_values() {
        use media::frame::ColorInfo;
        let (_turn, gpu) = crate::gpu::test_gpu();
        let gpu = Arc::new(gpu);
        let size = (16u32, 8u32);
        let desc = FrameDescriptor { width: size.0, height: size.1, format: PixelFormat::RgbaF32, color: ColorInfo::REC709 };
        let px: Vec<[f32; 4]> = (0..size.0 * size.1).map(|i| [i as f32 / 64.0 - 0.25, 1.5 - i as f32 / 100.0, (i % 7) as f32 / 7.0, 1.0]).collect();
        let bytes: Vec<u8> = px.iter().flatten().flat_map(|v| v.to_le_bytes()).collect();
        let mut comp = Compositor::new(gpu.clone(), size, WorkingSpace::Full).unwrap();
        let spec = LayerSpec::plain(desc, Placement::Fit);
        comp.set_layers(&[spec]).unwrap();
        comp.upload(0, (1, 0), &desc, &bytes).unwrap();
        comp.composite();
        let got = comp.read_pixels(0, 0, size.0, size.1).unwrap();
        let worst = px.iter().zip(&got).map(|(a, b)| (0..3).map(|c| (a[c] - b[c]).abs()).fold(0.0f32, f32::max)).fold(0.0f32, f32::max);
        assert!(worst < 1e-6, "worst {worst}");
        assert!(got.iter().any(|p| p[0] < 0.0) && got.iter().any(|p| p[1] > 1.0), "under black and over white kept");
        // Half covering, premultiplied: its color as it is, plus half of what is below.
        let half: Vec<u8> = px.iter().flat_map(|p| [p[0] * 0.5, p[1] * 0.5, p[2] * 0.5, 0.5]).flat_map(|v| v.to_le_bytes()).collect();
        let mut comp = Compositor::new(gpu, size, WorkingSpace::Full).unwrap();
        comp.set_transparent(true);
        comp.set_layers(&[spec]).unwrap();
        comp.upload(0, (1, 0), &desc, &half).unwrap();
        comp.composite();
        let got = comp.read_pixels(0, 0, size.0, size.1).unwrap();
        let worst = px.iter().zip(&got).map(|(a, b)| (0..3).map(|c| (a[c] * 0.5 - b[c]).abs()).fold((b[3] - 0.5).abs(), f32::max)).fold(0.0f32, f32::max);
        assert!(worst < 1e-6, "on a transparent canvas it is kept premultiplied with its alpha: worst {worst}");
    }

    /// A drawn picture (8-bit R'G'B'A, straight alpha) placed at a pixel blends over
    /// what is below by its own alpha, times a transition's, as the CPU says.
    #[test]
    fn a_drawn_picture_blends_over_by_its_alpha() {
        use media::blend::Look;
        use media::frame::ColorInfo;
        let size = (64, 16);
        let below = 60u8;
        let grey = (below as f32 - 16.0) / 219.0;
        let mut comp = two_greys(size, below, below);
        let desc = FrameDescriptor { width: 5, height: 3, format: PixelFormat::Rgba8, color: ColorInfo::REC709 };
        let texels: Vec<[u8; 4]> = (0..15u32).map(|k| [(k * 17) as u8, 255 - (k * 13) as u8, 40, (k * 18) as u8]).collect();
        let data: Vec<u8> = texels.iter().flatten().copied().collect();
        let spec = |placement| LayerSpec::plain(desc, placement);
        let grey_spec = comp.layers[0].spec;
        comp.set_layers(&[grey_spec, spec(Placement::At(7, 4))]).unwrap();
        comp.upload(1, (9, 0), &desc, &data).unwrap();
        for look in [Look::default(), Look { alpha: 0.5, ..Look::default() }] {
            comp.set_look(1, look);
            comp.composite();
            let px = comp.read_pixels(0, 0, size.0, size.1).unwrap();
            for y in 0..size.1 {
                for x in 0..size.0 {
                    let inside = (7..12).contains(&x) && (4..7).contains(&y);
                    let want: [f32; 3] = if inside {
                        let t = texels[((y - 4) * 5 + x - 7) as usize];
                        let a = t[3] as f32 / 255.0 * look.alpha;
                        [0, 1, 2].map(|c| t[c] as f32 / 255.0 * a + grey * (1.0 - a))
                    } else {
                        [grey; 3]
                    };
                    let got = px[(y * size.0 + x) as usize];
                    for c in 0..3 {
                        assert!((got[c] - want[c]).abs() < 1e-4, "{look:?} at ({x}, {y}): {got:?}, want {want:?}");
                    }
                    assert_eq!(got[3], 1.0, "the canvas stays opaque");
                }
            }
        }
    }
}
