//! Windows' Recycle Bin, for the engine's Trash there: a file or folder put in it can be
//! restored from Explorer until the bin is emptied.
//!
//! Only a volume that has a Recycle Bin already (`<volume>\$Recycle.Bin`, a local drive)
//! takes things: asked to recycle something on a network drive, or on a volume without
//! a bin (LucidLink's filespaces, mounted as fixed drives, have none), Windows deletes it
//! for good instead, so those are refused here.

use std::io;
use std::path::{Path, PathBuf};

/// Put `path` in the Recycle Bin; where it went (the `$R` item in the bin, or the bin's
/// folder when that can't be found).
pub fn put(path: &Path) -> io::Result<PathBuf> {
    use windows_sys::Win32::Storage::FileSystem::{GetDriveTypeW, GetVolumePathNameW};
    use windows_sys::Win32::System::WindowsProgramming::{DRIVE_FIXED, DRIVE_REMOVABLE};
    use windows_sys::Win32::UI::Shell::{FO_DELETE, FOF_ALLOWUNDO, FOF_NOCONFIRMATION, FOF_NOERRORUI, FOF_SILENT, SHFILEOPSTRUCTW, SHFileOperationW};
    let path = std::path::absolute(path)?;
    std::fs::symlink_metadata(&path)?;
    let wide = |p: &Path| -> Vec<u16> { p.as_os_str().encode_wide().chain([0]).collect() };
    use std::os::windows::ffi::OsStrExt;
    let mut root = vec![0u16; 1024];
    // SAFETY: the path is NUL-terminated and the buffer's length given.
    let root = unsafe {
        if GetVolumePathNameW(wide(&path).as_ptr(), root.as_mut_ptr(), root.len() as u32) == 0 {
            return Err(io::Error::last_os_error());
        }
        let n = root.iter().position(|&c| c == 0).unwrap_or(root.len());
        PathBuf::from(String::from_utf16_lossy(&root[..n]))
    };
    // SAFETY: a NUL-terminated path.
    let kind = unsafe { GetDriveTypeW(wide(&root).as_ptr()) };
    let bin = root.join("$Recycle.Bin");
    if !(kind == DRIVE_FIXED || kind == DRIVE_REMOVABLE) || !bin.is_dir() {
        return Err(io::Error::new(
            io::ErrorKind::Unsupported,
            format!("{} has no Recycle Bin (a network drive, or a volume without one): delete it there yourself", root.display()),
        ));
    }
    // A list of paths, each ended by a NUL and the list by another.
    let mut from = wide(&path);
    from.push(0);
    let mut op: SHFILEOPSTRUCTW = unsafe { std::mem::zeroed() };
    op.wFunc = FO_DELETE;
    op.pFrom = from.as_ptr();
    op.fFlags = (FOF_ALLOWUNDO | FOF_NOCONFIRMATION | FOF_NOERRORUI | FOF_SILENT) as u16;
    // SAFETY: the struct's strings live until it returns; no window is given.
    let r = unsafe { SHFileOperationW(&mut op) };
    if r != 0 {
        return Err(io::Error::other(format!("the Recycle Bin refused {} (error {r:#x})", path.display())));
    }
    if op.fAnyOperationsAborted != 0 || path.exists() {
        return Err(io::Error::other(format!("{} wasn't put in the Recycle Bin", path.display())));
    }
    Ok(find(&bin, &path).unwrap_or(bin))
}

/// The `$R` item for `path` in a volume's bin: its `$I` file (version 2: version, size,
/// deletion time, the path's length in characters, the path) names the path, the newest
/// such the one just put there.
fn find(bin: &Path, path: &Path) -> Option<PathBuf> {
    let want = path.as_os_str().to_string_lossy().to_lowercase();
    let mut best: Option<(i64, PathBuf)> = None;
    for user in std::fs::read_dir(bin).ok()?.flatten() {
        let Ok(items) = std::fs::read_dir(user.path()) else { continue }; // other users' are closed
        for i in items.flatten() {
            let name = i.file_name().to_string_lossy().into_owned();
            let Some(rest) = name.strip_prefix("$I") else { continue };
            let Ok(b) = std::fs::read(i.path()) else { continue };
            let Some((when, was)) = parse_i(&b) else { continue };
            if was.to_lowercase() == want && best.as_ref().is_none_or(|(t, _)| when > *t) {
                best = Some((when, user.path().join(format!("$R{rest}"))));
            }
        }
    }
    best.map(|(_, p)| p)
}

/// A `$I` file's deletion time and original path (versions 1 and 2).
fn parse_i(b: &[u8]) -> Option<(i64, String)> {
    let u64_at = |o: usize| b.get(o..o + 8).map(|s| u64::from_le_bytes(s.try_into().unwrap()));
    let version = u64_at(0)?;
    let when = u64_at(16)? as i64;
    let chars: Vec<u16> = match version {
        1 => b.get(24..24 + 520)?.chunks_exact(2).map(|c| u16::from_le_bytes([c[0], c[1]])).collect(),
        2 => {
            let n = u32::from_le_bytes(b.get(24..28)?.try_into().ok()?) as usize;
            b.get(28..28 + 2 * n)?.chunks_exact(2).map(|c| u16::from_le_bytes([c[0], c[1]])).collect()
        }
        _ => return None,
    };
    let end = chars.iter().position(|&c| c == 0).unwrap_or(chars.len());
    Some((when, String::from_utf16_lossy(&chars[..end])))
}

#[cfg(test)]
mod tests {
    /// Puts a file in this user's real Recycle Bin, so run by hand:
    /// cargo test -p platform -- --ignored recycle
    #[test]
    #[ignore]
    fn recycle_a_file_and_find_it_in_the_bin() {
        let f = std::env::temp_dir().join(format!("eb-recycle-{}.txt", std::process::id()));
        std::fs::write(&f, b"editbrain recycle test").unwrap();
        let to = super::put(&f).unwrap();
        assert!(!f.exists());
        assert!(to.file_name().unwrap().to_string_lossy().starts_with("$R"), "{}", to.display());
        assert_eq!(std::fs::read(&to).unwrap(), b"editbrain recycle test");
    }

    #[test]
    fn a_network_drive_is_refused() {
        // A UNC path is never a local volume with a bin.
        let e = super::put(std::path::Path::new(r"\localhost\c$\Windows\win.ini")).unwrap_err();
        assert!(e.kind() == std::io::ErrorKind::Unsupported || e.kind() == std::io::ErrorKind::NotFound || e.raw_os_error().is_some(), "{e}");
        assert!(std::path::Path::new(r"C:\Windows\win.ini").exists());
    }
}
