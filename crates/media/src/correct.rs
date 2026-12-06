//! Basic color correction of a layer: the contract between playback, which works out
//! each layer's corrections (its item's, then its track's), and the compositor, which
//! applies them on the GPU after the clip's input conversion and before the blend. The
//! controls work on the working space's R'G'B' (gamma) values, 0 black and 1 white.

/// One correction, in the order it is applied: white balance (temperature and tint as
/// channel gains), offset, lift and gain, gamma, contrast about a pivot, saturation,
/// then a look LUT. Per channel values are red, green, blue; the default changes nothing.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct Grade {
    /// Added to every value.
    pub offset: [f32; 3],
    /// Raises black, leaving white: v + lift (1 - v).
    pub lift: [f32; 3],
    /// Scales from black: gain v.
    pub gain: [f32; 3],
    /// Bends the middle, black and white staying: v ^ 2^-gamma, so above 0 brightens.
    pub gamma: [f32; 3],
    /// About `pivot`: (v - pivot) contrast + pivot.
    pub contrast: f32,
    pub pivot: f32,
    /// 0 gray, 1 as it is, 2 twice as colorful, about Rec. 709 luma.
    pub saturation: f32,
    /// Warmer above 0, cooler below, -1 to 1.
    pub temperature: f32,
    /// Magenta above 0, green below, -1 to 1.
    pub tint: f32,
    /// A look LUT applied last (the compositor's LUT id; 0 none).
    pub look: u32,
}

/// Rec. 709 luma weights.
pub const LUMA: [f32; 3] = [0.2126, 0.7152, 0.0722];

/// Where contrast pivots by default: Rec. 709 mid gray's R'G'B' value (18% gray).
pub const PIVOT: f32 = 0.435;

impl Default for Grade {
    fn default() -> Grade {
        Grade { offset: [0.0; 3], lift: [0.0; 3], gain: [1.0; 3], gamma: [0.0; 3], contrast: 1.0, pivot: PIVOT, saturation: 1.0, temperature: 0.0, tint: 0.0, look: 0 }
    }
}

impl Grade {
    /// True if it changes nothing (the shader then skips it).
    pub fn is_neutral(&self) -> bool {
        Grade { pivot: PIVOT, ..*self } == Grade::default()
    }

    /// The channel gains of the white balance.
    pub fn balance(&self) -> [f32; 3] {
        let (t, n) = (self.temperature, self.tint);
        [1.0 + 0.15 * t + 0.05 * n, 1.0 - 0.1 * n, 1.0 - 0.15 * t + 0.05 * n]
    }

    /// The color `c` corrected, up to the look LUT (which the compositor applies). The
    /// reference the shader is held to.
    pub fn apply(&self, c: [f32; 3]) -> [f32; 3] {
        if self.is_neutral() {
            return c;
        }
        let wb = self.balance();
        let mut v: [f32; 3] = std::array::from_fn(|i| {
            let v = c[i] * wb[i] + self.offset[i];
            let v = self.gain[i] * (v + self.lift[i] * (1.0 - v));
            // Below black the curve is straight, so the power stays defined.
            let v = if v > 0.0 { v.powf(exponent(self.gamma[i])) } else { v };
            (v - self.pivot) * self.contrast + self.pivot
        });
        let y = LUMA[0] * v[0] + LUMA[1] * v[1] + LUMA[2] * v[2];
        for x in &mut v {
            *x = y + (*x - y) * self.saturation;
        }
        v
    }

    /// As the layer uniform carries it (`struct Grade` in layer.wgsl): white balance and
    /// on (w: 1), offset and contrast, lift and pivot, gain and saturation, gamma's
    /// exponents and look-on (w: 1), the look LUT's range.
    pub fn uniform(&self, look_domain: Option<(f32, f32)>) -> [[f32; 4]; 6] {
        if self.is_neutral() {
            return [[0.0; 4]; 6];
        }
        let wb = self.balance();
        let e = self.gamma.map(exponent);
        let (lo, hi) = look_domain.unwrap_or((0.0, 1.0));
        [
            [wb[0], wb[1], wb[2], 1.0],
            [self.offset[0], self.offset[1], self.offset[2], self.contrast],
            [self.lift[0], self.lift[1], self.lift[2], self.pivot],
            [self.gain[0], self.gain[1], self.gain[2], self.saturation],
            [e[0], e[1], e[2], if look_domain.is_some() { 1.0 } else { 0.0 }],
            [lo, hi, 0.0, 0.0],
        ]
    }
}

fn exponent(gamma: f32) -> f32 {
    (-gamma).exp2()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn the_default_changes_nothing() {
        let g = Grade::default();
        assert!(g.is_neutral());
        for c in [[0.0, 0.5, 1.0], [-0.05, 1.08, 0.3]] {
            assert_eq!(g.apply(c), c);
        }
        assert!(!Grade { look: 3, ..g }.is_neutral(), "a look LUT is a change");
        assert!(Grade { pivot: 0.2, ..g }.is_neutral(), "a pivot with no contrast is none");
    }

    #[test]
    fn each_control_does_what_it_says() {
        let at = |g: Grade, v: f32| g.apply([v; 3])[0];
        let d = Grade::default();
        // Lift raises black, leaves white; gain scales from black; offset moves both.
        let lift = Grade { lift: [0.1; 3], ..d };
        assert!((at(lift, 0.0) - 0.1).abs() < 1e-6 && (at(lift, 1.0) - 1.0).abs() < 1e-6);
        let gain = Grade { gain: [0.8; 3], ..d };
        assert!(at(gain, 0.0).abs() < 1e-6 && (at(gain, 1.0) - 0.8).abs() < 1e-6);
        assert!((at(Grade { offset: [0.05; 3], ..d }, 0.5) - 0.55).abs() < 1e-6);
        // Gamma keeps black and white and brightens the middle above 0.
        let gamma = Grade { gamma: [0.5; 3], ..d };
        assert!(at(gamma, 0.0) == 0.0 && (at(gamma, 1.0) - 1.0).abs() < 1e-6 && at(gamma, 0.4) > 0.5);
        // Contrast pivots about mid gray.
        let contrast = Grade { contrast: 1.5, ..d };
        assert!((at(contrast, PIVOT) - PIVOT).abs() < 1e-6 && at(contrast, 0.8) > 0.9);
        // Saturation 0 leaves Rec. 709 luma, in gray.
        let c = Grade { saturation: 0.0, ..d }.apply([0.9, 0.2, 0.4]);
        let y = LUMA[0] * 0.9 + LUMA[1] * 0.2 + LUMA[2] * 0.4;
        assert!(c.iter().all(|v| (v - y).abs() < 1e-6), "{c:?}");
        // Warmer: red up, blue down; tint towards magenta: green down.
        let warm = Grade { temperature: 0.5, ..d }.apply([0.5; 3]);
        assert!(warm[0] > 0.5 && warm[2] < 0.5 && (warm[1] - 0.5).abs() < 1e-6);
        let magenta = Grade { tint: 0.5, ..d }.apply([0.5; 3]);
        assert!(magenta[1] < 0.5 && magenta[0] > 0.5);
    }

    #[test]
    fn a_neutral_grade_is_off_in_the_uniform() {
        assert_eq!(Grade::default().uniform(None)[0][3], 0.0);
        let u = Grade { saturation: 1.2, ..Grade::default() }.uniform(Some((-0.1, 1.1)));
        assert_eq!((u[0][3], u[4][3], u[5][0], u[5][1]), (1.0, 1.0, -0.1, 1.1));
    }
}
