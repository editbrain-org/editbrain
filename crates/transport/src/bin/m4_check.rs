//! M4 acceptance check: video follows the audio clock with zero frames of drift over
//! an hour, on a beep-and-flash clip (scripts/m4_media.sh).
//!
//! Every display refresh the pacer logs the frame due at the DAC position and the
//! frame on screen; they must never differ. Whenever the picture changes, the frame's
//! brightness is compared with the audio the file holds for that frame's samples:
//! flash frames carry a beep and the rest are silent, so a mismatch means the picture
//! and the sound have parted company. Then pause, step, seek, JKL and reverse.

use std::path::PathBuf;
use std::sync::Arc;
use std::time::{Duration, Instant};

use anyhow::{Result, bail, ensure};
use audio::engine::EngineConfig;
use audio::source::{AudioFile, TrackSource};
use cache::clip::Clip;
use cache::frames::Frame;
use cache::pool::PoolConfig;
use clap::Parser;
use ingest::catalog::Catalog;
use media::frame::{ColorInfo, PixelFormat};
use media::time::{Rate, SAMPLE_RATE};
use transport::{Layer, PacerConfig, Transport, TransportConfig};

#[derive(Parser)]
struct Args {
    /// Library holding the sync clips (scripts/m4_media.sh makes one).
    #[arg(long)]
    library: PathBuf,
    /// Which clip, by frame rate.
    #[arg(long, default_value_t = 23.976)]
    rate: f64,
    /// How long to play at normal speed, in seconds.
    #[arg(long, default_value_t = 3600)]
    seconds: u64,
    #[arg(long, default_value_t = 60.0)]
    display_hz: f64,
    #[arg(long, default_value_t = 4)]
    workers: usize,
    #[arg(long, default_value_t = 1024)]
    cache_mb: u64,
    /// Skip the transport behavior checks (pause, step, seek, JKL, reverse).
    #[arg(long)]
    no_transport: bool,
}

/// Mean luma of an 8-bit planar frame, from a sparse sample of its Y plane.
fn luma(f: &Frame) -> f64 {
    let y = &f.data[..(f.descriptor.width * f.descriptor.height) as usize];
    let picked = y.iter().step_by(251);
    let n = picked.len();
    picked.map(|&v| v as f64).sum::<f64>() / n as f64
}

struct Checker {
    rate: Rate,
    base: i64,
    frames: i64,
    file: Arc<AudioFile>,
    scratch: Vec<u8>,
    buf: Vec<f32>,
    last_shown: Option<i64>,
    /// Last frame seen in the pacer's tick log, and counts from that log: exact.
    last_logged: Option<i64>,
    frames_shown: u64,
    flashes: u64,
    /// Pictures sampled by polling, for the brightness-versus-beep comparison.
    pictures: u64,
    bright: u64,
    content_wrong: u64,
    math_wrong: u64,
    first_wrong: Option<String>,
    max_drift: i64,
    late: u64,
    first_late: Option<u64>,
}

impl Checker {
    /// Does the file's audio beep during frame `n`? Read from the file the same way
    /// the mixer does, around the middle of the frame.
    fn beeps(&mut self, n: i64) -> Result<bool> {
        let start = self.rate.frame_to_sample(n);
        let len = self.rate.samples_in_frame(n);
        let mid = start + len / 2;
        self.buf.resize(96, 0.0);
        self.file.read(0, mid - 48, &mut self.buf, &mut self.scratch)?;
        let rms = (self.buf.iter().map(|v| v * v).sum::<f32>() / 96.0).sqrt();
        Ok(rms > 0.1)
    }

    fn on_present(&mut self, p: &transport::Present) {
        if self.last_logged != Some(p.shown) {
            self.last_logged = Some(p.shown);
            if p.shown >= 0 && p.shown < self.frames {
                self.frames_shown += 1;
                if p.shown % self.base == 0 {
                    self.flashes += 1;
                }
            }
        }
        let s = self.rate.frame_to_sample(p.due);
        if p.position < s || p.position >= self.rate.frame_to_sample(p.due + p.stride) {
            self.math_wrong += 1;
        }
        if p.late {
            self.late += 1;
            self.first_late.get_or_insert(p.tick);
        }
        if !p.settling {
            self.max_drift = self.max_drift.max((p.shown - p.due).abs());
        }
    }

    fn on_picture(&mut self, t: &Transport) -> Result<()> {
        let pic = t.picture();
        if self.last_shown == Some(pic.frame) {
            return Ok(());
        }
        self.last_shown = Some(pic.frame);
        let Some(frame) = pic.layers.first().cloned().flatten() else {
            return Ok(());
        };
        ensure!(frame.n == pic.frame, "picture says frame {} but holds clip frame {}", pic.frame, frame.n);
        if pic.frame < 0 || pic.frame >= self.frames {
            return Ok(());
        }
        self.pictures += 1;
        let bright = luma(&frame) > 128.0;
        let flash = pic.frame % self.base == 0;
        let beep = self.beeps(pic.frame)?;
        if bright {
            self.bright += 1;
        }
        if bright != flash || beep != flash {
            self.content_wrong += 1;
            if self.first_wrong.is_none() {
                self.first_wrong = Some(format!(
                    "frame {}: bright {bright}, beep {beep}, expected flash {flash}",
                    pic.frame
                ));
            }
        }
        Ok(())
    }

    /// Forget ticks logged so far (the pre-roll before a run starts).
    fn discard(&mut self, t: &Transport) {
        if let Some(rx) = t.presents() {
            while rx.try_recv().is_ok() {}
        }
        self.late = 0;
        self.first_late = None;
        self.max_drift = 0;
    }

    fn drain(&mut self, t: &Transport) -> Result<()> {
        if let Some(rx) = t.presents() {
            while let Ok(p) = rx.try_recv() {
                self.on_present(&p);
            }
        }
        self.on_picture(t)
    }
}

fn main() -> Result<()> {
    let a = Args::parse();
    let rate = Rate::nearest_supported(a.rate);
    let cat = Catalog::open(&a.library)?;
    let mut clip = None;
    for id in cat.media_ids()? {
        let ix = cat.indexed(id)?;
        let r = Rate { num: ix.rate.0, den: ix.rate.1 };
        if r.reduced() == rate.reduced() {
            clip = Some(Arc::new(Clip::open(&ix, ColorInfo::REC709)?));
            break;
        }
    }
    let Some(clip) = clip else { bail!("no clip at {}/{} in the library", rate.num, rate.den) };
    ensure!(clip.descriptor.format == PixelFormat::Yuv422p8, "sync clip must be 8-bit 4:2:2, got {:?}", clip.descriptor.format);
    let file = Arc::new(AudioFile::open(&clip.path)?);
    ensure!(!file.tracks.is_empty(), "sync clip has no audio");
    let base = rate.timecode_base();
    let frames = clip.frames();

    let cfg = TransportConfig {
        rate,
        audio: EngineConfig::default(),
        pool: PoolConfig { workers: a.workers, slice_threads: 1, urgent_threads: 0, urgent_workers: 0, cache_bytes: a.cache_mb << 20 },
        pacer: PacerConfig { display_hz: a.display_hz, ..Default::default() },
        log_presents: true,
        audio_sets_end: false,
        pacer_thread: true,
    };
    let layers = vec![Layer::clip(clip.clone(), 0)];
    let tracks = vec![TrackSource::file(file.clone(), 0, 0)];
    let mut t = Transport::open(layers, tracks, cfg)?;
    t.audio().set_mix(0, 0.05, 0.0); // the beeps, quietly
    let clock = t.clock();
    println!(
        "{} at {}/{} fps, {frames} frames ({:.0} s); display {} Hz; device {}",
        clip.path.file_name().unwrap().to_string_lossy(),
        rate.num,
        rate.den,
        frames as f64 * rate.den as f64 / rate.num as f64,
        a.display_hz,
        t.audio().device_name
    );
    let mut c = Checker {
        rate,
        base,
        frames,
        file: file.clone(),
        scratch: Vec::new(),
        buf: Vec::new(),
        last_shown: None,
        last_logged: None,
        frames_shown: 0,
        flashes: 0,
        pictures: 0,
        bright: 0,
        content_wrong: 0,
        math_wrong: 0,
        first_wrong: None,
        max_drift: 0,
        late: 0,
        first_late: None,
    };
    let mut fails = Vec::new();

    // The long run at normal speed.
    let id = t.seek(0)?;
    ensure!(t.wait_applied(id, Duration::from_secs(5)), "seek never applied");
    std::thread::sleep(Duration::from_millis(300));
    let id = t.play()?;
    ensure!(t.wait_applied(id, Duration::from_secs(5)), "playback never started");
    // The run is measured from here; the first refresh before this paid for the cold decoder.
    c.discard(&t);
    let s0 = t.pacer_stats();
    let started = Instant::now();
    let rendered0 = clock.rendered();
    let mut next_report = 60;
    while started.elapsed() < Duration::from_secs(a.seconds) {
        std::thread::sleep(Duration::from_millis(5));
        c.drain(&t)?;
        if started.elapsed().as_secs() >= next_report {
            let s = t.pacer_stats();
            let au = t.audio().stats();
            println!(
                "{:>5} s  frame {:>7}  ticks {}  late {}  stale {}  drift {}  slips {}  max tick {} us  flashes {}  bad {}  xruns {}  starved {}",
                next_report,
                t.frame(),
                s.ticks - s0.ticks,
                s.late_ticks - s0.late_ticks,
                s.stale_ticks - s0.stale_ticks,
                c.max_drift,
                s.timer_slips,
                s.max_tick_us,
                c.flashes,
                c.content_wrong,
                au.xruns,
                au.starved_frames
            );
            next_report += 60;
        }
    }
    let wall = started.elapsed();
    let rendered = clock.rendered() - rendered0;
    let id = t.pause()?;
    ensure!(t.wait_applied(id, Duration::from_secs(2)), "pause never applied");
    std::thread::sleep(Duration::from_millis(100));
    c.drain(&t)?;
    let s = t.pacer_stats();
    let au = t.audio().stats();
    let end_frame = t.frame();
    let ppm = (rendered as f64 / wall.as_secs_f64() / SAMPLE_RATE as f64 - 1.0) * 1e6;
    println!(
        "played to frame {end_frame} in {:.1} s: {} ticks, {} late, {} stale, max drift {} frames, {} timer slips, max tick {} us",
        wall.as_secs_f64(),
        s.ticks - s0.ticks,
        s.late_ticks - s0.late_ticks,
        s.stale_ticks - s0.stale_ticks,
        c.max_drift,
        s.timer_slips - s0.timer_slips,
        s.max_tick_us
    );
    if let Some(tick) = c.first_late {
        println!("first late tick: {tick}");
    }
    println!("segment changes {}, slowest to land {} us, {} refreshes spent landing", s.settles, s.max_settle_us, s.settle_late_ticks);
    println!(
        "frames shown {} of {} ({} flash frames, {} expected); {} pictures sampled, {} bright, content mismatches {}, time math errors {}",
        c.frames_shown,
        end_frame + 1,
        c.flashes,
        end_frame / base + 1,
        c.pictures,
        c.bright,
        c.content_wrong,
        c.math_wrong
    );
    println!(
        "audio: xruns {}, starved frames {}, overruns {}, timestamp jumps {}; device clock vs wall {ppm:+.1} ppm; decoded {} frames",
        au.xruns,
        au.starved_frames,
        au.callback_overruns,
        au.timestamp_jumps,
        t.pool().frames_decoded()
    );
    if c.late > 0 || s.stale_ticks > s0.stale_ticks || c.max_drift > 0 {
        fails.push(format!("video drifted: {} late ticks, {} stale, max {} frames", c.late, s.stale_ticks - s0.stale_ticks, c.max_drift));
    }
    if c.content_wrong > 0 {
        fails.push(format!("picture and sound disagree: {}", c.first_wrong.clone().unwrap_or_default()));
    }
    if c.math_wrong > 0 {
        fails.push(format!("{} ticks paced to a sample outside the due frame", c.math_wrong));
    }
    // Every frame can be shown only if it outlasts two refreshes. At 59.94 on a 60 Hz
    // display a frame gets one refresh with 0.1% to spare, so one in about a thousand
    // is skipped whatever the pacer does; allow that, with room for timer jitter.
    let expected_flashes = (end_frame / base + 1) as u64;
    let every_frame = rate.den as f64 / rate.num as f64 >= 2.0 / a.display_hz;
    let allowed_misses = if every_frame { 1 } else { expected_flashes / 100 + 1 };
    if c.flashes + allowed_misses < expected_flashes {
        fails.push(format!("only {} of {} flash frames reached the screen", c.flashes, expected_flashes));
    }
    if au.xruns > 0 || au.starved_frames > 0 || au.callback_overruns > 0 {
        fails.push("audio underruns during playback".into());
    }
    let expected_frame = (a.seconds as f64 * rate.num as f64 / rate.den as f64) as i64;
    if (end_frame - expected_frame).abs() > rate.timecode_base() {
        fails.push(format!("reached frame {end_frame} in {} s, expected about {expected_frame}", a.seconds));
    }

    if !a.no_transport {
        transport_checks(&mut t, &mut c, &mut fails)?;
    }

    if fails.is_empty() {
        println!("M4 check: PASS");
        Ok(())
    } else {
        for f in &fails {
            println!("FAIL: {f}");
        }
        println!("M4 check: FAIL");
        std::process::exit(1);
    }
}

/// Seek shows the frame and holds; a step plays the frame's beep and stays on it; J, K
/// and L shuttle at the expected speeds in both directions, with the picture never off
/// the clock.
fn transport_checks(t: &mut Transport, c: &mut Checker, fails: &mut Vec<String>) -> Result<()> {
    let rate = t.rate();
    let base = rate.timecode_base();
    let fps = rate.num as f64 / rate.den as f64;
    let settle = Duration::from_millis(300);
    let before = t.pacer_stats();

    let target = base * 100;
    let id = t.seek(target)?;
    ensure!(t.wait_applied(id, Duration::from_secs(2)), "seek never applied");
    std::thread::sleep(settle);
    c.drain(t)?;
    let pic = t.picture();
    println!("seek to {target}: showing {}, position {} (frame starts at {})", pic.frame, t.position(), rate.frame_to_sample(target));
    if pic.frame != target || t.position() != rate.frame_to_sample(target) {
        fails.push(format!("seek to {target} shows {} at sample {}", pic.frame, t.position()));
    }

    // Step onto the flash frame: its beep plays once and the picture rests on it.
    let id = t.step_to(target + 1)?;
    ensure!(t.wait_applied(id, Duration::from_secs(2)), "step never applied");
    std::thread::sleep(settle);
    c.drain(t)?;
    let pic = t.picture();
    println!("step to {}: showing {}, position {}", target + 1, pic.frame, t.position());
    if pic.frame != target + 1 || t.position() != rate.frame_to_sample(target + 1) {
        fails.push(format!("step to {} shows {} at sample {}", target + 1, pic.frame, t.position()));
    }

    // L, L, L: 1x, 2x, 4x forward. J: 1x back. J: 2x back. K: hold.
    let mut expect = [(true, 1.0), (true, 2.0), (true, 4.0), (false, 1.0), (false, 2.0)];
    for (forward, speed) in expect.iter_mut() {
        let id = if *forward { t.shuttle_forward()? } else { t.shuttle_back()? };
        ensure!(t.wait_applied(id, Duration::from_secs(2)), "shuttle never applied");
        // The old segment's samples are still passing through the device; measure
        // once the new one has reached the DAC.
        std::thread::sleep(Duration::from_millis(100));
        let f0 = t.frame();
        let t0 = Instant::now();
        std::thread::sleep(Duration::from_secs(1));
        let moved = (t.frame() - f0) as f64 / t0.elapsed().as_secs_f64();
        c.drain(t)?;
        let want = if *forward { *speed * fps } else { -*speed * fps };
        println!("{} {speed}x: {moved:+.1} frames/s (want {want:+.1}), motion {:?}", if *forward { "L" } else { "J" }, t.motion());
        if (moved - want).abs() > want.abs() * 0.1 + 1.0 {
            fails.push(format!("shuttle {want:+.1} frames/s moved {moved:+.1}"));
        }
    }
    let id = t.pause()?;
    ensure!(t.wait_applied(id, Duration::from_secs(2)), "pause never applied");
    std::thread::sleep(settle);
    let held = (t.position(), t.picture().frame);
    std::thread::sleep(settle);
    c.drain(t)?;
    println!("K: holding at sample {} showing {}", held.0, held.1);
    if held != (t.position(), t.picture().frame) || rate.time_to_frame(media::time::Time::from_samples(held.0)) != held.1 {
        fails.push(format!("pause drifted from {held:?} to ({}, {})", t.position(), t.picture().frame));
    }

    // Back to normal play from here for a moment, then stop.
    let id = t.play()?;
    ensure!(t.wait_applied(id, Duration::from_secs(2)), "play never applied");
    std::thread::sleep(Duration::from_secs(2));
    let id = t.pause()?;
    ensure!(t.wait_applied(id, Duration::from_secs(2)), "pause never applied");
    std::thread::sleep(settle);
    c.drain(t)?;

    let after = t.pacer_stats();
    let au = t.audio().stats();
    println!(
        "after transport checks: ticks {}, late {}, stale {}, max drift {}, {} segment changes, slowest to land {} us, content mismatches {}, xruns {}, starved {}",
        after.ticks - before.ticks,
        after.late_ticks - before.late_ticks,
        after.stale_ticks - before.stale_ticks,
        after.max_drift,
        after.settles - before.settles,
        after.max_settle_us,
        c.content_wrong,
        au.xruns,
        au.starved_frames
    );
    if after.late_ticks > before.late_ticks || after.stale_ticks > before.stale_ticks {
        fails.push("picture fell off the clock during transport checks".into());
    }
    if after.max_settle_us > 42_000 {
        fails.push(format!("a seek took {} us to reach the screen, more than one frame interval", after.max_settle_us));
    }
    if c.content_wrong > 0 && !fails.iter().any(|f| f.starts_with("picture and sound")) {
        fails.push(format!("picture and sound disagree: {}", c.first_wrong.clone().unwrap_or_default()));
    }
    if au.xruns > 0 || au.starved_frames > 0 {
        fails.push("audio underruns during transport checks".into());
    }
    Ok(())
}
