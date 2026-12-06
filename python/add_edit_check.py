"""Add Edit: splitting what plays into two, and joining a through edit back.

    .venv/bin/python python/add_edit_check.py --dir /tmp/addedit

The shell check's camera file cut in on V1 and A1 (one piece each, linked, 2400 frames).
- AddEdit at frame 100 on V1 and A1 splits both, one undo step; each right half says
  "through", plays on from the same source frame, and is refused again at that cut and
  where nothing plays. JoinEdit puts each back as it was; a half changed (its gain) is no
  through edit and is not joined; Undo and Redo.
- In the shell: H splits the selected tracks at the record playhead (frame 300), as fast
  as an edit; with A1's selector off, V1 alone. Ctrl+click on the V1 piece at frame 500
  splits it and its linked A1 piece there; a Ctrl-drag is still an insert move, splitting
  nothing (it is the insert move, whether that move can be made or not). The timeline
  draws a through edit dotted.
- Delete with a through edit's points chosen joins it.
"""

import argparse
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
from editbrain.client import Engine, EngineError  # noqa: E402
from editbrain_shell import layout as L  # noqa: E402
from m7_shell_check import Check, F, LAYOUT, cut  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--socket")
    a = ap.parse_args()
    os.makedirs(a.dir, exist_ok=True)
    from PySide6 import QtCore, QtGui, QtWidgets
    from editbrain_shell import actions as A
    from editbrain_shell.__main__ import dark
    from editbrain_shell.shell import Shell

    c = Check()
    e = Engine(a.socket)
    saved = e.preferences("shell.") | e.preferences("timeline.")
    sh = None
    try:
        seq, clip = cut(e, a.dir)
        tracks = {t["name"]: t["id"] for t in e.timeline(seq, end=-1)["tracks"]}
        v1, a1 = tracks["V1"], tracks["A1"]

        def pieces(name):
            t = next(t for t in e.timeline(seq)["tracks"] if t["name"] == name)
            return [(i["start"] // F, i["dur"] // F, i["source_in"], bool(i.get("through"))) for i in t["items"]]

        print("== the engine")
        before = (pieces("V1"), pieces("A1"))
        version = e.project()["version"]
        e.add_edit([v1, a1], 100 * F)
        p = pieces("V1")
        c.expect([(s, d) for s, d, _, _ in p] == [(0, 100), (100, 2300)] and [(s, d) for s, d, _, _ in pieces("A1")] == [(0, 100), (100, 2300)],
                 f"AddEdit at 100 splits V1 and A1 ({[(s, d) for s, d, _, _ in p]})")
        c.expect(p[1][2] == p[0][2] + 100 * F and p[1][3] and not p[0][3], "the right half plays on from the same source frame, marked through")
        c.expect(e.project()["version"] == version + 1, "one undo step")
        for what, at in (("at the cut", 100), ("where nothing plays", 3000)):
            try:
                e.add_edit([v1], at * F)
                c.expect(False, f"refused {what}")
            except EngineError as err:
                c.expect(True, f"refused {what} ({err})")
        right = e.timeline(seq)["tracks"][0]["items"][1]["id"]
        e.set_property(right, "editbrain.gain", 0.5)
        c.expect(not pieces("V1")[1][3], "a half changed is no through edit")
        try:
            e.join_edit([v1], 100 * F)
            c.expect(False, "and is not joined")
        except EngineError as err:
            c.expect(True, f"and is not joined ({err})")
        e.undo()
        e.join_edit([v1, a1], 100 * F)
        c.expect((pieces("V1"), pieces("A1")) == before, "JoinEdit puts both back as they were")
        e.undo()
        c.expect(len(pieces("V1")) == 2, "Undo splits them again")
        e.redo()
        c.expect((pieces("V1"), pieces("A1")) == before, "Redo joins them")

        print("== the shell")
        app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
        dark(app)

        def settle(secs=0.3):
            t0 = time.perf_counter()
            while time.perf_counter() - t0 < secs:
                app.processEvents()
                time.sleep(0.005)

        e.set_preference(LAYOUT, L.default())
        e.set_monitor("record")
        e.play_sequence(seq)
        e.pause()
        e.seek_frame(300)
        sh = Shell(e)
        settle(1.5)
        tl = sh.widgets["timeline"].instance
        cv = tl.canvas

        def run(action):
            t0 = time.perf_counter()
            A.run(A.Context(sh, sh.focused_panel()), action)
            return (time.perf_counter() - t0) * 1000

        ms = run("editbrain.add_edit")
        settle(0.3)
        c.expect([s for s, *_ in pieces("V1")] == [0, 300] and [s for s, *_ in pieces("A1")] == [0, 300], f"H splits V1 and A1 at the playhead ({ms:.0f} ms)")
        c.expect(ms < 100, f"as fast as an edit ({ms:.0f} ms, within 100)")
        c.expect(A.ACTIONS["editbrain.add_edit"].title == "Add edit" and "h" in [k for k, v in sh.keymap["anywhere"].items() if v == "editbrain.add_edit"], "on H")
        tl.set_tracks_off({a1})
        e.seek_frame(400)
        settle(0.2)
        run("editbrain.add_edit")
        settle(0.3)
        c.expect([s for s, *_ in pieces("V1")] == [0, 300, 400] and [s for s, *_ in pieces("A1")] == [0, 300], "A1's selector off: V1 alone")
        tl.set_tracks_off(set())
        settle(0.2)

        B, Ty, M = QtCore.Qt.MouseButton, QtCore.QEvent.Type, QtCore.Qt.KeyboardModifier
        tl.zoom_fit()
        settle(0.2)

        def mouse(kind, x, y, button, mods):
            pos = QtCore.QPointF(x, y)
            buttons = B.LeftButton if kind != Ty.MouseButtonRelease else B.NoButton
            QtWidgets.QApplication.sendEvent(cv, QtGui.QMouseEvent(kind, pos, QtCore.QPointF(cv.mapToGlobal(pos.toPoint())), button, buttons, mods))

        def lane_y(name):
            return next(top + lh / 2 for tr, top, lh in cv.lanes() if tr["name"] == name)

        x = cv.x_of(500 * F)
        mouse(Ty.MouseButtonPress, x, lane_y("V1"), B.LeftButton, M.ControlModifier)
        mouse(Ty.MouseButtonRelease, x, lane_y("V1"), B.LeftButton, M.ControlModifier)
        settle(0.3)
        near = lambda name: [s for s, *_ in pieces(name) if abs(s - 500) <= 3]  # noqa: E731  (the click lands on the frame edge nearest it)
        c.expect(len(near("V1")) == 1 and near("V1") == near("A1"), f"Ctrl+click splits the V1 piece and its linked A1 piece there ({near('V1')}, {near('A1')})")
        count = (len(pieces("V1")), len(pieces("A1")))
        last = pieces("V1")[-1][0]
        x0 = cv.x_of((last + 200) * F)
        mouse(Ty.MouseButtonPress, x0, lane_y("V1"), B.LeftButton, M.ControlModifier)
        for k in range(1, 9):
            mouse(Ty.MouseMove, x0 + 6 * k, lane_y("V1"), B.NoButton, M.ControlModifier)
            settle(0.02)
        mouse(Ty.MouseButtonRelease, x0 + 48, lane_y("V1"), B.LeftButton, M.ControlModifier)
        settle(0.4)
        c.expect((len(pieces("V1")), len(pieces("A1"))) == count, f"a Ctrl-drag splits nothing: it is the insert move ({count} pieces)")
        if pieces("V1")[-1][0] != last:  # the move made: taken off again
            e.undo()
            settle(0.3)
        through = sum(1 for i in tl.tracks[0]["items"] if i.get("through"))
        c.expect(through == 3, f"the timeline has V1's three through edits to draw dotted ({through})")

        print("== Delete joins")
        tl.points = {(v1, 300 * F, "both"), (a1, 300 * F, "both")}
        t0 = time.perf_counter()
        tl.remove_transition()
        ms = (time.perf_counter() - t0) * 1000
        settle(0.3)
        c.expect(300 not in [s for s, *_ in pieces("V1")] and 300 not in [s for s, *_ in pieces("A1")], f"with the through edit's points chosen, Delete joins it ({ms:.0f} ms)")
        e.undo()
        settle(0.2)
        c.expect(300 in [s for s, *_ in pieces("V1")] and 300 in [s for s, *_ in pieces("A1")], "one undo step")

        print("== Delete lifts the chosen clips")
        from PySide6 import QtTest
        tl.points = set()
        was = (pieces("V1"), pieces("A1"))
        second = sorted(tl.tracks[0]["items"], key=lambda i: i["start"])[1]
        tl.select([second])
        cv.setFocus()
        settle(0.2)
        version = e.project()["version"]
        QtTest.QTest.keyClick(cv, QtCore.Qt.Key.Key_Delete)
        settle(0.4)
        now = pieces("V1")
        at = second["start"] // F
        ids = [i["id"] for t in e.timeline(seq)["tracks"] if t["name"] == "V1" for i in t["items"]]
        others = lambda ps: [p[:3] for p in ps if p[0] != at]  # noqa: E731  (the next piece's cut is a through edit no more)
        c.expect(second["id"] not in ids and others(now) == others(was[0]) and pieces("A1") == was[1] and not tl.selected,
                 f"the Delete key lifts the chosen V1 clip: gone, nothing closed up, A1 as it was ({now}; was {was[0]})")
        c.expect(e.project()["version"] == version + 1 and e.project()["undo"] == "Lift", f"one undo step ({e.project()['undo']})")
        e.undo()
        settle(0.3)
        c.expect(pieces("V1") == was[0], "undone: the clip back")
        tl.select([])
        QtTest.QTest.keyClick(cv, QtCore.Qt.Key.Key_Delete)
        settle(0.2)
        c.expect(pieces("V1") == was[0], "with nothing chosen, Delete changes nothing")
    finally:
        if sh is not None:
            sh.quit()
        for k, v in saved.items():
            e.set_preference(k, v)
        e.close_project()
    print(f"Add edit check: {'PASS' if not c.failures else 'FAIL'}")
    sys.exit(1 if c.failures else 0)


if __name__ == "__main__":
    main()
