const NONE: sync::Options = sync::Options { rules: false, on_conflict: None, trim_hides_markers: false };
use sync::{Intent, MoveMode, Options, edit};
use timeline::marker::MARKER;
use timeline::time::frame_flicks;
use timeline::{Error, Place, Project, Source, TrackKind};

fn clip(dur: i64) -> Place {
    Place { source: Source::Media { media: "m".into(), channel: 0 }, source_in: 0, dur, slip: 0, props: Default::default() }
}

const ON: Options = Options { rules: true, on_conflict: None, trim_hides_markers: false };

/// V1 with clips at 0-10, 10-20, 20-30 and A1, A2 empty.
fn setup() -> (Project, u64, [u64; 3], [u64; 3], i64) {
    let f = frame_flicks(24, 1).unwrap();
    let mut p = Project::new();
    let (seq, _) = p.add_sequence("s", (24, 1)).unwrap();
    let t: Vec<u64> = [("V1", TrackKind::Video), ("A1", TrackKind::Audio), ("A2", TrackKind::Audio)].iter().map(|(n, k)| p.add_track(seq, *k, n).unwrap().0).collect();
    let items: Vec<u64> = (0..3).map(|i| p.overwrite(t[0], i * 10 * f, clip(10 * f)).unwrap().0).collect();
    (p, seq, [t[0], t[1], t[2]], [items[0], items[1], items[2]], f)
}

fn marks(p: &Project, seq: u64) -> Vec<i64> {
    let mut v: Vec<i64> = p.annotations.values().filter(|a| a.kind == MARKER && a.target == seq).map(|a| a.start).collect();
    v.sort();
    v
}

#[test]
fn sequence_markers_keep_sync_like_a_locked_track() {
    let (mut p, seq, t, items, f) = setup();
    for at in [5, 15, 25] {
        p.add_marker(seq, at * f, "", "", "").unwrap();
    }
    edit(&mut p, Intent::Insert { track: t[0], at: 10 * f, what: clip(4 * f) }, &ON).unwrap();
    assert_eq!(marks(&p, seq), vec![5 * f, 19 * f, 29 * f]);
    // One in a stretch cut out goes with it; those after come back.
    edit(&mut p, Intent::Cut { tracks: vec![t[0]], from: 14 * f, to: 24 * f, sound: None }, &ON).unwrap();
    assert_eq!(marks(&p, seq), vec![5 * f, 19 * f]);
    // A stretch moved by insert takes its markers along.
    let (mut p, seq, _, items2, f2) = setup();
    let _ = (items, f);
    p.add_marker(seq, 3 * f2, "", "", "").unwrap();
    edit(&mut p, Intent::Move { items: vec![items2[0]], by: 20 * f2, to_tracks: Default::default(), mode: MoveMode::Insert, copy: false }, &ON).unwrap();
    assert_eq!(marks(&p, seq), vec![23 * f2]);
}

#[test]
fn the_worker_slides_with_its_boss_and_is_never_cut() {
    let (mut p, seq, t, items, f) = setup();
    // Music on A1 and A2 from 0, its hit at 25 on the third shot's frame 5.
    let (m1, _) = p.overwrite(t[1], 0, clip(40 * f)).unwrap();
    p.overwrite(t[2], 0, clip(40 * f)).unwrap();
    p.apply_changes(&[timeline::Change::SetProp { target: t[1], key: sync::LOCK.into(), value: Some(false.into()) }]).unwrap();
    p.set_relative_sync(items[2], 25 * f, t[1], 25 * f, &[t[2]]).unwrap();
    // Cutting 15 frames out before the Boss: the music slides 15 earlier, off the front.
    edit(&mut p, Intent::Cut { tracks: vec![t[0]], from: 0, to: 15 * f, sound: None }, &ON).unwrap();
    let pair = p.relative_sync(seq).unwrap();
    assert_eq!((pair.boss_at, pair.worker_at), (10 * f, 10 * f));
    assert_eq!(p.item(m1).unwrap().1.start, -15 * f, "hangs off the front, whole");
    assert_eq!(p.track(t[2]).unwrap().items[0].start, -15 * f, "the track with it slides too");
    // An insert after the Boss moves nothing on the Worker.
    edit(&mut p, Intent::Insert { track: t[0], at: 15 * f, what: clip(3 * f) }, &ON).unwrap();
    assert_eq!(p.item(m1).unwrap().1.start, -15 * f);
    // Edits on a Worker track are refused.
    let err = edit(&mut p, Intent::Cut { tracks: vec![t[1]], from: 0, to: f, sound: None }, &ON).unwrap_err();
    assert!(matches!(err, Error::Refused(ref m) if m.contains("Worker")), "{err}");
    // A split of the Boss's item keeps the pair; moving the half with the Boss moves it.
    let boss = p.relative_sync(seq).unwrap().boss_item;
    edit(&mut p, Intent::Trim { points: vec![(t[0], 5 * f, timeline::Side::In)], by: 2 * f, overwrite: false, asymmetric: None }, &ON).unwrap();
    let pair = p.relative_sync(seq).unwrap();
    assert_eq!(pair.boss_at, pair.worker_at);
    // The Boss's item lifted away: the pair breaks, said, and undo brings it back.
    let boss = p.relative_sync(seq).map(|x| x.boss_item).unwrap_or(boss);
    let (bi, b) = p.item(boss).map(|(_, i)| (i.start, i.end())).unwrap();
    let (out, applied) = edit(&mut p, Intent::Lift { tracks: vec![t[0]], from: bi, to: b, sound: None }, &ON).unwrap();
    assert!(p.relative_sync(seq).is_none());
    assert!(out.warnings.iter().any(|w| w.contains("relative sync pair is broken")), "{:?}", out.warnings);
    p.apply_changes(&applied.undo).unwrap();
    assert!(p.relative_sync(seq).is_some());
}

fn clip_place(p: &mut Project, source_in: i64, dur: i64) -> (u64, Place) {
    let c = match p.objects.values().find(|o| o.kind == timeline::clip::CLIP) {
        Some(o) => o.id,
        None => {
            let tracks = timeline::clip::tracks_value(&[timeline::ClipTrack { name: "V1".into(), media: "m".into(), ..Default::default() }]);
            p.add_object(timeline::clip::CLIP, [(timeline::clip::TRACKS.to_string(), tracks)].into()).unwrap().0
        }
    };
    (c, Place { source: Source::Clip { clip: c, track: "V1".into() }, source_in, dur, slip: 0, props: Default::default() })
}

#[test]
fn trimming_can_take_a_clip_marker_from_that_use_only() {
    let f = frame_flicks(24, 1).unwrap();
    let mut p = Project::new();
    let (seq, _) = p.add_sequence("s", (24, 1)).unwrap();
    let (v1, _) = p.add_track(seq, TrackKind::Video, "V1").unwrap();
    let (c, a) = clip_place(&mut p, 0, 10 * f);
    p.overwrite(v1, 0, a).unwrap();
    let (_, b) = clip_place(&mut p, 0, 10 * f);
    p.overwrite(v1, 20 * f, b).unwrap();
    p.add_marker(c, 8 * f, "", "", "").unwrap();
    let shown = |p: &Project| p.sequence_markers(seq).unwrap().iter().map(|m| m.at / f).collect::<Vec<_>>();
    assert_eq!(shown(&p), vec![8, 28]);
    let hide = Options { trim_hides_markers: true, ..ON };
    edit(&mut p, Intent::Trim { points: vec![(v1, 10 * f, timeline::Side::Out)], by: -4 * f, overwrite: false, asymmetric: None }, &hide).unwrap();
    edit(&mut p, Intent::Trim { points: vec![(v1, 6 * f, timeline::Side::Out)], by: 4 * f, overwrite: false, asymmetric: None }, &hide).unwrap();
    assert_eq!(shown(&p), vec![28], "gone from the use trimmed, even trimmed back; the other keeps it");
    assert_eq!(p.markers_of_clip(c).unwrap().len(), 1, "the clip keeps it");
}

#[test]
fn the_pair_takes_one_colour() {
    let (mut p, seq, t, items, f) = setup();
    p.set_relative_sync(items[1], 15 * f, t[1], 15 * f, &[]).unwrap();
    assert_eq!(p.relative_sync(seq).unwrap().colour, "gold");
    let w = p.relative_sync(seq).unwrap().worker;
    p.set_marker(w, Some("blue"), None, None, None).unwrap();
    let pair = p.relative_sync(seq).unwrap();
    assert_eq!(pair.colour, "blue");
    assert_eq!(p.annotations[&pair.boss].props.get("colour"), Some(&"blue".into()));
}
