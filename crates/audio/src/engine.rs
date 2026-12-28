//! The audio engine: a cpal output stream whose callback mixes up to 128 lanes (a track is one to three) and
//! drives the master clock, fed by a reader thread through a lock-free ring.
//!
//! Threads:
//! - The control thread (whoever owns `AudioEngine`) issues segments: play from here,
//!   pause, scrub this window. Each one gets a fresh ring; the producer goes to the
//!   reader, the consumer to the callback.
//! - The reader thread fills the current segment's ring from the files, ahead of the
//!   callback, in playback order (so reverse and shuttle rates are its problem, not
//!   the mixer's).
//! - The audio callback mixes frames from the ring into the device buffer and advances
//!   the clock. It never allocates, locks, blocks or touches a file. Rings it has
//!   finished with go back to the control thread to be dropped.

use text::tx;
use std::collections::HashMap;
use std::sync::atomic::{AtomicBool, AtomicU32, AtomicU64, Ordering};
use std::sync::{Arc, Mutex, mpsc};
use std::time::{Duration, Instant};

use anyhow::{Context, Result, ensure};
use cpal::traits::{DeviceTrait, HostTrait, StreamTrait};
use media::time::SAMPLE_RATE;
use rtrb::{Consumer, Producer, RingBuffer};

use audio_dsp::resample::SincResampler;

use crate::clock::{Clock, NO_STOP, Segment};
use crate::source::TrackSource;

/// The most tracks a session plays: the largest timeline planned for (M7 step 4).
pub const MAX_TRACKS: usize = 128;
/// Fade at both ends of a scrub window, in samples (2 ms), so windows don't click.
const SCRUB_FADE: u64 = 96;
/// Frames a change of what plays, while it plays, crossfades over: 5 ms, so a new
/// setting doesn't click in.
const XFADE: u64 = 240;
/// Output samples the reader produces per pass.
const READ_BLOCK: u64 = 4096;
/// Highest |rate| the reader supports; bounds the file span one pass can touch.
const MAX_RATE: u64 = 16;
/// Longest the output can be held back for gear downstream that delays the picture.
pub const MAX_OUTPUT_DELAY: u64 = 10 * SAMPLE_RATE as u64;

#[derive(Clone, Copy, Debug)]
pub struct EngineConfig {
    /// Device buffer (period) in frames. 512 is 10.7 ms at 48 kHz.
    pub buffer_frames: u32,
    /// How far ahead of the callback the reader fills, in seconds.
    pub ring_seconds: f32,
    /// Frames that must be in a new segment's ring before the callback switches to it.
    pub prime_frames: u32,
    /// Record what the mixer wrote to the left channel, block by block (for tests).
    pub monitor: bool,
    /// The device's channels: 2, or 6 or 8 for a surround output (each lane then goes
    /// to one channel of it, `set_route`, in the order FL FR FC LFE BL BR SL SR).
    pub channels: u16,
}

impl Default for EngineConfig {
    fn default() -> Self {
        EngineConfig { buffer_frames: 512, ring_seconds: 1.0, prime_frames: 1024, monitor: false, channels: 2 }
    }
}

/// What the control thread asks for; `start_out` is filled in when the callback applies it.
#[derive(Clone, Copy, Debug)]
struct Spec {
    id: u64,
    origin: i64,
    num: i32,
    den: u32,
    stop_after: u64,
    rest: i64,
    /// A pause that holds wherever playback has reached, rather than at `origin`.
    hold_current: bool,
    /// Fade the first samples in: scrub windows do, plays that stop at a bound don't.
    fade_in: bool,
    loop_from: i64,
    loop_len: u64,
}

impl Spec {
    fn segment(&self, start_out: u64) -> Segment {
        Segment {
            id: self.id,
            start_out,
            origin: self.origin,
            num: self.num,
            den: self.den,
            stop_after: self.stop_after,
            rest: self.rest,
            loop_from: self.loop_from,
            loop_len: self.loop_len,
        }
    }
}

struct Command {
    spec: Spec,
    consumer: Option<Consumer<f32>>,
}

struct Fill {
    spec: Spec,
    producer: Producer<f32>,
}

/// One block as the mixer rendered it: for tests that prove the clock and the audio agree.
#[derive(Clone, Copy, Debug)]
pub struct Monitor {
    pub segment: u64,
    /// Absolute output index of the first mixed frame, and how many frames were mixed.
    pub out: u64,
    pub frames: u32,
    pub first_left: f32,
    pub last_left: f32,
}

#[derive(Default)]
struct Counters {
    blocks: AtomicU64,
    frames: AtomicU64,
    starved_frames: AtomicU64,
    starved_blocks: AtomicU64,
    callback_overruns: AtomicU64,
    max_callback_ns: AtomicU64,
    timestamp_jumps: AtomicU64,
    first_jump_block: AtomicU64,
    xruns: AtomicU64,
}

#[derive(Clone, Debug, Default)]
pub struct Stats {
    pub blocks: u64,
    pub frames: u64,
    /// Frames of silence inserted because the reader fell behind; the clock paused for them.
    pub starved_frames: u64,
    pub starved_blocks: u64,
    /// Callbacks that took longer than the audio they produced.
    pub callback_overruns: u64,
    pub max_callback_us: u64,
    /// Device timestamp moved by more than half a block from what the sample count predicts.
    pub timestamp_jumps: u64,
    /// Block index of the first such jump (0 if none).
    pub first_jump_block: u64,
    /// Underruns the device reported.
    pub xruns: u64,
    pub stream_errors: Vec<(String, u64)>,
    pub reader_errors: Vec<String>,
}

struct Mix {
    left: AtomicU32,
    right: AtomicU32,
    /// On a surround output: the channel the lane goes to, at the gain `left`.
    to: AtomicU32,
}

/// What the meters read: each lane's and the mix's highest sample since the last
/// `take_peaks`, after gain and pan (f32 bits; a lane's is its louder side). The mix
/// itself goes to `tap` for loudness, worked out off the real-time thread.
struct Meters {
    lanes: Vec<AtomicU32>,
    /// The mix's left and right (a surround output's as folded down to stereo).
    master: [AtomicU32; 2],
    /// Each channel of a surround output.
    wide: [AtomicU32; WIDEST],
}

/// The most channels an output has (7.1).
pub const WIDEST: usize = 8;

/// Seconds of the mix the loudness tap holds; more unread is dropped.
const TAP_SECONDS: usize = 1;

pub struct AudioEngine {
    _stream: cpal::Stream,
    clock: Arc<Clock>,
    counters: Arc<Counters>,
    errors: Arc<Mutex<HashMap<String, u64>>>,
    reader_errors: Arc<Mutex<Vec<String>>>,
    rt_result: Arc<Mutex<Option<String>>>,
    mix: Arc<Vec<Mix>>,
    meters: Arc<Meters>,
    tap: Mutex<Consumer<f32>>,
    n_tracks: usize,
    real_tracks: usize,
    /// The device's channels.
    channels: usize,
    test: Arc<AtomicU32>,
    ring_frames: usize,
    next_id: u64,
    commands: Producer<Command>,
    garbage: Consumer<Consumer<f32>>,
    fills: mpsc::Sender<Fill>,
    monitor: Option<Consumer<Monitor>>,
    output_delay: Arc<AtomicU64>,
    /// Played but not heard (a monitor ganged to the one heard): the clock runs as ever.
    silent: Arc<AtomicBool>,
    /// What the reader reads, swapped whole when the timeline changes.
    tracks: Arc<Mutex<Arc<Vec<TrackSource>>>>,
    pub device_name: String,
}

/// A device's default sample rate, asked once per device by name: asking takes about
/// 100 ms on ALSA, and every session opened (each clip loaded) would pay it.
fn default_rate(device: &cpal::Device, name: &str) -> Result<u32> {
    static KNOWN: Mutex<Option<(String, u32)>> = Mutex::new(None);
    if let Some((n, r)) = KNOWN.lock().unwrap().as_ref()
        && n == name
    {
        return Ok(*r);
    }
    let rate = device.default_output_config().context(tx!("default output config"))?.sample_rate();
    *KNOWN.lock().unwrap() = Some((name.to_string(), rate));
    Ok(rate)
}

/// Where each channel of a surround mix (FL FR FC LFE BL BR SL SR, as a WAVE file and
/// the mix graph have them) goes on the device. Windows and macOS take that order. ALSA,
/// which the engine plays through on Linux (the sound server's ALSA device), has the
/// backs before the center and the LFE: FL FR BL BR FC LFE SL SR.
pub fn device_order(channels: usize) -> [usize; WIDEST] {
    if cfg!(target_os = "linux") && channels >= 6 { [0, 1, 4, 5, 2, 3, 6, 7] } else { [0, 1, 2, 3, 4, 5, 6, 7] }
}

/// The most channels the default output device takes (2 if it cannot be asked).
pub fn device_channels() -> u16 {
    let host = cpal::default_host();
    let Some(device) = host.default_output_device() else { return 2 };
    device.supported_output_configs().map(|cs| cs.map(|c| c.channels()).max().unwrap_or(2)).unwrap_or(2)
}

impl AudioEngine {
    pub fn open(tracks: Vec<TrackSource>, cfg: EngineConfig) -> Result<AudioEngine> {
        ensure!(tracks.len() <= MAX_TRACKS, tx!("at most {most} tracks, got {tracks}", most = MAX_TRACKS, tracks = tracks.len()));
        let real_tracks = tracks.len();
        // With no tracks the clock still runs, on one silent lane.
        let n_tracks = real_tracks.max(1);
        let host = cpal::default_host();
        let device = host.default_output_device().context(tx!("no default output device"))?;
        let device_name = device.description().map(|d| d.name().to_string()).unwrap_or_else(|_| "?".into());
        let mut rate = default_rate(&device, &device_name)?;
        // A check of the resampler on a device at 48 kHz: opened at this rate instead.
        if let Some(r) = std::env::var("EDITBRAIN_AUDIO_RATE").ok().and_then(|v| v.parse::<u32>().ok()).filter(|r| (8_000..=384_000).contains(r)) {
            rate = r;
        }
        let device_name = if rate == SAMPLE_RATE as u32 { device_name } else { format!("{device_name} ({rate} Hz, converted from 48 kHz)") };
        // A device at another rate plays through a resampler (SincResampler): the engine
        // mixes at 48 kHz whatever the device runs at.
        let ch = cfg.channels as usize;
        ensure!(matches!(ch, 2 | 6 | 8), tx!("an output of {ch} channels: 2, 6 (5.1) or 8 (7.1)"));
        let config = cpal::StreamConfig {
            channels: cfg.channels,
            sample_rate: rate,
            buffer_size: cpal::BufferSize::Fixed(cfg.buffer_frames),
        };

        let clock = Arc::new(Clock::new());
        let counters = Arc::new(Counters::default());
        let errors = Arc::new(Mutex::new(HashMap::new()));
        let reader_errors = Arc::new(Mutex::new(Vec::new()));
        let mix: Arc<Vec<Mix>> = Arc::new(
            (0..n_tracks)
                .map(|i| {
                    let g = if i < real_tracks { 1.0f32 } else { 0.0 };
                    Mix { left: AtomicU32::new(g.to_bits()), right: AtomicU32::new(g.to_bits()), to: AtomicU32::new(0) }
                })
                .collect(),
        );
        let meters = Arc::new(Meters { lanes: (0..n_tracks).map(|_| AtomicU32::new(0)).collect(), master: [AtomicU32::new(0), AtomicU32::new(0)], wide: Default::default() });
        let (tap_tx, tap) = RingBuffer::<f32>::new(2 * SAMPLE_RATE as usize * TAP_SECONDS);
        let (commands, command_rx) = RingBuffer::<Command>::new(64);
        let (garbage_tx, garbage) = RingBuffer::<Consumer<f32>>::new(64);
        let (monitor_tx, monitor) = if cfg.monitor {
            let (p, c) = RingBuffer::<Monitor>::new(1 << 16);
            (Some(p), Some(c))
        } else {
            (None, None)
        };
        let (fills, fill_rx) = mpsc::channel::<Fill>();
        let rt_result = Arc::new(Mutex::new(None));
        let ring_frames = (cfg.ring_seconds * SAMPLE_RATE as f32) as usize;

        let tracks = Arc::new(Mutex::new(Arc::new(tracks)));
        {
            let (errors, tracks) = (reader_errors.clone(), tracks.clone());
            std::thread::Builder::new().name("audio-reader".into()).spawn(move || reader(tracks, fill_rx, errors))?;
        }

        let output_delay = Arc::new(AtomicU64::new(0));
        let silent = Arc::new(AtomicBool::new(false));
        let test = Arc::new(AtomicU32::new(0));
        let mut cb = Callback {
            ch,
            test: test.clone(),
            test_state: (0x1234_5678, 0.0, 0),
            delay: DelayLine::new(ch),
            output_delay: output_delay.clone(),
            silent: silent.clone(),
            commands: command_rx,
            garbage: garbage_tx,
            monitor: monitor_tx,
            clock: clock.clone(),
            counters: counters.clone(),
            mix: mix.clone(),
            meters: meters.clone(),
            tap: tap_tx,
            n_tracks,
            prime: cfg.prime_frames as usize * n_tracks,
            current: None,
            xfade: None,
            pending: None,
            seg: Segment::PAUSED_AT_ZERO,
            fade_in: false,
            k: 0,
            last_playback: None,
            last_frames: 0,
            block_frames: cfg.buffer_frames as u64,
            promoted: false,
            rt_result: rt_result.clone(),
            convert: (rate != SAMPLE_RATE as u32).then(|| SincResampler::new(SAMPLE_RATE as u32, rate, ch, cfg.buffer_frames as usize)),
        };
        let err_errors = errors.clone();
        let err_counters = counters.clone();
        let stream = device
            .build_output_stream(
                config,
                move |data: &mut [f32], info: &cpal::OutputCallbackInfo| cb.render(data, info),
                move |err: cpal::Error| {
                    let text = format!("{:?}: {err}", err.kind());
                    if err.kind() == cpal::ErrorKind::Xrun {
                        err_counters.xruns.fetch_add(1, Ordering::Relaxed);
                    }
                    if let Ok(mut m) = err_errors.lock() {
                        *m.entry(text).or_insert(0) += 1;
                    }
                },
                None,
            )
            .context(tx!("building output stream"))?;
        stream.play().context(tx!("starting output stream"))?;

        Ok(AudioEngine {
            _stream: stream,
            clock,
            counters,
            errors,
            reader_errors,
            rt_result,
            mix,
            meters,
            tap: Mutex::new(tap),
            n_tracks,
            real_tracks,
            channels: ch,
            test,
            ring_frames,
            next_id: 1,
            commands,
            garbage,
            fills,
            monitor,
            output_delay,
            silent,
            tracks,
            device_name,
        })
    }

    /// Replace what each track plays, keeping the number of tracks. Sound already read
    /// ahead is from the old tracks until the next play, seek or step.
    pub fn set_tracks(&self, tracks: Vec<TrackSource>) -> Result<()> {
        ensure!(tracks.len() == self.real_tracks, "{tracks} tracks given, the mix has {real_tracks}", tracks = tracks.len(), real_tracks = self.real_tracks);  // not text
        *self.tracks.lock().unwrap() = Arc::new(tracks);
        Ok(())
    }

    /// Hold the sound back `frames` before it reaches the device, for gear downstream
    /// that delays the picture. The clock is unchanged: it still says what is being
    /// sent, so the picture keeps pace with that and leads the sound by `frames`.
    pub fn set_output_delay(&self, frames: u64) -> Result<()> {
        ensure!(frames <= MAX_OUTPUT_DELAY, "output delay {frames} is more than {MAX_OUTPUT_DELAY} samples");  // not text
        self.output_delay.store(frames, Ordering::Relaxed);
        Ok(())
    }

    pub fn output_delay(&self) -> u64 {
        self.output_delay.load(Ordering::Relaxed)
    }

    /// Play on unheard (true) or heard again: the clock, meters and tap run either way.
    pub fn set_silent(&self, on: bool) {
        self.silent.store(on, Ordering::Relaxed);
    }

    pub fn clock(&self) -> Arc<Clock> {
        self.clock.clone()
    }

    /// What happened when the audio thread asked for real-time priority, once it has,
    /// and how often a real-time thread has overrun its slice since the engine started.
    pub fn realtime_status(&self) -> Option<String> {
        let text = self.rt_result.lock().ok().and_then(|m| m.clone())?;
        Some(match realtime_overruns() {
            0 => text,
            n => format!("{text}; {n} overrun{} of the real-time slice, the thread put back to normal priority", if n == 1 { "" } else { "s" }),
        })
    }

    /// Audio tracks in the mix (0 for a picture-only session).
    pub fn n_tracks(&self) -> usize {
        self.real_tracks
    }

    /// Per-track gain and pan (-1 left, 0 center, 1 right), constant-power.
    pub fn set_mix(&self, track: usize, gain: f32, pan: f32) {
        let (l, r) = pan_gains(gain, pan);
        let m = &self.mix[track];
        m.left.store(l.to_bits(), Ordering::Relaxed);
        m.right.store(r.to_bits(), Ordering::Relaxed);
    }

    /// On a surround output: lane `track` to channel `channel` of the mix (FL FR FC LFE BL
    /// BR SL SR, from 0) at `gain`, wherever the device has that channel (device_order).
    pub fn set_route(&self, track: usize, gain: f32, channel: usize) {
        let m = &self.mix[track];
        m.left.store(gain.to_bits(), Ordering::Relaxed);
        m.right.store(gain.to_bits(), Ordering::Relaxed);
        m.to.store(device_order(self.channels)[channel.min(WIDEST - 1)] as u32, Ordering::Relaxed);
    }

    /// The device's channels: 2, or 6 or 8 for a surround output.
    pub fn channels(&self) -> usize {
        self.channels
    }

    /// The speaker test: bursts of noise on one channel of the mix (FL FR FC LFE BL BR SL
    /// SR, from 0; left and right on a stereo output), over whatever plays, playing or
    /// parked; None for off. False if the output has no such channel.
    pub fn set_speaker_test(&self, channel: Option<usize>) -> bool {
        match channel {
            None => self.test.store(0, Ordering::Relaxed),
            Some(c) if c < self.channels => self.test.store(device_order(self.channels)[c] as u32 + 1, Ordering::Relaxed),
            Some(_) => return false,
        }
        true
    }

    /// A surround output's highest level on each channel since the last call (empty for
    /// a stereo output); read and reset.
    pub fn take_wide_peaks(&self) -> Vec<f32> {
        if self.channels == 2 {
            return Vec::new();
        }
        // Kept by the device's channels; given in the mix's order.
        let order = device_order(self.channels);
        (0..self.channels).map(|c| f32::from_bits(self.meters.wide[order[c]].swap(0, Ordering::Relaxed))).collect()
    }

    /// The highest level of each lane and of the mix (left, right) since the last call,
    /// after gain and pan, as sample values (1.0 full scale); read and reset.
    pub fn take_peaks(&self) -> (Vec<f32>, [f32; 2]) {
        let lanes = self.meters.lanes[..self.real_tracks].iter().map(|a| f32::from_bits(a.swap(0, Ordering::Relaxed))).collect();
        let m = &self.meters.master;
        (lanes, [f32::from_bits(m[0].swap(0, Ordering::Relaxed)), f32::from_bits(m[1].swap(0, Ordering::Relaxed))])
    }

    /// The mix played since the last call (left and right interleaved, at most the last
    /// second), for loudness meters; appended to `out`.
    pub fn drain_tap(&self, out: &mut Vec<f32>) {
        let mut tap = self.tap.lock().unwrap();
        let n = tap.slots() / 2 * 2;
        if let Ok(chunk) = tap.read_chunk(n) {
            let (a, b) = chunk.as_slices();
            out.extend_from_slice(a);
            out.extend_from_slice(b);
            chunk.commit_all();
        }
    }

    /// Track `track`'s left and right gains, as the callback mixes it.
    pub fn mix(&self, track: usize) -> (f32, f32) {
        let m = &self.mix[track];
        (f32::from_bits(m.left.load(Ordering::Relaxed)), f32::from_bits(m.right.load(Ordering::Relaxed)))
    }

    /// Play from timeline sample `at` at `num/den` times normal speed (negative is
    /// reverse). Returns the segment id; the clock shows it once the callback has
    /// switched, which happens as soon as the reader has primed the ring.
    pub fn play(&mut self, at: i64, num: i32, den: u32) -> Result<u64> {
        ensure!(num != 0 && den != 0 && (num.unsigned_abs() as u64) <= MAX_RATE * den as u64, "rate {num}/{den} out of range");  // not text
        self.issue(Spec { id: 0, origin: at, num, den, stop_after: NO_STOP, rest: 0, hold_current: false, fade_in: false, loop_from: 0, loop_len: 0 }, true)
    }

    /// Play from `at` at `num/den` times normal speed for `stop_after` output samples,
    /// fading out at the end, then hold at `rest`: playing up to the start or the end of
    /// the timeline.
    pub fn play_until(&mut self, at: i64, num: i32, den: u32, stop_after: u64, rest: i64) -> Result<u64> {
        ensure!(num != 0 && den != 0 && (num.unsigned_abs() as u64) <= MAX_RATE * den as u64, "rate {num}/{den} out of range");  // not text
        self.issue(Spec { id: 0, origin: at, num, den, stop_after, rest, hold_current: false, fade_in: false, loop_from: 0, loop_len: 0 }, true)
    }

    /// Play timeline samples [from, from + len) over and over at normal speed, starting
    /// at `at` (inside them); each end joins the start, faded out and in over a few
    /// samples so the join does not click.
    pub fn play_loop(&mut self, at: i64, from: i64, len: u64) -> Result<u64> {
        ensure!(len > 2 * SCRUB_FADE, "a loop of {len} samples is too short");  // not text
        ensure!(at >= from && at < from + len as i64, "loop start {at} is outside {from}..{len}", len = from + len as i64);  // not text
        self.issue(Spec { id: 0, origin: at, num: 1, den: 1, stop_after: NO_STOP, rest: 0, hold_current: false, fade_in: false, loop_from: from, loop_len: len }, true)
    }

    /// Hold at the current position. Applies at the next block.
    pub fn pause(&mut self) -> Result<u64> {
        self.issue(Spec { id: 0, origin: 0, num: 0, den: 1, stop_after: NO_STOP, rest: 0, hold_current: true, fade_in: false, loop_from: 0, loop_len: 0 }, false)
    }

    /// Hold at timeline sample `at` (a silent seek).
    pub fn hold_at(&mut self, at: i64) -> Result<u64> {
        self.issue(Spec { id: 0, origin: at, num: 0, den: 1, stop_after: NO_STOP, rest: 0, hold_current: false, fade_in: false, loop_from: 0, loop_len: 0 }, false)
    }

    /// Play `window` samples starting at `at`, then hold at the end of the window.
    pub fn scrub(&mut self, at: i64, window: u64) -> Result<u64> {
        self.scrub_then_hold(at, window, at + window as i64)
    }

    /// Play `window` samples starting at `at`, then hold at `rest`. Stepping to a frame
    /// plays that frame's samples and rests at its start, so the picture stays on it.
    pub fn scrub_then_hold(&mut self, at: i64, window: u64, rest: i64) -> Result<u64> {
        self.issue(Spec { id: 0, origin: at, num: 1, den: 1, stop_after: window, rest, hold_current: false, fade_in: true, loop_from: 0, loop_len: 0 }, true)
    }

    fn issue(&mut self, mut spec: Spec, with_audio: bool) -> Result<u64> {
        spec.id = self.next_id;
        self.next_id += 1;
        // Rings the callback is done with get dropped here, never on its thread.
        while self.garbage.pop().is_ok() {}
        let consumer = if with_audio {
            let (producer, consumer) = RingBuffer::<f32>::new(self.ring_frames * self.n_tracks);
            self.fills.send(Fill { spec, producer }).map_err(|_| anyhow::anyhow!("reader thread is gone"))?;  // not text
            Some(consumer)
        } else {
            None
        };
        self.commands.push(Command { spec, consumer }).map_err(|_| anyhow::anyhow!("command queue full"))?;  // not text
        Ok(spec.id)
    }

    /// Wait until the callback has switched to segment `id`.
    pub fn wait_applied(&self, id: u64, timeout: Duration) -> bool {
        let t = Instant::now();
        while self.clock.segment().id < id {
            if t.elapsed() > timeout {
                return false;
            }
            std::thread::sleep(Duration::from_millis(1));
        }
        true
    }

    pub fn monitor(&mut self) -> Option<&mut Consumer<Monitor>> {
        self.monitor.as_mut()
    }

    pub fn stats(&self) -> Stats {
        let c = &self.counters;
        let mut stream_errors: Vec<(String, u64)> =
            self.errors.lock().map(|m| m.iter().map(|(k, v)| (k.clone(), *v)).collect()).unwrap_or_default();
        stream_errors.sort();
        Stats {
            blocks: c.blocks.load(Ordering::Relaxed),
            frames: c.frames.load(Ordering::Relaxed),
            starved_frames: c.starved_frames.load(Ordering::Relaxed),
            starved_blocks: c.starved_blocks.load(Ordering::Relaxed),
            callback_overruns: c.callback_overruns.load(Ordering::Relaxed),
            max_callback_us: c.max_callback_ns.load(Ordering::Relaxed) / 1000,
            timestamp_jumps: c.timestamp_jumps.load(Ordering::Relaxed),
            first_jump_block: c.first_jump_block.load(Ordering::Relaxed),
            xruns: c.xruns.load(Ordering::Relaxed),
            stream_errors,
            reader_errors: self.reader_errors.lock().map(|v| v.clone()).unwrap_or_default(),
        }
    }
}

/// A stereo delay line for the output, allocated once so the callback never allocates.
struct DelayLine {
    ch: usize,
    buf: Vec<f32>,
    /// Next frame to write.
    w: usize,
    delay: usize,
}

impl DelayLine {
    fn new(ch: usize) -> DelayLine {
        DelayLine { ch, buf: vec![0.0; ch * (MAX_OUTPUT_DELAY as usize + 1)], w: 0, delay: 0 }
    }

    /// Replace `data` (interleaved, `ch` channels) with what was written `delay` frames ago.
    fn process(&mut self, data: &mut [f32], delay: usize) {
        if delay != self.delay {
            // Start the new delay in silence rather than replay what already played.
            self.buf.fill(0.0);
            self.delay = delay;
        }
        if delay == 0 {
            return;
        }
        let ch = self.ch;
        let cap = self.buf.len() / ch;
        for f in data.chunks_exact_mut(ch) {
            let r = (self.w + cap - delay) % cap;
            for (c, v) in f.iter_mut().enumerate() {
                self.buf[ch * self.w + c] = *v;
                *v = self.buf[ch * r + c];
            }
            self.w = (self.w + 1) % cap;
        }
    }
}

struct Callback {
    /// The device's channels (2; 6 or 8 for a surround output).
    ch: usize,
    /// The speaker test: the device channel it sounds on, plus one (0: off).
    test: Arc<AtomicU32>,
    /// Its noise: the generator's state, the filter's, and the frames sounded.
    test_state: (u32, f32, u64),
    delay: DelayLine,
    output_delay: Arc<AtomicU64>,
    silent: Arc<AtomicBool>,
    commands: Consumer<Command>,
    garbage: Producer<Consumer<f32>>,
    monitor: Option<Producer<Monitor>>,
    clock: Arc<Clock>,
    counters: Arc<Counters>,
    mix: Arc<Vec<Mix>>,
    meters: Arc<Meters>,
    tap: Producer<f32>,
    n_tracks: usize,
    prime: usize,
    current: Option<Consumer<f32>>,
    /// The ring played before the current one, faded out under it over XFADE frames when
    /// what plays changed while playing (an edit, an insert's setting), and how far.
    xfade: Option<(Consumer<f32>, u64)>,
    pending: Option<Command>,
    seg: Segment,
    fade_in: bool,
    /// Frames of the current segment consumed so far.
    k: u64,
    last_playback: Option<cpal::StreamInstant>,
    last_frames: u64,
    block_frames: u64,
    promoted: bool,
    rt_result: Arc<Mutex<Option<String>>>,
    /// The device's rate from the engine's, when it doesn't run at 48 kHz.
    convert: Option<SincResampler>,
}

/// How many times a real-time thread ran past its RLIMIT_RTTIME slice and was put back
/// to normal priority (see `guard_rttime`), since the process started.
pub fn realtime_overruns() -> u64 {
    platform::realtime::overruns()
}

/// RtKit grants real-time priority only with RLIMIT_RTTIME set, and the priority crate
/// sets its soft limit to one buffer (about 10 ms): a real-time thread running that long
/// without blocking is sent SIGXCPU, which by default kills the engine. Freeing a
/// thread's memory as cpal's stream thread exits (a session closing) once took longer.
/// Instead the thread that overran goes back to normal priority, and it is counted.
#[cfg(feature = "rtkit")]
fn guard_rttime() {
    platform::realtime::guard_cpu_limit();
}

impl Callback {
    /// Ask for real-time scheduling on this thread. cpal only does it for hardware ALSA
    /// devices, and PipeWire's ALSA plugin isn't one. Runs once, before any audio matters.
    #[cfg(feature = "rtkit")]
    fn promote(&self) {
        guard_rttime();
        // On Windows cpal's stream thread has joined an MMCSS task already, and asking
        // again is refused (1552): the thread joins "Pro Audio", or is said to be in one.
        #[cfg(windows)]
        let text = Some(match platform::thread::pro_audio() {
            Ok(true) => "real-time priority granted by MMCSS (Pro Audio)".to_string(),
            Ok(false) => "real-time priority: the stream thread is in an MMCSS task already (cpal's)".to_string(),
            Err(e) => format!("real-time priority refused: {e}"),
        });
        #[cfg(not(windows))]
        let r = audio_thread_priority::promote_current_thread_to_real_time(self.block_frames as u32, SAMPLE_RATE as u32);
        #[cfg(not(windows))]
        let text = match r {
            Ok(_) => None,
            Err(e) => Some(format!("real-time priority refused: {e}")),
        };
        if let Ok(mut m) = self.rt_result.lock() {
            // Who granted it: RtKit on Linux; on macOS the system itself, the thread made a
            // time-constraint one (audio_thread_priority's own call there).
            #[cfg(not(target_os = "macos"))]
            let granted = "real-time priority granted by RtKit";
            #[cfg(target_os = "macos")]
            let granted = "real-time priority granted by macOS (a time-constraint thread)";
            *m = Some(text.unwrap_or_else(|| granted.into()));
        }
    }

    #[cfg(not(feature = "rtkit"))]
    fn promote(&self) {
        if let Ok(mut m) = self.rt_result.lock() {
            *m = Some("built without the rtkit feature: audio thread runs at normal priority".into());
        }
    }
}

impl Callback {
    fn render(&mut self, data: &mut [f32], info: &cpal::OutputCallbackInfo) {
        if !self.promoted {
            self.promoted = true;
            self.promote();
        }
        let ch = self.ch;
        let frames = (data.len() / ch) as u64;
        let Some(mut rs) = self.convert.take() else {
            let latency = self.timing(frames, info);
            self.mix_block(data, latency);
            return;
        };
        // The device runs at another rate: the engine mixes at its own, a block at a time,
        // into the resampler, and the device's buffer is filled from that.
        let latency = self.timing(frames * SAMPLE_RATE as u64 / rs.rates().1 as u64, info);
        let n = frames as usize;
        let mut done = 0;
        while done < n {
            done += rs.produce(&mut data[done * ch..]);
            if done < n {
                let block = rs.append(self.block_frames as usize);
                if block.is_empty() {
                    data[done * ch..].fill(0.0);
                    break;
                }
                self.mix_block(block, latency);
            }
        }
        // What was mixed and not yet given to the device is heard that much later.
        self.clock.set_latency(latency + rs.queued() as u64);
        self.convert = Some(rs);
    }

    /// The device's timing for a buffer of `frames` (in the engine's frames): its latency to
    /// the DAC, and whether its clock jumped since the last buffer.
    fn timing(&mut self, frames: u64, info: &cpal::OutputCallbackInfo) -> u64 {
        let ts = info.timestamp();
        let latency = secs_to_samples(ts.playback.duration_since(ts.callback));
        if let Some(prev) = self.last_playback {
            let expected = self.last_frames as i64;
            let actual = secs_to_samples(ts.playback.duration_since(prev)) as i64;
            // The first blocks fill the device buffer, so their timestamps move in steps.
            let block = self.counters.blocks.load(Ordering::Relaxed);
            if block > 8 && (actual - expected).unsigned_abs() > self.block_frames / 2 {
                self.counters.timestamp_jumps.fetch_add(1, Ordering::Relaxed);
                let _ = self.counters.first_jump_block.compare_exchange(0, block, Ordering::Relaxed, Ordering::Relaxed);
            }
        }
        self.last_playback = Some(ts.playback);
        self.last_frames = frames;
        latency
    }

    /// Mix the next frames into `data` (interleaved, the device's channels, at the
    /// engine's rate) and advance the clock, `latency` the device's.
    fn mix_block(&mut self, data: &mut [f32], latency: u64) {
        let t0 = Instant::now();
        let ch = self.ch;
        let frames = (data.len() / ch) as u64;
        let rendered = self.clock.rendered();

        // Take the newest command; a superseded one's ring goes straight to garbage.
        while let Ok(cmd) = self.commands.pop() {
            if let Some(old) = self.pending.take().and_then(|p| p.consumer) {
                let _ = self.garbage.push(old);
            }
            self.pending = Some(cmd);
        }
        if let Some(p) = &self.pending {
            let ready = match &p.consumer {
                None => true,
                Some(c) => c.slots() >= self.prime || c.is_abandoned(),
            };
            if ready {
                let p = self.pending.take().unwrap();
                let mut seg = p.spec.segment(rendered);
                if p.spec.hold_current {
                    // Hold at the sample that would have played next.
                    seg.origin = self.seg.sample_for(self.k);
                }
                // Playing on into playing (what plays changed): the old faded out under
                // the new. Scrubs, loops, stops and starts switch as they always did.
                // (A play to the sequence's end has an end; a scrub's window fades in.)
                let plain = |s: &crate::clock::Segment, fades: bool| !s.is_paused() && s.loop_len == 0 && !fades;
                if let Some(old) = self.current.take() {
                    if plain(&self.seg, self.fade_in) && plain(&seg, p.spec.fade_in) && self.k > 0 {
                        if let Some((prev, _)) = self.xfade.replace((old, 0)) {
                            let _ = self.garbage.push(prev);
                        }
                    } else {
                        let _ = self.garbage.push(old);
                    }
                }
                self.current = p.consumer;
                self.seg = seg;
                self.fade_in = p.spec.fade_in;
                self.k = 0;
                self.clock.publish(seg);
            }
        }

        // Mix.
        let mut first_left = 0.0f32;
        let mut last_left = 0.0f32;
        let mut mixed = 0u64;
        let want = if self.seg.is_paused() { 0 } else { frames.min(self.seg.stop_after.saturating_sub(self.k)) };
        let n = self.n_tracks;
        let mut gains = [(0.0f32, 0.0f32); MAX_TRACKS];
        for (g, m) in gains.iter_mut().zip(self.mix.iter()) {
            *g = (f32::from_bits(m.left.load(Ordering::Relaxed)), f32::from_bits(m.right.load(Ordering::Relaxed)));
        }
        let mut lane_peak = [0.0f32; MAX_TRACKS];
        if want > 0
            && let Some(ring) = &mut self.current
        {
            {
                let avail = (ring.slots() / n) as u64;
                mixed = want.min(avail);
                // The ring being faded out: as much of the fade as it has.
                let old = self.xfade.as_mut().and_then(|(r, done)| {
                    let take = (XFADE - *done).min((r.slots() / n) as u64).min(mixed);
                    r.read_chunk(take as usize * n).ok().map(|c| (c, take, *done))
                });
                if let Ok(chunk) = ring.read_chunk(mixed as usize * n) {
                    let (a, b) = chunk.as_slices();
                    let (oa, ob, otake, odone) = match &old {
                        Some((c, take, done)) => {
                            let (x, y) = c.as_slices();
                            (x, y, *take as usize, *done)
                        }
                        None => (&[][..], &[][..], 0, 0),
                    };
                    let fade = self.seg.stop_after != NO_STOP;
                    // A loop's join: faded out to its end and in from its start.
                    let lap = self.seg.loop_len > 0;
                    // A surround output: each lane to its channel, the fades as below.
                    let mut routes = [0usize; MAX_TRACKS];
                    if ch != 2 {
                        for (r, m) in routes.iter_mut().zip(self.mix.iter()) {
                            *r = (m.to.load(Ordering::Relaxed) as usize).min(ch - 1);
                        }
                    }
                    for j in 0..if ch == 2 { 0 } else { mixed as usize } {
                        let at = |t: usize| {
                            let i = j * n + t;
                            if i < a.len() { a[i] } else { b[i - a.len()] }
                        };
                        let was = |t: usize| {
                            let i = j * n + t;
                            if i < oa.len() { oa[i] } else { ob[i - oa.len()] }
                        };
                        let cross = (j < otake).then(|| (odone + j as u64 + 1) as f32 / (XFADE + 1) as f32);
                        let mut all = 1.0f32;
                        if fade {
                            let k = self.k + j as u64;
                            let head = if self.fade_in { k } else { u64::MAX };
                            let edge = head.min(self.seg.stop_after.saturating_sub(k + 1)).min(SCRUB_FADE);
                            all *= edge as f32 / SCRUB_FADE as f32;
                        }
                        if lap {
                            let p = (self.seg.sample_for(self.k + j as u64) - self.seg.loop_from) as u64;
                            let edge = p.min(self.seg.loop_len - 1 - p).min(SCRUB_FADE);
                            all *= edge as f32 / SCRUB_FADE as f32;
                        }
                        let frame = &mut data[ch * j..ch * (j + 1)];
                        frame.fill(0.0);
                        for t in 0..n {
                            let now = at(t);
                            let v = match cross {
                                Some(g) => now * g + was(t) * (1.0 - g),
                                None => now,
                            };
                            let gain = gains[t].0;
                            lane_peak[t] = lane_peak[t].max(now.abs() * gain);
                            frame[routes[t]] += v * gain * all;
                        }
                    }
                    for j in 0..if ch == 2 { mixed as usize } else { 0 } {
                        let at = |t: usize| {
                            let i = j * n + t;
                            if i < a.len() { a[i] } else { b[i - a.len()] }
                        };
                        let (mut l, mut r) = mix_sample(&gains[..n], at);
                        if j < otake {
                            let was = |t: usize| {
                                let i = j * n + t;
                                if i < oa.len() { oa[i] } else { ob[i - oa.len()] }
                            };
                            let (lo, ro) = mix_sample(&gains[..n], was);
                            let g = (odone + j as u64 + 1) as f32 / (XFADE + 1) as f32;
                            l = l * g + lo * (1.0 - g);
                            r = r * g + ro * (1.0 - g);
                        }
                        for (t, (g, p)) in gains[..n].iter().zip(lane_peak.iter_mut()).enumerate() {
                            *p = p.max(at(t).abs() * g.0.max(g.1));
                        }
                        if fade {
                            let k = self.k + j as u64;
                            let head = if self.fade_in { k } else { u64::MAX };
                            let edge = head.min(self.seg.stop_after.saturating_sub(k + 1)).min(SCRUB_FADE);
                            let g = edge as f32 / SCRUB_FADE as f32;
                            l *= g;
                            r *= g;
                        }
                        if lap {
                            let p = (self.seg.sample_for(self.k + j as u64) - self.seg.loop_from) as u64;
                            let edge = p.min(self.seg.loop_len - 1 - p).min(SCRUB_FADE);
                            let g = edge as f32 / SCRUB_FADE as f32;
                            l *= g;
                            r *= g;
                        }
                        data[2 * j] = l;
                        data[2 * j + 1] = r;
                    }
                    chunk.commit_all();
                    if mixed > 0 {
                        first_left = data[0];
                        last_left = data[ch * (mixed as usize - 1)];
                    }
                }
                if let Some((c, take, _)) = old {
                    c.commit_all();
                    if let Some((_, done)) = self.xfade.as_mut() {
                        // Nothing left of it: done.
                        *done = if take == 0 { XFADE } else { *done + take };
                    }
                }
                if self.xfade.as_ref().is_some_and(|(_, done)| *done >= XFADE)
                    && let Some((r, _)) = self.xfade.take()
                {
                    let _ = self.garbage.push(r);
                }
            }
        }
        for s in &mut data[ch * mixed as usize..] {
            *s = 0.0;
        }
        self.k += mixed;

        // The meters: each lane's peak and the mix's, and the mix for loudness.
        if mixed > 0 {
            for (m, &p) in self.meters.lanes.iter().zip(&lane_peak[..n]) {
                if p > f32::from_bits(m.load(Ordering::Relaxed)) {
                    m.store(p.to_bits(), Ordering::Relaxed);
                }
            }
            let played = &data[..ch * mixed as usize];
            if ch == 2 {
                for (side, m) in self.meters.master.iter().enumerate() {
                    let p = played.iter().skip(side).step_by(2).fold(0.0f32, |a, s| a.max(s.abs()));
                    if p > f32::from_bits(m.load(Ordering::Relaxed)) {
                        m.store(p.to_bits(), Ordering::Relaxed);
                    }
                }
                let room = self.tap.slots().min(played.len()) / 2 * 2;
                if let Ok(mut chunk) = self.tap.write_chunk_uninit(room) {
                    let (a, b) = chunk.as_mut_slices();
                    for (d, s) in a.iter_mut().chain(b.iter_mut()).zip(played) {
                        d.write(*s);
                    }
                    unsafe { chunk.commit_all() };
                }
            } else {
                // Each channel's peak; and the mix folded down to stereo (fold_down), for
                // the left and right meters and the loudness tap.
                for (c, m) in self.meters.wide.iter().enumerate().take(ch) {
                    let p = played.iter().skip(c).step_by(ch).fold(0.0f32, |a, s| a.max(s.abs()));
                    if p > f32::from_bits(m.load(Ordering::Relaxed)) {
                        m.store(p.to_bits(), Ordering::Relaxed);
                    }
                }
                let room = (self.tap.slots() / 2).min(mixed as usize);
                let mut peak = [0.0f32; 2];
                if let Ok(mut chunk) = self.tap.write_chunk_uninit(room * 2) {
                    let (a, b) = chunk.as_mut_slices();
                    let mut out = a.iter_mut().chain(b.iter_mut());
                    let order = device_order(ch);
                    for f in played.chunks_exact(ch).take(room) {
                        let mut mix = [0.0f32; WIDEST];
                        for c in 0..ch {
                            mix[c] = f[order[c]];
                        }
                        let lr = fold_down(&mix[..ch]);
                        for (side, v) in lr.into_iter().enumerate() {
                            peak[side] = peak[side].max(v.abs());
                            if let Some(d) = out.next() {
                                d.write(v);
                            }
                        }
                    }
                    unsafe { chunk.commit_all() };
                }
                for (m, p) in self.meters.master.iter().zip(peak) {
                    if p > f32::from_bits(m.load(Ordering::Relaxed)) {
                        m.store(p.to_bits(), Ordering::Relaxed);
                    }
                }
            }
        }

        // Starvation: the reader fell behind. The silence doesn't count as played time,
        // so the segment is re-based to keep the clock on the last real sample.
        if mixed < want {
            let silent = frames - mixed;
            self.seg.start_out += silent;
            self.clock.publish(self.seg);
            self.counters.starved_frames.fetch_add(silent, Ordering::Relaxed);
            self.counters.starved_blocks.fetch_add(1, Ordering::Relaxed);
        }

        // The speaker test, over whatever plays: noise in half-second bursts on one
        // channel, softened at each burst's ends, about -20 dBFS.
        let test = self.test.load(Ordering::Relaxed) as usize;
        if test != 0 && test <= ch {
            let (mut seed, mut low, mut n) = self.test_state;
            for f in data.chunks_exact_mut(ch) {
                seed = seed.wrapping_mul(1_664_525).wrapping_add(1_013_904_223);
                let white = (seed >> 8) as f32 / (1u32 << 24) as f32 * 2.0 - 1.0;
                // The top taken off, so it is a hiss a small speaker and a subwoofer both give.
                low += 0.15 * (white - low);
                let at = n % SAMPLE_RATE as u64;
                let half = SAMPLE_RATE as u64 / 2;
                let edge = at.min(half.saturating_sub(at)).min(480) as f32 / 480.0;
                if at < half {
                    f[test - 1] += low * 0.45 * edge;
                }
                n += 1;
            }
            self.test_state = (seed, low, n);
        } else if self.test_state.2 != 0 {
            self.test_state.2 = 0;
        }
        self.delay.process(data, self.output_delay.load(Ordering::Relaxed) as usize);
        if self.silent.load(Ordering::Relaxed) {
            data.fill(0.0);
        }
        self.clock.advance(frames, latency);
        if let (Some(m), true) = (&mut self.monitor, mixed > 0) {
            let _ = m.push(Monitor { segment: self.seg.id, out: rendered, frames: mixed as u32, first_left, last_left });
        }

        let took = t0.elapsed();
        let c = &self.counters;
        c.blocks.fetch_add(1, Ordering::Relaxed);
        c.frames.fetch_add(frames, Ordering::Relaxed);
        c.max_callback_ns.fetch_max(took.as_nanos() as u64, Ordering::Relaxed);
        if took > Duration::from_secs_f64(frames as f64 / SAMPLE_RATE as f64) {
            c.callback_overruns.fetch_add(1, Ordering::Relaxed);
        }
    }
}

/// One frame of a surround mix (FL FR FC LFE BL BR, and SL SR) as stereo: the center,
/// the backs and the sides at -3 dB into their side, the LFE left out. As the mix graph
/// folds a bus down (graph::mix_gain).
#[inline(always)]
pub fn fold_down(f: &[f32]) -> [f32; 2] {
    const H: f32 = std::f32::consts::FRAC_1_SQRT_2;
    let side = |i: usize| f.get(i).copied().unwrap_or(0.0);
    [f[0] + H * (f[2] + side(4) + side(6)), f[1] + H * (f[2] + side(5) + side(7))]
}

/// A track's left and right gains for a gain and a pan (-1 left, 0 center, 1 right),
/// constant power.
pub fn pan_gains(gain: f32, pan: f32) -> (f32, f32) {
    let p = pan.clamp(-1.0, 1.0);
    (gain * ((1.0 - p) / 2.0).sqrt(), gain * ((1.0 + p) / 2.0).sqrt())
}

/// One stereo sample of the mix: each track's sample (`sample(t)`) by its gains, summed
/// in track order. Playback and rendering both mix with this, so a render is the
/// monitors' mix to the sample.
#[inline(always)]
pub fn mix_sample(gains: &[(f32, f32)], sample: impl Fn(usize) -> f32) -> (f32, f32) {
    let (mut l, mut r) = (0.0f32, 0.0f32);
    for (t, g) in gains.iter().enumerate() {
        let s = sample(t);
        l += s * g.0;
        r += s * g.1;
    }
    (l, r)
}

/// The mix of timeline samples `[from, from + out.len() / 2)` into `out`, left and right
/// interleaved, as playback at normal speed plays it (no scrub or loop fades): each
/// track read with its join fades, then mixed by `mix_sample`. `planes` is scratch, a
/// buffer a track, grown as needed.
pub fn mix_range(tracks: &[TrackSource], gains: &[(f32, f32)], from: i64, out: &mut [f32], planes: &mut Vec<Vec<f32>>, scratch: &mut Vec<u8>) -> Result<()> {
    let len = out.len() / 2;
    planes.resize_with(tracks.len(), Vec::new);
    for (tr, plane) in tracks.iter().zip(planes.iter_mut()) {
        plane.resize(len, 0.0);
        tr.read(from, &mut plane[..len], scratch).with_context(|| tr.describe())?;
    }
    let gains = &gains[..tracks.len().min(gains.len())];
    for j in 0..len {
        let (l, r) = mix_sample(gains, |t| planes[t][j]);
        out[2 * j] = l;
        out[2 * j + 1] = r;
    }
    Ok(())
}

/// Timeline samples `[from, from + out.len() / tracks.len())` of `tracks` into `out`,
/// a track a channel, interleaved: a surround mix's channels (the mix graph's output, in
/// the order FL FR FC LFE BL BR SL SR) as a file has them. `planes` is scratch.
pub fn read_channels(tracks: &[TrackSource], from: i64, out: &mut [f32], planes: &mut Vec<Vec<f32>>, scratch: &mut Vec<u8>) -> Result<()> {
    let ch = tracks.len().max(1);
    let len = out.len() / ch;
    planes.resize_with(tracks.len(), Vec::new);
    for (tr, plane) in tracks.iter().zip(planes.iter_mut()) {
        plane.resize(len, 0.0);
        tr.read(from, &mut plane[..len], scratch).with_context(|| tr.describe())?;
    }
    for j in 0..len {
        for (c, plane) in planes.iter().enumerate() {
            out[ch * j + c] = plane[j];
        }
    }
    Ok(())
}

fn secs_to_samples(d: Duration) -> u64 {
    (d.as_nanos() * SAMPLE_RATE as u128 / 1_000_000_000) as u64
}

/// The reader thread: fills each segment's ring in playback order, ahead of the callback.
fn reader(shared: Arc<Mutex<Arc<Vec<TrackSource>>>>, fills: mpsc::Receiver<Fill>, errors: Arc<Mutex<Vec<String>>>) {
    // Lanes in the ring: one per track, or one silent lane when there are none.
    let n = shared.lock().unwrap().len().max(1);
    let mut scratch = vec![0u8; 0];
    let mut planes: Vec<Vec<f32>> = (0..n).map(|_| vec![0.0; (READ_BLOCK * MAX_RATE + 2) as usize]).collect();
    let mut next: Option<Fill> = fills.recv().ok();
    while let Some(mut fill) = next.take() {
        let spec = fill.spec;
        let map = spec.segment(0);
        let mut produced = 0u64;
        'segment: loop {
            if produced >= spec.stop_after {
                // Window complete: dropping the producer tells the callback no more is coming.
                drop(fill);
                next = fills.recv().ok();
                break 'segment;
            }
            // A loop's pass stops at its end, so each read is of samples in a row.
            let want = READ_BLOCK.min(spec.stop_after - produced).min(map.until_wrap(produced));
            // Wait for room, watching for a newer segment.
            while fill.producer.slots() < want as usize * n {
                match fills.try_recv() {
                    Ok(f) => {
                        next = Some(f);
                        break 'segment;
                    }
                    Err(mpsc::TryRecvError::Disconnected) => return,
                    Err(mpsc::TryRecvError::Empty) => std::thread::sleep(Duration::from_millis(2)),
                }
            }
            if let Ok(f) = fills.try_recv() {
                next = Some(f);
                break 'segment;
            }
            // Timeline span this pass needs, read once per track.
            let t_first = map.sample_for(produced);
            let t_last = map.sample_for(produced + want - 1);
            let lo = t_first.min(t_last);
            let span = (t_first.max(t_last) - lo + 1) as usize;
            let tracks = shared.lock().unwrap().clone();
            for (tr, plane) in tracks.iter().zip(planes.iter_mut()) {
                if let Err(e) = tr.read(lo, &mut plane[..span], &mut scratch) {
                    plane[..span].fill(0.0);
                    if let Ok(mut v) = errors.lock() {
                        v.push(format!("{}: {e}", tr.describe()));
                    }
                }
            }
            let chunk = match fill.producer.write_chunk_uninit(want as usize * n) {
                Ok(c) => c,
                Err(_) => continue,
            };
            let mut filled = 0;
            chunk.fill_from_iter((0..want).flat_map(|j| {
                let idx = (map.sample_for(produced + j) - lo) as usize;
                planes.iter().map(move |p| p[idx])
            }).inspect(|_| filled += 1));
            debug_assert_eq!(filled, want as usize * n);
            produced += want;
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn delay_line_holds_the_sound_back_exactly() {
        let mut d = DelayLine::new(2);
        let delay = 1000;
        // 10 blocks of 512 frames; left carries the frame index, right its negative.
        let mut out = Vec::new();
        for b in 0..10 {
            let mut block: Vec<f32> = (0..512).flat_map(|i| [(b * 512 + i) as f32 + 1.0, -((b * 512 + i) as f32 + 1.0)]).collect();
            d.process(&mut block, delay);
            out.extend(block.chunks(2).map(|f| (f[0], f[1])));
        }
        for (i, &(l, r)) in out.iter().enumerate() {
            let want = if i < delay { 0.0 } else { (i - delay) as f32 + 1.0 };
            assert_eq!((l, r), (want, -want), "frame {i}");
        }
        // A new delay starts in silence rather than replaying what already played.
        let mut block = vec![1.0f32; 2 * 512];
        d.process(&mut block, 300);
        assert!(block[..600].iter().all(|&s| s == 0.0) && block[600..].iter().all(|&s| s == 1.0));
        // No delay leaves the sound alone.
        let mut block = vec![0.5f32; 2 * 512];
        d.process(&mut block, 0);
        assert!(block.iter().all(|&s| s == 0.5));
    }

    #[test]
    fn a_surround_delay_line_keeps_each_channel_and_a_frame_folds_down() {
        let mut d = DelayLine::new(6);
        let mut out = Vec::new();
        for b in 0..4 {
            let mut block: Vec<f32> = (0..256).flat_map(|i| (0..6).map(move |c| (b * 256 + i) as f32 * 10.0 + c as f32)).collect();
            d.process(&mut block, 100);
            out.extend(block);
        }
        for (i, f) in out.chunks(6).enumerate() {
            for (c, v) in f.iter().enumerate() {
                let want = if i < 100 { 0.0 } else { (i - 100) as f32 * 10.0 + c as f32 };
                assert_eq!(*v, want, "frame {i} channel {c}");
            }
        }
        let h = std::f32::consts::FRAC_1_SQRT_2;
        assert_eq!(fold_down(&[1.0, 0.0, 0.0, 0.0, 0.0, 0.0]), [1.0, 0.0]);
        assert_eq!(fold_down(&[0.0, 0.0, 1.0, 0.0, 0.0, 0.0]), [h, h], "the center into both");
        assert_eq!(fold_down(&[0.0, 0.0, 0.0, 1.0, 0.0, 0.0]), [0.0, 0.0], "the LFE left out");
        assert_eq!(fold_down(&[0.0, 0.0, 0.0, 0.0, 0.5, 1.0]), [0.5 * h, h], "each back into its side");
        assert_eq!(fold_down(&[0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0]), [h, 0.0], "a 7.1's side too");
    }
}

// Linux's: RLIMIT_RTTIME and its SIGXCPU. Windows has no slice that ends a real-time
// thread, so nothing overruns there to count (it failed there, 0 overruns).
#[cfg(all(test, feature = "rtkit", target_os = "linux"))]
mod rttime {
    use super::*;

    /// A real-time thread spinning past its slice is put back to normal priority, not
    /// killed (with the engine) by SIGXCPU. Needs RtKit: skipped where it refuses.
    #[test]
    fn a_thread_over_its_real_time_slice_survives() {
        let survived = std::thread::spawn(|| {
            guard_rttime();
            if audio_thread_priority::promote_current_thread_to_real_time(512, 48_000).is_err() {
                eprintln!("RtKit refused real-time priority: skipped");
                return None;
            }
            let t0 = Instant::now();
            while t0.elapsed() < Duration::from_millis(60) && realtime_overruns() == 0 {
                std::hint::spin_loop();
            }
            Some(realtime_overruns())
        })
        .join()
        .unwrap();
        if let Some(n) = survived {
            assert!(n >= 1, "the slice is about 10 ms; 60 ms of spinning overran it");
        }
    }
}
