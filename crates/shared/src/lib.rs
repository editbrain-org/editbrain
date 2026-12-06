//! Shared storage, and this machine's own cache of what is read from it.
//!
//! A folder is shared when it is on a network or FUSE filesystem (SMB, NFS, LucidLink,
//! sshfs, rclone), noticed by its filesystem's type, or under a root named in
//! EDITBRAIN_SHARED_ROOTS (separated as PATH is, `:` on Unix and `;` on Windows: the
//! checks, or a location marked by hand).
//! On shared storage nothing is a live database: each machine works on a copy of its own
//! and publishes it whole (written beside, synced, renamed in), and small files read often
//! (waveforms, thumbnails, transcripts) are kept in a local cache, checked against the
//! file's size and change time, the oldest dropped first once past its size.

use std::collections::HashMap;
use std::path::{Path, PathBuf};
use std::sync::Mutex;
use std::time::{Duration, Instant, SystemTime};


/// What each folder looked at was found to be, for a while: a statfs costs a round trip
/// on the network.
static KNOWN: Mutex<Option<HashMap<PathBuf, (bool, Instant)>>> = Mutex::new(None);
const KNOWN_FOR: Duration = Duration::from_secs(30);

/// Whether `path` (a file or folder, there or not yet) is on shared storage.
pub fn is_shared(path: &Path) -> bool {
    let abs = std::path::absolute(path).unwrap_or_else(|_| path.to_path_buf());
    // Split as PATH is: a Windows root has a colon of its own (C:\...).
    if let Some(roots) = std::env::var_os("EDITBRAIN_SHARED_ROOTS")
        && std::env::split_paths(&roots).filter(|r| !r.as_os_str().is_empty()).any(|r| platform::paths::starts_with(&abs, &r))
    {
        return true;
    }
    // The nearest folder that is there.
    let mut dir = abs.clone();
    while !dir.is_dir() {
        if !dir.pop() {
            return false;
        }
    }
    let mut g = KNOWN.lock().unwrap();
    let known = g.get_or_insert_with(HashMap::new);
    if let Some(&(s, at)) = known.get(&dir)
        && at.elapsed() < KNOWN_FOR
    {
        return s;
    }
    let s = platform::fs::on_network(&dir);
    known.insert(dir, (s, Instant::now()));
    s
}

/// This machine's cache folder: EDITBRAIN_CACHE, else $XDG_CACHE_HOME/editbrain, else
/// ~/.cache/editbrain.
pub fn cache_root() -> PathBuf {
    if let Some(d) = std::env::var_os("EDITBRAIN_CACHE").filter(|d| !d.is_empty()) {
        return PathBuf::from(d);
    }
    platform::paths::cache_home().join("editbrain")
}

/// FNV-1a, 64 bits: a short, stable name for a path (the Python side makes the same).
pub fn fnv(bytes: &[u8]) -> u64 {
    let mut h: u64 = 0xcbf29ce484222325;
    for b in bytes {
        h ^= *b as u64;
        h = h.wrapping_mul(0x100000001b3);
    }
    h
}

/// The folder of the read cache (waveforms, thumbnails, transcripts).
pub fn files_dir() -> PathBuf {
    cache_root().join("files")
}

/// A file's size and change time, as a cached copy is checked against.
pub fn stamp(path: &Path) -> Option<(u64, i64)> {
    let m = std::fs::metadata(path).ok()?;
    let t = m.modified().ok()?.duration_since(SystemTime::UNIX_EPOCH).ok()?;
    Some((m.len(), t.as_nanos() as i64))
}

/// Where `path` is read from: itself when it isn't on shared storage (or can't be
/// copied), else this machine's copy, made again whenever the file's size or change time
/// differs from the one it was copied from. None: there is no such file.
pub fn local(path: &Path) -> Option<PathBuf> {
    let st = stamp(path)?;
    if !is_shared(path) {
        return Some(path.to_path_buf());
    }
    let abs = std::path::absolute(path).unwrap_or_else(|_| path.to_path_buf());
    let name = abs.file_name().map(|n| n.to_string_lossy().into_owned()).unwrap_or_default();
    let dir = files_dir();
    let copy = dir.join(format!("{:016x}-{name}", fnv(abs.as_os_str().as_encoded_bytes())));
    let src = copy.with_file_name(format!(".{}.src", copy.file_name().unwrap().to_string_lossy()));
    let want = format!("{} {}", st.0, st.1);
    if copy.exists() && std::fs::read_to_string(&src).is_ok_and(|t| t == want) {
        touch(&copy);
        return Some(copy);
    }
    let made = (|| -> std::io::Result<()> {
        std::fs::create_dir_all(&dir)?;
        // A name of this fetch's own: two threads fetching the same file at once each
        // write a whole one.
        static N: std::sync::atomic::AtomicU64 = std::sync::atomic::AtomicU64::new(0);
        let tmp = copy.with_file_name(format!(".{}.{}-{}.part", copy.file_name().unwrap().to_string_lossy(), std::process::id(), N.fetch_add(1, std::sync::atomic::Ordering::Relaxed)));
        let t0 = Instant::now();
        // Storage that tells of a file before it holds its bytes (a cloud filespace just
        // after another machine put the file in) gives a copy that is short, or empty:
        // such a copy is never kept as the file. It is fetched again a few times, then
        // the file is read where it is and looked at again at the next read.
        let mut got = Err(std::io::Error::other("not fetched"));
        for attempt in 0..FETCH_TRIES {
            got = std::fs::copy(path, &tmp).and_then(|_| if copied_whole(&tmp, path, st) { Ok(()) } else { Err(std::io::Error::other("the copy is not the whole file")) });
            if got.is_ok() || stamp(path).is_none() {
                break;
            }
            if attempt + 1 < FETCH_TRIES {
                std::thread::sleep(FETCH_AGAIN);
            }
        }
        if let Err(e) = &got {
            eprintln!("fetching {} to read it here: {e}", path.display());
        }
        let got = got.and_then(|_| std::fs::rename(&tmp, &copy));
        if t0.elapsed() >= Duration::from_secs(1) {
            eprintln!("slow: fetching {} to read it here took {:.2} s ({} MB)", path.display(), t0.elapsed().as_secs_f64(), st.0 / 1_000_000);
        }
        if got.is_err() {
            let _ = std::fs::remove_file(&tmp);
        }
        got?;
        std::fs::write(&src, &want)
    })();
    Some(if made.is_ok() { copy } else { path.to_path_buf() })
}

/// How many times a file is fetched before it is read where it is, and how long between.
const FETCH_TRIES: u32 = 4;
const FETCH_AGAIN: Duration = Duration::from_millis(150);

/// Whether the copy at `tmp` is the whole of `path` as it was stamped `st` before the
/// copy: as long as the file was then, and the file not changed since.
fn copied_whole(tmp: &Path, path: &Path, st: (u64, i64)) -> bool {
    std::fs::metadata(tmp).is_ok_and(|m| m.len() == st.0) && stamp(path) == Some(st)
}

/// Note a cached file as used now: the oldest used go first.
fn touch(path: &Path) {
    platform::fs::touch(path);
}

/// The read cache's size now, in bytes.
pub fn used() -> u64 {
    std::fs::read_dir(files_dir()).map(|rd| rd.filter_map(|e| e.ok()?.metadata().ok()).filter(|m| m.is_file()).map(|m| m.len()).sum()).unwrap_or(0)
}

/// Drop the least lately used files of the read cache until it holds at most `limit`
/// bytes. Returns how many bytes went.
pub fn trim(limit: u64) -> u64 {
    let Ok(rd) = std::fs::read_dir(files_dir()) else { return 0 };
    let mut files: Vec<(SystemTime, u64, PathBuf)> = rd
        .filter_map(|e| e.ok())
        .filter(|e| !e.file_name().to_string_lossy().starts_with('.'))
        .filter_map(|e| {
            let m = e.metadata().ok()?;
            Some((m.modified().ok()?, m.len(), e.path()))
        })
        .collect();
    let mut total: u64 = files.iter().map(|f| f.1).sum();
    if total <= limit {
        return 0;
    }
    files.sort();
    let mut gone = 0;
    for (_, len, p) in files {
        if total <= limit {
            break;
        }
        if std::fs::remove_file(&p).is_ok() {
            let _ = std::fs::remove_file(p.with_file_name(format!(".{}.src", p.file_name().unwrap().to_string_lossy())));
            total -= len;
            gone += len;
        }
    }
    gone
}

/// The read cache's limit, in bytes (Settings ▸ Media and ingest ▸ Local cache size).
static LIMIT: std::sync::atomic::AtomicU64 = std::sync::atomic::AtomicU64::new(20 << 30);

pub fn set_limit(bytes: u64) {
    LIMIT.store(bytes, std::sync::atomic::Ordering::Relaxed);
}

/// Keep the read cache under its limit: looked at once a minute, at low priority.
pub fn keep_trimmed() {
    static STARTED: std::sync::Once = std::sync::Once::new();
    STARTED.call_once(|| {
        let _ = std::thread::Builder::new().name("cache trim".into()).spawn(|| {
            loop {
                trim(LIMIT.load(std::sync::atomic::Ordering::Relaxed));
                std::thread::sleep(Duration::from_secs(60));
            }
        });
    });
}

/// The name a file called `name` is written under before it is renamed in: this process's,
/// this write's and this moment's own, so two machines (whose processes may share a
/// number) or two threads writing the same file never write the same one.
fn part_name(name: &str) -> String {
    static N: std::sync::atomic::AtomicU64 = std::sync::atomic::AtomicU64::new(0);
    let t = SystemTime::now().duration_since(SystemTime::UNIX_EPOCH).map_or(0, |d| d.subsec_nanos());
    format!(".{name}.{}-{}-{t:x}.part", std::process::id(), N.fetch_add(1, std::sync::atomic::Ordering::Relaxed))
}

/// Write `data` to `path` whole: beside it first, synced, then renamed in, so a reader on
/// another machine never sees half of it.
pub fn write_whole(path: &Path, data: &[u8]) -> std::io::Result<()> {
    use std::io::Write;
    let name = path.file_name().map(|n| n.to_string_lossy().into_owned()).unwrap_or_default();
    let tmp = path.with_file_name(part_name(&name));
    {
        let mut f = std::fs::File::create(&tmp)?;
        f.write_all(data)?;
        f.sync_all()?;
    }
    rename_in(&tmp, path)
}

/// Copy `from` to `to` whole, the same way.
pub fn publish(from: &Path, to: &Path) -> std::io::Result<()> {
    let name = to.file_name().map(|n| n.to_string_lossy().into_owned()).unwrap_or_default();
    let tmp = to.with_file_name(part_name(&name));
    std::fs::copy(from, &tmp)?;
    // Opened for writing to sync it: Windows refuses to flush a file opened only to read
    // ("Access is denied"), where Unix doesn't mind.
    std::fs::OpenOptions::new().write(true).open(&tmp)?.sync_all()?;
    rename_in(&tmp, to)
}

/// How long a file written whole waits to be renamed in while a reader has the one there
/// open.
const RENAME_WAIT: Duration = Duration::from_secs(15);

/// Rename the whole file `tmp` in as `to`. A file server (SMB) refuses to replace a file
/// someone has open, this machine's own fetch of it among them, with "permission denied",
/// and may have taken the one there away by then: a reader has it open only for as long
/// as its copy takes, so the rename is tried again until it goes in.
fn rename_in(tmp: &Path, to: &Path) -> std::io::Result<()> {
    retry_refused(RENAME_WAIT, || std::fs::rename(tmp, to))
}

/// `step` tried again every few hundredths of a second while it is refused as a file in
/// use is (permission denied, busy), for up to `wait`: its last answer.
fn retry_refused(wait: Duration, mut step: impl FnMut() -> std::io::Result<()>) -> std::io::Result<()> {
    let t0 = Instant::now();
    loop {
        match step() {
            Err(e) if matches!(e.kind(), std::io::ErrorKind::PermissionDenied | std::io::ErrorKind::ResourceBusy) && t0.elapsed() < wait => {
                std::thread::sleep(Duration::from_millis(50));
            }
            r => return r,
        }
    }
}

/// A short lock beside a file written by more than one machine (a project file's bins
/// tree): made with O_EXCL, which network filesystems keep, and holding a mark of its
/// taker's own. One left by a writer that stopped (older than STALE) is taken. Its age is
/// read against a file made beside it just then, so both times are the storage's own: this
/// machine's clock, which may be far from a NAS's, is never compared with it.
pub struct Brief {
    lock: PathBuf,
    mark: String,
}

const STALE: Duration = Duration::from_secs(20);

/// A mark no other taker has: this process, a count, the time and some chance.
fn brief_mark() -> String {
    use std::hash::{BuildHasher, Hasher};
    static N: std::sync::atomic::AtomicU64 = std::sync::atomic::AtomicU64::new(0);
    let t = SystemTime::now().duration_since(SystemTime::UNIX_EPOCH).map_or(0, |d| d.as_nanos());
    let chance = std::collections::hash_map::RandomState::new().build_hasher().finish();
    format!("{} {} {t:x} {chance:x}", std::process::id(), N.fetch_add(1, std::sync::atomic::Ordering::Relaxed))
}

impl Brief {
    /// Wait up to `wait` for the lock on `file`.
    pub fn take(file: &Path, wait: Duration) -> std::io::Result<Brief> {
        let lock = file.with_file_name(format!(".{}.writing", file.file_name().map(|n| n.to_string_lossy().into_owned()).unwrap_or_default()));
        let mark = brief_mark();
        let t0 = Instant::now();
        // When the lock's age was last looked at: it costs a file made on the storage.
        let mut looked: Option<Instant> = None;
        loop {
            match std::fs::OpenOptions::new().write(true).create_new(true).open(&lock) {
                Ok(mut f) => {
                    use std::io::Write;
                    let _ = f.write_all(mark.as_bytes());
                    return Ok(Brief { lock, mark });
                }
                Err(e) if e.kind() == std::io::ErrorKind::AlreadyExists => {
                    if looked.is_none_or(|at| at.elapsed() >= Duration::from_millis(500)) {
                        looked = Some(Instant::now());
                        if Brief::clear_stale(&lock, &mark) {
                            continue;
                        }
                    }
                    if t0.elapsed() >= wait {
                        return Err(std::io::Error::other(format!("{} is being written by another machine", file.display())));
                    }
                    std::thread::sleep(Duration::from_millis(20));
                }
                Err(e) => return Err(e),
            }
        }
    }

    /// Take away the lock at `lock` if a writer that stopped left it. True if it went (or
    /// was gone already). Unsure (its age can't be read): left, so the wait runs out.
    fn clear_stale(lock: &Path, mark: &str) -> bool {
        let Ok(held) = std::fs::read(lock) else { return !lock.exists() };
        let Some(made) = std::fs::metadata(lock).and_then(|m| m.modified()).ok() else { return !lock.exists() };
        // The storage's time now: a file made beside the lock.
        let probe = lock.with_file_name(format!("{}.{}.now", lock.file_name().unwrap_or_default().to_string_lossy(), fnv(mark.as_bytes())));
        let now = std::fs::write(&probe, b"").and_then(|_| std::fs::metadata(&probe)).and_then(|m| m.modified());
        let _ = std::fs::remove_file(&probe);
        let Ok(now) = now else { return false };
        if now.duration_since(made).is_ok_and(|age| age > STALE) {
            // Moved to a name of this taker's own first (one step: of two machines taking
            // it away, one gets it), and only gone if it is the lock that was judged: one
            // a writer made in between is put back (a link, which never replaces another).
            let mine = lock.with_file_name(format!("{}.{}.stale", lock.file_name().unwrap_or_default().to_string_lossy(), fnv(mark.as_bytes())));
            if std::fs::rename(lock, &mine).is_err() {
                return !lock.exists();
            }
            let same = std::fs::read(&mine).is_ok_and(|t| t == held);
            if !same {
                let _ = std::fs::hard_link(&mine, lock);
            }
            let _ = std::fs::remove_file(&mine);
            return same;
        }
        false
    }
}

impl Drop for Brief {
    fn drop(&mut self) {
        // Only this taker's own: held too long and taken as stale, it is another's now.
        if std::fs::read(&self.lock).is_ok_and(|t| t == self.mark.as_bytes()) {
            let _ = std::fs::remove_file(&self.lock);
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_shared_file_is_read_from_a_copy_made_again_when_it_changes() {
        let root = std::env::temp_dir().join(format!("eb-shared-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&root);
        std::fs::create_dir_all(root.join("nas")).unwrap();
        // SAFETY: tests in this file set these once, before reading them.
        unsafe {
            std::env::set_var("EDITBRAIN_SHARED_ROOTS", root.join("nas"));
            std::env::set_var("EDITBRAIN_CACHE", root.join("cache"));
        }
        let f = root.join("nas/a.peaks");
        std::fs::write(&f, b"one").unwrap();
        let c = local(&f).unwrap();
        assert!(c.starts_with(root.join("cache")));
        assert_eq!(std::fs::read(&c).unwrap(), b"one");
        std::thread::sleep(Duration::from_millis(20));
        std::fs::write(&f, b"two!").unwrap();
        assert_eq!(std::fs::read(local(&f).unwrap()).unwrap(), b"two!");
        let here = root.join("here.peaks");
        std::fs::write(&here, b"x").unwrap();
        assert_eq!(local(&here).unwrap(), here, "not shared: read where it is");
        assert!(local(&root.join("nas/none")).is_none());
        std::fs::write(root.join("nas/b.peaks"), vec![0u8; 100]).unwrap();
        local(&root.join("nas/b.peaks")).unwrap();
        assert!(used() >= 104);
        trim(50);
        assert!(used() <= 50, "the oldest dropped");
        let _b = Brief::take(&f, Duration::from_millis(10)).unwrap();
        assert!(Brief::take(&f, Duration::from_millis(50)).is_err(), "held");
        drop(_b);
        assert!(Brief::take(&f, Duration::from_millis(10)).is_ok());
        // One held so long it was taken as stale isn't deleted by its first holder.
        let first = Brief::take(&f, Duration::from_millis(10)).unwrap();
        std::fs::write(&first.lock, b"another machine's").unwrap();
        let lock = first.lock.clone();
        drop(first);
        assert!(lock.exists(), "another's lock is left");
        // A fresh lock isn't stale, whatever this machine's clock says; an old one is.
        assert!(!Brief::clear_stale(&lock, "me"));
        let old = SystemTime::now() - Duration::from_secs(60);
        std::fs::File::options().write(true).open(&lock).unwrap().set_modified(old).unwrap();
        assert!(Brief::clear_stale(&lock, "me") && !lock.exists(), "a stopped writer's lock is taken");
        assert!(std::fs::read_dir(root.join("nas")).unwrap().flatten().all(|e| !e.file_name().to_string_lossy().contains(".writing")), "nothing left beside it");
        let _ = std::fs::remove_dir_all(&root);
    }
}

/// Folders a search for media or libraries never looks into: hidden ones, and the
/// snapshot and recycle folders network storage shows inside a share (QNAP's
/// @Recently-Snapshot and @Recycle, Synology's #snapshot, #recycle and @eaDir, Windows'
/// $RECYCLE.BIN, NetApp's ~snapshot). A snapshot holds copies of libraries with the same
/// ids as the live ones, read-only: found by id there, a library was played from a stale
/// copy and its changes could never be written back.
pub fn passed_over(name: &str) -> bool {
    const NAS: [&str; 9] = ["@Recently-Snapshot", "@Recycle", "@Snapshot", "#snapshot", "#recycle", "@eaDir", "$RECYCLE.BIN", "~snapshot", "System Volume Information"];
    name.starts_with('.') || NAS.iter().any(|n| name.eq_ignore_ascii_case(n))
}

/// Whether `path` is inside such a folder (passed_over).
pub fn in_passed_over(path: &Path) -> bool {
    path.components().any(|c| matches!(c, std::path::Component::Normal(n) if passed_over(&n.to_string_lossy()) && !n.to_string_lossy().starts_with('.')))
}

/// Whether an error came from a read-only file system (EROFS): nothing written there will
/// ever succeed, so it is not worth trying again.
pub fn read_only_error(e: &(dyn std::error::Error + 'static)) -> bool {
    let mut cur = Some(e);
    while let Some(x) = cur {
        if x.downcast_ref::<std::io::Error>().is_some_and(|io| io.kind() == std::io::ErrorKind::ReadOnlyFilesystem) {
            return true;
        }
        cur = x.source();
    }
    false
}

#[cfg(test)]
mod rename_tests {
    use super::*;

    #[test]
    fn a_rename_refused_while_a_reader_has_the_file_open_is_tried_again() {
        let refused = || std::io::Error::from(std::io::ErrorKind::PermissionDenied);
        let mut tries = 0;
        let r = retry_refused(Duration::from_secs(5), || {
            tries += 1;
            if tries < 4 { Err(refused()) } else { Ok(()) }
        });
        assert!(r.is_ok() && tries == 4, "refused three times, then in ({tries} tries, {r:?})");
        // One never let in is given up on, saying why.
        let t0 = Instant::now();
        let r = retry_refused(Duration::from_millis(200), || Err(refused()));
        assert!(r.is_err_and(|e| e.kind() == std::io::ErrorKind::PermissionDenied) && t0.elapsed() >= Duration::from_millis(200));
        // Anything else is not waited on.
        let mut tries = 0;
        let r = retry_refused(Duration::from_secs(5), || {
            tries += 1;
            Err(std::io::Error::from(std::io::ErrorKind::NotFound))
        });
        assert!(r.is_err() && tries == 1);
    }
}

#[cfg(test)]
mod passed_over_tests {
    use super::*;

    #[test]
    fn snapshots_and_recycle_bins_are_passed_over() {
        for n in [".hidden", "@Recently-Snapshot", "@recycle", "#snapshot", "#recycle", "@eaDir", "$RECYCLE.BIN"] {
            assert!(passed_over(n), "{n}");
        }
        for n in ["MyFilm_5c0c17_edit1", "media", "@home", "snapshot notes"] {
            assert!(!passed_over(n), "{n}");
        }
        assert!(in_passed_over(Path::new("/mnt/nas/MyFilm/@Recently-Snapshot/GMT-05_2026-10-31_0100/MyFilm_x")));
        assert!(!in_passed_over(Path::new("/mnt/nas/MyFilm/MyFilm_x")));
    }
}

#[cfg(test)]
mod fetch_tests {
    use super::*;

    #[test]
    fn a_copy_shorter_than_the_file_or_of_a_file_changed_since_is_not_the_whole_file() {
        let dir = std::env::temp_dir().join(format!("editbrain-fetch-{}", std::process::id()));
        std::fs::create_dir_all(&dir).unwrap();
        let (file, tmp) = (dir.join("MyFilm.ebp"), dir.join("copy.part"));
        std::fs::write(&file, vec![7u8; 4096]).unwrap();
        let st = stamp(&file).unwrap();
        std::fs::copy(&file, &tmp).unwrap();
        assert!(copied_whole(&tmp, &file, st));
        // What a filespace gives of a file whose bytes have not arrived: nothing.
        std::fs::write(&tmp, b"").unwrap();
        assert!(!copied_whole(&tmp, &file, st));
        std::fs::copy(&file, &tmp).unwrap();
        std::fs::write(&file, vec![7u8; 8192]).unwrap();
        assert!(!copied_whole(&tmp, &file, st));
        let _ = std::fs::remove_dir_all(&dir);
    }
}
