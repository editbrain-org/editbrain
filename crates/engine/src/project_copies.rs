//! A project copied to another drive with its media: the project, each part of the
//! libraries it uses, and every file those use where it is, outside their own folders.
//!
//! The copy is the same project and the same libraries, not duplicates: each library's
//! copy keeps its id and its media ids, so every cut finds its file in either place
//! (libraries.rs, A library in two places). A copy made to travel says so in its catalog
//! (`libraries::COPY`): where its home is connected too, the home is the one used. A
//! replacement says nothing: it is the library from then on.
//!
//! A background job, like a part's move (media_moves.rs): every file hashed as read and
//! read back from where it went, a journal in each copied folder so a stopped copy
//! carries on trusting only what it checked. Nothing at the source is changed.

use text::tx;
use std::collections::BTreeMap;
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Mutex};

use anyhow::{Context, Result, anyhow};
use serde_json::{Value, json};

const JOURNAL: &str = ".editbrain-copy.json";
/// What a finished copy of a part keeps of the journal: what each file there was copied
/// from, so the copy brought up to date later takes only what is new or changed.
const KEPT: &str = ".editbrain-copied.json";

/// A file a part uses where it is, outside its own folder, and where it goes in the copy.
pub struct Outside {
    pub media: i64,
    pub src: PathBuf,
    /// Its path in the copy, as the catalog keeps a file of the library's own.
    pub rel: String,
    pub len: u64,
}

/// A file of which only a piece goes: frames `a` to `b` of it, standing in the copy for
/// the whole at its own place (catalog: `piece_first`, `piece_sample`).
pub struct Piece {
    pub media: i64,
    pub src: PathBuf,
    pub rel: String,
    pub rate: (i64, i64),
    /// The whole's length in frames (0: sound only).
    pub frames: i64,
    pub a: i64,
    pub b: i64,
    /// About what the piece takes.
    pub len: u64,
    pub timecode: String,
    pub reel: Option<String>,
    /// Its alpha element, cut with it: the file, and its path in the part.
    pub alpha: Option<(PathBuf, String)>,
}

/// Frames `p.a` to `p.b` of the alpha element `src` written to `dst` as they are (each
/// frame of one stands alone), and checked against the whole's.
fn cut_alpha(p: &Piece, src: &Path, dst: &Path) -> Result<()> {
    let tmp = dst.with_extension("part.mov");
    let out = std::process::Command::new("ffmpeg")
        .args(["-nostdin", "-v", "error", "-y", "-ss", &format!("{:.6}", p.a as f64 * p.rate.1 as f64 / p.rate.0 as f64 + 0.000_005), "-i"])
        .arg(src)
        .args(["-map", "0:v:0", "-c:v", "copy", "-frames:v", &(p.b - p.a).to_string(), "-f", "mov"])
        .arg(&tmp)
        .output()
        .context(tx!("starting ffmpeg"))?;
    let checked = (|| -> Result<()> {
        anyhow::ensure!(out.status.success(), "{}", String::from_utf8_lossy(&out.stderr).trim());
        let (whole, piece) = (ingest::mov::video_index(src)?, ingest::mov::video_index(&tmp)?);
        anyhow::ensure!(whole.sizes.get(p.a as usize..p.b as usize) == Some(&piece.sizes[..]), tx!("the piece's alpha frames are not the whole's {start} to {end}", start = p.a, end = p.b));
        Ok(())
    })();
    if let Err(e) = checked {
        let _ = std::fs::remove_file(&tmp);
        return Err(e.context(tx!("cutting {source}", source = src.display())));
    }
    std::fs::rename(&tmp, dst)?;
    Ok(())
}

impl Piece {
    /// Where its alpha element goes, beside the piece at `dst`.
    fn alpha_at(&self, dst: &Path) -> Option<(&Path, PathBuf)> {
        self.alpha.as_ref().map(|(src, rel)| (src.as_path(), dst.with_file_name(Path::new(rel).file_name().unwrap_or_default())))
    }

    /// The whole's 48 kHz sample its first frame starts at, and the one its last ends at.
    pub fn samples(&self) -> (i64, i64) {
        let at = |n: i64| (n as i128 * 48_000 * self.rate.1 as i128 / self.rate.0 as i128) as i64;
        (at(self.a), at(self.b))
    }
}

/// The first frame at or before `a` that starts on a whole sample at `rate` (at 29.97
/// every fifth does): a piece starts there, so its sound is the whole's to the sample.
pub fn on_a_sample(a: i64, rate: (i64, i64)) -> i64 {
    fn gcd(a: i64, b: i64) -> i64 {
        if b == 0 { a.abs() } else { gcd(b, a % b) }
    }
    let k = rate.0 / gcd(rate.0, 48_000 * rate.1).max(1);
    a - a.rem_euclid(k.max(1))
}

/// Frames `a` to `b` of `p.src` written to `dst`: picture copied as it is, sound decoded
/// and written again in its own codec, cut by the sample; its timecode the piece's own.
/// Then checked against the whole: every frame the same size, the sound's first samples
/// the same. An error leaves nothing at `dst`.
pub fn cut(p: &Piece, dst: &Path) -> Result<()> {
    let streams = crate::controller::streams_of(&p.src);
    let (lead, end) = p.samples();
    let picture = p.frames > 0 && streams.iter().any(|(k, _)| k == "video");
    let sounds: Vec<&String> = streams.iter().filter(|(k, _)| k == "audio").map(|(_, c)| c).collect();
    let mut cmd = std::process::Command::new("ffmpeg");
    cmd.args(["-nostdin", "-v", "error", "-y"]);
    // Picture from the frame itself: a hair past its start, so rounding the time never
    // gives the frame before (and no more: what is past it comes off the piece's start).
    cmd.args(["-ss", &format!("{:.6}", p.a as f64 * p.rate.1 as f64 / p.rate.0 as f64 + 0.000_005), "-i"]).arg(&p.src);
    // Sound from a whole second before, so the cut is counted in samples from a place
    // that is one exactly.
    let from = (lead / 48_000 - 1).max(0);
    cmd.args(["-ss", &from.to_string(), "-i"]).arg(&p.src);
    if !sounds.is_empty() {
        let (s, e) = (lead - from * 48_000, end - from * 48_000);
        let chains: Vec<String> = (0..sounds.len()).map(|i| format!("[1:a:{i}]atrim=start_sample={s}:end_sample={e},asetpts=N/SR/TB[a{i}]")).collect();
        cmd.args(["-filter_complex", &chains.join(";")]);
    }
    if picture {
        cmd.args(["-map", "0:v:0", "-c:v", "copy", "-frames:v", &(p.b - p.a).to_string()]);
    }
    for (i, c) in sounds.iter().enumerate() {
        cmd.args(["-map", &format!("[a{i}]"), &format!("-c:a:{i}"), if c.starts_with("pcm_") { c.as_str() } else { "pcm_s24le" }]);
    }
    let r = media::time::Rate { num: p.rate.0, den: p.rate.1 };
    if let Some(f) = media::time::timecode_frames(&p.timecode, r) {
        cmd.args(["-timecode", &media::time::timecode(f + p.a, r, p.timecode.contains(';'))]);
    }
    if let Some(reel) = &p.reel {
        cmd.args(["-metadata", &format!("reel_name={reel}")]);
    }
    let tmp = dst.with_extension(format!("part.{}", dst.extension().map(|e| e.to_string_lossy().into_owned()).unwrap_or_else(|| "mov".into())));
    if let Some(d) = dst.parent() {
        std::fs::create_dir_all(d)?;
    }
    cmd.arg(&tmp);
    let out = cmd.output().context(tx!("starting ffmpeg"))?;
    let checked = (|| -> Result<()> {
        anyhow::ensure!(out.status.success(), "{}", String::from_utf8_lossy(&out.stderr).trim());
        same_as_whole(p, &tmp)
    })();
    if let Err(e) = checked {
        let _ = std::fs::remove_file(&tmp);
        return Err(e.context(tx!("cutting {source}", source = p.src.display())));
    }
    if let Some((src, at)) = p.alpha_at(dst)
        && let Err(e) = cut_alpha(p, src, &at)
    {
        let _ = std::fs::remove_file(&tmp);
        return Err(e);
    }
    std::fs::rename(&tmp, dst)?;
    Ok(())
}

/// The piece at `at` holds what the whole does at its place: each frame's size, and the
/// sound at its start, its middle and its end, sample for sample.
fn same_as_whole(p: &Piece, at: &Path) -> Result<()> {
    use platform::fs::ReadAt;
    if p.frames > 0 {
        let (whole, piece) = (ingest::mov::video_index(&p.src)?, ingest::mov::video_index(at)?);
        let want = whole.sizes.get(p.a as usize..p.b as usize).ok_or_else(|| anyhow!(tx!("it has no frames {start} to {end}", start = p.a, end = p.b)))?;
        anyhow::ensure!(piece.sizes == want, tx!("the piece's frames are not the whole's {start} to {end}", start = p.a, end = p.b));
    }
    let (whole, piece) = (ingest::mov::audio_indexes(&p.src)?, ingest::mov::audio_indexes(at)?);
    anyhow::ensure!(whole.len() == piece.len(), tx!("the piece has {piece} sound tracks, the whole {whole}", piece = piece.len(), whole = whole.len()));
    let (lead, end) = p.samples();
    let (fw, fp) = (std::fs::File::open(&p.src)?, std::fs::File::open(at)?);
    for (w, c) in whole.iter().zip(&piece) {
        let held = (end.min(w.samples as i64) - lead).max(0);
        anyhow::ensure!(c.samples as i64 == held, tx!("the piece's sound is {samples} samples, not {held}", samples = c.samples));
        for start in [0, (held / 2 - 2400).max(0), (held - 4800).max(0)] {
            let n = 4800.min(held - start);
            let read = |f: &std::fs::File, ix: &ingest::mov::AudioIndex, from: i64| -> Result<Vec<f32>> {
                let mut out = vec![0f32; n as usize];
                let mut pos = 0usize;
                while pos < out.len() {
                    let (offset, left) = ix.locate((from + pos as i64) as u64).ok_or_else(|| anyhow!(tx!("no sample {pos}", pos = from + pos as i64)))?;
                    let k = (left as usize).min(out.len() - pos);
                    let mut bytes = vec![0u8; k * ix.bytes_per_sample as usize];
                    f.read_exact_at(&mut bytes, offset)?;
                    ix.floats(&bytes, &mut out[pos..pos + k]);
                    pos += k;
                }
                Ok(out)
            };
            if n > 0 {
                let (a, b) = (read(&fw, w, lead + start)?, read(&fp, c, start)?);
                anyhow::ensure!(a.iter().zip(&b).all(|(x, y)| (x - y).abs() < 1e-6), tx!("the piece's sound is not the whole's from sample {start}", start = lead + start));
            }
        }
    }
    Ok(())
}

/// One library part to copy.
pub struct PartPlan {
    pub id: String,
    pub from: PathBuf,
    pub to: PathBuf,
    /// The files of its own folder (media_moves::files_of: all but its catalog).
    pub files: Vec<(PathBuf, u64)>,
    pub outside: Vec<Outside>,
    /// Files it uses where they are that are not there now: left out, their clips offline in the copy.
    pub missing: Vec<PathBuf>,
    /// Only what is used: the files of which a piece goes, and how many clips nothing
    /// uses are left out. `whole` false takes only the proxy chunks in `proxies` (their
    /// paths as the catalog keeps them).
    pub pieces: Vec<Piece>,
    pub left_out: usize,
    pub whole: bool,
    pub proxies: Vec<String>,
    /// How much its timeline renders are, taken or not.
    pub rendered: u64,
    /// A folder with no catalog: the renders kept beside a project with no library.
    pub plain: bool,
}

impl PartPlan {
    pub fn bytes(&self) -> u64 {
        self.files.iter().filter(|f| counted(&f.0)).map(|f| f.1).sum::<u64>() + self.outside.iter().map(|o| o.len).sum::<u64>() + self.pieces.iter().map(|p| p.len).sum::<u64>()
    }
    /// Its biggest file to copy: one to time a copy with.
    pub fn biggest(&self) -> Option<PathBuf> {
        let inside = self.files.iter().map(|(rel, len)| (self.from.join(rel), *len));
        let outside = self.outside.iter().map(|o| (o.src.clone(), o.len));
        inside.chain(outside).max_by_key(|f| f.1).map(|f| f.0)
    }
    pub fn count(&self) -> usize {
        self.files.iter().filter(|f| counted(&f.0)).count() + self.outside.len() + self.pieces.len()
    }
}

/// Whether a part's file is counted in what a copy takes: its `ABOUT THIS LIBRARY.txt`
/// goes with it but is not, being written again whenever the library is used, so a copy
/// brought up to date would always say one file is new.
fn counted(rel: impl AsRef<Path>) -> bool {
    rel.as_ref() != Path::new(crate::about::FILE)
}

/// What copying part `id` (in folder `from`) to folder `to` takes: its own folder's
/// files, its timeline renders only with `renders`, and the files it uses where they are.
pub fn plan_part(id: &str, from: &Path, to: &Path, renders: bool) -> Result<PartPlan> {
    let mut files = crate::media_moves::files_of(from)?;
    // A part that was itself copied here keeps what that copy recorded: not its media.
    files.retain(|(rel, _)| rel != Path::new(KEPT) && rel != Path::new(JOURNAL));
    // Its timeline renders: how much they are, and left out unless asked for.
    let rendered = files.iter().filter(|(rel, _)| rel.starts_with(crate::renders::RENDERS)).map(|f| f.1).sum();
    if !renders {
        files.retain(|(rel, _)| !rel.starts_with(crate::renders::RENDERS));
    }
    let (mut outside, mut missing) = (Vec::new(), Vec::new());
    for (media, kept) in ingest::catalog::read_kept(from)? {
        let Some(at) = ingest::locations::resolve(&kept, from) else { continue };
        if at.starts_with(from) {
            continue;
        }
        let src = ingest::locations::locate(&kept, from, None).unwrap_or(at);
        match std::fs::metadata(&src) {
            Ok(m) if m.is_file() => {
                // Its own name, made one the drive it goes to will take (a name fine here
                // can hold what another system refuses).
                let name = ingest::names::file_name(&src.file_name().map(|n| n.to_string_lossy().into_owned()).unwrap_or_default(), "file");
                outside.push(Outside { media, rel: format!("media/{media:05}_{name}"), len: m.len(), src });
            }
            _ => missing.push(src),
        }
    }
    Ok(PartPlan { id: id.into(), from: from.into(), to: to.into(), files, outside, missing, pieces: Vec::new(), left_out: 0, whole: true, proxies: Vec::new(), rendered, plain: false })
}

/// The renders kept beside a project with no library of its own (`<project> Renders`), to
/// go beside the copy: None if there are none. `take` false plans no files, only how
/// much they are.
pub fn plan_renders_beside(from: &Path, to: &Path, take: bool) -> Result<Option<PartPlan>> {
    if !from.is_dir() {
        return Ok(None);
    }
    let files = crate::media_moves::files_of(from)?;
    let rendered: u64 = files.iter().map(|f| f.1).sum();
    if rendered == 0 {
        return Ok(None);
    }
    Ok(Some(PartPlan { id: "renders beside the project".into(), from: from.into(), to: to.into(), files: if take { files } else { Vec::new() }, outside: Vec::new(), missing: Vec::new(), pieces: Vec::new(), left_out: 0, whole: true, proxies: Vec::new(), rendered, plain: true }))
}

/// `plan_part`, taking only what is used: `used` gives the spans (flicks) of a media id
/// that the project's sequences play. A clip nothing uses is left out; of one used in
/// part, a piece goes (those frames and `handles` more each side, its alpha element's
/// with it); a still and one used nearly whole go whole. Of its proxies, a whole clip's
/// go, and of a piece's the chunks that hold any of its frames (a chunk is a file of its
/// own, named by the whole's frames, so none is cut).
pub fn plan_part_used(id: &str, from: &Path, to: &Path, handles: i64, renders: bool, used: &dyn Fn(i64) -> Vec<(i64, i64)>) -> Result<PartPlan> {
    let mut plan = plan_part(id, from, to, renders)?;
    plan.whole = false;
    // Each clip's frames that go: none (left out), some (a piece), or all.
    let mut goes: std::collections::HashMap<i64, Option<(i64, i64)>> = std::collections::HashMap::new();
    let cat = ingest::catalog::Catalog::open(from)?;
    let kept: BTreeMap<i64, String> = ingest::catalog::read_kept(from)?.into_iter().collect();
    let ids: Vec<i64> = kept.keys().copied().collect();
    let sums = cat.summaries(&ids)?;
    // Where each file going whole is in the plan, found once (a feature's library has
    // tens of thousands).
    let own_at: std::collections::HashMap<PathBuf, usize> = plan.files.iter().enumerate().map(|(i, f)| (f.0.clone(), i)).collect();
    let outside_at: std::collections::HashMap<i64, usize> = plan.outside.iter().enumerate().map(|(i, o)| (o.media, i)).collect();
    let (mut drop_own, mut drop_outside) = (std::collections::HashSet::new(), std::collections::HashSet::new());
    let mut alphas: Vec<PathBuf> = Vec::new();
    for (media, kept) in &kept {
        let Some(at) = ingest::locations::resolve(kept, from) else { continue };
        let inside = at.strip_prefix(from).ok().map(Path::to_path_buf);
        let Some(Ok((sum, _))) = sums.get(media) else { continue };
        let whole_at = match &inside {
            Some(rel) => own_at.get(rel).map(|i| (true, *i)),
            None => outside_at.get(media).map(|i| (false, *i)),
        };
        let Some((own, i)) = whole_at else { continue };
        let (src, rel, len) = if own { (from.join(&plan.files[i].0), plan.files[i].0.to_string_lossy().replace('\\', "/"), plan.files[i].1) } else { (plan.outside[i].src.clone(), plan.outside[i].rel.clone(), plan.outside[i].len) };
        let mut take = || {
            if own {
                drop_own.insert(i);
            } else {
                drop_outside.insert(i);
            }
        };
        let rate = sum.rate;
        let spans = used(*media);
        // One with no rate of its own (sound alone) goes whole, if anything plays it.
        if !spans.is_empty() && (rate.0 <= 0 || rate.1 <= 0) {
            continue;
        }
        let frame = |f: i64, ceil: bool| crate::controller::flicks_frame(f, rate, ceil);
        let span = spans.into_iter().map(|(s, e)| (frame(s, false), frame(e, true))).reduce(|x, y| (x.0.min(y.0), x.1.max(y.1)));
        let Some((a, b)) = span else {
            take();
            if sum.alpha && own {
                // Its alpha element, beside it.
                alphas.push(PathBuf::from(&rel));
            }
            plan.left_out += 1;
            goes.insert(*media, Some((0, 0)));
            continue;
        };
        let length = if sum.frames > 0 { sum.frames } else { (sum.samples.as_ref().and_then(|s| s.iter().max().copied()).unwrap_or(0) as i128 * rate.0 as i128 / (48_000 * rate.1 as i128)) as i64 };
        if sum.still || length <= 0 {
            continue;
        }
        // Its alpha element is cut with it, where that is a file of the part's own.
        let alpha = match sum.alpha {
            true => {
                let found = cat.file(*media).ok().and_then(|f| f.alpha).and_then(|p| p.strip_prefix(from).ok().map(Path::to_path_buf)).and_then(|r| own_at.get(&r).map(|i| (*i, r)));
                match found {
                    Some(at) if own => Some(at),
                    _ => continue,
                }
            }
            false => None,
        };
        let (a, b) = (on_a_sample((a - handles).max(0), rate), (b + handles).min(length));
        if b <= a || (b - a) * 10 >= length * 9 {
            continue;
        }
        take();
        goes.insert(*media, Some((a, b)));
        let len = len + alpha.as_ref().map_or(0, |(i, _)| plan.files[*i].1);
        let alpha = alpha.map(|(i, r)| {
            drop_own.insert(i);
            (from.join(&r), r.to_string_lossy().replace('\\', "/"))
        });
        plan.pieces.push(Piece { media: *media, src, rel, rate, frames: sum.frames, a, b, len: (len as u128 * (b - a) as u128 / length as u128) as u64, timecode: sum.timecode.clone(), reel: sum.reel.clone(), alpha });
    }
    // A left-out clip's alpha element is beside it, its name starting with the clip's.
    let beside = |r: &Path| alphas.iter().any(|a| r != a.as_path() && r.parent() == a.parent() && a.file_stem().is_some_and(|stem| r.file_stem().is_some_and(|s| s.to_string_lossy().starts_with(&*stem.to_string_lossy()))));
    let mut proxies = std::collections::HashSet::new();
    for (media, start, frames, path, alpha) in ingest::catalog::read_proxy_chunks(from)? {
        if goes.get(&media).copied().flatten().is_none_or(|(a, b)| start < b && start + frames > a) {
            proxies.insert(PathBuf::from(&path));
            proxies.extend(alpha.as_deref().map(PathBuf::from));
            plan.proxies.push(path);
        }
    }
    let mut i = 0;
    plan.files.retain(|(r, _)| {
        i += 1;
        !drop_own.contains(&(i - 1)) && !(!alphas.is_empty() && beside(r)) && (!r.starts_with("proxies") || proxies.contains(r))
    });
    let mut i = 0;
    plan.outside.retain(|_| {
        i += 1;
        !drop_outside.contains(&(i - 1))
    });
    Ok(plan)
}

pub struct Copy {
    pub job: u64,
    pub name: String,
    pub to: PathBuf,
    pub travel: bool,
    pub state: String,
    pub files: usize,
    pub files_done: usize,
    pub bytes: u64,
    pub bytes_done: u64,
    pub note: String,
    stop: Arc<AtomicBool>,
}

static COPIES: Mutex<Vec<Arc<Mutex<Copy>>>> = Mutex::new(Vec::new());

/// Set when renders made away have been copied beside the project at home: the render
/// cache reads its folders again.
pub static RENDERS_CAME: AtomicBool = AtomicBool::new(false);

/// Start copying `parts` (the project file is there already: `name`, in `to`).
pub fn start(name: &str, to: &Path, travel: bool, parts: Vec<PartPlan>) -> Result<u64> {
    start_then(name, to, travel, parts, None)
}

/// The renders made away beside travel project `name` (`from`), those the folder at
/// home (`to`) lacks: None if it lacks none. A render is named by what it holds, so one
/// of the same name is the same render.
pub fn plan_renders_home(from: &Path, to: &Path) -> Result<Option<PartPlan>> {
    let Some(mut plan) = plan_renders_beside(from, to, true)? else { return Ok(None) };
    plan.files.retain(|(rel, len)| std::fs::metadata(to.join(rel)).map_or(true, |m| m.len() != *len));
    plan.rendered = plan.files.iter().map(|f| f.1).sum();
    Ok(if plan.files.is_empty() { None } else { Some(plan) })
}

/// Start copying renders made away home (`plan_renders_home`'s plan): the render cache
/// reads its folders again when they are there.
pub fn start_renders_home(name: &str, plan: PartPlan) -> Result<u64> {
    let to = plan.to.clone();
    start_then(name, &to, false, vec![plan], Some(&RENDERS_CAME))
}

fn start_then(name: &str, to: &Path, travel: bool, parts: Vec<PartPlan>, then: Option<&'static AtomicBool>) -> Result<u64> {
    static NEXT: Mutex<u64> = Mutex::new(0);
    let job = {
        let mut n = NEXT.lock().unwrap();
        *n += 1;
        *n
    };
    let c = Arc::new(Mutex::new(Copy {
        job,
        name: name.into(),
        to: to.into(),
        travel,
        state: "copying".into(),
        files: parts.iter().map(PartPlan::count).sum(),
        files_done: 0,
        bytes: parts.iter().map(PartPlan::bytes).sum(),
        bytes_done: 0,
        note: String::new(),
        stop: Arc::new(AtomicBool::new(false)),
    }));
    COPIES.lock().unwrap().push(c.clone());
    std::thread::Builder::new().name(format!("copy-project-{job}")).spawn(move || {
        let r = run(&c, &parts);
        let mut g = c.lock().unwrap();
        match r {
            Ok(true) => {
                g.state = "done".into();
                if let Some(then) = then {
                    then.store(true, Ordering::Relaxed);
                }
            }
            Ok(false) => {
                g.state = "stopped".into();
                g.note = "stopped: copy it there again to carry on".into();
            }
            Err(e) => {
                g.state = "failed".into();
                g.note = format!("{e:#}");
            }
        }
    })?;
    Ok(job)
}

/// What is known of the files in part `p`'s copy: the journal of a copy under way, else
/// what a finished one kept.
fn record(p: &PartPlan) -> Value {
    [JOURNAL, KEPT]
        .iter()
        .find_map(|f| std::fs::read_to_string(p.to.join(f)).ok().and_then(|t| serde_json::from_str(&t).ok()).filter(|j: &Value| j["part"].as_str() == Some(p.id.as_str())))
        .unwrap_or_else(|| json!({"part": p.id, "checked": {}}))
}

/// Whether `dst` is a checked copy of `src` as it is now: the record says it was copied
/// from the file as it is, or it has the file's length and date (a checked copy is
/// given its source's date; a drive may keep dates to two seconds).
fn whole_there(record: &Value, rel: &str, src: &Path, dst: &Path) -> bool {
    let (now, there) = (crate::media_moves::stamp(src), crate::media_moves::stamp(dst));
    if !dst.is_file() || there.0 != now.0 {
        return false;
    }
    record["checked"][rel].as_array().is_some_and(|a| a.len() == 2 && a[0].as_u64() == Some(now.0) && a[1].as_i64() == Some(now.1)) || (now.1 - there.1).abs() <= 2
}

/// What the record says of a piece cut from `piece.src` as it is now.
fn as_piece(piece: &Piece) -> Value {
    let now = crate::media_moves::stamp(&piece.src);
    json!([now.0, now.1, piece.a, piece.b])
}

/// How much of plan `p` is in its copy already and kept as it is: (files, bytes).
pub fn there(p: &PartPlan) -> (usize, u64) {
    if !p.to.is_dir() {
        return (0, 0);
    }
    let record = record(p);
    let (mut files, mut bytes) = (0, 0);
    let inside = p.files.iter().map(|(rel, len)| (p.from.join(rel), rel.to_string_lossy().replace('\\', "/"), *len));
    let outside = p.outside.iter().map(|o| (o.src.clone(), o.rel.clone(), o.len));
    for (src, rel, len) in inside.chain(outside) {
        if counted(&rel) && whole_there(&record, &rel, &src, &p.to.join(&rel)) {
            files += 1;
            bytes += len;
        }
    }
    for piece in &p.pieces {
        let dst = p.to.join(&piece.rel);
        if (record["checked"][&piece.rel] == as_piece(piece) && dst.exists()) || whole_there(&record, &piece.rel, &piece.src, &dst) {
            files += 1;
            bytes += piece.len;
        }
    }
    (files, bytes)
}

fn run(c: &Arc<Mutex<Copy>>, parts: &[PartPlan]) -> Result<bool> {
    let (stop, travel) = {
        let g = c.lock().unwrap();
        (g.stop.clone(), g.travel)
    };
    for p in parts {
        std::fs::create_dir_all(&p.to).with_context(|| tx!("making {to}", to = p.to.display()))?;
        let mut journal = record(p);
        let write_journal = |j: &Value| -> Result<()> {
            let tmp = p.to.join(format!("{JOURNAL}.part"));
            std::fs::write(&tmp, serde_json::to_string(j)?)?;
            std::fs::rename(&tmp, p.to.join(JOURNAL))?;
            Ok(())
        };
        write_journal(&journal)?;
        let inside = p.files.iter().map(|(rel, len)| (p.from.join(rel), rel.to_string_lossy().replace('\\', "/"), *len));
        let outside = p.outside.iter().map(|o| (o.src.clone(), o.rel.clone(), o.len));
        for (src, rel, len) in inside.chain(outside) {
            if stop.load(Ordering::Relaxed) {
                return Ok(false);
            }
            let dst = p.to.join(&rel);
            let now = crate::media_moves::stamp(&src);
            let counted = counted(&rel);
            if whole_there(&journal, &rel, &src, &dst) {
                c.lock().unwrap().bytes_done += if counted { len } else { 0 };
            } else {
                let cc = c.clone();
                if !crate::media_moves::copy_checked(&src, &dst, &stop, &mut |n| cc.lock().unwrap().bytes_done += if counted { n } else { 0 })? {
                    return Ok(false);
                }
                journal["checked"][&rel] = json!([now.0, now.1]);
                write_journal(&journal)?;
            }
            c.lock().unwrap().files_done += usize::from(counted);
        }
        // The pieces: each cut and checked against its whole. One that can't be cut (a
        // picture whose frames don't stand alone, say) goes whole.
        let mut moved: Vec<(i64, String)> = p.outside.iter().map(|o| (o.media, o.rel.clone())).collect();
        let mut pieces = Vec::new();
        for piece in &p.pieces {
            if stop.load(Ordering::Relaxed) {
                return Ok(false);
            }
            let dst = p.to.join(&piece.rel);
            let now = crate::media_moves::stamp(&piece.src);
            let as_piece = as_piece(piece);
            let whole_before = whole_there(&journal, &piece.rel, &piece.src, &dst);
            let alpha = piece.alpha_at(&dst);
            let mut is_piece = journal["checked"][&piece.rel] == as_piece && dst.exists() && alpha.as_ref().is_none_or(|a| a.1.exists());
            if !is_piece && !whole_before {
                match cut(piece, &dst) {
                    Ok(()) => {
                        is_piece = true;
                        journal["checked"][&piece.rel] = as_piece;
                    }
                    Err(e) => {
                        eprintln!("copying a project: {e:#}; it goes whole");
                        if !crate::media_moves::copy_checked(&piece.src, &dst, &stop, &mut |_| {})? {
                            return Ok(false);
                        }
                        journal["checked"][&piece.rel] = json!([now.0, now.1]);
                    }
                }
                write_journal(&journal)?;
            }
            // Whole, its alpha element is whole beside it.
            if !is_piece
                && let Some((src, at)) = &alpha
                && crate::media_moves::stamp(&at).0 != crate::media_moves::stamp(src).0
                && !crate::media_moves::copy_checked(src, at, &stop, &mut |_| {})?
            {
                return Ok(false);
            }
            if is_piece {
                let (offsets, sizes) = if piece.frames > 0 {
                    let v = ingest::mov::video_index(&dst)?;
                    (v.offsets, v.sizes)
                } else {
                    (Vec::new(), Vec::new())
                };
                let alpha = match &alpha {
                    Some((_, at)) => Some(ingest::mov::video_index(at).map(|v| (v.offsets, v.sizes))?),
                    None => None,
                };
                pieces.push(ingest::catalog::PieceRow { media: piece.media, first: piece.a, sample: piece.samples().0, offsets, sizes, alpha });
            }
            if !piece.src.starts_with(&p.from) {
                moved.push((piece.media, piece.rel.clone()));
            }
            let mut g = c.lock().unwrap();
            g.bytes_done += piece.len;
            g.files_done += 1;
        }
        if p.plain {
            let _ = std::fs::remove_file(p.to.join(JOURNAL));
            continue;
        }
        // Its catalog last, whole, from the database as it is now: the files it used
        // where they were are its own in the copy, and a copy made to travel says it is one.
        let info: Vec<(&str, &str)> = if travel { vec![(crate::libraries::COPY, "travel")] } else { Vec::new() };
        let into = p.to.join("catalog.db");
        ingest::catalog::copy_whole(&p.from, &into, &moved, &info, &pieces, (!p.whole).then_some(&p.proxies[..]))?;
        anyhow::ensure!(ingest::catalog::read_id(&p.to).as_deref() == Some(p.id.as_str()), tx!("the catalog written at {to} doesn't say it is part {id}", to = p.to.display(), id = p.id));
        std::fs::rename(p.to.join(JOURNAL), p.to.join(KEPT))?;
    }
    Ok(true)
}

pub fn stop(job: u64) -> Result<()> {
    let copies = COPIES.lock().unwrap();
    let c = copies.iter().find(|c| c.lock().unwrap().job == job).ok_or_else(|| anyhow!(tx!("no project copy {job}")))?;
    c.lock().unwrap().stop.store(true, Ordering::Relaxed);
    Ok(())
}

/// Whether a copy of a part into folder `to` was begun and not finished: its journal is there.
pub fn begun(to: &Path) -> bool {
    to.join(JOURNAL).exists()
}

/// Is a copy to folder `to` running now?
pub fn copying_to(to: &Path) -> bool {
    COPIES.lock().unwrap().iter().any(|c| {
        let g = c.lock().unwrap();
        g.to == to && g.state == "copying"
    })
}

pub fn copies_json() -> Vec<Value> {
    COPIES
        .lock()
        .unwrap()
        .iter()
        .map(|c| {
            let g = c.lock().unwrap();
            json!({"job": g.job, "name": g.name, "to": g.to.display().to_string(), "travel": g.travel, "state": g.state,
                   "files": g.files, "files_done": g.files_done, "bytes": g.bytes, "bytes_done": g.bytes_done, "note": g.note})
        })
        .collect()
}

/// The folder part `from` is copied into under `to`: one of its own name there.
pub fn part_folder(from: &Path, to: &Path, taken: &mut BTreeMap<String, usize>) -> PathBuf {
    let name = from.file_name().map(|n| n.to_string_lossy().into_owned()).unwrap_or_else(|| "library".into());
    let n = taken.entry(name.clone()).or_insert(0);
    *n += 1;
    to.join(if *n == 1 { name } else { format!("{name}_{n}") })
}
