//! A sequence's format: its picture size, frame rate and pixel aspect, and how media
//! of another size is placed by default. The rate is the sequence's own field; the
//! rest are its properties, so an older sequence without them reads as unset (the size
//! then comes from whoever shows it).

use crate::change::Change;
use crate::edit::{Applied, Edit};
use crate::model::{Id, Project, Sequence};
use crate::value::Value;
use crate::{Error, Result};

/// [width, height] in pixels.
pub const SIZE: &str = "editbrain.size";
/// [num, den]: a pixel's width over its height (1:1 square).
pub const ASPECT: &str = "editbrain.aspect";
/// "fit", "fill" or "1:1": how media of another size is placed, on a sequence (its
/// default), a track or an item (each overriding the one before).
pub const FIT: &str = "editbrain.fit";

pub const FITS: [&str; 3] = ["fit", "fill", "1:1"];

/// The color a sequence is composited and delivered in: "rec709" (and what a sequence
/// without one is), "rec2100-pq" or "rec2100-hlg" (HDR).
pub const COLOR: &str = "editbrain.color";

pub const COLORS: [&str; 3] = ["rec709", "rec2100-pq", "rec2100-hlg"];

/// A common format for a new sequence: its size and the rates it is made at.
#[derive(Clone, Debug, serde::Serialize)]
pub struct Preset {
    pub name: &'static str,
    pub size: (u32, u32),
    pub rates: &'static [(i64, i64)],
    /// The one usually chosen.
    pub rate: (i64, i64),
}

const FILM: (i64, i64) = (24000, 1001);
const NTSC: (i64, i64) = (30000, 1001);
const PAL: (i64, i64) = (25, 1);
const HD_RATES: &[(i64, i64)] = &[FILM, (24, 1), PAL, NTSC, (30, 1), (50, 1), (60000, 1001), (60, 1)];
const SOCIAL_RATES: &[(i64, i64)] = &[FILM, PAL, NTSC, (30, 1), (60000, 1001), (60, 1)];

pub const PRESETS: &[Preset] = &[
    Preset { name: "HD 1080", size: (1920, 1080), rates: HD_RATES, rate: FILM },
    Preset { name: "UHD 4K", size: (3840, 2160), rates: HD_RATES, rate: FILM },
    Preset { name: "HD 720", size: (1280, 720), rates: HD_RATES, rate: (60000, 1001) },
    Preset { name: "DCI 2K", size: (2048, 1080), rates: &[(24, 1), FILM, PAL, (48, 1)], rate: (24, 1) },
    Preset { name: "DCI 4K", size: (4096, 2160), rates: &[(24, 1), FILM, PAL, (48, 1)], rate: (24, 1) },
    Preset { name: "Vertical 9:16", size: (1080, 1920), rates: SOCIAL_RATES, rate: NTSC },
    Preset { name: "Feed 4:5", size: (1080, 1350), rates: SOCIAL_RATES, rate: NTSC },
    Preset { name: "Square", size: (1080, 1080), rates: SOCIAL_RATES, rate: NTSC },
];

#[derive(Clone, Debug, PartialEq, Eq, serde::Serialize)]
pub struct Format {
    pub size: Option<(u32, u32)>,
    pub rate: (i64, i64),
    pub aspect: (i64, i64),
    pub fit: String,
    /// One of `COLORS`.
    pub color: String,
}

fn pair(v: Option<&Value>) -> Option<(i64, i64)> {
    match v {
        Some(Value::List(l)) if l.len() == 2 => match (&l[0], &l[1]) {
            (Value::Int(a), Value::Int(b)) => Some((*a, *b)),
            _ => None,
        },
        _ => None,
    }
}

fn pair_value(a: i64, b: i64) -> Value {
    Value::List(vec![Value::Int(a), Value::Int(b)])
}

impl Sequence {
    pub fn format(&self) -> Format {
        let size = pair(self.props.get(SIZE)).and_then(|(w, h)| (w > 0 && h > 0).then_some((w as u32, h as u32)));
        let aspect = pair(self.props.get(ASPECT)).filter(|&(n, d)| n > 0 && d > 0).unwrap_or((1, 1));
        let fit = match self.props.get(FIT) {
            Some(Value::Text(t)) if FITS.contains(&t.as_str()) => t.clone(),
            _ => "fit".into(),
        };
        Format { size, rate: self.rate, aspect, fit, color: self.color().into() }
    }

    /// The color it is composited and delivered in: one of `COLORS`.
    pub fn color(&self) -> &'static str {
        match self.props.get(COLOR) {
            Some(Value::Text(t)) => COLORS.iter().find(|c| *c == t).copied().unwrap_or(COLORS[0]),
            _ => COLORS[0],
        }
    }

    /// Whether anything is on the sequence's tracks.
    pub fn is_empty(&self) -> bool {
        self.tracks.iter().all(|t| t.items.is_empty())
    }
}

/// What to change of a sequence's format; None leaves it.
#[derive(Clone, Debug, Default)]
pub struct FormatChange {
    pub size: Option<(u32, u32)>,
    pub rate: Option<(i64, i64)>,
    pub aspect: Option<(i64, i64)>,
    pub fit: Option<String>,
    pub color: Option<String>,
}

impl Project {
    /// A new sequence with a format: one edit, undone whole.
    pub fn add_sequence_as(&mut self, name: &str, rate: (i64, i64), change: &FormatChange) -> Result<(Id, Applied)> {
        let id = self.alloc();
        let s = Sequence { id, name: name.into(), rate, tracks: Vec::new(), props: [(crate::version::FAMILY.to_string(), Value::Int(id as i64))].into() };
        let applied = Edit::run(self, |e| {
            e.apply(Change::AddSequence(s))?;
            format_changes(e, id, change)
        })?;
        Ok((id, applied))
    }

    /// Change a sequence's format: its rate only while it is empty.
    pub fn set_format(&mut self, sequence: Id, change: &FormatChange) -> Result<Applied> {
        self.sequence(sequence)?;
        Edit::run(self, |e| format_changes(e, sequence, change))
    }
}

fn format_changes(e: &mut Edit, id: Id, c: &FormatChange) -> Result<()> {
    let s = e.p.sequence(id)?;
    if let Some(r) = c.rate
        && r != s.rate
    {
        e.apply(Change::SetRate { sequence: id, rate: r })?;
    }
    if let Some((w, h)) = c.size {
        if w == 0 || h == 0 || w > 16384 || h > 16384 || w % 2 == 1 || h % 2 == 1 {
            return Err(Error::Invalid(format!("a sequence's size is even, 2 to 16384 pixels a side: not {w}x{h}")));
        }
        e.apply(Change::SetProp { target: id, key: SIZE.into(), value: Some(pair_value(w as i64, h as i64)) })?;
    }
    if let Some((n, d)) = c.aspect {
        if n <= 0 || d <= 0 {
            return Err(Error::Invalid(format!("a pixel aspect is two positive numbers: not {n}:{d}")));
        }
        let value = (n != d).then(|| pair_value(n, d));
        e.apply(Change::SetProp { target: id, key: ASPECT.into(), value })?;
    }
    if let Some(f) = &c.fit {
        if !FITS.contains(&f.as_str()) {
            return Err(Error::Invalid(format!("fit is one of {}: not {f:?}", FITS.join(", "))));
        }
        e.apply(Change::SetProp { target: id, key: FIT.into(), value: Some(Value::Text(f.clone())) })?;
    }
    if let Some(c) = &c.color {
        if !COLORS.contains(&c.as_str()) {
            return Err(Error::Invalid(format!("a sequence's color is one of {}: not {c:?}", COLORS.join(", "))));
        }
        // Rec. 709 is what a sequence without the property is.
        let value = (c != COLORS[0]).then(|| Value::Text(c.clone()));
        e.apply(Change::SetProp { target: id, key: COLOR.into(), value })?;
    }
    Ok(())
}
