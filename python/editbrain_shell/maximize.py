"""Maximize: one panel fills its window and every
other part folds into a strip where it was, its panels' names on it, as the tool strip
folds. Beside the panel a strip runs down the window, its names written down it; above or
below, across. Click a name and that panel fills the window instead, the rest folding.
` (Shell.expand), a tab's double-click or its right-click; ` again puts it all back.
Nothing in the layout changes: the strips stand in for the parts while they are hidden,
and the layout kept is the one put back.

PanelFold is the strip a group of tabs folded by hand stands as (Shell.fold_group): that
one is kept with the layout, and stays as it was left."""

from PySide6 import QtCore, QtGui, QtWidgets
from editbrain import text as TX
from editbrain_shell import layout as L


def hosts_in(w):
    """The panels in widget `w` (it, or inside it), in reading order, those showing
    first in each group: [(panel id, title)]."""
    from editbrain_shell import panels
    found = [w] if isinstance(w, panels.Host) else w.findChildren(panels.Host)
    out = []
    for h in found:
        if h.panel.get("kind") in ("buttonbar", "toolband"):
            continue  # bars of buttons are no panel to fill a window with
        p = h.mapTo(w, QtCore.QPoint(0, 0)) if h is not w else QtCore.QPoint(0, 0)
        out.append(((p.y() // 40, p.x()), h.panel["id"], L.shown(h.panel) or h.panel["kind"].title()))
    out.sort(key=lambda t: t[0])
    seen, names = set(), []
    for _, pid, title in out:
        if pid not in seen:
            seen.add(pid)
            names.append((pid, title))
    return names


class FoldStrip(QtWidgets.QWidget):
    """A part of the window folded while a panel is maximized: its panels' names along it
    (down it beside the panel, across it above or below). Click one to maximize it."""

    def __init__(self, shell, hidden, vertical):
        super().__init__()
        self.shell, self.hidden, self.vertical = shell, hidden, vertical
        self.names = hosts_in(hidden)
        self.hover = None
        self.setObjectName("foldStrip")
        self.setMouseTracking(True)
        self.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        t = shell.theme
        side = int(t.size("header_h"))
        if vertical:
            self.setFixedWidth(side)
            self.setMinimumHeight(side)
        else:
            self.setFixedHeight(side)
            self.setMinimumWidth(side)
        self.setToolTip(TX.tr("Folded while a panel fills the window: click a name to fill the window with it, ` to put it all back"))

    def spans(self):
        """Each name's stretch along the strip: [(start, end, panel id, title)]."""
        fm = QtGui.QFontMetrics(self.font())
        pad = int(self.shell.theme.size("space_4"))
        x = int(self.shell.theme.size("space_3"))
        out = []
        for pid, title in self.names:
            n = fm.horizontalAdvance(title) + 2 * pad
            out.append((x, x + n, pid, title))
            x += n
        return out

    def name_at(self, pos):
        along = pos.y() if self.vertical else pos.x()
        return next((pid for a, b, pid, _ in self.spans() if a <= along < b), None)

    def paintEvent(self, e):
        t = self.shell.theme
        p = QtGui.QPainter(self)
        p.fillRect(self.rect(), t.color("bar"))
        p.setPen(t.color("line"))
        r = self.rect()
        if self.vertical:
            p.drawLine(r.topLeft(), r.bottomLeft())
            p.drawLine(r.topRight(), r.bottomRight())
        else:
            p.drawLine(r.topLeft(), r.topRight())
            p.drawLine(r.bottomLeft(), r.bottomRight())
        side = self.width() if self.vertical else self.height()
        for a, b, pid, title in self.spans():
            box = QtCore.QRectF(0, a, side, b - a) if self.vertical else QtCore.QRectF(a, 0, b - a, side)
            if pid == self.hover:
                p.fillRect(box.adjusted(2, 2, -2, -2), t.color("raised"))
            p.setPen(t.color("text") if pid == self.hover else t.color("text_dim"))
            if self.vertical:  # written down the strip, as the closed tool strip's TOOLS
                p.save()
                p.translate(box.center())
                p.rotate(90)
                p.drawText(QtCore.QRectF(-box.height() / 2, -side / 2, box.height(), side), int(QtCore.Qt.AlignmentFlag.AlignCenter), title)
                p.restore()
            else:
                p.drawText(box, int(QtCore.Qt.AlignmentFlag.AlignCenter), title)
        p.end()

    def mouseMoveEvent(self, e):
        pid = self.name_at(e.position().toPoint())
        if pid != self.hover:
            self.hover = pid
            title = next((t for i, t in self.names if i == pid), None)
            self.setToolTip(TX.tr("Fill the window with {title}", title=title) if title else self.toolTip())
            self.update()

    def leaveEvent(self, e):
        self.hover = None
        self.update()

    def mousePressEvent(self, e):
        if e.button() != QtCore.Qt.MouseButton.LeftButton:
            return
        pid = self.name_at(e.position().toPoint())
        if pid is None and self.names:
            pid = self.names[0][0]
        if pid is not None:
            QtCore.QTimer.singleShot(0, lambda: self.shell.maximize_to(pid))


class PanelFold(FoldStrip):
    """A group of tabs folded (shell.fold_panel): a strip where it was, its panels' names
    along it (down it beside what takes its room, across it above or below), what is
    beside it taking its room. A click on a name opens the group again with that panel
    showing. `hidden` is what the strip stands for in its splitter (the group, or the
    stack it is the showing side of); `size` the group's before it folded, of `total`
    for the whole split: its share, kept in the layout and given back."""

    TIP = TX.tr_later("Folded: click to open it")

    def __init__(self, shell, hidden, group, size, total, vertical):
        super().__init__(shell, hidden, vertical)
        self.group = group
        self.size_before, self.total_before = size, max(total, 1)
        self.setToolTip(TX.tr(self.TIP))

    def open_size(self, total):
        """The size it opens to in a split `total` long now: the share it had (a window
        resized since, or a layout folded before its window settled, keeps the share)."""
        return int(round(self.size_before * total / self.total_before))

    def spans(self):
        g = self.group
        self.names = [(g.widget(i).panel["id"], L.shown(g.widget(i).panel) or g.widget(i).panel["kind"].title()) for i in range(g.count())
                      if g.widget(i).panel.get("kind") not in ("buttonbar", "toolband")]
        return super().spans()

    def mouseMoveEvent(self, e):
        pid = self.name_at(e.position().toPoint())
        if pid != self.hover:
            self.hover = pid
            self.update()

    def mousePressEvent(self, e):
        if e.button() != QtCore.Qt.MouseButton.LeftButton:
            return
        pid = self.name_at(e.position().toPoint())
        QtCore.QTimer.singleShot(0, lambda: self.shell.open_fold(self, pid))
