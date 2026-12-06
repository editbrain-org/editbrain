use std::path::PathBuf;

use project::bring_back::{self, Away, CAME_BACK};
use project::Document;
use timeline::time::frame_flicks;
use timeline::{Change, Id, Object, Place, Relationship, Source, TrackKind, Value};

struct Tmp(PathBuf);
impl Tmp {
    fn new(name: &str) -> Tmp {
        let p = std::env::temp_dir().join(format!("editbrain-test-{}-{name}", std::process::id()));
        let _ = std::fs::remove_dir_all(&p);
        std::fs::create_dir_all(&p).unwrap();
        Tmp(p)
    }
}
impl Drop for Tmp {
    fn drop(&mut self) {
        let _ = std::fs::remove_dir_all(&self.0);
    }
}

fn place(media: &str, dur: i64) -> Place {
    Place { source: Source::Media { media: media.into(), channel: 0 }, source_in: 0, dur, slip: 0, props: Default::default() }
}

fn object(d: &mut Document, kind: &str, name: &str) -> Id {
    d.edit("object", |p| {
        let id = p.alloc();
        let props = [("editbrain.name".to_string(), Value::from(name))];
        let a = p.apply_changes(&[Change::AddObject(Object { id, kind: kind.into(), props: props.into_iter().collect() })])?;
        Ok((id, a))
    })
    .unwrap()
}

fn set(d: &mut Document, id: Id, key: &str, v: Value) {
    d.edit("set", |p| p.apply_changes(&[Change::SetProp { target: id, key: key.into(), value: Some(v) }])).unwrap();
}

fn put(d: &mut Document, bin: Id, ids: &[Id]) {
    set(d, bin, "editbrain.contents", Value::List(ids.iter().map(|i| Value::Int(*i as i64)).collect()));
}

fn held(d: &mut Document, bin: Id) -> Vec<Id> {
    d.ensure(&[bin], false).unwrap();
    timeline::units::contents_of(d.project().object(bin).unwrap())
}

fn name(d: &mut Document, id: Id) -> String {
    d.ensure(&[id], false).unwrap();
    d.project().name_of(id)
}

#[test]
fn what_was_done_away_comes_back_beside_what_is_at_home() {
    let t = Tmp::new("bring-back");
    let f = frame_flicks(24, 1).unwrap();
    let home_at = t.0.join("home").join("MyFilm.ebp");
    let travel_at = t.0.join("travel").join("MyFilm.ebp");
    std::fs::create_dir_all(home_at.parent().unwrap()).unwrap();
    std::fs::create_dir_all(travel_at.parent().unwrap()).unwrap();

    // Home: a bin of two clips and a cut.
    let mut home = Document::open(&home_at).unwrap();
    let a = object(&mut home, "editbrain.bin", "Dailies");
    let c1 = object(&mut home, "editbrain.clip", "one");
    let c2 = object(&mut home, "editbrain.clip", "two");
    let cut = home.edit("sequence", |p| p.add_sequence("cut", (24, 1))).unwrap();
    let v1 = home.edit("V1", |p| p.add_track(cut, TrackKind::Video, "V1")).unwrap();
    home.edit("place", |p| p.insert(v1, 0, place("lib#1", f * 24))).unwrap();
    put(&mut home, a, &[c1, c2, cut]);
    home.save().unwrap();

    // It leaves: the copy, and the project as it left kept beside it.
    home.copy_to(&travel_at).unwrap();
    let kept = bring_back::as_copied(&travel_at);
    std::fs::create_dir_all(kept.parent().unwrap()).unwrap();
    home.copy_to(&kept).unwrap();

    // Away.
    let mut away = Document::open(&travel_at).unwrap();
    away.load_all(&mut || {}).unwrap();
    away.set_setting(project::VERSION_UP, Some(serde_json::json!({"on": true, "originals": [cut.to_string()]}))).unwrap();
    away.edit("place", |p| p.insert(v1, 0, place("lib#2", f * 12))).unwrap();
    set(&mut away, c1, "editbrain.name", Value::from("one away"));
    let c3 = object(&mut away, "editbrain.clip", "three");
    let b = object(&mut away, "editbrain.bin", "Pickups");
    let c4 = object(&mut away, "editbrain.clip", "four");
    let fresh = away.edit("sequence", |p| p.add_sequence("new", (24, 1))).unwrap();
    let nv = away.edit("V1", |p| p.add_track(fresh, TrackKind::Video, "V1")).unwrap();
    away.edit("place", |p| p.insert(nv, 0, place("lib#3", f * 24))).unwrap();
    put(&mut away, a, &[c1, cut, c3]);
    put(&mut away, b, &[c4, c2, fresh]);
    away.save().unwrap();
    drop(away);

    // Home meanwhile.
    set(&mut home, c2, "editbrain.name", Value::from("two home"));
    let h1 = object(&mut home, "editbrain.clip", "home one");
    put(&mut home, a, &[c1, c2, cut, h1]);
    home.save().unwrap();
    drop(home);

    // Brought back into a project that has read only what it was asked for.
    let mut home = Document::open(&home_at).unwrap();
    let w = bring_back::read_whole(&travel_at).unwrap();
    assert_eq!(w.uid, home.uid(), "the copy is the same project");
    let base = bring_back::read_whole(&kept).unwrap();
    let a_way = Away::of(base.project, w.project);
    let mark = Value::from("then");
    let said = home.bring_back(&a_way, mark.clone(), false).unwrap();
    assert_eq!(said["nothing"], false);
    assert_eq!(said["versions"][0]["name"], "cut v2");
    assert_eq!(said["versions"][0]["of"], "cut");
    assert_eq!(said["sequences"], serde_json::json!(["new"]));
    assert_eq!(said["bins"], serde_json::json!(["Pickups"]));
    assert_eq!(said["clips"], 2);
    assert_eq!(said["changed"], 1);
    assert_eq!(said["moved"], 1);
    assert_eq!(home.sequence_units().len(), 1, "looking changes nothing");

    let before = home.head();
    home.bring_back(&a_way, mark.clone(), true).unwrap();
    assert_eq!(home.head(), before + 1, "one undo step");
    home.load_all(&mut || {}).unwrap();
    // The cut at home is as it was; its version is beside it.
    assert_eq!(home.project().sequence(cut).unwrap().tracks[0].items.len(), 1);
    let v2 = home.project().sequences.values().find(|s| s.name == "cut v2").expect("the version").clone();
    assert_eq!(v2.tracks[0].items.len(), 2);
    assert!(!v2.props.contains_key(project::TRAVEL_VERSION));
    assert_eq!(v2.props.get(CAME_BACK), Some(&mark));
    assert_eq!(timeline::version::family(&v2), cut);
    assert!(home.project().sequences.contains_key(&fresh));
    assert_eq!(home.project().sequence(fresh).unwrap().tracks[0].items.len(), 1);
    // Bins: what was put in comes in, what was moved moves, what home added stays.
    assert_eq!(held(&mut home, a), vec![c1, cut, v2.id, h1, c3]);
    assert_eq!(held(&mut home, b), vec![c4, c2, fresh]);
    assert_eq!(home.project().object(a).unwrap().props.get(CAME_BACK), Some(&mark));
    assert_eq!(home.project().object(b).unwrap().props.get(CAME_BACK), Some(&mark));
    // A name changed away is taken; one changed at home stays.
    assert_eq!(name(&mut home, c1), "one away");
    assert_eq!(name(&mut home, c2), "two home");

    // Brought again: nothing more.
    let again = home.bring_back(&a_way, mark.clone(), true).unwrap();
    assert_eq!(again["nothing"], true, "{again}");
    assert_eq!(home.head(), before + 1);

    // One undo takes it all back.
    home.undo().unwrap();
    assert_eq!(home.project().sequences.len(), 1);
    assert_eq!(name(&mut home, c1), "one");
    assert_eq!(held(&mut home, a), vec![c1, c2, cut, h1]);
    assert!(home.project().object(b).is_err());
    assert_eq!(home.bring_back(&a_way, mark, false).unwrap()["nothing"], false, "and it can be brought again");
}

fn travel(t: &Tmp, home: &mut Document) -> (PathBuf, PathBuf) {
    let travel_at = t.0.join("travel").join("MyFilm.ebp");
    std::fs::create_dir_all(travel_at.parent().unwrap()).unwrap();
    home.save().unwrap();
    home.copy_to(&travel_at).unwrap();
    let kept = bring_back::as_copied(&travel_at);
    std::fs::create_dir_all(kept.parent().unwrap()).unwrap();
    home.copy_to(&kept).unwrap();
    (travel_at, kept)
}

fn ids(v: &[Id]) -> Value {
    Value::List(v.iter().map(|i| Value::Int(*i as i64)).collect())
}

/// A multicam group's angles and a clip's sync are properties of the group and the clip;
/// a relationship is a record of its own. Changed away, each is as it was left away.
#[test]
fn sync_and_groups_changed_away_come_back() {
    let t = Tmp::new("bring-back-sync");
    let home_at = t.0.join("home").join("MyFilm.ebp");
    std::fs::create_dir_all(home_at.parent().unwrap()).unwrap();
    let mut home = Document::open(&home_at).unwrap();
    let bin = object(&mut home, "editbrain.bin", "Dailies");
    let (c1, c2, c3) = (object(&mut home, "editbrain.clip", "A cam"), object(&mut home, "editbrain.clip", "B cam"), object(&mut home, "editbrain.clip", "C cam"));
    let group = object(&mut home, "editbrain.clip", "Scene 4 group");
    set(&mut home, group, "editbrain.angles", ids(&[c1, c2]));
    set(&mut home, c1, "editbrain.sync", Value::Int(0));
    let (kept_as_it_is, changed_both, taken_home) = home
        .edit("relationships", |p| {
            let (r1, r2, r3) = (p.alloc(), p.alloc(), p.alloc());
            let rel = |id, members: &[Id]| Change::AddRelationship(Relationship { id, kind: "editbrain.synced".into(), members: members.to_vec(), props: Default::default() });
            let a = p.apply_changes(&[rel(r1, &[c1, c2]), rel(r2, &[c1, c3]), rel(r3, &[c2, c3])])?;
            Ok(((r1, r2, r3), a))
        })
        .unwrap();
    put(&mut home, bin, &[c1, c2, c3, group]);
    let (travel_at, kept) = travel(&t, &mut home);

    // Away: a third angle, the sync moved, a relationship given a member, one changed that
    // home changes too, one changed that home takes away, and one made.
    let mut away = Document::open(&travel_at).unwrap();
    away.load_all(&mut || {}).unwrap();
    set(&mut away, group, "editbrain.angles", ids(&[c1, c2, c3]));
    set(&mut away, c1, "editbrain.sync", Value::Int(48));
    let made = away
        .edit("relationships", |p| {
            let id = p.alloc();
            let mut changes = Vec::new();
            for (r, members) in [(kept_as_it_is, vec![c1, c2, c3]), (changed_both, vec![c3, c1]), (taken_home, vec![c3, c2])] {
                let was = p.relationships[&r].clone();
                changes.push(Change::RemoveRelationship(was.clone()));
                changes.push(Change::AddRelationship(Relationship { members, ..was }));
            }
            changes.push(Change::AddRelationship(Relationship { id, kind: "editbrain.synced".into(), members: vec![c2, c1], props: Default::default() }));
            let a = p.apply_changes(&changes)?;
            Ok((id, a))
        })
        .unwrap();
    away.save().unwrap();
    drop(away);

    // Home meanwhile.
    home.edit("relationships", |p| {
        let (both, gone) = (p.relationships[&changed_both].clone(), p.relationships[&taken_home].clone());
        p.apply_changes(&[Change::RemoveRelationship(both.clone()), Change::AddRelationship(Relationship { members: vec![c1], ..both }), Change::RemoveRelationship(gone)])
    })
    .unwrap();
    home.save().unwrap();
    drop(home);

    let mut home = Document::open(&home_at).unwrap();
    let a_way = Away::of(bring_back::read_whole(&kept).unwrap().project, bring_back::read_whole(&travel_at).unwrap().project);
    let mark = Value::from("then");
    let said = home.bring_back(&a_way, mark.clone(), false).unwrap();
    assert_eq!(said["changed"], 4, "the group, the clip and two relationships: {said}");
    assert_eq!(said["left"], 1, "{said}");
    assert_eq!(said["both"].as_array().map(Vec::len), Some(1), "{said}");
    home.bring_back(&a_way, mark.clone(), true).unwrap();
    home.load_all(&mut || {}).unwrap();
    let p = home.project();
    assert_eq!(p.object(group).unwrap().props.get("editbrain.angles"), Some(&ids(&[c1, c2, c3])));
    assert_eq!(p.object(c1).unwrap().props.get("editbrain.sync"), Some(&Value::Int(48)));
    assert_eq!(p.relationships[&kept_as_it_is].members, vec![c1, c2, c3]);
    assert_eq!(p.relationships[&changed_both].members, vec![c3, c1], "what was done away takes the place of home's");
    assert!(!p.relationships.contains_key(&taken_home), "one home took away stays away");
    assert_eq!(p.relationships[&made].members, vec![c2, c1]);

    // Brought again: nothing more, though home changes one back.
    home.edit("relationships", |p| {
        let was = p.relationships[&kept_as_it_is].clone();
        p.apply_changes(&[Change::RemoveRelationship(was.clone()), Change::AddRelationship(Relationship { members: vec![c1, c2], ..was })])
    })
    .unwrap();
    let again = home.bring_back(&a_way, mark, true).unwrap();
    assert_eq!(again["nothing"], true, "{again}");
    assert_eq!(home.project().relationships[&kept_as_it_is].members, vec![c1, c2]);
}

#[test]
fn the_original_is_kept_beside_its_version_away_and_stays_away() {
    let t = Tmp::new("bring-back-kept");
    let f = frame_flicks(24, 1).unwrap();
    let home_at = t.0.join("home").join("MyFilm.ebp");
    std::fs::create_dir_all(home_at.parent().unwrap()).unwrap();
    let mut home = Document::open(&home_at).unwrap();
    let bin = object(&mut home, "editbrain.bin", "Cuts");
    let c1 = object(&mut home, "editbrain.clip", "one");
    let cut = home.edit("sequence", |p| p.add_sequence("cut", (24, 1))).unwrap();
    let v1 = home.edit("V1", |p| p.add_track(cut, TrackKind::Video, "V1")).unwrap();
    home.edit("place", |p| p.insert(v1, 0, place("lib#1", f * 24))).unwrap();
    let other = home.edit("sequence", |p| p.add_sequence("other", (24, 1))).unwrap();
    let o1 = home.edit("V1", |p| p.add_track(other, TrackKind::Video, "V1")).unwrap();
    put(&mut home, bin, &[c1, cut, other]);
    home.save().unwrap();
    let (travel_at, kept_at) = travel(&t, &mut home);
    drop(home);

    // Away, with only the sequence read: its bin is read to list the kept original.
    let mut away = Document::open(&travel_at).unwrap();
    away.set_setting(project::VERSION_UP, Some(serde_json::json!({"on": true, "originals": [cut.to_string(), other.to_string()]}))).unwrap();
    away.ensure(&[cut, v1], true).unwrap();
    let before = away.project().sequences.len();
    away.edit("place", |p| p.insert(v1, 0, place("lib#2", f * 12))).unwrap();
    let kept = |d: &Document| d.project().sequences.values().filter(|s| s.props.contains_key(project::TRAVEL_ORIGINAL)).map(|s| s.id).collect::<Vec<_>>();
    let k = kept(&away);
    assert_eq!(k.len(), 1, "one original kept");
    let k = k[0];
    assert_eq!(away.project().sequences.len(), before + 1);
    assert_eq!(name(&mut away, k), "cut");
    assert_eq!(name(&mut away, cut), "cut v2");
    assert_eq!(away.project().sequence(k).unwrap().tracks[0].items.len(), 1, "as it was");
    assert_eq!(away.project().sequence(cut).unwrap().tracks[0].items.len(), 2);
    assert_eq!(held(&mut away, bin), vec![c1, cut, k, other], "listed after its version");
    // One step with the change: undone and made again whole.
    away.undo().unwrap();
    assert!(kept(&away).is_empty());
    assert_eq!(name(&mut away, cut), "cut");
    assert_eq!(held(&mut away, bin), vec![c1, cut, other]);
    away.redo().unwrap();
    assert_eq!(kept(&away), vec![k]);
    assert_eq!(held(&mut away, bin), vec![c1, cut, k, other]);
    // A second change keeps nothing more.
    away.edit("place", |p| p.insert(v1, 0, place("lib#3", f * 12))).unwrap();
    assert_eq!(kept(&away), vec![k]);
    // Another original, kept and then changed itself: no longer the one at home.
    away.ensure(&[other, o1], true).unwrap();
    away.edit("place", |p| p.insert(o1, 0, place("lib#4", f * 12))).unwrap();
    let k2 = kept(&away).into_iter().find(|x| *x != k).expect("the second kept");
    let kt = away.project().sequence(k2).unwrap().tracks[0].id;
    away.edit("place", |p| p.insert(kt, 0, place("lib#5", f * 6))).unwrap();
    assert_eq!(kept(&away), vec![k], "changed, it has lost its mark");
    away.save().unwrap();
    drop(away);

    // Reopened, it is all there.
    let mut away = Document::open(&travel_at).unwrap();
    away.load_all(&mut || {}).unwrap();
    assert_eq!(kept(&away), vec![k]);
    assert_eq!(held(&mut away, bin), vec![c1, cut, k, other, k2]);
    drop(away);

    // Home: the versions come, the changed kept one as a sequence made away, the kept
    // original not at all.
    let mut home = Document::open(&home_at).unwrap();
    let a = Away::of(bring_back::read_whole(&kept_at).unwrap().project, bring_back::read_whole(&travel_at).unwrap().project);
    let said = home.bring_back(&a, Value::from("then"), true).unwrap();
    assert_eq!(said["versions"].as_array().unwrap().len(), 2);
    assert_eq!(said["sequences"], serde_json::json!(["other"]));
    home.load_all(&mut || {}).unwrap();
    assert!(kept(&home).is_empty());
    assert!(!home.project().sequences.contains_key(&k));
    assert!(home.project().sequences.contains_key(&k2));
    assert!(!held(&mut home, bin).contains(&k));
    let names: Vec<String> = home.project().sequences.values().map(|s| s.name.clone()).collect();
    assert_eq!(names.iter().filter(|n| *n == "cut").count(), 1, "{names:?}");
}
