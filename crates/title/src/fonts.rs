//! The fonts editbrain ships (crates/titler's built-in faces: Inter, JetBrains Mono, Anton
//! and the rest, the one list both crates use) and the machine's own, found once and read
//! as they are used. A title asking for a shipped family is drawn in it on every machine.

use std::collections::HashMap;
use std::sync::{Arc, Mutex, OnceLock};

/// A new title's family: Inter, which editbrain ships, so a new title looks the same on
/// every system.
pub const DEFAULT_FAMILY: &str = "Inter";
/// Tried in turn for a title whose own family is not on this machine: the default first
/// (shipped, so always there), then sans faces machines commonly have; failing all, any
/// face at all draws rather than none.
const FALLBACKS: &[&str] = &[DEFAULT_FAMILY, "DejaVu Sans", "Liberation Sans", "Noto Sans", "Adwaita Sans", "Cantarell", "Nimbus Sans", "Helvetica", "Arial"];

static DB: OnceLock<fontdb::Database> = OnceLock::new();
/// Fonts' bytes as read, by face.
static DATA: OnceLock<Mutex<HashMap<fontdb::ID, (Arc<Vec<u8>>, u32)>>> = OnceLock::new();

/// The font database, made the first time it is asked for (a few hundred milliseconds
/// for a machine's fonts); `warm` makes it in the background at start.
pub fn db() -> &'static fontdb::Database {
    DB.get_or_init(|| {
        let mut db = fontdb::Database::new();
        for (_, bytes) in titler::fonts::BUILT_IN {
            db.load_font_data(bytes.to_vec());
        }
        db.load_system_fonts();
        db.set_sans_serif_family(DEFAULT_FAMILY);
        db
    })
}

pub fn warm() {
    let _ = std::thread::Builder::new().name("fonts".into()).spawn(|| {
        db();
    });
}

/// The family a new title is drawn in here: the default, Inter, which editbrain ships (so
/// on every machine). A title's own font stays as it was given.
pub fn drawn_default() -> String {
    face(DEFAULT_FAMILY, false, false).map_or_else(|| DEFAULT_FAMILY.to_string(), |(_, _, family)| family)
}

/// Every family on this machine, sorted, each once.
pub fn families() -> Vec<String> {
    let mut out: Vec<String> = db().faces().filter_map(|f| f.families.first().map(|(n, _)| n.clone())).collect();
    out.sort_by_key(|f| f.to_lowercase());
    out.dedup();
    out
}

/// The face to draw `family` in, bold and italic as asked where it has them: the
/// nearest it has, else the default sans. Its bytes and index in its file, and the
/// family it is.
pub fn face(family: &str, bold: bool, italic: bool) -> Option<(Arc<Vec<u8>>, u32, String)> {
    let db = db();
    let query = |families: &[fontdb::Family]| {
        db.query(&fontdb::Query {
            families,
            weight: if bold { fontdb::Weight::BOLD } else { fontdb::Weight::NORMAL },
            stretch: fontdb::Stretch::Normal,
            style: if italic { fontdb::Style::Italic } else { fontdb::Style::Normal },
        })
    };
    let fallbacks: Vec<fontdb::Family> = FALLBACKS.iter().map(|f| fontdb::Family::Name(f)).collect();
    let id = query(&[fontdb::Family::Name(family)])
        .or_else(|| query(&fallbacks))
        .or_else(|| query(&[fontdb::Family::SansSerif]))
        .or_else(|| db.faces().next().map(|f| f.id))?;
    let name = db.face(id)?.families.first().map(|(n, _)| n.clone()).unwrap_or_default();
    let mut cache = DATA.get_or_init(Default::default).lock().unwrap();
    if let Some((d, i)) = cache.get(&id) {
        return Some((d.clone(), *i, name));
    }
    let (data, index) = db.with_face_data(id, |d, i| (Arc::new(d.to_vec()), i))?;
    cache.insert(id, (data.clone(), index));
    Some((data, index, name))
}

#[cfg(test)]
mod tests {
    /// A new title is in Inter, drawn in it on every machine.
    #[test]
    fn a_new_title_is_in_inter_everywhere() {
        assert_eq!(crate::Title::default().font, "Inter");
        assert_eq!(super::drawn_default(), "Inter");
    }

    /// Each family editbrain ships is drawn in itself, whatever the machine has installed
    /// (macOS has none of them, nor did the Linux machine that found it).
    #[test]
    fn a_shipped_family_is_drawn_in_itself() {
        let db = super::db();
        for (name, _) in titler::fonts::BUILT_IN {
            // The name a face of the list goes by (Barlow Condensed's bold is a face of
            // "Barlow Condensed").
            let family = db.faces().find(|f| f.families.iter().any(|(n, _)| n == name) || name.starts_with(f.families.first().map_or("", |(n, _)| n.as_str())))
                .and_then(|f| f.families.first().map(|(n, _)| n.clone()))
                .unwrap_or_else(|| panic!("{name}: not in the font database"));
            let (_, _, drawn) = super::face(&family, false, false).expect("a face");
            assert_eq!(drawn, family, "{name}: drawn in {drawn}");
        }
    }
}
