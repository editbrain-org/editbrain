"""The Color panel: the correction of the picture under the record monitor's playhead,
or of its whole track. A tab beside Bins (Color ▸ Color tab, or the Color layout).

What it corrects is the item chosen in the timeline, else the top picture under the
playhead on the selected tracks; "This use" corrects that one use of the clip, "Track"
everything on its track (after each item's own). Four wheels (lift, gamma, gain,
offset), each a color balance with a master slider under it and its red, green and
blue typed; then contrast about its pivot, saturation, temperature and tint; a look (a
LUT in the media's library) and bypass. A drag is tried as it goes and kept as one undo
step on release; Shift drags finely, double-click puts a control back."""

import math

from PySide6 import QtCore, QtGui, QtWidgets

from editbrain import registry
from editbrain import text as TX
from editbrain_shell import correction as C
from editbrain_shell import controls as CT
from editbrain_shell import help as H
from editbrain_shell import menus as M
from editbrain_shell.kinds import correction_sections as S


class Drag:
    """A drag on a control: tried as it goes, one undo step on release."""

    def __init__(self, owner, label):
        self.owner, self.label = owner, label

    def __enter__(self):
        self.owner.begin(self.label)
        return self

    def __exit__(self, *exc):
        self.owner.finish()


class Wheel(QtWidgets.QWidget):
    """A color balance: the puck's way from the center is its color, as the vectorscope
    shows it (Cb right, Cr up), at most `reach` at the rim; luma is the master slider's."""

    def __init__(self, owner, name):
        super().__init__()
        self.owner, self.name = owner, name
        self.reach = C.WHEELS[name]["reach"]
        self.chroma = (0.0, 0.0)
        self.start = None
        self.setMinimumSize(96, 96)
        self.setSizePolicy(QtWidgets.QSizePolicy.Policy.Expanding, QtWidgets.QSizePolicy.Policy.Expanding)
        H.tag(self, "panel/colour")

    def disc(self):
        s = min(self.width(), self.height()) - 8
        return QtCore.QRectF((self.width() - s) / 2, (self.height() - s) / 2, s, s)

    def paintEvent(self, _):
        t = self.owner.ctx.theme
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        r = self.disc()
        c = r.center()
        ring = QtGui.QConicalGradient(c, 0)
        for i in range(13):
            a = i / 12 * 2 * math.pi
            rgb = C.rgb_of(0.5, math.cos(a) * 0.35, math.sin(a) * 0.35)
            ring.setColorAt(i / 12, QtGui.QColor.fromRgbF(*[min(1, max(0, v)) for v in rgb]))
        p.setPen(QtCore.Qt.PenStyle.NoPen)
        p.setBrush(ring)
        p.drawEllipse(r)
        fade = QtGui.QRadialGradient(c, r.width() / 2)
        base = QtGui.QColor(t.color("base"))
        fade.setColorAt(0, base)
        base.setAlpha(120)
        fade.setColorAt(0.8, base)
        base.setAlpha(0)
        fade.setColorAt(1, base)
        p.setBrush(fade)
        p.drawEllipse(r)
        p.setPen(QtGui.QPen(t.color("text_dim"), 1))
        p.drawLine(QtCore.QPointF(c.x() - 5, c.y()), QtCore.QPointF(c.x() + 5, c.y()))
        p.drawLine(QtCore.QPointF(c.x(), c.y() - 5), QtCore.QPointF(c.x(), c.y() + 5))
        x, y = self.puck()
        p.setPen(QtGui.QPen(t.color("text_bright"), 2))
        p.setBrush(QtCore.Qt.BrushStyle.NoBrush)
        p.drawEllipse(QtCore.QPointF(x, y), 5, 5)

    def puck(self):
        r = self.disc()
        k = r.width() / 2 / self.reach
        return r.center().x() + self.chroma[0] * k, r.center().y() - self.chroma[1] * k

    def mousePressEvent(self, e):
        if e.button() != QtCore.Qt.MouseButton.LeftButton or not self.isEnabled():
            return
        self.start = (e.position(), self.chroma)
        self.owner.begin(TX.tr("Color {what}", what=self.name))

    def mouseMoveEvent(self, e):
        if self.start is None:
            return
        at, (cb, cr) = self.start
        fine = 0.1 if e.modifiers() & QtCore.Qt.KeyboardModifier.ShiftModifier else 1.0
        k = self.reach / (self.disc().width() / 2) * fine
        d = e.position() - at
        cb, cr = cb + d.x() * k, cr - d.y() * k
        n = math.hypot(cb, cr)
        if n > self.reach:
            cb, cr = cb * self.reach / n, cr * self.reach / n
        if fine < 1:  # each move from where Shift took it, so fine stays fine
            self.start = (e.position(), (cb, cr))
        self.owner.set_wheel(self.name, chroma=(cb, cr))

    def mouseReleaseEvent(self, e):
        if self.start is not None:
            self.start = None
            self.owner.finish()

    def mouseDoubleClickEvent(self, e):
        self.owner.set_wheel(self.name, chroma=(0.0, 0.0), label=TX.tr("Reset {what} balance", what=self.name))


class Slider(CT.Slider):
    """The shared slider (docs/design-guide.md, rule 2), a drag one undo step: `on_change(v,
    label)`, the label None within the drag, "Reset …" for the default."""

    def __init__(self, owner, label, lo, hi, default, on_change, tag="panel/colour"):
        self.owner, self.label = owner, label

        def changed(v, final):
            if self.start is not None:
                on_change(v, None)  # within the drag (its transaction is open)
            else:
                on_change(v, TX.tr("Reset {what}", what=label) if final and v == default else TX.tr("Color {what}", what=label))
        super().__init__(owner.ctx, lo, hi, default, default=default, on_change=changed,
                         on_begin=lambda: owner.begin(TX.tr("Color {what}", what=label)), on_end=owner.finish, decimals=4)
        H.tag(self, tag)


def spin(ctx, lo, hi, decimals, step, tip="", on_change=None):
    """The shared number field (rule 2): typed, the wheel steps it."""
    s = CT.NumberField(ctx, 0.0, lo, hi, decimals, step=step, on_change=(lambda v, _final: on_change(v)) if on_change else None, width=58)
    s.setFocusPolicy(QtCore.Qt.FocusPolicy.ClickFocus)
    if tip:
        s.setToolTip(tip)
    return s


@registry.panel("colour", "Color")
class Colour(registry.Panel):

    scrolls = True
    keys = {}

    def panel_menu(self, at):
        """The tab's right-click: what it corrects, and the correction's commands."""
        m = M.Menu(self.ctx, "colour", TX.tr("Color"), help="task/colour", parent=self.ctx._host)
        track = self.ctx.args.get("target") == "track"
        m.command("colour.target_item", TX.tr("Correct this use"), checked=not track)
        m.command("colour.target_track", TX.tr("Correct the whole track"), checked=track)
        m.sep()
        m.command("colour.bypass")
        m.command("colour.reset")
        m.command("colour.copy")
        m.command("colour.paste", why=None if getattr(self.ctx._shell, "copied_correction", None) else TX.tr("no correction is copied"))
        m.command("colour.copy_to_uses")
        looks = m.sub(TX.tr("Looks and LUTs"))
        looks.command("colour.import_look")
        looks.command("colour.look_purpose")
        looks.command("colour.viewing_lut")
        m.command("colour.isolate")
        sec = m.sub(TX.tr("Secondaries"))
        sec.command("colour.pick_secondary")
        sec.command("colour.add_secondary")
        sec.command("colour.remove_secondary")
        solo = m.sub(TX.tr("Solo"))
        now = self.soloed() if self.info else None
        for part, title in (("shadows", TX.tr("The shadows")), ("midtones", TX.tr("The midtones")), ("highlights", TX.tr("The highlights")), ("secondary", TX.tr("The secondary shown"))):
            solo.command("colour.solo_" + part, title, checked=bool(now) and now[0] == part)
        solo.command("colour.solo_off", TX.tr("Nothing"))
        m.command("colour.reset_curve")
        m.sep()
        m.command("colour.layout")
        m.exec(at)

    def build(self):
        self.filling = False
        self.open = False  # a drag's preview transaction
        self.pending = None  # (fields, label): the last change of a drag, not yet sent
        self.send_timer = QtCore.QTimer(singleShot=True, interval=0)
        self.send_timer.timeout.connect(self.send)
        self.follow_timer = QtCore.QTimer(singleShot=True, interval=0)
        self.follow_timer.timeout.connect(self.refresh)
        self.chosen_watch = QtCore.QTimer(interval=200)
        self.chosen_watch.timeout.connect(self.watch_chosen)
        self.chosen_was = None
        self.place = None  # {"item", "track", "name", "track_name"}
        self.info = None  # GetCorrection of what is corrected
        self.frame_was = None
        self.histogram = None  # the frame's brightness before the correction (GetCorrection)
        self.histogram_channels = None  # its red, green and blue: what those curves are drawn over
        self.hist_key = None  # (target, sequence, frame) it is of
        self.sent = False  # a change of this panel's went since the last refresh
        self.solo_of = 0  # the target this panel soloed a part of

        root = QtWidgets.QWidget()
        outer = QtWidgets.QVBoxLayout(root)
        outer.setContentsMargins(6, 6, 6, 6)
        self.what = QtWidgets.QLabel()
        self.what.setWordWrap(True)
        outer.addWidget(self.what)
        # This use / Track in the header (docs/design-guide.md).
        self.target_seg = CT.Segmented(self.ctx, [("item", TX.tr("This use")), ("track", TX.tr("Track"))], self.mode(),
                                       on_change=lambda m: self.ctx.run("colour.target_" + m))
        self.modes = dict(self.target_seg.buttons)
        for m, b in self.modes.items():
            H.tag(b, "colour.target_" + m)

        # A correction kept to a window: one of the item's mask shapes, and which set of
        # controls the wheels are on (docs/compositing-audio-spec.md, step 5).
        self.side = "inside"
        self.window_row = QtWidgets.QWidget()
        wr = QtWidgets.QHBoxLayout(self.window_row)
        wr.setContentsMargins(0, 0, 0, 0)
        wr.addWidget(CT.dim(QtWidgets.QLabel(TX.tr("Window"))))
        self.window = H.tag(QtWidgets.QComboBox(), "colour.window_shape")
        self.window.setFocusPolicy(QtCore.Qt.FocusPolicy.ClickFocus)
        self.window.setToolTip(TX.tr("Keep this correction inside one of the item's mask shapes (the Inspector's Mask), another outside it; that shape then grades only"))
        self.window.activated.connect(self.chose_window)
        wr.addWidget(self.window, 1)
        self.side_seg = CT.Segmented(self.ctx, [("inside", TX.tr("Inside")), ("outside", TX.tr("Outside"))], "inside", on_change=self.chose_side)
        self.side_seg.setToolTip(TX.tr("Which correction the wheels are on: inside the window, or outside it (no look of its own)"))
        wr.addWidget(self.side_seg)
        self.isolate_b = CT.Button(self.ctx, TX.tr("Isolate"), command="colour.isolate", key=False)
        wr.addWidget(self.isolate_b)
        outer.addWidget(self.window_row)

        self.form = QtWidgets.QWidget()
        outer.addWidget(self.form, 1)
        lay = QtWidgets.QVBoxLayout(self.form)
        lay.setContentsMargins(0, 0, 0, 0)

        wheels = QtWidgets.QHBoxLayout()
        self.wheels, self.masters, self.numbers = {}, {}, {}
        for name, spec in C.WHEELS.items():
            col = QtWidgets.QVBoxLayout()
            title = QtWidgets.QLabel(TX.tr(spec["title"]))
            title.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
            col.addWidget(title)
            w = Wheel(self, name)
            self.wheels[name] = w
            col.addWidget(w, 1)
            lo, hi = spec["master"]
            m = Slider(self, f"{name} master", lo, hi, 0.0, lambda v, label, n=name: self.set_wheel(n, master=v, label=label))
            self.masters[name] = m
            col.addWidget(m)
            row = QtWidgets.QHBoxLayout()
            row.setSpacing(2)
            lo, hi = C.RANGES[name]
            for k, ch in enumerate("RGB"):
                s = spin(self.ctx, lo, hi, 3, 0.01, f"{spec['title']} {('red', 'green', 'blue')[k]}", on_change=lambda v, n=name, k=k: self.typed(n, k, v))
                self.numbers[(name, k)] = s
                row.addWidget(s)
            col.addLayout(row)
            wheels.addLayout(col, 1)
        lay.addLayout(wheels, 1)

        grid = QtWidgets.QGridLayout()
        grid.setColumnStretch(1, 1)
        grid.setColumnStretch(4, 1)
        self.sliders = {}
        for i, (name, title, (lo, hi), default, (tlo, thi), dec) in enumerate(C.SLIDERS):
            r, c = i % 3, i // 3 * 3
            grid.addWidget(QtWidgets.QLabel(TX.tr(title)), r, c)
            s = Slider(self, name, lo, hi, default, lambda v, label, n=name: self.change({n: round(v, 4)}, label or TX.tr("Color {what}", what=n)))
            n = spin(self.ctx, tlo, thi, dec, 0.01, on_change=lambda v, nm=name: self.change({nm: v}, TX.tr("Color {what}", what=nm)))
            self.sliders[name] = (s, n)
            grid.addWidget(s, r, c + 1)
            grid.addWidget(n, r, c + 2)
        lay.addLayout(grid)
        self.sections = S.Sections(self, Wheel, Slider)
        self.sections.add_to(lay)

        bottom = QtWidgets.QHBoxLayout()
        bottom.addWidget(QtWidgets.QLabel(TX.tr("Look")))
        self.look = H.tag(QtWidgets.QComboBox(), "colour.import_look")
        self.look.setFocusPolicy(QtCore.Qt.FocusPolicy.ClickFocus)
        self.look.activated.connect(self.chose_look)
        bottom.addWidget(self.look, 1)
        self.bypass = H.tag(CT.Toggle(self.ctx, TX.tr("Bypass")), "colour.bypass")
        self.bypass.setFocusPolicy(QtCore.Qt.FocusPolicy.NoFocus)
        self.bypass.clicked.connect(lambda: self.ctx.run("colour.bypass"))
        bottom.addWidget(self.bypass)
        for name, text in (("colour.copy", TX.tr("Copy")), ("colour.paste", TX.tr("Paste")), ("colour.copy_to_uses", TX.tr("Copy to other uses")), ("colour.reset", TX.tr("Reset all"))):
            b = H.tag(QtWidgets.QPushButton(text), name)
            b.setProperty("kind", "ghost" if name == "colour.reset" else "")
            b.setFocusPolicy(QtCore.Qt.FocusPolicy.NoFocus)
            b.clicked.connect(lambda _=False, n=name: self.ctx.run(n))
            bottom.addWidget(b)
            if name == "colour.copy_to_uses":
                self.copy_b = b
        lay.addLayout(bottom)
        self.look_note = CT.Banner(self.ctx, TX.tr("Look made for Rec. 709"), TX.tr("In this ACES project it is applied to the picture as shown: what is brighter than white is lost."))
        self.look_note.hide()
        lay.addWidget(self.look_note)
        self.refresh()
        self.chosen_watch.start()
        root.setContextMenuPolicy(QtCore.Qt.ContextMenuPolicy.CustomContextMenu)
        root.customContextMenuRequested.connect(lambda at: self.ctx.panel_menu(root.mapToGlobal(at)))
        return root

    def header(self):
        return self.target_seg

    def more_menu(self, at):
        """⋯: the tab's right-click menu."""
        self.panel_menu(at)
        return True

    # What it corrects.

    def mode(self):
        return self.ctx.args.get("target", "item")

    def target(self):
        if self.place is None:
            return 0
        return self.place["item"] if self.mode() == "item" else self.place["track"]

    def refresh(self):
        """Find what is corrected again, and show its correction."""
        if self.open:
            return
        self.place = C.place(self.ctx._shell)
        self.info = None
        t = self.target()
        # A solo is of what the panel shows: it goes when that changes.
        if self.solo_of and self.solo_of != t:
            self.solo(None)
        if t:
            try:
                self.info = self.ctx.engine.correction(t)
            except Exception as ex:  # noqa: BLE001  (gone: shown as nothing)
                self.ctx.say(f"color: {ex}")
        self.sent = False
        self.fetch_histogram()
        self.show_info()

    # Past the basic controls (kinds/correction_sections.py).

    def correction(self):
        """What is corrected's correction; with nothing to correct, none (its curves
        still draw, as straight lines)."""
        return (self.info or {}).get("correction") or {}

    def ranges(self):
        return {**S.RANGE_DEFAULT, **(self.correction().get("ranges") or {})}

    def soloed(self):
        """What is soloed of the correction shown: (part, secondary) or None."""
        s = (self.info or {}).get("solo")
        return (s["part"], s.get("secondary", 0)) if s else None

    def solo(self, which):
        """Solo a part of the correction shown ((part, secondary)), or None for nothing."""
        t = self.target() if which else self.solo_of
        try:
            if which:
                info = self.ctx.engine.set_correction_solo(t, which[0], which[1])
                self.solo_of = t
                if self.info is not None and info:
                    self.info["solo"] = info.get("solo")
            else:
                self.ctx.engine.set_correction_solo()
                self.solo_of = 0
                if self.info is not None:
                    self.info["solo"] = None
        except Exception as ex:  # noqa: BLE001  (refused: said)
            self.ctx.say(f"color: {ex}")
        self.sections.show()

    def fetch_histogram(self):
        """The histogram the curves and ranges are drawn over: asked for when one of
        those sections is open and the frame, or what is corrected, has changed."""
        m = self.ctx._shell.monitor_states["record"]
        key = (self.target(), m.sequence, m.frame)
        if not self.sections.wants_histogram() or not key[0]:
            return
        if key == self.hist_key and self.histogram is not None:
            return
        try:
            got = self.ctx.engine.correction(key[0], histogram=True)
            self.histogram, self.histogram_channels = got.get("histogram"), got.get("histogram_channels")
            self.hist_key = key
        except Exception as ex:  # noqa: BLE001
            self.histogram = self.histogram_channels = None
            self.ctx.say(f"color: {ex}")

    def change_fine(self, fields, label, local):
        """Set curves, ranges or secondaries: `local` changes the correction as shown
        here, `fields` goes to the engine as the panel's own changes do."""
        if self.filling or self.info is None or not self.target() or self.side != "inside":
            return
        local(self.info["correction"])
        self.pending = (fields, label or TX.tr("Color"))
        if self.open:
            self.send_timer.start()
        else:
            self.send()
            self.refresh()

    def show_info(self):
        self.filling = True
        try:
            on = self.info is not None
            self.form.setEnabled(on)
            self.target_seg.set_value(self.mode())
            self.target_seg.setEnabled(self.place is not None)
            self.sections.show()
            if self.place is None:
                self.what.setText(TX.tr("Park the record monitor on a picture in the sequence, or choose one in the timeline."))
                return
            p = self.place
            if self.mode() == "item":
                self.what.setText(TX.tr("<b>{name}</b> on {track}, this use (the track has its own too)", name=p['name'], track=p['track_name']) if self.info and self.info.get("track_set")
                                  else TX.tr("<b>{name}</b> on {track}, this use", name=p['name'], track=p['track_name']))
            else:
                self.what.setText(TX.tr("Track <b>{track_name}</b>: everything on it, after each item's own", track_name=p['track_name']))
            self.copy_b.setEnabled(self.mode() == "item")
            if not on:
                return
            self.show_window()
            v = self.values()
            for name in C.WHEELS:
                master, chroma = C.split(name, v[name])
                self.wheels[name].chroma = chroma
                self.wheels[name].update()
                self.masters[name].set_value(master)
                self.masters[name].update()
                for k in range(3):
                    self.numbers[(name, k)].setValue(v[name][k])
            for name, (s, n) in self.sliders.items():
                s.set_value(v[name])
                s.update()
                n.setValue(v[name])
            self.look.clear()
            self.look.addItem(TX.tr("None"), None)
            for lut in self.info.get("luts", []):
                self.look.addItem(lut, lut)
            if v.get("look") and self.look.findData(v["look"]) < 0:
                self.look.addItem(f"{v['look']} (missing)", v["look"])
            self.look.addItem(TX.tr("Import a LUT file…"), C.IMPORT)
            if v.get("look"):
                self.look.addItem(TX.tr("What this look is for…"), C.PURPOSE)
            self.look.setCurrentIndex(max(0, self.look.findData(v.get("look"))))
            # In an ACES project a look made for a screen's picture costs its highlights.
            made_for = (self.info.get("lut_purposes") or {}).get(v.get("look") or "", {}).get("takes", "")
            self.look_note.setVisible(bool(v.get("look")) and bool(self.info.get("aces")) and made_for != "acescct")
            self.bypass.setChecked(bool(self.info["correction"].get("bypass")))
            self.look.setEnabled(self.side == "inside")
        finally:
            self.filling = False

    def watch_chosen(self):
        tl = C.timeline_panel(self.ctx._shell)
        chosen = frozenset(tl.selected) if tl is not None else None
        if chosen != self.chosen_was:
            self.chosen_was = chosen
            self.follow_timer.start()

    # Changing it.

    def begin(self, label):
        if self.open or not self.target():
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
                self.ctx.say(f"color: {ex}")
            self.refresh()

    def change(self, fields, label):
        """Set controls: within a drag the last of them is sent as the loop comes round,
        else at once as one undo step."""
        if self.filling or not self.target():
            return
        v = self.values()
        for k, val in fields.items():
            if k in v:
                v[k] = val
        if self.side == "outside":
            fields = {"outside": dict(fields)}
        self.pending = (fields, label)
        if self.open:
            self.show_live()
            self.send_timer.start()
        else:
            self.send()
            self.refresh()

    def send(self):
        if self.pending is None:
            return
        fields, label = self.pending
        self.pending = None
        self.sent = True
        try:
            self.ctx.engine.set_correction(self.target(), fields, label=label)
        except Exception as ex:  # noqa: BLE001  (refused: said, shown as it is)
            self.ctx.say(f"color: {ex}")

    def show_live(self):
        """The controls as a drag has them, without asking the engine."""
        self.filling = True
        try:
            v = self.values()
            for name in C.WHEELS:
                for k in range(3):
                    self.numbers[(name, k)].setValue(v[name][k])
                self.wheels[name].update()
                self.masters[name].update()
            for name, (s, n) in self.sliders.items():
                s.set_value(v[name])
                s.update()
                n.setValue(v[name])
        finally:
            self.filling = False

    def set_wheel(self, name, master=None, chroma=None, label=None):
        if self.info is None:
            return
        m0, c0 = C.split(name, self.values()[name])
        m = m0 if master is None else master
        c = c0 if chroma is None else chroma
        self.wheels[name].chroma = c
        self.masters[name].set_value(m)
        self.change({name: C.join(name, m, c)}, label or TX.tr("Color {what}", what=name))

    def typed(self, name, k, v):
        if self.filling or self.info is None:
            return
        rgb = list(self.values()[name])
        rgb[k] = v
        self.change({name: rgb}, TX.tr("Color {what}", what=name))

    def chose_look(self, i):
        if self.filling:
            return
        data = self.look.itemData(i)
        if data in (C.IMPORT, C.PURPOSE):
            self.ctx.run("colour.import_look" if data == C.IMPORT else "colour.look_purpose")
            self.refresh()
            return
        self.change({"look": data}, TX.tr("Color look"))

    # The window.

    def values(self):
        """The controls the wheels are on: the correction's own, or outside its window."""
        c = self.info["correction"]
        if self.side == "outside" and c.get("inside"):
            if not isinstance(c.get("outside"), dict):
                c["outside"] = dict(C.OUTSIDE)
            return c["outside"]
        return c

    def show_window(self):
        """The Window row: the item's shapes (this use only), and Inside/Outside."""
        item = self.mode() == "item" and self.place is not None
        self.window_row.setVisible(item)
        if not item:
            self.side = "inside"
            return
        inside = int(self.info["correction"].get("inside") or 0)
        self.window.clear()
        self.window.addItem("None (everywhere)", 0)
        try:
            for s in self.ctx.engine.matte(self.place["item"]).get("sources") or []:
                if s["kind"] != "track":
                    self.window.addItem(f"{s['kind'].title()} {s['id']}", s["id"])
        except Exception:  # noqa: BLE001  (a title: no stack)
            pass
        self.window.setCurrentIndex(max(0, self.window.findData(inside)))
        if not inside:
            self.side = "inside"
        self.side_seg.setVisible(bool(inside))
        self.side_seg.set_value(self.side)

    def chose_window(self, i):
        if self.filling or self.place is None:
            return
        sid = self.window.itemData(i) or 0
        try:
            self.ctx.engine.set_correction(self.place["item"], {"inside": sid}, label=TX.tr("Color window") if sid else TX.tr("Color everywhere"))
        except Exception as ex:  # noqa: BLE001  (refused: said)
            self.ctx.say(f"color: {ex}")
        self.refresh()

    def chose_side(self, side):
        self.side = side
        self.show_info()

    def on_event(self, event):
        if event.HasField("transport"):
            t = event.transport
            if t.monitor != 1:
                return
            moving = t.session_open and t.motion_num != 0
            frame = (t.sequence if t.session_open else 0, t.frame)
            if not moving and frame != self.frame_was:
                self.frame_was = frame
                self.follow_timer.start()
        elif event.HasField("project") or (event.HasField("view") and event.view.key == C.TRACKS_OFF):
            if not self.open:
                # Another's change may be to the picture the histogram is of.
                if event.HasField("project") and not self.sent:
                    self.hist_key = None
                self.follow_timer.start()

    def close(self):
        self.chosen_watch.stop()
        self.finish()
        if self.solo_of:
            self.solo(None)
