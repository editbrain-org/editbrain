//! A render's picture: the sequence's layers as they were when queued, from originals
//! (never proxies), decoded ahead in order by threads of the job's own, composited by a
//! compositor of its own on a GPU device of the render queue's, placed on the output's
//! frame and made the encoder's Y'CbCr there (`compositor::Readout`), and written to
//! FFmpeg frame after frame.

use text::tx;
use std::collections::BTreeMap;
use std::io::Write;
use std::sync::atomic::{AtomicBool, AtomicI64, Ordering};
use std::sync::mpsc::{Receiver, SyncSender, sync_channel};
use std::sync::{Arc, Mutex};
use std::time::Duration;

use anyhow::{Context, Result, anyhow, bail};
use cache::clip::ClipId;
use compositor::{Compositor, Gpu, LayerSpec, Planes, Readout, Reframe, WorkingSpace};
use media::frame::FrameDescriptor;
use media::time::Rate;
use transport::Layer;

/// What a job shows.
pub struct Picture {
    pub layers: Vec<Layer>,
    pub specs: Vec<LayerSpec>,
    /// The sequence's size, composited at.
    pub canvas: (u32, u32),
    /// The file's.
    pub size: (u32, u32),
    pub reframe: Reframe,
    pub rate: Rate,
    /// Frames [from, to).
    pub from: i64,
    pub to: i64,
    /// A pixel's width over its height, tagged on a file at the canvas's size.
    pub aspect: (i64, i64),
    /// Drawn on a transparent canvas and its alpha kept (an item render): `feed` writes
    /// each frame's alpha plane (16-bit gray) to its second output.
    pub alpha: bool,
    /// The color the sequence is composited in. An HDR sequence's picture goes out as
    /// HDR in a format that holds it (`holds_hdr`), else as its monitors show it, tone
    /// mapped to Rec. 709. A timeline render says Rec. 709 whatever its sequence is:
    /// it is played back into the same sequence, as composited.
    pub working: crate::colour::Working,
}

/// Whether a render in `pix_fmt` keeps an HDR sequence's picture as HDR: 10-bit Y'CbCr
/// does; 8 bits cannot.
pub fn holds_hdr(working: crate::colour::Working, pix_fmt: &str) -> bool {
    working.delivers_hdr() && pix_fmt == "yuv422p10le"
}

/// One layer at one frame, as decoded for the compositor.
enum Got {
    /// Nothing there: a gap.
    None,
    /// The frame the layer showed the frame before.
    Same,
    Frame { id: (ClipId, i64), desc: FrameDescriptor, data: Vec<u8> },
}

/// Frames decoded ahead of the compositor, by `threads` workers: each takes the next
/// frame not yet taken, while it is within `AHEAD` of the frame being written.
struct Decoding {
    rx: Receiver<(i64, Result<Vec<Got>, String>)>,
    early: BTreeMap<i64, Result<Vec<Got>, String>>,
    written: Arc<AtomicI64>,
    stop: Arc<AtomicBool>,
    threads: Vec<std::thread::JoinHandle<()>>,
}

/// How far past the frame being written the workers decode.
const AHEAD: i64 = 12;

impl Decoding {
    /// Frames [from, to) of `pic`.
    fn start(pic: &Picture, from: i64, to: i64, threads: usize, slices: usize) -> Decoding {
        let layers = Arc::new(pic.layers.clone());
        let (tx, rx) = sync_channel(AHEAD as usize);
        let next = Arc::new(AtomicI64::new(from));
        let written = Arc::new(AtomicI64::new(from));
        let stop = Arc::new(AtomicBool::new(false));
        let threads = (0..threads)
            .filter_map(|_| {
                let (layers, tx, next, written, stop) = (layers.clone(), tx.clone(), next.clone(), written.clone(), stop.clone());
                std::thread::Builder::new().name("render-decode".into()).spawn(move || work(&layers, from, to, slices, &tx, &next, &written, &stop)).ok()
            })
            .collect();
        Decoding { rx, early: BTreeMap::new(), written, stop, threads }
    }

    /// Frame `n`'s layers, waiting for them.
    fn take(&mut self, n: i64) -> Result<Vec<Got>> {
        self.written.store(n, Ordering::SeqCst);
        loop {
            if let Some(r) = self.early.remove(&n) {
                return r.map_err(|e| anyhow!(e));
            }
            let (m, r) = self.rx.recv().map_err(|_| anyhow!(tx!("the render's decoding stopped")))?;
            self.early.insert(m, r);
        }
    }
}

impl Drop for Decoding {
    fn drop(&mut self) {
        self.stop.store(true, Ordering::SeqCst);
        // Workers waiting to send are let go by the channel closing.
        while self.rx.try_recv().is_ok() {}
        let (_, rx) = sync_channel(0);
        drop(std::mem::replace(&mut self.rx, rx));
        for t in self.threads.drain(..) {
            let _ = t.join();
        }
    }
}

#[allow(clippy::too_many_arguments)]
fn work(layers: &[Layer], from: i64, to: i64, slices: usize, tx: &SyncSender<(i64, Result<Vec<Got>, String>)>, next: &AtomicI64, written: &AtomicI64, stop: &AtomicBool) {
    let mut decoders = cache::pool::Decoders::default();
    let mut packet = Vec::new();
    loop {
        let n = next.fetch_add(1, Ordering::SeqCst);
        if n >= to {
            return;
        }
        while n >= written.load(Ordering::SeqCst) + AHEAD {
            if stop.load(Ordering::SeqCst) {
                return;
            }
            std::thread::sleep(Duration::from_millis(2));
        }
        if stop.load(Ordering::SeqCst) {
            return;
        }
        let got = layers
            .iter()
            .map(|l| {
                let Some((clip, c)) = l.piece_at(n) else { return Ok(Got::None) };
                if n > from && l.piece_at(n - 1).is_some_and(|(p, pc)| p.id == clip.id && pc == c) {
                    return Ok(Got::Same);
                }
                if let Some(still) = clip.still_data(c) {
                    return Ok(Got::Frame { id: (clip.id, c), desc: clip.descriptor, data: still.to_vec() });
                }
                if clip.is_offline() {
                    return Err(format!("{} is offline: a render reads originals", clip.path.display()));
                }
                let mut data = vec![0u8; clip.descriptor.bytes() as usize];
                let desc = decoders.decode(&clip, c, slices, &mut packet, &mut data).map_err(|e| format!("frame {c} of {}: {e}", clip.path.display()))?;
                Ok(Got::Frame { id: (clip.id, c), desc, data })
            })
            .collect();
        if tx.send((n, got)).is_err() {
            return;
        }
    }
}

/// The render queue's GPU device, opened on first use and kept.
pub fn gpu(kept: &Mutex<Option<Arc<Gpu>>>) -> Result<Arc<Gpu>> {
    let mut g = kept.lock().unwrap();
    if g.is_none() {
        *g = Some(Arc::new(Gpu::new().context(tx!("a GPU for rendering"))?));
    }
    Ok(g.clone().expect("gpu"))
}

/// A layer whose item has OpenFX effects (ofx_glue): its picture is drawn alone on a
/// transparent canvas by a compositor of its own, as an item render is, read back, put
/// through the plugins, and uploaded to its place in the picture's compositor as a
/// finished picture, landing as the item does.
struct After {
    layer: usize,
    solo: Compositor,
    runner: crate::ofx_glue::Runner,
    desc: FrameDescriptor,
    /// Nothing of the layer shows at this frame.
    empty: bool,
    /// For a plugin that takes a second picture: the layers under this one, drawn by a
    /// compositor of their own on a transparent canvas, as they land in the picture.
    under: Option<Compositor>,
}

/// The layers of `pic` with OpenFX effects, each ready to be made; `specs` (the
/// picture's compositor's) has each drawn as its finished picture.
fn afters(gpu: &Arc<Gpu>, pic: &Picture, specs: &mut [LayerSpec]) -> Result<Vec<After>> {
    let mut out = Vec::new();
    for (i, spec) in specs.iter_mut().enumerate() {
        // An adjustment layer and a track matte's picture have no picture of their own to work on.
        if spec.after == 0 || spec.adjust || spec.group != 0 {
            continue;
        }
        let mut solo = Compositor::new(gpu.clone(), pic.canvas, WorkingSpace::Full)?;
        solo.set_transparent(true);
        let mut alone = crate::renders::render_spec(spec);
        alone.after = 0;
        solo.set_layers(&[alone])?;
        let frames = pic.layers.get(i).and_then(|l| l.pieces.iter().map(|p| p.clip.frames()).max()).unwrap_or(1).max(1);
        let runner = crate::ofx_glue::Runner::start(spec.after, pic.canvas, pic.rate.num as f64 / pic.rate.den as f64, frames as f64)?;
        let desc = FrameDescriptor { width: pic.canvas.0, height: pic.canvas.1, format: media::frame::PixelFormat::RgbaF32, color: media::frame::ColorInfo::REC709 };
        // As an item render plays: the canvas's own values, whole, premultiplied.
        *spec = crate::renders::play_spec(desc, spec);
        out.push(After { layer: i, solo, runner, desc, empty: true, under: None });
    }
    // The layers under each that wants them, as they are drawn now (one below with
    // effects of its own is there as its finished picture).
    for a in out.iter_mut().filter(|a| a.runner.second()) {
        let mut under = Compositor::new(gpu.clone(), pic.canvas, WorkingSpace::Full)?;
        under.set_transparent(true);
        under.set_layers(&specs[..a.layer])?;
        a.under = Some(under);
    }
    Ok(out)
}

/// A decoded frame of layer `i`, on its way to the picture's compositor, goes also to
/// each compositor of the layers under a plugin's clip that has that layer.
fn under_take(afters: &mut [After], i: usize, got: &Got) -> Result<()> {
    for a in afters.iter_mut().filter(|a| a.layer > i) {
        let Some(u) = a.under.as_mut() else { continue };
        match got {
            Got::None => u.clear_layer(i),
            Got::Same => {}
            Got::Frame { id, desc, data } => {
                u.upload(i, *id, desc, data)?;
            }
        }
    }
    Ok(())
}

/// Each plugin layer's picture at frame `n`, made from the bottom up and put on its
/// layer of `comp` (and of the compositors under later ones).
fn make_afters(afters: &mut [After], pic: &Picture, n: i64, comp: &mut Compositor) -> Result<()> {
    let with: Vec<usize> = afters.iter().map(|a| a.layer).collect();
    for k in 0..afters.len() {
        let (upto, later) = afters.split_at_mut(k + 1);
        let a = &mut upto[k];
        let id = (i64::MIN + a.layer as i64, n);
        match a.make(pic, n, &with)? {
            Some(bytes) => {
                comp.upload(a.layer, id, &a.desc, &bytes)?;
                for u in later.iter_mut().filter_map(|l| l.under.as_mut()) {
                    u.upload(a.layer, id, &a.desc, &bytes)?;
                }
            }
            None => {
                comp.clear_layer(a.layer);
                for u in later.iter_mut().filter_map(|l| l.under.as_mut()) {
                    u.clear_layer(a.layer);
                }
            }
        }
    }
    Ok(())
}

impl After {
    /// A decoded frame of its layer goes to its own compositor.
    fn take(&mut self, got: Got) -> Result<()> {
        match got {
            Got::None => {
                self.solo.clear_layer(0);
                self.empty = true;
            }
            Got::Same => {}
            Got::Frame { id, desc, data } => {
                self.solo.upload(0, id, &desc, &data)?;
                self.empty = false;
            }
        }
        Ok(())
    }

    /// Its picture at frame `n` (None: nothing of it shows). `with` are the layers that
    /// have plugins, drawn as finished pictures.
    fn make(&mut self, pic: &Picture, n: i64, with: &[usize]) -> Result<Option<Vec<u8>>> {
        if self.empty {
            return Ok(None);
        }
        let layer = &pic.layers[self.layer];
        // Its keyframed settings are the item's, drawn here; a transition is how the
        // finished picture lands, drawn there.
        self.solo.set_look(0, media::blend::Look { keyed: layer.look_at(n).keyed, ..Default::default() });
        self.solo.composite();
        let (w, h) = pic.canvas;
        let px: Vec<f32> = self.solo.read_pixels(0, 0, w, h)?.into_iter().flatten().collect();
        let time = layer.piece_at(n).map_or(0, |p| p.1);
        // What lies under it, landed as in the picture.
        let under: Option<Vec<f32>> = match self.under.as_mut() {
            Some(u) => {
                for i in 0..self.layer {
                    let mut look = pic.layers[i].look_at(n);
                    if with.contains(&i) {
                        look.keyed = None;
                    }
                    u.set_look(i, look);
                }
                u.composite();
                Some(u.read_pixels(0, 0, w, h)?.into_iter().flatten().collect())
            }
            None => None,
        };
        let made = self.runner.run(time as f64, px, under.as_deref())?;
        Ok(Some(made.iter().flat_map(|v| v.to_le_bytes()).collect()))
    }
}

/// How layer `i` of `pic` is drawn at frame `n` in the picture's compositor.
fn look_of(pic: &Picture, afters: &[After], i: usize, n: i64) -> media::blend::Look {
    let mut look = pic.layers[i].look_at(n);
    if afters.iter().any(|a| a.layer == i) {
        look.keyed = None;
    }
    look
}

/// The picture, frame by frame, into `to`. `step` is called before each frame: an error
/// from it (canceled) stops the render; `done` after each, with the frames written.
pub fn feed(gpu: Arc<Gpu>, pic: &Picture, pix_fmt: &str, to: impl Write, step: impl FnMut() -> Result<()>, done: impl FnMut(i64)) -> Result<()> {
    feed_with_alpha(gpu, pic, pix_fmt, to, None::<std::io::Sink>, step, done)
}

/// `feed`, and for a picture with `alpha` each frame's alpha plane into `alpha_to`.
pub fn feed_with_alpha(gpu: Arc<Gpu>, pic: &Picture, pix_fmt: &str, mut to: impl Write, mut alpha_to: Option<impl Write>, mut step: impl FnMut() -> Result<()>, mut done: impl FnMut(i64)) -> Result<()> {
    let planes = Planes::parse(pix_fmt)?;
    let space = if pic.specs.iter().any(|s| s.descriptor.format.bit_depth() > 10) { WorkingSpace::Full } else { WorkingSpace::Half };
    let mut specs = pic.specs.clone();
    let mut afters = afters(&gpu, pic, &mut specs)?;
    let mut comp = Compositor::new(gpu, pic.canvas, space)?;
    comp.set_transparent(pic.alpha);
    comp.set_layers(&specs)?;
    let hdr = holds_hdr(pic.working, pix_fmt);
    comp.set_view_lut(crate::colour::output_lut(pic.working, hdr))?;
    let readout = Readout::with(&comp, pic.size, planes, pic.reframe, pic.alpha && alpha_to.is_some(), hdr)?;
    let picture_bytes = readout.frame_bytes();
    // Decoding is most of the work: half the cores, two slices a frame each.
    let cores = std::thread::available_parallelism().map_or(4, |n| n.get());
    let mut frames = Decoding::start(pic, pic.from, pic.to, (cores / 4).clamp(1, 8), 2);
    let mut out = Vec::with_capacity(readout.frame_bytes());
    for n in pic.from..pic.to {
        step()?;
        for (i, got) in frames.take(n)?.into_iter().enumerate() {
            if let Some(a) = afters.iter_mut().find(|a| a.layer == i) {
                a.take(got)?;
                continue;
            }
            under_take(&mut afters, i, &got)?;
            match got {
                Got::None => comp.clear_layer(i),
                Got::Same => {}
                Got::Frame { id, desc, data } => {
                    comp.upload(i, id, &desc, &data)?;
                }
            }
        }
        make_afters(&mut afters, pic, n, &mut comp)?;
        for i in 0..pic.layers.len() {
            comp.set_look(i, look_of(pic, &afters, i, n));
        }
        comp.composite();
        comp.view();
        readout.read(&comp, &mut out)?;
        to.write_all(&out[..picture_bytes]).context(tx!("ffmpeg stopped taking the picture"))?;
        if let Some(a) = alpha_to.as_mut() {
            a.write_all(&out[picture_bytes..]).context(tx!("ffmpeg stopped taking the alpha"))?;
        }
        done(n + 1 - pic.from);
    }
    if pic.to <= pic.from {
        bail!(tx!("no frames to render"));
    }
    Ok(())
}

/// Single frames of the picture, each as full-range 10-bit R'G'B' planes (FFmpeg's
/// gbrp10le) of the output's size, handed to `each` with its place in `frames`. `step`
/// is called before each, as `feed` calls it.
pub fn stills(gpu: Arc<Gpu>, pic: &Picture, frames: &[i64], mut step: impl FnMut() -> Result<()>, mut each: impl FnMut(usize, &[u8]) -> Result<()>) -> Result<()> {
    let space = if pic.specs.iter().any(|s| s.descriptor.format.bit_depth() > 10) { WorkingSpace::Full } else { WorkingSpace::Half };
    let mut specs = pic.specs.clone();
    let mut afters = afters(&gpu, pic, &mut specs)?;
    let mut comp = Compositor::new(gpu, pic.canvas, space)?;
    comp.set_layers(&specs)?;
    // A picture file is Rec. 709: an HDR sequence's frame as its monitors show it.
    comp.set_view_lut(crate::colour::view_lut(pic.working))?;
    let readout = Readout::new(&comp, pic.size, Planes::Gbrp10le, pic.reframe)?;
    let mut out = Vec::with_capacity(readout.frame_bytes());
    for (k, &n) in frames.iter().enumerate() {
        step()?;
        // Each frame on its own: no frame before it to be the same as.
        let mut decoded = Decoding::start(pic, n, n + 1, 1, 4);
        for (i, got) in decoded.take(n)?.into_iter().enumerate() {
            let got = if matches!(got, Got::Same) { Got::None } else { got };
            if let Some(a) = afters.iter_mut().find(|a| a.layer == i) {
                a.take(got)?;
                continue;
            }
            under_take(&mut afters, i, &got)?;
            match got {
                Got::None | Got::Same => comp.clear_layer(i),
                Got::Frame { id, desc, data } => {
                    comp.upload(i, id, &desc, &data)?;
                }
            }
        }
        make_afters(&mut afters, pic, n, &mut comp)?;
        for i in 0..pic.layers.len() {
            comp.set_look(i, look_of(pic, &afters, i, n));
        }
        comp.composite();
        comp.view();
        readout.read(&comp, &mut out)?;
        each(k, &out)?;
    }
    Ok(())
}
