//! Reading the canvas out for an encoder: placed on a frame of the output's size and
//! made BT.709 limited-range Y'CbCr planes on the GPU (`readout.wgsl`), so what comes
//! back is the bytes FFmpeg's rawvideo takes for the pixel format, plane after plane.

use anyhow::{Result, bail, ensure};
use bytemuck::{Pod, Zeroable};

use crate::{Compositor, Placement};

/// How a canvas of one shape goes into a frame of another.
#[derive(Clone, Copy, Debug, PartialEq)]
pub enum Reframe {
    /// Filled and cropped; the offset moves the crop from the left edge (-1) through the
    /// center (0) to the right (1), or top to bottom for a wider frame.
    Crop(f32),
    /// Fitted inside, black bars round it.
    Fit,
    /// Fitted inside, over a blurred fill of itself.
    Blur,
}

impl Reframe {
    pub fn parse(name: &str, offset: f32) -> Result<Reframe> {
        Ok(match name {
            "" | "crop" => {
                ensure!((-1.0..=1.0).contains(&offset), "a crop's offset is -1 (left) to 1 (right), not {offset}");
                Reframe::Crop(offset)
            }
            "fit" => Reframe::Fit,
            "blur" => Reframe::Blur,
            _ => bail!("reframe is crop, fit or blur, not {name:?}"),
        })
    }

    /// Where a `src`-sized canvas lands on a `dst`-sized frame.
    pub fn rect(self, src: (u32, u32), dst: (u32, u32)) -> [f32; 4] {
        match self {
            Reframe::Crop(offset) => {
                let [x, y, w, h] = Placement::Fill.rect(src, dst);
                // A centered fill's x (or y) is half the overflow, negative: move by it.
                [x + x * offset, y + y * offset, w, h]
            }
            Reframe::Fit | Reframe::Blur => Placement::Fit.rect(src, dst),
        }
    }
}

/// The planar layouts the readout makes: Y'CbCr for encoders, and full-range 10-bit
/// R'G'B' (G, B, R planes, as FFmpeg's gbrp10le) for stills.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Planes {
    Yuv420p,
    Yuv422p,
    Yuv422p10le,
    Gbrp10le,
}

impl Planes {
    /// FFmpeg's name for it.
    pub fn parse(pix_fmt: &str) -> Result<Planes> {
        Ok(match pix_fmt {
            "yuv420p" => Planes::Yuv420p,
            "yuv422p" => Planes::Yuv422p,
            "yuv422p10le" => Planes::Yuv422p10le,
            "gbrp10le" => Planes::Gbrp10le,
            _ => bail!("pixel format {pix_fmt:?} is not one renders make yet (yuv420p, yuv422p, yuv422p10le, gbrp10le)"),
        })
    }

    fn sample_bytes(self) -> u32 {
        if matches!(self, Planes::Yuv422p10le | Planes::Gbrp10le) { 2 } else { 1 }
    }

    /// Each plane's width and height for a frame `w` by `h`.
    fn sizes(self, (w, h): (u32, u32)) -> [(u32, u32); 3] {
        let c = match self {
            Planes::Yuv420p => (w / 2, h / 2),
            Planes::Gbrp10le => (w, h),
            _ => (w / 2, h),
        };
        [(w, h), c, c]
    }

    /// Bytes a frame `size`.
    pub fn frame_bytes(self, size: (u32, u32)) -> usize {
        self.sizes(size).iter().map(|&(w, h)| (w * h * self.sample_bytes()) as usize).sum()
    }
}

#[repr(C)]
#[derive(Clone, Copy, Pod, Zeroable)]
struct PlaceUniform {
    dst: [f32; 4],
    fill: [f32; 4],
    size: [f32; 4],
    opts: [f32; 4],
}

/// The readout for one compositor and one output: textures and pipelines made once.
pub struct Readout {
    size: (u32, u32),
    planes: Planes,
    place_bind: wgpu::BindGroup,
    shrink: Option<(wgpu::RenderPipeline, wgpu::BindGroup, wgpu::TextureView)>,
    place: wgpu::RenderPipeline,
    rgb_view: wgpu::TextureView,
    yuv_bind: wgpu::BindGroup,
    y_pipe: wgpu::RenderPipeline,
    c_pipe: wgpu::RenderPipeline,
    textures: [wgpu::Texture; 3],
    views: [wgpu::TextureView; 3],
    /// Each plane's offset and padded row in `buffer`.
    rows: [(u64, u32); 3],
    buffer: wgpu::Buffer,
    /// With alpha: its plane (16-bit gray, full size), its pass, and where it is in
    /// `buffer`.
    alpha: Option<(wgpu::Texture, wgpu::TextureView, wgpu::RenderPipeline, (u64, u32))>,
}

/// The blurred fill's width: small enough that enlarging it blurs.
const BLUR_WIDTH: u32 = 24;

impl Readout {
    pub fn new(comp: &Compositor, size: (u32, u32), planes: Planes, reframe: Reframe) -> Result<Readout> {
        Readout::with_alpha(comp, size, planes, reframe, false)
    }

    /// A readout that, with `alpha`, also gives the canvas's alpha as a 16-bit gray plane
    /// after the others (FFmpeg's gray16le): for a transparent canvas, its picture
    /// premultiplied as it landed.
    pub fn with_alpha(comp: &Compositor, size: (u32, u32), planes: Planes, reframe: Reframe, alpha: bool) -> Result<Readout> {
        Readout::with(comp, size, planes, reframe, alpha, false)
    }

    /// As `with_alpha`; with `bt2020` its Y'CbCr is by BT.2020's weights, as an HDR
    /// picture's is. It reads the picture as the compositor shows it where that has a
    /// view LUT (`Compositor::view`, to be called before each read), else as composited.
    pub fn with(comp: &Compositor, size: (u32, u32), planes: Planes, reframe: Reframe, alpha: bool, bt2020: bool) -> Result<Readout> {
        let (w, h) = size;
        ensure!(w >= 2 && h >= 2 && w % 2 == 0 && h % 2 == 0, "an output frame is whole pairs of pixels: not {w}x{h}");
        let d = &comp.gpu().device;
        let canvas = comp.canvas_size();
        let module = d.create_shader_module(wgpu::ShaderModuleDescriptor {
            label: Some("readout"),
            source: wgpu::ShaderSource::Wgsl(include_str!("readout.wgsl").into()),
        });
        let float_tex = |binding| wgpu::BindGroupLayoutEntry {
            binding,
            visibility: wgpu::ShaderStages::FRAGMENT,
            ty: wgpu::BindingType::Texture {
                sample_type: wgpu::TextureSampleType::Float { filterable: false },
                view_dimension: wgpu::TextureViewDimension::D2,
                multisampled: false,
            },
            count: None,
        };
        let place_layout = d.create_bind_group_layout(&wgpu::BindGroupLayoutDescriptor {
            label: Some("place"),
            entries: &[
                wgpu::BindGroupLayoutEntry {
                    binding: 0,
                    visibility: wgpu::ShaderStages::FRAGMENT,
                    ty: wgpu::BindingType::Buffer { ty: wgpu::BufferBindingType::Uniform, has_dynamic_offset: false, min_binding_size: None },
                    count: None,
                },
                float_tex(1),
                float_tex(2),
            ],
        });
        let yuv_layout = d.create_bind_group_layout(&wgpu::BindGroupLayoutDescriptor { label: Some("yuv"), entries: &[float_tex(3)] });
        let texture = |label, (w, h): (u32, u32), format, usage| {
            d.create_texture(&wgpu::TextureDescriptor {
                label: Some(label),
                size: wgpu::Extent3d { width: w, height: h, depth_or_array_layers: 1 },
                mip_level_count: 1,
                sample_count: 1,
                dimension: wgpu::TextureDimension::D2,
                format,
                usage,
                view_formats: &[],
            })
        };
        let drawn = wgpu::TextureUsages::RENDER_ATTACHMENT | wgpu::TextureUsages::TEXTURE_BINDING;
        let half = wgpu::TextureFormat::Rgba16Float;
        let rgb = texture("output", size, half, drawn);
        let rgb_view = rgb.create_view(&Default::default());
        let blur = matches!(reframe, Reframe::Blur);
        let small = (BLUR_WIDTH.min(canvas.0).max(1), (canvas.1 as u64 * BLUR_WIDTH.min(canvas.0) as u64 / canvas.0 as u64).max(1) as u32);
        let blurred = texture("blurred", if blur { small } else { (1, 1) }, half, drawn);
        let blurred_view = blurred.create_view(&Default::default());
        let dst = reframe.rect(canvas, size);
        let u = PlaceUniform {
            dst,
            fill: Placement::Fill.rect(canvas, size),
            size: [canvas.0 as f32, canvas.1 as f32, small.0 as f32, small.1 as f32],
            opts: [if blur { 1.0 } else { 0.0 }, 0.0, 0.0, 0.0],
        };
        let uniform = d.create_buffer(&wgpu::BufferDescriptor {
            label: Some("place"),
            size: std::mem::size_of::<PlaceUniform>() as u64,
            usage: wgpu::BufferUsages::UNIFORM | wgpu::BufferUsages::COPY_DST,
            mapped_at_creation: false,
        });
        comp.gpu().queue.write_buffer(&uniform, 0, bytemuck::bytes_of(&u));
        let bind = |second: &wgpu::TextureView| {
            d.create_bind_group(&wgpu::BindGroupDescriptor {
                label: Some("place"),
                layout: &place_layout,
                entries: &[
                    wgpu::BindGroupEntry { binding: 0, resource: uniform.as_entire_binding() },
                    wgpu::BindGroupEntry { binding: 1, resource: wgpu::BindingResource::TextureView(comp.shown_view()) },
                    wgpu::BindGroupEntry { binding: 2, resource: wgpu::BindingResource::TextureView(second) },
                ],
            })
        };
        let place_bind = bind(&blurred_view);
        let pipe = |layout: &wgpu::BindGroupLayout, fs: &str, formats: &[wgpu::TextureFormat], constants: &[(&str, f64)]| {
            let pl = d.create_pipeline_layout(&wgpu::PipelineLayoutDescriptor { label: Some(fs), bind_group_layouts: &[Some(layout)], immediate_size: 0 });
            let targets: Vec<Option<wgpu::ColorTargetState>> = formats.iter().map(|&format| Some(wgpu::ColorTargetState { format, blend: None, write_mask: wgpu::ColorWrites::ALL })).collect();
            d.create_render_pipeline(&wgpu::RenderPipelineDescriptor {
                label: Some(fs),
                layout: Some(&pl),
                vertex: wgpu::VertexState { module: &module, entry_point: Some("full_vs"), compilation_options: Default::default(), buffers: &[] },
                primitive: wgpu::PrimitiveState::default(),
                depth_stencil: None,
                multisample: wgpu::MultisampleState::default(),
                fragment: Some(wgpu::FragmentState {
                    module: &module,
                    entry_point: Some(fs),
                    compilation_options: wgpu::PipelineCompilationOptions { constants, ..Default::default() },
                    targets: &targets,
                }),
                multiview_mask: None,
                cache: None,
            })
        };
        let halfs = [("half_target", 1.0)];
        let shrink = blur.then(|| {
            // The shrink pass reads the canvas alone: its second texture is the 1 by 1
            // stand-in, never the target it draws.
            let stand_in = texture("stand-in", (1, 1), half, drawn).create_view(&Default::default());
            (pipe(&place_layout, "shrink_fs", &[half], &halfs), bind(&stand_in), blurred_view)
        });
        let place = pipe(&place_layout, "place_fs", &[half], &[("half_target", 1.0), ("keep_alpha", if alpha { 1.0 } else { 0.0 })]);
        let yuv_bind = d.create_bind_group(&wgpu::BindGroupDescriptor {
            label: Some("yuv"),
            layout: &yuv_layout,
            entries: &[wgpu::BindGroupEntry { binding: 3, resource: wgpu::BindingResource::TextureView(&rgb_view) }],
        });
        let ten = matches!(planes, Planes::Yuv422p10le | Planes::Gbrp10le);
        let texel = if ten { wgpu::TextureFormat::R16Uint } else { wgpu::TextureFormat::R8Uint };
        let flag = |b: bool| if b { 1.0 } else { 0.0 };
        let consts = [("ten_bit", flag(ten)), ("rgb_planes", flag(planes == Planes::Gbrp10le)), ("bt2020", flag(bt2020)), ("half_height", flag(planes == Planes::Yuv420p))];
        let y_pipe = pipe(&yuv_layout, "y_fs", &[texel], &consts[..3]);
        let c_pipe = pipe(&yuv_layout, "c_fs", &[texel, texel], &consts);
        let sizes = planes.sizes(size);
        let used = wgpu::TextureUsages::RENDER_ATTACHMENT | wgpu::TextureUsages::COPY_SRC;
        let textures = [0, 1, 2].map(|i| texture(["Y", "Cb", "Cr"][i], sizes[i], texel, used));
        let views = [0, 1, 2].map(|i| textures[i].create_view(&Default::default()));
        let mut rows = [(0u64, 0u32); 3];
        let mut at = 0u64;
        for (i, &(pw, ph)) in sizes.iter().enumerate() {
            let row = (pw * planes.sample_bytes()).next_multiple_of(wgpu::COPY_BYTES_PER_ROW_ALIGNMENT);
            rows[i] = (at, row);
            at += row as u64 * ph as u64;
        }
        let alpha = alpha.then(|| {
            let t = texture("A", size, wgpu::TextureFormat::R16Uint, used);
            let v = t.create_view(&Default::default());
            let row = (size.0 * 2).next_multiple_of(wgpu::COPY_BYTES_PER_ROW_ALIGNMENT);
            let place = (at, row);
            at += row as u64 * size.1 as u64;
            (t, v, pipe(&yuv_layout, "a_fs", &[wgpu::TextureFormat::R16Uint], &[]), place)
        });
        let buffer = d.create_buffer(&wgpu::BufferDescriptor {
            label: Some("readout"),
            size: at,
            usage: wgpu::BufferUsages::COPY_DST | wgpu::BufferUsages::MAP_READ,
            mapped_at_creation: false,
        });
        Ok(Readout { size, planes, place_bind, shrink, place, rgb_view, yuv_bind, y_pipe, c_pipe, textures, views, rows, buffer, alpha })
    }

    /// Bytes a frame (its alpha plane left out: `alpha_bytes`).
    pub fn frame_bytes(&self) -> usize {
        self.planes.frame_bytes(self.size)
    }

    /// Bytes of a frame's alpha plane, after the others: 0 without one.
    pub fn alpha_bytes(&self) -> usize {
        if self.alpha.is_some() { (self.size.0 * self.size.1 * 2) as usize } else { 0 }
    }

    /// The compositor's canvas as it is now, placed and converted, into `out` (cleared
    /// first): the planes back to back, rows unpadded. Waits for the GPU.
    pub fn read(&self, comp: &Compositor, out: &mut Vec<u8>) -> Result<()> {
        let gpu = comp.gpu();
        let mut enc = gpu.device.create_command_encoder(&wgpu::CommandEncoderDescriptor { label: Some("readout") });
        let mut pass = |label, targets: &[Option<wgpu::RenderPassColorAttachment>], pipe: &wgpu::RenderPipeline, bind: &wgpu::BindGroup| {
            let mut p = enc.begin_render_pass(&wgpu::RenderPassDescriptor {
                label: Some(label),
                color_attachments: targets,
                depth_stencil_attachment: None,
                timestamp_writes: None,
                occlusion_query_set: None,
                multiview_mask: None,
            });
            p.set_pipeline(pipe);
            p.set_bind_group(0, bind, &[]);
            p.draw(0..3, 0..1);
        };
        if let Some((pipe, bind, view)) = &self.shrink {
            pass("shrink", &[attach(view)], pipe, bind);
        }
        pass("place", &[attach(&self.rgb_view)], &self.place, &self.place_bind);
        pass("Y", &[attach(&self.views[0])], &self.y_pipe, &self.yuv_bind);
        pass("CbCr", &[attach(&self.views[1]), attach(&self.views[2])], &self.c_pipe, &self.yuv_bind);
        if let Some((_, view, pipe, _)) = &self.alpha {
            pass("A", &[attach(view)], pipe, &self.yuv_bind);
        }
        let sizes = self.planes.sizes(self.size);
        for ((texture, &(offset, row)), &(w, h)) in self.textures.iter().zip(&self.rows).zip(&sizes) {
            enc.copy_texture_to_buffer(
                wgpu::TexelCopyTextureInfo { texture, mip_level: 0, origin: wgpu::Origin3d::ZERO, aspect: wgpu::TextureAspect::All },
                wgpu::TexelCopyBufferInfo { buffer: &self.buffer, layout: wgpu::TexelCopyBufferLayout { offset, bytes_per_row: Some(row), rows_per_image: Some(h) } },
                wgpu::Extent3d { width: w, height: h, depth_or_array_layers: 1 },
            );
        }
        if let Some((texture, _, _, (offset, row))) = &self.alpha {
            enc.copy_texture_to_buffer(
                wgpu::TexelCopyTextureInfo { texture, mip_level: 0, origin: wgpu::Origin3d::ZERO, aspect: wgpu::TextureAspect::All },
                wgpu::TexelCopyBufferInfo { buffer: &self.buffer, layout: wgpu::TexelCopyBufferLayout { offset: *offset, bytes_per_row: Some(*row), rows_per_image: Some(self.size.1) } },
                wgpu::Extent3d { width: self.size.0, height: self.size.1, depth_or_array_layers: 1 },
            );
        }
        gpu.queue.submit([enc.finish()]);
        let (tx, rx) = std::sync::mpsc::channel();
        self.buffer.slice(..).map_async(wgpu::MapMode::Read, move |r| {
            let _ = tx.send(r);
        });
        // wgpu panics on polling a lost device.
        anyhow::ensure!(!gpu.lost(), "the GPU device was lost");
        gpu.device.poll(wgpu::PollType::Wait { submission_index: None, timeout: None })?;
        rx.recv()??;
        out.clear();
        {
            let data = self.buffer.slice(..).get_mapped_range().map_err(|e| anyhow::anyhow!("mapping the readout: {e:?}"))?;
            for (&(offset, row), &(w, h)) in self.rows.iter().zip(&sizes) {
                let line = (w * self.planes.sample_bytes()) as usize;
                for r in 0..h as usize {
                    let at = offset as usize + r * row as usize;
                    out.extend_from_slice(&data[at..at + line]);
                }
            }
            if let Some((_, _, _, (offset, row))) = &self.alpha {
                let line = (self.size.0 * 2) as usize;
                for r in 0..self.size.1 as usize {
                    let at = *offset as usize + r * *row as usize;
                    out.extend_from_slice(&data[at..at + line]);
                }
            }
        }
        self.buffer.unmap();
        Ok(())
    }
}

fn attach(view: &wgpu::TextureView) -> Option<wgpu::RenderPassColorAttachment<'_>> {
    Some(wgpu::RenderPassColorAttachment {
        view,
        depth_slice: None,
        resolve_target: None,
        ops: wgpu::Operations { load: wgpu::LoadOp::Clear(wgpu::Color::BLACK), store: wgpu::StoreOp::Store },
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn crops_move_from_edge_to_edge() {
        // A 16:9 canvas into 9:16: filled, it is 3413 wide over 1080, overflowing 2333.
        let r = |o| Reframe::Crop(o).rect((1920, 1080), (1080, 1920));
        assert!((r(0.0)[0] + 1166.67).abs() < 0.1);
        assert_eq!(r(-1.0)[0], 0.0);
        assert!((r(1.0)[0] + r(1.0)[2] - 1080.0).abs() < 0.01);
        assert!(Reframe::parse("crop", 1.5).is_err());
        assert_eq!(Planes::Yuv420p.frame_bytes((1920, 1080)), 1920 * 1080 * 3 / 2);
        assert_eq!(Planes::Yuv422p10le.frame_bytes((1920, 1080)), 1920 * 1080 * 4);
    }

    /// A flat 4:2:2 8-bit layer of (Y, Cb, Cr) on a `canvas`, composited.
    fn flat(canvas: (u32, u32), ycc: [u8; 3]) -> Compositor {
        use media::frame::{ColorInfo, FrameDescriptor, PixelFormat};
        let (_turn, gpu) = crate::gpu::test_gpu();
        let gpu = std::sync::Arc::new(gpu);
        let desc = FrameDescriptor { width: canvas.0, height: canvas.1, format: PixelFormat::Yuv422p8, color: ColorInfo::REC709 };
        let mut comp = Compositor::new(gpu, canvas, crate::WorkingSpace::Half).unwrap();
        comp.set_layers(&[crate::LayerSpec::plain(desc, Placement::Fit)]).unwrap();
        let px = (canvas.0 * canvas.1) as usize;
        let mut data = vec![ycc[0]; px];
        data.extend(std::iter::repeat_n(ycc[1], px / 2));
        data.extend(std::iter::repeat_n(ycc[2], px / 2));
        comp.upload(0, (1, 0), &desc, &data).unwrap();
        comp.composite();
        comp
    }

    /// Plane `i`'s sample at (x, y) in a frame read out `size` as `planes`.
    fn sample(out: &[u8], planes: Planes, size: (u32, u32), i: usize, (x, y): (u32, u32)) -> u32 {
        let sizes = planes.sizes(size);
        let b = planes.sample_bytes() as usize;
        let start: usize = sizes[..i].iter().map(|&(w, h)| (w * h) as usize * b).sum();
        let at = start + ((y * sizes[i].0 + x) as usize) * b;
        if b == 2 { u16::from_le_bytes([out[at], out[at + 1]]) as u32 } else { out[at] as u32 }
    }

    #[test]
    fn code_values_come_back_as_they_went_in() {
        let comp = flat((64, 36), [180, 100, 160]);
        let mut out = Vec::new();
        for (planes, scale) in [(Planes::Yuv422p, 1), (Planes::Yuv420p, 1), (Planes::Yuv422p10le, 4)] {
            let r = Readout::new(&comp, (64, 36), planes, Reframe::Crop(0.0)).unwrap();
            r.read(&comp, &mut out).unwrap();
            assert_eq!(out.len(), planes.frame_bytes((64, 36)));
            let got = [0, 1, 2].map(|i| sample(&out, planes, (64, 36), i, (5, 7)));
            // 8 bits exactly; 10 bits within one code of four times the 8-bit value.
            for (g, want) in got.iter().zip([180, 100, 160]) {
                assert!((*g as i64 - want * scale).abs() <= (scale > 1) as i64, "{planes:?}: {got:?}");
            }
        }
    }

    #[test]
    fn reframes_fit_with_bars_or_over_the_fill() {
        // 16:9 into 9:16: the canvas is 36x20 in the middle of 36x64, bars above and below.
        let comp = flat((64, 36), [180, 100, 160]);
        let mut out = Vec::new();
        let size = (36, 64);
        let r = Readout::new(&comp, size, Planes::Yuv422p, Reframe::Fit).unwrap();
        r.read(&comp, &mut out).unwrap();
        assert_eq!([0, 1, 2].map(|i| sample(&out, Planes::Yuv422p, size, i, (4, 2))), [16, 128, 128], "a bar is black");
        assert_eq!(sample(&out, Planes::Yuv422p, size, 0, (18, 32)), 180, "the picture is in the middle");
        let r = Readout::new(&comp, size, Planes::Yuv422p, Reframe::Blur).unwrap();
        r.read(&comp, &mut out).unwrap();
        // A flat picture's blur is the same flat color.
        assert_eq!([0, 1, 2].map(|i| sample(&out, Planes::Yuv422p, size, i, (4, 2))), [180, 100, 160], "the fill is the picture blurred");
    }
}
