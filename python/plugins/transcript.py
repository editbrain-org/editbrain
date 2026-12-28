"""Cut by text: a sequence's speech as words, and cuts or lifts made by choosing words.

A clip's transcript is made offline by python/transcribe.py and kept in its library,
<library>/transcripts/<media id>.json. Nothing is stored on the timeline: the words
are worked out from the items each time, so they follow every edit, undo and all.

    from editbrain import registry
    registry.load("python/plugins")
    registry.run("transcript.text", engine, sequence=seq)
    registry.run("transcript.cut", engine, sequence=seq, phrase="nobody should hear this")

A cut or lift goes from the pause before the first word chosen to the pause after the
last. By default the sound is joined to the sample, from the middle of one pause to the
middle of the other, and the picture is cut by the same whole number of frames at the
frame nearest; the piece after the cut then plays its sound up to half a frame off its
picture (see editbrain.sync). precision="coarse" cuts sound on frames too: each end on
the frame boundary in the pause, else the quietest one near it. A sequence's
"transcript.precision" property sets the default.

It goes through the sync models like any edit, on the speech track and, unless
picture=False (or the sequence's "transcript.picture" is false), the tracks linked to
it, and comes back as their Outcome with "start", "end", "sound" and "text" added.
"""

import array
import base64
import json
import os
import re

from editbrain import registry
from editbrain import text as TX
from editbrain.client import FLICKS_PER_SAMPLE, FLICKS_PER_SECOND, EngineError, frame_flicks
from editbrain.registry import Span
from editbrain.sync import LINK, Editor


_kept = {}  # media key: (the engine's stamp, its transcript)


def _with_levels(tr):
    """A transcript with its levels as numbers (one signed byte for each step)."""
    if tr is not None and isinstance((tr.get("levels") or {}).get("db"), str):
        tr["levels"]["db"] = array.array("b", base64.b64decode(tr["levels"]["db"]))
    return tr


def transcript(media, engine=None):
    """The transcript of media "<library>#<id>" with its sound's levels, or None if it
    has none: asked of the engine (GetTranscript), kept until it changes; with no engine,
    read from the library's folder, the key naming the library by it."""
    if engine is None:
        lib, _, mid = (media or "").rpartition("#")
        try:
            with open(os.path.join(lib, "transcripts", f"{mid}.json"), encoding="utf-8") as f:
                return _with_levels(json.load(f))
        except OSError:
            return None
    if not media:
        return None
    r = engine.transcripts([media], stamps=[_kept.get(media, ("", None))[0]], levels=True)[0]
    if not r.get("same"):
        _kept[media] = (r["stamp"], _with_levels(r["transcript"]))
    return _kept[media][1]


def _speech_track(engine, seq, track):
    if track is not None:
        return next(t for t in seq["tracks"] if t["id"] == track)
    for t in seq["tracks"]:
        if t["kind"] == "Audio" and any(transcript((i.get("plays") or {}).get("media", ""), engine) for i in t["items"]):
            return t
    raise LookupError(TX.tr("no audio track in the sequence has media with a transcript"))


def words(engine, sequence, track=None, start=0, end=0):
    """The words on the sequence's speech track (by default the first audio track with
    transcribed media), in timeline order: {"text", "start", "end", "before", "after",
    "item"}, in flicks. "before" and "after" are the pauses around the word, kept
    within its item. A word is on the timeline if its middle is, trimmed to its item."""
    seq = engine.timeline(sequence, start, end)
    t = _speech_track(engine, seq, track)
    out = []
    for i in t["items"]:
        tr = transcript((i.get("plays") or {}).get("media", ""), engine)
        if not tr:
            continue
        # Timeline time for a time in the file's sound.
        base = i["start"] - i["source_in"] - i["slip"] * FLICKS_PER_SAMPLE
        lo, hi = i["start"], i["start"] + i["dur"]
        on = lambda s: base + round(s * FLICKS_PER_SECOND)  # noqa: E731
        clamp = lambda x: min(max(x, lo), hi)  # noqa: E731
        pauses = tr["pauses"]
        for n, w in enumerate(tr["words"]):
            if w.get("removed"):  # taken out: noise, or never said
                continue
            s, e = on(w["start"]), on(w["end"])
            if lo <= (s + e) // 2 < hi:
                out.append(dict(text=w["text"], start=clamp(s), end=clamp(e), item=i["id"], slip=i["slip"], base=base, levels=tr.get("levels"),
                                bounds=(lo, hi),
                                before=(clamp(on(pauses[n][0])), clamp(on(pauses[n][1]))),
                                after=(clamp(on(pauses[n + 1][0])), clamp(on(pauses[n + 1][1])))))
    return seq, t, out


def _norm(text):
    return re.sub(r"[^\w']+", "", text.lower())


def find(ws, phrase):
    """(first, last) indexes of the first run of words matching phrase, ignoring case
    and punctuation."""
    want = [w for w in map(_norm, phrase.split()) if w]
    have = [_norm(w["text"]) for w in ws]
    for k in range(len(have) - len(want) + 1):
        if have[k:k + len(want)] == want:
            return k, k + len(want) - 1
    raise LookupError(TX.tr("{phrase} is not in the transcript", phrase=repr(phrase)))


def _loudness(w, x):
    """How loud the sound is right at timeline time x in word w's piece: the loudest
    level within 10 ms either side, in dB."""
    lv = w["levels"]
    t = (x - w["base"]) / FLICKS_PER_SECOND
    k0, k1 = int((t - 0.01) / lv["step"]), int((t + 0.01) / lv["step"]) + 1
    got = lv["db"][max(0, k0):max(0, k1)]
    return max(got) if got else 0


# A boundary further from the pause has to be this much quieter (dB per millisecond) to
# be chosen: quiet sounds inside a word (an s, a z, the stop before a t) are not pauses.
DB_PER_MS = 0.4


def _on_frame(pause, frame, near, w):
    """Where a cut end goes: the frame boundary nearest the middle of the pause, if any
    falls in it; else the best boundary within `near` (lo, hi): quiet, and close to the
    pause."""
    a, b = pause
    mid = (a + b) // 2
    inside = [k * frame for k in range(-(-a // frame), b // frame + 1)]
    if inside:
        return min(inside, key=lambda x: abs(x - mid))
    lo, hi = near
    around = [k * frame for k in range(-(-lo // frame), hi // frame + 1)]
    if not around or not w.get("levels"):
        return round(mid / frame) * frame
    def cost(x):
        off = max(a - x, x - b, 0) * 1000 / FLICKS_PER_SECOND
        return _loudness(w, x) + DB_PER_MS * off
    return min(around, key=cost)


def _sample(x):
    return round(x / FLICKS_PER_SAMPLE) * FLICKS_PER_SAMPLE


def fine_span(engine, sequence, phrase=None, words_=None, track=None):
    """(start, end, (sound start, sound end), text, seq, track): the sound from the
    middle of the pause before to the middle of the pause after, to the sample, and the
    picture's whole frames to go with it."""
    seq, t, ws = words(engine, sequence, track)
    i, j = find(ws, phrase) if phrase is not None else words_
    frame = frame_flicks(tuple(seq["rate"]))
    first, last = ws[i], ws[j]
    a = _sample(sum(first["before"]) // 2)
    b = _sample(sum(last["after"]) // 2)
    # The whole frames nearest the sound's length: the piece after the join is slipped by
    # the difference, under half a frame.
    n = max(1, round((b - a) / frame)) * frame
    start = round(a / frame) * frame
    return start, start + n, (a, b), " ".join(w["text"] for w in ws[i:j + 1]), seq, t


def span(engine, sequence, phrase=None, words_=None, track=None):
    """(start, end, text, seq, track) for a phrase or (first, last) word indexes, on
    frames."""
    seq, t, ws = words(engine, sequence, track)
    i, j = find(ws, phrase) if phrase is not None else words_
    frame = frame_flicks(tuple(seq["rate"]))
    middle = lambda w: (w["start"] + w["end"]) // 2  # noqa: E731
    # Never past the middle of a word either side, nor out of the piece (its edge is a
    # cut already).
    first, last = ws[i], ws[j]
    lo = middle(ws[i - 1]) if i > 0 and ws[i - 1]["item"] == first["item"] else first["bounds"][0]
    hi = middle(ws[j + 1]) if j + 1 < len(ws) and ws[j + 1]["item"] == last["item"] else last["bounds"][1]
    a = _on_frame(first["before"], frame, (lo, middle(first)), first)
    b = _on_frame(last["after"], frame, (middle(last), hi), last)
    return a, b, " ".join(w["text"] for w in ws[i:j + 1]), seq, t


def _tracks(seq, t, a, b):
    """The speech track and every track with a piece linked to its pieces in [a, b)."""
    def at(tr):
        return [i for i in tr["items"] if i["start"] < b and i["start"] + i["dur"] > a]
    links = {i["props"].get(LINK) for i in at(t)} - {None}
    return [t["id"]] + [u["id"] for u in seq["tracks"] if u["id"] != t["id"] and any(i["props"].get(LINK) in links for i in at(u))]


@registry.command("transcript.text")
def text(engine, sequence, track=None):
    """The sequence's speech as text, as it now plays."""
    return " ".join(w["text"] for w in words(engine, sequence, track)[2])


def _edit(engine, sequence, lift, phrase, words, track, tracks, on_conflict, preview, precision, picture):
    props = engine.timeline(sequence, -1, -1)["props"]
    precision = precision or props.get("transcript.precision", "fine")
    picture = props.get("transcript.picture", True) if picture is None else picture
    if precision not in ("fine", "coarse"):
        raise EngineError(TX.tr("precision {precision} is not fine or coarse", precision=repr(precision)))
    if precision == "fine":
        a, b, sound, said, seq, t = fine_span(engine, sequence, phrase, words, track)
        if lift:
            # A lift changes no length, so the picture lifts the frames the sound spans.
            frame = frame_flicks(tuple(seq["rate"]))
            a, b = round(sound[0] / frame) * frame, round(sound[1] / frame) * frame
    else:
        a, b, said, seq, t = span(engine, sequence, phrase, words, track)
        sound = None
    ed = Editor(engine, sequence)
    tracks = tracks or (_tracks(seq, t, a, b) if picture else [t["id"]])
    how = ed.lift if lift else ed.cut
    out = how(tracks, a, b, label=f"{'lift' if lift else 'cut'} \"{said}\"", preview=preview, on_conflict=on_conflict, sound=sound)
    out.start, out.end, out.sound, out.text = a, b, sound, said
    return out


@registry.command("transcript.cut")
def cut(engine, sequence, phrase=None, words=None, track=None, tracks=None, on_conflict=None, preview=False, precision=None, picture=None):
    """Cut out the words chosen, by phrase or (first, last) indexes; the rest closes up."""
    return _edit(engine, sequence, False, phrase, words, track, tracks, on_conflict, preview, precision, picture)


@registry.command("transcript.lift")
def lift(engine, sequence, phrase=None, words=None, track=None, tracks=None, on_conflict=None, preview=False, precision=None, picture=None):
    """Lift out the words chosen, leaving a gap of the same length."""
    return _edit(engine, sequence, True, phrase, words, track, tracks, on_conflict, preview, precision, picture)


@registry.lane("transcript.words")
def lane(engine, sequence, track, start, end):
    """The words on a track, each where it is spoken."""
    return [Span(w["start"], w["end"] - w["start"], w["text"], dict(item=w["item"])) for w in words(engine, sequence, track, start, end)[2]]
