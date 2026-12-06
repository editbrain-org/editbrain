"""Super tracks in the timeline panel: made, collapsed into one lane, edited as one,
expanded, named and dissolved (docs/super-tracks.md).

    .venv/bin/python python/super_tracks_shell_check.py --dir /tmp/super_tracks

The shell check's sequence (its clip on V1 and A1), cut on both tracks at frame 1500 and
on A1 alone at frame 1000.
- A super track made of V1 and A1: kept in the sequence's property, one undo step;
  collapsed, A1 has no lane of its own and the header names both.
  A piece of A1 under the mouse in that lane has no level line or pan mark to take.
  Colored from its header, both tracks take the color in one undo step.
- On the lane: the selectors go together, a lock locks both, the cut at 1500 clicked on
  V1 takes A1's, and a piece of V1 takes what is beside it on A1.
- The cut at 1500 trimmed 600 frames earlier, past A1's own cut at 1000. Set to "Trim
  that clip too": 600 frames go from both tracks, A1's cut with them; one undo step. Set
  to "Stop at it": the trim stops short of that cut, both tracks trimmed alike.
- Expanded: each track has its lane and its cut is its own again.
- Named, then dissolved: the property gone, the tracks as they were; undone, it is back.
"""

import argparse
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
from editbrain.client import Engine  # noqa: E402
from editbrain_shell import layout as L  # noqa: E402
from m7_shell_check import Check, F, LAYOUT, cut  # noqa: E402

LOCKED = "editbrain.locked"
PROP = "editbrain.super_tracks"
PARTIAL = "timeline.super_partial_cut"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--socket")
    a = ap.parse_args()
    os.makedirs(a.dir, exist_ok=True)
    from PySide6 import QtWidgets
    from editbrain_shell.__main__ import dark
    from editbrain_shell.shell import Shell

    c = Check()
    e = Engine(a.socket)
    saved = e.preferences("shell.")
    partial = e.preferences(PARTIAL).get(PARTIAL)
    sh = None
    try:
        seq, _clip = cut(e, a.dir)
        ids = {t["name"]: t["id"] for t in e.timeline(seq, end=-1)["tracks"]}
        v1, a1 = ids["V1"], ids["A1"]
        e.add_edit([v1, a1], 1500 * F)
        e.add_edit([a1], 1000 * F)
        app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
        dark(app)

        def until(test, secs=3.0):
            t0 = time.perf_counter()
            while time.perf_counter() - t0 < secs:
                app.processEvents()
                if test():
                    return True
                time.sleep(0.005)
            return False

        def layout():
            return {t["name"]: [(round(i["start"] / F), round(i["dur"] / F)) for i in t["items"]] for t in e.timeline(seq)["tracks"]}

        def locked():
            return [bool((t.get("props") or {}).get(LOCKED)) for t in e.timeline(seq, end=-1)["tracks"]]

        def shown():  # the locks as the timeline's headers have them
            return [(t.get("props") or {}).get(LOCKED) is True for t in tl.tracks]

        def kept():
            return (e.timeline(seq, end=-1).get("props") or {}).get(PROP)

        e.set_preference(LAYOUT, L.default())
        e.set_monitor("record")
        e.play_sequence(seq)
        e.pause()
        sh = Shell(e)
        until(lambda: False, 1.5)
        tl = next(h.instance for h in sh.widgets.values() if h.panel["kind"] == "timeline" and h.instance is not None)
        ok = until(lambda: tl.sequence == seq and len(tl.tracks) == 2 and sum(len(t["items"]) for t in tl.tracks) == 5)
        c.expect(ok, f"the timeline shows the sequence ({tl.sequence}, {[(t['name'], len(t['items'])) for t in tl.tracks]})")
        start = layout()
        c.expect(start == {"V1": [(0, 1500), (1500, 900)], "A1": [(0, 1000), (1000, 500), (1500, 900)]}, f"cut at 1500 on both, at 1000 on A1 alone ({start})")

        def lane_names():
            return [t["name"] for t, _top, _h in tl.canvas.lanes()]

        print("== made")
        version = e.project()["version"]
        group = tl.super_make(tracks=[v1, a1])
        got = kept()
        c.expect(got == [{"id": group, "name": "", "tracks": [v1, a1]}], f"kept in the sequence's property ({got})")
        c.expect(e.project()["version"] == version + 1, f"one undo step ({e.project()['version'] - version})")
        ok = until(lambda: tl.fold.hidden == {a1} and lane_names() == ["V1"])
        c.expect(ok, f"collapsed: one lane, where V1's was ({lane_names()}, hidden {tl.fold.hidden})")
        c.expect(tl.fold.lane(v1)["label"] == "V1 A1", "its header names both tracks")
        # A piece of A1 under the mouse in the one lane (where V1 has none): A1 has no
        # lane of its own, so there is no level line or pan mark of it to take hold of.
        from PySide6 import QtCore
        hidden = next(t for t in tl.tracks if t["id"] == a1)
        was, tl.canvas.item_at = tl.canvas.item_at, lambda pos: (hidden, hidden["items"][0])
        try:
            got = (tl.canvas.level_at(QtCore.QPoint(400, 60)), tl.canvas.pan_at(QtCore.QPoint(400, 60)))
        except Exception as ex:  # noqa: BLE001
            got = repr(ex)
        tl.canvas.item_at = was
        c.expect(got == (None, None), f"a piece of its hidden track has no level line or pan mark to take ({got})")
        # Colored from its header: both tracks take the color, one undo step; and give it up.
        def colors():
            return [(t.get("props") or {}).get("editbrain.color") for t in tl.tracks if t["id"] in (v1, a1)]

        # (The project's version counts each property changed; its undo steps are counted.)
        def steps():
            return [s["label"] for s in e.steps(limit=1000)["steps"] if s["made"]]

        was = steps()
        tl.set_color(next(t for t in tl.tracks if t["id"] == v1), "#ffe000")
        ok = until(lambda: colors() == ["#ffe000", "#ffe000"])
        c.expect(ok and steps()[len(was):] == ["Color the super track"], f"colored on the lane: both tracks, one undo step ({colors()}, {steps()[len(was):]})")
        tl.set_color(next(t for t in tl.tracks if t["id"] == v1), None)
        c.expect(until(lambda: colors() == [None, None]), f"its color taken off both ({colors()})")

        print("== on the lane")
        tl.set_tracks_off(set())
        tl.toggle_track(v1)
        off = set(tl.tracks_off)
        tl.toggle_track(v1)
        c.expect(off == {v1, a1} and not tl.tracks_off, f"the selectors go together (off {off}, on again {tl.tracks_off})")
        tl.lock_tracks(track=v1)
        ok = until(lambda: all(locked()) and all(shown()), 2.0)  # in the engine, and shown in the headers
        c.expect(ok, "a lock locks both")
        tl.lock_tracks(track=v1)
        ok = until(lambda: not any(locked()) and not any(shown()), 2.0)
        c.expect(ok, "and unlocks both")
        until(lambda: False, 0.3)
        tl.set_tracks_off({a1})  # its own selector off: the lane takes it all the same
        pts = tl.cut_points((v1, 1500 * F, "out"))
        c.expect(sorted(pts) == sorted([(v1, 1500 * F, "out"), (a1, 1500 * F, "out")]), f"the cut at 1500 clicked on V1 takes A1's ({[(q[0], round(q[1] / F), q[2]) for q in pts]})")
        tl.set_tracks_off(set())
        tv = next(t for t in tl.tracks if t["id"] == v1)
        with_it = tl.with_linked(tv, tv["items"][0])
        beside = sorted((round(i["start"] / F), round(i["dur"] / F)) for i in with_it)
        c.expect(beside == [(0, 1000), (0, 1500), (1000, 500)], f"V1's first piece takes what is beside it on A1 ({beside})")

        def trim(frames):
            pts = tl.cut_points((v1, 1500 * F, "out"))
            tl.points, tl.watch = set(pts), pts[0]
            tl.trim_by(frames)
            tl.stop_loop()
            until(lambda: False, 0.3)

        print('== a trim past a cut only A1 has: "Trim that clip too"')
        e.set_preference(PARTIAL, "trim")
        version = e.project()["version"]
        trim(-600)
        now = layout()
        c.expect(now == {"V1": [(0, 900), (900, 900)], "A1": [(0, 900), (900, 900)]}, f"600 frames go from both tracks, A1's cut with them ({now})")
        c.expect(e.project()["version"] == version + 1, f"one undo step ({e.project()['version'] - version})")
        e.undo()
        until(lambda: sum(len(t["items"]) for t in tl.tracks) == 5)
        c.expect(layout() == start, "undone, as it was")

        print('== the same trim: "Stop at it"')
        e.set_preference(PARTIAL, "stop")
        trim(-600)
        now = layout()
        went = 1500 - now["V1"][0][1]
        c.expect(0 < went <= 500 and now["V1"][0][1] == now["A1"][1][0] + now["A1"][1][1] and now["A1"][0] == (0, 1000),
                 f"the trim stops short of A1's cut at 1000, both tracks trimmed alike ({went} frames: {now})")
        e.undo()
        until(lambda: sum(len(t["items"]) for t in tl.tracks) == 5)
        c.expect(layout() == start, "undone, as it was")
        tl.points, tl.watch = set(), None

        print("== expanded")
        tl.super_collapse(track=v1, collapsed=False)
        ok = until(lambda: not tl.fold.hidden and lane_names() == ["V1", "A1"])
        c.expect(ok, f"each track has its lane ({lane_names()})")
        tl.set_tracks_off({a1})
        pts = tl.cut_points((v1, 1500 * F, "out"), every=False)
        c.expect((a1, 1500 * F, "out") not in pts or tl.linked, f"V1's cut is its own again ({[(q[0], round(q[1] / F)) for q in pts]})")
        tl.set_tracks_off(set())
        c.expect(kept() is not None, "the super track is still the sequence's")
        tl.super_collapse(track=a1)
        ok = until(lambda: tl.fold.hidden == {a1})
        c.expect(ok, "collapsed again from either of its tracks")

        print("== named, dissolved")
        tl.super_rename(track=v1, name="Scene")
        ok = until(lambda: tl.fold.lane(v1) is not None and tl.fold.lane(v1)["label"] == "Scene")
        c.expect(ok and kept()[0]["name"] == "Scene", f"named ({kept()})")
        tl.super_dissolve(track=a1)
        ok = until(lambda: not tl.fold.hidden and lane_names() == ["V1", "A1"])
        c.expect(ok and kept() is None and layout() == start, f"dissolved: the property gone, the tracks as they were ({kept()}, {lane_names()})")
        e.undo()
        ok = until(lambda: len(tl.fold.groups) == 1)
        c.expect(ok and kept()[0]["name"] == "Scene", f"undone, it is the sequence's again ({kept()})")
    finally:
        if sh is not None:
            sh.quit()
        if LAYOUT in saved:
            e.set_preference(LAYOUT, saved[LAYOUT])
        else:
            e.set_preference(LAYOUT, remove=True)
        if partial is None:
            e.set_preference(PARTIAL, remove=True)
        else:
            e.set_preference(PARTIAL, partial)
        e.close_project()
    for f in c.failures:
        print(f"FAIL: {f}")
    print(f"Super tracks shell check: {'PASS' if not c.failures else 'FAIL'}")
    sys.exit(1 if c.failures else 0)


if __name__ == "__main__":
    main()
