"""What an AI's preview changes in a sequence, in words: the sequence as kept and as the
preview has it, compared piece by piece (not as raw
commands, "Trim (points [{'track': 2980…"). Every edit is told
by what it did, whatever command made it:

    Thom CU (V1, A1): out 00:00:12:05 → 00:00:12:09
    Two shot added on V2 at 00:00:20:00, 3:12 long
    Lower third taken off V3 (00:00:04:00–00:00:09:00)
    Wide (V1, A1) cut at 00:00:07:10
    Wide (V1, A1): the part from 00:00:07:10 now 3:00 later, at 00:00:10:10
    Wide (V1, A1): 00:00:00:00–00:00:02:00 taken out
    6 pieces after 00:00:20:00 on V1, A1 moved 2:00 later

A piece is known by its id, which a trim, a move or a slip keeps; a cut gives the part
after it a new id whose origin is the piece cut. Lengths are seconds:frames."""

from editbrain import text as TX

FLICKS = 705_600_000
QUIET = {"editbrain.origin", "editbrain.link", "editbrain.name"}  # props that aren't a change to tell
RIPPLE = 3  # this many pieces or more moved alike are one line


def _fps(rate):
    num, den = rate
    return -(-num // den)


def _frames(flicks, rate):
    num, den = rate
    return round(flicks * num / (den * FLICKS))


def tc(flicks, rate):
    """A sequence time as timecode (non-drop), from its start."""
    n, fps = _frames(flicks, rate), _fps(rate)
    sign = "-" if n < 0 else ""
    n = abs(n)
    return f"{sign}{n // fps // 3600:02d}:{n // fps // 60 % 60:02d}:{n // fps % 60:02d}:{n % fps:02d}"


def length(flicks, rate):
    """A length as seconds:frames ("2:12"), or frames under a second ("4 frames")."""
    n, fps = abs(_frames(flicks, rate)), _fps(rate)
    if n < fps:
        return f"{n} frame{'s' if n != 1 else ''}"
    return f"{n // fps}:{n % fps:02d}"


def _pieces(tl):
    """{item id: (track label, item)} and {track id: label}."""
    items, tracks = {}, {}
    for t in tl.get("tracks", []):
        label = t.get("label") or t.get("name") or "?"
        tracks[t.get("id")] = label
        for it in t.get("items", []):
            items[it["id"]] = (label, it)
    return items, tracks


def _clips(*tls):
    """The clip ids the pieces play."""
    out = set()
    for tl in tls:
        for t in tl.get("tracks", []):
            for it in t.get("items", []):
                c = (it.get("source") or {}).get("Clip")
                if isinstance(c, dict) and c.get("clip"):
                    out.add(c["clip"])
    return out


def _end(it):
    return it["start"] + (it.get("dur") or 0)


def changes(kept, shown, name_of=lambda clip: None, told=()):
    """The lines for one sequence, `kept` and `shown` its timelines (GetTimeline, without
    and with the preview). `name_of(clip id)` a clip's name, or None; pieces in `told`
    (ids whose properties are said elsewhere) have no property line here."""
    rate = tuple(shown.get("rate") or kept.get("rate") or (25, 1))
    old, old_tracks = _pieces(kept)
    new, new_tracks = _pieces(shown)
    told = set(told)

    def name(it):
        n = (it.get("props") or {}).get("editbrain.name")
        if n:
            return n
        src = it.get("source") or {}
        c = src.get("Clip")
        if isinstance(c, dict):
            return name_of(c.get("clip")) or "a clip"
        kind = next(iter(src), "") if isinstance(src, dict) else str(src)
        return {"Title": "a title", "Gap": "a gap", "Generator": "a generator"}.get(kind, kind.lower() or "a piece")

    said = {}  # a line with {tracks} -> the tracks it is on, in order: one line for linked pieces changed alike
    order = []

    def say(text, track, at=0):
        if text not in said:
            said[text] = []
            order.append((at, text))
        if track not in said[text]:
            said[text].append(track)

    # A piece cut (by a splice, a lift, an extract or a razor) is its parts: the piece
    # kept (its id, if it is still there) and those made from it (their origin its id).
    # Told as the sequence had it: where it was cut, what of it was taken out, and where
    # a part after a cut went.
    parts = {}
    for i, (track, b) in new.items():
        o = i if i in old else (b.get("props") or {}).get("editbrain.origin")
        if o in old:
            parts.setdefault(o, []).append(b)
    whole = set()  # pieces told as a family, so not one by one
    for o, ps in parts.items():
        if len(ps) == 1 and ps[0]["id"] == o:
            continue  # not cut: trimmed or moved, below
        ta, a = old[o]
        n = name(a)
        whole.add(o)
        whole.update(p["id"] for p in ps)
        si = a.get("source_in") or 0
        spans = sorted(((a["start"] + (p.get("source_in") or 0) - si, p) for p in ps), key=lambda q: q[0])
        at, cuts, gone = a["start"], [], []
        for k, (was, p) in enumerate(spans):
            if was > at:
                gone.append((at, was))
            elif k:
                cuts.append(was)
            at = max(at, was + (p.get("dur") or 0))
        if at < _end(a):
            gone.append((at, _end(a)))
        for t in cuts:
            say(TX.tr("{name} ({tracks}) cut at {timecode}", name=n, tracks="{tracks}", timecode=tc(t, rate)), ta, t)
        for g0, g1 in gone:
            say(TX.tr("{name} ({tracks}): {start}–{end} taken out", name=n, tracks="{tracks}", start=tc(g0, rate), end=tc(g1, rate)), ta, g0)
        for was, p in spans:
            if p["start"] != was:
                by = p["start"] - was
                say(TX.tr("{name} ({tracks}): the part from {was} now {length} later, at {timecode}", name=n, tracks="{tracks}", was=tc(was, rate), length=length(by, rate), timecode=tc(p['start'], rate)) if by > 0 else
                    TX.tr("{name} ({tracks}): the part from {was} now {length} earlier, at {timecode}", name=n, tracks="{tracks}", was=tc(was, rate), length=length(by, rate), timecode=tc(p['start'], rate)), ta, p["start"])
    moved = {}  # by how much -> [(start, track)]: pieces only moved, a ripple's
    for i, (track, b) in new.items():
        if i not in old or i in whole:
            continue
        ta, a = old[i]
        n = name(b)
        if ta != track:
            say(TX.tr("{name} ({tracks}): from {was} to {track}, at {timecode}", name=n, tracks="{tracks}", was=ta, track=track, timecode=tc(b['start'], rate)) if b["start"] != a["start"] else
                TX.tr("{name} ({tracks}): from {was} to {track}", name=n, tracks="{tracks}", was=ta, track=track), track, b["start"])
            continue
        ds = (b.get("source_in") or 0) - (a.get("source_in") or 0)
        if b["start"] != a["start"] and ds == 0 and b.get("dur") == a.get("dur"):
            moved.setdefault(b["start"] - a["start"], []).append((a["start"], track, n, a, b))
        elif _end(b) != _end(a) and b["start"] == a["start"] and ds == 0:
            say(TX.tr("{name} ({tracks}): out {was} → {now}", name=n, tracks="{tracks}", was=tc(_end(a), rate), now=tc(_end(b), rate)), track, b["start"])
        elif b["start"] != a["start"] and _end(b) == _end(a) and ds == b["start"] - a["start"]:
            say(TX.tr("{name} ({tracks}): in {was} → {now}", name=n, tracks="{tracks}", was=tc(a['start'], rate), now=tc(b['start'], rate)), track, b["start"])
        elif b["start"] == a["start"] and b.get("dur") == a.get("dur") and ds:
            say(TX.tr("{name} ({tracks}): slipped {length} later in its clip", name=n, tracks="{tracks}", length=length(ds, rate)) if ds > 0 else
                TX.tr("{name} ({tracks}): slipped {length} earlier in its clip", name=n, tracks="{tracks}", length=length(ds, rate)), track, b["start"])
        elif b["start"] != a["start"] or b.get("dur") != a.get("dur") or ds:
            say(f"{n} ({{tracks}}): {tc(a['start'], rate)}–{tc(_end(a), rate)} → {tc(b['start'], rate)}–{tc(_end(b), rate)}", track, b["start"])
        for k in ("slip", "pan", "role"):
            if a.get(k) != b.get(k):
                say(f"{n} ({{tracks}}): {k} {a.get(k)} → {b.get(k)}", track, b["start"])
        if i not in told:
            pa, pb = a.get("props") or {}, b.get("props") or {}
            for k in sorted((set(pa) | set(pb)) - QUIET):
                if pa.get(k) != pb.get(k):
                    say(TX.tr("{name} ({tracks}): {what} changed", name=n, tracks="{tracks}", what=k.split('.')[-1].replace('_', ' ')), track, b["start"])
    for by, ps in sorted(moved.items()):
        if len(ps) >= RIPPLE:
            first = min(p[0] for p in ps)
            tracks = list(dict.fromkeys(p[1] for p in ps))
            order.append((first, TX.tr("{count} pieces from {timecode} on {tracks} moved {length} later", count=len(ps), timecode=tc(first, rate), tracks=', '.join(tracks), length=length(by, rate)) if by > 0 else
                          TX.tr("{count} pieces from {timecode} on {tracks} moved {length} earlier", count=len(ps), timecode=tc(first, rate), tracks=', '.join(tracks), length=length(by, rate))))
            said[order[-1][1]] = None
        else:
            for start, track, n, a, b in ps:
                say(TX.tr("{name} ({tracks}): moved {length} later, to {timecode}", name=n, tracks="{tracks}", length=length(by, rate), timecode=tc(b['start'], rate)) if by > 0 else
                    TX.tr("{name} ({tracks}): moved {length} earlier, to {timecode}", name=n, tracks="{tracks}", length=length(by, rate), timecode=tc(b['start'], rate)), track, b["start"])
    for i, (track, b) in new.items():
        if i in old or i in whole:
            continue
        say(TX.tr("{name} added on {tracks} at {timecode}, {length} long", name=name(b), tracks="{tracks}", timecode=tc(b['start'], rate), length=length(b.get('dur') or 0, rate)), track, b["start"])
    for i, (track, a) in old.items():
        if i not in new and i not in whole:
            say(TX.tr("{name} taken off {tracks} ({start}–{end})", name=name(a), tracks="{tracks}", start=tc(a['start'], rate), end=tc(_end(a), rate)), track, a["start"])
    for tid, label in new_tracks.items():
        if tid not in old_tracks:
            order.append((-1, TX.tr("Track {label} added", label=label)))
            said[order[-1][1]] = None
    for tid, label in old_tracks.items():
        if tid not in new_tracks:
            order.append((-1, TX.tr("Track {label} taken away", label=label)))
            said[order[-1][1]] = None
    out = []
    for _at, text in sorted(order, key=lambda o: o[0]):
        tracks = said.get(text)
        out.append(text.replace("{tracks}", ", ".join(tracks)) if tracks else text)
    return out


def describe(engine, sequences, told=()):
    """The lines for each of `sequences` (ids) the preview changes, read from the engine
    (each without and with the preview), a sequence's name first when there are more."""
    lines = []
    reads = []
    for seq in dict.fromkeys(s for s in sequences if s):
        try:
            reads.append((engine.timeline(seq), engine.timeline(seq, preview=True)))
        except Exception:  # noqa: BLE001  (a sequence gone, or none open)
            continue
    clips = _clips(*(tl for pair in reads for tl in pair))
    names = {}
    if clips:
        try:
            for o in engine.objects(ids=tuple(clips)):
                names[o["id"]] = (o.get("props") or {}).get("editbrain.name")
        except Exception:  # noqa: BLE001
            pass
    for kept, shown in reads:
        got = changes(kept, shown, names.get, told)
        if got and len(reads) > 1:
            lines.append(f"{shown.get('name') or 'A sequence'}:")
            got = ["  " + g for g in got]
        lines.extend(got)
    return lines
