//! A long-GOP file cut at once (docs/media-resolution-spec.md, Cut at once): ingested with
//! the long-GOP helper on, it is in at once, its picture served from the original and its
//! sound made into the library; queued again, its copy replaces it under the same id. The
//! helper's frames are the copy's, but for what DNxHR loses.

use std::path::{Path, PathBuf};
use std::process::Command;
use std::sync::Arc;

use ingest::catalog::{Catalog, JobState};
use ingest::worker::{How, Outcome, process, serve_with};

/// The helper as cargo builds it, beside the test program's folder.
fn built_helper() -> Option<PathBuf> {
    let exe = std::env::current_exe().ok()?;
    let p = exe.parent()?.parent()?.join(format!("editbrain-lghelper{}", std::env::consts::EXE_SUFFIX));
    p.exists().then_some(p)
}

fn ffmpeg(args: &[&str]) {
    let out = Command::new("ffmpeg").args(["-hide_banner", "-loglevel", "error", "-y"]).args(args).output().expect("ffmpeg");
    assert!(out.status.success(), "ffmpeg {args:?}: {}", String::from_utf8_lossy(&out.stderr));
}

fn raw(file: &Path, fmt: &str, out: &Path) -> Vec<u8> {
    ffmpeg(&["-i", file.to_str().unwrap(), "-pix_fmt", fmt, "-f", "rawvideo", out.to_str().unwrap()]);
    std::fs::read(out).unwrap()
}

fn psnr(a: &[u8], b: &[u8]) -> f64 {
    let mse = a.iter().zip(b).map(|(x, y)| (*x as f64 - *y as f64).powi(2)).sum::<f64>() / a.len() as f64;
    if mse == 0.0 { f64::INFINITY } else { 10.0 * (255.0f64 * 255.0 / mse).log10() }
}

#[test]
fn a_phone_file_is_in_at_once_and_its_copy_replaces_it() {
    cut_at_once("video", "yuv420p");
}

/// Full range, as many phones write it: the served frames brought to video range as the
/// copy's are.
#[test]
fn a_full_range_file_is_served_as_its_copy_will_be() {
    cut_at_once("full", "yuvj420p");
}

fn cut_at_once(name: &str, source_fmt: &str) {
    let Some(program) = built_helper() else {
        eprintln!("skipped: editbrain-lghelper isn't built (cargo build -p lghelper)");
        return;
    };
    let dir = std::env::temp_dir().join(format!("ingest-cut-at-once-{}-{name}", std::process::id()));
    let _ = std::fs::remove_dir_all(&dir);
    let library = dir.join("library");
    std::fs::create_dir_all(&library).unwrap();
    // A phone's kind of file: H.264 with B-frames, a two-second GOP, AAC sound.
    let src = dir.join("IMG_0001.mp4");
    ffmpeg(&[
        "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=30", "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000",
        "-frames:v", "90", "-t", "3", "-pix_fmt", source_fmt, "-c:v", "libx264", "-g", "60", "-bf", "2", "-c:a", "aac", "-shortest",
        src.to_str().unwrap(),
    ]);
    let helper = Arc::new(lgproto::Helper::start(&program, "check").unwrap());
    let h = helper.clone();
    serve_with(move || Some(h.clone()));

    let cat = Catalog::open(&library).unwrap();
    assert!(cat.enqueue(&src).unwrap());
    let job = cat.claim().unwrap().unwrap();
    let t = std::time::Instant::now();
    let Outcome::Done { media, note } = process(&cat, &library, &job, How::gentle(2), &|_| {}, &|| false) else { panic!("not done") };
    let took = t.elapsed();
    assert!(note.as_deref().unwrap_or("").contains("cut at once"), "{note:?}");
    let ix = cat.indexed(media).unwrap();
    assert_eq!(cat.served(media).as_deref(), Some(src.as_path()), "its picture served from the original");
    assert!(ix.path.to_string_lossy().ends_with(".sound.mov") && ix.path.starts_with(&library), "its sound in the library: {}", ix.path.display());
    assert_eq!((ix.offsets.len(), ix.width, ix.height, ix.pix_fmt.as_str()), (90, 640, 360, "yuv422p"));
    cat.finish(job.id, JobState::Done, note.as_deref(), Some(media), took.as_secs_f64()).unwrap();

    // Its copy: the job queued again replaces it.
    assert!(cat.requeue(&src).unwrap());
    let again = cat.claim().unwrap().unwrap();
    assert_eq!(again.replaces, Some(media), "the copy replaces what is in");
    let Outcome::Done { media: copied, note } = process(&cat, &library, &again, How::gentle(2), &|_| {}, &|| false) else { panic!("its copy not done") };
    assert_eq!(copied, media, "the same id: clips go on pointing at it");
    assert_eq!(cat.served(media), None, "served no more");
    let copy = cat.indexed(media).unwrap();
    assert!(copy.path.extension().is_some_and(|e| e == "mov") && !copy.path.to_string_lossy().ends_with(".sound.mov"), "{}", copy.path.display());
    assert!(copy.sizes.iter().all(|&s| s > 0), "every frame in its file: {note:?}");
    assert_eq!(copy.offsets.len(), 90);
    assert!(!ix.path.exists(), "the sound file it had is gone");

    // What was served and what the copy holds: the same frames, but for DNxHR's loss.
    let f = helper.open(&src, None, Some("yuv422p")).unwrap();
    let decoded = raw(&copy.path, "yuv422p", &dir.join("copy.raw"));
    let size = decoded.len() / 90;
    let mut out = Vec::new();
    let mut worst = f64::INFINITY;
    for n in [0i64, 1, 29, 59, 60, 89] {
        helper.frame(f.file, n, &mut out).unwrap();
        worst = worst.min(psnr(&out, &decoded[n as usize * size..(n as usize + 1) * size]));
    }
    assert!(worst > 38.0, "served frames and the copy's differ more than DNxHR's loss ({name}): {worst:.1} dB");
    eprintln!("{name}: in at once in {took:?}; served frames against the copy: {worst:.1} dB at worst");
    let _ = std::fs::remove_dir_all(&dir);
}
