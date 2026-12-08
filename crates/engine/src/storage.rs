//! Where ingest puts media: the storage table (Settings::storage), a part of the project's
//! library on each destination it fills, and room judged by each drive's free space
//! against what is to be kept free there.

use std::path::Path;

/// Bytes free on the drive holding `path` (to an ordinary user), or None if it can't be
/// read (not there).
pub fn free_bytes(path: &Path) -> Option<u64> {
    platform::fs::free_bytes(path)
}

/// Bytes on the drive holding `path` in all, or None.
pub fn total_bytes(path: &Path) -> Option<u64> {
    platform::fs::total_bytes(path)
}

pub const GB: f64 = 1e9;

/// Whether `need` more bytes fit on the drive holding `path`, keeping `keep_gb` free.
/// (No, without waiting, for a drive that has stopped answering.)
pub fn has_room(path: &Path, keep_gb: f64, need: u64) -> bool {
    platform::fs::answers_soon(path) && free_bytes(path).is_some_and(|free| free as f64 >= keep_gb * GB + need as f64)
}
