"""An item's speed change as the engine says it (docs/speed-spec.md): what a retimed
item says beside its name and the clip it uses come with the item ("retime", on the
items GetTimeline gives); which clip time plays at a moment of it, and when a clip time
or a file frame plays, is asked of the engine (GetItemTimes) once for an item as it is
and kept until the item changes (the shell's engine, `use`, unless a call names one).
Nothing of the speed's arithmetic is here.

An item at 100% plays its clip one for one from its source in: that needs no asking."""

from editbrain import text as TX

SPEED = "editbrain.speed"  # the item property: {"rate": [num, den], "frames", "sound"}
ITEM_KEYS = "editbrain.keys"  # an item property (its keyframes), not a preference
KEPT_ITEMS = 512  # items whose answers are kept


def retime(item):
    """The engine's account of an item's speed change, or None at 100%."""
    return item.get("retime") or None


def ramp(item):
    """Whether its speed is a ramp (speed keyframes)."""
    return bool((retime(item) or {}).get("ramp"))


def rate(item):
    """(num, den) of an item's speed change, or None at 100% (a ramp alone too)."""
    r = (retime(item) or {}).get("rate")
    return (r[0], r[1]) if r else None


def percent(item):
    """Its speed as a percentage (100.0 without one; a ramp's at its start)."""
    r = retime(item)
    return 100.0 if r is None else r["percent"]


def span(item):
    """The clip time it uses, [low, high)."""
    r = retime(item)
    return tuple(r["span"]) if r else (item["source_in"], item["source_in"] + item["dur"])


def silent(item):
    """A sound item with a speed change it is left out at (the default), or a freeze."""
    return bool((retime(item) or {}).get("silent"))


def label(item, sound=False):
    """What a retimed item says beside its name: "50%", "← 100%" backwards, "Freeze"; a
    sound item's way after it ("50% varispeed"); "" at 100%."""
    return (retime(item) or {}).get("label_sound" if sound else "label", "")


ENGINE = None  # the shell's engine (use), asked when a call names none


def use(engine):
    """The engine to ask: the shell's, set as it starts."""
    global ENGINE
    ENGINE = engine
    _kept.clear()


# Asked of the engine and kept: {an item as it is: {"clip": {sequence time: clip time},
# "at": {clip time: sequence time}, "frame": {file frame: sequence time}}}.
_kept = {}


def _answers(item):
    props = item.get("props") or {}
    key = (item["id"], item["start"], item["dur"], item["source_in"], repr(props.get(SPEED)), repr((props.get(ITEM_KEYS) or {}).get("speed")))
    got = _kept.get(key)
    if got is None:
        if len(_kept) >= KEPT_ITEMS:
            _kept.clear()
        got = _kept[key] = {"clip": {}, "at": {}, "frame": {}}
    return got


def _ask(item, kind, values, e=None):
    """The engine's answers for `values` (sequence times, clip times or file frames), those
    not kept asked in one query."""
    kept = _answers(item)[kind]
    values = [int(v) for v in values]
    missing = [v for v in dict.fromkeys(values) if v not in kept]
    if missing:
        ask = {"clip": "at", "at": "clip", "frame": "frames"}[kind]
        got = (e or ENGINE).item_times(item["id"], start=item["start"], source_in=item["source_in"], **{ask: missing})
        answer = got[{"clip": "clip_at", "at": "at_clip", "frame": "at_frame"}[kind]]
        if answer is None:
            raise RuntimeError(TX.tr("that item plays no picture file"))
        kept.update(zip(missing, answer))
    return [kept[v] for v in values]


def sources_at(item, times, e=None):
    """The clip time playing at each timeline time of `times`."""
    if retime(item) is None:
        return [item["source_in"] + (t - item["start"]) for t in times]
    return _ask(item, "clip", times, e)


def source_at(item, t, e=None):
    """The clip time playing at timeline time `t`."""
    return sources_at(item, [t], e)[0]


def times_of(item, clip_times, e=None):
    """The timeline time each clip time of `clip_times` plays at (a freeze: its start)."""
    if retime(item) is None:
        return [item["start"] + (s - item["source_in"]) for s in clip_times]
    return _ask(item, "at", clip_times, e)


def time_of(item, s, e=None):
    """The timeline time clip time `s` plays at."""
    return times_of(item, [s], e)[0]


def frame_times(item, frames, e=None):
    """The timeline time each frame of the file the item's picture plays starts at."""
    return _ask(item, "frame", frames, e)
