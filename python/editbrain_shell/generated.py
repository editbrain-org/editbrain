"""Generated media: color clips, one color or a gradient, made in the Color box (Bin ▸
New ▸ Color…, or a bin's right-click) and changed in it again (double-click the clip or
an item cut in from it) or in the Title tab while one is chosen; and bars and tone, a
countdown leader and silence (Bin ▸ New, or Bin ▸ New, cut in to put one at the record
playhead too), each made by the engine with no media file (AddGenerated).

The box: Solid, Linear or Radial; a live picture of it at the sequence's shape; the
stops bar under it (click it to add a stop, drag one along to move it or off the bar to
take it away, double-click one for its color); a linear one's angle, a radial one's
center and reach; quick colors (Black, White, Gray, Slate). Make puts the clip in the
bin; Make + Cut In also cuts it in at the record monitor's playhead for 5 seconds on the
track the source's V1 is patched to. A color clip is a title with a "fill" that the
engine draws at the sequence's size wherever it is cut in (AddTitle, SetTitle)."""

import math

from PySide6 import QtCore, QtGui, QtWidgets

from editbrain import text as TX

from .actions import action

QUICK = [(TX.tr_later("Black"), "#000000"), (TX.tr_later("White"), "#ffffff"), (TX.tr_later("Gray"), "#808080"), (TX.tr_later("Slate"), "#708090")]
KINDS = [("solid", TX.tr_later("Solid")), ("linear", TX.tr_later("Linear")), ("radial", TX.tr_later("Radial"))]
STOP_W = 9  # a stop's handle, pixels
OFF_BAR = 24  # dragged this far below the bar, a stop is taken away


def default_fill(colour="#000000"):
    return {"kind": "solid", "stops": [{"colour": colour, "at": 0.0}], "angle": 0.0, "centre": [0.5, 0.5], "radius": 1.0}


def whole(fill):
    """A fill with every field (as the engine fills in its defaults)."""
    return {**default_fill(), **(fill or {})}


def colour_at(fill, t):
    """The color along a fill at t (0 to 1), as the engine mixes it."""
    stops = fill["stops"]
    if t <= stops[0]["at"] or len(stops) == 1:
        return QtGui.QColor(stops[0]["colour"])
    for a, b in zip(stops, stops[1:]):
        if t < b["at"]:
            k = (t - a["at"]) / (b["at"] - a["at"]) if b["at"] > a["at"] else 1.0
            ca, cb = QtGui.QColor(a["colour"]), QtGui.QColor(b["colour"])
            return QtGui.QColor.fromRgbF(*(x + (y - x) * k for x, y in zip(ca.getRgbF()[:3], cb.getRgbF()[:3])))
    return QtGui.QColor(stops[-1]["colour"])


def brush(fill, rect):
    """A brush painting `fill` over `rect` as the engine draws it over a frame."""
    stops = fill["stops"]
    if fill["kind"] == "solid":
        return QtGui.QBrush(QtGui.QColor(stops[0]["colour"]))
    w, h = rect.width(), rect.height()
    if fill["kind"] == "linear":
        a = math.radians(fill.get("angle", 0.0))
        cos, sin = math.cos(a), math.sin(a)
        half = (w * abs(cos) + h * abs(sin)) / 2
        c = rect.center()
        g = QtGui.QLinearGradient(c - QtCore.QPointF(half * cos, half * sin), c + QtCore.QPointF(half * cos, half * sin))
    else:
        cx, cy = fill.get("centre", [0.5, 0.5])
        g = QtGui.QRadialGradient(QtCore.QPointF(rect.left() + cx * w, rect.top() + cy * h), fill.get("radius", 1.0) * math.hypot(w, h) / 2)
    for s in stops:
        g.setColorAt(s["at"], QtGui.QColor(s["colour"]))
    return QtGui.QBrush(g)


class Preview(QtWidgets.QWidget):
    """The fill as it will look, at the frame's shape."""

    def __init__(self, editor):
        super().__init__()
        self.editor = editor
        self.setMinimumSize(240, 135)

    def frame(self):
        aw, ah = self.editor.aspect
        w, h = self.width(), self.height()
        s = min(w / aw, h / ah)
        return QtCore.QRectF((w - aw * s) / 2, (h - ah * s) / 2, aw * s, ah * s)

    def paintEvent(self, _):
        p = QtGui.QPainter(self)
        r = self.frame()
        p.fillRect(r, brush(self.editor.fill, r))
        p.setPen(QtGui.QColor("#555"))
        p.drawRect(r.adjusted(0, 0, -1, -1))


class StopsBar(QtWidgets.QWidget):
    """The gradient from 0 to 1 with a handle under it for each stop: click the bar to
    add one, drag one along (off the bar below to take it away, two at least left),
    double-click one for its color."""

    def __init__(self, editor):
        super().__init__()
        self.editor = editor
        self.held = None  # (index, x at the press, at at the press)
        self.setFixedHeight(34)
        self.setMinimumWidth(240)
        self.setToolTip(TX.tr("Click the bar to add a stop; drag one to move it, or down off the bar to take it away; double-click one for its color"))

    def bar(self):
        return QtCore.QRectF(STOP_W, 2, self.width() - 2 * STOP_W, 16)

    def x_of(self, at):
        b = self.bar()
        return b.left() + at * b.width()

    def stop_at(self, pos):
        f = self.editor.fill
        for i, s in enumerate(f["stops"]):
            if abs(pos.x() - self.x_of(s["at"])) <= STOP_W and pos.y() >= self.bar().bottom() - 2:
                return i
        return None

    def paintEvent(self, _):
        p = QtGui.QPainter(self)
        f = self.editor.fill
        b = self.bar()
        if f["kind"] == "solid":
            p.fillRect(b, QtGui.QColor(f["stops"][0]["colour"]))
        else:
            g = QtGui.QLinearGradient(b.topLeft(), b.topRight())
            for s in f["stops"]:
                g.setColorAt(s["at"], QtGui.QColor(s["colour"]))
            p.fillRect(b, g)
        p.setPen(QtGui.QColor("#555"))
        p.drawRect(b.adjusted(0, 0, -1, -1))
        stops = f["stops"][:1] if f["kind"] == "solid" else f["stops"]
        for i, s in enumerate(stops):
            x = self.x_of(s["at"]) if f["kind"] != "solid" else b.center().x()
            y = b.bottom() + 1
            poly = QtGui.QPolygonF([QtCore.QPointF(x, y), QtCore.QPointF(x + STOP_W / 2, y + 6), QtCore.QPointF(x + STOP_W / 2, y + 14),
                                    QtCore.QPointF(x - STOP_W / 2, y + 14), QtCore.QPointF(x - STOP_W / 2, y + 6)])
            p.setBrush(QtGui.QColor(s["colour"]))
            p.setPen(QtGui.QPen(QtGui.QColor("#ffffff" if self.held and self.held[0] == i else "#888"), 1.5))
            p.drawPolygon(poly)

    def mousePressEvent(self, e):
        f = self.editor.fill
        if e.button() != QtCore.Qt.MouseButton.LeftButton:
            return
        if f["kind"] == "solid":
            return
        i = self.stop_at(e.position())
        if i is None and self.bar().adjusted(0, 0, 0, 4).contains(e.position()):
            b = self.bar()
            at = min(1.0, max(0.0, (e.position().x() - b.left()) / b.width()))
            stops = f["stops"] + [{"colour": colour_at(f, at).name(), "at": round(at, 4)}]
            stops.sort(key=lambda s: s["at"])
            self.editor.set({"stops": stops})
            return
        if i is not None:
            self.held = (i, e.position().x(), f["stops"][i]["at"])
            self.editor.started.emit()

    def mouseMoveEvent(self, e):
        if self.held is None:
            return
        i, x0, at0 = self.held
        f = self.editor.fill
        stops = [dict(s) for s in f["stops"]]
        at = min(1.0, max(0.0, at0 + (e.position().x() - x0) / self.bar().width()))
        stops[i]["at"] = round(at, 4)
        order = sorted(range(len(stops)), key=lambda k: stops[k]["at"])
        self.held = (order.index(i), x0, at0)  # it may have passed another
        self.editor.fill = {**f, "stops": [stops[k] for k in order]}
        self.editor.moved.emit(self.editor.fill)
        self.editor.refresh()

    def mouseReleaseEvent(self, e):
        if self.held is None:
            return
        i = self.held[0]
        self.held = None
        f = self.editor.fill
        if e.position().y() > self.height() + OFF_BAR - 10 and len(f["stops"]) > 2:
            f = {**f, "stops": [s for k, s in enumerate(f["stops"]) if k != i]}
            self.editor.fill = f
        self.editor.finished.emit(self.editor.fill)
        self.editor.refresh()

    def mouseDoubleClickEvent(self, e):
        f = self.editor.fill
        i = 0 if f["kind"] == "solid" else self.stop_at(e.position())
        if i is None:
            return
        self.held = None
        c = QtWidgets.QColorDialog.getColor(QtGui.QColor(f["stops"][i]["colour"]), self, TX.tr("Stop color"))
        if c.isValid():
            stops = [dict(s) for s in f["stops"]]
            stops[i]["colour"] = c.name()
            self.editor.set({"stops": stops})


class ColourEditor(QtWidgets.QWidget):
    """A fill's controls. `started` when a drag takes hold, `moved` with the fill as it
    goes, `finished` with it once a change is made (a drag let go, a click, a value
    typed: each once)."""

    started = QtCore.Signal()
    moved = QtCore.Signal(dict)
    finished = QtCore.Signal(dict)

    def __init__(self, fill=None, aspect=(16, 9), parent=None):
        super().__init__(parent)
        self.fill = whole(fill)
        self.aspect = aspect
        self.filling = False
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        row = QtWidgets.QHBoxLayout()
        self.kinds = {}
        group = QtWidgets.QButtonGroup(self)
        for value, label in KINDS:
            b = QtWidgets.QToolButton()
            b.setText(TX.tr(label))
            b.setCheckable(True)
            b.setFocusPolicy(QtCore.Qt.FocusPolicy.NoFocus)
            b.clicked.connect(lambda _=False, v=value: self.set_kind(v))
            group.addButton(b)
            self.kinds[value] = b
            row.addWidget(b)
        row.addStretch(1)
        lay.addLayout(row)
        self.preview = Preview(self)
        lay.addWidget(self.preview, 1)
        self.stops = StopsBar(self)
        lay.addWidget(self.stops)
        form = QtWidgets.QFormLayout()
        self.angle = self.number(-360, 360, 15, 0, "°", "angle", tip=TX.tr("0 left to right, 90 top to bottom"))
        form.addRow(TX.tr("Angle"), self.angle)
        self.cx = self.number(-1000, 1000, 5, 0, " %", "cx", scale=100)
        self.cy = self.number(-1000, 1000, 5, 0, " %", "cy", scale=100)
        centre = QtWidgets.QHBoxLayout()
        centre.addWidget(self.cx)
        centre.addWidget(self.cy)
        form.addRow(TX.tr("Center"), centre)
        self.reach = self.number(1, 10000, 5, 0, " %", "radius", scale=100, tip=TX.tr("How far it reaches: 100% is half the frame's diagonal"))
        form.addRow(TX.tr("Reach"), self.reach)
        self.rows = {"angle": self.angle, "centre": centre, "reach": self.reach}
        self.form = form
        lay.addLayout(form)
        quick = QtWidgets.QHBoxLayout()
        quick.addWidget(QtWidgets.QLabel(TX.tr("Quick")))
        for name, hexa in QUICK:
            b = QtWidgets.QPushButton(TX.tr(name))
            pix = QtGui.QPixmap(12, 12)
            pix.fill(QtGui.QColor(hexa))
            b.setIcon(QtGui.QIcon(pix))
            b.setFocusPolicy(QtCore.Qt.FocusPolicy.NoFocus)
            b.setToolTip(TX.tr("One color: {name} ({hex})", name=TX.tr(name).lower(), hex=hexa))
            b.clicked.connect(lambda _=False, h=hexa: self.set(default_fill(h)))
            quick.addWidget(b)
        quick.addStretch(1)
        lay.addLayout(quick)
        self.refresh()

    def number(self, lo, hi, step, decimals, suffix, key, scale=1, tip=""):
        s = QtWidgets.QDoubleSpinBox()
        s.setRange(lo, hi)
        s.setSingleStep(step)
        s.setDecimals(decimals)
        s.setSuffix(suffix)
        s.setKeyboardTracking(False)
        if tip:
            s.setToolTip(tip)
        s.valueChanged.connect(lambda v: None if self.filling else self.typed(key, v / scale))
        return s

    def typed(self, key, v):
        if key == "cx":
            self.set({"centre": [v, self.fill["centre"][1]]})
        elif key == "cy":
            self.set({"centre": [self.fill["centre"][0], v]})
        else:
            self.set({key: v})

    def set_kind(self, kind):
        stops = self.fill["stops"]
        if kind != "solid" and len(stops) < 2:  # a gradient from the color to white (black from white)
            other = "#000000" if QtGui.QColor(stops[0]["colour"]).lightnessF() > 0.5 else "#ffffff"
            stops = [{"colour": stops[0]["colour"], "at": 0.0}, {"colour": other, "at": 1.0}]
        elif kind == "solid":
            stops = [{"colour": stops[0]["colour"], "at": 0.0}]
        self.set({"kind": kind, "stops": stops})

    def set(self, changes):
        """Change the fill: `started`, `moved` and `finished` at once."""
        self.fill = whole({**self.fill, **changes})
        self.refresh()
        self.started.emit()
        self.moved.emit(self.fill)
        self.finished.emit(self.fill)

    def show_fill(self, fill, aspect=None):
        """Show `fill` (as changed elsewhere), saying nothing."""
        self.fill = whole(fill)
        if aspect:
            self.aspect = aspect
        self.refresh()

    def refresh(self):
        self.filling = True
        try:
            k = self.fill["kind"]
            for v, b in self.kinds.items():
                b.setChecked(v == k)
            self.angle.setValue(self.fill["angle"])
            self.cx.setValue(self.fill["centre"][0] * 100)
            self.cy.setValue(self.fill["centre"][1] * 100)
            self.reach.setValue(self.fill["radius"] * 100)
            for name, w in (("angle", self.angle), ("reach", self.reach)):
                self.form.setRowVisible(w, (k == "linear") if name == "angle" else (k == "radial"))
            self.form.setRowVisible(self.rows["centre"], k == "radial")
        finally:
            self.filling = False
        self.preview.update()
        self.stops.update()


def sequence_aspect(ctx):
    return sequence_aspect_of(ctx.shell, ctx.engine)


def sequence_aspect_of(sh, e):
    """The record monitor's sequence's frame shape, (16, 9) without one."""
    seq = sh.monitor_states["record"].sequence
    if seq:
        try:
            w, h = e.sequence_format(seq)["size"]
            return (w, h)
        except Exception:  # noqa: BLE001  (no size set, or gone)
            pass
    return (16, 9)


def chosen_colour(sh):
    """(target, fill, name) of the one color item chosen in the timeline, else the one
    color clip chosen in the bin used last; or None."""
    for h in sh.widgets.values():
        inst = getattr(h, "instance", None)
        if h.panel["kind"] == "timeline" and inst is not None and len(inst.selected) == 1:
            it = next((it for t in inst.tracks for it in t["items"] if it["id"] in inst.selected), None)
            spec = ((it or {}).get("props") or {}).get("editbrain.title") or {}
            if "fill" in spec:
                return it["id"], whole(spec["fill"]), inst.name_of(it)
    from . import titles as TI
    host = TI._bin_host(sh)
    inst = getattr(host, "instance", None) if host is not None else None
    if inst is not None and hasattr(inst, "by_id"):
        ids = inst.chosen()
        if len(ids) == 1:
            r = inst.by_id.get(ids[0]) or {}
            spec = (r.get("props") or {}).get("editbrain.title") or {}
            if "fill" in spec:
                return ids[0], whole(spec["fill"]), r.get("name", "color")
    return None


class ColourDialog(QtWidgets.QDialog):
    """The Color box: a new color clip (with its name, Make and Make + Cut In), or one
    changed (`target`, a clip or an item: tried on its monitor as it goes, OK keeping it
    as one undo step)."""

    def __init__(self, ctx, fill=None, name="", target=0, parent=None):
        super().__init__(parent or QtWidgets.QApplication.activeWindow())
        self.ctx, self.target, self.cut_in = ctx, target, False
        self.setWindowTitle(TX.tr("Color") if not target else TX.tr("Color of {name}", name=name))
        lay = QtWidgets.QVBoxLayout(self)
        self.editor = ColourEditor(fill, sequence_aspect(ctx))
        lay.addWidget(self.editor, 1)
        self.name = QtWidgets.QLineEdit(name)
        if not target:
            row = QtWidgets.QFormLayout()
            row.addRow(TX.tr("Name"), self.name)
            lay.addLayout(row)
        buttons = QtWidgets.QDialogButtonBox()
        buttons.addButton(QtWidgets.QDialogButtonBox.StandardButton.Cancel)
        if target:
            buttons.addButton(QtWidgets.QDialogButtonBox.StandardButton.Ok)
        else:
            buttons.addButton(TX.tr("Make"), QtWidgets.QDialogButtonBox.ButtonRole.AcceptRole)
            cut = buttons.addButton(TX.tr("Make + Cut In"), QtWidgets.QDialogButtonBox.ButtonRole.AcceptRole)
            cut.setToolTip(TX.tr("Also cut it in at the record monitor's playhead, 5 seconds, on the track the source's V1 is patched to"))
            cut.clicked.connect(lambda: setattr(self, "cut_in", True))
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        lay.addWidget(buttons)
        self.open_ = False
        if target:
            self.editor.moved.connect(self.tried)
            self.editor.finished.connect(self.tried)

    def tried(self, fill):
        e = self.ctx.engine
        try:
            if not self.open_:
                e.begin(TX.tr("Color"), preview=True)
                self.open_ = True
            e.set_title(self.target, {"fill": fill})
        except Exception as ex:  # noqa: BLE001
            self.ctx.shell.say(f"color: {ex}")

    def done(self, r):
        if self.open_:
            self.open_ = False
            try:
                self.ctx.engine.commit() if r else self.ctx.engine.abort()
            except Exception as ex:  # noqa: BLE001
                self.ctx.shell.say(f"color: {ex}")
        super().done(r)


def patched(ctx):
    """Where the source's tracks are patched in the record monitor's sequence, as its
    timeline has them ({"V1": track id, ...}); none where no timeline shows it."""
    sh, rec = ctx.shell, ctx.monitor("record")
    tl = next((h.instance for h in sh.widgets.values() if h.panel["kind"] == "timeline" and getattr(h, "instance", None) is not None), None)
    return dict(tl.patch or {}) if tl is not None and rec.sequence and tl.sequence == rec.sequence else {}


def make(ctx, fill, name=None, cut_in=False):
    """A color clip in the bin asked from, else the bin used last (cut in at the record
    playhead with `cut_in`), as one undo step: the engine's NewGenerated. Its id, or the
    item's when cut in."""
    host = target_bin(ctx, TX.tr("open a bin to make the color clip in"))
    made = ctx.engine.new_generated("color", fill=whole(fill), name=name or "", bin=host.instance.bin, cut_in=bool(cut_in), patch=patched(ctx))
    return made["items"][0] if made["items"] else made["clip"]


@action("media.new_colour", "New color…")
def new_colour(ctx, fill=None, name=None, cut_in=False):
    """A color clip: one color or a gradient, drawn by the engine at the sequence's size
    wherever it is cut in. With no `fill` ({"kind": "solid"|"linear"|"radial", "stops":
    [{"colour": "#rrggbb", "at": 0 to 1}], "angle", "centre", "radius"}), the Color box
    asks: Make puts it in the focused bin (else the bin used last); Make + Cut In
    (`cut_in`) also cuts it in at
    the record monitor's playhead for 5 seconds on the track the source's V1 is patched
    to. One undo step. Returns the clip's id (the item's when cut in)."""
    if fill is None:
        d = ColourDialog(ctx, name=name or "")
        if not d.exec():
            return None
        fill, name, cut_in = d.editor.fill, d.name.text().strip() or None, d.cut_in
    made = make(ctx, fill, name, bool(cut_in))
    ctx.shell.say(TX.tr("color clip cut in") if cut_in else TX.tr("color clip made"))
    return made


KINDS_MADE = [  # (kind, action, menu text)
    ("bars", "media.new_bars", TX.tr_later("Bars and tone")),
    ("leader", "media.new_leader", TX.tr_later("Countdown leader")),
    ("silence", "media.new_silence", TX.tr_later("Silence")),
    ("adjustment", "media.new_adjustment", TX.tr_later("Adjustment layer")),
]
ABOUT = {  # kind: its command's help
    "bars": TX.tr_later("A new bars and tone clip in the focused bin (else the bin used last): SMPTE color bars at 75% with 1 kHz tone at "
                        "-20 dBFS on a stereo pair, 60 seconds. Made by the engine, no media file; one undo step."),
    "leader": TX.tr_later("A new countdown leader clip in the focused bin (else the bin used last): a countdown from 8 (8 to 3 a second "
                          "each, the 2 for one frame with its 2-pop, then black), 8 seconds, ending where the picture starts. Made by the "
                          "engine, no media file; one undo step."),
    "silence": TX.tr_later("A new silence clip in the focused bin (else the bin used last): silence on a stereo pair, 5 seconds, no "
                           "picture. Made by the engine, no media file; one undo step."),
    "adjustment": TX.tr_later("A new adjustment layer clip in the focused bin (else the bin used last): no picture of its own: its "
                              "correction (the Color tab), effects, mask, opacity and blend (the Inspector) are done to "
                              "everything on the tracks below it, 10 seconds; cut in, it goes on the first picture track above the patched "
                              "one free for its length (a new one if none is). Made by the engine, no media file; one undo step."),
}
CUT_IN = {  # kind: its cut-in command's title, and its help ({command}: the command that only makes the clip)
    "bars": (TX.tr_later("Bars and tone, cut in"), TX.tr_later(
        "A new bars and tone clip, as {command} makes, also cut in at the record monitor's playhead, its tracks where the "
        "source's are patched (V1 to V1, A1 to A1 by default, a track added if there is none). One undo step.")),
    "leader": (TX.tr_later("Countdown leader, cut in"), TX.tr_later(
        "A new countdown leader clip, as {command} makes, also cut in at the record monitor's playhead, its tracks where the "
        "source's are patched (V1 to V1, A1 to A1 by default, a track added if there is none). One undo step.")),
    "silence": (TX.tr_later("Silence, cut in"), TX.tr_later(
        "A new silence clip, as {command} makes, also cut in at the record monitor's playhead, its tracks where the "
        "source's are patched (V1 to V1, A1 to A1 by default, a track added if there is none). One undo step.")),
    "adjustment": (TX.tr_later("Adjustment layer, cut in"), TX.tr_later(
        "A new adjustment layer clip, as {command} makes, also cut in at the record monitor's playhead, its tracks where the "
        "source's are patched (V1 to V1, A1 to A1 by default, a track added if there is none). One undo step.")),
}


def target_bin(ctx, why=None):
    """The bin something new goes in: the one it was asked for from (its right-click, its
    focus), else the one used last."""
    from . import titles as TI
    sh = ctx.shell
    host = next((h for h in sh.widgets.values() if ctx.panel is not None and h.panel is ctx.panel and h.panel["kind"] == "bin"), None) or TI._bin_host(sh)
    if host is None or host.instance is None:
        raise RuntimeError(why or TX.tr("open a bin to make it in"))
    return host


def make_generated(ctx, kind, cut_in=False):
    """A generated clip in the bin asked from (else the one used last), at the record
    monitor's sequence's rate; with `cut_in`, also cut in at its playhead, its tracks
    where the source's are patched (V1 to V1, A1 to A1... by default). One undo step:
    the engine's NewGenerated. The clip's id, or with `cut_in` the items'."""
    host = target_bin(ctx)
    made = ctx.engine.new_generated(kind, bin=host.instance.bin, cut_in=bool(cut_in), patch=patched(ctx))
    what = TX.tr(dict((k, t) for k, _, t in KINDS_MADE)[kind])
    ctx.shell.say(TX.tr("{what} cut in", what=what) if made["items"] else TX.tr("{what} made", what=what))
    return made["items"] or made["clip"]


def _make_actions(kind, name, text):
    def make_it(ctx):
        return make_generated(ctx, kind)
    make_it.__doc__ = TX.sentences(ABOUT[kind])
    action(name, text)(make_it)

    def cut_it(ctx):
        return make_generated(ctx, kind, cut_in=True)
    title, about = CUT_IN[kind]
    cut_it.__doc__ = lambda: TX.tr(about, command=name)
    action(f"{name}_cut_in", title)(cut_it)


for _k, _n, _t in KINDS_MADE:
    _make_actions(_k, _n, _t)


def change(ctx, target, info):
    """The Color box on a color clip or item cut in from one: its fill changed, tried
    as it goes, one undo step."""
    name = next((o["props"].get("editbrain.name") for o in ctx.engine.objects(ids=[info["clip"]])), "color")
    d = ColourDialog(ctx, info["title"]["fill"], name, target=target)
    d.exec()
    return ctx.engine.title(target)["title"]["fill"]
