"""Trim selections kept (docs/trim-spec.md, 1): the shape of a set of chosen edit points,
kept by the items either side of each point rather than by its time, so a selection made
at 01:02:10:00 is still right after shots were cut out upstream.

    {"points": [{"track": "V1", "side": "out", "before": 1041, "after": 1042}, ...],
     "watch": 0, "shows": "two_up", "name": "the door slam"}

A point is (track id, at in flicks, side) in the timeline, side "out" (the end before
it), "in" (the start after it) or "both" (a roll). Tracks are kept by their label (V1,
A2), items by id (0: filler, nothing there). Kept per sequence as view values: the nine
slots as TRIM_SETS ({"1": shape}), the last eight let go as TRIM_RECENT ([shape],
newest first)."""

from editbrain import text as TX

TRIM_SETS = "timeline.trim_sets"
TRIM_RECENT = "timeline.trim_recent"
RECENT = 8  # how many let-go trim selections Alt+U goes back through

SIDES = {"out": TX.tr_later("end before"), "in": TX.tr_later("start after"), "both": TX.tr_later("roll")}


def _track(tracks, tid):
    return next((t for t in tracks if t["id"] == tid), None)


def either_side(track, at):
    """The ids of the items ending and starting at `at` on a track (0 where nothing)."""
    before = next((it["id"] for it in track["items"] if it["start"] + it["dur"] == at), 0)
    after = next((it["id"] for it in track["items"] if it["start"] == at), 0)
    return before, after


def has_side(track, at, side):
    """Whether a track has an edit point at `at` that can be taken on `side`: any edit
    point there, on either side (filler is a side too: a track ending at a cut takes its
    start after as the filler's, Avid's way)."""
    return any(at in (it["start"], it["start"] + it["dur"]) for it in track["items"])


def segment(tracks, points):
    """A clip chosen for slipping or sliding, Avid's way: its two cuts taken on their
    inner sides (its start's "in" and its end's "out": a slip, its content changes) or on
    their outer sides (a slide: it moves between its neighbors). Or several clips in a
    row with nothing between them, by the first one's start and the last one's end: they
    slip or slide as one. ("slip" | "slide", their item ids) when every track with points
    has just such a pair, all of one kind; else None."""
    by_track = {}
    for tid, at, side in points:
        by_track.setdefault(tid, []).append((at, side))
    kinds, items = set(), []
    for tid, pts in by_track.items():
        track = _track(tracks, tid)
        if len(pts) != 2 or track is None:
            return None
        (a, sa), (b, sb) = sorted(pts)
        run = sorted((i for i in track["items"] if a <= i["start"] and i["start"] + i["dur"] <= b), key=lambda i: i["start"])
        before, _ = either_side(track, a)
        _, after = either_side(track, b)
        # The clips from a to b, butted: none missing at either end or in between.
        if not run or run[0]["start"] != a or run[-1]["start"] + run[-1]["dur"] != b or any(p["start"] + p["dur"] != n["start"] for p, n in zip(run, run[1:])):
            return None
        if (sa, sb) == ("in", "out"):
            kinds.add("slip")
        elif (sa, sb) == ("out", "in") and before and after:
            kinds.add("slide")
        else:
            return None
        items += [i["id"] for i in run]
    return (kinds.pop(), sorted(items)) if len(kinds) == 1 else None


def segment_points(tracks, item_ids, kind):
    """The points that choose those items for a slip or a slide."""
    inner = kind == "slip"
    out = []
    for t in tracks:
        mine = sorted((it for it in t["items"] if it["id"] in item_ids), key=lambda it: it["start"])
        if mine:  # several: by the first one's start and the last one's end (in a row, or segment says no)
            out += [(t["id"], mine[0]["start"], "in" if inner else "out"), (t["id"], mine[-1]["start"] + mine[-1]["dur"], "out" if inner else "in")]
    return out


def still_there(track, at, side, kept=None):
    """Whether a kept point's side is still there at `at` (finding a kept selection
    again): its end before is an item's end, its start after an item's start, either for
    a roll. A side kept as filler's (`kept`'s before or after 0: the start after a clip
    with nothing following it, Avid's way) is there while any edit point is: a selection
    lost its points beside filler as it was kept (6 of 8 edit
    points left)."""
    ends = any(it["start"] + it["dur"] == at for it in track["items"])
    starts = any(it["start"] == at for it in track["items"])
    if kept is not None and side in ("out", "in") and not kept.get("before" if side == "out" else "after"):
        return ends or starts
    return {"out": ends, "in": starts}.get(side, ends or starts)


def shape(tracks, points, watch=None, shows=None):
    """A trim selection's shape from chosen points (as the timeline holds them), the watched
    point first among equals: its index kept as `watch`."""
    rows, order = [], sorted(points, key=lambda p: (p[1], p[0], p[2]))
    for tid, at, side in order:
        t = _track(tracks, tid)
        if t is None:
            continue
        before, after = either_side(t, at)
        rows.append({"track": t["label"], "side": side, "before": before, "after": after})
    out = {"points": rows, "watch": 0}
    if watch in order:
        out["watch"] = order.index(watch)
    if shows:
        out["shows"] = shows
    return out


def find(tracks, kept):
    """Where a kept trim selection's points are now: (points, watched point or None, the
    labels of the tracks whose cut is gone). A point is found where the item before it
    now ends, else where the item after it starts, and kept only if that place is still
    an edit point on its side."""
    by_label = {t["label"]: t for t in tracks}
    points, gone, watched = [], [], None
    for i, p in enumerate(kept.get("points") or []):
        t = by_label.get(p.get("track"))
        at = None
        if t is not None:
            items = {it["id"]: it for it in t["items"]}
            b, a = items.get(p.get("before") or -1), items.get(p.get("after") or -1)
            if b is not None:
                at = b["start"] + b["dur"]
            elif a is not None:
                at = a["start"]
        side = p.get("side", "both")
        if at is None or not still_there(t, at, side, p):
            gone.append(p.get("track") or "?")
            continue
        pt = (t["id"], at, side)
        points.append(pt)
        if i == kept.get("watch", 0):
            watched = pt
    return points, watched, gone


def same(a, b):
    """Whether two kept shapes hold the same points (names and choices aside)."""
    key = lambda s: sorted((p["track"], p["side"], p["before"], p["after"]) for p in s.get("points") or [])  # noqa: E731
    return key(a) == key(b)


def default_watch(tracks, points, silent=()):
    """The point watched when none was clicked: on the highest picture track that is
    heard and seen, else the highest sound track, else the first."""
    if not points:
        return None
    kinds = {t["id"]: t for t in tracks}

    def rank(p):
        t = kinds.get(p[0]) or {}
        pic = t.get("kind") == "Video"
        return (0 if pic and p[0] not in silent else 1 if pic else 2,
                -(t.get("number") or 0) if pic else (t.get("number") or 0), p[1])
    return min(points, key=rank)


def describe(tracks, kept, timecode):
    """How a kept selection is named in menus: its own name, else where it is and what it
    holds ("V1 A1 A2 at 01:02:10:00, end before"; "V1 start after, A1 A2 end before")."""
    if kept.get("name"):
        return kept["name"]
    points, _, gone = find(tracks, kept)
    if not points:
        return TX.tr("its cuts are gone")
    labels = {t["id"]: t["label"] for t in tracks}
    by_side = {}
    for tid, _, side in sorted(points, key=lambda p: [t["id"] for t in tracks].index(p[0]) if p[0] in labels else 0):
        by_side.setdefault(side, []).append(labels.get(tid, "?"))
    when = {at for _, at, _ in points}
    sides = ", ".join(f"{' '.join(ls)} {TX.tr(SIDES[s])}" for s, ls in by_side.items())
    if len(by_side) == 1:
        side = next(iter(by_side))
        tracks = " ".join(by_side[side])
        sides = (TX.tr("{tracks} at {timecode}, {side}", tracks=tracks, timecode=timecode(min(when)), side=TX.tr(SIDES[side])) if len(when) == 1
                 else TX.tr("{tracks}, {side}", tracks=tracks, side=TX.tr(SIDES[side])))
    elif len(when) == 1:
        sides = TX.tr("{sides} at {timecode}", sides=sides, timecode=timecode(min(when)))
    return TX.tr("{sides} ({n} gone)", sides=sides, n=len(gone)) if gone else sides
