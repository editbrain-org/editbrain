//! Super tracks asked of the engine (super_tracks.rs has the arithmetic): GetSuperTracks
//! reads a sequence's super tracks and how its tracks fold into lanes for the asker;
//! MakeSuperTrack, NameSuperTrack and DissolveSuperTrack change what the sequence keeps
//! (its property, an undo step), CollapseSuperTrack and SetTrackSelector the asker's view of
//! it (which are collapsed, and the selectors, which go together on a lane); a Trim
//! with `lanes` set takes a stretch out of every track of a lane where a cut only some
//! of them have is in the way. Everything is read from the project in memory.

use text::{tx, tx_later};
use std::collections::{BTreeMap, BTreeSet};

use anyhow::{Result, anyhow, bail, ensure};
use api::v1::{self, command::Kind as K};
use serde_json::{Value, json};
use timeline::TrackKind;

use super::Controller;
use super::marks_edit::TRACKS_OFF;
use crate::super_tracks::{self as st, Fold, Group, Lane, Side};

/// A sequence's super tracks as read.
struct Read {
    groups: Vec<Group>,
    collapsed: BTreeSet<u64>,
    /// The selectors that are off.
    off: BTreeSet<u64>,
    /// Every track top down, as a timeline draws them: captions from the highest,
    /// picture from the highest, then sound from the first.
    order: Vec<u64>,
    lanes: BTreeMap<u64, Lane>,
    names: BTreeMap<u64, String>,
    /// (id, picture, its name and label) of each picture and sound track.
    kinds: Vec<(u64, bool, String)>,
    frame: i64,
    fold: Fold,
}

impl Read {
    fn lanes_of(&self, tracks: &[u64]) -> Vec<Lane> {
        tracks.iter().filter_map(|t| self.lanes.get(t).cloned()).collect()
    }

    /// A group's tracks top down.
    fn top_down(&self, g: &Group) -> Vec<u64> {
        self.order.iter().copied().filter(|t| g.tracks.contains(t)).collect()
    }

    /// The super track a command names: by its id, by a track of it, else the top
    /// track's whose selector is on.
    fn named(&self, group: u64, track: u64) -> Result<&Group> {
        if group != 0 {
            return self.groups.iter().find(|g| g.id == group).ok_or_else(|| anyhow!(tx!("the sequence has no super track {group}")));
        }
        let track = if track != 0 { Some(track) } else { self.order.iter().copied().find(|t| !self.off.contains(t) && st::group_of(&self.groups, *t).is_some()) };
        track.and_then(|t| st::group_of(&self.groups, t)).ok_or_else(|| anyhow!(tx!("That track is in no super track")))
    }
}

fn ids(v: Option<Value>) -> BTreeSet<u64> {
    v.as_ref().and_then(Value::as_array).into_iter().flatten().filter_map(Value::as_u64).collect()
}

impl Controller {
    fn read_supers(&mut self, sequence: u64) -> Result<Read> {
        ensure!(sequence != 0, tx!("name the sequence"));
        self.editing.ensure_named(&sequence.to_string(), false)?;
        let collapsed = ids(self.editing.view_value(sequence, st::COLLAPSED));
        let off = ids(self.editing.view_value(sequence, TRACKS_OFF));
        let s = self.editing.model()?.sequence(sequence)?;
        let of = |kind: TrackKind| s.tracks.iter().filter(move |t| t.kind == kind).map(|t| t.id);
        let order: Vec<u64> = of(TrackKind::Caption).rev().chain(of(TrackKind::Video).rev()).chain(of(TrackKind::Audio)).collect();
        let have: Vec<u64> = s.tracks.iter().map(|t| t.id).collect();
        let kept = s.props.get(st::PROP).and_then(|v| serde_json::to_value(v).ok());
        let groups = st::read(kept.as_ref(), &have);
        let fold = Fold::new(&groups, &collapsed, &order);
        Ok(Read {
            lanes: s.tracks.iter().map(|t| (t.id, Lane { id: t.id, items: t.items.iter().map(|i| (i.id, i.start, i.end())).collect() })).collect(),
            names: s.tracks.iter().map(|t| (t.id, t.label())).collect(),
            kinds: s.tracks.iter().filter(|t| t.kind != TrackKind::Caption).map(|t| (t.id, t.kind == TrackKind::Video, format!("{} {}", t.name, t.label()))).collect(),
            frame: s.frame(),
            groups,
            collapsed,
            off,
            order,
            fold,
        })
    }

    /// GetSuperTracks' answer.
    pub(super) fn super_tracks_json(&mut self, q: &v1::GetSuperTracks) -> Result<Value> {
        let r = self.read_supers(q.sequence)?;
        let pair = |(t, at): &(u64, i64)| json!([t, at]);
        let groups: Vec<Value> = r
            .groups
            .iter()
            .map(|g| {
                let tracks = r.lanes_of(&r.top_down(g));
                let mut v = g.json();
                v["label"] = json!(g.label(&r.names));
                v["collapsed"] = json!(r.fold.by_lead.values().any(|(c, _)| c.id == g.id));
                v["cuts"] = st::lane_cuts(&tracks, r.frame).into_iter().map(|(at, have)| json!([at, have])).collect();
                v["partial"] = json!(st::partial(&tracks, r.frame));
                v
            })
            .collect();
        let lanes: Vec<Value> = r
            .fold
            .by_lead
            .iter()
            .map(|(lead, (g, ms))| {
                let tracks = r.lanes_of(ms);
                let beside: serde_json::Map<String, Value> = st::beside_all(&tracks).into_iter().map(|(k, v)| (k.to_string(), json!(v))).collect();
                let same: Vec<Value> = st::same_cuts(&tracks, r.frame)
                    .iter()
                    .map(|((t, at), outs, ins)| json!({"track": t, "at": at, "out": outs.iter().map(pair).collect::<Vec<_>>(), "in": ins.iter().map(pair).collect::<Vec<_>>()}))
                    .collect();
                json!({"group": g.id, "lead": lead, "tracks": ms, "label": g.label(&r.names), "beside": beside, "same": same,
                       "segments": st::segments(&tracks, r.frame).into_iter().map(|(a, b, t, it)| json!([a, b, t, it])).collect::<Vec<_>>()})
            })
            .collect();
        Ok(json!({"sequence": q.sequence, "groups": groups, "collapsed": r.fold.by_lead.values().map(|(g, _)| g.id).collect::<Vec<_>>(), "lanes": lanes, "hidden": r.fold.hidden,
                 "chosen": r.named(0, 0).ok().map(|g| g.id),
                 "by_kind": st::by_kind(&r.kinds).into_iter().map(|(name, tracks)| json!({"name": name, "tracks": tracks})).collect::<Vec<_>>()}))
    }

    fn keep_supers(&mut self, sequence: u64, groups: &[Group]) -> Result<()> {
        let value_json = Value::Array(groups.iter().map(Group::json).collect()).to_string();
        self.sub(K::SetProperty(v1::SetProperty { target: sequence, key: st::PROP.into(), value_json, remove: groups.is_empty() }))?;
        Ok(())
    }

    fn set_ids(&mut self, sequence: u64, key: &str, ids: &BTreeSet<u64>) -> Result<()> {
        self.sub(K::SetView(v1::SetView { target: sequence, key: key.into(), value_json: json!(ids).to_string(), remove: false }))?;
        Ok(())
    }

    /// The asker's collapsed super tracks kept, and the selectors of each lane made as
    /// its top track's is. What the selectors are now.
    fn collapse_supers(&mut self, sequence: u64, groups: &[Group], collapsed: BTreeSet<u64>, r: &Read) -> Result<BTreeSet<u64>> {
        if collapsed != r.collapsed {
            self.set_ids(sequence, st::COLLAPSED, &collapsed)?;
        }
        let off = Fold::new(groups, &collapsed, &r.order).together(&r.off);
        if off != r.off {
            self.set_ids(sequence, TRACKS_OFF, &off)?;
        }
        Ok(off)
    }

    /// MakeSuperTrack.
    pub(super) fn make_super_track(&mut self, m: &v1::MakeSuperTrack) -> Result<(u64, String)> {
        let seq = self.sequence_into(m.sequence)?;
        let r = self.read_supers(seq)?;
        if m.by_kind {
            let want = st::by_kind(&r.kinds);
            ensure!(!want.is_empty(), tx!("no two tracks of a kind to group"));
            let mut groups = r.groups.clone();
            let mut made = Vec::new();
            for (name, tracks) in &want {
                let (g, id) = st::made(&groups, tracks, name)?;
                groups = g;
                made.push(json!({"id": id, "name": name, "tracks": tracks}));
            }
            let label = &text::tr(tx_later!("Group the tracks"));
            self.one_step(label, |c| c.keep_supers(seq, &groups))?;
            return Ok((0, json!({"made": made, "label": label}).to_string()));
        }
        let tracks: Vec<u64> = if m.tracks.is_empty() { r.order.iter().copied().filter(|t| !r.off.contains(t)).collect() } else { m.tracks.clone() };
        let tracks: Vec<u64> = tracks.into_iter().filter(|t| r.order.contains(t)).collect();
        ensure!(tracks.len() >= 2, tx!("A super track is two or more tracks: turn on the selectors of those to keep together"));
        let (groups, new) = st::made(&r.groups, &tracks, &m.name)?;
        let n = groups.last().map_or(0, |g| g.tracks.len());
        self.keep_supers(seq, &groups)?;
        let mut collapsed: BTreeSet<u64> = r.collapsed.iter().copied().filter(|c| groups.iter().any(|g| g.id == *c)).collect();
        if m.collapsed.unwrap_or(true) {
            collapsed.insert(new);
        }
        let off = self.collapse_supers(seq, &groups, collapsed, &r)?;
        Ok((new, json!({"id": new, "tracks": tracks, "off": off, "label": format!("Super track of {n} tracks")}).to_string()))
    }

    /// DissolveSuperTrack.
    pub(super) fn dissolve_super_track(&mut self, d: &v1::DissolveSuperTrack) -> Result<(u64, String)> {
        let seq = self.sequence_into(d.sequence)?;
        let r = self.read_supers(seq)?;
        let id = r.named(d.group, d.track)?.id;
        let groups = st::without(&r.groups, id);
        self.keep_supers(seq, &groups)?;
        let mut collapsed = r.collapsed.clone();
        collapsed.remove(&id);
        self.collapse_supers(seq, &groups, collapsed, &r)?;
        Ok((0, json!({"id": id, "label": "Super track dissolved"}).to_string()))
    }

    /// NameSuperTrack.
    pub(super) fn name_super_track(&mut self, n: &v1::NameSuperTrack) -> Result<(u64, String)> {
        let seq = self.sequence_into(n.sequence)?;
        let r = self.read_supers(seq)?;
        let id = r.named(n.group, n.track)?.id;
        self.keep_supers(seq, &st::renamed(&r.groups, id, n.name.trim()))?;
        Ok((0, json!({"id": id, "label": "Super track named"}).to_string()))
    }

    /// CollapseSuperTrack.
    pub(super) fn collapse_super_track(&mut self, c: &v1::CollapseSuperTrack) -> Result<(u64, String)> {
        let seq = self.sequence_into(c.sequence)?;
        let r = self.read_supers(seq)?;
        let id = r.named(c.group, c.track)?.id;
        let on = c.collapsed.unwrap_or(!r.collapsed.contains(&id));
        let mut collapsed = r.collapsed.clone();
        if on {
            collapsed.insert(id);
        } else {
            collapsed.remove(&id);
        }
        let off = self.collapse_supers(seq, &r.groups, collapsed, &r)?;
        Ok((0, json!({"id": id, "collapsed": on, "off": off}).to_string()))
    }

    /// SetTrackSelector.
    pub(super) fn set_track_selector(&mut self, s: &v1::SetTrackSelector) -> Result<(u64, String)> {
        let seq = if s.sequence != 0 { s.sequence } else { self.editing.model()?.track_sequence(s.track)? };
        let r = self.read_supers(seq)?;
        ensure!(r.order.contains(&s.track), tx!("the sequence has no track {track}", track = s.track));
        let off = r.fold.toggled(&r.off, s.track, s.on);
        if off != r.off {
            self.set_ids(seq, TRACKS_OFF, &off)?;
        }
        Ok((0, json!({"off": off, "tracks": r.fold.members(s.track)}).to_string()))
    }

    /// SetTrackColor.
    pub(super) fn set_track_color(&mut self, s: &v1::SetTrackColor) -> Result<(u64, String)> {
        let seq = if s.sequence != 0 { s.sequence } else { self.editing.model()?.track_sequence(s.track)? };
        let r = self.read_supers(seq)?;
        ensure!(r.order.contains(&s.track), tx!("the sequence has no track {track}", track = s.track));
        let tracks = r.fold.members(s.track);
        let sets = tracks
            .iter()
            .map(|t| v1::PropertySet { target: *t, key: "editbrain.color".into(), value_json: json!(s.color).to_string(), remove: s.color.is_empty(), path: Vec::new() })
            .collect();
        let label = text::tr(if tracks.len() > 1 { tx_later!("Color the super track") } else { tx_later!("Color the track") });
        self.set_properties(&v1::SetProperties { sets, label })?;
        Ok((0, json!({"tracks": tracks}).to_string()))
    }

    /// A Trim with `lanes` set whose points are one cut of collapsed super tracks,
    /// shortened by more than a piece beside it has on one of the tracks (a cut only
    /// some of them have is in the way): with the preference "trim", the cut that takes
    /// that stretch out of every track of the lanes, so the clip beyond is trimmed too
    /// and the tracks keep their timing. None when this is not that case.
    pub(super) fn lane_trim(&mut self, t: &v1::Trim) -> Result<Option<v1::Cut>> {
        if !t.lanes || t.asymmetric || t.overwrite || t.points.is_empty() || self.preference_choice(st::PARTIAL, &["trim", "stop"], "trim") != "trim" {
            return Ok(None);
        }
        let mut points = Vec::new();
        for p in &t.points {
            let side = match v1::TrimSide::try_from(p.side) {
                Ok(v1::TrimSide::Out) => Side::Out,
                Ok(v1::TrimSide::In) => Side::In,
                _ => return Ok(None),
            };
            points.push((p.track, p.at, side));
        }
        let (side, at) = (points[0].2, points[0].1);
        let Ok(seq) = self.editing.model()?.track_sequence(points[0].0) else { return Ok(None) };
        let r = self.read_supers(seq)?;
        let (lo, hi) = (points.iter().map(|p| p.1).min().unwrap_or(at), points.iter().map(|p| p.1).max().unwrap_or(at));
        if points.iter().any(|p| p.2 != side || r.fold.group(p.0).is_none()) || 2 * (hi - lo) > r.frame {
            return Ok(None);
        }
        let tracks = r.fold.expand(&points.iter().map(|p| p.0).collect::<Vec<_>>());
        if st::past_partial(&r.lanes_of(&tracks), &points, t.by, r.frame).is_none() {
            return Ok(None);
        }
        let (from, to) = if side == Side::Out { (at + t.by, at) } else { (at, at + t.by) };
        if from < 0 || to <= from {
            bail!(tx!("trimmed to before the start of the sequence"));
        }
        let label = crate::editing::step_name(&t.label, tx_later!("trim"));
        Ok(Some(v1::Cut { track: 0, tracks, from, to, label, rules: t.rules.clone(), sound_from: None, sound_to: None, items: Vec::new() }))
    }
}
