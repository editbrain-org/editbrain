"""The Buttons panel: every button there is, by group, to put on the bars (Edit ▸
Buttons…, or a bar's right-click Customize buttons…). While it shows, the bars are being
customized: drag a button from here onto any bar (the top or side toolbar, the monitor
buttons, any panel's), or use Add to on the one chosen. A tile's tags say where it is
already: T the top toolbar, L the side one, M the monitor buttons."""

import json

from PySide6 import QtCore, QtGui, QtWidgets

from editbrain import registry
from editbrain import text as TX
from editbrain_shell import actions as A
from editbrain_shell import buttons as B
from editbrain_shell import icons as I
from editbrain_shell import menus as M
from editbrain_shell import controls as CT
from editbrain_shell.overflow import FlowLayout

TILE_W, TILE_H, GAP = 96, 78, 6
BITS = TX.tr_later("Dividers and the letter")
BIT_TITLES = {B.DIVIDER: TX.tr_later("Divider"), B.WHICH: TX.tr_later("Monitor letter (S or R)")}


def places(shell):
    """Where each button is on the bars: {name: ["T", "L", "M"]}."""
    out = {}
    tbs = getattr(shell.windows[0], "toolbars", {}) if shell.windows else {}
    for tid, tag in (("top", "T"), ("side", "L")):
        tb = tbs.get(tid)
        if tb is not None and not tb.isHidden():
            for s in tb.config["slots"]:
                out.setdefault(s, []).append(tag)
    for h in shell.widgets.values():
        if h.panel["kind"] == "buttonbar":
            for s in B.normal(h.panel.get("args", {}).get("bar") or B.default_monitor_bar())["slots"]:
                if "M" not in out.get(s, []):
                    out.setdefault(s, []).append("M")
    return out


class Tiles(QtWidgets.QWidget):
    """The buttons of the group chosen, as tiles: icon, name, key and where it is. Click
    to choose one; drag one onto a bar."""

    def __init__(self, owner):
        super().__init__()
        self.owner = owner
        self.names = []
        self.chosen = None
        self.pressed = None
        self.setMouseTracking(True)

    def show_names(self, names):
        self.names = names
        if self.chosen not in names:
            self.chosen = names[0] if names else None
        self.relayout()
        self.owner.chose(self.chosen)

    def columns(self):
        return max(1, (self.width() + GAP) // (TILE_W + GAP))

    def relayout(self):
        rows = -(-len(self.names) // self.columns())
        self.setMinimumHeight(max(TILE_H, rows * (TILE_H + GAP)))
        self.update()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.relayout()

    def rect_of(self, i):
        r, c = divmod(i, self.columns())
        return QtCore.QRect(c * (TILE_W + GAP), r * (TILE_H + GAP), TILE_W, TILE_H)

    def at(self, pos):
        return next((n for i, n in enumerate(self.names) if self.rect_of(i).contains(pos)), None)

    def paintEvent(self, _):
        shell = self.owner.ctx._shell
        t = shell.theme
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        where = places(shell)
        small = QtGui.QFont(self.font())
        small.setPointSizeF(max(6.0, self.font().pointSizeF() * 0.85))
        tag = QtGui.QFont(self.font())
        tag.setPointSizeF(max(5.5, self.font().pointSizeF() * 0.7))
        tag.setBold(True)
        fm = QtGui.QFontMetrics(small)
        for i, name in enumerate(self.names):
            r = QtCore.QRectF(self.rect_of(i)).adjusted(0.5, 0.5, -0.5, -0.5)
            chosen = name == self.chosen
            p.setPen(QtGui.QPen(t.color("focus") if chosen else t.color("divider"), 1))
            p.setBrush(t.color("button_on") if chosen else t.color("button"))
            p.drawRoundedRect(r, 6, 6)
            top = r.top() + 10
            if name in BIT_TITLES:
                p.setPen(t.color("text_bright"))
                if name == B.DIVIDER:
                    p.setPen(QtGui.QPen(t.color("divider"), 1.5))
                    p.drawLine(QtCore.QPointF(r.center().x(), top), QtCore.QPointF(r.center().x(), top + 24))
                else:
                    f = QtGui.QFont(self.font())
                    f.setPixelSize(22)
                    f.setBold(True)
                    p.setFont(f)
                    p.setPen(t.color("record_monitor"))
                    p.drawText(QtCore.QRectF(r.left(), top, r.width(), 26), QtCore.Qt.AlignmentFlag.AlignCenter, "R")
                title, key = TX.tr(BIT_TITLES[name]), ""
            else:
                pm = I.pixmap(name, 26, t, self.devicePixelRatioF())
                if pm is not None:
                    p.drawPixmap(QtCore.QPointF(r.center().x() - 13, top), pm)
                title, key = I.short(name), shell.key_text(name)
            p.setFont(small)
            p.setPen(t.color("text"))
            p.drawText(QtCore.QRectF(r.left() + 3, top + 28, r.width() - 6, fm.height()), QtCore.Qt.AlignmentFlag.AlignCenter,
                       fm.elidedText(title, QtCore.Qt.TextElideMode.ElideRight, int(r.width() - 6)))
            p.setPen(t.color("text_dim"))
            p.drawText(QtCore.QRectF(r.left() + 3, top + 28 + fm.height(), r.width() - 6, fm.height()), QtCore.Qt.AlignmentFlag.AlignCenter,
                       key or (TX.tr("no key") if name not in BIT_TITLES else ""))
            x = r.right() - 4
            p.setFont(tag)
            for tg in reversed(where.get(name, []) if name not in BIT_TITLES else []):
                w = QtGui.QFontMetrics(tag).horizontalAdvance(tg) + 6
                box = QtCore.QRectF(x - w, r.top() + 4, w, 13)
                p.setPen(QtCore.Qt.PenStyle.NoPen)
                p.setBrush(t.color("tab_selected"))
                p.drawRoundedRect(box, 3, 3)
                p.setPen(t.color("text_bright"))
                p.drawText(box, QtCore.Qt.AlignmentFlag.AlignCenter, tg)
                x -= w + 2

    def mousePressEvent(self, e):
        n = self.at(e.position().toPoint())
        if n is not None and e.button() == QtCore.Qt.MouseButton.LeftButton:
            self.pressed = e.position().toPoint()
            self.chosen = n
            self.update()
            self.owner.chose(n)

    def mouseMoveEvent(self, e):
        pos = e.position().toPoint()
        if self.pressed is None or (pos - self.pressed).manhattanLength() < QtWidgets.QApplication.startDragDistance():
            n = self.at(pos)
            a = A.ACTIONS.get(n) if n else None
            self.setToolTip(a.doc.split("\n\n")[0] if a and a.doc else "")
            return
        self.pressed = None
        if self.chosen is None:
            return
        d = QtGui.QDrag(self)
        m = QtCore.QMimeData()
        m.setData(B.MIME, json.dumps({"action": self.chosen}).encode())
        d.setMimeData(m)
        pm = I.pixmap(self.chosen, 26, self.owner.ctx.theme, self.devicePixelRatioF())
        if pm is not None:
            d.setPixmap(pm)
        d.exec(QtCore.Qt.DropAction.CopyAction)
        self.update()

    def mouseReleaseEvent(self, _):
        self.pressed = None

    def mouseDoubleClickEvent(self, e):
        if self.at(e.position().toPoint()):
            self.owner.add_top()

    def contextMenuEvent(self, e):
        n = self.at(e.pos())
        if n is None:
            return self.owner.ctx.panel_menu(e.globalPos())  # between the buttons: the panel's
        self.chosen = n
        self.update()
        self.owner.chose(n)
        a = A.ACTIONS.get(n)
        m = M.Menu(self.owner.ctx, "buttons.button", a.title if a else TX.tr(BIT_TITLES[n]) if n in BIT_TITLES else n, help=f"action/{n}" if a else "panel/buttons",
                   thing={"action": n}, parent=self)
        if a is not None:
            m.command(n, TX.tr("Run it"))
            m.sep()
        m.command("buttons.add_top", TX.tr("Add to the top toolbar"))
        m.command("buttons.add_side", TX.tr("Add to the side toolbar"))
        m.command("buttons.add_monitors", TX.tr("Add to the monitor buttons"))
        if a is not None:
            m.sep()
            m.command("shell.keyboard", TX.tr("Change its key…"), action=n)
        m.exec(e.globalPos())


@registry.panel("buttons", "Buttons")
class Buttons(registry.Panel):
    scrolls = False

    def build(self):
        w = QtWidgets.QWidget()
        h = QtWidgets.QHBoxLayout(w)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(0)
        left = QtWidgets.QWidget()
        left.setFixedWidth(190)
        lv = QtWidgets.QVBoxLayout(left)
        lv.setContentsMargins(8, 8, 8, 8)
        self.find = QtWidgets.QLineEdit(placeholderText=TX.tr("Find"))
        self.find.setClearButtonEnabled(True)
        self.find.textChanged.connect(lambda _: self.fill())
        lv.addWidget(self.find)
        self.groups = QtWidgets.QListWidget()
        self.groups.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        self.groups.currentRowChanged.connect(lambda _: self.fill())
        lv.addWidget(self.groups, 1)
        h.addWidget(left)
        right = QtWidgets.QWidget()
        rv = QtWidgets.QVBoxLayout(right)
        rv.setContentsMargins(0, 0, 0, 0)
        rv.setSpacing(0)
        self.tiles = Tiles(self)
        area = QtWidgets.QScrollArea()
        area.setWidgetResizable(True)
        area.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        inner = QtWidgets.QWidget()
        iv = QtWidgets.QVBoxLayout(inner)
        iv.setContentsMargins(10, 10, 10, 10)
        iv.addWidget(self.tiles)
        iv.addStretch(1)
        area.setWidget(inner)
        rv.addWidget(area, 1)
        foot = QtWidgets.QWidget()
        fv = QtWidgets.QVBoxLayout(foot)
        fv.setContentsMargins(12, 8, 12, 8)
        fh = QtWidgets.QHBoxLayout()
        fv.addLayout(fh)
        self.big = QtWidgets.QLabel()
        self.big.setFixedSize(44, 44)
        self.big.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
        fh.addWidget(self.big)
        self.about = QtWidgets.QLabel(wordWrap=True)
        self.about.setTextFormat(QtCore.Qt.TextFormat.PlainText)
        fh.addWidget(self.about, 1)
        # Add it to a bar: under what it does, going on to more lines when narrow.
        col = FlowLayout(spacing=4)
        col.addWidget(CT.dim(QtWidgets.QLabel(TX.tr("Add it to"))))
        self.add_buttons = []
        for text, tip, fn in ((TX.tr("The top toolbar"), TX.tr("Add to the top toolbar"), self.add_top), (TX.tr("The side toolbar"), TX.tr("Add to the side toolbar"), self.add_side),
                              (TX.tr("The monitor buttons"), TX.tr("Add to the monitor buttons"), self.add_monitors)):
            b = QtWidgets.QPushButton(text)
            b.setToolTip(tip)
            b.clicked.connect(fn)
            col.addWidget(b)
            self.add_buttons.append(b)
        fv.addLayout(col)
        rv.addWidget(foot)
        h.addWidget(right, 1)
        w.installEventFilter(self._shown_filter())
        self.fill_groups()
        return w

    # Customizing lasts while this shows.

    def _shown_filter(self):
        panel = self

        class Shown(QtCore.QObject):
            def eventFilter(self, obj, e):
                if e.type() in (QtCore.QEvent.Type.Show, QtCore.QEvent.Type.Hide):
                    B.set_customising(panel.ctx._shell, obj.isVisible())
                return False

        self.shown = Shown()
        return self.shown

    def close(self):
        B.set_customising(self.ctx._shell, False)

    # Contents.

    def all_names(self):
        seen, out = set(), []
        for _, members in I.GROUPS:
            for a, _ in members:
                if a in A.ACTIONS and a not in seen:
                    seen.add(a)
                    out.append(a)
        return out

    def fill_groups(self):
        self.groups.blockSignals(True)
        self.groups.clear()
        self.groups.addItem(TX.tr("All  ·  {n}", n=len(self.all_names())))
        for g, members in I.GROUPS:
            self.groups.addItem(f"{TX.tr(g)}  ·  {len([a for a, _ in members if a in A.ACTIONS])}")
        self.groups.addItem(TX.tr(BITS))
        self.groups.setCurrentRow(0)
        self.groups.blockSignals(False)
        self.fill()

    def fill(self):
        row = self.groups.currentRow()
        find = self.find.text().strip().lower()
        if row == len(I.GROUPS) + 1:
            names = list(BIT_TITLES)
        elif row <= 0:
            names = self.all_names()
        else:
            names = [a for a, _ in I.GROUPS[row - 1][1] if a in A.ACTIONS]
        if find:
            names = [n for n in (self.all_names() + list(BIT_TITLES)) if find in self.title(n).lower() or find in n.lower()]
        self.tiles.show_names(names)

    def title(self, name):
        if name in BIT_TITLES:
            return TX.tr(BIT_TITLES[name])
        a = A.ACTIONS.get(name)
        return a.title if a else name

    def chose(self, name):
        shell = self.ctx._shell
        pm = I.pixmap(name, 36, self.ctx.theme, self.big.devicePixelRatioF()) if name and name not in BIT_TITLES else None
        self.big.setPixmap(pm if pm is not None else QtGui.QPixmap())
        if name is None:
            self.about.setText(TX.tr("Nothing matches."))
            return
        a = A.ACTIONS.get(name)
        key = shell.key_text(name)
        where = {"T": TX.tr("the top toolbar"), "L": TX.tr("the side toolbar"), "M": TX.tr("the monitor buttons")}
        on = ", ".join(where[t] for t in places(shell).get(name, [])) if name not in BIT_TITLES else ""
        doc = (a.doc.split("\n\n")[0].replace("\n", " ") if a and a.doc else "")
        self.about.setText(f"{self.title(name)}" + (f"  ·  {key}" if key else "") + (f"  ·  {name}" if a else "")
                           + (f"\n{doc}" if doc else "") + (f"\nOn {on}." if on else ""))
        self.about.setMinimumWidth(120)

    def on_event(self, event):
        if event.HasField("preference") and event.preference.key in ("shell.layout", "shell.keymap"):
            self.tiles.update()
            self.chose(self.tiles.chosen)

    def on_theme(self):
        self.tiles.update()
        self.chose(self.tiles.chosen)

    # Adding the chosen one.

    def add(self, where):
        shell = self.ctx._shell
        name = self.tiles.chosen
        if name is None:
            return
        if where in ("top", "side"):
            tb = shell.windows[0].toolbars[where]
            B.show_toolbar(shell, where, True)
            bar = tb.bar
        else:
            h = next((h for h in shell.widgets.values() if h.panel["kind"] == "buttonbar" and h.instance is not None), None)
            if h is None:
                A.run(A.Context(shell, None), "window.monitor_buttons")
                h = next((h for h in shell.widgets.values() if h.panel["kind"] == "buttonbar" and h.instance is not None), None)
            if h is None:
                return
            bar = h.instance.bar
        c = bar.c
        if B.EMPTY in c["slots"]:
            c["slots"][c["slots"].index(B.EMPTY)] = name
            bar.put(c)
        elif c["down"] > c["across"]:
            bar.put({**c, "down": c["down"] + 1, "slots": c["slots"] + [name]}, resizes=True)
        else:
            bar.put({**c, "across": c["across"] + 1, "slots": self._grown(c, name)}, resizes=True)
        self.tiles.update()
        self.chose(name)

    def _grown(self, c, name):
        """The slots a row longer, `name` at the end of the first row."""
        a, s = c["across"], c["slots"]
        rows = [s[r * a:(r + 1) * a] for r in range(c["down"])]
        rows[0].append(name)
        for r in rows[1:]:
            r.append(B.EMPTY)
        return [x for r in rows for x in r]

    @registry.panel_action("buttons.add_top", "Add the chosen button to the top toolbar")
    def add_top(self):
        """Put the button chosen in the Buttons panel in the top toolbar's first empty slot
        (the toolbar grows a slot if it has none)."""
        self.add("top")

    @registry.panel_action("buttons.add_side", "Add the chosen button to the side toolbar")
    def add_side(self):
        """Put the button chosen in the Buttons panel in the side toolbar's first empty slot."""
        self.add("side")

    @registry.panel_action("buttons.add_monitors", "Add the chosen button to the monitor buttons")
    def add_monitors(self):
        """Put the button chosen in the Buttons panel in the monitor buttons' first empty slot."""
        self.add("monitors")
