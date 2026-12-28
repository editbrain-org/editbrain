"""The Title panel: the title being edited, its text and look. A tab beside Bins, opened
when a title is made (Ctrl+T) or double-clicked, in the timeline or a bin.

The text box types like the picture does: Enter ends typing (Shift+Enter a new line),
Esc puts the text back. Below it the look, for the whole title: font, bold and italic,
size, color, opacity, alignment and line spacing; where it is (position, scale,
rotation and the anchor it turns about, as the handles on the picture set them); its
drop shadow, outline and the box behind it; and the whole title's opacity. Each change
is one undo step. Done (or Esc) stops editing."""

from PySide6 import QtCore, QtGui, QtWidgets

from editbrain import registry
from editbrain import text as TX
from editbrain_shell import generated as GE
from editbrain_shell import help as H
from editbrain_shell import menus as M
from editbrain_shell import titles as TI

ALIGNS = [("left", TX.tr_later("Left")), ("centre", TX.tr_later("Center")), ("right", TX.tr_later("Right"))]


def nested(path, value):
    """{"a": {"b": value}} from "a.b"."""
    out = value
    for k in reversed(path.split(".")):
        out = {k: out}
    return out


def got(title, path):
    v = title
    for k in path.split("."):
        v = v[k]
    return v


class TextBox(QtWidgets.QPlainTextEdit):
    """The title's text: typed like the picture, Enter ending it."""

    def __init__(self, owner):
        super().__init__()
        self.owner = owner
        self.setTabChangesFocus(True)
        self.setFixedHeight(84)
        self.setFocusPolicy(QtCore.Qt.FocusPolicy.ClickFocus)
        self.textChanged.connect(self.typed)

    def editing(self):
        return self.owner.editing()

    def typed(self):
        ed = self.editing()
        if ed is None or self.owner.filling:
            return
        c = self.textCursor()
        try:
            ed.set_text(self.toPlainText(), c.position(), c.anchor())
        except Exception as ex:  # noqa: BLE001
            self.owner.ctx.say(f"title: {ex}")

    def keyPressEvent(self, e):
        K, M = QtCore.Qt.Key, QtCore.Qt.KeyboardModifier
        ed = self.editing()
        if e.key() in (K.Key_Return, K.Key_Enter):
            if e.modifiers() & M.ShiftModifier:
                self.insertPlainText("\n")
            else:
                self.clearFocus()  # typing ends, kept
            return
        if e.key() == K.Key_Escape and ed is not None:
            ed.end_typing(keep=False)
            self.owner.follow(ed)
            self.clearFocus()
            return
        super().keyPressEvent(e)

    def focusInEvent(self, e):
        super().focusInEvent(e)
        ed = self.editing()
        if ed is not None:
            ed.start_typing(self.textCursor().position())

    def focusOutEvent(self, e):
        super().focusOutEvent(e)
        ed = self.editing()
        if ed is not None and ed.typing:
            try:
                ed.end_typing()
            except Exception as ex:  # noqa: BLE001
                self.owner.ctx.say(f"title: {ex}")


class Swatch(QtWidgets.QPushButton):
    """A color, chosen with the color dialog."""

    def __init__(self, owner, path):
        super().__init__()
        self.owner, self.path = owner, path
        self.setFixedWidth(44)
        self.setFocusPolicy(QtCore.Qt.FocusPolicy.NoFocus)
        self.clicked.connect(self.choose)
        self.value = "#ffffff"

    def set(self, value):
        self.value = value
        self.setStyleSheet(f"background: {value}; border: 1px solid {self.owner.ctx.theme.color('edge').name()};")  # the value is the title's own color
        self.setToolTip(value)

    def choose(self):
        c = QtWidgets.QColorDialog.getColor(QtGui.QColor(self.value), self, TX.tr("Color"))
        if c.isValid():
            self.owner.change(self.path, c.name())


@registry.panel("title", "Title")
class Title(registry.Panel):

    scrolls = True
    keys = {"escape": "title.done"}

    def more_menu(self, at):
        """⋯: the panel's menu, as its right-click."""
        self.panel_menu(at)
        return True

    def panel_menu(self, at):
        """The tab's right-click: done with the title, or a new one."""
        m = M.Menu(self.ctx, "title", TX.tr("Title"), help="task/titles", parent=self.ctx._host)
        editing = getattr(self.ctx._shell, "title_edit", None) is not None
        m.command("title.done", TX.tr("Done"), why=None if editing else TX.tr("no title is being edited"))
        m.command("title.new")
        m.exec(at)

    def build(self):
        self.filling = False
        self.fields = {}  # path: widget
        root = QtWidgets.QWidget()
        outer = QtWidgets.QVBoxLayout(root)
        outer.setContentsMargins(6, 6, 6, 6)
        top = QtWidgets.QHBoxLayout()
        self.what = QtWidgets.QLabel()
        self.what.setWordWrap(True)
        top.addWidget(self.what, 1)
        self.done_b = H.tag(QtWidgets.QPushButton(TX.tr("Done")), "title.done")
        self.done_b.setProperty("kind", "primary")  # the one primary here (docs/design-guide.md)
        self.done_b.setFocusPolicy(QtCore.Qt.FocusPolicy.NoFocus)
        self.done_b.clicked.connect(lambda: self.ctx.run("title.done"))
        top.addWidget(self.done_b)
        outer.addLayout(top)

        # A color clip or item chosen: its fill, each change one undo step.
        self.colour = GE.ColourEditor()
        self.colour.hide()
        self.colour_on = None  # (target, name) shown
        self.colour_open = False
        self.colour.started.connect(self.colour_started)
        self.colour.moved.connect(self.colour_tried)
        self.colour.finished.connect(self.colour_done)
        outer.addWidget(self.colour, 1)
        self.watch_timer = QtCore.QTimer(interval=300)
        self.watch_timer.timeout.connect(self.watch)
        self.watch_timer.start()

        self.form = QtWidgets.QWidget()
        scroll = QtWidgets.QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        scroll.setWidget(self.form)
        self.scroll = scroll
        outer.addWidget(scroll, 1)
        lay = QtWidgets.QVBoxLayout(self.form)
        lay.setContentsMargins(0, 0, 0, 0)

        self.text = TextBox(self)
        lay.addWidget(self.text)

        f = self.group(lay, TX.tr("Text"))
        self.font = QtWidgets.QComboBox()
        self.font.setFocusPolicy(QtCore.Qt.FocusPolicy.ClickFocus)
        self.font.setMaxVisibleItems(24)
        self.font.activated.connect(lambda i: self.change("font", self.font.itemText(i)))
        try:
            families, self.default_family = self.ctx.engine.fonts()
        except Exception:  # noqa: BLE001
            families, self.default_family = [], ""
        self.font.addItems(families)
        row = QtWidgets.QHBoxLayout()
        row.addWidget(self.font, 1)
        for path, label in (("bold", "B"), ("italic", "I")):
            b = QtWidgets.QToolButton()
            b.setText(label)
            b.setCheckable(True)
            b.setFocusPolicy(QtCore.Qt.FocusPolicy.NoFocus)
            b.toggled.connect(lambda on, p=path: self.change(p, on))
            self.fields[path] = b
            row.addWidget(b)
        f.addRow(TX.tr("Font"), row)
        row = QtWidgets.QHBoxLayout()
        row.addWidget(self.number("size", 1, 2000, 1, 0, " px", tip=TX.tr("On a frame 1080 lines high; it scales with the frame")), 1)
        row.addWidget(self.swatch("colour"))
        f.addRow(TX.tr("Size"), row)
        f.addRow(TX.tr("Opacity"), self.number("text_opacity", 0, 100, 5, 0, " %", scale=100))
        row = QtWidgets.QHBoxLayout()
        self.align = QtWidgets.QButtonGroup(root)
        for value, label in ALIGNS:
            b = QtWidgets.QToolButton()
            b.setText(TX.tr(label))
            b.setCheckable(True)
            b.setFocusPolicy(QtCore.Qt.FocusPolicy.NoFocus)
            self.align.addButton(b)
            b.clicked.connect(lambda _=False, v=value: self.change("align", v))
            self.fields[f"align:{value}"] = b
            row.addWidget(b)
        row.addStretch(1)
        f.addRow(TX.tr("Align"), row)
        f.addRow(TX.tr("Line spacing"), self.number("line_spacing", 0.25, 10, 0.1, 2, "×"))

        f = self.group(lay, TX.tr("Place"))
        f.addRow(TX.tr("Position"), self.pair(("transform.x", -1000, 1000, 1, 1, " %", 100), ("transform.y", -1000, 1000, 1, 1, " %", 100)))
        f.addRow(TX.tr("Scale"), self.pair(("transform.scale_x", 1, 10000, 5, 1, " %", 100), ("transform.scale_y", 1, 10000, 5, 1, " %", 100)))
        f.addRow(TX.tr("Rotation"), self.number("transform.rotation", -3600, 3600, 1, 1, "°"))
        f.addRow(TX.tr("Anchor"), self.pair(("transform.anchor_x", -1000, 1000, 5, 1, " %", 100), ("transform.anchor_y", -1000, 1000, 5, 1, " %", 100)))

        f = self.group(lay, TX.tr("Drop shadow"), "shadow.on")
        row = QtWidgets.QHBoxLayout()
        row.addWidget(self.swatch("shadow.colour"))
        row.addWidget(self.number("shadow.opacity", 0, 100, 5, 0, " %", scale=100), 1)
        f.addRow(TX.tr("Color"), row)
        f.addRow(TX.tr("Distance"), self.number("shadow.distance", 0, 500, 1, 1, " px"))
        f.addRow(TX.tr("Angle"), self.number("shadow.angle", -360, 360, 15, 0, "°", tip=TX.tr("0 to the right, 90 down")))
        f.addRow(TX.tr("Softness"), self.number("shadow.softness", 0, 200, 1, 1, " px"))

        f = self.group(lay, TX.tr("Outline"), "outline.on")
        row = QtWidgets.QHBoxLayout()
        row.addWidget(self.swatch("outline.colour"))
        row.addWidget(self.number("outline.opacity", 0, 100, 5, 0, " %", scale=100), 1)
        f.addRow(TX.tr("Color"), row)
        f.addRow(TX.tr("Width"), self.number("outline.width", 0, 100, 0.5, 1, " px"))

        f = self.group(lay, TX.tr("Box behind"), "box.on")
        row = QtWidgets.QHBoxLayout()
        row.addWidget(self.swatch("box.colour"))
        row.addWidget(self.number("box.opacity", 0, 100, 5, 0, " %", scale=100), 1)
        f.addRow(TX.tr("Color"), row)
        f.addRow(TX.tr("Padding"), self.number("box.padding", 0, 1000, 2, 0, " px"))

        f = self.group(lay, TX.tr("Whole title"))
        f.addRow(TX.tr("Opacity"), self.number("opacity", 0, 100, 5, 0, " %", scale=100))
        lay.addStretch(1)
        self.follow(self.editing())
        self.root = root
        root.setContextMenuPolicy(QtCore.Qt.ContextMenuPolicy.CustomContextMenu)
        root.customContextMenuRequested.connect(lambda at: self.ctx.panel_menu(root.mapToGlobal(at)))
        return root

    # Building.

    def group(self, lay, title, on=None):
        g = QtWidgets.QGroupBox(title)
        if on:
            g.setCheckable(True)
            g.toggled.connect(lambda v, p=on: self.change(p, v))
            self.fields[on] = g
        f = QtWidgets.QFormLayout(g)
        f.setContentsMargins(6, 4, 6, 4)
        lay.addWidget(g)
        return f

    def number(self, path, lo, hi, step, decimals, suffix, scale=1, tip=""):
        s = QtWidgets.QDoubleSpinBox()
        s.setRange(lo, hi)
        s.setSingleStep(step)
        s.setDecimals(decimals)
        s.setSuffix(suffix)
        s.setKeyboardTracking(False)
        s.setFocusPolicy(QtCore.Qt.FocusPolicy.ClickFocus)
        s.setProperty("scale", scale)
        if tip:
            s.setToolTip(tip)
        s.valueChanged.connect(lambda v, p=path: self.change(p, v / scale))
        self.fields[path] = s
        return s

    def pair(self, *specs):
        row = QtWidgets.QHBoxLayout()
        for path, lo, hi, step, dec, suffix, scale in specs:
            row.addWidget(self.number(path, lo, hi, step, dec, suffix, scale), 1)
        return row

    def swatch(self, path):
        s = Swatch(self, path)
        self.fields[path] = s
        return s

    # Following the title.

    def editing(self):
        return getattr(self.ctx._shell, "title_edit", None)

    def holds_text(self, w):
        return w is self.text or self.text.isAncestorOf(w) if w is not None else False

    def follow(self, ed):
        """Show the title being edited (None: nothing is)."""
        if ed is not None and getattr(self, "colour_on", None) is not None:  # a title to edit: its controls again
            self.colour_on = None
            self.colour.hide()
            self.scroll.show()
        self.filling = True
        try:
            self.form.setEnabled(ed is not None)
            self.done_b.setEnabled(ed is not None)
            if ed is None:
                self.what.setText(TX.tr("Double-click a title in the timeline or a bin to edit it, or press Ctrl+T for a new one."))
                return
            t = ed.title
            where = TX.tr("on the record monitor") if ed.role == "record" else TX.tr("the clip, on the source monitor")
            name = next((o["props"].get("editbrain.name") for o in self.ctx.engine.objects(ids=[ed.info["clip"]])), TX.tr("Title"))
            self.what.setText(TX.tr("<b>{name}</b>, {where}. Typing: Enter to finish", name=name, where=where) if ed.typing else f"<b>{name}</b>, {where}")
            if not self.text.hasFocus() and self.text.toPlainText() != t["text"]:
                self.text.setPlainText(t["text"])
            i = self.font.findText(t["font"])
            if i < 0:
                self.font.addItem(t["font"])
                i = self.font.count() - 1
            self.font.setCurrentIndex(i)
            self.font.setToolTip("" if ed.layout["family"] == t["font"] else TX.tr("Not on this machine: drawn in {family}", family=ed.layout['family']))
            for path, w in self.fields.items():
                if path.startswith("align:"):
                    w.setChecked(t["align"] == path.split(":")[1])
                    continue
                v = got(t, path)
                if isinstance(w, QtWidgets.QDoubleSpinBox):
                    w.setValue(v * w.property("scale"))
                elif isinstance(w, Swatch):
                    w.set(v)
                elif isinstance(w, (QtWidgets.QToolButton, QtWidgets.QGroupBox)):
                    w.setChecked(bool(v))
        finally:
            self.filling = False

    def change(self, path, value):
        ed = self.editing()
        if ed is None or self.filling:
            return
        try:
            ed.change(nested(path, value), label=TX.tr("Title {what}", what=path.split('.')[0].replace('_', ' ')))
        except Exception as ex:  # noqa: BLE001  (out of range, playing: said, and shown as it is)
            self.ctx.say(f"title: {ex}")
            self.follow(ed)

    # A color clip.

    def watch(self):
        """While no title is being edited, the color clip or item chosen, if one is."""
        from shiboken6 import isValid
        if not isValid(self.root):  # the box closed: its watch stops with it
            self.watch_timer.stop()
            return
        if not self.root.isVisible() or self.colour_open:
            return
        found = None if self.editing() is not None else GE.chosen_colour(self.ctx._shell)
        if found is None:
            if self.colour_on is not None:
                self.colour_on = None
                self.colour.hide()
                self.scroll.show()
                self.follow(self.editing())
            return
        target, fill, name = found
        if self.colour_on != (target, name) or fill != self.colour.fill:
            self.colour.show_fill(fill, GE.sequence_aspect_of(self.ctx._shell, self.ctx.engine))
        if self.colour_on != (target, name):
            self.colour_on = (target, name)
            self.what.setText(f"<b>{name}</b>: a color clip. Each change is one undo step.")
            self.done_b.setEnabled(False)
            self.scroll.hide()
            self.colour.show()

    def colour_started(self):
        if self.colour_on is None or self.colour_open:
            return
        try:
            self.ctx.engine.begin(TX.tr("Color"), preview=True)
            self.colour_open = True
        except Exception as ex:  # noqa: BLE001
            self.ctx.say(f"color: {ex}")

    def colour_tried(self, fill):
        if self.colour_on is not None and self.colour_open:
            try:
                self.ctx.engine.set_title(self.colour_on[0], {"fill": fill})
            except Exception as ex:  # noqa: BLE001
                self.ctx.say(f"color: {ex}")

    def colour_done(self, fill):
        self.colour_tried(fill)
        if self.colour_open:
            self.colour_open = False
            try:
                self.ctx.engine.commit()
            except Exception as ex:  # noqa: BLE001
                self.ctx.say(f"color: {ex}")

    def on_event(self, event):
        pass  # the shell's editing follows the engine, and this follows it
