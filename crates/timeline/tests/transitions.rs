use timeline::time::frame_flicks;
use timeline::transition::{self, Align, Kind, Spec, TRANSITION, TRANSITION_OUT};
use timeline::{Change, Flicks, Id, Place, Project, Source, TrackKind};

struct T {
    p: Project,
    v1: Id,
    f: Flicks,
}

fn setup() -> T {
    let mut p = Project::new();
    let (seq, _) = p.add_sequence("cut 1", (24000, 1001)).unwrap();
    let (v1, _) = p.add_track(seq, TrackKind::Video, "V1").unwrap();
    T { p, v1, f: frame_flicks(24000, 1001).unwrap() }
}

fn clip(name: &str, frames: i64, f: Flicks) -> Place {
    Place { source: Source::Media { media: name.into(), channel: 0 }, source_in: 100 * f, dur: frames * f, slip: 0, props: Default::default() }
}

/// Two items cut together at frame 48, a dissolve on the cut.
fn cut_with_dissolve() -> (T, Id, Id, Spec) {
    let mut t = setup();
    let (a, _) = t.p.overwrite(t.v1, 0, clip("a", 48, t.f)).unwrap();
    let (b, _) = t.p.overwrite(t.v1, 48 * t.f, clip("b", 48, t.f)).unwrap();
    let spec = Spec { kind: Kind::Dissolve, frames: 24, align: Align::Centre, from: a, curve: Default::default() };
    t.p.apply_changes(&[Change::SetProp { target: b, key: TRANSITION.into(), value: Some(spec.to_value()) }]).unwrap();
    (t, a, b, spec)
}

/// The transitions on V1: (cut frame, spec).
fn cuts(t: &T) -> Vec<(i64, Spec)> {
    let tr = t.p.track(t.v1).unwrap();
    (0..tr.items.len()).filter_map(|i| transition::at_cut(tr, i).map(|s| (tr.items[i].start / t.f, s))).collect()
}

#[test]
fn splitting_the_incoming_item_keeps_the_transition_at_its_cut_only() {
    let (mut t, a, _, spec) = cut_with_dissolve();
    t.p.insert(t.v1, 60 * t.f, clip("c", 6, t.f)).unwrap();
    assert_eq!(cuts(&t), vec![(48, spec)], "the new cuts in b have no transition");
    assert_eq!(cuts(&t)[0].1.from, a);
}

#[test]
fn splitting_the_outgoing_item_keeps_the_transition_coming_from_its_right_half() {
    let (mut t, _, _, spec) = cut_with_dissolve();
    let applied = t.p.insert(t.v1, 30 * t.f, clip("c", 6, t.f)).unwrap().1;
    let found = cuts(&t);
    assert_eq!(found.len(), 1, "{found:?}");
    let (at, s) = found[0];
    assert_eq!(at, 54, "the cut moved with the insert");
    let tr = t.p.track(t.v1).unwrap();
    let before = tr.items.iter().find(|i| i.end() == at * t.f).unwrap();
    assert_eq!(s, Spec { from: before.id, ..spec }, "it comes from a's right half now");
    t.p.apply_changes(&applied.undo).unwrap();
    assert_eq!(cuts(&t), vec![(48, spec)], "undone: from a again");
}

#[test]
fn removing_the_outgoing_item_lets_the_transition_lapse() {
    let (mut t, _, _, _) = cut_with_dissolve();
    t.p.cut(t.v1, 0, 48 * t.f).unwrap();
    assert_eq!(t.p.track(t.v1).unwrap().items.len(), 1);
    assert_eq!(cuts(&t), vec![]);
    let (mut t, _, _, _) = cut_with_dissolve();
    t.p.overwrite(t.v1, 40 * t.f, clip("c", 8, t.f)).unwrap();
    assert_eq!(cuts(&t), vec![], "overwritten up to the cut: another item comes before b");
}

#[test]
fn a_fade_to_nothing_goes_with_the_right_half_and_back_when_joined() {
    let mut t = setup();
    let (a, _) = t.p.overwrite(t.v1, 0, clip("a", 48, t.f)).unwrap();
    let spec = Spec { kind: Kind::Dissolve, frames: 12, align: Align::End, from: 0, curve: Default::default() };
    t.p.apply_changes(&[Change::SetProp { target: a, key: TRANSITION_OUT.into(), value: Some(spec.to_value()) }]).unwrap();
    let ends = |t: &T| {
        let tr = t.p.track(t.v1).unwrap();
        (0..tr.items.len()).filter_map(|i| transition::at_end(tr, i).map(|s| (tr.items[i].end() / t.f, s))).collect::<Vec<_>>()
    };
    assert_eq!(ends(&t), vec![(48, spec)]);
    t.p.add_edit(&[t.v1], 20 * t.f).unwrap();
    assert_eq!(t.p.track(t.v1).unwrap().items.len(), 2);
    assert_eq!(ends(&t), vec![(48, spec)], "split: the fade out stays at the end, on the right half");
    assert!(!t.p.track(t.v1).unwrap().items[0].props.contains_key(TRANSITION_OUT), "and not on the left");
    t.p.join_edit(&[t.v1], 20 * t.f).unwrap();
    assert_eq!(t.p.track(t.v1).unwrap().items.len(), 1, "a split with a fade out joins back");
    assert_eq!(ends(&t), vec![(48, spec)]);
}
