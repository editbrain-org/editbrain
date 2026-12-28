//! Camera raw: developed once at ingest by its maker's own tool, into the camera's log
//! curve and wide gamut, and kept as 12-bit CineForm.
//!
//! No open decoder reads Blackmagic RAW, RED R3D or ARRIRAW, and their makers' terms
//! do not let an open project include theirs. So none is shipped: `scripts/raw_setup.sh`
//! finds the tools installed on the machine and writes where they are to `tools.json` in
//! the raw folder (`EDITBRAIN_RAW`, else `editbrain/raw` in the data folder), building the
//! small Blackmagic helper (`scripts/raw/braw_develop.cpp`) against the SDK there. Without
//! a format's tool, its files are rejected with what to install.
//!
//! The develop is a stream: the tool's frames (16-bit R'G'B', full range, the log
//! curve's code values as they are) go down a pipe to FFmpeg, which writes the CineForm
//! file. Blackmagic's helper writes frames to the pipe itself; REDline and ARRI's tool
//! write TIFF files, a second of them at a time into a folder beside the output, each
//! read here (`tiff_frame`: FFmpeg cannot tell where one TIFF ends in a pipe), sent on
//! and deleted. The file made is then ingested as any CineForm file is, its
//! source the raw clip and its color the log it was developed to.
//!
//! ProRes RAW has no maker's tool here, and FFmpeg (8 and newer) decodes it only as far
//! as the sensor's own samples. So it is developed in this file (`Sensor`): the white
//! balance, the camera's color matrix and the gain its frames carry are applied, the
//! color between the sensor's sites is worked out, and the frame is written as Apple Log
//! in Rec. 2020, the same stream the makers' tools send.

use text::tx;
use std::io::{Read, Write};
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};

use anyhow::{Context, Result, bail};
use serde::Deserialize;

/// A raw format.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Kind {
    Braw,
    R3d,
    Arri,
    ProResRaw,
}

impl Kind {
    pub fn label(self) -> &'static str {
        match self {
            Kind::Braw => "Blackmagic RAW",
            Kind::R3d => "RED R3D",
            Kind::Arri => "ARRIRAW",
            Kind::ProResRaw => "ProRes RAW",
        }
    }

    /// The maker's tool that reads it, as a person would look for it.
    pub fn tool(self) -> &'static str {
        match self {
            Kind::Braw => "Blackmagic's RAW SDK",
            Kind::R3d => "RED's REDline",
            Kind::Arri => "the ARRI Reference Tool (art-cmd)",
            Kind::ProResRaw => "editbrain from FFmpeg's decode",
        }
    }
}

/// The raw format a file is by its name: `.braw`, `.r3d`, `.ari`. An ARRIRAW clip in MXF
/// is told by `arri_mxf`, once FFmpeg has said it cannot read its picture.
pub fn kind(path: &Path) -> Option<Kind> {
    match path.extension()?.to_str()?.to_ascii_lowercase().as_str() {
        "braw" => Some(Kind::Braw),
        "r3d" => Some(Kind::R3d),
        "ari" => Some(Kind::Arri),
        _ => None,
    }
}

/// Whether a file met in a folder being ingested is part of a raw clip rather than a
/// clip of its own: a RED clip's later segments (`_002.R3D` on, read through its first)
/// and its look file (`.RMD`), a Blackmagic RAW clip's sidecar.
pub fn part_of_a_clip(path: &Path) -> bool {
    let ext = path.extension().and_then(|e| e.to_str()).unwrap_or("").to_ascii_lowercase();
    match ext.as_str() {
        "rmd" | "sidecar" => true,
        "r3d" => {
            let stem = path.file_stem().and_then(|s| s.to_str()).unwrap_or("");
            match stem.rsplit_once('_') {
                Some((clip, n)) if n.len() == 3 && n.bytes().all(|b| b.is_ascii_digit()) && n != "001" => {
                    ["R3D", "r3d"].iter().any(|e| path.with_file_name(format!("{clip}_001.{e}")).exists())
                }
                _ => false,
            }
        }
        _ => false,
    }
}

/// Whether an MXF file whose picture FFmpeg has no decoder for is an ARRI camera's: its
/// header carries ARRI's metadata.
pub fn arri_mxf(path: &Path) -> bool {
    let mut head = vec![0u8; 512 << 10];
    let n = std::fs::File::open(path).and_then(|mut f| f.read(&mut head)).unwrap_or(0);
    let has = |what: &[u8]| head[..n].windows(what.len()).any(|w| w == what);
    has(b"com.arri.metadata") || has(b"arri.com/schema")
}

/// Whether a picture is ProRes RAW: its four-letter code says so (`aprn`, `aprh` for HQ).
pub fn prores_raw(v: &crate::probe::VideoStream) -> bool {
    matches!(v.tag.as_str(), "aprn" | "aprh")
}

/// Where the makers' tools are on this machine (`tools.json`, written by
/// scripts/raw_setup.sh).
#[derive(Clone, Debug, Default, Deserialize)]
pub struct Tools {
    /// editbrain's helper, built against Blackmagic's SDK.
    #[serde(default)]
    pub braw_develop: Option<PathBuf>,
    /// The folder of libBlackmagicRawAPI.so.
    #[serde(default)]
    pub braw_sdk: Option<PathBuf>,
    #[serde(default)]
    pub redline: Option<PathBuf>,
    /// The folder of REDline's own libraries, if they are not beside it.
    #[serde(default)]
    pub redline_libs: Option<PathBuf>,
    #[serde(default)]
    pub art_cmd: Option<PathBuf>,
    #[serde(default)]
    pub art_libs: Option<PathBuf>,
    /// An FFmpeg that decodes ProRes RAW (8 or newer).
    #[serde(default)]
    pub ffmpeg_raw: Option<PathBuf>,
}

pub fn folder() -> PathBuf {
    std::env::var_os("EDITBRAIN_RAW").filter(|v| !v.is_empty()).map(PathBuf::from).unwrap_or_else(|| platform::paths::data_home().join("editbrain/raw"))
}

impl Tools {
    pub fn read() -> Tools {
        std::fs::read_to_string(folder().join("tools.json")).ok().and_then(|t| serde_json::from_str(&t).ok()).unwrap_or_default()
    }

    /// Whether `kind`'s tool is here; else what to say.
    pub fn has(&self, kind: Kind) -> std::result::Result<(), String> {
        let there = |p: &Option<PathBuf>| p.as_ref().is_some_and(|p| p.exists());
        let ok = match kind {
            Kind::Braw => there(&self.braw_develop) && there(&self.braw_sdk),
            Kind::R3d => there(&self.redline),
            Kind::Arri => there(&self.art_cmd),
            Kind::ProResRaw => there(&self.ffmpeg_raw),
        };
        if ok {
            Ok(())
        } else if kind == Kind::ProResRaw {
            Err("ProRes RAW is decoded by FFmpeg 8 or newer, which is not set up on this machine: install one, then run scripts/raw_setup.sh --ffmpeg with where it is".to_string())
        } else {
            Err(format!("{} is read by {}, which is not set up on this machine: install it, then run scripts/raw_setup.sh", kind.label(), kind.tool()))
        }
    }

    /// The formats whose tools are here.
    pub fn kinds(&self) -> Vec<Kind> {
        [Kind::Braw, Kind::R3d, Kind::Arri, Kind::ProResRaw].into_iter().filter(|k| self.has(*k).is_ok()).collect()
    }
}

/// A raw clip, as its tool describes it.
#[derive(Clone, Debug, PartialEq)]
pub struct Info {
    pub rate: (i64, i64),
    pub frames: i64,
    /// Its first frame's timecode, "" when the tool gives none.
    pub timecode: String,
    pub camera: String,
    /// The developed frame's size.
    pub size: (u32, u32),
    /// A pixel's width over its height (2 for a 2x anamorphic lens), 1 when square.
    pub pixel_aspect: f64,
    /// Sound channels the clip holds that the develop does not bring in.
    pub sound_left: u32,
    /// How a ProRes RAW clip's sensor samples become a picture.
    pub sensor: Option<Sensor>,
}

/// A frame rate a tool gave as a decimal, as the fraction it stands for (23.976 is
/// 24000/1001).
pub fn rate_of(fps: f64) -> (i64, i64) {
    let whole = fps.round();
    let ntsc = (fps * 1.001).round();
    if (fps - whole).abs() <= (fps - ntsc / 1.001).abs() { (whole as i64, 1) } else { (ntsc as i64 * 1000, 1001) }
}

/// How every tool here is started (command), and so what spawn and output are told:
/// in a group of its own, ended with the engine.
const STARTED: platform::process::Helper = platform::process::Helper { low_priority: false, own_group: true, die_with_parent: true, fd3: None };

fn command(exe: &Path, libs: Option<&PathBuf>, fast: bool) -> Command {
    let mut c = Command::new(exe);
    if let Some(l) = libs {
        let mut path = l.as_os_str().to_owned();
        if let Some(old) = std::env::var_os("LD_LIBRARY_PATH").filter(|v| !v.is_empty()) {
            path.push(":");
            path.push(old);
        }
        c.env("LD_LIBRARY_PATH", path);
    }
    platform::process::helper(&mut c, platform::process::Helper { low_priority: !fast, ..STARTED });
    c.stdin(Stdio::null());
    c
}

fn last_lines(bytes: &[u8]) -> String {
    let text = String::from_utf8_lossy(bytes);
    let tail: Vec<&str> = text.lines().filter(|l| !l.trim().is_empty()).rev().take(3).collect();
    tail.into_iter().rev().collect::<Vec<_>>().join(" | ")
}

/// A tool run to its end; its standard output, or why it failed.
fn run(mut c: Command, what: &str) -> Result<Vec<u8>> {
    c.stdout(Stdio::piped()).stderr(Stdio::piped());
    let out = platform::process::output(&mut c, STARTED).with_context(|| tx!("starting {what}"))?;
    if !out.status.success() {
        let said = if out.stderr.iter().any(|b| !b.is_ascii_whitespace()) { &out.stderr } else { &out.stdout };
        bail!(tx!("{what} failed ({status}): {said}", status = out.status, said = last_lines(said)));
    }
    Ok(out.stdout)
}

/// What the clip is, asked of its tool. `work` is a folder to write in (ARRI's
/// metadata is exported to a file).
pub fn info(kind: Kind, tools: &Tools, src: &Path, work: &Path) -> Result<Info> {
    match kind {
        Kind::Braw => {
            let mut c = command(tools.braw_develop.as_ref().context("no helper")?, None, true);  // not text
            c.arg("--sdk").arg(tools.braw_sdk.as_ref().context("no SDK")?).arg("--info").arg(src);  // not text
            let v: serde_json::Value = serde_json::from_slice(&run(c, "the Blackmagic RAW helper")?).context(tx!("the Blackmagic RAW helper's answer"))?;
            let n = |k: &str| v[k].as_f64().unwrap_or(0.0);
            Ok(Info {
                rate: rate_of(n("rate")),
                frames: n("frames") as i64,
                timecode: v["timecode"].as_str().unwrap_or("").to_string(),
                camera: v["camera"].as_str().unwrap_or("").to_string(),
                size: (n("width") as u32, n("height") as u32),
                pixel_aspect: 1.0,
                sound_left: 0,
                sensor: None,
            })
        }
        Kind::R3d => {
            let mut c = command(tools.redline.as_ref().context(tx!("no REDline"))?, tools.redline_libs.as_ref(), true);
            c.arg("--i").arg(src).args(["--printMeta", "1", "--silent"]);
            // REDline prints the clip's metadata and then exits as if it had failed: what
            // it printed is judged, below.
            c.stdout(Stdio::piped()).stderr(Stdio::null());
            let out = platform::process::output(&mut c, STARTED).context(tx!("starting REDline"))?;
            let text = String::from_utf8_lossy(&out.stdout).into_owned();
            let field = |name: &str| text.lines().find_map(|l| l.split_once(":\t").filter(|(k, _)| *k == name).map(|(_, v)| v.trim().to_string())).unwrap_or_default();
            let num = |name: &str| field(name).parse::<f64>().unwrap_or(0.0);
            let frames = num("Total Frames") as i64;
            if frames <= 0 || num("FPS") <= 0.0 {
                bail!(tx!("REDline said nothing of the clip's length or rate"));
            }
            let aspect = num("Pixel Aspect Ratio");
            Ok(Info {
                rate: rate_of(num("FPS")),
                frames,
                timecode: ["Abs TC", "Start Absolute Timecode", "Start Edge Timecode", "Edge TC"].iter().map(|k| field(k)).find(|v| v.len() == 11).unwrap_or_default(),
                camera: format!("RED {}", field("Camera Model")).trim().to_string(),
                size: (num("Frame Width") as u32, num("Frame Height") as u32),
                pixel_aspect: if aspect > 0.0 { aspect } else { 1.0 },
                sound_left: num("Camera Audio Channels") as u32,
                sensor: None,
            })
        }
        Kind::Arri => {
            let meta = work.join("metadata.json");
            let mut c = command(tools.art_cmd.as_ref().context(tx!("no art-cmd"))?, tools.art_libs.as_ref(), true);
            c.current_dir(work);
            c.arg("export").arg("--input").arg(src).arg("--output").arg(&meta).arg("--skip-audio");
            run(c, "the ARRI Reference Tool")?;
            let v: serde_json::Value = serde_json::from_str(&std::fs::read_to_string(&meta)?).context(tx!("the ARRI Reference Tool's metadata"))?;
            let _ = std::fs::remove_file(&meta);
            let frames = v["frameBasedMetadata"]["frames"].as_array().context(tx!("the clip's metadata lists no frames"))?;
            let first = frames.first().context(tx!("the clip has no frames"))?;
            let rate = first["frameBasedMetadataSets"]["Sensor State"]["sensorSampleRate"].as_str().and_then(|r| r.split_once('/')).and_then(|(n, d)| Some((n.parse().ok()?, d.parse().ok()?)));
            // The developed frame's size is in no metadata: the first frame says it.
            let mut size = None;
            let mut last = None;
            for (target, _) in ARRI_TARGETS {
                match arri_frames(tools, src, work, target, 0, 1, true).and_then(|_| tiff_files(work)) {
                    Ok(files) => {
                        size = files.first().map(|f| tiff_frame(f).map(|(w, h, _)| (w, h))).transpose()?;
                        for f in files {
                            let _ = std::fs::remove_file(f);
                        }
                        break;
                    }
                    Err(e) => last = Some(e),
                }
            }
            let size = match (size, last) {
                (Some(s), _) => s,
                (None, Some(e)) => return Err(e),
                (None, None) => bail!(tx!("the ARRI Reference Tool developed no frame")),
            };
            let camera = v["descriptiveMetadataSets"].as_array().and_then(|a| a.iter().find_map(|s| s["metadataSetPayload"]["cameraModel"].as_str())).unwrap_or("ARRI");
            Ok(Info {
                rate: rate.filter(|(n, d): &(i64, i64)| *n > 0 && *d > 0).context(tx!("the clip's metadata gives no frame rate"))?,
                frames: frames.len() as i64,
                timecode: first["timecode"].as_str().unwrap_or("").to_string(),
                camera: camera.to_string(),
                size,
                pixel_aspect: 1.0,
                sound_left: 0,
                sensor: None,
            })
        }
        Kind::ProResRaw => {
            // The file says its length, rate and timecode; its first frame's header, the rest.
            let p = crate::probe::probe(src)?;
            let v = p.video.as_ref().context(tx!("no picture in it"))?;
            let mut c = command(tools.ffmpeg_raw.as_ref().context(tx!("no FFmpeg for it"))?, None, true);
            c.args(["-v", "error", "-i"]).arg(src).args(["-map", "0:v:0", "-c", "copy", "-frames:v", "1", "-f", "rawvideo", "-"]);
            let sensor = Sensor::read(&run(c, "FFmpeg")?)?;
            let tag = |k: &str| p.tags.iter().find(|(name, _)| name.ends_with(k)).map(|(_, v)| v.trim().to_string()).unwrap_or_default();
            Ok(Info {
                rate: (v.r_rate.num as i64, v.r_rate.den as i64),
                frames: v.nb_frames.unwrap_or(0),
                timecode: p.timecode.clone().unwrap_or_default(),
                camera: format!("{} {}", tag("{TIFF}.Make"), tag("{TIFF}.Model")).trim().to_string(),
                size: sensor.size,
                pixel_aspect: 1.0,
                sound_left: 0,
                sensor: Some(sensor),
            })
        }
    }
}

/// How a ProRes RAW frame's sensor samples become a picture, as its header says: the
/// first frame's is used for the whole clip.
#[derive(Clone, Debug, PartialEq)]
pub struct Sensor {
    /// The picture's size: the frame's, less the margins its header says to leave out.
    pub size: (u32, u32),
    /// Which of the four sites the picture's first sample is, across and down (0 or 1):
    /// red is at (0, 0) of the whole frame, blue at (1, 1), green at the other two.
    phase: (usize, usize),
    /// The sample values that are black and full, of 65535.
    black: f32,
    white: f32,
    /// What red and blue are multiplied by to make white neutral (green is 1).
    balance: (f32, f32),
    /// The camera's colors to linear Rec. 2020, the header's gain included.
    matrix: [[f32; 3]; 3],
}

impl Sensor {
    /// From a frame as it is in the file (FFmpeg's libavcodec/prores_raw.c names the fields).
    pub fn read(frame: &[u8]) -> Result<Sensor> {
        anyhow::ensure!(frame.len() >= 80 && &frame[4..8] == b"prrf", "not a ProRes RAW frame");  // not text
        let u16_at = |i: usize| u16::from_be_bytes([frame[i], frame[i + 1]]);
        let f32_at = |i: usize| f32::from_be_bytes([frame[i], frame[i + 1], frame[i + 2], frame[i + 3]]);
        anyhow::ensure!(u16_at(8) >= 72 && frame[11] <= 1, "a ProRes RAW frame of a kind not known here (version {frame})", frame = frame[11]);  // not text
        let (w, h) = (u16_at(16) as u32, u16_at(18) as u32);
        let [left, right, top, bottom] = [frame[20], frame[21], frame[22], frame[23]].map(u32::from);
        anyhow::ensure!(w > left + right && h > top + bottom, "a ProRes RAW frame with no picture ({w}x{h})");  // not text
        anyhow::ensure!(u16_at(24) & 3 == 0, tx!("a ProRes RAW sensor pattern FFmpeg does not decode"));
        let mut camera = [[0f64; 3]; 3];
        for (i, v) in camera.iter_mut().flatten().enumerate() {
            *v = f32_at(36 + 4 * i) as f64;
        }
        let gain = f32_at(72) as f64;
        // The header's matrix takes the camera's colors to CIE XYZ (D65).
        let mut m = color::spaces::mul(&color::spaces::inverse(&color::Gamut::Bt2020.to_xyz()), &camera);
        m.iter_mut().flatten().for_each(|v| *v *= gain);
        anyhow::ensure!(m.iter().flatten().all(|v| v.is_finite()) && gain > 0.0, "a ProRes RAW frame whose color matrix is not numbers");  // not text
        Ok(Sensor {
            size: (w - left - right, h - top - bottom),
            phase: (left as usize & 1, top as usize & 1),
            black: 256.0,
            white: u16_at(26) as f32 + 256.0,
            balance: (f32_at(28), f32_at(32)),
            matrix: color::spaces::to_f32(&m),
        })
    }

    /// One frame developed: `samples` is the picture's sensor samples (16-bit, one a
    /// pixel, as FFmpeg decodes them), `out` its 16-bit R'G'B' in Apple Log, Rec. 2020.
    ///
    /// White balance first, each sample held at the sensor's full value (past it a site
    /// has no reading, and balanced unheld would tint the highlights). The two colors a
    /// site lacks are worked out from its neighbors by Malvar, He and Cutler's
    /// high-quality linear interpolation (ICASSP 2004). Then the matrix, and the curve.
    pub fn develop(&self, samples: &[u8], out: &mut [u8], threads: usize) {
        let (w, h) = (self.size.0 as usize, self.size.1 as usize);
        assert!(samples.len() == w * h * 2 && out.len() == w * h * 6);
        let (px, py) = self.phase;
        let scale = 1.0 / (self.white - self.black);
        let threads = threads.clamp(1, h);
        let rows = h.div_ceil(threads);
        let mut plane = vec![0f32; w * h];
        std::thread::scope(|s| {
            for (band, part) in plane.chunks_mut(rows * w).enumerate() {
                s.spawn(move || {
                    for (i, v) in part.iter_mut().enumerate() {
                        let (x, y) = (i % w, band * rows + i / w);
                        let n = (band * rows * w + i) * 2;
                        let level = (u16::from_le_bytes([samples[n], samples[n + 1]]) as f32 - self.black) * scale;
                        let gain = match ((x + px) & 1, (y + py) & 1) {
                            (0, 0) => self.balance.0,
                            (1, 1) => self.balance.1,
                            _ => 1.0,
                        };
                        *v = (level * gain).min(1.0);
                    }
                });
            }
        });
        let plane = &plane;
        // A neighbor past an edge is the one as far inside it: a site of the same color.
        let fold = |i: isize, n: usize| -> usize {
            let n = n as isize;
            (if i < 0 { -i } else if i >= n { 2 * (n - 1) - i } else { i }).clamp(0, n - 1) as usize
        };
        let m = &self.matrix;
        std::thread::scope(|s| {
            for (band, part) in out.chunks_mut(rows * w * 6).enumerate() {
                s.spawn(move || {
                    for (i, px6) in part.chunks_exact_mut(6).enumerate() {
                        let (x, y) = (i % w, band * rows + i / w);
                        let inside = x >= 2 && y >= 2 && x + 2 < w && y + 2 < h;
                        let at = |dx: isize, dy: isize| -> f32 {
                            if inside {
                                plane[(y as isize + dy) as usize * w + (x as isize + dx) as usize]
                            } else {
                                plane[fold(y as isize + dy, h) * w + fold(x as isize + dx, w)]
                            }
                        };
                        let c = at(0, 0);
                        let (h1, v1) = (at(-1, 0) + at(1, 0), at(0, -1) + at(0, 1));
                        let (h2, v2) = (at(-2, 0) + at(2, 0), at(0, -2) + at(0, 2));
                        let diag = at(-1, -1) + at(1, -1) + at(-1, 1) + at(1, 1);
                        // Green at a red or blue site, the other of the two there, and
                        // red or blue at a green site from the pair beside or above it.
                        let green = (4.0 * c + 2.0 * (h1 + v1) - (h2 + v2)) / 8.0;
                        let other = (6.0 * c + 2.0 * diag - 1.5 * (h2 + v2)) / 8.0;
                        let beside = (5.0 * c + 4.0 * h1 - diag - h2 + 0.5 * v2) / 8.0;
                        let above = (5.0 * c + 4.0 * v1 - diag - v2 + 0.5 * h2) / 8.0;
                        let rgb = match ((x + px) & 1, (y + py) & 1) {
                            (0, 0) => [c, green, other],
                            (1, 0) => [beside, c, above],
                            (0, 1) => [above, c, beside],
                            _ => [other, green, c],
                        };
                        for (k, row) in m.iter().enumerate() {
                            let light = row[0] * rgb[0] + row[1] * rgb[1] + row[2] * rgb[2];
                            let code = (apple_log(light).clamp(0.0, 1.0) * 65535.0 + 0.5) as u16;
                            px6[2 * k..2 * k + 2].copy_from_slice(&code.to_le_bytes());
                        }
                    }
                });
            }
        });
    }
}

/// Apple Log's curve (color::log::apple_log_encode), in the 32 bits a frame is worked in.
fn apple_log(r: f32) -> f32 {
    if r >= 0.01 {
        0.085_504_79 * (r + 0.009_640_52).log2() + 0.693_369_45
    } else if r >= -0.056_410_88 {
        47.287_112 * (r + 0.056_410_88) * (r + 0.056_410_88)
    } else {
        0.0
    }
}

/// How FFmpeg is told to read what the develop sends it: frames of 16-bit R'G'B'.
pub fn input_args(info: &Info) -> Vec<String> {
    let (w, h) = info.size;
    ["-f", "rawvideo", "-pix_fmt", "rgb48le", "-s", &format!("{w}x{h}"), "-framerate", &format!("{}/{}", info.rate.0, info.rate.1), "-i", "pipe:0"].map(String::from).to_vec()
}

/// ARRI's tool developing `n` frames from `at` into `work` as TIFFs, to `target`.
fn arri_frames(tools: &Tools, src: &Path, work: &Path, target: &str, at: i64, n: i64, fast: bool) -> Result<()> {
    let mut c = command(tools.art_cmd.as_ref().context(tx!("no art-cmd"))?, tools.art_libs.as_ref(), fast);
    // In the work folder: the tool writes its log (art.log) where it is run.
    c.current_dir(work);
    c.arg("process").arg("--input").arg(src).arg("--output").arg(work.join("%07d.tif")).args(["--target-colorspace", target]);
    c.args(["--start", &at.to_string(), "--duration", &n.to_string()]);
    run(c, "the ARRI Reference Tool").map(|_| ())
}

/// The TIFF files in `work`, in order.
fn tiff_files(work: &Path) -> Result<Vec<PathBuf>> {
    let mut files: Vec<PathBuf> = std::fs::read_dir(work)?.flatten().map(|e| e.path()).filter(|p| p.extension().is_some_and(|e| e == "tif" || e == "tiff")).collect();
    files.sort();
    Ok(files)
}

/// A TIFF file as the raw tools write one: (width, height, its pixels as 16-bit R'G'B',
/// little-endian, row by row). Uncompressed 16-bit RGB (or RGBA, its alpha dropped) in
/// strips, either byte order; anything else is refused.
pub fn tiff_frame(path: &Path) -> Result<(u32, u32, Vec<u8>)> {
    use std::io::{Seek, SeekFrom};
    let mut f = std::fs::File::open(path).with_context(|| tx!("opening {path}", path = path.display()))?;
    let mut head = [0u8; 8];
    f.read_exact(&mut head)?;
    let little = match &head[..2] {
        b"II" => true,
        b"MM" => false,
        _ => bail!(tx!("{path} is not a TIFF file", path = path.display())),
    };
    let u16_at = |b: &[u8]| if little { u16::from_le_bytes([b[0], b[1]]) } else { u16::from_be_bytes([b[0], b[1]]) };
    let u32_at = |b: &[u8]| if little { u32::from_le_bytes([b[0], b[1], b[2], b[3]]) } else { u32::from_be_bytes([b[0], b[1], b[2], b[3]]) };
    anyhow::ensure!(u16_at(&head[2..]) == 42, tx!("{path} is not a plain TIFF file", path = path.display()));
    f.seek(SeekFrom::Start(u32_at(&head[4..]) as u64))?;
    let mut count = [0u8; 2];
    f.read_exact(&mut count)?;
    let mut entries = vec![0u8; u16_at(&count) as usize * 12];
    f.read_exact(&mut entries)?;
    // A tag's values: in its entry when they fit in four bytes, else where it points.
    let mut values = |e: &[u8]| -> Result<Vec<u32>> {
        let (kind, n) = (u16_at(&e[2..]), u32_at(&e[4..]) as usize);
        let width = match kind {
            3 => 2,
            4 => 4,
            _ => bail!("a TIFF tag of a kind not read ({kind})"),  // not text
        };
        anyhow::ensure!(n <= 1 << 20, "a TIFF tag of {n} values");  // not text
        let mut bytes = vec![0u8; n * width];
        if bytes.len() <= 4 {
            bytes.copy_from_slice(&e[8..8 + n * width]);
        } else {
            f.seek(SeekFrom::Start(u32_at(&e[8..]) as u64))?;
            f.read_exact(&mut bytes)?;
        }
        Ok(bytes.chunks(width).map(|b| if width == 2 { u16_at(b) as u32 } else { u32_at(b) }).collect())
    };
    let (mut w, mut h, mut bits, mut compression, mut samples, mut planar) = (0, 0, vec![], 1, 1, 1);
    let (mut offsets, mut counts) = (vec![], vec![]);
    for e in entries.chunks(12) {
        match u16_at(e) {
            256 => w = values(e)?[0],
            257 => h = values(e)?[0],
            258 => bits = values(e)?,
            259 => compression = values(e)?[0],
            273 => offsets = values(e)?,
            277 => samples = values(e)?[0],
            279 => counts = values(e)?,
            284 => planar = values(e)?[0],
            _ => {}
        }
    }
    anyhow::ensure!(
        w > 0 && h > 0 && compression == 1 && planar == 1 && (samples == 3 || samples == 4) && bits.iter().all(|b| *b == 16) && offsets.len() == counts.len(),
        tx!("{path} is not uncompressed 16-bit RGB (compression {compression}, {samples} samples of {bits:?} bits)", path = path.display()));
    let want = w as usize * h as usize * samples as usize * 2;
    let mut data = Vec::with_capacity(want);
    for (o, n) in offsets.iter().zip(&counts) {
        f.seek(SeekFrom::Start(*o as u64))?;
        let at = data.len();
        data.resize(at + *n as usize, 0);
        f.read_exact(&mut data[at..])?;
    }
    anyhow::ensure!(data.len() == want, "{path} holds {data} bytes of picture where {want} were expected", path = path.display(), data = data.len());  // not text
    if !little {
        data.chunks_exact_mut(2).for_each(|p| p.swap(0, 1));
    }
    if samples == 4 {
        data = data.chunks_exact(8).flat_map(|p| p[..6].iter().copied()).collect();
    }
    Ok((w, h, data))
}

/// Frames a file-writing tool develops at a time: the folder holds that many TIFFs
/// (some 80 MB each at 6K) until they are sent on.
const AT_A_TIME: i64 = 24;

/// The log space ARRI's tool is asked for, newest first: a camera older than the ALEXA 35
/// has no LogC4, and is refused it.
const ARRI_TARGETS: [(&str, &str); 2] = [("AWG4/D65/LogC4", "logc4-awg4"), ("AWG3/D65/LogC3", "logc3-awg3")];

/// Develop the whole clip into `to` (FFmpeg's standard input), in order. `work` is an
/// empty folder for a file-writing tool's frames. Returns the id of the color space the
/// frames are in (color::ColorSpace's). Stops early, with an error, when `stop` says so
/// or nothing takes the frames any more.
pub fn develop(kind: Kind, tools: &Tools, src: &Path, info: &Info, work: &Path, fast: bool, mut to: impl Write, stop: &dyn Fn() -> bool) -> Result<&'static str> {
    match kind {
        Kind::Braw => {
            let mut c = command(tools.braw_develop.as_ref().context("no helper")?, None, fast);  // not text
            c.arg("--sdk").arg(tools.braw_sdk.as_ref().context("no SDK")?).arg(src);  // not text
            c.stdout(Stdio::piped()).stderr(Stdio::piped());
            let mut child = platform::process::spawn(&mut c, STARTED).context(tx!("starting the Blackmagic RAW helper"))?;
            let mut out = child.stdout.take().expect("piped");
            let mut errors = child.stderr.take().expect("piped");
            let said = std::thread::spawn(move || {
                let mut s = Vec::new();
                let _ = errors.read_to_end(&mut s);
                s
            });
            let mut buf = vec![0u8; 4 << 20];
            let sent: Result<()> = (|| loop {
                if stop() {
                    bail!(tx!("stopped"));
                }
                let n = out.read(&mut buf)?;
                if n == 0 {
                    return Ok(());
                }
                to.write_all(&buf[..n]).context(tx!("FFmpeg stopped taking the frames"))?;
            })();
            if sent.is_err() {
                let _ = platform::process::signal_group(child.id(), platform::process::Signal::Kill);
            }
            let status = child.wait()?;
            let said = said.join().unwrap_or_default();
            sent?;
            if !status.success() {
                bail!(tx!("the Blackmagic RAW helper failed ({status}): {said}", said = last_lines(&said)));
            }
            Ok("bmdfilm5-widegamut")
        }
        Kind::R3d | Kind::Arri => {
            let mut space = if kind == Kind::R3d { Some("log3g10-rwg") } else { None };
            let mut gpu: Option<&str> = None;
            let mut at = 0;
            while at < info.frames {
                if stop() {
                    bail!(tx!("stopped"));
                }
                let n = AT_A_TIME.min(info.frames - at);
                match kind {
                    Kind::R3d => {
                        // On the graphics card (CUDA) where it can, else the processor;
                        // its own default, OpenCL, is not used (it crashes as it ends
                        // with NVIDIA's driver).
                        let tried: Vec<&str> = gpu.map_or(vec!["2", "0"], |g| vec![g]);
                        let mut last = None;
                        for g in tried {
                            let mut c = command(tools.redline.as_ref().context(tx!("no REDline"))?, tools.redline_libs.as_ref(), fast);
                            // Primary development: ungraded, REDWideGamutRGB and Log3G10.
                            c.arg("--i").arg(src).arg("--outDir").arg(work).args(["--o", "f", "--format", "1", "--primaryDev", "--silent", "--gpuPlatform", g]);
                            c.args(["--start", &at.to_string(), "--frameCount", &n.to_string()]);
                            match run(c, "REDline") {
                                Ok(_) => {
                                    gpu = Some(g);
                                    last = None;
                                    break;
                                }
                                Err(e) => {
                                    for f in tiff_files(work)? {
                                        let _ = std::fs::remove_file(f);
                                    }
                                    last = Some(e);
                                }
                            }
                        }
                        if let Some(e) = last {
                            return Err(e);
                        }
                    }
                    _ => {
                        let targets: Vec<(&str, &str)> = ARRI_TARGETS.iter().copied().filter(|(_, id)| space.is_none_or(|s| s == *id)).collect();
                        let mut last = None;
                        for (target, id) in targets {
                            match arri_frames(tools, src, work, target, at, n, fast) {
                                Ok(_) => {
                                    space = Some(id);
                                    last = None;
                                    break;
                                }
                                Err(e) => last = Some(e),
                            }
                        }
                        if let Some(e) = last {
                            return Err(e);
                        }
                    }
                }
                let files = tiff_files(work)?;
                if files.len() as i64 != n {
                    bail!(tx!("{tool} wrote {made} frames where {n} were asked for (from frame {at})", tool = kind.tool(), made = files.len()));
                }
                for f in files {
                    let (w, h, pixels) = tiff_frame(&f)?;
                    anyhow::ensure!((w, h) == info.size, tx!("{tool} wrote a frame of {w}x{h} where {width}x{height} was expected", tool = kind.tool(), width = info.size.0, height = info.size.1));
                    to.write_all(&pixels).context(tx!("FFmpeg stopped taking the frames"))?;
                    std::fs::remove_file(&f)?;
                }
                at += n;
            }
            Ok(space.expect("frames were developed"))
        }
        Kind::ProResRaw => {
            let sensor = info.sensor.as_ref().context(tx!("the clip's sensor was not read"))?;
            let mut c = command(tools.ffmpeg_raw.as_ref().context(tx!("no FFmpeg for it"))?, None, fast);
            c.args(["-v", "error", "-i"]).arg(src).args(["-map", "0:v:0", "-f", "rawvideo", "-pix_fmt", "bayer_rggb16le", "-"]);
            c.stdout(Stdio::piped()).stderr(Stdio::piped());
            let mut child = platform::process::spawn(&mut c, STARTED).context(tx!("starting FFmpeg"))?;
            let mut out = child.stdout.take().expect("piped");
            let mut errors = child.stderr.take().expect("piped");
            let said = std::thread::spawn(move || {
                let mut s = Vec::new();
                let _ = errors.read_to_end(&mut s);
                s
            });
            let pixels = info.size.0 as usize * info.size.1 as usize;
            let (mut samples, mut frame) = (vec![0u8; pixels * 2], vec![0u8; pixels * 6]);
            let cores = std::thread::available_parallelism().map_or(4, |n| n.get());
            let threads = if fast { cores.min(16) } else { cores.min(4) };
            let mut done = 0;
            let sent: Result<()> = (|| loop {
                if stop() {
                    bail!(tx!("stopped"));
                }
                // A whole frame, or the end between two.
                let mut got = 0;
                while got < samples.len() {
                    match out.read(&mut samples[got..])? {
                        0 => break,
                        n => got += n,
                    }
                }
                if got == 0 {
                    return Ok(());
                }
                anyhow::ensure!(got == samples.len(), tx!("FFmpeg stopped in the middle of frame {done}"));
                sensor.develop(&samples, &mut frame, threads);
                to.write_all(&frame).context(tx!("FFmpeg stopped taking the frames"))?;
                done += 1;
            })();
            if sent.is_err() {
                let _ = platform::process::signal_group(child.id(), platform::process::Signal::Kill);
            }
            let status = child.wait()?;
            let said = said.join().unwrap_or_default();
            sent?;
            if !status.success() {
                bail!(tx!("FFmpeg failed to decode it ({status}): {said}", said = last_lines(&said)));
            }
            anyhow::ensure!(done == info.frames, tx!("FFmpeg decoded {done} frames of the clip's {frames}", frames = info.frames));
            Ok("applelog")
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn rates_are_the_fractions_they_stand_for() {
        assert_eq!(rate_of(23.976), (24000, 1001));
        assert_eq!(rate_of(23.976024), (24000, 1001));
        assert_eq!(rate_of(24.0), (24, 1));
        assert_eq!(rate_of(25.0), (25, 1));
        assert_eq!(rate_of(29.97), (30000, 1001));
        assert_eq!(rate_of(59.94), (60000, 1001));
        assert_eq!(rate_of(60.0), (60, 1));
    }

    #[test]
    fn a_tiff_frame_is_read_in_either_byte_order() {
        let dir = std::env::temp_dir().join(format!("editbrain-tiff-{}", std::process::id()));
        std::fs::create_dir_all(&dir).unwrap();
        // 2 by 1 pixels, 16-bit RGBA, one strip after the header, the IFD after it.
        let pixels: [u16; 8] = [1, 2, 3, 65535, 40000, 50000, 60000, 65535];
        for little in [true, false] {
            let w16 = |v: u16| if little { v.to_le_bytes() } else { v.to_be_bytes() };
            let w32 = |v: u32| if little { v.to_le_bytes() } else { v.to_be_bytes() };
            let mut b: Vec<u8> = if little { b"II".to_vec() } else { b"MM".to_vec() };
            b.extend(w16(42));
            b.extend(w32(8 + 16 + 8));
            pixels.iter().for_each(|p| b.extend(w16(*p)));
            [16u16; 4].iter().for_each(|v| b.extend(w16(*v)));  // BitsPerSample's four values, at 24
            let entry = |tag: u16, kind: u16, n: u32, v: u32| {
                let mut e = Vec::new();
                e.extend(w16(tag));
                e.extend(w16(kind));
                e.extend(w32(n));
                if kind == 3 && n == 1 {
                    e.extend(w16(v as u16));
                    e.extend([0, 0]);
                } else {
                    e.extend(w32(v));
                }
                e
            };
            let tags = [entry(256, 4, 1, 2), entry(257, 4, 1, 1), entry(258, 3, 4, 24), entry(259, 3, 1, 1), entry(273, 4, 1, 8), entry(277, 3, 1, 4), entry(279, 4, 1, 16), entry(284, 3, 1, 1)];
            b.extend(w16(tags.len() as u16));
            tags.iter().for_each(|t| b.extend(t));
            b.extend(w32(0));
            let path = dir.join(if little { "l.tif" } else { "b.tif" });
            std::fs::write(&path, &b).unwrap();
            let (w, h, got) = tiff_frame(&path).unwrap();
            let want: Vec<u8> = [1u16, 2, 3, 40000, 50000, 60000].iter().flat_map(|v| v.to_le_bytes()).collect();
            assert_eq!((w, h, got), (2, 1, want), "little-endian file: {little}");
        }
        std::fs::write(dir.join("x.tif"), b"II*\0junk").unwrap();
        assert!(tiff_frame(&dir.join("x.tif")).is_err());
        let _ = std::fs::remove_dir_all(&dir);
    }

    #[test]
    fn raw_files_are_told_by_name() {
        assert_eq!(kind(Path::new("/x/A001.BRAW")), Some(Kind::Braw));
        assert_eq!(kind(Path::new("/x/A001_001.R3D")), Some(Kind::R3d));
        assert_eq!(kind(Path::new("/x/frame.0001.ari")), Some(Kind::Arri));
        assert_eq!(kind(Path::new("/x/clip.mov")), None);
        assert!(Tools::default().has(Kind::R3d).unwrap_err().contains("REDline"));
        // A RED clip's later segments and look file, beside its first segment.
        let dir = std::env::temp_dir().join(format!("editbrain-rdc-{}", std::process::id()));
        std::fs::create_dir_all(&dir).unwrap();
        for n in ["A001_C002_001.R3D", "A001_C002_002.R3D", "A001_C002.RMD", "B001_C001_002.R3D"] {
            std::fs::write(dir.join(n), b"").unwrap();
        }
        assert!(!part_of_a_clip(&dir.join("A001_C002_001.R3D")));
        assert!(part_of_a_clip(&dir.join("A001_C002_002.R3D")));
        assert!(part_of_a_clip(&dir.join("A001_C002.RMD")));
        assert!(!part_of_a_clip(&dir.join("B001_C001_002.R3D")), "a segment whose first is not there is a clip to try");
        let _ = std::fs::remove_dir_all(&dir);
    }

    /// A ProRes RAW frame's header, as one from an Atomos recorder is, for a frame of
    /// `w`x`h` with margins of 8.
    fn prores_raw_header(w: u16, h: u16) -> Vec<u8> {
        let mut f = vec![0u8; 0x88 + 8];
        f[4..8].copy_from_slice(b"prrf");
        f[8..10].copy_from_slice(&0x88u16.to_be_bytes());
        f[12..16].copy_from_slice(b"appl");
        f[16..18].copy_from_slice(&w.to_be_bytes());
        f[18..20].copy_from_slice(&h.to_be_bytes());
        f[20..24].copy_from_slice(&[8, 8, 8, 8]);
        f[26..28].copy_from_slice(&0xef80u16.to_be_bytes());
        let numbers: [f32; 12] = [1.824, 2.082, 0.4940, 0.3544, 0.1013, 0.0751, 0.9680, -0.0433, -0.1330, -0.3447, 1.5668, 11.74];
        for (i, v) in numbers.iter().enumerate() {
            f[28 + 4 * i..32 + 4 * i].copy_from_slice(&v.to_be_bytes());
        }
        f
    }

    #[test]
    fn a_prores_raw_frame_says_how_it_is_developed() {
        let s = Sensor::read(&prores_raw_header(4112, 2176)).unwrap();
        assert_eq!(s.size, (4096, 2160));
        assert_eq!((s.black, s.white, s.phase), (256.0, 0xef80 as f32 + 256.0, (0, 0)));
        assert_eq!(s.balance, (1.824, 2.082));
        // The camera's white (all three alike, balanced) is Rec. 2020's, at the gain.
        let white: Vec<f32> = s.matrix.iter().map(|r| r.iter().sum()).collect();
        assert!(white.iter().all(|v| (v / white[1] - 1.0).abs() < 0.05 && (v - 11.74).abs() < 1.0), "{white:?}");
        assert!(Sensor::read(b"not a frame").is_err());
        let mut odd = prores_raw_header(4112, 2176);
        odd[25] = 1;
        assert!(Sensor::read(&odd).is_err(), "a sensor pattern FFmpeg does not decode is refused");
    }

    #[test]
    fn a_grey_card_develops_grey_with_one_thread_or_many() {
        let s = Sensor::read(&prores_raw_header(64 + 16, 48 + 16)).unwrap();
        let (w, h) = (64usize, 48usize);
        // A neutral card at 1% of the sensor's range: red and blue sites read less, by
        // the white balance.
        let level = 0.01f32;
        let mut samples = vec![0u8; w * h * 2];
        for y in 0..h {
            for x in 0..w {
                let under = match (x & 1, y & 1) {
                    (0, 0) => s.balance.0,
                    (1, 1) => s.balance.1,
                    _ => 1.0,
                };
                let v = (s.black + level / under * (s.white - s.black)).round() as u16;
                samples[(y * w + x) * 2..][..2].copy_from_slice(&v.to_le_bytes());
            }
        }
        let (mut one, mut many) = (vec![0u8; w * h * 6], vec![0u8; w * h * 6]);
        s.develop(&samples, &mut one, 1);
        s.develop(&samples, &mut many, 7);
        assert_eq!(one, many);
        let px = |f: &[u8], i: usize| -> Vec<f64> { (0..3).map(|k| u16::from_le_bytes([f[i * 6 + 2 * k], f[i * 6 + 2 * k + 1]]) as f64 / 65535.0).collect() };
        for i in [0, w - 1, w * (h / 2) + w / 2, w * h - 1] {
            let got = px(&one, i);
            for (k, row) in s.matrix.iter().enumerate() {
                let want = color::log::apple_log_encode((row.iter().sum::<f32>() * level) as f64);
                assert!((got[k] - want).abs() < 0.002, "pixel {i} channel {k}: {} for {want}", got[k]);
            }
        }
        // Past the sensor's full value a site is held there: white, not tinted.
        let full = vec![0xffu8; w * h * 2];
        s.develop(&full, &mut one, 3);
        let top = px(&one, w * (h / 2) + w / 2);
        assert!((top[0] - top[1]).abs() < 0.01 && (top[2] - top[1]).abs() < 0.01 && top[1] > 0.95, "{top:?}");
    }
}
