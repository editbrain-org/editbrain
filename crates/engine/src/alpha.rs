//! How a clip's alpha element is read: its own setting (`ALPHA`, `ALPHA_INVERT`), a
//! subclip following its clip; straight and not inverted when nothing is set. Where it
//! plays, the item's own alpha mode then applies to what this gives.

use text::tx;
use anyhow::{Result, bail};
use media::composite::AlphaMode;
use timeline::clip::{ALPHA, ALPHA_INVERT, SUBCLIP_OF};
use timeline::{Id, Item, Project, Value};

#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub enum Read {
    #[default]
    Straight,
    Premultiplied,
    Ignore,
}

impl Read {
    pub fn name(self) -> &'static str {
        match self {
            Read::Straight => "straight",
            Read::Premultiplied => "premultiplied",
            Read::Ignore => "ignore",
        }
    }

    pub fn parse(s: &str) -> Result<Read> {
        Ok(match s {
            "straight" => Read::Straight,
            "premultiplied" => Read::Premultiplied,
            "ignore" => Read::Ignore,
            _ => bail!(tx!("alpha is read as \"straight\", \"premultiplied\" or \"ignore\": not {s:?}")),
        })
    }
}

/// A clip's: how its alpha is read and whether it is inverted.
pub fn of_clip(project: &Project, mut clip: Id) -> (Read, bool) {
    let (mut read, mut invert) = (None, None);
    for _ in 0..8 {
        let Ok(o) = project.object(clip) else { break };
        if read.is_none()
            && let Some(Value::Text(s)) = o.props.get(ALPHA)
        {
            read = Read::parse(s).ok();
        }
        if invert.is_none()
            && let Some(Value::Bool(b)) = o.props.get(ALPHA_INVERT)
        {
            invert = Some(*b);
        }
        match o.props.get(SUBCLIP_OF) {
            Some(Value::Int(of)) if *of > 0 => clip = *of as Id,
            _ => break,
        }
    }
    (read.unwrap_or_default(), invert.unwrap_or(false))
}

/// An item's: its clip's, straight for media cut in directly.
pub fn of_item(project: &Project, item: &Item) -> (Read, bool) {
    match &item.source {
        timeline::Source::Clip { clip, .. } => of_clip(project, *clip),
        _ => (Read::default(), false),
    }
}

/// The alpha mode an item of a clip read so plays with, its own being `item`: ignored
/// by either is solid; inverted by one (not both) is inverted.
pub fn mode((read, invert): (Read, bool), item: AlphaMode) -> AlphaMode {
    match (read, item) {
        (Read::Ignore, _) | (_, AlphaMode::Ignore) => AlphaMode::Ignore,
        (_, AlphaMode::Invert) if invert => AlphaMode::Use,
        (_, AlphaMode::Invert) => AlphaMode::Invert,
        (_, AlphaMode::Use) if invert => AlphaMode::Invert,
        (_, AlphaMode::Use) => AlphaMode::Use,
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_clips_alpha_and_its_items_combine() {
        assert_eq!(mode((Read::Straight, false), AlphaMode::Use), AlphaMode::Use);
        assert_eq!(mode((Read::Premultiplied, true), AlphaMode::Use), AlphaMode::Invert);
        assert_eq!(mode((Read::Straight, true), AlphaMode::Invert), AlphaMode::Use);
        assert_eq!(mode((Read::Ignore, true), AlphaMode::Invert), AlphaMode::Ignore);
        assert_eq!(mode((Read::Straight, false), AlphaMode::Ignore), AlphaMode::Ignore);
        assert!(Read::parse("sideways").is_err());
        assert_eq!(Read::parse("premultiplied").unwrap(), Read::Premultiplied);
    }
}
