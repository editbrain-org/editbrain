"""An AI preview's changes in words (editbrain_shell/preview_changes.py): the sequence
as kept against the preview, piece by piece. No engine: timelines made here.

    .venv/bin/python python/preview_changes_check.py --dir /tmp/preview_changes

- A trim says the edge it moved, a slip how far, a move to another track where to.
- A picture piece and its sound changed alike are one line ("(V1, A1)").
- A splice-in: the piece cut, what was added, and where the part after went.
- A lift: what was taken out; an extract: that, and the part after moved earlier.
- A ripple of many pieces moved alike is one line.
- A piece added or taken away, a track added or taken away; a property set said once.
"""

import argparse
import copy
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
from editbrain_shell import preview_changes as PC  # noqa: E402

RATE = [25, 1]
FR = PC.FLICKS // 25  # a frame
S = 25 * FR  # a second
NAMES = {1: "Thom CU", 2: "Two shot", 3: "Wide"}


class Check:
    def __init__(self):
        self.failures = []

    def expect(self, ok, what):
        print(f"  {'ok' if ok else 'FAIL'}: {what}")
        if not ok:
            self.failures.append(what)


def item(i, clip, start, dur, source_in=0, origin=None, **more):
    props = {"editbrain.origin": origin or i}
    return {"id": i, "start": start, "dur": dur, "source_in": source_in, "source": {"Clip": {"clip": clip, "track": "V1"}}, "props": props, **more}


def timeline(v1, a1=None, more=()):
    tracks = [{"id": 100, "label": "V1", "kind": "Video", "items": v1}]
    if a1 is not None:
        tracks.append({"id": 200, "label": "A1", "kind": "Audio", "items": a1})
    tracks.extend(more)
    return {"rate": RATE, "tracks": tracks}


def linked(pieces):
    """Picture pieces and their sound, alike (ids + 1000 for the sound)."""
    return timeline(pieces, [dict(copy.deepcopy(p), id=p["id"] + 1000, props={"editbrain.origin": p["props"]["editbrain.origin"] + 1000}) for p in pieces])


def lines(kept, shown, told=()):
    return PC.changes(kept, shown, NAMES.get, told)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.parse_args()
    c = Check()

    kept = linked([item(10, 1, 0, 10 * S, 5 * S), item(11, 2, 10 * S, 5 * S)])

    print("== a trim, a slip, a move to another track")
    shown = linked([item(10, 1, 0, 10 * S + 4 * FR, 5 * S), item(11, 2, 10 * S + 4 * FR, 5 * S)])
    got = lines(kept, shown)
    c.expect(got[0] == "Thom CU (V1, A1): out 00:00:10:00 → 00:00:10:04", f"the out trimmed, picture and sound one line ({got})")
    c.expect(any("Two shot (V1, A1): moved 4 frames later" in g for g in got), f"the piece after moved 4 frames later ({got})")
    shown = linked([item(10, 1, 0, 10 * S, 6 * S), item(11, 2, 10 * S, 5 * S)])
    got = lines(kept, shown)
    c.expect(got == ["Thom CU (V1, A1): slipped 1:00 later in its clip"], f"a slip ({got})")
    shown = timeline([item(10, 1, 0, 10 * S, 5 * S)], [], more=[{"id": 300, "label": "V2", "kind": "Video", "items": [item(11, 2, 10 * S, 5 * S)]}])
    got = lines(timeline([item(10, 1, 0, 10 * S, 5 * S), item(11, 2, 10 * S, 5 * S)], []), shown)
    c.expect("Two shot (V2): from V1 to V2" in got and "Track V2 added" in got, f"moved to another track, the track added ({got})")

    print("== a splice-in, a lift, an extract")
    shown = linked([item(10, 1, 0, 4 * S, 5 * S), item(12, 3, 4 * S, 3 * S), item(13, 1, 7 * S, 6 * S, 9 * S, origin=10), item(11, 2, 13 * S, 5 * S)])
    got = lines(kept, shown)
    want = ["Thom CU (V1, A1) cut at 00:00:04:00", "Wide added on V1, A1 at 00:00:04:00, 3:00 long",
            "Thom CU (V1, A1): the part from 00:00:04:00 now 3:00 later, at 00:00:07:00", "Two shot (V1, A1): moved 3:00 later, to 00:00:13:00"]
    c.expect(got == want, f"a splice-in: cut, added, the part after moved, the next piece moved ({got})")
    shown = linked([item(13, 1, 2 * S, 8 * S, 7 * S, origin=10), item(11, 2, 10 * S, 5 * S)])
    got = lines(kept, shown)
    c.expect(got == ["Thom CU (V1, A1): 00:00:00:00–00:00:02:00 taken out"], f"a lift: what was taken out ({got})")
    shown = linked([item(10, 1, 0, 2 * S, 5 * S), item(13, 1, 2 * S, 5 * S, 10 * S, origin=10), item(11, 2, 7 * S, 5 * S)])
    got = lines(kept, shown)
    c.expect(got[:2] == ["Thom CU (V1, A1): 00:00:02:00–00:00:05:00 taken out", "Thom CU (V1, A1): the part from 00:00:05:00 now 3:00 earlier, at 00:00:02:00"],
             f"an extract: taken out, the part after moved earlier ({got})")

    print("== a ripple, added and taken away, a property")
    many = [item(20 + k, 2, k * S, S) for k in range(6)]
    kept2 = timeline(many)
    shown = timeline([dict(p, start=p["start"] + 2 * S) for p in many])
    got = lines(kept2, shown)
    c.expect(got == ["6 pieces from 00:00:00:00 on V1 moved 2:00 later"], f"six pieces moved alike are one line ({got})")
    shown = timeline(many[:5])
    got = lines(kept2, shown)
    c.expect(got == ["Two shot taken off V1 (00:00:05:00–00:00:06:00)"], f"a piece taken away ({got})")
    shown = timeline(many + [item(40, 3, 6 * S, S)])
    got = lines(kept2, shown)
    c.expect(got == ["Wide added on V1 at 00:00:06:00, 1:00 long"], f"a piece added ({got})")
    p = copy.deepcopy(many)
    p[0]["props"]["editbrain.compositing"] = {"opacity": 0.5}
    got = lines(kept2, timeline(p))
    c.expect(got == ["Two shot (V1): compositing changed"], f"a property set ({got})")
    got = lines(kept2, timeline(p), told=[20])
    c.expect(got == [], f"and not again when the card says it already ({got})")
    c.expect(lines(kept2, copy.deepcopy(kept2)) == [], "nothing changed: no lines")

    for f in c.failures:
        print(f"FAIL: {f}")
    print(f"Preview changes check: {'FAIL' if c.failures else 'PASS'}")
    return 1 if c.failures else 0


if __name__ == "__main__":
    sys.exit(main())
