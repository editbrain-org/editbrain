use std::collections::BTreeMap;

use timeline::time::{FLICKS_PER_SAMPLE, frame_flicks};
use timeline::{EditKind, Flicks, Id, Item, Precision, Project, Source, SourceEdit, TrackKind, Unpatched, Value};

struct T {
    p: Project,
    seq: Id,
    v: Vec<Id>,
    a: Vec<Id>,
    f: Flicks,
}

/// A sequence with V1, V2 and A1 to A3.
fn setup() -> T {
    let mut p = Project::new();
    let (seq, _) = p.add_sequence("cut 1", (24000, 1001)).unwrap();
    let v = ["V1", "V2"].map(|n| p.add_track(seq, TrackKind::Video, n).unwrap().0).to_vec();
    let a = ["A1", "A2", "A3"].map(|n| p.add_track(seq, TrackKind::Audio, n).unwrap().0).to_vec();
    T { p, seq, v, a, f: frame_flicks(24000, 1001).unwrap() }
}

fn edit(t: &T, kind: EditKind, tracks: &[&str], source_in: Flicks, dur: Flicks, at: Flicks) -> SourceEdit {
    SourceEdit {
        kind,
        sequence: t.seq,
        media: "lib#9".into(),
        clip: None,
        tracks: tracks.iter().map(|s| s.to_string()).collect(),
        source_in,
        dur,
        at,
        patch: BTreeMap::new(),
        precision: None,
        props: Default::default(),
        sound_props: Default::default(),
        unpatched: None,
        picture_grid: None,
        from_sequence: None,
    }
}

fn items(t: &T, track: Id) -> Vec<Item> {
    t.p.track(track).unwrap().items.clone()
}

fn channel(i: &Item) -> u32 {
    let Source::Media { channel, .. } = &i.source else { panic!() };
    *channel
}

#[test]
fn source_tracks_go_to_the_same_numbered_tracks_then_where_they_went_last() {
    let mut t = setup();
    let f = t.f;
    let (placed, _) = t.p.edit_source(&edit(&t, EditKind::Overwrite, &["V1", "A1", "A2"], 100 * f, 10 * f, 0)).unwrap();
    let to: Vec<Id> = placed.placed.iter().map(|p| p.track).collect();
    assert_eq!(to, vec![t.v[0], t.a[0], t.a[1]]);
    // Picture from the clip's picture, each sound track from its own channel.
    assert_eq!((channel(&items(&t, t.a[0])[0]), channel(&items(&t, t.a[1])[0])), (0, 1));

    // Patch A1 to A3 once; the next edit with no patch remembers it, and the rest.
    let mut e = edit(&t, EditKind::Overwrite, &["V1", "A1"], 200 * f, 5 * f, 20 * f);
    e.patch.insert("A1".into(), t.a[2]);
    e.patch.insert("V1".into(), t.v[1]);
    t.p.edit_source(&e).unwrap();
    let (placed, applied) = t.p.edit_source(&edit(&t, EditKind::Overwrite, &["V1", "A1", "A2"], 300 * f, 5 * f, 40 * f)).unwrap();
    let to: Vec<Id> = placed.placed.iter().map(|p| p.track).collect();
    assert_eq!(to, vec![t.v[1], t.a[2], t.a[1]]);

    // The patch is part of the edit: undo takes it back with the items.
    t.p.apply_changes(&applied.undo).unwrap();
    let Some(Value::Map(m)) = t.p.sequence(t.seq).unwrap().props.get("editbrain.patch") else { panic!() };
    assert_eq!(m.get("A1"), Some(&Value::Int(t.a[2] as i64)));
    assert_eq!(items(&t, t.a[1]).len(), 1);
}

#[test]
fn fine_audio_slips_the_sound_by_the_sub_frame_part_and_coarse_does_not() {
    let mut t = setup();
    let f = t.f;
    let source_in = 100 * f + 300 * FLICKS_PER_SAMPLE;
    let mut e = edit(&t, EditKind::Overwrite, &["V1", "A1", "A2"], source_in, 10 * f, 24 * f);
    e.precision = Some(Precision::Fine);
    t.p.edit_source(&e).unwrap();
    let (v, a1, a2) = (&items(&t, t.v[0])[0], &items(&t, t.a[0])[0], &items(&t, t.a[1])[0]);
    // Everything on whole frames, from the frame the in point falls in.
    for i in [v, a1, a2] {
        assert_eq!((i.start, i.dur, i.source_in), (24 * f, 10 * f, 100 * f));
    }
    assert_eq!((v.slip, a1.slip, a2.slip), (0, 300, 300));
    assert_eq!(a1.sound_at(a1.start), source_in);
    assert_eq!(v.source_at(v.start), 100 * f);
    // Every slip in the sequence can be listed.
    let slipped: Vec<Id> = t.p.slipped(t.seq).unwrap().iter().map(|i| i.id).collect();
    assert_eq!(slipped, vec![a1.id, a2.id]);

    // The project's default is coarse: the sound goes in on the frame with the picture.
    t.p.edit_source(&edit(&t, EditKind::Overwrite, &["V1", "A1"], source_in, 10 * f, 48 * f)).unwrap();
    assert_eq!(items(&t, t.a[0])[1].slip, 0);
    // Set it to fine and a plain edit is fine.
    t.p.apply_changes(&[timeline::Change::SetProp { target: t.p.id, key: "editbrain.audio_precision".into(), value: Some(Value::Text("fine".into())) }])
        .unwrap();
    t.p.edit_source(&edit(&t, EditKind::Overwrite, &["A1"], source_in, 10 * f, 72 * f)).unwrap();
    assert_eq!(items(&t, t.a[0])[2].slip, 300);
}

#[test]
fn a_slipped_item_keeps_its_slip_through_splits() {
    let mut t = setup();
    let f = t.f;
    let mut e = edit(&t, EditKind::Overwrite, &["A1"], 100 * f + 7 * FLICKS_PER_SAMPLE, 20 * f, 0);
    e.precision = Some(Precision::Fine);
    t.p.edit_source(&e).unwrap();
    t.p.lift(t.a[0], 5 * f, 8 * f).unwrap();
    let it = items(&t, t.a[0]);
    assert_eq!(it.len(), 2);
    assert!(it.iter().all(|i| i.slip == 7));
    // The right half still hears the right sound.
    assert_eq!(it[1].sound_at(8 * f), 108 * f + 7 * FLICKS_PER_SAMPLE);
    // Picture never slips, and nothing slips a frame or more.
    let bad = |track, slip| {
        t.p.clone()
            .apply_changes(&[timeline::Change::AddItem {
                track,
                item: Item { id: 999, start: 100 * f, dur: f, source: Source::Media { media: "x".into(), channel: 0 }, source_in: 0, slip, props: Default::default() },
            }])
            .is_err()
    };
    assert!(bad(t.v[0], 1));
    assert!(bad(t.a[0], 2002));
    assert!(!bad(t.a[0], 2001));
}

#[test]
fn an_insert_from_a_source_moves_only_its_patched_tracks() {
    let mut t = setup();
    let f = t.f;
    for &tr in t.v.iter().chain(&t.a) {
        let kind = if t.v.contains(&tr) { "V1" } else { "A1" };
        let mut e = edit(&t, EditKind::Overwrite, &[kind], 0, 10 * f, 0);
        e.patch.insert(kind.into(), tr);
        t.p.edit_source(&e).unwrap();
    }
    let mut e = edit(&t, EditKind::Insert, &["V1", "A1"], 50 * f, 4 * f, 5 * f);
    e.patch.insert("V1".into(), t.v[0]);
    e.patch.insert("A1".into(), t.a[0]);
    t.p.edit_source(&e).unwrap();
    let ends: Vec<Flicks> = t.v.iter().chain(&t.a).map(|&tr| t.p.track(tr).unwrap().end() / f).collect();
    // Keeping the other tracks in sync is for the sync models (step 5), not the edit.
    assert_eq!(ends, vec![14, 10, 14, 10, 10]);
}

#[test]
fn a_patch_remembered_to_a_track_since_removed_goes_back_to_the_same_numbered_track() {
    let mut t = setup();
    let f = t.f;
    let (v3, _) = t.p.add_track(t.seq, TrackKind::Video, "V3").unwrap();
    let mut e = edit(&t, EditKind::Overwrite, &["V1"], 0, 10 * f, 0);
    e.patch.insert("V1".into(), v3);
    t.p.edit_source(&e).unwrap();
    t.p.remove_track(t.seq, v3, false).unwrap();
    let (placed, _) = t.p.edit_source(&edit(&t, EditKind::Overwrite, &["V1"], 0, 10 * f, 20 * f)).unwrap();
    assert_eq!(placed.placed[0].track, t.v[0]);
    // Given in the edit, a track not there is still refused.
    let mut e = edit(&t, EditKind::Overwrite, &["V1"], 0, 10 * f, 0);
    e.patch.insert("V1".into(), v3);
    assert!(t.p.edit_source(&e).unwrap_err().to_string().contains("not in sequence"));
}

#[test]
fn a_patch_that_cannot_work_is_refused_and_changes_nothing() {
    let mut t = setup();
    let f = t.f;
    let before = t.p.clone();
    let mut e = edit(&t, EditKind::Overwrite, &["V1", "A1"], 0, 10 * f, 0);
    e.patch.insert("A1".into(), t.v[1]);
    assert!(t.p.edit_source(&e).unwrap_err().to_string().contains("not audio"));
    let mut e = edit(&t, EditKind::Overwrite, &["A1", "A2"], 0, 10 * f, 0);
    e.patch.insert("A2".into(), t.a[0]);
    assert!(t.p.edit_source(&e).unwrap_err().to_string().contains("both patched"));
    assert!(t.p.edit_source(&edit(&t, EditKind::Overwrite, &["A4"], 0, 10 * f, 0)).unwrap_err().to_string().contains("timeline track to go to"));
    assert!(t.p.edit_source(&edit(&t, EditKind::Overwrite, &["V1"], 0, 10 * f + 1, 0)).is_err());
    assert!(t.p.edit_source(&edit(&t, EditKind::Overwrite, &["B1"], 0, 10 * f, 0)).is_err());
    assert_eq!(t.p, before);
}

#[test]
fn a_source_track_with_nowhere_to_go_is_left_out_and_said_so_or_refused_if_set() {
    // A source with V1 A1 A2 into a sequence with only V1 and A1.
    let mut p = Project::new();
    let (seq, _) = p.add_sequence("cut 1", (24000, 1001)).unwrap();
    let (v1, _) = p.add_track(seq, TrackKind::Video, "V1").unwrap();
    let (a1, _) = p.add_track(seq, TrackKind::Audio, "A1").unwrap();
    let f = frame_flicks(24000, 1001).unwrap();
    let mut t = T { p, seq, v: vec![v1], a: vec![a1], f };
    let (done, _) = t.p.edit_source(&edit(&t, EditKind::Insert, &["V1", "A1", "A2"], 0, 10 * f, 0)).unwrap();
    let to: Vec<Id> = done.placed.iter().map(|p| p.track).collect();
    assert_eq!(to, vec![v1, a1]);
    assert_eq!(done.left_out.len(), 1);
    assert_eq!(done.left_out[0].source_track, "A2");
    assert!(done.left_out[0].reason.contains("no timeline track to go to"));

    // Set to refuse: the same edit changes nothing and says why.
    t.p.apply_changes(&[timeline::Change::SetProp { target: t.p.id, key: "editbrain.unpatched".into(), value: Some(Value::Text("refuse".into())) }])
        .unwrap();
    let before = t.p.clone();
    let err = t.p.edit_source(&edit(&t, EditKind::Insert, &["V1", "A1", "A2"], 0, 10 * f, 0)).unwrap_err();
    assert!(err.to_string().contains("A2 has no timeline track"));
    assert_eq!(t.p, before);
}

#[test]
fn a_cut_takes_the_annotations_on_what_it_cuts() {
    let mut t = setup();
    let f = t.f;
    t.p.edit_source(&edit(&t, EditKind::Overwrite, &["A1"], 0, 100 * f, 0)).unwrap();
    let a1 = t.a[0];
    let mut add = |start, dur| t.p.add_annotation(a1, "note", start * f, dur * f, Default::default()).unwrap().0;
    let (before, inside, across, over_end, after) = (add(5, 0), add(12, 0), add(8, 10), add(15, 10), add(40, 0));
    let before_all = t.p.clone();
    let applied = t.p.cut(a1, 10 * f, 20 * f).unwrap();
    let at = |id| t.p.annotations.get(&id).map(|n| (n.start / f, n.dur / f));
    assert_eq!(at(before), Some((5, 0)));
    assert_eq!(at(inside), None);
    assert_eq!(at(across), Some((8, 2)));
    assert_eq!(at(over_end), Some((10, 5)));
    assert_eq!(at(after), Some((30, 0)));
    t.p.apply_changes(&applied.undo).unwrap();
    assert_eq!(t.p, before_all);
}

#[test]
fn a_slip_moves_one_pieces_sound_by_under_a_frame_and_undoes() {
    let mut t = setup();
    let f = t.f;
    t.p.edit_source(&edit(&t, EditKind::Overwrite, &["V1", "A1"], 0, 10 * f, 0)).unwrap();
    let (v, a) = (items(&t, t.v[0])[0].id, items(&t, t.a[0])[0].id);
    let before = t.p.clone();
    let applied = t.p.slip(a, -700).unwrap();
    assert_eq!(items(&t, t.a[0])[0].slip, -700);
    assert!(t.p.slip(a, 2002).is_err());
    assert!(t.p.slip(v, 1).is_err());
    t.p.apply_changes(&applied.undo).unwrap();
    assert_eq!(t.p, before);
}

#[test]
fn unpatched_source_tracks_are_left_out_added_or_refused_as_set() {
    // The sequence has A1 to A3; the source's A4 has nowhere to go.
    let mut t = setup();
    let names: Vec<String> = ["V1", "A1", "A4"].map(String::from).to_vec();
    let plan = t.p.plan_patch(t.seq, &names, &BTreeMap::new(), None).unwrap();
    assert_eq!(plan.placed.len(), 2);
    assert_eq!(plan.left_out.iter().map(|l| l.source_track.as_str()).collect::<Vec<_>>(), ["A4"], "left out by default");
    let plan = t.p.plan_patch(t.seq, &names, &BTreeMap::new(), Some(Unpatched::Add)).unwrap();
    assert_eq!((plan.added.clone(), plan.left_out.len()), (vec!["A4".to_string()], 0), "or to be added");
    let f = t.f;
    let asked = t.p.edit_source(&SourceEdit { unpatched: Some(Unpatched::Ask), ..edit(&t, EditKind::Overwrite, &["V1", "A1", "A4"], 0, 10 * f, 0) });
    assert!(matches!(asked, Err(timeline::Error::Invalid(ref m)) if m.contains("A4")), "asked: refused, naming it");
    let before = t.p.clone();
    let (r, applied) = t.p.edit_source(&SourceEdit { unpatched: Some(Unpatched::Add), ..edit(&t, EditKind::Overwrite, &["V1", "A1", "A4"], 0, 10 * f, 0) }).unwrap();
    let audio: Vec<_> = t.p.sequence(t.seq).unwrap().tracks.iter().filter(|x| x.kind == TrackKind::Audio).map(|x| x.name.clone()).collect();
    assert_eq!(audio, ["A1", "A2", "A3", "A4"], "added: an A4 made");
    assert_eq!(r.placed.len(), 3);
    t.p.apply_changes(&applied.undo).unwrap();
    assert_eq!(t.p, before, "and undone with the edit");
    // Patched to nothing: left out, never added or asked about.
    let none = BTreeMap::from([("A4".to_string(), 0)]);
    let plan = t.p.plan_patch(t.seq, &names, &none, Some(Unpatched::Add)).unwrap();
    assert!(plan.added.is_empty() && plan.left_out.len() == 1, "patched to nothing: not added");
    let (r, _) = t.p.edit_source(&SourceEdit { patch: none.clone(), unpatched: Some(Unpatched::Ask), ..edit(&t, EditKind::Overwrite, &["V1", "A1", "A4"], 0, 10 * f, 0) }).unwrap();
    assert_eq!((r.placed.len(), r.left_out.len()), (2, 1), "nor asked about");
    let (r, _) = t.p.edit_source(&SourceEdit { patch: none, unpatched: Some(Unpatched::Add), ..edit(&t, EditKind::Overwrite, &["V1", "A1", "A4"], 0, 10 * f, 0) }).unwrap();
    assert_eq!((r.placed.len(), t.p.sequence(t.seq).unwrap().tracks.len()), (2, 5), "nor a track made for it");
}

/// A source sequence of its own: V1 with two items back to back (a dissolve between) and
/// A1 under the first, linked to it, at -6 dB.
fn source_sequence(t: &mut T) -> (Id, Id, Id) {
    let f = t.f;
    let (src, _) = t.p.add_sequence("selects", (24000, 1001)).unwrap();
    let v1 = t.p.add_track(src, TrackKind::Video, "V1").unwrap().0;
    let a1 = t.p.add_track(src, TrackKind::Audio, "A1").unwrap().0;
    let mut e = edit(t, EditKind::Overwrite, &["V1", "A1"], 1000 * f, 20 * f, 10 * f);
    e.sequence = src;
    e.props.insert("editbrain.gain".into(), Value::Float(0.5));
    t.p.edit_source(&e).unwrap();
    let mut e = edit(t, EditKind::Overwrite, &["V1"], 2000 * f, 20 * f, 30 * f);
    e.sequence = src;
    t.p.edit_source(&e).unwrap();
    let ids: Vec<Id> = t.p.track(v1).unwrap().items.iter().map(|i| i.id).collect();
    let spec = timeline::transition::Spec { kind: timeline::transition::Kind::Dissolve, frames: 4, align: timeline::transition::Align::Centre, from: ids[0], curve: Default::default() };
    t.p.apply_changes(&[timeline::Change::SetProp { target: ids[1], key: timeline::transition::TRANSITION.into(), value: Some(spec.to_value()) }]).unwrap();
    (src, v1, a1)
}

#[test]
fn a_range_of_a_sequence_cuts_in_as_its_own_pieces() {
    let mut t = setup();
    let f = t.f;
    let (src, sv1, sa1) = source_sequence(&mut t);
    let (orig_v, orig_a) = (items(&t, sv1), items(&t, sa1));
    // From 5 frames into the first item to 10 into the second: 15 + 10 frames.
    let mut e = edit(&t, EditKind::Overwrite, &["V1", "A1"], 15 * f, 25 * f, 100 * f);
    e.media = String::new();
    e.from_sequence = Some(src);
    let (r, applied) = t.p.edit_source(&e).unwrap();
    let v = items(&t, t.v[0]);
    assert_eq!(v.iter().map(|i| (i.start, i.dur, i.source_in)).collect::<Vec<_>>(), vec![(100 * f, 15 * f, 1005 * f), (115 * f, 10 * f, 2000 * f)]);
    assert_eq!(v.iter().map(|i| i.source.clone()).collect::<Vec<_>>(), orig_v.iter().map(|i| i.source.clone()).collect::<Vec<_>>(), "the same media, not the sequence");
    let a = items(&t, t.a[0]);
    assert_eq!(a.iter().map(|i| (i.start, i.dur, i.source_in)).collect::<Vec<_>>(), vec![(100 * f, 15 * f, 1005 * f)]);
    assert_eq!(a[0].props.get("editbrain.gain"), Some(&Value::Float(0.5)), "its level comes too");
    // Each keeps the origin of the piece it came from; the copies link afresh.
    let origin = |i: &Item| i.props.get(timeline::version::ORIGIN).cloned();
    assert_eq!(origin(&v[0]), Some(Value::Int(timeline::version::origin(&orig_v[0]) as i64)));
    assert_eq!(origin(&a[0]), Some(Value::Int(timeline::version::origin(&orig_a[0]) as i64)));
    let link = |i: &Item| i.props.get("editbrain.link").cloned();
    assert!(link(&v[0]).is_some() && link(&v[0]) == link(&a[0]) && link(&v[0]) != link(&orig_v[0]));
    // The dissolve between them comes along, from the copy of the first.
    let spec = v[1].props.get(timeline::transition::TRANSITION).and_then(timeline::transition::Spec::from_value).unwrap();
    assert_eq!(spec.from, v[0].id);
    assert_eq!(r.placed.len(), 2);
    // The source sequence is as it was; undo takes the cut back whole.
    assert_eq!(items(&t, sv1), orig_v);
    t.p.apply_changes(&applied.undo).unwrap();
    assert!(items(&t, t.v[0]).is_empty() && items(&t, t.a[0]).is_empty());
}

#[test]
fn a_sequence_cut_inserted_moves_what_follows_and_gaps_come_as_gaps() {
    let mut t = setup();
    let f = t.f;
    let (src, _, _) = source_sequence(&mut t);
    // What is already in the cut on V1, from 0 for 50 frames.
    t.p.edit_source(&edit(&t, EditKind::Overwrite, &["V1"], 0, 50 * f, 0)).unwrap();
    // From 5 frames before the first item: a 5-frame gap, then 10 frames of it.
    let mut e = edit(&t, EditKind::Insert, &["V1"], 5 * f, 15 * f, 20 * f);
    e.from_sequence = Some(src);
    t.p.edit_source(&e).unwrap();
    let v = items(&t, t.v[0]);
    assert_eq!(v.iter().map(|i| (i.start, i.dur)).collect::<Vec<_>>(), vec![(0, 20 * f), (25 * f, 10 * f), (35 * f, 30 * f)]);
    // The second item's dissolve did not come: its outgoing side was left behind.
    let mut e = edit(&t, EditKind::Overwrite, &["V1"], 35 * f, 5 * f, 200 * f);
    e.from_sequence = Some(src);
    t.p.edit_source(&e).unwrap();
    let last = items(&t, t.v[0]).into_iter().find(|i| i.start == 200 * f).unwrap();
    assert!(!last.props.contains_key(timeline::transition::TRANSITION));
}

#[test]
fn a_sequence_cut_is_refused_into_itself_and_across_rates() {
    let mut t = setup();
    let f = t.f;
    let (src, _, _) = source_sequence(&mut t);
    let mut e = edit(&t, EditKind::Overwrite, &["V1"], 0, 5 * f, 0);
    e.from_sequence = Some(t.seq);
    assert!(t.p.edit_source(&e).is_err());
    let (other, _) = t.p.add_sequence("25p", (25, 1)).unwrap();
    t.p.add_track(other, TrackKind::Video, "V1").unwrap();
    e.sequence = other;
    e.dur = 5 * frame_flicks(25, 1).unwrap();
    e.from_sequence = Some(src);
    assert!(t.p.edit_source(&e).is_err());
}

#[test]
fn a_cut_of_a_clip_starts_with_its_source_levels_and_earlier_cuts_keep_theirs() {
    use timeline::clip::{CLIP, SOURCE_LEVELS, TRACKS, tracks_value};
    let mut t = setup();
    let f = t.f;
    let tracks: Vec<timeline::ClipTrack> = ["V1", "A1", "A2"]
        .iter()
        .enumerate()
        .map(|(n, name)| timeline::ClipTrack { name: name.to_string(), media: "lib#9".into(), channel: n.saturating_sub(1) as u32, offset: 0, ..Default::default() })
        .collect();
    let (clip, _) = t.p.add_object(CLIP, [(TRACKS.to_string(), tracks_value(&tracks))].into()).unwrap();
    let mut e = edit(&t, EditKind::Overwrite, &["V1", "A1", "A2"], 0, 10 * f, 0);
    e.media = String::new();
    e.clip = Some(clip);
    t.p.edit_source(&e).unwrap();
    let levels = Value::Map(BTreeMap::from([("A1".to_string(), Value::Map(BTreeMap::from([("gain".to_string(), Value::Float(0.5)), ("pan".to_string(), Value::Float(-0.25))])))]));
    t.p.apply_changes(&[timeline::Change::SetProp { target: clip, key: SOURCE_LEVELS.into(), value: Some(levels) }]).unwrap();
    e.at = 20 * f;
    t.p.edit_source(&e).unwrap();
    let a1 = items(&t, t.a[0]);
    let a2 = items(&t, t.a[1]);
    assert_eq!((a1[0].props.get("editbrain.gain"), a1[0].props.get("editbrain.pan")), (None, None), "cut before: kept as it was");
    assert_eq!((a1[1].props.get("editbrain.gain"), a1[1].props.get("editbrain.pan")), (Some(&Value::Float(0.5)), Some(&Value::Float(-0.25))), "cut after: the clip's levels");
    assert_eq!(a2[1].props.get("editbrain.gain"), None, "A2 has none of its own");
    assert_eq!(items(&t, t.v[0])[1].props.get("editbrain.gain"), None, "nor the picture");
    // The edit's own props come first.
    e.at = 40 * f;
    e.props.insert("editbrain.gain".into(), Value::Float(2.0));
    t.p.edit_source(&e).unwrap();
    assert_eq!(items(&t, t.a[0])[2].props.get("editbrain.gain"), Some(&Value::Float(2.0)));
}
