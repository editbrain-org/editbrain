//! Transitions at cuts. A transition is a property of the item after the cut (the
//! incoming one): its kind, its length in the sequence's frames, how it sits on the cut,
//! and the id of the item it comes from. It applies while that item still ends where
//! this one starts; once the outgoing item is gone, replaced or moved away, it lapses.
//!
//! An item's start or end with nothing against it can have one too, from or to nothing:
//! at the start the same property with no outgoing item (`from` 0), at the end
//! `TRANSITION_OUT`. Either plays inside the item, so it needs no handles, and lapses
//! once something butts against that edge (it is a cut then).
//!
//! These are the properties the timeline itself looks at: a split keeps a transition
//! with the cut or edge it belongs to (see `Edit::split`).

use std::collections::BTreeMap;

use crate::model::{Id, Track};
use crate::value::Value;

/// The incoming item's property holding its transition.
pub const TRANSITION: &str = "editbrain.transition";
/// An item's property holding its transition to nothing at its end.
pub const TRANSITION_OUT: &str = "editbrain.transition_out";

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Kind {
    Dissolve,
    DipBlack,
    DipWhite,
    WipeLeft,
    WipeRight,
    WipeUp,
    WipeDown,
}

impl Kind {
    pub const ALL: [Kind; 7] = [Kind::Dissolve, Kind::DipBlack, Kind::DipWhite, Kind::WipeLeft, Kind::WipeRight, Kind::WipeUp, Kind::WipeDown];

    pub fn name(self) -> &'static str {
        match self {
            Kind::Dissolve => "dissolve",
            Kind::DipBlack => "dip_black",
            Kind::DipWhite => "dip_white",
            Kind::WipeLeft => "wipe_left",
            Kind::WipeRight => "wipe_right",
            Kind::WipeUp => "wipe_up",
            Kind::WipeDown => "wipe_down",
        }
    }

    pub fn parse(s: &str) -> Option<Kind> {
        Kind::ALL.into_iter().find(|k| k.name() == s)
    }
}

/// How a sound dissolve's two sides are weighted across it. Picture ignores it.
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub enum Curve {
    /// sin and cos of a quarter turn: the power stays the same through it, so two
    /// unrelated sounds keep their loudness (3 dB down each at the middle).
    #[default]
    EqualPower,
    /// Straight lines summing to one: right for one sound into a continuation of itself.
    Linear,
}

impl Curve {
    pub fn name(self) -> &'static str {
        match self {
            Curve::EqualPower => "equal_power",
            Curve::Linear => "linear",
        }
    }

    pub fn parse(s: &str) -> Option<Curve> {
        [Curve::EqualPower, Curve::Linear].into_iter().find(|c| c.name() == s)
    }

    /// The incoming and outgoing gains at `x` of the way through (0 to 1).
    pub fn gains(self, x: f64) -> (f64, f64) {
        let x = x.clamp(0.0, 1.0);
        match self {
            Curve::EqualPower => {
                let a = x * std::f64::consts::FRAC_PI_2;
                (a.sin(), a.cos())
            }
            Curve::Linear => (x, 1.0 - x),
        }
    }
}

/// Where the transition sits on the cut.
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub enum Align {
    /// Half before the cut, half after (an odd frame after).
    #[default]
    Centre,
    /// Starting at the cut: the outgoing item plays on into its handle.
    Start,
    /// Ending at the cut: the incoming item starts early, from its handle.
    End,
}

impl Align {
    pub fn name(self) -> &'static str {
        match self {
            Align::Centre => "centre",
            Align::Start => "start",
            Align::End => "end",
        }
    }

    pub fn parse(s: &str) -> Option<Align> {
        [Align::Centre, Align::Start, Align::End].into_iter().find(|a| a.name() == s)
    }

    /// Frames before and after the cut of a transition `frames` long.
    pub fn split(self, frames: i64) -> (i64, i64) {
        let frames = frames.max(0);
        match self {
            Align::Centre => (frames / 2, frames - frames / 2),
            Align::Start => (0, frames),
            Align::End => (frames, 0),
        }
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Spec {
    pub kind: Kind,
    /// Length asked for, in the sequence's frames; what plays may be less (`fit`).
    pub frames: i64,
    pub align: Align,
    /// The outgoing item; 0 at an edge (from or to nothing).
    pub from: Id,
    /// A sound dissolve's curve (kept only when not the default).
    pub curve: Curve,
}

impl Spec {
    pub fn from_value(v: &Value) -> Option<Spec> {
        let Value::Map(m) = v else { return None };
        let kind = match m.get("kind")? {
            Value::Text(s) => Kind::parse(s)?,
            _ => return None,
        };
        let frames = match m.get("frames")? {
            Value::Int(n) if *n > 0 => *n,
            _ => return None,
        };
        let align = match m.get("align") {
            Some(Value::Text(s)) => Align::parse(s)?,
            None => Align::Centre,
            _ => return None,
        };
        let from = match m.get("from")? {
            Value::Int(n) if *n >= 0 => *n as Id,
            _ => return None,
        };
        let curve = match m.get("curve") {
            Some(Value::Text(s)) => Curve::parse(s)?,
            None => Curve::EqualPower,
            _ => return None,
        };
        Some(Spec { kind, frames, align, from, curve })
    }

    pub fn to_value(&self) -> Value {
        let mut m = BTreeMap::from([
            ("kind".to_string(), Value::from(self.kind.name())),
            ("frames".to_string(), Value::Int(self.frames)),
            ("align".to_string(), Value::from(self.align.name())),
            ("from".to_string(), Value::Int(self.from as i64)),
        ]);
        if self.curve != Curve::EqualPower {
            m.insert("curve".to_string(), Value::from(self.curve.name()));
        }
        Value::Map(m)
    }
}

/// The transition at the cut before `track.items[i]`, if it has one that applies.
pub fn at_cut(track: &Track, i: usize) -> Option<Spec> {
    let item = track.items.get(i)?;
    let before = track.items.get(i.checked_sub(1)?)?;
    let spec = Spec::from_value(item.props.get(TRANSITION)?)?;
    (spec.from != 0 && spec.from == before.id && before.end() == item.start).then_some(spec)
}

/// The transition from nothing at the start of `track.items[i]`, if it has one that
/// applies: nothing ends where it starts.
pub fn at_start(track: &Track, i: usize) -> Option<Spec> {
    let item = track.items.get(i)?;
    let spec = Spec::from_value(item.props.get(TRANSITION)?)?;
    let butted = i.checked_sub(1).and_then(|b| track.items.get(b)).is_some_and(|b| b.end() == item.start);
    (spec.from == 0 && !butted).then_some(spec)
}

/// The transition to nothing at the end of `track.items[i]`, if it has one that
/// applies: nothing starts where it ends.
pub fn at_end(track: &Track, i: usize) -> Option<Spec> {
    let item = track.items.get(i)?;
    let spec = Spec::from_value(item.props.get(TRANSITION_OUT)?)?;
    let butted = track.items.get(i + 1).is_some_and(|n| n.start == item.end());
    (!butted).then_some(Spec { from: 0, ..spec })
}

/// What a cut leaves room for, in frames: the outgoing item's media past its out point
/// and the incoming item's before its in point (its handles), and how much of each
/// item's own length is free (not taken by a transition at its other end).
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Room {
    pub out_handle: i64,
    pub in_handle: i64,
    pub out_free: i64,
    pub in_free: i64,
}

/// The frames before and after the cut that a transition asking for `frames` gets in
/// `room`: before the cut it plays over the outgoing item and needs the incoming one's
/// handle; after, over the incoming item and needs the outgoing one's. Shortened evenly
/// on its two sides as far as each allows.
pub fn fit(frames: i64, align: Align, room: Room) -> (i64, i64) {
    let (want_before, want_after) = align.split(frames);
    let max_before = room.in_handle.min(room.out_free).max(0);
    let max_after = room.out_handle.min(room.in_free).max(0);
    (want_before.min(max_before), want_after.min(max_after))
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::model::{Item, Source};
    use crate::value::Props;

    fn item(id: Id, start: i64, dur: i64, props: Props) -> Item {
        Item { id, start, dur, source: Source::Media { media: "m".into(), channel: 0 }, source_in: 0, slip: 0, props }
    }

    fn with(spec: Spec) -> Props {
        Props::from([(TRANSITION.to_string(), spec.to_value())])
    }

    #[test]
    fn a_spec_survives_its_value() {
        let s = Spec { kind: Kind::WipeUp, frames: 37, align: Align::End, from: 9, curve: Curve::EqualPower };
        assert_eq!(Spec::from_value(&s.to_value()), Some(s));
        for k in Kind::ALL {
            assert_eq!(Kind::parse(k.name()), Some(k));
        }
    }

    #[test]
    fn it_applies_only_after_its_own_item_with_no_gap() {
        let s = Spec { kind: Kind::Dissolve, frames: 24, align: Align::Centre, from: 1, curve: Curve::Linear };
        let mut t = Track::new(100, crate::model::TrackKind::Video, "V1");
        t.items = vec![item(1, 0, 10, Props::new()), item(2, 10, 10, with(s))];
        assert_eq!(at_cut(&t, 1), Some(s));
        assert_eq!(at_cut(&t, 0), None);
        t.items[1].start = 11;
        assert_eq!(at_cut(&t, 1), None, "a gap: no cut");
        t.items[1].start = 10;
        t.items[0].id = 3;
        assert_eq!(at_cut(&t, 1), None, "another item before it");
    }

    #[test]
    fn an_edge_transition_applies_only_with_nothing_against_it() {
        let s = Spec { kind: Kind::Dissolve, frames: 24, align: Align::Start, from: 0, curve: Curve::EqualPower };
        let out = Props::from([(TRANSITION_OUT.to_string(), s.to_value())]);
        let mut t = Track::new(100, crate::model::TrackKind::Video, "V1");
        t.items = vec![item(1, 0, 10, out), item(2, 12, 10, with(s))];
        assert_eq!(at_end(&t, 0), Some(s), "a gap after it");
        assert_eq!(at_start(&t, 1), Some(s), "a gap before it");
        assert_eq!(at_cut(&t, 1), None, "from nothing is not a cut");
        assert_eq!(at_start(&t, 0), None);
        t.items[1].start = 10;
        assert_eq!(at_end(&t, 0), None, "butted: a cut now");
        assert_eq!(at_start(&t, 1), None, "butted: a cut now");
        t.items.remove(0);
        assert_eq!(at_start(&t, 0), Some(s), "first on the track");
    }

    #[test]
    fn it_fits_its_handles_and_its_items() {
        let room = Room { out_handle: 100, in_handle: 100, out_free: 100, in_free: 100 };
        assert_eq!(fit(24, Align::Centre, room), (12, 12));
        assert_eq!(fit(25, Align::Centre, room), (12, 13));
        assert_eq!(fit(24, Align::Start, room), (0, 24));
        assert_eq!(fit(24, Align::End, room), (24, 0));
        assert_eq!(fit(24, Align::Centre, Room { in_handle: 5, ..room }), (5, 12), "the incoming item has 5 frames before its in");
        assert_eq!(fit(24, Align::Start, Room { out_handle: 0, ..room }), (0, 0), "no media past the out point");
        assert_eq!(fit(24, Align::Centre, Room { in_free: 3, ..room }), (12, 3), "a short incoming item");
    }
}
