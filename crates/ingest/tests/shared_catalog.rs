//! A library part on shared storage (a folder named in EDITBRAIN_SHARED_ROOTS stands in
//! for a NAS): the machine that writes it works on a copy here and publishes it whole;
//! another machine reads a copy and can't write to it.

use ingest::catalog::Catalog;
use rusqlite::Connection;

/// Anything SQLite leaves beside a live database.
fn live_files(dir: &std::path::Path) -> Vec<String> {
    std::fs::read_dir(dir)
        .into_iter()
        .flatten()
        .flatten()
        .map(|e| e.file_name().to_string_lossy().into_owned())
        .filter(|n| n.ends_with("-wal") || n.ends_with("-shm") || n.ends_with("-journal"))
        .collect()
}

/// A value read straight from the shared file, as another machine would.
fn shared_info(dir: &std::path::Path, key: &str) -> Option<String> {
    let c = Connection::open_with_flags(dir.join("catalog.db"), rusqlite::OpenFlags::SQLITE_OPEN_READ_ONLY).unwrap();
    c.query_row("SELECT value FROM library WHERE key = ?1", [key], |r| r.get(0)).ok()
}

#[test]
fn a_shared_part_is_written_by_its_machine_in_a_copy_and_published_whole() {
    let root = std::env::temp_dir().join(format!("editbrain-shared-catalog-test-{}", std::process::id()));
    let _ = std::fs::remove_dir_all(&root);
    let nas = root.join("nas");
    std::fs::create_dir_all(&nas).unwrap();
    // SAFETY: set once, before anything in this test binary reads them.
    unsafe {
        std::env::set_var("EDITBRAIN_SHARED_ROOTS", &nas);
        std::env::set_var("EDITBRAIN_CACHE", root.join("cache"));
    }
    ingest::catalog::set_machine("edit1-id", "edit1");

    // Another machine's part, as it published it: read here, never written.
    let dell = nas.join("Dell part");
    Catalog::make_part(&dell, "dellpart", "lib", "dell", 1).unwrap().put_info("note", "from the dell").unwrap();
    ingest::catalog::publish_all();
    {
        let c = Connection::open(dell.join("catalog.db")).unwrap();
        c.execute("UPDATE library SET value = 'dell-id' WHERE key = 'machine_id'", []).unwrap();
    }
    std::fs::remove_dir_all(root.join("cache")).unwrap();
    let theirs = Catalog::open(&dell).unwrap();
    assert_eq!(theirs.info("note").unwrap().as_deref(), Some("from the dell"));
    assert!(theirs.put_info("note", "from edit1").is_err(), "another machine's part can't be written");
    drop(theirs);
    assert_eq!(shared_info(&dell, "note").as_deref(), Some("from the dell"));
    assert_eq!(ingest::catalog::read_id(&dell).as_deref(), Some("dellpart"));
    assert!(live_files(&dell).is_empty(), "nothing live beside their part ({:?})", live_files(&dell));

    // This machine's own part: every write goes to the copy here, and reaches the share
    // whole when published.
    let mine = nas.join("Edit1 part");
    let cat = Catalog::make_part(&mine, "edit1part", "lib", "edit1", 1).unwrap();
    assert_eq!(shared_info(&mine, "machine_id").as_deref(), Some("edit1-id"), "the writer is named from the start");
    cat.put_info("note", "one").unwrap();
    assert_eq!(shared_info(&mine, "note"), None, "not on the share till published");
    assert_eq!(cat.info("note").unwrap().as_deref(), Some("one"));
    assert_eq!(ingest::catalog::glance(&mine).unwrap().info.get("note").map(String::as_str), Some("one"), "the writer's own glance reads its copy");
    ingest::catalog::publish_all();
    assert_eq!(shared_info(&mine, "note").as_deref(), Some("one"));
    assert!(live_files(&mine).is_empty(), "nothing live beside our part ({:?})", live_files(&mine));
    let header = std::fs::read(mine.join("catalog.db")).unwrap();
    assert_eq!((header[18], header[19]), (1, 1), "published with a rollback journal, not WAL");
    drop(cat);

    // Opened again: the copy is still the one written, then published again.
    let cat = Catalog::open(&mine).unwrap();
    cat.put_info("note", "two").unwrap();
    drop(cat);
    ingest::catalog::publish_all();
    assert_eq!(shared_info(&mine, "note").as_deref(), Some("two"));

    // The shared file put back by hand: fetched again rather than overwritten.
    std::thread::sleep(std::time::Duration::from_millis(20));
    {
        let c = Connection::open(mine.join("catalog.db")).unwrap();
        c.execute("UPDATE library SET value = 'by hand' WHERE key = 'note'", []).unwrap();
    }
    assert!(live_files(&mine).is_empty());
    let cat = Catalog::open(&mine).unwrap();
    assert_eq!(cat.info("note").unwrap().as_deref(), Some("by hand"));
    drop(cat);

    // A part made by opening a new folder (as ingest does for a library it hasn't
    // got) names this machine as its writer too.
    let new = nas.join("New part");
    Catalog::open(&new).unwrap().put_info("note", "new").unwrap();
    ingest::catalog::publish_all();
    assert_eq!(shared_info(&new, "machine_id").as_deref(), Some("edit1-id"), "a new part opened here is this machine's");

    let _ = std::fs::remove_dir_all(&root);
}
