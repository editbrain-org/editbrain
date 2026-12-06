//! Linear timecode (SMPTE 12M LTC) read from a sound channel: a timecode recorded as
//! sound, often on a camera's second channel, which the sync report offers as the
//! source's timecode (docs/sync-multicam-spec.md, "Ingest checks").
//!
//! LTC is biphase mark code: every bit cell starts with a transition, and a 1 has another
//! in the middle. Each frame is 80 bits, least significant first, ending with the sync
//! word 0011 1111 1111 1101. [`decode`] finds the transitions (with hysteresis, so noise
//! doesn't make extra ones), sorts the gaps between them into half and whole cells by
//! the cell length it measures, and reads frames wherever a sync word ends 80 good bits.
//! Works at any frame rate the code was recorded at (the cell length is measured, not
//! assumed) and running backwards is not read.

/// One frame of timecode read: where it starts in the samples, and what it says.
#[derive(Clone, Debug, PartialEq)]
pub struct LtcFrame {
    pub at: usize,
    pub hours: u8,
    pub minutes: u8,
    pub seconds: u8,
    pub frames: u8,
    pub drop: bool,
}

impl LtcFrame {
    pub fn text(&self) -> String {
        format!("{:02}:{:02}:{:02}{}{:02}", self.hours, self.minutes, self.seconds, if self.drop { ';' } else { ':' }, self.frames)
    }
}

const SYNC: [u8; 16] = [0, 0, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 0, 1];

fn bcd(bits: &[u8], at: usize, n: usize) -> u8 {
    (0..n).map(|i| bits[at + i] << i).sum()
}

fn frame_of(bits: &[u8], at: usize) -> Option<LtcFrame> {
    let f = LtcFrame {
        at,
        frames: bcd(bits, 0, 4) + 10 * bcd(bits, 8, 2),
        drop: bits[10] == 1,
        seconds: bcd(bits, 16, 4) + 10 * bcd(bits, 24, 3),
        minutes: bcd(bits, 32, 4) + 10 * bcd(bits, 40, 3),
        hours: bcd(bits, 48, 4) + 10 * bcd(bits, 56, 2),
    };
    (f.frames < 60 && f.seconds < 60 && f.minutes < 60 && f.hours < 24).then_some(f)
}

/// The timecode frames in `samples` (one channel, any level, any sample rate).
pub fn decode(samples: &[f32]) -> Vec<LtcFrame> {
    // Transitions, with hysteresis at a tenth of the peak.
    let peak = samples.iter().fold(0f32, |m, s| m.max(s.abs()));
    if peak < 1e-4 {
        return Vec::new();
    }
    let th = peak * 0.1;
    let mut edges = Vec::new();
    let mut high: Option<bool> = None;
    for (i, &s) in samples.iter().enumerate() {
        let now = if s > th {
            Some(true)
        } else if s < -th {
            Some(false)
        } else {
            None
        };
        if let Some(n) = now {
            if high.is_some_and(|h| h != n) {
                edges.push(i);
            }
            high = Some(n);
        }
    }
    if edges.len() < 200 {
        return Vec::new();
    }
    let gaps: Vec<usize> = edges.windows(2).map(|w| w[1] - w[0]).collect();
    // The whole cell: the longer of the two common gap lengths.
    let mut sorted = gaps.clone();
    sorted.sort_unstable();
    let long = sorted[sorted.len() * 9 / 10] as f64;
    // Bits: a long gap is a 0; two short ones a 1.
    let mut bits: Vec<u8> = Vec::new();
    let mut starts: Vec<usize> = Vec::new();
    let mut k = 0;
    while k < gaps.len() {
        let g = gaps[k] as f64;
        if g > long * 0.75 && g < long * 1.3 {
            bits.push(0);
            starts.push(edges[k]);
            k += 1;
        } else if g > long * 0.3 && g < long * 0.7 && k + 1 < gaps.len() && (gaps[k + 1] as f64) > long * 0.3 && (gaps[k + 1] as f64) < long * 0.7 {
            bits.push(1);
            starts.push(edges[k]);
            k += 2;
        } else {
            // Not code: start again.
            bits.push(2);
            starts.push(edges[k]);
            k += 1;
        }
    }
    let mut out = Vec::new();
    let mut i = 80;
    while i <= bits.len() {
        let w = &bits[i - 80..i];
        if w[64..] == SYNC && w.iter().all(|&b| b < 2) {
            if let Some(f) = frame_of(w, starts[i - 80]) {
                out.push(f);
            }
            i += 80;
        } else {
            i += 1;
        }
    }
    out
}

/// The timecode at sample 0 of a recording whose LTC `frames` were read (at `fps`, the
/// sound at `rate` samples a second), if most of them run on one from the next: counted
/// back from the first frame read. (Drop-frame counting is not undone: the count is of
/// frames as numbered within the minute, which is right within a minute's run.)
pub fn start(frames: &[LtcFrame], fps: u32, rate: u32) -> Option<LtcFrame> {
    if frames.len() < 3 || fps == 0 {
        return None;
    }
    let count = |f: &LtcFrame| ((f.hours as i64 * 60 + f.minutes as i64) * 60 + f.seconds as i64) * fps as i64 + f.frames as i64;
    let per = rate as f64 / fps as f64;
    let first = count(&frames[0]) - (frames[0].at as f64 / per).round() as i64;
    let agree = frames.iter().filter(|f| count(f) - (f.at as f64 / per).round() as i64 == first).count();
    if agree * 2 <= frames.len() {
        return None;
    }
    let day = 24 * 3600 * fps as i64;
    let c = first.rem_euclid(day);
    let (fr, sec) = (c % fps as i64, c / fps as i64);
    Some(LtcFrame { at: 0, hours: (sec / 3600) as u8, minutes: (sec / 60 % 60) as u8, seconds: (sec % 60) as u8, frames: fr as u8, drop: frames[0].drop })
}

/// The frame rate LTC `frames` read from `samples_len` samples at `rate` were recorded
/// at: the cell length gives it, rounded to 24, 25 or 30.
pub fn fps_of(frames: &[LtcFrame], rate: u32) -> Option<u32> {
    if frames.len() < 2 {
        return None;
    }
    let (a, b) = (&frames[0], &frames[frames.len() - 1]);
    let per = (b.at - a.at) as f64 / (frames.len() - 1) as f64;
    let fps = rate as f64 / per;
    [24u32, 25, 30].into_iter().min_by(|x, y| (*x as f64 - fps).abs().total_cmp(&(*y as f64 - fps).abs()))
}

#[cfg(test)]
mod tests {
    use super::*;

    /// LTC for `n` frames from `start` (h, m, s, f) at `fps`, `rate` samples a second.
    pub(crate) fn encode(start: (u8, u8, u8, u8), fps: u32, n: usize, rate: u32, drop: bool) -> Vec<f32> {
        let cell = rate as f64 / (fps as f64 * 80.0);
        let mut out = Vec::new();
        let mut level = 1.0f32;
        let mut t = 0.0f64;
        let (mut h, mut m, mut s, mut f) = start;
        for _ in 0..n {
            let mut bits = [0u8; 80];
            let put = |bits: &mut [u8; 80], at: usize, n: usize, v: u8| {
                for i in 0..n {
                    bits[at + i] = (v >> i) & 1;
                }
            };
            put(&mut bits, 0, 4, f % 10);
            put(&mut bits, 8, 2, f / 10);
            bits[10] = drop as u8;
            put(&mut bits, 16, 4, s % 10);
            put(&mut bits, 24, 3, s / 10);
            put(&mut bits, 32, 4, m % 10);
            put(&mut bits, 40, 3, m / 10);
            put(&mut bits, 48, 4, h % 10);
            put(&mut bits, 56, 2, h / 10);
            bits[64..].copy_from_slice(&SYNC);
            for b in bits {
                for half in 0..2 {
                    if half == 0 || b == 1 {
                        level = -level;
                    }
                    let end = t + cell / 2.0;
                    while (out.len() as f64) < end {
                        out.push(level * 0.5);
                    }
                    t = end;
                }
            }
            f += 1;
            if f as u32 == fps {
                f = 0;
                s += 1;
                if s == 60 {
                    s = 0;
                    m += 1;
                    if m == 60 {
                        m = 0;
                        h = (h + 1) % 24;
                    }
                }
            }
        }
        out
    }

    #[test]
    fn reads_what_was_written_at_any_rate() {
        for (fps, rate) in [(24, 48000), (25, 48000), (30, 44100)] {
            let sig = encode((10, 59, 58, 3), fps, 90, rate, false);
            let got = decode(&sig);
            assert!(got.len() >= 85, "{fps} fps at {rate}: {} frames read", got.len());
            assert!(got[0].text() == "10:59:58:04", "the first frame read is the second ({})", got[0].text());
            assert_eq!(fps_of(&got, rate), Some(fps));
            let st = start(&got, fps, rate).unwrap();
            assert_eq!(st.text(), "10:59:58:03", "counted back to sample 0");
            assert!(got.iter().any(|f| f.minutes == 0 && f.hours == 11), "rolled over the hour");
        }
    }

    #[test]
    fn reads_through_noise_and_a_low_level_and_says_drop_frame() {
        let mut sig = encode((1, 2, 3, 4), 30, 60, 48000, true);
        let mut x = 7u32;
        for s in sig.iter_mut() {
            x = x.wrapping_mul(1664525).wrapping_add(1013904223);
            *s = *s * 0.05 + ((x >> 8) as f32 / 16777216.0 - 0.5) * 0.004;
        }
        let got = decode(&sig);
        assert!(got.len() > 50 && got[0].drop, "{:?}", got.first());
        assert_eq!(start(&got, 30, 48000).unwrap().text(), "01:02:03;04");
    }

    #[test]
    fn speech_or_silence_is_not_timecode() {
        assert!(decode(&vec![0.0; 48000]).is_empty());
        let mut x = 1u32;
        let noise: Vec<f32> = (0..96000)
            .map(|_| {
                x = x.wrapping_mul(1664525).wrapping_add(1013904223);
                (x >> 8) as f32 / 16777216.0 - 0.5
            })
            .collect();
        assert!(decode(&noise).is_empty());
    }
}
