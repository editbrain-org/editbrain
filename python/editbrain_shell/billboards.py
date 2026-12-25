"""Billboards on stacks (docs/help/panels/bin.md, Billboards): a stack's cover in a bin's
frame view, a solid color or the bin frame of one of the stack's own clips, with the
stack's name as its text, centered. Kept with the stack in the bin's view (`bin.stacks`):
{"ids", "name"?, "billboard": {"color": "#rrggbb"} or {"clip": id}}.

Flow's closed scenes have them too, drawn and asked for here (docs/second-shells.md)."""

from PySide6 import QtCore, QtGui, QtWidgets

from editbrain import text as TX
from . import colours as CO
from . import controls as C
from . import help as H

BOARD = "billboard"
KINDS = [("color", "A color"), ("clip", "A clip's frame")]
LINES = 3  # the text is fitted on up to this many lines


def of(stack):
    """A stack's billboard, or None."""
    b = (stack or {}).get(BOARD)
    return b if isinstance(b, dict) and ("color" in b or "clip" in b) else None


def clip_of(stack):
    """The clip whose frame a stack's billboard shows (the top one, once its own has left
    the stack), or None for a color."""
    b = of(stack)
    if b is None or "clip" not in b:
        return None
    return b["clip"] if b["clip"] in stack["ids"] else stack["ids"][0]


def wrapped(text, fm, width):
    """`text` on lines no wider than `width`, broken between words: the lines, or None
    where a word alone is wider."""
    out, line = [], ""
    for word in text.split():
        if fm.horizontalAdvance(word) > width:
            return None
        both = f"{line} {word}" if line else word
        if fm.horizontalAdvance(both) <= width:
            line = both
        else:
            out.append(line)
            line = word
    return out + [line] if line else out


def fitted(text, font, rect):
    """The largest size of `font` at which `text` fits `rect` on up to LINES lines:
    (the font, its lines). At the smallest size it is cut short instead."""
    f = QtGui.QFont(font)
    f.setWeight(QtGui.QFont.Weight.DemiBold)
    px = max(8, int(rect.height() * 0.5))
    while True:
        f.setPixelSize(px)
        fm = QtGui.QFontMetricsF(f)
        lines = wrapped(text, fm, rect.width())
        if lines is not None and len(lines) <= LINES and len(lines) * fm.lineSpacing() <= rect.height():
            return f, lines
        if px <= 8:
            words = (lines or [text])[:LINES]
            return f, [fm.elidedText(w, QtCore.Qt.TextElideMode.ElideRight, rect.width()) for w in words]
        px = max(8, int(px * 0.9))


def draw(p, rect, text, font, color=None, image=None):
    """A billboard in `rect`: `color`, or `image` darkened so its text reads, and `text`
    centered, as large as fits."""
    p.save()
    p.setClipRect(rect, QtCore.Qt.ClipOperation.IntersectClip)
    if color is not None:
        c = QtGui.QColor(color)
        p.fillRect(rect, c)
        ink = QtGui.QColor(0, 0, 0) if c.lightnessF() > 0.62 else QtGui.QColor(255, 255, 255)
    else:
        p.fillRect(rect, QtGui.QColor(0, 0, 0))
        if image is not None:
            s = image.size().scaled(rect.size().toSize(), QtCore.Qt.AspectRatioMode.KeepAspectRatio)
            p.drawImage(QtCore.QRectF(rect.x() + (rect.width() - s.width()) / 2, rect.y() + (rect.height() - s.height()) / 2, s.width(), s.height()), image)
        if text:
            p.fillRect(rect, QtGui.QColor(0, 0, 0, 120))
        ink = QtGui.QColor(255, 255, 255)
    if text:
        inner = rect.adjusted(rect.width() * 0.07, rect.height() * 0.08, -rect.width() * 0.07, -rect.height() * 0.08)
        f, lines = fitted(text, font, inner)
        fm = QtGui.QFontMetricsF(f)
        p.setFont(f)
        p.setPen(ink)
        y = inner.y() + (inner.height() - len(lines) * fm.lineSpacing()) / 2
        for line in lines:
            p.drawText(QtCore.QRectF(inner.x(), y, inner.width(), fm.lineSpacing()), QtCore.Qt.AlignmentFlag.AlignCenter, line)
            y += fm.lineSpacing()
    p.restore()


class Swatches(QtWidgets.QWidget):
    """The clip colors in a row, then one of your own once it is picked: a click chooses."""

    changed = QtCore.Signal(str)

    def __init__(self, ctx, value):
        super().__init__()
        self.ctx = ctx
        self.usual = [h for _, h in CO.SWATCHES]
        self.own = value if value and value not in self.usual else None
        self.value = value or self.usual[0]
        self.side = int(ctx.theme.size("control_h"))
        self.gap = int(ctx.theme.size("space_2"))
        self.setFixedHeight(self.side)
        self.setMinimumWidth((len(self.usual) + 1) * (self.side + self.gap))
        self.setMouseTracking(True)

    def all(self):
        return self.usual + ([self.own] if self.own else [])

    def rect_of(self, n):
        return QtCore.QRectF(n * (self.side + self.gap), 0, self.side, self.side)

    def set(self, value):
        if value not in self.usual:
            self.own = value
        self.value = value
        self.update()
        self.changed.emit(value)

    def paintEvent(self, _e):
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        t = self.ctx.theme
        r = t.size("radius_s")
        for n, h in enumerate(self.all()):
            rr = self.rect_of(n).adjusted(2, 2, -2, -2)
            p.setPen(QtCore.Qt.PenStyle.NoPen)
            p.setBrush(QtGui.QColor(h))
            p.drawRoundedRect(rr, r, r)
            if h == self.value:
                p.setPen(QtGui.QPen(t.color("selected"), 2))
                p.setBrush(QtCore.Qt.BrushStyle.NoBrush)
                p.drawRoundedRect(self.rect_of(n).adjusted(1, 1, -1, -1), r, r)

    def mousePressEvent(self, e):
        for n, h in enumerate(self.all()):
            if self.rect_of(n).contains(e.position()):
                self.set(h)

    def event(self, e):
        if e.type() == QtCore.QEvent.Type.ToolTip:
            names = {h: n for n, h in CO.SWATCHES}
            hit = next((h for n, h in enumerate(self.all()) if self.rect_of(n).contains(QtCore.QPointF(e.pos()))), None)
            QtWidgets.QToolTip.showText(e.globalPos(), (TX.tr(names[hit]) if hit in names else TX.tr("Your own color")) if hit else "", self)
            return True
        return super().event(e)


class Preview(QtWidgets.QWidget):
    """The billboard as it will show."""

    def __init__(self, box):
        super().__init__()
        self.box = box
        w = int(box.ctx.theme.size("header_h")) * 8  # a frame's shape, about a bin frame's size
        self.setFixedSize(w, w * 9 // 16)

    def paintEvent(self, _e):
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.RenderHint.SmoothPixmapTransform)
        v = self.box.values()
        draw(p, QtCore.QRectF(self.rect()), v["text"], self.font(), color=v.get("color"),
             image=self.box.image_of(v["clip"]) if "clip" in v else None)


class Box(QtWidgets.QDialog):
    """Billboard: its text, a color or a clip's frame, and which. `clips` are the stack's
    own, (id, name); `now` the billboard it has; `image_of(clip)` a clip's bin frame."""

    def __init__(self, ctx, parent, text, clips, now, image_of, command="bin.billboard", every=None):
        super().__init__(parent)
        self.ctx, self.image_of, self.removed = ctx, image_of, False
        self.setWindowTitle(TX.tr("Billboards for every {every}", every=every) if every else TX.tr("Billboard"))
        H.tag(self, command)
        s = ctx.theme.size
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(s("space_5"), s("space_5"), s("space_5"), s("space_5"))
        lay.setSpacing(s("space_4"))
        self.preview = Preview(self)
        lay.addWidget(self.preview, 0, QtCore.Qt.AlignmentFlag.AlignHCenter)
        form = QtWidgets.QFormLayout()
        form.setVerticalSpacing(s("space_3"))
        self.text = QtWidgets.QLineEdit(text)
        self.text.setObjectName("billboard_text")
        self.text.setMinimumWidth(320)
        self.text.textChanged.connect(lambda _t: self.preview.update())
        form.addRow(TX.tr("Text"), self.text)
        self.kind = C.Segmented(ctx, KINDS, "clip" if now and "clip" in now else "color", lambda _k: self.show_kind())
        form.addRow(TX.tr("Shows"), self.kind)
        row = QtWidgets.QHBoxLayout()
        row.setSpacing(s("space_3"))
        self.swatches = Swatches(ctx, (now or {}).get("color"))
        self.swatches.changed.connect(lambda _c: self.preview.update())
        row.addWidget(self.swatches)
        self.other = C.Button(ctx, TX.tr("Other…"), kind="ghost", on_click=self.pick, key=False)
        self.other.setToolTip(TX.tr("A color of your own, from the color picker"))
        row.addWidget(self.other)
        row.addStretch(1)
        self.colour_row = QtWidgets.QWidget()
        self.colour_row.setLayout(row)
        row.setContentsMargins(0, 0, 0, 0)
        form.addRow(TX.tr("Color"), self.colour_row)
        self.clip = QtWidgets.QComboBox()
        self.clip.setObjectName("billboard_clip")
        for cid, name in clips:
            self.clip.addItem(name, cid)
        self.clip.setCurrentIndex(max(0, self.clip.findData((now or {}).get("clip"))))
        self.clip.currentIndexChanged.connect(lambda _i: self.preview.update())
        form.addRow(TX.tr("Clip"), self.clip)
        self.form = form
        lay.addLayout(form)
        foot = QtWidgets.QHBoxLayout()
        if now:
            foot.addWidget(C.Button(ctx, TX.tr("Remove every billboard") if every else TX.tr("Remove billboard"), kind="danger", on_click=self.remove, key=False))
        foot.addStretch(1)
        foot.addWidget(C.Button(ctx, TX.tr("Cancel"), on_click=self.reject, key=False))
        make = (TX.tr("Change billboards") if now else TX.tr("Make billboards")) if every else (TX.tr("Change billboard") if now else TX.tr("Make billboard"))
        self.ok = C.Button(ctx, make, kind="primary", on_click=self.accept, key="Enter")
        self.ok.setDefault(True)
        foot.addWidget(self.ok)
        lay.addLayout(foot)
        self.show_kind()
        if every:  # each has its own name as its text, and a color: only the color is asked
            form.setRowVisible(self.text, False)
            form.setRowVisible(self.kind, False)
        else:
            self.text.selectAll()
            self.text.setFocus()

    def show_kind(self):
        colour = self.kind.value() == "color"
        self.form.setRowVisible(self.colour_row, colour)
        self.form.setRowVisible(self.clip, not colour)
        self.preview.update()

    def pick(self):
        """A color of your own from the picker, its custom colors kept for next time."""
        d = QtWidgets.QColorDialog(QtGui.QColor(self.swatches.value), self)
        d.setOption(QtWidgets.QColorDialog.ColorDialogOption.DontUseNativeDialog)
        d.setWindowTitle(TX.tr("Billboard color"))
        e = self.ctx.engine
        try:
            kept = e.preferences(CO.CUSTOM_COLOURS).get(CO.CUSTOM_COLOURS) or []
        except Exception:  # noqa: BLE001
            kept = []
        for i, c in enumerate(kept[:QtWidgets.QColorDialog.customCount()]):
            QtWidgets.QColorDialog.setCustomColor(i, QtGui.QColor(c))
        ok = d.exec() == QtWidgets.QDialog.DialogCode.Accepted
        custom = [QtWidgets.QColorDialog.customColor(i).name() for i in range(QtWidgets.QColorDialog.customCount())]
        if custom != kept:
            try:
                e.set_preference(CO.CUSTOM_COLOURS, custom)
            except Exception:  # noqa: BLE001
                pass
        if ok:
            self.swatches.set(d.selectedColor().name())

    def remove(self):
        self.removed = True
        self.accept()

    def values(self):
        v = {"text": self.text.text().strip()}
        if self.kind.value() == "color":
            v["color"] = self.swatches.value
        else:
            v["clip"] = self.clip.currentData()
        return v


def ask(ctx, parent, text, clips, now, image_of, answers=None, command="bin.billboard", every=None):
    """What the billboard is to be ({"text", "color" or "clip"}), "remove", or None if
    canceled. A check answers through `answers` (the shell's), as it does ask(). `command`
    is whose help the window opens. `every` ("scene") asks only the color, for a billboard
    on each of them, `text` the one shown as a sample."""
    if answers:
        return answers.pop(0)
    box = Box(ctx, parent, text, clips, now, image_of, command=command, every=every)
    if box.exec() != QtWidgets.QDialog.DialogCode.Accepted:
        return None
    return "remove" if box.removed else box.values()
