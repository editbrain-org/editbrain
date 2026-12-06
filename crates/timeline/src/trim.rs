//! Trimming: moving an edit point, slipping what an item shows, and sliding an item
//! between its neighbors. Literal like the other edits: each touches only its own
//! track. Filler (a gap) on either side of an edit point trims like an item, giving up
//! or taking space.

use serde::{Deserialize, Serialize};

use crate::change::Change;
use crate::edit::{self, Applied, Edit};
use crate::model::{Id, Item, Project};
use crate::time::Flicks;
use crate::{Error, Result};

/// Which side of an edit point a trim moves.
#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum Side {
    /// The outgoing side (Avid's A side): the end of what plays before the point, and
    /// everything after moves with it.
    Out,
    /// The incoming side (B side): the start of what plays after the point, and
    /// everything after moves with it.
    In,
    /// Both (a roll): the point moves, and nothing else does.
    Both,
}

impl Side {
    /// How much a trim of `by` on this side lengthens the track.
    pub fn length_change(self, by: Flicks) -> Flicks {
        match self {
            Side::Out => by,
            Side::In => -by,
            Side::Both => 0,
        }
    }
}

fn invalid<T>(msg: String) -> Result<T> {
    Err(Error::Invalid(msg))
}

impl Edit<'_> {
    fn replace(&mut self, track: Id, old: &Item, new: Item) -> Result<()> {
        self.apply(Change::RemoveItem { track, item: old.clone() })?;
        self.apply(Change::AddItem { track, item: new })
    }

    /// Take `n` off the end of `a` (an item ending at `at`), or check the filler before
    /// `at` is at least `n` long.
    fn give_tail(&mut self, track: Id, at: Flicks, a: Option<&Item>, n: Flicks) -> Result<()> {
        match a {
            Some(a) if a.dur <= n => invalid(format!("trimming item {} by {n} would leave nothing of it", a.id)),
            Some(a) => self.replace(track, a, Item { dur: a.dur - n, ..a.clone() }),
            None => {
                let before = self.p.track(track)?.last_before(at).map_or(0, |i| i.end());
                if at - before < n || at - n < 0 { invalid(format!("the filler before {at} on track {track} is shorter than {n}")) } else { Ok(()) }
            }
        }
    }

    /// Take `n` off the start of `b` (an item starting at `at`), leaving it at `at + n`;
    /// or check the filler after `at` is at least `n` long.
    fn give_head(&mut self, track: Id, at: Flicks, b: Option<&Item>, n: Flicks) -> Result<()> {
        match b {
            Some(b) if b.dur <= n => invalid(format!("trimming item {} by {n} would leave nothing of it", b.id)),
            Some(b) => self.replace(track, b, Item { start: b.start + n, source_in: b.source_at(b.start + n), dur: b.dur - n, ..b.clone() }),
            None => {
                let t = self.p.track(track)?;
                let next = t.items.get(t.first_from(at)).map_or(Flicks::MAX, |i| i.start);
                if next - at < n { invalid(format!("the filler after {at} on track {track} is shorter than {n}")) } else { Ok(()) }
            }
        }
    }
}

impl Project {
    /// The items either side of the edit point at `at` on `track`: the one ending there
    /// and the one starting there, None for filler. Refused where an item plays through
    /// `at` or there is filler on both sides.
    pub fn edit_point(&self, track: Id, at: Flicks) -> Result<(Option<Item>, Option<Item>)> {
        let t = self.track(track)?;
        if let Some(i) = t.item_at(at).filter(|i| i.start < at) {
            return invalid(format!("item {} plays through {at} on {}: there is no edit point there", i.id, t.name));
        }
        let a = t.last_before(at).filter(|i| i.end() == at).cloned();
        let b = t.items.get(t.first_from(at)).filter(|i| i.start == at).cloned();
        if a.is_none() && b.is_none() {
            return invalid(format!("there is only filler either side of {at} on {}: no edit point there", t.name));
        }
        Ok((a, b))
    }

    /// Move one side (or both) of the edit point at `at` on `track` by `by` (later if
    /// positive). The outgoing side lengthens what plays before the point by `by`, the
    /// incoming side shortens what plays after it by `by`, and in both cases everything
    /// after moves to suit; a roll moves the point alone. Refused if a side would be
    /// trimmed to nothing or into its neighbor.
    pub fn trim(&mut self, track: Id, at: Flicks, side: Side, by: Flicks) -> Result<Applied> {
        let (a, b) = self.edit_point(track, at)?;
        edit::run(self, |e| {
            let n = by.abs();
            match (side, by > 0) {
                _ if by == 0 => {}
                (Side::Out, true) => {
                    e.shift(track, at, n)?;
                    if let Some(a) = &a {
                        e.replace(track, a, Item { dur: a.dur + n, ..a.clone() })?;
                    }
                }
                (Side::Out, false) => {
                    e.give_tail(track, at, a.as_ref(), n)?;
                    e.shift(track, at, -n)?;
                }
                (Side::In, true) => match &b {
                    Some(b) => {
                        if b.dur <= n {
                            return invalid(format!("trimming item {} by {n} would leave nothing of it", b.id));
                        }
                        e.apply(Change::RemoveItem { track, item: b.clone() })?;
                        e.shift(track, b.end(), -n)?;
                        e.apply(Change::AddItem { track, item: Item { source_in: b.source_at(b.start + n), dur: b.dur - n, ..b.clone() } })?;
                    }
                    None => {
                        e.give_head(track, at, None, n)?;
                        let t = e.p.track(track)?;
                        if let Some(next) = t.items.get(t.first_from(at)).map(|i| i.start) {
                            e.shift(track, next, -n)?;
                        }
                    }
                },
                (Side::In, false) => {
                    e.shift(track, at, n)?;
                    if let Some(b) = &b {
                        let moved = Item { start: b.start + n, ..b.clone() };
                        e.replace(track, &moved, Item { source_in: b.source_at(b.start - n), dur: b.dur + n, ..b.clone() })?;
                    }
                }
                (Side::Both, true) => {
                    e.give_head(track, at, b.as_ref(), n)?;
                    if let Some(a) = &a {
                        e.replace(track, a, Item { dur: a.dur + n, ..a.clone() })?;
                    }
                }
                (Side::Both, false) => {
                    e.give_tail(track, at, a.as_ref(), n)?;
                    if let Some(b) = &b {
                        e.replace(track, b, Item { start: b.start - n, source_in: b.source_at(b.start - n), dur: b.dur + n, ..b.clone() })?;
                    }
                }
            }
            Ok(())
        })
    }

    /// An overwrite trim: move one side of the edit point at `at` on `track` by `by`,
    /// changing only the item on that side and nothing after it. Lengthened, it covers
    /// what is beside it; shortened, it leaves filler. A roll (`Both`) is a roll.
    /// Refused if there is no item on that side, or it would be trimmed to nothing or
    /// before the start.
    pub fn trim_over(&mut self, track: Id, at: Flicks, side: Side, by: Flicks) -> Result<Applied> {
        if side == Side::Both {
            return self.trim(track, at, side, by);
        }
        let (a, b) = self.edit_point(track, at)?;
        let name = self.track(track)?.name.clone();
        edit::run(self, |e| {
            let n = by.abs();
            match (side, by > 0) {
                _ if by == 0 => {}
                (Side::Out, lengthen) => {
                    let Some(a) = &a else { return invalid(format!("there is only filler before {at} on {name}: nothing to trim")) };
                    if lengthen {
                        // What it covers keeps its id where something of it is left.
                        match &b {
                            Some(b) if b.dur > n => e.give_head(track, at, Some(b), n)?,
                            _ => e.clear(track, at, at + n)?,
                        }
                        e.replace(track, a, Item { dur: a.dur + n, ..a.clone() })?;
                    } else {
                        e.give_tail(track, at, Some(a), n)?;
                    }
                }
                (Side::In, later) => {
                    let Some(b) = &b else { return invalid(format!("there is only filler after {at} on {name}: nothing to trim")) };
                    if later {
                        e.give_head(track, at, Some(b), n)?;
                    } else {
                        if at < n {
                            return invalid(format!("trimming item {} by {n} would put it before the start", b.id));
                        }
                        match &a {
                            Some(a) if a.dur > n => e.give_tail(track, at, Some(a), n)?,
                            _ => e.clear(track, at - n, at)?,
                        }
                        e.replace(track, b, Item { start: b.start - n, source_in: b.source_at(b.start - n), dur: b.dur + n, ..b.clone() })?;
                    }
                }
                (Side::Both, _) => unreachable!(),
            }
            Ok(())
        })
    }

    /// Show `by` later of the source in item `id` (earlier if negative), where it is:
    /// a slip of what it plays. Nothing moves.
    pub fn slip_content(&mut self, id: Id, by: Flicks) -> Result<Applied> {
        let (t, item) = self.item(id)?;
        let (track, old) = (t.id, item.clone());
        edit::run(self, |e| e.replace(track, &old, Item { source_in: old.source_in + by, ..old.clone() }))
    }

    /// Move item `id` by `by` between its neighbors, showing the same: the one before
    /// it (or filler) gets longer and the one after it shorter, or the other way. Nothing
    /// else moves.
    pub fn slide(&mut self, id: Id, by: Flicks) -> Result<Applied> {
        self.slide_run(&[id], by)
    }

    /// `slide` of items in a row on one track with nothing between them, as one: they
    /// move together showing the same, the one before the first (or filler) and the one
    /// after the last giving and taking. (Slid one at a time, each would give to and
    /// take from the next of them.)
    pub fn slide_run(&mut self, ids: &[Id], by: Flicks) -> Result<Applied> {
        let mut run = Vec::with_capacity(ids.len());
        let mut on = None;
        for &id in ids {
            let (t, item) = self.item(id)?;
            if on.is_some_and(|o| o != t.id) {
                return Err(Error::Invalid("items slid as one are on one track".into()));
            }
            on = Some(t.id);
            run.push(item.clone());
        }
        let Some(track) = on else { return Err(Error::Invalid("nothing to slide".into())) };
        run.sort_by_key(|i| i.start);
        if run.windows(2).any(|w| w[0].end() != w[1].start) {
            return Err(Error::Invalid("items slid as one are in a row with nothing between them".into()));
        }
        let (first, last) = (run[0].clone(), run[run.len() - 1].clone());
        let (prev, _) = self.edit_point(track, first.start)?;
        let (_, next) = self.edit_point(track, last.end())?;
        edit::run(self, |e| {
            let n = by.abs();
            if by > 0 {
                e.give_head(track, last.end(), next.as_ref(), n)?;
                for item in run.iter().rev() {
                    e.replace(track, item, Item { start: item.start + n, ..item.clone() })?;
                }
                if let Some(p) = &prev {
                    e.replace(track, p, Item { dur: p.dur + n, ..p.clone() })?;
                }
            } else if by < 0 {
                e.give_tail(track, first.start, prev.as_ref(), n)?;
                for item in &run {
                    e.replace(track, item, Item { start: item.start - n, ..item.clone() })?;
                }
                if let Some(x) = &next {
                    e.replace(track, x, Item { start: x.start - n, source_in: x.source_at(x.start - n), dur: x.dur + n, ..x.clone() })?;
                }
            }
            Ok(())
        })
    }
}
