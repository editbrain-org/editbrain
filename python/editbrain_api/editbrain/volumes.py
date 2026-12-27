"""The volumes mounted on this machine, for choosers to offer beside home and bookmarks.

On Windows: every volume's mount points (FindFirstVolume and
GetVolumePathNamesForVolumeName), so a volume mounted in a folder rather than at a drive
letter is there too (LucidLink's filespaces, at C:\\Volumes\\<filespace>\\Files), then the
drive letters the volume list doesn't have (network drives). Each only if it can be
opened now. On macOS: what is mounted under /Volumes (drives and network shares), which
Qt's chooser doesn't list (the folder is hidden); the system's own drive, there as a link
to /, is left out. On Linux: none (the file manager's bookmarks and the system's own
places are what it offers).

Asking whether a folder is there never holds its caller up (`dirs`): a network drive whose
server doesn't answer (a mapping left disconnected) takes Windows about 21 s to give up,
and the shell asked on its interface thread at every drop, open and quit. Each
is asked on a thread of its own and given TIMEOUT; one that hasn't answered by then is left
out, and its drive isn't asked again while that question is still waiting.
"""

import os
import sys
import threading
import time

TIMEOUT = 0.5  # seconds a folder is given to say it is there

_lock = threading.Lock()
_waiting = {}  # drive (or share): its questions still unanswered


def _drive(p):
    """What a slow answer belongs to: the drive or share a path is on."""
    d = os.path.splitdrive(p)[0]
    return os.path.normcase(d or p)


def dirs(paths, timeout=TIMEOUT):
    """Those of `paths` that are folders now, in order, asked all at once and given
    `timeout` seconds in all; a path on a drive still not answering an earlier call's
    question isn't asked again, and is left out. Several paths on one drive in one call are
    each asked."""
    paths = list(paths)
    found = {}
    asked = []

    def ask(p, drive):
        try:
            found[p] = os.path.isdir(p)
        finally:
            with _lock:
                _waiting[drive] -= 1
                if not _waiting[drive]:
                    del _waiting[drive]

    # Drives slow from before this call: what this call asks itself doesn't count.
    with _lock:
        slow = set(_waiting)
    for p in paths:
        drive = _drive(p)
        if drive in slow:
            continue
        with _lock:
            _waiting[drive] = _waiting.get(drive, 0) + 1
        t = threading.Thread(target=ask, args=(p, drive), daemon=True, name="volume-ask")
        t.start()
        asked.append(t)
    until = time.monotonic() + timeout
    for t in asked:
        t.join(max(0.0, until - time.monotonic()))
    return [p for p in paths if found.get(p)]


def mounted():
    """[path], the system's own drive (C:\\) left out, each once, in the system's order."""
    if sys.platform == "darwin":
        try:
            names = sorted(os.listdir("/Volumes"), key=str.lower)
        except OSError:
            return []
        each = [os.path.join("/Volumes", n) for n in names if not n.startswith(".")]
        return dirs([p for p in each if not os.path.islink(p)])
    if os.name != "nt":
        return []
    import ctypes
    from ctypes import wintypes
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.FindFirstVolumeW.restype = wintypes.HANDLE
    k32.FindFirstVolumeW.argtypes = [wintypes.LPWSTR, wintypes.DWORD]
    k32.FindNextVolumeW.argtypes = [wintypes.HANDLE, wintypes.LPWSTR, wintypes.DWORD]
    k32.FindVolumeClose.argtypes = [wintypes.HANDLE]
    k32.GetVolumePathNamesForVolumeNameW.argtypes = [wintypes.LPCWSTR, wintypes.LPWSTR, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD)]
    paths = []
    name = ctypes.create_unicode_buffer(1024)
    h = k32.FindFirstVolumeW(name, len(name))
    if h and h != wintypes.HANDLE(-1).value:
        try:
            while True:
                buf = ctypes.create_unicode_buffer(4096)
                n = wintypes.DWORD()
                if k32.GetVolumePathNamesForVolumeNameW(name.value, buf, len(buf), ctypes.byref(n)):
                    paths += [p for p in buf[:n.value].split("\0") if p]
                if not k32.FindNextVolumeW(h, name, len(name)):
                    break
        finally:
            k32.FindVolumeClose(h)
    drives = ctypes.create_unicode_buffer(1024)
    n = k32.GetLogicalDriveStringsW(len(drives), drives)
    paths += [p for p in drives[:n].split("\0") if p]
    system = os.path.normcase(os.environ.get("SystemDrive", "C:") + "\\")
    seen, each = {system}, []
    for p in paths:
        key = os.path.normcase(p)
        if key not in seen:
            seen.add(key)
            each.append(p)
    return [os.path.normpath(p) for p in dirs(each)]


# A first media location: the folder offered where a machine has none.

LOCAL_FILESYSTEMS = {"ext2", "ext3", "ext4", "xfs", "btrfs", "zfs", "f2fs", "bcachefs", "ntfs", "ntfs3", "fuseblk", "exfat"}
NOT_FOR_MEDIA = ("/boot", "/efi", "/snap", "/run", "/var/lib", "/sys", "/proc", "/dev", "/nix")
FOLDER = "editbrain media"  # not text: the folder made for it, a name on the drive
MIN_FREE = 20 * 1000 ** 3  # a drive with less room than this is not offered


def local_drives():
    """[mount point] of this machine's own drives: the system's and every other disk in
    or plugged into it, each once. Network drives and shares are left out (media goes
    there when the user says so), and on Windows drives that say they are removable
    (sticks, cards) and volumes with no disk under them (a LucidLink filespace says it is
    a fixed drive, of a petabyte, all of it free)."""
    if os.name == "nt":
        import ctypes
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.GetDriveTypeW.argtypes = [ctypes.c_wchar_p]
        system = os.environ.get("SystemDrive", "C:") + "\\"
        root = lambda p: p if p.endswith("\\") else p + "\\"  # noqa: E731
        return [p for p in [system, *mounted()] if k32.GetDriveTypeW(root(p)) == 3 and _on_a_disk(root(p))]  # DRIVE_FIXED
    if sys.platform == "darwin":
        import subprocess
        try:
            out = subprocess.run(["/sbin/mount"], capture_output=True, text=True, timeout=5).stdout
        except (OSError, subprocess.SubprocessError):
            return ["/"]
        # The system's drive always: "/" is mounted read-only (the sealed system), but the
        # home folder is on that drive's data volume, which stat gives as "/"'s own.
        found = ["/"]
        for line in out.splitlines():  # "/dev/disk3s1 on /Volumes/Media (apfs, local, journaled)"
            dev, _, rest = line.partition(" on ")
            at, _, flags = rest.rpartition(" (")
            if dev.startswith("/dev/") and "local" in flags and "read-only" not in flags and at.startswith("/Volumes/"):
                found.append(at)
        return found
    found = []
    try:
        with open("/proc/mounts", encoding="utf-8") as f:
            for line in f:
                dev, at, kind = (line.split() + ["", "", ""])[:3]
                at = at.replace("\\040", " ")
                if dev.startswith("/dev/") and kind in LOCAL_FILESYSTEMS and not any(at == n or at.startswith(n + "/") for n in NOT_FOR_MEDIA):
                    found.append(at)
    except OSError:
        pass
    return found or ["/"]


def _on_a_disk(root):
    """Whether the Windows volume mounted at `root` (ending in a backslash) lies on a disk:
    asked for the disk extents it covers (IOCTL_VOLUME_GET_VOLUME_DISK_EXTENTS), which a
    file system with no disk under it (LucidLink's) cannot give. True when it can't be
    asked (no volume name, not opened): only a volume that says it has no extents is left
    out."""
    import ctypes
    from ctypes import wintypes
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.GetVolumeNameForVolumeMountPointW.argtypes = [wintypes.LPCWSTR, wintypes.LPWSTR, wintypes.DWORD]
    k32.CreateFileW.restype = wintypes.HANDLE
    k32.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID, wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
    k32.DeviceIoControl.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPVOID, wintypes.DWORD, wintypes.LPVOID, wintypes.DWORD,
                                    ctypes.POINTER(wintypes.DWORD), wintypes.LPVOID]
    k32.CloseHandle.argtypes = [wintypes.HANDLE]
    name = ctypes.create_unicode_buffer(64)
    if not k32.GetVolumeNameForVolumeMountPointW(root, name, len(name)):
        return True
    # The volume itself, opened to ask about it (no access to its data needed), shared.
    h = k32.CreateFileW(name.value.rstrip("\\"), 0, 3, None, 3, 0, None)  # FILE_SHARE_READ | WRITE, OPEN_EXISTING
    if not h or h == wintypes.HANDLE(-1).value:
        return True
    try:
        out = ctypes.create_string_buffer(32)  # one extent's room; a volume over several disks says ERROR_MORE_DATA
        n = wintypes.DWORD()
        if k32.DeviceIoControl(h, 0x00560000, None, 0, out, len(out), ctypes.byref(n), None):
            return True
        return ctypes.get_last_error() == 234  # ERROR_MORE_DATA
    finally:
        k32.CloseHandle(h)


def media_default(drives=None, usage=None, home=None, min_free=MIN_FREE):
    """The folder to offer for a machine's first media location: on the largest of its
    own drives that can be written and has room, {"path", "drive", "free", "total"}; None
    when no drive will do. On the drive the home folder is on it is the home's video
    folder's "editbrain media"; on any other, "editbrain media" at the top of the drive.
    Nothing is made: whoever takes it makes the folder. `drives`, `usage` and `home` are
    a check's own."""
    import shutil
    usage = usage or shutil.disk_usage
    home = home or os.path.expanduser("~")
    videos = os.path.join(home, "Movies" if sys.platform == "darwin" else "Videos")

    def device(p):
        try:
            return os.stat(p).st_dev
        except OSError:
            return None

    best, seen = None, set()
    for d in (local_drives() if drives is None else drives):
        try:
            u = usage(d)
        except OSError:
            continue
        key = device(d) if drives is None else d
        if key is None or key in seen or u.free < min_free:
            continue
        seen.add(key)
        mine = (device(home) == key) if drives is None else (os.path.normcase(home).startswith(os.path.normcase(d)))
        if not mine and not os.access(d, os.W_OK):
            continue
        if best is None or u.total > best["total"]:
            best = {"path": os.path.join(videos if mine else d, FOLDER), "drive": d, "free": u.free, "total": u.total}
    return best
