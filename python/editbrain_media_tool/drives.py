"""The drives a job may use (docs/media-tool.md, "Drives, allowed per job"): each of the
machine's media locations Off, Look only or Can write for this job. New drives start
Off; the last job's choices are offered again (Same as the last job), never assumed.

The choices are kept per machine in media-tool.json beside the engine's settings, as
the job's, not as a setting of editbrain's."""

import json
import os
import shutil

from editbrain import text as TX

OFF, LOOK, WRITE = "off", "look", "write"
MODES = ((OFF, TX.tr_later("Off")), (LOOK, TX.tr_later("Look only")), (WRITE, TX.tr_later("Can write")))


def config_dir():
    from editbrain import runtime
    return os.environ.get("EDITBRAIN_CONFIG") or os.path.join(runtime.config_home(), "editbrain")


def kept_path():
    return os.path.join(config_dir(), "media-tool.json")


def read_kept():
    try:
        with open(kept_path(), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def write_kept(data):
    os.makedirs(config_dir(), exist_ok=True)
    tmp = kept_path() + ".part"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1, sort_keys=True)
    os.replace(tmp, kept_path())


def last_job():
    """The last job's choices: {location: mode}."""
    return dict(read_kept().get("drives") or {})


def keep_job(choices):
    data = read_kept()
    data["drives"] = dict(choices)
    write_kept(data)


def drives(engine):
    """The machine's media locations as drives: [{"name", "path", "online", "free",
    "total", "writable" (the system lets this machine write there), "parts" (library
    parts on it)}], by name."""
    locs = dict(engine.status().media_locations)
    parts = {}
    try:
        for p in engine.libraries():
            if p.get("location"):
                parts[p["location"]] = parts.get(p["location"], 0) + 1
    except Exception:  # noqa: BLE001  (listed without counts)
        pass
    out = []
    for name in sorted(locs, key=str.lower):
        path = locs[name]
        online = os.path.isdir(path)
        free = total = 0
        if online:
            try:
                u = shutil.disk_usage(path)
                free, total = u.free, u.total
            except OSError:
                pass
        out.append({"name": name, "path": path, "online": online, "free": free, "total": total,
                    "writable": online and writable(path), "parts": parts.get(name, 0)})
    return out


def writable(path):
    """Whether this machine may add files in the folder `path`, asked without writing
    anything there. On Windows os.access reads only the read-only attribute, which a
    folder doesn't have: the folder is opened asking to add a file (FILE_ADD_FILE), which
    its access list answers, and a read-only volume (a share, a disc) is not writable."""
    if os.name != "nt":
        return os.access(path, os.W_OK)
    import ctypes
    from ctypes import wintypes
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.GetVolumePathNameW.argtypes = [wintypes.LPCWSTR, wintypes.LPWSTR, wintypes.DWORD]
    k32.GetVolumeInformationW.argtypes = [wintypes.LPCWSTR, wintypes.LPWSTR, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD),
                                          ctypes.POINTER(wintypes.DWORD), ctypes.POINTER(wintypes.DWORD), wintypes.LPWSTR, wintypes.DWORD]
    root = ctypes.create_unicode_buffer(1024)
    flags = wintypes.DWORD()
    if (k32.GetVolumePathNameW(path, root, len(root))
            and k32.GetVolumeInformationW(root.value, None, 0, None, None, ctypes.byref(flags), None, 0)
            and flags.value & 0x00080000):  # FILE_READ_ONLY_VOLUME
        return False
    k32.CreateFileW.restype = wintypes.HANDLE
    k32.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
    k32.CloseHandle.argtypes = [wintypes.HANDLE]
    # FILE_ADD_FILE; shared every way (nothing of anyone else's is held up); OPEN_EXISTING;
    # FILE_FLAG_BACKUP_SEMANTICS, which a folder is opened with.
    h = k32.CreateFileW(path, 0x2, 0x7, None, 3, 0x02000000, None)
    if h is None or h == wintypes.HANDLE(-1).value:
        return False
    k32.CloseHandle(h)
    return True


def location_of(engine, path):
    """The media location `path` is in (the deepest), by name, or ""."""
    best = ("", -1)
    for name, root in dict(engine.status().media_locations).items():
        r = os.path.realpath(root)
        p = os.path.realpath(path)
        if (p == r or p.startswith(r.rstrip(os.sep) + os.sep)) and len(r) > best[1]:
            best = (name, len(r))
    return best[0]


def size_text(n):
    for unit, k in (("TB", 1e12), ("GB", 1e9), ("MB", 1e6), ("KB", 1e3)):
        if n >= k:
            v = n / k
            return f"{v:.1f} {unit}" if v < 10 else f"{v:.0f} {unit}"
    return f"{n} bytes"


class Job:
    """The drive choices this job runs under: what every tab and command asks."""

    def __init__(self):
        self.choices = {}  # location: mode; a location not in it is off
        self.started = False  # Use these drives pressed

    def mode(self, location):
        return self.choices.get(location, OFF)

    def may_read(self, location):
        return self.mode(location) in (LOOK, WRITE)

    def may_write(self, location):
        return self.mode(location) == WRITE

    def named(self, mode):
        return sorted((n for n, m in self.choices.items() if m == mode), key=str.lower)
