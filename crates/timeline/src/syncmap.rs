//! Sync as data (docs/sync-multicam-spec.md): devices, each clip's place on the event
//! clock, and the roles that say which clips need syncing at all.
//!
//! - A **device** (`editbrain.device`) is one clock: a camera or a recorder, known by its
//!   name, serial, reel or ingest folder. A clip's device is its `editbrain.device` (the
//!   device's id).
//! - The **sync map** is every clip's `editbrain.sync`: `{"offset", "rate", "confidence",
//!   "method", "locked"}`. `offset` is the event-clock time (flicks) at which the clip's
//!   time 0 falls; `rate` how many event seconds pass in one of the clip's (1 for a clock
//!   that keeps perfect time; 1.00002 for one 20 ppm slow); `confidence` 0 to 1; `method`
//!   how it was found ("timecode", "marks", "audio", "manual"); `locked` kept as it is by
//!   a solve. Kept on each clip, so every change is an ordinary undo step and every use of
//!   the clip reads the same entry. Nothing is written to any media file.
//! - A clip's **sync role** (`editbrain.sync_role`, else its device's): "self" (its sound
//!   is production sound: nothing to sync), "scratch" (reference sound, matched to a
//!   recorder), "picture" (no sound: timecode or a mark), "sound" (a recorder's file).
//!
//! The event clock is the master recorder's (or the earliest timecode's): one clock for a
//! whole shoot. Groups (multicam.rs) keep a fixed origin on it, so changing what is synced
//! or which angles a group has never moves a cut.

use serde::{Deserialize, Serialize};

use crate::change::Change;
use crate::clip::ClipTrack;
use crate::edit::Applied;
use crate::model::{Id, Project};
use crate::time::Flicks;
use crate::value::{Props, Value};
use crate::{Error, Result};

pub const DEVICE: &str = "editbrain.device";
pub const SYNC: &str = "editbrain.sync";
pub const ROLE: &str = "editbrain.sync_role";
pub const ROLES: [&str; 4] = ["self", "scratch", "picture", "sound"];

/// One clip's place on the event clock.
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct SyncEntry {
    pub offset: Flicks,
    #[serde(default = "one")]
    pub rate: f64,
    #[serde(default)]
    pub confidence: f64,
    #[serde(default)]
    pub method: String,
    #[serde(default)]
    pub locked: bool,
}

fn one() -> f64 {
    1.0
}

impl SyncEntry {
    pub fn new(offset: Flicks, method: &str, confidence: f64) -> SyncEntry {
        SyncEntry { offset, rate: 1.0, confidence, method: method.into(), locked: false }
    }

    /// The clip time (flicks) at event time `e`, on this entry's line.
    pub fn clip_time(&self, e: Flicks) -> Flicks {
        ((e - self.offset) as f64 / self.rate).round() as Flicks
    }

    /// The event time at clip time `c`.
    pub fn event_time(&self, c: Flicks) -> Flicks {
        self.offset + (c as f64 * self.rate).round() as Flicks
    }
}

pub fn to_value<T: Serialize>(v: &T) -> Value {
    serde_json::from_value(serde_json::to_value(v).expect("serializes")).expect("a value")
}

fn from_value<T: for<'a> Deserialize<'a>>(v: &Value, what: &str) -> Result<T> {
    serde_json::to_value(v).and_then(serde_json::from_value).map_err(|e| Error::Invalid(format!("{what}: {e}")))
}

impl Project {
    /// Clip `clip`'s sync entry, if it has one.
    pub fn sync_entry(&self, clip: Id) -> Result<Option<SyncEntry>> {
        match self.object(clip)?.props.get(SYNC) {
            None | Some(Value::Null) => Ok(None),
            Some(v) => from_value(v, &format!("clip {clip}'s {SYNC}")).map(Some),
        }
    }

    /// Clip `clip`'s device, if it has one.
    pub fn device_of(&self, clip: Id) -> Option<Id> {
        match self.objects.get(&clip)?.props.get(DEVICE) {
            Some(Value::Int(d)) => Some(*d as Id),
            _ => None,
        }
    }

    pub fn is_device(&self, id: Id) -> bool {
        self.objects.get(&id).is_some_and(|o| o.kind == DEVICE)
    }

    /// The clips of device `device` that have a place on the event clock, earliest first.
    pub fn device_clips(&self, device: Id) -> Vec<(Id, SyncEntry)> {
        self.devices_clips().get(&device).cloned().unwrap_or_default()
    }

    /// Every device's clips, as `device_clips` gives each: made in one pass over the
    /// project when first asked for, kept until the project changes.
    pub(crate) fn devices_clips(&self) -> std::sync::Arc<crate::model::DeviceClips> {
        let mut kept = self.by_device.0.lock().unwrap();
        kept.get_or_insert_with(|| {
            let mut by: crate::model::DeviceClips = Default::default();
            for o in self.objects.values().filter(|o| o.kind == "editbrain.clip") {
                if let Some(Value::Int(d)) = o.props.get(DEVICE)
                    && let Some(s) = self.sync_entry(o.id).ok().flatten()
                {
                    by.entry(*d as Id).or_default().push((o.id, s));
                }
            }
            for clips in by.values_mut() {
                clips.sort_by_key(|(id, s)| (s.offset, *id));
            }
            std::sync::Arc::new(by)
        })
        .clone()
    }

    /// What is kept of the devices' clips is no longer so: something changed.
    pub(crate) fn forget_devices(&mut self) {
        *self.by_device.0.get_mut().unwrap() = None;
    }

    /// Clip `clip`'s sync role: its own, else its device's, else None (not set).
    pub fn sync_role(&self, clip: Id) -> Option<String> {
        let own = |id: Id| match self.objects.get(&id)?.props.get(ROLE) {
            Some(Value::Text(t)) => Some(t.clone()),
            _ => None,
        };
        own(clip).or_else(|| self.device_of(clip).and_then(own))
    }

    /// A new device named `name`, with its identity (`serial`, `reel`, `folder`) and `kind`
    /// ("camera" or "recorder"). Returns its id.
    pub fn add_device(&mut self, name: &str, kind: &str, identity: Props) -> Result<(Id, Applied)> {
        if !matches!(kind, "camera" | "recorder" | "") {
            return Err(Error::Invalid(format!("a device is a camera or a recorder, not {kind:?}")));
        }
        let mut props = identity;
        props.insert("editbrain.name".into(), Value::Text(name.into()));
        if !kind.is_empty() {
            props.insert("editbrain.device_kind".into(), Value::Text(kind.into()));
        }
        self.add_object(DEVICE, props)
    }

    /// Clips `clips` given device `device` (0: none). One edit.
    pub fn set_device(&mut self, clips: &[Id], device: Id) -> Result<Applied> {
        if device != 0 && !self.is_device(device) {
            return Err(Error::WrongKind(device, "device"));
        }
        for &c in clips {
            self.clip_tracks(c)?;
        }
        crate::edit::run(self, |e| {
            for &c in clips {
                e.apply(Change::SetProp { target: c, key: DEVICE.into(), value: (device != 0).then_some(Value::Int(device as i64)) })?;
            }
            Ok(())
        })
    }

    /// Clips or devices `targets` given sync role `role` ("" takes a clip's own away, so
    /// its device's applies). One edit.
    pub fn set_sync_role(&mut self, targets: &[Id], role: &str) -> Result<Applied> {
        if !role.is_empty() && !ROLES.contains(&role) {
            return Err(Error::Invalid(format!("a sync role is self, scratch, picture or sound, not {role:?}")));
        }
        for &t in targets {
            if !self.is_device(t) {
                self.clip_tracks(t)?;
            }
        }
        crate::edit::run(self, |e| {
            for &t in targets {
                e.apply(Change::SetProp { target: t, key: ROLE.into(), value: (!role.is_empty()).then(|| Value::Text(role.into())) })?;
            }
            Ok(())
        })
    }

    /// Clips' sync entries set, as one edit: `None` takes one away.
    pub fn set_sync(&mut self, entries: &[(Id, Option<SyncEntry>)]) -> Result<Applied> {
        for (c, _) in entries {
            self.clip_tracks(*c)?;
        }
        crate::edit::run(self, |e| {
            for (c, s) in entries {
                e.apply(Change::SetProp { target: *c, key: SYNC.into(), value: s.as_ref().map(to_value) })?;
            }
            Ok(())
        })
    }

    /// A synced clip made by hand (Sync mode, Sync by marks): a new clip, beside
    /// `picture` in its bins, playing `picture`'s picture tracks, `sound`'s sound tracks
    /// lined up so sound's clip time `offset` falls at picture's clip time 0 (they play
    /// first, A1 on), and `picture`'s own sound after them as scratch tracks. Both
    /// sources put on the event clock that way, by hand and locked, picture's time 0 at
    /// `event_at` (or where it already is). One edit. Returns the new clip.
    pub fn make_synced_clip(&mut self, picture: Id, sound: Id, offset: Flicks, name: &str, event_at: Flicks) -> Result<(Id, Applied)> {
        let pic = self.clip_tracks(picture)?;
        let snd = self.clip_tracks(sound)?;
        let pictures: Vec<ClipTrack> = pic.iter().filter(|t| t.name.starts_with('V')).cloned().collect();
        if pictures.is_empty() {
            return Err(Error::Invalid(format!("clip {picture} has no picture to sync")));
        }
        let sounds: Vec<&ClipTrack> = snd.iter().filter(|t| t.name.starts_with('A')).collect();
        if sounds.is_empty() {
            return Err(Error::Invalid(format!("clip {sound} has no sound to sync")));
        }
        let mut tracks = pictures;
        let mut n = 0;
        for t in &sounds {
            n += 1;
            tracks.push(ClipTrack { name: format!("A{n}"), offset: t.offset + offset, ..(*t).clone() });
        }
        for t in pic.iter().filter(|t| t.name.starts_with('A')) {
            n += 1;
            tracks.push(ClipTrack { name: format!("A{n}"), label: Some(format!("scratch {}", t.label.clone().unwrap_or_else(|| t.name.clone()))), ..t.clone() });
        }
        let e0 = self.sync_entry(picture)?.map_or(event_at, |s| s.offset);
        // The camera's own sound kept, its cuts starting off: one switch away (SetClipAudio).
        let scratch_off: std::collections::BTreeMap<String, Value> = tracks
            .iter()
            .filter(|t| t.label.as_deref().is_some_and(|l| l.starts_with("scratch")))
            .map(|t| (t.name.clone(), Value::Map([("off".to_string(), Value::Bool(true))].into())))
            .collect();
        let id = self.alloc();
        let props: Props = [
            ("editbrain.name".to_string(), Value::Text(name.into())),
            (crate::clip::TRACKS.to_string(), serde_json::from_value(serde_json::to_value(&tracks).expect("tracks serialize")).expect("tracks are a value")),
            ("editbrain.synced_from".to_string(), Value::List(vec![Value::Int(picture as i64), Value::Int(sound as i64)])),
            (crate::clip::SOURCE_LEVELS.to_string(), Value::Map(scratch_off.into_iter().collect())),
        ]
        .into();
        let bins: Vec<(Id, Vec<Value>)> = self
            .objects
            .values()
            .filter_map(|o| match o.props.get(crate::media_use::CONTENTS) {
                Some(Value::List(l)) if l.iter().any(|v| matches!(v, Value::Int(i) if *i as Id == picture)) => Some((o.id, l.clone())),
                _ => None,
            })
            .collect();
        let manual = |offset| SyncEntry { offset, rate: 1.0, confidence: 1.0, method: "manual".into(), locked: true };
        let applied = crate::edit::run(self, |e| {
            e.apply(Change::AddObject(crate::model::Object { id, kind: crate::clip::CLIP.into(), props }))?;
            for (bin, list) in &bins {
                let at = list.iter().position(|v| matches!(v, Value::Int(i) if *i as Id == picture)).map_or(list.len(), |i| i + 1);
                let mut l = list.clone();
                l.insert(at, Value::Int(id as i64));
                e.apply(Change::SetProp { target: *bin, key: crate::media_use::CONTENTS.into(), value: Some(Value::List(l)) })?;
            }
            e.apply(Change::SetProp { target: picture, key: SYNC.into(), value: Some(to_value(&manual(e0))) })?;
            e.apply(Change::SetProp { target: sound, key: SYNC.into(), value: Some(to_value(&manual(e0 - offset))) })?;
            Ok(())
        })?;
        Ok((id, applied))
    }

    /// Which sound tracks play, as one edit, without touching sync: for a clip, its cuts
    /// from now on start with the tracks not in `play` off (its source levels' "off"); for
    /// an item (a piece), it is turned off unless its source track is in `play`.
    pub fn set_clip_audio(&mut self, targets: &[Id], play: &[String]) -> Result<Applied> {
        let mut plan: Vec<(Id, &'static str, Option<Value>)> = Vec::new();
        for &t in targets {
            if let Ok((_, item)) = self.item(t) {
                let crate::model::Source::Clip { track, .. } = &item.source else { continue };
                if !track.starts_with('A') {
                    continue;
                }
                plan.push((t, crate::clip::OFF, (!play.contains(track)).then_some(Value::Bool(true))));
                continue;
            }
            let tracks = self.clip_tracks(t)?;
            let mut levels = match self.object(t)?.props.get(crate::clip::SOURCE_LEVELS) {
                Some(Value::Map(m)) => m.clone(),
                _ => Default::default(),
            };
            for ct in tracks.iter().filter(|c| c.name.starts_with('A')) {
                let mut m = match levels.get(&ct.name) {
                    Some(Value::Map(m)) => m.clone(),
                    _ => Default::default(),
                };
                if play.contains(&ct.name) {
                    m.remove("off");
                } else {
                    m.insert("off".into(), Value::Bool(true));
                }
                levels.insert(ct.name.clone(), Value::Map(m));
            }
            plan.push((t, crate::clip::SOURCE_LEVELS, Some(Value::Map(levels))));
        }
        if plan.is_empty() {
            return Err(Error::Invalid("no clip or sound piece to set".into()));
        }
        crate::edit::run(self, |e| {
            for (t, key, v) in &plan {
                e.apply(Change::SetProp { target: *t, key: (*key).into(), value: v.clone() })?;
            }
            Ok(())
        })
    }

    /// Clip `clip` moved `delta` flicks later on the event clock by hand (method "manual"),
    /// and locked if `lock`. Every use of it follows. One edit.
    pub fn slip_source(&mut self, clip: Id, delta: Flicks, lock: bool) -> Result<Applied> {
        let mut s = self.sync_entry(clip)?.ok_or_else(|| Error::Invalid(format!("clip {clip} has no place on the event clock yet: sync it first")))?;
        s.offset += delta;
        s.method = "manual".into();
        s.locked |= lock;
        self.set_sync(&[(clip, Some(s))])
    }

    /// Clips `clips` locked (kept as they are by a solve) or unlocked. One edit.
    pub fn lock_source(&mut self, clips: &[Id], locked: bool) -> Result<Applied> {
        let mut out = Vec::new();
        for &c in clips {
            let mut s = self.sync_entry(c)?.ok_or_else(|| Error::Invalid(format!("clip {c} has no place on the event clock to lock")))?;
            s.locked = locked;
            out.push((c, Some(s)));
        }
        self.set_sync(&out)
    }
}
