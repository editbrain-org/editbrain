"""Trim mode, and what the monitors show in it (docs/trim-spec.md, 2: Trim shows).

Trim mode is on while a trim selection is held in the timeline (edit points chosen: U, a
click on a cut, a lasso round cuts) and off when it is let go (U again, Esc). Both
monitors wear a band in the theme's `trim` color while it is on, the followed one's
solid. In it:

- **Both sides**: the source monitor plays the record sequence too, parked on the last
  frame before the watched point (outgoing), the record monitor on the first frame after
  it (incoming); each monitor's tab says which side it shows and how many frames that
  side has been trimmed since the selection was made. Let go, the source monitor goes
  back to exactly what it had (its clip or sequence and its frame; its marks are the
  clip's own; the gang).
- **This side**: the source monitor is left as it is; the record monitor shows the frame
  being trimmed as a drag goes (the timeline's show_trim).
- **Off**: both left as they are.

The choice is a preference kept on this machine (SHOWS), Both sides until chosen
otherwise: what an Avid editor expects.

Clicking the pictures while Both sides shows: the source monitor's takes the end before
every chosen point, the record monitor's the start after (Ctrl: only the watched one),
a double-click on either both sides (a roll)."""

from PySide6 import QtCore, QtGui

from editbrain import text as TX
from editbrain_shell import buttons as B
from editbrain_shell.actions import action

SHOWS = "timeline.trim_shows"
DUAL = "timeline.trim_dual"
CHOICES = [("both", TX.tr_later("Both sides")), ("this", TX.tr_later("This side")), ("off", TX.tr_later("Off"))]
FLICKS = 705_600_000


def shows(sh):
    """The Trim shows choice: "both", "this" or "off"."""
    got = getattr(sh, "trim_shows", None)
    if got is None:
        try:
            prefs = sh.engine.preferences(SHOWS)
        except Exception:  # noqa: BLE001
            prefs = {}
        got = prefs.get(SHOWS)
        if got not in dict(CHOICES):
            got = "both"  # not chosen yet: what trim mode is, Avid's two pictures
            try:
                sh.engine.set_preference(SHOWS, got)
            except Exception:  # noqa: BLE001
                pass
        sh.trim_shows = got
    return got


def dual(sh):
    """Whether a roll trimmed by playing plays both pictures (Avid's Dual Image Play)."""
    try:
        return bool(sh.engine.preferences(DUAL).get(DUAL, False))
    except Exception:  # noqa: BLE001
        return False


def watched(sh):
    """The side of a roll that is watched: "out" (the end before the cut) or "in". It is
    the side heard, and the one that plays when only one does."""
    return "in" if getattr(sh, "trim_watch", "out") == "in" else "out"


def lit(sh, role):
    """Whether `role`'s monitor shows the watched side while Both sides shows: the side
    being trimmed, or in a roll the one chosen (its band is the solid one)."""
    tl = timeline_of(sh)
    if tl is None or tl.watch is None:
        return False
    side = tl.watch[2] if tl.watch[2] in ("out", "in") and not tl.segment() else watched(sh)
    return role == ("source" if side == "out" else "record")


def watch_side(sh, side, say=False):
    """Watch that side of a roll. Not while a trim plays: it stays as it began."""
    tl = timeline_of(sh)
    if side not in ("out", "in") or side == watched(sh) or (tl is not None and tl.play_trimming is not None):
        return
    sh.trim_watch = side
    for m in monitors_of(sh):
        m.body.update()
    if say:
        sh.say(TX.tr("Trim watches the end before the cut") if side == "out" else TX.tr("Trim watches the start after the cut"))


def picture_enter(sh, role):
    """The pointer onto a monitor's picture while Both sides shows a roll: that side is
    the watched one, as Avid's is the picture the pointer is over."""
    tl = timeline_of(sh)
    if showing(sh) and tl is not None and tl.watch is not None and (tl.watch[2] == "both" or tl.segment()):
        watch_side(sh, "out" if role == "source" else "in")


def timeline_of(sh):
    return next((h.instance for h in sh.widgets.values() if h.panel["kind"] == "timeline" and h.instance is not None), None)


def monitors_of(sh):
    return [h.instance for h in sh.widgets.values() if h.panel["kind"] == "monitor" and h.instance is not None]


def set_shows(sh, choice):
    if choice not in dict(CHOICES):
        raise ValueError(TX.tr("Trim shows is one of {choices}, not {choice}", choices=", ".join(k for k, _ in CHOICES), choice=repr(choice)))
    sh.trim_shows = choice
    sh.trim_followed = None
    try:
        sh.engine.set_preference(SHOWS, choice)
    except Exception as e:  # noqa: BLE001
        sh.say(TX.tr("trim shows: {problem}", problem=e))
    tl = timeline_of(sh)
    if tl is not None:
        follow(tl)
    sh.say(TX.tr("Trim shows: {what}", what=TX.tr(dict(CHOICES)[choice])))


def frame_of(at, rate):
    return round(at * rate[0] / (FLICKS * rate[1]))


def follow(tl, at=None):
    """The monitors as the timeline's trim selection has them now: called as the points,
    the watched one or a trim changes. `at`: where the watched point is while a drag
    trims it (else where it is)."""
    sh = tl.ctx._shell
    held = bool(tl.points) and tl.side == "record" and bool(tl.sequence) and tl.watch is not None
    at = tl.watch[1] if at is None and held else at
    key = (held, shows(sh), tl.sequence, at, tl.watch, tuple(sorted(tl.trim_counts.items())))
    if key == getattr(sh, "trim_followed", None):
        return  # nothing it shows has changed (the timeline asks after every reload)
    sh.trim_followed = key
    was, sh.trim_mode = getattr(sh, "trim_mode", False), held
    for m in monitors_of(sh):
        m.follow_trim(held)
        if was != held:
            m.body.update()  # the band on, or off
            m.name_tab()
    if was != held:
        B.repaint(sh)  # the Trim mode button, lit or not
    if not held or shows(sh) != "both":
        give_back(sh)
        return
    e = sh.engine
    rate = tl.rate
    out_f, in_f = max(frame_of(at, rate) - 1, 0), frame_of(at, rate)
    seg = tl.segment()
    if seg:
        # A slip shows the two frames it changes, the clip's first and its last; a slide
        # the last frame before the clip and the first after it.
        ats = sorted(q[1] for q in tl.points if q[0] == tl.watch[0])
        a, b = frame_of(ats[0], rate), frame_of(ats[-1], rate)
        out_f, in_f = (a, max(b - 1, a)) if seg[0] == "slip" else (max(a - 1, 0), b)
    tv = getattr(sh, "trim_view", None)
    try:
        if tv is None or tv["seq"] != tl.sequence:
            # Whether the monitors were ganged before trim took the source monitor: as it
            # was kept when it was first taken. Read again here it may still say a gang
            # that trimming a roll by playing both pictures made and has just let go
            # (the engine's word of it comes a moment later).
            ganged = tv["ganged"] if tv is not None else bool(B.STATES.ganged)
            give_back(sh)
            src = sh.monitor_states["source"]
            tv = sh.trim_view = {"seq": tl.sequence, "shown": None,
                                 "was": {"clip": src.target if not src.sequence else 0, "sequence": src.sequence,
                                         "frame": src.frame, "rate": src.rate},
                                 "ganged": ganged}
            e.set_monitor("source")
            e.play_sequence(tl.sequence, start_at=round(out_f * FLICKS * rate[1] / rate[0]))
            tv["shown"] = (out_f, None)
        if tv["shown"] != (out_f, in_f):
            if tv["shown"][0] != out_f:
                e.set_monitor("source")
                e.seek_frame(out_f)
            e.set_monitor("record")
            if tv["shown"][1] != in_f and not (tl.tp and tl.tp[2]):
                e.seek_frame(in_f)
            tv["shown"] = (out_f, in_f)
    except Exception as ex:  # noqa: BLE001
        sh.say(f"trim: {ex}")
    for m in monitors_of(sh):
        m.name_tab()
        m.body.update()
    tl.show_tabs()
    show_held(sh, tl)


def show_held(sh, tl, tries=0):
    """A clip slipped or slid: the two frames that hold, each beside the one that changes
    in its monitor, so the four read left to right as Avid's do: the frame before the
    clip, its first, its last, the frame after. Slipping, the outer two hold; sliding,
    the inner two. Stills of the clips as they are in their bins (a clip's picture, not
    the sequence's correction of it), asked for once and kept while they are the same."""
    mons = {m.role: m for m in monitors_of(sh)}
    seg = tl.segment() if tl is not None and showing(sh) and tl.watch is not None else None
    if not seg:
        if getattr(sh, "trim_held", None) is not None:
            sh.trim_held = None
            for m in mons.values():
                m.body.set_held(None)
        return
    track = next((t for t in tl.tracks if t["id"] == tl.watch[0]), None)
    ats = sorted(q[1] for q in tl.points if q[0] == tl.watch[0])
    if track is None or len(ats) < 2:
        return
    a, b, f = ats[0], ats[-1], tl.frame_flicks()

    def frame(it, last):
        src = (it or {}).get("source")
        if it is None or not isinstance(src, dict) or "Clip" not in src:
            return None
        return src["Clip"]["clip"], max(round(it["source_in"] + (it["dur"] - f if last else 0)), 0)
    ending = lambda at: next((i for i in track["items"] if i["start"] + i["dur"] == at), None)  # noqa: E731
    starting = lambda at: next((i for i in track["items"] if i["start"] == at), None)  # noqa: E731
    if seg[0] == "slip":
        want = {"source": ("left", frame(ending(a), True), TX.tr("Before the clip")), "record": ("right", frame(starting(b), False), TX.tr("After the clip"))}
    else:
        want = {"source": ("right", frame(starting(a), False), TX.tr("Its first frame")), "record": ("left", frame(ending(b), True), TX.tr("Its last frame"))}
    key = tuple((role, w[0], w[1]) for role, w in sorted(want.items()))
    held = getattr(sh, "trim_held", None)
    if held is not None and held[0] == key and not held[1]:
        return  # shown already, nothing waited for
    asks = [(role, w) for role, w in want.items() if w[1] is not None]
    got, waiting = {}, False
    try:
        for (role, w), t in zip(asks, sh.engine.thumbnails([w[1][0] for _, w in asks], width=640, at=[w[1][1] for _, w in asks]) if asks else []):
            if t["pending"]:
                waiting = True
            elif t["rgb"]:
                got[role] = QtGui.QImage(t["rgb"], t["width"], t["height"], t["width"] * 3, QtGui.QImage.Format.Format_RGB888).copy()
    except Exception as ex:  # noqa: BLE001  (the frames that hold are a help: without them, their places stay black)
        sh.say(TX.tr("trim: the frames that hold: {problem}", problem=ex))
    sh.trim_held = (key, waiting)
    for role, (side, _, caption) in want.items():
        if role in mons:
            mons[role].body.set_held(side, got.get(role), caption)
    if waiting and tries < 20:
        QtCore.QTimer.singleShot(150, lambda: sh.trim_held is not None and sh.trim_held[0] == key and show_held(sh, tl, tries + 1))


def give_back(sh):
    """The source monitor back as it was before Both sides took it."""
    tv = getattr(sh, "trim_view", None)
    if tv is None:
        return
    sh.trim_view = None
    if getattr(sh, "trim_held", None) is not None:
        sh.trim_held = None
        for m in monitors_of(sh):
            m.body.set_held(None)
    e = sh.engine
    was = tv["was"]
    try:
        e.set_monitor("source")
        start = round(was["frame"] * FLICKS * was["rate"][1] / was["rate"][0])
        if was["clip"]:
            e.play_clip(was["clip"], start_at=start)
        elif was["sequence"]:
            e.play_sequence(was["sequence"], start_at=start)
        else:
            e.close_session()
        e.set_monitor("record")
        if tv.get("ganged") and (was["clip"] or was["sequence"]):
            e.set_gang(True)
    except Exception as ex:  # noqa: BLE001
        sh.say(TX.tr("trim: putting the source monitor back: {problem}", problem=ex))
    for m in monitors_of(sh):
        m.name_tab()
        m.body.update()
    tl = timeline_of(sh)
    if tl is not None:
        tl.show_tabs()


def borrow_source(sh):
    """Trimming by playing takes the source monitor for the followed side's clip: what it
    had is kept (as Both sides keeps it) for letting go."""
    tv = getattr(sh, "trim_view", None)
    if tv is not None:
        tv["seq"] = None  # no longer showing the sequence: shown again after
        return
    src = sh.monitor_states["source"]
    sh.trim_view = {"seq": None, "shown": None, "ganged": bool(B.STATES.ganged),
                    "was": {"clip": src.target if not src.sequence else 0, "sequence": src.sequence, "frame": src.frame, "rate": src.rate}}


def end_borrow(sh, tl):
    """Trimming by playing done: the monitors as Trim shows has them again."""
    sh.trim_followed = None
    follow(tl)


@action("trim.mode", "Trim mode")
def trim_mode(ctx):
    """Go into trim mode, or leave it. In: the cuts nearest the playhead on the
    selected tracks are chosen as a roll, both monitors wear the trim band and show the
    two sides of the cut, and J K L, the trim keys and the keypad trim. Out: the edit
    points let go, the monitors back as they were. Choosing edit points any other way (a
    click on a cut, a lasso) goes in too; Esc, a click in the timeline's timecode bar and
    a step with the arrow keys leave it."""
    tl = timeline_of(ctx.shell)
    if tl is not None:
        tl.trim_mode()


@action("trim.enter", "Trim by the number typed on the keypad (Enter on the keypad)")
def enter_typed(ctx):
    """With edit points chosen and a trim typed on the keypad (+ or - and a number), trim
    by it. Nothing typed: nothing happens."""
    tl = timeline_of(ctx.shell)
    if tl is not None and tl.trim_typed:
        tl.trim_typed_now()


def mode(sh):
    """Whether trim mode is on (a trim selection held in the timeline)."""
    return bool(getattr(sh, "trim_mode", False))


def showing(sh):
    """Whether Both sides holds the source monitor now."""
    return getattr(sh, "trim_view", None) is not None


def tab_text(sh, role):
    """A monitor's tab while Both sides shows: "Before the cut · V1 · 14B-3 · +12"."""
    tl = timeline_of(sh)
    if tl is None or tl.watch is None:
        return None
    tid, at, _ = tl.watch
    track = next((t for t in tl.tracks if t["id"] == tid), None)
    if track is None:
        return None
    seg = tl.segment()
    if seg:
        a, b = (lambda ats: (ats[0], ats[-1]))(sorted(q[1] for q in tl.points if q[0] == tid))
        it = next((i for i in track["items"] if (i["start"] == a if role == "source" else i["start"] + i["dur"] == b)), None)  # of several, the one shown
        name = tl.names.get(it["source"]["Clip"]["clip"], "") if it is not None and isinstance(it.get("source"), dict) and "Clip" in it["source"] else ""
        first = role == "source"
        what = (TX.tr("Its first frame") if first else TX.tr("Its last frame")) if seg[0] == "slip" else (TX.tr("Before it") if first else TX.tr("After it"))
        count = tl.trim_counts.get("out", 0)
        bits = [TX.tr("Trim"), TX.tr("Slip") if seg[0] == "slip" else TX.tr("Slide"), what, track["label"]] + ([name] if name else []) + ([f"{count:+d}".replace("-", "−")] if count else [])
        return " · ".join(bits)
    if role == "source":
        it = next((i for i in track["items"] if i["start"] + i["dur"] == at), None)
        side, count = TX.tr("Before the cut"), tl.trim_counts.get("out", 0)
    else:
        it = next((i for i in track["items"] if i["start"] == at), None)
        side, count = TX.tr("After the cut"), tl.trim_counts.get("in", 0)
    name = ""
    if it is not None and isinstance(it.get("source"), dict) and "Clip" in it["source"]:
        name = tl.names.get(it["source"]["Clip"]["clip"], "")
    bits = [TX.tr("Trim"), side, track["label"]] + ([name] if name else []) + ([f"{count:+d}".replace("-", "−")] if count else [])
    return " · ".join(bits)


def picture_click(sh, role, ctrl=False, double=False):
    """A click on a monitor's picture while Both sides shows: that side of every chosen
    point (Ctrl: the watched one only); a double-click, both sides. False if not shown."""
    if not showing(sh):
        return False
    tl = timeline_of(sh)
    if tl is None or not tl.points:
        return False
    side = "both" if double else ("out" if role == "source" else "in")
    if ctrl and tl.watch is not None:
        tl.point_side((tl.watch[0], tl.watch[1], side))
    else:
        tl.set_side(side)
    return True


for _k, _t in CHOICES:
    def _set(ctx, k=_k):
        set_shows(ctx.shell, k)
    _set.__doc__ = lambda t=_t: TX.tr("Trim shows {choice}: what the monitors show while edit points are chosen. Both sides: the source "
                                      "monitor the last frame before the watched point, the record monitor the first after it. This side: "
                                      "the record monitor the frame being trimmed. Off: neither changes.", choice=TX.tr(t))
    action(f"trim.shows_{_k}", lambda t=_t: TX.tr("Trim shows: {choice}", choice=TX.tr(t)))(_set)
del _k, _t


@action("trim.dual", "Trim: play both pictures")
def dual_toggle(ctx):
    """Dual Image Play, on or off: trimming a roll by playing (J, K, L), both monitors
    play in step, the end before the cut on the left and the start after it on the
    right, and the watched side is heard. Off, only the watched side plays."""
    sh = ctx.shell
    on = not dual(sh)
    sh.engine.set_preference(DUAL, on)
    sh.say(TX.tr("Trim plays both pictures") if on else TX.tr("Trim plays the watched picture only"))


@action("trim.watch_other", "Trim: watch the other side")
def watch_other(ctx):
    """In a roll, watch the other side of the cut: the one heard while trimming by
    playing, and the one that plays when only one does. The pointer over a monitor's
    picture chooses it too."""
    sh = ctx.shell
    watch_side(sh, "in" if watched(sh) == "out" else "out", say=True)


@action("trim.shows_next", "Trim shows: the next choice")
def shows_next(ctx):
    """Go round Trim shows' choices: Both sides, This side, Off."""
    keys = [k for k, _ in CHOICES]
    set_shows(ctx.shell, keys[(keys.index(shows(ctx.shell)) + 1) % len(keys)])
