//! Streaming sample-rate conversion for playback, when the output device runs at another rate
//! than the sequence (a 44.1 kHz device playing a 48 kHz sequence).
//!
//! Every output sample's source position comes from its absolute output frame, as an exact
//! rational (`frame × from / to`), and is linearly interpolated, so the output is identical however
//! the stream is cut into blocks: no phase jump at block boundaries. Source frames are pulled in
//! contiguous, non-overlapping spans, so whatever produces them (the mixer, with its effect state)
//! sees one continuous stream. Output lags the source by one source sample (≈21 µs at 48 kHz),
//! which is what lets each block interpolate without reading ahead.
//!
//! [`SincResampler`] is the one the audio engine plays through on such a device: a long
//! windowed-sinc filter, so nothing folds back, and nothing allocated once made.

/// Converts a planar stream from `from` Hz to `to` Hz, block by block.
#[derive(Debug, Clone)]
pub struct StreamResampler {
    from: u32,
    to: u32,
    /// Source frames `[held_start, held_start + held[c].len())` kept from the last pull.
    held_start: i64,
    held: Vec<Vec<f32>>,
    /// The output frame the next block is expected to start at (contiguous playback).
    next_out: Option<i64>,
}

/// Maximum source frames fetched in a single resampler pull.
pub const MAX_RESAMPLE_SOURCE_SPAN: usize = 384_000 * 10;

impl StreamResampler {
    /// Rates of zero are treated as 1 Hz rather than dividing by zero.
    pub fn new(from: u32, to: u32) -> Self {
        Self { from: from.max(1), to: to.max(1), held_start: 0, held: Vec::new(), next_out: None }
    }

    pub fn rates(&self) -> (u32, u32) {
        (self.from, self.to)
    }

    /// The source frame whose sample lands at (or just before) output frame `out`.
    fn source_index(&self, out: i64) -> (i64, f32) {
        let p = out as i128 * self.from as i128;
        let to = self.to as i128;
        (p.div_euclid(to) as i64, (p.rem_euclid(to) as f64 / to as f64) as f32)
    }

    /// Output frames `[out, out + n)`, planar. `pull(start, frames)` returns source frames
    /// `[start, start + frames)`, planar (missing samples read as silence). A block that does not
    /// continue the previous one (a seek) starts the stream afresh.
    pub fn process(&mut self, out: i64, n: usize, mut pull: impl FnMut(i64, usize) -> Vec<Vec<f32>>) -> Vec<Vec<f32>> {
        if n == 0 {
            return vec![Vec::new(); self.held.len().max(1)];
        }
        let (first, _) = self.source_index(out);
        let (last, _) = self.source_index(out.saturating_add(n as i64 - 1));
        // interpolation reads source frames first - 1 ..= last
        if self.next_out != Some(out) || self.held.is_empty() {
            self.held_start = first - 1;
            self.held.clear();
        }
        let held_end = self.held_start + self.held.first().map_or(0, Vec::len) as i64;
        if last + 1 > held_end {
            let want = ((last + 1 - held_end) as usize).min(MAX_RESAMPLE_SOURCE_SPAN);
            let got = pull(held_end, want);
            if self.held.is_empty() {
                self.held = vec![Vec::new(); got.len().max(1)];
            }
            for (c, h) in self.held.iter_mut().enumerate() {
                let src = got.get(c).map(Vec::as_slice).unwrap_or_default();
                h.extend((0..want).map(|i| src.get(i).copied().unwrap_or(0.0)));
            }
        }
        let mut dst = vec![vec![0.0f32; n]; self.held.len()];
        for (i, frame) in (out..).take(n).enumerate() {
            let (s, frac) = self.source_index(frame);
            // held starts at first - 1, so the earlier frame is always held
            let k = usize::try_from(s - self.held_start).unwrap_or(0);
            for (d, h) in dst.iter_mut().zip(&self.held) {
                let a = k.checked_sub(1).and_then(|j| h.get(j)).copied().unwrap_or(0.0);
                let b = h.get(k).copied().unwrap_or(0.0);
                if let Some(x) = d.get_mut(i) {
                    *x = a + (b - a) * frac;
                }
            }
        }
        // keep what the next block can still read: from its first frame - 1 on
        let (next_first, _) = self.source_index(out.saturating_add(n as i64));
        let drop = (next_first - 1 - self.held_start).clamp(0, self.held.first().map_or(0, Vec::len) as i64) as usize;
        for h in &mut self.held {
            h.drain(..drop);
        }
        self.held_start += drop as i64;
        self.next_out = Some(out.saturating_add(n as i64));
        dst
    }
}

/// Kaiser-windowed sinc conversion of an interleaved stream from `from` Hz to `to` Hz, for an
/// output device that doesn't run at the engine's rate: the engine mixes at its own rate into
/// [`SincResampler::append`]'s room and the device's buffer is filled from
/// [`SincResampler::produce`]. Nothing is allocated after [`SincResampler::new`], so both run
/// in the audio callback.
///
/// The filter is [`TAPS`] long (about 90 dB of stopband), cut off below the lower rate's half,
/// so a 48 kHz mix on a 44.1 kHz device is flat to about 20 kHz and nothing above 22.05 kHz
/// folds back. Its coefficients are a table of [`PHASES`] fractional positions, interpolated
/// between. Each output frame's input position is kept as an exact fraction (`from / to` a
/// frame each), so the stream never drifts, however it is cut into blocks. It holds
/// [`TAPS`]` / 2` input frames back (1.3 ms at 48 kHz) to read ahead.
#[derive(Debug, Clone)]
pub struct SincResampler {
    from: u32,
    to: u32,
    channels: usize,
    /// `(PHASES + 1) × TAPS` coefficients: phase `p` is the filter for a position `p / PHASES`
    /// of a frame past an input frame.
    table: Vec<f32>,
    /// Input frames, interleaved; the first `TAPS / 2 - 1` are history (silence at the start).
    buf: Vec<f32>,
    /// Frames in `buf`.
    len: usize,
    /// The input frame at or just before the next output frame's position...
    at: usize,
    /// ...and how far past it, in `to`ths of a frame.
    num: u64,
}

/// The conversion filter's length, in input frames.
pub const TAPS: usize = 128;
/// Fractional positions the filter is tabled at.
pub const PHASES: usize = 256;
const HALF: usize = TAPS / 2;

impl SincResampler {
    /// A resampler from `from` Hz to `to` Hz for `channels` interleaved channels, taking up to
    /// `block` input frames at a time. Rates of zero are taken as 1 Hz.
    pub fn new(from: u32, to: u32, channels: usize, block: usize) -> Self {
        let (from, to, channels) = (from.max(1), to.max(1), channels.max(1));
        // Kaiser's estimate: TAPS long, 90 dB down, the transition this wide (of the input
        // rate); the cutoff sits that half-width below the lower rate's Nyquist.
        let atten = 90.0f64;
        let beta = 0.1102 * (atten - 8.7);
        let width = (atten - 7.95) / (14.36 * TAPS as f64);
        let fc = (0.5 * (to as f64 / from as f64).min(1.0) - width / 2.0).max(0.01);
        let i0b = bessel_i0(beta);
        let mut table = vec![0.0f32; (PHASES + 1) * TAPS];
        for p in 0..=PHASES {
            let f = p as f64 / PHASES as f64;
            let row = &mut table[p * TAPS..(p + 1) * TAPS];
            let mut sum = 0.0f64;
            let mut taps = [0.0f64; TAPS];
            for (m, h) in taps.iter_mut().enumerate() {
                // tap m reads input frame at + m - (HALF - 1), which is t = f - k frames away
                let t = f - (m as f64 - (HALF as f64 - 1.0));
                let x = t / HALF as f64;
                let w = if x.abs() >= 1.0 { 0.0 } else { bessel_i0(beta * (1.0 - x * x).sqrt()) / i0b };
                let a = 2.0 * fc * t;
                let sinc = if a.abs() < 1e-12 { 1.0 } else { (std::f64::consts::PI * a).sin() / (std::f64::consts::PI * a) };
                *h = 2.0 * fc * sinc * w;
                sum += *h;
            }
            // Each phase passes DC at exactly unity.
            for (r, h) in row.iter_mut().zip(taps) {
                *r = (h / sum) as f32;
            }
        }
        let frames = block.max(1) + TAPS + 1;
        Self { from, to, channels, table, buf: vec![0.0; frames * channels], len: HALF - 1, at: HALF - 1, num: 0 }
    }

    pub fn rates(&self) -> (u32, u32) {
        (self.from, self.to)
    }

    /// Input frames taken but not yet past the next output frame: how much later than
    /// written a frame appended now is heard, in input frames (the filter's read-ahead with it).
    pub fn queued(&self) -> usize {
        self.len - self.at
    }

    /// Room for `frames` more input frames (interleaved, to be written over), at most the
    /// `block` it was made for: taken as written. Call it when [`Self::produce`] ran out.
    pub fn append(&mut self, frames: usize) -> &mut [f32] {
        let c = self.channels;
        let frames = frames.min(self.buf.len() / c - self.len);
        let room = &mut self.buf[self.len * c..(self.len + frames) * c];
        self.len += frames;
        room
    }

    /// Output frames into `out` (interleaved) for as long as the input taken lasts; how many.
    pub fn produce(&mut self, out: &mut [f32]) -> usize {
        let c = self.channels;
        let want = out.len() / c;
        let mut n = 0;
        let mut coef = [0.0f32; TAPS];
        while n < want && self.at + HALF < self.len {
            let pos = self.num as f64 * PHASES as f64 / self.to as f64;
            let p = (pos as usize).min(PHASES - 1);
            let w = (pos - p as f64) as f32;
            let (a, b) = (&self.table[p * TAPS..(p + 1) * TAPS], &self.table[(p + 1) * TAPS..(p + 2) * TAPS]);
            for ((k, x), y) in coef.iter_mut().zip(a).zip(b) {
                *k = x + (y - x) * w;
            }
            let first = self.at + 1 - HALF;
            let frame = &mut out[n * c..(n + 1) * c];
            frame.fill(0.0);
            for (m, k) in coef.iter().enumerate() {
                let src = &self.buf[(first + m) * c..(first + m + 1) * c];
                for (o, s) in frame.iter_mut().zip(src) {
                    *o += k * s;
                }
            }
            n += 1;
            self.num += self.from as u64;
            self.at += (self.num / self.to as u64) as usize;
            self.num %= self.to as u64;
        }
        // Drop the input no output frame will read again.
        let drop = (self.at + 1).saturating_sub(HALF).min(self.len);
        if drop > 0 {
            self.buf.copy_within(drop * c..self.len * c, 0);
            self.len -= drop;
            self.at -= drop;
        }
        n
    }
}

/// The zeroth-order modified Bessel function of the first kind, by its series.
fn bessel_i0(x: f64) -> f64 {
    let (mut sum, mut term) = (1.0f64, 1.0f64);
    let q = x * x / 4.0;
    for k in 1..200 {
        term *= q / (k * k) as f64;
        sum += term;
        if term < sum * 1e-17 {
            break;
        }
    }
    sum
}

#[cfg(test)]
mod tests {
    use super::*;

    /// A sine at `hz`, sampled at `rate`, from absolute frame `start`; logs every pull.
    fn sine(hz: f64, rate: u32, pulls: &mut Vec<(i64, usize)>) -> impl FnMut(i64, usize) -> Vec<Vec<f32>> + '_ {
        move |start, frames| {
            pulls.push((start, frames));
            let ch: Vec<f32> = (0..frames).map(|i| (2.0 * std::f64::consts::PI * hz * (start + i as i64) as f64 / rate as f64).sin() as f32).collect();
            vec![ch.clone(), ch]
        }
    }

    fn convert(from: u32, to: u32, blocks: &[usize], total: usize) -> (Vec<f32>, Vec<(i64, usize)>) {
        let mut r = StreamResampler::new(from, to);
        let mut pulls = Vec::new();
        let mut out = Vec::new();
        let mut pos = 0i64;
        let mut k = 0;
        while (pos as usize) < total {
            let n = blocks[k % blocks.len()].min(total - pos as usize);
            let b = r.process(pos, n, sine(1000.0, from, &mut pulls));
            assert_eq!(b.len(), 2);
            assert!(b.iter().all(|c| c.len() == n));
            out.extend_from_slice(&b[0]);
            pos += n as i64;
            k += 1;
        }
        (out, pulls)
    }

    #[test]
    fn output_is_the_same_however_the_stream_is_cut() {
        for (from, to) in [(48_000, 44_100), (44_100, 48_000), (48_000, 96_000), (96_000, 48_000)] {
            let (whole, _) = convert(from, to, &[20_000], 20_000);
            for blocks in [&[512][..], &[333], &[1, 7, 512, 64]] {
                let (cut, _) = convert(from, to, blocks, 20_000);
                assert_eq!(cut, whole, "{from}→{to} in blocks {blocks:?}");
            }
        }
    }

    #[test]
    fn a_tone_converts_to_the_same_tone() {
        // 1 kHz at 48 kHz played on a 44.1 kHz device: within linear interpolation's error of the
        // ideal tone, one source sample late
        let (from, to) = (48_000u32, 44_100u32);
        let (out, _) = convert(from, to, &[512], 20_000);
        for (o, x) in out.iter().enumerate().skip(2) {
            let t = o as f64 / to as f64 - 1.0 / from as f64;
            let want = (2.0 * std::f64::consts::PI * 1000.0 * t).sin() as f32;
            assert!((x - want).abs() < 3e-3, "frame {o}: {x} vs {want}");
        }
    }

    #[test]
    fn the_source_is_pulled_as_one_continuous_stream() {
        for (from, to) in [(48_000, 44_100), (44_100, 48_000)] {
            let (_, pulls) = convert(from, to, &[512, 333], 20_000);
            for w in pulls.windows(2) {
                assert_eq!(w[0].0 + w[0].1 as i64, w[1].0, "{from}→{to}: {:?} then {:?}", w[0], w[1]);
            }
        }
    }

    #[test]
    fn a_seek_starts_afresh_and_hostile_input_stays_finite() {
        let mut r = StreamResampler::new(48_000, 44_100);
        let mut pulls = Vec::new();
        let _ = r.process(0, 512, sine(1000.0, 48_000, &mut pulls));
        let _ = r.process(1_000_000, 512, sine(1000.0, 48_000, &mut pulls));
        assert_eq!(pulls.last().map(|p| p.0), Some(1_000_000 * 48_000 / 44_100 - 1));
        // a mixer returning too few channels and samples, and zero rates
        let mut r = StreamResampler::new(0, 0);
        let b = r.process(5, 64, |_, _| vec![vec![1.0; 3]]);
        assert_eq!(b.len(), 1);
        assert!(b[0].iter().all(|x| x.is_finite()));
        assert!(r.process(0, 0, |_, _| Vec::new()).iter().all(Vec::is_empty));
    }
}

#[cfg(test)]
mod sinc_tests {
    use super::*;
    use std::f64::consts::PI;

    /// `secs` of a tone at `hz` at `from` Hz, stereo (the right channel inverted), through a
    /// resampler to `to` Hz in device blocks of `out_blocks` and mix blocks of `block`.
    fn convert(hz: f64, from: u32, to: u32, block: usize, out_blocks: &[usize], secs: f64) -> Vec<f32> {
        let mut r = SincResampler::new(from, to, 2, block);
        let total = (secs * to as f64) as usize;
        let mut out = vec![0.0f32; total * 2];
        let (mut done, mut fed, mut k) = (0usize, 0usize, 0usize);
        while done < total {
            let n = out_blocks[k % out_blocks.len()].min(total - done);
            k += 1;
            let mut got = 0;
            while got < n {
                got += r.produce(&mut out[(done + got) * 2..(done + n) * 2]);
                if got < n {
                    for (j, f) in r.append(block).chunks_exact_mut(2).enumerate() {
                        let s = (2.0 * PI * hz * (fed + j) as f64 / from as f64).sin() as f32;
                        f[0] = s;
                        f[1] = -s;
                    }
                    fed += block;
                }
            }
            done += n;
        }
        out
    }

    /// How far, in dB below the tone, the output strays from the ideal tone: output frame `o`
    /// is the input at `o × from / to` (the filter is centered on it, so there is no delay).
    fn error_db(out: &[f32], hz: f64, to: u32) -> f64 {
        let skip = 2 * TAPS; // the start, out of silence
        let mut err = 0.0f64;
        let mut sig = 0.0f64;
        for (o, f) in out.chunks_exact(2).enumerate().skip(skip) {
            let want = (2.0 * PI * hz * o as f64 / to as f64).sin();
            err += (f[0] as f64 - want).powi(2) + (f[1] as f64 + want).powi(2);
            sig += 2.0 * want * want;
        }
        10.0 * (err / sig).log10()
    }

    #[test]
    fn tones_come_out_the_same_tone_at_the_device_rate() {
        for (from, to) in [(48_000, 44_100), (48_000, 96_000), (48_000, 88_200), (48_000, 32_000), (48_000, 192_000)] {
            for hz in [100.0, 1000.0, 10_000.0] {
                let e = error_db(&convert(hz, from, to, 512, &[441], 0.25), hz, to);
                assert!(e < -75.0, "{hz} Hz {from}→{to}: error {e:.1} dB");
            }
        }
        // the top of the band at 44.1 kHz: still within a tenth of a dB or so
        let e = error_db(&convert(19_000.0, 48_000, 44_100, 512, &[441], 0.25), 19_000.0, 44_100);
        assert!(e < -35.0, "19 kHz: error {e:.1} dB");
    }

    #[test]
    fn what_the_device_cannot_play_is_filtered_out_not_folded_back() {
        // 23 kHz is above a 44.1 kHz device's 22.05 kHz: it would fold back to 21.1 kHz.
        let out = convert(23_000.0, 48_000, 44_100, 512, &[441], 0.25);
        let skip = 2 * TAPS;
        let rms = (out.iter().skip(skip * 2).map(|s| (*s as f64).powi(2)).sum::<f64>() / (out.len() - skip * 2) as f64).sqrt();
        let db = 20.0 * (rms / 0.5f64.sqrt()).log10();
        assert!(db < -70.0, "23 kHz left at {db:.1} dB");
    }

    #[test]
    fn the_output_is_the_same_however_the_stream_is_cut() {
        let whole = convert(997.0, 48_000, 44_100, 512, &[4410], 0.2);
        for (block, outs) in [(512, &[1usize, 7, 441, 64][..]), (128, &[333]), (2048, &[480, 1])] {
            assert_eq!(convert(997.0, 48_000, 44_100, block, outs, 0.2), whole, "mix blocks {block}, device {outs:?}");
        }
    }

    #[test]
    fn it_never_drifts() {
        // A minute at 44.1 kHz takes exactly a minute at 48 kHz (to within the read-ahead).
        let mut r = SincResampler::new(48_000, 44_100, 1, 480);
        let mut out = vec![0.0f32; 441];
        let mut fed = 0usize;
        for _ in 0..6000 {
            let mut got = 0;
            while got < 441 {
                got += r.produce(&mut out[got..]);
                if got < 441 {
                    let n = r.append(480).len();
                    fed += n;
                }
            }
        }
        let used = fed - r.queued();
        assert!(used.abs_diff(48_000 * 60) <= 1, "used {used} input frames for 60 s");
        assert!(r.queued() <= 480 + TAPS, "{}", r.queued());
    }
}
