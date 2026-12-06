//! A project on shared storage (a folder named in EDITBRAIN_SHARED_ROOTS stands in for a
//! NAS): no database is opened there; each engine works on copies of its own and
//! publishes them whole.

use project::Document;
use timeline::Id;

fn bin(d: &mut Document, name: &str) -> Id {
    d.edit("bin", |p| {
        let id = p.alloc();
        let props = [("editbrain.name".to_string(), timeline::Value::from(name)), ("editbrain.contents".to_string(), timeline::Value::List(vec![]))];
        let a = p.apply_changes(&[timeline::Change::AddObject(timeline::Object { id, kind: "editbrain.bin".into(), props: props.into_iter().collect() })])?;
        Ok((id, a))
    })
    .unwrap()
}

/// Anything SQLite leaves beside a live database.
fn live_files(dir: &std::path::Path) -> Vec<String> {
    let mut out = Vec::new();
    for e in walk(dir) {
        let n = e.file_name().unwrap().to_string_lossy().into_owned();
        if n.ends_with("-wal") || n.ends_with("-shm") || n.ends_with("-journal") {
            out.push(n);
        }
    }
    out
}

fn walk(dir: &std::path::Path) -> Vec<std::path::PathBuf> {
    let mut out = Vec::new();
    for e in std::fs::read_dir(dir).into_iter().flatten().flatten() {
        let p = e.path();
        if p.is_dir() {
            out.extend(walk(&p));
        } else {
            out.push(p);
        }
    }
    out
}

#[test]
fn a_project_on_shared_storage_is_worked_on_in_copies_and_published_whole() {
    let root = std::env::temp_dir().join(format!("editbrain-shared-test-{}", std::process::id()));
    let _ = std::fs::remove_dir_all(&root);
    let nas = root.join("nas");
    std::fs::create_dir_all(&nas).unwrap();
    // SAFETY: set once, before anything in this test binary reads them.
    unsafe {
        std::env::set_var("EDITBRAIN_SHARED_ROOTS", &nas);
        std::env::set_var("EDITBRAIN_CACHE", root.join("cache"));
    }
    let path = nas.join("Shared.ebp");
    let (mut a, mut b) = (Document::open_as(&path, "check-a").unwrap(), Document::open_as(&path, "check-b").unwrap());
    // Both change the bins tree at once: each change is merged in, none lost.
    let one = bin(&mut a, "One");
    let two = bin(&mut b, "Two");
    a.flush().unwrap();
    b.flush().unwrap();
    a.follow().unwrap();
    b.follow().unwrap();
    // Each other's new bin is read when it is needed: here, all of them.
    a.load_all(&mut || {}).unwrap();
    b.load_all(&mut || {}).unwrap();
    for d in [&a, &b] {
        assert!(d.project().objects.contains_key(&one) && d.project().objects.contains_key(&two), "both bins, on both");
    }
    assert_eq!(*a.project(), *b.project());
    // The files looked at on another thread, and the look followed after (as an engine
    // does, so the share never holds its control loop).
    let three = bin(&mut b, "Three");
    b.flush().unwrap();
    let looker = a.looker();
    let look = std::thread::spawn(move || looker.look().unwrap()).join().unwrap();
    a.follow_with(look).unwrap();
    a.load_all(&mut || {}).unwrap();
    assert!(a.project().objects.contains_key(&three), "what a look made aside found is followed");
    // A look begun before one of this document's own writes is let go of: the files
    // were not yet as it left them. The next one is followed.
    let stale = a.looker().look().unwrap();
    let four = bin(&mut a, "Four");
    a.flush().unwrap();
    let five = bin(&mut b, "Five");
    b.flush().unwrap();
    assert!(a.follow_with(stale).unwrap().is_empty(), "a look from before its own write changes nothing");
    assert!(a.project().objects.contains_key(&four));
    let look = a.looker().look().unwrap();
    a.follow_with(look).unwrap();
    a.load_all(&mut || {}).unwrap();
    b.follow().unwrap();
    b.load_all(&mut || {}).unwrap();
    assert!(a.project().objects.contains_key(&five) && b.project().objects.contains_key(&four), "and the look after it is followed");
    assert_eq!(*a.project(), *b.project());
    assert!(live_files(&nas).is_empty(), "nothing on the share is a live database ({:?})", live_files(&nas));
    let summary_before = project::read_summary(&path).unwrap();
    a.save().unwrap();
    assert!(project::read_summary(&path).unwrap() != summary_before || summary_before.is_some(), "saving publishes the summary");
    // Each one's history is published on saving and closing, and read back on opening.
    let hist = project::store::history_dir(&project::store::folder(&path));
    drop(a);
    drop(b);
    let names: Vec<String> = std::fs::read_dir(&hist).unwrap().flatten().map(|e| e.file_name().to_string_lossy().into_owned()).filter(|n| n.ends_with(".ebh")).collect();
    assert_eq!(names.len(), 2, "both histories on the share ({names:?})");
    assert!(live_files(&nas).is_empty(), "closed: nothing live on the share ({:?})", live_files(&nas));
    // Opened again, on a machine with no copies yet: everything is there, undo too.
    std::fs::remove_dir_all(root.join("cache")).unwrap();
    let mut a = Document::open_as(&path, "check-a").unwrap();
    assert!(a.project().objects.contains_key(&one) && a.project().objects.contains_key(&two));
    assert_eq!(a.undo_redo_labels().unwrap().0.as_deref(), Some("bin"), "a's undo came with it");
    a.undo().unwrap();
    a.flush().unwrap();
    assert!(!a.project().objects.contains_key(&four) && a.project().objects.contains_key(&one), "its last step undone");
    project::meet(&path, "m", "machine", "user", 1).unwrap();
    assert_eq!(project::people(&path).unwrap().len(), 1, "people written and read through copies");
    drop(a);
    let _ = std::fs::remove_dir_all(&root);
}
