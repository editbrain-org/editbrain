"""Painting on the record monitor (docs/compositing-audio-spec.md, step 8): a mode of the monitor, as the mask tools are. Picture ▸ Paint (or
Paint on the monitor in the Inspector's Paint section) shows the paint tools in its header:
Color, Clone, Blur, Smear, Heal, Matte, Erase, Hold, and Extend to here.

Drag on the picture to paint a stroke (the engine's stroke session: it plays as it goes,
one undo step). A stroke is on the frame it is painted on; with Shift, or Hold, on the
whole item. Clone and Heal: Alt-click sets where to copy from (a cross shows it as you
paint), kept until set again. Color: Alt-click picks the color from the picture. Matte:
Alt paints black (taking away). Ctrl starting a stroke carries on the stroke chosen in the
Inspector. [ and ] change the brush's size, Shift+[ and ] its hardness; the brush is drawn
on the picture as a circle its size. Extend to here makes the chosen stroke reach the frame
the monitor shows. Esc puts the tools away. The brush (size, hardness, opacity, spacing,
what pressure changes, color) is kept on this machine; a pen's pressure comes through
Qt's tablet events."""

import math
import time

from PySide6 import QtCore

from editbrain import text as TX

from .actions import action

TOOLS = [("colour", TX.tr_later("Color")), ("clone", TX.tr_later("Clone")), ("blur", TX.tr_later("Blur")), ("smear", TX.tr_later("Smear")),
         ("heal", TX.tr_later("Heal")), ("matte", TX.tr_later("Matte")), ("erase", TX.tr_later("Erase"))]
BRUSH = "paint.brush"  # preference
DEFAULT_BRUSH = {"size": 24.0, "hardness": 0.6, "opacity": 1.0, "spacing": 0.15, "pressure": "size", "colour": [1.0, 1.0, 1.0]}
SEND_EVERY = 0.01  # seconds between UpdateStroke batches (100 a second at most)


def brush(e):
    """The brush as kept."""
    b = dict(DEFAULT_BRUSH)
    try:
        b.update(e.preferences(BRUSH).get(BRUSH) or {})
    except Exception:  # noqa: BLE001
        pass
    return b


def set_brush(sh, **fields):
    """The brush changed (kept on this machine) and shown."""
    b = brush(sh.engine)
    b.update(fields)
    b["size"] = max(1.0, min(2000.0, float(b["size"])))
    b["hardness"] = max(0.0, min(1.0, float(b["hardness"])))
    sh.engine.set_preference(BRUSH, b)
    changed(sh)
    return b


class Showing:
    """The paint tools on the record monitor for `item`."""

    role = "record"

    def __init__(self, sh, item):
        self.sh, self.e = sh, sh.engine
        self.item = item
        self.tool = "clone"
        self.hold = False
        self.source = None  # a clone source picked (canvas), for the next stroke
        self.offset = None  # the clone offset kept from the last stroke (shares)
        self.chosen = 0  # the Inspector's chosen stroke
        self.painting = None  # {"last": time sent, "pending": points not yet sent}
        self.pointer = None
        self.canvas = tuple(self.e.compositing(item)["canvas"])
        self.scale = 1.0
        self.refresh()

    def refresh(self):
        try:
            self.scale = float(self.e.paint(self.item).get("canvas_per_pixel") or 1.0) or 1.0
        except Exception:  # noqa: BLE001
            self.scale = 1.0
        self.draw_marks()
        changed(self.sh)

    def end(self):
        if self.painting is not None:
            try:
                self.e.cancel_stroke()
            except Exception:  # noqa: BLE001
                pass
        self.painting = None
        try:
            self.e.set_monitor_marks([], monitor=self.role)
        except Exception:  # noqa: BLE001
            pass
        if getattr(self.sh, "paint_show", None) is self:
            self.sh.paint_show = None
        changed(self.sh)

    def set_tool(self, tool):
        self.tool = tool
        self.draw_marks()
        changed(self.sh)

    def to_canvas(self, w, pos):
        cw, ch = self.canvas
        dpr = w.devicePixelRatioF()
        W, H = w.width() * dpr, w.height() * dpr
        s = min(W / cw, H / ch)
        x, y = (W - cw * s) / 2, (H - ch * s) / 2
        return ((pos.x() * dpr - x) / s, (pos.y() * dpr - y) / s)

    def draw_marks(self):
        """The brush's circle at the pointer, and the clone source's cross."""
        marks = []
        if self.pointer is not None:
            b = brush(self.e)
            r = max(1.0, b["size"] * self.scale / 2)
            cx, cy = self.pointer
            ring = [(cx + r * math.cos(k * math.tau / 48), cy + r * math.sin(k * math.tau / 48)) for k in range(49)]
            for colour, width in (([0.0, 0.0, 0.0, 0.8], 3.0), ([1.0, 1.0, 1.0, 1.0], 1.0)):
                for a, b2 in zip(ring, ring[1:]):
                    marks.append({"line": [list(a), list(b2)], "width": width, "colour": colour})
            src = None
            if self.tool in ("clone", "heal"):
                if self.source is not None:
                    src = self.source
                elif self.offset is not None and self.painting is not None and self.painting.get("start"):
                    s0 = self.painting["start"]
                    src = (self.pointer[0] + self.painting["src"][0] - s0[0], self.pointer[1] + self.painting["src"][1] - s0[1])
            if src is not None:
                x, y = src
                for colour, width in (([0.0, 0.0, 0.0, 0.8], 3.0), ([1.0, 1.0, 1.0, 1.0], 1.0)):
                    marks.append({"line": [[x - 10, y], [x + 10, y]], "width": width, "colour": colour})
                    marks.append({"line": [[x, y - 10], [x, y + 10]], "width": width, "colour": colour})
        try:
            self.e.set_monitor_marks(marks, monitor=self.role)
        except Exception:  # noqa: BLE001
            pass

    def mouse(self, w, ev, pressure=1.0):
        """A mouse (or tablet) event on the picture: True if the paint tools'."""
        Ty = QtCore.QEvent.Type
        t = ev.type()
        if self.sh.monitor_states[self.role].moving:
            return False
        M = QtCore.Qt.KeyboardModifier
        mods = ev.modifiers()
        p = self.to_canvas(w, ev.position())
        if t in (Ty.MouseMove, Ty.TabletMove):
            self.pointer = p
            w.setCursor(QtCore.Qt.CursorShape.CrossCursor)
            if self.painting is not None:
                self.painting["pending"].append([p[0], p[1], pressure])
                self.flush()
            self.draw_marks()
            return True
        if t in (Ty.MouseButtonPress, Ty.TabletPress):
            if hasattr(ev, "button") and ev.button() != QtCore.Qt.MouseButton.LeftButton:
                return False
            alt = bool(mods & M.AltModifier)
            if alt and self.tool in ("clone", "heal"):
                self.source = p
                self.offset = None
                self.draw_marks()
                self.sh.say(TX.tr("Clone source set: paint where it copies to"))
                return True
            if alt and self.tool == "colour":
                self.pick_colour(p)
                return True
            self.begin(p, pressure, whole=bool(mods & M.ShiftModifier) or self.hold, subtract=alt and self.tool == "matte",
                       carry=bool(mods & M.ControlModifier) and self.chosen)
            return True
        if t in (Ty.MouseButtonRelease, Ty.TabletRelease) and self.painting is not None:
            self.painting["pending"].append([p[0], p[1], pressure])
            self.finish()
            return True
        return t in (Ty.MouseButtonRelease, Ty.MouseButtonDblClick, Ty.TabletRelease)

    def begin(self, p, pressure, whole=False, subtract=False, carry=0):
        b = brush(self.e)
        params = {"subtract": subtract}
        if self.tool == "colour":
            params["colour"] = b.get("colour", [1.0, 1.0, 1.0])
        if self.tool in ("clone", "heal"):
            if self.source is not None:
                params["source"] = list(self.source)
            elif self.offset is not None:
                params["offset"] = list(self.offset)
            else:
                self.sh.say(TX.tr("Alt-click where Clone copies from first"))
                return
        bj = {k: b[k] for k in ("size", "hardness", "opacity", "spacing", "pressure")}
        try:
            self.e.begin_stroke(self.item, self.tool, brush=bj, params=params, whole_item=whole, continues=carry or 0)
        except Exception as err:  # noqa: BLE001
            self.sh.say(f"paint: {err}")
            return
        src = self.source
        self.painting = {"pending": [[p[0], p[1], pressure]], "last": 0.0, "start": p, "src": src or p}
        self.flush(force=True)

    def flush(self, force=False):
        if self.painting is None or not self.painting["pending"]:
            return
        now = time.monotonic()
        if not force and now - self.painting["last"] < SEND_EVERY:
            return
        pts, self.painting["pending"] = self.painting["pending"], []
        self.painting["last"] = now
        try:
            self.e.update_stroke(pts)
        except Exception as err:  # noqa: BLE001
            self.sh.say(f"paint: {err}")

    def finish(self):
        self.flush(force=True)
        try:
            r = self.e.commit_stroke()
            if self.tool in ("clone", "heal"):
                self.offset = r.get("offset")
                self.source = None
            self.chosen = r.get("stroke", self.chosen)
        except Exception as err:  # noqa: BLE001
            self.sh.say(f"paint: {err}")
        self.painting = None
        self.draw_marks()
        inspector_follow(self.sh, self.chosen)

    def pick_colour(self, p):
        """The color under canvas point p (the picture as it lands) as the brush's."""
        import struct
        x, y = int(p[0]), int(p[1])
        if not (0 <= x < self.canvas[0] and 0 <= y < self.canvas[1]):
            return
        try:
            raw = self.e.read_pixels(x, y, 1, 1, originals=True)
            r, g, b, a = struct.unpack("<4f", raw[:16])
        except Exception as err:  # noqa: BLE001
            self.sh.say(f"paint: {err}")
            return
        c = [max(0.0, min(1.0, v / a if a > 0 else v)) for v in (r, g, b)]
        set_brush(self.sh, colour=c)
        self.sh.say(TX.tr("Paint color R {red} G {green} B {blue}", red=round(c[0] * 255), green=round(c[1] * 255), blue=round(c[2] * 255)))

    def key(self, ev):
        K = QtCore.Qt.Key
        k = ev.key()
        shift = bool(ev.modifiers() & QtCore.Qt.KeyboardModifier.ShiftModifier)
        if k == K.Key_Escape:
            if self.painting is not None:
                self.e.cancel_stroke()
                self.painting = None
            else:
                self.end()
            return True
        if k in (K.Key_BracketLeft, K.Key_BracketRight, K.Key_BraceLeft, K.Key_BraceRight):
            up = k in (K.Key_BracketRight, K.Key_BraceRight)
            b = brush(self.e)
            if shift:
                set_brush(self.sh, hardness=round(b["hardness"] + (0.1 if up else -0.1), 2))
            else:
                set_brush(self.sh, size=round(b["size"] * (1.2 if up else 1 / 1.2), 1))
            self.draw_marks()
            return True
        return False

    def note(self):
        b = brush(self.e)
        return TX.tr("Brush {size} px · hard {percent}%", size=f"{b['size']:g}", percent=round(b["hardness"] * 100))


def changed(sh):
    """The monitor's header and the Inspector's Paint section shown as they are."""
    for h in sh.widgets.values():
        if h.instance is None:
            continue
        if h.panel["kind"] == "monitor" and h.panel["args"].get("monitor", "record") == "record":
            f = getattr(h.instance, "follow_paint", None)
            if f is not None:
                f()
        if h.panel["kind"] == "inspector":
            ps = getattr(h.instance, "paint_section", None)
            if ps is not None:
                ps.show_brush()


def inspector_choose(sh, item, sids):
    """A paint drawer chose strokes `sids` of item `item` (0, none): the Inspector shows
    the item (the timeline chose it) and its Paint section those strokes."""
    for h in sh.widgets.values():
        if h.panel["kind"] == "inspector" and h.instance is not None:
            h.instance.refresh()
            if sids:
                h.instance.open_section("paint")  # strokes chosen in a drawer: shown in the Inspector
            ps = getattr(h.instance, "paint_section", None)
            if ps is not None:
                ps.chosen = set(sids) if ps.item == item else set()
                ps.group = 0
                ps.refresh()
    m = getattr(sh, "paint_show", None)
    if m is not None and m.item == item and len(sids) == 1:
        m.chosen = sids[0]


def drawers_follow(sh, item, sids):
    """The Inspector's Paint section chose strokes `sids` of `item`: the paint drawers too."""
    for h in sh.widgets.values():
        if h.panel["kind"] == "timeline" and h.instance is not None and hasattr(h.instance, "follow_paint_choice"):
            h.instance.follow_paint_choice(item, sids)


def inspector_follow(sh, choose=0):
    for h in sh.widgets.values():
        if h.panel["kind"] == "inspector" and h.instance is not None:
            ps = getattr(h.instance, "paint_section", None)
            if ps is not None:
                if choose:
                    ps.chosen = {choose}
                ps.refresh()


def show(sh, item):
    """The paint tools on the record monitor for `item` (0: put away)."""
    cur = getattr(sh, "paint_show", None)
    if cur is not None and cur.item == item:
        cur.refresh()
        return cur
    if cur is not None:
        cur.end()
    if not item:
        return None
    ms = getattr(sh, "mask_show", None)
    if ms is not None:
        ms.end()
    try:
        sh.paint_show = Showing(sh, item)
    except Exception as err:  # noqa: BLE001
        sh.say(f"paint: {err}")
        sh.paint_show = None
    from . import transforming as T
    pic = T.picture(sh)
    if pic is not None:
        pic.setMouseTracking(True)
    changed(sh)
    return sh.paint_show


def current(ctx):
    m = getattr(ctx.shell, "paint_show", None)
    if m is None:
        raise RuntimeError(TX.tr("Paint on the monitor first (Picture ▸ Paint)"))
    return m


def _item(ctx):
    from . import correction as C
    pl = C.place(ctx.shell)
    if pl is None:
        raise RuntimeError(TX.tr("Nothing to paint: park the record monitor on a picture in the sequence"))
    return pl["item"]


@action("paint.window", "Paint on the monitor")
def paint_on_monitor(ctx):
    """The paint tools on the record monitor, for the picture under its playhead (or the
    one chosen in the timeline). Drag to paint; Esc puts them away."""
    show(ctx.shell, _item(ctx))


def _tool_action(key, title):
    def run(ctx):
        m = getattr(ctx.shell, "paint_show", None) or show(ctx.shell, _item(ctx))
        if m is not None:
            m.set_tool(key)
    run.__doc__ = {"colour": TX.tr_later("Paint a color (Alt-click the picture to pick it)."),
                   "clone": TX.tr_later("Paint a copy of another part of the picture: Alt-click where it copies from first."),
                   "blur": TX.tr_later("Blur the picture under the brush."),
                   "smear": TX.tr_later("Pull the picture along the stroke."),
                   "heal": TX.tr_later("Clone that takes on the color and light round where it lands: for spots and small things."),
                   "matte": TX.tr_later("Paint the item's matte: white keeps, Alt paints black and takes away."),
                   "erase": TX.tr_later("Take earlier strokes' effect away under the brush.")}[key]
    action(f"paint.tool_{key}", lambda: TX.tr("Paint tool: {tool}", tool=TX.tr(title)))(run)


for _k, _t in TOOLS:
    _tool_action(_k, _t)


@action("paint.hold", "Paint on the whole item")
def hold(ctx, on=None):
    """Strokes painted from now last the whole item (as Shift while painting), or only
    the frame they are painted on."""
    m = current(ctx)
    m.hold = (not m.hold) if on is None else bool(on)
    changed(ctx.shell)


@action("paint.extend_here", "Extend the stroke to here")
def extend_here(ctx):
    """The chosen stroke made to reach the frame the record monitor shows (either way):
    a fix painted on one frame carried over the frames it needs."""
    m = getattr(ctx.shell, "paint_show", None)
    item = m.item if m is not None else _item(ctx)
    from . import correction as C  # noqa: F401
    ids = chosen_strokes(ctx.shell)
    if not ids:
        raise RuntimeError(TX.tr("Choose a stroke in the Inspector's Paint section first"))
    ctx.engine.set_stroke(item, ids[0], label=TX.tr("Extend the strokes to here"), also=[(item, sid, {"extend_to": "playhead"}) for sid in ids[1:]], extend_to="playhead")
    inspector_follow(ctx.shell)


def chosen_strokes(sh):
    for h in sh.widgets.values():
        if h.panel["kind"] == "inspector" and h.instance is not None:
            ps = getattr(h.instance, "paint_section", None)
            if ps is not None:
                return sorted(ps.chosen)
    m = getattr(sh, "paint_show", None)
    return [m.chosen] if m is not None and m.chosen else []


@action("paint.done", "Put the paint tools away")
def done(ctx):
    """The paint tools off the record monitor (a stroke being painted dropped)."""
    m = getattr(ctx.shell, "paint_show", None)
    if m is not None:
        m.end()


@action("paint.bigger", "Bigger brush")
def bigger(ctx):
    """The brush a fifth bigger."""
    set_brush(ctx.shell, size=brush(ctx.engine)["size"] * 1.2)


@action("paint.smaller", "Smaller brush")
def smaller(ctx):
    """The brush a fifth smaller."""
    set_brush(ctx.shell, size=brush(ctx.engine)["size"] / 1.2)
