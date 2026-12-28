"""The one family of controls every panel uses (docs/design-guide.md, rule 2): one icon
button, one text button in four kinds, one segmented control for every either/or, one
number field, one slider, one switch, one key chip, one banner, one section and one
parameter row. Sizes come from the theme's tokens (theme.SIZES: control_h, icon_button,
icon, header_h, row_h, radius_*, space_*), colors from its roles; each paints from
`ctx.theme` as it draws, so a theme change is a repaint, never a rebuild, and no control
carries a style sheet.

Every control takes the panel's `ctx` (registry.Panel's: its shell, theme and fonts). A
button that runs a command is given the command's name: its icon, its title for the tip
and its key, read live from the keymap (so a remapped key shows at once), come from it.

    from editbrain_shell import controls as C
    bar.addWidget(C.IconButton(ctx, "timeline.snapping", checkable=True))
    lay.addWidget(C.Button(ctx, "Render", kind="primary", command="output.render"))
    seg = C.Segmented(ctx, [("list", "List"), ("frames", "Frames")], "frames", on_change=show)
    row = C.ParamRow(ctx, "Opacity", lo=0, hi=100, value=100, default=100, unit="%", on_change=set_opacity)
"""

import inspect
import weakref

from PySide6 import QtCore, QtGui, QtWidgets

from editbrain import text as TX
from editbrain_shell import actions as A
from editbrain_shell import icons

TONES = ("info", "warn", "ok", "danger")


def _theme(ctx):
    return ctx.theme


def round_pen(colour, width):
    pen = QtGui.QPen(colour, width)
    pen.setCapStyle(QtCore.Qt.PenCapStyle.RoundCap)
    return pen


def _key(ctx, command):
    """The key a command is on now, as shown ("Ctrl+K"), or ""."""
    if not command:
        return ""
    sh = getattr(ctx, "_shell", None) or getattr(ctx, "shell", None)
    try:
        return sh.key_text(command) if sh is not None else ""
    except Exception:  # noqa: BLE001  (a command the keymap doesn't know: no key)
        return ""


def _run(ctx, command, args=None):
    sh = getattr(ctx, "_shell", None) or getattr(ctx, "shell", None)
    A.run(A.Context(sh, sh.focused_panel() if hasattr(sh, "focused_panel") else None), {"action": command, "args": args} if args else command)


def _title(command):
    a = A.ACTIONS.get(command)
    return getattr(a, "title", "") if a is not None else command


def key_chip_size(ctx, text, font=None):
    fm = QtGui.QFontMetrics(font or ctx.theme.font("small"))
    return QtCore.QSize(fm.horizontalAdvance(text) + 10, fm.height() + 2)


def paint_key_chip(p, ctx, rect, text, dark=False):
    """A key, boxed, in `rect` (on a primary button, `dark`)."""
    t = ctx.theme
    p.save()
    p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
    ink = t.color("primary_text") if dark else t.color("text_dim")
    edge = QtGui.QColor(ink)
    edge.setAlpha(110)
    p.setPen(QtGui.QPen(edge, 1))
    p.setBrush(QtCore.Qt.BrushStyle.NoBrush)
    p.drawRoundedRect(QtCore.QRectF(rect).adjusted(0.5, 0.5, -0.5, -0.5), t.size("radius_s"), t.size("radius_s"))
    p.setFont(t.font("small"))
    p.setPen(ink)
    p.drawText(rect, int(QtCore.Qt.AlignmentFlag.AlignCenter), text)
    p.restore()


HELP_TAG = "editbrain_help"  # help.TAG: a widget's help, for F1 over it


class Lit(QtWidgets.QToolButton):
    """A track's small state button (M, S, an automation letter), the one style of the
    track headers (docs/design-guide.md): 18 px, a hairline at rest, filled in its color
    role when on, its letter dark on it. `colour` a theme color name ("mute", "solo")."""

    def __init__(self, ctx, text, colour, tip="", checkable=True):
        super().__init__()
        self.ctx, self.colour = ctx, colour
        self.setText(text)
        self.setToolTip(tip)
        self.setCheckable(checkable)
        self.lit = False  # for a button that isn't checkable: drawn on
        self.setFixedHeight(18)
        self.setMinimumWidth(18)
        self.setFocusPolicy(QtCore.Qt.FocusPolicy.NoFocus)

    def set_colour(self, colour, lit=None):
        self.colour = colour
        if lit is not None:
            self.lit = lit
        self.update()

    def paintEvent(self, _):
        t = self.ctx.theme
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        r = QtCore.QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        on = (self.isChecked() or self.lit) and bool(self.colour)
        rad = float(t.size("radius_s"))
        if on:
            p.setPen(QtCore.Qt.PenStyle.NoPen)
            p.setBrush(t.color(self.colour))
        else:
            p.setPen(QtGui.QPen(t.color("text_dim" if self.underMouse() else "line_strong"), 1))
            p.setBrush(t.color("raised") if self.underMouse() else QtCore.Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(r, rad, rad)
        dark_on_fill = on and t.color(self.colour).lightness() > 110  # as the timeline's header buttons
        p.setPen(t.color("window") if dark_on_fill else (t.color("text") if self.isEnabled() else t.color("text_dim")))
        f = t.font("small")
        f.setBold(True)
        p.setFont(f)
        p.drawText(self.rect(), QtCore.Qt.AlignmentFlag.AlignCenter, self.text())

    def enterEvent(self, e):
        self.update()
        super().enterEvent(e)

    def leaveEvent(self, e):
        self.update()
        super().leaveEvent(e)


class KeyChip(QtWidgets.QWidget):
    """A command's key, boxed, read live from the keymap (or a fixed `text`)."""

    def __init__(self, ctx, command="", text=""):
        super().__init__()
        self.ctx, self.command, self.fixed = ctx, command, text
        self.setSizePolicy(QtWidgets.QSizePolicy.Policy.Fixed, QtWidgets.QSizePolicy.Policy.Fixed)

    def text(self):
        return self.fixed or _key(self.ctx, self.command)

    def sizeHint(self):
        t = self.text()
        return key_chip_size(self.ctx, t) if t else QtCore.QSize(0, 0)

    def paintEvent(self, _):
        t = self.text()
        if t:
            p = QtGui.QPainter(self)
            paint_key_chip(p, self.ctx, self.rect(), t)


class IconButton(QtWidgets.QToolButton):
    """An icon button: a command's icon (or `icon`, a command name to borrow one from),
    icon_button square ("sm" 22, "lg" 30), its tip the command's title and key. Clicked,
    it runs the command (or calls `on_click`)."""

    SIDES = {"sm": 22, "m": None, "lg": 30}

    def __init__(self, ctx, command="", icon=None, tip="", on_click=None, checkable=False, size="m"):
        super().__init__()
        self.ctx, self.command, self.icon_name, self.on_click = ctx, command, icon or command, on_click
        self.tip = tip
        self.setCheckable(checkable)
        self.setAutoRaise(True)
        self.setProperty("kind", "icon")
        side = self.SIDES.get(size) or int(ctx.theme.size("icon_button"))
        self.setFixedSize(side, side)
        self.setIconSize(QtCore.QSize(int(ctx.theme.size("icon")), int(ctx.theme.size("icon"))))
        self.clicked.connect(self._clicked)
        self.toggled.connect(lambda _on: self.update())  # its "on" drawing at the next paint
        self.drawn = None
        if command:
            self.setProperty(HELP_TAG, command)  # F1 over it: its command's page
        self.tell()

    def tell(self):
        """Its tip: the command's title and key."""
        k = _key(self.ctx, self.command)
        title = self.tip or _title(self.command)
        self.setToolTip(f"{title}  ({k})" if k else title)

    def refresh(self, force=True):
        """Its icon drawn again (the theme or the key changed): at the next paint."""
        if force:
            self.drawn = None
        self.tell()
        self.update()

    def draw_icon(self):
        """The icon for its scale and state, drawn when it is first painted (a panel of
        them opens without drawing any), and again only as those change."""
        t = self.ctx.theme
        ratio = self.devicePixelRatioF() or 1.0
        drawn = (ratio, self.isChecked(), self.icon_name)
        if drawn == self.drawn:
            return
        self.drawn = drawn
        pm = icons.pixmap(self.icon_name, int(t.size("icon")), t, ratio, on=self.isChecked()) if self.icon_name else None
        if pm is not None:
            self.setIcon(QtGui.QIcon(pm))
        else:
            self.setText((self.tip or _title(self.command) or "?")[:2])

    def paintEvent(self, e):
        self.draw_icon()
        super().paintEvent(e)

    def _clicked(self, on=False):
        if self.on_click is not None:
            self.on_click(on) if self.isCheckable() else self.on_click()
        elif self.command:
            _run(self.ctx, self.command)

class Button(QtWidgets.QPushButton):
    """A text button, control_h tall, of one kind: "secondary" (the default), "primary"
    (light filled: at most one to an area, on the right), "ghost" (no face until under
    the mouse) or "danger" (red text: deletes, or can't be undone). With `command`, it
    runs it and shows its key in a chip; else `on_click`. One that opens a list of
    choices says so with a small chevron at its right (`menu=True`)."""

    CHEVRON_W = 8  # the chevron's width; half as tall

    def __init__(self, ctx, text, kind="secondary", command="", on_click=None, key=True, args=None, menu=False):
        """`key`: True shows the command's key; a string shows that key (one the panel
        itself answers, like Enter in a form); False none. `menu`: it opens a list."""
        super().__init__(text)
        self.ctx, self.command, self.show_key, self.args, self.opens_menu = ctx, command, key, args, menu
        self.on_click = on_click
        self.setProperty("kind", "" if kind == "secondary" else kind)
        self.setFixedHeight(int(ctx.theme.size("control_h")))
        self.clicked.connect(self._clicked)
        k = _key(ctx, command)
        if command:
            self.setToolTip(f"{_title(command)}  ({k})" if k else _title(command))
            self.setProperty(HELP_TAG, command)

    # A bound method held weakly: a dialog's own accept or reject on its button made a
    # cycle (dialog -> button -> method -> dialog) of wrappers whose widgets Qt owns, and
    # PySide 6.12 crashed collecting it (the shell segfaulted after each bug
    # note, in the garbage collector, a minute or so later).
    @property
    def on_click(self):
        f = self._on_click
        return f() if isinstance(f, weakref.WeakMethod) else f

    @on_click.setter
    def on_click(self, f):
        self._on_click = weakref.WeakMethod(f) if inspect.ismethod(f) else f

    def _clicked(self):
        if self.on_click is not None:
            self.on_click()
        elif self.command:
            _run(self.ctx, self.command, self.args)

    def key(self):
        if isinstance(self.show_key, str):
            return self.show_key
        return _key(self.ctx, self.command) if self.show_key and self.command else ""

    def sizeHint(self):
        s = super().sizeHint()
        k = self.key()
        pad = int(self.ctx.theme.size("space_3")) * 2
        w = QtGui.QFontMetrics(self.font()).horizontalAdvance(self.text()) + pad
        if k:
            w += key_chip_size(self.ctx, k).width() + int(self.ctx.theme.size("space_2")) * 2
        if self.opens_menu:
            w += self.CHEVRON_W + int(self.ctx.theme.size("space_2"))
        return QtCore.QSize(max(w, int(self.ctx.theme.size("control_h")) * 2), s.height())

    def paintEvent(self, e):
        k = self.key()
        if self.opens_menu and not k:
            # The face, the text moved left, and a chevron at the right: it opens a list.
            p = QtWidgets.QStylePainter(self)
            opt = QtWidgets.QStyleOptionButton()
            self.initStyleOption(opt)
            p.drawControl(QtWidgets.QStyle.ControlElement.CE_PushButtonBevel, opt)
            gap = int(self.ctx.theme.size("space_3"))
            opt.rect = self.rect().adjusted(0, 0, -(self.CHEVRON_W + gap // 2), 0)
            p.drawControl(QtWidgets.QStyle.ControlElement.CE_PushButtonLabel, opt)
            p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
            p.setPen(round_pen(opt.palette.color(QtGui.QPalette.ColorRole.ButtonText), 1.5))
            x, y, h = self.width() - gap - self.CHEVRON_W, self.height() / 2.0, self.CHEVRON_W / 4.0
            p.drawPolyline([QtCore.QPointF(x, y - h), QtCore.QPointF(x + self.CHEVRON_W / 2.0, y + h), QtCore.QPointF(x + self.CHEVRON_W, y - h)])
            return None
        if not k:
            return super().paintEvent(e)
        # The face and the text, the text moved left to make room for the key's chip.
        p = QtWidgets.QStylePainter(self)
        opt = QtWidgets.QStyleOptionButton()
        self.initStyleOption(opt)
        p.drawControl(QtWidgets.QStyle.ControlElement.CE_PushButtonBevel, opt)
        chip = key_chip_size(self.ctx, k)
        gap = int(self.ctx.theme.size("space_3"))
        text_r = self.rect().adjusted(gap, 0, -(chip.width() + gap * 2), 0)
        opt.rect = text_r
        p.drawControl(QtWidgets.QStyle.ControlElement.CE_PushButtonLabel, opt)
        r = QtCore.QRect(self.width() - gap - chip.width(), (self.height() - chip.height()) // 2, chip.width(), chip.height())
        paint_key_chip(p, self.ctx, r, k, dark=self.property("kind") == "primary" and self.isEnabled())


class _Segment(QtWidgets.QAbstractButton):
    def __init__(self, seg, key, label, icon_name):
        super().__init__()
        self.seg, self.key, self.label, self.icon_name = seg, key, label, icon_name
        self.setCheckable(True)
        self.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        if icon_name:
            self.setToolTip(label or _title(icon_name))
        if label and not icon_name:  # a button holds its size unless told it may give way
            self.setSizePolicy(QtWidgets.QSizePolicy.Policy.Preferred, QtWidgets.QSizePolicy.Policy.Fixed)

    def sizeHint(self):
        t = self.seg.ctx.theme
        h = int(t.size("control_h"))
        if self.icon_name and not self.label:
            return QtCore.QSize(h + 4, h)
        fm = QtGui.QFontMetrics(self.font())
        return QtCore.QSize(fm.horizontalAdvance(self.label) + int(t.size("space_3")) * 2, h)

    def minimumSizeHint(self):
        # A worded segment gives way in a panel squeezed narrow (no panel holds itself wider
        # than 400 px): its words cut short with …, said whole in its tip.
        s = self.sizeHint()
        if self.icon_name and not self.label:
            return s
        fm = QtGui.QFontMetrics(self.font())
        return QtCore.QSize(min(s.width(), fm.horizontalAdvance("Abc…") + int(self.seg.ctx.theme.size("space_2")) * 2), s.height())  # not text

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if self.label and not self.icon_name:
            self.setToolTip(self.label if self.width() < self.sizeHint().width() else "")

    def paintEvent(self, _):
        t = self.seg.ctx.theme
        p = QtGui.QPainter(self)
        on = self.isChecked()
        hover = self.underMouse() and self.isEnabled()
        if on or hover:
            p.fillRect(self.rect().adjusted(1, 1, -1, -1), t.color("on" if on else "raised"))
        if on:
            p.fillRect(QtCore.QRect(4, self.height() - 3, self.width() - 8, 2), t.color("focus"))
        p.setPen(t.color("text_bright" if on else "text" if self.isEnabled() else "text_dim"))
        if self.icon_name and not self.label:
            pm = icons.pixmap(self.icon_name, int(t.size("icon")), t, self.devicePixelRatioF() or 1.0, on=on)
            if pm is not None:
                s = int(t.size("icon"))
                p.drawPixmap((self.width() - s) // 2, (self.height() - s) // 2, pm)
                return
        p.setFont(self.font())
        words = self.label or self.icon_name
        room = self.width() - int(t.size("space_2")) * 2
        fm = QtGui.QFontMetrics(self.font())
        if fm.horizontalAdvance(words) > room:
            words = fm.elidedText(words, QtCore.Qt.TextElideMode.ElideRight, max(0, room))
        p.drawText(self.rect(), int(QtCore.Qt.AlignmentFlag.AlignCenter), words)

    def enterEvent(self, e):
        self.update()
        super().enterEvent(e)

    def leaveEvent(self, e):
        self.update()
        super().leaveEvent(e)


class Segmented(QtWidgets.QFrame):
    """One either/or (or one of several), drawn as one control: `items` [(key, label)]
    or [(key, label, icon command)]; `value` the key chosen; `on_change(key)` when the
    user picks another. With `multi`, each segment is on or off by itself (a set of
    toggles side by side) and on_change gets the set."""

    def __init__(self, ctx, items, value=None, on_change=None, multi=False):
        super().__init__()
        self.ctx, self.on_change, self.multi = ctx, on_change, multi
        lay = QtWidgets.QHBoxLayout(self)
        lay.setContentsMargins(1, 1, 1, 1)
        lay.setSpacing(0)
        self.group = QtWidgets.QButtonGroup(self)
        self.group.setExclusive(not multi)
        self.buttons = {}
        for it in items:
            key, label = it[0], it[1]
            b = _Segment(self, key, label, it[2] if len(it) > 2 else None)
            self.group.addButton(b)
            lay.addWidget(b)
            self.buttons[key] = b
            b.clicked.connect(lambda _=False, k=key: self._picked(k))
        self.setFixedHeight(int(ctx.theme.size("control_h")) + 2)
        self.set_value(value)

    def set_value(self, value):
        """Chosen without telling on_change (from what the program says)."""
        for k, b in self.buttons.items():
            b.blockSignals(True)
            b.setChecked(k in value if self.multi and value is not None else k == value)
            b.blockSignals(False)

    def value(self):
        on = [k for k, b in self.buttons.items() if b.isChecked()]
        return set(on) if self.multi else (on[0] if on else None)

    def _picked(self, key):
        if self.on_change is not None:
            self.on_change(self.value() if self.multi else key)

    def paintEvent(self, _):
        t = self.ctx.theme
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        r = QtCore.QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        p.setPen(QtGui.QPen(t.color("line_strong"), 1))
        p.setBrush(t.color("sunken"))
        p.drawRoundedRect(r, t.size("radius_m"), t.size("radius_m"))
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing, False)
        p.setPen(QtGui.QPen(t.color("line"), 1))
        bs = list(self.buttons.values())
        for b in bs[1:]:
            x = b.geometry().left()
            p.drawLine(x, 4, x, self.height() - 5)


class NumberField(QtWidgets.QLineEdit):
    """A number, typed (Enter or leaving the field keeps it), its unit after it, clamped
    to `lo`..`hi`; the wheel steps it (Shift finely). `on_change(v, final)`: final False
    while a drag or wheel goes on, True when it settles."""

    def __init__(self, ctx, value=0.0, lo=None, hi=None, decimals=0, unit="", step=None, on_change=None, width=None):
        super().__init__()
        self.ctx, self.lo, self.hi, self.decimals, self.unit, self.on_change = ctx, lo, hi, decimals, unit, on_change
        self.step = step if step is not None else (10 ** -decimals if decimals else 1)
        self.value_ = None
        self.setAlignment(QtCore.Qt.AlignmentFlag.AlignRight | QtCore.Qt.AlignmentFlag.AlignVCenter)
        self.setFixedHeight(int(ctx.theme.size("control_h")))
        self.setFixedWidth(width or 64)
        self.setFont(ctx.theme.font("mono"))
        self.editingFinished.connect(self._typed)
        self.set_value(value)

    def clamp(self, v):
        if self.lo is not None:
            v = max(self.lo, v)
        if self.hi is not None:
            v = min(self.hi, v)
        return round(v, self.decimals) if self.decimals else round(v)

    def set_value(self, v):
        self.value_ = None if v is None else self.clamp(float(v))
        self.setText("" if v is None else (f"{self.value_:.{self.decimals}f}" if self.decimals else f"{int(self.value_)}") + (f" {self.unit}" if self.unit else ""))

    def value(self):
        return self.value_

    def setValue(self, v):
        """Set from code as a spin box is: on_change called if it changed (a handler
        that is filling the panel ignores it)."""
        was = self.value_
        self.set_value(v)
        if self.value_ != was and self.on_change is not None:
            self.on_change(self.value_, True)

    def _typed(self):
        txt = self.text().replace(self.unit, "").strip() if self.unit else self.text().strip()
        try:
            v = self.clamp(float(txt))
        except ValueError:
            self.set_value(self.value_)
            return
        changed = v != self.value_
        self.set_value(v)
        if changed and self.on_change is not None:
            self.on_change(v, True)

    def nudge(self, steps, final=True):
        if self.value_ is None:
            return
        v = self.clamp(self.value_ + steps * self.step)
        if v != self.value_:
            self.set_value(v)
            if self.on_change is not None:
                self.on_change(v, final)

    def wheelEvent(self, e):
        if not self.hasFocus():
            return super().wheelEvent(e)
        n = 1 if e.angleDelta().y() > 0 else -1
        self.nudge(n * (0.1 if e.modifiers() & QtCore.Qt.KeyboardModifier.ShiftModifier else 1))
        e.accept()


class Slider(QtWidgets.QWidget):
    """A value along a groove from `lo` to `hi`, its `default` ticked: drag (Shift
    finely), the wheel steps it, double-click for the default. `on_change(v, final)`;
    `on_begin()` and `on_end()` round a drag (one undo step for a drag, say). The one
    slider: the Inspector's and Color's are this."""

    def __init__(self, ctx, lo=0.0, hi=1.0, value=None, default=None, on_change=None, on_begin=None, on_end=None, decimals=2, step=None):
        super().__init__()
        self.ctx, self.lo, self.hi, self.value_, self.default = ctx, lo, hi, value, default
        self.on_change, self.on_begin, self.on_end, self.decimals = on_change, on_begin, on_end, decimals
        self.step = step if step is not None else (hi - lo) / 100
        self.start = None
        self.setFixedHeight(16)
        self.setMinimumWidth(60)
        self.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)

    def set_range(self, lo, hi):
        if (lo, hi) != (self.lo, self.hi):
            self.lo, self.hi = lo, hi
            self.update()

    def set_value(self, v):
        self.value_ = v
        self.update()

    def value(self):
        return self.value_

    def setValue(self, v):
        """Set as a user would have (on_change called, final): as QSlider.setValue."""
        self._changed(v, True)

    def x_of(self, v):
        return 6 + (min(self.hi, max(self.lo, v)) - self.lo) / max(1e-12, self.hi - self.lo) * (self.width() - 12)

    def paintEvent(self, _):
        t = self.ctx.theme
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        y = self.height() / 2
        p.setPen(round_pen(t.color("line_strong"), 2))
        p.drawLine(QtCore.QPointF(6, y), QtCore.QPointF(self.width() - 6, y))
        if self.default is not None and self.lo < self.default < self.hi:
            d = self.x_of(self.default)
            p.setPen(QtGui.QPen(t.color("text_dim"), 1))
            p.drawLine(QtCore.QPointF(d, y - 4), QtCore.QPointF(d, y + 4))
        if self.value_ is None:
            return
        x = self.x_of(self.value_)
        p.setPen(round_pen(t.color("text_dim"), 2))
        p.drawLine(QtCore.QPointF(6, y), QtCore.QPointF(x, y))
        p.setPen(QtCore.Qt.PenStyle.NoPen)
        p.setBrush(t.color("text_bright") if self.isEnabled() else t.color("text_dim"))
        p.drawEllipse(QtCore.QPointF(x, y), 5, 5)

    def _changed(self, v, final):
        v = round(min(self.hi, max(self.lo, v)), self.decimals)
        if v != self.value_:
            self.value_ = v
            self.update()
            if self.on_change is not None:
                self.on_change(v, final)

    def mousePressEvent(self, e):
        if e.button() != QtCore.Qt.MouseButton.LeftButton:
            return
        v = self.default if self.value_ is None else min(self.hi, max(self.lo, self.value_))
        self.start = (e.position().x(), v if v is not None else self.lo)
        if self.on_begin is not None:
            self.on_begin()

    def mouseMoveEvent(self, e):
        if self.start is None:
            return
        x0, v0 = self.start
        fine = 0.1 if e.modifiers() & QtCore.Qt.KeyboardModifier.ShiftModifier else 1.0
        v = v0 + (e.position().x() - x0) / max(1, self.width() - 12) * (self.hi - self.lo) * fine
        v = min(self.hi, max(self.lo, v))
        if fine < 1:
            self.start = (e.position().x(), v)
        self._changed(v, False)

    def mouseReleaseEvent(self, e):
        if self.start is not None:
            self.start = None
            if self.on_change is not None and self.value_ is not None:
                self.on_change(self.value_, True)
            if self.on_end is not None:
                self.on_end()

    def mouseDoubleClickEvent(self, e):
        if self.default is not None:
            self._changed(self.default, True)

    def wheelEvent(self, e):
        n = 1 if e.angleDelta().y() > 0 else -1
        fine = 0.1 if e.modifiers() & QtCore.Qt.KeyboardModifier.ShiftModifier else 1.0
        self._changed((self.value_ if self.value_ is not None else self.lo) + n * self.step * fine, True)
        e.accept()


class RangeSlider(QtWidgets.QWidget):
    """A low and a high value along one groove from `lo` to `hi` (a key's saturation,
    brightness and clip): drag either knob (the nearer one to the press; Shift finely),
    or between them to move both; double-click for `default`. `on_change((a, b), final)`;
    `on_begin()` and `on_end()` round a drag."""

    def __init__(self, ctx, lo=0.0, hi=1.0, values=(0.0, 1.0), default=None, on_change=None, on_begin=None, on_end=None, decimals=2):
        super().__init__()
        self.ctx, self.lo, self.hi = ctx, lo, hi
        self.values_ = tuple(values)
        self.default = tuple(default) if default is not None else None
        self.on_change, self.on_begin, self.on_end, self.decimals = on_change, on_begin, on_end, decimals
        self.start = None  # (x, which: 0, 1 or "both", the values then)
        self.setFixedHeight(16)
        self.setMinimumWidth(60)
        self.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)

    def set_values(self, a, b):
        self.values_ = (a, b)
        self.update()

    def values(self):
        return self.values_

    def x_of(self, v):
        return 6 + (min(self.hi, max(self.lo, v)) - self.lo) / max(1e-12, self.hi - self.lo) * (self.width() - 12)

    def paintEvent(self, _):
        t = self.ctx.theme
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        y = self.height() / 2
        p.setPen(round_pen(t.color("line_strong"), 2))
        p.drawLine(QtCore.QPointF(6, y), QtCore.QPointF(self.width() - 6, y))
        a, b = (self.x_of(v) for v in self.values_)
        p.setPen(round_pen(t.color("text_dim"), 2))
        p.drawLine(QtCore.QPointF(a, y), QtCore.QPointF(b, y))
        p.setPen(QtCore.Qt.PenStyle.NoPen)
        p.setBrush(t.color("text_bright") if self.isEnabled() else t.color("text_dim"))
        for x in (a, b):
            p.drawEllipse(QtCore.QPointF(x, y), 5, 5)

    def _changed(self, a, b, final):
        a = round(min(self.hi, max(self.lo, a)), self.decimals)
        b = round(min(self.hi, max(self.lo, b)), self.decimals)
        if a > b:
            a, b = b, a
        if (a, b) != self.values_ or final:
            self.values_ = (a, b)
            self.update()
            if self.on_change is not None:
                self.on_change((a, b), final)

    def mousePressEvent(self, e):
        if e.button() != QtCore.Qt.MouseButton.LeftButton:
            return
        x = e.position().x()
        xa, xb = (self.x_of(v) for v in self.values_)
        if xa + 6 < x < xb - 6:
            which = "both"
        else:
            which = 0 if abs(x - xa) <= abs(x - xb) else 1
        self.start = (x, which, self.values_)
        if self.on_begin is not None:
            self.on_begin()

    def mouseMoveEvent(self, e):
        if self.start is None:
            return
        x0, which, (a0, b0) = self.start
        fine = 0.1 if e.modifiers() & QtCore.Qt.KeyboardModifier.ShiftModifier else 1.0
        dv = (e.position().x() - x0) / max(1, self.width() - 12) * (self.hi - self.lo) * fine
        if which == "both":
            dv = min(max(dv, self.lo - a0), self.hi - b0)
            self._changed(a0 + dv, b0 + dv, False)
        elif which == 0:
            self._changed(min(a0 + dv, b0), b0, False)
        else:
            self._changed(a0, max(b0 + dv, a0), False)

    def mouseReleaseEvent(self, e):
        if self.start is not None:
            self.start = None
            if self.on_change is not None:
                self.on_change(self.values_, True)
            if self.on_end is not None:
                self.on_end()

    def mouseDoubleClickEvent(self, e):
        if self.default is not None:
            self._changed(self.default[0], self.default[1], True)


class Toggle(QtWidgets.QAbstractButton):
    """A switch, with its label to the right: on or off, at once (where a checkbox is a
    choice kept for later)."""

    def __init__(self, ctx, text="", checked=False, on_change=None):
        super().__init__()
        self.ctx = ctx
        self.setText(text)
        self.setCheckable(True)
        self.setChecked(checked)
        self.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        if on_change is not None:
            self.toggled.connect(on_change)

    def sizeHint(self):
        fm = QtGui.QFontMetrics(self.font())
        h = int(self.ctx.theme.size("control_h"))
        return QtCore.QSize(30 + (fm.horizontalAdvance(self.text()) + 8 if self.text() else 0), h)

    def paintEvent(self, _):
        t = self.ctx.theme
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        y = self.height() / 2
        track = QtCore.QRectF(1, y - 7, 26, 14)
        on = self.isChecked()
        p.setPen(QtGui.QPen(t.color("line_strong"), 1))
        p.setBrush(t.color("text_bright" if on and self.isEnabled() else "sunken"))
        p.drawRoundedRect(track, 7, 7)
        p.setPen(QtCore.Qt.PenStyle.NoPen)
        p.setBrush(t.color("primary_text" if on else "text_dim"))
        p.drawEllipse(QtCore.QPointF(track.right() - 7 if on else track.left() + 7, y), 5, 5)
        if self.text():
            p.setPen(t.color("text" if self.isEnabled() else "text_dim"))
            p.setFont(self.font())
            p.drawText(QtCore.QRectF(34, 0, self.width() - 34, self.height()), int(QtCore.Qt.AlignmentFlag.AlignVCenter), self.text())


class Banner(QtWidgets.QFrame):
    """A notice across a panel or a window (rule 7): a 3 px stripe in its `tone` (info,
    warn, ok, danger), a `title` in strong text and `text` after it, buttons on the
    right ([(label, on_click or command, kind)]), and a close if `closable`. Hold
    notices, Sync mode, AI preview, the multicam bar, strays, generating, fast-track and
    the default-interface notice are this."""

    def __init__(self, ctx, title, text="", tone="info", buttons=(), closable=False, on_close=None):
        super().__init__()
        self.ctx, self.tone = ctx, tone if tone in TONES else "info"
        lay = QtWidgets.QHBoxLayout(self)
        sp = int(ctx.theme.size("space_3"))
        lay.setContentsMargins(sp + 3, int(ctx.theme.size("space_2")), int(ctx.theme.size("space_2")), int(ctx.theme.size("space_2")))
        lay.setSpacing(int(ctx.theme.size("space_2")))
        self.title = QtWidgets.QLabel()
        f = QtGui.QFont(ctx.theme.font("ui"))
        f.setWeight(QtGui.QFont.Weight.DemiBold)
        self.title.setFont(f)
        lay.addWidget(self.title)
        self.text = QtWidgets.QLabel()
        self.text.setForegroundRole(QtGui.QPalette.ColorRole.PlaceholderText)
        # Its text wraps, so a long notice never holds its panel wider than the panel can be
        # (a panel gives way to 400 px: the design guide's anatomy).
        self.text.setWordWrap(True)
        self.text.setMinimumWidth(1)
        lay.addWidget(self.text, 1)
        self.buttons = []
        for b in buttons:
            label, what = b[0], b[1]
            kind = b[2] if len(b) > 2 else "secondary"
            key = b[3] if len(b) > 3 else True
            btn = Button(ctx, label, kind=kind, command=what if isinstance(what, str) else "", on_click=None if isinstance(what, str) else what, key=key)
            btn.setFocusPolicy(QtCore.Qt.FocusPolicy.NoFocus)
            lay.addWidget(btn)
            self.buttons.append(btn)
        if closable:
            x = QtWidgets.QToolButton(text="✕")
            x.setAutoRaise(True)
            x.setToolTip(TX.tr("Close"))
            x.clicked.connect(on_close or self.hide)
            lay.addWidget(x)
        self.set_text(title, text)
        self.setMinimumHeight(int(ctx.theme.size("control_h")) + int(ctx.theme.size("space_2")) * 2)

    def set_text(self, title, text=""):
        self.title.setText(title)
        self.title.setVisible(bool(title))
        self.text.setText(text)

    def insert(self, w):
        """A widget of the banner's own (a progress bar, say) before its buttons."""
        lay = self.layout()
        at = lay.indexOf(self.buttons[0]) if self.buttons else lay.count()
        lay.insertWidget(at, w)
        return w

    def set_tone(self, tone):
        self.tone = tone if tone in TONES else "info"
        self.update()

    def paintEvent(self, _):
        t = self.ctx.theme
        p = QtGui.QPainter(self)
        p.fillRect(self.rect(), t.color("raised"))
        p.fillRect(QtCore.QRect(0, 0, 3, self.height()), t.color(self.tone))
        p.setPen(t.color("line"))
        p.drawLine(0, self.height() - 1, self.width(), self.height() - 1)


class SpanBar(QtWidgets.QWidget):
    """How much of a range is done, and where: `set((first, last), [(a, b), ...])` fills
    each span a to b (inclusive) over first..last in the theme's info color (an
    automatic mask's propagated frames over its item)."""

    def __init__(self, ctx):
        super().__init__()
        self.ctx = ctx
        self.span = (0, 0)
        self.done = []
        self.setMinimumHeight(int(ctx.theme.size("space_3")))
        self.setSizePolicy(QtWidgets.QSizePolicy.Policy.Expanding, QtWidgets.QSizePolicy.Policy.Fixed)

    def set(self, span, done):
        self.span, self.done = span, list(done)
        self.update()

    def paintEvent(self, _):
        t = self.ctx.theme
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        h = t.size("space_2")
        r = QtCore.QRectF(0, (self.height() - h) / 2, self.width(), h)
        p.setPen(QtCore.Qt.PenStyle.NoPen)
        p.setBrush(t.color("sunken"))
        p.drawRoundedRect(r, h / 2, h / 2)
        lo, hi = self.span
        n = hi - lo + 1
        if n <= 0:
            return
        p.setBrush(t.color("info"))
        for a, b in self.done:
            a, b = max(a, lo), min(b, hi)
            if b >= a:
                x0 = r.left() + r.width() * (a - lo) / n
                x1 = r.left() + r.width() * (b - lo + 1) / n
                p.drawRoundedRect(QtCore.QRectF(x0, r.top(), max(x1 - x0, 2.0), h), h / 2, h / 2)


class Section(QtWidgets.QWidget):
    """A section of a panel's settings (rule 8): a header (its chevron, its title in the
    label font, its own buttons on the right: a reset, a remove, a switch) over its body,
    folded and unfolded by a click anywhere on the header but its buttons. `body` is a
    QWidget for its rows. set_dot puts a dot after the title (`in_use`): something in it
    is set, seen while it is folded; set_open folds it without calling on_fold."""

    def __init__(self, ctx, title, open=True, actions=(), on_fold=None):
        super().__init__()
        self.ctx, self.on_fold = ctx, on_fold
        outer = QtWidgets.QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        self.head = QtWidgets.QWidget()
        self.head.setFixedHeight(int(ctx.theme.size("row_h")) + 4)
        hl = QtWidgets.QHBoxLayout(self.head)
        hl.setContentsMargins(0, 0, 0, 0)
        hl.setSpacing(int(ctx.theme.size("space_2")))
        self.chevron = QtWidgets.QToolButton()
        self.chevron.setAutoRaise(True)
        self.chevron.setArrowType(QtCore.Qt.ArrowType.DownArrow if open else QtCore.Qt.ArrowType.RightArrow)
        self.chevron.setFixedSize(16, 16)
        self.chevron.clicked.connect(self.toggle)
        hl.addWidget(self.chevron)
        self.label = QtWidgets.QLabel(title)
        self.label.setFont(ctx.theme.font("label"))
        self.label.setForegroundRole(QtGui.QPalette.ColorRole.PlaceholderText)
        hl.addWidget(self.label)
        self.dot = InUseDot(ctx)
        self.dot.hide()
        hl.addWidget(self.dot)
        hl.addStretch(1)
        self.head.mousePressEvent = lambda e: self.toggle() if e.button() == QtCore.Qt.MouseButton.LeftButton else None
        for a in actions:
            hl.addWidget(a)
        outer.addWidget(self.head)
        self.body = QtWidgets.QWidget()
        self.rows = QtWidgets.QVBoxLayout(self.body)
        self.rows.setContentsMargins(int(ctx.theme.size("space_3")) + 16, 0, 0, int(ctx.theme.size("space_3")))
        self.rows.setSpacing(int(ctx.theme.size("space_1")))
        outer.addWidget(self.body)
        self.body.setVisible(open)

    def add(self, w):
        self.rows.addWidget(w)
        return w

    def is_open(self):
        return self.body.isVisible() or not self.body.isHidden()

    def toggle(self):
        open_ = self.body.isHidden()
        self.set_open(open_)
        if self.on_fold is not None:
            self.on_fold(open_)

    def set_open(self, open_):
        self.body.setVisible(open_)
        self.chevron.setArrowType(QtCore.Qt.ArrowType.DownArrow if open_ else QtCore.Qt.ArrowType.RightArrow)

    def set_dot(self, on, tip=""):
        self.dot.setVisible(on)
        self.dot.setToolTip(tip)


class InUseDot(QtWidgets.QWidget):
    """A section header's dot (`in_use`): something in the section is set."""

    def __init__(self, ctx):
        super().__init__()
        self.ctx = ctx
        self.setFixedSize(10, 10)

    def paintEvent(self, _):
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        p.setPen(QtCore.Qt.PenStyle.NoPen)
        p.setBrush(self.ctx.theme.color("in_use"))
        p.drawEllipse(QtCore.QRectF(1.5, 1.5, 7, 7))


class ScrubLabel(QtWidgets.QLabel):
    """A parameter's name: dragged sideways, it scrubs its number (Shift finely)."""

    def __init__(self, text, field):
        super().__init__(text)
        self.field = field
        self.start = None
        self.setCursor(QtCore.Qt.CursorShape.SizeHorCursor)

    def mousePressEvent(self, e):
        if e.button() == QtCore.Qt.MouseButton.LeftButton:
            self.start = e.position().x()

    def mouseMoveEvent(self, e):
        if self.start is None:
            return
        dx = e.position().x() - self.start
        fine = 0.1 if e.modifiers() & QtCore.Qt.KeyboardModifier.ShiftModifier else 1.0
        n = int(dx / 4)
        if n:
            self.field.nudge(n * fine, final=False)
            self.start += n * 4

    def mouseReleaseEvent(self, e):
        if self.start is not None:
            self.start = None
            v = self.field.value()
            if v is not None and self.field.on_change is not None:
                self.field.on_change(v, True)


class ParamRow(QtWidgets.QWidget):
    """A setting in a section (rule 8): its name (drag it to scrub) · slider · number ·
    unit, and `keys` (the keyframe buttons, or any widget) at the end. The slider and the
    number move together; `on_change(v, final)` as theirs."""

    def __init__(self, ctx, name, lo=0.0, hi=1.0, value=0.0, default=None, unit="", decimals=0, on_change=None, keys=None, slider=True, on_begin=None, on_end=None):
        super().__init__()
        self.ctx, self.on_change = ctx, on_change
        lay = QtWidgets.QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(int(ctx.theme.size("space_3")))
        self.setFixedHeight(int(ctx.theme.size("row_h")) + 2)
        self.number = NumberField(ctx, value, lo, hi, decimals, unit, on_change=self._from_number)
        self.name = ScrubLabel(name, self.number)
        self.name.setMinimumWidth(96)
        self.name.setForegroundRole(QtGui.QPalette.ColorRole.PlaceholderText)
        lay.addWidget(self.name)
        self.slider = Slider(ctx, lo, hi, value, default, on_change=self._from_slider, on_begin=on_begin, on_end=on_end, decimals=decimals) if slider else None
        if self.slider is not None:
            lay.addWidget(self.slider, 1)
        else:
            lay.addStretch(1)
        lay.addWidget(self.number)
        if keys is not None:
            lay.addWidget(keys)

    def _from_slider(self, v, final):
        self.number.set_value(v)
        if self.on_change is not None:
            self.on_change(v, final)

    def _from_number(self, v, final):
        if self.slider is not None:
            self.slider.set_value(v)
        if self.on_change is not None:
            self.on_change(v, final)

    def set_value(self, v):
        self.number.set_value(v)
        if self.slider is not None:
            self.slider.set_value(v)

    def value(self):
        return self.number.value()


def dim(w):
    """A label's text in the theme's dim color (the palette's placeholder role): no
    style sheet, so it follows the theme."""
    w.setForegroundRole(QtGui.QPalette.ColorRole.PlaceholderText)
    return w


def strong(w):
    """A label's text semibold."""
    f = w.font()
    f.setWeight(QtGui.QFont.Weight.DemiBold)
    w.setFont(f)
    return w


def tone(w, theme, colour):
    """A widget's text in one of the theme's colors (`colour` its name: "warn", "error",
    "record_monitor"…)."""
    pal = w.palette()
    c = theme.color(colour)
    for role in (QtGui.QPalette.ColorRole.WindowText, QtGui.QPalette.ColorRole.Text, QtGui.QPalette.ColorRole.ButtonText):
        pal.setColor(role, c)
    w.setPalette(pal)
    return w


def working(w, theme, on=True):
    """A status line's text in the warning color while its work runs (`on`), so a line
    saying Loading… or Reading… is seen; dim again once the work has ended."""
    if on:
        w.setForegroundRole(QtGui.QPalette.ColorRole.WindowText)
        return tone(w, theme, "warn")
    w.setPalette(QtGui.QPalette())
    return dim(w)


def heading(w, theme=None):
    """A small heading above a group of rows: the label font (or, with no theme to hand,
    the widget's own a size smaller, spaced), dim (rule 8's title)."""
    if theme is not None:
        w.setFont(theme.font("label"))
    else:
        f = w.font()
        f.setPointSizeF(max(7.0, f.pointSizeF() * 0.85))
        f.setWeight(QtGui.QFont.Weight.DemiBold)
        f.setLetterSpacing(QtGui.QFont.SpacingType.AbsoluteSpacing, 0.6)
        w.setFont(f)
    return dim(w)


def link(b, theme):
    """A flat text button in the link color (Show more, Details ▸)."""
    b.setProperty("kind", "ghost")
    if isinstance(b, QtWidgets.QToolButton):
        b.setAutoRaise(True)
    return tone(b, theme, "link")


def fill(w, theme, colour):
    """A widget's background one of the theme's colors (a passage, a card): no style
    sheet."""
    w.setAutoFillBackground(True)
    pal = w.palette()
    pal.setColor(QtGui.QPalette.ColorRole.Window, theme.color(colour))
    w.setPalette(pal)
    return w


class ShellCtx:
    """A context for controls built outside a panel (a bar the shell owns): its theme and
    shell."""

    def __init__(self, shell):
        self._shell = shell

    @property
    def theme(self):
        return self._shell.theme


def gallery(ctx):
    """Every control in each of its states, laid out as the design board's Controls row
    (the controls check builds it, and it is a picture of the family to look at)."""
    w = QtWidgets.QWidget()
    form = QtWidgets.QFormLayout(w)
    sp = int(ctx.theme.size("space_3"))
    form.setContentsMargins(sp * 2, sp * 2, sp * 2, sp * 2)
    form.setHorizontalSpacing(sp * 3)
    form.setVerticalSpacing(sp)

    def row(label, *widgets):
        h = QtWidgets.QWidget()
        hl = QtWidgets.QHBoxLayout(h)
        hl.setContentsMargins(0, 0, 0, 0)
        hl.setSpacing(int(ctx.theme.size("space_2")))
        for x in widgets:
            hl.addWidget(x)
        hl.addStretch(1)
        form.addRow(label, h)
        return widgets

    snap = IconButton(ctx, "timeline.snapping", checkable=True)
    snap.setChecked(True)
    row(TX.tr("Icon button"), IconButton(ctx, "editbrain.undo"), snap, IconButton(ctx, "editbrain.redo"))
    row(TX.tr("Text button"), Button(ctx, TX.tr("Cancel"), kind="ghost"), Button(ctx, TX.tr("Show")), Button(ctx, TX.tr("Render"), kind="primary", command="output.render"),
        Button(ctx, TX.tr("Delete"), kind="danger"), Button(ctx, TX.tr("Fix words"), command="transcript.fix"))
    row(TX.tr("Segmented"), Segmented(ctx, [("list", TX.tr("List")), ("frames", TX.tr("Frames"))], "frames"),
        Segmented(ctx, [("org", TX.tr("Org")), ("auto", TX.tr("Auto")), ("prx", TX.tr("Prx")), ("2", "1/2"), ("4", "1/4"), ("8", "1/8")], "auto"))
    find = QtWidgets.QLineEdit()
    find.setPlaceholderText(TX.tr("Find a bin"))
    find.setFixedHeight(int(ctx.theme.size("control_h")))
    row(TX.tr("Fields"), find, NumberField(ctx, 1920, 0, 8192), NumberField(ctx, 45, -360, 360, unit="°"))
    cb = QtWidgets.QCheckBox(TX.tr("Show it too"))
    cb.setChecked(True)
    row(TX.tr("Choice"), QtWidgets.QCheckBox(TX.tr("Invert")), cb, Toggle(ctx, TX.tr("Bypass")), Toggle(ctx, TX.tr("Linear light"), True))
    row(TX.tr("Slider"), Slider(ctx, 0, 100, 30, 50), Slider(ctx, 0, 100, 60, 50))
    row(TX.tr("Key chip"), KeyChip(ctx, text="Ctrl+Shift+M"), KeyChip(ctx, "edit.undo"))
    sec = Section(ctx, TX.tr("Border and shadow"), actions=[IconButton(ctx, "editbrain.undo", tip=TX.tr("Reset"), size="sm")])
    sec.add(ParamRow(ctx, TX.tr("Opacity"), 0, 100, 100, 100, "%"))
    sec.add(ParamRow(ctx, TX.tr("Softness"), 0, 50, 8, 0, "px"))
    form.addRow(TX.tr("Section"), sec)
    form.addRow(TX.tr("Banner"), Banner(ctx, TX.tr("Sync mode"), TX.tr("4 Slip the sound"), tone="warn", buttons=[(TX.tr("Make the synced clip"), lambda: None, "primary"), (TX.tr("Clear"), lambda: None)]))
    form.addRow("RangeSlider", RangeSlider(ctx, 0, 100, (12, 80), default=(0, 100), decimals=0))
    spans = SpanBar(ctx)
    spans.set((0, 239), [(40, 120), (150, 170)])
    form.addRow("SpanBar", spans)
    return w
