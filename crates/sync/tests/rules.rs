const NONE: sync::Options = sync::Options { rules: false, on_conflict: None, trim_hides_markers: false };
use sync::{Conflict, Intent, Options, edit};
use timeline::time::frame_flicks;
use timeline::{Place, Project, Source, TrackKind, Value};

fn clip(dur: i64) -> Place {
    Place { source: Source::Media { media: "m".into(), channel: 0 }, source_in: 0, dur, slip: 0, props: Default::default() }
}

/// V1, A1, A2, each with a 10-frame clip at 0.
fn three() -> (Project, [u64; 3], i64) {
    let f = frame_flicks(24000, 1001).unwrap();
    let mut p = Project::new();
    let (seq, _) = p.add_sequence("s", (24000, 1001)).unwrap();
    let t: Vec<u64> = [("V1", TrackKind::Video), ("A1", TrackKind::Audio), ("A2", TrackKind::Audio)]
        .iter()
        .map(|(n, k)| p.add_track(seq, *k, n).unwrap().0)
        .collect();
    for &id in &t {
        p.overwrite(id, 0, clip(10 * f)).unwrap();
    }
    (p, [t[0], t[1], t[2]], f)
}

fn ends(p: &Project, t: &[u64]) -> Vec<i64> {
    t.iter().map(|&id| p.track(id).unwrap().end()).collect()
}

#[test]
fn an_insert_fills_the_other_locked_tracks_and_undoes_whole() {
    let (mut p, t, f) = three();
    let on = Options { rules: true, on_conflict: None, ..NONE };
    let (_, applied) = edit(&mut p, Intent::Insert { track: t[0], at: 2 * f, what: clip(3 * f) }, &on).unwrap();
    assert_eq!(ends(&p, &t), vec![13 * f; 3]);
    p.apply_changes(&applied.undo).unwrap();
    assert_eq!(ends(&p, &t), vec![10 * f; 3]);
    // Literal: only the track named.
    edit(&mut p, Intent::Insert { track: t[0], at: 2 * f, what: clip(3 * f) }, &Options::default()).unwrap();
    assert_eq!(ends(&p, &t), vec![13 * f, 10 * f, 10 * f]);
}

#[test]
fn a_refused_cut_changes_nothing_and_the_choices_work() {
    let (mut p, t, f) = three();
    let before = p.clone();
    let cut = |tracks: Vec<u64>| Intent::Cut { tracks, from: 2 * f, to: 4 * f, sound: None };
    let err = edit(&mut p, cut(vec![t[0], t[1]]), &Options { rules: true, on_conflict: None, ..NONE }).unwrap_err();
    assert!(matches!(err, timeline::Error::Refused(ref m) if m.contains("A2") && m.contains("cut_through or skip")), "{err}");
    assert_eq!(p, before, "the cut V1 and A1 got before A2 refused is taken back");
    let (out, _) = edit(&mut p, cut(vec![t[0], t[1]]), &Options { rules: true, on_conflict: Some(Conflict::Skip), ..NONE }).unwrap();
    assert_eq!(ends(&p, &t), vec![8 * f, 8 * f, 10 * f]);
    assert!(out.warnings[0].starts_with("A2 left as it was"));
    // An unlocked track is left alone without asking.
    let (mut p, t, f) = three();
    p.apply_changes(&[timeline::Change::SetProp { target: t[2], key: sync::LOCK.into(), value: Some(Value::Bool(false)) }]).unwrap();
    edit(&mut p, cut(vec![t[0], t[1]]), &Options { rules: true, on_conflict: None, ..NONE }).unwrap();
    assert_eq!(ends(&p, &t), vec![8 * f, 8 * f, 10 * f]);
}

/// V1, A1, A2 each with clips at 0-10 and 10-20, linked across tracks by position.
fn cut_of_two() -> (Project, [u64; 3], i64) {
    let (mut p, t, f) = three();
    for &id in &t {
        p.overwrite(id, 10 * f, Place { source_in: 100 * f, ..clip(10 * f) }).unwrap();
    }
    (p, t, f)
}

#[test]
fn a_ripple_trim_keeps_the_locked_tracks_in_step() {
    let (mut p, t, f) = cut_of_two();
    let on = Options { rules: true, on_conflict: None, ..NONE };
    let before = p.clone();
    // V1 and A1 lengthen at the cut; A2 gets filler there.
    let trim = |side, by| Intent::Trim { points: vec![(t[0], 10 * f, side), (t[1], 10 * f, side)], by, overwrite: false, asymmetric: None };
    let (_, applied) = edit(&mut p, trim(timeline::Side::Out, 3 * f), &on).unwrap();
    assert_eq!(ends(&p, &t), vec![23 * f; 3]);
    assert!(p.track(t[2]).unwrap().item_at(11 * f).is_none(), "filler at the point on A2");
    p.apply_changes(&applied.undo).unwrap();
    assert_eq!(p, before);
    // Shortening needs A2 to give up media at the point: refused, and nothing changes.
    let err = edit(&mut p, trim(timeline::Side::In, 3 * f), &on).unwrap_err();
    assert!(matches!(err, timeline::Error::Refused(ref m) if m.contains("trimming 3 frames") && m.contains("trim A2 too")), "{err}");
    assert_eq!(p, before);
    // Sides that lengthen and shorten at once are refused while the rules are on.
    let mixed = Intent::Trim { points: vec![(t[0], 10 * f, timeline::Side::Out), (t[1], 10 * f, timeline::Side::In)], by: f, overwrite: false, asymmetric: None };
    assert!(edit(&mut p, mixed, &on).is_err());
    assert_eq!(p, before);
    // A roll changes no length.
    let roll = Intent::Trim { points: vec![(t[0], 10 * f, timeline::Side::Both)], by: 2 * f, overwrite: false, asymmetric: None };
    edit(&mut p, roll, &on).unwrap();
    assert_eq!(ends(&p, &t), vec![20 * f; 3]);
}

#[test]
fn a_roll_beside_a_one_sided_trim_is_made() {
    // Avid's: V1 rolled, A1's end before the cut lengthened. V1 keeps its length; A1
    // lengthens, and A2 (locked, not chosen) gets filler to stay with A1.
    let (mut p, t, f) = cut_of_two();
    let on = Options { rules: true, on_conflict: None, ..NONE };
    let before = p.clone();
    let both = Intent::Trim { points: vec![(t[0], 10 * f, timeline::Side::Both), (t[1], 10 * f, timeline::Side::Out)], by: 2 * f, overwrite: false, asymmetric: None };
    let (_, applied) = edit(&mut p, both, &on).unwrap();
    assert_eq!(ends(&p, &t), vec![20 * f, 22 * f, 22 * f]);
    assert_eq!(p.track(t[0]).unwrap().item_at(11 * f).map(|i| i.start), Some(0), "V1's cut rolled to 12");
    p.apply_changes(&applied.undo).unwrap();
    assert_eq!(p, before);
}

#[test]
fn an_asymmetric_trim_moves_the_other_side_the_opposite_way() {
    let (mut p, t, f) = cut_of_two();
    let on = Options { rules: true, on_conflict: None, ..NONE };
    let before = p.clone();
    // The end before the cut on V1, the start after it on A1 and A2 (Avid's classic
    // split): told +2 frames for V1, A1 and A2 move -2, every track 2 frames longer.
    let points = vec![(t[0], 10 * f, timeline::Side::Out), (t[1], 10 * f, timeline::Side::In), (t[2], 10 * f, timeline::Side::In)];
    let asym = |by| Intent::Trim { points: points.clone(), by, overwrite: false, asymmetric: Some(timeline::Side::Out) };
    let (_, applied) = edit(&mut p, asym(2 * f), &on).unwrap();
    assert_eq!(ends(&p, &t), vec![22 * f; 3], "every track changes length alike");
    assert_eq!(p.track(t[0]).unwrap().item_at(11 * f).unwrap().source_in, p.track(t[0]).unwrap().item_at(0).unwrap().source_in, "V1's end before runs on to 12");
    assert_eq!(p.track(t[1]).unwrap().item_at(10 * f).unwrap().source_in, 98 * f, "A1's start after starts 2 frames earlier in its source, at the same place");
    p.apply_changes(&applied.undo).unwrap();
    assert_eq!(p, before);
    // The other way: V1's end before 2 frames shorter, A1 and A2 start 2 frames later.
    edit(&mut p, asym(-2 * f), &on).unwrap();
    assert_eq!(ends(&p, &t), vec![18 * f; 3]);
    assert_eq!(p.track(t[1]).unwrap().item_at(10 * f).unwrap().source_in, 102 * f);
    // Told for the start after instead, the signs swap: +2 is V1 two frames shorter.
    let mut q = before.clone();
    let swapped = Intent::Trim { points: points.iter().rev().cloned().collect(), by: 2 * f, overwrite: false, asymmetric: Some(timeline::Side::In) };
    edit(&mut q, swapped, &on).unwrap();
    assert_eq!(ends(&q, &t), vec![18 * f; 3]);
    // Without it, the same sides are refused while the rules are on.
    let mut r = before.clone();
    let plain = Intent::Trim { points, by: 2 * f, overwrite: false, asymmetric: None };
    assert!(edit(&mut r, plain, &on).is_err());
}

#[test]
fn trims_flag_linked_pieces_they_put_out_of_sync() {
    let (mut p, t, f) = cut_of_two();
    let link = |p: &mut Project, track: u64, at: i64| {
        let id = p.track(track).unwrap().item_at(at).unwrap().id;
        p.apply_changes(&[timeline::Change::SetProp { target: id, key: sync::LINK.into(), value: Some(Value::Int(7)) }]).unwrap();
        id
    };
    let v = link(&mut p, t[0], 12 * f);
    link(&mut p, t[1], 12 * f);
    let on = Options { rules: true, on_conflict: None, ..NONE };
    let (out, _) = edit(&mut p, Intent::SlipContent { items: vec![v], by: 2 * f }, &on).unwrap();
    assert!(out.warnings.iter().any(|w| w.starts_with("V1") && w.contains("out of sync")), "{:?}", out.warnings);
    assert_eq!(p.item(v).unwrap().1.props.get(sync::OUT_OF_SYNC), Some(&Value::Int(-2 * f)));
    let (out, _) = edit(&mut p, Intent::SlipContent { items: vec![v], by: -2 * f }, &on).unwrap();
    assert!(out.warnings.is_empty() && !p.item(v).unwrap().1.props.contains_key(sync::OUT_OF_SYNC), "back in sync, the flag goes");
}

fn starts(p: &Project, t: u64) -> Vec<(i64, i64)> {
    p.track(t).unwrap().items.iter().map(|i| (i.start, i.end())).collect()
}

fn move_(items: Vec<u64>, by: i64, mode: sync::MoveMode) -> Intent {
    Intent::Move { items, by, to_tracks: Default::default(), mode, copy: false }
}

#[test]
fn a_safe_move_stops_at_the_first_thing_in_its_way() {
    let (mut p, t, f) = three();
    let on = Options { rules: true, on_conflict: None, ..NONE };
    p.overwrite(t[0], 20 * f, clip(10 * f)).unwrap();
    let first = p.track(t[0]).unwrap().items[0].id;
    let before = p.clone();
    let (out, applied) = edit(&mut p, move_(vec![first], 15 * f, sync::MoveMode::Safe), &on).unwrap();
    assert_eq!(out.moved, Some(10 * f), "as far as the next clip, not over it");
    assert_eq!(starts(&p, t[0]), vec![(10 * f, 20 * f), (20 * f, 30 * f)]);
    assert_eq!(p.track(t[0]).unwrap().items[0].id, first, "the item keeps its id");
    p.apply_changes(&applied.undo).unwrap();
    assert_eq!(p, before);
    let (out, _) = edit(&mut p, move_(vec![first], -5 * f, sync::MoveMode::Safe), &on).unwrap();
    assert_eq!(out.moved, Some(0), "not before the start");
    assert_eq!(p, before);
}

#[test]
fn a_safe_move_to_another_track_lands_where_it_fits() {
    let (mut p, t, f) = three();
    let on = Options { rules: true, on_conflict: None, ..NONE };
    // A1 has 0-10; A2 gets 20-30 too, so A1's clip dropped on A2 at 15 backs off to 10.
    p.overwrite(t[2], 20 * f, clip(10 * f)).unwrap();
    p.lift(t[2], 0, 10 * f).unwrap();
    let a1 = p.track(t[1]).unwrap().items[0].id;
    let to = [(t[1], t[2])].into_iter().collect();
    let (out, _) = edit(&mut p, Intent::Move { items: vec![a1], by: 15 * f, to_tracks: to, mode: sync::MoveMode::Safe, copy: false }, &on).unwrap();
    assert_eq!(out.moved, Some(10 * f));
    assert_eq!(starts(&p, t[2]), vec![(10 * f, 20 * f), (20 * f, 30 * f)]);
    assert!(starts(&p, t[1]).is_empty());
    // Picture cannot go to a sound track.
    let v1 = p.track(t[0]).unwrap().items[0].id;
    let to = [(t[0], t[1])].into_iter().collect();
    assert!(edit(&mut p, Intent::Move { items: vec![v1], by: 0, to_tracks: to, mode: sync::MoveMode::Safe, copy: false }, &on).is_err());
}

#[test]
fn an_overwrite_move_replaces_what_is_there_and_changes_no_length() {
    let (mut p, t, f) = cut_of_two();
    let on = Options { rules: true, on_conflict: None, ..NONE };
    let first = p.track(t[0]).unwrap().items[0].id;
    edit(&mut p, move_(vec![first], 5 * f, sync::MoveMode::Overwrite), &on).unwrap();
    assert_eq!(starts(&p, t[0]), vec![(5 * f, 15 * f), (15 * f, 20 * f)]);
    assert_eq!(ends(&p, &t), vec![20 * f; 3]);
}

#[test]
fn an_insert_move_swaps_and_keeps_the_locked_tracks_in_step() {
    let (mut p, t, f) = cut_of_two();
    let on = Options { rules: true, on_conflict: None, ..NONE };
    let before = p.clone();
    let firsts: Vec<u64> = t.iter().map(|&id| p.track(id).unwrap().items[0].id).collect();
    let (_, applied) = edit(&mut p, move_(firsts.clone(), 10 * f, sync::MoveMode::Insert), &on).unwrap();
    for &id in &t {
        let items = &p.track(id).unwrap().items;
        assert_eq!((items[0].source_in, items[1].start), (100 * f, 10 * f), "the second clip first, the moved one after it");
    }
    assert_eq!(ends(&p, &t), vec![20 * f; 3]);
    p.apply_changes(&applied.undo).unwrap();
    assert_eq!(p, before);
    // V1's alone: A1 and A2 are locked and have media where V1's clip comes out.
    let err = edit(&mut p, move_(vec![firsts[0]], 10 * f, sync::MoveMode::Insert), &on).unwrap_err();
    assert!(matches!(err, timeline::Error::Refused(_)), "{err}");
    assert_eq!(p, before);
}

#[test]
fn an_overwrite_trim_changes_only_its_side() {
    let (mut p, t, f) = cut_of_two();
    let on = Options { rules: true, on_conflict: None, ..NONE };
    let over = |side, by| Intent::Trim { points: vec![(t[0], 10 * f, side)], by, overwrite: true, asymmetric: None };
    let spans = |p: &Project| p.track(t[0]).unwrap().items.iter().map(|i| (i.start / f, i.dur / f, i.source_in / f)).collect::<Vec<_>>();
    let before = p.clone();
    // The A side lengthened covers the head of what follows; nothing moves, A1 and A2
    // are left alone.
    edit(&mut p, over(timeline::Side::Out, 3 * f), &on).unwrap();
    assert_eq!(spans(&p), vec![(0, 13, 0), (13, 7, 103)]);
    assert_eq!(ends(&p, &t), vec![20 * f; 3]);
    // Shortened, it leaves filler.
    let mut p = before.clone();
    edit(&mut p, over(timeline::Side::Out, -3 * f), &on).unwrap();
    assert_eq!(spans(&p), vec![(0, 7, 0), (10, 10, 100)]);
    // The B side, later: filler before it; earlier: it covers the tail before it.
    let mut p = before.clone();
    edit(&mut p, over(timeline::Side::In, 2 * f), &on).unwrap();
    assert_eq!(spans(&p), vec![(0, 10, 0), (12, 8, 102)]);
    let mut p = before.clone();
    edit(&mut p, over(timeline::Side::In, -2 * f), &on).unwrap();
    assert_eq!(spans(&p), vec![(0, 8, 0), (8, 12, 98)]);
    // A side of filler has nothing to trim.
    let mut p = before.clone();
    edit(&mut p, over(timeline::Side::Out, -3 * f), &on).unwrap();
    let gap = Intent::Trim { points: vec![(t[0], 7 * f, timeline::Side::In)], by: f, overwrite: true, asymmetric: None };
    assert!(edit(&mut p, gap, &on).is_err());
}

#[test]
fn a_trim_made_as_far_as_it_goes_stops_at_the_limit() {
    let (mut p, t, f) = cut_of_two();
    let on = Options { rules: true, on_conflict: None, ..NONE };
    let before = p.clone();
    // A roll of 15 frames later would trim the 10-frame piece after it to nothing: it
    // goes 9 and says why.
    let roll = Intent::Trim { points: vec![(t[0], 10 * f, timeline::Side::Both)], by: 15 * f, overwrite: false, asymmetric: None };
    let (out, _) = sync::as_far_as_it_goes(&mut p, roll, f, |p, i| edit(p, i, &on)).unwrap();
    assert_eq!(out.moved, Some(9 * f));
    assert!(out.stopped.as_deref().is_some_and(|m| m.contains("nothing of it")), "{:?}", out.stopped);
    assert_eq!(p.track(t[0]).unwrap().items[0].dur, 19 * f);
    // All of it goes: as asked.
    let mut p = before.clone();
    let roll = Intent::Trim { points: vec![(t[0], 10 * f, timeline::Side::Both)], by: 2 * f, overwrite: false, asymmetric: None };
    let (out, _) = sync::as_far_as_it_goes(&mut p, roll, f, |p, i| edit(p, i, &on)).unwrap();
    assert_eq!((out.moved, out.stopped), (Some(2 * f), None));
    // Not a frame goes: refused, changing nothing.
    let mut p = before.clone();
    let ripple = Intent::Trim { points: vec![(t[0], 10 * f, timeline::Side::In)], by: 3 * f, overwrite: false, asymmetric: None };
    assert!(sync::as_far_as_it_goes(&mut p, ripple, f, |p, i| edit(p, i, &on)).is_err(), "A1 and A2 have media at the point");
    assert_eq!(p, before);
}

#[test]
fn a_copy_move_leaves_the_originals_and_links_its_copies_afresh() {
    let (mut p, t, f) = cut_of_two();
    let on = Options { rules: true, on_conflict: None, ..NONE };
    let firsts: Vec<u64> = t.iter().map(|&id| p.track(id).unwrap().items[0].id).collect();
    for &i in &firsts {
        p.apply_changes(&[timeline::Change::SetProp { target: i, key: sync::LINK.into(), value: Some(Value::Int(7)) }]).unwrap();
    }
    let before = p.clone();
    // By overwrite: copies over the second clips; the first ones stay.
    let copy = |mode| Intent::Move { items: firsts.clone(), by: 10 * f, to_tracks: Default::default(), mode, copy: true };
    let (_, applied) = edit(&mut p, copy(sync::MoveMode::Overwrite), &on).unwrap();
    for &id in &t {
        let items = &p.track(id).unwrap().items;
        assert_eq!(items.len(), 2);
        assert!(firsts.contains(&items[0].id), "the original stays");
        assert!(!firsts.contains(&items[1].id), "the copy is a new item");
        assert_eq!((items[1].start, items[1].source_in), (10 * f, 0), "the copy plays what the original does, 10 frames on");
    }
    let links: Vec<_> = t.iter().map(|&id| p.track(id).unwrap().items[1].props.get(sync::LINK).cloned()).collect();
    assert!(links[0].is_some() && links.iter().all(|l| l == &links[0]) && links[0] != Some(Value::Int(7)), "linked among themselves, afresh ({links:?})");
    assert_eq!(ends(&p, &t), vec![20 * f; 3]);
    p.apply_changes(&applied.undo).unwrap();
    assert_eq!(p, before);
    // By insert: room opens for the copies at 10, the locked tracks with them, nothing taken out.
    edit(&mut p, copy(sync::MoveMode::Insert), &on).unwrap();
    for &id in &t {
        let items = &p.track(id).unwrap().items;
        assert_eq!(items.iter().map(|i| (i.start / f, i.source_in / f)).collect::<Vec<_>>(), vec![(0, 0), (10, 0), (20, 100)]);
    }
}
