//! The helper's frames against FFmpeg's own decode of the whole file, converted to the same
//! pixel format: byte for byte, asked in order, backwards, at random and from several
//! threads at once, for H.264 with B-frames, 10-bit HEVC and full-range
//! files of both.

use std::path::{Path, PathBuf};
use std::process::Command;
use std::sync::Arc;

use lgproto::Helper;

fn scratch(name: &str) -> PathBuf {
    let d = std::env::temp_dir().join(format!("lghelper-frames-{}-{name}", std::process::id()));
    std::fs::create_dir_all(&d).unwrap();
    d
}

fn ffmpeg(args: &[&str]) {
    let out = Command::new("ffmpeg").args(["-hide_banner", "-loglevel", "error", "-y"]).args(args).output().expect("ffmpeg");
    assert!(out.status.success(), "ffmpeg {args:?}: {}", String::from_utf8_lossy(&out.stderr));
}

/// A long-GOP file made of a moving test picture, and every frame of it as FFmpeg decodes
/// it in `want`.
fn made(dir: &Path, codec: &[&str], source_fmt: &str, want: &str, frames: usize) -> (PathBuf, Vec<u8>) {
    let file = dir.join("source.mp4");
    let n = frames.to_string();
    let mut args = vec!["-f", "lavfi", "-i", "testsrc2=size=320x180:rate=25", "-frames:v", &n, "-pix_fmt", source_fmt];
    args.extend_from_slice(codec);
    let f = file.to_str().unwrap().to_string();
    args.push(&f);
    ffmpeg(&args);
    let raw = dir.join("frames.raw");
    // Video range asked for: the helper brings a full-range source to video range, and
    // newer FFmpeg command lines keep the source's range unless asked. The reference is
    // only a reference when this ffmpeg is the FFmpeg the helper is linked to.
    ffmpeg(&["-i", file.to_str().unwrap(), "-color_range", "tv", "-pix_fmt", want, "-f", "rawvideo", raw.to_str().unwrap()]);
    (file, std::fs::read(raw).unwrap())
}

fn helper() -> Helper {
    Helper::start(Path::new(env!("CARGO_BIN_EXE_editbrain-lghelper")), "check").unwrap()
}

fn check(name: &str, codec: &[&str], source_fmt: &str, want: &str) {
    let dir = scratch(name);
    let frames = 120;
    let (file, reference) = made(&dir, codec, source_fmt, want, frames);
    let h = Arc::new(helper());
    let f = h.open(&file, None, Some(want)).unwrap();
    assert_eq!(f.frames, frames as i64, "{name}: its frames counted");
    assert_eq!((f.width, f.height, f.format.as_str()), (320, 180, want));
    assert!(f.gop > 1, "{name}: long-GOP, its GOP {}", f.gop);
    let size = reference.len() / frames;
    let same = |n: i64, got: &[u8]| {
        let want = &reference[n as usize * size..(n as usize + 1) * size];
        assert!(got == want, "{name}: frame {n} differs from FFmpeg's ({} of {} bytes differ)", got.iter().zip(want).filter(|(a, b)| a != b).count(), size);
    };
    let mut out = Vec::new();
    let mut orders: Vec<Vec<i64>> = vec![(0..frames as i64).collect(), (0..frames as i64).rev().collect()];
    // Jumps about, as scrubbing and trimming do.
    let mut x = 7u64;
    orders.push((0..60).map(|_| {
        x = x.wrapping_mul(6364136223846793005).wrapping_add(1442695040888963407);
        (x >> 33) as i64 % frames as i64
    }).collect());
    for order in orders {
        for n in order {
            let got = h.frame(f.file, n, &mut out).unwrap();
            assert_eq!(got.n, n);
            same(n, &out);
        }
    }
    // Several threads asking at once, as the decode pool does while playing.
    let threads: Vec<_> = (0..4)
        .map(|t| {
            let (h, reference) = (h.clone(), reference.clone());
            std::thread::spawn(move || {
                let mut out = Vec::new();
                for n in (t..frames as i64).step_by(4) {
                    h.frame(f.file, n, &mut out).unwrap();
                    assert!(out == reference[n as usize * size..(n as usize + 1) * size], "frame {n}, asked from thread {t}");
                }
            })
        })
        .collect();
    threads.into_iter().for_each(|t| t.join().unwrap());
    assert!(h.frame(f.file, frames as i64, &mut out).is_err(), "past its end");
    h.close(f.file).unwrap();
    assert!(h.frame(f.file, 0, &mut out).is_err(), "once closed");
    let _ = std::fs::remove_dir_all(&dir);
}

#[test]
fn h264_with_b_frames() {
    check("h264", &["-c:v", "libx264", "-g", "24", "-bf", "3", "-preset", "fast"], "yuv420p", "yuv422p");
}

#[test]
fn hevc_10_bit() {
    check("hevc", &["-c:v", "libx265", "-x265-params", "keyint=30:bframes=4:log-level=error"], "yuv420p10le", "yuv422p10le");
}

#[test]
fn a_file_that_isnt_one_is_refused_and_the_helper_goes_on() {
    let dir = scratch("bad");
    let bad = dir.join("bad.mp4");
    std::fs::write(&bad, b"not a movie").unwrap();
    let h = helper();
    let e = h.open(&bad, None, Some("yuv422p")).unwrap_err();
    assert!(e.to_string().contains("bad.mp4"), "{e}");
    assert!(h.alive());
    assert_eq!(h.about["protocol"], lgproto::PROTOCOL);
    let _ = std::fs::remove_dir_all(&dir);
}

/// Full range, as many phones write it: H.264 as yuvj420p, its frames brought to the
/// copy's video range as FFmpeg brings them.
#[test]
fn h264_full_range() {
    check("h264_full", &["-c:v", "libx264", "-g", "24", "-bf", "3", "-preset", "fast"], "yuvj420p", "yuv422p");
}

/// Full range said by a flag, not a pixel format: HEVC marked pc.
#[test]
fn hevc_full_range_flag() {
    check("hevc_full", &["-color_range", "pc", "-c:v", "libx265", "-x265-params", "keyint=30:bframes=4:range=full:log-level=error"], "yuv420p", "yuv422p");
}
