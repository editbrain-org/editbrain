//! The shell's side of the shared-texture display (docs/shared-display.md).
//!
//! `eb_viewer_open` starts a thread that connects to the engine's viewer socket, asks
//! for a monitor's picture, imports the engine's shared images into GL and draws each
//! frame the engine says is ready into the given X window, at the screen's refresh
//! (EGL on XCB, swap interval 1), then gives the image back. The engine paces itself by
//! those images coming back, as it was paced by a swapchain of its own before.
//!
//! The thread is the shell's, not the engine's: the engine makes no swapchain, and a
//! window here can be resized, hidden or destroyed without the engine's GPU device ever
//! being involved. GL needs no new surface when a window changes size, and making one
//! takes milliseconds.
//!
//! A C interface, for Python's ctypes (editbrain/qt.py):
//!
//! ```c
//! void *eb_viewer_open(const char *socket, int role /* 0 record, 1 source */, uint32_t window);
//! int   eb_viewer_status(void *viewer, char *json, int len);   /* bytes written */
//! void  eb_viewer_close(void *viewer);                         /* waits for the thread, at most CLOSE_WAIT */
//! ```
//!
//! A viewer that fails before it has drawn a frame (another GPU than the engine's, a GL
//! without GL_EXT_memory_object_fd, no EGL for X) says so in its status (state
//! "failed"), and its owner shows the window the other way: the shell has the engine
//! present into it, the engine its own swapchain (`End`).
//!
//! On Windows (docs/shared-display.md, route B) the thread is d3d.rs's: the engine's
//! D3D11 textures and fence, given to this process by handle over the viewer pipe, drawn
//! into the window (an HWND) with D3D11. The same C interface, as `editbrain_viewer.dll`.
//!
//! On macOS (mac.rs) the engine's IOSurfaces, given by Mach port, are shown as a layer's
//! contents in the monitor's NSView, which the shell gives with
//! `void *eb_viewer_open_view(const char *socket, int role, void *nsview)`; status and close
//! are the same. Role 2 there is a scope's picture, and `uint32_t eb_viewer_window(void
//! *viewer)` the id SetScopes names it by, and `size_t eb_viewer_read(void *viewer, uint8_t
//! *pixels, size_t len, uint32_t *width, uint32_t *height)` copies out the picture the
//! layer shows (a check's way to read it). A viewer there that can't show the monitor says why, and nothing presents
//! in its place.

#![cfg(any(unix, windows))]

use std::ffi::{CStr, c_char, c_int, c_void};
#[cfg(target_os = "linux")]
use std::os::fd::AsFd;
#[cfg(unix)]
use std::os::fd::OwnedFd;
#[cfg(target_os = "linux")]
use std::os::unix::net::UnixStream;
use std::sync::atomic::{AtomicBool, AtomicU64, Ordering};
use std::sync::{Arc, Mutex};
use std::thread::JoinHandle;
use std::time::Duration;

#[cfg(unix)]
use anyhow::Context;
#[cfg(target_os = "linux")]
use anyhow::{anyhow, bail};
use anyhow::Result;
#[cfg(target_os = "linux")]
use frameshare::Msg;
use frameshare::Role;

#[cfg(windows)]
mod d3d;
#[cfg(target_os = "linux")]
mod gl;
#[cfg(target_os = "macos")]
mod mac;

/// Written to (Linux) or sent on (Windows) to wake the viewer's thread to stop.
#[cfg(unix)]
type Wake = OwnedFd;
#[cfg(windows)]
type Wake = d3d::Wake;

/// What the thread says, for checks and the shell's status line.
#[derive(Default)]
pub struct Status {
    /// Frames drawn into the window.
    pub frames: AtomicU64,
    /// Frames of a pool since replaced, given back undrawn.
    pub skipped: AtomicU64,
    /// Pools taken (the first, then one per window size).
    pub pools: AtomicU64,
    pub state: Mutex<String>,
    pub error: Mutex<Option<String>>,
    /// The window's size as last drawn.
    pub size: Mutex<(u32, u32)>,
    /// The engine's frame counter on the last frame drawn.
    pub last_frame: AtomicU64,
    /// This viewer's GL can wait on the engine's semaphores (said in its hello).
    pub sync: AtomicBool,
    /// The pool shown came with semaphores: each frame is waited for as handed over.
    pub synced: AtomicBool,
    /// Windows: each recent frame's handoff, microseconds: from its turn to be drawn to the
    /// GPU having copied it, less the wait for the swapchain (the plan's bar measures it).
    #[cfg(windows)]
    pub handoff_us: Mutex<std::collections::VecDeque<u32>>,
    /// macOS: images given back while their surface was still in use (mac.rs, HOLD_PAST_TICK).
    #[cfg(target_os = "macos")]
    pub held_long: AtomicU64,
    /// macOS: the display link's calls taken (one a refresh while the view is seen).
    #[cfg(target_os = "macos")]
    pub ticks: AtomicU64,
}

impl Status {
    fn set(&self, s: &str) {
        *self.state.lock().unwrap() = s.into();
    }

    pub fn json(&self) -> String {
        // Kept short, for a caller's buffer of a few kilobytes.
        let esc = |s: &str| s.chars().take(400).collect::<String>().replace('\\', "\\\\").replace('"', "\\\"").replace('\n', " ");
        let size = *self.size.lock().unwrap();
        #[cfg_attr(target_os = "linux", allow(unused_mut))]
        let mut json = format!(
            "{{\"frames\":{},\"skipped\":{},\"pools\":{},\"state\":\"{}\",\"error\":{},\"size\":[{},{}],\"last_frame\":{},\"sync\":{},\"synced\":{}}}",
            self.frames.load(Ordering::Relaxed),
            self.skipped.load(Ordering::Relaxed),
            self.pools.load(Ordering::Relaxed),
            esc(&self.state.lock().unwrap()),
            self.error.lock().unwrap().as_deref().map_or("null".into(), |e| format!("\"{}\"", esc(e))),
            size.0,
            size.1,
            self.last_frame.load(Ordering::Relaxed),
            self.sync.load(Ordering::Relaxed),
            self.synced.load(Ordering::Relaxed)
        );
        // Windows: the handoff's median, 99th percentile and worst over the recent frames, ms.
        #[cfg(windows)]
        {
            let mut h: Vec<u32> = self.handoff_us.lock().unwrap().iter().copied().collect();
            h.sort_unstable();
            let at = |p: f64| h.get(((h.len().max(1) - 1) as f64 * p).round() as usize).map_or(0.0, |v| *v as f64 / 1000.0);
            json.pop();
            json.push_str(&format!(",\"handoff_ms\":[{:.3},{:.3},{:.3}],\"handoffs\":{}}}", at(0.5), at(0.99), at(1.0), h.len()));
        }
        #[cfg(target_os = "macos")]
        {
            json.pop();
            json.push_str(&format!(",\"held_long\":{},\"ticks\":{}}}", self.held_long.load(Ordering::Relaxed), self.ticks.load(Ordering::Relaxed)));
        }
        json
    }
}

/// Longest a close waits for the thread: a swap into a window just hidden can be held
/// by the driver about half a second. Past it the thread is left to end by itself.
const CLOSE_WAIT: Duration = Duration::from_millis(1500);

/// How a viewer's thread ended, unless it was closed (told to its `on_end`).
#[derive(Debug)]
pub struct End {
    /// Frames it drew into the window.
    pub frames: u64,
    /// Why it failed, if it did; None for the window destroyed or the engine letting go.
    pub failed: Option<String>,
    /// The window was destroyed.
    pub destroyed: bool,
    /// Pools of images the engine gave it.
    pub pools: u64,
}

impl End {
    /// Nothing was ever drawn, and not for the window going: show it the other way.
    pub fn never_drew(&self) -> bool {
        self.frames == 0 && !self.destroyed && (self.failed.is_some() || self.pools == 0)
    }
}

pub struct Viewer {
    pub status: Arc<Status>,
    stop: Arc<AtomicBool>,
    /// Written to wake the thread to stop.
    wake: Wake,
    thread: Option<JoinHandle<()>>,
    done: std::sync::mpsc::Receiver<()>,
}

impl Viewer {
    /// A viewer of the `role` monitor drawing into `window`. `on_end` hears how its thread
    /// ended, unless it was closed: a failure before any frame was drawn means the window
    /// should be shown the other way.
    pub fn open(socket: &str, role: Role, window: u32, on_end: Option<Box<dyn FnOnce(End) + Send>>) -> Result<Viewer> {
        let status = Arc::new(Status::default());
        let stop = Arc::new(AtomicBool::new(false));
        #[cfg(unix)]
        let (wake_rx, wake) = nix::unistd::pipe().context("a pipe to wake the viewer")?;
        #[cfg(windows)]
        let (wake_rx, wake) = d3d::wake();
        let (done_tx, done) = std::sync::mpsc::channel();
        status.set("starting");
        let (st, sp, socket) = (status.clone(), stop.clone(), socket.to_string());
        let thread = std::thread::Builder::new().name(format!("viewer-{window:#x}")).spawn(move || {
            #[cfg(target_os = "linux")]
            let r = run(&socket, role, window, &st, &sp, wake_rx);
            #[cfg(target_os = "macos")]
            let r = mac::run(&socket, role, window, &st, &sp, wake_rx);
            #[cfg(windows)]
            let r = d3d::run(&socket, role, window, &st, &sp, wake_rx);
            let closed = sp.load(Ordering::SeqCst);
            let end = End {
                frames: st.frames.load(Ordering::Relaxed),
                failed: r.as_ref().err().map(|e| format!("{e:#}")),
                destroyed: matches!(r, Ok(Ended::Destroyed)),
                pools: st.pools.load(Ordering::Relaxed),
            };
            match &r {
                Err(e) => {
                    *st.error.lock().unwrap() = Some(format!("{e:#}"));
                    st.set("failed");
                }
                Ok(Ended::Destroyed) => st.set("window destroyed"),
                Ok(Ended::EngineGone) => st.set("the engine let go"),
                Ok(Ended::Closed) => st.set("closed"),
            }
            if !closed && let Some(f) = on_end {
                f(end);
            }
            let _ = done_tx.send(());
        })?;
        Ok(Viewer { status, stop, wake, thread: Some(thread), done })
    }
}

impl Drop for Viewer {
    fn drop(&mut self) {
        self.stop.store(true, Ordering::SeqCst);
        #[cfg(unix)]
        let _ = nix::unistd::write(&self.wake, &[1]);
        #[cfg(windows)]
        self.wake.wake();
        if let Some(t) = self.thread.take() {
            match self.done.recv_timeout(CLOSE_WAIT) {
                Ok(()) | Err(std::sync::mpsc::RecvTimeoutError::Disconnected) => {
                    let _ = t.join();
                }
                // Held in the driver: left to end by itself, rather than hold the caller
                // (the shell's interface, the engine's controller) any longer.
                Err(std::sync::mpsc::RecvTimeoutError::Timeout) => eprintln!("editbrain viewer: {:?} still ending after {CLOSE_WAIT:?}; left to finish", t.thread().name()),
            }
        }
    }
}

/// How `run` ended without failing.
enum Ended {
    Closed,
    /// The window destroyed under it (X11 says; on macOS the shell closes the viewer first).
    #[cfg_attr(target_os = "macos", allow(dead_code))]
    Destroyed,
    EngineGone,
}

/// poll(2), again when a signal interrupts it (Linux never restarts poll).
#[cfg(unix)]
fn poll_again(fds: &mut [nix::poll::PollFd], timeout: nix::poll::PollTimeout) -> Result<i32> {
    loop {
        match nix::poll::poll(fds, timeout) {
            Err(nix::errno::Errno::EINTR) => continue,
            r => return Ok(r?),
        }
    }
}

/// The images of the pool in use, as GL textures, by generation.
#[cfg(target_os = "linux")]
struct Pool {
    generation: u32,
    size: (u32, u32),
    images: Vec<gl::Imported>,
}

#[cfg(target_os = "linux")]
fn run(socket: &str, role: Role, window: u32, status: &Status, stop: &AtomicBool, wake: OwnedFd) -> Result<Ended> {
    use nix::poll::{PollFd, PollFlags, PollTimeout};
    use x11rb::connection::Connection;
    use x11rb::protocol::Event;
    use x11rb::protocol::xproto::{ChangeWindowAttributesAux, ConnectionExt, EventMask};
    use x11rb::xcb_ffi::XCBConnection;

    status.set("connecting");
    let (conn, screen) = XCBConnection::connect(None).context("connecting to the display")?;
    // Told of its size and of its going, on this connection only; then its size, so a
    // change between the two is not missed.
    conn.change_window_attributes(window, &ChangeWindowAttributesAux::new().event_mask(EventMask::STRUCTURE_NOTIFY))?
        .check()
        .map_err(|e| anyhow!("no window {window:#x}: {e}"))?;
    let geo = conn.get_geometry(window)?.reply().map_err(|e| anyhow!("no window {window:#x}: {e}"))?;
    let mut size = (geo.width as u32, geo.height as u32);
    conn.flush()?;

    // GL first: whether it can wait on the engine's semaphores goes in the hello.
    let mut out = gl::Output::new(&conn, screen, window).context("GL on the window")?;
    let engine = UnixStream::connect(socket).with_context(|| format!("connecting to the engine's viewer socket {socket}"))?;
    frameshare::send(&engine, &Msg::Hello { version: frameshare::VERSION, role, window, size, sync: out.can_sync(), pid: 0 }, None)?;
    status.sync.store(out.can_sync(), Ordering::Relaxed);
    *status.size.lock().unwrap() = size;
    status.set("waiting for the engine");
    let mut pool: Option<Pool> = None;
    // Images of a pool still to come, each with its fd, and their semaphores' (index, fd).
    let mut pending: Option<(u32, (u32, u32), u32, [u8; 16], Vec<(u32, u64, OwnedFd)>)> = None;
    let mut semaphores: Vec<(u32, OwnedFd)> = Vec::new();
    // Frames ready, in order: each is shown for one refresh and then given back, as a
    // swapchain shows its images (FIFO), so the engine is paced to this screen.
    let mut ready: std::collections::VecDeque<(u32, u32, u32)> = std::collections::VecDeque::new();
    while !stop.load(Ordering::SeqCst) {
        let mut fds = [
            PollFd::new(engine.as_fd(), PollFlags::POLLIN),
            PollFd::new(conn.as_fd(), PollFlags::POLLIN),
            PollFd::new(wake.as_fd(), PollFlags::POLLIN),
        ];
        poll_again(&mut fds, if ready.is_empty() { PollTimeout::from(100u16) } else { PollTimeout::ZERO })?;
        let engine_in = fds[0].revents().is_some_and(|r| !r.is_empty());
        if stop.load(Ordering::SeqCst) {
            break;
        }
        while let Some(ev) = conn.poll_for_event()? {
            match ev {
                Event::ConfigureNotify(e) if e.window == window => {
                    let s = (e.width as u32, e.height as u32);
                    if s != size {
                        size = s;
                        frameshare::send(&engine, &Msg::Size { size }, None)?;
                    }
                }
                Event::DestroyNotify(e) if e.window == window => return Ok(Ended::Destroyed),
                _ => {}
            }
        }
        // Everything the engine has said by now.
        if engine_in {
            loop {
                let (msg, fd) = match frameshare::recv(&engine) {
                    Ok(m) => m,
                    Err(e) if e.kind() == std::io::ErrorKind::UnexpectedEof => return Ok(Ended::EngineGone),
                    Err(e) => return Err(e).context("reading from the engine"),
                };
                match msg {
                    Msg::Pool { generation, size: s, count, format, uuid, .. } => {
                        if format != frameshare::FORMAT_RGBA8 {
                            bail!("the engine shares format {format}, not one this viewer draws");
                        }
                        pending = Some((generation, s, count, uuid, Vec::new()));
                        semaphores.clear();
                    }
                    Msg::Semaphore { generation, index } => {
                        let fd = fd.ok_or_else(|| anyhow!("a semaphore without its descriptor"))?;
                        match &pending {
                            Some((g, ..)) if *g == generation => semaphores.push((index, fd)),
                            _ => bail!("a semaphore of pool {generation}, not the one coming"),
                        }
                    }
                    Msg::Image { generation, index, bytes, .. } => {
                        let fd = fd.ok_or_else(|| anyhow!("an image without its memory"))?;
                        let complete = match &mut pending {
                            Some((g, _, count, _, images)) => {
                                if *g != generation {
                                    bail!("an image of pool {generation} while pool {g} was coming");
                                }
                                images.push((index, bytes, fd));
                                images.len() as u32 == *count
                            }
                            None => bail!("an image before its pool"),
                        };
                        if complete {
                            let (g, s, _, uuid, mut images) = pending.take().unwrap();
                            out.check_gpu(&uuid)?;
                            images.sort_by_key(|i| i.0);
                            let mut sems: std::collections::HashMap<u32, OwnedFd> = semaphores.drain(..).collect();
                            let synced = !sems.is_empty();
                            let imported = images.into_iter().map(|(i, bytes, fd)| out.import(fd, sems.remove(&i), bytes, s)).collect::<Result<Vec<_>>>()?;
                            status.synced.store(synced, Ordering::Relaxed);
                            // The old pool's images go; the driver keeps their memory while
                            // the engine still has it.
                            if let Some(old) = pool.take() {
                                out.forget(old.images);
                            }
                            pool = Some(Pool { generation: g, size: s, images: imported });
                            status.pools.fetch_add(1, Ordering::Relaxed);
                            status.set("showing");
                        }
                    }
                    Msg::Ready { generation, index, frame, .. } => ready.push_back((generation, index, frame)),
                    m => bail!("the engine sent a viewer's message: {m:?}"),
                }
                let mut more = [PollFd::new(engine.as_fd(), PollFlags::POLLIN)];
                if poll_again(&mut more, PollTimeout::ZERO)? == 0 {
                    break;
                }
            }
        }
        if stop.load(Ordering::SeqCst) {
            break;
        }
        if let Some((generation, index, frame)) = ready.pop_front() {
            if let Some(p) = pool.as_ref().filter(|p| p.generation == generation)
                && let Some(img) = p.images.get(index as usize)
            {
                out.draw(img, p.size, size)?;
                status.frames.fetch_add(1, Ordering::Relaxed);
                status.last_frame.store(frame as u64, Ordering::Relaxed);
                *status.size.lock().unwrap() = size;
            } else {
                // Of a pool since replaced (a new size): not drawn.
                status.skipped.fetch_add(1, Ordering::Relaxed);
            }
            frameshare::send(&engine, &Msg::Free { generation, index }, None)?;
        }
    }
    Ok(Ended::Closed)
}

// ---- the C interface ----

/// # Safety
/// `socket` is a NUL-terminated path.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn eb_viewer_open(socket: *const c_char, role: c_int, window: u32) -> *mut c_void {
    let Ok(socket) = (unsafe { CStr::from_ptr(socket) }).to_str() else { return std::ptr::null_mut() };
    let role = match role {
        1 => Role::Source,
        // A scope's picture (macOS: `eb_viewer_open_view`); a monitor's elsewhere, as before.
        #[cfg(target_os = "macos")]
        2 => Role::Scope,
        _ => Role::Record,
    };
    match Viewer::open(socket, role, window, None) {
        Ok(v) => Box::into_raw(Box::new(v)) as *mut c_void,
        Err(e) => {
            eprintln!("editbrain viewer: {e:#}");
            std::ptr::null_mut()
        }
    }
}

/// macOS: a viewer showing the engine's picture in `view`, an NSView of this process's
/// (a Qt widget's winId), which it keeps while it runs. Closed with `eb_viewer_close`.
///
/// # Safety
/// `socket` is a NUL-terminated path; `view` is an NSView or null.
#[cfg(target_os = "macos")]
#[unsafe(no_mangle)]
pub unsafe extern "C" fn eb_viewer_open_view(socket: *const c_char, role: c_int, view: *mut c_void) -> *mut c_void {
    let Some(window) = mac::register_view(view) else { return std::ptr::null_mut() };
    let viewer = unsafe { eb_viewer_open(socket, role, window) };
    if !viewer.is_null() {
        mac::remember(viewer as usize, window);
    }
    viewer
}

/// macOS: the id the viewer's hello names (role 2, a scope: what SetScopes takes as the
/// scope's window), or 0.
///
/// # Safety
/// `viewer` came from `eb_viewer_open_view` and is not closed.
#[cfg(target_os = "macos")]
#[unsafe(no_mangle)]
pub unsafe extern "C" fn eb_viewer_window(viewer: *mut c_void) -> u32 {
    mac::window_of(viewer as usize)
}

/// macOS: the picture the viewer's layer shows now, copied into `pixels` (`len` bytes):
/// rows from the top, 4 bytes a pixel (B, G, R, A), as the engine wrote them, with its
/// size in `width` and `height`. The bytes it has (written only if `len` holds them),
/// or 0 before the first frame. For a check to read a monitor's or a scope's picture in
/// its own process.
///
/// # Safety
/// `viewer` came from `eb_viewer_open_view` and is not closed; `pixels` has `len` bytes;
/// `width` and `height` point at a u32 each.
#[cfg(target_os = "macos")]
#[unsafe(no_mangle)]
pub unsafe extern "C" fn eb_viewer_read(viewer: *mut c_void, pixels: *mut u8, len: usize, width: *mut u32, height: *mut u32) -> usize {
    if viewer.is_null() || width.is_null() || height.is_null() {
        return 0;
    }
    let Some(((w, h), px)) = mac::read(viewer as usize) else { return 0 };
    unsafe {
        *width = w;
        *height = h;
        if !pixels.is_null() && len >= px.len() {
            std::ptr::copy_nonoverlapping(px.as_ptr(), pixels, px.len());
        }
    }
    px.len()
}

/// # Safety
/// `viewer` came from `eb_viewer_open` and is not closed; `json` has `len` bytes.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn eb_viewer_status(viewer: *mut c_void, json: *mut c_char, len: c_int) -> c_int {
    if viewer.is_null() || json.is_null() || len <= 0 {
        return 0;
    }
    let v = unsafe { &*(viewer as *const Viewer) };
    let s = v.status.json();
    let n = s.len().min(len as usize - 1);
    unsafe {
        std::ptr::copy_nonoverlapping(s.as_ptr(), json as *mut u8, n);
        *json.add(n) = 0;
    }
    n as c_int
}

/// # Safety
/// `viewer` came from `eb_viewer_open`, once.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn eb_viewer_close(viewer: *mut c_void) {
    #[cfg(target_os = "macos")]
    mac::forget(viewer as usize);
    if !viewer.is_null() {
        drop(unsafe { Box::from_raw(viewer as *mut Viewer) });
    }
}
