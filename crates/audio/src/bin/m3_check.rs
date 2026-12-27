//! M3 acceptance check: 24 tracks play for an hour with no underruns, and the clock's
//! reported position matches the audio actually mixed, to the sample.
//!
//! Track 1 of the test file (scripts/m3_media.sh) is a ramp whose value is its sample
//! index, so every block the mixer produces can be checked against the clock.

use std::path::PathBuf;
use std::sync::Arc;
use std::time::{Duration, Instant};

use anyhow::{Result, ensure};
use audio::engine::{AudioEngine, EngineConfig, Monitor};
use audio::source::{AudioFile, TrackSource};
use clap::Parser;

#[derive(Parser)]
struct Args {
    /// The 24-track test file.
    #[arg(long)]
    file: PathBuf,
    /// How long to play, in seconds.
    #[arg(long, default_value_t = 3600)]
    seconds: u64,
    #[arg(long, default_value_t = 512)]
    buffer: u32,
    /// Skip the transport behavior checks (pause, reverse, scrub).
    #[arg(long)]
    no_transport: bool,
    /// Timeline sample to start the long run from (to test crossing the end of the file).
    #[arg(long, default_value_t = 0)]
    start: i64,
}

/// Gain on the ramp track: a power of two keeps the mix exact, and -60 dB keeps the
/// hour-long run quiet in the room.
const RAMP_GAIN: f32 = 1.0 / 1024.0;

/// What track 1 holds at timeline sample `t`, as the mixer emits it on the left:
/// the ramp inside the file, silence outside it.
fn ramp(t: i64, total: i64) -> f32 {
    if t < 0 || t >= total {
        return 0.0;
    }
    ((t.rem_euclid(1 << 23) - (1 << 22)) as f32) / (1 << 23) as f32 * RAMP_GAIN
}

struct Verifier {
    total: i64,
    checked: u64,
    wrong: u64,
    first_wrong: Option<String>,
}

impl Verifier {
    fn check(&mut self, engine: &AudioEngine, m: Monitor) {
        let seg = engine.clock().segment();
        if seg.id != m.segment {
            return; // block from a segment that has since been replaced
        }
        let expect_first = ramp(seg.position_at(m.out), self.total);
        let expect_last = ramp(seg.position_at(m.out + m.frames as u64 - 1), self.total);
        self.checked += 1;
        if m.first_left != expect_first || m.last_left != expect_last {
            self.wrong += 1;
            if self.first_wrong.is_none() {
                self.first_wrong = Some(format!(
                    "block at output {}: got {} .. {}, clock says {} .. {}",
                    m.out, m.first_left, m.last_left, expect_first, expect_last
                ));
            }
        }
    }

    fn drain(&mut self, engine: &mut AudioEngine) {
        let mut items = Vec::new();
        if let Some(m) = engine.monitor() {
            while let Ok(x) = m.pop() {
                items.push(x);
            }
        }
        for x in items {
            self.check(engine, x);
        }
    }
}

fn main() -> Result<()> {
    let a = Args::parse();
    let file = Arc::new(AudioFile::open(&a.file)?);
    ensure!(file.tracks.len() == 24, "test file has {tracks} tracks, need 24", tracks = file.tracks.len());  // not text
    let total = file.tracks[0].samples as i64;
    let tracks: Vec<TrackSource> = (0..24).map(|t| TrackSource::file(file.clone(), t, 0)).collect();
    let mut engine = AudioEngine::open(tracks, EngineConfig { buffer_frames: a.buffer, monitor: true, ..Default::default() })?;
    // Ramp hard left at unity; everything else hard right, quiet, so the left channel
    // is the ramp alone and the right is a real 23-track mix.
    engine.set_mix(0, RAMP_GAIN, -1.0);
    for t in 1..24 {
        engine.set_mix(t, 0.001, 1.0);
    }
    let clock = engine.clock();
    println!("device: {}; buffer {} frames; {} tracks, {:.0} s of audio", engine.device_name, a.buffer, engine.n_tracks(), total as f64 / 48000.0);
    std::thread::sleep(Duration::from_millis(200));
    println!("{}", engine.realtime_status().unwrap_or_else(|| "audio thread has not run yet".into()));

    let mut v = Verifier { total, checked: 0, wrong: 0, first_wrong: None };
    let mut fails = Vec::new();

    // The long run.
    let id = engine.play(a.start, 1, 1)?;
    ensure!(engine.wait_applied(id, Duration::from_secs(5)), "playback never started");  // not text
    let started = Instant::now();
    let mut next_report = 60;
    while started.elapsed() < Duration::from_secs(a.seconds) {
        std::thread::sleep(Duration::from_millis(200));
        v.drain(&mut engine);
        if started.elapsed().as_secs() >= next_report {
            let s = engine.stats();
            println!(
                "{:>5} s  pos {:>10}  xruns {}  starved {}  overruns {}  ts-jumps {}  max cb {} us  blocks ok {}/{}",
                next_report, clock.rendered_position(), s.xruns, s.starved_blocks, s.callback_overruns, s.timestamp_jumps, s.max_callback_us, v.checked - v.wrong, v.checked
            );
            next_report += 60;
        }
    }
    let pause_id = engine.pause()?;
    ensure!(engine.wait_applied(pause_id, Duration::from_secs(2)), "pause never applied");  // not text
    v.drain(&mut engine);
    let s = engine.stats();
    let played = clock.rendered_position();
    println!(
        "played {:.1} s: {} blocks, xruns {}, starved frames {}, callback overruns {}, timestamp jumps {}, max callback {} us, latency {} samples",
        played as f64 / 48000.0, s.blocks, s.xruns, s.starved_frames, s.callback_overruns, s.timestamp_jumps, s.max_callback_us, clock.latency_samples()
    );
    println!("position check: {} blocks verified against the clock, {} wrong", v.checked, v.wrong);
    if s.timestamp_jumps > 0 {
        println!("first timestamp jump at block {}", s.first_jump_block);
    }
    for (e, n) in &s.stream_errors {
        println!("stream error x{n}: {e}");
    }
    for e in &s.reader_errors {
        println!("reader error: {e}");
    }
    if s.xruns > 0 || s.starved_frames > 0 || s.callback_overruns > 0 || s.timestamp_jumps > 0 {
        fails.push("underruns or missed deadlines during playback".to_string());
    }
    if v.wrong > 0 || v.checked == 0 {
        fails.push(format!("clock and audio disagree: {}", v.first_wrong.clone().unwrap_or_default()));
    }
    let expected = a.start + (a.seconds * 48000) as i64;
    if (played - expected).abs() > 48000 {
        fails.push(format!("played {played} samples in {} s, expected about {expected}", a.seconds));
    }

    if !a.no_transport {
        transport_checks(&mut engine, &mut v, &mut fails, total)?;
    }

    if fails.is_empty() {
        println!("M3 check: PASS");
        Ok(())
    } else {
        for f in &fails {
            println!("FAIL: {f}");
        }
        println!("M3 check: FAIL");
        std::process::exit(1);
    }
}

/// Pause holds at the next sample, reverse counts down, scrub plays its window then holds.
fn transport_checks(engine: &mut AudioEngine, v: &mut Verifier, fails: &mut Vec<String>, total: i64) -> Result<()> {
    let clock = engine.clock();
    let settle = Duration::from_millis(300);

    let start = total / 2;
    let id = engine.play(start, 1, 1)?;
    ensure!(engine.wait_applied(id, Duration::from_secs(2)), "play from the middle never started");  // not text
    std::thread::sleep(Duration::from_millis(500));
    let before = clock.rendered_position();
    let id = engine.pause()?;
    ensure!(engine.wait_applied(id, Duration::from_secs(2)), "pause never applied");  // not text
    std::thread::sleep(settle);
    let paused = clock.rendered_position();
    let again = clock.rendered_position();
    println!("pause: played to {before}, holding at {paused}");
    if paused < before || paused > before + 2048 || again != paused {
        fails.push(format!("pause held at {paused} after playing to {before}"));
    }

    let id = engine.play(paused, -1, 1)?;
    ensure!(engine.wait_applied(id, Duration::from_secs(2)), "reverse never started");  // not text
    std::thread::sleep(Duration::from_millis(500));
    v.drain(engine);
    let wrong_before = v.wrong;
    let rev = clock.rendered_position();
    println!("reverse: from {paused} back to {rev}");
    if rev >= paused || paused - rev > 48000 || v.wrong > wrong_before {
        fails.push(format!("reverse play went from {paused} to {rev} (clock mismatches {})", v.wrong - wrong_before));
    }

    let at = total / 4;
    let window: i64 = 2002;
    let id = engine.scrub(at, window as u64)?;
    ensure!(engine.wait_applied(id, Duration::from_secs(2)), "scrub never started");  // not text
    std::thread::sleep(settle);
    let held = clock.rendered_position();
    println!("scrub: window of {window} at {at}, holding at {held}");
    if held != at + window {
        fails.push(format!("scrub held at {held}, expected {}", at + window));
    }

    let id = engine.play(at, 1, 1)?;
    ensure!(engine.wait_applied(id, Duration::from_secs(2)), "play after scrub never started");  // not text
    std::thread::sleep(Duration::from_millis(500));
    let id = engine.pause()?;
    engine.wait_applied(id, Duration::from_secs(2));
    v.drain(engine);
    let s = engine.stats();
    println!(
        "after transport checks: xruns {}, starved frames {}, overruns {}, ts-jumps {}, blocks ok {}/{}",
        s.xruns, s.starved_frames, s.callback_overruns, s.timestamp_jumps, v.checked - v.wrong, v.checked
    );
    if s.xruns > 0 || s.callback_overruns > 0 {
        fails.push("underruns during transport checks".into());
    }
    Ok(())
}
