"""Sound levels: each item's and each track's level and pan (its "editbrain.gain" and
"editbrain.pan", as the engine mixes them: a track's level times its item's, an item's
pan before its role's, its role's before its track's), set from the timeline's level
line and the Audio Mixer panel (kinds/mixer.py), and the scale both draw them on.

Levels are shown in dB, from +24 at the top to -60 just above the bottom, which is
silence (-inf, gain 0). A clip's own gain ("editbrain.clip_gain", Clip gain…) lifts or
lowers its sound everywhere it is used, before these."""

import math

from editbrain import text as TX
from .actions import action

PANEL = "mixer"
GAIN, PAN = "editbrain.gain", "editbrain.pan"
TOP_DB, BOTTOM_DB = 24.0, -60.0
STEP_DB, FINE_DB = 0.5, 0.05  # a level line or fader dragged, per pixel; Shift held


def db_of(gain):
    return 20 * math.log10(gain) if gain > 0 else -math.inf


def gain_of(db):
    return 0.0 if db <= BOTTOM_DB else round(10 ** (min(db, TOP_DB) / 20), 6)


def frac_of(db):
    """Where a level is on the scale: 0 at the bottom (silence), 1 at the top."""
    return 0.0 if db <= BOTTOM_DB else min(1.0, (db - BOTTOM_DB) / (TOP_DB - BOTTOM_DB))


def db_at(frac):
    return -math.inf if frac <= 0 else BOTTOM_DB + min(frac, 1.0) * (TOP_DB - BOTTOM_DB)


def db_text(db):
    if db == -math.inf or db <= BOTTOM_DB:
        return "-inf"
    if abs(db) < 0.05:
        return "0 dB"
    return f"{db:+.1f} dB"


ROLE_SHORT = {"FL": "L", "FR": "R", "FC": "C", "BL": "Ls", "BR": "Rs", "SL": "Ls", "SR": "Rs"}  # a channel role, said shortly


def role_pan(role, track):
    """Where a sound item plays with no pan of its own: its role's side (as the engine's
    role_mix: names ending L left, R right, the rest the center), moved by its track's pan."""
    side = (-1.0 if role.endswith("L") else 1.0 if role.endswith("R") else 0.0) if role else 0.0
    return max(-1.0, min(1.0, side + number(track.get("props"), PAN, 0.0)))


def pan_text(pan):
    n = round(pan * 100)
    return "C" if n == 0 else f"L{-n}" if n < 0 else f"R{n}"


def number(props, key, default):
    v = (props or {}).get(key)
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else default


def panel(shell):
    h = shell.widgets.get(PANEL)
    return h.instance if h is not None else None


def show_panel(ctx):
    """The Audio Mixer tab, beside the Bins panel (opened there if the layout has none)."""
    sh = ctx.shell
    if PANEL not in sh.widgets:
        sh.open_panel({"id": PANEL, "kind": PANEL, "title": TX.tr_later("Audio Mixer")}, next_to="bins" if "bins" in sh.widgets else None)
    h = sh.widgets.get(PANEL)
    if h is not None:
        sh.bring_forward(h)
    return h.instance if h is not None else None


@action("audio.mixer", "Audio Mixer")
def mixer_window(ctx):
    """Show the Audio Mixer beside the bins: a fader, a pan and a meter for each sound
    track of the record monitor's sequence, and the mix's meters and loudness."""
    show_panel(ctx)


def _mode(ctx, mode):
    p = panel(ctx.shell) or show_panel(ctx)
    if p is None:
        raise RuntimeError(TX.tr("the Audio Mixer didn't open"))
    p.ctx.set_args(mode=mode)
    p.refresh()


@action("audio.mixer_tracks", "Mixer sets the tracks")
def mixer_tracks(ctx):
    """The Audio Mixer's faders and pans set each track's own level and pan: everything
    on it."""
    _mode(ctx, "track")


@action("audio.mixer_clips", "Mixer sets the clips")
def mixer_clips(ctx):
    """The Audio Mixer's faders and pans set the level and pan of the item on each track
    under the record monitor's playhead (or the one chosen there in the timeline): that
    one use."""
    _mode(ctx, "clip")


CLIP_GAIN = "editbrain.clip_gain"  # a clip's own gain, linear, before its items' levels


@action("clip.gain", "Clip gain…")
def clip_gain(ctx, db=None, clips=None):
    """Lift or lower the chosen clips' sound everywhere they are used, before their
    levels in the timeline and the mixer: `db` from -60 to +24 (0 takes it off; none
    asks). `clips`, else the bin's chosen clips, the timeline's chosen items' clips or the
    source monitor's clip. One undo step."""
    from .colour import clips_here
    clips = [int(c) for c in clips] if clips else clips_here(ctx)
    now = db_of(number(ctx.engine.object(clips[0]).get("props"), CLIP_GAIN, 1.0))
    if db is None:
        from PySide6 import QtWidgets
        n = len(clips)
        db, ok = QtWidgets.QInputDialog.getDouble(ctx.shell.windows[0], TX.tr("Clip gain"), TX.trn("Gain for {n} clip, in dB (before its levels):", "Gain for {n} clips, in dB (before its levels):", n),
                                                  0.0 if now == -math.inf else round(now, 1), BOTTOM_DB, TOP_DB, 1)
        if not ok:
            return None
    db = float(db)
    if not BOTTOM_DB <= db <= TOP_DB:
        raise RuntimeError(TX.tr("clip gain is {BOTTOM_DB} to +{TOP_DB} dB, not {db}", BOTTOM_DB=f"{BOTTOM_DB:g}", TOP_DB=f"{TOP_DB:g}", db=f"{db:g}"))
    value = None if abs(db) < 0.05 else gain_of(db)
    set_levels(ctx.engine, [(c, CLIP_GAIN, value) for c in clips], TX.tr("clip gain"))
    n = len(clips)
    ctx.shell.say(f"{n} clip{'s' if n != 1 else ''}: gain {db_text(db)}")
    return db


def set_levels(engine, changes, label):
    """Set several items' or tracks' levels or pans as one undo step (SetProperties):
    [(target, key, value or None to take it off)]."""
    if changes:
        engine.set_properties(changes, label)
