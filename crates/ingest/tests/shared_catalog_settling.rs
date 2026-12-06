//! A NAS that settles a file's time a little after it is written (a QNAP over
//! SMB: 34 ms): the part this machine writes must not take that for a change
//! made elsewhere and fetch the shared file over its own work.

use ingest::catalog::Catalog;
use std::time::Duration;

fn nudge(file: &std::path::Path, by: Duration) {
    let f = std::fs::File::options().write(true).open(file).unwrap();
    let t = f.metadata().unwrap().modified().unwrap();
    f.set_modified(t + by).unwrap();
}

#[test]
fn a_settled_time_is_not_a_change_and_work_here_is_never_thrown_away() {
    let root = std::env::temp_dir().join(format!("editbrain-settling-test-{}", std::process::id()));
    let _ = std::fs::remove_dir_all(&root);
    let nas = root.join("nas");
    std::fs::create_dir_all(&nas).unwrap();
    // SAFETY: set once, before anything in this test binary reads them.
    unsafe {
        std::env::set_var("EDITBRAIN_SHARED_ROOTS", &nas);
        std::env::set_var("EDITBRAIN_CACHE", root.join("cache"));
    }
    ingest::catalog::set_machine("edit2-id", "edit2");
    let mine = nas.join("MyFilm part");
    let shared = mine.join("catalog.db");
    Catalog::make_part(&mine, "part", "lib", "edit2", 1).unwrap().put_info("note", "one").unwrap();
    ingest::catalog::publish_all();

    // The NAS settles the published file's time: the same contents, a later time.
    nudge(&shared, Duration::from_millis(34));
    let cat = Catalog::open(&mine).unwrap();
    assert_eq!(cat.info("note").unwrap().as_deref(), Some("one"));
    let src = root.join("a.mov");
    std::fs::write(&src, b"x").unwrap();
    assert!(cat.enqueue(&src).unwrap(), "a job queued here");
    drop(cat);

    // Settled again, with the job queued here not yet published: kept.
    nudge(&shared, Duration::from_millis(34));
    let cat = Catalog::open(&mine).unwrap();
    assert!(cat.job(&src).unwrap().is_some(), "the job queued here is still there after the share's time moved");
    cat.put_info("note", "two").unwrap();
    drop(cat);
    ingest::catalog::publish_all();
    nudge(&shared, Duration::from_millis(34));
    let cat = Catalog::open(&mine).unwrap();
    assert_eq!(cat.info("note").unwrap().as_deref(), Some("two"), "published, settled, and still this machine's");
    assert!(cat.job(&src).unwrap().is_some());
    drop(cat);

    // A real change on the share (put back by hand) with nothing unpublished here: fetched.
    ingest::catalog::publish_all();
    {
        let c = rusqlite::Connection::open(&shared).unwrap();
        c.execute("UPDATE library SET value = 'by hand' WHERE key = 'note'", []).unwrap();
    }
    nudge(&shared, Duration::from_secs(2));
    let cat = Catalog::open(&mine).unwrap();
    assert_eq!(cat.info("note").unwrap().as_deref(), Some("by hand"), "a file really changed on the share is fetched");
    let _ = std::fs::remove_dir_all(&root);
}
