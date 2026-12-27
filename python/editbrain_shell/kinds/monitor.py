"""The source and record monitors: the engine's picture, with a position bar and
timecode under it. A panel kind like any other (registry.Panel), only built in.

On the picture, a title being edited takes the mouse (titles.Editing); right-click
gives the monitor's Guides menu. The source monitor's picture drags onto the timeline:
its marked clip cut in where it is dropped (SOURCE_MIME). A clip or sequence dragged
from a bin onto a monitor loads into it: a sequence onto the source monitor, to cut
from, shows in the timeline's Source tab too."""

import json
import time

from PySide6 import QtCore, QtGui, QtWidgets

from editbrain import registry
from editbrain.qt import Monitor as Picture
from editbrain import text as TX
from editbrain_shell import multicam as MC
from editbrain_shell import titler_monitor as TM
from editbrain_shell import tracking_monitor as TR
from editbrain_shell import title_library as TL
from editbrain_shell import buttons as B
from editbrain_shell import controls as C
from editbrain_shell import marks as MK
from editbrain_shell import masking as MS
from editbrain_shell import markers as MR
from editbrain_shell import menus as M
from editbrain_shell import proxies as PX
from editbrain_shell import trim_view as TV

SOURCE_MIME = "application/x-editbrain-source"  # the source monitor's clip, dragged: its id
OBJECTS_MIME = "application/x-editbrain-objects"  # clips and sequences dragged from a bin: a JSON list of ids


OUTLINE = 4  # pixels round a monitor for its outline: 2 of ring, 2 of line


class PositionBar(QtWidgets.QWidget):
    """The monitor's whole length: the marked stretch shaded between its in and out
    marks, its markers (sequence markers as flags along the top, clip markers as dots
    along the bottom) and the playhead. Click or drag to move the playhead there."""

    def __init__(self, owner):
        super().__init__()
        self.owner = owner
        self.setFixedHeight(owner.ctx.theme.size("bar_height"))
        # It paints all of itself: what's behind it isn't painted again each time it is.
        self.setAttribute(QtCore.Qt.WidgetAttribute.WA_OpaquePaintEvent)

    def x_of(self, frame, st):
        w = self.width() - 12
        return 6 + (frame / max(st.end, 1)) * w

    def paintEvent(self, e):
        st, t = self.owner.state_(), self.owner.ctx.theme
        p = QtGui.QPainter(self)
        p.fillRect(self.rect(), t.color("track"))
        h = self.height()
        p.fillRect(QtCore.QRectF(6, h / 2 - 2, self.width() - 12, 4), t.color("track_line"))
        if not st.target and not st.end:
            return
        i, o = st.marks()
        self.flags = []
        if i is not None or o is not None:
            a = self.x_of(i if i is not None else 0, st)
            b = self.x_of(o if o is not None else st.end, st)
            p.fillRect(QtCore.QRectF(a, 3, max(b - a, 1), h - 6), t.color("marks", MK.RULER_ALPHA))
            for side, x, there in (("in", a, i), ("out", b, o)):  # the marks, as on the timeline's ruler
                if there is not None:
                    MK.flag(p, x, 1, h - 2, side, MK.colour(t, side))
                    self.flags.append((side, MK.flag_rect(x, 1, h - 2, side)))
        self.marker_hits = []
        f = st.frame_flicks()
        for row in self.owner.marker_rows:
            x = self.x_of(row["at"] // f, st)
            if row["kind"] == "sequence":
                r = MR.flag(p, x, 0, max(6, round(h * 0.45)), MR.colour(row["colour"]))
            else:
                r = MR.dot(p, x, h - 3.5, 2.5, MR.colour(row["colour"]))
            self.marker_hits.append((r, row))
        x = self.x_of(st.frame, st)
        p.setPen(QtCore.Qt.PenStyle.NoPen)
        p.setBrush(t.color("playhead"))
        p.drawRect(QtCore.QRectF(x - 1, 1, 2, h - 2))

    def event(self, e):
        if e.type() == QtCore.QEvent.Type.ToolTip:  # a mark's flag: its timecode
            side = MK.at(getattr(self, "flags", []), e.pos())
            if side is not None:
                QtWidgets.QToolTip.showText(e.globalPos(), self.mark_text(side), self)
                return True
            row = self.marker_at(e.pos())
            if row is not None:
                st = self.owner.state_()
                QtWidgets.QToolTip.showText(e.globalPos(), MR.tip(row, st.timecode(row["at"] // st.frame_flicks())), self)
                return True
        return super().event(e)

    def marker_at(self, pos):
        return next((row for r, row in reversed(getattr(self, "marker_hits", [])) if r.contains(QtCore.QPointF(pos))), None)

    def mouseDoubleClickEvent(self, e):
        row = self.marker_at(e.position())
        if row is not None:
            MR.edit(self.owner.ctx.engine, self, row)

    def contextMenuEvent(self, e):
        row = self.marker_at(e.pos())
        o = self.owner
        if row is None:
            m = M.Menu(o.ctx, "monitor.bar", TX.tr("Position bar"), help="panel/monitor", parent=self)
            o.marks_entries(m)
            m.sep()
            m.command("marker.add")
            m.command("marker.next")
            m.command("marker.previous")
            m.exec(e.globalPos())
            return
        m = M.Menu(o.ctx, "monitor.marker", row.get("name") or (TX.tr("Sequence marker") if row["kind"] == "sequence" else TX.tr("Clip marker")),
                   help="panel/markers", thing=row, parent=self)
        MR.marker_menu(m, o.ctx.engine, self, row, go=lambda: o.ctx.engine.seek_frame(row["at"] // o.state_().frame_flicks()))
        m.sep()
        m.command("marker.next")
        m.command("marker.previous")
        m.exec(e.globalPos())

    def mark_text(self, side):
        """A mark's timecode, as its flag's tip says it: the out as the last frame in."""
        st = self.owner.state_()
        i, o = st.marks()
        return f"IN {st.timecode(i)}" if side == "in" else f"OUT {st.timecode(o - 1)}"

    def _seek(self, x):
        st = self.owner.state_()
        if not st.end:
            return
        frame = round((x - 6) / max(self.width() - 12, 1) * st.end)
        frame = max(0, min(st.end - 1, frame))
        try:
            self.owner.ctx.engine.seek_frame(frame)
        except Exception as e:  # noqa: BLE001
            self.owner.ctx.say(str(e))

    def mousePressEvent(self, e):
        if e.button() != QtCore.Qt.MouseButton.LeftButton:
            return
        self._seek(e.position().x())

    def mouseMoveEvent(self, e):
        if e.buttons() & QtCore.Qt.MouseButton.LeftButton:
            self._seek(e.position().x())


class TimecodeField(QtWidgets.QLineEdit):
    """The readout's timecode, opened to type in: Enter goes there, Esc or clicking
    away leaves it."""

    def __init__(self, readout):
        super().__init__(readout)
        self.readout = readout
        self.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
        self.returnPressed.connect(self.go)
        self.hide()

    def open(self, text=""):
        o = self.readout.owner
        st = o.state_()
        self.setFont(o.ctx.font("mono"))
        w = self.fontMetrics().horizontalAdvance("-00:00:00:00") + 24
        r = self.readout.rect()
        self.setGeometry((r.width() - w) // 2, 1, w, r.height() - 2)
        if text:
            self.setText(text)
            self.deselect()
        else:
            self.setText(st.timecode(st.frame))
            self.selectAll()
        self.show()
        self.setFocus()
        self.readout.update()

    def go(self):
        text = self.text()
        self.close_field()
        o = self.readout.owner
        try:
            o.ctx.run("editbrain.go_to_timecode", to=text, monitor=o.role)
        except Exception as e:  # noqa: BLE001  (said, the field closed)
            o.ctx.say(str(e))

    def close_field(self):
        if self.isVisible():
            self.hide()
            self.readout.update()

    def keyPressEvent(self, e):
        if e.key() == QtCore.Qt.Key.Key_Escape:
            self.close_field()
            return
        if e.key() == QtCore.Qt.Key.Key_Enter:  # the number pad's Enter, as Return
            self.go()
            return
        super().keyPressEvent(e)

    def focusOutEvent(self, e):
        super().focusOutEvent(e)
        self.close_field()


class Readout(QtWidgets.QWidget):
    """Timecode under the bar: the in, the frame on screen, the out and the marked
    duration (as Avid: the out shown as the last frame in). Click the frame's timecode
    to type one to go to."""

    def __init__(self, owner):
        super().__init__()
        self.owner = owner
        self.setFixedHeight(owner.ctx.theme.size("readout_height"))
        self.setAttribute(QtCore.Qt.WidgetAttribute.WA_OpaquePaintEvent)
        self.field = TimecodeField(self)
        self.setCursor(QtCore.Qt.CursorShape.IBeamCursor)
        self.setToolTip(TX.tr("Click to type a timecode to go to (+ or - to go that far)"))

    def mousePressEvent(self, e):
        if e.button() == QtCore.Qt.MouseButton.LeftButton and self.owner.state_().end:
            self.field.open()

    def needs(self):
        """Its widest: the in, the frame and the duration with the out, spaced."""
        fm = QtGui.QFontMetrics(self.owner.ctx.theme.font("mono"))
        tc = "00:00:00:00"
        return fm.horizontalAdvance(f"IN  {tc}") + fm.horizontalAdvance(tc) + fm.horizontalAdvance(f"DUR {tc}   OUT {tc}") + 16 + 48

    def paintEvent(self, e):
        st, t = self.owner.state_(), self.owner.ctx.theme
        p = QtGui.QPainter(self)
        p.fillRect(self.rect(), t.color("bar"))
        p.setFont(t.font("mono"))
        if not st.end:
            return
        i, o = st.marks()
        r = self.rect().adjusted(8, 0, -8, 0)
        A = QtCore.Qt.AlignmentFlag
        dim, bright, blue = t.color("text_dim"), t.color("text_bright"), t.color("marks_text")
        p.setPen(blue if i is not None else dim)
        p.drawText(r, A.AlignLeft | A.AlignVCenter, f"IN  {st.timecode(i) if i is not None else '--:--:--:--'}")
        if not self.field.isVisible():
            p.setPen(bright)
            p.drawText(r, A.AlignHCenter | A.AlignVCenter, st.timecode(st.frame))
        right = f"OUT {st.timecode(o - 1) if o is not None else '--:--:--:--'}"
        if i is not None or o is not None:
            right = f"DUR {st.duration((o if o is not None else st.end) - (i if i is not None else 0))}   " + right
        p.setPen(blue if o is not None else dim)
        p.drawText(r, A.AlignRight | A.AlignVCenter, right)


TONE_MAPPED = TX.tr_later("Tone mapped")


class ProxyRow(QtWidgets.QWidget):
    """Beside the readout: what the picture comes from now ("Playing Auto ▸ 1/4",
    "Showing Org", "1/8 not made" in the warning color) and, on the record monitor,
    the playback picture's buttons: Org, Auto, Prx, 1/2, 1/4, 1/8, the one in use lit.
    A click sets it at once, as Play ▸ Proxies does (one setting for both monitors).
    Painted, and repainted only as what it shows changes. It never holds a monitor
    wide: short of room the tag goes first, then the buttons (Play ▸ Proxies has them)."""

    BUTTONS = [("originals", TX.tr_later("Org")), ("auto", TX.tr_later("Auto")), ("proxies", TX.tr_later("Prx")), ("half", "1/2"), ("quarter", "1/4"), ("eighth", "1/8")]
    ACTION = {mode: name for name, mode, _ in PX.MODES}
    GAP, PAD = 2, 6

    def __init__(self, owner):
        super().__init__()
        self.owner = owner
        # The proxy choice is in the record monitor's header now (docs/design-guide.md): this
        # row says what the picture comes from. (True draws the buttons here as before.)
        self.buttons = False
        self.setFixedHeight(owner.ctx.theme.size("readout_height"))
        self.setAttribute(QtCore.Qt.WidgetAttribute.WA_OpaquePaintEvent)
        self.mode, self.tag, self.warn = None, "", False
        self.boxes = []  # (rect, mode) of the buttons, as last laid out
        self.setMouseTracking(True)
        self.setSizePolicy(QtWidgets.QSizePolicy.Policy.Preferred, QtWidgets.QSizePolicy.Policy.Fixed)

    def buttons_width(self):
        fm = self.fontMetrics()
        return sum(fm.horizontalAdvance(label) + 2 * self.PAD + self.GAP for _, label in self.labels()) + 12 if self.buttons else 0

    @classmethod
    def labels(cls):
        """The buttons as shown: (mode, its label in the language)."""
        return [(mode, TX.tr(label) if mode in ("originals", "auto", "proxies") else label) for mode, label in cls.BUTTONS]

    def sizeHint(self):
        """Room for the longest tag it may show and the buttons."""
        return QtCore.QSize(self.fontMetrics().horizontalAdvance(TX.tr(TONE_MAPPED) + " · " + TX.tr("Playing Auto ▸ {what}", what="1/2 + 1/8")) + 12 + self.buttons_width(), self.height())

    def minimumSizeHint(self):
        return QtCore.QSize(0, self.height())

    def follow(self, status, active, moving):
        """From a status: the mode (both monitors), and, while this monitor is the active
        one (the status is about it), what its layers show."""
        mode = PX.mode_of(status)
        tag, warn = self.tag, self.warn
        if active and status.session_open:
            tag, warn = tag_of(status, mode, moving)
            # An HDR sequence on an ordinary screen: said first, what it comes from after.
            if status.color.startswith("rec2100") and self.owner.role == "record":
                tag = TX.tr(TONE_MAPPED) + (" · " + tag if tag else "")
        elif not status.session_open and active:
            tag, warn = "", False
        hd = getattr(self.owner, "hdr", None)
        if hd is not None:  # the header's proxy choice and gang lit as things are
            try:
                if hd.get("proxy") is not None:
                    hd["proxy"].set_value(mode)
                hd["gang"].blockSignals(True)
                hd["gang"].setChecked(bool(B.STATES.ganged))
                hd["gang"].blockSignals(False)
            except RuntimeError:
                self.owner.hdr = None
        if (mode, tag, warn) != (self.mode, self.tag, self.warn):
            self.mode, self.tag, self.warn = mode, tag, warn
            tip = PX.SAID.get(mode, mode).capitalize() + (": " + tag if tag else "")
            if tag.startswith(TX.tr(TONE_MAPPED)):
                tip += ". " + TX.tr("The sequence is HDR: this screen shows it tone mapped to Rec. 709; the scopes and HDR renders have its real values")
            self.setToolTip(tip)
            self.update()

    def paintEvent(self, e):
        t = self.owner.ctx.theme
        p = QtGui.QPainter(self)
        p.fillRect(self.rect(), t.color("bar"))
        fm = self.fontMetrics()
        A = QtCore.Qt.AlignmentFlag
        x = self.width() - 4
        self.boxes = []
        if self.buttons and self.buttons_width() <= self.width():
            p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
            for mode, label in reversed(self.labels()):
                w = fm.horizontalAdvance(label) + 2 * self.PAD
                r = QtCore.QRectF(x - w, 1, w, self.height() - 2)
                on = mode == self.mode
                p.setPen(QtCore.Qt.PenStyle.NoPen if on else QtGui.QPen(t.color("button_edge"), 1))
                p.setBrush(t.color("record_monitor") if on else t.color("button"))
                p.drawRoundedRect(r.adjusted(0.5, 0.5, -0.5, -0.5), 3, 3)
                p.setPen(t.color("window") if on else t.color("text"))
                p.drawText(r, A.AlignCenter, label)
                self.boxes.append((r, mode))
                x -= w + self.GAP
            x -= 8
        if fm.horizontalAdvance(self.tag) <= x:
            p.setPen(t.color("proxy_warning") if self.warn else t.color("text_dim"))
            p.drawText(QtCore.QRectF(0, 0, x, self.height()), A.AlignRight | A.AlignVCenter, self.tag)

    def at(self, pos):
        return next((m for r, m in self.boxes if r.contains(QtCore.QPointF(pos))), None)

    def mouseMoveEvent(self, e):
        m = self.at(e.position())
        self.setCursor(QtCore.Qt.CursorShape.PointingHandCursor if m else QtCore.Qt.CursorShape.ArrowCursor)
        if m:
            self.setToolTip(TX.tr({mode: title for _, mode, title in PX.MODES}[m]))

    def mousePressEvent(self, e):
        m = self.at(e.position()) if e.button() == QtCore.Qt.MouseButton.LeftButton else None
        if m is None:
            return super().mousePressEvent(e)
        self.owner.ctx.run(self.ACTION[m])
        self.mode = m  # lit at once; the next status confirms it
        self.update()


class Under(QtWidgets.QWidget):
    """The row under the bar: the readout, and the proxy row at its right with what room
    the readout's timecode leaves (the timecode first; neither holds the monitor wide)."""

    def __init__(self, readout, row):
        super().__init__()
        self.readout, self.row = readout, row
        readout.setParent(self)
        row.setParent(self)
        self.setFixedHeight(readout.height())
        self.setSizePolicy(QtWidgets.QSizePolicy.Policy.Ignored, QtWidgets.QSizePolicy.Policy.Fixed)

    def resizeEvent(self, e):
        w, h = self.width(), self.height()
        rw = max(0, min(self.row.sizeHint().width(), w - self.readout.needs()))
        self.readout.setGeometry(0, 0, w - rw, h)
        self.row.setGeometry(w - rw, 0, rw, h)


SHORT = {"half": "1/2", "quarter": "1/4", "eighth": "1/8"}


def short(kind):
    """A proxy kind as the buttons name it: "quarter-lb" is "1/4", "" (the original) "Org"."""
    if not kind:
        return "Org"  # not text
    k = kind.split("-")[0]
    return SHORT.get(k, k)


def tag_of(status, mode, moving):
    """What the monitor's picture comes from, for its tag, and whether it warns: a size
    picked whose proxy isn't made says "No Proxy", the original showing in its place."""
    if any(l.proxy_not_made for l in status.layers):
        return TX.tr("No Proxy"), True
    order = ["Org", "1/2", "1/4", "1/8"]  # not text
    kinds = {short(l.proxy) for l in status.layers if l.shown_frame >= 0}
    if not kinds:
        return "", False
    what = " + ".join(TX.tr("Org") if k == "Org" else k for k in sorted(kinds, key=lambda k: order.index(k) if k in order else len(order)))
    if mode == "auto":
        return (TX.tr("Playing Auto ▸ {what}", what=what) if moving else TX.tr("Showing Auto ▸ {what}", what=what)), False
    if mode == "proxies":
        return (TX.tr("Playing Prx ▸ {what}", what=what) if moving else TX.tr("Showing Prx ▸ {what}", what=what)), False
    return (TX.tr("Playing {what}", what=what) if moving else TX.tr("Showing {what}", what=what)), False


class Held(QtWidgets.QWidget):
    """A frame that holds, beside the live picture, while a clip is slipped or slid in
    trim mode (Avid's four frames: two change, two hold): a still, dimmed, with what it
    is said under it."""

    def __init__(self, owner):
        super().__init__()
        self.owner = owner
        self.image = None
        self.caption = ""
        self.setMinimumSize(80, 45)

    def set(self, image, caption):
        self.image, self.caption = image, caption
        self.update()

    def paintEvent(self, event):
        t = self.owner.ctx.theme
        p = QtGui.QPainter(self)
        p.fillRect(self.rect(), QtGui.QColor("black"))
        if self.image is not None and not self.image.isNull():
            fit = self.image.size().scaled(self.size(), QtCore.Qt.AspectRatioMode.KeepAspectRatio)
            r = QtCore.QRect(QtCore.QPoint((self.width() - fit.width()) // 2, (self.height() - fit.height()) // 2), fit)
            p.setRenderHint(QtGui.QPainter.RenderHint.SmoothPixmapTransform)
            p.setOpacity(0.5)
            p.drawImage(r, self.image)
            p.setOpacity(1.0)
        if self.caption:
            # Read at a glance from the keyboard: the heading size or more, full strength, on a band
            # of the picture's own black so it reads over any frame.
            f = QtGui.QFont(t.font("heading"))
            base = QtGui.QFontInfo(f).pixelSize()
            f.setPixelSize(int(max(base, min(2 * base, self.height() / 24))))  # bigger with the picture, to twice the heading
            pad = int(t.size("space_3"))
            band = QtGui.QFontMetrics(f).height() + pad
            p.fillRect(QtCore.QRect(0, self.height() - band, self.width(), band), QtGui.QColor(0, 0, 0, 170))
            p.setPen(t.color("text"))
            p.setFont(f)
            p.drawText(QtCore.QRect(pad, self.height() - band, self.width() - 2 * pad, band),
                       QtCore.Qt.AlignmentFlag.AlignLeft | QtCore.Qt.AlignmentFlag.AlignVCenter, self.caption)


class Body(QtWidgets.QWidget):
    """The picture and its bars. Hidden (another tab, another page, or on its way to a
    new place) it lets the engine go; shown, it takes it back. While a drag resizes it
    the picture is black, the engine let go: a window the engine presents into is slow
    to resize (the display holds up the interface each time), so it is given its new
    size once, on the drop."""

    def __init__(self, owner):
        super().__init__()
        self.owner = owner
        self.blanked = False
        self.picture = Picture()
        self.picture.said.connect(lambda text: self.owner.ctx.say(f"{self.owner.role} monitor: {text}"))
        keep = self.picture.sizePolicy()
        keep.setRetainSizeWhenHidden(True)
        self.picture.setSizePolicy(keep)
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(*[OUTLINE] * 4)  # room for the outline: its color says which monitor is active
        lay.setSpacing(0)
        # The picture, and a held frame to its left or right while a clip is slipped or
        # slid in trim mode (set_held): neither there otherwise.
        self.held = {"left": Held(owner), "right": Held(owner)}
        self.held_side = None
        row = QtWidgets.QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(OUTLINE)
        row.addWidget(self.held["left"], 1)
        row.addWidget(self.picture, 1)
        row.addWidget(self.held["right"], 1)
        for w in self.held.values():
            w.hide()
        lay.addLayout(row, 1)
        self.picture.setMinimumSize(160, 90)
        self.shown_active = None
        self.setAcceptDrops(True)  # a clip or sequence from a bin, dropped here, loads into it

    def dragEnterEvent(self, e):
        if e.mimeData().hasFormat(OBJECTS_MIME):
            e.acceptProposedAction()

    def dragMoveEvent(self, e):
        if e.mimeData().hasFormat(OBJECTS_MIME):
            e.acceptProposedAction()

    def dropEvent(self, e):
        md = e.mimeData()
        if not md.hasFormat(OBJECTS_MIME):
            return
        e.acceptProposedAction()
        if self.owner.role == "record" and md.hasFormat(TL.PRESET_MIME):
            # A Titler preset tile: cut in at the record playhead, not loaded.
            d = json.loads(bytes(md.data(TL.PRESET_MIME)).decode())
            lib = getattr(e.source(), "library", None)
            if lib is None:  # not from this window's tiles: the Titler's own library
                h = self.owner.ctx._shell.widgets.get("titler")
                lib = getattr(getattr(h, "instance", None), "library", None)
            if lib is not None:
                QtCore.QTimer.singleShot(0, lambda: lib.drop_on_record(d["preset"], d["clip"]))
                return
        self.owner.load_dropped([int(i) for i in json.loads(bytes(e.mimeData().data(OBJECTS_MIME)).decode())])

    def showEvent(self, event):
        super().showEvent(event)
        self.follow_active(B.STATES.active == self.owner.role)
        QtCore.QTimer.singleShot(0, self._attach)

    def _attach(self):
        ctx = self.owner.ctx
        if self.isVisible() and not self.blanked and getattr(self.picture, "_engine", None) is None and ctx.engine is not None:
            try:
                self.picture.attach(ctx.engine, self.owner.role)
            except Exception as e:  # noqa: BLE001  (an engine refusal is shown, not fatal)
                ctx.say(f"{self.owner.role} monitor: {e}")

    def hideEvent(self, event):
        self.picture.detach()
        super().hideEvent(event)

    def set_held(self, side, image=None, caption=""):
        """A held frame shown on `side` of the picture ("left" or "right"), or none
        (None). The picture takes its new size as it is, the engine still presenting
        into it: one resize holds the window 60 to 180 ms (letting the engine go and
        taking it back, as a drag's many resizes need, held it 230 each time)."""
        if side != self.held_side:
            self.held_at = time.monotonic()  # (the picture moved under a still pointer is not the pointer coming onto it)
            for k, w in self.held.items():
                w.setVisible(k == side)
            self.held_side = side
        if side is not None:
            self.held[side].set(image, caption)

    def blank(self, on):
        if on == self.blanked:
            return
        self.blanked = on
        if on:
            self.picture.detach(window_stays=True)
            self.picture.hide()
        else:
            self.picture.show()
            QtCore.QTimer.singleShot(0, self._attach)
        self.update()

    def paintEvent(self, event):
        # Where the picture is, black while it is not there.
        p = QtGui.QPainter(self)
        p.fillRect(self.picture.geometry(), QtGui.QColor("black"))
        # The outline: 2 px in the monitor's color with a soft ring outside while it is
        # active, else plain.
        t = self.owner.ctx.theme
        r = QtCore.QRectF(self.rect())
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        p.setBrush(QtCore.Qt.BrushStyle.NoBrush)
        # Showing the sequence's side of a trim, the source monitor is colored as the
        # record monitor: color says what it shows (docs/trim-spec.md, Both sides).
        role = "record" if TV.showing(self.owner.ctx._shell) else self.owner.role
        if TV.mode(self.owner.ctx._shell):
            # Trim mode: a band the whole width of the outline round both monitors, in
            # the trim color; the watched side's solid (Both sides; else the active
            # monitor's), the other's fainter.
            band = QtGui.QColor(t.color("trim"))
            sh = self.owner.ctx._shell
            if not (TV.lit(sh, self.owner.role) if TV.showing(sh) else self.shown_active):
                band.setAlpha(120)
            p.setPen(QtGui.QPen(band, OUTLINE))
            p.drawRoundedRect(r.adjusted(OUTLINE / 2, OUTLINE / 2, -OUTLINE / 2, -OUTLINE / 2), 4, 4)
            return
        if self.shown_active:
            c = t.color("source_monitor" if role == "source" else "record_monitor")
            ring = QtGui.QColor(c)
            ring.setAlpha(64)
            p.setPen(QtGui.QPen(ring, OUTLINE - 2))
            p.drawRoundedRect(r.adjusted((OUTLINE - 2) / 2, (OUTLINE - 2) / 2, -(OUTLINE - 2) / 2, -(OUTLINE - 2) / 2), 5, 5)
        else:
            c = t.color("monitor_outline")
        p.setPen(QtGui.QPen(c, 2))
        p.drawRoundedRect(r.adjusted(OUTLINE - 1, OUTLINE - 1, -(OUTLINE - 1), -(OUTLINE - 1)), 4, 4)

    def follow_active(self, active):
        """Show whether this monitor is the active one (its outline alone is painted)."""
        if active == self.shown_active:
            return
        self.shown_active = active
        w, h, m = self.width(), self.height(), OUTLINE
        self.update(QtGui.QRegion(self.rect()) - QtGui.QRegion(m, m, w - 2 * m, h - 2 * m))


class PictureMouse(QtCore.QObject):
    """The mouse on the picture: a title being edited on this monitor takes it, then the
    Inspector's item's Transform (transforming.Showing); right-click opens the Guides
    menu."""

    def __init__(self, owner):
        super().__init__()
        self.owner = owner

    def eventFilter(self, obj, e):
        Ty = QtCore.QEvent.Type
        t = e.type()
        if t == Ty.ContextMenu:
            self.owner.picture_menu(obj).exec(e.globalPos())
            return True
        ps = getattr(self.owner.ctx._shell, "paint_show", None)
        if ps is not None and ps.role == self.owner.role:
            # The paint tools: the mouse (and a pen), and their keys.
            K = QtCore.Qt.Key
            if t in (Ty.ShortcutOverride, Ty.KeyPress) and e.key() in (K.Key_Escape, K.Key_BracketLeft, K.Key_BracketRight, K.Key_BraceLeft, K.Key_BraceRight):
                e.accept()
                if t == Ty.ShortcutOverride:
                    return ps.key(e) if e.key() == K.Key_Escape else True
                return True if e.key() == K.Key_Escape else ps.key(e)
            if t in (Ty.TabletPress, Ty.TabletMove, Ty.TabletRelease):
                return ps.mouse(obj, e, e.pressure())
            if t in (Ty.MouseButtonPress, Ty.MouseButtonRelease, Ty.MouseButtonDblClick, Ty.MouseMove):
                return ps.mouse(obj, e)
        kp = getattr(self.owner.ctx._shell, "key_pick", None)
        if kp is not None and kp.role == self.owner.role:
            # The Keyer's eyedropper: it takes the mouse, and Esc.
            if t in (Ty.ShortcutOverride, Ty.KeyPress) and e.key() == QtCore.Qt.Key.Key_Escape:
                # Stopped as the shortcut is looked for: taking it then, the key press
                # itself isn't delivered (nor Esc's other uses: the mask tools stay).
                e.accept()
                kp.key(e)
                return True
            if t in (Ty.MouseButtonPress, Ty.MouseButtonRelease, Ty.MouseButtonDblClick, Ty.MouseMove):
                return kp.mouse(obj, e)
        ms = getattr(self.owner.ctx._shell, "mask_show", None)
        if ms is not None and ms.role == self.owner.role and t in (Ty.ShortcutOverride, Ty.KeyPress):
            # The mask's keys (Delete, Enter, Esc) before the window's shortcuts.
            K = QtCore.Qt.Key
            if e.key() in (K.Key_Delete, K.Key_Backspace, K.Key_Escape, K.Key_Return, K.Key_Enter):
                if t == Ty.ShortcutOverride:
                    e.accept()
                    return True
                return ms.key(e)
        if t == Ty.Enter and time.monotonic() - getattr(self.owner.body, "held_at", 0.0) > 0.5:
            TV.picture_enter(self.owner.ctx._shell, self.owner.role)  # a roll's watched side
        if t in (Ty.MouseButtonPress, Ty.MouseButtonRelease, Ty.MouseButtonDblClick, Ty.MouseMove):
            sh = self.owner.ctx._shell
            if TV.showing(sh) and e.button() == QtCore.Qt.MouseButton.LeftButton and t in (Ty.MouseButtonPress, Ty.MouseButtonDblClick):
                # Both sides: the source picture takes the end before, the record's the
                # start after (Ctrl: the watched point only); a double-click, a roll.
                ctrl = bool(e.modifiers() & QtCore.Qt.KeyboardModifier.ControlModifier)
                if TV.picture_click(sh, self.owner.role, ctrl=ctrl, double=t == Ty.MouseButtonDblClick):
                    return True
            if self.owner.role == "source" and MC.state(sh) is not None:  # the grid: a click picks a tile
                return MC.click(sh, obj, e) if t == Ty.MouseButtonPress else True
            if TR.mouse(sh, self.owner.role, obj, e):  # points tracked on this picture (the Tracking panel)
                return True
            if TM.mouse(sh, self.owner.role, obj, e):  # a Titler title edited on this picture
                return True
            ed = getattr(self.owner.ctx._shell, "title_edit", None)
            if (ed is None or ed.role != self.owner.role) and self.owner.role == "source":
                return self.wave(obj, e) or self.drag(obj, e)
            if ed is not None and ed.role == self.owner.role:
                try:
                    return ed.mouse(obj, e)
                except Exception as ex:  # noqa: BLE001  (refused: said, the drag let go)
                    self.owner.ctx.say(f"title: {ex}")
                    ed.drag = None
                    ed.finish(keep=False)
                    return True
            if self.owner.role == "record":  # the Captions panel's chosen cue, dragged to a new place
                from editbrain_shell import captions_ui as CU
                try:
                    if CU.mouse(self.owner.ctx._shell, obj, e):
                        return True
                except Exception as ex:  # noqa: BLE001  (refused: said, the drag let go)
                    self.owner.ctx.say(f"captions: {ex}")
                    CU._drag.clear()
            if ms is not None and ms.role == self.owner.role:  # the Inspector's chosen mask
                try:
                    if t == Ty.MouseButtonPress:
                        obj.setFocus()
                    if ms.mouse(obj, e):
                        return True
                except Exception as ex:  # noqa: BLE001  (refused: said, the drag let go)
                    self.owner.ctx.say(f"mask: {ex}")
                    ms.drag = None
                    if ms.drawing is None:
                        try:
                            self.owner.ctx.engine.cancel_mask_edit()
                        except Exception:  # noqa: BLE001
                            pass
                    return True
            tf = getattr(self.owner.ctx._shell, "transform_show", None)
            if tf is not None and tf.role == self.owner.role:
                try:
                    return tf.mouse(obj, e)
                except Exception as ex:  # noqa: BLE001  (refused: said, the drag let go)
                    self.owner.ctx.say(f"transform: {ex}")
                    tf.drag = None
                    tf.finish(keep=False)
                    return True
        return False


    pressed = None

    def wave(self, obj, e):
        """The source's waveform pressed: dragged, it slides under the playhead at its
        middle as tape does under a head (left: on through the clip), heard as it goes; a
        click alone brings that moment to the playhead. True when the waveform took it."""
        from editbrain_shell import waves as WV
        Ty, left = QtCore.QEvent.Type, QtCore.Qt.MouseButton.LeftButton
        o, t, g = self.owner, e.type(), getattr(self, "wave_grab", None)
        if t == Ty.MouseButtonPress and e.button() == left:
            self.wave_grab = None
            st = o.state_()
            if not st.end or st.sequence:
                return False
            try:
                m = next(m for m in o.ctx.engine.status().monitors if m.monitor == 2)
            except Exception:  # noqa: BLE001  (no engine: the picture's own press)
                return False
            w = {"on": False, "seconds": 8.0, "height": 0.3, **(json.loads(m.waveform_json) if m.waveform_json else {})}
            r = WV.band((obj.width(), obj.height()), (m.canvas_width, m.canvas_height), w["height"]) if w["on"] else None
            if r is None or not QtCore.QRectF(*r).contains(e.position()):
                return False
            obj.setFocus()
            if B.STATES.active != "source":  # the press is on its picture: its playhead is what moves
                self.wave_go(o.ctx.engine.set_monitor, "source")
            self.wave_grab = {"x": e.position().x(), "frame": st.frame, "middle": r[0] + r[2] / 2, "width": r[2], "seconds": w["seconds"], "moved": False, "at": st.frame}
            return True
        if g is None:
            return False
        st = o.state_()
        if t == Ty.MouseMove and e.buttons() & left:
            dx = e.position().x() - g["x"]
            if g["moved"] or abs(dx) >= QtWidgets.QApplication.startDragDistance():
                g["moved"] = True
                frame = WV.frame_at(g["frame"], -dx, g["width"], g["seconds"], st.rate, st.end)
                if frame != g["at"]:
                    g["at"] = frame
                    self.wave_go(o.ctx.engine.scrub_to, frame)
        elif t == Ty.MouseButtonRelease:
            self.wave_grab = None
            if not g["moved"]:
                self.wave_go(o.ctx.engine.seek_frame, WV.frame_at(g["frame"], g["x"] - g["middle"], g["width"], g["seconds"], st.rate, st.end))
        return True

    def wave_go(self, go, frame):
        try:
            go(frame)
        except Exception as ex:  # noqa: BLE001  (refused: said)
            self.owner.ctx.say(str(ex))

    def drag(self, obj, e):
        """The source's picture pressed and moved far enough: a drag of its clip."""
        Ty = QtCore.QEvent.Type
        if e.type() == Ty.MouseButtonPress and e.button() == QtCore.Qt.MouseButton.LeftButton:
            self.pressed = e.position().toPoint()
        elif e.type() == Ty.MouseButtonRelease:
            self.pressed = None
        elif e.type() == Ty.MouseMove and self.pressed is not None and e.buttons() & QtCore.Qt.MouseButton.LeftButton:
            if (e.position().toPoint() - self.pressed).manhattanLength() >= QtWidgets.QApplication.startDragDistance():
                self.pressed = None
                st = self.owner.ctx.monitors["source"]
                clip = st.target if not st.sequence else 0
                if clip:
                    self.start_drag(obj, clip)
                return True
        return False

    def start_drag(self, obj, clip):
        md = QtCore.QMimeData()
        md.setData(SOURCE_MIME, str(clip).encode())
        d = QtGui.QDrag(obj)
        d.setMimeData(md)
        name = ""
        try:
            name = self.owner.ctx.engine.objects(ids=[clip])[0].get("props", {}).get("name", "")
        except Exception:  # noqa: BLE001
            pass
        label = QtWidgets.QLabel(f"  {name or 'the source clip'}  ")
        t = self.owner.ctx.theme  # a drag's label: the selected fill, an outline in the source monitor's color
        label.setStyleSheet(f"background: {t.color('selected').name()}; color: {t.color('text_bright').name()}; border: 1px solid {t.color('source_monitor').name()};")
        label.adjustSize()
        d.setPixmap(label.grab())
        d.exec(QtCore.Qt.DropAction.CopyAction)


@registry.panel("monitor", "Monitor")
class Monitor(registry.Panel):
    """A source or record monitor (args: {"monitor": "source" | "record"})."""

    keys = {"escape": "title.done"}

    def marks_entries(self, m):
        m.command("editbrain.mark_in")
        m.command("editbrain.mark_out")
        m.command("editbrain.clear_marks", TX.tr("Clear both marks"))
        m.command("editbrain.go_to_in", TX.tr("Go to the in"))
        m.command("editbrain.go_to_out", TX.tr("Go to the out"))
        m.command("editbrain.type_timecode", TX.tr("Go to a timecode…"), monitor=self.role)

    def picture_menu(self, parent):
        """The picture's right-click menu: playing and marking, this monitor's edits, the
        guides; while a title is typed on it, Done and the title's commands first."""
        from editbrain_shell import titles as TI
        from editbrain_shell import actions as A
        sh = self.ctx._shell
        st = self.state_()
        source = self.role == "source"
        try:
            name = self.ctx.engine.object(st.sequence or st.target)["props"].get("editbrain.name", "") if st.sequence or st.target else ""
        except Exception:  # noqa: BLE001  (gone: no name)
            name = ""
        m = M.Menu(self.ctx, "monitor.picture", (TX.tr("Source") if source else TX.tr("Record")) + (f" · {name}" if name else ""),
                   help="panel/monitor", thing={"monitor": self.role}, parent=parent)
        ed = getattr(sh, "title_edit", None)
        if ed is not None and ed.role == self.role:
            m.command("title.done", TX.tr("Done"))
            m.sep()
        m.command("editbrain.play_stop")
        self.marks_entries(m)
        m.sep()
        if source:
            m.command("editbrain.splice_in")
            m.command("editbrain.overwrite")
            m.command("bin.subclip", TX.tr("Subclip from the marks"))
            m.command("editbrain.reverse_match_frame")
            m.command("editbrain.find_bin")
            group = MC.source_group(sh)
            if group is not None:  # a multicam group: every angle at once, and the angle it shows and cuts in
                m.command("multicam.source_grid", TX.tr("Show every angle at once"), checked=bool((MC.state(sh) or {}).get("source")))
                am = m.sub(TX.tr("Angle"), help="task/multicam")
                for n, angle in enumerate(group[1]):
                    am.command("multicam.source_angle", f"{n + 1} · {angle}", checked=angle == group[2], angle=angle)
                am.sep()
                am.command("multicam.source_previous")
                am.command("multicam.source_next")
        else:
            m.command("editbrain.match_frame")
            m.command("editbrain.find_bin")
            m.command("multicam.grid", TX.tr("Multicam grid"), checked=MC.state(sh) is not None)
        m.command("marker.add")
        m.command("marker.add_note", TX.tr("Add a note marker"))
        if not source:
            m.command("title.new")
        m.sep()
        m.command("frames.export_frame", monitor=self.role)
        m.command("frames.export_marked", monitor=self.role)
        m.sep()
        TI.guides_menu(A.Context(sh, self.ctx._host.panel), self.role, m)
        PX.menu(A.Context(sh, self.ctx._host.panel), m)
        if source:
            from editbrain_shell import waves as WV
            w = m.sub(TX.tr("Waveform"))
            w.command("monitor.toggle_waveform", TX.tr("Show the waveform"), checked=WV.waveform_of(A.Context(sh, self.ctx._host.panel))["on"])
            w.command("monitor.waveform_closer", TX.tr("Closer"))
            w.command("monitor.waveform_wider", TX.tr("Wider"))
            w.sep()
            w.command("audio.wave_taller", TX.tr("Taller"))
            w.command("audio.wave_shorter", TX.tr("Shorter"))
            w.command("audio.wave_actual", TX.tr("As loud as it is"))
        if not source:
            m.command("sequence.matte", TX.tr("Delivery matte (2.39)"))
            ms = getattr(sh, "mask_show", None)
            if ms is not None:
                v = m.sub(TX.tr("Matte view"))
                for k, t in MS.VIEWS:
                    v.command(f"mask.view_{k}", t, checked=ms.view == k)
                m.command("mask.close")
                m.command("mask.done")
            if getattr(sh, "paint_show", None) is not None:  # painting: the brush, and the tools put away
                m.command("paint.bigger")
                m.command("paint.smaller")
                m.command("paint.done")
        trim = m.sub(TX.tr("Trim shows"))
        now = TV.shows(sh)
        for k, label in TV.CHOICES:
            trim.command(f"trim.shows_{k}", TX.tr(label), checked=now == k)
        trim.command("trim.dual", TX.tr("Play both pictures"), checked=TV.dual(sh))
        trim.command("trim.watch_other", TX.tr("Watch the other side"))
        m.command("editbrain.gang", TX.tr("Gang the monitors"), checked=B.STATES.ganged)
        m.command("shell.screening")
        m.command("shell.expand_panel", TX.tr("Expand to fill the window"), panel=self.ctx._host.panel["id"])
        return m

    def header(self):
        """The monitor's header (docs/design-guide.md, rule 3): guides, the waveform (the
        source), gang and full-screen; on the record monitor the proxy choice, the one in
        use lit (one setting for both monitors, as Play ▸ Proxies)."""
        ctx = self.ctx
        w = QtWidgets.QWidget()
        h = QtWidgets.QHBoxLayout(w)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(int(ctx.theme.size("space_1")))
        hd = self.hdr = {}
        if self.role == "source":
            # First, and only while a multicam group is loaded here: every angle at once.
            hd["angles"] = C.IconButton(ctx, "multicam.source_grid", checkable=True, on_click=lambda _on: (self.ctx.run("multicam.source_grid"), self.follow_group(again=True)))
            hd["angles"].setVisible(False)
            h.addWidget(hd["angles"])
            # And which angle its picture is, and which its sound: two lists.
            hd["picture_of"] = C.Button(ctx, TX.tr("Picture"), on_click=lambda: self.angle_menu("picture"), menu=True)
            hd["picture_of"].setToolTip(TX.tr("The angle the group shows here and an edit cuts in"))
            hd["sound_of"] = C.Button(ctx, TX.tr("Sound"), on_click=lambda: self.angle_menu("sound"), menu=True)
            hd["sound_of"].setToolTip(TX.tr("The angle the group's sound comes from, here and in an edit: the picture's, or another"))
            for k in ("picture_of", "sound_of"):
                hd[k].setVisible(False)
                h.addWidget(hd[k])
            self.group_seen = None
            self.follow_group()
        if self.role == "record":
            hd["proxy"] = C.Segmented(ctx, ProxyRow.labels(), self.proxy_row.mode,
                                      on_change=lambda mode: self.ctx.run(ProxyRow.ACTION[mode]))
            hd["proxy"].setToolTip(TX.tr("The playback picture: originals, Auto, proxies where made, or always half, a quarter, an eighth the size"))
            h.addWidget(hd["proxy"])
            h.addSpacing(int(ctx.theme.size("space_3")))
        if self.role == "record":
            # The mask tools, while the Inspector's chosen mask is shown (masking.py).
            mg = hd["mask"] = QtWidgets.QWidget()
            ml = QtWidgets.QHBoxLayout(mg)
            ml.setContentsMargins(0, 0, 0, 0)
            ml.setSpacing(int(ctx.theme.size("space_1")))
            hd["mask_tools"] = C.Segmented(ctx, [(k, TX.tr(t), f"mask.tool_{k}") for k, t in MS.TOOLS], "select", on_change=lambda k: self.ctx.run(f"mask.tool_{k}"))
            ml.addWidget(hd["mask_tools"])
            ml.addSpacing(int(ctx.theme.size("space_2")))
            hd["mask_key"] = C.Toggle(ctx, TX.tr("Auto-key"), on_change=lambda on: self.ctx.run("mask.auto_key", on=on))
            hd["mask_key"].setToolTip(TX.tr("A change keys the mask at the playhead; off, a change to a keyed setting moves its whole curve"))
            hd["mask_onion"] = C.Toggle(ctx, TX.tr("Onion"), on_change=lambda on: self.ctx.run("mask.onion", on=on))
            hd["mask_onion"].setToolTip(TX.tr("The mask's outline at its keyframes either side, dimmed: orange before, green after"))
            for x in (hd["mask_key"], hd["mask_onion"]):
                ml.addWidget(x)
            ml.addSpacing(int(ctx.theme.size("space_2")))
            # Auto's: the range, Propagate (or Stop while it goes), how long, what it has.
            ag = hd["auto"] = QtWidgets.QWidget()
            al = QtWidgets.QHBoxLayout(ag)
            al.setContentsMargins(0, 0, 0, 0)
            al.setSpacing(int(ctx.theme.size("space_1")))
            hd["auto_range"] = C.Segmented(ctx, MS.RANGES, "item", on_change=lambda k: self.ctx.run(f"mask.range_{k}"))
            hd["auto_range"].setToolTip(TX.tr("What Propagate covers: the marks, the item, or the whole shot"))
            hd["auto_go"] = C.Button(ctx, TX.tr("Propagate"), kind="primary", command="mask.propagate", key=False)
            hd["auto_go"].setToolTip(TX.tr("Follow the object through the range, in the background: from the newest clicked frame, both ways as far as the clicks either side"))
            hd["auto_stop"] = C.Button(ctx, TX.tr("Stop"), command="mask.stop_propagating", key=False)
            hd["auto_note"] = C.dim(QtWidgets.QLabel())
            for x in (hd["auto_range"], hd["auto_go"], hd["auto_stop"], hd["auto_note"]):
                al.addWidget(x)
            ag.setVisible(False)
            ml.addWidget(ag)
            ml.addSpacing(int(ctx.theme.size("space_2")))
            hd["mask_view"] = C.Segmented(ctx, MS.VIEWS, "composite", on_change=lambda k: self.ctx.run(f"mask.view_{k}"))
            hd["mask_view"].setToolTip(TX.tr("The picture, its matte in black and white, or its matte over it (what it takes away red): on the monitor only"))
            ml.addWidget(hd["mask_view"])
            mg.setVisible(False)
            h.addWidget(mg)
            h.addSpacing(int(ctx.theme.size("space_3")))
            # The paint tools, while painting (painting.py).
            from editbrain_shell import painting as PT
            pg = hd["paint"] = QtWidgets.QWidget()
            pl = QtWidgets.QHBoxLayout(pg)
            pl.setContentsMargins(0, 0, 0, 0)
            pl.setSpacing(int(ctx.theme.size("space_1")))
            hd["paint_tools"] = C.Segmented(ctx, PT.TOOLS, "clone", on_change=lambda k: self.ctx.run(f"paint.tool_{k}"))
            hd["paint_tools"].setToolTip(TX.tr("Drag on the picture to paint; Shift (or Hold) for the whole item; Alt-click sets Clone's source"))
            pl.addWidget(hd["paint_tools"])
            hd["paint_hold"] = C.Toggle(ctx, TX.tr("Hold"), on_change=lambda on: self.ctx.run("paint.hold", on=on))
            hd["paint_hold"].setToolTip(TX.tr("Strokes last the whole item, not only the frame they are painted on"))
            pl.addWidget(hd["paint_hold"])
            hd["paint_note"] = C.dim(QtWidgets.QLabel())
            pl.addWidget(hd["paint_note"])
            hd["paint_extend"] = C.Button(ctx, TX.tr("Extend to here"), command="paint.extend_here", key=False)
            hd["paint_extend"].setToolTip(TX.tr("The chosen stroke made to reach this frame, either way"))
            pl.addWidget(hd["paint_extend"])
            pg.setVisible(False)
            h.addWidget(pg)
            h.addSpacing(int(ctx.theme.size("space_3")))
        # Trim shows, while edit points are chosen in the timeline (docs/trim-spec.md).
        hd["trim"] = C.Segmented(ctx, [(k, TX.tr(label), f"trim.shows_{k}") for k, label in TV.CHOICES], TV.shows(ctx._shell),
                                 on_change=lambda k: self.ctx.run(f"trim.shows_{k}"))
        hd["trim"].setToolTip(TX.tr("What the monitors show while edit points are chosen: both sides of the watched cut, the side being trimmed, or neither changed"))
        hd["trim"].setVisible(bool(getattr(ctx._shell, "trim_followed", None) and ctx._shell.trim_followed[0]))
        h.addWidget(hd["trim"])
        h.addSpacing(int(ctx.theme.size("space_3")))
        hd["guides"] = C.IconButton(ctx, "monitor.toggle_guides", on_click=lambda: self.ctx.run("monitor.toggle_guides", monitor=self.role))
        h.addWidget(hd["guides"])
        if self.role == "source":
            hd["wave"] = C.IconButton(ctx, "monitor.toggle_waveform", on_click=lambda: self.ctx.run("monitor.toggle_waveform"))
            h.addWidget(hd["wave"])
        # Find the clip's bin, for this monitor's clip (made the active one first).
        hd["find_bin"] = C.IconButton(ctx, "editbrain.find_bin", on_click=lambda: (self.ctx.engine.set_monitor(self.role), self.ctx.run("editbrain.find_bin")))
        h.addWidget(hd["find_bin"])
        hd["gang"] = C.IconButton(ctx, "editbrain.gang", checkable=True, on_click=lambda _on: self.ctx.run("editbrain.gang"))
        hd["gang"].setChecked(bool(B.STATES.ganged))
        hd["full"] = C.IconButton(ctx, "shell.screening", on_click=lambda: self.ctx.run("shell.screening"))
        # Trim mode: in and out from either monitor, lit while it is on (Avid's button).
        hd["trim_mode"] = C.IconButton(ctx, "trim.mode", checkable=True, on_click=lambda _on: (self.ctx.run("trim.mode"), hd["trim_mode"].setChecked(TV.mode(ctx._shell))))
        hd["trim_mode"].setChecked(TV.mode(ctx._shell))
        for x in (hd["trim_mode"], hd["gang"], hd["full"]):
            h.addWidget(x)
        return w

    def follow_trim(self, held):
        """The Trim shows control shown while edit points are chosen, with the choice."""
        tm = (self.hdr or {}).get("trim_mode")
        if tm is not None:
            tm.setChecked(held)
        tr = (self.hdr or {}).get("trim")
        if tr is None:
            return
        tr.setVisible(held)
        if held:
            tr.set_value(TV.shows(self.ctx._shell))

    def follow_paint(self):
        """The paint tools shown, as the record monitor's painting is (painting.Showing)."""
        hd = self.hdr or {}
        pg = hd.get("paint")
        if pg is None:
            return
        ps = getattr(self.ctx._shell, "paint_show", None)
        pg.setVisible(ps is not None)
        if ps is None:
            return
        hd["paint_tools"].set_value(ps.tool)
        hd["paint_hold"].blockSignals(True)
        hd["paint_hold"].setChecked(ps.hold)
        hd["paint_hold"].blockSignals(False)
        hd["paint_note"].setText(ps.note())

    def follow_mask(self):
        """The mask tools shown, as the record monitor's mask is (masking.Showing)."""
        hd = self.hdr or {}
        mg = hd.get("mask")
        if mg is None:
            return
        ms = getattr(self.ctx._shell, "mask_show", None)
        mg.setVisible(ms is not None)
        if ms is None:
            return
        hd["mask_tools"].set_value(ms.tool)
        ai = ms.ai_on()
        auto_b = hd["mask_tools"].buttons.get("auto")
        if auto_b is not None:
            auto_b.setEnabled(ai)
            auto_b.setToolTip(TX.tr("Auto mask: click the object for its matte, then Propagate") if ai else TX.tr(MS.AI_OFF))
        auto = ms.tool == "auto"
        hd["auto"].setVisible(auto)
        for key in ("mask_key", "mask_onion"):
            hd[key].setVisible(not auto)
        if auto:
            going = bool(ms.pass_id)
            hd["auto_range"].set_value(ms.range)
            hd["auto_go"].setVisible(not going)
            hd["auto_go"].setEnabled(ai and (ms.drawn or {}).get("kind") == "auto")
            hd["auto_stop"].setVisible(going)
            est = "" if going else ms.estimate()
            note = ms.note()
            hd["auto_note"].setText(f"{est} · {note}" if est and note else est or note)
        for key, on in (("mask_key", ms.auto_key), ("mask_onion", ms.onion)):
            hd[key].blockSignals(True)
            hd[key].setChecked(on)
            hd[key].blockSignals(False)
        hd["mask_view"].set_value(ms.view)

    def more_menu(self, at):
        """⋯: the picture's right-click menu."""
        self.picture_menu(self.body).exec(at)
        return True

    def build(self):
        self.hdr = None
        self.role = self.ctx.args.get("monitor", "record")
        self.body = Body(self)
        self.mouse = PictureMouse(self)
        self.body.picture.installEventFilter(self.mouse)
        self.bar = PositionBar(self)
        self.readout = Readout(self)
        self.proxy_row = ProxyRow(self)
        self.marker_rows, self.marker_target = [], None  # GetMarkers for what it shows, read again as the project changes
        if self.role == "source":  # the multicam grid's bar, shown while it is open
            self.multicam_bar = MC.Bar(self.ctx._shell)
            self.body.layout().insertWidget(0, self.multicam_bar)
        self.body.layout().addWidget(self.bar)
        self.body.layout().addWidget(Under(self.readout, self.proxy_row))
        QtCore.QTimer.singleShot(0, self.first_status)
        self.named = None  # what the tab names: shows() when it was read
        self.name_timer = QtCore.QTimer(singleShot=True, interval=300)  # a burst of changes read once
        self.name_timer.timeout.connect(self.name_tab)
        QtCore.QTimer.singleShot(0, self.name_tab)
        return self.body

    def state_(self):
        return self.ctx.monitors[self.role]

    def first_status(self):
        """The proxy row lit before any status comes (none does until something plays)."""
        try:
            self.proxy_row.follow(self.ctx.engine.status(), B.STATES.active == self.role, False)
        except Exception:  # noqa: BLE001  (no engine yet: the first status lights it)
            pass

    def load_dropped(self, ids):
        """The first clip or sequence of `ids` (dragged from a bin) into this monitor: the
        source takes either (a sequence to cut from, not the record monitor's own), the
        record a sequence. Said with a tip when it can't."""
        e = self.ctx.engine
        try:
            clips = {o["id"] for o in e.objects(ids=ids) if o["kind"] in ("editbrain.clip", "editbrain.multicam")}
            for i in ids:
                if i in clips:
                    if self.role != "source":
                        raise RuntimeError(TX.tr("a clip goes in the source monitor"))
                    e.set_monitor("source")
                    e.play_clip(i, start_at=max(int(e.marks(i)[0] or 0), 0))  # at its mark in, if it has one
                    return True
                try:
                    e.timeline(i, end=-1)  # a sequence, else not one
                except Exception:  # noqa: BLE001
                    continue
                if self.role == "source" and i == self.ctx.monitors["record"].sequence:
                    raise RuntimeError(TX.tr("it is in the record monitor: a sequence can't be cut into itself"))
                e.set_monitor(self.role)
                e.play_sequence(i)
                return True
            raise RuntimeError(TX.tr("drop a clip or a sequence here"))
        except Exception as ex:  # noqa: BLE001
            self.ctx.tip(str(ex), self.body)
            return False

    def type_timecode(self, text=""):
        """Open the readout's timecode to type in, `text` typed."""
        self.readout.field.open(text)

    def on_event(self, event):
        if event.HasField("status"):
            self.body.follow_active(B.STATES.active == self.role)
            self.proxy_row.follow(event.status, B.STATES.active == self.role, self.ctx._shell.monitor_states[self.role].moving)
            # A forced proxy size not made under the playhead: said once, as it changes.
            sh = self.ctx._shell
            note = PX.not_made_note(event.status)
            if note != getattr(sh, "not_made_note", ""):
                sh.not_made_note = note
                if note:
                    self.ctx.say(note)
        if event.HasField("project") or (event.HasField("transport") and self.marker_target != self.shows()):
            self.read_markers()
        # The tab names what's in it: at once as that changes, a little after an edit (a rename).
        if self.named != self.shows():
            self.name_tab()
        elif event.HasField("project") and not self.name_timer.isActive():
            self.name_timer.start()
        if event.HasField("view"):
            self.bar.update()
            self.readout.update()
        elif event.HasField("transport"):
            self.follow_transport()
            self.follow_multicam()
            self.follow_group()

    def follow_group(self, again=False):
        """The source monitor's Every angle at once button: there while a multicam group
        is loaded, lit while its angles are shown in tiles. What is loaded is looked at
        again only when it changes."""
        b = (getattr(self, "hdr", None) or {}).get("angles")
        if b is None:
            return
        sh = self.ctx._shell
        target = getattr(self.state_(), "target", 0)
        if again or target != getattr(self, "group_seen", None):
            self.group_seen = target
            try:
                b.setVisible(MC.source_group(sh) is not None)
            except RuntimeError:  # the header gone with a layout change
                return
            self.follow_angles()
        try:
            b.setChecked(bool((MC.state(sh) or {}).get("source")))
        except RuntimeError:
            pass

    def follow_angles(self):
        """The source monitor's Picture and Sound lists: there while a multicam group is
        loaded, each saying the angle it is on."""
        hd = getattr(self, "hdr", None) or {}
        if "picture_of" not in hd:
            return
        sh = self.ctx._shell
        g = MC.source_group(sh)
        try:
            for k in ("picture_of", "sound_of"):
                hd[k].setVisible(g is not None)
            if g is not None:
                sound = MC.source_sound(sh)
                hd["picture_of"].setText(f"Picture · {g[2]}")
                hd["sound_of"].setText(f"Sound · {sound}" if sound else TX.tr("Sound · follows picture"))
        except RuntimeError:  # the header gone with a layout change
            pass

    def angle_menu(self, which):
        """The Picture or Sound list: the group's angles, the one in use ticked."""
        sh = self.ctx._shell
        g = MC.source_group(sh)
        if g is None:
            return
        _, names, now = g
        b = self.hdr["picture_of" if which == "picture" else "sound_of"]
        m = M.Menu(self.ctx, "monitor.angles", TX.tr("Picture from") if which == "picture" else TX.tr("Sound from"), help="panel/monitor", parent=b)
        if which == "picture":
            for n in names:
                m.command("multicam.source_angle", n, angle=n, checked=n == now)
        else:
            sound = MC.source_sound(sh)
            m.command("multicam.source_sound", TX.tr("Follows the picture"), angle="", checked=sound is None)
            m.sep()
            for n in names:
                m.command("multicam.source_sound", n, angle=n, checked=n == sound)
        m.exec(b.mapToGlobal(QtCore.QPoint(0, b.height())))
        self.follow_angles()

    def follow_multicam(self):
        """The grid as the monitors change: a live pass kept when the cut stops; the grid let
        go when the source monitor loads something else or the record monitor another cut."""
        sh = self.ctx._shell
        m = MC.state(sh)
        if m is None:
            return
        if self.role == "record":
            if m.get("source"):
                return  # the source monitor's own group: nothing of the cut's
            if self.state_().sequence and self.state_().sequence != m["seq"]:
                MC.forget(sh)
            else:
                MC.follow_transport(sh)
        elif self.state_().target or self.state_().sequence:
            try:
                if not self.ctx.engine.multicam_grid().get("open"):
                    MC.forget(sh)
            except Exception:  # noqa: BLE001
                pass

    def follow_transport(self):
        """Repaint the bar and the readout only as what they show changes: a transport
        message comes every refresh while either monitor plays, and both repainted for
        each (and what's behind them) cost the pictures their frames at 150% size."""
        st = self.state_()
        what = (st.target, st.sequence, st.end, st.marks())
        read = (what, st.frame)
        if read != getattr(self, "read_shown", None):
            self.read_shown = read
            self.readout.update()
        px = round(self.bar.x_of(st.frame, st) * self.bar.devicePixelRatioF()) if st.end else 0
        bar = (what, px)
        if bar != getattr(self, "bar_shown", None):
            self.bar_shown = bar
            self.bar.update()

    def shows(self):
        st = self.state_()
        return (st.sequence, 0) if st.sequence else (0, st.target)

    def name_tab(self):
        """The tab: "Source · 36A-3", "Record · Reel 1", in the monitor's color; while
        Trim shows both sides, the side each shows ("Before the cut · V1 · 14B-3 · +12")
        in the record monitor's."""
        if TV.showing(self.ctx._shell):
            text = TV.tab_text(self.ctx._shell, self.role)
            if text is not None:
                self.named = self.shows()  # named again as the trim changes (trim_view.follow), not each refresh
                self.ctx.show_in_tab(text, "trim")
                return
        self.named = seq_clip = self.shows()
        seq, clip = seq_clip
        name = ""
        try:
            if seq:
                tl = self.ctx.engine.timeline(seq, end=-1)
                name = (tl.get("props") or {}).get("editbrain.name") or tl.get("name") or ""
            elif clip:
                got = self.ctx.engine.objects(ids=[clip])
                name = got[0]["props"].get("editbrain.name", "") if got else ""
        except Exception:  # noqa: BLE001  (gone, or no project)
            name = ""
        self.ctx.show_in_tab(name, "source_monitor" if self.role == "source" else "record_monitor")

    def read_markers(self):
        self.marker_target = self.shows()
        seq, clip = self.marker_target
        self.marker_rows = MR.fetch(self.ctx.engine, sequence=seq, clip=clip)["markers"]
        self.bar.update()

    def on_theme(self):
        self.bar.setFixedHeight(self.ctx.theme.size("bar_height"))
        self.readout.setFixedHeight(self.ctx.theme.size("readout_height"))

    def on_resizing(self, resizing):
        self.body.blank(resizing)

    def close(self):
        self.body.picture.detach()

    def window_id(self):
        return self.body.picture.window_id()
