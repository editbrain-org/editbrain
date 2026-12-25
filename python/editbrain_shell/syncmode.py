"""Sync mode: picture and sound synced by eye and ear, one clip after another.

Turn it on (Clip ▸ Sync ▸ Sync mode, the Sync panel, or a bin's right-click). The record
monitor and the timeline show a sequence of its own, "Sync mode", with a bar saying the
next step:

1. Double-click a clip with picture in a bin: all of it goes into the timeline, end to
   end, whatever its marks, its own sound with it as scratch on the first sound tracks.
2. Mark in on the record monitor at the picture's sync point: the clapper closing, a
   word's first frame.
3. Double-click the sound clip: it loads into the source monitor. Mark in on the sound's
   sync point, then double-click it again: it drops into the timeline below the
   scratch, the two marks lined up, as much of it as fits under the picture.
4. Slip the sound until it is right: comma and period a frame earlier or later, with
   Shift a quarter of a frame (or the timeline's slip as usual).
5. Enter: a synced clip is made beside the picture's in its bin (MakeSyncedClip), and
   the timeline is cleared for the next one.

Esc clears what is in the timeline; turning the mode off puts the monitors back.

Each step is one engine command (SyncByHand: "picture", "sound", "slip", "make", "clear",
"end"): the sequence, where the sound goes and how it slips are the engine's. Here: which
step a double-click or a key is, the monitors shown, and the bar.
"""

from PySide6 import QtWidgets

from editbrain import text as TX
from editbrain_shell import controls as C

from . import actions as A
from .actions import action



def state(sh):
    """{"seq", "picture" (clip id), "pic_len", "sound" (clip id or None), "was"
    (what the record monitor had)} while Sync mode is on."""
    return getattr(sh, "sync_mode", None)


def refresh(sh):
    for b in list(getattr(sh, "sync_bars", [])):
        try:
            b.follow()
        except RuntimeError:
            sh.sync_bars.remove(b)


def step_text(m):
    if m is None:
        return ""
    if not m.get("picture"):
        return "<b>Sync mode</b> · 1 Double-click a clip with picture in a bin"
    if not m.get("sound"):
        return ("<b>Sync mode</b> · 2 Mark in at the picture's sync point · 3 Double-click the sound clip, mark in at its sync point, "
                "and double-click it again")
    return "<b>Sync mode</b> · 4 Slip the sound: , and . a frame, with Shift a quarter frame · Enter makes the synced clip"


def turn_on(ctx):
    sh = ctx.shell
    if state(sh) is not None:
        return
    was = sh.monitor_states["record"].sequence
    sh.sync_mode = {"seq": None, "rate": None, "picture": None, "pic_len": 0, "sound": None, "was": was}
    refresh(sh)
    sh.say(TX.tr("Sync mode: double-click a clip with picture in a bin"))


def turn_off(ctx):
    sh, e = ctx.shell, ctx.engine
    m = state(sh)
    if m is None:
        return
    sh.sync_mode = None
    try:
        if m.get("was"):
            e.set_monitor("record")
            e.play_sequence(m["was"])
        e.sync_by_hand("end")
    except Exception as ex:  # noqa: BLE001
        sh.say(TX.tr("sync mode: {problem}", problem=ex))
    refresh(sh)


def take(sh, got):
    """Sync mode as the engine answers it (SyncByHand), kept for the bar."""
    m = state(sh)
    m.update(seq=got["sequence"] or None, rate=tuple(got["rate"]), picture=got["picture"] or None, pic_len=got["picture_length"],
             sound=got["sound"] or None, scratch=got["scratch"])
    refresh(sh)
    return got


def clear(ctx):
    """The timeline emptied for the next clip."""
    sh = ctx.shell
    if state(sh).get("seq"):
        take(sh, ctx.engine.sync_by_hand("clear"))


def tracks_of(e, clip):
    """A clip's tracks by name (a subclip's, the clip it plays: GetClips)."""
    info = e.clips([clip])
    return list(info[0].get("tracks") or []) if info else []


def double_click(ctx, row):
    """A bin's double-click while Sync mode is on: True when it was taken."""
    sh, e = ctx.shell, ctx.engine
    m = state(sh)
    if m is None or row.get("kind") != "editbrain.clip":
        return False
    clip = row["id"]
    names = tracks_of(e, clip)
    try:
        if any(n.startswith("V") for n in names) and clip != m.get("sound_loaded"):
            place_picture(ctx, clip)
        elif any(n.startswith("A") for n in names):
            src = sh.monitor_states["source"]
            if src.target == clip and src.mark_in is not None:
                drop_sound(ctx, clip)
            else:
                e.set_monitor("source")
                e.play_clip(clip)
                m["sound_loaded"] = clip
                sh.say(TX.tr("mark in at the sound's sync point, then double-click it again"))
        else:
            return False
    except Exception as ex:  # noqa: BLE001
        sh.say(TX.tr("sync mode: {problem}", problem=ex))
    return True


def place_picture(ctx, clip):
    """All of a clip with picture into Sync mode's sequence (made at the picture's rate),
    shown in the record monitor from its start."""
    sh, e = ctx.shell, ctx.engine
    m = state(sh)
    had = m.get("seq")
    take(sh, e.sync_by_hand("picture", clip))
    e.set_monitor("record")
    if m["seq"] != had:
        e.play_sequence(m["seq"])
    e.seek_frame(0)
    sh.say(TX.tr("mark in at the picture's sync point"))


def drop_sound(ctx, clip):
    """The sound clip below the picture's scratch, its mark in at the picture's; the
    record monitor at the sync point."""
    sh, e = ctx.shell, ctx.engine
    m = state(sh)
    got = take(sh, e.sync_by_hand("sound", clip))
    m.pop("sound_loaded", None)
    e.set_monitor("record")
    e.seek_frame(got["at"] // frame_flicks(sh))
    sh.say(TX.tr("slip the sound until it is right, then Enter"))


def slip(ctx, frames=0, quarter=0):
    sh = ctx.shell
    m = state(sh)
    if m and m.get("sound"):
        take(sh, ctx.engine.sync_by_hand("slip", frames=frames, quarters=quarter))


def frame_flicks(sh):
    return sh.monitor_states["record"].frame_flicks()


def finish(ctx):
    sh = ctx.shell
    got = take(sh, ctx.engine.sync_by_hand("make"))
    sh.say(TX.tr("made {name}: double-click the next clip with picture", name=got['name']))
    return got["made"]


def key(sh, key):
    """Sync mode's keys: , . slip (Shift: a quarter frame), Enter makes the clip, Esc
    clears the timeline. True when taken."""
    m = state(sh)
    if m is None:
        return False
    ctx = A.Context(sh, sh.focused_panel())
    try:
        if key in (",", ".") and m.get("sound"):
            slip(ctx, frames=-1 if key == "," else 1)
        elif key in ("shift+,", "shift+.") and m.get("sound"):
            slip(ctx, quarter=-1 if key == "shift+," else 1)
        elif key == "enter" and m.get("sound"):
            finish(ctx)
        elif key == "escape" and m.get("picture"):
            clear(ctx)
        else:
            return False
    except Exception as ex:  # noqa: BLE001
        sh.say(TX.tr("sync mode: {problem}", problem=ex))
    return True


class Bar(C.Banner):
    """Across the top of the timeline while Sync mode is on: a banner (docs/design-guide.md,
    rule 7), its keys in chips, not in the buttons' words."""

    def __init__(self, sh):
        super().__init__(C.ShellCtx(sh), TX.tr("Sync mode"), "", tone="warn",
                         buttons=[(TX.tr("Make the synced clip"), lambda: run(self.sh, finish), "primary", TX.tr("Enter")),
                                  (TX.tr("Clear"), lambda: run(self.sh, clear), "secondary", TX.tr("Esc")),
                                  (TX.tr("Turn off Sync mode"), lambda: run(self.sh, turn_off), "ghost", False)])
        self.sh = sh
        self.setObjectName("syncModeBar")
        self.done = self.buttons[0]
        self.hide()
        if not hasattr(sh, "sync_bars"):
            sh.sync_bars = []
        sh.sync_bars.append(self)

    def follow(self):
        m = state(self.sh)
        self.setVisible(m is not None)
        if m is not None:
            self.set_text(TX.tr("Sync mode"), step_text(m))
            self.done.setEnabled(bool(m.get("sound")))


def run(sh, fn):
    try:
        fn(A.Context(sh, sh.focused_panel()))
    except Exception as ex:  # noqa: BLE001
        sh.say(TX.tr("sync mode: {problem}", problem=ex))


@action("sync.mode", "Sync mode")
def mode_action(ctx):
    """Sync picture and sound by eye and ear, one clip after another: double-click a
    picture clip, mark in at its sync point, double-click the sound clip, mark in at its
    sync point and double-click it again, slip, Enter. On or off."""
    if state(ctx.shell) is None:
        turn_on(ctx)
    else:
        turn_off(ctx)


@action("sync.by_marks", "Sync by marks")
def by_marks(ctx, clips=()):
    """Two chosen clips, one with picture and one with sound, each with a mark in at the
    sync point: a synced clip of them, beside the picture's in its bin."""
    got = ctx.engine.sync_pairs(list(clips), "marks")
    ctx.shell.say(f"made {got['names'][0] or 'the synced clip'}")
    return got["made"][0]


@action("clip.sound_tracks", "Sound tracks that play…")
def sound_tracks(ctx, clips=()):
    """Which of a clip's sound tracks its cuts play from now on (the rest come in turned
    off, one switch away; a synced clip's scratch tracks start so). Sync is untouched."""
    e = ctx.engine
    clips = list(clips)
    if not clips:
        raise RuntimeError(TX.tr("choose a clip in a bin"))
    o = e.object(clips[0])
    tracks = [t for t in o["props"].get("editbrain.tracks") or [] if t["name"].startswith("A")]
    if not tracks:
        raise RuntimeError(TX.tr("that clip has no sound"))
    levels = o["props"].get("editbrain.source_levels") or {}
    d = QtWidgets.QDialog(ctx.shell.windows[0] if getattr(ctx.shell, "windows", None) else None)
    d.setWindowTitle(TX.tr("Sound tracks that play · {name}", name=o["props"].get("editbrain.name", "")))
    lay = QtWidgets.QVBoxLayout(d)
    lay.addWidget(QtWidgets.QLabel(TX.tr("Cuts of it from now on play the ticked tracks; the rest come in turned off.\nCuts already made keep theirs (Turn on in the timeline).")))
    ticks = {}
    for t in tracks:
        label = t["name"] + (f"  ·  {t['label']}" if t.get("label") else "")
        b = QtWidgets.QCheckBox(label)
        b.setChecked(not (levels.get(t["name"]) or {}).get("off"))
        ticks[t["name"]] = b
        lay.addWidget(b)
    ok = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.StandardButton.Ok | QtWidgets.QDialogButtonBox.StandardButton.Cancel)
    ok.accepted.connect(d.accept)
    ok.rejected.connect(d.reject)
    lay.addWidget(ok)
    if not d.exec():
        return None
    play = [n for n, b in ticks.items() if b.isChecked()]
    e.set_clip_audio(clips, play)
    return play
