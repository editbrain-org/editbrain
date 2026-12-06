"""Super tracks in the shell (docs/super-tracks.md): two or more of a sequence's tracks
kept together and, collapsed, drawn as one lane whose edits are made to every one of
them. The engine keeps them, folds the tracks into lanes and says what a lane's cuts
and pieces are (GetSuperTracks); this module holds its answer for the timeline panel to
draw from and look things up in, with no Qt in it."""

import bisect

PROP = "editbrain.super_tracks"  # the sequence's property: asked about only when it is there
COLLAPSED = "timeline.super_collapsed"  # the sequence's view value: the engine's, a change asks again


class Fold:
    """How a sequence's tracks are folded into lanes, as GetSuperTracks answered (none:
    no super tracks)."""

    def __init__(self, got=None):
        got = got or {}
        self.groups = got.get("groups") or []
        self.hidden = set(got.get("hidden") or [])
        self.chosen = got.get("chosen")
        self.lead, self.lanes = {}, {}
        by_id = {g["id"]: g for g in self.groups}
        for ln in got.get("lanes") or []:
            ln = dict(ln, of=by_id.get(ln["group"]), starts=[s[0] for s in ln["segments"]],
                      beside={int(k): v for k, v in ln["beside"].items()},
                      same={(x["track"], x["at"]): x for x in ln["same"]})
            self.lanes[ln["lead"]] = ln
            for t in ln["tracks"]:
                self.lead[t] = ln["lead"]

    def lane(self, track):
        """The collapsed lane `track` is in, if any."""
        lead = self.lead.get(track)
        return self.lanes[lead] if lead is not None else None

    def group(self, track):
        """The collapsed super track `track` is in, if any."""
        ln = self.lane(track)
        return ln["of"] if ln is not None else None

    def group_of(self, track):
        """The super track `track` is in, collapsed or not, if any."""
        return next((g for g in self.groups if track in g["tracks"]), None)

    def members(self, track):
        """The tracks an edit on `track` is made to: its collapsed super track's, top
        down, else itself alone."""
        ln = self.lane(track)
        return list(ln["tracks"]) if ln is not None else [track]

    def beside(self, track, item):
        """The items beside `item` on the other tracks of its lane (ids)."""
        ln = self.lane(track)
        return ln["beside"].get(item, []) if ln is not None else []

    def same(self, track, at, side):
        """The cuts at the place of the cut at `at` on `track`, on the other tracks of
        its lane: [(track, at)] of the side asked ("out", "in" or "both")."""
        ln = self.lane(track)
        x = ln["same"].get((track, at)) if ln is not None else None
        if x is None:
            return []
        got = (x["out"] if side in ("out", "both") else []) + (x["in"] if side in ("in", "both") else [])
        return list(dict.fromkeys((t, a) for t, a in got))

    def piece_at(self, track, at):
        """What the lane of `track` shows at a time where its top track has nothing:
        (track id, item id) of the piece of another of its tracks, or None."""
        ln = self.lane(track)
        if ln is None:
            return None
        n = bisect.bisect_right(ln["starts"], at) - 1
        if n < 0:
            return None
        a, b, tid, item = ln["segments"][n]
        return (tid, item) if a <= at < b and tid != ln["lead"] else None
