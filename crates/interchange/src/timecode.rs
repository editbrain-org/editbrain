//! SMPTE timecode: frames counted at a rate's whole frames a second, drop-frame for
//! 29.97 and 59.94 when asked (two frame numbers, four at 59.94, skipped each minute but
//! every tenth).

use text::tx;
use anyhow::{Result, anyhow, bail};

use crate::Rate;

/// Whole frames a second a rate counts timecode in (30 for 29.97).
pub fn fps(rate: Rate) -> i64 {
    ((rate.num as f64 / rate.den as f64).round() as i64).max(1)
}

/// Whether drop-frame counting can apply to `rate` (29.97 or 59.94).
pub fn can_drop(rate: Rate) -> bool {
    rate.den == 1001 && (fps(rate) == 30 || fps(rate) == 60)
}

/// Frame number `n` (from midnight) as "HH:MM:SS:FF" (";" before the frames when drop).
pub fn format(n: i64, rate: Rate, drop: bool) -> String {
    let f = fps(rate);
    let drop = drop && can_drop(rate);
    let mut n = n.rem_euclid(f * 86400);
    if drop {
        let d = f / 15; // frames dropped a minute: 2 at 29.97, 4 at 59.94
        let per10 = f * 600 - d * 9;
        let per1 = f * 60 - d;
        let tens = n / per10;
        let rest = n % per10;
        n += d * 9 * tens + if rest > d { d * ((rest - d) / per1) } else { 0 };
    }
    let (h, m, s, fr) = (n / (f * 3600), n / (f * 60) % 60, n / f % 60, n % f);
    format!("{h:02}:{m:02}:{s:02}{}{fr:02}", if drop { ';' } else { ':' })
}

/// "HH:MM:SS:FF" (or with ";" or "." before the frames: drop-frame) as a frame number
/// from midnight; whether it was written drop-frame.
pub fn parse(tc: &str, rate: Rate) -> Result<(i64, bool)> {
    parse_in(tc, rate, false)
}

/// parse, in a list that says how it counts: with `drop_frame` (its "FCM: DROP FRAME"),
/// a timecode written with colons alone is drop-frame too, as some systems write them.
pub fn parse_in(tc: &str, rate: Rate, drop_frame: bool) -> Result<(i64, bool)> {
    let tc = tc.trim();
    let drop = drop_frame || tc.contains(';') || tc.contains('.');
    let parts: Vec<&str> = tc.split([':', ';', '.']).collect();
    if parts.len() != 4 {
        bail!(tx!("{tc:?} is not a timecode (HH:MM:SS:FF)"));
    }
    let v: Vec<i64> = parts.iter().map(|p| p.parse::<i64>().map_err(|_| anyhow!(tx!("{tc:?} is not a timecode")))).collect::<Result<_>>()?;
    let f = fps(rate);
    if v[1] >= 60 || v[2] >= 60 || v[3] >= f {
        bail!(tx!("{tc:?} is not a timecode at {f} frames a second"));
    }
    let mut n = ((v[0] * 60 + v[1]) * 60 + v[2]) * f + v[3];
    if drop && can_drop(rate) {
        let d = f / 15;
        let minutes = v[0] * 60 + v[1];
        n -= d * (minutes - minutes / 10);
    }
    Ok((n, drop))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn non_drop_round_trips() {
        let r = Rate { num: 24000, den: 1001 };
        for n in [0, 23, 24, 86399, 24 * 3600, 24 * 3600 * 10 + 17] {
            assert_eq!(parse(&format(n, r, false), r).unwrap().0, n);
        }
        assert_eq!(format(24 * 3600, r, false), "01:00:00:00");
    }

    #[test]
    fn drop_frame_skips_two_a_minute_but_every_tenth() {
        let r = Rate { num: 30000, den: 1001 };
        assert_eq!(format(1799, r, true), "00:00:59;29");
        assert_eq!(format(1800, r, true), "00:01:00;02");
        assert_eq!(format(17982, r, true), "00:10:00;00");
        for n in [0, 1799, 1800, 17981, 17982, 107892, 107892 * 3 + 5000] {
            assert_eq!(parse(&format(n, r, true), r).unwrap(), (n, true), "{n}");
        }
        // In a list that says it is drop-frame, colons alone count the same.
        assert_eq!(parse_in("00:10:00:00", r, true).unwrap(), (17982, true));
        assert_eq!(parse("00:10:00:00", r).unwrap(), (18000, false));
    }
}
