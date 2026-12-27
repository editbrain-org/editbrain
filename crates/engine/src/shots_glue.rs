//! Shots sent out to a compositing app and brought back (docs/shots.md).
//!
//! SendShot cuts a picture item's own media out, with handles, into a shot's folder as
//! its plate: the media's own frames, copied and not encoded again, so nothing of the
//! picture or its color changes on the way out. Beside it go a sidecar of the shot's
//! facts (shot.json) and a script for the app (a Nuke script, a Fusion composition)
//! that reads the plate and writes the result. TakeShot ingests the result into the
//! project's library and has the item play it, frame for frame where the original
//! was, as a version: the original and every version taken stay, and SetShotVersion
//! chooses which the item plays.
//!
//! The item's "editbrain.shot": {"name", "folder", "target", "start" (the frame of the
//! original's file the plate starts at), "frames", "head", "tail" (the handles the plate
//! has), "first" (the number its first frame has in the app), "original" ({"clip",
//! "track"}), "versions" ([{"clip", "name", "file"}]), "playing" (0 the original, n the
//! nth version), "script_mark" (for each app, a mark of its script as it was written here: one in the
//! folder without it has been worked in and is left alone), "lead" (how far the original's source time is ahead of a version's, in
//! flicks, kept when a version is first played: the way back to a multicam, whose time
//! is its group's)}.
//!
//! A child module of the controller, so it reaches its insides.

use text::tx;
use std::collections::BTreeMap;
use std::path::{Path, PathBuf};
use std::process::Command;
use std::sync::Mutex;

use anyhow::{Context, Result, anyhow, bail, ensure};
use api::v1;
use serde_json::{Value, json};
use timeline::{Change, Item, Source, TrackKind};

use super::Controller;

pub const SHOT: &str = "editbrain.shot";
/// On a version's clip: {"name", "folder", "version"}.
pub const SHOT_OF: &str = "editbrain.shot_of";
/// On a version's clip: the script that made it, kept in the project: {"file" (the
/// project's file id), "name", "app" ("nuke" or "fusion")}.
pub const SCRIPT: &str = "editbrain.shot_script";
/// A script larger than this is not kept (one is text; this is far past any).
const SCRIPT_MOST: u64 = 64 << 20;
/// The bin versions' clips go in when no bin is given and the original's is not known.
pub const BIN: &str = "Shots";
/// A bin's stacks, as its view keeps them: [{"ids": [top, ...], "name"}].
const STACKS: &str = "bin.stacks";
/// Where a bin's frames sit, in its view: {"<id>": place}.
const PLACES: &str = "bin.places";
/// The number a plate's first frame has in the app, as compositors count shots.
const FIRST: i64 = 1001;
const HANDLES: u32 = 8;
/// Results are movie files of these kinds.
const MOVIES: &[&str] = &["mov", "mxf", "mp4"];

/// The preference for how a plate goes out when SendShot does not say: "movie" or "exr".
pub const PLATE: &str = "shots.plate";

/// A result that is an image sequence, being read into a movie aside (None), read
/// (the movie), or failed (why), by the sequence's folder: (the shot's item, the bin
/// asked for, how it stands).
type Reading = (u64, u64, Option<std::result::Result<PathBuf, String>>);
static READING: Mutex<BTreeMap<String, Reading>> = Mutex::new(BTreeMap::new());

/// Plates being cut out (None) and those that failed (why), by the plate's path.
static WORK: Mutex<BTreeMap<String, Option<String>>> = Mutex::new(BTreeMap::new());

/// A shot's result on its way in (an ingest into a bin): the item to play it.
pub(super) struct ShotJob {
    pub item: u64,
    pub name: String,
    /// The result as the artist made it: what the version says it is of.
    pub file: String,
    /// A movie read from an image sequence for the ingest: removed once it is in.
    pub made: Option<PathBuf>,
    /// The result's stamp as it was taken (`stamp`).
    pub stamp: Value,
}

/// The item properties that are a matte or an effect whole: what a compositing app has
/// done already to a finished shot, so the item does not do it again to a version.
const LOOK_PROPS: [&str; 4] = [crate::matte::MATTE, crate::automask::PICTURES, crate::ofx_glue::OFX, crate::paint::PAINT];

/// The settings of an item's Transform and compositing (COMPOSITE) that are its effects,
/// mask and track matte; the rest (where it sits, how it lands) stays with the item.
fn look_setting(k: &str) -> bool {
    k == "effects" || k.starts_with("mask_") || k == "matte_track" || k == "matte"
}

/// The keyframes of those.
fn look_key(k: &str) -> bool {
    k.starts_with("matte.") || k.starts_with("mask_") || k.starts_with("effect.")
}

/// A map property as JSON's object (empty without one).
fn map_of(it: &Item, key: &str) -> serde_json::Map<String, Value> {
    it.props.get(key).and_then(|v| serde_json::to_value(v).ok()).and_then(|j| j.as_object().cloned()).unwrap_or_default()
}

/// A map property set from JSON's object (gone when empty).
fn set_map(it: &mut Item, key: &str, m: serde_json::Map<String, Value>) {
    match serde_json::from_value(Value::Object(m.clone())) {
        Ok(v) if !m.is_empty() => it.props.insert(key.into(), v),
        _ => it.props.remove(key),
    };
}

/// An item's look taken off it: its mattes, mask, effects and their keyframes, as
/// {"props", "composite", "keys"}. Its correction, Transform and speed stay.
fn take_look(it: &mut Item) -> Value {
    let mut props = serde_json::Map::new();
    for k in LOOK_PROPS {
        if let Some(j) = it.props.remove(k).and_then(|v| serde_json::to_value(v).ok()) {
            props.insert(k.into(), j);
        }
    }
    let mut split = |key: &str, mine: fn(&str) -> bool| {
        let (held, kept): (serde_json::Map<_, _>, serde_json::Map<_, _>) = map_of(it, key).into_iter().partition(|(k, _)| mine(k));
        set_map(it, key, kept);
        held
    };
    let composite = split(timeline::clip::COMPOSITE, look_setting);
    let keys = split(timeline::keys::KEYS, look_key);
    json!({"props": props, "composite": composite, "keys": keys})
}

/// A look put on an item that has none of its own (`take_look` first).
fn put_look(it: &mut Item, look: &Value) {
    for (k, j) in look["props"].as_object().into_iter().flatten() {
        if let Ok(v) = serde_json::from_value(j.clone()) {
            it.props.insert(k.clone(), v);
        }
    }
    for (key, part) in [(timeline::clip::COMPOSITE, "composite"), (timeline::keys::KEYS, "keys")] {
        let mut m = map_of(it, key);
        m.extend(look[part].as_object().cloned().unwrap_or_default());
        set_map(it, key, m);
    }
}

/// Whether a look has a matte to send with a shot: a drawn, keyed or automatic source
/// (a track matte is another track's picture, not this clip's), or the item's one mask.
fn look_has_matte(look: &Value) -> bool {
    let sources = look["props"][crate::matte::MATTE]["sources"].as_array().is_some_and(|l| l.iter().any(|s| s["kind"] != "track"));
    sources || look["composite"]["mask_shape"].as_str().is_some_and(|s| s != "none")
}

/// A shot's matte frames: `matte/<name>_matte.%04d.png`, numbered as the plate is.
fn matte_frames(folder: &Path, name: &str) -> PathBuf {
    let stem = ingest::names::file_stem(&safe(name), "shot");
    folder.join("matte").join(format!("{stem}_matte.%04d.png"))
}

/// A matte's picture written as 16-bit gray PNG frames, numbered from FIRST: white where
/// the item is kept, black where it is not.
fn write_matte(gpu: std::sync::Arc<compositor::Gpu>, pic: &crate::output::Picture, pattern: &Path) -> Result<()> {
    use std::io::Write;
    let (w, h) = pic.size;
    let px = (w * h) as usize;
    let frames: Vec<i64> = (pic.from..pic.to).collect();
    let mut child = Command::new("ffmpeg")
        .args(["-hide_banner", "-loglevel", "error", "-nostats", "-y", "-f", "rawvideo", "-pix_fmt", "gray16le", "-s", &format!("{w}x{h}"), "-i", "pipe:0"])
        .args(["-c:v", "png", "-pix_fmt", "gray16be", "-start_number", &FIRST.to_string(), "-f", "image2"])
        .arg(pattern)
        .stdin(std::process::Stdio::piped())
        .stdout(std::process::Stdio::null())
        .stderr(std::process::Stdio::piped())
        .spawn()
        .context(tx!("starting ffmpeg"))?;
    let mut stdin = child.stdin.take().expect("stdin");
    let mut gray = vec![0u8; px * 2];
    let drawn = crate::output_picture::stills(gpu, pic, &frames, || Ok(()), |_, planes| {
        // The green plane of full-range 10-bit R'G'B' (a matte's three are one), as 16 bits.
        for i in 0..px {
            let v = u16::from_le_bytes([planes[i * 2], planes[i * 2 + 1]]).min(1023) as u32;
            gray[i * 2..i * 2 + 2].copy_from_slice(&(((v * 65535 * 2 + 1023) / (1023 * 2)) as u16).to_le_bytes());
        }
        stdin.write_all(&gray).context(tx!("writing a matte frame"))
    });
    drop(stdin);
    let out = child.wait_with_output()?;
    drawn?;
    ensure!(out.status.success(), tx!("ffmpeg: {stderr}", stderr = String::from_utf8_lossy(&out.stderr).trim()));
    ensure!(frame_file(pattern, FIRST + frames.len() as i64 - 1).exists(), tx!("{frames} frames were asked for and not all were written", frames = frames.len()));
    Ok(())
}

/// A shot's name as its folder and its files have it: a name every system takes, with no
/// spaces (a script's paths are read by other programs).
fn safe(name: &str) -> String {
    ingest::names::file_stem(name, "shot").replace(' ', "_")
}

/// A shot's files, each named from `safe`.
fn plate_file(folder: &Path, name: &str) -> PathBuf {
    let stem = ingest::names::file_stem(&safe(name), "shot");
    folder.join("plate").join(format!("{stem}_plate.mov"))
}

fn result_file(folder: &Path, name: &str, version: usize) -> PathBuf {
    let stem = ingest::names::file_stem(&safe(name), "shot");
    folder.join("result").join(format!("{stem}_v{version:03}.mov"))
}

/// A plate as an image sequence: its files' pattern ("%04d" where the frame's number is).
fn plate_frames(folder: &Path, name: &str) -> PathBuf {
    let stem = ingest::names::file_stem(&safe(name), "shot");
    folder.join("plate").join(format!("{stem}_plate.%04d.exr"))
}

/// A result as an image sequence: a folder of its own in `result`, its files' pattern.
fn result_frames(folder: &Path, name: &str, version: usize) -> PathBuf {
    let stem = ingest::names::file_stem(&safe(name), "shot");
    folder.join("result").join(format!("{stem}_v{version:03}")).join(format!("{stem}_v{version:03}.%04d.exr"))
}

/// Frame `n`'s file of a sequence's pattern.
fn frame_file(pattern: &Path, n: i64) -> PathBuf {
    PathBuf::from(pattern.to_string_lossy().replace("%04d", &format!("{n:04}")))
}

/// The zscale filter's name for a Y'CbCr matrix by its code. (zscale, not scale: FFmpeg's
/// own scaler lands half an 8-bit code low on the way to float.)
fn matrix_name(code: u64) -> &'static str {
    match code {
        5 => "470bg",
        6 => "170m",
        9 => "2020_ncl",
        _ => "709",
    }
}

/// The plate as an image sequence: frames [from, from + n) of `media` as OpenEXR files
/// of 16-bit half floats, numbered from FIRST, holding the picture's own coded R'G'B'
/// (the file's values, unpacked: no transfer undone, no primaries changed).
fn cut_frames(media: &Path, from: i64, n: i64, rate: (i64, i64), pix_fmt: &str, matrix: u64, pattern: &Path) -> Result<()> {
    let dir = pattern.parent().context(tx!("the plate's folder"))?;
    let part = dir.join("part");
    let _ = std::fs::remove_dir_all(&part);
    std::fs::create_dir_all(&part)?;
    let rgb = pix_fmt.starts_with("gbr") || pix_fmt.starts_with("rgb");
    let chain = if rgb { "format=gbrpf32le".to_string() } else { format!("zscale=rangein=limited:range=full:matrixin={}:matrix=gbr,format=gbrpf32le", matrix_name(matrix)) };
    let out = Command::new("ffmpeg")
        .args(["-v", "error", "-nostdin", "-y", "-ss", &seek_time(from, rate), "-i"])
        .arg(media)
        .args(["-frames:v", &n.to_string(), "-map", "0:v:0", "-an", "-vf", &chain, "-compression", "zip1", "-format", "half", "-start_number", &FIRST.to_string()])
        .arg(part.join(pattern.file_name().context(tx!("the plate's name"))?))
        .output()
        .context(tx!("starting ffmpeg"))?;
    let done = (|| -> Result<()> {
        ensure!(out.status.success(), tx!("ffmpeg: {stderr}", stderr = String::from_utf8_lossy(&out.stderr).trim()));
        let made = std::fs::read_dir(&part)?.flatten().count() as i64;
        ensure!(made == n, tx!("{made} frames written, not {n}"));
        for old in frames_in(dir) {
            let _ = std::fs::remove_file(old);
        }
        for f in std::fs::read_dir(&part)?.flatten() {
            std::fs::rename(f.path(), dir.join(f.file_name()))?;
        }
        Ok(())
    })();
    let _ = std::fs::remove_dir_all(&part);
    done
}

/// The OpenEXR files in a folder, in order.
fn frames_in(dir: &Path) -> Vec<PathBuf> {
    let mut found: Vec<PathBuf> = std::fs::read_dir(dir).into_iter().flatten().flatten().map(|e| e.path()).filter(|p| p.extension().and_then(|x| x.to_str()).is_some_and(|x| x.eq_ignore_ascii_case("exr"))).collect();
    found.sort();
    found
}

/// A sequence's files as FFmpeg reads them: their pattern and the first's number. None
/// if they are not one run of numbered files of one name.
fn sequence_of(files: &[PathBuf]) -> Option<(PathBuf, i64)> {
    let split = |p: &Path| -> Option<(String, String)> {
        let stem = p.file_stem()?.to_str()?.to_string();
        let digits = stem.chars().rev().take_while(|c| c.is_ascii_digit()).count();
        (digits > 0).then(|| (stem[..stem.len() - digits].to_string(), stem[stem.len() - digits..].to_string()))
    };
    let (head, first) = split(files.first()?)?;
    let start: i64 = first.parse().ok()?;
    for (k, f) in files.iter().enumerate() {
        let (h, d) = split(f)?;
        if h != head || d.len() != first.len() || d.parse::<i64>().ok()? != start + k as i64 {
            return None;
        }
    }
    Some((files[0].with_file_name(format!("{head}%0{}d.exr", first.len())), start))
}

/// Whether the frames at `pattern` (from `start`) carry alpha that is not opaque
/// throughout: looked at in 8 bits, every frame, so a sequence written with an alpha
/// channel that is all ones (as many apps write) is read as picture alone.
fn frames_have_alpha(pattern: &Path, start: i64) -> bool {
    let first = frame_file(pattern, start);
    if !ingest::probe::probe(&first).ok().and_then(|p| p.video).is_some_and(|v| v.has_alpha()) {
        return false;
    }
    let out = Command::new("ffmpeg")
        .args(["-v", "error", "-nostdin", "-start_number", &start.to_string(), "-i"])
        .arg(pattern)
        .args(["-vf", "alphaextract,format=gray,signalstats,metadata=print:key=lavfi.signalstats.YMIN:file=-", "-f", "null", "-"])
        .output();
    let Ok(out) = out else { return true };
    let text = String::from_utf8_lossy(&out.stdout);
    let mins: Vec<f64> = text.lines().filter_map(|l| l.strip_prefix("lavfi.signalstats.YMIN=")?.trim().parse().ok()).collect();
    // Not told: taken to have alpha, which ingest looks at again to the bit.
    !out.status.success() || mins.is_empty() || mins.iter().any(|m| *m < 255.0)
}

/// Whether this machine's FFmpeg packs alpha into the picture's limited range when it
/// converts full-range frames to it (FFmpeg 6 does; 7 and later leave alpha alone): asked
/// of it once, by converting one opaque frame the way `read_frames` does and reading its
/// alpha back. Not told (FFmpeg would not run): taken as left alone.
fn alpha_packed() -> bool {
    static PACKED: std::sync::OnceLock<bool> = std::sync::OnceLock::new();
    *PACKED.get_or_init(|| {
        let out = Command::new("ffmpeg")
            .args(["-v", "error", "-nostdin", "-f", "lavfi", "-i", "color=c=white:s=16x16,format=gbrapf32le", "-frames:v", "1"])
            .args(["-vf", "zscale=rangein=full:range=limited:matrix=709,format=yuva444p16le,alphaextract,format=gray16le"])
            .args(["-color_range", "tv", "-f", "rawvideo", "-"])
            .output();
        match out {
            Ok(o) if o.status.success() && o.stdout.len() >= 2 => u16::from_le_bytes([o.stdout[0], o.stdout[1]]) < 65000,
            _ => false,
        }
    })
}

/// A result's image sequence read into a movie the library takes: DNxHR 444 of 10 bits,
/// the files' values packed as the plate's are (its Y'CbCr, its tags). Frames with alpha
/// are read into a lossless movie of 16 bits that keeps it (FFV1), which ingest makes
/// the picture and its alpha element from: the picture's values packed the same way,
/// the alpha as the files have it (where this FFmpeg packs it into the picture's range with
/// the picture, it is spread back over the whole range after: `alpha_packed`).
fn read_frames(pattern: &Path, start: i64, rate: (i64, i64), color: (u64, u64, u64), movie: &Path) -> Result<()> {
    let part = movie.with_extension("part.mov");
    let alpha = frames_have_alpha(pattern, start);
    let chain = if alpha {
        let spread = if alpha_packed() { ",lutyuv=a='clip((val-4096)*65535/56064,0,65535)'" } else { "" };
        format!("zscale=rangein=full:range=limited:matrix={},format=yuva444p16le{spread}", matrix_name(color.2))
    } else {
        format!("zscale=rangein=full:range=limited:matrix={},format=yuv444p10le", matrix_name(color.2))
    };
    let codec: &[&str] = if alpha { &["-c:v", "ffv1", "-level", "3"] } else { &["-c:v", "dnxhd", "-profile:v", "dnxhr_444"] };
    let tag = |c: u64| c.to_string();
    let out = Command::new("ffmpeg")
        .args(["-v", "error", "-nostdin", "-y", "-framerate", &format!("{}/{}", rate.0, rate.1), "-start_number", &start.to_string(), "-i"])
        .arg(pattern)
        .args(["-vf", &chain])
        .args(codec)
        .args(["-color_primaries", &tag(color.0), "-color_trc", &tag(color.1), "-colorspace", &tag(color.2), "-color_range", "tv", "-f", "mov"])
        .arg(&part)
        .output()
        .context(tx!("starting ffmpeg"))?;
    if !out.status.success() {
        let _ = std::fs::remove_file(&part);
        bail!(tx!("ffmpeg: {stderr}", stderr = String::from_utf8_lossy(&out.stderr).trim()));
    }
    std::fs::rename(&part, movie)?;
    Ok(())
}

// A render does not save the script it renders, so a result could be taken with the
// script on disk still as it was sent. Nuke's Write copies the script beside its result
// as the render starts, named for the result (a movie's "<result>.nk", a sequence's
// folder's "<folder>.nk"): what made the result, whether the artist saved or not, and
// under whatever name. scriptSaveToTemp writes a copy without the open script being
// saved or renamed. No path is named: the result's is read from the node, so a script
// versioned up or moved copies beside its own result. A copy that cannot be written
// never stops the render.
//
// Fusion runs no script of a tool's at a render (tried in Fusion Studio 21), so its copy
// is made as the result is taken: Fusion Studio, if it is running, is asked through its
// own script runner (fuscript, beside its program) for the open composition whose Saver
// writes this result: its tools as they stand (CopySettings), its ranges and its frame
// format, written beside the result as "<result>.comp". The composition as it stands
// open then, saved or not. (SaveCopyAs is not used: it puts up a Save dialog and waits,
// whatever path it is given.) Fusion not running, the
// composition closed, or no fuscript: no copy, and the folder's composition is kept.
const FUSION_COPY: &str = r#"local fusion = bmd.scriptapp("Fusion")
if not fusion then return end
local want = (string.gsub(os.getenv("EDITBRAIN_RESULT"), "\\", "/"))
local frames = os.getenv("EDITBRAIN_FRAMES") == "1"
for _, comp in pairs(fusion:GetCompList()) do
  for _, tool in pairs(comp:GetToolList(false, "Saver")) do
    local ok, clip = pcall(function() return tool:GetInput("Clip") end)
    if ok and type(clip) == "string" then
      clip = (string.gsub(clip, "\\", "/"))
      if frames then clip = (string.gsub(clip, "/[^/]*$", "")) end
      if clip == want then
        local tools = bmd.writestring(comp:CopySettings(comp:GetToolList(false)))
        local a = comp:GetAttrs()
        local head = "Composition {\n\tCurrentTime = " .. a.COMPN_RenderStart .. ",\n\tRenderRange = { " .. a.COMPN_RenderStart .. ", " .. a.COMPN_RenderEnd .. " },\n\tGlobalRange = { " .. a.COMPN_GlobalStart .. ", " .. a.COMPN_GlobalEnd .. " },\n"
        local got, format = pcall(function() return comp:GetPrefs("Comp.FrameFormat") end)
        if got and type(format) == "table" then
          head = head .. "\tPrefs = { Comp = { FrameFormat = " .. bmd.writestring(format) .. ", }, },\n"
        end
        local out = io.open(os.getenv("EDITBRAIN_COPY"), "w")
        out:write(head .. (string.gsub(tools, "^%s*{%s*", "\t", 1)))
        out:close()
        return
      end
    end
  end
end
"#;
/// How long Fusion is waited for when asked for a copy: it may be busy rendering.
const FUSION_WAIT: std::time::Duration = std::time::Duration::from_secs(8);

/// Fusion's script runner: beside the program `given` (Settings ▸ Output ▸ Fusion), else
/// in the newest Fusion folder its installer makes.
fn fuscript(given: Option<&str>) -> Option<PathBuf> {
    let name = if cfg!(windows) { "fuscript.exe" } else { "fuscript" };
    let beside = |program: &Path| program.parent().map(|d| d.join(name)).filter(|p| p.is_file());
    if let Some(g) = given.map(str::trim).filter(|g| !g.is_empty()) {
        return beside(Path::new(g));
    }
    let (top, starts, inside): (&str, &str, &str) = if cfg!(windows) {
        ("C:/Program Files/Blackmagic Design", "Fusion ", "")
    } else if cfg!(target_os = "macos") {
        ("/Applications", "Blackmagic Fusion ", "Fusion.app/Contents/MacOS")
    } else {
        ("/opt/BlackmagicDesign", "Fusion", "")
    };
    let mut found: Vec<PathBuf> = std::fs::read_dir(top)
        .ok()?
        .flatten()
        .filter(|e| e.file_name().to_string_lossy().strip_prefix(starts).is_some_and(|rest| rest.starts_with(|c: char| c.is_ascii_digit())))
        .map(|e| e.path().join(inside).join(name))
        .filter(|p| p.is_file())
        .collect();
    found.sort();
    found.pop()
}

/// The copy of the open composition that writes `result` (a movie's file, or an image
/// sequence's folder), asked of a running Fusion Studio (see FUSION_COPY): where it is,
/// if one was made now.
fn fusion_copy(runner: &Path, result: &Path) -> Option<PathBuf> {
    let name = if result.is_dir() { result.file_name() } else { result.file_stem() }?.to_string_lossy().into_owned();
    let copy = result.with_file_name(format!("{name}.comp"));
    let asked = std::time::SystemTime::now();
    let script = std::env::temp_dir().join(format!("editbrain_fusion_copy_{}.lua", std::process::id()));
    std::fs::write(&script, FUSION_COPY).ok()?;
    let run = Command::new(runner)
        .arg("-l")
        .arg("lua")
        .arg(&script)
        .env("EDITBRAIN_RESULT", result)
        .env("EDITBRAIN_FRAMES", if result.is_dir() { "1" } else { "0" })
        .env("EDITBRAIN_COPY", &copy)
        .stdin(std::process::Stdio::null())
        .stdout(std::process::Stdio::null())
        .stderr(std::process::Stdio::null())
        .spawn();
    if let Ok(mut child) = run {
        let t0 = std::time::Instant::now();
        while matches!(child.try_wait(), Ok(None)) {
            if t0.elapsed() > FUSION_WAIT {
                let _ = child.kill();
                break;
            }
            std::thread::sleep(std::time::Duration::from_millis(20));
        }
        let _ = child.wait();
    }
    let _ = std::fs::remove_file(&script);
    let made = copy.metadata().and_then(|m| m.modified()).is_ok_and(|t| t >= asked.checked_sub(std::time::Duration::from_secs(2)).unwrap_or(asked));
    made.then_some(copy)
}
const NUKE_COPY_MOVIE: &str = r"import os\ntry:\n p = nuke.thisNode().knob('file').value()\n os.makedirs(os.path.dirname(p), exist_ok=True)\n nuke.scriptSaveToTemp(os.path.splitext(p)\[0\] + '.nk')\nexcept Exception:\n pass";
const NUKE_COPY_FRAMES: &str = r"import os\ntry:\n p = os.path.dirname(nuke.thisNode().knob('file').value())\n os.makedirs(os.path.dirname(p), exist_ok=True)\n nuke.scriptSaveToTemp(p + '.nk')\nexcept Exception:\n pass";

/// The copy of its script a result's render left beside it (see NUKE_COPY_MOVIE), and
/// its app: `result` a movie's file or an image sequence's folder.
fn script_beside(result: &Path) -> Option<(&'static str, PathBuf)> {
    let name = if result.is_dir() { result.file_name() } else { result.file_stem() }?.to_string_lossy().into_owned();
    let written = |p: &Path| p.metadata().ok().and_then(|m| m.modified().ok());
    // Nuke's is written as its render starts. A composition's is written when its result
    // is taken: one older than the result is of a result of that name before this one.
    let newest = if result.is_dir() { frames_in(result).iter().filter_map(|f| written(f)).max() } else { written(result) };
    [("nuke", "nk"), ("fusion", "comp")]
        .into_iter()
        .map(|(app, ext)| (app, result.with_file_name(format!("{name}.{ext}"))))
        .find(|(app, p)| p.is_file() && (*app == "nuke" || written(p) >= newest))
}

fn script_file(folder: &Path, name: &str, target: &str) -> Option<PathBuf> {
    let stem = ingest::names::file_stem(&safe(name), "shot");
    match target {
        "nuke" => Some(folder.join(format!("{stem}.nk"))),
        "fusion" => Some(folder.join(format!("{stem}.comp"))),
        _ => None,
    }
}

/// Seconds, to the microsecond nearest, of frame `n` at `rate`: what FFmpeg's -ss takes.
/// To the nearest and not below: a copied range starts at the frame whose time this is,
/// and FFmpeg counts a frame's time to the nearest microsecond too.
fn seek_time(n: i64, rate: (i64, i64)) -> String {
    let us = (n as i128 * rate.1 as i128 * 1_000_000 + rate.0 as i128 / 2) / rate.0 as i128;
    format!("{}.{:06}", us / 1_000_000, us % 1_000_000)
}

/// The plate: frames [from, from + n) of `media`, copied.
fn cut_plate(media: &Path, from: i64, n: i64, rate: (i64, i64), timecode: &str, plate: &Path) -> Result<()> {
    let part = plate.with_extension("part.mov");
    let out = Command::new("ffmpeg")
        .args(["-v", "error", "-nostdin", "-y", "-ss", &seek_time(from, rate), "-i"])
        .arg(media)
        .args(["-frames:v", &n.to_string(), "-map", "0:v:0", "-c", "copy", "-an", "-timecode", timecode, "-f", "mov"])
        .arg(&part)
        .output()
        .context(tx!("starting ffmpeg"))?;
    ensure!(out.status.success(), tx!("ffmpeg: {stderr}", stderr = String::from_utf8_lossy(&out.stderr).trim()));
    // Proved, not trusted: as many frames, the first and the last the original's own bytes.
    let check = (|| -> Result<()> {
        use platform::fs::ReadAt;
        let (a, b) = (ingest::mov::video_index(media)?, ingest::mov::video_index(&part)?);
        ensure!(b.offsets.len() as i64 == n, tx!("{offsets} frames copied, not {n}", offsets = b.offsets.len()));
        let (fa, fb) = (std::fs::File::open(media)?, std::fs::File::open(&part)?);
        for k in [0, n - 1] {
            let (i, j) = ((from + k) as usize, k as usize);
            ensure!(a.sizes[i] == b.sizes[j], tx!("frame {k} is not the original's"));
            let (mut x, mut y) = (vec![0u8; a.sizes[i] as usize], vec![0u8; b.sizes[j] as usize]);
            fa.read_exact_at(&mut x, a.offsets[i])?;
            fb.read_exact_at(&mut y, b.offsets[j])?;
            ensure!(x == y, tx!("frame {k} is not the original's"));
        }
        Ok(())
    })();
    if let Err(e) = check {
        let _ = std::fs::remove_file(&part);
        return Err(e);
    }
    std::fs::rename(&part, plate)?;
    Ok(())
}

/// A Nuke script: the plate read and the result written as they are coded (raw), so
/// nothing is converted that the artist did not ask for.
fn nuke_script(s: &Value) -> String {
    let mut out = nuke_plain(s);
    // The item's matte, beside the plate: a Read to join where the work wants it.
    if let Some(m) = s["matte"].as_str() {
        let (n, w, h) = (s["frames"].as_i64().unwrap_or(0), s["size"][0].as_i64().unwrap_or(0), s["size"][1].as_i64().unwrap_or(0));
        let last = FIRST + n - 1;
        out.push_str(&format!(
            "Read {{\n inputs 0\n file \"{file}\"\n format \"{w} {h} 0 0 {w} {h} 1 {name}\"\n first {FIRST}\n last {last}\n origfirst {FIRST}\n origlast {last}\n origset true\n raw true\n name Matte\n label \"the clip's matte from editbrain\\nwhite: kept\"\n xpos 220\n ypos 0\n}}\n",
            file = m.replace('\\', "/").replace('"', "\\\""),
            name = safe(s["name"].as_str().unwrap_or("shot")),
        ));
    }
    out
}

fn nuke_plain(s: &Value) -> String {
    let (n, fps) = (s["frames"].as_i64().unwrap_or(0), s["rate"][0].as_f64().unwrap_or(24.0) / s["rate"][1].as_f64().unwrap_or(1.0));
    let (w, h) = (s["size"][0].as_i64().unwrap_or(0), s["size"][1].as_i64().unwrap_or(0));
    let last = FIRST + n - 1;
    let q = |p: &Value| p.as_str().unwrap_or_default().replace('\\', "/").replace('"', "\\\"");
    if s["plate_format"] == "exr" {
        // An image sequence is numbered as the shot is: no offset to say, and the Write's
        // files are half floats, each frame's lines zipped alone (any app reads them).
        return format!(
            "#! nuke\nversion 13.0 v1\nRoot {{\n inputs 0\n name \"{script}\"\n frame {FIRST}\n first_frame {FIRST}\n last_frame {last}\n lock_range true\n fps {fps}\n format \"{w} {h} 0 0 {w} {h} 1 {name}\"\n}}\n\
             Read {{\n inputs 0\n file \"{plate}\"\n format \"{w} {h} 0 0 {w} {h} 1 {name}\"\n first {FIRST}\n last {last}\n origfirst {FIRST}\n origlast {last}\n origset true\n raw true\n name Plate\n xpos 0\n ypos 0\n}}\n\
             Write {{\n file \"{result}\"\n file_type exr\n datatype \"16 bit half\"\n compression \"Zip (1 scanline)\"\n raw true\n first {FIRST}\n last {last}\n use_limit true\n create_directories true\n beforeRender \"{NUKE_COPY_FRAMES}\"\n name Result\n xpos 0\n ypos 120\n}}\n",
            script = q(&s["script"]),
            name = safe(s["name"].as_str().unwrap_or("shot")),
            plate = q(&s["plate"]),
            result = q(&s["result"]),
        );
    }
    // A movie's Read gives its range as the file's own (1 to n) though it starts at 1001,
    // and Nuke's render box offers the range the Write is given: all of it outside the
    // Write's own limit, so nothing was rendered ("disabled for all the frames"). The
    // FrameRange over the Write says the shot's frames.
    format!(
        "#! nuke\nversion 13.0 v1\nRoot {{\n inputs 0\n name \"{script}\"\n frame {FIRST}\n first_frame {FIRST}\n last_frame {last}\n lock_range true\n fps {fps}\n format \"{w} {h} 0 0 {w} {h} 1 {name}\"\n}}\n\
         Read {{\n inputs 0\n file \"{plate}\"\n format \"{w} {h} 0 0 {w} {h} 1 {name}\"\n first 1\n last {n}\n origfirst 1\n origlast {n}\n origset true\n frame_mode \"start at\"\n frame {FIRST}\n raw true\n name Plate\n xpos 0\n ypos 0\n}}\n\
         FrameRange {{\n first_frame {FIRST}\n last_frame {last}\n name ShotRange\n label \"the shot's frames: keep above Result\"\n xpos 0\n ypos 60\n}}\n\
         Write {{\n file \"{result}\"\n file_type mov\n mov64_codec appr\n mov_prores_codec_profile \"{profile}\"\n mov64_ycbcr_matrix_type \"{matrix}\"\n raw true\n first {FIRST}\n last {last}\n use_limit true\n create_directories true\n beforeRender \"{NUKE_COPY_MOVIE}\"\n name Result\n xpos 0\n ypos 120\n}}\n",
        script = q(&s["script"]),
        // Named, for a Write read from a script has Nuke's oldest default (MPEG-4, 4:2:0):
        // ProRes at the plate's depth, its Y'CbCr the plate's.
        profile = if s["pix_fmt"].as_str().is_some_and(|f| f.contains("444") || f.contains("12") || f.starts_with("gbr") || f.starts_with("rgb")) { "ProRes 4:4:4:4 XQ 12-bit" } else { "ProRes 4:2:2 HQ 10-bit" },
        matrix = match s["color"]["matrix"].as_u64() { Some(1) => "Rec 709", Some(5 | 6) => "Rec 601", _ => "Auto" },
        name = safe(s["name"].as_str().unwrap_or("shot")),
        plate = q(&s["plate"]),
        result = q(&s["result"]),
    )
}

/// A Fusion composition: a Loader of the plate into a Saver of the result.
fn fusion_comp(s: &Value) -> String {
    let out = fusion_plain(s);
    // The item's matte, beside the plate: a Loader to join where the work wants it.
    let Some(m) = s["matte"].as_str() else { return out };
    let n = s["frames"].as_i64().unwrap_or(0);
    let file = m.replace("%04d", &format!("{FIRST:04}")).replace('\\', "\\\\").replace('"', "\\\"");
    let tool = format!(
        "\t\tMatte = Loader {{\n\t\t\tClips = {{\n\t\t\t\tClip {{\n\t\t\t\t\tID = \"Clip1\",\n\t\t\t\t\tFilename = \"{file}\",\n\t\t\t\t\tFormatID = \"PNGFormat\",\n\t\t\t\t\tStartFrame = {FIRST},\n\t\t\t\t\tLength = {n},\n\t\t\t\t\tTrimIn = 0,\n\t\t\t\t\tTrimOut = {trim},\n\t\t\t\t\tGlobalStart = {FIRST},\n\t\t\t\t\tGlobalEnd = {last},\n\t\t\t\t}},\n\t\t\t}},\n\t\t\tComments = \"the clip's matte from editbrain: white is kept\",\n\t\t\tViewInfo = OperatorInfo {{ Pos = {{ 0, 66 }} }},\n\t\t}},\n",
        trim = n - 1,
        last = FIRST + n - 1,
    );
    // Before the Saver, among the tools.
    match out.find("\t\tResult = Saver {") {
        Some(at) => format!("{}{}{}", &out[..at], tool, &out[at..]),
        None => out,
    }
}

fn fusion_plain(s: &Value) -> String {
    let n = s["frames"].as_i64().unwrap_or(0);
    let fps = s["rate"][0].as_f64().unwrap_or(24.0) / s["rate"][1].as_f64().unwrap_or(1.0);
    let (w, h) = (s["size"][0].as_i64().unwrap_or(0), s["size"][1].as_i64().unwrap_or(0));
    let last = FIRST + n - 1;
    let q = |p: &Value| p.as_str().unwrap_or_default().replace('\\', "\\\\").replace('"', "\\\"");
    if s["plate_format"] == "exr" {
        // Fusion names a sequence by one of its files: the plate's first, and for the
        // Saver a name whose number it puts each frame's in place of.
        let first = |p: &Value| q(&json!(p.as_str().unwrap_or_default().replace("%04d", &format!("{FIRST:04}"))));
        let zero = |p: &Value| q(&json!(p.as_str().unwrap_or_default().replace("%04d", "0000")));
        return format!(
            "Composition {{\n\tCurrentTime = {FIRST},\n\tRenderRange = {{ {FIRST}, {last} }},\n\tGlobalRange = {{ {FIRST}, {last} }},\n\
             \tPrefs = {{\n\t\tComp = {{\n\t\t\tFrameFormat = {{ Width = {w}, Height = {h}, Rate = {fps}, }},\n\t\t}},\n\t}},\n\
             \tTools = ordered() {{\n\
             \t\tPlate = Loader {{\n\t\t\tClips = {{\n\t\t\t\tClip {{\n\t\t\t\t\tID = \"Clip1\",\n\t\t\t\t\tFilename = \"{plate}\",\n\t\t\t\t\tFormatID = \"OpenEXRFormat\",\n\t\t\t\t\tStartFrame = {FIRST},\n\t\t\t\t\tLength = {n},\n\t\t\t\t\tTrimIn = 0,\n\t\t\t\t\tTrimOut = {trim},\n\t\t\t\t\tGlobalStart = {FIRST},\n\t\t\t\t\tGlobalEnd = {last},\n\t\t\t\t}},\n\t\t\t}},\n\
             \t\t\tViewInfo = OperatorInfo {{ Pos = {{ 0, 0 }} }},\n\t\t}},\n\
             \t\tResult = Saver {{\n\t\t\tInputs = {{\n\t\t\t\tClip = Input {{\n\t\t\t\t\tValue = Clip {{\n\t\t\t\t\t\tFilename = \"{result}\",\n\t\t\t\t\t\tFormatID = \"OpenEXRFormat\",\n\t\t\t\t\t\tLength = 0,\n\t\t\t\t\t\tSaved = true,\n\t\t\t\t\t}},\n\t\t\t\t}},\n\
             \t\t\t\tCreateDir = Input {{ Value = 1, }},\n\t\t\t\tOutputFormat = Input {{ Value = FuID {{ \"OpenEXRFormat\" }}, }},\n\t\t\t\t[\"OpenEXRFormat.Depth\"] = Input {{ Value = 1, }},\n\t\t\t\tInput = Input {{\n\t\t\t\t\tSourceOp = \"Plate\",\n\t\t\t\t\tSource = \"Output\",\n\t\t\t\t}},\n\t\t\t}},\n\t\t\tViewInfo = OperatorInfo {{ Pos = {{ 220, 0 }} }},\n\t\t}},\n\t}},\n}}\n",
            plate = first(&s["plate"]),
            result = zero(&s["result"]),
            trim = n - 1,
        );
    }
    format!(
        "Composition {{\n\tCurrentTime = {FIRST},\n\tRenderRange = {{ {FIRST}, {last} }},\n\tGlobalRange = {{ {FIRST}, {last} }},\n\
         \tPrefs = {{\n\t\tComp = {{\n\t\t\tFrameFormat = {{ Width = {w}, Height = {h}, Rate = {fps}, }},\n\t\t}},\n\t}},\n\
         \tTools = ordered() {{\n\
         \t\tPlate = Loader {{\n\t\t\tClips = {{\n\t\t\t\tClip {{\n\t\t\t\t\tID = \"Clip1\",\n\t\t\t\t\tFilename = \"{plate}\",\n\t\t\t\t\tFormatID = \"QuickTimeMovies\",\n\t\t\t\t\tLength = {n},\n\t\t\t\t\tTrimIn = 0,\n\t\t\t\t\tTrimOut = {trim},\n\t\t\t\t\tGlobalStart = {FIRST},\n\t\t\t\t\tGlobalEnd = {last},\n\t\t\t\t}},\n\t\t\t}},\n\
         \t\t\tInputs = {{\n\t\t\t\t[\"Gamut.SLogVersion\"] = Input {{ Value = FuID {{ \"SLog2\" }}, }},\n\t\t\t}},\n\t\t\tViewInfo = OperatorInfo {{ Pos = {{ 0, 0 }} }},\n\t\t}},\n\
         \t\tResult = Saver {{\n\t\t\tInputs = {{\n\t\t\t\tClip = Input {{\n\t\t\t\t\tValue = Clip {{\n\t\t\t\t\t\tFilename = \"{result}\",\n\t\t\t\t\t\tFormatID = \"QuickTimeMovies\",\n\t\t\t\t\t\tLength = 0,\n\t\t\t\t\t\tSaved = true,\n\t\t\t\t\t}},\n\t\t\t\t}},\n\
         \t\t\t\tOutputFormat = Input {{ Value = FuID {{ \"QuickTimeMovies\" }}, }},\n\t\t\t\tInput = Input {{\n\t\t\t\t\tSourceOp = \"Plate\",\n\t\t\t\t\tSource = \"Output\",\n\t\t\t\t}},\n\t\t\t}},\n\t\t\tViewInfo = OperatorInfo {{ Pos = {{ 220, 0 }} }},\n\t\t}},\n\t}},\n}}\n",
        plate = q(&s["plate"]),
        result = q(&s["result"]),
        trim = n - 1,
    )
}

/// A mark of a script's bytes as they were written here, kept with the shot: a script
/// that no longer has it has been worked in.
fn mark_of(bytes: &[u8]) -> String {
    use std::hash::{Hash, Hasher};
    let mut h = std::collections::hash_map::DefaultHasher::new();
    bytes.hash(&mut h);
    format!("{:016x}", h.finish())
}

/// A script's text with every "<stem>_vNNN" in it (the result it writes, by any path)
/// naming version `next`.
fn version_up(text: &str, stem: &str, next: usize) -> String {
    let token = format!("{stem}_v");
    let mut out = String::with_capacity(text.len());
    let mut rest = text;
    while let Some(at) = rest.find(&token) {
        let after = &rest[at + token.len()..];
        let digits = after.bytes().take_while(u8::is_ascii_digit).count();
        out.push_str(&rest[..at + token.len()]);
        if digits == 3 {
            out.push_str(&format!("{next:03}"));
            rest = &after[3..];
        } else {
            rest = after;
        }
    }
    out.push_str(rest);
    out
}

/// A shot's script as it stands in its folder, and its app: the one written for its
/// target, else a Nuke script or a Fusion composition of the shot's name put there since.
fn script_now(row: &Value) -> Option<(&'static str, PathBuf)> {
    let folder = PathBuf::from(row["folder"].as_str()?);
    let name = row["name"].as_str()?;
    let app = |p: &Path| if p.extension().is_some_and(|e| e == "nk") { "nuke" } else { "fusion" };
    let written = row["script"].as_str().map(PathBuf::from).filter(|p| p.is_file());
    let found = written.or_else(|| ["nuke", "fusion"].iter().filter_map(|t| script_file(&folder, name, t)).find(|p| p.is_file()))?;
    // A version's script opened again (written out as <name>_v001.nk and on) and saved
    // since is the one being worked in.
    let stem = format!("{}_v", ingest::names::file_stem(&safe(name), "shot"));
    let saved = |p: &Path| p.metadata().ok().and_then(|m| m.modified().ok());
    let newer = std::fs::read_dir(&folder)
        .ok()
        .into_iter()
        .flatten()
        .flatten()
        .map(|e| e.path())
        .filter(|p| p.extension() == found.extension() && p.file_stem().and_then(|n| n.to_str()).is_some_and(|n| n.starts_with(&stem)))
        .filter(|p| saved(p) > saved(&found))
        .max_by_key(|p| saved(p));
    let found = newer.unwrap_or(found);
    Some((app(&found), found))
}

/// A result as it stands on disk: a movie's time written and length, a sequence's
/// newest frame's time and its count of frames. A version keeps the stamp it was taken
/// with, so a result rendered again under a name already taken is seen as a new one.
fn stamp(result: &Path) -> Value {
    let secs = |m: std::fs::Metadata| m.modified().ok().and_then(|t| t.duration_since(std::time::UNIX_EPOCH).ok()).map_or(0, |d| d.as_millis() as u64);
    if result.is_dir() {
        let files = frames_in(result);
        return json!([files.iter().filter_map(|f| f.metadata().ok()).map(secs).max().unwrap_or(0), files.len()]);
    }
    match result.metadata() {
        Ok(m) => {
            let len = m.len();
            json!([secs(m), len])
        }
        Err(_) => Value::Null,
    }
}

/// The results among a shot's versions that are still as they were taken: one written
/// again since is a new result. (A version from before stamps were kept counts as taken.)
fn taken_results(versions: &Value) -> Vec<String> {
    versions
        .as_array()
        .into_iter()
        .flatten()
        .filter(|v| v["stamp"].is_null() || v["file"].as_str().is_some_and(|f| stamp(Path::new(f)) == v["stamp"]))
        .filter_map(|v| v["file"].as_str().map(String::from))
        .collect()
}

/// The newest movie in a shot's result folder that is not one of `taken`.
fn newest_result(folder: &Path, taken: &[String]) -> Option<PathBuf> {
    let mut found: Vec<(std::time::SystemTime, PathBuf)> = std::fs::read_dir(folder.join("result"))
        .ok()?
        .flatten()
        .map(|e| e.path())
        .filter(|p| p.extension().and_then(|x| x.to_str()).is_some_and(|x| MOVIES.contains(&x.to_ascii_lowercase().as_str())))
        .filter(|p| !taken.iter().any(|t| Path::new(t) == p))
        .filter_map(|p| Some((p.metadata().ok()?.modified().ok()?, p)))
        .collect();
    found.sort();
    found.pop().map(|(_, p)| p)
}

/// A file no longer being written: untouched for two seconds. A sequence's folder: every
/// file of it.
fn settled(p: &Path) -> bool {
    let quiet = |f: &Path| f.metadata().and_then(|m| m.modified()).is_ok_and(|t| t.elapsed().is_ok_and(|d| d.as_secs_f64() > 2.0));
    if p.is_dir() { frames_in(p).iter().all(|f| quiet(f)) } else { quiet(p) }
}

/// The newest image sequence in a shot's result folder (a folder of OpenEXR files) that
/// is not one of `taken`.
fn newest_frames(folder: &Path, taken: &[String]) -> Option<PathBuf> {
    let mut found: Vec<(std::time::SystemTime, PathBuf)> = std::fs::read_dir(folder.join("result"))
        .ok()?
        .flatten()
        .map(|e| e.path())
        .filter(|p| p.is_dir() && !taken.iter().any(|t| Path::new(t) == p))
        .filter_map(|p| Some((frames_in(&p).iter().filter_map(|f| f.metadata().ok()?.modified().ok()).max()?, p)))
        .collect();
    found.sort();
    found.pop().map(|(_, p)| p)
}

impl Controller {
    /// An item's file frame at its start, and the rate and frame count of its file's
    /// picture; None if it plays no media.
    fn shot_frames(&mut self, p: &timeline::Project, it: &Item) -> Option<(i64, (i64, i64))> {
        let rate = crate::playback::item_rate(p, it, &mut self.media)?;
        Some((crate::playback::item_file_frame(p, it, it.source_in, &mut self.media)?, rate))
    }

    /// `old` playing `clip` instead, the same pictures at the same places: `shift` is
    /// how many frames later `clip`'s file starts than the file `old` plays.
    fn shot_item(&mut self, p: &timeline::Project, old: &Item, clip: u64, track: &str, shift: i64) -> Result<Item> {
        let (at, _) = self.shot_frames(p, old).ok_or_else(|| anyhow!(tx!("the item plays no media")))?;
        let mut new = Item { source: Source::Clip { clip, track: track.into() }, source_in: 0, ..old.clone() };
        let (zero, rate) = self.shot_frames(p, &new).ok_or_else(|| anyhow!(tx!("clip {clip} has no picture to play")))?;
        let frame = timeline::time::FLICKS_PER_SECOND * rate.1 / rate.0;
        new.source_in = (at - shift - zero) * frame;
        Ok(new)
    }

    /// `old`, playing a version of shot `s`, playing the shot's original again (`clip`,
    /// `track`; `shift` as `shot_item`'s). Where the shot says how far the original's
    /// source time led the version's ("lead", kept when the version was taken up), that
    /// is used: a multicam's time is its group's, not a file's, so frames cannot say.
    fn shot_original(&mut self, p: &timeline::Project, old: &Item, s: &Value, clip: u64, track: &str, shift: i64) -> Result<Item> {
        match s["lead"].as_i64() {
            Some(lead) => Ok(Item { source: Source::Clip { clip, track: track.into() }, source_in: old.source_in + lead, ..old.clone() }),
            None => self.shot_item(p, old, clip, track, shift),
        }
    }

    /// The matte of `look` over `n` frames of `clip`'s `track` from clip time `from`, as a
    /// picture to draw: the clip alone in a sequence of its own, at its own size, with the
    /// look's mattes and mask and nothing else (no Transform, no effects, no speed
    /// change), shown as its matte. Frame for frame the plate's.
    fn matte_picture(&mut self, p: &timeline::Project, clip: u64, track: &str, look: &Value, from: i64, n: i64, rate: (i64, i64)) -> Result<crate::output::Picture> {
        let frame = timeline::time::frame_flicks(rate.0, rate.1).ok_or_else(|| anyhow!(tx!("rate {num}/{den} is not a whole number of flicks", num = rate.0, den = rate.1)))?;
        let mut alone = Item { id: 0, start: 0, dur: 0, source: Source::Clip { clip, track: track.into() }, source_in: 0, slip: 0, props: Default::default() };
        let mut only = look.clone();
        if let Some(l) = only["props"][crate::matte::MATTE]["sources"].as_array_mut() {
            l.retain(|s| s["kind"] != "track");
        }
        for part in ["composite", "keys"] {
            if let Some(m) = only[part].as_object_mut() {
                m.retain(|k, _| !(k == "effects" || k.starts_with("effect.") || k == "matte_track" || k == "matte"));
            }
        }
        if let Some(m) = only["props"].as_object_mut() {
            m.retain(|k, _| k != crate::ofx_glue::OFX && k != crate::paint::PAINT);
        }
        put_look(&mut alone, &only);
        let mut q = p.clone();
        let (seq, _) = q.add_sequence("shot matte", rate)?;
        let (to, _) = q.add_track(seq, TrackKind::Video, "V1")?;
        q.edit_source(&timeline::SourceEdit {
            kind: timeline::EditKind::Overwrite,
            sequence: seq,
            media: String::new(),
            clip: Some(clip),
            tracks: vec![track.to_string()],
            source_in: from,
            dur: n * frame,
            at: 0,
            patch: [(track.to_string(), to)].into_iter().collect(),
            precision: None,
            props: alone.props,
            sound_props: Default::default(),
            unpatched: None,
            picture_grid: None,
            from_sequence: None,
        })?;
        let s = q.sequence(seq)?;
        let (b, canvas) = self.built_for_output(&q, s, &Default::default(), audio::graph::Layout::Stereo)?;
        let mut specs: Vec<compositor::LayerSpec> = b.info.iter().map(|l| l.spec).collect();
        for spec in &mut specs {
            spec.show = compositor::layer::SHOW_MATTE;
        }
        Ok(crate::output::Picture {
            layers: b.layers,
            specs,
            canvas,
            size: canvas,
            reframe: compositor::Reframe::Fit,
            rate: media::time::Rate { num: rate.0, den: rate.1 },
            from: 0,
            to: n,
            aspect: s.format().aspect,
            alpha: false,
            working: crate::colour::working(&q, s),
        })
    }

    pub(super) fn send_shot(&mut self, x: &v1::SendShot) -> Result<(u64, String)> {
        ensure!(matches!(x.target.as_str(), "" | "nuke" | "fusion"), tx!("target is \"nuke\", \"fusion\" or empty (the plate and its sidecar alone), not {target:?}", target = x.target));
        // Fusion reads and writes no movies of its own (still-picture formats only), so a
        // shot for it always goes as an image sequence, whatever the preference says.
        let fusion = x.target == "fusion";
        let exr = match x.plate.as_str() {
            "" => fusion || self.preferences.get(PLATE).get(PLATE).is_some_and(|v| v.trim().trim_matches('"') == "exr"),
            "movie" if fusion => bail!(tx!("a shot for Fusion goes as an OpenEXR sequence: Fusion reads no movies")),
            "movie" => false,
            "exr" => true,
            other => bail!(tx!("plate is \"movie\" or \"exr\" (an OpenEXR image sequence), not {other:?}")),
        };
        let p = self.editing.playing()?.clone();
        let (t, it) = p.item(x.item)?;
        ensure!(t.kind == TrackKind::Video, tx!("item {item} is sound: a shot is a picture", item = x.item));
        let Source::Clip { clip, track } = it.source.clone() else { bail!(tx!("item {item} plays no clip", item = x.item)) };
        ensure!(!p.is_adjustment(clip), tx!("an adjustment layer has no picture of its own to send"));
        let key = crate::playback::item_media_key(&p, it).ok_or_else(|| anyhow!(tx!("item {item} plays no media file (a title or generated picture is made here, not sent)", item = x.item)))?;
        // A shot already out is sent again from its original, whichever version plays.
        let was = shot_of(it);
        let (clip, track, back) = match &was {
            Some(s) if s["playing"].as_u64().unwrap_or(0) != 0 => (s["original"]["clip"].as_u64().unwrap_or(clip), s["original"]["track"].as_str().unwrap_or(&track).to_string(), s["start"].as_i64().unwrap_or(0)),
            _ => (clip, track, 0),
        };
        let original = match &was {
            Some(s) if s["playing"].as_u64().unwrap_or(0) != 0 => self.shot_original(&p, it, s, clip, &track, -back)?,
            _ => it.clone(),
        };
        // A multicam's shot is the angle it plays: that clip's color and matte, in its own time.
        let (own, own_lead) = match p.item_angle_clip(&original)? {
            Some((c, offset, _)) => (c, offset),
            None => (clip, 0),
        };
        let key = if original.source == it.source { key } else { crate::playback::item_media_key(&p, &original).ok_or_else(|| anyhow!(tx!("the shot's original is gone")))? };
        let (lib, id) = crate::playback::locate_key(&key)?;
        let cat = ingest::catalog::Catalog::open(&lib)?;
        // Cut at once: a plate is its copy's frames, not yet made.
        ensure!(cat.served(id).is_none(), tx!("its copy is still being made (cut at once): send the shot once its ingest is done"));
        let ix = cat.indexed(id)?;
        drop(cat);
        ensure!(!ix.still, tx!("a still has no frames to send: it is one picture"));
        let total = ix.offsets.len() as i64;
        // The frames the item shows: its first and its last, whichever way it plays.
        // (Half a frame before its end: a time on a frame's edge counts as the next frame.)
        let last_t = original.source_at(original.end() - timeline::time::FLICKS_PER_SECOND * ix.rate.1 / ix.rate.0 / 2);
        let (a, b) = {
            let mut f = |t| crate::playback::item_file_frame(&p, &original, t, &mut self.media).ok_or_else(|| anyhow!(tx!("the item plays no media")));
            let (x0, x1) = (f(original.source_in)?, f(last_t)?);
            (x0.min(x1).clamp(0, total - 1), x0.max(x1).clamp(0, total - 1) + 1)
        };
        let want = x.handles.unwrap_or(HANDLES) as i64;
        let (head, tail) = (want.min(a), want.min(total - b));
        let (start, n) = (a - head, b - a + head + tail);
        let clip_name = match p.object(clip).ok().and_then(|o| o.props.get("editbrain.name").cloned()) {
            Some(timeline::Value::Text(t)) => t,
            _ => "shot".into(),
        };
        let name = match x.name.trim() {
            "" => was.as_ref().and_then(|s| s["name"].as_str().map(String::from)).unwrap_or_else(|| format!("{}_{}", safe(&clip_name), x.item)),
            given => {
                if let Some(why) = ingest::names::check(given) {
                    bail!("{why}");
                }
                given.to_string()
            }
        };
        let root = match x.folder.trim() {
            "" => was.as_ref().and_then(|s| s["folder"].as_str()).map(|f| PathBuf::from(f).parent().map(Path::to_path_buf).unwrap_or_default()).unwrap_or_else(|| self.output_folder().join("Shots")),
            f => PathBuf::from(f),
        };
        let folder = root.join(safe(&name));
        std::fs::create_dir_all(folder.join("plate")).with_context(|| tx!("making {folder}", folder = folder.display()))?;
        std::fs::create_dir_all(folder.join("result"))?;
        let plate = if exr { plate_frames(&folder, &name) } else { plate_file(&folder, &name) };
        let versions = was.as_ref().and_then(|s| s["versions"].as_array().cloned()).unwrap_or_default();
        let result = if exr { result_frames(&folder, &name, versions.len() + 1) } else { result_file(&folder, &name, versions.len() + 1) };
        let rate = media::time::Rate { num: ix.rate.0, den: ix.rate.1 };
        let frame = timeline::time::FLICKS_PER_SECOND * ix.rate.1 / ix.rate.0;
        let tc_frame = self.media.start(&key).unwrap_or(0) / frame + start;
        let timecode = media::time::timecode(tc_frame, rate, false);
        let script = script_file(&folder, &name, &x.target);
        let space = self.media.detected_colour(&key).map(|(_, space, _)| space.label().to_string()).unwrap_or_default();
        // What the original is read as when its file's tags alone do not say (its clip's
        // own setting, or a camera's log found in its metadata): a result has no such
        // setting or metadata, so its clip is given this.
        let input = match crate::colour::of_clip(&p, own) {
            crate::colour::Input::Space(sp) => sp.id().to_string(),
            crate::colour::Input::Lut(name) => format!("lut:{name}"),
            crate::colour::Input::Auto => self.media.detected_colour(&key).ok().filter(|(_, _, camera)| camera.log.is_some()).map(|(_, sp, _)| sp.id().to_string()).unwrap_or_default(),
        };
        // The item's matte goes with the plate: the original's look, whichever version plays.
        let look = match &was {
            Some(s) if s["playing"].as_u64().unwrap_or(0) != 0 && s.get("look_original").is_some() => s["look_original"].clone(),
            _ => take_look(&mut it.clone()),
        };
        let matte = look_has_matte(&look).then(|| matte_frames(&folder, &name));
        let matte_picture = match &matte {
            Some(_) => {
                let x0 = crate::playback::item_file_frame(&p, &original, original.source_in, &mut self.media).unwrap_or(start);
                Some(self.matte_picture(&p, own, &track, &look, original.source_in + own_lead + (start - x0) * frame, n, ix.rate)?)
            }
            None => None,
        };
        let side = json!({
            "name": name, "target": x.target, "item": x.item, "clip": clip_name,
            "plate": plate, "result": result, "script": script, "matte": matte,
            "frames": n, "first": FIRST, "head": head, "tail": tail,
            "cut": [FIRST + head, FIRST + n - tail - 1],
            "rate": [ix.rate.0, ix.rate.1], "size": [ix.width, ix.height], "timecode": timecode,
            "pix_fmt": ix.pix_fmt, "color": {"primaries": ix.color.0, "transfer": ix.color.1, "matrix": ix.color.2, "space": space},
            "plate_format": if exr { "exr" } else { "movie" },
            "note": if exr {
                "The plate is an OpenEXR sequence (\"%04d\" is the frame's number, from 1001) of the media's own coded R'G'B': nothing is made linear and no primaries change. Write the result the same way, as many frames, numbered the same, into a folder of its own in the result folder."
            } else {
                "The plate is the media's own frames, copied. Write the result as a movie of as many frames, in the same color, into the result folder."
            },
        });
        std::fs::write(folder.join("shot.json"), serde_json::to_string_pretty(&side)?)?;
        // The script is written where there is none, or over the one written here before
        // that nobody has changed since. One that has been worked in is the artist's: it
        // is left as it is (its next render lands on the result it names, and is taken as
        // a new one). If the plate is now of another kind it could not read it: it is set
        // aside under a name of its own, and a script for this plate written.
        let fresh = match (x.target.as_str(), &script) {
            ("nuke", Some(s)) => Some((s.clone(), nuke_script(&side))),
            ("fusion", Some(s)) => Some((s.clone(), fusion_comp(&side))),
            _ => None,
        };
        let mut script_mark = was.as_ref().map(|s| s["script_mark"].clone()).filter(Value::is_object).unwrap_or_else(|| json!({}));
        if let Some((path, text)) = fresh {
            let app = x.target.as_str();  // a mark for each app's script: both may be in the folder
            let theirs = match std::fs::read(&path) {
                Ok(there) => script_mark[app].as_str() != Some(mark_of(&there).as_str()),
                Err(_) => false,
            };
            let other_plate = was.as_ref().is_some_and(|s| s["plate"] != if exr { "exr" } else { "movie" });
            if theirs && other_plate {
                let ext = path.extension().and_then(|e| e.to_str()).unwrap_or("txt").to_string();
                let stem = path.file_stem().and_then(|n| n.to_str()).unwrap_or("script").to_string();
                let aside = (1..).map(|n| path.with_file_name(if n == 1 { format!("{stem}_before.{ext}") } else { format!("{stem}_before_{n}.{ext}") })).find(|p| !p.exists()).unwrap();
                std::fs::rename(&path, aside)?;
            }
            if !theirs || other_plate {
                script_mark[app] = json!(mark_of(text.as_bytes()));
                std::fs::write(&path, text)?;
            }
        }
        // The matte is drawn aside too, a gray picture a frame.
        let _ = std::fs::remove_dir_all(folder.join("matte"));
        if let (Some(pattern), Some(pic)) = (matte.clone(), matte_picture) {
            std::fs::create_dir_all(folder.join("matte"))?;
            let gpu = self.renderer.gpu()?;
            let work = pattern.to_string_lossy().into_owned();
            WORK.lock().unwrap().insert(work.clone(), None);
            std::thread::Builder::new().name("shot-matte".into()).spawn(move || {
                let r = write_matte(gpu, &pic, &pattern);
                let mut w = WORK.lock().unwrap();
                match r {
                    Ok(()) => w.remove(&work),
                    Err(e) => w.insert(work, Some(format!("its matte could not be written: {e:#}"))),
                };
            })?;
        }
        // The plate is cut out aside: a long shot's copy is not waited for here.
        let work = plate.to_string_lossy().into_owned();
        WORK.lock().unwrap().insert(work.clone(), None);
        let _ = std::fs::remove_file(&plate);
        let (media, to) = (ix.path.clone(), plate.clone());
        let (rate_kept, color_kept) = (ix.rate, ix.color);
        std::thread::Builder::new().name("shot-plate".into()).spawn(move || {
            let r = if exr { cut_frames(&media, start, n, ix.rate, &ix.pix_fmt, ix.color.2 as u64, &to) } else { cut_plate(&media, start, n, ix.rate, &timecode, &to) };
            let mut w = WORK.lock().unwrap();
            match r {
                Ok(()) => w.remove(&work),
                Err(e) => w.insert(work, Some(format!("{e:#}"))),
            };
        })?;
        let shot = json!({
            "name": name, "folder": folder, "target": x.target, "start": start, "frames": n, "head": head, "tail": tail, "first": FIRST,
            "original": {"clip": clip, "track": track}, "input": input,
            "plate": if exr { "exr" } else { "movie" }, "rate": [rate_kept.0, rate_kept.1], "color": [color_kept.0, color_kept.1, color_kept.2],
            "script_mark": script_mark,
            "matte": matte.is_some(), "look_original": was.as_ref().map_or(Value::Null, |s| s["look_original"].clone()), "look_version": was.as_ref().map_or(Value::Null, |s| s["look_version"].clone()),
            "versions": versions, "playing": was.as_ref().map_or(0, |s| s["playing"].as_u64().unwrap_or(0)),
        });
        let sets = vec![Change::SetProp { target: x.item, key: SHOT.into(), value: Some(serde_json::from_value(shot.clone())?) }];
        let apply = v1::ApplyChanges { label: tx!("send shot {name}").shown(), changes_json: serde_json::to_string(&sets)? };
        self.command(v1::Command { id: 0, transaction: 0, kind: Some(v1::command::Kind::ApplyChanges(apply)) })?;
        Ok((0, self.shot_row(&self.editing.playing()?.clone(), x.item)?.to_string()))
    }

    /// One item's shot, as GetShots lists it.
    fn shot_row(&mut self, p: &timeline::Project, item: u64) -> Result<Value> {
        let (t, it) = p.item(item)?;
        let s = shot_of(it).ok_or_else(|| anyhow!(tx!("item {item} is not a shot sent out")))?;
        let folder = PathBuf::from(s["folder"].as_str().unwrap_or_default());
        let name = s["name"].as_str().unwrap_or_default();
        let exr = s["plate"] == "exr";
        let plate = if exr { plate_frames(&folder, name) } else { plate_file(&folder, name) };
        let taken = taken_results(&s["versions"]);
        let waiting = if exr { newest_frames(&folder, &taken) } else { newest_result(&folder, &taken) };
        let matte = s["matte"].as_bool().unwrap_or(false).then(|| matte_frames(&folder, name));
        let work = {
            let w = WORK.lock().unwrap();
            // The plate's work, else the matte's: either being made or failed is the shot's.
            w.get(&*plate.to_string_lossy()).cloned().or_else(|| matte.as_ref().and_then(|m| w.get(&*m.to_string_lossy()).cloned()))
        };
        // A sequence being read into a movie is on its way in too; one that could not be read says why.
        let reading: Option<Option<String>> = READING.lock().unwrap().values().find(|r| r.0 == item).map(|r| match &r.2 {
            Some(Err(why)) => Some(why.clone()),
            _ => None,
        });
        let taking = matches!(reading, Some(None)) || self.into_bins.iter().any(|b| b.shot.as_ref().is_some_and(|j| j.item == item));
        let playing = s["playing"].as_u64().unwrap_or(0);
        let there = if exr { frame_file(&plate, FIRST).exists() } else { plate.exists() };
        let (state, problem) = match (&work, taking, &waiting) {
            (Some(Some(why)), ..) => ("failed", why.clone()),
            (Some(None), ..) => ("making", String::new()),
            (_, true, _) => ("taking", String::new()),
            _ if matches!(reading, Some(Some(_))) => ("failed", format!("its result could not be read: {}", reading.clone().flatten().unwrap_or_default())),
            (_, _, Some(w)) if settled(w) => ("back", String::new()),
            _ if !there => ("failed", format!("its plate is gone from {}", plate.display())),
            _ if playing != 0 => ("in", String::new()),
            _ => ("out", String::new()),
        };
        Ok(json!({
            "item": item, "track": t.id, "name": s["name"], "folder": folder, "target": s["target"], "plate": plate, "plate_format": if exr { "exr" } else { "movie" },
            "matte": matte,
            "script": script_file(&folder, name, s["target"].as_str().unwrap_or_default()),
            "frames": s["frames"], "head": s["head"], "tail": s["tail"], "first": s["first"],
            "state": state, "problem": problem, "result": waiting, "versions": s["versions"], "playing": playing,
        }))
    }

    pub(super) fn get_shots(&mut self, sequence: u64) -> Result<Value> {
        let p = self.editing.playing()?.clone();
        let ids: Vec<u64> = p.sequence(sequence)?.tracks.iter().filter(|t| t.kind == TrackKind::Video).flat_map(|t| t.items.iter()).filter(|i| i.props.contains_key(SHOT)).map(|i| i.id).collect();
        let mut rows = Vec::new();
        for id in ids {
            rows.push(self.shot_row(&p, id)?);
        }
        Ok(json!({"sequence": sequence, "shots": rows}))
    }

    pub(super) fn take_shot(&mut self, x: &v1::TakeShot) -> Result<(u64, String)> {
        let p = self.editing.playing()?.clone();
        let row = self.shot_row(&p, x.item)?;
        ensure!(row["state"] != "taking", tx!("a result of this shot is already on its way in"));
        let file = match x.path.trim() {
            "" => PathBuf::from(row["result"].as_str().ok_or_else(|| anyhow!(tx!("no result yet in {folder}", folder = Path::new(row["folder"].as_str().unwrap_or_default()).join("result").display())))?),
            given => PathBuf::from(given),
        };
        if file.is_dir() {
            return self.take_frames(&p, x, &row, &file);
        }
        READING.lock().unwrap().retain(|_, r| r.0 != x.item);
        self.take_movie(&p, x.item, x.bin, &row, &file, &file, None)
    }

    /// A result that is an image sequence (the folder `dir`): checked here, read into a
    /// movie aside (a long shot's frames are not waited for), and taken when that is done
    /// (`shots_tick`). The reply says it is being read.
    fn take_frames(&mut self, p: &timeline::Project, x: &v1::TakeShot, row: &Value, dir: &Path) -> Result<(u64, String)> {
        let files = frames_in(dir);
        let want = row["frames"].as_i64().unwrap_or(0);
        ensure!(!files.is_empty(), tx!("{folder} has no OpenEXR files", folder = dir.display()));
        ensure!(files.len() as i64 == want, tx!("{folder} has {files} frames; the plate has {want}: a result is the plate's length, handles and all", folder = dir.display(), files = files.len()));
        let (pattern, start) = sequence_of(&files).ok_or_else(|| anyhow!(tx!("the files in {folder} are not one numbered sequence (name.0001.exr, name.0002.exr, and on)", folder = dir.display())))?;
        let s = shot_of(p.item(x.item)?.1).ok_or_else(|| anyhow!(tx!("item {item} is not a shot sent out", item = x.item)))?;
        let rate = (s["rate"][0].as_i64().unwrap_or(24), s["rate"][1].as_i64().unwrap_or(1));
        let color = (s["color"][0].as_u64().unwrap_or(1), s["color"][1].as_u64().unwrap_or(1), s["color"][2].as_u64().unwrap_or(1));
        // The bin is settled now, as for a movie: a refusal is said to who asked.
        let bin = self.shot_bin(p, x.item, x.bin)?.unwrap_or(0);
        let version = row["versions"].as_array().map_or(0, Vec::len) + 1;
        let key = dir.to_string_lossy().into_owned();
        let movie = dir.with_extension("mov");
        READING.lock().unwrap().retain(|_, r| r.0 != x.item);
        READING.lock().unwrap().insert(key.clone(), (x.item, bin, None));
        std::thread::Builder::new().name("shot-result".into()).spawn(move || {
            let r = read_frames(&pattern, start, rate, color, &movie).map(|()| movie).map_err(|e| format!("{e:#}"));
            if let Some(entry) = READING.lock().unwrap().get_mut(&key) {
                entry.2 = Some(r);
            }
        })?;
        Ok((0, json!({"item": x.item, "file": dir, "version": version, "bin": if bin != 0 { json!(bin) } else { Value::Null }, "reading": true}).to_string()))
    }

    /// Results read from image sequences that are ready: each taken as a movie is. Called
    /// from the engine's loop.
    pub(super) fn shots_tick(&mut self) {
        let ready: Vec<(String, u64, u64, PathBuf)> = READING.lock().unwrap().iter().filter_map(|(k, r)| match &r.2 {
            Some(Ok(movie)) => Some((k.clone(), r.0, r.1, movie.clone())),
            _ => None,
        }).collect();
        for (dir, item, bin, movie) in ready {
            let took = (|| -> Result<()> {
                let p = self.editing.playing()?.clone();
                let row = self.shot_row(&p, item)?;
                self.take_movie(&p, item, bin, &row, &movie, Path::new(&dir), Some(movie.clone())).map(|_| ())
            })();
            let mut reading = READING.lock().unwrap();
            match took {
                Ok(()) => {
                    reading.remove(&dir);
                }
                Err(e) => {
                    let _ = std::fs::remove_file(&movie);
                    if let Some(entry) = reading.get_mut(&dir) {
                        entry.2 = Some(Err(format!("{e:#}")));
                    }
                }
            }
        }
    }

    /// The movie `file` ingested as the shot's next version, said to be of `of` (itself,
    /// or the image sequence it was read from; `made`: that movie, removed once in).
    #[allow(clippy::too_many_arguments)]
    fn take_movie(&mut self, p: &timeline::Project, item: u64, bin: u64, row: &Value, file: &Path, of: &Path, made: Option<PathBuf>) -> Result<(u64, String)> {
        let (file, x_item, x_bin) = (file.to_path_buf(), item, bin);
        ensure!(file.is_file(), tx!("{file} is not a file", file = file.display()));
        let probe = ingest::probe::probe(&file).with_context(|| tx!("reading {file}", file = file.display()))?;
        let v = probe.video.as_ref().ok_or_else(|| anyhow!(tx!("{file} has no picture", file = file.display())))?;
        let want = row["frames"].as_i64().unwrap_or(0);
        let got = ingest::probe::scan_timing(&file, v).with_context(|| tx!("reading {file}", file = file.display()))?.frames;
        ensure!(got == want, tx!("{file} has {got} frames; the plate has {want}: a result is the plate's length, handles and all", file = file.display()));
        let version = row["versions"].as_array().map_or(0, Vec::len) + 1;
        // Named for its file; a result written again under a name a version has is named
        // for the version it is.
        let name = of.file_stem().map(|s| s.to_string_lossy().into_owned()).unwrap_or_default();
        let name = if row["versions"].as_array().into_iter().flatten().any(|v| v["name"] == name.as_str()) {
            format!("{}_v{version:03}", ingest::names::file_stem(&safe(row["name"].as_str().unwrap_or("shot")), "shot"))
        } else {
            name
        };
        let stamped = stamp(of);
        let mut props = json!({SHOT_OF: {"name": row["name"], "folder": row["folder"], "version": version}});
        // The result is in the plate's color: read as the original is.
        if let Some(input) = shot_of(p.item(x_item)?.1).and_then(|s| s["input"].as_str().filter(|i| !i.is_empty()).map(String::from)) {
            props[timeline::clip::INPUT_COLOUR] = json!(input);
        }
        // The script that made this version is kept in the project: the copy its render
        // left beside the result, else the script as it stands now in the shot's folder.
        let marks = shot_of(p.item(x_item)?.1).map(|s| s["script_mark"].clone()).unwrap_or_default();
        let mut script_state = "none";
        if let Some((app, path, rendered)) = self.script_copied(of).map(|(a, f)| (a, f, true)).or_else(|| script_now(row).map(|(a, f)| (a, f, false))) {
            match self.keep_version_script(&name, app, &path, rendered, &marks) {
                Ok(v) => {
                    script_state = match v["state"].as_str() { Some("rendered") => "rendered", Some("open") => "open", Some("as_sent") => "as_sent", _ => "saved" };
                    props[SCRIPT] = v;
                }
                Err(e) => eprintln!("shot {}: its script {} was not kept: {e:#}", row["name"], path.display()),
            }
        }
        let bin = self.shot_bin(p, x_item, x_bin)?;
        let ingest = v1::Ingest { paths: vec![file.display().to_string()], again: true, copy: true, transcribe: Some(false), faces: Some(false), bin: BIN.into(), clip_props_json: props.to_string(), ..Default::default() };
        let (_, reply) = self.command(v1::Command { id: 0, transaction: 0, kind: Some(v1::command::Kind::Ingest(ingest)) })?;
        let jobs: Value = serde_json::from_str(&reply)?;
        let (library, job) = (jobs[0]["library"].as_str().unwrap_or_default().to_string(), jobs[0]["job"].as_i64().unwrap_or(0));
        ensure!(!matches!(jobs[0]["state"].as_str(), Some("rejected" | "failed")), tx!("{file} cannot be brought in: {note}", file = file.display(), note = jobs[0]["note"].as_str().unwrap_or_default()));
        let b = self.into_bins.iter_mut().find(|b| b.ingest.as_ref().is_some_and(|(l, j)| *l == library && *j == job)).ok_or_else(|| anyhow!("the result's ingest was not queued"))?;  // not text
        b.shot = Some(ShotJob { item: x_item, name: name.clone(), file: of.display().to_string(), made, stamp: stamped });
        if let Some(id) = bin {
            b.bin_id = Some(id);
            b.bin = String::new();
        }
        Ok((0, json!({"item": x_item, "file": of, "library": library, "job": job, "version": version, "bin": bin, "script": script_state}).to_string()))
    }

    /// A script's file put into the project (PutFile) as the one that made the version
    /// named `name`: what a version's "editbrain.shot_script" says. "state": "rendered"
    /// (the copy a render left beside its result), "as_sent" (the shot's script still as
    /// it was written here: no work in it), else "saved".
    fn keep_version_script(&mut self, name: &str, app: &str, path: &Path, rendered: bool, marks: &Value) -> Result<Value> {
        ensure!(path.metadata()?.len() <= SCRIPT_MOST, tx!("it is over {script_most} MB", script_most = SCRIPT_MOST >> 20));
        let data = std::fs::read(path)?;
        let state = if rendered {
            if app == "fusion" { "open" } else { "rendered" }
        } else if marks[app].as_str() == Some(mark_of(&data).as_str()) {
            "as_sent"
        } else {
            "saved"
        };
        let script_name = format!("{name}.{}", path.extension().and_then(|e| e.to_str()).unwrap_or("txt"));
        let put = v1::PutFile { name: script_name.clone(), data };
        let (id, _) = self.command(v1::Command { id: 0, transaction: 0, kind: Some(v1::command::Kind::PutFile(put)) })?;
        Ok(json!({"file": id, "name": script_name, "app": app, "state": state}))
    }

    /// The copy of its script beside a result (script_beside), a running Fusion Studio
    /// asked for its open composition's first where Nuke's render left none.
    fn script_copied(&self, result: &Path) -> Option<(&'static str, PathBuf)> {
        if let Some(found) = script_beside(result).filter(|(app, _)| *app == "nuke") {
            return Some(found);
        }
        let given = self.preference_json("shots.fusion").and_then(|v| v.as_str().map(String::from));
        if let Some(runner) = fuscript(given.as_deref()) {
            if let Some(copy) = fusion_copy(&runner, result) {
                return Some(("fusion", copy));
            }
        }
        script_beside(result)
    }

    /// The shot `clip` is a version of: (its item, the shot, how many versions it has).
    fn shot_with(&mut self, clip: u64) -> Result<Option<(u64, Value, usize)>> {
        let p = self.editing.playing()?.clone();
        Ok(p.sequences
            .values()
            .flat_map(|q| q.tracks.iter())
            .flat_map(|t| t.items.iter())
            .filter_map(|i| shot_of(i).map(|s| (i.id, s)))
            .filter(|(_, sh)| sh["versions"].as_array().is_some_and(|l| l.iter().any(|v| v["clip"].as_u64() == Some(clip))))
            .map(|(id, sh)| {
                let n = sh["versions"].as_array().map_or(0, Vec::len);
                (id, sh, n)
            })
            .max_by_key(|(_, _, n)| *n))
    }

    /// KeepShotScript: a version's kept script replaced, by the copy its render left
    /// beside its result, else the script in the shot's folder as it stands, else `path`.
    pub(super) fn keep_shot_script(&mut self, x: &v1::KeepShotScript) -> Result<(u64, String)> {
        let got: Vec<Value> = serde_json::from_str(&self.editing.objects(&[], &[x.clip])?.json)?;
        let o = got.first().ok_or_else(|| anyhow!(tx!("no clip {clip}", clip = x.clip)))?;
        let of = o["props"][SHOT_OF].clone();
        ensure!(of.is_object(), tx!("clip {clip} is not a shot's version", clip = x.clip));
        let was = o["props"][SCRIPT].clone();
        let (item, shot, has) = self.shot_with(x.clip)?.ok_or_else(|| anyhow!(tx!("no shot in the project has clip {clip} as a version", clip = x.clip)))?;
        let version = shot["versions"].as_array().into_iter().flatten().find(|v| v["clip"].as_u64() == Some(x.clip)).cloned().unwrap_or_default();
        let result = version["file"].as_str().map(PathBuf::from);
        // The next version's script written out from the one kept before (Open the
        // version's script), if nobody has worked in it: gone first (it is not work to keep, and not the script to keep), and written from this when asked for.
        let mut cleared = Value::Null;
        if let (Some(id), Some(folder)) = (was["file"].as_u64(), of["folder"].as_str()) {
            let stem = ingest::names::file_stem(&safe(of["name"].as_str().unwrap_or("shot")), "shot");
            let ext = if was["app"] == "fusion" { "comp" } else { "nk" };
            let next = Path::new(folder).join(format!("{stem}_v{:03}.{ext}", has + 1));
            if let (Ok(old), Ok(there)) = (self.editing.file(id), std::fs::read(&next)) {
                let wrote = std::str::from_utf8(&old.data).map(|t| version_up(t, &stem, has + 1).into_bytes()).unwrap_or_else(|_| old.data.clone());
                if wrote == there && std::fs::remove_file(&next).is_ok() {
                    cleared = json!(next);
                }
            }
        }
        let (app, path, rendered) = match x.path.trim() {
            "" => {
                let p = self.editing.playing()?.clone();
                let row = self.shot_row(&p, item)?;
                result
                    .as_deref()
                    .and_then(|f| self.script_copied(f))
                    .map(|(a, f)| (a, f, true))
                    .or_else(|| script_now(&row).map(|(a, f)| (a, f, false)))
                    .ok_or_else(|| anyhow!(tx!("there is no script in {folder}", folder = row["folder"].as_str().unwrap_or_default())))?
            }
            given => {
                let f = PathBuf::from(given);
                ensure!(f.is_file(), tx!("{file} is not a file", file = f.display()));
                (if f.extension().is_some_and(|e| e == "comp") { "fusion" } else { "nuke" }, f, false)
            }
        };
        let name = version["name"].as_str().map(String::from).unwrap_or_else(|| o["props"]["editbrain.name"].as_str().unwrap_or("shot").to_string());
        let kept = self.keep_version_script(&name, app, &path, rendered, &shot["script_mark"])?;
        ensure!(kept["state"] != "as_sent", tx!("{path} is still as it was sent, with no work in it: save the script in its app first", path = path.display()));
        let (step, _) = self.command(v1::Command {
            id: 0,
            transaction: 0,
            kind: Some(v1::command::Kind::SetProperty(v1::SetProperty { target: x.clip, key: SCRIPT.into(), value_json: kept.to_string(), remove: false })),
        })?;
        Ok((step, json!({"clip": x.clip, "from": path, "name": kept["name"], "app": app, "state": kept["state"], "cleared": cleared}).to_string()))
    }

    /// WriteShotScript: a version's script out of the project, for its app to open.
    pub(super) fn write_shot_script(&mut self, x: &v1::WriteShotScript) -> Result<(u64, String)> {
        let got: Vec<Value> = serde_json::from_str(&self.editing.objects(&[], &[x.clip])?.json)?;
        let o = got.first().ok_or_else(|| anyhow!(tx!("no clip {clip}", clip = x.clip)))?;
        let of = &o["props"][SHOT_OF];
        ensure!(of.is_object(), tx!("clip {clip} is not a shot's version", clip = x.clip));
        let s = &o["props"][SCRIPT];
        let id = s["file"].as_u64().ok_or_else(|| anyhow!(tx!("this version was taken with no script in its shot's folder")))?;
        let file = self.editing.file(id)?;
        let ext = Path::new(&file.name).extension().and_then(|e| e.to_str()).unwrap_or("txt").to_string();
        let folder = match x.folder.trim() {
            "" => PathBuf::from(of["folder"].as_str().ok_or_else(|| anyhow!(tx!("the version does not say its shot's folder")))?),
            given => PathBuf::from(given),
        };
        std::fs::create_dir_all(&folder).with_context(|| tx!("making {folder}", folder = folder.display()))?;
        // Versioned up: the script is written out as the next version's, its result named
        // for that version, so what is rendered from it is a new result and the version
        // it came from stays as it is. The next version is one more than the shot has.
        let stem = ingest::names::file_stem(&safe(of["name"].as_str().unwrap_or("shot")), "shot");
        let has = self.shot_with(x.clip)?.map_or(of["version"].as_u64().unwrap_or(1) as usize, |(_, _, n)| n);
        let next = has + 1;
        let path = folder.join(format!("{stem}_v{next:03}.{ext}"));
        // One already there is that version's work begun: it is opened, never written over.
        let begun = path.exists();
        if !begun {
            let data = match std::str::from_utf8(&file.data) {
                Ok(text) => version_up(text, &stem, next).into_bytes(),
                Err(_) => file.data.clone(),
            };
            std::fs::write(&path, data).with_context(|| tx!("writing {path}", path = path.display()))?;
        }
        Ok((0, json!({"clip": x.clip, "path": path, "app": s["app"], "name": path.file_name().map(|n| n.to_string_lossy().into_owned()), "version": next, "begun": begun}).to_string()))
    }

    /// The ids in a bin, read from the bin itself.
    fn bin_contents(&mut self, bin: u64) -> Option<Vec<u64>> {
        let got: Vec<Value> = serde_json::from_str(&self.editing.objects(&[], &[bin]).ok()?.json).ok()?;
        let o = got.first().filter(|o| o["kind"] == "editbrain.bin")?;
        Some(o["props"]["editbrain.contents"].as_array().into_iter().flatten().filter_map(Value::as_u64).collect())
    }

    /// The bin holding `clip`, among the project's bins.
    fn bin_holding(&mut self, clip: u64) -> Option<u64> {
        let bins: Vec<Value> = serde_json::from_str(&self.editing.objects(&["editbrain.bin".into()], &[]).ok()?.json).ok()?;
        let ids: Vec<u64> = bins.iter().filter_map(|o| o["id"].as_u64()).collect();
        ids.into_iter().find(|id| self.bin_contents(*id).is_some_and(|c| c.contains(&clip)))
    }

    /// The bin a shot's next version goes in: the one its newest version still in a bin
    /// is in (versions stay together), else `given` (0: none), else the bin the original
    /// clip is in. None: the bin named Shots, made if there is none.
    fn shot_bin(&mut self, p: &timeline::Project, item: u64, given: u64) -> Result<Option<u64>> {
        let (_, it) = p.item(item)?;
        let s = shot_of(it).ok_or_else(|| anyhow!(tx!("item {item} is not a shot sent out")))?;
        for v in s["versions"].as_array().into_iter().flatten().rev() {
            let Some(clip) = v["clip"].as_u64() else { continue };
            let kept = v["bin"].as_u64().filter(|b| self.bin_contents(*b).is_some_and(|c| c.contains(&clip)));
            if let Some(b) = kept.or_else(|| self.bin_holding(clip)) {
                return Ok(Some(b));
            }
        }
        if given != 0 {
            ensure!(self.bin_contents(given).is_some(), tx!("{given} is not a bin"));
            return Ok(Some(given));
        }
        Ok(s["original"]["clip"].as_u64().and_then(|c| self.bin_holding(c)))
    }

    /// A shot's versions in `bin` as one stack, the newest (`clip`) on top, named for the
    /// shot: the stack an earlier version is in, with whatever else was put there, else
    /// a new one of the versions that are in the bin. One version alone is a clip.
    fn stack_shot(&mut self, bin: u64, name: &str, versions: &[u64], clip: u64) -> Result<()> {
        let Some(contents) = self.bin_contents(bin) else { return Ok(()) };
        let mut stacks = self.editing.view_value(bin, STACKS).and_then(|v| v.as_array().cloned()).unwrap_or_default();
        let ids_of = |st: &Value| -> Vec<u64> { st["ids"].as_array().into_iter().flatten().filter_map(Value::as_u64).collect() };
        let was_top;
        match stacks.iter().position(|st| ids_of(st).iter().any(|i| versions.contains(i))) {
            Some(n) => {
                let mut ids = ids_of(&stacks[n]);
                was_top = ids.first().copied();
                ids.insert(0, clip);
                stacks[n]["ids"] = json!(ids);
            }
            None => {
                let mut ids: Vec<u64> = versions.iter().rev().copied().filter(|i| contents.contains(i)).collect();
                if ids.is_empty() {
                    return Ok(());
                }
                was_top = ids.first().copied();
                ids.insert(0, clip);
                stacks.push(json!({"ids": ids, "name": name}));
            }
        }
        // A stack sits where its top frame does: the new top takes the old one's place.
        if let Some(Value::Object(mut places)) = self.editing.view_value(bin, PLACES) {
            if let Some(place) = was_top.and_then(|t| places.remove(&t.to_string())) {
                places.insert(clip.to_string(), place);
                self.editing.set_view_value(bin, PLACES, Value::Object(places))?;
            }
        }
        self.editing.set_view_value(bin, STACKS, Value::Array(stacks))
    }

    /// A result's clip is in `bin`: the shot's item plays it, and the bin stacks it on
    /// the versions before it. Run inside the transaction that put it there.
    pub(super) fn place_shot(&mut self, job: &ShotJob, clip: u64, bin: u64) -> Result<()> {
        let p = self.editing.playing()?.clone();
        let (t, it) = p.item(job.item).map_err(|_| anyhow!(tx!("the shot's item is gone from the cut")))?;
        let mut s = shot_of(it).ok_or_else(|| anyhow!(tx!("the item is no longer a shot sent out")))?;
        let mut versions = s["versions"].as_array().cloned().unwrap_or_default();
        let before: Vec<u64> = versions.iter().filter_map(|v| v["clip"].as_u64()).collect();
        versions.push(json!({"clip": clip, "name": job.name, "file": job.file, "bin": bin, "stamp": job.stamp}));
        let playing = versions.len() as u64;
        s["versions"] = Value::Array(versions);
        let new = self.shot_playing(&p, it, &s, playing)?;
        let changes = vec![Change::RemoveItem { track: t.id, item: it.clone() }, Change::AddItem { track: t.id, item: new }];
        let apply = v1::ApplyChanges { label: String::new(), changes_json: serde_json::to_string(&changes)? };
        self.command(v1::Command { id: 0, transaction: 0, kind: Some(v1::command::Kind::ApplyChanges(apply)) })?;
        // The movie read from a sequence was for the ingest: in the library now.
        if let Some(movie) = &job.made {
            let _ = std::fs::remove_file(movie);
        }
        self.stack_shot(bin, s["name"].as_str().unwrap_or(&job.name), &before, clip)
    }

    /// `it` playing version `to` of its shot `s` (0: the original), its shot saying so.
    fn shot_playing(&mut self, p: &timeline::Project, it: &Item, s: &Value, to: u64) -> Result<Item> {
        let start = s["start"].as_i64().unwrap_or(0);
        let now = s["playing"].as_u64().unwrap_or(0);
        let from_shift = if now == 0 { 0 } else { start };
        let (clip, track, to_shift) = match to {
            0 => (s["original"]["clip"].as_u64().unwrap_or(0), s["original"]["track"].as_str().unwrap_or("V1").to_string(), 0),
            n => {
                let v = s["versions"].get(n as usize - 1).ok_or_else(|| anyhow!(tx!("the shot has {versions} versions: no version {n}", versions = s["versions"].as_array().map_or(0, Vec::len))))?;
                (v["clip"].as_u64().unwrap_or(0), "V1".to_string(), start)
            }
        };
        ensure!(p.object(clip).is_ok(), tx!("that version's clip is gone from the project"));
        let mut new = if to == 0 { self.shot_original(p, it, s, clip, &track, to_shift - from_shift)? } else { self.shot_item(p, it, clip, &track, to_shift - from_shift)? };
        let mut s = s.clone();
        s["playing"] = json!(to);
        if now == 0 && to != 0 {
            s["lead"] = json!(it.source_in - new.source_in);
        }
        // A version is a finished shot: the item's mattes, mask and effects were for the
        // original (and went out with it), so they are kept aside while a version plays
        // and put back with the original. What is set while a version plays is the
        // versions' own, kept the same way. Correction, Transform and speed stay.
        let (keep, give) = if to == 0 { ("look_version", "look_original") } else { ("look_original", "look_version") };
        if (now == 0) != (to == 0) && (to != 0 || s.get("look_original").is_some_and(|l| !l.is_null())) {
            let mine = take_look(&mut new);
            let coming = s[give].take();
            if !coming.is_null() {
                put_look(&mut new, &coming);
            }
            s[keep] = mine;
            if let Some(m) = s.as_object_mut() {
                m.remove(give);
            }
        }
        new.props.insert(SHOT.into(), serde_json::from_value(s.clone())?);
        Ok(new)
    }

    pub(super) fn set_shot_version(&mut self, x: &v1::SetShotVersion) -> Result<(u64, String)> {
        let p = self.editing.playing()?.clone();
        let (t, it) = p.item(x.item)?;
        let s = shot_of(it).ok_or_else(|| anyhow!(tx!("item {item} is not a shot sent out", item = x.item)))?;
        if s["playing"].as_u64().unwrap_or(0) != x.version as u64 {
            let new = self.shot_playing(&p, it, &s, x.version as u64)?;
            let changes = vec![Change::RemoveItem { track: t.id, item: it.clone() }, Change::AddItem { track: t.id, item: new }];
            let label = if x.version == 0 { tx!("shot {name}: the original", name = s["name"].as_str().unwrap_or_default()).shown() } else { tx!("shot {name}: version {version}", name = s["name"].as_str().unwrap_or_default(), version = x.version).shown() };
            let apply = v1::ApplyChanges { label, changes_json: serde_json::to_string(&changes)? };
            self.command(v1::Command { id: 0, transaction: 0, kind: Some(v1::command::Kind::ApplyChanges(apply)) })?;
        }
        Ok((0, self.shot_row(&self.editing.playing()?.clone(), x.item)?.to_string()))
    }
}

/// An item's shot, as JSON.
fn shot_of(it: &Item) -> Option<Value> {
    it.props.get(SHOT).and_then(|v| serde_json::to_value(v).ok())
}
