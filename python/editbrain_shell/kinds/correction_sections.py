"""The Color panel's sections past its basic controls (docs/color-curves-secondaries.md):
Curves, Ranges (shadows, midtones and highlights, drawn over the frame's histogram) and
Secondaries. Each is a foldable section under the wheels, built the first time it opens.

A range or a secondary has an S: soloed, the record monitor shows in black and white how
much of each pixel it takes, so where its edges fall and what its controls are about to
change are seen before they are moved. A drag is tried as it goes and kept as one undo
step on release, as the panel's own controls."""

import math

from PySide6 import QtCore, QtGui, QtWidgets

from editbrain import text as TX
from editbrain_shell import controls as CT
from editbrain_shell import correction as C
from editbrain_shell import help as H

CURVES = [("master", TX.tr_later("Master")), ("red", TX.tr_later("Red")), ("green", TX.tr_later("Green")), ("blue", TX.tr_later("Blue")), ("hue_hue", "Hue / Hue"),
          ("hue_saturation", "Hue / Sat"), ("hue_luma", "Hue / Luma"), ("luma_saturation", "Luma / Sat")]
VALUE = ("master", "red", "green", "blue")
CHANNELS = {"red": (0, "danger"), "green": (1, "ok"), "blue": (2, "info")}  # its histogram's row, and the token it is drawn in
RANGES = [("shadows", TX.tr_later("Shadows")), ("midtones", TX.tr_later("Midtones")), ("highlights", TX.tr_later("Highlights"))]
RANGE_DEFAULT = {"shadows": 0.33, "shadows_soft": 0.3, "highlights": 0.67, "highlights_soft": 0.3}
SECONDARIES = 4
# A part's controls (a range's, a secondary's): its wheel is its offset's color, the
# slider under it the offset's level; then these, name, title, range, default.
PART_ROWS = [("gain", TX.tr_later("Gain"), (0.0, 2.0), 1.0), ("saturation", TX.tr_later("Saturation"), (0.0, 2.0), 1.0), ("contrast", TX.tr_later("Contrast"), (0.5, 2.0), 1.0)]


def monotone(points, x):
    """The engine's curve through `points` (media::curves::monotone) at x."""
    n = len(points)
    if n == 1:
        return points[0][1]
    x = min(max(x, points[0][0]), points[-1][0])
    d = [(points[i + 1][1] - points[i][1]) / (points[i + 1][0] - points[i][0]) for i in range(n - 1)]
    m = [d[0] if i == 0 else d[-1] if i == n - 1 else 0.0 if d[i - 1] * d[i] <= 0 else (d[i - 1] + d[i]) / 2 for i in range(n)]
    for i in range(n - 1):
        if d[i] == 0:
            m[i] = m[i + 1] = 0.0
            continue
        a, b = m[i] / d[i], m[i + 1] / d[i]
        s = a * a + b * b
        if s > 9:
            t = 3 / math.sqrt(s)
            m[i], m[i + 1] = t * a * d[i], t * b * d[i]
    i = next((k for k in range(n - 2, -1, -1) if x >= points[k][0]), 0)
    h = points[i + 1][0] - points[i][0]
    t = (x - points[i][0]) / h
    t2, t3 = t * t, t * t * t
    return (2 * t3 - 3 * t2 + 1) * points[i][1] + (t3 - 2 * t2 + t) * h * m[i] + (-2 * t3 + 3 * t2) * points[i + 1][1] + (t3 - t2) * h * m[i + 1]


def curve_at(name, points, x):
    """Curve `name` with `points` at x, as the engine draws it: a value curve runs to the
    corners, a hue curve joins round, luma against saturation is level past its ends."""
    if not points:
        return x if name in VALUE else 0.5
    p = [list(q) for q in points]
    if name in VALUE:
        q = ([[0.0, 0.0]] if p[0][0] > 0 else []) + p + ([[1.0, 1.0]] if p[-1][0] < 1 else [])
    elif name == "luma_saturation":
        q = ([[0.0, p[0][1]]] if p[0][0] > 0 else []) + p + ([[1.0, p[-1][1]]] if p[-1][0] < 1 else [])
    else:
        q = [[p[-1][0] - 1, p[-1][1]]] + p + [[p[0][0] + 1, p[0][1]]]
    return monotone(q, x)


def shares(r, y):
    """A pixel of brightness y as shadow, midtone and highlight (media::curves::Ranges)."""
    def fade(at, soft):
        return min(1.0, max(0.0, (y - (at - soft / 2)) / soft)) if soft > 0 else (1.0 if y >= at else 0.0)
    high = fade(max(r["highlights"], r["shadows"]), r["highlights_soft"])
    shadow = min(1 - fade(r["shadows"], r["shadows_soft"]), 1 - high)
    return shadow, max(0.0, 1 - shadow - high), high


def paint_histogram(p, rect, bins, colour):
    """The frame's brightness as bars along the foot of `rect` (their heights by root,
    so a small peak still shows)."""
    if not bins:
        return
    top = max(bins) or 1
    w = rect.width() / len(bins)
    p.setPen(QtCore.Qt.PenStyle.NoPen)
    p.setBrush(colour)
    for i, n in enumerate(bins):
        h = math.sqrt(n / top) * (rect.height() - 4)
        p.drawRect(QtCore.QRectF(rect.left() + i * w, rect.bottom() - h, w + 0.5, h))


class CurveEditor(QtWidgets.QWidget):
    """One curve over the frame's histogram (a channel's curve over that channel's): click the line to add a point and drag it,
    right-click a point to remove it, double-click one to put it back on the line that
    changes nothing."""

    GRAB = 9

    def __init__(self, owner):
        super().__init__()
        self.owner, self.name = owner, "master"
        self.drag = None  # the index of the point being dragged
        self.setMinimumHeight(150)
        self.setSizePolicy(QtWidgets.QSizePolicy.Policy.Expanding, QtWidgets.QSizePolicy.Policy.Expanding)
        self.setMouseTracking(True)
        self.setToolTip(TX.tr("Click the line to add a point and drag it; right-click a point to remove it"))
        H.tag(self, "panel/colour")

    def points(self):
        return [list(q) for q in (self.owner.correction().get("curves") or {}).get(self.name) or []]

    def area(self):
        return QtCore.QRectF(self.rect()).adjusted(6, 6, -6, -6)

    def to_px(self, q):
        a = self.area()
        return QtCore.QPointF(a.left() + q[0] * a.width(), a.bottom() - q[1] * a.height())

    def from_px(self, pos):
        a = self.area()
        return [min(1.0, max(0.0, (pos.x() - a.left()) / a.width())), min(1.0, max(0.0, (a.bottom() - pos.y()) / a.height()))]

    def hit(self, pos):
        best = None
        for i, q in enumerate(self.points()):
            d = QtCore.QLineF(self.to_px(q), pos).length()
            if d <= self.GRAB and (best is None or d < best[1]):
                best = (i, d)
        return best[0] if best else None

    def paintEvent(self, _):
        t = self.owner.ctx.theme
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        p.fillRect(self.rect(), t.color("sunken"))
        a = self.area()
        faint = QtGui.QColor(t.color("text_dim"))
        faint.setAlpha(70)
        if self.name in CHANNELS and self.owner.histogram_channels:
            # A channel's curve over that channel's histogram, in its color.
            i, token = CHANNELS[self.name]
            tint = QtGui.QColor(t.color(token))
            tint.setAlpha(90)
            paint_histogram(p, a, self.owner.histogram_channels[i], tint)
        elif self.name in VALUE or self.name == "luma_saturation":
            paint_histogram(p, a, self.owner.histogram, faint)
        else:  # against hue: the hues along the foot, where a vectorscope has them
            band = QtCore.QRectF(a.left(), a.bottom() - 6, a.width(), 6)
            g = QtGui.QLinearGradient(band.topLeft(), band.topRight())
            for i in range(13):
                ang = i / 12 * 2 * math.pi
                g.setColorAt(i / 12, QtGui.QColor.fromRgbF(*[min(1, max(0, v)) for v in C.rgb_of(0.5, math.cos(ang) * 0.35, math.sin(ang) * 0.35)]))
            p.fillRect(band, g)
        p.setPen(QtGui.QPen(t.color("line_strong"), 1))
        for i in range(1, 4):
            p.drawLine(QtCore.QPointF(a.left() + i * a.width() / 4, a.top()), QtCore.QPointF(a.left() + i * a.width() / 4, a.bottom()))
            p.drawLine(QtCore.QPointF(a.left(), a.top() + i * a.height() / 4), QtCore.QPointF(a.right(), a.top() + i * a.height() / 4))
        p.setPen(QtGui.QPen(t.color("text_dim"), 1, QtCore.Qt.PenStyle.DotLine))
        p.drawLine(self.to_px([0, curve_at(self.name, [], 0)]), self.to_px([1, curve_at(self.name, [], 1)]))
        pts = self.points()
        path = QtGui.QPainterPath()
        steps = max(32, int(a.width() / 3))
        for i in range(steps + 1):
            x = i / steps
            q = self.to_px([x, min(1.0, max(0.0, curve_at(self.name, pts, x)))])
            path.lineTo(q) if i else path.moveTo(q)
        p.setPen(QtGui.QPen(t.color("text_bright" if self.isEnabled() else "text_dim"), 2))
        p.setBrush(QtCore.Qt.BrushStyle.NoBrush)
        p.drawPath(path)
        p.setBrush(t.color("sunken"))
        for q in pts:
            p.drawEllipse(self.to_px(q), 4.5, 4.5)

    def set(self, pts, label):
        pts = sorted(([round(q[0], 4), round(q[1], 4)] for q in pts), key=lambda q: q[0])
        self.owner.change_fine({"curves": {self.name: pts}}, label, lambda c: c.setdefault("curves", {}).__setitem__(self.name, pts))
        self.update()

    def mousePressEvent(self, e):
        if not self.isEnabled():
            return
        i = self.hit(e.position())
        if e.button() == QtCore.Qt.MouseButton.RightButton:
            if i is not None:
                pts = self.points()
                del pts[i]
                self.set(pts, TX.tr("Remove a curve point"))
            return
        if e.button() != QtCore.Qt.MouseButton.LeftButton:
            return
        pts = self.points()
        self.owner.begin(TX.tr("Color curve"))
        if i is None:
            if len(pts) >= 32:
                self.owner.finish()
                self.owner.ctx.tip(TX.tr("A curve has 32 points at most"), self)
                return
            x = self.from_px(e.position())[0]
            q = [x, min(1.0, max(0.0, curve_at(self.name, pts, x)))]
            pts.append(q)
            pts.sort(key=lambda v: v[0])
            i = pts.index(q)
            self.set(pts, None)
        self.drag = i

    def mouseMoveEvent(self, e):
        if self.drag is None:
            self.setCursor(QtCore.Qt.CursorShape.PointingHandCursor if self.hit(e.position()) is not None else QtCore.Qt.CursorShape.CrossCursor)
            return
        pts = self.points()
        if self.drag >= len(pts):
            return
        q = self.from_px(e.position())
        # Between its neighbors: a point does not pass another.
        lo = pts[self.drag - 1][0] + 0.004 if self.drag > 0 else 0.0
        hi = pts[self.drag + 1][0] - 0.004 if self.drag + 1 < len(pts) else 1.0
        pts[self.drag] = [min(hi, max(lo, q[0])), q[1]]
        self.set(pts, None)

    def mouseReleaseEvent(self, e):
        if self.drag is not None:
            self.drag = None
            self.owner.finish()

    def mouseDoubleClickEvent(self, e):
        i = self.hit(e.position())
        if i is not None:
            pts = self.points()
            pts[i][1] = round(curve_at(self.name, [], pts[i][0]), 4)
            self.set(pts, TX.tr("Reset a curve point"))


class RangesView(QtWidgets.QWidget):
    """The three ranges' shares drawn over the frame's histogram; drag either dashed line
    to move where shadows end or highlights begin."""

    def __init__(self, owner):
        super().__init__()
        self.owner, self.drag = owner, None
        self.setFixedHeight(int(owner.ctx.theme.size("row_h")) * 4)
        self.setMouseTracking(True)
        self.setToolTip(TX.tr("Drag a dashed line: where shadows give way to midtones, and midtones to highlights"))
        H.tag(self, "panel/colour")

    def area(self):
        return QtCore.QRectF(self.rect()).adjusted(4, 4, -4, -2)

    def x_of(self, v):
        a = self.area()
        return a.left() + v * a.width()

    def near(self, pos):
        r = self.owner.ranges()
        for k in ("shadows", "highlights"):
            if abs(pos.x() - self.x_of(r[k])) <= 6:
                return k
        return None

    def paintEvent(self, _):
        t = self.owner.ctx.theme
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        p.fillRect(self.rect(), t.color("sunken"))
        a = self.area()
        faint = QtGui.QColor(t.color("text_dim"))
        faint.setAlpha(90)
        paint_histogram(p, a, self.owner.histogram, faint)
        r = self.owner.ranges()
        soloed = self.owner.soloed()
        steps = max(48, int(a.width() / 3))
        for k, (name, _title) in enumerate(RANGES):
            path = QtGui.QPainterPath()
            for i in range(steps + 1):
                x = i / steps
                q = QtCore.QPointF(a.left() + x * a.width(), a.bottom() - 2 - shares(r, x)[k] * (a.height() - 8))
                path.lineTo(q) if i else path.moveTo(q)
            on = soloed == (name, 0)
            p.setPen(QtGui.QPen(t.color("text_bright" if on else "text"), 2.5 if on else 1.3))
            p.setBrush(QtCore.Qt.BrushStyle.NoBrush)
            p.drawPath(path)
        p.setPen(QtGui.QPen(t.color("text_dim"), 1, QtCore.Qt.PenStyle.DashLine))
        for k in ("shadows", "highlights"):
            p.drawLine(QtCore.QPointF(self.x_of(r[k]), a.top()), QtCore.QPointF(self.x_of(r[k]), a.bottom()))

    def mousePressEvent(self, e):
        k = self.near(e.position()) if self.isEnabled() and e.button() == QtCore.Qt.MouseButton.LeftButton else None
        if k is not None:
            self.drag = k
            self.owner.begin(TX.tr("Color ranges"))

    def mouseMoveEvent(self, e):
        if self.drag is None:
            self.setCursor(QtCore.Qt.CursorShape.SizeHorCursor if self.near(e.position()) else QtCore.Qt.CursorShape.ArrowCursor)
            return
        a = self.area()
        self.owner.sections.set_range(self.drag, round(min(1.0, max(0.0, (e.position().x() - a.left()) / a.width())), 3), None)

    def mouseReleaseEvent(self, e):
        if self.drag is not None:
            self.drag = None
            self.owner.finish()


class PartOwner:
    """What a part's wheel sees of the panel (the panel's own Wheel, on a part's offset)."""

    def __init__(self, part):
        self.part, self.ctx = part, part.owner.ctx

    def begin(self, label):
        self.part.owner.begin(label)

    def finish(self):
        self.part.owner.finish()

    def set_wheel(self, _name, master=None, chroma=None, label=None):
        self.part.set_offset(master, chroma, label)


class Part:
    """One part's controls, a column of a grid: its title with its S, a wheel (its
    offset's color), the offset's level under it, then gain, saturation and contrast.
    `get()` gives its controls as set (a dict, perhaps empty); `put(fields, label)` sets
    some; `solo` is what SetCorrectionSolo calls it, (part, secondary)."""

    def __init__(self, owner, title, get, put, solo):
        Slider, Wheel = owner.sections.Slider, owner.sections.Wheel
        self.owner, self.get, self.put, self.solo = owner, get, put, solo
        self.title = QtWidgets.QLabel(TX.tr(title))
        self.s = CT.Lit(owner.ctx, "S", "solo", TX.tr("Solo: the record monitor shows, in black and white, how much of each pixel this takes"))
        self.s.clicked.connect(lambda: owner.sections.toggle_solo(self.solo))
        self.wheel = Wheel(PartOwner(self), "offset")  # as the panel's Offset wheel: the same reach
        self.wheel.setMinimumSize(72, 72)
        self.level = Slider(owner, f"{title} level", -0.5, 0.5, 0.0, lambda v, label: self.set_offset(v, None, label))
        self.rows = {}
        for name, row_title, (lo, hi), default in PART_ROWS:
            self.rows[name] = Slider(owner, f"{title} {row_title.lower()}", lo, hi, default, lambda v, label, n=name: self.set_row(n, v, label))
            self.rows[name].setToolTip(TX.tr("{part}: {control}", part=TX.tr(title), control=TX.tr(row_title).lower()))

    def head(self):
        w = QtWidgets.QWidget()
        lay = QtWidgets.QHBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(int(self.owner.ctx.theme.size("space_2")))
        lay.addStretch(1)
        lay.addWidget(self.title)
        lay.addWidget(self.s)
        lay.addStretch(1)
        return w

    def offset(self):
        return list(self.get().get("offset") or [0.0, 0.0, 0.0])

    def set_offset(self, master, chroma, label):
        m0, c0 = C.split("offset", self.offset())
        m, c = (m0 if master is None else master), (c0 if chroma is None else chroma)
        self.wheel.chroma = c
        self.put({"offset": C.join("offset", m, c)}, label)

    def set_row(self, name, v, label):
        v = round(v, 4)
        self.put({name: [v, v, v] if name == "gain" else v}, label)

    def show(self):
        v = self.get()
        m, c = C.split("offset", self.offset())
        self.wheel.chroma = c
        self.wheel.update()
        self.level.set_value(m)
        self.level.update()
        for name, _t, _r, default in PART_ROWS:
            val = v.get(name, default)
            self.rows[name].set_value(sum(val) / 3 if isinstance(val, list) else val)
            self.rows[name].update()
        self.s.setChecked(self.owner.soloed() == self.solo)


def part_grid(ctx, parts):
    """Parts side by side: their titles, wheels and levels, then a row a control, its
    name at the left."""
    w = QtWidgets.QWidget()
    g = QtWidgets.QGridLayout(w)
    g.setContentsMargins(0, 0, 0, 0)
    g.setHorizontalSpacing(int(ctx.theme.size("space_3")))
    g.setVerticalSpacing(int(ctx.theme.size("space_2")))
    for col, part in enumerate(parts, start=1):
        g.setColumnStretch(col, 1)
        g.addWidget(part.head(), 0, col)
        g.addWidget(part.wheel, 1, col)
        g.addWidget(part.level, 2, col)
        for r, (name, _t, _range, _d) in enumerate(PART_ROWS, start=3):
            g.addWidget(part.rows[name], r, col)
    g.addWidget(CT.dim(QtWidgets.QLabel(TX.tr("Level"))), 2, 0)
    for r, (_n, title, _range, _d) in enumerate(PART_ROWS, start=3):
        g.addWidget(CT.dim(QtWidgets.QLabel(TX.tr(title))), r, 0)
    return w


class Sections:
    """The three sections, kept by the Color panel: `add_to(layout)` puts their headers
    under the wheels; `show()` fills them from the panel's correction."""

    OPEN = "colour.sections_open"  # preference: which are open, once someone folds or opens one

    def __init__(self, owner, wheel, slider):
        self.owner, self.ctx = owner, owner.ctx
        self.Wheel, self.Slider = wheel, slider  # the panel's own wheel and slider (a drag one undo step)
        self.built = set()
        self.sel = 0  # the secondary shown
        opened = self.ctx.engine.preferences(self.OPEN).get(self.OPEN)
        self.open = set(opened) if isinstance(opened, list) else set()
        self.sections = {}
        for key, title in (("curves", TX.tr("Curves")), ("ranges", TX.tr("Ranges")), ("secondaries", TX.tr("Secondaries"))):
            s = CT.Section(self.ctx, title, open=False, on_fold=lambda on, k=key: self.folded(k, on))
            H.tag(s, "panel/colour")
            self.sections[key] = s

    def add_to(self, lay):
        for s in self.sections.values():
            lay.addWidget(s)
        for key in self.open & set(self.sections):
            self.build(key)
            self.sections[key].set_open(True)

    def folded(self, key, on):
        (self.open.add if on else self.open.discard)(key)
        try:
            self.ctx.engine.set_preference(self.OPEN, sorted(self.open))
        except Exception as ex:  # noqa: BLE001
            self.ctx.say(f"color: {ex}")
        if on:
            self.build(key)
            self.owner.fetch_histogram()
            self.show()

    def wants_histogram(self):
        return bool(self.open & {"curves", "ranges"})

    def build(self, key):
        if key in self.built:
            return
        self.built.add(key)
        getattr(self, "build_" + key)(self.sections[key])

    # Curves.

    def build_curves(self, sec):
        self.curve_seg = CT.Segmented(self.ctx, [(name, TX.tr(title)) for name, title in CURVES], "master", on_change=self.chose_curve)
        sec.add(self.curve_seg)
        self.editor = CurveEditor(self.owner)
        sec.add(self.editor)
        row = QtWidgets.QHBoxLayout()
        row.addStretch(1)
        self.reset_curve = CT.Button(self.ctx, TX.tr("Reset this curve"), kind="ghost", command="colour.reset_curve", key=False)
        row.addWidget(self.reset_curve)
        sec.rows.addLayout(row)

    def curve_at_shown(self, x):
        """The curve the editor shows, at x: what it draws."""
        return curve_at(self.editor.name, self.editor.points(), x)

    def chose_curve(self, name):
        self.editor.name = name
        self.editor.update()

    # Ranges.

    def build_ranges(self, sec):
        self.ranges_view = RangesView(self.owner)
        sec.add(self.ranges_view)
        self.range_rows = {}
        for key, title in (("shadows", TX.tr("Shadows end")), ("shadows_soft", TX.tr("Fade")), ("highlights", TX.tr("Highlights begin")), ("highlights_soft", TX.tr("Fade"))):
            row = CT.ParamRow(self.ctx, title, 0.0, 1.0, RANGE_DEFAULT[key], RANGE_DEFAULT[key], decimals=2,
                              on_change=lambda v, final, k=key: self.set_range(k, round(v, 3), TX.tr("Color ranges") if final else None),
                              on_begin=lambda: self.owner.begin(TX.tr("Color ranges")), on_end=self.owner.finish)
            H.tag(row, "panel/colour")
            self.range_rows[key] = row
            sec.add(row)
        self.range_parts = [Part(self.owner, title, lambda n=name: self.owner.correction().get(n) or {}, lambda f, label, n=name, t=title: self.put_part(n, f, label or TX.tr("Color {what}", what=t.lower())), (name, 0))
                            for name, title in RANGES]
        sec.add(part_grid(self.ctx, self.range_parts))

    def set_range(self, key, v, label):
        r = self.owner.ranges()
        r[key] = v
        # Shadows end below where highlights begin: the one moved pushes the other.
        if r["highlights"] < r["shadows"]:
            other = "highlights" if key == "shadows" else "shadows"
            r[other] = v
        self.owner.change_fine({"ranges": r}, label, lambda c: c.__setitem__("ranges", dict(r)))
        self.show_ranges()

    def put_part(self, name, fields, label):
        def local(c):
            c[name] = {**(c.get(name) or {}), **fields}
        self.owner.change_fine({name: fields}, label, local)

    def show_ranges(self):
        r = self.owner.ranges()
        for key, row in self.range_rows.items():
            row.set_value(r[key])
        self.ranges_view.update()

    # Secondaries.

    def build_secondaries(self, sec):
        top = QtWidgets.QHBoxLayout()
        top.setSpacing(int(self.ctx.theme.size("space_2")))
        self.sec_seg = CT.Segmented(self.ctx, [(i, str(i + 1)) for i in range(SECONDARIES)], 0, on_change=self.chose_secondary)
        self.sec_seg.setToolTip(TX.tr("The correction's secondaries: each picks a color and corrects it alone"))
        top.addWidget(self.sec_seg)
        self.pick_b = CT.Button(self.ctx, TX.tr("Pick"), command="colour.pick_secondary", key=False)
        top.addWidget(self.pick_b)
        self.add_b = CT.Button(self.ctx, TX.tr("Add"), command="colour.add_secondary", key=False)
        top.addWidget(self.add_b)
        top.addStretch(1)
        self.remove_b = CT.Button(self.ctx, TX.tr("Remove"), kind="danger", command="colour.remove_secondary", key=False)
        top.addWidget(self.remove_b)
        sec.rows.addLayout(top)
        self.sec_none = CT.dim(QtWidgets.QLabel(TX.tr("None yet: Pick, then click a color on the record monitor.")))
        self.sec_none.setWordWrap(True)
        sec.add(self.sec_none)
        self.sec_form = QtWidgets.QWidget()
        form = QtWidgets.QVBoxLayout(self.sec_form)
        form.setContentsMargins(0, 0, 0, 0)
        form.setSpacing(int(self.ctx.theme.size("space_1")))
        switches = QtWidgets.QHBoxLayout()
        self.sec_on = CT.Toggle(self.ctx, TX.tr("On"), True, on_change=lambda on: self.put_secondary({"off": not on}, TX.tr("Secondary on") if on else TX.tr("Secondary off")))
        self.sec_invert = CT.Toggle(self.ctx, TX.tr("Invert"), False, on_change=lambda on: self.put_secondary({"invert": bool(on)}, TX.tr("Invert the secondary")))
        self.sec_invert.setToolTip(TX.tr("Correct everything but what is picked"))
        switches.addWidget(self.sec_on)
        switches.addWidget(self.sec_invert)
        switches.addStretch(1)
        form.addLayout(switches)
        self.sec_rows = {}
        for key, title, hi, unit in (("hue", TX.tr("Hue"), 360.0, "°"), ("hue_width", TX.tr("Hue width"), 180.0, "°"), ("hue_soft", TX.tr("Hue fade"), 90.0, "°"), ("saturation_soft", TX.tr("Saturation fade"), 0.5, ""), ("luma_soft", TX.tr("Brightness fade"), 0.5, "")):
            if key == "saturation_soft":
                self.sec_sat = self.range_row(form, TX.tr("Saturation"), "saturation")
            if key == "luma_soft":
                self.sec_luma = self.range_row(form, TX.tr("Brightness"), "luma")
            row = CT.ParamRow(self.ctx, title, 0.0, hi, 0.0, None, unit=unit, decimals=0 if unit else 2,
                              on_change=lambda v, final, k=key: self.put_secondary({k: round(v, 3)}, TX.tr("Secondary") if final else None),
                              on_begin=lambda: self.owner.begin(TX.tr("Secondary")), on_end=self.owner.finish)
            H.tag(row, "panel/colour")
            self.sec_rows[key] = row
            form.addWidget(row)
        self.sec_part = Part(self.owner, TX.tr_later("Correction"), lambda: (self.secondary() or {}).get("controls") or {}, self.put_secondary_controls, ("secondary", 1))
        form.addWidget(part_grid(self.ctx, [self.sec_part]))
        sec.add(self.sec_form)

    def range_row(self, form, title, key):
        w = QtWidgets.QWidget()
        lay = QtWidgets.QHBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(int(self.ctx.theme.size("space_3")))
        name = CT.dim(QtWidgets.QLabel(title))
        name.setMinimumWidth(96)
        lay.addWidget(name)
        said = CT.dim(QtWidgets.QLabel())
        said.setMinimumWidth(64)
        s = CT.RangeSlider(self.ctx, 0.0, 1.0, (0.0, 1.0), (0.0, 1.0),
                           on_change=lambda v, final, k=key: self.put_secondary({k: [round(v[0], 3), round(v[1], 3)]}, TX.tr("Secondary") if final else None),
                           on_begin=lambda: self.owner.begin(TX.tr("Secondary")), on_end=self.owner.finish)
        H.tag(s, "panel/colour")
        lay.addWidget(s, 1)
        lay.addWidget(said)
        s.said = said
        form.addWidget(w)
        return s

    def secondaries(self):
        return [dict(s) for s in self.owner.correction().get("secondaries") or []]

    def secondary(self):
        all_ = self.secondaries()
        return all_[self.sel] if self.sel < len(all_) else None

    def chose_secondary(self, i):
        n = len(self.secondaries())
        self.sel = min(int(i), max(0, n - 1))
        # The solo follows the one shown.
        if (self.owner.soloed() or ("", 0))[0] == "secondary":
            self.owner.solo(("secondary", self.sel + 1))
        self.show()

    def set_secondaries(self, all_, label):
        self.owner.change_fine({"secondaries": all_}, label, lambda c: c.__setitem__("secondaries", [dict(s) for s in all_]))

    def put_secondary(self, fields, label):
        all_ = self.secondaries()
        if self.sel >= len(all_) or self.owner.filling:
            return
        all_[self.sel] = {**all_[self.sel], **fields}
        self.set_secondaries(all_, label)
        self.show_secondary_numbers()

    def put_secondary_controls(self, fields, label):
        s = self.secondary()
        if s is not None:
            self.put_secondary({"controls": {**(s.get("controls") or {}), **fields}}, label or TX.tr("Secondary correction"))

    def add_secondary(self, picked=None):
        """A new secondary (of `picked`, GetCorrection's, else one that takes everything),
        shown and soloed so what it takes is seen at once."""
        all_ = self.secondaries()
        if len(all_) >= SECONDARIES:
            raise RuntimeError(TX.tr("A correction has {n} secondaries at most: remove one first", n=SECONDARIES))
        all_.append({**(picked or {}), "controls": {}})
        self.sel = len(all_) - 1
        self.set_secondaries(all_, TX.tr("Add a secondary"))
        self.owner.refresh()
        return self.sel + 1

    def remove_secondary(self):
        all_ = self.secondaries()
        if self.sel >= len(all_):
            raise RuntimeError(TX.tr("There is no secondary to remove"))
        del all_[self.sel]
        if (self.owner.soloed() or ("", 0))[0] == "secondary":
            self.owner.solo(None)
        self.sel = max(0, min(self.sel, len(all_) - 1))
        self.set_secondaries(all_, TX.tr("Remove the secondary"))
        self.owner.refresh()

    def show_secondary_numbers(self):
        s = self.secondary()
        if s is None:
            return
        for key, slider in (("saturation", self.sec_sat), ("luma", self.sec_luma)):
            a, b = s.get(key) or [0.0, 1.0]
            slider.said.setText(f"{a:.2f} – {b:.2f}")

    # Solo.

    def toggle_solo(self, which):
        if which[0] == "secondary":
            which = ("secondary", self.sel + 1)
        self.owner.solo(None if self.owner.soloed() == which else which)

    # Showing.

    def show(self):
        """Fill what is built from the panel's correction; gray it all outside a window
        (the sections are the whole correction's)."""
        o = self.owner
        c = o.correction() if o.info is not None else None
        usable = c is not None and o.side == "inside"
        for key, sec in self.sections.items():
            sec.body.setEnabled(usable)
            if c is None:
                sec.set_dot(False, "")
        if c is None:
            return
        curves = [TX.tr(title) for name, title in CURVES if (c.get("curves") or {}).get(name)]
        self.sections["curves"].set_dot(bool(curves), ", ".join(curves))
        set_ranges = [TX.tr(title) for name, title in RANGES if c.get(name)]
        self.sections["ranges"].set_dot(bool(set_ranges), ", ".join(set_ranges))
        n = len(c.get("secondaries") or [])
        self.sections["secondaries"].set_dot(n > 0, TX.trn("{n} secondary", "{n} secondaries", n))
        if "curves" in self.built:
            self.editor.update()
            self.reset_curve.setEnabled(bool((c.get("curves") or {}).get(self.editor.name)))
        if "ranges" in self.built:
            self.show_ranges()
            for part in self.range_parts:
                part.show()
        if "secondaries" in self.built:
            self.sel = max(0, min(self.sel, n - 1))
            self.sec_seg.set_value(self.sel)
            for i, b in self.sec_seg.buttons.items():
                b.setEnabled(i < n)
            self.add_b.setEnabled(n < SECONDARIES)
            self.remove_b.setEnabled(n > 0)
            self.sec_form.setVisible(n > 0)
            self.sec_none.setVisible(n == 0)
            s = self.secondary()
            if s is not None:
                self.sec_on.setChecked(not s.get("off"))
                self.sec_invert.setChecked(bool(s.get("invert")))
                for key, row in self.sec_rows.items():
                    row.set_value(s.get(key, 0.0))
                self.sec_sat.set_values(*(s.get("saturation") or (0.0, 1.0)))
                self.sec_luma.set_values(*(s.get("luma") or (0.0, 1.0)))
                self.show_secondary_numbers()
                self.sec_part.solo = ("secondary", self.sel + 1)
                self.sec_part.show()
