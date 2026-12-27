"""Keying in the shell (docs/compositing-audio-spec.md, step 7): the Keyer panel's commands (kinds/keyer.py) and its eyedropper on the record
monitor. A key is a source of the item's mask stack (the Inspector shows it with Open in
the Keyer); the Keyer works on the item the Color panel would correct: the one chosen in
the timeline, else the top picture under the record monitor's playhead.

Adding a chroma key brings a despill (the engine adds it) and picks the screen's color by
itself: the strongest green or blue of eight boxes round the picture's edges. The
eyedropper (Pick): click, or drag a box, on the record monitor; it reads the item's
picture before the key (PickKeyColour), so picking again after keying still sees the
screen. Esc, or Pick again, stops it. Garbage matte and Holdout add a rectangle kept to
inside it before the key, or an ellipse kept whatever the key says after it, and show the
mask tools to place them."""

from PySide6 import QtCore

from editbrain import text as TX

from . import correction as C
from .actions import action

PANEL = "keyer"
KEYERS = [("chroma", TX.tr_later("Chroma")), ("luma", TX.tr_later("Luma")), ("difference", TX.tr_later("Difference"))]
VIEWS = [("composite", TX.tr_later("Picture")), ("matte", TX.tr_later("Matte")), ("matte_overlay", TX.tr_later("Over"))]
TITLES = {"chroma": TX.tr_later("Chroma key"), "luma": TX.tr_later("Luma key"), "difference": TX.tr_later("Difference key")}


def place(sh):
    """The item the Keyer works on: {"item", "track", "name", ...} or None."""
    return C.place(sh)


def the_key(e, item, prefer=0):
    """Item `item`'s key the Keyer shows: `prefer` if it is a key, else its first (None
    without one); and the stack's sources."""
    try:
        sources = e.matte(item).get("sources") or []
    except Exception:  # noqa: BLE001  (a sound item, a title: no stack)
        return None, []
    keys = [s for s in sources if s["kind"] == "key"]
    return next((s for s in keys if s["id"] == prefer), keys[0] if keys else None), sources


def panel(sh):
    h = sh.widgets.get(PANEL)
    return h.instance if h is not None else None


def show_panel(ctx):
    """The Keyer tab, beside the Bins panel (opened there if the layout has none)."""
    sh = ctx.shell
    if PANEL not in sh.widgets:
        sh.open_panel({"id": PANEL, "kind": PANEL, "title": TX.tr_later("Keyer")}, next_to="bins" if "bins" in sh.widgets else None)
    h = sh.widgets.get(PANEL)
    if h is not None:
        sh.bring_forward(h)
    return h.instance if h is not None else None


def follow(sh):
    """The Keyer and the Inspector's stack shown as they are now."""
    p = panel(sh)
    if p is not None:
        p.follow_timer.start()
    from . import masking as MS
    MS.inspector_follow(sh)


def _item(ctx):
    pl = place(ctx.shell)
    if pl is None:
        raise RuntimeError(TX.tr("Nothing to key: park the record monitor on a picture in the sequence"))
    return pl["item"]


def _shown_key(ctx):
    item = _item(ctx)
    p = panel(ctx.shell)
    k, _ = the_key(ctx.engine, item, p.source if p is not None else 0)
    if k is None:
        raise RuntimeError(TX.tr("This item has no key: add one in the Keyer"))
    return item, k


# The eyedropper.

class Picking:
    """The eyedropper on the record monitor: a click (5 by 5 of the picture) or a box
    dragged sets the shown chroma key's color."""

    role = "record"

    def __init__(self, sh, item, source):
        self.sh, self.e = sh, sh.engine
        self.item, self.source = item, source
        self.start = None
        self.canvas = tuple(self.e.compositing(item)["canvas"])

    def to_canvas(self, w, pos):
        cw, ch = self.canvas
        dpr = w.devicePixelRatioF()
        W, H = w.width() * dpr, w.height() * dpr
        s = min(W / cw, H / ch)
        x, y = (W - cw * s) / 2, (H - ch * s) / 2
        return ((pos.x() * dpr - x) / s, (pos.y() * dpr - y) / s), dpr / s

    def box(self, a, b):
        x0, y0, x1, y1 = min(a[0], b[0]), min(a[1], b[1]), max(a[0], b[0]), max(a[1], b[1])
        white, black = [1.0, 1.0, 1.0, 1.0], [0.0, 0.0, 0.0, 0.9]
        marks = []
        for colour, width in ((black, 3.0), (white, 1.0)):
            for p, q in (((x0, y0), (x1, y0)), ((x1, y0), (x1, y1)), ((x1, y1), (x0, y1)), ((x0, y1), (x0, y0))):
                marks.append({"line": [list(p), list(q)], "width": width, "colour": colour})
        self.e.set_monitor_marks(marks, monitor=self.role)

    def mouse(self, w, ev):
        Ty = QtCore.QEvent.Type
        t = ev.type()
        p, k = self.to_canvas(w, ev.position())
        if t == Ty.MouseMove and self.start is None:
            w.setCursor(QtCore.Qt.CursorShape.CrossCursor)
            return True
        if t == Ty.MouseButtonPress and ev.button() == QtCore.Qt.MouseButton.LeftButton:
            self.start = p
            return True
        if t == Ty.MouseMove and self.start is not None:
            self.box(self.start, p)
            return True
        if t == Ty.MouseButtonRelease and self.start is not None:
            a, self.start = self.start, None
            moved = abs(p[0] - a[0]) > 3 * k or abs(p[1] - a[1]) > 3 * k
            try:
                r = self.e.pick_key_colour(self.item, *(a + p if moved else a), source=self.source)
                c = [round(v * 255) for v in r["colour"]]
                self.sh.say(TX.tr("Key color R {red} G {green} B {blue}", red=c[0], green=c[1], blue=c[2]))
            except Exception as err:  # noqa: BLE001  (refused: said)
                self.sh.say(f"keyer: {err}")
            self.end()
            follow(self.sh)
            return True
        return t in (Ty.MouseButtonRelease, Ty.MouseButtonDblClick)

    def key(self, ev):
        if ev.key() == QtCore.Qt.Key.Key_Escape:
            self.end()
            return True
        return False

    def end(self):
        try:
            self.e.set_monitor_marks([], monitor=self.role)
        except Exception:  # noqa: BLE001
            pass
        if getattr(self.sh, "key_pick", None) is self:
            self.sh.key_pick = None
        changed(self.sh)


def changed(sh):
    """The monitor's header and the Keyer show whether the eyedropper is on."""
    for h in sh.widgets.values():
        if h.instance is None:
            continue
        if h.panel["kind"] == "monitor" and h.panel["args"].get("monitor", "record") == "record":
            f = getattr(h.instance, "follow_mask", None)
            if f is not None:
                f()
        if h.panel["kind"] == PANEL:
            h.instance.show_picking()


# The commands.

@action("keyer.window", "Keyer tab")
def keyer_window(ctx):
    """Show the Keyer tab beside the bins, keying the picture under the record monitor's
    playhead (or the one chosen in the timeline)."""
    p = show_panel(ctx)
    if p is not None:
        p.refresh()


def _add(kind):
    def run(ctx):
        sh, e = ctx.shell, ctx.engine
        item = _item(ctx)
        got = e.add_key(item, kind)
        sid = got["source"]
        if got["note"]:
            sh.say(f"keyer: {got['note']}")
        p = show_panel(ctx)
        if p is not None:
            p.source = sid
            p.refresh()
        follow(sh)
        return sid
    title, run.__doc__ = {
        "chroma": (TX.tr_later("Add a chroma key"), TX.tr_later(
            "Add a chroma key to the item (a green or blue screen): its color picked from the picture's edges by itself, and a despill with it.")),
        "luma": (TX.tr_later("Add a luma key"), TX.tr_later("Add a luma key to the item: it keeps a band of brightness.")),
        "difference": (TX.tr_later("Add a difference key"), TX.tr_later(
            "Add a difference key to the item: it keeps what differs from a clean plate (Use this frame takes one).")),
    }[kind]
    action(f"keyer.add_{kind}", title)(run)


for _k, _t in KEYERS:
    _add(_k)


def _keyer(kind):
    def run(ctx):
        item, k = _shown_key(ctx)
        ctx.engine.set_matte_source(item, k["id"], keyer=kind, label=TX.tr(TITLES[kind]))
        follow(ctx.shell)
    title, run.__doc__ = {
        "chroma": (TX.tr_later("Keyer: chroma"), TX.tr_later("The Keyer's key made a chroma key, its other settings kept.")),
        "luma": (TX.tr_later("Keyer: luma"), TX.tr_later("The Keyer's key made a luma key, its other settings kept.")),
        "difference": (TX.tr_later("Keyer: difference"), TX.tr_later("The Keyer's key made a difference key, its other settings kept.")),
    }[kind]
    action(f"keyer.keyer_{kind}", title)(run)


for _k, _t in KEYERS:
    _keyer(_k)


@action("keyer.pick", "Pick the key color")
def pick(ctx):
    """The eyedropper on the record monitor: click a point, or drag a box over the
    screen; its average (before the key) becomes the key color. Again, or Esc, stops it."""
    sh = ctx.shell
    cur = getattr(sh, "key_pick", None)
    if cur is not None:
        cur.end()
        return
    item, k = _shown_key(ctx)
    if k.get("keyer") != "chroma":
        raise RuntimeError(TX.tr("Only a chroma key has a color to pick"))
    from . import transforming as T
    sh.key_pick = Picking(sh, item, k["id"])
    changed(sh)
    pic = T.picture(sh)
    if pic is not None:
        pic.setMouseTracking(True)
    sh.say(TX.tr("Click the screen on the record monitor, or drag a box over it; Esc stops"))


@action("keyer.use_this_frame", "Use this frame as the clean plate")
def use_this_frame(ctx):
    """The difference key's clean plate: the item's picture as the record monitor shows
    it now (before the key), kept in its library. Take it again if its correction changes."""
    item, k = _shown_key(ctx)
    r = ctx.engine.set_reference_frame(item, k["id"])
    ctx.shell.say(TX.tr("Clean plate: frame {frame}", frame=r.get('frame')))
    follow(ctx.shell)


@action("keyer.toggle", "Key on or off")
def toggle(ctx, on=None):
    """The Keyer's key on, or off (it takes no part: its opacity 0)."""
    item, k = _shown_key(ctx)
    now = k.get("opacity", 1.0) > 0
    on = (not now) if on is None else bool(on)
    ctx.engine.set_matte_source(item, k["id"], opacity=1.0 if on else 0.0, label=TX.tr("Key on") if on else TX.tr("Key off"))
    follow(ctx.shell)


@action("keyer.despill", "Despill on or off")
def despill(ctx, on=None):
    """The item's despill (the screen's color taken out of its edges and its spill), on
    or off: one is added for the key's color if it has none."""
    item, k = _shown_key(ctx)
    ctx.engine.set_despill(item, on=None if on is None else bool(on), source=k["id"])
    follow(ctx.shell)


def set_despill(ctx, label, **fields):
    """The item's despill's settings changed (amount, method)."""
    ctx.engine.set_despill(_item(ctx), label=label, **fields)


def _around(which):
    def run(ctx):
        from . import masking as MS
        e = ctx.engine
        item, k = _shown_key(ctx)
        sources = e.matte(item)["sources"]
        at = next(i for i, s in enumerate(sources) if s["id"] == k["id"])
        if which == "garbage":
            sid = e.add_matte_source(item, kind="rectangle", centre=[0.5, 0.5], size=[0.7, 0.9], feather=20, combine="intersect", at=at, label=TX.tr("Add a garbage matte"))
        else:
            sid = e.add_matte_source(item, kind="ellipse", centre=[0.5, 0.5], size=[0.3, 0.4], feather=20, combine="union", at=at + 1, label=TX.tr("Add a holdout"))
        follow(ctx.shell)
        MS.show(ctx.shell, item, sid)
        ctx.shell.say(TX.tr("Place it on the record monitor with the mask tools"))
        return sid
    run.__doc__ = {"garbage": TX.tr_later("Add a garbage matte before the key: a rectangle the key is kept inside (lights and stands outside it go). The mask tools show to place it."),
                   "holdout": TX.tr_later("Add a holdout after the key: an ellipse kept whatever the key says. The mask tools show to place it.")}[which]
    action(f"keyer.add_{which}", TX.tr_later("Add a garbage matte") if which == "garbage" else TX.tr_later("Add a holdout"))(run)


for _w in ("garbage", "holdout"):
    _around(_w)


def _view(key, title):
    def run(ctx):
        item = _item(ctx)
        ctx.engine.set_matte_view(item if key != "composite" else 0, key, monitor="record")
        p = panel(ctx.shell)
        if p is not None:
            p.view = key
            p.show_view()
    run.__doc__ = {"composite": TX.tr_later("The record monitor shows the picture as it lands."),
                   "matte": TX.tr_later("The record monitor shows the keyed item's matte in black and white, what it keeps white. On the monitor only."),
                   "matte_overlay": TX.tr_later("The record monitor shows the keyed item with what its matte takes away tinted red. On the monitor only.")}[key]
    action(f"keyer.view_{key}", lambda: TX.tr("Keyer view: {view}", view=TX.tr(title)))(run)


for _k, _t in VIEWS:
    _view(_k, _t)
