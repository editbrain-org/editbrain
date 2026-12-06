//! Tracks (docs/tracking-particles-spec.md): what a tracker found in a clip's picture,
//! kept as an annotation on the clip, in the file's own frames, so trimming or moving
//! the clip's cuts keeps it on the right frames and every particle clip, title or effect
//! over the shot can use it.
//!
//! A point track (`track.point`) holds `[frame, x, y, confidence]` samples, x and y as
//! fractions of the picture's width and height from its top left; a plane track
//! (`track.plane`) holds `[frame, h0..h8, confidence]`, a homography from the picture at
//! its first frame. `track.samples` is the list, by frame; `track.recipe` how it was made
//! (the pass's kind, params and range), so it can be made again; the annotation's
//! `editbrain.name` names it. A camera solve writes a `track.camera` (see CAMERA).

use serde_json::Value;

pub const POINT: &str = "track.point";
pub const PLANE: &str = "track.plane";
/// A solved camera (step 10): `[frame, fx, fy, cx, cy, r00..r22, tx, ty, tz, error]`, the
/// camera at the picture's full size, world to camera (COLMAP's axes); its sidecar
/// folder (camera.json, points.ply, solve.json, COLMAP text, Nuke .chan) in
/// `track.recipe`'s params ("out").
pub const CAMERA: &str = "track.camera";
pub const SAMPLES: &str = "track.samples";
pub const RECIPE: &str = "track.recipe";
pub const NAME: &str = "editbrain.name";

/// A track's samples: each `[frame, values...]`, in frame order.
pub type Samples = Vec<Vec<f64>>;

/// Samples from their JSON (anything not a list of number lists left out), in frame order.
pub fn parse(v: &Value) -> Samples {
    let mut out: Samples = v
        .as_array()
        .map(|a| a.iter().filter_map(|s| s.as_array().map(|n| n.iter().filter_map(Value::as_f64).collect::<Vec<_>>())).filter(|s| s.len() >= 2).collect())
        .unwrap_or_default();
    out.sort_by(|a, b| a[0].total_cmp(&b[0]));
    out.dedup_by(|a, b| a[0] == b[0]);
    out
}

/// `old` with `new` put in: the frames `new` covers (from its first to its last) replaced.
pub fn merge(old: &Samples, new: &Samples) -> Samples {
    if new.is_empty() {
        return old.clone();
    }
    let (lo, hi) = (new.first().unwrap()[0], new.last().unwrap()[0]);
    let mut out: Samples = old.iter().filter(|s| s[0] < lo || s[0] > hi).cloned().collect();
    out.extend(new.iter().cloned());
    out.sort_by(|a, b| a[0].total_cmp(&b[0]));
    out
}

/// A track's values at `frame` (a fraction between frames too): between two samples,
/// in a straight line; outside them, none (a track says nothing where it wasn't
/// tracked).
pub fn at(samples: &Samples, frame: f64) -> Option<Vec<f64>> {
    let i = samples.partition_point(|s| s[0] < frame);
    if let Some(s) = samples.get(i)
        && s[0] == frame
    {
        return Some(s[1..].to_vec());
    }
    let (a, b) = (samples.get(i.checked_sub(1)?)?, samples.get(i)?);
    let t = (frame - a[0]) / (b[0] - a[0]);
    Some(a[1..].iter().zip(&b[1..]).map(|(x, y)| x + (y - x) * t).collect())
}

/// The sample at or nearest before `frame` going forward (after it, going back): where
/// a pass resumes from.
pub fn nearest(samples: &Samples, frame: f64, forward: bool) -> Option<&Vec<f64>> {
    if forward { samples.iter().rev().find(|s| s[0] <= frame) } else { samples.iter().find(|s| s[0] >= frame) }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn s(v: &[&[f64]]) -> Samples {
        v.iter().map(|x| x.to_vec()).collect()
    }

    #[test]
    fn parses_in_frame_order_and_merges_a_run() {
        let a = parse(&serde_json::json!([[3, 0.3, 0.3, 1], [1, 0.1, 0.1, 1], [2, 0.2, 0.2, 1], "junk", [5]]));
        assert_eq!(a.iter().map(|x| x[0]).collect::<Vec<_>>(), vec![1.0, 2.0, 3.0]);
        let b = merge(&a, &s(&[&[2.0, 9.0, 9.0, 0.5], &[4.0, 8.0, 8.0, 0.5]]));
        assert_eq!(b.iter().map(|x| (x[0], x[1])).collect::<Vec<_>>(), vec![(1.0, 0.1), (2.0, 9.0), (4.0, 8.0)], "frames 2 to 4 replaced");
    }

    #[test]
    fn between_samples_in_a_line_and_nothing_outside() {
        let a = s(&[&[10.0, 0.0, 0.0, 1.0], &[20.0, 1.0, 0.5, 1.0]]);
        assert_eq!(at(&a, 15.0), Some(vec![0.5, 0.25, 1.0]));
        assert_eq!(at(&a, 10.0), Some(vec![0.0, 0.0, 1.0]));
        assert_eq!(at(&a, 9.0), None);
        assert_eq!(at(&a, 21.0), None);
        assert_eq!(nearest(&a, 15.0, true).map(|x| x[0]), Some(10.0));
        assert_eq!(nearest(&a, 15.0, false).map(|x| x[0]), Some(20.0));
    }
}
