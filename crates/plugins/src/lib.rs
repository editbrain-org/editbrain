//! Third-party audio plugins (CLAP, LV2, VST3) as inserts: docs/compositing-audio-spec.md,
//! "Third-party audio plugins", its lean scope.
//!
//! A plugin runs in a process of its own (editbrain-plughost), so one that crashes or
//! hangs takes only itself down: its insert lets the sound through (delayed by the
//! latency it had, so nothing moves) and says it stopped until it is reloaded. The
//! engine never loads a plugin's code.
//!
//! - **The catalog** (`catalogue`): what a scan of the standard folders (and the
//!   user's) found, each plugin file probed by the host in a process of its own, kept in
//!   plugins.json beside the engine's settings. A plugin is the insert kind
//!   "plugin:<format>:<its id>".
//! - **The effect** (`create`): an `AudioEffect` that sends each block to its host and
//!   gets it back. Chains are built again at every edit, so the host processes outlive
//!   them: one per insert (its slot, "<owner>/<insert id>"), kept while any chain holds
//!   it and found again by the next, so an edit doesn't start a plugin again.

pub mod catalogue;
#[cfg(windows)]
mod link;
pub mod proto;

use text::tx;
use std::collections::{HashMap, VecDeque};
use std::io::Read;
#[cfg(unix)]
use std::os::fd::AsRawFd;
use std::path::PathBuf;
use std::process::Child;
#[cfg(any(unix, windows))]
use std::process::{Command, Stdio};
use std::sync::{Arc, Mutex, OnceLock, Weak};
use std::time::Duration;

/// The connection to a plugin host: a socket it has as its fd 3 (Unix), its stdin and
/// stdout (Windows, link.rs).
#[cfg(unix)]
type Stream = std::os::unix::net::UnixStream;
#[cfg(windows)]
type Stream = link::Link;
/// Elsewhere a host isn't started: a type with the calls the engine makes, never connected.
#[cfg(not(any(unix, windows)))]
type Stream = std::net::TcpStream;

#[cfg(any(unix, windows))]
use anyhow::Context;
use anyhow::{Result, anyhow, bail};
use audio_dsp::{AudioEffect, ParamSpec, Unit};
use serde_json::{Value as Json, json};

pub use catalogue::Info;

/// The insert kind's prefix for a plugin.
pub const PREFIX: &str = "plugin:";

/// Whether an insert kind is a plugin's.
pub fn is_plugin(kind: &str) -> bool {
    kind.starts_with(PREFIX)
}

static HOST: OnceLock<PathBuf> = OnceLock::new();

/// The plugin host program: EDITBRAIN_PLUGHOST, else beside the running program.
pub fn host_program() -> PathBuf {
    HOST.get_or_init(|| {
        if let Some(p) = std::env::var_os("EDITBRAIN_PLUGHOST") {
            return PathBuf::from(p);
        }
        std::env::current_exe().ok().and_then(|e| e.parent().map(|d| d.join("editbrain-plughost"))).unwrap_or_else(|| PathBuf::from("editbrain-plughost"))
    })
    .clone()
}

/// A plugin's settings as audio-dsp describes an effect's, made once a kind (kept for
/// the program's life: there are as many as plugins used, not instances).
struct Spec {
    kind: &'static str,
    params: &'static [ParamSpec],
}

static SPECS: Mutex<Option<HashMap<String, &'static Spec>>> = Mutex::new(None);

fn leak(s: &str) -> &'static str {
    Box::leak(s.to_string().into_boxed_str())
}

fn spec_of(info: &Info) -> &'static Spec {
    let mut m = SPECS.lock().unwrap_or_else(|e| e.into_inner());
    let m = m.get_or_insert_with(HashMap::new);
    if let Some(s) = m.get(&info.kind) {
        return s;
    }
    let params: Vec<ParamSpec> = info.params.iter().map(param_spec).collect();
    let s: &'static Spec = Box::leak(Box::new(Spec { kind: leak(&info.kind), params: Box::leak(params.into_boxed_slice()) }));
    m.insert(info.kind.clone(), s);
    s
}

/// A setting as a ParamSpec: its unit from what the plugin shows with it.
pub fn param_spec(p: &catalogue::Param) -> ParamSpec {
    let unit = match p.unit.to_lowercase().as_str() {
        _ if !p.choices.is_empty() => Unit::Choice,
        "db" => Unit::Decibels,
        "hz" | "khz" => Unit::Hertz,
        "ms" => Unit::Milliseconds,
        "s" => Unit::Seconds,
        "%" => Unit::Percent,
        _ if p.stepped && p.min == 0.0 && p.max == 1.0 => Unit::Toggle,
        _ => Unit::None,
    };
    let choices: &'static [&'static str] = if p.choices.is_empty() { &[] } else { Box::leak(p.choices.iter().map(|c| leak(c)).collect::<Vec<_>>().into_boxed_slice()) };
    ParamSpec { id: leak(&p.id), name: leak(&p.name), min: p.min as f32, max: p.max as f32, default: p.default as f32, unit, log_scale: unit == Unit::Hertz && p.min > 0.0, choices }
}

/// A plugin's settings (its catalog entry's), for GetEffectKinds and checking a
/// SetInsert; None for a kind not in the catalog.
pub fn params(kind: &str) -> Option<&'static [ParamSpec]> {
    catalogue::info(kind).map(|i| spec_of(&i).params)
}

// ---- The host processes. ----

struct Conn {
    stream: Stream,
    child: Child,
    /// What each setting is at, as the host has it.
    values: Vec<f32>,
    latency: usize,
    /// Why it stopped (the process gone, a reply that never came).
    dead: Option<String>,
    /// The state last put in (its hash), so a chain built again doesn't put it again.
    state_in: Option<u64>,
    /// What the host said unasked (edits in the plugin's window), waiting to be read.
    events: Vec<Json>,
}

impl Conn {
    fn request(&mut self, req: &Json, timeout: Duration) -> Result<Json> {
        self.stream.set_read_timeout(Some(timeout))?;
        proto::write_frame(&mut self.stream, proto::JSON, req.to_string().as_bytes())?;
        loop {
            let (tag, body) = proto::read_frame(&mut self.stream)?;
            if tag != proto::JSON {
                bail!("the plugin host answered a request with a {tag:?} frame", tag = tag as char);  // not text
            }
            let v: Json = serde_json::from_slice(&body)?;
            if v.get("event").is_some() {
                self.events.push(v); // said unasked: kept for `poll_editors`
                continue;
            }
            if v["ok"] == true {
                return Ok(v);
            }
            bail!(text::both(v["error"].as_str().unwrap_or("the plugin host refused"), v["error_shown"].as_str().unwrap_or("")));
        }
    }

    fn died(&mut self, why: String, slot: &str, kind: &str) {
        if self.dead.is_none() {
            let _ = self.child.kill();
            let why = match self.child.wait() {
                Ok(st) if st.code().is_none() => format!("its process ended ({st})"),
                // Windows has no signals: a crash is an exception's exit code (0xC0000005,
                // say); abort's is 3. One still running when given up on was ended above (1).
                #[cfg(windows)]
                Ok(st) => match st.code() {
                    Some(c) if (c as u32) >= 0xC000_0000 => format!("its process ended (exception {:#010X})", c as u32),
                    Some(3) => "its process ended (it aborted)".into(),
                    _ => why,
                },
                _ => why,
            };
            eprintln!("plugin {kind} ({slot}) stopped: {why}");
            stopped_note(slot, kind, &why);
            self.dead = Some(why);
        }
    }
}

struct Instance {
    conn: Mutex<Conn>,
    slot: String,
    kind: String,
    /// Settings changed in the plugin's window, for the chain playing it to take at its
    /// next block (so it doesn't send the old value back meanwhile).
    taken: Mutex<Vec<(usize, f32)>>,
}

impl Drop for Instance {
    fn drop(&mut self) {
        let c = self.conn.get_mut().unwrap_or_else(|e| e.into_inner());
        if c.dead.is_none() {
            let _ = c.stream.set_write_timeout(Some(Duration::from_millis(200)));
            let _ = proto::write_frame(&mut c.stream, proto::JSON, br#"{"op":"quit"}"#);
            for _ in 0..20 {
                if matches!(c.child.try_wait(), Ok(Some(_))) {
                    return;
                }
                std::thread::sleep(Duration::from_millis(10));
            }
        }
        let _ = c.child.kill();
        let _ = c.child.wait();
    }
}

type Key = (String, String, usize);

/// The host processes alive, by (slot, kind, channels): held by the chains using them.
static LIVE: Mutex<Option<HashMap<Key, Weak<Instance>>>> = Mutex::new(None);

/// The plugins that stopped and why, by slot, until reloaded.
static STOPPED: Mutex<Vec<(String, String, String)>> = Mutex::new(Vec::new());

fn stopped_note(slot: &str, kind: &str, why: &str) {
    let mut s = STOPPED.lock().unwrap_or_else(|e| e.into_inner());
    s.retain(|x| x.0 != slot);
    s.push((slot.to_string(), kind.to_string(), why.to_string()));
}

/// Why the plugin in `slot` stopped, if it did (until it is reloaded).
pub fn stopped(slot: &str) -> Option<String> {
    STOPPED.lock().unwrap_or_else(|e| e.into_inner()).iter().find(|x| x.0 == slot).map(|x| x.2.clone())
}

/// Every plugin that stopped: (slot, kind, why).
pub fn all_stopped() -> Vec<(String, String, String)> {
    STOPPED.lock().unwrap_or_else(|e| e.into_inner()).clone()
}

/// ReloadInsert: the plugin in `slot` let go of, so the next chain built starts it again
/// (from the insert's settings and state).
pub fn reload(slot: &str) {
    STOPPED.lock().unwrap_or_else(|e| e.into_inner()).retain(|x| x.0 != slot);
    if let Some(m) = LIVE.lock().unwrap_or_else(|e| e.into_inner()).as_mut() {
        m.retain(|k, _| k.0 != slot);
    }
}

/// The state of the plugin running in `slot`, asked of it; None when none runs there.
pub fn state_of(slot: &str) -> Option<Vec<u8>> {
    let inst = LIVE.lock().unwrap_or_else(|e| e.into_inner()).as_ref()?.iter().find(|(k, _)| k.0 == slot).and_then(|(_, w)| w.upgrade())?;
    let mut c = inst.conn.lock().unwrap_or_else(|e| e.into_inner());
    if c.dead.is_some() {
        return None;
    }
    match c.request(&json!({"op": "state"}), Duration::from_secs(10)) {
        Ok(v) => v["hex"].as_str().and_then(proto::unhex),
        Err(e) => {
            c.died(format!("{e:#}"), &inst.slot, &inst.kind);
            None
        }
    }
}

// ---- A plugin's own window. ----

/// An editor open: the instance it is in (kept alive by `keep` when no chain holds it),
/// and the edits gathered from it so far.
struct Editor {
    inst: Arc<Instance>,
    /// Held only to keep the plugin running while no chain plays it.
    _keep: Option<Box<dyn AudioEffect>>,
    /// Settings changed in the gesture under way (index, value), and the gestures open.
    values: Vec<(usize, f32)>,
    open: usize,
    last: std::time::Instant,
    dirty: bool,
}

static EDITORS: Mutex<Vec<(String, Editor)>> = Mutex::new(Vec::new());

/// An edit finished in a plugin's window: its settings as they now are (setting ids and
/// values), and, when something beyond them changed, its state; or its window closed.
pub enum EditorEvent {
    Edit { slot: String, kind: String, params: Vec<(String, f32)>, names: Vec<String>, state: Option<Vec<u8>> },
    Closed { slot: String },
}

fn live(slot: &str) -> Option<Arc<Instance>> {
    LIVE.lock().unwrap_or_else(|e| e.into_inner()).as_ref()?.iter().find(|(k, _)| k.0 == slot).and_then(|(_, w)| w.upgrade())
}

/// OpenPluginEditor: the plugin's own window for the insert in `slot` (its process found,
/// or started from the insert's settings and state when no chain plays it), over X11
/// window `transient_for` (0: none).
pub fn open_editor(slot: &str, kind: &str, params: &[(String, f32)], state: Option<&[u8]>, title: &str, transient_for: u64) -> Result<()> {
    let info = catalogue::info(kind).ok_or_else(|| anyhow!(tx!("{kind} isn't on this machine", kind = catalogue::name_of(kind))))?;
    if stopped(slot).is_some() {
        bail!(tx!("{name} stopped: reload it first", name = info.name));
    }
    let (inst, keep) = match live(slot) {
        Some(i) => (i, None),
        None => {
            let mut fx = create(kind, 48000.0, 2, slot)?;
            if let Some(st) = state {
                fx.set_state(st);
            }
            for (k, v) in params {
                fx.set_param(k, *v);
            }
            // Its settings put in (they go with a block).
            let (mut l, mut r) = ([0.0f32; 1], [0.0f32; 1]);
            fx.process(&mut [&mut l, &mut r]);
            let inst = live(slot).ok_or_else(|| anyhow!(tx!("{name} wouldn't start", name = info.name)))?;
            (inst, Some(fx))
        }
    };
    {
        let mut c = inst.conn.lock().unwrap_or_else(|e| e.into_inner());
        c.request(&json!({"op": "gui_open", "title": title, "transient_for": transient_for}), Duration::from_secs(20))?;
    }
    let mut eds = EDITORS.lock().unwrap_or_else(|e| e.into_inner());
    if !eds.iter().any(|e| e.0 == slot) {
        eds.push((slot.to_string(), Editor { inst, _keep: keep, values: Vec::new(), open: 0, last: std::time::Instant::now(), dirty: false }));
    }
    Ok(())
}

/// ClosePluginEditor.
pub fn close_editor(slot: &str) {
    let ed = {
        let mut eds = EDITORS.lock().unwrap_or_else(|e| e.into_inner());
        eds.iter().position(|e| e.0 == slot).map(|i| eds.remove(i).1)
    };
    if let Some(ed) = ed {
        let mut c = ed.inst.conn.lock().unwrap_or_else(|e| e.into_inner());
        if c.dead.is_none() {
            let _ = c.request(&json!({"op": "gui_close"}), Duration::from_secs(10));
        }
    }
}

/// The slots of the plugins with their windows open.
pub fn editors() -> Vec<String> {
    EDITORS.lock().unwrap_or_else(|e| e.into_inner()).iter().map(|e| e.0.clone()).collect()
}

/// Whether the plugin in `slot` has its window open.
pub fn editor_open(slot: &str) -> bool {
    EDITORS.lock().unwrap_or_else(|e| e.into_inner()).iter().any(|e| e.0 == slot)
}

/// What the open windows said: edits finished (a gesture ended, or a quarter of a second
/// after the last change of one that came without gestures), and windows closed. Called
/// often (the engine's tick); reads only what the hosts have already sent.
pub fn poll_editors() -> Vec<EditorEvent> {
    let mut out = Vec::new();
    let mut eds = EDITORS.lock().unwrap_or_else(|e| e.into_inner());
    let mut closed = Vec::new();
    for (slot, ed) in eds.iter_mut() {
        let mut c = ed.inst.conn.lock().unwrap_or_else(|e| e.into_inner());
        if c.dead.is_some() {
            closed.push(slot.clone());
            continue;
        }
        // What has come since, without waiting: a frame's length there, the frame read.
        loop {
            let mut len = [0u8; 4];
            #[cfg(unix)]
            let n = platform::ipc::peek_now(c.stream.as_raw_fd(), &mut len);
            #[cfg(windows)]
            let n = c.stream.peek_now(&mut len);
            #[cfg(not(any(unix, windows)))]
            let n = {
                let _ = c.stream.set_nonblocking(true);
                let n = c.stream.peek(&mut len).ok();
                let _ = c.stream.set_nonblocking(false);
                n
            };
            if n == Some(0) {
                // Its process ended (its window crashed it): stopped, as a crash playing.
                let (s, k) = (ed.inst.slot.clone(), ed.inst.kind.clone());
                c.died("its process ended with its window open".into(), &s, &k);
                closed.push(slot.clone());
                break;
            }
            if n != Some(4) {
                break;
            }
            let _ = c.stream.set_read_timeout(Some(Duration::from_secs(2)));
            match proto::read_frame(&mut c.stream) {
                Ok((proto::JSON, body)) => {
                    if let Ok(v) = serde_json::from_slice::<Json>(&body) {
                        c.events.push(v);
                    }
                }
                _ => break,
            }
        }
        for ev in std::mem::take(&mut c.events) {
            let i = ev["index"].as_u64().map(|i| i as usize);
            match ev["event"].as_str().unwrap_or("") {
                "begin" => ed.open += 1,
                "end" => ed.open = ed.open.saturating_sub(1),
                "edit" => {
                    if let (Some(i), Some(v)) = (i, ev["value"].as_f64()) {
                        let v = v as f32;
                        if i < c.values.len() {
                            c.values[i] = v;
                        }
                        ed.inst.taken.lock().unwrap_or_else(|e| e.into_inner()).push((i, v));
                        ed.values.retain(|x| x.0 != i);
                        ed.values.push((i, v));
                    }
                }
                "dirty" => ed.dirty = true,
                "closed" => closed.push(slot.clone()),
                _ => {}
            }
            ed.last = std::time::Instant::now();
        }
        let settled = ed.open == 0 && ed.last.elapsed() > Duration::from_millis(250);
        if (!ed.values.is_empty() || ed.dirty) && settled {
            let Some(info) = catalogue::info(&ed.inst.kind) else { continue };
            let state = if ed.dirty {
                c.request(&json!({"op": "state"}), Duration::from_secs(10)).ok().and_then(|v| v["hex"].as_str().and_then(proto::unhex))
            } else {
                None
            };
            // A change beyond its settings (a preset) may have moved them all.
            if ed.dirty
                && let Ok(v) = c.request(&json!({"op": "values"}), Duration::from_secs(10))
                && let Some(vals) = v["values"].as_array()
            {
                let vals: Vec<f32> = vals.iter().map(|x| x.as_f64().unwrap_or(0.0) as f32).collect();
                for (i, v) in vals.iter().enumerate() {
                    if i < c.values.len() && c.values[i] != *v {
                        c.values[i] = *v;
                        ed.values.retain(|x| x.0 != i);
                        ed.values.push((i, *v));
                    }
                }
            }
            let params: Vec<(String, f32)> = ed.values.iter().filter_map(|(i, v)| Some((info.params.get(*i)?.id.clone(), *v))).collect();
            let names = ed.values.iter().filter_map(|(i, _)| Some(info.params.get(*i)?.name.clone())).collect();
            out.push(EditorEvent::Edit { slot: slot.clone(), kind: ed.inst.kind.clone(), params, names, state });
            ed.values.clear();
            ed.dirty = false;
        }
    }
    eds.retain(|(s, _)| !closed.contains(s));
    out.extend(closed.into_iter().map(|slot| EditorEvent::Closed { slot }));
    out
}

#[cfg(not(any(unix, windows)))]
fn start(info: &Info, _: usize, _: f32, _: &str) -> Result<Arc<Instance>> {
    bail!(tx!("{name}: plugins aren't hosted on this system yet", name = info.name))
}

/// A plugin host started, and the engine's end of its connection.
#[cfg(unix)]
fn spawn_host() -> Result<(Stream, Child)> {
    let (mine, theirs) = Stream::pair()?;
    let fd = theirs.as_raw_fd();
    let mut cmd = Command::new(host_program());
    cmd.arg("host").current_dir(platform::process::plugin_folder()).env(text::LANGUAGE_ENV, text::language());
    // Its end of the socket as fd 3; it goes when the engine does.
    let h = platform::process::Helper { die_with_parent: true, fd3: Some(fd), ..Default::default() };
    platform::process::helper(&mut cmd, h);
    cmd.stdin(Stdio::null()).stdout(Stdio::null()).stderr(Stdio::inherit());
    let child = platform::process::spawn(&mut cmd, h).with_context(|| tx!("starting the plugin host {program}", program = host_program().display()))?;
    drop(theirs);
    Ok((mine, child))
}

/// A plugin host started, and the engine's end of its connection: its stdin and stdout
/// (docs/windows.md, "Audio plugins on Windows"); its stderr the engine's, for its messages.
#[cfg(windows)]
fn spawn_host() -> Result<(Stream, Child)> {
    let mut cmd = Command::new(host_program());
    cmd.arg("host").current_dir(platform::process::plugin_folder()).env(text::LANGUAGE_ENV, text::language()).stdin(Stdio::piped()).stdout(Stdio::piped()).stderr(Stdio::inherit());
    // It goes when the engine does (a job object that ends its processes with the engine).
    let h = platform::process::Helper { die_with_parent: true, ..Default::default() };
    platform::process::helper(&mut cmd, h);
    let mut child = platform::process::spawn(&mut cmd, h).with_context(|| tx!("starting the plugin host {program}", program = host_program().display()))?;
    let (to, from) = (child.stdin.take().ok_or_else(|| anyhow!("no stdin to the plugin host"))?, child.stdout.take().ok_or_else(|| anyhow!("no stdout from the plugin host"))?);  // not text
    Ok((link::Link::new(to, from)?, child))
}

/// The plugin host for `kind` started and the plugin loaded in it for `channels`.
#[cfg(any(unix, windows))]
fn start(info: &Info, channels: usize, sample_rate: f32, slot: &str) -> Result<Arc<Instance>> {
    let (stream, child) = spawn_host()?;
    let mut c = Conn { stream, child, values: info.params.iter().map(|p| p.default as f32).collect(), latency: 0, dead: None, state_in: None, events: Vec::new() };
    let got = c.request(
        &json!({"op": "load", "format": info.format, "path": info.path, "id": info.id, "channels": channels, "sample_rate": sample_rate, "max_frames": proto::MAX_FRAMES}),
        Duration::from_secs(30),
    );
    let got = match got {
        Ok(g) => g,
        Err(e) => {
            let _ = c.child.kill();
            let _ = c.child.wait();
            return Err(e).with_context(|| tx!("loading {name}", name = info.name));
        }
    };
    c.latency = got["latency"].as_u64().unwrap_or(0) as usize;
    if let Some(v) = got["values"].as_array() {
        c.values = v.iter().map(|x| x.as_f64().unwrap_or(0.0) as f32).collect();
    }
    Ok(Arc::new(Instance { conn: Mutex::new(c), slot: slot.to_string(), kind: info.kind.clone(), taken: Mutex::new(Vec::new()) }))
}

/// The effect for plugin `kind` in insert `slot`: its host process found again (one a
/// chain already holds) or started. Refused for a plugin not in the catalog (not on
/// this machine) or one that won't load.
pub fn create(kind: &str, sample_rate: f32, channels: usize, slot: &str) -> Result<Box<dyn AudioEffect>> {
    let info = catalogue::info(kind).ok_or_else(|| anyhow!(tx!("{kind} isn't on this machine", kind = catalogue::name_of(kind))))?;
    let spec = spec_of(&info);
    let key: Key = (slot.to_string(), kind.to_string(), channels);
    let found = LIVE.lock().unwrap_or_else(|e| e.into_inner()).get_or_insert_with(HashMap::new).get(&key).and_then(|w| w.upgrade());
    let inst = match found {
        Some(i) => i,
        None => {
            let i = start(&info, channels, sample_rate, slot)?;
            let mut live = LIVE.lock().unwrap_or_else(|e| e.into_inner());
            let m = live.get_or_insert_with(HashMap::new);
            m.retain(|_, w| w.strong_count() > 0);
            m.insert(key, Arc::downgrade(&i));
            i
        }
    };
    let latency = inst.conn.lock().unwrap_or_else(|e| e.into_inner()).latency;
    Ok(Box::new(PluginEffect {
        want: spec.params.iter().map(|p| p.default).collect(),
        touched: vec![false; spec.params.len()],
        spec,
        inst,
        latency,
        delay: Vec::new(),
    }))
}

/// A plugin insert in a chain.
struct PluginEffect {
    spec: &'static Spec,
    inst: Arc<Instance>,
    /// Each setting as this chain wants it (sent as changes with the next block).
    want: Vec<f32>,
    /// Settings this chain set, which a state put in afterwards doesn't overrule.
    touched: Vec<bool>,
    latency: usize,
    /// Once stopped: the sound let through `latency` samples late, as it was.
    delay: Vec<VecDeque<f32>>,
}

impl PluginEffect {
    fn index(&self, id: &str) -> Option<usize> {
        self.spec.params.iter().position(|p| p.id == id)
    }

    fn bypass(&mut self, channels: &mut [&mut [f32]]) {
        if self.latency == 0 {
            return;
        }
        self.delay.resize_with(channels.len(), || VecDeque::from(vec![0.0; self.latency]));
        for (c, d) in channels.iter_mut().zip(self.delay.iter_mut()) {
            for s in c.iter_mut() {
                d.push_back(*s);
                *s = d.pop_front().unwrap_or(0.0);
            }
        }
    }
}

impl AudioEffect for PluginEffect {
    fn id(&self) -> &'static str {
        self.spec.kind
    }

    fn params(&self) -> &'static [ParamSpec] {
        self.spec.params
    }

    fn set_param(&mut self, id: &str, value: f32) -> bool {
        let Some(i) = self.index(id) else { return false };
        self.want[i] = self.spec.params[i].sanitize(value);
        self.touched[i] = true;
        true
    }

    fn param(&self, id: &str) -> Option<f32> {
        self.index(id).map(|i| self.want[i])
    }

    fn reset(&mut self) {
        let mut c = self.inst.conn.lock().unwrap_or_else(|e| e.into_inner());
        if c.dead.is_none()
            && let Err(e) = c.request(&json!({"op": "reset"}), Duration::from_secs(10))
        {
            c.died(format!("{e:#}"), &self.inst.slot, &self.inst.kind);
        }
        for d in self.delay.iter_mut() {
            d.iter_mut().for_each(|s| *s = 0.0);
        }
    }

    fn process(&mut self, channels: &mut [&mut [f32]]) {
        let n = channels.iter().map(|c| c.len()).min().unwrap_or(0);
        if n == 0 {
            return;
        }
        // Settings changed in its window meanwhile: this chain takes them.
        for (i, v) in std::mem::take(&mut *self.inst.taken.lock().unwrap_or_else(|e| e.into_inner())) {
            if i < self.want.len() {
                self.want[i] = v;
                self.touched[i] = true;
            }
        }
        let dead = {
            let mut c = self.inst.conn.lock().unwrap_or_else(|e| e.into_inner());
            if c.dead.is_none() {
                let changes: Vec<(u32, f32)> = self.want.iter().zip(c.values.iter()).enumerate().filter(|(_, (w, h))| w != h).map(|(i, (w, _))| (i as u32, *w)).collect();
                let mut done = 0;
                let result = (|| -> Result<()> {
                    while done < n {
                        let m = (n - done).min(proto::MAX_FRAMES);
                        let mut part: Vec<&mut [f32]> = channels.iter_mut().map(|ch| &mut ch[done..done + m]).collect();
                        let ch = if done == 0 { &changes[..] } else { &[][..] };
                        c.stream.set_read_timeout(Some(Duration::from_secs(10)))?;
                        proto::write_frame(&mut c.stream, proto::PROCESS, &proto::process_payload(m, &part, ch))?;
                        let (tag, body) = loop {
                            let (tag, body) = proto::read_frame(&mut c.stream)?;
                            if tag == proto::JSON
                                && let Ok(v) = serde_json::from_slice::<Json>(&body)
                                && v.get("event").is_some()
                            {
                                c.events.push(v);
                                continue;
                            }
                            break (tag, body);
                        };
                        if tag == proto::JSON {
                            let v: Json = serde_json::from_slice(&body).unwrap_or(Json::Null);
                            bail!(text::both(v["error"].as_str().unwrap_or("the plugin host refused a block"), v["error_shown"].as_str().unwrap_or("")));
                        }
                        if tag != proto::AUDIO || body.len() != m * part.len() * 4 {
                            bail!("the plugin host gave back {body} bytes for {m} frames", body = body.len());  // not text
                        }
                        for (k, p) in part.iter_mut().enumerate() {
                            for (j, s) in p.iter_mut().enumerate() {
                                let at = (k * m + j) * 4;
                                *s = f32::from_le_bytes(body[at..at + 4].try_into().unwrap());
                            }
                        }
                        done += m;
                    }
                    Ok(())
                })();
                match result {
                    Ok(()) => {
                        for (i, v) in changes {
                            c.values[i as usize] = v;
                        }
                        false
                    }
                    Err(e) => {
                        c.died(format!("{e:#}"), &self.inst.slot, &self.inst.kind);
                        // What was sent of this block went with it: from where it got to.
                        let mut rest: Vec<&mut [f32]> = channels.iter_mut().map(|ch| &mut ch[done..n]).collect();
                        drop(c);
                        self.bypass(&mut rest);
                        return;
                    }
                }
            } else {
                true
            }
        };
        if dead {
            self.bypass(channels);
        }
    }

    fn latency(&self) -> usize {
        self.latency
    }

    fn state(&self) -> Vec<u8> {
        let mut c = self.inst.conn.lock().unwrap_or_else(|e| e.into_inner());
        if c.dead.is_some() {
            return Vec::new();
        }
        match c.request(&json!({"op": "state"}), Duration::from_secs(10)) {
            Ok(v) => v["hex"].as_str().and_then(proto::unhex).unwrap_or_default(),
            Err(e) => {
                c.died(format!("{e:#}"), &self.inst.slot, &self.inst.kind);
                Vec::new()
            }
        }
    }

    fn set_state(&mut self, state: &[u8]) -> bool {
        let h = hash(state);
        let mut c = self.inst.conn.lock().unwrap_or_else(|e| e.into_inner());
        if c.dead.is_some() {
            return true; // let through as it is: kept, not refused
        }
        if c.state_in == Some(h) {
            return true;
        }
        match c.request(&json!({"op": "set_state", "hex": proto::hex(state)}), Duration::from_secs(10)) {
            Ok(v) => {
                c.state_in = Some(h);
                if let Some(vals) = v["values"].as_array() {
                    c.values = vals.iter().map(|x| x.as_f64().unwrap_or(0.0) as f32).collect();
                    for (i, x) in c.values.iter().enumerate() {
                        if i < self.want.len() && !self.touched[i] {
                            self.want[i] = *x;
                        }
                    }
                }
                true
            }
            Err(e) => {
                eprintln!("plugin {}: its state refused: {e:#}", self.inst.kind);
                false
            }
        }
    }
}

fn hash(b: &[u8]) -> u64 {
    use std::hash::{Hash, Hasher};
    let mut h = std::collections::hash_map::DefaultHasher::new();
    b.hash(&mut h);
    h.finish()
}

/// Read a stream to its end (a probe's output).
pub(crate) fn read_all(mut r: impl Read) -> Vec<u8> {
    let mut v = Vec::new();
    let _ = r.read_to_end(&mut v);
    v
}
