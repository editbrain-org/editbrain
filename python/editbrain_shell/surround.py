"""Surround sound in the shell (docs/audio-engine.md, A surround output): where a
track's sound sits in a 5.1 or 7.1 mix, shown and set.

- `gains` is the engine's own arithmetic (audio::graph::Layout::place_at), so what the
  pad and the picture of the speakers show is what is heard.
- `Pad`: a square with one puck, left to right across and front to back down.
- `Speakers`: a picture of the room, each speaker lit by how much of the sound it gets;
  in Settings a click on one sounds the speaker test from it.
- `Panner`: the pad at a size to work on, with Center and LFE send and the speakers,
  shown from a track's strip in the Audio Mixer.

A track's place is its pan (`editbrain.pan`) with `editbrain.pan_depth`,
`editbrain.pan_center` and `editbrain.lfe`, each 0 to 1 and 0 unless set.
"""

import math

from PySide6 import QtCore, QtGui, QtWidgets

from editbrain import text as TX
from . import controls as CT
from . import help as H
from .actions import action

DEPTH, CENTER, LFE = "editbrain.pan_depth", "editbrain.pan_center", "editbrain.lfe"
# The keyframe names of a track's place (the engine's buses::PLACE_KEYS, with "pan"), in
# the order `Strip.place` has them.
KEYED = ("pan", "pan_depth", "pan_center", "lfe")
OUTPUT = "audio.output"  # this machine's sound output: "stereo", "5.1" or "7.1"

# A layout's channels in the mix's order, as the engine names them.
ROLES = {"stereo": ["FL", "FR"], "5.1": ["FL", "FR", "FC", "LFE", "BL", "BR"], "7.1": ["FL", "FR", "FC", "LFE", "BL", "BR", "SL", "SR"]}
SHORT = {"FL": "L", "FR": "R", "FC": "C", "LFE": "LFE", "BL": "Ls", "BR": "Rs", "SL": "Lss", "SR": "Rss"}  # not text
LONG = {"FL": TX.tr_later("front left"), "FR": TX.tr_later("front right"), "FC": TX.tr_later("center"), "LFE": "LFE", "BL": TX.tr_later("back left"), "BR": TX.tr_later("back right"),
        "SL": TX.tr_later("side left"), "SR": TX.tr_later("side right")}
# Where each speaker stands in the room: x and y, 0 to 1, the screen at the top.
SPOT = {"FL": (0.16, 0.16), "FR": (0.84, 0.16), "FC": (0.5, 0.1), "LFE": (0.5, 0.3), "BL": (0.14, 0.86), "BR": (0.86, 0.86), "SL": (0.08, 0.5), "SR": (0.92, 0.5)}


def is_surround(layout):
    return layout in ("5.1", "7.1")


def gains(layout, pan=0.0, depth=0.0, center=0.0, lfe=0.0):
    """How much of a sound goes to each speaker of `layout`, {role: gain}, as the engine
    places it: the power the same wherever it sits, the LFE send apart."""
    pan = max(-1.0, min(1.0, pan))

    def pair(p):
        return math.sqrt((1 - p) / 2), math.sqrt((1 + p) / 2)

    left, right = pair(pan)
    if not is_surround(layout):
        return {"FL": left, "FR": right}
    if pan <= 0:
        cl, cc = pair(pan * 2 + 1)
        cr = 0.0
    else:
        cc, cr = pair(pan * 2 - 1)
        cl = 0.0
    c = max(0.0, min(1.0, center))

    def blend(phantom, with_centre):
        return math.sqrt((1 - c) * phantom * phantom + c * with_centre * with_centre)

    front = (blend(left, cl), blend(right, cr), blend(0.0, cc))
    d = max(0.0, min(1.0, depth))
    out = {r: 0.0 for r in ROLES[layout]}
    if layout == "7.1":
        if d <= 0.5:
            f, side, back = math.cos(d * math.pi), math.sin(d * math.pi), 0.0
        else:
            f, side, back = 0.0, math.cos((d - 0.5) * math.pi), math.sin((d - 0.5) * math.pi)
        out["SL"], out["SR"] = left * side, right * side
    else:
        f, back = math.cos(d * math.pi / 2), math.sin(d * math.pi / 2)
    out["FL"], out["FR"], out["FC"] = front[0] * f, front[1] * f, front[2] * f
    out["BL"], out["BR"] = left * back, right * back
    out["LFE"] = max(0.0, min(1.0, lfe))
    return out


def place_of(props):
    """A track's place from its properties: (pan, depth, center, lfe)."""
    def n(key):
        v = (props or {}).get(key)
        return float(v) if isinstance(v, (int, float)) else 0.0
    return n("editbrain.pan"), n(DEPTH), n(CENTER), n(LFE)


def place_text(pan, depth, center=0.0, lfe=0.0):
    """A place in a few letters, to fit a strip: "L40 B60" (left 40, back 60); "C" in
    front, in the middle."""
    side = "C" if abs(pan) < 0.005 else f"{'L' if pan < 0 else 'R'}{round(abs(pan) * 100)}"
    return side + (f" B{round(depth * 100)}" if depth > 0.005 else "")


def place_words(pan, depth, center=0.0, lfe=0.0):
    """A place in words, for a tooltip."""
    side = (TX.tr("in the middle") if abs(pan) < 0.005 else TX.tr("{percent}% left", percent=round(abs(pan) * 100)) if pan < 0
            else TX.tr("{percent}% right", percent=round(abs(pan) * 100)))
    back = TX.tr("in front") if depth < 0.005 else TX.tr("{percent}% of the way back", percent=round(depth * 100))
    more = ((", " + TX.tr("{percent}% from the center speaker", percent=round(center * 100)) if center > 0.005 else "")
            + (", " + TX.tr("{percent}% sent to the LFE", percent=round(lfe * 100)) if lfe > 0.005 else ""))
    return f"{side}, {back}{more}"


class Speakers(QtWidgets.QWidget):
    """The room from above, the screen at the top: each speaker of the layout lit by how
    much of the sound it gets (`show`). With `on_click`, a speaker is clicked (its role);
    the one being tested is outlined."""

    def __init__(self, ctx, on_click=None):
        super().__init__()
        self.ctx, self.on_click = ctx, on_click
        self.layout_name, self.gains, self.testing = "5.1", {}, ""
        row = int(ctx.theme.size("row_h"))
        self.setMinimumSize(row * 5, row * 3)
        self.setSizePolicy(QtWidgets.QSizePolicy.Policy.Expanding, QtWidgets.QSizePolicy.Policy.Fixed)
        if on_click is not None:
            self.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
            self.setMouseTracking(True)

    def sizeHint(self):
        return QtCore.QSize(240, 150)

    def heightForWidth(self, w):
        return int(w * 0.62)

    def hasHeightForWidth(self):
        return True

    def show_place(self, layout, g=None, testing=""):
        layout = layout if layout in ROLES else "stereo"
        if (layout, g or {}, testing) != (self.layout_name, self.gains, self.testing):
            self.layout_name, self.gains, self.testing = layout, dict(g or {}), testing
            self.update()

    def boxes(self):
        """Each speaker's rectangle, by role."""
        w, h = self.width(), self.height()
        t = self.ctx.theme
        bw = max(30.0, min(46.0, w * 0.17))
        bh = float(t.size("control_h"))
        return {r: QtCore.QRectF(SPOT[r][0] * w - bw / 2, min(max(SPOT[r][1] * h - bh / 2, 1), h - bh - 1), bw, bh) for r in ROLES[self.layout_name]}

    def paintEvent(self, _):
        t = self.ctx.theme
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        p.fillRect(self.rect(), t.color("sunken"))
        w, h = self.width(), self.height()
        r = float(t.size("radius_s"))
        # Where the listener sits.
        seat = QtCore.QRectF(w * 0.38, h * 0.42, w * 0.24, h * 0.24)
        p.setPen(QtGui.QPen(t.color("line_strong"), 1))
        p.setBrush(QtCore.Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(seat, r, r)
        p.setFont(t.font("small"))
        p.setPen(t.color("text_dim"))
        p.drawText(seat, QtCore.Qt.AlignmentFlag.AlignCenter, "you")
        lit = QtGui.QColor(t.color("meter"))
        for role, box in self.boxes().items():
            p.setPen(QtGui.QPen(t.color("warn" if role == self.testing else "line_strong"), 2.5 if role == self.testing else 1))
            p.setBrush(t.color("raised"))
            p.drawRoundedRect(box, r, r)
            g = min(1.0, max(0.0, self.gains.get(role, 0.0)))
            if g > 0.001:
                c = QtGui.QColor(lit)
                c.setAlphaF(0.85 * g)
                p.setPen(QtCore.Qt.PenStyle.NoPen)
                p.setBrush(c)
                p.drawRoundedRect(box, r, r)
            p.setPen(t.color("text_bright") if "text_bright" in t.colors else t.color("text"))
            p.drawText(box, QtCore.Qt.AlignmentFlag.AlignCenter, SHORT[role])

    def role_at(self, pos):
        return next((r for r, box in self.boxes().items() if box.contains(pos)), "")

    def mouseMoveEvent(self, e):
        if self.on_click is not None:
            r = self.role_at(e.position())
            self.setToolTip(TX.tr("Sound the test noise from the {speaker} speaker", speaker=TX.tr(LONG[r])) if r else "")

    def mousePressEvent(self, e):
        if self.on_click is not None and e.button() == QtCore.Qt.MouseButton.LeftButton:
            r = self.role_at(e.position())
            if r:
                self.on_click(r)


class Pad(QtWidgets.QWidget):
    """A surround panner's pad: the puck's place across is the pan, down is how far back.
    Dragged (Shift: finely, from where it is), double-clicked back to the front and middle.
    `on_begin()`, `on_move(pan, depth)`, `on_end()`, `on_reset()`."""

    def __init__(self, ctx, side=80, on_begin=None, on_move=None, on_end=None, on_reset=None):
        super().__init__()
        self.ctx = ctx
        self.on_begin, self.on_move, self.on_end, self.on_reset = on_begin, on_move, on_end, on_reset
        self.pan, self.depth = 0.0, 0.0
        self.held = None
        self.side = side
        self.setCursor(QtCore.Qt.CursorShape.CrossCursor)
        self.setSizePolicy(QtWidgets.QSizePolicy.Policy.Expanding, QtWidgets.QSizePolicy.Policy.Fixed)
        self.setToolTip(TX.tr("Where the sound sits: across is left to right, down is front to back. Drag (Shift: finely); double-click for the front, in the middle"))

    def sizeHint(self):
        return QtCore.QSize(self.side, self.side)

    def heightForWidth(self, w):
        return w

    def hasHeightForWidth(self):
        return True

    def resizeEvent(self, e):
        if self.height() != self.width():
            self.setFixedHeight(self.width())
        super().resizeEvent(e)

    def show_place(self, pan, depth):
        if self.held is None and (pan, depth) != (self.pan, self.depth):
            self.pan, self.depth = pan, depth
            self.update()

    def inset(self):
        return 7.0

    def paintEvent(self, _):
        t = self.ctx.theme
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        w, h = float(self.width()), float(self.height())
        p.fillRect(self.rect(), t.color("sunken"))
        p.setPen(QtGui.QPen(t.color("track_line"), 1))
        for k in (1, 2, 3):
            p.drawLine(QtCore.QPointF(w * k / 4, 0), QtCore.QPointF(w * k / 4, h))
            p.drawLine(QtCore.QPointF(0, h * k / 4), QtCore.QPointF(w, h * k / 4))
        p.setPen(QtGui.QPen(t.color("line_strong"), 1))
        p.setBrush(QtCore.Qt.BrushStyle.NoBrush)
        p.drawRect(QtCore.QRectF(0.5, 0.5, w - 1, h - 1))
        if not self.isEnabled():
            return
        m = self.inset()
        x, y = m + (self.pan + 1) / 2 * (w - 2 * m), m + self.depth * (h - 2 * m)
        p.setPen(QtGui.QPen(t.color("text" if self.held is None else "selected"), 2))
        p.drawEllipse(QtCore.QPointF(x, y), m - 1.5, m - 1.5)
        p.setPen(QtCore.Qt.PenStyle.NoPen)
        p.setBrush(t.color("text" if self.held is None else "selected"))
        p.drawEllipse(QtCore.QPointF(x, y), 2.5, 2.5)

    def at(self, pos):
        m = self.inset()
        w, h = max(1.0, self.width() - 2 * m), max(1.0, self.height() - 2 * m)
        return (pos.x() - m) / w * 2 - 1, (pos.y() - m) / h

    def mousePressEvent(self, e):
        if e.button() != QtCore.Qt.MouseButton.LeftButton or not self.isEnabled():
            return
        fine = bool(e.modifiers() & QtCore.Qt.KeyboardModifier.ShiftModifier)
        self.held = (e.position(), self.pan, self.depth, fine)
        if self.on_begin:
            self.on_begin()
        if not fine:  # the puck comes to the pointer
            self.moved(e.position())

    def moved(self, pos):
        start, pan0, depth0, fine = self.held
        if fine:
            x0, y0 = self.at(start)
            x1, y1 = self.at(pos)
            pan, depth = pan0 + (x1 - x0) * 0.2, depth0 + (y1 - y0) * 0.2
        else:
            pan, depth = self.at(pos)
        self.pan, self.depth = round(max(-1.0, min(1.0, pan)), 3), round(max(0.0, min(1.0, depth)), 3)
        self.update()
        if self.on_move:
            self.on_move(self.pan, self.depth)

    def mouseMoveEvent(self, e):
        if self.held is not None:
            self.moved(e.position())

    def mouseReleaseEvent(self, e):
        if self.held is not None:
            self.held = None
            self.update()
            if self.on_end:
                self.on_end()

    def mouseDoubleClickEvent(self, e):
        self.held = None
        if self.on_reset:
            self.on_reset()


class Panner(QtWidgets.QFrame):
    """A track's surround panner at a size to work on, shown from its strip: the pad,
    Center and LFE send, and the speakers lit by where the sound is. `owner` is the mixer
    (its `place`, `begin`, `finish`), `strip` the track's strip."""

    def __init__(self, owner, strip):
        super().__init__(strip, QtCore.Qt.WindowType.Popup)
        self.owner, self.strip = owner, strip
        ctx = owner.ctx
        t = ctx.theme
        self.setFrameShape(QtWidgets.QFrame.Shape.StyledPanel)
        lay = QtWidgets.QVBoxLayout(self)
        m = int(t.size("space_4"))
        lay.setContentsMargins(m, m, m, m)
        lay.setSpacing(int(t.size("space_3")))
        self.title = CT.strong(QtWidgets.QLabel())
        lay.addWidget(self.title)
        side = int(t.size("control_h")) * 9
        self.pad = Pad(ctx, side=side, on_begin=lambda: owner.begin(strip, "Pan"), on_move=lambda pan, depth: self.moved(pan=pan, depth=depth),  # not text
                       on_end=owner.finish, on_reset=lambda: owner.reset_pan(strip.track, alone=True))
        self.pad.setFixedSize(side, side)
        lay.addWidget(self.pad, 0, QtCore.Qt.AlignmentFlag.AlignHCenter)
        self.holding = False  # a slider of its own is held (the mixer leaves its strip alone meanwhile)
        self.centre = CT.ParamRow(ctx, TX.tr("Center"), 0, 100, 0, 0, "%", 0, on_change=lambda v, final: self.moved(center=v / 100), on_begin=lambda: self.hold("Center"), on_end=self.release)  # not text
        self.lfe = CT.ParamRow(ctx, TX.tr("LFE send"), 0, 100, 0, 0, "%", 0, on_change=lambda v, final: self.moved(lfe=v / 100), on_begin=lambda: self.hold("LFE send"), on_end=self.release)  # not text
        self.lfe.setToolTip(TX.tr("How much is also sent to the LFE channel; the sound's level in the other speakers is not changed"))
        lay.addWidget(self.centre)
        lay.addWidget(self.lfe)
        self.speakers = Speakers(ctx)
        self.speakers.setFixedHeight(int(t.size("control_h")) * 6)
        lay.addWidget(self.speakers)
        H.tag(self, "panel/mixer")
        self.setFixedWidth(side + 2 * m)
        self.fill()

    def hold(self, label):
        self.holding = True
        self.owner.begin(self.strip, label)

    def release(self):
        self.holding = False
        self.owner.finish()

    def fill(self):
        s = self.strip
        self.title.setText(TX.tr("{name}: where it sits", name=s.name.text()))
        pan, depth, center, lfe = s.place
        self.pad.show_place(pan, depth)
        self.lfe.set_value(round(lfe * 100))
        self.show_centre()
        self.speakers.show_place(s.surround, gains(s.surround, pan, depth, center, lfe))

    def show_centre(self):
        """Center shows what is set while it has something to act on. Where the sound
        sits gives the center speaker nothing whatever is set (all the way back, or
        hard to one side), the row reads 0 and is grayed, saying why; what was set is
        kept, and shows again when the puck comes back."""
        pan, depth, center, _ = self.strip.place
        why = TX.tr("the sound is all the way back") if depth >= 0.995 else TX.tr("the sound is hard to one side") if abs(pan) >= 0.995 else ""
        self.centre.setEnabled(not why)
        self.centre.set_value(0 if why else round(center * 100))
        self.centre.setToolTip(TX.tr("Nothing reaches the center speaker here: {why}. It is set to {percent}%, which shows again when the puck moves", why=why, percent=round(center * 100)) if why
                               else TX.tr("How much of what sits between left and right comes from the center speaker: 0 is the left and right speakers alone"))

    def moved(self, **kw):
        self.owner.place(self.strip, **kw)
        pan, depth, center, lfe = self.strip.place
        if "center" not in kw:
            self.show_centre()
        self.speakers.show_place(self.strip.surround, gains(self.strip.surround, pan, depth, center, lfe))


def output(ctx):
    """This machine's sound output as set: "stereo", "5.1" or "7.1"."""
    try:
        v = ctx.engine.preferences(OUTPUT).get(OUTPUT)
    except Exception:  # noqa: BLE001  (no engine)
        v = None
    return v if v in ROLES else "stereo"


@action("audio.speaker_test", "Speaker test: noise from one speaker")
def speaker_test(ctx, channel=""):
    """Sound bursts of noise from one speaker of this machine's sound output, to find which
    is which and that none are swapped: `channel` is "FL", "FR", "FC", "LFE", "BL", "BR",
    "SL" or "SR" (a stereo output has "FL" and "FR"); the same one again, or "", stops it.
    Something must be loaded in the active monitor: the test plays over it, playing or
    parked. In Settings ▸ Sound, click a speaker in the picture. Returns the channel now
    sounding ("" for none)."""
    shell = ctx.shell
    now = getattr(shell, "speaker_testing", "")
    want = "" if channel == now else channel
    try:
        ctx.engine.speaker_test(want)
    except Exception as e:  # noqa: BLE001
        shell.speaker_testing = ""
        raise RuntimeError(TX.tr("Speaker test: {problem}", problem=e)) from e
    shell.speaker_testing = want
    speaker = LONG.get(want, want)
    shell.say(TX.tr("Speaker test: noise from the {speaker} speaker; click it again to stop", speaker=TX.tr(speaker)) if want else TX.tr("Speaker test stopped"))
    return want
