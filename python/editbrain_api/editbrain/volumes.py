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
