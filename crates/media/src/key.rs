//! Keyers (docs/compositing-audio-spec.md, "Keying"): a matte pulled from the item's own
//! picture, after its correction and effects, as a source of its matte stack. Three:
//!
//! - **Chroma**: how far each pixel's chroma (Rec. 709 Cb, Cr of its R'G'B') is from the
//!   key color's, as a share of the key color's own chroma (its strength): 0 at the key
//!   color, 1 as far from it as a gray of its brightness is. Within `tolerance` the pixel
//!   goes; past `tolerance + softness` it stays; between, a straight ramp. A distance in
//!   the chroma plane, not a hue angle, because it moves in step with how much of the
//!   screen is mixed into a pixel: an edge pixel that is a share a of the subject keys to
//!   a, so soft edges, hair and motion blur come out right. Only pixels whose own chroma
//!   (as a share of the key's) is inside `saturation` and whose brightness is inside
//!   `brightness` can go, each window's edges ramped by the softness.
//! - **Luma**: kept where Rec. 709 luma (transparent counting as black) is between the two
//!   `brightness` thresholds, each edge ramped over the softness (invert the source to key
//!   the band out).
//! - **Difference**: kept where the picture differs from a clean plate (a reference
//!   picture of the same size; color, as the distance between R'G'B' over √3, or
//!   brightness alone) by more than `tolerance`, ramped over the softness.
//!
//! Then `clip` (black and white points: the matte stretched so `clip[0]` is 0 and `clip[1]`
//! 1) and the refinement every matte picture has (matte::images::refine_values: grow or
//! shrink, blur, gamma), in the picture's own pixels. `pull` is the CPU reference the
//! compositor's key passes are held to.

use crate::matte::images::refine_values;

/// Which keyer.
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub enum Keyer {
    #[default]
    Chroma,
    Luma,
    Difference,
}

impl Keyer {
    pub const ALL: [Keyer; 3] = [Keyer::Chroma, Keyer::Luma, Keyer::Difference];

    pub fn name(self) -> &'static str {
        match self {
            Keyer::Chroma => "chroma",
            Keyer::Luma => "luma",
            Keyer::Difference => "difference",
        }
    }

    pub fn parse(s: &str) -> Option<Keyer> {
        Keyer::ALL.into_iter().find(|k| k.name() == s)
    }

    pub fn code(self) -> u32 {
        self as u32
    }
}

/// A key's settings.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct Key {
    pub keyer: Keyer,
    /// The chroma key's color, R'G'B' 0 to 1.
    pub colour: [f32; 3],
    /// Chroma: the distance from the key color (a share of its strength) that still goes;
    /// difference: the difference that still goes (0 to 1).
    pub tolerance: f32,
    /// The ramp's width past the tolerance (and at each window's edges).
    pub softness: f32,
    /// Chroma: the pixel saturations (shares of the key's) that can go.
    pub saturation: [f32; 2],
    /// Chroma: the brightnesses that can go; luma: the band kept.
    pub brightness: [f32; 2],
    /// The matte's black and white points.
    pub clip: [f32; 2],
    /// Refinement, in the picture's pixels: grow (below 0 shrink), blur (a gaussian's
    /// sigma), and the matte's gamma.
    pub grow: f32,
    pub blur: f32,
    pub gamma: f32,
    /// Difference: compare brightness alone, not color.
    pub luma_only: bool,
    /// Difference: the clean plate (media::key::plates), 0 for none; and the clip file's
    /// frame it is (below 0: none chosen).
    pub plate: u64,
    pub plate_frame: i64,
}

impl Default for Key {
    fn default() -> Key {
        Key {
            keyer: Keyer::Chroma,
            colour: [0.0, 177.0 / 255.0, 64.0 / 255.0],
            tolerance: 0.3,
            softness: 0.3,
            saturation: [0.0, 10.0],
            brightness: [0.0, 1.0],
            clip: [0.0, 1.0],
            grow: 0.0,
            blur: 0.0,
            gamma: 1.0,
            luma_only: false,
            plate: 0,
            plate_frame: -1,
        }
    }
}

pub const LUMA: [f32; 3] = [0.2126, 0.7152, 0.0722];

fn luma(c: [f32; 3]) -> f32 {
    LUMA[0] * c[0] + LUMA[1] * c[1] + LUMA[2] * c[2]
}

/// Rec. 709 Cb, Cr of R'G'B' `c`.
pub fn chroma(c: [f32; 3]) -> [f32; 2] {
    let y = luma(c);
    [(c[2] - y) / 1.8556, (c[0] - y) / 1.5748]
}

/// 0 below `a`, 1 from `b`, straight between (a step at `a` when they meet).
fn ramp(x: f32, a: f32, b: f32) -> f32 {
    ((x - a) / (b - a).max(1e-5)).clamp(0.0, 1.0)
}

impl Key {
    /// The matte at one pixel, before its refinement: R'G'B' `c` (premultiplied; alpha
    /// `a`), the clean plate's `r` there (difference).
    pub fn value(&self, c: [f32; 3], a: f32, r: [f32; 3]) -> f32 {
        let s = self.softness.max(0.0);
        let v = match self.keyer {
            Keyer::Chroma => {
                // Straight color (a transparent pixel has none: nothing to key).
                if a <= 0.0 {
                    return 0.0;
                }
                let c = [c[0] / a, c[1] / a, c[2] / a];
                let k = chroma(self.colour);
                let strength = (k[0] * k[0] + k[1] * k[1]).sqrt().max(1e-4);
                let p = chroma(c);
                let d = ((p[0] - k[0]).powi(2) + (p[1] - k[1]).powi(2)).sqrt() / strength;
                let near = 1.0 - ramp(d, self.tolerance, self.tolerance + s);
                let sat = (p[0] * p[0] + p[1] * p[1]).sqrt() / strength;
                let y = luma(c);
                let within = |x: f32, w: [f32; 2]| ramp(x, w[0] - s, w[0]) * (1.0 - ramp(x, w[1], w[1] + s));
                1.0 - near * within(sat, self.saturation) * within(y, self.brightness)
            }
            Keyer::Luma => {
                let y = luma(c);
                ramp(y, self.brightness[0], self.brightness[0] + s) * (1.0 - ramp(y, self.brightness[1], self.brightness[1] + s))
            }
            Keyer::Difference => {
                let d = if self.luma_only {
                    (luma(c) - luma(r)).abs()
                } else {
                    ((c[0] - r[0]).powi(2) + (c[1] - r[1]).powi(2) + (c[2] - r[2]).powi(2)).sqrt() / 3f32.sqrt()
                };
                ramp(d, self.tolerance, self.tolerance + s)
            }
        };
        ramp(v, self.clip[0], self.clip[1])
    }

    /// The matte pulled from a picture `w` by `h` (premultiplied R'G'B'A, row by row),
    /// `plate` the clean plate's pixels (difference; the same size), refined: the CPU
    /// reference.
    pub fn pull(&self, px: &[[f32; 4]], w: usize, h: usize, plate: Option<&[[f32; 4]]>) -> Vec<f32> {
        let v: Vec<f32> = px
            .iter()
            .enumerate()
            .map(|(i, p)| {
                let r = plate.and_then(|q| q.get(i)).map_or([0.0; 3], |q| [q[0], q[1], q[2]]);
                self.value([p[0], p[1], p[2]], p[3], r)
            })
            .collect();
        refine_values(v, w, h, self.grow, self.blur, self.gamma)
    }

    /// Whether it needs passes beyond the pull (refinement).
    pub fn refined(&self) -> bool {
        self.grow != 0.0 || self.blur > 0.0 || (self.gamma - 1.0).abs() > 1e-6
    }
}

/// Clean plates (a difference key's reference pictures), by id: premultiplied R'G'B'A.
pub mod plates {
    use std::collections::HashMap;
    use std::hash::{Hash, Hasher};
    use std::sync::{Arc, Mutex, OnceLock};

    #[derive(Debug, PartialEq)]
    pub struct Plate {
        pub w: usize,
        pub h: usize,
        pub px: Vec<[f32; 4]>,
    }

    fn registry() -> &'static Mutex<HashMap<u64, Arc<Plate>>> {
        static R: OnceLock<Mutex<HashMap<u64, Arc<Plate>>>> = OnceLock::new();
        R.get_or_init(|| Mutex::new(HashMap::new()))
    }

    /// `plate` kept under `key` (what names it: its clip and frame); its id (never 0).
    pub fn put(key: &str, plate: Plate) -> u64 {
        let mut h = std::collections::hash_map::DefaultHasher::new();
        key.hash(&mut h);
        let id = h.finish().max(1);
        let mut r = registry().lock().unwrap_or_else(|e| e.into_inner());
        if r.len() > 64 {
            r.clear();
        }
        r.insert(id, Arc::new(plate));
        id
    }

    pub fn get(id: u64) -> Option<Arc<Plate>> {
        registry().lock().unwrap_or_else(|e| e.into_inner()).get(&id).cloned()
    }

    /// The id `key` would have (whether or not it is kept).
    pub fn id_of(key: &str) -> u64 {
        let mut h = std::collections::hash_map::DefaultHasher::new();
        key.hash(&mut h);
        h.finish().max(1)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_chroma_key_takes_an_edge_by_its_share_of_the_screen() {
        // A flat subject over the screen: with no tolerance and the softness the subject's
        // distance, a pixel that is a share a of the subject keys to exactly a.
        let screen = [0.0, 177.0 / 255.0, 64.0 / 255.0];
        let subject = [0.85, 0.45, 0.3];
        let k = chroma(screen);
        let strength = (k[0] * k[0] + k[1] * k[1]).sqrt();
        let p = chroma(subject);
        let d = ((p[0] - k[0]).powi(2) + (p[1] - k[1]).powi(2)).sqrt() / strength;
        let key = Key { colour: screen, tolerance: 0.0, softness: d, ..Key::default() };
        for a in [0.0f32, 0.1, 0.25, 0.5, 0.75, 0.9, 1.0] {
            let c = [0, 1, 2].map(|i| subject[i] * a + screen[i] * (1.0 - a));
            assert!((key.value(c, 1.0, [0.0; 3]) - a).abs() < 1e-5, "a {a}: {}", key.value(c, 1.0, [0.0; 3]));
        }
        // Outside the brightness window nothing goes.
        let dark = Key { brightness: [0.8, 1.0], softness: 0.01, ..key };
        assert_eq!(dark.value(screen, 1.0, [0.0; 3]), 1.0);
    }

    #[test]
    fn luma_and_difference_keys() {
        let luma = Key { keyer: Keyer::Luma, brightness: [0.2, 0.8], softness: 0.1, ..Key::default() };
        assert_eq!(luma.value([0.1, 0.1, 0.1], 1.0, [0.0; 3]), 0.0);
        assert_eq!(luma.value([0.5, 0.5, 0.5], 1.0, [0.0; 3]), 1.0);
        assert!((luma.value([0.25, 0.25, 0.25], 1.0, [0.0; 3]) - 0.5).abs() < 1e-5);
        let diff = Key { keyer: Keyer::Difference, tolerance: 0.1, softness: 0.1, ..Key::default() };
        assert_eq!(diff.value([0.5, 0.5, 0.5], 1.0, [0.5, 0.5, 0.52]), 0.0);
        assert_eq!(diff.value([0.9, 0.2, 0.1], 1.0, [0.5, 0.5, 0.5]), 1.0);
        let clipped = Key { clip: [0.2, 0.6], ..luma };
        assert!((clipped.value([0.25, 0.25, 0.25], 1.0, [0.0; 3]) - 0.75).abs() < 1e-5);
    }
}
