//! An item's matte stack (docs/compositing-audio-spec.md, steps 4 and 5; media::matte),
//! kept as its `MATTE` property: JSON {"sources": [source, ...]}, at most
//! media::matte::MAX_SOURCES, each {"id" (1 and up, given when added), "kind": "rectangle"
//! | "ellipse" | "spline" | "polygon" | "track", "combine" intersect | union | subtract |
//! replace, "invert", "opacity" 0 to 1, and:
//!
//! - a shape's "centre" [x, y] as shares of the picture, "rotation" in degrees (clockwise),
//!   "feather_inner" and "feather_outer" in sequence pixels (or "feather", half each);
//! - a rectangle's or ellipse's "size" [w, h] as shares of the picture, a rectangle's
//!   "roundness" (its corners' radius in pixels);
//! - a spline's or polygon's "points" (3 to media::matte::MAX_POINTS, round it in order:
//!   each {"at" [x, y] from the center in shares of the picture, "in" and "out" its
//!   handles from it, "feather" pixels more at that point, "smooth"}) and "size" its
//!   scale across and down (1, 1 as drawn);
//! - a track's "track" (a picture track's id) and "mode" alpha | alpha_inverted | luma |
//!   luma_inverted; one a stack;
//! - an automatic mask ("auto", step 6) or a rendered matte ("media", what freezing one
//!   makes): no shape settings; what each keeps besides (clicks, runs, refinement, a
//!   file) is crate::automask's, beside the stack;
//! - a key ("key", step 7; media::key): "keyer" chroma | luma | difference, "colour" [r, g,
//!   b] (chroma), "tolerance", "softness", "saturation" and "brightness" [low, high],
//!   "clip" [black, white], "grow", "blur" (pixels of the picture), "gamma", and a
//!   difference key's "compare" colour | brightness and "plate_frame" (the clip file's
//!   frame of its clean plate; -1 none);
//! - a shape's "follows": a tracker's point or plane track on the item's clip (an
//!   annotation's id; 0 none), and "follow_frame" the file frame it sits on as drawn
//!   (absent: the track's first). A point track moves the shape by how far the point has
//!   gone from there; a plane track corner-pins it by the plane's homography from there (a
//!   rectangle's or ellipse's center only). Its keyframes ride on top.
//!
//! A source's numbers have keyframes "matte.<id>.<setting>" (KEYED, and "points": the
//! whole shape a key, 7 numbers a point, at, in, out, feather; the count of points the
//! same in every key), in the item's source time as all its keys are.
//!
//! An item without one keeps its one mask (compositing's "mask_*"), which plays as a stack
//! of one source.

use text::tx;
use anyhow::{Result, bail, ensure};
use media::effects::MatteMode;
use media::matte::{Combine, MAX_POINTS, MAX_SOURCES, MatteSource, MatteStack, Shape, ShapePoint, SourceKind, shapes};
use serde_json::{Value as Json, json};
use timeline::{Props, Value};

/// The item property the stack is kept in.
pub const MATTE: &str = "editbrain.matte";

/// A source's settings with keyframes: name, numbers, range.
pub const KEYED: [(&str, usize, f64, f64); 16] = [
    ("centre", 2, -10.0, 10.0),
    ("size", 2, 0.0, 10.0),
    ("rotation", 1, -3600.0, 3600.0),
    ("roundness", 1, 0.0, 10000.0),
    ("feather_inner", 1, 0.0, 1000.0),
    ("feather_outer", 1, 0.0, 1000.0),
    ("opacity", 1, 0.0, 1.0),
    // A key's.
    ("colour", 3, 0.0, 1.0),
    ("tolerance", 1, 0.0, 4.0),
    ("softness", 1, 0.0, 4.0),
    ("saturation", 2, 0.0, 10.0),
    ("brightness", 2, -1.0, 2.0),
    ("clip", 2, 0.0, 1.0),
    ("grow", 1, -50.0, 50.0),
    ("blur", 1, 0.0, 50.0),
    ("gamma", 1, 0.1, 10.0),
];

/// Numbers a point takes in a "points" key: at, in, out (two each), feather.
pub const POINT_NUMBERS: usize = 7;

/// An item's stack (empty without one, or one not read).
pub fn of(props: &Props) -> MatteStack {
    match props.get(MATTE) {
        Some(v) => serde_json::to_value(v).ok().and_then(|j| parse(&j).ok()).unwrap_or_default(),
        None => MatteStack::default(),
    }
}

/// "matte.<id>.<setting>" as (id, numbers, lo, hi), if it is one ("points": 0 numbers,
/// any multiple of POINT_NUMBERS).
pub fn key_parts(name: &str) -> Option<(u32, usize, f64, f64)> {
    let rest = name.strip_prefix("matte.")?;
    let (id, setting) = rest.split_once('.')?;
    let id: u32 = id.parse().ok().filter(|i| *i >= 1)?;
    if setting == "points" {
        return Some((id, 0, -10.0, 10.0));
    }
    KEYED.iter().find(|k| k.0 == setting).map(|k| (id, k.1, k.2, k.3))
}

/// Whether `n` numbers fit setting `name`'s keys.
pub fn key_fits(name: &str, n: usize) -> bool {
    match key_parts(name) {
        Some((_, 0, _, _)) => n >= 3 * POINT_NUMBERS && n <= MAX_POINTS * POINT_NUMBERS && n % POINT_NUMBERS == 0,
        Some((_, k, _, _)) => k == n,
        None => false,
    }
}

/// A shape's points as a "points" key's numbers.
pub fn point_numbers(shape: &Shape) -> Vec<f64> {
    shape.points.iter().flat_map(|p| [p.at[0], p.at[1], p.h_in[0], p.h_in[1], p.h_out[0], p.h_out[1], p.feather].map(|x| x as f64)).collect()
}

/// Setting "<id>.<setting>" of `stack`'s source set to `v`, inside its range (a source it
/// hasn't, or a value of another shape: as it was). A "points" key gives a drawn shape its
/// points there (kept in the registry, its smooth flags as drawn).
pub fn key(stack: &mut MatteStack, rest: &str, v: &[f64]) {
    let name = format!("matte.{rest}");
    let Some((id, _, lo, hi)) = key_parts(&name) else { return };
    if !key_fits(&name, v.len()) {
        return;
    }
    let setting = rest.split_once('.').map(|x| x.1).unwrap_or_default();
    let Some(s) = stack.get_mut(id) else { return };
    let c = |x: f64| x.clamp(lo, hi) as f32;
    match setting {
        "centre" if s.kind.is_shape() => s.centre = [c(v[0]), c(v[1])],
        "size" if s.kind.is_shape() => s.size = [c(v[0]), c(v[1])],
        "rotation" if s.kind.is_shape() => s.rotation = c(v[0]),
        "roundness" if s.kind == SourceKind::Rectangle => s.roundness = c(v[0]),
        "feather_inner" if s.kind.is_shape() => s.inner = c(v[0]),
        "feather_outer" if s.kind.is_shape() => s.outer = c(v[0]),
        "opacity" => s.opacity = c(v[0]),
        "colour" if s.kind == SourceKind::Key => s.key.colour = [c(v[0]), c(v[1]), c(v[2])],
        "tolerance" if s.kind == SourceKind::Key => s.key.tolerance = c(v[0]),
        "softness" if s.kind == SourceKind::Key => s.key.softness = c(v[0]),
        "saturation" if s.kind == SourceKind::Key => s.key.saturation = [c(v[0]), c(v[1])],
        "brightness" if s.kind == SourceKind::Key => s.key.brightness = [c(v[0]), c(v[1])],
        "clip" if s.kind == SourceKind::Key => s.key.clip = [c(v[0]), c(v[1])],
        "grow" if s.kind == SourceKind::Key => s.key.grow = c(v[0]),
        "blur" if s.kind == SourceKind::Key => s.key.blur = c(v[0]),
        "gamma" if s.kind == SourceKind::Key => s.key.gamma = c(v[0]),
        "points" if s.kind.is_drawn() => {
            let Some(base) = shapes::get(s.shape) else { return };
            if base.points.len() * POINT_NUMBERS != v.len() {
                return;
            }
            let points = base
                .points
                .iter()
                .zip(v.chunks(POINT_NUMBERS))
                .map(|(b, k)| ShapePoint { at: [c(k[0]), c(k[1])], h_in: [c(k[2]), c(k[3])], h_out: [c(k[4]), c(k[5])], feather: (k[6] as f32).clamp(-1000.0, 1000.0), smooth: b.smooth })
                .collect();
            s.shape = shapes::put(Shape { points });
        }
        _ => {}
    }
}

fn pair(k: &str, v: &Json, lo: f32, hi: f32) -> Result<[f32; 2]> {
    match v.as_array().map(|a| a.iter().map(|x| x.as_f64()).collect::<Option<Vec<f64>>>()) {
        Some(Some(a)) if a.len() == 2 && a.iter().all(|x| (lo as f64..=hi as f64).contains(x)) => Ok([a[0] as f32, a[1] as f32]),
        _ => bail!(tx!("{k} is [x, y], each {lo} to {hi}")),
    }
}

fn number(k: &str, v: &Json, lo: f64, hi: f64) -> Result<f32> {
    match v.as_f64() {
        Some(x) if (lo..=hi).contains(&x) => Ok(x as f32),
        _ => bail!(tx!("{k} is a number from {lo} to {hi}, not {v}")),
    }
}

/// `base` with the fields `j` gives changed (a source's JSON, all or some of it).
pub fn source_from(j: &Json, base: MatteSource) -> Result<MatteSource> {
    let Some(m) = j.as_object() else { bail!(tx!("a matte source is a JSON object")) };
    let mut s = base;
    let mut track: Option<u64> = match s.kind {
        SourceKind::Track { track, .. } => Some(track),
        _ => None,
    };
    let mut mode = match s.kind {
        SourceKind::Track { mode, .. } => mode,
        _ => MatteMode::Alpha,
    };
    let mut kind = s.kind.name().to_string();
    let mut points: Option<Shape> = None;
    for (k, v) in m {
        match k.as_str() {
            "id" => {}
            "kind" => kind = v.as_str().unwrap_or_default().to_string(),
            "centre" | "center" => s.centre = pair(k, v, -10.0, 10.0)?,
            "size" => s.size = pair(k, v, 0.0, 10.0)?,
            "rotation" => s.rotation = number(k, v, -3600.0, 3600.0)?,
            "roundness" => s.roundness = number(k, v, 0.0, 10000.0)?,
            "points" => points = Some(shape_from(v)?),
            "track" => track = Some(v.as_u64().ok_or_else(|| anyhow::anyhow!(tx!("track is a picture track's id")))?),
            "mode" => mode = MatteMode::parse(v.as_str().unwrap_or_default()).ok_or_else(|| anyhow::anyhow!(tx!("no track matte mode {v}: {modes}", modes = MatteMode::ALL.map(|m| m.name()).join(", "))))?,
            "combine" => s.combine = Combine::parse(v.as_str().unwrap_or_default()).ok_or_else(|| anyhow::anyhow!(tx!("no combine {v}: {choices}", choices = Combine::ALL.map(|c| c.name()).join(", "))))?,
            "invert" => s.invert = v.as_bool().ok_or_else(|| anyhow::anyhow!(tx!("invert is true or false")))?,
            "feather" => s = s.with_feather(number(k, v, 0.0, 2000.0)?),
            "feather_inner" => s.inner = number(k, v, 0.0, 1000.0)?,
            "feather_outer" => s.outer = number(k, v, 0.0, 1000.0)?,
            "opacity" => s.opacity = number(k, v, 0.0, 1.0)?,
            "follows" => s.follows = v.as_u64().ok_or_else(|| anyhow::anyhow!(tx!("follows is a point or plane track's id, or 0 for none")))?,
            "follow_frame" => s.follow_frame = number(k, v, -1.0, 1e9)?,
            "keyer" => s.key.keyer = media::key::Keyer::parse(v.as_str().unwrap_or_default()).ok_or_else(|| anyhow::anyhow!(tx!("a keyer is chroma, luma or difference, not {v}")))?,
            "colour" | "color" => {
                let a = v.as_array().filter(|a| a.len() == 3).ok_or_else(|| anyhow::anyhow!(tx!("a key's color is [r, g, b], each 0 to 1")))?;
                let mut c = [0.0f32; 3];
                for (i, x) in a.iter().enumerate() {
                    c[i] = number("colour", x, 0.0, 1.0)?;
                }
                s.key.colour = c;
            }
            "tolerance" => s.key.tolerance = number(k, v, 0.0, 4.0)?,
            "softness" => s.key.softness = number(k, v, 0.0, 4.0)?,
            "saturation" => s.key.saturation = pair(k, v, 0.0, 10.0)?,
            "brightness" => s.key.brightness = pair(k, v, -1.0, 2.0)?,
            "clip" => s.key.clip = pair(k, v, 0.0, 1.0)?,
            "grow" => s.key.grow = number(k, v, -50.0, 50.0)?,
            "blur" => s.key.blur = number(k, v, 0.0, 50.0)?,
            "gamma" => s.key.gamma = number(k, v, 0.1, 10.0)?,
            "compare" => {
                s.key.luma_only = match v.as_str().unwrap_or_default() {
                    "colour" | "color" => false,
                    "brightness" | "luma" => true,
                    _ => bail!(tx!("a difference key compares \"colour\" or \"brightness\", not {v}")),
                }
            }
            "despill" => {} // AddMatteSource's: whether a chroma key brings its despill
            "plate_frame" => s.key.plate_frame = v.as_i64().filter(|f| *f >= -1).ok_or_else(|| anyhow::anyhow!(tx!("plate_frame is the clip file's frame of the clean plate (-1: none)")))?,
            _ => bail!(tx!("a matte source has no {k:?}: id, kind, centre, size, rotation, roundness, points, track, mode, combine, invert, feather, feather_inner, feather_outer, opacity, follows, follow_frame; a key's keyer, colour, tolerance, softness, saturation, brightness, clip, grow, blur, gamma, compare, plate_frame")),
        }
    }
    let was_drawn = base.kind.is_drawn();
    let has_points = points.is_some();
    s.kind = match kind.as_str() {
        "rectangle" => SourceKind::Rectangle,
        "ellipse" => SourceKind::Ellipse,
        "spline" | "polygon" => {
            if let Some(p) = points {
                s.shape = shapes::put(p);
            }
            let Some(shape) = shapes::get(s.shape).filter(|_| s.shape != 0) else { bail!(tx!("a {kind} has its \"points\" (3 to {MAX_POINTS})")) };
            ensure!(shape.points.len() >= 3, tx!("a {kind} has 3 points or more, not {points}", points = shape.points.len()));
            // A shape drawn now, its size not given: its points as drawn.
            if !was_drawn && m.get("size").is_none() {
                s.size = [1.0, 1.0];
            }
            if kind == "spline" { SourceKind::Spline } else { SourceKind::Polygon }
        }
        "track" => {
            let Some(track) = track.filter(|t| *t != 0) else { bail!(tx!("a track source names its track (\"track\": a picture track's id)")) };
            for f in ["feather", "feather_inner", "feather_outer"] {
                ensure!(m.get(f).and_then(Json::as_f64).is_none_or(|f| f == 0.0), tx!("a track source has no feather (its picture's edge is its own)"));
            }
            s.inner = 0.0;
            s.outer = 0.0;
            ensure!(s.follows == 0, tx!("a track source follows its own track's picture, not a tracker's track"));
            SourceKind::Track { track, mode }
        }
        "key" => {
            for f in ["centre", "center", "size", "rotation", "roundness", "points", "track", "mode", "feather", "feather_inner", "feather_outer", "follows", "follow_frame"] {
                ensure!(m.get(f).is_none(), tx!("a key has no {f}: it is pulled from the picture (its own settings: keyer, colour, tolerance, softness, saturation, brightness, clip, grow, blur, gamma, compare, plate_frame)"));
            }
            s.inner = 0.0;
            s.outer = 0.0;
            s.follows = 0;
            SourceKind::Key
        }
        "auto" | "media" => {
            for f in ["centre", "center", "size", "rotation", "roundness", "points", "track", "mode", "feather", "feather_inner", "feather_outer", "follows", "follow_frame"] {
                ensure!(m.get(f).is_none(), tx!("an {kind} source has no {f}: its matte is made, not drawn (combine, invert and opacity are its own)"));
            }
            s.inner = 0.0;
            s.outer = 0.0;
            s.follows = 0;
            if kind == "auto" { SourceKind::Auto } else { SourceKind::Media }
        }
        "paint" => {
            for f in ["centre", "center", "size", "rotation", "roundness", "points", "track", "mode", "feather", "feather_inner", "feather_outer", "follows", "follow_frame"] {
                ensure!(m.get(f).is_none(), tx!("a paint source has no {f}: it is the item's matte strokes (combine, invert and opacity are its own)"));
            }
            s.inner = 0.0;
            s.outer = 0.0;
            s.follows = 0;
            SourceKind::Paint
        }
        _ => bail!(tx!("no matte source kind {kind:?}: rectangle, ellipse, spline, polygon, track, auto, key or paint")),
    };
    if has_points && !s.kind.is_drawn() {
        bail!(tx!("only a spline or polygon has points"));
    }
    if !s.kind.is_layered() {
        s.shape = 0;
    }
    if s.kind.is_image() && base.kind != s.kind {
        s.shape = 0;
    }
    Ok(s)
}

/// A drawn shape's points from their JSON.
pub fn shape_from(v: &Json) -> Result<Shape> {
    let Some(a) = v.as_array() else { bail!(tx!("points is a list of {{\"at\": [x, y], \"in\", \"out\", \"feather\", \"smooth\"}}")) };
    ensure!((3..=MAX_POINTS).contains(&a.len()), tx!("a shape has 3 to {MAX_POINTS} points, not {points}", points = a.len()));
    let mut points = Vec::with_capacity(a.len());
    for (i, p) in a.iter().enumerate() {
        let Some(o) = p.as_object() else { bail!(tx!("point {i} is {{\"at\": [x, y], ...}}")) };
        let mut q = ShapePoint { smooth: true, ..ShapePoint::default() };
        let mut at = false;
        for (k, v) in o {
            match k.as_str() {
                "at" => {
                    q.at = pair("at", v, -10.0, 10.0)?;
                    at = true;
                }
                "in" => q.h_in = pair("in", v, -10.0, 10.0)?,
                "out" => q.h_out = pair("out", v, -10.0, 10.0)?,
                "feather" => q.feather = number("feather", v, -1000.0, 1000.0)?,
                "smooth" => q.smooth = v.as_bool().ok_or_else(|| anyhow::anyhow!(tx!("smooth is true or false")))?,
                _ => bail!(tx!("a point has no {k:?}: at, in, out, feather, smooth")),
            }
        }
        ensure!(at, tx!("point {i} has its \"at\""));
        points.push(q);
    }
    Ok(Shape { points })
}

/// A drawn shape's points as JSON.
pub fn shape_json(shape: &Shape) -> Json {
    json!(shape.points.iter().map(|p| json!({"at": p.at, "in": p.h_in, "out": p.h_out, "feather": p.feather, "smooth": p.smooth})).collect::<Vec<_>>())
}

/// A stack from its JSON ({"sources": [...]}, or the list alone): checked.
pub fn parse(j: &Json) -> Result<MatteStack> {
    let list = j.get("sources").unwrap_or(j);
    let Some(a) = list.as_array() else { bail!(tx!("a matte stack is {{\"sources\": [...]}}")) };
    ensure!(a.len() <= MAX_SOURCES, tx!("a matte stack has at most {MAX_SOURCES} sources, not {sources}", sources = a.len()));
    let mut out: Vec<MatteSource> = Vec::new();
    for (i, x) in a.iter().enumerate() {
        let id = match x.get("id") {
            Some(v) => v.as_u64().filter(|i| *i >= 1 && *i <= u32::MAX as u64).ok_or_else(|| anyhow::anyhow!(tx!("a source's id is a whole number from 1")))? as u32,
            None => (i + 1) as u32,
        };
        ensure!(!out.iter().any(|s| s.id == id), tx!("two sources have id {id}"));
        let mut s = source_from(x, MatteSource { id, ..MatteSource::default() })?;
        s.id = id;
        out.push(s);
    }
    ensure!(out.iter().filter(|s| matches!(s.kind, SourceKind::Track { .. })).count() <= 1, tx!("a matte stack has at most one track source"));
    Ok(MatteStack::from_slice(&out))
}

/// One source as JSON.
pub fn source_json(s: &MatteSource) -> Json {
    let mut j = json!({"id": s.id, "kind": s.kind.name(), "combine": s.combine.name(), "invert": s.invert, "opacity": s.opacity});
    match s.kind {
        SourceKind::Track { track, mode } => {
            j["track"] = json!(track);
            j["mode"] = json!(mode.name());
        }
        SourceKind::Auto | SourceKind::Media | SourceKind::Paint => {}
        SourceKind::Key => {
            let k = &s.key;
            j["keyer"] = json!(k.keyer.name());
            j["colour"] = json!(k.colour);
            j["tolerance"] = json!(k.tolerance);
            j["softness"] = json!(k.softness);
            j["saturation"] = json!(k.saturation);
            j["brightness"] = json!(k.brightness);
            j["clip"] = json!(k.clip);
            j["grow"] = json!(k.grow);
            j["blur"] = json!(k.blur);
            j["gamma"] = json!(k.gamma);
            j["compare"] = json!(if k.luma_only { "brightness" } else { "colour" });
            j["plate_frame"] = json!(k.plate_frame);
        }
        _ => {
            j["centre"] = json!(s.centre);
            j["size"] = json!(s.size);
            j["rotation"] = json!(s.rotation);
            j["feather_inner"] = json!(s.inner);
            j["feather_outer"] = json!(s.outer);
            if s.kind == SourceKind::Rectangle {
                j["roundness"] = json!(s.roundness);
            }
            if s.kind.is_drawn() {
                j["points"] = shapes::get(s.shape).map_or(json!([]), |sh| shape_json(&sh));
            }
            if s.follows != 0 {
                j["follows"] = json!(s.follows);
                if s.follow_frame >= 0.0 {
                    j["follow_frame"] = json!(s.follow_frame);
                }
            }
        }
    }
    j
}

/// A stack as JSON.
pub fn to_json(st: &MatteStack) -> Json {
    json!({"sources": st.sources().map(source_json).collect::<Vec<_>>()})
}

/// The property to keep (None: no sources, the property taken away).
pub fn to_value(st: &MatteStack) -> Option<Value> {
    if st.is_empty() {
        return None;
    }
    serde_json::from_value(to_json(st)).ok()
}

/// A tracker's track a shape follows: its samples (timeline::tracks), whether a plane,
/// and the file frame the shape sits on as drawn.
#[derive(Clone, Debug)]
pub struct Follow {
    pub plane: bool,
    pub samples: timeline::tracks::Samples,
    pub frame: f64,
}

impl Follow {
    /// Annotation `id` of `project` as a track a shape on clip `clip` follows, from file
    /// frame `frame` (below 0: its first sample's).
    pub fn of(project: &timeline::Project, id: u64, clip: u64, frame: f32) -> Option<Follow> {
        let a = project.annotations.get(&id)?;
        let plane = match a.kind.as_str() {
            timeline::tracks::POINT => false,
            timeline::tracks::PLANE => true,
            _ => return None,
        };
        if a.target != clip {
            return None;
        }
        let samples = a.props.get(timeline::tracks::SAMPLES).and_then(|v| serde_json::to_value(v).ok()).map(|v| timeline::tracks::parse(&v)).unwrap_or_default();
        let first = samples.first()?[0];
        Some(Follow { plane, samples, frame: if frame >= 0.0 { frame as f64 } else { first } })
    }

    /// The track's values at file frame `f`: there (between samples, in a line), else the
    /// nearest it has (held past its ends).
    fn values(&self, f: f64) -> Option<Vec<f64>> {
        timeline::tracks::at(&self.samples, f)
            .or_else(|| timeline::tracks::nearest(&self.samples, f, true).map(|s| s[1..].to_vec()))
            .or_else(|| timeline::tracks::nearest(&self.samples, f, false).map(|s| s[1..].to_vec()))
    }

    /// How the picture has moved at file frame `f` from where the shape was drawn: a
    /// homography on the picture's shares (row-major).
    pub fn matrix(&self, f: f64) -> Option<[f64; 9]> {
        let (now, then) = (self.values(f)?, self.values(self.frame)?);
        if !self.plane {
            ensure_len(&now, 2)?;
            ensure_len(&then, 2)?;
            return Some([1.0, 0.0, now[0] - then[0], 0.0, 1.0, now[1] - then[1], 0.0, 0.0, 1.0]);
        }
        ensure_len(&now, 9)?;
        ensure_len(&then, 9)?;
        let h = |v: &[f64]| -> [f64; 9] { std::array::from_fn(|i| v[i]) };
        Some(mul(&h(&now), &inverse(&h(&then))?))
    }
}

fn ensure_len(v: &[f64], n: usize) -> Option<()> {
    (v.len() >= n && v[..n].iter().all(|x| x.is_finite())).then_some(())
}

fn mul(a: &[f64; 9], b: &[f64; 9]) -> [f64; 9] {
    std::array::from_fn(|k| {
        let (r, c) = (k / 3, k % 3);
        (0..3).map(|i| a[r * 3 + i] * b[i * 3 + c]).sum()
    })
}

fn inverse(m: &[f64; 9]) -> Option<[f64; 9]> {
    let [a, b, c, d, e, f, g, h, i] = *m;
    let det = a * (e * i - f * h) - b * (d * i - f * g) + c * (d * h - e * g);
    if det.abs() < 1e-12 {
        return None;
    }
    let k = 1.0 / det;
    Some([(e * i - f * h) * k, (c * h - b * i) * k, (b * f - c * e) * k, (f * g - d * i) * k, (a * i - c * g) * k, (c * d - a * f) * k, (d * h - e * g) * k, (b * g - a * h) * k, (a * e - b * d) * k])
}

/// Point `p` (shares of the picture) through homography `m`.
pub fn through(m: &[f64; 9], p: [f32; 2]) -> [f32; 2] {
    let (x, y) = (p[0] as f64, p[1] as f64);
    let w = m[6] * x + m[7] * y + m[8];
    let w = if w.abs() < 1e-12 { 1e-12 } else { w };
    [((m[0] * x + m[1] * y + m[2]) / w) as f32, ((m[3] * x + m[4] * y + m[5]) / w) as f32]
}

/// `m`'s inverse (identity if it has none).
pub fn undo(m: &[f64; 9]) -> [f64; 9] {
    inverse(m).unwrap_or([1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0])
}

/// Source `s` moved as the picture has (`m`, on the picture's shares), the picture `size`
/// pixels (its shape's rotation is in pixels): a rectangle's or ellipse's center goes where
/// `m` takes it; a drawn shape's points (and their handles' ends) each go there.
pub fn followed(s: &MatteSource, m: &[f64; 9], size: [f32; 2]) -> MatteSource {
    let mut out = *s;
    out.centre = through(m, s.centre);
    // A move alone (a point track): the center, the points with it.
    let moved_only = m[0] == 1.0 && m[1] == 0.0 && m[3] == 0.0 && m[4] == 1.0 && m[6] == 0.0 && m[7] == 0.0 && m[8] == 1.0;
    if !s.kind.is_drawn() || moved_only {
        return out;
    }
    let Some(shape) = shapes::get(s.shape) else { return out };
    let share = |px: [f32; 2]| [px[0] / size[0], px[1] / size[1]];
    let local = |q: [f32; 2]| -> [f32; 2] {
        // Picture shares back to `out`'s own (from its center, before its size and turn).
        let w0 = [(q[0] - out.centre[0]) * size[0], (q[1] - out.centre[1]) * size[1]];
        let (sn, cs) = out.rotation.to_radians().sin_cos();
        let w = [cs * w0[0] + sn * w0[1], -sn * w0[0] + cs * w0[1]];
        let d = |a: f32| if a.abs() < 1e-9 { 1e-9 } else { a };
        [w[0] / d(out.size[0] * size[0]), w[1] / d(out.size[1] * size[1])]
    };
    let moved = |v: [f32; 2]| local(through(m, share(s.place(v, [0.0, 0.0], size))));
    let points = shape
        .points
        .iter()
        .map(|p| {
            let at = moved(p.at);
            let end = |h: [f32; 2]| {
                let q = moved([p.at[0] + h[0], p.at[1] + h[1]]);
                [q[0] - at[0], q[1] - at[1]]
            };
            ShapePoint { at, h_in: end(p.h_in), h_out: end(p.h_out), ..*p }
        })
        .collect();
    out.shape = shapes::put(Shape { points });
    out
}

/// The next id a source added to `st` gets.
pub fn next_id(st: &MatteStack) -> u32 {
    st.sources().map(|s| s.id).max().unwrap_or(0) + 1
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn stacks_go_round_and_are_checked() {
        let j = json!({"sources": [
            {"kind": "rectangle", "centre": [0.4, 0.5], "size": [0.6, 0.7], "feather": 6, "rotation": 10, "roundness": 4},
            {"id": 5, "kind": "ellipse", "combine": "subtract", "invert": true, "opacity": 0.5},
            {"kind": "track", "track": 42, "mode": "luma", "combine": "union"}]});
        let st = parse(&j).unwrap();
        assert_eq!(st.len(), 3);
        assert_eq!(st.track(), Some((42, MatteMode::Luma)));
        let back = parse(&to_json(&st)).unwrap();
        assert_eq!(st, back);
        for bad in [json!({"sources": [{"kind": "spline"}]}), json!({"sources": [{"kind": "track"}]}), json!({"sources": [{"kind": "ellipse", "feather": -1}]}),
                    json!({"sources": [{"id": 2, "kind": "ellipse"}, {"id": 2, "kind": "rectangle"}]}),
                    json!({"sources": [{"kind": "track", "track": 1}, {"kind": "track", "track": 2}]}), json!({"sources": [{"kind": "ellipse", "wobble": 1}]})] {
            assert!(parse(&bad).is_err(), "{bad} refused");
        }
        // A spline: its points read and written; a key of all its points moves them, a key
        // of another count is not its.
        let j = json!({"sources": [{"kind": "spline", "points": [{"at": [0, -0.2]}, {"at": [0.2, 0.1], "smooth": false}, {"at": [-0.2, 0.1], "feather": 4}], "feather_inner": 2, "feather_outer": 6}]});
        let mut sp = parse(&j).unwrap();
        assert_eq!(sp.get(1).unwrap().size, [1.0, 1.0], "drawn at its own scale");
        assert_eq!(parse(&to_json(&sp)).unwrap(), sp);
        let shape = shapes::get(sp.get(1).unwrap().shape).unwrap();
        let mut v = point_numbers(&shape);
        v[0] = 0.05;
        key(&mut sp, "1.points", &v);
        let moved = shapes::get(sp.get(1).unwrap().shape).unwrap();
        assert_eq!(moved.points[0].at, [0.05, -0.2]);
        assert!(!moved.points[1].smooth, "its corners kept");
        key(&mut sp, "1.points", &v[..14]);
        assert_eq!(sp.get(1).unwrap().shape, shapes::put(moved.as_ref().clone()), "two points' worth: not its key");
        assert!(key_fits("matte.1.points", 21) && !key_fits("matte.1.points", 20) && !key_fits("matte.1.points", 14));
        for bad in [json!({"sources": [{"kind": "spline", "points": [{"at": [0, 0]}, {"at": [1, 0]}]}]}), json!({"sources": [{"kind": "polygon"}]}),
                    json!({"sources": [{"kind": "ellipse", "points": [{"at": [0, 0]}, {"at": [1, 0]}, {"at": [0, 1]}]}]}), json!({"sources": [{"kind": "spline", "points": [{"in": [0, 0]}, {"at": [1, 0]}, {"at": [0, 1]}]}]})] {
            assert!(parse(&bad).is_err(), "{bad} refused");
        }
        // Following: a point track moves the shape by how far the point has gone; a plane's
        // homography takes each point where it takes the picture.
        let pts = |v: &[[f32; 2]]| Shape { points: v.iter().map(|&at| ShapePoint { at, ..ShapePoint::default() }).collect() };
        let sq = MatteSource { kind: SourceKind::Polygon, centre: [0.5, 0.5], size: [1.0, 1.0], shape: shapes::put(pts(&[[-0.1, -0.1], [0.1, -0.1], [0.1, 0.1], [-0.1, 0.1]])), ..MatteSource::default() };
        let point = Follow { plane: false, samples: vec![vec![10.0, 0.5, 0.5, 1.0], vec![20.0, 0.6, 0.45, 1.0]], frame: 10.0 };
        let m = point.matrix(15.0).unwrap();
        let f = followed(&sq, &m, [200.0, 100.0]);
        assert!((f.centre[0] - 0.55).abs() < 1e-6 && (f.centre[1] - 0.475).abs() < 1e-6, "{:?}", f.centre);
        assert_eq!(shapes::get(f.shape).unwrap().points[0].at, [-0.1, -0.1], "a point track moves the center, the points with it");
        assert_eq!(point.matrix(40.0), point.matrix(20.0), "held past its last sample");
        // A plane scaling the picture by 2 about its top left from frame 0 to 10.
        let id = [1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0, 1.0];
        let twice = [2.0, 0.0, 0.0, 0.0, 2.0, 0.0, 0.0, 0.0, 1.0, 1.0];
        let plane = Follow { plane: true, samples: vec![[&[0.0][..], &id[..]].concat(), [&[10.0][..], &twice[..]].concat()], frame: 0.0 };
        let f = followed(&MatteSource { centre: [0.2, 0.2], ..sq }, &plane.matrix(10.0).unwrap(), [200.0, 100.0]);
        let corner = shapes::get(f.shape).unwrap().points[2].at;
        // Its corner was at 0.3, 0.3 of the picture: now 0.6, 0.6, its center 0.4, 0.4.
        assert!((f.centre[0] - 0.4).abs() < 1e-6 && (corner[0] - 0.2).abs() < 1e-5 && (corner[1] - 0.2).abs() < 1e-5, "{:?} {corner:?}", f.centre);
        let j = json!({"sources": [{"kind": "ellipse", "follows": 77, "follow_frame": 12}]});
        let fs = parse(&j).unwrap();
        assert_eq!((fs.get(1).unwrap().follows, fs.get(1).unwrap().follow_frame), (77, 12.0));
        assert_eq!(parse(&to_json(&fs)).unwrap(), fs);
        assert!(parse(&json!({"sources": [{"kind": "track", "track": 3, "follows": 5}]})).is_err());
        let mut st = st;
        key(&mut st, "1.centre", &[0.2, 0.3]);
        key(&mut st, "5.opacity", &[2.0]);
        assert_eq!(st.get_mut(1).unwrap().centre, [0.2, 0.3]);
        assert_eq!(st.get_mut(5).unwrap().opacity, 1.0, "clamped to its range");
        assert_eq!(key_parts("matte.3.size"), Some((3, 2, 0.0, 10.0)));
        assert_eq!(key_parts("matte.0.size"), None);
        assert_eq!(next_id(&st), 6);
    }
}
