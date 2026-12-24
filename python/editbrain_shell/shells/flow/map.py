"""Flow's canvas map (docs/second-shells.md, Flow): the whole canvas in small over a corner
of it, as a bin's map is over its frames. The cards and closed scenes as tiles (their
pictures where big enough to make out), the thread faint through them, the part in view
marked. Click or drag in it to look elsewhere; drag its free corner to size it; drag its
edge to another corner, where it sticks. One setting for every sequence (`flow.map`)."""

from PySide6 import QtCore, QtGui, QtWidgets
from editbrain import text as TX

MAP = "flow.map"  # preference: {"on", "corner" ("br", "bl", "tr", "tl"), "width" pixels}
MAP_WIDTH = (120, 600, 240)  # its narrowest, widest and first width, pixels


def map_pref(engine):
    v = engine.preferences(MAP).get(MAP)
    v = v if isinstance(v, dict) else {}
    return {"on": bool(v.get("on", False)), "corner": v.get("corner") if v.get("corner") in ("br", "bl", "tr", "tl") else "br",
            "width": max(MAP_WIDTH[0], min(MAP_WIDTH[1], int(v.get("width") or MAP_WIDTH[2])))}


def keep(engine, **change):
    v = dict(engine.preferences(MAP).get(MAP) or {})
    v.update(change)
    engine.set_preference(MAP, v)


class CanvasMap(QtWidgets.QWidget):
    EDGE = 7  # the band around it that moves it
    PICTURE_W = 14  # a tile at least this wide shows its picture

    def __init__(self, canvas):
        super().__init__(canvas.view)
        self.canvas = canvas
        self.view = canvas.view
        self.drag = None  # ("look",) | ("size", start pos, start width) | ("move",)
        self.setMouseTracking(True)
        self.setToolTip(TX.tr("The canvas in small: click or drag to look there; drag its corner to size it, its edge to move it"))
        self.hide()

    def pref(self):
        return map_pref(self.canvas.ctx.engine)

    def sync(self):
        """Shown or not, in its corner, as the preference says."""
        on = self.pref()["on"] and bool(self.canvas.units())
        self.setVisible(on)
        if on:
            self.resize_to(self.pref()["width"])
            self.raise_()
            self.update()

    def world(self):
        """The canvas's whole extent, in scene points: the cards and what is in view."""
        r = self.shown()
        for u in self.canvas.units():
            r = r.united(u.mapRectToScene(u.body()))
        return r.adjusted(-20, -20, 20, 20)

    def shown(self):
        return self.view.mapToScene(self.view.viewport().rect()).boundingRect()

    def inner(self):
        return QtCore.QRectF(self.rect()).adjusted(self.EDGE, self.EDGE, -self.EDGE, -self.EDGE)

    def scale(self):
        """Scene points to map pixels: (factor, the world's top left, its place in the map)."""
        wd, inn = self.world(), self.inner()
        k = min(inn.width() / max(wd.width(), 1.0), inn.height() / max(wd.height(), 1.0))
        return k, wd.topLeft(), QtCore.QPointF(inn.x() + (inn.width() - wd.width() * k) / 2, inn.y() + (inn.height() - wd.height() * k) / 2)

    def to_map(self, r, scale=None):
        k, w0, o = scale or self.scale()
        return QtCore.QRectF(o.x() + (r.x() - w0.x()) * k, o.y() + (r.y() - w0.y()) * k, max(2.0, r.width() * k), max(2.0, r.height() * k))

    def paintEvent(self, _e):
        cv = self.canvas
        t = cv.ctx.theme
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        p.setPen(QtGui.QPen(t.color("edge"), 1))
        p.setBrush(t.color("window", 235))
        rad = float(t.size("radius_m"))
        p.drawRoundedRect(QtCore.QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), rad, rad)
        k, w0, o = self.scale()
        p.save()
        p.translate(o)
        p.scale(k, k)
        p.translate(-w0)
        pen = QtGui.QPen(t.color("thread", 160), 1.5 / max(k, 0.01))
        p.setPen(pen)
        p.setBrush(QtCore.Qt.BrushStyle.NoBrush)
        p.drawPath(cv.thread.path())
        p.restore()
        sc = (k, w0, o)  # worked out once: it goes through every card
        for u in cv.units():
            box = self.to_map(u.mapRectToScene(u.body()), sc)
            stack = u.entry["kind"] == "stack"
            thumb = getattr(u, "thumb", None)
            board = cv.board_look(u.group) if stack else None
            if board is not None:  # a closed scene's billboard: its color, or its clip's picture
                thumb = board["picture"]
            if board is not None and board["color"] is not None:
                p.fillRect(box, QtGui.QColor(board["color"]))
            elif thumb is not None and box.width() >= self.PICTURE_W:
                p.drawPixmap(box, thumb, QtCore.QRectF(thumb.rect()))
            else:
                p.setPen(QtCore.Qt.PenStyle.NoPen)
                p.setBrush(t.color("line_strong") if u.entry["kind"] == "gap" else t.color("raised"))
                p.drawRect(box)
            if u.isSelected() or stack:
                p.setPen(QtGui.QPen(t.color("selected") if u.isSelected() else t.color("marks"), 1.5))
                p.setBrush(QtCore.Qt.BrushStyle.NoBrush)
                p.drawRect(box.adjusted(-1, -1, 1, 1))
            if u is cv.now:  # where the record monitor's playhead is
                p.setPen(QtGui.QPen(t.color("playing"), 2))
                p.setBrush(QtCore.Qt.BrushStyle.NoBrush)
                p.drawRect(box.adjusted(-1.5, -1.5, 1.5, 1.5))
        look = self.to_map(self.shown(), sc)
        p.setPen(QtGui.QPen(t.color("focus"), 1.5))
        p.setBrush(t.color("focus", 40))
        p.drawRect(look)
        p.setPen(QtCore.Qt.PenStyle.NoPen)
        p.setBrush(t.color("text_dim"))
        p.drawPolygon(self.grip())

    def grip(self):
        """The corner that sizes it: the one away from the corner it sticks to."""
        r = QtCore.QRectF(self.rect())
        corner = self.pref()["corner"]
        x = r.left() + 1 if corner[1] == "r" else r.right() - 1
        y = r.top() + 1 if corner[0] == "b" else r.bottom() - 1
        dx = 9 if corner[1] == "r" else -9
        dy = 9 if corner[0] == "b" else -9
        return QtGui.QPolygonF([QtCore.QPointF(x, y), QtCore.QPointF(x + dx, y), QtCore.QPointF(x, y + dy)])

    def look_at(self, pos):
        """The view centered on the canvas point under map point `pos`."""
        k, w0, o = self.scale()
        c = (QtCore.QPointF(pos) - o) / k + w0
        self.view.centerOn(c)
        self.update()

    def mousePressEvent(self, e):
        if e.button() != QtCore.Qt.MouseButton.LeftButton:
            return
        pos = e.position()
        if self.grip().boundingRect().adjusted(-4, -4, 4, 4).contains(pos):
            self.drag = ("size", e.globalPosition(), self.width())
        elif not self.inner().contains(pos):
            self.drag = ("move",)
        else:
            self.drag = ("look",)
            self.look_at(pos)
        e.accept()

    def mouseMoveEvent(self, e):
        pos = e.position()
        if self.drag is None:
            grip = self.grip().boundingRect().adjusted(-4, -4, 4, 4).contains(pos)
            corner = self.pref()["corner"]
            diag = QtCore.Qt.CursorShape.SizeFDiagCursor if corner in ("br", "tl") else QtCore.Qt.CursorShape.SizeBDiagCursor
            self.setCursor(diag if grip else QtCore.Qt.CursorShape.SizeAllCursor if not self.inner().contains(pos) else QtCore.Qt.CursorShape.PointingHandCursor)
            return
        if self.drag[0] == "look":
            self.look_at(pos)
        elif self.drag[0] == "size":
            dx = e.globalPosition().x() - self.drag[1].x()
            self.resize_to(self.drag[2] + (-dx if self.pref()["corner"][1] == "r" else dx))
        e.accept()

    def mouseReleaseEvent(self, e):
        d, self.drag = self.drag, None
        if d and d[0] == "move":
            vp = self.view.viewport().geometry()
            at = self.view.mapFromGlobal(e.globalPosition().toPoint())
            keep(self.canvas.ctx.engine, corner=("t" if at.y() < vp.center().y() else "b") + ("l" if at.x() < vp.center().x() else "r"))
            self.sync()
        elif d and d[0] == "size":
            keep(self.canvas.ctx.engine, width=self.width())
        e.accept()

    def resize_to(self, w):
        """Sized as dragged, shown at once; kept when let go. As tall as the canvas's shape
        asks, from a third of its width to one and a half times."""
        w = int(max(MAP_WIDTH[0], min(MAP_WIDTH[1], w)))
        corner = self.pref()["corner"]
        vp = self.view.viewport().geometry()
        w = min(w, max(60, vp.width() - 16))
        wd = self.world()
        h = max(40, min(int(w * max(0.33, min(1.5, wd.height() / max(1.0, wd.width())))), vp.height() - 16))
        x = vp.left() + 6 if corner[1] == "l" else vp.right() - w - 5
        y = vp.top() + 6 if corner[0] == "t" else vp.bottom() - h - 5
        self.setGeometry(x, y, w, h)
