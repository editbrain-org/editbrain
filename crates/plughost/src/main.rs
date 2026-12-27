//! editbrain-plughost: one audio plugin hosted in a process of its own, for the engine
//! (crates/plugins; docs/compositing-audio-spec.md, "Third-party audio plugins").
//!
//!     editbrain-plughost probe <format> <path>   # the plugins in a file, as JSON
//!     editbrain-plughost host                    # serve the engine on fd 3 (Windows: stdin and stdout)
//!
//! A probe prints {"plugins": [...]}: each plugin's id, name, vendor, category, main
//! input and output channels, settings, latency and whether it has a window. Hosting, it
//! answers the requests crates/plugins/src/proto.rs describes, one at a time, on one
//! thread: the plugin's main-thread and audio-thread calls are made from it in turn, and
//! it says which it is in when the plugin asks.
//!
//! The plugin is fitted to the chain's channels: as many in and out as the chain has;
//! a stereo plugin on a mono signal fed it on both sides and its two outputs averaged; a
//! mono plugin on a stereo signal run twice, once a side. Anything else is refused,
//! with the channels named.

#[cfg(any(unix, windows))]
mod clap;
// LV2 on Linux only so far: lilv, which reads its bundles, isn't built for Windows here
// (docs/windows.md, "Audio plugins on Windows"), and rust-lv2 refuses macOS.
#[cfg(target_os = "linux")]
mod lv2;
#[cfg(any(unix, windows))]
mod vst3;
#[cfg(target_os = "linux")]
mod window;
#[cfg(windows)]
#[path = "window_win.rs"]
mod window;
#[cfg(target_os = "macos")]
#[path = "window_mac.rs"]
mod window;

#[cfg(any(unix, windows))]
use text::tx;
use std::io::Write;
#[cfg(unix)]
use std::os::fd::FromRawFd;
#[cfg(unix)]
use std::os::unix::net::UnixStream;
#[cfg(any(unix, windows))]
use std::time::{Duration, Instant};

#[cfg(any(unix, windows))]
use anyhow::{Result, bail};
#[cfg(any(unix, windows))]
use plugins::proto;
#[cfg(any(unix, windows))]
use serde_json::{Value as Json, json};

/// What an editor waits on: a file descriptor (Linux's editors' run loops); none on Windows,
/// where an editor runs on the window messages the host pumps.
#[cfg(unix)]
pub use std::os::fd::RawFd;
#[cfg(windows)]
pub type RawFd = i32;

/// A loaded plugin, whatever its format.
#[cfg(any(unix, windows))]
pub trait Hosted {
    /// Its settings' values now, in the order the probe listed them.
    fn values(&mut self) -> Vec<f32>;
    fn latency(&mut self) -> usize;
    /// `frames` of `audio` (as many channels as it takes in) through it, in place, with
    /// setting changes (index, value) at the block's start.
    fn process(&mut self, audio: &mut [Vec<f32>], frames: usize, changes: &[(u32, f32)]);
    fn reset(&mut self);
    fn state(&mut self) -> Result<Vec<u8>>;
    fn set_state(&mut self, state: &[u8]) -> Result<()>;
    /// Main input and output channels.
    fn channels(&self) -> (usize, usize);

    // Its own window (its editor), for the formats that have one here.

    /// Its editor made and put in X11 window `parent`: its size, and whether it can be
    /// resized.
    fn gui_open(&mut self, _parent: u32) -> Result<(u32, u32, bool)> {
        bail!(tx!("its window can't be opened here yet"))
    }
    fn gui_close(&mut self) {}
    /// The window was given a new size: the size the editor takes.
    fn gui_resize(&mut self, _w: u32, _h: u32) -> Option<(u32, u32)> {
        None
    }
    /// What its editor waits on: file descriptors, and when its next timer is due.
    fn gui_waits(&self) -> (Vec<RawFd>, Option<Instant>) {
        (Vec::new(), None)
    }
    /// Its ready descriptors and due timers run, and what it asked of the host done.
    fn gui_idle(&mut self, _ready: &[RawFd]) {}
    /// What it said since last asked (edits in its window, a new size, a changed state).
    fn take_events(&mut self) -> Vec<HostEvent> {
        Vec::new()
    }
}

/// What a plugin says unasked (from its own window, mostly).
#[cfg(any(unix, windows))]
#[derive(Debug, Clone)]
pub enum HostEvent {
    /// A setting changed, by its index in the probe's list.
    Edit(usize, f32),
    /// A drag on a setting began, or ended.
    Begin(usize),
    End(usize),
    /// Something beyond its settings changed (a preset loaded, a file chosen).
    Dirty,
    /// Its editor wants this size.
    Resize(u32, u32),
    /// Its editor closed itself.
    Closed,
}

/// A plugin fitted to a chain's channels (one, or one a side).
#[cfg(any(unix, windows))]
struct Fitted {
    parts: Vec<Box<dyn Hosted>>,
    chain: usize,
    way: Way,
    scratch: Vec<Vec<f32>>,
    /// Edits made in the first's window, for the others (a mono plugin run once a side).
    others: Vec<(u32, f32)>,
}

#[cfg(any(unix, windows))]
#[derive(Clone, Copy, PartialEq)]
enum Way {
    /// As many in and out as the chain.
    Same,
    /// Stereo plugin, mono chain.
    Spread,
    /// Mono plugin, a copy a channel.
    PerChannel,
}

#[cfg(any(unix, windows))]
impl Fitted {
    fn process(&mut self, audio: &mut [Vec<f32>], frames: usize, changes: &[(u32, f32)]) {
        match self.way {
            Way::Same => self.parts[0].process(audio, frames, changes),
            Way::Spread => {
                self.scratch.resize_with(2, Vec::new);
                for s in self.scratch.iter_mut() {
                    s.clear();
                    s.extend_from_slice(&audio[0][..frames]);
                }
                self.parts[0].process(&mut self.scratch, frames, changes);
                for i in 0..frames {
                    audio[0][i] = 0.5 * (self.scratch[0][i] + self.scratch[1][i]);
                }
            }
            Way::PerChannel => {
                let others: Vec<(u32, f32)> = changes.iter().copied().chain(std::mem::take(&mut self.others)).collect();
                for (k, p) in self.parts.iter_mut().enumerate() {
                    self.scratch.resize_with(1, Vec::new);
                    self.scratch[0].clear();
                    self.scratch[0].extend_from_slice(&audio[k][..frames]);
                    p.process(&mut self.scratch, frames, if k == 0 { changes } else { &others });
                    audio[k][..frames].copy_from_slice(&self.scratch[0][..frames]);
                }
            }
        }
    }
}

#[cfg(any(unix, windows))]
fn load(format: &str, path: &str, id: &str, chain: usize, sample_rate: f64, max_frames: usize) -> Result<Fitted> {
    let one = || -> Result<Box<dyn Hosted>> {
        match format {
            "clap" => Ok(Box::new(clap::Instance::load(path, id, sample_rate, max_frames)?)),
            #[cfg(target_os = "linux")]
            "lv2" => Ok(Box::new(lv2::Instance::load(path, id, sample_rate, max_frames)?)),
            #[cfg(windows)]
            "lv2" => bail!(tx!("LV2 plugins aren't hosted on Windows yet (CLAP and VST3 are)")),
            #[cfg(target_os = "macos")]
            "lv2" => bail!(tx!("LV2 plugins aren't hosted on macOS yet (CLAP and VST3 are)")),
            "vst3" => Ok(Box::new(vst3::Instance::load(path, id, sample_rate, max_frames)?)),
            f => bail!(tx!("{f} plugins aren't hosted yet")),
        }
    };
    let first = one()?;
    let (i, o) = first.channels();
    let way = if i == chain && o == chain {
        Way::Same
    } else if chain == 1 && i == 2 && o == 2 {
        Way::Spread
    } else if i == 1 && o == 1 && chain > 1 {
        Way::PerChannel
    } else if i == 0 {
        bail!(tx!("it takes no sound in: it isn't an effect"))
    } else {
        bail!(text::txn!("it takes {n} channel in and gives {o} out; this chain has {chain}", "it takes {n} channels in and gives {o} out; this chain has {chain}", i))
    };
    let mut parts = vec![first];
    if way == Way::PerChannel {
        for _ in 1..chain {
            parts.push(one()?);
        }
    }
    Ok(Fitted { parts, chain, way, scratch: Vec::new(), others: Vec::new() })
}

/// The window the editor is in, while it is open.
#[cfg(any(unix, windows))]
struct Gui {
    win: window::Window,
    resizable: bool,
}

#[cfg(any(unix, windows))]
fn send_event(s: &mut impl Write, v: Json) -> Result<()> {
    proto::write_frame(s, proto::JSON, v.to_string().as_bytes())?;
    Ok(())
}

/// What the plugin said, sent on to the engine (and an edit given to the other copies).
#[cfg(any(unix, windows))]
fn pass_events(s: &mut impl Write, f: &mut Fitted, gui: &mut Option<Gui>) -> Result<()> {
    for ev in f.parts[0].take_events() {
        match ev {
            HostEvent::Edit(i, v) => {
                if f.parts.len() > 1 {
                    f.others.push((i as u32, v));
                }
                send_event(s, json!({"event": "edit", "index": i, "value": v}))?;
            }
            HostEvent::Begin(i) => send_event(s, json!({"event": "begin", "index": i}))?,
            HostEvent::End(i) => send_event(s, json!({"event": "end", "index": i}))?,
            HostEvent::Dirty => send_event(s, json!({"event": "dirty"}))?,
            HostEvent::Resize(w, h) => {
                if let Some(g) = gui.as_mut() {
                    g.win.resize(w, h, g.resizable);
                }
            }
            HostEvent::Closed => {
                *gui = None;
                send_event(s, json!({"event": "closed"}))?;
            }
        }
    }
    Ok(())
}

#[cfg(unix)]
fn serve() -> Result<()> {
    let mut s = unsafe { UnixStream::from_raw_fd(3) };
    let mut fitted: Option<Fitted> = None;
    let mut gui: Option<Gui> = None;
    loop {
        // What to wait on: the engine, and with a window open its X connection and
        // whatever the editor waits on (its descriptors, its next timer).
        let (fds, next) = match (&gui, &fitted) {
            (Some(g), Some(f)) => {
                let (mut fds, next) = f.parts[0].gui_waits();
                fds.insert(0, g.win.fd());
                (fds, next)
            }
            _ => (Vec::new(), None),
        };
        let waits: Vec<i32> = std::iter::once(3).chain(fds.iter().copied()).collect();
        let timeout = gui.as_ref().map(|_| next.map_or(Duration::from_millis(16), |t| t.saturating_duration_since(Instant::now())).min(Duration::from_millis(16)));
        let ready = platform::ipc::wait_readable(&waits, timeout).map_err(|e| anyhow::anyhow!("poll: {e}"))?;  // not text
        if ready[0] {
            let (tag, body) = match proto::read_frame(&mut s) {
                Ok(f) => f,
                Err(_) => return Ok(()), // the engine went
            };
            if !answer(tag, &body, &mut s, &mut fitted, &mut gui)? {
                return Ok(());
            }
        }
        if let (Some(f), true) = (fitted.as_mut(), gui.is_some()) {
            let ready: Vec<RawFd> = waits.iter().zip(&ready).skip(2).filter(|&(_, &r)| r).map(|(&fd, _)| fd).collect();
            for ev in gui.as_mut().map(|g| g.win.events()).unwrap_or_default() {
                match ev {
                    window::WinEvent::Closed => {
                        f.parts[0].gui_close();
                        gui = None;
                        send_event(&mut s, json!({"event": "closed"}))?;
                        break;
                    }
                    window::WinEvent::Resized(w, h) => {
                        if let Some((w2, h2)) = f.parts[0].gui_resize(w, h)
                            && (w2, h2) != (w, h)
                            && let Some(g) = gui.as_mut()
                        {
                            g.win.resize(w2, h2, g.resizable);
                        }
                    }
                }
            }
            if gui.is_some() {
                f.parts[0].gui_idle(&ready);
            }
            pass_events(&mut s, f, &mut gui)?;
        }
    }
}

/// One frame from the engine answered (a block processed, a request handled); false once
/// it asked the host to quit.
#[cfg(any(unix, windows))]
fn answer(tag: u8, body: &[u8], s: &mut impl Write, fitted: &mut Option<Fitted>, gui: &mut Option<Gui>) -> Result<bool> {
    match tag {
        proto::PROCESS => {
            let Some(f) = fitted.as_mut() else {
                proto::write_frame(s, proto::JSON, json!({"ok": false, "error": "no plugin loaded"}).to_string().as_bytes())?;
                return Ok(true);
            };
            let (frames, mut audio, changes) = proto::parse_process(body)?;
            if audio.len() != f.chain {
                proto::write_frame(s, proto::JSON, json!({"ok": false, "error": format!("a block of {} channels for a chain of {}", audio.len(), f.chain)}).to_string().as_bytes())?;
                return Ok(true);
            }
            f.process(&mut audio, frames, &changes);
            // What it said while processing goes first, so the engine has it before the
            // block.
            pass_events(s, f, gui)?;
            proto::write_frame(s, proto::AUDIO, &proto::audio_payload(&audio, frames))?;
        }
        proto::JSON => {
            let req: Json = serde_json::from_slice(body).unwrap_or(Json::Null);
            let reply = match handle(&req, fitted, gui) {
                Ok(Some(mut v)) => {
                    v["ok"] = json!(true);
                    v
                }
                Ok(None) => return Ok(false),
                Err(e) => json!({"ok": false, "error": format!("{e:#}"), "error_shown": text::shown(&e)}),
            };
            proto::write_frame(s, proto::JSON, reply.to_string().as_bytes())?;
        }
        t => bail!("a frame tagged {what:?}", what = t as char),  // not text
    }
    Ok(true)
}

/// Serving the engine on Windows (docs/windows.md, "Audio plugins on Windows"): its frames
/// come on stdin and go back on stdout, the channel kept apart from anything a plugin
/// prints (stdout pointed at stderr before a plugin is loaded). A thread reads the frames;
/// this thread answers them and, while an editor is open, pumps the window messages it runs
/// on and gives it its idle time (every 16 ms at most).
#[cfg(windows)]
fn serve() -> Result<()> {
    use std::os::windows::io::FromRawHandle;
    use std::sync::mpsc::{RecvTimeoutError, channel};
    use windows_sys::Win32::System::Console::{GetStdHandle, STD_ERROR_HANDLE, STD_INPUT_HANDLE, STD_OUTPUT_HANDLE, SetStdHandle};
    unsafe extern "C" {
        fn _dup2(from: i32, to: i32) -> i32;
    }
    // SAFETY: the process's own standard handles, taken once for the channel; then its
    // stdout (the handle, and the C runtime's fd 1 plugins print through) made its stderr.
    // The channel's end of stdout is a copy: pointing fd 1 elsewhere closes the handle it had.
    let (from_engine, mut to_engine) = unsafe {
        let (i, o) = (GetStdHandle(STD_INPUT_HANDLE), GetStdHandle(STD_OUTPUT_HANDLE));
        let given = std::fs::File::from_raw_handle(o as _);
        let to_engine = given.try_clone()?;
        // The C runtime owns the one given (its fd 1), and closes it below.
        std::mem::forget(given);
        SetStdHandle(STD_OUTPUT_HANDLE, GetStdHandle(STD_ERROR_HANDLE));
        _dup2(2, 1);
        (std::fs::File::from_raw_handle(i as _), to_engine)
    };
    let (tx, rx) = channel::<(u8, Vec<u8>)>();
    std::thread::Builder::new().name("engine-in".into()).spawn(move || {
        let mut from_engine = from_engine;
        while let Ok(f) = proto::read_frame(&mut from_engine) {
            if tx.send(f).is_err() {
                break;
            }
        }
    })?;
    let mut fitted: Option<Fitted> = None;
    let mut gui: Option<Gui> = None;
    loop {
        let wait = gui.as_ref().map(|_| {
            let next = fitted.as_ref().and_then(|f| f.parts[0].gui_waits().1);
            next.map_or(Duration::from_millis(16), |t| t.saturating_duration_since(Instant::now())).min(Duration::from_millis(16))
        });
        let got = match wait {
            Some(t) => match rx.recv_timeout(t) {
                Ok(f) => Some(f),
                Err(RecvTimeoutError::Timeout) => None,
                Err(RecvTimeoutError::Disconnected) => return Ok(()), // the engine went
            },
            None => match rx.recv() {
                Ok(f) => Some(f),
                Err(_) => return Ok(()),
            },
        };
        if let Some((tag, body)) = got
            && !answer(tag, &body, &mut to_engine, &mut fitted, &mut gui)?
        {
            return Ok(());
        }
        if let (Some(f), true) = (fitted.as_mut(), gui.is_some()) {
            window::pump();
            for ev in gui.as_mut().map(|g| g.win.events()).unwrap_or_default() {
                match ev {
                    window::WinEvent::Closed => {
                        f.parts[0].gui_close();
                        gui = None;
                        send_event(&mut to_engine, json!({"event": "closed"}))?;
                        break;
                    }
                    window::WinEvent::Resized(w, h) => {
                        if let Some((w2, h2)) = f.parts[0].gui_resize(w, h)
                            && (w2, h2) != (w, h)
                            && let Some(g) = gui.as_mut()
                        {
                            g.win.resize(w2, h2, g.resizable);
                        }
                    }
                }
            }
            if gui.is_some() {
                f.parts[0].gui_idle(&[]);
            }
            pass_events(&mut to_engine, f, &mut gui)?;
        }
    }
}

#[cfg(any(unix, windows))]
fn handle(req: &Json, fitted: &mut Option<Fitted>, gui: &mut Option<Gui>) -> Result<Option<Json>> {
    let op = req["op"].as_str().unwrap_or("");
    if op == "quit" {
        if let (Some(f), true) = (fitted.as_mut(), gui.is_some()) {
            f.parts[0].gui_close();
            *gui = None;
        }
        return Ok(None);
    }
    if op == "load" {
        let s = |k: &str| req[k].as_str().unwrap_or("").to_string();
        let f = load(&s("format"), &s("path"), &s("id"), req["channels"].as_u64().unwrap_or(2) as usize, req["sample_rate"].as_f64().unwrap_or(48000.0), req["max_frames"].as_u64().unwrap_or(4096) as usize)?;
        *fitted = Some(f);
    }
    let Some(f) = fitted.as_mut() else { bail!("no plugin loaded") };  // not text
    Ok(Some(match op {
        "load" => json!({"latency": f.parts[0].latency(), "values": f.parts[0].values()}),
        "latency" => json!({"latency": f.parts[0].latency()}),
        "values" => json!({"values": f.parts[0].values()}),
        "reset" => {
            f.parts.iter_mut().for_each(|p| p.reset());
            json!({})
        }
        "state" => json!({"hex": proto::hex(&f.parts[0].state()?)}),
        "set_state" => {
            let b = req["hex"].as_str().and_then(proto::unhex).ok_or_else(|| anyhow::anyhow!("set_state needs hex"))?;  // not text
            for p in f.parts.iter_mut() {
                p.set_state(&b)?;
            }
            json!({"values": f.parts[0].values()})
        }
        "gui_open" => {
            if let Some(g) = gui.as_ref() {
                g.win.raise();
                return Ok(Some(json!({"window": g.win.id, "already": true})));
            }
            let title = req["title"].as_str().unwrap_or("Plugin");
            // The window first (the editor goes in it), at a size the editor then sets.
            let mut win = window::Window::new(title, 400, 300, req["transient_for"].as_u64().unwrap_or(0) as u32, false)?;
            let (w, h, resizable) = f.parts[0].gui_open(win.id)?;
            win.resize(w, h, resizable);
            let id = win.id;
            *gui = Some(Gui { win, resizable });
            json!({"window": id, "size": [w, h], "resizable": resizable})
        }
        "gui_close" => {
            // The editor first, then the window it is in (the other way round, its own
            // windows go from under it).
            if gui.is_some() {
                f.parts[0].gui_close();
                *gui = None;
            }
            json!({})
        }
        o => bail!("no request {o:?}"),  // not text
    }))
}

#[cfg(any(unix, windows))]
fn main() {
    let args: Vec<String> = std::env::args().collect();
    let r = match args.get(1).map(String::as_str) {
        Some("probe") if args.len() == 4 => {
            let got = match args[2].as_str() {
                "clap" => clap::probe(&args[3]),
                #[cfg(target_os = "linux")]
                "lv2" => lv2::probe(&args[3]),
                #[cfg(windows)]
                "lv2" => Err(anyhow::anyhow!(tx!("LV2 plugins aren't hosted on Windows yet (CLAP and VST3 are)"))),
                #[cfg(target_os = "macos")]
                "lv2" => Err(anyhow::anyhow!(tx!("LV2 plugins aren't hosted on macOS yet (CLAP and VST3 are)"))),
                "vst3" => vst3::probe(&args[3]),
                f => Err(anyhow::anyhow!(tx!("{f} plugins aren't hosted yet"))),
            };
            got.map(|ps| {
                let mut out = std::io::stdout();
                let _ = writeln!(out, "{}", json!({ "plugins": ps }));
            })
        }
        Some("host") => {
            // What goes wrong is answered in English and in the engine's language, which
            // it gave as it started this (docs/text.md).
            if let Some(why) = text::set_language_from_env() {
                eprintln!("language: {why}");
            }
            // A plugin that crashes is said by the engine; no core dump (and no desktop
            // notice of one) for it.
            platform::process::not_dumpable();
            #[cfg(unix)]
            x_errors_logged();
            serve()
        }
        _ => {
            eprintln!("usage: editbrain-plughost probe <clap|lv2|vst3> <path> | host");
            std::process::exit(2);
        }
    };
    if let Err(e) = r {
        eprintln!("{e:#}");
        std::process::exit(1);
    }
}

/// A plugin's category, as audio-dsp names them, from words it describes itself with.
#[cfg(any(unix, windows))]
pub fn category(words: &[String]) -> &'static str {
    let has = |w: &[&str]| words.iter().any(|x| w.contains(&x.to_lowercase().as_str()));
    if has(&["equalizer", "eq", "filter", "eqplugin", "filterplugin", "highpassplugin", "lowpassplugin", "bandpassplugin"]) {
        "filter"
    } else if has(&["compressor", "limiter", "gate", "expander", "de-esser", "transient-shaper", "dynamics", "compressorplugin", "limiterplugin", "gateplugin", "expanderplugin", "dynamicsplugin"]) {
        "dynamics"
    } else if has(&["reverb", "reverbplugin"]) {
        "reverb"
    } else if has(&["delay", "delayplugin"]) {
        "time"
    } else if has(&["chorus", "flanger", "phaser", "tremolo", "modulation", "chorusplugin", "flangerplugin", "phaserplugin", "modulatorplugin"]) {
        "modulation"
    } else if has(&["pitch-shifter", "pitch-correction", "pitchplugin"]) {
        "pitch"
    } else if has(&["restoration", "noise-reduction", "denoise"]) {
        "restoration"
    } else if has(&["utility", "mixing", "surround", "ambisonic", "spatialplugin", "mixerplugin", "utilityplugin", "tools", "spatial"]) {
        "channel"
    } else {
        "special"
    }
}

/// Xlib's default error handler ends the process (and can hang it doing so): a plugin's
/// editor that trips over an X error mustn't take the host down. Its errors are logged
/// instead (the editor sets its own handler if it wants one).
#[cfg(unix)]
fn x_errors_logged() {
    unsafe extern "C" fn logged(_display: *mut std::ffi::c_void, ev: *mut XErrorEvent) -> i32 {
        let e = unsafe { &*ev };
        eprintln!("plugin window: X error {} (request {}.{}) on {:#x}", e.error_code, e.request_code, e.minor_code, e.resourceid);
        0
    }
    #[repr(C)]
    struct XErrorEvent {
        kind: i32,
        display: *mut std::ffi::c_void,
        resourceid: std::ffi::c_ulong,
        serial: std::ffi::c_ulong,
        error_code: u8,
        request_code: u8,
        minor_code: u8,
    }
    type Handler = unsafe extern "C" fn(*mut std::ffi::c_void, *mut XErrorEvent) -> i32;
    // libX11 is the editors' (the host itself speaks X through x11rb): opened to set the
    // handler process-wide, and kept.
    if let Ok(lib) = unsafe { libloading::Library::new("libX11.so.6") } {
        if let Ok(set) = unsafe { lib.get::<unsafe extern "C" fn(Option<Handler>) -> Option<Handler>>(b"XSetErrorHandler\0") } {
            unsafe { set(Some(logged)) };
        }
        std::mem::forget(lib);
    }
}

/// Plugins aren't hosted on this system yet (its channel to the engine and its windows,
/// to come): every use says so.
#[cfg(not(any(unix, windows)))]
fn main() {
    eprintln!("editbrain-plughost: plugins aren't hosted on this system yet");
    std::process::exit(2);
}
