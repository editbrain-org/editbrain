//! macOS's Trash, for the engine's: a file or folder put in it shows in Finder's Trash and
//! can be put back from there (Put Back) until it is emptied. The home drive's is ~/.Trash,
//! another volume's its .Trashes; the system keeps where each came from.
//!
//! A volume with no Trash (many network shares, some FAT and exFAT drives) refuses: that
//! comes back as Unsupported, for the engine to keep the item in a Trash folder of its own
//! there (crates/engine's trash.rs), as it does on Windows. Nothing is deleted for good.

use std::io;
use std::path::{Path, PathBuf};

/// NSCocoaErrorDomain's NSFeatureUnsupportedError: this volume has no Trash.
const FEATURE_UNSUPPORTED: isize = 3328;

/// Put `path` in the Trash; where it went (the item in the Trash, as the system says).
pub fn put(path: &Path) -> io::Result<PathBuf> {
    use objc2_foundation::{NSFileManager, NSString, NSURL};
    let path = std::path::absolute(path)?;
    std::fs::symlink_metadata(&path)?;
    let text = path.to_str().ok_or_else(|| io::Error::new(io::ErrorKind::InvalidInput, format!("{}: not a name the system takes", path.display())))?;
    let url = NSURL::fileURLWithPath(&NSString::from_str(text));
    let manager = NSFileManager::defaultManager();
    let mut went = None;
    match manager.trashItemAtURL_resultingItemURL_error(&url, Some(&mut went)) {
        Ok(()) => Ok(went.and_then(|u| u.path()).map(|p| PathBuf::from(p.to_string())).unwrap_or(path)),
        Err(e) if e.code() == FEATURE_UNSUPPORTED => {
            Err(io::Error::new(io::ErrorKind::Unsupported, format!("{}: its volume has no Trash", path.display())))
        }
        Err(e) => Err(io::Error::other(format!("putting {} in the Trash: {}", path.display(), e.localizedDescription()))),
    }
}
