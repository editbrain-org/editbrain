//! The render thread: once per display refresh, tick the pacer, upload whatever frames
//! changed, composite, and present. With a window it is paced by the swapchain (FIFO,
//! so `get_current_texture` returns once per vsync); without one, by a timer.
//!
//! The window is the engine's own viewer or one a client owns, given by its id (X11's,
//! or an HWND on Windows):
//! the engine presents into it with a swapchain of its own, so either way the picture
//! is paced to the vsync of the screen the window is on. That refresh is measured from
//! the swapchain rather than asked of the screen, so moving the window to a screen of
//! another rate, or changing the screen's mode, is followed within a second.

use text::tx;
use std::sync::mpsc::{Receiver, RecvTimeoutError, Sender};
use std::sync::atomic::{AtomicBool, AtomicU64, Ordering};
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant};

use anyhow::Result;
use compositor::{Compositor, CompositorStats, Gpu, LayerSpec, Placement, Stager, StagerStats, WorkingSpace};
use media::correct::Grade;
use transport::{Limit, Pacer, StageFeed};
use winit::window::Window;

use crate::client_window::Display;

pub enum RenderMsg {
    Session { pacer: Pacer, specs: Vec<LayerSpec>, canvas: (u32, u32) },
    /// The session's layers changed, its canvas and rate not.
    Layers(Vec<LayerSpec>),
    CloseSession,
    WorkingSpace(WorkingSpace),
    /// The LUT the picture is shown through from here on (0: as it is).
    /// The LUT the picture is shown and read out through, and the monitors' own.
    ViewLut(u32, Option<(u32, bool)>),
    Placement(usize, Placement),
    /// A layer's corrections (its item's and its track's) changed, nothing else.
    /// A layer's corrections, and its item's kept to a window (LayerSpec::isolate).
    Grades(usize, [Grade; 2], Option<(u32, Grade)>, [media::curves::Finer; 2], [u32; 2]),
    /// A layer's Transform or compositing changed, nothing else (the spec's
    /// transform, comp, frame and linear are what it takes).
    Composite(usize, LayerSpec),
    /// How layer i is shown (compositor::layer::SHOW_*): a matte view (SetMatteView).
    Show(usize, u32),
    /// The size the canvas is shown at, for choosing proxies; None: the viewer's size,
    /// or the canvas's own when there is no viewer.
    ShownAt(Option<(u32, u32)>),
    Surface(Arc<Window>, f64),
    /// Present into a client's window, by its id (crate::client_window), instead; 0 lets go of whichever
    /// window it is. Answered once the old swapchain is gone, so a client can destroy
    /// its window as soon as it hears (destroyed under a swapchain, it loses the device).
    /// With window 0, `stays` says the client keeps the window, so the swapchain can go
    /// after the answer.
    ClientWindow { window: u64, stays: bool, reply: Sender<Result<()>> },
    /// Show the picture through a viewer in another process, into `window` (its X11 id,
    /// for status), through shared images (crate::shared_out); instead of any window.
    /// `own`: the engine's own window, drawn by a viewer of the engine's own.
    #[cfg_attr(not(unix), allow(dead_code))]
    Shared { stream: crate::shared_out::Stream, window: u32, size: (u32, u32), own: bool, sync: bool },
    /// The engine's own window, drawn by a viewer (shared display): kept for its title.
    OwnWindow(Option<Arc<Window>>),
    Resize(u32, u32),
    /// The engine's own window is closing: let it go, unless a client's is shown instead.
    DropSurface,
    ReadPixels { rect: [u32; 4], reply: Sender<Result<Vec<[f32; 4]>>> },
    /// The whole canvas with the corrections named (layer, 0 its item's or 1 its
    /// track's) not applied: composited so, read, and composited as it was again before
    /// anything is shown.
    ReadCame { which: Vec<(usize, usize)>, reply: Sender<Result<Vec<[f32; 4]>>> },
    /// Layer `layer`'s picture as its keys pull from it, averaged over the box `uv`
    /// (shares of the picture): the eyedropper (PickKeyColour).
    PickColour { layer: usize, uv: [f32; 4], reply: Sender<Result<Option<[f32; 4]>>> },
    /// Layer `layer`'s whole picture as its keys pull from it (a clean plate).
    KeyPicture { layer: usize, reply: Sender<Result<Option<(u32, u32, Vec<[f32; 4]>)>>> },
    /// The marks drawn over the picture in the window (guides, a title's handles).
    Overlay(Vec<compositor::overlay::Mark>),
    /// The sound's waveforms over the picture's bottom, scrolled to each frame shown.
    Waves(Option<compositor::overlay::Waves>),
    ResetStats,
    /// Send samples of the canvas to the scopes thread from now on, or no longer.
    /// With whether an ACES project's picture is measured as worked on (not as shown).
    Scopes(Option<(Sender<crate::scope::ScopeMsg>, bool)>),
    Stop,
}

/// What the render thread reports, read by status queries.
#[derive(Clone, Debug, Default)]
pub struct RenderStatus {
    pub frames: u64,
    pub compositor: CompositorStats,
    pub stager: StagerStats,
    pub missed_vsyncs: u64,
    /// Windows, through a viewer: images handed back more than 1.5 refreshes after the one
    /// before. Most still reach the screen in time; `missed_vsyncs` there counts what the
    /// screen did (the viewer's frame statistics), unless they can't be read.
    pub late_hand_backs: u64,
    /// Times the window stopped taking frames (screen off or locked, window hidden)
    /// and the loop fell back to its timer.
    pub viewer_stalls: u64,
    /// Refreshes that kept an older frame because a new one was not staged yet.
    pub upload_waits: u64,
    pub max_interval_us: u64,
    pub display_hz: f64,
    pub gpu: String,
    pub working_space: Option<WorkingSpace>,
    pub canvas: (u32, u32),
    /// Stopped for good: its window let go and the GPU idle, so the process may end.
    pub stopped: bool,
    /// Layer rectangles on the canvas and the clip frame each holds.
    /// Where each layer lands, and the (clip, clip frame) on its textures.
    pub layers: Vec<([f32; 4], Option<(i64, i64)>)>,
    /// Timeline frame on screen and how many distinct ones have been composited.
    pub shown_frame: i64,
    pub frames_shown: u64,
    pub viewer: Option<(u32, u32)>,
    /// The client's window presented into, 0 for the engine's own.
    pub client_window: u64,
    /// The client's window went away (or could not be presented into), and why.
    pub window_lost: Option<String>,
    /// Times the GPU device was lost and made again.
    pub device_resets: u64,
    /// Shown through a viewer in another process (shared images), not a swapchain.
    pub shared: bool,
    /// Its frames are handed over with semaphores (crate frameshare).
    pub shared_sync: bool,
}

/// Where the picture is presented.
pub(crate) enum Target {
    /// The engine's own viewer window.
    Own(Arc<Window>),
    /// A window a client owns, through a connection of the engine's own to its display.
    Client { conn: Arc<Display>, window: u64 },
}

pub(crate) struct Viewer {
    // Dropped before the target it presents into.
    surface: wgpu::Surface<'static>,
    pub(crate) config: wgpu::SurfaceConfiguration,
    pub(crate) target: Target,
    /// While set, the window is not taking frames; pace by the timer until then.
    stalled_until: Option<Instant>,
    /// A size the window has changed to, and since when it has held.
    pub(crate) resizing: Option<((u32, u32), Instant)>,
}

impl Viewer {
    /// Configure the swapchain for `config`; the surface must not be used unless this
    /// succeeds. It waits for the device to go idle, and gives up if another render
    /// thread submits work meanwhile, so it is tried again; it can also fail for good
    /// when the window is changing or going under it.
    pub(crate) fn configure(&self, gpu: &Gpu) -> Result<()> {
        let mut last = None;
        for _ in 0..CONFIGURE_TRIES {
            let scopes = [wgpu::ErrorFilter::OutOfMemory, wgpu::ErrorFilter::Validation, wgpu::ErrorFilter::Internal].map(|f| gpu.device.push_error_scope(f));
            self.surface.configure(&gpu.device, &self.config);
            // Innermost first.
            let errors: Vec<_> = scopes.into_iter().rev().filter_map(|s| pollster::block_on(s.pop())).collect();
            match errors.into_iter().next() {
                None => return Ok(()),
                Some(e) => last = Some(e),
            }
        }
        Err(anyhow::anyhow!("its swapchain could not be set up: {why}", why = last.unwrap()))  // not text
    }

    /// Whether the window's new size has held long enough to make a swapchain for it.
    /// Making one costs the driver 70 to 370 ms, during which the display holds up the
    /// client's interface too, so while a window is dragged to size its picture waits,
    /// and one swapchain is made, for the size it ends at.
    pub(crate) fn settled(&mut self, size: (u32, u32)) -> bool {
        match self.resizing {
            Some((s, since)) if s == size => since.elapsed() >= RESIZE_SETTLE,
            _ => {
                self.resizing = Some((size, Instant::now()));
                false
            }
        }
    }

    /// The next swapchain image. An error getting it comes back as `Validation`, to be
    /// dealt with as a surface out of date, rather than going to wgpu's handler (which
    /// panics, taking the monitor's render thread with it).
    pub(crate) fn acquire(&self, gpu: &Gpu) -> wgpu::CurrentSurfaceTexture {
        let scopes = [wgpu::ErrorFilter::OutOfMemory, wgpu::ErrorFilter::Validation, wgpu::ErrorFilter::Internal].map(|f| gpu.device.push_error_scope(f));
        let got = self.surface.get_current_texture();
        let errors: Vec<_> = scopes.into_iter().rev().filter_map(|s| pollster::block_on(s.pop())).collect();
        if let Some(e) = errors.first() {
            eprintln!("getting an image from {}: {e}", self.name());
            return wgpu::CurrentSurfaceTexture::Validation;
        }
        got
    }

    /// The window as `window_lost` names it.
    pub(crate) fn name(&self) -> String {
        match &self.target {
            Target::Own(_) => "the engine's window".into(),
            Target::Client { window, .. } => format!("window {window:#x}"),
        }
    }

    fn set_title(&self, title: &str) {
        if let Target::Own(w) = &self.target {
            w.set_title(title);
        }
    }
}

/// A surface for `target`, sized `size`, presenting once per vsync; its images usable
/// as `usage` too (a scope's are written straight into).
pub(crate) fn surface_for(gpu: &Gpu, target: Target, size: (u32, u32), usage: wgpu::TextureUsages) -> Result<Viewer> {
    let surface = match &target {
        Target::Own(w) => gpu.instance.create_surface(w.clone())?,
        Target::Client { conn, window } => {
            let (display, window) = conn.handles(*window)?;
            // SAFETY: the connection lives in the Viewer beside the surface and is dropped
            // after it; the window is the client's, and a window that goes away only makes
            // presenting fail, which drops the surface.
            unsafe {
                gpu.instance.create_surface_unsafe(wgpu::SurfaceTargetUnsafe::RawHandle {
                    raw_display_handle: display,
                    raw_window_handle: window,
                })?
            }
        }
    };
    let caps = surface.get_capabilities(&gpu.adapter);
    anyhow::ensure!(!caps.formats.is_empty(), "the GPU cannot present into that window");  // not text
    anyhow::ensure!(caps.usages.contains(usage), "the GPU cannot use that window's images as {usage:?}");  // not text
    // Values are already display-encoded, so write them to a plain UNORM target.
    let format = [wgpu::TextureFormat::Bgra8Unorm, wgpu::TextureFormat::Rgba8Unorm]
        .into_iter()
        .find(|f| caps.formats.contains(f))
        .unwrap_or(caps.formats[0]);
    let config = wgpu::SurfaceConfiguration {
        usage: wgpu::TextureUsages::RENDER_ATTACHMENT | usage,
        format,
        color_space: Default::default(),
        width: size.0.max(1),
        height: size.1.max(1),
        present_mode: wgpu::PresentMode::Fifo,
        desired_maximum_frame_latency: 2,
        alpha_mode: caps.alpha_modes[0],
        view_formats: vec![],
    };
    let v = Viewer { surface, config, target, stalled_until: None, resizing: None };
    v.configure(gpu)?;
    Ok(v)
}

/// A client window's size, or why it cannot be had (the window is gone).
pub(crate) fn client_size(conn: &Display, window: u64) -> Result<(u32, u32)> {
    conn.size(window)
}

/// Drop a gone window's swapchain off this thread. Destroying one whose window was
/// destroyed under it can block while the driver works out that the device is lost
/// (over 5 s, seen once), and the monitor should keep its pace meanwhile.
pub(crate) fn bury(v: Option<Viewer>) {
    if let Some(v) = v {
        let _ = std::thread::Builder::new().name("drop-window".into()).spawn(move || drop(v));
    }
}

/// A session's pacer, let go of off this thread: it may hold the last of its decode
/// pool, whose workers are waited for and whose frames are freed, tens of ms.
fn let_go(p: Option<Pacer>) {
    if let Some(p) = p {
        let _ = std::thread::Builder::new().name("drop-session".into()).spawn(move || drop(p));
    }
}

/// What this thread had from the kernel by now: (ns run, ns waiting to run, times taken
/// off the CPU against its will). What a missed refresh's report compares across the gap.
fn thread_time() -> (u64, u64, i64) {
    platform::thread::schedule_stats()
}

/// A window has gone, or cannot be presented into: say so, and that nothing is
/// presented into it, at once.
fn lost(status: &Mutex<RenderStatus>, v: &Viewer, e: &anyhow::Error) {
    lost_window(status, v, &format!("{e:#}"));
}

fn lost_window(status: &Mutex<RenderStatus>, v: &Viewer, why: &str) {
    eprintln!("{} letting {} go: {why}", compositor::gpu::clock(), v.name());
    let mut s = status.lock().unwrap();
    s.window_lost = Some(format!("{}: {why}", v.name()));
    s.viewer = None;
    s.client_window = 0;
}

/// Times a swapchain is configured before the window is given up.
const CONFIGURE_TRIES: usize = 5;

/// Refreshes between looks at a client window's size, while it is not changing.
const SIZE_EVERY: u64 = 10;

/// How long a window's new size holds before a swapchain is made for it.
const RESIZE_SETTLE: Duration = Duration::from_millis(150);

/// The display's refresh rate, measured from the intervals between vsyncs.
#[derive(Default)]
struct Refresh {
    intervals: std::collections::VecDeque<f64>,
}

/// Refresh rates believed when measured.
const MIN_HZ: f64 = 20.0;
const MAX_HZ: f64 = 250.0;
/// How near a measured rate must be to one a screen reports to be believed.
pub(crate) const SCREEN_HZ_MATCH: f64 = 0.02;

/// The refresh rates the screens report (the engine's window system says, when it has
/// one): a measured rate is believed only near one of them. A new swapchain with images
/// free hands them out faster than the screen refreshes, and a layout
/// switch measured 185 Hz on a 60 Hz screen, so the pacer prefetched a quarter as far
/// ahead in time as it meant to and a stall left the due frame undecoded.
static SCREEN_HZ: Mutex<Vec<f64>> = Mutex::new(Vec::new());

pub fn set_screen_rates(rates: Vec<f64>) {
    *SCREEN_HZ.lock().unwrap() = rates.into_iter().filter(|&r| r > 0.0).collect();
}

/// Whether a measured rate is one a screen reports (any, when none is known).
fn on_a_screen(hz: f64) -> bool {
    let rates = SCREEN_HZ.lock().unwrap();
    rates.is_empty() || rates.iter().any(|&r| (hz - r).abs() <= r * SCREEN_HZ_MATCH)
}
/// Intervals the measured rate is the median of.
const REFRESH_SAMPLES: usize = 32;

impl Refresh {
    /// Add an interval between two vsynced refreshes; the rate once enough are in.
    fn add(&mut self, secs: f64) -> Option<f64> {
        self.intervals.push_back(secs);
        if self.intervals.len() > REFRESH_SAMPLES {
            self.intervals.pop_front();
        }
        if self.intervals.len() < REFRESH_SAMPLES {
            return None;
        }
        let mut v: Vec<f64> = self.intervals.iter().copied().collect();
        v.sort_by(f64::total_cmp);
        let hz = 1.0 / v[v.len() / 2];
        // A swapchain with images free hands them out at once, so single intervals can
        // be near zero; their median is the refresh unless the window is being throttled.
        ((MIN_HZ..=MAX_HZ).contains(&hz) && on_a_screen(hz)).then_some(hz)
    }
}

/// Longer than this to get a swapchain image means nobody is seeing the window.
const STALL: Duration = Duration::from_millis(200);
/// How long to stay on the timer before trying the window again.
const STALL_RETRY: Duration = Duration::from_secs(2);
/// Staging buffers per layer: frames copied ahead of being shown.
const STAGE_SLOTS: usize = 8;
/// Bytes of unstaged frames the render thread will copy itself in one refresh.
const DIRECT_BUDGET: usize = 12 << 20;

/// Copies decoded frames that are about to be shown into staging buffers, so the
/// render thread only records GPU copies.
struct Uploader {
    stager: Arc<Stager>,
    feed: StageFeed,
    stop: Arc<AtomicBool>,
    threads: Vec<std::thread::JoinHandle<()>>,
    /// Each thread's last pass, in microseconds since `epoch`, and its thread id: an
    /// upload wait says whether the thread was running (and how long it has waited for
    /// a CPU) or stuck behind something else.
    passes: Arc<Vec<(AtomicU64, AtomicU64)>>,
    epoch: Instant,
    /// Each thread's list of frames to stage as it last read it, and when (for the
    /// report: the list may have changed just before the wait).
    lists: Arc<Vec<Mutex<(u64, Vec<i64>)>>>,
}

impl Uploader {
    /// How layer `i`'s upload thread has been doing, for an upload wait's report.
    fn how(&self, i: usize) -> String {
        let Some((pass, tid)) = self.passes.get(i) else { return String::new() };
        let ago = self.epoch.elapsed().as_micros() as u64 - pass.load(Ordering::Relaxed);
        // schedstat: time on a CPU, time waiting for one (ns), slices run.
        let waited = std::fs::read_to_string(format!("/proc/self/task/{}/schedstat", tid.load(Ordering::Relaxed)))
            .ok()
            .and_then(|s| s.split_whitespace().nth(1).and_then(|w| w.parse::<u64>().ok()));
        let (read, list) = self.lists[i].lock().unwrap().clone();
        let read_ago = self.epoch.elapsed().as_micros() as u64 - read;
        format!(
            "; its upload thread last passed {:.1} ms ago, has waited {:.1} ms for a CPU in all; its slots {}; the list it read {:.1} ms ago {:?}",
            ago as f64 / 1e3,
            waited.unwrap_or(0) as f64 / 1e6,
            self.stager.slots_of(i),
            read_ago as f64 / 1e3,
            list
        )
    }
}

impl Uploader {
    fn start(gpu: Arc<Gpu>, specs: &[LayerSpec], feed: StageFeed) -> Uploader {
        let descs: Vec<_> = specs.iter().map(|s| s.descriptor).collect();
        let stager = Arc::new(Stager::new(gpu, &descs, STAGE_SLOTS));
        let stop = Arc::new(AtomicBool::new(false));
        let epoch = Instant::now();
        let passes: Arc<Vec<(AtomicU64, AtomicU64)>> = Arc::new((0..descs.len()).map(|_| (AtomicU64::new(0), AtomicU64::new(0))).collect());
        let lists: Arc<Vec<Mutex<(u64, Vec<i64>)>>> = Arc::new((0..descs.len()).map(|_| Mutex::new((0, Vec::new()))).collect());
        // One thread per layer: a UHD frame takes ~20 ms to copy into GPU-visible memory,
        // too long to share one thread with the other layers at 24 frames a second.
        let threads = (0..descs.len())
            .map(|i| {
                let (st, sp, feed, passes, lists) = (stager.clone(), stop.clone(), feed.clone(), passes.clone(), lists.clone());
                std::thread::Builder::new()
                    .name(format!("upload-{i}"))
                    .spawn(move || {
                        passes[i].1.store(platform::thread::id(), Ordering::Relaxed);
                        upload_loop(i, &st, &feed, &sp, &passes[i].0, &lists[i], epoch)
                    })
                    .expect("spawning upload thread")
            })
            .collect();
        Uploader { stager, feed, stop, threads, passes, epoch, lists }
    }
}

impl Drop for Uploader {
    fn drop(&mut self) {
        self.stop.store(true, Ordering::Relaxed);
        for t in self.threads.drain(..) {
            let _ = t.join();
        }
    }
}

fn upload_loop(i: usize, stager: &Stager, feed: &StageFeed, stop: &AtomicBool, pass: &AtomicU64, list: &Mutex<(u64, Vec<i64>)>, epoch: Instant) {
    // Made by the render thread, it starts at that thread's nice level. Once that is
    // raised it takes its own level itself (a thread may always lower its priority), and
    // RtKit is asked nothing: it refuses requests made in a burst as busy (a layout
    // changed, monitors made again), and an upload thread refused stayed level with the
    // render thread it is meant to run below. Only one made before the render thread is
    // raised asks RtKit.
    match platform::thread::nice() {
        Some(n) if n <= crate::priority::UPLOAD_NICE => platform::thread::set_nice(crate::priority::UPLOAD_NICE),
        _ => crate::priority::raise_thread_later(crate::priority::this_thread(), crate::priority::UPLOAD_NICE, format!("upload thread {i}")),
    }
    while !stop.load(Ordering::Relaxed) {
        pass.store(epoch.elapsed().as_micros() as u64, Ordering::Relaxed);
        stager.poll_for(i);
        let keep: Vec<(i64, i64)> = feed.upcoming.lock().unwrap().get(i).map(|v| v.iter().take(STAGE_SLOTS).copied().collect()).unwrap_or_default();
        {
            let mut l = list.lock().unwrap();
            if l.1.len() != keep.len() || l.1.iter().zip(&keep).any(|(a, b)| *a != b.1) {
                *l = (epoch.elapsed().as_micros() as u64, keep.iter().map(|k| k.1).collect());
            }
        }
        let mut did = false;
        // Soonest first.
        for &key in &keep {
            if stager.has(i, key) {
                continue;
            }
            let Some(f) = feed.pool.poll(key.0, key.1) else { continue };
            match stager.stage(i, key, &f.descriptor, &f.data, &keep) {
                Ok(true) => did = true,
                Ok(false) => break,
                Err(e) => {
                    eprintln!("staging layer {i}: {e:#}");
                    break;
                }
            }
        }
        if !did {
            std::thread::sleep(Duration::from_millis(1));
        }
    }
}


/// Start copying frames for the session `p` plays, and tell its pacer which are ready.
fn start_uploader(gpu: &Arc<Gpu>, specs: &[LayerSpec], p: &Pacer) -> Uploader {
    let u = Uploader::start(gpu.clone(), specs, p.stage_feed());
    let st = u.stager.clone();
    *p.staged().write().unwrap() = Some(Arc::new(move |i, k| st.is_ready_or_shown(i, k)));
    u
}

pub fn run(gpu: Arc<Gpu>, space: WorkingSpace, rx: Receiver<RenderMsg>, status: Arc<Mutex<RenderStatus>>) -> Result<()> {
    // Asked from the priority thread, again while RtKit says busy, so a burst of new
    // render threads (GPU devices made again) doesn't leave one at normal priority.
    crate::priority::raise_thread_later(crate::priority::this_thread(), crate::priority::RENDER_NICE, "render thread".into());
    let mut gpu = gpu;
    gpu.watch();
    // A window kept through a lost device: where to present, its size, and the thread
    // destroying its old swapchain, which goes first.
    let mut kept: Option<(Target, (u32, u32), Option<std::thread::JoinHandle<()>>)> = None;
    // The session's layers as last set, to build them again on a new device.
    let mut specs: Vec<LayerSpec> = Vec::new();
    let mut comp = Compositor::new(gpu.clone(), (1920, 1080), space)?;
    let mut pacer: Option<Pacer> = None;
    let mut overlay: Vec<compositor::overlay::Mark> = Vec::new();
    let mut waves: Option<compositor::overlay::Waves> = None;
    // The frame up, picture or not, for the marks shown only over some frames.
    let mut marks_frame: Option<i64> = None;
    let mut viewer: Option<Viewer> = None;
    let mut display_hz = 60.0;
    let mut dirty = true;
    let mut last_iter: Option<Instant> = None;
    // A session just opened: its first pass sets it up on the GPU, and is not timed.
    let mut opening = false;
    // How long the last pass took from its refresh to the end of its work.
    let mut last_busy = Duration::ZERO;
    // For a missed refresh's report: the thread's kernel times when the last pass began.
    let mut last_thread = thread_time();
    let mut last_kernel = platform::thread::kernel_stats();
    let mut next_timer = Instant::now();
    let mut last_frame: Option<i64> = None;
    let mut last_limit = Limit::None;
    let mut uploader: Option<Uploader> = None;
    let mut shown_at: Option<(u32, u32)> = None;
    let mut refresh = Refresh::default();
    let mut passes = 0u64;
    let mut letting_go: Option<std::thread::JoinHandle<()>> = None;
    let mut was_vsynced = false;
    let mut sampler: Option<crate::scope::Sampler> = None;
    // A viewer in another process the picture is shown through, instead of `viewer`.
    let mut shared: Option<crate::shared_out::SharedOut> = None;
    // Windows, through a viewer: late hand-backs waiting for the screen's word on whether
    // they missed their refresh (the last frame handed over then, and the line to log), and
    // whether the statistics' being unreadable has been said.
    #[cfg(windows)]
    let mut late_lines: Vec<(u32, String)> = Vec::new();
    #[cfg(windows)]
    let mut said_unreadable = false;
    // Windows: whether the marks over the picture changed since the last image handed over
    // (a message, or another frame or stillness to draw them at), so that image is new.
    #[cfg(windows)]
    let mut overlay_changed = true;
    #[cfg(windows)]
    let mut last_drawn: Option<(Option<i64>, bool)> = None;
    let mut own_window: Option<Arc<Window>> = None;
    {
        let mut s = status.lock().unwrap();
        s.gpu = gpu.name();
        s.display_hz = display_hz;
        s.working_space = Some(space);
        s.canvas = comp.canvas_size();
    }

    loop {
        // Messages. With nothing to show, block rather than spin.
        let idle = pacer.is_none() && viewer.is_none() && shared.is_none();
        let first = if idle {
            match rx.recv_timeout(Duration::from_millis(100)) {
                Ok(m) => Some(m),
                Err(RecvTimeoutError::Timeout) => continue,
                Err(RecvTimeoutError::Disconnected) => return Ok(()),
            }
        } else {
            rx.try_recv().ok()
        };
        let mut pending: Vec<RenderMsg> = first.into_iter().collect();
        pending.extend(rx.try_iter());
        for m in pending {
            match m {
                RenderMsg::Stop => {
                    // Nothing left half done for the driver to clear up after the
                    // process ends: a swapchain still going away as the engine exited
                    // once held its exit in the driver for seconds.
                    drop(uploader.take());
                    if let Some(t) = letting_go.take() {
                        let _ = t.join();
                    }
                    drop(viewer.take());
                    drop(shared.take());
                    let _ = comp.wait_idle();
                    status.lock().unwrap().stopped = true;
                    return Ok(());
                }
                RenderMsg::Session { pacer: mut p, specs: new, canvas } => {
                    // Stop the old session's upload thread before its buffers go.
                    drop(uploader.take());
                    specs = new;
                    p.set_display_hz(display_hz);
                    uploader = Some(start_uploader(&gpu, &specs, &p));
                    comp.reconfigure(canvas, comp.working_space())?;
                    comp.set_layers(&specs)?;
                    for i in 0..specs.len() {
                        comp.clear_layer(i);
                    }
                    let_go(pacer.replace(p));
                    last_frame = None;
                    // Setting up its layers, and its first composite, take refreshes,
                    // and none of its pictures was due before: not missed refreshes.
                    last_iter = None;
                    opening = true;
                    dirty = true;
                }
                RenderMsg::Layers(new) => {
                    // The same session with other layers (a transition laid in): new
                    // staging, textures kept for the frame shapes it still has.
                    drop(uploader.take());
                    specs = new;
                    if let Some(p) = &pacer {
                        uploader = Some(start_uploader(&gpu, &specs, p));
                    }
                    comp.set_layers(&specs)?;
                    last_frame = None;
                    dirty = true;
                }
                RenderMsg::CloseSession => {
                    uploader = None;
                    specs.clear();
                    let_go(pacer.take());
                    comp.set_layers(&[])?;
                    dirty = true;
                }
                RenderMsg::WorkingSpace(w) => {
                    comp.reconfigure(comp.canvas_size(), w)?;
                    dirty = true;
                }
                RenderMsg::ViewLut(id, monitor) => {
                    comp.set_view_lut(id)?;
                    comp.set_monitor_lut(monitor)?;
                    dirty = true;
                }
                RenderMsg::Placement(i, p) => {
                    if let Some(s) = specs.get_mut(i) {
                        s.placement = p;
                    }
                    comp.set_placement(i, p)?;
                    dirty = true;
                }
                RenderMsg::Grades(i, g, iso, finer, curves) => {
                    if let Some(s) = specs.get_mut(i) {
                        s.grades = g;
                        s.isolate = iso;
                        s.finer = finer;
                        s.curves = curves;
                    }
                    comp.set_grades(i, g, iso)?;
                    comp.set_finer(i, finer, curves)?;
                    dirty = true;
                }
                RenderMsg::Composite(i, n) => {
                    if let Some(s) = specs.get_mut(i) {
                        (s.transform, s.comp, s.frame, s.linear, s.effects, s.mask) = (n.transform, n.comp, n.frame, n.linear, n.effects, n.mask);
                    }
                    comp.set_transform(i, n.transform)?;
                    comp.set_frame(i, n.frame)?;
                    comp.set_effects(i, n.effects, n.mask)?;
                    comp.set_compositing(i, n.comp, n.linear)?;
                    dirty = true;
                }
                RenderMsg::Show(i, show) => {
                    if let Some(s) = specs.get_mut(i) {
                        s.show = show;
                    }
                    comp.set_show(i, show)?;
                    dirty = true;
                }
                RenderMsg::Scopes(sink) => {
                    sampler = sink.map(|(s, working)| crate::scope::Sampler::new(s, working));
                }
                RenderMsg::ShownAt(s) => shown_at = s,
                RenderMsg::Surface(window, hz) => {
                    // Release the old surface before making a new one.
                    drop(viewer.take());
                    drop(shared.take());
                    let size = window.inner_size();
                    window.set_title(viewer_title(last_limit));
                    viewer = Some(surface_for(&gpu, Target::Own(window), (size.width, size.height), wgpu::TextureUsages::empty())?);
                    refresh = Refresh::default();
                    status.lock().unwrap().window_lost = None;
                    if hz > 1.0 {
                        display_hz = hz;
                        if let Some(p) = &mut pacer {
                            p.set_display_hz(hz);
                        }
                    }
                    last_iter = None;
                    dirty = true;
                }
                RenderMsg::ClientWindow { window: 0, stays, reply } => {
                    drop(shared.take());
                    if stays {
                        // Destroying a swapchain takes the driver a fifth of a second.
                        if let Some(v) = viewer.take() {
                            letting_go = std::thread::Builder::new().name("let-go".into()).spawn(move || drop(v)).ok();
                        }
                    } else {
                        viewer = None;
                    }
                    last_iter = None;
                    // Status says so before the client hears, as it closes its window then.
                    let mut st = status.lock().unwrap();
                    st.viewer = None;
                    st.client_window = 0;
                    drop(st);
                    let _ = reply.send(Ok(()));
                }
                RenderMsg::ClientWindow { window, reply, .. } => {
                    drop(viewer.take());
                    drop(shared.take());
                    // A window has one swapchain at a time: the one let go goes first.
                    if let Some(t) = letting_go.take() {
                        let _ = t.join();
                    }
                    let made = (|| {
                        let conn = Display::connect()?;
                        let size = client_size(&conn, window).map_err(|e| anyhow::anyhow!(tx!("no window {window:#x} on the display: {e}")))?;
                        surface_for(&gpu, Target::Client { conn: Arc::new(conn), window }, size, wgpu::TextureUsages::empty())
                    })();
                    let ok = made.as_ref().map(|_| ()).map_err(|e| anyhow::anyhow!("{e:#}"));
                    match &made {
                        Ok(v) => eprintln!("{} presenting into window {window:#x} ({}x{})", compositor::gpu::clock(), v.config.width, v.config.height),
                        Err(e) => eprintln!("{} not presenting into window {window:#x}: {e:#}", compositor::gpu::clock()),
                    }
                    viewer = made.ok();
                    refresh = Refresh::default();
                    last_iter = None;
                    dirty = true;
                    // The controller does not wait for the answer: a window not taken is
                    // said on the stream.
                    status.lock().unwrap().window_lost = ok.as_ref().err().map(|e| format!("window {window:#x} could not be presented into: {e}"));
                    let _ = reply.send(ok);
                }
                RenderMsg::Shared { stream, window, size, own, sync } => {
                    // One way of showing at a time: a swapchain of the engine's goes (and
                    // finishes going) first.
                    drop(viewer.take());
                    if let Some(t) = letting_go.take() {
                        let _ = t.join();
                    }
                    drop(shared.take());
                    match crate::shared_out::SharedOut::new(&gpu, stream, window, size, own, sync) {
                        Ok(s) => {
                            let how = if s.syncs() { "each frame handed over with a semaphore" } else if gpu.semaphores { "the viewer can't wait on semaphores" } else { "this GPU device can't export semaphores" };
                            eprintln!("{} showing through a viewer into window {window:#x} ({}x{}; {how})", compositor::gpu::clock(), size.0, size.1);
                            shared = Some(s);
                            status.lock().unwrap().window_lost = None;
                        }
                        Err(e) => {
                            eprintln!("{} not showing through the viewer of window {window:#x}: {e:#}", compositor::gpu::clock());
                            status.lock().unwrap().window_lost = Some(format!("window {window:#x} could not be shown through its viewer: {e:#}"));
                        }
                    }
                    refresh = Refresh::default();
                    last_iter = None;
                    dirty = true;
                }
                RenderMsg::OwnWindow(w) => {
                    if let Some(w) = &w {
                        w.set_title(viewer_title(last_limit));
                    }
                    own_window = w;
                }
                RenderMsg::Resize(w, h) => {
                    if let Some(v) = &mut viewer
                        && w > 0
                        && h > 0
                    {
                        v.config.width = w;
                        v.config.height = h;
                        if let Err(e) = v.configure(&gpu) {
                            lost(&status, v, &e);
                            bury(viewer.take());
                            last_iter = None;
                        }
                    }
                }
                RenderMsg::DropSurface => {
                    own_window = None;
                    if viewer.as_ref().is_some_and(|v| matches!(v.target, Target::Own(_))) {
                        viewer = None;
                        last_iter = None;
                    }
                }
                RenderMsg::Overlay(m) => {
                    overlay = m;
                    #[cfg(windows)]
                    {
                        overlay_changed = true;
                    }
                }
                RenderMsg::Waves(w) => {
                    waves = w;
                    #[cfg(windows)]
                    {
                        overlay_changed = true;
                    }
                }
                RenderMsg::ResetStats => {
                    comp.reset_stats();
                    #[cfg(unix)]
                    crate::shared_out::reset_max_gpu();
                    if let Some(u) = &uploader {
                        u.stager.reset_stats();
                    }
                    let mut s = status.lock().unwrap();
                    s.missed_vsyncs = 0;
                    s.late_hand_backs = 0;
                    s.viewer_stalls = 0;
                    s.upload_waits = 0;
                    s.max_interval_us = 0;
                    s.frames_shown = 0;
                }
                RenderMsg::ReadPixels { rect, reply } => {
                    if dirty {
                        comp.composite();
                        dirty = false;
                    }
                    let _ = reply.send(comp.read_pixels(rect[0], rect[1], rect[2], rect[3]));
                }
                RenderMsg::ReadCame { which, reply } => {
                    let mut read = || -> Result<Vec<[f32; 4]>> {
                        for &(i, k) in &which {
                            if let Some(s) = specs.get(i) {
                                let mut finer = s.finer;
                                finer[k.min(1)].solo = media::curves::Solo::Came;
                                comp.set_finer(i, finer, s.curves)?;
                            }
                        }
                        comp.composite();
                        let (w, h) = comp.canvas_size();
                        comp.read_pixels(0, 0, w, h)
                    };
                    let got = read();
                    for &(i, _) in &which {
                        if let Some(s) = specs.get(i) {
                            comp.set_finer(i, s.finer, s.curves)?;
                        }
                    }
                    comp.composite();
                    dirty = false;
                    let _ = reply.send(got);
                }
                RenderMsg::PickColour { layer, uv, reply } => {
                    if dirty {
                        comp.composite();
                        dirty = false;
                    }
                    let _ = reply.send(comp.pick_colour(layer, uv));
                }
                RenderMsg::KeyPicture { layer, reply } => {
                    if dirty {
                        comp.composite();
                        dirty = false;
                    }
                    let _ = reply.send(comp.key_picture(layer));
                }
            }
        }

        // Wait for the next refresh: the swapchain with a window, a timer without.
        let mut target = None;
        let mut vsynced = false;
        let mut stalled = false;
        // A lost device takes everything made on it: make a new one and build the
        // compositor, the uploads and the viewer's swapchain again. A client's window
        // may well be what went (presenting into one destroyed under it loses the
        // device): if it is gone it is let go, and status says so. One still there
        // (given since, the gone one let go already) is kept, on the new device.
        if gpu.lost() {
            let t0 = Instant::now();
            // The window is presented into again once its old swapchain is gone: a window
            // has one at a time, and destroying the lost device's can take the driver
            // seconds (so off this thread; see `kept`).
            kept = match viewer.take() {
                Some(Viewer { surface, target: Target::Own(w), .. }) => {
                    let size = w.inner_size();
                    let dropping = std::thread::Builder::new().name("drop-surface".into()).spawn(move || drop(surface)).ok();
                    Some((Target::Own(w), (size.width, size.height), dropping))
                }
                Some(v) => match &v.target {
                    Target::Client { conn, window } if client_size(conn, *window).is_ok() => {
                        let Viewer { surface, config, target, .. } = v;
                        let dropping = std::thread::Builder::new().name("drop-surface".into()).spawn(move || drop(surface)).ok();
                        Some((target, (config.width, config.height), dropping))
                    }
                    _ => {
                        lost_window(&status, &v, "the GPU device was lost while presenting into it");
                        bury(Some(v));
                        None
                    }
                },
                None => None,
            };
            drop(uploader.take());
            let (canvas, space) = (comp.canvas_size(), comp.working_space());
            gpu = Arc::new(Gpu::new()?);
            gpu.watch();
            comp = Compositor::new(gpu.clone(), canvas, space)?;
            comp.set_layers(&specs)?;
            // Its sample buffers were the old device's.
            sampler = sampler.take().map(|s| s.again());
            if let Some(p) = &pacer {
                uploader = Some(start_uploader(&gpu, &specs, p));
            }
            // A viewer keeps its window and connection: only the images were the device's.
            if let Some(s) = &mut shared
                && let Err(e) = s.again(&gpu)
            {
                eprintln!("{} letting the viewer of window {:#x} go: no images on the new device: {e:#}", compositor::gpu::clock(), s.window());
                status.lock().unwrap().window_lost = Some(format!("window {:#x}: no shared images on the new GPU device: {e:#}", s.window()));
                shared = None;
            }
            last_frame = None;
            last_iter = None;
            refresh = Refresh::default();
            dirty = true;
            status.lock().unwrap().device_resets += 1;
            eprintln!("{} made a new GPU device in {:?}; playing on", compositor::gpu::clock(), t0.elapsed());
        }
        // The window kept through a lost device, presented into again once its old
        // swapchain is gone (paced by the timer meanwhile).
        if kept.as_ref().is_some_and(|(_, _, dropping)| dropping.as_ref().is_none_or(|d| d.is_finished())) {
            let (target, size, _) = kept.take().unwrap();
            let name = match &target {
                Target::Own(_) => "the engine's window".to_string(),
                Target::Client { window, .. } => format!("window {window:#x}"),
            };
            match surface_for(&gpu, target, size, wgpu::TextureUsages::empty()) {
                Ok(v) => {
                    eprintln!("{} presenting into {name} again, on the new GPU device", compositor::gpu::clock());
                    viewer = Some(v);
                    refresh = Refresh::default();
                    last_iter = None;
                    dirty = true;
                }
                Err(e) => {
                    eprintln!("{} letting {name} go: no swapchain on the new device: {e:#}", compositor::gpu::clock());
                    let mut s = status.lock().unwrap();
                    s.window_lost = Some(format!("{name}: no swapchain on the new GPU device: {e:#}"));
                    s.viewer = None;
                    s.client_window = 0;
                }
            }
        }

        // A client's window is the client's: follow its size, and let it go when it goes.
        passes += 1;
        if let Some(v) = &mut viewer
            && let Target::Client { conn, window } = &v.target
            && (passes % SIZE_EVERY == 0 || v.resizing.is_some())
        {
            let r = match client_size(conn, *window) {
                Ok((w, h)) if (w, h) != (v.config.width, v.config.height) && w > 0 && h > 0 => {
                    if v.settled((w, h)) {
                        v.resizing = None;
                        v.config.width = w;
                        v.config.height = h;
                        v.configure(&gpu)
                    } else {
                        Ok(())
                    }
                }
                Ok(_) => {
                    v.resizing = None;
                    Ok(())
                }
                Err(e) => Err(e),
            };
            if let Err(e) = r {
                lost(&status, v, &e);
                bury(viewer.take());
                last_iter = None;
            }
        }
        let live = viewer.as_ref().is_some_and(|v| v.stalled_until.is_none_or(|t| Instant::now() >= t));
        let asked = Instant::now();
        let before_ask = last_iter.map(|t| asked.duration_since(t));
        if let (Some(v), true) = (&mut viewer, live) {
            match v.acquire(&gpu) {
                wgpu::CurrentSurfaceTexture::Success(t) | wgpu::CurrentSurfaceTexture::Suboptimal(t) => {
                    target = Some(t);
                    vsynced = true;
                }
                wgpu::CurrentSurfaceTexture::Outdated | wgpu::CurrentSurfaceTexture::Lost | wgpu::CurrentSurfaceTexture::Validation => {
                    let size = match &v.target {
                        Target::Client { conn, window } => client_size(conn, *window).map(Some),
                        Target::Own(_) => Ok(None),
                    };
                    let size = size.map(|s| s.filter(|&(w, h)| w > 0 && h > 0 && (w, h) != (v.config.width, v.config.height)));
                    if let Ok(Some(s)) = size
                        && !v.settled(s)
                    {
                        // Still changing: wait a refresh, presenting nothing.
                        last_iter = None;
                        std::thread::sleep(Duration::from_secs_f64(1.0 / display_hz));
                        continue;
                    }
                    let r = size.and_then(|size| {
                        if let Some((w, h)) = size {
                            (v.config.width, v.config.height) = (w, h);
                        }
                        v.resizing = None;
                        v.configure(&gpu)
                    });
                    if let Err(e) = r {
                        lost(&status, v, &e);
                        bury(viewer.take());
                        last_iter = None;
                    }
                    continue;
                }
                _ => stalled = true,
            }
            if stalled || asked.elapsed() > STALL {
                v.stalled_until = Some(Instant::now() + STALL_RETRY);
                stalled = true;
                last_iter = None;
                next_timer = Instant::now();
                status.lock().unwrap().viewer_stalls += 1;
            } else {
                v.stalled_until = None;
            }
        }
        // Through a viewer: the next pass when it has given an image back, as a swapchain
        // gives one each refresh.
        let mut shared_target = None;
        if let Some(s) = &mut shared {
            match s.next(&gpu, STALL) {
                crate::shared_out::Next::Image(i) => {
                    shared_target = Some(i);
                    vsynced = true;
                }
                crate::shared_out::Next::Stalled { first } => {
                    stalled = true;
                    last_iter = None;
                    if first {
                        next_timer = Instant::now();
                        status.lock().unwrap().viewer_stalls += 1;
                    }
                }
                crate::shared_out::Next::Gone(why) => {
                    eprintln!("{} letting the viewer of window {:#x} go: {why}", compositor::gpu::clock(), s.window());
                    shared = None;
                    last_iter = None;
                }
            }
        }
        let acquire_took = asked.elapsed();
        if !vsynced {
            let now = Instant::now();
            if now < next_timer {
                std::thread::sleep(next_timer - now);
            }
            next_timer += Duration::from_secs_f64(1.0 / display_hz);
            if Instant::now() > next_timer {
                next_timer = Instant::now();
            }
        }
        let now = Instant::now();
        let mut missed = 0;
        let mut late_hand_back = 0;
        let mut interval_us = 0;
        if let Some(prev) = last_iter {
            let gap = now - prev;
            interval_us = gap.as_micros() as u64;
            if vsynced
                && was_vsynced
                && let Some(hz) = refresh.add(gap.as_secs_f64())
                && (hz - display_hz).abs() > display_hz * 0.005
            {
                display_hz = hz;
                if let Some(p) = &mut pacer {
                    p.set_display_hz(hz);
                }
            }
            if !stalled && gap.as_secs_f64() > 1.5 / display_hz {
                let (run, wait, nivcsw) = thread_time();
                let (kernel, faults) = platform::thread::kernel_stats();
                let ms = |d: Duration| d.as_secs_f64() * 1e3;
                let line = format!(
                    "{:.1} ms since the last, of which the last one's work took {:.1} ms; {:.1} ms from the last pass to asking for an image, {:.1} ms waiting for it; \
                     the thread ran {:.1} ms ({:.1} ms of it in the kernel, {} page faults), waited {:.1} ms for a CPU, taken off it {} times; at {:.0} Hz",
                    ms(gap),
                    ms(last_busy),
                    before_ask.map_or(0.0, ms),
                    ms(acquire_took),
                    (run.saturating_sub(last_thread.0)) as f64 / 1e6,
                    (kernel.saturating_sub(last_kernel.0)) as f64 / 1e6,
                    faults - last_kernel.1,
                    (wait.saturating_sub(last_thread.1)) as f64 / 1e6,
                    nivcsw - last_thread.2,
                    display_hz
                );
                // Windows, through a viewer whose screen says what it did: a late hand-back,
                // a missed refresh only if the screen then shows it was (below). Elsewhere,
                // and where the screen says nothing, a late hand-back is a missed refresh.
                #[cfg(windows)]
                let screen_says = shared.as_ref().is_some_and(|s| s.screen_readable() == Some(true));
                #[cfg(not(windows))]
                let screen_says = false;
                if screen_says {
                    late_hand_back = 1;
                    #[cfg(windows)]
                    if let Some(s) = &shared {
                        late_lines.push((s.frame(), line));
                    }
                } else {
                    missed = 1;
                    #[cfg(windows)]
                    if shared.is_some() {
                        late_hand_back = 1;
                    }
                    eprintln!("missed refresh: {line}");
                }
            }
        }
        // Windows: what the screen did, as the viewer said. A refresh that showed the image
        // before a new picture again is a missed refresh; a late hand-back the screen showed
        // in time is said as one, not counted as missed.
        #[cfg(windows)]
        if let Some(s) = &mut shared {
            let (readable, through, said) = s.screen();
            if readable == Some(false) && !said_unreadable {
                said_unreadable = true;
                eprintln!(
                    "{} the screen's frame statistics can't be read for window {:#x}: missed refreshes there are counted from late hand-backs",
                    compositor::gpu::clock(),
                    s.window()
                );
            }
            for e in said {
                // The late hand-back it follows, if one is waiting: its frame, or one either side.
                let at = late_lines.iter().position(|(f, _)| e.late.wrapping_sub(*f) <= 2 || f.wrapping_sub(e.late) <= 1);
                let why = at.map(|i| format!("; {}", late_lines.remove(i).1)).unwrap_or_default();
                let n = e.repeats + e.unshown;
                if e.new {
                    missed += n as u64;
                    let unshown = if e.unshown > 0 { format!(", and {} picture{} never shown", e.unshown, if e.unshown == 1 { "" } else { "s" }) } else { String::new() };
                    eprintln!("missed refresh: the screen showed the picture before frame {} again for {} refresh{}{unshown}{why}", e.late, e.repeats, if e.repeats == 1 { "" } else { "es" });
                } else {
                    eprintln!(
                        "the screen showed the same picture again for {n} refresh{} at frame {} (no new one was due: not a missed refresh){why}",
                        if n == 1 { "" } else { "es" },
                        e.late
                    );
                }
            }
            // Those the screen has shown past without a word: made their refresh.
            late_lines.retain(|(f, line)| {
                let shown = (through.wrapping_sub(*f) as i32) > 2;
                if shown {
                    eprintln!("late hand-back, shown in time: {line}");
                }
                !shown
            });
        }
        last_iter = if stalled || opening { None } else { Some(now) };
        opening = false;
        last_thread = thread_time();
        last_kernel = platform::thread::kernel_stats();
        if !vsynced || stalled {
            // Images handed out at once after a stall are not refreshes.
            refresh = Refresh::default();
        }
        was_vsynced = vsynced && !stalled;

        // Pace, upload what changed, composite.
        let pass0 = Instant::now();
        // Where the time went, said when a pass runs over a refresh.
        let mut marks: Vec<(&str, Instant)> = Vec::new();
        if let Some(p) = &mut pacer {
            // Each layer's size on screen: its rectangle on the canvas, scaled as the
            // canvas is to fit where it is shown.
            {
                let canvas = comp.canvas_size();
                let at = shown_at.or(viewer.as_ref().map(|v| (v.config.width, v.config.height))).or(shared.as_ref().map(|s| s.size())).unwrap_or(canvas);
                let scale = (at.0 as f64 / canvas.0 as f64).min(at.1 as f64 / canvas.1 as f64);
                let screen = p.screen();
                let mut s = screen.write().unwrap();
                s.clear();
                s.extend((0..comp.layer_count()).map(|i| {
                    let r = comp.layer_rect(i).unwrap_or_default();
                    ((r[2] as f64 * scale).round() as u32, (r[3] as f64 * scale).round() as u32)
                }));
            }
            marks.push(("screen", Instant::now()));
            p.tick();
            marks.push(("tick", Instant::now()));
            let pic = p.picture().lock().unwrap().clone();
            // Change the picture only when every layer's frame is staged: the render
            // thread never copies frame data, and never shows layers from different times.
            // A frame not staged yet may still be copied here if it is small: up to
            // DIRECT_BUDGET bytes a refresh, a millisecond or two (HD frames just after a
            // jump). A UHD frame always waits for its upload thread.
            let ready = match &uploader {
                Some(u) => {
                    let mut direct = 0usize;
                    (0..comp.layer_count()).all(|i| match pic.layers.get(i).cloned().flatten() {
                        Some(f) if comp.shown()[i] == Some((f.clip, f.n)) || u.stager.is_ready(i, (f.clip, f.n)) => true,
                        Some(f) => {
                            direct += f.data.len();
                            direct <= DIRECT_BUDGET
                        }
                        None => true,
                    })
                }
                None => true,
            };
            // The same frame waiting to come from its original instead of a proxy is not a
            // wait: the right picture is already up.
            marks.push(("ready", Instant::now()));
            if !ready && last_frame != Some(pic.frame) {
                status.lock().unwrap().upload_waits += 1;
                if let Some(u) = &uploader {
                    for i in 0..comp.layer_count() {
                        if let Some(f) = pic.layers.get(i).cloned().flatten()
                            && comp.shown()[i] != Some((f.clip, f.n))
                            && !u.stager.is_ready(i, (f.clip, f.n))
                        {
                            let (place, now) = {
                                let up = u.feed.upcoming.lock().unwrap();
                                let v = up.get(i);
                                (
                                    v.and_then(|v| v.iter().position(|&k| k == (f.clip, f.n))),
                                    v.map(|v| v.iter().take(STAGE_SLOTS).map(|k| k.1).collect::<Vec<_>>()).unwrap_or_default(),
                                )
                            };
                            eprintln!(
                                "upload wait: frame {} (last {:?}), layer {i} wants clip {} frame {} ({} MB), showing {:?}; staged or staging: {}; decoded {:.1} ms ago; #{:?} in the staging list {:?}{}",
                                pic.frame,
                                last_frame,
                                f.clip,
                                f.n,
                                f.data.len() >> 20,
                                comp.shown()[i],
                                u.stager.has(i, (f.clip, f.n)),
                                f.decoded.elapsed().as_secs_f64() * 1e3,
                                place,
                                now,
                                u.how(i)
                            );
                        }
                    }
                }
            }
            for i in (0..comp.layer_count()).filter(|_| ready) {
                match pic.layers.get(i).cloned().flatten() {
                    Some(f) => {
                        let staged = match &uploader {
                            Some(u) => comp.upload_staged(i, (f.clip, f.n), &u.stager)?,
                            None => None,
                        };
                        dirty |= match staged {
                            Some(changed) => changed,
                            None => {
                                if let Some(u) = &uploader {
                                    u.stager.on_gpu(i, Some((f.clip, f.n)));
                                }
                                comp.upload(i, (f.clip, f.n), &f.descriptor, &f.data)?
                            }
                        };
                        marks.push(("layer", Instant::now()));
                    }
                    None => {
                        if comp.shown()[i].is_some() {
                            comp.clear_layer(i);
                            if let Some(u) = &uploader {
                                u.stager.on_gpu(i, None);
                            }
                            dirty = true;
                        }
                    }
                }
            }
            if ready {
                for i in 0..comp.layer_count() {
                    dirty |= comp.set_look(i, pic.looks.get(i).copied().unwrap_or_default());
                }
            }
            marks.push(("upload", Instant::now()));
            // Say why the picture stopped when it ran into the start or end of the timeline.
            if pic.limit != last_limit {
                last_limit = pic.limit;
                if let Some(v) = &viewer {
                    v.set_title(viewer_title(pic.limit));
                } else if let Some(w) = &own_window {
                    w.set_title(viewer_title(pic.limit));
                }
            }
            if ready {
                marks_frame = Some(pic.frame);
            }
            if ready && !pic.layers.is_empty() && last_frame != Some(pic.frame) {
                last_frame = Some(pic.frame);
                let mut s = status.lock().unwrap();
                s.frames_shown += 1;
                s.shown_frame = pic.frame;
            }
        }
        marks.push(("status", Instant::now()));
        // A new picture this pass (composited afresh), or the one before again; the marks
        // over it are weighed where it is handed over.
        #[cfg(windows)]
        let new_picture = dirty;
        if dirty {
            comp.composite();
            dirty = false;
            if let Some(s) = &mut sampler {
                s.composited();
            }
        }
        if let Some(s) = &mut sampler
            && !s.pass(&mut comp)
        {
            sampler = None;
        }
        marks.push(("composite", Instant::now()));
        let still = !pacer.as_ref().is_some_and(Pacer::moving);
        // The marks over the picture: the sound's waves, and those shown at this frame.
        let present = |comp: &mut Compositor, texture: &wgpu::Texture| {
            if let (Some(w), Some(f)) = (&waves, marks_frame) {
                let mut shown = w.marks(f, comp.canvas_size());
                shown.extend(overlay.iter().filter(|m| m.shows_at(marks_frame)).cloned());
                comp.present_to(texture, &shown, still);
            } else if overlay.iter().all(|m| m.shows_at(marks_frame)) {
                comp.present_to(texture, &overlay, still);
            } else {
                let shown: Vec<_> = overlay.iter().filter(|m| m.shows_at(marks_frame)).cloned().collect();
                comp.present_to(texture, &shown, still);
            }
        };
        if let (Some(i), Some(s)) = (shared_target, &mut shared) {
            present(&mut comp, &s.image(i).texture);
            // New: composited afresh, or the marks over it drawn otherwise (changed, or at
            // another frame or stillness, where there are marks to draw).
            #[cfg(windows)]
            {
                let drawn = (marks_frame, still);
                let marks = waves.is_some() || !overlay.is_empty();
                s.new_picture(new_picture || overlay_changed || (marks && last_drawn != Some(drawn)));
                overlay_changed = false;
                last_drawn = Some(drawn);
            }
            s.shown(&gpu, i);
        }
        if let Some(t) = target {
            present(&mut comp, &t.texture);
            gpu.queue.present(t);
            // Getting the image and presenting it should take about one refresh. Far
            // longer means the screen is off or locked and the driver is throttling the
            // window; pace by the timer for a while rather than run at its rate.
            if asked.elapsed() > STALL
                && let Some(v) = &mut viewer
            {
                v.stalled_until = Some(Instant::now() + STALL_RETRY);
                last_iter = None;
                next_timer = Instant::now();
                status.lock().unwrap().viewer_stalls += 1;
            }
        }

        marks.push(("present", Instant::now()));
        if pass0.elapsed().as_secs_f64() > 1.0 / display_hz {
            let mut last = pass0;
            let parts: Vec<String> = marks.iter().map(|&(n, t)| {
                let d = t.duration_since(last); last = t; format!("{n} {:.1}", d.as_secs_f64() * 1e3)
            }).collect();
            eprintln!("slow pass: {} ms (before it {:.1} ms)", parts.join(", "), pass0.duration_since(now).as_secs_f64() * 1e3);
        }
        last_busy = now.elapsed();
        let mut s = status.lock().unwrap();
        s.frames += 1;
        s.missed_vsyncs += missed;
        s.late_hand_backs += late_hand_back;
        s.max_interval_us = s.max_interval_us.max(interval_us);
        s.compositor = comp.stats();
        s.stager = uploader.as_ref().map(|u| u.stager.stats()).unwrap_or_default();
        s.display_hz = display_hz;
        s.working_space = Some(comp.working_space());
        s.canvas = comp.canvas_size();
        s.layers = (0..comp.layer_count()).map(|i| (comp.layer_rect(i).unwrap(), comp.shown()[i])).collect();
        s.viewer = viewer.as_ref().map(|v| (v.config.width, v.config.height)).or(shared.as_ref().map(|v| v.size()));
        s.client_window = match viewer.as_ref().map(|v| &v.target) {
            Some(Target::Client { window, .. }) => *window,
            _ => shared.as_ref().map_or(0, |v| v.client_window() as u64),
        };
        s.shared = shared.is_some();
        s.shared_sync = shared.as_ref().is_some_and(crate::shared_out::SharedOut::syncs);
    }
}

fn viewer_title(limit: Limit) -> &'static str {
    match limit {
        Limit::None => "editbrain viewer",
        Limit::Start => "editbrain viewer: stopped at the start of the timeline",
        Limit::End => "editbrain viewer: stopped at the end of the timeline",
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    /// A write into a buffer gone invalid, as one of a lost device's is until the next
    /// pass makes a new device.
    fn write_invalid(gpu: &Gpu) {
        let b = gpu.device.create_buffer(&wgpu::BufferDescriptor { label: Some("layer"), size: 256, usage: wgpu::BufferUsages::COPY_DST, mapped_at_creation: false });
        b.destroy();
        gpu.queue.write_buffer(&b, 0, &[0; 4]);
        gpu.queue.submit([]);
        let _ = gpu.device.poll(wgpu::PollType::wait_indefinitely());
    }

    #[test]
    fn errors_on_a_lost_device_are_said_not_panicked() {
        let gpu = Gpu::new().unwrap();
        gpu.watch();
        gpu.mark_lost();
        write_invalid(&gpu);
    }

    #[test]
    #[should_panic(expected = "wgpu error")]
    fn other_errors_still_panic() {
        let gpu = Gpu::new().unwrap();
        gpu.watch();
        write_invalid(&gpu);
    }
}
