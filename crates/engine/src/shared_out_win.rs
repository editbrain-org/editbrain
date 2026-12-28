//! A monitor shown by a viewer in another process through shared GPU images, on Windows
//! (docs/shared-display.md, route B; the protocol is crate `frameshare`).
//!
//! As shared_out.rs on Linux: the render thread composites into one of a small pool of
//! images it shares with the viewer, which draws each into its window at the screen's
//! refresh and gives it back; the engine makes no swapchain. Here the images are D3D11
//! textures made by a D3D11 device on the engine's GPU and imported into its Vulkan
//! (compositor::shared_win), the pool's sync one D3D11 fence the frame's submission signals
//! with its value, and each handle is given to the viewer's process (the one the pipe says,
//! which its hello must say too) by DuplicateHandle, its value in the message.
//!
//! The default, as on Linux: EDITBRAIN_DISPLAY=window
//! has the engine present into windows itself instead. The engine's own window and a client's window given to the engine the old
//! way (SetViewer {window}) are drawn by a viewer in the engine's process (crate viewer's
//! d3d.rs), as on Linux; one that never draws hands its window back to the engine to present
//! into itself.
#![allow(dead_code)]

use text::tx;
use std::path::Path;
use std::sync::atomic::{AtomicBool, AtomicU32, Ordering};
use std::sync::mpsc::{Receiver, RecvTimeoutError, Sender, TryRecvError, channel};
use std::sync::{Arc, Mutex, OnceLock};
use std::time::{Duration, Instant};

use anyhow::{Context, Result, anyhow, bail};
use compositor::Gpu;
use compositor::shared_win::{D3d, SharedPool};
use frameshare::{Msg, Pipe};
use platform::duplex::{Closer, Listener, Process};

use crate::render::RenderMsg;

pub(crate) use compositor::shared_win::SharedImage;
pub(crate) use frameshare::{Role, viewer_socket};

/// A window's new size holds this long before a pool is made for it.
const RESIZE_SETTLE: Duration = Duration::from_millis(100);
/// After a viewer stops giving images back (its window hidden or covered): pace by the
/// timer, asking again this often.
const STALL_RETRY: Duration = Duration::from_secs(2);
/// Longest wait for the GPU to finish a frame before it is handed over anyway.
const HANDOFF_WAIT: Duration = Duration::from_secs(5);
/// Longest a viewer may take to say hello.
const HELLO_WAIT: Duration = Duration::from_secs(2);
/// Longest the viewer pipe is waited for while an engine on its way out still holds it.
const VIEWER_PIPE_WAIT: Duration = Duration::from_secs(10);

/// A viewer's connection.
pub(crate) type Stream = Pipe;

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
    writer: Arc<Mutex<Pipe>>,
    from_viewer: Receiver<Msg>,
    /// The viewer's process, which each pool's handles are given to.
    viewer: Process,
    /// The D3D11 device on the GPU, and the GPU it was made on (made again with a new one).
    d3d: D3d,
    d3d_gpu: std::sync::Weak<Gpu>,
    pool: Option<SharedPool>,
    generation: u32,
    free: Vec<usize>,
    size: (u32, u32),
    /// A size the window has changed to, and since when.
    wanted: Option<((u32, u32), Instant)>,
    stalled_until: Option<Instant>,
    handoff: Option<Sender<Handoff>>,
    frame: u32,
    /// The pool's fence's last value signaled (from 0 for each pool).
    value: u64,
    /// Whether the next frame handed over holds a new picture (`new_picture`), and the
    /// recent frames' answers, by frame: a screen that showed the same picture again is
    /// no missed refresh.
    next_new: bool,
    news: std::collections::VecDeque<(u32, bool)>,
    /// What the viewer said the screen did (Msg::Screen), not yet taken (`screen`), and
    /// whether its statistics can be read (None: not said yet).
    said: Vec<ScreenSaid>,
    readable: Option<bool>,
    /// The last frame the screen has shown, as the viewer said.
    through: u32,
}

/// One report of the screen's: from frame `late` on, `repeats` refreshes that showed the
/// image before it again, and `unshown` presents replaced before they were shown; `new`:
/// `late` held a new picture (else the same one again, which no one could see).
#[derive(Clone, Copy, Debug)]
pub(crate) struct ScreenSaid {
    pub late: u32,
    pub repeats: u32,
    pub unshown: u32,
    pub new: bool,
}

/// Frames whose newness is remembered: the screen's reports lag a few behind.
const NEWS_KEPT: usize = 256;

/// The handoff thread's work, in order.
enum Handoff {
    /// Say this frame ready once the GPU has finished it: its submission, generation,
    /// image, frame and fence value.
    Frame(wgpu::SubmissionIndex, u32, usize, u32, u64),
    /// A pool let go of: dropped once every frame sent before it is finished, so its
    /// fence's semaphore is never destroyed with a signal of it still to come.
    Retire(SharedPool),
}

impl SharedOut {
    /// For the viewer on `stream`, which said hello with this window and size. `sync`: the
    /// viewer waits on the pool's fence, which a Windows viewer must.
    pub(crate) fn new(gpu: &Arc<Gpu>, stream: Pipe, window: u32, size: (u32, u32), own: bool, sync: bool) -> Result<SharedOut> {
        ensure_sync(sync)?;
        let pid = stream.client_pid().context("the viewer's process")?;  // not text
        let viewer = Process::open(pid).with_context(|| format!("opening the viewer's process {pid} to give it handles"))?;  // not text
        let d3d = D3d::on(gpu).context("a D3D11 device on the GPU")?;  // not text
        let reader = stream.try_clone()?;
        let (tx, from_viewer) = channel();
        std::thread::Builder::new().name("viewer-in".into()).spawn(move || {
            while let Ok(m) = frameshare::recv(&reader) {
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
            viewer,
            d3d,
            d3d_gpu: Arc::downgrade(gpu),
            pool: None,
            generation: 0,
            free: Vec::new(),
            size: (size.0.max(1), size.1.max(1)),
            wanted: None,
            stalled_until: None,
            handoff: None,
            frame: 0,
            value: 0,
            next_new: true,
            news: std::collections::VecDeque::new(),
            said: Vec::new(),
            readable: None,
            through: 0,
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
        &self.pool.as_ref().expect("a shared pool").images[i]
    }

    /// A pool on `gpu` (again: a new size, or a new device after a lost one), its handles
    /// given to the viewer and sent, and a handoff thread for it.
    pub(crate) fn again(&mut self, gpu: &Arc<Gpu>) -> Result<()> {
        if !std::ptr::eq(self.d3d_gpu.as_ptr(), Arc::as_ptr(gpu)) {
            self.d3d = D3d::on(gpu).context("a D3D11 device on the new GPU device")?;  // not text
            self.d3d_gpu = Arc::downgrade(gpu);
        }
        let pool = SharedPool::new(gpu, &self.d3d, self.size, frameshare::POOL).context("shared images")?;  // not text
        self.generation += 1;
        {
            let w = self.writer.lock().unwrap();
            let uuid = compositor::shared_win::luid_bytes(self.d3d.luid);
            frameshare::send(&w, &Msg::Pool { generation: self.generation, size: self.size, count: frameshare::POOL, format: frameshare::FORMAT_RGBA8, uuid, kind: frameshare::KIND_D3D11 })?;
            // The fence before the images, so the pool is whole with its last image.
            let fence = self.viewer.give(pool.export_fence()?).context("giving the viewer the pool's fence")?;  // not text
            frameshare::send(&w, &Msg::Fence { generation: self.generation, handle: fence })?;
            for (i, img) in pool.images.iter().enumerate() {
                let handle = self.viewer.give(img.export()?).context("giving the viewer an image")?;  // not text
                frameshare::send(&w, &Msg::Image { generation: self.generation, index: i as u32, bytes: img.bytes, handle })?;
            }
        }
        self.retire();
        self.free = (0..pool.images.len()).collect();
        self.pool = Some(pool);
        self.value = 0;
        self.handoff = Some(handoff(gpu.clone(), self.writer.clone()));
        Ok(())
    }

    /// The pool let go of, after the frames already handed to its handoff thread.
    fn retire(&mut self) {
        let Some(old) = self.pool.take() else { return };
        if let Some(h) = self.handoff.take()
            && let Err(e) = h.send(Handoff::Retire(old))
            && let Handoff::Retire(old) = e.0
        {
            // Its thread has gone (only by a panic: it outlives the viewer, see `handoff`).
            drop(old);
        }
    }

    fn take(&mut self, m: Msg) {
        let n = self.pool.as_ref().map_or(0, |p| p.images.len());
        match m {
            Msg::Free { generation, index } if generation == self.generation && (index as usize) < n => {
                if !self.free.contains(&(index as usize)) {
                    self.free.push(index as usize);
                }
            }
            Msg::Size { size } if size.0 > 0 && size.1 > 0 => {
                self.wanted = (size != self.size).then(|| (size, Instant::now()));
            }
            Msg::Screen { readable: false, .. } => self.readable = Some(false),
            Msg::Screen { through, late, repeats, unshown, readable: true } => {
                self.readable = Some(true);
                self.through = through;
                if repeats > 0 || unshown > 0 {
                    let new = self.news.iter().find(|n| n.0 == late).is_none_or(|n| n.1);
                    self.said.push(ScreenSaid { late, repeats, unshown, new });
                }
            }
            _ => {}
        }
    }

    /// Whether the next frame handed over holds a new picture (composited afresh, or the
    /// marks over it drawn otherwise), or the one before again (a still picture is handed
    /// over every refresh).
    pub(crate) fn new_picture(&mut self, new: bool) {
        self.next_new = new;
    }

    /// Whether the viewer can read what the screen did (None: not said yet).
    pub(crate) fn screen_readable(&self) -> Option<bool> {
        self.readable
    }

    /// The last frame handed over.
    pub(crate) fn frame(&self) -> u32 {
        self.frame
    }

    /// Whether the viewer can read what the screen did (None: not said yet), the last frame
    /// it has shown, and what it said since this was last asked.
    pub(crate) fn screen(&mut self) -> (Option<bool>, u32, Vec<ScreenSaid>) {
        (self.readable, self.through, std::mem::take(&mut self.said))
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

    /// Image `i` drawn into (`present_to`): left for the viewer, released, the pool's fence
    /// signaled with the frame's value in the same submission, and handed over once the
    /// GPU has finished it.
    pub(crate) fn shown(&mut self, gpu: &Gpu, i: usize) {
        let Some(pool) = &self.pool else { return };
        let img = &pool.images[i];
        let mut enc = gpu.device.create_command_encoder(&wgpu::CommandEncoderDescriptor { label: Some("shared frame") });
        compositor::shared_win::finish(&mut enc, img);
        // The viewer waits for each Ready's value, so the fence is signaled whatever else
        // fails (a D3D11 wait for a value never signaled would hold its frame for good).
        let release = img.release(gpu).map_err(|e| eprintln!("{} the shared image not released: {e:#}", compositor::gpu::clock())).ok();
        let value = self.value + 1;
        pool.signal_next_submit(gpu, value);
        let at = gpu.queue.submit(std::iter::once(enc.finish()).chain(release));
        if pool.signal_left(gpu) {
            eprintln!("{} a shared frame's fence was not signaled by its submission", compositor::gpu::clock());
        }
        self.value = value;
        self.frame = self.frame.wrapping_add(1);
        if self.news.len() == NEWS_KEPT {
            self.news.pop_front();
        }
        self.news.push_back((self.frame, self.next_new));
        if let Some(h) = &self.handoff {
            let _ = h.send(Handoff::Frame(at, self.generation, i, self.frame, value));
        }
    }

    /// Frames are handed over with the pool's fence, always here (for status and checks).
    pub(crate) fn syncs(&self) -> bool {
        true
    }
}

/// A Windows viewer waits on the pool's fence before reading an image; one that says it
/// can't is refused (its window falls back to window display).
fn ensure_sync(sync: bool) -> Result<()> {
    if !sync {
        bail!("the viewer can't wait on the pool's fence, which the shared display on Windows needs");  // not text
    }
    Ok(())
}

impl Drop for SharedOut {
    fn drop(&mut self) {
        self.retire();
        // The viewer reads the end; the reader thread's read returns.
        self.writer.lock().unwrap().shutdown();
    }
}

/// A thread that says each frame is ready once the GPU has finished it, so the render
/// thread never waits for its own work.
fn handoff(gpu: Arc<Gpu>, writer: Arc<Mutex<Pipe>>) -> Sender<Handoff> {
    let (tx, rx) = channel::<Handoff>();
    let _ = std::thread::Builder::new().name("viewer-out".into()).spawn(move || {
        // Once the viewer has gone frames are still waited for (a retired pool after them).
        let mut gone = false;
        while let Ok(work) = rx.recv() {
            let (at, generation, index, frame, value) = match work {
                Handoff::Frame(at, g, i, f, v) => (at, g, i, f, v),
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
            // image never said ready would never come back.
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
            if !done || gone {
                continue;
            }
            let w = writer.lock().unwrap();
            if frameshare::send(&w, &Msg::Ready { generation, index: index as u32, frame, value }).is_err() {
                gone = true;
            }
        }
    });
    tx
}

/// The viewer pipe's socket path, for status (the pipe's name is made from it).
pub(crate) static SOCKET: OnceLock<String> = OnceLock::new();

/// The engine's own window (its HWND) while a viewer of the engine's own draws it (0: none).
pub(crate) static OWN_WINDOW: AtomicU32 = AtomicU32::new(0);

/// Monitors shown through viewers (shared images), not swapchains of the engine's: the
/// default, as on Linux (docs/shared-display.md); EDITBRAIN_DISPLAY=window for
/// the engine presenting into windows itself. The shell reads the same
/// (editbrain.qt.display_mode).
pub(crate) fn shared_display() -> bool {
    !std::env::var("EDITBRAIN_DISPLAY").is_ok_and(|m| m == "window")
}

/// Take viewers on the pipe beside the engine's: each says which monitor and which window
/// and its process, which must be the pipe's, and is handed to that monitor's render thread.
/// `close_own` closes the engine's own window, which a viewer of the record monitor takes
/// the place of.
pub(crate) fn listen(path: &Path, record: Sender<RenderMsg>, source: Sender<RenderMsg>, close_own: Option<Box<dyn Fn() + Send + Sync>>) -> Result<()> {
    // The engine's own pipe was claimed first, so no other live engine listens on this one;
    // an engine on its way out may still hold it (its viewers' instances go when it exits),
    // as a socket file left by one on Linux: waited for a while.
    let listener = {
        let until = Instant::now() + VIEWER_PIPE_WAIT;
        loop {
            match Listener::bind(path) {
                Err(e) if e.kind() == std::io::ErrorKind::AddrInUse && Instant::now() < until => std::thread::sleep(Duration::from_millis(50)),
                r => break r.with_context(|| format!("making the viewer pipe for {path}", path = path.display()))?,  // not text
            }
        }
    };
    let _ = SOCKET.set(path.display().to_string());
    let _ = CLOSER.set(listener.closer());
    let close_own: Option<Arc<dyn Fn() + Send + Sync>> = close_own.map(|f| Arc::from(f) as Arc<dyn Fn() + Send + Sync>);
    std::thread::Builder::new().name("viewer-socket".into()).spawn(move || {
        while let Some(conn) = listener.accept() {
            if STOPPED.load(Ordering::SeqCst) {
                break;
            }
            let Ok(pipe) = conn else { continue };
            // Each viewer's hello on a thread of its own: one slow to say it holds up no other.
            let (record, source, close_own) = (record.clone(), source.clone(), close_own.clone());
            let _ = std::thread::Builder::new().name("viewer-hello".into()).spawn(move || {
                if let Err(e) = hello(pipe, &record, &source, close_own.as_deref()) {
                    eprintln!("{} a viewer refused: {e:#}", compositor::gpu::clock());
                }
            });
        }
    })?;
    Ok(())
}

/// A viewer's hello, within HELLO_WAIT: checked (its protocol, its process the pipe's) and
/// the viewer handed to its monitor's render thread.
fn hello(pipe: Pipe, record: &Sender<RenderMsg>, source: &Sender<RenderMsg>, close_own: Option<&(dyn Fn() + Send + Sync)>) -> Result<()> {
    // One that says nothing in time is let go of: its read ends.
    let said = Arc::new(AtomicBool::new(false));
    {
        let (said, pipe) = (said.clone(), pipe.clone());
        std::thread::Builder::new().name("viewer-hello-wait".into()).spawn(move || {
            std::thread::sleep(HELLO_WAIT);
            if !said.load(Ordering::SeqCst) {
                pipe.shutdown();
            }
        })?;
    }
    let msg = frameshare::recv(&pipe).context("no hello")?;  // not text
    said.store(true, Ordering::SeqCst);
    let Msg::Hello { version, role, window, size, sync, pid } = msg else { bail!("a viewer must say hello first, not {msg:?}") };  // not text
    if version != frameshare::VERSION {
        bail!("a viewer of protocol {version}; this engine speaks {version2}", version2 = frameshare::VERSION);  // not text
    }
    let theirs = pipe.client_pid().context("the viewer pipe's process")?;  // not text
    if pid != theirs {
        bail!("the viewer says it is process {pid}; the pipe says {theirs}");  // not text
    }
    if role == Role::Scope {
        bail!(tx!("a scope's viewer: on this system a scope is put into the client's own window (SetScopes)"));
    }
    // The engine's own window, drawn by a viewer of the engine's own.
    let own = role == Role::Record && window != 0 && window == OWN_WINDOW.load(Ordering::SeqCst);
    let to = if role == Role::Source { source } else { record };
    to.send(RenderMsg::Shared { stream: pipe, window, size, own, sync }).map_err(|_| anyhow!("the monitor's render thread has stopped"))?;  // not text
    if role == Role::Record
        && !own
        && let Some(close) = close_own
    {
        close();
    }
    Ok(())
}

static CLOSER: OnceLock<Closer> = OnceLock::new();
static STOPPED: AtomicBool = AtomicBool::new(false);

/// Take no more viewers (the engine stopping): the pipe's listener shut, so a viewer asking
/// now is refused at once rather than reaching an engine on its way out.
pub(crate) fn stop_listening() {
    STOPPED.store(true, Ordering::SeqCst);
    if let Some(c) = CLOSER.get() {
        c.close();
    }
}

/// A viewer in the engine's process (the engine's own window, a window given to it), and
/// how one ended.
pub(crate) use editbrain_viewer::{End, Viewer};

#[cfg(test)]
mod tests {
    use super::*;
    use std::os::windows::io::{AsRawHandle, OwnedHandle};
    use windows::Win32::Foundation::HANDLE;
    use windows::Win32::Graphics::Direct3D11::{
        D3D11_CPU_ACCESS_READ, D3D11_MAP_READ, D3D11_MAPPED_SUBRESOURCE, D3D11_TEXTURE2D_DESC, D3D11_USAGE_STAGING, ID3D11Device5, ID3D11DeviceContext4, ID3D11Fence, ID3D11Texture2D,
    };
    use windows::core::Interface;

    /// A viewer's D3D11 side, opening what it was given.
    struct Side {
        device: ID3D11Device5,
        ctx: ID3D11DeviceContext4,
        fence: Option<ID3D11Fence>,
        images: Vec<ID3D11Texture2D>,
    }

    impl Side {
        fn fence(&mut self, h: OwnedHandle) {
            // SAFETY: a fence handle given to this process.
            unsafe { self.device.OpenSharedFence(HANDLE(h.as_raw_handle()), &mut self.fence).unwrap() };
        }

        fn image(&mut self, h: OwnedHandle) {
            // SAFETY: a texture handle given to this process.
            self.images.push(unsafe { self.device.OpenSharedResource1(HANDLE(h.as_raw_handle())).unwrap() });
        }

        /// Image `i`'s first pixel, once the fence reaches `value`.
        fn pixel(&self, i: usize, value: u64) -> [u8; 4] {
            // SAFETY: plain D3D11 calls on this side's own objects.
            unsafe {
                self.ctx.Wait(self.fence.as_ref().unwrap(), value).unwrap();
                let mut desc = D3D11_TEXTURE2D_DESC::default();
                self.images[i].GetDesc(&mut desc);
                desc.Usage = D3D11_USAGE_STAGING;
                desc.BindFlags = 0;
                desc.MiscFlags = 0;
                desc.CPUAccessFlags = D3D11_CPU_ACCESS_READ.0 as u32;
                let mut staging = None;
                self.device.CreateTexture2D(&desc, None, Some(&mut staging)).unwrap();
                let staging = staging.unwrap();
                self.ctx.CopyResource(&staging, &self.images[i]);
                let mut m = D3D11_MAPPED_SUBRESOURCE::default();
                self.ctx.Map(&staging, 0, D3D11_MAP_READ, 0, Some(&mut m)).unwrap();
                let px = std::slice::from_raw_parts(m.pData as *const u8, 4).try_into().unwrap();
                self.ctx.Unmap(&staging, 0);
                px
            }
        }
    }

    /// Image `i` filled with `c`, as a pass of the render thread's would draw it.
    fn fill(gpu: &Gpu, s: &SharedOut, i: usize, c: wgpu::Color) {
        let mut enc = gpu.device.create_command_encoder(&Default::default());
        let view = s.image(i).texture.create_view(&Default::default());
        let _ = enc.begin_render_pass(&wgpu::RenderPassDescriptor {
            label: None,
            color_attachments: &[Some(wgpu::RenderPassColorAttachment { view: &view, depth_slice: None, resolve_target: None, ops: wgpu::Operations { load: wgpu::LoadOp::Clear(c), store: wgpu::StoreOp::Store } })],
            ..Default::default()
        });
        gpu.queue.submit([enc.finish()]);
    }

    /// A viewer (here a thread of this process, through the pipe as another process would)
    /// says hello, is given the pool's fence and images by handle, opens them in D3D11,
    /// and reads each frame after waiting for its Ready's value; a new size brings a new
    /// pool. The listener hands it to the record monitor's thread and refuses a hello whose
    /// pid isn't the pipe's.
    #[test]
    fn a_viewer_is_given_a_pool_and_shown_frames() {
        let gpu = Arc::new(Gpu::new().unwrap());
        let path = std::env::temp_dir().join(format!("eb-shared-out-{}.viewer", std::process::id()));
        let (record, from_listener) = channel();
        let (source, _from_source) = channel();
        listen(&path, record, source, None).unwrap();
        // A hello with another process's pid: refused, nothing handed on.
        let liar = Pipe::connect(&path).unwrap();
        frameshare::send(&liar, &Msg::Hello { version: frameshare::VERSION, role: Role::Record, window: 5, size: (64, 36), sync: true, pid: 4 }).unwrap();
        assert!(matches!(from_listener.recv_timeout(Duration::from_millis(500)), Err(RecvTimeoutError::Timeout)));
        drop(liar);

        let viewer = Pipe::connect(&path).unwrap();
        frameshare::send(&viewer, &Msg::Hello { version: frameshare::VERSION, role: Role::Record, window: 7, size: (64, 36), sync: true, pid: std::process::id() }).unwrap();
        let RenderMsg::Shared { stream, window, size, own, sync } = from_listener.recv_timeout(Duration::from_secs(5)).unwrap() else { panic!("a viewer for the record monitor expected") };
        assert_eq!((window, size, own, sync), (7, (64, 36), false, true));
        let mut out = SharedOut::new(&gpu, stream, window, size, own, sync).unwrap();

        // The viewer's side of the pool.
        let device = {
            // The viewer opens a device of its own on the LUID the pool says.
            let Msg::Pool { generation: 1, size: (64, 36), count, kind, uuid, .. } = frameshare::recv(&viewer).unwrap() else { panic!("a pool expected") };
            assert_eq!((count, kind), (frameshare::POOL, frameshare::KIND_D3D11));
            let luid = u64::from_le_bytes(uuid[..8].try_into().unwrap());
            assert_eq!(luid, compositor::shared_win::device_luid(&gpu).unwrap());
            test_device(luid)
        };
        // SAFETY: the device's own immediate context.
        let ctx = unsafe { device.GetImmediateContext().unwrap() }.cast().unwrap();
        let mut side = Side { ctx, device, fence: None, images: Vec::new() };
        let take_pool = |side: &mut Side, generation: u32| {
            let Msg::Fence { generation: g, handle } = frameshare::recv(&viewer).unwrap() else { panic!("the fence expected") };
            assert_eq!(g, generation);
            // SAFETY: given to this process, taken once.
            side.fence(unsafe { platform::duplex::take(handle) });
            side.images.clear();
            for i in 0..frameshare::POOL {
                let Msg::Image { generation: g, index, handle, .. } = frameshare::recv(&viewer).unwrap() else { panic!("an image expected") };
                assert_eq!((g, index), (generation, i));
                // SAFETY: as the fence's.
                side.image(unsafe { platform::duplex::take(handle) });
            }
        };
        take_pool(&mut side, 1);

        // Three frames, each read after its Ready's value, each image given back.
        for (n, colour) in [(wgpu::Color::RED, [255, 0, 0, 255]), (wgpu::Color::GREEN, [0, 255, 0, 255]), (wgpu::Color::BLUE, [0, 0, 255, 255])].into_iter().enumerate() {
            let Next::Image(i) = out.next(&gpu, Duration::from_secs(2)) else { panic!("an image expected") };
            fill(&gpu, &out, i, colour.0);
            out.shown(&gpu, i);
            let Msg::Ready { generation: 1, index, frame, value } = frameshare::recv(&viewer).unwrap() else { panic!("a ready expected") };
            assert_eq!((index as usize, frame, value), (i, n as u32 + 1, n as u64 + 1));
            assert_eq!(side.pixel(i, value), colour.1);
            frameshare::send(&viewer, &Msg::Free { generation: 1, index }).unwrap();
        }

        // A new size: a new pool once it has held (from when the render thread first sees it).
        frameshare::send(&viewer, &Msg::Size { size: (80, 45) }).unwrap();
        std::thread::sleep(Duration::from_millis(50));
        let Next::Image(_) = out.next(&gpu, Duration::from_secs(2)) else { panic!("an image expected") };
        assert_eq!(out.size(), (64, 36));
        std::thread::sleep(RESIZE_SETTLE + Duration::from_millis(50));
        let Next::Image(i) = out.next(&gpu, Duration::from_secs(2)) else { panic!("an image expected") };
        assert_eq!(out.size(), (80, 45));
        let Msg::Pool { generation: 2, size: (80, 45), .. } = frameshare::recv(&viewer).unwrap() else { panic!("a second pool expected") };
        take_pool(&mut side, 2);
        fill(&gpu, &out, i, wgpu::Color::WHITE);
        out.shown(&gpu, i);
        let Msg::Ready { generation: 2, value: 1, .. } = frameshare::recv(&viewer).unwrap() else { panic!("the new pool's first frame expected") };
        assert_eq!(side.pixel(i, 1), [255, 255, 255, 255]);

        // The engine letting the viewer go: the viewer reads the end.
        drop(out);
        assert_eq!(frameshare::recv(&viewer).unwrap_err().kind(), std::io::ErrorKind::UnexpectedEof);
        stop_listening();
    }

    /// A D3D11 device on the adapter `luid`, as the viewer makes.
    fn test_device(luid: u64) -> ID3D11Device5 {
        use windows::Win32::Foundation::LUID;
        use windows::Win32::Graphics::Direct3D::D3D_DRIVER_TYPE_UNKNOWN;
        use windows::Win32::Graphics::Direct3D11::{D3D11_CREATE_DEVICE_FLAG, D3D11_SDK_VERSION, D3D11CreateDevice};
        use windows::Win32::Graphics::Dxgi::{CreateDXGIFactory2, DXGI_CREATE_FACTORY_FLAGS, IDXGIAdapter, IDXGIFactory4};
        // SAFETY: plain DXGI and D3D11 creation.
        unsafe {
            let factory: IDXGIFactory4 = CreateDXGIFactory2(DXGI_CREATE_FACTORY_FLAGS(0)).unwrap();
            let adapter: IDXGIAdapter = factory.EnumAdapterByLuid(LUID { LowPart: luid as u32, HighPart: (luid >> 32) as i32 }).unwrap();
            let mut dev = None;
            D3D11CreateDevice(&adapter, D3D_DRIVER_TYPE_UNKNOWN, Default::default(), D3D11_CREATE_DEVICE_FLAG(0), None, D3D11_SDK_VERSION, Some(&mut dev), None, None).unwrap();
            dev.unwrap().cast().unwrap()
        }
    }
}
