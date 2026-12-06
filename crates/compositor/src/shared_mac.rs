//! Images the engine composites a monitor's picture into and shares with a viewer in
//! another process, on macOS (docs/shared-display.md, crate `frameshare`).
//!
//! Each is an IOSurface (BGRA, 8 bits a channel, display-encoded and untagged, as Linux's
//! and Windows' images are) with a Metal texture made on it, on wgpu's own Metal device, and
//! handed to wgpu as a texture to draw into. The viewer is given a Mach port of the surface
//! (`export`), from which it has the same surface, and shows it as a layer's contents: the
//! picture is read by the window server, never copied. The memory is kept until both sides
//! have let go, so the engine may drop an image the viewer still shows.
//!
//! No semaphore: the engine hands a frame over once its GPU work has finished (the handoff
//! thread's wait), and on Apple silicon the surface then holds it for every reader.

use anyhow::{Context, Result, anyhow, bail};
use objc2::rc::Retained;
use objc2::runtime::ProtocolObject;
use objc2_core_foundation::{CFDictionary, CFNumber, CFRetained, CFString, CFType};
use objc2_io_surface::{IOSurfaceRef, kIOSurfaceBytesPerElement, kIOSurfaceBytesPerRow, kIOSurfaceHeight, kIOSurfacePixelFormat, kIOSurfaceWidth};
use objc2_metal::{MTLDevice, MTLPixelFormat, MTLStorageMode, MTLTextureDescriptor, MTLTextureType, MTLTextureUsage};

use crate::Gpu;

/// The format shared: display-encoded 8-bit BGRA, the order Core Animation shows a surface in.
/// The compositor's last pass writes whichever order its target has.
pub const FORMAT: wgpu::TextureFormat = wgpu::TextureFormat::Bgra8Unorm;

/// The surface's pixel format, 'BGRA'.
const PIXEL_FORMAT: i32 = i32::from_be_bytes(*b"BGRA");

/// A send right to a surface's Mach port, given up when dropped unless sent on
/// (`into_raw`: the message moving it takes the right).
pub struct Port(u32);

impl Port {
    pub fn into_raw(self) -> u32 {
        let p = self.0;
        std::mem::forget(self);
        p
    }
}

impl Drop for Port {
    fn drop(&mut self) {
        // SAFETY: a send right this process holds, given up once.
        unsafe { mach2::mach_port::mach_port_deallocate(mach2::traps::mach_task_self(), self.0) };
    }
}

pub struct SharedImage {
    pub texture: wgpu::Texture,
    surface: Surface,
    pub bytes: u64,
}

/// An IOSurface, kept by the image. IOSurfaces may be used from any thread (IOSurface's
/// own documentation); objc2 leaves that for its user to say.
struct Surface(CFRetained<IOSurfaceRef>);

// SAFETY: IOSurfaceRef is thread-safe; only its thread-safe calls are made here.
unsafe impl Send for Surface {}
// SAFETY: as above.
unsafe impl Sync for Surface {}

/// wgpu's Metal device: the one every texture here is made on.
fn metal(gpu: &Gpu) -> Result<Retained<ProtocolObject<dyn MTLDevice>>> {
    // SAFETY: the device's own hal object, used only to read its Metal device.
    let hal = unsafe { gpu.device.as_hal::<wgpu::hal::api::Metal>() }.ok_or_else(|| anyhow!("the GPU is not on Metal"))?;
    Ok(hal.raw_device().clone())
}

/// The GPU's identity, for the viewer's status: its registry id in the first 8 bytes (a
/// Mac with Apple silicon has one GPU, and the window server shows a surface from any).
pub fn device_uuid(gpu: &Gpu) -> Result<[u8; 16]> {
    let mut uuid = [0u8; 16];
    uuid[..8].copy_from_slice(&metal(gpu)?.registryID().to_le_bytes());
    Ok(uuid)
}

/// An untagged BGRA surface of `w` by `h`, and its bytes a row.
fn surface_of(w: u32, h: u32) -> Result<(CFRetained<IOSurfaceRef>, usize)> {
    let row = (w as usize * 4).next_multiple_of(64);
    let num = |v: i64| CFNumber::new_i64(v);
    let keys: [&CFString; 5] = unsafe { [kIOSurfaceWidth, kIOSurfaceHeight, kIOSurfaceBytesPerElement, kIOSurfaceBytesPerRow, kIOSurfacePixelFormat] };
    let values = [num(w as i64), num(h as i64), num(4), num(row as i64), num(PIXEL_FORMAT as i64)];
    let values: Vec<&CFType> = values.iter().map(|v| v.as_ref()).collect();
    let props = CFDictionary::<CFString, CFType>::from_slices(&keys, &values);
    // SAFETY: a dictionary of the keys IOSurfaceCreate takes, each with a number.
    let surface = unsafe { IOSurfaceRef::new(props.as_opaque()) }.ok_or_else(|| anyhow!("no {w}x{h} IOSurface"))?;
    Ok((surface, row))
}

/// A shared surface written on the CPU, with no texture: a scope's picture, which the
/// engine paints on the processor (engine/src/scope.rs). Handed to a viewer as an image is.
pub struct PlainSurface {
    surface: Surface,
    size: (u32, u32),
    row: usize,
}

impl PlainSurface {
    pub fn new((w, h): (u32, u32)) -> Result<PlainSurface> {
        let (surface, row) = surface_of(w, h)?;
        Ok(PlainSurface { surface: Surface(surface), size: (w, h), row })
    }

    pub fn size(&self) -> (u32, u32) {
        self.size
    }

    pub fn bytes(&self) -> u64 {
        (self.row * self.size.1 as usize) as u64
    }

    /// The whole picture written: `bgra`, 4 bytes a pixel, rows from the top.
    pub fn write(&self, bgra: &[u8]) -> Result<()> {
        let (w, h) = (self.size.0 as usize, self.size.1 as usize);
        anyhow::ensure!(bgra.len() == w * h * 4, "a picture of {} bytes for a {w}x{h} surface", bgra.len());
        // SAFETY: the surface locked for writing while its rows are copied into, each row
        // within its bytes-per-row, then unlocked.
        unsafe {
            if self.surface.0.lock(objc2_io_surface::IOSurfaceLockOptions::empty(), std::ptr::null_mut()) != 0 {
                bail!("the surface could not be locked");
            }
            let base = self.surface.0.base_address().as_ptr() as *mut u8;
            for y in 0..h {
                std::ptr::copy_nonoverlapping(bgra.as_ptr().add(y * w * 4), base.add(y * self.row), w * 4);
            }
            self.surface.0.unlock(objc2_io_surface::IOSurfaceLockOptions::empty(), std::ptr::null_mut());
        }
        Ok(())
    }

    /// A send right to the surface's Mach port, for the viewer.
    pub fn export(&self) -> Result<Port> {
        match self.surface.0.create_mach_port() {
            0 => bail!("no Mach port for the scope's surface"),
            p => Ok(Port(p)),
        }
    }
}

impl SharedImage {
    pub fn new(gpu: &Gpu, (w, h): (u32, u32)) -> Result<SharedImage> {
        let device = metal(gpu)?;
        let (surface, row) = surface_of(w, h)?;

        // SAFETY: a descriptor made and set here, then read by the device.
        let desc = unsafe { MTLTextureDescriptor::texture2DDescriptorWithPixelFormat_width_height_mipmapped(MTLPixelFormat::BGRA8Unorm, w as usize, h as usize, false) };
        desc.setUsage(MTLTextureUsage::RenderTarget | MTLTextureUsage::ShaderRead);
        desc.setStorageMode(MTLStorageMode::Shared);
        let raw = device.newTextureWithDescriptor_iosurface_plane(&desc, &surface, 0).context("a Metal texture on the IOSurface")?;
        // SAFETY: a 2D texture of `FORMAT`, one layer and one level, of the size given, made
        // on wgpu's own device; wgpu keeps it (and with it the surface) while it is used.
        let hal = unsafe {
            wgpu::hal::metal::Device::texture_from_raw(raw, FORMAT, MTLTextureType::Type2D, 1, 1, wgpu::hal::CopyExtent { width: w, height: h, depth: 1 }, None)
        };
        let texture = unsafe {
            gpu.device.create_texture_from_hal::<wgpu::hal::api::Metal>(
                hal,
                &wgpu::TextureDescriptor {
                    label: Some("shared image"),
                    size: wgpu::Extent3d { width: w, height: h, depth_or_array_layers: 1 },
                    mip_level_count: 1,
                    sample_count: 1,
                    dimension: wgpu::TextureDimension::D2,
                    format: FORMAT,
                    usage: wgpu::TextureUsages::RENDER_ATTACHMENT | wgpu::TextureUsages::TEXTURE_BINDING,
                    view_formats: &[],
                },
                wgpu::TextureUses::UNINITIALIZED,
            )
        };
        Ok(SharedImage { texture, bytes: (row * h as usize) as u64, surface: Surface(surface) })
    }

    pub fn surface(&self) -> &IOSurfaceRef {
        &self.surface.0
    }

    /// A send right to the surface's Mach port, for the viewer.
    pub fn export(&self, _gpu: &Gpu) -> Result<Port> {
        match self.surface.0.create_mach_port() {
            0 => bail!("no Mach port for the shared image's surface"),
            p => Ok(Port(p)),
        }
    }

    pub fn size(&self) -> (u32, u32) {
        (self.texture.width(), self.texture.height())
    }

    /// Frames are handed over without a semaphore on macOS (see the top).
    pub fn syncs(&self) -> bool {
        false
    }

    /// Whether the window server still shows it, or a viewer still holds it on screen.
    pub fn in_use(&self) -> bool {
        self.surface.0.is_in_use()
    }

    /// A frame's release to another reader, as Linux's semaphores hand frames over: none on
    /// macOS, where `syncs` is false and nothing asks for it.
    pub fn release(&self, _gpu: &Gpu) -> Result<wgpu::CommandBuffer> {
        bail!("frames are handed over without a semaphore on macOS")
    }

    /// No semaphore to signal (see `release`).
    pub fn signal_next_submit(&self, _gpu: &Gpu) -> bool {
        false
    }

    /// No semaphore left unsignaled (see `release`).
    pub fn signal_left(&self, _gpu: &Gpu) -> bool {
        false
    }
}

/// After a frame is drawn into `image`: nothing to do on Metal, whose texture needs no
/// layout for another reader.
pub fn finish(_encoder: &mut wgpu::CommandEncoder, _image: &SharedImage) {}

#[cfg(test)]
mod tests {
    use super::*;
    use objc2_io_surface::IOSurfaceLockOptions;

    /// A shared image drawn into by wgpu holds what was drawn in its surface, and its Mach
    /// port gives back the same surface.
    #[test]
    fn a_shared_image_is_its_surface() {
        let (_turn, gpu) = crate::gpu::test_gpu();
        let img = SharedImage::new(&gpu, (64, 32)).unwrap();
        assert_eq!(img.size(), (64, 32));
        let mut enc = gpu.device.create_command_encoder(&wgpu::CommandEncoderDescriptor::default());
        {
            let view = img.texture.create_view(&wgpu::TextureViewDescriptor::default());
            let _pass = enc.begin_render_pass(&wgpu::RenderPassDescriptor {
                label: None,
                color_attachments: &[Some(wgpu::RenderPassColorAttachment {
                    view: &view,
                    depth_slice: None,
                    resolve_target: None,
                    ops: wgpu::Operations { load: wgpu::LoadOp::Clear(wgpu::Color { r: 1.0, g: 0.5, b: 0.0, a: 1.0 }), store: wgpu::StoreOp::Store },
                })],
                ..Default::default()
            });
        }
        finish(&mut enc, &img);
        gpu.queue.submit([enc.finish()]);
        gpu.device.poll(wgpu::PollType::Wait { submission_index: None, timeout: None }).unwrap();

        let port = img.export(&gpu).unwrap();
        let back = IOSurfaceRef::lookup_from_mach_port(port.0).expect("the surface from its port");
        drop(port);
        assert_eq!(back.id(), img.surface().id(), "the same surface");
        unsafe { back.lock(IOSurfaceLockOptions::ReadOnly, std::ptr::null_mut()) };
        let px = unsafe { std::slice::from_raw_parts(back.base_address().as_ptr() as *const u8, 4) }.to_vec();
        unsafe { back.unlock(IOSurfaceLockOptions::ReadOnly, std::ptr::null_mut()) };
        // B, G, R, A: 0.5 written as 127 or 128.
        assert_eq!((px[0], px[2], px[3]), (0, 255, 255), "{px:?}");
        assert!((127..=128).contains(&px[1]), "{px:?}");
    }

    /// A plain surface holds what was written, row by row, and its port gives back the
    /// same surface; a picture of another size is refused.
    #[test]
    fn a_plain_surface_holds_what_is_written() {
        let s = PlainSurface::new((33, 5)).unwrap();
        assert_eq!(s.size(), (33, 5));
        let px: Vec<u8> = (0..33 * 5 * 4).map(|i| (i % 251) as u8).collect();
        s.write(&px).unwrap();
        assert!(s.write(&px[4..]).is_err(), "a picture of another size");
        let port = s.export().unwrap();
        let back = IOSurfaceRef::lookup_from_mach_port(port.0).expect("the surface from its port");
        drop(port);
        unsafe { back.lock(IOSurfaceLockOptions::ReadOnly, std::ptr::null_mut()) };
        let row = back.bytes_per_row();
        let all = unsafe { std::slice::from_raw_parts(back.base_address().as_ptr() as *const u8, row * 5) }.to_vec();
        unsafe { back.unlock(IOSurfaceLockOptions::ReadOnly, std::ptr::null_mut()) };
        for y in 0..5 {
            assert_eq!(&all[y * row..y * row + 33 * 4], &px[y * 33 * 4..(y + 1) * 33 * 4], "row {y}");
        }
    }
}
