//! A catalog that kept whole paths: opened by the machine that writes it, each is kept
//! by its media location instead, the catalog as it was copied beside it first.

use ingest::catalog::Catalog;
use ingest::locations::{self, Locations};

#[test]
fn whole_paths_are_kept_by_location_with_the_old_catalog_beside() {
    let d = std::env::temp_dir().join(format!("eb-portable-{}", std::process::id()));
    let _ = std::fs::remove_dir_all(&d);
    let (library, share) = (d.join("library"), d.join("share"));
    std::fs::create_dir_all(&library).unwrap();
    std::fs::create_dir_all(&share).unwrap();
    locations::set(Locations::default());
    {
        let cat = Catalog::open(&library).unwrap();
        // A row of whatever the table asks for, its path a whole one under the share.
        let columns: Vec<(String, String)> = {
            let mut st = cat.conn.prepare("SELECT name, type FROM pragma_table_info('media') WHERE \"notnull\" = 1 AND name NOT IN ('id', 'path')").unwrap();
            st.query_map([], |r| Ok((r.get(0)?, r.get(1)?))).unwrap().collect::<Result<_, _>>().unwrap()
        };
        let names = columns.iter().map(|c| c.0.as_str()).collect::<Vec<_>>().join(", ");
        let values = columns.iter().map(|c| if c.1 == "TEXT" { "''" } else { "0" }).collect::<Vec<_>>().join(", ");
        for n in 0..150 {
            let path = share.join(format!("reel/{n}.mxf"));
            cat.conn.execute(&format!("INSERT INTO media (path, {names}) VALUES (?1, {values})"), [path.to_string_lossy()]).unwrap();
        }
    }
    // A copy that failed before left an empty file: it is no copy.
    let before = library.join("catalog.before-locations.db");
    std::fs::write(&before, b"").unwrap();
    let mut l = Locations::default();
    l.put("share", share.clone());
    locations::set(l);

    let cat = Catalog::open(&library).unwrap();
    // A whole path is one under the share as this system writes it (C:\... on Windows).
    let under_share = "SELECT count(*) FROM media WHERE substr(path, 1, length(?1)) = ?1";
    let share_path = share.to_string_lossy().to_string();
    let whole: i64 = cat.conn.query_row(under_share, [&share_path], |r| r.get(0)).unwrap();
    let by_location: i64 = cat.conn.query_row("SELECT count(*) FROM media WHERE path LIKE '@share/reel/%'", [], |r| r.get(0)).unwrap();
    assert_eq!((whole, by_location), (0, 150), "every path kept by its location");
    let old = rusqlite::Connection::open(&before).unwrap();
    let was: i64 = old.query_row(under_share, [&share_path], |r| r.get(0)).unwrap();
    assert_eq!(was, 150, "the catalog as it was is beside it");
    let _ = std::fs::remove_dir_all(&d);
}
