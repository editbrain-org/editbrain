//! Waveforms: per pixel, the least and greatest sample a stretch of a sound track plays,
//! following the track as the mixer hears it (its pieces, cut, slipped and joined, each
//! at its level: see the controller's GetWaveform).
//!
//! Drawn from each file's peaks (ingest::peaks): for each piece under a pixel, the
//! blocks of the coarsest level that fit in the pixel's span of that piece, at the
//! piece's keyed level there (its level keys and its track's). Closer in
//! than a quarter of the smallest block a pixel (1.25 ms), where each block would show
//! as a step four pixels wide or more, the samples themselves, join fades included.

use std::sync::Arc;

use anyhow::Result;
use audio::source::{AudioFile, TrackSource};
use ingest::peaks::{self, LEVELS};

use crate::playback::{MediaCache, PeakState};

/// Samples a pixel under which the samples are read rather than the peaks.
const CLOSE: f64 = peaks::BLOCK as f64 / 4.0;

#[derive(Default)]
pub struct Wave {
    pub min: Vec<f32>,
    pub max: Vec<f32>,
    /// Files whose peaks are still being made: their pixels are silent till then.
    pub pending: Vec<String>,
}

impl Wave {
    /// Another stretch's pixels taken in, each at its gain (`gains`, by pixel: the lane's
    /// level; keyed levels are in its pieces already): each pixel the least and greatest
    /// of either.
    pub fn merge(&mut self, other: Wave, gains: &[f32]) {
        for ((m, o), g) in self.min.iter_mut().zip(other.min).zip(gains) {
            *m = m.min(o * g);
        }
        for ((m, o), g) in self.max.iter_mut().zip(other.max).zip(gains) {
            *m = m.max(o * g);
        }
        for p in other.pending {
            if !self.pending.contains(&p) {
                self.pending.push(p);
            }
        }
    }
}

/// `width` pixels across track samples `[from, to)`. `exact` reads the samples behind
/// the same blocks instead of the peaks (rounded as peaks are), to check them: slow.
pub fn wave(src: &TrackSource, media: &mut MediaCache, from: f64, to: f64, width: usize, exact: bool) -> Result<Wave> {
    wave_of(src, Some(media), from, to, width, exact)
}

/// As `wave` with `exact`, from the samples alone: it needs nothing of the engine's, so
/// a thread of its own can read it.
pub fn wave_exact(src: &TrackSource, from: f64, to: f64, width: usize) -> Result<Wave> {
    wave_of(src, None, from, to, width, true)
}

fn wave_of(src: &TrackSource, mut media: Option<&mut MediaCache>, from: f64, to: f64, width: usize, exact: bool) -> Result<Wave> {
    let mut w = Wave { min: vec![0.0; width], max: vec![0.0; width], pending: Vec::new() };
    if width == 0 || to <= from {
        return Ok(w);
    }
    let per = (to - from) / width as f64;
    let edge = |p: usize| (from + p as f64 * per).floor() as i64;
    let mut scratch = Vec::new();
    if per < CLOSE {
        // Close in: the samples as heard.
        let (a, b) = (edge(0), edge(width));
        let mut buf = vec![0f32; (b - a) as usize];
        src.read(a, &mut buf, &mut scratch)?;
        for p in 0..width {
            let s = &buf[(edge(p) - a) as usize..((edge(p + 1) - a) as usize).max((edge(p) - a) as usize + 1).min(buf.len())];
            w.min[p] = s.iter().copied().fold(f32::MAX, f32::min).min(0.0);
            w.max[p] = s.iter().copied().fold(f32::MIN, f32::max).max(0.0);
        }
        return Ok(w);
    }
    let first = src.pieces.partition_point(|p| p.at + p.len <= edge(0));
    for piece in src.pieces[first..].iter().take_while(|p| p.at < edge(width)) {
        let pk = match media.as_deref_mut().map_or(PeakState::None, |m| m.peaks(&piece.file)) {
            PeakState::Ready(p) => Some(p),
            PeakState::Making => {
                let name = piece.file.path.display().to_string();
                if !w.pending.contains(&name) {
                    w.pending.push(name);
                }
                continue;
            }
            PeakState::None => None,
        };
        // Pixels this piece is under.
        let p0 = (((piece.at as f64 - from) / per).floor().max(0.0)) as usize;
        let p1 = ((((piece.at + piece.len) as f64 - from) / per).ceil() as usize).min(width);
        for p in p0..p1 {
            let (a, b) = (edge(p).max(piece.at), edge(p + 1).min(piece.at + piece.len));
            if a >= b {
                continue;
            }
            // The file's samples under the pixel, at the piece's speed (backwards: the
            // other way round).
            let (x, y) = (piece.file_sample(a - piece.at), piece.file_sample(b - piece.at));
            let (fa, fb) = (x.min(y), x.max(y).max(x.min(y) + 1));
            let got = match (&pk, exact) {
                (Some(pk), false) => pk.range(piece.track, fa, fb),
                _ => exact_range(&piece.file, piece.track, fa, fb, &mut scratch)?,
            };
            // A keyed level: the loudest it is across the pixel (its ends and middle), so
            // a fade's waveform follows the level line as it is heard.
            let g = piece.gain.as_ref().map_or(1.0, |g| g(a).max(g((a + b) / 2)).max(g(b - 1)));
            if let Some((lo, hi)) = got {
                w.min[p] = w.min[p].min(lo * g);
                w.max[p] = w.max[p].max(hi * g);
            }
        }
    }
    Ok(w)
}

/// What `Peaks::range` answers, from the samples: the same level and blocks, each
/// block rounded to 16 bits outward as peaks are.
fn exact_range(file: &Arc<AudioFile>, track: usize, a: i64, b: i64, scratch: &mut Vec<u8>) -> Result<Option<(f32, f32)>> {
    let samples = file.tracks[track].samples as i64;
    let (a, b) = (a.max(0), b.min(samples));
    if let Some(g) = file.generated {  // known without making it
        return Ok(g.range(a, b));
    }
    if a >= b {
        return Ok(None);
    }
    let level = (0..LEVELS).rev().find(|&l| peaks::block(l) as i64 <= b - a).unwrap_or(0);
    let size = peaks::block(level) as i64;
    let (s0, s1) = (a / size * size, ((b + size - 1) / size * size).min(samples));
    let mut buf = vec![0f32; (s1 - s0) as usize];
    file.read(track, s0, &mut buf, scratch)?;
    let (mut lo, mut hi) = (i32::MAX, i32::MIN);
    for v in &buf {
        let v = (v * (1 << 23) as f32).round() as i32;
        lo = lo.min(v >> 8);
        hi = hi.max(-((-v) >> 8));
    }
    Ok(Some((lo as f32 / 32768.0, hi.min(i16::MAX as i32) as f32 / 32768.0)))
}
