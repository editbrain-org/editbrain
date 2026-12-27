//! Stabilization (docs/compositing-audio-spec.md, step 9, its lean
//! scope): an item's picture held steady from a stabilize pass's track.
//!
//! The pass (python/pass_worker.py, kind "stabilize") writes how the picture moved from
//! its first frame to each, as a plane track does (`track.plane`: [frame, h0..h8,
//! confidence], fractions of the picture). Here each frame's motion is read as a
//! similarity about the picture's center (moved, turned, scaled), the path is smoothed
//! (a Gaussian over `smoothness` frames, as a line fitted at each frame so its ends follow
//! the path's trend and a steady pan stays a pan; or, locked, held at its mean: a
//! tripod's look), and the correction is the smoothed
//! path after the motion undone. `strength` (0 to 1, keyframeable as
//! "stabilize.strength") scales it. Framing "crop" zooms just enough that no frame shows
//! an edge (the worst frame's need, at most `max_zoom`); "none" leaves the edges showing.
//!
//! The correction goes into the item's Transform before its own (position, scale and
//! rotation still move it): exactly when the item's own scale is the same both ways, as
//! it is unless stretched. A corner pin replaces it. Worked out once a track version and
//! settings (cached), read at the frame its clip time is in its file, as tracks are.
//!
//! The item's settings are its `PROP` property: {"on", "track", "mode" ("smooth" |
//! "lock"), "model" (the pass's: "translation" | "similarity"), "smoothness" (1 to 120
//! frames), "strength", "framing" ("crop" | "none"), "max_zoom" (1 to 2)}.

use text::tx;
use anyhow::{Result, anyhow, bail, ensure};
use serde_json::{Value, json};
use std::collections::HashMap;
use std::sync::{Arc, Mutex};

pub const PROP: &str = "editbrain.stabilize";
pub const STRENGTH_KEY: &str = "stabilize.strength";

#[derive(Clone, Debug, PartialEq)]
pub struct Settings {
    pub on: bool,
    pub track: u64,
    pub lock: bool,
    pub similarity: bool,
    pub smoothness: f64,
    pub strength: f64,
    pub crop: bool,
    pub max_zoom: f64,
}

impl Default for Settings {
    fn default() -> Settings {
        Settings { on: true, track: 0, lock: false, similarity: true, smoothness: 30.0, strength: 1.0, crop: true, max_zoom: 1.1 }
    }
}

impl Settings {
    /// An item's, if it has any.
    pub fn of(props: &timeline::Props) -> Option<Settings> {
        let v = props.get(PROP).and_then(|v| serde_json::to_value(v).ok())?;
        Settings::default().merged(&v).ok()
    }

    /// These with `v`'s fields set (each checked).
    pub fn merged(&self, v: &Value) -> Result<Settings> {
        let mut s = self.clone();
        let m = v.as_object().ok_or_else(|| anyhow!(tx!("stabilize settings are a JSON object")))?;
        for (k, x) in m {
            let num = |lo: f64, hi: f64| -> Result<f64> {
                let n = x.as_f64().ok_or_else(|| anyhow!(tx!("{k} is a number")))?;
                ensure!((lo..=hi).contains(&n), tx!("{k} runs from {lo} to {hi}"));
                Ok(n)
            };
            let word = || x.as_str().ok_or_else(|| anyhow!(tx!("{k} is a word")));
            match k.as_str() {
                "on" => s.on = x.as_bool().ok_or_else(|| anyhow!(tx!("on is true or false")))?,
                "track" => s.track = x.as_u64().ok_or_else(|| anyhow!(tx!("track is a track annotation's id")))?,
                "mode" => {
                    s.lock = match word()? {
                        "smooth" => false,
                        "lock" => true,
                        w => bail!(tx!("mode is smooth or lock, not {w:?}")),
                    }
                }
                "model" => {
                    s.similarity = match word()? {
                        "similarity" => true,
                        "translation" => false,
                        w => bail!(tx!("model is translation or similarity, not {w:?}")),
                    }
                }
                "smoothness" => s.smoothness = num(1.0, 120.0)?,
                "strength" => s.strength = num(0.0, 1.0)?,
                "framing" => {
                    s.crop = match word()? {
                        "crop" => true,
                        "none" => false,
                        w => bail!(tx!("framing is crop or none, not {w:?}")),
                    }
                }
                "max_zoom" => s.max_zoom = num(1.0, 2.0)?,
                _ => bail!(tx!("stabilize has no setting {k:?}: on, track, mode, model, smoothness, strength, framing, max_zoom")),
            }
        }
        Ok(s)
    }

    pub fn to_json(&self) -> Value {
        json!({"on": self.on, "track": self.track, "mode": if self.lock { "lock" } else { "smooth" }, "model": if self.similarity { "similarity" } else { "translation" },
               "smoothness": self.smoothness, "strength": self.strength, "framing": if self.crop { "crop" } else { "none" }, "max_zoom": self.max_zoom})
    }
}

/// A frame's motion or correction about the picture's center: moved (x, y pixels), turned
/// (radians, clockwise on screen) and scaled (its log).
pub type Sim = [f64; 4];

/// p -> c + t + s R (p - c), as a 2x3 matrix.
fn matrix(m: &Sim, c: [f64; 2]) -> [f64; 6] {
    let s = m[3].exp();
    let (sn, cs) = m[2].sin_cos();
    let (a, b) = (s * cs, s * sn);
    [a, -b, c[0] + m[0] - a * c[0] + b * c[1], b, a, c[1] + m[1] - b * c[0] - a * c[1]]
}

fn apply(m: &[f64; 6], p: [f64; 2]) -> [f64; 2] {
    [m[0] * p[0] + m[1] * p[1] + m[2], m[3] * p[0] + m[4] * p[1] + m[5]]
}

fn compose(a: &[f64; 6], b: &[f64; 6]) -> [f64; 6] {
    // a after b.
    [
        a[0] * b[0] + a[1] * b[3],
        a[0] * b[1] + a[1] * b[4],
        a[0] * b[2] + a[1] * b[5] + a[2],
        a[3] * b[0] + a[4] * b[3],
        a[3] * b[1] + a[4] * b[4],
        a[3] * b[2] + a[4] * b[5] + a[5],
    ]
}

fn invert(m: &[f64; 6]) -> [f64; 6] {
    let det = m[0] * m[4] - m[1] * m[3];
    let (a, b, c, d) = (m[4] / det, -m[1] / det, -m[3] / det, m[0] / det);
    [a, b, -(a * m[2] + b * m[5]), c, d, -(c * m[2] + d * m[5])]
}

/// A 2x3 similarity back to its parts about `c`.
fn parts(m: &[f64; 6], c: [f64; 2]) -> Sim {
    let p = apply(m, c);
    [p[0] - c[0], p[1] - c[1], m[3].atan2(m[0]), m[0].hypot(m[3]).ln()]
}

/// What a stabilize track says, worked out for a picture `size` big.
#[derive(Debug)]
pub struct Correction {
    /// The file frame of `per[0]`.
    pub first: i64,
    /// Each frame's motion from the first (as found), its smoothed path and the
    /// correction (all about the picture's center, pixels of `size`).
    pub motion: Vec<Sim>,
    pub smooth: Vec<Sim>,
    pub per: Vec<Sim>,
    /// The zoom the crop needs to hide every frame's edges, and the zoom used (at most
    /// max_zoom; 1 with framing "none").
    pub need: f64,
    pub zoom: f64,
    pub size: [f64; 2],
}

/// The samples' motion as similarities about the picture's center, a frame each from the
/// first to the last (gaps filled in a line), angles unwrapped. Translation keeps only the
/// move.
fn motions(samples: &[Vec<f64>], size: [f64; 2], similarity: bool) -> Option<(i64, Vec<Sim>)> {
    let (w, h) = (size[0], size[1]);
    let c = [w / 2.0, h / 2.0];
    let mut got: Vec<(i64, Sim)> = Vec::new();
    for s in samples {
        if s.len() < 10 || s[1..10].iter().any(|x| !x.is_finite()) {
            continue;
        }
        // In pixels: S H S^-1, S = diag(w, h).
        let f = |i: usize| s[1 + i];
        let m = [f(0) / f(8), f(1) * w / h / f(8), f(2) * w / f(8), f(3) * h / w / f(8), f(4) / f(8), f(5) * h / f(8)];
        let mut p = parts(&m, c);
        if !similarity {
            p[2] = 0.0;
            p[3] = 0.0;
        }
        got.push((s[0].round() as i64, p));
    }
    got.sort_by_key(|g| g.0);
    got.dedup_by_key(|g| g.0);
    let (first, last) = (got.first()?.0, got.last()?.0);
    let mut out: Vec<Sim> = Vec::with_capacity((last - first + 1) as usize);
    for w in got.windows(2) {
        let ((f0, a), (f1, b)) = (w[0], w[1]);
        for f in f0..f1 {
            let k = (f - f0) as f64 / (f1 - f0) as f64;
            out.push(std::array::from_fn(|i| a[i] + (b[i] - a[i]) * k));
        }
    }
    out.push(got.last()?.1);
    // Angles carried on past a half turn.
    for i in 1..out.len() {
        let d = out[i][2] - out[i - 1][2];
        out[i][2] -= (d / std::f64::consts::TAU).round() * std::f64::consts::TAU;
    }
    Some((first, out))
}

/// A Gaussian over `smoothness` frames (sigma half of it), as a straight line fitted at
/// each frame to the frames about it, weighted by the Gaussian: in the middle of the
/// path the same as the Gaussian itself; near its ends, where there are fewer frames on
/// one side, the line follows the path's trend there. A steady move (a pan) stays exactly
/// as it is. (Reflecting the path through its end frames instead kept their shake: the
/// last frame had none of it taken out.)
fn smoothed(path: &[Sim], smoothness: f64) -> Vec<Sim> {
    let n = path.len() as i64;
    if n < 3 {
        return path.to_vec();
    }
    let sigma = (smoothness / 2.0).max(0.5);
    let r = (3.0 * sigma).ceil() as i64;
    (0..n)
        .map(|i| {
            let (mut sw, mut sd, mut sdd) = (0.0, 0.0, 0.0);
            let (mut a, mut b) = ([0.0; 4], [0.0; 4]);
            for k in (i - r).max(0)..=(i + r).min(n - 1) {
                let d = (k - i) as f64;
                let w = (-0.5 * (d / sigma).powi(2)).exp();
                sw += w;
                sd += w * d;
                sdd += w * d * d;
                for j in 0..4 {
                    a[j] += w * path[k as usize][j];
                    b[j] += w * d * path[k as usize][j];
                }
            }
            let det = sw * sdd - sd * sd;
            // The line's value at this frame (its intercept); a lone frame in reach: as is.
            std::array::from_fn(|j| if det.abs() < 1e-12 { path[i as usize][j] } else { (sdd * a[j] - sd * b[j]) / det })
        })
        .collect()
}

impl Correction {
    pub fn of(samples: &[Vec<f64>], size: [f64; 2], s: &Settings) -> Option<Correction> {
        let c = [size[0] / 2.0, size[1] / 2.0];
        let (first, motion) = motions(samples, size, s.similarity)?;
        let smooth: Vec<Sim> = if s.lock {
            let n = motion.len() as f64;
            let mean: Sim = std::array::from_fn(|j| motion.iter().map(|m| m[j]).sum::<f64>() / n);
            vec![mean; motion.len()]
        } else {
            smoothed(&motion, s.smoothness)
        };
        // Where the picture is shown: the smoothed path after its motion undone.
        let per: Vec<Sim> = motion.iter().zip(&smooth).map(|(m, sm)| parts(&compose(&matrix(sm, c), &invert(&matrix(m, c))), c)).collect();
        let need = per.iter().map(|p| need_zoom(p, size)).fold(1.0, f64::max);
        let zoom = if s.crop { need.min(s.max_zoom) } else { 1.0 };
        Some(Correction { first, motion, smooth, per, need, zoom, size })
    }

    /// The correction at file frame `f` (between frames in a line; held past the ends),
    /// scaled by `strength`.
    pub fn at(&self, f: f64, strength: f64) -> Sim {
        let x = (f - self.first as f64).clamp(0.0, (self.per.len() - 1) as f64);
        let (i, k) = (x.floor() as usize, x.fract());
        let (a, b) = (self.per[i], self.per[(i + 1).min(self.per.len() - 1)]);
        std::array::from_fn(|j| (a[j] + (b[j] - a[j]) * k) * strength)
    }
}

/// How far a frame with correction `p` must be zoomed about the center so its picture
/// covers the whole of its own rectangle (no edge showing).
pub fn need_zoom(p: &Sim, size: [f64; 2]) -> f64 {
    let c = [size[0] / 2.0, size[1] / 2.0];
    let inv = invert(&matrix(p, c));
    let corners = [[0.0, 0.0], [size[0], 0.0], [size[0], size[1]], [0.0, size[1]]];
    let covered = |z: f64| {
        corners.iter().all(|q| {
            let back = apply(&inv, [c[0] + (q[0] - c[0]) / z, c[1] + (q[1] - c[1]) / z]);
            back[0] >= -1e-6 && back[0] <= size[0] + 1e-6 && back[1] >= -1e-6 && back[1] <= size[1] + 1e-6
        })
    };
    if covered(1.0) {
        return 1.0;
    }
    let (mut lo, mut hi) = (1.0, 4.0);
    if !covered(hi) {
        return hi;
    }
    for _ in 0..40 {
        let mid = (lo + hi) / 2.0;
        if covered(mid) { hi = mid } else { lo = mid }
    }
    hi
}

/// Transform `tr` (the item's own, at this frame) with correction `p` and `zoom` put
/// before it, for a picture placed at `rect` whose correction was worked out at `size`.
pub fn transformed(tr: media::composite::Transform, p: &Sim, zoom: f64, rect: [f32; 4], size: [f64; 2]) -> media::composite::Transform {
    if tr.corners.is_some() {
        return tr;
    }
    let k = rect[2] as f64 / size[0];
    let c0 = [rect[0] as f64 + rect[2] as f64 / 2.0, rect[1] as f64 + rect[3] as f64 / 2.0];
    // The correction on the placed picture, the zoom about its center after it.
    let q: Sim = [p[0] * k * zoom, p[1] * k * zoom, p[2], p[3] + zoom.ln()];
    let cm = matrix(&q, c0);
    let a = [c0[0] + tr.anchor[0] as f64, c0[1] + tr.anchor[1] as f64];
    let to = tr.forward(rect, { let v = apply(&cm, a); [v[0] as f32, v[1] as f32] });
    let mut out = tr;
    let s = q[3].exp() as f32;
    out.scale = [tr.scale[0] * s, tr.scale[1] * s];
    // A flip one way turns the correction the other way.
    let sign = if tr.flip[0] != tr.flip[1] { -1.0 } else { 1.0 };
    out.rotation = tr.rotation + (sign * q[2].to_degrees()) as f32;
    out.position = [to[0] - a[0] as f32, to[1] - a[1] as f32];
    out
}

/// Corrections worked out, by (track, its samples' hash, settings, size).
static CACHE: Mutex<Option<HashMap<(u64, u64, String, [u64; 2]), Arc<Correction>>>> = Mutex::new(None);

fn hash_samples(samples: &[Vec<f64>]) -> u64 {
    use std::hash::{Hash, Hasher};
    let mut h = std::collections::hash_map::DefaultHasher::new();
    for s in samples {
        for x in s {
            x.to_bits().hash(&mut h);
        }
    }
    h.finish()
}

/// Item settings `s`'s correction for a picture `size` big, from its track in `project`
/// (None: off, no track, or nothing found yet).
pub fn correction(project: &timeline::Project, s: &Settings, size: [f64; 2]) -> Option<Arc<Correction>> {
    if !s.on || s.track == 0 {
        return None;
    }
    let a = project.annotations.get(&s.track)?;
    if a.kind != timeline::tracks::PLANE {
        return None;
    }
    let samples = a.props.get(timeline::tracks::SAMPLES).and_then(|v| serde_json::to_value(v).ok()).map(|v| timeline::tracks::parse(&v)).unwrap_or_default();
    if samples.is_empty() {
        return None;
    }
    let key = (s.track, hash_samples(&samples), s.to_json().to_string(), [size[0].to_bits(), size[1].to_bits()]);
    let mut cache = CACHE.lock().ok()?;
    let map = cache.get_or_insert_with(HashMap::new);
    if let Some(c) = map.get(&key) {
        return Some(c.clone());
    }
    let c = Arc::new(Correction::of(&samples, size, s)?);
    if map.len() > 64 {
        map.clear();
    }
    map.insert(key, c.clone());
    Some(c)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn sample(f: i64, m: &Sim, size: [f64; 2]) -> Vec<f64> {
        // The 2x3 in pixels back to fractions: S^-1 M S.
        let c = [size[0] / 2.0, size[1] / 2.0];
        let p = matrix(m, c);
        let (w, h) = (size[0], size[1]);
        vec![f as f64, p[0], p[1] * h / w, p[2] / w, p[3] * w / h, p[4], p[5] / h, 0.0, 0.0, 1.0, 1.0]
    }

    #[test]
    fn a_shake_is_taken_out_and_a_pan_kept() {
        let size = [1920.0, 1080.0];
        let truth = |f: f64| -> Sim { [2.0 * f + 6.0 * (f * 1.3).sin(), 5.0 * (f * 1.7).sin(), 0.01 * (f * 0.9).sin(), 0.0] };
        let samples: Vec<Vec<f64>> = (0..96).map(|f| sample(f, &truth(f as f64), size)).collect();
        let c = Correction::of(&samples, size, &Settings::default()).unwrap();
        // The motion read back as it was made.
        for f in [0usize, 40, 95] {
            let t = truth(f as f64);
            assert!((0..3).all(|j| (c.motion[f][j] - t[j]).abs() < 1e-6), "frame {f}: {:?} against {:?}", c.motion[f], t);
        }
        // What is left after the correction is near the pan alone: on every frame, the
        // ends too (where reflecting the path through its end frames kept their shake).
        let cc = [960.0, 540.0];
        let (mut err, mut worst) = (0.0, 0.0f64);
        for f in 0..96 {
            let shown = compose(&matrix(&c.per[f], cc), &matrix(&c.motion[f], cc));
            let p = apply(&shown, cc);
            let e = (p[0] - (cc[0] + 2.0 * f as f64)).powi(2) + (p[1] - cc[1]).powi(2);
            err += e;
            worst = worst.max(e.sqrt());
        }
        let rms = (err / 96.0).sqrt();
        assert!(rms < 1.0 && worst < 2.5, "residual {rms:.3} px, worst {worst:.3} px");
        // A steady pan alone is kept exactly.
        let pan: Vec<Sim> = (0..96).map(|f| [2.0 * f as f64, -0.5 * f as f64, 0.001 * f as f64, 0.0]).collect();
        assert!(smoothed(&pan, 30.0).iter().zip(&pan).all(|(a, b)| (0..4).all(|j| (a[j] - b[j]).abs() < 1e-9)));
        assert!(c.need > 1.0 && c.zoom <= 1.1, "{} {}", c.need, c.zoom);
    }

    #[test]
    fn locked_every_frame_shows_the_same() {
        let size = [1920.0, 1080.0];
        let samples: Vec<Vec<f64>> = (0..50).map(|f| sample(f, &[3.0 * (f as f64).sin(), 2.0 * (f as f64 * 0.7).cos(), 0.0, 0.0], size)).collect();
        let s = Settings { lock: true, ..Settings::default() };
        let c = Correction::of(&samples, size, &s).unwrap();
        let cc = [960.0, 540.0];
        let p0 = apply(&compose(&matrix(&c.per[0], cc), &matrix(&c.motion[0], cc)), cc);
        for f in 1..50 {
            let p = apply(&compose(&matrix(&c.per[f], cc), &matrix(&c.motion[f], cc)), cc);
            assert!((p[0] - p0[0]).abs() < 1e-9 && (p[1] - p0[1]).abs() < 1e-9);
        }
    }

    #[test]
    fn the_correction_goes_before_the_items_own_transform() {
        use media::composite::Transform;
        let rect = [0.0f32, 0.0, 1920.0, 1080.0];
        let size = [1920.0, 1080.0];
        let own = Transform { position: [100.0, -40.0], scale: [1.5, 1.5], rotation: 10.0, anchor: [30.0, 20.0], ..Transform::default() };
        let p: Sim = [12.0, -7.0, 0.02, 0.01];
        let t = transformed(own, &p, 1.05, rect, size);
        let c = [960.0, 540.0];
        let q: Sim = [p[0] * 1.05, p[1] * 1.05, p[2], p[3] + 1.05f64.ln()];
        for pt in [[0.0, 0.0], [1920.0, 0.0], [700.0, 900.0]] {
            let first = apply(&matrix(&q, c), pt);
            let want = own.forward(rect, [first[0] as f32, first[1] as f32]);
            let got = t.forward(rect, [pt[0] as f32, pt[1] as f32]);
            assert!((want[0] - got[0]).abs() < 0.05 && (want[1] - got[1]).abs() < 0.05, "{pt:?}: {want:?} {got:?}");
        }
    }
}
