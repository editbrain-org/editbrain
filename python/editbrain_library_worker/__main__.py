"""The library worker, a small application that does a library's work
overnight without editbrain running: pick a library, tick
what to do, Start. A plain window that minimizes into the tray.

    PYTHONPATH=python:python/editbrain_api .venv/bin/python -m editbrain_library_worker

or scripts/editbrain-library-worker. The plan, with what was measured:
docs/media-tool.md, The Work tab."""

import os
import sys
import time

from PySide6 import QtCore, QtGui, QtWidgets

from editbrain import text as TX
from . import awake
from . import work as W

COUNTDOWN = 60  # seconds to cancel the shut-down once everything ticked is done


def spoken(secs):
    secs = int(secs)
    if secs >= 3600:
        return f"{secs // 3600} h {secs // 60 % 60} min"
    if secs >= 60:
        return f"{secs // 60} min"
    return f"{secs} s"


def shut_down():
    """The machine shut down, as its own menu would."""
    if sys.platform == "darwin":
        # (The Apple menu's Shut Down, asked of System Events.)
        cmd = ["/usr/bin/osascript", "-e", 'tell application "System Events" to shut down']  # not text
    else:
        cmd = ["shutdown", "/s", "/t", "0"] if os.name == "nt" else ["systemctl", "poweroff"]
    import subprocess
    subprocess.Popen(cmd)


class Window(QtWidgets.QWidget):
    changed = QtCore.Signal()  # from the runner's thread: the window brought up to date on its own

    def __init__(self, engine, private=None, embedded=False):
        """`embedded`: the Work tab of editbrain-media-tool (docs/media-tool.md), which
        has the tray and stays open beside editbrain: only the jobs step aside."""
        super().__init__()
        self.engine, self.private, self.embedded = engine, private, embedded
        self.host = None  # the media tool's window, embedded
        self.runner = None
        self.awake = awake.Activity("library work")  # not text: held while work runs (macOS: never napped meanwhile)
        self.editor_open = W.editbrain_open()  # asked every 2 s (watch_editbrain), not at each update
        self.left, self.made = {}, {}
        self.setWindowTitle(TX.tr("Library worker"))
        self.setWindowIcon(QtGui.QIcon.fromTheme("video-x-generic"))
        lay = QtWidgets.QVBoxLayout(self)
        row = QtWidgets.QHBoxLayout()
        row.addWidget(QtWidgets.QLabel(TX.tr("Library")))
        self.library = QtWidgets.QComboBox()
        self.library.setSizeAdjustPolicy(QtWidgets.QComboBox.SizeAdjustPolicy.AdjustToContents)
        row.addWidget(self.library, 1)
        lay.addLayout(row)
        grid = QtWidgets.QGridLayout()
        self.ticks, self.counts = {}, {}
        for i, s in enumerate(W.STAGES):
            self.ticks[s] = QtWidgets.QCheckBox(TX.tr(W.NAMES[s]))
            self.ticks[s].setChecked(s == "faces")
            self.counts[s] = QtWidgets.QLabel("")
            self.counts[s].setEnabled(False)  # dimmed: it says, it isn't a control
            grid.addWidget(self.ticks[s], i, 0)
            grid.addWidget(self.counts[s], i, 1)
        grid.setColumnStretch(1, 1)
        lay.addLayout(grid)
        self.shutdown = QtWidgets.QCheckBox(TX.tr("Shut down the computer when done"))
        # Only a click ticks it: once Start grayed out, focus fell on it and a stray Space
        # ticked it, and the machine shut down unasked.
        self.shutdown.setFocusPolicy(QtCore.Qt.FocusPolicy.ClickFocus)
        self.shutdown.toggled.connect(lambda on: W.log(f"Shut down when done {'ticked' if on else 'unticked'}"))
        lay.addWidget(self.shutdown)
        row = QtWidgets.QHBoxLayout()
        row.addWidget(QtWidgets.QLabel(TX.tr("Faces: files at once")))
        self.workers = QtWidgets.QSpinBox()
        self.workers.setRange(1, 16)
        self.workers.setValue(engine.status().faces.workers)  # the engine's own count for this machine
        self.workers.setToolTip(TX.tr("Each keeps about 12 of the processor's cores busy; more than 6 were no faster on a NAS"))
        row.addWidget(self.workers)
        row.addStretch(1)
        lay.addLayout(row)
        self.bar = QtWidgets.QProgressBar()
        self.bar.setTextVisible(False)
        lay.addWidget(self.bar)
        self.line = QtWidgets.QLabel(TX.tr("Choose a library"))
        lay.addWidget(self.line)
        self.now = QtWidgets.QLabel("")
        self.now.setEnabled(False)
        self.now.setSizePolicy(QtWidgets.QSizePolicy.Policy.Ignored, QtWidgets.QSizePolicy.Policy.Preferred)
        lay.addWidget(self.now)
        self.failures = QtWidgets.QLabel("")
        self.failures.setWordWrap(True)
        lay.addWidget(self.failures)
        row = QtWidgets.QHBoxLayout()
        row.addStretch(1)
        self.pause_button = QtWidgets.QPushButton(TX.tr("Pause"))
        self.stop_button = QtWidgets.QPushButton(TX.tr("Stop"))
        self.start_button = QtWidgets.QPushButton(TX.tr("Start"))
        self.start_button.setDefault(True)
        for b in (self.pause_button, self.stop_button, self.start_button):
            row.addWidget(b)
        lay.addLayout(row)
        self.pause_button.clicked.connect(self.pause)
        self.stop_button.clicked.connect(self.stop)
        self.start_button.clicked.connect(self.start)
        self.library.currentIndexChanged.connect(self.count)
        for t in self.ticks.values():
            t.toggled.connect(self.show_state)
        self.changed.connect(self.show_state)
        self.tray = None
        if not embedded and QtWidgets.QSystemTrayIcon.isSystemTrayAvailable():
            self.tray = QtWidgets.QSystemTrayIcon(self.windowIcon(), self)
            self.tray.activated.connect(lambda *_: self.bring_back())
            m = QtWidgets.QMenu(self)
            m.addAction(TX.tr("Show"), self.bring_back)
            m.addAction(TX.tr("Quit"), self.close)
            self.tray.setContextMenu(m)
        self.countdown = None
        self.stepping_aside = False
        self.watch = QtCore.QTimer(self, interval=2000)  # editbrain started: step aside
        self.watch.timeout.connect(self.watch_editbrain)
        self.watch.start()
        self.libs = W.libraries(engine)
        self.allowed = None  # embedded: the libraries the tool's drives let it write into
        self.offer(None)

    def offer(self, allowed):
        """The libraries to choose from: every one, or (embedded in the media tool) only
        those whose parts are on drives the job may write to."""
        if self.running():
            return
        self.allowed = allowed
        keep = self.library.currentData()
        self.library.blockSignals(True)
        self.library.clear()
        for lib in self.libs:
            if allowed is None or lib["id"] in allowed:
                self.library.addItem(f"{lib['name']}  ({lib['media']:,} files)", lib["id"])
        i = self.library.findData(keep)
        self.library.setCurrentIndex(max(0, i) if self.library.count() else -1)
        self.library.blockSignals(False)
        if not self.library.count():
            self.left, self.made = {}, {}
            for s in W.STAGES:
                self.counts[s].setText("")
            self.show_state()
            self.line.setText(TX.tr("No library on drives this job may write to: choose them in the Drives tab, then Use these drives"))
            return
        self.count()
        self.show_state()

    def chosen(self):
        return next((l for l in self.libs if l["id"] == self.library.currentData()), None)

    def count(self):
        """What the chosen library has still to do."""
        lib = self.chosen()
        if lib is None:
            return
        self.line.setText(TX.tr("Counting what is done…"))
        QtWidgets.QApplication.processEvents()
        self.left, self.made = W.todo(self.engine, lib)
        self.line.setText("")  # counted: show_state says what next
        for s in W.STAGES:
            n, d = len(self.left[s]), self.made[s]
            extra = [TX.tr("sound files left out")] if s == "faces" else []
            self.counts[s].setText(" · ".join([TX.tr("{count} to do", count=f"{n:,}"), TX.tr("{count} done", count=f"{d:,}")] + extra) if n or d else TX.tr("nothing in this library"))
        self.show_state()

    def running(self):
        return self.runner is not None and not self.runner.finished

    def show_state(self):
        r = self.runner
        busy = self.running()
        # Focus moved to Pause before what has it grays out, so Qt never passes it on by itself.
        fw = QtWidgets.QApplication.focusWidget()
        if busy and (fw is self.start_button or fw is self.library or fw is self.workers or fw in self.ticks.values()):
            self.pause_button.setEnabled(True)
            self.pause_button.setFocus()
        self.library.setEnabled(not busy)
        for t in self.ticks.values():
            t.setEnabled(not busy)
        self.workers.setEnabled(not busy)
        self.start_button.setEnabled(not busy and any(t.isChecked() and self.left.get(s) for s, t in self.ticks.items()))
        handed = getattr(r, "handed", False)
        self.pause_button.setEnabled(busy and not handed)  # handed: editbrain holds it while it plays
        self.stop_button.setEnabled(busy)
        # The machine is never shut down from here while editbrain is open.
        open_now = handed or (self.embedded and self.editor_open)
        if open_now and self.shutdown.isChecked():
            self.shutdown.setChecked(False)
        self.shutdown.setEnabled(not open_now)
        self.shutdown.setText(TX.tr("Shut down the computer when done (only when editbrain is closed)") if open_now else TX.tr("Shut down the computer when done"))
        self.pause_button.setText(TX.tr("Carry on") if busy and r.paused else TX.tr("Pause"))
        if r is None:
            if not self.line.text().startswith(TX.tr("Counting what is done…")):
                self.line.setText(TX.tr("Tick what to do, then Start: editbrain is open, so it does the work, in the background") if open_now else TX.tr("Tick what to do, then Start"))
            return
        stage = TX.tr(W.NAMES[r.stage]) if r.stage in W.NAMES else ""
        self.bar.setMaximum(max(1, r.total))
        self.bar.setValue(r.done)
        left = r.seconds_left()
        if busy and handed:
            text = " · ".join([TX.tr("Handed to editbrain: {done} of {total} done", done=f"{r.done:,}", total=f"{r.total:,}")] + ([TX.tr("stopping")] if r.stopping else [])
                              + [TX.tr("it waits while you play; its jobs pop-up shows it too")])
            self.now.setText(" · ".join(r.now))
        elif busy:
            k = r.stages.index(r.stage) + 1 if r.stage in r.stages else 1
            text = " · ".join([TX.tr("{stage} ({step} of {steps}): {done} of {total}", stage=stage, step=k, steps=len(r.stages), done=f"{r.done:,}", total=f"{r.total:,}")]
                              + ([TX.tr("paused")] if r.paused else []) + ([TX.tr("stopping once these are done")] if r.stopping else [])
                              + ([TX.tr("{time} left", time=spoken(left))] if left and not r.paused else []))
            self.now.setText(TX.tr("Now: {files}", files=", ".join(r.now)) if r.now else "")
        else:
            text = TX.tr("Stopped: {error}", error=r.error) if r.error else (TX.tr("Stopped") if r.stopping else (TX.tr("Done in editbrain") if handed else TX.tr("Done")))
            self.now.setText(TX.tr("The log: {path}", path=W.log_path()))
        self.line.setText(text)
        if r.failed:
            last = r.failed[-1]
            self.failures.setText(TX.tr("{count} couldn't be done (the log has each); the last: {file}: {why}", count=len(r.failed), file=last[1], why=last[2]))
        if self.tray is not None:
            self.tray.setToolTip(TX.tr("Library worker: {text_}", text_=text))
        if r.finished and not getattr(r, "ended", False):
            r.ended = True
            self.awake.end()
            if self.stepping_aside:
                if self.embedded:  # the tool stays open; only the jobs stopped
                    self.stepping_aside = False
                    self.line.setText(TX.tr("Stopped: editbrain started. Start again to hand the rest to it"))
                    return
                self.quit_app()
                return
            self.count()
            if self.shutdown.isChecked() and not r.stopping and not r.error:
                self.ask_to_shut_down()

    def watch_editbrain(self):
        """Editbrain started while the worker is open: the files being worked on finished,
        then the worker stops and quits."""
        was, self.editor_open = self.editor_open, W.editbrain_open()
        if self.embedded and not self.running() and was != self.editor_open:
            self.show_state()  # editbrain opened or closed: what Start does, and Shut down, follow
        if self.stepping_aside or not self.editor_open:
            return
        if self.embedded and not self.running():
            return  # nothing to step aside from: Start hands work to editbrain now
        if getattr(self.runner, "handed", False) and self.running():
            return  # it is editbrain's work already
        self.stepping_aside = True
        W.log("editbrain started: stepping aside")
        if self.running():
            self.runner.stop()
            if self.tray is not None and self.tray.isVisible():
                self.tray.showMessage(TX.tr("Library worker"), TX.tr("Editbrain started: finishing the files being worked on, then closing"))
            self.line.setText(TX.tr("Editbrain started: finishing the files being worked on, then the jobs stop") if self.embedded else
                              TX.tr("Editbrain started: finishing the files being worked on, then closing"))
        else:
            self.quit_app()

    def quit_app(self):
        self.awake.end()
        if self.tray is not None:
            self.tray.hide()
        QtWidgets.QApplication.quit()

    def start(self):
        lib = self.chosen()
        stages = [s for s, t in self.ticks.items() if t.isChecked() and self.left.get(s)]
        if lib is None or not stages:
            return
        self.failures.setText("")
        self.editor_open = W.editbrain_open()
        if self.editor_open:
            # Editbrain does the same work itself, in the background while it edits: the
            # work is handed to its engine rather than refused (two engines never do one
            # library's heavy work at once).
            self.runner = W.Handover({s: self.left[s] for s in stages}, stages, on_change=self.changed.emit)
            self.awake.begin()
            self.runner.start()
            self.show_state()
            return
        self.runner = W.Runner(self.engine.path, lib, stages, self.workers.value(), on_change=self.changed.emit)
        self.awake.begin()
        self.runner.start()
        self.show_state()

    def pause(self):
        if self.runner is not None:
            self.runner.paused = not self.runner.paused
            self.show_state()

    def stop(self):
        if self.runner is not None:
            self.runner.stop()
            self.show_state()

    def ask_to_shut_down(self):
        """Everything ticked done: a minute's countdown, Cancel to stay on."""
        (self.host or self).bring_back()
        box = QtWidgets.QMessageBox(QtWidgets.QMessageBox.Icon.Warning, TX.tr("Library worker"), "", QtWidgets.QMessageBox.StandardButton.Cancel, self)
        left = [COUNTDOWN]

        def tick():
            box.setText(TX.tr("Everything ticked is done. The computer shuts down in {seconds} s.", seconds=left[0]))
            if left[0] <= 0:
                timer.stop()
                box.done(0)
                W.log("shutting the computer down: Shut down when done was ticked")
                shut_down()
            left[0] -= 1
        timer = QtCore.QTimer(box, interval=1000)
        timer.timeout.connect(tick)
        tick()
        timer.start()
        self.countdown = box
        if box.exec() == QtWidgets.QMessageBox.StandardButton.Cancel:
            timer.stop()
            self.line.setText(TX.tr("Done: shutting down canceled"))

    # The tray.

    def changeEvent(self, e):
        super().changeEvent(e)
        if e.type() == QtCore.QEvent.Type.WindowStateChange and self.isMinimized() and self.tray is not None:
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

    def closeEvent(self, e):
        if self.running():
            box = QtWidgets.QMessageBox(QtWidgets.QMessageBox.Icon.Question, TX.tr("Library worker"),
                                        TX.tr("It is still working. Stop it, or keep it going in the tray?"), parent=self)
            stop = box.addButton(TX.tr("Stop"), QtWidgets.QMessageBox.ButtonRole.DestructiveRole)
            keep = box.addButton(TX.tr("Keep going in the tray"), QtWidgets.QMessageBox.ButtonRole.AcceptRole) if self.tray is not None else None
            box.addButton(QtWidgets.QMessageBox.StandardButton.Cancel)
            box.exec()
            if box.clickedButton() is keep:
                e.ignore()
                self.to_tray()
                return
            if box.clickedButton() is not stop:
                e.ignore()
                return
            self.runner.stop()
            t0 = time.time()
            self.line.setText(TX.tr("Stopping once the files being worked on are done…"))
            while not self.runner.finished and time.time() - t0 < 600:
                QtWidgets.QApplication.processEvents()
                time.sleep(0.05)
        e.accept()
        QtWidgets.QApplication.quit()


def main():
    from editbrain import runtime as _rt
    _rt.plain_output(utf8=True)
    app = QtWidgets.QApplication(sys.argv)
    app.setApplicationName("editbrain library worker")  # not text
    app.setQuitOnLastWindowClosed(False)  # hidden in the tray, it carries on
    try:
        from editbrain_shell.__main__ import dark
        dark(app)
    except Exception:  # noqa: BLE001
        pass
    if W.editbrain_open():
        QtWidgets.QMessageBox.information(None, TX.tr("Library worker"), TX.tr(W.REFUSED))
        return 1
    private = W.PrivateEngine()
    try:
        engine = private.start()
    except Exception as ex:  # noqa: BLE001
        QtWidgets.QMessageBox.critical(None, TX.tr("Library worker"), str(ex))
        return 1
    try:  # the language (docs/text.md), before its window is made
        why = TX.set_language(engine.preferences("language").get("language"))
        if why:
            print(f"{why}; in English", flush=True)
    except Exception:  # noqa: BLE001
        pass
    try:
        w = Window(engine, private)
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
