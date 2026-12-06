//! Plugins for python/plugins_check.py and the plugin host's tests, never shipped: one
//! CLAP file (copy target/release/libeditbrain_test_plugins.so to a folder as
//! editbrain-test.clap) with three stereo plugins.
//!
//! - "editbrain.test.gain": Gain (dB, -60 to +24, default 0); its state is its gain as
//!   eight bytes, so a state round trip shows.
//! - "editbrain.test.delay": the sound 100 samples late, and a latency of 100 said.
//! - "editbrain.test.crash": passes the sound through until Crash is set to 1, then
//!   aborts in its next block (the process dies, as a crashing plugin's would).
//!
//! Test Gain has a window of its own, of a sort: an X11 child (a Windows one on Windows) it
//! is given and draws nothing in, and a timer (the host's timer support) that, 300 ms after it opens, turns
//! its gain to -3 dB as a person dragging it would: a gesture begun, the value, the
//! gesture ended, flushed out through the host (its params' request_flush).

#![allow(clippy::missing_safety_doc)]

use std::ffi::{CStr, c_char, c_void};
use std::ptr;

use clap_sys::entry::clap_plugin_entry;
use clap_sys::events::{CLAP_EVENT_PARAM_VALUE, clap_event_param_value};
use clap_sys::ext::audio_ports::{CLAP_AUDIO_PORT_IS_MAIN, CLAP_EXT_AUDIO_PORTS, CLAP_PORT_STEREO, clap_audio_port_info, clap_plugin_audio_ports};
use clap_sys::ext::latency::{CLAP_EXT_LATENCY, clap_plugin_latency};
use clap_sys::ext::params::{CLAP_EXT_PARAMS, CLAP_PARAM_IS_AUTOMATABLE, CLAP_PARAM_IS_STEPPED, clap_param_info, clap_plugin_params};
use clap_sys::ext::state::{CLAP_EXT_STATE, clap_plugin_state};
use clap_sys::factory::plugin_factory::{CLAP_PLUGIN_FACTORY_ID, clap_plugin_factory};
use clap_sys::events::{CLAP_CORE_EVENT_SPACE_ID, CLAP_EVENT_PARAM_GESTURE_BEGIN, CLAP_EVENT_PARAM_GESTURE_END, clap_event_header, clap_event_param_gesture, clap_output_events};
use clap_sys::ext::gui::{CLAP_EXT_GUI, CLAP_WINDOW_API_X11, clap_plugin_gui, clap_window};
use clap_sys::ext::params::clap_host_params;
use clap_sys::ext::timer_support::{CLAP_EXT_TIMER_SUPPORT, clap_host_timer_support, clap_plugin_timer_support};
use clap_sys::host::clap_host;
use clap_sys::id::{CLAP_INVALID_ID, clap_id};
use clap_sys::plugin::{clap_plugin, clap_plugin_descriptor};
use clap_sys::process::{CLAP_PROCESS_CONTINUE, clap_process, clap_process_status};
use clap_sys::stream::{clap_istream, clap_ostream};
use clap_sys::version::CLAP_VERSION;

#[repr(transparent)]
pub struct Sync_<T>(pub T);
unsafe impl<T> Sync for Sync_<T> {}

const FEATURES_GAIN: Sync_<[*const c_char; 3]> = Sync_([c"audio-effect".as_ptr(), c"utility".as_ptr(), ptr::null()]);
const FEATURES_DELAY: Sync_<[*const c_char; 3]> = Sync_([c"audio-effect".as_ptr(), c"delay".as_ptr(), ptr::null()]);
static FG: Sync_<[*const c_char; 3]> = FEATURES_GAIN;
static FD: Sync_<[*const c_char; 3]> = FEATURES_DELAY;

const fn desc(id: &'static CStr, name: &'static CStr, features: *const *const c_char) -> clap_plugin_descriptor {
    clap_plugin_descriptor {
        clap_version: CLAP_VERSION,
        id: id.as_ptr(),
        name: name.as_ptr(),
        vendor: c"editbrain tests".as_ptr(),
        url: c"".as_ptr(),
        manual_url: c"".as_ptr(),
        support_url: c"".as_ptr(),
        version: c"1.0".as_ptr(),
        description: c"".as_ptr(),
        features,
    }
}

static DESCS: Sync_<[clap_plugin_descriptor; 3]> = Sync_([
    desc(c"editbrain.test.gain", c"Test Gain", FG.0.as_ptr()),
    desc(c"editbrain.test.delay", c"Test Delay", FD.0.as_ptr()),
    desc(c"editbrain.test.crash", c"Test Crash", FG.0.as_ptr()),
]);

const DELAY: usize = 100;

#[derive(Clone, Copy, PartialEq)]
enum Kind {
    Gain,
    Delay,
    Crash,
}

struct Plug {
    clap: clap_plugin,
    host: *const clap_host,
    /// Its window open: the timer it asked for; and an edit waiting to be flushed out.
    timer: Option<clap_id>,
    edit: Option<f64>,
    kind: Kind,
    /// Gain dB, or Crash 0/1.
    value: f64,
    ring: [Vec<f32>; 2],
    at: usize,
}

unsafe fn me<'a>(p: *const clap_plugin) -> &'a mut Plug {
    unsafe { &mut *((*p).plugin_data as *mut Plug) }
}

unsafe extern "C" fn p_init(_: *const clap_plugin) -> bool {
    true
}
unsafe extern "C" fn p_destroy(p: *const clap_plugin) {
    drop(unsafe { Box::from_raw((*p).plugin_data as *mut Plug) });
}
unsafe extern "C" fn p_activate(p: *const clap_plugin, _: f64, _: u32, _: u32) -> bool {
    let m = unsafe { me(p) };
    m.ring = [vec![0.0; DELAY], vec![0.0; DELAY]];
    m.at = 0;
    true
}
unsafe extern "C" fn p_deactivate(_: *const clap_plugin) {}
unsafe extern "C" fn p_start(_: *const clap_plugin) -> bool {
    true
}
unsafe extern "C" fn p_stop(_: *const clap_plugin) {}
unsafe extern "C" fn p_reset(p: *const clap_plugin) {
    let m = unsafe { me(p) };
    for r in m.ring.iter_mut() {
        r.iter_mut().for_each(|s| *s = 0.0);
    }
    m.at = 0;
}

unsafe extern "C" fn p_process(p: *const clap_plugin, pr: *const clap_process) -> clap_process_status {
    let m = unsafe { me(p) };
    let pr = unsafe { &*pr };
    let ev = unsafe { &*pr.in_events };
    if let (Some(size), Some(get)) = (ev.size, ev.get) {
        for i in 0..unsafe { size(pr.in_events) } {
            let h = unsafe { get(pr.in_events, i) };
            if !h.is_null() && unsafe { (*h).type_ } == CLAP_EVENT_PARAM_VALUE {
                let e = unsafe { &*(h as *const clap_event_param_value) };
                if e.param_id == 0 {
                    m.value = e.value;
                }
            }
        }
    }
    if m.kind == Kind::Crash && m.value >= 0.5 {
        std::process::abort();
    }
    let n = pr.frames_count as usize;
    let (inp, out) = unsafe { (&*pr.audio_inputs, &*pr.audio_outputs) };
    let g = if m.kind == Kind::Gain { 10f64.powf(m.value / 20.0) as f32 } else { 1.0 };
    for c in 0..2 {
        let (i, o) = unsafe { (std::slice::from_raw_parts(*inp.data32.add(c), n), std::slice::from_raw_parts_mut(*out.data32.add(c), n)) };
        for k in 0..n {
            o[k] = match m.kind {
                Kind::Delay => {
                    let r = &mut m.ring[c];
                    let at = (m.at + k) % DELAY;
                    let s = r[at];
                    r[at] = i[k];
                    s
                }
                _ => i[k] * g,
            };
        }
    }
    m.at = (m.at + n) % DELAY;
    CLAP_PROCESS_CONTINUE
}

// Settings.
unsafe extern "C" fn pa_count(p: *const clap_plugin) -> u32 {
    (unsafe { me(p) }.kind != Kind::Delay) as u32
}
unsafe extern "C" fn pa_info(p: *const clap_plugin, i: u32, info: *mut clap_param_info) -> bool {
    let m = unsafe { me(p) };
    if i != 0 || m.kind == Kind::Delay {
        return false;
    }
    let info = unsafe { &mut *info };
    *info = unsafe { std::mem::zeroed() };
    info.id = 0;
    let (name, lo, hi, flags): (&[u8], f64, f64, u32) =
        if m.kind == Kind::Gain { (b"Gain", -60.0, 24.0, CLAP_PARAM_IS_AUTOMATABLE) } else { (b"Crash", 0.0, 1.0, CLAP_PARAM_IS_AUTOMATABLE | CLAP_PARAM_IS_STEPPED) };
    for (k, b) in name.iter().enumerate() {
        info.name[k] = *b as c_char;
    }
    info.flags = flags;
    info.min_value = lo;
    info.max_value = hi;
    info.default_value = 0.0;
    info.cookie = ptr::null_mut();
    true
}
unsafe extern "C" fn pa_value(p: *const clap_plugin, id: clap_id, out: *mut f64) -> bool {
    if id != 0 {
        return false;
    }
    unsafe { *out = me(p).value };
    true
}
unsafe extern "C" fn pa_to_text(p: *const clap_plugin, id: clap_id, v: f64, buf: *mut c_char, n: u32) -> bool {
    if id != 0 || n < 16 {
        return false;
    }
    let s = if unsafe { me(p) }.kind == Kind::Gain { format!("{v:.1} dB\0") } else { format!("{}\0", if v >= 0.5 { "On" } else { "Off" }) };
    let b = s.as_bytes();
    let k = b.len().min(n as usize);
    unsafe { ptr::copy_nonoverlapping(b.as_ptr() as *const c_char, buf, k) };
    true
}
unsafe extern "C" fn pa_from_text(_: *const clap_plugin, _: clap_id, _: *const c_char, _: *mut f64) -> bool {
    false
}
unsafe extern "C" fn pa_flush(p: *const clap_plugin, ins: *const clap_sys::events::clap_input_events, outs: *const clap_output_events) {
    let m = unsafe { me(p) };
    // An edit made in its window, out as a person's drag: begin, the value, end.
    if let Some(v) = m.edit.take() {
        m.value = v;
        let push = unsafe { (*outs).try_push };
        let g = |t| clap_event_param_gesture {
            header: clap_event_header { size: std::mem::size_of::<clap_event_param_gesture>() as u32, time: 0, space_id: CLAP_CORE_EVENT_SPACE_ID, type_: t, flags: 0 },
            param_id: 0,
        };
        let val = clap_event_param_value {
            header: clap_event_header { size: std::mem::size_of::<clap_event_param_value>() as u32, time: 0, space_id: CLAP_CORE_EVENT_SPACE_ID, type_: CLAP_EVENT_PARAM_VALUE, flags: 0 },
            param_id: 0,
            cookie: ptr::null_mut(),
            note_id: -1,
            port_index: -1,
            channel: -1,
            key: -1,
            value: v,
        };
        if let Some(push) = push {
            unsafe {
                push(outs, &g(CLAP_EVENT_PARAM_GESTURE_BEGIN).header);
                push(outs, &val.header);
                push(outs, &g(CLAP_EVENT_PARAM_GESTURE_END).header);
            }
        }
    }
    let ev = unsafe { &*ins };
    if let (Some(size), Some(get)) = (ev.size, ev.get) {
        for i in 0..unsafe { size(ins) } {
            let h = unsafe { get(ins, i) };
            if !h.is_null() && unsafe { (*h).type_ } == CLAP_EVENT_PARAM_VALUE {
                m.value = unsafe { (*(h as *const clap_event_param_value)).value };
            }
        }
    }
}
static PARAMS: Sync_<clap_plugin_params> = Sync_(clap_plugin_params {
    count: Some(pa_count),
    get_info: Some(pa_info),
    get_value: Some(pa_value),
    value_to_text: Some(pa_to_text),
    text_to_value: Some(pa_from_text),
    flush: Some(pa_flush),
});

// Ports: one stereo in, one stereo out.
unsafe extern "C" fn ap_count(_: *const clap_plugin, _: bool) -> u32 {
    1
}
unsafe extern "C" fn ap_get(_: *const clap_plugin, i: u32, input: bool, info: *mut clap_audio_port_info) -> bool {
    if i != 0 {
        return false;
    }
    let info = unsafe { &mut *info };
    *info = unsafe { std::mem::zeroed() };
    info.id = if input { 0 } else { 1 };
    info.flags = CLAP_AUDIO_PORT_IS_MAIN;
    info.channel_count = 2;
    info.port_type = CLAP_PORT_STEREO.as_ptr();
    info.in_place_pair = CLAP_INVALID_ID;
    true
}
static PORTS: Sync_<clap_plugin_audio_ports> = Sync_(clap_plugin_audio_ports { count: Some(ap_count), get: Some(ap_get) });

unsafe extern "C" fn lat_get(p: *const clap_plugin) -> u32 {
    if unsafe { me(p) }.kind == Kind::Delay { DELAY as u32 } else { 0 }
}
static LATENCY: Sync_<clap_plugin_latency> = Sync_(clap_plugin_latency { get: Some(lat_get) });

unsafe extern "C" fn st_save(p: *const clap_plugin, s: *const clap_ostream) -> bool {
    let b = unsafe { me(p) }.value.to_le_bytes();
    let w = unsafe { (*s).write };
    w.is_some_and(|w| unsafe { w(s, b.as_ptr() as *const c_void, 8) } == 8)
}
unsafe extern "C" fn st_load(p: *const clap_plugin, s: *const clap_istream) -> bool {
    let mut b = [0u8; 8];
    let r = unsafe { (*s).read };
    if !r.is_some_and(|r| unsafe { r(s, b.as_mut_ptr() as *mut c_void, 8) } == 8) {
        return false;
    }
    unsafe { me(p) }.value = f64::from_le_bytes(b);
    true
}
static STATE: Sync_<clap_plugin_state> = Sync_(clap_plugin_state { save: Some(st_save), load: Some(st_load) });

// Its window (Test Gain's).
unsafe extern "C" fn g_supported(_: *const clap_plugin, api: *const c_char, floating: bool) -> bool {
    let api = unsafe { CStr::from_ptr(api) };
    !floating && (api == CLAP_WINDOW_API_X11 || cfg!(windows) && api == clap_sys::ext::gui::CLAP_WINDOW_API_WIN32)
}
unsafe extern "C" fn g_create(_: *const clap_plugin, api: *const c_char, floating: bool) -> bool {
    unsafe { g_supported(ptr::null(), api, floating) }
}
unsafe fn host_ext<T>(m: &Plug, id: &CStr) -> *const T {
    unsafe { (*m.host).get_extension.map_or(ptr::null(), |g| g(m.host, id.as_ptr())) as *const T }
}
unsafe extern "C" fn g_destroy(p: *const clap_plugin) {
    let m = unsafe { me(p) };
    if let Some(id) = m.timer.take() {
        let t: *const clap_host_timer_support = unsafe { host_ext(m, CLAP_EXT_TIMER_SUPPORT) };
        if !t.is_null()
            && let Some(f) = unsafe { (*t).unregister_timer }
        {
            unsafe { f(m.host, id) };
        }
    }
}
unsafe extern "C" fn g_scale(_: *const clap_plugin, _: f64) -> bool {
    false
}
unsafe extern "C" fn g_size(_: *const clap_plugin, w: *mut u32, h: *mut u32) -> bool {
    unsafe {
        *w = 320;
        *h = 120;
    }
    true
}
unsafe extern "C" fn g_no(_: *const clap_plugin) -> bool {
    false
}
unsafe extern "C" fn g_hints(_: *const clap_plugin, _: *mut clap_sys::ext::gui::clap_gui_resize_hints) -> bool {
    false
}
unsafe extern "C" fn g_adjust(_: *const clap_plugin, _: *mut u32, _: *mut u32) -> bool {
    false
}
unsafe extern "C" fn g_set_size(_: *const clap_plugin, _: u32, _: u32) -> bool {
    false
}
unsafe extern "C" fn g_parent(p: *const clap_plugin, _: *const clap_window) -> bool {
    let m = unsafe { me(p) };
    let t: *const clap_host_timer_support = unsafe { host_ext(m, CLAP_EXT_TIMER_SUPPORT) };
    if t.is_null() {
        return false;
    }
    let mut id = 0;
    if !unsafe { (*t).register_timer }.is_some_and(|f| unsafe { f(m.host, 300, &mut id) }) {
        return false;
    }
    m.timer = Some(id);
    true
}
unsafe extern "C" fn g_transient(_: *const clap_plugin, _: *const clap_window) -> bool {
    false
}
unsafe extern "C" fn g_title(_: *const clap_plugin, _: *const c_char) {}
unsafe extern "C" fn g_show(_: *const clap_plugin) -> bool {
    true
}
static GUI: Sync_<clap_plugin_gui> = Sync_(clap_plugin_gui {
    is_api_supported: Some(g_supported),
    get_preferred_api: None,
    create: Some(g_create),
    destroy: Some(g_destroy),
    set_scale: Some(g_scale),
    get_size: Some(g_size),
    can_resize: Some(g_no),
    get_resize_hints: Some(g_hints),
    adjust_size: Some(g_adjust),
    set_size: Some(g_set_size),
    set_parent: Some(g_parent),
    set_transient: Some(g_transient),
    suggest_title: Some(g_title),
    show: Some(g_show),
    hide: Some(g_show),
});

unsafe extern "C" fn on_timer(p: *const clap_plugin, id: clap_id) {
    let m = unsafe { me(p) };
    if m.timer != Some(id) {
        return;
    }
    // Once: the gain turned to -3 dB, as a person would.
    let t: *const clap_host_timer_support = unsafe { host_ext(m, CLAP_EXT_TIMER_SUPPORT) };
    if let Some(f) = unsafe { (*t).unregister_timer } {
        unsafe { f(m.host, id) };
    }
    m.timer = None;
    m.edit = Some(-3.0);
    let hp: *const clap_host_params = unsafe { host_ext(m, CLAP_EXT_PARAMS) };
    if !hp.is_null()
        && let Some(f) = unsafe { (*hp).request_flush }
    {
        unsafe { f(m.host) };
    }
}
static TIMER: Sync_<clap_plugin_timer_support> = Sync_(clap_plugin_timer_support { on_timer: Some(on_timer) });

unsafe extern "C" fn p_ext(p: *const clap_plugin, id: *const c_char) -> *const c_void {
    let id = unsafe { CStr::from_ptr(id) };
    let kind = unsafe { me(p) }.kind;
    if kind == Kind::Gain && id == CLAP_EXT_GUI {
        return &GUI.0 as *const _ as _;
    }
    if kind == Kind::Gain && id == CLAP_EXT_TIMER_SUPPORT {
        return &TIMER.0 as *const _ as _;
    }
    if id == CLAP_EXT_PARAMS {
        &PARAMS.0 as *const _ as _
    } else if id == CLAP_EXT_AUDIO_PORTS {
        &PORTS.0 as *const _ as _
    } else if id == CLAP_EXT_LATENCY && kind == Kind::Delay {
        &LATENCY.0 as *const _ as _
    } else if id == CLAP_EXT_STATE {
        &STATE.0 as *const _ as _
    } else {
        ptr::null()
    }
}
unsafe extern "C" fn p_main(_: *const clap_plugin) {}

// The factory.
unsafe extern "C" fn f_count(_: *const clap_plugin_factory) -> u32 {
    3
}
unsafe extern "C" fn f_desc(_: *const clap_plugin_factory, i: u32) -> *const clap_plugin_descriptor {
    DESCS.0.get(i as usize).map_or(ptr::null(), |d| d as *const _)
}
unsafe extern "C" fn f_create(_: *const clap_plugin_factory, host: *const clap_host, id: *const c_char) -> *const clap_plugin {
    let id = unsafe { CStr::from_ptr(id) };
    let Some(k) = DESCS.0.iter().position(|d| unsafe { CStr::from_ptr(d.id) } == id) else { return ptr::null() };
    let kind = [Kind::Gain, Kind::Delay, Kind::Crash][k];
    let b = Box::into_raw(Box::new(Plug {
        clap: clap_plugin {
            desc: &DESCS.0[k],
            plugin_data: ptr::null_mut(),
            init: Some(p_init),
            destroy: Some(p_destroy),
            activate: Some(p_activate),
            deactivate: Some(p_deactivate),
            start_processing: Some(p_start),
            stop_processing: Some(p_stop),
            reset: Some(p_reset),
            process: Some(p_process),
            get_extension: Some(p_ext),
            on_main_thread: Some(p_main),
        },
        host,
        timer: None,
        edit: None,
        kind,
        value: 0.0,
        ring: [Vec::new(), Vec::new()],
        at: 0,
    }));
    unsafe {
        (*b).clap.plugin_data = b as *mut c_void;
        &(*b).clap
    }
}
static FACTORY: Sync_<clap_plugin_factory> = Sync_(clap_plugin_factory { get_plugin_count: Some(f_count), get_plugin_descriptor: Some(f_desc), create_plugin: Some(f_create) });

unsafe extern "C" fn e_init(_: *const c_char) -> bool {
    true
}
unsafe extern "C" fn e_deinit() {}
unsafe extern "C" fn e_factory(id: *const c_char) -> *const c_void {
    if unsafe { CStr::from_ptr(id) } == CLAP_PLUGIN_FACTORY_ID { &FACTORY.0 as *const _ as _ } else { ptr::null() }
}

#[unsafe(no_mangle)]
#[used]
pub static clap_entry: Sync_<clap_plugin_entry> = Sync_(clap_plugin_entry { clap_version: CLAP_VERSION, init: Some(e_init), deinit: Some(e_deinit), get_factory: Some(e_factory) });

// ---- An LV2 plugin in the same file: "urn:editbrain:test:lv2-gain" (its bundle's Turtle
// in lv2/; the checks put this library beside them as editbrain-test.so). Gain (dB) and
// Mode (Normal, Inverted: the sound turned upside down), stereo.

#[repr(C)]
pub struct Lv2Descriptor {
    uri: *const c_char,
    instantiate: Option<unsafe extern "C" fn(*const Lv2Descriptor, f64, *const c_char, *const *const c_void) -> *mut c_void>,
    connect_port: Option<unsafe extern "C" fn(*mut c_void, u32, *mut c_void)>,
    activate: Option<unsafe extern "C" fn(*mut c_void)>,
    run: Option<unsafe extern "C" fn(*mut c_void, u32)>,
    deactivate: Option<unsafe extern "C" fn(*mut c_void)>,
    cleanup: Option<unsafe extern "C" fn(*mut c_void)>,
    extension_data: Option<unsafe extern "C" fn(*const c_char) -> *const c_void>,
}

struct Lv2Gain {
    ports: [*mut f32; 6],
}

unsafe extern "C" fn lv2_instantiate(_: *const Lv2Descriptor, _: f64, _: *const c_char, _: *const *const c_void) -> *mut c_void {
    Box::into_raw(Box::new(Lv2Gain { ports: [ptr::null_mut(); 6] })) as *mut c_void
}
unsafe extern "C" fn lv2_connect(h: *mut c_void, port: u32, data: *mut c_void) {
    let g = unsafe { &mut *(h as *mut Lv2Gain) };
    if let Some(p) = g.ports.get_mut(port as usize) {
        *p = data as *mut f32;
    }
}
unsafe extern "C" fn lv2_nothing(_: *mut c_void) {}
unsafe extern "C" fn lv2_run(h: *mut c_void, n: u32) {
    let g = unsafe { &*(h as *mut Lv2Gain) };
    if g.ports.iter().any(|p| p.is_null()) {
        return;
    }
    let gain = 10f32.powf(unsafe { *g.ports[0] } / 20.0) * if unsafe { *g.ports[1] } >= 0.5 { -1.0 } else { 1.0 };
    for (i, o) in [(2, 4), (3, 5)] {
        let (a, b) = unsafe { (std::slice::from_raw_parts(g.ports[i], n as usize), std::slice::from_raw_parts_mut(g.ports[o], n as usize)) };
        for k in 0..n as usize {
            b[k] = a[k] * gain;
        }
    }
}
unsafe extern "C" fn lv2_cleanup(h: *mut c_void) {
    drop(unsafe { Box::from_raw(h as *mut Lv2Gain) });
}
unsafe extern "C" fn lv2_ext(_: *const c_char) -> *const c_void {
    ptr::null()
}

static LV2_GAIN: Sync_<Lv2Descriptor> = Sync_(Lv2Descriptor {
    uri: c"urn:editbrain:test:lv2-gain".as_ptr(),
    instantiate: Some(lv2_instantiate),
    connect_port: Some(lv2_connect),
    activate: Some(lv2_nothing),
    run: Some(lv2_run),
    deactivate: Some(lv2_nothing),
    cleanup: Some(lv2_cleanup),
    extension_data: Some(lv2_ext),
});

#[unsafe(no_mangle)]
pub unsafe extern "C" fn lv2_descriptor(index: u32) -> *const Lv2Descriptor {
    if index == 0 { &LV2_GAIN.0 } else { ptr::null() }
}

// ---- Test Gain LV2's window, of a sort: "urn:editbrain:test:lv2-gain#ui", an X11UI.
// It draws nothing (its widget is the window it's given); told the gain, it waits 15
// idles and drags it 3 dB down from there, as a person would: touched, two writes,
// let go. So a host that never tells it the gain gets no edit.

type Lv2UiWrite = unsafe extern "C" fn(*mut c_void, u32, u32, u32, *const c_void);

#[repr(C)]
pub struct Lv2UiDescriptor {
    uri: *const c_char,
    instantiate: Option<unsafe extern "C" fn(*const Lv2UiDescriptor, *const c_char, *const c_char, Lv2UiWrite, *mut c_void, *mut *mut c_void, *const *const Lv2Feature) -> *mut c_void>,
    cleanup: Option<unsafe extern "C" fn(*mut c_void)>,
    port_event: Option<unsafe extern "C" fn(*mut c_void, u32, u32, u32, *const c_void)>,
    extension_data: Option<unsafe extern "C" fn(*const c_char) -> *const c_void>,
}

#[repr(C)]
pub struct Lv2Feature {
    uri: *const c_char,
    data: *mut c_void,
}

#[repr(C)]
struct Lv2UiResize {
    handle: *mut c_void,
    ui_resize: Option<unsafe extern "C" fn(*mut c_void, i32, i32) -> i32>,
}

#[repr(C)]
struct Lv2UiTouch {
    handle: *mut c_void,
    touch: Option<unsafe extern "C" fn(*mut c_void, u32, bool)>,
}

#[repr(C)]
pub struct Lv2UiIdle {
    idle: Option<unsafe extern "C" fn(*mut c_void) -> i32>,
}

struct GainUi {
    write: Lv2UiWrite,
    controller: *mut c_void,
    touch: *const Lv2UiTouch,
    told: Option<f32>,
    idles: u32,
    done: bool,
}

unsafe extern "C" fn ui_instantiate(
    _: *const Lv2UiDescriptor,
    _: *const c_char,
    _: *const c_char,
    write: Lv2UiWrite,
    controller: *mut c_void,
    widget: *mut *mut c_void,
    features: *const *const Lv2Feature,
) -> *mut c_void {
    let (mut parent, mut resize, mut touch): (*mut c_void, *const Lv2UiResize, *const Lv2UiTouch) = (ptr::null_mut(), ptr::null(), ptr::null());
    let mut i = 0;
    while !features.is_null() && !unsafe { *features.add(i) }.is_null() {
        let f = unsafe { &**features.add(i) };
        match unsafe { CStr::from_ptr(f.uri) }.to_bytes() {
            b"http://lv2plug.in/ns/extensions/ui#parent" => parent = f.data,
            b"http://lv2plug.in/ns/extensions/ui#resize" => resize = f.data as *const Lv2UiResize,
            b"http://lv2plug.in/ns/extensions/ui#touch" => touch = f.data as *const Lv2UiTouch,
            _ => {}
        }
        i += 1;
    }
    if parent.is_null() {
        return ptr::null_mut();
    }
    if let Some(r) = unsafe { resize.as_ref() }
        && let Some(f) = r.ui_resize
    {
        unsafe { f(r.handle, 320, 200) };
    }
    unsafe { *widget = parent };
    Box::into_raw(Box::new(GainUi { write, controller, touch, told: None, idles: 0, done: false })) as *mut c_void
}

unsafe extern "C" fn ui_cleanup(h: *mut c_void) {
    drop(unsafe { Box::from_raw(h as *mut GainUi) });
}

unsafe extern "C" fn ui_port_event(h: *mut c_void, port: u32, size: u32, format: u32, buf: *const c_void) {
    let ui = unsafe { &mut *(h as *mut GainUi) };
    if port == 0 && format == 0 && size == 4 {
        ui.told = Some(unsafe { *(buf as *const f32) });
    }
}

unsafe extern "C" fn ui_idle(h: *mut c_void) -> i32 {
    let ui = unsafe { &mut *(h as *mut GainUi) };
    let Some(g) = ui.told else { return 0 };
    ui.idles += 1;
    if ui.idles >= 15 && !ui.done {
        ui.done = true;
        let touch = |on: bool| {
            if let Some(t) = unsafe { ui.touch.as_ref() }
                && let Some(f) = t.touch
            {
                unsafe { f(t.handle, 0, on) };
            }
        };
        touch(true);
        for v in [g - 1.5, g - 3.0] {
            unsafe { (ui.write)(ui.controller, 0, 4, 0, &v as *const f32 as *const c_void) };
        }
        touch(false);
    }
    0
}

static GAIN_UI_IDLE: Sync_<Lv2UiIdle> = Sync_(Lv2UiIdle { idle: Some(ui_idle) });

unsafe extern "C" fn ui_ext(uri: *const c_char) -> *const c_void {
    if unsafe { CStr::from_ptr(uri) }.to_bytes() == b"http://lv2plug.in/ns/extensions/ui#idleInterface" { &GAIN_UI_IDLE.0 as *const _ as _ } else { ptr::null() }
}

static GAIN_UI: Sync_<Lv2UiDescriptor> = Sync_(Lv2UiDescriptor {
    uri: c"urn:editbrain:test:lv2-gain#ui".as_ptr(),
    instantiate: Some(ui_instantiate),
    cleanup: Some(ui_cleanup),
    port_event: Some(ui_port_event),
    extension_data: Some(ui_ext),
});

#[unsafe(no_mangle)]
pub unsafe extern "C" fn lv2ui_descriptor(index: u32) -> *const Lv2UiDescriptor {
    if index == 0 { &GAIN_UI.0 } else { ptr::null() }
}
