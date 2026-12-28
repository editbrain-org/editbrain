//! The editbrain engine: one process owning the session, the audio device, the GPU and
//! the preview window, controlled entirely through its socket (see proto/editbrain/v1).

mod ai_policy;
mod media_moves;
mod project_back;
mod project_copies;
mod align;
mod alpha;
mod automask;
mod sync_map;
mod sync_report;
mod sync_solve;
mod multicam_grid;
mod bin_reader;
mod buses;
mod caption_draw;
mod matte;
mod colour;
mod compositing;
mod controller;
mod edit_list;
mod correction;
mod dialogue;
mod editing;
mod characters;
mod faces;
mod performances;
mod fast_track;
mod flow;
mod waveforms;
mod generate;
mod titles;
mod particle_clips;
mod settings_file;
mod particle_sound;
mod ingesting;
mod inserts;
mod keymap;
mod lghelper;
mod libraries;
mod locks;
mod about;
mod machine;
mod storage;
mod output;
mod output_picture;
mod paint;
mod stabilize;
mod ofx_glue;
mod plugin_glue;
mod playback;
mod preferences;
mod priority;
mod proxies;
mod read_speed;
mod render;
mod renders;
mod render_cache;
#[cfg(unix)]
mod shared_out;
#[cfg(windows)]
#[path = "shared_out_win.rs"]
mod shared_out;
mod client_window;
mod analytics;
mod scope;
mod scenes;
mod slates;
mod script;
mod super_tracks;
mod server;
mod speech;
mod settings;
mod stream;
mod thumbs;
mod transcribing;
mod trash;
mod waveform;
mod word_fixes;
mod word_index;

use text::tx;
use std::path::PathBuf;
use std::sync::mpsc::{Sender, channel};
use std::sync::{Arc, Mutex, RwLock};

use anyhow::Result;
use api::v1::{self, client_message, command};
use clap::Parser;
use compositor::Gpu;
use winit::application::ApplicationHandler;
use winit::event::{ElementState, WindowEvent};
use winit::event_loop::{ActiveEventLoop, EventLoop, EventLoopProxy};
use winit::keyboard::{ModifiersState, PhysicalKey};
use winit::window::{Window, WindowId};

use controller::{Controller, Request, ViewerControl, ViewerEvent, ViewerInfo};
use keymap::{Action, KeyMap};
use render::{RenderMsg, RenderStatus};

#[derive(Parser)]
#[command(about = "The editbrain engine")]
struct Args {
    /// Socket to listen on. Default: $EDITBRAIN_SOCKET, else $XDG_RUNTIME_DIR/editbrain/engine.sock
    #[arg(long)]
    socket: Option<PathBuf>,
    /// No preview window (no display needed).
    #[arg(long)]
    headless: bool,
    /// The library worker's engine: libraries, ingest, transcription and proxies only. No
    /// graphics card, no picture, no window (headless): what plays or draws is refused.
    #[arg(long)]
    library_only: bool,
}

fn default_socket() -> PathBuf {
    if let Some(p) = std::env::var_os("EDITBRAIN_SOCKET") {
        return PathBuf::from(p);
    }
    platform::paths::runtime_dir().join("editbrain").join("engine.sock")
}

struct ProxyViewer(EventLoopProxy<ViewerEvent>, Arc<Mutex<ViewerInfo>>);

impl ViewerControl for ProxyViewer {
    fn send(&self, e: ViewerEvent) -> Result<()> {
        self.0.send_event(e).map_err(|_| anyhow::anyhow!(tx!("the viewer has shut down")))
    }

    fn info(&self) -> ViewerInfo {
        self.1.lock().unwrap().clone()
    }
}

/// Let the engine hold as many files open as the system allows it. Every clip of an
/// open project is opened, and a proxy is a file per 96 frames, so a project of long
/// proxied clips passes the usual soft limit of 1024 (ingest then fails with "too many
/// open files"). The hard limit is the system's own cap; FFmpeg children inherit it.
/// None where the system has no such limit (Windows).
fn raise_open_files() -> Option<(u64, u64)> {
    platform::process::raise_open_files()
}

fn main() -> Result<()> {
    // Before anything else: this program started as a helper's first stage becomes it.
    platform::process::helper_stage();
    // macOS: never an application of its own in the Dock (it has no windows).
    platform::process::not_an_application();
    // macOS: and never napped, which would slow its threads and throttle its disk a while
    // after playing stops (platform::process::never_napped).
    platform::process::never_napped("editing");
    // NVIDIA's OpenGL busy-waits for the refresh unless told to sleep: the engine's own
    // viewers (its window, scopes' windows) as the shell's (editbrain_shell/__main__.py).
    // Read when the driver loads; one set by hand is kept.
    if std::env::var_os("__GL_YIELD").is_none() {
        // SAFETY: the first thing main does, before any thread is started.
        unsafe { std::env::set_var("__GL_YIELD", "USLEEP") };
    }
    platform::process::keep_memory_where_it_is();
    let args = Args::parse();
    let files = raise_open_files().map_or(String::new(), |(n, _)| format!("; up to {n} open files"));
    let socket = args.socket.unwrap_or_else(default_socket);
    // The socket first, before any thread or GPU device: refused (another engine on it),
    // this engine stops here with nothing to tear down (server::bind says why).
    let listener = match server::bind(&socket) {
        Ok(l) => l,
        Err(e) => {
            eprintln!("editbrain engine: not starting: {e:#}");
            std::process::exit(2);
        }
    };
    // The viewer socket beside it is bound later, once render threads run; a path too long
    // for a socket (108 bytes on Linux) is refused here, before any thread or GPU device:
    // an error returned with the render threads up crashed in NVIDIA's driver at exit.
    let viewer = shared_out::viewer_socket(&socket);
    if viewer.as_os_str().len() >= 108 {
        eprintln!("editbrain engine: not starting: the socket path {} is too long for its viewer socket beside it ({} bytes, 107 at most)", socket.display(), viewer.as_os_str().len());
        drop(listener);
        let _ = std::fs::remove_file(&socket);
        std::process::exit(2);
    }
    // The GPU first: the settings tell figures measured on another machine (or card) by it.
    // Not for the library worker's engine (--library-only): it draws nothing.
    let gpu = if args.library_only { None } else { Some(Arc::new(Gpu::new()?)) };
    if let Some(gpu) = &gpu {
        analytics::set_gpu(&gpu.adapter.get_info().name, gpu.video_memory());
    }
    if args.library_only {
        faces::leave_waiting_alone();
    }
    let settings = if args.library_only { settings::Settings::load_keeping_measured() } else { settings::Settings::load() };
    // Third-party audio plugins: the catalog read, and a look for new or changed ones
    // in the background unless turned off (preference plugins.no_scan_at_start).
    plugin_glue::init();
    ofx_glue::init();
    // Library parts on shared storage are written only by the machine they name; any a
    // killed engine left changed here go back now.
    {
        let me = machine::this();
        ingest::catalog::set_machine(&me.id, &me.name);
    }
    std::thread::spawn(ingest::catalog::publish_left);
    let card = gpu.as_ref().map_or_else(|| "library only, no graphics card".to_string(), |g| g.name());
    eprintln!("editbrain engine: {card}; working space {}; socket {}{files}", settings.working_space.name(), socket.display());

    // A render thread per monitor, each paced by the screen its window is on. Each has
    // a wgpu device of its own: configuring a swapchain waits for its device to go idle
    // and fails if another thread submits meanwhile, and one device shared by two
    // threads presenting at their own rates lost a window's configuration (M7 step 8).
    let mut monitors = Vec::new();
    for (i, name) in ["render", "render-source"].into_iter().enumerate() {
        let (tx, rx) = channel::<RenderMsg>();
        let status = Arc::new(Mutex::new(RenderStatus::default()));
        let Some(gpu) = (if i == 0 { gpu.clone() } else if gpu.is_some() { Some(Arc::new(Gpu::new()?)) } else { None }) else {
            // Library only: what is sent to draw is let go, so anything waiting on an
            // answer is told no at once.
            std::thread::Builder::new().name(format!("{name}-off")).spawn(move || while rx.recv().is_ok() {})?;
            monitors.push((tx, status));
            continue;
        };
        let (st, space) = (status.clone(), settings.working_space);
        std::thread::Builder::new().name(name.into()).spawn(move || {
            if let Err(e) = render::run(gpu, space, rx, st) {
                eprintln!("{name} thread failed: {e:#}");
                std::process::exit(1);
            }
        })?;
        monitors.push((tx, status));
    }
    let source = monitors.pop().unwrap();
    let (render_tx, status) = monitors.pop().unwrap();

    let event_loop = if args.headless || args.library_only {
        None
    } else {
        let mut b = EventLoop::<ViewerEvent>::with_user_event();
        // In shared display the engine's own window is drawn by a viewer, with GL on
        // X11 (as the shell's monitors are): the window on X11 too.
        #[cfg(all(unix, not(target_os = "macos")))]
        if shared_out::shared_display() {
            use winit::platform::x11::EventLoopBuilderExtX11;
            b.with_x11();
        }
        Some(b.build()?)
    };
    // Viewers in other processes (the shell's monitors) take the picture through shared
    // images on the socket beside the engine's; one of the record monitor's closes the
    // engine's own window, as a client's window given to it does.
    {
        let close_own: Option<Box<dyn Fn() + Send + Sync>> = event_loop.as_ref().map(|el| {
            let p = std::sync::Mutex::new(el.create_proxy());
            Box::new(move || {
                let _ = p.lock().unwrap().send_event(ViewerEvent::Close);
            }) as Box<dyn Fn() + Send + Sync>
        });
        shared_out::listen(&shared_out::viewer_socket(&socket), render_tx.clone(), source.0.clone(), close_own)?;
    }
    let info = Arc::new(Mutex::new(ViewerInfo::default()));
    let viewer: Option<Box<dyn ViewerControl>> = event_loop.as_ref().map(|el| Box::new(ProxyViewer(el.create_proxy(), info.clone())) as Box<dyn ViewerControl>);

    // The scopes, on a thread of their own with a device of their own (made when first
    // shown), fed samples by the record monitor's render thread.
    let scopes = {
        let (tx, rx) = channel::<scope::ScopeMsg>();
        let status = Arc::new(Mutex::new(scope::ScopeStatus::default()));
        let st = status.clone();
        std::thread::Builder::new().name("scopes".into()).spawn(move || {
            if let Err(e) = scope::run(rx, st) {
                eprintln!("scopes thread failed: {e:#}");
            }
        })?;
        (tx, status)
    };
    let (ctl_tx, ctl_rx) = channel::<Request>();
    let keys = Arc::new(RwLock::new(KeyMap::default()));
    {
        let c = Controller::new(settings, render_tx.clone(), status.clone(), source, scopes, viewer, keys.clone());
        // A panic on the controller's thread would leave the engine up and answering
        // nothing (every request waits on it): it stops instead, so its client sees it go.
        std::thread::Builder::new().name("controller".into()).spawn(move || {
            if std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| c.run(ctl_rx))).is_err() {
                eprintln!("the controller's thread panicked (above): the engine stops, as it could answer nothing more");
                std::process::exit(101);
            }
        })?;
    }
    {
        let tx = ctl_tx.clone();
        std::thread::Builder::new().name("server".into()).spawn(move || {
            if let Err(e) = server::listen(listener, tx) {
                eprintln!("socket server failed: {e:#}");
                std::process::exit(1);
            }
        })?;
    }

    match event_loop {
        Some(el) => {
            let mut app = App { window: None, render: render_tx, controller: ctl_tx, keys, mods: ModifiersState::empty(), hold: keymap::Hold::new(), next_id: 1 << 48, info, own_viewer: None };
            el.run_app(&mut app)?;
        }
        None => loop {
            std::thread::park();
        },
    }
    ingest::catalog::publish_all();
    let _ = std::fs::remove_file(&socket);
    Ok(())
}

/// The main thread's job: own the viewer window and turn its keys into commands.
struct App {
    window: Option<Arc<Window>>,
    render: Sender<RenderMsg>,
    controller: Sender<Request>,
    keys: Arc<RwLock<KeyMap>>,
    mods: ModifiersState,
    /// Keys held together: hold K, tap J or L.
    hold: keymap::Hold<PhysicalKey>,
    next_id: u64,
    /// What status reports of the window.
    info: Arc<Mutex<ViewerInfo>>,
    /// In shared display, what draws the window.
    own_viewer: Option<shared_out::Viewer>,
}

/// The engine's own window's X11 id (None on Wayland: shared display puts it on X11), or its
/// HWND on Windows.
fn own_window_xid(w: &Window) -> Option<u32> {
    use winit::raw_window_handle::{HasWindowHandle, RawWindowHandle};
    match w.window_handle().ok()?.as_raw() {
        RawWindowHandle::Xlib(h) => u32::try_from(h.window).ok(),
        RawWindowHandle::Xcb(h) => Some(h.window.get()),
        // An HWND: its value fits in 32 bits (Windows keeps them so for 32-bit programs).
        RawWindowHandle::Win32(h) => u32::try_from(h.hwnd.get()).ok(),
        _ => None,
    }
}

impl App {
    fn command(&mut self, kind: command::Kind) {
        self.next_id += 1;
        let msg = v1::ClientMessage { kind: Some(client_message::Kind::Command(v1::Command { id: self.next_id, transaction: 0, kind: Some(kind) })) };
        let _ = self.controller.send(Request { msg, reply: None, client: 0, events: None });
    }

    fn close(&mut self) {
        // Its viewer first (its GL surface goes before the window), then the window.
        drop(self.own_viewer.take());
        shared_out::OWN_WINDOW.store(0, std::sync::atomic::Ordering::SeqCst);
        let _ = self.render.send(RenderMsg::DropSurface);
        self.window = None;
        self.note();
    }

    /// Say where the window is and what screens there are.
    fn note(&self) {
        let mut info = self.info.lock().unwrap();
        info.full_screen = self.window.as_ref().is_some_and(|w| w.fullscreen().is_some());
        info.screen = self.window.as_ref().and_then(|w| w.current_monitor()).and_then(|m| m.name()).unwrap_or_default();
    }

    fn screens(&self, el: &ActiveEventLoop) {
        let screens: Vec<_> = el
            .available_monitors()
            .map(|m| (m.name().unwrap_or_default(), m.size().width, m.size().height, m.refresh_rate_millihertz().map_or(0.0, |r| r as f64 / 1000.0)))
            .collect();
        render::set_screen_rates(screens.iter().map(|s| s.3).collect());
        self.info.lock().unwrap().screens = screens;
    }
}

/// Borderless full screen on the screen named (or the window's own), or None.
fn full_screen(el: &ActiveEventLoop, on: bool, screen: &str) -> Option<winit::window::Fullscreen> {
    let m = el.available_monitors().find(|m| m.name().as_deref() == Some(screen));
    on.then(|| winit::window::Fullscreen::Borderless(m))
}

impl ApplicationHandler<ViewerEvent> for App {
    fn resumed(&mut self, el: &ActiveEventLoop) {
        self.screens(el);
    }

    fn user_event(&mut self, el: &ActiveEventLoop, event: ViewerEvent) {
        match event {
            ViewerEvent::Open { width, height, full_screen: fs, screen } => {
                self.screens(el);
                if let Some(w) = &self.window {
                    // Full screen (or out of it) first, then the size: a window manager
                    // ignores a full-screen window's size request, so asked first, coming
                    // back to a window kept whatever size the window manager chose.
                    w.set_fullscreen(full_screen(el, fs, &screen));
                    if width > 0 && height > 0 && !fs {
                        let _ = w.request_inner_size(winit::dpi::PhysicalSize::new(width, height));
                    }
                    self.note();
                    return;
                }
                let (w, h) = if width > 0 && height > 0 { (width, height) } else { (1280, 720) };
                let attrs = Window::default_attributes()
                    .with_title("editbrain viewer")
                    .with_inner_size(winit::dpi::PhysicalSize::new(w, h))
                    .with_fullscreen(full_screen(el, fs, &screen));
                match el.create_window(attrs) {
                    Ok(win) => {
                        let win = Arc::new(win);
                        let hz = win.current_monitor().and_then(|m| m.refresh_rate_millihertz()).map_or(60.0, |m| m as f64 / 1000.0);
                        match own_window_xid(&win).filter(|_| shared_out::shared_display()).zip(shared_out::SOCKET.get()) {
                            // Shared display: a viewer of the engine's own draws it, as the
                            // shell's do theirs; the engine makes no swapchain.
                            Some((xid, socket)) => {
                                shared_out::OWN_WINDOW.store(xid, std::sync::atomic::Ordering::SeqCst);
                                // One that can't draw it (no GL for it, say): the engine's own
                                // swapchain instead, as in window display.
                                let (render, w) = (self.render.clone(), win.clone());
                                let on_end = Box::new(move |end: shared_out::End| {
                                    if end.never_drew() {
                                        eprintln!("{} the viewer window not drawn by a viewer ({:?}); the engine presents into it itself", compositor::gpu::clock(), end.failed);
                                        let _ = render.send(RenderMsg::Surface(w, hz));
                                    }
                                });
                                let _ = self.render.send(RenderMsg::OwnWindow(Some(win.clone())));
                                match shared_out::Viewer::open(socket, shared_out::Role::Record, xid, Some(on_end)) {
                                    Ok(v) => self.own_viewer = Some(v),
                                    Err(e) => {
                                        eprintln!("the viewer window could not be drawn by a viewer: {e:#}");
                                        let _ = self.render.send(RenderMsg::Surface(win.clone(), hz));
                                    }
                                }
                            }
                            None => {
                                let _ = self.render.send(RenderMsg::Surface(win.clone(), hz));
                            }
                        }
                        self.window = Some(win);
                        self.note();
                    }
                    Err(e) => eprintln!("could not open the viewer: {e}"),
                }
            }
            ViewerEvent::Close => self.close(),
            ViewerEvent::Quit => {
                self.close();
                el.exit();
            }
        }
    }

    fn window_event(&mut self, _el: &ActiveEventLoop, _id: WindowId, event: WindowEvent) {
        match event {
            WindowEvent::Resized(size) => {
                let _ = self.render.send(RenderMsg::Resize(size.width, size.height));
                self.note();
            }
            WindowEvent::Moved(_) => self.note(),
            WindowEvent::CloseRequested => {
                eprintln!("{} the engine's own window closes: its close button, or the window manager", compositor::gpu::clock());
                self.close()
            }
            WindowEvent::ModifiersChanged(m) => self.mods = m.state(),
            WindowEvent::Focused(false) => {
                if self.hold.lost() {
                    self.command(command::Kind::Shuttle(v1::Shuttle { direction: 0 }));
                }
            }
            WindowEvent::KeyboardInput { event, .. } if event.state == ElementState::Released => {
                if self.hold.release(&event.physical_key) {
                    self.command(command::Kind::Shuttle(v1::Shuttle { direction: 0 }));
                }
            }
            WindowEvent::KeyboardInput { event, .. } if event.state == ElementState::Pressed => {
                use command::Kind as K;
                use winit::platform::modifier_supplement::KeyEventExtModifierSupplement;
                let repeat = event.repeat;
                let key = event.key_without_modifiers();
                let Some(name) = keymap::press_name(&key, self.mods) else { return };
                let mut action = self.keys.read().unwrap().0.get(&name).copied();
                // A stop key bound with modifiers (ctrl+k) is still holding them down: the
                // shuttle key tapped with it counts as itself.
                if action.is_none() && self.hold.stopping() {
                    action = keymap::press_name(&key, ModifiersState::empty())
                        .and_then(|bare| self.keys.read().unwrap().0.get(&bare).copied())
                        .filter(|a| matches!(a, Action::ShuttleForward | Action::ShuttleBack));
                }
                let Some(action) = action else { return };
                let press = self.hold.press(action, event.physical_key, repeat);
                self.command(match keymap::press_command(press) {
                    Some(k) => k,
                    // Through the command, as any client would: full screen where it is, or back.
                    None if action == Action::FullScreen => {
                        let on = self.window.as_ref().is_some_and(|w| w.fullscreen().is_none());
                        K::SetViewer(v1::SetViewer { open: true, full_screen: on, ..Default::default() })
                    }
                    None => return,
                });
            }
            _ => {}
        }
    }
}
