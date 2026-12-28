//! Painting's commands (docs/compositing-audio-spec.md, step 8; crate::paint): the stroke
//! session (BeginStroke, UpdateStroke, CommitStroke, CancelStroke), SetStroke, RemoveStroke,
//! MoveStroke, SetPaint, SetStrokeGroup, RemoveStrokeGroup, and GetPaint. Each change is one
//! undo step: a new stroke file and the item's PAINT property naming it.

use text::{tx, tx_later};
use anyhow::{Result, anyhow, bail, ensure};
use media::matte::{Combine, MatteSource, MatteStack, SourceKind};
use serde_json::{Value as Json, json};
use timeline::Change;

use super::{Controller, v1};
use crate::paint as P;

/// The stroke being painted.
pub struct Painting {
    item: u64,
    role: v1::MonitorRole,
    rect: [f32; 4],
    transform: media::composite::Transform,
    rec: P::Rec,
    continues: bool,
    label: String,
    /// A clone source picked on the canvas (Alt-click): the offset is worked out from the
    /// stroke's first point.
    source: Option<[f32; 2]>,
}

fn title(tool: &str) -> String {
    let mut c = tool.chars();
    c.next().map(|f| f.to_uppercase().collect::<String>() + c.as_str()).unwrap_or_default()
}

impl Controller {
    /// Item `item`'s strokes and groups, and its next stroke id.
    fn paint_of(&self, item: u64) -> Result<(P::Paint, u32)> {
        self.stack_of(item)?;
        P::set_project(self.editing.path());
        let p = self.editing.playing()?;
        let it = p.item(item)?.1;
        let paint = (*P::of(&it.props)?).clone();
        let next = P::kept(&it.props).map_or(1, |k| k.2).max(paint.strokes.iter().map(|r| r.id + 1).max().unwrap_or(1)).max(paint.groups.iter().map(|g| g.id + 1).max().unwrap_or(1));
        Ok((paint, next))
    }

    /// `paint` kept as item `item`'s, one undo step; with a Paint source added to its
    /// stack if it has matte strokes and none.
    fn keep_paint(&mut self, item: u64, paint: &P::Paint, next: u32, label: &str) -> Result<()> {
        let name = P::write(item, paint)?;
        let mut changes = vec![Change::SetProp { target: item, key: P::PAINT.into(), value: serde_json::from_value(json!({"file": name, "count": paint.strokes.len(), "next": next})).ok() }];
        if paint.strokes.iter().any(|r| r.tool == "matte") {
            let p = self.editing.playing()?;
            let st = crate::matte::of(&p.item(item)?.1.props);
            if !st.sources().any(|s| s.kind == SourceKind::Paint) {
                ensure!(st.len() < media::matte::MAX_SOURCES, tx!("item {item}'s mask has as many sources as it can: take one away for the painted matte"));
                let mut list: Vec<MatteSource> = st.sources().copied().collect();
                let combine = if list.is_empty() { Combine::Intersect } else { Combine::Union };
                list.push(MatteSource { id: crate::matte::next_id(&st), kind: SourceKind::Paint, combine, inner: 0.0, outer: 0.0, ..MatteSource::default() });
                changes.push(Change::SetProp { target: item, key: crate::matte::MATTE.into(), value: crate::matte::to_value(&MatteStack::from_slice(&list)) });
            }
        }
        let apply = v1::ApplyChanges { label: label.to_string(), changes_json: serde_json::to_string(&changes)? };
        self.command(v1::Command { id: 0, transaction: 0, kind: Some(v1::command::Kind::ApplyChanges(apply)) })?;
        Ok(())
    }

    /// One frame of item `item`'s clip, in its clip time (flicks).
    fn clip_frame_len(&mut self, item: u64) -> Result<i64> {
        let p = self.editing.playing()?;
        let it = p.item(item)?.1.clone();
        let p = self.editing.playing()?;
        let (n, d) = crate::playback::item_rate(p, &it, &mut self.media).ok_or_else(|| anyhow!(tx!("item {item} plays no media file")))?;
        timeline::time::frame_flicks(n, d).ok_or_else(|| anyhow!(tx!("item {item}'s clip has no whole number of flicks a frame")))
    }

    /// BeginStroke.
    pub(super) fn begin_stroke(&mut self, x: &v1::BeginStroke) -> Result<(u64, String)> {
        ensure!(self.painting.is_none(), tx!("a stroke is being painted already: commit or cancel it first"));
        let tool = if x.tool.is_empty() { "colour" } else { x.tool.as_str() };
        ensure!(media::paint::Tool::parse(tool).is_some(), tx!("a stroke's tool is colour, clone, blur, smear, heal, matte or erase, not {tool:?}"));
        let (paint, next) = self.paint_of(x.item)?;
        ensure!(P::dir().is_some(), tx!("strokes are kept beside the project: save the project first"));
        let role = self.role(x.monitor);
        let (rect, transform, at, _) = self.mask_frame(x.item, role, 0)?;
        let p = self.editing.playing()?;
        let it = p.item(x.item)?.1.clone();
        let p = self.editing.playing()?;
        let file_frame = crate::playback::item_file_frame(p, &it, at, &mut self.media).unwrap_or(-1);
        let frame_len = self.clip_frame_len(x.item)?;
        let mut source = None;
        let (mut rec, continues) = if x.continues != 0 {
            let r = paint.strokes.iter().find(|r| r.id == x.continues).ok_or_else(|| anyhow!(tx!("item {item} has no stroke {continues}", item = x.item, continues = x.continues)))?;
            (r.clone(), true)
        } else {
            let mut r = P::new_rec(next);
            r.tool = tool.into();
            (r.from, r.to) = if x.whole_item { P::ALWAYS } else { (at, at + frame_len) };
            r.follow_frame = file_frame as f64;
            for (j, what) in [(&x.brush_json, "brush_json"), (&x.params_json, "params_json")] {
                if j.trim().is_empty() {
                    continue;
                }
                let mut v: Json = serde_json::from_str(j).map_err(|e| anyhow!("{what}: {e}"))?;
                let m = v.as_object_mut().ok_or_else(|| anyhow!(tx!("{what} is a JSON object")))?;
                if let Some(src) = m.remove("source") {
                    let p: [f32; 2] = serde_json::from_value(src).map_err(|_| anyhow!(tx!("source is [x, y], the canvas pixel clone copies from")))?;
                    source = Some(p);
                }
                r.set(m)?;
            }
            if r.group != 0 {
                ensure!(paint.group(r.group).is_some(), tx!("item {item} has no stroke group {group}", item = x.item, group = r.group));
            }
            (r, false)
        };
        rec.hidden = false;
        let label = if x.label.is_empty() { tx!("{tool} stroke", tool = title(&rec.tool)).shown() } else { x.label.clone() };
        let id = rec.id;
        P::set_live(Some((x.item, rec.clone())));
        self.painting = Some(Painting { item: x.item, role, rect, transform, rec, continues, label, source });
        self.follow_timeline()?;
        Ok((0, json!({"stroke": id}).to_string()))
    }

    /// UpdateStroke.
    pub(super) fn update_stroke(&mut self, x: &v1::UpdateStroke) -> Result<(u64, String)> {
        let pts: Vec<Vec<f32>> = serde_json::from_str(&x.points_json).map_err(|e| anyhow!(tx!("points_json is [[x, y, pressure], ...]: {e}")))?;
        let s = self.painting.as_mut().ok_or_else(|| anyhow!(tx!("no stroke is being painted: BeginStroke first")))?;
        for q in pts {
            ensure!(q.len() >= 2, tx!("a point is [x, y] or [x, y, pressure]"));
            let share = super::key_glue::to_share(s.rect, &s.transform, [q[0], q[1]]).ok_or_else(|| anyhow!(tx!("the picture is folded flat")))?;
            if let Some(src) = s.source.take() {
                // The clone source: from where the stroke starts to where it copies from.
                let from = super::key_glue::to_share(s.rect, &s.transform, src).ok_or_else(|| anyhow!(tx!("the picture is folded flat")))?;
                s.rec.offset = [from[0] - share[0], from[1] - share[1]];
            }
            s.rec.points.push([share[0], share[1], q.get(2).copied().unwrap_or(1.0).clamp(0.0, 1.0)]);
        }
        ensure!(s.rec.points.len() <= 100_000, tx!("a stroke has at most 100000 points"));
        P::set_live(Some((s.item, s.rec.clone())));
        let n = s.rec.points.len();
        let role = s.role;
        if role == self.active {
            self.follow_timeline()?;
        } else {
            self.on_monitor(role, |c| c.follow_timeline())?;
        }
        Ok((0, json!({"points": n}).to_string()))
    }

    /// CommitStroke.
    pub(super) fn commit_stroke(&mut self) -> Result<(u64, String)> {
        let s = self.painting.take().ok_or_else(|| anyhow!(tx!("no stroke is being painted")))?;
        P::set_live(None);
        if s.rec.points.is_empty() {
            self.follow_timeline()?;
            bail!(tx!("the stroke has no points: nothing kept"));
        }
        let (mut paint, mut next) = self.paint_of(s.item)?;
        let id = s.rec.id;
        let offset = s.rec.offset;
        if s.continues {
            match paint.strokes.iter_mut().find(|r| r.id == id) {
                Some(r) => *r = s.rec,
                None => paint.strokes.push(s.rec),
            }
        } else {
            paint.strokes.push(s.rec);
            next = next.max(id + 1);
        }
        self.keep_paint(s.item, &paint, next, &s.label)?;
        Ok((0, json!({"stroke": id, "offset": offset}).to_string()))
    }

    /// CancelStroke.
    pub(super) fn cancel_stroke(&mut self) -> Result<(u64, String)> {
        let was = self.painting.take().is_some();
        P::set_live(None);
        self.follow_timeline()?;
        Ok((0, json!({"cancelled": was}).to_string()))
    }

    /// SetStroke.
    pub(super) fn set_stroke(&mut self, x: &v1::SetStroke) -> Result<(u64, String)> {
        let (mut paint, next) = self.paint_of(x.item)?;
        let mut v: Json = serde_json::from_str(&x.fields_json).map_err(|e| anyhow!(tx!("fields_json: {e}")))?;
        let m = v.as_object_mut().ok_or_else(|| anyhow!(tx!("fields_json is a JSON object")))?;
        let extend = match m.remove("extend_to") {
            None => None,
            // The frame the active monitor shows.
            Some(Json::String(s)) if s == "playhead" => Some(self.mask_frame(x.item, self.active, 0)?.2),
            Some(v) => Some(v.as_i64().ok_or_else(|| anyhow!(tx!("extend_to is a clip time, flicks, or \"playhead\"")))?),
        };
        let frame_len = if extend.is_some() { self.clip_frame_len(x.item)? } else { 0 };
        let groups: Vec<u32> = paint.groups.iter().map(|g| g.id).collect();
        let r = paint.strokes.iter_mut().find(|r| r.id == x.id).ok_or_else(|| anyhow!(tx!("item {item} has no stroke {id}", item = x.item, id = x.id)))?;
        r.set(m)?;
        ensure!(r.group == 0 || groups.contains(&r.group), tx!("item {item} has no stroke group {group}", item = x.item, group = r.group));
        if let Some(t) = extend {
            // Its frames made to reach clip time t, either way.
            if t < r.from {
                r.from = t;
            } else if t >= r.to {
                r.to = t + frame_len;
            }
        }
        self.keep_paint(x.item, &paint, next, &crate::editing::step_name(&x.label, tx_later!("Stroke")))?;
        Ok((0, json!({"stroke": paint.strokes.iter().find(|r| r.id == x.id).map(|r| r.json(false))}).to_string()))
    }

    /// RemoveStroke.
    pub(super) fn remove_stroke(&mut self, x: &v1::RemoveStroke) -> Result<(u64, String)> {
        let (mut paint, next) = self.paint_of(x.item)?;
        let n = paint.strokes.len();
        paint.strokes.retain(|r| r.id != x.id);
        ensure!(paint.strokes.len() < n, tx!("item {item} has no stroke {id}", item = x.item, id = x.id));
        self.keep_paint(x.item, &paint, next, &crate::editing::step_name(&x.label, tx_later!("Remove stroke")))?;
        Ok((0, String::new()))
    }

    /// MoveStroke.
    pub(super) fn move_stroke(&mut self, x: &v1::MoveStroke) -> Result<(u64, String)> {
        let (mut paint, next) = self.paint_of(x.item)?;
        let i = paint.strokes.iter().position(|r| r.id == x.id).ok_or_else(|| anyhow!(tx!("item {item} has no stroke {id}", item = x.item, id = x.id)))?;
        let r = paint.strokes.remove(i);
        let to = (x.to as usize).min(paint.strokes.len());
        paint.strokes.insert(to, r);
        self.keep_paint(x.item, &paint, next, &crate::editing::step_name(&x.label, tx_later!("Move stroke")))?;
        Ok((0, String::new()))
    }

    /// SetPaint.
    pub(super) fn set_paint(&mut self, x: &v1::SetPaint) -> Result<(u64, String)> {
        let (_, mut next) = self.paint_of(x.item)?;
        let v: Json = if x.paint_json.trim().is_empty() { json!({}) } else { serde_json::from_str(&x.paint_json).map_err(|e| anyhow!(tx!("paint_json: {e}")))? };
        let list = |k: &str| v.get(k).and_then(Json::as_array).cloned().unwrap_or_default();
        let mut paint = P::Paint::default();
        for g in list("groups") {
            let id = g.get("id").and_then(Json::as_u64).map(|i| i as u32).unwrap_or(next);
            next = next.max(id + 1);
            let mut grp = P::Group { id, name: format!("Group {id}"), follows: 0, follow_frame: -1.0, hidden: false };
            grp.set(g.as_object().ok_or_else(|| anyhow!(tx!("a group is a JSON object")))?)?;
            paint.groups.push(grp);
        }
        for s in list("strokes") {
            let o = s.as_object().ok_or_else(|| anyhow!(tx!("a stroke is a JSON object")))?;
            let id = o.get("id").and_then(Json::as_u64).map(|i| i as u32).unwrap_or(next);
            ensure!(!paint.strokes.iter().any(|r| r.id == id), tx!("two strokes have id {id}"));
            next = next.max(id + 1);
            let mut r = P::new_rec(id);
            r.set(o)?;
            ensure!(!r.points.is_empty(), tx!("stroke {id} has no points"));
            ensure!(r.group == 0 || paint.group(r.group).is_some(), tx!("stroke {id}'s group {group} isn't one", group = r.group));
            paint.strokes.push(r);
        }
        self.keep_paint(x.item, &paint, next, &crate::editing::step_name(&x.label, tx_later!("Paint")))?;
        Ok((0, String::new()))
    }

    /// SetStrokeGroup.
    pub(super) fn set_stroke_group(&mut self, x: &v1::SetStrokeGroup) -> Result<(u64, String)> {
        let (mut paint, mut next) = self.paint_of(x.item)?;
        let v: Json = if x.fields_json.trim().is_empty() { json!({}) } else { serde_json::from_str(&x.fields_json).map_err(|e| anyhow!(tx!("fields_json: {e}")))? };
        let m = v.as_object().ok_or_else(|| anyhow!(tx!("fields_json is a JSON object")))?;
        let id = if x.group == 0 {
            let id = next;
            next += 1;
            paint.groups.push(P::Group { id, name: format!("Group {id}"), follows: 0, follow_frame: -1.0, hidden: false });
            id
        } else {
            ensure!(paint.group(x.group).is_some(), tx!("item {item} has no stroke group {group}", item = x.item, group = x.group));
            x.group
        };
        if let Some(ids) = m.get("strokes") {
            let ids: Vec<u32> = serde_json::from_value(ids.clone()).map_err(|_| anyhow!(tx!("strokes is a list of stroke ids")))?;
            for sid in &ids {
                ensure!(paint.strokes.iter().any(|r| r.id == *sid), tx!("item {item} has no stroke {sid}", item = x.item));
            }
            for r in paint.strokes.iter_mut() {
                if ids.contains(&r.id) {
                    r.group = id;
                } else if r.group == id {
                    r.group = 0;
                }
            }
        }
        let g = paint.groups.iter_mut().find(|g| g.id == id).expect("the group");
        g.set(m)?;
        if g.follows != 0 && g.follow_frame < 0.0 {
            // From the frame the monitor shows, for strokes that kept none.
            if let Ok((_, _, at, _)) = self.mask_frame(x.item, self.active, 0)
                && let Ok(p) = self.editing.playing()
                && let Ok((_, it)) = p.item(x.item)
            {
                let it = it.clone();
                let p = self.editing.playing()?;
                let f = crate::playback::item_file_frame(p, &it, at, &mut self.media).unwrap_or(-1);
                if let Some(g) = paint.groups.iter_mut().find(|g| g.id == id) {
                    g.follow_frame = f as f64;
                }
            }
        }
        self.keep_paint(x.item, &paint, next, &crate::editing::step_name(&x.label, tx_later!("Stroke group")))?;
        Ok((id as u64, String::new()))
    }

    /// RemoveStrokeGroup.
    pub(super) fn remove_stroke_group(&mut self, x: &v1::RemoveStrokeGroup) -> Result<(u64, String)> {
        let (mut paint, next) = self.paint_of(x.item)?;
        ensure!(paint.group(x.group).is_some(), tx!("item {item} has no stroke group {group}", item = x.item, group = x.group));
        paint.groups.retain(|g| g.id != x.group);
        for r in paint.strokes.iter_mut().filter(|r| r.group == x.group) {
            r.group = 0;
        }
        self.keep_paint(x.item, &paint, next, &crate::editing::step_name(&x.label, tx_later!("Ungroup strokes")))?;
        Ok((0, String::new()))
    }

    /// GetPaint.
    pub(super) fn get_paint(&mut self, q: &v1::GetPaint) -> Result<Json> {
        let (paint, _) = self.paint_of(q.item)?;
        let file = self.editing.playing()?.item(q.item).ok().and_then(|(_, it)| P::kept(&it.props)).map(|k| k.0).unwrap_or_default();
        // Canvas pixels to a picture pixel on the active monitor (for drawing the brush).
        let mut per_pixel = 0.0f32;
        if let Ok((rect, t, _, _)) = self.mask_frame(q.item, self.active, 0) {
            let p = self.editing.playing()?;
            let it = p.item(q.item)?.1.clone();
            let p = self.editing.playing()?;
            if let Some((w, _)) = crate::playback::item_picture_size(p, &it, &mut self.media) {
                let a = t.forward(rect, [rect[0], rect[1]]);
                let b = t.forward(rect, [rect[0] + rect[2], rect[1]]);
                per_pixel = ((b[0] - a[0]).hypot(b[1] - a[1])) / w.max(1) as f32;
            }
        }
        Ok(json!({
            "canvas_per_pixel": per_pixel,
            "item": q.item,
            "strokes": paint.strokes.iter().map(|r| r.json(q.points)).collect::<Vec<_>>(),
            "groups": paint.groups.iter().map(|g| g.json(&paint.strokes)).collect::<Vec<_>>(),
            "tools": media::paint::Tool::ALL.map(|t| t.name()),
            "file": file,
            "painting": self.painting.as_ref().filter(|s| s.item == q.item).map_or(0, |s| s.rec.id),
        }))
    }
}
