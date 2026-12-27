//! Painting (docs/compositing-audio-spec.md, step 8; media::paint): an item's strokes,
//! replayed every frame.
//!
//! Kept beside the project, not in it (a clean-up can be hundreds of strokes of hundreds of
//! points): a stroke file a version, `<project> Paint/<item>-<hash>.strokes` (MessagePack,
//! rmp-serde), named by what it holds and never changed, and the item's `PAINT` property
//! {"file", "count", "next"} naming the one in use. So an edit is one undo step (the
//! property), undo finds the old file again, and the project file stays small.
//!
//! A stroke (`Rec`) is media::paint's, with what the engine keeps for it: its id, the
//! frames it is on (the item's clip time, [from, to): one frame, a range, or the whole item),
//! whether it is hidden, its group, and a tracker's track it follows (a point or plane track
//! on the item's clip, as a mask follows one: from the file frame it was painted on, it
//! moves as the track has moved since, so it stays where it was painted, offset from what
//! is tracked; its clone source moves with it).
//!
//! Strokes can be grouped: a group (`Group`) has a name, can be
//! hidden, and can follow a track itself: each of its strokes that follows nothing of its own
//! then moves with it from the frame that stroke was painted on (each stroke keeps it), each
//! keeping its offset from what is tracked. The file holds the strokes and the groups.
//!
//! Playback (playback::FollowAt) asks `PaintAt::at` for each frame: the strokes on it,
//! followed, as a set of media::paint::sets the compositor paints (the same strokes on the
//! same frame, the same set: kept once). A stroke being painted (the session) is played too.

use text::tx;
use std::collections::HashMap;
use std::path::{Path, PathBuf};
use std::sync::{Arc, Mutex};

use anyhow::{Context, Result, anyhow, ensure};
use media::paint::{Brush, Pressure, Stroke, Tool};
use serde::{Deserialize, Serialize};
use serde_json::{Value as Json, json};

/// The item property naming its stroke file.
pub const PAINT: &str = "editbrain.paint";
/// A stroke on every frame of the item.
pub const ALWAYS: (i64, i64) = (i64::MIN, i64::MAX);

/// One stroke as kept.
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct Rec {
    pub id: u32,
    pub tool: String,
    pub size: f32,
    pub hardness: f32,
    pub opacity: f32,
    pub spacing: f32,
    pub pressure: String,
    /// x, y as shares of the picture, pressure.
    pub points: Vec<[f32; 3]>,
    pub colour: [f32; 3],
    pub offset: [f32; 2],
    pub subtract: bool,
    /// The item's clip time it is on, [from, to).
    pub from: i64,
    pub to: i64,
    pub follows: u64,
    pub follow_frame: f64,
    pub hidden: bool,
    /// Its group (0: none).
    #[serde(default)]
    pub group: u32,
}

impl Rec {
    /// media::paint's stroke of it, its points moved by `m` (a homography on the picture's
    /// shares: a track followed) if given.
    pub fn stroke(&self, m: Option<&[f64; 9]>) -> Stroke {
        let mut points = self.points.clone();
        let mut offset = self.offset;
        if let Some(m) = m {
            if let Some(p0) = points.first().copied() {
                // The clone source moves with the stroke: where the first point's source goes.
                let a = crate::matte::through(m, [p0[0], p0[1]]);
                let b = crate::matte::through(m, [p0[0] + offset[0], p0[1] + offset[1]]);
                offset = [b[0] - a[0], b[1] - a[1]];
            }
            for p in points.iter_mut() {
                let q = crate::matte::through(m, [p[0], p[1]]);
                p[0] = q[0];
                p[1] = q[1];
            }
        }
        Stroke {
            tool: Tool::parse(&self.tool).unwrap_or_default(),
            brush: Brush { size: self.size, hardness: self.hardness, opacity: self.opacity, spacing: self.spacing, pressure: Pressure::parse(&self.pressure).unwrap_or_default() },
            points,
            colour: self.colour,
            offset,
            subtract: self.subtract,
        }
    }

    /// Whether it is on clip time `t`.
    pub fn on(&self, t: i64) -> bool {
        !self.hidden && self.from <= t && t < self.to
    }

    /// As JSON (GetPaint; points left out unless asked).
    pub fn json(&self, points: bool) -> Json {
        let mut j = json!({
            "id": self.id, "tool": self.tool, "size": self.size, "hardness": self.hardness, "opacity": self.opacity, "spacing": self.spacing,
            "pressure": self.pressure, "colour": self.colour, "offset": self.offset, "subtract": self.subtract,
            "from": if self.from == i64::MIN { Json::Null } else { json!(self.from) }, "to": if self.to == i64::MAX { Json::Null } else { json!(self.to) },
            "whole_item": self.from == i64::MIN && self.to == i64::MAX,
            "follows": self.follows, "follow_frame": self.follow_frame, "hidden": self.hidden, "group": self.group, "point_count": self.points.len(),
        });
        if points {
            j["points"] = json!(self.points);
        }
        j
    }

    /// Settings changed by `f` (JSON; only those given), checked.
    pub fn set(&mut self, f: &serde_json::Map<String, Json>) -> Result<()> {
        let num = |k: &str, v: &Json, lo: f64, hi: f64| -> Result<f32> {
            let x = v.as_f64().ok_or_else(|| anyhow!(tx!("{k} is a number")))?;
            ensure!((lo..=hi).contains(&x), tx!("{k} is {lo} to {hi}, not {x}"));
            Ok(x as f32)
        };
        for (k, v) in f {
            match k.as_str() {
                "id" | "point_count" | "whole_item" => {}
                "tool" => {
                    let t = v.as_str().unwrap_or_default();
                    ensure!(Tool::parse(t).is_some(), tx!("a stroke's tool is colour, clone, blur, smear, heal, matte or erase, not {t:?}"));
                    self.tool = t.into();
                }
                "size" => self.size = num(k, v, 0.5, 2000.0)?,
                "hardness" => self.hardness = num(k, v, 0.0, 1.0)?,
                "opacity" => self.opacity = num(k, v, 0.0, 1.0)?,
                "spacing" => self.spacing = num(k, v, 0.01, 2.0)?,
                "pressure" => {
                    let p = v.as_str().unwrap_or_default();
                    ensure!(Pressure::parse(p).is_some(), tx!("pressure changes size, opacity, both or neither, not {p:?}"));
                    self.pressure = p.into();
                }
                "points" => {
                    let pts: Vec<[f32; 3]> = serde_json::from_value(v.clone()).map_err(|e| anyhow!(tx!("points are [[x, y, pressure], ...]: {e}")))?;
                    ensure!(!pts.is_empty() && pts.len() <= 100_000, tx!("a stroke has 1 to 100000 points"));
                    self.points = pts;
                }
                "colour" | "color" => {
                    let c: [f32; 3] = serde_json::from_value(v.clone()).map_err(|_| anyhow!(tx!("colour is [r, g, b], 0 to 1")))?;
                    ensure!(c.iter().all(|x| (0.0..=1.0).contains(x)), tx!("colour is [r, g, b], 0 to 1"));
                    self.colour = c;
                }
                "offset" => self.offset = serde_json::from_value(v.clone()).map_err(|_| anyhow!(tx!("offset is [dx, dy], shares of the picture")))?,
                "subtract" => self.subtract = v.as_bool().ok_or_else(|| anyhow!(tx!("subtract is true or false")))?,
                "from" => self.from = if v.is_null() { i64::MIN } else { v.as_i64().ok_or_else(|| anyhow!(tx!("from is the clip time it starts, flicks (null: the item's start)")))? },
                "to" => self.to = if v.is_null() { i64::MAX } else { v.as_i64().ok_or_else(|| anyhow!(tx!("to is the clip time it ends, flicks (null: the item's end)")))? },
                "follows" => self.follows = v.as_u64().ok_or_else(|| anyhow!(tx!("follows is a point or plane track's id, or 0")))?,
                "follow_frame" => self.follow_frame = v.as_f64().ok_or_else(|| anyhow!(tx!("follow_frame is a file frame")))?,
                "hidden" => self.hidden = v.as_bool().ok_or_else(|| anyhow!(tx!("hidden is true or false")))?,
                "group" => self.group = v.as_u64().ok_or_else(|| anyhow!(tx!("group is a stroke group's id, or 0 for none")))? as u32,
                _ => anyhow::bail!(tx!("a stroke has no {k:?}: tool, size, hardness, opacity, spacing, pressure, points, colour, offset, subtract, from, to, follows, follow_frame, hidden, group")),
            }
        }
        ensure!(self.from < self.to, tx!("a stroke's from is before its to"));
        Ok(())
    }
}

/// A new stroke with defaults.
pub fn new_rec(id: u32) -> Rec {
    let b = Brush::default();
    Rec {
        id,
        tool: "colour".into(),
        size: b.size,
        hardness: b.hardness,
        opacity: b.opacity,
        spacing: b.spacing,
        pressure: "size".into(),
        points: Vec::new(),
        colour: [1.0, 1.0, 1.0],
        offset: [0.0, 0.0],
        subtract: false,
        from: i64::MIN,
        to: i64::MAX,
        follows: 0,
        follow_frame: -1.0,
        hidden: false,
        group: 0,
    }
}

/// A group of strokes.
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct Group {
    pub id: u32,
    pub name: String,
    pub follows: u64,
    pub follow_frame: f64,
    pub hidden: bool,
}

impl Group {
    pub fn json(&self, strokes: &[Rec]) -> Json {
        json!({"id": self.id, "name": self.name, "follows": self.follows, "follow_frame": self.follow_frame, "hidden": self.hidden,
               "strokes": strokes.iter().filter(|r| r.group == self.id).map(|r| r.id).collect::<Vec<_>>()})
    }

    pub fn set(&mut self, f: &serde_json::Map<String, Json>) -> Result<()> {
        for (k, v) in f {
            match k.as_str() {
                "id" | "strokes" => {}
                "name" => self.name = v.as_str().ok_or_else(|| anyhow!(tx!("a group's name is text")))?.trim().to_string(),
                "follows" => self.follows = v.as_u64().ok_or_else(|| anyhow!(tx!("follows is a point or plane track's id, or 0")))?,
                "follow_frame" => self.follow_frame = v.as_f64().ok_or_else(|| anyhow!(tx!("follow_frame is a file frame")))?,
                "hidden" => self.hidden = v.as_bool().ok_or_else(|| anyhow!(tx!("hidden is true or false")))?,
                _ => anyhow::bail!(tx!("a stroke group has no {k:?}: name, follows, follow_frame, hidden")),
            }
        }
        Ok(())
    }
}

/// What a stroke file holds.
#[derive(Clone, Debug, Default, PartialEq, Serialize, Deserialize)]
pub struct Paint {
    pub strokes: Vec<Rec>,
    #[serde(default)]
    pub groups: Vec<Group>,
}

impl Paint {
    pub fn group(&self, id: u32) -> Option<&Group> {
        self.groups.iter().find(|g| g.id == id)
    }

    /// The track stroke `r` follows (its own, else its group's) and from which frame: the
    /// frame it was painted on (each stroke keeps it), so a stroke painted later in a group
    /// that follows stays where it was painted too.
    pub fn follow_of(&self, r: &Rec) -> Option<(u64, f64)> {
        if r.follows != 0 {
            return Some((r.follows, r.follow_frame));
        }
        self.group(r.group).filter(|g| g.follows != 0).map(|g| (g.follows, if r.follow_frame >= 0.0 { r.follow_frame } else { g.follow_frame }))
    }

    /// Whether stroke `r` plays at clip time `t` (its group not hidden).
    pub fn on(&self, r: &Rec, t: i64) -> bool {
        r.on(t) && !self.group(r.group).is_some_and(|g| g.hidden)
    }
}

/// What an item's PAINT property says: its file, how many strokes, the next id.
pub fn kept(props: &timeline::Props) -> Option<(String, usize, u32)> {
    let v = props.get(PAINT).and_then(|v| serde_json::to_value(v).ok())?;
    let file = v.get("file")?.as_str()?.to_string();
    Some((file, v.get("count").and_then(Json::as_u64).unwrap_or(0) as usize, v.get("next").and_then(Json::as_u64).unwrap_or(1) as u32))
}

// ---------------------------------------------------------------------------------
// The files.

static DIR: Mutex<Option<PathBuf>> = Mutex::new(None);
static FILES: Mutex<Option<HashMap<PathBuf, Arc<Paint>>>> = Mutex::new(None);

/// The open project's stroke folder (None without a saved project).
pub fn set_project(path: Option<&Path>) {
    let dir = path.and_then(|p| {
        let stem = ingest::names::file_stem(&p.file_stem().map(|s| s.to_string_lossy().into_owned()).unwrap_or_default(), "project");
        p.parent().map(|d| d.join(format!("{stem} Paint")))
    });
    *DIR.lock().unwrap_or_else(|e| e.into_inner()) = dir;
}

pub fn dir() -> Option<PathBuf> {
    DIR.lock().unwrap_or_else(|e| e.into_inner()).clone()
}

/// The strokes and groups in file `name` (read once: the files never change).
pub fn read(name: &str) -> Result<Arc<Paint>> {
    let path = dir().ok_or_else(|| anyhow!(tx!("no project folder for its strokes")))?.join(name);
    if let Some(r) = FILES.lock().unwrap_or_else(|e| e.into_inner()).get_or_insert_with(HashMap::new).get(&path) {
        return Ok(r.clone());
    }
    let bytes = std::fs::read(&path).with_context(|| tx!("reading {path}", path = path.display()))?;
    let recs: Paint = rmp_serde::from_slice(&bytes).with_context(|| tx!("reading {path}", path = path.display()))?;
    let recs = Arc::new(recs);
    let mut g = FILES.lock().unwrap_or_else(|e| e.into_inner());
    let m = g.get_or_insert_with(HashMap::new);
    if m.len() > 256 {
        m.clear();
    }
    m.insert(path, recs.clone());
    Ok(recs)
}

/// `recs` kept for item `item` as a new file; its name.
pub fn write(item: u64, recs: &Paint) -> Result<String> {
    let d = dir().ok_or_else(|| anyhow!(tx!("strokes are kept beside the project: save the project first")))?;
    std::fs::create_dir_all(&d).with_context(|| tx!("making {folder}", folder = d.display()))?;
    let bytes = rmp_serde::to_vec_named(recs)?;
    let name = format!("{item}-{}.strokes", blake3::hash(&bytes).to_hex().get(..16).unwrap_or_default());
    let path = d.join(&name);
    if !path.exists() {
        let part = path.with_extension("part");
        std::fs::write(&part, &bytes).with_context(|| tx!("writing {part}", part = part.display()))?;
        std::fs::rename(&part, &path)?;
    }
    FILES.lock().unwrap_or_else(|e| e.into_inner()).get_or_insert_with(HashMap::new).insert(path, Arc::new(recs.clone()));
    Ok(name)
}

/// An item's strokes and groups (none without).
pub fn of(props: &timeline::Props) -> Result<Arc<Paint>> {
    match kept(props) {
        Some((file, _, _)) => read(&file),
        None => Ok(Arc::new(Paint::default())),
    }
}

// ---------------------------------------------------------------------------------
// The stroke being painted, played as it goes.

static LIVE: Mutex<Option<(u64, Rec)>> = Mutex::new(None);

pub fn set_live(live: Option<(u64, Rec)>) {
    *LIVE.lock().unwrap_or_else(|e| e.into_inner()) = live;
}

fn live_for(item: u64) -> Option<Rec> {
    LIVE.lock().unwrap_or_else(|e| e.into_inner()).as_ref().filter(|l| l.0 == item).map(|l| l.1.clone())
}

// ---------------------------------------------------------------------------------
// Playback.

/// An item's strokes as playback asks for them a frame at a time.
pub struct PaintAt {
    item: u64,
    recs: Arc<Paint>,
    follows: HashMap<(u64, i64), crate::matte::Follow>,
    /// Sets made: (the strokes on, the file frame if any follows) -> its id.
    made: Mutex<HashMap<(Vec<u32>, i64), u64>>,
}

impl PaintAt {
    /// Of item `item` playing clip `clip` of `project` (None if it has no strokes and none
    /// is being painted on it).
    pub fn of(project: &timeline::Project, item: &timeline::Item, clip: u64) -> Option<PaintAt> {
        let recs = of(&item.props).unwrap_or_default();
        if recs.strokes.is_empty() && live_for(item.id).is_none() {
            // Nothing kept, nothing being painted: the session's start builds the program
            // again.
            return None;
        }
        let mut follows = HashMap::new();
        for r in recs.strokes.iter() {
            let Some((track, frame)) = recs.follow_of(r) else { continue };
            let key = (track, frame.round() as i64);
            if let std::collections::hash_map::Entry::Vacant(e) = follows.entry(key)
                && let Some(f) = crate::matte::Follow::of(project, track, clip, frame as f32)
            {
                e.insert(f);
            }
        }
        Some(PaintAt { item: item.id, recs, follows, made: Mutex::new(HashMap::new()) })
    }

    /// The set of strokes on clip time `t` (file frame `f`, for those following a track):
    /// its id (0 none).
    pub fn at(&self, t: i64, f: f64) -> u64 {
        let live = live_for(self.item);
        // A stroke being carried on is played as painted so far (its kept self left out).
        let skip = live.as_ref().map_or(0, |l| l.id);
        let on: Vec<&Rec> = self.recs.strokes.iter().filter(|r| r.id != skip && self.recs.on(r, t)).chain(live.iter().filter(|r| r.on(t))).collect();
        if on.is_empty() {
            return 0;
        }
        let follows = on.iter().any(|r| self.recs.follow_of(r).is_some());
        if live.is_none() {
            let key = (on.iter().map(|r| r.id).collect::<Vec<u32>>(), if follows { (f * 1000.0).round() as i64 } else { i64::MIN });
            if let Some(id) = self.made.lock().unwrap_or_else(|e| e.into_inner()).get(&key)
                && media::paint::sets::get(*id).is_some()
            {
                return *id;
            }
            let id = media::paint::sets::put(self.strokes(&on, f));
            let mut m = self.made.lock().unwrap_or_else(|e| e.into_inner());
            if m.len() > 4096 {
                m.clear();
            }
            m.insert(key, id);
            return id;
        }
        media::paint::sets::put(self.strokes(&on, f))
    }

    fn strokes(&self, on: &[&Rec], f: f64) -> Vec<Stroke> {
        on.iter()
            .map(|r| {
                let m = self.recs.follow_of(r).and_then(|(track, frame)| self.follows.get(&(track, frame.round() as i64))).and_then(|fo| fo.matrix(f));
                r.stroke(m.as_ref())
            })
            .collect()
    }
}

/// Whether item props say it has strokes, or one is being painted on it.
pub fn has_paint(item: &timeline::Item) -> bool {
    kept(&item.props).is_some_and(|k| k.1 > 0) || live_for(item.id).is_some()
}
