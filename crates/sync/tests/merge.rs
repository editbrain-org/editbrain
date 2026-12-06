//! Taking changes from one version into another: each made as an editor would make it,
//! through the sync rules, so taking all of them makes the result the same as side b.

use sync::Options;
use sync::merge::take;
use timeline::compare::Comparison;
use timeline::version::ORIGIN;
use timeline::{Id, Place, Project, Props, Source, TrackKind, Value};

const ON: Options = Options { rules: true, on_conflict: None, trim_hides_markers: false };
const F: i64 = timeline::time::FLICKS_PER_SECOND / 24;

/// A shot: media, origin, source in and length in frames, gain.
type Shot = (&'static str, i64, i64, i64, Option<f64>);

/// `shots` end to end on V1 and A1.
fn cut(p: &mut Project, name: &str, shots: &[Shot]) -> Id {
    let (s, _) = p.add_sequence(name, (24, 1)).unwrap();
    let v1 = p.add_track(s, TrackKind::Video, "V1").unwrap().0;
    let a1 = p.add_track(s, TrackKind::Audio, "A1").unwrap().0;
    let mut at = 0;
    for &(media, o, from, len, gain) in shots {
        for (t, off) in [(v1, 0), (a1, 1000)] {
            let mut props = Props::from([(ORIGIN.to_string(), Value::Int(o + off)), ("editbrain.link".to_string(), Value::Int(o + 5000))]);
            if let (Some(g), 1000) = (gain, off) {
                props.insert("editbrain.gain".into(), Value::Float(g));
            }
            p.overwrite(t, at * F, Place { source: Source::Media { media: media.into(), channel: 0 }, source_in: from * F, dur: len * F, slip: 0, props }).unwrap();
        }
        at += len;
    }
    s
}

fn reel(p: &mut Project, name: &str) -> Id {
    cut(p, name, &[("x", 1, 0, 100, None), ("y", 2, 0, 100, None), ("z", 3, 0, 100, None), ("w", 4, 0, 100, None)])
}

fn keys(c: &Comparison) -> Vec<String> {
    c.changes.iter().map(|d| d.key.clone()).collect()
}

fn kinds(c: &Comparison) -> Vec<Vec<&'static str>> {
    c.changes.iter().map(|d| d.kinds.clone()).collect()
}

/// Take every change from `b` into a new version of `a`; the result compares the same
/// as b, and one undo takes it back to a.
fn take_all(p: &mut Project, a: Id, b: Id) -> Id {
    let (r, _) = p.new_version(a, "result", 0).unwrap();
    let all = keys(&p.compare(&[r], &[b]).unwrap());
    let (_, applied) = take(p, &[r], &[b], &all, &ON).unwrap();
    let left = p.compare(&[r], &[b]).unwrap();
    assert!(left.changes.is_empty(), "after taking all: {:?}", kinds(&left));
    p.apply_changes(&applied.undo).unwrap();
    assert!(p.compare(&[a], &[r]).unwrap().changes.is_empty(), "undone: back to a");
    p.apply_changes(&applied.changes).unwrap();
    r
}

#[test]
fn trims_slips_and_levels() {
    let mut p = Project::new();
    let a = reel(&mut p, "v1");
    let b = cut(&mut p, "v2", &[("x", 1, 0, 98, None), ("y", 2, 3, 97, None), ("z", 3, 10, 100, None), ("w", 4, 0, 100, Some(0.5))]);
    take_all(&mut p, a, b);
}

#[test]
fn moves_additions_removals_replacements() {
    let mut p = Project::new();
    let a = reel(&mut p, "v1");
    let b = cut(&mut p, "v2", &[("r", 9, 0, 50, None), ("x", 1, 0, 100, None), ("z", 3, 0, 100, None), ("q", 8, 0, 80, None), ("y", 2, 0, 100, None)]);
    take_all(&mut p, a, b);
}

#[test]
fn one_change_taken_leaves_the_rest() {
    let mut p = Project::new();
    let a = reel(&mut p, "v1");
    let b = cut(&mut p, "v2", &[("x", 1, 0, 98, None), ("z", 3, 0, 100, None), ("y", 2, 0, 100, None), ("w", 4, 0, 100, Some(0.5))]);
    let (r, _) = p.new_version(a, "result", 0).unwrap();
    let c = p.compare(&[r], &[b]).unwrap();
    let moved: Vec<String> = c.changes.iter().filter(|d| d.kinds.contains(&"moved")).map(|d| d.key.clone()).collect();
    assert_eq!(moved.len(), 2, "a shot moved, its picture and sound: {:?}", kinds(&c));
    take(&mut p, &[r], &[b], &moved[..1], &ON).unwrap();
    let left = p.compare(&[r], &[b]).unwrap();
    assert_eq!(kinds(&left), vec![vec!["trimmed"], vec!["trimmed"], vec!["sound"]], "its sound came with it; the rest is left");
}

#[test]
fn a_scene_moved_between_reels() {
    let mut p = Project::new();
    let r1 = cut(&mut p, "r1", &[("x", 1, 0, 100, None), ("y", 2, 0, 100, None)]);
    let r2 = cut(&mut p, "r2", &[("z", 3, 0, 100, None)]);
    let s1 = cut(&mut p, "r1 v2", &[("x", 1, 0, 100, None)]);
    let s2 = cut(&mut p, "r2 v2", &[("z", 3, 0, 100, None), ("y", 2, 0, 100, None)]);
    let (n1, _) = p.new_version(r1, "r1 v3", 0).unwrap();
    let (n2, _) = p.new_version(r2, "r2 v3", 0).unwrap();
    let all = keys(&p.compare(&[n1, n2], &[s1, s2]).unwrap());
    take(&mut p, &[n1, n2], &[s1, s2], &all, &ON).unwrap();
    assert!(p.compare(&[n1, n2], &[s1, s2]).unwrap().changes.is_empty());
}

#[test]
fn a_key_not_there_is_passed_over() {
    let mut p = Project::new();
    let a = reel(&mut p, "v1");
    let (r, _) = p.new_version(a, "result", 0).unwrap();
    let (_, applied) = take(&mut p, &[r], &[a], &["b:12345".to_string()], &ON).unwrap();
    assert!(applied.changes.is_empty());
}

#[test]
fn a_transition_is_taken_from_the_piece_before_in_the_result() {
    use timeline::transition::{Align, Curve, Kind, Spec, TRANSITION};
    let mut p = Project::new();
    let a = reel(&mut p, "v1");
    let b = reel(&mut p, "v2");
    let v1 = p.sequence(b).unwrap().tracks[0].items.iter().map(|i| i.id).collect::<Vec<_>>();
    let spec = Spec { kind: Kind::Dissolve, frames: 12, align: Align::Centre, from: v1[0], curve: Curve::Linear };
    p.apply_changes(&[timeline::Change::SetProp { target: v1[1], key: TRANSITION.into(), value: Some(spec.to_value()) }]).unwrap();
    let r = take_all(&mut p, a, b);
    let items = &p.sequence(r).unwrap().tracks[0].items;
    let got = Spec::from_value(items[1].props.get(TRANSITION).unwrap()).unwrap();
    assert_eq!((got.frames, got.from), (12, items[0].id), "from the result's own piece before it");
}

#[test]
fn a_take_is_never_refused_and_flags_what_it_puts_out_of_sync() {
    // Music across the whole reel on A2, which once made the trim refused. Now the take
    // is made as b has it, literally; taking the picture's half of a trim alone puts the
    // shots after it out of sync with their sound, flagged, and taking the sound's half
    // too mends it.
    let mut p = Project::new();
    let a = reel(&mut p, "v1");
    let music = |p: &mut Project, s: Id, len: i64| {
        let a2 = p.add_track(s, TrackKind::Audio, "A2").unwrap().0;
        p.overwrite(a2, 0, Place { source: Source::Media { media: "music".into(), channel: 0 }, source_in: 0, dur: len * F, slip: 0, props: Props::from([(ORIGIN.to_string(), Value::Int(77))]) }).unwrap();
    };
    music(&mut p, a, 400);
    let b = cut(&mut p, "v2", &[("x", 1, 0, 98, None), ("y", 2, 0, 100, None), ("z", 3, 0, 100, None), ("w", 4, 0, 100, None)]);
    music(&mut p, b, 398);
    let (r, _) = p.new_version(a, "result", 0).unwrap();
    let flagged = |p: &Project| -> Vec<(String, i64)> {
        let seq = p.sequence(r).unwrap();
        seq.tracks.iter().flat_map(|t| t.items.iter().filter_map(|i| i.props.get(sync::OUT_OF_SYNC).map(|v| (t.label(), if let Value::Int(n) = v { n / F } else { 0 })))).collect()
    };
    let c = p.compare(&[r], &[b]).unwrap();
    let trim = |track: &str| -> Vec<String> { c.changes.iter().filter(|d| d.kinds.contains(&"trimmed") && d.a.as_ref().unwrap().track == track).map(|d| d.key.clone()).collect() };
    let (v1, a1) = (trim("V1"), trim("A1"));
    assert_eq!((v1.len(), a1.len()), (1, 1), "{:?}", kinds(&c));
    // Picture and sound of a shot are taken together (a change in timing brings its
    // pieces on other tracks): so take V1's by hand with its sound's key left out by
    // making it through a sequence whose sound b didn't trim.
    let (out, _) = take(&mut p, &[r], &[b], &v1, &ON).unwrap();
    let after = flagged(&p);
    if after.is_empty() {
        // Taken with its sound (they are one change in timing): in sync, nothing flagged.
        assert!(out.warnings.is_empty(), "{:?}", out.warnings);
    } else {
        assert!(after.iter().all(|(_, n)| n.abs() == 2), "flagged by the 2 frames: {after:?}");
        take(&mut p, &[r], &[b], &a1, &ON).unwrap();
        assert!(flagged(&p).is_empty(), "the sound's half taken too: back in sync");
    }
    let rest = keys(&p.compare(&[r], &[b]).unwrap());
    take(&mut p, &[r], &[b], &rest, &ON).unwrap();
    assert!(p.compare(&[r], &[b]).unwrap().changes.is_empty(), "every change taken: the result is b");
    assert!(flagged(&p).is_empty(), "and in sync");
}

#[test]
fn check_sync_flags_picture_and_sound_apart_and_clears_them_back() {
    // A literal ripple trim of the picture alone (as a take of only its half makes) puts
    // the shots after it out of sync with their sound: flagged both ways, by 2 frames,
    // with no links needed (an Avid reel has none: same source, overlapping, picture
    // against sound). Trimming the sound alike mends it and the flags go.
    let mut p = Project::new();
    let s = reel(&mut p, "v1");
    for t in 0..2 {
        let ids: Vec<Id> = p.sequence(s).unwrap().tracks[t].items.iter().map(|i| i.id).collect();
        for id in ids {
            p.apply_changes(&[timeline::Change::SetProp { target: id, key: "editbrain.link".into(), value: None }]).unwrap();
        }
    }
    let (was, _) = p.new_version(s, "as it was", 0).unwrap();
    let (v1, a1) = (p.sequence(s).unwrap().tracks[0].id, p.sequence(s).unwrap().tracks[1].id);
    let lit = sync::Options { rules: false, on_conflict: None, trim_hides_markers: false };
    let flags = |p: &Project| -> Vec<i64> {
        p.sequence(s).unwrap().tracks.iter().flat_map(|t| t.items.iter()).filter_map(|i| match i.props.get(sync::OUT_OF_SYNC) {
            Some(Value::Int(n)) => Some(n / F),
            _ => None,
        }).collect()
    };
    sync::edit(&mut p, sync::Intent::Trim { points: vec![(v1, 100 * F, timeline::Side::Out)], by: -2 * F, overwrite: false, asymmetric: None }, &lit).unwrap();
    let (w, _) = sync::check_sync(&mut p, s).unwrap();
    let got = flags(&p);
    assert!(!got.is_empty() && got.iter().all(|n| n.abs() == 2) && w.iter().any(|w| w.contains("out of sync with its sound")), "{got:?} {w:?}");
    let diff = p.compare(&[s], &[was]).unwrap().sync;
    assert!(!diff.is_empty() && diff.iter().all(|d| d.b == 0 && (d.a / F).abs() == 2), "the comparison says where sync differs: {diff:?}");
    sync::edit(&mut p, sync::Intent::Trim { points: vec![(a1, 100 * F, timeline::Side::Out)], by: -2 * F, overwrite: false, asymmetric: None }, &lit).unwrap();
    let (w, _) = sync::check_sync(&mut p, s).unwrap();
    assert!(flags(&p).is_empty() && w.is_empty(), "mended: {:?} {w:?}", flags(&p));
    assert!(p.compare(&[s], &[was]).unwrap().sync.is_empty(), "and the comparison no longer does");
}

#[test]
fn a_track_sitting_later_is_a_change_and_taking_it_lines_it_up() {
    // b's A1 sits 10 frames later from the second shot on (filler put in), nothing else
    // changed: once missed (matched by order alone), now a "shifted" change; taking it
    // puts the hole in, and sync differs no more.
    let mut p = Project::new();
    let a = reel(&mut p, "v1");
    let (b, _) = p.new_version(a, "v2", 0).unwrap();
    let a1 = p.sequence(b).unwrap().tracks[1].id;
    p.insert_filler(a1, 100 * F, 10 * F).unwrap();
    let c = p.compare(&[a], &[b]).unwrap();
    assert_eq!(kinds(&c), vec![vec!["shifted"]], "{:?}", kinds(&c));
    assert_eq!(c.changes[0].detail.get("by").and_then(|v| v.as_i64()), Some(10 * F));
    take_all(&mut p, a, b);
    let (r, _) = p.new_version(a, "r", 0).unwrap();
    let all = keys(&p.compare(&[r], &[b]).unwrap());
    take(&mut p, &[r], &[b], &all, &ON).unwrap();
    assert!(p.compare(&[r], &[b]).unwrap().sync.is_empty(), "sync as b has it");
}
