//! Generated pictures on the title model: a [`Fill`] covers the whole frame with one
//! color or a gradient between color stops, linear at any angle or radial. Gradients
//! are worked out in floating point and dithered to 8 bits (triangular noise of one
//! step, the same for a pixel every time it is drawn), so they never band and a render
//! is the same each time.

use serde::{Deserialize, Serialize};

use crate::Colour;

#[derive(Clone, Copy, Debug, Default, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum FillKind {
    /// The first stop's color, everywhere.
    #[default]
    Solid,
    /// From the first stop to the last along `angle`, corner to corner of the frame.
    Linear,
    /// From the first stop at `centre` out to the last at `radius`.
    Radial,
}

/// A color at a place along a gradient, 0 its start and 1 its end.
#[derive(Clone, Copy, Debug, PartialEq, Serialize, Deserialize)]
pub struct Stop {
    pub colour: Colour,
    #[serde(default)]
    pub at: f64,
}

/// A whole-frame fill: one color, or a gradient between `stops`.
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
#[serde(default)]
pub struct Fill {
    pub kind: FillKind,
    /// At least one; a gradient between two or more, in order of `at`.
    pub stops: Vec<Stop>,
    /// A linear gradient's direction, degrees: 0 left to right, 90 top to bottom.
    pub angle: f64,
    /// A radial gradient's center, as fractions of the frame's width and height.
    pub centre: [f64; 2],
    /// A radial gradient's reach, as a fraction of half the frame's diagonal.
    pub radius: f64,
}

impl Default for Fill {
    fn default() -> Fill {
        Fill { kind: FillKind::Solid, stops: vec![Stop { colour: Colour::BLACK, at: 0.0 }], angle: 0.0, centre: [0.5, 0.5], radius: 1.0 }
    }
}

impl Fill {
    pub fn check(&self) -> Result<(), String> {
        if self.stops.is_empty() {
            return Err("a fill needs a color (stops)".into());
        }
        if self.stops.len() > 64 {
            return Err("a fill has at most 64 stops".into());
        }
        if self.kind != FillKind::Solid && self.stops.len() < 2 {
            return Err("a gradient needs two or more stops".into());
        }
        for (i, s) in self.stops.iter().enumerate() {
            if !(0.0..=1.0).contains(&s.at) {
                return Err(format!("stops[{i}].at is {}: it goes from 0 to 1", s.at));
            }
        }
        if self.stops.windows(2).any(|w| w[1].at < w[0].at) {
            return Err("a fill's stops go in order of at".into());
        }
        if !self.angle.is_finite() || self.angle.abs() > 3600.0 {
            return Err(format!("fill.angle is {}: it goes from -3600 to 3600", self.angle));
        }
        if self.centre.iter().any(|c| !c.is_finite() || c.abs() > 10.0) {
            return Err("fill.centre goes from -10 to 10".into());
        }
        if !(0.001..=100.0).contains(&self.radius) {
            return Err(format!("fill.radius is {}: it goes from 0.001 to 100", self.radius));
        }
        Ok(())
    }

    /// The color (0 to 1, encoded) at `t` along the gradient: the stops' colors mixed
    /// between the two either side, the ends held beyond them.
    fn at(&self, t: f64) -> [f32; 3] {
        let s = &self.stops;
        let n = s.partition_point(|x| x.at <= t);
        if n == 0 {
            return s[0].colour.unit();
        }
        if n == s.len() {
            return s[n - 1].colour.unit();
        }
        let (a, b) = (&s[n - 1], &s[n]);
        let k = if b.at > a.at { ((t - a.at) / (b.at - a.at)) as f32 } else { 1.0 };
        let (ca, cb) = (a.colour.unit(), b.colour.unit());
        [0, 1, 2].map(|i| ca[i] + (cb[i] - ca[i]) * k)
    }

    /// Where pixel (x, y)'s center is along the gradient, on a `w` by `h` canvas.
    fn place(&self, x: f64, y: f64, w: f64, h: f64) -> f64 {
        match self.kind {
            FillKind::Solid => 0.0,
            FillKind::Linear => {
                // From the corner it leaves to the corner it reaches, along the angle.
                let (sin, cos) = self.angle.to_radians().sin_cos();
                let half = (w * cos.abs() + h * sin.abs()) / 2.0;
                ((x - w / 2.0) * cos + (y - h / 2.0) * sin + half) / (2.0 * half).max(1e-9)
            }
            FillKind::Radial => {
                let (cx, cy) = (self.centre[0] * w, self.centre[1] * h);
                let reach = self.radius * (w * w + h * h).sqrt() / 2.0;
                ((x - cx).powi(2) + (y - cy).powi(2)).sqrt() / reach.max(1e-9)
            }
        }
    }

    /// The whole canvas as 8-bit R'G'B'A, straight alpha `alpha` (0 to 255).
    pub fn draw(&self, canvas: (u32, u32), alpha: u8) -> Vec<u8> {
        let (w, h) = canvas;
        let mut rgba = vec![0u8; (w as usize) * (h as usize) * 4];
        if self.kind == FillKind::Solid || self.stops.iter().all(|s| s.colour == self.stops[0].colour) {
            let [r, g, b] = self.stops[0].colour.0;
            for px in rgba.chunks_exact_mut(4) {
                px.copy_from_slice(&[r, g, b, alpha]);
            }
            return rgba;
        }
        let (fw, fh) = (w as f64, h as f64);
        for (y, row) in rgba.chunks_exact_mut((w * 4) as usize).enumerate() {
            for (x, px) in row.chunks_exact_mut(4).enumerate() {
                let c = self.at(self.place(x as f64 + 0.5, y as f64 + 0.5, fw, fh));
                for (i, v) in c.iter().enumerate() {
                    px[i] = dithered(*v, x as u32, y as u32, i as u32);
                }
                px[3] = alpha;
            }
        }
        rgba
    }
}

/// `v` (0 to 1) to 8 bits with triangular noise of one step, fixed for the pixel.
fn dithered(v: f32, x: u32, y: u32, channel: u32) -> u8 {
    let n = |seed: u32| {
        let mut k = x.wrapping_mul(0x9E37_79B1) ^ y.wrapping_mul(0x85EB_CA77) ^ channel.wrapping_mul(0xC2B2_AE3D) ^ seed;
        k ^= k >> 15;
        k = k.wrapping_mul(0x2C1B_3C6D);
        k ^= k >> 12;
        k = k.wrapping_mul(0x297A_2D39);
        k ^= k >> 15;
        (k >> 8) as f32 / (1 << 24) as f32
    };
    let noise = n(1) + n(2) - 1.0; // -1 to 1, triangular
    (v.clamp(0.0, 1.0) * 255.0 + 0.5 + noise).clamp(0.0, 255.0) as u8
}

#[cfg(test)]
mod tests {
    use super::*;

    fn stops(a: [u8; 3], b: [u8; 3]) -> Vec<Stop> {
        vec![Stop { colour: Colour(a), at: 0.0 }, Stop { colour: Colour(b), at: 1.0 }]
    }

    #[test]
    fn solid_is_one_colour_everywhere() {
        let f = Fill { stops: vec![Stop { colour: Colour([10, 20, 30]), at: 0.0 }], ..Fill::default() };
        let d = f.draw((8, 4), 255);
        assert!(d.chunks_exact(4).all(|p| p == [10, 20, 30, 255]));
    }

    #[test]
    fn linear_runs_from_the_first_stop_to_the_last_along_its_angle() {
        let f = Fill { kind: FillKind::Linear, stops: stops([0, 0, 0], [255, 255, 255]), ..Fill::default() };
        let (w, h) = (256u32, 4u32);
        let d = f.draw((w, h), 255);
        let px = |x: u32, y: u32| d[((y * w + x) * 4) as usize];
        assert!(px(0, 1) <= 2 && px(255, 1) >= 253, "black at the left, white at the right ({}, {})", px(0, 1), px(255, 1));
        // Dithered, a column's average is the true value: no banding.
        let mean = |x: u32| (0..h).map(|y| px(x, y) as f64).sum::<f64>() / h as f64;
        assert!((mean(128) - 128.0).abs() < 1.5, "the middle is half way ({})", mean(128));
        let down = Fill { angle: 90.0, ..f.clone() }.draw((4, 256), 255);
        assert!(down[0] <= 2 && down[(255 * 4 * 4) as usize] >= 253, "90 degrees: top to bottom");
    }

    #[test]
    fn a_wide_slow_gradient_does_not_band() {
        // 4 code values over 1920 pixels: undithered that is 4 flat bands.
        let f = Fill { kind: FillKind::Linear, stops: stops([100, 100, 100], [104, 104, 104]), ..Fill::default() };
        let d = f.draw((1920, 8), 255);
        let row: Vec<u8> = d.chunks_exact(4).take(1920).map(|p| p[0]).collect();
        let longest = row.chunk_by(|a, b| a == b).map(|r| r.len()).max().unwrap();
        assert!(longest < 40, "no long flat runs ({longest} px)");
    }

    #[test]
    fn radial_is_its_first_stop_at_the_centre_and_its_last_at_the_radius() {
        let f = Fill { kind: FillKind::Radial, stops: stops([255, 0, 0], [0, 0, 255]), radius: 0.5, ..Fill::default() };
        let (w, h) = (200u32, 200u32);
        let d = f.draw((w, h), 255);
        let px = |x: u32, y: u32| &d[((y * w + x) * 4) as usize..((y * w + x) * 4 + 3) as usize];
        assert!(px(100, 100)[0] >= 250 && px(100, 100)[2] <= 5, "red at the center (its pixel 1% out along)");
        assert!(px(0, 0)[2] >= 253, "blue past the radius, in the corner");
        assert_eq!(f.draw((w, h), 255), d, "the same every time it is drawn");
    }

    #[test]
    fn bad_fills_are_refused() {
        assert!(Fill { stops: vec![], ..Fill::default() }.check().is_err());
        assert!(Fill { kind: FillKind::Linear, ..Fill::default() }.check().unwrap_err().contains("two or more"));
        let mut f = Fill { kind: FillKind::Linear, stops: stops([0; 3], [255; 3]), ..Fill::default() };
        f.stops[0].at = 0.8;
        f.stops[1].at = 0.2;
        assert!(f.check().unwrap_err().contains("order"));
    }
}
