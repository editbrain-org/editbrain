//! The validation gate. Every file passes it before it's indexed, whether ingest
//! wrote it or found it already in spec.

use text::tx;
use std::fs::File;
use std::io::Write;
use platform::fs::ReadAt;
use std::path::Path;
use std::process::{Command, Stdio};

use anyhow::{Context, Result, bail, ensure};
use media::time::{Rate, SAMPLE_RATE, Time};

use crate::mov::{self, VideoIndex};
use crate::plan::MAX_AUDIO_TRACKS;
use crate::probe::{self, Probe};

/// Check an alpha element beside a picture `width` by `height` of `frames` frames: FFV1
/// in QuickTime, `pix_fmt` gray, the same size and frames. Its frame index and its codec
/// configuration.
pub fn validate_alpha(path: &Path, width: u32, height: u32, frames: usize, pix_fmt: &str) -> Result<(VideoIndex, Vec<u8>)> {
    let p = probe::probe(path)?;
    ensure!(p.format.split(',').any(|f| f == "mov"), tx!("its alpha's container is {format}, not QuickTime", format = p.format));
    let v = p.video.context(tx!("its alpha has no video stream"))?;
    ensure!(v.codec == "ffv1" && v.pix_fmt == pix_fmt, tx!("its alpha is {codec} {its_format}, not FFV1 {pix_fmt}", codec = v.codec, its_format = v.pix_fmt));
    ensure!(v.width == width && v.height == height, tx!("its alpha is {alpha_width}x{alpha_height}, the picture {width}x{height}", alpha_width = v.width, alpha_height = v.height));
    let index = mov::video_index(path)?;
    ensure!(index.offsets.len() == frames, tx!("its alpha has {offsets} frames, the picture {frames}", offsets = index.offsets.len()));
    Ok((index, mov::video_extradata(path)?))
}

pub struct Validated {
    pub probe: Probe,
    pub rate: Rate,
    pub index: VideoIndex,
}


pub fn validate(path: &Path, expect_timecode: Option<&str>) -> Result<Validated> {
    // 1. Container and streams match the spec. (A small file's packets come with it,
    // in one run of ffprobe; a large one's picture packets are listed alone, below.)
    let (p, listed) = probe::probe_small(path)?;
    ensure!(crate::plan::container_read(&p), tx!("container is {format}, not QuickTime, or MXF holding DNx", format = p.format));
    let v = p.video.clone().context(tx!("no video stream"))?;
    let codec = decode::PictureCodec::of_ffmpeg(&v.codec).with_context(|| tx!("video codec is {codec}, not DNxHD, DNxHR, ProRes or CineForm", codec = v.codec))?;
    if codec == decode::PictureCodec::CineForm {
        ensure!(crate::plan::cineform_kept(&v), tx!("CineForm with {pix_fmt} isn't one cut where it is (12-bit RGB or 10-bit 4:2:2)", pix_fmt = v.pix_fmt));
    } else if v.codec == "prores" {
        ensure!(crate::plan::prores_kept(&v), tx!("ProRes {profile} with {pix_fmt} isn't one cut where it is (the 422 family at 10 bits, 4444 and XQ at 12 without alpha)", profile = v.profile, pix_fmt = v.pix_fmt));
    } else {
        ensure!(
            crate::plan::KEPT_DNX.iter().any(|&(pr, fmts)| v.profile == pr && fmts.contains(&v.pix_fmt.as_str())),
            tx!("profile {profile} with {pix_fmt} isn't an allowed DNx combination", profile = v.profile, pix_fmt = v.pix_fmt));
    }
    ensure!(v.square(), tx!("its pixels aren't square ({across}:{down})", across = v.sar.0, down = v.sar.1));
    ensure!(v.width % 2 == 0 && v.height % 2 == 0, tx!("odd frame size {width}x{height}", width = v.width, height = v.height));
    ensure!(!v.is_interlaced(), tx!("video is interlaced ({field_order})", field_order = v.field_order));
    ensure!(v.rotation == 0, tx!("the picture is turned {rotation}°, not upright", rotation = v.rotation));
    let rate = v.r_rate;
    ensure!(rate.is_clip_rate() && v.avg_rate == rate, tx!("frame rate {num}/{den} isn't a supported constant rate", num = rate.num, den = rate.den));
    sound_streams(&p)?;
    if let Some(tc) = expect_timecode {
        ensure!(p.timecode.as_deref().is_some_and(|t| same_timecode(t, tc)), tx!("timecode {timecode:?}, expected {tc}", timecode = p.timecode));
    }

    let mxf = crate::mxf::is_mxf(path);
    // 2. Every frame's offset and size from the sample table match ffprobe's packets.
    let index = mov::video_index(path)?;
    let frames = index.offsets.len();
    ensure!(frames > 0, tx!("no video frames"));
    let (packets, keys) = match &listed {
        Some(l) => {
            let of: Vec<&probe::Packet> = l.iter().filter(|k| k.stream == v.index).collect();
            let at = of.iter().map(|k| Ok((k.pos.context("a frame ffprobe gives no place for")?, u32::try_from(k.size)?))).collect::<Result<Vec<(u64, u32)>>>()?;  // not text
            (at, of.iter().filter(|k| k.key).count())
        }
        None => packet_positions(path, v.index)?,
    };
    ensure!(packets.len() == frames, "sample table lists {frames} frames, ffprobe reads {packets}", packets = packets.len());  // not text
    // Intraframe, proved from the file and not taken from the codec's name: every frame
    // decodes on its own, which seeking and playing backward rest on.
    ensure!(keys == frames, tx!("{keys} of its {frames} frames need the frames before them: not intraframe", keys = frames - keys));
    // (FFmpeg says where an MXF frame's own key starts when each frame has one: its
    // bytes follow the key and its length, 20 to 25 bytes on.)
    let keyed = |pos: u64, at: u64| mxf && pos < at && at - pos <= 25;
    for (i, &(pos, size)) in packets.iter().enumerate() {
        ensure!(
            (pos == index.offsets[i] || keyed(pos, index.offsets[i])) && size == index.sizes[i],
            "frame {i}: sample table says {index}+{index2}, ffprobe says {pos}+{size}", index = index.offsets[i], index2 = index.sizes[i]);  // not text
    }

    // 3. Durations: constant frame duration that matches the rate, and audio covering
    //    the picture to within one frame's cadence.
    let d0 = index.deltas[0];
    ensure!(index.deltas.iter().all(|&d| d == d0), tx!("frame durations vary"));
    ensure!(
        Time::new(d0 as i64, index.timescale as i64) == rate.frame_to_time(1),
        tx!("frame duration {d0}/{timescale} doesn't match {num}/{den} fps", timescale = index.timescale, num = rate.num, den = rate.den));
    let video_samples = rate.frame_to_sample(frames as i64);
    let slack = rate.samples_in_frame(frames as i64);
    for a in &p.audio {
        let ts = a.duration_ts.context("audio track has no duration")?;  // not text
        let samples = Time::new(ts * a.time_base.num, a.time_base.den).to_samples_floor();
        ensure!(
            (samples - video_samples).abs() <= slack,
            tx!("audio stream {index} has {samples} samples, picture spans {video_samples} (at {rate} Hz)", index = a.index, rate = SAMPLE_RATE));
    }

    // Its sound, read at its offsets as the engine will, is what FFmpeg decodes.
    if !p.audio.is_empty() {
        let tracks = mov::audio_indexes(path)?;
        sound_tracks(&p, &tracks)?;
        sound_reads(path, &p, &tracks)?;
    }

    // 4. First, middle and last frames decode from bytes read directly at their offsets.
    let picks = [0, frames / 2, frames - 1];
    if codec != decode::PictureCodec::Dnx {
        decode_with_engine(path, &index, &picks, &v, codec)?;
    } else {
        decode_frames(path, &index, &picks)?;
    }

    Ok(Validated { probe: p, rate, index })
}

/// A sound-only file that passed the gate.
pub struct SoundValidated {
    pub probe: Probe,
    /// Every track's length, in 48 kHz samples.
    pub samples: u64,
}

/// The gate for sound with no picture: QuickTime holding only mono 24-bit 48 kHz PCM
/// tracks of one length, whose chunk table matches ffprobe's packets and whose first
/// samples read directly at their offsets match FFmpeg's decoding.
pub fn validate_sound(path: &Path) -> Result<SoundValidated> {
    let (p, listed) = probe::probe_small(path)?;
    ensure!(crate::plan::container_read(&p), tx!("container is {format}, not QuickTime or MXF", format = p.format));
    ensure!(p.video.is_none(), tx!("has a picture: not a sound-only file"));
    ensure!(!p.audio.is_empty(), tx!("no sound"));
    sound_streams(&p)?;
    let tracks = mov::audio_indexes(path)?;
    sound_tracks(&p, &tracks)?;
    let samples = tracks[0].samples;
    ensure!(samples > 0, tx!("no samples"));
    for (i, t) in tracks.iter().enumerate() {
        ensure!(t.samples == samples, tx!("track {index} has {count} samples, track 1 has {samples}", index = i + 1, count = t.samples));
    }
    for (t, a) in tracks.iter().filter(|t| t.channel == 0).zip(&p.audio) {
        if let Some(ts) = a.duration_ts {
            let n = Time::new(ts * a.time_base.num, a.time_base.den).to_samples_floor();
            ensure!(n == samples as i64, "sound stream {index} lists {samples} samples, ffprobe reads {n}", index = a.index, samples = t.samples);  // not text
        }
    }

    // The bytes ffprobe's packets cover are the bytes the sample table's chunks cover,
    // track by track (the demuxer may split a chunk into several packets).
    let mut packets: Vec<Vec<(u64, u64)>> = vec![Vec::new(); p.audio.len()];
    let out = match &listed {
        Some(l) => {
            for k in l {
                let i = p.audio.iter().position(|a| a.index == k.stream).context("a packet of no sound track")?;  // not text
                let pos = k.pos.context("a packet ffprobe gives no place for")?;  // not text
                packets[i].push((pos, pos + k.size));
            }
            Vec::new()
        }
        None => {
            let out = Command::new("ffprobe")
                .args(["-v", "error", "-show_entries", "packet=stream_index,pos,size", "-of", "csv=p=0"])
                .arg(path)
                .output()?;
            ensure!(out.status.success(), tx!("ffprobe packets: {stderr}", stderr = String::from_utf8_lossy(&out.stderr).trim()));
            out.stdout
        }
    };
    for l in String::from_utf8_lossy(&out).lines().filter(|l| !l.is_empty()) {
        // csv order follows ffprobe's field order: stream_index, size, pos.
        let f: Vec<&str> = l.split(',').map(str::trim).collect();
        let [stream, size, pos] = f[..] else { bail!("bad packet line {l:?}") };  // not text
        let k = p.audio.iter().position(|a| a.index == stream.parse::<u32>().unwrap_or(u32::MAX)).context("a packet of no sound track")?;  // not text
        let pos: u64 = pos.parse()?;
        packets[k].push((pos, pos + size.parse::<u64>()?));
    }
    for (i, (t, got)) in tracks.iter().filter(|t| t.channel == 0).zip(&packets).enumerate() {
        let mut chunks = Vec::new();
        let mut s = 0;
        while s < t.samples {
            let (offset, left) = t.locate(s).context("sample past the track's end")?;  // not text
            chunks.push((offset, offset + left * t.bytes_per_sample as u64));
            s += left;
        }
        // (In MXF with a key to each frame's sound, FFmpeg's places are the keys': there
        // the samples read below, against its decoding, are the proof.)
        ensure!(merged(got.clone()) == merged(chunks.clone()) || (crate::mxf::is_mxf(path) && chunks.len() > 1), "sound stream {index}: the sample table and ffprobe's packets cover different bytes", index = i + 1);  // not text
    }
    sound_reads(path, &p, &tracks)?;
    Ok(SoundValidated { probe: p, samples })
}

/// The sound the engine reads where it is, and no more channels than it has tracks for.
fn sound_streams(p: &Probe) -> Result<()> {
    let channels: usize = p.audio.iter().map(|a| a.channels as usize).sum();
    ensure!(channels <= MAX_AUDIO_TRACKS, tx!("{channels} sound channels, limit is {most}", most = MAX_AUDIO_TRACKS));
    for a in &p.audio {
        ensure!(crate::plan::sound_read_as_it_is(a), tx!("audio stream {index} is {codec} {sample_rate} Hz {channels} ch, not 48 kHz PCM read as it is", index = a.index, codec = a.codec, sample_rate = a.sample_rate, channels = a.channels));
    }
    Ok(())
}

/// The sample tables' tracks are ffprobe's streams, channel for channel and in its PCM.
fn sound_tracks(p: &Probe, tracks: &[mov::AudioIndex]) -> Result<()> {
    let firsts: Vec<&mov::AudioIndex> = tracks.iter().filter(|t| t.channel == 0).collect();
    ensure!(firsts.len() == p.audio.len(), "sample tables list {firsts} sound tracks, ffprobe reads {audio}", firsts = firsts.len(), audio = p.audio.len());  // not text
    for (t, a) in firsts.iter().zip(&p.audio) {
        ensure!(t.channels as u32 == a.channels, "sound stream {index}: the sample table says {channels} channels, ffprobe {channels2}", index = a.index, channels = t.channels, channels2 = a.channels);  // not text
        ensure!(Some(t.pcm) == mov::Pcm::of_codec(&a.codec), "sound stream {index}: the sample table says {pcm:?}, ffprobe {codec}", index = a.index, pcm = t.pcm, codec = a.codec);  // not text
        ensure!(t.sample_rate == SAMPLE_RATE as u32, tx!("sound stream {index} counts {sample_rate} to the second, not {wanted}", index = a.index, sample_rate = t.sample_rate, wanted = SAMPLE_RATE));
    }
    Ok(())
}

/// The first second of every track, read at its offsets as the engine reads it, is what
/// FFmpeg decodes: each stream decoded once, its channels side by side.
fn sound_reads(path: &Path, p: &Probe, tracks: &[mov::AudioIndex]) -> Result<()> {
    let f = File::open(path)?;
    let mut k = 0;
    for (stream, a) in p.audio.iter().enumerate() {
        let n = tracks[k].samples.min(SAMPLE_RATE as u64);
        let out = Command::new("ffmpeg")
            .args(["-v", "error", "-nostdin", "-i"])
            .arg(path)
            .args(["-map", &format!("0:a:{stream}"), "-af", &format!("atrim=end_sample={n}"), "-c:a", "pcm_f32le", "-f", "f32le", "-"])
            .output()?;
        ensure!(out.status.success(), tx!("ffmpeg decoding sound stream {index}: {stderr}", index = a.index, stderr = String::from_utf8_lossy(&out.stderr).trim()));
        let theirs: Vec<f32> = out.stdout.as_chunks::<4>().0.iter().map(|b| f32::from_le_bytes(*b)).collect();
        let channels = a.channels as usize;
        ensure!(theirs.len() == n as usize * channels, "ffmpeg decoded {max} samples of sound stream {index}, not {count}", max = theirs.len() / channels.max(1), index = a.index, count = n);  // not text
        for ch in 0..channels {
            let t = &tracks[k];
            let mut direct = vec![0f32; n as usize];
            let mut s = 0;
            while s < n {
                let (offset, left) = t.locate(s).context("sample past the track's end")?;  // not text
                let take = left.min(n - s);
                let mut buf = vec![0u8; (take * t.bytes_per_sample as u64) as usize];
                f.read_exact_at(&mut buf, offset)?;
                t.floats(&buf, &mut direct[s as usize..(s + take) as usize]);
                s += take;
            }
            // To a 24-bit step: FFmpeg's own way to floats rounds the same or a step apart.
            let apart = direct.iter().zip(theirs.iter().skip(ch).step_by(channels)).map(|(a, b)| (a - b).abs()).fold(0f32, f32::max);
            ensure!(apart <= 1.2e-7, "track {key}'s first {n} samples read directly differ from FFmpeg's (by {apart})", key = k + 1);  // not text
            k += 1;
        }
    }
    Ok(())
}

/// Byte ranges sorted, touching ones joined.
fn merged(mut r: Vec<(u64, u64)>) -> Vec<(u64, u64)> {
    r.sort();
    let mut out: Vec<(u64, u64)> = Vec::new();
    for (a, b) in r {
        match out.last_mut() {
            Some(last) if a <= last.1 => last.1 = last.1.max(b),
            _ => out.push((a, b)),
        }
    }
    out
}

/// Each of a stream's packets as (where it is, its size), and how many are keyframes.
fn packet_positions(path: &Path, stream: u32) -> Result<(Vec<(u64, u32)>, usize)> {
    let out = Command::new("ffprobe")
        .args(["-v", "error", "-select_streams", &stream.to_string()])
        .args(["-show_entries", "packet=pos,size,flags", "-of", "csv=p=0"])
        .arg(path)
        .output()?;
    ensure!(out.status.success(), tx!("ffprobe packets: {stderr}", stderr = String::from_utf8_lossy(&out.stderr).trim()));
    let text = String::from_utf8_lossy(&out.stdout);
    let mut keys = 0;
    let packets = text
        .lines()
        .filter(|l| !l.is_empty())
        .map(|l| {
            // csv order follows ffprobe's field order: size, pos, flags ("K__" a keyframe).
            let mut f = l.split(',');
            let (size, pos) = (f.next().context("bad packet line")?, f.next().context("bad packet line")?);  // not text
            if f.next().is_some_and(|flags| flags.contains('K')) {
                keys += 1;
            }
            Ok((pos.trim().parse()?, size.trim().parse()?))
        })
        .collect::<Result<Vec<(u64, u32)>>>()?;
    Ok((packets, keys))
}

/// Frames `picks` of a ProRes or CineForm picture decoded by the engine's own decoder
/// from the bytes at their offsets: what playing it will do (FFmpeg has no bare stream
/// of either to pipe them through, as `decode_frames` does for DNx).
fn decode_with_engine(path: &Path, index: &VideoIndex, picks: &[usize], v: &probe::VideoStream, codec: decode::PictureCodec) -> Result<()> {
    use media::codec::{Decoder, Packet, ResolutionLevel};
    let format = media::frame::PixelFormat::from_ffmpeg(&v.pix_fmt).with_context(|| format!("pixel format {pix_fmt}", pix_fmt = v.pix_fmt))?;  // not text
    let descriptor = media::frame::FrameDescriptor { width: v.width, height: v.height, format, color: media::frame::ColorInfo::REC709 };
    let mut dec = decode::DnxhrDecoder::for_codec(codec, descriptor, 1).map_err(|e| anyhow::anyhow!(tx!("opening the {name} decoder: {e:?}", name = codec.name())))?;
    let f = File::open(path)?;
    let mut out = vec![0u8; descriptor.bytes() as usize];
    for &i in picks {
        let mut buf = vec![0u8; index.sizes[i] as usize];
        f.read_exact_at(&mut buf, index.offsets[i])?;
        dec.decode(Packet { frame: i as i64, data: &buf }, ResolutionLevel::FULL, &mut out).map_err(|e| anyhow::anyhow!(tx!("frame {i} doesn't decode cleanly: {e:?}")))?;
    }
    Ok(())
}

fn decode_frames(path: &Path, index: &VideoIndex, picks: &[usize]) -> Result<()> {
    let f = File::open(path)?;
    let mut bytes = Vec::new();
    for &i in picks {
        let mut buf = vec![0u8; index.sizes[i] as usize];
        f.read_exact_at(&mut buf, index.offsets[i])?;
        bytes.extend_from_slice(&buf);
    }
    let mut child = Command::new("ffmpeg")
        .args(["-v", "error", "-f", "dnxhd", "-i", "-", "-f", "framecrc", "-"])
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn()?;
    let mut stdin = child.stdin.take().unwrap();
    let writer = std::thread::spawn(move || stdin.write_all(&bytes));
    let out = child.wait_with_output()?;
    writer.join().unwrap().context("piping frames to ffmpeg")?;  // not text
    let err = String::from_utf8_lossy(&out.stderr);
    if !out.status.success() || !err.trim().is_empty() {
        bail!(tx!("frames {picks:?} don't decode cleanly: {why}", why = err.trim()));
    }
    let decoded = String::from_utf8_lossy(&out.stdout).lines().filter(|l| !l.starts_with('#')).count();
    ensure!(decoded == picks.len(), "decoded {decoded} of frames {picks:?}");  // not text
    Ok(())
}

/// Two timecodes the same, by their numbers: past 99 fps FFmpeg writes the frames with
/// three digits ("00:00:00:000" for 00:00:00:00 at 119.88); a drop-frame ";" is a ":".
fn same_timecode(a: &str, b: &str) -> bool {
    let parts = |t: &str| t.split([':', ';']).map(|p| p.parse::<u32>().ok()).collect::<Option<Vec<u32>>>();
    match (parts(a), parts(b)) {
        (Some(x), Some(y)) => x == y,
        _ => a == b,
    }
}

#[cfg(test)]
mod timecode_tests {
    #[test]
    fn timecodes_compared_by_their_numbers() {
        assert!(super::same_timecode("00:00:00:000", "00:00:00:00"));
        assert!(super::same_timecode("01:02:03;04", "01:02:03:04"));
        assert!(!super::same_timecode("00:00:00:01", "00:00:00:00"));
    }
}
