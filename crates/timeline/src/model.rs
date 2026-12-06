//! The objects of the edit layer. Every object has a stable id, unique in its
//! project, and an open set of properties.

use std::collections::{BTreeMap, HashMap};

use serde::{Deserialize, Serialize};

use crate::time::{self, Flicks};
use crate::value::Props;
use crate::{Error, Result};

pub type Id = u64;
/// An id is a writer's tag over its counter: 20 bits of tag, 33 of counter, under 2^53.
pub const WRITER_SHIFT: u32 = 33;
pub const WRITERS: Id = 1 << 20;

#[derive(Clone, Copy, Debug, PartialEq, Eq, PartialOrd, Ord, Hash, Serialize, Deserialize)]
pub enum TrackKind {
    Video,
    Audio,
    /// Captions and subtitles (docs/compositing-audio-spec.md): cued text, timed on the
    /// timeline, no source time.
    Caption,
}

impl TrackKind {
    /// "V", "A" or "C", as track labels start.
    pub fn letter(self) -> &'static str {
        match self {
            TrackKind::Video => "V",
            TrackKind::Audio => "A",
            TrackKind::Caption => "C",
        }
    }
}

/// The number in a track label ("V3" is video 3), if `name` is one.
pub fn label_number(name: &str) -> Option<(TrackKind, u32)> {
    let (kind, d) = match name.split_at_checked(1)? {
        ("V", d) => (TrackKind::Video, d),
        ("A", d) => (TrackKind::Audio, d),
        ("C", d) => (TrackKind::Caption, d),
        _ => return None,
    };
    if d.is_empty() || !d.chars().all(|c| c.is_ascii_digit()) {
        return None;
    }
    d.parse().ok().filter(|n| *n >= 1).map(|n| (kind, n))
}

/// What an item plays.
#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub enum Source {
    /// A media file, by the key the engine resolves it with, and which of its video
    /// streams or audio channels.
    Media { media: String, channel: u32 },
    /// Another sequence, placed as one item that updates with its inside (a live nest).
    Sequence { sequence: Id },
    /// One of a clip's tracks ("V1", "A2"), by the clip's id: the clip says which file
    /// and channel that is, so relinking the clip moves every item that uses it.
    Clip { clip: Id, track: String },
    /// A caption cue (on a caption track): its text (lines split by "\n"), who speaks it,
    /// its style (the project's caption styles, by id; none: the track's), and whether it
    /// describes a sound ("[door slams]"). Where it sits on the picture, when moved from
    /// its style's place, is its item's "editbrain.position".
    Caption {
        text: String,
        #[serde(default, skip_serializing_if = "Option::is_none")]
        speaker: Option<String>,
        #[serde(default, skip_serializing_if = "Option::is_none")]
        style: Option<String>,
        #[serde(default, skip_serializing_if = "std::ops::Not::not")]
        sound: bool,
    },
}

/// A range of a source placed on a track.
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct Item {
    pub id: Id,
    pub start: Flicks,
    pub dur: Flicks,
    pub source: Source,
    /// Source time at the item's start.
    pub source_in: Flicks,
    /// Samples the sound sits off its linked picture after a fine audio edit. Stored
    /// on this timeline item only, never on the source.
    pub slip: i64,
    pub props: Props,
}

impl Item {
    pub fn end(&self) -> Flicks {
        self.start + self.dur
    }

    /// Source time playing at timeline time `t`, on the picture's grid: `source_in` at
    /// the item's start, then as its speed change says (one to one without one). A
    /// caption has no source time: always 0, so a trim or a cut of one keeps it so.
    pub fn source_at(&self, t: Flicks) -> Flicks {
        if matches!(self.source, Source::Caption { .. }) {
            return 0;
        }
        self.source_in + crate::speed::offset(&self.props, self.source_in, t - self.start)
    }

    /// The timeline time source time `s` plays at (the inverse of `source_at`; a freeze
    /// shows it from the item's start). Outside the item's source it is where it would
    /// be, before its start or past its end.
    pub fn time_of(&self, s: Flicks) -> Flicks {
        match self.speed() {
            None => self.start + (s - self.source_in),
            Some(sp) => self.start + sp.duration_for(self.source_in, s - self.source_in).unwrap_or(0),
        }
    }

    /// Whether source time `s` plays somewhere in the item (`frame` the sequence's).
    pub fn shows_source(&self, s: Flicks, frame: Flicks) -> bool {
        let (lo, hi) = self.source_span(frame);
        s >= lo && s < hi
    }

    /// The item's speed change, if it has one (crate::speed).
    pub fn speed(&self) -> Option<crate::speed::Speed> {
        crate::speed::Speed::of(&self.props)
    }

    /// The source the item uses, [low, high), `frame` the sequence's frame
    /// (crate::speed::span).
    pub fn source_span(&self, frame: Flicks) -> (Flicks, Flicks) {
        crate::speed::span(&self.props, self.source_in, self.dur, frame)
    }

    /// Source time of the sound heard at timeline time `t`: `source_at` moved by the slip.
    pub fn sound_at(&self, t: Flicks) -> Flicks {
        self.source_at(t) + self.slip * time::FLICKS_PER_SAMPLE
    }
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct Track {
    pub id: Id,
    pub kind: TrackKind,
    pub name: String,
    /// Its number among the tracks of its kind (the 3 of V3), kept apart from its name
    /// as Avid does: patching and track selections go by it, and a renamed track keeps
    /// it. 0 in a project saved before numbers were kept: given one as it is added.
    #[serde(default)]
    pub number: u32,
    /// Items in start order; they never overlap. Gaps are simply where there are none.
    /// A plain list, so a ripple is one pass adding to the starts after the edit.
    pub items: Vec<Item>,
    pub props: Props,
}

impl Track {
    pub fn new(id: Id, kind: TrackKind, name: &str) -> Track {
        Track { id, kind, name: name.into(), number: 0, items: Vec::new(), props: Props::new() }
    }

    /// Its kind's letter and its number: "V3".
    pub fn label(&self) -> String {
        format!("{}{}", self.kind.letter(), self.number)
    }

    /// Index of the first item starting at or after `t`.
    pub fn first_from(&self, t: Flicks) -> usize {
        self.items.partition_point(|i| i.start < t)
    }

    /// The last item starting before `t`.
    pub fn last_before(&self, t: Flicks) -> Option<&Item> {
        self.first_from(t).checked_sub(1).map(|n| &self.items[n])
    }

    /// The item playing at `t`, if any.
    pub fn item_at(&self, t: Flicks) -> Option<&Item> {
        let n = self.items.partition_point(|i| i.start <= t);
        n.checked_sub(1).map(|n| &self.items[n]).filter(|i| t < i.end())
    }

    /// Items overlapping `[a, b)`, in order.
    pub fn items_in(&self, a: Flicks, b: Flicks) -> &[Item] {
        let first = self.first_from(a) - usize::from(self.item_at(a).is_some_and(|i| i.start < a));
        &self.items[first..self.first_from(b)]
    }

    /// Where item `id` is in the list.
    pub fn position(&self, id: Id) -> Option<usize> {
        self.items.iter().position(|i| i.id == id)
    }

    pub fn end(&self) -> Flicks {
        self.items.last().map(|i| i.end()).unwrap_or(0)
    }
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct Sequence {
    pub id: Id,
    pub name: String,
    /// Frame rate, frames a second as num/den.
    pub rate: (i64, i64),
    pub tracks: Vec<Track>,
    pub props: Props,
}

impl Sequence {
    pub fn frame(&self) -> Flicks {
        time::frame_flicks(self.rate.0, self.rate.1).expect("sequence rate checked when added")
    }
}

/// A typed relationship between objects (a link, a sync lock, a group, a relative
/// track offset, or a kind not thought of yet). Stored, undone and streamed; never
/// acted on by the timeline itself.
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct Relationship {
    pub id: Id,
    pub kind: String,
    pub members: Vec<Id>,
    pub props: Props,
}

/// A point (dur 0) or range attached to an object, with a type and its own data:
/// markers, comments, AI findings, transcript words. On a track its times are track
/// times; on an item they are relative to the item's start, so it moves with it.
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct Annotation {
    pub id: Id,
    pub kind: String,
    pub target: Id,
    pub start: Flicks,
    pub dur: Flicks,
    pub props: Props,
}

/// A project object of any kind, with its own data in its properties: a clip, a bin,
/// a folder, or a kind not thought of yet. The timeline stores, undoes and streams
/// objects without interpreting them, so a new kind needs no change to the format, and
/// an engine or plugin that does not know a kind keeps it as it is.
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct Object {
    pub id: Id,
    pub kind: String,
    pub props: Props,
}

/// Where an object lives.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(crate) enum Loc {
    Project,
    Sequence,
    /// Sequence id.
    Track(Id),
    /// Track id.
    Item(Id),
    Relationship,
    Annotation,
    Object,
}

#[derive(Clone, Debug, Default)]
pub struct Project {
    pub id: Id,
    pub props: Props,
    pub sequences: BTreeMap<Id, Sequence>,
    pub relationships: BTreeMap<Id, Relationship>,
    pub annotations: BTreeMap<Id, Annotation>,
    pub objects: BTreeMap<Id, Object>,
    pub(crate) next_id: Id,
    /// Whose ids alloc makes: a tag drawn at random each time the project is opened, so
    /// copies of one project edited apart (on two machines, or two people's) make ids
    /// that never meet when their work is merged. 0 (a project not opened through a
    /// file, and every id made before tags) makes plain counter ids.
    pub(crate) writer: Id,
    pub(crate) index: HashMap<Id, Loc>,
    /// A track was added with no number (saved before numbers were kept): see
    /// settle_numbers.
    pub(crate) unnumbered: bool,
    /// Each device's clips, worked out when first asked for and forgotten at any change
    /// (`Project::device_clips`): not content.
    pub(crate) by_device: DeviceIndex,
}

/// Each device's clips that have a place on the event clock, earliest first, kept between
/// changes. Looking through every object for each asking, a show with a group for every
/// multicamera take (905 of them) took seconds to say what its media is: at the first
/// edit, at closing, at every pass of bins leaving memory.
#[derive(Debug, Default)]
pub(crate) struct DeviceIndex(pub(crate) std::sync::Mutex<Option<std::sync::Arc<DeviceClips>>>);
pub(crate) type DeviceClips = HashMap<Id, Vec<(Id, crate::syncmap::SyncEntry)>>;

impl Clone for DeviceIndex {
    fn clone(&self) -> DeviceIndex {
        DeviceIndex(std::sync::Mutex::new(self.0.lock().unwrap().clone()))
    }
}

impl PartialEq for Project {
    /// Equal content; the id counter is not content.
    fn eq(&self, o: &Project) -> bool {
        self.id == o.id
            && self.props == o.props
            && self.sequences == o.sequences
            && self.relationships == o.relationships
            && self.annotations == o.annotations
            && self.objects == o.objects
    }
}

impl Project {
    pub fn new() -> Project {
        let mut p = Project {
            id: 1,
            next_id: 2,
            ..Default::default()
        };
        p.index.insert(1, Loc::Project);
        p
    }

    /// A fresh id, never used before in this project: the writer's tag over its own
    /// counter (under 2^53, so a JSON number holds it exactly).
    pub fn alloc(&mut self) -> Id {
        loop {
            let id = (self.writer << WRITER_SHIFT) | self.next_id;
            self.next_id += 1;
            if !self.index.contains_key(&id) {
                return id;
            }
        }
    }

    /// Make ids as `writer` from now on (1 to WRITERS - 1; 0: plain counter ids), its
    /// counter carrying on past any id it made before, from 2 (so no id is a bare tag:
    /// the shell keeps project-wide values under 2^48).
    pub fn set_writer(&mut self, writer: Id) {
        self.writer = writer % WRITERS;
        let mask = (1 << WRITER_SHIFT) - 1;
        self.next_id = 1 + self.index.keys().filter(|&&id| id >> WRITER_SHIFT == self.writer).map(|&id| id & mask).max().unwrap_or(1);
    }

    /// Ids made elsewhere that the project doesn't hold now (in a bin or sequence not
    /// read): this writer's counter carries on past any of them it made.
    pub fn note_ids(&mut self, ids: impl IntoIterator<Item = Id>) {
        let mask = (1 << WRITER_SHIFT) - 1;
        if let Some(top) = ids.into_iter().filter(|&id| id >> WRITER_SHIFT == self.writer).map(|id| id & mask).max() {
            self.next_id = self.next_id.max(top + 1);
        }
    }

    /// A writer tag at random, for a project just opened (never 0).
    pub fn random_writer() -> Id {
        let mut b = [0u8; 8];
        let got = platform::random::fill(&mut b);
        let r = if got.is_ok() {
            u64::from_le_bytes(b)
        } else {
            std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).map(|d| d.as_nanos() as u64).unwrap_or(1)
        };
        1 + r % (WRITERS - 1)
    }

    pub(crate) fn claim(&mut self, id: Id, loc: Loc) -> Result<()> {
        if self.index.contains_key(&id) {
            return Err(Error::IdInUse(id));
        }
        self.index.insert(id, loc);
        if id >> WRITER_SHIFT == self.writer {
            self.next_id = self.next_id.max((id & ((1 << WRITER_SHIFT) - 1)) + 1);
        }
        Ok(())
    }

    pub fn sequence(&self, id: Id) -> Result<&Sequence> {
        self.sequences.get(&id).ok_or(Error::NotFound(id))
    }

    /// The sequence a track is in.
    pub fn track_sequence(&self, track: Id) -> Result<Id> {
        match self.index.get(&track) {
            Some(Loc::Track(s)) => Ok(*s),
            Some(_) => Err(Error::WrongKind(track, "track")),
            None => Err(Error::NotFound(track)),
        }
    }

    pub fn track(&self, id: Id) -> Result<&Track> {
        let s = self.track_sequence(id)?;
        Ok(self.sequences[&s]
            .tracks
            .iter()
            .find(|t| t.id == id)
            .expect("index matches tracks"))
    }

    pub(crate) fn track_mut(&mut self, id: Id) -> Result<&mut Track> {
        let s = self.track_sequence(id)?;
        Ok(self
            .sequences
            .get_mut(&s)
            .unwrap()
            .tracks
            .iter_mut()
            .find(|t| t.id == id)
            .expect("index matches tracks"))
    }

    /// An item, and the track it is on.
    pub fn item(&self, id: Id) -> Result<(&Track, &Item)> {
        match self.index.get(&id) {
            Some(Loc::Item(t)) => {
                let track = self.track(*t)?;
                Ok((track, &track.items[track.position(id).expect("index matches items")]))
            }
            Some(_) => Err(Error::WrongKind(id, "item")),
            None => Err(Error::NotFound(id)),
        }
    }

    /// The sequence a sequence, track or item belongs to; None for anything else, or an
    /// id not in the project.
    pub fn sequence_of(&self, id: Id) -> Option<Id> {
        match *self.index.get(&id)? {
            Loc::Sequence => Some(id),
            Loc::Track(s) => Some(s),
            Loc::Item(t) => match self.index.get(&t)? {
                Loc::Track(s) => Some(*s),
                _ => None,
            },
            _ => None,
        }
    }

    pub fn object(&self, id: Id) -> Result<&Object> {
        self.objects.get(&id).ok_or(Error::NotFound(id))
    }

    pub fn contains(&self, id: Id) -> bool {
        self.index.contains_key(&id)
    }

    /// Every item whose sound sits off its picture after a fine audio edit.
    pub fn slipped(&self, sequence: Id) -> Result<Vec<&Item>> {
        Ok(self
            .sequence(sequence)?
            .tracks
            .iter()
            .flat_map(|t| t.items.iter())
            .filter(|i| i.slip != 0)
            .collect())
    }

    pub fn props(&self, id: Id) -> Result<&Props> {
        Ok(match self.index.get(&id).ok_or(Error::NotFound(id))? {
            Loc::Project => &self.props,
            Loc::Sequence => &self.sequences[&id].props,
            Loc::Track(_) => &self.track(id)?.props,
            Loc::Item(..) => &self.item(id)?.1.props,
            Loc::Relationship => &self.relationships[&id].props,
            Loc::Annotation => &self.annotations[&id].props,
            Loc::Object => &self.objects[&id].props,
        })
    }

    pub(crate) fn props_mut(&mut self, id: Id) -> Result<&mut Props> {
        Ok(match *self.index.get(&id).ok_or(Error::NotFound(id))? {
            Loc::Project => &mut self.props,
            Loc::Sequence => &mut self.sequences.get_mut(&id).unwrap().props,
            Loc::Track(_) => &mut self.track_mut(id)?.props,
            Loc::Item(t) => {
                let track = self.track_mut(t)?;
                let n = track.position(id).expect("index matches items");
                &mut track.items[n].props
            }
            Loc::Relationship => &mut self.relationships.get_mut(&id).unwrap().props,
            Loc::Annotation => &mut self.annotations.get_mut(&id).unwrap().props,
            Loc::Object => &mut self.objects.get_mut(&id).unwrap().props,
        })
    }
}

/// A whole project as the changes that build it from empty, plus the id counter: what
/// the project file keeps as a snapshot.
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct Snapshot {
    pub next_id: Id,
    pub changes: Vec<crate::Change>,
}

impl Project {
    pub fn snapshot(&self) -> Snapshot {
        use crate::Change as C;
        let mut changes: Vec<C> = self.props.iter().map(|(k, v)| C::SetProp { target: self.id, key: k.clone(), value: Some(v.clone()) }).collect();
        for s in self.sequences.values() {
            changes.push(C::AddSequence(Sequence { tracks: Vec::new(), ..s.clone() }));
            for (index, t) in s.tracks.iter().enumerate() {
                changes.push(C::AddTrack { sequence: s.id, index, track: Track { items: Vec::new(), ..t.clone() } });
                changes.extend(t.items.iter().map(|i| C::AddItem { track: t.id, item: i.clone() }));
            }
        }
        // Objects first: items and annotations may refer to them.
        let mut objects: Vec<C> = self.objects.values().map(|o| C::AddObject(o.clone())).collect();
        objects.extend(changes);
        let mut changes = objects;
        changes.extend(self.relationships.values().map(|r| C::AddRelationship(r.clone())));
        changes.extend(self.annotations.values().map(|a| C::AddAnnotation(a.clone())));
        Snapshot { next_id: self.next_id, changes }
    }

    pub fn restore(s: &Snapshot) -> Result<Project> {
        let mut p = Project::new();
        for c in &s.changes {
            p.apply(c.clone())?;
        }
        p.next_id = p.next_id.max(s.next_id);
        Ok(p)
    }

    /// After a project saved before numbers were kept is read back: a track whose name
    /// is a label it was renamed to when one below it was removed (V3 renamed V2) takes
    /// that label's number, when no other track of its kind has it.
    pub fn settle_numbers(&mut self) {
        if !std::mem::take(&mut self.unnumbered) {
            return;
        }
        for s in self.sequences.values_mut() {
            for i in 0..s.tracks.len() {
                let t = &s.tracks[i];
                let Some((kind, n)) = label_number(&t.name) else { continue };
                if kind != t.kind || n == t.number || s.tracks.iter().any(|o| o.kind == kind && o.number == n) {
                    continue;
                }
                s.tracks[i].number = n;
            }
        }
    }
}
