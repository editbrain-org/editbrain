//! How a layer is laid onto the picture below it during a transition: the contract
//! between playback, which works out each frame's look, and the compositor, which draws
//! it. Blends are in the working space's R'G'B' (gamma) values, as editors
//! expect a dissolve to look.

/// Which way a wipe's edge travels.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Wipe {
    /// The edge moves right to left: the incoming picture comes in from the right.
    Left,
    Right,
    /// The edge moves bottom to top.
    Up,
    Down,
}

impl Wipe {
    pub fn code(self) -> u32 {
        match self {
            Wipe::Left => 1,
            Wipe::Right => 2,
            Wipe::Up => 3,
            Wipe::Down => 4,
        }
    }
}

#[derive(Clone, Copy, Debug, PartialEq)]
pub enum Blend {
    Dissolve,
    /// Out to a color (R'G'B', 0 to 1) and in from it.
    Dip([f32; 3]),
    Wipe(Wipe),
}

/// Softness of a wipe's edge, as a fraction of the distance it travels.
pub const WIPE_SOFT: f32 = 0.04;

/// A piece's part in a transition, over timeline frames `[first, first + len)`: the
/// outgoing piece plays on under it, the incoming one is laid over it. At an item's
/// edge with nothing against it, the item comes in as an incoming piece would over what
/// is below it, and goes out the same way `reverse`d.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct Ramp {
    pub first: i64,
    pub len: i64,
    pub blend: Blend,
    pub incoming: bool,
    /// Run backwards: the item going out to what is below rather than coming in.
    pub reverse: bool,
}

/// How one layer is drawn for a frame: `alpha` over what is below (inside a wipe's
/// edge), its color `fade` of the way to `colour`; with `keyed`, the item's settings at
/// this frame from its keyframes, in place of the layer's own. The default draws it as
/// it is.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct Look {
    pub alpha: f32,
    pub fade: f32,
    pub colour: [f32; 3],
    pub wipe: Option<Wipe>,
    /// How far the wipe's edge has traveled, 0 to 1.
    pub edge: f32,
    pub keyed: Option<Keyed>,
}

impl Default for Look {
    fn default() -> Look {
        Look { alpha: 1.0, fade: 0.0, colour: [0.0; 3], wipe: None, edge: 0.0, keyed: None }
    }
}

/// An item's Transform, compositing, frame, effects and mask at one frame, worked out
/// from its keyframes (timeline::keys): what its layer is drawn with that frame.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct Keyed {
    pub transform: crate::composite::Transform,
    pub comp: crate::composite::Compositing,
    pub frame: crate::composite::Frame,
    pub effects: crate::effects::Effects,
    pub mask: crate::matte::MatteStack,
}

impl Ramp {
    /// The look at timeline frame `n`: frame k of the transition is (k + 1/2)/len of the
    /// way through, so no frame of it is all one picture or the other.
    pub fn look_at(&self, n: i64) -> Look {
        if self.len <= 0 || n < self.first || n >= self.first + self.len {
            return Look::default();
        }
        let p = ((n - self.first) as f32 + 0.5) / self.len as f32;
        let p = if self.reverse { 1.0 - p } else { p };
        match (self.blend, self.incoming) {
            (Blend::Dissolve, true) => Look { alpha: p, ..Look::default() },
            (Blend::Dip(colour), false) => Look { fade: (2.0 * p).min(1.0), colour, ..Look::default() },
            (Blend::Dip(colour), true) => Look { alpha: if p >= 0.5 { 1.0 } else { 0.0 }, fade: (2.0 * (1.0 - p)).min(1.0), colour, ..Look::default() },
            (Blend::Wipe(w), true) => Look { wipe: Some(w), edge: p, ..Look::default() },
            (Blend::Dissolve | Blend::Wipe(_), false) => Look::default(),
        }
    }
}

impl Look {
    /// How much of the layer covers canvas point (x, y), each 0 to 1 across the canvas
    /// (y down). The compositor's shader does the same.
    pub fn cover(&self, x: f32, y: f32) -> f32 {
        let Some(w) = self.wipe else { return self.alpha };
        let u = match w {
            Wipe::Left => 1.0 - x,
            Wipe::Right => x,
            Wipe::Up => 1.0 - y,
            Wipe::Down => y,
        };
        // The soft edge runs from u = edge(1 + soft) - soft to edge(1 + soft): nothing
        // covered at the start, all of it at the end. Written so both ends are exact.
        self.alpha * ((self.edge - u) / WIPE_SOFT + self.edge).clamp(0.0, 1.0)
    }

    /// The layer's color `c` as drawn, before it covers what is below.
    pub fn colour_of(&self, c: [f32; 3]) -> [f32; 3] {
        let f = self.fade;
        [c[0] + (self.colour[0] - c[0]) * f, c[1] + (self.colour[1] - c[1]) * f, c[2] + (self.colour[2] - c[2]) * f]
    }

    /// What the canvas shows at (x, y) with this layer over `below`.
    pub fn over(&self, layer: [f32; 3], below: [f32; 3], x: f32, y: f32) -> [f32; 3] {
        let a = self.cover(x, y);
        let c = self.colour_of(layer);
        [below[0] + (c[0] - below[0]) * a, below[1] + (c[1] - below[1]) * a, below[2] + (c[2] - below[2]) * a]
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_dissolve_never_shows_one_picture_whole_and_rises_evenly() {
        let r = Ramp { first: 10, len: 4, blend: Blend::Dissolve, incoming: true, reverse: false };
        let a: Vec<f32> = (9..15).map(|n| r.look_at(n).alpha).collect();
        assert_eq!(a, vec![1.0, 0.125, 0.375, 0.625, 0.875, 1.0], "outside it the piece is as it is");
        let out = Ramp { incoming: false, ..r };
        assert_eq!(out.look_at(11), Look::default(), "the outgoing piece plays on under it");
    }

    #[test]
    fn reversed_it_falls_as_it_rose() {
        let r = Ramp { first: 10, len: 4, blend: Blend::Dissolve, incoming: true, reverse: true };
        let a: Vec<f32> = (10..14).map(|n| r.look_at(n).alpha).collect();
        assert_eq!(a, vec![0.875, 0.625, 0.375, 0.125], "an item going out to what is below");
    }

    #[test]
    fn a_dip_goes_out_to_its_colour_then_in_from_it() {
        let white = [1.0; 3];
        let out = Ramp { first: 0, len: 4, blend: Blend::Dip(white), incoming: false, reverse: false };
        let inc = Ramp { incoming: true, ..out };
        let shown = |n| {
            let below = out.look_at(n).colour_of([0.2; 3]);
            inc.look_at(n).over([0.6; 3], below, 0.5, 0.5)[0]
        };
        let want = [0.2 + 0.8 * 0.25, 0.2 + 0.8 * 0.75, 0.6 + 0.4 * 0.75, 0.6 + 0.4 * 0.25];
        for (n, w) in want.into_iter().enumerate() {
            assert!((shown(n as i64) - w).abs() < 1e-6, "frame {n}: {} (want {w})", shown(n as i64));
        }
    }

    #[test]
    fn a_wipe_covers_nothing_at_its_start_and_everything_at_its_end() {
        for w in [Wipe::Left, Wipe::Right, Wipe::Up, Wipe::Down] {
            let at = |edge: f32| Look { wipe: Some(w), edge, ..Look::default() };
            for (x, y) in [(0.0, 0.0), (1.0, 1.0), (0.5, 0.2)] {
                assert_eq!(at(0.0).cover(x, y), 0.0, "{w:?} at its start");
                assert_eq!(at(1.0).cover(x, y), 1.0, "{w:?} at its end");
            }
        }
        let left = Look { wipe: Some(Wipe::Left), edge: 0.5, ..Look::default() };
        assert_eq!((left.cover(0.9, 0.5), left.cover(0.1, 0.5)), (1.0, 0.0), "wiping left, the right side is the incoming picture");
    }
}
