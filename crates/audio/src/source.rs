//! PCM audio read straight from a QuickTime file through its chunk table: one `pread`
//! per contiguous run, no decoder (each channel of a track a track of its own); or generated sound ([`Gen`]: tone, a pop, silence)
//! made as it is read, named by a media key like a file's.

use text::tx;
use std::fs::File;
use platform::fs::ReadAt;
use std::path::{Path, PathBuf};
use std::sync::Arc;

use anyhow::{Context, Result, ensure};
use ingest::mov::{self, AudioIndex};
use media::time::SAMPLE_RATE;

/// Media keys of generated sound start so; the rest says what it is.
pub const GENERATED: &str = "editbrain:sound:";
/// How long generated sound runs: a day, longer than anything cut from it.
const GENERATED_SAMPLES: u64 = 24 * 3600 * SAMPLE_RATE as u64;

/// Generated sound, one mono track, made as it is read: the same samples every time.
#[derive(Clone, Copy, Debug, PartialEq)]
pub enum Gen {
    /// A sine of `hz` at `dbfs` peak, its phase from sample 0.
    Tone { hz: f64, dbfs: f64 },
    /// Silence, but a sine of `hz` at `dbfs` over samples `[at, at + len)`: a leader's
    /// 2-pop.
    Pop { hz: f64, dbfs: f64, at: i64, len: i64 },
    Silence,
}

impl Gen {
    /// Its media key: "editbrain:sound:tone:1000:-20", "...:pop:1000:-20:288000:2000",
    /// "...:silence".
    pub fn key(&self) -> String {
        match *self {
            Gen::Tone { hz, dbfs } => format!("{GENERATED}tone:{hz}:{dbfs}"),
            Gen::Pop { hz, dbfs, at, len } => format!("{GENERATED}pop:{hz}:{dbfs}:{at}:{len}"),
            Gen::Silence => format!("{GENERATED}silence"),
        }
    }

    pub fn parse(key: &str) -> Option<Gen> {
        let rest = key.strip_prefix(GENERATED)?;
        let mut parts = rest.split(':');
        let kind = parts.next()?;
        let f = |s: Option<&str>| s.and_then(|s| s.parse::<f64>().ok()).filter(|v| v.is_finite());
        let i = |s: Option<&str>| s.and_then(|s| s.parse::<i64>().ok());
        let g = match kind {
            "tone" => Gen::Tone { hz: f(parts.next())?, dbfs: f(parts.next())? },
            "pop" => Gen::Pop { hz: f(parts.next())?, dbfs: f(parts.next())?, at: i(parts.next())?, len: i(parts.next())? },
            "silence" => Gen::Silence,
            _ => return None,
        };
        (parts.next().is_none()).then_some(g)
    }

    fn amp(dbfs: f64) -> f64 {
        10f64.powf(dbfs.min(0.0) / 20.0)
    }

    fn sample(&self, n: i64) -> f32 {
        let sine = |hz: f64, dbfs: f64| (Gen::amp(dbfs) * (std::f64::consts::TAU * hz * n as f64 / SAMPLE_RATE as f64).sin()) as f32;
        match *self {
            Gen::Tone { hz, dbfs } => sine(hz, dbfs),
            Gen::Pop { hz, dbfs, at, len } if (at..at + len).contains(&n) => sine(hz, dbfs),
            _ => 0.0,
        }
    }

    /// The least and greatest sample over `[a, b)`, without making them: for waveforms.
    pub fn range(&self, a: i64, b: i64) -> Option<(f32, f32)> {
        if a >= b {
            return None;
        }
        let whole = |dbfs: f64| {
            let p = Gen::amp(dbfs) as f32;
            (-p, p)
        };
        Some(match *self {
            Gen::Tone { dbfs, .. } => whole(dbfs),
            Gen::Pop { dbfs, at, len, .. } if a < at + len && at < b => whole(dbfs),
            _ => (0.0, 0.0),
        })
    }
}

pub struct AudioFile {
    pub path: PathBuf,
    file: Option<File>,
    pub tracks: Vec<AudioIndex>,
    /// Generated sound, in place of a file.
    pub generated: Option<Gen>,
}

impl AudioFile {
    pub fn open(path: &Path) -> Result<AudioFile> {
        let tracks = mov::audio_indexes_kept(path).with_context(|| tx!("audio index of {path}", path = path.display()))?;
        for (i, t) in tracks.iter().enumerate() {
            ensure!(t.sample_rate == SAMPLE_RATE as u32, tx!("track {i} is {sample_rate} Hz, not 48 kHz", sample_rate = t.sample_rate));
        }
        let file = File::open(path)?;
        Ok(AudioFile { path: path.to_path_buf(), file: Some(file), tracks, generated: None })
    }

    /// Generated sound by its media key (`Gen::key`), one track a day long.
    pub fn generated(key: &str) -> Result<AudioFile> {
        let g = Gen::parse(key).with_context(|| tx!("{key:?} is not generated sound"))?;
        Ok(AudioFile { path: PathBuf::from(key), file: None, tracks: vec![AudioIndex::generated(GENERATED_SAMPLES)], generated: Some(g) })
    }

    /// Samples `[start, start + out.len())` of `track` as floats in [-1, 1). Positions
    /// outside the track are silence.
    pub fn read(&self, track: usize, start: i64, out: &mut [f32], scratch: &mut Vec<u8>) -> std::io::Result<()> {
        let idx = &self.tracks[track];
        let Some(file) = &self.file else {
            let g = self.generated.unwrap_or(Gen::Silence);
            for (k, o) in out.iter_mut().enumerate() {
                let n = start + k as i64;
                *o = if n >= 0 && (n as u64) < idx.samples { g.sample(n) } else { 0.0 };
            }
            return Ok(());
        };
        let mut pos = 0usize;
        while pos < out.len() {
            let sample = start + pos as i64;
            let Some((offset, left)) = (sample >= 0).then(|| idx.locate(sample as u64)).flatten() else {
                out[pos] = 0.0;
                pos += 1;
                continue;
            };
            let n = (left as usize).min(out.len() - pos);
            scratch.resize(n * idx.bytes_per_sample as usize, 0);
            file.read_exact_at(scratch, offset)?;
            idx.floats(scratch, &mut out[pos..pos + n]);
            pos += n;
        }
        Ok(())
    }
}

/// A range of one audio track of a file, placed on the timeline.
#[derive(Clone)]
pub struct AudioPiece {
    pub file: Arc<AudioFile>,
    /// Audio track index in the file.
    pub track: usize,
    /// Timeline sample of the piece's first sample.
    pub at: i64,
    pub len: i64,
    /// File sample heard at `at`.
    pub source_in: i64,
    /// A sound dissolve rising over the piece's first samples, in place of the join fade
    /// at its start; the outgoing piece's `fade_out` falls over the same samples.
    pub fade_in: Option<Fade>,
    /// A dissolve falling over the piece's last samples, in place of its end's join fade.
    pub fade_out: Option<Fade>,
    /// Its gain at each timeline sample, from its item's keyframes (its level, and its
    /// side of a pan); None: 1 throughout.
    pub gain: Option<GainAt>,
    /// A fixed gain on top of `gain`: its item's level and pan folded in, so a track's
    /// pieces of many levels play in one lane (an Avid reel's 16 tracks had 175 levels
    /// and pans between them, past the mixer's lanes). 1: as it is.
    pub level: f32,
    /// Varispeed (docs/speed-spec.md): file samples for each timeline sample as a
    /// fraction, as tape plays faster or slower (slower is lower); 1/1 as recorded, a
    /// negative rate backwards from `source_in`, 0/1 silent.
    pub rate: (i64, i64),
    /// At its rate, time stretched with the pitch kept (Signalsmith Stretch) in place of
    /// varispeed; its stream kept between reads (`Stretching`).
    pub pitch_kept: Option<Arc<std::sync::Mutex<Stretching>>>,
    /// A variable speed (step 6) in place of `rate`: where in the file each timeline
    /// sample falls, played as varispeed, or with `pitch_kept` time stretched along it.
    pub map: Option<Arc<dyn SourceMap>>,
    /// Its clip's inserts (docs/compositing-audio-spec.md): its sound through them, in its
    /// own time, before its gain and fades.
    pub fx: Option<Arc<crate::graph::Chain>>,
}

/// A variable speed's place in the file: the file samples after `source_in` (fractional)
/// that `u` timeline samples into the piece reach.
pub trait SourceMap: Send + Sync {
    fn at(&self, u: i64) -> f64;
}

/// A pitch-kept piece's stretcher, carried from one read to the next while they follow
/// on (playback reads a block after a block); started again where a read jumps, with the
/// file before and after the new place given to it so its first samples are already
/// right. The last block made is kept, so the same samples read again (a panned piece is
/// read once for each side) cost nothing.
pub struct Stretching {
    stretch: Option<signalsmith_stretch::Stretch>,
    /// Timeline samples into the piece of the next output, and output samples made since
    /// the stream started (the input taken is that times the rate, exactly).
    next: i64,
    made: i64,
    start: i64,
    last: Option<(i64, Vec<f32>)>,
}

impl Stretching {
    pub fn new() -> Arc<std::sync::Mutex<Stretching>> {
        Arc::new(std::sync::Mutex::new(Stretching { stretch: None, next: i64::MIN, made: 0, start: 0, last: None }))
    }
}

/// A piece's gain at timeline sample n (playback works it out from keyframes).
pub type GainAt = Arc<dyn Fn(i64) -> f32 + Send + Sync>;

impl AudioPiece {
    pub fn new(file: Arc<AudioFile>, track: usize, at: i64, len: i64, source_in: i64) -> AudioPiece {
        AudioPiece { file, track, at, len, source_in, fade_in: None, fade_out: None, gain: None, level: 1.0, rate: (1, 1), pitch_kept: None, map: None, fx: None }
    }

    /// `len` file samples, the stretcher's input from input index `i` on (0 is the file
    /// sample at `source_in`; a piece played backwards reads the file the other way).
    fn input(&self, i: i64, len: usize, scratch: &mut Vec<u8>) -> std::io::Result<Vec<f32>> {
        let mut v = vec![0f32; len];
        if self.rate.0 >= 0 {
            self.file.read(self.track, self.source_in + i, &mut v, scratch)?;
        } else {
            self.file.read(self.track, self.source_in - i - len as i64 + 1, &mut v, scratch)?;
            v.reverse();
        }
        Ok(v)
    }

    /// The stretcher's input index (file samples from `source_in`) that `u` timeline
    /// samples into the piece reach: at the rate's size, or along a variable speed's map.
    fn taken(&self, u: i64) -> i64 {
        match &self.map {
            Some(m) => m.at(u).floor() as i64,
            None => (u as i128 * self.rate.0.unsigned_abs() as i128 / self.rate.1.max(1) as i128) as i64,
        }
    }

    /// The speed at `u` timeline samples into the piece, as a times (the stretcher's
    /// ratio where it starts; along a map, from the next 100 ms of it).
    fn speed_at(&self, u: i64) -> f64 {
        match &self.map {
            Some(m) => ((m.at(u + 4800) - m.at(u)) / 4800.0).abs().max(1e-3),
            None => self.rate.0.unsigned_abs() as f64 / self.rate.1.max(1) as f64,
        }
    }

    /// Timeline samples `[a, a + out.len())` (a within it) time stretched, the pitch kept:
    /// each block given the input its stretch of the timeline takes (along a variable
    /// speed, as much as the ramp covers then), the stretcher following the ratio.
    fn read_stretched(&self, state: &std::sync::Mutex<Stretching>, a: i64, out: &mut [f32], scratch: &mut Vec<u8>) -> std::io::Result<()> {
        let mut st = state.lock().unwrap_or_else(|e| e.into_inner());
        let u = a - self.at;
        if let Some((at, v)) = &st.last
            && *at == u
            && v.len() == out.len()
        {
            out.copy_from_slice(v);
            return Ok(());
        }
        if st.stretch.is_none() || st.next != u {
            // Started again at u: the stretcher given the file from where u falls on (its
            // input latency of it), then its output latency made and let go, so what it
            // makes next is u's.
            let s = st.stretch.get_or_insert_with(|| signalsmith_stretch::Stretch::preset_default(1, 48_000));
            s.reset();
            let r = self.speed_at(u);
            let p = self.taken(u);
            let lin = s.input_latency();
            s.seek(self.input(p, lin, scratch)?, r);
            let lout = s.output_latency() as i64;
            let need = (self.taken(u + lout) - p) as usize;
            let mut pre = vec![0f32; lout as usize];
            let feed = self.input(p + lin as i64, need, scratch)?;
            s.process(feed, &mut pre);
            st.start = u;
            st.made = lout;
            st.next = u;
        }
        // In: from where the input so far ends; out: these samples.
        let (from, made) = (st.start, st.made);
        let lin = st.stretch.as_ref().map_or(0, |s| s.input_latency()) as i64;
        let p0 = self.taken(from);
        let i0 = self.taken(from + made) - p0;
        let i1 = self.taken(from + made + out.len() as i64) - p0;
        let feed = self.input(p0 + lin + i0, (i1 - i0) as usize, scratch)?;
        if let Some(s) = st.stretch.as_mut() {
            s.process(feed, &mut *out);
        }
        st.made += out.len() as i64;
        st.next = u + out.len() as i64;
        st.last = Some((u, out.to_vec()));
        Ok(())
    }

    /// The file samples after `source_in` that `t` timeline samples into the piece take:
    /// (whole samples, the fraction of the next) at its rate.
    fn source_offset(&self, t: i64) -> (i64, f32) {
        let (num, den) = (self.rate.0 as i128, self.rate.1.max(1) as i128);
        let x = t as i128 * num;
        (x.div_euclid(den) as i64, (x.rem_euclid(den) as f64 / den as f64) as f32)
    }

    /// The file sample heard `t` timeline samples into the piece (its whole part).
    pub fn file_sample(&self, t: i64) -> i64 {
        self.source_in + self.source_offset(t).0
    }

    /// The file samples it uses, [low, high).
    pub fn source_span(&self) -> (i64, i64) {
        if let Some(m) = &self.map {
            let (a, b) = (m.at(0), m.at((self.len - 1).max(0)));
            return (self.source_in + a.min(b).floor() as i64, self.source_in + a.max(b).ceil() as i64 + 1);
        }
        if self.rate == (1, 1) {
            return (self.source_in, self.source_in + self.len);
        }
        let (a, b) = (self.source_offset(0).0, self.source_offset((self.len - 1).max(0)).0);
        (self.source_in + a.min(b), self.source_in + a.max(b) + 1)
    }

    /// Its timeline samples `[a, a + out.len())` (a within it), at its rate: as recorded,
    /// or each sample made between the two file samples either side of where it falls
    /// (straight-line, enough for varispeed's sound; a time stretch keeping the pitch
    /// is step 3 of the speed spec).
    pub fn read_at(&self, a: i64, out: &mut [f32], scratch: &mut Vec<u8>) -> std::io::Result<()> {
        let Some(fx) = &self.fx else { return self.read_plain(a, out, scratch) };
        let mut buf = vec![vec![0.0; out.len()]];
        fx.process(a, out.len(), &mut buf, &mut |at, b| self.read_plain(at, &mut b[0], scratch))?;
        out.copy_from_slice(&buf[0]);
        Ok(())
    }

    /// `read_at` without its clip's inserts.
    pub fn read_plain(&self, a: i64, out: &mut [f32], scratch: &mut Vec<u8>) -> std::io::Result<()> {
        if let (Some(state), Some(_)) = (&self.pitch_kept, &self.map) {
            if out.is_empty() {
                return Ok(());
            }
            return self.read_stretched(state, a, out, scratch);
        }
        if let Some(m) = &self.map {
            if out.is_empty() {
                return Ok(());
            }
            let xs: Vec<f64> = (0..out.len() as i64).map(|k| m.at(a + k - self.at)).collect();
            let lo = self.source_in + xs.iter().cloned().fold(f64::INFINITY, f64::min).floor() as i64;
            let hi = self.source_in + xs.iter().cloned().fold(f64::NEG_INFINITY, f64::max).ceil() as i64 + 2;
            let mut buf = vec![0f32; (hi - lo).max(1) as usize];
            self.file.read(self.track, lo, &mut buf, scratch)?;
            for (o, x) in out.iter_mut().zip(xs) {
                let p = self.source_in as f64 + x - lo as f64;
                let i = p.floor().max(0.0) as usize;
                let frac = (p - p.floor()) as f32;
                *o = buf.get(i).copied().unwrap_or(0.0) * (1.0 - frac) + buf.get(i + 1).copied().unwrap_or(0.0) * frac;
            }
            return Ok(());
        }
        if self.rate == (1, 1) {
            return self.file.read(self.track, self.source_in + a - self.at, out, scratch);
        }
        if self.rate.0 == 0 || out.is_empty() {
            out.fill(0.0);
            return Ok(());
        }
        if let Some(state) = &self.pitch_kept {
            return self.read_stretched(state, a, out, scratch);
        }
        let n = out.len() as i64;
        let (u0, u1) = (self.source_offset(a - self.at).0, self.source_offset(a + n - 1 - self.at).0);
        let lo = self.source_in + u0.min(u1);
        let hi = self.source_in + u0.max(u1) + 2;
        let mut buf = vec![0f32; (hi - lo) as usize];
        self.file.read(self.track, lo, &mut buf, scratch)?;
        for (k, o) in out.iter_mut().enumerate() {
            let (whole, frac) = self.source_offset(a + k as i64 - self.at);
            let i = (self.source_in + whole - lo) as usize;
            *o = buf[i] * (1.0 - frac) + buf.get(i + 1).copied().unwrap_or(0.0) * frac;
        }
        Ok(())
    }
}

/// A dissolve's side: `len` samples, weighted by `curve` at each sample's center, so the
/// incoming and outgoing sides over the same samples are the curve's pair exactly.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct Fade {
    pub len: i64,
    pub curve: Curve,
}

#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub enum Curve {
    /// sin up, cos down: the power is the same all through.
    #[default]
    EqualPower,
    /// Straight lines summing to one.
    Linear,
}

impl Curve {
    /// The incoming and outgoing gains at sample `k` of a dissolve `len` long.
    pub fn gains(self, k: i64, len: i64) -> (f32, f32) {
        let x = ((k as f64 + 0.5) / len as f64).clamp(0.0, 1.0);
        match self {
            Curve::EqualPower => {
                let (s, c) = (x * std::f64::consts::FRAC_PI_2).sin_cos();
                (s as f32, c as f32)
            }
            Curve::Linear => (x as f32, (1.0 - x) as f32),
        }
    }
}

/// The longest join fade, in samples (100 ms).
pub const MAX_FADE: i64 = 4800;

/// One engine track's source: pieces in time order, overlapping only where a dissolve
/// joins them (the outgoing one's `fade_out` over the incoming one's `fade_in`). Gaps
/// are silence.
///
/// Each edge where a piece cuts into its material (not where the file itself starts or
/// ends) gets a raised-cosine fade `fade` samples long, centered on the edge and reaching
/// into the material beyond it. Where two pieces meet, one's fade out and the other's
/// fade in sum to exactly one: a crossfade that keeps every length and sync point, takes
/// the step out of the waveform that would tick, and leaves a join between continuous
/// material unchanged. Next to a gap it is a fade in or out.
#[derive(Clone, Default)]
pub struct TrackSource {
    pub pieces: Vec<AudioPiece>,
    /// Join fade length in samples; 0 for straight cuts.
    pub fade: i64,
    /// In place of pieces: channel n of a track's mix through its inserts.
    pub mix: Option<(Arc<crate::graph::Mixdown>, usize)>,
    /// In place of pieces: channel n of a sequence's mix through its buses.
    pub graph: Option<(Arc<crate::graph::MixGraph>, usize)>,
}

impl TrackSource {
    /// A whole audio track of a file with its first sample at timeline sample `at`.
    pub fn file(file: Arc<AudioFile>, track: usize, at: i64) -> TrackSource {
        let len = file.tracks[track].samples as i64;
        TrackSource { pieces: vec![AudioPiece::new(file, track, at, len, 0)], fade: 0, mix: None, graph: None }
    }

    /// The sample after the last piece.
    pub fn end(&self) -> i64 {
        if let Some((m, _)) = &self.mix {
            return m.end();
        }
        if let Some((g, _)) = &self.graph {
            return g.end();
        }
        self.pieces.last().map(|p| p.at + p.len).unwrap_or(0)
    }

    /// Timeline samples `[from, from + out.len())`.
    pub fn read(&self, from: i64, out: &mut [f32], scratch: &mut Vec<u8>) -> std::io::Result<()> {
        if let Some((m, ch)) = &self.mix {
            return m.read(*ch, from, out);
        }
        if let Some((g, ch)) = &self.graph {
            return g.read(*ch, from, out, scratch);
        }
        out.fill(0.0);
        let to = from + out.len() as i64;
        let h = self.fade.clamp(0, MAX_FADE) / 2;
        let first = self.pieces.partition_point(|p| p.at + p.len + h <= from);
        let mut edge = [0f32; MAX_FADE as usize];
        // Two passes: every piece's flat middle first, then the edges added. In one pass a
        // piece starting at its file's first sample (no fade in) read its middle over the
        // fade-out tail the piece before had just added: a step at that cut.
        for (p, flats) in [true, false].into_iter().flat_map(|flats| self.pieces[first..].iter().take_while(|p| p.at - h < to).map(move |p| (p, flats))) {
            let end = p.at + p.len;
            // Join fades only where the piece cuts into material, not at the file's own
            // edges, nor where a dissolve takes the edge instead.
            let (s_lo, s_hi) = p.source_span();
            let hin = if s_lo > 0 && p.fade_in.is_none() { h } else { 0 };
            let hout = if s_hi < p.file.tracks[p.track].samples as i64 && p.fade_out.is_none() { h } else { 0 };
            // A join fade is sin² up over [at - hin, at + hin), cos² down over [end - hout,
            // end + hout), taken at sample centers so a fade in and a fade out sum to
            // exactly one. A dissolve's side is its curve over the piece's own first or
            // last samples.
            let ramp = |x: f64| (x.clamp(0.0, 1.0) * std::f64::consts::FRAC_PI_2).sin().powi(2) as f32;
            let gain = |t: i64| {
                let gin = match p.fade_in {
                    Some(f) if t < p.at + f.len => f.curve.gains(t - p.at, f.len).0,
                    Some(_) => 1.0,
                    None if hin > 0 => ramp((t - (p.at - hin)) as f64 / (2 * hin) as f64 + 0.5 / (2 * hin) as f64),
                    None => 1.0,
                };
                let gout = match p.fade_out {
                    Some(f) if t >= end - f.len => f.curve.gains(t - (end - f.len), f.len).1,
                    Some(_) => 1.0,
                    None if hout > 0 => ramp(((end + hout) - t) as f64 / (2 * hout) as f64 - 0.5 / (2 * hout) as f64),
                    None => 1.0,
                };
                gin * gout
            };
            // The flat middle is read straight in; the edges, weighted, are added.
            let (start, stop) = (p.at - hin, end + hout);
            let m0 = (p.at + p.fade_in.map(|f| f.len).unwrap_or(hin)).min(stop);
            let m1 = (end - p.fade_out.map(|f| f.len).unwrap_or(hout)).max(m0);
            for (a, b, flat) in [(start, m0, false), (m0, m1, true), (m1, stop, false)] {
                let (a, b) = (a.max(from), b.min(to));
                if a >= b || flat != flats {
                    continue;
                }
                if flat {
                    let dst = &mut out[(a - from) as usize..(b - from) as usize];
                    p.read_at(a, dst, scratch)?;
                    if let Some(g) = &p.gain {
                        for (k, o) in dst.iter_mut().enumerate() {
                            *o *= g(a + k as i64) * p.level;
                        }
                    } else if p.level != 1.0 {
                        for o in dst.iter_mut() {
                            *o *= p.level;
                        }
                    }
                    continue;
                }
                // A dissolve's edge may be longer than the scratch: a block at a time.
                let mut c = a;
                while c < b {
                    let n = (b - c).min(MAX_FADE);
                    let buf = &mut edge[..n as usize];
                    p.read_at(c, buf, scratch)?;
                    let dst = &mut out[(c - from) as usize..(c - from + n) as usize];
                    for (k, (o, v)) in dst.iter_mut().zip(buf.iter()).enumerate() {
                        let t = c + k as i64;
                        *o += v * gain(t) * p.gain.as_ref().map_or(1.0, |g| g(t)) * p.level;
                    }
                    c += n;
                }
            }
        }
        Ok(())
    }

    /// The file the read error came from, for reporting.
    pub fn describe(&self) -> String {
        self.pieces.first().map(|p| p.file.path.display().to_string()).unwrap_or_default()
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::process::Command;

    #[test]
    fn generated_sound_is_made_as_it_is_read() {
        for g in [Gen::Tone { hz: 1000.0, dbfs: -20.0 }, Gen::Pop { hz: 1000.0, dbfs: -20.0, at: 480, len: 2000 }, Gen::Silence] {
            assert_eq!(Gen::parse(&g.key()), Some(g), "its key names it: {}", g.key());
        }
        assert_eq!(Gen::parse("editbrain:sound:noise"), None);
        let tone = AudioFile::generated(&Gen::Tone { hz: 1000.0, dbfs: -20.0 }.key()).unwrap();
        let mut out = vec![0f32; 48];
        tone.read(0, 0, &mut out, &mut Vec::new()).unwrap();
        let peak = out.iter().fold(0f32, |m, v| m.max(v.abs()));
        assert!((peak - 0.1).abs() < 1e-4, "a 1 kHz tone at -20 dBFS peaks at 0.1 ({peak})");
        assert!(out[0].abs() < 1e-6 && (out[12] - 0.1).abs() < 1e-4, "its phase from sample 0: a sine");
        let pop = AudioFile::generated(&Gen::Pop { hz: 1000.0, dbfs: -20.0, at: 480, len: 2000 }.key()).unwrap();
        let mut out = vec![0f32; 4000];
        pop.read(0, 0, &mut out, &mut Vec::new()).unwrap();
        let loud: Vec<usize> = out.iter().enumerate().filter(|(_, v)| v.abs() > 1e-3).map(|(i, _)| i).collect();
        assert!(*loud.first().unwrap() >= 480 && *loud.last().unwrap() < 2480, "a pop only over its samples");
        assert_eq!(pop.generated.unwrap().range(0, 480), Some((0.0, 0.0)));
        assert!(pop.generated.unwrap().range(400, 500).unwrap().1 > 0.09);
    }

    #[test]
    fn a_fade_out_tail_is_kept_under_a_piece_from_its_files_start() {
        // A piece cut out of a tone, then one starting at its file's first sample (no
        // fade in there): the first's tail still fades out under the second.
        let tone = Arc::new(AudioFile::generated(&Gen::Tone { hz: 1000.0, dbfs: -20.0 }.key()).unwrap());
        let (a, b) = (AudioPiece::new(tone.clone(), 0, 0, 1000, 107), AudioPiece::new(tone.clone(), 0, 1000, 1000, 0));
        let src = TrackSource { pieces: vec![a, b], fade: 64, mix: None, graph: None };
        let mut out = vec![0f32; 2000];
        src.read(0, &mut out, &mut Vec::new()).unwrap();
        let file = |n: i64| {
            let mut v = [0f32];
            tone.read(0, n, &mut v, &mut Vec::new()).unwrap();
            v[0]
        };
        let mut tail = 0f32;
        for k in 0..32i64 {
            let g = (((32 - k) as f64 / 64.0 - 0.5 / 64.0) * std::f64::consts::FRAC_PI_2).sin().powi(2) as f32;
            let want = file(k) + file(107 + 1000 + k) * g;
            assert!((out[(1000 + k) as usize] - want).abs() < 1e-6, "sample {k} past the cut: {} for {want}", out[(1000 + k) as usize]);
            tail = tail.max((file(107 + 1000 + k) * g).abs());
        }
        assert!(tail > 0.01, "the tail is something to hear");
        assert_eq!(out[1032], file(32), "past the tail, the second piece alone");
        // Read in blocks that split the tail, the same.
        let mut blocks = vec![0f32; 2000];
        for (i, c) in blocks.chunks_mut(17).enumerate() {
            src.read(i as i64 * 17, c, &mut Vec::new()).unwrap();
        }
        assert_eq!(out, blocks);
    }

    /// One second of 24-bit PCM in a MOV, two tracks: a ramp and its negative.
    fn fixture(test: &str) -> Option<PathBuf> {
        let dir = std::env::temp_dir().join(format!("editbrain-audio-test-{}-{test}", std::process::id()));
        std::fs::create_dir_all(&dir).ok()?;
        let path = dir.join("ramp.mov");
        let ok = Command::new("ffmpeg")
            .args(["-v", "error", "-y"])
            .args(["-f", "lavfi", "-i", "aevalsrc=(mod(n\\,8388608)-4194304)/8388608:s=48000:c=mono"])
            .args(["-f", "lavfi", "-i", "aevalsrc=-(mod(n\\,8388608)-4194304)/8388608:s=48000:c=mono"])
            .args(["-t", "1", "-map", "0:a", "-map", "1:a", "-c:a", "pcm_s24le", "-f", "mov"])
            .arg(&path)
            .status()
            .map(|s| s.success())
            .unwrap_or(false);
        ok.then_some(path)
    }

    fn expect(n: i64) -> f32 {
        ((n.rem_euclid(1 << 23) - (1 << 22)) as f32) / (1 << 23) as f32
    }

    #[test]
    fn reads_pcm_through_the_chunk_index() {
        let Some(path) = fixture("chunks") else {
            eprintln!("ffmpeg not available, skipping");
            return;
        };
        let f = AudioFile::open(&path).unwrap();
        assert_eq!(f.tracks.len(), 2);
        assert_eq!(f.tracks[0].samples, 48_000);
        let mut scratch = Vec::new();
        // Across chunk boundaries (1024 samples per chunk), both tracks.
        let mut out = vec![0.0f32; 3000];
        f.read(0, 1000, &mut out, &mut scratch).unwrap();
        assert!(out.iter().enumerate().all(|(i, &v)| v == expect(1000 + i as i64)));
        f.read(1, 1000, &mut out, &mut scratch).unwrap();
        assert!(out.iter().enumerate().all(|(i, &v)| v == -expect(1000 + i as i64)));
        // Before the start and past the end is silence; the edges are exact.
        let mut out = vec![1.0f32; 10];
        f.read(0, -5, &mut out, &mut scratch).unwrap();
        assert_eq!(&out[..5], &[0.0; 5]);
        assert_eq!(out[5], expect(0));
        f.read(0, 47_995, &mut out, &mut scratch).unwrap();
        assert_eq!(out[4], expect(47_999));
        assert_eq!(&out[5..], &[0.0; 5]);
        let _ = std::fs::remove_dir_all(path.parent().unwrap());
    }

    #[test]
    fn a_track_of_pieces_reads_each_piece_and_silence_between() {
        let Some(path) = fixture("pieces") else {
            eprintln!("ffmpeg not available, skipping");
            return;
        };
        let file = Arc::new(AudioFile::open(&path).unwrap());
        let piece = |at, len, source_in, track| AudioPiece::new(file.clone(), track, at, len, source_in);
        // 100 samples of track 0 from 5000, a 50-sample gap, then 100 of track 1 from 20000.
        let t = TrackSource { pieces: vec![piece(1000, 100, 5000, 0), piece(1150, 100, 20_000, 1)], fade: 0, mix: None, graph: None };
        let mut out = vec![1.0f32; 400];
        t.read(950, &mut out, &mut Vec::new()).unwrap();
        for (i, &v) in out.iter().enumerate() {
            let at = 950 + i as i64;
            let want = match at {
                1000..1100 => expect(5000 + at - 1000),
                1150..1250 => -expect(20_000 + at - 1150),
                _ => 0.0,
            };
            assert_eq!(v, want, "timeline sample {at}");
        }
        assert_eq!(t.end(), 1250);
        let _ = std::fs::remove_dir_all(path.parent().unwrap());
    }

    /// Zero crossings going up in `v`: one each cycle of a sine.
    fn cycles(v: &[f32]) -> usize {
        v.windows(2).filter(|w| w[0] < 0.0 && w[1] >= 0.0).count()
    }

    #[test]
    fn varispeed_halves_the_pitch_and_backwards_reads_backwards() {
        let file = Arc::new(AudioFile::generated(&Gen::Tone { hz: 1000.0, dbfs: -20.0 }.key()).unwrap());
        let n = 48_000usize;
        let read = |p: AudioPiece| {
            let t = TrackSource { pieces: vec![p], fade: 0, mix: None, graph: None };
            let mut out = vec![0f32; n];
            t.read(0, &mut out, &mut Vec::new()).unwrap();
            out
        };
        let plain = read(AudioPiece::new(file.clone(), 0, 0, n as i64, 0));
        assert!((cycles(&plain) as i64 - 1000).abs() <= 1);
        // At 50% a second of timeline plays half a second of the file: 500 Hz.
        let half = read(AudioPiece { rate: (1, 2), ..AudioPiece::new(file.clone(), 0, 0, n as i64, 0) });
        assert!((cycles(&half) as i64 - 500).abs() <= 1, "{} cycles", cycles(&half));
        // Its samples fall halfway between the file's every other time.
        let mut f2 = vec![0f32; 4];
        file.read(0, 0, &mut f2, &mut Vec::new()).unwrap();
        assert_eq!(half[0], f2[0]);
        assert!((half[1] - (f2[0] + f2[1]) / 2.0).abs() < 1e-6);
        assert_eq!(half[2], f2[1]);
        // At 200%: 2000 Hz.
        let twice = read(AudioPiece { rate: (2, 1), ..AudioPiece::new(file.clone(), 0, 0, n as i64, 0) });
        assert!((cycles(&twice) as i64 - 2000).abs() <= 1);
        // Backwards from file sample 47_999: the file's second read the other way.
        let back = read(AudioPiece { rate: (-1, 1), ..AudioPiece::new(file.clone(), 0, 0, n as i64, n as i64 - 1) });
        let mut fwd = vec![0f32; n];
        file.read(0, 0, &mut fwd, &mut Vec::new()).unwrap();
        fwd.reverse();
        assert_eq!(back, fwd);
        // A freeze is silent.
        let held = read(AudioPiece { rate: (0, 1), ..AudioPiece::new(file.clone(), 0, 0, n as i64, 100) });
        assert!(held.iter().all(|v| *v == 0.0));
        assert_eq!(AudioPiece { rate: (-1, 1), ..AudioPiece::new(file.clone(), 0, 0, 100, 199) }.source_span(), (100, 200));
    }

    #[test]
    fn pitch_kept_keeps_the_pitch_and_streams_block_after_block() {
        let file = Arc::new(AudioFile::generated(&Gen::Tone { hz: 1000.0, dbfs: -20.0 }.key()).unwrap());
        let n = 48_000usize;
        let piece = AudioPiece { rate: (1, 2), pitch_kept: Some(Stretching::new()), ..AudioPiece::new(file.clone(), 0, 0, 4 * n as i64, 0) };
        let t = TrackSource { pieces: vec![piece], fade: 0, mix: None, graph: None };
        // A second read block after block, as playback reads: a 1 kHz tone at 50% stays
        // 1 kHz (varispeed would make it 500 Hz).
        let mut out = vec![0f32; n];
        for (k, block) in out.chunks_mut(1024).enumerate() {
            t.read((k * 1024) as i64, block, &mut Vec::new()).unwrap();
        }
        let c = cycles(&out[4800..]) as f64 / ((n - 4800) as f64 / 48_000.0);
        assert!((c - 1000.0).abs() < 15.0, "{c} Hz");
        let peak = out[4800..].iter().fold(0f32, |m, v| m.max(v.abs()));
        assert!((peak - 0.1).abs() < 0.03, "level kept: {peak}");
        // A jump: read from 2 s on, its first block already a 1 kHz tone at its level.
        let mut later = vec![0f32; 4800];
        t.read(96_000, &mut later, &mut Vec::new()).unwrap();
        let c = cycles(&later) as f64 / 0.1;
        assert!((c - 1000.0).abs() < 25.0, "after a jump: {c} Hz");
        // The same block read again (each side of a pan) is the same samples.
        let mut again = vec![0f32; 4800];
        t.read(96_000, &mut again, &mut Vec::new()).unwrap();
        assert_eq!(later, again);
    }

    #[test]
    fn pitch_kept_follows_a_ramp_keeping_the_pitch() {
        // From 100% down to 50% over the first second, then 50%: where each timeline
        // sample falls in the file (the speed's integral).
        struct Fall;
        impl SourceMap for Fall {
            fn at(&self, u: i64) -> f64 {
                let (u, n) = (u as f64, 48_000.0);
                if u < n { u - 0.25 * u * u / n } else { 0.75 * n + 0.5 * (u - n) }
            }
        }
        let file = Arc::new(AudioFile::generated(&Gen::Tone { hz: 1000.0, dbfs: -20.0 }.key()).unwrap());
        let n = 48_000usize;
        let piece = AudioPiece { pitch_kept: Some(Stretching::new()), map: Some(Arc::new(Fall)), ..AudioPiece::new(file.clone(), 0, 0, 3 * n as i64, 0) };
        let t = TrackSource { pieces: vec![piece.clone()], fade: 0, mix: None, graph: None };
        let mut out = vec![0f32; 2 * n];
        for (k, block) in out.chunks_mut(1024).enumerate() {
            t.read((k * 1024) as i64, block, &mut Vec::new()).unwrap();
        }
        // 1 kHz all through, falling speed and all (varispeed would fall to 500 Hz).
        for (from, to) in [(4800, 24_000), (24_000, 48_000), (52_800, 96_000)] {
            let c = cycles(&out[from..to]) as f64 / ((to - from) as f64 / 48_000.0);
            assert!((c - 1000.0).abs() < 20.0, "{c} Hz over {from}..{to}");
        }
        let peak = out[4800..].iter().fold(0f32, |m, v| m.max(v.abs()));
        assert!((peak - 0.1).abs() < 0.03, "level kept: {peak}");
        // As varispeed (no pitch kept) the same ramp ends an octave down.
        let vari = TrackSource { pieces: vec![AudioPiece { pitch_kept: None, ..piece }], fade: 0, mix: None, graph: None };
        let mut v = vec![0f32; 2 * n];
        vari.read(0, &mut v, &mut Vec::new()).unwrap();
        let c = cycles(&v[52_800..96_000]) as f64 / (43_200.0 / 48_000.0);
        assert!((c - 500.0).abs() < 15.0, "varispeed at 50%: {c} Hz");
    }

    #[test]
    fn join_fades_cross_and_keep_continuous_material_exact() {
        let Some(path) = fixture("fades") else {
            eprintln!("ffmpeg not available, skipping");
            return;
        };
        let file = Arc::new(AudioFile::open(&path).unwrap());
        let piece = |at, len, source_in, track| AudioPiece::new(file.clone(), track, at, len, source_in);
        let read = |t: &TrackSource, from: i64, n: usize| {
            let mut out = vec![0f32; n];
            t.read(from, &mut out, &mut Vec::new()).unwrap();
            out
        };
        // Track 0 sits near -0.5 and track 1 near +0.5: a straight cut from one to the
        // other steps by about 1.
        let cut = TrackSource { pieces: vec![piece(1000, 2000, 1000, 0), piece(3000, 2000, 30_000, 1)], fade: 144, mix: None, graph: None };
        let straight = TrackSource { fade: 0, ..cut.clone() };
        let step = |v: &[f32]| v.windows(2).map(|w| (w[1] - w[0]).abs()).fold(0f32, f32::max);
        let (s, f) = (read(&straight, 2900, 200), read(&cut, 2900, 200));
        assert!(step(&s) > 0.5, "the straight cut should step: {}", step(&s));
        assert!(step(&f) < 0.05, "the faded join should not: {}", step(&f));
        // Away from the join, untouched.
        assert_eq!(read(&cut, 2000, 100), read(&straight, 2000, 100));
        // Splitting continuous material and fading the join changes nothing.
        let whole = TrackSource { pieces: vec![piece(1000, 4000, 1000, 0)], fade: 144, mix: None, graph: None };
        let split = TrackSource { pieces: vec![piece(1000, 2000, 1000, 0), piece(3000, 2000, 3000, 0)], fade: 144, mix: None, graph: None };
        let (w, sp) = (read(&whole, 2800, 400), read(&split, 2800, 400));
        assert!(w.iter().zip(&sp).all(|(a, b)| (a - b).abs() < 1e-6), "a split should be seamless");
        // A piece starting at the file's own first sample gets no fade in.
        let from_start = TrackSource { pieces: vec![piece(500, 1000, 0, 0)], fade: 144, mix: None, graph: None };
        assert_eq!(read(&from_start, 500, 10), read(&TrackSource { fade: 0, ..from_start.clone() }, 500, 10));
        // A join split between two tracks (mixed apart, panned differently) is the same
        // crossfade: the two halves sum to the join made on one track.
        let (a, b) = (TrackSource { pieces: vec![cut.pieces[0].clone()], fade: 144, mix: None, graph: None }, TrackSource { pieces: vec![cut.pieces[1].clone()], fade: 144, mix: None, graph: None });
        let (ra, rb, whole) = (read(&a, 2800, 400), read(&b, 2800, 400), read(&cut, 2800, 400));
        let worst = ra.iter().zip(&rb).zip(&whole).map(|((x, y), w)| (x + y - w).abs()).fold(0f32, f32::max);
        assert!(worst < 1e-6, "split join differs by {worst}");
        let _ = std::fs::remove_dir_all(path.parent().unwrap());
    }

    #[test]
    fn a_dissolve_weights_its_two_sides_by_its_curve() {
        let Some(path) = fixture("dissolve") else {
            eprintln!("ffmpeg not available, skipping");
            return;
        };
        let file = Arc::new(AudioFile::open(&path).unwrap());
        let (f0, f1) = (AudioFile::open(&path).unwrap(), AudioFile::open(&path).unwrap());
        let mut scratch = Vec::new();
        // A dissolve of 9000 samples (longer than a join fade's scratch) from 4000: the
        // outgoing track 0 plays on to 13000, the incoming track 1 starts at 4000.
        for curve in [Curve::EqualPower, Curve::Linear] {
            let fade = Some(Fade { len: 9000, curve });
            let out = AudioPiece { fade_out: fade, ..AudioPiece::new(file.clone(), 0, 1000, 12_000, 2000) };
            let inc = AudioPiece { fade_in: fade, ..AudioPiece::new(file.clone(), 1, 4000, 20_000, 10_000) };
            let t = TrackSource { pieces: vec![out, inc], fade: 144, mix: None, graph: None };
            let mut got = vec![0f32; 12_000];
            t.read(2000, &mut got, &mut scratch).unwrap();
            let (mut a, mut b) = (vec![0f32; 12_000], vec![0f32; 12_000]);
            f0.read(0, 3000, &mut a, &mut scratch).unwrap();
            f1.read(1, 8000, &mut b, &mut scratch).unwrap();
            let mut worst = 0f32;
            for (i, &g) in got.iter().enumerate() {
                let at = 2000 + i as i64;
                let want = match at {
                    ..4000 => a[i],
                    4000..13_000 => {
                        let (gi, go) = curve.gains(at - 4000, 9000);
                        a[i] * go + b[i] * gi
                    }
                    _ => b[i],
                };
                worst = worst.max((g - want).abs());
            }
            assert!(worst < 1e-6, "{curve:?}: off by {worst}");
            // The curve's own pair: equal power keeps the power, linear the sum.
            let (gi, go) = curve.gains(4500, 9000);
            match curve {
                Curve::EqualPower => assert!((gi * gi + go * go - 1.0).abs() < 1e-6),
                Curve::Linear => assert!((gi + go - 1.0).abs() < 1e-6),
            }
        }
        let _ = std::fs::remove_dir_all(path.parent().unwrap());
    }
}
