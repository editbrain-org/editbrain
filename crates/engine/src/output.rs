//! Output: sequences rendered to files through presets, one job at a time, in the
//! engine's render queue. A job holds the sequence as it was when queued: its sound as
//! the tracks and gains playback would use, mixed by the same function the playback
//! callback mixes with (`audio::engine::mix_range`), so a render is the monitors' mix
//! to the sample. FFmpeg encodes, fed raw samples; with picture (`output_picture`), the
//! frames on its standard input and the samples on a pipe of their own, each fed by a
//! thread of its own so neither waits on FFmpeg wanting the other.
//!
//! In the background a job runs at the lowest priority and is held still, FFmpeg and
//! all, while the picture moves (as proxy making is); taking over, it runs at full
//! speed and is never held. Holding follows the setting at once; the priority is set as
//! each job starts.

use text::{tx, tx_later};
use std::io::{Read, Write};
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Condvar, Mutex};
use std::time::{Duration, Instant};

use anyhow::{Context, Result, anyhow, bail, ensure};
use audio::source::TrackSource;
use ingest::proxy::Gate;
use serde::{Deserialize, Serialize};
use transport::Watch;

pub use crate::output_picture::Picture;

/// Samples a block: what is mixed and handed to FFmpeg at a time (0.1 s).
const BLOCK: usize = 4800;

#[derive(Clone, Debug, Default, Serialize, Deserialize, PartialEq)]
pub struct VideoSpec {
    pub codec: String,
    pub pix_fmt: String,
    /// Average bitrate ("8M"); none for a codec run by quality or a fixed profile.
    #[serde(default)]
    pub bitrate: Option<String>,
    /// The bitrate above 30 fps, if different.
    #[serde(default)]
    pub bitrate_high: Option<String>,
    /// More FFmpeg output options; "{half_second}" is the frames in half a second.
    #[serde(default)]
    pub args: Vec<String>,
    /// What the picture is written as: empty, as the sequence is delivered (through an
    /// ACES project's output transform); `WORKING`, an ACES project's picture as it is
    /// worked on (ACEScct), no transform.
    #[serde(default, skip_serializing_if = "String::is_empty")]
    pub color: String,
}

/// `VideoSpec::color`: no transform.
pub const WORKING: &str = "working";
/// The preset that writes an ACES project's picture as it is worked on.
pub const WORKING_PRESET: &str = "DNxHR 444 ACEScct";

#[derive(Clone, Debug, Default, Serialize, Deserialize, PartialEq)]
pub struct AudioSpec {
    pub codec: String,
    #[serde(default)]
    pub bitrate: Option<String>,
    #[serde(default)]
    pub args: Vec<String>,
    /// The sound's channels: empty or "stereo"; "5.1" or "7.1" (the sequence's mix made
    /// in that layout: its master bus's if that is the same, else spread out or folded
    /// down to it), channels in a WAVE file's order.
    #[serde(default)]
    pub layout: String,
}

impl AudioSpec {
    /// The layout its sound is mixed in.
    pub fn mix_layout(&self) -> Result<audio::graph::Layout> {
        match self.layout.as_str() {
            "" | "stereo" => Ok(audio::graph::Layout::Stereo),
            name => audio::graph::Layout::parse(name).filter(|l| l.channels() > 2).ok_or_else(|| anyhow::anyhow!(tx!("a preset's sound is stereo, 5.1 or 7.1, not {name:?}"))),
        }
    }
}

/// A platform's limits on an upload, warned of when a render passes them.
#[derive(Clone, Debug, Default, Serialize, Deserialize, PartialEq)]
pub struct Limits {
    #[serde(default)]
    pub seconds: Option<f64>,
    #[serde(default)]
    pub bytes: Option<u64>,
}

#[derive(Clone, Debug, Serialize, Deserialize, PartialEq)]
pub struct Preset {
    pub name: String,
    #[serde(default)]
    pub builtin: bool,
    /// The file's extension and FFmpeg's muxer for it.
    pub ext: String,
    pub format: String,
    #[serde(default)]
    pub video: Option<VideoSpec>,
    pub audio: AudioSpec,
    /// Its picture size; none for the sequence's.
    #[serde(default)]
    pub size: Option<(u32, u32)>,
    #[serde(default)]
    pub limits: Limits,
    #[serde(default)]
    pub note: String,
}

fn strings(s: &[&str]) -> Vec<String> {
    s.iter().map(|s| s.to_string()).collect()
}

/// The presets that come with the engine: masters, and uploads by platform.
pub fn builtin() -> Vec<Preset> {
    let video = |codec: &str, pix: &str, bitrate: Option<&str>, high: Option<&str>, args: &[&str]| {
        Some(VideoSpec { codec: codec.into(), pix_fmt: pix.into(), bitrate: bitrate.map(Into::into), bitrate_high: high.map(Into::into), args: strings(args), color: String::new() })
    };
    let aac = |rate: &str| AudioSpec { codec: "aac".into(), bitrate: Some(rate.into()), args: Vec::new(), layout: String::new() };
    let pcm = AudioSpec { codec: "pcm_s24le".into(), bitrate: None, args: Vec::new(), layout: String::new() };
    let pcm51 = AudioSpec { layout: "5.1".into(), ..pcm.clone() };
    let preset = |name: &str, ext: &str, format: &str, video, audio, size, limits, note: &str| Preset {
        name: name.into(),
        builtin: true,
        ext: ext.into(),
        format: format.into(),
        video,
        audio,
        size,
        limits,
        note: text::tr(note),
    };
    // Uploads: H.264 High, two B-frames, a closed key frame each half second, the index
    // at the front so it plays while it downloads.
    const WEB: &[&str] = &["-profile:v", "high", "-bf", "2", "-g", "{half_second}", "-flags", "+cgop", "-movflags", "+faststart"];
    let web = |rate: &str, high: Option<&str>| video("libx264", "yuv420p", Some(rate), high, WEB);
    let none = Limits::default;
    vec![
        preset("H.264", "mp4", "mp4", video("libx264", "yuv420p", None, None, &["-crf", "18", "-preset", "medium", "-movflags", "+faststart"]), aac("320k"), None, none(), tx_later!("A good-quality H.264 file of any size")),
        preset("H.265", "mp4", "mp4", video("libx265", "yuv420p", None, None, &["-crf", "20", "-preset", "medium", "-tag:v", "hvc1", "-movflags", "+faststart"]), aac("320k"), None, none(), tx_later!("Smaller than H.264 at the same quality")),
        preset("H.265 10-bit", "mp4", "mp4", video("libx265", "yuv422p10le", None, None, &["-pix_fmt", "yuv420p10le", "-crf", "18", "-preset", "medium", "-tag:v", "hvc1", "-movflags", "+faststart", "-x265-params", "{x265_color}"]), aac("320k"), None, none(), tx_later!("10-bit H.265; HDR from an HDR sequence")),
        preset("ProRes 422", "mov", "mov", video("prores_ks", "yuv422p10le", None, None, &["-profile:v", "2", "-vendor", "apl0"]), pcm.clone(), None, none(), tx_later!("A master for finishing")),
        preset("ProRes 422 HQ", "mov", "mov", video("prores_ks", "yuv422p10le", None, None, &["-profile:v", "3", "-vendor", "apl0"]), pcm.clone(), None, none(), tx_later!("A master for finishing, higher bitrate")),
        preset("DNxHR SQ", "mov", "mov", video("dnxhd", "yuv422p", None, None, &["-profile:v", "dnxhr_sq"]), pcm.clone(), None, none(), tx_later!("A master for Avid")),
        preset("DNxHR HQ", "mov", "mov", video("dnxhd", "yuv422p", None, None, &["-profile:v", "dnxhr_hq"]), pcm.clone(), None, none(), tx_later!("A master for Avid, higher quality")),
        preset("DNxHR HQX", "mov", "mov", video("dnxhd", "yuv422p10le", None, None, &["-profile:v", "dnxhr_hqx"]), pcm.clone(), None, none(), tx_later!("A 10-bit master for Avid; HDR from an HDR sequence")),
        preset(WORKING_PRESET, "mov", "mov", video("dnxhd", "gbrp10le", None, None, &["-profile:v", "dnxhr_444"]).map(|v| VideoSpec { color: WORKING.into(), ..v }), pcm.clone(), None, none(), "An ACES project's picture as it is worked on, no output transform: plates for effects and color"),
        preset("WAV stereo", "wav", "wav", None, pcm.clone(), None, none(), tx_later!("The stereo mix alone, 24-bit 48 kHz")),
        preset("WAV 5.1", "wav", "wav", None, pcm51.clone(), None, none(), tx_later!("The 5.1 mix alone, 24-bit 48 kHz, six channels in the order L R C LFE Ls Rs")),
        preset("ProRes 422 HQ 5.1", "mov", "mov", video("prores_ks", "yuv422p10le", None, None, &["-profile:v", "3", "-vendor", "apl0"]), pcm51.clone(), None, none(), tx_later!("A master for finishing with the 5.1 mix")),
        // YouTube's published recommendations (support.google.com/youtube/answer/1722171).
        preset("YouTube 1080p", "mp4", "mp4", web("8M", Some("12M")), aac("384k"), Some((1920, 1080)), none(), tx_later!("YouTube's recommended settings for 1080p")),
        preset("YouTube 4K", "mp4", "mp4", web("45M", Some("68M")), aac("384k"), Some((3840, 2160)), none(), tx_later!("YouTube's recommended settings for 4K")),
        preset("Reels, Stories, TikTok", "mp4", "mp4", web("10M", None), aac("256k"), Some((1080, 1920)), Limits { seconds: Some(15.0 * 60.0), bytes: Some(4 << 30) }, tx_later!("Vertical 9:16")),
        preset("Feed 4:5", "mp4", "mp4", web("10M", None), aac("256k"), Some((1080, 1350)), Limits { seconds: Some(15.0 * 60.0), bytes: Some(4 << 30) }, tx_later!("Instagram and Facebook feeds")),
        preset("Square", "mp4", "mp4", web("10M", None), aac("256k"), Some((1080, 1080)), none(), tx_later!("1:1, for Instagram and LinkedIn")),
        preset("X, LinkedIn, Vimeo 1080p", "mp4", "mp4", web("10M", None), aac("256k"), Some((1920, 1080)), Limits { seconds: Some(140.0), bytes: Some(512 << 20) }, tx_later!("16:9; X's limits for an account without Premium")),
    ]
}

/// The preset an ACES project's sub-masters are written with: `WORKING_PRESET`, with
/// sound or the picture alone.
pub fn working_preset(sound: bool) -> Preset {
    let mut p = builtin().into_iter().find(|p| p.name == WORKING_PRESET).expect("built in");
    if !sound {
        p.audio = AudioSpec { codec: "none".into(), ..Default::default() };
    }
    p
}

fn own_file() -> PathBuf {
    crate::settings::path().with_file_name("render_presets.json")
}

/// One's own presets, kept on this machine.
pub fn own() -> Vec<Preset> {
    std::fs::read_to_string(own_file()).ok().and_then(|t| serde_json::from_str(&t).ok()).unwrap_or_default()
}

/// Every preset: built in first, then one's own.
pub fn presets() -> Vec<Preset> {
    let mut all = builtin();
    all.extend(own().into_iter().map(|p| Preset { builtin: false, ..p }));
    all
}

/// Keep, change or (with `remove`) take away a preset of one's own.
pub fn set_preset(name: &str, json: &str, remove: bool) -> Result<()> {
    ensure!(!name.trim().is_empty(), tx!("a preset needs a name"));
    ensure!(!builtin().iter().any(|p| p.name == name), tx!("{name:?} is built in: save a copy under another name"));
    let mut mine = own();
    mine.retain(|p| p.name != name);
    if !remove {
        let mut p: Preset = serde_json::from_str(json).context(tx!("a preset is json as GetRenderPresets lists one"))?;
        p.name = name.into();
        p.builtin = false;
        ensure!(!p.ext.is_empty() && !p.format.is_empty() && !p.audio.codec.is_empty(), tx!("a preset needs ext, format and audio.codec"));
        mine.push(p);
    }
    shared::write_whole(&own_file(), serde_json::to_string_pretty(&mine)?.as_bytes()).context(tx!("saving the render presets"))?;
    Ok(())
}

pub fn preset(name: &str) -> Result<Preset> {
    presets().into_iter().find(|p| p.name == name).ok_or_else(|| anyhow!(tx!("no render preset {name:?}")))
}

/// What a job renders: the sequence's sound as it was when queued, samples [from, to),
/// and its picture for a preset with video.
pub struct Work {
    pub tracks: Vec<TrackSource>,
    /// Each track's left and right gains in a stereo mix; for a surround mix (its preset's
    /// layout) the tracks are the mix's channels and this is not used.
    pub gains: Vec<(f32, f32)>,
    pub from: i64,
    pub to: i64,
    pub picture: Option<Picture>,
    pub preset: Preset,
    pub path: PathBuf,
    /// Single frames saved as pictures instead (ExportFrames): each frame and its file.
    /// The preset's video codec is FFmpeg's image encoder, its args the conversion.
    pub stills: Vec<(i64, PathBuf)>,
}

/// The preset of timeline renders (renders.rs): DNxHR HQX 10-bit, picture alone.
pub const TIMELINE_PRESET: &str = "Timeline render";

pub fn timeline_preset() -> Preset {
    Preset {
        name: TIMELINE_PRESET.into(),
        builtin: true,
        ext: "mov".into(),
        format: "mov".into(),
        video: Some(VideoSpec { codec: "dnxhd".into(), pix_fmt: "yuv422p10le".into(), args: strings(&["-profile:v", "dnxhr_hqx"]), ..Default::default() }),
        audio: AudioSpec { codec: "none".into(), ..Default::default() },
        size: None,
        limits: Default::default(),
        note: String::new(),
    }
}

#[derive(Clone, Debug, Default)]
pub struct JobView {
    pub id: u64,
    pub sequence: String,
    pub preset: String,
    pub path: PathBuf,
    pub state: &'static str,
    pub done: f64,
    pub seconds: f64,
    pub seconds_left: f64,
    pub note: String,
    /// Queued by background rendering: renders asked for go first.
    pub background: bool,
}

impl JobView {
    pub fn finished(&self) -> bool {
        matches!(self.state, "done" | "failed" | "cancelled")
    }
}

struct Job {
    view: JobView,
    work: Option<Work>,
    cancel: Arc<AtomicBool>,
}

#[derive(Default)]
struct State {
    jobs: Vec<Job>,
    takeover: bool,
    watch: Option<Arc<Watch>>,
    stop: bool,
    next: u64,
}

#[derive(Default)]
struct Shared {
    state: Mutex<State>,
    wake: Condvar,
    gate: Gate,
    gpu: Mutex<Option<Arc<compositor::Gpu>>>,
}

pub struct Renderer {
    shared: Arc<Shared>,
    thread: Option<std::thread::JoinHandle<()>>,
}

impl Renderer {
    pub fn new(takeover: bool) -> Result<Renderer> {
        let shared = Arc::new(Shared::default());
        shared.state.lock().unwrap().takeover = takeover;
        let sh = shared.clone();
        let thread = std::thread::Builder::new().name("render-queue".into()).spawn(move || queue(&sh))?;
        Ok(Renderer { shared, thread: Some(thread) })
    }

    /// The render queue's GPU device (opened on first use), for other work drawn aside.
    pub fn gpu(&self) -> Result<std::sync::Arc<compositor::Gpu>> {
        crate::output_picture::gpu(&self.shared.gpu)
    }

    /// Follow this session's playback: a background render holds still while it moves.
    pub fn watch(&self, watch: Option<Arc<Watch>>) {
        self.shared.state.lock().unwrap().watch = watch;
    }

    pub fn set_takeover(&self, takeover: bool) {
        self.shared.state.lock().unwrap().takeover = takeover;
    }

    /// Queue a job; its id.
    pub fn add(&self, sequence: &str, work: Work, note: String) -> u64 {
        self.add_as(sequence, work, note, false)
    }

    /// Queue a job, `background` (background rendering's: after every job asked for).
    pub fn add_as(&self, sequence: &str, work: Work, note: String, background: bool) -> u64 {
        let mut st = self.shared.state.lock().unwrap();
        st.next += 1;
        let view = JobView { id: st.next, sequence: sequence.into(), preset: work.preset.name.clone(), path: work.path.clone(), state: "queued", note, background, ..Default::default() };
        st.jobs.push(Job { view, work: Some(work), cancel: Arc::new(AtomicBool::new(false)) });
        self.shared.wake.notify_all();
        st.next
    }

    /// A background job asked for after all: no longer after the others, no longer held.
    /// False if it has finished or is being canceled (then it is no use).
    pub fn promote(&self, id: u64) -> bool {
        let mut st = self.shared.state.lock().unwrap();
        let Some(j) = st.jobs.iter_mut().find(|j| j.view.id == id && !j.view.finished() && !j.cancel.load(Ordering::SeqCst)) else { return false };
        j.view.background = false;
        self.shared.wake.notify_all();
        true
    }

    pub fn cancel(&self, id: u64) -> Result<()> {
        let mut st = self.shared.state.lock().unwrap();
        let job = st.jobs.iter_mut().find(|j| j.view.id == id).ok_or_else(|| anyhow!(tx!("no render {id}")))?;
        ensure!(!job.view.finished(), tx!("render {id} is {state} already", state = job.view.state));
        job.cancel.store(true, Ordering::SeqCst);
        if job.view.state == "queued" {
            job.work = None;
            job.view.state = "cancelled";
        } else {
            self.shared.gate.cancel();
        }
        Ok(())
    }

    /// Add to a job's note: what came of it after it finished.
    pub fn add_note(&self, id: u64, note: &str) {
        let mut st = self.shared.state.lock().unwrap();
        if let Some(j) = st.jobs.iter_mut().find(|j| j.view.id == id) {
            if !j.view.note.is_empty() {
                j.view.note.push_str("; ");
            }
            j.view.note.push_str(note);
        }
    }

    pub fn clear_finished(&self) {
        self.shared.state.lock().unwrap().jobs.retain(|j| !j.view.finished());
    }

    pub fn jobs(&self) -> Vec<JobView> {
        self.shared.state.lock().unwrap().jobs.iter().map(|j| j.view.clone()).collect()
    }

    /// Files queued or being made: not to be chosen again for a new job.
    pub fn taken(&self) -> Vec<PathBuf> {
        self.shared.state.lock().unwrap().jobs.iter().filter(|j| !j.view.finished()).map(|j| j.view.path.clone()).collect()
    }
}

impl Drop for Renderer {
    fn drop(&mut self) {
        {
            let mut st = self.shared.state.lock().unwrap();
            st.stop = true;
            for j in &st.jobs {
                j.cancel.store(true, Ordering::SeqCst);
            }
        }
        self.shared.gate.cancel();
        self.shared.wake.notify_all();
        if let Some(t) = self.thread.take() {
            let _ = t.join();
        }
    }
}

/// The queue: each job in turn, in a thread of its own so its priority is its own.
fn queue(sh: &Arc<Shared>) {
    loop {
        let (id, work, cancel, takeover) = {
            let mut st = sh.state.lock().unwrap();
            loop {
                if st.stop {
                    return;
                }
                // Asked-for jobs first, then background rendering's, each in turn.
                let next = st.jobs.iter().position(|j| j.view.state == "queued" && j.work.is_some() && !j.view.background).or_else(|| st.jobs.iter().position(|j| j.view.state == "queued" && j.work.is_some()));
                if let Some(j) = next.map(|i| &mut st.jobs[i]) {
                    j.view.state = "rendering";
                    break (j.view.id, j.work.take().expect("work"), j.cancel.clone(), st.takeover);
                }
                st = sh.wake.wait(st).unwrap();
            }
        };
        let (s, c) = (sh.clone(), cancel.clone());
        let ran = std::thread::Builder::new().name("render".into()).spawn(move || {
            if !takeover {
                platform::thread::set_nice(19);
            }
            render(&s, id, &work, &c)
        });
        let result = match ran {
            Ok(t) => t.join().unwrap_or_else(|_| Err(anyhow!(tx!("the render stopped unexpectedly")))),
            Err(e) => Err(anyhow!("no thread to render in: {e}")),  // not text
        };
        sh.gate.finished();
        let mut st = sh.state.lock().unwrap();
        if let Some(j) = st.jobs.iter_mut().find(|j| j.view.id == id) {
            match result {
                Ok(()) => {
                    j.view.state = "done";
                    j.view.done = 1.0;
                    j.view.seconds_left = 0.0;
                }
                Err(_) if cancel.load(Ordering::SeqCst) => j.view.state = "cancelled",
                Err(e) => {
                    j.view.state = "failed";
                    j.view.note = format!("{e:#}");
                }
            }
        }
    }
}

fn update(sh: &Shared, id: u64, f: impl FnOnce(&mut JobView)) {
    if let Some(j) = sh.state.lock().unwrap().jobs.iter_mut().find(|j| j.view.id == id) {
        f(&mut j.view);
    }
}

/// Whether a background render should hold still now.
fn held(sh: &Shared) -> bool {
    let st = sh.state.lock().unwrap();
    !st.takeover && st.watch.as_ref().is_some_and(|w| w.moving.load(Ordering::Relaxed))
}

/// One job: FFmpeg started, the mix fed to it block by block, the file put in place
/// once whole. An unfinished file is removed.
fn render(sh: &Shared, id: u64, work: &Work, cancel: &AtomicBool) -> Result<()> {
    ensure!(work.preset.video.is_none() || work.picture.is_some(), tx!("{name} has picture: the render needs the sequence's", name = work.preset.name));
    if !work.stills.is_empty() {
        return stills(sh, id, work, cancel);
    }
    let part = part_path(&work.path);
    let result = encode(sh, id, work, cancel, &part);
    if result.is_err() {
        let _ = std::fs::remove_file(&part);
        let _ = std::fs::remove_file(part_path(&alpha_path(&work.path)));
        return result;
    }
    std::fs::rename(&part, &work.path).with_context(|| tx!("putting {path} in place", path = work.path.display()))?;
    Ok(())
}

/// ExportFrames: each frame composited on its own and written by FFmpeg as a picture,
/// each file put in place once whole. Those made before a failure or a cancel stay.
fn stills(sh: &Shared, id: u64, work: &Work, cancel: &AtomicBool) -> Result<()> {
    let (Some(pic), Some(v)) = (&work.picture, &work.preset.video) else { bail!(tx!("frames need the picture")) };
    let gpu = crate::output_picture::gpu(&sh.gpu)?;
    let total = work.stills.len() as f64;
    let t0 = Instant::now();
    let paused = std::cell::Cell::new(Duration::ZERO);
    let step = || {
        ensure!(!cancel.load(Ordering::SeqCst), tx!("canceled"));
        let h = Instant::now();
        hold(sh, id, cancel, false);
        paused.set(paused.get() + h.elapsed());
        Ok(())
    };
    let frames: Vec<i64> = work.stills.iter().map(|(n, _)| *n).collect();
    // An 8-bit R'G'B' file (PNG) is given 8-bit values rounded here: FFmpeg's own 10 to 8
    // bit conversion truncates, up to 1.25 codes off.
    let eight = v.args.windows(2).any(|w| w[0] == "-pix_fmt" && w[1] == "rgb24");
    let mut packed = Vec::new();
    crate::output_picture::stills(gpu, pic, &frames, step, |k, planes| {
        let path = &work.stills[k].1;
        let part = path.with_extension(format!("part.{}", work.preset.ext));
        let planes = if eight {
            packed = rgb24_of_gbrp10(planes, (pic.size.0 * pic.size.1) as usize);
            &packed[..]
        } else {
            planes
        };
        let mut args = strings(&["-hide_banner", "-loglevel", "error", "-nostats", "-y", "-f", "rawvideo", "-pix_fmt", if eight { "rgb24" } else { "gbrp10le" }, "-color_range", "pc"]);
        args.extend(["-s".into(), format!("{}x{}", pic.size.0, pic.size.1), "-i".into(), "pipe:0".into(), "-frames:v".into(), "1".into(), "-c:v".into(), v.codec.clone()]);
        args.extend(v.args.iter().cloned());
        args.extend(strings(&["-update", "1", "-f", "image2"]));
        args.push(part.display().to_string());
        let mut child = start_ffmpeg(&args).context(tx!("starting ffmpeg"))?;
        let mut stdin = child.stdin.take().expect("stdin");
        let wrote = stdin.write_all(planes);
        drop(stdin);
        let out = child.wait_with_output()?;
        if wrote.is_err() || !out.status.success() {
            let _ = std::fs::remove_file(&part);
            bail!(tx!("ffmpeg couldn't write {path}: {stderr}", path = path.display(), stderr = String::from_utf8_lossy(&out.stderr).trim()));
        }
        std::fs::rename(&part, path).with_context(|| tx!("putting {path} in place", path = path.display()))?;
        progress(sh, id, (k + 1) as f64 / total, t0.elapsed() - paused.get());
        Ok(())
    })
}

/// Full-range 10-bit G, B, R planes (FFmpeg's gbrp10le) of `n` pixels as packed 8-bit
/// R'G'B', each value rounded to the nearest code.
pub fn rgb24_of_gbrp10(planes: &[u8], n: usize) -> Vec<u8> {
    let at = |plane: usize, i: usize| u16::from_le_bytes([planes[(plane * n + i) * 2], planes[(plane * n + i) * 2 + 1]]) as u32;
    let to8 = |v: u32| ((v.min(1023) * 255 * 2 + 1023) / (1023 * 2)) as u8;
    let mut out = Vec::with_capacity(n * 3);
    for i in 0..n {
        out.extend_from_slice(&[to8(at(2, i)), to8(at(0, i)), to8(at(1, i))]);
    }
    out
}

/// FFmpeg's names for the primaries, transfer and matrix of a render in `pix_fmt` from a
/// sequence of `working`: the sequence's own where the format holds HDR, else Rec. 709.
pub fn color_tags(working: crate::colour::Working, pix_fmt: &str) -> [&'static str; 3] {
    if !crate::output_picture::holds_hdr(working, pix_fmt) {
        return ["bt709", "bt709", "bt709"];
    }
    match working.space {
        color::WorkingSpace::Rec2100Hlg => ["bt2020", "arib-std-b67", "bt2020nc"],
        _ => ["bt2020", "smpte2084", "bt2020nc"],
    }
}

/// What an H.265 stream is told of its color (x265's parameters): as `color_tags`, and
/// for PQ the HDR10 headers with a mastering display of P3 D65 primaries at 1000 cd/m².
/// The content's own light levels are not measured, so none are written.
fn x265_color(working: crate::colour::Working, pix_fmt: &str) -> String {
    let [primaries, transfer, matrix] = color_tags(working, pix_fmt);
    let mut s = format!("colorprim={primaries}:transfer={transfer}:colormatrix={matrix}:range=limited");
    if transfer == "smpte2084" {
        s.push_str(":hdr10=1:repeat-headers=1:master-display=G(13250,34500)B(7500,3000)R(34000,16000)WP(15635,16450)L(10000000,1)");
    }
    s
}

/// FFmpeg's arguments for a job writing `part`: raw picture on its standard input and
/// sound from `sound_in` (fd 3, "pipe:3", on Unix; a named pipe's name on Windows), or sound
/// alone on its standard input.
fn ffmpeg_args(work: &Work, part: &Path, sound_in: &str) -> Vec<String> {
    let p = &work.preset;
    let mut args = strings(&["-hide_banner", "-loglevel", "error", "-nostats", "-y"]);
    // Six channels FFmpeg takes as 5.1 and eight as 7.1, in the order the mix has them.
    let channels = p.audio.mix_layout().map_or(2, |l| l.channels()).to_string();
    let sound = |pipe: &str| strings(&["-f", "f32le", "-ar", "48000", "-ac", &channels, "-i", pipe]);
    let silent = p.audio.codec == "none";
    match (&p.video, &work.picture) {
        (Some(v), Some(pic)) => {
            let (num, den) = (pic.rate.num, pic.rate.den);
            let fps = num as f64 / den as f64;
            args.extend(strings(&["-f", "rawvideo", "-pix_fmt", &v.pix_fmt, "-s", &format!("{}x{}", pic.size.0, pic.size.1), "-framerate", &format!("{num}/{den}"), "-i", "pipe:0"]));
            if silent {
                args.extend(strings(&["-map", "0:v", "-c:v", &v.codec, "-pix_fmt", &v.pix_fmt]));
            } else {
                args.extend(sound(sound_in));
                args.extend(strings(&["-map", "0:v", "-map", "1:a", "-c:v", &v.codec, "-pix_fmt", &v.pix_fmt]));
            }
            if let Some(b) = if fps > 30.5 { v.bitrate_high.as_ref().or(v.bitrate.as_ref()) } else { v.bitrate.as_ref() } {
                args.extend(["-b:v".into(), b.clone()]);
            }
            // Rec. 709, or an HDR sequence's own color in a format that holds it. The frames
            // come in so already (the readout makes them so), and say so first: FFmpeg 8 and
            // on convert between an input's colors and the output's when they differ, and
            // took untagged raw frames for BT.601, shifting every color (seen
            // with FFmpeg 9; 6.1 never converted). setparams is in FFmpeg 4 and on.
            let [primaries, transfer, matrix] = color_tags(pic.working, &v.pix_fmt);
            // R'G'B' planes are full range, and no matrix made them. A picture with no
            // transform is in no color a file can name.
            // (FFmpeg's encoders call that "rgb", its filters "gbr".)
            let (matrix, filter_matrix, range) = if v.pix_fmt.starts_with("gbr") { ("rgb", "gbr", "pc") } else { (matrix, matrix, "tv") };
            let [primaries, transfer] = if v.color == WORKING { ["unknown"; 2] } else { [primaries, transfer] };
            args.extend(strings(&["-color_primaries", primaries, "-color_trc", transfer, "-colorspace", matrix, "-color_range", range]));
            let mut vf = vec![format!("setparams=color_primaries={primaries}:color_trc={transfer}:colorspace={filter_matrix}:range={range}")];
            if pic.size == pic.canvas && pic.aspect.0 != pic.aspect.1 {
                vf.push(format!("setsar={}/{}", pic.aspect.0, pic.aspect.1));
            }
            args.extend(["-vf".into(), vf.join(",")]);
            let half = ((fps / 2.0).round() as i64).max(1).to_string();
            let x265 = x265_color(pic.working, &v.pix_fmt);
            args.extend(v.args.iter().map(|a| a.replace("{half_second}", &half).replace("{x265_color}", &x265)));
        }
        _ => args.extend(sound("pipe:0")),
    }
    if !(silent && p.video.is_some()) {
        args.extend(["-c:a".into(), p.audio.codec.clone()]);
        if let Some(b) = &p.audio.bitrate {
            args.extend(["-b:a".into(), b.clone()]);
        }
        args.extend(p.audio.args.iter().cloned());
    }
    args.extend(["-f".into(), p.format.clone(), part.display().to_string()]);
    args
}

/// FFmpeg for a render, fed on its stdin: in a group of its own, so its gate holds it still
/// while the picture moves, and ended with the engine however the engine ends.
fn start_ffmpeg(args: &[String]) -> std::io::Result<std::process::Child> {
    let mut cmd = Command::new("ffmpeg");
    cmd.args(args);
    let h = platform::process::Helper { own_group: true, die_with_parent: true, ..Default::default() };
    platform::process::helper(&mut cmd, h);
    cmd.stdin(Stdio::piped()).stdout(Stdio::null()).stderr(Stdio::piped());
    platform::process::spawn(&mut cmd, h)
}

fn encode(sh: &Shared, id: u64, work: &Work, cancel: &AtomicBool, part: &Path) -> Result<()> {
    let picture = work.picture.as_ref().zip(work.preset.video.as_ref());
    // Picture alone (a timeline render): no sound fed; an item render's alpha written
    // beside it by a second FFmpeg (FFV1 16-bit gray), from the same composite.
    if let Some((pic, v)) = picture
        && work.preset.audio.codec == "none"
    {
        let mut child = start_ffmpeg(&ffmpeg_args(work, part, SOUND_FD3)).context(tx!("starting ffmpeg"))?;
        sh.gate.started(child.id() as i32);
        let mut alpha_child = if pic.alpha {
            let a = start_ffmpeg(&alpha_args(pic, &part_path(&alpha_path(&work.path)))).context(tx!("starting ffmpeg for the alpha"))?;
            sh.gate.started(a.id() as i32);
            Some(a)
        } else {
            None
        };
        let mut stderr = child.stderr.take().expect("stderr");
        let said = std::thread::spawn(move || {
            let mut s = String::new();
            let _ = stderr.read_to_string(&mut s);
            s
        });
        let alpha_in = alpha_child.as_mut().map(|a| a.stdin.take().expect("stdin"));
        let fed = feed_picture_alpha(sh, id, pic, &v.pix_fmt, cancel, child.stdin.take().expect("stdin"), alpha_in);
        if fed.is_err() {
            sh.gate.cancel();
        }
        let status = child.wait().context(tx!("waiting for ffmpeg"))?;
        let alpha_ok = match alpha_child {
            Some(mut a) => {
                let st = a.wait().context(tx!("waiting for ffmpeg's alpha"))?;
                let mut e = String::new();
                if let Some(mut er) = a.stderr.take() {
                    let _ = er.read_to_string(&mut e);
                }
                if st.success() { Ok(()) } else { Err(anyhow!(match e.lines().last() { Some(said) => tx!("ffmpeg (alpha): {said}"), None => tx!("ffmpeg (alpha): it stopped with an error") })) }
            }
            None => Ok(()),
        };
        let said = said.join().unwrap_or_default();
        if !status.success() && !cancel.load(Ordering::SeqCst) && fed.is_err() && !said.trim().is_empty() {
            bail!(tx!("ffmpeg: {said}", said = said.lines().last().unwrap_or_default()));
        }
        fed?;
        if !status.success() {
            bail!(match said.lines().last() { Some(last) => tx!("ffmpeg: {last}"), None => tx!("ffmpeg: it stopped with an error") });
        }
        alpha_ok?;
        if pic.alpha {
            let a = alpha_path(&work.path);
            std::fs::rename(part_path(&a), &a).with_context(|| tx!("putting {file} in place", file = a.display()))?;
        }
        return Ok(());
    }
    // The sound's own way in, for a file with picture: a pipe whose reading end is FFmpeg's
    // fd 3 (Unix), or a named pipe of its own FFmpeg opens by name (Windows, which can't hand
    // a child a descriptor).
    let sound_way = match picture {
        Some(_) => Some(SoundWay::new()?),
        None => None,
    };
    let mut cmd = Command::new("ffmpeg");
    cmd.args(ffmpeg_args(work, part, sound_way.as_ref().map_or(SOUND_FD3, SoundWay::input)));
    let h = platform::process::Helper { own_group: true, die_with_parent: true, fd3: sound_way.as_ref().and_then(SoundWay::fd3), ..Default::default() };
    platform::process::helper(&mut cmd, h);
    cmd.stdin(Stdio::piped()).stdout(Stdio::null()).stderr(Stdio::piped());
    let spawned = platform::process::spawn(&mut cmd, h);
    // The sound's writing end, the parent's; its reading end is FFmpeg's alone now.
    let sound_to = sound_way.map(SoundWay::spawned);
    let mut child = spawned.context(tx!("starting ffmpeg"))?;
    sh.gate.started(child.id() as i32);
    let mut stderr = child.stderr.take().expect("stderr");
    let said = std::thread::spawn(move || {
        let mut s = String::new();
        let _ = stderr.read_to_string(&mut s);
        s
    });
    let stdin = child.stdin.take().expect("stdin");
    let fed = match (picture, sound_to) {
        (Some((pic, v)), Some(sound_to)) => std::thread::scope(|scope| {
            let stop = sound_to.stopper();
            let sound = scope.spawn(|| feed(sh, id, work, cancel, sound_to.open()?, false));
            let fed = feed_picture(sh, id, pic, &v.pix_fmt, cancel, stdin);
            if fed.is_err() {
                // FFmpeg is stopped, so the sound's thread is not left writing to it (nor
                // waiting for it to open the sound's pipe).
                sh.gate.cancel();
                stop();
            }
            let sound = sound.join().unwrap_or_else(|_| Err(anyhow!("the sound's thread stopped unexpectedly")));  // not text
            fed.and(sound)
        }),
        _ => feed(sh, id, work, cancel, stdin, true),
    };
    if fed.is_err() {
        sh.gate.cancel();
    }
    let status = child.wait().context(tx!("waiting for ffmpeg"))?;
    let said = said.join().unwrap_or_default();
    // FFmpeg's own error says more than the pipe it closed on us.
    if !status.success() && !cancel.load(Ordering::SeqCst) && fed.is_err() && !said.trim().is_empty() {
        bail!(tx!("ffmpeg: {said}", said = said.lines().last().unwrap_or_default()));
    }
    fed?;
    if !status.success() {
        bail!(match said.lines().last() { Some(last) => tx!("ffmpeg: {last}"), None => tx!("ffmpeg: it stopped with an error") });
    }
    Ok(())
}

/// Hold still while a background render should; FFmpeg too, and said so, if `gate`.
fn hold(sh: &Shared, id: u64, cancel: &AtomicBool, gate: bool) {
    if !held(sh) {
        return;
    }
    if gate {
        sh.gate.pause();
        update(sh, id, |v| v.state = "held");
    }
    while held(sh) && !cancel.load(Ordering::SeqCst) {
        std::thread::sleep(Duration::from_millis(5));
    }
    if gate {
        sh.gate.resume();
        update(sh, id, |v| v.state = "rendering");
    }
}

/// Progress: `done` of the whole after `spent` working.
fn progress(sh: &Shared, id: u64, done: f64, spent: Duration) {
    let secs = spent.as_secs_f64();
    update(sh, id, |v| {
        v.done = done;
        v.seconds = secs;
        v.seconds_left = if done > 0.01 { secs / done * (1.0 - done) } else { 0.0 };
    });
}

/// Where an item render's alpha goes, beside its picture: "<name>.alpha.mov".
pub fn alpha_path(path: &Path) -> PathBuf {
    path.with_extension("alpha.mov")
}

/// FFmpeg's arguments for an item render's alpha: 16-bit gray frames in, FFV1 out, as
/// ingest keeps alpha elements.
fn alpha_args(pic: &Picture, part: &Path) -> Vec<String> {
    let mut args = strings(&["-hide_banner", "-loglevel", "error", "-nostats", "-y", "-f", "rawvideo", "-pix_fmt", "gray16le"]);
    args.extend(["-s".into(), format!("{}x{}", pic.size.0, pic.size.1), "-framerate".into(), format!("{}/{}", pic.rate.num, pic.rate.den), "-i".into(), "pipe:0".into()]);
    args.extend(strings(&["-c:v", "ffv1", "-level", "3", "-g", "1", "-slices", "16", "-slicecrc", "0", "-pix_fmt", "gray16le", "-f", "mov"]));
    args.push(part.display().to_string());
    args
}

fn feed_picture_alpha(sh: &Shared, id: u64, pic: &Picture, pix_fmt: &str, cancel: &AtomicBool, to: std::process::ChildStdin, alpha: Option<std::process::ChildStdin>) -> Result<()> {
    let gpu = crate::output_picture::gpu(&sh.gpu)?;
    let total = (pic.to - pic.from).max(1) as f64;
    let t0 = Instant::now();
    let paused = std::cell::Cell::new(Duration::ZERO);
    let step = || {
        ensure!(!cancel.load(Ordering::SeqCst), tx!("canceled"));
        let h = Instant::now();
        hold(sh, id, cancel, true);
        paused.set(paused.get() + h.elapsed());
        Ok(())
    };
    crate::output_picture::feed_with_alpha(gpu, pic, pix_fmt, to, alpha, step, |frames| progress(sh, id, frames as f64 / total, t0.elapsed() - paused.get()))
}

fn feed_picture(sh: &Shared, id: u64, pic: &Picture, pix_fmt: &str, cancel: &AtomicBool, to: std::process::ChildStdin) -> Result<()> {
    let gpu = crate::output_picture::gpu(&sh.gpu)?;
    let total = (pic.to - pic.from).max(1) as f64;
    let t0 = Instant::now();
    // Time held still is not time spent rendering.
    let paused = std::cell::Cell::new(Duration::ZERO);
    let step = || {
        ensure!(!cancel.load(Ordering::SeqCst), tx!("canceled"));
        let h = Instant::now();
        hold(sh, id, cancel, true);
        paused.set(paused.get() + h.elapsed());
        Ok(())
    };
    crate::output_picture::feed(gpu, pic, pix_fmt, to, step, |frames| progress(sh, id, frames as f64 / total, t0.elapsed() - paused.get()))
}

/// The mix into `to`, block by block; `report` says progress and holds FFmpeg (the sound
/// alone), else it only holds still with the picture.
/// FFmpeg's sound input when it is its fd 3 (Unix), and the name the arguments are given
/// where there is no sound pipe.
const SOUND_FD3: &str = "pipe:3";

/// How the sound reaches FFmpeg beside the picture on its standard input. Unix: a pipe, its
/// reading end FFmpeg's fd 3. Windows: a named pipe of the engine's own (only this user may
/// open it, local only: platform::duplex), named for this export, which FFmpeg opens by its
/// name as it opens a file; the engine waits for it to, then writes the mix.
enum SoundWay {
    #[cfg(unix)]
    Fd3(std::io::PipeReader, std::io::PipeWriter),
    #[cfg(windows)]
    Named(platform::duplex::Listener, String),
}

/// The engine's end of the sound's way, once FFmpeg is started.
enum SoundTo {
    #[cfg(unix)]
    Fd3(std::io::PipeWriter),
    #[cfg(windows)]
    Named(platform::duplex::Listener),
}

impl SoundWay {
    fn new() -> Result<SoundWay> {
        #[cfg(unix)]
        {
            let (r, w) = std::io::pipe().context("a pipe for the sound")?;  // not text
            Ok(SoundWay::Fd3(r, w))
        }
        #[cfg(windows)]
        {
            static N: std::sync::atomic::AtomicU64 = std::sync::atomic::AtomicU64::new(0);
            let at = std::env::temp_dir().join(format!("editbrain-sound-{}-{}", std::process::id(), N.fetch_add(1, Ordering::SeqCst)));
            let l = platform::duplex::Listener::bind(&at).context("a pipe for the sound")?;  // not text
            Ok(SoundWay::Named(l, platform::ipc::pipe_name(&at)))
        }
        #[cfg(not(any(unix, windows)))]
        bail!(tx!("exporting picture with sound isn't available on this system yet"))
    }

    /// FFmpeg's sound input.
    fn input(&self) -> &str {
        match self {
            #[cfg(unix)]
            SoundWay::Fd3(..) => SOUND_FD3,
            #[cfg(windows)]
            SoundWay::Named(_, name) => name,
        }
    }

    /// The descriptor FFmpeg is given as its fd 3, if this way has one.
    fn fd3(&self) -> Option<i32> {
        match self {
            #[cfg(unix)]
            SoundWay::Fd3(r, _) => {
                use std::os::fd::AsRawFd;
                Some(r.as_raw_fd())
            }
            #[cfg(windows)]
            SoundWay::Named(..) => None,
        }
    }

    /// FFmpeg started: the reading end, FFmpeg's alone now, let go of.
    fn spawned(self) -> SoundTo {
        match self {
            #[cfg(unix)]
            SoundWay::Fd3(r, w) => {
                drop(r);
                SoundTo::Fd3(w)
            }
            #[cfg(windows)]
            SoundWay::Named(l, _) => SoundTo::Named(l),
        }
    }
}

impl SoundTo {
    /// What wakes `open` if FFmpeg will never open the sound's pipe (it stopped first).
    fn stopper(&self) -> impl Fn() + Send + Sync + 'static {
        #[cfg(windows)]
        let closer = match self {
            SoundTo::Named(l) => Some(l.closer()),
        };
        #[cfg(not(windows))]
        let closer: Option<()> = None;
        move || {
            #[cfg(windows)]
            if let Some(c) = &closer {
                c.close();
            }
            let _ = &closer;
        }
    }

    /// Where the mix is written: on Windows once FFmpeg has opened the pipe.
    fn open(self) -> Result<Box<dyn Write + Send>> {
        match self {
            #[cfg(unix)]
            SoundTo::Fd3(w) => Ok(Box::new(w)),
            #[cfg(windows)]
            SoundTo::Named(l) => {
                let pipe = l.accept().ok_or_else(|| anyhow!(tx!("ffmpeg stopped before it took the sound")))?.context(tx!("ffmpeg taking the sound"))?;
                Ok(Box::new(PipeWrite(pipe)))
            }
        }
    }
}

/// A viewer pipe written as a stream (platform::duplex's writes, each whole).
#[cfg(windows)]
struct PipeWrite(platform::duplex::Pipe);

#[cfg(windows)]
impl Write for PipeWrite {
    fn write(&mut self, buf: &[u8]) -> std::io::Result<usize> {
        self.0.write_all(buf)?;
        Ok(buf.len())
    }
    fn flush(&mut self) -> std::io::Result<()> {
        Ok(())
    }
}

fn feed(sh: &Shared, id: u64, work: &Work, cancel: &AtomicBool, mut to: impl Write, report: bool) -> Result<()> {
    let total = (work.to - work.from).max(1) as f64;
    let (mut planes, mut scratch) = (Vec::new(), Vec::new());
    let wide = work.preset.audio.mix_layout().is_ok_and(|l| l.channels() > 2);
    let ch = if wide { work.tracks.len().max(1) } else { 2 };
    let mut buf = vec![0f32; BLOCK * ch];
    let mut bytes = Vec::with_capacity(BLOCK * 4 * ch);
    let mut spent = Duration::ZERO;
    let mut at = work.from;
    while at < work.to {
        if cancel.load(Ordering::SeqCst) {
            bail!(tx!("canceled"));
        }
        if held(sh) {
            hold(sh, id, cancel, report);
            continue;
        }
        let t0 = Instant::now();
        let n = BLOCK.min((work.to - at) as usize);
        if wide {
            audio::engine::read_channels(&work.tracks, at, &mut buf[..ch * n], &mut planes, &mut scratch)?;
        } else {
            audio::engine::mix_range(&work.tracks, &work.gains, at, &mut buf[..2 * n], &mut planes, &mut scratch)?;
        }
        bytes.clear();
        for s in &buf[..ch * n] {
            bytes.extend_from_slice(&s.to_le_bytes());
        }
        to.write_all(&bytes).context(tx!("ffmpeg stopped taking the sound"))?;
        at += n as i64;
        spent += t0.elapsed();
        if report {
            progress(sh, id, (at - work.from) as f64 / total, spent);
        }
    }
    drop(to);
    Ok(())
}

/// Where a file is written until it is whole.
fn part_path(path: &Path) -> PathBuf {
    let mut s = path.as_os_str().to_owned();
    s.push(".part");
    PathBuf::from(s)
}

/// "<sequence> <preset>.<ext>" in `folder`, numbered past any file there or queued.
pub fn file_for(folder: &Path, sequence: &str, preset: &Preset, taken: &[PathBuf]) -> PathBuf {
    let stem = ingest::names::file_stem(&format!("{sequence} {}", preset.name), "render");
    let free = |p: &PathBuf| !p.exists() && !part_path(p).exists() && !taken.contains(p);
    let first = folder.join(format!("{stem}.{}", preset.ext));
    if free(&first) {
        return first;
    }
    (2..).map(|n| folder.join(format!("{stem} {n}.{}", preset.ext))).find(free).expect("a free name")
}

/// What to know before rendering `seconds` of this preset: a platform limit passed.
pub fn limits_note(p: &Preset, seconds: f64, rate: f64) -> String {
    let mut out = Vec::new();
    if let Some(max) = p.limits.seconds
        && seconds > max
    {
        out.push(format!("{} is over {}'s length limit of {}", clock(seconds), p.name, clock(max)));
    }
    let bits = |b: &Option<String>| b.as_deref().and_then(parse_bitrate);
    let video = p.video.as_ref().and_then(|v| if rate > 30.5 { bits(&v.bitrate_high).or(bits(&v.bitrate)) } else { bits(&v.bitrate) });
    if let (Some(max), Some(v), Some(a)) = (p.limits.bytes, video, bits(&p.audio.bitrate)) {
        let bytes = (v + a) * seconds / 8.0;
        if bytes > max as f64 {
            out.push(format!("about {:.0} MB is over {}'s size limit of {:.0} MB", bytes / 1e6, p.name, max as f64 / 1e6));
        }
    }
    out.join("; ")
}

fn clock(s: f64) -> String {
    let s = s.round() as i64;
    format!("{}:{:02}", s / 60, s % 60)
}

/// "8M", "384k", "1500000": bits a second.
fn parse_bitrate(s: &str) -> Option<f64> {
    let s = s.trim();
    let (n, m) = match s.chars().last()? {
        'k' | 'K' => (&s[..s.len() - 1], 1e3),
        'M' | 'm' => (&s[..s.len() - 1], 1e6),
        _ => (s, 1.0),
    };
    n.parse::<f64>().ok().map(|n| n * m)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn names_are_numbered_past_what_is_there() {
        let dir = std::env::temp_dir().join(format!("eb-output-{}", std::process::id()));
        std::fs::create_dir_all(&dir).unwrap();
        let p = builtin().into_iter().find(|p| p.name == "WAV stereo").unwrap();
        let a = file_for(&dir, "cut/1", &p, &[]);
        assert_eq!(a.file_name().unwrap(), "cut-1 WAV stereo.wav");
        std::fs::write(&a, b"").unwrap();
        let b = file_for(&dir, "cut/1", &p, &[]);
        assert_eq!(b.file_name().unwrap(), "cut-1 WAV stereo 2.wav");
        assert_eq!(file_for(&dir, "cut/1", &p, &[b.clone()]).file_name().unwrap(), "cut-1 WAV stereo 3.wav");
        std::fs::remove_dir_all(&dir).unwrap();
    }

    #[test]
    fn limits_are_warned_of() {
        let x = builtin().into_iter().find(|p| p.name.starts_with("X,")).unwrap();
        assert_eq!(limits_note(&x, 60.0, 24.0), "");
        let n = limits_note(&x, 600.0, 24.0);
        assert!(n.contains("length limit of 2:20") && n.contains("size limit"), "{n}");
        assert_eq!(parse_bitrate("384k"), Some(384e3));
    }
}

#[cfg(test)]
mod eight_bit_tests {
    #[test]
    fn ten_bit_planes_round_to_eight() {
        // One pixel a value: G = v, B = 0, R = 1023 - v.
        let n = 1024;
        let mut planes = vec![0u8; n * 2 * 3];
        for v in 0..n {
            planes[v * 2..v * 2 + 2].copy_from_slice(&(v as u16).to_le_bytes());
            planes[(2 * n + v) * 2..(2 * n + v) * 2 + 2].copy_from_slice(&((1023 - v) as u16).to_le_bytes());
        }
        let out = super::rgb24_of_gbrp10(&planes, n);
        for v in 0..n {
            let want_g = v as f64 * 255.0 / 1023.0;
            assert!((out[v * 3 + 1] as f64 - want_g).abs() <= 0.5 + 1e-9, "G {v}: {} for {want_g}", out[v * 3 + 1]);
            assert!((out[v * 3] as f64 - (1023 - v) as f64 * 255.0 / 1023.0).abs() <= 0.5 + 1e-9);
            assert_eq!(out[v * 3 + 2], 0);
        }
    }
}
