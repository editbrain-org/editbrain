"""Marks as they are drawn: an in as a [ flag, an out as a ] flag, on the timeline's ruler
and the monitors' bars, with the same look in both."""

from PySide6 import QtCore, QtGui

LINE_ALPHA = 180  # the line from a mark down through every track
TINT_ALPHA = 20  # the marked range across the tracks
RULER_ALPHA = 60  # the marked range on a ruler or bar


def flag_width(h):
    return max(6, round(h * 14 / 22))


def flag_rect(x, top, h, side):
    """Where an in's ("in") or out's ("out") flag at x is: an in's reaches right of x,
    an out's left."""
    w = flag_width(h)
    return QtCore.QRectF(x if side == "in" else x - w, top, w, h)


def flag(p, x, top, h, side, colour):
    """A filled bracket at x, its upright on x: [ for an in, ] for an out."""
    r = flag_rect(x, top, h, side)
    w, y0, y1 = r.width(), r.top(), r.bottom()
    arm_in, arm_out = y0 + 0.3 * h, y0 + 0.7 * h
    if side == "in":
        pts = [(0, y0), (w, y0), (w, arm_in), (0.35 * w, arm_in), (0.35 * w, arm_out), (w, arm_out), (w, y1), (0, y1)]
    else:
        pts = [(0, y0), (w, y0), (w, y1), (0, y1), (0, arm_out), (0.65 * w, arm_out), (0.65 * w, arm_in), (0, arm_in)]
    p.save()
    p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
    p.setPen(QtCore.Qt.PenStyle.NoPen)
    p.setBrush(colour)
    p.drawPolygon(QtGui.QPolygonF([QtCore.QPointF(r.left() + a, b) for a, b in pts]))
    p.restore()


def at(flags, pos):
    """Which of [(side, rect)] the point is on, or None."""
    for side, r in flags:
        if r.adjusted(-2, 0, 2, 0).contains(QtCore.QPointF(pos)):
            return side
    return None
