//! Decide what ingest does with a probed file, and build the FFmpeg command for it.
//! The rules are the media spec (docs/media-spec.md).

use std::ffi::OsString;
use std::path::Path;

use media::time::Rate;
use serde::{Deserialize, Serialize};

use crate::probe::{Probe, Timing, VideoStream};

pub const MAX_AUDIO_TRACKS: usize = 24;

#[derive(Clone, Debug, Serialize, Deserialize, PartialEq)]
pub enum Plan {
    /// Already meets the spec: index the source where it is.
    IndexInPlace,
    Transcode(Box<Transcode>),
    /// Sound with no picture, rewritten as mono 24-bit 48 kHz tracks.
    Sound(Box<SoundTranscode>),
    Reject(String),
}

#[derive(Clone, Debug, Serialize, Deserialize, PartialEq)]
pub struct SoundTranscode {
    /// (audio stream index, channel) for each mono output track, in order.
    pub audio: Vec<(u32, u32)>,
    pub dropped_audio_channels: u32,
    /// The longest stream's length at 48 kHz, which every track is padded to when the
    /// tracks come from several streams; None when they all come from one.
    pub samples: Option<i64>,
}

#[derive(Clone, Debug, Serialize, Deserialize, PartialEq)]
pub struct Transcode {
    /// Video already meets the spec, so it's copied; only audio and container change.
    pub copy_video: bool,
    pub profile: String,
    pub pix_fmt: String,
    pub rate: (i64, i64),
    /// Frames the output will hold. Audio is padded or trimmed to exactly this length.
    pub frames: i64,
    /// Set when a variable or unsupported rate was conformed; logged in the catalog.
    pub conformed_from: Option<String>,
    pub deinterlace: bool,
    /// (audio stream index, channel) for each mono output track, in order.
    pub audio: Vec<(u32, u32)>,
    pub dropped_audio_channels: u32,
    pub timecode: String,
    pub reel: Option<String>,
    pub color: [String; 3],
    /// A shot with its own transparency: its alpha element's gray format (FFV1, lossless),
    /// which `ffmpeg_args` writes beside the picture. Older plans have none.
    #[serde(default)]
    pub alpha: Option<String>,
    /// A still: one frame, which the engine holds for as long as it is cut in.
    #[serde(default)]
    pub still: bool,
    /// The size it is cropped to (a still of odd width or height loses its last column
    /// or row: DNxHR's sizes are even).
    #[serde(default)]
    pub crop: Option<(u32, u32)>,
    /// The size it is scaled to, its pixels made square: thin-raster HD (1440x1080 shown
    /// at 1920) is written at 1920x1080. Older plans have none.
    #[serde(default)]
    pub scale: Option<(u32, u32)>,
    /// The matrix a Y'CbCr source's frames are taken to R'G'B' with, when the picture is
    /// made R'G'B' (CineForm's 12 bits are): the source's own, or BT.709 where it names
    /// none, as the engine reads an untagged picture. `color` then says R'G'B'.
    #[serde(default)]
    pub from_matrix: Option<String>,
    /// An R'G'B' picture whose values are in video's range (black at 16 of 255, white at
    /// 235), spread to the whole range as it is made: see `video_levels`.
    #[serde(default)]
    pub video_levels: bool,
}

/// The width a picture `width` across is made CineForm at, when it is not its own:
/// FFmpeg's CineForm encoder takes widths that are multiples of 16 only.
pub fn cineform_width(width: u32) -> Option<u32> {
    (width % 16 != 0 && width >= 16).then_some(width - width % 16)
}

/// The rate a still's one frame is written at. It shows for as long as it is cut in,
/// at whatever rate the sequence plays, so this is only the file's.
pub const STILL_RATE: (i64, i64) = (24000, 1001);

/// A still picture: one frame, its color sRGB unless it says otherwise, any bit depth
/// (taken to 10-bit), an odd size cropped to even.
fn plan_still(v: &VideoStream) -> Plan {
    let (w, h) = (v.width & !1, v.height & !1);
    if w == 0 || h == 0 {
        return Plan::Reject(format!("a still of {}x{} is too small", v.width, v.height));
    }
    let alpha = v.has_alpha();
    // A palette picture (a PNG of few colors) is RGB.
    let (profile, pix_fmt) = if v.pix_fmt == "pal8" { ("dnxhr_444", "gbrp10le") } else { target(v) };
    let tag = |s: &str, default: &str| if s.is_empty() || s == "unknown" || s == "unspecified" || s == "reserved" { default.to_string() } else { s.to_string() };
    // Pictures are sRGB unless tagged: BT.709 primaries, the sRGB curve; a YUV one (a
    // JPEG) has the matrix it was made with, BT.601.
    let matrix = if v.is_rgb() || v.pix_fmt == "pal8" { "gbr" } else { "bt470bg" };
    Plan::Transcode(Box::new(Transcode {
        copy_video: false,
        profile: profile.into(),
        pix_fmt: pix_fmt.into(),
        rate: STILL_RATE,
        frames: 1,
        conformed_from: None,
        deinterlace: false,
        audio: Vec::new(),
        dropped_audio_channels: 0,
        timecode: "00:00:00:00".into(),
        reel: None,
        color: [tag(&v.primaries, "bt709"), tag(&v.transfer, "iec61966-2-1"), tag(&v.matrix, matrix)],
        alpha: alpha.then(|| media::frame::PixelFormat::from_ffmpeg(pix_fmt).map_or("gray16le", |f| f.alpha_ffmpeg()).to_string()),
        still: true,
        crop: ((w, h) != (v.width, v.height)).then_some((w, h)),
        // A picture of other than square pixels is shown as wide as it is meant to be.
        scale: (!v.square()).then(|| (v.display_width() & !1, h)),
        from_matrix: None,
        video_levels: false,
    }))
}

/// A video file of one frame and no sound: a still. Avid keeps an imported picture so,
/// a one-frame MXF its clip holds for as long as it is cut in; there are no frame times
/// to measure in it.
fn one_frame(p: &Probe, v: &VideoStream, timing: Option<&Timing>) -> bool {
    if !p.audio.is_empty() {
        return false;
    }
    match timing {
        Some(t) => t.frames == 1,
        None => {
            let fps = if v.r_rate.den > 0 { v.r_rate.num as f64 / v.r_rate.den as f64 } else { 0.0 };
            v.nb_frames == Some(1) || p.duration.is_some_and(|d| fps > 0.0 && d * fps < 1.5)
        }
    }
}

/// What `Transcode::profile` says of a picture made as CineForm, not as a DNxHR profile.
pub const CINEFORM: &str = "cineform";

/// The house format's profile and pixel format for a source, by bit depth and chroma:
/// a DNxHR profile, or CineForm for 12 bits and deeper (FFmpeg writes DNxHR to 10 bits;
/// its CineForm holds 12, as R'G'B').
fn target(v: &VideoStream) -> (&'static str, &'static str) {
    if v.bit_depth() >= 12 && !v.has_alpha() {
        (CINEFORM, "gbrp12le")
    } else if v.is_444_or_rgb() {
        ("dnxhr_444", if v.is_rgb() { "gbrp10le" } else { "yuv444p10le" })
    } else if v.bit_depth() >= 10 {
        ("dnxhr_hqx", "yuv422p10le")
    } else {
        ("dnxhr_hq", "yuv422p")
    }
}

/// DNxHR's 8-bit profiles' data, bits per pixel per frame (Avid's rates at 1080p 23.976:
/// LB 36 Mb/s, SQ 116, HQ 176; DNxHR's rate goes with size and frame rate).
const DNXHR_8BIT_BPP: [(&str, f64); 2] = [("dnxhr_lb", 0.73), ("dnxhr_sq", 2.34)];

/// For moving pictures: as `target`, but an 8-bit source is written in the smallest
/// profile that holds as much as it does, never a bigger one than it needs: an offline
/// file (Avid's JFIF 15:1s, an H.264 proxy) goes to DNxHR LB, not HQ. A source whose
/// data rate isn't known goes to HQ.
fn target_for_rate(v: &VideoStream) -> (&'static str, &'static str) {
    let t = target(v);
    if t.0 != "dnxhr_hq" {
        return t;
    }
    match v.bits_per_pixel() {
        Some(bpp) => DNXHR_8BIT_BPP.iter().find(|&&(_, cap)| bpp <= cap).map_or(t, |&(p, _)| (p, "yuv422p")),
        None => t,
    }
}

/// The DNx pictures kept as they are, never encoded again (an offline
/// file in a bigger format is waste): every DNxHD (Avid's 36, 45, 80,
/// 115/120, 175, 185...) and every DNxHR profile, by ffprobe's profile name, with the
/// pixel formats the engine reads for each.
pub const KEPT_DNX: [(&str, &[&str]); 6] = [
    ("DNXHD", &["yuv422p", "yuv422p10le"]),
    ("DNXHR LB", &["yuv422p"]),
    ("DNXHR SQ", &["yuv422p"]),
    ("DNXHR HQ", &["yuv422p"]),
    ("DNXHR HQX", &["yuv422p10le"]),
    ("DNXHR 444", &["yuv444p10le", "gbrp10le"]),
];

/// A DNx picture the library can hold as it is: a kept profile, square pixels.
pub fn dnx_kept(v: &VideoStream) -> bool {
    v.codec == "dnxhd" && v.square() && KEPT_DNX.iter().any(|&(pr, fmts)| v.profile == pr && fmts.contains(&v.pix_fmt.as_str()))
}

/// The ProRes pictures cut where they are, by ffprobe's profile name: the 422 family at
/// 10 bits, and 4444 and 4444 XQ at 12 (without alpha: a shot with alpha is made anew,
/// its alpha an element beside it).
pub const KEPT_PRORES: [&str; 6] = ["Proxy", "LT", "Standard", "HQ", "4444", "XQ"];

/// A ProRes picture the engine plays as it is: a kept profile in the format it decodes
/// to (4:2:2 10-bit, or 4:4:4 12-bit for 4444 and XQ), square pixels.
pub fn prores_kept(v: &VideoStream) -> bool {
    let fmt = if matches!(v.profile.as_str(), "4444" | "XQ") { "yuv444p12le" } else { "yuv422p10le" };
    v.codec == "prores" && v.square() && v.pix_fmt == fmt && KEPT_PRORES.contains(&v.profile.as_str())
}

/// A CineForm picture the engine plays as it is: 12-bit R'G'B' (what ingest makes of
/// 12-bit footage) or 10-bit 4:2:2, square pixels.
pub fn cineform_kept(v: &VideoStream) -> bool {
    v.codec == "cfhd" && v.square() && matches!(v.pix_fmt.as_str(), "gbrp12le" | "yuv422p10le")
}

/// Whether a CineForm R'G'B' picture's values are in video's range, not the whole range.
/// CineForm files do not say, and their writers differ: FFmpeg, which makes the
/// library's own, writes and reads the whole range (and says it made the file, in the
/// picture's `encoder` tag); DaVinci Resolve writes and reads black at 16 of 255 and
/// white at 235. A file FFmpeg did not write is taken as Resolve's is, and is made anew
/// with its values spread, since the engine reads R'G'B' as the whole range.
pub fn video_levels(p: &Probe) -> bool {
    p.video.as_ref().is_some_and(|v| v.codec == "cfhd" && v.is_rgb()) && !p.tags.get("encoder").is_some_and(|e| e.starts_with("Lavc"))
}

/// A picture the library holds as it is, never encoded again: kept DNx, ProRes or CineForm.
pub fn picture_kept(v: &VideoStream) -> bool {
    dnx_kept(v) || prores_kept(v) || cineform_kept(v)
}

/// A container the engine reads pictures and sound out of where they lie: QuickTime, or
/// MXF holding DNx or sound alone (Avid's media files, a track a file).
pub fn container_read(p: &Probe) -> bool {
    let is = |name: &str| p.format.split(',').any(|f| f == name);
    is("mov") || (is("mxf") && p.video.as_ref().is_none_or(|v| v.codec == "dnxhd"))
}

/// Whether a file's streams are what the engine plays as they are, so far as its
/// container says without reading its frames: a kept picture, upright, progressive, in
/// QuickTime, with house-format sound (or sound alone in the house format). Ingest's own
/// plan decides when it runs (a varying frame rate still sends it to a transcode); this is
/// for saying beforehand what a batch is.
pub fn plays_as_it_is(p: &Probe) -> bool {
    let mov = container_read(p);
    match &p.video {
        None => mov && !p.audio.is_empty() && audio_in_spec(p),
        Some(v) => mov && !p.is_still() && picture_kept(v) && !v.has_alpha() && !v.is_interlaced() && v.rotation == 0 && audio_in_spec(p),
    }
}

/// Each source channel as a mono track, to the track limit, and how many were dropped.
fn mono_tracks(p: &Probe) -> (Vec<(u32, u32)>, u32) {
    let mut audio = Vec::new();
    let mut dropped = 0;
    for a in &p.audio {
        for ch in 0..a.channels {
            if audio.len() < MAX_AUDIO_TRACKS {
                audio.push((a.index, ch));
            } else {
                dropped += 1;
            }
        }
    }
    (audio, dropped)
}

fn audio_in_spec(p: &Probe) -> bool {
    p.audio.iter().map(|a| a.channels as usize).sum::<usize>() <= MAX_AUDIO_TRACKS && p.audio.iter().all(sound_read_as_it_is)
}

/// Sound the engine reads where it is: 48 kHz PCM, 16, 24 or 32 bits whole or 32
/// floating, either byte order, any number of channels to a track (each channel plays
/// as a track of its own).
pub fn sound_read_as_it_is(a: &crate::probe::AudioStream) -> bool {
    crate::mov::Pcm::of_codec(&a.codec).is_some() && a.sample_rate == 48_000 && a.channels >= 1
}

/// Sound with no picture: indexed in place when it is already the house format's sound
/// in QuickTime, else rewritten.
fn plan_sound(p: &Probe, where_it_is: bool) -> Plan {
    if p.audio.is_empty() {
        return Plan::Reject("no picture or sound".into());
    }
    if where_it_is && audio_in_spec(p) && container_read(p) {
        return Plan::IndexInPlace;
    }
    let (audio, dropped) = mono_tracks(p);
    let several = audio.iter().any(|&(s, _)| s != audio[0].0);
    let samples = several
        .then(|| {
            p.audio
                .iter()
                .map(|a| a.duration_ts.map(|ts| media::time::Time::new(ts * a.time_base.num, a.time_base.den).to_samples_ceil()))
                .collect::<Option<Vec<i64>>>()
                .and_then(|v| v.into_iter().max())
        })
        .flatten();
    Plan::Sound(Box::new(SoundTranscode { audio, dropped_audio_channels: dropped, samples }))
}

pub fn plan(p: &Probe, timing: Option<Timing>) -> Plan {
    plan_of(p, timing, true, true)
}

/// The plan for the file a camera raw clip was developed into: as `plan`, but a clip of
/// one frame is kept as it was developed (12-bit CineForm), not made a still's 10-bit
/// picture; the catalog still says it is a still.
pub fn plan_developed(p: &Probe, timing: Option<Timing>) -> Plan {
    plan_of(p, timing, true, false)
}

/// The plan for a file that is not to be read where it is: an MXF whose streams are
/// right but whose layout the engine's reader cannot follow (a header written over, a
/// wrapping it does not know) is made anew in the library, its picture copied as it is.
pub fn plan_made(p: &Probe, timing: Option<Timing>) -> Plan {
    plan_of(p, timing, false, true)
}

fn plan_of(p: &Probe, timing: Option<Timing>, where_it_is: bool, stills: bool) -> Plan {
    let Some(v) = &p.video else {
        return plan_sound(p, where_it_is);
    };
    if stills && (p.is_still() || one_frame(p, v, timing.as_ref())) {
        return plan_still(v);
    }
    let Some(t) = timing else {
        return Plan::Reject("video has no readable frame timestamps".into());
    };
    if v.width == 0 || v.height == 0 || v.width % 2 == 1 || v.height % 2 == 1 {
        return Plan::Reject(format!("frame size {}x{} must be even and non-zero", v.width, v.height));
    }
    // A shot with alpha (ProRes 4444 decodes as 12-bit) comes to 10-bit, its alpha
    // element keeping every level; other 12-bit footage is made CineForm, at 12 bits.
    let alpha = v.has_alpha();

    let (profile, pix_fmt) = target_for_rate(v);
    // Trust the rate the camera declares when frames actually arrive near it: phones
    // declare 30 and drop frames in low light, so their average sits below 30.
    let declared = v.r_rate;
    let off = |tolerance: f64| (t.fps - declared.as_f64()).abs() / declared.as_f64() < tolerance;
    let nominal = declared.is_clip_rate() && off(0.05);
    let constant = t.constant && nominal && off(0.001);
    let rate = if nominal { declared } else { Rate::nearest_clip_rate(t.fps) };
    let conformed_from = (!constant).then(|| {
        format!("{} fps{}", round2(t.fps), if t.constant { "" } else { " variable" })
    });
    let deinterlace = v.is_interlaced();
    // A conformed source keeps its running time: n frames over n/fps seconds.
    let frames = if constant { t.frames } else { (t.frames as f64 / t.fps * rate.as_f64() + 1e-6).floor() as i64 };

    let (audio, dropped) = mono_tracks(p);
    let from_matrix = (pix_fmt.starts_with("gbr") && !v.is_rgb())
        .then(|| if v.matrix == "unknown" || v.matrix.is_empty() { "bt709".to_string() } else { v.matrix.clone() });

    // Any DNx picture in a kept profile is copied as it is (an Avid MXF's DNxHD 36 is
    // rewrapped, not made five times bigger); anything else is encoded as `profile`.
    let video_levels = video_levels(p);
    let video_ok = !alpha
        && picture_kept(v)
        && !video_levels
        && constant
        && !deinterlace
        // A turned picture is made upright (FFmpeg applies the turn as it decodes), so
        // portrait comes out portrait and nothing downstream reads the flag.
        && v.rotation == 0;
    let audio_ok = audio_in_spec(p);
    if where_it_is && video_ok && audio_ok && container_read(p) {
        return Plan::IndexInPlace;
    }

    let made_cineform = !video_ok && profile == CINEFORM;
    Plan::Transcode(Box::new(Transcode {
        copy_video: video_ok,
        profile: profile.into(),
        pix_fmt: pix_fmt.into(),
        rate: (rate.num, rate.den),
        frames,
        conformed_from,
        deinterlace,
        audio,
        dropped_audio_channels: dropped,
        timecode: p.timecode.clone().unwrap_or_else(|| "00:00:00:00".into()),
        reel: p.reel.clone(),
        color: [v.primaries.clone(), v.transfer.clone(), if from_matrix.is_some() { "gbr".into() } else { v.matrix.clone() }],
        alpha: alpha.then(|| media::frame::PixelFormat::from_ffmpeg(pix_fmt).map_or("gray16le", |f| f.alpha_ffmpeg()).to_string()),
        still: false,
        // CineForm's widths are multiples of 16: a picture made CineForm loses its odd
        // columns, evenly from each side (one whose pixels are made square is scaled
        // to such a width instead).
        crop: (made_cineform && v.square()).then(|| cineform_width(v.width)).flatten().map(|w| (w, v.height)),
        // Pixels made square: shown as the source shows them.
        scale: (!v.square()).then(|| (if made_cineform { cineform_width(v.display_width()).unwrap_or(v.display_width()) } else { v.display_width() }, v.height)),
        from_matrix,
        video_levels,
    }))
}

/// The codecs whose frames lean on the frames around them (long-GOP), the long-GOP helper
/// serves while their copy is made.
pub const LONG_GOP: [&str; 7] = ["h264", "hevc", "av1", "vp9", "vp8", "mpeg2video", "mpeg4"];

/// Whether a long-GOP file planned `t` can be cut at once, its picture served by the
/// long-GOP helper while its copy is made (docs/media-resolution-spec.md, Cut at once): its
/// copy is the same frames as decoded, only their pixel format changed. A turned,
/// interlaced, conformed, scaled or cropped picture, a 12-bit one (made R'G'B') and one with
/// its own alpha is copied before it is cut (`copied_first` says which).
pub fn servable(t: &Transcode, v: &VideoStream) -> bool {
    long_gop(t, v) && copied_first(t, v).is_none()
}

/// A long-GOP picture ingest makes a copy of.
fn long_gop(t: &Transcode, v: &VideoStream) -> bool {
    LONG_GOP.contains(&v.codec.as_str()) && !t.copy_video && !t.still
}

/// Why a long-GOP file planned `t` is copied before it can be cut, in words that follow
/// "because": what its copy changes beyond the pixel format, which the helper does not
/// serve. None for one that can be cut at once, and for a file that is not long-GOP.
pub fn copied_first(t: &Transcode, v: &VideoStream) -> Option<&'static str> {
    if !long_gop(t, v) {
        return None;
    }
    Some(if v.rotation != 0 {
        "its picture is turned"
    } else if t.deinterlace {
        "it is interlaced"
    } else if t.conformed_from.is_some() {
        "its frame rate is conformed"
    } else if t.scale.is_some() && !v.square() {
        "its pixels are not square (an anamorphic or thin-raster picture), so its picture is scaled"
    } else if t.scale.is_some() {
        "its picture is scaled"
    } else if t.crop.is_some() {
        "its picture is cropped"
    } else if t.alpha.is_some() {
        "it has alpha"
    } else if t.from_matrix.is_some() || t.video_levels {
        "its colors are converted"
    } else if !t.pix_fmt.starts_with("yuv") {
        "it is made R'G'B' (a 12-bit picture)"
    } else {
        return None;
    })
}

fn round2(x: f64) -> f64 {
    (x * 100.0).round() / 100.0
}

/// The most threads FFmpeg's encoders are given: its DNxHD encoder refuses to open with
/// more than 64, so a machine with more cores than that failed every picture it made.
pub const MOST_THREADS: usize = 64;

/// `threads` as FFmpeg's -threads takes it for an encoder.
pub fn ffmpeg_threads(threads: usize) -> String {
    threads.clamp(1, MOST_THREADS).to_string()
}

impl Transcode {
    /// FFmpeg arguments to write `out` (QuickTime) from `src`, and its alpha element to
    /// `alpha` when the plan has one.
    pub fn ffmpeg_args(&self, src: &Path, video_index: u32, threads: usize, out: &Path, alpha: Option<&Path>) -> Vec<OsString> {
        let mut a: Vec<OsString> = Vec::new();
        let mut push = |s: &str| a.push(s.into());
        for s in ["-nostdin", "-hide_banner", "-loglevel", "error", "-y", "-i"] {
            push(s);
        }
        a.push(src.into());
        let mut push = |s: &str| a.push(s.into());
        push("-threads");
        push(&ffmpeg_threads(threads));

        let mut graph = Vec::new();
        if !self.copy_video {
            // The frames are said to be in the colors the file will be tagged with before
            // anything else: FFmpeg 8 and on convert between an input's colors and the
            // output's when they differ, and an untagged still (a JPEG, sRGB by our rule)
            // was converted from "unknown" to sRGB, changing its picture (seen
            // with FFmpeg 9; 6.1 never converted). The range is left to convert.
            let params: Vec<String> = ["color_primaries", "color_trc", "colorspace"]
                .iter()
                .zip(&self.color)
                .map(|(k, v)| (k, if *k == "colorspace" { self.from_matrix.as_ref().unwrap_or(v) } else { v }))
                .filter(|(_, v)| *v != "unknown" && !v.is_empty())
                .map(|(k, v)| format!("{k}={v}"))
                .collect();
            let tagged = if params.is_empty() { String::new() } else { format!("setparams={},", params.join(":")) };
            // CineForm R'G'B' decodes to 12 bits: 16 and 235 of 255 are 256 and 3760 there.
            let tagged = if self.video_levels {
                let spread = "clip((val-256)*4095/3504\\,0\\,4095)";
                format!("{tagged}format={},lutrgb=r={spread}:g={spread}:b={spread},", if self.alpha.is_some() { "gbrap12le" } else { "gbrp12le" })
            } else {
                tagged
            };
            let mut chain = Vec::new();
            if self.deinterlace {
                chain.push("bwdif=mode=send_frame:parity=auto:deint=all".to_string());
            }
            if self.conformed_from.is_some() {
                chain.push(format!("fps={}/{},trim=end_frame={}", self.rate.0, self.rate.1, self.frames));
            }
            if let Some((w, h)) = self.crop {
                // A still's odd last column or row; a CineForm picture's odd columns,
                // from both sides.
                chain.push(if self.still { format!("crop={w}:{h}:0:0") } else { format!("crop={w}:{h}") });
            }
            if let Some((w, h)) = self.scale {
                chain.push(format!("scale={w}:{h}:flags=lanczos"));
            }
            // Square pixels, said so: the gate takes nothing else, and a crop of an odd
            // size would otherwise leave a shape like 2001:2002 behind.
            chain.push("setsar=1".to_string());
            match (&self.alpha, alpha) {
                // The picture and its alpha from the same frames, each deinterlaced and
                // timed the same way (bwdif would drop the alpha plane, so it comes after).
                (Some(grey), Some(_)) => {
                    let timed: String = chain.iter().map(|c| format!(",{c}")).collect();
                    // A palette picture's alpha is in its palette: made RGBA first.
                    let open = if self.still { "format=rgba64le," } else { "" };
                    graph.push(format!("[0:{video_index}]{tagged}{open}split[pv][pa]"));
                    graph.push(format!("[pv]format={}{timed}[v]", self.pix_fmt));
                    graph.push(format!("[pa]alphaextract,format={grey}{timed}[alpha]"));
                }
                _ => {
                    chain.push(format!("format={}", self.pix_fmt));
                    graph.push(format!("[0:{}]{}{}[v]", video_index, tagged, chain.join(",")));
                }
            }
        }

        // Each source channel becomes its own mono 48 kHz track, padded or trimmed to
        // exactly the picture's length in samples.
        let rate = media::time::Rate { num: self.rate.0, den: self.rate.1 };
        let samples = rate.frame_to_sample(self.frames);
        mono_graph(&self.audio, Some(samples), &mut graph);
        if !graph.is_empty() {
            push("-filter_complex");
            push(&graph.join(";"));
        }

        if self.copy_video {
            push("-map");
            push(&format!("0:{video_index}"));
            push("-c:v");
            push("copy");
        } else {
            push("-map");
            push("[v]");
            if self.profile == CINEFORM {
                // Its finest setting: at UHD about the size of DNxHR 444, and closer to the source.
                for s in ["-c:v", "cfhd", "-quality", "film3+", "-pix_fmt", &self.pix_fmt] {
                    push(s);
                }
            } else {
                for s in ["-c:v", "dnxhd", "-profile:v", &self.profile, "-pix_fmt", &self.pix_fmt] {
                    push(s);
                }
            }
            push("-r");
            push(&format!("{}/{}", self.rate.0, self.rate.1));
            push("-fps_mode");
            push("cfr");
            let names = ["-color_primaries", "-color_trc", "-colorspace"];
            for (flag, value) in names.iter().zip(&self.color) {
                if value != "unknown" && !value.is_empty() {
                    push(flag);
                    // ffprobe calls RGB's matrix "gbr"; FFmpeg's option takes "rgb".
                    push(if *flag == "-colorspace" && value == "gbr" { "rgb" } else { value });
                }
            }
            push("-color_range");
            push("tv");
            if self.still {
                push("-frames:v");
                push("1");
            }
        }
        map_mono(self.audio.len(), &mut a);
        let mut push = |s: &str| a.push(s.into());
        push("-timecode");
        push(&self.timecode);
        if let Some(reel) = &self.reel {
            push("-metadata:s:v:0");
            push(&format!("reel_name={reel}"));
        }
        push("-f");
        push("mov");
        a.push(out.into());
        if let (Some(grey), Some(path)) = (&self.alpha, alpha) {
            // Lossless, every frame on its own, in slices so one decodes on several cores.
            for s in ["-map", "[alpha]", "-c:v", "ffv1", "-level", "3", "-g", "1", "-slices", "16", "-slicecrc", "0", "-pix_fmt", grey] {
                a.push(s.into());
            }
            a.push("-r".into());
            a.push(format!("{}/{}", self.rate.0, self.rate.1).into());
            if self.still {
                a.push("-frames:v".into());
                a.push("1".into());
            }
            for s in ["-fps_mode", "cfr", "-f", "mov"] {
                a.push(s.into());
            }
            a.push(path.into());
        }
        a
    }
}

/// Filters splitting `audio`'s channels into mono 48 kHz tracks `[a0]`, `[a1]`...,
/// each padded or trimmed to `samples` if given.
fn mono_graph(audio: &[(u32, u32)], samples: Option<i64>, graph: &mut Vec<String>) {
    let fit = samples.map(|n| format!(",apad=whole_len={n},atrim=end_sample={n}")).unwrap_or_default();
    let mut by_stream: Vec<(u32, Vec<(usize, u32)>)> = Vec::new();
    for (k, &(s, ch)) in audio.iter().enumerate() {
        match by_stream.last_mut() {
            Some((last, chans)) if *last == s => chans.push((k, ch)),
            _ => by_stream.push((s, vec![(k, ch)])),
        }
    }
    for (s, chans) in &by_stream {
        let n = chans.len();
        let resample = "aresample=48000:first_pts=0";
        if n == 1 && chans[0].1 == 0 {
            graph.push(format!("[0:{s}]{resample},pan=mono|c0=c0{fit}[a{}]", chans[0].0));
        } else {
            let labels: String = (0..n).map(|i| format!("[s{s}_{i}]")).collect();
            graph.push(format!("[0:{s}]{resample},asplit={n}{labels}"));
            for (i, (k, ch)) in chans.iter().enumerate() {
                graph.push(format!("[s{s}_{i}]pan=mono|c0=c{ch}{fit}[a{k}]"));
            }
        }
    }
}

/// Map the `n` mono tracks `mono_graph` made, as 24-bit 48 kHz PCM.
fn map_mono(n: usize, a: &mut Vec<OsString>) {
    for k in 0..n {
        a.push("-map".into());
        a.push(format!("[a{k}]").into());
    }
    if n > 0 {
        for s in ["-c:a", "pcm_s24le", "-ar", "48000"] {
            a.push(s.into());
        }
    }
}

impl SoundTranscode {
    /// FFmpeg arguments to write `out` (QuickTime, sound only) from `src`.
    pub fn ffmpeg_args(&self, src: &Path, threads: usize, out: &Path) -> Vec<OsString> {
        let mut a: Vec<OsString> = ["-nostdin", "-hide_banner", "-loglevel", "error", "-y", "-i"].iter().map(Into::into).collect();
        a.push(src.into());
        a.push("-threads".into());
        a.push(ffmpeg_threads(threads).into());
        let mut graph = Vec::new();
        mono_graph(&self.audio, self.samples, &mut graph);
        a.push("-filter_complex".into());
        a.push(graph.join(";").into());
        map_mono(self.audio.len(), &mut a);
        for s in ["-map_metadata", "-1", "-f", "mov"] {
            a.push(s.into());
        }
        a.push(out.into());
        a
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::probe::{AudioStream, VideoStream};

    fn video(pix_fmt: &str, rate: Rate, field_order: &str) -> VideoStream {
        VideoStream {
            index: 0,
            codec: "h264".into(),
            tag: String::new(),
            profile: String::new(),
            width: 1920,
            height: 1080,
            pix_fmt: pix_fmt.into(),
            field_order: field_order.into(),
            r_rate: rate,
            avg_rate: rate,
            time_base: Rate { num: 1, den: 90000 },
            duration_ts: None,
            nb_frames: None,
            primaries: "bt709".into(),
            transfer: "bt709".into(),
            matrix: "bt709".into(),
            range: "tv".into(),
            rotation: 0,
            sar: (1, 1),
            bit_rate: None,
        }
    }

    #[test]
    fn an_encoder_is_never_given_more_threads_than_it_opens_with() {
        assert_eq!(ffmpeg_threads(80), "64");
        assert_eq!(ffmpeg_threads(12), "12");
        assert_eq!(ffmpeg_threads(0), "1");
    }

    fn probe(v: VideoStream, audio: Vec<AudioStream>) -> Probe {
        Probe { format: "mov,mp4,m4a,3gp,3g2,mj2".into(), video: Some(v), audio, timecode: None, reel: None, tags: Default::default(), duration: None }
    }

    fn timing(frames: i64, fps: f64, constant: bool) -> Option<Timing> {
        Some(Timing { frames, constant, fps })
    }

    fn transcode(p: Plan) -> Transcode {
        match p {
            Plan::Transcode(t) => *t,
            other => panic!("expected a transcode, got {other:?}"),
        }
    }

    #[test]
    fn phone_keeps_its_declared_rate() {
        // iPhone: declares 30, averages 29.64 because of dropped frames.
        let t = transcode(plan(&probe(video("yuv420p10le", Rate::R30, "progressive"), vec![]), timing(2551, 29.64, false)));
        assert_eq!(t.rate, (30, 1));
        assert_eq!(t.profile, "dnxhr_hqx");
        assert!(t.conformed_from.is_some());
        assert_eq!(t.frames, 2581);
    }

    #[test]
    fn even_frames_near_the_declared_rate_are_constant() {
        // product-cam: avg_frame_rate 1000000/33333, packets evenly spaced.
        let t = transcode(plan(&probe(video("yuv420p", Rate::R30, "progressive"), vec![]), timing(159, 30.0003, true)));
        assert_eq!(t.rate, (30, 1));
        assert!(t.conformed_from.is_none());
        assert_eq!(t.frames, 159);
    }

    #[test]
    fn unsupported_rate_goes_to_nearest() {
        let t = transcode(plan(&probe(video("yuv420p", Rate { num: 15, den: 1 }, "progressive"), vec![]), timing(150, 15.0, true)));
        assert_eq!(t.rate, (24000, 1001));
    }

    #[test]
    fn interlaced_is_deinterlaced_at_frame_rate() {
        let t = transcode(plan(&probe(video("yuv420p", Rate::R29_97, "tt"), vec![]), timing(150, 29.97, true)));
        assert!(t.deinterlace);
        assert_eq!(t.rate, (30000, 1001));
    }

    /// A picture made CineForm at a width the encoder does not take loses its odd
    /// columns from both sides; one it takes, and a picture made DNxHR, are left alone.
    #[test]
    fn cineform_widths_are_multiples_of_16() {
        assert_eq!(cineform_width(1998), Some(1984));
        assert_eq!(cineform_width(2048), None);
        assert_eq!(cineform_width(4608), None);
        assert_eq!(cineform_width(8), None);
    }

    #[test]
    fn twelve_bit_is_made_cineform_keeping_its_bits() {
        // Y'CbCr with no matrix named: taken to R'G'B' as the engine reads it, by BT.709.
        let t = transcode(plan(&probe(video("yuv422p12le", Rate::R24, "progressive"), vec![]), timing(48, 24.0, true)));
        assert_eq!((t.profile.as_str(), t.pix_fmt.as_str()), (CINEFORM, "gbrp12le"));
        assert_eq!((t.from_matrix.as_deref(), t.color[2].as_str()), (Some("bt709"), "gbr"));
        let args: Vec<String> = t.ffmpeg_args(Path::new("a.mkv"), 0, 4, Path::new("b.mov"), None).iter().map(|a| a.to_string_lossy().into_owned()).collect();
        assert!(args.windows(2).any(|w| w == ["-c:v", "cfhd"]) && args.windows(2).any(|w| w == ["-colorspace", "rgb"]), "{args:?}");
        assert!(args.iter().any(|a| a.contains("colorspace=bt709")), "the frames are said to be BT.709 before they are made R'G'B': {args:?}");
        // Its own matrix where it names one; an R'G'B' source needs none.
        let mut wide = video("yuv444p12le", Rate::R24, "progressive");
        wide.matrix = "bt2020nc".into();
        assert_eq!(transcode(plan(&probe(wide, vec![]), timing(48, 24.0, true))).from_matrix.as_deref(), Some("bt2020nc"));
        let t = transcode(plan(&probe(video("gbrp16le", Rate::R24, "progressive"), vec![]), timing(48, 24.0, true)));
        assert_eq!((t.profile.as_str(), t.from_matrix), (CINEFORM, None));
        // Made, it is one the engine cuts: in QuickTime it is indexed where it is.
        let mut made = video("gbrp12le", Rate::R24, "progressive");
        made.codec = "cfhd".into();
        assert!(cineform_kept(&made));
        let mut p = probe(made, vec![]);
        p.tags.insert("encoder".into(), "Lavc60.31.102 cfhd".into());
        assert_eq!(plan(&p, timing(48, 24.0, true)), Plan::IndexInPlace);
        // One FFmpeg did not write (DaVinci Resolve's) has its values in video's range:
        // made anew, spread to the whole range.
        p.tags.insert("encoder".into(), "GoPro CineForm RGB 16-bit".into());
        let t = transcode(plan(&p, timing(48, 24.0, true)));
        assert!(t.video_levels && !t.copy_video && t.profile == CINEFORM);
        let args: Vec<String> = t.ffmpeg_args(Path::new("in.mov"), 0, 4, Path::new("out.mov"), None).iter().map(|a| a.to_string_lossy().into_owned()).collect();
        assert!(args.iter().any(|a| a.contains("format=gbrp12le,lutrgb=r=clip((val-256)*4095/3504\\,0\\,4095)")), "{args:?}");
        // 10-bit 4:2:2 CineForm says nothing of the kind: Y'CbCr is video range everywhere.
        let mut yuv = video("yuv422p10le", Rate::R24, "progressive");
        yuv.codec = "cfhd".into();
        assert_eq!(plan(&probe(yuv, vec![]), timing(48, 24.0, true)), Plan::IndexInPlace);
    }

    #[test]
    fn avid_dnxhd_is_rewrapped_never_encoded_again() {
        // DNxHD 36 in a container not read where it lies: its picture copied into
        // QuickTime as it is.
        let mut v = video("yuv422p", Rate::R24, "progressive");
        v.codec = "dnxhd".into();
        v.profile = "DNXHD".into();
        v.bit_rate = Some(36_000_000);
        let mut p = probe(v.clone(), vec![]);
        p.format = "matroska,webm".into();
        let t = transcode(plan(&p, timing(48, 24.0, true)));
        assert!(t.copy_video && t.scale.is_none(), "DNxHD 36 in Matroska is rewrapped: {t:?}");
        // In QuickTime, or in an Avid MXF, it is indexed where it is.
        assert_eq!(plan(&probe(v.clone(), vec![]), timing(48, 24.0, true)), Plan::IndexInPlace);
        p.format = "mxf".into();
        assert_eq!(plan(&p, timing(48, 24.0, true)), Plan::IndexInPlace);
        // And every DNxHR profile, LB to 444.
        for (profile, fmt) in [("DNXHR LB", "yuv422p"), ("DNXHR SQ", "yuv422p"), ("DNXHR HQX", "yuv422p10le"), ("DNXHR 444", "yuv444p10le")] {
            let mut w = video(fmt, Rate::R24, "progressive");
            w.codec = "dnxhd".into();
            w.profile = profile.into();
            assert_eq!(plan(&probe(w, vec![]), timing(48, 24.0, true)), Plan::IndexInPlace, "{profile}");
        }
    }

    #[test]
    fn thin_raster_dnxhd_is_made_square() {
        // DNxHD 1080 thin raster: 1440x1080 stored, shown at 1920.
        let mut v = video("yuv422p", Rate::R24, "progressive");
        v.codec = "dnxhd".into();
        v.profile = "DNXHD".into();
        v.width = 1440;
        v.sar = (4, 3);
        v.bit_rate = Some(80_000_000);
        let t = transcode(plan(&probe(v, vec![]), timing(48, 24.0, true)));
        assert!(!t.copy_video, "squeezed pixels are encoded again");
        assert_eq!(t.scale, Some((1920, 1080)));
        let args: Vec<String> = t.ffmpeg_args(Path::new("in.mxf"), 0, 4, Path::new("out.mov"), None).iter().map(|a| a.to_string_lossy().into_owned()).collect();
        assert!(args.iter().any(|a| a.contains("scale=1920:1080:flags=lanczos,setsar=1")), "{args:?}");
        // Every picture encoded again says its pixels are square.
        let t = transcode(plan(&probe(video("yuv420p", Rate::R24, "progressive"), vec![]), timing(48, 24.0, true)));
        let args: Vec<String> = t.ffmpeg_args(Path::new("in.mp4"), 0, 4, Path::new("out.mov"), None).iter().map(|a| a.to_string_lossy().into_owned()).collect();
        assert!(args.iter().any(|a| a.contains("setsar=1")), "{args:?}");
    }

    #[test]
    fn a_one_frame_video_is_a_still() {
        // Avid's imported pictures: one frame of DNxHD in an MXF, no sound.
        let mut v = video("yuv422p", Rate::R24, "progressive");
        v.codec = "dnxhd".into();
        let mut p = probe(v, vec![]);
        p.duration = Some(1.0 / 24.0);
        assert!(transcode(plan(&p, None)).still, "no frame times to read: one frame by its length");
        assert!(transcode(plan(&p, timing(1, 24.0, true))).still, "one frame read");
        // A moment of video is not.
        p.duration = Some(2.0);
        assert!(matches!(plan(&p, None), Plan::Reject(_)));
    }

    #[test]
    fn offline_sources_go_to_the_smallest_profile_that_holds_them() {
        // Bits per pixel per frame at 1080p24: 800 kb/s is 0.016, 100 Mb/s 2.0, 200 Mb/s 4.0.
        for (rate, want) in [(800_000, "dnxhr_lb"), (30_000_000, "dnxhr_lb"), (100_000_000, "dnxhr_sq"), (200_000_000, "dnxhr_hq")] {
            let mut v = video("yuv420p", Rate::R24, "progressive");
            v.bit_rate = Some(rate);
            let t = transcode(plan(&probe(v, vec![]), timing(48, 24.0, true)));
            assert_eq!(t.profile, want, "{rate} b/s");
        }
        // Avid's JFIF 15:1s (SD, about 2 Mb/s): LB.
        let mut v = video("yuvj422p", Rate::R29_97, "progressive");
        v.codec = "mjpeg".into();
        (v.width, v.height) = (720, 486);
        v.bit_rate = Some(2_000_000);
        assert_eq!(transcode(plan(&probe(v, vec![]), timing(48, 29.97, true))).profile, "dnxhr_lb");
        // 10-bit stays HQX whatever its rate; a rate not known, HQ as before.
        let mut v = video("yuv422p10le", Rate::R24, "progressive");
        v.bit_rate = Some(800_000);
        assert_eq!(transcode(plan(&probe(v, vec![]), timing(48, 24.0, true))).profile, "dnxhr_hqx");
        assert_eq!(transcode(plan(&probe(video("yuv420p", Rate::R24, "progressive"), vec![]), timing(48, 24.0, true))).profile, "dnxhr_hq");
    }

    #[test]
    fn prores_422_is_indexed_in_place_and_never_encoded_again() {
        let mono = |index| AudioStream { index, codec: "pcm_s24le".into(), channels: 1, sample_rate: 48_000, time_base: Rate { num: 1, den: 48_000 }, duration_ts: None, layout: String::new() };
        for profile in KEPT_PRORES {
            let mut v = video(if matches!(profile, "4444" | "XQ") { "yuv444p12le" } else { "yuv422p10le" }, Rate::R23_976, "progressive");
            v.codec = "prores".into();
            v.profile = profile.into();
            assert_eq!(plan(&probe(v.clone(), vec![mono(1)]), timing(96, 23.976, true)), Plan::IndexInPlace, "{profile}");
            // Sound that is not the house format: the picture is copied as it is.
            let aac = AudioStream { index: 1, codec: "aac".into(), channels: 2, sample_rate: 48_000, time_base: Rate { num: 1, den: 48_000 }, duration_ts: None, layout: String::new() };
            let t = transcode(plan(&probe(v, vec![aac]), timing(96, 23.976, true)));
            assert!(t.copy_video, "ProRes {profile} with no house-format sound keeps its picture: {t:?}");
        }
        // With alpha, or turned, or interlaced: not kept.
        let mut xq = video("yuva444p12le", Rate::R23_976, "progressive");
        xq.codec = "prores".into();
        xq.profile = "4444".into();
        assert!(!prores_kept(&xq));
        let mut turned = video("yuv422p10le", Rate::R23_976, "progressive");
        turned.codec = "prores".into();
        turned.profile = "HQ".into();
        turned.rotation = 90;
        assert!(!transcode(plan(&probe(turned, vec![mono(1)]), timing(96, 23.976, true))).copy_video, "a turned ProRes picture is made upright");
    }

    #[test]
    fn in_spec_dnxhr_is_indexed_in_place() {
        let mut v = video("yuv422p", Rate::R23_976, "unknown");
        v.codec = "dnxhd".into();
        v.profile = "DNXHR HQ".into();
        let mono = |index| AudioStream {
            index,
            codec: "pcm_s24le".into(),
            channels: 1,
            sample_rate: 48_000,
            time_base: Rate { num: 1, den: 48_000 },
            duration_ts: None,
            layout: String::new(),
        };
        assert_eq!(plan(&probe(v, vec![mono(1), mono(2)]), timing(96, 23.976, true)), Plan::IndexInPlace);
    }

    #[test]
    fn turned_dnxhr_is_made_upright() {
        let mut v = video("yuv422p", Rate::R23_976, "unknown");
        v.codec = "dnxhd".into();
        v.profile = "DNXHR HQ".into();
        v.rotation = 90;
        let t = transcode(plan(&probe(v, vec![]), timing(96, 23.976, true)));
        assert!(!t.copy_video);
    }

    #[test]
    fn audio_beyond_24_channels_is_dropped_and_counted() {
        let surround = |index| AudioStream {
            index,
            codec: "aac".into(),
            channels: 8,
            sample_rate: 48_000,
            time_base: Rate { num: 1, den: 48_000 },
            duration_ts: None,
            layout: String::new(),
        };
        let audio = (1..=4).map(surround).collect();
        let t = transcode(plan(&probe(video("yuv420p", Rate::R24, "progressive"), audio), timing(48, 24.0, true)));
        assert_eq!(t.audio.len(), 24);
        assert_eq!(t.dropped_audio_channels, 8);
    }
}
