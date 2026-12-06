//! Many files queued at once (one transaction), a failed one tried again when queued
//! again, and the name a library's file goes by.

use std::path::{Path, PathBuf};

use ingest::catalog::{Catalog, JobState, MediaRecord, clip_name};

fn record(path: &str, source: &str) -> MediaRecord {
    MediaRecord {
        still: false,
        samples: None,
        path: path.into(),
        source: source.into(),
        source_hash: format!("{:032x}", path.len()),
        in_place: false,
        width: 0,
        height: 0,
        pix_fmt: String::new(),
        profile: String::new(),
        rate: (48000, 1),
        frames: 0,
        timecode: String::new(),
        drop_frame: false,
        reel: None,
        color: (2, 2, 2),
        audio_tracks: 1,
        conformed_from: None,
        deinterlaced: false,
        offsets: Vec::new(),
        sizes: Vec::new(),
        start_sample: None,
        channels: Vec::new(),
        camera: Default::default(),
        alpha: None,
    }
}

fn library(name: &str) -> PathBuf {
    let dir = std::env::temp_dir().join(format!("editbrain-queueing-{name}-{}", std::process::id()));
    let _ = std::fs::remove_dir_all(&dir);
    std::fs::create_dir_all(&dir).unwrap();
    dir
}

fn state(cat: &Catalog, source: &Path) -> String {
    cat.job(source).unwrap().unwrap().state
}

#[test]
fn many_files_queue_at_once_and_a_failed_one_is_tried_again() {
    let dir = library("many");
    let cat = Catalog::open(&dir).unwrap();
    let files: Vec<(PathBuf, bool)> = (0..300).map(|i| (PathBuf::from(format!("/nowhere/take {i}.mov")), false)).collect();
    assert_eq!(cat.enqueue_all(&files).unwrap(), 300);
    assert_eq!(cat.jobs().unwrap().len(), 300);
    // Queued again: nothing changes.
    assert_eq!(cat.enqueue_all(&files).unwrap(), 0);

    let (failed, done, rejected) = (&files[0].0, &files[1].0, &files[2].0);
    for (f, st) in [(failed, JobState::Failed), (done, JobState::Done), (rejected, JobState::Rejected)] {
        let j = cat.job(f).unwrap().unwrap();
        cat.finish(j.id, st, Some("why"), None, 1.0).unwrap();
    }
    let again: Vec<(PathBuf, bool)> = [failed, done, rejected].iter().map(|f| ((*f).clone(), false)).collect();
    assert_eq!(cat.enqueue_all(&again).unwrap(), 1, "only the failed one is queued again");
    assert_eq!(state(&cat, failed), "queued");
    assert_eq!(cat.job(failed).unwrap().unwrap().note, None, "its old note goes");
    assert_eq!(state(&cat, done), "done");
    assert_eq!(state(&cat, rejected), "rejected");
    // Ingested again on purpose: the done and the rejected too.
    let again: Vec<(PathBuf, bool)> = [done, rejected].iter().map(|f| ((*f).clone(), true)).collect();
    assert_eq!(cat.enqueue_all(&again).unwrap(), 2);
    assert_eq!(state(&cat, done), "queued");
    assert_eq!(state(&cat, rejected), "queued");
    let _ = std::fs::remove_dir_all(&dir);
}

#[test]
fn a_file_is_known_by_its_clips_name() {
    assert_eq!(clip_name(Path::new("media/00012_36B-2.mov"), Path::new("/cards/A/36B-2.MXF")), "36B-2");
    // Put in the library's folder by hand: its own source, the library's number left off.
    assert_eq!(clip_name(Path::new("media/00012_36B-2.mov"), Path::new("/lib/media/00012_36B-2.mov")), "36B-2");
    assert_eq!(clip_name(Path::new("media/scene_1.mov"), Path::new("/lib/media/scene_1.mov")), "scene_1");

    let dir = library("made");
    let cat = Catalog::open(&dir).unwrap();
    cat.insert_media(&record("media/00001_A001.mov", "/cards/A001.mp4")).unwrap();
    let taken = cat.insert_media(&record("media/00002_36B-2.mov", &dir.join("media/00002_36B-2.mov").display().to_string())).unwrap();
    assert_eq!(cat.made_of(Path::new("/cards/A001.mp4")).unwrap().map(|m| m.1), Some("A001".into()), "by its source");
    assert_eq!(cat.made_of(Path::new("/cards/B/36B-2.MXF")).unwrap(), Some((taken, "36B-2".into())), "taken in by hand: by its clip's name");
    assert_eq!(cat.made_of(Path::new("/cards/B/36B-3.MXF")).unwrap(), None);
    let _ = std::fs::remove_dir_all(&dir);
}
