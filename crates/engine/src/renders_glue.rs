//! Timeline renders in the engine (RenderTimeline, DeleteRenders, GetRenderBar): the
//! render cache of the open project, render jobs for a sequence's stretches, renders laid
//! over what a sequence plays, and the render bar. See renders.rs for what a render is.
//!
//! A child module of the controller, so it reaches its insides.

use text::tx;
use std::collections::{HashMap, HashSet};
use std::path::PathBuf;
use std::sync::Arc;
use std::time::{Duration, Instant};

use anyhow::{Context, Result, anyhow, ensure};
use api::v1;
use cache::clip::Clip;
use compositor::LayerSpec;
use serde_json::{Value, json};
use transport::Layer;

use super::{Controller, DEFAULT_CANVAS, LayerMeta, Program, PROJECT_LIBRARY, PROJECT_VIEW};
use crate::playback::LayerInfo;
use crate::renders::{self, Cache, Stretch};

// Calibrated by a stress test (grids of N HD DNxHR HQ layers, up to 36,
// on a Xeon W-2123 and RTX 2080 Ti, from originals on local disk): 12
// played clean, 14 dropped half their frames, and a blur on every layer changed nothing
// (decoding is the limit, not the GPU). Until System analytics measures each machine.
//
/// The share of the decode threads' time, as playback with every thread busy costs it,
/// past which a stretch may drop frames (yellow), and will (red): 11 and 13 HD layers.
const DECODE_MAY: f64 = 0.8;
const DECODE_WILL: f64 = 0.95;
/// The share of a media location's read speed past which a stretch read from it may
/// drop frames, and will (where its speed is known).
const READ_MAY: f64 = crate::analytics::READS;
const READ_WILL: f64 = 1.0;
/// The share of a frame interval the GPU's estimate may take before a stretch may drop
/// frames, and will.
const GPU_MAY: f64 = 0.8;
const GPU_WILL: f64 = 1.2;
/// The GPU's time per canvas pixel: compositing a layer, and an effect on it (blur, a
/// mask, a matte, an adjustment layer), nanoseconds.
const NS_LAYER: f64 = 0.2;
const NS_EFFECT: f64 = 0.5;
/// One thread's time to decode a pixel with every thread decoding (they slow each other:
/// an HD DNxHR HQ frame measured alone at 7 to 17 ms costs about 25 in a full grid), ns:
/// the least a kind's cost is taken as.
const NS_DECODE: f64 = 12.0;

/// What a sequence's picture is before renders are laid over it: its layers and their
/// specs, its canvas and rate.
pub(super) struct StackView {
    pub layers: Vec<Layer>,
    pub specs: Vec<LayerSpec>,
    pub canvas: (u32, u32),
    pub rate: media::time::Rate,
    /// Each layer's timeline track.
    pub tracks: Vec<u64>,
    /// Items playing from their optical flow file, or waiting for it (flow.rs).
    pub flow: Vec<crate::flow::Use>,
}

/// What a playing sequence's view was built from (Making::built).
#[derive(Clone, PartialEq)]
pub(super) struct Built {
    pub sequence: u64,
    pub working: (u64, u32),
    pub asked: (u32, u32),
    pub silent: std::collections::BTreeSet<u64>,
    pub off: std::collections::BTreeSet<u64>,
}

impl StackView {
    /// The optical flow files frames [a, b) play from that are not made yet.
    fn flow_waiting(&self, a: i64, b: i64) -> Vec<String> {
        self.flow.iter().filter(|u| !u.made && u.from < b && u.to > a).map(|u| u.name.clone()).collect()
    }

    /// Whether frames [a, b) play from an optical flow file made.
    fn flow_made(&self, a: i64, b: i64) -> bool {
        self.flow.iter().any(|u| u.made && u.from < b && u.to > a)
    }
}

/// Preferences (shell settings the engine reads): background rendering on (true unless
/// false), and how long after the picture stops or an edit it starts, seconds.
pub(super) const BACKGROUND: &str = "renders.background";
pub(super) const BACKGROUND_DELAY: &str = "renders.background_delay";
const DELAY_SECONDS: f64 = 3.0;

/// Renders being made: each job's stretch's name, where it goes and its sequence.
#[derive(Default)]
pub(super) struct Making {
    pub jobs: HashMap<u64, (String, PathBuf, u64)>,
    /// The project the cache was read for.
    pub project: Option<PathBuf>,
    pub version: u64,
    /// The playing sequence as last built (before renders), and which: a stretch is
    /// named from it only when frames drop there.
    pub playing: Option<(u64, Arc<StackView>)>,
    /// What `playing` was built from (sequence_program): while the project, the canvas
    /// asked for and the tracks silenced or with their automation off are the same, it
    /// is the sequence's view still, and the render bar and background rendering use it
    /// as it is. Everything that changes what plays builds it again (follow_timeline), so
    /// this is the one place that says the view has changed.
    pub built: Option<Built>,
    /// The stretches of a view, named: kept while the view is the same one (a name is a
    /// hash of each layer's look in its stretch, most of the render bar's answer on a
    /// long sequence).
    pub named: Option<(Arc<StackView>, Vec<Stretch>)>,
    /// Stretches where frames were late when they played: they need rendering, whatever
    /// the estimate said.
    pub dropped: HashSet<String>,
    /// The playing session's late ticks as last read.
    pub late_seen: Option<u64>,
    /// When the picture last moved, and the project last changed (its version).
    pub moved: Option<Instant>,
    pub changed: Option<(u64, Instant)>,
    /// What background rendering last planned for: nothing changed, nothing to plan.
    pub planned: Option<(u64, u64, u64, usize)>,
    /// Background rendering's jobs.
    pub background: HashSet<u64>,
    /// Each sequence's claim as last written: the renders it uses, and when.
    pub claimed: HashMap<u64, (Vec<String>, i64)>,
    /// When the cache was last cleaned up.
    pub cleaned: Option<Instant>,
    /// A clean-up waiting for a yes: its bytes, what it would delete (said), and which.
    pub ask: Option<(u64, Vec<String>, Vec<String>)>,
    /// The render cache's drive is too full to render on.
    pub low_space: bool,
    /// The project's own library was still being looked for when the cache was read: its
    /// folders are read again until it is found, or renders would go elsewhere.
    pub library_missing: bool,
}

/// How often the cache is cleaned up while the picture is still, and a claim renewed.
const CLEAN_EVERY: Duration = Duration::from_secs(300);
const RENEW_EVERY: i64 = 600;

impl Controller {
    /// The open project's render folders: each online part of its library's `renders`,
    /// this machine's part first (where new renders go). None with no project.
    fn render_dirs(&self) -> Vec<PathBuf> {
        let mut dirs = Vec::new();
        let library = self.editing.view_value(PROJECT_VIEW, PROJECT_LIBRARY).and_then(|v| v.as_str().map(str::to_owned)).filter(|id| crate::libraries::dir(id).is_ok());
        // Only a project with a library of its own: for one without, project_library makes
        // a new library each time it is asked (for ingest, which then keeps it), and the
        // renders would go into a new, empty one at every opening.
        // The library's parts found once, for both: where new renders go (this machine's
        // part, as ingest would choose it: project_library) and where they are looked for.
        let parts = library.as_deref().map(crate::libraries::parts_of).unwrap_or_default();
        if let (Some(library), Some(path)) = (&library, self.editing.path())
            && !self.settings.storage().is_empty()
        {
            let project = ingest::names::file_stem(&path.file_stem().map(|s| s.to_string_lossy().into_owned()).unwrap_or_default(), "project");
            if let Ok(own) = self.own_part_among(parts.clone(), library, &project, 0) {
                dirs.push(own.join(renders::RENDERS));
            }
        }
        if library.is_some() {
            for p in parts.into_iter().filter(|p| p.online) {
                let d = p.dir.join(renders::RENDERS);
                if !dirs.contains(&d) {
                    dirs.push(d);
                }
            }
        }
        // A project with no library of its own (its media all in other libraries, no
        // media location to make one in): beside the project file.
        if dirs.is_empty()
            && let Some(path) = self.editing.path()
        {
            let stem = ingest::names::file_stem(&path.file_stem().map(|s| s.to_string_lossy().into_owned()).unwrap_or_default(), "project");
            if let Some(dir) = path.parent() {
                dirs.push(dir.join(format!("{stem} Renders")));
            }
        }
        dirs
    }

    /// Optical flow (flow.rs) on the controller's tick: the file being made followed, the
    /// next started while nothing plays (in the background as renders are: only those
    /// asked for with background rendering off), in the render folders. One made goes
    /// into the render cache, and what plays is built again.
    pub(super) fn follow_flow(&mut self, moving: bool) {
        let background = self.background_on();
        // The render cache's folders (asked once a project: render_dirs makes a project
        // with no library of its own a new one each time).
        self.render_cache();
        crate::flow::set_dirs(&self.renders.dirs);
        let f = crate::flow::follow(moving, background);
        if f.changed {
            self.making.version += 1;
        }
        if f.made {
            for (name, path) in crate::flow::made_files() {
                if self.renders.get(&name).is_none() {
                    self.renders.add(&name, path);
                }
            }
            if let Err(e) = self.follow_timeline() {
                eprintln!("optical flow: {e:#}");
            }
        }
    }

    /// The render cache, read afresh when the project changes.
    pub(super) fn render_cache(&mut self) -> &mut Cache {
        let project = self.editing.path().map(|p| p.to_path_buf());
        // Renders made away copied beside the project: its folders read again, and what
        // plays built with them.
        let came = crate::project_copies::RENDERS_CAME.swap(false, std::sync::atomic::Ordering::Relaxed);
        if came {
            self.making.version += 1;
        }
        if self.making.project != project || came || self.making.library_missing {
            self.making.project = project.clone();
            self.making.library_missing = self.editing.view_value(PROJECT_VIEW, PROJECT_LIBRARY).and_then(|v| v.as_str().map(str::to_owned)).is_some_and(|id| crate::libraries::dir(&id).is_err());
            let t0 = Instant::now();
            let dirs = if project.is_some() { self.render_dirs() } else { Vec::new() };
            let found = t0.elapsed().as_secs_f64();
            self.renders = if project.is_some() { Cache::read(dirs) } else { Cache::default() };
            if t0.elapsed().as_secs_f64() >= 0.25 {
                eprintln!("slow: the render cache: its folders found in {found:.2} s, read in {:.2} s ({} renders)", t0.elapsed().as_secs_f64() - found, self.renders.have.len());
            }
        }
        &mut self.renders
    }

    /// Sequence `id` as it plays here, before renders: built as the monitor builds it (its
    /// silent tracks and automation as set), at the canvas it plays at.
    pub(super) fn stack_view(&mut self, id: u64) -> Result<StackView> {
        let asked = self.session.as_ref().filter(|s| s.sequence == Some(id)).map_or(DEFAULT_CANVAS, |s| s.asked);
        let decode = self.session.as_ref().map_or_else(|| super::decode_config(Default::default()), |s| s.decode);
        let silent = self.editing.silent_tracks(id);
        let off = self.editing.automation_off(id);
        // The project is read where it is: a copy of all of it for each asking was a tenth
        // of a second of the render bar's answer on a long sequence.
        let prog = if off.is_empty() {
            super::program(self.editing.playing()?, id, &mut self.media, asked, decode, true, &silent)?
        } else {
            let p = crate::playback::without_track_keys(self.editing.playing()?, &off);
            super::program(&p, id, &mut self.media, asked, decode, true, &silent)?
        };
        Ok(StackView { tracks: prog.shape.iter().map(|l| l.track).collect(), layers: prog.layers, specs: prog.specs, canvas: prog.canvas, rate: prog.rate, flow: prog.flow })
    }

    /// Sequence `id`'s view for the render bar and for planning: the one it plays from
    /// when that was built from what the sequence is now, else built here.
    pub(super) fn view_now(&mut self, id: u64) -> Result<Arc<StackView>> {
        let asked = self.session.as_ref().filter(|s| s.sequence == Some(id)).map(|s| s.asked);
        if let (Some(asked), Some(b), Some((pid, view))) = (asked, &self.making.built, &self.making.playing)
            && *pid == id
            && *b == (Built { sequence: id, working: self.editing.working(), asked, silent: self.editing.silent_tracks(id), off: self.editing.automation_off(id) })
        {
            return Ok(view.clone());
        }
        Ok(Arc::new(self.stack_view(id)?))
    }

    /// Every stretch of a view, named: kept while the view is the same one.
    fn named_all(&mut self, view: &Arc<StackView>, len: i64) -> Vec<Stretch> {
        if let Some((v, named)) = &self.making.named
            && Arc::ptr_eq(v, view)
        {
            return named.clone();
        }
        let named = Self::named_stretches(view, 0, len);
        self.making.named = Some((view.clone(), named.clone()));
        named
    }

    /// `v` with the item renders there are laid in: what it would cost to play.
    fn with_items(&mut self, v: &StackView) -> StackView {
        let mut out = StackView { layers: v.layers.clone(), specs: v.specs.clone(), canvas: v.canvas, rate: v.rate, tracks: v.tracks.clone(), flow: v.flow.clone() };
        let came = self.lay_items(&mut out.layers, &mut out.specs, v.canvas, v.rate);
        for (at, from) in came {
            let t = out.tracks.get(from).copied().unwrap_or(0);
            out.tracks.insert(at, t);
        }
        out
    }

    /// An item render's clip (its picture and its alpha element), opened once.
    fn item_clip(&mut self, path: &PathBuf, rate: media::time::Rate, canvas: (u32, u32)) -> Result<Arc<Clip>> {
        if let Some(c) = self.render_clips.get(path) {
            return Ok(c.clone());
        }
        let id = self.media.next_id();
        let c = Arc::new(renders::open_item(path, id, rate, canvas)?);
        self.render_clips.insert(path.clone(), c.clone());
        Ok(c)
    }

    /// The item renders there are of `layers`, laid in (renders::apply_items): the places
    /// of the layers that came in, and the layers they came from.
    fn lay_items(&mut self, layers: &mut Vec<Layer>, specs: &mut Vec<LayerSpec>, canvas: (u32, u32), rate: media::time::Rate) -> Vec<(usize, usize)> {
        self.lay_items_using(layers, specs, canvas, rate).0
    }

    /// `lay_items`, and the item renders it used.
    fn lay_items_using(&mut self, layers: &mut Vec<Layer>, specs: &mut Vec<LayerSpec>, canvas: (u32, u32), rate: media::time::Rate) -> (Vec<(usize, usize)>, Vec<String>) {
        self.render_cache();
        if self.renders.have.is_empty() {
            return (Vec::new(), Vec::new());
        }
        let mut used = Vec::new();
        let mut opened: HashMap<String, Option<Arc<Clip>>> = HashMap::new();
        let mut get = |h: &str| -> Option<Arc<Clip>> {
            if let Some(c) = opened.get(h) {
                return c.clone();
            }
            let path = self.renders.get(h).cloned();
            // Only item renders have an alpha element beside them.
            let c = path.filter(|p| p.with_extension("alpha.mov").exists()).and_then(|p| self.item_clip(&p, rate, canvas).map_err(|e| eprintln!("item render {}: {e:#}", p.display())).ok());
            if c.is_some() {
                used.push(h.to_string());
            }
            opened.insert(h.to_string(), c.clone());
            c
        };
        let came = renders::apply_items(layers, specs, canvas, rate, &mut get);
        (came, used)
    }

    /// The stretches of frames [from, to) of a view, named.
    fn named_stretches(v: &StackView, from: i64, to: i64) -> Vec<Stretch> {
        let cuts = renders::cuts(&v.layers);
        let mut drawn = HashMap::new();
        let naming = renders::Naming::of(&v.layers, &v.specs);
        renders::stretches(&v.layers, &cuts, from, to).into_iter().map(|(a, b)| Stretch { from: a, to: b, hash: renders::hash_in(&v.layers, v.canvas, v.rate, a, b, &mut drawn, &naming) }).collect()
    }

    /// A render's clip, opened once.
    fn render_clip(&mut self, path: &PathBuf, rate: media::time::Rate, canvas: (u32, u32)) -> Result<Arc<Clip>> {
        if let Some(c) = self.render_clips.get(path) {
            return Ok(c.clone());
        }
        let id = self.media.next_id();
        let c = Arc::new(renders::open(path, id, rate, canvas)?);
        self.render_clips.insert(path.clone(), c.clone());
        Ok(c)
    }

    /// Renders laid over what sequence `id` plays (`prog`, as built): each rendered
    /// stretch plays from its render.
    pub(super) fn lay_renders(&mut self, id: u64, prog: &mut Program) {
        self.render_cache();
        let Some(len) = prog.length else { return };
        let view = Arc::new(StackView { layers: prog.layers.clone(), specs: prog.specs.clone(), canvas: prog.canvas, rate: prog.rate, tracks: prog.shape.iter().map(|l| l.track).collect(), flow: prog.flow.clone() });
        self.making.playing = Some((id, view.clone()));
        // The optical flow files it plays from are renders it uses (claimed).
        let flow_used: Vec<String> = prog.flow.iter().filter(|u| u.made).map(|u| u.name.clone()).collect();
        // Naming every stretch costs: done only when there are renders to find (an edit
        // previewed every refresh must stay quick).
        if self.renders.have.is_empty() && flow_used.is_empty() {
            return;
        }
        let named = Self::named_stretches(&view, 0, len);
        let mut found = Vec::new();
        let mut found_hashes = Vec::new();
        for st in named {
            let Some(path) = self.renders.get(&st.hash).cloned() else { continue };
            match self.render_clip(&path, prog.rate, prog.canvas) {
                Ok(c) if c.descriptor.width == prog.canvas.0 && c.descriptor.height == prog.canvas.1 && c.frames() >= st.to - st.from => {
                    found.push((st.from, st.to, c));
                    found_hashes.push(st.hash.clone());
                }
                Ok(_) => {}
                Err(e) => eprintln!("render {}: {e:#}", path.display()),
            }
        }
        // Item renders first (each above its own layer), then stretches over all.
        let (came, mut used) = self.lay_items_using(&mut prog.layers, &mut prog.specs, prog.canvas, prog.rate);
        used.extend(found_hashes);
        used.extend(flow_used);
        self.note_claim(id, used);
        for (at, from) in came {
            let src = prog.shape.get(from).map_or(0, |l| l.track);
            let spec = prog.specs[at];
            prog.meta.insert(at, LayerMeta { media_id: 0, path: PathBuf::from(renders::ITEM_LAYER), fit: spec.placement, track: src });
            prog.shape.insert(at, LayerInfo { track: src, spec });
        }
        let n = renders::apply(&mut prog.layers, &mut prog.specs, &found);
        if n > 0 {
            let spec = *prog.specs.last().expect("the renders' layer");
            prog.meta.push(LayerMeta { media_id: 0, path: PathBuf::from(renders::LAYER), fit: spec.placement, track: 0 });
            prog.shape.push(LayerInfo { track: 0, spec });
        }
    }

    /// The range [from, to) of sequence `id` in frames, from flicks (to 0: its end).
    fn frame_range(&self, id: u64, from: i64, to: i64, len: i64) -> Result<(i64, i64)> {
        let seq = self.editing.playing()?.sequence(id)?;
        let frame = timeline::time::frame_flicks(seq.rate.0, seq.rate.1).ok_or_else(|| anyhow!(tx!("rate {num}/{den} is not a whole number of flicks", num = seq.rate.0, den = seq.rate.1)))?;
        let a = from.max(0).div_euclid(frame);
        let b = if to <= 0 { len } else { (to + frame - 1).div_euclid(frame).min(len) };
        Ok((a, b))
    }

    /// RenderTimeline: the stretches of the range not rendered, each a job in the render
    /// queue writing its render.
    pub(super) fn render_timeline(&mut self, x: &v1::RenderTimeline) -> Result<Value> {
        ensure!(x.sequence != 0, tx!("RenderTimeline needs a sequence"));
        self.follow_renders();
        self.editing.ensure_named(&x.sequence.to_string(), false)?;
        // Asked for by a person, who waits for it: a library it uses that is not where it
        // was (a project opened from a travel drive, its home away) is waited for, as the
        // commands on a library by name wait (libraries::patiently); not while the picture
        // moves, which a search must never hold up. Its media looked for without waiting
        // before (as the sequence played) is looked for again, and the render cache's
        // folders read again if its own library was among them.
        let build = |c: &mut Self| -> Result<_> {
            c.media.forget_missing();
            c.render_cache();
            let view = c.stack_view(x.sequence)?;
            let missing = sequence_libraries(c.editing.playing()?, x.sequence).into_iter().find_map(|l| crate::libraries::dir(&l).err().map(|e| (l, e)));
            Ok((view, missing))
        };
        let (view, missing) = if self.picture_moving() { build(self)? } else { crate::libraries::patiently(|| build(self))? };
        // Not found: said, not answered with nothing rendered and no reason.
        if let Some((library, e)) = missing {
            let why = if ingest::locations::searching() { format!("library {library} is still being looked for; ask again in a moment") } else { format!("{e:#}") };
            return Err(crate::editing::Refused(format!("not rendered: {why}")).into());
        }
        ensure!(!self.renders.dirs.is_empty(), tx!("no render cache: this project has no library to keep renders in (add a media location)"));
        let len = view.layers.iter().map(Layer::end).max().unwrap_or(0);
        let (a, b) = self.frame_range(x.sequence, x.from, x.to, len)?;
        // Whole stretches, from edit point to edit point, so each is named as the bar
        // and playback name it.
        let bar = if x.needing { Some(self.bar_states(&view, 0, len)) } else { None };
        let busy: HashSet<String> = self.making.jobs.values().map(|j| j.0.clone()).collect();
        // Background rendering's jobs still to finish, by stretch.
        let live: Vec<u64> = self.renderer.jobs().iter().filter(|j| !j.finished()).map(|j| j.id).collect();
        let theirs: HashMap<String, u64> = self.making.jobs.iter().filter(|(id, _)| self.making.background.contains(id) && live.contains(id)).map(|(id, j)| (j.0.clone(), *id)).collect();
        let seq = self.editing.playing()?.sequence(x.sequence)?;
        let (name, aspect) = (seq.name.clone(), seq.format().aspect);
        let (mut queued, mut rendered, mut jobs) = (0, 0, Vec::new());
        // Optical flow files where the range plays from them: made first (a stretch's
        // render waits for them, else it would be of the nearest frames).
        let flow = view.flow_waiting(a, b);
        if !flow.is_empty() {
            queued += crate::flow::hurry(&flow);
            self.making.version += 1;
        }
        for st in Self::named_stretches(&view, 0, len).into_iter().filter(|s| s.from < b && s.to > a) {
            if !view.flow_waiting(st.from, st.to).is_empty() {
                continue;
            }
            if self.renders.get(&st.hash).is_some() {
                rendered += 1;
                continue;
            }
            // One plain picture plays as it is: a render of it would be a copy.
            if renders::plain(&view.layers, &view.specs, st.from, st.to) {
                continue;
            }
            // Background rendering's own, still going: asked for now, so turning
            // background rendering off doesn't take it back. Being canceled: one anew.
            if let Some(&id) = theirs.get(&st.hash) {
                if self.renderer.promote(id) {
                    self.making.background.remove(&id);
                    jobs.push(id);
                    queued += 1;
                    continue;
                }
            } else if busy.contains(&st.hash) {
                continue;
            }
            if let Some(bar) = &bar
                && !bar.iter().any(|(f, t, s, _)| *f < st.to && *t > st.from && (*s == "may" || *s == "will"))
            {
                continue;
            }
            jobs.push(self.queue_stretch(&view, &st, &name, aspect, x.sequence, false)?);
            queued += 1;
        }
        Ok(json!({"queued": queued, "rendered": rendered, "jobs": jobs}))
    }

    /// A job in the render queue writing stretch `st`'s render; its id.
    fn queue_stretch(&mut self, view: &StackView, st: &Stretch, name: &str, aspect: (i64, i64), sequence: u64, background: bool) -> Result<u64> {
        self.room_to_render()?;
        let path = self.renders.new_path(&st.hash)?;
        let picture = crate::output::Picture { layers: view.layers.clone(), specs: view.specs.clone(), canvas: view.canvas, size: view.canvas, reframe: compositor::Reframe::Fit, rate: view.rate, from: st.from, to: st.to, aspect, alpha: false, working: crate::colour::Working::default() };
        let work = crate::output::Work { tracks: Vec::new(), gains: Vec::new(), from: 0, to: 0, picture: Some(picture), preset: crate::output::timeline_preset(), path: path.clone(), stills: Vec::new() };
        let job = self.renderer.add_as(name, work, String::new(), background);
        self.making.jobs.insert(job, (st.hash.clone(), path, sequence));
        if background {
            self.making.background.insert(job);
        }
        Ok(job)
    }

    /// RenderItems: each item's chunks not rendered, each a job writing its picture and
    /// its alpha.
    pub(super) fn render_items(&mut self, x: &v1::RenderItems) -> Result<Value> {
        ensure!(x.sequence != 0, tx!("RenderItems needs a sequence"));
        ensure!(!x.items.is_empty(), tx!("RenderItems needs items"));
        self.render_cache();
        ensure!(!self.renders.dirs.is_empty(), tx!("no render cache: this project has no library to keep renders in (add a media location)"));
        let view = self.stack_view(x.sequence)?;
        let seq = self.editing.playing()?.sequence(x.sequence)?.clone();
        let frame = timeline::time::frame_flicks(seq.rate.0, seq.rate.1).context(tx!("the sequence's rate"))?;
        let busy: HashSet<String> = self.making.jobs.values().map(|j| j.0.clone()).collect();
        let (mut queued, mut rendered, mut skipped, mut jobs) = (0, 0, 0, Vec::new());
        let mut asked: HashSet<String> = HashSet::new();
        let mut drawn = HashMap::new();
        for id in &x.items {
            let Some((track, item)) = seq.tracks.iter().find_map(|t| t.items.iter().find(|i| i.id == *id).map(|i| (t, i))) else { anyhow::bail!(tx!("item {id} is not in this sequence")) };
            ensure!(track.kind == timeline::TrackKind::Video, tx!("item {id} is sound: only picture is rendered"));
            let (s, e) = (item.start.div_euclid(frame), (item.start + item.dur).div_euclid(frame));
            let mut any = false;
            for (i, l) in view.layers.iter().enumerate() {
                if view.tracks.get(i) != Some(&track.id) {
                    continue;
                }
                let spec = view.specs[i];
                for p in l.pieces.iter().filter(|p| p.at < e && p.at + p.len > s) {
                    if !renders::item_renderable(p, &spec) {
                        continue;
                    }
                    any = true;
                    for k in renders::chunks_of(p) {
                        let hash = renders::chunk_hash(p, &spec, view.canvas, view.rate, k, &mut drawn);
                        if self.renders.get(&hash).is_some() {
                            rendered += 1;
                            continue;
                        }
                        if busy.contains(&hash) || !asked.insert(hash.clone()) {
                            continue;
                        }
                        self.room_to_render()?;
                        let q = renders::chunk_piece(p, k);
                        let path = self.renders.new_path(&hash)?;
                        let picture = crate::output::Picture {
                            layers: vec![Layer { pieces: vec![q.clone()] }],
                            specs: vec![renders::render_spec(&spec)],
                            canvas: view.canvas,
                            size: view.canvas,
                            reframe: compositor::Reframe::Fit,
                            rate: view.rate,
                            from: q.at,
                            to: q.at + q.len,
                            aspect: seq.format().aspect,
                            alpha: true, working: crate::colour::Working::default(),
                        };
                        let work = crate::output::Work { tracks: Vec::new(), gains: Vec::new(), from: 0, to: 0, picture: Some(picture), preset: crate::output::timeline_preset(), path: path.clone(), stills: Vec::new() };
                        let job = self.renderer.add(&seq.name, work, "item render".into());
                        self.making.jobs.insert(job, (hash, path, x.sequence));
                        jobs.push(job);
                        queued += 1;
                    }
                }
            }
            if !any {
                skipped += 1;
            }
        }
        Ok(json!({"queued": queued, "rendered": rendered, "skipped": skipped, "jobs": jobs}))
    }

    /// Whether an item's OpenFX effects show when it plays: its item render made, or a
    /// timeline render over all of it (None: it is not in the record monitor's sequence).
    pub(super) fn ofx_shown(&mut self, item: u64) -> Option<bool> {
        let seq = self.on_monitor(v1::MonitorRole::Record, |c| c.session.as_ref().and_then(|s| s.sequence))?;
        let (track, a, b) = {
            let p = self.editing.playing().ok()?;
            let s = p.sequence(seq).ok()?;
            let frame = timeline::time::frame_flicks(s.rate.0, s.rate.1)?;
            let (t, i) = s.tracks.iter().find_map(|t| t.items.iter().find(|i| i.id == item).map(|i| (t, i)))?;
            (t.id, i.start.div_euclid(frame), (i.start + i.dur).div_euclid(frame))
        };
        self.render_cache();
        let view = self.stack_view(seq).ok()?;
        // Its stretches all rendered as they are.
        let named = Self::named_stretches(&view, a, b);
        if !named.is_empty() && named.iter().filter(|s| s.from < b && s.to > a).all(|s| self.renders.get(&s.hash).is_some()) {
            return Some(true);
        }
        // Else its own render: laid in, its layer's pieces there carry no effects.
        let laid = self.with_items(&view);
        let live = laid.layers.iter().zip(&laid.specs).enumerate().any(|(i, (l, spec))| laid.tracks.get(i) == Some(&track) && spec.after != 0 && l.pieces.iter().any(|p| p.at < b && p.at + p.len > a));
        Some(!live)
    }

    /// DeleteRenders: the renders of the range's stretches deleted.
    pub(super) fn delete_renders(&mut self, x: &v1::DeleteRenders) -> Result<Value> {
        ensure!(x.sequence != 0, tx!("DeleteRenders needs a sequence"));
        self.render_cache();
        let view = self.stack_view(x.sequence)?;
        let len = view.layers.iter().map(Layer::end).max().unwrap_or(0);
        let (a, b) = self.frame_range(x.sequence, x.from, x.to, len)?;
        let mut hashes: HashSet<String> = Self::named_stretches(&view, 0, len).into_iter().filter(|s| s.from < b && s.to > a).map(|s| s.hash).filter(|h| self.renders.get(h).is_some()).collect();
        // The item renders of the pieces there too.
        let mut drawn = HashMap::new();
        for (l, spec) in view.layers.iter().zip(&view.specs) {
            for p in l.pieces.iter().filter(|p| p.at < b && p.at + p.len > a && renders::item_renderable(p, spec)) {
                for k in renders::chunks_of(p) {
                    let h = renders::chunk_hash(p, spec, view.canvas, view.rate, k, &mut drawn);
                    if self.renders.get(&h).is_some() {
                        hashes.insert(h);
                    }
                }
            }
        }
        // Ones playing now are let go of first.
        for h in &hashes {
            if let Some(p) = self.renders.get(h).cloned() {
                self.render_clips.remove(&p);
            }
        }
        let n = hashes.len();
        let bytes = self.renders.delete(&hashes);
        if n > 0 {
            self.making.version += 1;
            self.follow_timeline()?;
        }
        Ok(json!({"deleted": n, "bytes": bytes}))
    }

    /// How each stretch of [a, b) would play live, with why: "may", "will", or "live".
    fn bar_states(&mut self, original: &StackView, a: i64, b: i64) -> Vec<(i64, i64, &'static str, String)> {
        // Stretches as named (the view before renders), costed as they would play (item
        // renders laid in).
        let ranges: Vec<(i64, i64)> = renders::stretches(&original.layers, &renders::cuts(&original.layers), a, b);
        let costed = self.with_items(original);
        let v = &costed;
        let frame_us = 1e6 * v.rate.den as f64 / v.rate.num as f64;
        let workers = self.session.as_ref().map_or_else(|| super::decode_config(Default::default()).workers, |s| s.decode.workers);
        let budget = crate::proxies::Budget {
            workers,
            frame_us,
            decode: super::DECODE_BUDGET,
            copy_bytes_per_us: self.settings.copy_mb_s.unwrap_or(super::COPY_MB_S),
            copy_layer: super::COPY_LAYER_BUDGET,
            copy_total: super::COPY_TOTAL_BUDGET,
        };
        let canvas_px = v.canvas.0 as f64 * v.canvas.1 as f64;
        // This machine's measurements (Settings ▸ System analytics), where there are some.
        let measured = self.analytics().cloned();
        let gpu_measured = measured.as_ref().and_then(|r| r.gpu.clone()).map(|g| {
            let scale = canvas_px / (g.canvas.0 as f64 * g.canvas.1 as f64).max(1.0);
            (g.layer_ms * scale, g.effect_ms * scale)
        });
        let locations: Vec<(std::path::PathBuf, f64)> = self
            .settings
            .media_locations
            .at
            .iter()
            .filter_map(|(n, at)| self.settings.location_read_mb_s.get(n).map(|mb| (at.clone(), *mb)))
            .filter(|(_, mb)| *mb > 0.0)
            .collect();
        let mut out = Vec::new();
        let mut per_clip: HashMap<cache::clip::ClipId, (f64, Option<(usize, f64)>, Vec<crate::proxies::Made>)> = HashMap::new();
        for (s, e) in ranges {
            let mut shown = Vec::new();
            let mut item_rendered = false;
            let mut gpu_ns = 0.0;
            let mut effects = 0;
            let mut gpu_ms = 0.0;
            // Automatic masks' pictures made on the CPU, refined ones taking tens of ms at
            // UHD, shared by the threads making them ahead (media::matte::images::ahead):
            // their share of a frame's time. A softened mask played at 4 frames a second
            // with the bar showing nothing.
            let mut matte_us = 0.0;
            // Bytes a second read from each location with a measured speed, by its index.
            let mut reads: HashMap<usize, f64> = HashMap::new();
            for (i, l) in v.layers.iter().enumerate() {
                let Some((clip, _)) = l.piece_at(s) else { continue };
                item_rendered |= clip.key.starts_with("render:");
                let spec = v.specs.get(i).copied();
                gpu_ns += canvas_px * NS_LAYER;
                gpu_ms += gpu_measured.map_or(0.0, |g| g.0);
                if let Some(sp) = spec
                    && (sp.effects != Default::default() || sp.mask != Default::default() || sp.matte.is_some() || sp.adjust)
                {
                    gpu_ns += canvas_px * NS_EFFECT;
                    gpu_ms += gpu_measured.map_or(0.0, |g| g.1);
                    effects += 1;
                }
                let d = clip.descriptor;
                if let Some(sp) = spec {
                    for src in sp.mask.sources() {
                        // A live automatic mask (a frozen one is Media: read from its file).
                        if matches!(src.kind, media::matte::SourceKind::Auto) {
                            matte_us += media::matte::images::make_cost_us(d.width as f64 * d.height as f64) / media::matte::images::AHEAD_THREADS as f64;
                        }
                    }
                }
                // What a clip costs to play is the same at every stretch it shows in: worked
                // out once for each clip (a long sequence asked it again at every cut, three
                // quarters of the bar's answer).
                let known = per_clip.entry(clip.id).or_insert_with(|| {
                    let cost = |c: &Clip, me: &Self| -> f64 {
                        if c.is_drawn() {
                            return 0.0;
                        }
                        let dd = c.descriptor;
                        let kind = match c.spec {
                            Some(spec) => format!("{}x{} {:?} {spec}", dd.width, dd.height, dd.format),
                            None => format!("{}x{} {:?}", dd.width, dd.height, dd.format),
                        };
                        // Measured with every thread decoding: a frame takes the threads' time
                        // over the frames a second they make together.
                        if let Some(k) = measured.as_ref().and_then(|r| r.kinds.get(&kind))
                            && k.plays() > 0.0
                        {
                            return workers as f64 * 1e6 / k.plays();
                        }
                        let busy = dd.width as f64 * dd.height as f64 * NS_DECODE / 1000.0;
                        me.settings.decode_us.get(&kind).copied().map_or(busy, |us| us.max(busy))
                    };
                    // Proxies count only where playback would use them (not with originals
                    // chosen for this media's location).
                    let originals = self.media.choice.mode_for(&clip.path) == cache::clip::ProxyMode::Off;
                    // Originals' bytes a second (proxies, where played, are local and small).
                    let read = (!clip.is_drawn()).then(|| locations.iter().position(|(p, _)| clip.path.starts_with(p))).flatten().map(|at| (at, clip.file_bytes_per_frame() * v.rate.num as f64 / v.rate.den as f64));
                    let made: Vec<crate::proxies::Made> = clip
                        .proxies()
                        .into_iter()
                        .filter(|p| !originals && p.made_chunks() > 0)
                        .filter_map(|p| p.spec.map(|spec| crate::proxies::Made { spec, size: (p.descriptor.width, p.descriptor.height), bytes: p.descriptor.bytes(), cost_us: cost(&p, self) }))
                        .collect();
                    (cost(&clip, self), read, made)
                });
                if let Some((at, bytes)) = known.1 {
                    *reads.entry(at).or_default() += bytes;
                }
                shown.push(crate::proxies::Shown { original: (d.width, d.height), bytes: d.bytes(), cost_us: known.0, screen: (d.width.min(v.canvas.0) / 2, d.height.min(v.canvas.1) / 2), fill: v.canvas, made: known.2.clone() });
            }
            let n = crate::proxies::needs(&shown, &budget);
            let gpu = if gpu_measured.is_some() { gpu_ms * 1000.0 / frame_us } else { gpu_ns / 1000.0 / frame_us };
            // The most loaded location's share of its read speed, where playback reads
            // originals from it.
            let read = reads.iter().map(|(&i, bytes)| bytes / (locations[i].1 * 1e6)).fold(0.0, f64::max);
            let layers = shown.len();
            let dropped = !self.making.dropped.is_empty() && {
                let mut drawn = HashMap::new();
                self.making.dropped.contains(&renders::hash(&original.layers, &original.specs, v.canvas, v.rate, s, e, &mut drawn))
            };
            let matte = matte_us / frame_us;
            // OpenFX effects on a clip here with no item render: they show only rendered.
            let ofx = v.layers.iter().zip(&v.specs).any(|(l, spec)| spec.after != 0 && l.pieces.iter().any(|p| p.at < e && p.at + p.len > s));
            let (state, why) = if ofx {
                ("will", "OpenFX effects here show once rendered".to_string())
            } else if matte > GPU_WILL {
                ("will", format!("will drop frames: automatic masks take {:.0} ms a frame to make", matte_us * media::matte::images::AHEAD_THREADS as f64 / 1000.0))
            } else if n.after[0] > DECODE_WILL || n.after[2] > 1.5 || gpu > GPU_WILL || read > READ_WILL {
                ("will", format!("will drop frames: {layers} layers{} at {}x{}", if effects > 0 { format!(", {effects} with effects") } else { String::new() }, v.canvas.0, v.canvas.1))
            } else if matte > GPU_MAY {
                ("may", format!("may drop frames: automatic masks take {:.0} ms a frame to make", matte_us * media::matte::images::AHEAD_THREADS as f64 / 1000.0))
            } else if n.after[0] > DECODE_MAY || n.after[2] > 1.0 || gpu > GPU_MAY || read > READ_MAY {
                ("may", format!("may drop frames: {layers} layers{} at {}x{}", if effects > 0 { format!(", {effects} with effects") } else { String::new() }, v.canvas.0, v.canvas.1))
            } else if dropped {
                ("may", "dropped frames here when it played".to_string())
            } else if item_rendered {
                ("items", "its clips' effects rendered: plays those renders".to_string())
            } else {
                ("live", String::new())
            };
            out.push((s, e, state, why));
        }
        out
    }

    /// GetRenderBar: what of the sequence is rendered, rendering, queued, or would drop
    /// frames live.
    pub(super) fn render_bar(&mut self, x: &v1::GetRenderBar) -> Result<Value> {
        ensure!(x.sequence != 0, tx!("GetRenderBar needs a sequence"));
        // A render that has just finished is rendered here and now: the queue says it
        // is done as it ends, and the housekeeping pass that takes it in may not have
        // come round (the bar said "will drop frames" of a stretch whose job was done).
        self.follow_renders();
        let t0 = std::time::Instant::now();
        self.render_cache();
        let t_cache = t0.elapsed();
        let view = self.view_now(x.sequence)?;
        let t_view = t0.elapsed();
        let len = view.layers.iter().map(Layer::end).max().unwrap_or(0);
        let seq = self.editing.playing()?.sequence(x.sequence)?;
        let frame = timeline::time::frame_flicks(seq.rate.0, seq.rate.1).context(tx!("the sequence's rate"))?;
        let states = self.bar_states(&view, 0, len);
        let t_states = t0.elapsed();
        // Named only when a name could find something (a render kept, a job making one):
        // with neither, every stretch is live or would drop frames, whatever its name.
        let named = if self.renders.have.is_empty() && self.making.jobs.is_empty() {
            let cuts = renders::cuts(&view.layers);
            renders::stretches(&view.layers, &cuts, 0, len).into_iter().map(|(a, b)| Stretch { from: a, to: b, hash: String::new() }).collect()
        } else {
            self.named_all(&view, len)
        };
        let t_named = t0.elapsed();
        // The bar's answer is a tenth of a second at most on a short sequence; on a feature
        // reel it took half a second each time. Where the time went is said, to find which.
        if t_named.as_secs_f64() > 0.15 {
            eprintln!(
                "slow render bar of sequence {}: {:.2} s (the cache {:.2}, the sequence's layers {:.2}, what each stretch would cost {:.2}, naming the stretches {:.2}; {} layers, {} stretches)",
                x.sequence,
                t_named.as_secs_f64(),
                t_cache.as_secs_f64(),
                (t_view - t_cache).as_secs_f64(),
                (t_states - t_view).as_secs_f64(),
                (t_named - t_states).as_secs_f64(),
                view.layers.len(),
                named.len()
            );
        }
        let jobs = self.renderer.jobs();
        let job_state: HashMap<&str, &'static str> = self
            .making
            .jobs
            .iter()
            .filter_map(|(id, (h, _, _))| jobs.iter().find(|j| j.id == *id).map(|j| (h.as_str(), j.state)))
            .filter(|(_, st)| matches!(*st, "queued" | "rendering" | "held"))
            .map(|(h, st)| (h, if st == "queued" { "queued" } else { "rendering" }))
            .collect();
        let flow_now = crate::flow::making();
        let mut out = Vec::new();
        for (st, (_, _, live, why)) in named.iter().zip(&states) {
            let flow = view.flow_waiting(st.from, st.to);
            let (state, why) = if !flow.is_empty() {
                if flow_now.as_ref().is_some_and(|n| flow.contains(n)) {
                    ("rendering", "making its optical flow now (the nearest frames play till it is made)".to_string())
                } else {
                    ("queued", "its optical flow waits to be made (the nearest frames play till it is)".to_string())
                }
            } else if self.renders.get(&st.hash).is_some() {
                ("rendered", "rendered: plays the render".to_string())
            } else if let Some(j) = job_state.get(st.hash.as_str()) {
                (*j, if *j == "queued" { "queued to render".to_string() } else { "rendering now".to_string() })
            } else if (*live == "live" || *live == "items") && view.flow_made(st.from, st.to) {
                ("rendered", "its optical flow made: plays those frames".to_string())
            } else if *live == "live" {
                continue;
            } else if *live == "items" {
                ("rendered", why.clone())
            } else {
                (*live, why.clone())
            };
            // Neighbors of one state run together.
            if let Some(last) = out.last_mut()
                && let Some(o) = Value::as_object_mut(last)
                && o["state"] == state
                && o["to"].as_i64() == Some(st.from * frame)
            {
                o.insert("to".into(), json!(st.to * frame));
                continue;
            }
            out.push(json!({"from": st.from * frame, "to": st.to * frame, "state": state, "why": why}));
        }
        let warning = if self.making.low_space { format!("Rendering stopped: the render cache's drive has less than {}% free", self.cache_rules().stop_pct) } else { String::new() };
        Ok(json!({"stretches": out, "version": self.making.version, "warning": warning}))
    }

    fn background_on(&self) -> bool {
        self.preferences.get(BACKGROUND).get(BACKGROUND).is_none_or(|v| v.trim() != "false")
    }

    fn background_delay(&self) -> Duration {
        let s = self.preferences.get(BACKGROUND_DELAY).get(BACKGROUND_DELAY).and_then(|v| v.trim().parse::<f64>().ok()).filter(|s| *s >= 0.0).unwrap_or(DELAY_SECONDS);
        Duration::from_secs_f64(s.min(600.0))
    }

    /// Frames late while the picture moved: the stretch playing then needs rendering.
    fn note_drops(&mut self) {
        let Some(s) = &self.session else { return };
        let Some(seq) = s.sequence else { return };
        let p = s.transport.pacer_stats();
        let late = p.late_ticks.saturating_sub(p.settle_late_ticks);
        let before = self.making.late_seen.replace(late);
        if before.is_none_or(|b| late <= b) {
            return;
        }
        let frame = s.transport.shown_frame();
        if let Some((id, view)) = self.making.playing.clone()
            && id == seq
        {
            self.refine_analytics(&view, frame);
            let cuts = renders::cuts(&view.layers);
            let a = cuts.iter().copied().filter(|&c| c <= frame).max().unwrap_or(0);
            let b = cuts.iter().copied().filter(|&c| c > frame).min().unwrap_or(frame + 1);
            let mut drawn = HashMap::new();
            let hash = renders::hash(&view.layers, &view.specs, view.canvas, view.rate, a, b, &mut drawn);
            if self.making.dropped.insert(hash) {
                self.making.version += 1;
            }
        }
    }

    /// Background rendering: once the picture has been still (and the cut unchanged) for
    /// the delay, the playing sequence's stretches that need it (yellow, red, or where
    /// frames dropped) queued behind anything asked for, nearest the playhead first. An
    /// edit takes back those queued that it made stale; playing holds the one rendering.
    pub(super) fn follow_background(&mut self, moving: bool) {
        let now = Instant::now();
        let v = self.editing.version();
        if self.making.changed.is_none_or(|(seen, _)| seen != v) {
            self.making.changed = Some((v, now));
        }
        if moving {
            self.making.moved = Some(now);
            self.note_drops();
            return;
        }
        let Some(seq) = self.session.as_ref().and_then(|s| s.sequence) else { return };
        if !self.background_on() {
            let queued: Vec<u64> = self.making.background.iter().copied().collect();
            for id in queued {
                let _ = self.renderer.cancel(id);
            }
            return;
        }
        let delay = self.background_delay();
        let still = self.making.moved.is_none_or(|t| t.elapsed() >= delay) && self.making.changed.is_none_or(|(_, t)| t.elapsed() >= delay);
        if !still {
            return;
        }
        let key = (v, self.making.version, seq, self.making.dropped.len());
        if self.making.planned == Some(key) {
            return;
        }
        self.making.planned = Some(key);
        if let Err(e) = self.plan_background(seq)
            && !self.making.low_space
        {
            eprintln!("background rendering: {e:#}");
        }
    }

    fn plan_background(&mut self, seq: u64) -> Result<()> {
        self.render_cache();
        if self.renders.dirs.is_empty() {
            return Ok(());
        }
        let view = self.view_now(seq)?;
        let len = view.layers.iter().map(Layer::end).max().unwrap_or(0);
        let states = self.bar_states(&view, 0, len);
        let named = self.named_all(&view, len);
        let wanted: Vec<&Stretch> = named
            .iter()
            .zip(&states)
            .filter(|(st, (_, _, state, _))| (*state == "may" || *state == "will") && self.renders.get(&st.hash).is_none() && !renders::plain(&view.layers, &view.specs, st.from, st.to))
            // Not one waiting for its optical flow: it would be a render of the nearest frames.
            .filter(|(st, _)| view.flow_waiting(st.from, st.to).is_empty())
            .map(|(st, _)| st)
            .collect();
        let want: HashSet<&str> = wanted.iter().map(|s| s.hash.as_str()).collect();
        // Queued ones an edit made stale: taken back (one rendering finishes, for undo).
        let jobs = self.renderer.jobs();
        for id in self.making.background.clone() {
            let Some(j) = jobs.iter().find(|j| j.id == id) else {
                self.making.background.remove(&id);
                continue;
            };
            if j.state == "queued" && self.making.jobs.get(&id).is_some_and(|(h, _, _)| !want.contains(h.as_str())) {
                let _ = self.renderer.cancel(id);
            }
        }
        let busy: HashSet<String> = self
            .making
            .jobs
            .iter()
            .filter(|(id, _)| jobs.iter().any(|j| j.id == **id && matches!(j.state, "queued" | "rendering" | "held")))
            .map(|(_, j)| j.0.clone())
            .collect();
        let at = self.status.lock().unwrap().shown_frame;
        let mut todo: Vec<&Stretch> = wanted.into_iter().filter(|s| !busy.contains(&s.hash)).collect();
        todo.sort_by_key(|s| if s.from <= at && at < s.to { 0 } else { (s.from - at).abs().min((s.to - at).abs()) });
        let p = self.editing.playing()?.sequence(seq)?;
        let (name, aspect) = (p.name.clone(), p.format().aspect);
        for st in todo {
            self.queue_stretch(&view, st, &name, aspect, seq, true)?;
        }
        Ok(())
    }

    /// Timeline renders finished: into the cache, and what plays follows.
    pub(super) fn follow_renders(&mut self) {
        if self.making.jobs.is_empty() {
            return;
        }
        let jobs = self.renderer.jobs();
        let mut done = Vec::new();
        for (id, (hash, path, _)) in &self.making.jobs {
            match jobs.iter().find(|j| j.id == *id).map(|j| j.state) {
                Some("done") => done.push((*id, Some((hash.clone(), path.clone())))),
                Some("failed" | "cancelled") | None => done.push((*id, None)),
                _ => {}
            }
        }
        if done.is_empty() {
            return;
        }
        let mut made = false;
        for (id, r) in done {
            self.making.jobs.remove(&id);
            self.making.background.remove(&id);
            if let Some((hash, path)) = r {
                self.renders.add(&hash, path);
                made = true;
            }
        }
        self.making.version += 1;
        if made && let Err(e) = self.follow_timeline() {
            eprintln!("timeline renders: {e:#}");
        }
    }
}

impl Controller {
    /// The cache's rules, from the preferences (render_cache::Rules for each).
    pub(super) fn cache_rules(&self) -> crate::render_cache::Rules {
        let d = crate::render_cache::Rules::default();
        let get = |k: &str, v: f64| self.preferences.get(k).get(k).and_then(|x| x.trim().parse::<f64>().ok()).filter(|x| *x >= 0.0).unwrap_or(v);
        crate::render_cache::Rules {
            cap_pct: get(CAP_PCT, d.cap_pct),
            recent_days: get(RECENT_DAYS, d.recent_days),
            lapse_days: get(LAPSE_DAYS, d.lapse_days),
            stop_pct: get(STOP_PCT, d.stop_pct),
            ask_gb: get(ASK_GB, d.ask_gb),
        }
    }

    /// Whether the render cache's drive has room to render on (more than the rules'
    /// least free); refused, and said on the bar, if not.
    fn room_to_render(&mut self) -> Result<()> {
        let stop = self.cache_rules().stop_pct;
        let Some(dir) = self.renders.dirs.first().cloned() else { return Ok(()) };
        if let Some((size, free)) = crate::render_cache::drive(&dir)
            && size > 0
            && (free as f64 / size as f64) * 100.0 < stop
        {
            if !self.making.low_space {
                self.making.low_space = true;
                self.making.version += 1;
            }
            anyhow::bail!(tx!("the render cache's drive ({folder}) has less than {stop}% free: rendering stopped (Settings ▸ Render cache)", folder = dir.display()));
        }
        if self.making.low_space {
            self.making.low_space = false;
            self.making.version += 1;
        }
        Ok(())
    }

    /// Sequence `seq`'s claim on the renders its cut uses, written when they change and
    /// renewed every so often; those it lets go of are kept as recent.
    fn note_claim(&mut self, seq: u64, mut used: Vec<String>) {
        used.sort();
        used.dedup();
        let t = crate::render_cache::now();
        let kept = self.editing.playing().ok().and_then(|p| p.sequence(seq).ok()).is_some_and(|s| matches!(s.props.get(KEEP), Some(timeline::Value::Bool(true))));
        // The kept mark is the last of `used`, so keeping or not writes the claim again.
        used.push(if kept { "kept".into() } else { "not kept".into() });
        if self.making.claimed.get(&seq).is_some_and(|(h, at)| *h == used && t - at < RENEW_EVERY) {
            return;
        }
        let mark = used.pop();
        let _ = mark;
        let Some(dir) = self.renders.dirs.first().cloned() else { return };
        let Some(project) = self.editing.path().map(|p| p.display().to_string()) else { return };
        let me = crate::machine::this();
        let path = crate::render_cache::claim_path(&dir, &project, seq, &me.name);
        let mut claim: crate::render_cache::Claim = std::fs::read_to_string(&path).ok().and_then(|t| serde_json::from_str(&t).ok()).unwrap_or_default();
        let recent = (self.cache_rules().recent_days * 86400.0) as i64;
        for h in claim.hashes.iter().filter(|h| !used.contains(h)) {
            claim.released.insert(h.clone(), t);
        }
        claim.released.retain(|h, at| t - *at <= recent && !used.contains(h));
        let (name, kept) = self.editing.playing().ok().and_then(|p| p.sequence(seq).ok()).map_or((String::new(), false), |s| (s.name.clone(), matches!(s.props.get(KEEP), Some(timeline::Value::Bool(true)))));
        claim = crate::render_cache::Claim { project, sequence: seq, name, editor: me.user.clone(), machine: me.name.clone(), opened: t, kept, hashes: used.clone(), released: claim.released };
        let _ = kept;
        match crate::render_cache::write_claim(&path, &claim) {
            Ok(()) => {
                let mut key = used;
                key.push(if claim.kept { "kept".into() } else { "not kept".into() });
                self.making.claimed.insert(seq, (key, t));
            }
            Err(e) => eprintln!("render cache: {e:#}"),
        }
    }

    /// Each render's state by every claim there is.
    fn cache_states(&mut self) -> (Vec<crate::render_cache::Claim>, HashMap<String, crate::render_cache::State>) {
        self.render_cache();
        let claims: Vec<crate::render_cache::Claim> = crate::render_cache::read_claims(&self.renders.dirs).into_iter().map(|(_, c)| c).collect();
        let states = crate::render_cache::states(&self.renders.have, &claims, &self.cache_rules());
        (claims, states)
    }

    /// The cap in bytes: the rules' share of the render cache's drive.
    fn cache_cap(&self) -> u64 {
        let pct = self.cache_rules().cap_pct;
        self.renders.dirs.first().and_then(|d| crate::render_cache::drive(d)).map_or(u64::MAX, |(size, _)| (size as f64 * pct / 100.0) as u64)
    }

    /// Delete renders (marked first, gone a little later): their files, and what plays
    /// follows.
    fn remove_renders(&mut self, hashes: &[String]) -> Result<u64> {
        let mut paths = Vec::new();
        let mut bytes = 0;
        for h in hashes {
            if let Some(p) = self.renders.have.remove(h) {
                bytes += crate::render_cache::bytes(&p);
                self.render_clips.remove(&p);
                crate::flow::forget(&p);
                paths.push(p);
            }
        }
        crate::render_cache::mark(&paths);
        if !paths.is_empty() {
            self.making.version += 1;
            self.follow_timeline()?;
        }
        Ok(bytes)
    }

    /// DeleteUnusedRenders: a clean-up by the rules (unclaimed renders, then recent ones
    /// while over the cap), everything unclaimed and recent (`recent`), or one claim's
    /// renders (`claim`, its file). More than the rules' asking size waits for `confirm`.
    pub(super) fn delete_unused_renders(&mut self, x: &v1::DeleteUnusedRenders) -> Result<Value> {
        let (claims, states) = self.cache_states();
        let hashes: Vec<String> = if !x.claim.is_empty() {
            let c = crate::render_cache::read_claims(&self.renders.dirs).into_iter().find(|(p, _)| p.display().to_string() == x.claim).map(|(_, c)| c).ok_or_else(|| anyhow!(tx!("no claim {claim}", claim = x.claim)))?;
            c.hashes.into_iter().chain(c.released.into_keys()).filter(|h| self.renders.have.contains_key(h)).collect()
        } else if x.recent {
            states.iter().filter(|(_, s)| **s != crate::render_cache::State::Claimed).map(|(h, _)| h.clone()).collect()
        } else {
            crate::render_cache::to_delete(&self.renders.have, &states, self.cache_cap())
        };
        let would: u64 = hashes.iter().filter_map(|h| self.renders.have.get(h)).map(|p| crate::render_cache::bytes(p)).sum();
        let ask = self.cache_rules().ask_gb * 1e9;
        if would as f64 > ask && !x.confirm {
            let lines = self.ask_lines(&hashes, &claims);
            self.making.ask = Some((would, lines.clone(), hashes));
            return Ok(json!({"deleted": 0, "bytes": 0, "asked": true, "would": would, "lines": lines}));
        }
        self.making.ask = None;
        let n = hashes.len();
        let bytes = self.remove_renders(&hashes)?;
        crate::render_cache::sweep(&self.renders.dirs);
        Ok(json!({"deleted": n, "bytes": bytes, "asked": false, "would": would}))
    }

    /// What a clean-up would delete, said a line a group: by sequence where a claim let
    /// go of them, the rest together.
    fn ask_lines(&self, hashes: &[String], claims: &[crate::render_cache::Claim]) -> Vec<String> {
        let mut by: HashMap<String, u64> = HashMap::new();
        for h in hashes {
            let b = self.renders.have.get(h).map_or(0, |p| crate::render_cache::bytes(p));
            let who = claims.iter().find(|c| c.released.contains_key(h) || c.hashes.contains(h)).map_or_else(|| "Not used by any cut".to_string(), |c| format!("{} (undo history, or not opened for a while)", if c.name.is_empty() { format!("sequence {}", c.sequence) } else { c.name.clone() }));
            *by.entry(who).or_default() += b;
        }
        let mut lines: Vec<(String, u64)> = by.into_iter().collect();
        lines.sort_by_key(|l| std::cmp::Reverse(l.1));
        lines.into_iter().map(|(w, b)| format!("{w} — {:.1} GB", b as f64 / 1e9)).collect()
    }

    /// GetRenderCache: the cache as Settings ▸ Render cache shows it.
    pub(super) fn render_cache_info(&mut self) -> Result<Value> {
        let (claims, states) = self.cache_states();
        let paths = crate::render_cache::read_claims(&self.renders.dirs);
        let size = |h: &String| self.renders.have.get(h).map_or(0, |p| crate::render_cache::bytes(p));
        let used: u64 = self.renders.have.keys().map(size).sum();
        let mut sums = HashMap::new();
        for (h, st) in &states {
            *sums.entry(*st).or_insert(0u64) += size(h);
        }
        let rules = self.cache_rules();
        let drive = self.renders.dirs.first().and_then(|d| crate::render_cache::drive(d));
        let me = crate::machine::this();
        let project = self.editing.path().map(|p| p.display().to_string()).unwrap_or_default();
        let rows: Vec<Value> = paths
            .iter()
            .map(|(path, c)| {
                let claimed: u64 = c.hashes.iter().filter(|h| states.get(*h) == Some(&crate::render_cache::State::Claimed)).map(size).sum();
                let recent: u64 = c.released.keys().filter(|h| states.get(*h) == Some(&crate::render_cache::State::Recent)).map(size).sum();
                json!({"claim": path, "project": c.project, "sequence": c.sequence, "name": c.name, "editor": c.editor, "machine": c.machine,
                       "opened": c.opened, "kept": c.kept, "claimed": claimed, "recent": recent,
                       "mine": c.machine == me.name, "this_project": c.project == project,
                       "lapsed": !c.kept && crate::render_cache::now() - c.opened > (rules.lapse_days * 86400.0) as i64})
            })
            .collect();
        let _ = claims;
        Ok(json!({
            "dirs": self.renders.dirs,
            "used": used,
            "cap": self.cache_cap(),
            "drive_size": drive.map_or(0, |d| d.0),
            "drive_free": drive.map_or(0, |d| d.1),
            "claimed": sums.get(&crate::render_cache::State::Claimed).copied().unwrap_or(0),
            "recent": sums.get(&crate::render_cache::State::Recent).copied().unwrap_or(0),
            "unclaimed": sums.get(&crate::render_cache::State::Unclaimed).copied().unwrap_or(0),
            "rows": rows,
            "low_space": self.making.low_space,
            "rules": {"cap_pct": rules.cap_pct, "recent_days": rules.recent_days, "lapse_days": rules.lapse_days, "stop_pct": rules.stop_pct, "ask_gb": rules.ask_gb},
            "ask": self.making.ask.as_ref().map(|(b, lines, _)| json!({"bytes": b, "lines": lines})),
        }))
    }

    /// The cache cleaned up while the picture is still, every few minutes and when a
    /// project opens: what is marked for deleting swept, a clean-up by the rules (asking
    /// first if it is big).
    pub(super) fn follow_cache(&mut self, moving: bool) {
        if moving || self.editing.path().is_none() {
            return;
        }
        let project_changed = self.making.project.as_deref() != self.editing.path();
        if !project_changed && self.making.cleaned.is_some_and(|t| t.elapsed() < CLEAN_EVERY) {
            return;
        }
        self.making.cleaned = Some(Instant::now());
        self.render_cache();
        if self.renders.dirs.is_empty() {
            return;
        }
        crate::render_cache::sweep(&self.renders.dirs);
        let x = v1::DeleteUnusedRenders { confirm: false, recent: false, claim: String::new() };
        if let Err(e) = self.delete_unused_renders(&x) {
            eprintln!("render cache: {e:#}");
        }
    }
}

/// Preferences: the cache's rules (render_cache::Rules).
pub(super) const CAP_PCT: &str = "renders.cap_pct";
pub(super) const RECENT_DAYS: &str = "renders.recent_days";
pub(super) const LAPSE_DAYS: &str = "renders.lapse_days";
pub(super) const STOP_PCT: &str = "renders.stop_pct";
pub(super) const ASK_GB: &str = "renders.ask_gb";
/// A sequence property: its renders kept past the lapse (pinned).
pub(super) const KEEP: &str = "editbrain.keep_renders";

/// The libraries sequence `id`'s own items play from: its files' and clips' media, and
/// those of the sequences nested in it; found from its items alone, not the whole project.
fn sequence_libraries(p: &timeline::Project, id: u64) -> std::collections::BTreeSet<String> {
    let mut out = std::collections::BTreeSet::new();
    let mut seen = std::collections::BTreeSet::new();
    let mut todo = vec![id];
    while let Some(s) = todo.pop() {
        if !seen.insert(s) {
            continue;
        }
        let Ok(seq) = p.sequence(s) else { continue };
        for item in seq.tracks.iter().flat_map(|t| &t.items) {
            let keys = match &item.source {
                timeline::Source::Media { media, .. } => std::collections::BTreeSet::from([media.clone()]),
                timeline::Source::Clip { clip, .. } => p.media_of(*clip),
                timeline::Source::Sequence { sequence } => {
                    todo.push(*sequence);
                    continue;
                }
                timeline::Source::Caption { .. } => continue,
            };
            out.extend(keys.into_iter().filter(|k| !timeline::clip::is_generated_media(k)).filter_map(|k| k.split_once('#').map(|(l, _)| l.to_string())));
        }
    }
    out
}
