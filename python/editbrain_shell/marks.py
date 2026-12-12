"""Marks as they are drawn: a fine upright with a small arrow at its middle pointing into
the marked stretch (an in's to the right, an out's to the left), on the timeline's ruler
and the monitors' bars, with the same look in both. An in is drawn in the theme's
`mark_in`, an out in `mark_out`."""

from PySide6 import QtCore, QtGui

LINE_ALPHA = 180  # the line from a mark down through every track
TINT_ALPHA = 20  # the marked range across the tracks
RULER_ALPHA = 60  # the marked range on a ruler or bar
GAP = 2  # between the upright and its arrow


def colour(theme, side):
    """An in's ("in") or out's ("out") color."""
    return theme.color("mark_in" if side == "in" else "mark_out")


def arrow(h):
    """(half its height, its length) for a mark `h` tall."""
    half = max(3, min(6, round(h * 0.22)))
    return half, half + 2


def flag_width(h):
    return 1 + GAP + arrow(h)[1]


def flag_rect(x, top, h, side):
    """Where an in's ("in") or out's ("out") mark at x is, its arrow with it: an in's
    reaches right of x, an out's left."""
    w = flag_width(h)
    return QtCore.QRectF(x if side == "in" else x - w, top, w, h)


def flag(p, x, top, h, side, colour):
    """A mark at x: its upright on x, one pixel wide, and its arrow at the middle."""
    d = 1 if side == "in" else -1
    half, length = arrow(h)
    mid = top + h / 2
    base = x + 1 + GAP if side == "in" else x - 1 - GAP
    p.save()
    p.setPen(QtCore.Qt.PenStyle.NoPen)
    p.setBrush(colour)
    p.drawRect(QtCore.QRectF(x if side == "in" else x - 1, top, 1, h))
    p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
    p.drawPolygon(QtGui.QPolygonF([QtCore.QPointF(base, mid - half), QtCore.QPointF(base + d * length, mid), QtCore.QPointF(base, mid + half)]))
    p.restore()


def at(flags, pos):
    """Which of [(side, rect)] the point is on, or None."""
    for side, r in flags:
        if r.adjusted(-2, 0, 2, 0).contains(QtCore.QPointF(pos)):
            return side
    return None
