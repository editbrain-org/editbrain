"""Keyframes in the shell: an item's `editbrain.keys` (engine.md, Keyframes) as the
Inspector and the timeline's keyframe drawers show them.

What a setting is at a time, and every change to a key, is the engine's (GetKeyValues,
SetKey, MoveKeys, DeleteKeys, SetKeyInterp, SetKeyHandle, ReduceKeys): `Curves` asks for
the lines a panel draws, many times in one query, and keeps the answers until what they
were asked of changes. Here are the names: each setting that can move has a label, a
color (its line in the drawer, its solo button in the Inspector), its parts, and how it
is shown: opacity as percent, level in dB. A drawer shows every keyed setting's line
overlaid, its track's default always (opacity on picture, level on sound); soloing one
narrows it to that line."""

import copy

from editbrain import text as TX

KEYFRAMES = "editbrain.keys"
FLICKS = 705_600_000
# Each track's soloed setting, {track id: setting} (none: solo off, every line shown): a
# view value on the sequence (kept with the project, never an undo step).
LANES = "editbrain.key_lanes"
# Each track's drawer open, {track id: its height in pixels}: a view value on the sequence.
DRAWERS = "editbrain.key_drawers"
# Each track's drawer showing its own keys or its clips', {track id: "track" or "clip"}: a
# view value on the sequence. Absent, a sound track shows its own (its mix, across its
# cuts) and a picture track its clips' (each shot's); a picture track's own keys are its
# montage (opacity and Transform on the whole track).
MODES = "editbrain.key_modes"
MODE_DEFAULT = {"Audio": "track", "Video": "clip"}
# What a picture track's own keys may move (the engine's TRACK_PICTURE_KEYS).
TRACK_PICTURE = ("opacity", "position", "scale", "rotation")
DEFAULT = {"Video": "opacity", "Audio": "level"}
INTERPS = ("linear", "hold", "bezier", "auto", "ease_in", "ease_out")
INTERP_TITLES = {"linear": TX.tr_later("Linear"), "hold": TX.tr_later("Hold"), "bezier": TX.tr_later("Bezier"), "auto": TX.tr_later("Auto Bezier"), "ease_in": TX.tr_later("Ease in"), "ease_out": TX.tr_later("Ease out")}

# name: (label, parts' labels, shown as (times, unit), the drawer's range (lo, hi) in what
# is shown, color). Picture settings in SetCompositing's units, sound's level in dB.
SETTINGS = {
    "opacity": (TX.tr_later("Opacity"), ("",), (100, "%"), (0, 100), "#f2f2f2"),
    "position": (TX.tr_later("Position"), ("X", "Y"), (1, "px"), (-1920, 1920), "#5aa9ff"),
    "scale": (TX.tr_later("Scale"), ("X", "Y"), (100, "%"), (0, 400), "#61d07a"),
    "rotation": (TX.tr_later("Rotation"), ("",), (1, "°"), (-180, 180), "#ffa64d"),
    "anchor": (TX.tr_later("Anchor"), ("X", "Y"), (1, "px"), (-960, 960), "#3fd1c4"),
    "crop": (TX.tr_later("Crop"), (TX.tr_later("Left"), TX.tr_later("Right"), TX.tr_later("Top"), TX.tr_later("Bottom")), (100, "%"), (0, 50), "#ff7fb0"),
    "corner_radius": (TX.tr_later("Corners"), ("",), (1, "px"), (0, 100), "#c9a37c"),
    "border_width": (TX.tr_later("Border width"), ("",), (1, "px"), (0, 50), "#c9a37c"),
    "border_opacity": (TX.tr_later("Border opacity"), ("",), (100, "%"), (0, 100), "#c9a37c"),
    "shadow_opacity": (TX.tr_later("Shadow opacity"), ("",), (100, "%"), (0, 100), "#a99bd9"),
    "shadow_distance": (TX.tr_later("Shadow distance"), ("",), (1, "px"), (0, 100), "#a99bd9"),
    "shadow_angle": (TX.tr_later("Shadow angle"), ("",), (1, "°"), (-180, 180), "#a99bd9"),
    "shadow_softness": (TX.tr_later("Shadow softness"), ("",), (1, "px"), (0, 100), "#a99bd9"),
    "mask_centre": (TX.tr_later("Mask center"), ("X", "Y"), (100, "%"), (0, 100), "#b6e05a"),
    "mask_size": (TX.tr_later("Mask size"), (TX.tr_later("Width"), TX.tr_later("Height")), (100, "%"), (0, 100), "#b6e05a"),
    "mask_feather": (TX.tr_later("Mask feather"), ("",), (1, "px"), (0, 200), "#b6e05a"),
    "level": (TX.tr_later("Level"), ("",), (1, "dB"), (-60, 24), "#f5d742"),
    "pan": (TX.tr_later("Pan"), ("",), (100, ""), (-100, 100), "#4fd6ff"),
}
# A sound track's place in a surround mix (docs/audio-engine.md, A surround output): how
# far back, how much from the center speaker, how much to the LFE. Drawn in colors other
# sound lines do not use, borrowed from picture settings a sound track never has.
SETTINGS["pan_depth"] = (TX.tr_later("Depth"), ("",), (100, "%"), (0, 100), SETTINGS["scale"][4])
SETTINGS["pan_center"] = (TX.tr_later("Center"), ("",), (100, "%"), (0, 100), SETTINGS["anchor"][4])
SETTINGS["lfe"] = (TX.tr_later("LFE send"), ("",), (100, "%"), (0, 100), SETTINGS["crop"][4])
# Variable speed (docs/speed-spec.md, step 6): percent, kept as percent; drawn in rotation's
# orange (the two are seldom keyed on one item), so no color of its own.
SETTINGS["speed"] = (TX.tr_later("Speed"), ("",), (1, "%"), (0, 400), SETTINGS["rotation"][4])
# Stabilizing's strength (docs/compositing-audio-spec.md, step 9): in anchor's teal (an anchor is
# seldom keyed on a stabilized item), so no color of its own.
SETTINGS["stabilize.strength"] = (TX.tr_later("Stabilize strength"), ("",), (100, "%"), (0, 100), SETTINGS["anchor"][4])
EFFECT_COLOUR = "#d47cff"


def _told(row):
    """A table's row with its label and its parts' names in the language chosen."""
    return (TX.tr(row[0]), tuple(TX.tr(p) if p else p for p in row[1])) + tuple(row[2:])


def info(name, effects=None):
    """(label, parts, (times, unit), (lo, hi), color) for a setting; an effect's setting
    ("effect.<n>.<setting>") from `effects`, I.EFFECT_KINDS-style rows by kind if given."""
    if name in SETTINGS:
        return _told(SETTINGS[name])
    if name.startswith("effect."):
        _, n, setting = (name.split(".") + ["", ""])[:3]
        title, times, lo, hi = setting.replace("_", " ").title(), 1, 0, 100
        for row in (effects or {}).get(int(n) if n.isdigit() else -1, ()):
            if row[0] == setting:
                title, lo, hi, times = row[1], row[2] * row[5], row[3] * row[5], row[5]
                break
        return (TX.tr("Effect {number} {setting}", number=int(n) + 1 if n.isdigit() else "?", setting=TX.tr(title)), ("",), (times, ""), (lo, hi), EFFECT_COLOUR)
    if name.startswith("matte."):
        # A mask shape's setting ("matte.<id>.<setting>", engine::matte): as the
        # Inspector's mask stack shows it.
        _, n, setting = (name.split(".") + ["", ""])[:3]
        row = MATTE_SETTINGS.get(setting, (setting.replace("_", " "), ("",), (1, ""), (0, 1)))
        row = _told(row)
        return (TX.tr("Mask {number} {setting}", number=n, setting=row[0]), row[1], row[2], row[3], SETTINGS["mask_centre"][4])
    return (name, ("",), (1, ""), (0, 1), "#999999")


# A mask shape's keyed settings: (label, parts, shown as, the drawer's range). "points" is
# the whole shape a key (its line the first point's across).
MATTE_SETTINGS = {
    "centre": (TX.tr_later("center"), ("X", "Y"), (100, "%"), (0, 100)), "size": (TX.tr_later("size"), (TX.tr_later("Width"), TX.tr_later("Height")), (100, "%"), (0, 200)),
    "rotation": (TX.tr_later("rotation"), ("",), (1, "°"), (-180, 180)), "roundness": (TX.tr_later("corners"), ("",), (1, "px"), (0, 100)),
    "feather_inner": (TX.tr_later("feather inside"), ("",), (1, "px"), (0, 200)), "feather_outer": (TX.tr_later("feather outside"), ("",), (1, "px"), (0, 200)),
    "opacity": (TX.tr_later("opacity"), ("",), (100, "%"), (0, 100)), "points": (TX.tr_later("shape"), ("",), (100, "%"), (-50, 50)),
    # A key's (the Keyer panel).
    "colour": (TX.tr_later("key color"), ("R", "G", "B"), (255, ""), (0, 255)), "tolerance": (TX.tr_later("tolerance"), ("",), (100, "%"), (0, 100)),
    "softness": (TX.tr_later("softness"), ("",), (100, "%"), (0, 100)), "saturation": (TX.tr_later("saturation"), (TX.tr_later("Low"), TX.tr_later("High")), (100, "%"), (0, 200)),
    "brightness": (TX.tr_later("brightness"), (TX.tr_later("Low"), TX.tr_later("High")), (100, "%"), (0, 100)), "clip": (TX.tr_later("clip"), (TX.tr_later("Black"), TX.tr_later("White")), (100, "%"), (0, 100)),
    "grow": (TX.tr_later("shrink/grow"), ("",), (1, "px"), (-20, 20)), "blur": (TX.tr_later("blur"), ("",), (1, "px"), (0, 20)), "gamma": (TX.tr_later("gamma"), ("",), (1, ""), (0, 3)),
}


def label(name, effects=None):
    return info(name, effects)[0]


def colour(name):
    return info(name)[4]


def shown(name, v):
    """A value as it is shown (opacity 0.5 as 50)."""
    return v * info(name)[2][0]


def stored(name, v):
    """A shown value as it is kept."""
    return v / info(name)[2][0]


def of(props):
    """An item's keys, {setting: [key dicts]} (copies), from its props."""
    keys = (props or {}).get(KEYFRAMES)
    return copy.deepcopy(keys) if isinstance(keys, dict) else {}


def parts(v):
    return list(v) if isinstance(v, (list, tuple)) else [v]


def source_time(owner, t):
    """Timeline time `t` (flicks) as an item's clip time, its keys' time; a track's keys
    are in the sequence's own time."""
    if "source_in" not in owner:
        return t
    from editbrain_shell import speed as SP
    return SP.source_at(owner, t)


def timeline_time(owner, at):
    if "source_in" not in owner:
        return at
    from editbrain_shell import speed as SP
    return SP.time_of(owner, at)


def covers(owner, t):
    if "source_in" not in owner:
        return t >= 0  # a track: the whole sequence
    return owner["start"] <= t < owner["start"] + owner["dur"]


def track_keys(track, view):
    """Whether a track's drawer shows its own keys (a sound track's mix, a picture track's
    montage), not its clips'."""
    if track.get("clip_view"):  # a clip's own tracks, on the Source tab: its keys
        return False
    mode = (view.get(MODES) or {}).get(str(track["id"])) or MODE_DEFAULT.get(track.get("kind"), "clip")
    return mode == "track"


def key_index(keys, at):
    return next((i for i, k in enumerate(keys) if k["at"] == at), None)


def next_after(keys, at):
    return next((k["at"] for k in keys if k["at"] > at), None)


def previous_before(keys, at):
    return next((k["at"] for k in reversed(keys) if k["at"] < at), None)


def solo_of(view, track):
    """The setting a track's drawer is soloed on, or None (solo off: every line)."""
    return (view.get(LANES) or {}).get(str(track["id"])) or None


def drawn(track, view):
    """The settings a track's drawer shows, in drawing order (the default first, under
    the rest): solo on, that one; else its default and every setting its items have keys
    for (all lines overlaid)."""
    solo = solo_of(view, track)
    if solo:
        return [solo]
    out = [DEFAULT.get(track.get("kind"), "opacity")]
    owners = [track] if track_keys(track, view) else track.get("items", [])
    for it in owners:
        for name in of(it.get("props")):
            if name not in out:
                out.append(name)
    return out


def target(track, view):
    """The setting Add keyframe puts a key on for a track: its solo, else its default."""
    return solo_of(view, track) or DEFAULT.get(track.get("kind"), "opacity")


# A step of the up and down keys for a chosen key's value, in what is shown (Shift ten).
STEPS = {"opacity": 1, "scale": 1, "position": 1, "anchor": 1, "rotation": 1, "crop": 0.5, "level": 1, "pan": 1, "mask_centre": 0.5, "mask_size": 0.5}


def step(name):
    return STEPS.get(name, 1)


class Curves:
    """Settings' values over time, asked of the engine (GetKeyValues) and kept: a panel
    says which lines it draws and at which times, the times not yet known are asked for
    in one query, and what is known of an owner is dropped when it changes (`sig`, what
    the panel knows of it: where it is, its speed, its keys)."""

    MOST = 4000  # times asked of one line at once

    def __init__(self, engine):
        self.engine = engine
        self.kept = {}  # (owner id, setting) -> {"sig", "step", "values": {time: parts or None}, "keys": [..]}

    def entry(self, owner, name, sig, step):
        e = self.kept.get((owner, name))
        if e is None or e["sig"] != sig or e["step"] != step:
            e = self.kept[(owner, name)] = {"sig": sig, "step": step, "values": {}, "keys": None, "keyed": False}
        return e

    def fill(self, wants, believed=None):
        """`wants`: [(owner id, setting, sig, step, [times of the sequence], [more times])].
        Asks the engine for the times not known, and then for the further ones too (the
        times either side, so a scroll does not ask again at once). With `believed`,
        {(owner, setting): its keys as the panel has them}, an answer about other keys is
        used once and not kept."""
        asks = []
        for owner, name, sig, step, times, *more in wants:
            e = self.entry(owner, name, sig, step)
            if len(e["values"]) > 5 * self.MOST:
                e["values"] = {}
            missing = [t for t in times if t not in e["values"]]
            if missing or e["keys"] is None:
                further = [t for t in (more[0] if more else ()) if t not in e["values"] and t not in missing]
                asks.append((e, owner, name, (missing + further)[:self.MOST]))
        if not asks:
            return
        try:
            got = self.engine.key_values([(owner, name, times, True) for _, owner, name, times in asks])
        except Exception:  # noqa: BLE001  (gone, or the owner is: nothing to draw)
            return
        for (e, owner, name, times), row in zip(asks, got):
            e["values"].update(zip(times, row["values"]))
            e["keys"], e["keyed"] = row["keys"], row["keyed"]
            mine = (believed or {}).get((owner, name))
            if mine is not None and [(k["at"], parts(k["v"])) for k in mine] != [(k["at"], k["v"]) for k in row["keys"]]:
                e["sig"] = None  # the engine has other keys than the panel: asked again next time

    def value(self, owner, name, t):
        """What is known of `name` at sequence time `t`: its parts, or None."""
        e = self.kept.get((owner, name))
        return e["values"].get(t) if e else None

    def key(self, owner, name, at):
        """A key as the engine gave it ({"at", "time", "v", "i", "in", "out"}: the slopes it
        moves with), by its own time; None if not known."""
        e = self.kept.get((owner, name))
        return next((k for k in (e["keys"] if e and e["keys"] else []) if k["at"] == at), None)

    def forget(self):
        self.kept = {}
