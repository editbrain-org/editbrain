"""Windows put back on their screens under Hyprland.

A layout says which screen each window is on, and Window.place asks Qt for that screen
and a place within it: on X11 (Mint, and every X11 desktop) the window manager does as
asked, and nothing here runs. Hyprland places every window by workspace instead, and
ignores where a program asks for it: a window shown goes to the workspace in front,
so a two-screen layout came back with both windows on one screen.
Under Hyprland, then, each window placed is moved once it is shown to the workspace
the layout's screen is showing, through hyprctl, as Omarchy's own keys move windows;
its state (full screen, maximized) is applied after, on that screen.

Hyprland also leaves a floating X11 window at its size when Qt asks for it maximized
(Qt then believes it is): a window the layout has maximized is maximized through
hyprctl too, and one put back to normal from that is put back.

Only on Hyprland (HYPRLAND_INSTANCE_SIGNATURE set) with the shell on XWayland, as
__main__ puts it on a Wayland desktop. Anything that fails (no hyprctl, the window not
found in time) leaves the window where Hyprland put it, with its state, as before."""

import json
import os
import subprocess

from PySide6 import QtCore, QtGui

POLL_MS = 50
WAIT_MS = 3000  # a window not seen by Hyprland in this long is left where it is


def here():
    """Under Hyprland, with the shell on XWayland."""
    return bool(os.environ.get("HYPRLAND_INSTANCE_SIGNATURE")) and QtGui.QGuiApplication.platformName() == "xcb"


def active():
    """Windows moved to their layout's screens: under Hyprland, not for a shell on the
    checks' engine (EDITBRAIN_SOCKET set), whose windows are kept on a workspace of their
    own out of the user's way (README, Running the checks), unless a check asks for it
    (EDITBRAIN_HYPRLAND_PLACE=1). Maximizing is done for every shell (here())."""
    if not here():
        return False
    return not os.environ.get("EDITBRAIN_SOCKET") or os.environ.get("EDITBRAIN_HYPRLAND_PLACE") == "1"


def _json(what):
    try:
        out = subprocess.run(["hyprctl", what, "-j"], capture_output=True, text=True, timeout=2).stdout
        return json.loads(out)
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return None


def _dispatch(lua):
    try:
        subprocess.run(["hyprctl", "dispatch", lua], capture_output=True, text=True, timeout=2)
    except (OSError, subprocess.TimeoutExpired):
        pass


_others = None  # windows of this program's class there before it made any: another shell's


def note_others():
    """Notes the windows of this program's class already there, as it starts and before
    it shows any: those are another shell's (one still closing as this one starts again),
    never this one's, whatever process id Hyprland gives them."""
    global _others
    if _others is None:
        from PySide6 import QtCore
        cls = QtCore.QCoreApplication.applicationName()
        _others = {c["address"] for c in (_json("clients") or []) if cls and c.get("class") == cls and c.get("pid") != os.getpid()} if here() else set()


def ours():
    """This process's windows as Hyprland has them, by address: by its process id, or by
    its windows' class (X11 names them for the program). Hyprland can give an X11 window
    the process id of a program gone before (one start in two here), and a window not
    found by that was left unplaced and unmaximized. Windows of the class there before
    this shell made any (note_others), or of a process running, are another shell's."""
    from PySide6 import QtCore
    note_others()
    pid = os.getpid()
    cls = QtCore.QCoreApplication.applicationName()
    return {c["address"]: c for c in (_json("clients") or [])
            if c.get("pid") == pid or (cls and c.get("class") == cls and c["address"] not in _others and not _running(c.get("pid")))}


def _running(pid):
    """Whether a program has process id `pid` now: a window of the class whose process
    runs is that program's (another shell's), not one Hyprland gave a stale id."""
    if not isinstance(pid, int) or pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def to_screen(window, screen, before, then, state="normal", geometry=None):
    """Move `window` (a QWidget shown) to the workspace on the screen named `screen`
    (None: leave it where it is), then call `then` (which applies its state), and for a
    `state` of "maximized" have Hyprland maximize it (for "normal", put back one it has
    maximized: then its `geometry`, a QRect, set again, as Hyprland puts back the size it
    had before). `before`: the addresses of ours() from before it was first shown, or
    None if it was already shown.

    Hyprland gives no X11 window id, so the window is found by a title of its own for
    the moment. A new window is first waited for under its own title (an address that
    wasn't there before), so the one Hyprland maps, its rules matched on that title,
    is never named by the stand-in; only then does it take the stand-in."""
    title = [window.windowTitle()]  # its own title, followed as the shell changes it (a project opening)
    token = f"editbrain-place-{id(window):x}"
    timer = QtCore.QTimer(window)
    left = [WAIT_MS // POLL_MS]
    mapped = [before is None]

    def done(note=""):
        timer.stop()
        timer.deleteLater()
        if window.windowTitle() == token:
            window.setWindowTitle(title[0])
        if note:
            print(f"shell: window not put on {screen}: {note}", flush=True)
        then()

    def poll():
        left[0] -= 1
        if window.windowTitle() != token:
            title[0] = window.windowTitle()
        clients = ours()
        if not mapped[0]:
            if any(a not in before and c.get("title") == title[0] for a, c in clients.items()):
                mapped[0] = True
                window.setWindowTitle(token)
        else:
            if window.windowTitle() != token:
                window.setWindowTitle(token)
            found = next((c for c in clients.values() if c.get("title") == token), None)
            if found is not None:
                if screen is not None:
                    monitors = _json("monitors") or []
                    want = next((m for m in monitors if m.get("name") == screen), None)
                    if want is None:
                        done("Hyprland has no such screen")  # not text
                        return
                    if found.get("monitor") != want.get("id"):
                        workspace = (want.get("activeWorkspace") or {}).get("id")
                        if workspace is not None:
                            _dispatch(f'hl.dsp.window.move({{ workspace = "{workspace}", window = "address:{found["address"]}", follow = false }})')
                done()
                # A normal window can come up at the size it asks for at the top left,
                # whatever place was set before it was mapped (seen one start
                # in three): put where its layout says once Hyprland has it.
                if state == "normal" and geometry is not None:
                    QtCore.QTimer.singleShot(100, lambda: window.geometry() != geometry and window.setGeometry(geometry))
                # Maximized by Hyprland (its fullscreen 1), or put back: the request toggles.
                if (state == "maximized") != (found.get("fullscreen") == 1) and found.get("fullscreen") in (0, 1):
                    _dispatch(f'hl.dsp.window.fullscreen({{ mode = "maximized", window = "address:{found["address"]}" }})')
                    if state != "maximized" and geometry is not None:
                        QtCore.QTimer.singleShot(150, lambda: window.setGeometry(geometry))
                return
        if left[0] <= 0:
            done("not found in time" + ("" if mapped[0] else " (not mapped)"))  # not text

    timer.timeout.connect(poll)
    timer.start(POLL_MS)


def bring(window):
    """Bring `window` (a tool window of ours just shown: Settings, Set up ComfyUI, Jobs) to
    the workspace the user is working on, floating in the middle of that screen. Hyprland
    keeps a window that is hidden and shown again on the workspace it was first shown on,
    and leaves a floating X11 window where Qt last put it, which can be off its screen:
    Settings opened from the left screen showed on the right screen's workspace 1, at the
    left screen's corner, so nowhere. The workspace taken is the one
    of the window of ours in front (the one its menu was chosen in), else the focused
    screen's. Under Hyprland only (here()); anything failing leaves it as it is."""
    if not here():
        return
    title = window.windowTitle()
    token = f"editbrain-bring-{id(window):x}"
    window.setWindowTitle(token)
    timer = QtCore.QTimer(window)
    left = [WAIT_MS // POLL_MS]

    def done():
        timer.stop()
        timer.deleteLater()
        if window.windowTitle() == token:
            window.setWindowTitle(title)

    def poll():
        left[0] -= 1
        clients = ours()
        found = next((c for c in clients.values() if c.get("title") == token), None)
        if found is None:
            if left[0] <= 0:
                done()
            return
        front = _json("activewindow") or {}
        if front.get("pid") == os.getpid() and front.get("address") != found["address"]:
            workspace = (front.get("workspace") or {}).get("id")
        else:
            mon = next((m for m in (_json("monitors") or []) if m.get("focused")), {})
            workspace = (mon.get("activeWorkspace") or {}).get("id")
        if workspace is not None and (found.get("workspace") or {}).get("id") != workspace:
            _dispatch(f'hl.dsp.window.move({{ workspace = "{workspace}", window = "address:{found["address"]}", follow = false }})')
        if found.get("floating"):
            _dispatch(f'hl.dsp.window.center({{ window = "address:{found["address"]}" }})')
        _dispatch(f'hl.dsp.focus({{ window = "address:{found["address"]}" }})')
        done()

    timer.timeout.connect(poll)
    timer.start(POLL_MS)


def grab(window):
    """A picture of `window` (a QWidget shown) as Hyprland shows it, a QPixmap, or None.
    Under Hyprland the screen's pixels are the compositor's, and XWayland's own screen
    grab is black. Taken with grim at the window's place, only while its workspace is
    the one shown on its screen (else what grim saw would be someone else's)."""
    if not here():
        return None
    import time
    # Found by a title of its own for the moment: the shell's windows share one title (the
    # project's), and two the same size on two screens were told apart by neither (a bug
    # note's picture was the bins window's, not the canvas's).
    title = window.windowTitle()
    token = f"editbrain-grab-{id(window):x}"
    window.setWindowTitle(token)
    c = None
    try:
        for _ in range(40):
            QtCore.QCoreApplication.processEvents()
            c = next((c for c in ours().values() if c.get("title") == token), None)
            if c is not None:
                break
            time.sleep(0.02)
    finally:
        window.setWindowTitle(title)
    if c is None or not c.get("mapped", True) or c.get("hidden"):
        return None
    shown = {m.get("id"): (m.get("activeWorkspace") or {}).get("id") for m in (_json("monitors") or [])}
    if shown.get(c.get("monitor")) != (c.get("workspace") or {}).get("id"):
        return None
    (x, y), (w, h) = c["at"], c["size"]
    try:
        png = subprocess.run(["grim", "-g", f"{x},{y} {w}x{h}", "-"], capture_output=True, timeout=5).stdout
    except (OSError, subprocess.TimeoutExpired):
        return None
    shot = QtGui.QPixmap()
    return shot if png and shot.loadFromData(png, "PNG") else None

