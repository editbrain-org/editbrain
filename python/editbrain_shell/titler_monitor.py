"""Titler titles placed and typed on a monitor's picture: the record monitor's, over the
cut, for a title cut in under the record playhead; the source monitor's for a title clip
there. The Titler panel holds the controls; this is the picture side of it.

Every layer has an outline over the picture; the chosen one has a handle at each corner
and its anchor. With the mouse on the picture, while stopped:

    inside a layer             click to choose it, drag to move it
    a corner's handle          drag to scale it
    just outside a corner      drag to turn it (Shift: by 15 degrees)
    the anchor (Ctrl)          drag to the box's nearest named point: the text stays put
    a text layer, double-click type into it (Enter or a click elsewhere ends, Shift+Enter
                               a new line, Esc puts it back)

A drag or a typing run is one undo step, previewed on the monitor as it goes. The marks
are the shell's own (SetMonitorMarks), drawn only while the picture is still and, on the
record monitor, only over the title's own frames.
"""

import copy
import math

from PySide6 import QtCore, QtGui, QtWidgets

from editbrain import text as TX
from . import titler as T

CHOSEN = [0.36, 0.61, 1.0, 1.0]
OTHER = [0.36, 0.61, 1.0, 0.45]
ANCHOR_COLOUR = [0.95, 0.76, 0.31, 1.0]
CARET = [1.0, 1.0, 1.0, 1.0]
SELECTED = [0.36, 0.61, 1.0, 0.35]
# Screen pixels: a corner's handle is grabbed this near, turned this far past it.
HANDLE, TURN, ANCHOR = 8, 26, 8
ROLE_NUMBER = {"record": 1, "source": 2}
NAMED = ("top_left", "top", "top_right", "left", "center", "right", "bottom_left", "bottom", "bottom_right")


def dist(a, b):
    return math.hypot(a[0] - b[0], a[1] - b[1])


def corners(ink):
    x0, y0, x1, y1 = ink
    return [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]


def named_points(ink):
    x0, y0, x1, y1 = ink
    mx, my = (x0 + x1) / 2, (y0 + y1) / 2
    return dict(zip(NAMED, [(x0, y0), (mx, y0), (x1, y0), (x0, my), (mx, my), (x1, my), (x0, y1), (mx, y1), (x1, y1)]))


def caret_places(units, ink, n):
    """Where the cursor goes before each character 0..n of a text layer: (x, top, bottom),
    from its glyphs' boxes (a character with no ink, a space, takes the one before's end)."""
    by_char = {u[0]: u for u in units}
    lines = {}
    for c, _w, ln, b in units:
        top, bot = lines.get(ln, (b[1], b[3]))
        lines[ln] = (min(top, b[1]), max(bot, b[3]))
    out = []
    last = None
    for i in range(n + 1):
        u = by_char.get(i)
        if u is not None:
            top, bot = lines[u[2]]
            out.append((u[3][0], top, bot))
            last = u
        elif last is not None:
            top, bot = lines[last[2]]
            out.append((last[3][2] + (0 if i - 1 in by_char else 6 * (i - last[0] - 1)), top, bot))
        else:
            out.append((ink[0], ink[1], ink[3]))
    return out


class OnMonitor:
    """The panel's title edited on monitor `role`'s picture; `span` the record frames
    [first, end) the title is cut in over (None on the source monitor)."""

    def __init__(self, panel, role, span=None):
        self.panel, self.role, self.span = panel, role, span
        self.sh, self.e = panel.ctx._shell, panel.ctx.engine
        self.bounds = []
        self.canvas = (1920, 1080)
        self.drag = None
        self.open = False  # a transaction of ours: a drag or a typing run
        self.typing = False
        self.cursor = self.sel = 0
        self.before = ""
        self.refresh()

    # What is where.

    def canvas_size(self):
        try:
            m = next(m for m in self.e.status().monitors if m.monitor == ROLE_NUMBER[self.role])
            if m.canvas_width:
                return (m.canvas_width, m.canvas_height)
        except Exception:  # noqa: BLE001
            pass
        return self.canvas

    def refresh(self):
        """The layers laid out again where the monitor shows them, the marks to match."""
        doc = self.panel.doc
        self.canvas = self.canvas_size()
        self.bounds = []
        if doc is not None:
            try:
                self.bounds = self.e.titler("layout", doc, width=self.canvas[0], height=self.canvas[1], frame=self.panel.frame) or []
            except Exception as ex:  # noqa: BLE001
                self.panel.ctx.say(f"titler: {ex}")
        self.draw()

    def chosen(self):
        return next((b for b in self.bounds if b["id"] == self.panel.layer_id), None)

    def text(self):
        l = self.panel.layer() or {}
        return l.get("content", "") if l.get("type") == "text" else None

    def carets(self):
        b = self.chosen()
        t = self.text()
        if b is None or t is None:
            return []
        return caret_places(b.get("units") or [], b["ink"], len(t))

    # The marks.

    def draw(self):
        k = self.canvas[1] / 1080  # the frame's pixels a 1080 line
        marks = []

        def line(a, b, width, colour):
            marks.append({"line": [list(a), list(b)], "width": width, "colour": colour})

        for b in self.bounds:
            on = b["id"] == self.panel.layer_id
            cs = corners(b["ink"])
            for i in range(4):
                line(cs[i], cs[(i + 1) % 4], 1.5 if on else 1.0, CHOSEN if on else OTHER)
            if on and not self.typing:
                for c in cs:
                    marks.append({"square": list(c), "size": 8, "colour": CHOSEN})
                marks.append({"square": list(b["anchor"]), "size": 7, "colour": ANCHOR_COLOUR})
        if self.typing:
            places = self.carets()
            if places:
                a, z = sorted((self.cursor, self.sel))
                for i in range(a, z):
                    x0, top, bot = places[i]
                    x1 = places[i + 1][0] if places[i + 1][1] == top else x0 + 8 * k
                    marks.append({"fill": [[x0, top], [x1, top], [x1, bot], [x0, bot]], "colour": SELECTED})
                x, top, bot = places[min(self.cursor, len(places) - 1)]
                line((x, top), (x, bot), 2, CARET)
        if self.span:
            for m in marks:
                m["frames"] = list(self.span)
        try:
            self.e.set_monitor_marks(marks, monitor=self.role)
        except Exception as ex:  # noqa: BLE001
            self.panel.ctx.say(f"titler: {ex}")

    def end(self):
        """Editing on the picture ends: typing kept, a drag let go, the marks gone."""
        self.end_typing()
        if self.drag is not None:
            self.drag = None
            self.finish(keep=False)
        try:
            self.e.set_monitor_marks([], monitor=self.role)
        except Exception:  # noqa: BLE001
            pass
        pic = self.picture()
        if pic is not None:
            pic.unsetCursor()

    def picture(self):
        for h in self.sh.widgets.values():
            p = h.panel
            if p["kind"] == "monitor" and p["args"].get("monitor", "record") == self.role and h.instance is not None:
                return h.instance.body.picture
        return None

    # Changing it: a preview while it goes, one undo step when it ends.

    def begin(self, label):
        if not self.open:
            self.e.begin(label, preview=True)
            self.open = True

    def finish(self, keep=True):
        if self.open:
            self.open = False
            self.e.commit() if keep else self.e.abort()
            if keep:
                self.panel.keep_now()  # its file brought up to date (the clip already is)

    def show_doc(self):
        """The panel's document onto the clip, inside our open preview, and laid out again."""
        self.e.set_property(self.panel.clip, T.PROP, self.panel.doc)
        self.refresh()

    # The mouse.

    def to_canvas(self, w, pos):
        """A point in the picture widget as canvas pixels, and canvas pixels a screen pixel
        (the picture is fitted and centered, as the engine shows it)."""
        cw, ch = self.canvas
        dpr = w.devicePixelRatioF()
        W, H = w.width() * dpr, w.height() * dpr
        s = min(W / cw, H / ch)
        x, y = (W - cw * s) / 2, (H - ch * s) / 2
        return ((pos.x() * dpr - x) / s, (pos.y() * dpr - y) / s), dpr / s

    def hit(self, p, k, ctrl=False):
        """What is under canvas point p (k canvas pixels a screen pixel): ("anchor",),
        ("scale", corner), ("move", layer id), ("turn", corner), or None."""
        b = self.chosen()
        if b is not None:
            if ctrl and dist(p, b["anchor"]) <= ANCHOR * k:
                return ("anchor", b["id"])
            for i, c in enumerate(corners(b["ink"])):
                if dist(p, c) <= HANDLE * k:
                    return ("scale", b["id"], i)
        pad = 4 * k
        for ob in sorted(self.bounds, key=lambda x: x["id"] != self.panel.layer_id):
            x0, y0, x1, y1 = ob["ink"]
            if x0 - pad <= p[0] <= x1 + pad and y0 - pad <= p[1] <= y1 + pad:
                return ("move", ob["id"])
        if b is not None:
            for i, c in enumerate(corners(b["ink"])):
                if dist(p, c) <= TURN * k:
                    return ("turn", b["id"], i)
        return None

    CURSORS = {"anchor": QtCore.Qt.CursorShape.CrossCursor, "move": QtCore.Qt.CursorShape.SizeAllCursor,
               "scale": QtCore.Qt.CursorShape.SizeFDiagCursor, "turn": QtCore.Qt.CursorShape.PointingHandCursor}

    def mouse(self, w, ev):
        """A mouse event on the picture widget: True if it was the title's."""
        Ty = QtCore.QEvent.Type
        t = ev.type()
        st = self.sh.monitor_states.get(self.role)
        if st is not None and st.moving:
            return False
        p, k = self.to_canvas(w, ev.position())
        mods = ev.modifiers()
        shift = bool(mods & QtCore.Qt.KeyboardModifier.ShiftModifier)
        h = self.hit(p, k, ctrl=bool(mods & QtCore.Qt.KeyboardModifier.ControlModifier))
        if t == Ty.MouseMove and self.drag is None:
            if self.typing and h and h[0] == "move" and h[1] == self.panel.layer_id:
                w.setCursor(QtCore.Qt.CursorShape.IBeamCursor)
            elif h:
                w.setCursor(self.CURSORS[h[0]])
            else:
                w.unsetCursor()
            return False
        if ev.button() not in (QtCore.Qt.MouseButton.LeftButton, QtCore.Qt.MouseButton.NoButton):
            return False
        if t == Ty.MouseButtonDblClick:
            if h and h[0] == "move":
                if h[1] != self.panel.layer_id:
                    self.panel.choose(h[1])
                if self.text() is not None:
                    self.drag = None
                    self.start_typing(self.nearest(p))
                    return True
            return bool(h)
        if t == Ty.MouseButtonPress:
            if self.typing:
                if h and h[0] == "move" and h[1] == self.panel.layer_id:
                    c = self.nearest(p)
                    self.cursor = c
                    if not shift:
                        self.sel = c
                    self.drag = {"kind": "select"}
                    self.draw()
                    return True
                self.end_typing()
                if not h:
                    return True
            if not h:
                return False
            if h[1] != self.panel.layer_id:
                self.panel.choose(h[1])
                self.refresh()
            b = self.chosen()
            layer = self.panel.layer_at() or self.panel.layer()
            if b is None or layer is None:
                return True
            self.drag = {"kind": h[0], "at": p, "k": k, "t0": copy.deepcopy(layer.get("transform") or {}), "box": b, "moved": False,
                         "corner": h[2] if len(h) > 2 else None}
            return True
        if t == Ty.MouseMove and self.drag is not None:
            d = self.drag
            if d["kind"] == "select":
                self.cursor = self.nearest(p)
                self.draw()
                return True
            if not d["moved"] and dist(p, d["at"]) < 2 * d["k"]:
                return True
            if d["kind"] == "anchor":
                d["moved"] = True
                return True  # placed on release
            if not d["moved"]:
                d["moved"] = True
                self.begin({"move": TX.tr("Move title layer"), "scale": TX.tr("Scale title layer"), "turn": TX.tr("Turn title layer")}[d["kind"]])
            self.panel.set_transform(self.dragged(d, p, shift), live=True)
            self.show_doc()
            return True
        if t == Ty.MouseButtonRelease and self.drag is not None:
            d, self.drag = self.drag, None
            if d["kind"] == "anchor" and d["moved"]:
                pts = named_points(d["box"]["ink"])
                self.panel.set_anchor(min(pts, key=lambda n: dist(pts[n], p)))
                self.panel.keep_now()
                self.refresh()
            elif d["kind"] not in ("select", "anchor"):
                self.finish(keep=d["moved"])
                self.refresh()
            return True
        return False

    def dragged(self, d, p, shift):
        """The chosen layer's transform for a drag from d["at"] to p."""
        t = copy.deepcopy(d["t0"])
        ch = self.canvas[1]
        a = d["box"]["anchor"]
        if d["kind"] == "move":
            pos = t.get("position") or [0.0, 0.0]
            t["position"] = [round(pos[0] + (p[0] - d["at"][0]) / ch, 6), round(pos[1] - (p[1] - d["at"][1]) / ch, 6)]
        elif d["kind"] == "scale":
            r0 = dist(d["at"], a)
            f = dist(p, a) / r0 if r0 > 1 else 1.0
            s0 = t.get("scale") or [1.0, 1.0]
            t["scale"] = [round(max(0.01, s0[0] * f), 4), round(max(0.01, s0[1] * f), 4)]
        elif d["kind"] == "turn":
            # Clockwise on screen (y down) is the other way in the title (y up).
            turn = math.degrees(math.atan2(p[1] - a[1], p[0] - a[0]) - math.atan2(d["at"][1] - a[1], d["at"][0] - a[0]))
            r = (t.get("rotation") or 0.0) - turn
            r = (r + 180) % 360 - 180
            if shift:
                r = round(r / 15) * 15
            t["rotation"] = round(r, 2)
        return t

    # Typing.

    def nearest(self, p):
        places = self.carets()
        if not places:
            return 0
        return min(range(len(places)), key=lambda i: abs(places[i][0] - p[0]) + 4 * (0 if places[i][1] <= p[1] <= places[i][2] else min(abs(p[1] - places[i][1]), abs(p[1] - places[i][2]))))

    def start_typing(self, cursor=None):
        if self.typing or self.text() is None:
            return
        self.begin(TX.tr("Type title"))
        self.typing = True
        self.before = self.text()
        n = len(self.before)
        self.cursor = self.sel = n if cursor is None else max(0, min(n, cursor))
        self.draw()

    def end_typing(self, keep=True):
        if not self.typing:
            return
        self.typing = False
        if not keep:
            self.set_content(self.before, 0, preview=False)
        self.finish(keep=keep and self.text() != self.before)
        self.refresh()

    def set_content(self, text, cursor, sel=None, preview=True):
        l = self.panel.layer()
        if l is None:
            return
        l["content"] = text
        self.cursor = cursor
        self.sel = cursor if sel is None else sel
        self.panel.fill_layers()
        self.panel.fill_form()
        if preview:
            self.show_doc()

    def replace(self, s):
        t = self.text() or ""
        a, b = sorted((self.cursor, self.sel))
        self.set_content(t[:a] + s + t[b:], a + len(s))

    def key(self, ev):
        """A key while typing on the picture: True if it was typed."""
        K, M = QtCore.Qt.Key, QtCore.Qt.KeyboardModifier
        k, m = ev.key(), ev.modifiers()
        ctrl, shift = bool(m & M.ControlModifier), bool(m & M.ShiftModifier)
        if k == K.Key_F1 or (ctrl and k == K.Key_K):
            return False
        t = self.text() or ""
        a, b = sorted((self.cursor, self.sel))
        n = len(t)
        if k in (K.Key_Return, K.Key_Enter):
            self.replace("\n") if shift else self.end_typing()
        elif k == K.Key_Escape:
            self.end_typing(keep=False)
        elif k == K.Key_Backspace:
            if a == b and a > 0:
                self.sel = a - 1
            self.replace("")
        elif k == K.Key_Delete:
            if a == b and b < n:
                self.sel = b + 1
            self.replace("")
        elif k in (K.Key_Left, K.Key_Right, K.Key_Home, K.Key_End):
            c = self.cursor
            if k == K.Key_Left:
                c = a if a != b and not shift else max(0, c - 1)
            elif k == K.Key_Right:
                c = b if a != b and not shift else min(n, c + 1)
            elif k == K.Key_Home:
                c = t.rfind("\n", 0, c) + 1
            else:
                e = t.find("\n", c)
                c = n if e < 0 else e
            self.cursor = c
            if not shift:
                self.sel = c
            self.draw()
        elif ctrl and k == K.Key_A:
            self.sel, self.cursor = 0, n
            self.draw()
        elif ctrl and k in (K.Key_C, K.Key_X):
            if a != b:
                QtWidgets.QApplication.clipboard().setText(t[a:b])
                if k == K.Key_X:
                    self.replace("")
        elif ctrl and k == K.Key_V:
            self.replace(QtWidgets.QApplication.clipboard().text())
        elif not (ctrl or m & M.AltModifier) and ev.text() and ev.text().isprintable():
            self.replace(ev.text())
        return True

    def pressed_elsewhere(self, w):
        """A click anywhere else in the interface ends typing on the picture."""
        if self.typing and w is not self.picture():
            self.end_typing()


def current(sh):
    return getattr(sh, "titler_monitor", None)


def key(sh, ev):
    """The keyboard while typing on a monitor's picture: True if it was typed."""
    tm = current(sh)
    if tm is None or not tm.typing:
        return False
    try:
        return tm.key(ev)
    except Exception as err:  # noqa: BLE001
        sh.say(f"titler: {err}")
        return True


def mouse(sh, role, w, ev):
    tm = current(sh)
    if tm is None or tm.role != role:
        return False
    try:
        return tm.mouse(w, ev)
    except Exception as err:  # noqa: BLE001  (refused: said, the drag let go)
        sh.say(f"titler: {err}")
        tm.drag = None
        tm.finish(keep=False)
        return True


def pressed_elsewhere(sh, w):
    tm = current(sh)
    if tm is not None:
        tm.pressed_elsewhere(w)


def on_transport(sh, t):
    """Playing on its monitor: typing ends (the marks go by themselves while it moves)."""
    tm = current(sh)
    if tm is not None and t.motion_num != 0 and t.monitor == ROLE_NUMBER[tm.role]:
        tm.end_typing()
