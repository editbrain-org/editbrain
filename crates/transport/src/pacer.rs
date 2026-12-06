//! The video pacer: at every display refresh, decide which frame each layer should be
//! showing for the timeline sample the audio clock says is leaving the DAC, and keep
//! the decode pool fed with the frames the next refreshes will need.
//!
//! Video never keeps time of its own. Each tick reads the clock, so nothing can
//! accumulate: if a frame is late the picture goes stale for that tick and the next
//! tick starts again from the clock.

use std::collections::VecDeque;
use std::sync::atomic::{AtomicBool, AtomicI64, AtomicU64, Ordering};
use std::sync::mpsc::Sender;
use std::sync::{Arc, Mutex, RwLock};
use std::time::{Duration, Instant};

use audio::clock::{Clock, Segment};
use cache::clip::{Clip, ClipId, Want};
use cache::frames::Frame;
use cache::pool::DecodePool;
use media::blend::{Look, Ramp};
use media::time::{Rate, SAMPLE_RATE, Time};

/// While playing, how many of the next frames (the due one first) are urgent if no
/// worker has started them yet.
const PLAY_URGENT: usize = 2;

/// A range of a clip placed on the timeline.
#[derive(Clone)]
pub struct Piece {
    /// Timeline frame of the piece's first frame.
    pub at: i64,
    pub len: i64,
    pub clip: Arc<Clip>,
    /// Clip frame shown at `at`.
    pub source_in: i64,
    /// For a clip of another rate than the timeline's, which plays at its own speed:
    /// its frames are chosen by time instead of one a timeline frame.
    pub timed: Option<Timed>,
    /// Its part in a transition at one of its ends, if it has one.
    pub ramp: Option<Ramp>,
    /// Its item's settings at a timeline frame, from its keyframes; None: it has none,
    /// and its layer's own settings hold throughout.
    pub keyed: Option<KeyedAt>,
}

/// An item's keyframed settings at timeline frame n (playback works them out).
pub type KeyedAt = Arc<dyn Fn(i64) -> media::blend::Keyed + Send + Sync>;

/// Times in flicks: the clip's at the piece's first frame, a timeline frame, a clip frame;
/// and the item's speed (docs/speed-spec.md), clip time for each timeline flick as a
/// fraction `rate.0 / rate.1` (1/1 plays at its own speed, -1/1 backwards, 0/1 holds
/// the first frame).
#[derive(Clone, Debug)]
pub struct Timed {
    pub start: i64,
    pub frame: i64,
    pub clip_frame: i64,
    pub rate: (i64, i64),
    /// A variable speed (docs/speed-spec.md, step 6) in place of `rate`.
    pub ramp: Option<Arc<dyn ClipTime>>,
}

/// A variable speed's clip time: how far into the clip `t` timeline flicks take a piece
/// that starts at clip time `from` (playback makes one from an item's speed keyframes).
pub trait ClipTime: Send + Sync + std::fmt::Debug {
    fn offset(&self, from: i64, t: i64) -> i64;
    /// Tells two apart (renders' names).
    fn id(&self) -> u64;
}

impl PartialEq for Timed {
    fn eq(&self, o: &Timed) -> bool {
        (self.start, self.frame, self.clip_frame, self.rate) == (o.start, o.frame, o.clip_frame, o.rate)
            && self.ramp.as_ref().map(|r| r.id()) == o.ramp.as_ref().map(|r| r.id())
    }
}

impl Eq for Timed {}

impl Timed {
    /// Clip time `t` timeline flicks into the piece, on the floor of the exact fraction
    /// (a ramp's: of its curve, from where the piece starts in the clip).
    pub fn offset(&self, t: i64) -> i64 {
        match &self.ramp {
            Some(r) => r.offset(self.start, t),
            None => (t as i128 * self.rate.0 as i128).div_euclid(self.rate.1.max(1) as i128) as i64,
        }
    }
}

impl Piece {
    /// The same clip frames on the same timeline frames, starting `d` frames later
    /// (earlier if negative): into its handle, or trimmed.
    pub fn starting_later(&self, d: i64) -> Piece {
        let mut p = self.clone();
        p.at += d;
        p.len -= d;
        match &mut p.timed {
            None => p.source_in += d,
            Some(t) => {
                let by = t.offset(d * t.frame);
                t.start += by;
            }
        }
        p
    }

    /// The clip frame at timeline frame `n` (which may be outside the piece); a still's
    /// is always its one frame.
    pub fn clip_frame(&self, n: i64) -> i64 {
        if self.clip.is_still() {
            return 0;
        }
        match &self.timed {
            None => self.source_in + n - self.at,
            Some(t) => (t.start + t.offset((n - self.at) * t.frame)).div_euclid(t.clip_frame),
        }
    }
}

/// One picture layer: pieces in time order that never overlap. Gaps show nothing.
#[derive(Clone, Default)]
pub struct Layer {
    pub pieces: Vec<Piece>,
}

impl Layer {
    /// A whole clip with its first frame at timeline frame `at`.
    pub fn clip(clip: Arc<Clip>, at: i64) -> Layer {
        let len = clip.frames();
        Layer { pieces: vec![Piece { at, len, clip, source_in: 0, timed: None, ramp: None, keyed: None }] }
    }

    /// The clip and clip frame showing at timeline frame `n`, if any: the proxy of the
    /// piece's clip that `want` chooses where it has the frame, else the clip itself.
    /// Frames the clip does not have (a piece running past its end) show nothing.
    pub fn frame_at(&self, n: i64, want: Want) -> Option<(Arc<Clip>, i64)> {
        let i = self.pieces.partition_point(|p| p.at <= n).checked_sub(1)?;
        let p = &self.pieces[i];
        let c = p.clip_frame(n);
        (n < p.at + p.len && c >= 0 && c < p.clip.frames()).then_some(())?;
        Some((p.clip.pick(c, want)?, c))
    }

    /// The clip (an original, never a proxy) and clip frame of the piece at `n`.
    pub fn piece_at(&self, n: i64) -> Option<(Arc<Clip>, i64)> {
        let i = self.pieces.partition_point(|p| p.at <= n).checked_sub(1)?;
        let p = &self.pieces[i];
        let c = p.clip_frame(n);
        (n < p.at + p.len && c >= 0 && c < p.clip.frames()).then(|| (p.clip.clone(), c))
    }

    /// How the layer is drawn at timeline frame `n`: as it is, unless in a transition,
    /// with its piece's keyframed settings there if it has keyframes.
    pub fn look_at(&self, n: i64) -> Look {
        let Some(i) = self.pieces.partition_point(|p| p.at <= n).checked_sub(1) else { return Look::default() };
        let p = &self.pieces[i];
        if n >= p.at + p.len {
            return Look::default();
        }
        let mut look = p.ramp.map(|r| r.look_at(n)).unwrap_or_default();
        look.keyed = p.keyed.as_ref().map(|f| f(n));
        look
    }

    /// The frame after the last piece.
    pub fn end(&self) -> i64 {
        self.pieces.last().map(|p| p.at + p.len).unwrap_or(0)
    }
}

/// The layers being played, swapped whole when the timeline changes; `generation`
/// counts the swaps, so a picture made from older layers is never kept as current.
#[derive(Clone, Default)]
pub struct Program {
    pub layers: Arc<Vec<Layer>>,
    pub generation: u64,
}

pub type SharedProgram = Arc<Mutex<Program>>;

/// Each layer's size on screen in pixels, by layer index, set by whoever shows the
/// picture; it decides which proxy is enough.
pub type Screen = Arc<RwLock<Vec<(u32, u32)>>>;

/// What playback is doing, for work that should keep out of its way (making proxies).
#[derive(Default)]
pub struct Watch {
    /// The picture is moving (playing or shuttling), not parked or scrubbing.
    pub moving: AtomicBool,
    /// Each layer's original clip and clip frame at the playhead.
    pub at: Mutex<Vec<(Arc<Clip>, i64)>>,
}

/// What layer `i` wants of its frames: its size on screen.
pub fn want(screen: &[(u32, u32)], i: usize) -> Want {
    Want { size: screen.get(i).copied().unwrap_or((0, 0)), parked: None, fast: false }
}

/// The least time ahead prefetched while playing, whatever the refresh rate.
const AHEAD_SECS: f64 = 0.5;

#[derive(Clone, Copy, Debug)]
pub struct PacerConfig {
    /// Display refresh rate the pacer ticks at. M5 replaces the timer with the real vsync.
    pub display_hz: f64,
    /// Samples between the DAC and the pixels: positive if the display lags the speakers.
    pub display_latency: i64,
    /// How many refreshes ahead to prefetch while playing.
    pub ahead_ticks: u32,
    /// Frames to keep decoded on either side of the playhead while paused.
    pub around_frames: i64,
    /// How long a tick may wait for a frame that is not decoded yet, as a fraction of
    /// the refresh period. A seek usually lands within one refresh this way.
    pub wait_fraction: f64,
    /// After a seek or speed change, how long the picture may take to land on the
    /// new segment before late refreshes count against playback. One 23.976 frame.
    pub settle_ms: u64,
}

impl Default for PacerConfig {
    fn default() -> Self {
        PacerConfig { display_hz: 60.0, display_latency: 0, ahead_ticks: 30, around_frames: 4, wait_fraction: 0.6, settle_ms: 42 }
    }
}

/// What is on screen: one decoded frame per layer, or none where the layer has no clip.
#[derive(Clone, Default)]
pub struct Picture {
    pub tick: u64,
    /// The program generation the picture was made from.
    pub generation: u64,
    /// Timeline frame the picture shows.
    pub frame: i64,
    pub layers: Vec<Option<Arc<Frame>>>,
    /// How each layer is drawn (in a transition: blended, faded, wiped).
    pub looks: Vec<Look>,
    /// Held at the start or end of the timeline, because playback or a seek ran into it.
    pub limit: Limit,
}

/// A bound of the timeline the playhead was stopped at.
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub enum Limit {
    #[default]
    None,
    Start,
    End,
}

/// The segment that runs into a bound, and which: set by the transport, shown by the
/// pacer once that segment is holding.
pub type Bound = Arc<Mutex<Option<(u64, Limit)>>>;

/// One refresh's decision, for tests and logs.
#[derive(Clone, Copy, Debug)]
pub struct Present {
    pub tick: u64,
    pub at: Instant,
    pub segment: u64,
    pub num: i32,
    pub den: u32,
    /// Timeline sample the tick was paced to.
    pub position: i64,
    /// Timeline frame due at that sample.
    pub due: i64,
    /// Frames between pictures: 1 up to normal speed, N at N times speed (fast shuttle
    /// shows every Nth frame, so decode load stays at the 1x rate).
    pub stride: i64,
    /// Timeline frame actually on screen after the tick.
    pub shown: i64,
    /// A layer's frame was not decoded in time, so the picture was left as it was.
    pub late: bool,
    /// The tick was late but within the settle budget after a segment change: a seek
    /// still landing, not playback falling behind.
    pub settling: bool,
}

#[derive(Default)]
pub struct PacerStats {
    pub ticks: AtomicU64,
    /// Ticks where a due frame was not ready in time.
    pub late_ticks: AtomicU64,
    /// Ticks that ended with a frame other than the due one on screen.
    pub stale_ticks: AtomicU64,
    /// Largest |shown - due| in frames.
    pub max_drift: AtomicI64,
    pub max_tick_us: AtomicU64,
    /// Ticks the timer loop started more than a period late.
    pub timer_slips: AtomicU64,
    /// Segment changes seen at the DAC (seeks, speed changes, pauses).
    pub settles: AtomicU64,
    /// Longest time from a segment change to the picture landing on it.
    pub max_settle_us: AtomicU64,
    /// Late ticks spent inside the settle budget.
    pub settle_late_ticks: AtomicU64,
    /// Longest time from a segment change to the first refresh with every due frame
    /// ready, however long that took (`max_settle_us` only counts landings in budget).
    pub max_land_us: AtomicU64,
    /// Longest hold before a reversal started, waiting for its first frames.
    pub max_reverse_wait_us: AtomicU64,
}

#[derive(Clone, Copy, Debug, Default)]
pub struct PacerSnapshot {
    pub ticks: u64,
    pub late_ticks: u64,
    pub stale_ticks: u64,
    pub max_drift: i64,
    pub max_tick_us: u64,
    pub timer_slips: u64,
    pub settles: u64,
    pub max_settle_us: u64,
    pub settle_late_ticks: u64,
    pub max_land_us: u64,
    pub max_reverse_wait_us: u64,
}

impl PacerStats {
    /// Zero every counter and maximum.
    pub fn reset(&self) {
        for a in [&self.ticks, &self.late_ticks, &self.stale_ticks, &self.max_tick_us, &self.timer_slips, &self.settles, &self.max_settle_us, &self.settle_late_ticks, &self.max_land_us, &self.max_reverse_wait_us] {
            a.store(0, Ordering::Relaxed);
        }
        self.max_drift.store(0, Ordering::Relaxed);
    }

    pub fn note_reverse_wait(&self, d: std::time::Duration) {
        self.max_reverse_wait_us.fetch_max(d.as_micros() as u64, Ordering::Relaxed);
    }

    pub fn snapshot(&self) -> PacerSnapshot {
        PacerSnapshot {
            ticks: self.ticks.load(Ordering::Relaxed),
            late_ticks: self.late_ticks.load(Ordering::Relaxed),
            stale_ticks: self.stale_ticks.load(Ordering::Relaxed),
            max_drift: self.max_drift.load(Ordering::Relaxed),
            max_tick_us: self.max_tick_us.load(Ordering::Relaxed),
            timer_slips: self.timer_slips.load(Ordering::Relaxed),
            settles: self.settles.load(Ordering::Relaxed),
            max_settle_us: self.max_settle_us.load(Ordering::Relaxed),
            settle_late_ticks: self.settle_late_ticks.load(Ordering::Relaxed),
            max_land_us: self.max_land_us.load(Ordering::Relaxed),
            max_reverse_wait_us: self.max_reverse_wait_us.load(Ordering::Relaxed),
        }
    }
}

/// Where the pacer publishes: the picture on screen, counters, and an optional tick log.
pub struct PacerOutputs {
    pub picture: Arc<Mutex<Picture>>,
    pub stats: Arc<PacerStats>,
    pub log: Option<Sender<Present>>,
}

pub struct Pacer {
    clock: Arc<Clock>,
    pool: Arc<DecodePool>,
    program: SharedProgram,
    rate: Rate,
    cfg: PacerConfig,
    picture: Arc<Mutex<Picture>>,
    stats: Arc<PacerStats>,
    log: Option<Sender<Present>>,
    tick: u64,
    last_segment: Option<u64>,
    /// For the late-tick report: when the segment last changed, and each layer's clip
    /// last tick.
    segment_since: Instant,
    last_clips: Vec<Option<ClipId>>,
    /// The tick before: when, its due frame, segment, the newest segment, and what it
    /// asked for ahead.
    last_plan: Option<(Instant, i64, u64, u64, Vec<i64>)>,
    /// Samples between the DAC and the pixels, adjustable while running.
    display_latency: Arc<AtomicI64>,
    /// When the segment at the DAC last changed, while the picture has yet to land on it.
    settling_since: Option<Instant>,
    landing_since: Option<Instant>,
    wanted: Vec<i64>,
    /// While scrubbing: the last held frame and which way the scrub is moving.
    last_hold: Option<i64>,
    scrub_dir: i64,
    upcoming: Arc<Mutex<Vec<Vec<(ClipId, i64)>>>>,
    intent: Intent,
    bound: Bound,
    /// Samples the picture is held back for gear downstream that delays the sound.
    video_delay: Arc<AtomicI64>,
    /// Recent segments in order, so a picture held back follows every command made
    /// since: the clock itself only keeps the current one and the one before.
    history: VecDeque<Segment>,
    screen: Screen,
    /// Fast shuttle shows every (N x this)th frame at Nx.
    shuttle_cap: Arc<AtomicI64>,
    watch: Arc<Watch>,
    watched: Option<(i64, u64)>,
    /// The frame the playhead is parked on and since when.
    parked: Option<(i64, Instant)>,
    staged: Staged,
}

/// Whether layer i's (clip, clip frame) is staged for the GPU, so showing it now costs
/// the render thread no copy; set by the render thread. Until set, every frame is.
pub type Staged = Arc<RwLock<Option<Arc<dyn Fn(usize, (ClipId, i64)) -> bool + Send + Sync>>>>;

/// Where the transport has just been told to go, before the audio callback has made it
/// a segment: (command id, timeline frame, direction of play or 0 when holding, stride:
/// the frame step shown at that speed).
/// Segments kept for a picture held back: ten seconds of commands at one per audio block.
const HISTORY: usize = 1024;

pub type Intent = Arc<Mutex<Option<(u64, i64, i64, i64)>>>;

/// What an upload thread needs to stage frames ahead of the pacer: the decode pool,
/// and per layer the (clip, clip frame) wanted next, soonest first.
#[derive(Clone)]
pub struct StageFeed {
    pub pool: Arc<DecodePool>,
    pub upcoming: Arc<Mutex<Vec<Vec<(ClipId, i64)>>>>,
}

/// The frames for the upload threads to stage, soonest first (the first STAGE_SLOTS or
/// so are staged): the picture just chosen (an older frame when decoding is behind),
/// the due frame, and playing, the next one on the current path, which with a speed
/// change or jump still inside the audio latency comes before where that lands (`early`):
/// otherwise the landing frame and its path fill the slots and the frame shown next is
/// not staged. Then, playing, the three behind the picture, so a reversal finds them
/// staged (a UHD staging copy can take most of a frame interval under load); then the
/// rest of `early` and `wanted`. `step` is the stride with the direction's sign.
fn stage_order(shown: i64, due: i64, step: i64, holding: bool, early: &[i64], wanted: &[i64]) -> Vec<i64> {
    let next = (!holding).then_some(due + step);
    let all: Vec<i64> = [shown, due].into_iter().chain(next).chain(early.iter().copied()).chain(wanted.iter().copied()).collect();
    let head = if next.is_some() && !early.is_empty() { 4 } else { 3 };
    let behind: Vec<i64> = if holding { Vec::new() } else { vec![shown - step, shown - 2 * step, shown - 3 * step] };
    all.iter().take(head).copied().chain(behind).chain(all.iter().skip(head).copied()).collect()
}

impl Pacer {
    pub fn new(clock: Arc<Clock>, pool: Arc<DecodePool>, program: SharedProgram, rate: Rate, cfg: PacerConfig, out: PacerOutputs) -> Pacer {
        Pacer {
            clock,
            pool,
            program,
            rate,
            cfg,
            picture: out.picture,
            stats: out.stats,
            log: out.log,
            tick: 0,
            last_segment: None,
            segment_since: Instant::now(),
            last_clips: Vec::new(),
            last_plan: None,
            display_latency: Arc::new(AtomicI64::new(cfg.display_latency)),
            settling_since: None,
            landing_since: None,
            wanted: Vec::new(),
            last_hold: None,
            scrub_dir: 0,
            upcoming: Arc::new(Mutex::new(Vec::new())),
            intent: Arc::new(Mutex::new(None)),
            bound: Arc::new(Mutex::new(None)),
            video_delay: Arc::new(AtomicI64::new(0)),
            history: VecDeque::new(),
            screen: Arc::new(RwLock::new(Vec::new())),
            staged: Arc::new(RwLock::new(None)),
            watch: Arc::new(Watch::default()),
            shuttle_cap: Arc::new(AtomicI64::new(1)),
            watched: None,
            parked: None,
        }
    }

    /// Shared handle for the shuttle cap's multiplier.
    pub fn shuttle_cap(&self) -> Arc<AtomicI64> {
        self.shuttle_cap.clone()
    }

    /// What playback is doing, for background work.
    pub fn watch(&self) -> Arc<Watch> {
        self.watch.clone()
    }

    /// Shared handle for each layer's size on screen.
    pub fn screen(&self) -> Screen {
        self.screen.clone()
    }

    /// Shared handle for holding the picture back while the pacer runs.
    pub fn video_delay(&self) -> Arc<AtomicI64> {
        self.video_delay.clone()
    }

    /// Note the clock's current and previous segments in the history.
    fn remember(&mut self) {
        let cur = self.clock.segment();
        let prev = self.clock.segment_at(cur.start_out.saturating_sub(1));
        for seg in [prev, cur] {
            match self.history.iter().rposition(|h| h.id <= seg.id) {
                // The same segment re-based after the reader fell behind: keep the newest.
                Some(i) if self.history[i].id == seg.id => self.history[i] = seg,
                Some(i) => self.history.insert(i + 1, seg),
                None => self.history.push_front(seg),
            }
        }
        while self.history.len() > HISTORY {
            self.history.pop_front();
        }
    }

    /// The segment output sample `out` was rendered under, from the history.
    fn segment_at(&self, out: u64) -> Segment {
        self.history.iter().rev().find(|h| h.start_out <= out).or(self.history.front()).copied().unwrap_or_else(|| self.clock.segment_at(out))
    }

    /// Shared handle the transport writes the segment that stops at a bound into.
    pub fn bound(&self) -> Bound {
        self.bound.clone()
    }

    /// Shared handle the transport writes each command's destination into.
    pub fn intent(&self) -> Intent {
        self.intent.clone()
    }

    /// Shared handle the render thread sets to say which frames are staged.
    pub fn staged(&self) -> Staged {
        self.staged.clone()
    }

    pub fn stage_feed(&self) -> StageFeed {
        StageFeed { pool: self.pool.clone(), upcoming: self.upcoming.clone() }
    }

    /// Shared handle for changing the display latency while the pacer runs.
    pub fn display_latency(&self) -> Arc<AtomicI64> {
        self.display_latency.clone()
    }

    pub fn picture(&self) -> Arc<Mutex<Picture>> {
        self.picture.clone()
    }

    /// The picture is moving (playing or shuttling), not parked or scrubbing.
    pub fn moving(&self) -> bool {
        self.watch.moving.load(Ordering::Relaxed)
    }

    pub fn display_hz(&self) -> f64 {
        self.cfg.display_hz
    }

    /// Change the refresh rate the pacer plans for (the window's, once it has one).
    pub fn set_display_hz(&mut self, hz: f64) {
        if hz > 1.0 {
            self.cfg.display_hz = hz;
        }
    }

    fn samples_per_tick(&self) -> u64 {
        (SAMPLE_RATE as f64 / self.cfg.display_hz).round() as u64
    }

    fn frame_at(&self, sample: i64) -> i64 {
        self.rate.time_to_frame(Time::from_samples(sample))
    }

    /// Decide the picture for one refresh. Call once per vsync, or let `run` tick a timer.
    pub fn tick(&mut self) -> Present {
        let t0 = Instant::now();
        // Waits for decoded frames, and for the pool to be asked at all, end here.
        let budget = Duration::from_secs_f64(self.cfg.wait_fraction / self.cfg.display_hz);
        let deadline = t0 + budget;
        // Where the time went, said when a tick runs over a refresh.
        let mut marks: Vec<(&str, Instant)> = Vec::new();
        self.tick += 1;
        self.remember();
        marks.push(("remember", Instant::now()));
        let guard = self.program.lock().unwrap();
        marks.push(("program lock", Instant::now()));
        let Program { layers, generation } = guard.clone();
        drop(guard);
        marks.push(("program", Instant::now()));
        let shift = self.display_latency.load(Ordering::Relaxed) - self.video_delay.load(Ordering::Relaxed);
        let out = (self.clock.now_out() as i64 + shift).max(0) as u64;
        let seg = self.segment_at(out);
        // The clock's "now" is an estimate (what was rendered, the time since, less the
        // device's latency as last measured) and can step back a little: at the start of
        // a segment that would show the one before it again, a seek's picture then the
        // frame it left then the seek's once more. A segment once followed is not left
        // for an earlier one.
        let seg = match self.last_segment {
            Some(last) if seg.id < last => self.history.iter().rev().find(|h| h.id == last).copied().unwrap_or(seg),
            _ => seg,
        };
        let position = seg.position_at(out);
        let cap = self.shuttle_cap.load(Ordering::Relaxed);
        let stride = stride(&seg, cap);
        let due = self.frame_at(position).div_euclid(stride) * stride;
        marks.push(("clock", Instant::now()));

        if self.last_segment != Some(seg.id) {
            // The playhead jumped or changed speed: queued prefetch is for the old path.
            self.pool.cancel_ahead();
            marks.push(("cancel", Instant::now()));
            self.last_segment = Some(seg.id);
            self.segment_since = t0;
            self.settling_since = Some(t0);
            self.landing_since = Some(t0);
            self.stats.settles.fetch_add(1, Ordering::Relaxed);
        }

        // Say exactly what is wanted: the frames due now, then the ones the next
        // refreshes will ask for, in playback order. Anything else queued is dropped.
        self.wanted.clear();
        let holding = is_holding(&seg, out);
        // A segment commanded but not yet at the DAC (a seek, a scrub step, a speed
        // change still inside the audio latency): start decoding where it lands now,
        // so the picture is ready when the sound gets there.
        let newest = self.clock.segment();
        let mut early = Vec::new();
        {
            let mut intent = self.intent.lock().unwrap();
            match *intent {
                Some((id, _, _, _)) if id <= newest.id => *intent = None,
                Some((_, f, dir, st)) => {
                    // Not even in the audio callback yet: decode its destination now, and
                    // the path it will take at its speed.
                    let f = f.div_euclid(st) * st;
                    early.push(f);
                    for d in 1..=4 {
                        if dir != 0 {
                            self.wanted.push(f + dir * d * st);
                        }
                    }
                }
                None => {}
            }
        }
        if newest.id != seg.id {
            let st = self::stride(&newest, cap);
            let f = self.frame_at(newest.position_at(newest.start_out)).div_euclid(st) * st;
            early.push(f);
            if !newest.is_paused() {
                let dir = if newest.num < 0 { -1 } else { 1 };
                for d in 1..=2 {
                    self.wanted.push(f + dir * d * st);
                }
            }
        }
        if holding {
            if self.last_hold != Some(due) {
                if let Some(prev) = self.last_hold {
                    // A step of a few frames continues a scrub; anything bigger is a
                    // jump, with no direction to lean prefetch toward.
                    let step = due - prev;
                    self.scrub_dir = if step.abs() <= 2 * self.cfg.around_frames * stride { step.signum() } else { 0 };
                }
                self.last_hold = Some(due);
            }
            if self.scrub_dir != 0 {
                // Dragging: most of the prefetch goes the way the scrub is moving.
                for d in 1..=2 * self.cfg.around_frames {
                    self.wanted.push(due + self.scrub_dir * d * stride);
                }
                self.wanted.push(due - self.scrub_dir * stride);
            } else {
                // Parked: nearest first, both ways, so L and J both start with frames in
                // hand (forward first at each distance).
                for d in 1..=2 * self.cfg.around_frames {
                    self.wanted.push(due + d * stride);
                    self.wanted.push(due - d * stride);
                }
            }
        } else {
            self.last_hold = None;
            self.scrub_dir = 0;
            let step = self.samples_per_tick();
            let mut last = due;
            // At least AHEAD_SECS, whatever the refresh: a stall of the render thread (a
            // new window's surface, 15 to 280 ms) must not outrun what was asked for.
            let ticks = (self.cfg.ahead_ticks as u64).max((AHEAD_SECS * SAMPLE_RATE as f64 / step.max(1) as f64).ceil() as u64);
            for k in 1..=ticks {
                let n = self.frame_at(self.segment_at(out + k * step).position_at(out + k * step)).div_euclid(stride) * stride;
                if n != last {
                    self.wanted.push(n);
                    last = n;
                }
            }
        }
        self.watch.moving.store(!holding, Ordering::Relaxed);
        if self.watched != Some((due, generation)) {
            self.watched = Some((due, generation));
            *self.watch.at.lock().unwrap() = layers.iter().filter_map(|l| l.piece_at(due)).collect();
        }
        // Parked: how long on this frame, so a layer can go from proxy to original.
        if !holding {
            self.parked = None;
        } else if self.parked.is_none_or(|(f, _)| f != due) {
            self.parked = Some((due, t0));
        }
        let parked = self.parked.map(|(_, since)| t0.duration_since(since));
        marks.push(("intent", Instant::now()));
        let screen = self.screen.read().unwrap().clone();
        marks.push(("screen", Instant::now()));
        let fast = stride > 1;
        let want = |i: usize, n: i64| Want { parked: if n == due { parked } else { None }, fast, ..want(&screen, i) };
        // Parked on an original, the due frame's proxy is what playing starts with: keep
        // it decoded and staged too.
        let sizes = &screen;
        let moving = |n: i64| layers.iter().enumerate().filter_map(move |(i, l)| l.frame_at(n, self::want(sizes, i)));
        // Already showing the due frame (paused, or a frame lasting several refreshes):
        // keep it, even if the decode cache has since let it go.
        let held = {
            let p = self.picture.lock().unwrap();
            (p.frame == due
                && p.generation == generation
                && p.layers.len() == layers.len()
                // The same clips too: a change of proxy shows at once, even paused.
                && p.layers.iter().zip(layers.iter()).enumerate().all(|(i, (f, l))| f.as_ref().map(|f| f.clip) == l.frame_at(due, want(i, due)).map(|(c, _)| c.id)))
            .then(|| p.layers.clone())
        };
        {
            let at = |n: i64| layers.iter().enumerate().filter_map(move |(i, l)| l.frame_at(n, want(i, n)));
            // Playing: frames are decoded for throughput (one thread per frame, in order).
            // Only the next PLAY_URGENT frames are urgent, and of those only ones no worker
            // has started (cached and in-flight frames are skipped): normally none, but
            // after a reversal or when prefetch fell behind, they get the whole CPU.
            // Parked, scrubbing or jumping: the due frame is urgent.
            let (now, ahead): (Vec<(Arc<Clip>, i64)>, Vec<(Arc<Clip>, i64)>) = if !holding {
                let order = || std::iter::once(due).chain(self.wanted.iter().copied());
                (
                    early.iter().copied().chain(order().take(PLAY_URGENT)).flat_map(at).collect(),
                    order().skip(PLAY_URGENT).flat_map(at).collect(),
                )
            } else if held.is_some() {
                // Parked on the picture showing: nothing waits on its frames, so if the
                // cache has let them go they come back as prefetch. Urgent, each would take
                // every core from the next jump's frames (the decodes already started
                // carry on).
                (
                    early.iter().copied().flat_map(at).collect(),
                    at(due).chain(moving(due)).chain(self.wanted.iter().copied().flat_map(at)).collect(),
                )
            } else {
                (
                    std::iter::once(due).chain(early.iter().copied()).flat_map(at).collect(),
                    moving(due).chain(self.wanted.iter().copied().flat_map(at)).collect(),
                )
            };
            let now: Vec<(&Arc<Clip>, i64)> = now.iter().map(|(c, n)| (c, *n)).collect();
            let ahead: Vec<(&Arc<Clip>, i64)> = ahead.iter().map(|(c, n)| (c, *n)).collect();
            marks.push(("plan", Instant::now()));
            self.pool.want(&now, &ahead, !holding, deadline);
            marks.push(("want", Instant::now()));
        }

        // The frames due now, waiting briefly for any not decoded yet.
        let mut frames = Vec::with_capacity(layers.len());
        let mut late = false;
        let mut missing = Vec::new();
        let reuse = held.is_some();
        // Held with some layer's clip changed (fast shuttle stopping back onto originals):
        // the due frame from the clip the picture shows, if decoded. A proxy numbers its
        // frames as its parent does.
        let holds: Vec<Option<Arc<Frame>>> = if reuse || !holding {
            Vec::new()
        } else {
            let p = self.picture.lock().unwrap();
            if p.generation != generation {
                Vec::new()
            } else {
                let at = |i: usize, f: &Arc<Frame>| layers[i].frame_at(due, want(i, due)).filter(|(c, _)| c.id != f.clip).and_then(|(_, n)| if p.frame == due { Some(f.clone()) } else { self.pool.poll_by(f.clip, n, deadline) });
                p.layers.iter().enumerate().map(|(i, f)| f.as_ref().and_then(|f| at(i, f))).collect()
            }
        };
        if let Some(h) = held {
            frames = h;
        }
        let staged = self.staged.read().unwrap().clone();
        marks.push(("staged", Instant::now()));
        let staged = |i: usize, f: &Arc<Frame>| staged.as_ref().is_none_or(|s| s(i, (f.clip, f.n)));
        for (i, layer) in layers.iter().enumerate().filter(|_| !reuse) {
            let f = match layer.frame_at(due, want(i, due)) {
                Some((clip, n)) => {
                    let left = deadline.saturating_duration_since(Instant::now());
                    // Parked long enough for the original: it replaces the proxy once
                    // decoded, and till then the proxy of the same frame is on time.
                    let proxy = holding.then(|| layer.frame_at(due, self::want(&screen, i))).flatten().filter(|(p, _)| p.id != clip.id);
                    // Playing, a change of speed changes the clip shown (proxies in fast
                    // shuttle, the original again at 1x), and nothing ahead was decoded from
                    // the new one: till it catches up, the one it replaced shows the frame.
                    // The new clip's frame takes over once staged as well as decoded: a big
                    // frame not staged would hold the whole picture back a refresh.
                    let before = (!holding).then(|| layer.frame_at(due, Want { fast: !fast, ..want(i, due) })).flatten().filter(|(b, _)| b.id != clip.id);
                    let replaced = holds.get(i).cloned().flatten().filter(|h| h.clip != clip.id);
                    let f = match (proxy, before, replaced) {
                        (Some((p, pn)), _, _) => self.pool.poll_by(clip.id, n, deadline).or_else(|| self.pool.wait_for(&p, pn, left)),
                        (None, Some((b, bn)), _) => match self.pool.poll_by(clip.id, n, deadline) {
                            Some(f) if staged(i, &f) => Some(f),
                            new => self.pool.poll_by(b.id, bn, deadline).or(new).or_else(|| self.pool.wait_ready(&clip, n, left)),
                        },
                        (None, None, _) if !holding => self.pool.wait_ready(&clip, n, left),
                        (None, None, Some(h)) => self.pool.poll_by(clip.id, n, deadline).filter(|f| staged(i, f)).or(Some(h)),
                        (None, None, None) => self.pool.wait_for(&clip, n, left),
                    };
                    if f.is_none() {
                        late = true;
                        missing.push((i, clip.id, n));
                    }
                    f
                }
                None => None,
            };
            frames.push(f);
        }

        // Overloaded: rather than freeze on the last complete picture, show the newest
        // frame between it and the due one that every layer has decoded. The tick still
        // counts as late; this only keeps the picture moving while frames are dropped.
        marks.push(("wait", Instant::now()));
        let mut fallback = None;
        if late {
            let last = self.picture.lock().unwrap().frame;
            let dir = if seg.num < 0 { -1 } else { 1 };
            let mut n = due - dir * stride;
            for _ in 0..16 {
                if (n - last) * dir <= 0 {
                    break;
                }
                let set: Option<Vec<Option<Arc<Frame>>>> = layers
                    .iter()
                    .enumerate()
                    .map(|(i, l)| match l.frame_at(n, want(i, n)) {
                        Some((clip, c)) => self.pool.poll_by(clip.id, c, deadline).map(Some),
                        None => Some(None),
                    })
                    .collect();
                if let Some(set) = set {
                    fallback = Some((n, set));
                    break;
                }
                n -= dir * stride;
            }
        }

        marks.push(("fallback", Instant::now()));
        let limit = match *self.bound.lock().unwrap() {
            Some((id, l)) if id == seg.id && holding => l,
            _ => Limit::None,
        };
        let shown = {
            let mut p = self.picture.lock().unwrap();
            p.limit = limit;
            if !late {
                p.tick = self.tick;
                p.generation = generation;
                p.frame = due;
                p.layers = frames;
                p.looks = layers.iter().map(|l| l.look_at(due)).collect();
            } else if let Some((n, set)) = fallback {
                p.tick = self.tick;
                p.generation = generation;
                p.frame = n;
                p.layers = set;
                p.looks = layers.iter().map(|l| l.look_at(n)).collect();
            }
            p.frame
        };

        // For the upload threads, in the order they stage.
        {
            let step = if seg.num < 0 { -stride } else { stride };
            let order = stage_order(shown, due, step, holding, &early, &self.wanted);
            let chosen: Vec<Option<(ClipId, i64)>> = self.picture.lock().unwrap().layers.iter().map(|f| f.as_ref().map(|f| (f.clip, f.n))).collect();
            let mut up = self.upcoming.lock().unwrap();
            up.resize(layers.len(), Vec::new());
            for (i, l) in layers.iter().enumerate() {
                up[i].clear();
                // What the picture holds, which may be another clip's copy of the frame.
                if let Some(Some(k)) = chosen.get(i) {
                    up[i].push(*k);
                }
                // Parked, the due frame's proxy comes after the due frame itself.
                let then = holding.then(|| l.frame_at(due, self::want(&screen, i))).flatten().map(|(c, n)| (c.id, n));
                // Playing, a change of speed that changes the clip shows the one it replaced
                // till the new one's frames are decoded (`before` above): for the frames
                // shown next, that one is staged too, else each would be copied as it came
                // due (eight HD layers, more than a refresh's direct budget).
                let replaced = |n: i64| -> Option<(ClipId, i64)> {
                    let (clip, c) = l.frame_at(n, want(i, n))?;
                    let (b, bn) = l.frame_at(n, Want { fast: !fast, ..want(i, n) })?;
                    (!holding && b.id != clip.id && self.pool.poll_by(clip.id, c, deadline).is_none() && self.pool.poll_by(b.id, bn, deadline).is_some()).then_some((b.id, bn))
                };
                for (k, &n) in order.iter().enumerate() {
                    let new = l.frame_at(n, want(i, n)).map(|(c, f)| (c.id, f));
                    let keys = (k == 2).then_some(then).flatten().into_iter().chain(new).chain(if k < 3 { replaced(n) } else { None });
                    for key in keys {
                        if !up[i].contains(&key) {
                            up[i].push(key);
                        }
                    }
                }
                if order.len() < 3
                    && let Some(key) = then
                    && !up[i].contains(&key)
                {
                    up[i].push(key);
                }
            }
        }

        // A late tick just after a segment change is a seek still landing, up to the
        // settle budget; after that, or in steady state, it is playback falling behind.
        let s = &self.stats;
        if !late && let Some(since) = self.landing_since.take() {
            s.max_land_us.fetch_max(t0.duration_since(since).as_micros() as u64, Ordering::Relaxed);
        }
        let mut settling = false;
        if let Some(since) = self.settling_since {
            let waited = t0.duration_since(since);
            if !late {
                self.settling_since = None;
                s.max_settle_us.fetch_max(waited.as_micros() as u64, Ordering::Relaxed);
            } else if waited <= Duration::from_millis(self.cfg.settle_ms) {
                settling = true;
                s.settle_late_ticks.fetch_add(1, Ordering::Relaxed);
            } else {
                self.settling_since = None;
            }
        }
        s.ticks.fetch_add(1, Ordering::Relaxed);
        if !settling {
            if late {
                s.late_ticks.fetch_add(1, Ordering::Relaxed);
            }
            if shown != due {
                s.stale_ticks.fetch_add(1, Ordering::Relaxed);
                s.max_drift.fetch_max((shown - due).abs(), Ordering::Relaxed);
            }
        }
        s.max_tick_us.fetch_max(t0.elapsed().as_micros() as u64, Ordering::Relaxed);
        marks.push(("decide", Instant::now()));
        // A seek's landing may take a tick; one taking longer is said too, with what it
        // waits on, for a landing that drags is felt as much as a late frame playing.
        let slow_landing = settling && self.settling_since.is_some_and(|since| t0.duration_since(since) > Duration::from_secs_f64(1.0 / self.cfg.display_hz));
        if (late && !settling) || slow_landing {
            let what = if settling { "slow landing" } else { "late tick" };
            for (i, clip, n) in &missing {
                let was = match self.last_clips.get(*i).copied().flatten() {
                    Some(c) if c == *clip => String::new(),
                    Some(c) => format!("; last tick the layer showed clip {c:?}"),
                    None => "; the layer showed nothing last tick".to_string(),
                };
                eprintln!(
                    "{what} {} (+{:.1} ms): frame {due} at {}/{} showing {shown}, layer {i} needs frame {n}: {}; segment {} for {:.1} ms; on screen {:?}{was}",
                    self.tick,
                    self.landing_since.map_or(0.0, |since| t0.duration_since(since).as_secs_f64() * 1e3),
                    seg.num,
                    seg.den,
                    self.pool.describe(*clip, *n),
                    seg.id,
                    t0.duration_since(self.segment_since).as_secs_f64() * 1e3,
                    screen.get(*i),
                );
            }
            if let (true, Some((at, d, sid, nid, w))) = (late && !settling, &self.last_plan) {
                eprintln!(
                    "  the tick before, {:.1} ms earlier: due {d}, segment {sid} (newest {nid}), asked {:?}; this tick: segment {} (newest {}), asked {:?}; paced to {:.2} Hz",
                    t0.duration_since(*at).as_secs_f64() * 1e3,
                    w,
                    seg.id,
                    newest.id,
                    self.wanted,
                    self.cfg.display_hz
                );
            }
        }

        marks.push(("report", Instant::now()));
        if t0.elapsed().as_secs_f64() > 1.0 / self.cfg.display_hz {
            let mut last = t0;
            let parts: Vec<String> = marks.iter().chain([("rest", Instant::now())].iter()).map(|&(n, t)| {
                let d = t.duration_since(last); last = t; format!("{n} {:.1}", d.as_secs_f64() * 1e3)
            }).collect();
            eprintln!("slow tick {}: {} ms", self.tick, parts.join(", "));
        }
        self.last_plan = Some((t0, due, seg.id, newest.id, self.wanted.clone()));
        self.last_clips = layers.iter().enumerate().map(|(i, l)| l.frame_at(due, want(i, due)).map(|(c, _)| c.id)).collect();
        let present = Present {
            tick: self.tick,
            at: t0,
            segment: seg.id,
            num: seg.num,
            den: seg.den,
            position,
            due,
            stride,
            shown,
            late: late && !settling,
            settling,
        };
        if let Some(log) = &self.log {
            let _ = log.send(present);
        }
        present
    }

    /// Tick on a timer at `display_hz` until `stop` is set. Stands in for vsync when
    /// there is no window.
    pub fn run(mut self, stop: Arc<AtomicBool>) {
        let period = Duration::from_secs_f64(1.0 / self.cfg.display_hz);
        let mut next = Instant::now();
        while !stop.load(Ordering::Relaxed) {
            let now = Instant::now();
            if now < next {
                std::thread::sleep(next - now);
            }
            self.tick();
            next += period;
            if Instant::now() > next + period {
                // Fell more than a refresh behind (the machine stalled): resync rather
                // than fire a burst of catch-up ticks.
                self.stats.timer_slips.fetch_add(1, Ordering::Relaxed);
                next = Instant::now();
            }
        }
    }
}

/// Frames between pictures for a segment: N at N times speed or faster, else 1.
/// The frame step shown at a segment's speed: every Nth frame at Nx, times `cap` (the
/// shuttle cap's multiplier, 1 for none) above 1x, so fast shuttle shows at most the
/// frame rate's pictures a second, or fewer when capped.
pub fn stride(seg: &Segment, cap: i64) -> i64 {
    let (n, d) = (seg.num.unsigned_abs() as i64, seg.den as i64);
    if seg.is_paused() || n <= d { 1 } else { n / d * cap.max(1) }
}

/// The segment is holding still: paused, or a scrub window that has run out.
pub fn is_holding(seg: &Segment, out: u64) -> bool {
    seg.is_paused() || out.saturating_sub(seg.start_out) >= seg.stop_after
}

#[cfg(test)]
mod tests {
    use super::stage_order;

    fn dedup(v: Vec<i64>) -> Vec<i64> {
        let mut out = Vec::new();
        for n in v {
            if !out.contains(&n) {
                out.push(n);
            }
        }
        out
    }

    #[test]
    fn playing_the_next_frame_then_the_three_behind() {
        // J 1x at 3876, nothing pending: as before.
        let o = dedup(stage_order(3876, 3876, -1, false, &[], &[3875, 3874, 3873]));
        assert_eq!(o, vec![3876, 3875, 3877, 3878, 3879, 3874, 3873]);
    }

    #[test]
    fn a_pending_speed_change_keeps_the_next_frame_at_this_speed_in_the_slots() {
        // J 1x at 3876 with J 2x commanded, landing at 3874 on its even path: the 1x frame
        // 3875 is shown next and must be among the first 8 (the staging slots).
        let wanted = [3872, 3870, 3868, 3866, 3872, 3870, 3875, 3874, 3873];
        let o = dedup(stage_order(3876, 3876, -1, false, &[3874], &wanted));
        assert_eq!(&o[..6], &[3876, 3875, 3874, 3877, 3878, 3879]);
        assert!(o.iter().take(8).any(|&n| n == 3874), "and where it lands too");
    }

    #[test]
    fn parked_as_before() {
        let o = dedup(stage_order(100, 100, 1, true, &[], &[101, 99, 102, 98]));
        assert_eq!(o, vec![100, 101, 99, 102, 98]);
    }
}
