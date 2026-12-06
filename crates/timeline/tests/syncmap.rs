//! Sync as data and groups as views (docs/sync-multicam-spec.md): devices, the sync map,
//! a fixed event clock, re-anchoring at cuts, and changing a group without moving a cut.

use timeline::clip::{CLIP, TRACKS, tracks_value};
use timeline::multicam::{ANGLE, ORIGIN};
use timeline::syncmap::{ROLE, SyncEntry};
use timeline::time::frame_flicks;
use timeline::{ClipTrack, Place, Project, Source, TrackKind, Value};

const SEC: i64 = 705_600_000;

fn clip(p: &mut Project, media: &str) -> u64 {
    let tracks = vec![ClipTrack { name: "V1".into(), media: media.into(), channel: 0, offset: 0, ..Default::default() }];
    p.add_object(CLIP, [(TRACKS.to_string(), tracks_value(&tracks))].into()).unwrap().0
}

/// Camera A (one clip from event time 100 s) and camera B (a clip from 130 s, then a
/// second from 400 s after it was stopped), a group of the two from 100 s, cut in at
/// group time 60 s (event 160 s) on V1 playing B.
fn shoot() -> (Project, u64, u64, u64, u64, [u64; 3]) {
    let mut p = Project::new();
    let (cam_a, _) = p.add_device("Cam A", "camera", Default::default()).unwrap();
    let (cam_b, _) = p.add_device("Cam B", "camera", Default::default()).unwrap();
    let (a1, b1, b2) = (clip(&mut p, "lib#1"), clip(&mut p, "lib#2"), clip(&mut p, "lib#3"));
    p.set_device(&[a1], cam_a).unwrap();
    p.set_device(&[b1, b2], cam_b).unwrap();
    p.set_sync(&[
        (a1, Some(SyncEntry::new(100 * SEC, "timecode", 1.0))),
        (b1, Some(SyncEntry::new(130 * SEC, "audio", 0.9))),
        (b2, Some(SyncEntry::new(400 * SEC, "audio", 0.9))),
    ])
    .unwrap();
    let (g, _) = p.add_group("Shoot", &[("A".into(), cam_a), ("B".into(), cam_b)], 100 * SEC, Default::default()).unwrap();
    let (seq, _) = p.add_sequence("s", (24, 1)).unwrap();
    let (v1, _) = p.add_track(seq, TrackKind::Video, "V1").unwrap();
    let mut props = timeline::Props::new();
    props.insert(ANGLE.into(), Value::Text("B".into()));
    let what = Place { source: Source::Clip { clip: g, track: "V1".into() }, source_in: 60 * SEC, dur: 10 * SEC, slip: 0, props };
    p.overwrite(v1, 0, what).unwrap();
    (p, g, v1, cam_a, cam_b, [a1, b1, b2])
}

#[test]
fn an_angle_plays_its_devices_clip_where_the_sync_map_puts_it() {
    let (p, _, v1, _, _, [_, b1, _]) = shoot();
    let item = p.track(v1).unwrap().items[0].clone();
    // Event 160 s is 30 s into B's first clip.
    let (media, _, offset) = p.resolve_item(&item).unwrap().unwrap();
    assert_eq!(media, "lib#2");
    assert_eq!(item.source_in + offset, 30 * SEC);
    assert_eq!(p.item_track(&item).unwrap().unwrap().media, "lib#2");
    assert_eq!(p.device_clips(p.device_of(b1).unwrap()).len(), 2);
}

#[test]
fn after_a_gap_the_next_clip_of_the_device_plays() {
    let (mut p, _, v1, _, _, _) = shoot();
    let item = p.track(v1).unwrap().items[0].clone();
    // Switched to B from group time 310 s (event 410 s): B's second clip, 10 s in.
    let mut later = item.clone();
    later.source_in = 310 * SEC;
    let (media, _, offset) = p.resolve_item(&later).unwrap().unwrap();
    assert_eq!((media.as_str(), later.source_in + offset), ("lib#3", 10 * SEC));
    let _ = p.switch_angle(item.id, "A", None).unwrap();
}

#[test]
fn adding_an_angle_that_starts_earlier_moves_no_cut() {
    let (mut p, g, v1, _, _, _) = shoot();
    let before = p.track(v1).unwrap().items[0].clone();
    let at_before = p.resolve_item(&before).unwrap();
    let (cam_c, _) = p.add_device("Cam C", "camera", Default::default()).unwrap();
    let c1 = clip(&mut p, "lib#4");
    p.set_device(&[c1], cam_c).unwrap();
    p.set_sync(&[(c1, Some(SyncEntry::new(10 * SEC, "audio", 0.8)))]).unwrap(); // long before the group's origin
    p.add_angle(g, cam_c, "").unwrap();
    let after = p.track(v1).unwrap().items[0].clone();
    assert_eq!((after.start, after.source_in), (before.start, before.source_in), "the cut is where it was");
    assert_eq!(p.resolve_item(&after).unwrap(), at_before, "and plays the same frame");
    assert_eq!(p.object(g).unwrap().props.get(ORIGIN), Some(&Value::Int(100 * SEC)), "the origin kept");
    assert_eq!(p.angles(g).unwrap()[2].name, "Cam C", "named after its device");
}

#[test]
fn slipping_a_source_moves_every_use_of_it_and_locks_it() {
    let (mut p, _, v1, _, _, [_, b1, _]) = shoot();
    let applied = p.slip_source(b1, 2 * SEC, true).unwrap();
    let item = p.track(v1).unwrap().items[0].clone();
    let (_, _, offset) = p.resolve_item(&item).unwrap().unwrap();
    assert_eq!(item.source_in + offset, 28 * SEC, "B's clip starts 2 s later on the event clock, so 2 s less into it");
    let s = p.sync_entry(b1).unwrap().unwrap();
    assert!(s.locked && s.method == "manual");
    p.apply_changes(&applied.undo).unwrap();
    assert!(!p.sync_entry(b1).unwrap().unwrap().locked, "one undo step");
}

#[test]
fn drift_never_builds_up_across_cuts() {
    // A camera 20 ppm slow over two hours: each cut is re-anchored on its fitted line.
    let f = frame_flicks(30, 1).unwrap();
    let mut p = Project::new();
    let (cam, _) = p.add_device("Cam", "camera", Default::default()).unwrap();
    let c = clip(&mut p, "lib#9");
    p.set_device(&[c], cam).unwrap();
    let rate = 1.0 + 20e-6;
    p.set_sync(&[(c, Some(SyncEntry { offset: 0, rate, confidence: 1.0, method: "audio".into(), locked: false }))]).unwrap();
    let (g, _) = p.add_group("Long take", &[("Cam".into(), cam)], 0, Default::default()).unwrap();
    let a = p.angles(g).unwrap()[0].clone();
    let mut worst: f64 = 0.0;
    for minute in 0..=120 {
        let gt = minute * 60 * SEC;
        let (_, offset) = p.angle_at(g, &a, gt).unwrap();
        let truth = gt as f64 / rate; // the clip's time at that event time
        worst = worst.max(((gt + offset) as f64 - truth).abs());
    }
    assert!(worst < f as f64 / 2.0, "every cut's first frame within half a frame ({:.3} frames)", worst / f as f64);
    let uncorrected = 120.0 * 60.0 * SEC as f64 * (1.0 - 1.0 / rate);
    assert!(uncorrected > 3.5 * f as f64, "uncorrected it would be about four frames out ({:.2})", uncorrected / f as f64);
}

#[test]
fn removing_an_angle_leaves_its_cuts_in_place_and_says_so() {
    let (mut p, g, v1, _, _, _) = shoot();
    p.remove_angle(g, "B").unwrap();
    let item = p.track(v1).unwrap().items[0].clone();
    assert_eq!(item.start, 0, "left in place");
    let err = p.resolve_item(&item).unwrap_err().to_string();
    assert!(err.contains("no angle \"B\""), "flagged, not silent: {err}");
    assert!(p.remove_angle(g, "B").is_err());
}

#[test]
fn splitting_a_group_moves_nothing_on_the_timeline() {
    let (mut p, g, v1, _, _, _) = shoot();
    let media_time = |p: &Project, i: &timeline::Item| p.resolve_item(i).unwrap().map(|(m, _, o)| (m, i.source_in + o));
    let before = media_time(&p, &p.track(v1).unwrap().items[0].clone());
    let (g2, _) = p.split_group(g, 30 * SEC).unwrap();
    let item = p.track(v1).unwrap().items[0].clone();
    assert!(matches!(item.source, Source::Clip { clip, .. } if clip == g2), "the item past the split plays the new group");
    assert_eq!(item.source_in, 30 * SEC);
    assert_eq!(media_time(&p, &item), before, "the same frame of the same file");
}

#[test]
fn order_policy_roles_and_range() {
    let (mut p, g, _, cam_a, _, [a1, ..]) = shoot();
    p.set_angle_order(g, &["B".into(), "A".into()]).unwrap();
    assert_eq!(p.angles(g).unwrap()[0].name, "B");
    assert!(p.set_angle_order(g, &["B".into()]).is_err());
    let policy: Value = serde_json::from_str::<serde_json::Value>(r#"{"scope": "video", "reference": "A"}"#).map(|v| serde_json::from_value(v).unwrap()).unwrap();
    p.set_audio_policy(g, policy).unwrap();
    let bad: Value = serde_json::from_value(serde_json::json!({"scope": "sideways"})).unwrap();
    assert!(p.set_audio_policy(g, bad).is_err());
    p.set_sync_role(&[cam_a], "self").unwrap();
    assert_eq!(p.sync_role(a1).as_deref(), Some("self"), "a clip takes its device's role");
    p.set_sync_role(&[a1], "scratch").unwrap();
    assert_eq!(p.sync_role(a1).as_deref(), Some("scratch"), "its own over its device's");
    assert_eq!(p.object(a1).unwrap().props.get(ROLE), Some(&Value::Text("scratch".into())));
    assert!(p.set_sync_role(&[a1], "loud").is_err());
    p.set_event_range(g, 0, 600 * SEC).unwrap();
    assert!(p.set_event_range(g, 10, 5).is_err());
}

#[test]
fn lining_the_same_clips_up_again_keeps_their_clock() {
    // Two clips lined up by timecode (one an hour into the day), then again by marks that
    // agree: the first group's cuts play what they did.
    let mut p = Project::new();
    let (a, b) = (clip(&mut p, "lib#1"), clip(&mut p, "lib#2"));
    let hour = 3600 * SEC;
    let (g1, _) = p.add_multicam_clips("tc", &[(a, "A".into(), hour), (b, "B".into(), hour + 5 * SEC)], "timecode", Default::default()).unwrap();
    let ang = p.angles(g1).unwrap();
    let before = (p.angle_at(g1, &ang[0], 20 * SEC).unwrap(), p.angle_at(g1, &ang[1], 20 * SEC).unwrap());
    // By marks: a clap at A's 10 s and B's 5 s (event time 0 = the clap).
    let (g2, _) = p.add_multicam_clips("marks", &[(a, "A".into(), -10 * SEC), (b, "B".into(), -5 * SEC)], "marks", Default::default()).unwrap();
    let ang = p.angles(g1).unwrap();
    assert_eq!((p.angle_at(g1, &ang[0], 20 * SEC).unwrap(), p.angle_at(g1, &ang[1], 20 * SEC).unwrap()), before, "the first group unchanged");
    assert_eq!(p.event_origin(g2), hour, "the new group in the same clock");
    assert_eq!(p.sync_entry(a).unwrap().unwrap().offset, hour);
}

#[test]
fn a_multicam_of_chosen_clips_is_what_was_chosen() {
    // Two cameras with nothing to tell them apart share a device, and both are locked
    // where a sync by hand left them. A multicam of the two is still two angles, lined
    // up as asked, and is listed in their bin after the first.
    let mut p = Project::new();
    let (a, b) = (clip(&mut p, "lib#1"), clip(&mut p, "lib#2"));
    let (bin, _) = p.add_object("editbrain.bin", [("editbrain.contents".to_string(), Value::List(vec![Value::Int(a as i64), Value::Int(b as i64)]))].into()).unwrap();
    let (dev, _) = p.add_object(timeline::syncmap::DEVICE, [("editbrain.name".to_string(), Value::Text("folder".into()))].into()).unwrap();
    p.set_device(&[a, b], dev).unwrap();
    for (c, at) in [(a, 0), (b, 7 * SEC)] {
        let mut e = SyncEntry::new(at, "manual", 1.0);
        e.locked = true;
        p.set_sync(&[(c, Some(e))]).unwrap();
    }
    let (g, _) = p.add_multicam_rated("take", &[(a, "A".into(), -10 * SEC), (b, "B".into(), -5 * SEC)], &[1.0, 1.0001], "audio", Default::default()).unwrap();
    let ang = p.angles(g).unwrap();
    assert_eq!(ang.len(), 2);
    assert_ne!(ang[0].device, ang[1].device, "each clip an angle of its own");
    assert_eq!(p.device_of(a), Some(dev), "the first keeps its device");
    assert_ne!(p.device_of(b), Some(dev), "the second is given one of its own");
    let (ea, eb) = (p.sync_entry(a).unwrap().unwrap(), p.sync_entry(b).unwrap().unwrap());
    assert_eq!(ea.offset, 0, "the one the others are placed against keeps its place");
    assert_eq!((eb.offset, eb.locked, eb.method.as_str()), (5 * SEC, true, "audio"), "the other is where it was asked to be, still locked");
    assert!((eb.rate - 1.0001).abs() < 1e-9, "with the rate found for it");
    let listed = match p.object(bin).unwrap().props.get("editbrain.contents") {
        Some(Value::List(l)) => l.clone(),
        _ => vec![],
    };
    assert_eq!(listed, vec![Value::Int(a as i64), Value::Int(g as i64), Value::Int(b as i64)], "listed in their bin, after the first");
    assert!(p.add_multicam_clips("twice", &[(a, "A".into(), 0), (a, "B".into(), 0)], "marks", Default::default()).is_err(), "a clip twice is refused");
}

#[test]
fn reordering_the_tiles_changes_no_cut() {
    let (mut p, g, v1, _, _, _) = shoot();
    // An item with no angle of its own plays the first angle, A.
    let mut item = p.track(v1).unwrap().items[0].clone();
    item.props.remove(ANGLE);
    let before = p.resolve_item(&item).unwrap();
    p.set_angle_order(g, &["B".into(), "A".into()]).unwrap();
    assert_eq!(p.resolve_item(&item).unwrap(), before, "still A");
}

fn angles_on(p: &Project, v1: u64) -> Vec<(i64, i64, String)> {
    p.track(v1)
        .unwrap()
        .items
        .iter()
        .map(|i| (i.start / SEC, i.end() / SEC, match i.props.get(ANGLE) { Some(Value::Text(t)) => t.clone(), _ => "-".into() }))
        .collect()
}

#[test]
fn cut_and_switch_cuts_there_or_switches_a_whole_piece_at_its_start() {
    let (mut p, _, v1, _, _, _) = shoot();
    let seq = p.sequences.keys().copied().next().unwrap();
    p.cut_and_switch(seq, 4 * SEC, "A", "video").unwrap();
    assert_eq!(angles_on(&p, v1), vec![(0, 4, "B".into()), (4, 10, "A".into())]);
    let before = p.track(v1).unwrap().items.len();
    p.cut_and_switch(seq, 4 * SEC, "B", "video").unwrap();
    assert_eq!(p.track(v1).unwrap().items.len(), before, "at a piece's start: switched whole, no cut");
    assert_eq!(angles_on(&p, v1)[1].2, "B");
    assert!(p.cut_and_switch(seq, 4 * SEC, "Z", "video").is_err(), "an angle the group hasn't");
    assert!(p.cut_and_switch(seq, 4 * SEC, "A", "audio").is_err(), "no sound track plays a multicam");
    assert!(p.cut_and_switch(seq, 4 * SEC, "A", "sideways").is_err());
}

#[test]
fn a_range_switch_over_a_mixed_selection_changes_only_multicam_pieces() {
    let (mut p, _, v1, _, _, [a1, ..]) = shoot();
    let seq = p.sequences.keys().copied().next().unwrap();
    // A plain clip after the multicam piece.
    let what = Place { source: Source::Clip { clip: a1, track: "V1".into() }, source_in: 0, dur: 4 * SEC, slip: 0, props: Default::default() };
    p.overwrite(v1, 10 * SEC, what).unwrap();
    p.switch_range(seq, 2 * SEC, Some(14 * SEC), "A", "video").unwrap();
    assert_eq!(angles_on(&p, v1), vec![(0, 2, "B".into()), (2, 10, "A".into()), (10, 14, "-".into())], "the plain clip untouched");
    p.switch_range(seq, 3 * SEC, Some(5 * SEC), "B", "video").unwrap();
    assert_eq!(angles_on(&p, v1), vec![(0, 2, "B".into()), (2, 3, "A".into()), (3, 5, "B".into()), (5, 10, "A".into()), (10, 14, "-".into())]);
    let runs = p.angle_runs(seq, "video").unwrap();
    assert_eq!(runs.iter().map(|r| r.2.as_str()).collect::<Vec<_>>(), ["B", "A", "B", "A"], "runs of angles, the plain clip not among them");
}

#[test]
fn punch_edges_keep_each_side() {
    let (mut p, _, v1, _, _, _) = shoot();
    let seq = p.sequences.keys().copied().next().unwrap();
    p.cut_multicam(seq, 3 * SEC, "video").unwrap();
    p.cut_multicam(seq, 7 * SEC, "video").unwrap();
    assert_eq!(angles_on(&p, v1), vec![(0, 3, "B".into()), (3, 7, "B".into()), (7, 10, "B".into())]);
    p.cut_and_switch(seq, 5 * SEC, "A", "video").unwrap();
    assert_eq!(angles_on(&p, v1)[2..], [(5, 7, "A".into()), (7, 10, "B".into())], "a switch inside the punch stops at its edge");
    assert_eq!(p.angle_runs(seq, "video").unwrap().len(), 3, "B, A, B: the two B pieces before 5 s one run");
}

/// A device's clips are kept between askings and are right after every kind of change:
/// a clip given the device, its place changed, taken off the device, removed, and undone.
#[test]
fn a_devices_clips_follow_every_change() {
    use timeline::syncmap::{DEVICE, SYNC, SyncEntry, to_value};
    use timeline::{Change, Object, Project, Value};
    let mut p = Project::new();
    let entry = |offset: i64| to_value(&SyncEntry { offset, rate: 1.0, confidence: 1.0, method: "test".into(), locked: false });
    let (cam, a, b) = (p.alloc(), p.alloc(), p.alloc());
    p.apply_changes(&[Change::AddObject(Object { id: cam, kind: DEVICE.into(), props: Default::default() })]).unwrap();
    for id in [a, b] {
        p.apply_changes(&[Change::AddObject(Object { id, kind: "editbrain.clip".into(), props: Default::default() })]).unwrap();
    }
    let ids = |p: &Project| p.device_clips(cam).into_iter().map(|(c, _)| c).collect::<Vec<_>>();
    assert!(ids(&p).is_empty(), "no clip is the device's yet");
    p.apply_changes(&[Change::SetProp { target: a, key: DEVICE.into(), value: Some(Value::Int(cam as i64)) }, Change::SetProp { target: a, key: SYNC.into(), value: Some(entry(500)) }]).unwrap();
    assert_eq!(ids(&p), vec![a], "a clip given the device and a place");
    p.apply_changes(&[Change::SetProp { target: b, key: DEVICE.into(), value: Some(Value::Int(cam as i64)) }, Change::SetProp { target: b, key: SYNC.into(), value: Some(entry(100)) }]).unwrap();
    assert_eq!(ids(&p), vec![b, a], "a second, earlier: first");
    p.apply_changes(&[Change::SetProp { target: b, key: SYNC.into(), value: Some(entry(900)) }]).unwrap();
    assert_eq!(ids(&p), vec![a, b], "its place changed: last");
    let copy = p.clone();
    p.apply_changes(&[Change::SetProp { target: a, key: DEVICE.into(), value: None }]).unwrap();
    assert_eq!(ids(&p), vec![b], "taken off the device");
    assert_eq!(ids(&copy), vec![a, b], "a copy made before keeps what was so then");
    let gone = p.objects[&b].clone();
    let results = p.remove_objects(vec![gone]);
    assert!(results[0].is_ok() && ids(&p).is_empty(), "removed with others: gone from the device");
}
