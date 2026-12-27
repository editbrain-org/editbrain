"""The Inspector's item on the record monitor (shell.transform_show): its outline, corner
handles, crop marks and anchor drawn by the engine while the picture is still
(SetTransformEditing), and the mouse on the picture changing its Transform.

Drag inside to move it; a corner to scale it (Shift: width and height each their own);
just outside a corner to turn it about its anchor (Shift: by 15 degrees); an edge's
amber mark with Alt to crop that edge; the anchor with Ctrl to move it, the picture
staying where it is. Each drag is tried as it goes and kept as one undo step. A title
being edited on the monitor takes the mouse first."""

import math

from PySide6 import QtCore

from editbrain import text as TX
from .titles import ANCHOR, HANDLE, ROTATE, dist, dot, inside, sub

# Which crop an edge sets: the edges run top (corner 0 to 1), right, bottom, left, and
# crop is [left, right, top, bottom].
EDGE_CROP = {0: 2, 1: 1, 2: 3, 3: 0}


class Showing:
    """One picture item's Transform shown on the record monitor."""

    role = "record"

    def __init__(self, sh, item):
        self.sh, self.e = sh, sh.engine
        self.item = item
        self.info = None
        self.drag = None
        self.open = False
        self.refresh()

    def refresh(self):
        self.info = self.e.compositing(self.item)
        self.e.set_transform_editing(self.item, monitor=self.role)

    def end(self):
        if self.drag is not None:
            self.drag = None
            self.finish(keep=False)
        if getattr(self.sh, "transform_show", None) is self:
            self.sh.transform_show = None
        try:
            self.e.set_transform_editing(0, monitor=self.role)
        except Exception as err:  # noqa: BLE001
            self.sh.say(f"transform: {err}")

    def begin(self, label):
        if not self.open:
            self.e.begin(label, preview=True)
            self.open = True

    def finish(self, keep=True):
        if self.open:
            self.open = False
            self.e.commit() if keep else self.e.abort()

    # The mouse on the picture.

    def to_canvas(self, w, pos):
        """A point in the picture widget as canvas pixels, and canvas pixels a screen
        pixel: the picture is fitted and centered in it, as the engine shows it."""
        cw, ch = self.info["canvas"]
        dpr = w.devicePixelRatioF()
        W, H = w.width() * dpr, w.height() * dpr
        s = min(W / cw, H / ch)
        x, y = (W - cw * s) / 2, (H - ch * s) / 2
        return ((pos.x() * dpr - x) / s, (pos.y() * dpr - y) / s), dpr / s

    def hit(self, p, k, ctrl=False, alt=False):
        """What is under canvas point p: "anchor" (with Ctrl), ("crop", edge) (with Alt),
        ("scale", corner), "inside", ("rotate", corner), or None."""
        if "corners" not in self.info:
            return None
        quad = [tuple(c) for c in self.info["corners"]]
        if ctrl and dist(p, self.info["anchor_at"]) <= ANCHOR * k:
            return "anchor"
        if alt:
            for i in range(4):
                a, b = quad[i], quad[(i + 1) % 4]
                if dist(p, ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)) <= HANDLE * k:
                    return ("crop", i)
        for i, c in enumerate(quad):
            if dist(p, c) <= HANDLE * k:
                return ("scale", i)
        if inside(quad, p):
            return "inside"
        for i, c in enumerate(quad):
            if dist(p, c) <= ROTATE * k:
                return ("rotate", i)
        return None

    CURSORS = {"anchor": QtCore.Qt.CursorShape.CrossCursor, "inside": QtCore.Qt.CursorShape.SizeAllCursor, "crop": QtCore.Qt.CursorShape.SplitHCursor,
               "scale": QtCore.Qt.CursorShape.SizeFDiagCursor, "rotate": QtCore.Qt.CursorShape.PointingHandCursor}
    LABELS = {"inside": TX.tr_later("Move picture"), "scale": TX.tr_later("Scale picture"), "rotate": TX.tr_later("Rotate picture"), "crop": TX.tr_later("Crop picture"), "anchor": TX.tr_later("Move anchor")}

    def mouse(self, w, ev):
        """A mouse event on the picture widget: True if it was the Transform's."""
        Ty = QtCore.QEvent.Type
        t = ev.type()
        if self.playing():
            return False
        mods = ev.modifiers()
        M = QtCore.Qt.KeyboardModifier
        p, k = self.to_canvas(w, ev.position())
        if t == Ty.MouseMove and self.drag is None:
            h = self.hit(p, k, ctrl=bool(mods & M.ControlModifier), alt=bool(mods & M.AltModifier))
            what = h[0] if isinstance(h, tuple) else h
            if what in self.CURSORS:
                w.setCursor(self.CURSORS[what])
            else:
                w.unsetCursor()
            return False
        if ev.button() not in (QtCore.Qt.MouseButton.LeftButton, QtCore.Qt.MouseButton.NoButton):
            return False
        if t == Ty.MouseButtonPress:
            h = self.hit(p, k, ctrl=bool(mods & M.ControlModifier), alt=bool(mods & M.AltModifier))
            if h is None:
                return False
            kind, which = h if isinstance(h, tuple) else (h, None)
            self.drag = {"kind": kind, "which": which, "at": p, "k": k, "info": self.info, "moved": False}
            return True
        if t == Ty.MouseMove and self.drag is not None:
            d = self.drag
            if not d["moved"] and dist(p, d["at"]) < 2 * d["k"]:
                return True
            if not d["moved"]:
                d["moved"] = True
                self.begin(TX.tr(self.LABELS[d["kind"]]))
            self.e.set_compositing(self.item, dragged(d, p, bool(mods & M.ShiftModifier)), label=TX.tr(self.LABELS[d["kind"]]))
            return True
        if t == Ty.MouseButtonRelease and self.drag is not None:
            d, self.drag = self.drag, None
            self.finish(keep=d["moved"])
            self.refresh()
            return True
        return t == Ty.MouseButtonDblClick and self.drag is not None

    def playing(self):
        return self.sh.monitor_states[self.role].moving


def turn(v, deg):
    s, c = math.sin(math.radians(deg)), math.cos(math.radians(deg))
    return (c * v[0] - s * v[1], s * v[0] + c * v[1])


def dragged(d, p, shift):
    """The settings a drag from d["at"] to p gives, from the item as it began."""
    info = d["info"]
    s = info["compositing"]
    kind = d["kind"]
    a = tuple(info["anchor_at"])
    quad = [tuple(c) for c in info["corners"]]
    if kind == "inside":
        return {"position": [round(s["position"][0] + p[0] - d["at"][0], 2), round(s["position"][1] + p[1] - d["at"][1], 2)]}
    if kind == "rotate":
        delta = math.degrees(math.atan2(p[1] - a[1], p[0] - a[0]) - math.atan2(d["at"][1] - a[1], d["at"][0] - a[0]))
        r = (s["rotation"] + delta + 180) % 360 - 180
        if shift:
            r = round(r / 15) * 15
        return {"rotation": round(r, 2)}
    clamp = lambda v: max(0.001, min(100.0, v))  # noqa: E731
    if kind == "scale":
        c0 = quad[d["which"]]
        if shift:
            # Along the picture's own axes, as turned.
            u, v = turn((1, 0), s["rotation"]), turn((0, 1), s["rotation"])
            l0, l1 = sub(c0, a), sub(p, a)
            x0, y0, x1, y1 = dot(l0, u), dot(l0, v), dot(l1, u), dot(l1, v)
            sx = s["scale"][0] * abs(x1 / x0) if abs(x0) > 1 else s["scale"][0]
            sy = s["scale"][1] * abs(y1 / y0) if abs(y0) > 1 else s["scale"][1]
            return {"scale": [round(clamp(sx), 5), round(clamp(sy), 5)]}
        r0 = dist(c0, a)
        f = dist(p, a) / r0 if r0 > 1 else 1.0
        return {"scale": [round(clamp(s["scale"][0] * f), 5), round(clamp(s["scale"][1] * f), 5)]}
    if kind == "crop":
        i = d["which"]
        e0, e1 = quad[i], quad[(i + 1) % 4]
        centre = (sum(q[0] for q in quad) / 4, sum(q[1] for q in quad) / 4)
        along = sub(e1, e0)
        n = (-along[1], along[0])
        ln = math.hypot(*n) or 1.0
        n = (n[0] / ln, n[1] / ln)
        if dot(sub(centre, e0), n) < 0:
            n = (-n[0], -n[1])
        moved = dot(sub(p, d["at"]), n)
        x, y, w, h = info["placed"]
        side = EDGE_CROP[i]
        size = w * abs(s["scale"][0]) if side < 2 else h * abs(s["scale"][1])
        crop = list(s["crop"])
        other = crop[side ^ 1]
        crop[side] = round(max(0.0, min(0.99 - other, crop[side] + moved / max(size, 1e-6))), 5)
        return {"crop": crop}
    # The anchor: the picture's point under the pointer becomes it, the picture staying
    # where it is (the position makes up the difference).
    x, y, w, h = info["placed"]
    centre = (x + w / 2, y + h / 2)
    pivot = (centre[0] + s["anchor"][0], centre[1] + s["anchor"][1])
    q = placed_point(s, pivot, p)
    fx, fy = (-1 if s["flip"][0] else 1) * s["scale"][0], (-1 if s["flip"][1] else 1) * s["scale"][1]
    dv = sub(pivot, q)
    rs = turn((dv[0] * fx, dv[1] * fy), s["rotation"])
    pos = (s["position"][0] + dv[0] - rs[0], s["position"][1] + dv[1] - rs[1])
    return {"anchor": [round(q[0] - centre[0], 2), round(q[1] - centre[1], 2)], "position": [round(pos[0], 2), round(pos[1], 2)]}


def placed_point(s, pivot, p):
    """The placed picture's point that canvas point p shows (the Transform undone)."""
    d = (p[0] - pivot[0] - s["position"][0], p[1] - pivot[1] - s["position"][1])
    d = turn(d, -s["rotation"])
    fx, fy = (-1 if s["flip"][0] else 1) * s["scale"][0], (-1 if s["flip"][1] else 1) * s["scale"][1]
    return (pivot[0] + d[0] / fx, pivot[1] + d[1] / fy)


def show(sh, item):
    """Show `item`'s Transform on the record monitor (None: show none)."""
    cur = getattr(sh, "transform_show", None)
    if cur is not None and cur.item == item:
        if cur.drag is None:
            try:
                cur.refresh()
            except Exception:  # noqa: BLE001  (gone)
                cur.end()
        return cur
    if cur is not None:
        cur.end()
    if not item:
        return None
    try:
        sh.transform_show = Showing(sh, item)
    except Exception as err:  # noqa: BLE001
        sh.say(f"transform: {err}")
        sh.transform_show = None
    pic = picture(sh)
    if pic is not None:
        pic.setMouseTracking(True)
    return sh.transform_show


def picture(sh):
    for h in sh.widgets.values():
        p = h.panel
        if p["kind"] == "monitor" and p["args"].get("monitor", "record") == "record" and h.instance is not None:
            return h.instance.body.picture
    return None
