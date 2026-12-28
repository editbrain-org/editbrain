"""The interface packages' actions, Window ▸ Interface's menu and the default interface's
notice (interface.py says what they are)."""

import os
import subprocess

from PySide6 import QtCore, QtGui, QtWidgets

from editbrain import runtime
from editbrain import text as TX

from editbrain_shell import interface as I
from editbrain_shell.actions import action


def restart(sh, default):
    """The shell started again, in the default interface or one's own."""
    if sh.playing:
        raise RuntimeError(TX.tr("playing: stop first (the monitors close and open again)"))
    if sh.relaunch is None:
        raise RuntimeError(TX.tr("this shell can't start itself again (it runs inside something else)"))
    if default:
        os.environ[I.DEFAULT_ENV] = "1"
        os.environ.pop(I.DEFAULT_ENV + "_STARTED", None)  # fresh, as first installed
    else:
        os.environ.pop(I.DEFAULT_ENV, None)
        os.environ.pop(I.DEFAULT_ENV + "_STARTED", None)
    if sh.relaunch is not None:
        import sys
        args = [a for a in sys.argv[1:] if a != "--default"]
        sh.relaunch = lambda: runtime.exec_again([sys.executable, "-m", "editbrain_shell", *args])
    QtCore.QTimer.singleShot(0, lambda: sh.quit(relaunch=True))


def own_engine(sh):
    """The engine as one's own interface sees it (past the default interface's view)."""
    return sh.default_view._engine if sh.default_view is not None else sh.engine


@action("shell.save_interface", "Save the interface as a package…")
def save_interface(ctx, name=""):
    """The interface as it is (layouts, keys, theme, colors, text sizes, guides, settings,
    one's own panels, themes and icons) saved as one file in ~/.config/editbrain/interfaces,
    to load again, keep, or give to someone. Gives its path."""
    sh = ctx.shell
    if not name:
        name, ok = QtWidgets.QInputDialog.getText(sh.windows[0], TX.tr("Save the interface"), TX.tr("Name the package:"))
        if not ok or not name.strip():
            return None
    path = I.save(sh.engine, name.strip())
    sh.say(TX.tr("Interface saved as “{name}”: {path}", name=name.strip(), path=path))
    return path


@action("shell.load_interface", "Load an interface package…")
def load_interface(ctx, name="", path="", panels=None):
    """Make a package the interface: by `name` (one in the interfaces folder, or "editbrain
    default"), a file's `path`, or one chosen in a box. What was there is saved first as a
    package in interfaces/backups, and one's own files moved there, never deleted, so it
    can be loaded back. A package from another machine bringing panels (programs) asks
    first (`panels` True or False answers for a script). The shell starts again on it."""
    sh = ctx.shell
    if name == I.DEFAULT_NAME:
        path = None
    elif name:
        path = next((p for n, p in I.listed() if n == name), "") or I.path_of(name)
    elif not path:
        from editbrain_shell import choosers
        path = choosers.file(ctx, TX.tr("Load an interface package"), I.packages_dir(), TX.tr("Interface packages (*{EXT})", EXT=I.EXT))
        if not path:
            return None
    if path:
        info = I.read(path)
        foreign = I.foreign_panels(info)
        if foreign and panels is None:
            box = QtWidgets.QMessageBox(sh.windows[0])
            box.setWindowTitle(TX.tr("Panels from another machine"))
            box.setText(TX.trn("“{name}” brings {n} panel, which are programs that run in editbrain: {panels}.\n\nLoad them only if you trust where the package came from.",
                               "“{name}” brings {n} panels, which are programs that run in editbrain: {panels}.\n\nLoad them only if you trust where the package came from.",
                               len(foreign), name=info.get("name"), panels=", ".join(foreign)))
            with_ = box.addButton(TX.tr("Load with the panels"), QtWidgets.QMessageBox.ButtonRole.AcceptRole)
            without = box.addButton(TX.tr("Load without them"), QtWidgets.QMessageBox.ButtonRole.DestructiveRole)
            box.addButton(QtWidgets.QMessageBox.StandardButton.Cancel)
            box.exec()
            if box.clickedButton() not in (with_, without):
                return None
            panels = box.clickedButton() is with_
    backup = I.load(own_engine(sh), path, panels=panels is not False)
    sh.say(TX.tr("Interface “{name}” loaded; what was there is kept as {backup}", name=name or (os.path.basename(path) if path else I.DEFAULT_NAME), backup=os.path.basename(backup)))
    if sh.relaunch is not None and not sh.playing:
        restart(sh, default=False)
    return backup


@action("shell.default_interface", "Start the default interface")
def default_interface(ctx):
    """Start the shell again on the default interface, as first installed, one's own kept
    as it is (Back to my interface returns to it). From a terminal, scripts/editbrain
    --default does the same, even when one's own won't start."""
    restart(ctx.shell, default=True)
    return TX.tr("starting the default interface")


@action("shell.my_interface", "Back to my interface")
def my_interface(ctx):
    """Leave the default interface: the shell started again on one's own."""
    if ctx.shell.default_view is None:
        raise RuntimeError(TX.tr("this is your own interface already"))
    restart(ctx.shell, default=False)
    return TX.tr("starting your interface")


@action("shell.adopt_default_interface", "Make the default interface mine")
def adopt_default_interface(ctx):
    """Make the default interface, as it is now, one's own: one's own saved first as a
    package (in interfaces/backups), its files moved there; then the shell starts again
    on it."""
    sh = ctx.shell
    if sh.default_view is None:
        raise RuntimeError(TX.tr("start the default interface first (Window ▸ Interface)"))
    backup = I.adopt_default(sh.default_view)
    sh.say(TX.tr("The default interface is yours now; your own was kept as {file}", file=os.path.basename(backup)))
    if sh.relaunch is not None:
        restart(sh, default=False)
    return backup


@action("shell.interfaces_folder", "Open the interfaces folder")
def interfaces_folder(ctx):
    """The folder of interface packages (and their backups), in the file manager."""
    os.makedirs(I.packages_dir(), exist_ok=True)
    if os.name == "nt":
        QtGui.QDesktopServices.openUrl(QtCore.QUrl.fromLocalFile(I.packages_dir()))
    else:
        subprocess.Popen(["xdg-open", I.packages_dir()], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    return I.packages_dir()


def fill_load_menu(sh, menu):
    """Window ▸ Interface ▸ Load: every package, the built-in default first, and a file."""
    from editbrain_shell import actions as A
    menu.clear()
    for name, path in I.listed():
        menu.addAction((TX.tr("{name}  (as installed)", name=name) if path is None else name),
                       lambda n=name: A.run(A.Context(sh, sh.focused_panel()), {"action": "shell.load_interface", "args": {"name": n}}))
    menu.addSeparator()
    q = menu.addAction(TX.tr("From a file…"), lambda: A.run(A.Context(sh, sh.focused_panel()), "shell.load_interface"))
    q.setData("shell.load_interface")


def notice(sh, window):
    """In the default interface, a notice at the menu bar's right saying so, with Back to
    my interface and Make this mine."""
    if sh.default_view is None:
        return
    from editbrain_shell import controls as C
    # A banner (docs/design-guide.md, rule 7), at the menu bar's right.
    box = C.Banner(C.ShellCtx(sh), TX.tr("Default interface"), TX.tr("as installed: yours is kept as it was"), tone="info",
                   buttons=[(TX.tr("Back to my interface"), "shell.my_interface", "primary", False), (TX.tr("Make this mine"), "shell.adopt_default_interface", "secondary", False)])
    box.title.setObjectName("defaultInterfaceNotice")
    window.menuBar().setCornerWidget(box, QtCore.Qt.Corner.TopRightCorner)
    sh.default_notice = box
