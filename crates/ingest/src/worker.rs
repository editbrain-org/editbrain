//! Job processing: probe, plan, transcode at low priority, validate, catalog.

use text::tx;
use std::fs::File;
use std::io::Read;
use std::path::{Path, PathBuf};
use std::process::Command;
use std::time::Instant;

use anyhow::{Context, Result};

use crate::catalog::{AlphaIndex, Catalog, Job, JobState, MediaRecord};
use crate::plan::{self, Plan};
use crate::probe::{self, h273_matrix, h273_primaries, h273_transfer};
use crate::validate::{SoundValidated, Validated, validate, validate_alpha, validate_sound};

/// What happened to one job.
pub enum Outcome {
    Done { media: i64, note: Option<String> },
    Rejected(String),
    Failed(String),
    /// Asked to stop part way: nothing kept of it.
    Cancelled,
    /// Not begun: its copy would leave less free on the library's drive than is kept
    /// there. `need` is the bytes it was expected to take.
    Full { need: u64, why: String },
}

/// What a job that found no room on its drive is said to be, before why.
pub const FULL: &str = "no room on its drive";

/// Each storage destination's folder and the gigabytes kept free on its drive, as the
/// engine's storage table says: a copy that would go past that is not begun.
static KEEP: std::sync::Mutex<Vec<(PathBuf, f64)>> = std::sync::Mutex::new(Vec::new());

/// The storage table as ingest keeps to it.
pub fn set_keep_free(rows: Vec<(PathBuf, f64)>) {
    *KEEP.lock().unwrap() = rows;
}

/// Bytes free to an ordinary user on the drive holding `path`.
fn free_bytes(path: &Path) -> Option<u64> {
    platform::fs::free_bytes(path)
}

/// Full, if `need` more bytes in `library` would leave less free than its drive keeps.
fn no_room(library: &Path, need: u64) -> Option<Outcome> {
    let keep = KEEP.lock().unwrap().iter().filter(|(root, _)| library.starts_with(root)).map(|(_, gb)| *gb).fold(0.0, f64::max);
    let free = free_bytes(library)?;
    let gb = |b: f64| b / 1e9;
    (free as f64 - (need as f64) < keep * 1e9).then(|| Outcome::Full {
        need,
        why: format!("it needs about {:.1} GB, and {:.1} GB is free with {keep:.0} GB kept free", gb(need as f64), gb(free as f64)),
    })
}

/// A copied picture's timecode, written by a second copy when the first left it out:
/// FFmpeg's QuickTime writer writes none for a stream whose source says no average frame
/// rate (ProRes in Avid's MXF), and the QuickTime file made gives one.
fn timecode_written(part: &Path, t: &plan::Transcode, stop: Stop) -> Result<()> {
    use std::ffi::OsString;
    if probe::probe(part).is_ok_and(|p| p.timecode.is_some()) {
        return Ok(());
    }
    let name = part.file_name().map(|n| n.to_string_lossy().into_owned()).unwrap_or_default();
    let again = part.with_file_name(format!("{name}.timecode"));
    let mut args: Vec<OsString> = ["-nostdin", "-hide_banner", "-loglevel", "error", "-y", "-i"].map(OsString::from).to_vec();
    args.push(part.into());
    args.extend(["-map", "0", "-c", "copy", "-timecode"].map(OsString::from));
    args.push(OsString::from(&t.timecode));
    if let Some(reel) = &t.reel {
        args.extend(["-metadata:s:v:0".into(), OsString::from(format!("reel_name={reel}"))]);
    }
    args.extend(["-f".into(), "mov".into(), again.clone().into_os_string()]);
    let ran = run_ffmpeg(&args, None, false, &|_| {}, stop).and_then(|_| Ok(std::fs::rename(&again, part)?));
    if ran.is_err() {
        let _ = std::fs::remove_file(&again);
    }
    ran
}

/// Bytes a copy is expected to take: DNxHR at its profile's bits a pixel (as Avid
/// publishes them, a tenth over), and 24-bit 48 kHz sound per track.
fn expected_bytes(t: &plan::Transcode, v: &probe::VideoStream, seconds: f64, source_bytes: u64) -> u64 {
    let sound = t.audio.len() as f64 * 48_000.0 * 3.0 * seconds;
    if t.copy_video {
        return (source_bytes as f64 * 1.1 + sound) as u64;
    }
    let bpp = match t.profile.as_str() {
        "dnxhr_lb" => 0.75,
        "dnxhr_sq" => 2.4,
        "dnxhr_444" => 7.2,
        _ => 3.6,
    };
    let fps = t.rate.0 as f64 / t.rate.1.max(1) as f64;
    let picture = v.display_width() as f64 * v.height as f64 * fps * seconds * bpp / 8.0 * if t.alpha.is_some() { 1.5 } else { 1.0 };
    (picture * 1.1 + sound) as u64
}

/// How hard a job works. Gently, as ingest always has: FFmpeg at the lowest priority,
/// decoding on the processor, out of the way of editing. Fast-tracked (the jobs pop-up's
/// "Fast-track: I'm not editing"): at normal
/// priority, and a camera file's picture decoded on the graphics card (FFmpeg's CUDA
/// hwaccel, NVDEC), done again on the processor if that fails. FFmpeg decodes on the
/// processor by itself what the card can't (DNxHR, ProRes, 4:2:2 H.264).
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct How {
    /// FFmpeg's -threads.
    pub threads: usize,
    pub fast: bool,
}

impl How {
    pub fn gentle(threads: usize) -> How {
        How { threads, fast: false }
    }
}

/// What gives ingest the long-GOP helper when it is on (the engine's, set once as it
/// starts), so a long-GOP file is cut at once while its copy is made.
static SERVING: std::sync::OnceLock<Box<dyn Fn() -> Option<std::sync::Arc<lgproto::Helper>> + Send + Sync>> = std::sync::OnceLock::new();

/// Ingest given the long-GOP helper by `f`: the helper while it is on, else None.
pub fn serve_with(f: impl Fn() -> Option<std::sync::Arc<lgproto::Helper>> + Send + Sync + 'static) {
    let _ = SERVING.set(Box::new(f));
}

fn serving() -> Option<std::sync::Arc<lgproto::Helper>> {
    SERVING.get().and_then(|f| f())
}

/// Said by run_ffmpeg when asked to stop.
const STOPPED: &str = "ingest canceled";

pub fn hash_file(path: &Path) -> Result<String> {
    let mut f = File::open(path)?;
    let mut h = blake3::Hasher::new();
    let mut buf = vec![0u8; 1 << 20];
    loop {
        let n = f.read(&mut buf)?;
        if n == 0 {
            break;
        }
        h.update(&buf[..n]);
    }
    Ok(h.finalize().to_hex().to_string())
}

/// A file usable as it is copied into the library's media folder, unchanged (Ingest.copy):
/// where its copy is, or how the job ended instead (no room, stopped).
fn copy_as_it_is(library: &Path, job: &Job, src: &Path, stop: &dyn Fn() -> bool) -> Result<std::result::Result<PathBuf, Outcome>> {
    use std::io::{Read, Write};
    let size = std::fs::metadata(src).map_or(0, |m| m.len());
    if let Some(full) = no_room(library, size) {
        return Ok(Err(full));
    }
    let (part, out) = output_paths(library, job);
    // An MXF file stays one by name too.
    let out = if crate::mxf::is_mxf(src) { out.with_extension("mxf") } else { out };
    let copied = (|| -> Result<bool> {
        let (mut from, mut to) = (std::fs::File::open(src)?, std::fs::File::create(&part)?);
        let mut buf = vec![0u8; 4 << 20];
        loop {
            if stop() {
                return Ok(false);
            }
            let n = from.read(&mut buf)?;
            if n == 0 {
                break;
            }
            to.write_all(&buf[..n])?;
        }
        to.sync_all()?;
        Ok(true)
    })();
    match copied {
        Ok(true) => {
            std::fs::rename(&part, &out)?;
            Ok(Ok(out))
        }
        Ok(false) => {
            let _ = std::fs::remove_file(&part);
            Ok(Err(Outcome::Failed("stopped".into())))
        }
        Err(e) => {
            let _ = std::fs::remove_file(&part);
            Ok(Err(Outcome::Failed(format!("copying it into the library: {e:#}"))))
        }
    }
}

fn output_paths(library: &Path, job: &Job) -> (PathBuf, PathBuf) {
    let stem = crate::names::file_stem(&job.source.file_stem().map(|s| s.to_string_lossy().into_owned()).unwrap_or_default(), "media");
    let dir = library.join("media");
    // A name of its own, whatever is there: ingested again, the one it replaces is kept
    // till it is; and a file of that name put there by hand, or left by a catalog that was
    // here before, is never written over.
    let mut name = format!("{:05}_{stem}.mov", job.id);
    let mut n = 1;
    while dir.join(&name).exists() {
        n += 1;
        name = format!("{:05}_{stem}-{n}.mov", job.id);
    }
    (dir.join(format!(".{name}.part")), dir.join(name))
}

/// Where a picture's alpha element is written and kept: beside it, `<name>.alpha.mov`.
fn alpha_paths(out: &Path) -> (PathBuf, PathBuf) {
    let stem = out.file_stem().map(|s| s.to_string_lossy().into_owned()).unwrap_or_default();
    let name = format!("{stem}.alpha.mov");
    (out.with_file_name(format!(".{name}.part")), out.with_file_name(name))
}

/// Whether an alpha element is opaque in every frame (a source that only says it has
/// alpha): decoded here, stopping at the first frame with any transparency.
fn opaque_throughout(path: &Path, ix: &crate::mov::VideoIndex, extradata: &[u8], width: u32, height: u32, grey: &str, threads: usize) -> Result<bool> {
    use platform::fs::ReadAt;
    let grey: &'static str = if grey == "gray" { "gray" } else { "gray16le" };
    let mut dec = decode::AlphaDecoder::new(width, height, grey, extradata, threads).map_err(|e| anyhow::anyhow!("{e}"))?;
    let file = File::open(path)?;
    let mut packet = Vec::new();
    let mut out = vec![0u8; dec.bytes()];
    for (n, (&offset, &size)) in ix.offsets.iter().zip(&ix.sizes).enumerate() {
        packet.resize(size as usize, 0);
        file.read_exact_at(&mut packet, offset)?;
        dec.decode(n as i64, &packet, &mut out).map_err(|e| anyhow::anyhow!("{e}"))?;
        let opaque = if grey == "gray" { out.iter().all(|&a| a == 255) } else { out.as_chunks::<2>().0.iter().all(|a| u16::from_le_bytes(*a) == u16::MAX) };
        if !opaque {
            return Ok(false);
        }
    }
    Ok(true)
}

/// How far a job has got, 0 to 1, called as it goes.
pub type Progress<'a> = &'a (dyn Fn(f64) + Sync);

/// Whether a job has been asked to stop, asked as it goes.
pub type Stop<'a> = &'a (dyn Fn() -> bool + Sync);

/// Run FFmpeg at the lowest CPU priority (at the caller's own when `fast`), in its own
/// process group so a Ctrl-C in the terminal doesn't reach it, and killed if this
/// process dies; how far it has got through `seconds` of source told to `progress` as
/// it goes (FFmpeg's -progress).
fn run_ffmpeg(args: &[std::ffi::OsString], seconds: Option<f64>, fast: bool, progress: Progress, stop: Stop) -> Result<()> {
    run_ffmpeg_fed(args, seconds, fast, progress, stop, None::<fn(std::process::ChildStdin) -> Result<()>>).map(|_| ())
}

/// `run_ffmpeg`, with `feed` writing FFmpeg's standard input on a thread of its own
/// (a raw clip's developed frames); what it returns, once both are done. Its error is
/// the one told when both fail: FFmpeg's is then only that its input ended.
fn run_ffmpeg_fed<T: Send>(
    args: &[std::ffi::OsString],
    seconds: Option<f64>,
    fast: bool,
    progress: Progress,
    stop: Stop,
    feed: Option<impl FnOnce(std::process::ChildStdin) -> Result<T> + Send>,
) -> Result<Option<T>> {
    use std::io::BufRead;
    let mut cmd = Command::new("ffmpeg");
    cmd.args(["-progress", "pipe:1", "-nostats"]);
    cmd.args(args);
    let h = platform::process::Helper { low_priority: !fast, own_group: true, die_with_parent: true, fd3: None };
    platform::process::helper(&mut cmd, h);
    cmd.stdout(std::process::Stdio::piped()).stderr(std::process::Stdio::piped());
    if feed.is_some() {
        cmd.stdin(std::process::Stdio::piped());
    }
    let mut child = platform::process::spawn(&mut cmd, h).context(tx!("starting ffmpeg"))?;
    let stdin = child.stdin.take();
    std::thread::scope(|scope| {
    let fed = feed.zip(stdin).map(|(f, stdin)| scope.spawn(move || f(stdin)));
    let mut stderr = child.stderr.take().expect("piped");
    let errors = std::thread::spawn(move || {
        let mut s = Vec::new();
        let _ = std::io::Read::read_to_end(&mut stderr, &mut s);
        s
    });
    let mut stopped = false;
    for line in std::io::BufReader::new(child.stdout.take().expect("piped")).lines().map_while(Result::ok) {
        if !stopped && stop() {
            // Its own process group: FFmpeg and anything it started.
            let _ = platform::process::signal_group(child.id(), platform::process::Signal::Kill);
            stopped = true;
        }
        // out_time_us (out_time_ms is microseconds too, in older FFmpeg).
        if let (Some(total), Some(us)) = (seconds.filter(|t| *t > 0.0), line.strip_prefix("out_time_us=").or_else(|| line.strip_prefix("out_time_ms="))) {
            if let Ok(us) = us.trim().parse::<f64>() {
                progress((us / 1e6 / total).clamp(0.0, 1.0));
            }
        }
    }
    let status = child.wait().context(tx!("waiting for ffmpeg"))?;
    let err = errors.join().unwrap_or_default();
    let fed = fed.map(|f| f.join().unwrap_or_else(|_| Err(anyhow::anyhow!("the feed stopped"))));  // not text
    if stopped || (!status.success() && stop()) {
        anyhow::bail!(STOPPED);
    }
    let fed = fed.transpose()?;
    if !status.success() {
        let err = String::from_utf8_lossy(&err);
        let tail: Vec<&str> = err.lines().rev().take(4).collect();
        anyhow::bail!(tx!("ffmpeg failed ({status}): {said}", said = tail.into_iter().rev().collect::<Vec<_>>().join(" | ")));
    }
    Ok(fed)
    })
}

/// FFmpeg's arguments with the input decoded on the graphics card (CUDA, NVDEC): the
/// frames come back to memory, so the filters and the encoder take them as before.
fn on_the_card(args: &[std::ffi::OsString]) -> Vec<std::ffi::OsString> {
    let mut out = Vec::with_capacity(args.len() + 2);
    let mut done = false;
    for a in args {
        if !done && a == "-i" {
            out.push("-hwaccel".into());
            out.push("cuda".into());
            done = true;
        }
        out.push(a.clone());
    }
    out
}

fn first_line(e: &anyhow::Error) -> String {
    format!("{e:#}").lines().next().unwrap_or_default().chars().take(160).collect()
}

/// Ingest one job: Done with the media it made (or, ingested again, replaced), else why
/// not. `stop` asked true part way stops it, nothing kept.
pub fn process(cat: &Catalog, library: &Path, job: &Job, how: How, progress: Progress, stop: Stop) -> Outcome {
    match process_inner(cat, library, job, how, progress, stop) {
        Ok(o @ Outcome::Done { .. }) => o,
        _ if stop() => Outcome::Cancelled,
        Ok(o) => o,
        Err(e) => Outcome::Failed(format!("{e:#}")),
    }
}

/// How a job ends in the catalog, from what processing it came to: (state, note,
/// media). Ingested again and not done, the media it was to replace stays, the job done
/// with it, the note saying why. Canceled is the catalog's `stopped`, not this.
pub fn ending(job: &Job, outcome: Outcome) -> (JobState, Option<String>, Option<i64>) {
    let (state, note, media) = match outcome {
        Outcome::Done { media, note } => (JobState::Done, note, Some(media)),
        Outcome::Rejected(why) => (JobState::Rejected, Some(why), None),
        Outcome::Failed(why) => (JobState::Failed, Some(why), None),
        Outcome::Cancelled => (JobState::Failed, Some(STOPPED.into()), None),
        Outcome::Full { why, .. } => (JobState::Failed, Some(format!("{FULL}: {why}")), None),
    };
    match (state, job.replaces) {
        (JobState::Done, _) | (_, None) => (state, note, media),
        (_, Some(was)) => (JobState::Done, Some(format!("ingesting again {}, the one there kept: {}", state.as_str(), note.unwrap_or_default())), Some(was)),
    }
}

/// A raw clip as developed (`develop_raw`): what the file made of it is ingested with.
struct Developed {
    kind: crate::raw::Kind,
    info: crate::raw::Info,
    /// The color space it was developed to (color::ColorSpace's id).
    space: &'static str,
    /// The width it was cropped to, if its own is not one CineForm takes.
    cropped: Option<u32>,
}

impl Developed {
    /// The file's frame timing, as the develop made it: every frame at the clip's rate
    /// (a clip of one frame has no spacing to measure).
    fn timing(&self) -> probe::Timing {
        probe::Timing { frames: self.info.frames, constant: true, fps: self.info.rate.0 as f64 / self.info.rate.1 as f64 }
    }
}

fn process_inner(cat: &Catalog, library: &Path, job: &Job, how: How, progress: Progress, stop: Stop) -> Result<Outcome> {
    let src = &job.source;
    let mut kind = crate::raw::kind(src);
    // An ARRI camera's MXF whose picture FFmpeg has no decoder for is ARRIRAW.
    if kind.is_none() && src.extension().is_some_and(|e| e.eq_ignore_ascii_case("mxf")) && crate::raw::arri_mxf(src) {
        let unread = probe::probe(src).ok().and_then(|p| p.video).is_none_or(|v| decode::PictureCodec::of_ffmpeg(&v.codec).is_none());
        if unread {
            kind = Some(crate::raw::Kind::Arri);
        }
    }
    match kind {
        Some(kind) => develop_raw(cat, library, job, kind, how, progress, stop),
        None => process_file(cat, library, job, src, None, how, progress, stop),
    }
}

/// A camera raw clip: developed by its maker's tool into a CineForm file in the library
/// (crate::raw), which is then ingested as any CineForm file is, its source the raw clip.
fn develop_raw(cat: &Catalog, library: &Path, job: &Job, kind: crate::raw::Kind, how: How, progress: Progress, stop: Stop) -> Result<Outcome> {
    use std::ffi::OsString;
    let tools = crate::raw::Tools::read();
    if let Err(why) = tools.has(kind) {
        return Ok(Outcome::Rejected(why));
    }
    let src = &job.source;
    let (_, out) = output_paths(library, job);
    let name = out.file_name().map(|n| n.to_string_lossy().into_owned()).unwrap_or_default();
    let dev = out.with_file_name(format!(".{name}.dev.mov"));
    let work = out.with_file_name(format!(".{name}.dev"));
    std::fs::create_dir_all(&work)?;
    let tidy = |keep: Option<&Path>| {
        let _ = std::fs::remove_dir_all(&work);
        for f in [&dev, &out] {
            if keep != Some(f.as_path()) {
                let _ = std::fs::remove_file(f);
            }
        }
    };
    let mut cropped = None;
    let made = (|| -> Result<std::result::Result<Developed, Outcome>> {
        let info = crate::raw::info(kind, &tools, src, &work)?;
        anyhow::ensure!(info.frames > 0, tx!("{tool} finds no frames in it", tool = kind.tool()));
        // About a byte a pixel as CineForm.
        let need = info.size.0 as u64 * info.size.1 as u64 * info.frames as u64;
        if let Some(full) = no_room(library, need) {
            return Ok(Err(full));
        }
        let mut args: Vec<OsString> = ["-hide_banner", "-loglevel", "error", "-y"].map(OsString::from).to_vec();
        args.extend(crate::raw::input_args(&info).into_iter().map(OsString::from));
        // A Blackmagic RAW or ProRes RAW clip's sound is in a QuickTime file FFmpeg reads.
        let sound = matches!(kind, crate::raw::Kind::Braw | crate::raw::Kind::ProResRaw) && probe::probe(src).is_ok_and(|p| !p.audio.is_empty());
        if sound {
            args.extend(["-i".into(), src.clone().into_os_string()]);
        }
        args.extend(["-map", "0:v", "-c:v", "cfhd", "-quality", "film3+", "-pix_fmt", "gbrp12le"].map(OsString::from));
        // CineForm's widths are multiples of 16: the odd columns go, evenly from each side.
        if let Some(w) = plan::cineform_width(info.size.0) {
            args.extend(["-vf".into(), OsString::from(format!("crop={w}:{}", info.size.1))]);
            cropped = Some(w);
        }
        if sound {
            args.extend(["-map", "1:a", "-c:a", "pcm_s24le"].map(OsString::from));
        }
        if !info.timecode.is_empty() {
            args.extend(["-timecode".into(), OsString::from(&info.timecode)]);
        }
        args.extend(["-f".into(), "mov".into(), dev.clone().into_os_string()]);
        let seconds = info.frames as f64 * info.rate.1 as f64 / info.rate.0 as f64;
        let fast = how.fast;
        let space = run_ffmpeg_fed(&args, Some(seconds), fast, progress, stop, Some(|to| crate::raw::develop(kind, &tools, src, &info, &work, fast, to, stop)))?.expect("fed");
        Ok(Ok(Developed { kind, info, space, cropped }))
    })();
    let developed = match made {
        Ok(Ok(d)) => d,
        Ok(Err(outcome)) => {
            tidy(None);
            return Ok(outcome);
        }
        Err(e) => {
            tidy(None);
            return Err(e);
        }
    };
    // In the house format already (no sound, or sound as the library keeps it), the file
    // made is the library's; else its picture is copied beside sound made anew.
    let as_it_is = probe::probe(&dev).is_ok_and(|p| plan::plan_developed(&p, Some(developed.timing())) == Plan::IndexInPlace);
    let file = if as_it_is {
        std::fs::rename(&dev, &out)?;
        out.clone()
    } else {
        dev.clone()
    };
    let outcome = process_file(cat, library, job, &file, Some(&developed), how, &|_| {}, stop);
    let kept = matches!(outcome, Ok(Outcome::Done { .. })) && as_it_is;
    tidy(kept.then_some(out.as_path()));
    outcome
}

/// Ingest `src`: the job's source, or the file a raw source was developed into (`from`).
fn process_file(cat: &Catalog, library: &Path, job: &Job, src: &Path, from: Option<&Developed>, how: How, progress: Progress, stop: Stop) -> Result<Outcome> {
    let threads = how.threads;
    let src = &src.to_path_buf();
    let (p, listed) = match probe::probe_small(src) {
        Ok(p) => p,
        Err(e) => return Ok(Outcome::Rejected(format!("{e:#}"))),
    };
    // ProRes RAW is told by what the file says of its picture, not by its name: developed.
    if from.is_none() && p.video.as_ref().is_some_and(crate::raw::prores_raw) {
        return develop_raw(cat, library, job, crate::raw::Kind::ProResRaw, how, progress, stop);
    }
    let timing = match (&p.video, from) {
        (_, Some(d)) => Some(d.timing()),
        (Some(v), None) => match &listed {
            Some(l) => probe::timing_of(l, v).ok(),
            None => probe::scan_timing(src, v).ok(),
        },
        (None, None) => None,
    };
    let mut plan = if from.is_some() { plan::plan_developed(&p, timing) } else { plan::plan(&p, timing) };
    // An MXF file the reader cannot follow (Avid files with a header written over, a
    // wrapping it does not know) is made anew in the library, as any MXF was before the
    // engine read them where they are; the gate's answer for one it can is kept.
    let mxf = plan == Plan::IndexInPlace && p.format.split(',').any(|f| f == "mxf");
    let (mut checked, mut checked_sound, mut not_read) = (None, None, None);
    if mxf {
        let failed = if p.video.is_some() {
            validate(src, None).map(|v| checked = Some(v)).err()
        } else {
            validate_sound(src).map(|v| checked_sound = Some(v)).err()
        };
        if let Some(e) = failed {
            not_read = Some(format!("not read where it is ({e:#})"));
            plan = plan::plan_made(&p, timing);
        }
    }
    cat.set_plan(job.id, &serde_json::to_string(&plan)?)?;

    if p.video.is_none() {
        let channels = channels(&p, &plan, src)?;
        return process_sound(cat, library, job, how, &plan, channels, p.duration, progress, stop, checked_sound, not_read);
    }
    let mut notes: Vec<String> = not_read.into_iter().collect();
    if let Some(d) = from {
        let space = color::ColorSpace::parse(d.space).map_or(d.space, |c| c.label());
        notes.push(format!("{} developed by {} to {space}, kept as 12-bit CineForm", d.kind.label(), d.kind.tool()));
        if (d.info.pixel_aspect - 1.0).abs() > 0.01 {
            notes.push(format!("its pixels are {} times as wide as they are high (an anamorphic lens): kept as recorded", d.info.pixel_aspect));
        }
        if let Some(w) = d.cropped {
            notes.push(format!("{}x{} cropped to {w}x{} (CineForm's widths are multiples of 16)", d.info.size.0, d.info.size.1, d.info.size.1));
        }
        if d.info.sound_left > 0 {
            notes.push(format!("its {} sound channels are not brought in", d.info.sound_left));
        }
    }
    let channels = channels(&p, &plan, src)?;
    // A long-GOP file cut at once: in the bin now, its picture served by the long-GOP
    // helper; its copy made by this job queued again, which replaces it.
    if let Plan::Transcode(t) = &plan
        && job.replaces.is_none()
        && from.is_none()
        && plan::servable(t, p.video.as_ref().unwrap())
        && let Some(helper) = serving()
    {
        match serve_first(cat, library, job, &helper, t, &p, src, channels.clone(), how, progress, stop) {
            Ok(outcome) => return Ok(outcome),
            Err(e) => notes.push(format!("not cut at once ({}): copied first", first_line(&e))),
        }
    }
    // The helper on and a long-GOP file it does not serve: said, or the wait for its copy
    // reads as cut at once not working.
    if let Plan::Transcode(t) = &plan
        && job.replaces.is_none()
        && from.is_none()
        && serving().is_some()
        && let Some(why) = plan::copied_first(t, p.video.as_ref().unwrap())
    {
        notes.push(format!("not cut at once, because {why}: copied first"));
    }
    let mut alpha = None;
    let (validated, path, in_place, conformed_from, deinterlaced) = match &plan {
        Plan::Reject(why) => return Ok(Outcome::Rejected(why.clone())),
        Plan::IndexInPlace if job.copy && !src.starts_with(library) => {
            // Copied into the library as it is (Ingest.copy), then indexed there.
            let out = match copy_as_it_is(library, job, src, stop)? {
                Ok(out) => out,
                Err(outcome) => return Ok(outcome),
            };
            notes.push("in spec, copied into the library as it is".to_string());
            match validate(&out, None) {
                Ok(v) => (v, out, false, None, false),
                Err(e) => {
                    let _ = std::fs::remove_file(&out);
                    return Ok(Outcome::Failed(format!("its copy failed validation: {e:#}")));
                }
            }
        }
        Plan::IndexInPlace => {
            if from.is_none() {
                notes.push("in spec, indexed in place".to_string());
            }
            match checked.take().map_or_else(|| validate(src, None), Ok) {
                // A file in the library's own folder (put there by hand) is its own copy.
                Ok(v) => (v, src.clone(), !src.starts_with(library), None, false),
                Err(e) => return Ok(Outcome::Failed(format!("source looked in spec but failed validation: {e:#}"))),
            }
        }
        Plan::Sound(_) => unreachable!("a picture's plan"),
        Plan::Transcode(t) => {
            let v = p.video.as_ref().unwrap();
            let size = std::fs::metadata(src).map_or(0, |m| m.len());
            if let Some(full) = no_room(library, expected_bytes(t, v, p.duration.unwrap_or(0.0), size)) {
                return Ok(full);
            }
            let (part, out) = output_paths(library, job);
            let (alpha_part, alpha_out) = alpha_paths(&out);
            let args = t.ffmpeg_args(src, v.index, threads, &part, t.alpha.as_ref().map(|_| alpha_part.as_path()));
            // Fast-tracked, the picture is decoded on the card; should that fail (no card,
            // no driver, a file it chokes on), it is done again on the processor.
            let on_card = how.fast && !t.copy_video && !t.still;
            let ran = if on_card {
                match run_ffmpeg(&on_the_card(&args), p.duration, true, progress, stop) {
                    Err(e) if !stop() => {
                        let _ = std::fs::remove_file(&part);
                        let _ = std::fs::remove_file(&alpha_part);
                        notes.push(format!("decoding on the graphics card failed, decoded on the processor ({})", first_line(&e)));
                        run_ffmpeg(&args, p.duration, true, progress, stop)
                    }
                    Err(e) => Err(e),
                    Ok(()) => {
                        notes.push("fast-tracked: decoded on the graphics card where it can".into());
                        Ok(())
                    }
                }
            } else {
                run_ffmpeg(&args, p.duration, how.fast, progress, stop)
            };
            let ran = ran.and_then(|_| if t.copy_video { timecode_written(&part, t, stop) } else { Ok(()) });
            // A conformed source whose last frames never decode (a screen recorder's closing
            // packet, timed after a gap): the picture made is those frames short of the
            // running time counted from its packets. Its sound is fitted to the picture
            // that is there: made again at that length. More than a second short is a
            // file that stopped decoding, and is left for the gate to refuse.
            let mut fitted = None;
            let ran = ran.and_then(|_| {
                if t.conformed_from.is_none() || t.still || t.copy_video {
                    return Ok(());
                }
                let made = crate::mov::video_index(&part)?.offsets.len() as i64;
                let short = t.frames - made;
                if made == 0 || short <= 0 || short * t.rate.1 as i64 > t.rate.0 as i64 {
                    return Ok(());
                }
                let mut again = t.as_ref().clone();
                again.frames = made;
                let _ = std::fs::remove_file(&part);
                let _ = std::fs::remove_file(&alpha_part);
                run_ffmpeg(&again.ffmpeg_args(src, v.index, threads, &part, t.alpha.as_ref().map(|_| alpha_part.as_path())), p.duration, how.fast, progress, stop)?;
                fitted = Some(short);
                Ok(())
            });
            let result = ran.and_then(|_| validate(&part, Some(&t.timecode))).and_then(|val| {
                let Some(grey) = &t.alpha else { return Ok((val, None)) };
                let vs = val.probe.video.as_ref().unwrap();
                let (ix, extra) = validate_alpha(&alpha_part, vs.width, vs.height, val.index.offsets.len(), grey)?;
                let opaque = opaque_throughout(&alpha_part, &ix, &extra, vs.width, vs.height, grey, threads)?;
                Ok((val, Some((ix, extra, grey.clone(), opaque))))
            });
            let (validated, made) = match result {
                Ok(val) => val,
                Err(e) => {
                    let _ = std::fs::remove_file(&part);
                    let _ = std::fs::remove_file(&alpha_part);
                    return Ok(Outcome::Failed(format!("{e:#}")));
                }
            };
            std::fs::rename(&part, &out)?;
            match made {
                Some((_, _, _, true)) => {
                    let _ = std::fs::remove_file(&alpha_part);
                    notes.push("its alpha is opaque throughout: none kept".into());
                }
                Some((ix, extradata, grey, false)) => {
                    std::fs::rename(&alpha_part, &alpha_out)?;
                    notes.push(format!("alpha element kept (lossless, {})", if grey == "gray" { "8-bit" } else { "16-bit" }));
                    if v.bit_depth() > 10 {
                        notes.push(format!("{}-bit picture taken to 10-bit", v.bit_depth()));
                    }
                    alpha = Some(AlphaIndex { path: alpha_out, pix_fmt: grey, offsets: ix.offsets, sizes: ix.sizes, extradata });
                }
                None => {}
            }
            if t.copy_video {
                notes.push("video copied, audio rewrapped".into());
            }
            if t.video_levels {
                notes.push("its R'G'B' is in video's range (as DaVinci Resolve writes CineForm): spread to the whole range".into());
            }
            if let Some(from) = &t.conformed_from {
                notes.push(format!("conformed {from} to {}/{}", t.rate.0, t.rate.1));
            }
            if let Some(short) = fitted {
                notes.push(format!("its last {short} frame{} gave no picture: the sound fitted to the picture", if short == 1 { "" } else { "s" }));
            }
            if t.deinterlace {
                notes.push(format!("deinterlaced ({})", v.field_order));
            }
            if t.still {
                notes.push("a still: it holds for as long as it is cut in".into());
            }
            if let Some((w, h)) = t.crop {
                let why = if t.still { "DNxHR's sizes are even" } else { "CineForm's widths are multiples of 16" };
                notes.push(format!("{}x{} cropped to {w}x{h} ({why})", v.width, v.height));
            }
            if t.dropped_audio_channels > 0 {
                notes.push(format!("dropped {} audio channels over the 24-track limit", t.dropped_audio_channels));
            }
            (validated, out, false, t.conformed_from.clone(), t.deinterlace)
        }
    };

    let source_hash = hash_file(&job.source)?;
    let roles: Vec<&str> = channels.iter().filter_map(|c| c.role.as_deref()).collect();
    if !roles.is_empty() {
        notes.push(format!("channels {}", roles.join(" ")));
    }
    let mut rec = record(&validated, path, &job.source, source_hash, in_place, conformed_from, deinterlaced);
    rec.still = matches!(&plan, Plan::Transcode(t) if t.still) || from.is_some_and(|d| d.info.frames == 1);
    if from.is_some() && rec.still {
        notes.push("a still: it holds for as long as it is cut in".into());
    }
    rec.channels = channels;
    rec.alpha = alpha;
    rec.camera = match from {
        Some(d) => crate::camera::Camera { make: None, model: Some(d.info.camera.clone()).filter(|c| !c.is_empty()), log: Some(d.space.to_string()) },
        None => crate::camera::camera(&p, src),
    };
    if let (Some(log), None) = (&rec.camera.log, from) {
        notes.push(format!("recorded in {}", color::ColorSpace::parse(log).map(|c| c.label()).unwrap_or(log)));
    }
    if stop() {
        return Ok(Outcome::Cancelled);
    }
    let media = cat.store_media(&rec, job.replaces)?;
    finish(cat, library, media, notes)
}

/// Where the sound of a long-GOP file cut at once is written and kept while its copy is
/// made: `<name>.sound.mov`, beside where the copy goes.
fn sound_paths(library: &Path, job: &Job) -> (PathBuf, PathBuf) {
    let (_, out) = output_paths(library, job);
    let name = format!("{}.sound.mov", out.file_stem().map(|s| s.to_string_lossy().into_owned()).unwrap_or_default());
    (out.with_file_name(format!(".{name}.part")), out.with_file_name(name))
}

/// A long-GOP file cut at once (`plan::servable`): its picture served by `helper` from
/// where it is, checked to be the copy's frames (as many, as big, in its pixel format), its
/// sound made into the library (the engine reads sound only from there), and cataloged so.
/// The job is then queued again by the engine, to make its copy and replace this.
#[allow(clippy::too_many_arguments)]
fn serve_first(cat: &Catalog, library: &Path, job: &Job, helper: &lgproto::Helper, t: &plan::Transcode, p: &probe::Probe, src: &Path, channels: Vec<crate::channels::Channel>, how: How, progress: Progress, stop: Stop) -> Result<Outcome> {
    let v = p.video.as_ref().unwrap();
    let f = helper.open(src, None, Some(&t.pix_fmt))?;
    let checked = (|| -> Result<()> {
        anyhow::ensure!(f.frames == t.frames, "the helper counts {frames} frames, and its copy will have {frames2}", frames = f.frames, frames2 = t.frames);  // not text
        anyhow::ensure!((f.width, f.height) == (v.width, v.height), "the helper's frames are {width}x{height}, and its copy's {width2}x{height2}", width = f.width, height = f.height, width2 = v.width, height2 = v.height);  // not text
        anyhow::ensure!(f.format == t.pix_fmt, "the helper's frames are {format}, and its copy's {pix_fmt}", format = f.format, pix_fmt = t.pix_fmt);  // not text
        let mut buf = Vec::new();
        helper.frame(f.file, 0, &mut buf)?;
        helper.frame(f.file, f.frames - 1, &mut buf)?;
        Ok(())
    })();
    let _ = helper.close(f.file);
    checked?;
    let rate = media::time::Rate { num: t.rate.0, den: t.rate.1 };
    let (path, in_place, samples) = if t.audio.is_empty() {
        // Nothing to make: the original stands for its file, never deleted.
        (src.to_path_buf(), true, None)
    } else {
        let sound = plan::SoundTranscode { audio: t.audio.clone(), dropped_audio_channels: t.dropped_audio_channels, samples: Some(rate.frame_to_sample(t.frames)) };
        if let Some(full) = no_room(library, (t.audio.len() as f64 * 48_000.0 * 3.0 * p.duration.unwrap_or(0.0) * 1.05) as u64) {
            return Ok(full);
        }
        let (part, out) = sound_paths(library, job);
        let made = run_ffmpeg(&sound.ffmpeg_args(src, how.threads, &part), p.duration, true, progress, stop).and_then(|_| validate_sound(&part));
        let validated = match made {
            Ok(v) => v,
            Err(e) => {
                let _ = std::fs::remove_file(&part);
                if stop() {
                    return Ok(Outcome::Cancelled);
                }
                return Err(e.context(tx!("making its sound")));
            }
        };
        std::fs::rename(&part, &out)?;
        (out, false, Some(vec![validated.samples as i64; validated.probe.audio.len()]))
    };
    if stop() {
        if !in_place {
            let _ = std::fs::remove_file(&path);
        }
        return Ok(Outcome::Cancelled);
    }
    let frames = t.frames as usize;
    let rec = MediaRecord {
        path,
        source: job.source.clone(),
        source_hash: hash_file(&job.source)?,
        in_place,
        width: v.width,
        height: v.height,
        pix_fmt: t.pix_fmt.clone(),
        profile: t.profile.clone(),
        rate: t.rate,
        frames: t.frames,
        drop_frame: t.timecode.contains(';'),
        timecode: t.timecode.clone(),
        reel: t.reel.clone(),
        color: (h273_primaries(&v.primaries), h273_transfer(&v.transfer), h273_matrix(&v.matrix)),
        audio_tracks: t.audio.len() as u32,
        conformed_from: None,
        deinterlaced: false,
        // No frame of its picture is in its file: they are served.
        offsets: vec![0; frames],
        sizes: vec![0; frames],
        start_sample: None,
        channels,
        camera: crate::camera::camera(p, src),
        alpha: None,
        still: false,
        samples,
    };
    let media = cat.store_media(&rec, None)?;
    cat.set_served(media, Some(src))?;
    let notes = vec!["cut at once: its picture served by the long-GOP helper while its copy is made".to_string()];
    if in_place {
        return Ok(Outcome::Done { media, note: Some(notes.join("; ")) });
    }
    finish(cat, library, media, notes)
}

/// Waveform peaks now, so a clip shows its sound the first time it is looked at.
fn finish(cat: &Catalog, library: &Path, media: i64, mut notes: Vec<String>) -> Result<Outcome> {
    let p = cat.indexed(media)?.path;
    let t0 = Instant::now();
    if crate::peaks::ensure(library, media, &p).with_context(|| tx!("waveform peaks of {path}", path = p.display()))?.1 {
        notes.push(format!("waveform peaks in {:.1}s", t0.elapsed().as_secs_f64()));
    }
    let note = (!notes.is_empty()).then(|| notes.join("; "));
    Ok(Outcome::Done { media, note })
}

/// Sound with no picture: indexed in place or rewritten as mono 48 kHz tracks, starting
/// where a sound recorder's time reference says.
/// The role and name of each track the plan makes, from the source's own layouts (the
/// output's are all mono) and a recorder's iXML.
fn channels(p: &probe::Probe, plan: &Plan, src: &Path) -> Result<Vec<crate::channels::Channel>> {
    let audio: Vec<(u32, u32)> = match plan {
        Plan::Transcode(t) => t.audio.clone(),
        Plan::Sound(t) => t.audio.clone(),
        Plan::IndexInPlace => p.audio.iter().flat_map(|a| (0..a.channels).map(|ch| (a.index, ch))).collect(),
        Plan::Reject(_) => Vec::new(),
    };
    Ok(crate::channels::of(p, &audio, &crate::bwf::track_names(src)?))
}

#[allow(clippy::too_many_arguments)]
fn process_sound(cat: &Catalog, library: &Path, job: &Job, how: How, plan: &Plan, channels: Vec<crate::channels::Channel>, seconds: Option<f64>, progress: Progress, stop: Stop, mut checked: Option<SoundValidated>, not_read: Option<String>) -> Result<Outcome> {
    let src = &job.source;
    let mut notes = vec!["sound only".to_string()];
    notes.extend(not_read);
    let (validated, path, in_place) = match plan {
        Plan::Reject(why) => return Ok(Outcome::Rejected(why.clone())),
        Plan::IndexInPlace if job.copy && !src.starts_with(library) => {
            let out = match copy_as_it_is(library, job, src, stop)? {
                Ok(out) => out,
                Err(outcome) => return Ok(outcome),
            };
            notes.push("in spec, copied into the library as it is".into());
            match validate_sound(&out) {
                Ok(v) => (v, out, false),
                Err(e) => {
                    let _ = std::fs::remove_file(&out);
                    return Ok(Outcome::Failed(format!("its copy failed validation: {e:#}")));
                }
            }
        }
        Plan::IndexInPlace => {
            notes.push("in spec, indexed in place".into());
            match checked.take().map_or_else(|| validate_sound(src), Ok) {
                Ok(v) => (v, src.clone(), !src.starts_with(library)),
                Err(e) => return Ok(Outcome::Failed(format!("source looked in spec but failed validation: {e:#}"))),
            }
        }
        Plan::Sound(t) => {
            if let Some(full) = no_room(library, (t.audio.len() as f64 * 48_000.0 * 3.0 * seconds.unwrap_or(0.0) * 1.05) as u64) {
                return Ok(full);
            }
            let (part, out) = output_paths(library, job);
            let result = run_ffmpeg(&t.ffmpeg_args(src, how.threads, &part), seconds, how.fast, progress, stop).and_then(|_| validate_sound(&part));
            let validated = match result {
                Ok(v) => v,
                Err(e) => {
                    let _ = std::fs::remove_file(&part);
                    return Ok(Outcome::Failed(format!("{e:#}")));
                }
            };
            std::fs::rename(&part, &out)?;
            if t.dropped_audio_channels > 0 {
                notes.push(format!("dropped {} audio channels over the 24-track limit", t.dropped_audio_channels));
            }
            (validated, out, false)
        }
        Plan::Transcode(_) => unreachable!("a sound-only plan"),
    };
    notes.push(format!("{} track{}", validated.probe.audio.len(), if validated.probe.audio.len() == 1 { "" } else { "s" }));
    let start = crate::bwf::start(src)?;
    match &start {
        Some(s) => notes.push(format!("starts {} from its time reference", sound_timecode(s.samples_48k(), s.rate))),
        None => notes.push("no time reference: starts at 0".into()),
    }
    let source_hash = hash_file(src)?;
    let roles: Vec<&str> = channels.iter().filter_map(|c| c.role.as_deref()).collect();
    if !roles.is_empty() {
        notes.push(format!("channels {}", roles.join(" ")));
    }
    let mut rec = sound_record(&validated, path, src, source_hash, in_place, start);
    rec.channels = channels;
    if stop() {
        return Ok(Outcome::Cancelled);
    }
    let media = cat.store_media(&rec, job.replaces)?;
    finish(cat, library, media, notes)
}

/// A start in 48 kHz samples as timecode at `rate`, or as hours, minutes and seconds
/// when the recorder gave none.
fn sound_timecode(samples: i64, rate: Option<(media::time::Rate, bool)>) -> String {
    match rate {
        Some((r, drop)) => media::time::timecode(r.time_to_frame(media::time::Time::new(samples, 48_000)), r, drop),
        None => {
            let s = samples as f64 / 48_000.0;
            format!("{:02}:{:02}:{:06.3}", (s / 3600.0) as i64, (s / 60.0) as i64 % 60, s % 60.0)
        }
    }
}

fn sound_record(v: &SoundValidated, path: PathBuf, source: &Path, source_hash: String, in_place: bool, start: Option<crate::bwf::Start>) -> MediaRecord {
    let rate = start.and_then(|s| s.rate);
    let samples = start.map(|s| s.samples_48k()).unwrap_or(0);
    MediaRecord {
        path,
        source: source.to_path_buf(),
        source_hash,
        in_place,
        width: 0,
        height: 0,
        pix_fmt: String::new(),
        profile: "pcm_s24le".into(),
        // A sound file has no frames: the rate is the recorder's timecode rate, if any.
        rate: rate.map(|(r, _)| (r.num, r.den)).unwrap_or((0, 1)),
        frames: 0,
        timecode: rate.map(|_| sound_timecode(samples, rate)).unwrap_or_default(),
        drop_frame: rate.is_some_and(|(_, d)| d),
        reel: None,
        color: (2, 2, 2),
        audio_tracks: v.probe.audio.iter().map(|a| a.channels).sum::<u32>(),
        conformed_from: None,
        deinterlaced: false,
        offsets: Vec::new(),
        sizes: Vec::new(),
        start_sample: Some(samples),
        channels: Vec::new(),
        camera: Default::default(),
        alpha: None,
        still: false,
        samples: Some(vec![v.samples as i64; v.probe.audio.len()]),
    }
}

fn record(
    v: &Validated,
    path: PathBuf,
    source: &Path,
    source_hash: String,
    in_place: bool,
    conformed_from: Option<String>,
    deinterlaced: bool,
) -> MediaRecord {
    let vs = v.probe.video.as_ref().unwrap();
    let timecode = v.probe.timecode.clone().unwrap_or_else(|| "00:00:00:00".into());
    MediaRecord {
        path,
        source: source.to_path_buf(),
        source_hash,
        in_place,
        width: vs.width,
        height: vs.height,
        pix_fmt: vs.pix_fmt.clone(),
        // A ProRes or CineForm picture's profile says so ("ProRes HQ"): it is what tells its decoder.
        profile: decode::PictureCodec::of_ffmpeg(&vs.codec).unwrap_or(decode::PictureCodec::Dnx).catalog_profile(&vs.profile, &vs.pix_fmt),
        rate: (v.rate.num, v.rate.den),
        frames: v.index.offsets.len() as i64,
        drop_frame: timecode.contains(';'),
        timecode,
        reel: v.probe.reel.clone(),
        color: (h273_primaries(&vs.primaries), h273_transfer(&vs.transfer), h273_matrix(&vs.matrix)),
        audio_tracks: v.probe.audio.iter().map(|a| a.channels).sum::<u32>(),
        conformed_from,
        deinterlaced,
        offsets: v.index.offsets.clone(),
        sizes: v.index.sizes.clone(),
        start_sample: None,
        channels: Vec::new(),
        camera: Default::default(),
        alpha: None,
        still: false,
        samples: None,
    }
}

/// Every file at `path`, or under it if a folder, in name order: hidden files, a NAS's
/// snapshot and recycle folders and the library itself left out, and in a folder, text
/// files (a README, the credits beside the footage): no media is text, and ffmpeg reads
/// a .txt as ANSI art, a "picture" that crashed it. A text file given by
/// itself is still queued, and rejected by its probe, saying so.
pub fn collect(path: &Path, library: &Path, out: &mut Vec<PathBuf>) -> Result<()> {
    collect_in(path, library, out, false)
}

fn collect_in(path: &Path, library: &Path, out: &mut Vec<PathBuf>, in_folder: bool) -> Result<()> {
    let name = path.file_name().map(|n| shared::passed_over(&n.to_string_lossy())).unwrap_or(false);
    if name || path.starts_with(library) {
        return Ok(());
    }
    if path.is_dir() {
        let mut entries: Vec<_> = std::fs::read_dir(path)?.collect::<Result<_, _>>()?;
        entries.sort_by_key(|e| e.path());
        for e in entries {
            collect_in(&e.path(), library, out, true)?;
        }
    } else if path.is_file() && !(in_folder && (is_text(path) || crate::raw::part_of_a_clip(path))) {
        out.push(path.to_path_buf());
    }
    Ok(())
}

/// Whether the file reads as text: its first 4 KB UTF-8 with no NUL and no control
/// characters but tab, line ends and form feed (an empty file is text too). Every media
/// format, stills included, is binary in its first bytes.
pub fn is_text(path: &Path) -> bool {
    use std::io::Read;
    let mut buf = vec![0u8; 4096];
    let n = match std::fs::File::open(path).and_then(|mut f| f.read(&mut buf)) {
        Ok(n) => n,
        Err(_) => return false,
    };
    let head = &buf[..n];
    // A UTF-8 character cut at 4 KB is still text.
    let text = match std::str::from_utf8(head) {
        Ok(t) => t,
        Err(e) if e.error_len().is_none() => std::str::from_utf8(&head[..e.valid_up_to()]).unwrap_or(""),
        Err(_) => return false,
    };
    text.chars().all(|c| !c.is_control() || matches!(c, '\t' | '\n' | '\r' | '\x0c'))
}

/// Process the queue with `workers` parallel jobs until it's empty.
pub fn run(library: &Path, workers: usize) -> Result<()> {
    let cat = Catalog::open(library)?;
    let recovered = cat.recover()?;
    if recovered > 0 {
        println!("resuming {recovered} interrupted job(s)");
    }
    // Partial outputs from an interrupted run are never trusted.
    for e in std::fs::read_dir(library.join("media"))? {
        let p = e?.path();
        if p.extension().is_some_and(|x| x == "part") {
            std::fs::remove_file(&p)?;
        }
    }
    let cores = std::thread::available_parallelism().map(|n| n.get()).unwrap_or(4);
    let threads = (cores / workers).max(1);
    std::thread::scope(|s| {
        for w in 0..workers {
            s.spawn(move || -> Result<()> {
                let cat = Catalog::open(library)?;
                while let Some(job) = cat.claim()? {
                    let name = job.source.file_name().unwrap_or_default().to_string_lossy().into_owned();
                    println!("[w{w}] {name}: started");
                    let t0 = Instant::now();
                    let outcome = process(&cat, library, &job, How::gentle(threads), &|_| {}, &|| false);
                    let secs = t0.elapsed().as_secs_f64();
                    let (state, note, media) = ending(&job, outcome);
                    cat.finish(job.id, state, note.as_deref(), media, secs)?;
                    println!("[w{w}] {name}: {} in {secs:.1}s{}", state.as_str(), note.map(|n| format!(" ({n})")).unwrap_or_default());
                }
                Ok(())
            });
        }
    });
    Ok(())
}

#[cfg(test)]
mod text_tests {
    use super::*;

    fn dir(name: &str) -> PathBuf {
        let d = std::env::temp_dir().join(format!("eb-ingest-text-{name}-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&d);
        std::fs::create_dir_all(&d).unwrap();
        d
    }

    #[test]
    fn a_folder_s_text_files_are_passed_over() {
        let d = dir("folder");
        std::fs::write(d.join("CREDITS.txt"), "Clips cut from the film\u{2014}the bridge scene.\n\nSource: a link\n".repeat(20)).unwrap();
        std::fs::write(d.join("notes"), "").unwrap();
        let mut mov = b"\0\0\0\x14ftypqt  ".to_vec();
        mov.extend([0u8; 64]);
        std::fs::write(d.join("Shot.mov"), &mov).unwrap();
        std::fs::write(d.join("Still.png"), b"\x89PNG\r\n\x1a\n\0\0\0\rIHDR").unwrap();
        let lib = d.join("lib");
        let mut out = Vec::new();
        collect(&d, &lib, &mut out).unwrap();
        let names: Vec<_> = out.iter().map(|p| p.file_name().unwrap().to_string_lossy().into_owned()).collect();
        assert_eq!(names, ["Shot.mov", "Still.png"]);
        // Given by itself, it is queued (and its probe says why it isn't media).
        let mut one = Vec::new();
        collect(&d.join("CREDITS.txt"), &lib, &mut one).unwrap();
        assert_eq!(one.len(), 1);
        std::fs::remove_dir_all(&d).unwrap();
    }

    #[test]
    fn a_text_file_is_no_media() {
        if Command::new("ffprobe").arg("-version").output().is_err() {
            return;
        }
        let d = dir("probe");
        let f = d.join("CREDITS.txt");
        std::fs::write(&f, "Licensed under the Creative Commons Attribution license.\n".repeat(10)).unwrap();
        let e = probe::probe(&f).unwrap_err();
        assert!(format!("{e:#}").contains("not media"), "{e:#}");
        std::fs::remove_dir_all(&d).unwrap();
    }
}
