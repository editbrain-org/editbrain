//! A library holding one file twice, once by its absolute path (ingested before a media
//! location covered it) and once in the location's form (after): opened with the location
//! set, it still opens, both rows kept as they are, rather than failing on the path the
//! first would take being the second's.

use ingest::catalog::{Catalog, MediaRecord};
use ingest::locations::{self, Locations};

fn record(path: &std::path::Path) -> MediaRecord {
    MediaRecord {
        still: false,
        samples: None,
        path: path.into(),
        source: path.into(),
        source_hash: format!("{:032x}", 7),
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
fn a_file_kept_twice_still_opens() {
    let dir = std::env::temp_dir().join(format!("editbrain-portable-paths-test-{}", std::process::id()));
    let _ = std::fs::remove_dir_all(&dir);
    let (lib, media) = (dir.join("lib"), dir.join("media"));
    std::fs::create_dir_all(&lib).unwrap();
    std::fs::create_dir_all(&media).unwrap();
    let file = media.join("a.mov");
    std::fs::write(&file, b"x").unwrap();
    // No location yet: kept by its absolute path.
    locations::set(Locations::default());
    let cat = Catalog::open(&lib).unwrap();
    let first = cat.insert_media(&record(&file)).unwrap();
    // The location set while the catalog is open: the same file again, kept in its form.
    let mut l = Locations::default();
    l.put("m", media.clone());
    locations::set(l);
    let second = cat.insert_media(&record(&file)).unwrap();
    assert_ne!(first, second);
    drop(cat);
    // Opened again: the first can't take the second's path; it stays as it was.
    let cat = Catalog::open(&lib).unwrap();
    let mut ids = cat.media_ids().unwrap();
    ids.sort_unstable();
    assert_eq!(ids, vec![first, second]);
    let _ = std::fs::remove_dir_all(&dir);
}
