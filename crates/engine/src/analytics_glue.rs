//! System analytics in the engine (MeasureMachine, GetAnalytics): a measurement of this
//! machine's limits run in a thread of its own on the open project's kinds of picture,
//! its results kept and used by the render bar. See analytics.rs.
//!
//! A child module of the controller, so it reaches its insides.

use text::tx;
use std::collections::{BTreeMap, HashMap};
use std::sync::Arc;
use std::sync::atomic::Ordering;

use anyhow::{Result, anyhow, ensure};
use api::v1;
use cache::clip::Clip;
use serde_json::{Value, json};

use super::Controller;
use crate::analytics::{self, Progress, Results};

/// A measurement under way, and its last result or failure.
#[derive(Default)]
pub(super) struct Analytics {
    pub results: Option<Results>,
    pub progress: Arc<Progress>,
    pub thread: Option<std::thread::JoinHandle<Result<Results>>>,
    pub failed: String,
    pub loaded: bool,
}

impl Controller {
    /// The results there are (read once from where they are kept).
    pub(super) fn analytics(&mut self) -> Option<&Results> {
        if !self.system.loaded {
            self.system.loaded = true;
            self.system.results = analytics::load();
        }
        self.system.results.as_ref()
    }

    /// Media locations by name with where they are and their read speeds (MB/s, 0 not
    /// measured yet).
    fn location_speeds(&self) -> BTreeMap<String, (f64, String)> {
        self.settings.media_locations.at.iter().map(|(n, p)| (n.clone(), (self.settings.location_read_mb_s.get(n).copied().unwrap_or(0.0), p.display().to_string()))).collect()
    }

    /// MeasureMachine: the measurement started (or `stop`ped).
    pub(super) fn measure_machine(&mut self, x: &v1::MeasureMachine) -> Result<Value> {
        if x.stop {
            self.system.progress.stop.store(true, Ordering::SeqCst);
            return Ok(json!({"stopping": self.system.thread.is_some()}));
        }
        if x.forget {
            let had = self.analytics().is_some();
            let _ = std::fs::remove_file(analytics::path());
            self.system.results = None;
            self.making.version += 1;
            return Ok(json!({"forgot": had}));
        }
        ensure!(self.system.thread.is_none(), tx!("this machine is being measured already"));
        // Each kind of picture in the open project, an original and each proxy kind of it.
        let p = self.editing.model().map_err(|_| anyhow!(tx!("open a project with footage in it first: the measurement uses its kinds of picture")))?.clone();
        let mut kinds: HashMap<String, Arc<Clip>> = HashMap::new();
        let mut paths: Vec<std::path::PathBuf> = Vec::new();
        for o in p.objects.values().filter(|o| o.kind == "editbrain.clip") {
            for t in p.clip_tracks(o.id).unwrap_or_default().into_iter().filter(|t| t.name.starts_with('V')) {
                if timeline::clip::is_generated_media(&t.media) {
                    continue;
                }
                let Ok(c) = self.media.clip(&t.media) else { continue };
                if c.is_drawn() || c.is_offline() || c.is_still() {
                    continue;
                }
                paths.push(c.path.clone());
                kinds.entry(analytics::kind_key(&c)).or_insert_with(|| c.clone());
                for px in c.proxies().into_iter().filter(|x| x.made_chunks() > 0) {
                    kinds.entry(analytics::kind_key(&px)).or_insert(px);
                }
            }
            if kinds.len() >= 12 {
                break;
            }
        }
        ensure!(!kinds.is_empty(), tx!("the open project has no footage to measure with: ingest some first"));
        // Every location the project reads from, measured again: asked to measure, a speed
        // kept from before is measured too (a NAS read at its old 1 Gb link's 128 MB/s
        // on a 10 Gb one, and Measure this machine passed it over).
        for (name, at) in self.settings.media_locations.at.clone() {
            if let Some(f) = paths.iter().find(|p| p.starts_with(&at)) {
                self.read_speeds.measure(&name, f.clone());
            }
        }
        let mut list: Vec<Arc<Clip>> = kinds.into_values().collect();
        list.sort_by_key(|c| (c.spec.is_some(), std::cmp::Reverse(c.descriptor.bytes())));
        let workers = super::decode_config(Default::default()).workers;
        let canvas = self.session.as_ref().map_or(super::DEFAULT_CANVAS, |s| s.canvas);
        let locations = self.location_speeds();
        let copy = self.settings.copy_mb_s.unwrap_or(super::COPY_MB_S);
        let progress = Arc::new(Progress::default());
        progress.running.store(true, Ordering::SeqCst);
        progress.say("Starting");
        self.system.progress = progress.clone();
        self.system.failed.clear();
        let n = list.len();
        self.system.thread = Some(std::thread::Builder::new().name("system-analytics".into()).spawn(move || {
            let gpu = Arc::new(compositor::Gpu::new()?);
            let r = analytics::measure(list, workers, gpu, canvas, locations, copy, &progress);
            progress.running.store(false, Ordering::SeqCst);
            r
        })?);
        Ok(json!({"started": true, "kinds": n}))
    }

    /// A measurement finished: its results kept and used.
    pub(super) fn follow_analytics(&mut self) {
        if !self.system.thread.as_ref().is_some_and(|t| t.is_finished()) {
            return;
        }
        let t = self.system.thread.take().expect("thread");
        match t.join().unwrap_or_else(|_| Err(anyhow!(tx!("the measurement stopped unexpectedly")))) {
            Ok(r) => {
                if let Err(e) = analytics::save(&r) {
                    eprintln!("system analytics: keeping the results: {e:#}");
                }
                self.system.results = Some(r);
                self.system.loaded = true;
                // This machine measured now: the old machine's figures no longer matter.
                self.settings.other_machine = None;
                self.making.version += 1;
            }
            Err(e) => self.system.failed = format!("{e:#}"),
        }
        self.system.progress.say("");
    }

    /// What status says of it: the measurement's progress, else "".
    pub(super) fn analytics_status(&self) -> String {
        if self.system.thread.is_some() { self.system.progress.said.lock().unwrap().clone() } else { String::new() }
    }

    /// GetAnalytics: the results, in plain words too, and any measurement under way.
    pub(super) fn get_analytics(&mut self) -> Result<Value> {
        let fps = self.session.as_ref().map_or(24000.0 / 1001.0, |s| s.rate.num as f64 / s.rate.den as f64);
        let speeds = self.location_speeds();
        let measuring = self.analytics_status();
        let failed = self.system.failed.clone();
        let mut r = self.analytics().cloned();
        if let Some(r) = r.as_mut() {
            r.locations = speeds;
        }
        let lines = r.as_ref().map(|r| analytics::lines(r, fps)).unwrap_or_default();
        // Measured on another machine: the results, or the speeds the engine measured as it
        // played (let go at start, Settings::other_machine), say where.
        let here = analytics::machine();
        let other = match r.as_ref() {
            Some(r) if r.machine != here => if r.machine.is_empty() { "a machine not recorded".to_string() } else { r.machine.clone() },
            Some(_) => String::new(),
            None => self.settings.other_machine.clone().unwrap_or_default(),
        };
        Ok(json!({"results": r, "lines": lines, "measuring": measuring, "failed": failed, "fps": fps, "other_machine": other, "this_machine": here}))
    }

    /// Playback dropped frames in a stretch the measurements said would play: the kinds
    /// decoding there play less than measured, by as much as it fell short.
    pub(super) fn refine_analytics(&mut self, view: &super::renders_glue::StackView, frame: i64) {
        let fps = view.rate.num as f64 / view.rate.den as f64;
        let Some(r) = self.analytics().cloned() else { return };
        let mut share = 0.0;
        let mut kinds = Vec::new();
        for l in &view.layers {
            let Some((c, _)) = l.piece_at(frame) else { continue };
            if c.is_drawn() {
                continue;
            }
            let k = analytics::kind_key(&c);
            if let Some(kr) = r.kinds.get(&k) {
                share += fps / (kr.plays() * analytics::PLAYS);
                kinds.push(k);
            }
        }
        // Said to play (under half way to yellow's line it would not be blamed).
        if kinds.is_empty() || share >= 1.0 || share < 0.3 {
            return;
        }
        let mut r = r;
        for k in kinds {
            if let Some(kr) = r.kinds.get_mut(&k) {
                kr.refined *= share / 1.02;
            }
        }
        let _ = analytics::save(&r);
        self.system.results = Some(r);
    }
}
