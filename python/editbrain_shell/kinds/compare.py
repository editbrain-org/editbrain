"""The Compare panel, the heart of the Compare page: two versions of a cut, A over B,
their pieces joined by ribbons, and the changes between them listed by block (a scene,
under its marker), each watched and then taken into the result or left.

Down and Up go from change to change, Right and Left open and close a block; choosing
one puts it in the source monitor, A's or B's (Tab flips them), parked at its loop: Space
plays it round, from the handles before to the handles after. Enter takes it (a block:
all of it) into the result, a new version of A made at the first take and put beside A
in the bin, which the record monitor then loops round the change, with its own pre-roll
and post-roll; Backspace leaves it. F5 puts a yellow "follow-up" marker there, on the
result (on B before there is one), for work to do after; Ctrl+F5 with a note. Esc or
Done goes back.

What was taken or left is kept with A (its view, not undone), so comparing the same two
again goes on from there. Three-way (a base chosen too), a change B made to what A
changed too is marked as a conflict, to be decided by watching."""

from PySide6 import QtCore, QtGui, QtWidgets

from editbrain import registry
from editbrain import text as TX
from editbrain_shell import compare as C
from editbrain_shell import controls as CT
from editbrain_shell import help as H
from editbrain_shell import menus as M
from editbrain_shell.overflow import FlowLayout, OverflowRow

FLICKS = 705_600_000
LANE_H, GAP_H, MARGIN, OVER_H = 14, 56, 8, 12
KEPT = "compare"  # the view key on A's first reel: what was taken and left
MARK = {"taken": "✓", "left": "✕", "decide": "•"}
# The action bar: every command a key gives here, as a button with its key chip, grouped:
# going through the changes, watching, marking, and deciding (Take, the bar's primary).
BAR = (("compare.previous", "compare.next", "compare.open_block", "compare.close_block"),
       ("compare.play", "compare.flip", "compare.play_result"),
       ("compare.follow_up", "compare.follow_up_note"),
       ("compare.leave", "compare.take"))
BAR_TEXT = {"compare.previous": TX.tr_later("Previous"), "compare.next": TX.tr_later("Next"), "compare.open_block": TX.tr_later("Open block"),
            "compare.close_block": TX.tr_later("Close block"), "compare.play": TX.tr_later("Play"), "compare.flip": "A or B",
            "compare.play_result": TX.tr_later("Play in result"), "compare.follow_up": "Follow-up",
            "compare.follow_up_note": TX.tr_later("Follow-up with note"), "compare.leave": TX.tr_later("Leave"), "compare.take": TX.tr_later("Take")}


def order(labels):
    """Track labels as a timeline stacks them: picture highest first, then sound."""
    def key(t):
        n = int("".join(ch for ch in t if ch.isdigit()) or 0)
        return (0, -n) if t.startswith("V") else (1, n)
    return sorted(labels, key=key)


def hatch(p, r, colour):
    """Bold diagonal stripes of `colour` over rect `r`."""
    p.save()
    p.setClipRect(r, QtCore.Qt.ClipOperation.IntersectClip)
    p.setPen(QtGui.QPen(colour, 2.5))
    x = r.left() - r.height()
    while x < r.right():
        p.drawLine(QtCore.QPointF(x, r.bottom()), QtCore.QPointF(x + r.height(), r.top()))
        x += 6
    p.restore()


def arrow(p, th, x0, x1, y, top, bottom, label, fm, tail):
    """A trim's arrow: a tick at the old cut (x0), a line to the new cut (x1) with its
    head there, and how far beside it, outside the shot (after a tail, before a head)."""
    pen = QtGui.QPen(th.color("clip_text"), 1.5)
    p.setPen(pen)
    p.drawLine(QtCore.QPointF(x0, top), QtCore.QPointF(x0, bottom))
    p.drawLine(QtCore.QPointF(x0, y), QtCore.QPointF(x1, y))
    d = 4 if x1 >= x0 else -4
    p.setBrush(th.color("clip_text"))
    p.drawPolygon(QtGui.QPolygonF([QtCore.QPointF(x1, y), QtCore.QPointF(x1 - d, y - 3.5), QtCore.QPointF(x1 - d, y + 3.5)]))
    p.setBrush(QtCore.Qt.BrushStyle.NoBrush)
    w = fm.horizontalAdvance(label) + 4
    lx = max(x0, x1) + 3 if tail else min(x0, x1) - w - 1
    box = QtCore.QRectF(lx, top - 1, w, bottom - top + 2)
    p.fillRect(box, th.color("lane", 220))
    p.drawText(box, QtCore.Qt.AlignmentFlag.AlignCenter, label)


class Lanes(QtWidgets.QWidget):
    """A's tracks over B's, the pieces joined by ribbons, in a view that slides: each
    side lined up on the block chosen, with the handles either side; the whole cut in
    the strip over them. A click chooses the change it is on; the wheel slides,
    Ctrl+wheel zooms, a drag slides, a click in the strip goes there."""

    def __init__(self, panel):
        super().__init__()
        self.o = panel
        self.setMinimumHeight(160)
        self.hits = []  # (rect, change index)
        self.view = None  # {"a": (from, to), "b": (from, to)} in flicks, each side's own; None: the whole cut
        self.anim = QtCore.QVariantAnimation(self, duration=220, startValue=0.0, endValue=1.0)
        self.anim.setEasingCurve(QtCore.QEasingCurve.Type.OutCubic)
        self.anim.valueChanged.connect(self.step_anim)
        self.anim_from = self.anim_to = None
        self.drag = None

    def whole(self):
        n = max(self.o.length("a"), self.o.length("b"), FLICKS)
        return {"a": (0, n), "b": (0, n)}

    def shown(self):
        return self.view or self.whole()

    def go(self, view, animate=True):
        """Slide to `view` (None: the whole cut)."""
        target = view or self.whole()
        if not animate or not self.isVisible():
            self.view = view
            self.update()
            return
        self.anim.stop()
        self.anim_from, self.anim_to, self.anim_final = self.shown(), target, view
        self.anim.start()

    def step_anim(self, f):
        a, b = self.anim_from, self.anim_to
        self.view = {k: (a[k][0] + (b[k][0] - a[k][0]) * f, a[k][1] + (b[k][1] - a[k][1]) * f) for k in ("a", "b")}
        if f >= 1.0:
            self.view = self.anim_final
        self.update()

    def focus_block(self, n):
        """Line A and B up on block `n`: its changes on each side, with the handles."""
        o = self.o
        if not o.c or n is None:
            return
        h = round(C.handles(o.ctx.engine) * FLICKS)
        ext = {"a": [], "b": []}
        for m in o.c["blocks"][n]["changes"]:
            d = o.c["changes"][m]
            for side in ("a", "b"):
                sp = d[side]
                if sp:
                    at = o.reel_at.get(sp["sequence"], (0, 0))[0]
                    ext[side] += [at + sp["start"], at + sp["end"]]
                else:
                    g = o.ghost_at(d, side)
                    if g is not None:
                        ext[side] += [g, g]
        for side, other in (("a", "b"), ("b", "a")):
            if not ext[side]:
                ext[side] = list(ext[other])
        if not ext["a"]:
            return
        span = max(max(ext["a"]) - min(ext["a"]), max(ext["b"]) - min(ext["b"]), FLICKS) + 2 * h
        self.go({k: (min(ext[k]) - h, min(ext[k]) - h + span) for k in ("a", "b")})

    def layout_of(self):
        o = self.o
        tracks = [t for t in order(o.labels) if o.track in ("", t)]
        a_top = MARGIN + OVER_H + 20
        b_top = a_top + len(tracks) * LANE_H + GAP_H
        return tracks, a_top, b_top

    def x_of(self, t, side):
        lo, hi = self.shown()[side]
        w = max(self.width() - 2 * MARGIN, 10)
        return MARGIN + w * (t - lo) / max(hi - lo, 1)

    def paint_overview(self, p, th):
        """The whole cut, B's (A's where B has nothing), its changes as ticks, the view as a box."""
        o = self.o
        n = max(o.length("a"), o.length("b"), 1)
        w = max(self.width() - 2 * MARGIN, 10)
        x = lambda t: MARGIN + w * t / n  # noqa: E731
        p.fillRect(QtCore.QRectF(MARGIN, MARGIN, w, OVER_H), th.color("lane"))
        for k, d in enumerate(o.c["changes"]):
            if k not in o.shown_changes:
                continue
            sp = d["b"] or d["a"]
            at = o.reel_at.get(sp["sequence"], (0, 0))[0] + sp["start"]
            p.fillRect(QtCore.QRectF(x(at), MARGIN + 1, 2, OVER_H - 2), o.colour_of(k))
        lo, hi = self.shown()["b"]
        p.setPen(QtGui.QPen(th.color("selected"), 1.5))
        p.setBrush(QtCore.Qt.BrushStyle.NoBrush)
        p.drawRect(QtCore.QRectF(x(max(lo, 0)), MARGIN, max(x(min(hi, n)) - x(max(lo, 0)), 3), OVER_H))

    def paintEvent(self, _):
        o = self.o
        p = QtGui.QPainter(self)
        th = o.ctx.theme
        p.fillRect(self.rect(), th.color("lane_edge"))
        self.hits = []
        if not o.c:
            p.end()
            return
        tracks, a_top, b_top = self.layout_of()
        fm = p.fontMetrics()
        self.paint_overview(p, th)
        p.setClipRect(QtCore.QRectF(MARGIN, a_top - 18, self.width() - 2 * MARGIN, self.height()))
        self.setMinimumHeight(b_top + len(tracks) * LANE_H + fm.height() + 8)  # room for B's name under its tracks
        p.setPen(th.color("header_text"))
        p.drawText(MARGIN + 2, a_top - 4, f"A  {o.names('a')}")
        p.drawText(MARGIN + 2, b_top + len(tracks) * LANE_H + fm.ascent() + 2, f"B  {o.names('b')}")
        row = {t: n for n, t in enumerate(tracks)}
        # Ribbons first, under the pieces: the top track shown's pairs.
        rib = tracks[0] if tracks else None
        for m in o.c["pairs"]:
            sa, sb = o.span_of("a", m["a"]), o.span_of("b", m["b"])
            if not sa or not sb or sa[0] != rib:
                continue
            changed = m["change"] is not None
            col = o.colour_of(m["change"]) if changed else th.color("header_text")
            col.setAlpha(150 if changed else 45)
            y0, y1 = a_top + len(tracks) * LANE_H, b_top
            mid = (y0 + y1) / 2
            xa0, xa1, xb0, xb1 = self.x_of(sa[1], "a"), self.x_of(sa[2], "a"), self.x_of(sb[1], "b"), self.x_of(sb[2], "b")
            if max(xa1, xb1) < 0 or min(xa0, xb0) > self.width():
                continue
            path = QtGui.QPainterPath(QtCore.QPointF(xa0, y0))
            path.cubicTo(xa0, mid, xb0, mid, xb0, y1)
            path.lineTo(xb1, y1)
            path.cubicTo(xb1, mid, xa1, mid, xa1, y0)
            path.closeSubpath()
            p.fillPath(path, col)
        for side, top in (("a", a_top), ("b", b_top)):
            for t in tracks:
                y = top + row[t] * LANE_H
                p.fillRect(QtCore.QRectF(MARGIN, y, self.width() - 2 * MARGIN, LANE_H - 1), th.color("lane"))
            for it in o.items[side].values():
                if it["track"] not in row:
                    continue
                n = o.change_of.get(it["id"])
                y = top + row[it["track"]] * LANE_H
                x0, x1 = self.x_of(it["start"], side), self.x_of(it["end"], side)
                if x1 < 0 or x0 > self.width():
                    continue
                r = QtCore.QRectF(x0, y + 1, max(x1 - x0, 1), LANE_H - 3)
                base = th.color("clip_video" if it["track"].startswith("V") else "clip_audio")
                p.fillRect(r, o.colour_of(n) if n is not None else base.darker(150))
                if n is not None and r.width() > 30:
                    r = r.intersected(QtCore.QRectF(MARGIN, r.top(), self.width() - 2 * MARGIN, r.height())) or r
                    st = o.status(o.c["changes"][n])
                    text = {"taken": "\u2713 ", "left": "\u2715 "}.get(st, "") + word(o.c["changes"][n])
                    p.setPen(th.color("transition_text") if st != "left" else th.color("header_text"))
                    p.drawText(r.adjusted(3, 0, -2, 0), QtCore.Qt.AlignmentFlag.AlignVCenter | QtCore.Qt.AlignmentFlag.AlignLeft,
                               fm.elidedText(text, QtCore.Qt.TextElideMode.ElideRight, int(r.width() - 5)))
                if n is not None and o.status(o.c["changes"][n]) == "taken":
                    p.setPen(QtGui.QPen(th.color("clip_text"), 1))
                    p.drawRect(r.adjusted(0, 0, -1, -1))
                if n is not None and o.conflict(n):
                    p.setPen(QtGui.QPen(th.color("compare_conflict"), 2, QtCore.Qt.PenStyle.DashLine))
                    p.drawRect(r.adjusted(0, 0, -1, -1))
                if n is not None and n == o.current:
                    p.setPen(QtGui.QPen(th.color("selected"), 2))
                    p.drawRect(r.adjusted(0, 0, -1, -1))
                if n is not None:
                    self.hits.append((r, n))
            # A trim: on B the frames it added, striped green; on A the frames it took off, striped red.
            for n, d in enumerate(o.c["changes"]):
                if n not in o.shown_changes or "trimmed" not in d["kinds"] or not (d["a"] and d["b"]) or d[side]["track"] not in row:
                    continue
                sp = d[side]
                head, tail = d["b"]["source_in"] - d["a"]["source_in"], d["b"]["source_out"] - d["a"]["source_out"]
                at = o.reel_at.get(sp["sequence"], (0, 0))[0]
                y = top + row[sp["track"]] * LANE_H
                # Each part as (the old cut, the new cut): B's extensions run out from where A
                # cut, A's shortenings in to where B cuts.
                if side == "b":
                    parts = [(sp["start"] - head, sp["start"], False)] if head < 0 else []
                    parts += [(sp["end"] - tail, sp["end"], True)] if tail > 0 else []
                    colour, sign = "compare_added", "+"
                else:
                    parts = [(sp["start"], sp["start"] + head, False)] if head > 0 else []
                    parts += [(sp["end"], sp["end"] + tail, True)] if tail < 0 else []
                    colour, sign = "compare_removed", "\u2212"
                ff = o.reel_at.get(sp["sequence"], (0, FLICKS // 24))[1]
                for old_cut, new_cut, at_tail in parts:
                    x0, x1 = self.x_of(at + old_cut, side), self.x_of(at + new_cut, side)
                    r = QtCore.QRectF(min(x0, x1), y + 1, max(abs(x1 - x0), 2), LANE_H - 3)
                    p.fillRect(r, th.color("lane"))
                    hatch(p, r, th.color(colour))
                    arrow(p, th, x0, x1, y + LANE_H / 2 - 1, y + 1, y + LANE_H - 2, f"{sign}{abs(new_cut - old_cut) // max(ff, 1)}f", fm, at_tail)
            # A removal is not in B, an addition not in A: where it would be, a thin mark.
            for n, d in enumerate(o.c["changes"]):
                if d[side] or n not in o.shown_changes:
                    continue
                other = d["b" if side == "a" else "a"]
                if not other or other["track"] not in row:
                    continue
                at = o.ghost_at(d, side)
                if at is None:
                    continue
                y = top + row[other["track"]] * LANE_H
                r = QtCore.QRectF(self.x_of(at, side) - 2, y, 4, LANE_H - 1)
                p.fillRect(r, o.colour_of(n))
                self.hits.append((r.adjusted(-3, 0, 3, 0), n))
        p.end()

    def mousePressEvent(self, ev):
        pos = ev.position()
        if pos.y() <= MARGIN + OVER_H + 2:  # the strip: go there, the view's width kept
            self.over(pos.x())
            self.drag = ("over", pos.x())
            return
        hit = next((n for r, n in self.hits if r.contains(pos)), None)
        if hit is not None:
            self.o.choose_change(hit)
        else:
            self.drag = ("slide", pos.x(), self.shown())

    def mouseMoveEvent(self, ev):
        if not self.drag:
            return
        if self.drag[0] == "over":
            self.over(ev.position().x())
            return
        _, x0, v = self.drag
        w = max(self.width() - 2 * MARGIN, 10)
        by = -(ev.position().x() - x0) * (v["b"][1] - v["b"][0]) / w
        self.view = {k: (v[k][0] + by, v[k][1] + by) for k in ("a", "b")}
        self.update()

    def mouseReleaseEvent(self, _):
        self.drag = None

    def over(self, x):
        n = max(self.o.length("a"), self.o.length("b"), 1)
        t = (x - MARGIN) / max(self.width() - 2 * MARGIN, 10) * n
        v = self.shown()
        by = t - (v["b"][0] + v["b"][1]) / 2
        self.anim.stop()
        self.view = {k: (v[k][0] + by, v[k][1] + by) for k in ("a", "b")}
        self.update()

    def wheelEvent(self, ev):
        steps = ev.angleDelta().y() / 120 or ev.angleDelta().x() / 120
        if not steps:
            return
        v = self.shown()
        self.anim.stop()
        if ev.modifiers() & QtCore.Qt.KeyboardModifier.ControlModifier:  # zoom about the mouse
            f = 0.8 ** steps
            frac = (ev.position().x() - MARGIN) / max(self.width() - 2 * MARGIN, 10)
            self.view = {k: (v[k][0] + (v[k][1] - v[k][0]) * frac * (1 - f), v[k][0] + (v[k][1] - v[k][0]) * frac * (1 - f) + (v[k][1] - v[k][0]) * f)
                         for k in ("a", "b")}
        else:
            by = -steps * 0.15 * (v["b"][1] - v["b"][0])
            self.view = {k: (v[k][0] + by, v[k][1] + by) for k in ("a", "b")}
        self.update()
        ev.accept()


# What taking a change does to the result, by its kind (the first that fits).
TAKING = [("moved", TX.tr_later("the shot is moved to where B has it")), ("replaced", TX.tr_later("B's shot is put in place of A's")),
          ("added", TX.tr_later("B's shot is spliced in")), ("removed", TX.tr_later("the shot is cut out, what follows closing up")),
          ("trimmed", TX.tr_later("the shot is trimmed as B has it (a ripple trim)")), ("slipped", TX.tr_later("the shot is slipped to B's frames")),
          ("sound", TX.tr_later("B's levels and pan are set")), ("transition", TX.tr_later("B's transition is put on")), ("off", TX.tr_later("it is turned on or off as B has it")),
          ("finishing", TX.tr_later("B's color and effects are set")), ("shifted", TX.tr_later("the track is lined up with B from here (a hole put in or taken out)"))]
LANE_WORDS = {"moved": "moved", "replaced": "replaced", "added": "added", "removed": "removed", "trimmed": "trim", "slipped": "slip",
              "sound": "sound", "transition": "trans", "off": "off", "finishing": "finish", "shifted": "shift"}


KIND_COLOURS = [("moved", "compare_moved"), ("replaced", "compare_replaced"), ("added", "compare_added"), ("removed", "compare_removed"),
                ("trimmed", "compare_trimmed")]


def colour_name(kinds):
    """The theme color of a change: by what it does, moves first."""
    return next((c for k, c in KIND_COLOURS if k in kinds), "compare_changed")


def word(d):
    """What a change is, written on its piece."""
    k = d["kinds"]
    if "trimmed" in k and "moved" not in k and d["a"] and d["b"]:
        la, lb = d["a"]["end"] - d["a"]["start"], d["b"]["end"] - d["b"]["start"]
        return "extended" if lb > la else "shortened" if lb < la else "trim"
    return LANE_WORDS.get(k[0], "")


def taking(kinds):
    return next((TX.tr(t) for k, t in TAKING if k in kinds), TX.tr("it is made as B has it"))


class Key(QtWidgets.QWidget):
    """The color key under the lanes: what each color and shape means."""

    ENTRIES = [("swatch", "compare_removed", TX.tr_later("Taken out")), ("swatch", "compare_added", TX.tr_later("Put in")), ("swatch", "compare_moved", TX.tr_later("Moved")),
               ("swatch", "compare_trimmed", TX.tr_later("Trimmed")), ("stripes", "compare_added", TX.tr_later("Extended, on B: frames added, arrow old cut \u2192 new")),
               ("stripes", "compare_removed", TX.tr_later("Shortened, on A: frames taken off, arrow old cut \u2192 new")), ("swatch", "compare_replaced", TX.tr_later("Replaced")),
               ("swatch", "compare_changed", TX.tr_later("Changed in place: sound, transition, slip, color")),
               ("swatch", None, TX.tr_later("The same in both (picture, sound)")),
               ("taken", "compare_moved", TX.tr_later("\u2713 outlined: taken into the result")), ("left", "compare_moved", TX.tr_later("\u2715 faded: left as A has it")),
               ("ribbon", None, TX.tr_later("Ribbon: the same shot in A and B; slanted when it moved in time")),
               ("mark", "compare_removed", TX.tr_later("Mark: where a shot on one side only would be on the other"))]

    def __init__(self, panel):
        super().__init__()
        self.o = panel
        self.setMinimumHeight(40)

    def entries(self):
        e = list(self.ENTRIES)
        if self.o.base:
            e.insert(11, ("conflict", "compare_conflict", TX.tr_later("Dashed: both versions changed it")))
        return e

    def paintEvent(self, _):
        p = QtGui.QPainter(self)
        th = self.o.ctx.theme
        fm = p.fontMetrics()
        x, y, h = MARGIN, 2, fm.height()
        for shape, colour, text in self.entries():
            text = TX.tr(text)
            w = 22 + fm.horizontalAdvance(text) + 14
            if x + w > self.width() and x > MARGIN:
                x, y = MARGIN, y + h + 4
            box = QtCore.QRectF(x, y + 2, 16, h - 4)
            if shape == "swatch" and colour:
                p.fillRect(box, th.color(colour))
            elif shape == "swatch":  # picture over sound, as the lanes draw them
                p.fillRect(box.adjusted(0, 0, 0, -box.height() / 2), th.color("clip_video").darker(150))
                p.fillRect(box.adjusted(0, box.height() / 2, 0, 0), th.color("clip_audio").darker(150))
            elif shape == "stripes":
                p.fillRect(box, th.color("lane"))
                hatch(p, box, th.color(colour))
                p.setPen(QtGui.QPen(th.color("clip_text"), 1.5))
                p.drawLine(QtCore.QPointF(x + 1, y + 2), QtCore.QPointF(x + 1, y + h - 2))
                p.drawLine(QtCore.QPointF(x + 1, y + h / 2), QtCore.QPointF(x + 15, y + h / 2))
                p.setBrush(th.color("clip_text"))
                p.drawPolygon(QtGui.QPolygonF([QtCore.QPointF(x + 16, y + h / 2), QtCore.QPointF(x + 12, y + h / 2 - 3), QtCore.QPointF(x + 12, y + h / 2 + 3)]))
                p.setBrush(QtCore.Qt.BrushStyle.NoBrush)
            elif shape in ("taken", "left", "conflict"):
                c = th.color(colour)
                if shape == "left":
                    c.setAlpha(70)
                p.fillRect(box, c if shape != "conflict" else th.color("lane"))
                if shape != "left":
                    p.setPen(QtGui.QPen(th.color("clip_text") if shape == "taken" else c, 1 if shape == "taken" else 2,
                                        QtCore.Qt.PenStyle.SolidLine if shape == "taken" else QtCore.Qt.PenStyle.DashLine))
                    p.drawRect(box.adjusted(0, 0, -1, -1))
            elif shape == "ribbon":
                path = QtGui.QPainterPath(QtCore.QPointF(x, y + 2))
                path.cubicTo(x, y + h / 2, x + 6, y + h / 2, x + 6, y + h - 2)
                path.lineTo(x + 16, y + h - 2)
                path.cubicTo(x + 16, y + h / 2, x + 10, y + h / 2, x + 10, y + 2)
                path.closeSubpath()
                c = th.color("header_text")
                c.setAlpha(90)
                p.fillPath(path, c)
            else:
                p.fillRect(QtCore.QRectF(x + 6, y + 1, 4, h - 2), th.color(colour))
            p.setPen(th.color("header_text"))
            p.drawText(QtCore.QPointF(x + 22, y + fm.ascent()), text)
            x += w
        self.setMinimumHeight(int(y + h + 4))
        p.end()


@registry.panel("compare", "Compare")
class Compare(registry.Panel):
    """Two versions of a cut compared, change by change, and a result made of them."""

    keys = {"down": "compare.next", "up": "compare.previous", "right": "compare.open_block", "left": "compare.close_block",
            "enter": "compare.take", "return": "compare.take", "backspace": "compare.leave", "tab": "compare.flip",
            "space": "compare.play", "f5": "compare.follow_up", "ctrl+f5": "compare.follow_up_note", "escape": "compare.done"}
    menu_groups = [(None, ["compare.take", "compare.leave", "compare.play", "compare.play_result", "compare.flip", "compare.next",
                           "compare.previous", "compare.open_block", "compare.close_block", "compare.follow_up",
                           "compare.follow_up_note", "compare.whole", "compare.swap"])]

    def build(self):
        args = self.ctx.args
        self.a, self.b = list(args.get("a") or []), list(args.get("b") or [])
        self.base, self.result = list(args.get("base") or []), list(args.get("result") or [])
        self.bin = args.get("bin") or 0
        self.unrelated = bool(args.get("unrelated"))
        self.side, self.track, self.current, self.zoomed = "b", "", None, None
        self.c, self.rc, self.labels = None, None, set()
        self.partners = {}  # a change's key: the keys of the changes B made together with it
        self.items = {"a": {}, "b": {}, "r": {}}
        self.change_of, self.shown_changes, self.reel_at = {}, set(), {}
        self.taken, self.left, self.decided = set(), set(), set()
        self.loops = {}  # monitor: (sequence, from frame, to frame)
        self.active = "source"
        self.read_timer = QtCore.QTimer(singleShot=True, interval=0)
        self.read_timer.timeout.connect(self.read)

        th = self.ctx.theme
        sp2, sp3 = int(th.size("space_2")), int(th.size("space_3"))
        root = QtWidgets.QWidget()
        lay = QtWidgets.QVBoxLayout(root)
        lay.setContentsMargins(sp3, sp3, sp3, sp3)
        lay.setSpacing(sp2)
        # What this page is for, in words.
        self.banner = CT.Banner(self.ctx, TX.tr("Compare"), "", tone="info", closable=True)
        lay.addWidget(self.banner)
        self.what = QtWidgets.QLabel()
        self.what.setWordWrap(True)
        self.what.setMinimumWidth(1)
        lay.addWidget(self.what)
        # Every key's command as a button with its key chip (the same note: "a button panel
        # that gives click commands to all the keyboard commands in this window").
        self.bar = OverflowRow()
        gap = int(th.size("space_3"))
        first = True
        for group in BAR:
            for n, cmd in enumerate(group):
                b = CT.Button(self.ctx, TX.tr(BAR_TEXT[cmd]), kind="primary" if cmd == "compare.take" else "secondary", command=cmd)
                self.bar.add(b, trailing=cmd == "compare.take", gap=gap if n == 0 and not first else 0)
            first = False
        lay.addWidget(self.bar)
        split = QtWidgets.QSplitter(QtCore.Qt.Orientation.Horizontal)
        self.lanes = Lanes(self)
        left = QtWidgets.QWidget()
        ll = QtWidgets.QVBoxLayout(left)
        ll.setContentsMargins(0, 0, 0, 0)
        # In a scroll area: with many tracks the lanes' height held the whole page tall,
        # squeezing the monitors to a strip. The
        # wheel stays the lanes' (through time); the bar scrolls the tracks.
        lanes_scroll = QtWidgets.QScrollArea()
        lanes_scroll.setWidget(self.lanes)
        lanes_scroll.setWidgetResizable(True)
        lanes_scroll.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        lanes_scroll.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        ll.addWidget(lanes_scroll, 1)
        self.key = Key(self)
        ll.addWidget(self.key)
        self.doing = QtWidgets.QLabel()
        self.doing.setWordWrap(True)
        self.doing.setMinimumWidth(1)
        ll.addWidget(self.doing)
        split.addWidget(left)
        self.list = QtWidgets.QTreeWidget()
        self.list.setHeaderLabels([TX.tr("Change"), TX.tr("Where"), TX.tr("Status")])
        self.list.setColumnWidth(0, 260)
        self.list.setFocusPolicy(QtCore.Qt.FocusPolicy.StrongFocus)
        self.list.currentItemChanged.connect(self.row_changed)
        split.addWidget(self.list)
        split.setSizes([900, 500])
        lay.addWidget(split, 1)
        foot = FlowLayout()  # wraps when the panel is narrow
        e = self.ctx.engine
        self.spins = {}
        for key, read, text, tag in ((C.HANDLES, C.handles, "A and B handles", "compare.play"), (C.PREROLL, C.preroll, TX.tr("Result pre-roll"), "compare.play_result"),
                                     (C.POSTROLL, C.postroll, "Post-roll", "compare.play_result")):
            try:
                v = read(e)
            except Exception:  # noqa: BLE001  (no engine: the panel checker)
                v = 2.0
            label = QtWidgets.QLabel(text)
            CT.dim(label)
            foot.addWidget(label)
            f = CT.NumberField(self.ctx, v, 0.0, 30.0, decimals=1, unit="s", step=0.5,
                               on_change=lambda v, final, key=key: final and self.roll_changed(key, v))
            foot.addWidget(H.tag(f, tag))
            self.spins[key] = f
        foot.addStretch(1)
        foot.addWidget(CT.Button(self.ctx, TX.tr("Done"), kind="primary", command="compare.done"))
        lay.addLayout(foot)
        H.tag(root, "panel/compare")
        self.read()
        return root

    def header(self):
        """How the comparison is viewed: one track or all, the whole cut, A and B swapped."""
        w = QtWidgets.QWidget()
        lay = QtWidgets.QHBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(int(self.ctx.theme.size("space_2")))
        self.track_b = CT.Button(self.ctx, TX.tr("All tracks  ▾"), kind="ghost", key=False, on_click=self.track_menu)
        self.track_b.setToolTip(TX.tr("Show the changes on one track, or on all"))
        lay.addWidget(H.tag(self.track_b, "panel/compare"))
        lay.addWidget(CT.Button(self.ctx, TX.tr("Whole cut"), kind="ghost", command="compare.whole", key=False))
        lay.addWidget(CT.Button(self.ctx, "Swap A and B", kind="ghost", command="compare.swap", key=False))
        self.show_track()
        return w

    def track_menu(self):
        m = M.Menu(self.ctx, "compare", TX.tr("Tracks"), help="panel/compare")
        m.do(TX.tr("All tracks"), lambda: self.set_track(""), checked=not self.track)
        for t in order(self.labels):
            m.do(t, lambda t=t: self.set_track(t), checked=t == self.track)
        m.exec(self.track_b.mapToGlobal(QtCore.QPoint(0, self.track_b.height())))

    def set_track(self, t):
        self.track = t
        self.show_track()
        self.fill()
        self.lanes.update()

    def show_track(self):
        if getattr(self, "track_b", None) is not None:
            self.track_b.setText(f"{self.track or 'All tracks'}  ▾")

    # Reading

    def state(self):
        return {"a": self.a, "b": self.b, "base": self.base, "result": self.result, "bin": self.bin, "side": self.side, "track": self.track, "unrelated": self.unrelated}

    def restore(self, s):
        self.side, self.track = s.get("side", "b"), s.get("track", "")

    def on_event(self, event):
        if event.HasField("project"):
            self.read_timer.start()
        elif event.HasField("status"):
            active = next(({1: "record", 2: "source"}.get(m.monitor) for m in event.status.monitors if m.active), None)
            if active:
                self.active = active

    def keep(self):
        """What was taken and left, kept with A's first reel (not undone)."""
        if self.a:
            self.ctx.engine.set_view(self.a[0], KEPT, {"b": self.b, "base": self.base, "result": self.result,
                                                        "taken": sorted(self.taken), "left": sorted(self.left)})

    def read(self):
        e = self.ctx.engine
        try:
            if not self.a or not self.b:
                raise RuntimeError(TX.tr("choose two sequences in a bin, and Compare… on their right-click"))
            kept = (e.view(self.a[0]).get(self.a[0]) or {}).get(KEPT) or {}
            if kept.get("b") == self.b:
                self.taken, self.left = set(kept.get("taken", [])), set(kept.get("left", []))
                self.result = self.result or list(kept.get("result") or [])
            self.c = e.compare(self.a, self.b, base=self.base or None)
            sides = {"a": self.a, "b": self.b, "r": self.result}
            self.items = {k: {} for k in sides}
            self.labels = set()
            self.reel_at = {}
            for k, seqs in sides.items():
                at = 0
                for s in seqs:
                    tl = e.timeline(s)
                    ff = FLICKS * tl["rate"][1] // tl["rate"][0]
                    self.reel_at[s] = (at, ff)
                    for t in tl["tracks"]:
                        if k != "r":
                            self.labels.add(t["name"])
                        for it in t.get("items", []):
                            self.items[k][it["id"]] = {"id": it["id"], "track": t["name"], "seq": s, "start": at + it["start"], "end": at + it["start"] + it["dur"]}
                    at += max([t.get("end", 0) for t in tl["tracks"]] or [0])
            self.change_of = {}
            for n, d in enumerate(self.c["changes"]):
                for side in ("a", "b"):
                    for i in (d[side] or {}).get("items", []):
                        self.change_of[i] = n
            # With a result, what is already there (by any way) is taken: B's changes the
            # result no longer differs from B by.
            self.decided = set()
            if self.result:
                self.rc = e.compare(self.result, self.b)
                still = {d["key"] for d in self.rc["changes"]}
                self.decided = {d["key"] for d in self.c["changes"] if d["key"] not in still}
                self.taken |= self.decided
                self.add_made()
            else:
                self.rc = None
            self.find_partners()
            self.say_what()
        except Exception as ex:  # noqa: BLE001
            self.c = None
            self.what.setText("")
            self.banner.set_text(TX.tr("Nothing to compare"), str(ex))
            self.banner.set_tone("warn")
        self.fill_tracks()
        self.fill()
        self.say_doing()
        self.lanes.update()

    def add_made(self):
        """Changes the result has from B that A didn't (a track left sitting later by a
        take made alone, say): listed after the rest, under their own heading, to take
        like any other."""
        known = {d["key"] for d in self.c["changes"]}
        made = [d for d in self.rc["changes"] if d["key"] not in known]
        if not made:
            return
        blk = {"id": len(self.c["blocks"]), "changes": [], "kinds": {}, "marker": TX.tr("Made by your takes"), "sequence": self.result[0], "start": 0, "end": 0}
        for d in made:
            d = dict(d, id=len(self.c["changes"]), block=blk["id"], made=True)
            blk["changes"].append(d["id"])
            for k in d["kinds"]:
                blk["kinds"][k] = blk["kinds"].get(k, 0) + 1
            self.c["changes"].append(d)
        self.c["blocks"].append(blk)

    def cut_key(self, d):
        """Where a change moves what follows, and by how much: changes B made as one edit
        across tracks (a ripple trim, a shot put in with a hole on the tracks beside it)
        share it. None for a change that moves nothing."""
        a, b = d.get("a"), d.get("b")
        if d.get("made"):
            return None
        if d["kinds"] == ["shifted"]:
            return (b["sequence"], b["start"], (d.get("detail") or {}).get("by", 0))
        if a and b:
            delta = (b["end"] - b["start"]) - (a["end"] - a["start"])
            return (b["sequence"], b["end"], delta) if delta else None
        if b:
            return (b["sequence"], b["end"], b["end"] - b["start"])
        return ("a", a["sequence"], a["end"], a["start"] - a["end"]) if a else None

    def find_partners(self):
        """Each change's partners: the others moving what follows at the same cut by the
        same amount. Taking some and not the rest puts tracks out of sync until the rest
        are taken (partners by cut, and the true state)."""
        groups = {}
        for d in self.c["changes"]:
            k = self.cut_key(d)
            if k is not None:
                groups.setdefault(k, []).append(d["key"])
        self.partners = {key: members for members in groups.values() if len(members) > 1 for key in members}

    def partner_words(self, d, short=False):
        """How a change stands with its partners, or "" when it has none."""
        members = self.partners.get(d["key"])
        if not members:
            return ""
        n, done = len(members), sum(m in self.taken for m in members)
        if short:
            return TX.tr("{done} of {n} together", done=done, n=n) if 0 < done < n else TX.tr("one of {n} together", n=n)
        tracks = sorted({(c.get("b") or c.get("a"))["track"] for c in self.c["changes"] if c["key"] in members})
        if done == 0:
            return TX.tr("One of {n} changes B made together ({tracks}): take all {n} to keep sync; taking only some puts tracks out of sync until the rest are taken.", n=n, tracks=", ".join(tracks))
        if done < n:
            return TX.tr("{done} of the {n} changes B made together are taken: out of sync until the other {rest} are.", done=done, n=n, rest=n - done)
        return TX.tr("All {n} changes B made together are taken: in sync.", n=n)

    def sync_words(self):
        """The true state: where the result's sync differs from B's."""
        if not self.rc:
            return ""
        diff = self.rc.get("sync") or []
        if not diff:
            return TX.tr("Sync: as B has it.")
        ff = lambda d: self.reel_at.get(d["sequence"], (0, FLICKS // 24))[1] or 1
        first = ", ".join(TX.tr("{track} at {timecode} ({frames} f)", track=d["track"], timecode=self.timecode(d), frames=f"{(d['a'] - d['b']) // ff(d):+d}") for d in diff[:3])
        if len(diff) > 3:
            return TX.trn("Sync differs from B on {n} piece: {first} and {more} more.", "Sync differs from B on {n} pieces: {first} and {more} more.", len(diff), first=first, more=len(diff) - 3)
        return TX.trn("Sync differs from B on {n} piece: {first}.", "Sync differs from B on {n} pieces: {first}.", len(diff), first=first)

    def names(self, side):
        try:
            ids = {"a": self.a, "b": self.b, "r": self.result, "base": self.base}[side]
            sq = {s["id"]: (s.get("props") or {}).get("editbrain.name") or s["name"] for s in self.ctx.engine.project(sequences=ids).get("sequences") or []}
        except Exception:  # noqa: BLE001
            return ""
        return ", ".join(sq.get(i, "?") for i in {"a": self.a, "b": self.b, "r": self.result, "base": self.base}[side])

    def say_what(self):
        n = len(self.c["changes"])
        taken = sum(self.status(d) == "taken" for d in self.c["changes"])
        left = sum(self.status(d) == "left" for d in self.c["changes"])
        if self.base:
            who = TX.tr("A: {a} · B: {b} since {base}", a=self.names("a"), b=self.names("b"), base=self.names("base"))
        else:
            who = TX.tr("A: {a} · B: {b}", a=self.names("a"), b=self.names("b"))
        res = " · " + TX.tr("Result: {names}", names=self.names("r")) if self.result else ""
        sync = self.sync_words()
        self.what.setText(who + res + "\n"
                          + TX.tr("{n} changes in {blocks} blocks: {taken} taken, {left} left, {todo} to decide", n=n, blocks=len(self.c["blocks"]), taken=taken, left=left, todo=n - taken - left)
                          + (f"\n{sync}" if sync else ""))
        self.say_how()

    def say_how(self):
        """The banner: what this page is for and how to go about it."""
        if self.c is None:
            return
        todo = sum(self.status(d) == "decide" for d in self.c["changes"])
        if not self.c["changes"]:
            title, text = TX.tr("No changes"), TX.tr("A and B have the same cut.")
        elif not todo:
            title, text = TX.tr("All decided"), TX.tr("Every change is taken or left. Done goes back to the layout you were in; the result is beside A in the bin.")
        else:
            title = TX.tr("Go through B's changes")
            text = (TX.tr("Choose a change in the list (Next and Previous step through them) and watch it: Play loops it in the "
                          "source monitor, A or B shows either version. Then Take puts it into the result, or Leave keeps A's.") + " "
                    + (TX.tr("The result is a new version of A, made at the first Take and put beside A in the bin.") if not self.result
                       else TX.tr("Play in result loops what you took in the record monitor.")))
        if self.unrelated:
            text += " " + TX.tr("These two weren't made from one another, so shots are matched by their clip and source range: "
                                "a change marked likely is one to watch closely.")
        self.banner.set_text(title, text)

    def status(self, d):
        if d["key"] in self.taken:
            return "taken"
        return "left" if d["key"] in self.left else "decide"

    def colour_of(self, n):
        """A change's color, by its kind; faded when left."""
        th = self.ctx.theme
        if n is None:
            return th.color("lane")
        d = self.c["changes"][n]
        c = th.color(colour_name(d["kinds"]))
        if self.status(d) == "left":
            c.setAlpha(70)
        return c

    def conflict(self, n):
        d = self.c["changes"][n]
        return bool(self.base and d.get("conflicts") and self.status(d) == "decide")

    def length(self, side):
        return max([it["end"] for it in self.items[side].values()] or [0])

    def span_of(self, side, ids):
        got = [self.items[side][i] for i in ids if i in self.items[side]]
        return (got[0]["track"], min(g["start"] for g in got), max(g["end"] for g in got)) if got else None

    def ghost_at(self, d, side):
        """Where a piece on one side only would be on the other: its block's start there
        (blocks are in B's time), or where it is on its own side."""
        blk = self.c["blocks"][d["block"]]
        if side == "b" and blk["sequence"] in self.reel_at:
            return self.reel_at[blk["sequence"]][0] + blk["start"]
        other = d["b" if side == "a" else "a"]
        return self.reel_at.get(other["sequence"], (0, 0))[0] + other["start"]

    # The list

    def fill_tracks(self):
        if self.track and self.track not in self.labels:
            self.track = ""
        self.show_track()

    def on_track(self, d):
        return not self.track or any((d[s] or {}).get("track") == self.track for s in ("a", "b"))

    def timecode(self, span):
        ff = self.reel_at.get(span["sequence"], (0, FLICKS // 24))[1]
        f = span["start"] // max(ff, 1)
        fps = max(round(FLICKS / max(ff, 1)), 1)
        return f"{f // (fps * 3600):02d}:{f // (fps * 60) % 60:02d}:{f // fps % 60:02d}:{f % fps:02d}"

    def fill(self):
        keep = self.current
        self.list.blockSignals(True)
        self.list.clear()
        self.shown_changes = set()
        if self.c:
            for blk in self.c["blocks"]:
                ch = [n for n in blk["changes"] if self.on_track(self.c["changes"][n])]
                if not ch:
                    continue
                kinds = ", ".join(f"{v} {k}" for k, v in blk["kinds"].items())
                done = sum(self.status(self.c["changes"][n]) != "decide" for n in ch)
                top = QtWidgets.QTreeWidgetItem([blk.get("marker") or TX.tr("Block {n}", n=blk["id"] + 1), kinds, TX.tr("{done} of {n} decided", done=done, n=len(ch))])
                top.setData(0, QtCore.Qt.ItemDataRole.UserRole, ("block", blk["id"]))
                self.list.addTopLevelItem(top)
                for n in ch:
                    d = self.c["changes"][n]
                    span = d["b"] or d["a"]
                    st = self.status(d)
                    together = self.partner_words(d, short=True)
                    words = (" ".join(d["kinds"]) + ("  " + TX.tr("(both changed it)") if self.base and d.get("conflicts") else "") + ("  " + TX.tr("(likely)") if d.get("likely") else "")
                             + (f"  ({together})" if together else ""))
                    row = QtWidgets.QTreeWidgetItem([f"{MARK[st]}  {span['track']}  {words}", self.timecode(span), {"decide": TX.tr("to decide"), "taken": TX.tr("taken"), "left": TX.tr("left")}.get(st, st)])
                    row.setForeground(0, self.colour_of(n))
                    row.setData(0, QtCore.Qt.ItemDataRole.UserRole, ("change", n))
                    top.addChild(row)
                    self.shown_changes.add(n)
                    if n == keep:
                        top.setExpanded(True)
                        self.list.setCurrentItem(row)
        self.list.blockSignals(False)
        if self.list.currentItem() is None and self.list.topLevelItemCount():
            first = self.list.topLevelItem(0)
            first.setExpanded(True)
            self.list.setCurrentItem(first.child(0) or first)

    def row_changed(self, item, _old=None):
        if item is None:
            return
        what, n = item.data(0, QtCore.Qt.ItemDataRole.UserRole)
        if what == "change":
            self.current = n
            self.cue()
        blk = n if what == "block" else self.c["changes"][n]["block"] if self.c else None
        if blk != self.zoomed:  # into the block, sliding there
            self.zoomed = blk
            self.lanes.focus_block(blk)
        self.say_doing()
        self.lanes.update()

    def say_doing(self):
        """Under the key: what Enter and Backspace would do with what is chosen."""
        item = self.list.currentItem()
        if item is None or not self.c:
            self.doing.setText("")
            return
        what, n = item.data(0, QtCore.Qt.ItemDataRole.UserRole)
        if what == "block":
            ch = [self.c["changes"][m] for m in self.c["blocks"][n]["changes"] if self.on_track(self.c["changes"][m])]
            todo = [d for d in ch if self.status(d) != "taken"]
            self.doing.setText(TX.tr("Take puts all {n} changes still to take in this block into the result; "
                                     "Open block lists them, to take them one at a time.", n=len(todo)) if todo else TX.tr("Everything in this block is taken."))
            return
        d = self.c["changes"][n]
        sp = d["b"] or d["a"]
        st = self.status(d)
        res = TX.tr("the result") if self.result else TX.tr("the result (made now, a new version of A)")
        how = taking(d["kinds"])
        if word(d) in ("extended", "shortened"):
            ff = self.reel_at.get(d["b"]["sequence"], (0, FLICKS // 24))[1]
            frames = abs((d["b"]["end"] - d["b"]["start"]) - (d["a"]["end"] - d["a"]["start"])) // max(ff, 1)
            how = (TX.tr("the shot is extended by {frames} frames as B has it (a ripple trim)", frames=frames) if word(d) == "extended"
                   else TX.tr("the shot is shortened by {frames} frames as B has it (a ripple trim)", frames=frames))
        if st == "taken":
            text = TX.tr("Taken: on {track}, {how}. Play in result loops it in the record monitor; Undo takes it back.", track=sp['track'], how=how)
        else:
            text = (TX.tr("Take: in {where}, on {track}, {how}. Leave puts it back to decide.", where=res, track=sp["track"], how=how) if st == "left"
                    else TX.tr("Take: in {where}, on {track}, {how}. Leave keeps it as A has it.", where=res, track=sp["track"], how=how))
        if self.base and d.get("conflicts"):
            text += " " + TX.tr("A changed this too: watch both before taking.")
        if d.get("likely"):
            text += " " + TX.tr("Matched by clip and source range only: watch it to be sure.")
        if word(d) == "shift":
            ff = self.reel_at.get(sp["sequence"], (0, FLICKS // 24))[1] or 1
            by = (d.get("detail") or {}).get("by", 0) // ff
            text += " " + (TX.tr("B has {track} {frames} frames later from here.", track=sp["track"], frames=abs(by)) if by > 0
                           else TX.tr("B has {track} {frames} frames earlier from here.", track=sp["track"], frames=abs(by)))
        if d.get("made"):
            text += " " + TX.tr("Your takes made this one: taking it lines the result up with B again.")
        together = self.partner_words(d)
        if together:
            text += " " + together
        self.doing.setText(text)

    def choose_change(self, n):
        for i in range(self.list.topLevelItemCount()):
            top = self.list.topLevelItem(i)
            for j in range(top.childCount()):
                if top.child(j).data(0, QtCore.Qt.ItemDataRole.UserRole) == ("change", n):
                    top.setExpanded(True)
                    self.list.setCurrentItem(top.child(j))
                    return

    def chosen_keys(self):
        """The changes Enter or Backspace acts on: the change, or a block's shown."""
        item = self.list.currentItem()
        if item is None or not self.c:
            return []
        what, n = item.data(0, QtCore.Qt.ItemDataRole.UserRole)
        if what == "change":
            return [self.c["changes"][n]["key"]]
        return [self.c["changes"][m]["key"] for m in self.c["blocks"][n]["changes"] if self.on_track(self.c["changes"][m])]

    # Watching

    def loop_of(self, seq, start, end, before, after):
        ff = self.reel_at.get(seq, (0, FLICKS // 24))[1]
        return seq, max(0, (start - round(before * FLICKS)) // ff), (end + round(after * FLICKS)) // ff + 1

    def side_span(self, d, side):
        """The change on `side` as (sequence, start, end) in that sequence's own time."""
        sp = d[side]
        if sp:
            return sp["sequence"], sp["start"], sp["end"]
        other = d["b" if side == "a" else "a"]
        seqs = self.a if side == "a" else self.b
        reel = (self.b if side == "a" else self.a).index(other["sequence"]) if other["sequence"] in (self.b + self.a) else 0
        seq = seqs[min(reel, len(seqs) - 1)]
        if side == "b":
            blk = self.c["blocks"][d["block"]]
            if blk["sequence"] == seq:
                return seq, blk["start"], blk["start"]
        return seq, other["start"], other["start"]

    def in_result(self, d):
        """Where a taken change is in the result: (sequence, start, end), or None."""
        if not self.result or not self.rc:
            return None
        b2r = {}
        for m in self.rc["pairs"]:
            for x in m["b"]:
                b2r.setdefault(x, []).extend(m["a"])
        r = self.items["r"]
        if d["b"]:
            got = [r[i] for x in d["b"]["items"] for i in b2r.get(x, []) if i in r]
            if got:
                return got[0]["seq"], min(g["start"] for g in got) - self.reel_at[got[0]["seq"]][0], max(g["end"] for g in got) - self.reel_at[got[0]["seq"]][0]
        # Taken out, or not found: B's time mapped by the nearest piece before it that both have.
        seq, t, _ = self.side_span(d, "b")
        best = None
        for x, ids in b2r.items():
            bi = self.items["b"].get(x)
            if not bi or bi["seq"] != seq or bi["start"] - self.reel_at[seq][0] > t:
                continue
            ri = next((r[i] for i in ids if i in r), None)
            if ri and (best is None or bi["start"] > best[0]["start"]):
                best = (bi, ri)
        if not best:
            return None
        bi, ri = best
        rt = ri["start"] - self.reel_at[ri["seq"]][0] + (t - (bi["start"] - self.reel_at[seq][0]))
        return ri["seq"], rt, rt

    def show(self, monitor, seq, frame):
        e = self.ctx.engine
        e.set_monitor(monitor)
        if self.ctx.monitors[monitor].sequence == seq:
            try:
                e.seek_frame(frame)
                return
            except Exception:  # noqa: BLE001  (its session closed: an undo took the result away and back)
                pass
        e.play_sequence(seq, start_at=frame * self.reel_at.get(seq, (0, FLICKS // 24))[1])

    def cue(self):
        """The change into the source monitor, parked at its loop's start, and where it is
        in the result into the record monitor, if taken."""
        if self.current is None or not self.c:
            return
        d = self.c["changes"][self.current]
        e = self.ctx.engine
        try:
            h = C.handles(e)
            self.loops["source"] = self.loop_of(*self.side_span(d, self.side), h, h)
            self.loops.pop("record", None)
            got = self.in_result(d) if self.status(d) == "taken" else None
            if got:
                self.loops["record"] = self.loop_of(*got, C.preroll(e), C.postroll(e))
                self.show("record", self.loops["record"][0], self.loops["record"][1])
            self.show("source", self.loops["source"][0], self.loops["source"][1])
        except Exception as ex:  # noqa: BLE001
            self.ctx.say(f"compare: {ex}")

    def play_on(self, monitor):
        loop = self.loops.get(monitor)
        if not loop:
            self.ctx.say(TX.tr("nothing taken here to look at in the result") if monitor == "record" else "choose a change")
            return
        e = self.ctx.engine
        seq, f0, f1 = loop
        self.show(monitor, seq, f0)
        e.play_loop(f0, f1)

    def roll_changed(self, key, v):
        self.ctx.engine.set_preference(key, v)
        self.cue()

    # Actions

    @registry.panel_action("compare.next", "Next change")
    def next(self):
        """The next change in the list (into the next block at the end of one)."""
        self.step(1)

    @registry.panel_action("compare.previous", "Previous change")
    def previous(self):
        """The change before in the list."""
        self.step(-1)

    def step(self, by):
        """Move `by` changes on in the list, into the next block (opened) at a block's end;
        from a block's own line, to its first change (or the change before it)."""
        changes = []
        for i in range(self.list.topLevelItemCount()):
            top = self.list.topLevelItem(i)
            changes.extend(top.child(j) for j in range(top.childCount()))
        if not changes:
            return
        cur = self.list.currentItem()
        if cur in changes:
            n = changes.index(cur) + by
        elif cur is not None and cur.childCount():
            n = changes.index(cur.child(0)) - (1 if by < 0 else 0)
        else:
            n = 0
        row = changes[max(0, min(n, len(changes) - 1))]
        row.parent().setExpanded(True)
        self.list.setCurrentItem(row)

    @registry.panel_action("compare.open_block", "Open the block")
    def open_block(self):
        """Show the changes in the block chosen."""
        item = self.list.currentItem()
        top = item.parent() or item if item else None
        if top:
            top.setExpanded(True)

    @registry.panel_action("compare.close_block", "Close the block")
    def close_block(self):
        """Fold the block up to its one line, chosen: Enter then takes all of it."""
        item = self.list.currentItem()
        top = item.parent() or item if item else None
        if top:
            top.setExpanded(False)
            self.list.setCurrentItem(top)

    @registry.panel_action("compare.whole", "Whole cut in the lanes")
    def whole_cut(self):
        """Zoom the lanes out to the whole of A and B; choosing a change or block slides
        back into its block."""
        self.zoomed = None
        self.lanes.go(None)

    @registry.panel_action("compare.flip", "A or B in the source monitor")
    def flip(self):
        """Show the change as A has it, or as B has it, in the source monitor, at the same
        place in it."""
        self.side = "a" if self.side == "b" else "b"
        self.ctx.say(f"showing {'A' if self.side == 'a' else 'B'}: {self.names(self.side)}")
        self.cue()

    def playing(self):
        """Whether a monitor is playing (the loop round a change, say)."""
        try:
            return any(m.playing for m in self.ctx.engine.status().monitors)
        except Exception:  # noqa: BLE001
            return False

    @registry.panel_action("compare.play", "Play the change round, or stop")
    def play(self):
        """Loop the change in the active monitor: A's or B's in the source monitor, from
        the handles before it to the handles after; the result's in the record monitor,
        with its pre-roll and post-roll. Playing, it stops (Space toggles, as everywhere)."""
        if self.playing():
            self.ctx.engine.pause()
            return
        self.play_on(self.active if self.active in self.loops else "source")

    @registry.panel_action("compare.play_result", "Play the taken change round in the result, or stop")
    def play_result(self):
        """Loop the record monitor round where the change was taken into the result, from
        the result's pre-roll before it to its post-roll after; playing, it stops."""
        if self.playing():
            self.ctx.engine.pause()
            return
        self.play_on("record")

    @registry.panel_action("compare.take", "Take the change into the result")
    def take(self):
        """Take the change chosen (a block chosen: all of it) into the result, made as an
        editor would make it, sync kept; the first take makes the result, a new version of
        A beside it in the bin. One undo step. The record monitor then loops round it."""
        keys = [k for k in self.chosen_keys() if k not in self.taken]
        if not keys:
            self.ctx.say(TX.tr("already taken"))
            return
        e = self.ctx.engine
        label = TX.tr("Take {n} changes", n=len(keys)) if len(keys) > 1 else TX.tr("Take a change")
        first = not self.result
        try:
            if first:  # the result made with its first take: a new version of each of A's reels, beside it in the bin
                self.result = e.take_changes(None, self.b, keys, label=label, make_of=self.a, bin=self.bin or 0)["made"]
            else:
                e.take_changes(self.result, self.b, keys, label=label)
        except Exception as ex:  # noqa: BLE001
            self.ctx.say(f"take: {ex}")
            return
        self.taken |= set(keys)
        self.left -= set(keys)
        self.keep()
        self.read()
        self.cue()
        self.play_on("record")

    @registry.panel_action("compare.leave", "Leave the change out")
    def leave(self):
        """Leave the change chosen (a block chosen: all of it) as A has it, marked left,
        and go on to the next. Backspace on one left marks it to decide again."""
        keys = self.chosen_keys()
        if not keys:
            return
        if all(k in self.left for k in keys):
            self.left -= set(keys)
        else:
            self.left |= {k for k in keys if k not in self.taken}
        self.keep()
        self.fill()
        self.say_what()
        self.lanes.update()
        self.step(1)

    def follow_up_at(self):
        """Where the follow-up marker goes: (sequence, time), on the result if there is
        one, else on B."""
        d = self.c["changes"][self.current]
        got = self.in_result(d) if self.result else None
        if got:
            return got[0], got[1]
        seq, start, _ = self.side_span(d, "b")
        return seq, start

    def follow_up(self, note):
        if self.current is None or not self.c:
            self.ctx.say("choose a change")
            return
        seq, at = self.follow_up_at()
        self.ctx.engine.add_marker(seq, at, colour="yellow", name="follow-up", note=note, label=TX.tr("Follow-up marker"))
        self.ctx.say(TX.tr("follow-up marker put on the result") if seq in self.result else TX.tr("follow-up marker put on B"))

    @registry.panel_action("compare.follow_up", "Mark for follow-up")
    def mark_follow_up(self):
        """A yellow "follow-up" sequence marker where the change is: on the result, or on B
        before there is one. Work to do after, in the timeline, not here."""
        self.follow_up("")

    @registry.panel_action("compare.follow_up_note", "Mark for follow-up, with a note")
    def mark_follow_up_note(self):
        """The same, with a note of what to do, typed first."""
        note, ok = QtWidgets.QInputDialog.getText(self.list, "Follow-up", TX.tr("What needs doing here"))
        if ok:
            self.follow_up(note)

    @registry.panel_action("compare.swap", "Swap A and B")
    def swap(self):
        """B as A and A as B: the result is then a version of the other. Only before the
        first take."""
        if self.result:
            self.ctx.say(TX.tr("swap before the first take: the result is a version of A"))
            return
        self.a, self.b = self.b, self.a
        self.ctx.set_args(a=self.a, b=self.b)
        self.current = None
        self.read()
