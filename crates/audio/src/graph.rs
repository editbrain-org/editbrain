//! Audio inserts (docs/compositing-audio-spec.md, the audio effects architecture): chains
//! of effects (audio-dsp's registry) on a clip's sound, in its source time, and on a
//! track's mix, after its items are joined; the channel layouts a signal is carried in.
//!
//! A chain is read as the track sources are, a stretch of timeline samples at a time, so
//! it runs where they are read: ahead of the audio callback in the engine's reader, and in
//! a render the same way, so a render is what playback plays. An effect's state carries
//! from one read to the next while they follow on; a read that jumps (a seek, a scrub, a
//! loop's start) starts the chain again with a quarter second of the sound before it fed
//! through first, so it is already settled. Its latency costs nothing: the chain is fed
//! that many samples ahead of what it gives back, so its output lines up with the
//! timeline to the sample.
//!
//! Every signal has a layout (mono, stereo, 5.1, 7.1). A track's mix is stereo for now,
//! the output too; the rest of the graph takes any of them, so surround is a layout to
//! add, not a rebuild.

use text::tx;
use std::sync::{Arc, Mutex};

use anyhow::{Result, bail};
use audio_dsp::AudioEffect;

use crate::source::{GainAt, TrackSource};

/// The most inserts on one chain.
pub const MAX_INSERTS: usize = 8;
/// The most channels a layout has (7.1).
pub const MAX_CHANNELS: usize = 8;
/// Sound fed through a chain before a read that jumps, so its first samples are settled.
pub const PRE_ROLL: i64 = 12_000;
/// Samples a chain's keyframed settings hold still for: they are read at the start of
/// each such stretch.
const STEP: usize = 64;

/// How a signal's channels are laid out.
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub enum Layout {
    Mono,
    #[default]
    Stereo,
    Surround51,
    Surround71,
}

impl Layout {
    pub const ALL: [Layout; 4] = [Layout::Mono, Layout::Stereo, Layout::Surround51, Layout::Surround71];

    pub fn channels(self) -> usize {
        self.roles().len()
    }

    /// Its channels' roles, in order (FFmpeg's names, as clips' channel roles are).
    pub fn roles(self) -> &'static [&'static str] {
        match self {
            Layout::Mono => &["FC"],
            Layout::Stereo => &["FL", "FR"],
            Layout::Surround51 => &["FL", "FR", "FC", "LFE", "BL", "BR"],
            Layout::Surround71 => &["FL", "FR", "FC", "LFE", "BL", "BR", "SL", "SR"],
        }
    }

    pub fn name(self) -> &'static str {
        match self {
            Layout::Mono => "mono",
            Layout::Stereo => "stereo",
            Layout::Surround51 => "5.1",
            Layout::Surround71 => "7.1",
        }
    }

    pub fn parse(s: &str) -> Option<Layout> {
        Layout::ALL.into_iter().find(|l| l.name() == s)
    }

    /// The gains a mono signal goes into this layout's channels with: into its own
    /// channel where `role` is one of them (a 5.1 clip's center into the center), else
    /// panned (-1 left to 1 right, constant power) across the front left and right; into
    /// the one channel of a mono layout.
    pub fn place(self, pan: f32, role: Option<&str>) -> [f32; MAX_CHANNELS] {
        let mut g = [0.0; MAX_CHANNELS];
        if self == Layout::Mono {
            g[0] = 1.0;
            return g;
        }
        // A front pair's role is its pan (the caller's), so only the others go by role.
        if let Some(i) = role.filter(|r| !matches!(*r, "FL" | "FR")).and_then(|r| self.roles().iter().position(|x| *x == r)) {
            g[i] = 1.0;
            return g;
        }
        let (l, r) = crate::engine::pan_gains(1.0, pan);
        (g[0], g[1]) = (l, r);
        g
    }
}

/// Where a mono signal sits in a surround layout: a surround panner's settings.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct Place {
    /// Left to right, -1 to 1.
    pub pan: f32,
    /// Front to back, 0 to 1 (in 7.1 the sides are halfway).
    pub depth: f32,
    /// How much of what sits between the front left and right comes from the center
    /// speaker: 0 none (a phantom center, the two speakers alone), 1 all it can.
    pub center: f32,
    /// How much is also sent to the LFE channel, 0 to 1 (a gain, added: the signal's
    /// own level in the other channels is not changed).
    pub lfe: f32,
}

impl Default for Place {
    /// In front, in the middle, from the left and right speakers alone, nothing to the LFE:
    /// in a surround layout exactly what a stereo pan of 0 gives.
    fn default() -> Place {
        Place { pan: 0.0, depth: 0.0, center: 0.0, lfe: 0.0 }
    }
}

impl Layout {
    /// The gains a mono signal goes into this layout's channels with, by a surround
    /// panner's settings, its power the same wherever it sits (the LFE send apart).
    /// Stereo and mono take the pan alone, as `place` does.
    pub fn place_at(self, at: Place) -> [f32; MAX_CHANNELS] {
        if matches!(self, Layout::Mono | Layout::Stereo) {
            return self.place(at.pan, None);
        }
        let mut g = [0.0; MAX_CHANNELS];
        let pan = at.pan.clamp(-1.0, 1.0);
        let (l, r) = crate::engine::pan_gains(1.0, pan);
        // Across the front with a center speaker: left to center to right, a pair at a time.
        let (cl, cc, cr) = if pan <= 0.0 {
            let (a, b) = crate::engine::pan_gains(1.0, pan * 2.0 + 1.0);
            (a, b, 0.0)
        } else {
            let (a, b) = crate::engine::pan_gains(1.0, pan * 2.0 - 1.0);
            (0.0, a, b)
        };
        // Between the two ways by power, so the level holds as Center is turned.
        let c = at.center.clamp(0.0, 1.0);
        let blend = |phantom: f32, with: f32| ((1.0 - c) * phantom * phantom + c * with * with).sqrt();
        let front = [blend(l, cl), blend(r, cr), blend(0.0, cc)];
        // Front to back: in 5.1 the fronts into the backs; in 7.1 by way of the sides.
        let d = at.depth.clamp(0.0, 1.0);
        let turn = |x: f32| ((x * std::f32::consts::FRAC_PI_2).cos(), (x * std::f32::consts::FRAC_PI_2).sin());
        if self == Layout::Surround71 {
            let (f, side, back) = if d <= 0.5 {
                let (a, b) = turn(d * 2.0);
                (a, b, 0.0)
            } else {
                let (a, b) = turn(d * 2.0 - 1.0);
                (0.0, a, b)
            };
            (g[0], g[1], g[2]) = (front[0] * f, front[1] * f, front[2] * f);
            (g[6], g[7]) = (l * side, r * side);
            (g[4], g[5]) = (l * back, r * back);
        } else {
            let (f, back) = turn(d);
            (g[0], g[1], g[2]) = (front[0] * f, front[1] * f, front[2] * f);
            (g[4], g[5]) = (l * back, r * back);
        }
        g[3] = at.lfe.clamp(0.0, 1.0);
        g
    }
}

/// A keyframed setting's value at a timeline sample (playback works it out from the
/// keys, in the clip's time for a clip's insert, the sequence's for a track's).
pub type ParamAt = Arc<dyn Fn(i64) -> f32 + Send + Sync>;

/// One insert as the engine is given it: its effect (an audio-dsp registry id), on or
/// bypassed, its settings, and those that follow keyframes.
#[derive(Clone)]
pub struct Insert {
    pub kind: String,
    pub on: bool,
    pub params: Vec<(String, f32)>,
    pub keyed: Vec<(String, ParamAt)>,
    /// What the effect holds beyond its settings (AudioEffect::state).
    pub state: Option<Vec<u8>>,
    /// Where it is ("<owner>/<insert id>"): a plugin's process is kept by it, so a chain
    /// built again finds the one already running.
    pub slot: String,
}

/// What a chain took in and gave out, by timeline sample (each its channels' mean), for
/// a spectrum analyzer: the last few seconds read, found again by where the playhead is.
#[derive(Default)]
pub struct Tap {
    rows: Mutex<std::collections::VecDeque<(i64, bool, Vec<f32>)>>,
}

/// Rows a tap keeps: about 4 s of 4096-sample reads, in and out.
const TAP_ROWS: usize = 96;

impl Tap {
    fn note(&self, at: i64, output: bool, chans: &[Vec<f32>], n: usize) {
        let k = chans.len().max(1) as f32;
        let v: Vec<f32> = (0..n).map(|i| chans.iter().map(|c| c[i]).sum::<f32>() / k).collect();
        let mut r = self.rows.lock().unwrap_or_else(|e| e.into_inner());
        if r.len() >= TAP_ROWS {
            r.pop_front();
        }
        r.push_back((at, output, v));
    }

    /// `n` samples of what went in (or, `output`, came out) from timeline sample `from`,
    /// if all of them were read.
    pub fn window(&self, from: i64, n: usize, output: bool) -> Option<Vec<f32>> {
        let r = self.rows.lock().unwrap_or_else(|e| e.into_inner());
        let mut out = vec![0.0f32; n];
        let mut got = vec![false; n];
        for (at, o, v) in r.iter().filter(|x| x.1 == output) {
            let _ = o;
            for (i, s) in v.iter().enumerate() {
                let k = at + i as i64 - from;
                if (0..n as i64).contains(&k) {
                    out[k as usize] = *s;
                    got[k as usize] = true;
                }
            }
        }
        got.iter().all(|g| *g).then_some(out)
    }

    /// The latest timeline sample it has (its output's).
    pub fn latest(&self) -> Option<i64> {
        let r = self.rows.lock().unwrap_or_else(|e| e.into_inner());
        r.iter().filter(|x| x.1).map(|(at, _, v)| at + v.len() as i64).max()
    }
}

/// A chain of inserts on a signal of `channels` channels, its effects kept from one read
/// to the next.
pub struct Chain {
    inserts: Vec<Insert>,
    channels: usize,
    latency: usize,
    left_out: Vec<String>,
    state: Mutex<State>,
    /// What it takes in and gives out, for a spectrum analyzer.
    pub tap: Arc<Tap>,
}

struct State {
    fx: Vec<Box<dyn AudioEffect>>,
    /// Timeline sample of the next output (i64::MIN: none yet).
    next: i64,
    input: Vec<Vec<f32>>,
    /// The last stretch given, so the same read again (each channel of a track, each
    /// side of a pan) costs nothing.
    last: Option<(i64, Vec<Vec<f32>>)>,
}

impl Chain {
    /// A chain of `inserts` (those on) for `channels` channels at 48 kHz; refused for an
    /// effect the registry doesn't have or a setting it doesn't take. A plugin that won't
    /// load (or a setting or state it no longer takes) is left out instead, said in
    /// `left_out`: one plugin mustn't silence the rest of its chain.
    pub fn new(inserts: Vec<Insert>, channels: usize) -> Result<Chain> {
        if inserts.len() > MAX_INSERTS {
            bail!(tx!("a chain has at most {most} inserts", most = MAX_INSERTS));
        }
        let mut kept = Vec::new();
        let mut fx = Vec::new();
        let mut left_out = Vec::new();
        for i in inserts.into_iter().filter(|i| i.on) {
            let plugin = plugins::is_plugin(&i.kind);
            let mut e = if plugin {
                match plugins::create(&i.kind, media::time::SAMPLE_RATE as f32, channels, &i.slot) {
                    Ok(e) => e,
                    Err(err) => {
                        left_out.push(format!("{err:#}: left out"));
                        continue;
                    }
                }
            } else {
                let Some(e) = audio_dsp::effects::create_effect(&i.kind, media::time::SAMPLE_RATE as f32, channels) else {
                    bail!(tx!("no audio effect {kind:?}", kind = i.kind))
                };
                e
            };
            for (id, v) in &i.params {
                if !e.set_param(id, *v) {
                    if plugin {
                        left_out.push(format!("{} no longer has the setting {id:?}: it is left as the plugin has it", plugins::catalogue::name_of(&i.kind)));
                        continue;
                    }
                    bail!(tx!("{kind} has no setting {id:?}", kind = i.kind));
                }
            }
            let keyed: Vec<(String, ParamAt)> = i.keyed.iter().filter(|(id, _)| e.param(id).is_some()).cloned().collect();
            if keyed.len() != i.keyed.len() && !plugin {
                let (id, _) = i.keyed.iter().find(|(id, _)| e.param(id).is_none()).expect("one");
                bail!(tx!("{kind} has no setting {id:?}", kind = i.kind));
            }
            if let Some(st) = &i.state
                && !e.set_state(st)
            {
                if plugin {
                    left_out.push(format!("{} refused the state kept with it: it starts as new", plugins::catalogue::name_of(&i.kind)));
                } else {
                    bail!(tx!("{kind} can't use the state kept with it", kind = i.kind));
                }
            }
            e.reset();
            fx.push(e);
            kept.push(Insert { keyed, ..i });
        }
        let latency = fx.iter().map(|e| e.latency()).sum();
        Ok(Chain { inserts: kept, channels: channels.max(1), latency, left_out, state: Mutex::new(State { fx, next: i64::MIN, input: Vec::new(), last: None }), tap: Arc::new(Tap::default()) })
    }

    /// The plugins left out of it, and why (`new`).
    pub fn left_out(&self) -> &[String] {
        &self.left_out
    }

    /// Its latency in samples: how far ahead of its output it is fed.
    pub fn latency(&self) -> usize {
        self.latency
    }

    /// No insert on: the signal goes through as it is.
    pub fn is_empty(&self) -> bool {
        self.inserts.is_empty()
    }

    pub fn channels(&self) -> usize {
        self.channels
    }

    /// Timeline samples `[from, from + len)` of the signal through the chain into `out`
    /// (a buffer a channel, each at least `len` long); `input(at, bufs)` gives the signal
    /// as it is from timeline sample `at`, as many samples as the buffers are long.
    pub fn process(&self, from: i64, len: usize, out: &mut [Vec<f32>], input: &mut dyn FnMut(i64, &mut [Vec<f32>]) -> std::io::Result<()>) -> std::io::Result<()> {
        let mut st = self.state.lock().unwrap_or_else(|e| e.into_inner());
        let st = &mut *st;
        if let Some((at, v)) = &st.last
            && *at == from
            && v.first().is_some_and(|c| c.len() == len)
        {
            for (o, c) in out.iter_mut().zip(v) {
                o[..len].copy_from_slice(c);
            }
            return Ok(());
        }
        let lat = self.latency as i64;
        if st.next != from {
            // Started again at `from`: the sound before it fed through and let go of, up
            // to the latency's worth past it, so the next output is `from`'s.
            for e in st.fx.iter_mut() {
                e.reset();
            }
            let mut at = from - PRE_ROLL;
            while at < from + lat {
                let n = ((from + lat - at) as usize).min(4096);
                self.feed(st, at, n, input)?;
                at += n as i64;
            }
        }
        // The input is `lat` samples ahead of the output.
        let mut done = 0;
        while done < len {
            let n = (len - done).min(4096);
            self.feed(st, from + lat + done as i64, n, input)?;
            for (o, c) in out.iter_mut().zip(&st.input) {
                o[done..done + n].copy_from_slice(&c[..n]);
            }
            done += n;
        }
        st.next = from + len as i64;
        st.last = Some((from, out.iter().take(self.channels).map(|o| o[..len].to_vec()).collect()));
        Ok(())
    }

    /// Input samples `[at, at + n)` read and put through the effects, left in
    /// `st.input`; keyframed settings read every STEP samples at the output time they
    /// become (the input time less the latency).
    fn feed(&self, st: &mut State, at: i64, n: usize, input: &mut dyn FnMut(i64, &mut [Vec<f32>]) -> std::io::Result<()>) -> std::io::Result<()> {
        st.input.resize_with(self.channels, Vec::new);
        for c in st.input.iter_mut() {
            c.resize(n, 0.0);
        }
        input(at, &mut st.input[..self.channels])?;
        self.tap.note(at, false, &st.input[..self.channels], n);
        let keyed = self.inserts.iter().any(|i| !i.keyed.is_empty());
        let step = if keyed { STEP } else { n.max(1) };
        let mut k = 0;
        while k < n {
            let m = (n - k).min(step);
            let t = at + k as i64 - self.latency as i64;
            for (e, i) in st.fx.iter_mut().zip(&self.inserts) {
                for (id, f) in &i.keyed {
                    e.set_param(id, f(t));
                }
            }
            let mut chans: Vec<&mut [f32]> = st.input.iter_mut().map(|c| &mut c[k..k + m]).collect();
            for e in st.fx.iter_mut() {
                e.process(&mut chans);
            }
            k += m;
        }
        self.tap.note(at - self.latency as i64, true, &st.input[..self.channels], n);
        Ok(())
    }
}

/// A track's mix with inserts on it (the spec's track inserts): its lanes (each a mono
/// signal at a gain and pan as the mixer has it) put into the track's layout, through
/// its chain, then its level keys (the track's own fader moves, after the inserts). Each
/// of its channels plays as a lane of its own (a `TrackSource` with `mix`), hard to its
/// side, at the track's fader.
pub struct Mixdown {
    pub lanes: Vec<(TrackSource, [f32; MAX_CHANNELS])>,
    pub layout: Layout,
    pub chain: Chain,
    /// The track's level keys, in place of its fader, after the inserts.
    pub post: Option<GainAt>,
    state: Mutex<MixState>,
}

#[derive(Default)]
struct MixState {
    out: Vec<Vec<f32>>,
    lane: Vec<f32>,
    scratch: Vec<u8>,
}

impl Mixdown {
    pub fn new(lanes: Vec<(TrackSource, [f32; MAX_CHANNELS])>, layout: Layout, chain: Chain, post: Option<GainAt>) -> Mixdown {
        Mixdown { lanes, layout, chain, post, state: Mutex::new(MixState::default()) }
    }

    /// The sample after its last.
    pub fn end(&self) -> i64 {
        self.lanes.iter().map(|(t, _)| t.end()).max().unwrap_or(0)
    }

    /// Channel `ch` of timeline samples `[from, from + out.len())`.
    pub fn read(&self, ch: usize, from: i64, out: &mut [f32]) -> std::io::Result<()> {
        let mut st = self.state.lock().unwrap_or_else(|e| e.into_inner());
        let st = &mut *st;
        let n = self.layout.channels();
        st.out.resize_with(n, Vec::new);
        for c in st.out.iter_mut() {
            c.resize(out.len(), 0.0);
        }
        let (lanes, lane, scratch) = (&self.lanes, &mut st.lane, &mut st.scratch);
        let mut input = |at: i64, bufs: &mut [Vec<f32>]| -> std::io::Result<()> {
            let len = bufs.first().map_or(0, |b| b.len());
            for b in bufs.iter_mut() {
                b.fill(0.0);
            }
            lane.resize(len, 0.0);
            for (t, gains) in lanes {
                t.read(at, &mut lane[..len], scratch)?;
                for (b, g) in bufs.iter_mut().zip(gains) {
                    if *g != 0.0 {
                        for (o, v) in b.iter_mut().zip(lane.iter()) {
                            *o += v * g;
                        }
                    }
                }
            }
            Ok(())
        };
        self.chain.process(from, out.len(), &mut st.out, &mut input)?;
        out.copy_from_slice(&st.out[ch.min(n - 1)][..out.len()]);
        if let Some(g) = &self.post {
            for (k, o) in out.iter_mut().enumerate() {
                *o *= g(from + k as i64);
            }
        }
        Ok(())
    }
}

/// The gain from channel `i` of `from` into channel `j` of `to`: the same role straight
/// across; down to stereo the center and surrounds at -3 dB into their side and the LFE
/// left out (ITU-R BS.775); stereo or mono up into the front pair (mono at -3 dB each);
/// a 7.1's sides into a 5.1's backs; anything down to mono through stereo, halved.
pub fn mix_gain(from: Layout, i: usize, to: Layout, j: usize) -> f32 {
    const H: f32 = std::f32::consts::FRAC_1_SQRT_2;
    let (a, b) = (from.roles()[i], to.roles()[j]);
    if from == to {
        return if i == j { 1.0 } else { 0.0 };
    }
    if to == Layout::Mono {
        return (0..2).map(|k| mix_gain(from, i, Layout::Stereo, k)).sum::<f32>() * 0.5;
    }
    if from == Layout::Mono {
        return if matches!(b, "FL" | "FR") { H } else { 0.0 };
    }
    if a == b {
        return 1.0;
    }
    if to == Layout::Stereo {
        return match (a, b) {
            ("FC", _) => H,
            ("BL" | "SL", "FL") | ("BR" | "SR", "FR") => H,
            _ => 0.0,
        };
    }
    // 7.1 into 5.1: the sides into the backs.
    match (a, b) {
        ("SL", "BL") | ("SR", "BR") if !from.roles().contains(&b) || to.roles().len() < from.roles().len() => 1.0,
        _ => 0.0,
    }
}

/// `src` (channels of `from`) added into `dst` (channels of `to`) at `gain`.
pub fn convert_add(from: Layout, src: &[Vec<f32>], to: Layout, dst: &mut [Vec<f32>], gain: f32) {
    for (i, s) in src.iter().enumerate().take(from.channels()) {
        for (j, d) in dst.iter_mut().enumerate().take(to.channels()) {
            let g = mix_gain(from, i, to, j) * gain;
            if g != 0.0 {
                for (o, v) in d.iter_mut().zip(s) {
                    *o += v * g;
                }
            }
        }
    }
}

/// Levels as they were read, by timeline sample, for meters: what a reader made ahead of
/// the callback, found again by where the playhead is when they are asked for.
#[derive(Default)]
pub struct MeterLog {
    rows: Mutex<std::collections::VecDeque<(i64, i64, String, f32)>>,
}

/// Rows kept: about 4 s of 4096-sample reads for 40 meters.
const METER_ROWS: usize = 2000;

impl MeterLog {
    pub fn note(&self, at: i64, len: usize, who: &str, peak: f32) {
        let mut r = self.rows.lock().unwrap_or_else(|e| e.into_inner());
        if r.len() >= METER_ROWS {
            r.pop_front();
        }
        r.push_back((at, at + len as i64, who.to_string(), peak));
    }

    /// The highest level of each meter over timeline samples [a, b) (either way round).
    pub fn peaks(&self, a: i64, b: i64) -> Vec<(String, f32)> {
        let (lo, hi) = (a.min(b), a.max(b).max(a.min(b) + 1));
        let r = self.rows.lock().unwrap_or_else(|e| e.into_inner());
        let mut out: Vec<(String, f32)> = Vec::new();
        for (s, e, who, p) in r.iter().filter(|(s, e, ..)| *s < hi && *e > lo) {
            let _ = (s, e);
            match out.iter_mut().find(|(w, _)| w == who) {
                Some(m) => m.1 = m.1.max(*p),
                None => out.push((who.clone(), *p)),
            }
        }
        out
    }
}

/// A bus of the mix (the spec's buses): its layout, inserts, fader (and level keys) and
/// mute. Bus 0 of a graph is the master, the rest feed it.
pub struct Bus {
    pub id: String,
    pub layout: Layout,
    pub chain: Option<Chain>,
    pub gain: f32,
    pub post: Option<GainAt>,
    pub mute: bool,
}

/// One lane of a graph: a track's lane at its gains into its bus's channels, and which
/// track it is (for its meter).
pub struct GraphLane {
    pub src: TrackSource,
    pub gains: [f32; MAX_CHANNELS],
    pub bus: usize,
    pub track: u64,
    /// Its gains at a timeline sample, for a lane whose place moves (a surround panner's
    /// keyframes); `gains` is then where it is with none.
    pub moving: Option<GainsAt>,
}

/// A lane's gains into its bus's channels at a timeline sample.
pub type GainsAt = Arc<dyn Fn(i64) -> [f32; MAX_CHANNELS] + Send + Sync>;

/// A moving lane's gains are worked out every this many samples, at samples that are
/// whole multiples of it, and run straight between: the same sound however the reads
/// fall, and no step to hear.
pub const MOVE_STEP: i64 = 64;

/// `lane` added into `bufs` (a channel each) over timeline samples from `at`, at the
/// gains `moving` gives.
fn add_moving(moving: &GainsAt, at: i64, lane: &[f32], bufs: &mut [Vec<f32>]) {
    let mut k = 0usize;
    while k < lane.len() {
        let n = at + k as i64;
        let a = n.div_euclid(MOVE_STEP) * MOVE_STEP;
        let (g0, g1) = (moving(a), moving(a + MOVE_STEP));
        let run = ((a + MOVE_STEP - n) as usize).min(lane.len() - k);
        for (c, v) in bufs.iter_mut().enumerate() {
            if g0[c] == 0.0 && g1[c] == 0.0 {
                continue;
            }
            let step = (g1[c] - g0[c]) / MOVE_STEP as f32;
            let mut g = g0[c] + step * (n - a) as f32;
            for (o, x) in v[k..k + run].iter_mut().zip(&lane[k..k + run]) {
                *o += x * g;
                g += step;
            }
        }
        k += run;
    }
}

/// A sequence's mix with buses (the spec's graph): tracks into their buses, each bus
/// through its inserts and fader into the master, the master through its own into the
/// output's layout. Read as track sources are (each output channel a `TrackSource` with
/// `graph`), so it runs ahead of the callback and in renders alike; every chain's latency
/// is made up by reading ahead, so nothing is held back.
pub struct MixGraph {
    pub lanes: Vec<GraphLane>,
    pub buses: Vec<Bus>,
    pub out: Layout,
    pub meters: Option<Arc<MeterLog>>,
    state: Mutex<GraphState>,
}

#[derive(Default)]
struct GraphState {
    last: Option<(i64, Vec<Vec<f32>>)>,
}

impl MixGraph {
    pub fn new(lanes: Vec<GraphLane>, buses: Vec<Bus>, out: Layout, meters: Option<Arc<MeterLog>>) -> MixGraph {
        MixGraph { lanes, buses, out, meters, state: Mutex::new(GraphState::default()) }
    }

    pub fn end(&self) -> i64 {
        self.lanes.iter().map(|l| l.src.end()).max().unwrap_or(0)
    }

    /// The latency made up by reading ahead: the most of any bus's and the master's.
    pub fn latency(&self) -> usize {
        let bus = self.buses.iter().skip(1).filter_map(|b| b.chain.as_ref().map(Chain::latency)).max().unwrap_or(0);
        bus + self.buses.first().and_then(|m| m.chain.as_ref()).map_or(0, Chain::latency)
    }

    /// Bus `b`'s input over [at, at + len): its lanes summed into its layout.
    fn bus_input(&self, b: usize, at: i64, bufs: &mut [Vec<f32>], scratch: &mut Vec<u8>) -> std::io::Result<()> {
        let len = bufs.first().map_or(0, |v| v.len());
        for v in bufs.iter_mut() {
            v.fill(0.0);
        }
        let mut lane = vec![0.0; len];
        for l in self.lanes.iter().filter(|l| l.bus == b) {
            l.src.read(at, &mut lane, scratch)?;
            let gains = l.moving.as_ref().map_or(l.gains, |m| m(at));
            if let Some(m) = &self.meters {
                let peak = lane.iter().fold(0.0f32, |p, v| p.max(v.abs())) * gains.iter().fold(0.0f32, |p, g| p.max(*g));
                m.note(at, len, &format!("track:{}", l.track), peak);
            }
            if let Some(m) = &l.moving {
                add_moving(m, at, &lane, bufs);
                continue;
            }
            for (v, g) in bufs.iter_mut().zip(&l.gains) {
                if *g != 0.0 {
                    for (o, x) in v.iter_mut().zip(&lane) {
                        *o += x * g;
                    }
                }
            }
        }
        Ok(())
    }

    /// Bus `b`'s output over [at, at + len): its input through its chain, at its fader.
    fn bus_output(&self, b: usize, at: i64, bufs: &mut [Vec<f32>], scratch: &mut Vec<u8>) -> std::io::Result<()> {
        let bus = &self.buses[b];
        let len = bufs.first().map_or(0, |v| v.len());
        let mut input = |a: i64, v: &mut [Vec<f32>]| -> std::io::Result<()> {
            self.bus_input(b, a, v, scratch)?;
            if b == 0 {
                // The master also takes every other bus.
                let mut sub = Vec::new();
                for (k, other) in self.buses.iter().enumerate().skip(1) {
                    sub.resize_with(other.layout.channels(), Vec::new);
                    for c in sub.iter_mut() {
                        c.resize(v.first().map_or(0, |x| x.len()), 0.0);
                    }
                    self.bus_output(k, a, &mut sub, scratch)?;
                    convert_add(other.layout, &sub, self.buses[0].layout, v, 1.0);
                }
            }
            Ok(())
        };
        match &bus.chain {
            Some(c) => c.process(at, len, bufs, &mut input)?,
            None => input(at, bufs)?,
        }
        let g = if bus.mute { 0.0 } else { bus.gain };
        for v in bufs.iter_mut() {
            for (k, o) in v.iter_mut().enumerate() {
                *o *= g * bus.post.as_ref().map_or(1.0, |p| p(at + k as i64));
            }
        }
        if let Some(m) = &self.meters {
            let peak = bufs.iter().flat_map(|v| v.iter()).fold(0.0f32, |p, v| p.max(v.abs()));
            m.note(at, len, &format!("bus:{}", bus.id), peak);
        }
        Ok(())
    }

    /// Channel `ch` of the output over timeline samples [from, from + out.len()).
    pub fn read(&self, ch: usize, from: i64, out: &mut [f32], scratch: &mut Vec<u8>) -> std::io::Result<()> {
        let mut st = self.state.lock().unwrap_or_else(|e| e.into_inner());
        if let Some((at, v)) = &st.last
            && *at == from
            && v.first().is_some_and(|c| c.len() == out.len())
        {
            out.copy_from_slice(&v[ch.min(v.len() - 1)]);
            return Ok(());
        }
        let master = self.buses[0].layout;
        let mut m: Vec<Vec<f32>> = vec![vec![0.0; out.len()]; master.channels()];
        self.bus_output(0, from, &mut m, scratch)?;
        let mut o: Vec<Vec<f32>> = vec![vec![0.0; out.len()]; self.out.channels()];
        convert_add(master, &m, self.out, &mut o, 1.0);
        out.copy_from_slice(&o[ch.min(o.len() - 1)]);
        st.last = Some((from, o));
        Ok(())
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::source::{AudioFile, AudioPiece, Gen};

    fn tone(hz: f64) -> Arc<AudioFile> {
        Arc::new(AudioFile::generated(&Gen::Tone { hz, dbfs: -12.0 }.key()).unwrap())
    }

    fn rms(v: &[f32]) -> f32 {
        (v.iter().map(|x| x * x).sum::<f32>() / v.len().max(1) as f32).sqrt()
    }

    #[test]
    fn a_moving_lane_sounds_the_same_however_it_is_read() {
        // A tone sweeping from the front left to the back right over a second.
        let lane = || TrackSource { pieces: vec![AudioPiece::new(tone(440.0), 0, 0, 48_000, 0)], ..TrackSource::default() };
        let moving: GainsAt = Arc::new(|n: i64| {
            let t = (n as f32 / 48_000.0).clamp(0.0, 1.0);
            Layout::Surround51.place_at(Place { pan: t * 2.0 - 1.0, depth: t, center: 0.0, lfe: 0.0 })
        });
        let graph = |m: Option<GainsAt>| {
            let master = Bus { id: "master".into(), layout: Layout::Surround51, chain: None, gain: 1.0, post: None, mute: false };
            MixGraph::new(vec![GraphLane { src: lane(), gains: Layout::Surround51.place(-1.0, None), bus: 0, track: 1, moving: m }], vec![master], Layout::Surround51, None)
        };
        let read = |g: &MixGraph, ch: usize, block: usize| -> Vec<f32> {
            let mut out = vec![0.0; 48_000];
            let mut scratch = Vec::new();
            for (k, chunk) in out.chunks_mut(block).enumerate() {
                g.read(ch, (k * block) as i64, chunk, &mut scratch).unwrap();
            }
            out
        };
        let g = graph(Some(moving));
        // Read in blocks of two sizes: sample for sample the same.
        for ch in [0, 5] {
            let (a, b) = (read(&g, ch, 480), read(&graph(Some(Arc::new(|n: i64| {
                let t = (n as f32 / 48_000.0).clamp(0.0, 1.0);
                Layout::Surround51.place_at(Place { pan: t * 2.0 - 1.0, depth: t, center: 0.0, lfe: 0.0 })
            }))), ch, 1111));
            assert!(a.iter().zip(&b).all(|(x, y)| (x - y).abs() < 1e-6), "channel {ch} differs with the block size");
        }
        // It starts in the front left and ends in the back right.
        let (fl, br) = (read(&g, 0, 480), read(&g, 5, 480));
        assert!(rms(&fl[..2400]) > 0.1 && rms(&br[..2400]) < 0.01, "{} {}", rms(&fl[..2400]), rms(&br[..2400]));
        assert!(rms(&fl[45_600..]) < 0.02 && rms(&br[45_600..]) > 0.1, "{} {}", rms(&fl[45_600..]), rms(&br[45_600..]));
        // No step: from sample to sample the level moves no more than the tone itself does.
        let still = read(&graph(None), 0, 480);
        let jump = |v: &[f32]| v.windows(2).map(|w| (w[1] - w[0]).abs()).fold(0.0f32, f32::max);
        assert!(jump(&fl) <= jump(&still) * 1.05, "{} against {}", jump(&fl), jump(&still));
    }

    #[test]
    fn a_surround_panner_keeps_its_power_wherever_it_sits() {
        let power = |g: &[f32; MAX_CHANNELS]| g.iter().enumerate().filter(|(i, _)| *i != 3).map(|(_, v)| v * v).sum::<f32>();
        let near = |a: f32, b: f32| (a - b).abs() < 1e-5;
        // At rest it is a stereo pan of 0, in the front left and right alone.
        let g = Layout::Surround51.place_at(Place::default());
        assert_eq!(g, Layout::Surround51.place(0.0, None));
        for layout in [Layout::Surround51, Layout::Surround71] {
            for pan in [-1.0, -0.4, 0.0, 0.3, 1.0] {
                for depth in [0.0, 0.25, 0.5, 0.8, 1.0] {
                    for center in [0.0, 0.5, 1.0] {
                        let g = layout.place_at(Place { pan, depth, center, lfe: 0.7 });
                        assert!(near(power(&g), 1.0), "{layout:?} pan {pan} depth {depth} center {center}: power {}", power(&g));
                        assert_eq!(g[3], 0.7, "the LFE send is its own");
                    }
                }
            }
        }
        // All center: the middle from the center speaker alone; hard left from the left.
        let g = Layout::Surround51.place_at(Place { center: 1.0, ..Place::default() });
        assert!(near(g[2], 1.0) && near(g[0], 0.0) && near(g[1], 0.0), "{g:?}");
        let g = Layout::Surround51.place_at(Place { pan: -1.0, center: 1.0, ..Place::default() });
        assert!(near(g[0], 1.0) && near(g[2], 0.0), "{g:?}");
        // Back right in 5.1; halfway in 7.1 is the sides, all the way the backs.
        let g = Layout::Surround51.place_at(Place { pan: 1.0, depth: 1.0, ..Place::default() });
        assert!(near(g[5], 1.0) && near(g[1], 0.0) && near(g[4], 0.0), "{g:?}");
        let g = Layout::Surround71.place_at(Place { pan: -1.0, depth: 0.5, ..Place::default() });
        assert!(near(g[6], 1.0) && near(g[0], 0.0) && near(g[4], 0.0), "{g:?}");
        let g = Layout::Surround71.place_at(Place { pan: -1.0, depth: 1.0, ..Place::default() });
        assert!(near(g[4], 1.0) && near(g[6], 0.0), "{g:?}");
        // Stereo takes the pan alone.
        assert_eq!(Layout::Stereo.place_at(Place { pan: 0.5, depth: 1.0, center: 1.0, lfe: 1.0 }), Layout::Stereo.place(0.5, None));
    }

    #[test]
    fn layouts_place_by_pan_and_role() {
        assert_eq!(Layout::parse("5.1").map(Layout::channels), Some(6));
        let g = Layout::Stereo.place(-1.0, None);
        assert!((g[0] - 1.0).abs() < 1e-6 && g[1].abs() < 1e-6);
        let g = Layout::Surround51.place(0.0, Some("FC"));
        assert_eq!(g[2], 1.0);
        assert_eq!(g.iter().sum::<f32>(), 1.0);
        let g = Layout::Surround51.place(0.0, Some("FL"));
        assert!((g[0] - g[1]).abs() < 1e-6 && g[2] == 0.0, "a front role goes by its pan: {g:?}");
    }

    #[test]
    fn a_chain_reads_block_after_block_as_one_and_after_a_jump_settles() {
        let file = tone(1000.0);
        let piece = AudioPiece::new(file, 0, 0, 480_000, 0);
        let insert = |gain: f32| Insert { kind: "amplify".into(), on: true, params: vec![("gain".into(), gain)], keyed: vec![], state: None, slot: String::new() };
        let chain = Chain::new(vec![insert(-6.0)], 1).unwrap();
        let mut scratch = Vec::new();
        let mut read = |chain: &Chain, from: i64, n: usize| {
            let mut out = vec![vec![0.0; n]];
            chain.process(from, n, &mut out, &mut |at, b| piece.read_at(at, &mut b[0], &mut scratch)).unwrap();
            out.remove(0)
        };
        let whole = read(&chain, 48_000, 9600);
        let chain2 = Chain::new(vec![insert(-6.0)], 1).unwrap();
        let mut parts = read(&chain2, 48_000, 1000);
        parts.extend(read(&chain2, 49_000, 8600));
        assert_eq!(whole, parts, "read in pieces, the same samples");
        let mut plain = vec![0.0; 9600];
        AudioPiece::new(tone(1000.0), 0, 0, 480_000, 0).read_at(48_000, &mut plain, &mut Vec::new()).unwrap();
        let ratio = rms(&whole) / rms(&plain);
        assert!((ratio - 0.501).abs() < 0.01, "-6 dB: {ratio}");
    }

    #[test]
    fn a_chains_latency_is_made_up_so_it_lines_up() {
        // DeNoise has an STFT's latency: fed that far ahead, a click comes out where it went in.
        let chain = Chain::new(vec![Insert { kind: "denoise".into(), on: true, params: vec![("reduction".into(), 0.0)], keyed: vec![], state: None, slot: String::new() }], 1).unwrap();
        assert!(chain.latency() > 0, "denoise has latency");
        let click = |at: i64, b: &mut [Vec<f32>]| {
            for (k, v) in b[0].iter_mut().enumerate() {
                *v = if at + k as i64 == 30_000 { 1.0 } else { 0.0 };
            }
            Ok(())
        };
        let mut out = vec![vec![0.0; 8000]];
        chain.process(26_000, 8000, &mut out, &mut { click }).unwrap();
        let peak = out[0].iter().enumerate().max_by(|a, b| a.1.abs().total_cmp(&b.1.abs())).unwrap().0 as i64 + 26_000;
        assert!((peak - 30_000).abs() <= 2, "the click at {peak}, put in at 30000 (latency {})", chain.latency());
    }

    #[test]
    fn layouts_convert_by_role_and_downmix_to_stereo() {
        let h = std::f32::consts::FRAC_1_SQRT_2;
        assert_eq!(mix_gain(Layout::Surround51, 2, Layout::Stereo, 0), h, "center into left at -3 dB");
        assert_eq!(mix_gain(Layout::Surround51, 3, Layout::Stereo, 0), 0.0, "the LFE left out");
        assert_eq!(mix_gain(Layout::Surround51, 4, Layout::Stereo, 1), 0.0, "back left not into right");
        assert_eq!(mix_gain(Layout::Stereo, 1, Layout::Surround51, 1), 1.0);
        assert_eq!(mix_gain(Layout::Mono, 0, Layout::Stereo, 1), h);
        assert_eq!(mix_gain(Layout::Surround71, 6, Layout::Surround51, 4), 1.0, "a side into its back");
        let src = vec![vec![1.0; 4]; 6];
        let mut dst = vec![vec![0.0; 4]; 2];
        convert_add(Layout::Surround51, &src, Layout::Stereo, &mut dst, 1.0);
        assert!((dst[0][0] - (1.0 + 2.0 * h)).abs() < 1e-6, "left: FL, FC and BL ({})", dst[0][0]);
    }

    #[test]
    fn a_graph_takes_buses_into_the_master_and_makes_up_their_latency() {
        let click = |pan: f32| TrackSource { pieces: vec![AudioPiece::new(Arc::new(AudioFile::generated(&Gen::Pop { hz: 1000.0, dbfs: 0.0, at: 30_000, len: 1 }.key()).unwrap()), 0, 0, 96_000, 0)], fade: 0, mix: None, graph: None };
        let lanes = vec![
            GraphLane { src: click(-1.0), gains: Layout::Stereo.place(-1.0, None), bus: 0, track: 1, moving: None },
            GraphLane { src: click(1.0), gains: Layout::Stereo.place(1.0, None), bus: 1, track: 2, moving: None },
        ];
        let dn = Chain::new(vec![Insert { kind: "denoise".into(), on: true, params: vec![("reduction".into(), 0.0)], keyed: vec![], state: None, slot: String::new() }], 2).unwrap();
        let lat = dn.latency();
        let buses = vec![
            Bus { id: "master".into(), layout: Layout::Stereo, chain: None, gain: 1.0, post: None, mute: false },
            Bus { id: "b1".into(), layout: Layout::Stereo, chain: Some(dn), gain: 0.5, post: None, mute: false },
        ];
        let log = Arc::new(MeterLog::default());
        let g = MixGraph::new(lanes, buses, Layout::Stereo, Some(log.clone()));
        assert_eq!(g.latency(), lat);
        let (mut l, mut r) = (vec![0.0; 8000], vec![0.0; 8000]);
        let mut scratch = Vec::new();
        g.read(0, 26_000, &mut l, &mut scratch).unwrap();
        g.read(1, 26_000, &mut r, &mut scratch).unwrap();
        let at = |v: &[f32]| v.iter().enumerate().max_by(|a, b| a.1.abs().total_cmp(&b.1.abs())).unwrap().0 as i64 + 26_000;
        assert_eq!(at(&l), 30_000);
        assert!((at(&r) - 30_000).abs() <= 2, "the bus's click lines up: {}", at(&r));
        let pl = l.iter().fold(0.0f32, |p, v| p.max(v.abs()));
        let pr = r.iter().fold(0.0f32, |p, v| p.max(v.abs()));
        assert!(pr < pl * 0.6, "the bus at half: {pr} against {pl}");
        let peaks = log.peaks(29_000, 31_000);
        assert!(peaks.iter().any(|(w, p)| w == "bus:b1" && *p > 0.0) && peaks.iter().any(|(w, _)| w == "track:2"), "{peaks:?}");
    }

    #[test]
    fn a_mixdown_puts_lanes_in_the_layout_through_the_chain() {
        let left = TrackSource { pieces: vec![AudioPiece::new(tone(500.0), 0, 0, 96_000, 0)], fade: 0, mix: None, graph: None };
        let right = TrackSource { pieces: vec![AudioPiece::new(tone(2000.0), 0, 0, 96_000, 0)], fade: 0, mix: None, graph: None };
        let chain = Chain::new(vec![Insert { kind: "swap_channels".into(), on: true, params: vec![], keyed: vec![], state: None, slot: String::new() }], 2).unwrap();
        let m = Mixdown::new(vec![(left, Layout::Stereo.place(-1.0, None)), (right, Layout::Stereo.place(1.0, None))], Layout::Stereo, chain, None);
        let (mut l, mut r) = (vec![0.0; 4800], vec![0.0; 4800]);
        m.read(0, 24_000, &mut l).unwrap();
        m.read(1, 24_000, &mut r).unwrap();
        let ups = |v: &[f32]| v.windows(2).filter(|w| w[0] < 0.0 && w[1] >= 0.0).count();
        assert!((ups(&l) as i64 - 200).abs() <= 2 && (ups(&r) as i64 - 50).abs() <= 2, "swapped: left 2 kHz ({}), right 500 Hz ({})", ups(&l), ups(&r));
    }
}
