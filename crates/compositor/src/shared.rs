//! Images the engine composites a monitor's picture into and shares with a viewer in
//! another process (docs/shared-display.md, crate `frameshare`).
//!
//! Each is a Vulkan image whose memory is made exportable (OPAQUE_FD, a dedicated
//! allocation), handed to wgpu as a texture to draw into, and exported as a file
//! descriptor for the viewer to import (GL_EXT_memory_object_fd). The driver keeps the
//! memory until both sides have let go, so the engine may drop an image the viewer
//! still shows. wgpu leaves it in GENERAL layout after each frame (`finish`), which the
//! viewer's GL reads without being told the layout.
//!
//! Handing a frame over, as the standard asks (where the device can export semaphores
//! and the viewer wait on them): the image is released to VK_QUEUE_FAMILY_EXTERNAL in
//! GENERAL layout and its semaphore signaled in the same submission (`release`,
//! `signal_next_submit`); the viewer's GL waits on the semaphore saying the layout
//! (GL_EXT_semaphore), which is GL's half of the transfer. A driver whose optimal tiling
//! compresses (AMD's DCC) needs this; NVIDIA's showed right without it. The way back has
//! no transfer: the next frame is drawn over the whole image, its old contents not
//! wanted, which the standard says to skip the transfer for, and the viewer has finished
//! with it in GL before it says so (the order the engine's next write needs).

use std::os::fd::{FromRawFd, OwnedFd};

use anyhow::{Result, anyhow};
use ash::vk;

use crate::Gpu;

/// The format shared: display-encoded 8-bit RGBA, as the swapchains were given.
pub const FORMAT: wgpu::TextureFormat = wgpu::TextureFormat::Rgba8Unorm;

pub struct SharedImage {
    pub texture: wgpu::Texture,
    /// Exported for the viewer; each `export` is a new descriptor of the same memory.
    memory: vk::DeviceMemory,
    pub bytes: u64,
    /// Signaled as each frame drawn into the image is handed over (OPAQUE_FD, binary),
    /// when the device can export semaphores. Destroyed with the image: its last signal
    /// must have finished by then (the engine drops a pool only after its last frame).
    ready: Option<vk::Semaphore>,
    raw: ash::Device,
}

impl Drop for SharedImage {
    fn drop(&mut self) {
        if let Some(s) = self.ready.take() {
            // SAFETY: made on this device, which the texture (dropped after this) keeps
            // alive; no submission signaling it is still pending (see `ready`).
            unsafe { self.raw.destroy_semaphore(s, None) };
        }
    }
}

fn vulkan(gpu: &Gpu) -> Result<impl std::ops::Deref<Target = wgpu::hal::vulkan::Device> + '_> {
    // SAFETY: only the raw handles are read, and nothing is destroyed through them.
    unsafe { gpu.device.as_hal::<wgpu::hal::api::Vulkan>() }.ok_or_else(|| anyhow!("the GPU device is not Vulkan"))
}

/// The GPU's identity, which the viewer checks its own against: memory is shared only
/// within one GPU.
pub fn device_uuid(gpu: &Gpu) -> Result<[u8; 16]> {
    let hal = vulkan(gpu)?;
    let mut id = vk::PhysicalDeviceIDProperties::default();
    let mut p2 = vk::PhysicalDeviceProperties2::default().push_next(&mut id);
    // SAFETY: a query on the device's own physical device.
    unsafe { hal.shared_instance().raw_instance().get_physical_device_properties2(hal.raw_physical_device(), &mut p2) };
    Ok(id.device_uuid)
}

impl SharedImage {
    pub fn new(gpu: &Gpu, (w, h): (u32, u32)) -> Result<SharedImage> {
        let hal = vulkan(gpu)?;
        let raw = hal.raw_device();
        let instance = hal.shared_instance().raw_instance();
        let usage = vk::ImageUsageFlags::COLOR_ATTACHMENT | vk::ImageUsageFlags::TRANSFER_DST | vk::ImageUsageFlags::TRANSFER_SRC | vk::ImageUsageFlags::SAMPLED | vk::ImageUsageFlags::STORAGE;
        // Whether the driver can export such an image's memory at all.
        {
            let mut ext_info = vk::PhysicalDeviceExternalImageFormatInfo::default().handle_type(vk::ExternalMemoryHandleTypeFlags::OPAQUE_FD);
            let fmt = vk::PhysicalDeviceImageFormatInfo2::default()
                .push_next(&mut ext_info)
                .format(vk::Format::R8G8B8A8_UNORM)
                .ty(vk::ImageType::TYPE_2D)
                .tiling(vk::ImageTiling::OPTIMAL)
                .usage(usage);
            let mut ext_props = vk::ExternalImageFormatProperties::default();
            let mut props = vk::ImageFormatProperties2::default().push_next(&mut ext_props);
            // SAFETY: a query on the device's own physical device.
            unsafe { instance.get_physical_device_image_format_properties2(hal.raw_physical_device(), &fmt, &mut props) }
                .map_err(|e| anyhow!("the GPU can't make a shared image ({e})"))?;
            if !ext_props.external_memory_properties.external_memory_features.contains(vk::ExternalMemoryFeatureFlags::EXPORTABLE) {
                return Err(anyhow!("the GPU can't share an image's memory with another process (no OPAQUE_FD export)"));
            }
        }
        let mut ext = vk::ExternalMemoryImageCreateInfo::default().handle_types(vk::ExternalMemoryHandleTypeFlags::OPAQUE_FD);
        let info = vk::ImageCreateInfo::default()
            .push_next(&mut ext)
            .image_type(vk::ImageType::TYPE_2D)
            .format(vk::Format::R8G8B8A8_UNORM)
            .extent(vk::Extent3D { width: w.max(1), height: h.max(1), depth: 1 })
            .mip_levels(1)
            .array_layers(1)
            .samples(vk::SampleCountFlags::TYPE_1)
            .tiling(vk::ImageTiling::OPTIMAL)
            .usage(usage)
            .sharing_mode(vk::SharingMode::EXCLUSIVE)
            .initial_layout(vk::ImageLayout::UNDEFINED);
        // SAFETY: plain object creation on the device; on any failure below what was made
        // is destroyed before returning.
        let image = unsafe { raw.create_image(&info, None)? };
        let made = (|| -> Result<(vk::DeviceMemory, u64)> {
            let reqs = unsafe { raw.get_image_memory_requirements(image) };
            let props = unsafe { instance.get_physical_device_memory_properties(hal.raw_physical_device()) };
            let ty = (0..props.memory_type_count)
                .find(|&i| reqs.memory_type_bits & (1 << i) != 0 && props.memory_types[i as usize].property_flags.contains(vk::MemoryPropertyFlags::DEVICE_LOCAL))
                .ok_or_else(|| anyhow!("no GPU memory for a shared image"))?;
            let mut dedicated = vk::MemoryDedicatedAllocateInfo::default().image(image);
            let mut export = vk::ExportMemoryAllocateInfo::default().handle_types(vk::ExternalMemoryHandleTypeFlags::OPAQUE_FD);
            let alloc = vk::MemoryAllocateInfo::default().allocation_size(reqs.size).memory_type_index(ty).push_next(&mut export).push_next(&mut dedicated);
            let mem = unsafe { raw.allocate_memory(&alloc, None)? };
            if let Err(e) = unsafe { raw.bind_image_memory(image, mem, 0) } {
                unsafe { raw.free_memory(mem, None) };
                return Err(e.into());
            }
            Ok((mem, reqs.size))
        })();
        let (memory, bytes) = match made {
            Ok(m) => m,
            Err(e) => {
                unsafe { raw.destroy_image(image, None) };
                return Err(e);
            }
        };
        let size = wgpu::Extent3d { width: w.max(1), height: h.max(1), depth_or_array_layers: 1 };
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
        // SAFETY: the image was made to `hal_desc`; wgpu-hal owns it and its memory from
        // here (Dedicated), destroying both when the texture goes.
        let hal_tex = unsafe { hal.texture_from_raw(image, &hal_desc, None, wgpu::hal::vulkan::TextureMemory::Dedicated(memory)) };
        drop(hal);
        let desc = wgpu::TextureDescriptor {
            label: Some("shared frame"),
            size,
            mip_level_count: 1,
            sample_count: 1,
            dimension: wgpu::TextureDimension::D2,
            format: FORMAT,
            usage: wgpu::TextureUsages::RENDER_ATTACHMENT | wgpu::TextureUsages::COPY_DST | wgpu::TextureUsages::COPY_SRC | wgpu::TextureUsages::TEXTURE_BINDING | wgpu::TextureUsages::STORAGE_BINDING,
            view_formats: &[],
        };
        // SAFETY: made from this device's handle, to `desc`, not yet written.
        let texture = unsafe { gpu.device.create_texture_from_hal::<wgpu::hal::api::Vulkan>(hal_tex, &desc, wgpu::TextureUses::UNINITIALIZED) };
        let hal = vulkan(gpu)?;
        let raw = hal.raw_device().clone();
        let ready = if gpu.semaphores {
            let mut export = vk::ExportSemaphoreCreateInfo::default().handle_types(vk::ExternalSemaphoreHandleTypeFlags::OPAQUE_FD);
            // SAFETY: plain object creation on the device.
            Some(unsafe { raw.create_semaphore(&vk::SemaphoreCreateInfo::default().push_next(&mut export), None)? })
        } else {
            None
        };
        Ok(SharedImage { texture, memory, bytes, ready, raw })
    }

    /// A file descriptor of the image's memory, for the viewer (who owns it then).
    pub fn export(&self, gpu: &Gpu) -> Result<OwnedFd> {
        let hal = vulkan(gpu)?;
        let fdf = ash::khr::external_memory_fd::Device::new(hal.shared_instance().raw_instance(), hal.raw_device());
        // SAFETY: the memory is alive (the texture holds it) and was made exportable.
        let fd = unsafe { fdf.get_memory_fd(&vk::MemoryGetFdInfoKHR::default().memory(self.memory).handle_type(vk::ExternalMemoryHandleTypeFlags::OPAQUE_FD))? };
        // SAFETY: a new descriptor, ours.
        Ok(unsafe { OwnedFd::from_raw_fd(fd) })
    }

    pub fn size(&self) -> (u32, u32) {
        (self.texture.width(), self.texture.height())
    }

    /// Whether frames are handed over with a semaphore (the device can export one).
    pub fn syncs(&self) -> bool {
        self.ready.is_some()
    }

    /// A file descriptor of the image's semaphore, for the viewer (who owns it then);
    /// None without one. OPAQUE_FD: the viewer's import refers to the same semaphore, so
    /// it is exported once and serves every frame.
    pub fn export_semaphore(&self, gpu: &Gpu) -> Result<Option<OwnedFd>> {
        let Some(sem) = self.ready else { return Ok(None) };
        let hal = vulkan(gpu)?;
        let f = ash::khr::external_semaphore_fd::Device::new(hal.shared_instance().raw_instance(), hal.raw_device());
        // SAFETY: the semaphore is alive and was made exportable as OPAQUE_FD.
        let fd = unsafe { f.get_semaphore_fd(&vk::SemaphoreGetFdInfoKHR::default().semaphore(sem).handle_type(vk::ExternalSemaphoreHandleTypeFlags::OPAQUE_FD))? };
        // SAFETY: a new descriptor, ours.
        Ok(Some(unsafe { OwnedFd::from_raw_fd(fd) }))
    }

    /// Commands releasing the image to the outside world (VK_QUEUE_FAMILY_EXTERNAL),
    /// GENERAL as `finish` left it: submitted after the frame's, with `signal_next_submit`.
    /// An encoder of its own: wgpu can't mix raw commands with its own in one.
    pub fn release(&self, gpu: &Gpu) -> Result<wgpu::CommandBuffer> {
        let family = {
            // SAFETY: the device's own hal object, read only.
            let d = unsafe { gpu.device.as_hal::<wgpu::hal::api::Vulkan>() }.ok_or_else(|| anyhow!("the GPU device is not Vulkan"))?;
            d.queue_family_index()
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
        let raw = &self.raw;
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
            return Err(anyhow!("no Vulkan command buffer to release the shared image in"));
        }
        Ok(enc.finish())
    }

    /// Have the queue's next submission signal the image's semaphore (the one carrying
    /// `release`). True if there is one to signal.
    pub fn signal_next_submit(&self, gpu: &Gpu) -> bool {
        let Some(sem) = self.ready else { return false };
        // SAFETY: the queue's own hal object; the semaphore is alive.
        match unsafe { gpu.queue.as_hal::<wgpu::hal::api::Vulkan>() } {
            Some(q) => {
                q.add_signal_semaphore(sem, None);
                true
            }
            None => false,
        }
    }

    /// After the submission meant to signal it: true if it was left unsignaled (taken
    /// back, so it is never signaled twice without a wait between).
    pub fn signal_left(&self, gpu: &Gpu) -> bool {
        let Some(sem) = self.ready else { return false };
        // SAFETY: as `signal_next_submit`.
        unsafe { gpu.queue.as_hal::<wgpu::hal::api::Vulkan>() }.is_some_and(|q| q.remove_signal_semaphore(sem))
    }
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

    #[test]
    fn a_shared_image_is_made_drawn_into_and_exported() {
        let (_turn, gpu) = crate::gpu::test_gpu();
        let img = SharedImage::new(&gpu, (640, 360)).unwrap();
        assert_eq!(img.size(), (640, 360));
        let mut enc = gpu.device.create_command_encoder(&Default::default());
        {
            let view = img.texture.create_view(&Default::default());
            let _ = enc.begin_render_pass(&wgpu::RenderPassDescriptor {
                label: None,
                color_attachments: &[Some(wgpu::RenderPassColorAttachment { view: &view, depth_slice: None, resolve_target: None, ops: wgpu::Operations { load: wgpu::LoadOp::Clear(wgpu::Color::RED), store: wgpu::StoreOp::Store } })],
                ..Default::default()
            });
        }
        finish(&mut enc, &img);
        gpu.queue.submit([enc.finish()]);
        gpu.device.poll(wgpu::PollType::wait_indefinitely()).unwrap();
        let fd = img.export(&gpu).unwrap();
        assert!(std::os::fd::AsRawFd::as_raw_fd(&fd) >= 0);
        assert!(img.bytes >= 640 * 360 * 4);
        assert_ne!(device_uuid(&gpu).unwrap(), [0u8; 16]);
    }
}
