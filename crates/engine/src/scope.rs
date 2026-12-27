//! Scopes of the record monitor's picture: waveform, RGB parade, vectorscope and
//! histogram, each presented into a window a client gives (SetScopes), as the monitors
//! are. The monitor's render thread samples its canvas after a composite (at most 30
//! times a second, a copy of at most 480x270 read back without waiting: `Sampler`);
//! this thread works out the scopes (FilmCraft's `scopes` crate) and draws them on the
//! CPU, putting each into its window as a plain X image (no GPU: see `Pane`). On macOS,
//! where one process can't draw into another's window, each goes into a shared surface a
//! viewer in the client shows (`run`'s macOS arm; docs/shared-display.md, Scopes).
// Drawn into windows on X11 and Windows; unused elsewhere.
#![cfg_attr(not(any(unix, windows)), allow(dead_code, unused_imports))]

use text::tx;
use std::sync::mpsc::{Receiver, RecvTimeoutError, Sender};
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant};

use anyhow::{Result, bail};
use compositor::Compositor;
use scopes::{Params, Signal, WaveformType};
#[cfg(all(unix, not(target_os = "macos")))]
use x11rb::xcb_ffi::XCBConnection;

/// A window's size, or why it cannot be had (it is gone).
#[cfg(all(unix, not(target_os = "macos")))]
fn client_size(conn: &XCBConnection, window: u32) -> Result<(u32, u32)> {
    use x11rb::protocol::xproto::ConnectionExt;
    let g = conn.get_geometry(window)?.reply().map_err(|e| match e {
        x11rb::errors::ReplyError::X11Error(x) => anyhow::anyhow!(tx!("it is gone ({error_kind:?})", error_kind = x.error_kind)),
        e => anyhow::anyhow!(tx!("the display did not answer: {e}")),
    })?;
    Ok((g.width as u32, g.height as u32))
}

/// Most samples a scope is worked out from (a 1080p canvas every 4th pixel).
const MAX: (u32, u32) = (scopes::MAX_W as u32, scopes::MAX_H as u32);
/// Least time between samples (about 30 a second), short of a 30 Hz refresh: a sample is
/// taken on a render pass, and at 30 Hz passes came 33.3 ms apart give or take, so with 33
/// ms half of them fell just short and waited a whole refresh more: 19 samples a second, not
/// 25 (a 30 Hz screen). At 60 Hz it is every second pass either way.
const EVERY: Duration = Duration::from_millis(29);
/// How often a window's size is asked of X (each asking a round trip).
#[cfg(not(target_os = "macos"))]
const SIZES_EVERY: Duration = Duration::from_millis(200);

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Kind {
    Waveform,
    Parade,
    Vectorscope,
    Histogram,
}

impl Kind {
    pub const ALL: [Kind; 4] = [Kind::Waveform, Kind::Parade, Kind::Vectorscope, Kind::Histogram];

    pub fn name(self) -> &'static str {
        match self {
            Kind::Waveform => "waveform",
            Kind::Parade => "parade",
            Kind::Vectorscope => "vectorscope",
            Kind::Histogram => "histogram",
        }
    }

    pub fn parse(s: &str) -> Result<Kind> {
        match Kind::ALL.into_iter().find(|k| k.name() == s) {
            Some(k) => Ok(k),
            None => bail!(tx!("no scope {s:?}: {scopes}", scopes = Kind::ALL.map(Kind::name).join(", "))),
        }
    }
}

/// A sample of the canvas: R'G'B' per pixel, row by row.
pub struct Frame {
    pub size: (u32, u32),
    pub rgb: Vec<[f32; 3]>,
}

pub enum ScopeMsg {
    /// Draw scopes into these windows (by X11 id, or HWND on Windows, which fits in 32
    /// bits) from now on; none lets go of all.
    /// Windows let go of may be destroyed as soon as it is answered.
    Windows { windows: Vec<(u32, Kind)>, reply: Sender<Result<()>> },
    Frame(Frame),
}

/// What the scopes thread says, for status.
#[derive(Clone, Debug, Default)]
pub struct ScopeStatus {
    /// Samples worked out and drawn.
    pub frames: u64,
    pub windows: Vec<(u32, Kind)>,
    /// The longest a sample took to work out and draw into every window, in
    /// microseconds; not the first after a change of windows, which makes them ready.
    pub max_us: u64,
    pub window_lost: Option<String>,
}

/// The render thread's side: a sample of the canvas copied back after a composite, at
/// most every `EVERY`, without waiting for the GPU.
pub struct Sampler {
    sink: Sender<ScopeMsg>,
    target: Option<(wgpu::Texture, wgpu::Buffer, (u32, u32), u32)>,
    mapped: Option<Arc<Mutex<Option<bool>>>>,
    last: Option<Instant>,
    fresh: bool,
    /// An ACES project's picture measured as it is worked on, not as it is shown.
    working: bool,
}

impl Sampler {
    pub fn new(sink: Sender<ScopeMsg>, working: bool) -> Sampler {
        Sampler { sink, target: None, mapped: None, last: None, fresh: true, working }
    }

    /// The same, for a new GPU device.
    pub fn again(self) -> Sampler {
        Sampler::new(self.sink, self.working)
    }

    /// The canvas has a new picture.
    pub fn composited(&mut self) {
        self.fresh = true;
    }

    /// Each pass: send a sample that has come back, and start the next if one is due.
    /// False once the scopes thread has gone.
    pub fn pass(&mut self, comp: &mut Compositor) -> bool {
        // wgpu panics on polling a lost device; the render thread makes a new one and
        // this sampler again (`again`).
        if comp.gpu().lost() {
            return true;
        }
        if let Some(m) = &self.mapped {
            comp.gpu().device.poll(wgpu::PollType::Poll).ok();
            let done = *m.lock().unwrap();
            match done {
                None => return true,
                Some(ok) => {
                    self.mapped = None;
                    if ok && !self.send() {
                        return false;
                    }
                }
            }
        }
        if !self.fresh || self.last.is_some_and(|t| t.elapsed() < EVERY) {
            return true;
        }
        let canvas = comp.canvas_size();
        let scale = (MAX.0 as f64 / canvas.0 as f64).min(MAX.1 as f64 / canvas.1 as f64).min(1.0);
        let size = (((canvas.0 as f64 * scale).round() as u32).max(1), ((canvas.1 as f64 * scale).round() as u32).max(1));
        if self.target.as_ref().is_none_or(|t| t.2 != size) {
            let d = &comp.gpu().device;
            let texture = d.create_texture(&wgpu::TextureDescriptor {
                label: Some("scope sample"),
                size: wgpu::Extent3d { width: size.0, height: size.1, depth_or_array_layers: 1 },
                mip_level_count: 1,
                sample_count: 1,
                dimension: wgpu::TextureDimension::D2,
                format: wgpu::TextureFormat::Rgba16Float,
                usage: wgpu::TextureUsages::RENDER_ATTACHMENT | wgpu::TextureUsages::COPY_SRC,
                view_formats: &[],
            });
            let row = (size.0 * 8).next_multiple_of(wgpu::COPY_BYTES_PER_ROW_ALIGNMENT);
            let buffer = d.create_buffer(&wgpu::BufferDescriptor {
                label: Some("scope sample"),
                size: (row * size.1) as u64,
                usage: wgpu::BufferUsages::COPY_DST | wgpu::BufferUsages::MAP_READ,
                mapped_at_creation: false,
            });
            self.target = Some((texture, buffer, size, row));
        }
        let (texture, buffer, size, row) = self.target.as_ref().unwrap();
        comp.sample_to(texture, !self.working);
        let gpu = comp.gpu();
        let mut enc = gpu.device.create_command_encoder(&wgpu::CommandEncoderDescriptor { label: Some("scope sample") });
        enc.copy_texture_to_buffer(
            wgpu::TexelCopyTextureInfo { texture, mip_level: 0, origin: wgpu::Origin3d::ZERO, aspect: wgpu::TextureAspect::All },
            wgpu::TexelCopyBufferInfo { buffer, layout: wgpu::TexelCopyBufferLayout { offset: 0, bytes_per_row: Some(*row), rows_per_image: Some(size.1) } },
            wgpu::Extent3d { width: size.0, height: size.1, depth_or_array_layers: 1 },
        );
        gpu.queue.submit([enc.finish()]);
        let slot = Arc::new(Mutex::new(None));
        let s = slot.clone();
        buffer.slice(..).map_async(wgpu::MapMode::Read, move |r| *s.lock().unwrap() = Some(r.is_ok()));
        self.mapped = Some(slot);
        self.fresh = false;
        self.last = Some(Instant::now());
        true
    }

    fn send(&mut self) -> bool {
        let Some((_, buffer, size, row)) = &self.target else { return true };
        let rgb = {
            let Ok(data) = buffer.slice(..).get_mapped_range() else { return true };
            let mut rgb = Vec::with_capacity((size.0 * size.1) as usize);
            for r in 0..size.1 as usize {
                for px in data[r * *row as usize..][..size.0 as usize * 8].as_chunks::<8>().0 {
                    let f = |i: usize| compositor::f16_to_f32(u16::from_le_bytes([px[i], px[i + 1]]));
                    rgb.push([f(0), f(2), f(4)]);
                }
            }
            rgb
        };
        buffer.unmap();
        self.sink.send(ScopeMsg::Frame(Frame { size: *size, rgb })).is_ok()
    }
}

/// A window the scopes are drawn into. The scopes are painted on the processor, so they
/// go into their windows as plain X images (PutImage): no swapchain and no GPU device.
/// Four swapchains made and destroyed over and over (the scopes hidden and shown with
/// each tab switch, the Scopes panel opening) had the NVIDIA driver lose this thread's
/// device and the record monitor's within seconds; a window the engine
/// only puts pixels into can be hidden, shown or destroyed under it at no cost.
#[cfg(all(unix, not(target_os = "macos")))]
struct Pane {
    window: u32,
    kind: Kind,
    size: (u32, u32),
    depth: u8,
    gc: u32,
    /// Shared memory the X server reads the pixels from (MIT-SHM), when it can.
    shm: Vec<Shm>,
    /// Whether the display can (local, MIT-SHM, 32-bit pixels least significant first).
    shm_ok: bool,
}

/// A System V shared memory segment attached to this process and to the X server, its
/// pixels put with ShmPutImage: the server reads them in place. Sent down the socket
/// instead, four scopes' 1 MB each, putting them took 5-27 ms of a sample's 15 (m8_scopes).
#[cfg(all(unix, not(target_os = "macos")))]
struct Shm {
    seg: u32,
    ptr: *mut u8,
    len: usize,
    /// Put, the server not yet done reading it (its ShmCompletion not come).
    busy: bool,
}

#[cfg(all(unix, not(target_os = "macos")))]
impl Shm {
    /// A segment of `len` bytes attached to both, or None (a display elsewhere, no
    /// MIT-SHM): then the pixels go down the socket.
    fn new(conn: &XCBConnection, len: usize) -> Option<Shm> {
        use x11rb::connection::Connection;
        use x11rb::protocol::shm::ConnectionExt;
        // SAFETY: plain System V calls; the segment is marked for removal once attached,
        // so it goes when both let go, even if this process is killed.
        unsafe {
            let id = libc::shmget(libc::IPC_PRIVATE, len, libc::IPC_CREAT | 0o600);
            if id < 0 {
                return None;
            }
            let ptr = libc::shmat(id, std::ptr::null(), 0);
            if ptr as isize == -1 {
                libc::shmctl(id, libc::IPC_RMID, std::ptr::null_mut());
                return None;
            }
            let seg = conn.generate_id().ok();
            let ok = seg.is_some_and(|seg| conn.shm_attach(seg, id as u32, true).ok().and_then(|c| c.check().ok()).is_some());
            libc::shmctl(id, libc::IPC_RMID, std::ptr::null_mut());
            if !ok {
                libc::shmdt(ptr);
                return None;
            }
            Some(Shm { seg: seg?, ptr: ptr as *mut u8, len, busy: false })
        }
    }

    /// Let go on the server too (dropped, only here: a connection closed lets go of all).
    fn free(self, conn: &XCBConnection) {
        use x11rb::protocol::shm::ConnectionExt;
        let _ = conn.shm_detach(self.seg).map(|c| c.ignore_error());
    }
}

#[cfg(all(unix, not(target_os = "macos")))]
impl Drop for Shm {
    fn drop(&mut self) {
        // SAFETY: attached by Shm::new, once.
        unsafe {
            libc::shmdt(self.ptr as *const libc::c_void);
        }
    }
}

/// Whether the server takes 32-bit pixels, least significant byte first, at `depth`:
/// what the shared memory is written as.
#[cfg(all(unix, not(target_os = "macos")))]
fn shm_suits(conn: &XCBConnection, depth: u8) -> bool {
    use x11rb::connection::Connection;
    use x11rb::protocol::shm::ConnectionExt;
    use x11rb::protocol::xproto::ImageOrder;
    let setup = conn.setup();
    setup.image_byte_order == ImageOrder::LSB_FIRST
        && setup.pixmap_formats.iter().any(|f| f.depth == depth && f.bits_per_pixel == 32 && f.scanline_pad == 32)
        && conn.shm_query_version().ok().and_then(|c| c.reply().ok()).is_some()
}

#[cfg(all(unix, not(target_os = "macos")))]
fn free_pane(conn: &XCBConnection, p: Pane) {
    use x11rb::protocol::xproto::ConnectionExt;
    let _ = conn.free_gc(p.gc).map(|k| k.ignore_error());
    for s in p.shm {
        s.free(conn);
    }
}

#[cfg(all(unix, not(target_os = "macos")))]
fn open_pane(conn: &XCBConnection, window: u32, kind: Kind) -> Result<Pane> {
    use x11rb::connection::Connection;
    use x11rb::protocol::xproto::{ChangeWindowAttributesAux, ConnectionExt, CreateGCAux, EventMask};
    let g = conn.get_geometry(window)?.reply().map_err(|e| anyhow::anyhow!(tx!("no window {window:#x} on the display: {e}")))?;
    let gc = conn.generate_id()?;
    conn.create_gc(gc, window, &CreateGCAux::new().graphics_exposures(0))?.check()?;
    // Told when it is uncovered (drawn again: nothing may be coming while paused), when
    // its size changes, and when it is destroyed. Only this connection's events.
    conn.change_window_attributes(window, &ChangeWindowAttributesAux::new().event_mask(EventMask::EXPOSURE | EventMask::STRUCTURE_NOTIFY))?.check()?;
    Ok(Pane { window, kind, size: (g.width as u32, g.height as u32), depth: g.depth, gc, shm: Vec::new(), shm_ok: shm_suits(conn, g.depth) })
}

/// `px` (RGBA8, drawn at the pane's size) into its window: B, G, R, A in memory, the
/// server's 32-bit pixels with the least significant byte first (converted if it wants
/// another order). Errors from a window gone meanwhile are dropped: it is found gone by
/// its DestroyNotify or its size.
#[cfg(all(unix, not(target_os = "macos")))]
fn put(conn: &XCBConnection, p: &mut Pane, mut px: Vec<u8>) -> Result<bool> {
    use x11rb::image::{BitsPerPixel, Image, ImageOrder, ScanlinePad};
    use x11rb::protocol::shm::ConnectionExt;
    let (w, h) = p.size;
    let len = w as usize * h as usize * 4;
    if p.shm_ok && px.len() >= len {
        // Two segments, one being read by the server while the next sample is written
        // into the other: the thread never waits for the server (waiting for it took up to
        // 20 ms now and then). Both still being read, this sample goes down the socket.
        if p.shm.is_empty() || p.shm.iter().any(|s| s.len < len) {
            for old in p.shm.drain(..) {
                old.free(conn);
            }
            p.shm = (0..2).filter_map(|_| Shm::new(conn, len)).collect();
            // None to be had (a display on another machine, say): not tried again for
            // every sample. One alone is kept, the socket taking what it can't.
            p.shm_ok = !p.shm.is_empty();
        }
        if let Some(s) = p.shm.iter_mut().find(|s| !s.busy) {
            // SAFETY: the segment is `s.len` >= `len` bytes, and the server is done reading
            // it (its completion came).
            let dst = unsafe { std::slice::from_raw_parts_mut(s.ptr, len) };
            for (d, c) in dst.as_chunks_mut::<4>().0.iter_mut().zip(px[..len].as_chunks::<4>().0) {
                *d = [c[2], c[1], c[0], c[3]];
            }
            conn.shm_put_image(p.window, p.gc, w as u16, h as u16, 0, 0, w as u16, h as u16, 0, 0, p.depth, 2, true, s.seg, 0)?.ignore_error();
            s.busy = true;
            return Ok(true);
        }
    }
    for c in px.as_chunks_mut::<4>().0 {
        c.swap(0, 2);
    }
    let img = Image::new(w as u16, h as u16, ScanlinePad::Pad32, p.depth, BitsPerPixel::B32, ImageOrder::LsbFirst, std::borrow::Cow::Owned(px))?;
    for c in img.put(conn, p.window, p.gc, 0, 0)? {
        c.ignore_error();
    }
    Ok(false)
}

/// The scopes thread: draws each sample that comes into every window it has, the latest
/// only when they come faster than it draws.
#[cfg(all(unix, not(target_os = "macos")))]
pub fn run(rx: Receiver<ScopeMsg>, status: Arc<Mutex<ScopeStatus>>) -> Result<()> {
    use x11rb::connection::Connection;
    use x11rb::protocol::Event;
    let mut conn: Option<XCBConnection> = None;
    let mut panes: Vec<Pane> = Vec::new();
    let mut last: Option<Frame> = None;
    // When the windows' sizes were last asked (besides their ConfigureNotify), and
    // whether the next sample is the first since the windows changed.
    let mut sized: Option<Instant> = None;
    let mut first_since = false;
    loop {
        let first = match rx.recv_timeout(Duration::from_millis(100)) {
            Ok(m) => Some(m),
            Err(RecvTimeoutError::Timeout) => None,
            Err(RecvTimeoutError::Disconnected) => return Ok(()),
        };
        let mut frame = None;
        let mut redraw = false;
        for m in first.into_iter().chain(rx.try_iter().collect::<Vec<_>>()) {
            match m {
                ScopeMsg::Frame(f) => frame = Some(f),
                ScopeMsg::Windows { windows, reply } => {
                    let r = (|| -> Result<()> {
                        let c = match &mut conn {
                            Some(c) => c,
                            None => conn.insert(XCBConnection::connect(None)?.0),
                        };
                        // Let go at once: nothing of the engine's is in a window but its
                        // pixels, so the client may destroy it as soon as it hears.
                        let keep: Vec<u32> = windows.iter().map(|w| w.0).collect();
                        for p in panes.extract_if(.., |p| !keep.contains(&p.window)) {
                            free_pane(c, p);
                        }
                        for &(window, kind) in &windows {
                            match panes.iter_mut().find(|p| p.window == window) {
                                Some(p) => p.kind = kind,
                                None => panes.push(open_pane(c, window, kind)?),
                            }
                        }
                        c.flush()?;
                        Ok(())
                    })();
                    let mut s = status.lock().unwrap();
                    s.windows = panes.iter().map(|p| (p.window, p.kind)).collect();
                    if r.is_ok() {
                        s.window_lost = None;
                    }
                    drop(s);
                    let _ = reply.send(r);
                    redraw = true;
                    sized = None;
                    first_since = true;
                }
            }
        }
        if let Some(f) = frame {
            last = Some(f);
            redraw = true;
        }
        let Some(c) = &conn else { continue };
        let mut gone: Vec<(u32, String)> = Vec::new();
        while let Ok(Some(ev)) = c.poll_for_event() {
            match ev {
                Event::Expose(e) if e.count == 0 && panes.iter().any(|p| p.window == e.window) => redraw = true,
                Event::ShmCompletion(e) => {
                    for s in panes.iter_mut().flat_map(|p| p.shm.iter_mut()).filter(|s| s.seg == e.shmseg) {
                        s.busy = false;
                    }
                }
                Event::ConfigureNotify(e) => {
                    if let Some(p) = panes.iter_mut().find(|p| p.window == e.window) {
                        p.size = (e.width as u32, e.height as u32);
                        redraw = true;
                    }
                }
                Event::DestroyNotify(e) if panes.iter().any(|p| p.window == e.window) => gone.push((e.window, format!("window {:#x}: it was destroyed", e.window))),
                _ => {}
            }
        }
        // The sizes asked now and then too, should an event be missed.
        if sized.is_none_or(|t| t.elapsed() >= SIZES_EVERY) {
            sized = Some(Instant::now());
            for p in &mut panes {
                match client_size(c, p.window) {
                    Ok(size) if size != p.size => {
                        p.size = size;
                        redraw = true;
                    }
                    Ok(_) => {}
                    Err(e) => gone.push((p.window, format!("window {:#x}: {e:#}", p.window))),
                }
            }
        }
        gone.sort();
        gone.dedup_by_key(|g| g.0);
        for (window, why) in gone {
            eprintln!("letting a scope's window go: {why}");
            if let Some(i) = panes.iter().position(|p| p.window == window) {
                free_pane(c, panes.remove(i));
            }
            let mut s = status.lock().unwrap();
            s.window_lost = Some(why);
            s.windows = panes.iter().map(|p| (p.window, p.kind)).collect();
        }
        let (Some(f), true) = (&last, redraw) else { continue };
        if panes.is_empty() {
            continue;
        }
        let t0 = Instant::now();
        let signal = Signal::from_fn(f.size.0 as usize, f.size.1 as usize, |x, y| f.rgb[y * f.size.0 as usize + x]);
        // Every scope drawn at once, each on a thread, then put into its window.
        let images: Vec<Option<Vec<u8>>> = std::thread::scope(|sc| {
            let jobs: Vec<_> = panes
                .iter()
                .map(|p| {
                    let (kind, (w, h), signal) = (p.kind, p.size, &signal);
                    (w > 0 && h > 0).then(|| sc.spawn(move || paint(kind, signal, (w as usize, h as usize))))
                })
                .collect();
            jobs.into_iter().map(|j| j.and_then(|j| j.join().ok())).collect()
        });
        let painted = t0.elapsed();
        let mut shared = false;
        for (p, img) in panes.iter_mut().zip(images) {
            let Some(img) = img else { continue };
            match put(c, p, img) {
                Ok(s) => shared |= s,
                Err(e) => eprintln!("drawing a scope into window {:#x}: {e:#}", p.window),
            }
        }
        if let Err(e) = c.flush() {
            eprintln!("the scopes' display connection failed: {e}");
            conn = None;
            panes.clear();
            let mut s = status.lock().unwrap();
            s.windows.clear();
            s.window_lost = Some(format!("the display connection failed: {e}"));
            continue;
        }
        if t0.elapsed() > Duration::from_millis(15) {
            eprintln!(
                "slow scopes: sample {} took {:.1} ms ({:.1} drawing, {:.1} putting into the windows{})",
                status.lock().unwrap().frames,
                t0.elapsed().as_secs_f64() * 1e3,
                painted.as_secs_f64() * 1e3,
                (t0.elapsed() - painted).as_secs_f64() * 1e3,
                if shared { ", from shared memory" } else { "" }
            );
        }
        let mut s = status.lock().unwrap();
        s.frames += 1;
        if !std::mem::take(&mut first_since) {
            s.max_us = s.max_us.max(t0.elapsed().as_micros() as u64);
        }
    }
}

/// The background, the graticule, and the 0% and 100% lines.
const BACK: [u8; 3] = [14, 14, 16];
const GRID: [u8; 3] = [44, 44, 50];
const LIMIT: [u8; 3] = [90, 90, 100];
/// Waveforms and parades run from -10% to 110%, so what is past black and white shows.
pub const RANGE: (f32, f32) = (-0.1, 1.1);
/// The levels the graticule marks.
pub const LEVELS: [f32; 5] = [0.0, 0.25, 0.5, 0.75, 1.0];

/// Scope `kind` of `s` drawn `size` pixels, RGBA8 row by row from the top.
pub fn paint(kind: Kind, s: &Signal, (w, h): (usize, usize)) -> Vec<u8> {
    let mut out: Vec<u8> = std::iter::repeat_n([BACK[0], BACK[1], BACK[2], 255], w * h).flatten().collect();
    if w < 8 || h < 8 || s.is_empty() {
        return out;
    }
    let mut put = |x: usize, y: usize, c: [u8; 3]| {
        if x < w && y < h {
            out[(y * w + x) * 4..][..3].copy_from_slice(&c);
        }
    };
    match kind {
        Kind::Waveform | Kind::Parade => {
            // Rows of the window from the top: row r shows level RANGE.1 at 0 and RANGE.0 at h - 1.
            let y_of = |v: f32| ((RANGE.1 - v) / (RANGE.1 - RANGE.0) * (h - 1) as f32).round() as usize;
            let p = Params { clamp: false, rows: h, ..Params::default() };
            let colours: &[[f32; 3]] = if kind == Kind::Waveform { &[[0.55, 0.95, 0.6]] } else { &[[1.0, 0.3, 0.3], [0.3, 1.0, 0.35], [0.4, 0.55, 1.0]] };
            let panels = colours.len();
            let gap = if panels > 1 { 6 } else { 0 };
            // Narrower than its gaps (the subtraction went round to a panel of 2^64
            // columns, and the thread never came back): nothing to draw.
            let pw = w.saturating_sub(gap * (panels - 1)) / panels;
            if pw == 0 {
                return out;
            }
            // No more columns than the panel has: a narrow one is worked out from fewer.
            let narrow;
            let s = if pw < s.w {
                narrow = Signal::from_fn(pw, s.h, |x, y| s.rgb[y * s.w + x * s.w / pw]);
                &narrow
            } else {
                s
            };
            let wf = if kind == Kind::Waveform { scopes::waveform(s, WaveformType::Luma, &p) } else { scopes::parade(s, scopes::ParadeType::Rgb, &p) };
            let reference = scopes::paint::waveform_reference(wf.per_column);
            for (k, (trace, col)) in wf.traces.iter().zip(colours).enumerate() {
                let x0 = k * (pw + gap);
                for v in LEVELS {
                    for x in x0..x0 + pw {
                        put(x, y_of(v), if v == 0.0 || v == 1.0 { LIMIT } else { GRID });
                    }
                }
                let (tw, th, img) = scopes::paint::grids(&[(trace, *col)], reference, 1.0);
                for y in 0..th.min(h) {
                    for x in 0..pw {
                        let tx = x * tw / pw;
                        let a = &img[(y * tw + tx) * 4..][..4];
                        if a[3] > 0 {
                            blend(&mut put, x0 + x, y, a);
                        }
                    }
                }
            }
        }
        Kind::Vectorscope => {
            let n = (w.min(h) - 1) | 1;
            let p = Params { clamp: false, vector_size: n, ..Params::default() };
            let v = scopes::vectorscope_yuv(s, &p);
            let (x0, y0) = ((w - n) / 2, (h - n) / 2);
            let c = n as f32 / 2.0;
            // The 75% and 100% circles' worth of targets, the center cross, and the skin-tone line.
            for t in scopes::targets(p.matrix, 0.75).into_iter().chain(scopes::targets(p.matrix, 1.0)) {
                if let Some((tx, ty)) = v.cell(t.cb, t.cr) {
                    for d in -3i64..=3 {
                        for (dx, dy) in [(d, -3), (d, 3), (-3, d), (3, d)] {
                            put((x0 + tx) .wrapping_add_signed(dx as isize), (y0 + ty).wrapping_add_signed(dy as isize), LIMIT);
                        }
                    }
                }
            }
            for i in 0..n {
                put(x0 + i, y0 + n / 2, GRID);
                put(x0 + n / 2, y0 + i, GRID);
            }
            let a = scopes::SKIN_TONE_DEG.to_radians();
            for r in 0..(c as usize) {
                let (dx, dy) = (a.cos() * r as f32, -a.sin() * r as f32);
                put((x0 as f32 + c + dx) as usize, (y0 as f32 + c + dy) as usize, GRID);
            }
            let (_, _, img) = scopes::paint::vectorscope(&v, [0.8, 0.9, 0.8], 1.0, true);
            for y in 0..n {
                for x in 0..n {
                    let a = &img[(y * n + x) * 4..][..4];
                    if a[3] > 0 {
                        blend(&mut put, x0 + x, y0 + y, a);
                    }
                }
            }
        }
        Kind::Histogram => {
            let hist = scopes::histogram(s, &Params { clamp: true, ..Params::default() });
            let top = [&hist.r, &hist.g, &hist.b].iter().flat_map(|b| b.iter()).copied().max().unwrap_or(1).max(1) as f32;
            for v in LEVELS {
                let x = (v * (w - 1) as f32).round() as usize;
                for y in 0..h {
                    put(x, y, if v == 0.0 || v == 1.0 { LIMIT } else { GRID });
                }
            }
            // Each channel's bars, added, square root of the count so small ones show.
            let mut acc = vec![[0u16; 3]; w * h];
            for (ch, bins) in [&hist.r, &hist.g, &hist.b].into_iter().enumerate() {
                for x in 0..w {
                    let k = x * scopes::BINS / w;
                    let tall = ((bins[k] as f32 / top).sqrt() * (h - 1) as f32).round() as usize;
                    for y in h - tall..h {
                        acc[y * w + x][ch] = 200;
                    }
                }
            }
            for (i, a) in acc.iter().enumerate() {
                if a.iter().any(|&c| c > 0) {
                    let c = [a[0].min(255) as u8, a[1].min(255) as u8, a[2].min(255) as u8, 255];
                    blend(&mut put, i % w, i / w, &[c[0] / 4 * 3 + 30, c[1] / 4 * 3 + 30, c[2] / 4 * 3 + 30, 220]);
                }
            }
        }
    }
    out
}

/// A premultiplied color over the background.
fn blend(put: &mut impl FnMut(usize, usize, [u8; 3]), x: usize, y: usize, a: &[u8]) {
    let k = 255 - a[3] as u16;
    put(x, y, std::array::from_fn(|i| (a[i] as u16 + BACK[i] as u16 * k / 255).min(255) as u8));
}

#[cfg(test)]
mod tests {
    use super::*;

    fn at(px: &[u8], w: usize, x: usize, y: usize) -> [u8; 3] {
        let i = (y * w + x) * 4;
        [px[i], px[i + 1], px[i + 2]]
    }

    #[test]
    fn a_grey_puts_one_line_on_the_waveform_at_its_level() {
        let (w, h) = (200, 121);
        let s = Signal::from_fn(64, 36, |_, _| [0.5; 3]);
        let px = paint(Kind::Waveform, &s, (w, h));
        let row = |y: usize| (0..w).filter(|&x| at(&px, w, x, y)[1] > 120).count();
        let y = ((RANGE.1 - 0.5) / (RANGE.1 - RANGE.0) * (h - 1) as f32).round() as usize;
        assert_eq!(row(y), w, "the trace across the whole width at 50%");
        assert!((0..h).filter(|&r| r != y).all(|r| row(r) == 0), "and nowhere else");
    }

    #[test]
    fn a_window_too_narrow_for_its_panels_is_left_blank() {
        let s = Signal::from_fn(64, 36, |_, _| [0.5; 3]);
        for w in 8..16 {
            for kind in [Kind::Waveform, Kind::Parade, Kind::Vectorscope] {
                assert_eq!(paint(kind, &s, (w, 40)).len(), w * 40 * 4);
            }
        }
    }

    #[test]
    fn the_parade_has_three_panels_and_a_red_picture_lights_the_first_high() {
        let (w, h) = (312, 121);
        let s = Signal::from_fn(64, 36, |_, _| [1.0, 0.0, 0.0]);
        let px = paint(Kind::Parade, &s, (w, h));
        let y_of = |v: f32| ((RANGE.1 - v) / (RANGE.1 - RANGE.0) * (h - 1) as f32).round() as usize;
        let pw = (w - 12) / 3;
        assert!(at(&px, w, pw / 2, y_of(1.0))[0] > 150, "red at 100% in the first");
        assert!(at(&px, w, pw + 6 + pw / 2, y_of(0.0))[1] > 150, "green at 0% in the second");
    }

    #[test]
    fn the_vectorscope_puts_grey_at_the_centre_and_a_colour_off_it() {
        let (w, h) = (201, 201);
        let grey = paint(Kind::Vectorscope, &Signal::from_fn(32, 18, |_, _| [0.4; 3]), (w, h));
        assert!(at(&grey, w, 100, 100).iter().all(|&c| c > 100), "gray at the center");
        let red = paint(Kind::Vectorscope, &Signal::from_fn(32, 18, |_, _| [0.8, 0.1, 0.1]), (w, h));
        assert!(at(&red, w, 100, 100).iter().all(|&c| c < 120), "red is not at the center");
    }

    #[test]
    fn the_histogram_rises_where_the_picture_is() {
        let (w, h) = (256, 100);
        let px = paint(Kind::Histogram, &Signal::from_fn(32, 18, |x, _| if x < 16 { [0.2; 3] } else { [0.8; 3] }), (w, h));
        let filled = |x: usize| at(&px, w, x, h - 2).iter().all(|&c| c > 100);
        assert!(filled(51) && filled(204) && !filled(128), "bars at 20% and 80% only");
    }

    #[test]
    fn scopes_parse_by_name() {
        for k in Kind::ALL {
            assert_eq!(Kind::parse(k.name()).unwrap(), k);
        }
        assert!(Kind::parse("rgb").is_err());
    }
}

#[cfg(test)]
mod speed {
    use super::*;

    #[test]
    #[ignore]
    fn how_long_each_takes() {
        let s = Signal::from_fn(480, 270, |x, y| [x as f32 / 480.0, y as f32 / 270.0, ((x * y) % 97) as f32 / 97.0]);
        for (k, size) in [(Kind::Waveform, (400, 241)), (Kind::Parade, (412, 241)), (Kind::Vectorscope, (241, 241)), (Kind::Histogram, (400, 150))] {
            let t = Instant::now();
            for _ in 0..20 {
                std::hint::black_box(paint(k, &s, size));
            }
            eprintln!("{}: {:.2} ms", k.name(), t.elapsed().as_secs_f64() * 1e3 / 20.0);
        }
        let t = Instant::now();
        for _ in 0..20 {
            std::hint::black_box(Signal::from_fn(480, 270, |x, y| [x as f32, y as f32, 0.0]));
        }
        eprintln!("signal: {:.2} ms", t.elapsed().as_secs_f64() * 1e3 / 20.0);
    }
}

/// The scopes thread on Windows: as on X11, each sample worked out and painted on the
/// processor, then put into its window by GDI (platform::window::blit), no GPU. A window
/// owned by another process sends this one no events, so sizes are asked now and then,
/// a window gone is found by its size failing, and the last pictures are put again
/// meanwhile (a window uncovered while paused is drawn again).
#[cfg(windows)]
pub fn run(rx: Receiver<ScopeMsg>, status: Arc<Mutex<ScopeStatus>>) -> Result<()> {
    struct Pane {
        window: u32,
        kind: Kind,
        size: (u32, u32),
        shown: Option<Vec<u8>>,
    }
    const AGAIN_EVERY: Duration = Duration::from_millis(250);
    let mut panes: Vec<Pane> = Vec::new();
    let mut last: Option<Frame> = None;
    let mut sized: Option<Instant> = None;
    let mut again: Option<Instant> = None;
    let mut first_since = false;
    loop {
        let first = match rx.recv_timeout(Duration::from_millis(100)) {
            Ok(m) => Some(m),
            Err(RecvTimeoutError::Timeout) => None,
            Err(RecvTimeoutError::Disconnected) => return Ok(()),
        };
        let mut frame = None;
        let mut redraw = false;
        for m in first.into_iter().chain(rx.try_iter().collect::<Vec<_>>()) {
            match m {
                ScopeMsg::Frame(f) => frame = Some(f),
                ScopeMsg::Windows { windows, reply } => {
                    let r = (|| -> Result<()> {
                        let keep: Vec<u32> = windows.iter().map(|w| w.0).collect();
                        panes.retain(|p| keep.contains(&p.window));
                        for &(window, kind) in &windows {
                            match panes.iter_mut().find(|p| p.window == window) {
                                Some(p) => p.kind = kind,
                                None => {
                                    let size = platform::window::client_size(window as u64).map_err(|e| anyhow::anyhow!(tx!("no window {window:#x}: {e}")))?;
                                    panes.push(Pane { window, kind, size, shown: None });
                                }
                            }
                        }
                        Ok(())
                    })();
                    let mut s = status.lock().unwrap();
                    s.windows = panes.iter().map(|p| (p.window, p.kind)).collect();
                    if r.is_ok() {
                        s.window_lost = None;
                    }
                    drop(s);
                    let _ = reply.send(r);
                    redraw = true;
                    sized = None;
                    first_since = true;
                }
            }
        }
        if let Some(f) = frame {
            last = Some(f);
            redraw = true;
        }
        if sized.is_none_or(|t| t.elapsed() >= SIZES_EVERY) {
            sized = Some(Instant::now());
            let mut gone = Vec::new();
            for p in &mut panes {
                match platform::window::client_size(p.window as u64) {
                    Ok(size) if size != p.size => {
                        p.size = size;
                        p.shown = None;
                        redraw = true;
                    }
                    Ok(_) => {}
                    Err(e) => gone.push((p.window, format!("window {:#x}: it is gone ({e})", p.window))),
                }
            }
            for (window, why) in gone {
                eprintln!("letting a scope's window go: {why}");
                panes.retain(|p| p.window != window);
                let mut s = status.lock().unwrap();
                s.window_lost = Some(why);
                s.windows = panes.iter().map(|p| (p.window, p.kind)).collect();
            }
        }
        let (Some(f), true) = (&last, redraw) else {
            // Nothing new: the pictures put again now and then.
            if again.is_none_or(|t| t.elapsed() >= AGAIN_EVERY) {
                again = Some(Instant::now());
                for p in &panes {
                    if let Some(px) = &p.shown {
                        let _ = platform::window::blit(p.window as u64, p.size, px);
                    }
                }
            }
            continue;
        };
        if panes.is_empty() {
            continue;
        }
        let t0 = Instant::now();
        let signal = Signal::from_fn(f.size.0 as usize, f.size.1 as usize, |x, y| f.rgb[y * f.size.0 as usize + x]);
        let images: Vec<Option<Vec<u8>>> = std::thread::scope(|sc| {
            let jobs: Vec<_> = panes
                .iter()
                .map(|p| {
                    let (kind, (w, h), signal) = (p.kind, p.size, &signal);
                    (w > 0 && h > 0).then(|| sc.spawn(move || paint(kind, signal, (w as usize, h as usize))))
                })
                .collect();
            jobs.into_iter().map(|j| j.and_then(|j| j.join().ok())).collect()
        });
        let painted = t0.elapsed();
        for (p, img) in panes.iter_mut().zip(images) {
            let Some(mut px) = img else { continue };
            for c in px.as_chunks_mut::<4>().0 {
                c.swap(0, 2); // RGBA to GDI's BGRA
            }
            if let Err(e) = platform::window::blit(p.window as u64, p.size, &px) {
                eprintln!("drawing a scope into window {:#x}: {e}", p.window);
            }
            p.shown = Some(px);
        }
        again = Some(Instant::now());
        if t0.elapsed() > Duration::from_millis(15) {
            eprintln!(
                "slow scopes: sample {} took {:.1} ms ({:.1} drawing, {:.1} putting into the windows)",
                status.lock().unwrap().frames,
                t0.elapsed().as_secs_f64() * 1e3,
                painted.as_secs_f64() * 1e3,
                (t0.elapsed() - painted).as_secs_f64() * 1e3
            );
        }
        let mut s = status.lock().unwrap();
        s.frames += 1;
        if !std::mem::take(&mut first_since) {
            s.max_us = s.max_us.max(t0.elapsed().as_micros() as u64);
        }
    }
}

/// macOS: a client's scope viewer (frameshare's Role::Scope), taken by the viewer socket's
/// listener and waiting for the scopes thread: its connection, the id its hello named
/// (SetScopes names a scope's "window" by it), its view's size in pixels and the Mach port
/// its surfaces go to.
#[cfg(target_os = "macos")]
pub struct ScopeViewer {
    pub stream: std::os::unix::net::UnixStream,
    pub window: u32,
    pub size: (u32, u32),
    pub port: frameshare::mach::SendRight,
}

#[cfg(target_os = "macos")]
static VIEWERS: Mutex<Vec<ScopeViewer>> = Mutex::new(Vec::new());

/// A scope viewer said hello: the scopes thread takes it at its next turn (within 100 ms).
#[cfg(target_os = "macos")]
pub fn viewer(v: ScopeViewer) {
    VIEWERS.lock().unwrap().push(v);
}

/// The scopes thread on macOS. A scope named by SetScopes is painted for the viewer whose
/// hello named the same id, into one of a pool of three shared surfaces the viewer shows
/// and gives back, as a monitor's frames are (frameshare; no GPU: the pictures are painted
/// on the processor and written into the surface). A sample that finds no surface free is
/// not painted: the next is.
#[cfg(target_os = "macos")]
pub fn run(rx: Receiver<ScopeMsg>, status: Arc<Mutex<ScopeStatus>>) -> Result<()> {
    use compositor::shared::PlainSurface;
    use frameshare::Msg;
    struct Conn {
        stream: std::os::unix::net::UnixStream,
        from: Receiver<Msg>,
        port: frameshare::mach::SendRight,
        size: (u32, u32),
        generation: u32,
        pool: Vec<PlainSurface>,
        free: Vec<usize>,
        frame: u32,
    }
    impl Conn {
        /// A pool at the view's size, sent to the viewer.
        fn again(&mut self) -> Result<()> {
            let pool = (0..frameshare::POOL).map(|_| PlainSurface::new(self.size)).collect::<Result<Vec<_>>>()?;
            self.generation += 1;
            frameshare::send(&self.stream, &Msg::Pool { generation: self.generation, size: self.size, count: frameshare::POOL, format: frameshare::FORMAT_BGRA8, uuid: [0; 16], kind: frameshare::KIND_IOSURFACE }, None)?;
            for (i, s) in pool.iter().enumerate() {
                let port = frameshare::mach::SendRight::from_raw(s.export()?.into_raw());
                frameshare::mach::send_port(&self.port, self.generation, i as u32, port)?;
                frameshare::send(&self.stream, &Msg::Image { generation: self.generation, index: i as u32, bytes: s.bytes(), handle: 0 }, None)?;
            }
            self.free = (0..pool.len()).collect();
            self.pool = pool;
            Ok(())
        }
    }
    let mut wanted: Vec<(u32, Kind)> = Vec::new();
    let mut conns: std::collections::HashMap<u32, Conn> = std::collections::HashMap::new();
    let mut last: Option<Frame> = None;
    let mut first_since = false;
    loop {
        let first = match rx.recv_timeout(Duration::from_millis(100)) {
            Ok(m) => Some(m),
            Err(RecvTimeoutError::Timeout) => None,
            Err(RecvTimeoutError::Disconnected) => return Ok(()),
        };
        let mut redraw = false;
        for m in first.into_iter().chain(rx.try_iter().collect::<Vec<_>>()) {
            match m {
                ScopeMsg::Frame(f) => {
                    last = Some(f);
                    redraw = true;
                }
                ScopeMsg::Windows { windows, reply } => {
                    wanted = windows;
                    let mut s = status.lock().unwrap();
                    s.windows = wanted.clone();
                    s.window_lost = None;
                    drop(s);
                    let _ = reply.send(Ok(()));
                    redraw = true;
                    first_since = true;
                }
            }
        }
        // Viewers that said hello since the last turn, each read on a thread of its own.
        for v in std::mem::take(&mut *VIEWERS.lock().unwrap()) {
            let (tx, from) = std::sync::mpsc::channel();
            let reader = v.stream.try_clone()?;
            std::thread::Builder::new().name("scope-viewer-in".into()).spawn(move || {
                while let Ok((m, _)) = frameshare::recv(&reader) {
                    if tx.send(m).is_err() {
                        break;
                    }
                }
            })?;
            conns.insert(v.window, Conn { stream: v.stream, from, port: v.port, size: (v.size.0.max(1), v.size.1.max(1)), generation: 0, pool: Vec::new(), free: Vec::new(), frame: 0 });
            redraw = true;
        }
        // What each viewer said: images given back, a new size; one that went is let go.
        let mut gone = Vec::new();
        for (&id, c) in conns.iter_mut() {
            loop {
                match c.from.try_recv() {
                    Ok(Msg::Free { generation, index }) if generation == c.generation && (index as usize) < c.pool.len() => {
                        if !c.free.contains(&(index as usize)) {
                            c.free.push(index as usize);
                        }
                    }
                    Ok(Msg::Size { size }) if size.0 > 0 && size.1 > 0 && size != c.size => {
                        c.size = size;
                        c.pool.clear();
                        redraw = true;
                    }
                    Ok(_) => {}
                    Err(std::sync::mpsc::TryRecvError::Empty) => break,
                    Err(std::sync::mpsc::TryRecvError::Disconnected) => {
                        gone.push(id);
                        break;
                    }
                }
            }
        }
        for id in gone {
            conns.remove(&id);
        }
        let (Some(f), true) = (&last, redraw) else { continue };
        let t0 = Instant::now();
        let signal = Signal::from_fn(f.size.0 as usize, f.size.1 as usize, |x, y| f.rgb[y * f.size.0 as usize + x]);
        let mut drawn = false;
        for &(id, kind) in &wanted {
            let Some(c) = conns.get_mut(&id) else { continue };
            let r = (|| -> Result<()> {
                if c.pool.is_empty() {
                    c.again()?;
                }
                if c.free.is_empty() {
                    return Ok(()); // every surface is with the viewer: this sample is not painted
                }
                let i = c.free.remove(0);
                let mut px = paint(kind, &signal, (c.size.0 as usize, c.size.1 as usize));
                for p in px.as_chunks_mut::<4>().0 {
                    p.swap(0, 2); // RGBA to the surface's BGRA
                }
                c.pool[i].write(&px)?;
                c.frame = c.frame.wrapping_add(1);
                frameshare::send(&c.stream, &Msg::Ready { generation: c.generation, index: i as u32, frame: c.frame, value: 0 }, None)?;
                drawn = true;
                Ok(())
            })();
            if let Err(e) = r {
                eprintln!("letting the scope viewer {id:#x} go: {e:#}");
                status.lock().unwrap().window_lost = Some(format!("scope {id:#x}: {e:#}"));
                conns.remove(&id);
            }
        }
        if drawn {
            let mut s = status.lock().unwrap();
            s.frames += 1;
            if !std::mem::take(&mut first_since) {
                s.max_us = s.max_us.max(t0.elapsed().as_micros() as u64);
            }
        }
    }
}

/// The scopes thread where windows aren't drawn into yet: every window given is
/// refused, and said so.
#[cfg(not(any(unix, windows)))]
pub fn run(rx: Receiver<ScopeMsg>, status: Arc<Mutex<ScopeStatus>>) -> Result<()> {
    for m in rx {
        if let ScopeMsg::Windows { windows, reply } = m {
            let r = if windows.is_empty() { Ok(()) } else { Err(anyhow::anyhow!(tx!("the scopes aren't drawn into windows on this system yet"))) };
            status.lock().unwrap().window_lost = r.as_ref().err().map(|e| e.to_string());
            let _ = reply.send(r);
        }
    }
    Ok(())
}
