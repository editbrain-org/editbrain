//! Media ids are claimed one at a time however many connections ingest into a part at
//! once: two files ingested together never get the same id.

use ingest::catalog::{Catalog, MediaRecord};

fn record(n: usize) -> MediaRecord {
    MediaRecord {
        still: false,
        samples: None,
        path: format!("/nowhere/file {n}.wav").into(),
        source: format!("/nowhere/source {n}.wav").into(),
        source_hash: format!("{n:032x}"),
        in_place: true,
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

#[test]
fn files_ingested_at_once_never_share_an_id() {
    let dir = std::env::temp_dir().join(format!("editbrain-media-ids-test-{}", std::process::id()));
    let _ = std::fs::remove_dir_all(&dir);
    std::fs::create_dir_all(&dir).unwrap();
    Catalog::open(&dir).unwrap();
    let threads: Vec<_> = (0..4)
        .map(|t| {
            let d = dir.clone();
            std::thread::spawn(move || {
                let cat = Catalog::open(&d).unwrap();
                (0..50).map(|i| cat.insert_media(&record(t * 1000 + i)).unwrap()).collect::<Vec<_>>()
            })
        })
        .collect();
    let mut ids: Vec<i64> = threads.into_iter().flat_map(|t| t.join().unwrap()).collect();
    ids.sort_unstable();
    let n = ids.len();
    ids.dedup();
    assert_eq!(ids.len(), n, "every insert its own id");
    let kept = Catalog::open(&dir).unwrap().media_ids().unwrap().len();
    let _ = std::fs::remove_dir_all(&dir);
    assert_eq!(kept, n, "every file kept");
}

#[test]
fn a_sound_files_length_is_kept_once_known() {
    // Given as it is ingested, or measured later and kept: a listing then never opens the
    // file for it (a feature's clips listed opened every sound file).
    let dir = std::env::temp_dir().join(format!("eb-samples-{}", std::process::id()));
    let _ = std::fs::remove_dir_all(&dir);
    let cat = Catalog::open(&dir).unwrap();
    let a = cat.insert_media(&MediaRecord { samples: Some(vec![480_000, 480_000]), audio_tracks: 2, ..record(1) }).unwrap();
    let b = cat.insert_media(&record(2)).unwrap();
    let got = |id| cat.summaries(&[a, b]).unwrap().remove(&id).unwrap().unwrap().0.samples;
    assert_eq!(got(a), Some(vec![480_000, 480_000]));
    assert_eq!(got(b), None, "not measured yet");
    cat.set_samples(&[(b, vec![96_000])]).unwrap();
    assert_eq!(got(b), Some(vec![96_000]));
    assert_eq!(cat.summary(b).unwrap().samples, Some(vec![96_000]), "the one-at-a-time summary reads it too");
    let _ = std::fs::remove_dir_all(&dir);
}
