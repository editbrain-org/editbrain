//! Sound cut at 29.97 and 59.94, where a frame is not a whole number of 48 kHz samples
//! (1601.6 and 800.8): an edit of any whole number of frames is taken.
use std::collections::BTreeMap;

use timeline::time::frame_flicks;
use timeline::{EditKind, Project, SourceEdit, TrackKind};

fn cut(rate: (i64, i64), frames: i64, at: i64) {
    let mut p = Project::new();
    let (seq, _) = p.add_sequence("cut", rate).unwrap();
    p.add_track(seq, TrackKind::Video, "V1").unwrap();
    p.add_track(seq, TrackKind::Audio, "A1").unwrap();
    let f = frame_flicks(rate.0, rate.1).unwrap();
    let e = SourceEdit {
        kind: EditKind::Overwrite,
        sequence: seq,
        media: "lib#9".into(),
        clip: None,
        tracks: vec!["V1".into(), "A1".into()],
        source_in: 0,
        dur: frames * f,
        at: at * f,
        patch: BTreeMap::new(),
        precision: None,
        props: Default::default(),
        sound_props: Default::default(),
        unpatched: None,
        picture_grid: None,
        from_sequence: None,
    };
    p.edit_source(&e).unwrap_or_else(|err| panic!("{rate:?} {frames} frames at {at}: {err}"));
}

#[test]
fn any_whole_frames_at_2997() {
    for (n, at) in [(1, 0), (2628, 0), (7, 3), (5, 1)] {
        cut((30000, 1001), n, at);
    }
}

#[test]
fn any_whole_frames_at_5994() {
    for (n, at) in [(1, 0), (3, 7)] {
        cut((60000, 1001), n, at);
    }
}
