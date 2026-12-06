//! Color LUTs a layer's picture goes through after its Y'CbCr matrix and before it is
//! blended: a clip's input space (camera log, HDR, wide gamut) baked to the working
//! space as a cube of R'G'B' to R'G'B'. Registered once for the process and named by
//! id, so a layer spec stays a small `Copy` value and every compositor (each monitor's,
//! the render queue's) uploads the same cube when it first needs it.

use std::collections::HashMap;
use std::sync::{Arc, Mutex, OnceLock};

/// A 3D LUT over `lo` to `hi` on each axis (a log picture's code values reach past 0
/// and 1): `size`³ entries, red fastest, then green, blue.
#[derive(Clone, Debug, PartialEq)]
pub struct Cube {
    pub size: u32,
    pub lo: f32,
    pub hi: f32,
    pub data: Vec<[f32; 3]>,
    /// The curve its entries are then encoded by.
    pub then: Then,
}

/// What follows a cube's lookup. An HDR curve is too steep near black to interpolate
/// between a cube's entries (PQ rises a tenth of its range in the first hundredth of a
/// picture's), so a cube into HDR holds light on a gentle curve, `light`, and the HDR
/// curve is worked out exactly from that, on the GPU as here. The gentle curve is
/// sRGB's, carried on above white: an ordinary picture's entries are then its own
/// values, which interpolate exactly.
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub enum Then {
    #[default]
    Nothing,
    /// Encoded as Rec. 2100 PQ.
    Pq,
    /// Encoded as Rec. 2100 HLG, for a display of 1000 cd/m².
    Hlg,
}

impl Then {
    /// What the layer's uniform says of it (m1.w): 1 a plain cube.
    pub fn code(self) -> f32 {
        match self {
            Then::Nothing => 1.0,
            Then::Pq => 2.0,
            Then::Hlg => 3.0,
        }
    }

    /// A cube's entry for light `l`, where 1 is reference white (203 cd/m²).
    pub fn light(l: f32) -> f32 {
        if l <= 0.003_130_8 { 12.92 * l.max(0.0) } else { 1.055 * l.powf(1.0 / 2.4) - 0.055 }
    }

    /// The looked-up entry encoded.
    pub fn encode(self, e: [f32; 3]) -> [f32; 3] {
        // Light as a share of 10 000 cd/m².
        let part = e.map(|v| {
            let v = v.max(0.0);
            0.0203 * if v <= 0.040_45 { v / 12.92 } else { ((v + 0.055) / 1.055).powf(2.4) }
        });
        match self {
            Then::Nothing => e,
            Then::Pq => part.map(|y| {
                let p = y.powf(0.159_301_76);
                ((0.835_937_5 + 18.851_563 * p) / (1.0 + 18.6875 * p)).powf(78.84375)
            }),
            Then::Hlg => {
                // Display light of a 1000 cd/m² screen back to the scene's (BT.2100's
                // inverse OOTF, gamma 1.2), then the OETF.
                let d = part.map(|y| (y * 10.0).min(1.0));
                let y = (0.2627 * d[0] + 0.6780 * d[1] + 0.0593 * d[2]).max(1e-9);
                let g = y.powf(-1.0 / 6.0);
                d.map(|v| {
                    let s = (v * g).min(1.0);
                    if s <= 1.0 / 12.0 { (3.0 * s).sqrt() } else { 0.178_832_77 * (12.0 * s - 0.284_668_92).ln() + 0.559_910_73 }
                })
            }
        }
    }
}

impl Cube {
    /// The cube of `f` sampled at `size` points along each axis from `lo` to `hi`.
    pub fn from_fn(size: u32, (lo, hi): (f32, f32), f: impl Fn([f32; 3]) -> [f32; 3]) -> Cube {
        let n = size as usize;
        let step = (hi - lo) / (size - 1) as f32;
        let mut data = Vec::with_capacity(n * n * n);
        for b in 0..n {
            for g in 0..n {
                for r in 0..n {
                    data.push(f([lo + r as f32 * step, lo + g as f32 * step, lo + b as f32 * step]));
                }
            }
        }
        Cube { size, lo, hi, data, then: Then::Nothing }
    }

    /// `from_fn` for an `f` that is slow (a transform solved for, not worked out), on
    /// every processor: its slices of blue shared out.
    pub fn from_fn_shared(size: u32, (lo, hi): (f32, f32), f: impl Fn([f32; 3]) -> [f32; 3] + Sync) -> Cube {
        let n = size as usize;
        let step = (hi - lo) / (size - 1) as f32;
        let mut data = vec![[0.0f32; 3]; n * n * n];
        let threads = std::thread::available_parallelism().map_or(4, |t| t.get()).min(n);
        let slices: Vec<(usize, &mut [[f32; 3]])> = data.chunks_mut(n * n).enumerate().collect();
        let work = std::sync::Mutex::new(slices);
        std::thread::scope(|s| {
            for _ in 0..threads {
                s.spawn(|| {
                    loop {
                        let Some((b, slice)) = work.lock().unwrap().pop() else { break };
                        for g in 0..n {
                            for r in 0..n {
                                slice[g * n + r] = f([lo + r as f32 * step, lo + g as f32 * step, lo + b as f32 * step]);
                            }
                        }
                    }
                });
            }
        });
        Cube { size, lo, hi, data, then: Then::Nothing }
    }

    /// What the GPU does with it: tetrahedral between the four entries around it (which
    /// keeps grays gray), the input clamped to the cube. The reference a shader's result
    /// is held to.
    pub fn apply(&self, c: [f32; 3]) -> [f32; 3] {
        let n = self.size as usize;
        let at = |r: usize, g: usize, b: usize| self.data[(b * n + g) * n + r];
        let pos = c.map(|v| ((v - self.lo) / (self.hi - self.lo)).clamp(0.0, 1.0) * (n - 1) as f32);
        let i = pos.map(|p| (p.floor() as usize).min(n - 2));
        let [fr, fg, fb] = [pos[0] - i[0] as f32, pos[1] - i[1] as f32, pos[2] - i[2] as f32];
        let c = |dr: usize, dg: usize, db: usize| at(i[0] + dr, i[1] + dg, i[2] + db);
        // The corners from (0,0,0) to (1,1,1) in the order the fractions fall.
        let (w, k) = if fr > fg {
            if fg > fb {
                ([1.0 - fr, fr - fg, fg - fb, fb], [c(0, 0, 0), c(1, 0, 0), c(1, 1, 0), c(1, 1, 1)])
            } else if fr > fb {
                ([1.0 - fr, fr - fb, fb - fg, fg], [c(0, 0, 0), c(1, 0, 0), c(1, 0, 1), c(1, 1, 1)])
            } else {
                ([1.0 - fb, fb - fr, fr - fg, fg], [c(0, 0, 0), c(0, 0, 1), c(1, 0, 1), c(1, 1, 1)])
            }
        } else if fb > fg {
            ([1.0 - fb, fb - fg, fg - fr, fr], [c(0, 0, 0), c(0, 0, 1), c(0, 1, 1), c(1, 1, 1)])
        } else if fb > fr {
            ([1.0 - fg, fg - fb, fb - fr, fr], [c(0, 0, 0), c(0, 1, 0), c(0, 1, 1), c(1, 1, 1)])
        } else {
            ([1.0 - fg, fg - fr, fr - fb, fb], [c(0, 0, 0), c(0, 1, 0), c(1, 1, 0), c(1, 1, 1)])
        };
        self.then.encode(std::array::from_fn(|ch| (0..4).map(|j| w[j] * k[j][ch]).sum()))
    }
}

/// Named as a view LUT: no cube, but the ACES output transform for Rec. 709 worked out
/// for each pixel (`color::aces::wgsl`), from a canvas of ACEScct.
pub const ACES_REC709: u32 = u32::MAX;

fn table() -> &'static Mutex<(u32, HashMap<u32, Arc<Cube>>)> {
    static T: OnceLock<Mutex<(u32, HashMap<u32, Arc<Cube>>)>> = OnceLock::new();
    T.get_or_init(|| Mutex::new((0, HashMap::new())))
}

/// Register a cube for layers to name; its id (never 0, which is none).
pub fn register(cube: Cube) -> u32 {
    let mut t = table().lock().unwrap();
    t.0 += 1;
    let id = t.0;
    t.1.insert(id, Arc::new(cube));
    id
}

pub fn get(id: u32) -> Option<Arc<Cube>> {
    table().lock().unwrap().1.get(&id).cloned()
}
