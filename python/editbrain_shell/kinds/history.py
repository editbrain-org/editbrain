"""The Undo history panel: your own steps in the open project, oldest first, and the one
the project is at. A click on a step goes back (or forward) to it, as Undo or Redo
pressed that many times: the steps after it stay, dimmed, for Redo, until a new edit is
made.

Step, On (the bins and sequences it wrote) and When. A step whose bin or sequence someone
else holds now says who: Undo skips it. Show picks every step or only those of the
sequence in the record monitor. Marks and the view are never steps."""

import time

from PySide6 import QtCore, QtGui, QtWidgets

from editbrain import registry
from editbrain import text as TX
from editbrain_shell import controls as C
from editbrain_shell import help as H
from editbrain_shell import menus as M

COLUMNS = [TX.tr_later("Step"), TX.tr_later("On"), TX.tr_later("When")]
SHOW = [("all", TX.tr_later("All")), ("sequence", TX.tr_later("This sequence"))]
START = TX.tr_later("Before the first step")


def when(at, now=None):
    """A step's time as a row says it: the time of day for one made today, else its date."""
    if not at:
        return ""
    now = time.time() if now is None else now
    t = time.localtime(at)
    return time.strftime("%H:%M", t) if time.localtime(now)[:3] == t[:3] else time.strftime("%b %d, %H:%M", t).replace(" 0", " ")


def on(step):
    """What a step wrote, by name; and who else holds it now."""
    names = ", ".join(t["name"] or (TX.tr("the bin tree") if t["kind"] == "project" else t["kind"]) for t in step.get("touched") or [])
    held = step.get("held_by")
    return TX.tr("{names} · held by {who}", names=names, who=held) if held else names


class _Root(QtWidgets.QWidget):
    """The panel's widget, telling it when it comes to show."""

    def __init__(self, shown):
        super().__init__()
        self.shown = shown

    def showEvent(self, e):
        super().showEvent(e)
        self.shown()


@registry.panel("history", "Undo history")
class History(registry.Panel):

    keys = {"enter": "history.go", "return": "history.go"}

    def build(self):
        self.head, self.rows = 0, []  # the step the project is at; the rows shown: each a step, or None for the start
        self.read_timer = QtCore.QTimer(singleShot=True, interval=80)
        self.read_timer.timeout.connect(self.read)
        self.stale = False  # steps changed while it was out of sight: read when it shows
        root = self.root = _Root(self.shown)
        lay = QtWidgets.QVBoxLayout(root)
        s = self.ctx.theme.size
        lay.setContentsMargins(s("space_3"), s("space_3"), s("space_3"), s("space_3"))
        lay.setSpacing(s("space_2"))
        bar = QtWidgets.QHBoxLayout()
        bar.setSpacing(s("space_2"))
        bar.addWidget(C.Button(self.ctx, TX.tr("Undo"), command="editbrain.undo"))
        bar.addWidget(C.Button(self.ctx, TX.tr("Redo"), command="editbrain.redo"))
        bar.addStretch(1)
        lay.addLayout(bar)
        self.table = QtWidgets.QTableWidget(0, len(COLUMNS))
        self.table.setHorizontalHeaderLabels([TX.tr(c) for c in COLUMNS])
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(s("row_h"))
        self.table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QtWidgets.QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QtWidgets.QAbstractItemView.EditTrigger.NoEditTriggers)
        # The step takes what room there is; where and when keep to what they say. In a
        # narrow place (a drawer, a column) every column still shows, a long step cut
        # short: at fixed widths the last one was pushed out of sight behind a scroll bar.
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(0, QtWidgets.QHeaderView.ResizeMode.Stretch)
        hh.setSectionResizeMode(1, QtWidgets.QHeaderView.ResizeMode.ResizeToContents)
        hh.setSectionResizeMode(2, QtWidgets.QHeaderView.ResizeMode.ResizeToContents)
        hh.setMinimumSectionSize(int(s("control_h")) * 2)
        self.table.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.table.setTextElideMode(QtCore.Qt.TextElideMode.ElideRight)
        self.table.cellClicked.connect(lambda n, _c: self.go(n))
        self.table.setContextMenuPolicy(QtCore.Qt.ContextMenuPolicy.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self.menu)
        lay.addWidget(self.table, 1)
        self.empty = C.dim(QtWidgets.QLabel())
        self.empty.setWordWrap(True)
        lay.addWidget(self.empty)
        H.tag(root, "panel/history")
        self.read()
        return root

    def header(self):
        self.show = C.Segmented(self.ctx, [(k, TX.tr(t)) for k, t in SHOW], self.ctx.args.get("show", "all"), self.show_changed)
        return self.show

    def show_changed(self, key):
        self.ctx.set_args(show=key)
        self.read()

    def on_event(self, event):
        if event.HasField("project"):
            self.changed()
        elif event.HasField("transport") and self.ctx.args.get("show") == "sequence" and self.ctx.monitors["record"].sequence != getattr(self, "of", 0):
            self.changed()

    def changed(self):
        """The steps are to be read again: now if the panel shows, else when it next does
        (behind another tab or in a closed drawer it asks and lists nothing)."""
        if self.root.isVisible():
            self.read_timer.start()
        else:
            self.stale = True

    def shown(self):
        if self.stale:
            self.read_timer.start()

    def on_theme(self):
        self.fill()

    def read(self):
        """Read the steps again, and show them."""
        self.stale = False
        only = self.ctx.args.get("show") == "sequence"
        self.of = self.ctx.monitors["record"].sequence if only else 0
        try:
            got = self.ctx.engine.steps(sequence=self.of) if not only or self.of else {"head": 0, "steps": []}
        except Exception:  # noqa: BLE001  (no project open)
            got = {"head": 0, "steps": []}
        self.head, steps = got["head"], got["steps"]
        # The start is a place to go back to when the list reaches it.
        self.rows = ([None] if steps and steps[0]["n"] == 1 else []) + steps
        self.fill()

    def fill(self):
        theme = self.ctx.theme
        dim = QtGui.QColor(theme.color("text"))
        dim.setAlpha(110)
        bold = QtGui.QFont(self.table.font())
        bold.setBold(True)
        at = None
        # The columns sized to what they say are sized once, when every cell is in: left
        # to it, each cell set measured the whole column again (0.9 s for 200 steps, more
        # in a tall list: a wait after every edit while this panel shows).
        hh = self.table.horizontalHeader()
        fit = QtWidgets.QHeaderView.ResizeMode.ResizeToContents
        self.table.setUpdatesEnabled(False)
        hh.setSectionResizeMode(1, QtWidgets.QHeaderView.ResizeMode.Fixed)
        hh.setSectionResizeMode(2, QtWidgets.QHeaderView.ResizeMode.Fixed)
        self.table.setRowCount(len(self.rows))
        for n, step in enumerate(self.rows):
            made = step is None or step["made"]
            here = (0 if step is None else step["n"]) == self.head
            if here:
                at = n
            cells = [TX.tr(START), "", ""] if step is None else [step["label"], on(step), when(step.get("at"))]
            for c, text in enumerate(cells):
                it = QtWidgets.QTableWidgetItem(text)
                it.setFlags(QtCore.Qt.ItemFlag.ItemIsEnabled | QtCore.Qt.ItemFlag.ItemIsSelectable)
                it.setToolTip(text if made else TX.tr("{text_}: undone; a click brings it back", text_=text) if c == 0 else text)
                if not made:
                    it.setForeground(dim)
                if here:
                    it.setFont(bold)
                self.table.setItem(n, c, it)
        hh.setSectionResizeMode(1, fit)
        hh.setSectionResizeMode(2, fit)
        self.table.setUpdatesEnabled(True)
        if at is not None:
            self.table.selectRow(at)
            self.table.scrollToItem(self.table.item(at, 0))
        self.empty.setVisible(not self.rows)
        only = self.ctx.args.get("show") == "sequence"
        self.empty.setText(TX.tr("No sequence in the record monitor.") if only and not self.of else TX.tr("No steps of this sequence yet.") if only else TX.tr("No steps yet: each edit made here is listed."))

    def step_of(self, n):
        """The number of the step in row `n` (0: the start)."""
        return 0 if self.rows[n] is None else self.rows[n]["n"]

    def go(self, n):
        """The project as it was after row `n`'s step."""
        if not 0 <= n < len(self.rows) or self.step_of(n) == self.head:
            return
        try:
            self.ctx.engine.go_to_step(self.step_of(n))
        except Exception as ex:  # noqa: BLE001
            self.ctx.say(str(ex))
        self.read()

    def more_menu(self, at):
        if not self.rows:
            return False
        n = max(0, self.table.currentRow())
        self.menu(QtCore.QPoint(4, self.table.rowViewportPosition(n) + 2), at=at)
        return True

    def menu(self, pos, at=None):
        n = self.table.rowAt(pos.y())
        if n < 0:
            return self.ctx.panel_menu(at or self.table.viewport().mapToGlobal(pos))  # below the last step
        step = self.rows[n]
        m = M.Menu(self.ctx, "history.row", TX.tr(START) if step is None else step["label"], help="panel/history", thing=step or {}, parent=self.table)
        m.do(TX.tr("Go to this step"), lambda: self.go(n), why="" if self.step_of(n) != self.head else TX.tr("the project is at this step"))
        m.sep()
        m.command("editbrain.undo")
        m.command("editbrain.redo")
        m.exec(at or self.table.viewport().mapToGlobal(pos))

    @registry.panel_action("history.go", "Go to the step chosen in the Undo history panel")
    def go_chosen(self):
        """Undo or redo until the project is as it was after the chosen step. The steps
        after it stay for Redo until a new edit is made."""
        n = self.table.currentRow()
        if n < 0:
            raise RuntimeError(TX.tr("choose a step in the list"))
        self.go(n)
