"""The Titler panel (docs/titler-spec.md): a Titler title's controls (a title clip's
vector document, editbrain_shell/titler.py). The title itself is placed and typed on the
monitor's picture (titler_monitor.py): the record monitor's, over the cut, for the title
under its playhead; else the source monitor's, for a Titler title there.

New ▾ makes a title (blank, from a preset, described to the Assistant) cut in at the
record playhead; Add ▾ adds a layer; Animate adds a ready-made animation; More ▾ saves it
as a preset, renders a roll, opens its script. Below: its layers, a preset's fields, and
the chosen layer's settings by Text, Look, Place (and Shape or Picture), the key circle setting a key at this
frame; at the foot its frames and the chosen layer's keys, a click there moving the
monitor's playhead. Each pause in the editing is kept on the title clip as one undo step,
and every place it is cut in shows it.
"""

import math

from PySide6 import QtCore, QtGui, QtWidgets

from editbrain_shell import choosers
from editbrain_shell import controls as CT

from editbrain import registry
from editbrain import text as TX
from editbrain_shell import titler as T
from editbrain_shell import titler_monitor as TM
from editbrain_shell import title_library as TL
from editbrain_shell import keyframes as KF
from editbrain_shell.key_button import KeyButton
from editbrain_shell.actions import FLICKS

# The properties that can move, by the form's field: (the property's path in the layer,
# how the field's value goes into it).
KEYED = {"x": "transform.position", "y": "transform.position", "scale": "transform.scale", "rotation": "transform.rotation",
         "opacity": "transform.opacity", "size": "style.size", "tracking": "style.tracking", "fill": "fill",
         "stroke_width": "stroke.width", "shadow_opacity": "shadow.opacity", "shape_w": "geometry.size", "shape_h": "geometry.size",
         "radius": "geometry.radius", "picture_h": "height"}
PICTURES = "Pictures (*.png *.jpg *.jpeg *.svg *.svgz)"
EASES = [("linear", TX.tr_later("Linear")), ("hold", TX.tr_later("Hold")), ("ease_in", TX.tr_later("Ease in")), ("ease_out", TX.tr_later("Ease out")),
         ("ease_in_out", TX.tr_later("Ease in and out")), ("spring", TX.tr_later("Spring"))]


def get_path(layer, path, default=None):
    cur = layer
    for p in path.split("."):
        if not isinstance(cur, dict) or p not in cur:
            return default
        cur = cur[p]
    return cur


def set_path(layer, path, v):
    parts = path.split(".")
    cur = layer
    for p in parts[:-1]:
        cur = cur.setdefault(p, {})
    cur[parts[-1]] = v


def animator(kind, at):
    """A ready-made range animator starting at frame `at` (phase 3): its selector swept
    over the text in 18 frames."""
    sweep = lambda path: {path: [{"t": at, "v": 0.0, "ease": "ease_out"}, {"t": at + 18, "v": 1.0}]}  # noqa: E731
    if kind == "fade_chars":
        # The hidden stretch's start swept across: each character fades as it passes.
        return {"name": TX.tr("Fade in by character"), "selector": {"unit": "chars", "start": 0.0, "end": 1.0},
                "properties": {"opacity": 0.0}, "keyframes": {"selector.start": [{"t": at, "v": 0.0, "ease": "ease_in_out"}, {"t": at + 18, "v": 1.0}]}}
    if kind == "typewriter":
        return {"name": TX.tr("Typewriter"), "selector": {"unit": "chars", "start": 0.0, "end": 1.0}, "properties": {"opacity": 0.0},
                "keyframes": sweep("selector.start")}
    if kind == "rise_words":
        return {"name": TX.tr("Rise by word"), "selector": {"unit": "words", "start": 0.0, "end": 1.0},
                "properties": {"opacity": 0.0, "position": [0.0, -0.05]}, "keyframes": {"selector.start": [{"t": at, "v": 0.0, "ease": "ease_out"}, {"t": at + 18, "v": 1.0}]}}
    if kind == "pop_words":
        return {"name": TX.tr("Pop by word"), "selector": {"unit": "words", "start": 0.0, "end": 1.0}, "properties": {"opacity": 0.0, "scale": [0.4, 0.4]},
                "keyframes": sweep("selector.start")}
    if kind == "track_out":
        return {"name": TX.tr("Track out"), "selector": {"unit": "chars", "start": 0.0, "end": 1.0}, "properties": {"tracking": 0.0},
                "keyframes": {"properties.tracking": [{"t": at, "v": 0.0, "ease": "ease_in_out"}, {"t": at + 18, "v": 0.3}]}}
    return None


ANIMATE = [("", TX.tr_later("Animate…")), ("fade_chars", TX.tr_later("Fade in by character")), ("typewriter", TX.tr_later("Typewriter")), ("rise_words", TX.tr_later("Rise by word")),
           ("pop_words", TX.tr_later("Pop by word")), ("track_out", TX.tr_later("Track out")), ("script", TX.tr_later("Script…")), ("none", TX.tr_later("No animators"))]


FIELD_W = 160  # a Titler field's width: numbers, colors and short choices need no more
NUM_W = 84  # a number's width
LABEL_W = 64  # the labels' column
KEYED_COLOUR = "#e8a33d"  # a key's color for a property the Inspector has no color for
# A property's color as the Inspector shows its keys, where it has one.
KEY_COLOURS = {"transform.opacity": "opacity", "transform.position": "position", "transform.scale": "scale", "transform.rotation": "rotation",
               "shadow.opacity": "shadow_opacity", "geometry.radius": "corner_radius", "stroke.width": "border_width"}


def key_colour(path):
    name = KEY_COLOURS.get(path)
    return KF.colour(name) if name else KEYED_COLOUR


class PercentSpin(QtWidgets.QDoubleSpinBox):
    """A fraction (0.5) shown and typed as a percentage (50 %); its value stays the fraction."""

    def textFromValue(self, v):
        return f"{v * 100:.{self.decimals() - 2}f} %"

    def valueFromText(self, text):
        try:
            return float(text.replace("%", "").strip()) / 100.0
        except ValueError:
            return self.value()

    def validate(self, text, pos):
        t = text.replace("%", "").strip()
        try:
            float(t or "0")
            return (QtGui.QValidator.State.Acceptable, text, pos)
        except ValueError:
            return (QtGui.QValidator.State.Intermediate, text, pos)

    def setDecimals(self, d):
        super().setDecimals(d + 2)  # the fraction's own: 1 % is 0.01


class Swatch(QtWidgets.QToolButton):
    """A color (#rrggbb[aa]) shown as its own swatch; a click chooses another."""

    changed = QtCore.Signal()

    def __init__(self, tip):
        super().__init__()
        self.colour = "#ffffff"
        self.setToolTip(tip)
        self.setFixedSize(30, 22)
        self.clicked.connect(self.choose)

    def set_colour(self, c):
        self.colour = c
        q = QtGui.QColor(c[:7] if c.startswith("#") else c)
        self.swatch_colour = q
        self.update()

    def paintEvent(self, _):
        """The color, rounded, with a hairline round it (no style sheet)."""
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        p.setPen(QtGui.QPen(self.palette().color(QtGui.QPalette.ColorRole.Mid), 1))
        p.setBrush(getattr(self, "swatch_colour", QtGui.QColor(self.colour[:7])))
        p.drawRoundedRect(QtCore.QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 3, 3)

    def choose(self):
        c = self.colour
        start = QtGui.QColor(c[:7] if c.startswith("#") else c)
        if c.startswith("#") and len(c) == 9:
            start.setAlpha(int(c[7:9], 16))
        q = QtWidgets.QColorDialog.getColor(start, self, TX.tr("Color"), QtWidgets.QColorDialog.ColorDialogOption.ShowAlphaChannel)
        if q.isValid():
            self.set_colour(q.name() + (f"{q.alpha():02x}" if q.alpha() < 255 else ""))
            self.changed.emit()

class ScriptFailure:
    """A script that failed, as the engine said it: its words, and its line if known."""

    def __init__(self, said):
        self.text, self.line = said.get("text") or said.get("message") or TX.tr("the script failed"), said.get("line")

    def __str__(self):
        return self.text


class ScriptDialog(QtWidgets.QDialog):
    """Write a text or title script (the engine runs it: RunTitleScripts): an example to
    start from, the code, and Apply, which runs it over the title and says how it went."""

    def __init__(self, panel, kind, code, unit="chars"):
        super().__init__(panel.root)
        self.panel, self.kind = panel, kind
        self.setWindowTitle(TX.tr("Text script") if kind == "text" else TX.tr("Title script"))
        self.resize(720, 560)
        lay = QtWidgets.QVBoxLayout(self)
        help_text = ("def animate(unit, t): return {\"opacity\", \"position\", \"scale\", \"rotation\", \"tracking\", \"fill\"} or None — "  # not text
                     "unit.index, unit.count, unit.text, unit.bounds; t the frame" if kind == "text" else  # not text
                     "def frame(t, title): return {layer id: {\"transform.position\": [x, y], ...}} — title.layers, title.position(id), title.prop(id, path)")  # not text
        tip = QtWidgets.QLabel(TX.tr("{how}. It runs ahead of time; the title then plays as fast as any other.", how=help_text))
        tip.setWordWrap(True)
        lay.addWidget(tip)
        row = QtWidgets.QHBoxLayout()
        self.examples = QtWidgets.QComboBox()
        self.examples.addItem(TX.tr("Start from an example…"), "")
        self.example_code = panel.script_examples(kind)
        for name in self.example_code:
            self.examples.addItem(name, name)
        self.examples.activated.connect(self.use_example)
        row.addWidget(self.examples)
        self.unit = QtWidgets.QComboBox()
        for u, label in (("chars", TX.tr("By character")), ("words", TX.tr("By word")), ("lines", TX.tr("By line"))):
            self.unit.addItem(label, u)
        self.unit.setCurrentIndex(max(0, self.unit.findData(unit)))
        self.unit.setVisible(kind == "text")
        row.addWidget(self.unit)
        row.addStretch(1)
        lay.addLayout(row)
        self.code = QtWidgets.QPlainTextEdit(code)
        f = QtGui.QFontDatabase.systemFont(QtGui.QFontDatabase.SystemFont.FixedFont)
        self.code.setFont(f)
        self.code.setTabStopDistance(QtGui.QFontMetricsF(f).horizontalAdvance(" ") * 4)
        lay.addWidget(self.code, 1)
        self.status = QtWidgets.QLabel("")
        self.status.setWordWrap(True)
        lay.addWidget(self.status)
        buttons = QtWidgets.QDialogButtonBox()
        self.apply_button = buttons.addButton(TX.tr("Apply"), QtWidgets.QDialogButtonBox.ButtonRole.ApplyRole)
        self.apply_button.clicked.connect(self.apply)
        self.remove_button = buttons.addButton(TX.tr("Remove script"), QtWidgets.QDialogButtonBox.ButtonRole.DestructiveRole)
        self.remove_button.clicked.connect(self.remove)
        buttons.addButton(QtWidgets.QDialogButtonBox.StandardButton.Close).clicked.connect(self.close)
        lay.addWidget(buttons)

    def use_example(self, i):
        name = self.examples.itemData(i)
        if name:
            self.code.setPlainText(self.example_code[name])
            self.examples.setCurrentIndex(0)

    def apply(self):
        err = self.panel.set_script(self.kind, self.code.toPlainText(), self.unit.currentData())
        if err is None:
            self.status.setText("<span style='color:#d33'>Choose a text layer first</span>")
        elif err:
            self.status.setText(f"<span style='color:#d33'>{err}</span>")
            if err.line:
                block = self.code.document().findBlockByLineNumber(err.line - 1)
                cur = QtGui.QTextCursor(block)
                cur.select(QtGui.QTextCursor.SelectionType.LineUnderCursor)
                self.code.setTextCursor(cur)
        else:
            self.status.setText(TX.tr("Ran over {frames} frames in {ms} ms", frames=self.panel.script_length(), ms=f"{self.panel.last_bake_ms:.0f}"))

    def remove(self):
        self.panel.set_script(self.kind, "", self.unit.currentData())
        self.status.setText(TX.tr("Script taken off"))


ANCHORS = ["center", "top_left", "top", "top_right", "left", "right", "bottom_left", "bottom", "bottom_right", "baseline_left", "baseline_center", "baseline_right"]


def hex_of(c):
    if isinstance(c, str):
        return c
    if isinstance(c, dict) and c.get("type") == "solid":
        return hex_of(c.get("color"))
    if isinstance(c, dict) and c.get("stops"):  # a gradient: its first color
        return hex_of(c["stops"][0].get("color"))
    if isinstance(c, (list, tuple)) and len(c) >= 3:
        return "#" + "".join(f"{int(max(0, min(1, v)) * 255):02x}" for v in c[:4])
    return "#ffffff"


PATH_SHAPES = [("straight", TX.tr_later("Straight")), ("arc", TX.tr_later("Arc")), ("circle", TX.tr_later("Circle")), ("custom", TX.tr_later("Custom"))]
GRADIENT_PER = [("", TX.tr_later("Whole text")), ("glyph", TX.tr_later("Each letter")), ("word", TX.tr_later("Each word")), ("line", TX.tr_later("Each line"))]


def arc_d(bend, width=1.0, steps=48):
    """SVG path data for an arc `width` wide (frame heights) left to right, its middle
    `bend` above its ends (below if negative: a smile; letters upright on it either way)."""
    h = abs(bend)
    w = width
    if h < 1e-4:
        return f"M {-w / 2:.4f} 0 L {w / 2:.4f} 0"
    r = (w * w / 4 + h * h) / (2 * h)
    cy = h - r
    left = math.degrees(math.atan2(-cy, -w / 2)) % 360  # between 90 and 270
    pts = []
    for i in range(steps + 1):
        a = math.radians(90 + (left - 90) * (1 - 2 * i / steps))
        x, y = r * math.cos(a), cy + r * math.sin(a)
        pts.append((x, y if bend > 0 else -y))
    return "M " + " L ".join(f"{x:.4f} {y:.4f}" for x, y in pts)


def circle_d(radius, steps=96):
    """SVG path data for a circle of `radius` (frame heights) clockwise from its left, over
    the top: letters stand on it outside, a quarter of the way round its top."""
    pts = [(radius * math.cos(math.radians(180 - 360 * i / steps)), radius * math.sin(math.radians(180 - 360 * i / steps))) for i in range(steps)]
    return "M " + " L ".join(f"{x:.4f} {y:.4f}" for x, y in pts) + " Z"


class KeyStrip(QtWidgets.QWidget):
    """The chosen layer's keyframes over the title's frames: a row for each property that
    moves, a circle at each key, the frame shown as a line. Click to go to a frame; drag
    a circle to move its key; right-click one for how it moves on to the next."""

    ROW = 16
    LEFT = 110

    def __init__(self, panel):
        super().__init__()
        self.panel = panel
        self.setMinimumHeight(40)
        self.dragging = None

    def paths(self):
        l = self.panel.layer() or {}
        return sorted((l.get("keyframes") or {}).keys())

    def span(self):
        return max(48, self.panel.frames())

    def x_of(self, f):
        return self.LEFT + (self.width() - self.LEFT - 8) * f / self.span()

    def f_of(self, x):
        return max(0, round((x - self.LEFT) * self.span() / max(1, self.width() - self.LEFT - 8)))

    def sizeHint(self):
        return QtCore.QSize(400, max(40, 8 + self.ROW * max(1, len(self.paths()))))

    def paintEvent(self, e):
        p = QtGui.QPainter(self)
        p.fillRect(self.rect(), QtGui.QColor("#1b1c1f"))
        l = self.panel.layer() or {}
        keys = l.get("keyframes") or {}
        f = QtGui.QFont(self.font())
        f.setPixelSize(10)
        p.setFont(f)
        for k, path in enumerate(self.paths()):
            y = 4 + k * self.ROW
            p.setPen(QtGui.QColor("#b3b0a8"))
            p.drawText(QtCore.QRectF(4, y, self.LEFT - 8, self.ROW), int(QtCore.Qt.AlignmentFlag.AlignVCenter), path.split(".")[-1])
            p.setPen(QtGui.QPen(QtGui.QColor("#3a3b41"), 1))
            p.drawLine(QtCore.QPointF(self.LEFT, y + self.ROW / 2), QtCore.QPointF(self.width() - 8, y + self.ROW / 2))
            for key in keys.get(path) or []:
                x = self.x_of(key.get("t", 0))
                c = QtGui.QColor(key_colour(path))
                here = key.get("t") == self.panel.frame
                p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing, True)
                p.setBrush(c)
                p.setPen(QtGui.QPen(QtGui.QColor("#ffffff") if here else c.darker(160), 1.5 if here else 1.0))
                p.drawEllipse(QtCore.QPointF(x, y + self.ROW / 2), 4.5, 4.5)
        x = self.x_of(self.panel.frame)
        p.setPen(QtGui.QPen(QtGui.QColor("#ff8a73"), 1))
        p.drawLine(QtCore.QPointF(x, 0), QtCore.QPointF(x, self.height()))
        if not keys:
            p.setPen(QtGui.QColor("#6f6c66"))
            p.drawText(self.rect().adjusted(self.LEFT, 0, 0, 0), int(QtCore.Qt.AlignmentFlag.AlignVCenter), TX.tr("No keyframes: ○ by a property sets one at this frame"))
        p.end()

    def key_at(self, pos):
        l = self.panel.layer() or {}
        for k, path in enumerate(self.paths()):
            y = 4 + k * self.ROW
            if not (y <= pos.y() < y + self.ROW):
                continue
            for i, key in enumerate((l.get("keyframes") or {}).get(path) or []):
                if abs(self.x_of(key.get("t", 0)) - pos.x()) <= 6:
                    return path, i
        return None

    def ease_menu(self, hit, at):
        """A key's right-click: how it moves on to the next, the one it has ticked."""
        from editbrain_shell import menus as M
        ks = ((self.panel.layer() or {}).get("keyframes") or {}).get(hit[0]) or []
        now = (ks[hit[1]].get("ease") if 0 <= hit[1] < len(ks) else None) or "linear"
        m = M.Menu(self.panel.ctx, "titler.key", TX.tr("Key"), help="panel/titler", thing={"path": hit[0], "key": hit[1]}, parent=self)
        for ease, label in EASES:
            m.do(TX.tr(label), lambda ez=ease: self.panel.set_ease(hit[0], hit[1], ez), checked=ease == now)
        m.exec(at)

    def mousePressEvent(self, e):
        hit = self.key_at(e.position())
        if e.button() == QtCore.Qt.MouseButton.RightButton and hit:
            self.ease_menu(hit, e.globalPosition().toPoint())
            return
        if hit:
            self.dragging = hit
            return
        self.panel.go_to_frame(self.f_of(e.position().x()), seek=True)

    def mouseMoveEvent(self, e):
        if self.dragging:
            path, i = self.dragging
            self.dragging = self.panel.move_key(path, i, self.f_of(e.position().x()))
        elif e.buttons() & QtCore.Qt.MouseButton.LeftButton:
            self.panel.go_to_frame(self.f_of(e.position().x()), seek=True)

    def mouseReleaseEvent(self, e):
        if self.dragging:
            self.dragging = None
            self.panel.keep_now()


@registry.panel("titler", "Titler")
class Titler(registry.Panel):
    """A Titler title's controls: its layers and the chosen one's settings and keys."""

    keys = {"delete": "titler.delete_layer"}

    def build(self):
        self.clip = 0
        self.doc = None
        self.project_serial = 0  # counts the project's changes: the title under the playhead looked for again
        self.under_key = self.under = None
        self.last_seen = None  # what was under the playheads when the panel last followed them
        self.zero = None  # (monitor, its frame for the title's frame 0, the title's frames there, the title)
        self.sought = None  # (monitor, frame) the panel last moved its playhead to
        self.fields_shown_for = None  # the title whose preset fields were shown first
        self.from_monitor = False
        self.layer_id = None
        self.notdef = 0
        self.guides = True
        self.filling = False
        self.keep_timer = QtCore.QTimer(singleShot=True, interval=400)
        self.keep_timer.timeout.connect(self.keep_now)
        self.redraw_timer = QtCore.QTimer(singleShot=True, interval=60)
        root = self.root = QtWidgets.QWidget()
        outer = QtWidgets.QVBoxLayout(root)
        outer.setContentsMargins(6, 6, 6, 6)
        outer.setSpacing(6)
        # Two tabs: the presets to look through (title_library.py), and the title edited.
        # Presets / Edit in the header (docs/design-guide.md).
        self.tab_seg = CT.Segmented(self.ctx, [("presets", TX.tr("Presets")), ("edit", TX.tr("Edit"))], "presets", on_change=self.show_tab)
        self.tab_buttons = dict(self.tab_seg.buttons)
        self.pages = QtWidgets.QStackedWidget()
        outer.addWidget(self.pages, 1)
        self.previewing = False  # a preset shown on the record monitor: the project's events are its
        self.library = TL.Library(self)
        self.pages.addWidget(self.library)
        edit_page = QtWidgets.QWidget()
        self.pages.addWidget(edit_page)
        lay = QtWidgets.QVBoxLayout(edit_page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        # The title is placed and typed on the monitor's picture (titler_monitor.py); this
        # panel holds its controls: what it is, its layers, the chosen one's settings, keys.
        self.title = QtWidgets.QLabel(TX.tr("No title: New ▾, or stop on a title in the record monitor"))
        self.title.setWordWrap(True)
        lay.addWidget(self.title)
        bar = QtWidgets.QHBoxLayout()
        bar.setSpacing(4)

        def menu_button(text, tip, entries):
            b = QtWidgets.QToolButton(text=text)
            b.setToolTip(tip)
            b.setPopupMode(QtWidgets.QToolButton.ToolButtonPopupMode.InstantPopup)
            m = QtWidgets.QMenu(b)
            for entry in entries:
                if entry is None:
                    m.addSeparator()
                elif isinstance(entry[1], QtWidgets.QMenu):
                    m.addMenu(entry[1]).setText(entry[0])
                else:
                    m.addAction(entry[0]).triggered.connect(entry[1])
            b.setMenu(m)
            bar.addWidget(b)
            return b

        self.preset_menu = QtWidgets.QMenu(TX.tr("From a preset"))
        self.preset_list = QtWidgets.QComboBox()  # the presets, by name (the menu is made from it)
        self.preset_list.hide()
        self.fill_presets()
        menu_button("New ▾", TX.tr("A new title, cut in at the record playhead"), [
            (TX.tr("Title"), lambda: self.ctx.run("titler.new")), (TX.tr("From a preset"), self.preset_menu),
            (TX.tr("Describe it…"), self.describe), None, (TX.tr("Import title file…"), lambda: self.ctx.run("titler.import_file"))])
        self.animate = QtWidgets.QComboBox()  # placed in the form's Animate section (make_form)
        self.animate.addItem(TX.tr("Add an animation…"), "")
        for key, label in ANIMATE:
            self.animate.addItem(TX.tr(label), key)
        self.animate.setToolTip(TX.tr("A ready-made animation for the chosen text, starting at this frame: its characters or words in turn"))
        self.animate.activated.connect(self.animate_chosen)
        bar.addStretch(1)
        self.roll_button = menu_button("More ▾", TX.tr("Presets of your own, rendering, scripts"), [
            (TX.tr("Save as preset…"), self.save_preset), (TX.tr("Render roll…"), self.render_roll), (TX.tr("Title script…"), lambda: self.open_script("title"))])
        lay.addLayout(bar)
        self.frame = 0
        self.redraw_timer.timeout.connect(self.on_monitor_redraw)
        self.fields_box = QtWidgets.QGroupBox(TX.tr("Preset fields"))
        self.fields_form = QtWidgets.QFormLayout(self.fields_box)
        self.fields_box.hide()
        lay.addWidget(self.fields_box)
        # A preset's fields are most of what it needs: its layers and every setting under them.
        self.details_toggle = QtWidgets.QToolButton(text=TX.tr("Layers and all settings ▸"), checkable=True)
        CT.link(self.details_toggle, self.ctx.theme)
        self.details_toggle.toggled.connect(self.show_details)
        self.details_toggle.hide()
        lay.addWidget(self.details_toggle, 0, QtCore.Qt.AlignmentFlag.AlignLeft)
        self.details = QtWidgets.QWidget()
        dl = QtWidgets.QVBoxLayout(self.details)
        dl.setContentsMargins(0, 0, 0, 0)
        dl.setSpacing(6)
        lay.addWidget(self.details, 1)
        lay = dl
        lh = QtWidgets.QHBoxLayout()
        lh.setSpacing(0)
        lt = QtWidgets.QLabel("LAYERS")
        CT.heading(lt, self.ctx.theme)
        lh.addWidget(lt)
        lh.addStretch(1)
        for text, tip, fn in ((TX.tr("+ Text"), TX.tr("A line of text"), self.add_text), (TX.tr("+ Shape"), TX.tr("A rounded bar behind the rest"), self.add_shape),
                              (TX.tr("+ Picture"), TX.tr("A picture: a logo or a still (PNG, JPEG or SVG)"), self.add_picture),
                              (TX.tr("+ Roll"), TX.tr("A credit roll: its lines rising up the frame"), self.add_roll)):
            b = QtWidgets.QToolButton(text=text)
            b.setAutoRaise(True)
            b.setToolTip(tip)
            CT.link(b, self.ctx.theme)
            b.clicked.connect(fn)
            lh.addWidget(b)
        lay.addLayout(lh)
        self.layers = QtWidgets.QListWidget()
        self.layers.setMaximumHeight(110)
        self.layers.currentRowChanged.connect(self.row_chosen)
        self.layers.setContextMenuPolicy(QtCore.Qt.ContextMenuPolicy.CustomContextMenu)
        self.layers.customContextMenuRequested.connect(self.layer_menu)
        lay.addWidget(self.layers)
        # Fields at their own width (FIELD_W), not the panel's; the rows from the top,
        # clear of the panel's right edge.
        self.form = QtWidgets.QFormLayout()
        self.form.setFieldGrowthPolicy(QtWidgets.QFormLayout.FieldGrowthPolicy.FieldsStayAtSizeHint)
        self.form.setFormAlignment(QtCore.Qt.AlignmentFlag.AlignTop | QtCore.Qt.AlignmentFlag.AlignLeft)
        self.form.setLabelAlignment(QtCore.Qt.AlignmentFlag.AlignRight | QtCore.Qt.AlignmentFlag.AlignVCenter)
        f = QtWidgets.QWidget()
        fl = QtWidgets.QVBoxLayout(f)
        fl.setContentsMargins(6, 4, 36, 8)
        self.form.setHorizontalSpacing(6)
        fl.addLayout(self.form)
        fl.addStretch(1)
        scroll = QtWidgets.QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        scroll.setWidget(f)
        lay.addWidget(scroll, 1)
        # The title's frames and the chosen layer's keys; a click moves the monitor's playhead.
        frow = QtWidgets.QHBoxLayout()
        self.frame_label = QtWidgets.QLabel("Frame 0")
        self.frame_slider = QtWidgets.QSlider(QtCore.Qt.Orientation.Horizontal)
        self.frame_slider.setRange(0, 120)
        # Moved by hand (dragged, clicked, a key): the monitor's playhead follows; moved
        # by a new title's length, not.
        self.slider_by_hand = False
        self.frame_slider.actionTriggered.connect(lambda _a: setattr(self, "slider_by_hand", True))
        self.frame_slider.valueChanged.connect(self.slider_moved)
        frow.addWidget(self.frame_label)
        frow.addWidget(self.frame_slider, 1)
        lay.addLayout(frow)
        self.strip = KeyStrip(self)
        lay.addWidget(self.strip)
        self.fields = {}
        self.rows = {}
        self.make_form()
        self.show_tab("edit" if self.clip else "presets")
        self.follow_source()
        return root

    # Which title.

    def edit(self, clip):
        """Title clip `clip` edited here (if it is a Titler title)."""
        doc = T.doc_of(self.ctx.engine, clip)
        if doc is None:
            return False
        # Its file changed elsewhere since this machine last saw it: taken in first.
        try:
            if self.ctx.engine.sync_title_files([clip]).get("taken"):
                doc = T.doc_of(self.ctx.engine, clip)
                self.ctx.say(TX.tr("titler: the title's file had changed elsewhere; taken in"))
        except Exception as ex:  # noqa: BLE001
            self.ctx.say(TX.tr("titler: its file: {problem}", problem=ex))
        self.clip, self.doc = clip, doc
        self.script_said = None
        ids = [l.get("id") for l in doc.get("layers") or []]
        if self.layer_id not in ids:
            self.layer_id = ids[0] if ids else None
        try:
            name = self.ctx.engine.objects(ids=[clip])[0]["props"].get("editbrain.name", "")
        except Exception:  # noqa: BLE001
            name = ""
        held = self.script_info()["held"]
        if held:
            self.title.setText(TX.trn("<b>{name}</b>  (a Titler title: editing it changes every use)  — {n} script from elsewhere not run: open it and Apply to run it",
                                      "<b>{name}</b>  (a Titler title: editing it changes every use)  — {n} scripts from elsewhere not run: open it and Apply to run it", held, name=name))
        else:
            self.title.setText(TX.tr("<b>{name}</b>  (a Titler title: editing it changes every use)", name=name))
        if hasattr(self, "pages") and not self.library.previewing:
            self.show_edit()
        self.fill_layers()
        self.fill_form()
        self.fill_fields()
        self.on_monitor_redraw()
        return True

    def follow_source(self):
        self.follow_monitors()

    def title_under_record(self):
        """The Titler title cut in under the record playhead (the top one): (clip, its
        frames on the record monitor [first, end), the title's frame there), or None."""
        sh = self.ctx._shell
        rec = sh.monitor_states.get("record")
        if rec is None or not rec.sequence:
            return None
        e = self.ctx.engine
        ff = FLICKS * rec.rate[1] // rec.rate[0]
        at = rec.frame * ff
        key = (rec.sequence, at, self.project_serial)
        if key == self.under_key:
            return self.under
        self.under_key = key
        self.under = None
        try:
            tl = e.timeline(rec.sequence, start=at, end=at + ff)
        except Exception:  # noqa: BLE001
            return None
        found = []
        for tr in tl.get("tracks") or []:
            if tr.get("kind") not in ("video", "Video"):
                continue
            for it in tr.get("items") or []:
                c = (it.get("source") or {}).get("Clip", {}).get("clip")
                if c and it["start"] <= at < it["start"] + it["dur"]:
                    found.append((c, it))
        if not found:
            return None
        try:
            titled = {o["id"] for o in e.objects(ids=sorted({c for c, _ in found})) if isinstance(o["props"].get(T.PROP), dict)}
        except Exception:  # noqa: BLE001
            return None
        top = [(c, it) for c, it in found if c in titled]
        if not top:
            return None
        c, it = top[-1]
        first = it["start"] // ff
        self.under = (c, (first, (it["start"] + it["dur"] + ff - 1) // ff), (at - it["start"] + it.get("source_in", 0)) // ff)
        return self.under

    def follow_monitors(self):
        """What the Titler edits, and where: the title under the record playhead, on the
        record monitor over the cut; else a Titler title in the source monitor, there."""
        sh = self.ctx._shell
        if any(st.moving for st in sh.monitor_states.values()):
            return  # its marks hide while playing
        under = self.title_under_record()
        src = sh.monitor_states.get("source")
        seen = (under, src and src.target, src and src.sequence, src and src.frame)
        if seen == self.last_seen:
            return  # nothing under either playhead has changed: what the panel shows stays
        self.last_seen = seen
        if under is not None:
            clip, span, frame = under
            if clip != self.clip:
                self.edit(clip)
            rec = sh.monitor_states["record"]
            self.zero = ("record", rec.frame - frame, span, clip)  # the record frame of the title's frame 0
            if self.sought != ("record", rec.frame):
                self.from_monitor = True
                self.go_to_frame(frame)
                self.from_monitor = False
            self.attach("record", span)
            return
        clip = 0 if src is None or src.sequence else src.target
        if clip and (clip == self.clip or T.doc_of(self.ctx.engine, clip) is not None):
            if clip != self.clip:
                self.edit(clip)
            self.zero = ("source", 0, None, clip)
            if self.sought != ("source", src.frame):  # not where the panel itself just put it
                self.from_monitor = True
                self.go_to_frame(src.frame)
                self.from_monitor = False
            self.attach("source", None)
            return
        self.zero = None
        self.detach()

    def seek_monitor(self, f):
        """The Titler's frame f shown on the monitor it is edited on: its playhead moved."""
        if self.from_monitor or not self.zero or self.zero[3] != self.clip:
            return  # the monitor shows another title (or none): left as it is
        role, zero, span, _ = self.zero
        at = zero + f
        st = self.ctx._shell.monitor_states.get(role)
        if (span and not span[0] <= at < span[1]) or (st is not None and st.end and at >= st.end):
            return  # past what the monitor shows of it (a roll longer than its clip): the panel's frame alone
        self.sought = (role, at)
        try:
            e = self.ctx.engine
            e.set_monitor(role)
            e.seek_frame(at)
        except Exception as ex:  # noqa: BLE001
            self.ctx.say(f"titler: {ex}")

    def attach(self, role, span):
        """The title edited on monitor `role`'s picture too (titler_monitor.py)."""
        sh = self.ctx._shell
        tm = TM.current(sh)
        if tm is not None and tm.panel is self and tm.role == role:
            tm.span = span
            tm.refresh()
            return
        if tm is not None:
            tm.end()
        sh.titler_monitor = TM.OnMonitor(self, role, span)

    def detach(self):
        sh = self.ctx._shell
        tm = TM.current(sh)
        if tm is not None and tm.panel is self:
            tm.end()
            sh.titler_monitor = None

    def on_monitor_redraw(self):
        tm = TM.current(self.ctx._shell)
        if tm is not None and tm.panel is self and not tm.open:
            tm.refresh()

    def close(self):
        self.library.stop_hover()
        self.detach()

    def on_event(self, event):
        if self.previewing:
            return  # a preset shown on the record monitor: nothing here has changed
        if event.HasField("transport"):
            self.follow_monitors()
            if self.library.isVisible():
                self.library.refresh()
        elif event.HasField("project"):
            self.project_serial += 1
            tm = TM.current(self.ctx._shell)
            if tm is not None and tm.open:
                return  # our own drag or typing, previewed as it goes: nothing to take in
            QtCore.QTimer.singleShot(0, self.follow_monitors)
        if event.HasField("project") and self.clip and not self.keep_timer.isActive():
            doc = T.doc_of(self.ctx.engine, self.clip)
            if doc is not None and T.dumps(doc) != T.dumps(self.doc or {}):
                self.doc = doc  # changed elsewhere (undo, another machine): its file follows by the engine
                self.script_said = None
                self.fill_layers()
                self.fill_form()
                self.on_monitor_redraw()

    # Layers.

    def layer(self):
        return next((l for l in (self.doc or {}).get("layers") or [] if l.get("id") == self.layer_id), None)

    def fill_layers(self):
        self.filling = True
        self.layers.clear()
        for l in (self.doc or {}).get("layers") or []:
            label = l.get("content", "").split("\n")[0][:30] if l.get("type") == "text" else \
                (l.get("src") or "").replace("\\", "/").rsplit("/", 1)[-1] or "picture" if l.get("type") == "image" else l.get("shape", l.get("type"))
            mark = {"text": "T", "shape": "▭", "scroll": "≡", "image": "▣"}.get(l.get("type"), "•")
            self.layers.addItem(f"{mark}   {label}")
        ids = [l.get("id") for l in (self.doc or {}).get("layers") or []]
        if self.layer_id in ids:
            self.layers.setCurrentRow(ids.index(self.layer_id))
        self.filling = False

    def more_menu(self, at):
        """⋯, and a right-click with nothing of its own: a new title, and the chosen layer."""
        from editbrain_shell import menus as M
        m = M.Menu(self.ctx, "titler.layer", TX.tr("Titler"), help="panel/titler", parent=self.ctx._host, own=True)
        m.command("titler.new", TX.tr("New title"))
        m.command("titler.import_file", TX.tr("Import title file…"))
        m.sep()
        m.command("titler.delete_layer", TX.tr("Delete the chosen layer"), why=None if self.layer_id else TX.tr("no layer chosen"))
        m.exec(at)
        return True

    def layer_menu(self, pos):
        if self.layers.itemAt(pos) is None:
            return self.ctx.panel_menu(self.layers.viewport().mapToGlobal(pos))
        from editbrain_shell import menus as M
        m = M.Menu(self.ctx, "titler.layer", TX.tr("Layer"), help="panel/titler", parent=self.layers)
        m.command("titler.delete_layer", TX.tr("Delete the layer"))
        m.exec(self.layers.viewport().mapToGlobal(pos))

    def animate_chosen(self, i):
        key = self.animate.itemData(i)
        self.animate.setCurrentIndex(0)
        if key:
            self.add_animator(key)

    def row_chosen(self, row):
        if self.filling:
            return
        ls = (self.doc or {}).get("layers") or []
        if 0 <= row < len(ls):
            self.choose(ls[row].get("id"))

    def choose(self, lid):
        self.layer_id = lid
        self.fill_layers()
        self.fill_form()
        tm = TM.current(self.ctx._shell)
        if tm is not None and tm.panel is self:
            tm.draw()

    def add_text(self):
        if self.doc is None:
            return
        lid = T.unique_id(self.doc, "text")
        self.doc.setdefault("layers", []).append(T.text_layer(TX.tr("Text"), lid, y=-0.2))
        self.layer_id = lid
        self.changed()

    def add_roll(self):
        """A credit roll: a few lines to start with, rolling up two pixels a frame."""
        if self.doc is None:
            return
        lid = T.unique_id(self.doc, "roll")
        lines = [(TX.tr("DIRECTED BY"), 0.035), ("A. Director", 0.05), ("", 0.03), (TX.tr("WRITTEN BY"), 0.035), ("A. Writer", 0.05)]
        kids, y = [], 0.0
        for k, (text, size) in enumerate(lines):
            if text:
                kids.append({"type": "text", "id": f"{lid}_{k}", "content": text, "style": {"size": size, "font_weight": 700 if size < 0.04 else 400},
                             "fill": "#ffffff", "transform": {"position": [0.0, y]}})
            y -= size * 1.8
        self.doc.setdefault("layers", []).append({"type": "scroll", "id": lid, "direction": "up", "speed": {"mode": "rate", "px_per_frame": 2}, "children": kids})
        self.layer_id = lid
        self.changed()

    def add_picture(self, path=""):
        """A picture layer (a logo, a still) in the middle of the frame, a quarter of its
        height; `path` else chosen."""
        if self.doc is None:
            return
        if not path:
            path = choosers.file(self.ctx, TX.tr("A picture for the title"), None, PICTURES, over=self.root)
        if not path:
            return
        lid = T.unique_id(self.doc, "picture")
        self.doc.setdefault("layers", []).append({"type": "image", "id": lid, "src": path, "height": 0.25, "transform": {"position": [0.0, 0.0]}})
        self.layer_id = lid
        self.changed()

    def choose_picture(self):
        """Another file for the chosen picture layer."""
        l = self.layer()
        if l is None or l.get("type") != "image":
            return
        path = choosers.file(self.ctx, TX.tr("A picture for the title"), l.get("src") or None, PICTURES, over=self.root)
        if path:
            l["src"] = path
            self.fill_layers()
            self.changed()

    def add_shape(self):
        if self.doc is None:
            return
        lid = T.unique_id(self.doc, "shape")
        self.doc.setdefault("layers", []).insert(0, T.shape_layer(lid))
        self.layer_id = lid
        self.changed()

    @registry.panel_action("titler.delete_layer", "Delete the chosen layer of the title")
    def delete_layer(self):
        """The layer chosen in the Titler taken out of its title."""
        if self.doc is None or self.layer_id is None:
            return
        self.doc["layers"] = [l for l in self.doc.get("layers") or [] if l.get("id") != self.layer_id]
        ids = [l.get("id") for l in self.doc["layers"]]
        self.layer_id = ids[0] if ids else None
        self.changed()

    def add_animator(self, kind):
        """A ready-made animator on the chosen text layer, from this frame ("none": its
        animators taken off)."""
        self.animate.setCurrentIndex(0)
        if kind == "script":
            self.open_script("text")
            return
        l = self.layer()
        if not kind or l is None or l.get("type") != "text":
            if kind:
                self.ctx.tip(TX.tr("Choose a text layer to animate"), self.animate)
            return
        if kind == "none":
            l.pop("animators", None)
        else:
            l.setdefault("animators", []).append(animator(kind, self.frame))
        self.changed(refill=False)

    def render_roll(self, path="", wait=False):
        """The title written to a movie with its alpha (ProRes 4444) at the record sequence's
        size and rate (else 1920 x 1080 at 24), in the background, said as it goes and when done; `path` else
        "<title> roll.mov" in the output folder (asked, unless `wait`, for checks, which
        also waits for it). The engine draws and writes it (RenderRoll); the button says
        how far it is. Returns the path, or None if not started."""
        if self.doc is None or self.clip == 0:
            self.ctx.tip(TX.tr("Choose a Titler title first"), self.roll_button)
            return None
        try:
            name = self.ctx.engine.objects(ids=[self.clip])[0]["props"].get("editbrain.name") or TX.tr("Title")
        except Exception:  # noqa: BLE001
            name = TX.tr("Title")
        if not path and not wait:
            import os
            # Where the engine would put it, to start the asking from.
            folder = self.ctx.status().output_folder or os.path.expanduser("~")
            name = self.ctx.engine.check_file_name(TX.tr("{name} roll", name=name))["made"] or TX.tr("Title roll")
            path = choosers.file(self.ctx, TX.tr("Render roll to"), os.path.join(folder, name + ".mov"), TX.tr("QuickTime movie (*.mov)"), save=True, over=self.root)
            if not path:
                return None
        e = self.ctx.engine
        try:
            job = e.render_roll(self.clip, doc=self.doc, path=path)
        except Exception as ex:  # noqa: BLE001
            self.ctx.say(TX.tr("Render roll: {problem}", problem=ex))
            return None
        path = job["path"]
        self.roll_button.setEnabled(False)

        def look():
            """The job as it stands: its row once it has ended, else None."""
            row = e.roll_jobs(job["job"])[0]
            self.roll_button.setText(TX.tr("Rendering {percent}%", percent=row['done'] * 100 // max(1, row['total'])))
            return row if row["state"] != "rendering" else None

        def done(row):
            self.roll_button.setEnabled(True)
            self.roll_button.setText(TX.tr("Render roll…"))
            if row["state"] == "failed":
                self.ctx.say(TX.tr("Render roll: {error}", error=row['error']))
            else:
                self.ctx.say(TX.tr("Rendered the roll to {path}", path=path))

        if wait:
            row = look()
            while row is None:
                QtWidgets.QApplication.processEvents()
                QtCore.QThread.msleep(50)
                row = look()
            done(row)
            return path if row["state"] == "done" else None
        timer = QtCore.QTimer(self.root, interval=200)

        def poll():
            row = look()
            if row is not None:
                timer.stop()
                done(row)
        timer.timeout.connect(poll)
        timer.start()
        return path

    def canvas(self):
        """The record sequence's frame size (what the title is drawn at there), else 1920 x 1080."""
        try:
            m = next(m for m in self.ctx.engine.status().monitors if m.monitor == TM.ROLE_NUMBER["record"])
            if m.canvas_width and m.canvas_height:
                return (int(m.canvas_width), int(m.canvas_height))
        except Exception:  # noqa: BLE001
            pass
        return (1920, 1080)

    # Presets.

    def fill_presets(self):
        self.preset_list.clear()
        self.preset_list.addItem(TX.tr("New from preset…"), "")
        self.preset_menu.clear()
        group = None
        for p in self.ctx.engine.title_presets():
            if p["group"] != group:
                group = p["group"]
                self.preset_list.addItem(f"— {group} —", "")
                self.preset_list.model().item(self.preset_list.count() - 1).setEnabled(False)
                self.preset_menu.addSection(group)
            self.preset_list.addItem(p["title"], p["name"])
            self.preset_list.setItemData(self.preset_list.count() - 1, p["about"], QtCore.Qt.ItemDataRole.ToolTipRole)
            act = self.preset_menu.addAction(p["title"])
            act.setToolTip(p["about"])
            act.triggered.connect(lambda _=False, n=p["name"]: self.from_preset(n))

    def header(self):
        return self.tab_seg

    def show_tab(self, key):
        self.tab_seg.set_value(key)
        self.pages.setCurrentIndex(0 if key == "presets" else 1)

    def show_edit(self):
        self.show_tab("edit")

    def show_details(self, on):
        self.details.setVisible(on)
        self.details_toggle.setText(TX.tr("Layers and all settings ▾") if on else TX.tr("Layers and all settings ▸"))

    def from_preset(self, name):
        self.preset_list.setCurrentIndex(0)
        if name:
            self.ctx.run("titler.from_preset", preset=name)

    def fill_fields(self):
        """The title's preset fields (if it was made from a preset), to fill in."""
        while self.fields_form.rowCount():
            self.fields_form.removeRow(0)
        params = (self.doc or {}).get("params") or {}
        self.fields_box.setVisible(bool(params))
        self.details_toggle.setVisible(bool(params))
        if self.fields_shown_for != self.clip:  # a preset's title starts with its fields alone
            self.fields_shown_for = self.clip
            self.details_toggle.setChecked(False)
            self.show_details(not params)
        self.field_widgets = {}
        for key, p in params.items():
            v = p.get("value", p.get("default"))
            if p["type"] == "credits":
                w = QtWidgets.QPlainTextEdit(str(v or ""))
                w.setMinimumHeight(120)
                w.setToolTip(TX.tr("Role | Name for a credit, # Heading, a name alone, an empty line for a gap, [logo.png] for a picture"))
                go = CT.Button(self.ctx, TX.tr("Make the roll"), kind="primary", on_click=lambda k=key, w=w: self.set_field(k, w.toPlainText()), key=False)
                logo = CT.Button(self.ctx, TX.tr("Add a logo…"), kind="ghost", on_click=lambda w=w: self.credits_logo(w), key=False)
                logo.setToolTip(TX.tr("A picture between the credits, where the cursor is: a line [path/to/logo.png]"))
                imp = CT.Button(self.ctx, TX.tr("Import…"), kind="ghost", on_click=lambda k=key, w=w: self.import_credits(k, w), key=False)
                imp.setToolTip(TX.tr("Credits from a text file (lines as here) or a CSV file (role, name a row)"))
                box = QtWidgets.QWidget()
                bl = QtWidgets.QVBoxLayout(box)
                bl.setContentsMargins(0, 0, 0, 0)
                bl.addWidget(w)
                buttons = QtWidgets.QHBoxLayout()
                buttons.setSpacing(4)
                buttons.addWidget(imp)
                buttons.addWidget(logo)
                buttons.addStretch(1)
                buttons.addWidget(go)
                bl.addLayout(buttons)
                self.fields_form.addRow(p.get("label", key), box)
            elif p["type"] == "speed":
                w = QtWidgets.QSpinBox()
                w.setRange(1, 600)
                w.setValue(int(round(float(v or 1))))
                w.setSuffix(" frames")
                w.editingFinished.connect(lambda k=key, w=w: self.set_field(k, w.value()))
                self.fields_form.addRow(p.get("label", key), w)
            elif p["type"] == "color":
                w = Swatch(TX.tr("Its color: click to choose"))
                w.set_colour(str(v or "#ffffff"))
                w.changed.connect(lambda k=key, w=w: self.set_field(k, w.colour))
                self.fields_form.addRow(p.get("label", key), w)
            else:
                w = QtWidgets.QLineEdit(str(v or ""))
                w.editingFinished.connect(lambda k=key, w=w: self.set_field(k, w.text()))
                self.fields_form.addRow(p.get("label", key), w)
            self.field_widgets[key] = w

    def credits_logo(self, editor):
        """A picture line ([path]) in credits editor `editor`, where its cursor is."""
        path = choosers.file(self.ctx, TX.tr("A logo for the credits"), None, PICTURES, over=self.root)
        if not path:
            return
        c = editor.textCursor()
        c.movePosition(QtGui.QTextCursor.MoveOperation.StartOfBlock)
        c.insertText(f"[{path}]\n")
        editor.setTextCursor(c)

    def import_credits(self, key, editor, path=""):
        """Credits field `key` from a text or CSV file (the engine reads it: GetCredits),
        the roll made from them."""
        if not path:
            path = choosers.file(self.ctx, TX.tr("Credits from a file"), None, TX.tr("Credits (*.txt *.csv *.tsv);;All files (*)"), over=self.root)
        if not path:
            return
        try:
            text = self.ctx.engine.credits_from_file(path)
        except Exception as ex:  # noqa: BLE001
            self.ctx.tip(TX.tr("Couldn't read it: {problem}", problem=ex), editor)
            return
        editor.setPlainText(text)
        self.set_field(key, text)

    def set_field(self, key, value):
        if self.doc is None:
            return
        p = (self.doc.get("params") or {}).get(key)
        if p is None or p.get("value") == value:
            return
        try:
            self.doc = self.ctx.engine.titler("fill", self.doc, values={key: value})
        except Exception as ex:  # noqa: BLE001  (a color that is none: said)
            self.ctx.tip(str(ex), self.field_widgets.get(key))
            return
        self.changed()

    def save_preset(self):
        if self.doc is None:
            return None
        name, ok = QtWidgets.QInputDialog.getText(self.root, TX.tr("Save as preset"), TX.tr("Name the preset:"), text=(self.doc.get("preset") or {}).get("title") or TX.tr("My title"))
        if not ok or not name.strip():
            return None
        kept = self.ctx.engine.save_title_preset(name.strip(), doc=self.doc)
        self.fill_presets()
        self.ctx.say(TX.tr("Saved the preset {title}", title=kept['title']))
        return kept["path"]

    def describe(self):
        """The Assistant opened, its box started with a request for a title."""
        self.ctx.run("window.assistant")
        sh = self.ctx._shell
        h = next((h for h in sh.widgets.values() if h.panel["kind"] == "assistant"), None)
        a = getattr(h, "instance", None)
        if a is not None and hasattr(a, "box"):
            if not a.box.text().strip():
                a.box.setText(TX.tr("Make a title: "))
            a.box.setFocus()

    def scripted(self, layer):
        """The chosen text layer's scripted animator, if it has one."""
        return next((an for an in (layer or {}).get("animators") or [] if "script" in an), None)

    def open_script(self, kind):
        """The script editor for the chosen text layer's script or the title's."""
        if self.doc is None:
            return None
        if kind == "text":
            l = self.layer()
            if l is None or l.get("type") != "text":
                self.ctx.tip(TX.tr("Choose a text layer to give it a script"), self.animate)
                return None
            an = self.scripted(l)
            code = (an or {}).get("script", {}).get("code") or self.script_examples("text")["Wave"]
            unit = (an or {}).get("unit", "chars")
        else:
            code = (self.doc.get("script") or {}).get("code") or self.script_examples("title")["Slide in each layer"]
            unit = "chars"
        self.script_dialog = ScriptDialog(self, kind, code, unit)
        self.script_dialog.show()
        return self.script_dialog

    def script_examples(self, kind):
        """The examples a script starts from, by name ("text" or "title" scripts)."""
        return dict(self.ctx.engine.titler("script_examples")[kind])

    def script_info(self):
        """What the engine says of the title's scripts: whether it has any, how many wait
        for the person, the frames they run over and the rate. Asked again once the
        title changes."""
        if getattr(self, "script_said", None) is None:
            try:
                self.script_said = self.ctx.engine.titler("scripts", self.doc or {}, clip=self.clip)
            except Exception:  # noqa: BLE001
                return {"has": False, "held": 0, "length": 240, "fps": 24.0}
        return self.script_said

    def script_length(self):
        """The frames a script runs over: the title's length, else its clip's."""
        return int(self.script_info()["length"])

    def run_scripts(self, force=False):
        """The title's scripts run where they changed; the first that failed, else False."""
        import time
        t0 = time.perf_counter()
        ran = self.ctx.engine.run_title_scripts(self.doc, clip=self.clip, force=force)
        self.doc, self.script_said = ran["doc"], None
        self.last_bake_ms = (time.perf_counter() - t0) * 1000
        return ScriptFailure(ran["errors"][0]) if ran["errors"] else False

    def set_script(self, kind, code, unit="chars"):
        """The chosen text layer's script (`kind` "text") or the title's set to `code`
        ("" takes it off) and run; None if there is no text layer to put it on, else what
        run_scripts says."""
        if self.doc is None:
            return None
        if kind == "text":
            l = self.layer()
            if l is None or l.get("type") != "text":
                return None
            an = self.scripted(l)
            if not code:
                if an is not None:
                    l["animators"].remove(an)
            else:
                if an is None:
                    an = {"name": TX.tr("Script")}
                    l.setdefault("animators", []).append(an)
                an["unit"], an["script"] = unit, {"code": code}
                an.pop("baked", None)
        else:
            if code:
                self.doc["script"] = {"code": code}
            else:
                self.doc.pop("script", None)
        err = self.run_scripts(force=True)
        self.changed(refill=False)
        self.keep_now()
        return err


    # Properties.

    def make_form(self):
        self.key_buttons = {}
        self.headings = {}
        self.form.setLabelAlignment(QtCore.Qt.AlignmentFlag.AlignLeft | QtCore.Qt.AlignmentFlag.AlignVCenter)
        self.form.setVerticalSpacing(5)

        def label(text):
            lab = QtWidgets.QLabel(text)
            lab.setMinimumWidth(LABEL_W)
            CT.dim(lab)
            return lab

        def row(keys, text, widgets, tip=""):
            """One row: `widgets` for the fields `keys`, then a key circle if the first can move."""
            r = QtWidgets.QWidget()
            rl = QtWidgets.QHBoxLayout(r)
            rl.setContentsMargins(0, 0, 0, 0)
            rl.setSpacing(6)
            for w in widgets:
                rl.addWidget(w)
            if keys[0] in KEYED:
                b = KeyButton(key_colour(KEYED[keys[0]]))
                b.setToolTip(TX.tr("A keyframe here, at this frame (again: none)"))
                b.clicked.connect(lambda _=False, k=keys[0]: self.toggle_key(k))
                rl.addWidget(b)
                for k in keys:
                    if KEYED.get(k) == KEYED[keys[0]] or k == keys[0]:
                        self.key_buttons[k] = b
            rl.addStretch(1)
            lab = label(text)
            if tip:
                lab.setToolTip(tip)
                r.setToolTip(tip)
            self.form.addRow(lab, r)
            for k in keys:
                self.rows[k] = r

        def num(key, lo, hi, step, dec=3, width=NUM_W, percent=False, suffix=""):
            w = PercentSpin() if percent else QtWidgets.QDoubleSpinBox()
            w.setRange(lo, hi)
            w.setSingleStep(step)
            w.setDecimals(dec)
            if suffix:
                w.setSuffix(suffix)
            w.setFixedWidth(width)
            w.valueChanged.connect(lambda _=None, k=key: self.field_changed(k))
            self.fields[key] = w
            return w

        def combo(key, items, editable=False, width=FIELD_W):
            w = QtWidgets.QComboBox()
            w.setEditable(editable)
            w.addItems(items)
            w.setFixedWidth(width)
            w.currentTextChanged.connect(lambda _=None, k=key: self.field_changed(k))
            self.fields[key] = w
            return w

        def swatch(key, tip):
            w = Swatch(tip)
            w.changed.connect(lambda k=key: self.field_changed(k))
            self.fields[key] = w
            return w

        def heading(key, text):
            h = QtWidgets.QLabel(text.upper())
            CT.heading(h, self.ctx.theme)
            h.setContentsMargins(0, 8, 0, 0)
            self.form.addRow(h)
            self.headings[key] = h

        heading("text", TX.tr("Text"))
        text = QtWidgets.QPlainTextEdit()
        text.setMaximumHeight(64)
        text.setFixedWidth(FIELD_W + NUM_W // 2)
        text.textChanged.connect(lambda: self.field_changed("content"))
        self.fields["content"] = text
        self.form.addRow(label(TX.tr("Text")), text)
        self.rows["content"] = text
        try:
            fams = [f for f, _ in self.ctx.engine.titler("fonts") or []]
        except Exception:  # noqa: BLE001
            fams = ["Inter"]  # not text
        row(["font_family"], TX.tr("Font"), [combo("font_family", fams, editable=True)])
        row(["font_weight", "font_style"], TX.tr("Weight"), [num("font_weight", 100, 900, 100, 0), combo("font_style", ["normal", "italic"], width=NUM_W)])
        row(["size"], TX.tr("Size"), [num("size", 0.005, 1.0, 0.005, 1, percent=True)], TX.tr("Its height as a part of the frame's"))
        row(["tracking"], TX.tr("Tracking"), [num("tracking", -0.5, 2.0, 0.01, 2)])
        row(["leading", "align"], TX.tr("Lines"), [num("leading", 0.5, 4.0, 0.05, 2, suffix="×"), combo("align", ["center", "left", "right", "justify"], width=NUM_W)],
            TX.tr("Line spacing, and how the lines line up"))
        row(["box"], TX.tr("Wrap"), [num("box", 0.0, 3.0, 0.05, 2)], TX.tr("The width lines wrap at, in frame heights (0: they don't)"))
        row(["case"], TX.tr("Case"), [combo("case", ["none", "upper", "lower", "title"], width=NUM_W)])
        path_shape = combo("path_shape", [TX.tr(t) for _, t in PATH_SHAPES], width=NUM_W + 24)
        row(["path_shape"], TX.tr("Path"), [path_shape], TX.tr("The letters along a line: straight, an arc, round a circle, or a path of your own (SVG path data)"))
        row(["path_amount", "path_at"], TX.tr("Bend"), [num("path_amount", -2.0, 2.0, 0.01, 3, width=NUM_W + 8), num("path_at", 0.0, 1.0, 0.05, 0, percent=True)],
            TX.tr("How far the arc bends (below its ends if less than 0), or the circle's radius; then where along it the text sits"))
        flip = CT.Toggle(self.ctx, TX.tr("Flip"), on_change=lambda _=False: self.field_changed("path_flip"))
        self.fields["path_flip"] = flip
        row(["path_flip"], "", [flip], TX.tr("The letters on the path's other side, running back along it"))
        pd = QtWidgets.QLineEdit()
        pd.setFixedWidth(FIELD_W + NUM_W // 2)
        pd.setPlaceholderText("M -0.4 0 C -0.2 0.3 0.2 0.3 0.4 0")
        pd.editingFinished.connect(lambda: self.field_changed("path_d"))
        self.fields["path_d"] = pd
        row(["path_d"], TX.tr("Path data"), [pd], TX.tr("SVG path data in frame heights, y up, the frame's middle at 0 0 (M L H V C Q Z)"))
        heading("look", TX.tr("Look"))
        row(["fill", "fill_kind"], TX.tr("Fill"), [swatch("fill", TX.tr("Its color: click to choose (a gradient's first)")), combo("fill_kind", [TX.tr("Solid"), TX.tr("Gradient")], width=NUM_W + 8)])
        row(["fill2", "fill_angle", "fill_per"], TX.tr("Gradient"), [swatch("fill2", TX.tr("The gradient's last color")), num("fill_angle", -180.0, 180.0, 15.0, 0, suffix="°"),
                                                               combo("fill_per", [TX.tr(t) for _, t in GRADIENT_PER], width=NUM_W + 24)],
            TX.tr("The gradient's last color, its direction (0°: left to right, 90°: bottom to top), and across what: the whole text or each letter, word or line"))
        row(["stroke_width", "stroke", "stroke_align"], TX.tr("Outline"),
            [swatch("stroke", TX.tr("The outline's color")), num("stroke_width", 0.0, 0.05, 0.001, 2, percent=True),
             combo("stroke_align", ["outside", "center", "inside"], width=NUM_W)], TX.tr("The outline's color, width (a part of the frame's height; 0: none) and where it sits"))
        row(["shadow_opacity", "shadow_blur"], TX.tr("Shadow"), [num("shadow_opacity", 0.0, 1.0, 0.1, 0, percent=True), num("shadow_blur", 0.0, 0.1, 0.002, 2, percent=True)],
            TX.tr("The shadow's strength (0: none) and softness (a part of the frame's height)"))
        heading("place", TX.tr("Place"))
        row(["x", "y"], TX.tr("Position"), [num("x", -2.0, 2.0, 0.01, 3, width=NUM_W + 8), num("y", -1.0, 1.0, 0.01, 3, width=NUM_W + 8)],
            TX.tr("Across and up, in frame heights from the middle"))
        row(["scale"], TX.tr("Scale"), [num("scale", 0.05, 10.0, 0.05, 0, percent=True)])
        row(["rotation"], TX.tr("Rotation"), [num("rotation", -360.0, 360.0, 1.0, 1, suffix="°")])
        row(["opacity"], TX.tr("Opacity"), [num("opacity", 0.0, 1.0, 0.05, 0, percent=True)])
        row(["anchor"], TX.tr("Anchor"), [combo("anchor", ANCHORS, width=NUM_W + 24)])
        heading("shape", TX.tr("Shape"))
        row(["shape_w", "shape_h"], TX.tr("Size"), [num("shape_w", 0.0, 3.0, 0.01, 3, width=NUM_W + 8), num("shape_h", 0.0, 2.0, 0.01, 3, width=NUM_W + 8)],
            TX.tr("Width and height, in frame heights"))
        row(["radius"], TX.tr("Corners"), [num("radius", 0.0, 0.5, 0.005, 3)])
        heading("picture", TX.tr("Picture"))
        src = QtWidgets.QLineEdit()
        src.setReadOnly(True)
        src.setFixedWidth(FIELD_W)
        self.fields["picture_src"] = src
        pick = CT.Button(self.ctx, TX.tr("Choose…"), kind="ghost", on_click=self.choose_picture, key=False)
        row(["picture_src"], TX.tr("File"), [src, pick], TX.tr("The picture's file: PNG, JPEG or SVG (an SVG stays sharp at any size)"))
        row(["picture_h"], TX.tr("Height"), [num("picture_h", 0.005, 2.0, 0.01, 1, percent=True)], TX.tr("Its height as a part of the frame's; its width follows"))
        heading("animate", TX.tr("Animate"))
        self.animate.setFixedWidth(FIELD_W + NUM_W // 2)
        self.form.addRow(label(""), self.animate)

    def fill_form(self):
        l = self.layer()
        self.filling = True
        try:
            text_only = ("content", "font_family", "font_weight", "font_style", "size", "tracking", "leading", "align", "box", "case")
            shape_only = ("shape_w", "shape_h", "radius")
            picture_only = ("picture_src", "picture_h")
            text_only = text_only + ("path_shape", "path_amount", "path_at", "path_flip", "path_d", "fill_per")
            look = ("fill", "fill_kind", "fill2", "fill_angle", "fill_per", "stroke", "stroke_width", "stroke_align", "shadow_opacity", "shadow_blur")
            fill_now = (l or {}).get("fill")
            gradient = isinstance(fill_now, dict) and fill_now.get("type") in ("linear", "radial")
            op = (l or {}).get("on_path") or {}
            shape_now = (op.get("shape") or "custom") if op else "straight"
            kind = l.get("type") if l is not None else None
            for k, w in self.fields.items():
                holder = self.rows.get(k, w)
                lab = self.form.labelForField(holder)
                show = l is not None and not (k in text_only and kind != "text") and not (k in shape_only and kind != "shape") \
                    and not (k in picture_only and kind != "image") and not (k in look and kind == "image") \
                    and not (k in ("fill2", "fill_angle", "fill_per") and not gradient) \
                    and not (k in ("path_amount", "path_at", "path_flip") and shape_now == "straight") and not (k == "path_d" and shape_now != "custom")
                holder.setVisible(show)
                if lab is not None:
                    lab.setVisible(show)
            for k, h in self.headings.items():
                h.setVisible(l is not None and not (k in ("text", "animate") and kind != "text") and not (k == "shape" and kind != "shape")
                             and not (k == "picture" and kind != "image") and not (k == "look" and kind == "image"))
            self.animate.setVisible(l is not None and l.get("type") == "text")
            lab = self.form.labelForField(self.animate)
            if lab is not None:
                lab.setVisible(self.animate.isVisibleTo(self.root))
            if l is None:
                return
            keys = l.get("keyframes") or {}
            for k, b in self.key_buttons.items():
                ks = keys.get(KEYED[k]) or []
                b.on_key = any(x.get("t") == self.frame for x in ks)
                b.has_keys = bool(ks)
                b.update()
            l = self.layer_at() or l  # what it is at this frame
            st, pa, tr = l.get("style") or {}, l.get("paragraph") or {}, l.get("transform") or {}
            stroke, shadow, geo = l.get("stroke") or {}, l.get("shadow") or {}, l.get("geometry") or {}
            vals = {"content": l.get("content", ""), "font_family": st.get("font_family", "Inter"), "font_weight": st.get("font_weight", 400),
                    "font_style": st.get("font_style", "normal"), "size": st.get("size", 0.06), "tracking": st.get("tracking", 0.0),
                    "leading": st.get("leading", 1.2), "align": pa.get("align", "center"), "box": pa.get("box") or 0.0, "case": st.get("case", "none"),
                    "fill": hex_of(l.get("fill", "#ffffff")), "stroke": hex_of(stroke.get("paint", "#000000")), "stroke_width": stroke.get("width", 0.0),
                    "stroke_align": stroke.get("align", "outside"), "shadow_opacity": shadow.get("opacity", 0.0) if shadow else 0.0,
                    "shadow_blur": shadow.get("blur", 0.006), "x": (tr.get("position") or [0, 0])[0], "y": (tr.get("position") or [0, 0])[1],
                    "scale": (tr.get("scale") or [1, 1])[0], "rotation": tr.get("rotation", 0.0), "opacity": tr.get("opacity", 1.0),
                    "anchor": tr.get("anchor", "center") if isinstance(tr.get("anchor", "center"), str) else "center",
                    "shape_w": (geo.get("size") or [0, 0])[0], "shape_h": (geo.get("size") or [0, 0])[1], "radius": geo.get("radius", 0.0),
                    "picture_src": l.get("src", ""), "picture_h": l.get("height") or 0.25}
            op = l.get("on_path") or {}
            shape = (op.get("shape") or "custom") if op else "straight"
            vals.update({"path_shape": TX.tr(dict(PATH_SHAPES)[shape]), "path_amount": op.get("amount", 0.25 if shape == "circle" else 0.2),
                         "path_at": op.get("at", 0.25 if shape == "circle" else 0.5), "path_d": op.get("d", "")})
            fl = l.get("fill")
            if isinstance(fl, dict) and fl.get("type") in ("linear", "radial"):
                fr, to = fl.get("from") or [0, 0.5], fl.get("to") or [1, 0.5]
                vals.update({"fill_kind": TX.tr("Gradient"), "fill2": hex_of(((fl.get("stops") or [{}])[-1]).get("color")),
                             "fill_angle": round(math.degrees(math.atan2(to[1] - fr[1], to[0] - fr[0]))), "fill_per": TX.tr(dict(GRADIENT_PER)[fl.get("per", "") if fl.get("per", "") in dict(GRADIENT_PER) else ""])})
            else:
                vals.update({"fill_kind": TX.tr("Solid"), "fill2": hex_of(None), "fill_angle": 0.0, "fill_per": TX.tr("Whole text")})
            self.fields["path_flip"].setChecked(bool(op.get("flip")))
            for k, v in vals.items():
                w = self.fields[k]
                if isinstance(w, Swatch):
                    w.set_colour(str(v))
                elif isinstance(w, QtWidgets.QPlainTextEdit):
                    if w.toPlainText() != v:
                        w.setPlainText(v)
                elif isinstance(w, QtWidgets.QLineEdit):
                    w.setText(str(v))
                elif isinstance(w, QtWidgets.QDoubleSpinBox):
                    w.setValue(float(v))
                elif isinstance(w, QtWidgets.QComboBox):
                    w.setCurrentText(str(v))
        finally:
            self.filling = False

    def set_gradient(self, l, key, v):
        """Layer `l`'s fill made a gradient (or solid again) or one of its settings changed:
        two colors, a direction, across the whole text or each letter, word or line."""
        cur = l.get("fill")
        first = hex_of(cur)
        if key == "fill_kind":
            if v == TX.tr("Solid"):
                l["fill"] = first
                self.fill_form()
                return
            if isinstance(cur, dict) and cur.get("stops"):
                return
            l["fill"] = {"type": "linear", "from": [0.0, 0.5], "to": [1.0, 0.5], "stops": [{"at": 0.0, "color": first}, {"at": 1.0, "color": QtGui.QColor(first[:7]).darker(170).name()}]}
            self.fill_form()
            return
        if not (isinstance(cur, dict) and cur.get("stops")):
            return
        if key == "fill2" and QtGui.QColor.isValidColorName(v[:7] if v.startswith("#") else v):
            cur["stops"][-1]["color"] = v
        elif key == "fill_angle":
            a = math.radians(v)
            cur["from"] = [round(0.5 - 0.5 * math.cos(a), 4), round(0.5 - 0.5 * math.sin(a), 4)]
            cur["to"] = [round(0.5 + 0.5 * math.cos(a), 4), round(0.5 + 0.5 * math.sin(a), 4)]
        elif key == "fill_per":
            per = {TX.tr(t): k for k, t in GRADIENT_PER}.get(v, "")
            if per:
                cur["per"] = per
            else:
                cur.pop("per", None)

    def set_path(self, l, key, v):
        """Text layer `l` set along a path (or straight again): an arc bent so far, a circle
        of a radius, or path data of the person's own; where along it, which side."""
        op = dict(l.get("on_path") or {})
        shape = (op.get("shape") or "custom") if op else "straight"
        if key == "path_shape":
            shape = {TX.tr(t): k for k, t in PATH_SHAPES}.get(v, "straight")
            if shape == "straight":
                l.pop("on_path", None)
                self.fill_form()
                return
            op["amount"] = 0.25 if shape == "circle" else 0.2
            op["at"] = 0.25 if shape == "circle" else 0.5
            if shape == "custom":
                op.pop("amount", None)
                op["d"] = op.get("d") or arc_d(0.2)
        elif key == "path_amount":
            op["amount"] = v
        elif key == "path_at":
            op["at"] = v
        elif key == "path_flip":
            if v:
                op["flip"] = True
            else:
                op.pop("flip", None)
        elif key == "path_d":
            if not v.strip():
                return
            op["d"] = v.strip()
            shape = "custom"
        if shape == "straight":
            return
        if shape == "arc":
            op["d"] = arc_d(op.get("amount", 0.2))
        elif shape == "circle":
            op["d"] = circle_d(max(0.01, abs(op.get("amount", 0.25))))
        if shape == "custom":
            op.pop("shape", None)
            op.pop("amount", None)
        else:
            op["shape"] = shape
        l["on_path"] = op
        if key == "path_shape":
            self.fill_form()

    def field_changed(self, key):
        if self.filling or self.doc is None:
            return
        l = self.layer()
        if l is None:
            return
        w = self.fields[key]
        v = w.colour if isinstance(w, Swatch) else w.toPlainText() if isinstance(w, QtWidgets.QPlainTextEdit) else w.text() if isinstance(w, QtWidgets.QLineEdit) else \
            w.value() if isinstance(w, QtWidgets.QDoubleSpinBox) else w.currentText()
        if key in KEYED and (l.get("keyframes") or {}).get(KEYED[key]):
            self.set_key(key, v)
            return
        st = l.setdefault("style", {})
        tr = l.setdefault("transform", {})
        if key == "content":
            l["content"] = v
        elif key in ("font_family", "font_style", "size", "tracking", "leading", "case"):
            st[key] = v
        elif key == "font_weight":
            st[key] = int(v)
        elif key == "align":
            l.setdefault("paragraph", {})["align"] = v
        elif key == "box":
            if v > 0:
                l.setdefault("paragraph", {})["box"] = v
            else:
                l.setdefault("paragraph", {}).pop("box", None)
        elif key == "fill" and isinstance(l.get("fill"), dict) and l["fill"].get("stops"):
            if QtGui.QColor.isValidColorName(v[:7] if v.startswith("#") else v):
                l["fill"]["stops"][0]["color"] = v
        elif key == "fill":
            if QtGui.QColor.isValidColorName(v[:7] if v.startswith("#") else v):
                l["fill"] = v
        elif key in ("fill_kind", "fill2", "fill_angle", "fill_per"):
            self.set_gradient(l, key, v)
        elif key in ("path_shape", "path_amount", "path_at", "path_flip", "path_d"):
            if key == "path_flip":
                v = self.fields["path_flip"].isChecked()
            self.set_path(l, key, v)
        elif key in ("stroke", "stroke_width", "stroke_align"):
            s = l.setdefault("stroke", {"paint": "#000000", "width": 0.0, "align": "outside"})
            if key == "stroke" and QtGui.QColor.isValidColorName(v[:7] if v.startswith("#") else v):
                s["paint"] = v
            elif key == "stroke_width":
                s["width"] = v
            elif key == "stroke_align":
                s["align"] = v
            if not s.get("width"):
                l.pop("stroke", None)
        elif key in ("shadow_opacity", "shadow_blur"):
            if key == "shadow_opacity" and v <= 0:
                l.pop("shadow", None)
            else:
                sh = l.setdefault("shadow", {"offset": [0.003, -0.003], "blur": 0.006, "opacity": 0.5})
                sh["opacity" if key == "shadow_opacity" else "blur"] = v
        elif key in ("x", "y"):
            pos = list(tr.get("position") or [0.0, 0.0])
            pos[0 if key == "x" else 1] = v
            tr["position"] = pos
        elif key == "scale":
            tr["scale"] = [v, v]
        elif key in ("rotation", "opacity"):
            tr[key] = v
        elif key == "anchor":
            self.set_anchor(v)
            return
        elif key == "picture_h":
            l["height"] = v
        elif key == "picture_src":
            return
        elif key in ("shape_w", "shape_h", "radius"):
            g = l.setdefault("geometry", {})
            if key == "radius":
                g["radius"] = v
            else:
                size = list(g.get("size") or [0.0, 0.0])
                size[0 if key == "shape_w" else 1] = v
                g["size"] = size
        if key == "content":
            self.fill_layers()
        self.changed(refill=False)

    # Keyframes (phase 2): the frame shown, a key set or taken off by a property's key circle,
    # a keyed property's field setting its key at this frame.

    def frames(self):
        last = 0
        for l in (self.doc or {}).get("layers") or []:
            for ks in (l.get("keyframes") or {}).values():
                last = max([last] + [k.get("t", 0) for k in ks])
        if any(l.get("type") == "scroll" for l in (self.doc or {}).get("layers") or []):
            try:
                w, h = self.canvas()
                last = max([last] + [p["frames"] for p in self.ctx.engine.titler("scroll", self.doc, width=w, height=h) or []])
            except Exception:  # noqa: BLE001
                pass
        if self.script_info()["has"]:
            last = max(last, self.script_length())
        return int(max(last + 24, (self.doc or {}).get("duration_frames") or 0, 48))

    def slider_moved(self, v):
        by_hand, self.slider_by_hand = self.slider_by_hand or self.frame_slider.isSliderDown(), False
        self.go_to_frame(v, seek=by_hand)

    def go_to_frame(self, f, seek=False):
        """The Titler at the title's frame f; with seek (the frame strip or slider moved by
        hand) the monitor it is edited on goes there too."""
        f = max(0, int(f))
        if f == self.frame and self.frame_slider.value() == f:
            return
        self.frame = f
        self.frame_slider.blockSignals(True)
        self.frame_slider.setRange(0, self.frames())
        self.frame_slider.setValue(f)
        self.frame_slider.blockSignals(False)
        self.frame_label.setText(TX.tr("Frame {frame}", frame=f))
        if seek:
            self.seek_monitor(f)
        self.fill_form()
        self.strip.update()
        self.on_monitor_redraw()

    def layer_at(self):
        """The chosen layer as it is at this frame (its keyframes applied)."""
        if self.doc is None or self.layer_id is None:
            return None
        l = self.layer()
        if not (l or {}).get("keyframes"):
            return l
        try:
            at = self.ctx.engine.titler("at", self.doc, frame=self.frame)
        except Exception:  # noqa: BLE001
            return l
        return next((x for x in (at or {}).get("layers") or [] if x.get("id") == self.layer_id), l)

    def value_for(self, key, v, now):
        """The property's whole value with field `key` set to `v`, the rest as it is now."""
        path = KEYED[key]
        cur = get_path(now, path)
        if key in ("x", "y"):
            pos = list(cur or [0.0, 0.0])
            pos[0 if key == "x" else 1] = v
            return pos
        if key == "scale":
            return [v, v]
        if key in ("shape_w", "shape_h"):
            size = list(cur or [0.0, 0.0])
            size[0 if key == "shape_w" else 1] = v
            return size
        return v

    def set_key(self, key, v):
        l = self.layer()
        if l is None:
            return
        path = KEYED[key]
        now = self.layer_at() or l
        val = self.value_for(key, v, now)
        ks = [k for k in (l.setdefault("keyframes", {}).get(path) or []) if k.get("t") != self.frame]
        ks.append({"t": self.frame, "v": val})
        l["keyframes"][path] = sorted(ks, key=lambda k: k.get("t", 0))
        self.strip.update()
        self.changed(refill=False)

    def toggle_key(self, key):
        """A key for the property at this frame, at its value now; there already, taken off."""
        l = self.layer()
        if l is None:
            return
        path = KEYED[key]
        ks = list((l.get("keyframes") or {}).get(path) or [])
        if any(k.get("t") == self.frame for k in ks):
            ks = [k for k in ks if k.get("t") != self.frame]
        else:
            now = self.layer_at() or l
            cur = get_path(now, path)
            if cur is None:
                cur = {"transform.opacity": 1.0, "transform.rotation": 0.0, "transform.scale": [1.0, 1.0], "transform.position": [0.0, 0.0]}.get(path, 0.0)
            ks.append({"t": self.frame, "v": cur})
        kf = l.setdefault("keyframes", {})
        if ks:
            kf[path] = sorted(ks, key=lambda k: k.get("t", 0))
        else:
            kf.pop(path, None)
            if not kf:
                l.pop("keyframes", None)
        self.fill_form()
        self.strip.updateGeometry()
        self.strip.update()
        self.changed(refill=False)

    def move_key(self, path, i, t):
        """Key i of `path` moved to frame t (not onto another): its new place."""
        l = self.layer()
        ks = (l or {}).get("keyframes", {}).get(path) or []
        if not (0 <= i < len(ks)) or any(k.get("t") == t for j, k in enumerate(ks) if j != i):
            return path, i
        ks[i]["t"] = t
        ks.sort(key=lambda k: k.get("t", 0))
        self.strip.update()
        self.changed(refill=False, keep=False)
        return path, next(j for j, k in enumerate(ks) if k.get("t") == t)

    def set_ease(self, path, i, ease):
        l = self.layer()
        ks = (l or {}).get("keyframes", {}).get(path) or []
        if 0 <= i < len(ks):
            if ease == "linear":
                ks[i].pop("ease", None)
            else:
                ks[i]["ease"] = ease
            self.changed(refill=False)

    # Changes: drawn at once, kept on the title clip after a pause (one undo step).

    def set_transform(self, t, live=False):
        l = self.layer()
        if l is None:
            return
        kf = l.get("keyframes") or {}
        for path, val in (("transform.position", t.get("position")), ("transform.scale", t.get("scale")), ("transform.rotation", t.get("rotation"))):
            if kf.get(path) and val is not None:
                # Keyed: the drag sets its key at this frame, the rest of it unchanged.
                ks = [k for k in kf[path] if k.get("t") != self.frame] + [{"t": self.frame, "v": val}]
                kf[path] = sorted(ks, key=lambda k: k.get("t", 0))
                t = dict(t)
                t[path.split(".")[1]] = (l.get("transform") or {}).get(path.split(".")[1], val)
        l["transform"] = t
        self.fill_form()
        self.changed(refill=False, keep=not live)

    def set_anchor(self, name):
        """The chosen layer's anchor moved to `name`; the engine moves its position to
        make up for it, so the title doesn't move."""
        if self.doc is None or self.layer_id is None:
            return
        try:
            self.doc = self.ctx.engine.titler("set_anchor", self.doc, layer=self.layer_id, anchor=name)
        except Exception as ex:  # noqa: BLE001
            self.ctx.say(f"titler: {ex}")
            return
        self.fill_form()
        self.changed(refill=False)

    def changed(self, refill=True, keep=True):
        self.script_said = None
        if refill:
            self.fill_layers()
            self.fill_form()
        self.redraw_timer.start()
        if keep:
            self.keep_timer.start()

    def keep_now(self):
        self.keep_timer.stop()
        if not self.clip or self.doc is None:
            return
        tm = TM.current(self.ctx._shell)
        if (tm is not None and tm.open) or self.library.previewing:
            self.keep_timer.start()  # a preview of ours is open: kept once it has ended
            return
        if self.script_info()["has"]:
            try:
                err = self.run_scripts()
            except Exception as ex:  # noqa: BLE001
                err = ex
            if err:
                self.ctx.say(f"titler: {err}")
        try:
            # The engine sets the clip's document where it differs, gives a title from
            # before files its file with this edit, and has the file follow.
            self.ctx.engine.keep_title(self.clip, self.doc)
        except Exception as ex:  # noqa: BLE001
            self.ctx.say(f"titler: {ex}")
