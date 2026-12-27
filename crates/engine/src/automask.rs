//! Automatic masking (docs/compositing-audio-spec.md, step 6): a matte of an object made
//! by a model (SAM 2.1, python/segment_worker.py in its own venv) from the editor's
//! clicks and followed through the shot, an `auto` source of an item's matte stack; and a
//! rendered matte (`media`), what Freeze makes of one so it plays without the model.
//!
//! What a source has besides its stack settings is kept beside the stack, in the item's
//! `PICTURES` property ({"<source id>": Entry}), so the stack stays as it was:
//!
//! - its prompts: the clicks on each frame (the file's frames, as a tracker's track's are,
//!   so a trim keeps them), each [x, y, 1 in or 0 out] in shares of the picture;
//! - its runs: each propagation (StartPass with kind "segment"), the frames it covered and
//!   the folder its mattes are in;
//! - its refinement: grow (or, below 0, shrink) and soften in the picture's own pixels,
//!   gamma, and steady (0 to 100: each frame blended with its neighbors, theirs weighing
//!   less the further they are);
//! - a rendered matte's file, its first frame (the file's frame its frame 0 is) and its
//!   frames.
//!
//! The mattes are gray PNGs, a file a frame, in the `mattes` folder of the library that
//! holds the clip's media (so they go where the footage goes, and no clean-up takes
//! them: they are the project's work, not a cache), a folder a prompt (its quick look,
//! SegmentAt) and a folder a run, each named by what made it (the clip, the clicks, the
//! frames, the model): so undo finds the old ones again, the same run asked for twice
//! finds the frames already made, and a later run over the same frames leaves the earlier
//! one's as they were. At a frame the newest prompt or run that has a matte there wins.
//! Frozen, the frames go into one FFV1 gray file in `mattes/frozen`.
//!
//! Playback asks `Lookup::recipe_at` for each frame (playback::FollowAt): the frame's
//! matte (and its neighbors', steadied) and its refinement, as a recipe of
//! media::matte::images, made into the picture only when it is drawn. A frame with no
//! matte made yet takes no part in the stack. Under the project's AI policy "none" an
//! automatic mask plays nothing (a frozen one plays) and every command that would run the
//! model is refused.

use text::tx;
use std::collections::{BTreeMap, HashMap, HashSet};
use std::io::{BufRead, BufReader, Write};
use std::path::{Path, PathBuf};
use std::process::{Child, ChildStdin, Command, Stdio};
use std::sync::mpsc::{Receiver, channel};
use std::sync::{Arc, Mutex};
use std::time::Instant;

use anyhow::{Context, Result, anyhow, bail, ensure};
use media::matte::images::{self, Frame, Grey, Recipe};
use serde::{Deserialize, Serialize};
use serde_json::{Value as Json, json};

/// The item property its entries are kept in.
pub const PICTURES: &str = "editbrain.matte_pictures";
/// The models, smallest first.
pub const MODELS: [&str; 2] = ["small", "base_plus"];
/// Refinement settings: name, lowest, highest.
pub const SETTINGS: [(&str, f64, f64); 4] = [("grow", -50.0, 50.0), ("soften", 0.0, 50.0), ("gamma", 0.1, 10.0), ("steady", 0.0, 100.0)];
/// Frames a second each model goes at here before one has been timed (an RTX 2080 Ti, half
/// floats: small about 14 with its start).
const FPS_GUESS: [f64; 2] = [12.0, 6.0];
/// A quick-look worker with nothing to do stops after this long.
const IDLE_SECS: u64 = 180;

/// The clicks on one frame.
#[derive(Clone, Debug, Default, PartialEq, Serialize, Deserialize)]
pub struct Prompt {
    pub frame: i64,
    pub clicks: Vec<[f64; 3]>,
    /// Its place among the source's prompts and runs (the newer wins).
    pub n: u64,
    #[serde(default)]
    pub model: String,
}

/// One propagation's frames.
#[derive(Clone, Debug, Default, PartialEq, Serialize, Deserialize)]
pub struct Run {
    pub from: i64,
    pub to: i64,
    pub seed: i64,
    pub dir: String,
    pub n: u64,
    #[serde(default)]
    pub model: String,
}

/// What an `auto` or `media` source keeps beside the stack.
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
#[serde(default)]
pub struct Entry {
    pub prompts: Vec<Prompt>,
    pub runs: Vec<Run>,
    pub next: u64,
    pub grow: f64,
    pub soften: f64,
    pub gamma: f64,
    pub steady: f64,
    #[serde(skip_serializing_if = "String::is_empty")]
    pub file: String,
    pub first: i64,
    pub frames: i64,
    pub width: u32,
    pub height: u32,
}

impl Default for Entry {
    fn default() -> Entry {
        Entry { prompts: Vec::new(), runs: Vec::new(), next: 1, grow: 0.0, soften: 0.0, gamma: 1.0, steady: 0.0, file: String::new(), first: 0, frames: 0, width: 0, height: 0 }
    }
}

impl Entry {
    /// Its refinement settings changed by `fields` (only SETTINGS' names; others left).
    pub fn set(&mut self, fields: &serde_json::Map<String, Json>) -> Result<()> {
        for (k, lo, hi) in SETTINGS {
            let Some(v) = fields.get(k) else { continue };
            let x = v.as_f64().ok_or_else(|| anyhow!(tx!("{k} is a number")))?;
            ensure!((lo..=hi).contains(&x), tx!("{k} is {lo} to {hi}, not {x}"));
            match k {
                "grow" => self.grow = x,
                "soften" => self.soften = x,
                "gamma" => self.gamma = x,
                _ => self.steady = x,
            }
        }
        Ok(())
    }

    /// The prompt on frame `f`, if any.
    pub fn prompt(&self, f: i64) -> Option<&Prompt> {
        self.prompts.iter().find(|p| p.frame == f)
    }

    /// The prompt frames just before and after `f` (None: none that way).
    pub fn around(&self, f: i64) -> (Option<i64>, Option<i64>) {
        let before = self.prompts.iter().map(|p| p.frame).filter(|x| *x < f).max();
        let after = self.prompts.iter().map(|p| p.frame).filter(|x| *x > f).min();
        (before, after)
    }
}

pub type Entries = BTreeMap<u32, Entry>;

/// An item's entries (none without).
pub fn of(props: &timeline::Props) -> Entries {
    let Some(v) = props.get(PICTURES).and_then(|v| serde_json::to_value(v).ok()) else { return Entries::new() };
    let Some(m) = v.as_object() else { return Entries::new() };
    m.iter().filter_map(|(k, v)| Some((k.parse().ok()?, serde_json::from_value(v.clone()).ok()?))).collect()
}

/// The property to keep (None: no entries).
pub fn to_value(e: &Entries) -> Option<timeline::Value> {
    if e.is_empty() {
        return None;
    }
    let m: serde_json::Map<String, Json> = e.iter().map(|(k, v)| (k.to_string(), serde_json::to_value(v).unwrap_or(Json::Null))).collect();
    serde_json::from_value(Json::Object(m)).ok()
}

/// The open project's AI level allows the model ("local" or "services").
pub fn allowed() -> Result<()> {
    if crate::ai_policy::level_now() == "none" {
        bail!(tx!("this production has no AI: automatic masks are off (Project ▸ AI in this production). Frozen ones still play"));
    }
    Ok(())
}

/// A model's name checked ("" the small one).
pub fn model(m: &str) -> Result<&'static str> {
    if m.is_empty() {
        return Ok(MODELS[0]);
    }
    MODELS.iter().find(|x| **x == m).copied().ok_or_else(|| anyhow!(tx!("the model is small or base_plus, not {m:?}")))
}

// ---------------------------------------------------------------------------------
// Where the mattes are: the `mattes` folder of the library holding the clip's media,
// beside its media, proxies and thumbnails. Kept as long as the library is: no clean-up
// takes them (they are the project's work, needed later, not a cache).

/// The folder in a library that mattes are kept in.
pub const MATTES: &str = "mattes";

/// The mattes folder of the library media key `key` ("<library>#<media>") is in.
pub fn root_of_key(key: &str) -> Option<PathBuf> {
    let (lib, _) = key.rsplit_once('#')?;
    crate::libraries::dir(lib).ok().map(|d| d.join(MATTES))
}

fn hash(s: &str) -> String {
    blake3::hash(s.as_bytes()).to_hex()[..20].to_string()
}

fn clicks_text(c: &[[f64; 3]]) -> String {
    c.iter().map(|k| format!("{:.6},{:.6},{}", k[0], k[1], k[2] as i64)).collect::<Vec<_>>().join(";")
}

/// A prompt's quick look's folder.
pub fn prompt_dir(clip: u64, p: &Prompt) -> String {
    format!("p{clip}-{}", hash(&format!("seg1|{clip}|{}|{}|{}", p.frame, clicks_text(&p.clicks), p.model)))
}

/// A run's folder: the clip, the prompts it is told, where it goes from, its frames, the model.
pub fn run_dir(clip: u64, prompts: &[Prompt], seed: i64, from: i64, to: i64, model: &str) -> String {
    let told: Vec<String> = prompts.iter().map(|p| format!("{}:{}", p.frame, clicks_text(&p.clicks))).collect();
    format!("r{clip}-{}", hash(&format!("seg1|{clip}|{seed}|{from}|{to}|{model}|{}", told.join("/"))))
}

/// The frames there are mattes of in `dir` ("<frame>.png").
fn listed(dir: &Path) -> HashSet<i64> {
    let Ok(rd) = std::fs::read_dir(dir) else { return HashSet::new() };
    rd.filter_map(|e| {
        let n = e.ok()?.file_name();
        let n = n.to_str()?;
        n.strip_suffix(".png").filter(|s| !s.contains('.'))?.parse().ok()
    })
    .collect()
}

/// A gray PNG read (its first channel, if it has more).
pub fn read_png(path: &Path) -> Option<Grey> {
    let f = std::fs::File::open(path).ok()?;
    let mut d = png::Decoder::new(std::io::BufReader::new(f));
    d.set_transformations(png::Transformations::EXPAND | png::Transformations::STRIP_16);
    let mut r = d.read_info().ok()?;
    let mut buf = vec![0u8; r.output_buffer_size()];
    let info = r.next_frame(&mut buf).ok()?;
    let ch = info.color_type.samples();
    let (w, h) = (info.width, info.height);
    let data = if ch == 1 { buf[..(w * h) as usize].to_vec() } else { buf.chunks(ch).take((w * h) as usize).map(|c| c[0]).collect() };
    Some(Grey { width: w, height: h, data })
}

fn key_of(s: &str) -> u64 {
    let b = blake3::hash(s.as_bytes());
    u64::from_le_bytes(b.as_bytes()[..8].try_into().expect("8 bytes")).max(1)
}

/// A frozen matte's file, opened once: its index and a decoder's configuration.
struct Opened {
    offsets: Vec<u64>,
    sizes: Vec<u32>,
    extradata: Vec<u8>,
}

static OPENED: Mutex<Option<HashMap<PathBuf, Arc<Opened>>>> = Mutex::new(None);

fn opened(path: &Path) -> Option<Arc<Opened>> {
    let mut g = OPENED.lock().unwrap_or_else(|e| e.into_inner());
    let m = g.get_or_insert_with(HashMap::new);
    if let Some(o) = m.get(path) {
        return Some(o.clone());
    }
    let ix = ingest::mov::video_index(path).ok()?;
    let extradata = ingest::mov::video_extradata(path).unwrap_or_default();
    let o = Arc::new(Opened { offsets: ix.offsets, sizes: ix.sizes, extradata });
    m.insert(path.to_path_buf(), o.clone());
    Some(o)
}

/// The frozen mattes' indexes let go of (the project closed): read again when next wanted.
/// A pass reading one keeps the one it has.
pub fn let_go() {
    *OPENED.lock().unwrap_or_else(|e| e.into_inner()) = None;
}

/// Frame `i` of a frozen matte's file, its pictures `width` by `height`.
pub fn read_frozen(path: &Path, i: i64, width: u32, height: u32) -> Option<Grey> {
    let o = opened(path)?;
    let k = usize::try_from(i).ok()?;
    let (off, size) = (*o.offsets.get(k)?, *o.sizes.get(k)? as usize);
    use std::io::{Read, Seek, SeekFrom};
    let mut f = std::fs::File::open(path).ok()?;
    f.seek(SeekFrom::Start(off)).ok()?;
    let mut data = vec![0u8; size];
    f.read_exact(&mut data).ok()?;
    let mut dec = decode::AlphaDecoder::new(width, height, "gray", &o.extradata, 1).ok()?;
    let mut out = vec![0u8; dec.bytes()];
    dec.decode(i, &data, &mut out).ok()?;
    Some(Grey { width, height, data: out })
}

/// Where a source's mattes are, frame by frame: what playback asks.
#[derive(Clone, Default)]
pub struct Lookup {
    /// Newest first: the frames covered, the folder, the frames it has.
    layers: Vec<(i64, i64, PathBuf, Arc<HashSet<i64>>)>,
    grow: f32,
    soften: f32,
    gamma: f32,
    steady: f32,
    /// A frozen one's file, its first frame, frames and pictures' size.
    frozen: Option<(PathBuf, i64, i64, u32, u32)>,
}

impl Lookup {
    /// Of an `auto` source (`frozen` false) or a `media` one, of clip `clip`, its mattes
    /// in `root` (the library's mattes folder).
    pub fn of(root: &Path, clip: u64, e: &Entry, frozen: bool) -> Lookup {
        let mut l = Lookup { grow: e.grow as f32, soften: e.soften as f32, gamma: e.gamma as f32, steady: e.steady as f32, ..Lookup::default() };
        if frozen {
            if !e.file.is_empty() {
                let p = PathBuf::from(&e.file);
                let p = if p.is_absolute() { p } else { root.join("frozen").join(&p) };
                l.frozen = Some((p, e.first, e.frames, e.width, e.height));
            }
            return l;
        }
        let mut all: Vec<(u64, i64, i64, String)> = e.runs.iter().map(|r| (r.n, r.from.min(r.to), r.from.max(r.to), r.dir.clone())).collect();
        all.extend(e.prompts.iter().map(|p| (p.n, p.frame, p.frame, prompt_dir(clip, p))));
        all.sort_by(|a, b| b.0.cmp(&a.0));
        for (_, a, b, dir) in all {
            let d = root.join(&dir);
            let have = listed(&d);
            l.layers.push((a, b, d, Arc::new(have)));
        }
        l
    }

    /// The file of frame `f`'s matte (None: none made there).
    pub fn file_at(&self, f: i64) -> Option<PathBuf> {
        self.layers.iter().find(|(a, b, _, have)| (*a..=*b).contains(&f) && have.contains(&f)).map(|(_, _, d, _)| d.join(format!("{f}.png")))
    }

    /// Every frame with a matte, in order.
    pub fn done(&self) -> Vec<i64> {
        if let Some((_, first, n, _, _)) = &self.frozen {
            return (*first..first + n).collect();
        }
        let mut v: Vec<i64> = self.layers.iter().flat_map(|(a, b, _, have)| have.iter().copied().filter(move |f| (*a..=*b).contains(f))).collect();
        v.sort_unstable();
        v.dedup();
        v
    }

    /// Frame `f`'s picture as a recipe of media::matte::images (0: no matte there).
    pub fn recipe_at(&self, f: i64) -> u64 {
        if let Some((path, first, n, w, h)) = &self.frozen {
            let i = f - first;
            if i < 0 || i >= *n {
                return 0;
            }
            let (p, w, h) = (path.clone(), *w, *h);
            let load: images::Load = Arc::new(move || read_frozen(&p, i, w, h));
            return images::put(Recipe { frames: vec![Frame { key: key_of(&format!("{}#{i}", path.display())), load, weight: 1.0 }], grow: 0.0, soften: 0.0, gamma: 1.0 });
        }
        let frame = |g: i64, weight: f32| {
            self.file_at(g).map(|p| {
                let key = key_of(&p.display().to_string());
                let load: images::Load = Arc::new(move || read_png(&p));
                Frame { key, load, weight }
            })
        };
        let Some(own) = frame(f, 1.0) else { return 0 };
        let mut frames = vec![own];
        // Steadied: the neighbors, each a^d of the frame's weight, while it is 5% or more.
        let a = (self.steady / 100.0).clamp(0.0, 0.95);
        if a > 0.0 {
            let mut d = 1;
            while a.powi(d) >= 0.05 && d <= 6 {
                for g in [f - d as i64, f + d as i64] {
                    if let Some(x) = frame(g, a.powi(d)) {
                        frames.push(x);
                    }
                }
                d += 1;
            }
        }
        images::put(Recipe { frames, grow: self.grow, soften: self.soften, gamma: self.gamma })
    }
}

// ---------------------------------------------------------------------------------
// The quick look (SegmentAt) and freezing, kept by the controller.

/// The quick-look worker, started at the first SegmentAt and stopped when idle.
struct Server {
    child: Child,
    stdin: ChildStdin,
    lines: Receiver<String>,
    last: Instant,
}

/// A matte being frozen: its item and source, the file, and how it went.
pub struct Freezing {
    pub item: u64,
    pub source: u32,
    pub file: PathBuf,
    pub first: i64,
    pub frames: i64,
    done: Receiver<Result<(u32, u32)>>,
}

#[derive(Default)]
pub struct Segmenting {
    server: Option<Server>,
    /// Quick looks asked for: (item, source, frame, the file it writes).
    pub pending: Vec<(u64, u32, i64, PathBuf)>,
    pub freezing: Vec<Freezing>,
    /// The last thing that went wrong, said in GetMatte.
    pub problem: String,
    /// Frames a second each model has gone at here (a pass's frames over its time).
    pub fps: [Option<f64>; 2],
    /// Each freezing's undo step's name.
    pub labels: HashMap<(u64, u32), String>,
}

impl Segmenting {
    /// The frames a second `model` goes at here.
    pub fn fps(&self, model: &str) -> f64 {
        let i = MODELS.iter().position(|m| *m == model).unwrap_or(0);
        self.fps[i].unwrap_or(FPS_GUESS[i])
    }

    /// A quick look at frame `frame` asked of the worker (started if it isn't running).
    pub fn ask(&mut self, path: &str, frame: i64, clicks: &[[f64; 3]], out: &Path, model: &str, memory_gb: f64) -> Result<()> {
        if self.server.as_mut().is_some_and(|s| s.child.try_wait().ok().flatten().is_some()) {
            self.server = None;
        }
        if self.server.is_none() {
            let cmd = crate::controller::segment_worker()?;
            let h = platform::process::Helper { die_with_parent: true, ..Default::default() };
            let mut c = Command::new(&cmd[0]);
            c.env(text::LANGUAGE_ENV, text::language());  // it says its stages and what goes wrong in the engine's language
            c.args(&cmd[1..]);
            platform::process::helper(&mut c, h);
            c.stdin(Stdio::piped()).stdout(Stdio::piped()).stderr(Stdio::inherit());
            let mut child = platform::process::spawn(&mut c, h).with_context(|| tx!("starting the automatic mask worker ({command})", command = cmd.join(" ")))?;
            let mut stdin = child.stdin.take().expect("a piped stdin");
            writeln!(stdin, "{}", json!({"serve": true}))?;
            let out = child.stdout.take().expect("a piped stdout");
            let (tx, rx) = channel();
            std::thread::Builder::new().name("segment reader".into()).spawn(move || {
                for line in BufReader::new(out).lines().map_while(std::result::Result::ok) {
                    if tx.send(line).is_err() {
                        return;
                    }
                }
            })?;
            self.server = Some(Server { child, stdin, lines: rx, last: Instant::now() });
        }
        let s = self.server.as_mut().expect("a server");
        let q = json!({"op": "at", "path": path, "frame": frame, "clicks": clicks, "out": out, "model": model, "memory_gb": memory_gb});
        writeln!(s.stdin, "{q}").context(tx!("asking the automatic mask worker"))?;
        s.stdin.flush()?;
        s.last = Instant::now();
        Ok(())
    }

    /// The quick-look worker stopped, idle or its project closed, and the quick looks still
    /// asked of it forgotten: its model (gigabytes, on the graphics card and in memory) is
    /// loaded again at the next SegmentAt. Told to quit, then ended and waited for aside: a
    /// helper holding a model on the graphics card takes half a second to be gone, and this
    /// is the engine's own thread. The handle of that wait, if one was running.
    pub fn stop_worker(&mut self) -> Option<std::thread::JoinHandle<Option<std::process::ExitStatus>>> {
        self.pending.clear();
        let mut gone = self.server.take()?;
        let _ = writeln!(gone.stdin, "{}", json!({"op": "quit"}));
        std::thread::Builder::new()
            .name("automask-stop".into())
            .spawn(move || {
                let _ = gone.child.kill();
                gone.child.wait().ok()
            })
            .ok()
    }

    /// Each tick: the worker's answers read (true if a quick look came, so what plays is
    /// built again), an idle worker stopped, freezing followed (those finished, to keep).
    pub fn follow(&mut self) -> (bool, Vec<(Freezing, Result<(u32, u32)>)>) {
        let mut came = false;
        if let Some(s) = &mut self.server {
            while let Ok(line) = s.lines.try_recv() {
                let Ok(v) = serde_json::from_str::<Json>(&line) else { continue };
                let f = v.get("at").and_then(Json::as_i64);
                if let Some(e) = v.get("error").and_then(Json::as_str) {
                    self.problem = e.to_string();
                }
                if let Some(f) = f {
                    let before = self.pending.len();
                    self.pending.retain(|p| p.2 != f);
                    came |= self.pending.len() < before && v.get("out").is_some();
                }
            }
            if self.pending.is_empty() && s.last.elapsed().as_secs() > IDLE_SECS {
                self.stop_worker();
            }
        }
        let mut ended = Vec::new();
        let mut i = 0;
        while i < self.freezing.len() {
            match self.freezing[i].done.try_recv() {
                Ok(r) => ended.push((self.freezing.remove(i), r)),
                Err(std::sync::mpsc::TryRecvError::Disconnected) => ended.push((self.freezing.remove(i), Err(anyhow!(tx!("freezing stopped"))))),
                Err(_) => i += 1,
            }
        }
        (came, ended)
    }

    /// Source `source` of item `item` frozen: its frames `frames` (in order, from
    /// `first`) made as playback makes them and written into `file` (FFV1 gray) on a
    /// thread of its own.
    pub fn freeze(&mut self, item: u64, source: u32, look: Lookup, first: i64, n: i64, file: PathBuf, rate: (i64, i64)) -> Result<()> {
        ensure!(!self.freezing.iter().any(|f| f.item == item && f.source == source), tx!("that matte is being frozen already"));
        if let Some(d) = file.parent() {
            std::fs::create_dir_all(d).with_context(|| tx!("making {folder}", folder = d.display()))?;
        }
        let (tx, rx) = channel();
        let out = file.clone();
        std::thread::Builder::new().name("freeze matte".into()).spawn(move || {
            let _ = tx.send(write_frozen(&look, first, n, &out, rate));
        })?;
        self.freezing.push(Freezing { item, source, file, first, frames: n, done: rx });
        Ok(())
    }
}

/// Frames first..first + n of `look` written into `file`: a frame with no matte of its
/// own takes the last one before it (or, at the start, the first after).
fn write_frozen(look: &Lookup, first: i64, n: i64, file: &Path, rate: (i64, i64)) -> Result<(u32, u32)> {
    let pics: Vec<Option<Arc<Grey>>> = (first..first + n).map(|f| images::get(look.recipe_at(f))).collect();
    let Some(sample) = pics.iter().flatten().next().cloned() else { bail!(tx!("no mattes to freeze")) };
    let (w, h) = (sample.width, sample.height);
    let part = file.with_extension("part.mov");
    let args: Vec<String> = [
        "-hide_banner", "-loglevel", "error", "-y", "-f", "rawvideo", "-pix_fmt", "gray", "-s", &format!("{w}x{h}"), "-r", &format!("{}/{}", rate.0, rate.1), "-i", "-",
        "-c:v", "ffv1", "-level", "3", "-g", "1", "-slices", "4", "-slicecrc", "0", "-pix_fmt", "gray", "-f", "mov",
    ]
    .iter()
    .map(|s| s.to_string())
    .chain([part.display().to_string()])
    .collect();
    let how = platform::process::Helper { die_with_parent: true, ..Default::default() };
    let mut cmd = Command::new("ffmpeg");
    cmd.args(&args);
    platform::process::helper(&mut cmd, how);
    cmd.stdin(Stdio::piped()).stdout(Stdio::null()).stderr(Stdio::piped());
    let mut child = platform::process::spawn(&mut cmd, how).context(tx!("starting ffmpeg"))?;
    // Whatever goes wrong, ffmpeg is waited for (not left as a zombie for the engine's
    // life) and what it had written is taken away.
    let wrote = (|| -> Result<()> {
        let mut stdin = child.stdin.take().expect("a piped stdin");
        let mut last = sample.clone();
        for p in &pics {
            if let Some(p) = p
                && p.width == w
                && p.height == h
            {
                last = p.clone();
            }
            stdin.write_all(&last.data).context(tx!("writing to ffmpeg"))?;
        }
        Ok(())
    })();
    let done = (|| -> Result<()> {
        let out = child.wait_with_output()?;
        // What ffmpeg said is the reason, when it stopped reading.
        ensure!(out.status.success(), tx!("ffmpeg: {stderr}", stderr = String::from_utf8_lossy(&out.stderr).trim()));
        wrote?;
        std::fs::rename(&part, file).with_context(|| tx!("keeping {file}", file = file.display()))
    })();
    if done.is_err() {
        let _ = std::fs::remove_file(&part);
    }
    done?;
    Ok((w, h))
}

/// GetMatte's part for a source: its prompts, runs and refinement, the frames done (as
/// [first, last] runs of frames), and for an automatic one which are being looked at.
pub fn shown(e: &Entry, look: &Lookup, frozen: bool, pending: &[i64]) -> Json {
    let done = look.done();
    let mut spans: Vec<[i64; 2]> = Vec::new();
    for f in &done {
        match spans.last_mut() {
            Some(s) if s[1] + 1 == *f => s[1] = *f,
            _ => spans.push([*f, *f]),
        }
    }
    let mut j = json!({"done": spans, "frames_done": done.len()});
    if frozen {
        j["file"] = json!(e.file);
        j["first"] = json!(e.first);
        j["frames"] = json!(e.frames);
        j["size"] = json!([e.width, e.height]);
        return j;
    }
    j["prompts"] = json!(e.prompts.iter().map(|p| json!({"frame": p.frame, "clicks": p.clicks, "model": p.model})).collect::<Vec<_>>());
    j["runs"] = json!(e.runs.iter().map(|r| json!({"from": r.from, "to": r.to, "seed": r.seed, "model": r.model})).collect::<Vec<_>>());
    for (k, _, _) in SETTINGS {
        j[k] = json!(match k {
            "grow" => e.grow,
            "soften" => e.soften,
            "gamma" => e.gamma,
            _ => e.steady,
        });
    }
    j["pending"] = json!(pending);
    j
}

/// A propagation running as a pass: the item and source it is for, and the run it makes.
#[derive(Clone, Debug)]
pub struct SegmentJob {
    pub item: u64,
    pub source: u32,
    pub run: Run,
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn stopping_the_worker_ends_it_and_forgets_its_quick_looks() {
        // A stand-in that waits on its input as the worker does: sort reads till its input
        // ends, on Windows as on Linux and macOS.
        let mut child = Command::new("sort").stdin(Stdio::piped()).stdout(Stdio::null()).spawn().expect("sort");
        let stdin = child.stdin.take().expect("a piped stdin");
        let (_tx, lines) = channel();
        let mut s = Segmenting::default();
        s.server = Some(Server { child, stdin, lines, last: Instant::now() });
        s.pending.push((1, 0, 5, PathBuf::from("look.png")));
        let wait = s.stop_worker().expect("a worker to stop");
        assert!(s.server.is_none() && s.pending.is_empty(), "the worker taken, its quick looks forgotten");
        assert!(wait.join().expect("the wait").is_some(), "ended and waited for");
        assert!(s.stop_worker().is_none(), "none left to stop");
    }
}
