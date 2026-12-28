"""The Projects and libraries window (docs/projects-and-media.md, Projects and libraries):
File ▸ Projects and libraries… (Ctrl+O, the action project.window), a window of its own over the editor, shown at
start only when no project is open. Each project folder's projects, and those opened lately
from elsewhere; a project opened out shows its own library (its parts and sizes), what it
uses where it lies, other libraries it uses and the projects it shares media with. Under
them, the libraries no project uses, each with Adopt into the open project and Delete….
What it shows is the engine's GetProjectsAndLibraries, read on a thread; it works nothing
out. Its commands are the project and library actions, given the project or library."""

import datetime
import os
import threading

from PySide6 import QtCore, QtGui, QtWidgets

from editbrain import text as TX
from . import actions as AC
from . import controls as C
from . import menus as M
from .actions import action

PATH = QtCore.Qt.ItemDataRole.UserRole  # a project's row: its path
LIB = QtCore.Qt.ItemDataRole.UserRole + 1  # an unused library's row: its id


def size_words(n):
    n = int(n or 0)
    return f"{n / 1e9:,.0f} GB" if n >= 1e9 else f"{n / 1e6:,.0f} MB" if n >= 1e6 else TX.tr("under 1 MB")


def files_words(n):
    n = int(n or 0)
    return TX.trn("{files} file", "{files} files", n, files=f"{n:,}")


def library_name(lib):
    """Its name, else its first part's folder's."""
    parts = lib.get("parts") or []
    return lib.get("name") or (os.path.basename((parts[0].get("path") or "").rstrip("/")) if parts else "") or lib["id"]


def when_words(secs, now=None):
    """"today 10:38", "Nov 24", "Nov 24, 2025"."""
    try:
        t = datetime.datetime.fromtimestamp(int(secs))
    except (TypeError, ValueError, OSError):
        return ""
    now = now or datetime.datetime.now()
    if t.date() == now.date():
        return t.strftime("today %H:%M")
    # The day without a leading zero by hand: strftime's %-d is Linux's only (Windows refuses it).
    return f"{t.strftime('%b')} {t.day}" + ("" if t.year == now.year else f", {t.year}")


def part_words(p):
    where = p.get("location") or os.path.basename((p.get("path") or "").rstrip("/"))
    part = f"{where} · {size_words(p.get('bytes'))}"
    return part if p.get("online", True) else TX.tr("{part} (not connected)", part=part)


def counts_words(p):
    if p.get("error"):
        return TX.tr("can't be read: {error}", error=p['error'])
    if p.get("backup_of"):
        return TX.tr("a backup: opens as a copy")
    bits = []
    for key in ("sequences", "bins", "files"):
        n = p.get(key)
        if n is not None:
            many = f"{n:,}"
            bits.append(TX.trn("{sequences} sequence", "{sequences} sequences", n, sequences=many) if key == "sequences" else TX.trn("{bins} bin", "{bins} bins", n, bins=many) if key == "bins" else files_words(n))
    return " · ".join(bits)


@action("library.adopt", "Make a library the open project's own…")
def adopt(ctx, library, sure=False):
    """`library` (an id) becomes the open project's own: what it ingests into from now on.
    For a library whose project is gone, or one brought from another machine. The library
    the project had stays as it is, its media played from there as before. Refused while
    another project found has it as its own. Asked first (sure: no question)."""
    e = ctx.engine
    project = e.project(header=True).get("path")
    if not project:
        raise RuntimeError(TX.tr("open the project to give it this library"))
    name = os.path.splitext(os.path.basename(project))[0]
    if not sure and ctx.shell.ask(f"Make this library {name}'s own? New media ingested into {name} goes into it; the library it has now stays as it is.",
                                  {"adopt": "Make it the project's"}) != "adopt":
        return None
    r = e.adopt_library(library)
    ctx.shell.say(TX.tr("The library is {name}'s now", name=name))
    refresh(ctx.shell)
    return r


@action("library.delete", "Delete a library with its media…")
def delete(ctx, library, name="", sure=False):
    """`library` (an id), in every part, into the Trash with the copies ingest
    made (its waveforms, proxies, thumbnails and transcripts too). Only for a library no
    project found uses: a dialog shows what goes and wants its name typed (sure: no
    dialog). Originals used in place stay."""
    from .libraries import TypedDialog
    e = ctx.engine
    plan = e.delete_library(library, dry_run=True)
    name = name or library
    if not sure:
        files = sum(p["files"] for p in plan["parts"])
        # translators: {folders} is "1 folder" or "3 folders"
        text = (TX.trn("Goes to the Trash: {folders}, with {copies} copy ingest made ({size}) and its waveforms, proxies, thumbnails and transcripts.",
                       "Goes to the Trash: {folders}, with {copies} copies ingest made ({size}) and its waveforms, proxies, thumbnails and transcripts.", files,
                       folders=TX.trn("{n} folder", "{n} folders", len(plan["parts"])), copies=f"{files:,}", size=size_words(sum(p["bytes"] for p in plan["parts"])))
                + "\n" + (TX.trn("Stays: {n} original used in place, and every copy's camera original.", "Stays: {n} originals used in place, and every copy's camera original.", plan["in_place"])
                          if plan["in_place"] else TX.tr("Stays: every copy's camera original.")))
        d = TypedDialog(QtWidgets.QApplication.activeWindow() or ctx.shell.windows[0], TX.tr("Delete the library {name}", name=name), text, name, TX.tr("Move all to Trash"))
        if not d.exec():
            return None
    r = e.delete_library(library)
    ctx.shell.say(TX.tr("The library {name} is in the Trash", name=name))
    refresh(ctx.shell)
    return r


def open_window(shell):
    w = getattr(shell, "projects_window", None)
    if w is None:
        w = shell.projects_window = Window(shell)
    w.read()
    w.show()
    w.raise_()
    w.activateWindow()
    return w


def fill_recent_menu(shell, menu):
    """File ▸ Open recent: the projects opened lately, as the engine lists them (GetProjects'
    recent), the open one left out; each opens it (project.open with its path)."""
    menu.clear()
    try:
        listed = shell.engine.recent_projects()
    except Exception as ex:  # noqa: BLE001
        menu.addAction(TX.tr("Can't list them: {error}", error=ex)).setEnabled(False)
        return
    here = listed.get("open")
    paths = [p for p in listed.get("recent") or [] if p != here][:10]
    names = [os.path.splitext(os.path.basename(p))[0] for p in paths]
    for p, name in zip(paths, names):
        # A name twice: each with its folder after it.
        shown = name + (f"  ({os.path.basename(os.path.dirname(p))})" if names.count(name) > 1 else "")
        q = menu.addAction(shown, lambda p=p: AC.run(AC.Context(shell, None), {"action": "project.open", "args": {"path": p}}))
        q.setToolTip(p)
        q.setData("project.open")
    if not paths:
        menu.addAction(TX.tr("No other project opened lately")).setEnabled(False)


def refresh(shell):
    """Read again, if the window is showing (a project opened, made, renamed or deleted)."""
    w = getattr(shell, "projects_window", None)
    if w is not None and w.isVisible():
        w.read()


class _Aside(QtCore.QObject):
    read = QtCore.Signal(int, object)


class Window(QtWidgets.QWidget):
    def __init__(self, shell):
        super().__init__(shell.windows[0] if shell.windows else None, QtCore.Qt.WindowType.Window)
        self.shell = shell
        self.ctx = AC.Context(shell, None)
        self.data = {}
        self.asked = 0
        self.reading = False  # asked, its answer not in yet
        self.aside = _Aside()
        self.aside.read.connect(self.got)
        t = shell.theme
        self.setWindowTitle(TX.tr("Projects and libraries"))
        self.resize(720, 640)
        lay = QtWidgets.QVBoxLayout(self)
        m = int(t.size("space_4"))
        lay.setContentsMargins(m, m, m, m)
        lay.setSpacing(int(t.size("space_3")))
        top = QtWidgets.QHBoxLayout()
        top.setSpacing(int(t.size("space_2")))
        top.addWidget(C.Button(self.ctx, TX.tr("New…"), command="project.new", key=False))
        self.folders_b = C.Button(self.ctx, TX.tr("Folders"), on_click=self.folders_menu, key=False, menu=True)
        top.addWidget(self.folders_b)
        top.addStretch(1)
        more = C.Button(self.ctx, "⋯", kind="ghost", on_click=self.more_menu, key=False)
        more.setToolTip(TX.tr("More"))
        top.addWidget(more)
        lay.addLayout(top)
        self.tree = QtWidgets.QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.setColumnCount(3)
        self.tree.setUniformRowHeights(False)
        self.tree.setRootIsDecorated(True)
        self.tree.setSelectionMode(QtWidgets.QAbstractItemView.SelectionMode.SingleSelection)
        self.tree.header().setStretchLastSection(False)
        self.tree.header().setSectionResizeMode(0, QtWidgets.QHeaderView.ResizeMode.Stretch)
        self.tree.header().setSectionResizeMode(1, QtWidgets.QHeaderView.ResizeMode.ResizeToContents)
        self.tree.header().setSectionResizeMode(2, QtWidgets.QHeaderView.ResizeMode.ResizeToContents)
        self.tree.itemDoubleClicked.connect(lambda it, _c: self.open_chosen())
        self.tree.itemSelectionChanged.connect(self.enable)
        self.tree.setContextMenuPolicy(QtCore.Qt.ContextMenuPolicy.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self.row_menu)
        lay.addWidget(self.tree, 1)
        self.hint = QtWidgets.QLabel(TX.tr("Right-click a project for Duplicate, Rename, Copy with media, Bring back, Move to Trash"))
        C.dim(self.hint)
        foot = QtWidgets.QHBoxLayout()
        foot.addWidget(self.hint, 1)
        close = C.Button(self.ctx, TX.tr("Close"), on_click=self.close, key=False)
        self.open_b = C.Button(self.ctx, TX.tr("Open"), kind="primary", on_click=self.open_chosen, key="Enter")
        foot.addWidget(close)
        foot.addWidget(self.open_b)
        lay.addLayout(foot)
        QtGui.QShortcut(QtGui.QKeySequence("Escape"), self, self.close)  # not text
        for k in ("Return", "Enter"):  # not text
            QtGui.QShortcut(QtGui.QKeySequence(k), self.tree, self.open_chosen, context=QtCore.Qt.ShortcutContext.WidgetShortcut)
        # The project chosen: renamed, duplicated, to the Trash, deleted with its media.
        for k, name in (("F2", "project.rename"), ("Ctrl+D", "project.duplicate"), ("Delete", "project.trash"), ("Shift+Delete", "project.trash_with_media")):  # not text
            QtGui.QShortcut(QtGui.QKeySequence(k), self.tree, lambda n=name: self.on_chosen(n), context=QtCore.Qt.ShortcutContext.WidgetShortcut)
        self.enable()

    # Reading

    def read(self):
        """GetProjectsAndLibraries on a thread: every project's file and every library's
        catalog are read (shared storage makes it slow)."""
        self.asked += 1
        self.reading = True
        mine, path = self.asked, self.shell.engine.path

        def ask():
            from editbrain.client import Engine
            try:
                got = Engine(path).projects_and_libraries()
            except Exception as ex:  # noqa: BLE001
                got = ex
            try:
                self.aside.read.emit(mine, got)
            except RuntimeError:  # closed meanwhile
                pass
        threading.Thread(target=ask, daemon=True, name="projects and libraries").start()

    def got(self, mine, got):
        if mine != self.asked:
            return
        self.reading = False
        if isinstance(got, Exception):
            self.shell.say(TX.tr("Projects and libraries: {got}", got=got))
            return
        self.data = got
        self.fill()

    # Showing

    def heading(self, text):
        it = QtWidgets.QTreeWidgetItem([text])
        it.setFlags(QtCore.Qt.ItemFlag.ItemIsEnabled)
        f = it.font(0)
        f.setBold(True)
        it.setFont(0, f)
        it.setForeground(0, self.shell.theme.color("text_dim"))
        self.spanned.append(it)
        return it

    def detail(self, parent, title, lines, dim=False):
        """A titled line under a project opened out: its library, what it uses, whom it shares with."""
        it = QtWidgets.QTreeWidgetItem(parent, [f"{title}: {lines}"])
        it.setFlags(QtCore.Qt.ItemFlag.ItemIsEnabled)
        self.spanned.append(it)
        if dim:
            it.setForeground(0, self.shell.theme.color("text_dim"))
        return it

    def fill(self):
        # Columns sized to their contents are measured again for each row added: held
        # while the rows are made, then sized once.
        head = self.tree.header()
        fixed = QtWidgets.QHeaderView.ResizeMode.Interactive
        for c in (1, 2):
            head.setSectionResizeMode(c, fixed)
        self.tree.setUpdatesEnabled(False)
        self.spanned = []  # headings and detail lines, across every column
        try:
            self.fill_rows()
            # Spanned through the view once all are in: an item's own setFirstColumnSpanned
            # lays the tree out again each time (4 ms for 60 lines), and does nothing for
            # one not in the tree yet.
            for it in self.spanned:
                i = self.tree.indexFromItem(it)
                self.tree.setFirstColumnSpanned(i.row(), i.parent(), True)
        finally:
            self.tree.setUpdatesEnabled(True)
            for c in (1, 2):
                head.setSectionResizeMode(c, QtWidgets.QHeaderView.ResizeMode.ResizeToContents)

    def fill_rows(self):
        d = self.data
        chosen = self.chosen_path()
        opened = {self.tree.topLevelItem(i).child(j).data(0, PATH) for i in range(self.tree.topLevelItemCount())
                  for j in range(self.tree.topLevelItem(i).childCount()) if self.tree.topLevelItem(i).child(j).isExpanded()}
        self.tree.clear()
        t = self.shell.theme
        by_folder = {}
        for p in d.get("projects") or []:
            by_folder.setdefault(p.get("folder"), []).append(p)
        groups = [(TX.tr("Projects · {folder}", folder=f["name"]), f["name"]) for f in d.get("folders") or []]
        if None in by_folder:
            groups.append((TX.tr("Opened lately, elsewhere"), None))
        for title, folder in groups:
            head = self.heading(title)
            self.tree.addTopLevelItem(head)
            head.setExpanded(True)
            listed = sorted(by_folder.get(folder, []), key=lambda p: (not p.get("open"), -(p.get("modified") or 0)))
            if not listed:
                QtWidgets.QTreeWidgetItem(head, [TX.tr("No projects here yet")]).setForeground(0, t.color("text_dim"))
            for p in listed:
                name = p["name"] + ("  · " + TX.tr("open") if p.get("open") else "") + ("  · " + TX.tr("{user} has it open", user=p["lock"]["user"]) if (p.get("lock") or {}).get("user") and not p.get("open") else "")
                it = QtWidgets.QTreeWidgetItem(head, [name, counts_words(p), when_words(p.get("modified"))])
                it.setData(0, PATH, p["path"])
                it.setToolTip(0, p["path"])
                if p.get("open"):
                    f = it.font(0)
                    f.setBold(True)
                    it.setFont(0, f)
                if p.get("backup_of"):  # kept from before bins: opened, it is copied first
                    it.setText(0, it.text(0) + "  · " + TX.tr("a backup: opens as a copy"))
                    it.setForeground(0, t.color("text_dim"))
                if p.get("error"):
                    it.setForeground(1, t.color("warn"))
                it.setForeground(2, t.color("text_dim"))
                lib = p.get("library")
                if lib:
                    self.detail(it, TX.tr("Its library"), ", ".join(part_words(x) for x in lib.get("parts") or []) or lib.get("name") or lib["id"])
                else:
                    self.detail(it, TX.tr("Its library"), TX.tr("none yet: made when it first ingests"), dim=True)
                if p.get("outside"):
                    self.detail(it, TX.tr("Uses where it lies"), ", ".join(f"{os.path.basename(o['place'].rstrip('/')) or o['place']} · {files_words(o['files'])}" for o in p["outside"]))
                if p.get("uses"):
                    self.detail(it, TX.tr("Uses files of"), ", ".join(f"{u.get('name') or u['id']} ({files_words(u['files'])})" if u.get("online", True) else TX.tr("{library} ({files}, not connected)", library=u.get("name") or u["id"], files=files_words(u["files"])) for u in p["uses"]))
                if p.get("shares_with"):
                    self.detail(it, TX.tr("Shares media with"), ", ".join(TX.tr("{project} ({files} of its library)", project=s["name"], files=files_words(s["files"])) for s in p["shares_with"]))
                it.setExpanded(p["path"] in opened or (p.get("open") and not opened))
                if p["path"] == chosen:
                    it.setSelected(True)
        unused = d.get("unused") or []
        if unused:
            head = self.heading(TX.tr("Libraries no project uses"))
            self.tree.addTopLevelItem(head)
            head.setExpanded(True)
            for lib in unused:
                made = (lib.get("made_for") or {}).get("name")
                name = library_name(lib)
                where = ", ".join(part_words(x) for x in lib.get("parts") or [])
                it = QtWidgets.QTreeWidgetItem(head, [name + ("  · " + TX.tr("made for {project}", project=made) if made else ""), where, files_words(lib.get("media"))])
                it.setToolTip(0, "\n".join(x.get("path", "") for x in lib.get("parts") or []))
                it.setData(0, LIB, lib["id"])
                it.setForeground(2, t.color("text_dim"))
        if not d.get("folders") and not d.get("projects"):
            self.tree.addTopLevelItem(self.heading(TX.tr("No project folders yet: Folders ▸ Add a project folder…, or New… to make a project")))
        self.enable()

    def rows(self):
        """The projects' rows."""
        return [h.child(j) for h in (self.tree.topLevelItem(i) for i in range(self.tree.topLevelItemCount()))
                for j in range(h.childCount()) if h.child(j).data(0, PATH)]

    def choose(self, path):
        it = next((r for r in self.rows() if r.data(0, PATH) == path), None)
        if it is not None:
            self.tree.setCurrentItem(it)
            it.setSelected(True)
        return it

    def chosen_path(self):
        it = self.tree.currentItem()
        return it.data(0, PATH) if it is not None and it.isSelected() else None

    def chosen_library(self):
        it = self.tree.currentItem()
        return it.data(0, LIB) if it is not None and it.isSelected() else None

    def project_of(self, path):
        return next((p for p in self.data.get("projects") or [] if p["path"] == path), None)

    def enable(self):
        path = self.chosen_path()
        p = self.project_of(path) if path else None
        self.open_b.setEnabled(bool(p) and not p.get("open"))

    # Commands

    def open_chosen(self):
        path = self.chosen_path()
        p = self.project_of(path) if path else None
        if p is None or p.get("open"):
            return
        AC.run(self.ctx, {"action": "project.open", "args": {"path": path}})
        self.close()

    def on_chosen(self, name):
        path = self.chosen_path()
        if path:
            AC.run(self.ctx, {"action": name, "args": {"path": path}})

    def row_menu(self, pos):
        it = self.tree.itemAt(pos)
        if it is not None:
            self.tree.setCurrentItem(it)
            it.setSelected(True)
        path, lib = self.chosen_path(), self.chosen_library()
        at = self.tree.viewport().mapToGlobal(pos)
        if lib:
            return self.library_menu(lib, at)
        if not path:
            return self.more_menu(at)
        p = self.project_of(path) or {}
        not_open = None if p.get("open") else TX.tr("open the project first")
        m = M.Menu(self.ctx, "projects.window", p.get("name", ""), help="task/projects-and-libraries", own=True)
        m.command("project.open", TX.tr("Open"), why=TX.tr("it is open") if p.get("open") else None, path=path)
        m.command("project.duplicate", TX.tr("Duplicate…"), path=path)
        m.command("project.rename", TX.tr("Rename…"), path=path)
        m.command("project.people", TX.tr("People…"), why=not_open)
        m.sep()
        m.command("project.copy_with_media", TX.tr("Copy with media…"), why=not_open)
        m.command("project.copy_without_media", TX.tr("Copy without media…"), why=not_open)
        m.command("project.bring_back", TX.tr("Bring back…"), why=None if not_open is None else TX.tr("open the project the travel copy was made from"))
        lib_id = (p.get("library") or {}).get("id")
        m.command("media.bring_in", TX.tr("Bring into its library the files it uses where they lie…"),
                  why=not_open or (None if p.get("outside") else TX.tr("every file of it is in its library")), library=lib_id)
        m.sep()
        m.command("project.trash", TX.tr("Move to Trash…"), path=path)
        m.command("project.trash_with_media", TX.tr("Delete with its media…"), path=path)
        m.exec(at)

    def library_menu(self, lib, at):
        row = next((x for x in self.data.get("unused") or [] if x["id"] == lib), {})
        name = library_name(row) if row else lib
        here = self.data.get("open")
        m = M.Menu(self.ctx, "projects.window", name, help="task/projects-and-libraries", own=True)
        m.command("library.adopt", TX.tr("Adopt into {project}", project=os.path.splitext(os.path.basename(here))[0]) if here else TX.tr("Adopt into the open project"),
                  why=None if here else TX.tr("open the project to give it this library"), library=lib)
        m.command("library.rename_folders", TX.tr("Rename its folders to match…"), library=lib)
        m.command("library.delete", TX.tr("Delete…"), library=lib, name=name)
        m.exec(at)

    def folders_menu(self):
        m = M.Menu(self.ctx, "projects.folders", TX.tr("Project folders"), help="task/projects-and-libraries", own=True)
        m.command("project.add_folder", TX.tr("Add a project folder…"))
        folders = self.data.get("folders") or []
        if folders:
            m.sep()
            for f in folders:
                m.command("project.remove_folder", TX.tr("Stop listing {name} ({path})", name=f["name"], path=f["path"]), name=f["name"])
        m.exec(self.folders_b.mapToGlobal(QtCore.QPoint(0, self.folders_b.height())))

    def more_menu(self, at=None):
        m = M.Menu(self.ctx, "projects.window", TX.tr("Projects and libraries"), help="task/projects-and-libraries", own=True)
        m.command("project.new", TX.tr("New project…"))
        m.command("project.close", TX.tr("Close the open project"))
        m.command("projects.read_again", TX.tr("Read again"))
        m.exec(at if isinstance(at, QtCore.QPoint) else QtGui.QCursor.pos())


@action("projects.read_again", "Read the projects and libraries again")
def read_again(ctx):
    """The Projects and libraries window's list read again from every project folder and
    library (it reads again by itself as a project is made, opened, renamed or deleted)."""
    w = getattr(ctx.shell, "projects_window", None)
    if w is not None:
        w.read()
