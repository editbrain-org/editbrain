//! A title as a document (docs/titler-spec.md §3): JSON, human-readable and diffable,
//! every field defaulted so a partial document is a whole one.
//!
//! Coordinates are the frame's, independent of its size: the origin at the center, `x`
//! across `[-aspect/2, aspect/2]`, `y` up across `[-0.5, 0.5]`, the frame 1.0 high. Font
//! sizes, stroke widths, shadow offsets and blurs are in the same unit, so a title looks
//! the same in any project size.

use serde::{Deserialize, Serialize};
use serde_json::{Map, Value};

fn one() -> u32 {
    1
}
fn one_f() -> f64 {
    1.0
}
fn unit_scale() -> [f64; 2] {
    [1.0, 1.0]
}
fn yes() -> bool {
    true
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct TitleDoc {
    #[serde(default = "one")]
    pub version: u32,
    #[serde(default)]
    pub id: String,
    #[serde(default)]
    pub name: String,
    /// None: as long as the clip it is cut in as.
    #[serde(default)]
    pub duration_frames: Option<u32>,
    #[serde(default)]
    pub canvas: Canvas,
    #[serde(default)]
    pub layers: Vec<Layer>,
    /// A preset's fields for the user (§7): kept, not drawn.
    #[serde(default, skip_serializing_if = "Map::is_empty")]
    pub params: Map<String, Value>,
    /// A title script (§5.3): `{"code", "baked": {"from", "layers": {layer id: {property
    /// path: [value per frame]}}}}`, run ahead of time by eb; the engine reads `baked`.
    #[serde(default, skip_serializing_if = "Value::is_null")]
    pub script: Value,
    /// The preset it was made from (§7): {"name", "title", "group"}; kept, not drawn.
    #[serde(default, skip_serializing_if = "Value::is_null")]
    pub preset: Value,
}

impl Default for TitleDoc {
    fn default() -> Self {
        TitleDoc { version: 1, id: String::new(), name: String::new(), duration_frames: None, canvas: Canvas::default(), layers: Vec::new(), params: Map::new(), script: Value::Null, preset: Value::Null }
    }
}

impl TitleDoc {
    pub fn from_json(s: &str) -> Result<TitleDoc, String> {
        serde_json::from_str(s).map_err(|e| format!("not a title document: {e}"))
    }

    pub fn to_json(&self) -> String {
        serde_json::to_string(self).unwrap_or_default()
    }

    /// The frame's width over its height.
    pub fn aspect(&self) -> f64 {
        let [w, h] = self.canvas.aspect;
        if w > 0.0 && h > 0.0 { w / h } else { 16.0 / 9.0 }
    }

    /// The layer with this id, anywhere in the tree.
    pub fn layer_mut(&mut self, id: &str) -> Option<&mut Layer> {
        fn find<'a>(ls: &'a mut [Layer], id: &str) -> Option<&'a mut Layer> {
            for l in ls {
                if l.id() == id {
                    return Some(l);
                }
                if let Some(kids) = l.children_mut()
                    && let Some(f) = find(kids, id)
                {
                    return Some(f);
                }
            }
            None
        }
        find(&mut self.layers, id)
    }
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct Canvas {
    /// The frame's shape only; its size is the timeline's.
    pub aspect: [f64; 2],
}

impl Default for Canvas {
    fn default() -> Self {
        Canvas { aspect: [16.0, 9.0] }
    }
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
#[serde(tag = "type", rename_all = "snake_case")]
pub enum Layer {
    Text(TextLayer),
    Shape(ShapeLayer),
    Image(ImageLayer),
    Group(GroupLayer),
    Scroll(ScrollLayer),
}

impl Layer {
    pub fn id(&self) -> &str {
        match self {
            Layer::Text(l) => &l.id,
            Layer::Shape(l) => &l.id,
            Layer::Image(l) => &l.id,
            Layer::Group(l) => &l.id,
            Layer::Scroll(l) => &l.id,
        }
    }

    pub fn transform(&self) -> &Transform {
        match self {
            Layer::Text(l) => &l.transform,
            Layer::Shape(l) => &l.transform,
            Layer::Image(l) => &l.transform,
            Layer::Group(l) => &l.transform,
            Layer::Scroll(l) => &l.transform,
        }
    }

    pub fn transform_mut(&mut self) -> &mut Transform {
        match self {
            Layer::Text(l) => &mut l.transform,
            Layer::Shape(l) => &mut l.transform,
            Layer::Image(l) => &mut l.transform,
            Layer::Group(l) => &mut l.transform,
            Layer::Scroll(l) => &mut l.transform,
        }
    }

    fn children_mut(&mut self) -> Option<&mut Vec<Layer>> {
        match self {
            Layer::Group(g) => Some(&mut g.children),
            Layer::Scroll(s) => Some(&mut s.children),
            _ => None,
        }
    }
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct TextLayer {
    #[serde(default)]
    pub id: String,
    #[serde(default)]
    pub content: String,
    #[serde(default)]
    pub style: TextStyle,
    #[serde(default)]
    pub paragraph: ParagraphStyle,
    #[serde(default)]
    pub transform: Transform,
    #[serde(default = "Paint::white")]
    pub fill: Paint,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub stroke: Option<Stroke>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub shadow: Option<Shadow>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub glow: Option<Shadow>,
    /// Its letters along a path instead of straight (phase 5).
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub on_path: Option<OnPath>,
    /// Range animators (§5.2).
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    pub animators: Vec<Value>,
    /// Keyframes (§3.4): kept for phase 2, not drawn yet.
    #[serde(default, skip_serializing_if = "Map::is_empty")]
    pub keyframes: Map<String, Value>,
}

/// Text on a path: `d` SVG path data in the layer's units (y up: M L H V C Q Z), the
/// letters set along it on their baselines, each turned to it. `at` is where along it (0
/// its start, 1 its end) the text sits by its alignment: its start (left), middle
/// (center, the default 0.5) or end (right). `flip`: the letters on the path's other
/// side, running back along it. Lines after the first follow it a leading further out.
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct OnPath {
    pub d: String,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub at: Option<f64>,
    #[serde(default, skip_serializing_if = "std::ops::Not::not")]
    pub flip: bool,
    /// What the Titler made `d` from ("arc", "circle", or empty: drawn by hand) and how
    /// much (an arc's bend, a circle's radius): kept for its controls, not drawn.
    #[serde(default, skip_serializing_if = "String::is_empty")]
    pub shape: String,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub amount: Option<f64>,
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct ShapeLayer {
    #[serde(default)]
    pub id: String,
    pub shape: ShapeKind,
    #[serde(default)]
    pub geometry: Geometry,
    #[serde(default)]
    pub transform: Transform,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub fill: Option<Paint>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub stroke: Option<Stroke>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub shadow: Option<Shadow>,
    #[serde(default, skip_serializing_if = "Map::is_empty")]
    pub keyframes: Map<String, Value>,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum ShapeKind {
    Rect,
    RoundedRect,
    Ellipse,
    Line,
    Path,
}

/// A shape's geometry about its own origin: `size` [w, h] (a rectangle or an ellipse),
/// `radius` (a rounded rectangle's corners), `from` and `to` (a line), `d` (a path, SVG
/// path data with y up: M L H V C Q Z, absolute and relative).
#[derive(Clone, Debug, Default, PartialEq, Serialize, Deserialize)]
pub struct Geometry {
    #[serde(default)]
    pub size: [f64; 2],
    #[serde(default)]
    pub radius: f64,
    #[serde(default)]
    pub from: [f64; 2],
    #[serde(default)]
    pub to: [f64; 2],
    #[serde(default, skip_serializing_if = "String::is_empty")]
    pub d: String,
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct ImageLayer {
    #[serde(default)]
    pub id: String,
    /// The picture's file: PNG, JPEG or SVG (`~/` the home folder).
    #[serde(default)]
    pub src: String,
    /// How high it shows, in frame units (1.0 the frame's height); 0: its own pixels on a
    /// 1080-line frame. Its width follows its shape.
    #[serde(default, skip_serializing_if = "is_zero")]
    pub height: f64,
    #[serde(default)]
    pub transform: Transform,
    #[serde(default, skip_serializing_if = "Map::is_empty")]
    pub keyframes: Map<String, Value>,
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct GroupLayer {
    #[serde(default)]
    pub id: String,
    #[serde(default)]
    pub children: Vec<Layer>,
    #[serde(default)]
    pub transform: Transform,
    #[serde(default, skip_serializing_if = "Map::is_empty")]
    pub keyframes: Map<String, Value>,
}

/// A roll or crawl (§6): drawn as a group, still, until phase 4.
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct ScrollLayer {
    #[serde(default)]
    pub id: String,
    #[serde(default)]
    pub direction: String,
    #[serde(default)]
    pub speed: Value,
    #[serde(default)]
    pub children: Vec<Layer>,
    #[serde(default)]
    pub transform: Transform,
}

/// Where a layer sits: its `anchor` (a named point of its ink, "center", "top_left",
/// "baseline_left"..., or a point in its own units) placed at `position`, scaled and
/// turned (degrees, counter-clockwise) about it, at `opacity`.
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct Transform {
    #[serde(default)]
    pub anchor: Anchor,
    #[serde(default)]
    pub position: [f64; 2],
    #[serde(default = "unit_scale")]
    pub scale: [f64; 2],
    #[serde(default)]
    pub rotation: f64,
    #[serde(default = "one_f")]
    pub opacity: f64,
}

impl Default for Transform {
    fn default() -> Self {
        Transform { anchor: Anchor::default(), position: [0.0, 0.0], scale: [1.0, 1.0], rotation: 0.0, opacity: 1.0 }
    }
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
#[serde(untagged)]
pub enum Anchor {
    Named(String),
    Point([f64; 2]),
}

impl Default for Anchor {
    fn default() -> Self {
        Anchor::Named("center".into())
    }
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct TextStyle {
    #[serde(default = "TextStyle::family")]
    pub font_family: String,
    #[serde(default = "TextStyle::weight")]
    pub font_weight: u16,
    /// "normal" or "italic".
    #[serde(default = "TextStyle::normal")]
    pub font_style: String,
    /// A fraction of the frame's height.
    #[serde(default = "TextStyle::size")]
    pub size: f64,
    /// Extra space after each character, a fraction of the size.
    #[serde(default)]
    pub tracking: f64,
    /// Baseline to baseline, times the size.
    #[serde(default = "TextStyle::leading")]
    pub leading: f64,
    #[serde(default = "yes")]
    pub kerning: bool,
    #[serde(default = "yes")]
    pub ligatures: bool,
    /// "none", "upper", "lower" or "title".
    #[serde(default = "TextStyle::none")]
    pub case: String,
}

impl TextStyle {
    fn family() -> String {
        "Inter".into()
    }
    fn weight() -> u16 {
        400
    }
    fn normal() -> String {
        "normal".into()
    }
    fn size() -> f64 {
        0.06
    }
    fn leading() -> f64 {
        1.2
    }
    fn none() -> String {
        "none".into()
    }
}

impl Default for TextStyle {
    fn default() -> Self {
        serde_json::from_str("{}").unwrap()
    }
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct ParagraphStyle {
    /// "left", "center", "right" or "justify".
    #[serde(default = "ParagraphStyle::center")]
    pub align: String,
    /// A width to wrap within, in frame units; None: lines break only where the text does.
    #[serde(default, rename = "box", skip_serializing_if = "Option::is_none")]
    pub wrap: Option<f64>,
    /// "auto", "ltr" or "rtl".
    #[serde(default = "ParagraphStyle::auto")]
    pub direction: String,
}

impl ParagraphStyle {
    fn center() -> String {
        "center".into()
    }
    fn auto() -> String {
        "auto".into()
    }
}

impl Default for ParagraphStyle {
    fn default() -> Self {
        serde_json::from_str("{}").unwrap()
    }
}

/// A color: "#rrggbb" or "#rrggbbaa", or [r, g, b] / [r, g, b, a] as sRGB floats.
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
#[serde(untagged)]
pub enum Color {
    Hex(String),
    Floats(Vec<f64>),
}

impl Color {
    /// As sRGB floats [r, g, b, a], 0 to 1; anything unreadable is white.
    pub fn rgba(&self) -> [f64; 4] {
        match self {
            Color::Floats(v) => {
                let g = |i: usize, d: f64| v.get(i).copied().unwrap_or(d).clamp(0.0, 1.0);
                [g(0, 1.0), g(1, 1.0), g(2, 1.0), g(3, 1.0)]
            }
            Color::Hex(s) => {
                let h = s.trim_start_matches('#');
                let b = |i: usize| h.get(i..i + 2).and_then(|x| u8::from_str_radix(x, 16).ok()).map(|x| x as f64 / 255.0);
                match h.len() {
                    6 => [b(0).unwrap_or(1.0), b(2).unwrap_or(1.0), b(4).unwrap_or(1.0), 1.0],
                    8 => [b(0).unwrap_or(1.0), b(2).unwrap_or(1.0), b(4).unwrap_or(1.0), b(6).unwrap_or(1.0)],
                    _ => [1.0; 4],
                }
            }
        }
    }
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct Stop {
    /// 0 to 1 along the gradient.
    pub at: f64,
    pub color: Color,
}

/// How a shape or text is filled. A gradient's points are fractions of the layer's ink
/// box ([0, 0] its bottom left, [1, 1] its top right), so it follows the content; on a
/// text, `per` "glyph", "word" or "line" spreads the whole gradient over each letter,
/// word or line in turn instead (the box each one's own).
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
#[serde(untagged)]
pub enum Paint {
    Color(Color),
    Styled(StyledPaint),
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
#[serde(tag = "type", rename_all = "snake_case")]
pub enum StyledPaint {
    Solid { color: Color },
    Linear {
        from: [f64; 2],
        to: [f64; 2],
        stops: Vec<Stop>,
        #[serde(default, skip_serializing_if = "String::is_empty")]
        per: String,
    },
    Radial {
        center: [f64; 2],
        radius: f64,
        stops: Vec<Stop>,
        #[serde(default, skip_serializing_if = "String::is_empty")]
        per: String,
    },
}

impl Paint {
    /// A gradient's unit on a text: "glyph", "word" or "line" (each its own box), else
    /// None (across the whole text).
    pub fn per(&self) -> Option<&str> {
        match self {
            Paint::Styled(StyledPaint::Linear { per, .. } | StyledPaint::Radial { per, .. }) if matches!(per.as_str(), "glyph" | "word" | "line") => Some(per.as_str()),
            _ => None,
        }
    }

    pub fn white() -> Paint {
        Paint::Color(Color::Hex("#ffffff".into()))
    }

    pub fn solid(&self) -> Option<[f64; 4]> {
        match self {
            Paint::Color(c) | Paint::Styled(StyledPaint::Solid { color: c }) => Some(c.rgba()),
            _ => None,
        }
    }
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct Stroke {
    #[serde(default = "Paint::white")]
    pub paint: Paint,
    #[serde(default)]
    pub width: f64,
    /// "miter", "round" or "bevel".
    #[serde(default = "Stroke::round")]
    pub join: String,
    /// "inside", "center" or "outside".
    #[serde(default = "Stroke::center")]
    pub align: String,
}

impl Stroke {
    fn round() -> String {
        "round".into()
    }
    fn center() -> String {
        "center".into()
    }
}

/// A drop shadow (or, with no offset, a glow): the layer's shape in `paint`, moved by
/// `offset`, blurred by `blur` (frame units), at `opacity`, under the layer.
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct Shadow {
    #[serde(default = "Shadow::black")]
    pub paint: Paint,
    #[serde(default)]
    pub offset: [f64; 2],
    #[serde(default)]
    pub blur: f64,
    #[serde(default = "one_f")]
    pub opacity: f64,
}

impl Shadow {
    fn black() -> Paint {
        Paint::Color(Color::Hex("#000000".into()))
    }
}

fn is_zero(v: &f64) -> bool {
    *v == 0.0
}
