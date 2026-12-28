//! The system's Trash: Finder's on macOS (platform::finder_trash), the Recycle Bin on
//! Windows, and on Linux the desktop Trash (the freedesktop.org Trash specification), so a deleted project
//! or media file can be put back from the file manager until the Trash is emptied.
//! A file on the home folder's drive goes to `~/.local/share/Trash`; one on another
//! drive to that drive's `.Trash/<uid>` if the drive has one set up, else to
//! `.Trash-<uid>` at its top, so nothing is copied across drives.
//!
//! On Windows it is the Recycle Bin (platform::recycle), where a volume has one. A volume
//! without one (a network drive, the NAS, a LucidLink filespace), where Windows would delete
//! for good, gets a Trash folder of its own at its top, as Linux's drives do:
//! `.Trash-<user>` (the login's name, the folder hidden), with the same `files` and `info`
//! and the same `.trashinfo` records, so Linux's file managers read it too.

use text::tx;
use anyhow::{Context, Result, anyhow, bail};
use std::fs;
use std::path::{Path, PathBuf};

/// Move `path` (a file or a folder) into the Recycle Bin, or the volume's own Trash folder
/// where it has no Recycle Bin; returns where it went.
#[cfg(windows)]
fn put_here(path: &Path) -> Result<PathBuf> {
    match platform::recycle::put(path) {
        Ok(to) => Ok(to),
        Err(e) if e.kind() == std::io::ErrorKind::Unsupported => {
            let path = std::path::absolute(path)?;
            fs::symlink_metadata(&path).with_context(|| format!("{}", path.display()))?;
            let top = platform::fs::volume_root(&path).ok_or_else(|| anyhow!(tx!("{path}: the volume it is on can't be told", path = path.display())))?;
            let user = ingest::names::file_name(&platform::user::name().unwrap_or_default(), "user");
            let trash = top.join(format!(".Trash-{user}"));
            fs::create_dir_all(&trash).with_context(|| tx!("making the Trash folder {trash}", trash = trash.display()))?;
            platform::fs::set_hidden(&trash);
            put_in(&trash, Some(&top), &path)
        }
        Err(e) => Err(e).with_context(|| tx!("moving {path} to the Recycle Bin", path = path.display())),
    }
}

/// Move `path` (a file or a folder) into Finder's Trash (platform::finder_trash), where it
/// shows and can be put back; returns where it went. A volume with no Trash (many network
/// shares) gets a Trash folder of its own at its top, as on Windows: `.Trash-<uid>`, with
/// the same `files` and `info` and `.trashinfo` records. Nothing is deleted for good.
#[cfg(target_os = "macos")]
fn put_here(path: &Path) -> Result<PathBuf> {
    match platform::finder_trash::put(path) {
        Ok(to) => Ok(to),
        Err(e) if e.kind() == std::io::ErrorKind::Unsupported => {
            let path = std::path::absolute(path)?;
            let meta = fs::symlink_metadata(&path).with_context(|| format!("{}", path.display()))?;
            let top = top_of(&path, dev(&meta)?)?;
            put_in(&top.join(format!(".Trash-{}", platform::user::uid())), Some(&top), &path)
        }
        Err(e) => Err(anyhow!(e)),
    }
}

/// Move `path` (a file or a folder) into the Trash; returns where it went.
#[cfg(not(any(windows, target_os = "macos")))]
fn put_here(path: &Path) -> Result<PathBuf> {
    let path = std::path::absolute(path)?;
    let meta = fs::symlink_metadata(&path).with_context(|| format!("{}", path.display()))?;
    let (trash, top) = trash_for(&path, dev(&meta)?)?;
    put_in(&trash, top.as_deref(), &path)
}

/// Move `path` (a file or a folder) into this system's Trash (`put_here`); returns where it
/// went. In a check run (EDITBRAIN_CHECKS set, with the checks' own EDITBRAIN_CONFIG) that
/// is also written to `<EDITBRAIN_CONFIG>/trashed.txt`, a line each, so the run takes out of
/// the Trash exactly what its checks put there (python/checks_trash.py, which removes only
/// what lies inside a Trash). A user's engine never writes it.
pub fn put(path: &Path) -> Result<PathBuf> {
    let to = put_here(path)?;
    if let (Some(_), Some(config)) = (std::env::var_os("EDITBRAIN_CHECKS"), std::env::var_os("EDITBRAIN_CONFIG").filter(|c| !c.is_empty())) {
        use std::io::Write;
        let list = PathBuf::from(config).join("trashed.txt");
        if let Ok(mut f) = fs::OpenOptions::new().create(true).append(true).open(&list) {
            let _ = writeln!(f, "{}", to.display());
        }
    }
    Ok(to)
}

/// Move `path` into the Trash folder `trash` (its `files`, its record in `info`), on either
/// system: named as it was, or `.2`, `.3` on, where that name is taken; its record saying
/// where it was, from `top` (a drive's own Trash) or whole (the home Trash), and when. Only
/// the move itself failing is an error, saying why; its record is then taken back.
pub(crate) fn put_in(trash: &Path, top: Option<&Path>, path: &Path) -> Result<PathBuf> {
    let (files, info) = (trash.join("files"), trash.join("info"));
    fs::create_dir_all(&files)?;
    fs::create_dir_all(&info)?;
    let name = path.file_name().ok_or_else(|| anyhow!(tx!("{path} has no name", path = path.display())))?.to_string_lossy().into_owned();
    // A name not used in the Trash yet, claimed by making its info file.
    let mut n = 1;
    let (to, info_file) = loop {
        let candidate = if n == 1 { name.clone() } else { format!("{name}.{n}") };
        let i = info.join(format!("{candidate}.trashinfo"));
        match fs::OpenOptions::new().write(true).create_new(true).open(&i) {
            Ok(mut f) => {
                use std::io::Write;
                // A drive's own Trash names files from the drive's top.
                let shown = top.and_then(|t| platform::paths::strip_prefix(path, t)).map_or(path.to_path_buf(), Path::to_path_buf);
                write!(f, "[Trash Info]\nPath={}\nDeletionDate={}\n", escape(&shown), now_local())?;
                break (files.join(&candidate), i);
            }
            Err(e) if e.kind() == std::io::ErrorKind::AlreadyExists && n < 10_000 => n += 1,
            Err(e) => return Err(e).with_context(|| format!("{}", i.display())),
        }
    };
    if let Err(e) = fs::rename(&path, &to) {
        let _ = fs::remove_file(&info_file);
        bail!(tx!("moving {path} to the Trash: {e}", path = path.display()));
    }
    Ok(to)
}

/// The freedesktop home Trash (Linux): on Windows and macOS the system's own takes things.
#[cfg(not(any(windows, target_os = "macos")))]
pub(crate) fn home_trash() -> Result<PathBuf> {
    anyhow::ensure!(!platform::paths::home().as_os_str().is_empty() || std::env::var_os("XDG_DATA_HOME").is_some(), tx!("no HOME"));
    Ok(platform::paths::data_home().join("Trash"))
}

#[cfg(not(windows))]
/// The drive a file is on (the freedesktop.org Trash, which this is, goes by drives).
fn dev(m: &fs::Metadata) -> Result<u64> {
    platform::fs::device(m).ok_or_else(|| anyhow!(tx!("the Trash isn't available on this system yet")))
}

#[cfg(not(any(windows, target_os = "macos")))]
/// The Trash for a file on drive `dev`, and that drive's top unless it is the home Trash.
fn trash_for(path: &Path, dev: u64) -> Result<(PathBuf, Option<PathBuf>)> {
    let home = home_trash()?;
    let home_dev = self::dev(&fs::metadata(home.ancestors().find(|a| a.exists()).unwrap_or(Path::new("/")))?)?;
    if dev == home_dev {
        return Ok((home, None));
    }
    let top = top_of(path, dev)?;
    let uid = platform::user::uid();
    // A drive's shared .Trash: a sticky folder, not a link; each user's own inside.
    let shared = top.join(".Trash");
    if let Ok(m) = fs::symlink_metadata(&shared)
        && m.is_dir()
        && platform::fs::sticky(&m)
    {
        return Ok((shared.join(uid.to_string()), Some(top)));
    }
    Ok((top.join(format!(".Trash-{uid}")), Some(top)))
}

#[cfg(not(windows))]
/// The top folder of the drive `path` is on.
fn top_of(path: &Path, dev: u64) -> Result<PathBuf> {
    let mut top = path.parent().unwrap_or(Path::new("/")).to_path_buf();
    while let Some(up) = top.parent() {
        if self::dev(&fs::metadata(up)?)? != dev {
            break;
        }
        top = up.to_path_buf();
    }
    Ok(top)
}

/// Percent-escaped as a URL path, as the specification asks: separated by `/` on every
/// system (Windows' `\` turned round), each byte of the name's UTF-8 not plain escaped.
fn escape(p: &Path) -> String {
    #[cfg(windows)]
    let bytes = p.to_string_lossy().replace('\\', "/").into_bytes();
    #[cfg(not(windows))]
    let bytes = p.as_os_str().as_encoded_bytes().to_vec();
    let mut out = String::new();
    for b in &bytes {
        match b {
            b'A'..=b'Z' | b'a'..=b'z' | b'0'..=b'9' | b'/' | b'-' | b'_' | b'.' | b'~' => out.push(*b as char),
            _ => out.push_str(&format!("%{b:02X}")),
        }
    }
    out
}

pub(crate) fn now_local() -> String {
    let secs = platform::time::now_secs();
    match platform::time::local(secs) {
        Some(t) => format!("{:04}-{:02}-{:02}T{:02}:{:02}:{:02}", t.year, t.month, t.day, t.hour, t.minute, t.second),
        None => format!("{secs}"),
    }
}

#[cfg(all(test, not(any(windows, target_os = "macos"))))]
mod tests {
    use super::*;

    #[test]
    fn into_the_home_trash_and_named_where_it_was() {
        let dir = std::env::temp_dir().join(format!("eb-trash-{}", std::process::id()));
        let _ = fs::remove_dir_all(&dir);
        fs::create_dir_all(&dir).unwrap();
        // SAFETY: the test sets its own Trash before anything reads it.
        unsafe { std::env::set_var("XDG_DATA_HOME", dir.join("data")) };
        let f = dir.join("a project.ebp");
        fs::write(&f, b"x").unwrap();
        // put_here, not put: this Trash is the test's own and goes with it, so nothing of
        // it is listed for a check run to take out.
        let to = put_here(&f).unwrap();
        assert!(!f.exists() && to.exists());
        let info = fs::read_to_string(dir.join("data/Trash/info/a project.ebp.trashinfo")).unwrap();
        assert!(info.contains(&format!("Path={}", escape(&f))) && info.contains("%20"), "{info}");
        fs::write(&f, b"y").unwrap();
        let again = put_here(&f).unwrap();
        assert!(again.ends_with("a project.ebp.2"), "{}", again.display());
        let _ = fs::remove_dir_all(&dir);
    }
}

#[cfg(all(test, windows))]
mod windows_tests {
    use super::*;

    /// A volume's own Trash folder, as one without a Recycle Bin gets: the file moved into
    /// `files`, its record in `info` naming it from the top with `/`, escaped, and a second
    /// of the same name `.2`.
    #[test]
    fn into_a_volumes_own_trash_folder() {
        let top = std::env::temp_dir().join(format!("eb-trash-top-{}", std::process::id()));
        let _ = fs::remove_dir_all(&top);
        fs::create_dir_all(top.join("Day 1")).unwrap();
        let trash = top.join(".Trash-test");
        let f = top.join("Day 1").join("a project.ebp");
        fs::write(&f, b"x").unwrap();
        let to = put_in(&trash, Some(&top), &f).unwrap();
        assert!(!f.exists() && to == trash.join("files").join("a project.ebp"), "{}", to.display());
        let info = fs::read_to_string(trash.join("info").join("a project.ebp.trashinfo")).unwrap();
        assert!(info.starts_with("[Trash Info]\nPath=Day%201/a%20project.ebp\nDeletionDate="), "{info}");
        fs::write(&f, b"y").unwrap();
        let again = put_in(&trash, Some(&top), &f).unwrap();
        assert!(again.ends_with("a project.ebp.2"), "{}", again.display());
        // A move that can't be made says why, and leaves no record.
        let gone = top.join("not there.ebp");
        let e = put_in(&trash, Some(&top), &gone).unwrap_err();
        assert!(format!("{e:#}").contains("moving") && !trash.join("info").join("not there.ebp.trashinfo").exists(), "{e:#}");
        let _ = fs::remove_dir_all(&top);
    }

    /// On a network drive, if one is mapped here: no Recycle Bin, so its own Trash folder at
    /// its top, hidden. Skipped, saying so, where there's none (as on CI). Takes out what it
    /// put there.
    #[test]
    fn a_network_drive_gets_its_own_trash() {
        let Some(drive) = ('D'..='Z').map(|l| PathBuf::from(format!("{l}:\\"))).find(|d| platform::fs::on_network(d) && d.is_dir())
        else {
            eprintln!("skipped: no network drive mapped here");
            return;
        };
        let user = ingest::names::file_name(&platform::user::name().unwrap_or_default(), "user");
        let trash = drive.join(format!(".Trash-{user}"));
        let made = !trash.exists();
        let f = drive.join(format!("eb-trash-check-{}.txt", std::process::id()));
        fs::write(&f, b"editbrain trash check").unwrap();
        let to = put(&f).unwrap();
        assert!(!f.exists() && to.starts_with(trash.join("files")), "{}", to.display());
        let name = to.file_name().unwrap().to_string_lossy().into_owned();
        let record = trash.join("info").join(format!("{name}.trashinfo"));
        let info = fs::read_to_string(&record).unwrap();
        assert!(info.contains(&format!("Path=eb-trash-check-{}.txt", std::process::id())), "{info}");
        let hidden = {
            use std::os::windows::fs::MetadataExt;
            fs::metadata(&trash).unwrap().file_attributes() & 0x2 != 0
        };
        assert!(hidden, "{} hidden", trash.display());
        fs::remove_file(&to).unwrap();
        fs::remove_file(&record).unwrap();
        if made {
            let _ = fs::remove_dir(trash.join("files"));
            let _ = fs::remove_dir(trash.join("info"));
            let _ = fs::remove_dir(&trash);
        }
    }
}

#[cfg(all(test, target_os = "macos"))]
mod mac_tests {
    use super::*;

    /// Put in Finder's Trash: there at the path reported, gone from where it was. (Taken out
    /// of the Trash again after, so a test run leaves nothing there.)
    #[test]
    fn into_finders_trash_at_the_path_said() {
        let dir = std::env::temp_dir().join(format!("eb-mac-trash-{}", std::process::id()));
        let _ = fs::remove_dir_all(&dir);
        fs::create_dir_all(&dir).unwrap();
        let f = dir.join("a project.ebp");
        fs::write(&f, b"x").unwrap();
        let to = put(&f).unwrap();
        let there = to.exists();
        let _ = fs::remove_file(&to);
        let _ = fs::remove_dir_all(&dir);
        assert!(!f.exists() && there, "{} to {}", f.display(), to.display());
        assert!(to.components().any(|c| c.as_os_str() == ".Trash" || c.as_os_str() == ".Trashes"), "{}", to.display());
    }

    /// A volume with no Trash: the item is kept in a Trash folder at its top (put_in, as
    /// put does after the system refuses), with its record, not deleted.
    #[test]
    fn a_volume_with_no_trash_keeps_it_in_a_folder_of_its_own() {
        let top = std::env::temp_dir().join(format!("eb-mac-volume-{}", std::process::id()));
        let _ = fs::remove_dir_all(&top);
        fs::create_dir_all(top.join("work")).unwrap();
        let f = top.join("work").join("cut.mov");
        fs::write(&f, b"x").unwrap();
        let trash = top.join(format!(".Trash-{}", platform::user::uid()));
        let to = put_in(&trash, Some(&top), &f).unwrap();
        let info = fs::read_to_string(trash.join("info").join("cut.mov.trashinfo")).unwrap_or_default();
        let ok = !f.exists() && to == trash.join("files").join("cut.mov") && to.exists() && info.contains("Path=work/cut.mov");
        let _ = fs::remove_dir_all(&top);
        assert!(ok, "{} ({info})", to.display());
    }
}
