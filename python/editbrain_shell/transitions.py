"""Transitions at cuts: Quick Transition (\\), the transition box (Shift+\\), the palette's
kinds, and the defaults kept as preferences.

A transition goes on the cut nearest the record monitor's playhead, on every chosen
track with a cut there: picture tracks get the picture default, sound tracks a sound
dissolve of the sound default (6 frames, equal power), all as one undo step. The engine
finds the cut and knows the defaults (TransitionAtCut, GetNearestCut,
GetTransitionDefaults) and fits each to the media's handles; one that had to be
shortened is said in a tip, by how much and why.
"""

from PySide6 import QtCore, QtGui, QtWidgets

from editbrain import text as TX

from .actions import FLICKS, action

KINDS = {
    "dissolve": TX.tr_later("Dissolve"),
    "dip_black": TX.tr_later("Dip to black"),
    "dip_white": TX.tr_later("Dip to white"),
    "wipe_left": TX.tr_later("Wipe left"),
    "wipe_right": TX.tr_later("Wipe right"),
    "wipe_up": TX.tr_later("Wipe up"),
    "wipe_down": TX.tr_later("Wipe down"),
}
ABOUT = {  # kind: its command's help
    "dissolve": TX.tr_later("A dissolve of the default length on the cut nearest the record monitor's playhead, on the selected picture tracks (and a sound dissolve on the selected sound tracks), as one undo step; shortened to the media's handles if it must be."),
    "dip_black": TX.tr_later("A dip to black of the default length on the cut nearest the record monitor's playhead, on the selected picture tracks, as one undo step; shortened to the media's handles if it must be."),
    "dip_white": TX.tr_later("A dip to white of the default length on the cut nearest the record monitor's playhead, on the selected picture tracks, as one undo step; shortened to the media's handles if it must be."),
    "wipe_left": TX.tr_later("A wipe left of the default length on the cut nearest the record monitor's playhead, on the selected picture tracks, as one undo step; shortened to the media's handles if it must be."),
    "wipe_right": TX.tr_later("A wipe right of the default length on the cut nearest the record monitor's playhead, on the selected picture tracks, as one undo step; shortened to the media's handles if it must be."),
    "wipe_up": TX.tr_later("A wipe up of the default length on the cut nearest the record monitor's playhead, on the selected picture tracks, as one undo step; shortened to the media's handles if it must be."),
    "wipe_down": TX.tr_later("A wipe down of the default length on the cut nearest the record monitor's playhead, on the selected picture tracks, as one undo step; shortened to the media's handles if it must be."),
}
ALIGNS = {"centre": TX.tr_later("Centered on the cut"), "start": TX.tr_later("Starting at the cut"), "end": TX.tr_later("Ending at the cut")}
CURVES = {"equal_power": TX.tr_later("Equal power"), "linear": TX.tr_later("Linear")}  # a sound dissolve's
# The lengths offered: (label, seconds) or (label, frames). The engine counts them in frames.
PICTURE_LENGTHS = [(TX.tr_later("1 s"), {"seconds": 1}), (TX.tr_later("1.5 s"), {"seconds": 1.5}), (TX.tr_later("2 s"), {"seconds": 2}),
                   (TX.tr_later("3 s"), {"seconds": 3}), (TX.tr_later("5 s"), {"seconds": 5})]
SOUND_LENGTHS = [(TX.tr_later("6 fr"), {"frames": 6}), (TX.tr_later("1 s"), {"seconds": 1}), (TX.tr_later("2 s"), {"seconds": 2}),
                 (TX.tr_later("3 s"), {"seconds": 3}), (TX.tr_later("5 s"), {"seconds": 5})]
DEFAULTS = "transitions.defaults"  # preference: {"kind", "align", "picture": length, "sound": length, "curve"}
PARTS = ("kind", "align", "picture", "sound", "curve")  # what the preference holds


def defaults(e, rate=(24, 1), lengths=()):
    """What Quick Transition puts on a cut, as the engine has it: {"kind", "align",
    "picture": length, "sound": length, "curve"}, with "picture_frames" and
    "sound_frames" at `rate`, and "frames": each of `lengths` in frames at `rate`."""
    return e.transition_defaults(rate, lengths)


def keep_defaults(e, d):
    """The defaults kept as the preference holds them."""
    e.set_preference(DEFAULTS, {k: d[k] for k in PARTS})


def name_of(row, sound):
    """A transition's name as the timeline and tips say it."""
    name = TX.tr(KINDS[row["kind"]]) if row["kind"] in KINDS else row["kind"]
    curve = TX.tr(CURVES[row.get('curve')]).lower() if row.get('curve') in CURVES else ""
    return f"{name} ({curve})" if sound else name


def shortened(rows, rate, what):
    """The tip for the most shortened of `rows`, or None."""
    short = [r for r in rows if r["shortened"]]
    if not short:
        return None
    r = min(short, key=lambda r: r["before"] + r["after"])
    got = r["before"] + r["after"]
    what = TX.tr(what)
    if r.get("edge"):
        return TX.tr("{what} shortened to {length}: it plays inside the item, which leaves no more room", what=what, length=length_label(got, rate)) if got else \
            TX.tr("{what} shortened to nothing: it plays inside the item, which leaves no more room", what=what)
    if got:
        return TX.tr("{what} shortened to {length}: the media runs {before} frames before the cut and {after} after it", what=what, length=length_label(got, rate), before=r['before'], after=r['after'])
    return TX.tr("{what} shortened to nothing: the media runs {before} frames before the cut and {after} after it", what=what, before=r['before'], after=r['after'])


def length_label(frames, rate):
    fps = rate[0] / rate[1]
    s = frames / fps
    return f"{frames} frames ({s:.2f} s)" if abs(s - round(s, 1)) > 1e-6 else f"{frames} frames ({s:g} s)"


def put(ctx, kind=None, remove=False):
    """A transition (else the defaults) on the cut nearest the playhead on the chosen
    tracks, or none there, as one undo step (the engine's TransitionAtCut): picture
    tracks get `kind`, sound tracks a dissolve (none for another kind). The rows the
    engine answers with."""
    if kind is not None and kind not in KINDS:
        raise RuntimeError(TX.tr("no transition {kind}", kind=repr(kind)))
    r = ctx.engine.transition_at_cut(kind=kind or "", remove=remove)
    rate = tuple(r["rate"])
    said = [t for t in (shortened(r["picture"], rate, KINDS[r["kind"]]), shortened(r["sound"], rate, TX.tr_later("Sound dissolve"))) if t]
    if said:
        ctx.shell.show_tip("; ".join(said))
    return r["picture"] + r["sound"]


@action("transition.quick", "Quick transition: the default at the nearest cut")
def quick(ctx):
    """The quick transition: the default transition on the cut nearest the record
    monitor's playhead, on every selected track with a cut there, as one undo step:
    picture tracks a dissolve of 1 s, centered, sound tracks an equal-power dissolve of 6
    frames, unless changed. If the clips' media does not reach far enough past the cut,
    it is shortened to what there is, and a tip says so. Nearer an item's start or end
    with nothing against it (a title alone on its track, the first or last shot), the
    item fades in or out there instead: over what is below it, from or to black on the
    bottom track, from or to silence on sound, inside the item (no handles needed)."""
    put(ctx)


@action("transition.remove", "Remove the transition at the nearest cut")
def remove(ctx):
    """Take the transitions off the cut nearest the record monitor's playhead, on the
    selected tracks, as one undo step."""
    put(ctx, remove=True)


def _kind_action(kind, title):
    def run(ctx):
        put(ctx, kind=kind)
    run.__doc__ = ABOUT[kind]
    action(f"transition.{kind}", lambda: TX.tr("Transition: {kind}", kind=TX.tr(title)))(run)


for _kind, _title in KINDS.items():
    _kind_action(_kind, _title)


@action("transition.box", "Transition…")
def box(ctx, at=None, track=None):
    """The transition box at the cut nearest the record monitor's playhead (or the one
    chosen on the timeline): its kind, its length (the usual lengths, or exact frames)
    and where it sits on the cut, applied to the selected picture tracks, or with none
    of those the sound tracks (a dissolve, with its curve); it shows the transition
    already there, if there is one. Remove takes it off; Make default keeps the kind,
    length, alignment and curve for Quick Transition."""
    e = ctx.engine
    near = e.nearest_cut()
    seq, rate, cut = near["sequence"], tuple(near["rate"]), near["at"]
    by_id = {t["id"]: t for t in e.timeline(seq, end=-1)["tracks"]}
    tracks = [by_id[t] for t in near["picture"] or near["sound"] if t in by_id]
    if at is not None:
        cut = at
        if track is not None:
            tracks = [by_id[track]] if track in by_id else []
    if not tracks:
        raise RuntimeError(TX.tr("no cut on the selected tracks"))
    ids = {t["id"] for t in tracks}

    def here(rows):
        return [r for r in rows if r["track"] in ids and r["cut"] * FLICKS * rate[1] // rate[0] == cut]

    # Answered at once; waited for only when this cut's own transition may be one of
    # those left out because its sound file is still being opened.
    so_far, opening = e.transitions_so_far(seq)
    rows = here(so_far)
    if not rows and opening:
        rows = here(e.transitions(seq))
    TransitionBox(ctx, seq, rate, cut, tracks, rows[0] if rows else None).show_near()


class TransitionBox(QtWidgets.QFrame):
    """A small box beside the mouse: kind, length, alignment (and a sound dissolve's
    curve); Apply, Remove, Make default.

    A child of the window, not a popup window of its own (one costs 80 ms and more to
    show while the engine presents into the monitors), kept clear of the monitors' pictures
    as a tip is; Esc or a click outside it closes it. Its fields take every key while
    they have the focus, the keymap none."""

    def __init__(self, ctx, seq, rate, cut, tracks, now):
        win = ctx.shell.windows[0]
        for old in win.findChildren(TransitionBox):
            old.close()
        super().__init__(win)
        self.setAttribute(QtCore.Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setAutoFillBackground(True)
        self.setFrameShape(QtWidgets.QFrame.Shape.StyledPanel)
        self.setObjectName("transition_box")
        self.ctx, self.seq, self.rate, self.cut, self.tracks = ctx, seq, rate, cut, tracks
        self.sound = tracks[0]["kind"] == "Audio"
        self.lengths = SOUND_LENGTHS if self.sound else PICTURE_LENGTHS
        d = defaults(ctx.engine, rate, [length for _, length in self.lengths])
        self.counted = d["frames"]  # each offered length in frames at this rate, as the engine counts it
        g = QtWidgets.QGridLayout(self)
        names = ", ".join(t["name"] for t in tracks)
        g.addWidget(QtWidgets.QLabel(TX.tr("<b>Transition</b> on {tracks} at {timecode}", tracks=names, timecode=self.timecode())), 0, 0, 1, 6)
        self.kind = QtWidgets.QComboBox()
        for k, title in (KINDS if not self.sound else {"dissolve": KINDS["dissolve"]}).items():
            self.kind.addItem(TX.tr(title), k)
        self.kind.setCurrentIndex(max(0, self.kind.findData(now["kind"] if now else d["kind"])))
        g.addWidget(QtWidgets.QLabel(TX.tr("Kind")), 1, 0)
        g.addWidget(self.kind, 1, 1, 1, 5)
        g.addWidget(QtWidgets.QLabel(TX.tr("Length")), 2, 0)
        self.frames = QtWidgets.QSpinBox(minimum=1, maximum=100000, suffix=" frames")
        self.frames.setValue(now["frames"] if now else d["sound_frames" if self.sound else "picture_frames"])
        for i, (label, _length) in enumerate(self.lengths):
            b = QtWidgets.QToolButton(text=label)
            b.setObjectName(f"length_{label}")
            b.clicked.connect(lambda _=False, n=self.counted[i]: self.frames.setValue(n))
            g.addWidget(b, 2, 1 + i)
        g.addWidget(self.frames, 3, 1, 1, 2)
        self.plays = QtWidgets.QLabel()
        g.addWidget(self.plays, 3, 3, 1, 3)
        if now:
            got = now["before"] + now["after"]
            self.plays.setText(TX.tr("plays {length}, shortened to the handles", length=length_label(got, rate)) if now["shortened"] else TX.tr("plays {length}", length=length_label(got, rate)))
        g.addWidget(QtWidgets.QLabel(TX.tr("Where")), 4, 0)
        self.align = QtWidgets.QComboBox()
        for a, title in ALIGNS.items():
            self.align.addItem(TX.tr(title), a)
        self.align.setCurrentIndex(list(ALIGNS).index(now["align"] if now else d["align"]))
        g.addWidget(self.align, 4, 1, 1, 5)
        self.curve = QtWidgets.QComboBox()
        for c, title in CURVES.items():
            self.curve.addItem(TX.tr(title), c)
        self.curve.setCurrentIndex(max(0, self.curve.findData(now.get("curve") if now else d["curve"])))
        if self.sound:
            g.addWidget(QtWidgets.QLabel(TX.tr("Curve")), 5, 0)
            g.addWidget(self.curve, 5, 1, 1, 5)
        row = QtWidgets.QHBoxLayout()
        for text, fn in ((TX.tr_later("Apply"), self.apply), (TX.tr_later("Remove"), self.remove), (TX.tr_later("Make default"), self.make_default)):
            b = QtWidgets.QPushButton(TX.tr(text))
            b.setObjectName(text.lower().replace(" ", "_"))
            b.clicked.connect(fn)
            row.addWidget(b)
            if text == "Apply":
                b.setDefault(True)
                self.apply_button = b
        g.addLayout(row, 6, 0, 1, 6)

    def timecode(self):
        fps = round(self.rate[0] / self.rate[1])
        n = self.cut * self.rate[0] // (FLICKS * self.rate[1])
        return f"{n // (fps * 3600) % 24:02d}:{n // (fps * 60) % 60:02d}:{n // fps % 60:02d}:{n % fps:02d}"

    def show_near(self):
        self.adjustSize()
        win = self.parentWidget()
        at = win.mapFromGlobal(QtGui.QCursor.pos()) + QtCore.QPoint(8, 8)
        room = win.rect().bottomRight() - QtCore.QPoint(self.width(), self.height())
        at = QtCore.QPoint(max(0, min(at.x(), room.x())), max(0, min(at.y(), room.y())))
        self.move(self.ctx.shell.clear_of_monitors(win, QtCore.QRect(at, self.size())))
        for w in [self, *self.findChildren(QtWidgets.QWidget)]:
            w.setProperty("editbrain_takes_keys", True)
        QtWidgets.QApplication.instance().installEventFilter(self)
        self.show()
        self.raise_()
        self.kind.setFocus()

    def eventFilter(self, obj, e):
        # Esc in any of its fields closes it (a spin box keeps the key from its parent).
        if e.type() == QtCore.QEvent.Type.KeyPress and e.key() == QtCore.Qt.Key.Key_Escape and obj.isWidgetType() \
                and (obj is self or self.isAncestorOf(obj)):
            self.close()
            return True
        # Enter in any of its fields applies (a list keeps the key, and opened instead), unless
        # one of its lists is open: Enter there chooses in the list.
        if e.type() == QtCore.QEvent.Type.KeyPress and e.key() in (QtCore.Qt.Key.Key_Return, QtCore.Qt.Key.Key_Enter) and obj.isWidgetType() \
                and (obj is self or self.isAncestorOf(obj)) and QtWidgets.QApplication.activePopupWidget() is None:
            self.frames.interpretText()  # a length being typed is the length
            self.apply()
            return True
        # A press elsewhere in the window closes it (a combo box's list is a window of its own).
        if e.type() == QtCore.QEvent.Type.MouseButtonPress and obj.isWidgetType() and obj.window() is self.window() \
                and obj is not self and not self.isAncestorOf(obj):
            self.close()
        return False

    def closeEvent(self, e):
        QtWidgets.QApplication.instance().removeEventFilter(self)
        super().closeEvent(e)

    def keyPressEvent(self, e):
        if e.key() in (QtCore.Qt.Key.Key_Return, QtCore.Qt.Key.Key_Enter):
            self.apply()
            return
        super().keyPressEvent(e)

    def send(self, remove=False):
        e = self.ctx.engine
        kind = self.kind.currentData()
        try:
            rows = e.set_transition([t["id"] for t in self.tracks], self.cut, frames=self.frames.value(), kind=kind,
                                    align=self.align.currentData(), curve=self.curve.currentData() if self.sound else "", remove=remove,
                                    label=TX.tr("Remove transition") if remove else TX.tr(KINDS[kind]))
        except Exception as err:  # noqa: BLE001
            self.ctx.shell.say(TX.tr("Transition: {problem}", problem=err))
            return
        tip = shortened(rows, self.rate, TX.tr_later("Sound dissolve") if self.sound else KINDS[kind])
        if tip:
            self.ctx.shell.show_tip(tip)
        self.close()

    def apply(self):
        self.send()

    def remove(self):
        self.send(remove=True)

    def make_default(self):
        e = self.ctx.engine
        d = defaults(e)
        what = "sound" if self.sound else "picture"
        d.update(align=self.align.currentData())
        d[what] = {"frames": self.frames.value()}
        if self.sound:
            d["curve"] = self.curve.currentData()
        else:
            d["kind"] = self.kind.currentData()
        # A length that is one of the usual ones is kept as it is offered (seconds suit any rate).
        for (_label, length), n in zip(self.lengths, self.counted):
            if n == self.frames.value():
                d[what] = length
        keep_defaults(e, d)
        english = CURVES[d['curve']].lower() if self.sound else KINDS[d["kind"]].lower()  # English says "an" before a vowel
        name = TX.tr("{curve} dissolve", curve=TX.tr(CURVES[d['curve']]).lower()) if self.sound else TX.tr(KINDS[d["kind"]]).lower()
        length = length_label(self.frames.value(), self.rate)
        if self.sound:
            tip = TX.tr("Quick Transition on sound is now an {name} of {length}", name=name, length=length) if english[0] in 'aeiou' else \
                TX.tr("Quick Transition on sound is now a {name} of {length}", name=name, length=length)
        else:
            tip = TX.tr("Quick Transition on picture is now an {name} of {length}", name=name, length=length) if english[0] in 'aeiou' else \
                TX.tr("Quick Transition on picture is now a {name} of {length}", name=name, length=length)
        self.ctx.shell.show_tip(tip)


@action("transition.default_length", "Quick transition's length")
def default_length(ctx, seconds=None, frames=None, sound=False):
    """args: seconds or frames, and sound (true for sound dissolves). The length Quick
    Transition uses, kept on this machine."""
    if seconds is None and frames is None:
        raise RuntimeError(TX.tr("give a length in seconds or frames"))
    d = defaults(ctx.engine)
    d["sound" if sound else "picture"] = {"frames": int(frames)} if frames is not None else {"seconds": float(seconds)}
    keep_defaults(ctx.engine, d)


def _length_action(label, length, sound):
    what = "sound" if sound else "picture"

    def run(ctx):
        d = defaults(ctx.engine)
        d[what] = length
        keep_defaults(ctx.engine, d)
    title, about = ((TX.tr_later("Quick transition length, sound: {length}"),
                     TX.tr_later("Quick Transition on sound tracks is {length} long from now on (kept on this machine).")) if sound else
                    (TX.tr_later("Quick transition length, picture: {length}"),
                     TX.tr_later("Quick Transition on picture tracks is {length} long from now on (kept on this machine).")))
    run.__doc__ = lambda: TX.tr(about, length=TX.tr(label))
    key = label.replace(" ", "").replace(".", "_")
    action(f"transition.{what}_length_{key}", lambda: TX.tr(title, length=TX.tr(label)))(run)


for _label, _length in PICTURE_LENGTHS:
    _length_action(_label, _length, False)
for _label, _length in SOUND_LENGTHS:
    _length_action(_label, _length, True)


def _curve_action(curve, title):
    def run(ctx):
        d = defaults(ctx.engine)
        d["curve"] = curve
        keep_defaults(ctx.engine, d)
    title, run.__doc__ = {
        "equal_power": (TX.tr_later("Quick transition curve, sound: equal power"),
                        TX.tr_later("Quick Transition's sound dissolves are equal power from now on (kept on this machine).")),
        "linear": (TX.tr_later("Quick transition curve, sound: linear"),
                   TX.tr_later("Quick Transition's sound dissolves are linear from now on (kept on this machine).")),
    }[curve]
    action(f"transition.sound_curve_{curve}", title)(run)


for _curve, _title in CURVES.items():
    _curve_action(_curve, _title)
