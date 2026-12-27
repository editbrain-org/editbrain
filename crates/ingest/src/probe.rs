//! What a source file contains, read with ffprobe.

use text::tx;
use std::collections::BTreeMap;
use std::path::Path;
use std::process::Command;

use anyhow::{Context, Result, bail};
use media::time::Rate;
use serde_json::Value;

#[derive(Clone, Debug)]
pub struct VideoStream {
    pub index: u32,
    pub codec: String,
    /// The picture's four-letter code in its file ("apch", "aprh").
    pub tag: String,
    pub profile: String,
    pub width: u32,
    pub height: u32,
    pub pix_fmt: String,
    pub field_order: String,
    pub r_rate: Rate,
    pub avg_rate: Rate,
    pub time_base: Rate,
    pub duration_ts: Option<i64>,
    pub nb_frames: Option<i64>,
    pub primaries: String,
    pub transfer: String,
    pub matrix: String,
    pub range: String,
    /// The turn its display matrix (or old rotate tag) asks for, in degrees: 0, 90, 180
    /// or 270. A phone held upright records sideways and says so here.
    pub rotation: u32,
    /// Its pixels' shape, width to height: (1, 1) for square, as most are; thin-raster
    /// HD (1440x1080 shown at 1920) is (4, 3). Unknown is taken as square.
    pub sar: (u32, u32),
    /// Its picture's data rate, bits per second: the stream's, else the file's (an MXF
    /// of one picture says it there); none when neither says.
    pub bit_rate: Option<u64>,
}

#[derive(Clone, Debug)]
pub struct AudioStream {
    pub index: u32,
    pub codec: String,
    pub channels: u32,
    pub sample_rate: u32,
    pub time_base: Rate,
    pub duration_ts: Option<i64>,
    /// FFmpeg's name for its channel layout ("stereo", "5.1(side)", "FL"); "" if none.
    pub layout: String,
}

#[derive(Clone, Debug)]
pub struct Probe {
    pub format: String,
    pub video: Option<VideoStream>,
    pub audio: Vec<AudioStream>,
    pub timecode: Option<String>,
    pub reel: Option<String>,
    /// The file's tags and its picture stream's (camera make and model, encoder, vendor
    /// keys), the stream's where both have one.
    pub tags: BTreeMap<String, String>,
    /// The file's length in seconds, as its container says (none if it doesn't).
    pub duration: Option<f64>,
}

impl Probe {
    /// A still picture (a photo, a drawing, a generated frame): one image in an image
    /// format (FFmpeg's image readers are "image2" and the "*_pipe" ones), no sound.
    pub fn is_still(&self) -> bool {
        self.video.is_some() && self.audio.is_empty() && self.format.split(',').any(|f| f == "image2" || f.ends_with("_pipe"))
    }
}

impl VideoStream {
    pub fn bit_depth(&self) -> u8 {
        let f = &self.pix_fmt;
        if f.contains("16") {
            16
        } else if f.contains("12") {
            12
        } else if f.contains("10") {
            10
        } else {
            8
        }
    }

    pub fn is_444_or_rgb(&self) -> bool {
        let f = &self.pix_fmt;
        f.starts_with("yuv444") || f.starts_with("yuvj444") || f.starts_with("gbr") || f.contains("rgb") || f.contains("bgr")
    }

    pub fn is_interlaced(&self) -> bool {
        matches!(self.field_order.as_str(), "tt" | "bb" | "tb" | "bt")
    }

    /// Whether its pixels carry alpha (its own transparency), by FFmpeg's format name.
    pub fn has_alpha(&self) -> bool {
        let f = self.pix_fmt.as_str();
        f.starts_with("yuva") || f.starts_with("gbrap") || f.starts_with("ya") || f == "pal8" || ["rgba", "bgra", "argb", "abgr"].iter().any(|k| f.contains(k))
    }

    /// Square pixels: what the engine draws. Anything else is made square at ingest.
    pub fn square(&self) -> bool {
        self.sar.0 == self.sar.1
    }

    /// The width it is shown at: its stored width stretched by its pixels' shape, even.
    pub fn display_width(&self) -> u32 {
        if self.square() || self.sar.1 == 0 { self.width } else { ((self.width as u64 * self.sar.0 as u64 / self.sar.1 as u64) as u32 + 1) & !1 }
    }

    /// Bits of picture per pixel per frame, from its data rate: how much the source
    /// holds, for choosing a profile no bigger than it needs.
    pub fn bits_per_pixel(&self) -> Option<f64> {
        let fps = self.r_rate.as_f64();
        let px = self.width as f64 * self.height as f64;
        self.bit_rate.filter(|_| fps > 0.0 && px > 0.0).map(|b| b as f64 / px / fps)
    }

    pub fn is_rgb(&self) -> bool {
        self.pix_fmt.starts_with("gbr") || self.pix_fmt.contains("rgb") || self.pix_fmt.contains("bgr")
    }
}

fn rotation(s: &Value) -> u32 {
    let side = s["side_data_list"].as_array().into_iter().flatten().find_map(|d| d["rotation"].as_f64());
    let tag = s["tags"]["rotate"].as_str().and_then(|r| r.parse::<f64>().ok());
    (side.or(tag).unwrap_or(0.0).round() as i64).rem_euclid(360) as u32
}

fn rate(v: &Value) -> Rate {
    let s = v.as_str().unwrap_or("0/0");
    let (n, d) = s.split_once('/').unwrap_or((s, "1"));
    let (num, den) = (n.parse().unwrap_or(0), d.parse().unwrap_or(0));
    if den == 0 || num == 0 { Rate { num: 0, den: 1 } } else { Rate { num, den }.reduced() }
}

fn sar(v: &Value) -> (u32, u32) {
    let s = v.as_str().unwrap_or("1:1");
    let (n, d) = s.split_once(':').unwrap_or(("1", "1"));
    match (n.parse::<u32>(), d.parse::<u32>()) {
        (Ok(n), Ok(d)) if n > 0 && d > 0 => (n, d),
        _ => (1, 1),
    }
}

fn int(v: &Value) -> Option<i64> {
    v.as_i64().or_else(|| v.as_str()?.parse().ok())
}

fn string(v: &Value, default: &str) -> String {
    v.as_str().unwrap_or(default).to_string()
}

/// One packet of a file, as ffprobe lists it.
#[derive(Clone, Copy, Debug)]
pub struct Packet {
    pub stream: u32,
    /// Where it is in the file, where ffprobe says.
    pub pos: Option<u64>,
    pub size: u64,
    pub key: bool,
    /// When it is shown, in its stream's time base.
    pub pts: Option<i64>,
}

/// Files under this size are probed and their packets listed in one run of ffprobe:
/// at most a few hundred thousand packets.
pub const SMALL: u64 = 256 << 20;

/// What `path` contains, and its packets if it is small.
pub fn probe_small(path: &Path) -> Result<(Probe, Option<Vec<Packet>>)> {
    if std::fs::metadata(path).is_ok_and(|m| m.len() < SMALL) {
        let (p, l) = probe_with_packets(path)?;
        return Ok((p, Some(l)));
    }
    Ok((probe(path)?, None))
}

#[derive(serde::Deserialize)]
struct RawPacket {
    stream_index: u32,
    #[serde(default)]
    pos: Option<String>,
    #[serde(default)]
    size: Option<String>,
    #[serde(default)]
    flags: Option<String>,
    #[serde(default)]
    pts: Option<i64>,
}

#[derive(serde::Deserialize)]
struct Raw {
    #[serde(default)]
    packets: Vec<RawPacket>,
    #[serde(default)]
    streams: Value,
    #[serde(default)]
    format: Value,
}

pub fn probe(path: &Path) -> Result<Probe> {
    Ok(read(path, false)?.0)
}

/// What a file contains and every packet of every stream, from one run of ffprobe:
/// starting it costs more than its work on a short file, and ingest of many short files
/// is mostly starts. The list is a hundred bytes of text a packet on its way here, so
/// for a long file with sound `probe` and a list of one stream's packets is lighter.
pub fn probe_with_packets(path: &Path) -> Result<(Probe, Vec<Packet>)> {
    read(path, true)
}

fn read(path: &Path, packets: bool) -> Result<(Probe, Vec<Packet>)> {
    let mut cmd = Command::new("ffprobe");
    cmd.args(["-v", "error", "-print_format", "json", "-show_format", "-show_streams"]);
    if packets {
        cmd.args(["-show_entries", "packet=stream_index,pts,pos,size,flags"]);
    }
    let out = cmd.arg(path).output().context(tx!("running ffprobe"))?;
    if !out.status.success() {
        bail!(tx!("not readable media: {stderr}", stderr = String::from_utf8_lossy(&out.stderr).trim()));
    }
    // DNxHR 444 whose color transform is chosen block by block (DaVinci Resolve's DNxHR 444
    // 12-bit): FFmpeg says so and goes on, decoding a picture with the wrong colors.
    if String::from_utf8_lossy(&out.stderr).contains("variable ACT flag") {
        bail!(tx!("DNxHR 444 in a form FFmpeg does not decode (its picture would come out the wrong colors): render it as ProRes 4444 or DNxHR HQX instead"));
    }
    let raw: Raw = serde_json::from_slice(&out.stdout)?;
    let listed = raw
        .packets
        .iter()
        .map(|p| {
            Ok(Packet {
                stream: p.stream_index,
                pos: p.pos.as_deref().and_then(|v| v.trim().parse().ok()),
                size: p.size.as_deref().context("a packet with no size")?.trim().parse()?,  // not text
                key: p.flags.as_deref().is_some_and(|f| f.contains('K')),
                pts: p.pts,
            })
        })
        .collect::<Result<Vec<Packet>>>()?;
    let j = serde_json::json!({"format": raw.format, "streams": raw.streams});
    // ffmpeg reads a text file as ANSI art ("tty"): a paletted "video" its alpha path
    // crashed on. It is no media.
    if j["format"]["format_name"] == "tty" {
        bail!(tx!("a text file, not media"));
    }
    let streams = j["streams"].as_array().cloned().unwrap_or_default();
    let mut p = Probe {
        format: string(&j["format"]["format_name"], ""),
        video: None,
        audio: Vec::new(),
        timecode: j["format"]["tags"]["timecode"].as_str().map(String::from),
        reel: None,
        tags: BTreeMap::new(),
        duration: j["format"]["duration"].as_str().and_then(|d| d.parse().ok()),
    };
    let mut keep = |tags: &Value| {
        for (k, v) in tags.as_object().into_iter().flatten() {
            if let Some(v) = v.as_str() {
                p.tags.insert(k.clone(), v.to_string());
            }
        }
    };
    keep(&j["format"]["tags"]);
    if let Some(v) = streams.iter().find(|s| s["codec_type"] == "video") {
        keep(&v["tags"]);
    }
    for s in &streams {
        let tags = &s["tags"];
        if p.timecode.is_none() {
            p.timecode = tags["timecode"].as_str().map(String::from);
        }
        if p.reel.is_none() {
            p.reel = tags["reel_name"].as_str().map(String::from);
        }
        let index = s["index"].as_u64().unwrap_or(0) as u32;
        match s["codec_type"].as_str() {
            Some("video") if p.video.is_none() && s["disposition"]["attached_pic"].as_i64() != Some(1) => {
                p.video = Some(VideoStream {
                    index,
                    codec: string(&s["codec_name"], ""),
                    tag: string(&s["codec_tag_string"], ""),
                    profile: string(&s["profile"], ""),
                    width: s["width"].as_u64().unwrap_or(0) as u32,
                    height: s["height"].as_u64().unwrap_or(0) as u32,
                    pix_fmt: string(&s["pix_fmt"], ""),
                    field_order: string(&s["field_order"], "unknown"),
                    r_rate: rate(&s["r_frame_rate"]),
                    avg_rate: rate(&s["avg_frame_rate"]),
                    time_base: rate(&s["time_base"]),
                    duration_ts: int(&s["duration_ts"]),
                    nb_frames: int(&s["nb_frames"]),
                    primaries: string(&s["color_primaries"], "unknown"),
                    transfer: string(&s["color_transfer"], "unknown"),
                    matrix: string(&s["color_space"], "unknown"),
                    range: string(&s["color_range"], "unknown"),
                    rotation: rotation(s),
                    sar: sar(&s["sample_aspect_ratio"]),
                    bit_rate: int(&s["bit_rate"]).or_else(|| int(&j["format"]["bit_rate"])).filter(|&b| b > 0).map(|b| b as u64),
                });
            }
            Some("audio") => p.audio.push(AudioStream {
                index,
                codec: string(&s["codec_name"], ""),
                channels: s["channels"].as_u64().unwrap_or(0) as u32,
                sample_rate: int(&s["sample_rate"]).unwrap_or(0) as u32,
                time_base: rate(&s["time_base"]),
                duration_ts: int(&s["duration_ts"]),
                layout: string(&s["channel_layout"], ""),
            }),
            _ => {}
        }
    }
    Ok((p, listed))
}

/// Frame timing from packet timestamps, which catches variable frame rate that the
/// stream's rate fields hide. Reads packets only; nothing is decoded.
#[derive(Clone, Copy, Debug)]
pub struct Timing {
    pub frames: i64,
    pub constant: bool,
    /// Average frames per second over the whole stream.
    pub fps: f64,
}

pub fn scan_timing(path: &Path, v: &VideoStream) -> Result<Timing> {
    let out = Command::new("ffprobe")
        .args(["-v", "error", "-select_streams", &format!("{}", v.index)])
        .args(["-show_entries", "packet=pts,duration", "-of", "csv=p=0"])
        .arg(path)
        .output()
        .context(tx!("running ffprobe for packets"))?;
    if !out.status.success() {
        bail!(tx!("packet scan failed: {stderr}", stderr = String::from_utf8_lossy(&out.stderr).trim()));
    }
    let pts: Vec<i64> = String::from_utf8_lossy(&out.stdout)
        .lines()
        .filter_map(|l| l.split(',').next()?.trim().parse().ok())
        .collect();
    timing(pts, v)
}

/// `scan_timing` from packets already listed (probe_with_packets).
pub fn timing_of(packets: &[Packet], v: &VideoStream) -> Result<Timing> {
    timing(packets.iter().filter(|p| p.stream == v.index).filter_map(|p| p.pts).collect(), v)
}

fn timing(mut pts: Vec<i64>, v: &VideoStream) -> Result<Timing> {
    if pts.len() < 2 {
        bail!("video stream has {pts} timestamped frames", pts = pts.len());  // not text
    }
    pts.sort_unstable();
    let deltas: Vec<i64> = pts.windows(2).map(|w| w[1] - w[0]).collect();
    let (min, max) = (*deltas.iter().min().unwrap(), *deltas.iter().max().unwrap());
    let span = (pts[pts.len() - 1] - pts[0]) as f64 * v.time_base.num as f64 / v.time_base.den as f64;
    Ok(Timing {
        frames: pts.len() as i64,
        // One tick of slack for time bases that can't hold the frame duration exactly.
        constant: max - min <= 1,
        fps: (pts.len() - 1) as f64 / span,
    })
}

/// ffprobe color names to ITU-T H.273 code points. Unknown stays 2.
pub fn h273_primaries(name: &str) -> u8 {
    match name {
        "bt709" => 1,
        "bt470m" => 4,
        "bt470bg" => 5,
        "smpte170m" => 6,
        "smpte240m" => 7,
        "film" => 8,
        "bt2020" => 9,
        "smpte428" => 10,
        "smpte431" => 11,
        "smpte432" => 12,
        _ => 2,
    }
}

pub fn h273_transfer(name: &str) -> u8 {
    match name {
        "bt709" => 1,
        "gamma22" => 4,
        "gamma28" => 5,
        "smpte170m" => 6,
        "smpte240m" => 7,
        "linear" => 8,
        "iec61966-2-4" => 11,
        "bt1361e" => 12,
        "iec61966-2-1" => 13,
        "bt2020-10" => 14,
        "bt2020-12" => 15,
        "smpte2084" => 16,
        "smpte428" => 17,
        "arib-std-b67" => 18,
        _ => 2,
    }
}

pub fn h273_matrix(name: &str) -> u8 {
    match name {
        "gbr" => 0,
        "bt709" => 1,
        "fcc" => 4,
        "bt470bg" => 5,
        "smpte170m" => 6,
        "smpte240m" => 7,
        "ycgco" => 8,
        "bt2020nc" => 9,
        "bt2020c" => 10,
        _ => 2,
    }
}
