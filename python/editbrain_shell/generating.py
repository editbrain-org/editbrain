"""Editing waits while a shot is made on this machine.

ComfyUI on this machine wants the card to itself, and so does playback, so a local make
has it: from before ComfyUI starts until the shot is in the Generated bin and ComfyUI has
stopped, the engine says so in the "gen.making" preference (its Generate, whoever asks:
the Make box, a script or an AI), stops playback and keeps it stopped, and lets go of its
decoded frames, giving the card's memory to the model. Here, while the preference is set:
- a bar across the top of every window says what is being made, for how long so far and
  about how long in all, "editing is back when it's in", with Stop making (the engine's
  CancelGenerate);
- the monitors and the timeline are grayed and take no clicks or keys, and the commands
  that play or edit are refused, saying why (the bins can still be browsed and sorted).
When "gen.making" goes, all of it goes. No cover is drawn over the
monitors: the engine draws their pictures into windows of its own, which Qt can't paint
over, so they are grayed under the bar instead.

A fast-tracked ingest ("Fast-track: I'm not editing" in the jobs pop-up)
holds them the same way: the engine's status says so
(`ingest_fast_track`), a bar says why with Back to editing, playback stops, the monitors
and the timeline are grayed and the same commands are refused, until it is turned off or
the ingest is done."""

import json
import time

from PySide6 import QtCore, QtWidgets

from editbrain import text as TX
from editbrain_shell import controls as C

MAKING = "gen.making"
# The commands refused while making: those that play, edit, render or change what the
# monitors show. The bins, panels, help and settings go on.
HELD = ("editbrain.", "timeline.", "transition.", "title.", "colour.", "inspector.", "monitor.", "playback.", "sequence.",
        "output.render", "project.open", "project.new", "project.close", "shell.screening", "audio.mixer_")
HELD_KINDS = ("monitor", "timeline")


FAST_SAID = TX.tr_later("fast-tracking ingest: playback and the timeline wait until it's done (or Back to editing)")


def held(shell, name):
    """Why command `name` is refused now, or None."""
    m = getattr(shell, "generating", None)
    fast = getattr(shell, "fast_track", False)
    if not (m or fast) or not any(name.startswith(p) for p in HELD):
        return None
    if m:
        return TX.tr("making “{label}” on this machine: editing is back when it's in (or Stop making)", label=m['label'] if 'label' in m else TX.tr("a shot"))
    return TX.tr(FAST_SAID)


def editing_held(shell):
    """Whether the monitors and the timeline are held now (a shot made here, or a
    fast-tracked ingest)."""
    return bool(getattr(shell, "generating", None) or getattr(shell, "fast_track", False))


def grey(shell):
    """The monitors and the timeline grayed while held, back after."""
    for h in shell.widgets.values():
        if h.panel.get("kind") in HELD_KINDS:
            h.setEnabled(not editing_held(shell))


class Bar(C.Banner):
    """Across the top of a window while a shot is made here: a banner (docs/design-guide.md,
    rule 7)."""

    def __init__(self, shell):
        super().__init__(C.ShellCtx(shell), TX.tr("Generating"), "", tone="info", buttons=[(TX.tr("Stop making"), lambda: stop(self.shell), "secondary", False)])
        self.shell = shell
        self.setObjectName("generatingBar")
        self.progress = self.insert(QtWidgets.QProgressBar())
        self.progress.setRange(0, 1000)
        self.progress.setTextVisible(False)
        self.progress.setFixedWidth(220)
        self.stop = self.buttons[0]

    def follow(self, m):
        so_far = max(0, int(time.time() - float(m.get("started", time.time()))))
        about = int(m.get("about_s") or 0)
        left = max(0, about - so_far)
        when = (TX.tr("about {minutes} min left", minutes=max(1, round(left / 60))) if left >= 60 else TX.tr("about {seconds} s left", seconds=left)) if left else TX.tr("nearly done")
        self.text.setText(TX.tr("Making “{label}” on this machine · {state} · {when} · editing is back when it's in", label=m['label'] if 'label' in m else TX.tr("a shot"),
                                state=m['state'] if 'state' in m else TX.tr("making"), when=when))
        self.progress.setValue(min(990, int(1000 * so_far / about)) if about else 0)


def follow(shell, value):
    """The preference changed: editing waits, or goes on again."""
    was = getattr(shell, "generating", None)
    shell.generating = value or None
    for w in shell.windows:
        bar = getattr(w, "generating_bar", None)
        if shell.generating:
            if bar is None:
                bar = w.generating_bar = Bar(shell)
                w.column.insertWidget(0, bar)
            bar.follow(shell.generating)
            bar.show()
        elif bar is not None:
            bar.hide()
    grey(shell)
    if shell.generating and not was:
        shell.say(TX.tr("Making “{label}” on this machine: playback waits until it's in", label=shell.generating['label'] if 'label' in shell.generating else TX.tr("a shot")))
        timer = getattr(shell, "generating_timer", None)
        if timer is None:
            timer = shell.generating_timer = QtCore.QTimer(interval=1000)
            timer.timeout.connect(lambda: follow(shell, shell.generating) if shell.generating else timer.stop())
        timer.start()
    elif was and not shell.generating:
        shell.say(TX.tr("The shot is in: editing goes on"))


def hold_playback(shell):
    """Stop both monitors, the active one active again after."""
    e = shell.engine
    try:
        active = next(({1: "record", 2: "source"}.get(m.monitor) for m in e.status().monitors if m.active), None)
    except Exception:  # noqa: BLE001
        active = None
    try:
        for m in ("record", "source"):
            try:
                e.set_monitor(m)
                e.pause()
            except Exception:  # noqa: BLE001  (nothing open on it: nothing playing)
                pass
    finally:
        if active:
            try:
                e.set_monitor(active)
            except Exception:  # noqa: BLE001
                pass


def on_transport(shell):
    """Something started playing while an ingest is fast-tracked (a key the engine takes
    itself): stopped. While a shot is made here the engine stops it itself."""
    if getattr(shell, "fast_track", False) and shell.playing:
        hold_playback(shell)


class FastBar(C.Banner):
    """Across the top of a window while an ingest is fast-tracked: why editing waits (a
    banner: docs/design-guide.md, rule 7)."""

    def __init__(self, shell):
        super().__init__(C.ShellCtx(shell), "Fast-track", "", tone="warn", buttons=[(TX.tr("Back to editing"), lambda: stop_fast(self.shell), "primary", False)])
        self.shell = shell
        self.setObjectName("fastTrackBar")
        self.text.setWordWrap(True)
        self.back = self.buttons[0]
        self.back.setToolTip(TX.tr("Turn fast-track off: ingest carries on gently, playback and the timeline are back"))

    def follow(self, left):
        self.text.setText(TX.trn("Fast-tracking ingest: decoding on the graphics card, transcodes at full speed; transcription, "
                                 "proxies and pictures for the bins wait · {n} file to go · playback and the timeline are back when it's done",
                                 "Fast-tracking ingest: decoding on the graphics card, transcodes at full speed; transcription, "
                                 "proxies and pictures for the bins wait · {n} files to go · playback and the timeline are back when it's done", left) if left else
                          TX.tr("Fast-tracking ingest: decoding on the graphics card, transcodes at full speed; transcription, "
                                "proxies and pictures for the bins wait · playback and the timeline are back when it's done"))


def stop_fast(shell):
    """Back to editing: fast-track off."""
    try:
        shell.engine.fast_track_ingest(False)
    except Exception as e:  # noqa: BLE001
        shell.say(f"fast-track: {e}")


def follow_fast(shell, status):
    """The engine's status: a fast-tracked ingest holds editing, or no longer does."""
    on = bool(getattr(status, "ingest_fast_track", False))
    was = getattr(shell, "fast_track", False)
    shell.fast_track = on
    left = sum(1 for j in status.ingest if j.state in ("queued", "running")) if on else 0
    for w in shell.windows:
        bar = getattr(w, "fast_track_bar", None)
        if on:
            if bar is None:
                bar = w.fast_track_bar = FastBar(shell)
                w.column.insertWidget(0, bar)
            bar.follow(left)
            bar.show()
        elif bar is not None:
            bar.hide()
    if on == was:
        return
    grey(shell)
    if on:
        hold_playback(shell)
        shell.say(TX.tr("Fast-tracking ingest: playback and the timeline wait until it's done"))
    else:
        shell.say(TX.tr("Fast-track off: editing goes on") if any(j.state in ("queued", "running") for j in status.ingest) else TX.tr("Fast-track off: editing goes on (the ingest is done)"))


def stop(shell):
    """Stop making: the make ends, ComfyUI stops, editing goes on."""
    m = getattr(shell, "generating", None)
    if m:
        if isinstance(m.get("id"), int):  # a make's job (Set up ComfyUI's test shot has none)
            shell.engine.cancel_generate(m["id"])
        shell.say(f"Stopping “{m.get('label', 'a shot')}”")


def parse(value_json, removed):
    return None if removed else json.loads(value_json or "null")
