//! Which media a project uses, and how: cut into a sequence, or only held in a bin. A
//! file is used by every clip that names it, through subclips (their clip's files) and
//! multicams (every angle's: an item can be switched to any of them).

use std::collections::{BTreeMap, BTreeSet};

use crate::clip::CLIP;
use crate::model::{Id, Project, Source};
use crate::multicam::MULTICAM;
use crate::value::Value;

pub const BIN: &str = "editbrain.bin";
pub const CONTENTS: &str = "editbrain.contents";
pub const NAME: &str = "editbrain.name";

/// How one file is used in a project: the sequences it is cut into, the bins holding a
/// clip of it, and those clips (subclips and multicams too).
#[derive(Clone, Debug, Default, PartialEq, Eq, serde::Serialize)]
pub struct Use {
    pub sequences: BTreeSet<Id>,
    pub bins: BTreeSet<Id>,
    pub clips: BTreeSet<Id>,
}

impl Project {
    /// The media keys a clip, subclip or multicam plays from; none for anything else, a
    /// title, or a clip whose tracks cannot be read.
    pub fn media_of(&self, id: Id) -> BTreeSet<String> {
        match self.objects.get(&id).map(|o| o.kind.as_str()) {
            Some(CLIP) => self.clip_tracks(id).map(|ts| ts.into_iter().map(|t| t.media).filter(|m| !crate::clip::is_generated_media(m)).collect()).unwrap_or_default(),
            Some(MULTICAM) => self.angles(id).map(|a| a.iter().flat_map(|a| self.angle_clips(a)).flat_map(|c| self.media_of(c)).collect()).unwrap_or_default(),
            _ => BTreeSet::new(),
        }
    }

    /// Every media key the project uses, and how.
    pub fn media_use(&self) -> BTreeMap<String, Use> {
        let mut out: BTreeMap<String, Use> = BTreeMap::new();
        let mut of: BTreeMap<Id, BTreeSet<String>> = BTreeMap::new();
        let mut media = |p: &Project, id: Id| of.entry(id).or_insert_with(|| p.media_of(id)).clone();
        for o in self.objects.values() {
            if o.kind == CLIP || o.kind == MULTICAM {
                for k in media(self, o.id) {
                    out.entry(k).or_default().clips.insert(o.id);
                }
            }
        }
        for b in self.objects.values().filter(|o| o.kind == BIN) {
            let Some(Value::List(ids)) = b.props.get(CONTENTS) else { continue };
            for id in ids.iter().filter_map(|v| if let Value::Int(i) = v { u64::try_from(*i).ok() } else { None }) {
                for k in media(self, id) {
                    out.entry(k).or_default().bins.insert(b.id);
                }
            }
        }
        for s in self.sequences.values() {
            for item in s.tracks.iter().flat_map(|t| &t.items) {
                let keys = match &item.source {
                    Source::Media { media: m, .. } => BTreeSet::from([m.clone()]),
                    Source::Clip { clip, .. } => media(self, *clip),
                    Source::Sequence { .. } => BTreeSet::new(), // its own items count for it
                    Source::Caption { .. } => BTreeSet::new(),
                };
                for k in keys {
                    out.entry(k).or_default().sequences.insert(s.id);
                }
            }
        }
        out
    }

    /// An object's or sequence's name, for showing.
    pub fn name_of(&self, id: Id) -> String {
        if let Some(s) = self.sequences.get(&id) {
            return s.name.clone();
        }
        match self.objects.get(&id).and_then(|o| o.props.get(NAME)) {
            Some(Value::Text(n)) => n.clone(),
            _ => format!("#{id}"),
        }
    }
}
