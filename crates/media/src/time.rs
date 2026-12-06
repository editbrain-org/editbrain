//! Exact rational time. No floating point anywhere on the timing path.

use std::cmp::Ordering;
use std::fmt;

/// Audio sample rate used throughout Phase 1.
pub const SAMPLE_RATE: i64 = 48_000;

const fn gcd(mut a: i64, mut b: i64) -> i64 {
    a = a.abs();
    b = b.abs();
    while b != 0 {
        let t = a % b;
        a = b;
        b = t;
    }
    a
}

/// A time in seconds as a reduced fraction. The denominator is always positive.
#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash)]
pub struct Time {
    num: i64,
    den: i64,
}

impl Time {
    pub const ZERO: Time = Time { num: 0, den: 1 };

    pub const fn new(num: i64, den: i64) -> Time {
        assert!(den != 0, "zero denominator");
        let (num, den) = if den < 0 { (-num, -den) } else { (num, den) };
        let g = gcd(num, den);
        let g = if g == 0 { 1 } else { g };
        Time { num: num / g, den: den / g }
    }

    pub const fn from_samples(samples: i64) -> Time {
        Time::new(samples, SAMPLE_RATE)
    }

    pub const fn num(self) -> i64 {
        self.num
    }

    pub const fn den(self) -> i64 {
        self.den
    }

    /// The audio sample at or before this time.
    pub fn to_samples_floor(self) -> i64 {
        floor_div(self.num as i128 * SAMPLE_RATE as i128, self.den as i128) as i64
    }

    /// The first audio sample at or after this time.
    pub fn to_samples_ceil(self) -> i64 {
        -floor_div(-(self.num as i128) * SAMPLE_RATE as i128, self.den as i128) as i64
    }

    pub fn as_secs_f64(self) -> f64 {
        self.num as f64 / self.den as f64
    }
}

impl std::ops::Add for Time {
    type Output = Time;
    fn add(self, o: Time) -> Time {
        let g = gcd(self.den, o.den);
        let den = self.den / g * o.den;
        Time::new(self.num * (den / self.den) + o.num * (den / o.den), den)
    }
}

impl std::ops::Sub for Time {
    type Output = Time;
    fn sub(self, o: Time) -> Time {
        self + Time { num: -o.num, den: o.den }
    }
}

impl Ord for Time {
    fn cmp(&self, o: &Time) -> Ordering {
        (self.num as i128 * o.den as i128).cmp(&(o.num as i128 * self.den as i128))
    }
}

impl PartialOrd for Time {
    fn partial_cmp(&self, o: &Time) -> Option<Ordering> {
        Some(self.cmp(o))
    }
}

impl fmt::Display for Time {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        write!(f, "{}/{}s", self.num, self.den)
    }
}

fn floor_div(a: i128, b: i128) -> i128 {
    let q = a / b;
    if (a % b != 0) && ((a < 0) != (b < 0)) { q - 1 } else { q }
}

/// A frame rate in frames per second, as an exact fraction.
#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash)]
pub struct Rate {
    pub num: i64,
    pub den: i64,
}

impl Rate {
    pub const R23_976: Rate = Rate { num: 24000, den: 1001 };
    pub const R24: Rate = Rate { num: 24, den: 1 };
    pub const R25: Rate = Rate { num: 25, den: 1 };
    pub const R29_97: Rate = Rate { num: 30000, den: 1001 };
    pub const R30: Rate = Rate { num: 30, den: 1 };
    pub const R50: Rate = Rate { num: 50, den: 1 };
    pub const R59_94: Rate = Rate { num: 60000, den: 1001 };
    pub const R60: Rate = Rate { num: 60, den: 1 };
    pub const R47_952: Rate = Rate { num: 48000, den: 1001 };
    pub const R48: Rate = Rate { num: 48, den: 1 };
    pub const R100: Rate = Rate { num: 100, den: 1 };
    pub const R119_88: Rate = Rate { num: 120000, den: 1001 };
    pub const R120: Rate = Rate { num: 120, den: 1 };

    /// The rates a clip is kept at (a sequence's are SUPPORTED): those and the high ones a
    /// camera shoots for slow motion, kept frame for frame (docs/speed-spec.md, step 7:
    /// 120 fps was conformed to 60 before, half its frames gone).
    pub const CLIP_RATES: [Rate; 13] = [
        Rate::R23_976,
        Rate::R24,
        Rate::R25,
        Rate::R29_97,
        Rate::R30,
        Rate::R47_952,
        Rate::R48,
        Rate::R50,
        Rate::R59_94,
        Rate::R60,
        Rate::R100,
        Rate::R119_88,
        Rate::R120,
    ];

    pub fn is_clip_rate(self) -> bool {
        Rate::CLIP_RATES.contains(&self)
    }

    /// The clip rate nearest `fps`.
    pub fn nearest_clip_rate(fps: f64) -> Rate {
        *Rate::CLIP_RATES
            .iter()
            .min_by(|a, b| (a.as_f64() - fps).abs().total_cmp(&(b.as_f64() - fps).abs()))
            .unwrap()
    }

    /// The rates Phase 1 supports. Anything else is transcoded at ingest.
    pub const SUPPORTED: [Rate; 8] = [
        Rate::R23_976,
        Rate::R24,
        Rate::R25,
        Rate::R29_97,
        Rate::R30,
        Rate::R50,
        Rate::R59_94,
        Rate::R60,
    ];

    pub fn is_supported(self) -> bool {
        Rate::SUPPORTED.contains(&self)
    }

    /// Reduce to lowest terms, so 48000/2002 compares equal to 24000/1001.
    pub fn reduced(self) -> Rate {
        let t = Time::new(self.num, self.den);
        Rate { num: t.num(), den: t.den() }
    }

    pub fn as_f64(self) -> f64 {
        self.num as f64 / self.den as f64
    }

    /// The supported rate closest to `fps`, used to conform variable-rate sources.
    pub fn nearest_supported(fps: f64) -> Rate {
        *Rate::SUPPORTED
            .iter()
            .min_by(|a, b| (a.as_f64() - fps).abs().total_cmp(&(b.as_f64() - fps).abs()))
            .unwrap()
    }

    /// Start time of frame `n`.
    pub fn frame_to_time(self, n: i64) -> Time {
        Time::new(n * self.den, self.num)
    }

    /// The frame showing at time `t` (the last frame that started at or before it).
    pub fn time_to_frame(self, t: Time) -> i64 {
        floor_div(t.num as i128 * self.num as i128, t.den as i128 * self.den as i128) as i64
    }

    /// First audio sample of frame `n`: the first sample at or after the frame starts,
    /// so that `time_to_frame` of that sample is `n` again. Differences between
    /// consecutive frames give the cadence: 1602/1601 at 29.97, 801/800 at 59.94, with
    /// no accumulated drift.
    pub fn frame_to_sample(self, n: i64) -> i64 {
        self.frame_to_time(n).to_samples_ceil()
    }

    pub fn samples_in_frame(self, n: i64) -> i64 {
        self.frame_to_sample(n + 1) - self.frame_to_sample(n)
    }

    /// Nominal timecode base: 24 for 23.976, 30 for 29.97, and so on.
    pub fn timecode_base(self) -> i64 {
        (self.num + self.den - 1) / self.den
    }

    pub fn supports_drop_frame(self) -> bool {
        self == Rate::R29_97 || self == Rate::R59_94
    }
}

/// The frame count of SMPTE timecode "HH:MM:SS:FF" (";" before the frames for
/// drop-frame, which counts as drop-frame only where the rate allows it); None if it
/// does not parse.
pub fn timecode_frames(tc: &str, rate: Rate) -> Option<i64> {
    let drop = tc.contains(';') && rate.supports_drop_frame();
    let parts: Vec<i64> = tc.split([':', ';', '.']).map(|p| p.trim().parse().ok()).collect::<Option<_>>()?;
    let [h, m, s, f] = parts[..] else { return None };
    let base = rate.timecode_base();
    let minutes = h * 60 + m;
    let nominal = (minutes * 60 + s) * base + f;
    Some(if drop { nominal - base / 15 * (minutes - minutes / 10) } else { nominal })
}

/// SMPTE timecode for a frame count, drop-frame where requested and allowed.
pub fn timecode(frame: i64, rate: Rate, drop_frame: bool) -> String {
    let base = rate.timecode_base();
    let drop = drop_frame && rate.supports_drop_frame();
    let mut f = frame;
    if drop {
        // Skip `d` frame numbers at the start of each minute except every tenth.
        let d = base / 15; // 2 at 29.97, 4 at 59.94
        let per_10min = base * 600 - d * 9;
        let per_min = base * 60 - d;
        let tens = f.div_euclid(per_10min);
        let rem = f.rem_euclid(per_10min);
        f += d * 9 * tens;
        if rem > d {
            f += d * ((rem - d) / per_min);
        }
    }
    let ff = f.rem_euclid(base);
    let total_s = f.div_euclid(base);
    let (hh, mm, ss) = (total_s / 3600, (total_s / 60) % 60, total_s % 60);
    let sep = if drop { ';' } else { ':' };
    format!("{hh:02}:{mm:02}:{ss:02}{sep}{ff:02}")
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn reduces_and_compares() {
        assert_eq!(Time::new(2002, 48048), Time::new(1, 24));
        assert_eq!(Time::new(1, -2), Time::new(-1, 2));
        assert!(Time::new(1, 3) < Time::new(1, 2));
        assert_eq!(Time::new(1, 6) + Time::new(1, 3), Time::new(1, 2));
    }

    #[test]
    fn frame_time_round_trip() {
        for r in Rate::SUPPORTED {
            for n in [0, 1, 1000, 86_400 * 60, -5] {
                assert_eq!(r.time_to_frame(r.frame_to_time(n)), n, "{r:?} {n}");
            }
        }
    }

    #[test]
    fn samples_per_frame_match_spec() {
        let whole = [
            (Rate::R23_976, 2002),
            (Rate::R24, 2000),
            (Rate::R25, 1920),
            (Rate::R30, 1600),
            (Rate::R50, 960),
            (Rate::R60, 800),
        ];
        for (r, s) in whole {
            assert!((0..1000).all(|n| r.samples_in_frame(n) == s), "{r:?}");
        }
        // Non-integer cadences sum exactly over their period.
        assert_eq!(Rate::R29_97.frame_to_sample(5), 8008);
        assert_eq!(Rate::R59_94.frame_to_sample(5), 4004);
        // Round trip: a frame's first sample maps back to that frame, at every cadence.
        for r in Rate::SUPPORTED {
            for n in 1..100_000 {
                let s = r.frame_to_sample(n);
                assert_eq!(r.time_to_frame(Time::from_samples(s)), n, "{r:?} frame {n}");
                assert_eq!(r.time_to_frame(Time::from_samples(s - 1)), n - 1, "{r:?} frame {n}");
            }
        }
        let c: Vec<_> = (0..5).map(|n| Rate::R29_97.samples_in_frame(n)).collect();
        assert!(c.iter().all(|&s| s == 1601 || s == 1602));
        let c: Vec<_> = (0..5).map(|n| Rate::R59_94.samples_in_frame(n)).collect();
        assert_eq!(c.iter().filter(|&&s| s == 800).count(), 1);
    }

    #[test]
    fn nearest_rate() {
        assert_eq!(Rate::nearest_supported(29.4), Rate::R29_97);
        assert_eq!(Rate::nearest_supported(30.2), Rate::R30);
        assert_eq!(Rate::nearest_supported(59.0), Rate::R59_94);
        assert_eq!(Rate::nearest_supported(12.0), Rate::R23_976);
        // A clip keeps a high rate (slow motion), frame for frame.
        assert_eq!(Rate::nearest_clip_rate(119.4), Rate::R119_88);
        assert_eq!(Rate::nearest_clip_rate(240.0), Rate::R120);
        assert_eq!(Rate::nearest_clip_rate(99.0), Rate::R100);
        assert!(Rate::R120.is_clip_rate() && !Rate::R120.is_supported());
        assert_eq!(Rate { num: 48000, den: 2002 }.reduced(), Rate::R23_976);
    }

    #[test]
    fn no_drift_over_an_hour() {
        let r = Rate::R29_97;
        let frames = r.time_to_frame(Time::new(3600, 1));
        let s = r.frame_to_sample(frames);
        assert!((s - 3600 * SAMPLE_RATE).abs() < r.samples_in_frame(frames));
    }

    #[test]
    fn timecode_parses_back_to_its_frame() {
        for (r, drop) in [(Rate::R23_976, false), (Rate::R29_97, true), (Rate::R29_97, false), (Rate::R59_94, true)] {
            for n in [0, 1, 1799, 1800, 17982, 86400, 107892, 2_589_407] {
                assert_eq!(timecode_frames(&timecode(n, r, drop), r), Some(n), "{n} at {r:?} drop {drop}");
            }
        }
        assert_eq!(timecode_frames("01:00:00:00", Rate::R23_976), Some(86400));
        assert_eq!(timecode_frames("nope", Rate::R23_976), None);
    }

    #[test]
    fn drop_frame_timecode() {
        let r = Rate::R29_97;
        assert_eq!(timecode(1799, r, true), "00:00:59;29");
        assert_eq!(timecode(1800, r, true), "00:01:00;02");
        assert_eq!(timecode(17982, r, true), "00:10:00;00");
        assert_eq!(timecode(107892, r, true), "01:00:00;00");
        assert_eq!(timecode(3600, Rate::R59_94, true), "00:01:00;04");
        assert_eq!(timecode(107892 * 2, Rate::R59_94, true), "01:00:00;00");
        assert_eq!(timecode(86400, Rate::R23_976, false), "01:00:00:00");
        assert_eq!(timecode(1800, r, false), "00:01:00:00");
    }
}
