//! Hosting a CLAP plugin (clap-sys: the CLAP headers as Rust, MIT OR Apache-2.0).
//!
//! The file is opened with dlopen, its entry initialized, its factory asked for the
//! plugin. The host side answers thread-check (by which call it is making: main-thread
//! or audio-thread), log (to stderr: the engine's log), params, latency, state and audio
//! ports; everything else it says it doesn't have. Settings change as events at a block's
//! start. The plugin is activated once, for 48 kHz and blocks of up to `max_frames`, and
//! kept processing until the host quits.

use text::tx;
use std::ffi::{CStr, CString, c_char, c_void};
use std::ptr;
use crate::RawFd;
use std::sync::Mutex;
use std::sync::atomic::{AtomicBool, AtomicU32, Ordering};
use std::time::{Duration, Instant};

use anyhow::{Result, anyhow, bail, ensure};
use clap_sys::audio_buffer::clap_audio_buffer;
use clap_sys::entry::clap_plugin_entry;
use clap_sys::events::{
    CLAP_CORE_EVENT_SPACE_ID, CLAP_EVENT_PARAM_GESTURE_BEGIN, CLAP_EVENT_PARAM_GESTURE_END, CLAP_EVENT_PARAM_VALUE, clap_event_header, clap_event_param_gesture, clap_event_param_value, clap_input_events,
    clap_output_events,
};
use clap_sys::ext::audio_ports::{CLAP_AUDIO_PORT_IS_MAIN, CLAP_EXT_AUDIO_PORTS, clap_audio_port_info, clap_host_audio_ports, clap_plugin_audio_ports};
use clap_sys::ext::gui::{CLAP_EXT_GUI, clap_host_gui, clap_plugin_gui, clap_window, clap_window_handle};

/// The kind of window an editor goes in here: an X11 window (Linux), an HWND (Windows).
#[cfg(unix)]
const WINDOW_API: &std::ffi::CStr = clap_sys::ext::gui::CLAP_WINDOW_API_X11;
#[cfg(windows)]
const WINDOW_API: &std::ffi::CStr = clap_sys::ext::gui::CLAP_WINDOW_API_WIN32;
#[cfg(unix)]
const WINDOW_KIND: &str = "an X11 window";
#[cfg(windows)]
const WINDOW_KIND: &str = "a Windows window";

/// The editor's parent, as the API above has it.
fn window_handle(parent: u32) -> clap_window_handle {
    #[cfg(unix)]
    return clap_window_handle { x11: parent as std::ffi::c_ulong };
    #[cfg(windows)]
    return clap_window_handle { win32: parent as usize as *mut std::ffi::c_void };
}
use clap_sys::ext::posix_fd_support::{CLAP_EXT_POSIX_FD_SUPPORT, CLAP_POSIX_FD_READ, clap_host_posix_fd_support, clap_plugin_posix_fd_support};
use clap_sys::ext::timer_support::{CLAP_EXT_TIMER_SUPPORT, clap_host_timer_support, clap_plugin_timer_support};
use clap_sys::ext::latency::{CLAP_EXT_LATENCY, clap_host_latency, clap_plugin_latency};
use clap_sys::ext::log::{CLAP_EXT_LOG, clap_host_log, clap_log_severity};
use clap_sys::ext::params::{CLAP_EXT_PARAMS, CLAP_PARAM_IS_ENUM, CLAP_PARAM_IS_HIDDEN, CLAP_PARAM_IS_READONLY, CLAP_PARAM_IS_STEPPED, clap_host_params, clap_param_clear_flags, clap_param_info, clap_param_rescan_flags, clap_plugin_params};
use clap_sys::ext::state::{CLAP_EXT_STATE, clap_host_state, clap_plugin_state};
use clap_sys::ext::thread_check::{CLAP_EXT_THREAD_CHECK, clap_host_thread_check};
use clap_sys::factory::plugin_factory::{CLAP_PLUGIN_FACTORY_ID, clap_plugin_factory};
use clap_sys::host::clap_host;
use clap_sys::id::clap_id;
use clap_sys::plugin::clap_plugin;
use clap_sys::process::clap_process;
use clap_sys::stream::{clap_istream, clap_ostream};
use clap_sys::version::{CLAP_VERSION, clap_version_is_compatible};
use serde_json::{Value as Json, json};

/// Whether the call being made is an audio-thread one (thread-check's answer).
static AUDIO: AtomicBool = AtomicBool::new(false);

fn as_audio<T>(f: impl FnOnce() -> T) -> T {
    AUDIO.store(true, Ordering::Relaxed);
    let r = f();
    AUDIO.store(false, Ordering::Relaxed);
    r
}

fn text(p: *const c_char) -> String {
    if p.is_null() { String::new() } else { unsafe { CStr::from_ptr(p) }.to_string_lossy().into_owned() }
}

fn text_arr(a: &[c_char]) -> String {
    let n = a.iter().position(|c| *c == 0).unwrap_or(a.len());
    String::from_utf8_lossy(&a[..n].iter().map(|c| *c as u8).collect::<Vec<u8>>()).into_owned()
}

// ---- The host's side. ----

struct Ext<T>(T);
unsafe impl<T> Sync for Ext<T> {}

unsafe extern "C" fn is_main(_: *const clap_host) -> bool {
    !AUDIO.load(Ordering::Relaxed)
}
unsafe extern "C" fn is_audio(_: *const clap_host) -> bool {
    AUDIO.load(Ordering::Relaxed)
}
unsafe extern "C" fn log(_: *const clap_host, severity: clap_log_severity, msg: *const c_char) {
    if severity >= 2 {
        eprintln!("plugin: {}", text(msg));
    }
}
unsafe extern "C" fn nothing(_: *const clap_host) {}
unsafe extern "C" fn rescan(_: *const clap_host, _: clap_param_rescan_flags) {}
unsafe extern "C" fn clear(_: *const clap_host, _: clap_id, _: clap_param_clear_flags) {}
unsafe extern "C" fn no_flag(_: *const clap_host, _: u32) -> bool {
    false
}
unsafe extern "C" fn ports_rescan(_: *const clap_host, _: u32) {}
unsafe extern "C" fn latency_changed(h: *const clap_host) {
    unsafe { flags(h) }.latency.store(true, Ordering::Relaxed);
}
unsafe extern "C" fn dirty(h: *const clap_host) {
    unsafe { flags(h) }.dirty.store(true, Ordering::Relaxed);
}
unsafe extern "C" fn callback(h: *const clap_host) {
    unsafe { flags(h) }.callback.store(true, Ordering::Relaxed);
}
unsafe extern "C" fn restart(h: *const clap_host) {
    unsafe { flags(h) }.restart.store(true, Ordering::Relaxed);
}
unsafe extern "C" fn request_flush(h: *const clap_host) {
    unsafe { flags(h) }.flush.store(true, Ordering::Relaxed);
}
unsafe extern "C" fn gui_hints(_: *const clap_host) {}
unsafe extern "C" fn gui_resize(h: *const clap_host, w: u32, hh: u32) -> bool {
    *unsafe { flags(h) }.resize.lock().unwrap_or_else(|e| e.into_inner()) = Some((w, hh));
    true
}
unsafe extern "C" fn gui_show(_: *const clap_host) -> bool {
    true
}
unsafe extern "C" fn gui_closed(h: *const clap_host, _destroyed: bool) {
    unsafe { flags(h) }.closed.store(true, Ordering::Relaxed);
}
unsafe extern "C" fn fd_register(h: *const clap_host, fd: i32, f: u32) -> bool {
    let mut fds = unsafe { flags(h) }.fds.lock().unwrap_or_else(|e| e.into_inner());
    fds.retain(|x| x.0 != fd);
    fds.push((fd, f));
    true
}
unsafe extern "C" fn fd_unregister(h: *const clap_host, fd: i32) -> bool {
    unsafe { flags(h) }.fds.lock().unwrap_or_else(|e| e.into_inner()).retain(|x| x.0 != fd);
    true
}
unsafe extern "C" fn timer_register(h: *const clap_host, period: u32, id: *mut clap_id) -> bool {
    let fl = unsafe { flags(h) };
    let n = fl.next_timer.fetch_add(1, Ordering::Relaxed);
    let period = period.max(5);
    fl.timers.lock().unwrap_or_else(|e| e.into_inner()).push((n, period, Instant::now() + Duration::from_millis(period as u64)));
    unsafe { *id = n };
    true
}
unsafe extern "C" fn timer_unregister(h: *const clap_host, id: clap_id) -> bool {
    unsafe { flags(h) }.timers.lock().unwrap_or_else(|e| e.into_inner()).retain(|t| t.0 != id);
    true
}

static THREAD_CHECK: Ext<clap_host_thread_check> = Ext(clap_host_thread_check { is_main_thread: Some(is_main), is_audio_thread: Some(is_audio) });
static LOG: Ext<clap_host_log> = Ext(clap_host_log { log: Some(log) });
static PARAMS: Ext<clap_host_params> = Ext(clap_host_params { rescan: Some(rescan), clear: Some(clear), request_flush: Some(request_flush) });
static GUI: Ext<clap_host_gui> = Ext(clap_host_gui { resize_hints_changed: Some(gui_hints), request_resize: Some(gui_resize), request_show: Some(gui_show), request_hide: Some(gui_show), closed: Some(gui_closed) });
static FDS: Ext<clap_host_posix_fd_support> = Ext(clap_host_posix_fd_support { register_fd: Some(fd_register), modify_fd: Some(fd_register), unregister_fd: Some(fd_unregister) });
static TIMERS: Ext<clap_host_timer_support> = Ext(clap_host_timer_support { register_timer: Some(timer_register), unregister_timer: Some(timer_unregister) });
static LATENCY: Ext<clap_host_latency> = Ext(clap_host_latency { changed: Some(latency_changed) });
static STATE: Ext<clap_host_state> = Ext(clap_host_state { mark_dirty: Some(dirty) });
static PORTS: Ext<clap_host_audio_ports> = Ext(clap_host_audio_ports { is_rescan_flag_supported: Some(no_flag), rescan: Some(ports_rescan) });

unsafe extern "C" fn host_extension(_: *const clap_host, id: *const c_char) -> *const c_void {
    let id = unsafe { CStr::from_ptr(id) };
    let p: *const c_void = if id == CLAP_EXT_THREAD_CHECK {
        &THREAD_CHECK.0 as *const _ as _
    } else if id == CLAP_EXT_LOG {
        &LOG.0 as *const _ as _
    } else if id == CLAP_EXT_PARAMS {
        &PARAMS.0 as *const _ as _
    } else if id == CLAP_EXT_LATENCY {
        &LATENCY.0 as *const _ as _
    } else if id == CLAP_EXT_STATE {
        &STATE.0 as *const _ as _
    } else if id == CLAP_EXT_AUDIO_PORTS {
        &PORTS.0 as *const _ as _
    } else if id == CLAP_EXT_GUI {
        &GUI.0 as *const _ as _
    } else if id == CLAP_EXT_POSIX_FD_SUPPORT {
        &FDS.0 as *const _ as _
    } else if id == CLAP_EXT_TIMER_SUPPORT {
        &TIMERS.0 as *const _ as _
    } else {
        ptr::null()
    };
    p
}

/// What the plugin asked of the host, between calls.
#[derive(Default)]
struct Flags {
    latency: AtomicBool,
    dirty: AtomicBool,
    callback: AtomicBool,
    restart: AtomicBool,
    /// Its settings changed outside a block (its window): flush them out.
    flush: AtomicBool,
    /// Its editor's asks: a size, closed.
    resize: Mutex<Option<(u32, u32)>>,
    closed: AtomicBool,
    /// What its editor waits on: descriptors (and their flags), timers (id, period, due).
    fds: Mutex<Vec<(i32, u32)>>,
    timers: Mutex<Vec<(u32, u32, Instant)>>,
    next_timer: AtomicU32,
}

unsafe fn flags<'a>(h: *const clap_host) -> &'a Flags {
    unsafe { &*((*h).host_data as *const Flags) }
}

const NAME: &CStr = c"editbrain";
const VENDOR: &CStr = c"editbrain";
const URL: &CStr = c"https://editbrain.org";
const VERSION: &CStr = c"0.1";

fn new_host(flags: &Flags) -> Box<clap_host> {
    Box::new(clap_host {
        clap_version: CLAP_VERSION,
        host_data: flags as *const Flags as *mut c_void,
        name: NAME.as_ptr(),
        vendor: VENDOR.as_ptr(),
        url: URL.as_ptr(),
        version: VERSION.as_ptr(),
        get_extension: Some(host_extension),
        request_restart: Some(restart),
        request_process: Some(nothing),
        request_callback: Some(callback),
    })
}

// ---- The file. ----

struct Lib {
    entry: *const clap_plugin_entry,
    factory: *const clap_plugin_factory,
    _lib: libloading::Library,
}

impl Drop for Lib {
    fn drop(&mut self) {
        unsafe {
            if let Some(d) = (*self.entry).deinit {
                d();
            }
        }
    }
}

fn open(path: &str) -> Result<Lib> {
    let lib = unsafe { libloading::Library::new(path) }.map_err(|e| anyhow!(tx!("couldn't open it: {e}")))?;
    let entry: *const clap_plugin_entry = unsafe { *lib.get::<*const clap_plugin_entry>(b"clap_entry\0").map_err(|_| anyhow!(tx!("it isn't a CLAP plugin (no clap_entry)")))? };
    ensure!(!entry.is_null(), tx!("its clap_entry is empty"));
    let e = unsafe { &*entry };
    ensure!(clap_version_is_compatible(e.clap_version), tx!("it is for CLAP {major}.{minor}", major = e.clap_version.major, minor = e.clap_version.minor));
    let cpath = CString::new(path)?;
    let init = e.init.ok_or_else(|| anyhow!(tx!("its entry has no init")))?;
    ensure!(unsafe { init(cpath.as_ptr()) }, tx!("it wouldn't start (its entry's init failed)"));
    let factory = unsafe { e.get_factory.map_or(ptr::null(), |g| g(CLAP_PLUGIN_FACTORY_ID.as_ptr())) } as *const clap_plugin_factory;
    if factory.is_null() {
        unsafe {
            if let Some(d) = e.deinit {
                d();
            }
        }
        bail!(tx!("it has no plugin factory"));
    }
    Ok(Lib { entry, factory, _lib: lib })
}

// ---- A plugin. ----

pub struct Instance {
    plugin: *const clap_plugin,
    params: *const clap_plugin_params,
    /// The settings listed (not hidden, not read-only), in order: their ids.
    ids: Vec<clap_id>,
    ports_in: Vec<(u32, bool)>,
    ports_out: Vec<(u32, bool)>,
    active: bool,
    processing: bool,
    steady: i64,
    gui: *const clap_plugin_gui,
    gui_made: bool,
    events: Vec<crate::HostEvent>,
    _host: Box<clap_host>,
    flags: Box<Flags>,
    // Dropped last: the plugin's code.
    _lib: Lib,
}

unsafe fn ext<T>(p: *const clap_plugin, id: &CStr) -> *const T {
    unsafe { (*p).get_extension.map_or(ptr::null(), |g| g(p, id.as_ptr())) as *const T }
}

/// The settings a plugin lists (not hidden, not read-only), in its order.
unsafe fn param_infos(p: *const clap_plugin, params: *const clap_plugin_params) -> Vec<clap_param_info> {
    let mut out = Vec::new();
    if params.is_null() {
        return out;
    }
    let pr = unsafe { &*params };
    let (Some(count), Some(get)) = (pr.count, pr.get_info) else { return out };
    for i in 0..unsafe { count(p) } {
        let mut info: clap_param_info = unsafe { std::mem::zeroed() };
        if unsafe { get(p, i, &mut info) } && info.flags & (CLAP_PARAM_IS_HIDDEN | CLAP_PARAM_IS_READONLY) == 0 {
            out.push(info);
        }
    }
    out
}

/// A plugin's audio ports: (channels, main) each, inputs or outputs.
unsafe fn ports(p: *const clap_plugin, input: bool) -> Vec<(u32, bool)> {
    let ap: *const clap_plugin_audio_ports = unsafe { ext(p, CLAP_EXT_AUDIO_PORTS) };
    if ap.is_null() {
        return Vec::new();
    }
    let ap = unsafe { &*ap };
    let (Some(count), Some(get)) = (ap.count, ap.get) else { return Vec::new() };
    (0..unsafe { count(p, input) })
        .filter_map(|i| {
            let mut info: clap_audio_port_info = unsafe { std::mem::zeroed() };
            unsafe { get(p, i, input, &mut info) }.then_some((info.channel_count, info.flags & CLAP_AUDIO_PORT_IS_MAIN != 0))
        })
        .collect()
}

fn main_channels(ports: &[(u32, bool)]) -> usize {
    ports.iter().find(|p| p.1).or(ports.first()).map_or(0, |p| p.0 as usize)
}

fn main_index(ports: &[(u32, bool)]) -> usize {
    ports.iter().position(|p| p.1).unwrap_or(0)
}

impl Instance {
    fn create(lib: Lib, id: &str) -> Result<Instance> {
        let flags = Box::new(Flags::default());
        let host = new_host(&flags);
        let cid = CString::new(id)?;
        let f = unsafe { &*lib.factory };
        let create = f.create_plugin.ok_or_else(|| anyhow!(tx!("its factory can't make plugins")))?;
        let plugin = unsafe { create(lib.factory, &*host, cid.as_ptr()) };
        ensure!(!plugin.is_null(), tx!("it has no plugin {id:?}"));
        let init = unsafe { (*plugin).init };
        if !init.is_some_and(|i| unsafe { i(plugin) }) {
            unsafe {
                if let Some(d) = (*plugin).destroy {
                    d(plugin);
                }
            }
            bail!(tx!("{id} wouldn't start (its init failed)"));
        }
        let params: *const clap_plugin_params = unsafe { ext(plugin, CLAP_EXT_PARAMS) };
        let ids = unsafe { param_infos(plugin, params) }.iter().map(|i| i.id).collect();
        let (ports_in, ports_out) = unsafe { (ports(plugin, true), ports(plugin, false)) };
        let gui = unsafe { ext(plugin, CLAP_EXT_GUI) };
        Ok(Instance { plugin, params, ids, ports_in, ports_out, active: false, processing: false, steady: 0, gui, gui_made: false, events: Vec::new(), _host: host, flags, _lib: lib })
    }

    fn activate(&mut self, sample_rate: f64, max_frames: usize) -> Result<()> {
        let act = unsafe { (*self.plugin).activate }.ok_or_else(|| anyhow!(tx!("it can't be activated")))?;
        ensure!(unsafe { act(self.plugin, sample_rate, 1, max_frames as u32) }, tx!("it wouldn't activate at {sample_rate} Hz"));
        self.active = true;
        let start = unsafe { (*self.plugin).start_processing };
        ensure!(as_audio(|| start.is_none_or(|s| unsafe { s(self.plugin) })), tx!("it wouldn't start processing"));
        self.processing = true;
        Ok(())
    }

    /// The plugin `id` in the CLAP file `path`, activated.
    pub fn load(path: &str, id: &str, sample_rate: f64, max_frames: usize) -> Result<Instance> {
        let mut i = Instance::create(open(path)?, id)?;
        i.activate(sample_rate, max_frames)?;
        Ok(i)
    }

    fn idle(&mut self) {
        if self.flags.callback.swap(false, Ordering::Relaxed)
            && let Some(f) = unsafe { (*self.plugin).on_main_thread }
        {
            unsafe { f(self.plugin) };
        }
    }

    fn value(&self, id: clap_id) -> Option<f64> {
        if self.params.is_null() {
            return None;
        }
        let get = unsafe { (*self.params).get_value }?;
        let mut v = 0.0f64;
        unsafe { get(self.plugin, id, &mut v) }.then_some(v)
    }
}

impl Drop for Instance {
    fn drop(&mut self) {
        crate::Hosted::gui_close(self);
        unsafe {
            if self.processing
                && let Some(s) = (*self.plugin).stop_processing
            {
                as_audio(|| s(self.plugin));
            }
            if self.active
                && let Some(d) = (*self.plugin).deactivate
            {
                d(self.plugin);
            }
            if let Some(d) = (*self.plugin).destroy {
                d(self.plugin);
            }
        }
    }
}

// Input events: the setting changes of a block.
struct Events(Vec<clap_event_param_value>);

unsafe extern "C" fn ev_size(list: *const clap_input_events) -> u32 {
    unsafe { (*((*list).ctx as *const Events)).0.len() as u32 }
}
unsafe extern "C" fn ev_get(list: *const clap_input_events, i: u32) -> *const clap_event_header {
    let e = unsafe { &*((*list).ctx as *const Events) };
    e.0.get(i as usize).map_or(ptr::null(), |x| &x.header as *const _)
}
/// Settings changes a plugin gives out (from its window): read into host events.
struct Out<'a> {
    ids: &'a [clap_id],
    events: Vec<crate::HostEvent>,
}

unsafe extern "C" fn ev_push(list: *const clap_output_events, h: *const clap_event_header) -> bool {
    let out = unsafe { &mut *((*list).ctx as *mut Out) };
    let h = unsafe { &*h };
    if h.space_id != CLAP_CORE_EVENT_SPACE_ID {
        return true;
    }
    let index = |id: clap_id| out.ids.iter().position(|x| *x == id);
    match h.type_ {
        CLAP_EVENT_PARAM_VALUE => {
            let e = unsafe { &*(h as *const _ as *const clap_event_param_value) };
            if let Some(i) = index(e.param_id) {
                out.events.push(crate::HostEvent::Edit(i, e.value as f32));
            }
        }
        CLAP_EVENT_PARAM_GESTURE_BEGIN | CLAP_EVENT_PARAM_GESTURE_END => {
            let e = unsafe { &*(h as *const _ as *const clap_event_param_gesture) };
            if let Some(i) = index(e.param_id) {
                out.events.push(if h.type_ == CLAP_EVENT_PARAM_GESTURE_BEGIN { crate::HostEvent::Begin(i) } else { crate::HostEvent::End(i) });
            }
        }
        _ => {}
    }
    true
}

unsafe extern "C" fn ev_none_size(_: *const clap_input_events) -> u32 {
    0
}
unsafe extern "C" fn ev_none_get(_: *const clap_input_events, _: u32) -> *const clap_event_header {
    ptr::null()
}

impl crate::Hosted for Instance {
    fn values(&mut self) -> Vec<f32> {
        self.ids.iter().map(|id| self.value(*id).unwrap_or(0.0) as f32).collect()
    }

    fn latency(&mut self) -> usize {
        let l: *const clap_plugin_latency = unsafe { ext(self.plugin, CLAP_EXT_LATENCY) };
        if l.is_null() {
            return 0;
        }
        unsafe { (*l).get.map_or(0, |g| g(self.plugin) as usize) }
    }

    fn channels(&self) -> (usize, usize) {
        (main_channels(&self.ports_in), main_channels(&self.ports_out))
    }

    fn process(&mut self, audio: &mut [Vec<f32>], frames: usize, changes: &[(u32, f32)]) {
        let events = Events(
            changes
                .iter()
                .filter_map(|(i, v)| {
                    Some(clap_event_param_value {
                        header: clap_event_header { size: std::mem::size_of::<clap_event_param_value>() as u32, time: 0, space_id: CLAP_CORE_EVENT_SPACE_ID, type_: CLAP_EVENT_PARAM_VALUE, flags: 0 },
                        param_id: *self.ids.get(*i as usize)?,
                        cookie: ptr::null_mut(),
                        note_id: -1,
                        port_index: -1,
                        channel: -1,
                        key: -1,
                        value: *v as f64,
                    })
                })
                .collect(),
        );
        let in_events = clap_input_events { ctx: &events as *const Events as *mut c_void, size: Some(ev_size), get: Some(ev_get) };
        let mut out = Out { ids: &self.ids, events: Vec::new() };
        let out_events = clap_output_events { ctx: &mut out as *mut Out as *mut c_void, try_push: Some(ev_push) };
        // Every port gets buffers: the main ones the block, the rest silence.
        let (mi, mo) = (main_index(&self.ports_in), main_index(&self.ports_out));
        let mut in_store: Vec<Vec<Vec<f32>>> = self.ports_in.iter().enumerate().map(|(k, p)| if k == mi { Vec::new() } else { vec![vec![0.0; frames]; p.0 as usize] }).collect();
        let mut out_store: Vec<Vec<Vec<f32>>> = self.ports_out.iter().map(|p| vec![vec![0.0; frames]; p.0 as usize]).collect();
        let mut in_ptrs: Vec<Vec<*mut f32>> = in_store.iter_mut().enumerate().map(|(k, chans)| if k == mi { audio.iter_mut().map(|c| c.as_mut_ptr()).collect() } else { chans.iter_mut().map(|c| c.as_mut_ptr()).collect() }).collect();
        let mut out_ptrs: Vec<Vec<*mut f32>> = out_store.iter_mut().map(|chans| chans.iter_mut().map(|c| c.as_mut_ptr()).collect()).collect();
        let inputs: Vec<clap_audio_buffer> = in_ptrs.iter_mut().map(|p| clap_audio_buffer { data32: p.as_mut_ptr(), data64: ptr::null_mut(), channel_count: p.len() as u32, latency: 0, constant_mask: 0 }).collect();
        let mut outputs: Vec<clap_audio_buffer> = out_ptrs.iter_mut().map(|p| clap_audio_buffer { data32: p.as_mut_ptr(), data64: ptr::null_mut(), channel_count: p.len() as u32, latency: 0, constant_mask: 0 }).collect();
        let pr = clap_process {
            steady_time: self.steady,
            frames_count: frames as u32,
            transport: ptr::null(),
            audio_inputs: inputs.as_ptr(),
            audio_outputs: outputs.as_mut_ptr(),
            audio_inputs_count: inputs.len() as u32,
            audio_outputs_count: outputs.len() as u32,
            in_events: &in_events,
            out_events: &out_events,
        };
        if let Some(p) = unsafe { (*self.plugin).process } {
            as_audio(|| unsafe { p(self.plugin, &pr) });
        }
        self.steady += frames as i64;
        let got = std::mem::take(&mut out.events);
        self.events.extend(got);
        if let Some(main) = out_store.get(mo) {
            for (a, o) in audio.iter_mut().zip(main) {
                a[..frames].copy_from_slice(&o[..frames]);
            }
        }
        self.idle();
    }

    fn gui_open(&mut self, parent: u32) -> Result<(u32, u32, bool)> {
        ensure!(!self.gui.is_null(), tx!("it has no window of its own"));
        let g = unsafe { &*self.gui };
        let api = WINDOW_API.as_ptr();
        ensure!(g.is_api_supported.is_some_and(|f| unsafe { f(self.plugin, api, false) }), tx!("its window doesn't go in {kind}", kind = WINDOW_KIND));
        ensure!(g.create.is_some_and(|f| unsafe { f(self.plugin, api, false) }), tx!("it wouldn't make its window"));
        self.gui_made = true;
        let (mut w, mut h) = (0u32, 0u32);
        if let Some(f) = g.get_size {
            unsafe { f(self.plugin, &mut w, &mut h) };
        }
        let resizable = g.can_resize.is_some_and(|f| unsafe { f(self.plugin) });
        let win = clap_window { api, specific: window_handle(parent) };
        ensure!(g.set_parent.is_some_and(|f| unsafe { f(self.plugin, &win) }), tx!("it wouldn't go in its window"));
        if let Some(f) = g.show {
            unsafe { f(self.plugin) };
        }
        self.idle();
        Ok((w.max(64), h.max(48), resizable))
    }

    fn gui_close(&mut self) {
        if !self.gui_made || self.gui.is_null() {
            return;
        }
        let g = unsafe { &*self.gui };
        unsafe {
            if let Some(f) = g.hide {
                f(self.plugin);
            }
            if let Some(f) = g.destroy {
                f(self.plugin);
            }
        }
        self.gui_made = false;
        self.flags.fds.lock().unwrap_or_else(|e| e.into_inner()).clear();
        self.flags.timers.lock().unwrap_or_else(|e| e.into_inner()).clear();
    }

    fn gui_resize(&mut self, w: u32, h: u32) -> Option<(u32, u32)> {
        if !self.gui_made {
            return None;
        }
        let g = unsafe { &*self.gui };
        let (mut w2, mut h2) = (w, h);
        if let Some(f) = g.adjust_size {
            unsafe { f(self.plugin, &mut w2, &mut h2) };
        }
        if let Some(f) = g.set_size {
            unsafe { f(self.plugin, w2, h2) };
        }
        Some((w2, h2))
    }

    fn gui_waits(&self) -> (Vec<RawFd>, Option<Instant>) {
        let fds = self.flags.fds.lock().unwrap_or_else(|e| e.into_inner()).iter().map(|x| x.0).collect();
        let next = self.flags.timers.lock().unwrap_or_else(|e| e.into_inner()).iter().map(|t| t.2).min();
        (fds, next)
    }

    fn gui_idle(&mut self, ready: &[RawFd]) {
        if !ready.is_empty() {
            let pf: *const clap_plugin_posix_fd_support = unsafe { ext(self.plugin, CLAP_EXT_POSIX_FD_SUPPORT) };
            if !pf.is_null()
                && let Some(f) = unsafe { (*pf).on_fd }
            {
                for fd in ready {
                    unsafe { f(self.plugin, *fd, CLAP_POSIX_FD_READ) };
                }
            }
        }
        let now = Instant::now();
        let due: Vec<u32> = {
            let mut t = self.flags.timers.lock().unwrap_or_else(|e| e.into_inner());
            let mut due = Vec::new();
            for x in t.iter_mut() {
                if x.2 <= now {
                    due.push(x.0);
                    x.2 = now + Duration::from_millis(x.1 as u64);
                }
            }
            due
        };
        if !due.is_empty() {
            let ts: *const clap_plugin_timer_support = unsafe { ext(self.plugin, CLAP_EXT_TIMER_SUPPORT) };
            if !ts.is_null()
                && let Some(f) = unsafe { (*ts).on_timer }
            {
                for id in due {
                    unsafe { f(self.plugin, id) };
                }
            }
        }
        self.idle();
    }

    fn take_events(&mut self) -> Vec<crate::HostEvent> {
        // Settings changed in its window outside a block: flushed out of it.
        if self.flags.flush.swap(false, Ordering::Relaxed)
            && !self.params.is_null()
            && let Some(f) = unsafe { (*self.params).flush }
        {
            let none = clap_input_events { ctx: ptr::null_mut(), size: Some(ev_none_size), get: Some(ev_none_get) };
            let mut out = Out { ids: &self.ids, events: Vec::new() };
            let oe = clap_output_events { ctx: &mut out as *mut Out as *mut c_void, try_push: Some(ev_push) };
            as_audio(|| unsafe { f(self.plugin, &none, &oe) });
            let got = std::mem::take(&mut out.events);
            self.events.extend(got);
        }
        if let Some((w, h)) = self.flags.resize.lock().unwrap_or_else(|e| e.into_inner()).take() {
            self.events.push(crate::HostEvent::Resize(w, h));
        }
        if self.flags.closed.swap(false, Ordering::Relaxed) {
            self.events.push(crate::HostEvent::Closed);
        }
        if self.gui_made && self.flags.dirty.swap(false, Ordering::Relaxed) {
            self.events.push(crate::HostEvent::Dirty);
        }
        std::mem::take(&mut self.events)
    }

    fn reset(&mut self) {
        if let Some(r) = unsafe { (*self.plugin).reset } {
            as_audio(|| unsafe { r(self.plugin) });
        }
        self.steady = 0;
        self.idle();
    }

    fn state(&mut self) -> Result<Vec<u8>> {
        let st: *const clap_plugin_state = unsafe { ext(self.plugin, CLAP_EXT_STATE) };
        if st.is_null() {
            return Ok(Vec::new());
        }
        unsafe extern "C" fn write(s: *const clap_ostream, buf: *const c_void, n: u64) -> i64 {
            let v = unsafe { &mut *((*s).ctx as *mut Vec<u8>) };
            v.extend_from_slice(unsafe { std::slice::from_raw_parts(buf as *const u8, n as usize) });
            n as i64
        }
        let mut out: Vec<u8> = Vec::new();
        let os = clap_ostream { ctx: &mut out as *mut Vec<u8> as *mut c_void, write: Some(write) };
        let save = unsafe { (*st).save }.ok_or_else(|| anyhow!(tx!("it can't save its state")))?;
        ensure!(unsafe { save(self.plugin, &os) }, tx!("it wouldn't save its state"));
        self.flags.dirty.store(false, Ordering::Relaxed);
        Ok(out)
    }

    fn set_state(&mut self, state: &[u8]) -> Result<()> {
        if state.is_empty() {
            return Ok(());
        }
        let st: *const clap_plugin_state = unsafe { ext(self.plugin, CLAP_EXT_STATE) };
        ensure!(!st.is_null(), tx!("it keeps no state"));
        struct Src<'a>(&'a [u8], usize);
        unsafe extern "C" fn read(s: *const clap_istream, buf: *mut c_void, n: u64) -> i64 {
            let src = unsafe { &mut *((*s).ctx as *mut Src) };
            let k = (n as usize).min(src.0.len() - src.1);
            unsafe { ptr::copy_nonoverlapping(src.0[src.1..].as_ptr(), buf as *mut u8, k) };
            src.1 += k;
            k as i64
        }
        let mut src = Src(state, 0);
        let is = clap_istream { ctx: &mut src as *mut Src as *mut c_void, read: Some(read) };
        let load = unsafe { (*st).load }.ok_or_else(|| anyhow!(tx!("it can't load a state")))?;
        ensure!(unsafe { load(self.plugin, &is) }, tx!("it refused the state kept with it"));
        Ok(())
    }
}

/// The plugins in the CLAP file `path`, as the catalog keeps them.
pub fn probe(path: &str) -> Result<Vec<Json>> {
    let first = open(path)?;
    let f = unsafe { &*first.factory };
    let (Some(count), Some(desc)) = (f.get_plugin_count, f.get_plugin_descriptor) else { bail!(tx!("its factory lists nothing")) };
    let mut ids = Vec::new();
    for i in 0..unsafe { count(first.factory) } {
        let d = unsafe { desc(first.factory, i) };
        if d.is_null() {
            continue;
        }
        let d = unsafe { &*d };
        let mut features = Vec::new();
        if !d.features.is_null() {
            let mut k = 0;
            loop {
                let p = unsafe { *d.features.add(k) };
                if p.is_null() {
                    break;
                }
                features.push(text(p));
                k += 1;
            }
        }
        ids.push((text(d.id), text(d.name), text(d.vendor), text(d.version), features));
    }
    drop(first);
    let mut out = Vec::new();
    for (id, name, vendor, version, features) in ids {
        // Instruments and analyzers aren't inserts.
        if features.iter().any(|f| f == "instrument" || f == "note-effect") && !features.iter().any(|f| f == "audio-effect") {
            continue;
        }
        let mut inst = Instance::create(open(path)?, &id)?;
        let infos = unsafe { param_infos(inst.plugin, inst.params) };
        let params: Vec<Json> = infos.iter().map(|p| describe(&inst, p)).collect();
        let gui = {
            let g: *const clap_plugin_gui = unsafe { ext(inst.plugin, CLAP_EXT_GUI) };
            !g.is_null() && unsafe { (*g).is_api_supported.is_some_and(|s| s(inst.plugin, WINDOW_API.as_ptr(), true) || s(inst.plugin, WINDOW_API.as_ptr(), false)) }
        };
        let (ins, outs) = crate::Hosted::channels(&inst);
        let latency = if inst.activate(48000.0, 4096).is_ok() { crate::Hosted::latency(&mut inst) } else { 0 };
        out.push(json!({
            "format": "clap", "path": path, "id": id, "name": name, "vendor": vendor, "version": version,
            "category": crate::category(&features), "inputs": ins, "outputs": outs,
            "params": params, "latency": latency, "gui": gui,
        }));
    }
    Ok(out)
}

/// A setting as the catalog keeps it: its unit from the text the plugin shows its
/// default with, its values' names for a short stepped list.
fn describe(inst: &Instance, p: &clap_param_info) -> Json {
    let to_text = |v: f64| -> Option<String> {
        let f = unsafe { (*inst.params).value_to_text }?;
        let mut buf = [0 as c_char; 128];
        unsafe { f(inst.plugin, p.id, v, buf.as_mut_ptr(), buf.len() as u32) }.then(|| text_arr(&buf))
    };
    let stepped = p.flags & CLAP_PARAM_IS_STEPPED != 0;
    let unit = to_text(p.default_value)
        .map(|t| {
            let t = t.trim();
            let tail = t.trim_start_matches(|c: char| c.is_ascii_digit() || "+-.,e ".contains(c));
            if tail.len() < t.len() && tail.len() <= 4 { tail.trim().to_string() } else { String::new() }
        })
        .unwrap_or_default();
    let n = p.max_value - p.min_value;
    let choices: Vec<String> = if stepped && p.min_value == 0.0 && n >= 1.0 && n <= 24.0 && (p.flags & CLAP_PARAM_IS_ENUM != 0 || to_text(p.min_value).is_some_and(|t| t.trim().parse::<f64>().is_err())) {
        (0..=n as i64).map(|k| to_text(p.min_value + k as f64).unwrap_or_else(|| format!("{}", p.min_value + k as f64))).collect()
    } else {
        Vec::new()
    };
    json!({
        "id": format!("p{}", p.id), "name": text_arr(&p.name), "min": p.min_value, "max": p.max_value,
        "default": p.default_value, "stepped": stepped, "unit": unit, "choices": choices,
    })
}
