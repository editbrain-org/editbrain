//! GL on a client's X window (EGL on XCB), drawing imported shared images.

use std::os::fd::{FromRawFd, IntoRawFd, OwnedFd};

use anyhow::{Context, Result, anyhow, bail};
use glow::HasContext;
use x11rb::xcb_ffi::XCBConnection;

type Egl = khronos_egl::DynamicInstance<khronos_egl::EGL1_5>;
const PLATFORM_XCB_EXT: khronos_egl::Enum = 0x31DC;
const PLATFORM_XCB_SCREEN_EXT: khronos_egl::Attrib = 0x31DE;
const PLATFORM_X11_KHR: khronos_egl::Enum = 0x31D5;
const PLATFORM_X11_SCREEN_KHR: khronos_egl::Attrib = 0x31D6;

/// An Xlib connection of the viewer's own, for EGL's X11 platform: NVIDIA's EGL has that
/// and not XCB's, so on XCB libglvnd fell to Mesa, which can't reach an NVIDIA card ("failed
/// to create dri2 screen"), and the engine drew into the window itself.
struct Xlib {
    _lib: libloading::Library,
    display: *mut std::ffi::c_void,
    close: unsafe extern "C" fn(*mut std::ffi::c_void) -> i32,
}

impl Xlib {
    fn open() -> Option<Xlib> {
        // SAFETY: libX11's XOpenDisplay and XCloseDisplay, with their C signatures.
        unsafe {
            let lib = libloading::Library::new("libX11.so.6").ok()?;
            let open: libloading::Symbol<unsafe extern "C" fn(*const std::os::raw::c_char) -> *mut std::ffi::c_void> = lib.get(b"XOpenDisplay\0").ok()?;
            let close = *lib.get::<unsafe extern "C" fn(*mut std::ffi::c_void) -> i32>(b"XCloseDisplay\0").ok()?;
            let display = open(std::ptr::null());
            (!display.is_null()).then_some(Xlib { _lib: lib, display, close })
        }
    }
}

impl Drop for Xlib {
    fn drop(&mut self) {
        // SAFETY: opened by XOpenDisplay, closed once, after EGL let go of it.
        unsafe { (self.close)(self.display) };
    }
}

/// EGL on the X display: its X11 platform first (on an Xlib connection of its own), else
/// XCB's on the viewer's connection.
fn x_display(egl: &Egl, conn: &XCBConnection, screen: usize) -> Result<(khronos_egl::Display, Option<Xlib>)> {
    if let Some(x) = Xlib::open() {
        // SAFETY: the Xlib display is open for as long as the EGL display is used.
        let d = unsafe { egl.get_platform_display(PLATFORM_X11_KHR, x.display, &[PLATFORM_X11_SCREEN_KHR, screen as khronos_egl::Attrib, khronos_egl::ATTRIB_NONE]) };
        if let Ok(d) = d {
            if egl.initialize(d).is_ok() {
                return Ok((d, Some(x)));
            }
        }
    }
    let d = unsafe {
        egl.get_platform_display(PLATFORM_XCB_EXT, conn.get_raw_xcb_connection(), &[PLATFORM_XCB_SCREEN_EXT, screen as khronos_egl::Attrib, khronos_egl::ATTRIB_NONE])
    }
    .context("EGL on the X display")?;
    egl.initialize(d).context("starting EGL")?;
    Ok((d, None))
}
const HANDLE_TYPE_OPAQUE_FD_EXT: u32 = 0x9586;
const DEDICATED_MEMORY_OBJECT_EXT: u32 = 0x9581;
const TEXTURE_TILING_EXT: u32 = 0x9580;
const OPTIMAL_TILING_EXT: i32 = 0x9584;
const DEVICE_UUID_EXT: u32 = 0x9597;
const LAYOUT_GENERAL_EXT: u32 = 0x958D;

/// GL_EXT_memory_object(_fd), which glow doesn't have.
struct MemoryObjects {
    create: unsafe extern "C" fn(i32, *mut u32),
    delete: unsafe extern "C" fn(i32, *const u32),
    param: unsafe extern "C" fn(u32, u32, *const i32),
    import_fd: unsafe extern "C" fn(u32, u64, u32, i32),
    tex_storage: unsafe extern "C" fn(u32, i32, u32, i32, i32, u32, u64),
    uuid: unsafe extern "C" fn(u32, u32, *mut u8),
}

/// GL_EXT_semaphore(_fd), which glow doesn't have either: present when the driver says
/// it has GL_EXT_semaphore_fd.
struct Semaphores {
    create: unsafe extern "C" fn(i32, *mut u32),
    delete: unsafe extern "C" fn(i32, *const u32),
    import_fd: unsafe extern "C" fn(u32, u32, i32),
    wait: unsafe extern "C" fn(u32, u32, *const u32, u32, *const u32, *const u32),
}

pub struct Imported {
    memory: u32,
    texture: glow::Texture,
    fbo: glow::Framebuffer,
    /// The engine's semaphore for this image, waited on before each frame is read.
    semaphore: Option<u32>,
}

pub struct Output {
    egl: Egl,
    display: khronos_egl::Display,
    surface: khronos_egl::Surface,
    context: khronos_egl::Context,
    gl: glow::Context,
    mo: MemoryObjects,
    sem: Option<Semaphores>,
    checked: bool,
    /// Last, so it closes after EGL has let go of the display (fields drop in order).
    _xlib: Option<Xlib>,
}

impl Output {
    pub fn new(conn: &XCBConnection, screen: usize, window: u32) -> Result<Output> {
        // SAFETY: libEGL loaded once per viewer; its functions are used as documented.
        let egl = unsafe { Egl::load_required() }.map_err(|e| anyhow!("no libEGL: {e:?}"))?;
        let (display, xlib) = x_display(&egl, conn, screen)?;
        egl.bind_api(khronos_egl::OPENGL_API)?;
        let attrs = [
            khronos_egl::SURFACE_TYPE, khronos_egl::WINDOW_BIT,
            khronos_egl::RENDERABLE_TYPE, khronos_egl::OPENGL_BIT,
            khronos_egl::RED_SIZE, 8, khronos_egl::GREEN_SIZE, 8, khronos_egl::BLUE_SIZE, 8,
            khronos_egl::NONE,
        ];
        let config = egl.choose_first_config(display, &attrs)?.ok_or_else(|| anyhow!("no EGL configuration for the window"))?;
        let context = egl.create_context(display, config, None, &[khronos_egl::CONTEXT_MAJOR_VERSION, 4, khronos_egl::CONTEXT_MINOR_VERSION, 5, khronos_egl::NONE])?;
        let mut native = window as std::os::raw::c_ulong;
        // SAFETY: the window id is valid for the call (EGL reads the pointer then).
        let surface = unsafe { egl.create_platform_window_surface(display, config, &mut native as *mut _ as *mut std::ffi::c_void, &[khronos_egl::ATTRIB_NONE]) }
            .map_err(|e| anyhow!("a GL surface on window {window:#x}: {e:?}"))?;
        egl.make_current(display, Some(surface), Some(surface), Some(context))?;
        // At the screen's refresh: a swap waits for the vsync.
        egl.swap_interval(display, 1)?;
        let load = |name: &str| egl.get_proc_address(name).map_or(std::ptr::null(), |p| p as *const std::ffi::c_void);
        // SAFETY: GL entry points from this context's EGL.
        let gl = unsafe { glow::Context::from_loader_function(|s| load(s)) };
        let need = |name: &str| -> Result<*const std::ffi::c_void> {
            let p = load(name);
            if p.is_null() { bail!("the GL driver has no {name} (GL_EXT_memory_object_fd)") } else { Ok(p) }
        };
        // SAFETY: each pointer is the named function, whose C signature matches.
        let mo = unsafe {
            MemoryObjects {
                create: std::mem::transmute::<*const std::ffi::c_void, unsafe extern "C" fn(i32, *mut u32)>(need("glCreateMemoryObjectsEXT")?),
                delete: std::mem::transmute::<*const std::ffi::c_void, unsafe extern "C" fn(i32, *const u32)>(need("glDeleteMemoryObjectsEXT")?),
                param: std::mem::transmute::<*const std::ffi::c_void, unsafe extern "C" fn(u32, u32, *const i32)>(need("glMemoryObjectParameterivEXT")?),
                import_fd: std::mem::transmute::<*const std::ffi::c_void, unsafe extern "C" fn(u32, u64, u32, i32)>(need("glImportMemoryFdEXT")?),
                tex_storage: std::mem::transmute::<*const std::ffi::c_void, unsafe extern "C" fn(u32, i32, u32, i32, i32, u32, u64)>(need("glTexStorageMem2DEXT")?),
                uuid: std::mem::transmute::<*const std::ffi::c_void, unsafe extern "C" fn(u32, u32, *mut u8)>(need("glGetUnsignedBytei_vEXT")?),
            }
        };
        let sem = if gl.supported_extensions().contains("GL_EXT_semaphore_fd") {
            let get = |name: &str| Some(load(name)).filter(|p| !p.is_null());
            // SAFETY: each pointer is the named function, whose C signature matches.
            (|| unsafe {
                Some(Semaphores {
                    create: std::mem::transmute::<*const std::ffi::c_void, unsafe extern "C" fn(i32, *mut u32)>(get("glGenSemaphoresEXT")?),
                    delete: std::mem::transmute::<*const std::ffi::c_void, unsafe extern "C" fn(i32, *const u32)>(get("glDeleteSemaphoresEXT")?),
                    import_fd: std::mem::transmute::<*const std::ffi::c_void, unsafe extern "C" fn(u32, u32, i32)>(get("glImportSemaphoreFdEXT")?),
                    wait: std::mem::transmute::<*const std::ffi::c_void, unsafe extern "C" fn(u32, u32, *const u32, u32, *const u32, *const u32)>(get("glWaitSemaphoreEXT")?),
                })
            })()
        } else {
            None
        };
        Ok(Output { egl, display, surface, context, gl, mo, sem, checked: false, _xlib: xlib })
    }

    /// Whether frames can be waited for with the engine's semaphores (GL_EXT_semaphore_fd).
    pub fn can_sync(&self) -> bool {
        self.sem.is_some()
    }

    /// Refuse to share memory with an engine on another GPU.
    pub fn check_gpu(&mut self, uuid: &[u8; 16]) -> Result<()> {
        if self.checked {
            return Ok(());
        }
        let mut mine = [0u8; 16];
        unsafe { (self.mo.uuid)(DEVICE_UUID_EXT, 0, mine.as_mut_ptr()) };
        if &mine != uuid {
            bail!("the shell's GL is on another GPU than the engine (GL {mine:02x?}, engine {uuid:02x?})");
        }
        self.checked = true;
        Ok(())
    }

    /// The engine's image, from its memory's fd and its semaphore's, if it sent one (GL
    /// owns the fds then).
    pub fn import(&mut self, fd: OwnedFd, semaphore: Option<OwnedFd>, bytes: u64, (w, h): (u32, u32)) -> Result<Imported> {
        let semaphore = match semaphore {
            Some(sfd) => Some(self.import_semaphore(sfd)?),
            None => None,
        };
        let img = self.import_image(fd, bytes, (w, h));
        if img.is_err()
            && let (Some(s), Some(sem)) = (semaphore, &self.sem)
        {
            unsafe { (sem.delete)(1, &s) };
        }
        let mut img = img?;
        img.semaphore = semaphore;
        Ok(img)
    }

    fn import_semaphore(&mut self, fd: OwnedFd) -> Result<u32> {
        let sem = self.sem.as_ref().ok_or_else(|| anyhow!("the engine sent a semaphore, which this GL can't take"))?;
        unsafe {
            let mut s = 0u32;
            (sem.create)(1, &mut s);
            let raw = fd.into_raw_fd();
            (sem.import_fd)(s, HANDLE_TYPE_OPAQUE_FD_EXT, raw);
            // GL owns the fd only once the import succeeds.
            let err = self.gl.get_error();
            if err != glow::NO_ERROR {
                drop(OwnedFd::from_raw_fd(raw));
                (sem.delete)(1, &s);
                bail!("GL could not import the engine's semaphore ({err:#x})");
            }
            Ok(s)
        }
    }

    fn import_image(&mut self, fd: OwnedFd, bytes: u64, (w, h): (u32, u32)) -> Result<Imported> {
        let gl = &self.gl;
        unsafe {
            let mut memory = 0u32;
            (self.mo.create)(1, &mut memory);
            let yes = 1i32;
            (self.mo.param)(memory, DEDICATED_MEMORY_OBJECT_EXT, &yes);
            let raw = fd.into_raw_fd();
            (self.mo.import_fd)(memory, bytes, HANDLE_TYPE_OPAQUE_FD_EXT, raw);
            // GL owns the fd only once the import succeeds.
            let err = gl.get_error();
            if err != glow::NO_ERROR {
                drop(OwnedFd::from_raw_fd(raw));
                (self.mo.delete)(1, &memory);
                bail!("GL could not import the engine's image ({err:#x})");
            }
            let texture = gl.create_texture().map_err(|e| anyhow!(e))?;
            gl.bind_texture(glow::TEXTURE_2D, Some(texture));
            gl.tex_parameter_i32(glow::TEXTURE_2D, TEXTURE_TILING_EXT, OPTIMAL_TILING_EXT);
            (self.mo.tex_storage)(glow::TEXTURE_2D, 1, glow::RGBA8, w as i32, h as i32, memory, 0);
            let fbo = gl.create_framebuffer().map_err(|e| anyhow!(e))?;
            gl.bind_framebuffer(glow::READ_FRAMEBUFFER, Some(fbo));
            gl.framebuffer_texture_2d(glow::READ_FRAMEBUFFER, glow::COLOR_ATTACHMENT0, glow::TEXTURE_2D, Some(texture), 0);
            let st = gl.check_framebuffer_status(glow::READ_FRAMEBUFFER);
            let err = gl.get_error();
            if st != glow::FRAMEBUFFER_COMPLETE || err != glow::NO_ERROR {
                bail!("the engine's image can't be read in GL (framebuffer {st:#x}, error {err:#x})");
            }
            Ok(Imported { memory, texture, fbo, semaphore: None })
        }
    }

    pub fn forget(&mut self, images: Vec<Imported>) {
        for i in images {
            unsafe {
                self.gl.delete_framebuffer(i.fbo);
                self.gl.delete_texture(i.texture);
                (self.mo.delete)(1, &i.memory);
                if let (Some(s), Some(sem)) = (i.semaphore, &self.sem) {
                    (sem.delete)(1, &s);
                }
            }
        }
    }

    /// `img` (`size`, first row the top) into the window (`window`), then swapped at the
    /// next vsync; returns once GL has finished reading the image.
    pub fn draw(&mut self, img: &Imported, size: (u32, u32), window: (u32, u32)) -> Result<()> {
        let gl = &self.gl;
        unsafe {
            // The engine's hand-over: wait for its semaphore, the image in GENERAL layout
            // (GL's side of the transfer from the engine's Vulkan).
            if let (Some(s), Some(sem)) = (img.semaphore, &self.sem) {
                let tex = img.texture.0.get();
                (sem.wait)(s, 0, std::ptr::null(), 1, &tex, &LAYOUT_GENERAL_EXT);
            }
            gl.bind_framebuffer(glow::READ_FRAMEBUFFER, Some(img.fbo));
            gl.bind_framebuffer(glow::DRAW_FRAMEBUFFER, None);
            // Between a window's new size and the engine's new images: the old ones fitted
            // in, black around them, not stretched.
            let (x0, y0, x1, y1) = if size == window {
                (0, 0, window.0 as i32, window.1 as i32)
            } else {
                gl.clear_color(0.0, 0.0, 0.0, 1.0);
                gl.clear(glow::COLOR_BUFFER_BIT);
                let s = (window.0 as f64 / size.0 as f64).min(window.1 as f64 / size.1 as f64);
                let (w, h) = ((size.0 as f64 * s).round() as i32, (size.1 as f64 * s).round() as i32);
                let (x, y) = ((window.0 as i32 - w) / 2, (window.1 as i32 - h) / 2);
                (x, y, x + w, y + h)
            };
            // The image's first row is the top; GL's framebuffer's is the bottom.
            gl.blit_framebuffer(0, 0, size.0 as i32, size.1 as i32, x0, y1, x1, y0, glow::COLOR_BUFFER_BIT, glow::LINEAR);
        }
        self.egl.swap_buffers(self.display, self.surface).map_err(|e| anyhow!("showing the frame: {e:?}"))?;
        unsafe { gl.finish() };
        Ok(())
    }
}

impl Drop for Output {
    fn drop(&mut self) {
        let _ = self.egl.make_current(self.display, None, None, None);
        let _ = self.egl.destroy_surface(self.display, self.surface);
        let _ = self.egl.destroy_context(self.display, self.context);
        let _ = self.egl.terminate(self.display);
    }
}
