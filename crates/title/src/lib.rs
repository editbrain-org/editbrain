//! Titles: text the engine draws itself, as a picture with straight alpha laid over
//! the tracks below.
//!
//! A [`Title`] is stored as a property (JSON) on a title clip and on each item cut in
//! from one; every field has a default, so a partial one is a whole one. Sizes and
//! distances are in pixels of a frame 1080 lines high and scale with the frame; the
//! position is a fraction of its width and height. [`draw`] lays it out with a system
//! font and draws it for a canvas: the text, its outline, its drop shadow and the box
//! behind it, through the transform (position, scale, rotation about the anchor), as
//! 8-bit R'G'B'A with straight alpha, cropped to what it covers. [`layout`] says where
//! each character and the box land, for the handles and the text cursor.
//!
//! A title with a [`Matte`] is a delivery matte instead of text: bars outside a frame of
//! another aspect, centered (a 2.39 letterbox in a 16:9 master), drawn and rendered like
//! any title, so it is cut in, trimmed and faded the same way.
//!
//! A title with a [`Fill`] is a generated picture: the whole frame one color or a
//! gradient (color clips: black, any color, a ramp), drawn and rendered the same way;
//! with [`Bars`], SMPTE color bars; with a [`Leader`], a countdown, a still a second.

pub mod draw;
pub mod fill;
pub mod fonts;
pub mod generated;

use serde::{Deserialize, Serialize};

pub use draw::{Drawn, Layout, draw, layout};
pub use fill::{Fill, FillKind, Stop};
pub use generated::{Bars, Leader};

/// The property a title's spec is kept in, on its clip and on the items cut from it.
pub const TITLE: &str = "editbrain.title";
/// Lines a title's sizes are given for.
pub const LINES: f64 = 1080.0;

#[derive(Clone, Copy, Debug, Default, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum Align {
    Left,
    #[default]
    Centre,
    Right,
}

/// A color as encoded R'G'B', "#rrggbb".
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Colour(pub [u8; 3]);

impl Colour {
    pub const WHITE: Colour = Colour([255, 255, 255]);
    pub const BLACK: Colour = Colour([0, 0, 0]);

    pub fn parse(s: &str) -> Option<Colour> {
        let h = s.strip_prefix('#')?;
        if h.len() != 6 || !h.is_ascii() {
            return None;
        }
        let b = |i: usize| u8::from_str_radix(&h[i..i + 2], 16).ok();
        Some(Colour([b(0)?, b(2)?, b(4)?]))
    }

    pub fn unit(self) -> [f32; 3] {
        self.0.map(|c| c as f32 / 255.0)
    }
}

impl std::fmt::Display for Colour {
    fn fmt(&self, f: &mut std::fmt::Formatter) -> std::fmt::Result {
        write!(f, "#{:02x}{:02x}{:02x}", self.0[0], self.0[1], self.0[2])
    }
}

impl Serialize for Colour {
    fn serialize<S: serde::Serializer>(&self, s: S) -> Result<S::Ok, S::Error> {
        s.serialize_str(&self.to_string())
    }
}

impl<'de> Deserialize<'de> for Colour {
    fn deserialize<D: serde::Deserializer<'de>>(d: D) -> Result<Colour, D::Error> {
        let s = String::deserialize(d)?;
        Colour::parse(&s).ok_or_else(|| serde::de::Error::custom(format!("{s:?} is not a color (#rrggbb)")))
    }
}

/// Where the title sits: its anchor at `x`, `y` (fractions of the frame), scaled and
/// rotated (degrees, clockwise) about it. The anchor is a point of the text's block, as
/// fractions of its width and height (0.5, 0.5 its middle).
#[derive(Clone, Copy, Debug, PartialEq, Serialize, Deserialize)]
#[serde(default)]
pub struct Transform {
    pub x: f64,
    pub y: f64,
    pub scale_x: f64,
    pub scale_y: f64,
    pub rotation: f64,
    pub anchor_x: f64,
    pub anchor_y: f64,
}

impl Default for Transform {
    fn default() -> Transform {
        Transform { x: 0.5, y: 0.5, scale_x: 1.0, scale_y: 1.0, rotation: 0.0, anchor_x: 0.5, anchor_y: 0.5 }
    }
}

/// The drop shadow: the text (and its outline) blurred by `softness`, `distance` away
/// in the direction `angle` (degrees: 0 to the right, 90 down).
#[derive(Clone, Copy, Debug, PartialEq, Serialize, Deserialize)]
#[serde(default)]
pub struct Shadow {
    pub on: bool,
    pub colour: Colour,
    pub opacity: f64,
    pub distance: f64,
    pub angle: f64,
    pub softness: f64,
}

impl Default for Shadow {
    fn default() -> Shadow {
        Shadow { on: false, colour: Colour::BLACK, opacity: 0.75, distance: 6.0, angle: 45.0, softness: 6.0 }
    }
}

/// A line of `width` round the text.
#[derive(Clone, Copy, Debug, PartialEq, Serialize, Deserialize)]
#[serde(default)]
pub struct Outline {
    pub on: bool,
    pub colour: Colour,
    pub opacity: f64,
    pub width: f64,
}

impl Default for Outline {
    fn default() -> Outline {
        Outline { on: false, colour: Colour::BLACK, opacity: 1.0, width: 3.0 }
    }
}

/// A box behind the text, `padding` bigger than its block on every side.
#[derive(Clone, Copy, Debug, PartialEq, Serialize, Deserialize)]
#[serde(default)]
pub struct Backing {
    pub on: bool,
    pub colour: Colour,
    pub opacity: f64,
    pub padding: f64,
}

impl Default for Backing {
    fn default() -> Backing {
        Backing { on: false, colour: Colour::BLACK, opacity: 0.6, padding: 16.0 }
    }
}

/// A delivery matte: `colour` bars outside the largest frame of `aspect` (width over
/// height) centered in the canvas, at `opacity`.
#[derive(Clone, Copy, Debug, PartialEq, Serialize, Deserialize)]
#[serde(default)]
pub struct Matte {
    pub aspect: f64,
    pub colour: Colour,
    pub opacity: f64,
}

impl Default for Matte {
    fn default() -> Matte {
        Matte { aspect: 2.39, colour: Colour::BLACK, opacity: 1.0 }
    }
}

impl Matte {
    /// The frame it leaves clear on a canvas: x0, y0, x1, y1 in whole pixels.
    pub fn frame(&self, canvas: (u32, u32)) -> [u32; 4] {
        let (w, h) = (canvas.0 as f64, canvas.1 as f64);
        if self.aspect > w / h {
            let bar = ((h - w / self.aspect) / 2.0).round().max(0.0) as u32;
            [0, bar, canvas.0, canvas.1 - bar]
        } else {
            let bar = ((w - h * self.aspect) / 2.0).round().max(0.0) as u32;
            [bar, 0, canvas.0 - bar, canvas.1]
        }
    }
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
#[serde(default)]
pub struct Title {
    /// Lines separated by newlines.
    pub text: String,
    /// A font family on this machine; one it lacks is drawn in the default sans.
    pub font: String,
    pub bold: bool,
    pub italic: bool,
    pub size: f64,
    pub colour: Colour,
    /// The text's own opacity (its outline, shadow and box have theirs).
    pub text_opacity: f64,
    pub align: Align,
    /// Line spacing as a multiple of the font's own.
    pub line_spacing: f64,
    pub transform: Transform,
    pub shadow: Shadow,
    pub outline: Outline,
    #[serde(rename = "box")]
    pub backing: Backing,
    /// The whole title's opacity, over all of the above.
    pub opacity: f64,
    /// A delivery matte in place of the text.
    #[serde(skip_serializing_if = "Option::is_none")]
    pub matte: Option<Matte>,
    /// A whole-frame color or gradient in place of the text (and of a matte).
    #[serde(skip_serializing_if = "Option::is_none")]
    pub fill: Option<Fill>,
    /// SMPTE color bars in place of the text.
    #[serde(skip_serializing_if = "Option::is_none")]
    pub bars: Option<Bars>,
    /// A countdown leader in place of the text: a still a second (`generated::leader`).
    #[serde(skip_serializing_if = "Option::is_none")]
    pub leader: Option<Leader>,
}

impl Default for Title {
    fn default() -> Title {
        Title {
            text: "Title".into(),
            font: fonts::DEFAULT_FAMILY.into(),
            bold: false,
            italic: false,
            size: 72.0,
            colour: Colour::WHITE,
            text_opacity: 1.0,
            align: Align::Centre,
            line_spacing: 1.0,
            transform: Transform::default(),
            shadow: Shadow::default(),
            outline: Outline::default(),
            backing: Backing::default(),
            opacity: 1.0,
            matte: None,
            fill: None,
            bars: None,
            leader: None,
        }
    }
}

impl Title {
    /// A title from its JSON, refusing values out of range.
    pub fn from_json(v: &serde_json::Value) -> Result<Title, String> {
        let t: Title = serde_json::from_value(v.clone()).map_err(|e| format!("not a title: {e}"))?;
        t.check()?;
        Ok(t)
    }

    pub fn to_json(&self) -> serde_json::Value {
        serde_json::to_value(self).expect("a title serializes")
    }

    /// This title with `changes` (some of its fields, nested as it is) put over it.
    pub fn changed(&self, changes: &serde_json::Value) -> Result<Title, String> {
        let mut v = self.to_json();
        merge(&mut v, changes);
        Title::from_json(&v)
    }

    pub fn check(&self) -> Result<(), String> {
        let unit = |name: &str, v: f64| {
            if (0.0..=1.0).contains(&v) { Ok(()) } else { Err(format!("{name} is {v}: it goes from 0 to 1")) }
        };
        let within = |name: &str, v: f64, lo: f64, hi: f64| {
            if v.is_finite() && (lo..=hi).contains(&v) { Ok(()) } else { Err(format!("{name} is {v}: it goes from {lo} to {hi}")) }
        };
        within("size", self.size, 1.0, 2000.0)?;
        within("line_spacing", self.line_spacing, 0.25, 10.0)?;
        unit("opacity", self.opacity)?;
        unit("text_opacity", self.text_opacity)?;
        unit("shadow.opacity", self.shadow.opacity)?;
        unit("outline.opacity", self.outline.opacity)?;
        unit("box.opacity", self.backing.opacity)?;
        within("shadow.distance", self.shadow.distance, 0.0, 500.0)?;
        within("shadow.softness", self.shadow.softness, 0.0, 200.0)?;
        within("outline.width", self.outline.width, 0.0, 100.0)?;
        within("box.padding", self.backing.padding, 0.0, 1000.0)?;
        let t = &self.transform;
        within("transform.x", t.x, -10.0, 10.0)?;
        within("transform.y", t.y, -10.0, 10.0)?;
        within("transform.scale_x", t.scale_x, 0.01, 100.0)?;
        within("transform.scale_y", t.scale_y, 0.01, 100.0)?;
        within("transform.rotation", t.rotation, -3600.0, 3600.0)?;
        within("transform.anchor_x", t.anchor_x, -10.0, 10.0)?;
        within("transform.anchor_y", t.anchor_y, -10.0, 10.0)?;
        within("shadow.angle", self.shadow.angle, -3600.0, 3600.0)?;
        if let Some(m) = &self.matte {
            within("matte.aspect", m.aspect, 0.1, 10.0)?;
            unit("matte.opacity", m.opacity)?;
        }
        if let Some(f) = &self.fill {
            f.check()?;
        }
        if let Some(l) = &self.leader {
            l.check()?;
        }
        if self.text.chars().count() > 10_000 {
            return Err("a title's text is at most 10000 characters".into());
        }
        Ok(())
    }
}

/// Put `over`'s fields over `base`'s, objects merged key by key.
fn merge(base: &mut serde_json::Value, over: &serde_json::Value) {
    match (base, over) {
        (serde_json::Value::Object(b), serde_json::Value::Object(o)) => {
            for (k, v) in o {
                match b.get_mut(k) {
                    Some(bv) if bv.is_object() && v.is_object() => merge(bv, v),
                    _ => drop(b.insert(k.clone(), v.clone())),
                }
            }
        }
        (b, o) => *b = o.clone(),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_partial_title_is_a_whole_one_and_changes_merge() {
        let t = Title::from_json(&serde_json::json!({"text": "Hello", "shadow": {"on": true}})).unwrap();
        assert_eq!(t.text, "Hello");
        assert!(t.shadow.on);
        assert_eq!(t.shadow.distance, Shadow::default().distance);
        let u = t.changed(&serde_json::json!({"transform": {"rotation": 15.0}, "colour": "#ff8000"})).unwrap();
        assert_eq!(u.transform.rotation, 15.0);
        assert_eq!(u.transform.x, 0.5, "the rest of the transform is kept");
        assert_eq!(u.colour, Colour([255, 128, 0]));
        assert!(u.shadow.on);
        assert_eq!(u.to_json()["colour"], "#ff8000");
        assert!(t.changed(&serde_json::json!({"opacity": 2.0})).unwrap_err().contains("opacity"));
        assert!(t.changed(&serde_json::json!({"colour": "red"})).unwrap_err().contains("#rrggbb"));
    }
}
