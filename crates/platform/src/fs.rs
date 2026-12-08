//! Files and drives.

use std::fs::File;
use std::path::Path;

/// What a file is about to be read like (a hint to the system's cache; Linux only).
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Advice {
    /// Read here and there: no reading ahead.
    Random,
    /// This part is wanted soon: read it in now.
    WillNeed,
    /// This part isn't wanted again: let it go from memory.
    DontNeed,
}

/// Tell the system how bytes `offset..offset + len` of `f` will be read (`len` 0: to the
/// end).
pub fn advise(f: &File, offset: u64, len: u64, advice: Advice) {
    #[cfg(target_os = "linux")]
    {
        use std::os::fd::AsRawFd;
        let a = match advice {
            Advice::Random => libc::POSIX_FADV_RANDOM,
            Advice::WillNeed => libc::POSIX_FADV_WILLNEED,
            Advice::DontNeed => libc::POSIX_FADV_DONTNEED,
        };
        // SAFETY: posix_fadvise only advises; a bad fd is an error, not a fault.
        unsafe { libc::posix_fadvise(f.as_raw_fd(), offset as libc::off_t, len as libc::off_t, a) };
    }
    #[cfg(not(target_os = "linux"))]
    let _ = (f, offset, len, advice);
}

#[cfg(unix)]
fn statvfs(path: &Path) -> Option<libc::statvfs> {
    use std::os::unix::ffi::OsStrExt;
    let c = std::ffi::CString::new(path.as_os_str().as_bytes()).ok()?;
    // SAFETY: statvfs fills the struct it is given; c is a valid C string.
    unsafe {
        let mut st: libc::statvfs = std::mem::zeroed();
        (libc::statvfs(c.as_ptr(), &mut st) == 0).then_some(st)
    }
}

/// Bytes free on the drive holding `path` (to an ordinary user), or None if it can't be
/// read (not there).
pub fn free_bytes(path: &Path) -> Option<u64> {
    #[cfg(unix)]
    {
        statvfs(path).map(|st| st.f_bavail as u64 * st.f_frsize as u64)
    }
    #[cfg(windows)]
    {
        disk_space(path).map(|(free, _)| free)
    }
    #[cfg(not(any(unix, windows)))]
    {
        let _ = path;
        None
    }
}

/// Bytes on the drive holding `path` in all, or None.
pub fn total_bytes(path: &Path) -> Option<u64> {
    #[cfg(unix)]
    {
        statvfs(path).map(|st| st.f_blocks as u64 * st.f_frsize as u64)
    }
    #[cfg(windows)]
    {
        disk_space(path).map(|(_, total)| total)
    }
    #[cfg(not(any(unix, windows)))]
    {
        let _ = path;
        None
    }
}

/// (bytes free to this user, bytes in all) on the drive holding `path`.
#[cfg(windows)]
fn disk_space(path: &Path) -> Option<(u64, u64)> {
    use windows_sys::Win32::Storage::FileSystem::GetDiskFreeSpaceExW;
    let (mut free, mut total) = (0u64, 0u64);
    // SAFETY: a NUL-terminated path; the counts are written.
    (unsafe { GetDiskFreeSpaceExW(wide(path).as_ptr(), &mut free, &mut total, std::ptr::null_mut()) } != 0).then_some((free, total))
}

#[cfg(windows)]
fn wide(path: &Path) -> Vec<u16> {
    use std::os::windows::ffi::OsStrExt;
    path.as_os_str().encode_wide().chain([0]).collect()
}

#[cfg(windows)]
fn utf16(b: &[u16]) -> String {
    String::from_utf16_lossy(&b[..b.iter().position(|&c| c == 0).unwrap_or(b.len())])
}

/// Windows: whether `dir` is on another machine's storage, or may be. A network drive or a
/// share reached by its UNC name is; so is a volume whose device isn't a local disk, CD or
/// floppy: a filesystem a program provides, as LucidLink's filespaces are (mounted in a
/// folder as a "fixed" NTFS volume labeled "Lucid", its device `\Device\{GUID}#0#0#0`, not
/// `\Device\HarddiskVolumeN`), or rclone's and other user-mode filesystems. Taking such a
/// one as shared only means projects and catalogs are worked on as local copies and
/// published.
#[cfg(windows)]
fn windows_on_network(dir: &Path) -> bool {
    use windows_sys::Win32::Storage::FileSystem::{GetDriveTypeW, GetVolumeNameForVolumeMountPointW, GetVolumePathNameW, QueryDosDeviceW};
    const DRIVE_REMOTE: u32 = 4;
    let mut root = [0u16; 1024];
    // SAFETY: NUL-terminated paths in, buffers of the lengths given out.
    unsafe {
        if GetVolumePathNameW(wide(dir).as_ptr(), root.as_mut_ptr(), root.len() as u32) == 0 {
            return false;
        }
        if GetDriveTypeW(root.as_ptr()) == DRIVE_REMOTE {
            return true;
        }
        let mut volume = [0u16; 64];
        if GetVolumeNameForVolumeMountPointW(root.as_ptr(), volume.as_mut_ptr(), volume.len() as u32) == 0 {
            // No volume of this machine's behind it: a share reached by its UNC name.
            let r = utf16(&root);
            return (r.starts_with(r"\\") && !r.starts_with(r"\\?\")) || r.starts_with(r"\\?\UNC\");
        }
        // \\?\Volume{...}\ is known to QueryDosDevice as Volume{...}.
        let v = utf16(&volume);
        let Some(name) = v.strip_prefix(r"\\?\").and_then(|n| n.strip_suffix('\\')) else { return false };
        let name: Vec<u16> = name.encode_utf16().chain([0]).collect();
        let mut device = [0u16; 1024];
        if QueryDosDeviceW(name.as_ptr(), device.as_mut_ptr(), device.len() as u32) == 0 {
            return false;
        }
        let device = utf16(&device);
        !(device.starts_with(r"\Device\HarddiskVolume") || device.starts_with(r"\Device\CdRom") || device.starts_with(r"\Device\Floppy"))
    }
}

#[cfg(all(test, windows))]
mod windows_tests {
    #[test]
    fn the_system_drive_is_local_and_has_room() {
        let c = std::path::Path::new(r"C:\Windows");
        assert!(!super::on_network(c));
        let (free, total) = (super::free_bytes(c).unwrap(), super::total_bytes(c).unwrap());
        assert!(free > 0 && total >= free);
    }
}

/// The top of the volume holding `path` (`C:\`, `Z:\`, `\\host\share\`, or the folder a
/// volume is mounted in), on Windows; None elsewhere, or if it can't be told.
pub fn volume_root(path: &Path) -> Option<std::path::PathBuf> {
    #[cfg(windows)]
    {
        use windows_sys::Win32::Storage::FileSystem::GetVolumePathNameW;
        let mut root = [0u16; 1024];
        // SAFETY: a NUL-terminated path in, a buffer of the length given out.
        if unsafe { GetVolumePathNameW(wide(path).as_ptr(), root.as_mut_ptr(), root.len() as u32) } == 0 {
            return None;
        }
        Some(std::path::PathBuf::from(utf16(&root)))
    }
    #[cfg(not(windows))]
    {
        let _ = path;
        None
    }
}

/// Mark `path` hidden, as a folder whose name starts with a dot is on Linux (Windows
/// shows dot names); nothing elsewhere. Failing is left unsaid: only how it shows.
pub fn set_hidden(path: &Path) {
    #[cfg(windows)]
    {
        use windows_sys::Win32::Storage::FileSystem::{FILE_ATTRIBUTE_HIDDEN, GetFileAttributesW, INVALID_FILE_ATTRIBUTES, SetFileAttributesW};
        let w = wide(path);
        // SAFETY: a NUL-terminated path; the attributes are read, then set with one more.
        unsafe {
            let a = GetFileAttributesW(w.as_ptr());
            if a != INVALID_FILE_ATTRIBUTES && a & FILE_ATTRIBUTE_HIDDEN == 0 {
                SetFileAttributesW(w.as_ptr(), a | FILE_ATTRIBUTE_HIDDEN);
            }
        }
    }
    #[cfg(not(windows))]
    let _ = path;
}

/// Linux's filesystem types that are another machine's storage, or may be.
#[cfg(target_os = "linux")]
const NETWORK: &[i64] = &[
    0x6969,               // NFS
    0xFF534D42u32 as i64, // CIFS
    0xFE534D42u32 as i64, // SMB2
    0x517B,               // SMB
    0x65735546,           // FUSE (LucidLink, sshfs, rclone)
    0x564C,               // NCP
    0x01021997,           // 9P
    0x73757245,           // Coda
    0x47504653,           // GPFS
    0x013111A8,           // IBRIX
    0x0BD00BD0,           // Lustre
    0x00C36400,           // CephFS
];

/// Whether folder `dir` (one that is there) is on another machine's storage, or may be.
/// A round trip on the network: the caller keeps the answer a while.
pub fn on_network(dir: &Path) -> bool {
    #[cfg(target_os = "linux")]
    {
        use std::os::unix::ffi::OsStrExt;
        let Ok(c) = std::ffi::CString::new(dir.as_os_str().as_bytes()) else { return false };
        // SAFETY: statfs fills the struct it is given; c is a valid C string.
        let t = unsafe {
            let mut st: libc::statfs = std::mem::zeroed();
            (libc::statfs(c.as_ptr(), &mut st) == 0).then_some(st.f_type as i64)
        };
        t.is_some_and(|t| NETWORK.contains(&t))
    }
    #[cfg(target_os = "macos")]
    {
        use std::os::unix::ffi::OsStrExt;
        let Ok(c) = std::ffi::CString::new(dir.as_os_str().as_bytes()) else { return false };
        // SAFETY: statfs fills the struct it is given; c is a valid C string.
        unsafe {
            let mut st: libc::statfs = std::mem::zeroed();
            if libc::statfs(c.as_ptr(), &mut st) != 0 {
                return false;
            }
            let name = std::ffi::CStr::from_ptr(st.f_fstypename.as_ptr()).to_string_lossy();
            matches!(&*name, "smbfs" | "nfs" | "afpfs" | "webdav" | "macfuse" | "osxfuse")
        }
    }
    #[cfg(windows)]
    {
        windows_on_network(dir)
    }
    #[cfg(not(any(target_os = "linux", target_os = "macos", windows)))]
    {
        let _ = dir;
        false
    }
}

/// Note `path` as used now (its access and change times set to now).
pub fn touch(path: &Path) {
    #[cfg(unix)]
    {
        use std::os::unix::ffi::OsStrExt;
        if let Ok(c) = std::ffi::CString::new(path.as_os_str().as_bytes()) {
            // SAFETY: a null times pointer sets both to now.
            unsafe {
                libc::utimensat(libc::AT_FDCWD, c.as_ptr(), std::ptr::null(), 0);
            }
        }
    }
    #[cfg(not(unix))]
    {
        let now = std::time::SystemTime::now();
        if let Ok(f) = File::options().write(true).open(path) {
            let _ = f.set_times(std::fs::FileTimes::new().set_accessed(now).set_modified(now));
        }
    }
}

/// Reading a file at an offset, leaving its position alone where the system can (Unix's
/// `pread`; Windows moves the position, which no caller here relies on).
pub trait ReadAt {
    /// Fill `buf` from byte `offset` of the file, or fail (UnexpectedEof past its end).
    fn read_exact_at(&self, buf: &mut [u8], offset: u64) -> std::io::Result<()>;
}

impl ReadAt for File {
    fn read_exact_at(&self, buf: &mut [u8], offset: u64) -> std::io::Result<()> {
        #[cfg(unix)]
        {
            std::os::unix::fs::FileExt::read_exact_at(self, buf, offset)
        }
        #[cfg(windows)]
        {
            use std::os::windows::fs::FileExt;
            let (mut buf, mut offset) = (buf, offset);
            while !buf.is_empty() {
                match self.seek_read(buf, offset) {
                    Ok(0) => return Err(std::io::ErrorKind::UnexpectedEof.into()),
                    Ok(n) => {
                        buf = &mut buf[n..];
                        offset += n as u64;
                    }
                    Err(e) if e.kind() == std::io::ErrorKind::Interrupted => {}
                    Err(e) => return Err(e),
                }
            }
            Ok(())
        }
    }
}

/// Every entry of the folder `dir` with when it was last written (since the Unix epoch)
/// and its length, as its own metadata gives them (a link's own, not its target's), where
/// the system hands them over with the listing: on macOS (getattrlistbulk), where asking
/// a network share for each file's metadata is a round trip a file, 18,842 transcripts
/// taking 10 s after a listing of 2 s. None elsewhere, and where the folder can't be
/// listed so: the caller lists it as it would.
pub fn listed_with_times(dir: &Path) -> Option<Vec<(std::ffi::OsString, std::time::Duration, u64)>> {
    #[cfg(target_os = "macos")]
    {
        use std::os::fd::AsRawFd;
        use std::os::unix::ffi::OsStrExt;
        use std::os::unix::fs::MetadataExt;
        const REGULAR: u32 = 1; // VREG
        const ERROR: u32 = 0x2000_0000; // ATTR_CMN_ERROR
        let f = File::open(dir).ok()?;
        let mut want: libc::attrlist = unsafe { std::mem::zeroed() };
        want.bitmapcount = libc::ATTR_BIT_MAP_COUNT;
        want.commonattr = libc::ATTR_CMN_RETURNED_ATTRS | libc::ATTR_CMN_NAME | ERROR | libc::ATTR_CMN_OBJTYPE | libc::ATTR_CMN_MODTIME;
        want.fileattr = libc::ATTR_FILE_DATALENGTH;
        // A file's own metadata, for an entry the listing doesn't say all of.
        let own = |name: &std::ffi::OsStr| {
            let m = std::fs::symlink_metadata(dir.join(name)).ok()?;
            Some((std::time::Duration::new(u64::try_from(m.mtime()).ok()?, m.mtime_nsec() as u32), m.len()))
        };
        let mut buf = vec![0u64; 1 << 17]; // (1 MiB, aligned for what is read from it)
        let mut out = Vec::new();
        loop {
            // SAFETY: the buffer is ours and of the length given; the entries read below
            // are those the call says it wrote, each within the buffer.
            let got = unsafe { libc::getattrlistbulk(f.as_raw_fd(), (&raw mut want).cast(), buf.as_mut_ptr().cast(), buf.len() * 8, 0) };
            if got < 0 {
                return None;
            }
            if got == 0 {
                return Some(out);
            }
            let bytes = unsafe { std::slice::from_raw_parts(buf.as_ptr().cast::<u8>(), buf.len() * 8) };
            let mut at = 0usize;
            for _ in 0..got {
                let u32_at = |i: usize| bytes.get(i..i + 4).map(|b| u32::from_ne_bytes(b.try_into().unwrap()));
                let i64_at = |i: usize| bytes.get(i..i + 8).map(|b| i64::from_ne_bytes(b.try_into().unwrap()));
                let len = u32_at(at)? as usize;
                // (its length, then the attributes returned: common, volume, directory, file, fork)
                let (common, file) = (u32_at(at + 4)?, u32_at(at + 16)?);
                let mut i = at + 24;
                let mut name = None;
                if common & libc::ATTR_CMN_NAME != 0 {
                    // (where the name is from here, and its length with the NUL ending it)
                    let (off, n) = (u32_at(i)? as i32, u32_at(i + 4)? as usize);
                    let from = (i as i64 + off as i64) as usize;
                    name = Some(std::ffi::OsStr::from_bytes(bytes.get(from..from + n.checked_sub(1)?)?).to_owned());
                    i += 8;
                }
                let mut error = 0;
                if common & ERROR != 0 {
                    error = u32_at(i)?;
                    i += 4;
                }
                let mut kind = 0;
                if common & libc::ATTR_CMN_OBJTYPE != 0 {
                    kind = u32_at(i)?;
                    i += 4;
                }
                let mut time = None;
                if common & libc::ATTR_CMN_MODTIME != 0 {
                    time = u64::try_from(i64_at(i)?).ok().map(|s| (s, i64_at(i + 8)));
                    i += 16;
                }
                let size = if file & libc::ATTR_FILE_DATALENGTH != 0 { i64_at(i) } else { None };
                at += len;
                let Some(name) = name else { continue };
                let said = match (error, kind, time, size) {
                    (0, REGULAR, Some((s, Some(ns))), Some(size)) => Some((std::time::Duration::new(s, ns as u32), size as u64)),
                    _ => None,
                };
                if let Some((t, size)) = said.or_else(|| own(&name)) {
                    out.push((name, t, size));
                }
            }
        }
    }
    #[cfg(not(target_os = "macos"))]
    {
        let _ = dir;
        None
    }
}

#[cfg(all(test, target_os = "macos"))]
mod listed_tests {
    #[test]
    fn a_listing_says_what_each_files_metadata_says() {
        use std::os::unix::fs::MetadataExt;
        let d = std::env::temp_dir().join(format!("editbrain-listed-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&d);
        std::fs::create_dir_all(d.join("sub")).unwrap();
        for k in 0..300 {
            std::fs::write(d.join(format!("{k}.json")), vec![b'x'; k]).unwrap();
        }
        std::os::unix::fs::symlink(d.join("7.json"), d.join("link")).unwrap();
        let mut got = super::listed_with_times(&d).unwrap();
        got.sort();
        let mut by_one: Vec<_> = std::fs::read_dir(&d)
            .unwrap()
            .flatten()
            .map(|e| {
                let m = e.metadata().unwrap();
                (e.file_name(), std::time::Duration::new(m.mtime() as u64, m.mtime_nsec() as u32), m.len())
            })
            .collect();
        by_one.sort();
        assert_eq!(got.len(), 302);
        assert_eq!(got, by_one);
        let _ = std::fs::remove_dir_all(&d);
    }
}

/// The drive a file is on, as a number to compare (Unix's st_dev); None where std can't
/// say yet (Windows).
pub fn device(m: &std::fs::Metadata) -> Option<u64> {
    #[cfg(unix)]
    {
        Some(std::os::unix::fs::MetadataExt::dev(m))
    }
    #[cfg(not(unix))]
    {
        let _ = m;
        None
    }
}

/// A file's identity on its drive, (drive, file number): the same file however it is
/// reached. None where std can't say yet (Windows).
pub fn identity(m: &std::fs::Metadata) -> Option<(u64, u64)> {
    #[cfg(unix)]
    {
        use std::os::unix::fs::MetadataExt;
        Some((m.dev(), m.ino()))
    }
    #[cfg(not(unix))]
    {
        let _ = m;
        None
    }
}

/// The identity of the file at `path`, (drive, file number): the same however it is
/// reached, kept through a rename, another file's once it is replaced. On Unix identity's
/// (st_dev, st_ino); on Windows the volume's serial number and the file's index, from a
/// handle (GetFileInformationByHandle; std's metadata doesn't give them yet). None if it
/// can't be opened.
pub fn file_identity(path: &std::path::Path) -> Option<(u64, u64)> {
    #[cfg(unix)]
    {
        identity(&std::fs::metadata(path).ok()?)
    }
    #[cfg(windows)]
    {
        use std::os::windows::ffi::OsStrExt;
        use windows_sys::Win32::Foundation::{CloseHandle, INVALID_HANDLE_VALUE};
        use windows_sys::Win32::Storage::FileSystem::{
            BY_HANDLE_FILE_INFORMATION, CreateFileW, FILE_FLAG_BACKUP_SEMANTICS, FILE_READ_ATTRIBUTES, FILE_SHARE_DELETE, FILE_SHARE_READ,
            FILE_SHARE_WRITE, GetFileInformationByHandle, OPEN_EXISTING,
        };
        let wide: Vec<u16> = path.as_os_str().encode_wide().chain(std::iter::once(0)).collect();
        // Attributes only, shared every way: never in the way of the file's writer (SQLite),
        // and a folder opens too (BACKUP_SEMANTICS).
        let h = unsafe {
            CreateFileW(wide.as_ptr(), FILE_READ_ATTRIBUTES, FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE, std::ptr::null(), OPEN_EXISTING, FILE_FLAG_BACKUP_SEMANTICS, std::ptr::null_mut())
        };
        if h == INVALID_HANDLE_VALUE {
            return None;
        }
        let mut info: BY_HANDLE_FILE_INFORMATION = unsafe { std::mem::zeroed() };
        let ok = unsafe { GetFileInformationByHandle(h, &mut info) } != 0;
        unsafe { CloseHandle(h) };
        ok.then_some((info.dwVolumeSerialNumber as u64, ((info.nFileIndexHigh as u64) << 32) | info.nFileIndexLow as u64))
    }
    #[cfg(not(any(unix, windows)))]
    {
        let _ = path;
        None
    }
}

/// Whether a folder is sticky (only a file's owner may delete it: a drive's shared
/// .Trash); false where there's no such thing.
pub fn sticky(m: &std::fs::Metadata) -> bool {
    #[cfg(unix)]
    {
        std::os::unix::fs::PermissionsExt::mode(&m.permissions()) & 0o1000 != 0
    }
    #[cfg(not(unix))]
    {
        let _ = m;
        false
    }
}


#[cfg(test)]
mod file_identity_tests {
    use super::file_identity;

    fn folder(name: &str) -> std::path::PathBuf {
        let d = std::env::temp_dir().join(format!("editbrain-identity-{name}-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&d);
        std::fs::create_dir_all(&d).unwrap();
        d
    }

    #[test]
    fn one_file_by_two_paths_is_one_identity() {
        let d = folder("paths");
        std::fs::create_dir(d.join("sub")).unwrap();
        let f = d.join("sub").join("catalog.db");
        std::fs::write(&f, b"x").unwrap();
        let other = d.join("sub").join("..").join("sub").join("catalog.db");
        let a = file_identity(&f).expect("an identity");
        assert_eq!(Some(a), file_identity(&other));
        let _ = std::fs::remove_dir_all(&d);
    }

    #[test]
    fn another_file_is_another_identity() {
        let d = folder("other");
        std::fs::write(d.join("a"), b"x").unwrap();
        std::fs::write(d.join("b"), b"x").unwrap();
        assert_ne!(file_identity(&d.join("a")).unwrap(), file_identity(&d.join("b")).unwrap());
        // Replaced by a new file of the same name: another.
        // The old one kept (moved aside) while the new one is made: deleted first, its
        // inode number could be given to the new file, the same identity (failed once
        // on ext4).
        let was = file_identity(&d.join("a")).unwrap();
        std::fs::rename(d.join("a"), d.join("a.old")).unwrap();
        std::fs::write(d.join("c"), b"y").unwrap();
        std::fs::rename(d.join("c"), d.join("a")).unwrap();
        assert_ne!(Some(was), file_identity(&d.join("a")));
        assert_eq!(None, file_identity(&d.join("none")));
        let _ = std::fs::remove_dir_all(&d);
    }

    #[test]
    fn a_renamed_file_keeps_its_identity() {
        let d = folder("rename");
        std::fs::write(d.join("a"), b"x").unwrap();
        let was = file_identity(&d.join("a")).unwrap();
        std::fs::rename(d.join("a"), d.join("b")).unwrap();
        assert_eq!(Some(was), file_identity(&d.join("b")));
        let _ = std::fs::remove_dir_all(&d);
    }
}

/// How long `modified_soon` waits for storage to answer.
pub const SOON: std::time::Duration = std::time::Duration::from_millis(250);

mod soon {
    use std::collections::HashMap;
    use std::path::{Path, PathBuf};
    use std::sync::mpsc::{Sender, channel};
    use std::sync::{Arc, LazyLock, Mutex};
    use std::time::{Instant, SystemTime};

    type Ask = Box<dyn FnOnce() -> Option<SystemTime> + Send>;
    type Job = (PathBuf, PathBuf, Ask, Sender<Option<SystemTime>>);

    #[derive(Default)]
    struct State {
        /// Each file's change time as its storage last answered it (None: no such file).
        known: HashMap<PathBuf, Option<SystemTime>>,
        /// Each folder with asks not answered yet: how many, and when the oldest was made.
        asked: HashMap<PathBuf, (usize, Instant)>,
        /// When each path asked by `answering` last answered in time.
        answered: HashMap<PathBuf, Instant>,
    }

    /// How long a path that answered is taken as answering without asking again: a
    /// library's folder is asked for each frame and piece of sound played.
    const BELIEVED: std::time::Duration = std::time::Duration::from_secs(1);

    /// The threads that ask, started with the first ask.
    const THREADS: usize = 4;
    static STATE: LazyLock<Arc<Mutex<State>>> = LazyLock::new(Default::default);
    static JOBS: LazyLock<Mutex<Sender<Job>>> = LazyLock::new(|| {
        let (tx, rx) = channel::<Job>();
        let rx = Arc::new(Mutex::new(rx));
        for k in 0..THREADS {
            let (rx, state) = (rx.clone(), STATE.clone());
            let _ = std::thread::Builder::new().name(format!("file-times-{k}")).spawn(move || {
                loop {
                    let job = rx.lock().unwrap().recv();
                    let Ok((path, dir, ask, answer)) = job else { return };
                    let got = ask();
                    let mut st = state.lock().unwrap();
                    st.known.insert(path, got);
                    if let Some(a) = st.asked.get_mut(&dir) {
                        a.0 -= 1;
                        if a.0 == 0 {
                            st.asked.remove(&dir);
                        }
                    }
                    drop(st);
                    let _ = answer.send(got);
                }
            });
        }
        Mutex::new(tx)
    });

    pub fn modified(path: &Path, ask: Ask) -> Option<SystemTime> {
        answered(path, ask).flatten()
    }

    /// Whether the storage holding `path` answers about it within SOON. Asked of `path`
    /// itself, not its folder, so one drive that has stopped answering (a USB drive
    /// unplugged, not yet given up on by the system: minutes) holds up no other path
    /// beside it. While an ask of it is still unanswered after SOON, false at once.
    /// One that answered less than BELIEVED ago is taken as answering, not asked again.
    pub fn answering(path: &Path, ask: Ask) -> bool {
        let key = path.to_path_buf();
        let rx = {
            let mut st = STATE.lock().unwrap();
            if st.answered.get(&key).is_some_and(|t| t.elapsed() < BELIEVED) {
                return true;
            }
            if st.asked.get(&key).is_some_and(|a| a.1.elapsed() >= super::SOON) {
                return false;
            }
            let (tx, rx) = channel();
            if JOBS.lock().unwrap().send((key.clone(), key.clone(), ask, tx)).is_err() {
                return false;
            }
            let now = Instant::now();
            st.asked.entry(key).and_modify(|a| a.0 += 1).or_insert((1, now));
            rx
        };
        let ok = rx.recv_timeout(super::SOON).is_ok();
        let mut st = STATE.lock().unwrap();
        if ok {
            st.answered.insert(path.to_path_buf(), Instant::now());
        } else {
            st.answered.remove(path);
        }
        ok
    }

    /// The storage's answer for `path` (its change time, or None for no such file), or
    /// the one it last gave while it does not answer; None when it has never answered
    /// for this file.
    pub fn answered(path: &Path, ask: Ask) -> Option<Option<SystemTime>> {
        let dir = path.parent().unwrap_or(path).to_path_buf();
        let rx = {
            let mut st = STATE.lock().unwrap();
            // Its folder has not answered for a while: what is known, at once.
            if st.asked.get(&dir).is_some_and(|a| a.1.elapsed() >= super::SOON) {
                return st.known.get(path).copied();
            }
            let (tx, rx) = channel();
            if JOBS.lock().unwrap().send((path.to_path_buf(), dir.clone(), ask, tx)).is_err() {
                return st.known.get(path).copied();
            }
            let now = Instant::now();
            st.asked.entry(dir).and_modify(|a| a.0 += 1).or_insert((1, now));
            rx
        };
        match rx.recv_timeout(super::SOON) {
            Ok(got) => Some(got),
            Err(_) => STATE.lock().unwrap().known.get(path).copied(),
        }
    }
}

/// When the file at `path` was last changed (None: there is none), without holding the
/// caller long on storage that has stopped answering: for a thread that must go on
/// answering, like the engine's. The storage is asked on another thread and waited for
/// SOON at most; past that, and from then until the folder answers again, the answer is
/// the one it last gave (None for a file never seen), at once. Storage that answers
/// gives the same as asking it directly.
pub fn modified_soon(path: &Path) -> Option<std::time::SystemTime> {
    let p = path.to_path_buf();
    soon::modified(path, Box::new(move || std::fs::metadata(&p).and_then(|m| m.modified()).ok()))
}

/// Whether there is a file at `path`, asked as `modified_soon` asks: Some(false) only
/// when its storage says there is none (now, or when it last answered); None when the
/// storage has not answered in SOON and never has for this file. A caller that must go
/// on answering takes None as "there, as far as anyone knows" and lets whoever reads
/// the file find out. An error that is not "no such file" counts as there too.
pub fn there_soon(path: &Path) -> Option<bool> {
    let p = path.to_path_buf();
    let ask = move || match std::fs::metadata(&p) {
        Ok(m) => Some(m.modified().unwrap_or(std::time::SystemTime::UNIX_EPOCH)),
        Err(e) if e.kind() == std::io::ErrorKind::NotFound => None,
        Err(_) => Some(std::time::SystemTime::UNIX_EPOCH),
    };
    soon::answered(path, Box::new(ask)).map(|t| t.is_some())
}

/// Whether the drive or share holding `path` answers within SOON (whether or not there
/// is anything at `path`): for a thread that must go on answering, before it looks
/// through a folder (a media location, a library) on storage that may have gone away.
/// false at once while an earlier ask of `path` is still unanswered.
pub fn answers_soon(path: &Path) -> bool {
    let p = path.to_path_buf();
    soon::answering(path, Box::new(move || std::fs::symlink_metadata(&p).ok().and_then(|m| m.modified().ok())))
}

#[cfg(test)]
mod soon_tests {
    use super::*;
    use std::sync::mpsc::channel;
    use std::time::{Duration, Instant, SystemTime};

    #[test]
    fn a_file_time_is_the_storage_s_and_what_was_known_while_it_does_not_answer() {
        let dir = std::env::temp_dir().join(format!("editbrain-soon-{}", std::process::id()));
        std::fs::create_dir_all(&dir).unwrap();
        let file = dir.join("a.json");
        assert_eq!(modified_soon(&file), None, "no such file");
        std::fs::write(&file, b"1").unwrap();
        let first = modified_soon(&file);
        assert_eq!(first, std::fs::metadata(&file).unwrap().modified().ok(), "as the storage has it");

        // Storage that stops answering: a folder of its own, asked through an ask that waits.
        let away = dir.join("away");
        let (one, other) = (away.join("one.json"), away.join("other.json"));
        let at = SystemTime::UNIX_EPOCH + Duration::from_secs(1_000);
        assert_eq!(soon::modified(&one, Box::new(move || Some(at))), Some(at));
        let (release, held) = channel::<()>();
        let later = at + Duration::from_secs(5);
        let t0 = Instant::now();
        let got = soon::modified(&one, Box::new(move || {
            let _ = held.recv();
            Some(later)
        }));
        assert!(got == Some(at) && t0.elapsed() >= SOON && t0.elapsed() < SOON * 4, "not answered in time: what was known, after the wait ({:?})", t0.elapsed());
        let t0 = Instant::now();
        assert_eq!(soon::modified(&one, Box::new(|| panic!("not asked while its folder does not answer"))), Some(at));
        assert_eq!(soon::modified(&other, Box::new(|| panic!("nor another file of the folder"))), None, "a file never seen there: none");
        assert!(t0.elapsed() < SOON / 2, "and at once ({:?})", t0.elapsed());
        assert_eq!(modified_soon(&file), first, "other folders are asked as ever");
        // Whether a file is there: the storage's answer; unknown where it never answered.
        assert_eq!(there_soon(&file), Some(true));
        assert_eq!(there_soon(&dir.join("none.mov")), Some(false), "the storage says there is none");
        assert_eq!(soon::answered(&one, Box::new(|| panic!("not asked"))), Some(Some(at)), "known from before, while its folder does not answer");
        assert_eq!(soon::answered(&away.join("never.mov"), Box::new(|| panic!("not asked"))), None, "never answered for: not known, which is not the same as none");
        // It answers again: the late answer is kept, and the next ask is the storage's.
        release.send(()).unwrap();
        let t0 = Instant::now();
        while soon::modified(&one, Box::new(move || Some(later))) != Some(later) {
            assert!(t0.elapsed() < Duration::from_secs(5), "answered again");
            std::thread::sleep(Duration::from_millis(10));
        }
        let _ = std::fs::remove_dir_all(&dir);
    }
}

#[cfg(test)]
mod answering_tests {
    use super::*;
    use std::sync::mpsc::channel;
    use std::time::Instant;

    /// A drive that stops answering: false after SOON, then false at once while its ask
    /// is unanswered; a path beside it (same folder) is asked as ever; once it answers,
    /// true again.
    #[test]
    fn a_path_whose_storage_does_not_answer_is_said_so_soon() {
        let dir = std::env::temp_dir().join(format!("editbrain-answering-{}", std::process::id()));
        std::fs::create_dir_all(&dir).unwrap();
        assert!(answers_soon(&dir), "a folder here answers");
        assert!(answers_soon(&dir.join("none")), "so does a path with nothing at it");
        let (away, beside) = (dir.join("away"), dir.join("beside"));
        let (release, held) = channel::<()>();
        let t0 = Instant::now();
        assert!(!soon::answering(&away, Box::new(move || {
            let _ = held.recv();
            None
        })));
        assert!(t0.elapsed() >= SOON && t0.elapsed() < SOON * 4, "waited SOON ({:?})", t0.elapsed());
        let t0 = Instant::now();
        assert!(!soon::answering(&away, Box::new(|| panic!("not asked again while unanswered"))));
        assert!(t0.elapsed() < SOON / 2, "and at once ({:?})", t0.elapsed());
        assert!(answers_soon(&beside), "another path in the same folder is not held up");
        release.send(()).unwrap();
        let t0 = Instant::now();
        while !answers_soon(&away) {
            assert!(t0.elapsed() < SOON * 20, "answers again once its ask is answered");
            std::thread::sleep(SOON / 5);
        }
        let t0 = Instant::now();
        for _ in 0..10_000 {
            assert!(answers_soon(&dir));
        }
        assert!(t0.elapsed() < SOON, "a path that answered is believed, not asked each time ({:?})", t0.elapsed());
        let _ = std::fs::remove_dir_all(&dir);
    }
}
