"""For the checks: a fresh library for a run in the test-media location (a new one each
run), and the ones left there by runs over an hour ago taken away; the same for the
libraries the engine makes for a check's projects; the preferences a check changes put
back as they were (preferences_kept)."""

import glob
import os
import re
import shutil
import sys
import time

OLD = 3600  # older than any one check holds its library (they time out at 40 minutes)


def library_folder(e, lib):
    """The folder of library `lib` (its id, or already a folder), as the engine lists it."""
    if os.path.isdir(lib):
        return lib
    return next(x["path"] for x in e.libraries() if x["id"] == lib and x.get("path"))


def _preferences_at(e, keys):
    """{key: value} of the preferences `keys` name: a key ending in "." every one it starts."""
    got = {}
    for k in keys:
        got.update({n: v for n, v in e.preferences(k).items() if k.endswith(".") or n == k})
    return got


class preferences_kept:
    """The preferences a check changes, as they were when this was made: put back by
    `put_back` (or on leaving a `with` block, however it leaves), each as it was, and one
    that wasn't there removed (written back as a default it would stay, a setting the
    person never made). A key ending in "." names every key it starts, those made since
    among them. `was` is what they were."""

    def __init__(self, e, *keys):
        self.e, self.keys = e, keys
        self.was = _preferences_at(e, keys)

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.put_back()

    def put_back(self):
        for k in _preferences_at(self.e, self.keys).keys() - self.was.keys():
            self.e.set_preference(k, remove=True)
        for k, v in self.was.items():
            self.e.set_preference(k, v)


def output_was(status):
    """Where renders go and whether they take over, as a check finds them, to put back with
    set_output(folder=, takeover=): the folder "" when none is set (status.output_folder_set
    false), so the default stays the default rather than being set as a folder."""
    return (status.output_folder if status.output_folder_set else "", status.render_takeover)


def transcript_path(e, media):
    """Where media key `media`'s transcript is kept in its library: for a check that
    writes one as the transcriber would, or reads what the engine wrote."""
    lib, _, mid = media.rpartition("#")
    return os.path.join(library_folder(e, lib), "transcripts", f"{mid}.json")


def transcript_at(path):
    """The transcript in the file at `path`, as it is now."""
    import json
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def speakers(tr):
    """The names of the voices in a transcript, by index."""
    return [s.get("name") or f"Speaker {k + 1}" for k, s in enumerate((tr or {}).get("speakers") or [])]


def fresh_library(parent):
    for old in glob.glob(os.path.join(parent, "lib-*")):
        # Made when its name says: opening a catalog can touch its file's time.
        made = os.path.basename(old)[4:].split("-")[0]
        if made.isdigit() and time.time() - int(made) > OLD and os.path.isfile(os.path.join(old, "catalog.db")):
            shutil.rmtree(old, ignore_errors=True)
    # Its maker's process in the name too: two checks in lanes side by side asked in the
    # same second, got one folder and ingested into it from two engines.
    return os.path.join(parent, f"lib-{int(time.time())}-{os.getpid()}")


def prune_project_libraries(root, *names):
    """Take away the libraries the engine made in `root` (the test-media location) for a
    check's projects called `names` (each part named "deletes A_59a60d_edit1", "..._part2",
    or from before parts "deletes A" and "deletes A 47"), once nothing in one has changed
    for over an hour: each run's project is new, so its library is never used again."""
    pattern = re.compile(r"(%s)(( \d+)?|_[0-9a-f]{6}_[^/]+?(_part\d+)?(-\d+)?)" % "|".join(re.escape(n) for n in names))
    for d in os.listdir(root):
        path = os.path.join(root, d)
        if not pattern.fullmatch(d) or not os.path.isfile(os.path.join(path, "catalog.db")):
            continue
        # Not its -shm: listing the libraries opens every catalog, touching that.
        newest = max(os.path.getmtime(p) for p in [path] + glob.glob(os.path.join(path, "catalog.db")) + glob.glob(os.path.join(path, "catalog.db-wal")))
        if time.time() - newest > OLD:
            shutil.rmtree(path, ignore_errors=True)


def probe_streams(path, entries, select=None, count=False):
    """ffprobe's `entries` (a list: codec_name, width...) of each stream of `path` (or of
    the `select`ed ones, "v:0"), as "a,b,c" text a stream, in the order asked (one it lacks left out). Read from
    its JSON: FFmpeg 8 and on list each stream again under its stream groups, which
    doubled the plain csv output (with FFmpeg 9)."""
    import json
    import subprocess
    args = ["ffprobe", "-v", "error"] + (["-count_frames"] if count else []) + (["-select_streams", select] if select else [])
    out = subprocess.run(args + ["-show_entries", "stream=" + ",".join(entries), "-of", "json", path], capture_output=True, text=True, check=True).stdout
    # A stream without an entry (a sound stream's width) leaves it out, as the csv did.
    return [",".join(str(s[k]) for k in entries if k in s) for s in json.loads(out).get("streams", [])]


def asleep():
    """Why the screen can't show the checks' windows now (off, or the session locked), or
    "" if it can. Each desktop is asked its own way: X's DPMS (xset), Cinnamon's
    screensaver (Mint), Hyprland's outputs and Omarchy's lock, the login session's
    lock flag. A desktop without one of these is not asked it. On
    Hyprland, xset says nothing of a locked session whose screens are off, and every
    check that reads the screen then fails in its own confusing way."""
    import json
    import subprocess

    def out(*cmd):
        try:
            return subprocess.run(cmd, capture_output=True, text=True, timeout=3).stdout
        except (OSError, subprocess.TimeoutExpired):
            return ""
    if os.name == "nt":
        return windows_locked()
    if "Monitor is Off" in out("xset", "q"):
        return "the screen is off (X's DPMS)"
    if "is active" in out("cinnamon-screensaver-command", "-q"):
        return "the screensaver is on"
    if out("omarchy-shell", "lock", "isLocked").strip() == "true":
        return "the session is locked (Omarchy)"
    if "LockedHint=yes" in out("loginctl", "show-session", "self", "-p", "LockedHint"):
        return "the session is locked"
    try:
        mons = json.loads(out("hyprctl", "monitors", "-j") or "[]")
    except ValueError:
        mons = []
    off = [m["name"] for m in mons if not m.get("dpmsStatus", True)]
    if off:
        return f"the screen is off ({', '.join(off)}, Hyprland)"
    return ""



def windows_locked():
    """On Windows: "the session is locked" when the input desktop isn't this session's to
    switch to (the lock screen, or a UAC prompt, has it), else ""."""
    import ctypes
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.OpenInputDesktop.restype = ctypes.c_void_p
    desk = user32.OpenInputDesktop(0, False, 0x0100)  # DESKTOP_SWITCHDESKTOP
    if not desk:
        return "the session is locked"
    try:
        return "" if user32.SwitchDesktop(ctypes.c_void_p(desk)) else "the session is locked"
    finally:
        user32.CloseDesktop(ctypes.c_void_p(desk))

def screen_pixels(window):
    """What window `window` (an HWND) shows on Windows, as xwd gives it on X11: (width,
    height, row stride, B G R A bytes, rows top down). Its top-level window drawn as the
    compositor has it (PrintWindow with PW_RENDERFULLCONTENT, which takes in what DirectX
    and Vulkan present into it), then cut to the window's inside: the window may be covered
    (a check's window opened behind another program's), which reading the screen at its
    place would read instead. Read from the screen as before where PrintWindow can't."""
    # PrintWindow asks the window's own thread to draw it: one not answering its messages (a
    # client waiting on its input with its window up) would hold this up for good, so a
    # window that doesn't answer at once is read from the screen.
    if _answers(window):
        try:
            return _printed_pixels(window)
        except RuntimeError:
            pass
    return _screen_read_pixels(window)


def _answers(window, ms=300):
    """Whether window `window`'s top-level window's thread answers a message within `ms`."""
    import ctypes
    from ctypes import wintypes
    user32 = ctypes.windll.user32
    user32.GetAncestor.restype = wintypes.HWND
    user32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
    user32.SendMessageTimeoutW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM, wintypes.UINT, wintypes.UINT, ctypes.c_void_p]
    top = user32.GetAncestor(wintypes.HWND(int(window)), 2) or int(window)  # GA_ROOT
    result = ctypes.c_size_t()
    # WM_NULL, SMTO_ABORTIFHUNG
    return bool(user32.SendMessageTimeoutW(top, 0, 0, 0, 0x0002, ms, ctypes.byref(result)))


def _printed_pixels(window):
    import ctypes
    from ctypes import wintypes
    user32, gdi32 = ctypes.windll.user32, ctypes.windll.gdi32
    user32.GetDC.restype = wintypes.HDC
    user32.GetAncestor.restype = wintypes.HWND
    gdi32.CreateCompatibleDC.restype = wintypes.HDC
    gdi32.CreateCompatibleBitmap.restype = wintypes.HBITMAP
    gdi32.SelectObject.restype = wintypes.HGDIOBJ
    for f, args in ((user32.GetDC, [wintypes.HWND]), (user32.ReleaseDC, [wintypes.HWND, wintypes.HDC]), (user32.GetAncestor, [wintypes.HWND, wintypes.UINT]),
                    (user32.PrintWindow, [wintypes.HWND, wintypes.HDC, wintypes.UINT]),
                    (gdi32.CreateCompatibleDC, [wintypes.HDC]), (gdi32.CreateCompatibleBitmap, [wintypes.HDC, ctypes.c_int, ctypes.c_int]),
                    (gdi32.SelectObject, [wintypes.HDC, wintypes.HGDIOBJ]), (gdi32.DeleteObject, [wintypes.HGDIOBJ]), (gdi32.DeleteDC, [wintypes.HDC]),
                    (gdi32.GetDIBits, [wintypes.HDC, wintypes.HBITMAP, wintypes.UINT, wintypes.UINT, ctypes.c_void_p, ctypes.c_void_p, wintypes.UINT])):
        f.argtypes = args
    hwnd = wintypes.HWND(int(window))
    top = user32.GetAncestor(hwnd, 2) or hwnd  # GA_ROOT
    r, tr = wintypes.RECT(), wintypes.RECT()
    if not user32.GetClientRect(hwnd, ctypes.byref(r)) or not user32.GetWindowRect(top, ctypes.byref(tr)):
        raise RuntimeError(f"no window {int(window):#x}")
    at = wintypes.POINT(0, 0)
    user32.ClientToScreen(hwnd, ctypes.byref(at))
    w, h = r.right - r.left, r.bottom - r.top
    tw, th = tr.right - tr.left, tr.bottom - tr.top
    ox, oy = at.x - tr.left, at.y - tr.top
    if w <= 0 or h <= 0 or ox < 0 or oy < 0 or ox + w > tw or oy + h > th:
        raise RuntimeError(f"window {int(window):#x} is {w}x{h} at {ox},{oy} of {tw}x{th}")
    screen = user32.GetDC(None)
    mem = gdi32.CreateCompatibleDC(screen)
    bmp = gdi32.CreateCompatibleBitmap(screen, tw, th)
    old = gdi32.SelectObject(mem, bmp)
    try:
        if not user32.PrintWindow(top, mem, 2):  # PW_RENDERFULLCONTENT
            raise RuntimeError("PrintWindow couldn't draw it")

        class Header(ctypes.Structure):
            _fields_ = [("biSize", wintypes.DWORD), ("biWidth", ctypes.c_long), ("biHeight", ctypes.c_long), ("biPlanes", wintypes.WORD),
                        ("biBitCount", wintypes.WORD), ("biCompression", wintypes.DWORD), ("biSizeImage", wintypes.DWORD),
                        ("biXPelsPerMeter", ctypes.c_long), ("biYPelsPerMeter", ctypes.c_long), ("biClrUsed", wintypes.DWORD),
                        ("biClrImportant", wintypes.DWORD)]

        hdr = Header(ctypes.sizeof(Header), tw, -th, 1, 32, 0, 0, 0, 0, 0, 0)  # top-down, BI_RGB
        buf = ctypes.create_string_buffer(tw * th * 4)
        gdi32.SelectObject(mem, old)
        if gdi32.GetDIBits(mem, bmp, 0, th, buf, ctypes.byref(hdr), 0) != th:
            raise RuntimeError("the window's pixels couldn't be read")
        raw = buf.raw
        rows = b"".join(raw[(oy + y) * tw * 4 + ox * 4:(oy + y) * tw * 4 + (ox + w) * 4] for y in range(h))
        return w, h, w * 4, rows
    finally:
        gdi32.DeleteObject(bmp)
        gdi32.DeleteDC(mem)
        user32.ReleaseDC(None, screen)


def _screen_read_pixels(window):
    """What the screen shows at window `window`'s place: the window has to be on screen and
    uncovered, as for xwd."""
    import ctypes
    from ctypes import wintypes
    user32, gdi32 = ctypes.windll.user32, ctypes.windll.gdi32
    user32.GetDC.restype = wintypes.HDC
    gdi32.CreateCompatibleDC.restype = wintypes.HDC
    gdi32.CreateCompatibleBitmap.restype = wintypes.HBITMAP
    gdi32.SelectObject.restype = wintypes.HGDIOBJ
    for f, args in ((user32.GetDC, [wintypes.HWND]), (user32.ReleaseDC, [wintypes.HWND, wintypes.HDC]),
                    (gdi32.CreateCompatibleDC, [wintypes.HDC]), (gdi32.CreateCompatibleBitmap, [wintypes.HDC, ctypes.c_int, ctypes.c_int]),
                    (gdi32.SelectObject, [wintypes.HDC, wintypes.HGDIOBJ]), (gdi32.DeleteObject, [wintypes.HGDIOBJ]), (gdi32.DeleteDC, [wintypes.HDC]),
                    (gdi32.BitBlt, [wintypes.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.HDC, ctypes.c_int, ctypes.c_int, wintypes.DWORD]),
                    (gdi32.GetDIBits, [wintypes.HDC, wintypes.HBITMAP, wintypes.UINT, wintypes.UINT, ctypes.c_void_p, ctypes.c_void_p, wintypes.UINT])):
        f.argtypes = args
    hwnd = wintypes.HWND(int(window))
    r = wintypes.RECT()
    if not user32.GetClientRect(hwnd, ctypes.byref(r)):
        raise RuntimeError(f"no window {int(window):#x}")
    top_left = wintypes.POINT(0, 0)
    user32.ClientToScreen(hwnd, ctypes.byref(top_left))
    w, h = r.right - r.left, r.bottom - r.top
    if w <= 0 or h <= 0:
        raise RuntimeError(f"window {int(window):#x} is {w}x{h}")
    screen = user32.GetDC(None)
    mem = gdi32.CreateCompatibleDC(screen)
    bmp = gdi32.CreateCompatibleBitmap(screen, w, h)
    old = gdi32.SelectObject(mem, bmp)
    try:
        SRCCOPY = 0x00CC0020
        if not gdi32.BitBlt(mem, 0, 0, w, h, screen, top_left.x, top_left.y, SRCCOPY):
            raise RuntimeError("the screen couldn't be read")

        class Header(ctypes.Structure):
            _fields_ = [("biSize", wintypes.DWORD), ("biWidth", ctypes.c_long), ("biHeight", ctypes.c_long), ("biPlanes", wintypes.WORD),
                        ("biBitCount", wintypes.WORD), ("biCompression", wintypes.DWORD), ("biSizeImage", wintypes.DWORD),
                        ("biXPelsPerMeter", ctypes.c_long), ("biYPelsPerMeter", ctypes.c_long), ("biClrUsed", wintypes.DWORD),
                        ("biClrImportant", wintypes.DWORD)]

        hdr = Header(ctypes.sizeof(Header), w, -h, 1, 32, 0, 0, 0, 0, 0, 0)  # top-down, BI_RGB
        buf = ctypes.create_string_buffer(w * h * 4)
        gdi32.SelectObject(mem, old)
        if gdi32.GetDIBits(mem, bmp, 0, h, buf, ctypes.byref(hdr), 0) != h:
            raise RuntimeError("the screen's pixels couldn't be read")
        return w, h, w * 4, buf.raw
    finally:
        gdi32.DeleteObject(bmp)
        gdi32.DeleteDC(mem)
        user32.ReleaseDC(None, screen)


STAND_IN_SITE = '''import os, runpy, sys
# A stand-in program in place of this environment's Python (check_media.stand_in_python):
# run as the interpreter was asked to run a script, it gets the arguments the interpreter
# would have (the interpreter first), then ends the process.
sys.argv = [sys.executable] + sys.argv
code = 0
try:
    runpy.run_path(STAND_IN, run_name="__main__")
except SystemExit as e:
    code = e.code if isinstance(e.code, int) else (0 if e.code is None else 1)
except BaseException:
    import traceback
    traceback.print_exc()
    code = 1
sys.stdout.flush()
sys.stderr.flush()
os._exit(code)
'''


def outside_folder(e, name):
    """A new folder in no media location of the engine `e`'s, for a check's step that needs
    a file or a library outside every one: under the system's temporary folder, by its real
    path (macOS's is a symlink), never the run's folder (which may lie inside the test-media
    location, as on the Mac). Refused, saying why, if a location holds it all the same.
    Removed when the check ends."""
    import atexit
    import tempfile
    path = os.path.join(os.path.realpath(tempfile.gettempdir()), "editbrain-checks-outside", name)
    shutil.rmtree(path, ignore_errors=True)
    os.makedirs(path)
    for loc, root in dict(e.status().media_locations).items():
        real = os.path.realpath(root)
        if root and (path == real or path.startswith(real.rstrip(os.sep) + os.sep)):
            raise SystemExit(f"outside_folder: {path} is in the media location {loc} ({root}); a folder outside every one is needed")
    atexit.register(shutil.rmtree, path, True)
    return path


def on_this_screen(geometry, screen_name="", title=None, margin=0):
    """A window's place [x, y, width, height] written as on a screen at ratio 1, in pixels,
    for the screen `screen_name` (else the main one): scaled by its device pixel ratio, so it
    means the same on a Mac's Retina screen (2) as on Linux (1, where it is unchanged), and
    kept inside the screen's available area with `title` points above it for the window's
    title bar (macOS keeps a window, title bar and all, below its menu bar: 28 points there,
    none elsewhere). Returns (the place in that screen's pixels, as a layout keeps it; a note
    saying how it was clamped, or ""). A place too big is made smaller leaving `margin`
    points free at its right and bottom: a window the whole available area's size is taken
    for a maximized one."""
    from PySide6 import QtGui, QtWidgets
    if QtGui.QGuiApplication.instance() is None:
        QtWidgets.QApplication([])
    if QtGui.QGuiApplication.platformName() == "offscreen":
        # A check whose own Qt is off the screen (it drives a shell that is on it) sees a
        # made-up screen here, not the shell's: the place is left as written.
        return [round(v) for v in geometry], ""
    screens = {s.name(): s for s in QtGui.QGuiApplication.screens()}
    screen = screens.get(screen_name) or QtGui.QGuiApplication.primaryScreen()
    if title is None:
        title = 28 if sys.platform == "darwin" else 0
    d = screen.devicePixelRatio()
    g, a = screen.geometry(), screen.availableGeometry()
    x, y, w, h = (round(v * d) for v in geometry)
    left, top = round((a.x() - g.x()) * d), round((a.y() - g.y() + title) * d)
    right, bottom = left + round(a.width() * d) - round(margin * d), round((a.y() - g.y()) * d) + round(a.height() * d) - round(margin * d)
    was = [x, y, w, h]
    x, y = max(x, left), max(y, top)
    if x + w > right:
        x = max(left, right - w)
        w = min(w, right - x)
    if y + h > bottom:
        y = max(top, bottom - h)
        h = min(h, bottom - y)
    got = [x, y, w, h]
    note = "" if got == was else f"{was} doesn't fit {screen.name()}'s available area at {d:g}x: asked {got}"
    return got, note


def action_key(keymap, action, section="anywhere"):
    """The key `keymap` (the shell's, sections of {key: action}) runs `action` on, as Qt
    sends it: (Qt.Key, Qt.KeyboardModifier). A check presses that, not a key written as
    Linux has it: the Mac's map runs some actions on other keys (actions.MAC_DEFAULT),
    and Qt's Ctrl there is the ⌘ key, its Meta the Control key."""
    from PySide6 import QtCore, QtGui
    key = next(k for k, v in keymap[section].items() if (v if isinstance(v, str) else (v or {}).get("action")) == action)
    *mods, name = key.split("+") if not key.endswith("++") else key[:-2].split("+") + ["+"]
    M = QtCore.Qt.KeyboardModifier
    flags = M.NoModifier
    for m in mods:
        flags |= {"ctrl": M.ControlModifier, "meta": M.MetaModifier, "alt": M.AltModifier, "shift": M.ShiftModifier}[m]
    qkey = QtGui.QKeySequence(name if len(name) == 1 else name.capitalize())[0].key()
    if name == "tab" and M.ShiftModifier in M(flags):
        qkey = QtCore.Qt.Key.Key_Backtab  # as Qt sends Shift+Tab
    return qkey, flags


def key_label(text):
    """A key, or a menu entry with its key after a tab, as the shell shows it on this system
    (editbrain_shell.actions.shown): "New bin\tCtrl+N" is that on Linux and Windows and
    "New bin\t⌘N" on macOS. Checks write a key as Linux shows it and ask this."""
    from editbrain_shell.actions import shown
    if "\t" in text:
        what, key = text.split("\t", 1)
        return f"{what}\t{shown(key)}"
    return shown(text)


def logical(img):
    """A grabbed image in the coordinates Qt lays out in. Qt grabs a widget or the screen
    at the screen's device pixel ratio (2 on a Mac's Retina screen, 1.5 on a Windows
    screen at 150%), so a pixel read at a widget's coordinates from the grab itself lands
    elsewhere: the image is scaled back, pixel for pixel (no smoothing, so a color and a
    one-pixel line stay as drawn)."""
    from PySide6 import QtCore
    d = img.devicePixelRatio()
    if d != 1:
        img = img.scaled(round(img.width() / d), round(img.height() / d), QtCore.Qt.AspectRatioMode.IgnoreAspectRatio, QtCore.Qt.TransformationMode.FastTransformation)
        img.setDevicePixelRatio(1)
    return img


def grabbed(widget, rect=None):
    """What `widget` shows (or `rect` of it), as an image in the widget's own coordinates
    (`logical`)."""
    return logical((widget.grab(rect) if rect is not None else widget.grab()).toImage())


def alive(pid):
    """Whether process `pid` is running: not gone, nor a zombie (an engine a check started
    and that has exited is one until reaped). Linux reads /proc/<pid>/stat, macOS asks ps
    for its state, Windows asks the process's exit code (editbrain.runtime.alive)."""
    import subprocess
    from editbrain import runtime
    if not runtime.alive(pid):
        return False
    if os.name == "nt":
        return True
    if sys.platform.startswith("linux"):
        try:
            if open(f"/proc/{int(pid)}/stat", encoding="utf-8").read().rsplit(")", 1)[1].split()[0] != "Z":
                return True
            # Its first thread has ended, which reads as a zombie, while its others are still
            # stopping: an engine told to stop holds its socket until the last has gone.
            return len(os.listdir(f"/proc/{int(pid)}/task")) > 1
        except OSError:
            return False
    state = subprocess.run(["ps", "-o", "stat=", "-p", str(int(pid))], capture_output=True, text=True).stdout.strip()
    return bool(state) and not state.startswith("Z")


def serves(pid, sock):
    """Whether engine `pid` is the one on socket `sock`: on Linux its environment names
    the socket; on macOS, where another process's environment can't be read, lsof says the
    socket it holds; on Windows the pid windows_checks.py keeps beside the socket is it."""
    import subprocess
    if os.name == "nt":
        try:
            return int(open(os.path.join(os.path.dirname(sock), "engine.pid")).read().split()[0]) == int(pid)
        except (OSError, ValueError, IndexError):
            return False
    if sys.platform.startswith("linux"):
        try:
            return f"EDITBRAIN_SOCKET={sock}".encode() in open(f"/proc/{int(pid)}/environ", "rb").read().split(b"\0")
        except OSError:
            return False
    held = subprocess.run(["lsof", "-a", "-p", str(int(pid)), "-U", "-F", "n"], capture_output=True, text=True).stdout.splitlines()
    return ("n" + sock) in held


def checks_engine_pid():
    """The process of the engine at $EDITBRAIN_SOCKET (the checks' own), or None: on
    Windows from the pid windows_checks.py keeps beside the socket; elsewhere the engine
    that `serves` the socket."""
    import subprocess
    sock = os.environ.get("EDITBRAIN_SOCKET", "")
    if os.name == "nt":
        try:
            return int(open(os.path.join(os.path.dirname(sock), "engine.pid")).read().split()[0])
        except (OSError, ValueError, IndexError):
            return None
    found = subprocess.run(["pgrep", "-x", "editbrain-engin" if sys.platform.startswith("linux") else "editbrain-engine"],
                           capture_output=True, text=True).stdout.split()
    return next((int(pid) for pid in found if serves(pid, sock)), None)


def holding(pid, folder):
    """The files under `folder` process `pid` has open, sorted: on Linux its /proc/<pid>/fd,
    on macOS lsof; on Windows each file under the folder asked of the Restart Manager
    (RmGetList: the processes using it), which reads no other process's handles."""
    import subprocess
    top = os.path.normcase(os.path.realpath(folder)) + os.sep
    if sys.platform.startswith("linux"):
        out = set()
        fds = f"/proc/{pid}/fd"
        for fd in os.listdir(fds):
            try:
                p = os.readlink(os.path.join(fds, fd))
            except OSError:
                continue
            if (os.path.normcase(p) + os.sep).startswith(top) and os.path.isfile(p):
                out.add(p)
        return sorted(out)
    if os.name != "nt":
        lines = subprocess.run(["lsof", "-p", str(pid), "-Fn"], capture_output=True, text=True).stdout.splitlines()
        return sorted({l[1:] for l in lines if l.startswith("n") and (os.path.normcase(os.path.realpath(l[1:])) + os.sep).startswith(top) and os.path.isfile(l[1:])})
    import ctypes
    from ctypes import wintypes

    class Unique(ctypes.Structure):
        _fields_ = [("pid", wintypes.DWORD), ("started", wintypes.FILETIME)]

    class Info(ctypes.Structure):
        _fields_ = [("process", Unique), ("app", wintypes.WCHAR * 256), ("service", wintypes.WCHAR * 64),
                    ("kind", ctypes.c_int), ("status", wintypes.ULONG), ("session", wintypes.DWORD), ("restartable", wintypes.BOOL)]

    rm = ctypes.WinDLL("rstrtmgr")
    out = []
    for root, _, names in os.walk(folder):
        for n in names:
            path = os.path.join(root, n)
            session, key = wintypes.DWORD(), ctypes.create_unicode_buffer(64)
            if rm.RmStartSession(ctypes.byref(session), 0, key):
                continue
            try:
                files = (wintypes.LPCWSTR * 1)(path)
                if rm.RmRegisterResources(session, 1, files, 0, None, 0, None):
                    continue
                needed, count, reason = ctypes.c_uint(), ctypes.c_uint(16), wintypes.DWORD()
                infos = (Info * 16)()
                if rm.RmGetList(session, ctypes.byref(needed), ctypes.byref(count), infos, ctypes.byref(reason)) == 0:
                    if any(infos[i].process.pid == pid for i in range(count.value)):
                        out.append(path)
            finally:
                rm.RmEndSession(session)
    return sorted(out)


class EngineStandIn:
    """Something listening where an engine would at `path`, answering nothing, as editbrain
    open is told apart by (its engine taking a connection): a Unix socket, or on Windows the
    named pipe the path names (editbrain.runtime.pipe_name), an instance of it always
    waiting for the next client. close() stops it."""

    def __init__(self, path):
        self.path = path
        if os.name != "nt":
            import socket
            if os.path.exists(path):
                os.remove(path)
            self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            self.sock.bind(path)
            self.sock.listen(4)
            return
        import ctypes
        import threading
        from ctypes import wintypes
        from editbrain import runtime
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.CreateNamedPipeW.restype = wintypes.HANDLE
        k32.CreateNamedPipeW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.DWORD, wintypes.DWORD, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p]
        for f in (k32.ConnectNamedPipe, k32.DisconnectNamedPipe, k32.CloseHandle):
            f.argtypes = [wintypes.HANDLE] + ([ctypes.c_void_p] if f is k32.ConnectNamedPipe else [])
        self.k32, self.name, self.done = k32, runtime.pipe_name(path), False

        def instance():  # PIPE_ACCESS_DUPLEX, byte mode, unlimited instances
            h = k32.CreateNamedPipeW(self.name, 3, 0, 255, 4096, 4096, 0, None)
            if h in (None, wintypes.HANDLE(-1).value):
                raise OSError(ctypes.get_last_error(), f"no pipe made at {self.name}")
            return h

        self.handle = instance()

        def serve():
            while not self.done:
                k32.ConnectNamedPipe(self.handle, None)  # until a client comes (or one has)
                if self.done:
                    break
                taken, self.handle = self.handle, instance()  # the next one waiting before this one goes
                k32.DisconnectNamedPipe(taken)
                k32.CloseHandle(taken)

        self.thread = threading.Thread(target=serve, daemon=True)
        self.thread.start()

    def close(self):
        if os.name != "nt":
            self.sock.close()
            if os.path.exists(self.path):
                os.remove(self.path)
            return
        self.done = True
        try:  # the server's wait for a client ended by one
            open(self.name, "rb").close()
        except OSError:
            pass
        self.thread.join(5)
        self.k32.DisconnectNamedPipe(self.handle)
        self.k32.CloseHandle(self.handle)


def stand_in_python(venv, program, unix_program=None):
    """A tool environment at `venv` whose Python, asked to run anything, runs `program`
    (Python source) instead, with the arguments the interpreter was given: on Unix the
    program (or `unix_program`, a script of another kind) written as venv/bin/python; on
    Windows, which runs only real programs, a real environment whose sitecustomize runs it
    (its `__file__` is then venv/Scripts/stand_in.py, as deep as venv/bin/python is).
    Returns the interpreter's path."""
    import subprocess
    import sys
    if os.name != "nt":
        py = os.path.join(venv, "bin", "python")
        os.makedirs(os.path.dirname(py), exist_ok=True)
        with open(py, "w", encoding="utf-8") as f:
            f.write(unix_program if unix_program is not None else program)
        os.chmod(py, 0o755)
        return py
    py = os.path.join(venv, "Scripts", "python.exe")
    if not os.path.exists(py):
        subprocess.run([sys.executable, "-m", "venv", "--without-pip", venv], check=True)
    script = os.path.join(venv, "Scripts", "stand_in.py")
    with open(script, "w", encoding="utf-8") as f:
        f.write(program)
    with open(os.path.join(venv, "Lib", "site-packages", "sitecustomize.py"), "w", encoding="utf-8") as f:
        f.write(f"STAND_IN = {script!r}\n" + STAND_IN_SITE)
    return py


def processes_matching(pattern):
    """The pids of processes whose command line matches regular expression `pattern`
    (pgrep -f; on Windows the processes' command lines matched the same way), this one and
    the search itself left out."""
    import subprocess
    if os.name != "nt":
        return subprocess.run(["pgrep", "-f", pattern], capture_output=True, text=True).stdout.split()
    quoted = pattern.replace("'", "''")
    ps = (f"Get-CimInstance Win32_Process | Where-Object {{ $_.CommandLine -match '{quoted}' -and $_.ProcessId -ne $PID }}"
          " | ForEach-Object { $_.ProcessId }")
    out = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True).stdout.split()
    return [p for p in out if int(p) != os.getpid()]


def processes_ps(pattern):
    """[(nice, state, args)] of the processes whose command line matches regular expression
    `pattern`, as `ps -eo ni=,stat=,args=` gives them on Linux. On Windows: the nice level
    standing for the priority class (Idle 19, Below normal 10, Normal 0, Above normal -10,
    High -15: platform::thread's mapping the other way), the state T when every thread of
    the process is suspended (platform::process's Stop) and R otherwise, the command line
    with its separators as / so a path in it reads as on Linux."""
    import re
    import subprocess
    if os.name != "nt":
        out = subprocess.run(["ps", "-eo", "ni=,stat=,args="], capture_output=True, text=True).stdout
        got = []
        for line in out.splitlines():
            ni, stat, args = (line.strip().split(None, 2) + ["", "", ""])[:3]
            if re.search(pattern, args):
                got.append((int(ni) if ni.lstrip("-").isdigit() else 0, stat[:1], args))
        return got
    quoted = pattern.replace("'", "''")
    ps = (f"Get-CimInstance Win32_Process | Where-Object {{ $_.CommandLine -match '{quoted}' -and $_.ProcessId -ne $PID }} | ForEach-Object {{"
          " $p = $_; $st = 'R';"
          " try { $th = (Get-Process -Id $p.ProcessId -ErrorAction Stop).Threads;"
          " if ($th.Count -gt 0 -and @($th | Where-Object { $_.WaitReason -ne 'Suspended' }).Count -eq 0) { $st = 'T' } } catch {};"
          " \"$($p.Priority)`t$st`t$($p.CommandLine)\" }")
    out = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True, encoding="utf-8", errors="replace").stdout
    nice = {4: 19, 6: 10, 8: 0, 10: -10, 13: -15, 24: -20}
    got = []
    for line in out.splitlines():
        prio, st, args = (line.split("\t", 2) + ["", "", ""])[:3]
        if args:
            got.append((nice.get(int(prio) if prio.isdigit() else 8, 0), st, args.replace("\\", "/")))
    return got


def rss_mb(pid):
    """Process `pid`'s resident memory in MiB (Linux's VmRSS; macOS's resident size as ps
    says it; Windows' working set)."""
    import subprocess
    import sys
    if sys.platform == "darwin":
        return int(subprocess.run(["/bin/ps", "-o", "rss=", "-p", str(pid)], capture_output=True, text=True, check=True).stdout.split()[0]) // 1024
    if os.name != "nt":
        return int(open(f"/proc/{pid}/status", encoding="utf-8").read().split("VmRSS:")[1].split()[0]) // 1024
    import ctypes
    from ctypes import wintypes

    class Counters(ctypes.Structure):
        _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD), ("PeakWorkingSetSize", ctypes.c_size_t),
                    ("WorkingSetSize", ctypes.c_size_t), ("QuotaPeakPagedPoolUsage", ctypes.c_size_t), ("QuotaPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t), ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                    ("PagefileUsage", ctypes.c_size_t), ("PeakPagefileUsage", ctypes.c_size_t)]

    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.OpenProcess.restype = wintypes.HANDLE
    h = k32.OpenProcess(0x1000 | 0x0010, False, int(pid))  # QUERY_LIMITED_INFORMATION | VM_READ
    if not h:
        raise OSError(ctypes.get_last_error(), f"no process {pid}")
    try:
        c = Counters()
        c.cb = ctypes.sizeof(Counters)
        if not ctypes.WinDLL("psapi").GetProcessMemoryInfo(h, ctypes.byref(c), c.cb):
            raise OSError(ctypes.get_last_error(), f"process {pid}'s memory")
        return c.WorkingSetSize // (1024 * 1024)
    finally:
        k32.CloseHandle(h)


def recycle_bin_items(near):
    """What this user's Recycle Bin holds on the drive of `near` (Windows): {its $I record:
    the path the item had}. The $R item beside each record is the thing itself."""
    import struct
    drive = os.path.splitdrive(os.path.abspath(near))[0]
    out = {}
    root = os.path.join(drive + os.sep, "$Recycle.Bin")
    try:
        users = os.listdir(root)
    except OSError:
        return out
    for u in users:
        try:
            names = os.listdir(os.path.join(root, u))  # others' are closed to this user
        except OSError:
            continue
        for n in names:
            if not n.startswith("$I"):
                continue
            p = os.path.join(root, u, n)
            try:
                b = open(p, "rb").read()
                version = struct.unpack_from("<Q", b, 0)[0]
                if version == 2:
                    chars = struct.unpack_from("<I", b, 24)[0]
                    was = b[28:28 + 2 * chars].decode("utf-16-le").rstrip("\0")
                else:
                    was = b[24:24 + 520].decode("utf-16-le").split("\0")[0]
            except (OSError, struct.error, UnicodeDecodeError):
                continue
            out[p] = was
    return out


def trash_now(near, trash_dir):
    """What the engine's Trash holds where it puts what is at `near`: {where each lies: the
    name it had}. On Windows this user's Recycle Bin on that drive (recycle_bin_items); else
    the freedesktop Trash's files folder that `trash_dir(near)` names."""
    if os.name == "nt":
        return {i: os.path.basename(was) for i, was in recycle_bin_items(near).items()}
    if sys.platform == "darwin":
        # Finder's Trash can't be listed without Full Disk Access: a check takes what it put
        # there from what the engine said (trashed_said).
        return {}
    files = os.path.join(trash_dir(near), "files")
    return {os.path.join(files, n): n for n in os.listdir(files)} if os.path.isdir(files) else {}


def trashed_said(paths):
    """What a check put in the Trash, from where the engine said each thing went (a reply's
    "trashed"), as trash_now gives it: {where it lies: its name there}."""
    if isinstance(paths, str):
        paths = [paths] if paths else []
    return {p: os.path.basename(p) for p in paths or []}


def empty_trashed(items):
    """Take out of the Trash just these (trash_now's or trashed_said's keys): on Windows each
    record and the item beside it; on macOS each item (Finder keeps no record beside it);
    else each item and its .trashinfo."""
    for at in items:
        if sys.platform == "darwin":
            shutil.rmtree(at, ignore_errors=True) if os.path.isdir(at) else (os.remove(at) if os.path.lexists(at) else None)
            continue
        if os.name == "nt":
            item = os.path.join(os.path.dirname(at), "$R" + os.path.basename(at)[2:])
            info = at
        else:
            item = at
            info = os.path.join(os.path.dirname(os.path.dirname(at)), "info", os.path.basename(at) + ".trashinfo")
        shutil.rmtree(item, ignore_errors=True) if os.path.isdir(item) else (os.remove(item) if os.path.exists(item) else None)
        if os.path.exists(info):
            os.remove(info)


def widen(widget, width):
    """`widget` given at least `width` px across where the splitters it sits in have room,
    each from the innermost out taking it from its widest other side: for a check that
    lays things out by width on a screen smaller than the suite's (a laptop's 1920 px gives
    the default layout's bins a share too narrow for two frames side by side). Unchanged
    where it is wide enough already."""
    from PySide6 import QtCore, QtWidgets
    QtWidgets.QApplication.processEvents()  # laid out first: a panel just opened
    child, p = widget, widget.parentWidget()
    while p is not None and widget.width() < width:
        if isinstance(p, QtWidgets.QSplitter) and p.orientation() == QtCore.Qt.Orientation.Horizontal:
            k = next((i for i in range(p.count()) if p.widget(i) is child or p.widget(i).isAncestorOf(child)), None)
            if k is not None:
                sizes = p.sizes()
                short = width - widget.width()
                other = max((i for i in range(len(sizes)) if i != k), key=lambda i: sizes[i], default=None)
                if other is not None:
                    give = min(short, max(0, sizes[other] - 100))
                    sizes[k] += give
                    sizes[other] -= give
                    p.setSizes(sizes)
                    QtWidgets.QApplication.processEvents()
        child, p = p, p.parentWidget()
    return widget.width()


def own_homes(config=None, data=None, state=None):
    """The check's own folders for settings (`config`), data (`data`) and logs (`state`),
    never the user's: $XDG_CONFIG_HOME, $XDG_DATA_HOME and $XDG_STATE_HOME set, and on
    Windows %APPDATA% and %LOCALAPPDATA%, which editbrain.runtime's homes read there in
    their place (as the engine's do). On Windows data and logs share %LOCALAPPDATA%: given
    both, `data` is it."""
    for var, folder in (("XDG_CONFIG_HOME", config), ("XDG_DATA_HOME", data), ("XDG_STATE_HOME", state)):
        if folder:
            os.environ[var] = folder
    if os.name == "nt":
        if config:
            os.environ["APPDATA"] = config
        if data or state:
            os.environ["LOCALAPPDATA"] = data or state


def load():
    """The machine's load for a timing failure's message: "load 1.2" (the minute's average),
    or on Windows, which keeps none, "no load average"."""
    if not hasattr(os, "getloadavg"):
        return "no load average"
    return f"load {os.getloadavg()[0]:.1f}"


class MacWindows:
    """macOS: windows of a check's own that show the engine's pictures, and their pictures
    read back. The engine can't present into a window given by id there, nor put a scope
    into one, so each is an editbrain.qt.Monitor showing through a viewer in this process;
    what a viewer's layer shows is read from its shared surface (eb_viewer_read), in this
    process, so no permission to record the screen is asked for. Used as the checks use
    their Tk root: update() runs its events, destroy() closes it.

    Sizes are in pixels, as the checks have them; a view is whole points, so on a screen
    of two pixels a point a size must be even."""

    by_id = {}  # each window's id (as SetScopes and status name it) to its Monitor

    def __init__(self, engine, title="editbrain check"):
        from PySide6 import QtWidgets
        from editbrain import qt
        self.qt, self.engine = qt, engine
        self.app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([title])
        qt._VIEWER_SOCKET[0] = engine.status().viewer.viewer_socket  # where a scope's viewer asks
        self.top = QtWidgets.QWidget()
        self.top.setWindowTitle(title)
        self.row = QtWidgets.QHBoxLayout(self.top)
        self.row.setContentsMargins(0, 0, 0, 0)
        self.row.setSpacing(2)
        self.monitors = []

    def add(self, width, height):
        """A view of `width` by `height` pixels; shown with scope() or monitor()."""
        from PySide6 import QtCore
        m = self.qt.Monitor()
        self.top.show()
        self.update()
        scale = self.top.devicePixelRatioF()
        if (width / scale) % 1 or (height / scale) % 1:
            raise RuntimeError(f"a view of {width} x {height} pixels can't be made on a screen of {scale:g} pixels a point")
        m.setFixedSize(round(width / scale), round(height / scale))
        self.row.addWidget(m, 0, QtCore.Qt.AlignmentFlag.AlignTop)
        self.monitors.append(m)
        self.top.adjustSize()
        self.update()
        return m

    def scope(self, m):
        """`m` made a scope's window: the id SetScopes takes for it."""
        wid = m.window_id()
        MacWindows.by_id[wid] = m
        return wid

    def monitor(self, m, role):
        """`m` showing the record or source monitor (as show_in does elsewhere): its id,
        which status says as the viewer's window."""
        m.attach(self.engine, role)
        self.update()
        wid = m.window_id()
        MacWindows.by_id[wid] = m
        return wid

    def let_go(self, m):
        m.detach()
        MacWindows.by_id = {k: v for k, v in MacWindows.by_id.items() if v is not m}

    def update(self):
        self.app.processEvents()

    def destroy(self):
        for m in self.monitors:
            self.let_go(m)
        self.top.close()
        self.update()


def mac_capture(window):
    """macOS: the picture window `window` (a MacWindows id) shows, as the engine wrote it:
    R'G'B' 0 to 1, rows top down."""
    import ctypes

    import numpy as np
    from editbrain import qt
    m = MacWindows.by_id.get(window)
    v = getattr(m, "_viewer", None)
    if not v:
        raise RuntimeError(f"no window {window:#x} of this check's shows a picture")
    lib = qt.viewer_lib()
    lib.eb_viewer_read.restype = ctypes.c_size_t
    lib.eb_viewer_read.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_size_t, ctypes.POINTER(ctypes.c_uint32), ctypes.POINTER(ctypes.c_uint32)]
    w, h = ctypes.c_uint32(), ctypes.c_uint32()
    need = lib.eb_viewer_read(v, None, 0, ctypes.byref(w), ctypes.byref(h))
    if not need:
        raise RuntimeError(f"window {window:#x} has shown no picture yet")
    buf = (ctypes.c_uint8 * need)()
    if lib.eb_viewer_read(v, buf, need, ctypes.byref(w), ctypes.byref(h)) != need:
        raise RuntimeError(f"window {window:#x} changed size while it was read")
    px = np.frombuffer(buf, np.uint8).reshape(h.value, w.value, 4)
    return px[..., 2::-1].astype(np.float32) / 255.0
