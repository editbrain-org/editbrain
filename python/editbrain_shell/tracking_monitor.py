"""Tracking on a monitor's picture (item 8: docs/tracking-particles-spec.md): the
Tracking panel's points drawn over the shot under the active monitor's playhead, and
placed and corrected there with the mouse while it is still.

The chosen point has its pattern box (solid: what is followed), its search box (dashed:
how far it may move in a frame) and its trail (where it has been, the frames before);
the others a small square. A click with Add a point armed places a point (a new track
on the shot's clip); a drag on a point corrects it on this frame, and what was tracked
after it is tracked again from there. With Track from elsewhere on, a click picks the
stand-in pattern the chosen point is tracked by (when the point itself is hidden).

The shot is the clip under the playhead: on the source monitor the clip loaded; on the
record monitor the item on the highest picture track there (a multicam's, the angle it
plays). Its frames are the file's, so a track stays right however the clip is cut.
"""

import math

from PySide6 import QtCore


ROLE_NUMBER = {"record": 1, "source": 2}
CHOSEN = [1.0, 0.83, 0.42, 1.0]  # yellow
SEARCH = [1.0, 0.83, 0.42, 0.7]
OTHER = [0.48, 0.82, 1.0, 1.0]
TRAIL = [1.0, 0.83, 0.42, 0.55]
GRAB = 10  # screen pixels: a point is grabbed this near


def monitor(e, role):
    return next((m for m in e.status().monitors if m.monitor == ROLE_NUMBER[role]), None)


def shot(e, role):
    """The shot under monitor `role`'s playhead as the engine finds it (GetShot): {"clip",
    "frame" (the file's frame shown), "first", "last" (the file's frames this monitor can
    show of it: the item's on the record monitor, the clip's on the source), "frames",
    "path", "size" (the picture's), "rate" (the file's, num/den), "marked", "item" (the
    item's id, 0 on the source monitor), "sequence", "number", "t"}, or None; with
    "to_seq" and "to_monitor": file frame -> the time, and the monitor's frame, it plays
    at (asked of the engine)."""
    got = e.shot(role)
    if got is None:
        return None
    asked = {}

    def when(f):
        f = int(f)
        if f not in asked:
            r = e.shot(role, item=got["item"], frames=[f]) or {}
            asked[f] = (r.get("at") or [0])[0], (r.get("monitor_frames") or [0])[0]
        return asked[f]

    got["size"], got["rate"] = tuple(got["size"]), tuple(got["rate"])
    got["to_seq"] = lambda f: when(f)[0]
    got["to_monitor"] = lambda f: when(f)[1]
    return got


class OnMonitor:
    """The Tracking panel's points on monitor `role`'s picture."""

    def __init__(self, panel, role):
        self.panel, self.role = panel, role
        self.sh, self.e = panel.ctx._shell, panel.ctx.engine
        self.drag = None  # (track, [x, y]) while a point is dragged
        self.drawn = None

    def canvas(self):
        m = monitor(self.e, self.role)
        return (m.canvas_width, m.canvas_height) if m is not None and m.canvas_width else (1920, 1080)

    def place(self):
        """(canvas size, fit scale, x offset, y offset): the picture fitted in the canvas."""
        cw, ch = self.canvas()
        w, h = (self.panel.shot or {}).get("size") or (cw, ch)
        s = min(cw / w, ch / h)
        return (cw, ch), s, (cw - w * s) / 2, (ch - h * s) / 2

    def to_canvas_xy(self, fx, fy):
        _, s, ox, oy = self.place()
        w, h = self.panel.shot["size"]
        return ox + fx * w * s, oy + fy * h * s

    def from_canvas_xy(self, x, y):
        _, s, ox, oy = self.place()
        w, h = self.panel.shot["size"]
        return (x - ox) / (w * s), (y - oy) / (h * s)

    def draw(self):
        sh = self.panel.shot
        if sh is None:
            return self.clear()
        f = sh["frame"]
        marks = []
        _, s, _, _ = self.place()
        hpx = sh["size"][1] * s  # the picture's height on the canvas

        def line(a, b, w, c):
            marks.append({"line": [list(a), list(b)], "width": w, "colour": c})

        def box(cx, cy, side, c, dashed=False):
            h = side / 2
            cs = [(cx - h, cy - h), (cx + h, cy - h), (cx + h, cy + h), (cx - h, cy + h)]
            for i in range(4):
                a, b = cs[i], cs[(i + 1) % 4]
                if not dashed:
                    line(a, b, 1.5, c)
                    continue
                n = max(2, int(math.dist(a, b) / 10))
                for k in range(0, n, 2):
                    p0 = (a[0] + (b[0] - a[0]) * k / n, a[1] + (b[1] - a[1]) * k / n)
                    p1 = (a[0] + (b[0] - a[0]) * (k + 1) / n, a[1] + (b[1] - a[1]) * (k + 1) / n)
                    line(p0, p1, 1.0, c)

        for t in self.panel.tracks:
            if t["kind"] == "track.plane":
                cs = self.panel.corners_at(t, f)
                if cs is None:
                    continue
                on = t["track"] == self.panel.chosen
                pts = [self.to_canvas_xy(*c) for c in cs]
                for i in range(4):
                    line(pts[i], pts[(i + 1) % 4], 1.5 if on else 1.0, CHOSEN if on else OTHER)
                if on:
                    for q in pts:
                        marks.append({"square": list(q), "size": 8, "colour": CHOSEN})
                continue
            pos = self.drag[1] if self.drag and self.drag[0] == t["track"] else self.panel.at(t, f)
            if pos is None:
                continue
            cx, cy = self.to_canvas_xy(*pos[:2])
            if t["track"] != self.panel.chosen:
                marks.append({"square": [cx, cy], "size": 7, "colour": OTHER})
                continue
            off = self.panel.offset_of(t["track"])
            px, py = self.to_canvas_xy(pos[0] - off[0], pos[1] - off[1])
            box(px, py, self.panel.pattern * hpx, CHOSEN)
            box(px, py, self.panel.search * hpx, SEARCH, dashed=True)
            marks.append({"square": [cx, cy], "size": 9, "colour": CHOSEN})
            for k in range(1, 21):  # where it has been
                p = self.panel.at(t, f - k)
                if p is not None:
                    marks.append({"square": list(self.to_canvas_xy(*p[:2])), "size": 3, "colour": TRAIL})
        for q in self.panel.plane_clicks or []:
            marks.append({"square": list(self.to_canvas_xy(*q)), "size": 8, "colour": CHOSEN})
        if marks == self.drawn:
            return
        self.drawn = marks
        try:
            self.e.set_monitor_marks(marks, monitor=self.role)
        except Exception:  # noqa: BLE001
            pass

    def clear(self):
        self.drawn = None
        try:
            self.e.set_monitor_marks([], monitor=self.role)
        except Exception:  # noqa: BLE001
            pass

    def picture(self):
        """The monitor's picture widget."""
        for h in self.sh.widgets.values():
            p = h.panel
            if p["kind"] == "monitor" and p["args"].get("monitor", "record") == self.role and h.instance is not None:
                return h.instance.body.picture
        return None

    def to_canvas(self, w, pos):
        """A point in the picture widget as canvas pixels, and canvas pixels a screen pixel."""
        cw, ch = self.canvas()
        dpr = w.devicePixelRatioF()
        W, H = w.width() * dpr, w.height() * dpr
        s = min(W / cw, H / ch)
        x, y = (W - cw * s) / 2, (H - ch * s) / 2
        return ((pos.x() * dpr - x) / s, (pos.y() * dpr - y) / s), 1 / s * dpr

    def mouse(self, w, ev):
        """A press, move or release on the picture: True if it was ours."""
        sh = self.panel.shot
        if sh is None:
            return False
        T = QtCore.QEvent.Type
        (x, y), k = self.to_canvas(w, ev.position())
        fx, fy = self.from_canvas_xy(x, y)
        if ev.type() == T.MouseButtonPress and ev.button() == QtCore.Qt.MouseButton.LeftButton:
            if self.panel.adding:
                self.panel.add_point(fx, fy)
                return True
            if self.panel.plane_clicks is not None:
                self.panel.plane_click(fx, fy)
                return True
            if self.panel.elsewhere and self.panel.chosen:
                self.panel.set_stand_in(fx, fy)
                return True
            near = None
            for t in self.panel.tracks:
                if t["kind"] == "track.plane":
                    continue
                p = self.panel.at(t, sh["frame"])
                if p is not None:
                    d = math.dist(self.to_canvas_xy(*p[:2]), (x, y)) / k
                    if d < GRAB and (near is None or d < near[0]):
                        near = (d, t["track"])
            if near is None:
                return False
            self.panel.choose(near[1])
            self.drag = (near[1], [fx, fy])
            return True
        if ev.type() == T.MouseMove and self.drag is not None:
            self.drag = (self.drag[0], [fx, fy])
            self.draw()
            return True
        if ev.type() == T.MouseButtonRelease and self.drag is not None:
            track, pos = self.drag
            self.drag = None
            self.panel.nudge(track, pos)
            return True
        return False


def current(sh):
    return getattr(sh, "tracking_monitor", None)


def mouse(sh, role, w, ev):
    tm = current(sh)
    if tm is None or tm.role != role:
        return False
    try:
        return tm.mouse(w, ev)
    except Exception as err:  # noqa: BLE001
        sh.say(f"tracking: {err}")
        tm.drag = None
        return True
