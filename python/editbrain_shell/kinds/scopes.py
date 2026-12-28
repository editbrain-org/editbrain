"""The Scopes panel: the record monitor's picture measured, as the engine draws it into
windows of the panel's own (SetScopes), following its corrections as they are made.

One, two or four scopes (right-click: which shows where, and how many): the waveform
(luma), the RGB parade, the vectorscope and the histogram. The waveform and parade run
from -10% to 110%, their levels named down the left: percent, or for an HDR sequence
the light each level stands for, in cd/m² (the scopes measure the picture as it is
composited, not as an ordinary screen shows it tone mapped). In an ACES project they
measure the picture as the monitors show it, or (Measure, in the menu) the values it is
worked on as. Hidden (another tab or page) or while a divider is dragged, the engine
lets go of them."""

from PySide6 import QtCore, QtGui, QtWidgets

from editbrain import registry
from editbrain.qt import Monitor as Native
from editbrain import text as TX
from editbrain_shell import buttons as B
from editbrain_shell import correction as C
from editbrain_shell import help as H

KINDS = [("waveform", TX.tr_later("Waveform")), ("parade", TX.tr_later("RGB parade")), ("vectorscope", TX.tr_later("Vectorscope")), ("histogram", TX.tr_later("Histogram"))]
TITLES = dict(KINDS)
DEFAULT = [k for k, _ in KINDS]
LEVELS = (0, 25, 50, 75, 100)
MEASURE = [("shown", TX.tr_later("As the monitors show it")), ("working", TX.tr_later("The working values (ACEScct)"))]
RANGE = (-0.1, 1.1)


def _pq(nits):
    p = (nits / 10000) ** 0.1593017578125
    return 100 * ((0.8359375 + 18.8515625 * p) / (1 + 18.6875 * p)) ** 78.84375


# An HDR sequence's levels: (percent of its signal, the light there in cd/m²). PQ's are
# its own curve; HLG's are for a 1000 cd/m² screen (BT.2408: 18% gray at 38%, reference
# white at 75%).
NITS = {
    "rec2100-pq": [(0, "0")] + [(_pq(n), label) for n, label in ((1, "1"), (10, "10"), (203, "203"), (1000, "1k"), (10000, "10k"))],
    "rec2100-hlg": [(0, "0"), (38, "26"), (75, "203"), (100, "1k")],
}


class Levels(QtWidgets.QWidget):
    """The waveform's and parade's levels, beside them."""

    def __init__(self, owner):
        super().__init__()
        self.owner = owner
        self.setFixedWidth(26)

    def paintEvent(self, _):
        t = self.owner.ctx.theme
        p = QtGui.QPainter(self)
        f = QtGui.QFont(t.font("ui"))
        f.setPixelSize(9)
        p.setFont(f)
        p.setPen(t.color("text_dim"))
        h = self.height()
        for v, label in NITS.get(self.owner.color) or [(v, str(v)) for v in LEVELS]:
            y = (RANGE[1] - v / 100) / (RANGE[1] - RANGE[0]) * (h - 1)
            p.drawText(QtCore.QRectF(0, y - 6, self.width() - 3, 12), QtCore.Qt.AlignmentFlag.AlignRight | QtCore.Qt.AlignmentFlag.AlignVCenter, label)


class Cell(QtWidgets.QWidget):
    """One scope: its name above, its levels beside, the engine's window."""

    def __init__(self, owner, index):
        super().__init__()
        self.owner, self.index = owner, index
        # Its kind chosen on its own header, a dropdown (docs/design-guide.md), not only by
        # right-click.
        self.title = QtWidgets.QComboBox()
        for k, t in KINDS:
            self.title.addItem(TX.tr(t), k)
        self.title.setFocusPolicy(QtCore.Qt.FocusPolicy.NoFocus)
        self.title.setSizeAdjustPolicy(QtWidgets.QComboBox.SizeAdjustPolicy.AdjustToContents)
        self.title.activated.connect(lambda i: owner.set_kind(self, self.title.itemData(i)))
        self.levels = Levels(owner)
        self.native = Native()
        self.native.setMinimumSize(80, 60)
        keep = self.native.sizePolicy()
        keep.setRetainSizeWhenHidden(True)
        self.native.setSizePolicy(keep)
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(2, 2, 2, 2)
        lay.setSpacing(1)
        lay.addWidget(self.title, 0, QtCore.Qt.AlignmentFlag.AlignLeft)
        row = QtWidgets.QHBoxLayout()
        row.setSpacing(0)
        row.addWidget(self.levels)
        row.addWidget(self.native, 1)
        lay.addLayout(row, 1)
        H.tag(self, "panel/scopes")

    def set_kind(self, kind):
        self.kind = kind
        self.title.setCurrentIndex(self.title.findData(kind))
        self.levels.setVisible(kind in ("waveform", "parade"))

    def contextMenuEvent(self, e):
        self.owner.menu(self, e.globalPos())

    def paintEvent(self, _):
        QtGui.QPainter(self).fillRect(self.native.geometry().translated(self.native.parentWidget().mapTo(self, QtCore.QPoint(0, 0))), QtGui.QColor("black"))


class Body(QtWidgets.QWidget):
    def __init__(self, owner):
        super().__init__()
        self.owner = owner

    def showEvent(self, e):
        super().showEvent(e)
        QtCore.QTimer.singleShot(0, self.owner.present)

    def hideEvent(self, e):
        self.owner.let_go()
        super().hideEvent(e)


@registry.panel("scopes", "Scopes")
class Scopes(registry.Panel):
    def build(self):
        self.held = False  # the engine draws into its windows
        self.resizing = False
        self.color = "rec709"  # the record monitor's sequence's, for the levels' names
        self.body = Body(self)
        self.grid = QtWidgets.QGridLayout(self.body)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setSpacing(2)
        self.cells = [Cell(self, i) for i in range(4)]
        self.arrange()
        return self.body

    def header(self):
        """How many scopes, 1 to 4, in the header (docs/design-guide.md)."""
        from editbrain_shell import controls as CT
        self.count = CT.Segmented(self.ctx, [(n, str(n)) for n in (1, 2, 3, 4)], len(self.kinds()), on_change=self.set_count)
        self.count.setToolTip(TX.tr("How many scopes"))
        return self.count

    def more_menu(self, at):
        """⋯: the first scope's menu (its kind, how many)."""
        self.menu(self.cells[0], at)
        return True

    def set_count(self, n):
        ks = self.kinds()
        more = ks + [k for k in DEFAULT if k not in ks]
        self.set_kinds(more[:n])

    def set_kind(self, cell, kind):
        ks = self.kinds()
        self.set_kinds([kind if i == cell.index else x for i, x in enumerate(ks)])

    def kinds(self):
        ks = [k for k in self.ctx.args.get("kinds", DEFAULT) if k in TITLES][:4]
        return ks or DEFAULT[:1]

    def arrange(self):
        ks = self.kinds()
        for c in self.cells:
            self.grid.removeWidget(c)
            c.hide()
        spots = {1: [(0, 0)], 2: [(0, 0), (0, 1)], 3: [(0, 0), (0, 1), (1, 0)], 4: [(0, 0), (0, 1), (1, 0), (1, 1)]}[len(ks)]
        for c, k, (r, col) in zip(self.cells, ks, spots):
            c.set_kind(k)
            self.grid.addWidget(c, r, col, 1, 2 if len(ks) == 3 and r == 1 else 1)
            c.show()

    def windows(self):
        return [(c.native.window_id(), c.kind) for c in self.cells[:len(self.kinds())]]

    def present(self):
        if not self.body.isVisible() or self.resizing or self.ctx.engine is None:
            return
        try:
            C.show_scopes(self.ctx._shell, self.ctx.panel["id"], self.windows(), self.ctx.args.get("values", "shown"))
            self.held = True
        except Exception as ex:  # noqa: BLE001  (an engine refusal is shown, not fatal)
            self.ctx.say(f"scopes: {ex}")

    def let_go(self):
        if self.held:
            self.held = False
            try:
                C.show_scopes(self.ctx._shell, self.ctx.panel["id"], [])
            except Exception:  # noqa: BLE001  (the engine gone)
                pass

    def set_kinds(self, kinds):
        self.let_go()
        self.ctx.set_args(kinds=list(kinds))
        self.arrange()
        if getattr(self, "count", None) is not None:
            try:
                self.count.set_value(len(self.kinds()))
            except RuntimeError:
                self.count = None
        QtCore.QTimer.singleShot(0, self.present)

    def menu(self, cell, at):
        """A cell's right-click: its kind, and how many scopes (1 to 4)."""
        from editbrain_shell import menus as M
        ks = self.kinds()
        m = M.Menu(self.ctx, "scopes", TX.tr("Scope"), help="panel/scopes", thing={"cell": cell.index, "kind": cell.kind}, parent=cell)
        for k, title in KINDS:
            m.do(TX.tr(title), lambda k=k: self.set_kinds([k if i == cell.index else x for i, x in enumerate(ks)]), checked=cell.kind == k)
        m.sep()
        m.choice(TX.tr("How many"), [(n, TX.trn("{n} scope", "{n} scopes", n)) for n in (1, 2, 3, 4)], len(ks), self.set_count)
        # What is measured: a choice only where the picture shown is not the one worked on.
        try:
            aces = self.ctx.engine.color_management()["mode"] == "aces"
        except Exception:  # noqa: BLE001  (no project open)
            aces = False
        if aces:
            m.choice(TX.tr("Measure"), [(k, TX.tr(t)) for k, t in MEASURE], self.ctx.args.get("values", "shown"), self.set_values)
        else:
            m.do(TX.tr("Measure"), lambda: None, why=TX.tr("the project is not in ACES: the scopes measure the picture as it is"))
        m.exec(at)

    def set_values(self, values):
        self.ctx.set_args(values=values)
        self.present()

    def on_event(self, event):
        """The levels named for the record monitor's sequence: percent, or an HDR one's light."""
        if not event.HasField("status") or not event.status.session_open or B.STATES.active != "record":
            return
        color = event.status.color or "rec709"
        if color != self.color:
            self.color = color
            tip = TX.tr("cd/m², as the sequence holds it (HDR)") if color in NITS else TX.tr("Percent")
            for c in self.cells:
                c.levels.setToolTip(tip)
                c.levels.update()

    def on_resizing(self, resizing):
        self.resizing = resizing
        if resizing:
            self.let_go()
        else:
            QtCore.QTimer.singleShot(0, self.present)

    def state(self):
        return {}

    def close(self):
        self.let_go()
