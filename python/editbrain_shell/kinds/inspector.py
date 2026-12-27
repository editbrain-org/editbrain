"""The Inspector panel: the Transform and compositing of the picture items chosen in the
timeline, or of the one under the record monitor's playhead. A tab beside Color
(Window ▸ Tools ▸ Inspector, Ctrl+Shift+I).

Its sections (Fold): every header always there, those that don't apply to what is chosen
grayed (a sound clip has Inserts, not Transform), their tips saying what they are for;
folded but Transform, Caption and any in use, each made the
first time it opens (the Inspector opened in 105 ms with all made).
Opened or folded from its header it stays so (FOLDS_PREF). A dot on a
header: something in it is set, its tip saying what.

Transform: position (pixels), scale (percent, X and Y locked together by the chain
link unless unlocked), rotation (degrees clockwise), the anchor it turns about, flip,
and crop (percent of the picture off each side). Border and shadow: rounded corners, a border (width, color, opacity,
outside, center or inside the edge) and a drop shadow (color, opacity, distance, angle,
softness), in sequence pixels. Compositing: opacity, the blend mode
and the alpha. Mask: a rectangle or ellipse on the picture (center, width and height as
percent of it, feather in pixels), inverted or not. Track matte: another picture track
whose picture keeps this one by its alpha or brightness (that track not shown). Effects: + Add effect puts a blur,
sharpening, a vignette or a mosaic at the end of the list, done in order after the
correction and before the Transform; each turns off with its box, moves up or down
(▲ ▼) and comes off (✕). Each number has a slider; drag it or the setting's name (Shift finely),
or turn the wheel over any of them (a step a notch, Shift a tenth, Ctrl ten): tried as
it goes and kept as one undo step; a typed number is one step; double-click a name or
slider puts it back. With several items chosen
a setting they differ on is blank, and setting it gives them all that value."""

from PySide6 import QtCore, QtGui, QtWidgets

from editbrain import registry
from editbrain import text as TX
from editbrain_shell import correction as C
from editbrain_shell import controls as CT
from editbrain_shell import help as H
from editbrain_shell import icons
from editbrain_shell import inspector as I
from editbrain_shell import keyframes as K
from editbrain_shell.key_button import KeyButton
from editbrain_shell import menus as M
from editbrain_shell import transforming as T


def wheeled(field, e):
    """A wheel turned over a field, its name or its slider: a step a notch (Shift a
    tenth, Ctrl ten), a run of notches one undo step."""
    d = e.angleDelta().y() or e.angleDelta().x()  # Shift turns some wheels sideways
    if not d or not field.isEnabled():
        e.ignore()
        return
    mods = e.modifiers()
    k = 0.1 if mods & QtCore.Qt.KeyboardModifier.ShiftModifier else 10.0 if mods & QtCore.Qt.KeyboardModifier.ControlModifier else 1.0
    field.owner.wheel(field, d / 120 * field.notch * k)
    e.accept()


class Scrub(QtWidgets.QLabel):
    """A setting's name: drag it sideways to change its field (Shift finely), turn the
    wheel over it, double-click for its default."""

    def __init__(self, text, field):
        super().__init__(text)
        self.field = field
        self.start = None
        self.setCursor(QtCore.Qt.CursorShape.SizeHorCursor)
        H.tag(self, "panel/inspector")

    def mousePressEvent(self, e):
        if e.button() == QtCore.Qt.MouseButton.LeftButton and self.field.isEnabled():
            self.start = (e.position().x(), self.field.number())
            self.field.owner.begin(TX.tr("Inspector {setting}", setting=self.field.title))

    def mouseMoveEvent(self, e):
        if self.start is None:
            return
        x0, v0 = self.start
        fine = 0.1 if e.modifiers() & QtCore.Qt.KeyboardModifier.ShiftModifier else 1.0
        v = (v0 if v0 is not None else self.field.default) + (e.position().x() - x0) * self.field.step * fine
        if fine < 1:
            self.start = (e.position().x(), v)
        self.field.changed(v)

    def mouseReleaseEvent(self, e):
        if self.start is not None:
            self.start = None
            self.field.owner.finish()

    def mouseDoubleClickEvent(self, e):
        self.field.changed(self.field.default, TX.tr("Reset {setting}", setting=self.field.title))

    def wheelEvent(self, e):
        wheeled(self.field, e)


class Number(QtWidgets.QLineEdit):
    """A number typed, blank where the chosen items differ; Enter or leaving it sets it,
    the wheel over it steps it. `notch` is a wheel notch's step."""

    def __init__(self, owner, title, lo, hi, step, default, decimals, on_change, unit="", notch=1.0):
        super().__init__()
        self.owner, self.title = owner, title
        self.lo, self.hi, self.step, self.default, self.decimals = lo, hi, step, default, decimals
        self.notch = notch
        self.on_change = on_change
        self.slider = None
        self.setFixedWidth(64)
        self.setAlignment(QtCore.Qt.AlignmentFlag.AlignRight)
        self.setPlaceholderText("—")
        self.setFocusPolicy(QtCore.Qt.FocusPolicy.ClickFocus)
        if unit:
            self.setToolTip(f"{title}, {unit}")
        self.editingFinished.connect(self.typed)
        self.shown = None

    def show_value(self, v):
        self.shown = v
        self.setText("" if v is None else f"{v:.{self.decimals}f}")
        if self.slider is not None:
            self.slider.update()

    def number(self):
        return self.shown

    def typed(self):
        if self.owner.filling:
            return
        try:
            v = float(self.text())
        except ValueError:
            self.show_value(self.shown)
            return
        if self.shown is not None and abs(v - self.shown) < 10 ** -self.decimals / 2:
            return
        self.changed(v)

    def changed(self, v, label=None):
        v = min(self.hi, max(self.lo, v))
        self.show_value(v)
        self.on_change(v, label or TX.tr("Inspector {setting}", setting=self.title))

    def wheelEvent(self, e):
        wheeled(self, e)


class Slider(QtWidgets.QWidget):
    """A field's value along a groove from lo to hi (a typed value past an end sits at
    it): drag (Shift finely), the wheel steps it, double-click for its default."""

    def __init__(self, owner, field, lo, hi):
        super().__init__()
        self.owner, self.field = owner, field
        self.lo, self.hi = lo, hi
        field.slider = self
        self.start = None
        self.setFixedHeight(16)
        self.setMinimumWidth(60)
        H.tag(self, "panel/inspector")

    def set_range(self, lo, hi):
        if (lo, hi) != (self.lo, self.hi):
            self.lo, self.hi = lo, hi
            self.update()

    def x_of(self, v):
        return 6 + (min(self.hi, max(self.lo, v)) - self.lo) / (self.hi - self.lo) * (self.width() - 12)

    def paintEvent(self, _):
        t = self.owner.ctx.theme
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        y = self.height() / 2
        p.setPen(QtGui.QPen(t.color("track_line"), 3))
        p.drawLine(QtCore.QPointF(6, y), QtCore.QPointF(self.width() - 6, y))
        if self.lo < self.field.default < self.hi:
            d = self.x_of(self.field.default)
            p.setPen(QtGui.QPen(t.color("text_dim"), 1))
            p.drawLine(QtCore.QPointF(d, y - 5), QtCore.QPointF(d, y + 5))
        v = self.field.number()
        if v is None:
            return
        p.setPen(QtCore.Qt.PenStyle.NoPen)
        p.setBrush(t.color("text_bright") if self.isEnabled() else t.color("text_dim"))
        p.drawEllipse(QtCore.QPointF(self.x_of(v), y), 5, 5)

    def mousePressEvent(self, e):
        if e.button() != QtCore.Qt.MouseButton.LeftButton:
            return
        v = self.field.number()
        self.start = (e.position().x(), self.field.default if v is None else min(self.hi, max(self.lo, v)))
        self.owner.begin(TX.tr("Inspector {setting}", setting=self.field.title))

    def mouseMoveEvent(self, e):
        if self.start is None:
            return
        x0, v0 = self.start
        fine = 0.1 if e.modifiers() & QtCore.Qt.KeyboardModifier.ShiftModifier else 1.0
        v = v0 + (e.position().x() - x0) / max(1, self.width() - 12) * (self.hi - self.lo) * fine
        v = min(self.hi, max(self.lo, v))
        if fine < 1:
            self.start = (e.position().x(), v)
        self.field.changed(round(v, self.field.decimals))

    def mouseReleaseEvent(self, e):
        if self.start is not None:
            self.start = None
            self.owner.finish()

    def mouseDoubleClickEvent(self, e):
        self.field.changed(self.field.default, TX.tr("Reset {setting}", setting=self.field.title))

    def wheelEvent(self, e):
        wheeled(self.field, e)


# Each row's setting and its part, for its keyframes (keyframes.py's names).
ROW_KEYS = {
    "x": ("position", 0), "y": ("position", 1), "scale_x": ("scale", 0), "scale_y": ("scale", 1), "rotation": ("rotation", 0),
    "anchor_x": ("anchor", 0), "anchor_y": ("anchor", 1), "crop_left": ("crop", 0), "crop_right": ("crop", 1), "crop_top": ("crop", 2),
    "crop_bottom": ("crop", 3), "corner_radius": ("corner_radius", 0), "border_width": ("border_width", 0),
    "border_opacity": ("border_opacity", 0), "shadow_opacity": ("shadow_opacity", 0), "shadow_distance": ("shadow_distance", 0),
    "shadow_angle": ("shadow_angle", 0), "shadow_softness": ("shadow_softness", 0), "opacity": ("opacity", 0),
}


class SoloButton(QtWidgets.QToolButton):
    """A setting's solo: an S in its color, filled with it while soloed (drawn here, not
    by a style sheet, so the panel shows quickly)."""

    def __init__(self, colour):
        super().__init__()
        self.colour = QtGui.QColor(colour)
        self.setCheckable(True)
        self.setAutoRaise(True)
        self.setFixedSize(18, 18)
        self.setFocusPolicy(QtCore.Qt.FocusPolicy.NoFocus)

    def paintEvent(self, e):
        p = QtGui.QPainter(self)
        r = QtCore.QRectF(self.rect()).adjusted(2, 2, -2, -2)
        c = self.colour if self.isEnabled() else self.palette().color(QtGui.QPalette.ColorRole.PlaceholderText)
        if self.isChecked():
            p.fillRect(r, c)
            p.setPen(QtGui.QColor("black"))
        else:
            p.setPen(c)
        p.drawText(r, QtCore.Qt.AlignmentFlag.AlignCenter, "S")


class KeyControls(QtWidgets.QWidget):
    """A setting's keyframe controls at its row's right: solo (S, in the setting's color:
    its track's drawer shows only this line), the previous key, the key at the playhead
    (add or take off), the next key."""

    def __init__(self, owner, name, part=0):
        super().__init__()
        self.owner, self.name, self.part = owner, name, part
        lay = QtWidgets.QHBoxLayout(self)
        lay.setContentsMargins(4, 0, 0, 0)
        lay.setSpacing(0)
        colour = K.colour(name)
        self.solo = SoloButton(colour)
        self.solo.setToolTip(TX.tr("Solo {setting}: the track's keyframe drawer shows only its line", setting=K.label(name)))
        self.solo.clicked.connect(lambda on: owner.solo_setting(self.name, on))
        self.back = self.arrow("◀", TX.tr("The previous {setting} keyframe", setting=K.label(name)), -1)
        self.key = KeyButton(colour)
        self.key.setToolTip(TX.tr("Add a {setting} keyframe at the playhead, or take off the one there", setting=K.label(name)))
        self.key.clicked.connect(lambda: owner.toggle_key(self.name))
        self.ahead = self.arrow("▶", TX.tr("The next {setting} keyframe", setting=K.label(name)), 1)
        for w in (self.solo, self.back, self.key, self.ahead):
            lay.addWidget(w)
        H.tag(self, "panel/inspector")

    def arrow(self, text, tip, way):
        b = QtWidgets.QToolButton()
        b.setText(text)
        b.setToolTip(tip)
        b.setAutoRaise(True)
        b.setFixedSize(14, 18)
        b.setFocusPolicy(QtCore.Qt.FocusPolicy.NoFocus)
        b.clicked.connect(lambda: self.owner.go_key(self.name, way))
        return b

    def show_state(self, solo, can_key, has_keys, on_key, before, after):
        self.solo.setChecked(solo)
        self.key.setEnabled(can_key)
        self.key.has_keys, self.key.on_key = has_keys, on_key
        self.key.update()
        self.back.setEnabled(before)
        self.ahead.setEnabled(after)


def choice(entries, on_pick, tag):
    """A list to pick from, its entries [(value, label)] (None a separator) made in one go
    (a model filled, then given to the box: item by item, the blend modes alone took a
    fifth of the Inspector's opening)."""
    b = H.tag(QtWidgets.QComboBox(), tag)
    b.setFocusPolicy(QtCore.Qt.FocusPolicy.ClickFocus)
    model = QtGui.QStandardItemModel(b)
    for e in entries:
        if e is None:
            it = QtGui.QStandardItem()
            it.setData("separator", QtCore.Qt.ItemDataRole.AccessibleDescriptionRole)
            it.setFlags(QtCore.Qt.ItemFlag.NoItemFlags)
        else:
            it = QtGui.QStandardItem(TX.tr(e[1]))
            it.setData(e[0], QtCore.Qt.ItemDataRole.UserRole)
        model.appendRow(it)
    b.setModel(model)
    b.activated.connect(lambda i: on_pick(b.itemData(i)))
    return b


def heading(text):
    h = QtWidgets.QLabel(text)
    f = h.font()
    f.setBold(True)
    h.setFont(f)
    return h


FOLDS_PREF = "inspector.sections"  # {section: open}: as the user last left each, on this machine
PICTURE_FOLDS = ("transform", "mask", "paint", "stabilize", "matte", "frame", "compositing", "effects", "ofx")
DEFAULT_OPEN = ("transform", "caption")  # open until the user folds them; the rest when in use


class Fold:
    """One of the Inspector's sections: its header always there, its rows made the first
    time it opens, then kept (every section made at once, the Inspector took 105 ms to
    open). Its dot says something in it is set."""

    def __init__(self, panel, key, title, make, reset=None, before=()):
        self.panel, self.key, self.make, self.title = panel, key, make, title
        acts = list(before)
        if reset:
            b = CT.IconButton(panel.ctx, reset, on_click=lambda n=reset: panel.ctx.run(n), size="sm")
            H.tag(b, reset)
            acts.append(b)
        self.sec = CT.Section(panel.ctx, title.upper(), open=False, actions=acts, on_fold=self.folded)
        H.tag(self.sec, "panel/inspector")
        self.built = False
        self.applies = False

    def folded(self, open_):
        if open_:
            self.build()
        self.panel.remember_fold(self.key, open_)

    def set_open(self, on):
        if on:
            self.build()
        self.sec.set_open(on)

    def is_open(self):
        return self.built and not self.sec.body.isHidden()

    def build(self):
        if self.built:
            return
        self.built = True
        w = self.make()
        if w is not None:
            self.sec.add(w)
        self.panel.fill(self.key)


@registry.panel("inspector", "Inspector")
class Inspector(registry.Panel):

    scrolls = True
    keys = {"delete": "inspector.delete_chosen", "backspace": "inspector.delete_chosen"}

    @registry.panel_action("inspector.delete_chosen", "Delete the paint strokes or mask shape clicked last")
    def delete_chosen(self):
        """A paint stroke and a mask shape can both be chosen in the Inspector: the one
        clicked last is what goes, the chosen strokes or the chosen mask shape, as one
        undo step. Nothing while a number is being typed (the key is the field's)."""
        last = getattr(self, "clicked_last", None)
        ps, ms = getattr(self, "paint_section", None), getattr(self, "mask_stack", None)
        if last == "paint" and ps is not None and ps.chosen:
            ps.remove()
        elif last == "mask" and ms is not None and ms.item and ms.chosen:
            ms.remove()
        else:
            self.ctx.tip(TX.tr("Click a paint stroke or a mask shape in the Inspector to choose what to delete"))
            return
        self.clicked_last = None

    def panel_menu(self, at):
        m = M.Menu(self.ctx, "inspector", TX.tr("Inspector"), help="panel/inspector", parent=self.ctx._host)
        m.command("inspector.lock_scale", checked=self.locked())
        m.command("inspector.flip_horizontal")
        m.command("inspector.flip_vertical")
        m.sep()
        m.command("inspector.copy_settings")
        m.command("inspector.paste_settings")
        m.command("inspector.paste_settings_choose")
        m.sep()
        m.command("inspector.reset_transform")
        m.command("inspector.reset_frame")
        m.command("inspector.reset_compositing")
        m.command("inspector.reset_mask")
        m.command("inspector.reset_matte")
        m.command("inspector.show_matte_track", checked=self.matte_shown())
        m.sep()
        fx = m.sub(TX.tr("Effects"), help="panel/inspector")
        for name in ("inspector.add_blur", "inspector.add_sharpen", "inspector.add_vignette", "inspector.add_mosaic"):
            fx.command(name)
        fx.sep()
        fx.command("inspector.remove_effects")
        ofx = m.sub(TX.tr("OpenFX"), help="panel/inspector")
        for name in ("ofx.add", "ofx.remove", "ofx.render", "ofx.scan"):
            ofx.command(name)
        m.sep()
        m.command("inspector.linear_blend", checked=bool(self.infos and self.infos[0].get("linear")))
        m.command("colour.window", TX.tr("Correct it in the Color tab"))
        m.exec(at)

    # What each section's own right-click offers, before what every section's does.
    SECTION_COMMANDS = {
        "transform": ("inspector.lock_scale", "inspector.flip_horizontal", "inspector.flip_vertical", None, "inspector.reset_transform"),
        "mask": ("inspector.reset_mask",),
        "matte": ("inspector.show_matte_track", None, "inspector.reset_matte"),
        "frame": ("inspector.reset_frame",),
        "compositing": ("inspector.linear_blend", None, "inspector.reset_compositing"),
        "effects": ("inspector.add_blur", "inspector.add_sharpen", "inspector.add_vignette", "inspector.add_mosaic", None, "inspector.remove_effects"),
        "ofx": ("ofx.add", "ofx.remove", "ofx.render", "ofx.scan"),
    }

    def fold_at(self, widget):
        """The section `widget` is in (its header or one of its rows), or None."""
        secs = {f.sec: f for f in self.folds.values()}
        while widget is not None:
            if widget in secs:
                return secs[widget]
            widget = widget.parentWidget()
        return None

    @staticmethod
    def field_at(widget):
        """The setting whose name or slider `widget` is, or None."""
        return widget.field if isinstance(widget, (Scrub, Slider)) else None

    def section_menu(self, fold, at, field=None):
        """A section's right-click: the clicked setting's own reset, the section's
        commands, then fold or open it, then the settings' copy and paste. The whole
        panel's menu is ⋯ and the right-click outside every section."""
        m = M.Menu(self.ctx, "inspector", fold.title, help="panel/inspector", parent=self.ctx._host)
        if field is not None:
            m.do(TX.tr("Reset {setting}", setting=field.title), lambda: field.changed(field.default, TX.tr("Reset {setting}", setting=field.title)),
                 why=None if field.isEnabled() else TX.tr("Nothing chosen has this setting"))
            m.sep()
        checks = {"inspector.lock_scale": self.locked, "inspector.show_matte_track": self.matte_shown,
                  "inspector.linear_blend": lambda: bool(self.infos and self.infos[0].get("linear"))}
        own = self.SECTION_COMMANDS.get(fold.key, ())
        for name in own:
            if name is None:
                m.sep()
            elif name in checks:
                m.command(name, checked=checks[name]())
            else:
                m.command(name)
        if own:
            m.sep()
        is_open = fold.sec.is_open()
        m.do(TX.tr("Fold this section") if is_open else TX.tr("Open this section"), fold.sec.toggle)
        m.sep()
        m.command("inspector.copy_settings")
        m.command("inspector.paste_settings")
        m.command("inspector.paste_settings_choose")
        m.exec(at)

    def menu_at(self, root, at):
        clicked = root.childAt(at)
        fold = self.fold_at(clicked)
        if fold is not None and fold.sec.isEnabled():
            self.section_menu(fold, root.mapToGlobal(at), self.field_at(clicked))
        else:
            self.ctx.panel_menu(root.mapToGlobal(at))

    # The sections (docs/design-guide.md: a long form shows only what applies).

    def remember_fold(self, key, open_):
        """A section opened or folded from its header: kept so for every item, until changed."""
        self.fold_prefs[key] = open_
        self.fold_now.pop(key, None)
        try:
            self.ctx.engine.set_preference(FOLDS_PREF, dict(self.fold_prefs))
        except Exception as ex:  # noqa: BLE001
            self.ctx.say(f"inspector: {ex}")

    def open_section(self, key):
        """Section `key` open (made if it wasn't) while the Inspector is: a command that
        works in it (Add mask, Add effect), the paint drawers, a script. Not kept as the
        user's choice."""
        f = self.folds[key]
        self.fold_now[key] = True
        f.set_open(True)
        return f

    def fill(self, key):
        """Section `key`'s rows showing what is chosen, if it has been made."""
        f = self.folds.get(key)
        if f is None or not f.built or (key in PICTURE_FOLDS and not self.infos):
            return
        was, self.filling = self.filling, True
        try:
            self.fillers[key]()
        finally:
            self.filling = was

    def show_folds(self, keys):
        """Each of `keys`: its header always there, grayed and
        folded if it doesn't apply to what is chosen, its tip saying what it is for; else
        its dot if something in it is set, open as the user left it (else the main one
        and any in use)."""
        made = {k for k in keys if self.folds[k].built}
        for key in keys:
            f = self.folds[key]
            applies, use = self.fold_state(key)
            f.applies = applies
            f.sec.setEnabled(applies)
            f.sec.head.setToolTip("" if applies else use)
            if not applies:
                f.sec.set_dot(False)
                if f.is_open():
                    f.sec.set_open(False)  # not the user's choice: it opens again when it applies
                continue
            f.sec.set_dot(bool(use), TX.tr("In use: {what}", what=use) if use else "")
            want = self.fold_prefs.get(key, self.fold_now.get(key))
            if want is None:
                want = key in DEFAULT_OPEN or bool(use)
            if want != f.is_open():
                f.set_open(want)
        return made

    def fold_state(self, key):
        """(whether section `key` applies to what is chosen, what in it is set: "" none);
        not applying, why not in place of what is set."""
        if key in PICTURE_FOLDS:
            if getattr(self, "clip_mode", False) and key != "transform":
                return False, TX.tr("For a clip in a sequence: the source monitor's clip has only a Transform of its own")
            return (False, TX.tr("For a picture clip: choose one, or park the record monitor on one")) if not self.infos else self.picture_state(key)
        if key == "speed":
            items = getattr(self, "speed_items", None) or []
            if not items:
                return False, TX.tr("For a clip: choose one in the timeline")
            SP = self.SU.SP
            pcts = sorted({SP.percent(it) for it in items})
            if any(SP.ramp(it) for it in items):
                return True, TX.tr("a speed ramp")
            odd = [p_ for p_ in pcts if p_ != 100]
            return True, ", ".join(f"{p_:g}%" for p_ in odd[:3])
        if key == "inserts":
            sound = [it for _, it in self.pieces.get("Audio", [])]
            if not sound:
                return False, TX.tr("For a sound clip: choose one in the timeline")
            from editbrain_shell import inserts_ui as IU
            names = [r["name"] + ("" if r["on"] else " (off)") for it in sound[:8] for r in IU.rows_of(self.ctx.engine, it.get("props"))]
            return True, ", ".join(dict.fromkeys(names))
        if key == "caption":
            c = self.caption
            if c is None:
                return False, TX.tr("For a caption cue: choose one in the timeline")
            return True, ", ".join(w for w, on in ((TX.tr("its own style"), c.get("style")), (TX.tr("its own place"), c.get("position"))) if on)
        return True, ""

    def picture_state(self, key):
        """A picture section's (applies, in use) from the items' settings."""
        comps = [i["compositing"] for i in self.infos]
        d = I.DEFAULTS
        said = []

        def note(text):
            if text not in said:
                said.append(text)
        if key == "transform":
            for c in comps:
                if c["position"] != d["position"]:
                    note(TX.tr("position"))
                if c["scale"] != d["scale"]:
                    sx, sy = c["scale"]
                    note(TX.tr("scale {percent}%", percent=f"{sx * 100:g}") if abs(sx - sy) < 1e-9 else TX.tr("scale"))
                if c["rotation"] != d["rotation"]:
                    note(TX.tr("rotation {degrees}°", degrees=f"{c['rotation']:g}"))
                if c["anchor"] != d["anchor"]:
                    note(TX.tr("anchor"))
                if any(c["flip"]):
                    note(TX.tr("flipped"))
                if any(c["crop"]):
                    note(TX.tr("crop"))
        elif key == "frame":
            for c in comps:
                for k, text in (("corner_radius", TX.tr("rounded corners")), ("border", TX.tr("border")), ("shadow", TX.tr("drop shadow"))):
                    if c[k]:
                        note(text)
        elif key == "compositing":
            for c in comps:
                if c["opacity"] != d["opacity"]:
                    note(TX.tr("opacity {percent}%", percent=f"{c['opacity'] * 100:g}"))
                if c["blend"] != d["blend"]:
                    title = dict(e for e in I.BLENDS if e).get(c["blend"])
                    note(TX.tr(title) if title else c["blend"])
                if c["alpha"] != d["alpha"]:
                    title = dict(I.ALPHAS).get(c["alpha"])
                    note(TX.tr(title) if title else c["alpha"])
        elif key == "effects":
            for c in comps:
                for e in c.get("effects") or []:
                    note(TX.tr(I.EFFECT_KINDS[e["effect"]][0]) + ("" if e.get("on", True) else " (off)") if e["effect"] in I.EFFECT_KINDS else e["effect"] + ("" if e.get("on", True) else " (off)"))
        elif key == "matte":
            tl = C.timeline_panel(self.ctx._shell)
            pictures = [t for t in (tl.tracks if tl is not None else []) if t["kind"] == "Video"]
            if any(c["matte_track"] for c in comps):
                note(TX.tr("a track matte"))
            elif len(pictures) < 2:
                return False, TX.tr("Needs another picture track to take a matte from")
        else:
            e = self.ctx.engine
            for it in self.items()[:8]:
                try:
                    if key == "mask":
                        n = len(e.matte(it).get("sources") or [])
                        if n:
                            note(TX.trn("{n} mask shape", "{n} mask shapes", n))
                    elif key == "paint":
                        n = len((e.paint(it) or {}).get("strokes") or [])
                        if n:
                            note(TX.trn("{n} stroke", "{n} strokes", n))
                    elif key == "ofx":
                        for fx in e.ofx(it).get("effects") or []:
                            note(fx.get("label") or fx["plugin"] + ("" if not fx.get("off") else " (off)"))
                    elif key == "stabilize":
                        st = e.stabilize(it) or {}
                        if not st.get("size"):
                            return False, TX.tr("For a clip that plays from a file (not a title or a color)")
                        if st.get("analysed") and (st.get("settings") or {}).get("on"):
                            note(TX.tr("stabilized"))
                except Exception:  # noqa: BLE001  (not a picture item: none)
                    pass
        return True, ", ".join(said)

    def matte_shown(self):
        """Whether the items' matte track is shown itself too."""
        m = self.values.get("matte_track")
        if not m:
            return False
        try:
            return bool(self.ctx.engine.compositing(m)["matte_shown"])
        except Exception:  # noqa: BLE001  (its track gone)
            return False

    def more_menu(self, at):
        """⋯: the Inspector's menu, as its right-click."""
        self.panel_menu(at)
        return True

    def effects_menu(self, at):
        m = M.Menu(self.ctx, "inspector", TX.tr("Add effect"), help="panel/inspector", parent=self.ctx._host)
        for name in ("inspector.add_blur", "inspector.add_sharpen", "inspector.add_vignette", "inspector.add_mosaic"):
            m.command(name)
        m.exec(at)

    def build(self):
        self.filling = False
        self.open = False  # a drag's preview transaction
        self.clip_mode, self.clip_note, self.clip_key = False, "", None  # the source monitor's clip shown (refresh)
        self.pending = None  # (settings, label): the last change of a drag, not yet sent
        self.send_timer = QtCore.QTimer(singleShot=True, interval=0)
        self.send_timer.timeout.connect(self.send)
        self.follow_timer = QtCore.QTimer(singleShot=True, interval=0)
        self.follow_timer.timeout.connect(self.refresh)
        self.chosen_watch = QtCore.QTimer(interval=200)
        self.chosen_watch.timeout.connect(self.watch_chosen)
        self.chosen_was = None
        self.frame_was = None
        self.what_chosen = None  # inspector.chosen()
        self.infos = []  # GetCompositing of each item
        self.values = {}  # inspector.common(): each setting, None where they differ

        root = QtWidgets.QWidget()
        outer = QtWidgets.QVBoxLayout(root)
        outer.setContentsMargins(6, 6, 6, 6)
        # The context bar (docs/design-guide.md): what it shows, then Color, Copy and
        # Paste… (only on the right-click before), their keys in chips.
        bar = QtWidgets.QHBoxLayout()
        bar.setSpacing(int(self.ctx.theme.size("space_2")))
        self.what = QtWidgets.QLabel()
        self.what.setWordWrap(True)
        bar.addWidget(self.what, 1)
        self.colour = H.tag(CT.Button(self.ctx, TX.tr("Color"), kind="ghost", command="colour.window", key=False), "colour.window")
        self.colour.setToolTip(TX.tr("Correct it in the Color tab"))
        self.copy_button = H.tag(CT.Button(self.ctx, TX.tr("Copy"), kind="ghost", command="inspector.copy_settings"), "inspector.copy_settings")
        self.paste_button = H.tag(CT.Button(self.ctx, TX.tr("Paste…"), kind="ghost", command="inspector.paste_settings_choose"), "inspector.paste_settings_choose")
        for b in (self.colour, self.copy_button, self.paste_button):
            b.setFocusPolicy(QtCore.Qt.FocusPolicy.NoFocus)
            bar.addWidget(b, 0, QtCore.Qt.AlignmentFlag.AlignTop)
        outer.addLayout(bar)

        self.wheel_timer = QtCore.QTimer(singleShot=True, interval=500)
        self.wheel_timer.timeout.connect(self.finish)
        self.form = QtWidgets.QWidget()
        folds_box = QtWidgets.QVBoxLayout(self.form)
        folds_box.setContentsMargins(0, 0, 0, 0)
        folds_box.setSpacing(0)
        outer.addWidget(self.form)
        outer.addStretch(1)
        self.nothing = CT.dim(QtWidgets.QLabel())  # with nothing to show: why
        self.nothing.setWordWrap(True)
        self.fields, self.sliders = {}, {}
        self.key_controls = []  # every setting's KeyControls, the effects' too
        self.fx_keys, self.fx_fields, self.fx_shape = [], {}, None
        self.scale_locked = True  # the chain link (Scale X and Y together), made with Transform
        self.caption = None  # the one cue chosen: GetCaptions' row
        self.pieces = {}
        fm = QtGui.QFontMetrics(self.form.font())
        # The sections' columns line up: a name's width, then the slider, the number, its unit.
        self.label_w = max(fm.horizontalAdvance(t) for t in (TX.tr("Shadow opacity"), TX.tr("Border opacity"), TX.tr("Crop Bottom"), TX.tr("Position X"))) + 8
        self.unit_w = fm.horizontalAdvance("px") + 6

        self.linear = CT.Toggle(self.ctx, TX.tr("Linear light"))
        self.linear.setToolTip(TX.tr("Blend the sequence's layers in linear light (a setting of the sequence)"))
        self.linear.setFocusPolicy(QtCore.Qt.FocusPolicy.NoFocus)
        self.linear.clicked.connect(lambda _on: self.ctx.run("inspector.linear_blend"))
        H.tag(self.linear, "inspector.linear_blend")
        add = H.tag(CT.Button(self.ctx, TX.tr("+ Add effect"), kind="ghost"), "panel/inspector")
        add.setFocusPolicy(QtCore.Qt.FocusPolicy.NoFocus)
        add.clicked.connect(lambda: self.effects_menu(add.mapToGlobal(QtCore.QPoint(0, add.height()))))
        self.add_effect = add
        # Speed first, where it is seen (docs/speed-spec.md),
        # then a sound clip's Inserts and a caption cue's Caption; the picture's after.
        self.folds = {}
        for key, title, make, reset, before in (
                ("speed", TX.tr("Speed"), self.make_speed, None, ()),  # its Remove speed effect is a named button among its rows
                ("inserts", TX.tr("Inserts"), self.make_inserts, None, ()),
                ("caption", TX.tr("Caption"), self.make_caption, None, ()),
                ("transform", TX.tr("Transform"), self.make_transform, "inspector.reset_transform", ()),
                ("mask", TX.tr("Mask"), self.make_mask, "inspector.reset_mask", ()),
                ("paint", TX.tr("Paint"), self.make_paint, None, ()),
                ("stabilize", TX.tr("Stabilize"), self.make_stabilize, None, ()),
                ("matte", TX.tr("Track matte"), self.make_matte, "inspector.reset_matte", ()),
                ("frame", TX.tr("Border and shadow"), self.make_frame, "inspector.reset_frame", ()),
                ("compositing", TX.tr("Compositing"), self.make_compositing, "inspector.reset_compositing", (self.linear,)),
                ("effects", TX.tr("Effects"), self.make_effects, "inspector.remove_effects", (add,)),
                ("ofx", "OpenFX", self.make_ofx, None, ())):
            f = Fold(self, key, title, make, reset, before)
            self.folds[key] = f
            f.sec.setEnabled(False)  # till what is chosen is known
            folds_box.addWidget(f.sec)
        folds_box.addWidget(self.nothing)
        self.fillers = {"transform": self.fill_transform, "frame": self.fill_frame, "compositing": self.fill_compositing,
                        "matte": self.show_matte, "effects": self.show_effects,
                        "mask": lambda: self.mask_stack.show_item(self.items()),
                        "paint": lambda: self.paint_section.show_item(self.items()),
                        "stabilize": lambda: self.stabilize_section.show_item(self.items()),
                        "ofx": lambda: self.ofx_section.show_item(self.items()),
                        "speed": self.fill_speed, "inserts": lambda: self.show_inserts(self.speed_items), "caption": self.fill_caption}
        try:
            self.fold_prefs = dict(self.ctx.engine.preferences(FOLDS_PREF).get(FOLDS_PREF) or {})
        except Exception:  # noqa: BLE001  (the stand-in engine, checking)
            self.fold_prefs = {}
        self.fold_now = {}  # opened by a command while the Inspector is open

        self.refresh()
        self.chosen_watch.start()
        root.setContextMenuPolicy(QtCore.Qt.ContextMenuPolicy.CustomContextMenu)
        root.customContextMenuRequested.connect(lambda at: self.menu_at(root, at))
        return root

    # Each section's rows, made the first time it opens.

    def new_grid(self, w):
        grid = QtWidgets.QGridLayout(w)
        grid.setContentsMargins(0, 0, 0, 0)
        # The sliders take half the spare width, an empty column the other half.
        grid.setColumnStretch(1, 1)
        grid.setColumnStretch(5, 1)
        grid.setColumnMinimumWidth(0, self.label_w)
        grid.setColumnMinimumWidth(3, self.unit_w)
        grid.setColumnMinimumWidth(4, 22)
        return grid

    def add_row(self, grid, r, key, title, field, lo, hi, unit):
        """A setting's row: its name (scrubbing it), slider, number and unit, and its
        keyframe controls at the right. The next row's number."""
        self.fields[key] = field
        grid.addWidget(Scrub(title, field), r, 0)
        self.sliders[key] = Slider(self, field, lo, hi)
        grid.addWidget(self.sliders[key], r, 1)
        grid.addWidget(field, r, 2)
        grid.addWidget(QtWidgets.QLabel(unit), r, 3)
        if key in ROW_KEYS:
            kc = KeyControls(self, *ROW_KEYS[key])
            self.key_controls.append(kc)
            grid.addWidget(kc, r, 5, QtCore.Qt.AlignmentFlag.AlignLeft)  # the room left at the right for keyframes
        return r + 1

    def num(self, title, lo, hi, step, default, dec, set_, unit="", notch=1.0):
        return Number(self, title, lo, hi, step, default, dec, set_, unit, notch)

    def make_transform(self):
        w = QtWidgets.QWidget()
        grid, r, num = self.new_grid(w), 0, self.num
        # The sliders' ranges for position and anchor follow the canvas (fill_transform).
        r = self.add_row(grid, r, "x", TX.tr("Position X"), num("position x", -100000, 100000, 1, 0, 0, lambda v, l: self.set_pair("position", 0, v, l), TX.tr("pixels")), -1920, 1920, "px")
        r = self.add_row(grid, r, "y", TX.tr("Position Y"), num("position y", -100000, 100000, 1, 0, 0, lambda v, l: self.set_pair("position", 1, v, l), TX.tr("pixels")), -1080, 1080, "px")
        r = self.add_row(grid, r, "scale_x", TX.tr("Scale X"), num("scale", 0.1, 10000, 0.5, 100, 1, lambda v, l: self.set_scale(0, v, l), TX.tr("percent")), 0, 400, "%")
        r = self.add_row(grid, r, "scale_y", TX.tr("Scale Y"), num(TX.tr("scale height"), 0.1, 10000, 0.5, 100, 1, lambda v, l: self.set_scale(1, v, l), TX.tr("percent")), 0, 400, "%")
        self.uniform = H.tag(QtWidgets.QToolButton(), "inspector.lock_scale")
        self.uniform.setCheckable(True)
        self.uniform.setChecked(self.scale_locked)
        self.uniform.setAutoRaise(True)
        self.uniform.setIconSize(QtCore.QSize(18, 18))
        self.uniform.setFocusPolicy(QtCore.Qt.FocusPolicy.NoFocus)
        self.uniform.clicked.connect(lambda on: self.ctx.run("inspector.lock_scale", on=on))
        self.lock_icons()
        grid.addWidget(self.uniform, r - 2, 4, 2, 1)
        r = self.add_row(grid, r, "rotation", TX.tr("Rotation"), num("rotation", -36000, 36000, 0.5, 0, 1, lambda v, l: self.change({"rotation": v}, l), TX.tr("degrees clockwise")), -180, 180, "°")
        r = self.add_row(grid, r, "anchor_x", TX.tr("Anchor X"), num("anchor x", -100000, 100000, 1, 0, 0, lambda v, l: self.set_pair("anchor", 0, v, l), TX.tr("pixels from the center")), -960, 960, "px")
        r = self.add_row(grid, r, "anchor_y", TX.tr("Anchor Y"), num("anchor y", -100000, 100000, 1, 0, 0, lambda v, l: self.set_pair("anchor", 1, v, l), TX.tr("pixels from the center")), -540, 540, "px")
        flips = QtWidgets.QHBoxLayout()
        self.flips = []
        for text, name in (("↔ Flip", "inspector.flip_horizontal"), ("↕ Flop", "inspector.flip_vertical")):
            b = H.tag(QtWidgets.QToolButton(), name)
            b.setText(text)
            b.setCheckable(True)
            b.setFocusPolicy(QtCore.Qt.FocusPolicy.NoFocus)
            b.clicked.connect(lambda _=False, n=name: self.ctx.run(n))
            self.flips.append(b)
            flips.addWidget(b)
        flips.addStretch(1)
        grid.addWidget(QtWidgets.QLabel(TX.tr("Flip")), r, 0)
        grid.addLayout(flips, r, 1, 1, 4)
        r += 1
        for i, (side, title) in enumerate((("left", TX.tr("Crop Left")), ("right", TX.tr("Crop Right")), ("top", TX.tr("Crop Top")), ("bottom", TX.tr("Crop Bottom")))):
            r = self.add_row(grid, r, f"crop_{side}", title, num(f"crop {side}", 0, 99, 0.2, 0, 1, lambda v, l, i=i: self.set_crop(i, v, l), TX.tr("percent of the picture"), 0.5), 0, 50, "%")
        return w

    def make_mask(self):
        # The matte stack: a row a source, the chosen one's settings (mask_stack.py).
        from editbrain_shell.kinds.mask_stack import MaskStack
        self.mask_stack = MaskStack(self, KeyControls)
        return self.mask_stack

    def make_paint(self):
        # The item's strokes and the brush (paint_section.py).
        from editbrain_shell.kinds.paint_section import PaintSection
        self.paint_section = PaintSection(self)
        return self.paint_section

    def make_stabilize(self):
        # Steadying a handheld shot (stabilize_section.py).
        from editbrain_shell.kinds.stabilize_section import StabilizeSection
        self.stabilize_section = StabilizeSection(self, KeyControls)
        return self.stabilize_section

    def make_ofx(self):
        # The item's OpenFX effects, each plugin's settings as rows (ofx_section.py).
        from editbrain_shell.kinds.ofx_section import OfxSection
        self.ofx_section = OfxSection(self)
        return self.ofx_section

    def make_matte(self):
        w = QtWidgets.QWidget()
        grid = self.new_grid(w)
        grid.addWidget(QtWidgets.QLabel(TX.tr("From")), 0, 0)
        matte_row = QtWidgets.QHBoxLayout()
        # Filled with the sequence's picture tracks as it shows its items (show_matte).
        self.matte_track = choice([(0, TX.tr_later("None"))], lambda v: self.change({"matte_track": v}, TX.tr("Track matte") if v else TX.tr("No track matte")), "panel/inspector")
        self.matte_track.setToolTip(TX.tr("A picture track whose picture, drawn alone, keeps this one where it says; that track is then not shown itself"))
        matte_row.addWidget(self.matte_track)
        self.matte_mode = choice(I.MATTES, lambda v: self.change({"matte": v}, TX.tr("Track matte read by")), "panel/inspector")
        self.matte_mode.setToolTip(TX.tr("Read by its alpha (where it has a picture) or its brightness, or the opposite"))
        matte_row.addWidget(self.matte_mode)
        self.matte_show = H.tag(QtWidgets.QCheckBox(TX.tr("Show it too")), "panel/inspector")
        self.matte_show.setToolTip(TX.tr("Show the matte track's own picture as well as using it as the matte"))
        self.matte_show.setFocusPolicy(QtCore.Qt.FocusPolicy.NoFocus)
        self.matte_show.clicked.connect(lambda on: self.ctx.run("inspector.show_matte_track", on=on))
        matte_row.addWidget(self.matte_show)
        matte_row.addStretch(1)
        grid.addLayout(matte_row, 0, 1, 1, 4)
        return w

    def make_frame(self):
        w = QtWidgets.QWidget()
        grid, r, num = self.new_grid(w), 0, self.num
        r = self.add_row(grid, r, "corner_radius", TX.tr("Corners"), num(TX.tr("corner radius"), 0, 10000, 0.5, 0, 1, lambda v, l: self.change({"corner_radius": v}, l), TX.tr("radius in pixels")), 0, 100, "px")
        self.switches, self.swatches, self.places = {}, {}, None
        for part, title in (("border", TX.tr("Border")), ("shadow", TX.tr("Drop shadow"))):
            b = H.tag(QtWidgets.QCheckBox(title), "panel/inspector")
            b.setFocusPolicy(QtCore.Qt.FocusPolicy.NoFocus)
            b.clicked.connect(lambda on, k=part: self.change({k: on}, ((TX.tr("Border on") if on else TX.tr("Border off")) if k == "border" else (TX.tr("Drop shadow on") if on else TX.tr("Drop shadow off")))))
            self.switches[part] = b
            grid.addWidget(b, r, 0, 1, 2)
            sw = H.tag(QtWidgets.QToolButton(), "panel/inspector")
            sw.setFixedSize(40, 18)
            sw.setFocusPolicy(QtCore.Qt.FocusPolicy.NoFocus)
            sw.setToolTip(TX.tr("The border's color: click to choose") if part == "border" else TX.tr("The drop shadow's color: click to choose"))
            sw.clicked.connect(lambda _=False, k=part: self.choose_colour(k))
            self.swatches[part] = sw
            grid.addWidget(sw, r, 2, 1, 2)
            r += 1
            if part == "border":
                r = self.add_row(grid, r, "border_width", TX.tr("Width"), num(TX.tr("border width"), 0, 1000, 0.25, 4, 1, lambda v, l: self.change({"border_width": v}, l), "pixels"), 0, 50, "px")
                r = self.add_row(grid, r, "border_opacity", TX.tr("Border opacity"), num(TX.tr("border opacity"), 0, 100, 0.5, 100, 1, lambda v, l: self.change({"border_opacity": round(v / 100, 4)}, l), TX.tr("percent")), 0, 100, "%")
                grid.addWidget(QtWidgets.QLabel(TX.tr("Place")), r, 0)
                self.places = choice(I.PLACES, lambda v: self.change({"border_place": v}, TX.tr("Border place")), "panel/inspector")
                grid.addWidget(self.places, r, 1, 1, 4)
                r += 1
            else:
                r = self.add_row(grid, r, "shadow_opacity", TX.tr("Shadow opacity"), num(TX.tr("shadow opacity"), 0, 100, 0.5, 60, 1, lambda v, l: self.change({"shadow_opacity": round(v / 100, 4)}, l), TX.tr("percent")), 0, 100, "%")
                r = self.add_row(grid, r, "shadow_distance", TX.tr("Distance"), num(TX.tr("shadow distance"), 0, 10000, 0.25, 10, 1, lambda v, l: self.change({"shadow_distance": v}, l), "pixels"), 0, 100, "px")
                r = self.add_row(grid, r, "shadow_angle", TX.tr("Angle"), num(TX.tr("shadow angle"), -36000, 36000, 0.5, 45, 1, lambda v, l: self.change({"shadow_angle": v}, l), TX.tr("degrees clockwise from the right")), -180, 180, "°")
                r = self.add_row(grid, r, "shadow_softness", TX.tr("Softness"), num(TX.tr("shadow softness"), 0, 1000, 0.25, 12, 1, lambda v, l: self.change({"shadow_softness": v}, l), "pixels"), 0, 100, "px")
        return w

    def make_compositing(self):
        w = QtWidgets.QWidget()
        grid = self.new_grid(w)
        r = self.add_row(grid, 0, "opacity", TX.tr("Opacity"), self.num("opacity", 0, 100, 0.5, 100, 1, lambda v, l: self.change({"opacity": round(v / 100, 4)}, l), TX.tr("percent")), 0, 100, "%")
        grid.addWidget(QtWidgets.QLabel(TX.tr("Blend")), r, 0)
        self.blend = choice(I.BLENDS, lambda v: self.change({"blend": v}, TX.tr("Blend mode")), "panel/inspector")
        grid.addWidget(self.blend, r, 1, 1, 4)
        r += 1
        grid.addWidget(QtWidgets.QLabel(TX.tr("Alpha")), r, 0)
        self.alpha = choice(I.ALPHAS, lambda v: self.change({"alpha": v}, TX.tr("Alpha")), "panel/inspector")
        grid.addWidget(self.alpha, r, 1, 1, 4)
        return w

    def make_effects(self):
        # Each effect's rows, made again when the list's shape changes (show_effects).
        w = QtWidgets.QWidget()
        self.fx_holder = QtWidgets.QVBoxLayout(w)
        self.fx_holder.setContentsMargins(0, 0, 0, 0)
        self.fx_box = QtWidgets.QWidget()
        self.fx_holder.addWidget(self.fx_box)
        self.fx_shape = None
        return w

    # What it shows.

    def items(self):
        return self.what_chosen["items"] if self.what_chosen else []

    def chosen_pieces(self):
        """The record sequence's items chosen in the timeline by their track's kind:
        {"Video": [(track, item)], "Audio": [...], "Caption": [...]}."""
        sh = self.ctx._shell
        tl = C.timeline_panel(sh)
        out = {}
        if tl is not None and tl.selected and tl.sequence == sh.monitor_states["record"].sequence:
            for t in tl.tracks:
                for it in t["items"]:
                    if it["id"] in tl.selected:
                        out.setdefault(t["kind"], []).append((t, it))
        return out

    def refresh(self):
        """Find the chosen items again, and show their settings."""
        if self.open:
            return
        # The source monitor's clip while that monitor is the active one: its own
        # Transform, which every cut from it plays under its own.
        clip = I.source_clip(self.ctx._shell)
        self.clip_key = self.clip_key_now()
        self.clip_mode, self.clip_note = clip is not None, ""
        self.pieces = {} if self.clip_mode else self.chosen_pieces()
        # Only sound or caption cues chosen: no picture (not the one under the playhead).
        self.what_chosen = None if self.pieces and "Video" not in self.pieces else I.chosen(self.ctx._shell)
        self.infos = []
        for it in self.items():
            try:
                self.infos.append(self.ctx.engine.compositing(it))
            except Exception as ex:  # noqa: BLE001  (gone: shown as nothing)
                if self.clip_mode:  # a clip with no Transform of its own (sound, a title, a group): why, in the panel
                    self.clip_note = str(ex)
                else:
                    self.ctx.say(f"inspector: {ex}")
                self.infos = []
                break
        self.keyed_now()
        self.linear.setChecked(bool(self.infos and self.infos[0].get("linear")))
        self.values = I.common(self.infos) if self.infos else {}
        self.show_values()
        self.show_keys()
        self.show_handles()
        # The Speed, Inserts and Caption sections just after (they read the timeline's
        # pieces, linked ones too): the rest shows at once.
        if not hasattr(self, "speed_timer"):
            self.speed_timer = QtCore.QTimer(singleShot=True, interval=0)
            self.speed_timer.timeout.connect(self.show_speed)
        self.speed_timer.start()

    def clip_key_now(self):
        """What decides whether the Inspector shows the source monitor's clip, and which."""
        from editbrain_shell import buttons as B
        m = self.ctx._shell.monitor_states["source"]
        return (B.STATES.active, m.target, m.sequence)

    def make_speed(self):
        """The Speed section's rows: the chosen pieces' speed, Backwards, how frames and
        sound go; set here it keeps the item's length."""
        SU = self.load_su()
        w = QtWidgets.QWidget()
        grid, r = self.new_grid(w), 0
        grid.addWidget(QtWidgets.QLabel(TX.tr("Speed")), r, 0)
        self.speed_field = CT.NumberField(self.ctx, 100.0, 0.01, SU.MOST, 2, "%", on_change=lambda v, final: self.set_speed_pct(v), width=96)
        H.tag(self.speed_field, "speed.box")
        grid.addWidget(self.speed_field, r, 1, 1, 2)
        r += 1
        self.speed_back = CT.Toggle(self.ctx, TX.tr("Backwards"), False, lambda on: None if self.filling else self.ctx.run("speed.backwards"))
        H.tag(self.speed_back, "speed.backwards")
        grid.addWidget(self.speed_back, r, 1, 1, 4)
        r += 1
        grid.addWidget(QtWidgets.QLabel(TX.tr("Frames")), r, 0)
        self.speed_frames = [CT.Segmented(self.ctx, part, None, on_change=lambda k: self.set_speed_part(frames=k)) for part in ([(k, TX.tr(t)) for k, t in SU.FRAMES[:2]], [(k, TX.tr(t)) for k, t in SU.FRAMES[2:]])]
        grid.addWidget(self.speed_frames[0], r, 1, 1, 4)
        r += 1
        grid.addWidget(self.speed_frames[1], r, 1, 1, 4)
        r += 1
        grid.addWidget(QtWidgets.QLabel(TX.tr("Sound")), r, 0)
        self.speed_sound = CT.Segmented(self.ctx, [(k, TX.tr(t)) for k, t in SU.SOUNDS], None, on_change=lambda k: self.set_speed_part(sound=k))
        grid.addWidget(self.speed_sound, r, 1, 1, 4)
        r += 1
        self.speed_note = CT.dim(QtWidgets.QLabel())
        self.speed_note.setWordWrap(True)
        grid.addWidget(self.speed_note, r, 0, 1, 6)
        r += 1
        # Named in words: as the header's icon it had no drawing and showed as "Ba".
        self.speed_off = H.tag(CT.Button(self.ctx, TX.tr("Remove speed effect"), kind="ghost", key=False), "speed.normal")
        self.speed_off.setFocusPolicy(QtCore.Qt.FocusPolicy.NoFocus)
        self.speed_off.clicked.connect(lambda: self.ctx.run("speed.normal"))
        grid.addWidget(self.speed_off, r, 1, 1, 4, QtCore.Qt.AlignmentFlag.AlignLeft)
        return w

    def make_inserts(self):
        # A sound clip's inserts (docs/compositing-audio-spec.md): in its own time, before
        # its level and fades; the Mixer's strips have its track's.
        from editbrain_shell import inserts_ui as IU
        self.IU = IU
        w = QtWidgets.QWidget()
        lay = QtWidgets.QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        self.insert_list = IU.InsertList(self.ctx)
        lay.addWidget(self.insert_list)
        self.insert_note = CT.dim(QtWidgets.QLabel())
        self.insert_note.setWordWrap(True)
        lay.addWidget(self.insert_note)
        return w

    def make_caption(self):
        # A caption cue's style and place:
        # its place the bottom center of its lines, as % of the frame; dragged on the
        # record monitor too.
        w = QtWidgets.QWidget()
        cb = QtWidgets.QVBoxLayout(w)
        cb.setContentsMargins(0, 0, 0, 0)
        cb.setSpacing(int(self.ctx.theme.size("space_2")))
        top = QtWidgets.QHBoxLayout()
        top.addWidget(CT.dim(QtWidgets.QLabel(TX.tr("Style"))))
        self.caption_style = CT.Button(self.ctx, "", key=False, on_click=self.caption_style_menu)
        top.addWidget(self.caption_style, 1)
        cb.addLayout(top)
        place = QtWidgets.QHBoxLayout()
        place.addWidget(CT.dim(QtWidgets.QLabel(TX.tr("Place"))))
        self.caption_x = CT.NumberField(self.ctx, 50, 0, 100, 1, "%", on_change=lambda v, f: f and self.set_caption_place(0, v), width=72)
        self.caption_y = CT.NumberField(self.ctx, 90, 0, 100, 1, "%", on_change=lambda v, f: f and self.set_caption_place(1, v), width=72)
        place.addWidget(self.caption_x)
        place.addWidget(self.caption_y)
        self.caption_reset = CT.Button(self.ctx, TX.tr("Its style's place"), kind="ghost", key=False, on_click=lambda: self.set_caption_place(None, None))
        place.addWidget(self.caption_reset)
        place.addStretch(1)
        cb.addLayout(place)
        self.caption_box = w
        self.caption_note = CT.dim(QtWidgets.QLabel())
        self.caption_note.setWordWrap(True)
        cb.addWidget(self.caption_note)
        return w

    def show_inserts(self, items):
        """The Inserts section: the one sound clip chosen's chain (else a word on why none)."""
        tl = self.SU.timeline(self.ctx)
        kinds = {it["id"]: t["kind"] for t in (tl.tracks if tl is not None else []) for it in t["items"]}
        sound = [it for it in items if kinds.get(it["id"]) == "Audio"]
        one = sound[0] if len(sound) == 1 else None
        self.insert_list.setVisible(one is not None)
        if one is not None:
            self.insert_list.show_for(one["id"], rows=self.IU.rows_of(self.ctx.engine, one.get("props")))
            self.insert_note.setText(TX.tr("Processed in the clip's own time, before its level and fades: a trim doesn't change the sound."))
        else:
            self.insert_note.setText(TX.tr("Choose one sound clip to see its inserts (its track's are on its strip in the Mixer).")
                                     if not sound else TX.tr("Several sound clips are chosen: choose one to see its inserts."))

    def find_caption(self):
        """The one caption cue chosen in the timeline (GetCaptions' row), else None."""
        tl = self.SU.timeline(self.ctx)
        self.caption = None
        if tl is not None and len(tl.selected) == 1:
            sel = next(iter(tl.selected))
            t = next((t for t in tl.tracks if t["kind"] == "Caption" and any(it["id"] == sel for it in t["items"])), None)
            if t is not None:
                try:
                    got = self.ctx.engine.captions(t["id"])
                    self.caption = next((c for c in got["cues"] if c["item"] == sel), None)
                    if self.caption is not None:
                        self.caption["track_style"] = got.get("style") or "default"
                except Exception:  # noqa: BLE001
                    self.caption = None

    def fill_caption(self):
        """The Caption section: the cue's style and place."""
        c = self.caption
        if c is None:
            return
        try:
            styles = {s["id"]: s for s in self.ctx.engine.caption_styles()}
        except Exception:  # noqa: BLE001
            styles = {}
        sid = c.get("style") or c["track_style"]
        st = styles.get(sid, {})
        style_name = st.get("name") or sid
        self.caption_style.setText((style_name if c.get("style") else TX.tr("{style} (the track's)", style=style_name)) + "  ▾")
        x, y = c.get("position") or (0.5, 1.0 - float(st.get("margin", 0.1)))
        self.caption_x.set_value(x * 100)
        self.caption_y.set_value(y * 100)
        self.caption_reset.setEnabled(bool(c.get("position")))
        self.caption_note.setText(TX.tr("The bottom center of its lines, across and down the frame. Drag it on the record monitor too; "
                                  "inside 10% to 90% is title-safe."))

    def caption_style_menu(self):
        c = self.caption
        if c is None:
            return
        m = M.Menu(self.ctx, "captions", TX.tr("Cue style"), help="panel/captions")
        try:
            styles = self.ctx.engine.caption_styles()
        except Exception:  # noqa: BLE001
            styles = []
        m.command("captions.set", TX.tr("The track's style"), checked=not c.get("style"), item=c["item"], style=None)
        for st in styles:
            m.command("captions.set", st.get("name") or st["id"], checked=c.get("style") == st["id"], item=c["item"], style=st["id"])
        m.sep()
        m.command("captions.styles", style=c.get("style") or c["track_style"])
        m.exec(self.caption_style.mapToGlobal(QtCore.QPoint(0, self.caption_style.height())))

    def set_caption_place(self, axis, v):
        c = self.caption
        if c is None or self.filling:
            return
        if axis is None:
            pos = None
        else:
            pos = [self.caption_x.value() / 100, self.caption_y.value() / 100]
            pos[axis] = v / 100
            pos = [round(min(max(p, 0.0), 1.0), 4) for p in pos]
        try:
            self.ctx.engine.set_caption(c["item"], label=TX.tr("Move cue"), position=pos)
        except Exception as ex:  # noqa: BLE001
            self.ctx.say(f"caption: {ex}")
        self.find_caption()
        self.fill("caption")

    def load_su(self):
        if getattr(self, "SU", None) is None:
            from editbrain_shell import speed_ui as SU
            self.SU = SU
        return self.SU

    def show_speed(self):
        """The Speed, Inserts and Caption sections: shown if they apply, their rows if made."""
        self.load_su()
        try:
            items = self.SU.targets(self.ctx)
        except Exception:  # noqa: BLE001
            items = []
        self.speed_items = items
        self.find_caption()
        made = self.show_folds(("speed", "inserts", "caption"))
        for key in made:
            self.fill(key)
        self.show_what()

    def fill_speed(self):
        """The Speed section: the pieces a speed command changes (Speed…'s), as they are."""
        SU, SP = self.SU, self.SU.SP
        items = self.speed_items
        self.filling = True
        try:
            on = bool(items)
            for w in (self.speed_field, self.speed_back, self.speed_sound, *self.speed_frames):
                w.setEnabled(on)
            self.speed_off.setEnabled(on and any(SP.rate(it) is not None for it in items))
            if not on:
                self.speed_note.setText("")
                return
            pcts = {SP.percent(it) for it in items}
            pct = pcts.pop() if len(pcts) == 1 else None
            self.speed_field.set_value(None if pct is None else abs(pct))
            self.speed_back.setChecked(pct is not None and pct < 0)
            fr = SU.setting(items, "frames", "nearest")
            for seg in self.speed_frames:
                seg.set_value(fr)
            so = SU.setting(items, "sound", "left_out")
            self.speed_sound.set_value(so)
            tl = SU.timeline(self.ctx)
            said = []
            if SP.ramp(items[0]):
                said.append(TX.tr("{speed}: a ramp, shaped on the keyframe drawer's Speed line (a speed typed here takes it off).", speed=SP.label(items[0])))
            elif pct == 0:
                said.append(TX.tr("A freeze: it holds one frame."))
            elif pct is not None and pct != 100 and tl is not None:
                f = tl.frame_flicks()
                it = items[0]
                lo, hi = SP.span(it)
                said.append(TX.tr("Plays {length} of the clip in {time}.", length=SU.length_text(hi - lo, f), time=SU.length_text(it['dur'], f)))
            said += [TX.tr(SU.NOT_YET[k]) for k in (fr, so) if k in SU.NOT_YET and pct not in (None, 100)]
            self.speed_note.setText(" ".join(said))
        finally:
            self.filling = False

    def set_speed_pct(self, v):
        """A speed typed in the Speed section: the item keeps its length."""
        if self.filling or not getattr(self, "speed_items", None) or v is None:
            return
        num, den = self.SU.fraction(v)
        if self.speed_back.isChecked():
            num = -num
        try:
            self.SU.set_speed(self.ctx, self.speed_items, num, den)
        except Exception as ex:  # noqa: BLE001  (refused: said, shown as it is)
            self.ctx.say(str(ex))
        self.refresh()

    def set_speed_part(self, **kw):
        """Frames or Sound picked in the Speed section."""
        if self.filling or not getattr(self, "speed_items", None):
            return
        r = self.SU.SP.rate(self.speed_items[0]) or (1, 1)
        try:
            self.SU.set_speed(self.ctx, self.speed_items, r[0], r[1], **kw)
        except Exception as ex:  # noqa: BLE001
            self.ctx.say(str(ex))
        self.refresh()

    def show_handles(self):
        """Its item's outline and handles on the record monitor, while the Inspector is on
        screen with one item (several: none)."""
        one = self.items()[0] if len(self.items()) == 1 and self.infos and not self.clip_mode else 0
        T.show(self.ctx._shell, one if self.widget_shown() else 0)

    def widget_shown(self):
        w = self.ctx._shell.widgets.get(I.PANEL)
        return w is not None and w.isVisible()

    def show_what(self):
        """The line at the top: what the Inspector shows."""
        w = self.what_chosen
        sound = self.pieces.get("Audio", [])
        cues = self.pieces.get("Caption", [])
        tracks = lambda ps: ", ".join(sorted({t["label"] for t, _ in ps}))  # noqa: E731
        if w is not None and w.get("clip"):
            text = TX.tr("<b>{name}</b> in the source monitor: the clip's own Transform, under every cut from it", name=w['names'][0]) if self.infos else \
                TX.tr("<b>{name}</b> in the source monitor has no Transform of its own: {why}", name=w['names'][0], why=self.clip_note)
        elif w is not None:
            if len(w["items"]) == 1 and sound:
                text = TX.tr("<b>{name}</b> on {track}, and {tracks} (sound)", name=w['names'][0], track=w['track_name'], tracks=tracks(sound))
            elif len(w["items"]) == 1:
                text = TX.tr("<b>{name}</b> on {track}", name=w['names'][0], track=w['track_name'])
            elif sound:
                text = TX.trn("<b>{n} item</b> on {track}: a blank setting is one they differ on, and {tracks} (sound)", "<b>{n} items</b> on {track}: a blank setting is one they differ on, and {tracks} (sound)",
                              len(w['items']), track=w['track_name'], tracks=tracks(sound))
            else:
                text = TX.trn("<b>{n} item</b> on {track}: a blank setting is one they differ on", "<b>{n} items</b> on {track}: a blank setting is one they differ on", len(w['items']), track=w['track_name'])
        elif sound:
            text = TX.tr("<b>{name}</b> on {track}", name=I.item_name(self.ctx._shell, sound[0][1]), track=tracks(sound)) if len(sound) == 1 else \
                TX.trn("<b>{n} sound clip</b> on {tracks}", "<b>{n} sound clips</b> on {tracks}", len(sound), tracks=tracks(sound))
        elif cues:
            text = TX.tr("<b>A caption cue</b> on {tracks}", tracks=tracks(cues)) if len(cues) == 1 else \
                TX.trn("<b>{n} caption cue</b> on {tracks}", "<b>{n} caption cues</b> on {tracks}", len(cues), tracks=tracks(cues))
        else:
            text = ""
        self.what.setText(text)
        self.what.setVisible(bool(text))
        shown = any(f.applies for f in self.folds.values())
        self.nothing.setVisible(not text and not shown)
        self.nothing.setText(TX.tr("Choose a clip in the timeline, or park the record monitor on a picture in the sequence: "
                             "only the sections that apply to it show here."))

    def show_values(self):
        on = bool(self.infos)
        self.colour.setVisible(on and len(self.infos) == 1 and not self.clip_mode)
        if on:
            v = self.values
            uniform = v["scale"] is None or abs(v["scale"][0] - v["scale"][1]) < 1e-6
            if not uniform and self.locked():
                self.show_locked(False)
        made = self.show_folds(PICTURE_FOLDS)
        for key in made:
            self.fill(key)
        self.show_what()

    def fill_transform(self):
        v = self.values
        cw, ch = self.infos[0]["canvas"]
        for key, half in (("x", cw), ("y", ch), ("anchor_x", cw / 2), ("anchor_y", ch / 2)):
            self.sliders[key].set_range(-half, half)
        pair = lambda k, i, scale=1.0: None if v[k] is None else v[k][i] * scale  # noqa: E731
        self.fields["x"].show_value(pair("position", 0))
        self.fields["y"].show_value(pair("position", 1))
        self.fields["scale_x"].show_value(pair("scale", 0, 100))
        self.fields["scale_y"].show_value(pair("scale", 1, 100))
        self.fields["rotation"].show_value(v["rotation"])
        self.fields["anchor_x"].show_value(pair("anchor", 0))
        self.fields["anchor_y"].show_value(pair("anchor", 1))
        for i, side in enumerate(("left", "right", "top", "bottom")):
            self.fields[f"crop_{side}"].show_value(pair("crop", i, 100))
        for axis, b in enumerate(self.flips):
            b.setChecked(bool(v["flip"] and v["flip"][axis]))

    def fill_frame(self):
        v = self.values
        for key in ("corner_radius", "border_width", "shadow_distance", "shadow_angle", "shadow_softness"):
            self.fields[key].show_value(v[key])
        for key in ("border_opacity", "shadow_opacity"):
            self.fields[key].show_value(None if v[key] is None else v[key] * 100)
        for part, b in self.switches.items():
            b.setTristate(v[part] is None)
            b.setCheckState(QtCore.Qt.CheckState.PartiallyChecked if v[part] is None else QtCore.Qt.CheckState.Checked if v[part] else QtCore.Qt.CheckState.Unchecked)
            self.show_swatch(part, v[f"{part}_colour"])
        i = self.places.findData(v["border_place"]) if v["border_place"] is not None else -1
        self.places.setCurrentIndex(i)

    def fill_compositing(self):
        v = self.values
        self.fields["opacity"].show_value(None if v["opacity"] is None else v["opacity"] * 100)
        self.show_choices(((self.blend, "blend"), (self.alpha, "alpha")))

    def show_choices(self, pairs):
        for box, key in pairs:
            i = box.findData(self.values[key]) if self.values[key] is not None else -1
            box.setCurrentIndex(i)
            if i < 0:
                box.setEditText("")

    def show_matte(self):
        """The track matte's choices: None, then the sequence's picture tracks but the
        items' own, top first."""
        seq = (self.what_chosen or {}).get("sequence")
        own = {i.get("track") for i in self.infos}
        tracks = []
        if seq:
            try:
                tl = self.ctx.engine.timeline(seq, end=-1)["tracks"]
            except Exception:  # noqa: BLE001  (gone: no tracks to offer)
                tl = []
            tracks = sorted((t for t in tl if t["kind"] == "Video"), key=lambda t: -int(t["label"][1:] or 0))
        b = self.matte_track
        b.clear()
        b.addItem(TX.tr("None"), 0)
        for t in tracks:
            if t["id"] not in own:
                b.addItem(t["label"] + (f"  {t['name']}" if t.get("name") and t["name"] != t["label"] else ""), t["id"])
        # A matte from a track not offered (its own, or gone) shows as it is set.
        m = self.values.get("matte_track")
        if m and b.findData(m) < 0:
            b.addItem(f"track {m}", m)
        self.matte_mode.setEnabled(bool(m) or m is None)
        self.matte_show.setEnabled(bool(m))
        shown = False
        if m:
            try:
                shown = self.ctx.engine.compositing(m)["matte_shown"]
            except Exception:  # noqa: BLE001  (its track gone)
                pass
        self.matte_show.setChecked(shown)
        self.show_choices(((self.matte_track, "matte_track"), (self.matte_mode, "matte")))

    # Effects.

    def effect_lists(self):
        return [i["compositing"]["effects"] for i in self.infos]

    def show_effects(self):
        """Each effect's rows: made again when the kinds in the list change, else only
        their values shown. Items whose effects are different kinds show none, only that."""
        lists = self.effect_lists()
        kinds = [tuple(e["effect"] for e in fx) for fx in lists]
        shape = kinds[0] if kinds and all(k == kinds[0] for k in kinds) else "differ"
        if shape != self.fx_shape:
            self.fx_shape = shape
            self.make_effect_rows(shape)
        if shape == "differ":
            return
        for n in range(len(shape)):
            vals = [fx[n] for fx in lists]
            common = lambda k: vals[0][k] if all(x[k] == vals[0][k] for x in vals) else None  # noqa: E731
            on = common("on")
            box = self.fx_fields[(n, "on")]
            box.setTristate(on is None)
            box.setCheckState(QtCore.Qt.CheckState.PartiallyChecked if on is None else QtCore.Qt.CheckState.Checked if on else QtCore.Qt.CheckState.Unchecked)
            for name, _, _, _, _, times, *_ in I.EFFECT_KINDS[shape[n]][1]:
                v = common(name)
                self.fx_fields[(n, name)].show_value(None if v is None else v * times)
            if shape[n] == "blur":
                d = common("direction")
                combo = self.fx_fields[(n, "direction")]
                combo.setCurrentIndex(combo.findData(d) if d is not None else -1)

    def make_effect_rows(self, shape):
        self.fx_box.hide()
        self.fx_box.deleteLater()
        self.fx_box = QtWidgets.QWidget()
        self.fx_holder.addWidget(self.fx_box)
        self.fx_fields = {}
        self.fx_keys = []
        grid = self.new_grid(self.fx_box)
        r = 0
        if shape == "differ":
            note = QtWidgets.QLabel(TX.tr("The chosen items have different effects: Remove all effects, or Paste settings to give them the same."))
            note.setWordWrap(True)
            grid.addWidget(note, 0, 0, 1, 5)
            return
        if not shape:
            note = QtWidgets.QLabel(TX.tr("None: + Add effect puts one on, done after the correction and before the Transform."))
            note.setWordWrap(True)
            grid.addWidget(note, 0, 0, 1, 5)
            return
        for n, kind in enumerate(shape):
            title, settings = I.EFFECT_KINDS[kind]
            title = TX.tr(title)
            head = QtWidgets.QHBoxLayout()
            on = H.tag(QtWidgets.QCheckBox(f"{n + 1}. {title}"), "panel/inspector")
            f = on.font()
            f.setBold(True)
            on.setFont(f)
            on.setFocusPolicy(QtCore.Qt.FocusPolicy.NoFocus)
            on.clicked.connect(lambda checked, n=n, t=title: self.effect_set(n, {"on": checked}, TX.tr("{effect} on", effect=t) if checked else TX.tr("{effect} off", effect=t)))
            self.fx_fields[(n, "on")] = on
            head.addWidget(on)
            head.addStretch(1)
            for text, tip, fn in (("▲", TX.tr("Earlier: done before the one above"), lambda _=False, n=n: self.effect_move(n, -1)),
                                  ("▼", TX.tr("Later: done after the one below"), lambda _=False, n=n: self.effect_move(n, 1)),
                                  ("✕", TX.tr("Remove this effect"), lambda _=False, n=n: self.effect_remove(n))):
                b = H.tag(QtWidgets.QToolButton(), "panel/inspector")
                b.setText(text)
                b.setToolTip(tip)
                b.setAutoRaise(True)
                b.setFocusPolicy(QtCore.Qt.FocusPolicy.NoFocus)
                b.clicked.connect(fn)
                head.addWidget(b)
            grid.addLayout(head, r, 0, 1, 5)
            r += 1
            for name, label, lo, hi, (slo, shi), times, unit, notch, dec in settings:
                label = TX.tr(label)
                field = Number(self, f"{title.lower()} {label.lower()}", lo * times, hi * times, (shi - slo) / 200, I.EFFECT_DEFAULTS[kind][name] * times, dec,
                               lambda v, l, n=n, name=name, times=times: self.effect_set(n, {name: round(v / times, 5)}, l), unit, notch)
                self.fx_fields[(n, name)] = field
                grid.addWidget(Scrub(label, field), r, 0)
                grid.addWidget(Slider(self, field, slo, shi), r, 1)
                grid.addWidget(field, r, 2)
                grid.addWidget(QtWidgets.QLabel(unit), r, 3)
                kc = KeyControls(self, f"effect.{n}.{name}")
                self.fx_keys.append(kc)
                grid.addWidget(kc, r, 5, QtCore.Qt.AlignmentFlag.AlignLeft)
                r += 1
            if kind == "blur":
                grid.addWidget(QtWidgets.QLabel(TX.tr("Direction")), r, 0)
                combo = choice(I.DIRECTIONS, lambda v, n=n: self.effect_set(n, {"direction": v}, TX.tr("Blur direction")), "panel/inspector")
                self.fx_fields[(n, "direction")] = combo
                grid.addWidget(combo, r, 1, 1, 4)
                r += 1

    def effect_set(self, n, values, label):
        """Effect n's settings on every item (each keeps its own list)."""
        def each(i):
            fx = [dict(e) for e in self.infos[i]["compositing"]["effects"]]
            fx[n].update(values)
            return {"effects": fx}
        self.change({}, label, each)

    def effect_move(self, n, by):
        to = n + by
        if not self.infos or not 0 <= to < len(self.effect_lists()[0]):
            return
        def each(i):
            fx = list(self.infos[i]["compositing"]["effects"])
            fx[n], fx[to] = fx[to], fx[n]
            return {"effects": fx}
        self.change({}, TX.tr("Move effect earlier") if by < 0 else TX.tr("Move effect later"), each)

    def effect_remove(self, n):
        def each(i):
            fx = list(self.infos[i]["compositing"]["effects"])
            del fx[n]
            return {"effects": fx}
        self.change({}, TX.tr("Remove effect"), each)

    def watch_chosen(self):
        tl = C.timeline_panel(self.ctx._shell)
        chosen = frozenset(tl.selected) if tl is not None else None
        if chosen != self.chosen_was:
            self.chosen_was = chosen
            self.follow_timer.start()
        # The shown item's keys as the timeline has them now (it reads edits a moment
        # after the engine says): shown again when they change.
        k = self.keyed_item() if not self.open else None
        keys = repr(K.of(k[1].get("props"))) if k else None
        if keys != getattr(self, "keys_was", None):
            self.keys_was = keys
            self.follow_timer.start()
        shown = self.widget_shown()
        if shown != getattr(self, "shown_was", None):
            self.shown_was = shown
            self.show_handles()

    # Changing them.

    def begin(self, label):
        if self.open or not self.items():
            return
        self.ctx.engine.begin(label, preview=True)
        self.open = True

    def finish(self):
        self.send()
        if self.open:
            self.open = False
            try:
                self.ctx.engine.commit()
            except Exception as ex:  # noqa: BLE001
                self.ctx.say(f"inspector: {ex}")
            self.refresh()

    def change(self, settings, label, each=None):
        """Set settings on every item, or `each` (per item, by its index) where a pair is
        set by one half: within a drag the last of them is sent as the loop comes round,
        else at once as one undo step."""
        if self.filling or not self.items():
            return
        self.pending = (settings, each, label)
        if self.open:
            self.send_timer.start()
        else:
            self.send()
            self.refresh()

    def send(self):
        if self.pending is None:
            return
        settings, each, label = self.pending
        self.pending = None
        e = self.ctx.engine
        try:
            # One item shown, the playhead on it: a setting that has keyframes gets a key
            # there with the setting itself, one step (the engine's, SetCompositing's key_at).
            k = self.keyed_item()
            at = k[2] if k is not None and K.covers(k[1], k[2]) else None
            if each is None or at is not None:
                e.set_compositing(self.items(), settings if each is None else each(0), label=label, key_at=at)
                return
            # A pair set by one half keeps each item's other half: each item's own
            # settings, one command (a step of its own unless a drag's preview is open).
            its = self.items()
            e.set_compositing(its[0], each(0), label=label, also=[(it, each(i)) for i, it in enumerate(its) if i])
        except Exception as ex:  # noqa: BLE001  (refused: said, shown as it is)
            self.ctx.say(f"inspector: {ex}")

    # Keyframes.

    def keyed_item(self):
        """(track, item, playhead) when one item is shown, from the timeline; else None."""
        if len(self.items()) != 1:
            return None
        tl = C.timeline_panel(self.ctx._shell)
        if tl is None:
            return None
        want = self.items()[0]
        hit = next(((t, it) for t in tl.tracks for it in t["items"] if it["id"] == want), None)
        if hit is None:
            return None
        return hit[0], hit[1], tl.playhead_flicks()

    def keyed_now(self):
        """The one item's settings that have keys, as they are at the playhead (in place
        of its own, in what GetCompositing gave), so what is shown and changed is that."""
        k = self.keyed_item()
        if k is None or not self.infos:
            return
        _, it, at = k
        keys = K.of(it.get("props"))
        if not keys or not K.covers(it, at):
            return
        comp = self.infos[0]["compositing"]
        try:
            rows = self.ctx.engine.key_values([(it["id"], name, [at], True) for name in keys])
        except Exception:  # noqa: BLE001  (gone: shown as it is set)
            return
        for name, row in zip(keys, rows):
            v = row["values"][0] if row["keyed"] else None
            if v is None:
                continue
            if name.startswith("effect."):
                _, n, setting = (name.split(".") + ["", ""])[:3]
                fx = comp.get("effects") or []
                if n.isdigit() and int(n) < len(fx):
                    fx[int(n)][setting] = v[0]
            elif name in comp:
                comp[name] = v if (len(v) > 1 or isinstance(comp[name], list)) else v[0]
                if name == "scale" and len(v) == 1:
                    comp[name] = [v[0], v[0]]

    def current(self, name):
        """A setting's value now, as stored (parts), from what is shown."""
        comp = self.infos[0]["compositing"] if self.infos else {}
        if name.startswith("effect."):
            _, n, setting = (name.split(".") + ["", ""])[:3]
            fx = comp.get("effects") or []
            return [fx[int(n)].get(setting, 0.0)] if n.isdigit() and int(n) < len(fx) else [0.0]
        if name.startswith("matte.") and getattr(self, "mask_stack", None) is not None:
            return self.mask_stack.current(name)
        if name == "stabilize.strength" and getattr(self, "stabilize_section", None) is not None:
            return [self.stabilize_section.strength_now()]
        v = K.parts(comp.get(name, I.DEFAULTS.get(name, 0.0)))
        return [v[0], v[0]] if name == "scale" and len(v) == 1 else v

    def toggle_key(self, name):
        """The keyframe button: a key of `name` at the playhead, or the one there taken off."""
        k = self.keyed_item()
        if k is None:
            return
        _, it, at = k
        if not K.covers(it, at):
            self.ctx.tip(TX.tr("Put the playhead on the item to key it"), self.form)
            return
        src = K.source_time(it, at)
        e = self.ctx.engine
        try:
            if K.key_index(K.of(it.get("props")).get(name, []), src) is not None:
                e.delete_keys([(it["id"], name, [src])], label=TX.tr("Remove {setting} keyframe", setting=K.label(name)))
            else:
                # At the value it has there.
                e.set_key(it["id"], name, at, sequence_time=True, label=TX.tr("Add {setting} keyframe", setting=K.label(name)))
        except Exception as ex:  # noqa: BLE001
            self.ctx.say(f"inspector: {ex}")
        self.follow_timer.start()

    def go_key(self, name, way):
        """The playhead to `name`'s previous (way -1) or next keyframe."""
        k = self.keyed_item()
        if k is None:
            return
        _, it, at = k
        ks = K.of(it.get("props")).get(name, [])
        src = K.source_time(it, at)
        to = K.previous_before(ks, src) if way < 0 else K.next_after(ks, src)
        tl = C.timeline_panel(self.ctx._shell)
        if to is not None and tl is not None:
            tl.seek_to(K.timeline_time(it, to))

    def solo_setting(self, name, on):
        """Solo: the shown item's track's drawer narrowed to `name`, or back to every line."""
        k = self.keyed_item() if len(self.items()) == 1 else None
        tl = C.timeline_panel(self.ctx._shell)
        if tl is None:
            return
        tracks = {k[0]["id"]} if k else {t["id"] for t in tl.tracks for i in t["items"] if i["id"] in self.items()}
        for tid in tracks:
            tl.solo_keys(track=tid, setting=name if on else "")
        self.show_keys()

    def show_keys(self):
        """Each setting's keyframe controls: solo as its track's drawer has it, and the
        circle, arrows, as the one item's keys and the playhead have them."""
        k = self.keyed_item()
        tl = C.timeline_panel(self.ctx._shell)
        ms = getattr(self, "mask_stack", None)
        for kc in self.key_controls + self.fx_keys + (ms.keys if ms is not None else []):
            if k is None or tl is None:
                kc.show_state(False, False, False, False, False, False)
                continue
            track, it, at = k
            ks = K.of(it.get("props")).get(kc.name, [])
            src = K.source_time(it, at)
            covers = K.covers(it, at)
            kc.show_state(tl.key_solo.get(str(track["id"])) == kc.name, covers, bool(ks), covers and K.key_index(ks, src) is not None,
                          K.previous_before(ks, src) is not None, K.next_after(ks, src) is not None)

    def set_pair(self, key, axis, v, label):
        def each(i):
            p = list(self.infos[i]["compositing"][key])
            p[axis] = v
            return {key: p}
        self.change({}, label, each)

    def set_scale(self, axis, v, label):
        if self.locked():
            # Locked, either one sets both.
            self.fields["scale_y" if axis == 0 else "scale_x"].show_value(v)
            self.change({"scale": round(v / 100, 5)}, label)
            return
        self.set_pair("scale", axis, round(v / 100, 5), label)

    def set_crop(self, side, v, label):
        def each(i):
            c = list(self.infos[i]["compositing"]["crop"])
            c[side] = round(v / 100, 5)
            return {"crop": c}
        self.change({}, label, each)

    def locked(self):
        return self.scale_locked

    def set_locked(self, on):
        """Scale X and Y locked together, or each its own. Locking items whose height
        differs gives them their width's."""
        self.show_locked(on)
        if on and not self.filling and self.values.get("scale") and self.values["scale"][0] != self.values["scale"][1]:
            self.change({"scale": self.values["scale"][0]}, TX.tr("Lock scale"))

    def show_locked(self, on):
        """The chain link as it is: nothing of the items changes."""
        self.scale_locked = bool(on)
        if getattr(self, "uniform", None) is not None:
            self.uniform.setChecked(self.scale_locked)
            self.lock_icons()

    def lock_icons(self):
        on = self.locked()
        self.uniform.setIcon(QtGui.QIcon(icons.pixmap("inspector.lock_scale", 18, self.ctx.theme, ratio=self.uniform.devicePixelRatioF(), on=on)))
        self.uniform.setToolTip(TX.tr("Scale X and Y locked together: click to unlock") if on else TX.tr("Scale X and Y each their own: click to lock them together"))

    def show_swatch(self, part, rgb):
        sw = self.swatches[part]
        if rgb is None:
            sw.setStyleSheet("")
            sw.setText("—")
            return
        sw.setText("")
        c = QtGui.QColor.fromRgbF(*[min(1.0, max(0.0, x)) for x in rgb])
        sw.setStyleSheet(f"QToolButton {{ background: {c.name()}; border: 1px solid {self.ctx.theme.color('text_dim').name()}; }}")

    def choose_colour(self, part):
        """The border's or shadow's color, from the color box; it is turned on with it."""
        if not self.items():
            return
        rgb = self.values.get(f"{part}_colour") or I.DEFAULTS[f"{part}_colour"]
        if self.ctx._shell.answers:
            got = self.ctx._shell.answers.pop(0)
        else:
            c = QtWidgets.QColorDialog.getColor(QtGui.QColor.fromRgbF(*rgb), self.form, TX.tr("The border's color") if part == "border" else TX.tr("The drop shadow's color"))
            if not c.isValid():
                return
            got = [round(c.redF(), 4), round(c.greenF(), 4), round(c.blueF(), 4)]
        self.change({f"{part}_colour": got, part: True}, TX.tr("Border color") if part == "border" else TX.tr("Shadow color"))

    def wheel(self, field, delta):
        """A wheel's notches on a field: tried as they come, one undo step once they stop."""
        if not self.items():
            return
        if not self.open:
            self.begin(TX.tr("Inspector {setting}", setting=field.title))
        v = field.number()
        field.changed(round((field.default if v is None else v) + delta, field.decimals))
        if self.open:
            self.wheel_timer.start()

    def on_event(self, event):
        if event.HasField("transport"):
            t = event.transport
            if t.monitor != 1:
                # The source monitor's: another clip loaded there, or it made the active one.
                if self.clip_key_now() != getattr(self, "clip_key", None) and not self.open:
                    self.follow_timer.start()
                return
            moving = t.session_open and t.motion_num != 0
            frame = (t.sequence if t.session_open else 0, t.frame)
            if not moving and frame != self.frame_was:
                self.frame_was = frame
                self.follow_timer.start()
        elif event.HasField("view") and event.view.key == K.LANES:
            self.show_keys()
        elif event.HasField("project") or (event.HasField("view") and event.view.key == C.TRACKS_OFF):
            if not self.open:
                self.follow_timer.start()
        elif event.HasField("status"):
            if self.clip_key_now() != getattr(self, "clip_key", None) and not self.open:
                self.follow_timer.start()

    def close(self):
        self.chosen_watch.stop()
        self.finish()
        T.show(self.ctx._shell, 0)
