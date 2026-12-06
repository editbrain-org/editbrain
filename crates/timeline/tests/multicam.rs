use timeline::clip::{CLIP, TRACKS, tracks_value};
use timeline::multicam::{ANGLE, ANGLES, MULTICAM, angles_value, sync_offsets};
use timeline::time::frame_flicks;
use timeline::{Angle, ClipTrack, Place, Project, Source, TrackKind, Value};

/// Two camera clips, B starting 100 frames after A, as a multicam on V1.
fn multicam_project() -> (Project, u64, u64, i64) {
    let f = frame_flicks(24000, 1001).unwrap();
    let mut p = Project::new();
    let clip = |p: &mut Project, media: &str| {
        let tracks = vec![ClipTrack { name: "V1".into(), media: media.into(), channel: 0, offset: 0, ..Default::default() }];
        p.add_object(CLIP, [(TRACKS.to_string(), tracks_value(&tracks))].into()).unwrap().0
    };
    let (a, b) = (clip(&mut p, "lib#1"), clip(&mut p, "lib#2"));
    // Each angle's clip time at a clap: A's frame 150, B's frame 50.
    let offsets = sync_offsets(&[150 * f, 50 * f]);
    assert_eq!(offsets, vec![0, -100 * f]);
    let angles = vec![Angle { name: "A".into(), clip: a, offset: offsets[0], device: None }, Angle { name: "B".into(), clip: b, offset: offsets[1], device: None }];
    let (mc, _) = p.add_object(MULTICAM, [(ANGLES.to_string(), angles_value(&angles))].into()).unwrap();
    let (seq, _) = p.add_sequence("s", (24000, 1001)).unwrap();
    let (v1, _) = p.add_track(seq, TrackKind::Video, "V1").unwrap();
    let what = Place { source: Source::Clip { clip: mc, track: "V1".into() }, source_in: 200 * f, dur: 100 * f, slip: 0, props: Default::default() };
    p.overwrite(v1, 0, what).unwrap();
    (p, mc, v1, f)
}

#[test]
fn an_item_plays_its_angle_lined_up_with_the_others() {
    let (mut p, _, v1, f) = multicam_project();
    let item = p.track(v1).unwrap().items[0].clone();
    // No angle named: the first, A, whose time is the multicam's.
    assert_eq!(p.resolve_item(&item).unwrap(), Some(("lib#1".into(), 0, 0)));
    let (on, _) = p.switch_angle(item.id, "B", None).unwrap();
    assert_eq!(on, item.id);
    let item = p.track(v1).unwrap().items[0].clone();
    assert_eq!(item.props.get(ANGLE), Some(&Value::Text("B".into())));
    // Multicam time 200 is B's frame 100.
    let (_, _, offset) = p.resolve_item(&item).unwrap().unwrap();
    assert_eq!(item.source_in + offset, 100 * f);
    assert!(p.switch_angle(item.id, "C", None).is_err());
}

#[test]
fn switching_part_way_is_one_edit_that_undoes_whole() {
    let (mut p, _, v1, f) = multicam_project();
    let before = p.clone();
    let id = p.track(v1).unwrap().items[0].id;
    let (on, applied) = p.switch_angle(id, "B", Some(40 * f)).unwrap();
    let items = &p.track(v1).unwrap().items;
    assert_eq!(items.len(), 2);
    assert_eq!((items[0].id, items[0].dur, items[0].props.get(ANGLE)), (id, 40 * f, None));
    assert_eq!((items[1].id, items[1].start, items[1].source_in), (on, 40 * f, 240 * f));
    assert_eq!(items[1].props.get(ANGLE), Some(&Value::Text("B".into())));
    p.apply_changes(&applied.undo).unwrap();
    assert_eq!(p, before);
}

#[test]
fn an_angle_clip_stays_while_a_multicam_holds_it() {
    let (mut p, mc, _, _) = multicam_project();
    let a = p.angles(mc).unwrap()[0].clip;
    let err = p.remove_object(a).unwrap_err().to_string();
    assert!(err.contains("angle of multicam"), "{err}");
    assert_eq!(p.track_names(mc).unwrap(), vec!["V1".to_string()]);
}
