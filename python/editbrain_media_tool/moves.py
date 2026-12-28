"""Moves, keeping footage and deleting (docs/media-tool.md, "Moving" and "Deleting"): the Moves tab (part
moves running and done, folders moves left behind) and the dialogs the Libraries tab
opens. Each dialog shows its dry run, what would be done and anything refused and why,
before its one button does it; the engine checks the job's drives and the media lock
whatever the dialog shows."""

import os

from PySide6 import QtCore, QtWidgets

from editbrain import text as TX
from editbrain_shell import controls as CT

from . import drives as D

TITLE = "editbrain-media-tool"


def time_text(secs):
    secs = int(secs or 0)
    if secs >= 3600:
        return f"about {secs // 3600} h {secs // 60 % 60} min"
    if secs >= 60:
        return f"about {secs // 60} min"
    return "under a minute"


def refused_text(refused):
    return "\n".join(TX.tr("Refused: {problem}", problem=r) for r in refused)


class Plan(QtWidgets.QDialog):
    """A dialog: its choices at the top, the dry run's answer under them (asked again as
    they change), and Cancel and one primary button that does it."""

    def __init__(self, tool, title, go_label, danger=False):
        super().__init__(tool)
        self.tool, self.ctx = tool, tool.ctx
        self.setWindowTitle(title)
        self.setMinimumWidth(560)
        t = self.ctx.theme
        sp = int(t.size("space_3"))
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(sp * 2, sp * 2, sp * 2, sp * 2)
        lay.setSpacing(sp)
        head = QtWidgets.QLabel(title)
        head.setFont(t.font("heading"))
        lay.addWidget(head)
        self.form = QtWidgets.QFormLayout()
        lay.addLayout(self.form)
        lay.addWidget(CT.heading(QtWidgets.QLabel(TX.tr("WHAT WOULD BE DONE")), t))
        self.plan = QtWidgets.QLabel()
        self.plan.setWordWrap(True)
        self.plan.setTextInteractionFlags(QtCore.Qt.TextInteractionFlag.TextSelectableByMouse)
        self.plan.setMinimumHeight(80)
        self.plan.setAlignment(QtCore.Qt.AlignmentFlag.AlignTop)
        lay.addWidget(self.plan, 1)
        row = QtWidgets.QHBoxLayout()
        row.addStretch(1)
        row.addWidget(CT.Button(self.ctx, TX.tr("Cancel"), kind="ghost", key=False, on_click=self.reject))
        self.go = CT.Button(self.ctx, go_label, kind="danger" if danger else "primary", key=False, on_click=self.do)
        row.addWidget(self.go)
        lay.addLayout(row)
        self.result_value = None

    def ask(self):
        """The dry run again: (text, may go)."""
        raise NotImplementedError

    def run(self):
        """Do it; returns what the engine answered."""
        raise NotImplementedError

    def refresh(self, *_):
        try:
            text, ok = self.ask()
        except Exception as ex:  # noqa: BLE001
            text, ok = TX.tr("Refused: {problem}", problem=ex), False
        self.plan.setText(text)
        self.go.setEnabled(ok)

    def do(self):
        try:
            self.result_value = self.run()
        except Exception as ex:  # noqa: BLE001
            self.plan.setText(TX.tr("Refused: {problem}", problem=ex))
            self.go.setEnabled(False)
            return
        self.accept()


def writable_drives(tool):
    return [d for d in D.drives(tool.engine) if d["online"] and tool.job.started and tool.job.may_write(d["name"])]


def outside_note(engine, library, then=""):
    """What `library` uses where it is, outside its own folders, as a paragraph to end a
    plan with; "" if nothing is."""
    try:
        out = engine.outside(library)
    except Exception:  # noqa: BLE001  (a part not there now)
        return ""
    if not out["files"]:
        return ""
    n = out["files"]
    places = sorted(out["places"], key=lambda p: -p["files"])
    where = ", ".join(f"{p['folder']} ({p['files']:,})" for p in places[:3])
    if len(places) > 3:
        where = TX.tr("{places} and {more} more", places=where, more=len(places) - 3)
    said = TX.trn("{count} file of this library is used where it is, not in its folders: {where}.",
                  "{count} files of this library are used where they are, not in its folders: {where}.", n, count=f"{n:,}", where=where)
    return f"\n\n{said} {then}".rstrip()


class MovePartDialog(Plan):
    """A library, or one part of it, to another drive."""

    def __init__(self, tool, lib):
        super().__init__(tool, TX.tr("Move {name} to another drive", name=lib["name"]), TX.tr("Move"))
        self.lib = lib
        self.part = QtWidgets.QComboBox()
        for p in lib["parts"]:
            base = os.path.basename(p["path"].rstrip("/\\"))
            self.part.addItem(f"{base}  ({p.get('location') or '?'}, {D.size_text(p.get('bytes') or 0)})", p["id"])
        self.form.addRow(TX.tr("Part"), self.part)
        self.to = QtWidgets.QComboBox()
        self.form.addRow("To", self.to)
        self.part.currentIndexChanged.connect(self.fill_to)
        self.to.currentIndexChanged.connect(self.refresh)
        self.fill_to()

    def fill_to(self, *_):
        """The drives it may go to: those the job may write to, but the one it is on."""
        here = next((p.get("location") for p in self.lib["parts"] if p["id"] == self.part.currentData()), None)
        self.to.blockSignals(True)
        self.to.clear()
        for d in writable_drives(self.tool):
            if d["name"] != here:
                self.to.addItem(f"{d['name']}  ({D.size_text(d['free'])} free)", d["name"])
        self.to.blockSignals(False)
        self.refresh()

    def ask(self):
        if self.to.count() == 0:
            return TX.tr("No other drive this job may write to: set one to Can write in the Drives tab, then Use these drives."), False
        r = self.tool.engine.move_library_part(self.part.currentData(), self.to.currentData(), dry_run=True)
        moved = dict(count=f"{r['files']:,}", size=D.size_text(r["bytes"]), to=r["to"], time=time_text(r["seconds"]), drive=self.to.currentData(), free=D.size_text(r["free"]))
        text = TX.trn("{count} file, {size}, copied to {to} and each checked against its source, "
                      "{time}. Then its catalog is written there and the part is found there: projects need no relinking. "
                      "The old folder stays until you delete it (Moves tab). {drive} has {free} free.",
                      "{count} files, {size}, copied to {to} and each checked against its source, "
                      "{time}. Then its catalog is written there and the part is found there: projects need no relinking. "
                      "The old folder stays until you delete it (Moves tab). {drive} has {free} free.", r["files"], **moved)
        text += outside_note(self.tool.engine, self.lib["id"], TX.tr("They are not moved: they stay where they are, and the library goes on using them there."))
        return text + ("\n\n" + refused_text(r["refused"]) if r["refused"] else ""), not r["refused"]

    def run(self):
        return self.tool.engine.move_library_part(self.part.currentData(), self.to.currentData())


class IntoLibraryDialog(Plan):
    """Clips into another library (MoveMedia)."""

    def __init__(self, tool, keys, libs, here):
        super().__init__(tool, TX.trn("Move {n} clip into another library", "Move {n} clips into another library", len(keys)), TX.tr("Move"))
        self.keys = keys
        self.to = QtWidgets.QComboBox()
        for l in libs:
            if l["id"] != here:
                self.to.addItem(l["name"], l["id"])
        self.form.addRow(TX.tr("Into"), self.to)
        self.to.currentIndexChanged.connect(self.refresh)
        self.refresh()

    def ask(self):
        if self.to.count() == 0:
            return TX.tr("No other library on the drives this job may read."), False
        r = self.tool.engine.move_media(self.keys, self.to.currentData(), dry_run=True)
        ps = ", ".join(p["name"] for p in r["projects"]) or TX.tr("no project found")
        text = TX.trn("{n} clip moved with their proxies, waveforms, thumbnails and transcripts; projects relinked: {projects}. The old library keeps a note of where each went.",
                      "{n} clips moved with their proxies, waveforms, thumbnails and transcripts; projects relinked: {projects}. The old library keeps a note of where each went.",
                      len(r["moved"]), projects=ps)
        return text + ("\n\n" + refused_text(r["refused"]) if r["refused"] else ""), not r["refused"]

    def run(self):
        return self.tool.engine.move_media(self.keys, self.to.currentData())


class KeepDialog(Plan):
    """Keeping footage from a library that's going: what, how much, and where to."""

    NEW = "new"

    def __init__(self, tool, lib, keys, names, libs):
        super().__init__(tool, TX.tr("Keep footage from {name}", name=lib["name"]), TX.tr("Keep"))
        self.lib, self.keys, self.names = lib, keys, names
        self.form.addRow(TX.tr("Clips"), QtWidgets.QLabel(TX.tr("{count} chosen", count=len(keys)) + (" · " + TX.tr("{count} range(s) marked in the viewer", count=len(self.ranges())) if self.ranges() else "")))
        self.how = CT.Segmented(self.ctx, (("handles", TX.tr("What is used, with handles")), ("whole", TX.tr("Whole clips"))), "handles", on_change=lambda *_: self.refresh())
        self.form.addRow(TX.tr("How much"), self.how)
        self.handles = QtWidgets.QSpinBox()
        self.handles.setRange(0, 24 * 60 * 10)
        self.handles.setValue(24)
        self.handles.setSuffix(TX.tr(" frames each side"))
        self.handles.valueChanged.connect(self.refresh)
        self.form.addRow(TX.tr("Handles"), self.handles)
        self.into = QtWidgets.QComboBox()
        self.into.addItem(TX.tr("A new stock library"), self.NEW)
        for l in libs:
            if l["id"] != lib["id"]:
                self.into.addItem(l["name"], l["id"])
        self.into.currentIndexChanged.connect(self.refresh)
        self.form.addRow(TX.tr("Into"), self.into)
        self.name = QtWidgets.QLineEdit(f"{lib['name']} kept")
        self.form.addRow(TX.tr("New library's name"), self.name)
        self.drive = QtWidgets.QComboBox()
        for d in writable_drives(tool):
            self.drive.addItem(d["name"], d["name"])
        self.form.addRow("On", self.drive)
        self.projects = QtWidgets.QListWidget()
        self.projects.setMaximumHeight(90)
        for p in lib["projects"]:
            it = QtWidgets.QListWidgetItem(p["name"])
            it.setData(QtCore.Qt.ItemDataRole.UserRole, p["path"])
            it.setFlags(it.flags() | QtCore.Qt.ItemFlag.ItemIsUserCheckable)
            it.setCheckState(QtCore.Qt.CheckState.Unchecked)
            self.projects.addItem(it)
        self.form.addRow(TX.tr("Associated with"), self.projects)
        self.refresh()

    def ranges(self):
        return [(r["key"], r["in"], r["out"] + 1) for r in self.tool.kept_ranges if r["key"] in self.keys]

    def new_library(self):
        return self.into.currentData() == self.NEW

    def refresh(self, *_):
        new = self.new_library()
        for w in (self.name, self.drive, self.projects):
            w.setEnabled(new)
        self.handles.setEnabled(self.how.value() == "handles")
        super().refresh()

    def ask(self):
        whole = self.how.value() == "whole"
        if self.new_library():
            if self.drive.count() == 0:
                return TX.tr("No drive this job may write to for the new library: set one to Can write in the Drives tab."), False
            # A dry run needs somewhere real: the library being kept from stands in.
            target = self.lib["id"]
        else:
            target = self.into.currentData()
        if whole:
            r = self.tool.engine.move_media(self.keys, target, dry_run=True)
            refused = [x for x in r["refused"] if not (self.new_library() and "in that library already" in x)]
            ps = ", ".join(p["name"] for p in r["projects"]) or TX.tr("no project found")
            text = TX.trn("{n} whole clip moved with all their side files; projects relinked: {projects}.", "{n} whole clips moved with all their side files; projects relinked: {projects}.",
                          len(self.keys), projects=ps)
            return text + ("\n\n" + refused_text(refused) if refused else ""), not refused
        r = self.tool.engine.keep_footage(self.keys, target, handles=self.handles.value(), ranges=self.ranges(), dry_run=True)
        lines = []
        for k in r["kept"]:
            n = self.names.get(k["from"], k["from"])
            lines.append(TX.tr("{name}: frames {start} to {end} ({count} frames)", name=n, start=f"{k['start']:,}", end=f"{k['end']:,}", count=f"{k['end'] - k['start']:,}"))
        ps = ", ".join(p["name"] for p in r["projects"]) or TX.tr("no project found")
        text = TX.tr("One piece of each clip, from the first frame used to the last, with handles; picture copied as it is, sound "
                     "to the sample, then taken in and every cut within it relinked, keeping its frame. Projects: {projects}.", projects=ps) + "\n\n" + "\n".join(lines)
        return text + ("\n\n" + refused_text(r["refused"]) if r["refused"] else ""), not r["refused"]

    def run(self):
        e = self.tool.engine
        if self.new_library():
            projects = [self.projects.item(i).data(QtCore.Qt.ItemDataRole.UserRole) for i in range(self.projects.count())
                        if self.projects.item(i).checkState() == QtCore.Qt.CheckState.Checked]
            target = e.make_library(self.name.text().strip() or TX.tr("Kept"), self.drive.currentData(), projects=projects)["library"]
        else:
            target = self.into.currentData()
        if self.how.value() == "whole":
            return e.keep_footage(self.keys, target, whole=True)
        out = e.keep_footage(self.keys, target, handles=self.handles.value(), ranges=self.ranges())
        self.tool.kept_ranges = [r for r in self.tool.kept_ranges if r["key"] not in self.keys]
        return out


class DeleteLibraryDialog(Plan):
    """A library no project uses deleted: its owner, or the production's password; its
    name typed."""

    def __init__(self, tool, lib):
        super().__init__(tool, TX.tr("Delete {name}", name=lib["name"]), TX.tr("Delete"), danger=True)
        self.lib = lib
        self.password = QtWidgets.QLineEdit()
        self.password.setEchoMode(QtWidgets.QLineEdit.EchoMode.Password)
        self.password.setPlaceholderText(TX.tr("Only if you aren't its owner"))
        self.password.textChanged.connect(self.refresh)
        self.form.addRow(TX.tr("Production's password"), self.password)
        self.typed = QtWidgets.QLineEdit()
        self.typed.setPlaceholderText(lib["name"])
        self.typed.textChanged.connect(self.refresh)
        self.form.addRow(TX.tr("Type its name to delete it"), self.typed)
        self.refresh()

    def ask(self):
        r = self.tool.engine.delete_library(self.lib["id"], dry_run=True, password=self.password.text())
        files = sum(p["files"] for p in r["parts"])
        size = sum(p["bytes"] for p in r["parts"])
        gone = dict(files=f"{files:,}", size=D.size_text(size))
        if r["in_place"]:
            text = TX.trn("{n} part folder, {files} files, {size}, into the Trash; {originals} originals used in place stay where they are.",
                          "{n} part folders, {files} files, {size}, into the Trash; {originals} originals used in place stay where they are.", len(r["parts"]),
                          originals=f"{r['in_place']:,}", **gone)
        else:
            text = TX.trn("{n} part folder, {files} files, {size}, into the Trash.", "{n} part folders, {files} files, {size}, into the Trash.", len(r["parts"]), **gone)
        text += f"\n{r.get('note', '')}"
        return text, self.typed.text().strip() == self.lib["name"]

    def run(self):
        return self.tool.engine.delete_library(self.lib["id"], password=self.password.text())


class DeleteLeftDialog(Plan):
    """What a part move left behind, deleted once every file it moved is checked there."""

    def __init__(self, tool, left):
        super().__init__(tool, TX.tr("Delete what a move left behind"), TX.tr("Delete"), danger=True)
        self.left = left
        self.form.addRow(TX.tr("Folder"), CT.dim(QtWidgets.QLabel(left["path"])))
        self.form.addRow(TX.tr("Moved to"), CT.dim(QtWidgets.QLabel(str(left["to"]))))
        self.password = QtWidgets.QLineEdit()
        self.password.setEchoMode(QtWidgets.QLineEdit.EchoMode.Password)
        self.password.setPlaceholderText(TX.tr("Only if you aren't its owner"))
        self.password.textChanged.connect(self.refresh)
        self.form.addRow(TX.tr("Production's password"), self.password)
        self.refresh()

    def ask(self):
        r = self.tool.engine.delete_left_behind(self.left["path"], dry_run=True, password=self.password.text())
        return TX.trn("{count} file, {size}, each checked where it went, into the Trash.", "{count} files, {size}, each checked where it went, into the Trash.",
                      r["files"], count=f"{r['files']:,}", size=D.size_text(r["bytes"])) + f"\n{r['note']}", True

    def run(self):
        return self.tool.engine.delete_left_behind(self.left["path"], password=self.password.text())


class MovesTab(QtWidgets.QWidget):
    """Part moves, running and done, and the folders moves left behind."""

    def __init__(self, tool):
        super().__init__()
        self.tool, self.ctx = tool, tool.ctx
        t = self.ctx.theme
        sp = int(t.size("space_3"))
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(sp, sp, sp, sp)
        lay.addWidget(CT.heading(QtWidgets.QLabel("MOVES"), t))
        self.list = QtWidgets.QTreeWidget()
        self.list.setRootIsDecorated(False)
        self.list.setHeaderLabels([TX.tr("Part"), "To", TX.tr("State"), TX.tr("Done"), "By"])
        self.list.currentItemChanged.connect(lambda *_: self.show_buttons())
        lay.addWidget(self.list, 2)
        row = QtWidgets.QHBoxLayout()
        row.addStretch(1)
        self.stop = CT.Button(self.ctx, TX.tr("Stop"), key=False, on_click=self.stop_chosen)
        row.addWidget(self.stop)
        self.again = CT.Button(self.ctx, TX.tr("Carry on"), key=False, on_click=self.carry_on)
        row.addWidget(self.again)
        lay.addLayout(row)
        lay.addWidget(CT.heading(QtWidgets.QLabel(TX.tr("LEFT BEHIND BY MOVES")), t))
        self.left_list = QtWidgets.QTreeWidget()
        self.left_list.setRootIsDecorated(False)
        self.left_list.setHeaderLabels([TX.tr("Folder"), TX.tr("Moved to"), TX.tr("When"), "By", TX.tr("Size")])
        self.left_list.currentItemChanged.connect(lambda *_: self.show_buttons())
        lay.addWidget(self.left_list, 1)
        row = QtWidgets.QHBoxLayout()
        row.addWidget(CT.dim(QtWidgets.QLabel(TX.tr("A folder a move left stays until deleted here, once every file it moved is checked where it went."))), 1)
        self.delete = CT.Button(self.ctx, TX.tr("Delete…"), kind="danger", key=False, on_click=self.delete_chosen)
        row.addWidget(self.delete)
        lay.addLayout(row)
        self.state = {"moves": [], "left": []}
        self.timer = QtCore.QTimer(self, interval=1000)
        self.timer.timeout.connect(self.look)

    def showEvent(self, e):
        super().showEvent(e)
        self.look()
        self.timer.start()

    def hideEvent(self, e):
        super().hideEvent(e)
        if not any(m["state"] == "copying" for m in self.state["moves"]):
            self.timer.stop()

    def look(self):
        try:
            self.state = self.tool.engine.moves()
        except Exception as ex:  # noqa: BLE001
            self.tool.say(TX.tr("Couldn't read the moves: {problem}", problem=ex))
            return
        keep = self.chosen()
        self.list.clear()
        for m in self.state["moves"]:
            pct = 100 * m["bytes_done"] // max(1, m["bytes"])
            it = QtWidgets.QTreeWidgetItem([os.path.basename(m["from"].rstrip("/\\")), m["to"], m["state"] + (f": {m['note']}" if m["note"] else ""),
                                           f"{pct}% · {m['files_done']:,} of {m['files']:,} files · {D.size_text(m['bytes_done'])}", m["by"]])
            it.setData(0, QtCore.Qt.ItemDataRole.UserRole, m["job"])
            self.list.addTopLevelItem(it)
            if keep is not None and keep["job"] == m["job"]:
                self.list.setCurrentItem(it)
        self.left_list.clear()
        for x in self.state["left"]:
            it = QtWidgets.QTreeWidgetItem([x["path"], str(x["to"]), str(x["at"]), str(x["by"]), D.size_text(x["bytes"])])
            self.left_list.addTopLevelItem(it)
        for lst in (self.list, self.left_list):
            for c in range(lst.columnCount()):
                lst.resizeColumnToContents(c)
        self.show_buttons()
        if not any(m["state"] == "copying" for m in self.state["moves"]) and not self.isVisible():
            self.timer.stop()

    def chosen(self):
        it = self.list.currentItem()
        job = it.data(0, QtCore.Qt.ItemDataRole.UserRole) if it is not None else None
        return next((m for m in self.state["moves"] if m["job"] == job), None)

    def chosen_left(self):
        it = self.left_list.currentItem()
        return next((x for x in self.state["left"] if it is not None and x["path"] == it.text(0)), None)

    def show_buttons(self):
        m = self.chosen()
        self.stop.setEnabled(m is not None and m["state"] == "copying")
        self.again.setEnabled(m is not None and m["state"] in ("stopped", "failed"))
        self.delete.setEnabled(self.chosen_left() is not None)

    def stop_chosen(self):
        m = self.chosen()
        if m is not None:
            self.tool.engine.stop_move(m["job"])
            self.look()

    def carry_on(self):
        m = self.chosen()
        if m is None:
            return
        loc = D.location_of(self.tool.engine, m["to"])
        try:
            self.tool.engine.move_library_part(m["part"], loc)
        except Exception as ex:  # noqa: BLE001
            QtWidgets.QMessageBox.warning(self, TITLE, str(ex))
        self.timer.start()
        self.look()

    def delete_chosen(self):
        x = self.chosen_left()
        if x is None:
            return
        dlg = DeleteLeftDialog(self.tool, x)
        if dlg.exec() and dlg.result_value:
            r = dlg.result_value
            if r.get("commands"):
                QtWidgets.QMessageBox.information(self, TITLE, f"{r['note']}\n\n" + "\n".join(r["commands"]))
            self.look()

    def watch(self):
        """A move started: followed here."""
        self.timer.start()
        self.look()
