"""Flow's canvas: the record monitor's sequence as cards joined by a thread in cut order.

The thread is the order, never time: nothing timed is drawn along it. A gap in the
sequence is an empty card with its length. Each card in the cut carries a thin band,
its whole clip with the stretch this piece uses lit.

Where the cards are is the sequence's own view value (`flow.places`, by item id: a trim
or a move keeps an item's id), so it travels with the project. The first time a
sequence opens here its cards wrap into rows in cut order, like lines of text; after
that they stay where they were put.

A plain drag only places a card, wherever it is let go. Dragged with Alt held (Option on
a Mac) it comes out of the flow: its wires let go, the thread joins its neighbours, and
the place in the cut nearest it is lit as it moves; let go, it goes into the cut there
(Esc, or letting go where it was, puts it back). Or its knot, the small ring under it
where the thread is tied, is dragged off and let go on the thread between two other
cards: the card moves there in the cut and stays where it is on the canvas. Either way
the piece and the sound cut with it (on its other tracks, the same start and length)
move as one undo step. A click puts the record monitor on the piece.

Beside the cut is a working set the editor chooses: clips dragged in from a bin (their
marked stretch, else all of them) or from the source monitor (its marks), loose cards
kept with the sequence too (`flow.working`). A loose card let go on the thread between
two cards is inserted there; on a card in the cut, it replaces that piece at the same
length, from its own in; on a gap's empty card, it fills the gap. Each is one undo step,
and the card is then the cut's.

How footage is used: a faint dashed line joins cards cut from the same clip, and a chosen
card's source opens under it, its whole clip as a bar with the stretches this cut uses
and those other sequences use (the sequences GetMediaUse names, read then). A card says
"N layers" when pictures lie over it on tracks above, and "sound" when its sound was cut
with it.

Layers over a shot: stacked (a "N layers" badge on its card), or as threads, each
picture track above the cut's a thread of its own above the cards, its cards over the
pieces they lie on, a dotted tie down to each.

The shelf along the canvas's foot is the working set too: it stays in view as the
canvas scrolls, its cards in a row. A card dropped on it goes onto it; one dragged off
it is loose on the canvas. Clips and Find's results dropped on it go onto it.

A click on the thread between two cards chooses that join: the record monitor goes to
the cut. A double-click there goes into trim mode, Classic's own (the timeline is on a
page of its own), with the same keys; the monitors show the join's two sides, and a band
round the two cards says trim mode is on.

Scenes (scenes.py): the cut's cards grouped by scene, outlined and named; a double-click
on a scene's name folds it into one stack, and a stack dragged onto the thread moves the
whole scene in the cut.

Sound is hidden until asked for: a click on a card's "sound" badge opens every sound
track under it, music included, each with its waveform; another click closes it again.
Nowhere else on the canvas is sound or music drawn."""

import bisect
import math

from PySide6 import QtCore, QtGui, QtWidgets

from editbrain import registry
from editbrain import text as TX

from ... import controls as C
from . import find as FIND
from . import map as MAPS
from . import scenes as SC
from ... import billboards as BB

KIND = "flow.canvas"
PLACES = "flow.places"  # the sequence's view value: {item id (or "gap:<id before>"): [x, y]}
WORKING = "flow.working"  # the sequence's view value: [{"key", "clip", "in", "dur", "x", "y"}], the loose cards
JOINTS = "flow.joints"  # the sequence's view value: {"<card before>><card after>": [[x, y], ...]}, the thread's joints between them
DIRECTION = "flow.direction"  # the sequence's view value: "ltr", "rtl", "ttb" or "btt", how the cards are laid out
WRAP = "flow.wrap"  # the sequence's view value: false, laid out as one long row (column); else wrapped at the canvas's edge
SCOPE = "flow.scope"  # the sequence's view value: "scenes" (every scene kept closed), "shots" (every one open), or "" (as chosen one by one)
ROOMY = "flow.roomy"  # preference: true, tidying leaves a card's room between cards (every sequence)
TIDIED = "flow.tidied"  # the sequence's view value: true while the canvas is as Tidy left it, laid out again after each edit to the cut
DIRECTIONS = [("ltr", TX.tr_later("Left to right")), ("rtl", TX.tr_later("Right to left")), ("ttb", TX.tr_later("Top to bottom")), ("btt", TX.tr_later("Bottom to top"))]
SOURCE_MIME = "application/x-editbrain-source"  # as kinds/monitor.py: the source monitor's clip
OBJECTS_MIME = "application/x-editbrain-objects"  # as kinds/monitor.py: clips and sequences from a bin
F = 705600000  # flicks a second
CARD_W, THUMB_H, LABEL_H, BAND_H = 160, 90, 22, 5
GAP = 28  # between cards as they are first laid out
NEAR = 22  # how near the thread a drop counts as on it, in scene points
PER_SECOND = 60  # a card's width per second of the piece, cards by length


def pair(a, b):
    """The key of the join between two cards (closed scenes): its joints belong to that
    pair, and go when the cut joins them no more."""
    return f"{a.entry['key']}>{b.entry['key']}"


def card_height():
    return THUMB_H + LABEL_H + BAND_H + 8


def flow_positions(items, x0, y0, direction="ltr", room=None, across=None, gap=GAP):
    """{key: [x, y]} for `items` [(key, width, height)] in order from (x0, y0): along a
    row (ltr, rtl) or a column (ttb, btt), a new one after `across` of them or when the
    next would pass `room` (the length a row or column has), as lines of text; `gap`
    between one and the next along its line. Right to left and bottom to top run the
    other way within the room (else the longest line)."""
    horizontal = direction in ("ltr", "rtl")
    lines = [[]]
    for key, w, h in items:
        size, cross = (w, h) if horizontal else (h, w)
        line = lines[-1]
        used = sum(sz for _, sz, _ in line) + gap * len(line)
        if line and ((across and len(line) >= across) or (room and used + size > room)):
            lines.append([])
            line = lines[-1]
        line.append((key, size, cross))
    longest = max((sum(sz for _, sz, _ in ln) + gap * (len(ln) - 1) for ln in lines if ln), default=0)
    span = room if room else longest
    out, at = {}, 0.0
    for ln in lines:
        along = 0.0
        for key, size, _ in ln:
            a = along if direction in ("ltr", "ttb") else span - along - size
            out[key] = [round(x0 + a), round(y0 + at)] if horizontal else [round(x0 + at), round(y0 + a)]
            along += size + gap
        at += max((c for _, _, c in ln), default=0) + GAP * 2
    return out


def facing(rect, toward):
    """Where a line to `toward` leaves `rect` (scene points): the middle of the side
    facing it, and that side's outward direction."""
    c = rect.center()
    d = toward - c
    if abs(d.x()) * rect.height() >= abs(d.y()) * rect.width():
        right = d.x() >= 0
        return QtCore.QPointF(rect.right() if right else rect.left(), c.y()), QtCore.QPointF(1 if right else -1, 0)
    down = d.y() >= 0
    return QtCore.QPointF(c.x(), rect.bottom() if down else rect.top()), QtCore.QPointF(0, 1 if down else -1)


def wire(a_rect, b_rect, joints=()):
    """The path from one card to the next: out of the side of `a_rect` facing the next
    point, through the joints, into the side of `b_rect` facing the last, curving out of
    and into each side."""
    pts = [QtCore.QPointF(x, y) for x, y in joints]
    p0, n0 = facing(a_rect, pts[0] if pts else b_rect.center())
    p1, n1 = facing(b_rect, pts[-1] if pts else a_rect.center())
    path = QtGui.QPainterPath(p0)
    if not pts:
        h = max(24.0, math.hypot(p1.x() - p0.x(), p1.y() - p0.y()) / 3)
        path.cubicTo(p0 + n0 * h, p1 + n1 * h, p1)
        return path
    h = max(24.0, math.hypot(pts[0].x() - p0.x(), pts[0].y() - p0.y()) / 3)
    path.cubicTo(p0 + n0 * h, pts[0], pts[0])
    for q in pts[1:]:
        path.lineTo(q)
    h = max(24.0, math.hypot(p1.x() - pts[-1].x(), p1.y() - pts[-1].y()) / 3)
    path.cubicTo(pts[-1], p1 + n1 * h, p1)
    return path


def near(path, point, within=NEAR):
    """`point` within `within` of the line `path` draws."""
    st = QtGui.QPainterPathStroker()
    st.setWidth(within * 2)
    return st.createStroke(path).contains(point)


class Link(QtWidgets.QGraphicsPathItem):
    """A faint dashed line joining two cards cut from one clip: hovered, it says why it is
    there."""

    def shape(self):
        st = QtGui.QPainterPathStroker()
        st.setWidth(10)
        return st.createStroke(self.path())


class Joint(QtWidgets.QGraphicsEllipseItem):
    """A joint in the thread between two cards: dragged, the wire follows; Alt+double-click
    (or its right-click) takes it away."""

    R = 5.0

    def __init__(self, canvas, key, n):
        super().__init__(-self.R, -self.R, 2 * self.R, 2 * self.R)
        self.canvas, self.key, self.n = canvas, key, n
        self.setZValue(2.6)
        self.setFlag(QtWidgets.QGraphicsItem.GraphicsItemFlag.ItemIsMovable, True)
        self.setFlag(QtWidgets.QGraphicsItem.GraphicsItemFlag.ItemSendsGeometryChanges, True)
        self.setCursor(QtCore.Qt.CursorShape.SizeAllCursor)
        self.setToolTip(TX.tr("A joint in the thread: drag it to route the wire; Alt+double-click to take it away"))

    def itemChange(self, change, value):
        if change == QtWidgets.QGraphicsItem.GraphicsItemChange.ItemPositionHasChanged and not self.canvas.placing:
            pts = self.canvas.joints.get(self.key)
            if pts is not None and self.n < len(pts):
                pts[self.n] = [round(self.x()), round(self.y())]
                self.canvas.thread_moved()
        return super().itemChange(change, value)

    def mouseReleaseEvent(self, e):
        super().mouseReleaseEvent(e)
        self.canvas.untidy()
        self.canvas.keep_joints()
        self.canvas.commit(TX.tr_later("Move a joint"))


def paint_now(p, t, body):
    """The ring round the card (closed scene) the record monitor's playhead is in."""
    rad = float(t.size("radius_l")) + 2
    p.setPen(QtGui.QPen(t.color("playing"), 3))
    p.setBrush(QtCore.Qt.BrushStyle.NoBrush)
    p.drawRoundedRect(body.adjusted(-2, -2, 2, 2), rad, rad)


class Card(QtWidgets.QGraphicsObject):
    """One piece of the cut (or a gap): its picture, name, length and band. A green ring
    round the one the record monitor's playhead is in."""

    def __init__(self, canvas, entry):
        super().__init__()
        self.canvas, self.entry = canvas, entry
        self.thumb = None
        self.setFlag(QtWidgets.QGraphicsItem.GraphicsItemFlag.ItemIsMovable, True)
        self.setFlag(QtWidgets.QGraphicsItem.GraphicsItemFlag.ItemIsSelectable, True)
        self.setFlag(QtWidgets.QGraphicsItem.GraphicsItemFlag.ItemSendsGeometryChanges, True)
        self.setCursor(QtCore.Qt.CursorShape.OpenHandCursor)
        self.setZValue(1)

    def width(self):
        if self.canvas.by_length and self.entry["kind"] != "loose":
            return max(48.0, min(640.0, self.entry["dur"] / F * PER_SECOND))
        return float(CARD_W)

    def boundingRect(self):
        return QtCore.QRectF(-12, -12, self.width() + 24, card_height() + 24)

    def body(self):
        return QtCore.QRectF(0, 0, self.width(), card_height())

    def paint(self, p, _opt, _w=None):
        t = self.canvas.ctx.theme
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing, True)
        r = self.body()
        rad = float(t.size("radius_l"))
        gap = self.entry["kind"] == "gap"
        chosen = self.isSelected()
        if gap:
            p.setBrush(QtGui.QBrush(t.color("line"), QtCore.Qt.BrushStyle.BDiagPattern))
            p.setPen(QtGui.QPen(t.color("line_strong"), 1.5, QtCore.Qt.PenStyle.DashLine))
            p.drawRoundedRect(r, rad, rad)
        else:
            p.setPen(QtGui.QPen(t.color("selected"), 2) if chosen else QtCore.Qt.PenStyle.NoPen)
            p.setBrush(t.color("raised"))
            p.drawRoundedRect(r, rad, rad)
            pic = QtCore.QRectF(4, 4, r.width() - 8, THUMB_H)
            if self.thumb is not None:
                p.save()
                clip = QtGui.QPainterPath()
                clip.addRoundedRect(pic, rad / 2, rad / 2)
                p.setClipPath(clip)
                p.drawPixmap(pic, self.thumb, QtCore.QRectF(self.thumb.rect()))
                p.restore()
            else:
                p.fillRect(pic, t.color("sunken"))
            band = QtCore.QRectF(4, 4 + THUMB_H + 3, r.width() - 8, BAND_H)
            p.setPen(QtCore.Qt.PenStyle.NoPen)
            p.setBrush(t.color("sunken"))
            p.drawRoundedRect(band, BAND_H / 2, BAND_H / 2)
            length = self.entry.get("clip_length") or 0
            if length > 0:
                a = band.left() + band.width() * max(0.0, self.entry["source_in"] / length)
                b = band.left() + band.width() * min(1.0, (self.entry["source_in"] + self.entry["dur"]) / length)
                p.setBrush(t.color("thread"))
                p.drawRoundedRect(QtCore.QRectF(a, band.top(), max(2.0, b - a), BAND_H), BAND_H / 2, BAND_H / 2)
            self.paint_badges(p, t, pic)
        if self.canvas.now is self:
            paint_now(p, t, r)
        # Its name and length.
        p.setFont(self.canvas.ctx.font("small"))
        fm = QtGui.QFontMetricsF(p.font())
        ty = card_height() - LABEL_H + 2
        length = self.canvas.length_text(self.entry["dur"])
        lw = fm.horizontalAdvance(length)
        p.setPen(t.color("text_dim"))
        p.drawText(QtCore.QRectF(r.width() - lw - 6, ty, lw, LABEL_H - 4), int(QtCore.Qt.AlignmentFlag.AlignVCenter), length)
        name = TX.tr("Gap") if gap else self.entry.get("name") or "?"
        p.setPen(t.color("text"))
        p.drawText(QtCore.QRectF(6, ty, max(0.0, r.width() - lw - 16), LABEL_H - 4), int(QtCore.Qt.AlignmentFlag.AlignVCenter),
                   fm.elidedText(name, QtCore.Qt.TextElideMode.ElideRight, max(0.0, r.width() - lw - 16)))
        if self.entry["kind"] == "loose":
            return  # not in the cut: no number
        # Its number in the cut.
        d = 20.0
        dot = QtCore.QRectF(-d / 2 + 2, -d / 2 + 2, d, d)
        p.setPen(QtCore.Qt.PenStyle.NoPen)
        p.setBrush(t.color("thread"))
        p.drawEllipse(dot)
        p.setPen(t.color("window"))
        p.setFont(self.canvas.ctx.font("small"))
        p.drawText(dot, int(QtCore.Qt.AlignmentFlag.AlignCenter), str(self.entry["no"]))

    def paint_badges(self, p, t, pic):
        """Chips over the foot of its picture: the layers over it, its sound."""
        chips = []
        if self.entry.get("layers"):
            chips.append(f"{self.entry['layers']} layer{'s' if self.entry['layers'] > 1 else ''}")
        if self.entry.get("sound"):
            chips.append("sound")
        if not chips:
            return
        p.setFont(self.canvas.ctx.font("small"))
        fm = QtGui.QFontMetricsF(p.font())
        x = pic.left() + 4
        self.chip_rects = {}
        for text in chips:
            w = fm.horizontalAdvance(text) + 10
            r = QtCore.QRectF(x, pic.bottom() - fm.height() - 6, w, fm.height() + 2)
            p.setPen(QtCore.Qt.PenStyle.NoPen)
            p.setBrush(t.color("sunken", 200))
            p.drawRoundedRect(r, float(t.size("radius_s")), float(t.size("radius_s")))
            p.setPen(t.color("text"))
            p.drawText(r, int(QtCore.Qt.AlignmentFlag.AlignCenter), text + (" ▾" if text == "sound" and self.entry["key"] in self.canvas.sounds else ""))
            self.chip_rects[text] = r
            x += w + 4

    def anchor(self):
        """Where the thread meets it: its middle, in scene points."""
        return self.mapToScene(self.body().center())

    def itemChange(self, change, value):
        if change == QtWidgets.QGraphicsItem.GraphicsItemChange.ItemPositionHasChanged:
            if self.entry["kind"] != "layer" and not self.canvas.placing:  # a layer's card is laid by the pieces it lies on
                self.canvas.thread_moved()
        elif change == QtWidgets.QGraphicsItem.GraphicsItemChange.ItemSelectedHasChanged:
            QtCore.QTimer.singleShot(0, self.canvas.chosen_changed)
        return super().itemChange(change, value)

    def mousePressEvent(self, e):
        r = getattr(self, "chip_rects", {}).get("sound")
        if r is not None and r.contains(e.pos()) and e.button() == QtCore.Qt.MouseButton.LeftButton:
            self.canvas.toggle_sound(self)
            e.accept()
            return
        self.pressed_at = self.pos()
        self.cancelled = False
        self.setCursor(QtCore.Qt.CursorShape.ClosedHandCursor)
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e):
        if getattr(self, "cancelled", False):  # Esc during an Alt+drag: back, and held there
            e.accept()
            return
        super().mouseMoveEvent(e)
        self.canvas.dragging(self)

    def mouseReleaseEvent(self, e):
        super().mouseReleaseEvent(e)
        self.setCursor(QtCore.Qt.CursorShape.OpenHandCursor)
        if getattr(self, "cancelled", False):
            self.cancelled = False
            return
        moved = (self.pos() - getattr(self, "pressed_at", self.pos())).manhattanLength() > 3
        self.canvas.released(self, moved)


class Knot(QtWidgets.QGraphicsEllipseItem):
    """Where the thread is tied to a card: dragged off and let go on the thread between
    two other cards, the card moves there in the cut (re-tying the thread)."""

    R = 6.0

    def __init__(self, canvas, card):
        super().__init__(-self.R, -self.R, 2 * self.R, 2 * self.R)
        self.canvas, self.card = canvas, card
        self.setZValue(2.5)
        self.setCursor(QtCore.Qt.CursorShape.OpenHandCursor)
        self.setToolTip(TX.tr("Drag onto the thread between two other cards to move this one there in the cut"))
        self.pull = None

    def mousePressEvent(self, e):
        if e.button() == QtCore.Qt.MouseButton.LeftButton:
            t = self.canvas.ctx.theme
            pen = QtGui.QPen(t.color("thread"), 2, QtCore.Qt.PenStyle.DashLine)
            self.pull = self.canvas.scene.addLine(QtCore.QLineF(self.scenePos(), self.scenePos()), pen)
            self.pull.setZValue(2.4)
            e.accept()
        else:
            super().mousePressEvent(e)

    def mouseMoveEvent(self, e):
        if self.pull is not None:
            self.pull.setLine(QtCore.QLineF(self.scenePos(), e.scenePos()))

    def mouseReleaseEvent(self, e):
        if self.pull is not None:
            self.canvas.scene.removeItem(self.pull)
            self.pull = None
            self.canvas.retie(self.card, e.scenePos())


def other_uses(e, en, seq):
    """The other sequences of the project using card entry `en`'s clip, and where in it
    (those GetMediaUse names, each read for it): [{"name", "ranges", "here": False}]."""
    out = []
    use = e.media_use([en["media"]]).get(en["media"]) or []
    names = next((u.get("sequences") or [] for u in use if u.get("open")), [])
    ids = {s["name"]: s["id"] for s in e.sequence_names()} if names else {}
    for name in names:
        sid = ids.get(name)
        if not sid or sid == seq:
            continue
        ranges = [(it.get("source_in", 0), it["dur"]) for t in (e.timeline(sid).get("tracks") or []) if t.get("kind") == "Video"
                  for it in (t.get("items") or []) if (it.get("source") or {}).get("Clip", {}).get("clip") == en["clip"]]
        if ranges:
            out.append({"name": name, "ranges": ranges, "here": False})
    return out


class Uses(QtWidgets.QGraphicsObject):
    """A chosen card's source, opened under it: the whole clip as a bar, the stretches
    this cut uses lit, those other sequences use striped, and a row for each."""

    W = 330.0

    def __init__(self, canvas, card, rows):
        super().__init__()
        self.canvas, self.card, self.rows = canvas, card, rows
        self.looking = False  # the other sequences' uses still being asked for: a dim row says so
        self.setZValue(5)

    def height(self):
        fm = QtGui.QFontMetricsF(self.canvas.ctx.font("small"))
        return 16 + fm.height() + 28 + (len(self.rows) + self.looking) * (fm.height() + 4)

    def found(self, rows):
        """The other sequences' uses, come: their rows added, the dim row gone."""
        self.prepareGeometryChange()
        self.rows = self.rows + rows
        self.looking = False
        self.update()

    def boundingRect(self):
        return QtCore.QRectF(0, 0, self.W, self.height())

    def paint(self, p, _opt, _w=None):
        t = self.canvas.ctx.theme
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing, True)
        rad = float(t.size("radius_l"))
        p.setPen(QtGui.QPen(t.color("line_strong"), 1))
        p.setBrush(t.color("surface"))
        p.drawRoundedRect(self.boundingRect().adjusted(0.5, 0.5, -0.5, -0.5), rad, rad)
        p.setFont(self.canvas.ctx.font("small"))
        fm = QtGui.QFontMetricsF(p.font())
        en = self.card.entry
        uses = sum(len(r["ranges"]) for r in self.rows)
        p.setPen(t.color("text_dim"))
        p.drawText(QtCore.QRectF(10, 8, self.W - 20, fm.height()), int(QtCore.Qt.AlignmentFlag.AlignLeft),
                   TX.tr("Source · {name} · {length}", name=en.get("name") or "?", length=self.canvas.length_text(en.get("clip_length") or 0)))
        p.drawText(QtCore.QRectF(10, 8, self.W - 20, fm.height()), int(QtCore.Qt.AlignmentFlag.AlignRight), TX.trn("used {n} time", "used {n} times", uses))
        bar = QtCore.QRectF(10, 14 + fm.height(), self.W - 20, 16)
        p.setPen(QtCore.Qt.PenStyle.NoPen)
        p.setBrush(t.color("sunken"))
        p.drawRoundedRect(bar, 4, 4)
        length = en.get("clip_length") or 1
        for r in sorted(self.rows, key=lambda r: r["here"]):  # this cut's drawn last, over the others'
            for a, d in r["ranges"]:
                x0 = bar.left() + bar.width() * max(0.0, a / length)
                x1 = bar.left() + bar.width() * min(1.0, (a + d) / length)
                seg = QtCore.QRectF(x0, bar.top(), max(2.0, x1 - x0), bar.height())
                if r["here"]:
                    p.setBrush(t.color("thread"))
                else:
                    p.setBrush(QtGui.QBrush(t.color("text_dim"), QtCore.Qt.BrushStyle.BDiagPattern))
                p.drawRoundedRect(seg, 3, 3)
        y = bar.bottom() + 8
        for r in self.rows:
            sw = QtCore.QRectF(10, y + 3, 12, fm.height() - 6)
            p.setPen(QtCore.Qt.PenStyle.NoPen)
            p.setBrush(t.color("thread") if r["here"] else QtGui.QBrush(t.color("text_dim"), QtCore.Qt.BrushStyle.BDiagPattern))
            p.drawRect(sw)
            total = self.canvas.length_text(sum(d for _, d in r["ranges"]))
            p.setPen(t.color("text"))
            p.drawText(QtCore.QRectF(28, y, self.W - 90, fm.height()), int(QtCore.Qt.AlignmentFlag.AlignVCenter), r["name"])
            p.setPen(t.color("text_dim"))
            p.drawText(QtCore.QRectF(self.W - 70, y, 60, fm.height()), int(QtCore.Qt.AlignmentFlag.AlignRight | QtCore.Qt.AlignmentFlag.AlignVCenter), total)
            y += fm.height() + 4
        if self.looking:
            p.setPen(t.color("text_dim"))
            p.drawText(QtCore.QRectF(28, y, self.W - 38, fm.height()), int(QtCore.Qt.AlignmentFlag.AlignVCenter), TX.tr("Looking in the other sequences…"))


class Sound(QtWidgets.QGraphicsObject):
    """A card's sound, opened under it: a row for each sound track under the piece, its
    name and its waveform across the piece."""

    W, ROW = 330.0, 30.0

    def __init__(self, canvas, card, rows):
        super().__init__()
        self.canvas, self.card, self.rows = canvas, card, rows  # [(label, mins, maxs)]
        self.setZValue(4)

    def boundingRect(self):
        return QtCore.QRectF(0, 0, self.W, 12 + len(self.rows) * (self.ROW + 4))

    def paint(self, p, _opt, _w=None):
        t = self.canvas.ctx.theme
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing, True)
        rad = float(t.size("radius_l"))
        p.setPen(QtGui.QPen(t.color("line_strong"), 1))
        p.setBrush(t.color("surface"))
        p.drawRoundedRect(self.boundingRect().adjusted(0.5, 0.5, -0.5, -0.5), rad, rad)
        p.setFont(self.canvas.ctx.font("small"))
        y = 6.0
        for label, mins, maxs in self.rows:
            p.setPen(t.color("text_dim"))
            p.drawText(QtCore.QRectF(8, y, 34, self.ROW), int(QtCore.Qt.AlignmentFlag.AlignVCenter), label)
            lane = QtCore.QRectF(44, y, self.W - 52, self.ROW)
            p.setPen(QtCore.Qt.PenStyle.NoPen)
            p.setBrush(t.color("sunken"))
            p.drawRoundedRect(lane, 4, 4)
            if mins:
                mid, half = lane.center().y(), lane.height() / 2 - 2
                n = len(mins)
                poly = [QtCore.QPointF(lane.left() + lane.width() * i / max(1, n - 1), mid - max(0.0, maxs[i]) * half) for i in range(n)]
                poly += [QtCore.QPointF(lane.left() + lane.width() * i / max(1, n - 1), mid - min(0.0, mins[i]) * half) for i in reversed(range(n))]
                p.setBrush(t.color("text_dim"))
                p.drawPolygon(QtGui.QPolygonF(poly))
            y += self.ROW + 4


class View(QtWidgets.QGraphicsView):
    def __init__(self, canvas):
        super().__init__()
        self.canvas = canvas
        self.setAcceptDrops(True)
        self.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing, True)
        self.setDragMode(QtWidgets.QGraphicsView.DragMode.RubberBandDrag)
        self.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        self.setAlignment(QtCore.Qt.AlignmentFlag.AlignLeft | QtCore.Qt.AlignmentFlag.AlignTop)

    def dragEnterEvent(self, e):
        md = e.mimeData()
        if md.hasFormat(OBJECTS_MIME) or md.hasFormat(SOURCE_MIME) or md.hasFormat(FIND.FLOW_TAKE):
            e.acceptProposedAction()
        else:
            super().dragEnterEvent(e)

    def dragMoveEvent(self, e):
        md = e.mimeData()
        if md.hasFormat(OBJECTS_MIME) or md.hasFormat(SOURCE_MIME) or md.hasFormat(FIND.FLOW_TAKE):
            e.acceptProposedAction()
        else:
            super().dragMoveEvent(e)

    def dropEvent(self, e):
        md = e.mimeData()
        at = self.mapToScene(e.position().toPoint())
        if md.hasFormat(FIND.FLOW_TAKE):
            import json
            self.canvas.take_found(json.loads(bytes(md.data(FIND.FLOW_TAKE)).decode()), at)
        elif md.hasFormat(SOURCE_MIME):
            self.canvas.take_in([int(bytes(md.data(SOURCE_MIME)).decode())], at, source=True)
        elif md.hasFormat(OBJECTS_MIME):
            import json
            self.canvas.take_in([int(i) for i in json.loads(bytes(md.data(OBJECTS_MIME)).decode())], at)
        else:
            super().dropEvent(e)
            return
        e.acceptProposedAction()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        fn = getattr(self, "resized", None)
        if fn is not None:
            fn()

    def mousePressEvent(self, e):
        at = self.mapToScene(e.position().toPoint())
        if e.button() == QtCore.Qt.MouseButton.LeftButton and self.itemAt(e.position().toPoint()) in (None, self.canvas.thread):
            j = self.canvas.join_at(at)
            if j is not None:
                self.canvas.choose_join(j)
                e.accept()
                return
        super().mousePressEvent(e)

    def keyPressEvent(self, e):
        if e.key() == QtCore.Qt.Key.Key_Escape and self.canvas.lifting is not None:
            self.canvas.cancel_lift()
            e.accept()
            return
        super().keyPressEvent(e)

    def mouseDoubleClickEvent(self, e):
        at = self.mapToScene(e.position().toPoint())
        if e.modifiers() & QtCore.Qt.KeyboardModifier.AltModifier and e.button() == QtCore.Qt.MouseButton.LeftButton:
            it = self.itemAt(e.position().toPoint())
            if isinstance(it, Joint):
                self.canvas.remove_joint(it.key, it.n)
                e.accept()
                return
            if self.canvas.seg_at(at) is not None:
                self.canvas.add_joint(at)
                e.accept()
                return
        j = self.canvas.join_at(at)
        if j is not None and self.itemAt(e.position().toPoint()) in (None, self.canvas.thread):
            self.canvas.choose_join(j)
            self.canvas.trim_join()
            e.accept()
            return
        super().mouseDoubleClickEvent(e)

    def contextMenuEvent(self, e):
        """A card's, a scene's or a closed scene's right-click; on the bare canvas, the
        panel's own menu (more_menu), as ⋯ gives it."""
        it = self.itemAt(e.pos())
        at = self.mapToScene(e.pos())
        if isinstance(it, Joint):
            self.canvas.joint_menu(it, e.globalPos())
            e.accept()
            return
        while it is not None and not isinstance(it, (Card, SC.Stack, SC.Outline, Knot)):
            it = it.parentItem()
        if isinstance(it, Knot):
            it = it.card
        if (it is None or isinstance(it, SC.Outline)) and self.canvas.seg_at(at) is not None:
            self.canvas.thread_menu(at, e.globalPos())
            e.accept()
            return
        if it is None or (isinstance(it, Card) and it.entry["kind"] == "layer"):
            e.ignore()
            return
        self.canvas.item_menu(it, e.globalPos(), self.mapToScene(e.pos()))
        e.accept()

    def drawBackground(self, p, rect):
        """Its ground, a faint grid of dots."""
        t = self.canvas.ctx.theme
        p.fillRect(rect, t.color("surface"))
        step = 20
        p.setPen(QtGui.QPen(t.color("line"), 1.5))
        x0, y0 = math.floor(rect.left() / step) * step, math.floor(rect.top() / step) * step
        pts = [QtCore.QPointF(x, y) for x in range(int(x0), int(rect.right()) + step, step)
               for y in range(int(y0), int(rect.bottom()) + step, step)]
        if len(pts) < 40000:
            p.drawPoints(pts)


@registry.panel(KIND, "Flow")
class Canvas(registry.Panel):
    """The cut as a thread through cards (docs/help/panels/flow.canvas.md)."""

    # Ctrl+Z and Ctrl+R here undo and redo the canvas's own changes first (flow.undo).
    keys = {"alt+m": "flow.toggle_map", "ctrl+z": "flow.undo", "ctrl+r": "flow.redo", "ctrl+shift+z": "flow.redo"}

    def build(self):
        self.seq, self.rate, self.entries, self.cards = 0, (24, 1), [], []
        self.loose = []  # the working set's cards
        self.names = {}  # clip id: its name
        self.layer_thumbs = {}  # a layer card's key: its picture, kept while its cards are laid again
        self.links = []  # the faint lines joining cards of one clip
        self.groups, self.folded, self.outlines, self.stacks = [], set(), {}, {}  # scenes
        self.boards = {}  # their billboards (SC.BOARDS)
        self.group_at = {}  # a card's place in the cut: its scene
        self.rects = None  # unit_rects, kept until a card moves
        self.tidy_follows = False  # a read whose caller tidies the cut next: not laid out twice
        self.follow = None  # (a piece, a viewport point): what was just moved in the cut, kept chosen and there
        self.now, self.starts = None, []  # the card (closed scene) the record monitor's playhead is in; each card's start
        self.opened = None  # a scene just opened by hand: (its key, where its stack was), to give its cards room
        self.placing = False  # laying many out at once: the thread drawn once, after
        self.arranged = {}  # sequence: {unit key: [x, y]} before the last arrange (Put back as they were)
        self.joints, self.joint_items, self.segs = {}, [], []  # the thread's joints, their handles, and its wires [(a, b, path)]
        self.direction, self.wrap = "ltr", True
        self.lifting, self.lift_from, self.lit_slot = None, None, None  # Alt+drag: the card (closed scene) out of the flow
        self.scope, self.tidied = "", False
        self.telling = False  # choosing in the timeline what is chosen here: its echo not taken back
        self.told = False  # choosing here what the timeline chose: not told back to it
        self.undos, self.redos = {}, {}  # sequence: [(what, before, after, the project's history step then)], the canvas's own
        self.last_state = None  # the canvas as last kept: what a change is undone to
        self.knots = []  # where the thread is tied to each card
        self.uses = None  # the chosen card's source, opened
        self.lengths = {}  # clip id -> its length (flicks), as GetClips last said (ask_lengths)
        self.sounds = {}  # card key: its sound, opened
        self.by_length = self.ctx.args.get("cards") == "length"
        self.threads = self.ctx.args.get("layers") == "threads"
        self.layer_cards, self.layer_lines = [], []  # layers as threads: their cards, threads and ties
        self.scene = QtWidgets.QGraphicsScene()
        self.view = View(self)
        self.view.setScene(self.scene)
        self.map = MAPS.CanvasMap(self)
        self.view.horizontalScrollBar().valueChanged.connect(lambda _: self.map.update())
        self.view.verticalScrollBar().valueChanged.connect(lambda _: self.map.update())
        self.thread = QtWidgets.QGraphicsPathItem()
        self.thread.setZValue(0)
        self.scene.addItem(self.thread)
        self.lit = QtWidgets.QGraphicsPathItem()  # where an Alt+drag would go into the cut
        self.lit.setZValue(0.2)
        self.scene.addItem(self.lit)
        self.empty = self.scene.addText("")
        self.join = None  # the join chosen: the index of the card after it
        self.band = QtWidgets.QGraphicsPathItem()
        self.band.setZValue(0.5)
        self.scene.addItem(self.band)
        self.trim_timer = QtCore.QTimer(interval=200)
        self.trim_timer.timeout.connect(self.show_band)
        self.trim_timer.start()
        self.shelf = QtWidgets.QGraphicsRectItem()
        self.shelf.setZValue(3)
        self.scene.addItem(self.shelf)
        self.shelf_label = QtWidgets.QGraphicsSimpleTextItem(TX.tr("Shelf: drop clips here, or Find's results"), self.shelf)
        self.view.horizontalScrollBar().valueChanged.connect(lambda _: self.lay_shelf())
        self.view.verticalScrollBar().valueChanged.connect(lambda _: self.lay_shelf())
        self.view.resized = lambda: (self.lay_shelf(), self.map.sync())
        self.read_timer = QtCore.QTimer(interval=250, singleShot=True)
        self.read_timer.timeout.connect(self.read)
        self.thumb_timer = QtCore.QTimer(interval=600, singleShot=True)
        self.thumb_timer.timeout.connect(self.thumbs)
        self.on_theme()
        QtCore.QTimer.singleShot(0, self.read)
        self.outer = QtWidgets.QWidget()
        v = QtWidgets.QVBoxLayout(self.outer)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)
        self.notice_box = QtWidgets.QVBoxLayout()
        v.addLayout(self.notice_box)
        v.addWidget(self.view, 1)
        self.notice = None
        return self.outer

    def header(self):
        w = QtWidgets.QWidget()
        h = QtWidgets.QHBoxLayout(w)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(int(self.ctx.theme.size("space_2")))
        label = QtWidgets.QLabel(TX.tr("Cards"))
        C.dim(label)
        h.addWidget(label)
        self.size_choice = C.Segmented(self.ctx, [("same", TX.tr("Same size")), ("length", TX.tr("By length"))],
                                       "length" if self.by_length else "same", self.set_size)
        self.size_choice.setToolTip(TX.tr("Cards all one size, or each as wide as its piece is long"))
        h.addWidget(self.size_choice)
        label2 = QtWidgets.QLabel(TX.tr("Layers"))
        C.dim(label2)
        h.addWidget(label2)
        self.layer_choice = C.Segmented(self.ctx, [("stacked", TX.tr("Stacked")), ("threads", TX.tr("Threads"))],
                                        "threads" if self.threads else "stacked", self.set_layers)
        self.layer_choice.setToolTip(TX.tr("Pictures over a shot as a badge on its card, or each track above as a thread of its own"))
        h.addWidget(label2)
        h.addWidget(self.layer_choice)
        label3 = QtWidgets.QLabel(TX.tr("Show"))
        C.dim(label3)
        h.addWidget(label3)
        self.scope_choice = C.Segmented(self.ctx, [("shots", TX.tr("Shots")), ("scenes", TX.tr("Scenes"))], "shots", self.set_scope)
        self.scope_choice.setToolTip(TX.tr("Every card, or every scene closed into one card to move about the cut"))
        h.addWidget(self.scope_choice)
        self.arrange_button = C.Button(self.ctx, TX.tr("Arrange"), kind="ghost", on_click=self.arrange_from_header)
        self.arrange_button.setToolTip(TX.tr("Line the chosen cards up, straighten them or tidy the whole cut; the cut stays as it is"))
        h.addWidget(self.arrange_button)
        # Room before each switch: side by side at the row's own spacing, a switch read as
        # the word before it's ("Arrange ⬤ Wrap ○ Map").
        apart = int(self.ctx.theme.size("space_4"))
        h.addSpacing(apart)
        self.wrap_toggle = C.Toggle(self.ctx, TX.tr("Wrap"), self.wrap, lambda on: self.ctx.run("flow.set_wrap", on=bool(on)))
        self.wrap_toggle.setToolTip(TX.tr("Tidy wraps the cut at the canvas's edge, as lines of text; off, one long row (or column)"))
        h.addWidget(self.wrap_toggle)
        h.addSpacing(apart)
        self.map_toggle = C.Toggle(self.ctx, TX.tr("Map"), MAPS.map_pref(self.ctx.engine)["on"], lambda on: self.ctx.run("flow.toggle_map"))
        self.map_toggle.setToolTip(TX.tr("The canvas in small, over a corner: the part in view marked (every sequence)"))
        h.addWidget(self.map_toggle)
        h.addSpacing(apart)
        self.timeline_toggle = C.Toggle(self.ctx, TX.tr("Timeline"), False, lambda on: self.ctx.run("flow.timeline_under", on=bool(on)))
        self.timeline_toggle.setToolTip(TX.tr("The timeline under the canvas, on this page; off, on a page of its own"))
        h.addWidget(self.timeline_toggle)
        QtCore.QTimer.singleShot(0, self.show_timeline_choice)
        self.find = QtWidgets.QLineEdit()
        self.find.setPlaceholderText(TX.tr("Find words, clips, people, markers"))  # whole at the field's width; the tip says the rest
        self.find.setClearButtonEnabled(True)
        self.find.setFixedWidth(int(self.ctx.theme.size("control_h")) * 12)
        self.find.setToolTip(TX.tr("Search words said, bins, people and shots, and markers and notes; drag a result onto the canvas"))
        self.find.returnPressed.connect(self.run_find)
        h.addWidget(self.find)
        return w

    def show_timeline_choice(self):
        """The header's Timeline as the layout has it."""
        t = getattr(self, "timeline_toggle", None)
        if t is None:
            return
        from . import timeline_under
        sh = getattr(self.ctx, "_shell", None)
        t.blockSignals(True)
        t.setChecked(bool(sh is not None and timeline_under(sh)))
        t.blockSignals(False)

    def on_theme(self):
        t = self.ctx.theme
        pen = QtGui.QPen(t.color("thread"), 2.5)
        pen.setCapStyle(QtCore.Qt.PenCapStyle.RoundCap)
        self.thread.setPen(pen)
        lit = QtGui.QPen(t.color("selected"), 7)
        lit.setCapStyle(QtCore.Qt.PenCapStyle.RoundCap)
        self.lit.setPen(lit)
        self.shelf.setBrush(t.color("sunken", 220))
        self.shelf.setPen(QtGui.QPen(t.color("line_strong"), 1))
        self.shelf_label.setBrush(t.color("text_dim"))
        self.shelf_label.setFont(self.ctx.font("small"))
        self.empty.setDefaultTextColor(t.color("text_dim"))
        self.view.viewport().update()

    def on_event(self, event):
        # Read again 250 ms after the first event asking for it, not after the last: a
        # restart at each event never ran while the engine sent its status every 20 ms
        # (a background job), and a sequence opened never showed.
        if event.HasField("project") or ((event.HasField("transport") or event.HasField("status"))
                                         and (self.ctx.monitors["record"].sequence or 0) != self.seq):
            if not self.read_timer.isActive():
                self.read_timer.start()
        if event.HasField("transport") or event.HasField("status"):
            self.show_now()

    # Reading the cut.

    def read(self):
        """The record monitor's sequence read again: its cards, where they were."""
        e = self.ctx.engine
        seq = self.ctx.monitors["record"].sequence or 0
        self.seq = seq
        self.now = None
        self.rects = None
        if self.notice is not None and getattr(self, "notice_of", (seq, None))[0] != seq:
            self.close_notice()  # it told of another sequence's cut
        for c in self.cards + self.loose + self.links + self.layer_cards + self.layer_lines + self.knots + list(self.outlines.values()) + list(self.stacks.values()):
            self.scene.removeItem(c)
        self.outlines, self.stacks = {}, {}
        for j in self.joint_items:
            self.scene.removeItem(j)
        self.joint_items = []
        self.knots = []
        self.layer_cards, self.layer_lines = [], []
        self.cards, self.entries, self.loose, self.links = [], [], [], []
        self.close_uses()
        open_before = set(self.sounds)
        for snd in self.sounds.values():
            self.scene.removeItem(snd)
        self.sounds = {}
        if not seq:
            self.empty.setPlainText(TX.tr("Open a sequence in the record monitor: its cut shows here as cards on a thread."))
            self.empty.show()
            self.thread.setPath(QtGui.QPainterPath())
            return
        self.empty.hide()
        try:
            tl = e.timeline(seq)
        except Exception:  # noqa: BLE001  (gone: deleted, or another project opened while the monitor still named it)
            self.seq = 0
            self.empty.setPlainText(TX.tr("Open a sequence in the record monitor: its cut shows here as cards on a thread."))
            self.empty.show()
            self.thread.setPath(QtGui.QPainterPath())
            self.map.sync()
            return
        self.rate = tuple(tl.get("rate") or (24, 1))
        tracks = tl.get("tracks") or []
        picture = sorted((t for t in tracks if t.get("kind") == "Video"), key=lambda t: t.get("number", 0))
        if not picture:
            self.empty.setPlainText(TX.tr("This sequence has no picture track to show as cards."))
            self.empty.show()
            return
        v1 = picture[0]
        self.v1 = v1["id"]  # the thread's track: what a card put in goes onto
        items = sorted(v1.get("items") or [], key=lambda it: it["start"])
        others = [it for t in tracks if t is not v1 for it in (t.get("items") or [])]
        self.audio = [t for t in tracks if t.get("kind") == "Audio"]
        above = [t for t in picture[1:]]
        self.above = above
        sound_ids = {it["id"] for t in tracks if t.get("kind") == "Audio" for it in (t.get("items") or [])}
        clip_ids = sorted({(it.get("source") or {}).get("Clip", {}).get("clip") for t in picture for it in (t.get("items") or [])} - {None})
        names = {}
        if clip_ids:
            for o in e.objects(ids=clip_ids):
                names[o["id"]] = (o.get("props") or {}).get("editbrain.name") or ""
            self.ask_lengths(clip_ids)
        lengths = self.lengths
        self.names = names
        at, before = 0, None
        for it in items:
            if it["start"] > at:
                self.entries.append({"kind": "gap", "key": f"gap:{before or 'start'}", "start": at, "dur": it["start"] - at})
            clip = (it.get("source") or {}).get("Clip", {}).get("clip")
            linked = [o["id"] for o in others if o["start"] == it["start"] and o["dur"] == it["dur"]]
            s0, s1 = it["start"], it["start"] + it["dur"]
            layers = sum(1 for t in above if any(x["start"] < s1 and x["start"] + x["dur"] > s0 for x in (t.get("items") or [])))
            self.entries.append({"kind": "item", "key": str(it["id"]), "id": it["id"], "start": it["start"], "dur": it["dur"],
                                 "clip": clip, "source_in": it.get("source_in", 0), "name": names.get(clip, ""),
                                 "clip_length": lengths.get(clip, 0), "linked": linked,
                                 "layers": layers, "sound": any(i in sound_ids for i in linked),
                                 "media": (it.get("plays") or {}).get("media"), "item": it})
            at, before = it["start"] + it["dur"], it["id"]
        for n, en in enumerate(self.entries, 1):
            en["no"] = n
        kept = e.view(seq).get(seq) or {}
        self.direction = kept.get(DIRECTION) if kept.get(DIRECTION) in dict(DIRECTIONS) else "ltr"
        self.wrap = kept.get(WRAP) is not False
        self.joints = {k: [list(q) for q in v] for k, v in (kept.get(JOINTS) or {}).items() if isinstance(v, list)}
        if getattr(self, "wrap_toggle", None) is not None:
            self.wrap_toggle.blockSignals(True)
            self.wrap_toggle.setChecked(self.wrap)
            self.wrap_toggle.blockSignals(False)
        places = kept.get(PLACES) or {}
        # The cut's scenes as the engine groups them: their members are places in the
        # lowest picture track's pieces and gaps, as the entries here are.
        self.groups = e.scenes(seq)["groups"]
        self.group_at = {i: g for g in self.groups for i in g["members"]}
        self.starts = [en["start"] for en in self.entries]
        self.folded = set(kept.get(SC.FOLDED) or []) & {g["key"] for g in self.groups}
        self.boards = {str(k): v for k, v in (kept.get(SC.BOARDS) or {}).items() if BB.of({BB.BOARD: v})}
        self.scope = kept.get(SCOPE) if kept.get(SCOPE) in ("scenes", "shots") else ""
        self.tidied = kept.get(TIDIED) is True
        # Scenes (Shots) is a mode: a scene the cut has come to have since (an edit split one,
        # or took a short one into its neighbour) is closed (open) like the rest.
        want = {g["key"] for g in self.groups} if self.scope == "scenes" else set() if self.scope == "shots" else self.folded
        if want != self.folded:
            self.folded = want
            e.set_view(seq, SC.FOLDED, sorted(want))
        self.show_scope()
        self.place_cards(places)
        if self.join is not None:  # the join chosen, where its card is now in the cut (gone: none chosen)
            self.join = next((i for i, c in enumerate(self.cards) if i and c.entry["key"] == getattr(self, "join_key", None)), None)
        self.place_scenes(places)
        opened, self.opened = self.opened, None
        made_room = None
        if opened is not None and not self.tidied and opened[0] not in self.folded:
            made_room = self.give_scene_room(*opened)
        joined = {pair(a, b) for a, b, _ in self.segs}
        if any(k not in joined for k in self.joints):  # cards no longer side by side in the cut: their joints go
            self.joints = {k: v for k, v in self.joints.items() if k in joined}
            self.thread_moved()
        # A card the sequence kept no place for (a gap an edit made, a piece put in) went
        # after the one before it, where another may be already: given room of its own.
        if len(self.unplaced) < len(self.cards):
            for card in self.unplaced:
                if card.isVisible():
                    self.clear_space(card)
        if self.notice is not None and getattr(self, "notice_of", None):
            # The sounds it says were cut: no longer cut there (the move undone), it goes.
            edges = {(t["id"], x) for t in self.audio for it in (t.get("items") or []) for x in (it["start"], it["start"] + it["dur"])}
            if not all((c["track"], c.get("now")) in edges for c in self.notice_of[1]):
                self.close_notice()
        working = kept.get(WORKING) or []
        if made_room is not None:  # the loose cards past where room was made, on with the rest
            ax, start, by = made_room
            for w in working:
                if not w.get("shelf") and (w.get("xy"[ax]) or 0) >= start - 1:
                    w["xy"[ax]] = round(w["xy"[ax]] + by)
        self.place_loose(working)
        if made_room is not None and working:
            self.keep_working()
        self.place_joints()
        if self.tidied and self.lifting is None and not self.tidy_follows:
            self.retidy()
        self.show_now()
        follow, self.follow = self.follow, None
        if follow is not None:
            self.keep_in_view(*follow)
        self.map.sync()
        self.last_state = self.state()
        for c in self.cards:
            if c.entry["key"] in open_before:
                self.toggle_sound(c)
        if getattr(self, "pending_chosen", None):
            self.choose_items(self.pending_chosen)
        self.thumbs()

    def place_cards(self, places):
        """Cards where the sequence keeps them; those it has no place for after the one
        before them, or (none kept at all) wrapped into rows in cut order."""
        if not any(en["key"] in places for en in self.entries):
            places = self.rows()
        prev = None
        self.unplaced = []  # cards the sequence keeps no place for: given room once all are placed (read)
        # Laid as one: the thread and the lines between cards drawn once, after. Drawn at
        # each card's placing, a reel's cards held the shell eight seconds.
        was, self.placing = self.placing, True
        try:
            for en in self.entries:
                card = Card(self, en)
                self.scene.addItem(card)
                self.cards.append(card)
                if en["key"] in places:
                    x, y = places[en["key"]]
                else:
                    x, y = (prev.x() + prev.width() + GAP, prev.y()) if prev is not None else (GAP, GAP)
                    self.unplaced.append(card)
                card.setPos(x, y)
                prev = card
        finally:
            self.placing = was
        self.thread_moved()

    def place_loose(self, working):
        """The working set's cards, where they were left."""
        ids = sorted({w["clip"] for w in working})
        names, lengths = self.clip_facts(ids)
        for w in working:
            en = {"kind": "loose", "key": w["key"], "clip": w["clip"], "source_in": w["in"], "dur": w["dur"],
                  "name": names.get(w["clip"], ""), "clip_length": lengths.get(w["clip"], 0), "no": "", "shelf": bool(w.get("shelf"))}
            card = Card(self, en)
            card.setOpacity(0.85)
            card.setZValue(2)
            self.scene.addItem(card)
            card.setPos(w["x"], w["y"])
            self.loose.append(card)
        self.lay_shelf()

    def shelf_rect(self):
        """The shelf, in scene points: the visible canvas's foot."""
        vp = self.view.viewport().rect()
        h = card_height() + 24
        tl = self.view.mapToScene(QtCore.QPoint(0, vp.height() - int(h)))
        br = self.view.mapToScene(QtCore.QPoint(vp.width(), vp.height()))
        return QtCore.QRectF(tl, br)

    def lay_shelf(self):
        """The shelf at the visible canvas's foot, its cards in a row on it."""
        import shiboken6
        if not shiboken6.isValid(self.shelf):
            return  # closing: the canvas's scene is gone, its scroll bars not yet
        r = self.shelf_rect()
        self.shelf.setRect(QtCore.QRectF(0, 0, r.width(), r.height()))
        self.shelf.setPos(r.topLeft())
        on = [c for c in self.loose if c.entry.get("shelf")]
        self.shelf_label.setPos(12 + len(on) * (CARD_W + 12), r.height() / 2 - 8)
        x = r.left() + 12
        for c in on:
            c.setZValue(4)
            c.setPos(x, r.top() + 12)
            x += c.width() + 12

    def on_shelf(self, card):
        return self.shelf_rect().contains(card.anchor())

    def asked_aside(self):
        if getattr(self, "aside", None) is None:
            from editbrain_shell.aside import Aside
            self.aside = Aside(self.ctx.engine, self.view, "flow aside")  # not text
        return self.aside

    def ask_lengths(self, ids):
        """The clips' lengths (each card's band) asked aside (aside.py): GetClips held the
        shell for seconds at each read of a big cut. Cards are laid with those known
        meanwhile (from the reads before), and their bands drawn again as they come."""
        def got(answer):
            if isinstance(answer, Exception):
                return  # the bands stay as they were
            self.lengths.update(answer)
            for card in self.cards:
                en = card.entry
                if en.get("clip") in answer and en.get("clip_length") != answer[en["clip"]]:
                    en["clip_length"] = answer[en["clip"]]
                    card.update()
            if self.uses is not None:
                self.uses.update()
        self.asked_aside().ask("lengths", lambda e: {c["id"]: c.get("length") or 0 for c in e.clips(ids=ids) if "error" not in c}, got)

    def clip_facts(self, ids):
        names, lengths = {}, {}
        if ids:
            for o in self.ctx.engine.objects(ids=ids):
                names[o["id"]] = (o.get("props") or {}).get("editbrain.name") or ""
            for c in self.ctx.engine.clips(ids=ids):
                lengths[c["id"]] = c.get("length") or 0
        return names, lengths

    def take_in(self, ids, at, source=False):
        """Clips dropped on the canvas (from a bin; from the source monitor with `source`)
        into the working set as loose cards: each its marked stretch (the source
        monitor's marks), else the whole clip. Sequences are left out."""
        if not self.seq:
            self.ctx.say(TX.tr("Flow: open a sequence in the record monitor first"))
            return
        e = self.ctx.engine
        clips = {c["id"]: c for c in e.clips(ids=ids) if "error" not in c}
        working = list(((e.view(self.seq).get(self.seq) or {}).get(WORKING)) or [])
        import uuid
        for n, cid in enumerate(i for i in ids if i in clips):
            length = clips[cid].get("length") or 0
            if source:
                st = self.ctx.monitors["source"]
                mi, mo = st.mark_in, st.mark_out
            else:
                v = e.view(cid).get(cid) or {}
                mi, mo = v.get("editbrain.mark_in"), v.get("editbrain.mark_out")
            a = mi if mi is not None else 0
            b = mo if mo is not None else length
            if b <= a:
                a, b = 0, length
            working.append({"key": f"loose:{uuid.uuid4().hex[:10]}", "clip": cid, "in": int(a), "dur": int(b - a),
                            "x": round(at.x()) + n * (CARD_W + GAP // 2), "y": round(at.y()), "shelf": self.shelf_rect().contains(at)})
        e.set_view(self.seq, WORKING, working)
        self.read_timer.start()

    def run_find(self):
        """Find: the results under the field, grouped by kind."""
        self.found = FIND.search(self.ctx.engine, self.find.text(), self.seq)
        self.found_popup = FIND.show(self.ctx, self.found, self.find)

    def take_found(self, rows, at):
        """Results of Find dropped on the canvas: loose cards, each its stretch (a clip
        found by its name: its marked stretch, else all of it)."""
        whole = [r["clip"] for r in rows if r.get("in") is None]
        if whole:
            self.take_in(whole, at)
        if not self.seq:
            return
        e = self.ctx.engine
        working = list(((e.view(self.seq).get(self.seq) or {}).get(WORKING)) or [])
        import uuid
        for n, r in enumerate(r for r in rows if r.get("in") is not None):
            working.append({"key": f"loose:{uuid.uuid4().hex[:10]}", "clip": r["clip"], "in": int(r["in"]), "dur": int(r["dur"]),
                            "x": round(at.x()) + (n + len(whole)) * (CARD_W + GAP // 2), "y": round(at.y()), "shelf": self.shelf_rect().contains(at)})
        e.set_view(self.seq, WORKING, working)
        self.read_timer.start()

    def keep_working(self):
        if not self.seq:
            return
        working = [{"key": c.entry["key"], "clip": c.entry["clip"], "in": c.entry["source_in"], "dur": c.entry["dur"],
                    "x": round(c.x()), "y": round(c.y()), "shelf": bool(c.entry.get("shelf"))} for c in self.loose]
        self.ctx.engine.set_view(self.seq, WORKING, working)

    def rows(self):
        """Every card in cut order, laid out as the sequence's direction and wrapping say."""
        items = [(en["key"], max(48.0, min(640.0, en["dur"] / F * PER_SECOND)) if self.by_length else CARD_W, card_height())
                 for en in self.entries]
        return flow_positions(items, GAP, GAP, self.direction, room=self.room(), gap=self.along())

    def roomy(self):
        return self.ctx.engine.preferences(ROOMY).get(ROOMY) is True

    def along(self):
        """Between one card and the next as they are laid out: a lane, or (Leave room for a
        card between cards) a card's width with a lane each side."""
        return CARD_W + 2 * GAP if self.roomy() else GAP

    def keep_in_view(self, item, at):
        """The card of piece `item` (its closed scene's card) chosen, and the canvas
        scrolled so it is at viewport point `at`, as near as the canvas's extent lets it:
        what was just moved in the cut, still under the hand that let it go."""
        i = next((n for n, en in enumerate(self.entries) if en.get("id") == item), None)
        if i is None:
            return
        g = self.group_of(i)
        u = self.stacks.get(g["key"]) if g is not None and g["key"] in self.folded else self.cards[i]
        if u is None:
            return
        self.scene.clearSelection()
        u.setSelected(True)
        d = self.view.mapFromScene(u.pos()) - at
        h, v = self.view.horizontalScrollBar(), self.view.verticalScrollBar()
        h.setValue(h.value() + d.x())
        v.setValue(v.value() + d.y())
        self.view.ensureVisible(u.mapRectToScene(u.body()), GAP, GAP)

    def show_now(self):
        """The card the record monitor's playhead is in ringed (a closed scene's card for
        any of its pieces): none past the cut's end, or with another sequence there."""
        unit = None
        m = self.ctx.monitors["record"]
        if self.seq and self.cards and (m.sequence or 0) == self.seq:
            num, den = self.rate
            at = int(m.frame) * F * den // num
            i = bisect.bisect_right(self.starts, at) - 1
            if 0 <= i < len(self.entries) and at < self.entries[i]["start"] + self.entries[i]["dur"]:
                g = self.group_of(i)
                unit = self.stacks.get(g["key"]) if g is not None and g["key"] in self.folded else self.cards[i]
        if unit is self.now:
            return
        was, self.now = self.now, unit
        for u in (was, unit):
            if u is not None and u.scene() is self.scene:
                u.update()
        if self.map.isVisible():
            self.map.update()

    def room(self):
        """How long a row (or column) may run before it wraps: the canvas's width (height),
        or None with wrapping off."""
        if not self.wrap:
            return None
        vp = self.view.viewport()
        length = vp.width() if self.direction in ("ltr", "rtl") else vp.height() - card_height() - 24  # the shelf
        return max(CARD_W + GAP, length - 2 * GAP)

    def thumbs(self):
        """Each card's picture: the middle of its piece."""
        self.thumbs_for(self.cards + self.loose + self.layer_cards)

    def thumbs_for(self, cards):
        want = [c for c in cards if c.entry["kind"] in ("item", "loose", "layer") and c.thumb is None and c.entry.get("clip")]
        if not want:
            return
        try:
            got = self.ctx.engine.thumbnails([c.entry["clip"] for c in want], width=CARD_W,
                                             at=[c.entry["source_in"] + c.entry["dur"] // 2 for c in want])
        except Exception:  # noqa: BLE001  (pictures are a nicety: the cards stand without them)
            return
        pending = False
        for c, t in zip(want, got):
            if t.get("pending"):
                pending = True
            elif t.get("width") and t.get("rgb"):
                img = QtGui.QImage(t["rgb"], t["width"], t["height"], t["width"] * 3, QtGui.QImage.Format.Format_RGB888)
                c.thumb = QtGui.QPixmap.fromImage(img.copy())
                if c.entry["kind"] == "layer":
                    self.layer_thumbs[c.entry["key"]] = c.thumb
                c.update()
        self.lay_scenes()  # a folded scene's stack shows its first card's picture
        if pending:
            self.thumb_timer.start()

    # The thread.

    def thread_moved(self):
        """The thread drawn again through the cards' middles, in cut order, curving gently."""
        path = QtGui.QPainterPath()
        self.rects = None
        units = [u for u in self.units() if u is not self.lifting]  # Alt+drag: out of the flow, its neighbours joined
        self.segs = []
        for a, b in zip(units, units[1:]):
            seg = wire(a.mapRectToScene(a.body()), b.mapRectToScene(b.body()), self.joints.get(pair(a, b)) or ())
            self.segs.append((a, b, seg))
            path.addPath(seg)
        self.thread.setPath(path)
        if getattr(self, "map", None) is not None and self.map.isVisible():
            self.map.update()
        self.lay_scenes()
        self.tie_knots()
        self.link_cards()
        self.lay_layers()
        self.show_band()  # with its cards, wherever they went
        under = card_height() + 2 * Knot.R + 9  # under the card's knot, not over it
        for key, snd in self.sounds.items():
            snd.setPos(snd.card.mapToScene(QtCore.QPointF(0, under)))
        if self.uses is not None:
            below = self.sounds.get(self.uses.card.entry["key"])
            self.uses.setPos(self.uses.card.mapToScene(QtCore.QPointF(0, under + (below.boundingRect().height() + 8 if below else 0))))

    def lay_layers(self):
        """Layers as threads: each picture track above the cut's a row of cards over the
        pieces they lie on, a thread through them and a dotted tie down to each piece."""
        for x in self.layer_cards + self.layer_lines:
            self.scene.removeItem(x)
        self.layer_cards, self.layer_lines = [], []
        if not self.threads or not self.cards:
            return
        t = self.ctx.theme
        items = [c for c in self.cards if c.entry["kind"] == "item"]
        for level, track in enumerate(getattr(self, "above", []), 1):
            row = []
            for it in sorted(track.get("items") or [], key=lambda x: x["start"]):
                over = [c for c in items if c.entry["start"] < it["start"] + it["dur"] and c.entry["start"] + c.entry["dur"] > it["start"]]
                if not over:
                    continue
                en = {"kind": "layer", "key": f"layer:{it['id']}", "id": it["id"], "start": it["start"], "dur": it["dur"],
                      "clip": (it.get("source") or {}).get("Clip", {}).get("clip"), "source_in": it.get("source_in", 0),
                      "name": f"{track.get('label', 'V')} · {self.name_of(it)}", "clip_length": 0, "no": ""}
                card = Card(self, en)
                card.thumb = self.layer_thumbs.get(en["key"])
                card.setFlag(QtWidgets.QGraphicsItem.GraphicsItemFlag.ItemIsMovable, False)
                card.setZValue(1)
                base = over[0]
                card.setPos(base.x() + 12 * level, base.y() - level * (card_height() + 36))
                self.scene.addItem(card)
                self.layer_cards.append(card)
                row.append(card)
                for o in over:
                    tie = self.scene.addLine(QtCore.QLineF(card.mapToScene(QtCore.QPointF(card.width() / 2, card_height())),
                                                           o.mapToScene(QtCore.QPointF(o.width() / 2, 0))),
                                             QtGui.QPen(t.color("line_strong"), 1, QtCore.Qt.PenStyle.DotLine))
                    tie.setZValue(-1)
                    self.layer_lines.append(tie)
            if len(row) > 1:
                path = QtGui.QPainterPath(row[0].anchor())
                for a, b in zip(row, row[1:]):
                    pa, pb = a.anchor(), b.anchor()
                    dx = (pb.x() - pa.x()) / 2
                    path.cubicTo(QtCore.QPointF(pa.x() + dx, pa.y()), QtCore.QPointF(pb.x() - dx, pb.y()), pb)
                ln = self.scene.addPath(path, QtGui.QPen(t.color("marks"), 2))
                ln.setZValue(0)
                self.layer_lines.append(ln)
        if any(c.thumb is None for c in self.layer_cards):
            self.thumbs_for(self.layer_cards)

    def name_of(self, it):
        clip = (it.get("source") or {}).get("Clip", {}).get("clip")
        return self.names.get(clip, "") if clip else ""

    def set_layers(self, how):
        self.threads = how == "threads"
        self.ctx.set_args(layers=how)
        self.thread_moved()
        if self.threads and self.layer_cards:  # a layer's row lies over the cut's first: brought into view
            top = min(self.layer_cards, key=lambda c: c.y())
            self.view.ensureVisible(top.mapRectToScene(top.body()), 20, 20)

    def tie_knots(self):
        """A knot under each card in the cut, where its thread is tied."""
        t = self.ctx.theme
        items = [c for c in self.cards if c.entry["kind"] == "item" and c.isVisible()]
        while len(self.knots) < len(items):
            k = Knot(self, None)
            self.scene.addItem(k)
            self.knots.append(k)
        while len(self.knots) > len(items):
            self.scene.removeItem(self.knots.pop())
        for k, c in zip(self.knots, items):
            k.card = c
            k.setBrush(t.color("surface"))
            k.setPen(QtGui.QPen(t.color("thread"), 2))
            k.setPos(c.mapToScene(QtCore.QPointF(c.width() / 2, card_height() + Knot.R + 3)))

    def retie(self, card, point):
        """The thread re-tied: `card` moves in the cut to where its knot was let go on the
        thread between two other cards; let go anywhere else, nothing changes."""
        slot = self.slot_at(card, point)
        if slot is None or self.cards.index(card) == slot:
            return
        self.move_in_cut(card, [c for c in self.cards if c is not card], slot)

    # Scenes.

    def group_of(self, index):
        return self.group_at.get(index)

    def units(self):
        """What the thread runs through, in cut order: each card, but a folded scene's
        stack once for all its cards."""
        out, done = [], set()
        for i, c in enumerate(self.cards):
            g = self.group_of(i)
            if g is not None and g["key"] in self.folded:
                if g["key"] not in done and g["key"] in self.stacks:
                    out.append(self.stacks[g["key"]])
                    done.add(g["key"])
                continue
            out.append(c)
        return out

    def place_scenes(self, places):
        """Each scene outlined, or folded into its stack (where it was left, else where
        its first card is); a folded scene's cards hidden."""
        was, self.placing = self.placing, True  # placed as one, the thread drawn once after
        try:
            for g in self.groups:
                members = [self.cards[i] for i in g["members"]]
                if g["key"] in self.folded:
                    first = members[0]
                    st = SC.Stack(self, g, first.thumb, CARD_W, card_height())
                    self.scene.addItem(st)
                    st.setPos(*(places.get(f"scene:{g['key']}") or (first.x(), first.y())))
                    self.stacks[g["key"]] = st
                    for c in members:
                        c.setVisible(False)
                else:
                    ol = SC.Outline(self, g)
                    self.scene.addItem(ol)
                    self.outlines[g["key"]] = ol
        finally:
            self.placing = was
        self.thread_moved()

    def lay_scenes(self):
        for key, ol in self.outlines.items():
            g = ol.group
            ol.lay([self.cards[i] for i in g["members"]])
        for key, st in self.stacks.items():
            if st.thumb is None:
                st.thumb = self.cards[st.group["members"][0]].thumb
                st.update()

    def fold(self, key, on):
        """Scene `key` closed into its stack (on) or opened again; kept with the sequence."""
        if on:
            self.folded.add(key)
        else:
            self.folded.discard(key)
            st = self.stacks.get(key)
            self.opened = (key, (st.x(), st.y())) if st is not None else None
        self.ctx.engine.set_view(self.seq, SC.FOLDED, sorted(self.folded))
        self.scope = ""  # one by one now: Scenes (Shots) no longer kept
        self.ctx.engine.set_view(self.seq, SCOPE, "")
        self.show_scope()
        self.commit(TX.tr_later("Close a scene") if on else TX.tr_later("Open a scene"))
        self.read_timer.start()

    def give_scene_room(self, key, at):
        """A scene opened by hand on a canvas placed by hand: its cards in cut order from
        where its stack was (`at`) if there is a lane round every one there; else in rows
        of their own just under the stack's row (beside its column, for a cut laid in
        columns), everything from there on moved down (along) to make the room, so none
        lies under another card and the scene opens where it was. The view is brought to
        them. (A tidied canvas is laid out again whole instead.)"""
        g = next((g for g in self.groups if g["key"] == key), None)
        if g is None:
            return
        members = [self.cards[i] for i in g["members"]]
        horizontal = self.direction in ("ltr", "rtl")
        ax = 1 if horizontal else 0  # the way lines follow one another: down for rows, along for columns
        deep = card_height() if horizontal else CARD_W
        x0, y0 = float(at[0]), float(at[1])
        room = self.room()
        left = room - ((x0 if horizontal else y0) - GAP) if room else None
        own = set(members)
        others = [u for u in self.units() if u not in own]
        rects = [u.mapRectToScene(u.body()) for u in others]
        lane = GAP - 1

        def crowded(places):
            for c in members:
                x, y = places[c.entry["key"]]
                r = QtCore.QRectF(x, y, c.width(), card_height()).adjusted(-lane, -lane, lane, lane)
                if any(r.intersects(o) for o in rects):
                    return True
            return False
        places = self.lay_out(members, x0, y0, room=left) if left is None or left >= CARD_W + GAP else None
        moved = []
        if places is None or crowded(places):
            start = at[ax] + deep + 2 * GAP  # the line after the stack's
            places = self.lay_out(members, *((GAP, start) if horizontal else (start, GAP)), room=room)
            by = max(v[ax] for v in places.values()) + deep + 2 * GAP - start
            moved = [u for u in others if (u.y() if horizontal else u.x()) >= start - 1]
            for run in self.joints.values():
                for q in run:
                    if q[ax] >= start - 1:
                        q[ax] = round(q[ax] + by)
        self.placing = True
        try:
            for u in moved:
                u.setPos(u.x() + (0 if horizontal else by), u.y() + (by if horizontal else 0))
            for c in members:
                c.setPos(*places[c.entry["key"]])
        finally:
            self.placing = False
        self.thread_moved()
        self.keep_places()
        if self.route_wires()[0] or moved:  # the wires to and from where its cards are now, round the cards in their way
            self.keep_joints()
            self.thread_moved()
        box = QtCore.QRectF()
        for c in members:
            box = box.united(c.mapRectToScene(c.body()))
        self.view.ensureVisible(box.adjusted(-GAP, -GAP * 2, GAP, GAP), 0, 0)
        return (ax, start, by) if moved else None  # what was moved on: the loose cards follow (read)

    def show_scope(self):
        """Shots | Scenes as it is: Scenes while every scene is closed."""
        if getattr(self, "scope_choice", None) is not None:
            closed = self.scope == "scenes" or (not self.scope and bool(self.groups) and self.folded >= {g["key"] for g in self.groups})
            self.scope_choice.set_value("scenes" if closed else "shots")

    def set_scope(self, how):
        self.ctx.run("flow.scenes", how=how)

    @registry.panel_action("flow.scenes", "Show every scene closed, or every card")
    def show_scenes(self, how="scenes"):
        """Every scene closed into one card, to move whole scenes about the cut (`how`
        "scenes"), or every scene open, every card showing ("shots"); the cut tidied so,
        the wires too. Kept with the sequence; one Ctrl+Z on the canvas undoes both."""
        if not self.seq:
            raise RuntimeError(TX.tr("open a sequence in the record monitor first"))
        if how == "scenes" and not self.groups:
            self.show_scope()
            raise RuntimeError(TX.tr("no scenes in this cut: the clips' names say none (group cards as a scene by hand)"))
        before = self.last_state
        self.folded = {g["key"] for g in self.groups} if how == "scenes" else set()
        self.scope = how
        self.ctx.engine.set_view(self.seq, SC.FOLDED, sorted(self.folded))
        self.ctx.engine.set_view(self.seq, SCOPE, how)
        self.tidy_follows = True  # laid out once, by the tidy below
        try:
            self.read()  # the stacks made (or the cards back), then laid out
        finally:
            self.tidy_follows = False
        self.last_state = before  # closing (opening) and the tidy: one Ctrl+Z
        self.put_in_rows(TX.tr_later("Close every scene") if how == "scenes" else TX.tr_later("Open every scene"))
        self.show_scope()

    def group_by_key(self, key):
        key = str(key)
        key = key[len("scene:"):] if key.startswith("scene:") else key
        g = next((g for g in self.groups if g["key"] == key), None)
        if g is None:
            raise RuntimeError(TX.tr("no such scene in this cut"))
        return g

    def scene_ids(self, g):
        return [self.entries[i]["id"] for i in g["members"] if self.entries[i]["kind"] == "item"]

    @registry.panel_action("flow.close_scene", "Close the scene into one card")
    def close_scene(self, key):
        """Scene `key` closed into one card, a card's size, to move it about the cut."""
        self.fold(self.group_by_key(key)["key"], True)

    @registry.panel_action("flow.open_scene", "Open the scene")
    def open_scene(self, key):
        """Scene `key` opened again, each of its cards showing."""
        self.fold(self.group_by_key(key)["key"], False)

    @registry.panel_action("flow.rename_scene", "Rename the scene")
    def rename_scene(self, key, name=None):
        """Scene `key` named `name` (typed, none given), by hand: one undo step, kept with
        the sequence, the same scene in the timeline's Scene grouping."""
        g = self.group_by_key(key)
        if name is None:
            name = self.ctx._shell.type_in(TX.tr("Rename the scene"), TX.tr("The scene's name:"))
        if not name or not name.strip() or name.strip() == g["name"]:
            return
        self.ctx.engine.name_scene(name.strip(), scene=g["key"], sequence=self.seq)
        if g["key"] in self.boards and name.strip() not in self.boards and all(x["key"] != name.strip() for x in self.groups):
            self.boards[name.strip()] = self.boards.pop(g["key"])  # its billboard goes with it to its new name
            self.ctx.engine.set_view(self.seq, SC.BOARDS, self.boards)
        self.read_timer.start()

    # Billboards: a closed scene's card showing a color or one shot's picture, with text,
    # in place of its first shot's picture.

    def board_of(self, g):
        """Scene `g`'s billboard: its own, else every scene's; None with neither."""
        return self.boards.get(g["key"]) or self.boards.get(SC.EVERY)

    def board_look(self, g):
        """How scene `g`'s billboard shows: {"text", "color" (or None), "picture" (the
        pixmap of its shot's card, or None)}; None when it has no billboard."""
        b = self.board_of(g)
        if b is None:
            return None
        picture = None
        if "color" not in b:
            members = [self.cards[i] for i in g["members"] if self.entries[i]["kind"] == "item"]
            card = next((c for c in members if c.entry["id"] == b.get("clip")), members[0] if members else None)
            picture = card.thumb if card is not None else None
        return {"text": b["text"] if "text" in b else g["name"], "color": b.get("color"), "picture": picture}

    def keep_boards(self, what):
        self.ctx.engine.set_view(self.seq, SC.BOARDS, self.boards)
        for st in self.stacks.values():
            st.update()
        if self.map.isVisible():
            self.map.update()
        self.commit(what)

    @registry.panel_action("flow.billboard", "Make or change the scene's billboard…")
    def billboard(self, key, text=None, color=None, clip=None):
        """Give scene `key` a billboard: its closed card shows a solid color, or the
        picture of one of its own shots, with text centered on it as large as fits on up
        to three lines, in place of its first shot's picture. The text starts as the
        scene's name and follows it until you type your own. Asked in a window. From a
        script, `color` ("#rrggbb") or `clip` (the id of one of the scene's pieces) makes
        it without asking, with `text` if given. Kept with the sequence, and undone on
        the canvas."""
        g = self.group_by_key(key)
        own = self.boards.get(g["key"])
        if color is None and clip is None:
            ids = self.scene_ids(g)
            cards = {c.entry["id"]: c for c in self.cards if c.entry["kind"] == "item"}
            now = self.board_of(g)
            got = BB.ask(self.ctx, self.view.window(), (now or {}).get("text", g["name"]),
                         [(i, f"{cards[i].entry['no']}  {cards[i].entry.get('name') or ''}".strip()) for i in ids], own,
                         lambda i: cards[i].thumb.toImage() if i in cards and cards[i].thumb is not None else None,
                         answers=self.ctx._shell.answers, command="flow.billboard")
            if got is None:
                return None
            if got == "remove":
                return self.remove_billboard(key)
            text, color, clip = got["text"], got.get("color"), got.get("clip")
        if color is not None:
            if not QtGui.QColor.isValidColorName(color):
                raise RuntimeError(TX.tr("{color} is not a color: \"#rrggbb\"", color=repr(color)))
            board = {"color": QtGui.QColor(color).name()}
        else:
            if clip is None or int(clip) not in self.scene_ids(g):
                raise RuntimeError(TX.tr("a billboard shows the picture of a shot in its own scene"))
            board = {"clip": int(clip)}
        if text is not None and str(text).strip() != g["name"]:
            board["text"] = str(text).strip()
        elif text is None and own is not None and "text" in own:
            board["text"] = own["text"]
        self.boards[g["key"]] = board
        self.keep_boards(TX.tr_later("Billboard"))
        return g["key"]

    @registry.panel_action("flow.remove_billboard", "Remove the scene's billboard")
    def remove_billboard(self, key):
        """Take scene `key`'s own billboard off: its closed card shows its first shot's
        picture again, or the billboard every scene was given."""
        g = self.group_by_key(key)
        if g["key"] not in self.boards:
            self.ctx.tip(TX.tr("This scene has no billboard of its own"), self.view)
            return None
        del self.boards[g["key"]]
        self.keep_boards(TX.tr_later("Remove a billboard"))
        return g["key"]

    @registry.panel_action("flow.billboards", "Give every scene a billboard…")
    def billboard_every(self, color=None):
        """Every scene's closed card shows a billboard: one color (asked in a window; from
        a script `color`, "#rrggbb"), each with its own scene's name as its text. It
        holds for every scene the cut has or comes to have, so none shows a picture; a
        scene given a billboard of its own keeps that one."""
        if color is None:
            sample = self.groups[0]["name"] if self.groups else "12"
            got = BB.ask(self.ctx, self.view.window(), sample, [], self.boards.get(SC.EVERY), lambda _i: None,
                         answers=self.ctx._shell.answers, command="flow.billboards", every="scene")
            if got is None:
                return None
            if got == "remove":
                return self.remove_billboards()
            color = got.get("color")
        if color is None or not QtGui.QColor.isValidColorName(color):
            raise RuntimeError(TX.tr("{color} is not a color: \"#rrggbb\"", color=repr(color)))
        self.boards[SC.EVERY] = {"color": QtGui.QColor(color).name()}
        self.keep_boards(TX.tr_later("Billboards for every scene"))
        return len(self.groups)

    @registry.panel_action("flow.remove_billboards", "Remove every billboard")
    def remove_billboards(self):
        """Every scene's billboard taken off, those given one by one too: each closed
        card shows its first shot's picture again."""
        if not self.boards:
            self.ctx.tip(TX.tr("No scene has a billboard"), self.view)
            return None
        self.boards = {}
        self.keep_boards(TX.tr_later("Remove every billboard"))
        return True

    def scene_or_card(self, key):
        """What `key` names, for joining: (its scene or None, its start, its end, its name).
        A scene's key ("scene:12"), or a card's: its scene's, or the card alone when it is
        in none."""
        key = str(key)
        if key.startswith("scene:") or any(g["key"] == key for g in self.groups):
            g = self.group_by_key(key)
        else:
            card = self.unit(key)
            if card is None or card not in self.cards or card.entry["kind"] != "item":
                raise RuntimeError(TX.tr("no such card in this cut"))
            g = self.group_of(self.cards.index(card))
            if g is None:
                return None, card.entry["start"], card.entry["start"] + card.entry["dur"], ""
        return g, g["start"], g["end"], g["name"]

    def scene_beside(self, key, after):
        """The scene next after (before) what `key` names in the cut, or None."""
        try:
            g, start, end, _ = self.scene_or_card(key)
        except RuntimeError:
            return None
        if after:
            return next((n for n in self.groups if n is not g and n["start"] >= end), None)
        return next((n for n in reversed(self.groups) if n is not g and n["end"] <= start), None)

    def join_scenes(self, key, after):
        g, start, end, name = self.scene_or_card(key)
        n = self.scene_beside(key, after)
        if n is None:
            raise RuntimeError(TX.tr("no scene after it in the cut") if after else TX.tr("no scene before it in the cut"))
        if g is not None:
            self.ctx.engine.join_scenes([g["key"], n["key"]], sequence=self.seq)
        else:  # a card in no scene becomes part of the scene beside it
            self.ctx.engine.join_scenes([n["key"]], items=[self.unit(key).entry["id"]], sequence=self.seq)
        self.read_timer.start()

    @registry.panel_action("flow.join_next_scene", "Join the scene with the next")
    def join_next_scene(self, key):
        """Scene `key` and the scene after it in the cut made one (12A and 12B as 12A–12B),
        with any card between them: one undo step. `key` may be a card's: its scene is
        joined, or the card itself, in no scene, becomes part of the next scene."""
        self.join_scenes(key, True)

    @registry.panel_action("flow.join_prev_scene", "Join the scene with the previous")
    def join_prev_scene(self, key):
        """Scene `key` and the scene before it in the cut made one, with any card between
        them: one undo step. `key` may be a card's: its scene is joined, or the card
        itself, in no scene, becomes part of the scene before it."""
        self.join_scenes(key, False)

    @registry.panel_action("flow.split_scene", "Split the scene at this card")
    def split_scene(self, key):
        """The scene card `key` is in split there: a new scene from that card to the scene's
        end, named after it (12 (2)), one undo step."""
        card = self.unit(key)
        g = self.group_of(self.cards.index(card)) if card in self.cards else None
        if g is None:
            raise RuntimeError(TX.tr("that card is in no scene"))
        if card.entry.get("id") == (self.scene_ids(g) or [None])[0]:
            raise RuntimeError(TX.tr("split at a card after the scene's first"))
        self.ctx.engine.split_scene(card.entry["id"], sequence=self.seq)
        self.read_timer.start()

    @registry.panel_action("flow.keep_own_scene", "Keep the shots taken in as their own scene")
    def keep_own_scene(self, key):
        """The cards from another scene that scene `key` took in (fewer than Settings'
        "shots taken in") kept as their own scene: one undo step."""
        g = self.group_by_key(key)
        if not g.get("borrowed"):
            raise RuntimeError(TX.tr("the scene took in no other scene's shots"))
        self.ctx.engine.keep_scene_shots(g["key"], sequence=self.seq)
        self.read_timer.start()

    @registry.panel_action("flow.group_scene", "Group as a scene")
    def group_scene(self):
        """The cards chosen grouped as one scene, named as you type: for footage whose
        names say no scene, or to group otherwise than they say. Kept with the sequence."""
        chosen = [c for c in self.cards if c.isSelected() and c.entry["kind"] == "item"]
        if not chosen:
            raise RuntimeError(TX.tr("choose the cards to group first"))
        name = self.ctx._shell.type_in(TX.tr("Group as a scene"), TX.tr("The scene's name:"))
        if not name:
            return
        self.group_named([c.entry["id"] for c in chosen], name.strip())

    def group_named(self, ids, name):
        self.ctx.engine.name_scene(name, items=ids, sequence=self.seq)
        self.read_timer.start()

    @registry.panel_action("flow.ungroup_scene", "Ungroup the scene")
    def ungroup_scene(self, key=None):
        """The cards chosen (or scene `key`'s) back to the scene their names say (none,
        without a slate)."""
        ids = self.scene_ids(self.group_by_key(key)) if key else [c.entry["id"] for c in self.cards if c.isSelected() and c.entry["kind"] == "item"]
        if not ids:
            raise RuntimeError(TX.tr("choose the cards first"))
        self.ctx.engine.name_scene("", items=ids, sequence=self.seq)
        self.read_timer.start()

    def stack_released(self, stack, moved):
        """A folded scene let go: a click goes to its start; let go on the thread between
        two others (or anywhere with Alt), the whole scene moves there in the cut; else
        it is only placed."""
        if not moved:
            num, den = self.rate
            try:
                self.ctx.engine.set_monitor("record")
                self.ctx.engine.seek_frame(round(stack.group["start"] * num / (F * den)))
            except Exception:  # noqa: BLE001
                pass
            return
        if self.lifting is stack or self.alt_held():
            self.drop_lifted(stack)
            return
        self.clear_space(stack)
        self.keep_places()  # a plain drag only places it
        self.untidy()
        self.commit(TX.tr_later("Move a closed scene"))

    # Room between cards: never edge to edge, so a wire always has a lane.

    def crowds(self, rect, unit):
        """The cards and closed scenes closer to `rect` than a lane (GAP) leaves, but `unit`."""
        room = rect.adjusted(-(GAP - 1), -(GAP - 1), GAP - 1, GAP - 1)
        others = self.units()
        if unit in self.loose:  # a loose card keeps clear of the other loose ones too (not those on the shelf)
            others = others + [c for c in self.loose if not c.entry.get("shelf")]
        return [u for u in others if u is not unit and u is not self.lifting and room.intersects(u.mapRectToScene(u.body()))]

    def clear_space(self, unit):
        """`unit` let go overlapping another, or closer than a lane: slid to the nearest
        place with a lane all round it (beside, above or below what it crowds, and so on),
        else under everything."""
        r = unit.mapRectToScene(unit.body())
        if not self.crowds(r, unit):
            return
        off = unit.pos() - r.topLeft()  # the body's corner to the item's place

        def spots(at):
            out = []
            for o in self.crowds(QtCore.QRectF(at, r.size()), unit):
                q = o.mapRectToScene(o.body())
                out += [QtCore.QPointF(q.left() - GAP - r.width(), at.y()), QtCore.QPointF(q.right() + GAP, at.y()),
                        QtCore.QPointF(at.x(), q.top() - GAP - r.height()), QtCore.QPointF(at.x(), q.bottom() + GAP)]
            return out
        tried, frontier, best = set(), [r.topLeft()], None
        for _ in range(4):  # out of what it crowds, then out of what that place crowds, ...
            nxt = []
            for at in frontier:
                for sp in spots(at):
                    k = (round(sp.x()), round(sp.y()))
                    if k in tried or sp.x() < 0 or sp.y() < 0:
                        continue
                    tried.add(k)
                    if not self.crowds(QtCore.QRectF(sp, r.size()), unit):
                        d = math.hypot(sp.x() - r.x(), sp.y() - r.y())
                        if best is None or d < best[0]:
                            best = (d, sp)
                    else:
                        nxt.append(sp)
            if best is not None:
                break
            frontier = nxt
        if best is None:  # nowhere near: under everything
            bottom = max(u.mapRectToScene(u.body()).bottom() for u in self.units() if u is not unit)
            best = (0, QtCore.QPointF(r.x(), bottom + GAP * 2))
        self.placing = True
        try:
            unit.setPos(best[1] + off)
        finally:
            self.placing = False
        self.thread_moved()

    # Tidy wires: none passing under a card.

    def blocked(self, path, a, b):
        """The cards and closed scenes `path` passes under, but its own two."""
        st = QtGui.QPainterPathStroker()
        st.setWidth(2)
        stroke = st.createStroke(path)
        box = stroke.boundingRect()  # the stroke's: a straight wire's own box has no height, and meets nothing
        return [u for u, r in self.unit_rects() if u is not a and u is not b and box.intersects(r) and stroke.intersects(r)]

    def unit_rects(self):
        """Each card and closed scene on the thread with where it lies (a little inside its
        edge), kept until one moves: routing a reel's wires asks thousands of times."""
        if self.rects is None:
            self.rects = [(u, u.mapRectToScene(u.body()).adjusted(2, 2, -2, -2)) for u in self.units()]
        return self.rects

    def route(self, a, b):
        """Joints for the wire from `a` to `b` that pass under no card: the fewest that do
        (one bend, then two), through the lanes between rows and columns, the shortest of
        those; None if none does."""
        ra, rb = a.mapRectToScene(a.body()), b.mapRectToScene(b.body())
        pa, pb = ra.center(), rb.center()
        span = ra.united(rb).adjusted(-3 * (CARD_W + GAP), -3 * (card_height() + 2 * GAP), 3 * (CARD_W + GAP), 3 * (card_height() + 2 * GAP))
        near_units = [r.adjusted(-2, -2, 2, 2) for _, r in self.unit_rects() if span.intersects(r)]
        ys = sorted({round(q.top() - GAP) for q in near_units} | {round(q.bottom() + GAP) for q in near_units})
        xs = sorted({round(q.left() - GAP / 2) for q in near_units} | {round(q.right() + GAP / 2) for q in near_units})
        tries = [[(pa.x(), y)] for y in ys] + [[(pb.x(), y)] for y in ys] + [[(x, pa.y())] for x in xs] + [[(x, pb.y())] for x in xs]
        tries += [[(pa.x(), y), (pb.x(), y)] for y in ys] + [[(x, pa.y()), (x, pb.y())] for x in xs]

        def length(run):
            q = [pa] + [QtCore.QPointF(x, y) for x, y in run] + [pb]
            return sum(math.hypot(v.x() - u.x(), v.y() - u.y()) for u, v in zip(q, q[1:]))
        free = lambda pt: not any(q.adjusted(-6, -6, 6, 6).contains(QtCore.QPointF(*pt)) for q in near_units)  # noqa: E731
        for n in (1, 2):
            for run in sorted((t for t in tries if len(t) == n and all(free(pt) for pt in t)), key=length):
                if not self.blocked(wire(ra, rb, run), a, b):
                    return [[round(x), round(y)] for x, y in run]
        return None

    @registry.panel_action("flow.tidy_wires", "Tidy the wires")
    def tidy_wires(self):
        """Every wire of the thread passing under a card routed round it, through the lanes
        between cards, with the fewest joints that clear every card (ordinary joints, to
        drag or take away). Wires that pass under none are left as they are, joints and
        all. Put back as they were undoes it."""
        if not self.segs:
            raise RuntimeError(TX.tr("no thread here"))
        old = {k: [list(q) for q in v] for k, v in self.joints.items()}
        fixed, left = self.route_wires()
        if not fixed:
            self.ctx.say(TX.tr("Flow: no wire passes under a card") if not left else TX.trn("Flow: {n} wire found no lane", "Flow: {n} wires found no lane", left))
            return 0
        self.arranged[self.seq] = {"__joints__": old}
        self.keep_joints()
        self.place_joints()
        self.thread_moved()
        self.ctx.say(TX.tr("Flow: Tidied the wires: {fixed} routed round the cards, {left} found no lane; the cut is as it was", fixed=fixed, left=left) if left
                     else TX.tr("Flow: Tidied the wires: {fixed} routed round the cards; the cut is as it was", fixed=fixed))
        self.commit(TX.tr_later("Tidy the wires"))
        return fixed

    def route_wires(self):
        """Each wire passing under a card given joints round it: (routed, found no lane)."""
        fixed, left = 0, 0
        for a, b, path in list(self.segs):
            if not self.blocked(path, a, b):
                continue
            run = self.route(a, b)
            if run is None:
                left += 1
                continue
            self.joints[pair(a, b)] = run
            fixed += 1
        return fixed, left

    # Alt+drag: a card or a closed scene out of the flow and into the cut elsewhere.

    def alt_held(self):
        return bool(QtWidgets.QApplication.keyboardModifiers() & QtCore.Qt.KeyboardModifier.AltModifier) or getattr(self, "alt_drag", False)

    def dragging(self, unit):
        """A card or closed scene being dragged: with Alt held, out of the flow (its wires
        let go, its neighbours joined) and the place it would go into the cut lit."""
        if unit.entry["kind"] not in ("item", "stack"):
            return
        if self.lifting is not unit:
            if not self.alt_held() or (unit.pos() - getattr(unit, "pressed_at", unit.pos())).manhattanLength() <= 3:
                return
            self.lift(unit)
        self.light(unit.anchor())

    def lift(self, unit):
        self.lifting, self.lift_from = unit, getattr(unit, "pressed_at", unit.pos())
        self.thread_moved()

    def light(self, point):
        """The place in the cut nearest `point` for the card lifted, lit: the wire between
        two cards, or a stub before the first or after the last. Its index among the
        others."""
        others = [u for u in self.units() if u is not self.lifting]
        if not others:
            return None
        best, slot, path = None, None, QtGui.QPainterPath()
        for i in range(len(others) + 1):
            if 0 < i < len(others):
                w = self.wire_between(others[i - 1], others[i])
                d = min(math.hypot(q.x() - point.x(), q.y() - point.y()) for q in (w.pointAtPercent(k / 24) for k in range(25)))
            else:
                end = others[0] if i == 0 else others[-1]
                side, normal = facing(end.mapRectToScene(end.body()), point)
                w = QtGui.QPainterPath(side)
                w.lineTo(side + normal * 40)
                d = math.hypot(side.x() - point.x(), side.y() - point.y())
            if best is None or d < best:
                best, slot, path = d, i, w
        self.lit_slot = slot
        self.lit.setPath(path)
        return slot

    def end_lift(self):
        self.lifting, self.lit_slot = None, None
        self.lit.setPath(QtGui.QPainterPath())
        self.thread_moved()

    def cancel_lift(self):
        """Esc during an Alt+drag: the card back where it was, in the flow as it was."""
        unit = self.lifting
        if unit is None:
            return
        unit.cancelled = True
        self.placing = True
        try:
            unit.setPos(self.lift_from)
        finally:
            self.placing = False
        self.end_lift()

    def drop_lifted(self, unit):
        """An Alt+drag let go: into the cut at the place lit (one undo step); let go where it
        already is, back as it was."""
        if self.lifting is not unit:
            self.lift(unit)
        others = [u for u in self.units() if u is not unit]
        slot = self.light(unit.anchor())
        start, end = unit.entry["start"], unit.entry["start"] + unit.entry["dur"]
        target = None
        if slot is not None and others:
            target = others[slot].entry["start"] if slot < len(others) else others[-1].entry["start"] + others[-1].entry["dur"]
        if target is None or target in (start, end):
            self.cancel_lift()
            return
        self.clear_space(unit)
        self.end_lift()
        # Where it was let go, on the screen: it is chosen and brought back there once the
        # cut is read again (a tidy canvas is laid out afresh, and it would be lost).
        first = (self.scene_ids(unit.group) or [None])[0] if unit.entry["kind"] == "stack" else unit.entry.get("id")
        self.follow = (first, self.view.mapFromScene(unit.pos())) if first is not None else None
        if unit.entry["kind"] == "stack":
            self.move_scene(unit.group, target)
        else:
            self.move_to(unit, target)

    def move_scene(self, group, target):
        """The whole scene moved in the cut to `target` (a time in the cut as it is), one
        undo step, by the engine (MoveScene, cut through): an edit added at its first and
        last picture cut on every track, everything between moved. The sound it cut is
        said, as the setting says."""
        self.keep_places()
        try:
            got = self.ctx.engine.move_scene(scene=group["key"], at=target, sequence=self.seq)
        except Exception as ex:  # noqa: BLE001
            self.ctx.say(TX.tr("Flow: couldn't move the scene: {problem}", problem=ex))
            self.read_timer.start()
            return
        cut = got["cut"]
        self.last_cut = cut
        self.read_timer.start()
        if cut and got["sounds"] == "extend":
            self.ran_over(got.get("ran_over") or {})
        elif cut:
            self.tell_cut(group, cut, offer=got["sounds"] == "ask")

    def tell_cut(self, group, cut, offer=True):
        """A notice naming each sound the move cut, with Leave them, Show me, and (asked)
        Let them run over again."""
        self.close_notice()
        lines = []
        for c in cut:
            by = self.length_text(c["by"])
            lines.append(TX.tr("{label} ran past its last picture by {length}", label=c["label"], length=by) if c["edge"] == "out"
                         else TX.tr("{label} led its first picture by {length}", label=c["label"], length=by))
        buttons = [(TX.tr("Leave them"), self.close_notice), (TX.tr("Show me"), lambda: self.show_cut(cut))]
        if offer:
            buttons.append((TX.tr("Let them run over again"), lambda: (self.run_over(cut), self.close_notice()), "primary"))
        self.notice = C.Banner(self.ctx, TX.trn("{n} sound cut at scene {name}'s edges", "{n} sounds cut at scene {name}'s edges", len(cut), name=group["name"]),
                               TX.tr("{sounds}: now cut there.", sounds="; ".join(lines)), tone="warn", buttons=buttons, closable=True, on_close=self.close_notice)
        self.notice_box.addWidget(self.notice)
        self.cut_shown, self.notice_of = 0, (self.seq, cut)

    def close_notice(self):
        if self.notice is not None:
            self.notice.setParent(None)
            self.notice.deleteLater()
            self.notice = None

    def show_cut(self, cut):
        """The record monitor on each cut sound's cut in turn."""
        c = cut[getattr(self, "cut_shown", 0) % len(cut)]
        self.cut_shown = getattr(self, "cut_shown", 0) + 1
        num, den = self.rate
        try:
            self.ctx.engine.set_monitor("record")
            self.ctx.engine.seek_frame(round(c["now"] * num / (F * den)))
        except Exception:  # noqa: BLE001
            pass

    def run_over(self, cut):
        """Each cut sound extended back over its cut by as much as it ran before, onto the
        scene now beside it, where its track has room (nothing there); one undo step
        (the engine's RunSoundsOver)."""
        try:
            got = self.ctx.engine.run_sounds_over(cut, sequence=self.seq)
        except Exception as ex:  # noqa: BLE001
            self.ctx.say(TX.tr("Flow: couldn't let them run over: {problem}", problem=ex))
            return
        self.ran_over(got)

    def ran_over(self, got):
        if got.get("refused"):
            self.ctx.say(TX.tr("Flow: couldn't let them run over: {refused}", refused=got['refused']))
        elif got.get("kept"):
            self.ctx.say(TX.tr("Flow: no room to run over on {tracks}", tracks=", ".join(got["kept"])))
        self.read_timer.start()

    def link_cards(self):
        """A faint dashed line between cards cut from the same clip."""
        for ln in self.links:
            self.scene.removeItem(ln)
        self.links = []
        by_clip = {}
        for c in self.cards:
            if c.entry["kind"] == "item" and c.entry.get("clip"):
                by_clip.setdefault(c.entry["clip"], []).append(c)
        pen = QtGui.QPen(self.ctx.theme.color("line_strong"), 1.2, QtCore.Qt.PenStyle.DashLine)
        for group in by_clip.values():
            group = [c for c in group if c.isVisible()]
            for a, b in zip(group, group[1:]):
                item = Link(wire(a.mapRectToScene(a.body()), b.mapRectToScene(b.body())))
                item.setPen(pen)
                item.setZValue(-1)
                item.setToolTip(self.link_text(a, b))
                self.scene.addItem(item)
                self.links.append(item)

    def link_text(self, a, b):
        """Why a dashed line joins two cards: both cut from one clip, and what each uses."""
        ea, eb = a.entry, b.entry

        def used(en):
            return f"{self.length_text(en['source_in'])}–{self.length_text(en['source_in'] + en['dur'])}"
        if ea.get("name"):
            return TX.tr("Cards {a} and {b} are both cut from {name}: card {a} uses {used_a} of it, card {b} {used_b}. Choose either card to see every use of the clip.",
                         a=ea["no"], b=eb["no"], name=ea["name"], used_a=used(ea), used_b=used(eb))
        return TX.tr("Cards {a} and {b} are both cut from one clip: card {a} uses {used_a} of it, card {b} {used_b}. Choose either card to see every use of the clip.",
                     a=ea["no"], b=eb["no"], used_a=used(ea), used_b=used(eb))

    # A card's sound.

    def toggle_sound(self, card):
        """Its sound opened under it (every sound track under the piece, with waveforms),
        or closed again."""
        key = card.entry["key"]
        if key in self.sounds:
            self.scene.removeItem(self.sounds.pop(key))
            card.update()
            self.thread_moved()
            return
        s0, s1 = card.entry["start"], card.entry["start"] + card.entry["dur"]
        rows = []
        for t in self.audio:
            if not any(x["start"] < s1 and x["start"] + x["dur"] > s0 for x in (t.get("items") or [])):
                continue
            mins, maxs = [], []
            try:
                w = self.ctx.engine.waveform(s0, s1, 280, track=t["id"])
                mins, maxs = list(w.min), list(w.max)
            except Exception:  # noqa: BLE001  (the row stands, with no waveform)
                pass
            rows.append((t.get("label") or t.get("name") or "A", mins, maxs))
        if not rows:
            self.ctx.say(TX.tr("Flow: no sound under this piece"))
            return
        snd = Sound(self, card, rows)
        self.scene.addItem(snd)
        self.sounds[key] = snd
        card.update()
        self.thread_moved()

    # A card's source.

    def chosen_changed(self):
        chosen = [c for c in self.cards if c.isSelected() and c.entry["kind"] == "item"]
        self.close_uses()
        if len(chosen) == 1:
            self.open_uses(chosen[0])
        if not self.told:
            self.tell_timeline()

    def timeline_panel(self):
        sh = getattr(self.ctx, "_shell", None)
        h = next((h for h in sh.widgets.values() if h.panel["kind"] == "timeline" and h.instance is not None), None) if sh else None
        return h.instance if h is not None else None

    def chosen_items(self):
        """The timeline items of what is chosen here: a card's piece and the sound cut with
        it; a closed scene's everything on every track inside its stretch. Their ids, and
        the stretch they cover."""
        ids, lo, hi = set(), None, None
        units = [u for u in self.units() if u.isSelected() and u.entry["kind"] in ("item", "stack")]
        tl = self.ctx.engine.timeline(self.seq) if any(u.entry["kind"] == "stack" for u in units) else None
        for u in units:
            a, b = u.entry["start"], u.entry["start"] + u.entry["dur"]
            if u.entry["kind"] == "item":
                ids |= {u.entry["id"], *u.entry.get("linked", [])}
            else:
                ids |= {it["id"] for t in tl.get("tracks") or [] for it in t.get("items") or [] if it["start"] >= a and it["start"] + it["dur"] <= b}
            lo, hi = (a if lo is None else min(lo, a)), (b if hi is None else max(hi, b))
        return ids, lo, hi

    def tell_timeline(self):
        """What is chosen here chosen in the timeline too, scrolled into its view."""
        tl = self.timeline_panel()
        if tl is None or not self.seq or getattr(tl, "sequence", None) != self.seq:
            return
        try:
            ids, lo, hi = self.chosen_items()
        except Exception:  # noqa: BLE001  (the cut gone meanwhile: read again soon)
            return
        self.telling = True
        try:
            tl.select([{"id": i} for i in ids])
            if lo is not None:
                tl.show_stretch(lo, hi)
        finally:
            self.telling = False

    def choose_from_timeline(self, ids):
        """The timeline's pieces chosen: their cards chosen here (a piece in a closed scene,
        that scene's card), the first scrolled into view."""
        if self.telling or not self.cards:
            return
        ids = set(ids)
        want = []
        for i, c in enumerate(self.cards):
            if c.entry.get("id") in ids or ids & set(c.entry.get("linked", [])):
                g = self.group_of(i)
                u = self.stacks.get(g["key"]) if g is not None and g["key"] in self.folded else c
                if u is not None and u not in want:
                    want.append(u)
        now = [u for u in self.units() if u.isSelected()]
        if set(now) == set(want):
            return
        self.told = True
        self.scene.clearSelection()
        for u in want:
            u.setSelected(True)
        if want:
            self.view.ensureVisible(want[0].mapRectToScene(want[0].body()), 40, 40)
        QtCore.QTimer.singleShot(0, self.told_done)  # after the choosing's own echoes (chosen_changed, queued)

    def told_done(self):
        self.told = False

    @registry.panel_action("flow.mark_scene", "Mark the scene")
    def mark_scene(self, key=None):
        """The record sequence marked in and out round a scene (`key`; none given, the scene
        of the card or closed scene chosen): its first picture cut to its last."""
        if key is None:
            u = next((u for u in self.units() if u.isSelected()), None)
            if u is None:
                raise RuntimeError(TX.tr("choose a scene (or a card in one) first"))
            if u.entry["kind"] == "stack":
                key = u.entry["key"]
            else:
                g = self.group_of(self.cards.index(u)) if u in self.cards else None
                if g is None:
                    raise RuntimeError(TX.tr("that card is in no scene"))
                key = g["key"]
        g = self.group_by_key(key)
        self.ctx.engine.set_marks(self.seq, g["start"], g["end"])
        self.ctx.say(TX.tr("Flow: scene {name} marked, {length}", name=g["name"], length=self.length_text(g["end"] - g["start"])))

    def close_uses(self):
        if self.uses is not None:
            self.scene.removeItem(self.uses)
            self.uses = None

    def open_uses(self, card):
        """Card's source opened under it: where this cut and other sequences use its clip."""
        en = card.entry
        here = [(c.entry["source_in"], c.entry["dur"]) for c in self.cards if c.entry.get("clip") == en["clip"]]
        nos = [str(c.entry["no"]) for c in self.cards if c.entry.get("clip") == en["clip"]]
        this = TX.tr("This cut · card {no}", no=nos[0]) if len(nos) == 1 else TX.tr("This cut · cards {nos} and {last}", nos=", ".join(nos[:-1]), last=nos[-1])
        rows = [{"name": this, "ranges": here, "here": True}]
        self.uses = Uses(self, card, rows)
        self.scene.addItem(self.uses)
        self.uses.setPos(card.mapToScene(QtCore.QPointF(0, card_height() + 10)))
        if not en.get("media"):
            return
        # The other sequences' uses asked aside (aside.py): reading each took a second and
        # more at each card chosen, the shell held meanwhile.
        uses, seq = self.uses, self.seq
        self.uses.looking = True

        def got(answer):
            if self.uses is not uses:
                return  # closed, or another card's opened, since
            if isinstance(answer, Exception):
                self.ctx.say(TX.tr("Flow: other sequences' uses not read: {answer}", answer=answer))  # the cut's own uses still show
                answer = []
            uses.found(answer)
        self.asked_aside().ask("uses", lambda e: other_uses(e, en, seq), got)

    def choose_items(self, ids):
        """These pieces' cards chosen (what another face had chosen), now or once read."""
        self.pending_chosen = set(ids)
        if self.cards:
            self.scene.clearSelection()
            for c in self.cards:
                if c.entry.get("id") in self.pending_chosen:
                    c.setSelected(True)

    # Joins.

    def seg_at(self, point):
        """The wire `point` is on: (card before, card after, its path), or None."""
        return next((sg for sg in self.segs if near(sg[2], point)), None)

    def wire_between(self, a, b):
        """The thread's path from `a` to `b` as drawn if they are joined, else straight."""
        sg = next((sg for sg in self.segs if sg[0] is a and sg[1] is b), None)
        if sg is not None:
            return sg[2]
        path = QtGui.QPainterPath(a.anchor())
        path.lineTo(b.anchor())
        return path

    def join_at(self, point):
        """The join whose stretch of thread `point` is on: the index of the card after it."""
        sg = self.seg_at(point)
        return self.cards.index(sg[1]) if sg is not None and sg[1] in self.cards else None

    def choose_join(self, j):
        """Join `j` chosen: the record monitor on its cut."""
        self.join = j
        self.join_key = self.cards[j].entry["key"]  # the card after it: the join is found again by it after an edit
        self.go_to(self.cards[j])
        self.show_band()

    def trim_join(self):
        """Into trim mode on the chosen join: the timeline's, with its keys."""
        from ... import trim_view as TV
        if not TV.mode(self.ctx._shell if hasattr(self.ctx, "_shell") else None):
            self.ctx.run("trim.mode")
        QtCore.QTimer.singleShot(100, self.show_band)

    def show_band(self):
        """A band round the chosen join's two cards: outlined while it is chosen, filled
        faintly while trim mode is on."""
        import shiboken6
        if not shiboken6.isValid(self.band):
            return
        from ... import trim_view as TV
        j = self.join
        if j is None or j >= len(self.cards) or j < 1 or not (self.cards[j - 1].isVisible() and self.cards[j].isVisible()):
            self.band.setPath(QtGui.QPainterPath())  # none chosen, or its cards inside a closed scene
            return
        a, b = self.cards[j - 1], self.cards[j]
        # Under a scene's name (written in the 24 px over its cards) and round the cards' knots.
        r = a.mapRectToScene(a.body()).united(b.mapRectToScene(b.body())).adjusted(-8, -4, 8, 2 * Knot.R + 9)
        path = QtGui.QPainterPath()
        path.addRoundedRect(r, 12, 12)
        self.band.setPath(path)
        t = self.ctx.theme
        on = TV.mode(getattr(self.ctx, "_shell", None))
        self.band.setPen(QtGui.QPen(t.color("trim"), 2 if on else 1.2, QtCore.Qt.PenStyle.SolidLine if on else QtCore.Qt.PenStyle.DashLine))
        self.band.setBrush(t.color("trim", 30) if on else QtCore.Qt.BrushStyle.NoBrush)

    def slot_at(self, card, point):
        """The place in the cut a card dropped at `point` goes: the index of the card it
        goes before among the others, if `point` is on the thread between two of them;
        else None."""
        others = [c for c in self.cards if c is not card]
        return next((i + 1 for i in range(len(others) - 1) if near(self.wire_between(others[i], others[i + 1]), point)), None)

    # Dropping.

    def released(self, card, moved):
        """A card let go: a click puts the record monitor on it; a drag places it, or,
        let go on the thread between two others, moves it there in the cut."""
        if card.entry["kind"] == "loose":
            if moved:
                self.put_in(card)
            return
        if not moved:
            self.go_to(card)
            return
        if card.entry["kind"] == "item" and (self.lifting is card or self.alt_held()):
            self.drop_lifted(card)
            return
        self.clear_space(card)
        self.keep_places()  # a plain drag only places it
        self.untidy()
        self.commit(TX.tr_later("Move a card"))

    def put_in(self, card):
        """A loose card let go: on a gap's card it fills the gap, on a card in the cut it
        replaces that piece at the same length, on the thread between two cards it is
        inserted there; anywhere else it is only placed."""
        en = card.entry
        point = card.anchor()
        if self.on_shelf(card):  # onto the shelf: kept there, in its row
            en["shelf"] = True
            self.lay_shelf()
            self.keep_working()
            return
        if en.get("shelf"):  # off the shelf: loose on the canvas where it was let go
            en["shelf"] = False
            card.setZValue(2)
            self.lay_shelf()
        under = next((c for c in self.cards if c.body().contains(c.mapFromScene(point))), None)
        e = self.ctx.engine
        tracks = next((c.get("tracks") for c in e.clips(ids=[en["clip"]]) if "error" not in c), None) or ["V1"]
        # Its picture onto the thread's track, whatever the sequence's patch says; its sound as patched.
        pic = next((tr for tr in tracks if tr.startswith("V")), None)
        patch = {pic: self.v1} if pic else None
        try:
            if under is not None and under.entry["kind"] == "gap":
                e.edit_source("overwrite", self.seq, en["clip"], tracks, en["source_in"], under.entry["dur"], under.entry["start"],
                              patch=patch, label=TX.tr("Fill the gap"))
            elif under is not None:
                e.edit_source("overwrite", self.seq, en["clip"], tracks, en["source_in"], under.entry["dur"], under.entry["start"],
                              patch=patch, label=TX.tr("Replace"))
            else:
                slot = self.slot_at(card, point)
                if slot is None:
                    self.clear_space(card)  # only placed: never left over another card
                    self.keep_working()
                    return
                at = self.cards[slot].entry["start"] if slot < len(self.cards) else self.cards[-1].entry["start"] + self.cards[-1].entry["dur"]
                e.edit_source("insert", self.seq, en["clip"], tracks, en["source_in"], en["dur"], at, patch=patch, label=TX.tr("Insert"))
        except Exception as ex:  # noqa: BLE001
            self.ctx.say(TX.tr("Flow: couldn't put it in: {problem}", problem=ex))
            self.keep_working()
            return
        self.loose.remove(card)
        self.scene.removeItem(card)
        self.keep_working()
        self.read_timer.start()

    def keep_places(self):
        if not self.seq:
            return
        places = {c.entry["key"]: [round(c.x()), round(c.y())] for c in self.cards}
        places.update({st.entry["key"]: [round(st.x()), round(st.y())] for st in self.stacks.values()})
        self.ctx.engine.set_view(self.seq, PLACES, places)

    def move_to(self, card, target):
        """`card`'s piece (and the sound cut with it) moved in the cut to `target` (a time
        in the cut as it is), one undo step."""
        en = card.entry
        by = target - en["start"] - (en["dur"] if target > en["start"] else 0)
        self.keep_places()
        try:
            self.ctx.engine.move([en["id"]] + en["linked"], by=by, mode="insert", label=TX.tr("Move in the cut"))
        except Exception as ex:  # noqa: BLE001
            self.ctx.say(TX.tr("Flow: couldn't move it in the cut: {problem}", problem=ex))
        self.read_timer.start()

    def move_in_cut(self, card, others, slot):
        """`card`'s piece (and the sound cut with it) moved in the cut to before
        others[slot] (the end, past the last), as one undo step."""
        en = card.entry
        target = others[slot].entry["start"] if slot < len(others) else others[-1].entry["start"] + others[-1].entry["dur"]
        # Moved later, it lands where it goes once its own stretch is taken out.
        by = target - en["start"] - (en["dur"] if target > en["start"] else 0)
        self.keep_places()
        try:
            self.ctx.engine.move([en["id"]] + en["linked"], by=by, mode="insert", label=TX.tr("Move in the cut"))
        except Exception as ex:  # noqa: BLE001
            self.ctx.say(TX.tr("Flow: couldn't move it in the cut: {problem}", problem=ex))
        self.read_timer.start()

    def go_to(self, card):
        """The record monitor on the piece's first frame."""
        num, den = self.rate
        frame = round(card.entry["start"] * num / (F * den))
        e = self.ctx.engine
        try:
            e.set_monitor("record")
            e.seek_frame(frame)
        except Exception as ex:  # noqa: BLE001
            self.ctx.say(TX.tr("Flow: couldn't go there: {problem}", problem=ex))

    # Views.

    def set_size(self, how):
        """Cards the same size, or each as wide as its piece is long. A card that grows
        pushes those after it in its row along (and one that shrinks draws them back), so
        none is left under another; a tidied canvas is laid out again."""
        if (how == "length") == self.by_length:
            return
        before = {c: (c.x(), c.y(), c.width()) for c in self.cards}
        for c in self.cards:
            c.prepareGeometryChange()  # before its shape changes: the scene keeps where it was drawn
        self.by_length = how == "length"
        self.ctx.set_args(cards=how)
        self.placing = True
        try:
            for c in self.cards:
                x, y, _w = before[c]
                grown = sum(o.width() - w for o, (ox, oy, w) in before.items() if o is not c and abs(oy - y) < card_height() / 2 and ox < x)
                if grown:
                    c.setPos(x + grown, y)
                c.update()
        finally:
            self.placing = False
        self.thread_moved()
        if self.tidied:
            self.retidy()
        else:
            for u in self.units():
                self.clear_space(u)
            self.keep_places()

    # The canvas's own undo: its changes are no step of the project (they change how the
    # cut is laid out, never the cut), so Ctrl+Z here undoes them first, newest first, and
    # the project's own steps in the order they came between them.

    def state(self):
        """The canvas as it is: where every card and closed scene sits, the joints, the
        direction, wrapping and the scenes closed."""
        places = {c.entry["key"]: [round(c.x()), round(c.y())] for c in self.cards}
        places.update({st.entry["key"]: [round(st.x()), round(st.y())] for st in self.stacks.values()})
        return {"places": places, "joints": {k: [list(q) for q in v] for k, v in self.joints.items() if v},
                "direction": self.direction, "wrap": self.wrap, "folded": sorted(self.folded), "scope": self.scope, "tidied": self.tidied,
                "boards": {k: dict(v) for k, v in self.boards.items()}}

    def commit(self, what):
        """A change to the canvas made: undoable with Ctrl+Z here (the redos let go)."""
        if not self.seq:
            return
        now = self.state()
        before = self.last_state
        self.last_state = now
        if before is None or before == now:
            return
        try:
            head = self.ctx.engine.project(header=True).get("head", 0)  # only what it is: the whole project is seconds to send
        except Exception:  # noqa: BLE001
            head = 0
        self.undos.setdefault(self.seq, []).append((what, before, now, head))
        self.redos.pop(self.seq, None)

    def restore(self, state):
        e = self.ctx.engine
        e.set_view(self.seq, PLACES, state["places"])
        e.set_view(self.seq, JOINTS, state["joints"])
        e.set_view(self.seq, DIRECTION, state["direction"])
        e.set_view(self.seq, WRAP, state["wrap"])
        e.set_view(self.seq, SC.FOLDED, state["folded"])
        e.set_view(self.seq, SCOPE, state.get("scope", ""))
        e.set_view(self.seq, TIDIED, bool(state.get("tidied")))
        e.set_view(self.seq, SC.BOARDS, state.get("boards") or {})
        self.read()

    def head(self):
        try:
            p = self.ctx.engine.project(header=True)
            return p.get("head", 0), p.get("undo"), p.get("redo")
        except Exception:  # noqa: BLE001
            return 0, None, None

    @registry.panel_action("flow.undo", "Undo, the canvas's changes first")
    def undo(self):
        """The newest change, the canvas's own (where cards sit, joints, tidying, closing
        scenes) or the project's, whichever came last: the canvas's are undone here,
        newest first, and the project's step by the shell's Undo when it is newer."""
        head, label, _ = self.head()
        mine = self.undos.get(self.seq) or []
        if mine and mine[-1][3] >= head:
            what, before, after, at = mine.pop()
            self.restore(before)
            self.redos.setdefault(self.seq, []).append((what, before, after, at))
            self.ctx.say(TX.tr("Flow: Undo {what}, on the canvas", what=TX.tr(what)))
            return what
        if not label:
            raise RuntimeError(TX.tr("nothing to undo"))
        self.ctx.say(TX.tr("Flow: Undo {label}, in the project: the canvas has nothing newer", label=label))
        self.ctx.run("editbrain.undo")
        return label

    @registry.panel_action("flow.redo", "Redo, the canvas's changes in their turn")
    def redo(self):
        """The change undone last, the canvas's or the project's, in the order they came."""
        head, _, label = self.head()
        mine = self.redos.get(self.seq) or []
        if mine and mine[-1][3] == head:
            what, before, after, at = mine.pop()
            self.restore(after)
            self.undos.setdefault(self.seq, []).append((what, before, after, at))
            self.ctx.say(TX.tr("Flow: Redo {what}, on the canvas", what=TX.tr(what)))
            return what
        if not label:
            raise RuntimeError(TX.tr("nothing to redo"))
        self.ctx.run("editbrain.redo")
        return label

    # Arranging: where the cards sit, never the cut.

    def unit(self, key):
        """The card or closed scene with this key (a piece's id, "gap:…" or "scene:…")."""
        key = str(key)
        u = next((u for u in self.units() if u.entry["key"] == key), None) or next((c for c in self.cards if c.entry["key"] == key), None)
        if u is None:
            raise RuntimeError(TX.tr("no such card in this cut"))
        return u

    def chosen_keys(self):
        """The cards and closed scenes chosen, in cut order."""
        return [u.entry["key"] for u in self.units() if u.isSelected()]

    def lay_out(self, units, x0, y0, direction=None, across=None, room=None):
        """{key: [x, y]}: `units` in order from (x0, y0), in `direction` (the sequence's),
        `across` to a line, or wrapped at `room`, as lines of text."""
        return flow_positions([(u.entry["key"], u.width(), u.body().height()) for u in units], x0, y0,
                              direction or self.direction, room=room, across=across, gap=self.along())

    def put_places(self, places, said, commit=True):
        """Cards and closed scenes moved to `places`, the thread drawn once; where they were
        kept for Put back as they were. The cut is not changed."""
        units = {u.entry["key"]: u for u in self.units()}
        moved = {k: v for k, v in places.items() if k in units and [round(units[k].x()), round(units[k].y())] != list(v)}
        if not moved:
            return 0
        self.arranged[self.seq] = {k: [round(units[k].x()), round(units[k].y())] for k in moved}
        self.placing = True
        try:
            for k, (x, y) in moved.items():
                units[k].setPos(x, y)
        finally:
            self.placing = False
        self.thread_moved()
        self.keep_places()
        self.ctx.say(TX.trn("Flow: {said}: {n} card moved on the canvas; the cut is as it was", "Flow: {said}: {n} cards moved on the canvas; the cut is as it was", len(moved), said=TX.tr(said)))
        if commit:
            self.commit(said)
        return len(moved)

    def arranging(self, keys, least=2):
        units = self.units()
        keys = [str(k) for k in keys] if keys else self.chosen_keys()
        chosen = [u for u in units if u.entry["key"] in set(keys)]
        if len(chosen) < least:
            raise RuntimeError(TX.tr("choose {least} or more cards (or closed scenes) first", least=least))
        return chosen

    def line_up(self, keys, how):
        chosen = self.arranging(keys)
        self.untidy()
        x0, y0 = min(u.x() for u in chosen), min(u.y() for u in chosen)
        if how == "row":  # along a row the way the cut runs across (right to left, else left to right)
            places = self.lay_out(chosen, x0, y0, "rtl" if self.direction == "rtl" else "ltr")
        elif how == "column":
            places = self.lay_out(chosen, x0, y0, "btt" if self.direction == "btt" else "ttb")
        else:
            places = self.lay_out(chosen, x0, y0, across=math.ceil(math.sqrt(len(chosen))))
        return self.put_places(places, {"row": "In a row", "column": "In a column", "grid": "As a grid"}[how])

    @registry.panel_action("flow.arrange_row", "Line the chosen cards up in a row")
    def arrange_row(self, keys=None):
        """The chosen cards and closed scenes in a row from the group's top-left, in cut
        order. Only where they sit changes, never the cut; Put back as they were undoes it."""
        return self.line_up(keys, "row")

    @registry.panel_action("flow.arrange_column", "Line the chosen cards up in a column")
    def arrange_column(self, keys=None):
        """The chosen cards and closed scenes in a column from the group's top-left, in cut
        order."""
        return self.line_up(keys, "column")

    @registry.panel_action("flow.arrange_grid", "Put the chosen cards in a grid")
    def arrange_grid(self, keys=None):
        """The chosen cards and closed scenes in a near-square grid from the group's
        top-left, in cut order."""
        return self.line_up(keys, "grid")

    @registry.panel_action("flow.straighten", "Straighten the cards onto the grid")
    def straighten(self, keys=None):
        """Each card and closed scene (the chosen, or with none chosen every one) onto the
        nearest row and the canvas's dots, so each moves only a little; one landing on
        another in its row goes on past it."""
        units = self.units()
        chosen = self.arranging(keys, least=1) if keys or self.chosen_keys() else units
        self.untidy()
        pitch, dot = card_height() + GAP * 2, 20
        row_of = {u.entry["key"]: max(0, round((u.y() - GAP) / pitch)) for u in units}
        taken = {}  # row: [(x0, x1)] of the cards staying
        mine = {u.entry["key"] for u in chosen}
        for u in units:
            if u.entry["key"] not in mine:
                taken.setdefault(row_of[u.entry["key"]], []).append((u.x(), u.x() + u.width()))
        places = {}
        for u in sorted(chosen, key=lambda u: (row_of[u.entry["key"]], u.x())):
            r = row_of[u.entry["key"]]
            x = max(GAP, round(u.x() / dot) * dot)
            spans = taken.setdefault(r, [])
            moved = True
            while moved:
                moved = False
                for a, b in spans:
                    if x < b + GAP and x + u.width() + GAP > a:
                        x = math.ceil((b + GAP) / dot) * dot
                        moved = True
            spans.append((x, x + u.width()))
            places[u.entry["key"]] = [round(x), round(GAP + r * pitch)]
        return self.put_places(places, TX.tr_later("Straightened"))

    @registry.panel_action("flow.rows", "Tidy the whole cut")
    def put_in_rows(self, what=TX.tr_later("Tidy the whole cut")):
        """Every card and closed scene laid out again in cut order, in the sequence's
        direction, wrapped at the canvas's edge unless Wrap is off; the thread's joints
        cleared and the wires tidied afresh (none passing under a card). The cut is not
        changed; Put back as they were puts the cards and the wires back."""
        old = {k: [list(q) for q in v] for k, v in self.joints.items()}
        self.joints = {}
        n = self.put_places(self.lay_out(self.units(), GAP, GAP, room=self.room()), TX.tr_later("Tidied"), commit=False)
        self.thread_moved()
        fixed, _ = self.route_wires()
        self.keep_joints()
        self.place_joints()
        self.thread_moved()
        if n or old or fixed:
            back = self.arranged.get(self.seq) if n else {}
            self.arranged[self.seq] = {**(back or {}), "__joints__": old}
        self.tidied = True  # kept tidy through edits to the cut, till something is placed by hand
        self.ctx.engine.set_view(self.seq, TIDIED, True)
        self.commit(what)
        return n

    def retidy(self):
        """A tidied canvas laid out again after an edit to the cut (a scene moved, a card
        moved in the cut, an undo): in cut order, the wires tidied; quietly, no step of
        the canvas's own undo, and nothing done when it is laid out so already."""
        places = self.lay_out(self.units(), GAP, GAP, room=self.room())
        units = {u.entry["key"]: u for u in self.units()}
        if all([round(units[k].x()), round(units[k].y())] == list(v) for k, v in places.items() if k in units) and not any(
                self.blocked(sg[2], sg[0], sg[1]) for sg in self.segs):
            return
        self.placing = True
        try:
            for k, (x, y) in places.items():
                if k in units:
                    units[k].setPos(x, y)
        finally:
            self.placing = False
        self.joints = {}
        self.thread_moved()
        self.route_wires()
        self.keep_places()
        self.keep_joints()
        self.place_joints()
        self.thread_moved()

    def untidy(self):
        """Something placed by hand: the canvas no longer laid out again after each edit."""
        if self.tidied:
            self.tidied = False
            self.ctx.engine.set_view(self.seq, TIDIED, False)

    @registry.panel_action("flow.set_direction", "Lay the cards out in a direction")
    def set_direction(self, how="ltr"):
        """How the cut runs on the canvas: left to right, right to left, top to bottom or
        bottom to top (`how`: ltr, rtl, ttb, btt), kept with the sequence; the whole cut
        tidied that way."""
        if how not in dict(DIRECTIONS):
            raise RuntimeError(TX.tr("no direction {how}: ltr, rtl, ttb or btt", how=repr(how)))
        self.direction = how
        self.ctx.engine.set_view(self.seq, DIRECTION, how)
        return self.put_in_rows()

    @registry.panel_action("flow.set_wrap", "Wrap the cut at the canvas's edge")
    def set_wrap(self, on=None):
        """Tidy wraps the cut at the canvas's edge as lines of text (on), or lays it out as
        one long row or column (off; the map shows where you are); none given, the other
        way. Kept with the sequence; the whole cut tidied so."""
        self.wrap = (not self.wrap) if on is None else bool(on)
        self.ctx.engine.set_view(self.seq, WRAP, self.wrap)
        if getattr(self, "wrap_toggle", None) is not None:
            self.wrap_toggle.blockSignals(True)
            self.wrap_toggle.setChecked(self.wrap)
            self.wrap_toggle.blockSignals(False)
        return self.put_in_rows()

    @registry.panel_action("flow.set_roomy", "Leave room for a card between cards")
    def set_roomy(self, on=None):
        """Tidy leaves room between one card and the next for another to be put there (on),
        or a lane's width (off); none given, the other way. One setting for every sequence
        (Settings ▸ Editing too); the whole cut tidied so."""
        on = (not self.roomy()) if on is None else bool(on)
        self.ctx.engine.set_preference(ROOMY, on)
        return self.put_in_rows()

    @registry.panel_action("flow.toggle_map", "Show or hide the canvas map")
    def toggle_map(self):
        """The canvas in small over a corner, the part in view marked: on or off, one
        setting for every sequence."""
        on = not MAPS.map_pref(self.ctx.engine)["on"]
        MAPS.keep(self.ctx.engine, on=on)
        self.map.sync()
        if getattr(self, "map_toggle", None) is not None:
            self.map_toggle.blockSignals(True)
            self.map_toggle.setChecked(on)
            self.map_toggle.blockSignals(False)

    # The thread's joints.

    def place_joints(self):
        """A handle on each joint of the thread."""
        for j in self.joint_items:
            self.scene.removeItem(j)
        self.joint_items = []
        t = self.ctx.theme
        self.placing = True
        try:
            for key, pts in self.joints.items():
                for n, (x, y) in enumerate(pts):
                    j = Joint(self, key, n)
                    j.setBrush(t.color("thread"))
                    j.setPen(QtGui.QPen(t.color("surface"), 1.5))
                    j.setPos(x, y)
                    self.scene.addItem(j)
                    self.joint_items.append(j)
        finally:
            self.placing = False

    def keep_joints(self):
        if self.seq:
            self.ctx.engine.set_view(self.seq, JOINTS, {k: v for k, v in self.joints.items() if v})

    def add_joint(self, point):
        """A joint where `point` is on the thread, in its wire's run where it bends least."""
        sg = self.seg_at(point)
        if sg is None:
            return
        a, b, _ = sg
        key = pair(a, b)
        pts = self.joints.get(key) or []
        p = [round(point.x()), round(point.y())]

        def length(run):
            q = [a.anchor()] + [QtCore.QPointF(x, y) for x, y in run] + [b.anchor()]
            return sum(math.hypot(v.x() - u.x(), v.y() - u.y()) for u, v in zip(q, q[1:]))
        self.joints[key] = min((pts[:i] + [p] + pts[i:] for i in range(len(pts) + 1)), key=length)
        self.untidy()
        self.keep_joints()
        self.place_joints()
        self.thread_moved()
        self.commit(TX.tr_later("Add a joint"))

    def remove_joint(self, key, n=None):
        """Joint `n` of the join `key` (pair()) taken away (none given, all of that wire's)."""
        pts = self.joints.get(key) or []
        if n is None:
            pts = []
        elif n < len(pts):
            pts = pts[:n] + pts[n + 1:]
        if pts:
            self.joints[key] = pts
        else:
            self.joints.pop(key, None)
        self.untidy()
        self.keep_joints()
        self.place_joints()
        self.thread_moved()
        self.commit(TX.tr_later("Remove a joint") if n is not None else TX.tr_later("Remove the joints"))

    def thread_menu(self, point, at):
        """The thread's right-click: trim the join, a joint here, or this wire's joints taken away."""
        from ... import menus as M
        a, b, _ = self.seg_at(point)
        m = M.Menu(self.ctx, "flow.thread", TX.tr("The thread"), help="panel/flow.canvas", parent=self.view)
        j = self.cards.index(b) if b in self.cards else None
        m.do(TX.tr("Trim this join"), lambda: (self.choose_join(j), self.trim_join()), why=None if j else TX.tr("a closed scene's join: open it to trim"))
        m.do(TX.tr("Add a joint here"), lambda: self.add_joint(point), key="Alt+double-click")
        key = pair(a, b)
        m.do(TX.tr("Remove this join's joints"), lambda: self.remove_joint(key), why=None if self.joints.get(key) else TX.tr("it has none"))
        m.sep()
        m.command("flow.tidy_wires", TX.tr("Tidy the wires"))
        m.exec(at)

    def joint_menu(self, joint, at):
        from ... import menus as M
        m = M.Menu(self.ctx, "flow.thread", TX.tr("Joint"), help="panel/flow.canvas", parent=self.view)
        m.do(TX.tr("Remove this joint"), lambda: self.remove_joint(joint.key, joint.n), key="Alt+double-click")
        m.do(TX.tr("Remove this join's joints"), lambda: self.remove_joint(joint.key))
        m.sep()
        m.command("flow.tidy_wires", TX.tr("Tidy the wires"))
        m.exec(at)

    @registry.panel_action("flow.arrange_back", "Put the cards back as they were")
    def arrange_back(self):
        """The cards and closed scenes the last arrange moved, back where they were."""
        before = self.arranged.pop(self.seq, None)
        if not before:
            raise RuntimeError(TX.tr("nothing arranged yet"))
        joints = before.pop("__joints__", None)
        n = self.put_places(before, TX.tr_later("Put back"), commit=False) if before else 0
        if joints is not None:  # the wires as they were too (Tidy the wires, Tidy the whole cut)
            self.joints = joints
            self.keep_joints()
            self.place_joints()
            self.thread_moved()
            if not before:
                self.ctx.say(TX.tr("Flow: Put back: the wires as they were"))
        self.arranged.pop(self.seq, None)  # putting back is not itself put back
        self.commit(TX.tr_later("Put back as they were"))
        return n or len(joints or {})

    def arrange_menu(self, m, keys):
        """Arrange's entries into `m` (a menus.Menu), for `keys` (the cards chosen)."""
        few = None if len(keys) >= 2 else TX.tr("choose two or more cards first")
        m.command("flow.arrange_row", TX.tr("In a row"), why=few, keys=keys)
        m.command("flow.arrange_column", TX.tr("In a column"), why=few, keys=keys)
        m.command("flow.arrange_grid", TX.tr("As a grid"), why=few, keys=keys)
        m.command("flow.straighten", TX.tr("Straighten onto the grid") if keys else TX.tr("Straighten everything onto the grid"), keys=keys)
        m.sep()
        lay = m.sub(TX.tr("Lay out"))
        for how, title in DIRECTIONS:
            lay.command("flow.set_direction", TX.tr(title), checked=self.direction == how, how=how)
        m.command("flow.set_wrap", TX.tr("Wrap at the canvas's edge"), checked=self.wrap, on=not self.wrap)
        m.command("flow.set_roomy", TX.tr("Leave room for a card between cards"), checked=self.roomy(), on=not self.roomy())
        m.command("flow.rows", TX.tr("Tidy the whole cut"), why=None if self.cards else TX.tr("no cut here"))
        m.command("flow.tidy_wires", TX.tr("Tidy the wires"), why=None if self.segs else TX.tr("no thread here"))
        m.command("flow.arrange_back", TX.tr("Put back as they were"), why=None if self.arranged.get(self.seq) else TX.tr("nothing arranged yet"))

    def arrange_from_header(self):
        from ... import menus as M
        m = M.Menu(self.ctx, "flow.arrange", TX.tr("Arrange"), help="panel/flow.canvas", parent=self.view)
        self.arrange_menu(m, self.chosen_keys())
        b = self.arrange_button
        m.exec(b.mapToGlobal(QtCore.QPoint(0, b.height())))

    # Right-clicks.

    def more_menu(self, at):
        """The bare canvas's right-click, and ⋯: showing shots or scenes, and arranging."""
        from ... import menus as M
        m = M.Menu(self.ctx, "flow.canvas", TX.tr("Flow"), help="panel/flow.canvas")
        allc = bool(self.groups) and self.folded >= {g["key"] for g in self.groups}
        none = TX.tr("no scenes in this cut") if not self.groups else None
        m.command("flow.scenes", TX.tr("Close every scene"), why=none or (TX.tr("every scene is closed") if allc else None), how="scenes")
        m.command("flow.scenes", TX.tr("Open every scene"), why=none or (None if self.folded else TX.tr("every scene is open")), how="shots")
        chosen = [c for c in self.cards if c.isSelected() and c.entry["kind"] == "item"]
        m.command("flow.group_scene", why=None if chosen else TX.tr("choose the cards to group first"))
        m.command("flow.ungroup_scene", why=None if chosen else TX.tr("choose the cards first"))
        m.command("flow.billboards", TX.tr("Billboards for every scene…"), why=none)
        m.command("flow.remove_billboards", TX.tr("Remove every billboard"), why=None if self.boards else TX.tr("no scene has a billboard"))
        m.sep()
        m.command("flow.tidy_wires", TX.tr("Tidy the wires"), why=None if self.segs else TX.tr("no thread here"))
        self.arrange_menu(m.sub(TX.tr("Arrange")), self.chosen_keys())
        m.exec(at)
        return True

    def scene_menu(self, m, g, en):
        """The scene commands, the same on a card's, an open scene's and a closed scene's
        right-click: for scene `g` (None: the card is in none) and the card clicked (`en`;
        None on a scene itself). What can't be done there is gray, with why."""
        key = f"scene:{g['key']}" if g is not None else None
        at = key or (en["key"] if en is not None and en["kind"] == "item" else None)
        named = f" {g['name']}" if g is not None and en is not None else ""  # on a card: which scene
        no_scene = None if g is not None else TX.tr("this card is in no scene")
        closed = g is not None and g["key"] in self.folded
        if closed:
            m.command("flow.open_scene", TX.tr("Open the scene"), key=key)
        else:
            m.command("flow.close_scene", TX.tr("Close scene {scene} into one card", scene=named.strip()) if named else TX.tr("Close the scene into one card"), why=no_scene, key=key)
        m.command("flow.mark_scene", TX.tr("Mark scene {scene}", scene=named.strip()) if named else TX.tr("Mark the scene"), why=no_scene, key=key)
        m.command("flow.rename_scene", TX.tr("Rename the scene…"), why=no_scene, key=key)
        own = g is not None and g["key"] in self.boards
        m.command("flow.billboard", TX.tr("Change billboard…") if own else TX.tr("Make billboard…"), why=no_scene, key=key)
        m.command("flow.remove_billboard", TX.tr("Remove billboard"), key=key,
                  why=no_scene or (None if own else TX.tr("every scene's: Remove every billboard takes it off") if SC.EVERY in self.boards else TX.tr("it has no billboard")))
        m.sep()
        nowhere = TX.tr("a gap is in no scene") if at is None else None
        m.command("flow.join_prev_scene", TX.tr("Join with the previous scene"),
                  why=nowhere or (None if self.scene_beside(at, False) is not None else TX.tr("no scene before it")), key=at)
        m.command("flow.join_next_scene", TX.tr("Join with the next scene"),
                  why=nowhere or (None if self.scene_beside(at, True) is not None else TX.tr("no scene after it")), key=at)
        if en is None:
            split = TX.tr("right-click the card to split at")
        elif g is None or en["kind"] != "item":
            split = no_scene or TX.tr("a gap is in no scene")
        else:
            split = TX.tr("it is the scene's first card") if self.scene_ids(g)[:1] == [en.get("id")] else None
        m.command("flow.split_scene", TX.tr("Split the scene at this card"), why=split, key=en["key"] if en is not None else None)
        if g is not None and g.get("borrowed"):
            m.command("flow.keep_own_scene", TX.tr("Keep the shots taken in as their own scene"), key=key)
        m.sep()
        chosen = [c for c in self.cards if c.isSelected() and c.entry["kind"] == "item"]
        m.command("flow.group_scene", why=None if chosen else TX.tr("choose the cards to group first"))
        if en is None and g is not None:
            m.command("flow.ungroup_scene", key=key)
        else:
            m.command("flow.ungroup_scene", why=None if chosen else TX.tr("choose the cards first"))

    def item_menu(self, it, at, point):
        """A card's, an open scene's or a closed scene's right-click at global `at` (scene
        `point`): it is chosen first, as a bin's frame is."""
        from ... import menus as M
        if isinstance(it, (Card, SC.Stack)) and not it.isSelected():
            self.scene.clearSelection()
            it.setSelected(True)
        if isinstance(it, SC.Outline) or isinstance(it, SC.Stack):
            g = it.group
            m = M.Menu(self.ctx, "flow.scene", TX.tr("Scene {scene}", scene=g["name"]), help="panel/flow.canvas", thing=g, parent=self.view)
            key = f"scene:{g['key']}"
            closed = g["key"] in self.folded
            m.command("flow.match_frame", TX.tr("Match frame (its first card)"), key=key)
            m.sep()
            self.scene_menu(m, g, None)
            m.sep()
            keys = self.chosen_keys() if isinstance(it, SC.Stack) else [self.cards[i].entry["key"] for i in g["members"]]
            self.arrange_menu(m.sub(TX.tr("Arrange")), keys)
            m.exec(at)
            return
        en = it.entry
        if en["kind"] == "loose":
            m = M.Menu(self.ctx, "flow.card", en.get("name") or TX.tr("Card"), help="panel/flow.canvas", thing=en, parent=self.view)
            m.command("editbrain.find_bin", TX.tr("Find in bin"), clip=en["clip"])
            m.exec(at)
            return
        local = it.mapFromScene(point)
        frac = max(0.0, min(1.0, local.x() / max(it.width(), 1.0)))
        under = en["start"] + int(frac * en["dur"]) if self.by_length else None
        m = M.Menu(self.ctx, "flow.card", TX.tr("Gap") if en["kind"] == "gap" else (en.get("name") or TX.tr("Card")), help="panel/flow.canvas", thing=en, parent=self.view)
        if en["kind"] == "item":
            m.command("flow.match_frame", TX.tr("Match frame"), key=en["key"], at=under)
        m.command("flow.play_from", TX.tr("Play from here"), key=en["key"], at=under)
        if en["kind"] == "item":
            m.command("editbrain.find_bin", TX.tr("Find in bin"), clip=en["clip"])
        m.sep()
        self.scene_menu(m, self.group_of(self.cards.index(it)) if it in self.cards else None, en)
        m.sep()
        self.arrange_menu(m.sub(TX.tr("Arrange")), self.chosen_keys())
        m.exec(at)

    # Match frame, and playing from a card.

    def card_of(self, key):
        """A card of the cut by its key; a closed scene's (\"scene:…\") its first piece."""
        if str(key).startswith("scene:"):
            g = self.group_by_key(key)
            return next(self.cards[i] for i in g["members"] if self.entries[i]["kind"] == "item")
        return self.unit(key)

    def frame_at(self, card, at):
        """Where in the cut to go on `card`: `at` (flicks in the cut) if given; else the
        record monitor's playhead while it is on the card; else its first frame."""
        en = card.entry
        if at is None:
            rec = self.ctx.monitors["record"]
            if (rec.sequence or 0) == self.seq:
                here = rec.frame * rec.frame_flicks()
                if en["start"] <= here < en["start"] + en["dur"]:
                    at = here
        if at is None:
            at = en["start"]
        num, den = self.rate
        ff = F * den // num
        return max(en["start"], min(int(at) // ff * ff, en["start"] + en["dur"] - 1))

    @registry.panel_action("flow.match_frame", "Match frame on a card")
    def match_frame(self, key=None, at=None):
        """The card's clip (`key`; none given, the one chosen) loaded into the source
        monitor at the frame that plays there, marked in at it: the record monitor's frame
        while it is on the card, else the frame under the pointer with cards by length,
        else the card's first. A closed scene's: its first card's first frame."""
        if key is None:
            keys = self.chosen_keys()
            if len(keys) != 1:
                raise RuntimeError(TX.tr("choose one card first"))
            key = keys[0]
        card = self.card_of(key)
        en = card.entry
        if en["kind"] != "item":
            raise RuntimeError(TX.tr("a gap has no clip to match"))
        where = en["start"] if str(key).startswith("scene:") else self.frame_at(card, at)
        self.ctx.engine.match_frame(item=en["item"]["id"], at=where)

    @registry.panel_action("flow.play_from", "Play from a card")
    def play_from(self, key=None, at=None):
        """The record monitor playing from the card (`key`; none given, the one chosen):
        from the frame under the pointer with cards by length, else its first."""
        if key is None:
            keys = self.chosen_keys()
            if len(keys) != 1:
                raise RuntimeError(TX.tr("choose one card first"))
            key = keys[0]
        card = self.card_of(key)
        num, den = self.rate
        start = card.entry["start"] if at is None else self.frame_at(card, at)
        e = self.ctx.engine
        e.set_monitor("record")
        e.seek_frame(round(start * num / (F * den)))
        e.play()

    def length_text(self, flicks):
        secs = flicks / F
        num, den = self.rate
        fps = num / den
        whole = int(secs)
        frames = int(round((secs - whole) * fps))
        if frames >= round(fps):
            whole, frames = whole + 1, 0
        return f"{whole}:{frames:02d}"


def _reasons():
    from ... import icons as I
    I.NOT_BUTTONS["flow.rows"] = "a once-in-a-while tidy, on the Flow canvas's right-click"  # not text


_reasons()


def _scene_reasons():
    from ... import icons as I
    for n in ("flow.group_scene", "flow.ungroup_scene", "flow.arrange_row", "flow.arrange_column", "flow.arrange_grid",
              "flow.straighten", "flow.arrange_back"):
        I.NOT_BUTTONS[n] = "on the Flow canvas's right-click and its Arrange button, for the cards chosen"  # not text
    for n in ("flow.close_scene", "flow.open_scene", "flow.rename_scene", "flow.join_next_scene", "flow.join_prev_scene", "flow.split_scene",
              "flow.keep_own_scene", "flow.match_frame", "flow.play_from", "flow.billboard", "flow.remove_billboard"):
        I.NOT_BUTTONS[n] = "takes a card or a scene: on its right-click in Flow"  # not text
    for n in ("flow.billboards", "flow.remove_billboards"):
        I.NOT_BUTTONS[n] = "set once for a cut: on the Flow canvas's right-click"  # not text
    I.NOT_BUTTONS["flow.scenes"] = "Flow's Shots | Scenes, in its header"  # not text
    I.NOT_BUTTONS["flow.set_direction"] = "Flow's Arrange ▸ Lay out (its header and right-click)"  # not text
    I.NOT_BUTTONS["flow.set_wrap"] = "Flow's Wrap, in its header, and Arrange"  # not text
    I.NOT_BUTTONS["flow.set_roomy"] = "Flow's Arrange (its header and right-click), and Settings ▸ Editing"  # not text
    I.NOT_BUTTONS["flow.mark_scene"] = "takes a scene: on a scene's or a card's right-click in Flow"  # not text
    I.NOT_BUTTONS["flow.undo"] = "Ctrl+Z on the Flow canvas: Undo, its own changes first"  # not text
    I.NOT_BUTTONS["flow.redo"] = "Ctrl+R on the Flow canvas: Redo, its own changes in their turn"  # not text
    I.NOT_BUTTONS["flow.timeline_under"] = "Flow's Timeline switch, in its header"  # not text
    I.NOT_BUTTONS["flow.tidy_wires"] = "the Flow canvas's right-click (the canvas, the thread, a joint) and Arrange"  # not text
    I.NOT_BUTTONS["flow.toggle_map"] = "Flow's Map, in its header, and Alt+M"  # not text


_scene_reasons()
