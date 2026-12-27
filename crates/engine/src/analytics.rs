//! System analytics (Settings ▸ System analytics ▸ Measure this machine): where this machine's
//! limits are, measured, so the render bar's yellow and red are this machine's.
//!
//! Playback can drop frames for three reasons, each measured on its own:
//! - Decoding: each kind of picture in the open project (its size and format, and each
//!   proxy kind made of it), decoded on every decode thread at once for a few seconds:
//!   frames a second the machine decodes of it. A layer of it at a sequence's rate takes
//!   rate / that of the decode threads.
//! - The GPU: layers composited off screen at the canvas's size, plain and with a blur:
//!   milliseconds a layer, and an effect.
//! - Reading: each media location's read speed (measured when playback first reads from
//!   it, or now): a layer takes its file's bytes a frame times the rate of it.
//!
//! Kept in the engine's config folder (analytics.json), refined when playback drops
//! frames where the measurements said it would not (renders_glue::note_drops).

use text::tx;
use std::collections::BTreeMap;
use std::path::PathBuf;
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant};

use anyhow::{Context, Result, bail};
use cache::clip::Clip;
use compositor::{Compositor, Gpu, LayerSpec, Placement, WorkingSpace};
use serde::{Deserialize, Serialize};

/// One kind of picture, measured.
#[derive(Clone, Debug, Default, Serialize, Deserialize)]
pub struct KindResult {
    /// As people say it: "1920x1080 DNxHR (8-bit 4:2:2)", "half-size proxy".
    pub label: String,
    /// Frames a second the machine decodes of it on all its decode threads.
    pub fps: f64,
    /// Bytes of one frame in its file, on average.
    pub file_bytes: f64,
    /// Bytes of one decoded frame (copied to the GPU).
    pub frame_bytes: u64,
    /// Refined by playback: frames dropped where this said they would not, it scales
    /// `fps` down (1 none).
    #[serde(default = "one")]
    pub refined: f64,
}

fn one() -> f64 {
    1.0
}

impl KindResult {
    /// The frames a second it really plays at, refinement taken in.
    pub fn plays(&self) -> f64 {
        self.fps * self.refined
    }
}

/// What the GPU takes, a layer and an effect, at a canvas size.
#[derive(Clone, Debug, Default, Serialize, Deserialize)]
pub struct GpuResult {
    pub canvas: (u32, u32),
    pub layer_ms: f64,
    pub effect_ms: f64,
}

#[derive(Clone, Debug, Default, Serialize, Deserialize)]
pub struct Results {
    /// When measured, unix seconds.
    pub at: i64,
    pub threads: usize,
    pub gpu_name: String,
    /// By kind key ("1920x1080 Yuv422p8", "960x540 Yuv422p8 half-lb").
    pub kinds: BTreeMap<String, KindResult>,
    pub gpu: Option<GpuResult>,
    /// Media locations' read speeds, MB/s, by name, and where each is.
    pub locations: BTreeMap<String, (f64, String)>,
    /// Copying decoded frames to the GPU, MB/s.
    pub copy_mb_s: f64,
    /// The machine measured (platform::system::hardware); empty from before it was kept.
    #[serde(default)]
    pub machine: String,
    /// The GPU's video memory, bytes (0 not known).
    #[serde(default)]
    pub gpu_memory: u64,
    /// The pictures the engine cuts as they are, at set sizes, whatever the project holds.
    #[serde(default)]
    pub reference: Vec<Reference>,
}

/// The engine's GPU as found at start ("NVIDIA TITAN RTX, 24 GB of video memory"; on macOS
/// "Apple M4, 11 GB of unified memory", the GPU's share of the system's), for `machine`.
static GPU: std::sync::OnceLock<String> = std::sync::OnceLock::new();

/// Note the engine's GPU, once, before the settings are read (main).
pub fn set_gpu(name: &str, video_memory: Option<u64>) {
    let kind = if cfg!(target_os = "macos") { "unified memory" } else { "video memory" };
    let mem = video_memory.map(|b| format!(", {:.0} GB of {kind}", b as f64 / (1u64 << 30) as f64)).unwrap_or_default();
    let _ = GPU.set(format!("{name}{mem}"));
}

/// This machine as measurements are told apart by: its processor, threads and memory
/// (platform::system::hardware), and its GPU with its video memory where noted. A new
/// card, more video memory or another machine all read as a machine of their own.
pub fn machine() -> String {
    match GPU.get() {
        Some(g) => format!("{}; {g}", platform::system::hardware()),
        None => platform::system::hardware(),
    }
}

/// Where results are kept: beside the engine's settings.
pub fn path() -> PathBuf {
    crate::settings::path().with_file_name("analytics.json")
}

pub fn load() -> Option<Results> {
    std::fs::read_to_string(path()).ok().and_then(|t| serde_json::from_str(&t).ok())
}

pub fn save(r: &Results) -> Result<()> {
    let p = path();
    if let Some(d) = p.parent() {
        std::fs::create_dir_all(d)?;
    }
    let part = p.with_extension("json.part");
    std::fs::write(&part, serde_json::to_vec_pretty(r)?)?;
    std::fs::rename(&part, &p)?;
    Ok(())
}

/// A kind's key, as the decode costs are kept (settings decode_busy_us).
pub fn kind_key(c: &Clip) -> String {
    let d = c.descriptor;
    match c.spec {
        Some(spec) => format!("{}x{} {:?} {spec}", d.width, d.height, d.format),
        // An original cut where it is in another codec decodes at another speed.
        None if c.codec != decode::PictureCodec::Dnx => format!("{}x{} {:?} {}", d.width, d.height, d.format, c.codec.name()),
        None => format!("{}x{} {:?}", d.width, d.height, d.format),
    }
}

/// A kind as people say it.
pub fn kind_label(c: &Clip) -> String {
    let d = c.descriptor;
    let size = match (d.width, d.height) {
        (3840, 2160) => "UHD".to_string(),
        (4096, 2160) => "4K".to_string(),
        (1920, 1080) => "HD".to_string(),
        (1280, 720) => "720p".to_string(),
        (w, h) => format!("{w}x{h}"),
    };
    let depth = d.format.bit_depth();
    match c.spec {
        Some(spec) => format!("{size} proxies ({spec})"),
        None if c.codec != decode::PictureCodec::Dnx => format!("{size} {depth}-bit {} pictures", c.codec.name()),
        None => format!("{size} {depth}-bit pictures"),
    }
}

/// A picture the engine cuts as it is, measured at a size whatever the open project
/// holds: what the machine can take in, said before anything is ingested.
#[derive(Clone, Debug, Default, Serialize, Deserialize)]
pub struct Reference {
    /// As people say it: "ProRes 422 HQ", "DNxHR HQX", "CineForm RGB 12-bit".
    pub what: String,
    /// "ProRes", "DNx" or "CineForm": the codec's name (PictureCodec::name).
    pub codec: String,
    pub width: u32,
    pub height: u32,
    /// Frames a second the machine decodes of it on all its decode threads.
    pub fps: f64,
}

/// The reference pictures: each a dozen frames of a moving test picture, made once with
/// FFmpeg in the cache folder, opened as a clip.
pub fn reference_clips() -> Vec<(Reference, Arc<Clip>)> {
    let dir = shared::cache_root().join("analytics");
    let _ = std::fs::create_dir_all(&dir);
    let kinds: [(&str, decode::PictureCodec, &str, &[&str]); 3] = [
        ("DNxHR HQX", decode::PictureCodec::Dnx, "yuv422p10le", &["-c:v", "dnxhd", "-profile:v", "dnxhr_hqx"]),
        ("ProRes 422 HQ", decode::PictureCodec::ProRes, "yuv422p10le", &["-c:v", "prores_ks", "-profile:v", "3"]),
        ("CineForm RGB 12-bit", decode::PictureCodec::CineForm, "gbrp12le", &["-c:v", "cfhd", "-quality", "film3+"]),
    ];
    let mut out = Vec::new();
    for (what, codec, pix_fmt, args) in kinds {
        for (w, h) in [(1920u32, 1080u32), (3840, 2160)] {
            let path = dir.join(format!("{}_{w}x{h}.mov", codec.name().to_lowercase()));
            if !path.exists() {
                let part = dir.join(format!(".{}_{w}x{h}.part.mov", codec.name().to_lowercase()));
                let made = std::process::Command::new("ffmpeg")
                    .args(["-v", "error", "-y", "-f", "lavfi", "-i"])
                    .arg(format!("testsrc2=size={w}x{h}:rate=24:duration=0.5"))
                    .args(args)
                    .args(["-pix_fmt", pix_fmt, "-an"])
                    .arg(&part)
                    .status();
                if !made.is_ok_and(|s| s.success()) || std::fs::rename(&part, &path).is_err() {
                    let _ = std::fs::remove_file(&part);
                    continue;
                }
            }
            let Ok(index) = ingest::mov::video_index(&path) else { continue };
            let ix = ingest::catalog::Indexed {
                id: 0,
                path: path.clone(),
                width: w,
                height: h,
                pix_fmt: pix_fmt.into(),
                codec,
                rate: (24, 1),
                color: (1, 1, 1),
                camera: Default::default(),
                offsets: index.offsets,
                sizes: index.sizes,
                alpha: None,
                still: false,
                piece: None,
        ident: String::new(),
            };
            if let Ok(c) = Clip::open(&ix, media::frame::ColorInfo::REC709) {
                out.push((Reference { what: what.to_string(), codec: codec.name().to_string(), width: w, height: h, fps: 0.0 }, Arc::new(c)));
            }
        }
    }
    out
}

/// Bytes a pixel of a reference picture takes on its way to the GPU: 10-bit 4:2:2 is
/// four, CineForm's 12-bit R'G'B' six.
fn pixel_bytes(codec: &str) -> f64 {
    if codec == decode::PictureCodec::CineForm.name() { 6.0 } else { 4.0 }
}

/// What the machine does with a picture of `codec` (PictureCodec::name), `width` by
/// `height`, at `rate` frames a second, from the reference measured nearest its size
/// (decoding taken to go with the pixels): one plain sentence, or None when nothing
/// like it was measured.
pub fn advice(r: &Results, codec: &str, width: u32, height: u32, rate: f64) -> Option<String> {
    let pixels = width as f64 * height as f64;
    if pixels <= 0.0 || rate <= 0.0 {
        return None;
    }
    let near = r.reference.iter().filter(|x| x.codec == codec && x.fps > 0.0).min_by(|a, b| {
        let d = |x: &Reference| ((x.width as f64 * x.height as f64) / pixels).ln().abs();
        d(a).total_cmp(&d(b))
    })?;
    let fps = near.fps * (near.width as f64 * near.height as f64) / pixels;
    // As many as decode, and as many as can be copied to the GPU: the fewer.
    let copied = if r.copy_mb_s > 0.0 { r.copy_mb_s * 1e6 / (pixels * pixel_bytes(codec) * rate) } else { f64::INFINITY };
    let layers = ((fps / rate).min(copied) * PLAYS).floor();
    Some(if layers >= 1.0 {
        format!("This machine plays about {layers:.0} layer{} of it in real time at {rate:.0} fps; more than that will use proxies.", if layers >= 2.0 { "s" } else { "" })
    } else {
        format!("This machine decodes it at about {:.0} fps, under the {rate:.0} it plays at: it will be cut through proxies.", fps * PLAYS)
    })
}

/// Progress, said; and stopping.
#[derive(Default)]
pub struct Progress {
    pub said: Mutex<String>,
    pub stop: AtomicBool,
    pub running: AtomicBool,
}

impl Progress {
    pub fn say(&self, s: impl Into<String>) {
        *self.said.lock().unwrap() = s.into();
    }
}

/// Frames a second the machine decodes of `clip` on `workers` threads at once, for
/// `secs` (each thread its own frames, as the decode pool's workers take them).
pub fn decode_fps(clip: &Arc<Clip>, workers: usize, secs: f64, stop: &AtomicBool) -> Result<f64> {
    let frames = clip.frames();
    if frames < 2 {
        bail!(tx!("too few frames to measure"));
    }
    let bytes = clip.descriptor.bytes() as usize;
    // Warm: each thread's decoder made, the first reads done.
    let counted = Arc::new(Mutex::new(0u64));
    let failed = Arc::new(Mutex::new(None::<String>));
    let until = Instant::now() + Duration::from_secs_f64(0.5 + secs);
    let start_counting = Instant::now() + Duration::from_secs_f64(0.5);
    std::thread::scope(|s| {
        for t in 0..workers {
            let (clip, counted, failed) = (clip.clone(), counted.clone(), failed.clone());
            s.spawn(move || {
                let mut dec = cache::pool::Decoders::default();
                let mut packet = Vec::new();
                let mut data = vec![0u8; bytes];
                let mut n = (t as i64 * frames / workers.max(1) as i64) % frames;
                let mut errors = 0;
                while Instant::now() < until && !stop.load(Ordering::Relaxed) {
                    match dec.decode(&clip, n, 1, &mut packet, &mut data) {
                        Ok(_) => {
                            if Instant::now() >= start_counting {
                                *counted.lock().unwrap() += 1;
                            }
                        }
                        Err(e) => {
                            errors += 1;
                            if errors > 20 {
                                *failed.lock().unwrap() = Some(e);
                                return;
                            }
                        }
                    }
                    n = (n + 1) % frames;
                }
            });
        }
    });
    if stop.load(Ordering::Relaxed) {
        bail!(tx!("stopped"));
    }
    if let Some(e) = failed.lock().unwrap().take() {
        bail!("{e}");
    }
    let n = *counted.lock().unwrap();
    if n == 0 {
        bail!(tx!("no frames decoded"));
    }
    Ok(n as f64 / secs)
}

/// Milliseconds the GPU takes to composite `layers` of a frame like `desc` (each a
/// quarter of the canvas), with a blur on each if `blur`, at `canvas`.
pub fn gpu_ms(gpu: Arc<Gpu>, canvas: (u32, u32), desc: media::frame::FrameDescriptor, frame: &[u8], layers: usize, blur: bool) -> Result<f64> {
    let mut comp = Compositor::new(gpu, canvas, WorkingSpace::Half)?;
    let mut spec = LayerSpec::plain(desc, Placement::Fit);
    spec.transform.scale = [0.5, 0.5];
    if blur {
        spec.effects = media::effects::Effects::from_slice(&[media::effects::Effect::new(media::effects::EffectKind::Blur)]);
    }
    let specs = vec![spec; layers];
    comp.set_layers(&specs)?;
    for i in 0..layers {
        comp.upload(i, (1, 0), &desc, frame)?;
    }
    let wait = |comp: &Compositor| {
        // wgpu panics on polling a lost device.
        if !comp.gpu().lost() {
            let _ = comp.gpu().device.poll(wgpu::PollType::Wait { submission_index: None, timeout: None });
        }
    };
    for _ in 0..5 {
        comp.composite();
    }
    wait(&comp);
    let reps = 30;
    let t = Instant::now();
    for _ in 0..reps {
        comp.composite();
    }
    wait(&comp);
    Ok(t.elapsed().as_secs_f64() * 1000.0 / reps as f64)
}

/// One decoded frame of `clip`, for the GPU's measurement.
pub fn a_frame(clip: &Clip) -> Result<(media::frame::FrameDescriptor, Vec<u8>)> {
    let mut dec = cache::pool::Decoders::default();
    let mut packet = Vec::new();
    let mut data = vec![0u8; clip.descriptor.bytes() as usize];
    let desc = dec.decode(clip, clip.frames() / 2, 1, &mut packet, &mut data).map_err(anyhow::Error::msg).context(tx!("a frame to measure the GPU with"))?;
    Ok((desc, data))
}

/// The measurement: each kind (an original or proxy clip of it), the GPU, then the
/// results with `locations` and `copy_mb_s` as known. Progress said in `p`.
pub fn measure(kinds: Vec<Arc<Clip>>, workers: usize, gpu: Arc<Gpu>, canvas: (u32, u32), locations: BTreeMap<String, (f64, String)>, copy_mb_s: f64, p: &Progress) -> Result<Results> {
    let mut r = Results { at: crate::render_cache::now(), threads: workers, gpu_name: gpu.adapter.get_info().name, locations, copy_mb_s, machine: machine(), gpu_memory: gpu.video_memory().unwrap_or(0), ..Default::default() };
    let n = kinds.len();
    for (i, c) in kinds.iter().enumerate() {
        if p.stop.load(Ordering::Relaxed) {
            bail!(tx!("stopped"));
        }
        p.say(format!("Decoding {} ({} of {n})", kind_label(c), i + 1));
        match decode_fps(c, workers, 3.0, &p.stop) {
            Ok(fps) => {
                r.kinds.insert(kind_key(c), KindResult { label: kind_label(c), fps, file_bytes: c.file_bytes_per_frame(), frame_bytes: c.descriptor.bytes(), refined: 1.0 });
            }
            Err(_) if p.stop.load(Ordering::Relaxed) => bail!(tx!("stopped")),
            Err(e) => eprintln!("system analytics: {} not measured: {e:#}", kind_key(c)),
        }
    }
    if r.kinds.is_empty() {
        bail!(tx!("none of the project's footage could be decoded to measure"));
    }
    // The pictures cut as they are, at set sizes: what can come in, whatever is here now.
    let refs = reference_clips();
    let n = refs.len();
    for (i, (mut what, c)) in refs.into_iter().enumerate() {
        if p.stop.load(Ordering::Relaxed) {
            bail!(tx!("stopped"));
        }
        p.say(format!("Decoding {} at {}x{} ({} of {n})", what.what, what.width, what.height, i + 1));
        match decode_fps(&c, workers, 1.5, &p.stop) {
            Ok(fps) => {
                what.fps = fps;
                r.reference.push(what);
            }
            Err(_) if p.stop.load(Ordering::Relaxed) => bail!(tx!("stopped")),
            Err(e) => eprintln!("system analytics: {} at {}x{} not measured: {e:#}", what.what, what.width, what.height),
        }
    }
    // The GPU, with the biggest original's frame.
    if let Some(c) = kinds.iter().filter(|c| c.spec.is_none()).max_by_key(|c| c.descriptor.bytes()) {
        p.say("Compositing on the GPU");
        let (desc, frame) = a_frame(c)?;
        let plain4 = gpu_ms(gpu.clone(), canvas, desc, &frame, 4, false)?;
        let plain16 = gpu_ms(gpu.clone(), canvas, desc, &frame, 16, false)?;
        let blur16 = gpu_ms(gpu.clone(), canvas, desc, &frame, 16, true)?;
        if p.stop.load(Ordering::Relaxed) {
            bail!(tx!("stopped"));
        }
        let layer_ms = ((plain16 - plain4) / 12.0).max(0.0);
        let effect_ms = ((blur16 - plain16) / 16.0).max(0.0);
        r.gpu = Some(GpuResult { canvas, layer_ms, effect_ms });
    }
    Ok(r)
}

/// What the results say, in plain words, for a sequence at `fps` frames a second.
pub fn lines(r: &Results, fps: f64) -> Vec<String> {
    let mut out = Vec::new();
    let copy_layers = |bytes: u64| if r.copy_mb_s > 0.0 { r.copy_mb_s * 1e6 / (bytes as f64 * fps) } else { f64::INFINITY };
    for k in r.kinds.values() {
        let decode = k.plays() / fps;
        let layers = decode.min(copy_layers(k.frame_bytes));
        let mut s = format!("{}: about {:.0} layers play at {fps:.3} fps from a fast drive", k.label, (layers * PLAYS).floor().max(1.0));
        let reads: Vec<String> = r
            .locations
            .iter()
            .filter(|(_, (mb_s, _))| *mb_s > 0.0)
            .map(|(name, (mb_s, _))| format!("{:.0} from {name}", (mb_s * 1e6 / (k.file_bytes * fps) * READS).floor().clamp(0.0, layers * PLAYS)))
            .collect();
        if !reads.is_empty() {
            s.push_str(&format!(", {}", reads.join(", ")));
        }
        out.push(s);
    }
    // What can come in and be cut as it is, at set sizes.
    for x in &r.reference {
        let size = match (x.width, x.height) {
            (3840, 2160) => "UHD".to_string(),
            (1920, 1080) => "HD".to_string(),
            (w, h) => format!("{w}x{h}"),
        };
        let copied = |rate: f64| if r.copy_mb_s > 0.0 { r.copy_mb_s * 1e6 / (x.width as f64 * x.height as f64 * pixel_bytes(&x.codec) * rate) } else { f64::INFINITY };
        let at = |rate: f64| ((x.fps / rate).min(copied(rate)) * PLAYS).floor();
        out.push(if at(24.0) >= 1.0 {
            format!("{} at {size}, cut as it is: about {:.0} layer{} in real time at 24 fps, {:.0} at 30, {:.0} at 60", x.what, at(24.0), if at(24.0) >= 2.0 { "s" } else { "" }, at(30.0), at(60.0))
        } else {
            format!("{} at {size}: decodes at about {:.0} fps, so it is cut through proxies", x.what, x.fps * PLAYS)
        });
    }
    if let Some(g) = &r.gpu {
        let frame_ms = 1000.0 / fps;
        let plain = if g.layer_ms > 0.0 { format!("{:.0}", (frame_ms * GPU_SHARE / g.layer_ms).floor()) } else { "very many".into() };
        let blurred = if g.layer_ms + g.effect_ms > 0.0 { format!("{:.0}", (frame_ms * GPU_SHARE / (g.layer_ms + g.effect_ms)).floor()) } else { "very many".into() };
        out.push(format!("The GPU ({}) composites {plain} layers at {}x{}, {blurred} with a blur on each", r.gpu_name, g.canvas.0, g.canvas.1));
    }
    out
}

/// The share of measured decoding playback really gets (its pacing, uploads and
/// compositing take some): measured against a stress test of layer counts.
pub const PLAYS: f64 = 0.8;
/// The share of a location's read speed playback gets.
pub const READS: f64 = 0.8;
/// The share of a frame interval the GPU may take.
pub const GPU_SHARE: f64 = 0.8;
