"""editbrain-media-tool (docs/media-tool.md): seeing and moving
media without editbrain open, and the library worker's jobs as its Work tab.

    PYTHONPATH=python:python/editbrain_api .venv/bin/python -m editbrain_media_tool [--work]

or scripts/editbrain-media-tool. Its own engine, library-only (no graphics card), on its
own socket. It runs beside editbrain; only the Work tab's jobs step aside for it."""

import os
import socket
import sys
import time
import types

from PySide6 import QtCore, QtGui, QtWidgets

from editbrain_library_worker import __main__ as LW
from editbrain_library_worker import work as W
from editbrain import text as TX
from editbrain_shell import controls as CT
from editbrain_shell.theme import Theme

from . import drives as D
from . import libraries as LB
from . import moves as MV
from . import storage as ST

TITLE = "editbrain-media-tool"


def own_socket():
    from editbrain import runtime
    return os.path.join(runtime.runtime_dir(), "editbrain", "media-tool.sock")


class DrivesTab(QtWidgets.QWidget):
    """Which drives this job may use: a row a drive, Off, Look only or Can write."""

    def __init__(self, tool):
        super().__init__()
        self.tool, self.ctx = tool, tool.ctx
        t = self.ctx.theme
        sp = int(t.size("space_3"))
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(sp * 2, sp * 2, sp * 2, sp * 2)
        lay.setSpacing(sp)
        head = QtWidgets.QLabel(TX.tr("Which drives may this job use?"))
        head.setFont(t.font("heading"))
        lay.addWidget(head)
        lay.addWidget(CT.dim(QtWidgets.QLabel(TX.tr("Nothing is read from a drive that is off, and nothing is written to a drive "
                                              "that isn't set to Can write. New drives start off."))))
        self.rows_box = QtWidgets.QWidget()
        self.grid = QtWidgets.QGridLayout(self.rows_box)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setHorizontalSpacing(sp * 2)
        self.grid.setVerticalSpacing(int(t.size("space_2")))
        self.grid.setColumnStretch(1, 1)
        lay.addWidget(self.rows_box)
        row = QtWidgets.QHBoxLayout()
        row.addWidget(CT.Button(self.ctx, TX.tr("Add a drive…"), key=False, on_click=self.add_drive))
        row.addStretch(1)
        self.same = CT.Button(self.ctx, TX.tr("Same as the last job"), key=False, on_click=self.same_as_last)
        row.addWidget(self.same)
        self.use = CT.Button(self.ctx, TX.tr("Use these drives"), kind="primary", key=False, on_click=self.use_these)
        row.addWidget(self.use)
        lay.addLayout(row)
        lay.addStretch(1)
        lay.addWidget(CT.Banner(self.ctx, TX.tr("Checked by every command."), TX.tr("These choices stay along the top while the job runs: "
                                "a move that would write to a drive not set to Can write is refused before it starts, naming the drive.")))
        self.segs = {}
        self.fill()

    def fill(self):
        while self.grid.count():
            w = self.grid.takeAt(0).widget()
            if w is not None:
                w.deleteLater()
        self.segs = {}
        for c, text in enumerate((TX.tr("DRIVE"), TX.tr("WHERE ON THIS MACHINE"), TX.tr("FREE"), TX.tr("FOR THIS JOB"))):
            self.grid.addWidget(CT.heading(QtWidgets.QLabel(text), self.ctx.theme), 0, c)
        self.list = D.drives(self.tool.engine)
        for r, d in enumerate(self.list, 1):
            name = QtWidgets.QLabel(d["name"])
            sub = TX.trn("{n} library part", "{n} library parts", d["parts"]) if d["online"] else TX.tr("not there now")
            box = QtWidgets.QVBoxLayout()
            box.setSpacing(0)
            box.addWidget(name)
            box.addWidget(CT.dim(QtWidgets.QLabel(sub)))
            holder = QtWidgets.QWidget()
            holder.setLayout(box)
            self.grid.addWidget(holder, r, 0)
            self.grid.addWidget(CT.dim(QtWidgets.QLabel(d["path"])), r, 1)
            self.grid.addWidget(QtWidgets.QLabel(f"{D.size_text(d['free'])} of {D.size_text(d['total'])}" if d["total"] else "—"), r, 2)
            seg = CT.Segmented(self.ctx, [(mode, TX.tr(label)) for mode, label in D.MODES], self.tool.job.mode(d["name"]), on_change=lambda m, n=d["name"]: self.picked(n, m))
            if not d["online"]:
                for k in (D.LOOK, D.WRITE):
                    seg.buttons[k].setEnabled(False)
                seg.setToolTip(TX.tr("Not there now: plug it in or mount it, then look again"))
            elif not d["writable"]:
                seg.buttons[D.WRITE].setEnabled(False)
                seg.buttons[D.WRITE].setToolTip(TX.tr("This machine can't write there (mounted read-only, or no permission)"))
            self.segs[d["name"]] = seg
            self.grid.addWidget(seg, r, 3)
        if not self.list:
            self.grid.addWidget(CT.dim(QtWidgets.QLabel(TX.tr("No media locations on this machine yet: Add a drive…"))), 1, 0, 1, 4)
        last = D.last_job()
        self.same.setEnabled(bool(last) and last != self.tool.job.choices)

    def picked(self, name, mode):
        self.tool.job.choices[name] = mode
        self.now_in_use()
        self.tool.job_changed()
        self.same.setEnabled(bool(D.last_job()) and D.last_job() != self.tool.job.choices)

    def set_choices(self, choices):
        """Every drive as `choices` has it (one this machine can't write to: Look only)."""
        by = {d["name"]: d for d in self.list}
        self.tool.job.choices = {}
        for name, mode in choices.items():
            d = by.get(name)
            if d is None or not d["online"]:
                continue
            if mode == D.WRITE and not d["writable"]:
                mode = D.LOOK
            self.tool.job.choices[name] = mode
        for name, seg in self.segs.items():
            seg.set_value(self.tool.job.mode(name))
        self.now_in_use()
        self.tool.job_changed()

    def now_in_use(self):
        """The drives changed once they are in use (Use these drives pressed): the engine
        told at once, so it never works by choices the window no longer shows."""
        if not self.tool.job.started:
            return
        try:
            self.tool.engine.set_drive_access(self.tool.job.choices)
            D.keep_job(self.tool.job.choices)
        except Exception as ex:  # noqa: BLE001
            QtWidgets.QMessageBox.warning(self, TITLE, TX.tr("The engine still has the drives as they were: {problem}", problem=ex))

    def same_as_last(self):
        self.set_choices(D.last_job())
        self.same.setEnabled(False)

    def use_these(self):
        try:  # the engine checks them in every command from now on
            self.tool.engine.set_drive_access(self.tool.job.choices)
        except Exception as ex:  # noqa: BLE001
            QtWidgets.QMessageBox.warning(self, TITLE, str(ex))
            return
        D.keep_job(self.tool.job.choices)
        self.tool.job.started = True
        self.tool.job_changed()
        self.same.setEnabled(False)

    def add_drive(self):
        path = QtWidgets.QFileDialog.getExistingDirectory(self, TX.tr("A drive or folder media is kept in"))
        if not path:
            return
        name, ok = QtWidgets.QInputDialog.getText(self, TX.tr("Add a drive"), TX.tr("Its name (as this machine's media locations name it):"),
                                                  text=os.path.basename(path.rstrip("/\\")) or path)
        if not ok or not name.strip():
            return
        try:
            self.tool.engine.set_media_location(name.strip(), path)
        except Exception as ex:  # noqa: BLE001
            QtWidgets.QMessageBox.warning(self, TITLE, str(ex))
            return
        self.fill()


class Tool(QtWidgets.QWidget):
    """The window: the job's drives along the top, then the tabs."""

    def __init__(self, engine, private=None, open_work=False):
        super().__init__()
        self.engine, self.private = engine, private
        self.theme = Theme()
        self.ctx = types.SimpleNamespace(theme=self.theme)
        self.job = D.Job()
        self.kept_ranges = []  # ranges marked in the viewer to keep: [{"key", "name", "in", "out", "rate"}]
        self.setWindowTitle(TITLE)
        self.setWindowIcon(QtGui.QIcon.fromTheme("drive-harddisk"))
        lay = QtWidgets.QVBoxLayout(self)
        sp = int(self.theme.size("space_2"))
        lay.setContentsMargins(sp, sp, sp, sp)
        top = QtWidgets.QHBoxLayout()
        top.addWidget(CT.strong(QtWidgets.QLabel(TITLE)))
        top.addWidget(CT.dim(QtWidgets.QLabel(TX.tr("· this machine: {name}", name=socket.gethostname()))))
        top.addStretch(1)
        self.strip = CT.dim(QtWidgets.QLabel())  # the job's drives, always in sight
        top.addWidget(self.strip)
        lay.addLayout(top)
        self.tabs = QtWidgets.QTabWidget()
        self.tabs.setDocumentMode(True)
        lay.addWidget(self.tabs, 1)
        self.drives = DrivesTab(self)
        self.tabs.addTab(self.drives, TX.tr("Drives"))
        self.libraries = LB.LibrariesTab(self)
        self.tabs.addTab(self.libraries, TX.tr("Libraries"))
        self.storage = ST.StorageTab(self)
        self.tabs.addTab(self.storage, TX.tr("Storage"))
        self.moves = MV.MovesTab(self)
        self.tabs.addTab(self.moves, TX.tr("Moves"))
        self.work = LW.Window(engine, embedded=True)
        self.tabs.addTab(self.work, TX.tr("Work"))
        self.tabs.currentChanged.connect(self.tab_shown)
        if open_work:
            self.tabs.setCurrentWidget(self.work)
        self.tray = None
        if QtWidgets.QSystemTrayIcon.isSystemTrayAvailable():
            self.tray = QtWidgets.QSystemTrayIcon(self.windowIcon(), self)
            self.tray.activated.connect(lambda *_: self.bring_back())
            m = QtWidgets.QMenu(self)
            m.addAction(TX.tr("Show"), self.bring_back)
            m.addAction(TX.tr("Quit"), self.close)
            self.tray.setContextMenu(m)
        self.work.host = self
        # Nothing may be written or read by a command till the job's drives are in use.
        try:
            engine.set_drive_access({})
        except Exception as ex:  # noqa: BLE001
            print(f"setting no drives yet: {ex}")
        self.parts_now = None  # GetLibraries' parts, for the Work tab's libraries
        self.job_changed()
        self.resize(1100, 720)

    def say(self, text):
        self.strip.setToolTip(text)
        print(text, flush=True)

    def tab_shown(self, _i):
        if self.tabs.currentWidget() is self.libraries and self.libraries.parts is None:
            self.libraries.reload()
        if self.tabs.currentWidget() is self.storage and self.storage.result is None:
            self.storage.measure()

    def job_changed(self):
        j = self.job
        parts = []
        for mode, label in ((D.WRITE, TX.tr("Can write")), (D.LOOK, TX.tr("Look only"))):
            names = j.named(mode)
            if names:
                parts.append(f"{label}: {', '.join(names)}")
        text = " · ".join(parts) if parts else TX.tr("No drives chosen for this job yet")
        if parts and not j.started:
            text += "  " + TX.tr("(not in use till Use these drives)")
        self.strip.setText(text)
        # The Work tab writes into its library: offered only those whose parts are all on
        # drives the job may write to (and only once the drives are in use).
        if self.parts_now is None:
            try:
                self.parts_now = self.engine.libraries()
            except Exception:  # noqa: BLE001
                self.parts_now = []
        ok = {}
        for p in self.parts_now:
            whole = p.get("library") or p["id"]
            ok[whole] = ok.get(whole, True) and j.started and j.may_write(p.get("location") or "")
        self.work.offer({k for k, v in ok.items() if v})
        if getattr(self, "libraries", None) is not None:
            self.libraries.job_changed()
        if getattr(self, "storage", None) is not None:
            self.storage.job_changed()

    # The tray: the Work tab's jobs carry on there.

    def changeEvent(self, e):
        super().changeEvent(e)
        if e.type() == QtCore.QEvent.Type.WindowStateChange and self.isMinimized() and self.tray is not None and self.work.running():
            QtCore.QTimer.singleShot(0, self.to_tray)

    def to_tray(self):
        self.tray.show()
        self.hide()

    def bring_back(self):
        self.showNormal()
        self.raise_()
        self.activateWindow()
        if self.tray is not None:
            self.tray.hide()

    def still_doing(self):
        """What this tool's engine is in the middle of that closing would cut short, in
        words ("" if nothing): a part being moved, files being taken in (Keep footage's
        pieces among them: their cuts are relinked only once they are in)."""
        said = []
        try:
            moving = [m for m in self.engine.moves().get("moves", []) if m.get("state") == "copying"]
            if moving:
                said.append(TX.trn("{n} library part is being moved (stopped, a move carries on when it is moved there again)",
                                   "{n} library parts are being moved (stopped, a move carries on when it is moved there again)", len(moving)))
            taking = [j for j in self.engine.status().ingest if j.state in ("queued", "running")]
            if taking:
                said.append(TX.trn("{n} file is being taken in (pieces kept by Keep footage would be left without their cuts relinked to them)",
                                   "{n} files are being taken in (pieces kept by Keep footage would be left without their cuts relinked to them)", len(taking)))
        except Exception as ex:  # noqa: BLE001  (an engine gone already has nothing to cut short)
            print(f"asking what is still going: {ex}")
        return "; ".join(said)[:1].upper() + "; ".join(said)[1:] + "." if said else ""

    def closeEvent(self, e):
        if self.work.running():
            box = QtWidgets.QMessageBox(QtWidgets.QMessageBox.Icon.Question, TITLE,
                                        TX.tr("The Work tab is still working. Stop it, or keep it going in the tray?"), parent=self)
            stop = box.addButton(TX.tr("Stop"), QtWidgets.QMessageBox.ButtonRole.DestructiveRole)
            keep = box.addButton(TX.tr("Keep going in the tray"), QtWidgets.QMessageBox.ButtonRole.AcceptRole) if self.tray is not None else None
            box.addButton(QtWidgets.QMessageBox.StandardButton.Cancel)
            box.exec()
            if keep is not None and box.clickedButton() is keep:
                e.ignore()
                self.to_tray()
                return
            if box.clickedButton() is not stop:
                e.ignore()
                return
            self.work.runner.stop()
            t0 = time.time()
            while not self.work.runner.finished and time.time() - t0 < 600:
                QtWidgets.QApplication.processEvents()
                time.sleep(0.05)
        doing = self.still_doing()
        if doing:
            box = QtWidgets.QMessageBox(QtWidgets.QMessageBox.Icon.Warning, TITLE,
                                        doing + "\n\n" + TX.tr("Closing stops this now. Wait for it to finish, or close anyway?"), parent=self)
            anyway = box.addButton(TX.tr("Close anyway"), QtWidgets.QMessageBox.ButtonRole.DestructiveRole)
            wait = box.addButton(TX.tr("Wait"), QtWidgets.QMessageBox.ButtonRole.RejectRole)
            box.setDefaultButton(wait)
            box.setEscapeButton(wait)
            box.exec()
            if box.clickedButton() is not anyway:
                e.ignore()
                return
        e.accept()
        self.libraries.viewer.stop_engine()
        if self.tray is not None:
            self.tray.hide()
        QtWidgets.QApplication.quit()


def main():
    from editbrain import runtime as _rt
    _rt.plain_output(utf8=True)
    app = QtWidgets.QApplication(sys.argv)
    app.setApplicationName(TITLE)
    app.setQuitOnLastWindowClosed(False)  # in the tray, the Work tab carries on
    Theme().apply(app)
    private = W.PrivateEngine(own_socket(), name=TITLE)
    try:
        engine = private.start()
    except Exception as ex:  # noqa: BLE001
        QtWidgets.QMessageBox.critical(None, TITLE, str(ex))
        return 1
    try:  # the language (docs/text.md), before its window is made
        why = TX.set_language(engine.preferences("language").get("language"))
        if why:
            print(f"{why}; in English", flush=True)
    except Exception:  # noqa: BLE001
        pass
    try:
        w = Tool(engine, private, open_work="--work" in sys.argv[1:])
        w.show()
        return app.exec()
    finally:
        try:
            engine.close()
        except Exception:  # noqa: BLE001
            pass
        private.stop()


if __name__ == "__main__":
    sys.exit(main())
