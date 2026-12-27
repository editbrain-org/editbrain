"""Speed changes in the shell (docs/speed-spec.md, step 2): the Speed box, Freeze frame,
Backwards, Remove speed effect, how frames and sound go at a speed, and Fit to fill.

They act on the pieces chosen in the timeline, else on the picture item under the record
monitor's playhead with the pieces linked to it. No keys of their own:
anyone can give them keys in the Keyboard panel."""

from fractions import Fraction

from PySide6 import QtCore, QtWidgets

from editbrain import text as TX
from editbrain_shell import controls as CT
from editbrain_shell import correction as COR
from editbrain_shell import help as H
from editbrain_shell import speed as SP
from editbrain_shell.actions import action

FRAMES = [("nearest", TX.tr_later("Nearest frame")), ("blend", TX.tr_later("Blended")), ("flow", TX.tr_later("Optical flow")), ("flow_large", TX.tr_later("Optical flow, large motion"))]
SOUNDS = [("left_out", TX.tr_later("Left out")), ("varispeed", TX.tr_later("Varispeed")), ("pitch_kept", TX.tr_later("Pitch kept"))]
PRESETS = (25, 50, 75, 200)
MOST = 10000.0  # percent: the engine's rates go to 10000% (and to 1/100 of a percent)
# What isn't built yet plays as something that is (docs/speed-spec.md, steps 3 to 5).
def shown(choices):
    """A list of choices [(key, title)] with its titles in the language chosen."""
    return [(k, TX.tr(title)) for k, title in choices]


NOT_YET = {
    "flow": TX.tr_later("Optical flow is made in the background (the activity at the foot says how far); meanwhile the nearest frame plays. Played backwards, it plays the same frames the other way round."),
    "flow_large": TX.tr_later("Optical flow is made in the background (the activity at the foot says how far); meanwhile the nearest frame plays. Played backwards, it plays the same frames the other way round."),
}
FREEZE_HOLD = "speed.freeze_hold"  # preference: a freeze's length, seconds (2 unless set)
FREEZE_HOW = "speed.freeze_how"  # preference: a freeze "overwrite" (over what follows) or "insert" (spliced in)


def shell_of(ctx):
    """The shell, from an action's context or a panel's."""
    return getattr(ctx, "shell", None) or ctx._shell


def timeline(ctx):
    return COR.timeline_panel(shell_of(ctx))


def targets(ctx):
    """The items a speed command changes: [item], as the timeline has them. The pieces
    chosen in the record timeline; else the picture item under the record playhead and
    the pieces linked to it."""
    tl = timeline(ctx)
    seq = shell_of(ctx).monitor_states["record"].sequence
    if tl is None or not seq or tl.sequence != seq:
        return []
    if tl.selected:
        return [it for t in tl.tracks for it in t["items"] if it["id"] in tl.selected]
    p = COR.place(shell_of(ctx))
    if p is None:
        return []
    for t in tl.tracks:
        for it in t["items"]:
            if it["id"] == p["item"]:
                return tl.with_linked(t, it)
    return []


def need(ctx):
    items = targets(ctx)
    if not items:
        raise RuntimeError(TX.tr("choose items in the timeline, or park the record monitor on a picture in the sequence"))
    return items


def setting(items, key, default):
    """A speed setting the items share ("frames", "sound"), else the default."""
    vals = {((it.get("props") or {}).get(SP.SPEED) or {}).get(key, default) for it in items}
    return vals.pop() if len(vals) == 1 else default


def fraction(percent):
    """A percentage as the engine's rate (num, den), to a hundredth of a percent."""
    f = Fraction(str(round(percent, 2))) / 100
    return f.numerator, f.denominator


def set_speed(ctx, items, num, den, label=None, **kw):
    ctx.engine.set_speed([it["id"] for it in items], num, den, label=label or TX.tr("Speed"), **kw)


def length_text(flicks, frame):
    """A length as seconds:frames ("4:12"), with minutes from a minute up ("1:40:00")."""
    fps = max(1, round(705_600_000 / frame))
    n = round(flicks / frame)
    secs, f = divmod(n, fps)
    return f"{secs // 60}:{secs % 60:02d}:{f:02d}" if secs >= 60 else f"{secs}:{f:02d}"


class SpeedBox(QtWidgets.QDialog):
    """The Speed box: the speed, Backwards, what stays the same, how frames
    between the clip's are made, and what sound does; Remove speed effect, Cancel, Apply."""

    def __init__(self, ctx, items):
        super().__init__(QtWidgets.QApplication.activeWindow())
        self.ctx, self.items = ctx, items
        self.ui = ui = CT.ShellCtx(shell_of(ctx))
        t = ui.theme
        self.setWindowTitle(TX.tr("Speed"))
        H.tag(self, "speed.box")
        tl = timeline(ctx)
        self.frame = round(tl.frame_flicks()) if tl is not None else 705_600_000 // 25
        pct = SP.percent(items[0])
        lay = QtWidgets.QVBoxLayout(self)
        pad = int(t.size("space_5"))
        lay.setContentsMargins(pad, pad, pad, pad)
        lay.setSpacing(int(t.size("space_4")))

        names = sorted({tl.name_of(it) or TX.tr("the item") for it in items}) if tl is not None else [TX.tr("the item")]
        head = QtWidgets.QLabel(f"<b>{', '.join(names[:2])}{'…' if len(names) > 2 else ''}</b>")
        self.about = CT.dim(QtWidgets.QLabel())
        self.about.setWordWrap(True)
        lay.addWidget(head)
        lay.addWidget(self.about)

        row = QtWidgets.QHBoxLayout()
        row.setSpacing(int(t.size("space_2")))
        row.addWidget(QtWidgets.QLabel(TX.tr("Speed")))
        self.speed = CT.NumberField(ui, abs(pct) if pct else 100.0, 0.01, MOST, 2, "%", on_change=lambda v, final: self.show_about(), width=96)
        H.tag(self.speed, "speed.box")
        row.addWidget(self.speed)
        for p in PRESETS:
            b = CT.Button(ui, f"{p}%", kind="ghost", key=False)
            b.clicked.connect(lambda _=False, p=p: self.preset(p))
            row.addWidget(b)
        # A high-frame-rate clip (step 7): its every frame, as a speed.
        ev = next((r for r in (every_frame_rate(ctx, it) for it in items) if r), None)
        if ev:
            b = CT.Button(ui, TX.tr("Every frame ({percent}%)", percent=f"{float(Fraction(*ev)) * 100:.4g}"), kind="ghost", key=False)
            b.setToolTip(TX.tr("Play every frame of the clip: true slow motion, no frames made"))
            b.clicked.connect(lambda _=False, ev=ev: self.preset(float(Fraction(*ev)) * 100))
            row.addWidget(b)
        row.addStretch(1)
        lay.addLayout(row)
        self.backwards = CT.Toggle(ui, TX.tr("Backwards"), pct < 0)
        self.backwards.toggled.connect(lambda _: self.show_about())
        self.freeze = pct == 0
        lay.addWidget(self.backwards)

        lay.addWidget(CT.heading(QtWidgets.QLabel(TX.tr("What stays the same")), t))
        self.keep = CT.Segmented(ui, [("length", TX.tr("The item's length")), ("content", TX.tr("What plays"))], "length", on_change=lambda _: self.show_about())
        lay.addWidget(self.keep)
        self.ripple = CT.Toggle(ui, TX.tr("Move what follows"), True)
        self.ripple.toggled.connect(lambda _: self.show_about())
        lay.addWidget(self.ripple)

        lay.addWidget(CT.heading(QtWidgets.QLabel(TX.tr("Frames between the clip's")), t))
        self.frames = CT.Segmented(ui, shown(FRAMES[:2]), None, on_change=lambda v: self.pick_frames(v))
        self.frames2 = CT.Segmented(ui, shown(FRAMES[2:]), None, on_change=lambda v: self.pick_frames(v))
        lay.addWidget(self.frames)
        lay.addWidget(self.frames2)
        self.frames_value = setting(items, "frames", "nearest")
        self.pick_frames(self.frames_value)

        lay.addWidget(CT.heading(QtWidgets.QLabel(TX.tr("Sound")), t))
        self.sound = CT.Segmented(ui, shown(SOUNDS), setting(items, "sound", "left_out"), on_change=lambda _: self.show_about())
        lay.addWidget(self.sound)
        self.note = CT.dim(QtWidgets.QLabel())
        self.note.setWordWrap(True)
        lay.addWidget(self.note)

        foot = QtWidgets.QHBoxLayout()
        foot.setSpacing(int(t.size("space_2")))
        normal = CT.Button(ui, TX.tr("Remove speed effect"), kind="ghost", key=False)
        normal.clicked.connect(self.normal)
        foot.addWidget(normal)
        foot.addStretch(1)
        cancel = CT.Button(ui, TX.tr("Cancel"), key=False)
        cancel.clicked.connect(self.reject)
        foot.addWidget(cancel)
        apply = CT.Button(ui, TX.tr("Apply"), kind="primary", key="Enter")
        apply.setDefault(True)
        apply.clicked.connect(self.apply)
        foot.addWidget(apply)
        lay.addLayout(foot)
        self.setMinimumWidth(460)
        self.show_about()

    def preset(self, p):
        self.freeze = False
        self.speed.set_value(p)
        self.show_about()

    def pick_frames(self, v):
        self.frames_value = v
        self.frames.set_value(v)
        self.frames2.set_value(v)
        self.show_about()

    def rate(self):
        """(num, den) as set."""
        if self.freeze:
            return 0, 1
        num, den = fraction(self.speed.value() or 100.0)
        return (-num if self.backwards.isChecked() else num), den

    def show_about(self):
        """What it will do, said: the item's length and how much of the clip plays."""
        if not hasattr(self, "note"):  # still being built
            return
        content = self.keep.value() == "content"
        self.ripple.setEnabled(content)
        num, den = self.rate()
        it = self.items[0]
        used = SP.span(it)
        used = used[1] - used[0] if SP.rate(it) is not None else it["dur"]
        r = abs(Fraction(num, den)) if num else Fraction(0)
        if num == 0:
            said = TX.tr("A freeze: the item holds its first frame, {length} long.", length=length_text(it["dur"], self.frame))
        elif content:
            dur = round(used / r / self.frame) * self.frame
            v = {"length": length_text(dur, self.frame), "used": length_text(used, self.frame)}
            said = (TX.tr("The item becomes {length} long, playing the same {used} of the clip; what follows moves with its end.", **v) if self.ripple.isChecked()
                    else TX.tr("The item becomes {length} long, playing the same {used} of the clip; it overwrites what follows as it grows, and leaves filler as it shrinks.", **v))
        else:
            v = {"length": length_text(it["dur"], self.frame), "used": length_text(int(it["dur"] * r), self.frame)}
            said = (TX.tr("The item stays {length} long and plays {used} of the clip, backwards.", **v) if num < 0
                    else TX.tr("The item stays {length} long and plays {used} of the clip. Nothing else in the sequence moves.", **v))
        if len(self.items) > 1:
            said += " " + TX.tr("({pieces} pieces.)", pieces=len(self.items))
        self.about.setText(said)
        notes = [TX.tr(NOT_YET[k]) for k in (self.frames_value, self.sound.value()) if k in NOT_YET]
        self.note.setText(" ".join(notes))
        self.note.setVisible(bool(notes))

    def normal(self):
        set_speed(self.ctx, self.items, 1, 1, label=TX.tr("Remove speed effect"))
        self.accept()

    def apply(self):
        num, den = self.rate()
        content = self.keep.value() == "content"
        try:
            set_speed(self.ctx, self.items, num, den, keep_content=content, ripple=content and self.ripple.isChecked(),
                      frames=self.frames_value or "", sound=self.sound.value() or "")
        except Exception as e:  # noqa: BLE001  (refused: said, the box stays)
            self.note.setText(str(e).split(": ", 1)[-1] if "would run" in TX.english(e) else str(e))
            self.note.setVisible(True)
            return
        self.accept()


@action("speed.box", "Speed…")
def speed_box(ctx):
    """Change the speed of the chosen pieces (else the picture under the record playhead
    and its linked sound): a speed in percent, Backwards, whether the item keeps its
    length (more or less of the clip plays; the default) or what plays (it grows or
    shrinks, what follows moving with it or not), how frames between the clip's are made
    (nearest, blended, optical flow) and what sound does at a speed (left out by default,
    varispeed, or pitch kept). One undo step; refused if an item would run past its
    media."""
    SpeedBox(ctx, need(ctx)).exec()


def every_frame_rate(ctx, item):
    """The speed that plays an item's clip frame for frame in its sequence (a 119.88 fps
    clip in 23.976: 1/5, 20%), as (num, den); None for a clip at the sequence's rate or
    slower, or no clip."""
    clip = ((item.get("source") or {}).get("Clip") or {}).get("clip")
    tl = timeline(ctx)
    if not clip or tl is None:
        return None
    try:
        info = ctx.engine.clips([clip])[0]
        cr = Fraction(*info["rate"])
        num, den = ctx.engine.sequence_format(tl.sequence)["rate"]
    except Exception:  # noqa: BLE001  (gone, or no picture)
        return None
    r = Fraction(num, den) / cr
    return (r.numerator, r.denominator) if r < 1 else None


@action("speed.every_frame", "Play every frame")
def every_frame(ctx):
    """Play a high-frame-rate clip frame for frame (true slow motion, no frames made): its
    speed made the sequence's rate over the clip's (119.88 fps in a 23.976 sequence plays at
    20%), keeping the item's length. For the chosen pieces whose clips run faster than the
    sequence."""
    items = need(ctx)
    pic = next((it for it in items if every_frame_rate(ctx, it)), None)
    if pic is None:
        raise RuntimeError(TX.tr("its clip runs at the sequence's rate (or slower): every frame is played already"))
    num, den = every_frame_rate(ctx, pic)
    set_speed(ctx, items, num, den, label=TX.tr("Play every frame"))


@action("speed.add_key", "Add a speed keyframe")
def add_key(ctx):
    """Start or add to a speed ramp (variable speed): a speed keyframe at the record
    playhead on the chosen pieces (else the picture there and its linked sound), at the
    speed it plays at there. The keyframe drawer's Speed line then shapes the ramp: drag a
    key up or down for its speed, Ctrl+click the line for another; the speed changes
    smoothly between keys along the clip, so the ramp stays with its picture. Forwards only
    (1% to 10000%). Sound under a ramp is left out, follows it as varispeed, or keeps its
    pitch along it (Pitch kept)."""
    items = need(ctx)
    tl = timeline(ctx)
    ctx.engine.add_speed_key([it["id"] for it in items], sequence=tl.sequence, at=round(tl.playhead_flicks()))


@action("speed.backwards", "Backwards")
def backwards(ctx):
    """Play the chosen pieces backwards (or forwards again): the same frames the other
    way round, at the same speed."""
    items = need(ctx)
    r = SP.rate(items[0]) or (1, 1)
    if r[0] == 0:
        raise RuntimeError(TX.tr("a freeze holds one frame: it has no way round"))
    set_speed(ctx, items, -r[0], r[1], label=TX.tr("Backwards") if r[0] > 0 else TX.tr("Forwards"))


@action("speed.normal", "Remove speed effect")
def normal(ctx):
    """Take the speed change off the chosen pieces: they play at their own speed again,
    from the frame they start on."""
    set_speed(ctx, need(ctx), 1, 1, label=TX.tr("Remove speed effect"))


@action("speed.frames", "Frames at a speed")
def frames(ctx, frames="nearest"):
    """How the chosen pieces make the frames that fall between their clip's at a speed:
    "nearest" (each shown again), "blend" (the two either side mixed), "flow" (made by
    following the motion; rendered) or "flow_large" (the same, for large motion)."""
    items = need(ctx)
    r = SP.rate(items[0]) or (1, 1)
    set_speed(ctx, items, r[0], r[1], frames=frames, label=TX.tr("Frames at a speed"))


@action("speed.sound", "Sound at a speed")
def sound(ctx, sound="left_out"):
    """What the chosen sound pieces do while their speed isn't 100%: "left_out" (silent,
    the default), "varispeed" (faster is higher, as tape) or "pitch_kept" (time
    stretched)."""
    items = need(ctx)
    r = SP.rate(items[0]) or (1, 1)
    set_speed(ctx, items, r[0], r[1], sound=sound, label=TX.tr("Sound at a speed"))


class FreezeBox(QtWidgets.QDialog):
    """Freeze frame: how long, and cut in over what follows or spliced in."""

    def __init__(self, ctx, what):
        super().__init__(QtWidgets.QApplication.activeWindow())
        self.ctx = ctx
        self.ui = ui = CT.ShellCtx(shell_of(ctx))
        t = ui.theme
        self.setWindowTitle(TX.tr("Freeze frame"))
        H.tag(self, "speed.freeze_frame")
        lay = QtWidgets.QVBoxLayout(self)
        pad = int(t.size("space_5"))
        lay.setContentsMargins(pad, pad, pad, pad)
        lay.setSpacing(int(t.size("space_4")))
        said = CT.dim(QtWidgets.QLabel(what))
        said.setWordWrap(True)
        lay.addWidget(said)
        try:
            prefs = ctx.engine.preferences("speed.")
        except Exception:  # noqa: BLE001
            prefs = {}
        row = QtWidgets.QHBoxLayout()
        row.addWidget(QtWidgets.QLabel(TX.tr("Hold for")))
        hold = prefs.get(FREEZE_HOLD)
        self.hold = CT.NumberField(ui, hold if isinstance(hold, (int, float)) and hold > 0 else 2.0, 0.04, 3600, 2, "s", width=96)
        row.addWidget(self.hold)
        row.addStretch(1)
        lay.addLayout(row)
        lay.addWidget(CT.heading(QtWidgets.QLabel(TX.tr("Cut in")), t))
        how = prefs.get(FREEZE_HOW)
        self.how = CT.Segmented(ui, [("overwrite", TX.tr("Over what follows")), ("insert", TX.tr("Spliced in"))], how if how in ("overwrite", "insert") else "overwrite")
        lay.addWidget(self.how)
        note = CT.dim(QtWidgets.QLabel(TX.tr("Its sound is left out: a freeze is silent.")))
        lay.addWidget(note)
        foot = QtWidgets.QHBoxLayout()
        foot.addStretch(1)
        cancel = CT.Button(ui, TX.tr("Cancel"), key=False)
        cancel.clicked.connect(self.reject)
        ok = CT.Button(ui, TX.tr("Freeze"), kind="primary", key="Enter")
        ok.setDefault(True)
        ok.clicked.connect(self.accept)
        foot.addWidget(cancel)
        foot.addWidget(ok)
        lay.addLayout(foot)
        self.setMinimumWidth(420)


@action("speed.freeze_frame", "Freeze frame…")
def freeze_frame(ctx, seconds=None, how=None):
    """Hold the frame at the record playhead: the picture there (the top picture track
    that is on, or the one chosen), cut in at the playhead on its track for a length
    asked (2 seconds unless set), over what follows or spliced in. Silent. One undo
    step. From a script, `seconds` and `how` ("overwrite" or "insert") skip the box."""
    sh = shell_of(ctx)
    p = COR.place(sh)
    tl = timeline(ctx)
    if p is None or tl is None:
        raise RuntimeError(TX.tr("park the record monitor on a picture in the sequence"))
    if not p["clip"]:
        raise RuntimeError(TX.tr("only a clip's picture can be frozen"))
    if seconds is None or how is None:
        box = FreezeBox(ctx, TX.tr("Holds the frame at the playhead: {name} on {track}.", name=p["name"], track=p["track_name"]))
        if not box.exec():
            return
        seconds, how = box.hold.value(), box.how.value()
        try:
            ctx.engine.set_preference(FREEZE_HOLD, seconds)
            ctx.engine.set_preference(FREEZE_HOW, how)
        except Exception:  # noqa: BLE001
            pass
    ctx.engine.freeze_frame(tl.sequence, at=round(tl.playhead_flicks()), item=p["item"], seconds=seconds, how="insert" if how == "insert" else "overwrite")


@action("editbrain.fit_to_fill", "Fit to fill")
def fit_to_fill(ctx):
    """Overwrite the source monitor's marked stretch into the record monitor's, at the
    speed that fits: with in and out on both monitors, the source's in to out plays over
    the record's in to out (3:00 of the source into 4:06 plays at 70.75%). Its sound is
    left out unless the patch has none to leave (as any speed change: set Varispeed on it
    after). Needs all four marks."""
    from editbrain_shell import actions as A
    r = A.asked(ctx, lambda **choices: ctx.engine.edit_by_marks("fit", unpatched=choices.get("unpatched", "")))
    if r is None:
        return
    rf = A.sequence_frame(ctx.engine, r["sequence"])
    num, den = r["speed"]
    shell_of(ctx).say(TX.tr("Fit to fill: {source} into {record}, at {percent}%", source=length_text(r["source_length"], rf), record=length_text(r["record_length"], rf), percent=f"{num / den * 100:.2f}"))
