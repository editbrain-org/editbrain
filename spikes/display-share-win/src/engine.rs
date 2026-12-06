//! The engine's side: wgpu on Vulkan, a D3D11 device on the same adapter making the shared
//! textures and fence, each imported into Vulkan, drawn into with wgpu and handed to a
//! viewer process by duplicated NT handles.

use std::io::Write;
use std::sync::mpsc::RecvTimeoutError;
use std::time::{Duration, Instant};

use anyhow::{Context, Result, anyhow, bail};
use ash::vk;
use windows::Win32::Foundation::{CloseHandle, DUPLICATE_SAME_ACCESS, DuplicateHandle, GENERIC_ALL, HANDLE, LUID};
use windows::Win32::Graphics::Direct3D::D3D_DRIVER_TYPE_UNKNOWN;
use windows::Win32::Graphics::Direct3D11::*;
use windows::Win32::Graphics::Dxgi::Common::{DXGI_FORMAT_R8G8B8A8_UNORM, DXGI_SAMPLE_DESC};
use windows::Win32::Graphics::Dxgi::{CreateDXGIFactory2, DXGI_CREATE_FACTORY_FLAGS, DXGI_SHARED_RESOURCE_READ, DXGI_SHARED_RESOURCE_WRITE, IDXGIAdapter, IDXGIFactory4, IDXGIResource1};
use windows::Win32::System::Pipes::GetNamedPipeClientProcessId;
use windows::Win32::System::Threading::{GetCurrentProcess, OpenProcess, PROCESS_DUP_HANDLE, PROCESS_TERMINATE, TerminateProcess};
use windows::core::Interface;

use crate::proto::{self, Msg};

const POOL: u32 = 3;
/// Frames of each viewer left out of the timings.
const WARM_UP: u64 = 10;

struct Gpu {
    device: wgpu::Device,
    queue: wgpu::Queue,
    luid: u64,
    name: String,
    d3d: ID3D11Device5,
}

fn open_gpu(low_power: bool) -> Result<Gpu> {
    let instance = wgpu::Instance::new(wgpu::InstanceDescriptor { backends: wgpu::Backends::VULKAN, ..wgpu::InstanceDescriptor::new_without_display_handle() });
    let adapter = pollster::block_on(instance.request_adapter(&wgpu::RequestAdapterOptions {
        power_preference: if low_power { wgpu::PowerPreference::LowPower } else { wgpu::PowerPreference::HighPerformance },
        force_fallback_adapter: false,
        compatible_surface: None,
        apply_limit_buckets: false,
    }))
    .context("no Vulkan GPU")?;
    let name = adapter.get_info().name;
    let desc = wgpu::DeviceDescriptor::default();
    // SAFETY: the adapter's own hal object, used to read its id and open a device on it.
    let (luid, open) = unsafe {
        let hal = adapter.as_hal::<wgpu::hal::api::Vulkan>().ok_or_else(|| anyhow!("not Vulkan"))?;
        let inst = hal.shared_instance().raw_instance();
        let mut id = vk::PhysicalDeviceIDProperties::default();
        let mut p2 = vk::PhysicalDeviceProperties2::default().push_next(&mut id);
        inst.get_physical_device_properties2(hal.raw_physical_device(), &mut p2);
        if id.device_luid_valid == 0 {
            bail!("the Vulkan device has no LUID");
        }
        let luid = u64::from_le_bytes(id.device_luid);
        let caps = hal.physical_device_capabilities();
        for e in [ash::khr::external_memory_win32::NAME, ash::khr::external_semaphore_win32::NAME] {
            if !caps.supports_extension(e) {
                bail!("the Vulkan device lacks {e:?}");
            }
        }
        let add: Box<wgpu::hal::vulkan::CreateDeviceCallback> = Box::new(|args| {
            args.extensions.push(ash::khr::external_memory_win32::NAME);
            args.extensions.push(ash::khr::external_semaphore_win32::NAME);
        });
        let open = hal.open_with_callback(desc.required_features, &desc.required_limits, &desc.memory_hints, Some(add))?;
        (luid, open)
    };
    // SAFETY: opened on this adapter, to `desc`.
    let (device, queue) = unsafe { adapter.create_device_from_hal(open, &desc)? };
    // The D3D11 device that makes the shared textures and fence: on the same adapter.
    let d3d = unsafe {
        let factory: IDXGIFactory4 = CreateDXGIFactory2(DXGI_CREATE_FACTORY_FLAGS(0))?;
        let a: IDXGIAdapter = factory.EnumAdapterByLuid(LUID { LowPart: luid as u32, HighPart: (luid >> 32) as i32 })?;
        let mut dev = None;
        D3D11CreateDevice(&a, D3D_DRIVER_TYPE_UNKNOWN, Default::default(), D3D11_CREATE_DEVICE_FLAG(0), None, D3D11_SDK_VERSION, Some(&mut dev), None, None)?;
        dev.ok_or_else(|| anyhow!("no D3D11 device"))?.cast::<ID3D11Device5>()?
    };
    Ok(Gpu { device, queue, luid, name, d3d })
}

/// One image of a pool: a D3D11 texture shared by NT handle, imported into Vulkan.
struct Image {
    texture: wgpu::Texture,
    _d3d: ID3D11Texture2D,
    handle: HANDLE,
}

struct Pool {
    /// The D3D11 device's context: flushed once the pool is let go of, or D3D11 never
    /// destroys its textures and fence (found: three handles a pool kept, otherwise).
    d3d_ctx: ID3D11DeviceContext,
    generation: u32,
    size: (u32, u32),
    images: Vec<Image>,
    _fence: ID3D11Fence,
    fence_handle: HANDLE,
    semaphore: vk::Semaphore,
    raw: ash::Device,
}

impl Drop for Pool {
    fn drop(&mut self) {
        // SAFETY: the handles are ours; the semaphore has no submission pending (the queue is
        // waited for before a pool is dropped).
        unsafe {
            for i in &self.images {
                let _ = CloseHandle(i.handle);
            }
            let _ = CloseHandle(self.fence_handle);
            self.raw.destroy_semaphore(self.semaphore, None);
        }
    }
}

/// A pool let go of for good: its D3D11 objects released, then the context flushed so
/// D3D11 destroys them.
fn retire(pool: Pool) {
    let ctx = pool.d3d_ctx.clone();
    drop(pool);
    // SAFETY: the engine's own D3D11 context, used by nothing else at the time.
    unsafe { ctx.Flush() };
}

fn hal_device(gpu: &Gpu) -> Result<impl std::ops::Deref<Target = wgpu::hal::vulkan::Device> + '_> {
    // SAFETY: only the raw handles are read.
    unsafe { gpu.device.as_hal::<wgpu::hal::api::Vulkan>() }.ok_or_else(|| anyhow!("not Vulkan"))
}

fn make_pool(gpu: &Gpu, generation: u32, (w, h): (u32, u32)) -> Result<Pool> {
    let hal = hal_device(gpu)?;
    let raw = hal.raw_device().clone();
    let instance = hal.shared_instance().raw_instance();
    let mem_win32 = ash::khr::external_memory_win32::Device::new(instance, &raw);
    let sem_win32 = ash::khr::external_semaphore_win32::Device::new(instance, &raw);
    let mut images = Vec::new();
    for _ in 0..POOL {
        // The texture, made by D3D11 and shared by an NT handle.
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
        let (tex, handle) = unsafe {
            let mut t = None;
            gpu.d3d.CreateTexture2D(&desc, None, Some(&mut t))?;
            let t = t.ok_or_else(|| anyhow!("no texture"))?;
            let handle = t.cast::<IDXGIResource1>()?.CreateSharedHandle(None, DXGI_SHARED_RESOURCE_READ.0 | DXGI_SHARED_RESOURCE_WRITE.0, None)?;
            (t, handle)
        };
        // Imported into Vulkan: an image of the same description, its memory the texture's.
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
        // SAFETY: plain creation and import on the device; failures return before use.
        let (image, memory) = unsafe {
            let image = raw.create_image(&info, None)?;
            let mut props = vk::MemoryWin32HandlePropertiesKHR::default();
            mem_win32.get_memory_win32_handle_properties(ht, handle.0 as isize, &mut props)?;
            let reqs = raw.get_image_memory_requirements(image);
            let bits = reqs.memory_type_bits & props.memory_type_bits;
            let ty = (0..32).find(|i| bits & (1 << i) != 0).ok_or_else(|| anyhow!("no memory type for the D3D11 texture ({:#x} & {:#x})", reqs.memory_type_bits, props.memory_type_bits))?;
            let mut import = vk::ImportMemoryWin32HandleInfoKHR::default().handle_type(ht).handle(handle.0 as isize);
            let mut dedicated = vk::MemoryDedicatedAllocateInfo::default().image(image);
            let alloc = vk::MemoryAllocateInfo::default().allocation_size(reqs.size).memory_type_index(ty).push_next(&mut import).push_next(&mut dedicated);
            let memory = raw.allocate_memory(&alloc, None).context("importing the D3D11 texture into Vulkan")?;
            raw.bind_image_memory(image, memory, 0)?;
            (image, memory)
        };
        let size = wgpu::Extent3d { width: w, height: h, depth_or_array_layers: 1 };
        let hal_desc = wgpu::hal::TextureDescriptor {
            label: Some("shared frame"),
            size,
            mip_level_count: 1,
            sample_count: 1,
            dimension: wgpu::TextureDimension::D2,
            format: wgpu::TextureFormat::Rgba8Unorm,
            usage: wgpu::TextureUses::COLOR_TARGET | wgpu::TextureUses::COPY_DST | wgpu::TextureUses::COPY_SRC | wgpu::TextureUses::RESOURCE | wgpu::TextureUses::STORAGE_READ_WRITE,
            memory_flags: wgpu::hal::MemoryFlags::empty(),
            view_formats: vec![],
        };
        // SAFETY: made to `hal_desc`; wgpu-hal owns image and memory from here.
        let hal_tex = unsafe { hal.texture_from_raw(image, &hal_desc, None, wgpu::hal::vulkan::TextureMemory::Dedicated(memory)) };
        let wdesc = wgpu::TextureDescriptor {
            label: Some("shared frame"),
            size,
            mip_level_count: 1,
            sample_count: 1,
            dimension: wgpu::TextureDimension::D2,
            format: wgpu::TextureFormat::Rgba8Unorm,
            usage: wgpu::TextureUsages::RENDER_ATTACHMENT | wgpu::TextureUsages::COPY_DST | wgpu::TextureUsages::COPY_SRC | wgpu::TextureUsages::TEXTURE_BINDING | wgpu::TextureUsages::STORAGE_BINDING,
            view_formats: &[],
        };
        // SAFETY: from this device's handle, to `wdesc`.
        let texture = unsafe { gpu.device.create_texture_from_hal::<wgpu::hal::api::Vulkan>(hal_tex, &wdesc, wgpu::TextureUses::UNINITIALIZED) };
        images.push(Image { texture, _d3d: tex, handle });
    }
    // The pool's fence: D3D11's, shared, imported into Vulkan as a timeline semaphore.
    let (fence, fence_handle) = unsafe {
        let mut f: Option<ID3D11Fence> = None;
        gpu.d3d.CreateFence(0, D3D11_FENCE_FLAG_SHARED, &mut f)?;
        let f = f.ok_or_else(|| anyhow!("no fence"))?;
        let h = f.CreateSharedHandle(None, GENERIC_ALL.0, None)?;
        (f, h)
    };
    let semaphore = unsafe {
        let mut ty = vk::SemaphoreTypeCreateInfo::default().semaphore_type(vk::SemaphoreType::TIMELINE).initial_value(0);
        let s = raw.create_semaphore(&vk::SemaphoreCreateInfo::default().push_next(&mut ty), None)?;
        let import = vk::ImportSemaphoreWin32HandleInfoKHR::default()
            .semaphore(s)
            .handle_type(vk::ExternalSemaphoreHandleTypeFlags::D3D12_FENCE)
            .handle(fence_handle.0 as isize);
        if let Err(e) = sem_win32.import_semaphore_win32_handle(&import) {
            raw.destroy_semaphore(s, None);
            bail!("importing the D3D11 fence into Vulkan: {e}");
        }
        s
    };
    drop(hal);
    // SAFETY: the device's own immediate context.
    let d3d_ctx = unsafe { gpu.d3d.GetImmediateContext()? };
    Ok(Pool { d3d_ctx, generation, size: (w, h), images, _fence: fence, fence_handle, semaphore, raw })
}

/// Frame `value` drawn into `img`: the whole image the frame's color (its number in red
/// and green, 0x5A blue), then left in GENERAL layout, released to the outside world, and the
/// fence signaled with `value`, in one submission.
fn draw(gpu: &Gpu, pool: &Pool, i: usize, value: u64) -> Result<wgpu::SubmissionIndex> {
    let img = &pool.images[i];
    let mut enc = gpu.device.create_command_encoder(&Default::default());
    {
        let view = img.texture.create_view(&Default::default());
        let c = |v: u64| (v & 255) as f64 / 255.0;
        let _ = enc.begin_render_pass(&wgpu::RenderPassDescriptor {
            label: None,
            color_attachments: &[Some(wgpu::RenderPassColorAttachment {
                view: &view,
                depth_slice: None,
                resolve_target: None,
                ops: wgpu::Operations { load: wgpu::LoadOp::Clear(wgpu::Color { r: c(value), g: c(value >> 8), b: 0x5A as f64 / 255.0, a: 1.0 }), store: wgpu::StoreOp::Store },
            })],
            ..Default::default()
        });
    }
    enc.transition_resources(std::iter::empty(), std::iter::once(wgpu::wgt::TextureTransition { texture: &img.texture, selector: None, state: wgpu::TextureUses::STORAGE_READ_WRITE }));
    let family = hal_device(gpu)?.queue_family_index();
    // SAFETY: the texture's own image.
    let image = unsafe { img.texture.as_hal::<wgpu::hal::api::Vulkan>() }.map(|t| unsafe { t.raw_handle() }).ok_or_else(|| anyhow!("not Vulkan"))?;
    let mut rel = gpu.device.create_command_encoder(&Default::default());
    let barrier = vk::ImageMemoryBarrier::default()
        .src_access_mask(vk::AccessFlags::MEMORY_WRITE)
        .old_layout(vk::ImageLayout::GENERAL)
        .new_layout(vk::ImageLayout::GENERAL)
        .src_queue_family_index(family)
        .dst_queue_family_index(vk::QUEUE_FAMILY_EXTERNAL)
        .image(image)
        .subresource_range(vk::ImageSubresourceRange { aspect_mask: vk::ImageAspectFlags::COLOR, base_mip_level: 0, level_count: 1, base_array_layer: 0, layer_count: 1 });
    let raw = pool.raw.clone();
    // SAFETY: one barrier recorded into the encoder's open command buffer.
    let ok = unsafe {
        rel.as_hal_mut::<wgpu::hal::api::Vulkan, _, _>(|e| e.map(|e| raw.cmd_pipeline_barrier(e.raw_handle(), vk::PipelineStageFlags::ALL_COMMANDS, vk::PipelineStageFlags::BOTTOM_OF_PIPE, vk::DependencyFlags::empty(), &[], &[], &[barrier])).is_some())
    };
    if !ok {
        bail!("no command buffer for the release");
    }
    // SAFETY: the queue's own hal object; the semaphore is alive.
    unsafe { gpu.queue.as_hal::<wgpu::hal::api::Vulkan>() }.ok_or_else(|| anyhow!("not Vulkan"))?.add_signal_semaphore(pool.semaphore, Some(value));
    Ok(gpu.queue.submit([enc.finish(), rel.finish()]))
}

/// A pipe of ours, one way, as a file.
fn pipe(name: &str, inbound: bool) -> Result<std::fs::File> {
    use std::os::windows::io::FromRawHandle;
    use windows::Win32::Storage::FileSystem::{PIPE_ACCESS_INBOUND, PIPE_ACCESS_OUTBOUND};
    use windows::Win32::System::Pipes::{CreateNamedPipeW, PIPE_REJECT_REMOTE_CLIENTS, PIPE_TYPE_BYTE, PIPE_WAIT};
    let wide: Vec<u16> = name.encode_utf16().chain([0]).collect();
    // SAFETY: a NUL-terminated name; the handle is checked.
    let h = unsafe {
        CreateNamedPipeW(windows::core::PCWSTR(wide.as_ptr()), if inbound { PIPE_ACCESS_INBOUND } else { PIPE_ACCESS_OUTBOUND }, PIPE_TYPE_BYTE | PIPE_WAIT | PIPE_REJECT_REMOTE_CLIENTS, 1, 65536, 65536, 0, None)
    };
    if h.is_invalid() {
        bail!("CreateNamedPipeW {name}: {}", std::io::Error::last_os_error());
    }
    // SAFETY: a handle we own.
    Ok(unsafe { std::fs::File::from_raw_handle(h.0) })
}

fn accept(p: &std::fs::File) -> Result<u32> {
    use std::os::windows::io::AsRawHandle;
    use windows::Win32::System::Pipes::ConnectNamedPipe;
    let h = HANDLE(p.as_raw_handle());
    // SAFETY: our pipe's handle.
    unsafe {
        if let Err(e) = ConnectNamedPipe(h, None) {
            if e.code() != windows::Win32::Foundation::ERROR_PIPE_CONNECTED.to_hresult() {
                return Err(e.into());
            }
        }
        let mut pid = 0u32;
        GetNamedPipeClientProcessId(h, &mut pid)?;
        Ok(pid)
    }
}

/// `h` duplicated into `process`: its value there.
fn give(process: HANDLE, h: HANDLE) -> Result<u64> {
    let mut theirs = HANDLE::default();
    // SAFETY: our handle, a process opened with PROCESS_DUP_HANDLE.
    unsafe { DuplicateHandle(GetCurrentProcess(), h, process, &mut theirs, 0, false, DUPLICATE_SAME_ACCESS)? };
    Ok(theirs.0 as u64)
}

fn send_pool(out: &mut std::fs::File, process: HANDLE, pool: &Pool, luid: u64) -> Result<()> {
    proto::send(out, &Msg::Pool { generation: pool.generation, size: pool.size, count: POOL, luid })?;
    proto::send(out, &Msg::Fence { generation: pool.generation, handle: give(process, pool.fence_handle)? })?;
    for (i, img) in pool.images.iter().enumerate() {
        proto::send(out, &Msg::Image { generation: pool.generation, index: i as u32, handle: give(process, img.handle)? })?;
    }
    out.flush()?;
    Ok(())
}

#[derive(Default)]
struct Totals {
    frames: u64,
    wrong: u64,
    handoff_us: Vec<u32>,
    waited_us: Vec<u32>,
    queued_us: Vec<u32>,
    pools: u32,
    viewer_handles: Vec<(u32, bool)>,
    /// The longest a viewer went without a frame across a pool change (a resize), ms.
    resize_gap_ms: f64,
}

/// One viewer: started, shown `frames` frames (or killed after `kill_after`), let go of.
fn one_viewer(gpu: &Gpu, n: u32, frames: u64, kill_after: Option<u64>, resize_ms: u64, totals: &mut Totals, next_value: &mut u64) -> Result<()> {
    let pid = std::process::id();
    let (down, up) = (format!(r"\\.\pipe\dsw-{pid}-{n}-down"), format!(r"\\.\pipe\dsw-{pid}-{n}-up"));
    let mut out = pipe(&down, false)?;
    let inp = pipe(&up, true)?;
    let exe = std::env::current_exe()?;
    let mut child = std::process::Command::new(exe).args(["viewer", &down, &up, &resize_ms.to_string()]).spawn()?;
    let client = accept(&out)?;
    let _ = accept(&inp)?;
    if client != child.id() {
        bail!("the pipe's client is process {client}, not the viewer started ({})", child.id());
    }
    // SAFETY: the viewer's pid, from the kernel.
    let process = unsafe { OpenProcess(PROCESS_DUP_HANDLE | PROCESS_TERMINATE, false, client)? };
    let (tx, rx) = std::sync::mpsc::channel::<Msg>();
    let mut reader = inp;
    std::thread::spawn(move || {
        while let Ok(m) = proto::recv(&mut reader) {
            if tx.send(m).is_err() {
                break;
            }
        }
    });
    let hello = rx.recv_timeout(Duration::from_secs(10)).context("no hello")?;
    let Msg::Hello { pid: said, size } = hello else { bail!("no hello: {hello:?}") };
    if said != client {
        bail!("the viewer says it is {said}; the pipe says {client}");
    }
    let mut generation = 1 + totals.pools;
    let mut pool = make_pool(gpu, generation, size)?;
    totals.pools += 1;
    send_pool(&mut out, process, &pool, gpu.luid)?;
    let mut free: Vec<usize> = (0..POOL as usize).collect();
    let mut shown = 0u64;
    let mut last_shown = Instant::now();
    let mut resized_at: Option<Instant> = None;
    let mut retired: Vec<Pool> = Vec::new();
    let result = (|| -> Result<()> {
        while shown < frames {
            if kill_after.is_some_and(|k| shown >= k) {
                // SAFETY: the viewer we started.
                unsafe { TerminateProcess(process, 9)? };
                let _ = child.wait();
                break;
            }
            // Messages from the viewer, and an image to draw into.
            let wait_free = free.is_empty();
            let got = if wait_free { rx.recv_timeout(Duration::from_secs(5)) } else { rx.try_recv().map_err(|e| match e { std::sync::mpsc::TryRecvError::Empty => RecvTimeoutError::Timeout, _ => RecvTimeoutError::Disconnected }) };
            match got {
                Ok(m) => {
                    take(m, &mut pool, &mut free, &mut shown, &mut last_shown, &mut resized_at, totals, gpu, &mut generation, &mut out, process, &mut retired)?;
                    continue;
                }
                Err(RecvTimeoutError::Timeout) if wait_free => bail!("the viewer gave no image back in 5 s"),
                Err(RecvTimeoutError::Disconnected) => bail!("the viewer went"),
                Err(RecvTimeoutError::Timeout) => {}
            }
            let i = free.remove(0);
            *next_value += 1;
            let at = draw(gpu, &pool, i, *next_value)?;
            // As Linux's handoff thread: Ready once the GPU has finished the frame (the fence
            // would let the viewer's GPU wait for it; waiting here makes the handoff time
            // comparable with Linux's).
            gpu.device.poll(wgpu::PollType::Wait { submission_index: Some(at), timeout: Some(Duration::from_secs(5)) })?;
            proto::send(&mut out, &Msg::Ready { generation: pool.generation, index: i as u32, value: *next_value, at_us: proto::now_us() })?;
            out.flush()?;
        }
        Ok(())
    })();
    drop(out); // the viewer reads the end and exits
    if kill_after.is_none() {
        // Its last word: its handle count.
        let deadline = Instant::now() + Duration::from_secs(5);
        while let Ok(m) = rx.recv_timeout(deadline.saturating_duration_since(Instant::now())) {
            if let Msg::Handles { count, flip } = m {
                totals.viewer_handles.push((count, flip));
            }
        }
        let _ = child.wait();
    }
    // The queue finished before the pools (and their semaphores) go.
    let _ = gpu.device.poll(wgpu::PollType::wait_indefinitely());
    retired.into_iter().for_each(retire);
    retire(pool);
    // SAFETY: opened above.
    unsafe {
        let _ = CloseHandle(process);
    }
    result
}

#[allow(clippy::too_many_arguments)]
fn take(m: Msg, pool: &mut Pool, free: &mut Vec<usize>, shown: &mut u64, last_shown: &mut Instant, resized_at: &mut Option<Instant>, totals: &mut Totals, gpu: &Gpu, generation: &mut u32, out: &mut std::fs::File, process: HANDLE, retired: &mut Vec<Pool>) -> Result<()> {
    match m {
        Msg::Free { generation: g, index } if g == pool.generation => free.push(index as usize),
        Msg::Free { .. } => {}
        Msg::Stat { ok, handoff_us, waited_us, queued_us, .. } => {
            *shown += 1;
            totals.frames += 1;
            if !ok {
                totals.wrong += 1;
            }
            // The first frames of a viewer make its pipelines and swapchain: not timed.
            if *shown > WARM_UP {
                totals.handoff_us.push(handoff_us);
                totals.waited_us.push(waited_us);
                totals.queued_us.push(queued_us);
            }
            if resized_at.take().is_some() {
                totals.resize_gap_ms = totals.resize_gap_ms.max(last_shown.elapsed().as_secs_f64() * 1e3);
            }
            *last_shown = Instant::now();
        }
        Msg::Size { size } => {
            *generation = 1 + totals.pools;
            let new = make_pool(gpu, *generation, size)?;
            totals.pools += 1;
            send_pool(out, process, &new, gpu.luid)?;
            retired.push(std::mem::replace(pool, new));
            *free = (0..POOL as usize).collect();
            *resized_at = Some(Instant::now());
        }
        Msg::Handles { count, flip } => totals.viewer_handles.push((count, flip)),
        m => bail!("unexpected {m:?}"),
    }
    Ok(())
}

fn pct(v: &mut [u32], p: f64) -> f64 {
    if v.is_empty() {
        return 0.0;
    }
    v.sort_unstable();
    v[((v.len() - 1) as f64 * p).round() as usize] as f64 / 1000.0
}

/// Pools made and let go of `n` times with no viewer: the handle count before and after,
/// and how long a pool takes to make (D3D11 textures and fence, their import into Vulkan).
pub fn churn(args: &[String]) -> Result<()> {
    let n: u32 = args.first().and_then(|v| v.parse().ok()).unwrap_or(100);
    let gpu = open_gpu(args.iter().any(|a| a == "--low-power"))?;
    let warm = make_pool(&gpu, 0, (960, 540))?;
    drop(warm);
    let _ = gpu.device.poll(wgpu::PollType::wait_indefinitely());
    let before = proto::handle_count();
    let mut took = Vec::new();
    for g in 0..n {
        let t = Instant::now();
        let p = make_pool(&gpu, g, if g % 2 == 0 { (960, 540) } else { (800, 450) })?;
        took.push(t.elapsed().as_micros() as u32);
        retire(p);
        let _ = gpu.device.poll(wgpu::PollType::wait_indefinitely());
    }
    println!("churn: {n} pools made and let go of; engine handles {before} before, {} after; a pool takes median {:.1} ms, worst {:.1} ms", proto::handle_count(), pct(&mut took.clone(), 0.5), pct(&mut took, 1.0));
    Ok(())
}

pub fn run(args: &[String]) -> Result<()> {
    let arg = |k: &str, d: u64| args.iter().position(|a| a == k).and_then(|i| args.get(i + 1)).and_then(|v| v.parse().ok()).unwrap_or(d);
    let frames = arg("--frames", 600);
    let kills = arg("--kills", 0);
    let resize_ms = arg("--resize-ms", 0);
    let gpu = open_gpu(args.iter().any(|a| a == "--low-power"))?;
    println!("engine: {} (Vulkan), D3D11 on LUID {:016x}", gpu.name, gpu.luid);
    let mut totals = Totals::default();
    let mut value = 0u64;
    let handles_before = proto::handle_count();
    let t0 = Instant::now();
    one_viewer(&gpu, 0, frames, None, resize_ms, &mut totals, &mut value)?;
    let secs = t0.elapsed().as_secs_f64();
    let fps = totals.frames as f64 / secs;
    let mut h = totals.handoff_us.clone();
    let mut wt = totals.waited_us.clone();
    let mut q = totals.queued_us.clone();
    println!(
        "frames {} wrong {} in {:.1} s ({:.1} a second); handoff median {:.2} ms, 99% {:.2} ms, worst {:.2} ms; swapchain wait median {:.2} ms; queued behind the frame before median {:.2} ms; pools {}; longest gap across a resize {:.1} ms",
        totals.frames, totals.wrong, secs, fps, pct(&mut h, 0.5), pct(&mut h, 0.99), pct(&mut h, 1.0), pct(&mut wt, 0.5), pct(&mut q, 0.5), totals.pools, totals.resize_gap_ms
    );
    println!("viewer handles (count, flip model): {:?}", totals.viewer_handles);
    // Viewers killed mid-play: the device must stay, and the next viewer draw.
    for k in 0..kills {
        let mut t = Totals { pools: totals.pools, ..Default::default() };
        if let Err(e) = one_viewer(&gpu, 1 + k as u32, 1_000_000, Some(60), 0, &mut t, &mut value) {
            println!("kill {k}: {e:#}");
        }
        totals.pools = t.pools;
    }
    if kills > 0 {
        let mut t = Totals { pools: totals.pools, ..Default::default() };
        one_viewer(&gpu, 9999, 120, None, 0, &mut t, &mut value).context("a viewer after the kills")?;
        println!("after {kills} viewers killed mid-play: a new viewer drew {} frames, {} wrong; the device kept", t.frames, t.wrong);
        totals.pools = t.pools;
    }
    let _ = gpu.device.poll(wgpu::PollType::wait_indefinitely());
    println!("engine handles: {handles_before} before, {} after {} pools", proto::handle_count(), totals.pools);
    Ok(())
}
