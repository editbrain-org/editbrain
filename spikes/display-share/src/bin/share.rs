//! The Linux spike (docs/shared-display.md): frames handed from an engine-like
//! process to a viewer process through shared GPU memory, the viewer drawing them with GL.
//!
//! The producer opens the engine's GPU device (compositor::Gpu), makes POOL images whose
//! memory is exportable (Vulkan, OPAQUE_FD), wraps each as a wgpu texture, and passes
//! their file descriptors and the device's UUID over a Unix socket. For each frame it
//! renders into a free image with wgpu (frame number in the color, a moving bar), waits
//! for the GPU to finish, leaves the image in GENERAL layout, and says READY. The viewer
//! imports each fd as a GL memory object and texture (GL_EXT_memory_object_fd), blits the
//! ready one into its window (EGL on XCB), swaps at vsync, reads back the center pixel to
//! check the frame, and gives the image back (FREE) once GL has finished reading it.
//!
//!     share producer SOCK [FRAMES] [W H]
//!     share viewer SOCK [wins=ID]   (an X window to draw into; else one of its own)
use std::io::{IoSlice, IoSliceMut, Read, Write};
use std::os::fd::{AsRawFd, FromRawFd, OwnedFd, RawFd};
use std::os::unix::net::{UnixListener, UnixStream};
use std::time::{Duration, Instant};

use anyhow::{Context, Result, anyhow, bail};
use ash::vk;
use nix::sys::socket::{ControlMessage, ControlMessageOwned, MsgFlags, recvmsg, sendmsg};

const POOL: usize = 3;
const READY: u32 = 1;
const FREE: u32 = 2;
const DONE: u32 = 3;

fn send_msg(s: &mut UnixStream, m: [u32; 4]) -> Result<()> {
    let mut b = [0u8; 16];
    for (i, v) in m.iter().enumerate() {
        b[i * 4..][..4].copy_from_slice(&v.to_le_bytes());
    }
    s.write_all(&b)?;
    Ok(())
}

fn recv_msg(s: &mut UnixStream) -> Result<[u32; 4]> {
    let mut b = [0u8; 16];
    s.read_exact(&mut b)?;
    Ok(std::array::from_fn(|i| u32::from_le_bytes(b[i * 4..][..4].try_into().unwrap())))
}

/// The color frame `k` is cleared to, and back.
fn colour(k: u32) -> [u8; 3] {
    [(k % 251) as u8, ((k / 251) % 251) as u8, 77]
}
fn frame_of(c: [u8; 3]) -> u32 {
    c[0] as u32 + c[1] as u32 * 251
}

struct Shared {
    texture: wgpu::Texture,
    fd: OwnedFd,
    size: u64,
}

/// An image on `gpu`'s device whose memory can be exported, wrapped as a wgpu texture.
fn exportable(gpu: &compositor::Gpu, (w, h): (u32, u32)) -> Result<Shared> {
    let hal = unsafe { gpu.device.as_hal::<wgpu::hal::api::Vulkan>() }.ok_or_else(|| anyhow!("not Vulkan"))?;
    let raw = hal.raw_device();
    let instance = hal.shared_instance().raw_instance();
    let mut ext = vk::ExternalMemoryImageCreateInfo::default().handle_types(vk::ExternalMemoryHandleTypeFlags::OPAQUE_FD);
    let info = vk::ImageCreateInfo::default()
        .push_next(&mut ext)
        .image_type(vk::ImageType::TYPE_2D)
        .format(vk::Format::R8G8B8A8_UNORM)
        .extent(vk::Extent3D { width: w, height: h, depth: 1 })
        .mip_levels(1)
        .array_layers(1)
        .samples(vk::SampleCountFlags::TYPE_1)
        .tiling(vk::ImageTiling::OPTIMAL)
        .usage(vk::ImageUsageFlags::COLOR_ATTACHMENT | vk::ImageUsageFlags::TRANSFER_DST | vk::ImageUsageFlags::TRANSFER_SRC | vk::ImageUsageFlags::SAMPLED | vk::ImageUsageFlags::STORAGE)
        .sharing_mode(vk::SharingMode::EXCLUSIVE)
        .initial_layout(vk::ImageLayout::UNDEFINED);
    let image = unsafe { raw.create_image(&info, None)? };
    let reqs = unsafe { raw.get_image_memory_requirements(image) };
    let props = unsafe { instance.get_physical_device_memory_properties(hal.raw_physical_device()) };
    let ty = (0..props.memory_type_count)
        .find(|&i| reqs.memory_type_bits & (1 << i) != 0 && props.memory_types[i as usize].property_flags.contains(vk::MemoryPropertyFlags::DEVICE_LOCAL))
        .ok_or_else(|| anyhow!("no device-local memory for the image"))?;
    let mut dedicated = vk::MemoryDedicatedAllocateInfo::default().image(image);
    let mut export = vk::ExportMemoryAllocateInfo::default().handle_types(vk::ExternalMemoryHandleTypeFlags::OPAQUE_FD);
    let alloc = vk::MemoryAllocateInfo::default().allocation_size(reqs.size).memory_type_index(ty).push_next(&mut export).push_next(&mut dedicated);
    let mem = unsafe { raw.allocate_memory(&alloc, None)? };
    unsafe { raw.bind_image_memory(image, mem, 0)? };
    let fdf = ash::khr::external_memory_fd::Device::new(instance, raw);
    let fd = unsafe { fdf.get_memory_fd(&vk::MemoryGetFdInfoKHR::default().memory(mem).handle_type(vk::ExternalMemoryHandleTypeFlags::OPAQUE_FD))? };
    let size = wgpu::Extent3d { width: w, height: h, depth_or_array_layers: 1 };
    let uses = wgpu::TextureUses::COLOR_TARGET | wgpu::TextureUses::COPY_DST | wgpu::TextureUses::COPY_SRC | wgpu::TextureUses::RESOURCE | wgpu::TextureUses::STORAGE_READ_WRITE;
    let hal_desc = wgpu::hal::TextureDescriptor {
        label: Some("shared frame"),
        size,
        mip_level_count: 1,
        sample_count: 1,
        dimension: wgpu::TextureDimension::D2,
        format: wgpu::TextureFormat::Rgba8Unorm,
        usage: uses,
        memory_flags: wgpu::hal::MemoryFlags::empty(),
        view_formats: vec![],
    };
    let hal_tex = unsafe { hal.texture_from_raw(image, &hal_desc, None, wgpu::hal::vulkan::TextureMemory::Dedicated(mem)) };
    drop(hal);
    let desc = wgpu::TextureDescriptor {
        label: Some("shared frame"),
        size,
        mip_level_count: 1,
        sample_count: 1,
        dimension: wgpu::TextureDimension::D2,
        format: wgpu::TextureFormat::Rgba8Unorm,
        usage: wgpu::TextureUsages::RENDER_ATTACHMENT | wgpu::TextureUsages::COPY_DST | wgpu::TextureUsages::COPY_SRC | wgpu::TextureUsages::TEXTURE_BINDING | wgpu::TextureUsages::STORAGE_BINDING,
        view_formats: &[],
    };
    let texture = unsafe { gpu.device.create_texture_from_hal::<wgpu::hal::api::Vulkan>(hal_tex, &desc, wgpu::TextureUses::UNINITIALIZED) };
    Ok(Shared { texture, fd: unsafe { OwnedFd::from_raw_fd(fd) }, size: reqs.size })
}

fn device_uuid(gpu: &compositor::Gpu) -> Result<[u8; 16]> {
    let hal = unsafe { gpu.device.as_hal::<wgpu::hal::api::Vulkan>() }.ok_or_else(|| anyhow!("not Vulkan"))?;
    let mut id = vk::PhysicalDeviceIDProperties::default();
    let mut p2 = vk::PhysicalDeviceProperties2::default().push_next(&mut id);
    unsafe { hal.shared_instance().raw_instance().get_physical_device_properties2(hal.raw_physical_device(), &mut p2) };
    Ok(id.device_uuid)
}

fn producer(path: &str, frames: u32, size: (u32, u32)) -> Result<()> {
    let _ = std::fs::remove_file(path);
    let listener = UnixListener::bind(path)?;
    let gpu = compositor::Gpu::new()?;
    eprintln!("producer: {}", gpu.name());
    let pool: Vec<Shared> = (0..POOL).map(|_| exportable(&gpu, size)).collect::<Result<_>>()?;
    let uuid = device_uuid(&gpu)?;
    let (mut s, _) = listener.accept()?;
    // The pool: size, then each image's fd and allocation size, then the device UUID.
    send_msg(&mut s, [size.0, size.1, POOL as u32, 0])?;
    for sh in &pool {
        let b = sh.size.to_le_bytes();
        let fds = [sh.fd.as_raw_fd()];
        sendmsg::<()>(s.as_raw_fd(), &[IoSlice::new(&b)], &[ControlMessage::ScmRights(&fds)], MsgFlags::empty(), None)?;
    }
    s.write_all(&uuid)?;
    let mut free: Vec<usize> = (0..POOL).collect();
    let bar = vec![255u8; 32 * size.1 as usize * 4];
    let mut waits = Vec::new();
    let t0 = Instant::now();
    for k in 0..frames {
        while free.is_empty() {
            let m = recv_msg(&mut s)?;
            if m[0] == FREE {
                free.push(m[1] as usize);
            }
        }
        let i = free.remove(0);
        let tex = &pool[i].texture;
        let c = colour(k);
        let mut enc = gpu.device.create_command_encoder(&Default::default());
        {
            let view = tex.create_view(&Default::default());
            let _p = enc.begin_render_pass(&wgpu::RenderPassDescriptor {
                label: None,
                color_attachments: &[Some(wgpu::RenderPassColorAttachment {
                    view: &view,
                    depth_slice: None,
                    resolve_target: None,
                    ops: wgpu::Operations { load: wgpu::LoadOp::Clear(wgpu::Color { r: c[0] as f64 / 255.0, g: c[1] as f64 / 255.0, b: c[2] as f64 / 255.0, a: 1.0 }), store: wgpu::StoreOp::Store },
                })],
                ..Default::default()
            });
        }
        gpu.queue.submit([enc.finish()]);
        // A white bar moving across, near the left edge (clear of the center pixel checked).
        let x = (k * 7) % (size.0 / 3);
        gpu.queue.write_texture(
            wgpu::TexelCopyTextureInfo { texture: tex, mip_level: 0, origin: wgpu::Origin3d { x, y: 0, z: 0 }, aspect: wgpu::TextureAspect::All },
            &bar,
            wgpu::TexelCopyBufferLayout { offset: 0, bytes_per_row: Some(32 * 4), rows_per_image: Some(size.1) },
            wgpu::Extent3d { width: 32, height: size.1, depth_or_array_layers: 1 },
        );
        // Left in GENERAL layout, which the viewer's GL reads.
        let mut enc = gpu.device.create_command_encoder(&Default::default());
        enc.transition_resources(std::iter::empty(), std::iter::once(wgpu::wgt::TextureTransition { texture: tex, selector: None, state: wgpu::TextureUses::STORAGE_READ_WRITE }));
        let w0 = Instant::now();
        gpu.queue.submit([enc.finish()]);
        gpu.device.poll(wgpu::PollType::wait_indefinitely())?;
        waits.push(w0.elapsed());
        send_msg(&mut s, [READY, i as u32, k, 0])?;
    }
    send_msg(&mut s, [DONE, 0, 0, 0])?;
    waits.sort();
    eprintln!(
        "producer: {frames} frames in {:.1} s; GPU done after submit, median {:.2} ms, max {:.2} ms",
        t0.elapsed().as_secs_f32(),
        waits[waits.len() / 2].as_secs_f64() * 1e3,
        waits.last().unwrap().as_secs_f64() * 1e3
    );
    // Stay until the viewer has gone, so the memory outlives its imports.
    let mut rest = Vec::new();
    let _ = s.read_to_end(&mut rest);
    Ok(())
}

// ---- the viewer ----

type Egl = khronos_egl::DynamicInstance<khronos_egl::EGL1_5>;
const PLATFORM_XCB_EXT: khronos_egl::Enum = 0x31DC;
const PLATFORM_XCB_SCREEN_EXT: khronos_egl::Attrib = 0x31DE;
const GL_HANDLE_TYPE_OPAQUE_FD_EXT: u32 = 0x9586;
const GL_DEDICATED_MEMORY_OBJECT_EXT: u32 = 0x9581;
const GL_TEXTURE_TILING_EXT: u32 = 0x9580;
const GL_OPTIMAL_TILING_EXT: i32 = 0x9584;
const GL_DEVICE_UUID_EXT: u32 = 0x9597;

struct MemObj {
    create: unsafe extern "C" fn(i32, *mut u32),
    param: unsafe extern "C" fn(u32, u32, *const i32),
    import_fd: unsafe extern "C" fn(u32, u64, u32, i32),
    tex_storage: unsafe extern "C" fn(u32, i32, u32, i32, i32, u32, u64),
    uuid: unsafe extern "C" fn(u32, u32, *mut u8),
}

fn viewer(path: &str, given: Option<u32>) -> Result<()> {
    use glow::HasContext;
    use x11rb::connection::Connection;
    use x11rb::protocol::xproto::{ConnectionExt, CreateWindowAux, WindowClass};
    use x11rb::xcb_ffi::XCBConnection;

    let mut s = UnixStream::connect(path)?;
    let head = recv_msg(&mut s)?;
    let (w, h, n) = (head[0], head[1], head[2] as usize);
    let mut imports = Vec::new();
    for _ in 0..n {
        let mut b = [0u8; 8];
        let mut cmsg = nix::cmsg_space!([RawFd; 1]);
        let mut iov = [IoSliceMut::new(&mut b)];
        let msg = recvmsg::<()>(s.as_raw_fd(), &mut iov, Some(&mut cmsg), MsgFlags::empty())?;
        let fd = msg.cmsgs()?.find_map(|c| if let ControlMessageOwned::ScmRights(f) = c { f.first().copied() } else { None }).ok_or_else(|| anyhow!("no fd"))?;
        imports.push((fd, u64::from_le_bytes(b)));
    }
    let mut uuid = [0u8; 16];
    s.read_exact(&mut uuid)?;

    let (conn, screen_n) = XCBConnection::connect(None)?;
    let window = match given {
        Some(win) => win,
        None => {
            let screen = &conn.setup().roots[screen_n];
            let win = conn.generate_id()?;
            conn.create_window(x11rb::COPY_DEPTH_FROM_PARENT, win, screen.root, 0, 0, 960, 540, 0, WindowClass::INPUT_OUTPUT, 0, &CreateWindowAux::new())?;
            conn.map_window(win)?;
            conn.flush()?;
            std::thread::sleep(Duration::from_millis(300));
            win
        }
    };
    let geo = conn.get_geometry(window)?.reply()?;
    let (ww, wh) = (geo.width as i32, geo.height as i32);

    let egl = unsafe { Egl::load_required() }.map_err(|e| anyhow!("libEGL: {e:?}"))?;
    let display = unsafe { egl.get_platform_display(PLATFORM_XCB_EXT, conn.get_raw_xcb_connection(), &[PLATFORM_XCB_SCREEN_EXT, screen_n as khronos_egl::Attrib, khronos_egl::ATTRIB_NONE]) }.context("EGL display")?;
    egl.initialize(display)?;
    egl.bind_api(khronos_egl::OPENGL_API)?;
    let attrs = [khronos_egl::SURFACE_TYPE, khronos_egl::WINDOW_BIT, khronos_egl::RENDERABLE_TYPE, khronos_egl::OPENGL_BIT, khronos_egl::RED_SIZE, 8, khronos_egl::GREEN_SIZE, 8, khronos_egl::BLUE_SIZE, 8, khronos_egl::NONE];
    let config = egl.choose_first_config(display, &attrs)?.ok_or_else(|| anyhow!("no EGL config"))?;
    let ctx = egl.create_context(display, config, None, &[khronos_egl::CONTEXT_MAJOR_VERSION, 4, khronos_egl::CONTEXT_MINOR_VERSION, 5, khronos_egl::NONE])?;
    let mut xw = window as std::os::raw::c_ulong;
    let surface = unsafe { egl.create_platform_window_surface(display, config, &mut xw as *mut _ as *mut std::ffi::c_void, &[khronos_egl::ATTRIB_NONE]) }.map_err(|e| anyhow!("EGL surface: {e:?}"))?;
    egl.make_current(display, Some(surface), Some(surface), Some(ctx))?;
    egl.swap_interval(display, 1)?;
    let load = |name: &str| egl.get_proc_address(name).map_or(std::ptr::null(), |p| p as *const std::ffi::c_void);
    let gl = unsafe { glow::Context::from_loader_function(|s| load(s)) };
    let need = |name: &str| -> Result<*const std::ffi::c_void> {
        let p = load(name);
        if p.is_null() { bail!("GL has no {name}") } else { Ok(p) }
    };
    let mo = unsafe {
        MemObj {
            create: std::mem::transmute(need("glCreateMemoryObjectsEXT")?),
            param: std::mem::transmute(need("glMemoryObjectParameterivEXT")?),
            import_fd: std::mem::transmute(need("glImportMemoryFdEXT")?),
            tex_storage: std::mem::transmute(need("glTexStorageMem2DEXT")?),
            uuid: std::mem::transmute(need("glGetUnsignedBytei_vEXT")?),
        }
    };
    let mut gl_uuid = [0u8; 16];
    unsafe { (mo.uuid)(GL_DEVICE_UUID_EXT, 0, gl_uuid.as_mut_ptr()) };
    if gl_uuid != uuid {
        bail!("GL is on another GPU than the producer ({gl_uuid:02x?} vs {uuid:02x?})");
    }
    eprintln!("viewer: {} into {window:#x} ({ww}x{wh}); the same GPU", unsafe { gl.get_parameter_string(glow::RENDERER) });

    // Each shared image as a GL texture, and a framebuffer to blit from.
    let mut fbos = Vec::new();
    for &(fd, size) in &imports {
        let mut m = 0u32;
        unsafe {
            (mo.create)(1, &mut m);
            let yes = 1i32;
            (mo.param)(m, GL_DEDICATED_MEMORY_OBJECT_EXT, &yes);
            (mo.import_fd)(m, size, GL_HANDLE_TYPE_OPAQUE_FD_EXT, fd); // GL owns the fd now
            let tex = gl.create_texture().map_err(|e| anyhow!(e))?;
            gl.bind_texture(glow::TEXTURE_2D, Some(tex));
            gl.tex_parameter_i32(glow::TEXTURE_2D, GL_TEXTURE_TILING_EXT, GL_OPTIMAL_TILING_EXT);
            (mo.tex_storage)(glow::TEXTURE_2D, 1, glow::RGBA8, w as i32, h as i32, m, 0);
            let fbo = gl.create_framebuffer().map_err(|e| anyhow!(e))?;
            gl.bind_framebuffer(glow::READ_FRAMEBUFFER, Some(fbo));
            gl.framebuffer_texture_2d(glow::READ_FRAMEBUFFER, glow::COLOR_ATTACHMENT0, glow::TEXTURE_2D, Some(tex), 0);
            let st = gl.check_framebuffer_status(glow::READ_FRAMEBUFFER);
            if st != glow::FRAMEBUFFER_COMPLETE {
                bail!("the imported texture can't be read ({st:#x})");
            }
            fbos.push(fbo);
        }
    }
    let err = unsafe { gl.get_error() };
    if err != glow::NO_ERROR {
        bail!("GL error importing: {err:#x}");
    }

    let (mut shown, mut bad, mut first_bad) = (0u32, 0u32, None);
    let mut lat = Vec::new();
    let mut gaps = Vec::new();
    let mut last_swap: Option<Instant> = None;
    let t0 = Instant::now();
    loop {
        let m = recv_msg(&mut s)?;
        let got = Instant::now();
        if m[0] == DONE {
            break;
        }
        let (i, k) = (m[1] as usize, m[2]);
        unsafe {
            gl.bind_framebuffer(glow::READ_FRAMEBUFFER, Some(fbos[i]));
            gl.bind_framebuffer(glow::DRAW_FRAMEBUFFER, None);
            // Vulkan's first row is the top; GL's the bottom: flipped as it is drawn.
            gl.blit_framebuffer(0, 0, w as i32, h as i32, 0, wh, ww, 0, glow::COLOR_BUFFER_BIT, glow::LINEAR);
            let mut px = [0u8; 4];
            gl.bind_framebuffer(glow::READ_FRAMEBUFFER, None);
            gl.read_pixels(ww / 2, wh / 2, 1, 1, glow::RGBA, glow::UNSIGNED_BYTE, glow::PixelPackData::Slice(Some(&mut px)));
            if frame_of([px[0], px[1], px[2]]) != k % (251 * 251) {
                bad += 1;
                first_bad.get_or_insert((k, px));
            }
        }
        egl.swap_buffers(display, surface)?;
        unsafe { gl.finish() };
        let now = Instant::now();
        lat.push(now - got);
        if let Some(l) = last_swap {
            gaps.push(now - l);
        }
        last_swap = Some(now);
        send_msg(&mut s, [FREE, i as u32, 0, 0])?;
        shown += 1;
    }
    let secs = t0.elapsed().as_secs_f64();
    lat.sort();
    gaps.sort();
    let ms = |d: Duration| d.as_secs_f64() * 1e3;
    eprintln!(
        "viewer: {shown} frames in {secs:.1} s ({:.1} a second); {bad} wrong{}; ready to shown median {:.2} ms, p99 {:.2}, max {:.2}; between swaps median {:.2} ms, max {:.2}; GL error {:#x}",
        shown as f64 / secs,
        first_bad.map_or(String::new(), |(k, px)| format!(" (first: frame {k} read {px:?})")),
        ms(lat[lat.len() / 2]),
        ms(lat[lat.len() * 99 / 100]),
        ms(*lat.last().unwrap()),
        ms(gaps[gaps.len() / 2]),
        ms(*gaps.last().unwrap()),
        unsafe { gl.get_error() }
    );
    Ok(())
}

fn main() -> Result<()> {
    let a: Vec<String> = std::env::args().collect();
    match a.get(1).map(String::as_str) {
        Some("producer") => {
            let frames = a.get(3).map_or(600, |s| s.parse().unwrap());
            let size = match (a.get(4), a.get(5)) {
                (Some(w), Some(h)) => (w.parse()?, h.parse()?),
                _ => (1920, 1080),
            };
            producer(&a[2], frames, size)
        }
        Some("viewer") => viewer(&a[2], a.iter().find_map(|x| x.strip_prefix("wins=")).map(|v| v.parse().unwrap())),
        _ => bail!("share producer SOCK [FRAMES] [W H] | share viewer SOCK [wins=ID]"),
    }
}
