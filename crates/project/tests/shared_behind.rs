//! A new bin's file seen before the project file that names it (the writer makes a bin's
//! file first, then the project file's part, and another engine may look in between).

use project::Document;
use timeline::Id;

fn object(d: &mut Document, kind: &str, name: &str, contents: Option<&[Id]>) -> Id {
    d.edit(kind, |p| {
        let id = p.alloc();
        let mut props = vec![("editbrain.name".to_string(), timeline::Value::from(name))];
        if let Some(c) = contents {
            props.push(("editbrain.contents".to_string(), timeline::Value::List(c.iter().map(|&i| timeline::Value::Int(i as i64)).collect())));
        }
        let a = p.apply_changes(&[timeline::Change::AddObject(timeline::Object { id, kind: kind.into(), props: props.into_iter().collect() })])?;
        Ok((id, a))
    })
    .unwrap()
}

#[test]
fn a_bin_seen_before_the_project_file_naming_it_is_read_again() {
    let root = std::env::temp_dir().join(format!("editbrain-behind-test-{}", std::process::id()));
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
    let clip = object(&mut a, "editbrain.clip", "Take 1", None);
    a.flush().unwrap();
    b.follow().unwrap();
    // The project file as it is before the bin is made, kept; then put back with the bin's
    // file already there, as b would find them looking between a's two writes.
    let (before, after) = (root.join("before.ebp"), root.join("after.ebp"));
    std::fs::copy(&path, &before).unwrap();
    let dailies = object(&mut a, "editbrain.bin", "Dailies", Some(&[clip]));
    a.flush().unwrap();
    std::fs::copy(&path, &after).unwrap();
    std::thread::sleep(std::time::Duration::from_millis(20));
    // (b looks only once what it took in at its last look is noted in its own files.)
    b.flush().unwrap();
    std::fs::copy(&before, &path).unwrap();
    b.follow().unwrap();
    b.flush().unwrap();
    std::thread::sleep(std::time::Duration::from_millis(20));
    std::fs::copy(&after, &path).unwrap();
    b.follow().unwrap();
    b.flush().unwrap();
    b.follow().unwrap();
    b.load_all(&mut || {}).unwrap();
    let p = b.project();
    assert!(p.objects.contains_key(&dailies), "b has the bin");
    assert!(p.objects.contains_key(&clip), "and the clip in it");
    assert_eq!(*p, *a.project(), "b has all of a's");
    let _ = std::fs::remove_dir_all(&root);
}
