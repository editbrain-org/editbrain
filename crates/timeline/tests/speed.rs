//! Speed changes in the timeline (docs/speed-spec.md): trims, splits and the source
//! an item shows go by its speed.

use timeline::speed::{SPEED, Speed};
use timeline::time::frame_flicks;
use timeline::{Flicks, Id, Place, Project, Side, Source, TrackKind};

fn place(source_in: Flicks, dur: Flicks, speed: Option<Speed>) -> Place {
    let mut props = timeline::Props::new();
    if let Some(s) = speed.filter(|s| !s.is_normal()) {
        props.insert(SPEED.into(), s.value());
    }
    Place { source: Source::Media { media: "m".into(), channel: 0 }, source_in, dur, slip: 0, props }
}

fn setup(speed: Speed) -> (Project, Id, Flicks) {
    let mut p = Project::new();
    let (seq, _) = p.add_sequence("speed", (24000, 1001)).unwrap();
    let (v1, _) = p.add_track(seq, TrackKind::Video, "V1").unwrap();
    let f = frame_flicks(24000, 1001).unwrap();
    // a: 20 frames at 0 from source frame 100, at `speed`; b: 10 frames after it.
    p.overwrite(v1, 0, place(100 * f, 20 * f, Some(speed))).unwrap();
    p.overwrite(v1, 20 * f, place(500 * f, 10 * f, None)).unwrap();
    (p, v1, f)
}

/// The source frame each of an item's frames shows.
fn shown(p: &Project, v1: Id, n: usize, f: Flicks) -> Vec<i64> {
    let it = &p.track(v1).unwrap().items[n];
    (0..it.dur / f).map(|k| it.source_at(it.start + k * f).div_euclid(f)).collect()
}

#[test]
fn half_speed_shows_each_frame_twice() {
    let (p, v1, f) = setup(Speed::rate(1, 2).unwrap());
    let it = &p.track(v1).unwrap().items[0];
    assert_eq!(shown(&p, v1, 0, f)[..6], [100, 100, 101, 101, 102, 102]);
    assert_eq!(it.source_span(f), (100 * f, 110 * f));
    assert_eq!(it.time_of(105 * f), 10 * f);
}

#[test]
fn trimming_a_retimed_head_uses_the_source_at_its_speed() {
    let (mut p, v1, f) = setup(Speed::rate(1, 2).unwrap());
    let before = p.clone();
    // Ripple 4 frames off a's head: 2 frames of its source.
    let done = p.trim(v1, 0, Side::In, 4 * f).unwrap();
    let a = &p.track(v1).unwrap().items[0];
    assert_eq!((a.start, a.dur, a.source_in), (0, 16 * f, 102 * f));
    assert_eq!(shown(&p, v1, 0, f)[..4], [102, 102, 103, 103]);
    p.apply_changes(&done.undo).unwrap();
    assert_eq!(p, before);
    // Roll the cut between a and b 4 frames later: a shows 2 more frames of its source.
    p.trim(v1, 20 * f, Side::Both, 4 * f).unwrap();
    let a = &p.track(v1).unwrap().items[0];
    assert_eq!((a.dur, a.source_span(f)), (24 * f, (100 * f, 112 * f)));
}

#[test]
fn a_split_carries_on_where_it_was() {
    for speed in [Speed::rate(1, 2).unwrap(), Speed::rate(2, 1).unwrap(), Speed::rate(-1, 1).unwrap(), Speed::rate(0, 1).unwrap()] {
        let (mut p, v1, f) = setup(speed.clone());
        let whole = shown(&p, v1, 0, f);
        p.add_edit(&[v1], 7 * f).unwrap();
        let mut split = shown(&p, v1, 0, f);
        split.extend(shown(&p, v1, 1, f));
        assert_eq!(split, whole, "{speed:?}");
    }
}

#[test]
fn backwards_and_freeze() {
    let (p, v1, f) = setup(Speed::rate(-1, 1).unwrap());
    assert_eq!(shown(&p, v1, 0, f)[..3], [100, 99, 98]);
    let it = &p.track(v1).unwrap().items[0];
    assert_eq!(it.source_span(f), (81 * f, 101 * f));
    let (p, v1, f) = setup(Speed::rate(0, 1).unwrap());
    assert!(shown(&p, v1, 0, f).iter().all(|&s| s == 100));
}

#[test]
fn set_speed_keeping_the_length_or_what_plays() {
    use timeline::speed::Keep;
    let (mut p, v1, f) = setup(Speed::rate(1, 1).unwrap());
    let a = p.track(v1).unwrap().items[0].id;
    let before = p.clone();
    // Keeping its length: 20 frames at 200% play 40 of the clip.
    p.set_speed(&[a], Speed::rate(2, 1), Keep::Length, f).unwrap();
    let it = &p.track(v1).unwrap().items[0];
    assert_eq!((it.dur, it.source_span(f)), (20 * f, (100 * f, 140 * f)));
    // Taken off again: as it was.
    p.set_speed(&[a], None, Keep::Length, f).unwrap();
    assert_eq!(p.track(v1).unwrap().items, before.track(v1).unwrap().items);
    // Keeping what plays, rippling: at 50% it is 40 frames long and b moves 20 later.
    let done = p.set_speed(&[a], Speed::rate(1, 2), Keep::Content { ripple: true }, f).unwrap();
    let items = &p.track(v1).unwrap().items;
    assert_eq!((items[0].dur, items[0].source_span(f), items[1].start), (40 * f, (100 * f, 120 * f), 40 * f));
    p.apply_changes(&done.undo).unwrap();
    assert_eq!(p, before);
    // Keeping what plays, overwriting: at 25% a runs to 80 frames over all of b (20-30).
    p.set_speed(&[a], Speed::rate(1, 4), Keep::Content { ripple: false }, f).unwrap();
    let items = &p.track(v1).unwrap().items;
    assert_eq!((items.len(), items[0].dur), (1, 80 * f));
    // At 150%, 20 frames of the clip play in 13 (13.3 to the nearest frame), the rest filler.
    let (mut p, v1, f) = setup(Speed::rate(1, 1).unwrap());
    let a = p.track(v1).unwrap().items[0].id;
    p.set_speed(&[a], Speed::rate(3, 2), Keep::Content { ripple: false }, f).unwrap();
    let items = &p.track(v1).unwrap().items;
    assert_eq!((items[0].dur, items[1].start), (13 * f, 20 * f));
    // Shrinking without a ripple leaves filler: at 400% the 20 frames play in 5.
    let (mut p, v1, f) = setup(Speed::rate(1, 1).unwrap());
    let a = p.track(v1).unwrap().items[0].id;
    p.set_speed(&[a], Speed::rate(4, 1), Keep::Content { ripple: false }, f).unwrap();
    let items = &p.track(v1).unwrap().items;
    assert_eq!((items[0].dur, items[1].start), (5 * f, 20 * f));
    // Backwards keeps the same frames, the other way round.
    let (mut p, v1, f) = setup(Speed::rate(1, 1).unwrap());
    let a = p.track(v1).unwrap().items[0].id;
    p.set_speed(&[a], Speed::rate(-1, 1), Keep::Length, f).unwrap();
    assert_eq!(shown(&p, v1, 0, f)[..3], [119, 118, 117]);
    assert_eq!(p.track(v1).unwrap().items[0].source_span(f), (100 * f, 120 * f));
    // A freeze can't keep what plays.
    assert!(p.set_speed(&[a], Speed::rate(0, 1), Keep::Content { ripple: true }, f).is_err());
}
