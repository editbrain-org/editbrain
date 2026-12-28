"""A sample plugin, written as a third party would: beat markers on a music track.

It adds an annotation type, two commands and a lane, using only the engine's public
commands and the registries. The engine is unchanged by it: beats are annotations on
the track, so they move with the track's edits, are undone with them, are saved in the
project file and stream to every client like anything else.
"""

from editbrain import registry
from editbrain import text as TX
from editbrain.registry import Span

KIND = "beats.beat"

registry.annotation_type(KIND, TX.tr_later("A beat in the music, as a point on its track."), {"bar": TX.tr_later("bar number, from 1"), "beat": TX.tr_later("beat in the bar, from 1")})


@registry.command("beats.mark")
def mark(engine, track, start, end, every, per_bar=4):
    """Mark a beat every `every` flicks on `track` from `start` to `end`, as one undo step."""
    engine.begin(TX.tr("mark beats"))
    try:
        ids = []
        n = 0
        for at in range(start, end, every):
            ids.append(engine.add_annotation(track, KIND, at, props={"bar": n // per_bar + 1, "beat": n % per_bar + 1}))
            n += 1
    except BaseException:
        engine.abort()
        raise
    engine.commit()
    return ids


@registry.command("beats.clear")
def clear(engine, sequence, track):
    """Remove every beat on `track`, as one undo step."""
    beats = [a for a in engine.timeline(sequence, -1, -1, [KIND])["annotations"] if a["target"] == track]
    engine.begin(TX.tr("clear beats"))
    try:
        for a in beats:
            engine.remove_annotation(a["id"])
    except BaseException:
        engine.abort()
        raise
    engine.commit()
    return len(beats)


@registry.lane("beats.beats")
def beats(engine, sequence, track, start, end):
    """The beats on a track, labeled bar.beat, downbeats marked."""
    out = []
    for a in engine.timeline(sequence, -1, -1, [KIND])["annotations"]:
        if a["target"] == track and start <= a["start"] < end:
            p = a["props"]
            out.append(Span(a["start"], 0, f"{p['bar']}.{p['beat']}", dict(downbeat=p["beat"] == 1, id=a["id"])))
    return sorted(out, key=lambda s: s.start)
