//! Drawing and changing a mask as a session (docs/compositing-audio-spec.md, step 5,
//! "Drawing is a session"): BeginMaskEdit opens one on an item's matte source (or a new
//! one), UpdateMaskEdit carries each gesture (points added, moved, their handles pulled, an
//! edge dragged, the whole shape moved, turned or scaled, feathers set, a point made smooth
//! or a corner, taken out), CommitMaskEdit makes it all one undo step and CancelMaskEdit
//! drops it. The shell computes no geometry: it sends where the pointer is on the monitor's
//! canvas and the engine works out the shape, plays it (a preview transaction, so the
//! monitor shows the shape as it is drawn without an undo step a move) and draws its points,
//! handles and feather over the monitor (the overlay), so every interface sees the same.
//!
//! Keyframes: with `auto_key` (the keyframe mode), each setting the gesture changed is
//! keyed at the playhead's time in the item's clip; otherwise a setting with keyframes has
//! all of them moved by the change (the whole curve), one without takes the change itself. A point added to a keyframed shape is
//! added to every key at the same place along its edge; one taken out goes from every key.
//!
//! SetMaskEditing shows a source's points and handles on a monitor without a session (the
//! mask tools pointing at it), so the shell can draw the hover and start a session on a
//! press.

use text::{tx, tx_later};
use anyhow::{Result, anyhow, bail, ensure};
use compositor::overlay::Mark;
use media::matte::{MatteSource, MatteStack, Shape, ShapePoint, SourceKind, shapes};
use serde_json::json;
use timeline::{Change, Flicks};

use super::{Controller, v1};
use crate::compositing::ItemComposite;
use crate::matte as M;

/// How near (canvas pixels) a point must be to an edge for add_point to put it in the edge.
pub const EDGE_REACH: f32 = 12.0;

/// A change to a shape's points that every key of its points takes too.
#[derive(Clone, Copy, Debug)]
enum Structure {
    /// A point put in at `index`: into the edge `seg` (the one leaving point `seg`) at `t`
    /// along it, or (None) at the point the live shape has there.
    Insert { index: usize, seg: Option<(usize, f32)> },
    Remove { index: usize },
}

/// A gesture under way: what it started from.
#[derive(Clone, Copy, Debug)]
struct Gesture {
    kind: Gest,
    index: i32,
    /// Where it started: on the placed picture (canvas pixels before the Transform), and
    /// in the shape's shares.
    from_placed: [f32; 2],
    from_local: [f32; 2],
    /// The source as it was.
    base: MatteSource,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum Gest {
    AddPoint,
    MovePoint,
    MoveHandleIn,
    MoveHandleOut,
    DragEdge,
    MoveWhole,
    Rotate,
    Scale,
    Resize,
    Box,
    Feather,
}

/// A mask session.
#[derive(Clone, Debug)]
pub struct MaskEdit {
    pub id: u64,
    pub item: u64,
    pub source: u32,
    pub monitor: v1::MonitorRole,
    /// The source as drawn now (keyed at the session's time).
    live: MatteSource,
    /// The stack and keys as they were at the start (as committed).
    base_stack: MatteStack,
    from_mask: bool,
    base_keys: timeline::keys::Keys,
    /// The item's clip time the session keys at.
    at: Flicks,
    /// Keys written at `at` (auto_key).
    keyed: bool,
    /// A source the session made.
    new: bool,
    structure: Vec<Structure>,
    gesture: Option<Gesture>,
    label: String,
}

/// The settings a session may change, a source's numbers by its keys' names.
fn settings(s: &MatteSource) -> Vec<&'static str> {
    let mut v = vec!["centre", "size", "rotation", "feather_inner", "feather_outer"];
    if s.kind == SourceKind::Rectangle {
        v.push("roundness");
    }
    if s.kind.is_drawn() {
        v.push("points");
    }
    v
}

fn get(s: &MatteSource, name: &str) -> Vec<f64> {
    let f = |x: f32| x as f64;
    match name {
        "centre" => vec![f(s.centre[0]), f(s.centre[1])],
        "size" => vec![f(s.size[0]), f(s.size[1])],
        "rotation" => vec![f(s.rotation)],
        "roundness" => vec![f(s.roundness)],
        "feather_inner" => vec![f(s.inner)],
        "feather_outer" => vec![f(s.outer)],
        "points" => shapes::get(s.shape).map(|sh| M::point_numbers(&sh)).unwrap_or_default(),
        _ => Vec::new(),
    }
}

fn same(a: &[f64], b: &[f64]) -> bool {
    a.len() == b.len() && a.iter().zip(b).all(|(x, y)| (x - y).abs() < 1e-7)
}

/// `v`'s numbers as a shape's points, its smooth flags `like`'s.
fn shape_of(v: &[f64], like: &Shape) -> Shape {
    let points = v
        .chunks(M::POINT_NUMBERS)
        .enumerate()
        .map(|(i, k)| {
            let g = |j: usize| k[j] as f32;
            ShapePoint { at: [g(0), g(1)], h_in: [g(2), g(3)], h_out: [g(4), g(5)], feather: g(6), smooth: like.points.get(i).is_none_or(|p| p.smooth) }
        })
        .collect();
    Shape { points }
}

/// The point at `t` along the bezier from point `a` to point `b`, and the four points of
/// each half (de Casteljau), in shares.
fn split(a: &ShapePoint, b: &ShapePoint, t: f32) -> (ShapePoint, ShapePoint, ShapePoint) {
    let lerp = |p: [f32; 2], q: [f32; 2]| [p[0] + (q[0] - p[0]) * t, p[1] + (q[1] - p[1]) * t];
    let p0 = a.at;
    let p1 = [a.at[0] + a.h_out[0], a.at[1] + a.h_out[1]];
    let p2 = [b.at[0] + b.h_in[0], b.at[1] + b.h_in[1]];
    let p3 = b.at;
    let (q0, q1, q2) = (lerp(p0, p1), lerp(p1, p2), lerp(p2, p3));
    let (r0, r1) = (lerp(q0, q1), lerp(q1, q2));
    let m = lerp(r0, r1);
    let rel = |p: [f32; 2]| [p[0] - m[0], p[1] - m[1]];
    let a2 = ShapePoint { h_out: [q0[0] - p0[0], q0[1] - p0[1]], ..*a };
    let mid = ShapePoint { at: m, h_in: rel(r0), h_out: rel(r1), feather: a.feather + (b.feather - a.feather) * t, smooth: true };
    let b2 = ShapePoint { h_in: [q2[0] - p3[0], q2[1] - p3[1]], ..*b };
    (a2, mid, b2)
}

/// `shape` with `s` done to it (`live` giving a point put in at no edge).
fn restructure(shape: &Shape, s: Structure, live: Option<&Shape>) -> Shape {
    let mut pts = shape.points.clone();
    match s {
        Structure::Insert { index, seg: Some((k, t)) } if k < pts.len() && pts.len() >= 2 => {
            let n = pts.len();
            let (a, m, b) = split(&pts[k], &pts[(k + 1) % n], t);
            pts[k] = a;
            pts[(k + 1) % n] = b;
            pts.insert(index.min(pts.len()), m);
        }
        Structure::Insert { index, .. } => {
            let p = live.and_then(|l| l.points.get(index).copied()).unwrap_or_default();
            pts.insert(index.min(pts.len()), p);
        }
        Structure::Remove { index } if index < pts.len() => {
            pts.remove(index);
        }
        Structure::Remove { .. } => {}
    }
    Shape { points: pts }
}

impl MaskEdit {
    /// The changes it makes to the item: its stack's property (and its one mask cleared if
    /// the stack started from it) and its keys'.
    fn changes(&self, item_composite: Option<ItemComposite>) -> Vec<Change> {
        let id = self.source;
        let mut keys = self.base_keys.clone();
        let mut stat = if self.new { self.live } else { self.base_stack.get(id).copied().unwrap_or(self.live) };
        // Points put in or taken out: in the shape as kept and in every key of it.
        if !self.structure.is_empty() && stat.kind.is_drawn() && !self.new {
            let live_shape = shapes::get(self.live.shape);
            if let Some(mut sh) = shapes::get(stat.shape).map(|s| s.as_ref().clone()) {
                for s in &self.structure {
                    sh = restructure(&sh, *s, live_shape.as_deref());
                }
                stat.shape = shapes::put(sh);
            }
            if let Some(c) = keys.get_mut(&format!("matte.{id}.points")) {
                for k in &mut c.keys {
                    let mut sh = shape_of(&k.value, &Shape::default());
                    for s in &self.structure {
                        sh = restructure(&sh, *s, live_shape.as_deref());
                    }
                    k.value = M::point_numbers(&sh);
                    k.slope_in.clear();
                    k.slope_out.clear();
                }
            }
        }
        let set = |s: &mut MatteSource, name: &str, v: &[f64]| {
            let mut one = MatteStack::from_slice(&[*s]);
            if name == "points" {
                if let Some(like) = shapes::get(self.live.shape) {
                    s.shape = shapes::put(shape_of(v, &like));
                }
                return;
            }
            M::key(&mut one, &format!("{}.{name}", s.id), v);
            *s = *one.get(s.id).unwrap_or(s);
        };
        for name in settings(&self.live) {
            let lv = get(&self.live, name);
            let key = format!("matte.{id}.{name}");
            match keys.get_mut(&key).filter(|c| !c.keys.is_empty() && !self.new) {
                Some(c) => {
                    let cv = c.value_at(self.at).unwrap_or_default();
                    if same(&cv, &lv) {
                        continue;
                    }
                    if self.keyed {
                        c.set(self.at, lv);
                    } else if cv.len() == lv.len() {
                        for k in &mut c.keys {
                            for (x, (a, b)) in k.value.iter_mut().zip(lv.iter().zip(&cv)) {
                                *x += a - b;
                            }
                        }
                    }
                }
                None => {
                    let bv = get(&stat, name);
                    if same(&bv, &lv) {
                        continue;
                    }
                    if self.keyed && !self.new {
                        let mut c = timeline::keys::Curve::default();
                        c.set(self.at, lv);
                        keys.insert(key, c);
                    } else {
                        set(&mut stat, name, &lv);
                    }
                }
            }
        }
        // Smooth or corner is not keyed: as drawn.
        if stat.kind.is_drawn()
            && let (Some(kept), Some(live)) = (shapes::get(stat.shape), shapes::get(self.live.shape))
            && kept.points.len() == live.points.len()
        {
            let mut sh = kept.as_ref().clone();
            for (p, l) in sh.points.iter_mut().zip(&live.points) {
                p.smooth = l.smooth;
            }
            stat.shape = shapes::put(sh);
        }
        let mut list: Vec<MatteSource> = self.base_stack.sources().copied().collect();
        // A drawn shape of fewer than 3 points is not a shape yet: left out until it is.
        let whole = !stat.kind.is_drawn() || shapes::get(stat.shape).is_some_and(|s| s.points.len() >= 3);
        match list.iter().position(|s| s.id == id) {
            Some(i) if whole => list[i] = stat,
            Some(i) => {
                list.remove(i);
            }
            None if whole => list.push(stat),
            None => {}
        }
        let st = MatteStack::from_slice(&list);
        let mut out = vec![Change::SetProp { target: self.item, key: M::MATTE.into(), value: M::to_value(&st) }];
        if self.from_mask
            && let Some(ic) = item_composite
            && !ic.mask.is_none()
        {
            let without = ItemComposite { mask: Default::default(), stack: Default::default(), ..ic };
            out.push(Change::SetProp { target: self.item, key: timeline::clip::COMPOSITE.into(), value: without.to_value() });
        }
        if keys != self.base_keys {
            out.push(Change::SetProp { target: self.item, key: timeline::keys::KEYS.into(), value: timeline::keys::to_value(&keys) });
        }
        out
    }
}

/// The shown mask, as Controller::shown_mask finds it.
struct Shown {
    item: u64,
    source: u32,
    s: MatteSource,
    rect: [f32; 4],
    transform: media::composite::Transform,
    at: Flicks,
    follow: Option<[f64; 9]>,
}

/// Source `s`'s edge on the picture placed at `rect` (before the Transform): a drawn
/// shape's outline, a rectangle's or ellipse's sampled round it.
fn shape_ring(s: &MatteSource, rect: [f32; 4]) -> Vec<[f32; 2]> {
    let (origin, size) = ([rect[0], rect[1]], [rect[2], rect[3]]);
    if s.kind.is_drawn() {
        return shapes::get(s.shape).map(|sh| media::matte::outline_of(s, &sh, origin, size).points).unwrap_or_default();
    }
    let unit = MatteSource { size: [1.0, 1.0], ..*s };
    (0..96)
        .map(|i| {
            let a = i as f32 / 96.0 * std::f32::consts::TAU;
            let v = if s.kind == SourceKind::Ellipse {
                [0.5 * a.cos(), 0.5 * a.sin()]
            } else {
                // Round the rectangle's edge, side by side.
                let (c, sn) = (a.cos(), a.sin());
                let k = 0.5 / c.abs().max(sn.abs());
                [c * k, sn * k]
            };
            unit.place([v[0] * s.size[0], v[1] * s.size[1]], origin, size)
        })
        .collect()
}

/// How far `p` is from `ring`'s edge, and whether it is inside it.
fn ring_distance(ring: &[[f32; 2]], p: [f32; 2]) -> (f32, bool) {
    let n = ring.len();
    let mut best = f32::MAX;
    let mut winding = 0i32;
    for k in 0..n {
        let (a, b) = (ring[k], ring[(k + 1) % n]);
        best = best.min(media::matte::segment_distance(a, b, p).0);
        let cross = (b[0] - a[0]) * (p[1] - a[1]) - (p[0] - a[0]) * (b[1] - a[1]);
        if a[1] <= p[1] {
            if b[1] > p[1] && cross > 0.0 {
                winding += 1;
            }
        } else if b[1] <= p[1] && cross < 0.0 {
            winding -= 1;
        }
    }
    (best, winding != 0)
}

/// Point `p` on the picture placed at `rect` (canvas pixels) moved as a followed track has
/// moved the picture (`m` on its shares; None: as it is).
fn refollow(m: Option<&[f64; 9]>, rect: [f32; 4], p: [f32; 2]) -> [f32; 2] {
    let Some(m) = m else { return p };
    let q = M::through(m, [(p[0] - rect[0]) / rect[2], (p[1] - rect[1]) / rect[3]]);
    [rect[0] + q[0] * rect[2], rect[1] + q[1] * rect[3]]
}

/// refollow taken back: where `p` was before the track moved the picture.
fn unfollow(m: Option<&[f64; 9]>, rect: [f32; 4], p: [f32; 2]) -> [f32; 2] {
    match m {
        Some(m) => refollow(Some(&M::undo(m)), rect, p),
        None => p,
    }
}

/// `p` (on the placed picture, canvas pixels) in source `s`'s shares (from its center,
/// before its size and rotation), the picture placed at `rect`.
fn local(s: &MatteSource, rect: [f32; 4], p: [f32; 2]) -> [f32; 2] {
    let w0 = [p[0] - rect[0] - s.centre[0] * rect[2], p[1] - rect[1] - s.centre[1] * rect[3]];
    let (sn, cs) = s.rotation.to_radians().sin_cos();
    let w = [cs * w0[0] + sn * w0[1], -sn * w0[0] + cs * w0[1]];
    let d = |a: f32| if a.abs() < 1e-6 { 1e-6 } else { a };
    [w[0] / d(s.size[0] * rect[2]), w[1] / d(s.size[1] * rect[3])]
}

impl Controller {
    /// Item `item`'s placed rectangle, its Transform at the monitor's frame (keyed), the
    /// time in its clip there, and how source `source` is moved there by the track it
    /// follows (a homography on the picture's shares; None: it follows none); for monitor
    /// `role`'s canvas.
    pub(super) fn mask_frame(&mut self, item: u64, role: v1::MonitorRole, source: u32) -> Result<([f32; 4], media::composite::Transform, Flicks, Option<[f64; 9]>)> {
        let canvas = if role == self.active { self.session.as_ref() } else { self.parked.session.as_ref() }.map(|s| (s.canvas, s.transport.frame(), s.rate));
        let Some((canvas, frame, rate)) = canvas else { bail!(tx!("nothing is playing on that monitor")) };
        let rect = self.item_placed(item, canvas).ok_or_else(|| anyhow!(tx!("item {item} isn't playing on that monitor")))?;
        let p = self.editing.playing()?;
        let (_, it) = p.item(item)?;
        let f = timeline::time::frame_flicks(rate.num as i64, rate.den as i64).ok_or_else(|| anyhow!(tx!("no frame rate")))?;
        let t = frame * f;
        let src = it.source_at(t.clamp(it.start, it.start + it.dur - 1));
        let keys = timeline::keys::of(&it.props);
        let mut c = ItemComposite::of(&it.props).keyed(&keys, src);
        let it = it.clone();
        // Its clip's own Transform under its own, as it plays.
        if let Some(u) = self.clip_under(item, canvas) {
            c.transform = u.over(c.transform);
        }
        let p = self.editing.playing()?;
        let fo = crate::playback::item_follow(p, &it, [rect[2], rect[3]], &mut self.media);
        let m = fo.as_ref().and_then(|f| f.matrix(source, src));
        // A stabilized picture: where it is shown, so what is drawn on it lands there.
        let strength = crate::stabilize::Settings::of(&it.props).map_or(1.0, |s| s.strength);
        let tr = fo.as_ref().map_or(c.transform, |f| f.stabilized(c.transform, src, &keys, strength, (rect[0] + rect[2] / 2.0, rect[1] + rect[3] / 2.0)));
        Ok((rect, tr, src, m))
    }

    /// BeginMaskEdit: a session on item `item`'s source (0: a new one of `kind`).
    pub(super) fn begin_mask_edit(&mut self, x: &v1::BeginMaskEdit) -> Result<(u64, String)> {
        ensure!(self.mask_edit.is_none(), tx!("a mask is being edited already: commit or cancel it first"));
        let role = self.role(x.monitor);
        let (base_stack, from_mask) = self.stack_of(x.item)?;
        let (_, _, at, _) = self.mask_frame(x.item, role, x.source)?;
        let p = self.editing.playing()?;
        let (_, it) = p.item(x.item)?;
        let base_keys = timeline::keys::of(&it.props);
        let (live, new) = if x.source == 0 {
            ensure!(base_stack.len() < media::matte::MAX_SOURCES, tx!("a matte stack has at most {most} sources", most = media::matte::MAX_SOURCES));
            let kind = match x.kind.as_str() {
                "" | "spline" => SourceKind::Spline,
                "polygon" => SourceKind::Polygon,
                "rectangle" => SourceKind::Rectangle,
                "ellipse" => SourceKind::Ellipse,
                k => bail!(tx!("a mask drawn is a spline, polygon, rectangle or ellipse, not {k:?}")),
            };
            let id = M::next_id(&base_stack);
            let mut s = MatteSource { id, kind, ..MatteSource::default() };
            if kind.is_drawn() {
                s.size = [1.0, 1.0];
                s.shape = shapes::put(Shape::default());
            }
            (s, true)
        } else {
            let s = *base_stack.get(x.source).ok_or_else(|| anyhow!(tx!("item {item} has no matte source {source}", item = x.item, source = x.source)))?;
            ensure!(s.kind.is_shape(), if s.kind.is_image() { tx!("matte source {source} is a made matte (clicked with SegmentAt): it has no shape to draw", source = x.source) } else { tx!("matte source {source} is a track matte: it has no shape to draw", source = x.source) });
            // As it is at the playhead: its keys there.
            let mut one = base_stack;
            for (name, c) in &base_keys {
                if let Some(rest) = name.strip_prefix("matte.")
                    && rest.split('.').next() == Some(&x.source.to_string())
                    && let Some(v) = c.value_at(at)
                {
                    M::key(&mut one, rest, &v);
                }
            }
            (*one.get(x.source).unwrap_or(&s), false)
        };
        self.edits_made += 1;
        let id = self.edits_made;
        let label = crate::editing::step_name(&x.label, if new { tx_later!("Draw mask") } else { tx_later!("Edit mask") });
        let begin = v1::BeginTransaction { label: label.clone(), preview: true };
        self.command(v1::Command { id: 0, transaction: 0, kind: Some(v1::command::Kind::Begin(begin)) })?;
        self.mask_edit = Some(MaskEdit {
            id,
            item: x.item,
            source: live.id,
            monitor: role,
            live,
            base_stack,
            from_mask,
            base_keys,
            at,
            keyed: !new && x.auto_key,
            new,
            structure: Vec::new(),
            gesture: None,
            label,
        });
        self.mask_shown = Some((role, x.item, live.id));
        self.send_overlay(role);
        let mut r = self.mask_reply()?;
        r["drawn"] = self.mask_drawn(role);
        Ok((id, r.to_string()))
    }

    /// The session's reply: its id, the source as drawn now.
    fn mask_reply(&self) -> Result<serde_json::Value> {
        let e = self.mask_edit.as_ref().ok_or_else(|| anyhow!(tx!("no mask is being edited")))?;
        let mut src = M::source_json(&e.live);
        if e.live.kind.is_drawn() {
            src["points"] = shapes::get(e.live.shape).map_or(json!([]), |s| M::shape_json(&s));
        }
        Ok(json!({"edit": e.id, "item": e.item, "source": src, "keyed": e.keyed, "at": e.at}))
    }

    /// UpdateMaskEdit: one gesture's step.
    pub(super) fn update_mask_edit(&mut self, x: &v1::UpdateMaskEdit) -> Result<(u64, String)> {
        let e = self.mask_edit.clone().ok_or_else(|| anyhow!(tx!("no mask is being edited")))?;
        ensure!(x.edit == 0 || x.edit == e.id, tx!("mask edit {edit} is not the one under way ({id})", edit = x.edit, id = e.id));
        let (rect, transform, _, follow) = self.mask_frame(e.item, e.monitor, e.source)?;
        // Where the pointer is on the picture, and (following a track) where that was as drawn.
        let placed = unfollow(follow.as_ref(), rect, transform.mapping(rect).placed([x.x as f32, x.y as f32]));
        let mut e = e;
        let mut s = e.live;
        let shape = shapes::get(s.shape).map(|s| s.as_ref().clone()).unwrap_or_default();
        let n = shape.points.len();
        let index = x.index;
        let point = |i: i32| -> Result<usize> {
            ensure!(i >= 0 && (i as usize) < n, tx!("the shape has no point {i} (it has {n})"));
            Ok(i as usize)
        };
        let kind = match x.gesture.as_str() {
            "add_point" => Some(Gest::AddPoint),
            "move_point" => Some(Gest::MovePoint),
            "move_handle" if x.which == "in" => Some(Gest::MoveHandleIn),
            "move_handle" => Some(Gest::MoveHandleOut),
            "drag_edge" => Some(Gest::DragEdge),
            "move_whole" => Some(Gest::MoveWhole),
            "rotate" => Some(Gest::Rotate),
            "scale" => Some(Gest::Scale),
            "resize" => Some(Gest::Resize),
            "box" => Some(Gest::Box),
            "feather" => Some(Gest::Feather),
            _ => None,
        };
        let mut added = -1i64;
        if let Some(kind) = kind {
            let restart = x.begin || e.gesture.is_none_or(|g| g.kind != kind || g.index != index);
            if restart {
                e.gesture = Some(Gesture { kind, index, from_placed: placed, from_local: local(&s, rect, placed), base: s });
            }
            let g = e.gesture.expect("set above");
            let b = g.base;
            let here = local(&b, rect, placed);
            let d = [here[0] - g.from_local[0], here[1] - g.from_local[1]];
            let base_shape = shapes::get(b.shape).map(|s| s.as_ref().clone()).unwrap_or_default();
            let mut sh = base_shape.clone();
            match kind {
                Gest::AddPoint => {
                    ensure!(s.kind.is_drawn(), tx!("only a spline or polygon has points to add"));
                    if !restart {
                        // Held after adding: pulls the new point's handles out (the pen).
                        let i = (g.index.max(0) as usize).min(n.saturating_sub(1));
                        if n > 0 && s.kind == SourceKind::Spline {
                            let p = &mut sh.points[i];
                            let pull = [here[0] - p.at[0], here[1] - p.at[1]];
                            p.h_out = pull;
                            p.h_in = [-pull[0], -pull[1]];
                            p.smooth = true;
                        }
                    } else {
                        // In an edge if near one, else after the last point (drawing on).
                        let near = (n >= 3).then(|| nearest_edge(&s, &shape, rect, transform, follow.as_ref(), [x.x as f32, x.y as f32])).flatten();
                        let at = match near {
                            Some((k, t, dist)) if dist <= EDGE_REACH => {
                                let i = k + 1;
                                sh = restructure(&shape, Structure::Insert { index: i, seg: Some((k, t)) }, None);
                                e.structure.push(Structure::Insert { index: i, seg: Some((k, t)) });
                                i
                            }
                            _ => {
                                ensure!(n < media::matte::MAX_POINTS, tx!("a shape has at most {most} points", most = media::matte::MAX_POINTS));
                                sh.points.push(ShapePoint { at: here, smooth: s.kind == SourceKind::Spline, ..ShapePoint::default() });
                                e.structure.push(Structure::Insert { index: n, seg: None });
                                n
                            }
                        };
                        added = at as i64;
                        e.gesture = Some(Gesture { index: at as i32, base: MatteSource { shape: shapes::put(sh.clone()), ..b }, ..g });
                    }
                    s.shape = shapes::put(sh);
                }
                Gest::MovePoint => {
                    let i = point(index)?;
                    let p = &mut sh.points[i];
                    p.at = [base_shape.points[i].at[0] + d[0], base_shape.points[i].at[1] + d[1]];
                    s.shape = shapes::put(sh);
                }
                Gest::MoveHandleIn | Gest::MoveHandleOut => {
                    ensure!(s.kind == SourceKind::Spline, tx!("only a spline's points have handles"));
                    let i = point(index)?;
                    let bp = base_shape.points[i];
                    let p = &mut sh.points[i];
                    let (mine, other) = if kind == Gest::MoveHandleIn { (bp.h_in, bp.h_out) } else { (bp.h_out, bp.h_in) };
                    let moved = [mine[0] + d[0], mine[1] + d[1]];
                    let len = (moved[0] * moved[0] + moved[1] * moved[1]).sqrt();
                    let olen = (other[0] * other[0] + other[1] * other[1]).sqrt();
                    // A smooth point keeps its handles in line, the other its own length.
                    let mirrored = if bp.smooth && len > 1e-9 { [-moved[0] / len * olen, -moved[1] / len * olen] } else { other };
                    if kind == Gest::MoveHandleIn {
                        p.h_in = moved;
                        p.h_out = mirrored;
                    } else {
                        p.h_out = moved;
                        p.h_in = mirrored;
                    }
                    s.shape = shapes::put(sh);
                }
                Gest::DragEdge => {
                    ensure!(s.kind.is_drawn() && n >= 2, tx!("only a spline or polygon has edges to drag"));
                    let k = point(index)?;
                    for i in [k, (k + 1) % n] {
                        sh.points[i].at = [base_shape.points[i].at[0] + d[0], base_shape.points[i].at[1] + d[1]];
                    }
                    s.shape = shapes::put(sh);
                }
                Gest::MoveWhole => {
                    s.centre = [b.centre[0] + (placed[0] - g.from_placed[0]) / rect[2], b.centre[1] + (placed[1] - g.from_placed[1]) / rect[3]];
                }
                Gest::Rotate => {
                    let c = [rect[0] + b.centre[0] * rect[2], rect[1] + b.centre[1] * rect[3]];
                    let a0 = (g.from_placed[1] - c[1]).atan2(g.from_placed[0] - c[0]);
                    let a1 = (placed[1] - c[1]).atan2(placed[0] - c[0]);
                    s.rotation = (b.rotation + (a1 - a0).to_degrees()).clamp(-3600.0, 3600.0);
                }
                Gest::Scale => {
                    let c = [rect[0] + b.centre[0] * rect[2], rect[1] + b.centre[1] * rect[3]];
                    let r0 = ((g.from_placed[0] - c[0]).powi(2) + (g.from_placed[1] - c[1]).powi(2)).sqrt().max(1e-3);
                    let r1 = ((placed[0] - c[0]).powi(2) + (placed[1] - c[1]).powi(2)).sqrt();
                    let k = r1 / r0;
                    s.size = [(b.size[0] * k).clamp(0.0, 10.0), (b.size[1] * k).clamp(0.0, 10.0)];
                }
                Gest::Box => {
                    ensure!(!s.kind.is_drawn(), tx!("a spline or polygon is drawn point by point, not as a box"));
                    // From where the press was to the pointer: its center between, its sides
                    // along its own axes.
                    s.centre = [((g.from_placed[0] + placed[0]) / 2.0 - rect[0]) / rect[2], ((g.from_placed[1] + placed[1]) / 2.0 - rect[1]) / rect[3]];
                    let d0 = [placed[0] - g.from_placed[0], placed[1] - g.from_placed[1]];
                    let (sn, cs) = b.rotation.to_radians().sin_cos();
                    let w = [cs * d0[0] + sn * d0[1], -sn * d0[0] + cs * d0[1]];
                    s.size = [(w[0].abs() / rect[2]).clamp(0.0, 10.0), (w[1].abs() / rect[3]).clamp(0.0, 10.0)];
                }
                Gest::Feather => {
                    // The pointer's distance from the edge: outside, the outer feather; inside,
                    // the inner; on a point (index), that point's own, what it adds to both.
                    let ring = shape_ring(&b, rect);
                    if index >= 0 && s.kind.is_drawn() {
                        let i = point(index)?;
                        let pt = s.place(base_shape.points[i].at, [rect[0], rect[1]], [rect[2], rect[3]]);
                        let d = ((placed[0] - pt[0]).powi(2) + (placed[1] - pt[1]).powi(2)).sqrt();
                        sh.points[i].feather = (2.0 * d - (b.inner + b.outer)).clamp(-1000.0, 1000.0);
                        s.shape = shapes::put(sh);
                    } else if ring.len() >= 3 {
                        let (d, inside) = ring_distance(&ring, placed);
                        if inside {
                            s.inner = d.clamp(0.0, 1000.0);
                        } else {
                            s.outer = d.clamp(0.0, 1000.0);
                        }
                    }
                }
                Gest::Resize => {
                    ensure!(!s.kind.is_drawn(), tx!("a spline or polygon is scaled, not resized"));
                    // Its corner under the pointer: twice the pointer's offset on its own axes.
                    let w = [here[0] * b.size[0] * rect[2], here[1] * b.size[1] * rect[3]];
                    s.size = [(2.0 * w[0].abs() / rect[2]).clamp(0.0, 10.0), (2.0 * w[1].abs() / rect[3]).clamp(0.0, 10.0)];
                }
            }
        } else {
            match x.gesture.as_str() {
                "set_feather" if index >= 0 => {
                    ensure!(s.kind.is_drawn(), tx!("only a spline's or polygon's points have feathers of their own"));
                    let mut sh = shape.clone();
                    sh.points[point(index)?].feather = (x.value as f32).clamp(-1000.0, 1000.0);
                    s.shape = shapes::put(sh);
                }
                "set_feather" => {
                    let v = (x.value as f32).clamp(0.0, 1000.0);
                    match x.which.as_str() {
                        "inner" => s.inner = v,
                        "outer" => s.outer = v,
                        _ => s = MatteSource { inner: v / 2.0, outer: v / 2.0, ..s },
                    }
                }
                "roundness" => {
                    ensure!(s.kind == SourceKind::Rectangle, tx!("only a rectangle's corners round"));
                    s.roundness = (x.value as f32).clamp(0.0, 10000.0);
                }
                "toggle_smooth" => {
                    ensure!(s.kind == SourceKind::Spline, tx!("only a spline's points are smooth or corners"));
                    let mut sh = shape.clone();
                    let i = point(index)?;
                    let p = &mut sh.points[i];
                    p.smooth = !p.smooth;
                    if p.smooth {
                        // Made smooth: its handles put in line, along their mean direction.
                        let len = |v: [f32; 2]| (v[0] * v[0] + v[1] * v[1]).sqrt();
                        let (li, lo) = (len(p.h_in), len(p.h_out));
                        let dir = [p.h_out[0] - p.h_in[0], p.h_out[1] - p.h_in[1]];
                        let ld = len(dir);
                        if ld > 1e-9 {
                            p.h_out = [dir[0] / ld * lo, dir[1] / ld * lo];
                            p.h_in = [-dir[0] / ld * li, -dir[1] / ld * li];
                        }
                    }
                    s.shape = shapes::put(sh);
                }
                "remove_point" => {
                    ensure!(s.kind.is_drawn(), tx!("only a spline or polygon has points to take out"));
                    let i = point(index)?;
                    ensure!(n > 3 || e.new, tx!("a shape keeps 3 points at least"));
                    let mut sh = shape.clone();
                    sh.points.remove(i);
                    e.structure.push(Structure::Remove { index: i });
                    s.shape = shapes::put(sh);
                }
                g => bail!(
                    tx!("no mask gesture {g:?}: add_point, move_point, move_handle (which in or out), drag_edge, move_whole, rotate, scale, resize, set_feather, roundness, toggle_smooth, remove_point")),
            }
            e.gesture = None;
        }
        e.live = s;
        // The preview made again from the start with everything so far.
        let ic = self.editing.playing().ok().and_then(|p| p.item(e.item).ok()).map(|(_, it)| ItemComposite::of(&it.props));
        let changes = e.changes(ic);
        self.command(v1::Command { id: 0, transaction: 0, kind: Some(v1::command::Kind::Abort(v1::AbortTransaction { reopen: true })) })?;
        let apply = v1::ApplyChanges { label: e.label.clone(), changes_json: serde_json::to_string(&changes)? };
        self.command(v1::Command { id: 0, transaction: 0, kind: Some(v1::command::Kind::ApplyChanges(apply)) })?;
        let role = e.monitor;
        self.mask_edit = Some(e);
        self.send_overlay(role);
        let mut r = self.mask_reply()?;
        r["index"] = json!(added);
        r["drawn"] = self.mask_drawn(role);
        Ok((0, r.to_string()))
    }

    /// CommitMaskEdit: the session one undo step.
    pub(super) fn commit_mask_edit(&mut self, x: &v1::CommitMaskEdit) -> Result<(u64, String)> {
        let e = self.mask_edit.clone().ok_or_else(|| anyhow!(tx!("no mask is being edited")))?;
        ensure!(x.edit == 0 || x.edit == e.id, tx!("mask edit {edit} is not the one under way ({id})", edit = x.edit, id = e.id));
        if e.live.kind.is_drawn() && shapes::get(e.live.shape).is_none_or(|s| s.points.len() < 3) {
            bail!(tx!("a shape has 3 points at least: add more, or cancel"));
        }
        let r = self.mask_reply()?;
        self.mask_edit = None;
        self.command(v1::Command { id: 0, transaction: 0, kind: Some(v1::command::Kind::Commit(v1::CommitTransaction {})) })?;
        self.send_overlay(e.monitor);
        let drawn = self.mask_drawn(e.monitor);
        Ok((e.source as u64, json!({"committed": true, "source": r["source"], "label": e.label, "drawn": drawn}).to_string()))
    }

    /// CancelMaskEdit: dropped, nothing changed.
    pub(super) fn cancel_mask_edit(&mut self) -> Result<(u64, String)> {
        let Some(e) = self.mask_edit.take() else { return Ok((0, json!({"cancelled": false}).to_string())) };
        self.command(v1::Command { id: 0, transaction: 0, kind: Some(v1::command::Kind::Abort(v1::AbortTransaction { reopen: false })) })?;
        if e.new {
            self.mask_shown = None;
        }
        self.send_overlay(e.monitor);
        Ok((0, json!({"cancelled": true}).to_string()))
    }

    /// SetMaskEditing: a source's points shown on a monitor (item 0: none).
    pub(super) fn set_mask_editing(&mut self, x: &v1::SetMaskEditing) -> Result<(u64, String)> {
        let role = self.role(x.monitor);
        let old = self.mask_shown.map(|m| m.0);
        if x.item == 0 {
            self.mask_shown = None;
        } else {
            let (st, _) = self.stack_of(x.item)?;
            ensure!(st.get(x.source).is_some_and(|s| s.kind.on_picture() || s.kind == SourceKind::Key), tx!("item {item} has no shape, automatic mask or key {source}", item = x.item, source = x.source));
            self.mask_shown = Some((role, x.item, x.source));
        }
        self.mask_onion = x.onion;
        for r in old.into_iter().chain([role]) {
            self.send_overlay(r);
        }
        Ok((0, json!({"drawn": self.mask_drawn(role)}).to_string()))
    }

    /// The marks of the mask shown on monitor `role`: its outline, its feather's edges,
    /// its points and a spline's handles, as the session has it (or as it plays).
    /// The mask shown on monitor `role`: the source as it is drawn there now (the
    /// session's, else as it plays at the playhead), and where (the placed rectangle,
    /// the item's Transform, the clip time, the track it follows' move).
    fn shown_mask(&mut self, role: v1::MonitorRole) -> Option<Shown> {
        let (r, item, source) = self.mask_shown?;
        if r != role {
            return None;
        }
        let (rect, transform, at, follow) = self.mask_frame(item, role, source).ok()?;
        let s = match self.mask_edit.as_ref().filter(|e| e.item == item && e.source == source) {
            Some(e) => e.live,
            None => {
                let p = self.editing.playing().ok()?;
                let (_, it) = p.item(item).ok()?;
                let mut st = M::of(&it.props);
                if st.is_empty() {
                    st = ItemComposite::of(&it.props).matte_stack();
                }
                let keys = timeline::keys::of(&it.props);
                for (name, c) in &keys {
                    if let Some(rest) = name.strip_prefix("matte.")
                        && let Some(v) = c.value_at(at)
                    {
                        M::key(&mut st, rest, &v);
                    }
                }
                match st.get(source) {
                    Some(s) => *s,
                    None => {
                        self.mask_shown = None;
                        return None;
                    }
                }
            }
        };
        Some(Shown { item, source, s, rect, transform, at, follow })
    }

    /// Where the shown mask is on monitor `role`'s canvas, for an interface to find what
    /// the pointer is over: {"item", "source", "kind", "centre", "points" (each point),
    /// "in" and "out" (each handle's end, null for none), "smooth", "edges" (each edge, a
    /// polyline from its point to the next), "corners" (a rectangle's or ellipse's box),
    /// "outline" (the whole edge, closed)}; null with none shown.
    pub(super) fn mask_drawn(&mut self, role: v1::MonitorRole) -> serde_json::Value {
        let Some(sh) = self.shown_mask(role) else { return serde_json::Value::Null };
        if sh.s.kind.is_image() || sh.s.kind == SourceKind::Key {
            // An automatic mask (or a frozen one, or a key): the file frame shown, its clicks there on
            // the canvas, and where the picture's corners are (for a click's place in it).
            let (frame, clicks) = self.clicks_shown(&sh);
            let to_canvas = |p: [f32; 2]| sh.transform.forward(sh.rect, p);
            let at = |x: f64, y: f64| to_canvas([sh.rect[0] + x as f32 * sh.rect[2], sh.rect[1] + y as f32 * sh.rect[3]]);
            let shown: Vec<serde_json::Value> = clicks.iter().map(|c| json!([at(c[0], c[1])[0], at(c[0], c[1])[1], c[2]])).collect();
            return json!({"item": sh.item, "source": sh.source, "kind": sh.s.kind.name(), "frame": frame, "clicks": shown,
                          "picture": [at(0.0, 0.0), at(1.0, 0.0), at(0.0, 1.0)], "keyed": false});
        }
        let Shown { item, source, s, rect, transform, follow, .. } = sh;
        let to_canvas = |p: [f32; 2]| transform.forward(rect, refollow(follow.as_ref(), rect, p));
        let origin = [rect[0], rect[1]];
        let size = [rect[2], rect[3]];
        let c = to_canvas([origin[0] + s.centre[0] * size[0], origin[1] + s.centre[1] * size[1]]);
        let ring: Vec<[f32; 2]> = shape_ring(&s, rect).into_iter().map(to_canvas).collect();
        let keyed = self
            .editing
            .playing()
            .ok()
            .and_then(|p| p.item(item).ok().map(|(_, it)| timeline::keys::of(&it.props)))
            .is_some_and(|k| k.iter().any(|(n, c)| n.starts_with(&format!("matte.{source}.")) && !c.keys.is_empty()));
        let mut j = json!({"item": item, "source": source, "kind": s.kind.name(), "centre": c, "outline": ring, "keyed": keyed});
        if s.kind.is_drawn() {
            let shape = shapes::get(s.shape).map(|x| x.as_ref().clone()).unwrap_or_default();
            let n = shape.points.len();
            let at = |v: [f32; 2]| to_canvas(s.place(v, origin, size));
            let pts: Vec<[f32; 2]> = shape.points.iter().map(|p| at(p.at)).collect();
            let handle = |p: &ShapePoint, h: [f32; 2]| -> serde_json::Value {
                if s.kind == SourceKind::Spline && h[0].abs() + h[1].abs() > 1e-6 { json!(at([p.at[0] + h[0], p.at[1] + h[1]])) } else { serde_json::Value::Null }
            };
            let edges: Vec<Vec<[f32; 2]>> = (0..n)
                .map(|k| {
                    let (a, b) = (&shape.points[k], &shape.points[(k + 1) % n]);
                    (0..=16)
                        .map(|j| {
                            let u = j as f32 / 16.0;
                            let (p0, p3) = (a.at, b.at);
                            let (p1, p2) = if s.kind == SourceKind::Polygon { (p0, p3) } else { ([a.at[0] + a.h_out[0], a.at[1] + a.h_out[1]], [b.at[0] + b.h_in[0], b.at[1] + b.h_in[1]]) };
                            let v = 1.0 - u;
                            let w = [v * v * v, 3.0 * v * v * u, 3.0 * v * u * u, u * u * u];
                            at([w[0] * p0[0] + w[1] * p1[0] + w[2] * p2[0] + w[3] * p3[0], w[0] * p0[1] + w[1] * p1[1] + w[2] * p2[1] + w[3] * p3[1]])
                        })
                        .collect()
                })
                .collect();
            j["points"] = json!(pts);
            j["in"] = json!(shape.points.iter().map(|p| handle(p, p.h_in)).collect::<Vec<_>>());
            j["out"] = json!(shape.points.iter().map(|p| handle(p, p.h_out)).collect::<Vec<_>>());
            j["smooth"] = json!(shape.points.iter().map(|p| p.smooth).collect::<Vec<_>>());
            j["edges"] = json!(edges);
        } else {
            let unit = MatteSource { size: [1.0, 1.0], ..s };
            let corners: Vec<[f32; 2]> = [[-0.5, -0.5], [0.5, -0.5], [0.5, 0.5], [-0.5, 0.5]].iter().map(|v| to_canvas(unit.place([v[0] * s.size[0], v[1] * s.size[1]], origin, size))).collect();
            j["corners"] = json!(corners);
        }
        j
    }

    /// An automatic mask shown: the clip file's frame on the monitor, and its clicks there
    /// (shares of the picture, 1 on the object or 0 not).
    fn clicks_shown(&mut self, sh: &Shown) -> (i64, Vec<[f64; 3]>) {
        let Ok(p) = self.editing.playing() else { return (-1, Vec::new()) };
        let Ok((_, it)) = p.item(sh.item) else { return (-1, Vec::new()) };
        let it = it.clone();
        let p = self.editing.playing().expect("playing");
        let frame = crate::playback::item_file_frame(p, &it, sh.at, &mut self.media).unwrap_or(-1);
        let clicks = crate::automask::of(&it.props).get(&sh.source).and_then(|e| e.prompt(frame).map(|q| q.clicks.clone())).unwrap_or_default();
        (frame, clicks)
    }

    pub(super) fn mask_marks(&mut self, role: v1::MonitorRole) -> Vec<Mark> {
        let Some(sh) = self.shown_mask(role) else { return Vec::new() };
        if sh.s.kind.is_image() || sh.s.kind == SourceKind::Key {
            // Its clicks on this frame: green on the object, orange not (a key has none).
            let (_, clicks) = self.clicks_shown(&sh);
            let mut out = Vec::new();
            for c in clicks {
                let at = sh.transform.forward(sh.rect, [sh.rect[0] + c[0] as f32 * sh.rect[2], sh.rect[1] + c[1] as f32 * sh.rect[3]]);
                out.push(Mark::square(at, 12.0, [0.0, 0.0, 0.0, 0.8]));
                out.push(Mark::square(at, 8.0, if c[2] > 0.5 { [0.18, 0.75, 0.44, 1.0] } else { [0.96, 0.58, 0.2, 1.0] }));
            }
            return out;
        }
        let Shown { item, source, s, rect, transform, at, follow } = sh;
        let span = self.item_frames(item);
        let to_canvas = |p: [f32; 2]| transform.forward(rect, refollow(follow.as_ref(), rect, p));
        let mut out: Vec<Mark> = Vec::new();
        // Onion skin: its outline at its keys either side of here, dimmed.
        if self.mask_onion
            && let Ok(p) = self.editing.playing()
            && let Ok((_, it)) = p.item(item)
        {
            let keys = timeline::keys::of(&it.props);
            let prefix = format!("matte.{source}.");
            let times: Vec<Flicks> = keys.iter().filter(|(n, _)| n.starts_with(&prefix)).flat_map(|(_, c)| c.keys.iter().map(|k| k.at)).collect();
            let before = times.iter().copied().filter(|t| *t < at).max();
            let after = times.iter().copied().filter(|t| *t > at).min();
            let mut base = M::of(&it.props);
            if base.is_empty() {
                base = ItemComposite::of(&it.props).matte_stack();
            }
            for (when, colour) in [(before, [1.0, 0.45, 0.35, 0.6]), (after, [0.45, 1.0, 0.5, 0.6])] {
                let Some(when) = when else { continue };
                let mut st = base;
                for (name, c) in &keys {
                    if let Some(rest) = name.strip_prefix("matte.")
                        && let Some(v) = c.value_at(when)
                    {
                        M::key(&mut st, rest, &v);
                    }
                }
                let Some(k) = st.get(source).copied() else { continue };
                let ring: Vec<[f32; 2]> = match k.kind {
                    SourceKind::Spline | SourceKind::Polygon => shapes::get(k.shape).map(|sh| media::matte::outline_of(&k, &sh, [rect[0], rect[1]], [rect[2], rect[3]]).points).unwrap_or_default(),
                    _ => (0..64)
                        .map(|i| {
                            let a = i as f32 / 64.0 * std::f32::consts::TAU;
                            let unit = MatteSource { size: [1.0, 1.0], ..k };
                            unit.place([0.5 * a.cos() * k.size[0], 0.5 * a.sin() * k.size[1]], [rect[0], rect[1]], [rect[2], rect[3]])
                        })
                        .collect(),
                };
                let n = ring.len();
                for j in 0..n {
                    out.push(Mark::line(to_canvas(ring[j]), to_canvas(ring[(j + 1) % n]), 1.0, colour));
                }
            }
        }
        const POINT: [f32; 4] = [1.0, 1.0, 1.0, 1.0];
        const SHADE: [f32; 4] = [0.0, 0.0, 0.0, 0.8];
        const FEATHER: [f32; 4] = [0.25, 0.65, 1.0, 0.45];
        const EDGE: [f32; 4] = [0.25, 0.65, 1.0, 1.0];
        let origin = [rect[0], rect[1]];
        let size = [rect[2], rect[3]];
        // The outline: a drawn shape's flattened, a rectangle's or ellipse's sampled round.
        let outline: Vec<([f32; 2], [f32; 2])> = if s.kind.is_drawn() {
            match shapes::get(s.shape) {
                Some(sh) => {
                    let o = media::matte::outline_of(&s, &sh, origin, size);
                    o.points.into_iter().zip(o.feathers).collect()
                }
                None => Vec::new(),
            }
        } else {
            let f = media::matte::widened(s.inner, s.outer);
            shape_ring(&s, rect).into_iter().map(|p| (p, f)).collect()
        };
        let n = outline.len();
        if n >= 2 {
            let closed = n >= 3;
            // Each corner pushed out (and in) along its mean normal by its feather.
            let wind: f32 = (0..n).map(|k| {
                let (a, b) = (outline[k].0, outline[(k + 1) % n].0);
                a[0] * b[1] - b[0] * a[1]
            }).sum();
            let out_sign = if wind >= 0.0 { -1.0 } else { 1.0 };
            let offset = |k: usize, by: f32| -> [f32; 2] {
                let p = outline[k].0;
                let a = outline[(k + n - 1) % n].0;
                let b = outline[(k + 1) % n].0;
                let t = [b[0] - a[0], b[1] - a[1]];
                let l = (t[0] * t[0] + t[1] * t[1]).sqrt().max(1e-6);
                let nrm = [t[1] / l * out_sign, -t[0] / l * out_sign];
                [p[0] + nrm[0] * by, p[1] + nrm[1] * by]
            };
            let ring = |pts: Vec<[f32; 2]>, width: f32, colour: [f32; 4]| -> Vec<Mark> {
                let m = pts.len();
                let last = if closed { m } else { m - 1 };
                (0..last).map(|k| Mark::line(to_canvas(pts[k]), to_canvas(pts[(k + 1) % m]), width, colour)).collect()
            };
            if closed {
                out.extend(ring((0..n).map(|k| offset(k, outline[k].1[1])).collect(), 1.0, FEATHER));
                out.extend(ring((0..n).map(|k| offset(k, -outline[k].1[0])).collect(), 1.0, FEATHER));
            }
            out.extend(ring(outline.iter().map(|o| o.0).collect(), 1.5, EDGE));
        }
        if s.kind.is_drawn()
            && let Some(sh) = shapes::get(s.shape)
        {
            for p in &sh.points {
                let at = to_canvas(s.place(p.at, origin, size));
                if s.kind == SourceKind::Spline {
                    for h in [p.h_in, p.h_out] {
                        if h[0].abs() + h[1].abs() > 1e-6 {
                            let q = to_canvas(s.place([p.at[0] + h[0], p.at[1] + h[1]], origin, size));
                            out.push(Mark::line(at, q, 1.0, EDGE));
                            out.push(Mark::square(q, 7.0, SHADE));
                            out.push(Mark::square(q, 5.0, EDGE));
                        }
                    }
                }
                out.push(Mark::square(at, 11.0, SHADE));
                // A corner shown hollow-looking (smaller), a smooth point full.
                out.push(Mark::square(at, if p.smooth { 8.0 } else { 6.0 }, POINT));
            }
        } else {
            for v in [[-0.5, -0.5], [0.5, -0.5], [0.5, 0.5], [-0.5, 0.5]] {
                let unit = MatteSource { size: [1.0, 1.0], ..s };
                let at = to_canvas(unit.place([v[0] * s.size[0], v[1] * s.size[1]], origin, size));
                out.push(Mark::square(at, 11.0, SHADE));
                out.push(Mark::square(at, 8.0, POINT));
            }
        }
        // Its center, which moving the whole shape and turning it go about.
        let c = to_canvas([origin[0] + s.centre[0] * size[0], origin[1] + s.centre[1] * size[1]]);
        out.push(Mark::square(c, 7.0, SHADE));
        out.push(Mark::square(c, 5.0, EDGE));
        out.into_iter()
            .map(|m| match span {
                Some((a, b)) => m.during(a, b),
                None => m,
            })
            .collect()
    }
}

/// The edge of `shape` (source `s`, the picture placed at `rect` and moved by `t`) nearest
/// canvas point `q`: the point it leaves from, how far along, and how far away in canvas
/// pixels.
fn nearest_edge(s: &MatteSource, shape: &Shape, rect: [f32; 4], t: media::composite::Transform, follow: Option<&[f64; 9]>, q: [f32; 2]) -> Option<(usize, f32, f32)> {
    let n = shape.points.len();
    let mut best: Option<(usize, f32, f32)> = None;
    for k in 0..n {
        let (a, b) = (&shape.points[k], &shape.points[(k + 1) % n]);
        let at = |u: f32| -> [f32; 2] {
            let (p0, p3) = (a.at, b.at);
            let (p1, p2) = if s.kind == SourceKind::Polygon {
                (p0, p3)
            } else {
                ([a.at[0] + a.h_out[0], a.at[1] + a.h_out[1]], [b.at[0] + b.h_in[0], b.at[1] + b.h_in[1]])
            };
            let v = 1.0 - u;
            let w = [v * v * v, 3.0 * v * v * u, 3.0 * v * u * u, u * u * u];
            let local = [w[0] * p0[0] + w[1] * p1[0] + w[2] * p2[0] + w[3] * p3[0], w[0] * p0[1] + w[1] * p1[1] + w[2] * p2[1] + w[3] * p3[1]];
            t.forward(rect, refollow(follow, rect, s.place(local, [rect[0], rect[1]], [rect[2], rect[3]])))
        };
        const STEPS: usize = 64;
        for j in 0..=STEPS {
            let u = j as f32 / STEPS as f32;
            let p = at(u);
            let d = ((p[0] - q[0]).powi(2) + (p[1] - q[1]).powi(2)).sqrt();
            if best.is_none_or(|b| d < b.2) && j > 0 && j < STEPS {
                best = Some((k, u, d));
            }
        }
    }
    best
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_point_put_in_an_edge_keeps_its_curve() {
        let a = ShapePoint { at: [0.0, 0.0], h_out: [0.1, 0.2], ..ShapePoint::default() };
        let b = ShapePoint { at: [1.0, 0.0], h_in: [-0.2, 0.3], ..ShapePoint::default() };
        let c = ShapePoint { at: [0.5, -1.0], ..ShapePoint::default() };
        let sh = Shape { points: vec![a, b, c] };
        let cut = restructure(&sh, Structure::Insert { index: 1, seg: Some((0, 0.3)) }, None);
        assert_eq!(cut.points.len(), 4);
        // The bezier at 0.3 is where the new point sits.
        let bez = |u: f32| {
            let p = [a.at, [0.1, 0.2], [0.8, 0.3], b.at];
            let v = 1.0 - u;
            let w = [v * v * v, 3.0 * v * v * u, 3.0 * v * u * u, u * u * u];
            [w.iter().zip(&p).map(|(w, p)| w * p[0]).sum::<f32>(), w.iter().zip(&p).map(|(w, p)| w * p[1]).sum::<f32>()]
        };
        let m = cut.points[1].at;
        let want = bez(0.3);
        assert!((m[0] - want[0]).abs() < 1e-5 && (m[1] - want[1]).abs() < 1e-5, "{m:?} {want:?}");
        // And the first half's curve passes where the whole's did at 0.15.
        let half = |u: f32| {
            let (p0, p3) = (cut.points[0].at, cut.points[1].at);
            let p1 = [p0[0] + cut.points[0].h_out[0], p0[1] + cut.points[0].h_out[1]];
            let p2 = [p3[0] + cut.points[1].h_in[0], p3[1] + cut.points[1].h_in[1]];
            let v = 1.0 - u;
            let w = [v * v * v, 3.0 * v * v * u, 3.0 * v * u * u, u * u * u];
            [w[0] * p0[0] + w[1] * p1[0] + w[2] * p2[0] + w[3] * p3[0], w[0] * p0[1] + w[1] * p1[1] + w[2] * p2[1] + w[3] * p3[1]]
        };
        let (h, w) = (half(0.5), bez(0.15));
        assert!((h[0] - w[0]).abs() < 1e-5 && (h[1] - w[1]).abs() < 1e-5);
        let back = restructure(&cut, Structure::Remove { index: 1 }, None);
        assert_eq!(back.points.len(), 3);
    }

    #[test]
    fn local_undoes_place() {
        let s = MatteSource { kind: SourceKind::Spline, centre: [0.4, 0.6], size: [1.3, 0.8], rotation: 33.0, ..MatteSource::default() };
        let rect = [10.0, 20.0, 640.0, 360.0];
        let v = [0.12, -0.3];
        let p = s.place(v, [rect[0], rect[1]], [rect[2], rect[3]]);
        let back = local(&s, rect, p);
        assert!((back[0] - v[0]).abs() < 1e-5 && (back[1] - v[1]).abs() < 1e-5, "{back:?}");
    }
}
