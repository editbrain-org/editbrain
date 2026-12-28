"""Flow's scenes (docs/second-shells.md): the cut's scenes (the engine's GetScenes, the
same set as the timeline's Scene grouping) outlined round their cards and named, closing
into one stack, a card's size, so whole scenes are moved about the cut.

Moving a scene is one undo step, the engine's (MoveScene, cut through): an edit added
at its first and last picture cut on every track, then everything between moved there
in the cut. Sound that ran over those cuts (a split edit) is cut there too; Settings ▸
Editing ▸ Flow: after moving a scene says what follows (`flow.scene_sounds`): ask, only
point them out, or let them run over again at once (each extended back over the cut by
as much as it ran before, where its track has room)."""

from PySide6 import QtCore, QtGui, QtWidgets

from editbrain import text as TX
from ... import billboards as BB

FOLDED = "flow.folded"  # the sequence's view value: [scene key], the scenes folded
BOARDS = "flow.billboards"  # the sequence's view value: {scene key, or EVERY: {"color": "#rrggbb"} or {"clip": item id}, "text"?}
EVERY = "*"  # in BOARDS: the billboard of every scene with none of its own
SOUNDS = "flow.scene_sounds"  # setting: "ask", "point" or "extend"
SOUND_CHOICES = [("ask", TX.tr_later("Ask")), ("point", TX.tr_later("Only point them out")), ("extend", TX.tr_later("Let them run over again"))]


class Outline(QtWidgets.QGraphicsPathItem):
    """An open scene: a line round its cards, its name, how many and how long at its top.
    A click on the name (its ▾) closes it into its stack; a right-click has the scene's
    menu."""

    def __init__(self, canvas, group):
        super().__init__()
        self.canvas, self.group = canvas, group
        self.label = QtWidgets.QGraphicsSimpleTextItem(self)
        self.label.setToolTip(TX.tr("Close the scene into one card, to move it about the cut"))
        self.setZValue(-0.5)

    def lay(self, cards):
        t = self.canvas.ctx.theme
        r = QtCore.QRectF()
        for c in cards:
            r = r.united(c.mapRectToScene(c.body()))
        r = r.adjusted(-14, -24, 14, 14)
        path = QtGui.QPainterPath()
        path.addRoundedRect(r, float(t.size("radius_l")) + 4, float(t.size("radius_l")) + 4)
        self.setPath(path)
        self.setPen(QtGui.QPen(t.color("marks"), 1.5))
        self.setBrush(t.color("marks", 18))
        items = [c for c in cards if c.entry["kind"] == "item"]
        self.label.setText(f"\u25be Scene {self.group['name']} · {len(items)} card{'s' if len(items) != 1 else ''} · "
                           f"{self.canvas.length_text(self.group['end'] - self.group['start'])}")
        self.label.setFont(self.canvas.ctx.font("small"))
        self.label.setBrush(t.color("marks"))
        self.label.setPos(r.left() + 12, r.top() + 4)

    def on_name(self, at):
        return self.label.sceneBoundingRect().adjusted(-6, -6, 6, 6).contains(at)

    def mousePressEvent(self, e):
        if e.button() == QtCore.Qt.MouseButton.LeftButton and self.on_name(e.scenePos()):
            self.canvas.fold(self.group["key"], True)
            e.accept()
            return
        super().mousePressEvent(e)


class Stack(QtWidgets.QGraphicsObject):
    """A closed scene: one card standing for all of it, a card's size, its first card's
    picture (or its billboard), its name, how many cards and how long. Alt+dragged it comes out of the flow
    and goes into the cut where let go (the place lit); a plain drag only places it; its
    ▸ or a double-click opens it again. A green ring round it while the record monitor's
    playhead is in the scene."""

    def __init__(self, canvas, group, thumb, w, h):
        super().__init__()
        self.canvas, self.group, self.thumb = canvas, group, thumb
        self.W, self.H = float(w), float(h)
        self.setFlag(QtWidgets.QGraphicsItem.GraphicsItemFlag.ItemIsMovable, True)
        self.setFlag(QtWidgets.QGraphicsItem.GraphicsItemFlag.ItemIsSelectable, True)
        self.setFlag(QtWidgets.QGraphicsItem.GraphicsItemFlag.ItemSendsGeometryChanges, True)
        self.setCursor(QtCore.Qt.CursorShape.OpenHandCursor)
        self.setZValue(1)
        self.entry = {"kind": "stack", "key": f"scene:{group['key']}", "start": group["start"], "dur": group["end"] - group["start"]}

    def width(self):
        return self.W

    def body(self):
        return QtCore.QRectF(0, 0, self.W, self.H)

    def boundingRect(self):
        return QtCore.QRectF(-4, -4, self.W + 16, self.H + 16)

    def anchor(self):
        return self.mapToScene(self.body().center())

    def paint(self, p, _opt, _w=None):
        t = self.canvas.ctx.theme
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing, True)
        rad = float(t.size("radius_l"))
        for k in (2, 1):  # the cards beneath it, fanned
            p.setPen(QtGui.QPen(t.color("marks"), 1))
            p.setBrush(t.color("raised"))
            p.drawRoundedRect(self.body().translated(5 * k, 5 * k), rad, rad)
        p.setPen(QtGui.QPen(t.color("selected") if self.isSelected() else t.color("marks"), 2 if self.isSelected() else 1.5))
        p.setBrush(t.color("raised"))
        p.drawRoundedRect(self.body(), rad, rad)
        from .canvas import LABEL_H, THUMB_H, paint_now
        if self.canvas.now is self:
            paint_now(p, t, self.body())
        pic = QtCore.QRectF(4, 4, self.W - 8, THUMB_H)
        board = self.canvas.board_look(self.group)
        if board is not None:  # its billboard in place of its picture
            p.save()
            clip = QtGui.QPainterPath()
            clip.addRoundedRect(pic, rad / 2, rad / 2)
            p.setClipPath(clip)
            BB.draw(p, pic, board["text"], self.canvas.ctx.font("small"), color=board["color"],
                    image=board["picture"].toImage() if board["picture"] is not None else None)
            p.restore()
        elif self.thumb is not None:
            p.save()
            clip = QtGui.QPainterPath()
            clip.addRoundedRect(pic, rad / 2, rad / 2)
            p.setClipPath(clip)
            p.drawPixmap(pic, self.thumb, QtCore.QRectF(self.thumb.rect()))
            p.restore()
        else:
            p.fillRect(pic, t.color("sunken"))
        # How many cards, a chip over the picture's foot, as a card's badges are.
        n = sum(1 for i in self.group["members"] if self.canvas.entries[i]["kind"] == "item")
        p.setFont(self.canvas.ctx.font("small"))
        fm = QtGui.QFontMetricsF(p.font())
        chip = f"{n} card{'s' if n != 1 else ''}"
        r = QtCore.QRectF(pic.left() + 4, pic.bottom() - fm.height() - 6, fm.horizontalAdvance(chip) + 10, fm.height() + 2)
        p.setPen(QtCore.Qt.PenStyle.NoPen)
        p.setBrush(t.color("sunken", 200))
        p.drawRoundedRect(r, float(t.size("radius_s")), float(t.size("radius_s")))
        p.setPen(t.color("text"))
        p.drawText(r, int(QtCore.Qt.AlignmentFlag.AlignCenter), chip)
        # Its name after its ▸, and its length, where a card's are.
        ty = self.H - LABEL_H + 2
        length = self.canvas.length_text(self.entry["dur"])
        lw = fm.horizontalAdvance(length)
        p.setPen(t.color("text_dim"))
        p.drawText(QtCore.QRectF(self.W - lw - 6, ty, lw, LABEL_H - 4), int(QtCore.Qt.AlignmentFlag.AlignVCenter), length)
        p.setPen(t.color("marks"))
        p.drawText(self.opener(), int(QtCore.Qt.AlignmentFlag.AlignCenter), "\u25b8")
        p.setPen(t.color("text"))
        name_w = max(0.0, self.W - lw - 16 - self.opener().right())
        p.drawText(QtCore.QRectF(self.opener().right() + 2, ty, name_w, LABEL_H - 4), int(QtCore.Qt.AlignmentFlag.AlignVCenter),
                   fm.elidedText(TX.tr("Scene {name}", name=self.group['name']), QtCore.Qt.TextElideMode.ElideRight, name_w))

    def opener(self):
        """Its ▸: a click opens the scene."""
        from .canvas import LABEL_H
        return QtCore.QRectF(2, self.H - LABEL_H + 2, 16, LABEL_H - 4)

    def itemChange(self, change, value):
        if change == QtWidgets.QGraphicsItem.GraphicsItemChange.ItemPositionHasChanged and not self.canvas.placing:
            self.canvas.thread_moved()
        elif change == QtWidgets.QGraphicsItem.GraphicsItemChange.ItemSelectedHasChanged:
            QtCore.QTimer.singleShot(0, self.canvas.chosen_changed)  # chosen with the timeline, as a card is
        return super().itemChange(change, value)

    def mousePressEvent(self, e):
        if e.button() == QtCore.Qt.MouseButton.LeftButton and self.opener().adjusted(-4, -4, 4, 4).contains(e.pos()):
            self.canvas.fold(self.group["key"], False)
            e.accept()
            return
        self.pressed_at = self.pos()
        self.cancelled = False
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e):
        if getattr(self, "cancelled", False):  # Esc during an Alt+drag
            e.accept()
            return
        super().mouseMoveEvent(e)
        self.canvas.dragging(self)

    def mouseReleaseEvent(self, e):
        super().mouseReleaseEvent(e)
        if getattr(self, "cancelled", False):
            self.cancelled = False
            return
        moved = (self.pos() - getattr(self, "pressed_at", self.pos())).manhattanLength() > 3
        self.canvas.stack_released(self, moved)

    def mouseDoubleClickEvent(self, e):
        self.canvas.fold(self.group["key"], False)
        e.accept()
