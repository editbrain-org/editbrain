//! Hosting an LV2 plugin (livi over lilv, MIT; lilv itself is the system's, ISC).
//!
//! A plugin's bundle is read on its own (a world of that one bundle), so a probe or a
//! host never reads every plugin on the machine. Its settings are its control input
//! ports, keyed by their symbols; ranges, defaults, units (units:unit), integer, toggled
//! and enumerated ports (their scale points as choices) come from its Turtle. Audio ports
//! marked isSideChain get silence; atom and CV ports are given empty buffers. Its state is
//! lilv's (control values and whatever the state extension keeps), as Turtle text. LV2
//! has no reset: a chain's restart feeds the sound before the playhead through first.
//!
//! Its own window is its X11UI, loaded here (no suil): the editor is given the window
//! to go in (ui:parent), the plugin's URID map, ui:resize, ui:touch, ui:portMap,
//! ui:idleInterface and the plugin itself (instance-access). An LV2 editor changes the
//! plugin only through the host: what it writes to a control port is set and said as
//! an edit (a touch as a drag's start and end); what it writes to an atom port is the
//! plugin's at its next run (a patch:Set or patch:Put, a change beyond its settings).
//! The other way, each control port's value is told it when it changes, and the
//! plugin's atom output given it. While the window is open and the chain isn't
//! running it, the plugin is run on silence, so the editor's messages are answered.

use text::tx;
use std::collections::HashMap;
use std::ffi::{CString, c_char, c_int, c_void};
use std::rc::Rc;
use std::sync::Arc;
use std::time::{Duration, Instant};

use anyhow::{Result, anyhow, bail};
use livi::event::LV2AtomSequence;
use livi::{EmptyPortConnections, Features, FeaturesBuilder, PortIndex, World};
use serde_json::{Value as Json, json};

const LV2: &str = "http://lv2plug.in/ns/lv2core#";
const UNITS: &str = "http://lv2plug.in/ns/extensions/units#";
const STATE_URI: &str = "urn:editbrain:plugin-state";

fn bundle_uri(path: &str) -> String {
    let p = std::path::Path::new(path).canonicalize().map(|p| p.to_string_lossy().into_owned()).unwrap_or_else(|_| path.to_string());
    format!("file://{}/", p.trim_end_matches('/'))
}

fn world_of(path: &str) -> World {
    World::with_load_bundle(&bundle_uri(path))
}

/// What a port is: (audio input, sidechain).
struct Ports {
    /// Control inputs, in order: (index, symbol).
    controls: Vec<(PortIndex, String)>,
    main_in: usize,
    main_out: usize,
    /// Each audio input: whether it is a sidechain.
    inputs: Vec<bool>,
    outputs: usize,
    cv_in: usize,
    cv_out: usize,
    latency: Option<usize>,
    /// Control outputs, atom inputs and outputs: their port indices (atoms in the order
    /// they're connected), and each atom port's buffer size.
    control_out: Vec<PortIndex>,
    atom_in_ports: Vec<u32>,
    atom_out_ports: Vec<u32>,
    atom_in_sizes: Vec<usize>,
    atom_out_sizes: Vec<usize>,
}

fn ports(world: &World, plugin: &livi::Plugin) -> Ports {
    let raw = plugin.raw();
    let side = world.raw().new_uri(&format!("{LV2}isSideChain"));
    let min_size = world.raw().new_uri("http://lv2plug.in/ns/ext/resize-port#minimumSize");
    // An atom port's buffer: what it asks for, at least 8 KiB.
    let size_of = |i: usize| raw.port_by_index(i).and_then(|q| q.get(&min_size)).and_then(|n| n.as_int()).map_or(8192, |n| (n.max(0) as usize).max(8192));
    let mut inputs = Vec::new();
    let mut controls = Vec::new();
    let (mut control_out, mut atom_in_ports, mut atom_out_ports, mut atom_in_sizes, mut atom_out_sizes) = (Vec::new(), Vec::new(), Vec::new(), Vec::new(), Vec::new());
    for p in plugin.ports() {
        match p.port_type {
            livi::PortType::AudioInput => inputs.push(raw.port_by_index(p.index.0).is_some_and(|q| q.has_property(&side))),
            livi::PortType::ControlInput => controls.push((p.index, p.symbol.clone())),
            livi::PortType::ControlOutput => control_out.push(p.index),
            livi::PortType::AtomSequenceInput => {
                atom_in_ports.push(p.index.0 as u32);
                atom_in_sizes.push(size_of(p.index.0));
            }
            livi::PortType::AtomSequenceOutput => {
                atom_out_ports.push(p.index.0 as u32);
                atom_out_sizes.push(size_of(p.index.0));
            }
            _ => {}
        }
    }
    let c = plugin.port_counts();
    Ports {
        controls,
        main_in: inputs.iter().filter(|s| !**s).count(),
        main_out: c.audio_outputs,
        inputs,
        outputs: c.audio_outputs,
        cv_in: c.cv_inputs,
        cv_out: c.cv_outputs,
        latency: raw.latency_port_index(),
        control_out,
        atom_in_ports,
        atom_out_ports,
        atom_in_sizes,
        atom_out_sizes,
    }
}

pub struct Instance {
    /// The bundle's world (one read: LSP's bundle has 190 plugins' Turtle), also what a
    /// kept state is read with.
    world: Rc<World>,
    features: Arc<Features>,
    inst: livi::Instance,
    p: Ports,
    atoms_in: Vec<LV2AtomSequence>,
    atoms_out: Vec<LV2AtomSequence>,
    scratch_in: Vec<Vec<f32>>,
    scratch_out: Vec<Vec<f32>>,
    cv: Vec<Vec<f32>>,
    max_frames: usize,
    uri: String,
    /// Its editor, while its window is open.
    ui: Option<Ui>,
    /// Atom messages from its editor, for its next run: (atom input, the atom).
    to_plugin: Vec<(usize, Vec<u8>)>,
    events: Vec<crate::HostEvent>,
    /// When the chain last ran it, and when it was last run for its editor.
    last_process: Instant,
    last_idle_run: Instant,
    urids: Urids,
    /// The one-plugin bundle it was read from.
    _bundle: Option<OneBundle>,
}

/// A bundle of one plugin: a folder with the plugin's bundle's files (linked), whose
/// manifest names that plugin alone, its own data files and its bundle's manifest
/// (where some bundles describe it all). Removed when it goes.
struct OneBundle(std::path::PathBuf);

impl Drop for OneBundle {
    fn drop(&mut self) {
        let _ = std::fs::remove_dir_all(&self.0);
    }
}

fn one_bundle(path: &str, uri: &str) -> Option<OneBundle> {
    let src = std::path::Path::new(path).canonicalize().ok()?;
    // Its bundle's manifest only (its plugins' own files are read when asked about).
    let world = livi::lilv::World::new();
    world.load_bundle(&world.new_uri(&bundle_uri(path)));
    let p = world.plugins().plugin(&world.new_uri(uri))?;
    let binary = p.library_uri()?.as_uri()?.to_string();
    let mut data: Vec<String> = p.data_uris().iter().filter_map(|n| n.as_uri().map(str::to_owned)).collect();
    let manifest = format!("{}manifest.ttl", bundle_uri(path));
    if !data.contains(&manifest) {
        data.push(manifest);
    }
    if data.iter().chain([&binary, &uri.to_string()]).any(|u| u.contains(['>', '"', '\\', '\n'])) {
        return None;
    }
    let base = platform::paths::runtime_dir();
    // Those of host processes gone (a crash) cleared first.
    if let Ok(rd) = std::fs::read_dir(&base) {
        for e in rd.flatten() {
            let name = e.file_name().to_string_lossy().into_owned();
            if let Some(pid) = name.strip_prefix("editbrain-lv2-").and_then(|r| r.split('-').next())
                && !std::path::Path::new(&format!("/proc/{pid}")).exists()
            {
                let _ = std::fs::remove_dir_all(e.path());
            }
        }
    }
    static N: std::sync::atomic::AtomicUsize = std::sync::atomic::AtomicUsize::new(0);
    let dir = base.join(format!("editbrain-lv2-{}-{}", std::process::id(), N.fetch_add(1, std::sync::atomic::Ordering::Relaxed)));
    let _ = std::fs::remove_dir_all(&dir);
    std::fs::create_dir_all(&dir).ok()?;
    let b = OneBundle(dir);
    for e in std::fs::read_dir(&src).ok()?.flatten() {
        if e.file_name() != "manifest.ttl" {
            std::os::unix::fs::symlink(e.path(), b.0.join(e.file_name())).ok()?;
        }
    }
    let see: Vec<String> = data.iter().map(|u| format!("<{u}>")).collect();
    let ttl = format!(
        "<{uri}> a <{LV2}Plugin> ;\n\t<{LV2}binary> <{binary}> ;\n\t<http://www.w3.org/2000/01/rdf-schema#seeAlso> {} .\n",
        see.join(" , ")
    );
    std::fs::write(b.0.join("manifest.ttl"), ttl).ok()?;
    Some(b)
}

struct Urids {
    event_transfer: u32,
    object: u32,
    patch_set: u32,
    patch_put: u32,
}

impl Instance {
    /// The plugin `uri` in the LV2 bundle `path`.
    pub fn load(path: &str, uri: &str, sample_rate: f64, max_frames: usize) -> Result<Instance> {
        // Its own Turtle read, not its bundle's every plugin's (LSP's bundle is 17 MB of
        // it: 3 s or more a process).
        let one = one_bundle(path, uri);
        let world = Rc::new(match &one {
            Some(b) => world_of(&b.0.to_string_lossy()),
            None => world_of(path),
        });
        let mut i = Instance::with_world(world, uri, sample_rate, max_frames)?;
        i._bundle = one;
        Ok(i)
    }

    fn with_world(world: Rc<World>, uri: &str, sample_rate: f64, max_frames: usize) -> Result<Instance> {
        let plugin = world.plugin_by_uri(uri).ok_or_else(|| anyhow!(tx!("its bundle has no plugin {uri} (or one needing features not offered)")))?;
        let features = world.try_build_features(FeaturesBuilder { min_block_length: 1, max_block_length: max_frames }).map_err(|e| anyhow!("{e:?}"))?;
        let inst = unsafe { plugin.instantiate(features.clone(), sample_rate) }.map_err(|e| anyhow!(tx!("it wouldn't start: {e:?}")))?;
        let p = ports(&world, &plugin);
        let atoms_in = p.atom_in_sizes.iter().map(|n| LV2AtomSequence::new(&features, *n)).collect();
        let atoms_out = p.atom_out_sizes.iter().map(|n| LV2AtomSequence::new(&features, *n)).collect();
        let urids = Urids {
            event_transfer: features.urid(c"http://lv2plug.in/ns/ext/atom#eventTransfer"),
            object: features.urid(c"http://lv2plug.in/ns/ext/atom#Object"),
            patch_set: features.urid(c"http://lv2plug.in/ns/ext/patch#Set"),
            patch_put: features.urid(c"http://lv2plug.in/ns/ext/patch#Put"),
        };
        let long_ago = Instant::now() - Duration::from_secs(1);
        Ok(Instance {
            world,
            features,
            inst,
            p,
            atoms_in,
            atoms_out,
            scratch_in: Vec::new(),
            scratch_out: Vec::new(),
            cv: Vec::new(),
            max_frames,
            uri: uri.to_string(),
            ui: None,
            to_plugin: Vec::new(),
            events: Vec::new(),
            last_process: long_ago,
            last_idle_run: long_ago,
            urids,
            _bundle: None,
        })
    }

    fn run(&mut self, frames: usize, main: &[Vec<f32>]) -> Result<()> {
        // The main inputs from the block, sidechains silence.
        self.scratch_in.resize_with(self.p.inputs.len(), Vec::new);
        let mut k = 0;
        for (i, sc) in self.p.inputs.iter().enumerate() {
            let b = &mut self.scratch_in[i];
            b.clear();
            if !*sc && k < main.len() {
                b.extend_from_slice(&main[k][..frames]);
                k += 1;
            } else {
                b.resize(frames, 0.0);
            }
        }
        self.scratch_out.resize_with(self.p.outputs, Vec::new);
        for b in self.scratch_out.iter_mut() {
            b.clear();
            b.resize(frames, 0.0);
        }
        self.cv.resize_with(self.p.cv_in + self.p.cv_out, Vec::new);
        for b in self.cv.iter_mut() {
            b.clear();
            b.resize(frames.max(1), 0.0);
        }
        for a in self.atoms_in.iter_mut() {
            a.clear();
        }
        // What its editor sent since its last run.
        for (k, atom) in std::mem::take(&mut self.to_plugin) {
            if let Some(seq) = self.atoms_in.get_mut(k)
                && !push_atom(seq, &atom)
            {
                eprintln!("plugin: a message from its window didn't fit its port ({} bytes)", atom.len());
            }
        }
        for a in self.atoms_out.iter_mut() {
            a.clear_as_chunk();
        }
        let (cv_in, cv_out) = self.cv.split_at_mut(self.p.cv_in);
        let ports = EmptyPortConnections::new()
            .with_audio_inputs(self.scratch_in.iter().map(|b| &b[..frames]))
            .with_audio_outputs(self.scratch_out.iter_mut().map(|b| &mut b[..frames]))
            .with_atom_sequence_inputs(self.atoms_in.iter())
            .with_atom_sequence_outputs(self.atoms_out.iter_mut())
            .with_cv_inputs(cv_in.iter().map(|b| &b[..frames]))
            .with_cv_outputs(cv_out.iter_mut().map(|b| &mut b[..frames]));
        unsafe { self.inst.run(frames, ports) }.map_err(|e| anyhow!(tx!("it wouldn't run: {e:?}")))?;
        // What it said, for its editor.
        if let Some(ui) = self.ui.as_mut() {
            for (k, seq) in self.atoms_out.iter().enumerate() {
                for ev in seq.iter() {
                    if ui.to_ui.len() >= 4096 {
                        break;
                    }
                    let mut atom = Vec::with_capacity(8 + ev.data.len());
                    atom.extend_from_slice(&ev.event.body.size.to_ne_bytes());
                    atom.extend_from_slice(&ev.event.body.type_.to_ne_bytes());
                    atom.extend_from_slice(ev.data);
                    ui.to_ui.push((self.p.atom_out_ports[k], atom));
                }
            }
        }
        Ok(())
    }
}

/// `atom` (an LV2_Atom: its header and body) put at the start of the sequence `seq`'s
/// block. False if there's no room.
fn push_atom(seq: &mut LV2AtomSequence, atom: &[u8]) -> bool {
    if atom.len() < 8 {
        return false;
    }
    let body = u32::from_ne_bytes([atom[0], atom[1], atom[2], atom[3]]) as usize;
    let n = (8 + body).min(atom.len());
    let total = seq.capacity() + 16;
    unsafe {
        let base = seq.as_mut_ptr() as *mut u8;
        // The sequence: its atom header (size, type), its body's (unit, pad), its events
        // (time as i64 frames, the atom), each padded to 8.
        let size = *(base as *const u32) as usize;
        let at = 8 + size;
        let padded = (8 + n + 7) & !7;
        if at + padded > total {
            return false;
        }
        std::ptr::write_bytes(base.add(at), 0, padded);
        std::ptr::copy_nonoverlapping(atom.as_ptr(), base.add(at + 8), n);
        *(base as *mut u32) = (size + padded) as u32;
    }
    true
}

impl crate::Hosted for Instance {
    fn values(&mut self) -> Vec<f32> {
        self.p.controls.iter().map(|(i, _)| self.inst.control_input(*i).unwrap_or(0.0)).collect()
    }

    fn latency(&mut self) -> usize {
        let Some(i) = self.p.latency else { return 0 };
        // Its latency port is set by a run.
        if self.inst.control_output(PortIndex(i)).is_none_or(|v| v == 0.0) {
            let silence = vec![vec![0.0f32; 64]; self.p.main_in];
            let _ = self.run(64.min(self.max_frames), &silence);
        }
        self.inst.control_output(PortIndex(i)).map_or(0, |v| v.max(0.0).round() as usize)
    }

    fn channels(&self) -> (usize, usize) {
        (self.p.main_in, self.p.main_out)
    }

    fn process(&mut self, audio: &mut [Vec<f32>], frames: usize, changes: &[(u32, f32)]) {
        self.last_process = Instant::now();
        for (i, v) in changes {
            if let Some((idx, _)) = self.p.controls.get(*i as usize) {
                self.inst.set_control_input(*idx, *v);
            }
        }
        if let Err(e) = self.run(frames, audio) {
            eprintln!("plugin: {e:#}");
            return;
        }
        for (a, o) in audio.iter_mut().zip(&self.scratch_out) {
            a[..frames].copy_from_slice(&o[..frames]);
        }
    }

    fn reset(&mut self) {}

    fn state(&mut self) -> Result<Vec<u8>> {
        let st = self.inst.state().map_err(|e| anyhow!(tx!("it wouldn't give its state: {e:?}")))?;
        Ok(st.to_string(STATE_URI).map_err(|e| anyhow!(tx!("its state couldn't be written: {e:?}")))?.into_bytes())
    }

    fn set_state(&mut self, state: &[u8]) -> Result<()> {
        if state.is_empty() {
            return Ok(());
        }
        let text = std::str::from_utf8(state).map_err(|_| anyhow!(tx!("an LV2 state is Turtle text")))?;
        let st = self.world.state_from_string(&self.features, text).map_err(|e| anyhow!(tx!("its kept state couldn't be read: {e:?}")))?;
        self.inst.restore_state(&st).map_err(|e| anyhow!(tx!("it refused the state kept with it: {e:?}")))?;
        Ok(())
    }

    fn gui_open(&mut self, parent: u32) -> Result<(u32, u32, bool)> {
        self.ui_close();
        let ui = self.ui_open(parent)?;
        let (w, h) = ui.size;
        let resizable = ui.resize.is_some();
        self.ui = Some(ui);
        self.tell_ui();
        Ok((w, h, resizable))
    }

    fn gui_close(&mut self) {
        self.ui_close();
    }

    fn gui_resize(&mut self, w: u32, h: u32) -> Option<(u32, u32)> {
        let ui = self.ui.as_mut()?;
        let r = ui.resize?;
        // An editor's own resize is called with its handle (the struct's is the host's
        // side's, unused here).
        unsafe { ((*r).ui_resize?)(ui.handle, w as c_int, h as c_int) };
        ui.size = (w, h);
        Some((w, h))
    }

    fn gui_waits(&self) -> (Vec<std::os::fd::RawFd>, Option<Instant>) {
        // Its editor reads its own X connection when it is idled: often.
        (Vec::new(), Some(Instant::now() + Duration::from_millis(16)))
    }

    fn gui_idle(&mut self, _ready: &[std::os::fd::RawFd]) {
        if self.ui.is_none() {
            return;
        }
        self.tell_ui();
        let closed = self.ui.as_ref().and_then(|ui| ui.idle).is_some_and(|i| unsafe { (*i).idle.is_some_and(|f| f(self.ui.as_ref().unwrap().handle) != 0) });
        self.take_said();
        if closed {
            self.ui_close();
            self.events.push(crate::HostEvent::Closed);
            return;
        }
        // Not run by the chain (stopped), it's run on silence for its editor.
        let now = Instant::now();
        if now - self.last_process > Duration::from_millis(200) && (!self.to_plugin.is_empty() || now - self.last_idle_run > Duration::from_millis(33)) {
            self.last_idle_run = now;
            let frames = 256.min(self.max_frames);
            let silence = vec![vec![0.0f32; frames]; self.p.main_in];
            if let Err(e) = self.run(frames, &silence) {
                eprintln!("plugin: {e:#}");
            }
            self.tell_ui();
        }
    }

    fn take_events(&mut self) -> Vec<crate::HostEvent> {
        std::mem::take(&mut self.events)
    }
}

impl Drop for Instance {
    fn drop(&mut self) {
        // Its editor before the plugin it may be holding; its one-plugin bundle next (a
        // plugin slow to clean up is ended by the engine after 200 ms).
        self.ui_close();
        self._bundle = None;
    }
}

// ---- Its own window: an X11UI ----

const UI: &str = "http://lv2plug.in/ns/extensions/ui#";

#[repr(C)]
struct Feature {
    uri: *const c_char,
    data: *mut c_void,
}

type WriteFn = unsafe extern "C" fn(*mut c_void, u32, u32, u32, *const c_void);

#[repr(C)]
struct UiDescriptor {
    uri: *const c_char,
    instantiate: Option<unsafe extern "C" fn(*const UiDescriptor, *const c_char, *const c_char, WriteFn, *mut c_void, *mut *mut c_void, *const *const Feature) -> *mut c_void>,
    cleanup: Option<unsafe extern "C" fn(*mut c_void)>,
    port_event: Option<unsafe extern "C" fn(*mut c_void, u32, u32, u32, *const c_void)>,
    extension_data: Option<unsafe extern "C" fn(*const c_char) -> *const c_void>,
}

#[repr(C)]
struct UiResize {
    handle: *mut c_void,
    ui_resize: Option<unsafe extern "C" fn(*mut c_void, c_int, c_int) -> c_int>,
}

#[repr(C)]
struct UiTouch {
    handle: *mut c_void,
    touch: Option<unsafe extern "C" fn(*mut c_void, u32, bool)>,
}

#[repr(C)]
struct UiIdle {
    idle: Option<unsafe extern "C" fn(*mut c_void) -> c_int>,
}

#[repr(C)]
struct UiPortMap {
    handle: *mut c_void,
    port_index: Option<unsafe extern "C" fn(*mut c_void, *const c_char) -> u32>,
}

/// What the editor's calls to the host leave, acted on after them.
#[derive(Default)]
struct Said {
    /// (port, protocol, buffer)
    writes: Vec<(u32, u32, Vec<u8>)>,
    touches: Vec<(u32, bool)>,
    size: Option<(u32, u32)>,
    symbols: HashMap<String, u32>,
}

unsafe extern "C" fn ui_write(c: *mut c_void, port: u32, size: u32, protocol: u32, buf: *const c_void) {
    if c.is_null() || buf.is_null() {
        return;
    }
    let said = unsafe { &mut *(c as *mut Said) };
    if said.writes.len() < 4096 {
        said.writes.push((port, protocol, unsafe { std::slice::from_raw_parts(buf as *const u8, size as usize) }.to_vec()));
    }
}

unsafe extern "C" fn ui_size(h: *mut c_void, w: c_int, hh: c_int) -> c_int {
    if !h.is_null() && w > 0 && hh > 0 {
        unsafe { (*(h as *mut Said)).size = Some((w as u32, hh as u32)) };
    }
    0
}

unsafe extern "C" fn ui_touch(h: *mut c_void, port: u32, grabbed: bool) {
    if !h.is_null() {
        unsafe { (*(h as *mut Said)).touches.push((port, grabbed)) };
    }
}

unsafe extern "C" fn ui_port_index(h: *mut c_void, symbol: *const c_char) -> u32 {
    if h.is_null() || symbol.is_null() {
        return u32::MAX;
    }
    let sym = unsafe { std::ffi::CStr::from_ptr(symbol) }.to_string_lossy();
    unsafe { (*(h as *mut Said)).symbols.get(sym.as_ref()).copied().unwrap_or(u32::MAX) }
}

/// The features an editor is given, kept while it is open (it may keep them).
struct UiFeatures {
    features: [Feature; 8],
    resize: UiResize,
    touch: UiTouch,
    port_map: UiPortMap,
    list: [*const Feature; 9],
}

struct Ui {
    desc: *const UiDescriptor,
    handle: *mut c_void,
    said: *mut Said,
    _features: Box<UiFeatures>,
    _uris: Vec<CString>,
    idle: Option<*const UiIdle>,
    resize: Option<*const UiResize>,
    size: (u32, u32),
    /// What it was last told of each control port's value.
    told: HashMap<u32, f32>,
    /// The plugin's atom output for it: (port, atom).
    to_ui: Vec<(u32, Vec<u8>)>,
}

impl Instance {
    fn ui_open(&mut self, parent: u32) -> Result<Ui> {
        let plugin = self.world.plugin_by_uri(&self.uri).ok_or_else(|| anyhow!(tx!("its plugin {uri} is gone from its bundle", uri = self.uri)))?;
        let x11 = self.world.raw().new_uri(&format!("{UI}X11UI"));
        let ui = plugin.raw().uis().and_then(|us| us.iter().find(|u| u.is_a(&x11))).ok_or_else(|| anyhow!(tx!("it has no X11 window (its other kinds aren't hosted)")))?;
        let path_of = |n: Option<livi::lilv::node::Node>| n.and_then(|n| n.path()).map(|(_, p)| p);
        let binary = path_of(ui.binary_uri()).ok_or_else(|| anyhow!(tx!("its window's library isn't named")))?;
        let mut bundle = path_of(ui.bundle_uri()).ok_or_else(|| anyhow!(tx!("its window's bundle isn't named")))?;
        if !bundle.ends_with('/') {
            bundle.push('/');
        }
        let ui_uri = ui.uri().as_uri().unwrap_or("").to_string();
        // Its library is kept loaded (an editor's library unloaded can leave its threads
        // and atexit handlers pointing nowhere).
        let lib = unsafe { libloading::Library::new(&binary) }.map_err(|e| anyhow!(tx!("its window's library wouldn't load: {e}")))?;
        let entry = unsafe { lib.get::<unsafe extern "C" fn(u32) -> *const UiDescriptor>(b"lv2ui_descriptor\0") }.map_err(|_| anyhow!(tx!("its window's library has no lv2ui_descriptor")))?;
        let mut desc = std::ptr::null();
        for i in 0..4096 {
            let d = unsafe { entry(i) };
            if d.is_null() {
                break;
            }
            if unsafe { std::ffi::CStr::from_ptr((*d).uri) }.to_str() == Ok(ui_uri.as_str()) {
                desc = d;
                break;
            }
        }
        std::mem::forget(lib);
        if desc.is_null() {
            bail!(tx!("its window's library doesn't have {ui_uri}"));
        }
        let mut said = Box::new(Said::default());
        for lp in plugin.ports() {
            said.symbols.insert(lp.symbol.clone(), lp.index.0 as u32);
        }
        let said = Box::into_raw(said);
        let uris: Vec<CString> = ["parent", "resize", "touch", "idleInterface", "portMap"].iter().map(|n| CString::new(format!("{UI}{n}")).unwrap()).chain(std::iter::once(CString::new("http://lv2plug.in/ns/ext/instance-access").unwrap())).collect();
        let dummy = lv2_raw::LV2Feature { uri: std::ptr::null(), data: std::ptr::null_mut() };
        let mut livi_f = self.features.iter_features(&dummy);
        let (map, unmap) = (livi_f.next().unwrap(), livi_f.next().unwrap());
        let handle = self.inst.raw().instance().handle() as *mut c_void;
        let mut f = Box::new(UiFeatures {
            features: [
                Feature { uri: map.uri, data: map.data },
                Feature { uri: unmap.uri, data: unmap.data },
                Feature { uri: uris[0].as_ptr(), data: parent as usize as *mut c_void },
                Feature { uri: uris[1].as_ptr(), data: std::ptr::null_mut() },
                Feature { uri: uris[2].as_ptr(), data: std::ptr::null_mut() },
                Feature { uri: uris[3].as_ptr(), data: std::ptr::null_mut() },
                Feature { uri: uris[4].as_ptr(), data: std::ptr::null_mut() },
                Feature { uri: uris[5].as_ptr(), data: handle },
            ],
            resize: UiResize { handle: said as *mut c_void, ui_resize: Some(ui_size) },
            touch: UiTouch { handle: said as *mut c_void, touch: Some(ui_touch) },
            port_map: UiPortMap { handle: said as *mut c_void, port_index: Some(ui_port_index) },
            list: [std::ptr::null(); 9],
        });
        f.features[3].data = &mut f.resize as *mut UiResize as *mut c_void;
        f.features[4].data = &mut f.touch as *mut UiTouch as *mut c_void;
        f.features[6].data = &mut f.port_map as *mut UiPortMap as *mut c_void;
        for i in 0..8 {
            f.list[i] = &f.features[i];
        }
        let plugin_uri = CString::new(self.uri.as_str()).unwrap_or_default();
        let bundle_c = CString::new(bundle).unwrap_or_default();
        let mut widget: *mut c_void = std::ptr::null_mut();
        let Some(inst_fn) = (unsafe { (*desc).instantiate }) else {
            drop(unsafe { Box::from_raw(said) });
            bail!(tx!("its window can't be made (no instantiate)"))
        };
        let h = unsafe { inst_fn(desc, plugin_uri.as_ptr(), bundle_c.as_ptr(), ui_write, said as *mut c_void, &mut widget, f.list.as_ptr()) };
        if h.is_null() {
            drop(unsafe { Box::from_raw(said) });
            bail!(tx!("its window wouldn't open"));
        }
        let ext = |name: &str| -> *const c_void {
            let u = CString::new(format!("{UI}{name}")).unwrap();
            unsafe { (*desc).extension_data.map_or(std::ptr::null(), |e| e(u.as_ptr())) }
        };
        let idle = Some(ext("idleInterface") as *const UiIdle).filter(|p| !p.is_null());
        let resize = Some(ext("resize") as *const UiResize).filter(|p| !p.is_null());
        // Its size: as it asked for it, else its widget's.
        let size = unsafe { (*said).size.take() }.or_else(|| widget_size(widget as usize as u32)).unwrap_or((400, 300));
        Ok(Ui { desc, handle: h, said, _features: f, _uris: uris, idle, resize, size, told: HashMap::new(), to_ui: Vec::new() })
    }

    fn ui_close(&mut self) {
        if let Some(ui) = self.ui.take() {
            unsafe {
                if let Some(c) = (*ui.desc).cleanup {
                    c(ui.handle);
                }
                drop(Box::from_raw(ui.said));
            }
        }
    }

    /// Each control port's value it hasn't been told, and the plugin's messages for it.
    fn tell_ui(&mut self) {
        let Some(ui) = self.ui.as_mut() else { return };
        let Some(pe) = (unsafe { (*ui.desc).port_event }) else {
            ui.to_ui.clear();
            return;
        };
        let ins = self.p.controls.iter().map(|(i, _)| (*i, self.inst.control_input(*i)));
        let outs = self.p.control_out.iter().map(|i| (*i, self.inst.control_output(*i)));
        for (i, v) in ins.chain(outs) {
            let Some(v) = v else { continue };
            if ui.told.get(&(i.0 as u32)) != Some(&v) {
                ui.told.insert(i.0 as u32, v);
                unsafe { pe(ui.handle, i.0 as u32, 4, 0, &v as *const f32 as *const c_void) };
            }
        }
        for (port, atom) in std::mem::take(&mut ui.to_ui) {
            unsafe { pe(ui.handle, port, atom.len() as u32, self.urids.event_transfer, atom.as_ptr() as *const c_void) };
        }
        self.take_said();
    }

    /// What the editor wrote and touched, done.
    fn take_said(&mut self) {
        let Some(ui) = self.ui.as_mut() else { return };
        let said = unsafe { &mut *ui.said };
        let (writes, touches, size) = (std::mem::take(&mut said.writes), std::mem::take(&mut said.touches), said.size.take());
        let control = |port: u32| self.p.controls.iter().position(|(i, _)| i.0 as u32 == port);
        for (port, grabbed) in touches {
            if let Some(k) = control(port) {
                self.events.push(if grabbed { crate::HostEvent::Begin(k) } else { crate::HostEvent::End(k) });
            }
        }
        for (port, protocol, buf) in writes {
            if protocol == 0 {
                let (Some(k), true) = (control(port), buf.len() >= 4) else { continue };
                let v = f32::from_ne_bytes([buf[0], buf[1], buf[2], buf[3]]);
                if !v.is_finite() {
                    continue;
                }
                self.inst.set_control_input(self.p.controls[k].0, v);
                ui.told.insert(port, v);
                self.events.push(crate::HostEvent::Edit(k, v));
            } else if protocol == self.urids.event_transfer {
                let Some(k) = self.p.atom_in_ports.iter().position(|p| *p == port) else { continue };
                // A property set (a file chosen, a mode beyond its ports): its state changed.
                if buf.len() >= 16 {
                    let word = |o: usize| u32::from_ne_bytes([buf[o], buf[o + 1], buf[o + 2], buf[o + 3]]);
                    if word(4) == self.urids.object && (word(12) == self.urids.patch_set || word(12) == self.urids.patch_put) {
                        self.events.push(crate::HostEvent::Dirty);
                    }
                }
                if self.to_plugin.len() < 4096 {
                    self.to_plugin.push((k, buf));
                }
            }
        }
        if let Some((w, h)) = size
            && (w, h) != ui.size
        {
            ui.size = (w, h);
            self.events.push(crate::HostEvent::Resize(w, h));
        }
    }
}

/// An X window's size.
fn widget_size(id: u32) -> Option<(u32, u32)> {
    use x11rb::protocol::xproto::ConnectionExt;
    if id == 0 {
        return None;
    }
    let (conn, _) = x11rb::connect(None).ok()?;
    let g = conn.get_geometry(id).ok()?.reply().ok()?;
    Some((g.width as u32, g.height as u32))
}

fn unit_of(u: &str) -> &'static str {
    match u.strip_prefix(UNITS).unwrap_or("") {
        "db" => "dB",
        "hz" => "Hz",
        "khz" => "kHz",
        "ms" => "ms",
        "s" => "s",
        "pc" => "%",
        "semitone12TET" => "st",
        "bpm" => "bpm",
        _ => "",
    }
}

/// The plugins in the LV2 bundle `path`, as the catalog keeps them.
pub fn probe(path: &str) -> Result<Vec<Json>> {
    if !std::path::Path::new(path).join("manifest.ttl").exists() {
        bail!(tx!("it has no manifest.ttl: not an LV2 bundle"));
    }
    let world = Rc::new(world_of(path));
    let w = world.raw();
    let (unit_p, integer, toggled, enumeration) =
        (w.new_uri(&format!("{UNITS}unit")), w.new_uri(&format!("{LV2}integer")), w.new_uri(&format!("{LV2}toggled")), w.new_uri(&format!("{LV2}enumeration")));
    // Only an X11 editor is hosted.
    let x11 = w.new_uri(&format!("{UI}X11UI"));
    let mut out = Vec::new();
    for plugin in world.iter_plugins() {
        if plugin.is_instrument() {
            continue;
        }
        let raw = plugin.raw();
        let p = ports(&world, &plugin);
        let mut params = Vec::new();
        for lp in plugin.ports().filter(|q| q.port_type == livi::PortType::ControlInput) {
            let Some(q) = raw.port_by_index(lp.index.0) else { continue };
            let unit = q.get(&unit_p).and_then(|n| n.as_uri().map(unit_of)).unwrap_or("");
            let toggle = q.has_property(&toggled);
            let stepped = toggle || q.has_property(&integer) || q.has_property(&enumeration);
            let (min, max) = if toggle { (0.0, 1.0) } else { (lp.min_value.unwrap_or(0.0), lp.max_value.unwrap_or(1.0)) };
            let mut points: Vec<(f32, String)> = q.scale_points().iter().filter_map(|s| Some((s.value().as_float().or_else(|| s.value().as_int().map(|i| i as f32))?, s.label().as_str()?.to_string()))).collect();
            points.sort_by(|a, b| a.0.total_cmp(&b.0));
            let choices: Vec<String> = if q.has_property(&enumeration) && min == 0.0 && points.iter().enumerate().all(|(k, (v, _))| *v == k as f32) && points.len() as f32 == max + 1.0 {
                points.into_iter().map(|(_, l)| l).collect()
            } else {
                Vec::new()
            };
            params.push(json!({
                "id": lp.symbol, "name": lp.name, "min": min, "max": max, "default": lp.default_value.clamp(min, max),
                "stepped": stepped, "unit": unit, "choices": choices,
            }));
        }
        // Its types from its own Turtle (lv2core's class names aren't read with one bundle).
        let rdf_type = w.new_uri("http://www.w3.org/1999/02/22-rdf-syntax-ns#type");
        let mut classes: Vec<String> = raw.value(&rdf_type).iter().filter_map(|n| n.as_uri().map(|u| u.rsplit('#').next().unwrap_or(u).to_string())).collect();
        classes.extend(plugin.classes().map(|c| c.rsplit('#').next().unwrap_or(c).to_string()));
        let latency = if p.latency.is_some() {
            Instance::with_world(world.clone(), &plugin.uri(), 48000.0, 4096).map(|mut i| crate::Hosted::latency(&mut i)).unwrap_or(0)
        } else {
            0
        };
        let vendor = raw.author_name().and_then(|n| n.as_str().map(str::to_owned)).or_else(|| raw.project().and_then(|n| n.as_str().map(str::to_owned))).unwrap_or_default();
        out.push(json!({
            "format": "lv2", "path": path, "id": plugin.uri(), "name": plugin.name(), "vendor": vendor, "version": "",
            "category": crate::category(&classes), "inputs": p.main_in, "outputs": p.main_out,
            "params": params, "latency": latency, "gui": raw.uis().is_some_and(|u| u.iter().any(|ui| ui.is_a(&x11))),
        }));
    }
    Ok(out)
}
