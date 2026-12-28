//! The multicam grid on the source monitor (multicam_grid.rs): OpenMulticamGrid opens it
//! ganged to the record monitor, MulticamGridQuery says what it shows, an edit to the
//! cut outlines the tiles again (and makes a new grid when the runs it was made from
//! changed), and the outline is drawn over the source monitor's picture.

use text::tx;
use anyhow::{Result, anyhow, ensure};
use api::v1;
use serde_json::{Value, json};

use super::{Controller, decode_config, program};
use crate::multicam_grid::{self as mg, Run, Tile};

/// The grid shown on the source monitor.
pub struct GridView {
    pub sequence: u64,
    /// A group shown by itself in the source monitor (OpenMulticamGrid.clip), not a
    /// sequence's cut: `sequence` is then 0, and the grid is there while the source
    /// monitor plays this clip.
    pub clip: Option<u64>,
    pub layout: u32,
    pub page: u32,
    pub tiles: Vec<Tile>,
    pub runs: Vec<Run>,
    pub canvas: (u32, u32),
    /// The source monitor's session it was opened in: another one there means it's gone.
    pub serial: u64,
}

/// The cut's tile while it plays, and while an angle is previewed (stepping).
const CUT: [f32; 4] = [0.949, 0.694, 0.204, 1.0];
const PREVIEW: [f32; 4] = [0.788, 0.722, 1.0, 1.0];

impl Controller {
    /// A clip's picture track and its length in flicks, for the grid; None without one.
    fn picture_length(media: &mut crate::playback::MediaCache, p: &timeline::Project, clip: u64) -> Option<(String, i64)> {
        let t = p.clip_tracks(clip).ok()?.into_iter().find(|t| t.name.starts_with('V'))?;
        let c = media.clip(&t.media).ok()?;
        if c.is_still() {
            return None;
        }
        let f = timeline::time::frame_flicks(c.rate.num, c.rate.den)?;
        Some((t.name, c.frames() * f - t.offset))
    }

    fn record_sequence(&self) -> Option<u64> {
        let s = if self.active == v1::MonitorRole::Record { self.session.as_ref() } else { self.parked.session.as_ref() };
        s.and_then(|s| s.sequence)
    }

    fn source_serial(&self) -> Option<u64> {
        let s = if self.active == v1::MonitorRole::Source { self.session.as_ref() } else { self.parked.session.as_ref() };
        s.map(|s| s.serial)
    }

    /// The grid still on the source monitor, if one is.
    pub(super) fn grid_shown(&self) -> Option<&GridView> {
        let clip = self.source_clip();
        self.grid.as_ref().filter(|g| match g.clip {
            Some(c) => clip == Some(c),
            None => Some(g.serial) == self.source_serial(),
        })
    }

    pub(super) fn source_clip(&self) -> Option<u64> {
        let s = if self.active == v1::MonitorRole::Source { self.session.as_ref() } else { self.parked.session.as_ref() };
        s.and_then(|s| s.clip)
    }

    /// The name of the angle a group plays by default: its `editbrain.default_angle`, else its first.
    fn default_angle_name(p: &timeline::Project, mc: u64) -> Result<String> {
        let angles = p.angles(mc)?;
        let wanted = match p.object(mc)?.props.get(timeline::multicam::DEFAULT_ANGLE) {
            Some(timeline::Value::Text(t)) => Some(t.clone()),
            _ => None,
        };
        Ok(angles.iter().find(|a| Some(&a.name) == wanted.as_ref()).or_else(|| angles.first()).ok_or_else(|| anyhow!(tx!("multicam {mc} has no angles")))?.name.clone())
    }

    /// OpenMulticamGrid.clip: the group the source monitor holds shown as tiles there.
    fn open_clip_grid(&mut self, clip: u64, layout: u32, page: u32) -> Result<(u64, String)> {
        ensure!(self.editing.model()?.is_multicam(clip), tx!("clip {clip} is not a multicam group"));
        ensure!(self.source_clip() == Some(clip), tx!("load the group in the source monitor first"));
        if self.grid_shown().is_some_and(|g| g.clip.is_none()) {
            self.set_gang(false)?;
        }
        let was = self.grid.take();
        self.grid = Some(GridView { sequence: 0, clip: Some(clip), layout, page, tiles: Vec::new(), runs: Vec::new(), canvas: (1920, 1080), serial: 0 });
        if let Err(e) = self.on_monitor(v1::MonitorRole::Source, |c| c.replay_clip(clip)) {
            self.grid = was;
            return Err(e);
        }
        self.send_overlay(v1::MonitorRole::Source);
        Ok((0, self.grid_json(None)?.to_string()))
    }

    /// The clip this monitor plays opened again at its frame (as a grid or not, as
    /// clip_program now makes it).
    pub(super) fn replay_clip(&mut self, clip: u64) -> Result<()> {
        let s = self.session.as_ref().ok_or_else(|| anyhow!("no session"))?;  // not text
        let (asked, decode, start, frame) = (s.asked, s.decode, s.timecode_start, s.transport.frame());
        let program = self.clip_program(clip, asked, decode)?;
        self.start(program, frame)?;
        let s = self.session.as_mut().expect("session");
        s.clip = Some(clip);
        s.timecode_start = start;
        Ok(())
    }

    /// A group's grid as what the source monitor plays of it, if its grid is asked for
    /// (clip_program): every angle in its tile over the group's own time, with the
    /// group's sound as its default angle plays it. None: it plays as one angle.
    pub(super) fn clip_grid_program(&mut self, p: &timeline::Project, seq: u64, clip: u64, decode: super::PoolConfig) -> Result<Option<super::Program>> {
        if self.active != v1::MonitorRole::Source {
            return Ok(None);
        }
        let Some((layout, page)) = self.grid.as_ref().filter(|g| g.clip == Some(clip)).map(|g| (g.layout, g.page)) else { return Ok(None) };
        let (rate, frame, canvas) = {
            let s = p.sequence(seq)?;
            (s.rate, s.frame(), s.format().size.unwrap_or((1920, 1080)))
        };
        // The whole of the group's time, whichever angle is its default: from its start
        // to where the last of its angles' pictures ends (the clip's own sequence runs
        // only as long as the default angle does, and the other tiles were black
        // outside that).
        const LONG: i64 = 705_600_000 * 3600 * 100;
        let probe = [Run { start: 0, end: LONG, group: clip, g0: 0 }];
        let mut len = 0;
        for a in p.angles(clip)? {
            let media = &mut self.media;
            for pc in mg::angle_pieces(p, &probe, &a.name, frame, &mut |p, c| Self::picture_length(media, p, c)) {
                len = len.max(pc.end);
            }
        }
        ensure!(len > 0, tx!("no angle of this group has picture"));
        let mut q = p.clone();
        let (whole, _) = q.add_sequence("multicam group", rate)?;
        let (v1, _) = q.add_track(whole, timeline::TrackKind::Video, "V1")?;
        let item = timeline::Item { id: q.alloc(), start: 0, dur: len, source: timeline::Source::Clip { clip, track: "V1".into() }, source_in: 0, slip: 0, props: Default::default() };
        q.apply_changes(&[timeline::Change::AddItem { track: v1, item }])?;
        let media = &mut self.media;
        let mut grid = mg::build(&q, whole, layout, page, canvas, |p, c| Self::picture_length(media, p, c))?;
        // The group's sound under the tiles: its sound tracks' pieces as they are.
        for t in &p.sequence(seq)?.tracks {
            if t.kind != timeline::TrackKind::Audio {
                continue;
            }
            let (track, _) = grid.project.add_track(grid.sequence, timeline::TrackKind::Audio, &t.name)?;
            let items: Vec<timeline::Change> = t.items.iter().map(|i| timeline::Change::AddItem { track, item: timeline::Item { id: grid.project.alloc(), ..i.clone() } }).collect();
            grid.project.apply_changes(&items)?;
        }
        let prog = program(&grid.project, grid.sequence, &mut self.media, canvas, decode, false, &Default::default())?;
        if let Some(g) = self.grid.as_mut() {
            g.page = grid.tiles.first().map(|t| (t.key - 1) / layout).unwrap_or(0);
            g.tiles = grid.tiles;
            g.runs = grid.runs;
            g.canvas = canvas;
        }
        Ok(Some(prog))
    }

    /// OpenMulticamGrid.
    pub(super) fn open_multicam_grid(&mut self, o: &v1::OpenMulticamGrid) -> Result<(u64, String)> {
        if o.close {
            if let Some(clip) = self.grid_shown().and_then(|g| g.clip) {
                // A group's own grid: the source monitor back to its one angle, where it is.
                self.grid = None;
                self.on_monitor(v1::MonitorRole::Source, |c| c.replay_clip(clip))?;
                self.send_overlay(v1::MonitorRole::Source);
            } else if self.grid_shown().is_some() {
                self.set_gang(false)?;
                self.grid = None;
                self.send_overlay(v1::MonitorRole::Source);
            }
            self.grid = None;
            return Ok((0, json!({"open": false}).to_string()));
        }
        if o.clip != 0 {
            return self.open_clip_grid(o.clip, if o.layout == 0 { 9 } else { o.layout }, o.page);
        }
        let seq = if o.sequence != 0 { o.sequence } else { self.record_sequence().ok_or_else(|| anyhow!(tx!("the record monitor plays no sequence: open one first")))? };
        ensure!(self.record_sequence() == Some(seq), tx!("the record monitor must have sequence {seq} open to gang the grid to it"));
        let layout = if o.layout == 0 { 9 } else { o.layout };
        self.show_grid(seq, layout, o.page)?;
        Ok((0, self.grid_json(None)?.to_string()))
    }

    /// The grid made and played on the source monitor at the record monitor's frame,
    /// ganged to it.
    fn show_grid(&mut self, seq: u64, layout: u32, page: u32) -> Result<()> {
        let canvas = {
            let p = self.editing.playing()?;
            p.sequence(seq)?.format().size.unwrap_or((1920, 1080))
        };
        let grid = {
            let p = self.editing.playing()?;
            let media = &mut self.media;
            mg::build(p, seq, layout, page, canvas, |p, c| Self::picture_length(media, p, c))?
        };
        let prog = program(&grid.project, grid.sequence, &mut self.media, canvas, decode_config(Default::default()), false, &Default::default())?;
        let at = self.on_monitor(v1::MonitorRole::Record, |c| c.session().map(|s| s.transport.frame()))?;
        self.set_gang(false)?;
        self.on_monitor(v1::MonitorRole::Source, |c| c.start(prog, at))?;
        let serial = self.source_serial().unwrap_or(0);
        self.grid = Some(GridView { sequence: seq, clip: None, layout, page: grid.tiles.first().map(|t| (t.key - 1) / layout).unwrap_or(0), tiles: grid.tiles, runs: grid.runs, canvas, serial });
        self.set_gang(true)?;
        self.send_overlay(v1::MonitorRole::Source);
        Ok(())
    }

    /// After an edit: the grid's outline again, and a new grid if the runs it was made
    /// from changed (a piece moved, trimmed or slipped; switches keep them).
    pub(super) fn grid_after_edit(&mut self) {
        let Some(g) = self.grid_shown() else { return };
        if g.clip.is_some() {
            // A group's own grid: made again with the clip when it changes (clip_program);
            // its outline follows the default angle.
            self.send_overlay(v1::MonitorRole::Source);
            return;
        }
        let (seq, layout, page, runs) = (g.sequence, g.layout, g.page, g.runs.clone());
        let now = self.editing.playing().ok().and_then(|p| mg::runs(p, seq).ok());
        match now {
            Some(r) if r != runs && !r.is_empty() => {
                if let Err(e) = self.show_grid(seq, layout, page) {
                    eprintln!("the multicam grid: {e:#}");
                }
            }
            _ => self.send_overlay(v1::MonitorRole::Source),
        }
    }

    /// The outline marks over the source monitor for the cut.
    pub(super) fn grid_marks(&self) -> Vec<compositor::overlay::Mark> {
        let Some(g) = self.grid_shown() else { return Vec::new() };
        let Ok(p) = self.editing.playing() else { return Vec::new() };
        if let Some(clip) = g.clip {
            // A group's own grid: its default angle's tile, all the way along.
            let Ok(name) = Self::default_angle_name(p, clip) else { return Vec::new() };
            let width = 6.0 * g.canvas.1 as f32 / 1080.0;
            return mg::outline_marks(&g.tiles, &[(0, i64::MAX / 4, name)], 1, width, CUT);
        }
        let Ok(s) = p.sequence(g.sequence) else { return Vec::new() };
        let runs = p.angle_runs(g.sequence, "video").unwrap_or_default();
        let width = 6.0 * g.canvas.1 as f32 / 1080.0;
        let colour = if self.editing.in_preview() { PREVIEW } else { CUT };
        mg::outline_marks(&g.tiles, &runs, s.frame(), width, colour)
    }

    /// MulticamGridQuery.
    pub(super) fn multicam_grid_query(&mut self, q: &v1::MulticamGridQuery) -> Result<Value> {
        if q.sequence == 0 {
            return self.grid_json(None);
        }
        let layout = if q.layout == 0 { 9 } else { q.layout };
        self.grid_json(Some((q.sequence, layout, q.page)))
    }

    fn grid_json(&mut self, asked: Option<(u64, u32, u32)>) -> Result<Value> {
        if let (None, Some(g)) = (asked, self.grid_shown().filter(|g| g.clip.is_some())) {
            // A group's own grid in the source monitor.
            let (clip, layout, page, canvas) = (g.clip.expect("a clip's grid"), g.layout, g.page, g.canvas);
            let tiles: Vec<Value> = g
                .tiles
                .iter()
                .map(|t| json!({"key": t.key, "angle": t.angle, "rect": [t.rect[0] / canvas.0 as f32, t.rect[1] / canvas.1 as f32, t.rect[2] / canvas.0 as f32, t.rect[3] / canvas.1 as f32], "sound_only": t.sound_only}))
                .collect();
            let p = self.editing.playing()?;
            let angles: Vec<String> = p.angles(clip)?.into_iter().map(|a| a.name).collect();
            let pages = (angles.len() as u32).div_ceil(layout).max(1);
            let name = p.object(clip).ok().and_then(|o| match o.props.get("editbrain.name") {
                Some(timeline::Value::Text(t)) => Some(t.clone()),
                _ => None,
            });
            return Ok(json!({"open": true, "source": true, "sequence": 0, "group": clip, "group_name": name, "layout": layout, "page": page, "pages": pages,
                             "angles": angles, "tiles": tiles, "coverage": {}, "cut": [], "shown": Self::default_angle_name(p, clip)?}));
        }
        let open = self.grid_shown().is_some();
        let (seq, layout, page) = match (asked, self.grid_shown()) {
            (Some(a), _) => a,
            (None, Some(g)) => (g.sequence, g.layout, g.page),
            (None, None) => return Ok(json!({"open": false})),
        };
        let p = self.editing.playing()?;
        let canvas = p.sequence(seq)?.format().size.unwrap_or((1920, 1080));
        let frame = p.sequence(seq)?.frame();
        let runs = mg::runs(p, seq)?;
        let group = runs.first().map(|r| r.group).ok_or_else(|| anyhow!(tx!("sequence {seq} plays no multicam group")))?;
        let angles: Vec<String> = p.angles(group)?.into_iter().map(|a| a.name).collect();
        let pages = (angles.len() as u32).div_ceil(layout).max(1);
        let page = page.min(pages - 1);
        let mut coverage = serde_json::Map::new();
        let mut sound_only = std::collections::HashSet::new();
        let media = &mut self.media;
        for a in &angles {
            let pieces = mg::angle_pieces(p, &runs, a, frame, &mut |p, c| Self::picture_length(media, p, c));
            if pieces.is_empty() {
                sound_only.insert(a.clone());
            }
            coverage.insert(a.clone(), json!(pieces.iter().map(|pc| [pc.start / frame, pc.end / frame]).collect::<Vec<_>>()));
        }
        let tiles: Vec<Value> = angles
            .iter()
            .enumerate()
            .skip((page * layout) as usize)
            .take(layout as usize)
            .enumerate()
            .map(|(n, (i, a))| {
                let r = mg::tile_rect(layout, n as u32, canvas);
                json!({"key": i + 1, "angle": a, "rect": [r[0] / canvas.0 as f32, r[1] / canvas.1 as f32, r[2] / canvas.0 as f32, r[3] / canvas.1 as f32], "sound_only": sound_only.contains(a)})
            })
            .collect();
        let cut: Vec<Value> = p.angle_runs(seq, "video")?.into_iter().map(|(a, b, n)| json!([a / frame, b / frame, n])).collect();
        let name = p.object(group).ok().and_then(|o| match o.props.get("editbrain.name") {
            Some(timeline::Value::Text(t)) => Some(t.clone()),
            _ => None,
        });
        Ok(json!({"open": open, "sequence": seq, "group": group, "group_name": name, "layout": layout, "page": page, "pages": pages,
                  "angles": angles, "tiles": tiles, "coverage": coverage, "cut": cut}))
    }
}
