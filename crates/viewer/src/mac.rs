//! The viewer on macOS (docs/shared-display.md, macOS): the engine's IOSurfaces shown as a
//! layer's contents in the monitor's view.
//!
//! The shell gives the view itself (a Qt widget's NSView, `eb_viewer_open_view`), kept here
//! by a small id of this process's that the hello names as its window. On the main thread
//! the view is made layer-backed and given a layer of the viewer's own over it, and a display
//! link of the view's (macOS 14), calling on a thread of its own, wakes the viewer's thread
//! each refresh. The thread takes
//! the pool's surfaces by Mach port (frameshare::mach), shows each frame the engine says is
//! ready for one refresh by making its surface the layer's contents, and gives the image
//! back the refresh after, once the window server has let the surface go. Nothing is drawn here: the window
//! server reads the surface, and an untagged surface is shown as its values say.

use std::ffi::c_void;
use std::os::fd::{AsFd, AsRawFd, OwnedFd};
use std::os::unix::net::UnixStream;
use std::path::Path;
use std::sync::atomic::{AtomicBool, AtomicU32, AtomicU64, Ordering};
use std::sync::{Arc, Mutex, mpsc};
use std::time::Duration;

use anyhow::{Context, Result, anyhow, bail};
use frameshare::Msg;
use frameshare::Role;
use frameshare::mach::Inbox;
use nix::poll::{PollFd, PollFlags, PollTimeout};
use objc2::rc::{Retained, autoreleasepool};
use objc2::runtime::{AnyObject, NSObject};
use objc2::{AnyThread, DefinedClass, class, define_class, msg_send, sel};
use objc2_core_foundation::{CFRetained, CGRect};
use objc2_io_surface::IOSurfaceRef;

use crate::{Ended, Status, poll_again};

/// How long the main thread has to set the view up.
const SETUP_WAIT: Duration = Duration::from_secs(3);
/// When in a refresh an image replaced the refresh before goes back to the engine. The
/// window server lets such a surface go either before that refresh's display-link call or
/// about 7.7 ms after it; given back as let go, the engine, paced by them, would have its
/// images now 0 and now 7.7 ms into the refresh, and count the longer gaps as refreshes
/// missed. Past both, every image goes back at the same point, and the engine has the rest
/// of the refresh (and whatever of the next it needs) to draw the next frame.
const GIVE_BACK_AT: Duration = Duration::from_micros(8500);
/// A surface still in use this long into that refresh is given back anyway: the frame that
/// replaced it is on the screen by then, and the engine draws a whole frame over it, never
/// reading it.
const HOLD_PAST_TICK: Duration = Duration::from_millis(12);

#[link(name = "QuartzCore", kind = "framework")]
#[link(name = "Foundation", kind = "framework")]
unsafe extern "C" {
    static NSRunLoopCommonModes: &'static AnyObject;
    static NSDefaultRunLoopMode: &'static AnyObject;
}

unsafe extern "C" {
    static _dispatch_main_q: c_void;
    fn dispatch_async_f(queue: *const c_void, context: *mut c_void, work: extern "C" fn(*mut c_void));
}

/// Run `f` on the main thread, later.
fn on_main(f: impl FnOnce() + Send + 'static) {
    extern "C" fn trampoline(ctx: *mut c_void) {
        // SAFETY: the box made below, run once.
        let f = unsafe { Box::from_raw(ctx as *mut Box<dyn FnOnce() + Send>) };
        autoreleasepool(|_| f());
    }
    let f: Box<Box<dyn FnOnce() + Send>> = Box::new(Box::new(f));
    // SAFETY: the main queue, and a context the trampoline takes back.
    unsafe { dispatch_async_f(&_dispatch_main_q, Box::into_raw(f) as *mut c_void, trampoline) };
}

/// An Objective-C object handed between threads: used on the main thread, or only for
/// calls Core Animation lets any thread make (a layer's contents and bounds, in a
/// transaction of the thread's own).
struct Obj(Retained<AnyObject>);

// SAFETY: see above.
unsafe impl Send for Obj {}

/// The views the shell has given, by the id each viewer's hello names.
static VIEWS: Mutex<Vec<(u32, Obj)>> = Mutex::new(Vec::new());
static NEXT: AtomicU32 = AtomicU32::new(1);
/// The id of each viewer open (by its handle), for `eb_viewer_window`.
static IDS: Mutex<Vec<(usize, u32)>> = Mutex::new(Vec::new());

pub(crate) fn remember(viewer: usize, id: u32) {
    IDS.lock().unwrap().push((viewer, id));
}

pub(crate) fn window_of(viewer: usize) -> u32 {
    IDS.lock().unwrap().iter().find(|v| v.0 == viewer).map_or(0, |v| v.1)
}

pub(crate) fn forget(viewer: usize) {
    let id = window_of(viewer);
    IDS.lock().unwrap().retain(|v| v.0 != viewer);
    ON_LAYER.lock().unwrap().retain(|v| v.0 != id);
}

/// A surface kept to be read (`read`).
struct Kept(CFRetained<IOSurfaceRef>);

// SAFETY: an IOSurface is a kernel object any thread may retain, lock and read.
unsafe impl Send for Kept {}

/// The surface each viewer's layer shows now (by the id its hello names), for
/// `eb_viewer_read`.
static ON_LAYER: Mutex<Vec<(u32, Kept)>> = Mutex::new(Vec::new());

fn note_shown(id: u32, surface: &CFRetained<IOSurfaceRef>) {
    let mut t = ON_LAYER.lock().unwrap();
    t.retain(|v| v.0 != id);
    t.push((id, Kept(surface.clone())));
}

/// What a viewer's layer shows now: its size in pixels and its rows from the top, 4
/// bytes a pixel (B, G, R, A), as the engine wrote them. None before its first frame.
/// Read while the picture stands still it is that picture; while it plays, the surface
/// may be given back and drawn into during the read.
pub(crate) fn read(viewer: usize) -> Option<((u32, u32), Vec<u8>)> {
    let id = window_of(viewer);
    let t = ON_LAYER.lock().unwrap();
    let s = &t.iter().find(|v| v.0 == id)?.1.0;
    let (w, h, row) = (s.width(), s.height(), s.bytes_per_row());
    let mut out = vec![0u8; w * h * 4];
    // SAFETY: the surface locked for reading while its rows are copied out, each within
    // its bytes-per-row, then unlocked.
    unsafe {
        if s.lock(objc2_io_surface::IOSurfaceLockOptions::ReadOnly, std::ptr::null_mut()) != 0 {
            return None;
        }
        let base = s.base_address().as_ptr() as *const u8;
        for y in 0..h {
            std::ptr::copy_nonoverlapping(base.add(y * row), out.as_mut_ptr().add(y * w * 4), w * 4);
        }
        s.unlock(objc2_io_surface::IOSurfaceLockOptions::ReadOnly, std::ptr::null_mut());
    }
    Some(((w as u32, h as u32), out))
}

/// Keep `view` (an NSView) for a viewer, retained, under a new id; None for no view.
pub(crate) fn register_view(view: *mut c_void) -> Option<u32> {
    // SAFETY: an NSView the caller holds, retained here for the viewer.
    let view = unsafe { Retained::retain(view as *mut AnyObject) }?;
    // This process's number above a count: two clients' viewers never share an id (the
    // engine names a scope by it alone).
    let id = (std::process::id() & 0x7fff) << 16 | (NEXT.fetch_add(1, Ordering::Relaxed) & 0xffff);
    VIEWS.lock().unwrap().push((id, Obj(view)));
    Some(id)
}

fn take_view(id: u32) -> Option<Obj> {
    let mut views = VIEWS.lock().unwrap();
    let i = views.iter().position(|v| v.0 == id)?;
    Some(views.swap_remove(i).1)
}

struct TickerIvars {
    fd: i32,
}

define_class!(
    // SAFETY: NSObject has no subclassing requirements, and Ticker has no Drop. Its one
    // method only writes to a pipe, from whichever thread the display link calls it on.
    #[unsafe(super(NSObject))]
    #[ivars = TickerIvars]
    struct Ticker;

    impl Ticker {
        /// The display link's call, each refresh: the viewer's thread woken.
        #[unsafe(method(tick:))]
        fn tick(&self, _link: *mut AnyObject) {
            // SAFETY: a byte written to the pipe the viewer's thread reads; full is fine.
            unsafe { nix::libc::write(self.ivars().fd, [1u8].as_ptr().cast(), 1) };
        }
    }
);

impl Ticker {
    fn new(fd: i32) -> Retained<Ticker> {
        let this = Self::alloc().set_ivars(TickerIvars { fd });
        // SAFETY: NSObject's init, on an object whose ivars are set.
        unsafe { msg_send![super(this), init] }
    }
}

/// What the main thread made for the viewer: its layer, the display link and its target,
/// and the view (kept until they are let go of, on the main thread).
struct Shown {
    layer: Obj,
    /// The view, link and ticker, let go of on the main thread.
    kept: Option<(Obj, Obj, Obj)>,
    /// The window's backing scale (an f64's bits), read again on the main thread now and
    /// then (`follow_scale`).
    scale: Arc<AtomicU64>,
    /// The thread the display link calls on, and what stops it.
    ticks: Option<(std::thread::JoinHandle<()>, Arc<AtomicBool>)>,
}

/// The view made layer-backed and given the viewer's layer, and its display link made; on
/// the main thread. The link calls on a thread of its own (`tick_thread`), never the main
/// thread's run loop: there every moment the shell's Python held the main thread was a
/// refresh not shown, and the engine, paced by the viewer, waited with it.
fn set_up(view: Obj, tick: i32) -> Result<Shown> {
    let v = &*view.0;
    // SAFETY: NSView's and CALayer's own calls, on the main thread.
    unsafe {
        let _: () = msg_send![v, setWantsLayer: true];
        let root: Option<Retained<AnyObject>> = msg_send![v, layer];
        let root = root.ok_or_else(|| anyhow!("the view has no layer"))?;
        let bounds: CGRect = msg_send![v, bounds];
        let window: Option<Retained<AnyObject>> = msg_send![v, window];
        let scale: f64 = match &window {
            Some(w) => msg_send![&**w, backingScaleFactor],
            None => 1.0,
        };
        let layer: Retained<AnyObject> = msg_send![class!(CALayer), layer];
        let _: () = msg_send![&*layer, setFrame: bounds];
        // kCALayerWidthSizable | kCALayerHeightSizable: it follows the view's size.
        let _: () = msg_send![&*layer, setAutoresizingMask: 0x2u32 | 0x10u32];
        let _: () = msg_send![&*layer, setContentsScale: scale];
        let _: () = msg_send![&*root, addSublayer: &*layer];
        let scale = Arc::new(AtomicU64::new(scale.to_bits()));
        let ticker = Ticker::new(tick);
        let link: Option<Retained<AnyObject>> = msg_send![v, displayLinkWithTarget: &*ticker, selector: sel!(tick:)];
        let link = link.ok_or_else(|| anyhow!("no display link for the view (macOS 14 or later)"))?;
        let ticker = Obj(Retained::into_super(Retained::into_super(ticker)));
        let ticks = tick_thread(Obj(link.clone()))?;
        Ok(Shown { layer: Obj(layer), kept: Some((view, Obj(link), ticker)), scale, ticks: Some(ticks) })
    }
}

/// A thread whose run loop the display link calls on, until told to stop.
fn tick_thread(link: Obj) -> Result<(std::thread::JoinHandle<()>, Arc<AtomicBool>)> {
    let stop = Arc::new(AtomicBool::new(false));
    let stopped = stop.clone();
    let thread = std::thread::Builder::new().name("viewer-ticks".into()).spawn(move || {
        // Above the default class, as the engine's render thread is: a refresh's call
        // late is a frame shown late.
        let _ = platform::thread::raise_self(-15);
        let link = link;
        autoreleasepool(|_| {
            // SAFETY: this thread's own run loop, the link added to it and the loop run in
            // short turns; CADisplayLink may be added to any thread's run loop.
            unsafe {
                let run_loop: Retained<AnyObject> = msg_send![class!(NSRunLoop), currentRunLoop];
                let _: () = msg_send![&*link.0, addToRunLoop: &*run_loop, forMode: NSRunLoopCommonModes];
                while !stopped.load(Ordering::SeqCst) {
                    let until: Retained<AnyObject> = msg_send![class!(NSDate), dateWithTimeIntervalSinceNow: 0.2f64];
                    let _: bool = msg_send![&*run_loop, runMode: NSDefaultRunLoopMode, beforeDate: &*until];
                }
                let _: () = msg_send![&*link.0, removeFromRunLoop: &*run_loop, forMode: NSRunLoopCommonModes];
            }
        });
    })?;
    Ok((thread, stop))
}

impl Shown {
    /// The window's backing scale read again, on the main thread: it changes when the window
    /// moves to a screen of another. The layer follows, and the viewer's thread, sizing by
    /// it, asks the engine for a pool of the new size.
    fn follow_scale(&self) {
        let Some((view, ..)) = &self.kept else { return };
        let (view, layer, scale) = (Obj(view.0.clone()), Obj(self.layer.0.clone()), self.scale.clone());
        on_main(move || {
            // SAFETY: NSView's, NSWindow's and CALayer's own calls, on the main thread.
            unsafe {
                let window: Option<Retained<AnyObject>> = msg_send![&*view.0, window];
                if let Some(w) = window {
                    let now: f64 = msg_send![&*w, backingScaleFactor];
                    if now > 0.0 && scale.swap(now.to_bits(), Ordering::Relaxed) != now.to_bits() {
                        let _: () = msg_send![&*layer.0, setContentsScale: now];
                    }
                }
            }
            drop((view, layer));
        });
    }

    /// The layer's size in pixels.
    fn size(&self) -> (u32, u32) {
        // SAFETY: a layer's bounds, which any thread may read.
        let b: CGRect = unsafe { msg_send![&*self.layer.0, bounds] };
        let scale = f64::from_bits(self.scale.load(Ordering::Relaxed));
        ((b.size.width * scale).round().max(1.0) as u32, (b.size.height * scale).round().max(1.0) as u32)
    }

    /// `surface` made the layer's contents, now, with no animation.
    fn show(&self, surface: &IOSurfaceRef) {
        autoreleasepool(|_| {
            // SAFETY: a transaction of this thread's, committed and flushed, setting the
            // contents of a layer this viewer made to a surface it holds.
            unsafe {
                let _: () = msg_send![class!(CATransaction), begin];
                let _: () = msg_send![class!(CATransaction), setDisableActions: true];
                let _: () = msg_send![&*self.layer.0, setContents: (surface as *const IOSurfaceRef).cast::<AnyObject>()];
                let _: () = msg_send![class!(CATransaction), commit];
                let _: () = msg_send![class!(CATransaction), flush];
            }
        });
    }
}

impl Drop for Shown {
    fn drop(&mut self) {
        if let Some((thread, stop)) = self.ticks.take() {
            stop.store(true, Ordering::SeqCst);
            let _ = thread.join();
        }
        let Some((view, link, ticker)) = self.kept.take() else { return };
        let layer = Obj(self.layer.0.clone());
        // The link stopped and the layer taken off the view on the main thread; the view,
        // link and ticker let go of there after.
        on_main(move || {
            // SAFETY: CADisplayLink's and CALayer's own calls, on the main thread.
            unsafe {
                let _: () = msg_send![&*link.0, invalidate];
                let _: () = msg_send![&*layer.0, removeFromSuperlayer];
            }
            drop((view, layer, link, ticker));
        });
    }
}

/// The surfaces of the pool shown, by generation.
struct Pool {
    generation: u32,
    surfaces: Vec<CFRetained<IOSurfaceRef>>,
    /// Those in use when last shown, before the layer had them: kept by something that is
    /// not the screen.
    kept: Vec<bool>,
}

pub(crate) fn run(socket: &str, role: Role, window: u32, status: &Status, stop: &AtomicBool, wake: OwnedFd) -> Result<Ended> {
    status.set("connecting");
    // This thread shows each frame and gives the one before back, which the engine is
    // paced by: above the default class, as its render thread is.
    let _ = platform::thread::raise_self(-15);
    let view = take_view(window).ok_or_else(|| anyhow!("window {window:#x} is no view this viewer was given: on macOS a viewer is given its NSView (eb_viewer_open_view)"))?;
    let (tick_rx, tick_tx) = nix::unistd::pipe().context("a pipe for the display link")?;
    // SAFETY: the pipe's read end, made non-blocking so its ticks are drained without waiting.
    unsafe { nix::libc::fcntl(tick_rx.as_raw_fd(), nix::libc::F_SETFL, nix::libc::O_NONBLOCK) };
    let (tx, rx) = mpsc::channel();
    let fd = tick_tx.as_raw_fd();
    on_main(move || {
        let _ = tx.send(set_up(view, fd));
    });
    let shown = rx.recv_timeout(SETUP_WAIT).map_err(|_| anyhow!("the main thread didn't set the view up within {SETUP_WAIT:?}"))??;
    let mut size = shown.size();

    // The port surfaces come to, given before the hello so it is there when the engine looks.
    let inbox = Inbox::connect(Path::new(socket), window).context("the engine's Mach service")?;
    let engine = UnixStream::connect(socket).with_context(|| format!("connecting to the engine's viewer socket {socket}"))?;
    let engine_pid = frameshare::mach::peer_pid(&engine).context("the engine's process")?;
    frameshare::send(&engine, &Msg::Hello { version: frameshare::VERSION, role, window, size, sync: false, pid: std::process::id() }, None)?;
    *status.size.lock().unwrap() = size;
    status.set("waiting for the engine");

    let mut pool: Option<Pool> = None;
    let mut coming: Option<(u32, u32, Vec<(u32, CFRetained<IOSurfaceRef>)>)> = None;
    // Frames ready, in order: each shown for one refresh, as a swapchain shows its images.
    let mut ready: std::collections::VecDeque<(u32, u32, u32)> = std::collections::VecDeque::new();
    // The frame on the layer now, and frames taken off it, each with the refreshes since,
    // until the window server lets its surface go.
    let mut on_layer: Option<(u32, u32)> = None;
    let mut leaving: Vec<(u32, u32, u32)> = Vec::new();
    let mut last_tick = std::time::Instant::now();
    while !stop.load(Ordering::SeqCst) {
        let mut fds = [PollFd::new(engine.as_fd(), PollFlags::POLLIN), PollFd::new(tick_rx.as_fd(), PollFlags::POLLIN), PollFd::new(wake.as_fd(), PollFlags::POLLIN)];
        // While a surface whose refresh has passed waits for the window server to let it go,
        // looked at often: the engine draws its next frame into it as soon as it is back.
        let wait = if leaving.iter().any(|l| l.2 >= 1) { (GIVE_BACK_AT.saturating_sub(last_tick.elapsed()).as_micros() as u16).div_ceil(1000).clamp(1, 9) } else { 100 };
        poll_again(&mut fds, PollTimeout::from(wait))?;
        let (engine_in, ticked) = (fds[0].revents().is_some_and(|r| !r.is_empty()), fds[1].revents().is_some_and(|r| !r.is_empty()));
        if stop.load(Ordering::SeqCst) {
            break;
        }
        if engine_in {
            loop {
                let (msg, _) = match frameshare::recv(&engine) {
                    Ok(m) => m,
                    Err(e) if e.kind() == std::io::ErrorKind::UnexpectedEof => return Ok(Ended::EngineGone),
                    Err(e) => return Err(e).context("reading from the engine"),
                };
                match msg {
                    Msg::Pool { generation, count, format, kind, .. } => {
                        if kind != frameshare::KIND_IOSURFACE || format != frameshare::FORMAT_BGRA8 {
                            bail!("the engine shares images of kind {kind}, format {format}: not IOSurfaces this viewer shows");
                        }
                        coming = Some((generation, count, Vec::new()));
                    }
                    Msg::Image { generation, index, .. } => {
                        let (g, count, surfaces) = coming.as_mut().ok_or_else(|| anyhow!("an image before its pool"))?;
                        if *g != generation {
                            bail!("an image of pool {generation} while pool {g} was coming");
                        }
                        // Its port, sent before the message.
                        let (pg, pi, port) = inbox.surface(engine_pid, Some(Duration::from_secs(2)))?.ok_or_else(|| anyhow!("no surface for image {index} of pool {generation}"))?;
                        if (pg, pi) != (generation, index) {
                            bail!("the surface of image {pi} of pool {pg}, for image {index} of pool {generation}");
                        }
                        let surface = IOSurfaceRef::lookup_from_mach_port(port.as_raw()).ok_or_else(|| anyhow!("no surface from image {index}'s port"))?;
                        surfaces.push((index, surface));
                        if surfaces.len() as u32 == *count {
                            let (g, _, mut surfaces) = coming.take().unwrap();
                            surfaces.sort_by_key(|s| s.0);
                            let kept = vec![false; surfaces.len()];
                            pool = Some(Pool { generation: g, surfaces: surfaces.into_iter().map(|s| s.1).collect(), kept });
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
        if ticked {
            let mut drain = [0u8; 64];
            while nix::unistd::read(&tick_rx, &mut drain).is_ok_and(|n| n > 0) {}
            last_tick = std::time::Instant::now();
            if status.ticks.fetch_add(1, Ordering::Relaxed) % 30 == 0 {
                shown.follow_scale();
            }
            for l in &mut leaving {
                l.2 += 1;
            }
        }
        // Surfaces back to the engine: one a refresh, at the same point of it each time
        // (GIVE_BACK_AT), none before the refresh after it was replaced.
        let mut i = 0;
        while i < leaving.len() {
            let (g, idx, held) = &mut leaving[i];
            let mine = pool.as_ref().filter(|p| p.generation == *g && (*idx as usize) < p.surfaces.len());
            let in_use = mine.as_ref().is_some_and(|p| p.surfaces[*idx as usize].is_in_use());
            // One kept in use by something that is not the screen (a capture of the window
            // keeps the surface shown then, for as long as its pool lasts) goes back with
            // the rest.
            let kept = mine.as_ref().is_some_and(|p| p.kept[*idx as usize]);
            let at = last_tick.elapsed();
            if *held >= 1 && (*held >= 2 || (at >= GIVE_BACK_AT && (!in_use || kept || at > HOLD_PAST_TICK))) {
                if in_use {
                    status.held_long.fetch_add(1, Ordering::Relaxed);
                }

                frameshare::send(&engine, &Msg::Free { generation: *g, index: *idx }, None)?;
                leaving.swap_remove(i);
            } else {
                i += 1;
            }
        }
        if !ticked {
            continue;
        }
        // A new size: said to the engine, which makes a pool for it.
        let s = shown.size();
        if s != size {
            size = s;
            frameshare::send(&engine, &Msg::Size { size }, None)?;
        }
        // The next frame, for this refresh.
        if let Some((generation, index, frame)) = ready.pop_front() {
            // In use before the layer has it: kept by something that is not the screen.
            if let Some(p) = pool.as_mut().filter(|p| p.generation == generation && (index as usize) < p.surfaces.len()) {
                p.kept[index as usize] = p.surfaces[index as usize].is_in_use();
            }
            match pool.as_ref().filter(|p| p.generation == generation).and_then(|p| p.surfaces.get(index as usize)) {
                Some(surface) => {
                    shown.show(surface);
                    note_shown(window, surface);
                    status.frames.fetch_add(1, Ordering::Relaxed);
                    status.last_frame.store(frame as u64, Ordering::Relaxed);
                    *status.size.lock().unwrap() = size;
                    if let Some((g, i)) = on_layer.replace((generation, index)) {
                        leaving.push((g, i, 0));
                    }
                }
                None => {
                    // Of a pool since replaced (a new size): not shown.
                    status.skipped.fetch_add(1, Ordering::Relaxed);
                    frameshare::send(&engine, &Msg::Free { generation, index }, None)?;
                }
            }
        }
    }
    Ok(Ended::Closed)
}
