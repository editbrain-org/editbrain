"""The Audio Mixer: a strip for each sound track of the active monitor's sequence (its
fader, level typed in, pan and meter) and the mix's own (left and right meters, its
loudness and true peak), with "Tracks" or "Clips" chosen at the top: what the faders
and pans set (levels.py).

With the source monitor active and a clip in it, a strip for each of the clip's sound
tracks sets the clip's own level and pan (editbrain.source_levels): the source monitor
plays it so, and each cut of it made afterwards starts with them; what is cut already
keeps its own. A sequence in the source monitor shows as one in the record monitor does.

Tracks: each track's own level and pan, everything on it. Clips: the level and pan of
the item on each track under the record monitor's playhead, or the one chosen there in
the timeline; a strip with nothing there is grayed. A drag plays as it goes, and is one
undo step; Shift drags finely, a double-click puts it back (0 dB, center). In Tracks,
each strip's automation button (O, R, T, L, W) chooses how its track's own level and pan
keys play and are written while the record monitor plays (automation.py). The meters
are the active monitor's, read about 30 times a second while the mixer shows (GetMeters):
each track's highest level falling back, the highest of the last 1.5 s held as a line."""

import json
import math
import time

from PySide6 import QtCore, QtGui, QtWidgets

from editbrain import registry
from editbrain import text as TX
from editbrain_shell import automation as AU
from editbrain_shell import buttons as B
from editbrain_shell import correction as C
from editbrain_shell import controls as CT
from editbrain_shell import help as H
from editbrain_shell import inserts_ui as IU
from editbrain_shell import keyframes as K
from editbrain_shell import levels as V
from editbrain_shell import menus as M
from editbrain_shell import surround as S

MUTED, SOLOED = "editbrain.muted", "editbrain.soloed"  # the sequence's view values the timeline's M and S set
SOURCE_LEVELS = "editbrain.source_levels"  # a clip's own level and pan per sound track: {"A1": {"gain", "pan"}}

TICK_MS = 33
FALL_DB = 24.0  # a meter falls back this many dB a second
HOLD_S = 1.5
METER_FLOOR = -60.0  # the meters' scale, dBFS
WARN_DB, OVER_DB = -6.0, -1.0
FADER_TICKS = (24, 12, 6, 0, -6, -12, -24, -40)
METER_TICKS = (0, -6, -12, -18, -24, -40)


def meter_frac(db):
    return 0.0 if db <= METER_FLOOR else min(1.0, (db - METER_FLOOR) / -METER_FLOOR)


class Meter(QtWidgets.QWidget):
    """One or two bars, each falling back from its peaks, with a held line."""

    def __init__(self, owner, sides=1):
        super().__init__()
        self.owner = owner
        self.level = [-math.inf] * sides
        self.hold = [(-math.inf, 0.0)] * sides  # (dB, when)
        self.setFixedWidth(10 * sides + 2 * (sides - 1))
        self.setMinimumHeight(80)

    def feed(self, peaks, dt, now):
        for i, peak in enumerate(peaks):
            db = V.db_of(peak)
            self.level[i] = max(db, self.level[i] - FALL_DB * dt) if self.level[i] > -math.inf else db
            if db >= self.hold[i][0] or now - self.hold[i][1] > HOLD_S:
                self.hold[i] = (db, now)
        self.update()

    def paintEvent(self, _):
        t = self.owner.ctx.theme
        p = QtGui.QPainter(self)
        h = self.height()
        for i, (db, (held, _)) in enumerate(zip(self.level, self.hold)):
            x = i * 12
            p.fillRect(QtCore.QRectF(x, 0, 10, h), t.color("track"))
            for lo, hi, colour in ((METER_FLOOR, WARN_DB, "meter"), (WARN_DB, OVER_DB, "meter_warn"), (OVER_DB, 0.0, "meter_over")):
                if db <= lo:
                    break
                y0, y1 = h * (1 - meter_frac(min(db, hi))), h * (1 - meter_frac(lo))
                p.fillRect(QtCore.QRectF(x, y0, 10, y1 - y0), t.color(colour))
            if held > METER_FLOOR:
                y = round(h * (1 - meter_frac(held)))
                p.fillRect(QtCore.QRectF(x, y, 10, 2), t.color("meter_over" if held >= OVER_DB else "text"))


class Fader(QtWidgets.QWidget):
    """A level, dragged up and down (Shift: finely), double-clicked back to 0 dB. On a
    selected track, every selected track's fader moves with it by the same dB, keeping
    their balance (Alt: this one alone)."""

    def __init__(self, owner, strip):
        super().__init__()
        self.owner, self.strip = owner, strip
        self.db = 0.0
        self.held = None  # (y, dB) at the press
        self.setMinimumSize(34, 80)
        self.setCursor(QtCore.Qt.CursorShape.SizeVerCursor)
        H.tag(self, "audio.mixer")
        self.setToolTip(TX.tr("Level: drag (Shift: finely), click a number of the scale to go there, double-click for 0 dB; the selected tracks move together (Alt: this one alone)"))

    def y_of(self, db):
        return 6 + (self.height() - 12) * (1 - V.frac_of(db))

    def db_per_pixel(self, fine=False):
        """What a pixel of a drag is worth: the scale's own, so the handle stays under
        the mouse however tall the fader is (Shift: a tenth of it). At half a dB a
        pixel whatever the height, a tall fader's handle runs four times as fast as
        the mouse, either all the way at the top or all the way off."""
        per = (V.TOP_DB - V.BOTTOM_DB) / max(1, self.height() - 12)
        return per / 10 if fine else per

    def tick_at(self, pos):
        """The scale's number under `pos` (its dB), or None: a click on it puts the level there."""
        if pos.x() > 22:
            return None
        return next((float(v) for v in FADER_TICKS if abs(pos.y() - self.y_of(v)) <= 7), None)

    def paintEvent(self, _):
        t = self.owner.ctx.theme
        p = QtGui.QPainter(self)
        w = self.width()
        f = QtGui.QFont(t.font("ui"))
        f.setPixelSize(9)
        p.setFont(f)
        p.setPen(t.color("text_dim"))
        for v in FADER_TICKS:
            y = self.y_of(v)
            p.drawText(QtCore.QRectF(0, y - 6, 16, 12), QtCore.Qt.AlignmentFlag.AlignRight | QtCore.Qt.AlignmentFlag.AlignVCenter, str(v))
            p.fillRect(QtCore.QRectF(18, y, 4, 1), t.color("text_dim"))
        p.fillRect(QtCore.QRectF(24, 6, 3, self.height() - 12), t.color("track_line"))
        if self.isEnabled():
            y = self.y_of(self.db)
            p.fillRect(QtCore.QRectF(19, y - 4, w - 21, 8), t.color("text" if self.held is None else "selected"))
            p.fillRect(QtCore.QRectF(19, y, w - 21, 1), t.color("edge"))

    def mousePressEvent(self, e):
        if e.button() == QtCore.Qt.MouseButton.LeftButton and self.isEnabled():
            alone = bool(e.modifiers() & QtCore.Qt.KeyboardModifier.AltModifier)
            to = self.tick_at(e.position())
            if to is not None:  # a number of the scale: the level there, one undo step
                group = self.owner.group(self.strip, alone)
                self.owner.change_by(group, to - group[0][1], label=TX.tr("Level"))
                return
            self.held = (e.position().y(), self.owner.group(self.strip, alone))
            self.owner.begin(self.strip, TX.tr("Level"), self.held[1])

    def mouseMoveEvent(self, e):
        if self.held is None:
            return
        fine = bool(e.modifiers() & QtCore.Qt.KeyboardModifier.ShiftModifier)
        self.owner.change_by(self.held[1], (self.held[0] - e.position().y()) * self.db_per_pixel(fine))

    def mouseReleaseEvent(self, e):
        if self.held is not None:
            self.held = None
            self.owner.finish()
            self.update()

    def mouseDoubleClickEvent(self, e):
        self.held = None
        self.owner.reset_level(self.strip.track, alone=bool(e.modifiers() & QtCore.Qt.KeyboardModifier.AltModifier))

    def wheelEvent(self, e):
        if self.isEnabled():
            steps = e.angleDelta().y() / 120
            group = self.owner.group(self.strip, bool(e.modifiers() & QtCore.Qt.KeyboardModifier.AltModifier))
            self.owner.change_by(group, steps * V.STEP_DB, label=TX.tr("Level"))


class Pan(QtWidgets.QWidget):
    """A pan, dragged left and right (Shift: finely), double-clicked back to where it
    plays by default (the center, or a clip's role). The selected tracks', or a stereo
    pair's, move with it by the same amount (Alt: this one alone)."""

    def __init__(self, owner, strip):
        super().__init__()
        self.owner, self.strip = owner, strip
        self.pan = 0.0
        self.held = None
        self.setFixedHeight(14)
        self.setMinimumWidth(40)
        self.setCursor(QtCore.Qt.CursorShape.SizeHorCursor)
        self.setToolTip(TX.tr("Pan: drag (Shift: finely), double-click for where it plays by default; the selected tracks or its pair move together (Alt: this one alone)"))

    def paintEvent(self, _):
        t = self.owner.ctx.theme
        p = QtGui.QPainter(self)
        w, h = self.width(), self.height()
        p.fillRect(QtCore.QRectF(0, h / 2 - 1, w, 2), t.color("track_line"))
        p.fillRect(QtCore.QRectF(w / 2, 2, 1, h - 4), t.color("text_dim"))
        if self.isEnabled():
            x = (w - 6) * (self.pan + 1) / 2
            p.fillRect(QtCore.QRectF(x, 1, 6, h - 2), t.color("text" if self.held is None else "selected"))

    def mousePressEvent(self, e):
        if e.button() == QtCore.Qt.MouseButton.LeftButton and self.isEnabled():
            alone = bool(e.modifiers() & QtCore.Qt.KeyboardModifier.AltModifier)
            self.held = (e.position().x(), self.owner.group(self.strip, alone, pan=True))
            self.owner.begin(self.strip, TX.tr("Pan"), self.held[1])

    def mouseMoveEvent(self, e):
        if self.held is None:
            return
        fine = e.modifiers() & QtCore.Qt.KeyboardModifier.ShiftModifier
        self.owner.change_by(self.held[1], (e.position().x() - self.held[0]) * (0.002 if fine else 0.01), pan=True)

    def mouseReleaseEvent(self, e):
        if self.held is not None:
            self.held = None
            self.owner.finish()
            self.update()

    def mouseDoubleClickEvent(self, e):
        self.held = None
        self.owner.reset_pan(self.strip.track, alone=bool(e.modifiers() & QtCore.Qt.KeyboardModifier.AltModifier))


class PairBar(QtWidgets.QWidget):
    """The line across a stereo pair's strips, in the level color while they are one."""

    def __init__(self, owner):
        super().__init__()
        self.owner, self.lit = owner, False

    def paintEvent(self, _):
        if self.lit:
            QtGui.QPainter(self).fillRect(self.rect(), self.owner.ctx.theme.color("level"))


class ColourBar(QtWidgets.QWidget):
    """A track's color across its strip, under its name: the color its header has in
    the timeline; for a track with none, the color its clips have there."""

    colour = None

    def paintEvent(self, _):
        if self.colour is not None:
            QtGui.QPainter(self).fillRect(self.rect(), self.colour)


class Strip(QtWidgets.QFrame):
    """A sound track's: its name, pan, fader and meter, and its level typed in."""

    def __init__(self, owner, track):
        super().__init__()
        self.owner = owner
        self.track = track  # the sequence track's id; negative for a source clip's sound track (-1: its first)
        self.name_of = ""  # a source clip's strip: its track's name ("A1")
        self.target = 0  # what it sets: the track, or the item on it (0: nothing)
        self.default_pan = 0.0  # where it plays with no pan of its own (an item's role's)
        self.surround = ""  # "5.1" or "7.1" when its track feeds a surround bus (Tracks): the pad in place of the pan
        self.place = (0.0, 0.0, 0.0, 0.0)  # then where it sits: pan, depth, center, LFE send
        self.setFrameShape(QtWidgets.QFrame.Shape.StyledPanel)
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(3, 3, 3, 3)
        lay.setSpacing(2)
        self.pair_bar = PairBar(owner)  # lit across a stereo pair's strips, joining them
        self.pair_bar.setFixedHeight(3)
        lay.addWidget(self.pair_bar)
        self.name = QtWidgets.QLabel()
        self.name.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(self.name)
        self.colour_bar = ColourBar()
        self.colour_bar.setFixedHeight(int(owner.ctx.theme.size("space_1")) * 2)
        lay.addWidget(self.colour_bar)
        # Its inserts (docs/compositing-audio-spec.md): the track's in Tracks, the clip's in Clips.
        self.inserts = IU.InsertList(owner.ctx, compact=True)
        lay.addWidget(self.inserts)
        # Mute and solo, as on the timeline's track headers: heard at once, not undone.
        ms = QtWidgets.QHBoxLayout()
        ms.setSpacing(2)
        # Its automation mode (Tracks only): a letter, a click giving the five.
        self.auto = H.tag(CT.Lit(owner.ctx, "", "", checkable=False), "mixer.automation")
        self.auto.clicked.connect(self.choose_automation)
        ms.addWidget(self.auto, 1)
        self.mute, self.solo = CT.Lit(owner.ctx, "M", "mute", TX.tr("Mute this track")), CT.Lit(owner.ctx, "S", "solo", TX.tr("Solo this track"))
        for b, which in ((self.mute, "muted"), (self.solo, "soloed")):
            b.clicked.connect(lambda on, w=which: owner.monitoring(self.track, **{w: on}))
            ms.addWidget(b, 1)
        lay.addLayout(ms)
        self.pan_text = QtWidgets.QLabel()
        self.pan_text.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(self.pan_text)
        self.pan = Pan(owner, self)
        lay.addWidget(self.pan)
        # Feeding a 5.1 or 7.1 bus: where it sits, in words (a click opens the panner at a
        # size to work on, with Center and LFE send) and on a pad.
        self.where = H.tag(CT.Button(owner.ctx, "", kind="ghost", key=False), "mixer.surround_panner")
        self.where.setSizePolicy(QtWidgets.QSizePolicy.Policy.Ignored, QtWidgets.QSizePolicy.Policy.Fixed)
        self.where.setToolTip(TX.tr("Where it sits in the surround mix: click for the panner, with Center and LFE send"))
        self.where.clicked.connect(lambda: owner.surround_panner(self.track))
        lay.addWidget(self.where)
        self.pad = S.Pad(owner.ctx, on_begin=lambda: owner.begin(self, TX.tr("Pan")), on_move=lambda pan, depth: owner.place(self, pan=pan, depth=depth),
                         on_end=owner.finish, on_reset=lambda: owner.reset_pan(self.track, alone=True))
        lay.addWidget(self.pad)
        self.where.hide()
        self.pad.hide()
        row = QtWidgets.QHBoxLayout()
        row.setSpacing(2)
        self.fader = Fader(owner, self)
        self.meter = Meter(owner)
        row.addWidget(self.fader, 1)
        row.addWidget(self.meter)
        lay.addLayout(row, 1)
        self.number = QtWidgets.QDoubleSpinBox()
        self.number.setRange(V.BOTTOM_DB, V.TOP_DB)
        self.number.setDecimals(1)
        self.number.setSingleStep(V.STEP_DB)
        self.number.setSpecialValueText("-inf")
        self.number.setSuffix(" dB")
        self.number.setKeyboardTracking(False)
        self.number.setFocusPolicy(QtCore.Qt.FocusPolicy.ClickFocus)
        self.number.setButtonSymbols(QtWidgets.QAbstractSpinBox.ButtonSymbols.NoButtons)
        self.number.setToolTip(TX.tr("The level, typed in"))
        self.number.valueChanged.connect(lambda v: None if owner.filling else owner.change(self, level=v, label=TX.tr("Level")))
        lay.addWidget(self.number)
        # The bus it feeds (Tracks): the master, or a submix bus.
        self.route = H.tag(CT.Button(owner.ctx, "→ Master", kind="ghost", key=False), "audio.route")
        self.route.setSizePolicy(QtWidgets.QSizePolicy.Policy.Ignored, QtWidgets.QSizePolicy.Policy.Fixed)
        self.route.clicked.connect(self.choose_route)
        lay.addWidget(self.route)
        self.setFixedWidth(88)

    def choose_route(self):
        o = self.owner
        m = M.Menu(o.ctx, "mixer.strip", TX.tr("Feeds"), help="panel/mixer", thing={"track": self.track}, parent=self)
        now = o.routes.get(self.track, "")
        m.command("audio.route", TX.tr("Master"), checked=not now, track=self.track, bus="")
        for b in o.bus_rows:
            m.command("audio.route", b["name"], checked=now == b["id"], track=self.track, bus=b["id"])
        m.sep()
        m.command("audio.add_bus")
        m.exec(self.route.mapToGlobal(QtCore.QPoint(0, self.route.height())))

    def choose_automation(self):
        o = self.owner
        from editbrain_shell import menus as M
        now = o.automation_mode(self.track)
        m = M.Menu(o.ctx, "mixer.automation", TX.tr("Automation"), help="panel/mixer", thing={"track": self.track}, parent=self)
        for mode in AU.MODES:
            m.command("mixer.automation", TX.tr(AU.TITLES[mode]), checked=mode == now, track=self.track, mode=mode)
        m.exec(self.auto.mapToGlobal(QtCore.QPoint(0, self.auto.height())))

    def show_automation(self, mode, shown):
        self.auto.setVisible(shown)
        self.auto.setText(AU.LETTERS[mode])
        self.auto.setToolTip(TX.tr("Automation: {mode}. Off: the track's keys don't play; Read: they play and the fader follows; "
                                   "Touch: holding the fader while playing writes over them; Latch: as Touch, writing on after letting go "
                                   "until playback stops; Write: everything played over is written", mode=TX.tr(AU.TITLES[mode])))
        colour = {"touch": "solo", "latch": "solo", "write": "mute"}.get(mode)
        self.auto.set_colour(colour or "", lit=bool(colour))

    def contextMenuEvent(self, e):
        o = self.owner
        tid = self.track
        m = M.Menu(o.ctx, "mixer.strip", self.name.text() or TX.tr("Track"), help="panel/mixer", thing={"track": tid}, parent=self, own=True)
        clip = TX.tr("a clip's own levels: mute and solo are a sequence's") if tid < 0 else None
        m.command("timeline.mute_tracks", TX.tr("Unmute") if tid in o.muted else TX.tr("Mute"), why=clip, track=tid)
        m.command("timeline.solo_tracks", TX.tr("Unsolo") if tid in o.soloed else TX.tr("Solo"), why=clip, track=tid)
        nothing = None if self.target else TX.tr("nothing here to set")
        m.command("mixer.reset_level", TX.tr("Reset the level to 0 dB"), why=nothing, track=tid)
        m.command("mixer.reset_pan", TX.tr("Reset the pan"), why=nothing, track=tid)
        if self.surround:
            m.command("mixer.surround_panner", TX.tr("Surround panner…"), why=nothing, track=tid)
        # This strip's own: the bus it feeds and its automation, as its two buttons give.
        if not self.route.isHidden():
            now = o.routes.get(tid, "")
            feeds = m.sub(TX.tr("Feeds"))
            feeds.command("audio.route", TX.tr("Master"), checked=not now, track=tid, bus="")
            for b in o.bus_rows:
                feeds.command("audio.route", b["name"], checked=now == b["id"], track=tid, bus=b["id"])
            feeds.sep()
            feeds.command("audio.add_bus")
        if not self.auto.isHidden():
            now = o.automation_mode(tid)
            auto = m.sub(TX.tr("Automation"))
            for mode in AU.MODES:
                auto.command("mixer.automation", TX.tr(AU.TITLES[mode]), checked=mode == now, track=tid, mode=mode)
        o.panel_entries(m, tid)
        m.exec(e.globalPos())

    def show_monitoring(self, muted, soloed):
        for b, on in ((self.mute, muted), (self.solo, soloed)):
            b.setChecked(on)

    def pair(self, on):
        """Lit across a stereo pair's strips, joining them."""
        self.pair_bar.lit = on
        self.pair_bar.update()
        self.pair_bar.setToolTip(TX.tr("A stereo pair: its level and pan move together (Alt: one alone)") if on else "")

    def show_colour(self, colour):
        """The track's color (a name or #rrggbb, or none) shown under its name."""
        c = QtGui.QColor(colour) if isinstance(colour, str) and QtGui.QColor.isValidColorName(colour) else None
        if c is None:  # no color of its own: the color its clips have in the timeline
            c = self.owner.ctx.theme.color("clip_audio")
        if c != self.colour_bar.colour:
            self.colour_bar.colour = c
            self.colour_bar.update()

    def show(self, name, target, db, pan, note, default_pan=0.0, surround="", place=None):
        self.name.setText(name)
        self.target, self.default_pan = target, default_pan
        self.pair(False)
        on = bool(target)
        self.surround = surround if on else ""
        self.place = (pan, *(place or (0.0, 0.0, 0.0)))
        for w in (self.fader, self.pan, self.number, self.pad, self.where):
            w.setEnabled(on)
        # A surround bus: the pad and its words in place of the pan and its number.
        for w, shown in ((self.pan, not self.surround), (self.pan_text, not self.surround), (self.pad, bool(self.surround)), (self.where, bool(self.surround))):
            if w.isHidden() == shown:
                w.setVisible(shown)
        self.fader.db, self.pan.pan = db, pan
        self.number.setValue(max(V.BOTTOM_DB, db) if db > -math.inf else V.BOTTOM_DB)
        self.pan_text.setText(V.pan_text(pan) if on else "")
        self.show_where()
        self.setToolTip(note)
        self.fader.update()
        self.pan.update()

    def show_where(self):
        if self.surround:
            self.pad.show_place(self.place[0], self.place[1])
            self.where.setText(S.place_text(*self.place))
            self.where.setToolTip(TX.tr("It sits {where}. Click for the surround panner, with Center and LFE send", where=S.place_words(*self.place)))


class BusFader(Fader):
    """A bus's level (or the master's): dragged (Shift: finely), double-clicked back to
    0 dB; a drag is one undo step."""

    def __init__(self, owner, strip):
        super().__init__(owner, strip)
        H.tag(self, "audio.add_bus")
        self.setToolTip(TX.tr("The bus's level: drag (Shift: finely), click a number of the scale to go there, double-click for 0 dB"))

    def mousePressEvent(self, e):
        if e.button() == QtCore.Qt.MouseButton.LeftButton and self.isEnabled():
            to = self.tick_at(e.position())
            if to is not None:  # a number of the scale: the level there
                self.db = to
                self.strip.send_gain()
                self.update()
                return
            self.held = (e.position().y(), self.db if self.db > -math.inf else V.BOTTOM_DB)
            self.owner.ctx.engine.begin(TX.tr("Level {strip}", strip=self.strip.title), preview=True)

    def mouseMoveEvent(self, e):
        if self.held is None:
            return
        fine = bool(e.modifiers() & QtCore.Qt.KeyboardModifier.ShiftModifier)
        self.db = max(V.BOTTOM_DB, min(V.TOP_DB, self.held[1] + (self.held[0] - e.position().y()) * self.db_per_pixel(fine)))
        self.strip.send_gain()
        self.update()

    def mouseReleaseEvent(self, e):
        if self.held is not None:
            self.held = None
            self.strip.send_gain()
            try:
                self.owner.ctx.engine.commit()
            except Exception as ex:  # noqa: BLE001
                self.owner.ctx.say(f"mixer: {ex}")
            self.update()

    def mouseDoubleClickEvent(self, e):
        self.held = None
        self.db = 0.0
        self.strip.send_gain()

    def wheelEvent(self, e):
        if self.isEnabled():
            self.db = max(V.BOTTOM_DB, min(V.TOP_DB, self.db + e.angleDelta().y() / 120 * V.STEP_DB))
            self.strip.send_gain()
            self.update()


class BusStrip(QtWidgets.QFrame):
    """A submix bus's strip (or the master's): its name and layout, inserts, mute and solo,
    fader and meter, and what feeds it."""

    def __init__(self, owner, bus, master=False):
        super().__init__()
        self.owner, self.bus, self.master = owner, bus, master
        self.title = TX.tr("Master") if master else bus
        self.setFrameShape(QtWidgets.QFrame.Shape.StyledPanel)
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(3, 3, 3, 3)
        lay.setSpacing(2)
        self.name = CT.strong(QtWidgets.QLabel(self.title))
        self.name.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(self.name)
        self.layout_button = H.tag(CT.Button(owner.ctx, "stereo", kind="ghost", key=False), "audio.bus_layout")
        self.layout_button.setToolTip(TX.tr("Its channel layout"))
        self.layout_button.clicked.connect(self.choose_layout)
        lay.addWidget(self.layout_button)
        self.inserts = IU.InsertList(owner.ctx, compact=True)
        lay.addWidget(self.inserts)
        ms = QtWidgets.QHBoxLayout()
        ms.setSpacing(2)
        self.mute, self.solo = CT.Lit(owner.ctx, "M", "mute", TX.tr("Mute this bus")), CT.Lit(owner.ctx, "S", "solo", TX.tr("Solo this bus: the other buses, and the tracks fed straight to the master, left out"))
        self.mute.clicked.connect(lambda on: self.set_bus(mute=on))
        self.solo.clicked.connect(lambda on: self.set_bus(solo=on))
        for b in (self.mute, self.solo):
            ms.addWidget(b, 1)
            b.setVisible(not master)
        lay.addLayout(ms)
        row = QtWidgets.QHBoxLayout()
        row.setSpacing(2)
        self.fader = BusFader(owner, self)
        self.meter = Meter(owner, sides=2 if master else 1)
        row.addWidget(self.fader, 1)
        row.addWidget(self.meter)
        lay.addLayout(row, 1)
        self.level = QtWidgets.QLabel()
        self.level.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(self.level)
        self.fed = CT.dim(QtWidgets.QLabel())
        self.fed.setWordWrap(True)
        self.fed.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(self.fed)
        self.setFixedWidth(118 if master else 88)

    def show_row(self, row, seq):
        self.seq = seq
        self.title = TX.tr("Master") if self.master else row["name"]
        self.name.setText(self.title)
        self.layout_button.setText(row["layout"])
        self.inserts.show_for(seq, self.bus, rows=row["inserts"])
        self.mute.setChecked(row["mute"])
        self.solo.setChecked(row["solo"])
        if self.fader.held is None:
            self.fader.db = V.db_of(row["gain"])
        self.level.setText(V.db_text(self.fader.db))
        self.fader.update()
        names = [str(t) for t in row["tracks"]]
        self.fed.setText(TX.tr("→ Output (stereo)") if self.master else TX.trn("Fed by {n} track → Master", "Fed by {n} tracks → Master", len(names)))

    def send_gain(self):
        self.level.setText(V.db_text(self.fader.db))
        try:
            self.owner.ctx.engine.set_fader(self.seq, V.gain_of(self.fader.db), bus=self.bus, label=TX.tr("Level {strip}", strip=self.title))
        except Exception as ex:  # noqa: BLE001
            self.owner.ctx.say(f"mixer: {ex}")

    def set_bus(self, **kw):
        try:
            self.owner.ctx.engine.set_bus(self.seq, self.bus, **kw)
        except Exception as ex:  # noqa: BLE001
            self.owner.ctx.say(f"mixer: {ex}")

    def choose_layout(self):
        m = M.Menu(self.owner.ctx, "mixer.strip", TX.tr("{panel}: layout", panel=self.title), help="panel/mixer", thing={"bus": self.bus}, parent=self)
        now = self.layout_button.text()
        for name in ("mono", "stereo", "5.1", "7.1"):
            m.command("audio.bus_layout", name, checked=name == now, bus=self.bus, layout=name)
        m.exec(self.layout_button.mapToGlobal(QtCore.QPoint(0, self.layout_button.height())))

    def contextMenuEvent(self, e):
        o = self.owner
        m = M.Menu(o.ctx, "mixer.strip", self.title, help="panel/mixer", thing={"bus": self.bus}, parent=self, own=True)
        sub = m.sub(TX.tr("Layout"))
        for name in ("mono", "stereo", "5.1", "7.1"):
            sub.command("audio.bus_layout", name, checked=name == self.layout_button.text(), bus=self.bus, layout=name)
        IU.chain_entries(m, self.seq, self.bus)
        if not self.master:
            m.sep()
            m.command("audio.remove_bus", bus=self.bus)
        m.exec(e.globalPos())


@registry.panel("mixer", "Audio Mixer")
class Mixer(registry.Panel):

    scrolls = True
    keys = {}

    def build(self):
        self.filling = False
        self.open = False  # a drag's preview transaction
        self.pending = {}  # (target, key) -> value: a drag's last, not yet sent
        self.strips = {}  # track id -> Strip
        self.bus_strips = {}  # bus id -> BusStrip
        self.bus_rows = []  # the sequence's buses as GetBuses has them
        self.master_layout = ""  # the master bus's layout ("stereo", "5.1"...)
        self.panner = None  # a track's surround panner, while it is up
        self.routes = {}  # track id -> the bus it feeds ("": the master)
        self.sequence = 0
        self.clip = 0  # the source clip whose own levels the strips set, if they do
        self.shown = None  # (the monitor followed, its clip, its sequence) as last shown
        self.muted, self.soloed = set(), set()  # track ids, as the sequence's view values have them
        self.frame_was = None
        self.last_tick = time.perf_counter()
        self.send_timer = QtCore.QTimer(singleShot=True, interval=0)
        self.send_timer.timeout.connect(self.send)
        self.follow_timer = QtCore.QTimer(singleShot=True, interval=0)
        self.follow_timer.timeout.connect(self.refresh)
        self.ticker = QtCore.QTimer(interval=TICK_MS)
        self.ticker.timeout.connect(self.tick)
        self.chosen_watch = QtCore.QTimer(interval=200)
        self.chosen_watch.timeout.connect(self.watch_chosen)
        self.chosen_was = None
        self.automation = {}  # the sequence's view value: {"<track id>": mode}
        self.track_keys = {}  # track id -> its own keys, as last shown
        self.marks = (None, None)  # the sequence's In and Out (flicks), for writing
        # A pass the engine is recording (RecordAutomation), as it last said: {"held": {(track, setting)},
        # "moving", "writing": {track ids}, "latched": {track ids}, "asked": when}.
        self.pass_ = None
        self.was_moving = False
        self.reported = {}  # (track, setting) -> the control's value as last told to the engine
        self.curves = K.Curves(self.ctx.engine)  # the tracks' keys' values, for the faders to follow
        self.keys_seen = 0  # counts up when the keys a pass is writing are to be asked again
        self.values_timer = QtCore.QTimer(singleShot=True, interval=0)
        self.values_timer.timeout.connect(self.report)

        root = QtWidgets.QWidget()
        outer = QtWidgets.QVBoxLayout(root)
        outer.setContentsMargins(6, 6, 6, 6)
        self.what = QtWidgets.QLabel()
        self.what.setWordWrap(True)
        outer.addWidget(self.what)
        # The bar: what the Mixer does (a bus added), and the latency its inserts make up.
        bar = QtWidgets.QHBoxLayout()
        bar.setSpacing(self.ctx.theme.size("space_2"))
        self.add_bus = CT.Button(self.ctx, TX.tr("Add bus"), command="audio.add_bus", key=False)
        bar.addWidget(self.add_bus)
        self.latency = CT.dim(QtWidgets.QLabel())
        self.latency.setSizePolicy(QtWidgets.QSizePolicy.Policy.Ignored, QtWidgets.QSizePolicy.Policy.Preferred)
        bar.addWidget(self.latency, 1)
        outer.addLayout(bar)
        # Tracks / Clips in the header (docs/design-guide.md).
        names = {"track": "audio.mixer_tracks", "clip": "audio.mixer_clips"}
        self.mode_seg = CT.Segmented(self.ctx, [("track", TX.tr("Tracks")), ("clip", TX.tr("Clips"))], self.mode(), on_change=lambda m: self.ctx.run(names[m]))
        self.modes = dict(self.mode_seg.buttons)
        for m, b in self.modes.items():
            H.tag(b, names[m])

        body = QtWidgets.QHBoxLayout()
        scroll = QtWidgets.QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        holder = QtWidgets.QWidget()
        self.row = QtWidgets.QHBoxLayout(holder)
        self.row.setContentsMargins(0, 0, 0, 0)
        self.row.setSpacing(3)
        self.row.addStretch(1)
        scroll.setWidget(holder)
        body.addWidget(scroll, 1)

        # The master (docs/compositing-audio-spec.md): its inserts and fader, the mix's meters
        # and loudness.
        self.master_strip = BusStrip(self, "master", master=True)
        self.master = self.master_strip.meter
        self.loud = QtWidgets.QLabel()
        self.loud.setFont(self.ctx.theme.font("mono"))
        self.loud.setToolTip(TX.tr("The mix's loudness (EBU R128): momentary (400 ms), short-term (3 s), "
                             "integrated since playing began, and its highest true peak"))
        self.master_strip.layout().addWidget(self.loud)
        body.addWidget(self.master_strip)
        outer.addLayout(body, 1)
        self.show_loudness(None)
        self.ticker.start()
        self.chosen_watch.start()
        QtCore.QTimer.singleShot(0, self.refresh)
        self.root = root
        return root

    def header(self):
        return self.mode_seg

    def panel_entries(self, m, tid=0):
        """The Mixer's own entries, at the end of a strip's menu and in its ⋯: every
        track's automation, what the Mixer sets, a new bus."""
        if tid >= 0 and self.mode() == "track":
            m.sep()
            every = m.sub(TX.tr("All tracks"))
            for mode in AU.MODES:
                every.command("mixer.automation_all", TX.tr(AU.TITLES[mode]), mode=mode)
        m.sep()
        mode = self.ctx.args.get("mode", "track")
        m.command("audio.mixer_tracks", TX.tr("The Mixer sets the tracks"), checked=mode != "clip")
        m.command("audio.mixer_clips", TX.tr("The Mixer sets the clips"), checked=mode == "clip")

    def more_menu(self, at):
        """⋯, and a right-click between the strips: the Mixer's own."""
        m = M.Menu(self.ctx, "mixer.strip", TX.tr("Audio Mixer"), help="panel/mixer", thing={}, parent=self.ctx._host, own=True)
        m.command("audio.add_bus")
        self.panel_entries(m)
        m.exec(at)
        return True

    def mode(self):
        return self.ctx.args.get("mode", "track")

    # What it shows.

    def side(self):
        """The monitor the mixer follows: the active one, the source only with something in it."""
        st = self.ctx._shell.monitor_states.get("source")
        return "source" if B.STATES.active == "source" and st is not None and st.target else "record"

    def following(self):
        side = self.side()
        return side, self.source_clip(), self.ctx._shell.monitor_states[side].sequence

    def source_clip(self):
        """The source monitor's clip, when the mixer follows it; else 0."""
        st = self.ctx._shell.monitor_states["source"]
        return st.target if self.side() == "source" and not st.sequence else 0

    def clip_tracks(self, clip):
        """The clip's sound tracks as strips show them: [(name, role)]."""
        try:
            ob = self.ctx.engine.object(clip)
        except Exception:  # noqa: BLE001  (gone)
            return [], {}
        props = ob.get("props") or {}
        tracks = [(t["name"], t.get("role")) for t in props.get("editbrain.tracks", []) if t["name"].startswith("A")]
        if not tracks and props.get("editbrain.subclip_of"):
            return self.clip_tracks(int(props["editbrain.subclip_of"]))[0], props.get(SOURCE_LEVELS) or {}
        return tracks, props.get(SOURCE_LEVELS) or {}

    def tracks(self):
        shell = self.ctx._shell
        seq = shell.monitor_states[self.side()].sequence
        tl = C.timeline_panel(shell)
        if tl is not None and tl.sequence == seq and tl.tracks:
            return seq, tl.tracks, tl.selected
        if not seq:
            return 0, [], set()
        try:
            return seq, self.ctx.engine.timeline(seq).get("tracks", []), set()
        except Exception:  # noqa: BLE001  (gone)
            return 0, [], set()

    def refresh(self):
        if self.open or self.pass_ is not None or getattr(self, "closed", False):
            return  # (closed: a refresh asked for before it was made again, its widgets gone)
        seq, tracks, chosen = self.tracks()
        if seq != self.sequence:
            views = self.ctx.engine.view(seq).get(seq, {}) if seq else {}
            self.muted, self.soloed = set(views.get(MUTED) or []), set(views.get(SOLOED) or [])
            self.automation = dict(views.get(AU.AUTOMATION) or {})
            self.marks = (views.get("editbrain.mark_in"), views.get("editbrain.mark_out"))
        self.sequence = seq
        self.clip = self.source_clip()
        self.shown = self.following()
        sound = [t for t in tracks if t["kind"] == "Audio"]
        self.mode_seg.set_value(self.mode())
        self.mode_seg.setEnabled(not self.clip)
        if self.clip:
            self.show_clip(self.clip)
            return
        if not seq:
            self.what.setText(TX.tr("The record monitor's sequence's sound tracks show here."))
        elif self.mode() == "track":
            self.what.setText(TX.tr("Each track's own level and pan: everything on it."))
        else:
            self.what.setText(TX.tr("The level and pan of the clip on each track at the record playhead, or the one chosen there."))
        keep = {t["id"] for t in sound}
        for tid in [k for k in self.strips if k not in keep]:
            self.strips.pop(tid).deleteLater()
        self.show_buses(seq, sound)
        m = self.ctx._shell.monitor_states[self.side()]
        at = m.frame * m.frame_flicks()
        self.filling = True
        try:
            for i, t in enumerate(sound):
                s = self.strips.get(t["id"])
                if s is None:
                    s = self.strips[t["id"]] = Strip(self, t["id"])
                self.row.insertWidget(i, s)
                s.show_monitoring(t["id"] in self.muted, t["id"] in self.soloed)
                s.show_colour((t.get("props") or {}).get("editbrain.color"))
                name = t["label"] if t["name"] == t["label"] else f"{t['label']} {t['name']}"
                s.show_automation(self.automation_mode(t["id"]), self.mode() == "track")
                if self.mode() == "track":
                    props = t.get("props") or {}
                    s.inserts.show_for(t["id"], rows=IU.rows_of(self.ctx.engine, props))
                    s.route.setVisible(True)
                    s.route.setText("→ " + next((b["name"] for b in self.bus_rows if b["id"] == props.get("editbrain.bus")), TX.tr("Master")))
                    self.track_keys[t["id"]] = K.of(props)
                    fed = next((b.get("layout", "") for b in self.bus_rows if b["id"] == props.get("editbrain.bus")), self.master_layout)
                    s.show(name, t["id"], V.db_of(V.number(props, V.GAIN, 1.0)), V.number(props, V.PAN, 0.0), TX.tr("{name}: its own level and pan", name=name),
                           surround=fed if S.is_surround(fed) else "", place=S.place_of(props)[1:])
                    self.ask_keys(at)
                    self.follow_keys(s, at)
                    continue
                picked = [it for it in t["items"] if it["id"] in chosen]
                it = picked[0] if len(picked) == 1 else next((it for it in t["items"] if it["start"] <= at < it["start"] + it["dur"]), None)
                s.route.setVisible(False)
                if it is None:
                    s.inserts.show_for(0, rows=[])
                    s.show(name, 0, 0.0, 0.0, TX.tr("{name}: no clip at the playhead", name=name))
                    continue
                props = it.get("props") or {}
                s.inserts.show_for(it["id"], rows=IU.rows_of(self.ctx.engine, props))
                role = it.get("role")
                default = V.role_pan(role, t)
                s.show(f"{name} {V.ROLE_SHORT.get(role, role)}" if role else name, it["id"], V.db_of(V.number(props, V.GAIN, 1.0)),
                       float(it.get("pan", V.number(props, V.PAN, default))), TX.tr("{name}: this clip's own level and pan ({role})", name=name, role=role) if role else TX.tr("{name}: this clip's own level and pan", name=name),
                       default_pan=default)
            if self.panner is not None and self.panner.isVisible() and not self.panner.pad.held and self.panner.strip in self.strips.values():
                self.panner.fill()
            if self.mode() == "clip":  # once every strip has its item: a pair's strips joined
                for s in self.strips.values():
                    s.pair(bool(s.target) and len(self.partners(s.target)) > 1)
        finally:
            self.filling = False

    def show_buses(self, seq, sound):
        """The sequence's buses as strips after its tracks', the master's inserts and fader,
        and what each track feeds."""
        try:
            got = self.ctx.engine.buses(seq) if seq else None
            lat = self.ctx.engine.latency(seq) if seq else None
        except Exception:  # noqa: BLE001  (gone)
            got, lat = None, None
        self.bus_rows = got["buses"] if got else []
        self.master_layout = (got["master"].get("layout") or "") if got else ""
        self.routes = {t["id"]: (t.get("props") or {}).get("editbrain.bus", "") for t in sound}
        shown = self.mode() == "track" and not self.clip
        keep = {b["id"] for b in self.bus_rows} if shown else set()
        for bid in [k for k in self.bus_strips if k not in keep]:
            self.bus_strips.pop(bid).deleteLater()
        if shown:
            for j, b in enumerate(self.bus_rows):
                st = self.bus_strips.get(b["id"])
                if st is None:
                    st = self.bus_strips[b["id"]] = BusStrip(self, b["id"])
                self.row.insertWidget(len(sound) + j, st)
                st.show_row(b, seq)
        if got:
            self.master_strip.show_row(got["master"], seq)
        self.master_strip.inserts.setVisible(bool(got) and shown)
        self.master_strip.fader.setEnabled(bool(got) and shown)
        self.master_strip.layout_button.setVisible(bool(got) and shown)
        self.add_bus.setEnabled(bool(seq) and not self.clip)
        most = max([t["latency"] + t["items"] for t in (lat or {}).get("tracks", [])] + [b["latency"] for b in (lat or {}).get("buses", [])] + [0])
        self.latency.setText(TX.tr("Inserts' latency up to {samples} samples, made up: nothing held back", samples=most) if most else "")

    def show_clip(self, clip):
        """A strip for each of the source clip's sound tracks, its own level and pan."""
        tracks, levels = self.clip_tracks(clip)
        self.show_buses(0, [])  # a clip's own levels: no buses, no inserts
        self.what.setText(TX.tr("The source clip's own level and pan for each sound track: played so, and cut in so from now on."))
        keep = {-(n + 1) for n in range(len(tracks))}  # strips of a clip: -1 for its first sound track
        for tid in [k for k in self.strips if k not in keep]:
            self.strips.pop(tid).deleteLater()
        self.filling = True
        try:
            for n, (name, role) in enumerate(tracks):
                key = -(n + 1)
                s = self.strips.get(key)
                if s is None:
                    s = self.strips[key] = Strip(self, key)
                self.row.insertWidget(n, s)
                s.name_of = name
                s.inserts.setVisible(False)
                s.route.setVisible(False)
                for b in (s.mute, s.solo):
                    b.setEnabled(False)
                s.show_automation(AU.DEFAULT, False)
                s.show_monitoring(False, False)
                own = levels.get(name) or {}
                default = V.role_pan(role, {})
                s.show(f"{name} {V.ROLE_SHORT.get(role, role)}" if role else name, clip, V.db_of(V.number(own, "gain", 1.0)),
                       V.number(own, "pan", default), TX.tr("{name}: the clip's own level and pan, for cuts made from now on", name=name), default_pan=default)
        finally:
            self.filling = False

    def watch_chosen(self):
        if self.mode() != "clip":
            return
        tl = C.timeline_panel(self.ctx._shell)
        chosen = frozenset(tl.selected) if tl is not None else None
        if chosen != self.chosen_was:
            self.chosen_was = chosen
            self.follow_timer.start()

    def show_loudness(self, m):
        def f(v):
            return "  -inf" if v is None or v == -math.inf else f"{v:6.1f}"
        if m is None or not m.sounding:
            self.loud.setText(f"M {f(None)}\nS {f(None)}\nI {f(None)}\nTP{f(None)}")
            return
        self.loud.setText(f"M {f(m.momentary)}\nS {f(m.short_term)}\nI {f(m.integrated)}\nTP{f(m.true_peak)}")

    def tick(self):
        now = time.perf_counter()
        dt, self.last_tick = now - self.last_tick, now
        if not self.root.isVisible() or self.ctx.engine is None:
            return
        try:
            m = self.ctx.engine.meters()
        except Exception:  # noqa: BLE001  (no engine, or gone)
            return
        peaks = {t.track: t.peak for t in m.tracks}
        order = [t.peak for t in m.tracks]  # a clip's: its own sound tracks in order
        for tid, s in self.strips.items():
            s.meter.feed([order[-tid - 1] if tid < 0 and -tid - 1 < len(order) else peaks.get(tid, 0.0)], dt, now)
        buses = {b.bus: b.peak for b in m.buses}
        for bid, s in self.bus_strips.items():
            s.meter.feed([buses.get(bid, 0.0)], dt, now)
        self.master.feed([m.master_left, m.master_right], dt, now)
        self.show_loudness(m)
        self.automate()

    # Changing it.

    def begin(self, strip, label, group=None):
        if self.automatable(strip):
            # What the control held writes: a fader its level, a pan its pan, a surround
            # track's pad its pan and depth together, the panner's sliders theirs. The
            # engine says whether it writes keys (its track's mode, playing or not).
            names = {"Pan": ("pan", "pan_depth") if strip.surround else ("pan",), "Center": ("pan_center",), "LFE send": ("lfe",)}.get(label, ("level",))
            if self.touch([(strip, name) for name in names]):
                self.touch([(s, name) for name in names for s, _ in (group or []) if s is not strip and self.automatable(s) and (name in ("level", "pan") or s.surround)])
                return
        if (self.mode() == "track" and not self.clip and strip.track > 0 and self.side() == "record"
                and self.ctx._shell.monitor_states["record"].moving and self.automation_mode(strip.track) == "read"):
            # Playing on Read: the move sets the track's one level, recording nothing; said.
            self.ctx.say(TX.tr("{track} is on Read: choose Touch, Latch or Write on its strip to record keyframes", track=strip.name.text()))
        if self.open or not strip.target:
            return
        self.ctx.engine.begin(f"{label} {strip.name.text()}", preview=True)
        self.open = True

    def finish(self):
        if self.pass_ is not None and self.pass_["held"]:
            self.let_go()
            return
        self.send()
        if self.open:
            self.open = False
            try:
                self.ctx.engine.commit()
            except Exception as ex:  # noqa: BLE001
                self.ctx.say(f"mixer: {ex}")
            self.refresh()

    def partners(self, item):
        """The items placed with a clip-mode strip's item that the strips show (a stereo
        pair's two sides), it among them; [item] when none."""
        tl = C.timeline_panel(self.ctx._shell)
        if tl is None:
            return [item]
        hit = next(((t, it) for t in tl.tracks for it in t["items"] if it["id"] == item), None)
        if hit is None:
            return [item]
        shown = {s.target for s in self.strips.values()}
        return [o["id"] for o in tl.with_linked(*hit) if o["id"] in shown and (o.get("role") or o["id"] == item)]

    @registry.panel_action("mixer.reset_level", "Reset a strip's level to 0 dB")
    def reset_level(self, track=0, alone=False):
        """A strip's level (and its stereo pair's, unless alone) back to 0 dB, one undo
        step; as a double-click on its fader (Alt: that strip alone)."""
        s = self.strips.get(int(track))
        if s is None or not s.target:
            return
        group = self.group(s, alone)
        self.change_by(group, -group[0][1], label="Level 0 dB")

    @registry.panel_action("mixer.reset_pan", "Reset a strip's pan")
    def reset_pan(self, track=0, alone=False):
        """A strip's pan (and its stereo pair's, unless alone) back to where it plays
        with none of its own, one undo step; as a double-click on its pan (Alt: alone).
        A track in a surround mix comes back to the front too (its Center and LFE send
        are left)."""
        st = self.strips.get(int(track))
        if st is None or not st.target:
            return
        for s, _ in self.group(st, alone, pan=True):
            self.put(s, pan=s.default_pan)
            if s.surround:
                self.pending[(s.target, S.DEPTH)] = None
                s.place = (s.default_pan, 0.0, s.place[2], s.place[3])
                s.show_where()
        self.change_by([], 0, label=TX.tr("Pan"))

    def place(self, strip, pan=None, depth=None, center=None, lfe=None):
        """Where a strip's track sits in a surround mix, those given (pan -1 to 1, the
        rest 0 to 1): within a drag the last is sent as the loop comes round, else at
        once as one undo step."""
        if self.filling or not strip.target:
            return
        at = list(strip.place)
        # Written as automation (its control held on an automating strip): the pass takes
        # the values from the strip as it goes; nothing is set on the track itself.
        writing = self.pass_ is not None and any(h[0] == strip.track for h in self.pass_["held"])
        if pan is not None:
            at[0] = round(max(-1.0, min(1.0, pan)), 3)
            self.put(strip, pan=at[0])
        for i, (key, v) in enumerate(((S.DEPTH, depth), (S.CENTER, center), (S.LFE, lfe)), 1):
            if v is not None:
                at[i] = round(max(0.0, min(1.0, v)), 3)
                if not writing:
                    self.pending[(strip.target, key)] = at[i] or None
        strip.place = tuple(at)
        strip.show_where()
        if self.panner is not None and self.panner.strip is strip and not self.panner.pad.held:
            self.panner.pad.show_place(at[0], at[1])
        if self.pass_ is not None and self.pass_["held"]:
            self.values_timer.start()
            return
        self.flush(TX.tr("Pan"))

    @registry.panel_action("mixer.surround_panner", "Surround panner…")
    def surround_panner(self, track=0):
        """A track's surround panner, for a track that feeds a 5.1 or 7.1 bus (Tracks):
        the pad at a size to work on, how much comes from the center speaker, the send
        to the LFE, and the speakers lit by where the sound is. As a click on the words
        over the strip's pad."""
        st = self.strips.get(int(track))
        if st is None or not st.target or not st.surround:
            self.ctx.say(TX.tr("The surround panner is for a track that feeds a 5.1 or 7.1 bus: set the master's or a bus's layout on its strip"))
            return
        self.panner = S.Panner(self, st)
        self.panner.move(st.mapToGlobal(QtCore.QPoint(st.width(), 0)))
        self.panner.show()

    def group(self, strip, alone=False, pan=False):
        """The strips a level (or `pan`) change on `strip` moves, each with its value now
        (dB, the bottom for -inf; or pan), `strip` first: every strip on a selected track
        when its own track is selected, and in Clips its stereo pair's other side; with
        `alone` (Alt), it alone."""
        def now(s):
            return s.pan.pan if pan else s.fader.db if s.fader.db > -math.inf else V.BOTTOM_DB
        out = [strip]
        if not alone and strip.track > 0:  # a source clip's strips move one at a time
            tl = C.timeline_panel(self.ctx._shell)
            off = tl.tracks_off if tl is not None else set()
            if strip.track not in off:
                out += [s for s in self.strips.values() if s is not strip and s.target and s.track not in off]
            if self.mode() == "clip" and strip.target:
                pair = set(self.partners(strip.target))
                out += [s for s in self.strips.values() if s.target in pair and s not in out]
        return [(s, now(s)) for s in out]

    def change_by(self, group, by, label=None, pan=False):
        """Each strip of `group` (as `group` gives it) set `by` (dB, or pan) from its value
        then."""
        for s, v in group:
            if pan:
                self.put(s, pan=round(max(-1.0, min(1.0, v + by)), 3))
            else:
                self.put(s, level=v + by)
        if self.pass_ is not None and self.pass_["held"]:
            return  # writing automation: the pass sends it
        self.flush(label)

    def flush(self, label=None):
        """What the strips were set to, sent: within a drag as the loop comes round, else
        at once as one undo step named `label`."""
        if self.open:
            self.send_timer.start()
        else:
            self.label = label or TX.tr("Level")
            self.send()
            self.refresh()

    def change(self, strip, level=None, pan=None, label=None):
        """Set a strip's level (dB) or pan: within a drag the last is sent as the loop
        comes round, else at once as one undo step."""
        if self.put(strip, level, pan):
            self.flush(label)

    def put(self, strip, level=None, pan=None):
        """A strip shown at a level (dB) or pan, and that kept to send (flush). False when
        there is nothing to send: the strip has no target, or a pass is writing it as
        automation and takes the value from the strip."""
        if self.filling or not strip.target:
            return False
        if self.pass_ is not None and any(h[0] == strip.track for h in self.pass_["held"]):
            if level is not None:
                level = max(V.BOTTOM_DB, min(V.TOP_DB, level))
                strip.fader.db = level if level > V.BOTTOM_DB else -math.inf
                was, self.filling = self.filling, True
                strip.number.setValue(level)
                self.filling = was
                strip.fader.update()
            if pan is not None:
                strip.pan.pan = pan
                strip.pan_text.setText(V.pan_text(pan))
                strip.pan.update()
            self.values_timer.start()  # the pass takes it: the engine is told where the control is
            return False
        gain_key, pan_key = (("src", strip.name_of, "gain"), ("src", strip.name_of, "pan")) if strip.track < 0 else (V.GAIN, V.PAN)
        if level is not None:
            level = max(V.BOTTOM_DB, min(V.TOP_DB, level))
            strip.fader.db = level if level > V.BOTTOM_DB else -math.inf
            gain = V.gain_of(level)
            self.pending[(strip.target, gain_key)] = None if abs(gain - 1.0) < 1e-6 else gain
            was, self.filling = self.filling, True
            strip.number.setValue(level)
            self.filling = was
            strip.fader.update()
        if pan is not None:
            strip.pan.pan = pan
            self.pending[(strip.target, pan_key)] = None if pan == strip.default_pan else pan
            strip.pan_text.setText(V.pan_text(pan))
            strip.pan.update()
        return True

    def send(self):
        """What is pending set by one command (SetProperties): a track's or an item's
        level and pan, and a source clip's track's as a member of its source levels;
        within a drag, into its preview."""
        if not self.pending:
            return
        changes = [(t, SOURCE_LEVELS, v, [k[1], k[2]]) if isinstance(k, tuple) else (t, k, v) for (t, k), v in self.pending.items()]
        self.pending = {}
        try:
            V.set_levels(self.ctx.engine, changes, getattr(self, "label", "Level"))
        except Exception as ex:  # noqa: BLE001  (refused: said, shown as it is)
            self.ctx.say(f"mixer: {ex}")

    def on_event(self, event):
        if event.HasField("transport"):
            t = event.transport
            side = self.side()
            if self.following() != self.shown:
                self.follow_timer.start()  # the active monitor, or what it shows, changed
            if t.monitor != (2 if side == "source" else 1):
                return
            if self.clip:
                return
            seq = t.sequence if t.session_open else 0
            if seq != self.sequence:
                self.follow_timer.start()
            elif self.mode() == "clip" and not (t.session_open and t.motion_num != 0) and (seq, t.frame) != self.frame_was:
                self.frame_was = (seq, t.frame)
                self.follow_timer.start()
        elif event.HasField("project"):
            if not self.open:
                self.follow_timer.start()
        elif event.HasField("view") and event.view.target == self.sequence and event.view.key == AU.AUTOMATION:
            v = event.view
            self.automation = {} if v.removed else dict(json.loads(v.value_json) or {})
            self.follow_timer.start()
        elif event.HasField("view") and event.view.target == self.sequence and event.view.key in ("editbrain.mark_in", "editbrain.mark_out"):
            v = event.view
            val = None if v.removed else json.loads(v.value_json)
            self.marks = (val, self.marks[1]) if v.key == "editbrain.mark_in" else (self.marks[0], val)
        elif event.HasField("view") and event.view.target == self.sequence and event.view.key in (MUTED, SOLOED):
            v = event.view
            ids = set() if v.removed else set(json.loads(v.value_json) or [])
            if v.key == MUTED:
                self.muted = ids
            else:
                self.soloed = ids
            for tid, s in self.strips.items():
                s.show_monitoring(tid in self.muted, tid in self.soloed)

    # Automation (automation.py).

    def automation_mode(self, track):
        return AU.mode_of({AU.AUTOMATION: self.automation}, track)

    def automatable(self, strip):
        """Whether a strip's fader and pan may write its track's keys rather than its
        level: Tracks, a sequence's track, the record monitor's. Whether they do is the
        engine's to say when one is held (its mode, playing or not, keys there already)."""
        return self.mode() == "track" and not self.clip and strip.track > 0 and self.side() == "record"

    @registry.panel_action("mixer.automation", "Choose a track's automation mode")
    def set_automation(self, track=0, mode="read"):
        """A sound track's automation mode (Off, Read, Touch, Latch, Write), kept with the
        sequence as mute is, not an undo step."""
        if not self.sequence or mode not in AU.MODES or int(track) <= 0:
            return
        modes = dict(self.automation)
        modes[str(int(track))] = mode
        self.save_automation(modes)

    @registry.panel_action("mixer.automation_all", "Set every track's automation mode")
    def set_automation_all(self, mode="read"):
        """Every sound track of the sequence to one automation mode, as after a mix pass
        (All tracks: Read)."""
        if not self.sequence or mode not in AU.MODES:
            return
        self.save_automation({str(tid): mode for tid in self.strips if tid > 0})

    def save_automation(self, modes):
        modes = {k: v for k, v in modes.items() if v != AU.DEFAULT}
        try:
            self.ctx.engine.set_view(self.sequence, AU.AUTOMATION, modes or None, remove=not modes)
        except Exception as e:  # noqa: BLE001
            self.ctx.say(f"mixer: {e}")
            return
        self.automation = modes
        for tid, s in self.strips.items():
            s.show_automation(self.automation_mode(tid), self.mode() == "track" and tid > 0)

    def playhead(self):
        m = self.ctx._shell.monitor_states["record"]
        return m.frame * m.frame_flicks()

    def key_names(self, strip):
        """The settings of a strip's track whose keys its controls follow."""
        return ("level", *S.KEYED) if strip.surround else ("level", "pan")

    def ask_keys(self, at):
        """The tracks' keys' values at the playhead and for the two seconds after it, asked
        of the engine in one query when not known (as the keys are now, a pass's too)."""
        step = self.ctx._shell.monitor_states["record"].frame_flicks()
        ahead = [at + k * step for k in range(1, 49)]
        wants = []
        for tid, s in self.strips.items():
            keys = self.track_keys.get(tid) or {}
            if tid <= 0 or not (keys or self.pass_ is not None):
                continue
            sig = repr((keys, self.keys_seen))
            wants += [(tid, name, sig, step, [at], ahead) for name in self.key_names(s) if name in keys or self.pass_ is not None]
        self.curves.fill(wants)

    def key_value(self, track, name, at):
        """A track's setting where its keys have it at `at`; None with no keys of it."""
        if self.pass_ is None and name not in (self.track_keys.get(track) or {}):
            return None
        e = self.curves.kept.get((track, name))
        return self.curves.value(track, name, at) if e and e["keyed"] else None

    def follow_keys(self, strip, at):
        """A strip's fader and pan where its track's keys have them at `at` (Read, and
        Touch and Latch while not held), unless being written."""
        if self.automation_mode(strip.track) == "off":
            return
        if self.pass_ is not None and (strip.track in self.pass_["writing"] or strip.track in self.pass_["latched"]):
            return  # being written, or latched before the In: it stays where it was left
        if strip.surround:  # its place where its keys have it: the pad, the words, the panner
            place = list(strip.place)
            for i, name in enumerate(S.KEYED):
                v = self.key_value(strip.track, name, at)
                if v is not None:
                    place[i] = max(-1.0 if i == 0 else 0.0, min(1.0, v[0]))
            if tuple(place) != strip.place:
                strip.place = tuple(place)
                strip.show_where()
                if self.panner is not None and self.panner.strip is strip and self.panner.isVisible() and not self.panner.pad.held:
                    self.panner.fill()
        level, pan = self.key_value(strip.track, "level", at), self.key_value(strip.track, "pan", at)
        if level is not None:
            db = level[0]
            strip.fader.db = db if db > V.BOTTOM_DB else -math.inf
            was, self.filling = self.filling, True  # within a refresh it stays set: the strips after this one are still being filled
            strip.number.setValue(max(V.BOTTOM_DB, min(V.TOP_DB, db)))
            self.filling = was
            strip.fader.update()
        if pan is not None:
            strip.pan.pan = max(-1.0, min(1.0, pan[0]))
            strip.pan_text.setText(V.pan_text(strip.pan.pan))
            strip.pan.update()

    def value_of(self, strip, name):
        if name in S.KEYED[1:]:
            return strip.place[S.KEYED.index(name)]
        if name == "pan":
            return strip.pan.pan
        return strip.fader.db if strip.fader.db > V.BOTTOM_DB else AU.SILENT_DB

    def record(self, step, controls=()):
        """A step of the pass asked of the engine (RecordAutomation); its reply, the pass
        taken as it says. None if refused (said)."""
        try:
            got = self.ctx.engine.record_automation(step, controls, self.sequence)
        except Exception as e:  # noqa: BLE001  (refused: a locked track, say)
            self.ctx.say(f"mixer: {e}")
            try:
                got = self.ctx.engine.automation_pass()
            except Exception:  # noqa: BLE001  (gone)
                return None
            self.take_pass(got)
            return None
        self.reported.update({(c[0], c[1]): c[2] for c in controls if len(c) > 2})
        self.take_pass(got)
        return got

    def take_pass(self, got):
        """The pass as the engine has it now; one that is over shows as the project has it."""
        if got.get("said"):
            self.ctx.say(f"mixer: {got['said']}")
        was = self.pass_
        self.keys_seen += 1
        if not got.get("pass"):
            self.pass_ = None
            if was is not None:
                self.reported = {}
                self.refresh()
            return
        self.pass_ = {"held": {tuple(h) for h in got["held"]}, "moving": got["moving"], "writing": {t for t, _ in got["writing"]},
                      "latched": {t for t, _ in got["latched"]}, "asked": time.perf_counter()}

    def touch(self, asked):
        """Controls held, [(strip, setting)]: those the engine writes as automation (Touch
        and Latch begin at the playhead, Write writes already; stopped, a move will set the
        key there). The rest set their track's one level."""
        if not asked:
            return []
        got = self.record("touch", [(s.track, name, self.value_of(s, name)) for s, name in asked])
        if got is None or not got.get("pass"):
            return []
        wrote = [(s, name) for s, name in asked if (s.track, name) in self.pass_["held"]]
        if wrote and got["moving"] and got.get("outside"):
            self.ctx.say(TX.tr("Automation records between In and Out only ({marks}): it begins at the In", marks=self.marks_text()) if got["outside"] == "before_in"
                         else TX.tr("Automation records between In and Out only ({marks}): past the Out, nothing is written", marks=self.marks_text()))
        return wrote

    def marks_text(self):
        m = self.ctx._shell.monitor_states["record"]
        f = m.frame_flicks()
        a, b = self.marks
        return f"{m.timecode(a // f) if a is not None else 'the start'} to {m.timecode(b // f) if b is not None else 'the end'}"

    def report(self):
        """Where the held controls are, told to the engine when they have moved."""
        if self.pass_ is None:
            return
        news = [(tid, name, v) for tid, name in sorted(self.pass_["held"]) if tid in self.strips
                and (v := self.value_of(self.strips[tid], name)) != self.reported.get((tid, name))]
        if news:
            self.record("values", news)

    def let_go(self):
        """The control let go: Touch's stretch ends, gliding back; Latch's writes on;
        stopped, the pass (one key at the playhead) is made."""
        self.values_timer.stop()
        if self.pass_ is not None:
            # Let go where they are: each held control named with its value (every one held).
            self.record("release", [(tid, name, self.value_of(self.strips[tid], name)) for tid, name in sorted(self.pass_["held"]) if tid in self.strips])

    def automate(self):
        """Each tick: faders follow their keys; while playing, the engine is told where
        the controls of tracks in Write are (it writes them, held or not) and asked how
        the pass stands; playback stopping ends the pass, one undo step."""
        if self.mode() != "track" or self.clip or self.side() != "record" or not self.sequence:
            return
        moving = self.ctx._shell.monitor_states["record"].moving
        at = self.playhead()
        if moving:
            news = [(tid, name, v) for tid, st in self.strips.items() if tid > 0 and self.automation_mode(tid) == "write" for name in self.key_names(st)
                    if (v := self.value_of(st, name)) != self.reported.get((tid, name))]
            if news:
                self.record("values", news)
        if not moving and self.was_moving:
            self.reported = {}
            if self.pass_ is not None and self.pass_["moving"]:
                self.record("end")  # the engine makes it when playback stops: here it is asked for, whichever is first
        self.was_moving = moving
        if self.pass_ is not None and moving and time.perf_counter() - self.pass_["asked"] > 0.1:
            try:
                self.take_pass(self.ctx.engine.automation_pass())
            except Exception:  # noqa: BLE001  (gone)
                pass
        self.ask_keys(at)
        for tid, s in self.strips.items():
            panner_held = self.panner is not None and self.panner.strip is s and self.panner.isVisible() and (self.panner.pad.held is not None or self.panner.holding)
            if tid > 0 and not (s.fader.held or s.pan.held or s.pad.held is not None or panner_held):
                self.follow_keys(s, at)

    def monitoring(self, track, muted=None, soloed=None):
        """Mute or solo a track from its strip (kept with the sequence, not an undo step)."""
        if not self.sequence:
            return
        try:
            self.ctx.engine.set_track_monitoring(self.sequence, track, muted=muted, soloed=soloed)
        except Exception as e:  # noqa: BLE001
            self.ctx.say(f"mixer: {e}")

    def close(self):
        self.ticker.stop()
        self.chosen_watch.stop()
        self.follow_timer.stop()
        self.finish()
        self.send_timer.stop()
        self.closed = True
