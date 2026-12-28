"""The prompt at startup when no project opens: rather than an
empty editor, a small window over it asks which project to open. Recent projects first,
then the rest in the project folders (newest saved first), each with its folder and when
it was last saved; Open (or a double-click, or Enter), New project…, Open another… (a
project file from anywhere), and Not now, which leaves the editor with the Projects
window showing, as before. Why the last project didn't open, if it didn't, is said at
its top.

It doesn't block: the editor works behind it, and it closes by itself when a project
opens, however that happens. A shell on the checks' engine (EDITBRAIN_SOCKET set) shows it
only when asked (EDITBRAIN_STARTUP_PROMPT=1), so checks that start with no project carry
on as before.

A person's start asks *before* the windows are up (`choose`, from
shell.open_at_start): with Settings ▸ General ▸ At start: Open the last project off, or
when the last one doesn't open, this list is the first thing shown; the project chosen
opens under the start-up notice and the windows come up on it. `show` (over the editor)
is still what File ▸ Close project and the checks' way of starting lead to."""

import datetime
import os

from PySide6 import QtCore, QtWidgets

from editbrain import text as TX
from . import actions as A
from . import controls as C
from . import projects as P


def wanted():
    return not os.environ.get("EDITBRAIN_SOCKET") or os.environ.get("EDITBRAIN_STARTUP_PROMPT") == "1"


def rows(engine):
    """[(path, name, folder, saved)]: the recent projects still there, then the others in
    the project folders, newest saved first."""
    got = engine.projects()
    seen, out = set(), []

    def saved(path):
        try:
            return os.path.getmtime(path)
        except OSError:
            return 0.0

    for path in got.get("recent", []):
        if os.path.isfile(path) and path not in seen:
            seen.add(path)
            out.append((path, P.name_of(path), os.path.dirname(path), saved(path)))
    rest = [p for p in got.get("projects", []) if p.get("path") and p["path"] not in seen and not p.get("error") and not p.get("backup_of")]
    for p in sorted(rest, key=lambda p: saved(p["path"]), reverse=True):
        seen.add(p["path"])
        out.append((p["path"], p.get("name") or P.name_of(p["path"]), os.path.dirname(p["path"]), saved(p["path"])))
    return out


def when(t):
    if not t:
        return ""
    d = datetime.datetime.fromtimestamp(t)
    today = datetime.date.today()
    if d.date() == today:
        return d.strftime("Today %H:%M")
    if (today - d.date()).days == 1:
        return d.strftime("Yesterday %H:%M")
    return d.strftime("%d %b %Y")


class Prompt(QtWidgets.QDialog):
    """`standalone`: asked before the shell has any window (shell.open_at_start), a window
    of its own in the middle of the screen: nothing is run from it; what was chosen is
    kept in `got` (("open", path), ("new",) or None for Not now) and it closes."""

    def __init__(self, shell, reason="", standalone=False):
        parent = shell.windows[0] if shell.windows and not standalone else None
        super().__init__(parent)
        self.shell, self.standalone, self.got = shell, standalone, None
        self.setWindowTitle("Open a project — editbrain" if standalone else TX.tr("Open a project"))
        self.setModal(False)
        t = shell.theme
        ctx = C.ShellCtx(shell)
        lay = QtWidgets.QVBoxLayout(self)
        pad = int(t.size("space_5"))
        lay.setContentsMargins(pad, pad, pad, pad)
        lay.setSpacing(int(t.size("space_3")))
        head = QtWidgets.QLabel(TX.tr("Which project?"))
        C.heading(head, t)
        lay.addWidget(head)
        if reason:
            why = QtWidgets.QLabel(reason)
            why.setWordWrap(True)
            C.dim(why)
            lay.addWidget(why)
        self.list = QtWidgets.QTreeWidget()
        self.list.setHeaderLabels([TX.tr("Project"), TX.tr("Folder"), TX.tr("Last saved")])
        self.list.setRootIsDecorated(False)
        self.list.setAlternatingRowColors(True)
        self.list.itemActivated.connect(lambda *_: self.open_chosen())
        for path, name, folder, saved in rows(shell.engine):
            it = QtWidgets.QTreeWidgetItem([name, folder.replace(os.path.expanduser("~"), "~", 1), when(saved)])
            it.setData(0, QtCore.Qt.ItemDataRole.UserRole, path)
            it.setToolTip(0, path)
            self.list.addTopLevelItem(it)
        for k in range(3):
            self.list.resizeColumnToContents(k)
        if self.list.topLevelItemCount():
            self.list.setCurrentItem(self.list.topLevelItem(0))
        lay.addWidget(self.list, 1)
        self.empty = QtWidgets.QLabel(TX.tr("No projects yet: make one with New project."))
        self.empty.setVisible(self.list.topLevelItemCount() == 0)
        lay.addWidget(self.empty)
        # One primary on the right, the way out left of it (docs/design-guide.md: Dialogs).
        buttons = QtWidgets.QHBoxLayout()
        buttons.setSpacing(int(t.size("space_3")))
        self.new_button = C.Button(ctx, TX.tr("New project…"), on_click=self.new_project, key=False)
        self.other_button = C.Button(ctx, TX.tr("Open another…"), on_click=self.open_other, key=False)
        self.later_button = C.Button(ctx, TX.tr("Not now"), on_click=self.close, key=False)
        self.later_button.setToolTip(TX.tr("Start with no project open: the Projects and libraries window shows"))
        self.open_button = C.Button(ctx, TX.tr("Open"), kind="primary", on_click=self.open_chosen, key=False)
        self.open_button.setDefault(True)
        self.open_button.setEnabled(self.list.topLevelItemCount() > 0)
        buttons.addWidget(self.new_button)
        buttons.addWidget(self.other_button)
        buttons.addStretch(1)
        buttons.addWidget(self.later_button)
        buttons.addWidget(self.open_button)
        lay.addLayout(buttons)
        self.resize(720, 420)

    def chosen(self):
        it = self.list.currentItem()
        return it.data(0, QtCore.Qt.ItemDataRole.UserRole) if it is not None else None

    def run(self, action, **args):
        A.run(A.Context(self.shell, self.shell.focused_panel()), {"action": action, "args": args} if args else action)
        self.close_if_open()

    def choose(self, got):
        """Standalone: what was chosen kept, and the window closed."""
        self.got = got
        self.close()

    def new_project(self):
        if self.standalone:
            self.choose(("new",))
            return
        # Out of the way while New project asks: its folder chooser is drawn inside the
        # editor's window, which this window is over. Back if no project came of it.
        self.hide()
        try:
            self.run("project.new")
        finally:
            if self.shell.startup_prompt is self and not self.shell.engine.project(header=True).get("open"):
                self.show()
                self.raise_()
                self.activateWindow()

    def open_chosen(self):
        path = self.chosen()
        if not path:
            return
        if self.standalone:
            self.choose(("open", path))
        else:
            self.run("project.open", path=path)

    def open_other(self):
        from . import choosers as CH
        if self.standalone:
            # No window of the shell's to put its own chooser over yet: the system's.
            path = CH.system_file(self, TX.tr("Open a project"), os.path.expanduser("~"), TX.tr("editbrain projects (*.ebp)"))
        else:
            path = CH.file(A.Context(self.shell, self.shell.focused_panel()), TX.tr("Open a project"), os.path.expanduser("~"), TX.tr("editbrain projects (*.ebp)"), over=self)
        if not path:
            return
        if self.standalone:
            self.choose(("open", path))
        else:
            self.run("project.open", path=path)

    def close_if_open(self):
        """Gone once a project is open (by this or any other way)."""
        if self.shell.engine.project(header=True).get("open"):
            self.close()

    def closeEvent(self, e):
        if getattr(self.shell, "startup_prompt", None) is self:
            self.shell.startup_prompt = None
        super().closeEvent(e)


def choose(shell, reason="", at=None):
    """Asked before the shell's windows are up (Settings ▸ General ▸ At start not set to
    open the last project, or it didn't open): the projects listed, in a window of its
    own, `at` its middle (the first screen's if None). Returns ("open", path), ("new",)
    or None (Not now, or the window closed). `shell.answers` (a check's) answers it."""
    if getattr(shell, "answers", None):
        return shell.answers.pop(0)
    p = Prompt(shell, reason, standalone=True)
    shell.startup_prompt = p
    scr = QtWidgets.QApplication.primaryScreen().availableGeometry().center()
    x, y = at if at else (scr.x(), scr.y())
    p.move(int(x - p.width() / 2), int(y - p.height() / 2))
    loop = QtCore.QEventLoop()
    p.finished.connect(loop.quit)
    p.show()
    p.raise_()
    p.activateWindow()
    from . import hyprland as _hyprland
    _hyprland.bring(p)
    loop.exec()
    shell.startup_prompt = None
    return p.got


def show(shell, reason=""):
    if not wanted() or getattr(shell, "startup_prompt", None) is not None:
        return None
    p = Prompt(shell, reason)
    shell.startup_prompt = p
    p.show()
    p.raise_()
    p.activateWindow()
    from . import hyprland as _hyprland
    _hyprland.bring(p)
    return p
