"""Files dropped from outside editbrain (a file manager), as paths on this machine.

On Hyprland (the shell on XWayland), folders dragged from the
file manager can come through with no usable path: sent on, the engine is given an empty
one (refused: "No such file or directory"), or a bin does nothing, saying nothing. Here the
URLs Qt gives are read, and failing that the raw text/uri-list (and the GNOME and KDE
variants), each "file://" URI decoded; whatever can't be read is said, never dropped
silently.

A drag's files are also held as it enters a window, and a drop that reads other files
is given those (`settle`). Under Hyprland, a drag from a Wayland program (the file
manager) into the shell on XWayland is bridged to X by the compositor, and as the drop
lands it gives the XWayland window the keyboard and with it the clipboard, which takes
the drag's place: the drop read the clipboard (text copied in the terminal), so it
mostly brought nothing, and brought the drag's files only when the clipboard was empty.
What a drag carries can't change while it goes on (X's drag and drop), so what it
carried as it came in is what was dropped."""

import os
from urllib.parse import unquote, urlparse

from PySide6 import QtCore, QtGui

from editbrain import runtime
from editbrain import text as TX

LISTS = ("text/uri-list", "x-special/gnome-copied-files", "application/x-kde4-urilist", "text/plain")


def paths(mime):
    """(the local paths dropped, what was dropped if none could be read: for saying so)."""
    found = []
    for u in mime.urls():
        if u.isLocalFile() and u.toLocalFile():
            found.append(u.toLocalFile())
    if not found:
        for fmt in LISTS:
            if not mime.hasFormat(fmt):
                continue
            text = bytes(mime.data(fmt)).decode("utf-8", "replace")
            for line in text.replace("\r", "\n").split("\n"):
                line = line.strip().strip("\x00")
                if not line or line.startswith("#") or line in ("copy", "cut"):
                    continue
                if line.startswith("file:"):
                    p = unquote(urlparse(line).path)
                elif line.startswith("/"):
                    p = line
                else:
                    continue
                if p:
                    found.append(p)
            if found:
                break
    found = [p for p in dict.fromkeys(native(p) for p in found) if p]
    if found:
        return found, ""
    what = ", ".join(mime.formats()) or TX.tr("nothing")
    urls = " ".join(u.toString() for u in mime.urls())[:200]
    return [], (TX.tr("no file on this machine in what was dropped ({what}: {links})", what=what, links=urls) if urls else TX.tr("no file on this machine in what was dropped ({what})", what=what))


def native(p):
    """A path dropped, in the system's own form. On Windows Qt gives C:/x/y, and a file:///C:/x
    line reads as /C:/x: both C:\\x there; Linux's as it was."""
    if os.name == "nt" and len(p) > 2 and p[0] == "/" and p[2] == ":":
        p = p[1:]
    return os.path.normpath(p) if os.name == "nt" else p


def later(fn, *args):
    """fn(*args) once the drop has finished (a question asked inside a drop from the
    file manager can leave it half done)."""
    QtCore.QTimer.singleShot(0, lambda: fn(*args))


LOG = os.path.join(runtime.state_home(), "editbrain", "drops.log")


class Watch(QtCore.QObject):
    """Every drag into editbrain's windows from outside, noted in drops.log as it enters
    and as it is dropped (its formats, URLs and raw uri-list), before any panel sees it:
    to tell a drag the desktop never delivered from one editbrain mishandled (Hyprland's
    Wayland-to-XWayland drags). Small, and kept to the last 200 lines. Its files held as
    it enters, for the drop (`settle`)."""

    def eventFilter(self, obj, ev):
        t = ev.type()
        note(obj, ev, t)
        return settle(obj, ev, t)


def outside(m):
    """Whether mime data `m` is a drag from outside editbrain (not one of its own objects,
    panels or media)."""
    return m is not None and not any(f.startswith("application/x-editbrain-") for f in m.formats())


def lists(m):
    """The file lists in mime data `m`, as they read now: {format: bytes}."""
    return {f: bytes(m.data(f)) for f in LISTS if m.hasFormat(f)}


_held = None  # the file lists of the drag from outside that last entered a window: {format: bytes}
_giving = False  # a drop being given those


def settle(obj, ev, t):
    """For the app's filter, on a drag entering or dropped (True: the event is taken).
    A drag from outside entering one of editbrain's windows: its file lists held. Dropped
    there with lists that read otherwise: the drop given again to that window with the
    lists held, every panel reading those (Qt's URLs, drops.paths), and what it made of
    them given back to the drop the desktop sent. Where drops read as they entered
    (X11, Windows, macOS, Wayland), nothing is changed."""
    global _held, _giving
    if _giving or not isinstance(obj, QtGui.QWindow) or not hasattr(ev, "mimeData"):
        return False
    m = ev.mimeData()
    if not outside(m):
        return False
    if t == QtCore.QEvent.Type.DragEnter:
        _held = lists(m) or None
        return False
    if t != QtCore.QEvent.Type.Drop:
        return False
    held, _held = _held, None
    if not held or lists(m) == held:
        return False
    data = QtCore.QMimeData()
    for f, b in held.items():
        data.setData(f, QtCore.QByteArray(b))
    again = QtGui.QDropEvent(ev.position(), ev.possibleActions(), data, ev.buttons(), ev.modifiers())
    _giving = True
    try:
        QtCore.QCoreApplication.sendEvent(obj, again)
    finally:
        _giving = False
    ev.setDropAction(again.dropAction())
    ev.setAccepted(again.isAccepted())
    _log(f"{QtCore.QDateTime.currentDateTime().toString('hh:mm:ss')} the drop read other files than the drag carried: "  # not text
         f"given the drag's ({bytes(held.get('text/uri-list', b''))[:200]!r}), {'taken' if again.isAccepted() else 'not taken'}\n")
    return True


def _log(line):
    try:
        os.makedirs(os.path.dirname(LOG), exist_ok=True)
        lines = open(LOG, encoding="utf-8").readlines()[-199:] if os.path.exists(LOG) else []
        with open(LOG, "w", encoding="utf-8") as f:
            f.writelines(lines + [line])
    except OSError:
        pass


def note(obj, ev, t):
    """A drag entering or dropped, noted (called by the shell's one app-wide filter)."""
    if t in (QtCore.QEvent.Type.DragEnter, QtCore.QEvent.Type.Drop) and hasattr(ev, "mimeData"):
        try:
            m = ev.mimeData()
            if m is not None and not m.hasFormat("application/x-editbrain-objects"):
                raw = bytes(m.data("text/uri-list")).decode("utf-8", "replace")[:300] if m.hasFormat("text/uri-list") else ""
                _log(f"{QtCore.QDateTime.currentDateTime().toString('hh:mm:ss')} {'drop' if t == QtCore.QEvent.Type.Drop else 'enter'} "
                     f"on {type(obj).__name__}: formats={m.formats()} urls={[u.toString() for u in m.urls()][:6]} uri-list={raw!r}\n")
        except Exception:  # noqa: BLE001  (a log, never in the way)
            pass


def watch(app, install=True):
    """The watch; installed as a filter of its own unless the shell's filter calls `note`
    (one Python call an event, not one each: building a panel sends thousands)."""
    w = Watch(app)
    if install:
        app.installEventFilter(w)
    return w
