use timeline::time::frame_flicks;
use timeline::{Flicks, Id, Place, Project, Side, Source, TrackKind};

struct T {
    p: Project,
    v1: Id,
    f: Flicks,
}

fn clip(name: &str, source_in: Flicks, dur: Flicks) -> Place {
    Place { source: Source::Media { media: name.into(), channel: 0 }, source_in, dur, slip: 0, props: Default::default() }
}

/// V1: a at 0-10 (source 100), b at 10-20 (source 200), filler, c at 30-40 (source 300).
fn setup() -> T {
    let mut p = Project::new();
    let (seq, _) = p.add_sequence("trims", (24000, 1001)).unwrap();
    let (v1, _) = p.add_track(seq, TrackKind::Video, "V1").unwrap();
    let f = frame_flicks(24000, 1001).unwrap();
    for (name, at, src) in [("a", 0, 100), ("b", 10, 200), ("c", 30, 300)] {
        p.overwrite(v1, at * f, clip(name, src * f, 10 * f)).unwrap();
    }
    T { p, v1, f }
}

/// (start, dur, media, source_in) in frames.
fn layout(t: &T) -> Vec<(i64, i64, String, i64)> {
    t.p.track(t.v1)
        .unwrap()
        .items
        .iter()
        .map(|i| {
            let Source::Media { media, .. } = &i.source else { panic!() };
            (i.start / t.f, i.dur / t.f, media.clone(), i.source_in / t.f)
        })
        .collect()
}

fn l(v: &[(i64, i64, &str, i64)]) -> Vec<(i64, i64, String, i64)> {
    v.iter().map(|&(a, b, c, d)| (a, b, c.to_string(), d)).collect()
}

fn trims_and_undoes(side: Side, at: i64, by: i64, want: &[(i64, i64, &str, i64)]) {
    let mut t = setup();
    let before = t.p.clone();
    let done = t.p.trim(t.v1, at * t.f, side, by * t.f).unwrap();
    assert_eq!(layout(&t), l(want), "{side:?} at {at} by {by}");
    t.p.apply_changes(&done.undo).unwrap();
    assert_eq!(t.p, before);
}

#[test]
fn ripple_trims_either_side() {
    trims_and_undoes(Side::Out, 10, 3, &[(0, 13, "a", 100), (13, 10, "b", 200), (33, 10, "c", 300)]);
    trims_and_undoes(Side::Out, 10, -3, &[(0, 7, "a", 100), (7, 10, "b", 200), (27, 10, "c", 300)]);
    trims_and_undoes(Side::In, 10, 3, &[(0, 10, "a", 100), (10, 7, "b", 203), (27, 10, "c", 300)]);
    trims_and_undoes(Side::In, 10, -3, &[(0, 10, "a", 100), (10, 13, "b", 197), (33, 10, "c", 300)]);
}

#[test]
fn rolls_move_the_point_alone() {
    trims_and_undoes(Side::Both, 10, 3, &[(0, 13, "a", 100), (13, 7, "b", 203), (30, 10, "c", 300)]);
    trims_and_undoes(Side::Both, 10, -3, &[(0, 7, "a", 100), (7, 13, "b", 197), (30, 10, "c", 300)]);
}

#[test]
fn filler_trims_like_an_item() {
    // The edit point at 20 has b before it and filler after.
    trims_and_undoes(Side::Both, 20, 4, &[(0, 10, "a", 100), (10, 14, "b", 200), (30, 10, "c", 300)]);
    trims_and_undoes(Side::In, 20, 4, &[(0, 10, "a", 100), (10, 10, "b", 200), (26, 10, "c", 300)]);
    trims_and_undoes(Side::Out, 30, -4, &[(0, 10, "a", 100), (10, 10, "b", 200), (26, 10, "c", 300)]);
    let mut t = setup();
    assert!(t.p.trim(t.v1, 20 * t.f, Side::Both, 11 * t.f).is_err(), "a roll cannot go past the filler into c");
    assert!(t.p.trim(t.v1, 10 * t.f, Side::Both, 10 * t.f).is_err(), "nor trim b to nothing");
    assert!(t.p.trim(t.v1, 5 * t.f, Side::Out, t.f).is_err(), "nor trim where an item plays through");
    assert!(t.p.trim(t.v1, 25 * t.f, Side::Out, t.f).is_err(), "nor in the middle of filler");
}

#[test]
fn slips_and_slides() {
    let mut t = setup();
    let ids: Vec<Id> = t.p.track(t.v1).unwrap().items.iter().map(|i| i.id).collect();
    let before = t.p.clone();
    let done = t.p.slip_content(ids[1], 5 * t.f).unwrap();
    assert_eq!(layout(&t), l(&[(0, 10, "a", 100), (10, 10, "b", 205), (30, 10, "c", 300)]));
    t.p.apply_changes(&done.undo).unwrap();
    let done = t.p.slide(ids[1], 4 * t.f).unwrap();
    assert_eq!(layout(&t), l(&[(0, 14, "a", 100), (14, 10, "b", 200), (30, 10, "c", 300)]), "into the filler after it");
    t.p.apply_changes(&done.undo).unwrap();
    let done = t.p.slide(ids[1], -4 * t.f).unwrap();
    assert_eq!(layout(&t), l(&[(0, 6, "a", 100), (6, 10, "b", 200), (30, 10, "c", 300)]));
    t.p.apply_changes(&done.undo).unwrap();
    assert_eq!(t.p, before);
    let done = t.p.slide(ids[2], -4 * t.f).unwrap();
    assert_eq!(layout(&t), l(&[(0, 10, "a", 100), (10, 10, "b", 200), (26, 10, "c", 300)]), "c into the filler before it");
    t.p.apply_changes(&done.undo).unwrap();
    // Two in a row slid as one: both move, showing the same; only what is outside them gives and takes.
    let done = t.p.slide_run(&[ids[1], ids[0]], 4 * t.f).unwrap();
    assert_eq!(layout(&t), l(&[(4, 10, "a", 100), (14, 10, "b", 200), (30, 10, "c", 300)]), "a and b into the filler after b");
    t.p.apply_changes(&done.undo).unwrap();
    assert_eq!(t.p, before);
    assert!(t.p.slide_run(&[ids[0], ids[2]], t.f).is_err(), "not two with something between them");
    assert!(t.p.slide(ids[1], 11 * t.f).is_err(), "not past the filler");
    assert!(t.p.slide(ids[0], -1).is_err(), "nor before 0");
    assert_eq!(t.p, before);
}
