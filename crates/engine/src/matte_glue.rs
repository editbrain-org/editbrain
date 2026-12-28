//! The matte stack's commands (docs/compositing-audio-spec.md, step 4): SetMatteStack,
//! AddMatteSource, RemoveMatteSource, MoveMatteSource, SetMatteSource (each one undo
//! step), GetMatte, and SetMatteView (a monitor showing an item's matte, or its matte over
//! its picture: never a render). The stack is crate::matte's, kept as the item's MATTE
//! property; an item without one keeps its one mask, which GetMatte shows as a stack.

use text::{tx, tx_later};
use anyhow::{Result, anyhow, bail, ensure};
use media::matte::{MAX_SOURCES, MatteSource, MatteStack};
use serde_json::json;
use timeline::{Change, TrackKind};

use super::{Controller, Program, v1};
use crate::compositing::ItemComposite;
use crate::matte as M;

impl Controller {
    /// Item `item`'s stack as kept, and whether it is its one mask (no stack of its own).
    pub(super) fn stack_of(&self, item: u64) -> Result<(MatteStack, bool)> {
        let p = self.editing.playing()?;
        let (t, it) = p.item(item).map_err(|_| anyhow!(tx!("{item} is not an item")))?;
        ensure!(t.kind == TrackKind::Video, if t.kind == TrackKind::Audio { tx!("item {item} is on a sound track: only pictures have mattes") } else { tx!("item {item} is on a caption track: only pictures have mattes") });
        let own = M::of(&it.props);
        if own.is_empty() {
            return Ok((ItemComposite::of(&it.props).matte_stack(), true));
        }
        Ok((own, false))
    }

    /// `st` kept as item `item`'s stack (checked: its track source a picture track of the
    /// item's sequence, not its own), one undo step. What its automatic masks and rendered
    /// mattes keep beside it (crate::automask) goes with it: `pictures` if given, else as
    /// it was; an entry for each such source (a new automatic mask's made, refused under
    /// the AI policy "none"), none for the others.
    pub(super) fn keep_stack_with(&mut self, item: u64, st: &MatteStack, label: &str, pictures: Option<crate::automask::Entries>) -> Result<()> {
        self.keep_stack_full(item, st, label, pictures, None)
    }

    /// keep_stack_with, and `effect` added to the item's effects in the same step (the
    /// despill a chroma key brings).
    pub(super) fn keep_stack_full(&mut self, item: u64, st: &MatteStack, label: &str, pictures: Option<crate::automask::Entries>, effect: Option<media::effects::Effect>) -> Result<()> {
        let p = self.editing.playing()?;
        let (t, it) = p.item(item)?;
        let was = crate::automask::of(&it.props);
        let old = M::of(&it.props);
        let mut pics = pictures.unwrap_or_else(|| was.clone());
        // Kept beside the stack: automatic masks', rendered mattes', keys' (a clean plate).
        pics.retain(|id, _| st.get(*id).is_some_and(|s| s.kind.is_image() || s.kind == media::matte::SourceKind::Key));
        for s in st.sources().filter(|s| s.kind.is_image()) {
            if s.kind == media::matte::SourceKind::Auto && !old.get(s.id).is_some_and(|o| o.kind == s.kind) {
                crate::automask::allowed()?;
            }
            if !pics.contains_key(&s.id) {
                ensure!(s.kind == media::matte::SourceKind::Auto, tx!("source {id} is a rendered matte with no file: one comes from FreezeMatteSource", id = s.id));
                pics.insert(s.id, crate::automask::Entry::default());
            }
            if s.kind == media::matte::SourceKind::Media {
                ensure!(!pics[&s.id].file.is_empty(), tx!("source {id} is a rendered matte with no file: one comes from FreezeMatteSource", id = s.id));
            }
        }
        if let Some((track, _)) = st.track() {
            let seq = p.track_sequence(t.id)?;
            let mt = p.track(track).map_err(|_| anyhow!(tx!("track source: {track} is not a track")))?;
            ensure!(mt.kind == TrackKind::Video && p.track_sequence(track)? == seq, tx!("track source: {track} is not a picture track of item {item}'s sequence"));
            ensure!(track != t.id, tx!("item {item}'s matte can't be its own track"));
        }
        // A shape following a track: a point or plane track of the clip the item plays, with
        // samples.
        for s in st.sources().filter(|s| s.follows != 0) {
            let (_, it) = p.item(item)?;
            let clip = match &it.source {
                timeline::Source::Clip { clip, .. } => *clip,
                _ => bail!(tx!("item {item} plays no clip: its matte can't follow a track")),
            };
            ensure!(M::Follow::of(p, s.follows, clip, s.follow_frame).is_some(), tx!("source {id} follows {follows}: not a point or plane track of item {item}'s clip with samples", id = s.id, follows = s.follows));
        }
        let mut changes = vec![Change::SetProp { target: item, key: M::MATTE.into(), value: M::to_value(st) }];
        if pics != was {
            changes.push(Change::SetProp { target: item, key: crate::automask::PICTURES.into(), value: crate::automask::to_value(&pics) });
        }
        // The one mask it had is in the stack now (as its first source): not kept twice.
        let ic = ItemComposite::of(&p.item(item)?.1.props);
        let mask_in = !ic.mask.is_none() && !st.is_empty();
        if mask_in || effect.is_some() {
            let mut now = if mask_in { ItemComposite { mask: Default::default(), stack: Default::default(), ..ic } } else { ic };
            if let Some(e) = effect {
                let mut list: Vec<media::effects::Effect> = now.effects.as_slice().to_vec();
                ensure!(list.len() < media::effects::MAX_EFFECTS, tx!("item {item} has as many effects as it can have: take one off for its despill"));
                list.push(e);
                now.effects = media::effects::Effects::from_slice(&list);
            }
            changes.push(Change::SetProp { target: item, key: timeline::clip::COMPOSITE.into(), value: now.to_value() });
        }
        let apply = v1::ApplyChanges { label: label.to_string(), changes_json: serde_json::to_string(&changes)? };
        self.command(v1::Command { id: 0, transaction: 0, kind: Some(v1::command::Kind::ApplyChanges(apply)) })?;
        Ok(())
    }

    fn keep_stack(&mut self, item: u64, st: &MatteStack, label: &str) -> Result<()> {
        self.keep_stack_with(item, st, label, None)
    }

    fn sources(st: &MatteStack) -> Vec<MatteSource> {
        st.sources().copied().collect()
    }

    pub(super) fn set_matte_stack(&mut self, x: &v1::SetMatteStack) -> Result<(u64, String)> {
        self.stack_of(x.item)?;
        let st = if x.stack_json.trim().is_empty() { MatteStack::default() } else { M::parse(&serde_json::from_str(&x.stack_json).map_err(|e| anyhow!(tx!("stack_json: {e}")))?)? };
        self.keep_stack(x.item, &st, &crate::editing::step_name(&x.label, tx_later!("Matte")))?;
        Ok((0, M::to_json(&st).to_string()))
    }

    pub(super) fn add_matte_source(&mut self, x: &v1::AddMatteSource) -> Result<(u64, String)> {
        let (st, _) = self.stack_of(x.item)?;
        ensure!(st.len() < MAX_SOURCES, tx!("a matte stack has at most {MAX_SOURCES} sources"));
        let id = M::next_id(&st);
        let j: serde_json::Value = serde_json::from_str(if x.source_json.trim().is_empty() { "{}" } else { &x.source_json }).map_err(|e| anyhow!(tx!("source_json: {e}")))?;
        let s = M::source_from(&j, MatteSource { id, ..MatteSource::default() })?;
        let mut list = Self::sources(&st);
        let at = if x.at < 0 { list.len() } else { (x.at as usize).min(list.len()) };
        list.insert(at, MatteSource { id, ..s });
        let st = M::parse(&M::to_json(&MatteStack::from_slice(&list)))?;
        // A chroma key brings a despill of its screen's channel (taken off like any effect),
        // unless asked not to or the item has one.
        let has_despill = ItemComposite::of(&self.editing.playing()?.item(x.item)?.1.props).effects.as_slice().iter().any(|e| e.kind == media::effects::EffectKind::Despill);
        let despill = (s.kind == media::matte::SourceKind::Key && s.key.keyer == media::key::Keyer::Chroma && !has_despill && j.get("despill").and_then(serde_json::Value::as_bool) != Some(false))
            .then(|| super::key_glue::despill_for(&s.key));
        self.keep_stack_full(x.item, &st, &crate::editing::step_name(&x.label, tx_later!("Add matte source")), None, despill)?;
        Ok((id as u64, M::to_json(&st).to_string()))
    }

    pub(super) fn remove_matte_source(&mut self, x: &v1::RemoveMatteSource) -> Result<(u64, String)> {
        let (st, _) = self.stack_of(x.item)?;
        let list: Vec<MatteSource> = Self::sources(&st).into_iter().filter(|s| s.id != x.id).collect();
        ensure!(list.len() < st.len(), tx!("item {item} has no matte source {id}", item = x.item, id = x.id));
        let st = MatteStack::from_slice(&list);
        self.keep_stack(x.item, &st, &crate::editing::step_name(&x.label, tx_later!("Remove matte source")))?;
        Ok((0, M::to_json(&st).to_string()))
    }

    pub(super) fn move_matte_source(&mut self, x: &v1::MoveMatteSource) -> Result<(u64, String)> {
        let (st, _) = self.stack_of(x.item)?;
        let mut list = Self::sources(&st);
        let Some(i) = list.iter().position(|s| s.id == x.id) else { bail!(tx!("item {item} has no matte source {id}", item = x.item, id = x.id)) };
        let s = list.remove(i);
        list.insert((x.to as usize).min(list.len()), s);
        let st = MatteStack::from_slice(&list);
        self.keep_stack(x.item, &st, &crate::editing::step_name(&x.label, tx_later!("Move matte source")))?;
        Ok((0, M::to_json(&st).to_string()))
    }

    pub(super) fn set_matte_source(&mut self, x: &v1::SetMatteSource) -> Result<(u64, String)> {
        let (st, _) = self.stack_of(x.item)?;
        let mut j: serde_json::Value = serde_json::from_str(&x.fields_json).map_err(|e| anyhow!(tx!("fields_json: {e}")))?;
        let mut list = Self::sources(&st);
        let Some(s) = list.iter_mut().find(|s| s.id == x.id) else { bail!(tx!("item {item} has no matte source {id}", item = x.item, id = x.id)) };
        // An automatic mask's refinement and clicks are kept beside the stack.
        let mut pics = crate::automask::of(&self.editing.playing()?.item(x.item)?.1.props);
        let own: Vec<&str> = crate::automask::SETTINGS.iter().map(|k| k.0).chain(["clear_clicks"]).collect();
        if let Some(m) = j.as_object_mut()
            && s.kind != media::matte::SourceKind::Key
        {
            let mine: serde_json::Map<String, serde_json::Value> = m.iter().filter(|(k, _)| own.contains(&k.as_str())).map(|(k, v)| (k.clone(), v.clone())).collect();
            if !mine.is_empty() {
                ensure!(s.kind == media::matte::SourceKind::Auto, tx!("only an automatic mask has {settings}", settings = mine.keys().cloned().collect::<Vec<_>>().join(", ")));
                let e = pics.entry(s.id).or_default();
                e.set(&mine)?;
                if mine.get("clear_clicks").and_then(serde_json::Value::as_bool) == Some(true) {
                    e.prompts.clear();
                }
                m.retain(|k, _| !own.contains(&k.as_str()));
            }
        }
        *s = M::source_from(&j, *s)?;
        let st = M::parse(&M::to_json(&MatteStack::from_slice(&list)))?;
        self.keep_stack_with(x.item, &st, &crate::editing::step_name(&x.label, tx_later!("Matte source")), Some(pics))?;
        Ok((0, M::to_json(&st).to_string()))
    }

    /// GetMatte: the stack as JSON (its one mask as a stack when it has none of its own).
    pub(super) fn get_matte(&self, item: u64) -> Result<serde_json::Value> {
        let (st, mask) = self.stack_of(item)?;
        let mut j = M::to_json(&st);
        j["item"] = json!(item);
        j["from_mask"] = json!(mask && !st.is_empty());
        j["most"] = json!(MAX_SOURCES);
        j["kinds"] = json!(["rectangle", "ellipse", "spline", "polygon", "track", "auto", "key"]);
        j["keyers"] = json!(media::key::Keyer::ALL.map(|k| k.name()));
        j["combines"] = json!(media::matte::Combine::ALL.map(|c| c.name()));
        // The clip it plays, whose tracker's tracks a shape may follow (0: none).
        let p = self.editing.playing()?;
        let clip = match &p.item(item)?.1.source {
            timeline::Source::Clip { clip, .. } => *clip,
            _ => 0,
        };
        j["clip"] = json!(clip);
        self.show_pictures(item, clip, &st, &mut j)?;
        Ok(j)
    }

    /// SetMatteView: a monitor shows item `item`'s track as its matte, its matte over it,
    /// or as it lands (item 0 or "composite": no matte view).
    pub(super) fn set_matte_view(&mut self, x: &v1::SetMatteView) -> Result<(u64, String)> {
        let role = self.role(x.monitor);
        let show = match x.show.as_str() {
            "" | "composite" => compositor::layer::SHOW_PICTURE,
            "matte" => compositor::layer::SHOW_MATTE,
            "matte_overlay" => compositor::layer::SHOW_OVERLAY,
            s => bail!(tx!("show is \"composite\", \"matte\" or \"matte_overlay\", not {s:?}")),
        };
        if x.item != 0 && show != compositor::layer::SHOW_PICTURE {
            self.stack_of(x.item)?;
        }
        self.matte_view.retain(|v| v.0 != role);
        if x.item != 0 && show != compositor::layer::SHOW_PICTURE {
            self.matte_view.push((role, x.item, show));
        }
        if role == self.active {
            self.follow_timeline()?;
        } else {
            self.on_monitor(role, |c| c.follow_timeline())?;
        }
        Ok((0, String::new()))
    }

    /// The active monitor's matte view laid on what it plays: the layer of the item's
    /// track shown as SetMatteView says.
    pub(super) fn show_matte(&self, prog: &mut Program) {
        let Some(&(_, item, show)) = self.matte_view.iter().find(|v| v.0 == self.active) else { return };
        let Ok(p) = self.editing.playing() else { return };
        let Ok((t, _)) = p.item(item) else { return };
        for (i, info) in prog.shape.iter_mut().enumerate() {
            if info.track == t.id {
                info.spec.show = show;
                if let Some(s) = prog.specs.get_mut(i) {
                    s.show = show;
                }
            }
        }
    }

    /// ReadPixels with a matte item: the item's matte as the monitor would show it, read
    /// with the view as it was put back after.
    pub(super) fn read_matte_pixels(&mut self, item: u64, rect: [u32; 4]) -> Result<Vec<[f32; 4]>> {
        self.stack_of(item)?;
        let kept = self.matte_view.clone();
        let role = self.active;
        self.matte_view.retain(|v| v.0 != role);
        self.matte_view.push((role, item, compositor::layer::SHOW_MATTE));
        let got = (|| -> Result<Vec<[f32; 4]>> {
            self.follow_timeline()?;
            let (tx, rx) = std::sync::mpsc::channel();
            self.render.send(crate::render::RenderMsg::ReadPixels { rect, reply: tx })?;
            Ok(rx.recv_timeout(std::time::Duration::from_secs(5))??)
        })();
        self.matte_view = kept;
        self.follow_timeline()?;
        got
    }
}
