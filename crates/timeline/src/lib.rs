//! The timeline: what is in a sequence, and the edits that change it.
//!
//! This crate holds the edit layer only (tracks, items, sources, time): the one thing
//! that plays or exports. It chooses no editing paradigm. Its edits are literal and
//! touch only the tracks they name; keeping other tracks in sync is the job of sync
//! models outside it, which turn an intended edit into these literal ones. Links, sync
//! locks, groups and kinds not thought of yet are stored as typed relationships the
//! crate never acts on, and every object carries an open set of named properties. The
//! one property it looks at is a transition (`transition`), which a split keeps with
//! its cut.
//!
//! Every edit is made of small reversible [`Change`]s. Applying a change returns its
//! inverse, so undo is applying the inverses in reverse order, and the same lists are
//! what the project file records.

pub mod change;
pub mod clip;
pub mod compare;
pub mod edit;
pub mod format;
pub mod keys;
pub mod marker;
pub mod media_use;
pub mod model;
pub mod multicam;
pub mod source;
pub mod speed;
pub mod insync;
pub mod syncmap;
pub mod time;
pub mod transition;
pub mod trim;
pub mod tracks;
pub mod units;
pub mod value;
pub mod version;

pub use change::Change;
pub use edit::{Applied, Place};
pub use source::{Kind as EditKind, LeftOut, PatchPlan, Placed, Precision, SourceEdit, SourceResult, Unpatched};
pub use clip::ClipTrack;
pub use multicam::Angle;
pub use syncmap::SyncEntry;
pub use model::{Annotation, Id, Item, Object, Project, Relationship, Sequence, Snapshot, Source, Track, TrackKind};
pub use time::Flicks;
pub use speed::Speed;
pub use trim::Side;
pub use value::{Props, Value};

#[derive(Debug, thiserror::Error, PartialEq, Eq)]
pub enum Error {
    #[error("no object {0}")]
    NotFound(Id),
    #[error("object {0} is not a {1}")]
    WrongKind(Id, &'static str),
    #[error("id {0} is already in use")]
    IdInUse(Id),
    #[error("{0}")]
    Invalid(String),
    /// A rule (a sync lock, a sync point) would not make the edit; nothing changed.
    #[error("{0}")]
    Refused(String),
}

pub type Result<T> = std::result::Result<T, Error>;

/// A track locked against edits (Lock Track): true, or absent.
/// Nothing on it changes while it is: no item added, removed, moved, trimmed or changed
/// (its level, keyframes, Transform, turned off), nothing shifted on it by an edit
/// elsewhere, the track not deleted. Its own settings (its lock, name, level and pan,
/// color) can still be changed.
pub const TRACK_LOCKED: &str = "editbrain.locked";

/// What `changes`, just made to `p`, would do to a locked track: "V1 is locked..." for the
/// first they touch, else None.
pub fn locked_by(p: &Project, changes: &[Change]) -> Option<String> {
    let is_locked = |t: &Track| t.props.get(TRACK_LOCKED) == Some(&Value::Bool(true));
    let said = |t: &Track| format!("{} is locked: unlock it to change it", t.name);
    let check = |track: Id| p.track(track).ok().filter(|t| is_locked(t)).map(said);
    for c in changes {
        let hit = match c {
            Change::AddItem { track, .. } | Change::RemoveItem { track, .. } | Change::Shift { track, .. } => check(*track),
            Change::RemoveTrack { track, .. } => is_locked(track).then(|| said(track)),
            Change::SetProp { target, key, .. } if key != TRACK_LOCKED => match p.item(*target) {
                Ok((t, _)) => is_locked(t).then(|| said(t)),
                Err(_) => None,
            },
            _ => None,
        };
        if hit.is_some() {
            return hit;
        }
    }
    None
}
