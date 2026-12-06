//! Fonts for titles (§2.6): a small set of OFL families built into the engine, so a
//! title draws the same on every machine, and the machine's own fonts beside them.
//!
//! Built in: Inter (sans, upright and italic), Source Serif 4 (serif), Barlow Condensed, JetBrains Mono
//! (typewriter), Caveat (handwritten), Anton (bold display), and Noto Sans with
//! Noto Sans Arabic, Hebrew and Devanagari for what the others lack (licenses beside the
//! files in crates/titler/fonts). A character no face of the asked-for family has is
//! drawn from the first that has it: the built-in Noto faces, then any face on the
//! machine; one none has is a .notdef box, counted and said.

use std::collections::HashMap;
use std::sync::{Arc, Mutex, OnceLock};

/// The built-in faces, (name, bytes).
pub const BUILT_IN: &[(&str, &[u8])] = &[
    ("Inter", include_bytes!("../fonts/Inter.ttf")),
    ("Inter Italic", include_bytes!("../fonts/Inter-Italic.ttf")),
    ("Source Serif 4", include_bytes!("../fonts/SourceSerif4.ttf")),
    ("Barlow Condensed", include_bytes!("../fonts/BarlowCondensed-Regular.ttf")),
    ("Barlow Condensed Bold", include_bytes!("../fonts/BarlowCondensed-Bold.ttf")),
    ("JetBrains Mono", include_bytes!("../fonts/JetBrainsMono.ttf")),
    ("Caveat", include_bytes!("../fonts/Caveat.ttf")),
    ("Anton", include_bytes!("../fonts/Anton-Regular.ttf")),
    ("Noto Sans", include_bytes!("../fonts/NotoSans.ttf")),
    ("Noto Sans Arabic", include_bytes!("../fonts/NotoSansArabic.ttf")),
    ("Noto Sans Hebrew", include_bytes!("../fonts/NotoSansHebrew.ttf")),
    ("Noto Sans Devanagari", include_bytes!("../fonts/NotoSansDevanagari.ttf")),
];

/// Tried in turn for a character the asked-for face lacks, before the machine's fonts.
pub const FALLBACK: &[&str] = &["Noto Sans", "Noto Sans Arabic", "Noto Sans Hebrew", "Noto Sans Devanagari", "Inter"];

pub const DEFAULT_FAMILY: &str = "Inter";

static DB: OnceLock<fontdb::Database> = OnceLock::new();
static DATA: OnceLock<Mutex<HashMap<fontdb::ID, (Arc<Vec<u8>>, u32)>>> = OnceLock::new();

/// The built-in faces only (`system` false: what the checks use, so they read the same
/// everywhere), or with the machine's fonts too: made once.
pub fn db() -> &'static fontdb::Database {
    DB.get_or_init(|| {
        let mut db = fontdb::Database::new();
        for (_, bytes) in BUILT_IN {
            db.load_font_data(bytes.to_vec());
        }
        if std::env::var_os("EDITBRAIN_TITLER_NO_SYSTEM_FONTS").is_none() {
            db.load_system_fonts();
        }
        db
    })
}

/// A face's bytes and index in its file.
pub fn data(id: fontdb::ID) -> Option<(Arc<Vec<u8>>, u32)> {
    let cache = DATA.get_or_init(|| Mutex::new(HashMap::new()));
    if let Some(d) = cache.lock().ok()?.get(&id) {
        return Some(d.clone());
    }
    let got = db().with_face_data(id, |bytes, index| (Arc::new(bytes.to_vec()), index))?;
    cache.lock().ok()?.insert(id, got.clone());
    Some(got)
}

/// The face for a family, weight and style ("normal" or "italic"), the nearest there is;
/// None if the family isn't here at all.
pub fn face(family: &str, weight: u16, style: &str) -> Option<fontdb::ID> {
    let fam = [fontdb::Family::Name(family)];
    let q = fontdb::Query {
        families: &fam,
        weight: fontdb::Weight(weight),
        stretch: fontdb::Stretch::Normal,
        style: if style == "italic" { fontdb::Style::Italic } else { fontdb::Style::Normal },
    };
    db().query(&q)
}

static HAS: OnceLock<Mutex<HashMap<(fontdb::ID, char), bool>>> = OnceLock::new();

/// Whether face `id` has a glyph for `c` (asked once for each, then kept).
pub fn has(id: fontdb::ID, c: char) -> bool {
    let cache = HAS.get_or_init(|| Mutex::new(HashMap::new()));
    if let Some(&v) = cache.lock().ok().as_ref().and_then(|m| m.get(&(id, c))) {
        return v;
    }
    let Some((bytes, index)) = data(id) else { return false };
    let v = ttf_parser::Face::parse(&bytes, index).ok().and_then(|f| f.glyph_index(c)).is_some();
    if let Ok(mut m) = cache.lock() {
        m.insert((id, c), v);
    }
    v
}

/// The chain a family's text is drawn from: its face, the built-in fallbacks, then every
/// other face here.
pub fn chain(family: &str, weight: u16, style: &str) -> Vec<fontdb::ID> {
    let mut out = Vec::new();
    if let Some(id) = face(family, weight, style) {
        out.push(id);
    }
    for f in FALLBACK {
        if let Some(id) = face(f, weight, style)
            && !out.contains(&id)
        {
            out.push(id);
        }
    }
    out
}

/// The face in `chain` (then any on the machine) that has `c`, or the chain's first.
pub fn for_char(chain: &[fontdb::ID], c: char) -> Option<fontdb::ID> {
    if let Some(id) = chain.iter().copied().find(|&id| has(id, c)) {
        return Some(id);
    }
    db().faces().map(|f| f.id).find(|&id| has(id, c)).or_else(|| chain.first().copied())
}

/// The families a title can use: [(family, [styles as "weight italic?"])], sorted.
pub fn families() -> Vec<(String, Vec<String>)> {
    let mut by: std::collections::BTreeMap<String, Vec<String>> = Default::default();
    for f in db().faces() {
        if let Some((name, _)) = f.families.first() {
            let st = format!("{}{}", f.weight.0, if f.style == fontdb::Style::Italic { " italic" } else { "" });
            let e = by.entry(name.clone()).or_default();
            if !e.contains(&st) {
                e.push(st);
            }
        }
    }
    by.into_iter().collect()
}
