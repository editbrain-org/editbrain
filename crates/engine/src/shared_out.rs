//! A monitor shown by a viewer in another process through shared GPU images
//! (docs/shared-display.md; the protocol is crate `frameshare`).
//!
//! The render thread composites into one of a small pool of images it shares with the
//! viewer, and the viewer draws each into its window at the screen's refresh and gives
//! it back. The engine makes no swapchain: a window can be resized, hidden or destroyed
//! without the engine's GPU device having anything to do with it (making and
//! destroying swapchains had this NVIDIA driver lose the device or crash:
//! docs/shared-display.md).
//!
//! Pacing is as with a swapchain: the next pass starts when an image is free, and the
//! viewer gives one back each refresh, so the measured rate is the viewer's screen's.

#[cfg(not(target_os = "macos"))]
use text::tx;
use std::os::fd::AsRawFd;
use std::os::unix::net::UnixStream;
use std::path::Path;
use std::sync::mpsc::{Receiver, RecvTimeoutError, Sender, TryRecvError, channel};
use std::sync::atomic::{AtomicU32, Ordering};
use std::sync::{Arc, Mutex, OnceLock};
use std::time::{Duration, Instant};

use anyhow::{Context, Result, anyhow, bail};
use compositor::Gpu;
use compositor::shared::SharedImage;
use frameshare::Msg;

use crate::render::RenderMsg;

/// A window's new size holds this long before a pool is made for it.
const RESIZE_SETTLE: Duration = Duration::from_millis(100);
/// After a viewer stops giving images back (its window hidden or covered): pace by the
/// timer, asking again this often.
const STALL_RETRY: Duration = Duration::from_secs(2);
/// Longest wait for the GPU to finish a frame before it is handed over anyway.
const HANDOFF_WAIT: Duration = Duration::from_secs(5);

/// A viewer's connection.
pub(crate) type Stream = UnixStream;

pub(crate) use editbrain_viewer::{End, Viewer};
pub(crate) use frameshare::{Role, viewer_socket};

/// What the next pass draws into.
pub(crate) enum Next {
    /// This image of the pool.
    Image(usize),
    /// None free in time: pace by the timer; `first` the first time since it was.
    Stalled { first: bool },
    /// The viewer has gone.
    Gone(String),
}

pub(crate) struct SharedOut {
    window: u32,
    /// The engine's own window (status says no client's window).
    own: bool,
    writer: Arc<Mutex<UnixStream>>,
    from_viewer: Receiver<Msg>,
    pool: Vec<SharedImage>,
    generation: u32,
    free: Vec<usize>,
    size: (u32, u32),
    /// A size the window has changed to, and since when.
    wanted: Option<((u32, u32), Instant)>,
    stalled_until: Option<Instant>,
    handoff: Option<Sender<Handoff>>,
    frame: u32,
    /// Frames handed over with a semaphore each (the viewer waits on it in GL, and this
    /// device can export one): see crate frameshare.
    sync: bool,
    /// macOS: the viewer's port, which each image's surface port is sent to (frameshare::mach).
    #[cfg(target_os = "macos")]
    viewer_port: frameshare::mach::SendRight,
}

/// The handoff thread's work, in order.
enum Handoff {
    /// Say this frame ready once the GPU has finished it.
    Frame(wgpu::SubmissionIndex, u32, usize, u32, Instant),
    /// A pool let go of: dropped once every frame sent before it is finished, so no
    /// image's semaphore is destroyed with a signal of it still to come.
    Retire(Vec<SharedImage>),
}

impl SharedOut {
    pub(crate) fn new(gpu: &Arc<Gpu>, stream: UnixStream, window: u32, size: (u32, u32), own: bool, sync: bool) -> Result<SharedOut> {
        // macOS: the port the viewer at the other end of the socket gave the engine's service
        // for this window (its hello on the socket was checked to be that process's).
        #[cfg(target_os = "macos")]
        let viewer_port = mac::port_for(frameshare::mach::peer_pid(&stream)?, window, mac::HELLO_WAIT)?;
        stream.set_read_timeout(None)?;
        let reader = stream.try_clone()?;
        let (tx, from_viewer) = channel();
        std::thread::Builder::new().name("viewer-in".into()).spawn(move || {
            // macOS: in the render thread's class, which waits on what this reads (an image
            // given back); in the default class a busy machine holds it off for a refresh.
            #[cfg(target_os = "macos")]
            let _ = platform::thread::raise_self(crate::priority::RENDER_NICE);
            while let Ok((m, _)) = frameshare::recv(&reader) {
                if tx.send(m).is_err() {
                    break;
                }
            }
        })?;
        let mut s = SharedOut {
            window,
            own,
            writer: Arc::new(Mutex::new(stream)),
            from_viewer,
            pool: Vec::new(),
            generation: 0,
            free: Vec::new(),
            size: (size.0.max(1), size.1.max(1)),
            wanted: None,
            stalled_until: None,
            handoff: None,
            frame: 0,
            sync: sync && gpu.semaphores,
            #[cfg(target_os = "macos")]
            viewer_port,
        };
        s.again(gpu)?;
        Ok(s)
    }

    pub(crate) fn window(&self) -> u32 {
        self.window
    }

    /// The client's window, as status says it: 0 for the engine's own.
    pub(crate) fn client_window(&self) -> u32 {
        if self.own { 0 } else { self.window }
    }

    pub(crate) fn size(&self) -> (u32, u32) {
        self.size
    }

    pub(crate) fn image(&self, i: usize) -> &SharedImage {
        &self.pool[i]
    }

    /// A pool on `gpu` (again: a new size, or a new device after a lost one), sent to the
    /// viewer, and a handoff thread for it.
    pub(crate) fn again(&mut self, gpu: &Arc<Gpu>) -> Result<()> {
        let uuid = compositor::shared::device_uuid(gpu)?;
        let pool = (0..frameshare::POOL).map(|_| SharedImage::new(gpu, self.size)).collect::<Result<Vec<_>>>().context("shared images")?;  // not text
        self.generation += 1;
        // macOS: IOSurfaces, each by its Mach port to the viewer's, sent before the image's
        // message on the socket so the viewer has it when that comes (no semaphores).
        #[cfg(target_os = "macos")]
        {
            let w = self.writer.lock().unwrap();
            frameshare::send(&w, &Msg::Pool { generation: self.generation, size: self.size, count: frameshare::POOL, format: frameshare::FORMAT_BGRA8, uuid, kind: frameshare::KIND_IOSURFACE }, None)?;
            for (i, img) in pool.iter().enumerate() {
                let port = frameshare::mach::SendRight::from_raw(img.export(gpu)?.into_raw());
                frameshare::mach::send_port(&self.viewer_port, self.generation, i as u32, port).context("an image's surface to the viewer")?;  // not text
                frameshare::send(&w, &Msg::Image { generation: self.generation, index: i as u32, bytes: img.bytes, handle: 0 }, None)?;
            }
        }
        #[cfg(not(target_os = "macos"))]
        {
            let w = self.writer.lock().unwrap();
            frameshare::send(&w, &Msg::Pool { generation: self.generation, size: self.size, count: frameshare::POOL, format: frameshare::FORMAT_RGBA8, uuid, kind: frameshare::KIND_OPAQUE_FD }, None)?;
            for (i, img) in pool.iter().enumerate() {
                // Each image's semaphore before it, so the pool is whole with its last image.
                if self.sync {
                    let sem = img.export_semaphore(gpu)?.ok_or_else(|| anyhow!("a shared image without its semaphore"))?;  // not text
                    frameshare::send(&w, &Msg::Semaphore { generation: self.generation, index: i as u32 }, Some(sem.as_raw_fd()))?;
                }
                let fd = img.export(gpu)?;
                frameshare::send(&w, &Msg::Image { generation: self.generation, index: i as u32, bytes: img.bytes, handle: 0 }, Some(fd.as_raw_fd()))?;
            }
        }
        self.retire();
        self.pool = pool;
        self.free = (0..self.pool.len()).collect();
        self.handoff = Some(handoff(gpu.clone(), self.writer.clone()));
        Ok(())
    }

    /// The pool let go of, after the frames already handed to its handoff thread.
    fn retire(&mut self) {
        let old = std::mem::take(&mut self.pool);
        if let Some(h) = self.handoff.take()
            && let Err(e) = h.send(Handoff::Retire(old))
            && let Handoff::Retire(old) = e.0
        {
            // Its thread has gone (only by a panic: it outlives the viewer, see `handoff`).
            drop(old);
        }
    }

    fn take(&mut self, m: Msg) {
        match m {
            Msg::Free { generation, index } if generation == self.generation && (index as usize) < self.pool.len() => {
                if !self.free.contains(&(index as usize)) {
                    self.free.push(index as usize);
                }
            }
            Msg::Size { size } if size.0 > 0 && size.1 > 0 => {
                self.wanted = (size != self.size).then(|| (size, Instant::now()));
            }
            _ => {}
        }
    }

    /// The image the next pass draws into: free at once, or within `wait`.
    pub(crate) fn next(&mut self, gpu: &Arc<Gpu>, wait: Duration) -> Next {
        loop {
            match self.from_viewer.try_recv() {
                Ok(m) => self.take(m),
                Err(TryRecvError::Empty) => break,
                Err(TryRecvError::Disconnected) => return Next::Gone("the viewer went".into()),
            }
        }
        // A new size that has held: a pool for it (images still out come back to the
        // old pool, and are let go).
        if let Some((size, since)) = self.wanted
            && since.elapsed() >= RESIZE_SETTLE
        {
            self.wanted = None;
            self.size = size;
            if let Err(e) = self.again(gpu) {
                return Next::Gone(format!("no images at the window's new size {}x{}: {e:#}", size.0, size.1));
            }
        }
        if let Some(i) = self.pop() {
            return Next::Image(i);
        }
        if self.stalled_until.is_some_and(|t| Instant::now() < t) {
            return Next::Stalled { first: false };
        }
        let until = Instant::now() + wait;
        loop {
            let left = until.saturating_duration_since(Instant::now());
            match self.from_viewer.recv_timeout(left) {
                Ok(m) => {
                    self.take(m);
                    if let Some(i) = self.pop() {
                        return Next::Image(i);
                    }
                }
                Err(RecvTimeoutError::Timeout) => {
                    self.stalled_until = Some(Instant::now() + STALL_RETRY);
                    return Next::Stalled { first: true };
                }
                Err(RecvTimeoutError::Disconnected) => return Next::Gone("the viewer went".into()),
            }
        }
    }

    fn pop(&mut self) -> Option<usize> {
        let i = (!self.free.is_empty()).then(|| self.free.remove(0))?;
        self.stalled_until = None;
        Some(i)
    }

    /// Image `i` drawn into (`present_to`): left for the viewer and handed over once the
    /// GPU has finished it.
    pub(crate) fn shown(&mut self, gpu: &Gpu, i: usize) {
        let img = &self.pool[i];
        let mut enc = gpu.device.create_command_encoder(&wgpu::CommandEncoderDescriptor { label: Some("shared frame") });
        compositor::shared::finish(&mut enc, img);
        let at = if self.sync {
            // Released to the outside world and its semaphore signaled, in one submission
            // after the frame's: the viewer waits on the semaphore for each Ready, so it is
            // signaled whatever else fails (a GL wait on one never signaled would hang).
            let release = img.release(gpu).map_err(|e| eprintln!("{} the shared image not released: {e:#}", compositor::gpu::clock())).ok();
            img.signal_next_submit(gpu);
            let at = gpu.queue.submit(std::iter::once(enc.finish()).chain(release));
            if img.signal_left(gpu) {
                eprintln!("{} a shared frame's semaphore was not signaled by its submission", compositor::gpu::clock());
            }
            at
        } else {
            gpu.queue.submit([enc.finish()])
        };
        self.frame = self.frame.wrapping_add(1);
        if let Some(h) = &self.handoff {
            let _ = h.send(Handoff::Frame(at, self.generation, i, self.frame, Instant::now()));
        }
    }

    /// Whether frames are handed over with semaphores (for status and checks).
    pub(crate) fn syncs(&self) -> bool {
        self.sync
    }
}

impl Drop for SharedOut {
    fn drop(&mut self) {
        self.retire();
        // The viewer reads the end; the reader thread's read returns.
        let _ = self.writer.lock().unwrap().shutdown(std::net::Shutdown::Both);
    }
}

/// The longest a frame for a viewer took from its submission to the GPU finishing it,
/// in microseconds, since last reset: counted on macOS, 0 elsewhere.
static MAX_GPU_US: std::sync::atomic::AtomicU64 = std::sync::atomic::AtomicU64::new(0);

pub(crate) fn max_gpu_us() -> u64 {
    MAX_GPU_US.load(Ordering::Relaxed)
}

pub(crate) fn reset_max_gpu() {
    MAX_GPU_US.store(0, Ordering::Relaxed);
}

/// A thread that says each frame is ready once the GPU has finished it, so the render
/// thread never waits for its own work.
fn handoff(gpu: Arc<Gpu>, writer: Arc<Mutex<UnixStream>>) -> Sender<Handoff> {
    let (tx, rx) = channel::<Handoff>();
    let _ = std::thread::Builder::new().name("viewer-out".into()).spawn(move || {
        // macOS: in the render thread's class, as the viewer-in thread is: a frame said
        // ready late is shown a refresh late.
        #[cfg(target_os = "macos")]
        let _ = platform::thread::raise_self(crate::priority::RENDER_NICE);
        // Once the viewer has gone frames are still waited for (a retired pool after them).
        let mut gone = false;
        while let Ok(work) = rx.recv() {
            let (at, generation, index, frame, submitted) = match work {
                Handoff::Frame(at, g, i, f, t) => (at, g, i, f, t),
                Handoff::Retire(pool) => {
                    drop(pool);
                    continue;
                }
            };
            // wgpu panics polling a lost device, and the poll that finds the loss panics too.
            if gpu.lost() {
                continue;
            }
            // Until it is done, or the device is found lost (a new pool comes then): an
            // image never said ready would never come back. The driver can take seconds to
            // say a device is lost.
            let mut waited = Duration::ZERO;
            let done = loop {
                let r = std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| {
                    gpu.device.poll(wgpu::PollType::Wait { submission_index: Some(at.clone()), timeout: Some(HANDOFF_WAIT) }).is_ok()
                }));
                if gpu.lost() || r.is_err() {
                    break false;
                }
                if matches!(r, Ok(true)) {
                    break true;
                }
                waited += HANDOFF_WAIT;
                eprintln!("{} a frame for the viewer still not finished on the GPU after {waited:?}", compositor::gpu::clock());
            };
            if !done {
                continue;
            }
            // macOS: how long the GPU took over the frame, the longest kept for the render
            // statistics (the engine waits for it there before saying the frame is ready).
            if cfg!(target_os = "macos") {
                MAX_GPU_US.fetch_max(submitted.elapsed().as_micros() as u64, Ordering::Relaxed);
            }
            if gone {
                continue;
            }
            let w = writer.lock().unwrap();
            if frameshare::send(&w, &Msg::Ready { generation, index: index as u32, frame, value: 0 }, None).is_err() {
                gone = true;
            }
        }
    });
    tx
}

/// The viewer socket's path, for status.
pub(crate) static SOCKET: OnceLock<String> = OnceLock::new();

/// The engine's own window's X11 id while a viewer of the engine's own draws it (0: none).
pub(crate) static OWN_WINDOW: AtomicU32 = AtomicU32::new(0);

/// Monitors shown through viewers (shared images), not swapchains of the engine's: the
/// default; EDITBRAIN_DISPLAY=window for the engine presenting into windows itself.
/// The shell reads the same (editbrain.qt.display_mode).
pub(crate) fn shared_display() -> bool {
    !std::env::var("EDITBRAIN_DISPLAY").is_ok_and(|m| m == "window")
}

/// Take viewers on the socket beside the engine's: each says which monitor and which
/// window, and is handed to that monitor's render thread. `close_own` closes the
/// engine's own window, which a viewer of the record monitor takes the place of.
pub(crate) fn listen(path: &Path, record: Sender<RenderMsg>, source: Sender<RenderMsg>, close_own: Option<Box<dyn Fn() + Send + Sync>>) -> Result<()> {
    // Left by an engine that died: the engine's own socket was claimed first, so no
    // other engine answers on this one.
    let _ = std::fs::remove_file(path);
    let listener = std::os::unix::net::UnixListener::bind(path).with_context(|| format!("binding the viewer socket {path}", path = path.display()))?;  // not text
    let _ = SOCKET.set(path.display().to_string());
    let _ = LISTENER.set(listener.try_clone()?);
    #[cfg(target_os = "macos")]
    mac::serve(path)?;
    let close_own: Option<Arc<dyn Fn() + Send + Sync>> = close_own.map(|f| Arc::from(f) as Arc<dyn Fn() + Send + Sync>);
    std::thread::Builder::new().name("viewer-socket".into()).spawn(move || {
        for conn in listener.incoming() {
            if STOPPED.load(Ordering::SeqCst) {
                break;
            }
            let Ok(stream) = conn else { continue };
            // Each viewer's hello on a thread of its own: one slow to say it holds up no other.
            let (record, source, close_own) = (record.clone(), source.clone(), close_own.clone());
            let _ = std::thread::Builder::new().name("viewer-hello".into()).spawn(move || {
                let r = (|| -> Result<()> {
                    stream.set_read_timeout(Some(Duration::from_secs(2)))?;
                    let (msg, _) = frameshare::recv(&stream)?;
                    let Msg::Hello { version, role, window, size, sync, pid } = msg else { bail!("a viewer must say hello first, not {msg:?}") };  // not text
                    if version != frameshare::VERSION {
                        bail!("a viewer of protocol {version}; this engine speaks {version2}", version2 = frameshare::VERSION);  // not text
                    }
                    // macOS: the process it says it is, the one at the socket's other end (its
                    // surfaces go to the port that process gives, frameshare::mach).
                    #[cfg(target_os = "macos")]
                    {
                        let peer = frameshare::mach::peer_pid(&stream)?;
                        if pid != peer {
                            bail!("a viewer saying it is process {pid}, from process {peer}");  // not text
                        }
                    }
                    #[cfg(not(target_os = "macos"))]
                    let _ = pid;
                    // A scope's viewer: to the scopes thread, with the port its process gave.
                    #[cfg(target_os = "macos")]
                    if role == Role::Scope {
                        let port = mac::port_for(pid, window, mac::HELLO_WAIT)?;
                        stream.set_read_timeout(None)?;
                        crate::scope::viewer(crate::scope::ScopeViewer { stream, window, size, port });
                        return Ok(());
                    }
                    #[cfg(not(target_os = "macos"))]
                    if role == Role::Scope {
                        bail!(tx!("a scope's viewer: on this system a scope is put into the client's own window (SetScopes)"));
                    }
                    // The engine's own window, drawn by a viewer of the engine's own.
                    let own = role == Role::Record && window != 0 && window == OWN_WINDOW.load(Ordering::SeqCst);
                    let to = if role == Role::Source { &source } else { &record };
                    to.send(RenderMsg::Shared { stream, window, size, own, sync }).map_err(|_| anyhow!("the monitor's render thread has stopped"))?;  // not text
                    if role == Role::Record
                        && !own
                        && let Some(close) = &close_own
                    {
                        // Said when it closes one.
                        let mine = OWN_WINDOW.load(Ordering::SeqCst);
                        if mine != 0 {
                            eprintln!("{} the engine's own window {mine:#x} closes: a viewer of window {window:#x} takes the record monitor's picture", compositor::gpu::clock());
                        }
                        close();
                    }
                    Ok(())
                })();
                if let Err(e) = r {
                    eprintln!("{} a viewer refused: {e:#}", compositor::gpu::clock());
                }
            });
        }
    })?;
    Ok(())
}

static LISTENER: OnceLock<std::os::unix::net::UnixListener> = OnceLock::new();
static STOPPED: std::sync::atomic::AtomicBool = std::sync::atomic::AtomicBool::new(false);

/// Take no more viewers (the engine stopping): the socket's file removed and its
/// listener shut, so a viewer asking now is refused at once rather than reaching an
/// engine on its way out.
pub(crate) fn stop_listening() {
    STOPPED.store(true, Ordering::SeqCst);
    if let Some(path) = SOCKET.get() {
        let _ = std::fs::remove_file(path);
    }
    if let Some(l) = LISTENER.get() {
        // The Linux backend's socket (images' memory handed over it as descriptors): what a
        // Windows backend shares and listens on will be its own.
        // SAFETY: shutdown(2) on the listener's own descriptor, which stays open.
        unsafe { libc::shutdown(std::os::fd::AsRawFd::as_raw_fd(l), libc::SHUT_RDWR) };
    }
    // macOS: the viewers' Mach service let go of now, before the engine says it is
    // stopping and StopEngine is answered, so an engine started at once on the same socket
    // finds its name free rather than racing this process's exit.
    #[cfg(target_os = "macos")]
    mac::close();
}

/// macOS: the engine's Mach service beside the viewer socket, and the ports viewers give it
/// (frameshare::mach). A viewer's hello on the socket and its port on the service come in
/// either order; each port waits here, by the process the kernel says sent it and the window
/// it named, until that viewer's monitor takes it.
#[cfg(target_os = "macos")]
mod mac {
    use std::path::Path;
    use std::sync::atomic::{AtomicBool, Ordering};
    use std::sync::{Condvar, Mutex};
    use std::thread::JoinHandle;
    use std::time::{Duration, Instant};

    use anyhow::{Result, anyhow};
    use frameshare::mach::{Service, SendRight};

    /// How long a monitor waits for its viewer's port after the viewer's hello.
    pub(super) const HELLO_WAIT: Duration = Duration::from_secs(2);
    /// A port no monitor has taken is let go after this long.
    const KEPT: Duration = Duration::from_secs(10);

    /// (pid, window, when it came, the port).
    static PORTS: Mutex<Vec<(u32, u32, Instant, SendRight)>> = Mutex::new(Vec::new());
    static CAME: Condvar = Condvar::new();
    /// The thread holding the service, and the word for it to let go (`close`).
    static SERVING: Mutex<Option<JoinHandle<()>>> = Mutex::new(None);
    static CLOSING: AtomicBool = AtomicBool::new(false);
    /// How often the thread looks up from waiting for a hello to see whether to let go.
    const LOOK_UP: Duration = Duration::from_millis(50);

    /// The service for the viewer socket at `path`, and a thread taking viewers' ports on it.
    pub(super) fn serve(path: &Path) -> Result<()> {
        let service = Service::register(path).map_err(|e| anyhow!("the viewers' Mach service: {e}"))?;  // not text
        let serving = std::thread::Builder::new().name("viewer-ports".into()).spawn(move || {
            // Ended by `close`: the service dropped with the thread, its receive right
            // destroyed and so its name in bootstrap let go.
            while !CLOSING.load(Ordering::SeqCst) {
                match service.hello(Some(LOOK_UP)) {
                    Ok(Some(h)) => {
                        let mut ports = PORTS.lock().unwrap();
                        ports.retain(|p| p.2.elapsed() < KEPT && !(p.0 == h.pid && p.1 == h.window));
                        ports.push((h.pid, h.window, Instant::now(), h.port));
                        CAME.notify_all();
                    }
                    Ok(None) => {}
                    Err(e) => eprintln!("{} a viewer's port refused: {e}", compositor::gpu::clock()),
                }
            }
        })?;
        *SERVING.lock().unwrap() = Some(serving);
        Ok(())
    }

    /// Let go of the service (StopEngine): back once its receive right is destroyed, within
    /// LOOK_UP. Nothing if it was never made or is let go already.
    pub(super) fn close() {
        CLOSING.store(true, Ordering::SeqCst);
        if let Some(t) = SERVING.lock().unwrap().take() {
            let _ = t.join();
        }
    }

    /// The port process `pid` gave for `window`, waiting up to `wait` for it to come.
    pub(super) fn port_for(pid: u32, window: u32, wait: Duration) -> Result<SendRight> {
        let until = Instant::now() + wait;
        let mut ports = PORTS.lock().unwrap();
        loop {
            if let Some(i) = ports.iter().position(|p| p.0 == pid && p.1 == window) {
                return Ok(ports.swap_remove(i).3);
            }
            let left = until.saturating_duration_since(Instant::now());
            if left.is_zero() {
                return Err(anyhow!("no Mach port from the viewer of window {window:#x} (process {pid})"));  // not text
            }
            ports = CAME.wait_timeout(ports, left).unwrap().0;
        }
    }
}
