//! Two recordings of one event lined up with drift (docs/sync-multicam-spec.md, "Sync
//! solver", steps 2 to 5 and 7): a coarse match ([`crate::sync::find_offset`], searched
//! around an estimate if there is one), then short windows matched all along the overlap
//! and a straight line fitted through them (offset plus rate) with outliers rejected.
//!
//! Signals are mono at one analysis rate (8 kHz), as [`analysis`] makes them. [`pair`]
//! answers where `b`'s time 0 falls in `a`'s time and how many of `a`'s seconds pass in
//! one of `b`'s: `a_time = offset + rate · b_time`.

use crate::sync::{SyncOptions, decimate, find_offset};

/// The analysis rate.
pub const RATE: u32 = 8000;

/// 48 kHz sound at the analysis rate: band-limited and decimated.
pub fn analysis(x48: &[f32]) -> Vec<f32> {
    decimate(x48, 6)
}

/// How two recordings line up.
#[derive(Clone, Debug, PartialEq)]
pub struct PairFit {
    /// Where b's time 0 falls in a's time, seconds.
    pub offset: f64,
    /// a's seconds in one of b's (1 + drift).
    pub rate: f64,
    /// 0 to 1: how sure, from the coarse peak's sharpness, how distinct it is, and how well
    /// the windows fit the line.
    pub confidence: f64,
    /// The coarse match's figures (peak over RMS; peak over the next peak 50 ms away).
    pub peak: f64,
    pub distinct: f64,
    /// Windows that matched, and the fit's RMS residual in milliseconds.
    pub windows: usize,
    pub residual_ms: f64,
    /// More than one place matched about as well (a repeating sound): never accepted on
    /// its own.
    pub ambiguous: bool,
}

/// Robust straight line through (x, y): least squares, then points more than three
/// times the median absolute residual away dropped and fitted again (three rounds).
/// Returns (intercept, slope, kept, rms residual).
pub fn fit_line(points: &[(f64, f64)]) -> Option<(f64, f64, usize, f64)> {
    let mut keep: Vec<(f64, f64)> = points.to_vec();
    let mut line = None;
    for _ in 0..3 {
        if keep.len() < 2 {
            break;
        }
        let n = keep.len() as f64;
        let (sx, sy) = keep.iter().fold((0.0, 0.0), |(a, b), p| (a + p.0, b + p.1));
        let (mx, my) = (sx / n, sy / n);
        let (sxx, sxy) = keep.iter().fold((0.0, 0.0), |(a, b), p| (a + (p.0 - mx).powi(2), b + (p.0 - mx) * (p.1 - my)));
        let slope = if sxx > 1e-12 { sxy / sxx } else { 0.0 };
        let icpt = my - slope * mx;
        let res: Vec<f64> = keep.iter().map(|p| (p.1 - (icpt + slope * p.0)).abs()).collect();
        let mut sorted = res.clone();
        sorted.sort_by(f64::total_cmp);
        let mad = sorted[sorted.len() / 2].max(2e-5);
        let rms = (res.iter().map(|r| r * r).sum::<f64>() / n).sqrt();
        line = Some((icpt, slope, keep.len(), rms));
        let before = keep.len();
        keep = keep.into_iter().zip(res).filter(|(_, r)| *r <= 3.0 * mad).map(|(p, _)| p).collect();
        if keep.len() == before {
            break;
        }
    }
    line
}

/// Line `b` up against `a` (both at [`RATE`]). `estimate`: where b's time 0 is thought to
/// fall in a's time (seconds), searched within ± `window` seconds of it; None searches
/// every overlap. None if they don't match at all.
pub fn pair(a: &[f32], b: &[f32], estimate: Option<f64>, window: f64) -> Option<PairFit> {
    pair_with(a, b, estimate, window, true)
}

/// As [`pair`]; `along` false skips the windows along the overlap (offset only, rate 1,
/// no second look for ambiguity): a quick check of two recordings already placed.
pub fn pair_with(a: &[f32], b: &[f32], estimate: Option<f64>, window: f64, along: bool) -> Option<PairFit> {
    let sr = RATE as f64;
    // Coarse: b against the part of a it could be in.
    let (a0, a1) = match estimate {
        Some(e) => {
            let lo = ((e - window) * sr).floor().max(0.0) as usize;
            let hi = (((e + window) * sr) as isize + b.len() as isize).clamp(0, a.len() as isize) as usize;
            (lo.min(a.len()), hi)
        }
        None => (0, a.len()),
    };
    if a1 <= a0 + RATE as usize / 2 {
        return None;
    }
    let opts = SyncOptions { coarse_rate: RATE, ..SyncOptions::default() };
    let c = find_offset(&a[a0..a1], b, RATE, &opts)?;
    // b[n] ≈ a_seg[n + lag]: b's 0 at a's (a0 + lag).
    let coarse = (a0 as f64 + c.lag_fine) / sr;
    // Ambiguous: with the stretch it matched hidden, another place matches nearly as
    // well (a loop of music, a steady hum), or the peak is weak.
    let mut ambiguous = c.confidence < 6.0;
    if !ambiguous && along {
        let mut hidden = a[a0..a1].to_vec();
        let (h0, h1) = ((c.lag.max(0) as usize).min(hidden.len()), ((c.lag.max(0) as usize) + b.len()).min(hidden.len()));
        hidden[h0..h1].iter_mut().for_each(|v| *v = 0.0);
        if let Some(c2) = find_offset(&hidden, b, RATE, &opts)
            && c2.confidence >= 0.6 * c.confidence
        {
            ambiguous = true;
        }
    }
    // Fine: 3 s windows of b every 8 s, each matched within ±0.25 s of the coarse line.
    let w = (3.0 * sr) as usize;
    let step = (8.0 * sr) as usize;
    let search = (0.25 * sr) as usize;
    let mut points = Vec::new();
    let mut t = 0usize;
    // The window sits `search` into its stretch of a: lags from 0 to twice that.
    let fine = SyncOptions { coarse_rate: RATE, max_lag: Some(2 * search as i64), refine_window: w, ..SyncOptions::default() };
    while along && t + w <= b.len() {
        let at = coarse * sr + t as f64;
        let lo = at as isize - search as isize;
        let hi = at as isize + (w + search) as isize;
        if lo >= 0 && (hi as usize) <= a.len() {
            let seg = &a[lo as usize..hi as usize];
            if let Some(r) = find_offset(seg, &b[t..t + w], RATE, &fine)
                && r.confidence >= 4.0
                && r.distinct >= 1.1
            {
                let a_time = (lo as f64 + r.lag_fine) / sr;
                points.push((t as f64 / sr, a_time - t as f64 / sr));
            }
        }
        t += step;
    }
    let (offset, rate, kept, rms) = match fit_line(&points) {
        Some((i, s, k, r)) if k >= 3 => (i, 1.0 + s, k, r),
        _ => (coarse, 1.0, points.len(), 0.0),
    };
    // Confidence: a sharp, distinct peak and a tight line.
    let sharp = ((c.confidence as f64 - 6.0) / 14.0).clamp(0.0, 1.0);
    let dist = ((c.distinct as f64 - 1.0) / 1.0).clamp(0.0, 1.0);
    let tight = if kept >= 3 { (1.0 - rms * 1000.0 / 5.0).clamp(0.0, 1.0) } else { 0.5 };
    let confidence = if ambiguous { (sharp * dist).min(0.3) } else { (0.4 * sharp + 0.3 * dist + 0.3 * tight).clamp(0.0, 1.0) };
    Some(PairFit { offset, rate, confidence, peak: c.confidence as f64, distinct: c.distinct as f64, windows: kept, residual_ms: rms * 1000.0, ambiguous })
}

#[cfg(test)]
mod tests {
    use super::*;

    /// Speech-like bursts of filtered noise at 8 kHz, never periodic.
    fn shoot(seconds: f64, seed: u32) -> Vec<f32> {
        let n = (seconds * RATE as f64) as usize;
        let mut out = vec![0f32; n];
        let mut x = seed;
        let mut rnd = || {
            x = x.wrapping_mul(1664525).wrapping_add(1013904223);
            (x >> 8) as f32 / 16777216.0
        };
        let mut t = 0;
        let mut lp = 0f32;
        while t < n {
            let burst = (rnd() * 0.5 + 0.08) * RATE as f32;
            let gap = (rnd() * 0.3 + 0.02) * RATE as f32;
            for k in 0..burst as usize {
                if t + k >= n {
                    break;
                }
                lp = 0.7 * lp + 0.3 * (rnd() - 0.5);
                let env = (std::f32::consts::PI * k as f32 / burst).sin();
                out[t + k] = lp * env;
            }
            t += (burst + gap) as usize;
        }
        out
    }

    /// `seconds` of `src` from `start` as a clock `ppm` fast heard it, with noise.
    fn heard(src: &[f32], start: f64, seconds: f64, ppm: f64, seed: u32) -> Vec<f32> {
        let n = (seconds * RATE as f64) as usize;
        let mut x = seed;
        (0..n)
            .map(|i| {
                let t = start * RATE as f64 + i as f64 * (1.0 + ppm * 1e-6);
                let (k, f) = (t.floor() as usize, (t - t.floor()) as f32);
                let v = if k + 1 < src.len() { src[k] * (1.0 - f) + src[k + 1] * f } else { 0.0 };
                x = x.wrapping_mul(1664525).wrapping_add(1013904223);
                0.6 * v + 0.01 * ((x >> 8) as f32 / 16777216.0 - 0.5)
            })
            .collect()
    }

    #[test]
    fn finds_offset_and_drift() {
        let a = shoot(240.0, 3);
        let b = heard(&a, 37.25, 180.0, 150.0, 9);
        let f = pair(&a, &b, None, 0.0).unwrap();
        assert!((f.offset - 37.25).abs() < 0.0005, "offset {:.5} ({f:?})", f.offset);
        assert!(((f.rate - 1.0) * 1e6 - 150.0).abs() < 15.0, "drift {:.1} ppm ({f:?})", (f.rate - 1.0) * 1e6);
        assert!(!f.ambiguous && f.confidence > 0.6 && f.windows >= 15, "{f:?}");
    }

    #[test]
    fn an_estimate_narrows_the_search() {
        let a = shoot(200.0, 4);
        let b = heard(&a, 120.0, 30.0, 0.0, 5);
        let f = pair(&a, &b, Some(119.0), 2.0).unwrap();
        assert!((f.offset - 120.0).abs() < 0.0005, "{:.5}", f.offset);
        // A wrong estimate with a narrow window finds nothing it trusts.
        let g = pair(&a, &b, Some(20.0), 1.0);
        assert!(g.as_ref().is_none_or(|g| g.ambiguous || g.confidence < 0.4), "{g:?}");
    }

    #[test]
    fn repeating_sound_is_ambiguous_not_wrong() {
        let loop_: Vec<f32> = shoot(1.5, 7);
        let a: Vec<f32> = loop_.iter().cycle().take(RATE as usize * 120).copied().collect();
        let b: Vec<f32> = a[RATE as usize * 40..RATE as usize * 60].to_vec();
        let f = pair(&a, &b, None, 0.0).unwrap();
        assert!(f.ambiguous, "a repeating loop matches anywhere: flagged ({f:?})");
    }

    #[test]
    fn a_robust_line_ignores_outliers() {
        let mut pts: Vec<(f64, f64)> = (0..20).map(|i| (i as f64, 2.0 + 0.001 * i as f64)).collect();
        pts[7].1 += 0.5;
        pts[13].1 -= 0.3;
        let (i, s, k, _) = fit_line(&pts).unwrap();
        assert!((i - 2.0).abs() < 1e-9 && (s - 0.001).abs() < 1e-9 && k == 18);
    }
}
