//! The files a project is kept in, beside its project file (`MyFilm.ebp`): a folder
//! `MyFilm Bins` holding a file for each bin (`Dailies_3f9a21c004.ebb`) and each
//! sequence (`Reel 1_3f9a21c00a.ebs`), named once by what they were called and their id
//! (renaming a bin never renames its file), and `History`, each person's undo steps.
//!
//! A bin or sequence file is JSON, written whole: to a file beside it, synced, then put
//! in its place in one step, so a reader (another machine) never sees half of one.

use std::collections::BTreeMap;
use std::path::{Path, PathBuf};
use std::time::SystemTime;

use serde::{Deserialize, Serialize};
use timeline::units::{Content, Unit};

pub const BIN_EXT: &str = "ebb";
pub const SEQUENCE_EXT: &str = "ebs";
pub const HISTORY_EXT: &str = "ebh";
const MARKER: &str = "project.json";

/// The folder of a project's bins, sequences and history.
pub fn folder(project: &Path) -> PathBuf {
    let stem = project.file_stem().map(|s| s.to_string_lossy().into_owned()).unwrap_or_default();
    project.with_file_name(format!("{stem} Bins"))
}

pub fn history_dir(folder: &Path) -> PathBuf {
    folder.join("History")
}

/// A file's size and change time: what says someone wrote it.
pub type Stamp = Option<(u64, SystemTime)>;

pub fn stamp(path: &Path) -> Stamp {
    let m = std::fs::metadata(path).ok()?;
    Some((m.len(), m.modified().ok()?))
}

/// A bin's or sequence's name as part of its file's name, by the rule every name editbrain
/// makes follows (ingest::names::file_name, which the engine's tests hold this to): each
/// reserved or control character becomes `-`, a leading dot and trailing spaces and dots
/// go, a device name gets `-` after it; cut to 60 letters, and to 180 bytes.
pub fn sanitize(name: &str) -> String {
    const RESERVED: &[char] = &['/', '\\', ':', '*', '?', '"', '<', '>', '|'];
    const DEVICES: &[&str] = &["CON", "PRN", "AUX", "NUL", "COM1", "COM2", "COM3", "COM4", "COM5", "COM6", "COM7", "COM8", "COM9", "LPT1", "LPT2", "LPT3", "LPT4", "LPT5", "LPT6", "LPT7", "LPT8", "LPT9"];
    let mut s: String = name.chars().map(|c| if RESERVED.contains(&c) || c.is_control() { '-' } else { c }).take(60).collect();
    // And to MOST bytes: 60 letters of four bytes each, with the id, the extension and
    // `.part` after them, were past the 255 bytes a file's name may have.
    const MOST: usize = 180;
    if s.len() > MOST {
        let mut end = MOST;
        while !s.is_char_boundary(end) {
            end -= 1;
        }
        s.truncate(end);
    }
    s = s.trim().trim_start_matches('.').to_string();
    while s.ends_with(' ') || s.ends_with('.') {
        s.pop();
    }
    if s.is_empty() {
        return "untitled".into();
    }
    if DEVICES.iter().any(|d| d.eq_ignore_ascii_case(&s)) {
        s.push('-');
    }
    s
}

/// The file a new bin or sequence is given: its name, then its id.
pub fn file_name(unit: Unit, name: &str) -> String {
    match unit {
        Unit::Bin(id) => format!("{}_{id:x}.{BIN_EXT}", sanitize(name)),
        Unit::Sequence(id) => format!("{}_{id:x}.{SEQUENCE_EXT}", sanitize(name)),
        Unit::Project => unreachable!("the project's own unit is in the project file"),
    }
}

/// The bin or sequence a file is, by its name (file_name's), without reading it.
pub fn unit_named(path: &Path) -> Option<Unit> {
    let ext = path.extension()?.to_str()?;
    let stem = path.file_stem()?.to_str()?;
    let id = u64::from_str_radix(stem.rsplit_once('_')?.1, 16).ok()?;
    match ext {
        BIN_EXT => Some(Unit::Bin(id)),
        SEQUENCE_EXT => Some(Unit::Sequence(id)),
        _ => None,
    }
}

/// The key a unit's index row is kept under: "bin-<hex id>", "sequence-<hex id>".
pub fn unit_key(unit: Unit) -> String {
    match unit {
        Unit::Bin(id) => format!("bin-{id:x}"),
        Unit::Sequence(id) => format!("sequence-{id:x}"),
        Unit::Project => "project".into(),
    }
}

pub fn unit_of_key(key: &str) -> Option<Unit> {
    let (kind, hex) = key.split_once('-')?;
    let id = u64::from_str_radix(hex, 16).ok()?;
    match kind {
        "bin" => Some(Unit::Bin(id)),
        "sequence" => Some(Unit::Sequence(id)),
        _ => None,
    }
}

#[derive(Serialize, Deserialize)]
struct UnitFile {
    /// "bin" or "sequence".
    editbrain: String,
    format: u32,
    id: u64,
    /// The project's own id.
    project: String,
    /// Who wrote it last.
    by: String,
    content: Content,
}

/// Write a bin's or sequence's file: beside it first, synced, then in its place.
pub fn write_unit(path: &Path, unit: Unit, project: &str, by: &str, content: &Content) -> std::io::Result<()> {
    let (kind, id) = match unit {
        Unit::Bin(id) => ("bin", id),
        Unit::Sequence(id) => ("sequence", id),
        Unit::Project => return Err(std::io::Error::other("the project's own unit is in the project file")),
    };
    let f = UnitFile { editbrain: kind.into(), format: 1, id, project: project.into(), by: by.into(), content: content.clone() };
    let text = serde_json::to_vec(&f).map_err(std::io::Error::other)?;
    write_whole_if(path, &text, None).map(|_| ())
}

/// write_unit, for a file read a moment ago when its stamp was `read_as`: put in place
/// only if the file is still that one (Ok(false) if someone wrote it meanwhile: read it
/// again), so what another machine wrote between the reading and the writing isn't lost.
pub fn write_unit_if(path: &Path, unit: Unit, project: &str, by: &str, content: &Content, read_as: Stamp) -> std::io::Result<bool> {
    let (kind, id) = match unit {
        Unit::Bin(id) => ("bin", id),
        Unit::Sequence(id) => ("sequence", id),
        Unit::Project => return Err(std::io::Error::other("the project's own unit is in the project file")),
    };
    let f = UnitFile { editbrain: kind.into(), format: 1, id, project: project.into(), by: by.into(), content: content.clone() };
    let text = serde_json::to_vec(&f).map_err(std::io::Error::other)?;
    write_whole_if(path, &text, Some(read_as))
}

/// Write a file beside `path`, sync it, then put it in its place.
pub fn write_whole(path: &Path, data: &[u8]) -> std::io::Result<()> {
    write_whole_if(path, data, None).map(|_| ())
}

/// write_whole; with `still`, put in place only if `path`'s stamp is still that, looked
/// at once the new file is written and synced (Ok(false), nothing changed, if not).
fn write_whole_if(path: &Path, data: &[u8], still: Option<Stamp>) -> std::io::Result<bool> {
    use std::io::Write;
    let name = path.file_name().map(|n| n.to_string_lossy().into_owned()).unwrap_or_default();
    // A name of this process's and this write's own: two machines (or two threads here)
    // writing the same file never share the one being written.
    static N: std::sync::atomic::AtomicU64 = std::sync::atomic::AtomicU64::new(0);
    let t = SystemTime::now().duration_since(SystemTime::UNIX_EPOCH).map_or(0, |d| d.subsec_nanos());
    let tmp = path.with_file_name(format!(".{name}.{}-{}-{t:x}.part", std::process::id(), N.fetch_add(1, std::sync::atomic::Ordering::Relaxed)));
    let made = (|| {
        let mut f = std::fs::File::create(&tmp)?;
        f.write_all(data)?;
        f.sync_all()?;
        drop(f);
        if still.is_some_and(|st| stamp(path) != st) {
            return Ok(false);
        }
        std::fs::rename(&tmp, path).map(|_| true)
    })();
    if !matches!(made, Ok(true)) {
        let _ = std::fs::remove_file(&tmp);
    }
    made
}

/// A bin's or sequence's file read back: which it is, and what it holds.
pub fn read_unit(path: &Path) -> Result<(Unit, Content), String> {
    let text = std::fs::read(path).map_err(|e| format!("{}: {e}", path.display()))?;
    let f: UnitFile = serde_json::from_slice(&text).map_err(|e| format!("{}: {e}", path.display()))?;
    let unit = match f.editbrain.as_str() {
        "bin" => Unit::Bin(f.id),
        "sequence" => Unit::Sequence(f.id),
        other => return Err(format!("{}: not a bin or sequence ({other})", path.display())),
    };
    Ok((unit, f.content))
}

/// The bin and sequence files in a project's folder (none if it can't be listed).
pub fn list(folder: &Path) -> Vec<PathBuf> {
    try_list(folder).unwrap_or_default()
}

/// The bin and sequence files in a project's folder, or why it couldn't be listed: an
/// entry that can't be read fails the whole listing, so a folder on a network share that
/// answers badly once is never taken for one whose files have gone.
pub fn try_list(folder: &Path) -> std::io::Result<Vec<PathBuf>> {
    let rd = std::fs::read_dir(folder)?;
    let entries = rd.collect::<std::io::Result<Vec<_>>>()?;
    let mut out: Vec<PathBuf> = entries
        .into_iter()
        .map(|e| e.path())
        .filter(|p| p.extension().is_some_and(|x| x == BIN_EXT || x == SEQUENCE_EXT))
        .filter(|p| !p.file_name().is_some_and(|n| n.to_string_lossy().starts_with('.')))
        .collect();
    out.sort();
    Ok(out)
}

/// Make the folder for the project whose id is `uid`, or take the one there. One left
/// by another project (its file deleted and a new one made in its place) is set aside
/// as "MyFilm Bins (old)", never deleted.
pub fn claim_folder(folder: &Path, uid: &str, fresh: bool) -> std::io::Result<()> {
    let marker = folder.join(MARKER);
    if folder.exists() {
        let theirs = std::fs::read_to_string(&marker).ok().and_then(|t| serde_json::from_str::<serde_json::Value>(&t).ok()).and_then(|v| v["project"].as_str().map(String::from));
        let ours = match &theirs {
            Some(t) => t == uid,
            None => !fresh,
        };
        if !ours {
            set_aside(folder)?;
        }
    }
    std::fs::create_dir_all(history_dir(folder))?;
    if !marker.exists() {
        write_whole(&marker, serde_json::json!({"project": uid}).to_string().as_bytes())?;
    }
    Ok(())
}

fn set_aside(folder: &Path) -> std::io::Result<()> {
    let name = folder.file_name().map(|n| n.to_string_lossy().into_owned()).unwrap_or_default();
    for n in 1.. {
        let to = folder.with_file_name(if n == 1 { format!("{name} (old)") } else { format!("{name} (old {n})") });
        if !to.exists() {
            eprintln!("project: {} belongs to another project; set aside as {}", folder.display(), to.display());
            return std::fs::rename(folder, to);
        }
    }
    unreachable!()
}

/// Whose undo steps a history file holds, held by this engine while it has the project
/// open: a second engine of the same person takes the next name.
pub struct HistoryLock(PathBuf);

impl Drop for HistoryLock {
    fn drop(&mut self) {
        let _ = std::fs::remove_file(&self.0);
    }
}

fn alive(pid: u32) -> bool {
    platform::process::alive(pid)
}

/// The history file for `who` in a project's folder, and the lock that holds it.
pub fn history(folder: &Path, who: &str) -> std::io::Result<(PathBuf, HistoryLock)> {
    let dir = history_dir(folder);
    std::fs::create_dir_all(&dir)?;
    let who = sanitize(who);
    for n in 1.. {
        let name = if n == 1 { who.clone() } else { format!("{who}-{n}") };
        let path = dir.join(format!("{name}.{HISTORY_EXT}"));
        let lock = dir.join(format!("{name}.{HISTORY_EXT}.lock"));
        let held = std::fs::read_to_string(&lock).ok().and_then(|t| t.trim().parse::<u32>().ok()).is_some_and(|pid| pid != std::process::id() && alive(pid));
        if !held {
            std::fs::write(&lock, std::process::id().to_string())?;
            return Ok((path, HistoryLock(lock)));
        }
    }
    unreachable!()
}

/// Copy a project's folder to the folder of a copy of the project at `to`: its bins and
/// sequences, and the history files (each with `copy`, which copies a database whole).
pub fn copy_folder(from: &Path, to: &Path, copy: &dyn Fn(&Path, &Path) -> std::io::Result<()>) -> std::io::Result<()> {
    let (src, dst) = (folder(from), folder(to));
    if !src.exists() {
        return Ok(());
    }
    if dst.exists() {
        return Err(std::io::Error::other(format!("{} already exists", dst.display())));
    }
    std::fs::create_dir_all(history_dir(&dst))?;
    for p in list(&src) {
        std::fs::copy(&p, dst.join(p.file_name().unwrap()))?;
    }
    if let Ok(m) = std::fs::read(src.join(MARKER)) {
        std::fs::write(dst.join(MARKER), m)?;
    }
    if let Ok(rd) = std::fs::read_dir(history_dir(&src)) {
        for p in rd.filter_map(|e| e.ok()).map(|e| e.path()).filter(|p| p.extension().is_some_and(|x| x == HISTORY_EXT)) {
            copy(&p, &history_dir(&dst).join(p.file_name().unwrap()))?;
        }
    }
    Ok(())
}

/// What `disk` becomes with the change from `base` to `new` made to it, thing by thing:
/// another machine changed the project file since `base` was read.
pub fn merge(disk: &Content, base: &Content, new: &Content) -> Content {
    fn map<V: Clone + PartialEq>(disk: &BTreeMap<u64, V>, base: &BTreeMap<u64, V>, new: &BTreeMap<u64, V>) -> BTreeMap<u64, V> {
        let mut out = disk.clone();
        for (id, v) in new {
            if base.get(id) != Some(v) {
                out.insert(*id, v.clone());
            }
        }
        for id in base.keys() {
            if !new.contains_key(id) {
                out.remove(id);
            }
        }
        out
    }
    let mut props = disk.props.clone();
    for (k, v) in &new.props {
        if base.props.get(k) != Some(v) {
            props.insert(k.clone(), v.clone());
        }
    }
    for k in base.props.keys() {
        if !new.props.contains_key(k) {
            props.remove(k);
        }
    }
    Content {
        props,
        objects: map(&disk.objects, &base.objects, &new.objects),
        sequences: map(&disk.sequences, &base.sequences, &new.sequences),
        annotations: map(&disk.annotations, &base.annotations, &new.annotations),
        relationships: map(&disk.relationships, &base.relationships, &new.relationships),
        copies: map(&disk.copies, &base.copies, &new.copies),
    }
}
