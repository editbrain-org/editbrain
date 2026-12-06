"""Dragging on a timeline, worked out by the engine (BeginDrag, UpdateDrag, CommitDrag,
CancelDrag). Everything through the API,
asserting on the Proposal and the timeline after:

- Overwrite from outside onto a piece: it is split with the clip between, nothing else
  moves; one undo puts it back.
- Insert from outside: the tracks it lands on and every sync-locked track move along;
  one with its sync lock off does not, and its piece across the point is untouched. The
  Proposal's ripple says which.
- Insert move: the gap where it was closes, room opens where it lands, the length is the
  same.
- A locked track it would push: refused in the Proposal with the reason, before the drop;
  letting go changes nothing.
- Past the top track: new tracks for each kind it carries, made and undone with it.
- Duplicate: copies go, the pieces stay.
- Hold time: nothing moves in time.
- Snapping: a tail catches a sequence marker within reach, and not with snapping off.
- A picture piece over a sound track: refused, saying why.
- Moving only a linked pair's picture puts it out of sync, said in sync_breaks; Move into
  sync puts it back (its partner, fixed with it, left alone), Slip into sync slips it
  where it is.
- While dragging the preview has it (GetTimeline preview); canceled, nothing changed.
- The pointer decides: the drop lands on the track under it, whatever the patch.
"""

import argparse
import os
import sys

sys.path[:0] = [os.path.dirname(__file__), os.path.join(os.path.dirname(__file__), "editbrain_api")]
from editbrain.client import Engine  # noqa: E402
from m7_shell_check import Check, F, cut  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--socket")
    a = ap.parse_args()
    os.makedirs(a.dir, exist_ok=True)
    c = Check()
    e = Engine(a.socket)
    _, clip = cut(e, a.dir)

    def fresh(sound=("A1",), length=200):
        """A sequence with V1 and the sound tracks named, a piece of the clip on each
        from 0 for `length` frames (linked)."""
        seq = e.add_sequence("drag", (24000, 1001))
        tr = {"V1": e.add_track(seq, "video", "V1")}
        for n in sound:
            tr[n] = e.add_track(seq, "audio", n)
        e.edit_source("overwrite", seq, clip, ["V1", "A1"], 0, length * F, 0, patch={"V1": tr["V1"], "A1": tr["A1"]})
        for n in sound[1:]:
            e.edit_source("overwrite", seq, clip, ["A1"], 0, length * F, 0, patch={"A1": tr[n]})
        return seq, tr

    def spans(seq, track, preview=False):
        t = next(t for t in e.timeline(seq, preview=preview)["tracks"] if t["id"] == track)
        return [(it["start"] // F, (it["start"] + it["dur"]) // F) for it in t["items"]]

    def items(seq, track):
        t = next(t for t in e.timeline(seq)["tracks"] if t["id"] == track)
        return t["items"]

    def end(seq, track):
        s = spans(seq, track)
        return s[-1][1] if s else 0

    print("== overwrite from outside")
    seq, tr = fresh()
    d = e.begin_drag(seq, clips=[{"clip": clip, "source_in": 500 * F, "source_out": 540 * F}])
    c.expect(d["dur"] == 40 * F and d["pieces"][0]["tracks"][:2] == ["V1", "A1"], f"BeginDrag: how much it covers, its tracks ({d})")
    p = e.update_drag(d["drag"], 80 * F, tr["V1"])
    c.expect(p["valid"] and p["mode"] == "overwrite" and p["at"] == 80 * F and p["ripple"] == [], f"the Proposal: valid, overwrite, at 80, nothing moves along ({p['reason']!r})")
    c.expect({(i["source_track"], i["track"]) for i in p["items"]} >= {("V1", tr["V1"]), ("A1", tr["A1"])}, f"onto V1 and A1 ({p['items']})")
    c.expect(spans(seq, tr["V1"], preview=True) == [(0, 80), (80, 120), (120, 200)], f"the preview has it ({spans(seq, tr['V1'], preview=True)})")
    r = e.commit_drag(d["drag"])
    c.expect(r["committed"] and r["label"] == "Overwrite 1 clip", f"let go: kept, one undo step named for it ({r.get('label')})")
    c.expect(spans(seq, tr["V1"]) == [(0, 80), (80, 120), (120, 200)] and end(seq, tr["A1"]) == 200, f"split with the clip between, nothing moved ({spans(seq, tr['V1'])})")
    e.undo()
    c.expect(spans(seq, tr["V1"]) == [(0, 200)], f"one undo puts it back ({spans(seq, tr['V1'])})")

    print("== insert from outside: the sync lock decides what moves along")
    seq, tr = fresh(("A1", "A2", "A3"))
    e.set_property(tr["A2"], "editbrain.sync_lock", False)
    d = e.begin_drag(seq, clips=[{"clip": clip, "source_in": 500 * F, "source_out": 540 * F}])
    p = e.update_drag(d["drag"], 80 * F, tr["V1"], mode="insert")
    c.expect(p["valid"] and set(p["ripple"]) == {tr["V1"], tr["A1"], tr["A3"]}, f"ripple: V1, A1 and A3, not A2 ({p['ripple']}, {tr})")
    e.commit_drag(d["drag"])
    c.expect([end(seq, tr[n]) for n in ("V1", "A1", "A2", "A3")] == [240, 240, 200, 240], f"V1, A1, A3 40 frames longer, A2 not ({[end(seq, tr[n]) for n in ('V1', 'A1', 'A2', 'A3')]})")
    c.expect(spans(seq, tr["A2"]) == [(0, 200)], "A2's piece across the point untouched")

    print("== insert move")
    seq, tr = fresh(length=600)
    # Three pieces on V1 and A1: 0-100, 100-150, 150-600.
    e.add_edit([tr["V1"], tr["A1"]], 100 * F)
    e.add_edit([tr["V1"], tr["A1"]], 150 * F)
    b = [it["id"] for t in ("V1", "A1") for it in items(seq, tr[t]) if it["start"] == 100 * F]
    lengths = [end(seq, tr[t]) for t in ("V1", "A1")]
    d = e.begin_drag(seq, items=b, grab=110 * F, grab_track=tr["V1"])
    p = e.update_drag(d["drag"], 510 * F, tr["V1"], mode="insert")
    c.expect(p["valid"] and p["by"] == 400 * F and p["label"] == "Move 2 pieces by insert", f"the Proposal: 400 frames on, by insert ({p['reason']!r}, {p.get('label')})")
    e.commit_drag(d["drag"])
    c.expect([end(seq, tr[t]) for t in ("V1", "A1")] == lengths, f"the length is the same ({[end(seq, tr[t]) for t in ('V1', 'A1')]} vs {lengths})")
    moved = [it for it in items(seq, tr["V1"]) if it["id"] in b]
    c.expect(moved and moved[0]["start"] == 500 * F and spans(seq, tr["V1"])[:2] == [(0, 100), (100, 500)], f"the gap closed, it lands at 500 ({spans(seq, tr['V1'])})")

    print("== a locked track: refused before the drop")
    seq, tr = fresh(("A1", "A2"))
    e.set_property(tr["A2"], "editbrain.locked", True)
    before = e.timeline(seq)
    d = e.begin_drag(seq, clips=[{"clip": clip, "source_in": 500 * F, "source_out": 540 * F}])
    p = e.update_drag(d["drag"], 80 * F, tr["V1"], mode="insert")
    c.expect(not p["valid"] and "A2 is locked" in p["reason"], f"insert: the reason in the Proposal ({p['reason']!r})")
    p2 = e.update_drag(d["drag"], 80 * F, tr["V1"], mode="overwrite")
    c.expect(p2["valid"], f"by overwrite it goes (nothing pushed) ({p2['reason']!r})")
    p = e.update_drag(d["drag"], 80 * F, tr["V1"], mode="insert")
    r = e.commit_drag(d["drag"])
    c.expect(not r["committed"] and "A2 is locked" in (r["reason"] or "") and e.timeline(seq) == before, f"let go refused: nothing changed ({r.get('reason')!r})")
    d = e.begin_drag(seq, clips=[clip])
    p = e.update_drag(d["drag"], 0, tr["A2"])
    c.expect(not p["valid"] and "A2 is locked" in p["reason"], f"onto a locked track: refused ({p['reason']!r})")
    e.cancel_drag()

    print("== past the top track: new tracks")
    seq, tr = fresh()
    ids = [it["id"] for t in ("V1", "A1") for it in items(seq, tr[t])]
    d = e.begin_drag(seq, items=ids, grab=10 * F, grab_track=tr["V1"])
    p = e.update_drag(d["drag"], 10 * F, 0, beyond=1, beyond_kind="video")
    c.expect(p["valid"] and [n["name"] for n in p["new_tracks"]] == ["V2"], f"V2 to be made, the sound staying on A1 ({p['new_tracks']}, {p['reason']!r})")
    e.commit_drag(d["drag"])
    names = [t["name"] for t in e.timeline(seq)["tracks"]]
    c.expect(set(names) == {"V1", "V2", "A1"} and spans(seq, tr["V1"]) == [] and spans(seq, tr["A1"]) != [],
             f"made, the picture on it, its linked sound still on A1 ({names})")
    e.undo()
    names = [t["name"] for t in e.timeline(seq)["tracks"]]
    c.expect(set(names) == {"V1", "A1"} and spans(seq, tr["V1"]) == [(0, 200)], f"undone: the tracks gone with it ({names})")

    print("== duplicate, hold time")
    seq, tr = fresh()
    ids = [it["id"] for t in ("V1", "A1") for it in items(seq, tr[t])]
    d = e.begin_drag(seq, items=ids, grab=0, grab_track=tr["V1"], duplicate=True)
    p = e.update_drag(d["drag"], 300 * F, tr["V1"])
    e.commit_drag(d["drag"])
    v = items(seq, tr["V1"])
    c.expect([(i["start"] // F, i["id"] in ids) for i in v] == [(0, True), (300, False)], f"a copy at 300, the piece where it was ({[(i['start'] // F, i['id']) for i in v]})")
    d = e.begin_drag(seq, items=ids[:1], grab=0, grab_track=tr["V1"])
    p = e.update_drag(d["drag"], 77 * F, tr["V1"], hold_time=True)
    c.expect(p["by"] == 0, f"hold time: nothing in time ({p['by']})")
    e.cancel_drag()

    print("== snapping")
    seq, tr = fresh()
    e.add_marker(seq, 333 * F, name="hit")
    d = e.begin_drag(seq, clips=[{"clip": clip, "source_in": 0, "source_out": 40 * F}])
    p = e.update_drag(d["drag"], 290 * F, tr["V1"], snap=True, snap_reach=5 * F)
    c.expect(p["snap"] and p["snap"]["to"] == "marker" and p["snap"]["edge"] == "tail" and p["at"] == 293 * F, f"its tail caught by the marker ({p['snap']}, at {p['at'] // F})")
    p = e.update_drag(d["drag"], 290 * F, tr["V1"], snap=False, snap_reach=5 * F)
    c.expect(p["snap"] is None and p["at"] == 290 * F, f"not with snapping off ({p['snap']})")
    p = e.update_drag(d["drag"], 290 * F, tr["A1"])
    c.expect(p["valid"] and any(i["source_track"] == "A1" and i["track"] == tr["A1"] for i in p["items"]) and
             any(i["source_track"] == "V1" and i["track"] == tr["V1"] for i in p["items"]), f"dropped on A1: sound there, picture by its number ({p['items']})")
    e.cancel_drag()
    c.expect(spans(seq, tr["V1"]) == [(0, 200)], "canceled: nothing changed")

    print("== the wrong kind of track; sync breaks")
    seq, tr = fresh()
    v = items(seq, tr["V1"])[0]["id"]
    d = e.begin_drag(seq, items=[v], grab=0, grab_track=tr["V1"])
    p = e.update_drag(d["drag"], 0, tr["A1"])
    c.expect(not p["valid"] and "picture can't go on a sound track" in p["reason"], f"picture over sound: refused, saying why ({p['reason']!r})")
    p = e.update_drag(d["drag"], 10 * F, tr["V1"])
    c.expect(p["valid"] and any(b["item"] == v and abs(b["offset"]) == 10 * F for b in p["sync_breaks"]), f"the picture alone moved: out of sync by 10 frames ({p['sync_breaks']})")
    e.commit_drag(d["drag"])

    print("== into sync")
    a = items(seq, tr["A1"])[0]["id"]
    flag = lambda i: next(it for t in e.timeline(seq)["tracks"] for it in t["items"] if it["id"] == i)["props"].get("editbrain.out_of_sync")  # noqa: E731
    c.expect(flag(v) == 10 * F and flag(a) == -10 * F, f"both flagged, by their offsets ({flag(v)}, {flag(a)})")
    r = e.into_sync([v, a])
    c.expect(r["fixed"] == [v] and r["skipped"] == [a] and flag(v) is None and flag(a) is None and items(seq, tr["V1"])[0]["start"] == 0,
             f"Move into sync: the picture back at 0, its partner (fixed with it) left alone ({r})")
    e.undo()
    c.expect(flag(v) == 10 * F, "undone as one step")
    r = e.into_sync([v], slip=True)
    vi = items(seq, tr["V1"])[0]
    c.expect(r["fixed"] == [v] and flag(v) is None and vi["start"] == 10 * F and vi["source_in"] == 10 * F,
             f"Slip into sync: where it is, showing 10 frames on in its source ({vi['start'] // F}, {vi['source_in'] // F})")

    print("== the pointer decides, not the patch")
    seq, tr = fresh()
    v2 = e.add_track(seq, "video", "V2")
    e.set_view(seq, "editbrain.patch", {"V1": tr["V1"]})  # the patch says V1; the pointer is over V2
    d = e.begin_drag(seq, clips=[{"clip": clip, "source_in": 0, "source_out": 24 * F}])
    p = e.update_drag(d["drag"], 400 * F, v2)
    c.expect(any(i["source_track"] == "V1" and i["track"] == v2 for i in p["items"]), f"onto V2 where the pointer is ({p['items']})")
    e.commit_drag(d["drag"])
    c.expect(spans(seq, v2) == [(400, 424)], f"landed on V2 ({spans(seq, v2)})")

    e.close_project()
    for f in c.failures:
        print(f"FAIL: {f}")
    print(f"Drag check: {'FAIL' if c.failures else 'PASS'}")
    sys.exit(1 if c.failures else 0)


if __name__ == "__main__":
    main()
