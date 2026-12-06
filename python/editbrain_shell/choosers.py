"""Choosing files and folders inside the window: Qt's own chooser as a child of the
first window, kept clear of the monitors' pictures, never a window of its own. A window of
its own over the monitors while they play makes the display slow how it shows them (to
about 15 frames a second on this machine), and the desktop's chooser then never draws
properly; inside the window it costs nothing, playing or not.

`ctx` is an action's context or the shell. `over`, a widget: the chooser goes inside its
window (the Settings window, a dialog), not the first one, so a window that holds the
keys and the mouse (a dialog's) still lets it be used. A dialog too small to choose in
grows while the chooser is inside it and is covered by it whole, and goes back to its
size and what it showed after."""

import os
import sys

from PySide6 import QtCore, QtWidgets

from editbrain import volumes


class Chooser(QtWidgets.QFileDialog):
    def __init__(self, win, title, start):
        super().__init__(win, title, start or os.path.expanduser("~"))
        self.setOption(QtWidgets.QFileDialog.Option.DontUseNativeDialog, True)
        self.setWindowFlags(QtCore.Qt.WindowType.Widget)
        self.setAutoFillBackground(True)
        self.setObjectName("chooser")
        # Every key typed into it is its own, the keymap's none.
        self.setProperty("editbrain_takes_keys", True)
        # Qt's side lists drive letters only: volumes mounted in folders (LucidLink's
        # filespaces) are added, on Windows, where there are any. On macOS it lists no
        # volume (/Volumes is hidden): each one mounted is added.
        if os.name == "nt" or sys.platform == "darwin":
            have = {os.path.normcase(u.toLocalFile()) for u in self.sidebarUrls()}
            extra = [QtCore.QUrl.fromLocalFile(p) for p in volumes.mounted() if os.path.normcase(p) not in have]
            self.setSidebarUrls(self.sidebarUrls() + extra)


def _shell(ctx):
    """The shell behind either context: an action's (ctx.shell) or a panel's
    (panels.Context, which keeps it to itself as _shell); or the shell itself."""
    if hasattr(ctx, "windows"):
        return ctx
    return getattr(ctx, "shell", None) or getattr(ctx, "_shell", None)


def _window(ctx, over):
    return over.window() if over is not None else _shell(ctx).windows[0]


ROOM = (760, 480)  # the least a window is, in pixels, while a chooser is inside it


def _grown(shell, win):
    """A dialog too small to choose in grows to ROOM while the chooser is inside it, kept
    on its screen. Returns what puts it back as it was, or None when it has the room (the
    shell's own windows are left as they are)."""
    if (shell is not None and win in shell.windows) or (win.width() >= ROOM[0] and win.height() >= ROOM[1]):
        return None
    was = win.pos(), win.size(), win.minimumSize(), win.maximumSize()
    w, h = max(win.width(), ROOM[0]), max(win.height(), ROOM[1])
    win.setMaximumSize(max(win.maximumWidth(), w), max(win.maximumHeight(), h))
    # Held at that size: a dialog that fits itself to its text again would shrink under it.
    win.setMinimumSize(w, h)
    win.resize(w, h)
    screen = win.screen().availableGeometry() if win.screen() is not None else None
    if screen is not None:
        win.move(max(screen.left(), min(win.x(), screen.right() - w)), max(screen.top(), min(win.y(), screen.bottom() - h)))

    # The chooser covers it whole, and what the dialog holds is out of the way meanwhile:
    # nothing of it shows at the chooser's edges, or is found under it.
    held = [c for c in win.findChildren(QtWidgets.QWidget, options=QtCore.Qt.FindChildOption.FindDirectChildrenOnly) if c.isVisibleTo(win) and not isinstance(c, Chooser)]
    for c in held:
        c.hide()

    def back():
        for c in held:
            c.show()
        pos, size, least, most = was
        win.setMinimumSize(least)
        win.setMaximumSize(most)
        win.resize(size)
        win.move(pos)
    return back


def _run(ctx, d):
    win = d.parentWidget()
    back = _grown(_shell(ctx), win)
    try:
        return _chosen(ctx, d, win, whole=back is not None)
    finally:
        if back is not None:
            back()


def _chosen(ctx, d, win, whole=False):
    w = win.width() if whole else min(960, win.width() - 40)
    h = win.height() if whole else min(560, win.height() - 40)
    d.resize(w, h)
    at = QtCore.QPoint((win.width() - w) // 2, (win.height() - h) // 2)
    shell = _shell(ctx)
    d.move(shell.clear_of_monitors(win, QtCore.QRect(at, d.size())) if shell is not None else at)
    loop = QtCore.QEventLoop()
    d.finished.connect(loop.quit)
    d.show()
    d.raise_()
    d.activateWindow()
    d.setFocus()
    loop.exec()
    got = d.selectedFiles() if d.result() == QtWidgets.QDialog.DialogCode.Accepted else []
    d.deleteLater()
    # In the system's own form: Qt's chooser says C:/x/y on Windows, which is then kept and
    # shown as the person never writes it (os.path.normpath: C:\x\y there; Linux's as they were).
    return [os.path.normpath(p) for p in got]


def folder(ctx, title, start=None, over=None):
    """A folder chosen, or "" if none."""
    d = Chooser(_window(ctx, over), title, start)
    d.setFileMode(QtWidgets.QFileDialog.FileMode.Directory)
    d.setOption(QtWidgets.QFileDialog.Option.ShowDirsOnly, True)
    got = _run(ctx, d)
    return got[0] if got else ""


RECENT = "ingest.recent_folders"  # folders ingested from lately, newest first (a preference)
OWN = "ingest.bookmarks"  # folders the user added to the chooser's side, kept (a preference)
RECENT_KEEP = 8


def gtk_bookmarks():
    """The file manager's bookmarks (GTK's, as Files keeps them): folders that are there."""
    out = []
    for path in (os.path.expanduser("~/.config/gtk-3.0/bookmarks"), os.path.expanduser("~/.gtk-bookmarks")):
        try:
            with open(path, encoding="utf-8") as f:
                for line in f:
                    url = QtCore.QUrl(line.split(" ", 1)[0].strip())
                    if url.isLocalFile() and os.path.isdir(url.toLocalFile()):
                        out.append(url.toLocalFile())
        except OSError:
            continue
    return out


def places(ctx):
    """The ingest chooser's side, in order, each once: home, the user's own, the file
    manager's bookmarks, the volumes mounted (on Windows: drives and volumes mounted in
    folders, such as LucidLink's filespaces; on macOS: those under /Volumes), the media locations, the project folders,
    then folders ingested from lately."""
    engine = getattr(_shell(ctx), "engine", None)
    got = [os.path.expanduser("~")]

    def pref(key):
        try:
            v = engine.preferences(key).get(key) if engine is not None else None
        except Exception:  # noqa: BLE001
            v = None
        return [p for p in (v or []) if isinstance(p, str)]

    got += pref(OWN)
    got += gtk_bookmarks()
    got += volumes.mounted()
    try:
        got += list(engine.status().media_locations.values())
    except Exception:  # noqa: BLE001
        pass
    try:
        got += engine.projects().get("folders") or []
    except Exception:  # noqa: BLE001
        pass
    got += pref(RECENT)
    seen, each = set(), []
    for p in got:
        p = os.path.normpath(p)
        if p not in seen:
            seen.add(p)
            each.append(p)
    # Asked all at once, never waiting on a drive that doesn't answer (volumes.dirs).
    return volumes.dirs(each)


def folders(ctx, title, start=None, over=None):
    """Folders chosen, any number (Ctrl or Shift click for several), or []. Its side
    holds the places one goes back to (places()); a folder dragged onto the side is kept
    there for next time, and the folders chosen are remembered as ingested from lately."""
    shell = _shell(ctx)
    engine = getattr(shell, "engine", None)
    d = Chooser(_window(ctx, over), title, start)
    d.setFileMode(QtWidgets.QFileDialog.FileMode.Directory)
    d.setOption(QtWidgets.QFileDialog.Option.ShowDirsOnly, True)
    for view in d.findChildren(QtWidgets.QAbstractItemView):
        if view.objectName() in ("listView", "treeView"):
            view.setSelectionMode(QtWidgets.QAbstractItemView.SelectionMode.ExtendedSelection)
    shown = places(ctx)
    d.setSidebarUrls([QtCore.QUrl.fromLocalFile(p) for p in shown])
    sidebar = []
    d.finished.connect(lambda _r: sidebar.extend(u.toLocalFile() for u in d.sidebarUrls() if u.isLocalFile()))
    got = [g for g in _run(ctx, d) if os.path.isdir(g)]
    if engine is not None:
        try:
            added = [p for p in sidebar if os.path.normpath(p) not in shown]
            if added:
                own = engine.preferences(OWN).get(OWN) or []
                engine.set_preference(OWN, own + [p for p in added if p not in own])
            if got:
                recent = engine.preferences(RECENT).get(RECENT) or []
                engine.set_preference(RECENT, (got + [p for p in recent if p not in got])[:RECENT_KEEP])
        except Exception:  # noqa: BLE001
            pass
    return got


def files(ctx, title, start=None, filters=None, over=None):
    """The files chosen (any number), or []."""
    d = Chooser(_window(ctx, over), title, start)
    d.setFileMode(QtWidgets.QFileDialog.FileMode.ExistingFiles)
    if filters:
        d.setNameFilter(filters)
    return _run(ctx, d)


def file(ctx, title, start=None, filters=None, save=False, over=None):
    """One file chosen (to save: one that may not be there yet), or ""."""
    d = Chooser(_window(ctx, over), title, start)
    if save:
        d.setAcceptMode(QtWidgets.QFileDialog.AcceptMode.AcceptSave)
        d.setFileMode(QtWidgets.QFileDialog.FileMode.AnyFile)
    else:
        d.setFileMode(QtWidgets.QFileDialog.FileMode.ExistingFile)
    if filters:
        d.setNameFilter(filters)
    got = _run(ctx, d)
    return got[0] if got else ""


def system_file(over, title, start=None, filters=None):
    """One file chosen in the system's own chooser, or "": only for where there is no
    window of the shell's to put its own over yet (the start-up card before a project)."""
    path, _ = QtWidgets.QFileDialog.getOpenFileName(over, title, start or os.path.expanduser("~"), filters or "")
    return os.path.normpath(path) if path else ""
