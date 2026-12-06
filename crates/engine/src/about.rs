//! ABOUT THIS LIBRARY.txt in each library part: what the folder is, for anyone looking in
//! it without editbrain. Rewritten by the engine when the part is made and after ingest
//! into it; never read back as the truth (the catalogs are).

use std::path::Path;

use anyhow::Result;

pub const FILE: &str = "ABOUT THIS LIBRARY.txt";

/// Write the part in `dir` (one of library `library`'s parts, `parts`) its file:
/// `projects` are those using the library, (name, path, saved).
pub fn write(dir: &Path, library: &str, parts: &[crate::libraries::Part], projects: &[(String, String, String)]) -> Result<()> {
    let me = parts.iter().find(|p| p.dir == dir);
    let g = crate::libraries::glance(dir);
    let name = g.as_ref().and_then(|g| g.info.get("project_name").cloned()).unwrap_or_else(|| "a library".into());
    let mut t = String::new();
    t += "This folder is part of an editbrain library. Don't move, rename or delete the files\n";
    t += "in it by hand: use the Project media tab in editbrain (Bin > Project media), which\n";
    t += "keeps every project that uses them working. editbrain writes this file itself;\n";
    t += "changing it changes nothing.\n\n";
    t += &format!("Library: {name}\nLibrary id: {library}\n");
    if let Some(p) = me {
        t += &format!("This part: {} of {} (id {}), written by {}\n", parts.iter().position(|q| q.dir == p.dir).map_or(1, |i| i + 1), parts.len(), p.id, p.machine.as_deref().unwrap_or("any machine"));
    }
    if let Some(g) = &g {
        // (a big library's size is added up aside, and not known at first)
        let size = if g.bytes > 0 || g.files == 0 { format!(", {:.1} GB", g.bytes as f64 / 1e9) } else { String::new() };
        t += &format!("Holds: {} file{}{size}\n", g.files, if g.files == 1 { "" } else { "s" });
    }
    let outside = crate::libraries::outside(parts);
    if !outside.is_empty() {
        let n: usize = outside.values().map(Vec::len).sum();
        t += &format!("\nNOT IN THIS FOLDER: {n} file{} this library uses where {} (never copied in).\n", if n == 1 { "" } else { "s" }, if n == 1 { "it is" } else { "they are" });
        t += "A copy of this folder alone is not the whole library. They are in:\n";
        for (folder, files) in &outside {
            t += &format!("  {} ({})\n", folder.display(), files.len());
        }
        t += "The Project media tab's Bring into the library copies them in.\n";
    }
    let others: Vec<_> = parts.iter().filter(|p| p.dir != dir).collect();
    if !others.is_empty() {
        t += "\nIts other parts, where last seen:\n";
        for p in others {
            t += &format!("  {} (by {}): {}{}\n", p.dir.file_name().map(|n| n.to_string_lossy().into_owned()).unwrap_or_default(), p.machine.as_deref().unwrap_or("any machine"), p.dir.display(), if p.online { "" } else { " (not there now)" });
        }
    }
    if !projects.is_empty() {
        t += "\nProjects using it:\n";
        for (n, path, saved) in projects {
            t += &format!("  {n}: {path}{}\n", if saved.is_empty() { String::new() } else { format!(", saved {saved}") });
        }
    }
    if dir.join(crate::automask::MATTES).is_dir() {
        t += "\nIts mattes folder holds automatic masks made in editbrain (a picture a frame, and frozen\n";
        t += "ones): projects play them from there. They are work, not a cache: keep them with the media.\n";
    }
    if dir.join(crate::word_index::PUBLISHED_DIR).is_dir() {
        t += "\nIts index folder holds what editbrain has worked out of the transcripts (where each word is\n";
        t += "said, how many words each has), put there so that another machine need not read them all.\n";
        t += "It can be deleted: it is made again.\n";
    }
    t += &format!("\nWritten {} by {}.\n", now(), crate::machine::this().name);
    let tmp = dir.join(format!(".{FILE}.part"));
    std::fs::write(&tmp, t)?;
    std::fs::rename(&tmp, dir.join(FILE))?;
    Ok(())
}

/// The time now, as people read it.
fn now() -> String {
    date(std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).map_or(0, |d| d.as_secs()) as i64)
}

/// Seconds since 1970 as people read them, in this machine's time zone.
pub fn date(secs: i64) -> String {
    let Some(t) = platform::time::local(secs) else {
        return format!("{secs} s since 1970");
    };
    format!("{:04}-{:02}-{:02} {:02}:{:02} {}", t.year, t.month, t.day, t.hour, t.minute, t.zone).trim_end().to_string()
}
