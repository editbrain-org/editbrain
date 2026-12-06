//! Images the engine composites a monitor's picture into and shares with a viewer in
//! another process, on Windows (docs/shared-display.md, route B; the protocol is
//! crate `frameshare`).
//!
//! Each image is a D3D11 texture, made by a D3D11 device on the Vulkan GPU (`D3d`, found by
//! the adapter's LUID) and shared by NT handle, imported into the engine's Vulkan (a
//! dedicated allocation of D3D11_TEXTURE memory) and handed to wgpu as a texture to draw
//! into. A pool's sync is one D3D11 fence, shared the same way and imported as a Vulkan
//! timeline semaphore: each frame's submission signals it with the frame's value
//! (`SharedPool::signal_next_submit`), and the viewer's D3D11 waits for that value before
//! reading the image. The image is released to VK_QUEUE_FAMILY_EXTERNAL in GENERAL layout in
//! the same submission (`SharedImage::release`), as Linux's are.
//!
//! The viewer gets fresh handles for each pool (`export`, `export_fence`), which the engine
//! gives to its process; the textures and fence live on by their own references until the
//! pool is let go of. D3D11 destroys what was released only when its context is flushed, so
//! a pool's drop ends with a flush (W0: otherwise three handles a pool stayed).

use std::os::windows::io::{FromRawHandle, OwnedHandle};

use anyhow::{Context, Result, anyhow, bail};
use ash::vk;
use windows::Win32::Foundation::{CloseHandle, GENERIC_ALL, HANDLE, LUID};
use windows::Win32::Graphics::Direct3D::D3D_DRIVER_TYPE_UNKNOWN;
use windows::Win32::Graphics::Direct3D11::{
    D3D11_BIND_RENDER_TARGET, D3D11_BIND_SHADER_RESOURCE, D3D11_BIND_UNORDERED_ACCESS, D3D11_CREATE_DEVICE_FLAG, D3D11_FENCE_FLAG_SHARED, D3D11_RESOURCE_MISC_SHARED,
    D3D11_RESOURCE_MISC_SHARED_NTHANDLE, D3D11_SDK_VERSION, D3D11_TEXTURE2D_DESC, D3D11_USAGE_DEFAULT, D3D11CreateDevice, ID3D11Device5, ID3D11DeviceContext, ID3D11Fence, ID3D11Texture2D,
};
use windows::Win32::Graphics::Dxgi::Common::{DXGI_FORMAT_R8G8B8A8_UNORM, DXGI_SAMPLE_DESC};
use windows::Win32::Graphics::Dxgi::{CreateDXGIFactory2, DXGI_CREATE_FACTORY_FLAGS, DXGI_SHARED_RESOURCE_READ, DXGI_SHARED_RESOURCE_WRITE, IDXGIAdapter, IDXGIFactory4, IDXGIResource1};
use windows::core::Interface;

use crate::Gpu;

/// The format shared: display-encoded 8-bit RGBA, as on Linux.
pub const FORMAT: wgpu::TextureFormat = wgpu::TextureFormat::Rgba8Unorm;

fn vulkan(gpu: &Gpu) -> Result<impl std::ops::Deref<Target = wgpu::hal::vulkan::Device> + '_> {
    // SAFETY: only the raw handles are read, and nothing is destroyed through them.
    unsafe { gpu.device.as_hal::<wgpu::hal::api::Vulkan>() }.ok_or_else(|| anyhow!("the GPU device is not Vulkan"))
}

/// The GPU's LUID, which the viewer opens its D3D11 device on: memory is shared only
/// within one GPU.
pub fn device_luid(gpu: &Gpu) -> Result<u64> {
    let hal = vulkan(gpu)?;
    let mut id = vk::PhysicalDeviceIDProperties::default();
    let mut p2 = vk::PhysicalDeviceProperties2::default().push_next(&mut id);
    // SAFETY: a query on the device's own physical device.
    unsafe { hal.shared_instance().raw_instance().get_physical_device_properties2(hal.raw_physical_device(), &mut p2) };
    if id.device_luid_valid == 0 {
        bail!("the Vulkan GPU has no LUID, so no D3D11 device can be found on it");
    }
    Ok(u64::from_le_bytes(id.device_luid))
}

/// The LUID as frameshare's Pool carries it: in the first 8 bytes of its `uuid`.
pub fn luid_bytes(luid: u64) -> [u8; 16] {
    let mut b = [0u8; 16];
    b[..8].copy_from_slice(&luid.to_le_bytes());
    b
}

/// A D3D11 device on the Vulkan GPU, which makes the shared textures and fences. Made again
/// with the Vulkan device (after a lost one, `SharedOut::again`).
pub struct D3d {
    device: ID3D11Device5,
    ctx: ID3D11DeviceContext,
    pub luid: u64,
}

impl D3d {
    /// The D3D11 device on `gpu`'s adapter, by its LUID.
    pub fn on(gpu: &Gpu) -> Result<D3d> {
        anyhow::ensure!(gpu.semaphores, "the GPU's Vulkan can't import D3D11 textures and fences (no VK_KHR_external_memory_win32 or _semaphore_win32)");
        let luid = device_luid(gpu)?;
        // SAFETY: plain DXGI and D3D11 creation; every result is checked.
        let device = unsafe {
            let factory: IDXGIFactory4 = CreateDXGIFactory2(DXGI_CREATE_FACTORY_FLAGS(0)).context("DXGI")?;
            let adapter: IDXGIAdapter = factory.EnumAdapterByLuid(LUID { LowPart: luid as u32, HighPart: (luid >> 32) as i32 }).context("the Vulkan GPU's adapter in DXGI")?;
            let mut dev = None;
            D3D11CreateDevice(&adapter, D3D_DRIVER_TYPE_UNKNOWN, Default::default(), D3D11_CREATE_DEVICE_FLAG(0), None, D3D11_SDK_VERSION, Some(&mut dev), None, None).context("a D3D11 device")?;
            dev.ok_or_else(|| anyhow!("no D3D11 device"))?.cast::<ID3D11Device5>().context("D3D11.4 (shared fences)")?
        };
        // SAFETY: the device's own immediate context.
        let ctx = unsafe { device.GetImmediateContext()? };
        Ok(D3d { device, ctx, luid })
    }
}

/// One image of a pool: a D3D11 texture, drawn into through Vulkan.
pub struct SharedImage {
    pub texture: wgpu::Texture,
    d3d: ID3D11Texture2D,
    /// The Vulkan allocation's size (for the viewer's status, as Linux's).
    pub bytes: u64,
}

impl SharedImage {
    /// A new NT handle of the image's texture, for the viewer (who owns it once given).
    pub fn export(&self) -> Result<OwnedHandle> {
        // SAFETY: the texture is alive and was made shareable by NT handle.
        let h = unsafe { self.d3d.cast::<IDXGIResource1>()?.CreateSharedHandle(None, DXGI_SHARED_RESOURCE_READ.0 | DXGI_SHARED_RESOURCE_WRITE.0, None)? };
        // SAFETY: a new handle, ours.
        Ok(unsafe { OwnedHandle::from_raw_handle(h.0) })
    }

    pub fn size(&self) -> (u32, u32) {
        (self.texture.width(), self.texture.height())
    }

    /// Commands releasing the image to the outside world (VK_QUEUE_FAMILY_EXTERNAL),
    /// GENERAL as `finish` left it: submitted after the frame's, the fence signaled with it
    /// (`SharedPool::signal_next_submit`). An encoder of its own: wgpu can't mix raw
    /// commands with its own in one.
    pub fn release(&self, gpu: &Gpu) -> Result<wgpu::CommandBuffer> {
        let (family, raw) = {
            let d = vulkan(gpu)?;
            (d.queue_family_index(), d.raw_device().clone())
        };
        // SAFETY: the texture's own image handle, which it keeps.
        let image = unsafe { self.texture.as_hal::<wgpu::hal::api::Vulkan>() }.map(|t| unsafe { t.raw_handle() }).ok_or_else(|| anyhow!("the shared image is not Vulkan"))?;
        let mut enc = gpu.device.create_command_encoder(&wgpu::CommandEncoderDescriptor { label: Some("shared frame released") });
        let barrier = vk::ImageMemoryBarrier::default()
            .src_access_mask(vk::AccessFlags::MEMORY_WRITE)
            .dst_access_mask(vk::AccessFlags::empty())
            .old_layout(vk::ImageLayout::GENERAL)
            .new_layout(vk::ImageLayout::GENERAL)
            .src_queue_family_index(family)
            .dst_queue_family_index(vk::QUEUE_FAMILY_EXTERNAL)
            .image(image)
            .subresource_range(vk::ImageSubresourceRange { aspect_mask: vk::ImageAspectFlags::COLOR, base_mip_level: 0, level_count: 1, base_array_layer: 0, layer_count: 1 });
        // SAFETY: the callback records one barrier into the encoder's open command buffer,
        // touching nothing wgpu tracks (the image's layout stays GENERAL).
        let recorded = unsafe {
            enc.as_hal_mut::<wgpu::hal::api::Vulkan, _, _>(|e| {
                e.map(|e| {
                    raw.cmd_pipeline_barrier(e.raw_handle(), vk::PipelineStageFlags::ALL_COMMANDS, vk::PipelineStageFlags::BOTTOM_OF_PIPE, vk::DependencyFlags::empty(), &[], &[], &[barrier]);
                })
                .is_some()
            })
        };
        if !recorded {
            bail!("no Vulkan command buffer to release the shared image in");
        }
        Ok(enc.finish())
    }
}

/// A pool of shared images and their one fence.
pub struct SharedPool {
    pub images: Vec<SharedImage>,
    fence: Option<ID3D11Fence>,
    /// The fence imported: signaled with each frame's value. Destroyed with the pool: its
    /// last signal must have finished by then (the engine drops a pool only after its last
    /// frame).
    semaphore: vk::Semaphore,
    raw: ash::Device,
    ctx: ID3D11DeviceContext,
}

impl Drop for SharedPool {
    fn drop(&mut self) {
        // SAFETY: made on this device, which the textures keep alive; no submission
        // signaling it is still pending (see `semaphore`).
        unsafe { self.raw.destroy_semaphore(self.semaphore, None) };
        self.images.clear();
        self.fence = None;
        // D3D11 destroys the released textures and fence only now.
        // SAFETY: the D3D11 device's own context; the engine's D3D11 device does nothing
        // else with it.
        unsafe { self.ctx.Flush() };
    }
}

/// An NT handle we made and only lend to an import: closed once done with.
struct Lent(HANDLE);

impl Drop for Lent {
    fn drop(&mut self) {
        // SAFETY: a handle of ours, closed once.
        let _ = unsafe { CloseHandle(self.0) };
    }
}

impl SharedPool {
    /// `count` images of `(w, h)` and a fence, made by `d3d` and imported into `gpu`.
    pub fn new(gpu: &Gpu, d3d: &D3d, (w, h): (u32, u32), count: u32) -> Result<SharedPool> {
        let (w, h) = (w.max(1), h.max(1));
        let images = (0..count).map(|_| image(gpu, d3d, (w, h))).collect::<Result<Vec<_>>>()?;
        // The fence: D3D11's, shared, imported into Vulkan as a timeline semaphore.
        // SAFETY: plain D3D11 creation; the handle is lent to the import and closed.
        let (fence, lent) = unsafe {
            let mut f: Option<ID3D11Fence> = None;
            d3d.device.CreateFence(0, D3D11_FENCE_FLAG_SHARED, &mut f).context("a shared D3D11 fence")?;
            let f = f.ok_or_else(|| anyhow!("no fence"))?;
            let h = f.CreateSharedHandle(None, GENERIC_ALL.0, None)?;
            (f, Lent(h))
        };
        let hal = vulkan(gpu)?;
        let raw = hal.raw_device().clone();
        let sem_win32 = ash::khr::external_semaphore_win32::Device::new(hal.shared_instance().raw_instance(), &raw);
        // SAFETY: plain creation and import on the device; the semaphore is destroyed if
        // the import fails.
        let semaphore = unsafe {
            let mut ty = vk::SemaphoreTypeCreateInfo::default().semaphore_type(vk::SemaphoreType::TIMELINE).initial_value(0);
            let s = raw.create_semaphore(&vk::SemaphoreCreateInfo::default().push_next(&mut ty), None)?;
            let import = vk::ImportSemaphoreWin32HandleInfoKHR::default().semaphore(s).handle_type(vk::ExternalSemaphoreHandleTypeFlags::D3D12_FENCE).handle(lent.0.0 as isize);
            if let Err(e) = sem_win32.import_semaphore_win32_handle(&import) {
                raw.destroy_semaphore(s, None);
                bail!("importing the D3D11 fence into Vulkan: {e}");
            }
            s
        };
        drop(lent);
        Ok(SharedPool { images, fence: Some(fence), semaphore, raw, ctx: d3d.ctx.clone() })
    }

    /// A new NT handle of the pool's fence, for the viewer (who owns it once given).
    pub fn export_fence(&self) -> Result<OwnedHandle> {
        let f = self.fence.as_ref().ok_or_else(|| anyhow!("the pool's fence is gone"))?;
        // SAFETY: the fence is alive and was made shared.
        let h = unsafe { f.CreateSharedHandle(None, GENERIC_ALL.0, None)? };
        // SAFETY: a new handle, ours.
        Ok(unsafe { OwnedHandle::from_raw_handle(h.0) })
    }

    /// Have the queue's next submission (the one carrying an image's `release`) signal the
    /// fence with `value`. True if it will.
    pub fn signal_next_submit(&self, gpu: &Gpu, value: u64) -> bool {
        // SAFETY: the queue's own hal object; the semaphore is alive.
        match unsafe { gpu.queue.as_hal::<wgpu::hal::api::Vulkan>() } {
            Some(q) => {
                q.add_signal_semaphore(self.semaphore, Some(value));
                true
            }
            None => false,
        }
    }

    /// After the submission meant to signal it: true if it was left unsignaled (taken
    /// back, so a later submission doesn't signal an old value).
    pub fn signal_left(&self, gpu: &Gpu) -> bool {
        // SAFETY: as `signal_next_submit`.
        unsafe { gpu.queue.as_hal::<wgpu::hal::api::Vulkan>() }.is_some_and(|q| q.remove_signal_semaphore(self.semaphore))
    }
}

/// One D3D11 texture, shared by NT handle, imported into Vulkan and wrapped for wgpu.
fn image(gpu: &Gpu, d3d: &D3d, (w, h): (u32, u32)) -> Result<SharedImage> {
    let desc = D3D11_TEXTURE2D_DESC {
        Width: w,
        Height: h,
        MipLevels: 1,
        ArraySize: 1,
        Format: DXGI_FORMAT_R8G8B8A8_UNORM,
        SampleDesc: DXGI_SAMPLE_DESC { Count: 1, Quality: 0 },
        Usage: D3D11_USAGE_DEFAULT,
        BindFlags: (D3D11_BIND_RENDER_TARGET.0 | D3D11_BIND_SHADER_RESOURCE.0 | D3D11_BIND_UNORDERED_ACCESS.0) as u32,
        CPUAccessFlags: 0,
        MiscFlags: (D3D11_RESOURCE_MISC_SHARED.0 | D3D11_RESOURCE_MISC_SHARED_NTHANDLE.0) as u32,
    };
    // SAFETY: plain D3D11 creation; the handle is lent to the import below and closed.
    let (tex, lent) = unsafe {
        let mut t = None;
        d3d.device.CreateTexture2D(&desc, None, Some(&mut t)).context("a shared D3D11 texture")?;
        let t = t.ok_or_else(|| anyhow!("no texture"))?;
        let h = t.cast::<IDXGIResource1>()?.CreateSharedHandle(None, DXGI_SHARED_RESOURCE_READ.0 | DXGI_SHARED_RESOURCE_WRITE.0, None)?;
        (t, Lent(h))
    };
    let hal = vulkan(gpu)?;
    let raw = hal.raw_device();
    let mem_win32 = ash::khr::external_memory_win32::Device::new(hal.shared_instance().raw_instance(), raw);
    let usage = vk::ImageUsageFlags::COLOR_ATTACHMENT | vk::ImageUsageFlags::TRANSFER_DST | vk::ImageUsageFlags::TRANSFER_SRC | vk::ImageUsageFlags::SAMPLED | vk::ImageUsageFlags::STORAGE;
    let ht = vk::ExternalMemoryHandleTypeFlags::D3D11_TEXTURE;
    let mut ext = vk::ExternalMemoryImageCreateInfo::default().handle_types(ht);
    let info = vk::ImageCreateInfo::default()
        .push_next(&mut ext)
        .image_type(vk::ImageType::TYPE_2D)
        .format(vk::Format::R8G8B8A8_UNORM)
        .extent(vk::Extent3D { width: w, height: h, depth: 1 })
        .mip_levels(1)
        .array_layers(1)
        .samples(vk::SampleCountFlags::TYPE_1)
        .tiling(vk::ImageTiling::OPTIMAL)
        .usage(usage)
        .sharing_mode(vk::SharingMode::EXCLUSIVE)
        .initial_layout(vk::ImageLayout::UNDEFINED);
    // SAFETY: plain object creation on the device; on any failure below what was made is
    // destroyed before returning. Importing a D3D11 texture's handle doesn't take it (the
    // Vulkan standard: the application keeps it), so it is closed after.
    let image = unsafe { raw.create_image(&info, None)? };
    let made = (|| -> Result<(vk::DeviceMemory, u64)> {
        let mut props = vk::MemoryWin32HandlePropertiesKHR::default();
        unsafe { mem_win32.get_memory_win32_handle_properties(ht, lent.0.0 as isize, &mut props)? };
        let reqs = unsafe { raw.get_image_memory_requirements(image) };
        let bits = reqs.memory_type_bits & props.memory_type_bits;
        let ty = (0..32).find(|i| bits & (1 << i) != 0).ok_or_else(|| anyhow!("no memory type for the D3D11 texture ({:#x} & {:#x})", reqs.memory_type_bits, props.memory_type_bits))?;
        let mut import = vk::ImportMemoryWin32HandleInfoKHR::default().handle_type(ht).handle(lent.0.0 as isize);
        let mut dedicated = vk::MemoryDedicatedAllocateInfo::default().image(image);
        let alloc = vk::MemoryAllocateInfo::default().allocation_size(reqs.size).memory_type_index(ty).push_next(&mut import).push_next(&mut dedicated);
        let mem = unsafe { raw.allocate_memory(&alloc, None) }.context("importing the D3D11 texture into Vulkan")?;
        if let Err(e) = unsafe { raw.bind_image_memory(image, mem, 0) } {
            unsafe { raw.free_memory(mem, None) };
            return Err(e.into());
        }
        Ok((mem, reqs.size))
    })();
    drop(lent);
    let (memory, bytes) = match made {
        Ok(m) => m,
        Err(e) => {
            unsafe { raw.destroy_image(image, None) };
            return Err(e);
        }
    };
    let size = wgpu::Extent3d { width: w, height: h, depth_or_array_layers: 1 };
    let hal_desc = wgpu::hal::TextureDescriptor {
        label: Some("shared frame"),
        size,
        mip_level_count: 1,
        sample_count: 1,
        dimension: wgpu::TextureDimension::D2,
        format: FORMAT,
        usage: wgpu::TextureUses::COLOR_TARGET | wgpu::TextureUses::COPY_DST | wgpu::TextureUses::COPY_SRC | wgpu::TextureUses::RESOURCE | wgpu::TextureUses::STORAGE_READ_WRITE,
        memory_flags: wgpu::hal::MemoryFlags::empty(),
        view_formats: vec![],
    };
    // SAFETY: the image was made to `hal_desc`; wgpu-hal owns it and its memory from here
    // (Dedicated), destroying both when the texture goes.
    let hal_tex = unsafe { hal.texture_from_raw(image, &hal_desc, None, wgpu::hal::vulkan::TextureMemory::Dedicated(memory)) };
    drop(hal);
    let wdesc = wgpu::TextureDescriptor {
        label: Some("shared frame"),
        size,
        mip_level_count: 1,
        sample_count: 1,
        dimension: wgpu::TextureDimension::D2,
        format: FORMAT,
        usage: wgpu::TextureUsages::RENDER_ATTACHMENT | wgpu::TextureUsages::COPY_DST | wgpu::TextureUsages::COPY_SRC | wgpu::TextureUsages::TEXTURE_BINDING | wgpu::TextureUsages::STORAGE_BINDING,
        view_formats: &[],
    };
    // SAFETY: made from this device's handle, to `wdesc`, not yet written.
    let texture = unsafe { gpu.device.create_texture_from_hal::<wgpu::hal::api::Vulkan>(hal_tex, &wdesc, wgpu::TextureUses::UNINITIALIZED) };
    Ok(SharedImage { texture, d3d: tex, bytes })
}

/// After a frame is drawn into `image`: leave it in GENERAL layout for the viewer.
pub fn finish(encoder: &mut wgpu::CommandEncoder, image: &SharedImage) {
    encoder.transition_resources(
        std::iter::empty(),
        std::iter::once(wgpu::wgt::TextureTransition { texture: &image.texture, selector: None, state: wgpu::TextureUses::STORAGE_READ_WRITE }),
    );
}

#[cfg(test)]
mod tests {
    use super::*;
    use windows::Win32::Graphics::Direct3D11::{D3D11_CPU_ACCESS_READ, D3D11_MAP_READ, D3D11_MAPPED_SUBRESOURCE, D3D11_USAGE_STAGING, ID3D11DeviceContext4};

    /// Drawn into through Vulkan, the fence signaled with the frame's value, and read back
    /// through D3D11 after waiting on that value: the picture is there. As Linux's
    /// `a_shared_image_is_made_drawn_into_and_exported`, the other side being D3D11.
    #[test]
    fn a_shared_image_is_made_drawn_into_and_exported() {
        let (_turn, gpu) = crate::gpu::test_gpu();
        let d3d = D3d::on(&gpu).unwrap();
        let pool = SharedPool::new(&gpu, &d3d, (640, 360), 3).unwrap();
        assert_eq!(pool.images.len(), 3);
        let img = &pool.images[1];
        assert_eq!(img.size(), (640, 360));
        assert!(img.bytes >= 640 * 360 * 4);
        let mut enc = gpu.device.create_command_encoder(&Default::default());
        {
            let view = img.texture.create_view(&Default::default());
            let _ = enc.begin_render_pass(&wgpu::RenderPassDescriptor {
                label: None,
                color_attachments: &[Some(wgpu::RenderPassColorAttachment { view: &view, depth_slice: None, resolve_target: None, ops: wgpu::Operations { load: wgpu::LoadOp::Clear(wgpu::Color::RED), store: wgpu::StoreOp::Store } })],
                ..Default::default()
            });
        }
        finish(&mut enc, img);
        let release = img.release(&gpu).unwrap();
        assert!(pool.signal_next_submit(&gpu, 7));
        gpu.queue.submit([enc.finish(), release]);
        assert!(!pool.signal_left(&gpu));
        // The D3D11 side: wait for the fence's 7, copy the texture somewhere it can be read.
        // SAFETY: plain D3D11 calls on objects of this test.
        unsafe {
            let ctx4: ID3D11DeviceContext4 = d3d.ctx.cast().unwrap();
            ctx4.Wait(pool.fence.as_ref().unwrap(), 7).unwrap();
            let mut desc = D3D11_TEXTURE2D_DESC::default();
            img.d3d.GetDesc(&mut desc);
            desc.Usage = D3D11_USAGE_STAGING;
            desc.BindFlags = 0;
            desc.MiscFlags = 0;
            desc.CPUAccessFlags = D3D11_CPU_ACCESS_READ.0 as u32;
            let mut staging = None;
            d3d.device.CreateTexture2D(&desc, None, Some(&mut staging)).unwrap();
            let staging = staging.unwrap();
            d3d.ctx.CopyResource(&staging, &img.d3d);
            let mut m = D3D11_MAPPED_SUBRESOURCE::default();
            d3d.ctx.Map(&staging, 0, D3D11_MAP_READ, 0, Some(&mut m)).unwrap();
            let px = std::slice::from_raw_parts(m.pData as *const u8, 4);
            assert_eq!(px, [255, 0, 0, 255]);
            d3d.ctx.Unmap(&staging, 0);
            assert!(pool.fence.as_ref().unwrap().GetCompletedValue() >= 7);
        }
        // Handles for a viewer: new ones each time.
        let (a, b) = (img.export().unwrap(), img.export().unwrap());
        use std::os::windows::io::AsRawHandle;
        assert_ne!(a.as_raw_handle(), b.as_raw_handle());
        let _fence = pool.export_fence().unwrap();
        assert_ne!(device_luid(&gpu).unwrap(), 0);
        assert_eq!(&luid_bytes(d3d.luid)[..8], &d3d.luid.to_le_bytes());
        gpu.device.poll(wgpu::PollType::wait_indefinitely()).unwrap();
    }

    /// Pools made and let go of leave no handles behind (the flush in the pool's drop).
    #[test]
    fn pools_let_go_of_leave_no_handles() {
        use windows::Win32::System::Threading::{GetCurrentProcess, GetProcessHandleCount};
        let count = || {
            let mut n = 0u32;
            // SAFETY: this process's pseudo-handle; n is written.
            unsafe { GetProcessHandleCount(GetCurrentProcess(), &mut n).unwrap() };
            n
        };
        let (_turn, gpu) = crate::gpu::test_gpu();
        let d3d = D3d::on(&gpu).unwrap();
        drop(SharedPool::new(&gpu, &d3d, (320, 180), 3).unwrap());
        gpu.device.poll(wgpu::PollType::wait_indefinitely()).unwrap();
        let before = count();
        for i in 0..20 {
            drop(SharedPool::new(&gpu, &d3d, if i % 2 == 0 { (320, 180) } else { (400, 224) }, 3).unwrap());
            gpu.device.poll(wgpu::PollType::wait_indefinitely()).unwrap();
        }
        let after = count();
        assert!(after <= before + 3, "handles {before} before 20 pools, {after} after");
    }
}
