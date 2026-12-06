//! Timeline time in flicks: 1/705,600,000 of a second. Every common frame rate (23.976,
//! 24, 25, 29.97, 30, 50, 59.94, 60, 120) and every audio sample at 48 kHz is a whole
//! number of flicks, so times and durations are plain integers with no rounding.

/// A time or duration in flicks.
pub type Flicks = i64;

pub const FLICKS_PER_SECOND: Flicks = 705_600_000;

/// One 48 kHz audio sample.
pub const FLICKS_PER_SAMPLE: Flicks = FLICKS_PER_SECOND / 48_000;

/// Flicks in one frame at `num/den` frames a second, if that is a whole number.
pub fn frame_flicks(num: i64, den: i64) -> Option<Flicks> {
    let f = FLICKS_PER_SECOND as i128 * den as i128;
    (num > 0 && den > 0 && f % num as i128 == 0).then(|| (f / num as i128) as Flicks)
}

pub fn from_samples(samples: i64) -> Flicks {
    samples * FLICKS_PER_SAMPLE
}

/// The sample at or before `t`.
pub fn to_samples(t: Flicks) -> i64 {
    t.div_euclid(FLICKS_PER_SAMPLE)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn common_rates_are_whole_flicks() {
        for (num, den) in [
            (24000, 1001),
            (24, 1),
            (25, 1),
            (30000, 1001),
            (30, 1),
            (50, 1),
            (60000, 1001),
            (60, 1),
            (120, 1),
        ] {
            assert!(frame_flicks(num, den).is_some(), "{num}/{den}");
        }
        assert_eq!(frame_flicks(24000, 1001), Some(29_429_400));
        assert_eq!(FLICKS_PER_SAMPLE * 48_000, FLICKS_PER_SECOND);
        assert_eq!(to_samples(from_samples(-5)), -5);
    }
}
