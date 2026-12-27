//! What a sound does, frame by frame (docs/tracking-particles-spec.md, step 4): for
//! particles moved by sound, worked out from the samples, never the clock, so a render
//! matches the monitor.
//!
//! One row a frame, each value 0 to 1: the loudness (RMS), the energy below 250 Hz, from
//! 250 Hz to 2 kHz and from 2 to 10 kHz, a beat (1 on a frame where the bass jumps well
//! above its recent run, falling away over the next frames), and sixteen bands from 40 Hz
//! to 16 kHz spaced evenly in pitch. Each is scaled by its own loud end (its 97th
//! percentile), so a quiet track moves as much as a loud one.

use text::tx;
use anyhow::{Result, bail, ensure};

/// The bands after the first five values of a row.
pub const BANDS: usize = 16;
/// The samples each frame's spectrum is taken from, about its middle.
const WIN: usize = 2048;

/// (mono samples, -1 to 1; the rate) of a PCM WAV file's bytes (16, 24 or 32 bit), its
/// channels averaged.
pub fn read_wav(bytes: &[u8]) -> Result<(Vec<f64>, u32)> {
    ensure!(bytes.len() >= 12 && &bytes[..4] == b"RIFF" && &bytes[8..12] == b"WAVE", tx!("not a WAV file"));
    let (mut at, mut format, mut data) = (12, None, None);
    while at + 8 <= bytes.len() {
        let size = u32::from_le_bytes(bytes[at + 4..at + 8].try_into().expect("four bytes")) as usize;
        // A file still open when it was closed says its data is longer than it is.
        let body = &bytes[at + 8..(at + 8).saturating_add(size).min(bytes.len())];
        match &bytes[at..at + 4] {
            b"fmt " if body.len() >= 16 => {
                let word = |k: usize| u16::from_le_bytes([body[k], body[k + 1]]);
                let tag = if word(0) == 0xfffe && body.len() >= 26 { word(24) } else { word(0) };
                format = Some((tag, word(2) as usize, u32::from_le_bytes(body[4..8].try_into().expect("four bytes")), word(14) as usize));
            }
            b"data" => data = Some(body),
            _ => {}
        }
        at = (at + 8).saturating_add(size + size % 2);
    }
    let (Some((tag, channels, rate, bits)), Some(data)) = (format, data) else { bail!(tx!("a WAV file with no sound in it")) };
    ensure!(tag == 1 && channels > 0 && rate > 0, tx!("not a PCM WAV file"));
    let width = bits / 8;
    let sample: fn(&[u8]) -> f64 = match width {
        2 => |b| i16::from_le_bytes([b[0], b[1]]) as f64 / 32768.0,
        3 => |b| (i32::from_le_bytes([0, b[0], b[1], b[2]]) >> 8) as f64 / 8_388_608.0,
        4 => |b| i32::from_le_bytes([b[0], b[1], b[2], b[3]]) as f64 / 2_147_483_648.0,
        _ => bail!(tx!("{bits}-bit WAV not read")),
    };
    let mono = data.chunks_exact(width * channels).map(|f| f.chunks_exact(width).map(sample).sum::<f64>() / channels as f64).collect();
    Ok((mono, rate))
}

/// `sorted`'s value `q` of the way up it, between its neighbours.
fn percentile(sorted: &[f64], q: f64) -> f64 {
    let Some(last) = sorted.len().checked_sub(1) else { return 0.0 };
    let at = q * last as f64;
    let lo = at.floor() as usize;
    let hi = (lo + 1).min(last);
    sorted[lo] + (sorted[hi] - sorted[lo]) * (at - lo as f64)
}

/// The rows of `x` (mono samples at `rate`) at `fps`: [level, bass, mids, highs, beat,
/// sixteen bands], each to three places; `frames` of them, else as many as `x` lasts.
pub fn analyse(x: &[f64], rate: u32, fps: f64, frames: Option<usize>) -> Vec<Vec<f64>> {
    if fps.is_nan() || fps <= 0.0 || rate == 0 {
        return Vec::new();
    }
    let hop = rate as f64 / fps;
    let n = frames.unwrap_or((x.len() as f64 / hop) as usize);
    let window: Vec<f64> = (0..WIN).map(|i| 0.5 - 0.5 * (2.0 * std::f64::consts::PI * i as f64 / (WIN - 1) as f64).cos()).collect();
    // The spectrum's bins each band takes: those from its low edge up to its high one.
    let mut edges = vec![(20.0, 250.0), (250.0, 2000.0), (2000.0, 10000.0)];
    let edge = |k: usize| 40.0 * 400f64.powf(k as f64 / BANDS as f64);
    edges.extend((0..BANDS).map(|k| (edge(k), if k + 1 == BANDS { 16000.0 } else { edge(k + 1) })));
    let bin = |k: usize| k as f64 * rate as f64 / WIN as f64;
    let spans: Vec<Vec<usize>> = edges.iter().map(|(f0, f1)| (0..=WIN / 2).filter(|k| bin(*k) >= *f0 && bin(*k) < *f1).collect()).collect();
    let fft = audio_dsp::fft::Fft::new(WIN);
    let cols = 1 + spans.len();
    let mut rows = vec![vec![0.0f64; cols]; n];
    let (mut re, mut im) = (vec![0f32; WIN], vec![0f32; WIN]);
    for (f, row) in rows.iter_mut().enumerate() {
        let own = &x[((f as f64 * hop) as usize).min(x.len())..(((f + 1) as f64 * hop) as usize).min(x.len())];
        if !own.is_empty() {
            row[0] = (own.iter().map(|v| v * v).sum::<f64>() / own.len() as f64).sqrt();
        }
        let first = ((f as f64 + 0.5) * hop) as i64 - (WIN / 2) as i64;
        for k in 0..WIN {
            let at = first + k as i64;
            re[k] = if at >= 0 && (at as usize) < x.len() { (x[at as usize] * window[k]) as f32 } else { 0.0 };
            im[k] = 0.0;
        }
        fft.forward(&mut re, &mut im);
        for (j, span) in spans.iter().enumerate() {
            // Energies as loudness: square roots.
            row[1 + j] = span.iter().map(|k| re[*k] as f64 * re[*k] as f64 + im[*k] as f64 * im[*k] as f64).sum::<f64>().sqrt();
        }
    }
    // Each scaled by its own loud end.
    for j in 0..cols {
        let mut sorted: Vec<f64> = rows.iter().map(|r| r[j]).collect();
        sorted.sort_by(f64::total_cmp);
        let top = percentile(&sorted, 0.97);
        for r in &mut rows {
            r[j] = if top > 0.0 { (r[j] / top).clamp(0.0, 1.0) } else { 0.0 };
        }
    }
    // Beats: the bass jumping well above its recent run, then falling away.
    let (back, apart, fall) = ((fps / 2.0).floor() as usize, ((fps / 6.0) as i64).max(2), (fps / 4.0).max(1.0));
    let mut last = -99i64;
    let mut out = Vec::with_capacity(n);
    for f in 0..n {
        let bass = rows[f][1];
        let run = &rows[f.saturating_sub(back)..f];
        let floor = if run.is_empty() { 0.0 } else { run.iter().map(|r| r[1]).sum::<f64>() / run.len() as f64 } + 0.25;
        if bass > floor && bass > 0.4 && f as i64 - last >= apart && (f == 0 || bass > rows[f - 1][1]) {
            last = f as i64;
        }
        let since = (f as i64 - last) as f64;
        let beat = if since < fps / 4.0 { (1.0 - since / fall).max(0.0) } else { 0.0 };
        let r = &rows[f];
        out.push([&r[..4], &[beat], &r[4..]].concat().into_iter().map(|v| (v * 1000.0).round() / 1000.0).collect());
    }
    out
}

#[cfg(test)]
mod tests {
    use super::*;

    const RATE: u32 = 48000;
    const TOTAL: i64 = 120_000;

    fn tri(i: i64, period: i64, amp: i64) -> i64 {
        let p = i % period;
        let q = (4 * p * amp).div_euclid(period);
        if 4 * p < period {
            q
        } else if 4 * p < 3 * period {
            2 * amp - q
        } else {
            q - 4 * amp
        }
    }

    /// Two and a half seconds of 24-bit stereo, made of whole numbers alone (the signal
    /// the reference rows were worked out from): a 60 Hz burst every half second, a
    /// 3 kHz saw and noise on the left; the burst and a rising 500 Hz tone on the right.
    fn wav() -> Vec<u8> {
        let mut data = Vec::new();
        let mut s: i64 = 12345;
        for i in 0..TOTAL {
            let pulse = if i % 24000 < 3840 { tri(i, 800, 6_000_000) } else { 0 };
            let high = ((i % 16) * 2 * 400_000) / 16 - 400_000;
            s = (s * 1_103_515_245 + 12345) & 0x7fff_ffff;
            let noise = (s >> 8) % 20001 - 10000;
            let mid = tri(i, 96, (i * 1_000_000) / TOTAL);
            for v in [pulse + high + noise, pulse + mid] {
                data.extend_from_slice(&(v as i32).to_le_bytes()[..3]);
            }
        }
        let mut out = b"RIFF".to_vec();
        out.extend((36 + data.len() as u32).to_le_bytes());
        out.extend(b"WAVEfmt ");
        out.extend(16u32.to_le_bytes());
        out.extend(1u16.to_le_bytes());
        out.extend(2u16.to_le_bytes());
        out.extend(RATE.to_le_bytes());
        out.extend((RATE * 6).to_le_bytes());
        out.extend(6u16.to_le_bytes());
        out.extend(24u16.to_le_bytes());
        out.extend(b"data");
        out.extend((data.len() as u32).to_le_bytes());
        out.extend(data);
        out
    }

    fn reference(key: &str) -> Vec<Vec<f64>> {
        let all: serde_json::Value = serde_json::from_str(include_str!("particle_sound_reference.json")).unwrap();
        serde_json::from_value(all[key].clone()).unwrap()
    }

    /// The rows numpy's analysis gave for the same signal (particle_sound_reference.json:
    /// float64 throughout, its FFT), within a thousandth of every value (one step of the
    /// three places kept); the beats on the same frames.
    fn same(got: &[Vec<f64>], want: &[Vec<f64>]) {
        assert_eq!(got.len(), want.len());
        let mut worst = 0f64;
        for (f, (g, w)) in got.iter().zip(want).enumerate() {
            assert_eq!(g.len(), 5 + BANDS);
            assert_eq!(g.len(), w.len());
            for (k, (a, b)) in g.iter().zip(w).enumerate() {
                assert!((a - b).abs() <= 0.001 + 1e-9, "frame {f} value {k}: {a} here, {b} there");
                worst = worst.max((a - b).abs());
            }
            assert_eq!(g[4] >= 0.999, w[4] >= 0.999, "a beat on frame {f}");
        }
        eprintln!("furthest from the reference: {worst}");
    }

    #[test]
    fn the_same_features_as_the_reference() {
        let (x, rate) = read_wav(&wav()).unwrap();
        assert_eq!((x.len(), rate), (TOTAL as usize, RATE));
        let rows = analyse(&x, rate, 24.0, Some(60));
        same(&rows, &reference("fps24_frames60"));
        let beats: Vec<usize> = rows.iter().enumerate().filter(|(_, r)| r[4] >= 0.999).map(|(f, _)| f).collect();
        assert_eq!(beats, [0, 12, 24, 36, 48]);
        // As many frames as the sound lasts, at a rate that is no whole number.
        same(&analyse(&x, rate, 30000.0 / 1001.0, None), &reference("fps2997"));
    }

    #[test]
    fn wav_files_read() {
        let (x, _) = read_wav(&wav()).unwrap();
        // The first frame: the noise alone on the left (the saw starts at its low end), nothing on the right.
        let s = (12345i64 * 1_103_515_245 + 12345) & 0x7fff_ffff;
        assert_eq!(x[0], ((-400_000 + (s >> 8) % 20001 - 10000) as f64 / 8_388_608.0) / 2.0);
        assert!(read_wav(b"RIFF\0\0\0\0WAVE").is_err() && read_wav(b"nothing").is_err());
        let mut sixteen = b"RIFF\x2c\0\0\0WAVEfmt \x10\0\0\0\x01\0\x01\0\x40\x1f\0\0\x80\x3e\0\0\x02\0\x10\0data\x08\0\0\0".to_vec();
        sixteen.extend([0, 0x40, 0, 0xc0, 0xff, 0x7f, 0, 0x80]);
        assert_eq!(read_wav(&sixteen).unwrap(), (vec![0.5, -0.5, 32767.0 / 32768.0, -1.0], 8000));
        // Sound that ends before the frames asked for: silence after it, no beat.
        let rows = analyse(&[0.0; 100], 8000, 24.0, Some(3));
        assert!(rows.len() == 3 && rows.iter().all(|r| r.iter().all(|v| *v == 0.0)));
        assert!(analyse(&[], 48000, 24.0, None).is_empty());
    }
}
