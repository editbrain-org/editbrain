use timeline::time::{FLICKS_PER_SAMPLE, frame_flicks};
use timeline::{Applied, Flicks, Id, Place, Project, Source, TrackKind, Value};

struct T {
    p: Project,
    seq: Id,
    v1: Id,
    a1: Id,
    f: Flicks,
}

fn setup() -> T {
    let mut p = Project::new();
    let (seq, _) = p.add_sequence("cut 1", (24000, 1001)).unwrap();
    let (v1, _) = p.add_track(seq, TrackKind::Video, "V1").unwrap();
    let (a1, _) = p.add_track(seq, TrackKind::Audio, "A1").unwrap();
    T {
        p,
        seq,
        v1,
        a1,
        f: frame_flicks(24000, 1001).unwrap(),
    }
}

fn clip(name: &str, source_in: Flicks, dur: Flicks) -> Place {
    Place {
        source: Source::Media {
            media: name.into(),
            channel: 0,
        },
        source_in,
        dur,
        slip: 0,
        props: Default::default(),
    }
}

/// (start, dur, media, source_in) in frames, for every item on a track.
fn layout(t: &T, track: Id) -> Vec<(i64, i64, String, i64)> {
    t.p.track(track)
        .unwrap()
        .items
        .iter()
        .map(|i| {
            let Source::Media { media, .. } = &i.source else {
                panic!()
            };
            (i.start / t.f, i.dur / t.f, media.clone(), i.source_in / t.f)
        })
        .collect()
}

fn l(v: &[(i64, i64, &str, i64)]) -> Vec<(i64, i64, String, i64)> {
    v.iter()
        .map(|&(a, b, c, d)| (a, b, c.to_string(), d))
        .collect()
}

#[test]
fn the_four_edits() {
    let mut t = setup();
    let f = t.f;
    t.p.overwrite(t.v1, 0, clip("a", 100 * f, 10 * f)).unwrap();
    t.p.overwrite(t.v1, 10 * f, clip("b", 0, 10 * f)).unwrap();
    // Overwrite into the middle of a: a splits around it, b is untouched.
    t.p.overwrite(t.v1, 3 * f, clip("c", 50 * f, 2 * f))
        .unwrap();
    assert_eq!(
        layout(&t, t.v1),
        l(&[
            (0, 3, "a", 100),
            (3, 2, "c", 50),
            (5, 5, "a", 105),
            (10, 10, "b", 0)
        ])
    );
    // Insert into the middle of b: b splits and everything after moves on.
    t.p.insert(t.v1, 12 * f, clip("d", 0, 4 * f)).unwrap();
    assert_eq!(
        layout(&t, t.v1),
        l(&[
            (0, 3, "a", 100),
            (3, 2, "c", 50),
            (5, 5, "a", 105),
            (10, 2, "b", 0),
            (12, 4, "d", 0),
            (16, 8, "b", 2)
        ])
    );
    // Lift leaves a hole.
    t.p.lift(t.v1, 4 * f, 6 * f).unwrap();
    assert_eq!(
        layout(&t, t.v1),
        l(&[
            (0, 3, "a", 100),
            (3, 1, "c", 50),
            (6, 4, "a", 106),
            (10, 2, "b", 0),
            (12, 4, "d", 0),
            (16, 8, "b", 2)
        ])
    );
    // Cut closes it: everything after moves back.
    t.p.cut(t.v1, 11 * f, 14 * f).unwrap();
    assert_eq!(
        layout(&t, t.v1),
        l(&[
            (0, 3, "a", 100),
            (3, 1, "c", 50),
            (6, 4, "a", 106),
            (10, 1, "b", 0),
            (11, 2, "d", 2),
            (13, 8, "b", 2)
        ])
    );
    // Only the named track changed.
    assert!(t.p.track(t.a1).unwrap().items.is_empty());
    assert_eq!(t.p.track(t.v1).unwrap().end(), 21 * f);
}

#[test]
fn refused_edits_change_nothing() {
    let mut t = setup();
    let f = t.f;
    t.p.overwrite(t.v1, 0, clip("a", 0, 10 * f)).unwrap();
    let before = t.p.clone();
    // Off the frame grid on a video track.
    assert!(t.p.overwrite(t.v1, 3 * f + 1, clip("x", 0, f)).is_err());
    assert!(
        t.p.insert(t.v1, 0, clip("x", 0, f + FLICKS_PER_SAMPLE))
            .is_err()
    );
    assert!(t.p.cut(t.v1, 5 * f, 5 * f).is_err());
    assert_eq!(t.p, before);
    // Audio tracks take any whole sample.
    t.p.overwrite(
        t.a1,
        7 * FLICKS_PER_SAMPLE,
        clip("s", 0, 1001 * FLICKS_PER_SAMPLE),
    )
    .unwrap();
    assert!(
        t.p.overwrite(t.a1, 1, clip("s", 0, FLICKS_PER_SAMPLE))
            .is_err()
    );
}

#[test]
fn properties_relationships_and_annotations_are_data() {
    let mut t = setup();
    let f = t.f;
    let (item, _) = t.p.overwrite(t.v1, 0, clip("a", 0, 10 * f)).unwrap();
    let before = t.p.clone();
    let id = t.p.alloc();
    let mark = t.p.alloc();
    let applied =
        t.p.apply_changes(&[
            timeline::Change::SetProp {
                target: item,
                key: "editbrain.color".into(),
                value: Some(Value::from("red")),
            },
            timeline::Change::SetProp {
                target: t.v1,
                key: "myplugin.anything".into(),
                value: Some(Value::Int(7)),
            },
            timeline::Change::AddRelationship(timeline::Relationship {
                id,
                kind: "editbrain.sync_lock".into(),
                members: vec![t.v1, t.a1],
                props: Default::default(),
            }),
            timeline::Change::AddAnnotation(timeline::Annotation {
                id: mark,
                kind: "myplugin.spot".into(),
                target: t.v1,
                start: 15 * f,
                dur: 0,
                props: Default::default(),
            }),
        ])
        .unwrap();
    assert_eq!(
        t.p.props(item).unwrap()["editbrain.color"],
        Value::from("red")
    );
    // A track annotation moves with a cut on its track; the relationship is left alone.
    let cut = t.p.cut(t.v1, 2 * f, 4 * f).unwrap();
    assert_eq!(t.p.annotations[&mark].start, 13 * f);
    assert_eq!(t.p.relationships[&id].members, vec![t.v1, t.a1]);
    // Undoing both gets back exactly where we started.
    t.p.apply_changes(&cut.undo).unwrap();
    t.p.apply_changes(&applied.undo).unwrap();
    assert_eq!(t.p, before);
}

/// A small deterministic generator, so the test needs no dependency.
struct Rng(u64);
impl Rng {
    fn next(&mut self, n: i64) -> i64 {
        self.0 ^= self.0 << 13;
        self.0 ^= self.0 >> 7;
        self.0 ^= self.0 << 17;
        (self.0 % n as u64) as i64
    }
}

#[test]
fn thousands_of_edits_undo_and_redo_exactly() {
    let mut t = setup();
    let f = t.f;
    let mut rng = Rng(0x9e3779b97f4a7c15);
    let start = t.p.clone();
    let mut journal: Vec<Applied> = Vec::new();
    let mut states = vec![t.p.clone()];
    for n in 0..3000 {
        let track = if rng.next(2) == 0 { t.v1 } else { t.a1 };
        let step = if track == t.v1 {
            f
        } else {
            FLICKS_PER_SAMPLE * 401
        };
        let a = rng.next(400) * step;
        let len = (1 + rng.next(30)) * step;
        let r = match rng.next(4) {
            0 => {
                t.p.insert(track, a, clip(&format!("m{n}"), rng.next(1000) * step, len))
                    .map(|r| r.1)
            }
            1 => {
                t.p.overwrite(track, a, clip(&format!("m{n}"), rng.next(1000) * step, len))
                    .map(|r| r.1)
            }
            2 => t.p.lift(track, a, a + len),
            _ => t.p.cut(track, a, a + len),
        };
        let applied = r.unwrap();
        journal.push(applied);
        if n % 100 == 0 {
            states.push(t.p.clone());
        }
        // Items never overlap.
        for tr in &t.p.sequence(t.seq).unwrap().tracks {
            let mut end = 0;
            for i in tr.items.iter() {
                assert!(i.start >= end && i.dur > 0);
                end = i.end();
            }
        }
    }
    let end = t.p.clone();
    for a in journal.iter().rev() {
        t.p.apply_changes(&a.undo).unwrap();
    }
    assert_eq!(t.p, start);
    for a in &journal {
        t.p.apply_changes(&a.changes).unwrap();
    }
    assert_eq!(t.p, end);
    assert!(states.len() > 1);
}

#[test]
fn a_snapshot_restores_the_same_project() {
    let mut t = setup();
    let f = t.f;
    let mut rng = Rng(7);
    for n in 0..500 {
        let a = rng.next(200) * f;
        t.p.insert(t.v1, a, clip(&format!("m{n}"), 0, (1 + rng.next(9)) * f)).unwrap();
        if n % 3 == 0 {
            t.p.cut(t.v1, a, a + f).unwrap();
        }
    }
    t.p.apply_changes(&[timeline::Change::SetProp { target: t.p.id, key: "editbrain.name".into(), value: Some(Value::from("show")) }]).unwrap();
    let snap = t.p.snapshot();
    let json = serde_json::to_string(&snap).unwrap();
    let mut back = Project::restore(&serde_json::from_str(&json).unwrap()).unwrap();
    assert_eq!(back, t.p);
    // New ids carry on past every id used before.
    assert!(back.alloc() >= t.p.alloc());
}

#[test]
fn add_edit_splits_the_tracks_and_join_puts_it_back() {
    let mut t = setup();
    let f = t.f;
    t.p.overwrite(t.v1, 0, clip("a", 100 * f, 10 * f)).unwrap();
    t.p.overwrite(t.a1, 0, clip("s", 100 * f, 10 * f)).unwrap();
    let before = (layout(&t, t.v1), layout(&t, t.a1));
    t.p.add_edit(&[t.v1, t.a1], 4 * f).unwrap();
    assert_eq!(layout(&t, t.v1), l(&[(0, 4, "a", 100), (4, 6, "a", 104)]));
    assert_eq!(layout(&t, t.a1), l(&[(0, 4, "s", 100), (4, 6, "s", 104)]));
    let items = &t.p.track(t.v1).unwrap().items;
    assert!(timeline::edit::through(&items[0], &items[1]), "a through edit");
    // At a cut already there, or where there is nothing, it is refused.
    assert!(t.p.add_edit(&[t.v1], 4 * f).is_err());
    assert!(t.p.add_edit(&[t.v1], 30 * f).is_err());
    // A half changed is no longer a through edit: nothing to join on V1.
    let right = t.p.track(t.v1).unwrap().items[1].id;
    t.p.apply_changes(&[timeline::Change::SetProp { target: right, key: "editbrain.gain".into(), value: Some(Value::Float(0.5)) }]).unwrap();
    let items = &t.p.track(t.v1).unwrap().items;
    assert!(!timeline::edit::through(&items[0], &items[1]));
    assert!(t.p.join_edit(&[t.v1], 4 * f).is_err());
    t.p.apply_changes(&[timeline::Change::SetProp { target: right, key: "editbrain.gain".into(), value: None }]).unwrap();
    t.p.join_edit(&[t.v1, t.a1], 4 * f).unwrap();
    assert_eq!((layout(&t, t.v1), layout(&t, t.a1)), before);
    // Halves placed apart (each its own origin, as an Avid cut brought in has them)
    // join too, the left one's origin kept.
    t.p.add_edit(&[t.v1], 4 * f).unwrap();
    let items = t.p.track(t.v1).unwrap().items.clone();
    let left_origin = timeline::version::origin(&items[0]);
    t.p.apply_changes(&[timeline::Change::SetProp { target: items[1].id, key: timeline::version::ORIGIN.into(), value: Some(Value::Int(987_654)) }]).unwrap();
    let items = &t.p.track(t.v1).unwrap().items;
    assert!(timeline::edit::through(&items[0], &items[1]), "origins apart, still a through edit");
    t.p.join_edit(&[t.v1], 4 * f).unwrap();
    assert_eq!(layout(&t, t.v1), before.0);
    assert_eq!(timeline::version::origin(&t.p.track(t.v1).unwrap().items[0]), left_origin);
    // Two halves of different sources never join.
    t.p.overwrite(t.v1, 10 * f, clip("b", 110 * f, 5 * f)).unwrap();
    assert!(t.p.join_edit(&[t.v1], 10 * f).is_err());
}

#[test]
fn removing_a_track_takes_its_items_and_renumbers_the_rest() {
    let mut t = setup();
    let (v2, _) = t.p.add_track(t.seq, TrackKind::Video, "V2").unwrap();
    let (v3, _) = t.p.add_track(t.seq, TrackKind::Video, "V3").unwrap();
    let (named, _) = t.p.add_track(t.seq, TrackKind::Video, "Titles").unwrap();
    t.p.overwrite(v2, 0, clip("a", 0, 10 * t.f)).unwrap();
    t.p.add_annotation(v2, "marker", 2 * t.f, 0, Default::default()).unwrap();
    let before = t.p.clone();
    let a = t.p.remove_track(t.seq, v2, true).unwrap();
    let names: Vec<_> = t.p.sequence(t.seq).unwrap().tracks.iter().map(|x| x.name.clone()).collect();
    assert_eq!(names, ["V1", "A1", "V2", "Titles"], "V3 becomes V2; a name of the user's own stays");
    assert!(t.p.track(v2).is_err() && t.p.track(v3).unwrap().name == "V2" && t.p.track(named).is_ok());
    assert!(t.p.annotations.values().all(|n| n.target != v2), "its annotations go with it");
    t.p.apply_changes(&a.undo).unwrap();
    assert!(t.p == before, "undone, all is as it was");
}

#[test]
fn track_numbers_are_kept_apart_from_names() {
    let mut t = setup();
    let v = |t: &T, id| t.p.track(id).map(|x| (x.number, x.name.clone())).unwrap();
    let (v2, _) = t.p.add_track(t.seq, TrackKind::Video, "V2").unwrap();
    let (v3, _) = t.p.add_track(t.seq, TrackKind::Video, "").unwrap();
    assert_eq!(v(&t, v3), (3, "V3".into()), "no name: its label, the next number up");
    t.p.rename_track(t.seq, v3, "Titles").unwrap();
    assert_eq!(v(&t, v3), (3, "Titles".into()), "renamed, it keeps its number");
    // Kept: removing V2 leaves V1 and V3, a gap.
    let before = t.p.clone();
    let a = t.p.remove_track(t.seq, v2, false).unwrap();
    assert_eq!(v(&t, v3), (3, "Titles".into()), "numbers stay");
    assert!(t.p.add_track_numbered(t.seq, TrackKind::Video, "", 3, false).is_err(), "a number taken is refused");
    let (again, _) = t.p.add_track_numbered(t.seq, TrackKind::Video, "", 2, false).unwrap();
    let order: Vec<_> = t.p.sequence(t.seq).unwrap().tracks.iter().filter(|x| x.kind == TrackKind::Video).map(|x| x.number).collect();
    assert_eq!((v(&t, again), order), ((2, "V2".into()), vec![1, 2, 3]), "a free number fills the gap, in its place");
    let (v7, _) = t.p.add_track_numbered(t.seq, TrackKind::Video, "", 7, false).unwrap();
    assert_eq!(v(&t, v7).0, 7, "any free number");
    t.p = before;
    let _ = a;
    // Closed: a number taken makes room, one past the next is refused.
    let (mid, _) = t.p.add_track_numbered(t.seq, TrackKind::Video, "", 2, true).unwrap();
    assert_eq!((v(&t, mid), v(&t, v2), v(&t, v3)), ((2, "V2".into()), (3, "V3".into()), (4, "Titles".into())), "V2 moves up to V3, Titles to 4");
    assert!(t.p.add_track_numbered(t.seq, TrackKind::Video, "", 6, true).is_err());
    t.p.remove_track(t.seq, mid, true).unwrap();
    assert_eq!((v(&t, v2), v(&t, v3)), ((2, "V2".into()), (3, "Titles".into())), "and back down when one goes");
}

#[test]
fn a_source_track_goes_to_the_same_number() {
    let mut t = setup();
    let (v2, _) = t.p.add_track(t.seq, TrackKind::Video, "V2").unwrap();
    let (v3, _) = t.p.add_track(t.seq, TrackKind::Video, "V3").unwrap();
    t.p.remove_track(t.seq, v2, false).unwrap();
    let (p, _) = t.p.resolve_patch(t.seq, &["V3".into()], &Default::default(), timeline::Unpatched::LeaveOut, false).unwrap();
    assert_eq!(p.get("V3"), Some(&v3), "V3 goes to the track numbered 3, the second video track");
    let (p, left) = t.p.resolve_patch(t.seq, &["V2".into()], &Default::default(), timeline::Unpatched::LeaveOut, true).unwrap();
    assert!(p.is_empty() && left.len() == 1, "none numbered 2: left out");
}

#[test]
fn renaming_a_track() {
    let mut t = setup();
    let a = t.p.rename_track(t.seq, t.a1, " Dialogue ").unwrap();
    assert_eq!(t.p.track(t.a1).unwrap().name, "Dialogue");
    assert!(t.p.rename_track(t.seq, t.a1, "  ").is_err(), "not to nothing");
    t.p.apply_changes(&a.undo).unwrap();
    assert_eq!(t.p.track(t.a1).unwrap().name, "A1");
}

#[test]
fn a_project_saved_before_numbers_were_kept_reads_back_numbered() {
    use timeline::{Change, Track};
    let mut p = timeline::Project::new();
    let (seq, _) = p.add_sequence("s", (25, 1)).unwrap();
    // As an old journal has it: tracks with no number, and V3 renamed V2 when V2 went.
    let old = |id, name: &str| Change::AddTrack { sequence: seq, index: 0, track: Track::new(id, TrackKind::Video, name) };
    p.apply_changes(&[old(50, "V1"), old(51, "V2"), old(52, "V3")]).unwrap();
    let gone = p.track(51).unwrap().clone();
    let index = p.sequence(seq).unwrap().tracks.iter().position(|t| t.id == 51).unwrap();
    p.apply_changes(&[Change::RemoveTrack { sequence: seq, index, track: gone }, Change::RenameTrack { sequence: seq, track: 52, name: "V2".into() }]).unwrap();
    assert_eq!(p.track(52).unwrap().number, 3);
    p.settle_numbers();
    assert_eq!((p.track(50).unwrap().number, p.track(52).unwrap().number), (1, 2), "numbered as its name says");
}

#[test]
fn a_locked_track_says_so_for_every_edit_to_what_is_on_it() {
    let mut t = setup();
    let f = t.f;
    let a = t.p.overwrite(t.v1, 0, clip("a", 0, 10 * f)).unwrap();
    let item = t.p.track(t.v1).unwrap().items[0].id;
    let lock = timeline::Change::SetProp { target: t.v1, key: timeline::TRACK_LOCKED.into(), value: Some(Value::Bool(true)) };
    let locking = t.p.apply_changes(&[lock]).unwrap();
    assert_eq!(timeline::locked_by(&t.p, &locking.changes), None, "its own lock can always be set");
    // What an edit makes, as the guard sees it: refused on V1, not on A1.
    let cut = t.p.overwrite(t.v1, 20 * f, clip("b", 0, 5 * f)).unwrap();
    assert!(timeline::locked_by(&t.p, &cut.1.changes).is_some_and(|w| w.starts_with("V1 is locked")));
    let sound = t.p.overwrite(t.a1, 0, clip("s", 0, 5 * f)).unwrap();
    assert_eq!(timeline::locked_by(&t.p, &sound.1.changes), None);
    let gain = t.p.apply_changes(&[timeline::Change::SetProp { target: item, key: "editbrain.keys".into(), value: Some(Value::Bool(true)) }]).unwrap();
    assert!(timeline::locked_by(&t.p, &gain.changes).is_some(), "an item's own settings too");
    let level = t.p.apply_changes(&[timeline::Change::SetProp { target: t.v1, key: "editbrain.gain".into(), value: Some(Value::Float(0.5)) }]).unwrap();
    assert_eq!(timeline::locked_by(&t.p, &level.changes), None, "the track's own settings are not what is on it");
    let _ = (a, t.seq);
}

#[test]
fn a_tracks_keys_follow_inserts_and_ripple_deletes() {
    let mut t = setup();
    let f = t.f;
    t.p.overwrite(t.a1, 0, clip("s", 0, 100 * f)).unwrap();
    let level = |keys: &[(i64, f64)]| {
        let list: Vec<_> = keys.iter().map(|&(at, v)| serde_json::json!({"at": at, "v": v})).collect();
        serde_json::from_value::<Value>(serde_json::json!({ "level": list })).unwrap()
    };
    let set = timeline::Change::SetProp { target: t.a1, key: timeline::keys::KEYS.into(), value: Some(level(&[(10 * f, 1.0), (60 * f, 0.5), (70 * f, 1.0)])) };
    t.p.apply_changes(&[set]).unwrap();
    let ats = |p: &Project| -> Vec<i64> {
        timeline::keys::of(&p.track(t.a1).unwrap().props).get("level").map(|c| c.keys.iter().map(|k| k.at / f).collect()).unwrap_or_default()
    };
    // An insert at 30: the keys after it move later with the material, the one before stays.
    let before = t.p.clone();
    let (_, ins) = t.p.insert(t.a1, 30 * f, clip("x", 0, 5 * f)).unwrap();
    assert_eq!(ats(&t.p), vec![10, 65, 75]);
    t.p.apply_changes(&ins.undo).unwrap();
    assert_eq!(ats(&t.p), ats(&before), "undo puts them back");
    // A ripple delete of [55, 65): the key inside goes, the one after closes up.
    t.p.cut(t.a1, 55 * f, 65 * f).unwrap();
    assert_eq!(ats(&t.p), vec![10, 60]);
    // An overwrite moves nothing.
    t.p.overwrite(t.a1, 0, clip("y", 0, 5 * f)).unwrap();
    assert_eq!(ats(&t.p), vec![10, 60]);
    let _ = t.seq;
}
