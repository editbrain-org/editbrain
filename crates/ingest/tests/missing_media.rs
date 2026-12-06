//! Files that are not where a catalog says: found under this machine's media locations
//! by the same folders, or by name and size in a search that does not hold its caller.

use std::path::PathBuf;

use ingest::locations::{self, Locations, Looked};

fn scratch(name: &str) -> PathBuf {
    let d = std::env::temp_dir().join(format!("eb-missing-{name}-{}", std::process::id()));
    let _ = std::fs::remove_dir_all(&d);
    std::fs::create_dir_all(&d).unwrap();
    d
}

#[test]
fn another_machines_path_is_found_under_a_location_and_a_search_finds_by_name() {
    let d = scratch("media");
    // SAFETY: this file's only test, before anything reads the environment.
    unsafe {
        std::env::set_var("EDITBRAIN_CACHE", d.join("cache"));
    }
    // Here the share is mounted under `nas`; the catalog's machine had it at `mint/FS`.
    let here = d.join("nas");
    std::fs::create_dir_all(here.join("FS/reel 1")).unwrap();
    std::fs::write(here.join("FS/reel 1/a.mxf"), b"12345").unwrap();
    std::fs::write(here.join("FS/reel 1/b.mxf"), b"1234567").unwrap();
    std::fs::create_dir_all(here.join("moved/deep")).unwrap();
    std::fs::write(here.join("moved/deep/c.mov"), b"123").unwrap();
    let mut l = Locations::default();
    l.put("nas", here.clone());
    locations::set(l);

    let there = d.join("mint");
    let kept = there.join("FS/reel 1/a.mxf");
    assert_eq!(locations::elsewhere(&kept, Some(5)), Some(here.join("FS/reel 1/a.mxf")), "the same folders under the location");
    assert_eq!(locations::elsewhere(&kept, Some(6)), None, "not a file of another size");
    assert_eq!(locations::elsewhere(&there.join("FS/reel 1/b.mxf"), None), Some(here.join("FS/reel 1/b.mxf")), "its neighbor by the folder remembered");
    assert_eq!(locations::elsewhere(&there.join("FS/reel 2/a.mxf"), None), None, "nothing where the folders differ");
    assert_eq!(locations::elsewhere(&there.join("other/a.mxf"), None), None, "a name alone is the search's to find");
    assert_eq!(locations::locate(&kept.to_string_lossy(), &d.join("library"), Some(5)), Some(here.join("FS/reel 1/a.mxf")));
    assert_eq!(locations::locate("@gone/FS/reel 1/a.mxf", &d.join("library"), None), None, "a location this machine has not is not guessed at");

    // On this machine's own drive a search answers within its moment.
    let Looked::Found(found) = locations::look_for("c.mov", Some(3)) else { panic!("a small search is done at once") };
    assert_eq!(found, vec![here.join("moved/deep/c.mov")]);
    assert!(locations::take_found() && !locations::take_found(), "it says once that it found something");
    let Looked::Found(none) = locations::look_for("c.mov", Some(4)) else { panic!("a small search is done at once") };
    assert!(none.is_empty() && !locations::take_found(), "none of another size, and nothing new to say");
    // Many at once, from many threads, are all answered.
    let asks: Vec<_> = (0..40)
        .map(|n| std::thread::spawn(move || matches!(locations::look_for(if n % 2 == 0 { "a.mxf" } else { "nowhere.mxf" }, None), Looked::Found(f) if f.len() == (n + 1) % 2)))
        .collect();
    assert!(asks.into_iter().all(|t| t.join().unwrap()));

    // A library's catalog is looked for where a library can be: not in a read-only
    // location (a show's shares of camera files), nor inside another library. A media
    // file is looked for in them all.
    let library = here.join("libraries/One");
    std::fs::create_dir_all(library.join("media/sub")).unwrap();
    std::fs::write(library.join("catalog.db"), b"1").unwrap();
    std::fs::write(library.join("media/sub/catalog.db"), b"1").unwrap();
    let show = d.join("show");
    std::fs::create_dir_all(show.join("MXF/1")).unwrap();
    std::fs::write(show.join("MXF/1/catalog.db"), b"1").unwrap();
    std::fs::write(show.join("MXF/1/d.mxf"), b"1").unwrap();
    let mut both = Locations::default();
    both.put("nas", here.clone());
    both.put("show", show.clone());
    both.read_only.insert("show".into());
    locations::set(both);
    let Looked::Found(catalogs) = locations::look_for("catalog.db", None) else { panic!("a small search is done at once") };
    assert_eq!(catalogs, vec![library.join("catalog.db")], "only the library's own, where one can be");
    let Looked::Found(media) = locations::look_for("d.mxf", None) else { panic!("a small search is done at once") };
    assert_eq!(media, vec![show.join("MXF/1/d.mxf")], "media is looked for in the read-only location too");
    // What a read-only location holds is kept from that one walk, here and in the cache
    // folder: a file that comes later is not seen until it is looked for again.
    let kept: Vec<_> = std::fs::read_dir(d.join("cache/locations")).unwrap().flatten().collect();
    assert_eq!(kept.len(), 1, "what the read-only location holds is kept in the cache folder");
    std::fs::write(show.join("MXF/1/e.mxf"), b"12").unwrap();
    let Looked::Found(none) = locations::look_for("e.mxf", None) else { panic!("answered from what is kept") };
    assert!(none.is_empty(), "answered from what is kept: the location is not read again");
    let _ = locations::take_found();
    // Looked for again while the picture moves, the walk waits; it goes on when it stops.
    locations::set_busy(true);
    locations::look_again("e.mxf", None);
    std::thread::sleep(std::time::Duration::from_millis(500));
    assert!(matches!(locations::look_for("e.mxf", None), Looked::Searching), "the walk waits while the picture moves");
    // Waited for (what a person asked for by name), it is answered once the walk is
    // done, past a moment and past a walk known to be slow.
    let free = std::thread::spawn(|| {
        std::thread::sleep(std::time::Duration::from_millis(400));
        locations::set_busy(false);
    });
    let Looked::Found(now) = locations::look_for_within("e.mxf", Some(2), Some(std::time::Duration::from_secs(10))) else { panic!("waited for, the walk is done") };
    free.join().unwrap();
    assert!(locations::take_found(), "and a search says it found something");
    assert_eq!(now, vec![show.join("MXF/1/e.mxf")], "looked for again, the location is walked again and it is found");
    let Looked::Found(still) = locations::look_for("d.mxf", None) else { panic!("kept") };
    assert_eq!(still, vec![show.join("MXF/1/d.mxf")]);
    // Within `waited_for`, the plain question waits for the walk too: a file a command
    // names is found though the walk takes longer than a moment.
    std::fs::write(show.join("MXF/1/f.mxf"), b"123").unwrap();
    locations::set_busy(true);
    locations::look_again("f.mxf", None);
    let free = std::thread::spawn(|| {
        std::thread::sleep(std::time::Duration::from_millis(600));
        locations::set_busy(false);
    });
    let Looked::Found(waited) = locations::waited_for(std::time::Duration::from_secs(10), || locations::look_for("f.mxf", None)) else { panic!("waited for, the walk is done") };
    free.join().unwrap();
    assert_eq!(waited, vec![show.join("MXF/1/f.mxf")], "found by a question that waits");
    let _ = locations::take_found();
    let mut l = Locations::default();
    l.put("nas", here.clone());
    locations::set(l);

    // No whole paths: a file used where it lies, outside every location, has a read-only
    // location made for it, at the folder it was asked to be ingested from.
    let card = d.join("camera card");
    std::fs::create_dir_all(card.join("day 1")).unwrap();
    std::fs::write(card.join("day 1/clip.mov"), b"1").unwrap();
    let library = d.join("library");
    assert_eq!(locations::store(&card.join("day 1/clip.mov"), &library), card.join("day 1/clip.mov").to_string_lossy(), "a tool by itself keeps what it is given");
    locations::set_adopting(true);
    locations::given(&[card.clone()]);
    assert_eq!(locations::store(&card.join("day 1/clip.mov"), &library), "@camera_card/day 1/clip.mov");
    let made = locations::take_adopted();
    assert!(made.len() == 1 && made[0].name == "camera_card" && made[0].at == card && !made[0].read_only, "the engine is told, to keep it: {made:?}");
    assert!(locations::all().linked.contains("camera_card") && locations::ensure_writable(&card.join("out.mov")).is_ok(), "never where ingest puts media, but a folder on this machine's own drive is written to as before");
    let mut l = locations::all();
    l.read_only.insert("camera_card".into());
    locations::set(l);
    assert_eq!(locations::read_only_holding(&card.join("day 1")), Some("camera_card".into()));
    assert!(locations::ensure_writable(&card.join("out.mov")).is_err() && locations::ensure_writable(&here.join("out.mov")).is_ok(), "nothing is written in a read-only one; an ordinary location is as it was");
    assert_eq!(locations::store(&d.join("gone/clip.mov"), &library), d.join("gone/clip.mov").to_string_lossy(), "a file that is not there is not guessed about");

    // A location another machine named, found here without asking: a folder of that
    // name beside a location this machine has, holding the file.
    std::fs::create_dir_all(d.join("FS_X/reel")).unwrap();
    std::fs::write(d.join("FS_X/reel/a.mxf"), b"1").unwrap();
    assert_eq!(locations::resolve("@FS_X/reel/a.mxf", &library), Some(d.join("FS_X/reel/a.mxf")));
    let made = locations::take_adopted();
    assert!(made.len() == 1 && made[0].name == "FS_X" && made[0].at == d.join("FS_X"), "{made:?}");
    assert!(locations::all().linked.contains("FS_X"), "and never where ingest puts media here either");
    assert_eq!(locations::resolve("@FS_Y/reel/a.mxf", &library), None);
    assert!(locations::unknown().is_empty(), "a path only resolved (a library glanced at) asks nothing");
    locations::wanted("@FS_Y/reel/a.mxf");
    assert_eq!(locations::unknown(), vec!["FS_Y".to_string()], "one a file being opened is in is asked about");
    let _ = std::fs::remove_dir_all(&d);
}
