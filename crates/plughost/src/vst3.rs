//! Hosting a VST3 plugin (the vst3 crate: the VST 3 SDK's interfaces as Rust, MIT OR
//! Apache-2.0; the SDK itself is MIT since VST 3.8).
//!
//! The bundle's library (Contents/x86_64-linux/*.so) is opened, ModuleEntry called, its
//! factory asked for its audio module classes. A plugin is its component (the processor)
//! and its edit controller (the same object, or a class of its own, connected to it and
//! given the component's state). Settings are the controller's parameters (not read-only,
//! hidden or program-change ones), keyed "p<id>", given to editbrain in their plain values
//! (normalizedParamToPlain); a list's steps named as choices. Main buses are the block's,
//! auxiliary buses (a sidechain) left inactive. Changes go in as parameter changes at the
//! block's start, and to the controller too. Its state is the component's and the
//! controller's, one after the other ("EBV3", the component's length, both). The host
//! offers its name and a component handler (edits made in the plugin's own window); it
//! makes no messages for a plugin's two halves to talk through (IMessage): a plugin that
//! needs them may not work yet.

use text::tx;
use std::cell::{Cell, RefCell};
use std::ffi::{c_char, c_void};
use crate::RawFd;
use std::ptr;
use std::rc::Rc;
use std::time::{Duration, Instant};

use anyhow::{Result, anyhow, bail, ensure};
use serde_json::{Value as Json, json};
use vst3::Steinberg::Vst::*;
use vst3::Steinberg::*;
use vst3::Steinberg::Linux::{IEventHandler, IEventHandlerTrait, IRunLoop, IRunLoopTrait, ITimerHandler, ITimerHandlerTrait};
use vst3::{Class, ComPtr, ComRef, ComWrapper, Interface};

fn chars(a: &[c_char]) -> String {
    let n = a.iter().position(|c| *c == 0).unwrap_or(a.len());
    String::from_utf8_lossy(&a[..n].iter().map(|c| *c as u8).collect::<Vec<u8>>()).into_owned()
}

fn wide(a: &[TChar]) -> String {
    let n = a.iter().position(|c| *c == 0).unwrap_or(a.len());
    String::from_utf16_lossy(&a[..n].iter().map(|c| *c as u16).collect::<Vec<u16>>())
}

/// Where each byte of a class id written out comes from in the TUID: in order on Linux; on
/// Windows the SDK keeps a TUID in COM's order (its first three parts little-endian), so it
/// is turned round to be written as the SDK writes it (FUID::toString) and as Linux has it.
/// A plugin is then the same "plugin:vst3:<id>" on both systems, as a shared project needs.
#[cfg(windows)]
const ORDER: [usize; 16] = [3, 2, 1, 0, 5, 4, 7, 6, 8, 9, 10, 11, 12, 13, 14, 15];
#[cfg(not(windows))]
const ORDER: [usize; 16] = [0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15];

fn hex(cid: &TUID) -> String {
    ORDER.iter().map(|&i| format!("{:02X}", cid[i] as u8)).collect()
}

fn unhex(s: &str) -> Option<TUID> {
    (s.len() == 32).then(|| {
        let mut t: TUID = [0; 16];
        for (k, &i) in ORDER.iter().enumerate() {
            t[i] = u8::from_str_radix(s.get(k * 2..k * 2 + 2)?, 16).ok()? as i8;
        }
        Some(t)
    })?
}

// ---- What the host offers. ----

struct HostApp;
impl Class for HostApp {
    type Interfaces = (IHostApplication,);
}
impl IHostApplicationTrait for HostApp {
    unsafe fn getName(&self, name: *mut String128) -> tresult {
        let n = unsafe { &mut *name };
        for (k, c) in "editbrain".encode_utf16().chain(std::iter::once(0)).enumerate() {
            n[k] = c as TChar;
        }
        kResultOk
    }
    unsafe fn createInstance(&self, _cid: *mut TUID, _iid: *mut TUID, obj: *mut *mut c_void) -> tresult {
        unsafe { *obj = ptr::null_mut() };
        kNoInterface
    }
}

/// Edits made in the plugin's own window, in order: (0 begin, 1 a value, 2 end; id,
/// normalized value), and whether a change beyond its settings was said
/// (restartComponent).
#[derive(Default)]
pub struct Handler {
    pub edits: RefCell<Vec<(u8, u32, f64)>>,
    pub restart: Cell<i32>,
}
impl Class for Handler {
    type Interfaces = (IComponentHandler,);
}
impl IComponentHandlerTrait for Handler {
    unsafe fn beginEdit(&self, id: ParamID) -> tresult {
        self.edits.borrow_mut().push((0, id, 0.0));
        kResultOk
    }
    unsafe fn performEdit(&self, id: ParamID, value: ParamValue) -> tresult {
        self.edits.borrow_mut().push((1, id, value));
        kResultOk
    }
    unsafe fn endEdit(&self, id: ParamID) -> tresult {
        self.edits.borrow_mut().push((2, id, 0.0));
        kResultOk
    }
    unsafe fn restartComponent(&self, flags: int32) -> tresult {
        self.restart.set(self.restart.get() | flags);
        kResultOk
    }
}

/// The frame a plugin's view is in, and the run loop its editor's timers and descriptors
/// go through (Linux): the host's poll waits on them.
#[derive(Default)]
struct Frame {
    resize: Cell<Option<(u32, u32)>>,
    fds: RefCell<Vec<(ComPtr<IEventHandler>, RawFd)>>,
    timers: RefCell<Vec<(ComPtr<ITimerHandler>, u64, Instant)>>,
}
impl Class for Frame {
    type Interfaces = (IPlugFrame, IRunLoop);
}
impl IPlugFrameTrait for Frame {
    unsafe fn resizeView(&self, view: *mut IPlugView, size: *mut ViewRect) -> tresult {
        if size.is_null() {
            return kInvalidArgument;
        }
        let r = unsafe { &mut *size };
        self.resize.set(Some(((r.right - r.left).max(1) as u32, (r.bottom - r.top).max(1) as u32)));
        if let Some(v) = unsafe { ComRef::from_raw(view) } {
            unsafe { v.onSize(size) };
        }
        kResultOk
    }
}
impl IRunLoopTrait for Frame {
    unsafe fn registerEventHandler(&self, handler: *mut IEventHandler, fd: vst3::Steinberg::Linux::FileDescriptor) -> tresult {
        match unsafe { ComRef::from_raw(handler) } {
            Some(h) => {
                self.fds.borrow_mut().push((h.to_com_ptr(), fd));
                kResultOk
            }
            None => kInvalidArgument,
        }
    }
    unsafe fn unregisterEventHandler(&self, handler: *mut IEventHandler) -> tresult {
        self.fds.borrow_mut().retain(|(h, _)| h.as_ptr() != handler);
        kResultOk
    }
    unsafe fn registerTimer(&self, handler: *mut ITimerHandler, ms: vst3::Steinberg::Linux::TimerInterval) -> tresult {
        match unsafe { ComRef::from_raw(handler) } {
            Some(h) => {
                let ms = (ms as u64).max(5);
                self.timers.borrow_mut().push((h.to_com_ptr(), ms, Instant::now() + Duration::from_millis(ms)));
                kResultOk
            }
            None => kInvalidArgument,
        }
    }
    unsafe fn unregisterTimer(&self, handler: *mut ITimerHandler) -> tresult {
        self.timers.borrow_mut().retain(|(h, _, _)| h.as_ptr() != handler);
        kResultOk
    }
}

/// A stream in memory (states go through these).
#[derive(Default)]
struct Mem {
    data: RefCell<Vec<u8>>,
    pos: Cell<usize>,
}
impl Class for Mem {
    type Interfaces = (IBStream,);
}
impl IBStreamTrait for Mem {
    unsafe fn read(&self, buffer: *mut c_void, n: int32, got: *mut int32) -> tresult {
        let d = self.data.borrow();
        let k = (n.max(0) as usize).min(d.len().saturating_sub(self.pos.get()));
        unsafe { ptr::copy_nonoverlapping(d[self.pos.get()..].as_ptr(), buffer as *mut u8, k) };
        self.pos.set(self.pos.get() + k);
        if !got.is_null() {
            unsafe { *got = k as int32 };
        }
        kResultOk
    }
    unsafe fn write(&self, buffer: *mut c_void, n: int32, put: *mut int32) -> tresult {
        let src = unsafe { std::slice::from_raw_parts(buffer as *const u8, n.max(0) as usize) };
        let mut d = self.data.borrow_mut();
        let at = self.pos.get();
        if d.len() < at + src.len() {
            d.resize(at + src.len(), 0);
        }
        d[at..at + src.len()].copy_from_slice(src);
        self.pos.set(at + src.len());
        if !put.is_null() {
            unsafe { *put = n };
        }
        kResultOk
    }
    unsafe fn seek(&self, pos: int64, mode: int32, result: *mut int64) -> tresult {
        let len = self.data.borrow().len() as i64;
        // kIBSeekSet, kIBSeekCur, kIBSeekEnd.
        let to = match mode {
            0 => pos,
            1 => self.pos.get() as i64 + pos,
            _ => len + pos,
        };
        if to < 0 {
            return kResultFalse;
        }
        self.pos.set(to as usize);
        if !result.is_null() {
            unsafe { *result = to };
        }
        kResultOk
    }
    unsafe fn tell(&self, pos: *mut int64) -> tresult {
        if !pos.is_null() {
            unsafe { *pos = self.pos.get() as int64 };
        }
        kResultOk
    }
}

fn mem(bytes: &[u8]) -> ComWrapper<Mem> {
    let m = ComWrapper::new(Mem::default());
    *m.data.borrow_mut() = bytes.to_vec();
    m
}

struct Queue {
    id: ParamID,
    points: RefCell<Vec<(int32, ParamValue)>>,
}
impl Class for Queue {
    type Interfaces = (IParamValueQueue,);
}
impl IParamValueQueueTrait for Queue {
    unsafe fn getParameterId(&self) -> ParamID {
        self.id
    }
    unsafe fn getPointCount(&self) -> int32 {
        self.points.borrow().len() as int32
    }
    unsafe fn getPoint(&self, index: int32, offset: *mut int32, value: *mut ParamValue) -> tresult {
        match self.points.borrow().get(index as usize) {
            Some((o, v)) => {
                unsafe {
                    *offset = *o;
                    *value = *v;
                }
                kResultOk
            }
            None => kInvalidArgument,
        }
    }
    unsafe fn addPoint(&self, offset: int32, value: ParamValue, index: *mut int32) -> tresult {
        let mut p = self.points.borrow_mut();
        p.push((offset, value));
        if !index.is_null() {
            unsafe { *index = p.len() as int32 - 1 };
        }
        kResultOk
    }
}

struct Changes {
    queues: Vec<ComWrapper<Queue>>,
}
impl Class for Changes {
    type Interfaces = (IParameterChanges,);
}
impl IParameterChangesTrait for Changes {
    unsafe fn getParameterCount(&self) -> int32 {
        self.queues.len() as int32
    }
    unsafe fn getParameterData(&self, index: int32) -> *mut IParamValueQueue {
        self.queues.get(index as usize).and_then(|q| q.as_com_ref::<IParamValueQueue>()).map_or(ptr::null_mut(), |r| r.as_ptr())
    }
    unsafe fn addParameterData(&self, _id: *const ParamID, _index: *mut int32) -> *mut IParamValueQueue {
        ptr::null_mut()
    }
}

// ---- The library. ----

struct Lib {
    factory: ComPtr<IPluginFactory>,
    exit: Option<unsafe extern "system" fn() -> bool>,
    _lib: libloading::Library,
}

impl Drop for Lib {
    fn drop(&mut self) {
        if let Some(e) = self.exit {
            unsafe { e() };
        }
    }
}

/// A bundle's folder for this machine and its library's extension: Contents/x86_64-linux
/// with .so (Linux), Contents\x86_64-win with .vst3 (Windows).
#[cfg(unix)]
const BUNDLE: (&str, &str) = ("linux", "so");
#[cfg(windows)]
const BUNDLE: (&str, &str) = ("win", "vst3");

/// The library in a VST3 bundle (Contents/x86_64-linux/*.so, Contents\x86_64-win\*.vst3),
/// or the file itself.
fn library_of(path: &str) -> Result<std::path::PathBuf> {
    let p = std::path::Path::new(path);
    if p.is_file() {
        return Ok(p.to_path_buf());
    }
    let (os, ext) = BUNDLE;
    let dir = p.join("Contents").join(format!("{}-{os}", std::env::consts::ARCH));
    let stem = p.file_stem().map(|s| s.to_string_lossy().into_owned()).unwrap_or_default();
    let named = dir.join(format!("{stem}.{ext}"));
    if named.exists() {
        return Ok(named);
    }
    std::fs::read_dir(&dir).ok().and_then(|rd| rd.flatten().map(|e| e.path()).find(|f| f.extension().is_some_and(|x| x == ext))).ok_or_else(|| anyhow!(tx!("its bundle has no library for this machine ({dir})", dir = dir.display())))
}

/// The library opened and started: ModuleEntry with its handle (Linux), InitDll (Windows);
/// what ends it, ModuleExit or ExitDll.
#[cfg(unix)]
fn opened(so: &std::path::Path) -> Result<(libloading::Library, Option<unsafe extern "system" fn() -> bool>)> {
    let unix = unsafe { libloading::os::unix::Library::new(so) }.map_err(|e| anyhow!(tx!("couldn't open it: {e}")))?;
    let raw = unix.into_raw();
    let lib: libloading::Library = unsafe { libloading::os::unix::Library::from_raw(raw) }.into();
    unsafe {
        if let Ok(entry) = lib.get::<unsafe extern "system" fn(*mut c_void) -> bool>(b"ModuleEntry\0") {
            ensure!(entry(raw), tx!("it wouldn't start (ModuleEntry failed)"));
        }
    }
    let exit = unsafe { lib.get::<unsafe extern "system" fn() -> bool>(b"ModuleExit\0").ok().map(|s| *s) };
    Ok((lib, exit))
}

#[cfg(windows)]
fn opened(dll: &std::path::Path) -> Result<(libloading::Library, Option<unsafe extern "system" fn() -> bool>)> {
    let lib = unsafe { libloading::Library::new(dll) }.map_err(|e| anyhow!(tx!("couldn't open it: {e}")))?;
    unsafe {
        if let Ok(init) = lib.get::<unsafe extern "system" fn() -> bool>(b"InitDll\0") {
            ensure!(init(), tx!("it wouldn't start (InitDll failed)"));
        }
    }
    let exit = unsafe { lib.get::<unsafe extern "system" fn() -> bool>(b"ExitDll\0").ok().map(|s| *s) };
    Ok((lib, exit))
}

fn open(path: &str) -> Result<Lib> {
    let (lib, exit) = opened(&library_of(path)?)?;
    let get = unsafe { lib.get::<unsafe extern "system" fn() -> *mut IPluginFactory>(b"GetPluginFactory\0") }.map_err(|_| anyhow!(tx!("it isn't a VST3 plugin (no GetPluginFactory)")))?;
    let factory = unsafe { ComPtr::from_raw(get()) }.ok_or_else(|| anyhow!(tx!("it gave no plugin factory")))?;
    Ok(Lib { factory, exit, _lib: lib })
}

/// The kind of window an editor goes in here: an X11 window (Linux), an HWND (Windows).
#[cfg(unix)]
const PLATFORM: FIDString = kPlatformTypeX11EmbedWindowID;
#[cfg(windows)]
const PLATFORM: FIDString = kPlatformTypeHWND;
#[cfg(unix)]
const PLATFORM_KIND: &str = "an X11 window";
#[cfg(windows)]
const PLATFORM_KIND: &str = "a Windows window";

/// A factory's audio modules: (cid, name, vendor, sub-categories, version).
fn modules(lib: &Lib) -> Vec<(TUID, String, String, String, String)> {
    let f = &lib.factory;
    let mut vendor = String::new();
    unsafe {
        let mut fi: PFactoryInfo = std::mem::zeroed();
        if f.getFactoryInfo(&mut fi) == kResultOk {
            vendor = chars(&fi.vendor);
        }
    }
    let f2 = f.cast::<IPluginFactory2>();
    let mut out = Vec::new();
    for i in 0..unsafe { f.countClasses() } {
        let mut ci: PClassInfo = unsafe { std::mem::zeroed() };
        if unsafe { f.getClassInfo(i, &mut ci) } != kResultOk || chars(&ci.category) != "Audio Module Class" {
            continue;
        }
        let (mut v, mut subs, mut ver) = (vendor.clone(), String::new(), String::new());
        if let Some(f2) = &f2 {
            let mut c2: PClassInfo2 = unsafe { std::mem::zeroed() };
            if unsafe { f2.getClassInfo2(i, &mut c2) } == kResultOk {
                if !chars(&c2.vendor).is_empty() {
                    v = chars(&c2.vendor);
                }
                subs = chars(&c2.subCategories);
                ver = chars(&c2.version);
            }
        }
        out.push((ci.cid, chars(&ci.name), v, subs, ver));
    }
    out
}

fn create<I: Interface>(lib: &Lib, cid: &TUID) -> Option<ComPtr<I>> {
    let mut obj: *mut c_void = ptr::null_mut();
    let r = unsafe { lib.factory.createInstance(cid.as_ptr() as FIDString, I::IID.as_ptr() as FIDString, &mut obj) };
    if r != kResultOk || obj.is_null() {
        return None;
    }
    unsafe { ComPtr::from_raw(obj as *mut I) }
}

// ---- A plugin. ----

pub struct Instance {
    component: ComPtr<IComponent>,
    processor: ComPtr<IAudioProcessor>,
    controller: Option<ComPtr<IEditController>>,
    /// Its controller a class of its own (initialized and terminated apart).
    apart: bool,
    /// Settings listed: (id, steps).
    params: Vec<(ParamID, int32)>,
    /// Audio buses: channels, and whether each is a main one.
    ins: Vec<(i32, bool)>,
    outs: Vec<(i32, bool)>,
    active: bool,
    max_frames: usize,
    sample_rate: f64,
    _host: ComWrapper<HostApp>,
    /// Edits made in its own window.
    pub handler: ComWrapper<Handler>,
    view: Option<ComPtr<IPlugView>>,
    frame: Option<ComWrapper<Frame>>,
    /// Edits made in its window, for its processor at the next block (normalized).
    pending: Vec<(ParamID, f64)>,
    _lib: Rc<Lib>,
}

fn buses(c: &ComPtr<IComponent>, dir: BusDirection) -> Vec<(i32, bool)> {
    (0..unsafe { c.getBusCount(MediaTypes_::kAudio as MediaType, dir) })
        .map(|i| {
            let mut b: BusInfo = unsafe { std::mem::zeroed() };
            unsafe { c.getBusInfo(MediaTypes_::kAudio as MediaType, dir, i, &mut b) };
            (b.channelCount, b.busType == BusTypes_::kMain as BusType)
        })
        .collect()
}

fn arrangement(ch: i32) -> SpeakerArrangement {
    match ch {
        1 => SpeakerArr::kMono,
        2 => SpeakerArr::kStereo,
        n => (1u64 << n.clamp(0, 63)) - 1,
    }
}

impl Instance {
    fn create(lib: Rc<Lib>, cid: &TUID) -> Result<Instance> {
        let host = ComWrapper::new(HostApp);
        let host_ptr = host.to_com_ptr::<FUnknown>().ok_or_else(|| anyhow!("no host object"))?;  // not text
        let component: ComPtr<IComponent> = create(&lib, cid).ok_or_else(|| anyhow!(tx!("it wouldn't make its component")))?;
        ensure!(unsafe { component.initialize(host_ptr.as_ptr()) } == kResultOk, tx!("its component wouldn't start"));
        let processor = component.cast::<IAudioProcessor>().ok_or_else(|| anyhow!(tx!("its component doesn't process audio")))?;
        let (controller, apart) = match component.cast::<IEditController>() {
            Some(c) => (Some(c), false),
            None => {
                let mut ccid: TUID = [0; 16];
                let c = (unsafe { component.getControllerClassId(&mut ccid) } == kResultOk).then(|| create::<IEditController>(&lib, &ccid)).flatten();
                if let Some(c) = &c {
                    unsafe { c.initialize(host_ptr.as_ptr()) };
                    // Its two halves told of each other.
                    if let (Some(a), Some(b)) = (component.cast::<IConnectionPoint>(), c.cast::<IConnectionPoint>()) {
                        unsafe {
                            a.connect(b.as_ptr());
                            b.connect(a.as_ptr());
                        }
                    }
                }
                (c, true)
            }
        };
        let handler = ComWrapper::new(Handler::default());
        let mut params = Vec::new();
        if let Some(c) = &controller {
            if let Some(h) = handler.to_com_ptr::<IComponentHandler>() {
                unsafe { c.setComponentHandler(h.as_ptr()) };
            }
            // The component's state given to the controller, so it starts the same.
            let m = mem(&[]);
            if let Some(s) = m.to_com_ptr::<IBStream>()
                && unsafe { component.getState(s.as_ptr()) } == kResultOk
            {
                m.pos.set(0);
                unsafe { c.setComponentState(s.as_ptr()) };
            }
            for i in 0..unsafe { c.getParameterCount() } {
                let mut pi: ParameterInfo = unsafe { std::mem::zeroed() };
                if unsafe { c.getParameterInfo(i, &mut pi) } != kResultOk {
                    continue;
                }
                use ParameterInfo_::ParameterFlags_ as F;
                if pi.flags & (F::kIsReadOnly | F::kIsHidden | F::kIsProgramChange) as i32 != 0 {
                    continue;
                }
                params.push((pi.id, pi.stepCount));
            }
        }
        let (ins, outs) = (buses(&component, BusDirections_::kInput as BusDirection), buses(&component, BusDirections_::kOutput as BusDirection));
        Ok(Instance { component, processor, controller, apart, params, ins, outs, active: false, max_frames: 4096, sample_rate: 48000.0, _host: host, handler, view: None, frame: None, pending: Vec::new(), _lib: lib })
    }

    fn activate(&mut self, sample_rate: f64, max_frames: usize) -> Result<()> {
        self.max_frames = max_frames;
        self.sample_rate = sample_rate;
        let (a, m) = (MediaTypes_::kAudio as MediaType, &self.component);
        for (dir, list) in [(BusDirections_::kInput as BusDirection, &self.ins), (BusDirections_::kOutput as BusDirection, &self.outs)] {
            for (i, (_, main)) in list.iter().enumerate() {
                unsafe { m.activateBus(a, dir, i as i32, *main as TBool) };
            }
        }
        let mut ia: Vec<SpeakerArrangement> = self.ins.iter().map(|b| arrangement(b.0)).collect();
        let mut oa: Vec<SpeakerArrangement> = self.outs.iter().map(|b| arrangement(b.0)).collect();
        unsafe { self.processor.setBusArrangements(ia.as_mut_ptr(), ia.len() as i32, oa.as_mut_ptr(), oa.len() as i32) };
        ensure!(unsafe { self.processor.canProcessSampleSize(SymbolicSampleSizes_::kSample32 as i32) } == kResultOk, tx!("it can't take 32-bit samples"));
        let mut setup = ProcessSetup { processMode: ProcessModes_::kRealtime as i32, symbolicSampleSize: SymbolicSampleSizes_::kSample32 as i32, maxSamplesPerBlock: max_frames as i32, sampleRate: sample_rate };
        ensure!(unsafe { self.processor.setupProcessing(&mut setup) } == kResultOk, tx!("it wouldn't set up for {sample_rate} Hz"));
        ensure!(unsafe { self.component.setActive(1) } == kResultOk, tx!("it wouldn't activate"));
        unsafe { self.processor.setProcessing(1) };
        self.active = true;
        Ok(())
    }

    /// The plugin `id` (its class id, hex) in the VST3 bundle `path`, activated.
    pub fn load(path: &str, id: &str, sample_rate: f64, max_frames: usize) -> Result<Instance> {
        let cid = unhex(id).ok_or_else(|| anyhow!(tx!("{id:?} isn't a VST3 class id")))?;
        let mut i = Instance::create(Rc::new(open(path)?), &cid)?;
        i.activate(sample_rate, max_frames)?;
        Ok(i)
    }

    fn plain(&self, id: ParamID, n: f64) -> f64 {
        self.controller.as_ref().map_or(n, |c| unsafe { c.normalizedParamToPlain(id, n) })
    }

    fn normalized(&self, id: ParamID, v: f64) -> f64 {
        self.controller.as_ref().map_or(v, |c| unsafe { c.plainParamToNormalized(id, v) }).clamp(0.0, 1.0)
    }
}

impl Drop for Instance {
    fn drop(&mut self) {
        crate::Hosted::gui_close(self);
        unsafe {
            if self.active {
                self.processor.setProcessing(0);
                self.component.setActive(0);
            }
            if let Some(c) = &self.controller {
                c.setComponentHandler(ptr::null_mut());
                if self.apart {
                    if let (Some(a), Some(b)) = (self.component.cast::<IConnectionPoint>(), c.cast::<IConnectionPoint>()) {
                        a.disconnect(b.as_ptr());
                        b.disconnect(a.as_ptr());
                    }
                    c.terminate();
                }
            }
            self.component.terminate();
        }
    }
}

impl crate::Hosted for Instance {
    fn values(&mut self) -> Vec<f32> {
        self.params.iter().map(|(id, _)| self.controller.as_ref().map_or(0.0, |c| self.plain(*id, unsafe { c.getParamNormalized(*id) })) as f32).collect()
    }

    fn latency(&mut self) -> usize {
        unsafe { self.processor.getLatencySamples() as usize }
    }

    fn channels(&self) -> (usize, usize) {
        let main = |b: &[(i32, bool)]| b.iter().find(|x| x.1).map_or(0, |x| x.0 as usize);
        (main(&self.ins), main(&self.outs))
    }

    fn process(&mut self, audio: &mut [Vec<f32>], frames: usize, changes: &[(u32, f32)]) {
        let queues: Vec<ComWrapper<Queue>> = changes
            .iter()
            .filter_map(|(i, v)| {
                let (id, _) = *self.params.get(*i as usize)?;
                let n = self.normalized(id, *v as f64);
                if let Some(c) = &self.controller {
                    unsafe { c.setParamNormalized(id, n) };
                }
                Some(ComWrapper::new(Queue { id, points: RefCell::new(vec![(0, n)]) }))
            })
            .collect();
        let mut queues = queues;
        for (id, n) in std::mem::take(&mut self.pending) {
            match queues.iter().position(|q| q.id == id) {
                Some(k) => queues[k].points.borrow_mut().push((0, n)),
                None => queues.push(ComWrapper::new(Queue { id, points: RefCell::new(vec![(0, n)]) })),
            }
        }
        let changes = ComWrapper::new(Changes { queues });
        let cptr = changes.to_com_ptr::<IParameterChanges>();
        let (mi, mo) = (self.ins.iter().position(|b| b.1), self.outs.iter().position(|b| b.1));
        let mut in_store: Vec<Vec<Vec<f32>>> = self.ins.iter().map(|b| vec![vec![0.0; frames]; b.0.max(0) as usize]).collect();
        let mut out_store: Vec<Vec<Vec<f32>>> = self.outs.iter().map(|b| vec![vec![0.0; frames]; b.0.max(0) as usize]).collect();
        let mut in_ptrs: Vec<Vec<*mut f32>> =
            in_store.iter_mut().enumerate().map(|(k, chans)| if Some(k) == mi { audio.iter_mut().map(|c| c.as_mut_ptr()).collect() } else { chans.iter_mut().map(|c| c.as_mut_ptr()).collect() }).collect();
        let mut out_ptrs: Vec<Vec<*mut f32>> = out_store.iter_mut().map(|chans| chans.iter_mut().map(|c| c.as_mut_ptr()).collect()).collect();
        let mut inputs: Vec<AudioBusBuffers> =
            in_ptrs.iter_mut().map(|p| AudioBusBuffers { numChannels: p.len() as i32, silenceFlags: 0, __field0: AudioBusBuffers__type0 { channelBuffers32: p.as_mut_ptr() } }).collect();
        let mut outputs: Vec<AudioBusBuffers> =
            out_ptrs.iter_mut().map(|p| AudioBusBuffers { numChannels: p.len() as i32, silenceFlags: 0, __field0: AudioBusBuffers__type0 { channelBuffers32: p.as_mut_ptr() } }).collect();
        let mut data = ProcessData {
            processMode: ProcessModes_::kRealtime as i32,
            symbolicSampleSize: SymbolicSampleSizes_::kSample32 as i32,
            numSamples: frames as i32,
            numInputs: inputs.len() as i32,
            numOutputs: outputs.len() as i32,
            inputs: inputs.as_mut_ptr(),
            outputs: outputs.as_mut_ptr(),
            inputParameterChanges: cptr.as_ref().map_or(ptr::null_mut(), |p| p.as_ptr()),
            outputParameterChanges: ptr::null_mut(),
            inputEvents: ptr::null_mut(),
            outputEvents: ptr::null_mut(),
            processContext: ptr::null_mut(),
        };
        unsafe { self.processor.process(&mut data) };
        if let Some(main) = mo.and_then(|k| out_store.get(k)) {
            for (a, o) in audio.iter_mut().zip(main) {
                a[..frames].copy_from_slice(&o[..frames]);
            }
        }
    }

    fn gui_open(&mut self, parent: u32) -> Result<(u32, u32, bool)> {
        let c = self.controller.as_ref().ok_or_else(|| anyhow!(tx!("it has no editor")))?;
        let v = unsafe { c.createView(c"editor".as_ptr()) };
        let view = unsafe { ComPtr::from_raw(v) }.ok_or_else(|| anyhow!(tx!("it has no window of its own")))?;
        ensure!(unsafe { view.isPlatformTypeSupported(PLATFORM) } == kResultTrue, tx!("its window doesn't go in {kind}", kind = PLATFORM_KIND));
        let frame = ComWrapper::new(Frame::default());
        if let Some(f) = frame.to_com_ptr::<IPlugFrame>() {
            unsafe { view.setFrame(f.as_ptr()) };
        }
        ensure!(unsafe { view.attached(parent as usize as *mut c_void, PLATFORM) } == kResultOk, tx!("it wouldn't go in its window"));
        let mut r = ViewRect { left: 0, top: 0, right: 0, bottom: 0 };
        unsafe { view.getSize(&mut r) };
        let resizable = unsafe { view.canResize() } == kResultTrue;
        self.view = Some(view);
        self.frame = Some(frame);
        Ok(((r.right - r.left).max(64) as u32, (r.bottom - r.top).max(48) as u32, resizable))
    }

    fn gui_close(&mut self) {
        if let Some(view) = self.view.take() {
            unsafe {
                view.removed();
                view.setFrame(ptr::null_mut());
            }
        }
        self.frame = None;
    }

    fn gui_resize(&mut self, w: u32, h: u32) -> Option<(u32, u32)> {
        let view = self.view.as_ref()?;
        let mut r = ViewRect { left: 0, top: 0, right: w as i32, bottom: h as i32 };
        unsafe {
            view.checkSizeConstraint(&mut r);
            view.onSize(&mut r);
        }
        Some(((r.right - r.left).max(1) as u32, (r.bottom - r.top).max(1) as u32))
    }

    fn gui_waits(&self) -> (Vec<RawFd>, Option<Instant>) {
        match &self.frame {
            Some(f) => (f.fds.borrow().iter().map(|x| x.1).collect(), f.timers.borrow().iter().map(|t| t.2).min()),
            None => (Vec::new(), None),
        }
    }

    fn gui_idle(&mut self, ready: &[RawFd]) {
        let Some(f) = &self.frame else { return };
        let fds: Vec<(ComPtr<IEventHandler>, RawFd)> = f.fds.borrow().iter().filter(|x| ready.contains(&x.1)).cloned().collect();
        for (h, fd) in fds {
            unsafe { h.onFDIsSet(fd) };
        }
        let now = Instant::now();
        let due: Vec<ComPtr<ITimerHandler>> = {
            let mut t = f.timers.borrow_mut();
            let mut due = Vec::new();
            for x in t.iter_mut() {
                if x.2 <= now {
                    due.push(x.0.clone());
                    x.2 = now + Duration::from_millis(x.1);
                }
            }
            due
        };
        for h in due {
            unsafe { h.onTimer() };
        }
    }

    fn take_events(&mut self) -> Vec<crate::HostEvent> {
        let mut out = Vec::new();
        let edits: Vec<(u8, u32, f64)> = std::mem::take(&mut *self.handler.edits.borrow_mut());
        for (kind, id, n) in edits {
            let Some(i) = self.params.iter().position(|p| p.0 == id) else { continue };
            match kind {
                0 => out.push(crate::HostEvent::Begin(i)),
                2 => out.push(crate::HostEvent::End(i)),
                _ => {
                    self.pending.push((id, n));
                    out.push(crate::HostEvent::Edit(i, self.plain(id, n) as f32));
                }
            }
        }
        let flags = self.handler.restart.replace(0);
        if flags & (RestartFlags_::kParamValuesChanged | RestartFlags_::kReloadComponent) as i32 != 0 {
            out.push(crate::HostEvent::Dirty);
        }
        if let Some(f) = &self.frame
            && let Some((w, h)) = f.resize.take()
        {
            out.push(crate::HostEvent::Resize(w, h));
        }
        out
    }

    fn reset(&mut self) {
        if self.active {
            unsafe {
                self.processor.setProcessing(0);
                self.component.setActive(0);
                self.component.setActive(1);
                self.processor.setProcessing(1);
            }
        }
    }

    fn state(&mut self) -> Result<Vec<u8>> {
        let (a, b) = (mem(&[]), mem(&[]));
        if let Some(s) = a.to_com_ptr::<IBStream>() {
            unsafe { self.component.getState(s.as_ptr()) };
        }
        if let (Some(c), Some(s)) = (&self.controller, b.to_com_ptr::<IBStream>()) {
            unsafe { c.getState(s.as_ptr()) };
        }
        let (a, b) = (a.data.borrow().clone(), b.data.borrow().clone());
        let mut out = b"EBV3".to_vec();
        out.extend_from_slice(&(a.len() as u32).to_le_bytes());
        out.extend_from_slice(&a);
        out.extend_from_slice(&b);
        Ok(out)
    }

    fn set_state(&mut self, state: &[u8]) -> Result<()> {
        if state.is_empty() {
            return Ok(());
        }
        ensure!(state.len() >= 8 && &state[..4] == b"EBV3", tx!("not a VST3 state kept by editbrain"));
        let n = u32::from_le_bytes(state[4..8].try_into().unwrap()) as usize;
        ensure!(state.len() >= 8 + n, tx!("a VST3 state cut short"));
        let (comp, ctrl) = (&state[8..8 + n], &state[8 + n..]);
        let a = mem(comp);
        let s = a.to_com_ptr::<IBStream>().ok_or_else(|| anyhow!("no stream"))?;  // not text
        ensure!(unsafe { self.component.setState(s.as_ptr()) } == kResultOk, tx!("it refused the state kept with it"));
        if let Some(c) = &self.controller {
            a.pos.set(0);
            unsafe { c.setComponentState(s.as_ptr()) };
            if !ctrl.is_empty() {
                let b = mem(ctrl);
                if let Some(s2) = b.to_com_ptr::<IBStream>() {
                    unsafe { c.setState(s2.as_ptr()) };
                }
            }
        }
        Ok(())
    }
}

/// The audio modules in the VST3 bundle `path`, as the catalog keeps them.
pub fn probe(path: &str) -> Result<Vec<Json>> {
    // The library opened once for them all (LSP's has 190).
    let lib = Rc::new(open(path)?);
    let mods = modules(&lib);
    if mods.is_empty() {
        bail!(tx!("it has no audio modules"));
    }
    let mut out = Vec::new();
    for (cid, name, vendor, subs, version) in mods {
        let words: Vec<String> = subs.split('|').map(|w| w.trim().to_string()).collect();
        if words.iter().any(|w| w == "Instrument") && !words.iter().any(|w| w == "Fx") {
            continue;
        }
        let mut inst = Instance::create(lib.clone(), &cid)?;
        let mut params = Vec::new();
        if let Some(c) = inst.controller.clone() {
            for i in 0..unsafe { c.getParameterCount() } {
                let mut pi: ParameterInfo = unsafe { std::mem::zeroed() };
                if unsafe { c.getParameterInfo(i, &mut pi) } != kResultOk || !inst.params.iter().any(|p| p.0 == pi.id) {
                    continue;
                }
                let (lo, hi) = (inst.plain(pi.id, 0.0), inst.plain(pi.id, 1.0));
                let list = pi.flags & ParameterInfo_::ParameterFlags_::kIsList as i32 != 0;
                let choices: Vec<String> = if list && pi.stepCount > 0 && pi.stepCount <= 24 && lo == 0.0 && hi == pi.stepCount as f64 {
                    (0..=pi.stepCount)
                        .map(|k| {
                            let mut s: String128 = [0; 128];
                            unsafe { c.getParamStringByValue(pi.id, k as f64 / pi.stepCount as f64, &mut s) };
                            wide(&s)
                        })
                        .collect()
                } else {
                    Vec::new()
                };
                // Its unit names what the plugin shows, not always its plain value: a gain
                // shown in dB may run 0 to 1000 as a multiplier (LSP's). A dB unit over a
                // range that can't be decibels isn't given.
                let mut unit = wide(&pi.units);
                if unit.trim().eq_ignore_ascii_case("db") && lo >= 0.0 && hi > 60.0 {
                    unit.clear();
                }
                params.push(json!({
                    "id": format!("p{}", pi.id), "name": wide(&pi.title), "min": lo, "max": hi,
                    "default": inst.plain(pi.id, pi.defaultNormalizedValue), "stepped": pi.stepCount > 0,
                    "unit": unit, "choices": choices,
                }));
            }
        }
        let (ins, outs) = crate::Hosted::channels(&inst);
        let latency = if inst.activate(48000.0, 4096).is_ok() { crate::Hosted::latency(&mut inst) } else { 0 };
        // A window of its own: an edit controller has one as a rule; making its view to
        // be sure costs a second a plugin (its graphics loaded), so the window says when
        // it can't open.
        let gui = inst.controller.is_some();
        out.push(json!({
            "format": "vst3", "path": path, "id": hex(&cid), "name": name, "vendor": vendor, "version": version,
            "category": crate::category(&words), "inputs": ins, "outputs": outs,
            "params": params, "latency": latency, "gui": gui,
        }));
    }
    Ok(out)
}
