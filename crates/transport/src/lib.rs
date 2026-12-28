//! Play, pause, seek, JKL and reverse, following the audio clock.
//!
//! The audio engine owns time (see `audio::clock`). The transport turns intent (play,
//! shuttle, step, seek) into audio segments, and the pacer picks, at every display
//! refresh, the frame each layer should be showing for the sample the clock says is
//! leaving the DAC. Positions are timeline samples at 48 kHz; frames are the
//! sequence rate's frames, with a paused playhead resting on the first sample of the
//! frame it shows.

pub mod pacer;

use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::mpsc::{Receiver, Sender, channel};
use std::sync::{Arc, Mutex};
use std::thread::JoinHandle;
use std::time::{Duration, Instant};

use anyhow::Result;
use audio::clock::Clock;
use audio::engine::{AudioEngine, EngineConfig};
use audio::source::TrackSource;
use cache::pool::{DecodePool, PoolConfig};
use media::time::{Rate, Time};

pub use pacer::{Layer, Limit, Watch, Pacer, PacerConfig, PacerOutputs, PacerSnapshot, PacerStats, Picture, Piece, Present, Timed, Program, StageFeed, Staged};

/// JKL shuttle speeds, as multiples of normal speed; each press of J or L steps up.
pub const SHUTTLE_SPEEDS: [i32; 4] = [1, 2, 4, 8];

pub struct TransportConfig {
    /// The sequence frame rate.
    pub rate: Rate,
    pub audio: EngineConfig,
    pub pool: PoolConfig,
    pub pacer: PacerConfig,
    /// Keep a log of every pacer tick (for tests).
    pub log_presents: bool,
    /// Whether audio tracks count toward the end of the timeline (a sequence), or only
    /// the picture does (a bed of sound under some clips).
    pub audio_sets_end: bool,
    /// Run the pacer on its own timer thread. When false, the caller takes it with
    /// `take_pacer` and ticks it from the display's vsync.
    pub pacer_thread: bool,
}

/// What the transport was last asked to do.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Motion {
    Paused,
    Playing { num: i32, den: u32 },
}

pub struct Transport {
    audio: AudioEngine,
    clock: Arc<Clock>,
    pool: Arc<DecodePool>,
    rate: Rate,
    picture: Arc<Mutex<Picture>>,
    stats: Arc<PacerStats>,
    presents: Option<Receiver<Present>>,
    stop: Arc<AtomicBool>,
    pacer: Option<JoinHandle<()>>,
    external: Option<Pacer>,
    display_latency: Arc<std::sync::atomic::AtomicI64>,
    motion: Motion,
    /// The last seek or step: its segment and the sample it rests at. Until the audio
    /// callback has taken that segment up, the clock still says where it was before, so
    /// a play straight after starts from here instead.
    resting: Option<(u64, i64)>,
    /// The frame the last seek or step parked on, until playing again: the next step
    /// goes on from it, not from the picture, which is a refresh or so behind, so
    /// steps sent faster than the screen refreshes are none of them lost.
    parked: Option<i64>,
    /// The frames `play_loop` is looping, until another command.
    looping: Option<(i64, i64)>,
    /// The frame `play_once` stops on, until it is reached or another command comes.
    until: Option<i64>,
    intent: pacer::Intent,
    /// The layers playing, shared with the pacer.
    program: pacer::SharedProgram,
    screen: pacer::Screen,
    watch: Arc<pacer::Watch>,
    shuttle_cap: Arc<std::sync::atomic::AtomicI64>,
    /// The frame after the last one any layer or track covers; playback stops at it
    /// and at 0. None with nothing to play.
    end: Option<i64>,
    /// The sequence's own length in frames, counting pieces that do not play (turned
    /// off, offline): the end is never before it.
    length: Option<i64>,
    bound: pacer::Bound,
    audio_sets_end: bool,
    /// A seek or step may park past the end (the space after the last clip
    /// can be reached and cut into), not only on it. Play still stops there.
    pub past_end: bool,
    video_delay: Arc<std::sync::atomic::AtomicI64>,
    /// The clips the decoders have been warmed for. Workers keep their decoders, so a
    /// new program warms only clips new to it: an edit remade every refresh while
    /// dragging would otherwise set every worker decoding a frame of each clip again.
    warmed: std::collections::HashSet<cache::clip::ClipId>,
}

impl Transport {
    pub fn open(layers: Vec<Layer>, tracks: Vec<TrackSource>, cfg: TransportConfig) -> Result<Transport> {
        let pool = Arc::new(DecodePool::new(cfg.pool));
        let end = program_end(&layers, if cfg.audio_sets_end { &tracks } else { &[] }, cfg.rate);
        let audio = AudioEngine::open(tracks, cfg.audio)?;
        let clock = audio.clock();
        let picture = Arc::new(Mutex::new(Picture::default()));
        let stats = Arc::new(PacerStats::default());
        let (log, presents): (Option<Sender<Present>>, Option<Receiver<Present>>) = if cfg.log_presents {
            let (tx, rx) = channel();
            (Some(tx), Some(rx))
        } else {
            (None, None)
        };
        let out = PacerOutputs { picture: picture.clone(), stats: stats.clone(), log };
        let clips = distinct_clips(&layers);
        pool.warm(&clips);
        let warmed = clips.iter().map(|c| c.id).collect();
        let program = Arc::new(Mutex::new(Program { layers: Arc::new(layers), generation: 0 }));
        let pacer = Pacer::new(clock.clone(), pool.clone(), program.clone(), cfg.rate, cfg.pacer, out);
        let display_latency = pacer.display_latency();
        let intent = pacer.intent();
        let bound = pacer.bound();
        let video_delay = pacer.video_delay();
        let screen = pacer.screen();
        let watch = pacer.watch();
        let shuttle_cap = pacer.shuttle_cap();
        let stop = Arc::new(AtomicBool::new(false));
        let stop2 = stop.clone();
        let (handle, external) = if cfg.pacer_thread {
            (Some(std::thread::Builder::new().name("pacer".into()).spawn(move || pacer.run(stop2))?), None)
        } else {
            (None, Some(pacer))
        };
        Ok(Transport {
            audio,
            clock,
            pool,
            rate: cfg.rate,
            picture,
            stats,
            presents,
            stop,
            pacer: handle,
            external,
            display_latency,
            motion: Motion::Paused,
            resting: None,
            parked: None,
            looping: None,
            until: None,
            intent,
            program,
            end,
            bound,
            length: None,
            audio_sets_end: cfg.audio_sets_end,
            past_end: false,
            video_delay,
            warmed,
            screen,
            watch,
            shuttle_cap,
        })
    }

    pub fn rate(&self) -> Rate {
        self.rate
    }

    /// The pacer, for a caller that ticks it from vsync (`pacer_thread: false`).
    pub fn take_pacer(&mut self) -> Option<Pacer> {
        self.external.take()
    }

    /// Samples between the DAC and the pixels: positive when the picture would
    /// otherwise lead the sound.
    pub fn set_display_latency(&self, samples: i64) {
        self.display_latency.store(samples, Ordering::Relaxed);
    }

    pub fn display_latency(&self) -> i64 {
        self.display_latency.load(Ordering::Relaxed)
    }

    /// Offset for gear downstream that delays the picture or the sound, in samples:
    /// positive holds the sound back, negative the picture. Both are delay lines, so
    /// every start, stop and seek reaches the far end together, only later.
    pub fn set_sync_offset(&mut self, samples: i64) -> Result<()> {
        let max = audio::engine::MAX_OUTPUT_DELAY as i64;
        anyhow::ensure!(samples.abs() <= max, "sync offset {samples} is more than {max} samples either way");
        self.audio.set_output_delay(samples.max(0) as u64)?;
        self.video_delay.store((-samples).max(0), Ordering::Relaxed);
        Ok(())
    }

    pub fn sync_offset(&self) -> i64 {
        self.audio.output_delay() as i64 - self.video_delay.load(Ordering::Relaxed)
    }

    /// The frame the picture is on, before any hold-back for downstream gear: where
    /// the sound is. Reversals and stops start from here.
    pub fn shown_frame(&self) -> i64 {
        if self.video_delay.load(Ordering::Relaxed) == 0 {
            return self.picture.lock().unwrap().frame;
        }
        self.playhead_frame()
    }

    /// The frame the picture is due on now by the clock, before any hold-back: as the
    /// pacer reckons it, but without waiting for a refresh to have shown it. A seek or
    /// step counts from when it is sent, though the sound already queued plays out first.
    pub fn playhead_frame(&self) -> i64 {
        let out = (self.clock.now_out() as i64 + self.display_latency()).max(0) as u64;
        let seg = self.clock.segment_at(out);
        if let Some((id, rest)) = self.resting
            && seg.id < id
        {
            return self.rate.time_to_frame(Time::from_samples(rest));
        }
        let stride = pacer::stride(&seg, self.shuttle_cap.load(Ordering::Relaxed));
        self.rate.time_to_frame(Time::from_samples(seg.position_at(out))).div_euclid(stride) * stride
    }

    /// Drop the layers' files from the OS page cache and every decoded frame from RAM,
    /// so the next frames come cold from the drive.
    pub fn evict_caches(&self) {
        self.pool.clear_cache();
        for c in distinct_clips(&self.layers()) {
            c.evict_page_cache();
        }
    }

    /// Play new layers and tracks from now on (the timeline was edited), keeping the
    /// number of each. Whatever the transport was doing it carries on doing, from where
    /// it is, so nothing read ahead from the old timeline is heard or shown.
    pub fn set_program(&mut self, layers: Vec<Layer>, tracks: Vec<TrackSource>) -> Result<()> {
        self.end = program_end(&layers, if self.audio_sets_end { &tracks } else { &[] }, self.rate).max(self.length);
        self.audio.set_tracks(tracks)?;
        let new: Vec<_> = distinct_clips(&layers).into_iter().filter(|c| !self.warmed.contains(&c.id)).collect();
        if !new.is_empty() {
            self.warmed.extend(new.iter().map(|c| c.id));
            self.pool.warm(&new);
        }
        {
            let mut p = self.program.lock().unwrap();
            p.layers = Arc::new(layers);
            p.generation += 1;
        }
        // A new segment from where the sound has been read to: the reader starts again
        // from the new tracks, and the callback switches over seamlessly.
        match (self.looping, self.motion) {
            (Some((from, to)), _) => self.play_loop(from, to, true)?,
            (None, Motion::Playing { num, den }) => self.play_speed(num, den)?,
            (None, Motion::Paused) => {
                // By the clock, as a restarted session parks, not the picture on
                // screen: right after a seek or step the screen still shows the old
                // frame, and parking there would undo the seek.
                let here = self.playhead_frame();
                self.seek(here)?
            }
        };
        Ok(())
    }

    /// The layers as they are now. The lock is held only to copy the handle: the
    /// pacer takes it every refresh, and a thread put off the CPU while holding it would
    /// hold the picture up too.
    fn layers(&self) -> Arc<Vec<Layer>> {
        self.program.lock().unwrap().layers.clone()
    }

    /// The (clip, clip frame) each layer shows at timeline frame `n`.
    fn frames_at(&self, n: i64) -> Vec<(Arc<cache::clip::Clip>, i64)> {
        let screen = self.screen.read().unwrap().clone();
        self.layers().iter().enumerate().filter_map(|(i, l)| l.frame_at(n, pacer::want(&screen, i))).collect()
    }

    /// Fast shuttle shows every (N x `k`)th frame at Nx: `k` > 1 caps the pictures a second.
    pub fn set_shuttle_cap(&self, k: i64) {
        self.shuttle_cap.store(k.max(1), Ordering::Relaxed);
    }

    /// What playback is doing, for background work that should keep out of its way.
    pub fn watch(&self) -> Arc<pacer::Watch> {
        self.watch.clone()
    }

    /// Each layer's original clip and clip frame at timeline frame `n`.
    pub fn pieces_at(&self, n: i64) -> Vec<Option<(Arc<cache::clip::Clip>, i64)>> {
        self.layers().iter().map(|l| l.piece_at(n)).collect()
    }

    /// Counts the times the layers were swapped for new ones (an edit, a new sequence).
    pub fn generation(&self) -> u64 {
        self.program.lock().unwrap().generation
    }

    /// Every original the layers show, once each.
    pub fn clips(&self) -> Vec<Arc<cache::clip::Clip>> {
        let layers = self.layers();
        let mut seen = std::collections::HashSet::new();
        layers.iter().flat_map(|l| l.pieces.iter()).filter(|p| seen.insert(p.clip.id)).map(|p| p.clip.clone()).collect()
    }

    /// Each different set of originals shown together anywhere on the timeline, one
    /// per layer (None where a layer shows nothing): what playback must keep up with at
    /// its heaviest.
    pub fn moments(&self) -> Vec<Vec<Option<Arc<cache::clip::Clip>>>> {
        let layers = self.layers();
        let mut starts: Vec<i64> = layers.iter().flat_map(|l| l.pieces.iter().map(|p| p.at)).collect();
        starts.sort_unstable();
        starts.dedup();
        let mut seen = std::collections::HashSet::new();
        let mut out = Vec::new();
        for at in starts {
            let set: Vec<Option<Arc<cache::clip::Clip>>> = layers.iter().map(|l| l.piece_at(at).map(|(c, _)| c)).collect();
            if seen.insert(set.iter().map(|c| c.as_ref().map(|c| c.id)).collect::<Vec<_>>()) {
                out.push(set);
            }
        }
        out
    }

    /// Shared handle for each layer's size on screen, which decides which proxy shows.
    pub fn screen(&self) -> pacer::Screen {
        self.screen.clone()
    }

    pub fn clock(&self) -> Arc<Clock> {
        self.clock.clone()
    }

    pub fn pool(&self) -> &Arc<DecodePool> {
        &self.pool
    }

    pub fn audio(&mut self) -> &mut AudioEngine {
        &mut self.audio
    }

    pub fn motion(&self) -> Motion {
        self.motion
    }

    /// What is on screen now.
    pub fn picture(&self) -> Picture {
        self.picture.lock().unwrap().clone()
    }

    pub fn reset_pacer_stats(&self) {
        self.stats.reset();
        self.pool.reset_stats();
    }

    pub fn pacer_stats(&self) -> PacerSnapshot {
        self.stats.snapshot()
    }

    /// The pacer's tick log, when the transport was opened with `log_presents`.
    pub fn presents(&self) -> Option<&Receiver<Present>> {
        self.presents.as_ref()
    }

    /// The frame after the timeline's last one, if it has layers.
    pub fn end(&self) -> Option<i64> {
        self.end
    }

    /// The sequence's own length (see `length`); set before `set_program`, or after
    /// `open` (the end follows at once).
    pub fn set_length(&mut self, frames: Option<i64>) {
        self.length = frames;
        self.end = self.end.max(frames);
    }

    /// Whether the picture is held at the start or end of the timeline.
    pub fn limit(&self) -> Limit {
        self.picture.lock().unwrap().limit
    }

    /// `frame` moved inside the timeline, and which bound it was moved to, if any.
    /// Where a seek or step may park: any frame, or the end itself, one past the last
    /// frame (Avid's end of the sequence: nothing shows, and an edit there goes after
    /// everything). Play still stops on the last frame.
    fn clamp(&self, frame: i64) -> (i64, Limit) {
        match self.end {
            _ if frame < 0 => (0, Limit::Start),
            Some(e) if frame >= e && self.past_end => (frame, Limit::End),  // past the end: nothing shows, as on the end itself
            Some(e) if frame >= e => (e.max(0), Limit::End),
            _ => (frame, Limit::None),
        }
    }

    /// Timeline sample at the DAC now; after a seek or step, where it went from when it
    /// is sent, though the sound already queued plays out first. Reported with the
    /// frame, so the two always agree: a client placing its playhead from either is
    /// never sent back to where the sound was before the seek.
    pub fn position(&self) -> i64 {
        if let Some((id, rest)) = self.resting
            && self.clock.segment_at(self.clock.now_out()).id < id
        {
            return rest;
        }
        self.clock.now_estimate()
    }

    /// Timeline frame at the DAC now, as `position`.
    pub fn frame(&self) -> i64 {
        self.rate.time_to_frame(Time::from_samples(self.position()))
    }

    /// Play forward at normal speed from the current position.
    pub fn play(&mut self) -> Result<u64> {
        self.play_speed(1, 1)
    }

    /// Play at `num/den` times normal speed (negative is reverse) from the current position.
    pub fn play_speed(&mut self, num: i32, den: u32) -> Result<u64> {
        // Parked at the end, past the last frame: forward has nowhere to go, so stay.
        if num > 0
            && let (Some(e), Some(p)) = (self.end, self.parked)
            && p >= e
        {
            return self.seek(e);
        }
        self.looping = None;
        self.until = None;
        self.parked = None;
        let mut at = self.here();
        // Reversing (L straight to J, or J to L): a brief software K. Hold on the frame on
        // screen until the first frames the other way are decoded, then go. After fast
        // shuttle only every Nth frame behind the playhead was ever decoded.
        let reversing = matches!(self.motion, Motion::Playing { num: was, .. } if was.signum() == -num.signum());
        // Starting from still, the same: the next frame can still be on its way (a
        // prefetch just after a seek, on one thread), and three refreshes went by late.
        let starting = !matches!(self.motion, Motion::Playing { .. });
        if reversing || starting {
            let shown = self.shown_frame();
            let dir = num.signum() as i64;
            let lead: Vec<(Arc<cache::clip::Clip>, i64)> = (1..=REVERSE_LEAD).flat_map(|d| self.frames_at(shown + dir * d)).collect();
            // Already decoded, as it mostly is from still: straight on.
            if reversing || !lead.iter().all(|(c, n)| self.pool.wait_ready(c, *n, Duration::ZERO).is_some()) {
                if reversing {
                    let id = self.audio.hold_at(self.rate.frame_to_sample(shown))?;
                    self.set_intent(id, shown, dir, 1);
                    self.motion = Motion::Paused;
                }
                let t0 = Instant::now();
                let deadline = t0 + REVERSE_WAIT_MAX;
                // Only the first frame: waiting for more makes the key feel slow, and a few
                // stale refreshes while prefetch catches up on the new direction are invisible.
                let refs: Vec<(&Arc<cache::clip::Clip>, i64)> = lead.iter().map(|(c, n)| (c, *n)).collect();
                self.pool.request_many(&refs, cache::pool::Priority::Now);
                for (c, n) in &lead {
                    self.pool.wait_ready(c, *n, deadline.saturating_duration_since(Instant::now()));
                }
                if reversing {
                    self.stats.note_reverse_wait(t0.elapsed());
                    at = self.rate.frame_to_sample(shown);
                }
            }
        }
        self.go(at, num, den)
    }

    /// Playing, carry on from timeline sample `at` at the same speed: a ganged monitor
    /// brought level with the other (the engine's level_gang). None when it is not
    /// playing, or plays a loop.
    pub fn carry_on_from(&mut self, at: i64) -> Result<Option<u64>> {
        match self.motion {
            Motion::Playing { num, den } if num != 0 && self.looping.is_none() => self.go(at, num, den).map(Some),
            _ => Ok(None),
        }
    }

    /// Whether what is at the DAC now is segment `id` or one after it, and moving: a
    /// play sent is heard, so `position` says where it has reached.
    pub fn heard_moving(&self, id: u64) -> bool {
        let s = self.clock.segment_at(self.clock.now_out());
        s.id >= id && s.num != 0
    }

    /// Play from timeline sample `at` at `num/den`, up to the start or the end of the
    /// timeline, and hold there.
    fn go(&mut self, mut at: i64, num: i32, den: u32) -> Result<u64> {
        let mut limit = Limit::None;
        if let Some(e) = self.end {
            at = at.clamp(0, self.rate.frame_to_sample((e - 1).max(0)));
        }
        let id = match (num > 0, self.end) {
            (true, None) => self.audio.play(at, num, den)?,
            (true, Some(e)) => {
                limit = Limit::End;
                let last = self.rate.frame_to_sample((e - 1).max(0));
                // Already stopped at the end: don't play the last frame's sound again.
                let left = if self.limit() == Limit::End { 0 } else { (self.rate.frame_to_sample(e) - at).max(0) as u64 };
                self.audio.play_until(at, num, den, (left * den as u64).div_ceil(num as u64), last)?
            }
            (false, _) => {
                limit = Limit::Start;
                at = at.max(0);
                self.audio.play_until(at, num, den, (at as u64 * den as u64).div_ceil(num.unsigned_abs() as u64), 0)?
            }
        };
        *self.bound.lock().unwrap() = (limit != Limit::None).then_some((id, limit));
        let stride = if num.unsigned_abs() > den { (num.unsigned_abs() / den) as i64 * self.shuttle_cap.load(Ordering::Relaxed).max(1) } else { 1 };
        self.set_intent(id, self.rate.time_to_frame(media::time::Time::from_samples(at)), num.signum() as i64, stride);
        self.motion = Motion::Playing { num, den };
        Ok(id)
    }

    /// Where playing starts from: where the sound has reached, or a seek or step not
    /// yet taken up.
    fn here(&self) -> i64 {
        match self.resting {
            Some((id, rest)) if self.clock.segment().id < id => rest,
            _ => self.clock.rendered_position(),
        }
    }

    /// Play frames [from, to) over and over at normal speed, from `from`, or with
    /// `keep_place` from where it is if that is inside. The sound joins the end to the
    /// start with no gap, and the picture follows the clock round.
    pub fn play_loop(&mut self, from: i64, to: i64, keep_place: bool) -> Result<u64> {
        anyhow::ensure!(from >= 0 && to > from, "a loop needs frames from < to, not {from}..{to}");
        self.parked = None;
        let (a, b) = (self.rate.frame_to_sample(from), self.rate.frame_to_sample(to));
        let here = self.here();
        let at = if keep_place && (a..b).contains(&here) { here } else { a };
        let id = self.audio.play_loop(at, a, (b - a) as u64)?;
        *self.bound.lock().unwrap() = None;
        self.set_intent(id, self.rate.time_to_frame(Time::from_samples(at)), 1, 1);
        self.motion = Motion::Playing { num: 1, den: 1 };
        self.looping = Some((from, to));
        Ok(id)
    }

    /// Play frames [from, to) once at normal speed and stop on `to` (`stop_if_reached`,
    /// asked each turn of the engine's loop, makes the stop), until another transport
    /// command.
    pub fn play_once(&mut self, from: i64, to: i64) -> Result<u64> {
        anyhow::ensure!(from >= 0 && to > from, "playing once needs frames from < to, not {from}..{to}");
        self.seek(from)?;
        let id = self.play()?;
        self.until = Some(to);
        Ok(id)
    }

    /// The frame `play_once` is playing to.
    pub fn until(&self) -> Option<i64> {
        self.until
    }

    /// A play that is under way stops on `to` (a session made again mid-play keeps its stop).
    pub fn set_until(&mut self, to: Option<i64>) {
        self.until = to;
    }

    /// `play_once` having reached its last frame: held on the frame after it.
    pub fn stop_if_reached(&mut self) -> Result<bool> {
        match self.until {
            Some(to) if !matches!(self.motion, Motion::Playing { .. }) || self.frame() >= to => {
                if matches!(self.motion, Motion::Playing { .. }) {
                    self.seek(to)?;
                }
                self.until = None;
                Ok(true)
            }
            _ => Ok(false),
        }
    }

    /// What `play_loop` is looping, until another transport command.
    pub fn looping(&self) -> Option<(i64, i64)> {
        self.looping
    }

    /// K: hold where playback has reached.
    pub fn pause(&mut self) -> Result<u64> {
        self.looping = None;
        self.until = None;
        // Parked by a seek or step, not playing: already at rest where it was sent. Its
        // hold may not have reached the sound yet, and pausing the sound now would rest it
        // where it still is, undoing the seek (a pause sent just after a seek put the
        // record monitor back on the frame before it).
        if matches!(self.motion, Motion::Paused)
            && self.parked.is_some()
            && let Some((id, _)) = self.resting
        {
            return Ok(id);
        }
        // Shuttling faster than 1x shows every Nth frame: stop on the frame on screen,
        // not on one between them that was never shown (or decoded).
        if let Motion::Playing { num, den } = self.motion
            && num.unsigned_abs() > den
        {
            let shown = self.shown_frame();
            return self.seek(shown);
        }
        let id = self.audio.pause()?;
        self.motion = Motion::Paused;
        self.parked = None;
        Ok(id)
    }

    /// L: play forward, or step up through the shuttle speeds if already playing forward.
    pub fn shuttle_forward(&mut self) -> Result<u64> {
        let speed = next_shuttle(self.motion, true);
        self.play_speed(speed, 1)
    }

    /// J: play backward, or step up through the shuttle speeds if already playing backward.
    pub fn shuttle_back(&mut self) -> Result<u64> {
        let speed = next_shuttle(self.motion, false);
        self.play_speed(-speed, 1)
    }

    /// Hold at the start of `frame`, silently.
    pub fn seek(&mut self, frame: i64) -> Result<u64> {
        self.looping = None;
        self.until = None;
        let (frame, limit) = self.clamp(frame);
        let at = self.rate.frame_to_sample(frame);
        let id = self.audio.hold_at(at)?;
        self.resting = Some((id, at));
        self.parked = Some(frame);
        *self.bound.lock().unwrap() = (limit != Limit::None).then_some((id, limit));
        self.set_intent(id, frame, 0, 1);
        self.motion = Motion::Paused;
        Ok(id)
    }

    /// Where a step goes on from: the frame a seek or step parked on, else `shown`.
    pub fn step_from(&self, shown: i64) -> i64 {
        self.parked.unwrap_or(shown)
    }

    /// Step to `frame`: play its samples once, then hold at its start, so the picture
    /// stays on it. Arrow keys and audible scrubbing go through here.
    pub fn step_to(&mut self, frame: i64) -> Result<u64> {
        self.looping = None;
        self.until = None;
        if self.clamp(frame).1 != Limit::None {
            return self.seek(frame);
        }
        let at = self.rate.frame_to_sample(frame);
        let window = self.rate.samples_in_frame(frame) as u64;
        let id = self.audio.scrub_then_hold(at, window, at)?;
        self.resting = Some((id, at));
        self.parked = Some(frame);
        self.set_intent(id, frame, 0, 1);
        self.motion = Motion::Paused;
        Ok(id)
    }

    fn set_intent(&self, id: u64, frame: i64, dir: i64, stride: i64) {
        let frame = frame.div_euclid(stride) * stride;
        *self.intent.lock().unwrap() = Some((id, frame, dir, stride));
        // Start decoding now rather than at the pacer's next refresh.
        let frames = self.frames_at(frame);
        let refs: Vec<(&Arc<cache::clip::Clip>, i64)> = frames.iter().map(|(c, n)| (c, *n)).collect();
        self.pool.request_many(&refs, cache::pool::Priority::Now);
    }

    /// Wait until the audio callback has switched to segment `id`.
    pub fn wait_applied(&self, id: u64, timeout: Duration) -> bool {
        self.audio.wait_applied(id, timeout)
    }
}

/// The frame after the last one any layer or track covers, if there is anything.
fn program_end(layers: &[Layer], tracks: &[TrackSource], rate: Rate) -> Option<i64> {
    let video = layers.iter().filter(|l| !l.pieces.is_empty()).map(|l| l.end());
    let audio = tracks.iter().filter(|t| !t.pieces.is_empty()).map(|t| rate.time_to_frame(Time::from_samples(t.end() - 1)) + 1);
    video.chain(audio).max()
}

/// Every clip the layers use, once each.
fn distinct_clips(layers: &[Layer]) -> Vec<Arc<cache::clip::Clip>> {
    let mut out: Vec<Arc<cache::clip::Clip>> = Vec::new();
    for p in layers.iter().flat_map(|l| &l.pieces) {
        if !out.iter().any(|c| c.id == p.clip.id) {
            out.push(p.clip.clone());
        }
    }
    out
}

/// Frames decoded before a reversal starts, and the longest it waits for them.
const REVERSE_LEAD: i64 = 1;
const REVERSE_WAIT_MAX: Duration = Duration::from_millis(200);

fn next_shuttle(motion: Motion, forward: bool) -> i32 {
    if let Motion::Playing { num, den: 1 } = motion
        && (num > 0) == forward
        && let Some(i) = SHUTTLE_SPEEDS.iter().position(|&s| s == num.abs())
    {
        return SHUTTLE_SPEEDS[(i + 1).min(SHUTTLE_SPEEDS.len() - 1)];
    }
    SHUTTLE_SPEEDS[0]
}

impl Drop for Transport {
    fn drop(&mut self) {
        self.stop.store(true, Ordering::Relaxed);
        if let Some(h) = self.pacer.take() {
            let _ = h.join();
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn jkl_steps_through_speeds_and_flips_direction() {
        let mut m = Motion::Paused;
        let mut seen = Vec::new();
        for _ in 0..5 {
            let s = next_shuttle(m, true);
            seen.push(s);
            m = Motion::Playing { num: s, den: 1 };
        }
        assert_eq!(seen, [1, 2, 4, 8, 8]);
        assert_eq!(next_shuttle(Motion::Playing { num: 8, den: 1 }, false), 1);
        assert_eq!(next_shuttle(Motion::Playing { num: -2, den: 1 }, false), 4);
        assert_eq!(next_shuttle(Motion::Playing { num: 1, den: 2 }, true), 1);
    }
}
