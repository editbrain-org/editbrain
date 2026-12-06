//! How far each piece of a sequence sits out of sync with its picture or sound, in flicks
//! (positive: later in the sequence than its partner). Linked pieces (cut in together,
//! sharing `editbrain.link`) are measured against each other: a partner on another track
//! holding the same stretch of the source. Pieces with no link are measured as Avid does:
//! picture against sound of the same source (file or clip, whatever the channel)
//! overlapping it in the sequence, the one overlapping most (a converted Avid reel has no
//! links). The sync crate flags edits by it; a comparison says where a
//! version's sync differs from the other's.

use std::collections::BTreeMap;

use crate::model::{Id, Item, Sequence, Source, TrackKind};
use crate::time::Flicks;

const LINK: &str = "editbrain.link";

/// What a piece plays, as one file or clip whatever its channel: picture and sound of one
/// shot share it. None for what has no picture and sound to line up.
fn source_key(s: &Source) -> Option<String> {
    match s {
        Source::Media { media, .. } => Some(format!("m:{media}")),
        Source::Clip { clip, .. } => Some(format!("c:{clip}")),
        _ => None,
    }
}

/// Each piece out of sync in [a, b) of `seq` (b: Flicks::MAX for all of it), by id: how
/// far, and whether it is measured against its sound (a picture) or its picture.
pub fn offsets_in(seq: &Sequence, a: Flicks, b: Flicks) -> BTreeMap<Id, (Flicks, bool)> {
    let mut links: BTreeMap<String, Vec<(Id, &Item)>> = BTreeMap::new();
    let mut sources: BTreeMap<String, Vec<(Id, bool, &Item)>> = BTreeMap::new();
    for t in &seq.tracks {
        for i in t.items_in(a.max(0), b) {
            if let Some(v) = i.props.get(LINK) {
                links.entry(serde_json::to_string(v).unwrap_or_default()).or_default().push((t.id, i));
            } else if let Some(key) = source_key(&i.source) {
                sources.entry(key).or_default().push((t.id, t.kind == TrackKind::Video, i));
            }
        }
    }
    let mut out = BTreeMap::new();
    for members in links.values() {
        for &(tid, i) in members {
            let off = members
                .iter()
                .find(|(u, j)| *u != tid && j.source_in < i.source_in + i.dur && i.source_in < j.source_in + j.dur)
                .map_or(0, |(_, j)| (i.start - i.source_in) - (j.start - j.source_in));
            if off != 0 {
                out.insert(i.id, (off, true));
            }
        }
    }
    for members in sources.values() {
        for &(tid, picture, i) in members {
            let off = members
                .iter()
                .filter(|(u, pic, j)| *u != tid && *pic != picture && j.start < i.end() && i.start < j.end())
                .max_by_key(|(_, _, j)| i.end().min(j.end()) - i.start.max(j.start))
                .map_or(0, |(_, _, j)| (i.start - i.source_in) - (j.start - j.source_in));
            if off != 0 {
                out.insert(i.id, (off, picture));
            }
        }
    }
    out
}

/// The same for all of `seq`.
pub fn offsets(seq: &Sequence) -> BTreeMap<Id, (Flicks, bool)> {
    offsets_in(seq, 0, Flicks::MAX)
}
