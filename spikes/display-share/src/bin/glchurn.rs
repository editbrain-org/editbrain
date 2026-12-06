//! Does making and destroying GL (EGL) window surfaces survive the churn that had
//! NVIDIA's Vulkan driver lose its device or crash making swapchains?
//! N child windows of one X window; each round an EGL window surface is made on every
//! one, drawn into and swapped once, then destroyed. Optionally the windows resized
//! between rounds, or destroyed and made again.
//!
//!     glchurn N ROUNDS GAP_MS [resize] [rewindow] [xlib]
use std::time::{Duration, Instant};

use anyhow::{Context, Result, anyhow};
use glow::HasContext;
use x11rb::connection::Connection;
use x11rb::protocol::xproto::{ConfigureWindowAux, ConnectionExt, CreateWindowAux, WindowClass};
use x11rb::xcb_ffi::XCBConnection;

type Egl = khronos_egl::DynamicInstance<khronos_egl::EGL1_5>;
const PLATFORM_XCB_EXT: khronos_egl::Enum = 0x31DC;
const PLATFORM_XCB_SCREEN_EXT: khronos_egl::Attrib = 0x31DE;

fn main() -> Result<()> {
    let args: Vec<String> = std::env::args().collect();
    let n: usize = args.get(1).map_or(4, |s| s.parse().unwrap());
    let rounds: usize = args.get(2).map_or(300, |s| s.parse().unwrap());
    let gap = Duration::from_millis(args.get(3).map_or(20, |s| s.parse().unwrap()));
    let resize = args.iter().any(|a| a == "resize");
    let rewindow = args.iter().any(|a| a == "rewindow");

    let (conn, screen_n) = XCBConnection::connect(None)?;
    let screen = conn.setup().roots[screen_n].clone();
    let top = conn.generate_id()?;
    conn.create_window(x11rb::COPY_DEPTH_FROM_PARENT, top, screen.root, 0, 0, 1200, 700, 0, WindowClass::INPUT_OUTPUT, 0, &CreateWindowAux::new().background_pixel(screen.black_pixel))?;
    conn.map_window(top)?;
    let make_kids = |conn: &XCBConnection| -> Result<Vec<u32>> {
        let mut kids = Vec::new();
        for i in 0..n {
            let w = conn.generate_id()?;
            conn.create_window(x11rb::COPY_DEPTH_FROM_PARENT, w, top, (i * 1200 / n) as i16, 0, (1200 / n - 4) as u16, 680, 0, WindowClass::INPUT_OUTPUT, 0, &CreateWindowAux::new())?;
            conn.map_window(w)?;
            kids.push(w);
        }
        conn.flush()?;
        Ok(kids)
    };
    let mut kids = make_kids(&conn)?;
    std::thread::sleep(Duration::from_millis(500));

    let egl = unsafe { Egl::load_required() }.map_err(|e| anyhow!("libEGL: {e:?}"))?;
    let display = unsafe {
        egl.get_platform_display(PLATFORM_XCB_EXT, conn.get_raw_xcb_connection(), &[PLATFORM_XCB_SCREEN_EXT, screen_n as khronos_egl::Attrib, khronos_egl::ATTRIB_NONE])
    }
    .context("EGL display on XCB")?;
    let (major, minor) = egl.initialize(display)?;
    eprintln!("EGL {major}.{minor}: {}", egl.query_string(Some(display), khronos_egl::VENDOR)?.to_string_lossy());
    egl.bind_api(khronos_egl::OPENGL_API)?;
    let attrs = [khronos_egl::SURFACE_TYPE, khronos_egl::WINDOW_BIT, khronos_egl::RENDERABLE_TYPE, khronos_egl::OPENGL_BIT, khronos_egl::RED_SIZE, 8, khronos_egl::GREEN_SIZE, 8, khronos_egl::BLUE_SIZE, 8, khronos_egl::NONE];
    let config = egl.choose_first_config(display, &attrs)?.ok_or_else(|| anyhow!("no EGL config"))?;
    let ctx = egl.create_context(display, config, None, &[khronos_egl::CONTEXT_MAJOR_VERSION, 4, khronos_egl::CONTEXT_MINOR_VERSION, 5, khronos_egl::NONE])?;
    egl.make_current(display, None, None, Some(ctx))?;
    let gl = unsafe { glow::Context::from_loader_function(|s| egl.get_proc_address(s).map_or(std::ptr::null(), |p| p as *const _)) };
    eprintln!("GL: {}", unsafe { gl.get_parameter_string(glow::RENDERER) });

    let t0 = Instant::now();
    let mut made = 0usize;
    for round in 0..rounds {
        if resize {
            for (i, &w) in kids.iter().enumerate() {
                let h = 400 + ((round + i) % 5) as u32 * 60;
                conn.configure_window(w, &ConfigureWindowAux::new().height(h).width((1200 / n - 4 - (round % 3) * 30) as u32))?;
            }
            conn.flush()?;
        }
        let mut surfaces = Vec::new();
        for &w in &kids {
            let mut win = w as std::os::raw::c_ulong;
            let s = unsafe { egl.create_platform_window_surface(display, config, &mut win as *mut _ as *mut std::ffi::c_void, &[khronos_egl::ATTRIB_NONE]) }
                .map_err(|e| anyhow!("round {round}: making a surface on {w:#x}: {e:?}"))?;
            made += 1;
            egl.make_current(display, Some(s), Some(s), Some(ctx))?;
            unsafe {
                gl.clear_color((round % 7) as f32 / 7.0, 0.3, 0.6, 1.0);
                gl.clear(glow::COLOR_BUFFER_BIT);
            }
            egl.swap_buffers(display, s).map_err(|e| anyhow!("round {round}: swap on {w:#x}: {e:?}"))?;
            surfaces.push(s);
        }
        egl.make_current(display, None, None, Some(ctx))?;
        for s in surfaces {
            egl.destroy_surface(display, s)?;
        }
        let err = unsafe { gl.get_error() };
        if err != glow::NO_ERROR {
            eprintln!("round {round}: GL error {err:#x}");
        }
        if rewindow {
            for &w in &kids {
                conn.destroy_window(w)?;
            }
            kids = make_kids(&conn)?;
        }
        std::thread::sleep(gap);
    }
    eprintln!("done: {rounds} rounds x {n} surfaces ({made} made and destroyed) in {:.1} s, resize {resize}, rewindow {rewindow}: no failure", t0.elapsed().as_secs_f32());
    Ok(())
}
