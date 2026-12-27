//! The Titler's commands and queries beyond drawing (docs/titler-spec.md): a title made
//! with its file (MakeTitle), cut in (CutTitleIn), kept as it is edited (KeepTitle),
//! titles and their files brought together (SyncTitleFiles), a title file brought in or
//! removed (ImportTitleFile, RemoveTitleFile, GetTitleFiles), presets (GetTitlePresets,
//! SaveTitlePreset, RemoveTitlePreset), a title's scripts run (RunTitleScripts), credits
//! read from a file (GetCredits) and a title written to a movie (RenderRoll,
//! CancelRenderRoll, GetRollJobs).
//!
//! A title's file lies in a library, which may be on shared storage: it is read and
//! written on a thread of its own, and the command is answered once the engine's loop
//! has made the edit that follows (`finish_titles`). A title's scripts are run by a
//! worker (python/title_script_worker.py) on such a thread too. A roll is drawn frame
//! by frame on a thread of its own and handed to ffmpeg; `follow_rolls` brings the movie
//! into its bin when asked.

use text::{tx, tx_later};
use std::collections::{BTreeMap, HashSet};
use std::io::Write;
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::sync::atomic::{AtomicBool, AtomicI64, Ordering};
use std::sync::mpsc::{Receiver, Sender, TryRecvError};
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant};

use anyhow::{Context, Result, anyhow, bail, ensure};
use api::v1::{self, command::Kind as K, query_reply};
use serde_json::{Value, json};
use transport::Motion;

use super::dialogue_glue::hex;
use super::{Controller, Request};
use crate::libraries::Part;
use crate::speech::{self, Which, Worker};
use crate::titles as T;

/// Seconds a title's scripts may take (the worker stops them), and what the engine
/// waits past that before it ends the worker.
const SCRIPT_SECONDS: u64 = 20;
const SCRIPT_GRACE: u64 = 10;
/// How long a title command whose file is written waits for a transaction another
/// connection has open, before it says so.
const TRANSACTION_WAIT: Duration = Duration::from_secs(10);
/// Roll renders kept for GetRollJobs.
const KEPT: usize = 100;

/// What a command's thread hands back, and what the engine's loop does with it.
pub(super) type Then = Box<dyn FnOnce(&mut Controller, Value) -> Result<(u64, String)> + Send>;

/// The titles brought together with their files in the open project: each one's document
/// (its digest) as it was then.
#[derive(Default)]
pub struct Seen {
    project: Option<String>,
    docs: BTreeMap<u64, String>,
}

/// A command waiting for its thread.
pub struct TitleAsk {
    id: u64,
    client: u64,
    name: &'static str,
    reply: Option<Sender<v1::ServerMessage>>,
    rx: Receiver<Result<Value>>,
    /// What its thread handed back, kept while a transaction another connection has
    /// open is waited out, and since when.
    got: Option<(Value, Instant)>,
    then: Then,
}

/// The name of a command answered once a thread has read or written title files, as
/// the stream says it.
pub(super) fn aside_name(kind: &K) -> Option<&'static str> {
    Some(match kind {
        K::MakeTitle(_) => "make_title",
        K::KeepTitle(_) => "keep_title",
        K::SyncTitleFiles(_) => "sync_title_files",
        K::ImportTitleFile(_) => "import_title_file",
        K::RemoveTitleFile(_) => "remove_title_file",
        _ => return None,
    })
}

// What the threads do.

pub(super) fn config() -> PathBuf {
    std::env::var_os("EDITBRAIN_CONFIG").filter(|v| !v.is_empty()).map(PathBuf::from).unwrap_or_else(|| platform::paths::config_home().join("editbrain"))
}

fn presets_folder() -> PathBuf {
    config().join("title_presets")
}

/// What this machine last wrote or read for each title file is kept here, outside the
/// project: an undo must not make it look as if the file changed elsewhere.
fn state_path() -> PathBuf {
    config().join("title_files.json")
}

static STATE: Mutex<()> = Mutex::new(());

/// The name a title file is remembered by: its path with this system's separators, so
/// one reached through a reference's "titles/<name>" is the one written (on Windows a
/// path with "/" between some of its parts names the same file as the system's own).
fn key(path: &Path) -> String {
    path.components().collect::<PathBuf>().display().to_string()
}

fn known(path: &Path) -> Option<String> {
    let _held = STATE.lock().unwrap();
    let st = T::remembered(&std::fs::read_to_string(state_path()).unwrap_or_default());
    let want = key(path);
    // One remembered under another spelling of its path (before key()) is still found.
    st.get(&want).or_else(|| st.iter().find(|(k, _)| key(Path::new(k)) == want).map(|(_, v)| v)).and_then(|v| v.as_str().map(str::to_owned))
}

/// `path`'s digest remembered (None: forgotten).
fn remember(path: &Path, digest: Option<&str>) {
    let _held = STATE.lock().unwrap();
    let at = state_path();
    let mut st = T::remembered(&std::fs::read_to_string(&at).unwrap_or_default());
    let want = key(path);
    st.retain(|k, _| key(Path::new(k)) != want);
    if let Some(d) = digest {
        st.insert(want, d.into());
    }
    let write = || -> std::io::Result<()> {
        if let Some(dir) = at.parent() {
            std::fs::create_dir_all(dir)?;
        }
        let tmp = at.with_extension("json.tmp");
        std::fs::write(&tmp, T::sorted_json(&Value::Object(st), Some(1)))?;
        std::fs::rename(tmp, &at)
    };
    if let Err(e) = write() {
        eprintln!("title files: {} not written: {e}", at.display());
    }
}

pub(super) fn beside(path: &Path, suffix: &str) -> PathBuf {
    let mut p = path.as_os_str().to_owned();
    p.push(suffix);
    PathBuf::from(p)
}

pub(super) fn write_text(path: &Path, text: &str) -> Result<()> {
    if let Some(dir) = path.parent() {
        std::fs::create_dir_all(dir).with_context(|| tx!("making {folder}", folder = dir.display()))?;
    }
    let tmp = beside(path, &format!(".{}.tmp", std::process::id()));
    std::fs::write(&tmp, text).with_context(|| tx!("writing {file}", file = tmp.display()))?;
    std::fs::rename(&tmp, path).with_context(|| tx!("writing {path}", path = path.display()))
}

fn read_title(path: &Path) -> Option<Value> {
    serde_json::from_str::<Value>(&std::fs::read_to_string(path).ok()?).ok().filter(Value::is_object)
}

fn media_of(part: &Part) -> PathBuf {
    part.dir.join("media")
}

/// A path kept in a title's reference: inside the media folder, never out of it.
fn inside(rel: &str) -> bool {
    !rel.is_empty() && Path::new(rel).components().all(|c| matches!(c, std::path::Component::Normal(_)))
}

/// `rel` (a reference's path, its parts joined by "/") under `folder`, as attach()
/// writes it: part by part, so the separators are this system's.
fn under(folder: &Path, rel: &str) -> PathBuf {
    rel.split('/').filter(|p| !p.is_empty()).fold(folder.to_path_buf(), |p, part| p.join(part))
}

/// Where a library's title files go: this machine's part of it (a part is written only
/// by its machine), else its first part that is here.
fn part_to_write(library: &str) -> Option<Part> {
    let here = platform::system::hostname();
    let mut parts: Vec<Part> = crate::libraries::parts_of(library).into_iter().filter(|p| p.online).collect();
    let mine = parts.iter().position(|p| p.machine.as_deref().is_none_or(|m| m == here)).unwrap_or(0);
    (!parts.is_empty()).then(|| parts.swap_remove(mine))
}

/// A title's file reference as a path here (its part's, else any part of its library
/// that has the file), or None if it is not here.
fn path_of(reference: &Value) -> Option<PathBuf> {
    let rel = reference["path"].as_str().filter(|r| inside(r))?;
    let parts: Vec<Part> = crate::libraries::parts().into_iter().filter(|p| p.online).collect();
    if let Some(own) = parts.iter().find(|p| reference["part"] == p.id.as_str()) {
        return Some(under(&media_of(own), rel));
    }
    parts.iter().filter(|p| reference["library"] == p.library.as_str()).map(|p| under(&media_of(p), rel)).find(|p| p.exists())
}

/// A title given its file, named after it, in `library`'s titles folder, written now:
/// (its reference, the file), or None with no part of the library here.
fn attach(library: Option<&str>, name: &str, doc: &Value) -> Result<Option<(Value, PathBuf)>> {
    // By its id: an older project's media may name its library by its folder.
    let Some(library) = library.map(|l| crate::libraries::id(l).unwrap_or_else(|_| l.to_string())) else { return Ok(None) };
    let Some(part) = part_to_write(&library) else { return Ok(None) };
    let folder = media_of(&part).join(T::FOLDER);
    std::fs::create_dir_all(&folder).with_context(|| tx!("making {folder}", folder = folder.display()))?;
    let file = T::free_name(&ingest::names::file_name(name, "Title"), &|n| folder.join(n).exists());
    let path = folder.join(&file);
    write_text(&path, &T::text_of(doc))?;
    remember(&path, Some(&T::digest(doc)));
    Ok(Some((json!({"library": library, "part": part.id, "path": format!("{}/{file}", T::FOLDER)}), path)))
}

/// A title and its file brought together: what happened, and for a file taken into the
/// clip {"doc" (its scripts held), "path", "digest"}: the engine's loop sets it and
/// remembers it.
fn bring_together(doc: &Value, reference: &Value) -> Result<(&'static str, Value)> {
    let Some(path) = path_of(reference) else { return Ok(("", Value::Null)) };
    let on_disk = read_title(&path);
    let mine = T::digest(doc);
    let how = T::together(&mine, on_disk.as_ref().map(T::digest).as_deref(), known(&path).as_deref());
    let mut taken = Value::Null;
    match how {
        T::Together::Write => {
            write_text(&path, &T::text_of(doc))?;
            remember(&path, Some(&mine));
        }
        T::Together::Same { remember: true } => remember(&path, Some(&mine)),
        T::Together::Same { remember: false } => {}
        T::Together::Take => {
            // Made elsewhere: its scripts wait for the person before they run here.
            let mut theirs = on_disk.expect("a file to take");
            T::hold_scripts(&mut theirs);
            taken = json!({"digest": T::digest(&theirs), "doc": theirs, "path": path});
        }
        T::Together::Both => {
            let folder = path.parent().ok_or_else(|| anyhow!(tx!("{path} is in no folder", path = path.display())))?;
            // The file's own name: made by the rule when it was attached.
            let stem = path.file_stem().map(|s| s.to_string_lossy().into_owned()).unwrap_or_default();
            let other = T::free_name(&ingest::names::file_name(&format!("{stem} (changed elsewhere)"), "Title"), &|n| folder.join(n).exists());
            write_text(&folder.join(&other), &T::text_of(&on_disk.expect("a file that differs")))?;
            write_text(&path, &T::text_of(doc))?;
            remember(&path, Some(&mine));
        }
    }
    Ok((T::together_word(how), taken))
}

/// A title's scripts run where they changed (all with `force`), what they worked out
/// put in `doc`: (those that failed, how many were run).
fn run_scripts(doc: &mut Value, length: i64, fps: f64, force: bool) -> Result<(Vec<Value>, usize)> {
    let length = length.clamp(1, T::MAX_FRAMES);
    // None but those held as from elsewhere: nothing to run, nothing to lay out.
    if T::to_run(doc, &Value::Null, length, fps, true).is_empty() {
        return Ok((Vec::new(), 0));
    }
    let units = titler::units(&titler::TitleDoc::from_json(&doc.to_string()).map_err(|e| anyhow!(e))?, 0);
    let runs = T::to_run(doc, &units, length, fps, force);
    if runs.is_empty() {
        return Ok((Vec::new(), 0));
    }
    let mut worker = Worker::start(&speech::command(Which::TitleScripts, None)?)?;
    let (stop, over) = (Arc::new(AtomicBool::new(false)), Arc::new(AtomicBool::new(false)));
    {
        // A script that never comes back (a loop inside one call) is ended with its worker.
        let (stop, over) = (stop.clone(), over.clone());
        std::thread::Builder::new().name("title scripts' clock".into()).spawn(move || {
            let until = Instant::now() + Duration::from_secs(SCRIPT_SECONDS + SCRIPT_GRACE);
            while !over.load(Ordering::Relaxed) && Instant::now() < until {
                std::thread::sleep(Duration::from_millis(100));
            }
            stop.store(true, Ordering::Relaxed);
        })?;
    }
    let jobs: Vec<&Value> = runs.iter().map(|r| &r.job).collect();
    let said = worker.call(&json!({"op": "run", "scripts": jobs, "length": length, "fps": fps}), &mut |_| {}, &stop);
    over.store(true, Ordering::Relaxed);
    let said = match said {
        Ok(v) => v,
        Err(e) if e.is::<speech::Stopped>() => {
            let text = format!("took over {SCRIPT_SECONDS} seconds; stopped");
            json!({"ran": runs.iter().map(|r| json!({"error": {"where": if r.at.is_empty() { "title script" } else { "text script" }, "message": text, "line": null,
                                                              "text": format!("{}: {text}", if r.at.is_empty() { "title script" } else { "text script" })}})).collect::<Vec<_>>()})
        }
        Err(e) => return Err(e.context(tx!("running the title's scripts"))),
    };
    let mut errors = Vec::new();
    for (k, run) in runs.iter().enumerate() {
        errors.extend(T::ran(doc, run, &said["ran"][k]));
    }
    Ok((errors, runs.len()))
}

/// `f` on a thread of its own, its answer for the engine's loop.
pub(super) fn aside(name: &str, f: impl FnOnce() -> Result<Value> + Send + 'static) -> Result<Receiver<Result<Value>>> {
    let (tx, rx) = std::sync::mpsc::channel();
    std::thread::Builder::new().name(name.into()).spawn(move || {
        let _ = tx.send(f());
    })?;
    Ok(rx)
}

// Rolls.

#[derive(Clone, Copy, PartialEq, Eq)]
enum Phase {
    Rendering,
    /// Written: on its way into its bin.
    Ingest,
    Done,
}

struct Roll {
    id: u64,
    name: String,
    path: PathBuf,
    state: &'static str,
    phase: Phase,
    done: Arc<AtomicI64>,
    total: Arc<AtomicI64>,
    error: String,
    clip: Option<u64>,
    cut: String,
    began: Instant,
    took: Option<f64>,
    stop: Arc<AtomicBool>,
    /// The bin it is brought into ("": written to `path` and left there), and whether
    /// it is cut in then.
    bin: String,
    cut_in: bool,
    project: Option<String>,
    /// Its working folder, removed once it is in.
    folder: Option<PathBuf>,
    ingest: Option<((String, i64), u64)>,
}

/// The roll renders: this session's jobs and what their threads say.
pub struct Rolls {
    jobs: Vec<Roll>,
    next: u64,
    tx: Sender<(u64, Result<()>)>,
    rx: Receiver<(u64, Result<()>)>,
}

impl Default for Rolls {
    fn default() -> Self {
        let (tx, rx) = std::sync::mpsc::channel();
        Rolls { jobs: Vec::new(), next: 1, tx, rx }
    }
}

impl Drop for Rolls {
    fn drop(&mut self) {
        for j in &self.jobs {
            j.stop.store(true, Ordering::Relaxed);
        }
    }
}

impl Rolls {
    fn job(&mut self, id: u64) -> Option<&mut Roll> {
        self.jobs.iter_mut().find(|j| j.id == id)
    }

    fn stage(j: &Roll) -> &'static str {
        match j.phase {
            Phase::Rendering => "rendering",
            Phase::Ingest => "bringing it in",
            Phase::Done => "",
        }
    }

    /// Status's rolls: the renders not finished.
    pub(super) fn progress(&self) -> Vec<v1::RollProgress> {
        self.jobs
            .iter()
            .filter(|j| j.phase != Phase::Done)
            .map(|j| v1::RollProgress { job: j.id, name: j.name.clone(), done: j.done.load(Ordering::Relaxed), total: j.total.load(Ordering::Relaxed), stage: Self::stage(j).into() })
            .collect()
    }

    /// GetRollJobs.
    pub(super) fn jobs_json(&self, job: u64) -> Result<Value> {
        let rows: Vec<Value> = self
            .jobs
            .iter()
            .rev()
            .filter(|j| job == 0 || j.id == job)
            .map(|j| {
                json!({"job": j.id, "name": j.name, "path": j.path, "state": j.state, "stage": Self::stage(j), "done": j.done.load(Ordering::Relaxed), "total": j.total.load(Ordering::Relaxed),
                       "error": j.error, "clip": j.clip, "cut": j.cut, "seconds": j.took})
            })
            .collect();
        ensure!(job == 0 || !rows.is_empty(), tx!("no roll render {job}"));
        Ok(Value::Array(rows))
    }
}

/// How many frames a title with a roll or crawl runs: until its last roll has gone.
fn roll_frames(doc: &titler::TitleDoc, w: u32, h: u32) -> i64 {
    titler::scroll::plans(doc, w, h).iter().map(|(_, p)| p.frames).max().unwrap_or(0) + 1
}

/// The title drawn frame by frame and handed to ffmpeg, straight color with its alpha:
/// ProRes 4444 at `path`.
#[allow(clippy::too_many_arguments)]
fn render_roll(doc: &titler::TitleDoc, path: &Path, size: (u32, u32), rate: (i32, i32), frames: i64, done: &AtomicI64, total: &AtomicI64, stop: &AtomicBool) -> Result<()> {
    let (w, h) = size;
    let n = if frames > 0 { frames } else { roll_frames(doc, w, h) };
    total.store(n, Ordering::Relaxed);
    if let Some(dir) = path.parent() {
        std::fs::create_dir_all(dir).with_context(|| tx!("making {folder}", folder = dir.display()))?;
    }
    let part = beside(path, ".part.mov");
    let mut enc = Command::new("ffmpeg")
        .args(["-hide_banner", "-loglevel", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgba", "-s", &format!("{w}x{h}"), "-framerate", &format!("{}/{}", rate.0, rate.1), "-i", "pipe:0"])
        // BT.709 said: FFmpeg turns RGB into Y'CbCr by BT.601 unless told, and the engine reads it as 709.
        .args(["-vf", "scale=out_color_matrix=bt709:out_range=tv", "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709"])
        .args(["-c:v", "prores_ks", "-profile:v", "4444", "-pix_fmt", "yuva444p10le", "-alpha_bits", "16", "-vendor", "apl0", "-f", "mov"])
        .arg(&part)
        .stdin(Stdio::piped())
        .stdout(Stdio::null())
        .stderr(Stdio::piped())
        .spawn()
        .context(tx!("starting ffmpeg"))?;
    let drawn = (|| -> Result<()> {
        let mut pipe = enc.stdin.take().expect("piped");
        for k in 0..n {
            ensure!(!stop.load(Ordering::Relaxed), tx!("canceled"));
            let (mut f, _) = titler::render(doc, k, w, h);
            T::straight(&mut f.rgba);
            if pipe.write_all(&f.rgba).is_err() {
                break; // ffmpeg has stopped: it says why below
            }
            done.store(k + 1, Ordering::Relaxed);
        }
        Ok(())
    })();
    let ended = match drawn {
        Ok(()) => enc.wait_with_output().map_err(anyhow::Error::from).and_then(|out| {
            ensure!(out.status.success(), match String::from_utf8_lossy(&out.stderr).trim().lines().last() { Some(last) => tx!("ffmpeg: {last}"), None => tx!("ffmpeg: it stopped with an error") });
            std::fs::rename(&part, path).with_context(|| tx!("writing {path}", path = path.display()))
        }),
        Err(e) => {
            let _ = enc.kill();
            let _ = enc.wait();
            Err(e)
        }
    };
    if ended.is_err() {
        let _ = std::fs::remove_file(&part);
    }
    ended
}

impl Controller {
    fn title_doc(&mut self, clip: u64) -> Result<(Value, Value)> {
        let props = self.object_props(clip)?;
        ensure!(props[titler::PROP].is_object(), tx!("clip {clip} is not a Titler title"));
        Ok((props[titler::PROP].clone(), props))
    }

    /// The library title files are kept in: the open project's own, else the one most of
    /// its clips' media is in (a project whose media went into a named library has none
    /// of its own); None while it has no media anywhere.
    fn title_library(&mut self) -> Result<Option<String>> {
        if let Some(own) = self.own_library() {
            return Ok(Some(own));
        }
        let mut count: BTreeMap<String, usize> = BTreeMap::new();
        for o in self.editing.every_object(&|o| o.kind == timeline::clip::CLIP)? {
            let tracks = o.props.get(timeline::clip::TRACKS).and_then(|v| serde_json::to_value(v).ok()).unwrap_or(Value::Null);
            for t in tracks.as_array().into_iter().flatten() {
                if let Some((lib, _)) = t["media"].as_str().and_then(|k| k.split_once('#')) {
                    *count.entry(lib.to_string()).or_default() += 1;
                }
            }
        }
        Ok(count.into_iter().max_by_key(|(_, n)| *n).map(|(lib, _)| lib))
    }

    fn title_prop(&mut self, target: u64, key: &str, value: &Value) -> Result<()> {
        self.sub(K::SetProperty(v1::SetProperty { target, key: key.into(), value_json: value.to_string(), remove: false }))?;
        Ok(())
    }

    pub(super) fn record_moving(&self) -> bool {
        let s = if self.active == v1::MonitorRole::Record { self.session.as_ref() } else { self.parked.session.as_ref() };
        s.is_some_and(|s| matches!(s.transport.motion(), Motion::Playing { num, .. } if num != 0))
    }

    /// A title clip made, put in its bin and cut in: one undo step.
    fn add_title_clip(&mut self, name: &str, doc: &Value, reference: Option<&Value>, bin: u64, length: i64, cut_in: bool) -> Result<(u64, bool)> {
        let label = tx!("New title {name}").shown();
        let cut = cut_in && self.monitor_of(v1::MonitorRole::Record).sequence != 0 && !self.record_moving();
        let clip = self.one_step(&label, |s| {
            let mut props = json!({titler::PROP: doc});
            if let Some(r) = reference {
                props[T::FILE_PROP] = r.clone();
            }
            let (clip, _) = s.sub(K::AddTitle(v1::AddTitle { name: name.into(), title_json: json!({"text": ""}).to_string(), length, props_json: props.to_string(), label: label.clone(), ..Default::default() }))?;
            if bin != 0 {
                let mut contents = s.object_props(bin)?[timeline::media_use::CONTENTS].as_array().cloned().unwrap_or_default();
                contents.push(clip.into());
                s.title_prop(bin, timeline::media_use::CONTENTS, &Value::Array(contents))?;
            }
            if cut {
                s.cut_title_in(&v1::CutTitleIn { clip })?;
            }
            Ok(clip)
        })?;
        if reference.is_some() {
            self.seen_title(clip, doc);
        }
        Ok((clip, cut))
    }

    /// CutTitleIn.
    pub(super) fn cut_title_in(&mut self, x: &v1::CutTitleIn) -> Result<(u64, String)> {
        let rec = self.monitor_of(v1::MonitorRole::Record);
        ensure!(rec.sequence != 0, tx!("load a sequence in the record monitor"));
        ensure!(!self.record_moving(), tx!("the record monitor is playing: stop it first"));
        let (seq, ff) = (rec.sequence, rec.frame_flicks.max(1));
        let at = rec.frame * ff;
        let length = self.clips_info(&[x.clip])?.first().and_then(|c| c["length"].as_i64()).filter(|l| *l > 0).unwrap_or(5 * timeline::time::FLICKS_PER_SECOND);
        let dur = length / ff * ff;
        ensure!(dur > 0, tx!("the clip is shorter than a frame"));
        self.one_step(&text::tr(tx_later!("Cut in the title")), |s| {
            let tl = s.timeline_json(seq, at, at + dur, &[])?;
            let video: Vec<&Value> = tl["tracks"].as_array().into_iter().flatten().filter(|t| t["kind"].as_str().is_some_and(|k| k.eq_ignore_ascii_case("video"))).collect();
            let busy = |t: &Value| t["items"].as_array().into_iter().flatten().any(|it| it["start"].as_i64().unwrap_or(0) < at + dur && it["start"].as_i64().unwrap_or(0) + it["dur"].as_i64().unwrap_or(0) > at);
            let track = match video.iter().skip(1).find(|t| !busy(t)) {
                Some(t) => t["id"].as_u64().unwrap_or(0),
                None => s.sub(K::AddTrack(v1::AddTrack { sequence: seq, kind: v1::TrackKind::Video as i32, name: format!("V{}", video.len() + 1), number: 0, close_gaps: false, ..Default::default() }))?.0,
            };
            let edit = json!({"kind": "overwrite", "sequence": seq, "clip": x.clip, "tracks": ["V1"], "source_in": 0, "dur": dur, "at": at, "patch": {"V1": track}, "precision": null, "props": {}, "unpatched": null});
            s.sub(K::EditSource(v1::EditSource { edit_json: edit.to_string(), label: String::new(), rules: Some(v1::EditRules::default()) }))?;
            Ok((0, json!({"track": track, "at": at, "dur": dur}).to_string()))
        })
    }

    /// A command that reads or writes title files started: what its thread will hand
    /// back, and what the loop does then. An error is its answer (or, needing every
    /// bin, has it wait for them).
    pub(super) fn start_title(&mut self, kind: &K) -> Result<(Receiver<Result<Value>>, Then)> {
        ensure!(self.editing.uid().is_some(), tx!("no project is open"));
        // Its edit is an undo step of its own, made once its file is written.
        ensure!(!self.editing.in_transaction() && !self.editing.sees_preview(), tx!("not inside a transaction or a preview: it is answered once its thread has read or written the title's file"));
        // What it names, read first (a bin or a clip of a bin not read yet).
        let named: Vec<u64> = match kind {
            K::MakeTitle(x) => vec![x.bin],
            K::KeepTitle(x) => vec![x.clip],
            K::SyncTitleFiles(x) => x.clips.clone(),
            K::ImportTitleFile(x) => vec![x.bin],
            _ => Vec::new(),
        };
        self.editing.ensure_named(&format!("{named:?}"), false)?;
        match kind {
            K::MakeTitle(x) => self.start_make_title(x),
            K::KeepTitle(x) => self.start_keep_title(x),
            K::SyncTitleFiles(x) => self.start_sync_titles(x),
            K::ImportTitleFile(x) => self.start_import_title(x),
            K::RemoveTitleFile(x) => self.start_remove_title_file(x),
            _ => bail!(tx!("not a command of this kind")),
        }
    }

    pub(super) fn wait_for_title(&mut self, id: u64, client: u64, name: &'static str, reply: Option<Sender<v1::ServerMessage>>, rx: Receiver<Result<Value>>, then: Then) {
        self.title_asks.push(TitleAsk { id, client, name, reply, rx, got: None, then });
    }

    /// The title commands whose threads are done: each one's edit made, and answered.
    pub(super) fn finish_titles(&mut self) {
        let mut k = 0;
        while k < self.title_asks.len() {
            let (got, since) = match self.title_asks[k].got.take() {
                Some((v, since)) => (Ok(v), since),
                None => match self.title_asks[k].rx.try_recv() {
                    Ok(r) => (r, Instant::now()),
                    Err(TryRecvError::Empty) => {
                        k += 1;
                        continue;
                    }
                    Err(TryRecvError::Disconnected) => (Err(anyhow!(tx!("the work was not done"))), Instant::now()),
                },
            };
            // An undo step of its own: a transaction another connection has open is
            // waited out (they are short).
            let got = match got {
                Ok(v) if self.editing.in_transaction() && since.elapsed() < TRANSACTION_WAIT => {
                    self.title_asks[k].got = Some((v, since));
                    k += 1;
                    continue;
                }
                Ok(_) if self.editing.in_transaction() => Err(anyhow!(tx!("a transaction stayed open: its file is written, the project not changed"))),
                other => other,
            };
            let a = self.title_asks.remove(k);
            self.client = a.client;
            self.editing.client = a.client;
            // Another connection's preview is committed first, as before any edit of this one's.
            if got.is_ok() && self.editing.in_preview() && !self.editing.sees_preview() {
                let _ = self.sub(K::Begin(v1::BeginTransaction { label: text::tr(tx_later!("Title")), preview: false })).and_then(|_| self.sub(K::Abort(v1::AbortTransaction::default())));
            }
            let out = got.and_then(|v| (a.then)(self, v));
            self.publish();
            self.answer(a.reply, a.client, a.id, a.name, out);
        }
    }

    /// Title `clip` is as its file has it, with `doc`: remembered, for an undo to follow.
    fn seen_title(&mut self, clip: u64, doc: &Value) {
        let project = self.editing.uid();
        if self.titles_seen.project != project {
            self.titles_seen = Seen { project, docs: BTreeMap::new() };
        }
        self.titles_seen.docs.insert(clip, T::digest(doc));
    }

    /// After an undo, a redo or a move through the history: the titles it changed have
    /// their files follow, as SyncTitleFiles brings them together, answered to no one.
    pub(super) fn titles_follow(&mut self, client: u64) {
        if self.titles_seen.docs.is_empty() || self.titles_seen.project != self.editing.uid() || self.editing.in_transaction() || self.editing.sees_preview() {
            return;
        }
        let seen: Vec<(u64, String)> = self.titles_seen.docs.iter().map(|(c, d)| (*c, d.clone())).collect();
        let changed: Vec<u64> = seen.into_iter().filter(|(clip, was)| self.object_props(*clip).is_ok_and(|p| p[titler::PROP].is_object() && T::digest(&p[titler::PROP]) != *was)).map(|(c, _)| c).collect();
        if changed.is_empty() {
            return;
        }
        match self.start_sync_titles(&v1::SyncTitleFiles { clips: changed }) {
            Ok((rx, then)) => self.wait_for_title(0, client, "sync_title_files", None, rx, then),
            Err(e) => eprintln!("a title's file after an undo: {e:#}"),
        }
    }

    fn same_project(&self, was: &Option<String>) -> Result<()> {
        ensure!(*was == self.editing.uid(), tx!("another project is open"));
        Ok(())
    }

    fn start_make_title(&mut self, x: &v1::MakeTitle) -> Result<(Receiver<Result<Value>>, Then)> {
        let mut doc = if !x.doc_json.trim().is_empty() {
            serde_json::from_str::<Value>(&x.doc_json).context(tx!("doc_json must be JSON"))?
        } else if !x.preset.is_empty() {
            let values = if x.values_json.trim().is_empty() { Value::Null } else { serde_json::from_str(&x.values_json).context(tx!("values_json must be JSON"))? };
            let mut d = T::document(&x.preset, &presets_folder())?;
            T::fill(&mut d, &values)?;
            d
        } else {
            Value::Null
        };
        let name = match (x.name.trim(), doc["preset"]["title"].as_str().filter(|t| !t.is_empty() && x.doc_json.trim().is_empty())) {
            (n, _) if !n.is_empty() => n.to_string(),
            (_, Some(title)) => title.to_string(),
            _ => {
                let names: HashSet<String> = self
                    .editing
                    .every_object(&|o| o.kind == timeline::clip::CLIP)?
                    .iter()
                    .filter_map(|o| o.props.get("editbrain.name").and_then(|v| serde_json::to_value(v).ok()).and_then(|v| v.as_str().map(str::to_owned)))
                    .collect();
                T::untitled(&names)
            }
        };
        if doc.is_null() {
            doc = T::new_doc(&name, x.content.trim());
        }
        ensure!(doc.is_object(), tx!("a title's document is a JSON object"));
        titler::TitleDoc::from_json(&doc.to_string()).map_err(|e| anyhow!(e))?;
        if x.hold_scripts {
            T::hold_scripts(&mut doc);
        }
        if x.bin != 0 {
            ensure!(self.object_props(x.bin)?.is_object(), tx!("no bin {bin}", bin = x.bin));
        }
        ensure!(x.length >= 0, tx!("a title's length is not negative"));
        let library = self.title_library()?;
        let (project, bin, length, cut_in) = (self.editing.uid(), x.bin, x.length, x.cut_in);
        let (named, mut made) = (name.clone(), doc);
        let rx = aside("make title", move || {
            let frames = made["duration_frames"].as_i64().filter(|n| *n > 0).unwrap_or(240);
            let (errors, _) = run_scripts(&mut made, frames, 24.0, false)?;
            let kept = attach(library.as_deref(), &named, &made)?;
            Ok(json!({"doc": made, "errors": errors, "ref": kept.as_ref().map(|(r, _)| r), "file": kept.as_ref().map(|(_, p)| p)}))
        })?;
        Ok((
            rx,
            Box::new(move |s: &mut Controller, out: Value| {
                let made = s.same_project(&project).and_then(|_| s.add_title_clip(&name, &out["doc"], Some(&out["ref"]).filter(|r| r.is_object()), bin, length, cut_in));
                match made {
                    Ok((clip, cut)) => Ok((clip, json!({"clip": clip, "name": name, "cut": cut, "file": out["file"], "script_errors": out["errors"]}).to_string())),
                    Err(e) => {
                        // Its file is no title's: taken away again, off this thread.
                        if let Some(file) = out["file"].as_str().map(PathBuf::from) {
                            let _ = std::thread::Builder::new().name("title file".into()).spawn(move || {
                                let _ = std::fs::remove_file(&file);
                                remember(&file, None);
                            });
                        }
                        Err(e)
                    }
                }
            }),
        ))
    }

    fn start_keep_title(&mut self, x: &v1::KeepTitle) -> Result<(Receiver<Result<Value>>, Then)> {
        let (was, props) = self.title_doc(x.clip)?;
        let doc: Value = serde_json::from_str(&x.doc_json).context(tx!("doc_json must be JSON"))?;
        ensure!(doc.is_object(), tx!("a title's document is a JSON object"));
        titler::TitleDoc::from_json(&doc.to_string()).map_err(|e| anyhow!(e))?;
        let (clip, project, changed) = (x.clip, self.editing.uid(), was != doc);
        self.seen_title(clip, &doc);
        let reference = props[T::FILE_PROP].clone();
        if reference.is_object() {
            if changed {
                self.title_prop(clip, titler::PROP, &doc)?;
            }
            let theirs = doc.clone();
            let rx = aside("keep title", move || bring_together(&theirs, &reference).map(|(what, taken)| json!({"what": what, "taken": taken})))?;
            return Ok((
                rx,
                Box::new(move |s: &mut Controller, out: Value| {
                    s.same_project(&project)?;
                    let what = s.take_title(clip, &doc, out["what"].as_str().unwrap_or(""), &out["taken"]);
                    Ok((0, json!({"file": what}).to_string()))
                }),
            ));
        }
        // A title from before files: given one with this edit, one undo step.
        let library = self.title_library()?;
        let name = props["editbrain.name"].as_str().filter(|n| !n.is_empty()).unwrap_or("Title").to_string();
        let theirs = doc.clone();
        let rx = aside("keep title", move || Ok(json!({"ref": attach(library.as_deref(), &name, &theirs)?.map(|(r, _)| r)})))?;
        Ok((
            rx,
            Box::new(move |s: &mut Controller, out: Value| {
                s.same_project(&project)?;
                let attached = out["ref"].is_object();
                match (changed, attached) {
                    (false, false) => {}
                    (true, false) => s.title_prop(clip, titler::PROP, &doc)?,
                    (false, true) => s.title_prop(clip, T::FILE_PROP, &out["ref"])?,
                    (true, true) => s.one_step(&text::tr(tx_later!("Title edit")), |s| {
                        s.title_prop(clip, titler::PROP, &doc)?;
                        s.title_prop(clip, T::FILE_PROP, &out["ref"])
                    })?,
                }
                Ok((0, json!({"file": if attached { "attached" } else { "" }}).to_string()))
            }),
        ))
    }

    /// What a title's thread found, finished here: a file changed elsewhere taken into
    /// the clip (one undo step) if the clip is still as it was, and remembered. What
    /// happened.
    fn take_title(&mut self, clip: u64, was: &Value, what: &str, taken: &Value) -> String {
        if !taken.is_object() {
            return what.to_string();
        }
        match self.title_doc(clip) {
            Ok((now, _)) if now == *was => match self.title_prop(clip, titler::PROP, &taken["doc"]) {
                Ok(()) => {
                    if let Some(path) = taken["path"].as_str() {
                        remember(Path::new(path), taken["digest"].as_str());
                    }
                    self.seen_title(clip, &taken["doc"]);
                    "taken".into()
                }
                Err(e) => format!("failed: {e:#}"),
            },
            // Edited meanwhile: left for the next time they are brought together.
            Ok(_) => "same".into(),
            Err(e) => format!("failed: {e:#}"),
        }
    }

    fn start_sync_titles(&mut self, x: &v1::SyncTitleFiles) -> Result<(Receiver<Result<Value>>, Then)> {
        // (clip, its name, its document, its file reference)
        let mut titles: Vec<(u64, String, Value, Value)> = Vec::new();
        for id in &x.clips {
            if let Ok(props) = self.object_props(*id)
                && props[titler::PROP].is_object()
            {
                titles.push((*id, props["editbrain.name"].as_str().filter(|n| !n.is_empty()).unwrap_or("Title").to_string(), props[titler::PROP].clone(), props[T::FILE_PROP].clone()));
            }
        }
        for (clip, _, doc, _) in &titles {
            self.seen_title(*clip, doc);
        }
        let library = if titles.iter().any(|t| !t.3.is_object()) { self.title_library()? } else { None };
        let project = self.editing.uid();
        let theirs = titles.clone();
        let rx = aside("title files", move || {
            let rows: Vec<Value> = theirs
                .iter()
                .map(|(_, name, doc, reference)| {
                    let r = if reference.is_object() {
                        bring_together(doc, reference).map(|(what, taken)| json!({"what": what, "taken": taken}))
                    } else {
                        attach(library.as_deref(), name, doc).map(|kept| json!({"what": if kept.is_some() { "attached" } else { "" }, "ref": kept.map(|(r, _)| r)}))
                    };
                    r.unwrap_or_else(|e| json!({"what": format!("failed: {e:#}")}))
                })
                .collect();
            Ok(Value::Array(rows))
        })?;
        Ok((
            rx,
            Box::new(move |s: &mut Controller, out: Value| {
                s.same_project(&project)?;
                let mut count: BTreeMap<String, usize> = BTreeMap::new();
                for ((clip, _, doc, _), row) in titles.iter().zip(out.as_array().into_iter().flatten()) {
                    let mut what = s.take_title(*clip, doc, row["what"].as_str().unwrap_or(""), &row["taken"]);
                    if row["ref"].is_object()
                        && let Err(e) = s.title_prop(*clip, T::FILE_PROP, &row["ref"])
                    {
                        what = format!("failed: {e:#}");
                    }
                    *count.entry(what).or_default() += 1;
                }
                Ok((0, json!(count).to_string()))
            }),
        ))
    }

    fn start_import_title(&mut self, x: &v1::ImportTitleFile) -> Result<(Receiver<Result<Value>>, Then)> {
        ensure!(!x.path.is_empty(), tx!("name a title file"));
        if x.bin != 0 {
            ensure!(self.object_props(x.bin)?.is_object(), tx!("no bin {bin}", bin = x.bin));
        }
        let library = self.title_library()?;
        let (project, bin, path) = (self.editing.uid(), x.bin, PathBuf::from(&x.path));
        let rx = aside("import title", move || {
            let file = path.file_name().map(|n| n.to_string_lossy().into_owned()).unwrap_or_default();
            let mut doc = read_title(&path).filter(|d| titler::TitleDoc::from_json(&d.to_string()).is_ok()).ok_or_else(|| anyhow!(tx!("{file} is not a title file")))?;
            // Made elsewhere: its scripts run only when the person says.
            T::hold_scripts(&mut doc);
            let title = path.file_stem().map(|s| s.to_string_lossy().into_owned()).unwrap_or_else(|| "Title".into());
            let full = std::path::absolute(&path).unwrap_or_else(|_| path.clone());
            // In a library here: it stays where it is.
            let at_home = crate::libraries::parts().into_iter().filter(|p| p.online).find_map(|p| {
                let rel = full.strip_prefix(media_of(&p)).ok()?.components().map(|c| c.as_os_str().to_string_lossy().into_owned()).collect::<Vec<_>>().join("/");
                inside(&rel).then(|| json!({"library": p.library, "part": p.id, "path": rel}))
            });
            let (reference, kept) = match at_home {
                Some(r) => {
                    remember(&path_of(&r).unwrap_or(full), Some(&T::digest(&doc)));
                    (Some(r), path.clone())
                }
                None => match attach(library.as_deref(), &title, &doc)? {
                    Some((r, p)) => (Some(r), p),
                    None => (None, PathBuf::new()),
                },
            };
            Ok(json!({"doc": doc, "name": title, "ref": reference, "file": if reference.is_some() { json!(kept) } else { Value::Null }}))
        })?;
        Ok((
            rx,
            Box::new(move |s: &mut Controller, out: Value| {
                s.same_project(&project)?;
                let name = out["name"].as_str().unwrap_or("Title").to_string();
                let (clip, _) = s.add_title_clip(&name, &out["doc"], Some(&out["ref"]).filter(|r| r.is_object()), bin, 0, false)?;
                Ok((clip, json!({"clip": clip, "name": name, "file": out["file"]}).to_string()))
            }),
        ))
    }

    /// The open project's title clips that point at files: (clip, its reference).
    fn title_refs(&mut self) -> Result<Vec<(u64, Value)>> {
        Ok(self
            .editing
            .every_object(&|o| o.kind == timeline::clip::CLIP && o.props.contains_key(T::FILE_PROP))?
            .iter()
            .filter_map(|o| Some((o.id, serde_json::to_value(o.props.get(T::FILE_PROP)?).ok()?)))
            .collect())
    }

    fn start_remove_title_file(&mut self, x: &v1::RemoveTitleFile) -> Result<(Receiver<Result<Value>>, Then)> {
        ensure!(inside(&x.path) && x.path.ends_with(T::EXT), tx!("a title file's path is \"titles/<name>.ebtitle\", not {path:?}", path = x.path));
        let users: Vec<u64> = self.title_refs()?.into_iter().filter(|(_, r)| r["path"] == x.path.as_str() && r["library"] == x.library.as_str()).map(|(c, _)| c).collect();
        ensure!(users.is_empty(), tx!("a title of this project is kept in it (clip {users}): remove the title first", users = users[0]));
        let (part, rel) = (x.part.clone(), x.path.clone());
        let rx = aside("remove title file", move || {
            let part = crate::libraries::parts().into_iter().find(|p| p.online && p.id == part).ok_or_else(|| anyhow!(tx!("the library part {part} is not here")))?;
            let path = under(&media_of(&part), &rel);
            ensure!(path.is_file(), tx!("no title file {path}", path = path.display()));
            crate::trash::put(&path)?;
            remember(&path, None);
            Ok(json!({"removed": path}))
        })?;
        Ok((rx, Box::new(|_: &mut Controller, out: Value| Ok((0, out.to_string())))))
    }

    /// GetTitleFiles: the library and the clips that point at its files found here, its
    /// folders listed on a thread of its own.
    pub(super) fn title_files_job(&mut self, q: &v1::GetTitleFiles) -> Result<impl FnOnce() -> Result<Value> + Send + 'static> {
        let library = if q.library.is_empty() { self.title_library()? } else { Some(q.library.clone()) };
        let refs = if self.editing.uid().is_some() { self.title_refs()? } else { Vec::new() };
        Ok(move || {
            let library = library.map(|l| crate::libraries::id(&l).unwrap_or(l));
            let mut files = Vec::new();
            for part in library.iter().flat_map(|l| crate::libraries::parts_of(l)).filter(|p| p.online) {
                let folder = media_of(&part).join(T::FOLDER);
                let mut names: Vec<String> = std::fs::read_dir(&folder).into_iter().flatten().flatten().filter_map(|e| e.file_name().into_string().ok()).filter(|n| n.ends_with(T::EXT)).collect();
                names.sort();
                for file in names {
                    let rel = format!("{}/{file}", T::FOLDER);
                    let path = folder.join(&file);
                    let modified = std::fs::metadata(&path).and_then(|m| m.modified()).ok().and_then(|t| t.duration_since(std::time::UNIX_EPOCH).ok()).map(|d| d.as_secs_f64());
                    let clips: Vec<u64> = refs.iter().filter(|(_, r)| r["path"] == rel.as_str() && (r["part"] == part.id.as_str() || r["library"] == part.library.as_str())).map(|(c, _)| *c).collect();
                    files.push(json!({"library": part.library, "part": part.id, "path": rel, "file": path, "name": file.trim_end_matches(T::EXT), "modified": modified, "clips": clips}));
                }
            }
            Ok(json!({"library": library, "files": files}))
        })
    }

    /// The frames a title's scripts run over and the rate: the document's
    /// duration_frames, else its clip's length at the record monitor's rate (at most
    /// MAX_FRAMES), else 240; at the record monitor's rate, else 24.
    fn script_span(&mut self, doc: &Value, clip: u64) -> (i64, f64) {
        let record = if self.active == v1::MonitorRole::Record { self.session.as_ref() } else { self.parked.session.as_ref() };
        let rate = record.map(|s| (s.rate.num as i64, s.rate.den as i64)).filter(|(n, d)| *n > 0 && *d > 0);
        let fps = rate.map_or(24.0, |(n, d)| n as f64 / d as f64);
        if let Some(n) = doc["duration_frames"].as_i64().filter(|n| *n > 0) {
            return (n, fps);
        }
        let frame = rate.map_or(timeline::time::FLICKS_PER_SECOND / 24, |(n, d)| timeline::time::FLICKS_PER_SECOND * d / n);
        let length = if clip == 0 { None } else { self.clips_info(&[clip]).ok().and_then(|c| c.first().and_then(|c| c["length"].as_i64())) };
        (length.map(|l| l / frame.max(1)).filter(|n| *n > 0).map_or(240, |n| n.min(T::MAX_FRAMES)), fps)
    }

    /// RunTitleScripts: the document taken here, its scripts run on a thread of its own.
    pub(super) fn run_title_scripts_job(&mut self, q: &v1::RunTitleScripts) -> Result<impl FnOnce() -> Result<Value> + Send + 'static> {
        let mut doc: Value = if q.doc_json.trim().is_empty() { self.title_doc(q.clip)?.0 } else { serde_json::from_str(&q.doc_json).context(tx!("doc_json must be JSON"))? };
        ensure!(doc.is_object(), tx!("a title's document is a JSON object"));
        let (span, rate) = self.script_span(&doc, q.clip);
        let (frames, fps, force) = (if q.length > 0 { q.length } else { span }.clamp(1, T::MAX_FRAMES), if q.fps > 0.0 { q.fps } else { rate }, q.force);
        Ok(move || {
            let (errors, ran) = run_scripts(&mut doc, frames, fps, force)?;
            Ok(json!({"doc": doc, "errors": errors, "ran": ran, "length": frames, "fps": fps}))
        })
    }

    /// GetTitlePresets.
    pub(super) fn title_presets(&mut self, q: &v1::GetTitlePresets) -> Result<Value> {
        let folder = presets_folder();
        let doc = if q.name.is_empty() {
            Value::Null
        } else {
            let mut d = T::document(&q.name, &folder)?;
            if !q.values_json.trim().is_empty() {
                T::fill(&mut d, &serde_json::from_str::<Value>(&q.values_json).context(tx!("values_json must be JSON"))?)?;
            }
            d
        };
        Ok(json!({"presets": T::presets(&folder), "folder": folder, "doc": doc}))
    }

    /// SaveTitlePreset.
    pub(super) fn save_title_preset(&mut self, x: &v1::SaveTitlePreset) -> Result<(u64, String)> {
        let doc: Value = if x.doc_json.trim().is_empty() { self.title_doc(x.clip)?.0 } else { serde_json::from_str(&x.doc_json).context(tx!("doc_json must be JSON"))? };
        ensure!(doc.is_object(), tx!("a title's document is a JSON object"));
        let name = ingest::names::file_name(x.name.trim(), "My title");
        let path = presets_folder().join(format!("{name}{}", T::EXT));
        write_text(&path, &T::text_of(&T::as_preset(&doc, &name, &x.group)))?;
        Ok((0, json!({"name": format!("saved:{name}"), "title": name, "path": path}).to_string()))
    }

    /// RemoveTitlePreset.
    pub(super) fn remove_title_preset(&mut self, x: &v1::RemoveTitlePreset) -> Result<(u64, String)> {
        let name = x.name.strip_prefix("saved:").ok_or_else(|| anyhow!(tx!("{name:?} is a built-in preset: only a saved one (\"saved:<name>\") is removed", name = x.name)))?;
        ensure!(!name.is_empty() && ingest::names::check(name).is_none(), tx!("no saved preset {name:?}", name = x.name));
        let path = presets_folder().join(format!("{name}{}", T::EXT));
        ensure!(path.is_file(), tx!("no saved preset {name:?}", name = x.name));
        std::fs::remove_file(&path).with_context(|| tx!("removing {path}", path = path.display()))?;
        Ok((0, json!({"removed": x.name}).to_string()))
    }

    /// TitlerQuery's ops that change or look into a document without drawing it.
    pub(super) fn titler_doc_op(&mut self, q: &v1::TitlerQuery) -> Result<Option<String>> {
        if q.op == "script_examples" {
            return Ok(Some(T::script_examples().to_string()));
        }
        if !matches!(q.op.as_str(), "fill" | "scripts" | "hold") {
            return Ok(None);
        }
        let mut doc: Value = if q.doc_json.trim().is_empty() { self.title_doc(q.clip)?.0 } else { serde_json::from_str(&q.doc_json).context(tx!("doc_json must be JSON"))? };
        Ok(Some(match q.op.as_str() {
            "fill" => {
                T::fill(&mut doc, &serde_json::from_str::<Value>(&q.values_json).context(tx!("values_json must be JSON"))?)?;
                doc.to_string()
            }
            "hold" => {
                T::hold_scripts(&mut doc);
                doc.to_string()
            }
            _ => {
                let (length, fps) = self.script_span(&doc, q.clip);
                json!({"has": T::has_scripts(&doc), "held": T::held(&doc), "length": length, "fps": fps}).to_string()
            }
        }))
    }

    /// RenderRoll.
    pub(super) fn render_roll(&mut self, x: &v1::RenderRoll) -> Result<(u64, String)> {
        let (mut doc, mut title) = (Value::Null, "Title".to_string());
        if x.clip != 0 {
            let (of_clip, props) = self.title_doc(x.clip)?;
            doc = of_clip;
            if let Some(n) = props["editbrain.name"].as_str().filter(|n| !n.is_empty()) {
                title = n.to_string();
            }
        }
        if !x.doc_json.trim().is_empty() {
            doc = serde_json::from_str(&x.doc_json).context(tx!("doc_json must be JSON"))?;
        }
        let doc = titler::TitleDoc::from_json(&doc.to_string()).map_err(|e| anyhow!(e))?;
        ensure!((x.width == 0) == (x.height == 0), tx!("a size is a width and a height, or neither"));
        ensure!((x.rate_num == 0) == (x.rate_den == 0) && x.rate_num >= 0 && x.rate_den >= 0, tx!("a rate is rate_num over rate_den, or neither"));
        ensure!(x.frames >= 0, tx!("frames is not negative"));
        ensure!(x.bin.is_empty() || self.editing.uid().is_some(), tx!("no project is open to bring it into"));
        ensure!(x.bin.is_empty() || x.path.is_empty(), tx!("a roll is written to a path, or brought into a bin: not both"));
        let record = if self.active == v1::MonitorRole::Record { self.session.as_ref() } else { self.parked.session.as_ref() };
        let size = match (x.width, record.map(|s| s.canvas)) {
            (0, Some((w, h))) if w > 0 && h > 0 => (w, h),
            (0, _) => (1920, 1080),
            (w, _) => (w.min(8192), x.height.min(8192)),
        };
        let rate = match (x.rate_num, record.map(|s| (s.rate.num as i32, s.rate.den as i32))) {
            (0, Some((n, d))) if n > 0 && d > 0 => (n, d),
            (0, _) => (24, 1),
            (n, _) => (n, x.rate_den),
        };
        let asked = if x.name.trim().is_empty() { format!("{title} roll") } else { x.name.trim().to_string() };
        let name = ingest::names::file_name(&asked, "Title roll");
        let folder = (!x.bin.is_empty()).then(|| shared::cache_root().join("rolls").join(hex(12)));
        let path = match (&folder, x.path.is_empty()) {
            (Some(f), _) => f.join(format!("{name}.mov")),
            (None, true) => self.output_folder().join(format!("{name}.mov")),
            (None, false) => PathBuf::from(&x.path),
        };
        let r = &mut self.rolls;
        let id = r.next;
        r.next += 1;
        while r.jobs.len() >= KEPT
            && let Some(old) = r.jobs.iter().position(|j| j.phase == Phase::Done)
        {
            r.jobs.remove(old);
        }
        let job = Roll {
            id,
            name: name.clone(),
            path: path.clone(),
            state: "rendering",
            phase: Phase::Rendering,
            done: Arc::new(AtomicI64::new(0)),
            total: Arc::new(AtomicI64::new(x.frames)),
            error: String::new(),
            clip: None,
            cut: String::new(),
            began: Instant::now(),
            took: None,
            stop: Arc::new(AtomicBool::new(false)),
            bin: x.bin.clone(),
            cut_in: x.cut_in,
            project: self.editing.uid(),
            folder,
            ingest: None,
        };
        let (done, total, stop, tx, frames, to) = (job.done.clone(), job.total.clone(), job.stop.clone(), r.tx.clone(), x.frames, path.clone());
        r.jobs.push(job);
        let back = r.tx.clone();
        let started = std::thread::Builder::new().name("render roll".into()).spawn(move || {
            let _ = tx.send((id, render_roll(&doc, &to, size, rate, frames, &done, &total, &stop)));
        });
        if let Err(e) = started {
            let _ = back.send((id, Err(e.into())));
        }
        Ok((0, json!({"job": id, "path": path}).to_string()))
    }

    /// CancelRenderRoll.
    pub(super) fn cancel_render_roll(&mut self, x: &v1::CancelRenderRoll) -> Result<(u64, String)> {
        let mut told = 0;
        for j in self.rolls.jobs.iter().filter(|j| (x.job == 0 || j.id == x.job) && j.phase == Phase::Rendering) {
            j.stop.store(true, Ordering::Relaxed);
            told += 1;
        }
        ensure!(x.job == 0 || told > 0 || self.rolls.jobs.iter().any(|j| j.id == x.job), tx!("no roll render {job}", job = x.job));
        Ok((0, json!({"cancelled": told}).to_string()))
    }

    fn roll_end(&mut self, id: u64, error: Option<String>) {
        let Some(j) = self.rolls.job(id) else { return };
        (j.state, j.phase, j.took) = (if error.is_some() { "failed" } else { "done" }, Phase::Done, Some(j.began.elapsed().as_secs_f64()));
        j.error = error.unwrap_or_default();
        if let Some(folder) = j.folder.take() {
            let _ = std::fs::remove_dir_all(folder);
        }
    }

    /// A roll written, to be brought in: ingested into its bin.
    fn roll_in(&mut self, id: u64) -> Result<()> {
        let Some(j) = self.rolls.job(id) else { return Ok(()) };
        ensure!(j.project == self.editing.uid(), tx!("another project is open"));
        let (path, bin) = (j.path.display().to_string(), j.bin.clone());
        let (_, reply) = self.sub(K::Ingest(v1::Ingest { paths: vec![path], bin, ..Default::default() }))?;
        let jobs: Value = serde_json::from_str(&reply)?;
        let (library, n) = (jobs[0]["library"].as_str().unwrap_or_default().to_string(), jobs[0]["job"].as_i64().unwrap_or(0));
        ensure!(!matches!(jobs[0]["state"].as_str(), Some("rejected" | "failed")), tx!("it didn't come into the library: {state}: {note}", state = jobs[0]["state"].as_str().unwrap_or(""), note = jobs[0]["note"].as_str().unwrap_or_default()));
        self.dialogue.token += 1;
        let token = self.dialogue.token;
        match self.into_bins.iter_mut().rev().find(|b| b.made.is_none() && b.ingest.as_ref().is_some_and(|(l, j)| *l == library && *j == n)) {
            Some(b) => b.made = Some(token),
            None => bail!("it didn't come into the library: its ingest was not queued"),  // not text
        }
        if let Some(j) = self.rolls.job(id) {
            (j.phase, j.ingest) = (Phase::Ingest, Some(((library, n), token)));
        }
        Ok(())
    }

    /// Roll renders, each turn of the loop: those written brought into their bins, those
    /// whose clips are in cut in when asked, their working folders removed.
    pub(super) fn follow_rolls(&mut self) {
        if self.rolls.jobs.iter().all(|j| j.phase == Phase::Done) {
            return;
        }
        while let Ok((id, r)) = self.rolls.rx.try_recv() {
            match r {
                Err(e) => self.roll_end(id, Some(format!("{e:#}"))),
                Ok(()) if self.rolls.job(id).is_some_and(|j| j.bin.is_empty()) => self.roll_end(id, None),
                Ok(()) => {
                    if let Err(e) = self.roll_in(id) {
                        self.roll_end(id, Some(format!("{e:#}")));
                    }
                }
            }
        }
        if !self.rolls.jobs.iter().any(|j| j.phase == Phase::Ingest) || self.editing.in_transaction() || self.editing.in_preview() {
            return;
        }
        let ingests = self.ingester.jobs();
        let coming: Vec<(u64, (String, i64), u64)> = self.rolls.jobs.iter().filter(|j| j.phase == Phase::Ingest).filter_map(|j| j.ingest.clone().map(|(i, t)| (j.id, i, t))).collect();
        for (id, ingest, token) in coming {
            let r = match self.dialogue.brought.remove(&token) {
                Some(r) => Some(r),
                None => match ingests.iter().find(|i| i.library == ingest.0 && i.job == ingest.1) {
                    Some(i) if i.moved_to.is_some() => {
                        if let Some(j) = self.rolls.job(id) {
                            j.ingest = Some((i.moved_to.clone().expect("some"), token));
                        }
                        None
                    }
                    Some(i) if matches!(i.state.as_str(), "queued" | "running" | "full" | "done") => None,
                    Some(i) => Some(Err(format!("{}: {}", i.state, i.note))),
                    None => Some(Err("its ingest was cleared".into())),
                },
            };
            match r {
                None => {}
                Some(Err(e)) => self.roll_end(id, Some(format!("it didn't come into the library: {e}"))),
                Some(Ok(clip)) => {
                    let Some(j) = self.rolls.job(id) else { continue };
                    j.clip = Some(clip);
                    let (cut_in, same) = (j.cut_in, j.project == self.editing.uid());
                    let cut = match (cut_in, same) {
                        (false, _) => String::new(),
                        (true, false) => "not cut in: another project is open".into(),
                        (true, true) => match self.cut_title_in(&v1::CutTitleIn { clip }) {
                            Ok(_) => "cut in at the playhead".into(),
                            Err(e) => format!("not cut in: {e:#}"),
                        },
                    };
                    if let Some(j) = self.rolls.job(id) {
                        j.cut = cut;
                    }
                    self.roll_end(id, None);
                }
            }
        }
    }
}

/// The answers of the title queries worked out on threads of their own.
pub(super) fn files_reply(v: Value) -> query_reply::Kind {
    query_reply::Kind::TitleFiles(v1::TitleFiles { json: v.to_string() })
}

pub(super) fn scripts_reply(v: Value) -> query_reply::Kind {
    query_reply::Kind::RunTitleScripts(v1::TitleScriptsRun { json: v.to_string() })
}

/// GetCredits, for a thread of its own.
pub(super) fn credits_job(q: &v1::GetCredits) -> impl FnOnce() -> Result<query_reply::Kind> + Send + 'static {
    let path = PathBuf::from(&q.path);
    move || {
        let raw = std::fs::read(&path).with_context(|| tx!("reading {path}", path = path.display()))?;
        let name = path.file_name().map(|n| n.to_string_lossy().into_owned()).unwrap_or_default();
        Ok(query_reply::Kind::Credits(v1::Credits { text: T::credits_text(&String::from_utf8_lossy(&raw), &name) }))
    }
}

/// A request to send again once every bin is read.
pub(super) fn again(msg: v1::ClientMessage, reply: Option<Sender<v1::ServerMessage>>, client: u64) -> Request {
    Request { msg, reply, client, events: None }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_reference_reaches_the_file_attach_wrote() {
        let media = Path::new("lib").join("media");
        let written = media.join(T::FOLDER).join("Name and role.ebtitle");
        assert_eq!(under(&media, "titles/Name and role.ebtitle"), written);
        assert_eq!(key(&under(&media, "titles/Name and role.ebtitle")), key(&written));
    }

    #[test]
    fn one_file_is_one_key_however_its_path_is_spelled() {
        let written = Path::new("lib").join("media").join("titles").join("x.ebtitle");
        let mixed = Path::new("lib").join("media").join("titles/x.ebtitle");
        assert_eq!(key(&mixed), key(&written));
        assert_eq!(key(&written), written.display().to_string());
    }
}
