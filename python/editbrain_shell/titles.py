"""Titles: a new one (Ctrl+T), editing one on a monitor's picture and in the Title tab,
and the monitors' guides (Ctrl+Shift+G, and each monitor's right-click Guides menu).

A title is edited on the monitor that shows it, only while stopped: the record monitor
for a use cut into its sequence, the source monitor for a title clip in a bin. The
engine draws the title's frame, corner handles, anchor, text cursor and selection over
the picture (never into it). With the mouse on the picture:

    inside the frame          drag to move it; double-click to type there
    a corner's handle         drag to scale (Shift: one direction at a time)
    just outside a corner     drag to rotate (Shift: by 15 degrees)
    the anchor (the cross)    Ctrl+drag to move the point it scales and turns about

Typing works like renaming: the keyboard types until Enter or a click elsewhere
(Shift+Enter a new line, Esc puts the text back as it was). A typing run or a drag is
one undo step, tried as a preview the monitor shows as it goes. Playing, Esc on the
monitor or the Title tab, or Done ends editing.
"""

import math

from PySide6 import QtCore, QtGui, QtWidgets

from editbrain import text as TX
from . import actions as A
from .actions import FLICKS, action

PANEL = "title"
SECONDS = 5  # a new title's length
GUIDES = "shell.guides"  # preference: {"source": guides, "record": guides}, as each monitor's menu last set them
FIRST_GUIDES = {"safe": "93/90", "centre": True, "aspect": "", "mask": ""}
NO_GUIDES = {"safe": "", "centre": False, "aspect": "", "mask": ""}
SAFES = {"": TX.tr_later("None"), "93/90": TX.tr_later("Action 93%, title 90%"), "90/80": TX.tr_later("Action 90%, title 80% (SD)")}
ASPECTS = ["2.39", "1.85", "4:3", "9:16", "4:5", "1:1"]
MASKS = {"": TX.tr_later("None"), "dim": TX.tr_later("Dimmed"), "solid": TX.tr_later("Solid black")}
# Screen pixels: a handle is grabbed this near, rotation this far past a corner.
HANDLE, ROTATE, ANCHOR, SNAP = 7, 26, 8, 6


def sub(a, b):
    return (a[0] - b[0], a[1] - b[1])


def dot(a, b):
    return a[0] * b[0] + a[1] * b[1]


def dist(a, b):
    return math.hypot(a[0] - b[0], a[1] - b[1])


def inside(quad, p):
    """p within a convex quadrilateral, its corners in order either way round."""
    sides = [(b[0] - a[0]) * (p[1] - a[1]) - (b[1] - a[1]) * (p[0] - a[0]) for a, b in zip(quad, quad[1:] + quad[:1])]
    return all(s >= 0 for s in sides) or all(s <= 0 for s in sides)


def to_segment(p, a, b):
    """How far p is from the segment a to b."""
    d = sub(b, a)
    n = dot(d, d)
    t = 0.0 if n == 0 else max(0.0, min(1.0, dot(sub(p, a), d) / n))
    return dist(p, (a[0] + t * d[0], a[1] + t * d[1]))


def monitor_of(ctx_or_status, role):
    want = {"record": 1, "source": 2}[role]
    return next(m for m in ctx_or_status.monitors if m.monitor == want)


class Editing:
    """The title being edited (the shell has one at a time, shell.title_edit): which,
    on which monitor, its layout there, and the text cursor while typing."""

    def __init__(self, sh, target, role):
        self.sh, self.e = sh, sh.engine
        self.target, self.role = target, role
        self.typing = False
        self.cursor = self.sel = 0
        self.open = False  # a transaction of ours is open: typing, or a drag
        self.before = ""  # the text when typing began
        self.drag = None
        self.info = None
        self.canvas = (0, 0)
        self.refresh()

    # What it is.

    @property
    def title(self):
        return self.info["title"]

    @property
    def text(self):
        return self.title["text"]

    @property
    def layout(self):
        return self.info["layout"]

    def refresh(self):
        """The title and its layout on the monitor's picture, read again; the marks
        over the picture to match."""
        m = monitor_of(self.e.status(), self.role)
        if m.canvas_width:
            self.canvas = (m.canvas_width, m.canvas_height)
        self.info = self.e.title(self.target, size=self.canvas)
        n = len(self.text)
        self.cursor, self.sel = min(self.cursor, n), min(self.sel, n)
        self.show()

    def show(self):
        c = self.cursor if self.typing else -1
        self.e.set_title_editing(self.target, c, self.sel if self.typing else c, monitor=self.role)
        panel = self.panel()
        if panel is not None:
            panel.follow(self)

    def panel(self):
        h = self.sh.widgets.get(PANEL)
        return h.instance if h is not None else None

    def picture(self):
        """The monitor panel's picture widget this title is edited on, or None."""
        for h in self.sh.widgets.values():
            p = h.panel
            if p["kind"] == "monitor" and p["args"].get("monitor", "record") == self.role and h.instance is not None:
                return h.instance.body.picture
        return None

    # Changing it.

    def change(self, changes, label=None):
        """Change the title: in the open typing run or drag, else as one undo step."""
        if self.typing and "text" not in changes:
            self.end_typing()
        self.e.set_title(self.target, changes, label=label or TX.tr("Title"))
        self.refresh()

    def begin(self, label):
        if not self.open:
            self.e.begin(label, preview=True)
            self.open = True

    def finish(self, keep=True):
        if self.open:
            self.open = False
            self.e.commit() if keep else self.e.abort()

    def end(self):
        """Editing ends: typing kept, the marks gone."""
        self.end_typing()
        if self.drag is not None:
            self.drag = None
            self.finish(keep=False)
        if self.sh.title_edit is self:
            self.sh.title_edit = None
        try:
            self.e.set_title_editing(0, monitor=self.role)
        except Exception as err:  # noqa: BLE001
            self.sh.say(f"title: {err}")
        pic = self.picture()
        if pic is not None:
            pic.setMouseTracking(False)
            pic.unsetCursor()
        panel = self.panel()
        if panel is not None:
            panel.follow(None)

    def on_transport(self, t):
        if t.motion_num != 0 and t.monitor == {"record": 1, "source": 2}[self.role]:
            self.end()

    def on_project(self):
        if self.open:
            return  # our own preview: refreshed as we go
        try:
            self.refresh()
        except Exception:  # noqa: BLE001  (undone, deleted: there is nothing to edit)
            self.end()

    # Typing.

    def start_typing(self, cursor=None, select_all=False):
        if self.typing:
            return
        self.begin(TX.tr("Type title"))
        self.typing = True
        self.before = self.text
        n = len(self.text)
        self.cursor = n if cursor is None else max(0, min(n, cursor))
        self.sel = 0 if select_all else self.cursor
        self.show()

    def end_typing(self, keep=True):
        """Typing ends: the run kept as one undo step, or with keep=False (Esc) put back."""
        if not self.typing:
            return
        self.typing = False
        self.finish(keep=keep and self.text != self.before)
        self.refresh()

    def set_text(self, text, cursor, sel=None):
        if not self.typing:
            self.start_typing(cursor)
        self.cursor = cursor
        self.sel = cursor if sel is None else sel
        if text != self.text:
            self.e.set_title(self.target, {"text": text}, label=TX.tr("Type title"))
        self.refresh()

    def replace(self, s):
        a, b = sorted((self.cursor, self.sel))
        self.set_text(self.text[:a] + s + self.text[b:], a + len(s))

    def line_of(self, i):
        starts = self.layout["lines"]
        return max(n for n, s in enumerate(starts) if s <= i)

    def key(self, ev):
        """A key while typing on the picture: True if it was typed (all but the palette's
        and help's)."""
        K, M = QtCore.Qt.Key, QtCore.Qt.KeyboardModifier
        k, m = ev.key(), ev.modifiers()
        ctrl, shift = bool(m & M.ControlModifier), bool(m & M.ShiftModifier)
        if k in (K.Key_F1,) or (ctrl and k == K.Key_K):
            return False
        t, (a, b) = self.text, sorted((self.cursor, self.sel))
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
        elif k in (K.Key_Left, K.Key_Right, K.Key_Home, K.Key_End, K.Key_Up, K.Key_Down):
            self.move(k, shift)
        elif ctrl and k == K.Key_A:
            self.sel, self.cursor = 0, n
            self.show()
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

    def move(self, k, shift):
        K = QtCore.Qt.Key
        t, (a, b) = self.text, sorted((self.cursor, self.sel))
        starts = self.layout["lines"]
        line = self.line_of(self.cursor)
        end_of = lambda i: starts[i + 1] - 1 if i + 1 < len(starts) else len(t)  # noqa: E731
        c = self.cursor
        if k == K.Key_Left:
            c = a if a != b and not shift else max(0, c - 1)
        elif k == K.Key_Right:
            c = b if a != b and not shift else min(len(t), c + 1)
        elif k == K.Key_Home:
            c = starts[line]
        elif k == K.Key_End:
            c = end_of(line)
        else:
            to = line - 1 if k == K.Key_Up else line + 1
            if 0 <= to < len(starts):
                here = self.layout["carets"][c][0]
                c = min(range(starts[to], end_of(to) + 1), key=lambda i: dist(self.layout["carets"][i][0], here))
        self.cursor = c
        if not shift:
            self.sel = c
        self.show()

    def nearest(self, p):
        """The cursor place nearest a canvas point."""
        carets = self.layout["carets"]
        return min(range(len(carets)), key=lambda i: to_segment(p, carets[i][0], carets[i][1]))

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

    def hit(self, p, k, ctrl=False):
        """What is under a canvas point, k canvas pixels a screen pixel: "anchor" (with
        Ctrl: it sits in the middle, where a title is grabbed to move it), ("scale",
        corner), ("rotate", corner), "inside", or None."""
        block = [tuple(c) for c in self.layout["block"]]
        if ctrl and dist(p, self.layout["anchor"]) <= ANCHOR * k:
            return "anchor"
        for i, c in enumerate(block):
            if dist(p, c) <= HANDLE * k:
                return ("scale", i)
        if inside(block, p):
            return "inside"
        for i, c in enumerate(block):
            if dist(p, c) <= ROTATE * k:
                return ("rotate", i)
        return None

    CURSORS = {"anchor": QtCore.Qt.CursorShape.CrossCursor, "inside": QtCore.Qt.CursorShape.SizeAllCursor,
               "scale": QtCore.Qt.CursorShape.SizeFDiagCursor, "rotate": QtCore.Qt.CursorShape.PointingHandCursor}

    def mouse(self, w, ev):
        """A mouse event on the picture widget: True if it was the title's."""
        Ty = QtCore.QEvent.Type
        t = ev.type()
        p, k = self.to_canvas(w, ev.position())
        shift = bool(ev.modifiers() & QtCore.Qt.KeyboardModifier.ShiftModifier)
        h = self.hit(p, k, ctrl=bool(ev.modifiers() & QtCore.Qt.KeyboardModifier.ControlModifier))
        if t == Ty.MouseMove and self.drag is None:
            what = h[0] if isinstance(h, tuple) else h
            if self.typing and h == "inside":
                w.setCursor(QtCore.Qt.CursorShape.IBeamCursor)
            elif what in self.CURSORS:
                w.setCursor(self.CURSORS[what])
            else:
                w.unsetCursor()
            return False
        if ev.button() not in (QtCore.Qt.MouseButton.LeftButton, QtCore.Qt.MouseButton.NoButton):
            return False
        if t == Ty.MouseButtonDblClick:
            if h == "inside" or self.typing:
                self.drag = None
                self.start_typing(self.nearest(p))
                return True
            return False
        if t == Ty.MouseButtonPress:
            if self.typing:
                if h == "inside":
                    c = self.nearest(p)
                    self.cursor = c
                    if not shift:
                        self.sel = c
                    self.drag = {"kind": "select"}
                    self.show()
                    return True
                self.end_typing()
                return h is None
            if h is None:
                return False
            kind, corner = h if isinstance(h, tuple) else (h, None)
            self.drag = {"kind": kind, "corner": corner, "at": p, "k": k, "title": self.title, "layout": self.layout, "moved": False}
            return True
        if t == Ty.MouseMove and self.drag is not None:
            d = self.drag
            if d["kind"] == "select":
                self.cursor = self.nearest(p)
                self.show()
                return True
            if not d["moved"] and dist(p, d["at"]) < 2 * k:
                return True
            if not d["moved"]:
                d["moved"] = True
                self.begin({"inside": TX.tr("Move title"), "scale": TX.tr("Scale title"), "rotate": TX.tr("Rotate title"), "anchor": TX.tr("Move title anchor")}[d["kind"]])
            changes = self.dragged(d, p, shift)
            if changes:
                self.e.set_title(self.target, changes, label=TX.tr("Title"))
                self.refresh()
            return True
        if t == Ty.MouseButtonRelease and self.drag is not None:
            d, self.drag = self.drag, None
            if d["kind"] != "select":
                self.finish(keep=d["moved"])
                self.refresh()
            return True
        return False

    def dragged(self, d, p, shift):
        """The changes a drag from d["at"] to p makes, from the title as it began."""
        tr, L = d["title"]["transform"], d["layout"]
        W, H = self.info["canvas"]
        a, kind = L["anchor"], d["kind"]
        tl, tr_, _, bl = [tuple(c) for c in L["block"]]
        u, v = sub(tr_, tl), sub(bl, tl)
        lu, lv = math.hypot(*u) or 1.0, math.hypot(*v) or 1.0
        u, v = (u[0] / lu, u[1] / lu), (v[0] / lv, v[1] / lv)
        if kind == "inside":
            dx, dy = p[0] - d["at"][0], p[1] - d["at"][1]
            return {"transform": {"x": tr["x"] + dx / W, "y": tr["y"] + dy / H}}
        if kind == "rotate":
            turn = math.degrees(math.atan2(p[1] - a[1], p[0] - a[0]) - math.atan2(d["at"][1] - a[1], d["at"][0] - a[0]))
            r = tr["rotation"] + turn
            r = (r + 180) % 360 - 180
            if shift:
                r = round(r / 15) * 15
            return {"transform": {"rotation": round(r, 2)}}
        if kind == "scale":
            c0 = L["block"][d["corner"]]
            clamp = lambda s: max(0.01, min(100.0, s))  # noqa: E731
            if shift:
                l0, l1 = sub(c0, a), sub(p, a)
                x0, y0 = dot(l0, u), dot(l0, v)
                x1, y1 = dot(l1, u), dot(l1, v)
                sx = tr["scale_x"] * abs(x1 / x0) if abs(x0) > 1 else tr["scale_x"]
                sy = tr["scale_y"] * abs(y1 / y0) if abs(y0) > 1 else tr["scale_y"]
                return {"transform": {"scale_x": round(clamp(sx), 4), "scale_y": round(clamp(sy), 4)}}
            r0 = dist(c0, a)
            f = dist(p, a) / r0 if r0 > 1 else 1.0
            return {"transform": {"scale_x": round(clamp(tr["scale_x"] * f), 4), "scale_y": round(clamp(tr["scale_y"] * f), 4)}}
        # The anchor: the point of the block under the pointer becomes it, the block
        # staying where it is. It snaps to the block's corners, edges' middles and center.
        q = sub(p, tl)
        fx, fy = dot(q, u) / lu, dot(q, v) / lv
        k = d["k"]
        for s in (0.0, 0.5, 1.0):
            if abs(fx - s) * lu <= SNAP * k:
                fx = s
            if abs(fy - s) * lv <= SNAP * k:
                fy = s
        at = (tl[0] + fx * lu * u[0] + fy * lv * v[0], tl[1] + fx * lu * u[1] + fy * lv * v[1])
        return {"transform": {"anchor_x": round(fx, 4), "anchor_y": round(fy, 4), "x": at[0] / W, "y": at[1] / H}}

    def pressed_elsewhere(self, w):
        """A click anywhere else in the interface ends typing on the picture."""
        if not self.typing:
            return
        pic, panel = self.picture(), self.panel()
        if w is pic or (panel is not None and panel.holds_text(w)):
            return
        self.end_typing()


def edit(ctx, target, role, typing=False, select_all=False):
    """Edit a title on a monitor, opening the Title tab."""
    sh = ctx.shell
    if sh.title_edit is not None:
        if sh.title_edit.target == target and sh.title_edit.role == role:
            show_panel(ctx)
            return sh.title_edit
        sh.title_edit.end()
    ed = Editing(sh, target, role)
    sh.title_edit = ed
    pic = ed.picture()
    if pic is not None:
        pic.setMouseTracking(True)
    show_panel(ctx)
    ed.show()
    if typing:
        ed.start_typing(select_all=select_all)
        # The keys to the monitor, typed onto the picture.
        pid = next((pid for pid, h in sh.widgets.items() if h.panel["kind"] == "monitor" and h.panel["args"].get("monitor", "record") == role), None)
        if pid is not None:
            sh.show_panel(pid, keep_monitor=True)
    return ed


def show_panel(ctx):
    """The Title tab, beside the Bins panel (opened there if the layout has none)."""
    sh = ctx.shell
    if PANEL not in sh.widgets:
        sh.open_panel({"id": PANEL, "kind": PANEL, "title": TX.tr_later("Title")}, next_to="bins" if "bins" in sh.widgets else None)
    h = sh.widgets.get(PANEL)
    if h is not None:
        sh.bring_forward(h)
    return h


def _bin_host(sh):
    return sh.widgets.get(sh.last_focused.get("bin")) or next((h for p, h in sh.widgets.items() if p.startswith("bin-")), None)


@action("title.window", "Title tab")
def title_window(ctx):
    """Show the Title tab beside the bins, where a title's text, font, colors and
    placement are set."""
    show_panel(ctx)
    ctx.shell.show_panel(PANEL)


@action("title.new", "New title")
def new(ctx, text=None):
    """A title in the bin used last, cut in at the record monitor's playhead for 5
    seconds on the track above the highest with picture there (a track added if need
    be), as one undo step, then edited on the record monitor with its text chosen to
    type over. With no sequence in the record monitor, the title is made in the bin and
    edited on the source monitor."""
    sh, e = ctx.shell, ctx.engine
    host = _bin_host(sh)
    if host is None or host.instance is None:
        raise RuntimeError(TX.tr("open a bin to make the title in"))
    rec = ctx.monitor("record")
    got = e.new_title(text, bin=host.instance.bin)
    if not got["item"]:
        title = got["clip"]
        e.set_monitor("source")
        e.play_clip(title)
        edit(ctx, title, "source", typing=True, select_all=True)
        return title
    item = got["item"]
    e.set_monitor("record")
    e.seek_frame(rec.frame)
    edit(ctx, item, "record", typing=True, select_all=True)
    return item


@action("title.edit", "Edit title")
def edit_title(ctx, target=0, monitor=None):
    """Edit a title (an item cut in, or a title clip) on its monitor, with the Title tab:
    a use on the record monitor, parked on it; a clip in a bin on the source monitor."""
    e = ctx.engine
    target = int(target)
    info = e.title(target)
    if "matte" in info["title"]:
        raise RuntimeError(TX.tr("a delivery matte: change it with Sequence ▸ Delivery matte"))
    if "bars" in info["title"] or "leader" in info["title"]:
        raise RuntimeError(TX.tr("bars and leaders are as they are: nothing to edit"))
    if "fill" in info["title"]:  # a color clip: the Color box
        from . import generated
        return generated.change(ctx, target, info)
    from . import titler as TT
    clip = int(info.get("clip") or 0) or (0 if info["item"] else target)
    if clip and TT.doc_of(e, clip) is not None:  # made in the Titler: edited there
        if not info["item"]:
            src = ctx.monitor("source")
            if src.clip != clip:
                e.set_monitor("source")
                e.play_clip(clip)
                e.pause()
        h = TT.titler_window(ctx)
        if h is not None and getattr(h, "instance", None) is not None:
            h.instance.edit(clip)
        return h
    if info["item"]:
        role = monitor or "record"
        rec = ctx.monitor("record")
        if rec.sequence:
            item = next((it for t in e.timeline(rec.sequence)["tracks"] for it in t["items"] if it["id"] == info["item"]), None)
            frame = FLICKS * rec.rate_den // rec.rate_num
            if item is not None and not (item["start"] <= rec.frame * frame < item["start"] + item["dur"]):
                e.set_monitor("record")
                e.seek_frame((item["start"] + item["dur"] // 2) // frame)
    else:
        role = monitor or "source"
        src = ctx.monitor("source")
        if src.clip != target:
            e.set_monitor("source")
            e.play_clip(target)
    return edit(ctx, target, role)


@action("title.done", "Done editing the title")
def done(ctx):
    """Stop editing the title: its handles and text cursor leave the picture."""
    if ctx.shell.title_edit is not None:
        ctx.shell.title_edit.end()


# Guides.

def guides_of(ctx, role):
    import json
    m = monitor_of(ctx.status(), role)
    g = json.loads(m.guides_json) if m.guides_json else {}
    return {**NO_GUIDES, **g}


def _role(ctx, monitor):
    return monitor or ("source" if ctx.monitor().monitor == 2 else "record")


@action("monitor.guides", "Set the monitor's guides")
def set_guides(ctx, monitor=None, safe=None, centre=None, aspect=None, mask=None):
    """Guides over a monitor's picture (the active one if not given), never in a render:
    safe areas ("", "93/90", "90/80"), a center cross, an aspect's frame ("", "2.39",
    "1.85", "4:3", "9:16", "4:5", "1:1") and outside it a mask ("", "dim", "solid"). What
    is not given stays; the mix is remembered for Ctrl+Shift+G."""
    role = _role(ctx, monitor)
    g = guides_of(ctx, role)
    for k, v in dict(safe=safe, centre=centre, aspect=aspect, mask=mask).items():
        if v is not None:
            g[k] = v
    ctx.engine.set_monitor_guides(role, **g)
    if g != NO_GUIDES:
        kept = ctx.engine.preferences(GUIDES).get(GUIDES) or {}
        ctx.engine.set_preference(GUIDES, {**kept, role: g})
    return g


@action("monitor.toggle_guides", "Show or hide guides")
def toggle_guides(ctx, monitor=None):
    """Turn the active monitor's guides off, or back on as its Guides menu last set them
    (at first, the safe areas and center cross)."""
    role = _role(ctx, monitor)
    if guides_of(ctx, role) != NO_GUIDES:
        ctx.engine.set_monitor_guides(role, **NO_GUIDES)
        return NO_GUIDES
    g = (ctx.engine.preferences(GUIDES).get(GUIDES) or {}).get(role) or FIRST_GUIDES
    ctx.engine.set_monitor_guides(role, **{**NO_GUIDES, **g})
    return g


def guides_menu(ctx, role, menu):
    """A monitor's Guides submenu on `menu` (a menus.Menu)."""
    g = guides_of(ctx, role)
    run = lambda **kw: A.run(ctx, {"action": "monitor.guides", "args": dict(monitor=role, **kw)})  # noqa: E731
    m = menu.sub(TX.tr("Guides"))
    m.choice(TX.tr("Safe areas"), [(k, TX.tr(v)) for k, v in SAFES.items()], g["safe"], lambda v: run(safe=v))
    m.do(TX.tr("Center cross"), lambda: run(centre=not g["centre"]), checked=g["centre"])
    m.choice(TX.tr("Aspect"), [("", TX.tr("None"))] + [(a, a) for a in ASPECTS], g["aspect"], lambda v: run(aspect=v))
    m.choice(TX.tr("Outside the aspect"), [(k, TX.tr(v)) for k, v in MASKS.items()], g["mask"], lambda v: run(mask=v))
    m.sep()
    m.command("monitor.toggle_guides", monitor=role)
    return m


# The delivery matte.

@action("sequence.matte", "Delivery matte")
def matte(ctx, aspect="2.39"):
    """A delivery matte on the record monitor's sequence: black bars outside a frame of
    `aspect` ("2.39", "1.85", "4:3", "9:16", "4:5", "1:1"), cut in over the whole
    sequence on a track of its own above the rest, and rendered (a monitor's guides never
    are). With one there already, its aspect changes; aspect "" takes it off. One undo
    step."""
    host = _bin_host(ctx.shell)
    bin = host.instance.bin if host is not None and host.instance is not None else 0
    got = ctx.engine.delivery_matte(aspect, bin=bin)
    if not aspect:
        ctx.shell.say(TX.tr("Delivery matte taken off"))
        return None
    ctx.shell.say(TX.tr("Delivery matte: {aspect}, over the whole sequence on a track of its own", aspect=aspect) if got["made"] else TX.tr("Delivery matte: {aspect}", aspect=aspect))
    return got["item"]


def matte_menu(sh, menu):
    """The Sequence menu's Delivery matte: the aspects, and none."""
    m = menu.addMenu(TX.tr("Delivery matte"))
    for a in ASPECTS:
        sh.menu_item(m, "sequence.matte", a, {"aspect": a})
    m.addSeparator()
    sh.menu_item(m, "sequence.matte", TX.tr_later("None"), {"aspect": ""})
    return m
