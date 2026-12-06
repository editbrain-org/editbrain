use std::path::PathBuf;
use std::time::Instant;

use project::Document;
use timeline::time::frame_flicks;
use timeline::{Id, Place, Source, TrackKind};

struct Tmp(PathBuf);
impl Tmp {
    fn new(name: &str) -> Tmp {
        let p = std::env::temp_dir().join(format!("editbrain-test-{}-{name}.ebproj", std::process::id()));
        let t = Tmp(p);
        t.clean();
        t
    }
    fn clean(&self) {
        for ext in ["", "-wal", "-shm"] {
            let _ = std::fs::remove_file(format!("{}{ext}", self.0.display()));
        }
        let _ = std::fs::remove_dir_all(project::store::folder(&self.0));
    }
}
impl Drop for Tmp {
    fn drop(&mut self) {
        self.clean();
    }
}


/// The document with every bin and sequence read, as a whole-project look reads it.
fn whole(mut d: Document) -> Document {
    d.load_all(&mut || {}).unwrap();
    d
}

fn clip(name: &str, dur: i64) -> Place {
    Place { source: Source::Media { media: name.into(), channel: 0 }, source_in: 0, dur, slip: 0, props: Default::default() }
}

/// A sequence with one video track; returns (track, frame).
fn setup(d: &mut Document) -> (Id, i64) {
    let seq = d.edit("new sequence", |p| p.add_sequence("cut", (24000, 1001))).unwrap();
    let v1 = d.edit("add V1", |p| p.add_track(seq, TrackKind::Video, "V1")).unwrap();
    (v1, frame_flicks(24000, 1001).unwrap())
}

#[test]
fn edits_survive_reopening_and_so_does_undo() {
    let tmp = Tmp::new("reopen");
    let (v1, f) = {
        let mut d = whole(Document::open(&tmp.0).unwrap());
        let (v1, f) = setup(&mut d);
        d.edit("a", |p| p.overwrite(v1, 0, clip("a", 10 * f))).unwrap();
        d.edit("b", |p| p.insert(v1, 5 * f, clip("b", 2 * f))).unwrap();
        (v1, f)
    };
    let mut d = whole(Document::open(&tmp.0).unwrap());
    assert_eq!(d.project().track(v1).unwrap().items.len(), 3);
    assert_eq!(d.undo_redo_labels().unwrap(), (Some("b".into()), None));
    assert_eq!(d.undo().unwrap(), "b");
    drop(d);
    let mut d = whole(Document::open(&tmp.0).unwrap());
    assert_eq!(d.project().track(v1).unwrap().items.len(), 1);
    assert_eq!(d.undo_redo_labels().unwrap(), (Some("a".into()), Some("b".into())));
    assert_eq!(d.redo().unwrap(), "b");
    assert_eq!(d.project().track(v1).unwrap().end(), 12 * f);
    // A new edit after an undo drops what redo would have brought back.
    d.undo().unwrap();
    d.edit("c", |p| p.cut(v1, 0, f)).unwrap();
    assert_eq!(d.undo_redo_labels().unwrap(), (Some("c".into()), None));
}

#[test]
fn a_transaction_is_one_undo_step() {
    let tmp = Tmp::new("txn");
    let mut d = whole(Document::open(&tmp.0).unwrap());
    let (v1, f) = setup(&mut d);
    let before = d.project().clone();
    d.begin("forty edits").unwrap();
    for n in 0..40 {
        d.edit("e", |p| p.insert(v1, 0, clip(&format!("m{n}"), f))).unwrap();
    }
    assert!(d.undo().is_err(), "no undo inside a transaction");
    d.commit().unwrap();
    assert_eq!(d.project().track(v1).unwrap().items.len(), 40);
    assert_eq!(d.undo().unwrap(), "forty edits");
    assert_eq!(*d.project(), before);
    // An aborted transaction leaves nothing behind.
    d.begin("never mind").unwrap();
    d.edit("e", |p| p.insert(v1, 0, clip("x", f))).unwrap();
    d.abort().unwrap();
    assert_eq!(*d.project(), before);
    assert_eq!(d.undo_redo_labels().unwrap().1.as_deref(), Some("forty edits"));
}

#[test]
fn versions_name_points_in_history_and_changes_stream() {
    let tmp = Tmp::new("versions");
    let mut d = whole(Document::open(&tmp.0).unwrap());
    let (v1, f) = setup(&mut d);
    d.edit("a", |p| p.overwrite(v1, 0, clip("a", 10 * f))).unwrap();
    d.mark_version("first cut").unwrap();
    let first = d.project().clone();
    let v = d.version();
    d.edit("b", |p| p.lift(v1, f, 2 * f)).unwrap();
    d.edit("c", |p| p.cut(v1, 5 * f, 6 * f)).unwrap();
    let ups = d.changes_since(v).unwrap();
    assert_eq!(ups.iter().map(|u| u.label.as_str()).collect::<Vec<_>>(), ["b", "c"]);
    let latest = d.project().clone();
    d.go_to_version("first cut").unwrap();
    assert_eq!(*d.project(), first);
    drop(d);
    let mut d = whole(Document::open(&tmp.0).unwrap());
    assert_eq!(d.versions().unwrap(), vec![("first cut".to_string(), 3)]);
    d.redo().unwrap();
    d.redo().unwrap();
    assert_eq!(*d.project(), latest);
}

#[test]
fn ten_thousand_edits_fast_undo_redo_and_reopen() {
    let tmp = Tmp::new("speed");
    let mut d = whole(Document::open(&tmp.0).unwrap());
    let (v1, f) = setup(&mut d);
    let n = 10_000;
    let t0 = Instant::now();
    for i in 0..n {
        let at = (i * 7 % 500) * f;
        match i % 4 {
            0 | 1 => d.edit("insert", |p| p.insert(v1, at, clip(&format!("m{i}"), (1 + i % 5) * f))).unwrap(),
            2 => d.edit("overwrite", |p| p.overwrite(v1, at, clip(&format!("m{i}"), 3 * f))).unwrap(),
            _ => d.edit("cut", |p| p.cut(v1, at, at + f).map(|a| (0, a))).unwrap(),
        };
    }
    let edit = t0.elapsed();
    let end = d.project().clone();
    let t0 = Instant::now();
    for _ in 0..n {
        d.undo().unwrap();
    }
    let undo = t0.elapsed();
    let t0 = Instant::now();
    for _ in 0..n {
        d.redo().unwrap();
    }
    let redo = t0.elapsed();
    assert_eq!(*d.project(), end);
    drop(d);
    let t0 = Instant::now();
    let d = whole(Document::open(&tmp.0).unwrap());
    let reopen = t0.elapsed();
    assert_eq!(*d.project(), end);
    let items = end.track(v1).unwrap().items.len();
    let per = |d: std::time::Duration| d.as_secs_f64() * 1e6 / n as f64;
    eprintln!(
        "{n} edits ({items} items at the end): {:.0} us an edit, undo {:.0} us, redo {:.0} us; reopen {:.0} ms; file {} KB",
        per(edit),
        per(undo),
        per(redo),
        reopen.as_secs_f64() * 1e3,
        std::fs::metadata(&tmp.0).map(|m| m.len() / 1024).unwrap_or(0)
    );
    assert!(per(edit) < 1000.0 && per(undo) < 1000.0 && per(redo) < 1000.0);
}

#[test]
fn a_preview_is_seen_only_in_the_working_copy_until_it_commits() {
    let tmp = Tmp::new("preview");
    let mut d = whole(Document::open(&tmp.0).unwrap());
    let (v1, f) = setup(&mut d);
    d.edit("a", |p| p.overwrite(v1, 0, clip("a", 10 * f))).unwrap();
    d.edit("b", |p| p.overwrite(v1, 10 * f, clip("b", 10 * f))).unwrap();
    let (version, committed) = (d.version(), d.project().clone());
    d.begin_preview("trim").unwrap();
    for _ in 0..3 {
        d.edit("trim", |p| p.trim(v1, d_point(p, v1), timeline::Side::Both, f)).unwrap();
    }
    assert_eq!(d.working().track(v1).unwrap().items[0].dur, 13 * f, "what plays has the trims");
    assert_eq!(d.project(), &committed, "the project as committed does not");
    assert_eq!(d.version(), version, "and nothing is published");
    assert_eq!(d.preview_state().unwrap().1.len(), 12);
    assert!(d.undo().is_err(), "undo waits for the preview to end");
    d.abort().unwrap();
    assert_eq!(d.working(), &committed, "dropped, it leaves nothing");
    assert_eq!(d.version(), version);
    d.begin_preview("trim").unwrap();
    d.edit("trim", |p| p.trim(v1, 10 * f, timeline::Side::Both, 2 * f)).unwrap();
    d.edit("trim", |p| p.trim(v1, 12 * f, timeline::Side::Both, 2 * f)).unwrap();
    d.commit().unwrap();
    assert_eq!(d.project().track(v1).unwrap().items[0].dur, 14 * f);
    assert_eq!(d.version(), version + 1, "committed as one step");
    assert_eq!(d.undo_redo_labels().unwrap().0.as_deref(), Some("trim"));
    d.undo().unwrap();
    assert_eq!(d.project(), &committed, "and undone as one");
    drop(d);
    let d = whole(Document::open(&tmp.0).unwrap());
    assert_eq!(d.project(), &committed);
}

#[test]
fn a_reopened_preview_drops_its_edits_and_stays_open() {
    let tmp = Tmp::new("reopened-preview");
    let mut d = whole(Document::open(&tmp.0).unwrap());
    let (v1, f) = setup(&mut d);
    d.edit("a", |p| p.overwrite(v1, 0, clip("a", 10 * f))).unwrap();
    d.edit("b", |p| p.overwrite(v1, 10 * f, clip("b", 10 * f))).unwrap();
    let (version, committed) = (d.version(), d.project().clone());
    d.begin_preview("move").unwrap();
    d.edit("trim", |p| p.trim(v1, d_point(p, v1), timeline::Side::Both, f)).unwrap();
    let steps = d.preview_steps();
    d.reopen_preview().unwrap();
    assert_eq!(d.working(), &committed, "its edits are gone");
    assert!(d.in_preview() && d.preview_state().unwrap().1.is_empty(), "and it is still open, empty");
    assert!(d.preview_steps() > steps, "a client drawing it reads it again");
    d.edit("trim", |p| p.trim(v1, d_point(p, v1), timeline::Side::Both, 2 * f)).unwrap();
    d.commit().unwrap();
    assert_eq!(d.project().track(v1).unwrap().items[0].dur, 12 * f, "only the edit after it is kept");
    assert_eq!(d.version(), version + 1);
    d.abort().unwrap_err();
    assert!(d.reopen_preview().is_err(), "with no preview open there is none to reopen");
}

/// The edit point between V1's first two items.
fn d_point(p: &timeline::Project, v1: Id) -> i64 {
    p.track(v1).unwrap().items[0].end()
}

fn bin(d: &mut Document, name: &str, contents: &[Id]) -> Id {
    d.edit("bin", |p| {
        let id = p.alloc();
        let props = [
            ("editbrain.name".to_string(), timeline::Value::from(name)),
            ("editbrain.contents".to_string(), timeline::Value::List(contents.iter().map(|&i| timeline::Value::Int(i as i64)).collect())),
        ];
        let a = p.apply_changes(&[timeline::Change::AddObject(timeline::Object { id, kind: "editbrain.bin".into(), props: props.into_iter().collect() })])?;
        Ok((id, a))
    })
    .unwrap()
}

fn a_clip(d: &mut Document, name: &str) -> Id {
    d.edit("clip", |p| {
        let id = p.alloc();
        let props = [("editbrain.name".to_string(), timeline::Value::from(name))];
        let a = p.apply_changes(&[timeline::Change::AddObject(timeline::Object { id, kind: "editbrain.clip".into(), props: props.into_iter().collect() })])?;
        Ok((id, a))
    })
    .unwrap()
}

fn files_in(project: &std::path::Path) -> Vec<String> {
    project::store::list(&project::store::folder(project)).iter().map(|p| p.file_name().unwrap().to_string_lossy().into_owned()).collect()
}

#[test]
fn bins_and_sequences_are_files_of_their_own() {
    let tmp = Tmp::new("files");
    let (end, seq) = {
        let mut d = whole(Document::open(&tmp.0).unwrap());
        let (v1, f) = setup(&mut d);
        d.edit("a", |p| p.overwrite(v1, 0, clip("a", 10 * f))).unwrap();
        let c = a_clip(&mut d, "A");
        let seq = d.project().track_sequence(v1).unwrap();
        bin(&mut d, "Dailies", &[c]);
        bin(&mut d, "Reels", &[seq]);
        d.flush().unwrap();
        (d.project().clone(), seq)
    };
    let names = files_in(&tmp.0);
    assert_eq!(names.len(), 3, "{names:?}");
    assert!(names.iter().any(|n| n.starts_with("Dailies_") && n.ends_with(".ebb")));
    assert!(names.iter().any(|n| n.starts_with("Reels_") && n.ends_with(".ebb")));
    assert!(names.iter().any(|n| n.starts_with("cut_") && n.ends_with(".ebs")));
    let d = whole(Document::open(&tmp.0).unwrap());
    assert_eq!(*d.project(), end);
    drop(d);
    // Removing the sequence removes its file.
    let mut d = whole(Document::open(&tmp.0).unwrap());
    let s = d.project().sequence(seq).unwrap().clone();
    d.edit("gone", |p| {
        let mut ch: Vec<timeline::Change> = Vec::new();
        for t in &s.tracks {
            ch.extend(t.items.iter().map(|i| timeline::Change::RemoveItem { track: t.id, item: i.clone() }));
        }
        for (index, t) in s.tracks.iter().enumerate().rev() {
            ch.push(timeline::Change::RemoveTrack { sequence: s.id, index, track: timeline::Track { items: vec![], ..t.clone() } });
        }
        ch.push(timeline::Change::RemoveSequence(timeline::Sequence { tracks: vec![], ..s.clone() }));
        p.apply_changes(&ch)
    })
    .unwrap();
    d.flush().unwrap();
    assert_eq!(files_in(&tmp.0).len(), 2);
}

#[test]
fn another_engine_follows_a_setting() {
    let tmp = Tmp::new("follow-setting");
    let mut a = Document::open_as(&tmp.0, "check-a").unwrap();
    let mut b = Document::open_as(&tmp.0, "check-b").unwrap();
    a.set_setting("owner", Some(serde_json::json!({"name": "Sam"}))).unwrap();
    a.flush().unwrap();
    assert!(b.setting("owner").is_none(), "not until it looks");
    // b's own writes from opening are in the file first: it does not look while any are
    // on their way (it would look again at the next follow).
    b.flush().unwrap();
    b.follow().unwrap();
    assert_eq!(b.setting("owner"), Some(&serde_json::json!({"name": "Sam"})), "b has the owner a named");
    b.set_setting("owner", None).unwrap();
    b.flush().unwrap();
    a.follow().unwrap();
    assert!(a.setting("owner").is_none(), "and a has it taken away by b");
}

#[test]
fn another_engine_follows_what_one_writes() {
    let tmp = Tmp::new("follow");
    let mut a = Document::open_as(&tmp.0, "check-a").unwrap();
    let mut b = Document::open_as(&tmp.0, "check-b").unwrap();
    let (v1, f) = setup(&mut a);
    let c = a_clip(&mut a, "A");
    let dailies = bin(&mut a, "Dailies", &[c]);
    a.edit("a", |p| p.overwrite(v1, 0, clip("a", 10 * f))).unwrap();
    a.flush().unwrap();
    let v = b.version();
    let got = b.follow().unwrap();
    assert!(!got.is_empty());
    b.load_all(&mut || {}).unwrap();
    assert_eq!(*b.project(), *a.project(), "b has all of a's");
    assert_eq!(b.changes_since(v).unwrap().len(), 1, "as one update");
    assert!(b.follow().unwrap().is_empty(), "and nothing more after");
    // b moves the clip to a bin of its own, while a makes another bin: both kept.
    let reels = bin(&mut b, "Reels", &[c]);
    b.edit("move", |p| p.apply_changes(&[timeline::Change::SetProp { target: dailies, key: "editbrain.contents".into(), value: Some(timeline::Value::List(vec![])) }])).unwrap();
    let music = bin(&mut a, "Music", &[]);
    a.flush().unwrap();
    b.flush().unwrap();
    a.follow().unwrap();
    b.follow().unwrap();
    // Each other's new bin is read when it is needed: here, all of them.
    a.load_all(&mut || {}).unwrap();
    b.load_all(&mut || {}).unwrap();
    for d in [&a, &b] {
        let p = d.project();
        assert!(p.objects.contains_key(&reels) && p.objects.contains_key(&music), "both new bins");
        assert_eq!(p.objects[&dailies].props.get("editbrain.contents"), Some(&timeline::Value::List(vec![])));
    }
    assert_eq!(*a.project(), *b.project());
    // Undo stays each one's own.
    assert_eq!(a.undo_redo_labels().unwrap().0.as_deref(), Some("bin"));
    assert_eq!(b.undo_redo_labels().unwrap().0.as_deref(), Some("move"));
}

#[test]
fn a_project_in_one_file_is_split_as_it_opens() {
    let tmp = Tmp::new("split");
    let (seq, clips) = {
        // A format 2 project: one journal entry making two bins, both holding clip 1, and a
        // clip and a sequence in no bin.
        let mut p = timeline::Project::new();
        let seq = p.add_sequence("Reel", (24, 1)).unwrap().0;
        let ids: Vec<Id> = (0..3).map(|_| p.alloc()).collect();
        let mut ch = Vec::new();
        for (n, &id) in ids.iter().enumerate() {
            ch.push(timeline::Change::AddObject(timeline::Object { id, kind: "editbrain.clip".into(), props: [("editbrain.name".to_string(), timeline::Value::from(format!("c{n}")))].into_iter().collect() }));
        }
        for (name, list) in [("One", vec![ids[0], ids[1]]), ("Two", vec![ids[0]])] {
            let id = p.alloc();
            let props = [("editbrain.name".to_string(), timeline::Value::from(name)), ("editbrain.contents".to_string(), timeline::Value::List(list.iter().map(|&i| timeline::Value::Int(i as i64)).collect()))];
            ch.push(timeline::Change::AddObject(timeline::Object { id, kind: "editbrain.bin".into(), props: props.into_iter().collect() }));
        }
        p.apply_changes(&ch).unwrap();
        let db = rusqlite::Connection::open(&tmp.0).unwrap();
        db.execute_batch(
            "CREATE TABLE meta (key TEXT PRIMARY KEY, value INTEGER NOT NULL);
             CREATE TABLE journal (n INTEGER PRIMARY KEY, label TEXT NOT NULL, changes TEXT NOT NULL, undo TEXT NOT NULL);
             CREATE TABLE snapshots (n INTEGER PRIMARY KEY, state TEXT NOT NULL);
             CREATE TABLE versions (name TEXT PRIMARY KEY, n INTEGER NOT NULL);
             CREATE TABLE view (target INTEGER NOT NULL, key TEXT NOT NULL, value TEXT NOT NULL, PRIMARY KEY (target, key));
             CREATE TABLE files (id INTEGER PRIMARY KEY, name TEXT NOT NULL, data BLOB NOT NULL);
             INSERT INTO meta VALUES ('schema', 2), ('head', 1), ('version', 1), ('uid', 42);
             INSERT INTO view VALUES (5, 'k', '7');",
        )
        .unwrap();
        db.execute("INSERT INTO journal VALUES (1, 'all', ?1, '[]')", [serde_json::to_string(&p.snapshot().changes).unwrap()]).unwrap();
        (seq, ids)
    };
    let d = whole(Document::open(&tmp.0).unwrap());
    let p = d.project();
    let bins: Vec<&timeline::Object> = p.objects.values().filter(|o| o.kind == "editbrain.bin").collect();
    let named = |n: &str| bins.iter().find(|b| b.props.get("editbrain.name") == Some(&timeline::Value::from(n))).copied().unwrap();
    let list = |b: &timeline::Object| timeline::units::contents_of(b);
    assert_eq!(list(named("One")), vec![clips[0], clips[1]]);
    let two = list(named("Two"));
    assert_eq!(two.len(), 1);
    assert_ne!(two[0], clips[0], "a clip in two bins is copied into the second");
    assert_eq!(p.objects[&two[0]].props.get("editbrain.name"), Some(&timeline::Value::from("c0")));
    assert_eq!(list(named("Unbinned")), vec![clips[2], seq], "and what was in no bin is in Unbinned");
    assert_eq!(d.view(Some(5)).get(&5).and_then(|m| m.get("k")), Some(&serde_json::json!(7)), "views kept");
    assert_eq!(d.undo_redo_labels().unwrap().0.as_deref(), Some("all"), "and the journal");
    assert_eq!(d.uid(), "42");
    let before = tmp.0.with_file_name(format!("{} (before bins).ebproj", tmp.0.file_stem().unwrap().to_string_lossy()));
    assert!(before.exists(), "the file as it was is kept");
    assert_eq!(files_in(&tmp.0).len(), 4, "three bins and the sequence");
    // The copy kept is a backup: never opened (and split) itself, only copied as a project of its own.
    let stem = tmp.0.file_stem().unwrap().to_string_lossy().into_owned();
    assert_eq!(project::backup_of(&before).as_deref(), Some(stem.as_str()), "marked a backup of the project");
    assert_eq!(project::backup_of(&tmp.0), None, "the project is not");
    assert!(Document::open(&before).is_err(), "a backup is never opened");
    let restored = tmp.0.with_file_name(format!("{stem} restored.ebproj"));
    project::restore_backup(&before, &restored).unwrap();
    assert_eq!(project::backup_of(&restored), None, "the copy is a project of its own");
    let r = whole(Document::open(&restored).unwrap());
    assert_eq!(r.project().objects.values().filter(|o| o.kind == "editbrain.bin").count(), 3, "split into its bins as the project was");
    assert_ne!(r.uid(), "42", "under an id of its own");
    assert!(!tmp.0.with_file_name(format!("{stem} restored (before bins).ebproj")).exists(), "keeping no backup of itself");
    drop(r);
    let _ = std::fs::remove_file(&restored);
    let _ = std::fs::remove_dir_all(project::store::folder(&restored));
    let _ = std::fs::remove_file(before);
    drop(d);
    assert_eq!(project::read_summary(&tmp.0).unwrap().unwrap()["bins"], 3);
}

#[test]
fn a_guard_refuses_edits_to_what_someone_else_holds() {
    use std::sync::{Arc, Mutex};
    use timeline::units::Unit;
    let tmp = Tmp::new("guard");
    let mut d = whole(Document::open(&tmp.0).unwrap());
    let c = a_clip(&mut d, "A");
    let dailies = bin(&mut d, "Dailies", &[c]);
    let reels = bin(&mut d, "Reels", &[]);
    let held: Arc<Mutex<Vec<Unit>>> = Arc::new(Mutex::new(vec![]));
    let asked: Arc<Mutex<Vec<Unit>>> = Arc::new(Mutex::new(vec![]));
    let (h, a) = (held.clone(), asked.clone());
    d.set_guard(Some(Box::new(move |_, _, units| {
        a.lock().unwrap().extend(units.iter().copied());
        match units.iter().find(|u| h.lock().unwrap().contains(u)) {
            Some(u) => Err(format!("{u:?} is Sam's")),
            None => Ok(()),
        }
    })));
    let before = d.project().clone();
    held.lock().unwrap().push(Unit::Bin(dailies));
    let name = |v: &str| Some(timeline::Value::from(v));
    let rename = |d: &mut Document| d.edit("rename", |p| p.apply_changes(&[timeline::Change::SetProp { target: c, key: "editbrain.name".into(), value: name("B") }]));
    assert!(matches!(rename(&mut d), Err(project::Error::Timeline(timeline::Error::Refused(_)))));
    assert_eq!(*d.project(), before, "a refused edit changes nothing");
    // Moving the clip out of the held bin needs it too; the other bin alone is fine.
    let to_reels = d.edit("move", |p| {
        p.apply_changes(&[
            timeline::Change::SetProp { target: dailies, key: "editbrain.contents".into(), value: Some(timeline::Value::List(vec![])) },
            timeline::Change::SetProp { target: reels, key: "editbrain.contents".into(), value: Some(timeline::Value::List(vec![timeline::Value::Int(c as i64)])) },
        ])
    });
    assert!(to_reels.is_err());
    asked.lock().unwrap().clear();
    d.edit("tag", |p| p.apply_changes(&[timeline::Change::SetProp { target: reels, key: "editbrain.colour".into(), value: name("red") }])).unwrap();
    assert_eq!(*asked.lock().unwrap(), vec![Unit::Project], "a bin's own name and color are the bins tree's");
    // Free, the rename goes; held again, its undo is refused, and redo after.
    held.lock().unwrap().clear();
    rename(&mut d).unwrap();
    held.lock().unwrap().push(Unit::Bin(dailies));
    // Held, the rename is skipped: the tag before it, in the bins tree, is undone.
    let said = d.undo().unwrap();
    assert!(said.starts_with("tag") && said.contains("skipping \"rename\"") && said.contains("Sam's"), "{said}");
    assert_eq!(d.project().objects[&c].props.get("editbrain.name"), name("B").as_ref());
    assert_eq!(d.project().objects[&reels].props.get("editbrain.colour"), None);
    held.lock().unwrap().clear();
    d.undo().unwrap();
    assert_eq!(d.project().objects[&c].props.get("editbrain.name"), name("A").as_ref());
    held.lock().unwrap().push(Unit::Bin(dailies));
    assert!(d.redo().unwrap_err().to_string().contains("can't redo rename"));
    // The index followed every step: the clip is still Dailies'.
    assert_eq!(d.unit_of(c), Some(Unit::Bin(dailies)));
}

/// A clip playing `media` as V1.
fn media_clip(d: &mut Document, name: &str, media: &str) -> Id {
    d.edit("clip", |p| {
        let id = p.alloc();
        let t = timeline::clip::ClipTrack { name: "V1".into(), media: media.into(), channel: 0, offset: 0, role: None, label: None };
        let props = [("editbrain.name".to_string(), timeline::Value::from(name)), (timeline::clip::TRACKS.to_string(), timeline::clip::tracks_value(&[t]))];
        let a = p.apply_changes(&[timeline::Change::AddObject(timeline::Object { id, kind: "editbrain.clip".into(), props: props.into_iter().collect() })])?;
        Ok((id, a))
    })
    .unwrap()
}

fn set(d: &mut Document, id: Id, key: &str, v: timeline::Value) {
    d.edit("set", |p| p.apply_changes(&[timeline::Change::SetProp { target: id, key: key.into(), value: Some(v) }])).unwrap();
}

fn plays(d: &Document, v1: Id) -> Vec<String> {
    d.project().track(v1).unwrap().items.iter().filter_map(|i| d.project().resolve(&i.source).ok().flatten()).map(|r| r.0).collect()
}

#[test]
fn a_project_opens_reading_only_its_tree_and_index() {
    let tmp = Tmp::new("lazy");
    let (v1, seq, a, b, dailies, music) = {
        let mut d = Document::open(&tmp.0).unwrap();
        let (v1, f) = setup(&mut d);
        let a = media_clip(&mut d, "A", "lib#1");
        let b = media_clip(&mut d, "B", "lib#2");
        let dailies = bin(&mut d, "Dailies", &[a]);
        let music = bin(&mut d, "Music", &[b]);
        d.edit("cut", |p| p.overwrite(v1, 0, Place { source: Source::Clip { clip: a, track: "V1".into() }, source_in: 0, dur: 10 * f, slip: 0, props: Default::default() })).unwrap();
        let seq = d.project().track_sequence(v1).unwrap();
        bin(&mut d, "Reels", &[seq]);
        d.flush().unwrap();
        (v1, seq, a, b, dailies, music)
    };
    let whole_summary = {
        let d = whole(Document::open(&tmp.0).unwrap());
        d.summary()
    };
    // Opened: the tree, nothing else.
    let mut d = Document::open(&tmp.0).unwrap();
    assert!(d.loaded().is_empty(), "nothing read but the tree: {:?}", d.loaded());
    assert!(d.project().objects.contains_key(&dailies) && !d.project().objects.contains_key(&a), "the bins are there, not their clips");
    assert_eq!(d.summary(), whole_summary, "the summary is the same, from the index");
    // The sequence read: it plays from its copies, its clip's bin unread.
    assert_eq!(d.ensure(&[seq], false).unwrap(), 1);
    assert_eq!(plays(&d, v1), vec!["lib#1".to_string()], "the sequence plays its clip, from its copy");
    assert!(!d.loaded().contains(&timeline::units::Unit::Bin(dailies)), "without reading Dailies");
    // A change to the copy is made in its bin, which is read for it, and the copy follows.
    set(&mut d, a, "editbrain.clip_gain", timeline::Value::Float(-6.0));
    assert!(d.loaded().contains(&timeline::units::Unit::Bin(dailies)), "Dailies read for the change");
    d.flush().unwrap();
    drop(d);
    let mut d = Document::open(&tmp.0).unwrap();
    d.ensure(&[seq], false).unwrap();
    assert_eq!(d.project().objects[&a].props.get("editbrain.clip_gain"), Some(&timeline::Value::Float(-6.0)), "the sequence's copy has it");
    // A clip changed while the sequence playing it isn't read: its file's copy follows.
    d.let_go_idle(std::time::Duration::ZERO, &[]).unwrap();
    assert!(d.loaded().is_empty(), "all let go: {:?}", d.loaded());
    assert!(!d.project().objects.contains_key(&a), "its clips out of memory");
    d.ensure(&[dailies], false).unwrap();
    set(&mut d, a, timeline::clip::TRACKS, timeline::clip::tracks_value(&[timeline::clip::ClipTrack { name: "V1".into(), media: "lib#9".into(), channel: 0, offset: 0, role: None, label: None }]));
    d.flush().unwrap();
    drop(d);
    let mut d = Document::open(&tmp.0).unwrap();
    d.ensure(&[seq], false).unwrap();
    assert_eq!(plays(&d, v1), vec!["lib#9".to_string()], "relinked in the unread sequence's copy");
    let media = d.summary()["media"].clone();
    assert!(media.get("lib#9").is_some() && media.get("lib#1").is_none(), "and its index row: {media}");
    // The clip deleted from its bin while the sequence isn't read: it still plays.
    d.let_go_idle(std::time::Duration::ZERO, &[]).unwrap();
    d.ensure(&[dailies], false).unwrap();
    let o = d.project().objects[&a].clone();
    d.edit("delete", |p| p.apply_changes(&[timeline::Change::SetProp { target: dailies, key: "editbrain.contents".into(), value: Some(timeline::Value::List(vec![])) }, timeline::Change::RemoveObject(o)])).unwrap();
    d.flush().unwrap();
    drop(d);
    let mut d = Document::open(&tmp.0).unwrap();
    d.ensure(&[seq], false).unwrap();
    assert_eq!(plays(&d, v1), vec!["lib#9".to_string()], "a deleted clip never takes a sequence offline");
    let _ = (b, music);
}

#[test]
#[cfg(unix)] // a folder made unreadable by its mode
fn a_folder_that_cannot_be_listed_is_no_news() {
    // Clips in a bin on a NAS came back "no object" (renamed, opened). A
    // listing that fails once must never be taken for every bin's file gone.
    use std::os::unix::fs::PermissionsExt;
    let tmp = Tmp::new("unlisted");
    let (a, dailies) = {
        let mut d = Document::open(&tmp.0).unwrap();
        let a = media_clip(&mut d, "A", "lib#1");
        let dailies = bin(&mut d, "Dailies", &[a]);
        d.flush().unwrap();
        (a, dailies)
    };
    let mut d = Document::open(&tmp.0).unwrap();
    d.ensure(&[a], true).unwrap();
    assert!(d.project().objects.contains_key(&a));
    d.flush().unwrap(); // follow waits while writes are on their way
    let folder = project::store::folder(&tmp.0);
    std::fs::set_permissions(&folder, std::fs::Permissions::from_mode(0o000)).unwrap();
    let r = d.follow();
    std::fs::set_permissions(&folder, std::fs::Permissions::from_mode(0o755)).unwrap();
    r.unwrap();
    assert!(d.project().objects.contains_key(&a), "the clip still held while the folder couldn't be listed");
    assert!(d.loaded().contains(&timeline::units::Unit::Bin(dailies)), "and its bin still read");
    d.follow().unwrap();
    set(&mut d, a, "editbrain.name", timeline::Value::Text("A renamed".into()));
    assert_eq!(d.project().objects[&a].props.get("editbrain.name"), Some(&timeline::Value::Text("A renamed".into())), "renamed once it lists again");
    // Let go and asked for again: read back from its file.
    d.let_go_idle(std::time::Duration::ZERO, &[]).unwrap();
    d.ensure(&[a], false).unwrap();
    assert!(d.project().objects.contains_key(&a), "read back after being let go");
}

#[test]
fn a_bin_read_before_its_file_is_written_is_read_again_when_it_is() {
    let tmp = Tmp::new("late-file");
    let (a, dailies) = {
        let mut d = Document::open(&tmp.0).unwrap();
        let a = media_clip(&mut d, "A", "lib#1");
        let dailies = bin(&mut d, "Dailies", &[a]);
        d.flush().unwrap();
        (a, dailies)
    };
    // Its file not there yet, as when another engine has written the tree and index but
    // not yet the bin: read, it holds nothing.
    let file = files_in(&tmp.0).into_iter().find(|f| f.ends_with(".ebb")).expect("the bin's file");
    let path = project::store::folder(&tmp.0).join(&file);
    let kept = path.with_extension("kept");
    std::fs::rename(&path, &kept).unwrap();
    let mut d = Document::open(&tmp.0).unwrap();
    d.ensure(&[dailies], false).unwrap();
    assert!(!d.loaded().contains(&timeline::units::Unit::Bin(dailies)), "not counted as read: it is read again when asked");
    // The file arrives: asked for again, the bin has its clip.
    std::fs::rename(&kept, &path).unwrap();
    for _ in 0..20 {
        d.follow().unwrap();
        d.ensure(&[dailies], false).unwrap();
        if d.project().objects.contains_key(&a) {
            break;
        }
        std::thread::sleep(std::time::Duration::from_millis(50));
    }
    assert!(d.project().objects.contains_key(&a), "the clip followed in once the bin's file is there");
    assert_eq!(timeline::units::contents_of(&d.project().objects[&dailies]), vec![a]);
}

#[test]
fn undo_skips_a_step_someone_else_holds_and_redo_brings_back_the_one_it_took() {
    use std::sync::{Arc, Mutex};
    use timeline::units::Unit;
    let tmp = Tmp::new("skip");
    let name = |v: &str| Some(timeline::Value::from(v));
    let (a, b, dailies) = {
        let mut d = whole(Document::open(&tmp.0).unwrap());
        let a = a_clip(&mut d, "a");
        let b = a_clip(&mut d, "b");
        let dailies = bin(&mut d, "Dailies", &[a]);
        bin(&mut d, "Reels", &[b]);
        let held: Arc<Mutex<Vec<Unit>>> = Arc::new(Mutex::new(vec![]));
        let h = held.clone();
        d.set_guard(Some(Box::new(move |_, _, units| match units.iter().find(|u| h.lock().unwrap().contains(u)) {
            Some(_) => Err("Dailies is Sam's".into()),
            None => Ok(()),
        })));
        let rename = |d: &mut Document, id, to: &str, label: &str| {
            d.edit(label, |p| p.apply_changes(&[timeline::Change::SetProp { target: id, key: "editbrain.name".into(), value: name(to) }])).unwrap()
        };
        rename(&mut d, b, "b2", "reel rename");
        rename(&mut d, a, "a2", "dailies rename");
        held.lock().unwrap().push(Unit::Bin(dailies));
        let said = d.undo().unwrap();
        assert!(said.starts_with("reel rename") && said.contains("skipping \"dailies rename\": Dailies is Sam's"), "{said}");
        assert_eq!(d.project().objects[&b].props.get("editbrain.name"), name("b").as_ref());
        assert_eq!(d.project().objects[&a].props.get("editbrain.name"), name("a2").as_ref(), "the held step stays");
        assert_eq!(d.undo_redo_labels().unwrap(), (Some("dailies rename".into()), Some("reel rename".into())));
        d.redo().unwrap();
        assert_eq!(d.project().objects[&b].props.get("editbrain.name"), name("b2").as_ref());
        // Free again: reel again and dailies last; Dailies held, undo takes reel again
        // from under dailies last.
        held.lock().unwrap().clear();
        d.undo().unwrap();
        rename(&mut d, b, "b3", "reel again");
        rename(&mut d, a, "a4", "dailies last");
        held.lock().unwrap().push(Unit::Bin(dailies));
        let said = d.undo().unwrap();
        assert!(said.starts_with("reel again"), "{said}");
        assert_eq!(d.project().objects[&b].props.get("editbrain.name"), name("b").as_ref());
        // A step touching both bins (b moved into Dailies) under the held one: every step
        // before it touches Dailies or Reels, which that step does, so none can go.
        held.lock().unwrap().clear();
        let reels = d.project().objects.values().find(|o| o.props.get("editbrain.name") == name("Reels").as_ref()).unwrap().id;
        d.edit("move b", |p| {
            p.apply_changes(&[
                timeline::Change::SetProp { target: reels, key: "editbrain.contents".into(), value: Some(timeline::Value::List(vec![])) },
                timeline::Change::SetProp { target: dailies, key: "editbrain.contents".into(), value: Some(timeline::Value::List(vec![timeline::Value::Int(a as i64), timeline::Value::Int(b as i64)])) },
            ])
        })
        .unwrap();
        rename(&mut d, a, "a5", "dailies after");
        held.lock().unwrap().push(Unit::Bin(dailies));
        let e = d.undo().unwrap_err().to_string();
        assert!(e.contains("can't undo dailies after") && e.contains("Sam's"), "{e}");
        assert_eq!(d.project().objects[&a].props.get("editbrain.name"), name("a5").as_ref());
        d.flush().unwrap();
        (a, b, dailies)
    };
    // Reopened, the history is in the order undo left: undo takes dailies after, then
    // the move, then dailies last.
    let mut d = whole(Document::open(&tmp.0).unwrap());
    let _ = dailies;
    assert_eq!(d.project().objects[&a].props.get("editbrain.name"), name("a5").as_ref());
    for _ in 0..3 {
        d.undo().unwrap();
    }
    assert_eq!(d.project().objects[&a].props.get("editbrain.name"), name("a2").as_ref());
    assert_eq!(d.project().objects[&b].props.get("editbrain.name"), name("b").as_ref(), "reel again stayed undone, as redo");
    d.undo().unwrap();
    assert_eq!(d.project().objects[&a].props.get("editbrain.name"), name("a").as_ref());
}

#[test]
fn undo_never_skips_past_a_named_version() {
    use timeline::units::Unit;
    let tmp = Tmp::new("skipver");
    let name = |v: &str| Some(timeline::Value::from(v));
    let mut d = whole(Document::open(&tmp.0).unwrap());
    let a = a_clip(&mut d, "a");
    let b = a_clip(&mut d, "b");
    let dailies = bin(&mut d, "Dailies", &[a]);
    bin(&mut d, "Reels", &[b]);
    d.edit("reel", |p| p.apply_changes(&[timeline::Change::SetProp { target: b, key: "editbrain.name".into(), value: name("b2") }])).unwrap();
    d.mark_version("cut 1").unwrap();
    d.edit("dailies", |p| p.apply_changes(&[timeline::Change::SetProp { target: a, key: "editbrain.name".into(), value: name("a2") }])).unwrap();
    d.set_guard(Some(Box::new(move |_, _, units| if units.contains(&Unit::Bin(dailies)) { Err("Dailies is Sam's".into()) } else { Ok(()) })));
    assert!(d.undo().is_err(), "the reel step is under the version");
    assert_eq!(d.project().objects[&b].props.get("editbrain.name"), name("b2").as_ref());
}

#[test]
fn undo_never_skips_to_making_what_a_held_step_refers_to() {
    use timeline::units::Unit;
    let tmp = Tmp::new("skipref");
    let mut d = whole(Document::open(&tmp.0).unwrap());
    let reel = d.edit("new sequence", |p| p.add_sequence("Reel 1", (24, 1))).unwrap();
    let dailies = bin(&mut d, "Dailies", &[reel]);
    d.set_guard(Some(Box::new(move |_, _, units| if units.contains(&Unit::Bin(dailies)) { Err("Dailies is Sam's".into()) } else { Ok(()) })));
    // Making the sequence is in a file of its own, but the held bin lists it.
    let e = d.undo().unwrap_err().to_string();
    assert!(e.contains("Sam's"), "{e}");
    assert!(d.project().sequences.contains_key(&reel));
}

#[test]
fn after_a_skip_and_redo_undo_still_never_skips_to_what_a_held_step_refers_to() {
    use timeline::units::Unit;
    let tmp = Tmp::new("skipref2");
    let mut d = whole(Document::open(&tmp.0).unwrap());
    let reel = d.edit("new sequence", |p| p.add_sequence("Reel 1", (24, 1))).unwrap();
    d.edit("new track", |p| p.add_track(reel, TrackKind::Video, "V9")).unwrap();
    let dailies = bin(&mut d, "Dailies", &[reel]);
    d.set_guard(Some(Box::new(move |_, _, units| if units.contains(&Unit::Bin(dailies)) { Err("Dailies is Sam's".into()) } else { Ok(()) })));
    assert!(d.undo().unwrap().starts_with("new track"));
    d.redo().unwrap();
    assert!(d.undo().unwrap().starts_with("new track"));
    let e = d.undo().map_err(|e| e.to_string());
    assert!(e.is_err(), "{e:?}");
    assert!(d.project().sequences.contains_key(&reel));
}

#[test]
fn a_bin_let_go_answers_from_its_index_row_with_what_was_added_here() {
    // A shot added to Generated, the bin then let go, answered "no object"
    // and was missing from Generated when bins were listed: the index here never had it.
    let tmp = Tmp::new("let-go-row");
    let (a, generated) = {
        let mut d = Document::open(&tmp.0).unwrap();
        let a = media_clip(&mut d, "A", "lib#1");
        let generated = bin(&mut d, "Generated", &[a]);
        d.flush().unwrap();
        (a, generated)
    };
    let mut d = Document::open(&tmp.0).unwrap();
    d.ensure(&[generated], true).unwrap();
    let b = media_clip(&mut d, "B", "lib#2");
    set(&mut d, generated, "editbrain.contents", timeline::Value::List(vec![timeline::Value::Int(a as i64), timeline::Value::Int(b as i64)]));
    d.flush().unwrap();
    d.let_go_idle(std::time::Duration::ZERO, &[]).unwrap();
    assert!(d.loaded().is_empty(), "let go: {:?}", d.loaded());
    assert_eq!(d.unread_contents(generated), Some(&[a, b][..]), "listed from the index with the shot added here");
    d.ensure(&[b], false).unwrap();
    assert!(d.project().objects.contains_key(&b), "the shot found, its bin read for it");
}

#[test]
fn a_bin_changed_and_let_go_before_it_is_written_keeps_the_change() {
    // A clip put in a bin and the bin let go of at once, both still on their way to the
    // writer: the bin's file was written from what was in memory at the end (nothing:
    // "changed without being read; its file is left as it is"), and the clip was gone
    // when the bin was read again. Many times over: the two must reach the writer together.
    for round in 0..40 {
        let tmp = Tmp::new(&format!("let-go-unwritten-{round}"));
        let (a, generated) = {
            let mut d = Document::open(&tmp.0).unwrap();
            let a = media_clip(&mut d, "A", "lib#1");
            let generated = bin(&mut d, "Generated", &[a]);
            d.flush().unwrap();
            (a, generated)
        };
        let mut d = Document::open(&tmp.0).unwrap();
        d.ensure(&[generated], true).unwrap();
        d.flush().unwrap();
        let b = media_clip(&mut d, "B", "lib#2");
        set(&mut d, generated, "editbrain.contents", timeline::Value::List(vec![timeline::Value::Int(a as i64), timeline::Value::Int(b as i64)]));
        d.let_go_idle(std::time::Duration::ZERO, &[]).unwrap();
        d.flush().unwrap();
        drop(d);
        let mut d = Document::open(&tmp.0).unwrap();
        d.ensure(&[generated], false).unwrap();
        assert!(d.project().objects.contains_key(&b), "round {round}: the clip put in the bin is in its file");
        assert_eq!(d.unread_contents(generated).map(<[_]>::to_vec).or_else(|| Some(timeline::units::contents_of(&d.project().objects[&generated]))), Some(vec![a, b]), "round {round}: and the bin lists it");
    }
}

#[test]
fn a_bin_whose_file_holds_more_than_its_index_row_is_read_before_it_is_answered_from() {
    // Just after the engine restarted, the project file's index row for
    // Generated lacked a shot its file held (written by an engine stopped between the
    // two). Nothing is answered from that row until the bin is read, and reading it puts
    // the row right.
    let tmp = Tmp::new("stale-row");
    let (a, generated) = {
        let mut d = Document::open(&tmp.0).unwrap();
        let a = media_clip(&mut d, "A", "lib#1");
        let generated = bin(&mut d, "Generated", &[a]);
        d.flush().unwrap();
        (a, generated)
    };
    let kept = tmp.0.with_extension("kept");
    std::fs::copy(&tmp.0, &kept).unwrap();
    let b = {
        let mut d = Document::open(&tmp.0).unwrap();
        d.ensure(&[generated], true).unwrap();
        let b = media_clip(&mut d, "B", "lib#2");
        set(&mut d, generated, "editbrain.contents", timeline::Value::List(vec![timeline::Value::Int(a as i64), timeline::Value::Int(b as i64)]));
        d.flush().unwrap();
        b
    };
    // The project file as it was before: its index row for Generated behind the bin's file.
    std::fs::copy(&kept, &tmp.0).unwrap();
    let _ = std::fs::remove_file(&kept);
    for ext in ["-wal", "-shm"] {
        let _ = std::fs::remove_file(format!("{}{ext}", tmp.0.display()));
    }
    let mut d = Document::open(&tmp.0).unwrap();
    assert!(d.loaded().is_empty(), "nothing read at opening");
    assert_eq!(d.suspect_units(true), vec![timeline::units::Unit::Bin(generated)], "Generated's row is not answered from");
    d.ensure(&[b], false).unwrap();
    assert!(d.project().objects.contains_key(&b), "the shot its row lacked is found: its bin read for it");
    assert!(d.suspect_units(false).is_empty());
    d.flush().unwrap();
    drop(d);
    // Put right in the project file: opened again, the row is whole and trusted.
    let mut d = Document::open(&tmp.0).unwrap();
    assert!(d.suspect_units(false).is_empty(), "the row put right and stamped");
    assert_eq!(d.unread_contents(generated), Some(&[a, b][..]));
    assert_eq!(d.read_suspect(true).unwrap(), 0);
}

#[test]
fn rows_without_a_stamp_are_read_before_they_are_answered_from() {
    // A project from before rows were stamped: each bin is read once before its row is
    // answered from, and stamped then.
    let tmp = Tmp::new("unstamped");
    let generated = {
        let mut d = Document::open(&tmp.0).unwrap();
        let a = media_clip(&mut d, "A", "lib#1");
        let g = bin(&mut d, "Generated", &[a]);
        d.flush().unwrap();
        g
    };
    {
        let db = rusqlite::Connection::open(&tmp.0).unwrap();
        db.execute("DELETE FROM unit_stamps", []).unwrap();
    }
    let mut d = Document::open(&tmp.0).unwrap();
    assert_eq!(d.suspect_units(true), vec![timeline::units::Unit::Bin(generated)]);
    assert_eq!(d.read_suspect(true).unwrap(), 1);
    d.flush().unwrap();
    drop(d);
    let d = Document::open(&tmp.0).unwrap();
    assert!(d.suspect_units(false).is_empty(), "stamped once read");
}

#[test]
fn every_clip_is_answered_without_reading_a_bin_and_a_bin_opened_reads_only_itself() {
    // A bin is read only when it is opened. A bin's
    // clips kept in another bin (a feature project's scene bins list the dailies' clips) are shown
    // from that bin's index row; asking for every clip (or a script, a title's name)
    // reads no bin.
    use timeline::units::Unit;
    let tmp = Tmp::new("rows-answer");
    let (a, b, dailies, scene) = {
        let mut d = Document::open(&tmp.0).unwrap();
        let a = media_clip(&mut d, "A", "lib#1");
        let b = media_clip(&mut d, "B", "lib#2");
        let dailies = bin(&mut d, "Dailies", &[a]);
        let scene = bin(&mut d, "Sc 3", &[a, b]);
        d.flush().unwrap();
        (a, b, dailies, scene)
    };
    assert_eq!(Document::open(&tmp.0).unwrap().unit_of(a), Some(Unit::Bin(dailies)), "A is kept in Dailies, listed in Sc 3 too");
    let mut d = Document::open(&tmp.0).unwrap();
    let clips = d.every_object(&|o| o.kind == "editbrain.clip").unwrap();
    assert_eq!(clips.iter().map(|o| o.id).collect::<Vec<_>>(), vec![a, b], "every clip");
    assert_eq!(clips[0].props.get("editbrain.name"), Some(&timeline::Value::from("A")));
    assert!(d.loaded().is_empty(), "no bin read for it: {:?}", d.loaded());
    // Sc 3 opened: it is read, Dailies is not; A comes from Dailies' row.
    d.ensure_to_look(&[scene, a, b], false).unwrap();
    assert_eq!(d.loaded(), vec![Unit::Bin(scene)], "only the bin opened");
    let from_row = d.objects_from_rows(&[a, b]);
    assert_eq!(from_row.iter().map(|o| o.id).collect::<Vec<_>>(), vec![a], "A from Dailies' row; B is Sc 3's own, read");
    // Changing A reads Dailies; let go of, its row has the change.
    d.ensure(&[a], true).unwrap(); // as the engine does before a change naming it
    assert!(d.loaded().contains(&Unit::Bin(dailies)), "read to be changed");
    set(&mut d, a, "editbrain.name", timeline::Value::from("A2"));
    d.let_go_idle(std::time::Duration::ZERO, &[]).unwrap();
    assert!(d.loaded().is_empty());
    let clips = d.every_object(&|o| o.kind == "editbrain.clip").unwrap();
    assert_eq!(clips[0].props.get("editbrain.name"), Some(&timeline::Value::from("A2")), "the row has the change");
    assert!(d.loaded().is_empty(), "still none read: {:?}", d.loaded());
    d.flush().unwrap();
    drop(d);
    // Rows an older engine wrote, without their objects: each bin is read once, its row
    // then written with them.
    {
        let db = rusqlite::Connection::open(&tmp.0).unwrap();
        db.execute("UPDATE units SET row = json_remove(row, '$.objects')", []).unwrap();
    }
    let mut d = Document::open(&tmp.0).unwrap();
    assert_eq!(d.unanswered().len(), 2, "both bins can't be answered from their rows");
    assert_eq!(d.every_object(&|o| o.kind == "editbrain.clip").unwrap().len(), 2);
    assert_eq!(d.loaded().len(), 2, "so they are read");
    d.flush().unwrap();
    drop(d);
    let mut d = Document::open(&tmp.0).unwrap();
    assert!(d.unanswered().is_empty(), "their rows written with their objects");
    assert_eq!(d.every_object(&|o| o.kind == "editbrain.clip").unwrap().len(), 2);
    assert!(d.loaded().is_empty());
}

#[test]
fn a_sequence_asked_about_is_read_though_its_row_keeps_objects() {
    use timeline::units::Unit;
    let tmp = Tmp::new("rows-sequence");
    let seq = {
        let mut d = Document::open(&tmp.0).unwrap();
        let (v1, f) = setup(&mut d);
        d.edit("a", |p| p.overwrite(v1, 0, clip("a", 10 * f))).unwrap();
        let seq = d.project().track_sequence(v1).unwrap();
        bin(&mut d, "Reels", &[seq]);
        d.flush().unwrap();
        seq
    };
    let mut d = Document::open(&tmp.0).unwrap();
    d.ensure_to_look(&[seq], false).unwrap();
    assert!(d.loaded().is_empty(), "asked for objects, a sequence isn't read: {:?}", d.loaded());
    d.ensure_to_look(&[seq], true).unwrap();
    assert!(d.loaded().contains(&Unit::Sequence(seq)), "asked for its picture, it is: {:?}", d.loaded());
}

#[test]
fn a_sequence_deleted_here_is_not_read_again_once_others_are_let_go() {
    // A sequence deleted (during Compare) stayed listed among the sequences
    // to read; once let go of, every whole-project read failed on its missing file.
    let tmp = Tmp::new("deleted-let-go");
    let (kept, gone) = {
        let mut d = Document::open(&tmp.0).unwrap();
        let kept = d.edit("kept", |p| p.add_sequence("kept", (24000, 1001))).unwrap();
        let gone = d.edit("gone", |p| p.add_sequence("gone", (24000, 1001))).unwrap();
        d.flush().unwrap();
        (kept, gone)
    };
    let mut d = Document::open(&tmp.0).unwrap();
    let all = d.sequence_units();
    d.load(&all).unwrap();
    let s = d.project().sequence(gone).unwrap().clone();
    d.edit("delete", |p| p.apply_changes(&[timeline::Change::RemoveSequence(s)])).unwrap();
    d.flush().unwrap();
    d.follow().unwrap(); // its file seen gone from the folder
    d.let_go_idle(std::time::Duration::ZERO, &[]).unwrap();
    let left = d.sequence_units();
    assert_eq!(left, vec![timeline::units::Unit::Sequence(kept)], "only the sequence still there");
    d.load(&left).expect("a whole-project read after the let-go");
    assert!(d.project().sequence(kept).is_ok() && d.project().sequence(gone).is_err());
}

#[test]
fn the_steps_are_listed_and_any_one_gone_to() {
    let tmp = Tmp::new("steps");
    let mut d = Document::open_as(&tmp.0, "check-a").unwrap();
    let (v1, f) = setup(&mut d);
    let before = d.head();
    let c = a_clip(&mut d, "A");
    let dailies = bin(&mut d, "Dailies", &[c]);
    d.edit("first cut", |p| p.overwrite(v1, 0, clip("a", 10 * f))).unwrap();
    d.edit("second cut", |p| p.overwrite(v1, 10 * f, clip("b", 10 * f))).unwrap();
    let steps = d.history(100).unwrap();
    let last: Vec<&str> = steps.iter().rev().take(2).map(|s| s.label.as_str()).collect();
    assert_eq!(last, ["second cut", "first cut"]);
    assert!(steps.iter().all(|s| s.made && s.at.is_some_and(|t| t > 1_600_000_000)), "each made, with when: {steps:?}");
    let seq = d.project().track_sequence(v1).unwrap();
    assert_eq!(steps.last().unwrap().units, vec![timeline::units::Unit::Sequence(seq)], "a cut wrote its sequence");
    assert!(steps.iter().any(|s| s.units.contains(&timeline::units::Unit::Bin(dailies))), "the bin's making wrote the bin: {steps:?}");
    assert_eq!(d.history(1).unwrap().len(), 1, "the newest only when one is asked for");
    // Back to before the second cut, then to before anything made here, and forward again.
    let whole = d.project().clone();
    let top = d.head();
    d.go_to_step(top - 1).unwrap();
    let steps = d.history(100).unwrap();
    assert!(!steps.last().unwrap().made && steps[steps.len() - 2].made, "the last step undone, the one before it made");
    d.go_to_step(before).unwrap();
    assert!(!d.project().objects.contains_key(&dailies), "back before the bin");
    d.go_to_step(top).unwrap();
    assert_eq!(*d.project(), whole, "and forward to where it was");
    assert!(d.go_to_step(top + 1).is_err(), "no step past the last");
    // Kept across closing.
    d.flush().unwrap();
    drop(d);
    let d = Document::open_as(&tmp.0, "check-a").unwrap();
    let again = d.history(2).unwrap();
    assert!(again.iter().all(|s| s.at.is_some() && !s.units.is_empty()), "when and what, kept: {again:?}");
}

/// Steps from before the file was opened are read from it as they are; one written over
/// since (a new edit where redo was) is the new one, in this session and the next.
#[test]
fn labels_of_old_steps_and_of_ones_written_over() {
    let tmp = Tmp::new("old-labels");
    let v1 = {
        let mut d = whole(Document::open(&tmp.0).unwrap());
        let (v1, f) = setup(&mut d);
        d.edit("a", |p| p.overwrite(v1, 0, clip("a", 10 * f))).unwrap();
        d.edit("b", |p| p.insert(v1, 5 * f, clip("b", 2 * f))).unwrap();
        v1
    };
    let mut d = whole(Document::open(&tmp.0).unwrap());
    let f = frame_flicks(24000, 1001).unwrap();
    assert_eq!(d.undo().unwrap(), "b");
    assert_eq!(d.undo_redo_labels().unwrap(), (Some("a".into()), Some("b".into())));
    d.edit("c", |p| p.cut(v1, 0, f)).unwrap();
    assert_eq!(d.undo().unwrap(), "c");
    assert_eq!(d.undo_redo_labels().unwrap(), (Some("a".into()), Some("c".into())));
    assert_eq!(d.undo().unwrap(), "a");
    assert_eq!(d.undo_redo_labels().unwrap(), (Some("add V1".into()), Some("a".into())));
    drop(d);
    let mut d = whole(Document::open(&tmp.0).unwrap());
    assert_eq!(d.redo().unwrap(), "a");
    assert_eq!(d.undo_redo_labels().unwrap(), (Some("a".into()), Some("c".into())));
}

#[test]
fn the_next_version_of_a_name() {
    use project::next_version_name as next;
    assert_eq!(next("Reel 5 v12"), "Reel 5 v13");
    assert_eq!(next("cut_v009"), "cut_v010");
    assert_eq!(next("Reel 5 V9"), "Reel 5 V10");
    assert_eq!(next("scene 1"), "scene 1 v2");
    assert_eq!(next("rev2"), "rev2 v2"); // a v inside a word is not a version's
    assert_eq!(next("v3"), "v4");
    assert_eq!(next(""), " v2");
}

#[test]
fn a_clip_two_bins_show_stays_its_own_bins_while_held_as_a_copy() {
    // A clip two bins list is kept in the first one's file. Its bin let go while a
    // sequence read plays it, it was filed under the other bin still read (which lists
    // it); that bin let go and read again, the index no longer knew the clip at all, and
    // a travel copy brought back added it to the project a second time.
    use timeline::units::Unit;
    let tmp = Tmp::new("two-bins-copy");
    let (seq, a, dailies, scene) = {
        let mut d = Document::open(&tmp.0).unwrap();
        let (v1, f) = setup(&mut d);
        let a = media_clip(&mut d, "A", "lib#1");
        let dailies = bin(&mut d, "Dailies", &[a]);
        let scene = bin(&mut d, "Scene", &[a]);
        d.edit("cut", |p| p.overwrite(v1, 0, Place { source: Source::Clip { clip: a, track: "V1".into() }, source_in: 0, dur: 10 * f, slip: 0, props: Default::default() })).unwrap();
        let seq = d.project().track_sequence(v1).unwrap();
        bin(&mut d, "Reels", &[seq]);
        d.flush().unwrap();
        (seq, a, dailies, scene)
    };
    let mut d = Document::open(&tmp.0).unwrap();
    d.ensure(&[seq, dailies, scene], false).unwrap();
    let (s, own, other) = (Unit::Sequence(seq), Unit::Bin(dailies), Unit::Bin(scene));
    assert_eq!(d.unit_of(a), Some(own), "kept in the first bin listing it");
    d.let_go_idle(std::time::Duration::ZERO, &[s, other]).unwrap();
    assert!(d.project().objects.contains_key(&a) && !d.loaded().contains(&own), "held as the sequence's copy, its bin let go");
    assert_eq!(d.unit_of(a), Some(own), "still its own bin's, though the other bin lists it and is read");
    d.let_go_idle(std::time::Duration::ZERO, &[s]).unwrap();
    d.ensure(&[scene], false).unwrap();
    d.let_go_idle(std::time::Duration::ZERO, &[]).unwrap();
    assert!(d.loaded().is_empty() && !d.project().objects.contains_key(&a), "all let go: {:?}", d.loaded());
    assert_eq!(d.unit_of(a), Some(own), "the index still knows where it is");
    d.ensure(&[a], false).unwrap();
    assert!(d.project().objects.contains_key(&a) && d.loaded().contains(&own), "found, its own bin read for it");
}

#[test]
fn a_sequence_is_listed_as_soon_as_it_is_made_and_not_once_it_is_gone() {
    // The list of sequences came from their files: one just made (its file still to be
    // written) was missing from it for a moment, and one just removed was still in it.
    use timeline::units::Unit;
    let tmp = Tmp::new("listed-at-once");
    let mut d = Document::open(&tmp.0).unwrap();
    let (v1, _) = setup(&mut d);
    let made = d.project().track_sequence(v1).unwrap();
    assert!(d.sequence_units().contains(&Unit::Sequence(made)), "listed as soon as it is made");
    d.flush().unwrap();
    d.undo().unwrap();
    d.undo().unwrap();
    assert!(!d.project().sequences.contains_key(&made) && !d.sequence_units().contains(&Unit::Sequence(made)), "and not once it is gone");
}
