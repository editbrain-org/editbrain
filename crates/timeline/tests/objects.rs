use timeline::clip::{CLIP, TRACKS, tracks_value};
use timeline::time::frame_flicks;
use timeline::{ClipTrack, Place, Project, Source, TrackKind, Value};

fn clip_project() -> (Project, u64, u64, i64) {
    let f = frame_flicks(24000, 1001).unwrap();
    let mut p = Project::new();
    let tracks = vec![
        ClipTrack { name: "V1".into(), media: "lib#3".into(), channel: 0, offset: 0, ..Default::default() },
        ClipTrack { name: "A1".into(), media: "sound#1".into(), channel: 1, offset: 48 * f, ..Default::default() },
    ];
    let (clip, _) = p.add_object(CLIP, [(TRACKS.to_string(), tracks_value(&tracks))].into()).unwrap();
    let (seq, _) = p.add_sequence("s", (24000, 1001)).unwrap();
    let (a1, _) = p.add_track(seq, TrackKind::Audio, "A1").unwrap();
    let what = Place { source: Source::Clip { clip, track: "A1".into() }, source_in: 0, dur: 10 * f, slip: 0, props: Default::default() };
    p.overwrite(a1, 0, what).unwrap();
    (p, clip, a1, f)
}

#[test]
fn a_clip_track_resolves_to_its_file_channel_and_offset() {
    let (p, clip, _, f) = clip_project();
    let got = p.resolve(&Source::Clip { clip, track: "A1".into() }).unwrap();
    assert_eq!(got, Some(("sound#1".into(), 1, 48 * f)));
    assert!(p.resolve(&Source::Clip { clip, track: "A9".into() }).is_err());
}

#[test]
fn a_snapshot_restores_clips_before_the_items_that_play_them() {
    let (mut p, clip, _, _) = clip_project();
    p.add_annotation(clip, "someplugin.face", 0, 0, Default::default()).unwrap();
    p.add_object("someplugin.thing", [("someplugin.x".to_string(), Value::Int(3))].into()).unwrap();
    let back = Project::restore(&p.snapshot()).unwrap();
    assert_eq!(back, p);
}

#[test]
fn a_clip_in_use_or_annotated_stays() {
    let (mut p, clip, a1, _) = clip_project();
    let err = p.remove_object(clip).unwrap_err().to_string();
    assert!(err.contains("still played"), "{err}");
    let (start, end) = (p.track(a1).unwrap().items[0].start, p.track(a1).unwrap().items[0].end());
    p.lift(a1, start, end).unwrap();
    let (ann, _) = p.add_annotation(clip, "editbrain.note", 0, 0, Default::default()).unwrap();
    assert!(p.remove_object(clip).is_err());
    p.remove_annotation(ann).unwrap();
    p.remove_object(clip).unwrap();
    // An item cannot name a clip that is not there.
    let what = Place { source: Source::Clip { clip, track: "A1".into() }, source_in: 0, dur: 1, slip: 0, props: Default::default() };
    assert!(p.overwrite(a1, 0, what).is_err());
}

#[test]
fn a_subclip_plays_its_clips_tracks_from_its_in_point() {
    use timeline::clip::{RANGE, SUBCLIP_OF};
    let (mut p, clip, a1, f) = clip_project();
    let range = |start: i64, dur: i64| Value::List(vec![Value::Int(start), Value::Int(dur)]);
    let (sub, _) = p.add_object(CLIP, [(SUBCLIP_OF.to_string(), Value::Int(clip as i64)), (RANGE.to_string(), range(100 * f, 30 * f))].into()).unwrap();
    let got = p.resolve(&Source::Clip { clip: sub, track: "A1".into() }).unwrap();
    assert_eq!(got, Some(("sound#1".into(), 1, 148 * f)), "the clip's offset plus the in point");
    assert_eq!(p.clip_limit(sub).unwrap(), Some(30 * f));
    assert_eq!(p.clip_limit(clip).unwrap(), None);
    // A subclip of the subclip adds its own in point.
    let (subsub, _) = p.add_object(CLIP, [(SUBCLIP_OF.to_string(), Value::Int(sub as i64)), (RANGE.to_string(), range(10 * f, 5 * f))].into()).unwrap();
    assert_eq!(p.clip_tracks(subsub).unwrap()[0].offset, 110 * f);
    // Relinking the clip moves the subclip too.
    let mut tracks = p.clip_tracks(clip).unwrap();
    tracks[0].media = "lib#4".into();
    p.apply_changes(&[timeline::Change::SetProp { target: clip, key: TRACKS.into(), value: Some(tracks_value(&tracks)) }]).unwrap();
    assert_eq!(p.clip_tracks(subsub).unwrap()[0].media, "lib#4");
    // An item plays it like any clip.
    let what = Place { source: Source::Clip { clip: sub, track: "A1".into() }, source_in: 0, dur: 10 * f, slip: 0, props: Default::default() };
    p.overwrite(a1, 20 * f, what).unwrap();
    // The clip stays while a subclip plays from it; a bad range is said.
    let err = p.remove_object(clip).unwrap_err().to_string();
    assert!(err.contains("still"), "{err}");
    let (bad, _) = p.add_object(CLIP, [(SUBCLIP_OF.to_string(), Value::Int(clip as i64)), (RANGE.to_string(), range(0, 0))].into()).unwrap();
    assert!(p.clip_tracks(bad).unwrap_err().to_string().contains("[in, dur]"));
}

#[test]
fn undoing_a_shift_earlier_leaves_the_annotations_it_left() {
    use timeline::Change;
    let (mut p, _, a1, f) = clip_project();
    // The item (0..10) is followed by empty space; one annotation in the stretch a shift
    // from 20 by -5 closes up, one after it.
    let (stays, _) = p.add_annotation(a1, "someplugin.note", 17 * f, 0, Default::default()).unwrap();
    let (moves, _) = p.add_annotation(a1, "someplugin.note", 22 * f, 0, Default::default()).unwrap();
    let before = p.clone();
    let undo = p.apply(Change::Shift { track: a1, from: 20 * f, delta: -5 * f, held: Vec::new() }).unwrap();
    assert_eq!(p.annotations[&stays].start, 17 * f);
    assert_eq!(p.annotations[&moves].start, 17 * f, "moved in beside it");
    let redo = p.apply(undo).unwrap();
    assert_eq!(p, before, "undone: each where it was");
    assert_eq!(redo, Change::Shift { track: a1, from: 20 * f, delta: -5 * f, held: Vec::new() });
    // As a journal from before `held` wrote one.
    let old: Change = serde_json::from_value(serde_json::json!({"Shift": {"track": a1, "from": 0, "delta": 0}})).unwrap();
    assert!(matches!(old, Change::Shift { held, .. } if held.is_empty()));
}
