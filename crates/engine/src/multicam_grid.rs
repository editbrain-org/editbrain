//! The multicam grid (docs/sync-multicam-spec.md, "The grid"): every angle of the groups a
//! sequence plays, each in a fixed tile, as a sequence of its own made for the source
//! monitor. It runs on the record sequence's own frames (frame n of the grid is frame n
//! of the cut), so ganged to the record monitor at no offset the two play in step: the
//! tiles show what each camera saw at the moment the cut is at.
//!
//! For each run of multicam pieces on the sequence's first picture track that carries a
//! group on without a jump (a live pass's switches split pieces but keep the group's
//! time running on), each tile's angle is laid over that run: a device's clips each
//! where the sync map puts it, so a camera that stopped shows black there, and a new
//! file starts where it started. An angle's picture is fitted whole into the canvas and
//! then scaled and moved into its tile by its Transform, so an upright (9:16) angle sits
//! whole inside its 16:9 tile. Each tile's number and name are a title over it.

use text::tx;
use anyhow::{Result, anyhow};
use serde_json::json;
use timeline::{Change, Flicks, Id, Item, Project, Source, TrackKind, Value};

/// Each angle's color by its tile number, as the shell draws its pieces and takes.
pub const COLOURS: [&str; 9] = ["#f2b134", "#9ccc65", "#ff9f6b", "#b39ddb", "#f48fb1", "#7cc4ff", "#e57373", "#4db6ac", "#dce775"];

/// The layouts offered: tiles a page.
pub const LAYOUTS: [u32; 4] = [1, 4, 9, 16];

/// One tile: its number key (1 up, across the pages), the angle it shows, and where it
/// sits on the canvas (x, y, width, height in pixels).
#[derive(Clone, Debug, PartialEq, serde::Serialize)]
pub struct Tile {
    pub key: u32,
    pub angle: String,
    pub rect: [f32; 4],
    /// The angle has no picture (a sound recorder): the tile shows its name only.
    pub sound_only: bool,
}

/// A run of multicam pieces playing one group on without a jump: sequence time
/// `start..end`, group `group`, its time `g0` at `start`.
#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash)]
pub struct Run {
    pub start: Flicks,
    pub end: Flicks,
    pub group: Id,
    pub g0: Flicks,
}

pub struct Grid {
    /// A copy of the project with the grid's sequence in it.
    pub project: Project,
    pub sequence: Id,
    /// The page's tiles.
    pub tiles: Vec<Tile>,
    /// What the grid was made from: unchanged runs need no new grid.
    pub runs: Vec<Run>,
}

/// The runs of multicam pieces on sequence `seq`'s first picture track that plays one.
pub fn runs(p: &Project, seq: Id) -> Result<Vec<Run>> {
    let s = p.sequence(seq)?;
    let mut out: Vec<Run> = Vec::new();
    let Some(t) = s.tracks.iter().filter(|t| t.kind == TrackKind::Video).find(|t| t.items.iter().any(|i| plays_group(p, i).is_some())) else {
        return Ok(out);
    };
    for i in &t.items {
        let Some(group) = plays_group(p, i) else { continue };
        match out.last_mut() {
            // A retimed piece (docs/speed-spec.md) runs on its own.
            Some(r) if r.end == i.start && r.group == group && r.g0 + (r.end - r.start) == i.source_in && i.speed().is_none() => r.end = i.end(),
            _ => out.push(Run { start: i.start, end: i.end(), group, g0: i.source_in }),
        }
    }
    Ok(out)
}

fn plays_group(p: &Project, i: &Item) -> Option<Id> {
    match &i.source {
        Source::Clip { clip, .. } if p.is_multicam(*clip) => Some(*clip),
        _ => None,
    }
}

/// Columns of a layout (1, 2, 3, 4).
pub fn columns(layout: u32) -> u32 {
    (layout as f64).sqrt().round().max(1.0) as u32
}

/// Tile `i` of a page of `layout` on `canvas`, with a small margin all round.
pub fn tile_rect(layout: u32, i: u32, canvas: (u32, u32)) -> [f32; 4] {
    let cols = columns(layout);
    let (w, h) = (canvas.0 as f32 / cols as f32, canvas.1 as f32 / cols as f32);
    let m = margin(canvas, cols);
    let (r, c) = (i / cols, i % cols);
    [c as f32 * w + m, r as f32 * h + m * h / w, w - 2.0 * m, h - 2.0 * m * h / w]
}

fn margin(canvas: (u32, u32), cols: u32) -> f32 {
    if cols == 1 { 0.0 } else { 4.0 * canvas.1 as f32 / 1080.0 }
}

/// The grid of sequence `seq` of `p`: page `page` (from 0) of `layout` tiles, on a canvas
/// of `canvas`. `length(clip)` is a clip's picture length in flicks (None: no picture).
pub fn build(p: &Project, seq: Id, layout: u32, page: u32, canvas: (u32, u32), mut length: impl FnMut(&Project, Id) -> Option<(String, Flicks)>) -> Result<Grid> {
    if !LAYOUTS.contains(&layout) {
        return Err(anyhow!(tx!("a grid is 1, 4, 9 or 16 tiles, not {layout}")));
    }
    let runs = runs(p, seq)?;
    let group = runs.first().map(|r| r.group).ok_or_else(|| anyhow!(tx!("sequence {seq} plays no multicam group")))?;
    let angles = p.angles(group)?;
    let names: Vec<String> = angles.iter().map(|a| a.name.clone()).collect();
    let pages = (names.len() as u32).div_ceil(layout).max(1);
    let page = page.min(pages - 1);
    let first = (page * layout) as usize;
    let shown: Vec<&String> = names.iter().skip(first).take(layout as usize).collect();

    let s = p.sequence(seq)?;
    let frame = s.frame();
    let mut g = p.clone();
    let (grid, _) = g.add_sequence("multicam grid", s.rate)?;
    let cols = columns(layout);
    let mut tiles = Vec::new();
    let mut changes = Vec::new();
    // The picture tracks first (V1 the first tile), then a caption track for each.
    let mut picture_tracks = Vec::new();
    for _ in 0..shown.len() {
        picture_tracks.push(g.add_track(grid, TrackKind::Video, "")?.0);
    }
    let mut caption_tracks = Vec::new();
    for _ in 0..shown.len() {
        caption_tracks.push(g.add_track(grid, TrackKind::Video, "")?.0);
    }
    let snap = |t: Flicks| (t as f64 / frame as f64).round() as Flicks * frame;
    let mut end_of_all: Flicks = 0;
    for (n, name) in shown.iter().enumerate() {
        let rect = tile_rect(layout, n as u32, canvas);
        let scale = rect[2] / canvas.0 as f32;
        let position = [rect[0] + rect[2] / 2.0 - canvas.0 as f32 / 2.0, rect[1] + rect[3] / 2.0 - canvas.1 as f32 / 2.0];
        let composite: Value = serde_json::from_value(json!({"scale": scale, "position": position})).expect("a composite value");
        let pieces = angle_pieces(p, &runs, name, frame, &mut length);
        let has_picture = !pieces.is_empty();
        for pc in pieces {
            let item = Item {
                id: g.alloc(),
                start: pc.start,
                dur: pc.end - pc.start,
                source: Source::Clip { clip: pc.clip, track: pc.track },
                source_in: pc.source_in,
                slip: 0,
                props: if (pc.rate - 1.0).abs() > 1e-9 {
                    [(timeline::clip::COMPOSITE.to_string(), composite.clone()), (crate::playback::CLOCK_RATE.to_string(), Value::Float(pc.rate))].into()
                } else {
                    [(timeline::clip::COMPOSITE.to_string(), composite.clone())].into()
                },
            };
            end_of_all = end_of_all.max(pc.end);
            changes.push(Change::AddItem { track: picture_tracks[n], item });
        }
        tiles.push(Tile { key: (first + n) as u32 + 1, angle: name.to_string(), rect, sound_only: !has_picture });
    }
    // A picture track can't take overlapping pieces: one clip each, laid in time order.
    changes.sort_by_key(|c| match c {
        Change::AddItem { item, .. } => item.start,
        _ => 0,
    });
    let changes = without_overlaps(changes);
    let end_of_all = end_of_all.max(runs.last().map(|r| r.end).unwrap_or(0));
    for (n, t) in tiles.iter().enumerate() {
        let size = (canvas.1 as f64 / 1080.0) * if cols == 1 { 40.0 } else { 56.0 / cols as f64 };
        let label = if t.sound_only { format!("{}  {} · sound", t.key, t.angle) } else { format!("{}  {}", t.key, t.angle) };
        let spec = json!({
            "text": label, "size": size, "bold": true, "align": "left", "colour": "#16181b",
            "transform": {"x": (t.rect[0] as f64 + size * 0.4) / canvas.0 as f64, "y": (t.rect[1] + t.rect[3]) as f64 / canvas.1 as f64 - size * 0.4 / canvas.1 as f64, "anchor_x": 0.0, "anchor_y": 1.0},
            "box": {"on": true, "colour": COLOURS[(t.key as usize - 1) % COLOURS.len()], "opacity": 0.9, "padding": size * 0.25},
        });
        let title: Value = serde_json::from_value(spec).expect("a title value");
        let item = Item {
            id: g.alloc(),
            start: 0,
            dur: snap(end_of_all).max(frame),
            source: Source::Media { media: timeline::clip::TITLE_MEDIA.into(), channel: 0 },
            source_in: 0,
            slip: 0,
            props: [(timeline::clip::TITLE.to_string(), title)].into(),
        };
        g.apply_changes(&[Change::AddItem { track: caption_tracks[n], item }])?;
    }
    g.apply_changes(&changes)?;
    Ok(Grid { project: g, sequence: grid, tiles, runs })
}

/// A stretch of the cut where an angle has picture: sequence time `start..end` (on
/// frames), playing clip `clip`'s track `track` from `source_in`.
#[derive(Clone, Debug, PartialEq)]
pub struct Piece {
    pub start: Flicks,
    pub end: Flicks,
    pub clip: Id,
    pub track: String,
    pub source_in: Flicks,
    /// Its camera's clock against the event clock (1 for none).
    pub rate: f64,
}

/// Where angle `name` has picture over the cut's multicam runs: a device's clips each
/// where the sync map puts it, an angle of one clip by its offset. `length(clip)` is a
/// clip's picture track and length (None: no picture).
pub fn angle_pieces(p: &Project, runs: &[Run], name: &str, frame: Flicks, length: &mut impl FnMut(&Project, Id) -> Option<(String, Flicks)>) -> Vec<Piece> {
    let snap = |t: Flicks| (t as f64 / frame as f64).round() as Flicks * frame;
    let mut out = Vec::new();
    for run in runs {
        let Ok(Some(a)) = p.angles(run.group).map(|v| v.into_iter().find(|a| a.name == name)) else { continue };
        let origin = p.event_origin(run.group);
        // Each clip the angle can play: its stretch of group time, and its own time at a
        // group time.
        let mut clips: Vec<(Id, String, Flicks, Flicks, Box<dyn Fn(Flicks) -> Flicks>, f64)> = Vec::new();
        match a.device {
            Some(d) => {
                for (c, e) in p.device_clips(d) {
                    let Some((track, len)) = length(p, c) else { continue };
                    let (from, to) = (e.event_time(0) - origin, e.event_time(len) - origin);
                    let rate = e.rate;
                    clips.push((c, track, from, to, Box::new(move |gt| e.clip_time(gt + origin)), rate));
                }
            }
            None => {
                if let Some((track, len)) = length(p, a.clip) {
                    let off = a.offset;
                    clips.push((a.clip, track, -off, len - off, Box::new(move |gt| gt + off), 1.0));
                }
            }
        }
        let g1 = run.g0 + (run.end - run.start);
        for (clip, track, from, to, clip_time, rate) in clips {
            let (lo, hi) = (from.max(run.g0), to.min(g1));
            let (start, end) = (snap(run.start + (lo - run.g0)), snap(run.start + (hi - run.g0)));
            if end > start {
                out.push(Piece { start, end, clip, track, source_in: clip_time(run.g0 + (start - run.start)), rate });
            }
        }
    }
    out.sort_by_key(|p| p.start);
    out
}

/// Pieces on one track that would overlap (two files of a device both covering a moment,
/// as when a sync was slipped by hand): the later one starts where the earlier ends.
fn without_overlaps(changes: Vec<Change>) -> Vec<Change> {
    let mut ends: std::collections::HashMap<Id, Flicks> = Default::default();
    let mut out = Vec::new();
    for c in changes {
        let Change::AddItem { track, mut item } = c else { continue };
        let end = ends.get(&track).copied().unwrap_or(Flicks::MIN);
        if item.end() <= end {
            continue;
        }
        if item.start < end {
            let cut = end - item.start;
            item.start += cut;
            item.dur -= cut;
            item.source_in += cut;
        }
        ends.insert(track, item.end());
        out.push(Change::AddItem { track, item });
    }
    out
}

/// The overlay over the grid for the record sequence's cut: each run of an angle (from
/// `angle_runs`) outlines its tile while it plays, in `colour`; frames from the cut's own.
pub fn outline_marks(tiles: &[Tile], runs: &[(Flicks, Flicks, String)], frame: Flicks, width: f32, colour: [f32; 4]) -> Vec<compositor::overlay::Mark> {
    let mut marks = Vec::new();
    for (from, to, angle) in runs {
        let Some(t) = tiles.iter().find(|t| &t.angle == angle) else { continue };
        let [x, y, w, h] = t.rect;
        let (a, b) = (from / frame, (to / frame - 1).max(from / frame));
        let half = width / 2.0;
        for (p, q) in [([x, y + half], [x + w, y + half]), ([x, y + h - half], [x + w, y + h - half]), ([x + half, y], [x + half, y + h]), ([x + w - half, y], [x + w - half, y + h])] {
            marks.push(compositor::overlay::Mark::line(p, q, width, colour).during(a, b));
        }
    }
    marks
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn tiles_fill_the_canvas_in_rows() {
        let c = (1920, 1080);
        assert_eq!(tile_rect(1, 0, c), [0.0, 0.0, 1920.0, 1080.0]);
        let t = tile_rect(4, 3, c);
        assert!((t[0] - 964.0).abs() < 0.01 && (t[1] - 542.25).abs() < 0.01, "{t:?}");
        assert!((t[2] / t[3] - 16.0 / 9.0).abs() < 0.001, "tiles keep the canvas's shape: {t:?}");
        assert_eq!(columns(9), 3);
        assert_eq!(columns(16), 4);
    }

    #[test]
    fn overlapping_files_meet_end_to_start() {
        let item = |start, dur| Item { id: 1, start, dur, source: Source::Media { media: String::new(), channel: 0 }, source_in: 100, slip: 0, props: Default::default() };
        let out = without_overlaps(vec![Change::AddItem { track: 7, item: item(0, 50) }, Change::AddItem { track: 7, item: item(40, 50) }, Change::AddItem { track: 7, item: item(45, 10) }]);
        let got: Vec<(Flicks, Flicks, Flicks)> = out
            .iter()
            .map(|c| match c {
                Change::AddItem { item, .. } => (item.start, item.dur, item.source_in),
                _ => unreachable!(),
            })
            .collect();
        assert_eq!(got, vec![(0, 50, 100), (50, 40, 110)]);
    }
}
