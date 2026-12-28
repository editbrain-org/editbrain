"""The Sync panel (docs/sync-multicam-spec.md, "The Sync panel"): a shoot's clips put on one
clock in four steps, each one undo step, nothing written to any file.

1 Check the clips: the sync report (IngestCheck) lists what needs a person's eye, each
  with what to do. 2 Apply devices and roles: each clip a device, each device a role, as
  the report suggests. 3 Sync by sound: every source placed on the event clock (SolveSync).
  4 Make the group: the sources clustered into multicam groups (BuildGroups).

The table shows where each clip now starts on the clock, its drift, how sure the match is
and how it was placed. A clip chosen can be slipped by hand (every use of it follows) and
locked, so syncing again leaves it be. Opened from a bin's right-click (its chosen clips)
or the Window menu.

What it works on (all 7,067 clips of a feature project checked in one query had the
engine answering nothing else for six minutes): the clips chosen, which Use the chosen clips takes from the bins at any
time (clips chosen in a bin, or every clip of the bins chosen in the tree). With none
chosen it is every clip only in a small project (MANY or fewer); in a bigger one it lists
nothing and asks before a step takes them all. The check looks at a clip at a time, says
how far it is, and can be canceled; the engine answers others between clips.

The table is in take order (scene, setup, take, then the name: a take's cameras and its
sound one after another), not by where each starts; a column's header sorts by it.

Sync by waveform and group does the four steps in one, on the clips chosen in the table
(else all it works on): looked at, given devices and roles, lined up by their sound and
made into multicam groups, as one undo step."""

import threading

from PySide6 import QtCore, QtGui, QtWidgets

from editbrain import registry
from editbrain.client import Engine
from editbrain import text as TX
from editbrain_shell import multicam as MC
from editbrain_shell.overflow import FlowLayout

SEC = 705_600_000
AT_ONCE = 4  # clips looked at at a time
MANY = 200  # more clips than this are never taken without being chosen or asked for


class Row(QtWidgets.QTreeWidgetItem):
    """A clip's row: sorted by what each column means (take order, the clock), not its text."""

    def __lt__(self, other):
        col = self.treeWidget().sortColumn() if self.treeWidget() is not None else 0
        a, b = self.data(col, SORT), other.data(col, SORT)
        try:
            return a < b if a is not None and b is not None else self.text(col) < other.text(col)
        except TypeError:
            return self.text(col) < other.text(col)


SORT = QtCore.Qt.ItemDataRole.UserRole + 7
LEVELS = {"warning": (TX.tr_later("Warning"), "#f2b134", "#16181b"), "ask": (TX.tr_later("Ask"), "#c9b8ff", "#16181b"), "info": (TX.tr_later("Info"), "#3a3f46", "#e8e8e8")}


def clock(flicks, time_of_day=True):
    """Flicks on the event clock as h:mm:ss.mmm (time of day), else seconds."""
    if flicks is None:
        return "—"
    s = flicks / SEC
    if not time_of_day:
        return f"{s:.3f} s"
    neg = s < 0
    s = abs(s)
    h, rem = divmod(s, 3600)
    m, sec = divmod(rem, 60)
    return f"{'-' if neg else ''}{int(h):02d}:{int(m):02d}:{sec:06.3f}"


@registry.panel("sync", "Sync")
class Sync(registry.Panel):
    """A shoot's clips synced: check, apply devices and roles, sync by sound, group."""

    def build(self):
        self.clips = list(self.ctx.args.get("clips") or [])
        self.every = None  # with none chosen: every clip's id, once counted (count_every)
        self.counting = None  # the thread counting them
        self.report = None  # the last IngestCheck
        self.solved = {}  # clip id: its row of the last SolveSync
        self.solve_info = ""
        self.busy = None  # (what, thread, result box) while a step runs
        self.saying = ""  # what the step running is doing, for the status line
        root = self.root = QtWidgets.QWidget()
        outer = QtWidgets.QVBoxLayout(root)
        outer.setContentsMargins(8, 8, 8, 8)
        top = FlowLayout()  # wraps when the panel is narrow
        self.scope = QtWidgets.QLabel()
        self.scope.setWordWrap(True)  # onto more lines when narrow
        top.addWidget(self.scope, 1)
        self.steps = {}
        for key, text in (("check", TX.tr("1 · Check the clips")), ("apply", TX.tr("2 · Apply devices and roles")), ("solve", TX.tr("3 · Sync by sound")), ("group", TX.tr("4 · Make the group"))):
            b = QtWidgets.QPushButton(text)
            b.clicked.connect(lambda _=False, k=key: self.run_step(k))
            self.steps[key] = b
            top.addWidget(b)
        self.wave = QtWidgets.QPushButton(TX.tr("Sync by waveform and group"))
        self.wave.setToolTip(TX.tr("The four steps in one, on the clips chosen in the table (else all listed): looked at, given devices and roles, "
                             "lined up by their sound and made into multicam groups, one undo step"))
        self.wave.clicked.connect(lambda: self.run_step("wave"))
        self.steps["wave"] = self.wave
        top.addWidget(self.wave)
        self.take = QtWidgets.QPushButton(TX.tr("Use the chosen clips"))
        self.take.setToolTip(TX.tr("Work on the clips chosen in a bin, or every clip of the bins chosen in the Bins panel"))
        self.take.clicked.connect(self.take_chosen)
        top.addWidget(self.take)
        self.stop = QtWidgets.QPushButton(TX.tr("Cancel"))
        self.stop.setToolTip(TX.tr("Stop looking at the clips: nothing has changed"))
        self.stop.clicked.connect(self.cancel)
        self.stop.setEnabled(False)
        top.addWidget(self.stop)
        by_eye = QtWidgets.QPushButton(TX.tr("Sync mode…"))
        by_eye.setToolTip(TX.tr("Sync picture and sound by eye and ear, one clip after another"))
        by_eye.clicked.connect(lambda: self.ctx.run("sync.mode"))
        top.addWidget(by_eye)
        outer.addLayout(top)
        split = QtWidgets.QSplitter(QtCore.Qt.Orientation.Horizontal)
        left = QtWidgets.QWidget()
        ll = QtWidgets.QVBoxLayout(left)
        ll.setContentsMargins(0, 0, 0, 0)
        ll.addWidget(QtWidgets.QLabel("<b>" + TX.tr("What needs your eye") + "</b>"))
        self.items = QtWidgets.QTreeWidget()
        self.items.setHeaderLabels(["", TX.tr("What"), TX.tr("What to do")])
        self.items.setRootIsDecorated(False)
        self.items.setWordWrap(True)
        ll.addWidget(self.items, 1)
        split.addWidget(left)
        right = QtWidgets.QWidget()
        rl = QtWidgets.QVBoxLayout(right)
        rl.setContentsMargins(0, 0, 0, 0)
        self.heading = QtWidgets.QLabel("<b>On the clock</b>")
        rl.addWidget(self.heading)
        self.table = QtWidgets.QTreeWidget()
        self.table.setHeaderLabels([TX.tr("Clip"), TX.tr("Device"), TX.tr("Starts"), TX.tr("Drift"), TX.tr("Sure"), TX.tr("How")])
        self.table.setRootIsDecorated(False)
        self.table.setSortingEnabled(True)
        self.table.sortByColumn(0, QtCore.Qt.SortOrder.AscendingOrder)  # take order
        self.table.setSelectionMode(QtWidgets.QAbstractItemView.SelectionMode.ExtendedSelection)
        self.table.itemSelectionChanged.connect(self.enable)
        rl.addWidget(self.table, 1)
        row = FlowLayout()
        note = QtWidgets.QLabel(TX.tr("Choose a clip to slip it by hand and lock it; every use of it follows. Locked clips stay put when you sync again."))
        note.setWordWrap(True)
        row.addWidget(note, 1)
        self.slip = QtWidgets.QPushButton(TX.tr("Slip…"))
        self.lock = QtWidgets.QPushButton(TX.tr("Lock"))
        self.undo = QtWidgets.QPushButton(TX.tr("Undo the last step"))
        self.slip.clicked.connect(self.do_slip)
        self.lock.clicked.connect(self.do_lock)
        self.undo.clicked.connect(self.do_undo)
        for b in (self.slip, self.lock, self.undo):
            row.addWidget(b)
        rl.addLayout(row)
        split.addWidget(right)
        split.setSizes([380, 620])
        outer.addWidget(split, 1)
        self.status = QtWidgets.QLabel()
        self.status.setWordWrap(True)
        outer.addWidget(self.status)
        self.poll = QtCore.QTimer(interval=150)
        self.poll.timeout.connect(self.check_busy)
        QtCore.QTimer.singleShot(0, self.fill)
        return root

    # What it works on.
    def set_clips(self, clips):
        """Work on these clips (a bin's chosen); with none, every clip of a small project."""
        self.clips = list(clips or [])
        self.every = None
        self.report, self.solved, self.solve_info = None, {}, ""
        self.items.clear()
        self.fill()

    def take_chosen(self):
        """The clips chosen in the bins: those chosen in the bin last used, else every
        clip of the bins (and folders) chosen in the Bins panel."""
        clips = MC.chosen_in_bins(self.ctx._shell)
        if not clips:
            self.status.setText(TX.tr("Choose clips in a bin, or bins in the Bins panel, first."))
            return
        self.set_clips(clips)
        self.status.setText(TX.trn("Working on {n:,} chosen clip.", "Working on {n:,} chosen clips.", len(clips)))

    def count_every(self):
        """With none chosen: every clip's id, read once on a thread (a big project's
        clips are thousands of objects)."""
        if self.clips or self.every is not None or self.counting is not None:
            return
        e, box = self.ctx.engine, {}

        def work():
            try:
                w = Engine(e.path)
                box["ids"] = [c["id"] for c in w.sync_map(sources=True)["clips"]]
            except Exception:  # noqa: BLE001  (no project)
                box["ids"] = []
        t = threading.Thread(target=work, daemon=True)
        self.counting = (t, box)
        t.start()
        self.poll.start()

    def ids(self):
        """The clips a step takes: those chosen, else every clip."""
        return list(self.clips) if self.clips else list(self.every or [])

    def too_many(self):
        return not self.clips and self.every is not None and len(self.every) > MANY

    def scope_text(self, n):
        if self.clips:
            return TX.trn("{n:,} clip chosen · nothing is written to any file", "{n:,} clips chosen · nothing is written to any file", n)
        return TX.trn("{n:,} clip, every clip in the project · nothing is written to any file", "{n:,} clips, every clip in the project · nothing is written to any file", n)

    # The steps, each on a thread of its own (a solve takes seconds) with its own connection.
    def run_step(self, key):
        if self.busy is not None:
            return
        if not self.clips and self.every is None:
            self.count_every()
            self.status.setText(TX.tr("Counting the project's clips: try again in a moment."))
            return
        e = self.ctx.engine
        clips = self.ids()
        if key == "wave" and self.chosen():
            clips = self.chosen()  # the group chosen in the table
        if not clips:
            self.status.setText(TX.tr("No clips to work on: choose clips in a bin, then Use the chosen clips."))
            return
        if len(clips) > MANY and (not self.clips or key == "wave"):
            # Never the whole of a big project without a word (or a huge group in one go).
            count = f"{len(clips):,}"
            what = {"check": TX.tr("Check {count} clips?", count=count), "apply": TX.tr("Give devices and roles to {count} clips?", count=count), "solve": TX.tr("Sync by sound {count} clips?", count=count),
                    "group": TX.tr("Group {count} clips?", count=count), "wave": TX.tr("Sync by waveform and group {count} clips?", count=count)}[key]
            got = self.ctx.ask(what + "\n\n" + TX.tr("Each is looked at in turn (its file and its sound), which takes a while on this many. "
                                                     "To work on fewer, choose clips in a bin (or bins in the Bins panel) and press Use the chosen clips."),
                               {"all": TX.tr("All {count} clips", count=count)})
            if got != "all":
                return
        whole = list(self.clips) if key != "wave" or not self.chosen() else clips  # what the engine is asked for ([]: every clip)
        report = self.report if key == "apply" else None
        box = {"done": 0, "of": len(clips)}

        def looked():
            """Each clip looked at, a query a clip, AT_ONCE of them at a time each on its
            own connection (the engine reads a clip's file and sound on a thread of its
            own, keeps what it saw, and answers others meanwhile); False if canceled."""
            todo = list(clips)
            lock = threading.Lock()

            def one():
                try:
                    mine = Engine(e.path)
                except Exception:  # noqa: BLE001
                    return
                try:
                    while not box.get("cancel"):
                        with lock:
                            if not todo:
                                return
                            c = todo.pop(0)
                        try:
                            mine.ingest_check([c])
                        except Exception:  # noqa: BLE001  (one that can't be read is said in the report)
                            pass
                        with lock:
                            box["done"] += 1
                finally:
                    mine.close()
            ts = [threading.Thread(target=one, daemon=True) for _ in range(min(AT_ONCE, len(todo)))]
            for t in ts:
                t.start()
            for t in ts:
                t.join()
            return not box.get("cancel")

        def work():
            nonlocal w
            try:
                w = Engine(e.path)
                if key == "check":
                    if looked():
                        box["out"] = w.ingest_check(whole)
                elif key == "apply":
                    if report is not None or looked():
                        r = report or w.ingest_check(whole)
                        box["out"] = (r, w.apply_sync_report(r))
                elif key == "solve":
                    box["out"] = w.solve_sync(whole)
                elif key == "group":
                    box["out"] = w.build_groups(whole, name="")
                elif looked():
                    r = w.ingest_check(clips)
                    box["stage"] = TX.tr("Lining them up by their sound and making the groups…")
                    got = w.sync_and_group(clips, report=r)  # the engine's SyncAndGroup: one undo step
                    box["out"] = (r, got["solved"], got)
            except Exception as ex:  # noqa: BLE001  (said in the panel)
                box["error"] = str(ex)

        w = None
        t = threading.Thread(target=work, daemon=True)
        self.busy = (key, t, box)
        for b in self.steps.values():
            b.setEnabled(False)
        self.take.setEnabled(False)
        self.stop.setEnabled(key in ("check", "apply", "wave"))
        self.saying = {"check": TX.tr("Checking the clips"), "apply": TX.tr("Applying devices and roles"), "solve": TX.tr("Syncing by sound: this takes a few seconds…"),
                       "group": TX.tr("Making the groups…"), "wave": TX.tr("Looking at the clips")}[key]
        self.status.setText(self.saying)
        t.start()
        self.poll.start()

    def cancel(self):
        if self.busy is not None:
            self.busy[2]["cancel"] = True
            self.stop.setEnabled(False)

    def check_busy(self):
        if self.counting is not None and not self.counting[0].is_alive():
            self.every, self.counting = self.counting[1].get("ids") or [], None
            self.fill()
        if self.busy is None:
            if self.counting is None:
                self.poll.stop()
            return
        key, t, box = self.busy
        if t.is_alive():
            if box.get("stage"):
                self.status.setText(box["stage"])
            elif box["done"] < box["of"] and key in ("check", "apply", "wave"):
                self.status.setText(TX.tr("{doing}: {done} of {total}", doing=self.saying, done=f"{box['done']:,}", total=f"{box['of']:,}"))
            return
        self.busy = None
        if self.counting is None:
            self.poll.stop()
        for b in self.steps.values():
            b.setEnabled(True)
        self.take.setEnabled(True)
        self.stop.setEnabled(False)
        if "error" in box:
            self.status.setText(f"<span style='color:#ff9f6b'>{box['error']}</span>")
            what = {"check": TX.tr("Check"), "apply": TX.tr("Devices and roles"), "solve": TX.tr("Sync by sound"), "group": TX.tr("Make the group"), "wave": TX.tr("Sync by waveform and group")}[key]
            self.ctx.say(TX.tr("{what}: nothing done: {error}", what=what, error=box['error']))  # the status bar too: the panel may be behind another
            self.fill()
            return
        if "out" not in box:
            self.status.setText(TX.tr("Canceled after {done} of {total} clips. Nothing has changed.", done=f"{box['done']:,}", total=f"{box['of']:,}"))
            return
        out = box["out"]
        if key == "wave":
            self.report, solved, groups = out
            self.show_report()
            self.solved = {c["id"]: c for c in solved.get("clips") or []}
            placed = sum(1 for c in self.solved.values() if c.get("placed"))
            n = len(groups.get("groups") or [])
            self.solve_info = TX.tr("the clock is {clock} · {matches} matches", clock=solved.get('event_clock') if 'event_clock' in solved else TX.tr("the master"), matches=solved.get('matches', 0))
            left = len(self.solved) - placed
            self.status.setText(TX.trn("Synced by waveform: {placed} of {total} placed, {n} group made (one undo step).",
                                       "Synced by waveform: {placed} of {total} placed, {n} groups made (one undo step).", n, placed=placed, total=len(self.solved))
                                + (" " + TX.tr("{left} not placed: see How.", left=left) if left else ""))
            self.fill()
            return
        if key == "check":
            self.report = out
            self.show_report()
            self.status.setText(TX.tr("{clips} clips checked: {things} things to look at. Nothing has changed.", clips=len(out.get('clips') or []), things=len(out.get('items') or [])))
        elif key == "apply":
            self.report, made = out
            self.show_report()
            self.status.setText(TX.trn("Devices and roles applied: {n} device (one undo step).", "Devices and roles applied: {n} devices (one undo step).", len(made)))
        elif key == "solve":
            self.solved = {c["id"]: c for c in out.get("clips") or []}
            placed = sum(1 for c in self.solved.values() if c.get("placed"))
            self.solve_info = TX.tr("the clock is {clock} · {matches} matches", clock=out.get('event_clock') if 'event_clock' in out else TX.tr("the master"), matches=out.get('matches', 0))
            self.status.setText(TX.tr("Synced: {placed} of {total} placed (one undo step).", placed=placed, total=len(self.solved)))
        else:
            n = len(out.get("groups") or [])
            self.status.setText(TX.trn("{n} group made (one undo step): open a cut of one and Sequence ▸ Multicam ▸ Multicam grid.",
                                       "{n} groups made (one undo step): open a cut of one and Sequence ▸ Multicam ▸ Multicam grid.", n))
        self.fill()

    def show_report(self):
        self.items.clear()
        names = {c["id"]: c.get("name", "") for c in (self.report or {}).get("clips") or []}
        order = {"warning": 0, "ask": 1, "info": 2}
        for it in sorted((self.report or {}).get("items") or [], key=lambda i: order.get(i.get("severity"), 3)):
            level, bg, fg = LEVELS.get(it.get("severity"), LEVELS["info"])
            who = ", ".join(names.get(c, str(c)) for c in it.get("clips") or [])
            row = QtWidgets.QTreeWidgetItem([TX.tr(level), f"{(it.get('check', '')[:1].upper() + it.get('check', '')[1:]).replace('ltc', 'LTC')}: {who}", it.get("action", "")])
            row.setBackground(0, QtGui.QBrush(QtGui.QColor(bg)))
            row.setForeground(0, QtGui.QBrush(QtGui.QColor(fg)))
            row.setToolTip(1, it.get("detail", ""))
            row.setToolTip(2, it.get("detail", ""))
            self.items.addTopLevelItem(row)
        for c in range(3):
            self.items.resizeColumnToContents(c)
        if not (self.report or {}).get("items"):
            self.items.addTopLevelItem(QtWidgets.QTreeWidgetItem(["", TX.tr("Nothing needs a look."), ""]))

    def fill(self):
        """The table from the sync map: each clip's place on the clock, its device, and how
        it was placed (the last sync's reason for one it left)."""
        if not self.clips and self.every is None:
            self.count_every()
            self.scope.setText(TX.tr("<b>Sync</b> · counting the project's clips…"))
            return
        if self.too_many():
            # A big project with none chosen: nothing listed (thousands of rows, each a
            # clip nobody asked about), and a step asks before it takes them all.
            self.table.clear()
            self.scope.setText(TX.tr("<b>Sync</b> · no clips chosen ({count} in the project). Choose clips in a bin, or bins in the Bins panel, "
                                     "then <b>Use the chosen clips</b>.", count=f"{len(self.every):,}"))
            self.heading.setText(TX.tr("<b>On the clock</b>"))
            self.enable()
            return
        try:  # clips with no device or sync yet (before step 2) are listed too, as they are
            sm = self.ctx.engine.sync_map(self.clips, sources=True)
        except Exception as ex:  # noqa: BLE001  (no project)
            self.scope.setText(TX.tr("Sync · {problem}", problem=ex))
            return
        devs = {d["id"]: d.get("name", "") for d in sm.get("devices") or []}
        rows = [c for c in sm.get("clips") or []]
        self.scope.setText(TX.tr("<b>Sync</b> · {scope}", scope=self.scope_text(len(rows))))
        self.heading.setText(TX.tr("<b>On the clock</b>  {clock}", clock=self.solve_info))
        chosen = set(self.chosen())
        self.table.setSortingEnabled(False)  # filled, then sorted once
        self.table.clear()
        for c in rows:
            s = c.get("sync") or {}
            got = self.solved.get(c["id"], {})
            placed = bool(s)
            rate = s.get("rate", 1.0) or 1.0
            drift = "—" if not placed or abs(rate - 1) < 1e-7 else f"{(rate - 1) * 1e6:+.0f} ppm"
            sure = s.get("confidence")
            if c.get("role") == "self":
                how = TX.tr("self-synced: nothing to do")
            elif placed:
                how = TX.tr("{method} · locked", method=s.get("method", "")) if s.get("locked") else s.get("method", "")
                if got.get("timecode_differs_ms") and abs(got["timecode_differs_ms"]) > 1000:
                    how += " · " + TX.tr("{seconds} s from its timecode", seconds=f"{got['timecode_differs_ms'] / 1000:.0f}")
            else:
                how = TX.tr("not placed: {why}", why=got['why']) if got.get("why") else TX.tr("not placed")
            row = Row([c.get("name", ""), devs.get(c.get("device"), "—"), clock(s.get("offset")) if placed else "—", drift,
                       "—" if sure is None else f"{sure:.2f}", how])
            row.setData(0, SORT, c.get("order", 0))  # take order, as the engine reads the slates
            row.setData(2, SORT, (0, s.get("offset") or 0) if placed else (1, 0))
            row.setData(3, SORT, abs(rate - 1) if placed else 9.0)
            row.setData(4, SORT, -1.0 if sure is None else float(sure))
            row.setData(0, QtCore.Qt.ItemDataRole.UserRole, c["id"])
            row.setData(1, QtCore.Qt.ItemDataRole.UserRole, bool(s.get("locked")))
            if not placed and c.get("role") != "self":
                row.setForeground(5, QtGui.QBrush(QtGui.QColor("#ffb38a")))
            self.table.addTopLevelItem(row)
            if c["id"] in chosen:
                row.setSelected(True)
        self.table.setSortingEnabled(True)
        for k in range(6):
            self.table.resizeColumnToContents(k)
        self.enable()

    def chosen(self):
        return [i.data(0, QtCore.Qt.ItemDataRole.UserRole) for i in self.table.selectedItems()]

    def enable(self):
        rows = self.table.selectedItems()
        self.slip.setEnabled(len(rows) == 1)
        self.lock.setEnabled(bool(rows))
        locked = rows and all(r.data(1, QtCore.Qt.ItemDataRole.UserRole) for r in rows)
        self.lock.setText(TX.tr("Let go") if locked else TX.tr("Lock"))

    def do_slip(self):
        clip = self.chosen()[0]
        # Frames at the clip's own rate (never 24 fps said
        # and 23.976 worked at, whatever the clip).
        try:
            num, den = (self.ctx.engine.clips([clip]) or [{}])[0].get("rate") or (24000, 1001)
        except Exception:  # noqa: BLE001
            num, den = 24000, 1001
        fps = num / den
        shown = f"{fps:.3f}".rstrip("0").rstrip(".")
        frames, ok = QtWidgets.QInputDialog.getDouble(self.root, TX.tr("Slip"), TX.tr("Move it later by (frames at {rate} fps, the clip's own; negative is earlier):", rate=shown),
                                                      0.0, -100000.0, 100000.0, 2)
        if not ok or frames == 0:
            return
        try:
            self.ctx.engine.slip_source(clip, round(frames * SEC * den / num), lock=True)
            self.status.setText(TX.tr("Slipped and locked: every use of it follows (one undo step)."))
        except Exception as ex:  # noqa: BLE001
            self.status.setText(str(ex))
        self.fill()

    def do_lock(self):
        rows = self.table.selectedItems()
        lock = not all(r.data(1, QtCore.Qt.ItemDataRole.UserRole) for r in rows)
        try:
            self.ctx.engine.lock_source(self.chosen(), locked=lock)
        except Exception as ex:  # noqa: BLE001
            self.status.setText(str(ex))
        self.fill()

    def do_undo(self):
        try:
            self.ctx.engine.undo()
            self.status.setText(TX.tr("The last step undone."))
        except Exception as ex:  # noqa: BLE001
            self.status.setText(str(ex))
        self.fill()

    def on_event(self, event):
        if event.HasField("project") and self.busy is None and not self.poll.isActive():
            if event.project.reload:  # another project: its clips counted afresh
                self.every = None
            QtCore.QTimer.singleShot(200, self.fill)
