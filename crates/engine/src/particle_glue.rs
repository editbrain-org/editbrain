//! Particle clips' commands and queries beyond drawing (docs/tracking-particles-spec.md):
//! a new clip from a look (MakeParticles), another look or a sprite for one
//! (SetParticlesLook, SetParticlesSprite), the looks there are and the person's own
//! (GetParticlesLooks, SaveParticlesLook, RemoveParticlesLook), the sound under a clip
//! worked out and kept on it (ListenParticles) and a clip written to media
//! (BakeParticles), with CancelParticlesJob and GetParticlesJobs.
//!
//! A listen renders the stretch of the sequence under the item through the render queue,
//! reads that sound on a thread of its own, and `follow_particles` keeps what was heard
//! on the clip. A bake is drawn frame by frame on a thread of its own and handed to
//! ffmpeg; `follow_particles` brings the files into the Baked bin and makes the edit. A
//! clip's frames are made into a sprite's pictures on a thread too, the command answered
//! once the engine's loop has set the clip's document.

use text::{tx, tx_later};
use std::collections::HashSet;
use std::io::Write;
use std::path::{Path, PathBuf};
use std::process::{Child, Command, Stdio};
use std::sync::Arc;
use std::sync::atomic::{AtomicBool, AtomicI64, Ordering};
use std::sync::mpsc::{Receiver, Sender};
use std::time::Instant;

use anyhow::{Context, Result, anyhow, bail, ensure};
use api::v1::{self, command::Kind as K};
use serde_json::{Value, json};
use sha2::{Digest, Sha256};

use super::Controller;
use super::dialogue_glue::hex;
use super::titles_glue::{Then, aside, beside, config, write_text};
use crate::particle_clips as P;

/// Particle jobs kept for GetParticlesJobs.
const KEPT: usize = 100;
/// A clip's frames as a sprite: each frame's width, and how many at most.
const SPRITE_SIZE: u32 = 128;
const SPRITE_FRAMES: u32 = 48;

/// A particle clip's length for `seconds` at `rate`: whole frames of that rate (at
/// least one), and their length in flicks. The clip is as long as its document says: a
/// length rounded at another rate would cut in a frame short ("3 seconds" in a 24 fps
/// cut is 72 frames, its document's and its item's).
fn whole_frames(seconds: f64, rate: (i64, i64)) -> Result<(i64, i64)> {
    let frame = timeline::time::frame_flicks(rate.0, rate.1).ok_or_else(|| anyhow!(tx!("{num}/{den} is not a supported frame rate", num = rate.0, den = rate.1)))?;
    let frames = ((seconds * rate.0 as f64 / rate.1 as f64).round() as i64).max(1);
    Ok((frames, frames * frame))
}

/// The name of a command answered once a thread has done its files, as the stream says it.
pub(super) fn aside_name(kind: &K) -> Option<&'static str> {
    matches!(kind, K::SetParticlesSprite(_)).then_some("set_particles_sprite")
}

fn looks_folder() -> PathBuf {
    config().join(P::LOOKS_FOLDER)
}

#[derive(Clone, Copy, PartialEq, Eq)]
enum Phase {
    /// A listen: the sound under the item is in the render queue.
    Renders,
    /// On its thread: listening, or baking.
    Working,
    /// A bake written: on its way into its bin.
    Ingest,
    Done,
}

/// What a job's thread hands back.
enum Made {
    Heard(Vec<Vec<f64>>),
    Baked { name: String, picture: PathBuf, matte: Option<PathBuf>, recipe: Option<PathBuf> },
}

/// What a listen needs beyond the job.
struct Listen {
    render: u64,
    wav: PathBuf,
    source: &'static str,
    fps: f64,
    frames: usize,
    source_in: usize,
    /// What its thread heard, until it is kept on the clip.
    rows: Option<Vec<Vec<f64>>>,
    heard: Option<(usize, usize)>,
}

/// What a bake needs beyond the job.
struct Bake {
    form: &'static str,
    /// The document as the clip had it when asked: the recipe.
    doc: Value,
    sequence: u64,
    item: u64,
    cut_in: bool,
    picture: Option<PathBuf>,
    matte: Option<PathBuf>,
    recipe: Option<PathBuf>,
    clip: Option<u64>,
    cut: String,
    /// The ingests it waits on to put their clips in the bin: the picture's, the matte's.
    ingest: Option<((String, i64), u64)>,
    matte_ingest: Option<((String, i64), u64)>,
    matte_error: Option<String>,
}

struct Job {
    id: u64,
    name: String,
    /// The particle clip.
    particles: u64,
    state: &'static str,
    phase: Phase,
    done: Arc<AtomicI64>,
    total: i64,
    error: String,
    began: Instant,
    took: Option<f64>,
    stop: Arc<AtomicBool>,
    project: Option<String>,
    /// Its working folder, removed when it ends.
    folder: Option<PathBuf>,
    listen: Option<Listen>,
    bake: Option<Bake>,
}

/// The particle jobs: this session's listens and bakes, and what their threads say.
pub struct ParticleJobs {
    jobs: Vec<Job>,
    next: u64,
    tx: Sender<(u64, Result<Made>)>,
    rx: Receiver<(u64, Result<Made>)>,
}

impl Default for ParticleJobs {
    fn default() -> Self {
        let (tx, rx) = std::sync::mpsc::channel();
        ParticleJobs { jobs: Vec::new(), next: 1, tx, rx }
    }
}

impl Drop for ParticleJobs {
    fn drop(&mut self) {
        for j in &self.jobs {
            j.stop.store(true, Ordering::Relaxed);
        }
    }
}

impl ParticleJobs {
    fn job(&mut self, id: u64) -> Option<&mut Job> {
        self.jobs.iter_mut().find(|j| j.id == id)
    }

    #[allow(clippy::too_many_arguments)]
    fn add(&mut self, name: String, particles: u64, project: Option<String>, phase: Phase, total: i64, folder: Option<PathBuf>, listen: Option<Listen>, bake: Option<Bake>) -> &mut Job {
        let id = self.next;
        self.next += 1;
        while self.jobs.len() >= KEPT
            && let Some(old) = self.jobs.iter().position(|j| j.phase == Phase::Done)
        {
            self.jobs.remove(old);
        }
        self.jobs.push(Job {
            id,
            name,
            particles,
            state: "working",
            phase,
            done: Arc::new(AtomicI64::new(0)),
            total,
            error: String::new(),
            began: Instant::now(),
            took: None,
            stop: Arc::new(AtomicBool::new(false)),
            project,
            folder,
            listen,
            bake,
        });
        self.jobs.last_mut().expect("just pushed")
    }

    fn kind(j: &Job) -> &'static str {
        if j.listen.is_some() { "listen" } else { "bake" }
    }

    fn stage(j: &Job) -> &'static str {
        match (j.phase, j.listen.is_some()) {
            (Phase::Renders, _) => "rendering the sound",
            (Phase::Working, true) => "listening",
            (Phase::Working, false) => "baking",
            (Phase::Ingest, _) => "bringing it in",
            (Phase::Done, _) => "",
        }
    }

    /// Status's particles: the jobs not finished.
    pub(super) fn progress(&self) -> Vec<v1::ParticlesProgress> {
        self.jobs
            .iter()
            .filter(|j| j.phase != Phase::Done)
            .map(|j| v1::ParticlesProgress { job: j.id, kind: Self::kind(j).into(), name: j.name.clone(), done: j.done.load(Ordering::Relaxed), total: j.total, stage: Self::stage(j).into() })
            .collect()
    }

    /// GetParticlesJobs.
    pub(super) fn jobs_json(&self, job: u64) -> Result<Value> {
        let rows: Vec<Value> = self
            .jobs
            .iter()
            .rev()
            .filter(|j| job == 0 || j.id == job)
            .map(|j| {
                let mut row = json!({"job": j.id, "kind": Self::kind(j), "name": j.name, "particles": j.particles, "state": j.state, "stage": Self::stage(j), "done": j.done.load(Ordering::Relaxed),
                                     "total": j.total, "error": j.error, "seconds": j.took});
                if let Some(l) = &j.listen {
                    row["frames"] = json!(l.heard.map(|h| h.0));
                    row["beats"] = json!(l.heard.map(|h| h.1));
                }
                if let Some(b) = &j.bake {
                    for (k, v) in [("form", json!(b.form)), ("picture", json!(b.picture)), ("matte", json!(b.matte)), ("recipe", json!(b.recipe)), ("clip", json!(b.clip)), ("cut", json!(b.cut))] {
                        row[k] = v;
                    }
                }
                row
            })
            .collect();
        ensure!(job == 0 || !rows.is_empty(), tx!("no particle job {job}"));
        Ok(Value::Array(rows))
    }
}

// What the threads do.

/// The first sixteen hex digits of `text`'s SHA-256.
fn digest16(text: &str) -> String {
    Sha256::digest(text.as_bytes()).iter().take(8).map(|b| format!("{b:02x}")).collect()
}

/// A short clip's first frames as PNG files for a sprite, in this machine's data folder
/// (made once for a file as it is now): (their paths in order, the clip's frames a second).
fn sprite_frames(path: &Path, size: u32, most: u32) -> Result<(Vec<PathBuf>, f64)> {
    let meta = std::fs::metadata(path).with_context(|| tx!("reading {path}", path = path.display()))?;
    ensure!(meta.is_file(), tx!("{path} is not a file", path = path.display()));
    let changed = meta.modified().ok().and_then(|t| t.duration_since(std::time::UNIX_EPOCH).ok()).map_or(0, |d| d.as_nanos());
    let base = platform::paths::data_home().join("editbrain").join("sprites").join(digest16(&format!("{}:{changed}", path.display())));
    let listed = || -> Vec<PathBuf> {
        let mut found: Vec<PathBuf> = std::fs::read_dir(&base).into_iter().flatten().flatten().map(|e| e.path()).filter(|p| p.extension().is_some_and(|x| x == "png")).collect();
        found.sort();
        found
    };
    if listed().is_empty() {
        std::fs::create_dir_all(&base).with_context(|| tx!("making {base}", base = base.display()))?;
        let out = Command::new("ffmpeg")
            .args(["-hide_banner", "-loglevel", "error", "-y", "-i"])
            .arg(path)
            .args(["-frames:v", &most.to_string(), "-vf", &format!("scale={size}:-2,format=rgba")])
            .arg(base.join("f%03d.png"))
            .stdin(Stdio::null())
            .output()
            .context(tx!("starting ffmpeg"))?;
        if !out.status.success() || listed().is_empty() {
            let _ = std::fs::remove_dir_all(&base);
            bail!(match String::from_utf8_lossy(&out.stderr).trim().lines().last() { Some(last) => tx!("{path} has no picture to make a sprite of: {last}", path = path.display()), None => tx!("{path} has no picture to make a sprite of: ffmpeg made no frames", path = path.display()) });
        }
    }
    let said = Command::new("ffprobe").args(["-v", "error", "-select_streams", "v:0", "-show_entries", "stream=r_frame_rate", "-of", "csv=p=0"]).arg(path).stdin(Stdio::null()).output().context(tx!("starting ffprobe"))?;
    let said = String::from_utf8_lossy(&said.stdout).into_owned();
    // The rate can be said twice: the first line that is one.
    let fps = said.lines().find_map(|l| l.trim().split_once('/')).and_then(|(n, d)| Some(n.parse::<f64>().ok()? / d.trim_end_matches(',').parse::<f64>().ok().filter(|d| *d > 0.0).unwrap_or(1.0)));
    Ok((listed(), fps.filter(|f| *f > 0.0).unwrap_or(24.0)))
}

/// ffmpeg taking raw frames on its input, writing "<out>.part.mov".
fn encoder(out: &Path, pixels: &str, size: (u32, u32), rate: (i32, i32), codec: &[&str]) -> Result<Child> {
    Command::new("ffmpeg")
        .args(["-hide_banner", "-loglevel", "error", "-y", "-f", "rawvideo", "-pix_fmt", pixels, "-s", &format!("{}x{}", size.0, size.1), "-framerate", &format!("{}/{}", rate.0, rate.1), "-i", "pipe:0"])
        // BT.709 said: FFmpeg turns RGB into Y'CbCr by BT.601 unless told, and the engine reads it as 709.
        .args(["-vf", "scale=out_color_matrix=bt709:out_range=tv", "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709"])
        .args(codec)
        .args(["-f", "mov"])
        .arg(beside(out, ".part.mov"))
        .stdin(Stdio::piped())
        .stdout(Stdio::null())
        .stderr(Stdio::piped())
        .spawn()
        .context(tx!("starting ffmpeg"))
}

/// What a bake's thread is given.
struct BakeAsk {
    /// The document drawn (a tracked emitter's samples in it) and the one kept as the recipe.
    draw: Value,
    recipe: Value,
    /// The name asked for, and the baked clips' names it must not take.
    base: String,
    taken: HashSet<String>,
    folder: PathBuf,
    /// Whether the files stay in `folder`: the recipe is then written beside them.
    left: bool,
    form: &'static str,
    size: (u32, u32),
    rate: (i32, i32),
    frames: i64,
}

/// A particle document's frames drawn and handed to ffmpeg: ProRes 4444, straight color
/// with its alpha, or DNxHR HQ over black with its matte in a second file.
fn bake(ask: &BakeAsk, done: &AtomicI64, stop: &AtomicBool) -> Result<Made> {
    let (folder, (w, h)) = (&ask.folder, ask.size);
    std::fs::create_dir_all(folder).with_context(|| tx!("making {folder}", folder = folder.display()))?;
    // A name of its own: a clip brought in from an earlier bake keeps its media.
    let name = P::free_name(&ask.base, &|n| ask.taken.contains(n) || [".mov", " matte.mov", ".recipe.json"].iter().any(|end| folder.join(format!("{n}{end}")).exists()));
    let picture = folder.join(format!("{name}.mov"));
    let matte = (ask.form == "dnxhr").then(|| folder.join(format!("{name} matte.mov")));
    let dnx = ["-c:v", "dnxhd", "-profile:v", "dnxhr_hq", "-pix_fmt", "yuv422p"];
    let mut encoders: Vec<(&Path, Child)> = Vec::new();
    let started = (|| -> Result<()> {
        match &matte {
            None => encoders.push((&picture, encoder(&picture, "rgba", ask.size, ask.rate, &["-c:v", "prores_ks", "-profile:v", "4444", "-pix_fmt", "yuva444p10le", "-alpha_bits", "16", "-vendor", "apl0"])?)),
            Some(m) => {
                encoders.push((&picture, encoder(&picture, "rgb24", ask.size, ask.rate, &dnx)?));
                encoders.push((m, encoder(m, "gray", ask.size, ask.rate, &dnx)?));
            }
        }
        Ok(())
    })();
    let fps = ask.rate.0 as f64 / ask.rate.1.max(1) as f64;
    let drawn = started.and_then(|_| {
        let mut pipes: Vec<_> = encoders.iter_mut().map(|(_, e)| e.stdin.take().expect("piped")).collect();
        for k in 0..ask.frames {
            ensure!(!stop.load(Ordering::Relaxed), tx!("canceled"));
            let mut f = particles::render(&ask.draw, k, fps, w, h);
            let wrote = if matte.is_none() {
                crate::titles::straight(&mut f.rgba);
                pipes[0].write_all(&f.rgba)
            } else {
                let (rgb, alpha) = P::over_black(&f.rgba);
                pipes[0].write_all(&rgb).and_then(|_| pipes[1].write_all(&alpha))
            };
            if wrote.is_err() {
                break; // ffmpeg has stopped: it says why below
            }
            done.store(k + 1, Ordering::Relaxed);
        }
        Ok(())
    });
    let ended: Result<()> = match drawn {
        // Each waited for, whatever another said.
        Ok(()) => encoders
            .drain(..)
            .map(|(out, enc)| {
                let said = enc.wait_with_output()?;
                ensure!(said.status.success(), match String::from_utf8_lossy(&said.stderr).trim().lines().last() { Some(last) => tx!("ffmpeg: {last}"), None => tx!("ffmpeg: it stopped with an error") });
                std::fs::rename(beside(out, ".part.mov"), out).with_context(|| tx!("writing {file}", file = out.display()))
            })
            .collect::<Vec<Result<()>>>()
            .into_iter()
            .collect(),
        Err(e) => Err(e),
    };
    let ended = ended.and_then(|_| {
        if !ask.left {
            return Ok(None);
        }
        let file_of = |p: &Path| p.file_name().map(|n| n.to_string_lossy().into_owned()).unwrap_or_default();
        let recipe = folder.join(format!("{name}.recipe.json"));
        let said = P::recipe(&ask.recipe, ask.form, ask.size, ask.rate, ask.frames, &file_of(&picture), matte.as_deref().map(file_of).as_deref());
        write_text(&recipe, &serde_json::to_string_pretty(&said)?)?;
        Ok(Some(recipe))
    });
    match ended {
        Ok(recipe) => Ok(Made::Baked { name, picture, matte, recipe }),
        Err(e) => {
            for (_, mut enc) in encoders {
                let _ = enc.kill();
                let _ = enc.wait();
            }
            for out in [Some(&picture), matte.as_ref()].into_iter().flatten() {
                let _ = std::fs::remove_file(beside(out, ".part.mov"));
                let _ = std::fs::remove_file(out);
            }
            Err(e)
        }
    }
}

/// A particle clip's item in the record monitor's sequence.
pub(super) struct Found {
    pub(super) sequence: u64,
    pub(super) item: u64,
    pub(super) start: i64,
    pub(super) dur: i64,
    pub(super) source_in: i64,
    pub(super) clip: u64,
    pub(super) name: String,
    pub(super) doc: Value,
    /// A frame of the sequence, in flicks.
    pub(super) frame: i64,
}

impl Controller {
    pub(super) fn set_particles(&mut self, clip: u64, doc: &Value) -> Result<()> {
        self.sub(K::SetProperty(v1::SetProperty { target: clip, key: particles::PROP.into(), value_json: doc.to_string(), remove: false }))?;
        Ok(())
    }

    pub(super) fn particles_doc(&mut self, clip: u64) -> Result<Value> {
        let mut props = self.object_props(clip)?;
        ensure!(props[particles::PROP].is_object(), tx!("clip {clip} is not a particle clip"));
        Ok(props[particles::PROP].take())
    }

    /// The record monitor's sequence's size and rate, else 1920 x 1080 at 24.
    fn record_format(&self) -> ((u32, u32), (i32, i32)) {
        let record = if self.active == v1::MonitorRole::Record { self.session.as_ref() } else { self.parked.session.as_ref() };
        let size = record.map(|s| s.canvas).filter(|(w, h)| *w > 0 && *h > 0).unwrap_or((1920, 1080));
        let rate = record.map(|s| (s.rate.num as i32, s.rate.den as i32)).filter(|(n, d)| *n > 0 && *d > 0).unwrap_or((24, 1));
        (size, rate)
    }

    /// The particle clip's item `item` of the record monitor's sequence; 0: the topmost
    /// one under the record playhead.
    pub(super) fn particle_item(&mut self, item: u64) -> Result<Found> {
        let rec = self.monitor_of(v1::MonitorRole::Record);
        ensure!(rec.sequence != 0, tx!("load the sequence the particle clip is cut into in the record monitor"));
        let frame = rec.frame_flicks.max(1);
        let at = rec.frame * frame;
        let tl = if item == 0 { self.timeline_json(rec.sequence, at, at + 1, &[])? } else { self.timeline_json(rec.sequence, 0, 0, &[])? };
        let mut video: Vec<&Value> = tl["tracks"].as_array().into_iter().flatten().filter(|t| t["kind"].as_str().is_some_and(|k| k.eq_ignore_ascii_case("video"))).collect();
        video.sort_by_key(|t| std::cmp::Reverse(t["number"].as_u64().unwrap_or(0)));
        // (item, start, dur, source_in, clip), from the top track down
        let mut among: Vec<(u64, i64, i64, i64, u64)> = Vec::new();
        for it in video.iter().flat_map(|t| t["items"].as_array().into_iter().flatten()) {
            let (id, start, dur) = (it["id"].as_u64().unwrap_or(0), it["start"].as_i64().unwrap_or(0), it["dur"].as_i64().unwrap_or(0));
            let wanted = if item == 0 { start <= at && at < start + dur } else { id == item };
            if let (true, Some(clip)) = (wanted, it["source"]["Clip"]["clip"].as_u64()) {
                among.push((id, start, dur, it["source_in"].as_i64().unwrap_or(0), clip));
            }
        }
        for (id, start, dur, source_in, clip) in among {
            let mut props = self.object_props(clip)?;
            if props[particles::PROP].is_object() {
                let name = props["editbrain.name"].as_str().filter(|n| !n.is_empty()).unwrap_or("Particles").to_string();
                return Ok(Found { sequence: rec.sequence, item: id, start, dur, source_in, clip, name, doc: props[particles::PROP].take(), frame });
            }
        }
        if item == 0 {
            bail!(tx!("no particle clip under the record playhead"))
        }
        bail!(tx!("item {item} is no particle clip's in the record monitor's sequence"))
    }

    /// The names of the clips in the bin baked clips go in.
    fn baked_names(&mut self) -> Result<HashSet<String>> {
        let bins: Vec<Value> = serde_json::from_str(&self.editing.objects(&["editbrain.bin".into()], &[])?.json)?;
        let found = bins.iter().filter(|o| o["props"]["editbrain.name"] == P::BAKED_BIN).min_by_key(|o| (o["props"].get("editbrain.parent").is_some_and(|p| !p.is_null()), o["id"].as_u64())).and_then(|o| o["id"].as_u64());
        let Some(bin) = found else { return Ok(HashSet::new()) };
        // Read from the bin itself: a listing by kind can answer for one not read yet.
        let ids: Vec<u64> = self.object_props(bin)?[timeline::media_use::CONTENTS].as_array().into_iter().flatten().filter_map(Value::as_u64).collect();
        if ids.is_empty() {
            return Ok(HashSet::new());
        }
        let clips: Vec<Value> = serde_json::from_str(&self.editing.objects(&[], &ids)?.json)?;
        Ok(clips.iter().filter_map(|o| o["props"]["editbrain.name"].as_str().map(str::to_owned)).collect())
    }

    /// MakeParticles.
    pub(super) fn make_particles(&mut self, x: &v1::MakeParticles) -> Result<(u64, String)> {
        ensure!(self.editing.uid().is_some(), tx!("no project is open"));
        ensure!(x.seconds >= 0.0 && x.seconds.is_finite() && x.seconds <= 3600.0, tx!("a particle clip is up to an hour long"));
        ensure!((x.rate_num == 0) == (x.rate_den == 0) && x.rate_num >= 0 && x.rate_den >= 0, tx!("a rate is rate_num over rate_den, or neither"));
        let look = if x.look.is_empty() { "snow" } else { x.look.as_str() };
        let seconds = if x.seconds > 0.0 { x.seconds } else { 10.0 };
        let rate = if x.rate_num > 0 { (x.rate_num, x.rate_den) } else { self.record_format().1 };
        let (frames, length) = whole_frames(seconds, (rate.0 as i64, rate.1 as i64))?;
        let doc = P::look_doc(look, frames, 1, &looks_folder())?;
        let name = match x.name.trim() {
            "" => P::title(look).unwrap_or_else(|| "Particles".into()),
            n => n.to_string(),
        };
        if x.bin != 0 {
            ensure!(self.object_props(x.bin)?.is_object(), tx!("no bin {bin}", bin = x.bin));
        }
        let label = tx!("New particles {name}").shown();
        let cut = x.cut_in && self.monitor_of(v1::MonitorRole::Record).sequence != 0 && !self.record_moving();
        let bin = x.bin;
        let clip = self.one_step(&label, |s| {
            let props = json!({particles::PROP: doc});
            let (clip, _) = s.sub(K::AddTitle(v1::AddTitle { name: name.clone(), title_json: json!({"text": ""}).to_string(), length, rate_num: rate.0 as i64, rate_den: rate.1 as i64, props_json: props.to_string(), label: label.clone(), ..Default::default() }))?;
            if bin != 0 {
                let mut contents = s.object_props(bin)?[timeline::media_use::CONTENTS].as_array().cloned().unwrap_or_default();
                contents.push(clip.into());
                s.sub(K::SetProperty(v1::SetProperty { target: bin, key: timeline::media_use::CONTENTS.into(), value_json: Value::Array(contents).to_string(), remove: false }))?;
            }
            if cut {
                s.cut_title_in(&v1::CutTitleIn { clip })?;
            }
            Ok(clip)
        })?;
        Ok((clip, json!({"clip": clip, "name": name, "cut": cut}).to_string()))
    }

    /// SetParticlesLook.
    pub(super) fn set_particles_look(&mut self, x: &v1::SetParticlesLook) -> Result<(u64, String)> {
        let doc = self.particles_doc(x.clip)?;
        let new = P::look_doc(&x.look, doc["frames"].as_i64().unwrap_or(P::FRAMES), doc["seed"].as_i64().unwrap_or(1), &looks_folder())?;
        let doc = P::with_look(&doc, new);
        self.set_particles(x.clip, &doc)?;
        Ok((0, doc.to_string()))
    }

    /// SetParticlesSprite started: what its thread will hand back (the sprite's settings
    /// and those to take out), and what the loop does then.
    pub(super) fn start_particles(&mut self, kind: &K) -> Result<(Receiver<Result<Value>>, Then)> {
        let K::SetParticlesSprite(x) = kind else { bail!(tx!("not a command of this kind")) };
        ensure!(self.editing.uid().is_some(), tx!("no project is open"));
        ensure!(!self.editing.in_transaction() && !self.editing.sees_preview(), tx!("not inside a transaction or a preview: it is answered once its thread has made the sprite's pictures"));
        self.editing.ensure_named(&format!("{:?}", [x.clip]), false)?;
        self.particles_doc(x.clip)?;
        let (clip, project, path) = (x.clip, self.editing.uid(), PathBuf::from(&x.path));
        let (size, most) = (if x.size > 0 { x.size.min(1024) } else { SPRITE_SIZE }, if x.frames > 0 { x.frames.min(999) } else { SPRITE_FRAMES });
        let rx = match x.kind.as_str() {
            "dot" => aside("particle sprite", || Ok(json!({"sprite": null, "drop": []})))?,
            k if particles::sprites::BUILT_IN.contains(&k) => {
                let k = k.to_string();
                aside("particle sprite", move || Ok(json!({"sprite": {"kind": k}, "drop": ["frames", "src"]})))?
            }
            "file" => {
                ensure!(!x.path.is_empty(), tx!("name a picture (a PNG with alpha)"));
                aside("particle sprite", move || {
                    ensure!(path.is_file(), tx!("{path} is not a file", path = path.display()));
                    Ok(json!({"sprite": {"kind": "file", "src": path}, "drop": ["frames"]}))
                })?
            }
            "clip" => {
                ensure!(!x.path.is_empty(), tx!("name a short clip's file"));
                aside("particle sprite", move || {
                    let (frames, fps) = sprite_frames(&path, size, most)?;
                    Ok(json!({"sprite": {"kind": "file", "frames": frames, "fps": fps, "from": path}, "drop": []}))
                })?
            }
            k => bail!(tx!("no sprite {k:?}: dot, {sprites}, file or clip", sprites = particles::sprites::BUILT_IN.join(", "))),
        };
        Ok((
            rx,
            Box::new(move |s: &mut Controller, out: Value| {
                ensure!(project == s.editing.uid(), tx!("another project is open"));
                let mut doc = s.particles_doc(clip)?;
                let drop: Vec<&str> = out["drop"].as_array().into_iter().flatten().filter_map(Value::as_str).collect();
                P::with_sprite(&mut doc, Some(out["sprite"].clone()).filter(Value::is_object), &drop);
                s.set_particles(clip, &doc)?;
                Ok((0, doc.to_string()))
            }),
        ))
    }

    /// GetParticlesLooks.
    pub(super) fn particles_looks(&mut self, q: &v1::GetParticlesLooks) -> Result<Value> {
        let folder = looks_folder();
        let doc = if q.name.is_empty() { Value::Null } else { P::look_doc(&q.name, if q.frames > 0 { q.frames } else { P::FRAMES }, if q.seed != 0 { q.seed } else { 1 }, &folder)? };
        Ok(json!({"looks": P::list(&folder), "folder": folder, "doc": doc}))
    }

    /// SaveParticlesLook.
    pub(super) fn save_particles_look(&mut self, x: &v1::SaveParticlesLook) -> Result<(u64, String)> {
        let doc: Value = if x.doc_json.trim().is_empty() { self.particles_doc(x.clip)? } else { serde_json::from_str(&x.doc_json).context(tx!("doc_json must be JSON"))? };
        ensure!(doc.is_object(), tx!("a particle document is a JSON object"));
        let name = ingest::names::file_name(x.name.trim(), "My look");
        let path = looks_folder().join(format!("{name}.json"));
        write_text(&path, &serde_json::to_string_pretty(&P::as_look(&doc, &name))?)?;
        Ok((0, json!({"name": format!("{}{name}", P::MINE), "title": name, "path": path}).to_string()))
    }

    /// RemoveParticlesLook.
    pub(super) fn remove_particles_look(&mut self, x: &v1::RemoveParticlesLook) -> Result<(u64, String)> {
        let name = x.name.strip_prefix(P::MINE).ok_or_else(|| anyhow!(tx!("{name:?} is a built-in look: only a saved one (\"mine:<name>\") is removed", name = x.name)))?;
        ensure!(!name.is_empty() && ingest::names::check(name).is_none(), tx!("no saved look {name:?}", name = x.name));
        let path = looks_folder().join(format!("{name}.json"));
        ensure!(path.is_file(), tx!("no saved look {name:?}", name = x.name));
        std::fs::remove_file(&path).with_context(|| tx!("removing {path}", path = path.display()))?;
        Ok((0, json!({"removed": x.name}).to_string()))
    }

    /// ListenParticles.
    pub(super) fn listen_particles(&mut self, x: &v1::ListenParticles) -> Result<(u64, String)> {
        ensure!(self.editing.uid().is_some(), tx!("no project is open"));
        let source = match x.source.as_str() {
            "" | "heard" => "heard",
            "all" => "all",
            s => bail!(tx!("source is \"heard\" or \"all\", not {s:?}")),
        };
        let found = self.particle_item(x.item)?;
        let frames_of = |t: i64| (t as f64 / found.frame as f64).round() as i64;
        let (first, n, source_in) = (frames_of(found.start), frames_of(found.dur), frames_of(found.source_in).max(0));
        ensure!(n > 0, tx!("the particle clip's item is shorter than a frame"));
        let (_, rate) = self.record_format();
        let folder = shared::cache_root().join("particles").join(hex(12));
        std::fs::create_dir_all(&folder).with_context(|| tx!("making {folder}", folder = folder.display()))?;
        let wav = folder.join("under.wav");
        // A working file, not a delivery: its voices are not asked about.
        let queued = self.queue_render(&v1::Render { sequence: found.sequence, from: first, to: first + n, preset: "WAV stereo".into(), path: wav.display().to_string(), as_heard: source == "heard", unagreed_voices: "go".into(), ..Default::default() });
        let render = match queued {
            Ok(id) => id,
            Err(e) => {
                let _ = std::fs::remove_dir_all(&folder);
                return Err(e.context(tx!("the sound couldn't be rendered")));
            }
        };
        let listen = Listen { render, wav, source, fps: rate.0 as f64 / rate.1 as f64, frames: n as usize, source_in: source_in as usize, rows: None, heard: None };
        let project = self.editing.uid();
        let id = self.particle_jobs.add(found.name, found.clip, project, Phase::Renders, 0, Some(folder), Some(listen), None).id;
        Ok((0, json!({"job": id}).to_string()))
    }

    /// BakeParticles.
    pub(super) fn bake_particles(&mut self, x: &v1::BakeParticles) -> Result<(u64, String)> {
        ensure!(self.editing.uid().is_some(), tx!("no project is open"));
        let found = self.particle_item(x.item)?;
        let form = match x.form.as_str() {
            "" => {
                let choices: Vec<Value> = P::FORMS.iter().map(|(k, t)| json!([k, t])).collect();
                return Ok((0, json!({"ask": "form", "text": "Bake the particles to media as:", "choices": choices}).to_string()));
            }
            "prores" => "prores",
            "dnxhr" => "dnxhr",
            f => bail!(tx!("form is \"prores\" or \"dnxhr\", not {f:?}")),
        };
        ensure!(!x.cut_in || form == "prores", tx!("only a ProRes bake has its alpha to be cut in with"));
        // What is drawn: a tracked emitter's samples as they are now put in.
        let mut draw = found.doc.clone();
        let track = draw.pointer("/emitter/track").and_then(Value::as_u64).unwrap_or(0);
        if track != 0 {
            let p = self.editing.model()?;
            draw["emitter"]["samples"] = p.annotations.get(&track).and_then(|a| a.props.get(timeline::tracks::SAMPLES)).and_then(|v| serde_json::to_value(v).ok()).unwrap_or(json!([]));
        }
        let (size, rate) = self.record_format();
        let frames = found.doc["frames"].as_i64().filter(|n| *n > 0).unwrap_or(P::FRAMES);
        let base = ingest::names::file_stem(&format!("{} baked", found.name), "Particles baked");
        let taken = self.baked_names()?;
        // ProRes is for editbrain: made in a working folder, in the library after. What
        // is for another editor is left in the folder named, else the output folder.
        let (folder, working) = match (x.folder.is_empty(), form) {
            (false, _) => (PathBuf::from(&x.folder), None),
            (true, "dnxhr") => (self.output_folder(), None),
            (true, _) => {
                let f = shared::cache_root().join("bakes").join(hex(12));
                (f.clone(), Some(f))
            }
        };
        let ask = BakeAsk { draw, recipe: found.doc.clone(), base: base.clone(), taken, folder, left: working.is_none(), form, size, rate, frames };
        let bake_ = Bake { form, doc: found.doc, sequence: found.sequence, item: found.item, cut_in: x.cut_in, picture: None, matte: None, recipe: None, clip: None, cut: String::new(), ingest: None, matte_ingest: None, matte_error: None };
        let project = self.editing.uid();
        let tx = self.particle_jobs.tx.clone();
        let job = self.particle_jobs.add(base.clone(), found.clip, project, Phase::Working, frames, working, None, Some(bake_));
        let (id, done, stop, back) = (job.id, job.done.clone(), job.stop.clone(), tx.clone());
        let started = std::thread::Builder::new().name("bake particles".into()).spawn(move || {
            let _ = tx.send((id, bake(&ask, &done, &stop)));
        });
        if let Err(e) = started {
            let _ = back.send((id, Err(e.into())));
        }
        Ok((0, json!({"job": id, "name": base}).to_string()))
    }

    /// CancelParticlesJob.
    pub(super) fn cancel_particles_job(&mut self, x: &v1::CancelParticlesJob) -> Result<(u64, String)> {
        let mut told = 0;
        for j in self.particle_jobs.jobs.iter().filter(|j| (x.job == 0 || j.id == x.job) && matches!(j.phase, Phase::Renders | Phase::Working)) {
            j.stop.store(true, Ordering::Relaxed);
            told += 1;
        }
        ensure!(x.job == 0 || told > 0 || self.particle_jobs.jobs.iter().any(|j| j.id == x.job), tx!("no particle job {job}", job = x.job));
        Ok((0, json!({"cancelled": told}).to_string()))
    }

    fn particles_end(&mut self, id: u64, error: Option<String>) {
        let Some(j) = self.particle_jobs.job(id) else { return };
        (j.state, j.phase, j.took) = (if error.is_some() { "failed" } else { "done" }, Phase::Done, Some(j.began.elapsed().as_secs_f64()));
        j.error = error.unwrap_or_default();
        if let Some(folder) = j.folder.take() {
            let _ = std::fs::remove_dir_all(folder);
        }
    }

    /// A bake written: its files ingested into the Baked bin.
    fn bake_in(&mut self, id: u64) -> Result<()> {
        let Some(j) = self.particle_jobs.job(id) else { return Ok(()) };
        ensure!(j.project == self.editing.uid(), tx!("another project is open"));
        let b = j.bake.as_ref().ok_or_else(|| anyhow!(tx!("not a bake")))?;
        let paths: Vec<String> = [b.picture.as_ref(), b.matte.as_ref()].into_iter().flatten().map(|p| p.display().to_string()).collect();
        let (_, reply) = self.sub(K::Ingest(v1::Ingest { paths, bin: P::BAKED_BIN.into(), ..Default::default() }))?;
        let jobs: Value = serde_json::from_str(&reply)?;
        // The picture's job first (the clip the recipe goes on), then its matte's.
        let mut waits = Vec::new();
        for row in jobs.as_array().into_iter().flatten() {
            let (library, n) = (row["library"].as_str().unwrap_or_default().to_string(), row["job"].as_i64().unwrap_or(0));
            ensure!(!matches!(row["state"].as_str(), Some("rejected" | "failed")), tx!("it didn't come into the library: {state}: {note}", state = row["state"].as_str().unwrap_or(""), note = row["note"].as_str().unwrap_or_default()));
            self.dialogue.token += 1;
            let token = self.dialogue.token;
            match self.into_bins.iter_mut().rev().find(|b| b.made.is_none() && b.ingest.as_ref().is_some_and(|(l, j)| *l == library && *j == n)) {
                Some(b) => b.made = Some(token),
                None => bail!("it didn't come into the library: its ingest was not queued"),  // not text
            }
            waits.push(((library, n), token));
        }
        ensure!(!waits.is_empty(), "it didn't come into the library: its ingest was not queued");  // not text
        if let Some(j) = self.particle_jobs.job(id) {
            j.phase = Phase::Ingest;
            if let Some(b) = j.bake.as_mut() {
                b.matte_ingest = waits.get(1).cloned();
                b.ingest = Some(waits.swap_remove(0));
            }
        }
        Ok(())
    }

    /// A baked clip in its bin: its recipe put on it and, when asked, the clip
    /// overwritten into the cut in the particle clip's place, one undo step. What the
    /// cut did.
    fn baked_in(&mut self, id: u64, clip: u64) -> Result<String> {
        let Some(j) = self.particle_jobs.job(id) else { return Ok(String::new()) };
        ensure!(j.project == self.editing.uid(), tx!("another project is open"));
        let from = j.particles;
        let b = j.bake.as_mut().ok_or_else(|| anyhow!(tx!("not a bake")))?;
        b.clip = Some(clip);
        let (doc, sequence, item, cut_in) = (b.doc.clone(), b.sequence, b.item, b.cut_in);
        self.one_step(&text::tr(tx_later!("Bake to media")), |s| {
            for (key, value) in [(P::RECIPE_PROP, &doc), (P::FROM_PROP, &json!(from))] {
                s.sub(K::SetProperty(v1::SetProperty { target: clip, key: key.into(), value_json: value.to_string(), remove: false }))?;
            }
            if !cut_in {
                return Ok(String::new());
            }
            // The particle clip may have been cut out of the sequence while it baked.
            let tl = s.timeline_json(sequence, 0, 0, &[])?;
            let place = tl["tracks"].as_array().into_iter().flatten().find_map(|t| t["items"].as_array().into_iter().flatten().find(|x| x["id"].as_u64() == Some(item)).map(|x| (t["id"].as_u64().unwrap_or(0), x)));
            let Some((track, it)) = place else { return Ok("not cut in: the particle clip is no longer in the sequence".into()) };
            let edit = json!({"kind": "overwrite", "sequence": sequence, "clip": clip, "tracks": ["V1"], "source_in": it["source_in"], "dur": it["dur"], "at": it["start"], "patch": {"V1": track}, "precision": null,
                              "props": {}, "unpatched": null});
            let (_, placed) = s.sub(K::EditSource(v1::EditSource { edit_json: edit.to_string(), label: String::new(), rules: Some(v1::EditRules::default()) }))?;
            if doc["blend"].as_str().unwrap_or("add") != "over" {
                // Glowing: added to the picture under it, as the particle clip was.
                let placed: Value = serde_json::from_str(&placed)?;
                let new = placed["source"]["placed"][0]["item"].as_u64().ok_or_else(|| anyhow!(tx!("the baked clip was not placed")))?;
                s.sub(K::SetCompositing(v1::SetCompositing { targets: vec![new], compositing_json: json!({"blend": "Add"}).to_string(), ..Default::default() }))?;
            }
            Ok("in the cut".into())
        })
    }

    /// What a listen heard kept on its clip, as the clip's document is now.
    fn keep_heard(&mut self, id: u64) -> Result<()> {
        let Some(j) = self.particle_jobs.job(id) else { return Ok(()) };
        ensure!(j.project == self.editing.uid(), tx!("another project is open"));
        let clip = j.particles;
        let l = j.listen.as_mut().ok_or_else(|| anyhow!(tx!("not a listen")))?;
        let (rows, source, source_in) = (l.rows.take().unwrap_or_default(), l.source, l.source_in);
        let mut doc = self.particles_doc(clip)?;
        P::with_sound(&mut doc, source, source_in, rows);
        self.set_particles(clip, &doc)?;
        if let Some(l) = self.particle_jobs.job(id).and_then(|j| j.listen.as_mut()) {
            l.heard = Some(P::heard(&doc));
        }
        Ok(())
    }

    /// Particle jobs, each turn of the loop: a listen whose sound is rendered read on its
    /// thread, what it heard kept on its clip; a bake written brought into its bin, its
    /// recipe put on its clip and the clip cut in when asked; working folders removed.
    pub(super) fn follow_particles(&mut self) {
        if self.particle_jobs.jobs.iter().all(|j| j.phase == Phase::Done) {
            return;
        }
        while let Ok((id, r)) = self.particle_jobs.rx.try_recv() {
            let stopped = self.particle_jobs.job(id).is_some_and(|j| j.stop.load(Ordering::Relaxed));
            match r {
                Err(e) => self.particles_end(id, Some(format!("{e:#}"))),
                Ok(Made::Heard(_)) if stopped => self.particles_end(id, Some("canceled".into())),
                Ok(Made::Heard(rows)) => {
                    if let Some(l) = self.particle_jobs.job(id).and_then(|j| j.listen.as_mut()) {
                        l.rows = Some(rows);
                    }
                }
                Ok(Made::Baked { name, picture, matte, recipe }) => {
                    if let Some(j) = self.particle_jobs.job(id) {
                        j.name = name;
                        if let Some(b) = j.bake.as_mut() {
                            (b.picture, b.matte, b.recipe) = (Some(picture), matte, recipe);
                        }
                    }
                    if let Err(e) = self.bake_in(id) {
                        self.particles_end(id, Some(format!("{e:#}")));
                    }
                }
            }
        }
        // Listens whose sound is rendered: read on a thread of their own.
        let waiting: Vec<(u64, u64, bool)> = self.particle_jobs.jobs.iter().filter(|j| j.phase == Phase::Renders).filter_map(|j| j.listen.as_ref().map(|l| (j.id, l.render, j.stop.load(Ordering::Relaxed)))).collect();
        if !waiting.is_empty() {
            let renders = self.renderer.jobs();
            for (id, render, stopped) in waiting {
                let row = renders.iter().find(|r| r.id == render);
                match row {
                    Some(r) if stopped => {
                        if !r.finished() {
                            let _ = self.renderer.cancel(render);
                        }
                        self.particles_end(id, Some("canceled".into()));
                    }
                    None => self.particles_end(id, Some("the sound couldn't be rendered: its render was cleared".into())),
                    Some(r) if matches!(r.state, "failed" | "cancelled") => self.particles_end(id, Some(format!("the sound couldn't be rendered: {}", if r.note.is_empty() { r.state } else { &r.note }))),
                    Some(r) if r.state == "done" => {
                        let Some(j) = self.particle_jobs.job(id) else { continue };
                        j.phase = Phase::Working;
                        let l = j.listen.as_ref().expect("a listen");
                        let (wav, fps, frames, tx) = (l.wav.clone(), l.fps, l.frames, self.particle_jobs.tx.clone());
                        let back = tx.clone();
                        let started = std::thread::Builder::new().name("listen for particles".into()).spawn(move || {
                            let heard = std::fs::read(&wav).with_context(|| tx!("reading {wav}", wav = wav.display())).and_then(|bytes| crate::particle_sound::read_wav(&bytes)).map(|(x, rate)| crate::particle_sound::analyse(&x, rate, fps, Some(frames)));
                            let _ = tx.send((id, heard.map(Made::Heard)));
                        });
                        if let Err(e) = started {
                            let _ = back.send((id, Err(e.into())));
                        }
                    }
                    Some(_) => {}
                }
            }
        }
        // The edits: undo steps of their own, made outside anyone's transaction.
        if self.editing.in_transaction() || self.editing.in_preview() {
            return;
        }
        let heard: Vec<u64> = self.particle_jobs.jobs.iter().filter(|j| j.phase == Phase::Working && j.listen.as_ref().is_some_and(|l| l.rows.is_some())).map(|j| j.id).collect();
        for id in heard {
            let kept = self.keep_heard(id);
            self.particles_end(id, kept.err().map(|e| format!("{e:#}")));
        }
        if !self.particle_jobs.jobs.iter().any(|j| j.phase == Phase::Ingest) {
            return;
        }
        let ingests = self.ingester.jobs();
        // (job, its matte's, the ingest, the token its clip comes by)
        let mut coming: Vec<(u64, bool, (String, i64), u64)> = Vec::new();
        for (j, b) in self.particle_jobs.jobs.iter().filter(|j| j.phase == Phase::Ingest).filter_map(|j| j.bake.as_ref().map(|b| (j, b))) {
            coming.extend(b.ingest.clone().filter(|_| b.clip.is_none()).map(|(i, t)| (j.id, false, i, t)));
            coming.extend(b.matte_ingest.clone().map(|(i, t)| (j.id, true, i, t)));
        }
        for (id, matte, ingest, token) in coming {
            if self.particle_jobs.job(id).is_none_or(|j| j.phase != Phase::Ingest) {
                continue;
            }
            let r = match self.dialogue.brought.remove(&token) {
                Some(r) => Some(r),
                None => match ingests.iter().find(|i| i.library == ingest.0 && i.job == ingest.1) {
                    Some(i) if i.moved_to.is_some() => {
                        if let Some(b) = self.particle_jobs.job(id).and_then(|j| j.bake.as_mut()) {
                            *(if matte { &mut b.matte_ingest } else { &mut b.ingest }) = Some((i.moved_to.clone().expect("some"), token));
                        }
                        None
                    }
                    Some(i) if matches!(i.state.as_str(), "queued" | "running" | "full" | "done") => None,
                    Some(i) => Some(Err(format!("{}: {}", i.state, i.note))),
                    None => Some(Err("its ingest was cleared".into())),
                },
            };
            match (r, matte) {
                (None, _) => {}
                (Some(Err(e)), false) => self.particles_end(id, Some(format!("it didn't come into the library: {e}"))),
                (Some(Ok(clip)), false) => match self.baked_in(id, clip) {
                    Ok(cut) => {
                        if let Some(b) = self.particle_jobs.job(id).and_then(|j| j.bake.as_mut()) {
                            b.cut = cut;
                        }
                    }
                    Err(e) => self.particles_end(id, Some(format!("in the bin {}, its recipe not kept: {e:#}", P::BAKED_BIN))),
                },
                (Some(r), true) => {
                    if let Some(b) = self.particle_jobs.job(id).and_then(|j| j.bake.as_mut()) {
                        (b.matte_ingest, b.matte_error) = (None, r.err());
                    }
                }
            }
        }
        // Done once its picture's clip has its recipe and its matte is in too.
        let ended: Vec<(u64, Option<String>)> =
            self.particle_jobs.jobs.iter().filter(|j| j.phase == Phase::Ingest).filter_map(|j| j.bake.as_ref().filter(|b| b.clip.is_some() && b.matte_ingest.is_none()).map(|b| (j.id, b.matte_error.clone()))).collect();
        for (id, matte_error) in ended {
            self.particles_end(id, matte_error.map(|e| format!("its matte didn't come into the library: {e}")));
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_particle_clip_is_whole_frames_of_its_rate() {
        let sec = timeline::time::FLICKS_PER_SECOND;
        // Three seconds in a 24 fps cut: 72 frames, three seconds long.
        assert_eq!(whole_frames(3.0, (24, 1)).unwrap(), (72, 3 * sec));
        // At 23.976 the nearest whole frames, as long as those frames are.
        assert_eq!(whole_frames(3.0, (24000, 1001)).unwrap(), (72, 72 * sec * 1001 / 24000));
        assert_eq!(whole_frames(2.0, (30, 1)).unwrap(), (60, 2 * sec));
        assert_eq!(whole_frames(0.001, (24, 1)).unwrap().0, 1);
    }
}
