"""The alpha pass's small finishes.

    .venv/bin/python python/alpha_finishes_check.py --dir /tmp/finishes

On the shell check's cut, in the default layout:
- The Audio Mixer's strips have M and S: clicking one mutes or solos the track (not an
  undo step), and a mute set elsewhere (the timeline's M) shows on the strip.
- A timeline item's right-click menu offers a dissolve at the nearest cut (Transition ▸ Dissolve).
- Window ▸ Keymap editor… is the keymap editor's name.
- ` expands the panel under the mouse to fill its window and puts it back, the layout
  kept as it was; playing, refused while it would resize a monitor.
- Quit asks while a render or an ingest is going: no answer, no quit; canceling is
  offered for an ingest too; quit once they finish waits, and quits when they have.
"""

import argparse
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
from editbrain.client import Engine  # noqa: E402
from editbrain_shell import layout as L  # noqa: E402
from m7_shell_check import Check, LAYOUT, cut  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--socket")
    a = ap.parse_args()
    os.makedirs(a.dir, exist_ok=True)
    from PySide6 import QtCore, QtGui, QtWidgets
    from editbrain_shell import actions as A
    from editbrain_shell.__main__ import dark
    from editbrain_shell.shell import Shell, STOP_TO_RESIZE

    c = Check()
    e = Engine(a.socket)
    saved = e.preferences("shell.")
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    dark(app)
    sh = None

    def settle(secs=0.3):
        t0 = time.perf_counter()
        while time.perf_counter() - t0 < secs:
            app.processEvents()
            time.sleep(0.005)

    def until(test, secs=3.0):
        t0 = time.perf_counter()
        while time.perf_counter() - t0 < secs:
            app.processEvents()
            if test():
                return True
            time.sleep(0.005)
        return False

    try:
        seq, _ = cut(e, a.dir)
        tracks = {t["name"]: t["id"] for t in e.timeline(seq, end=-1)["tracks"]}
        a1 = tracks["A1"]
        e.set_preference(LAYOUT, L.default())
        e.set_monitor("record")
        e.play_sequence(seq)
        e.pause()
        e.seek_frame(300)
        sh = Shell(e)
        settle(1.5)

        print("== mute and solo in the Audio Mixer")
        A.run(A.Context(sh, sh.focused_panel()), "audio.mixer")
        settle(0.5)
        mx = sh.widgets["mixer"].instance
        s1 = mx.strips[a1]
        version = e.project()["version"]
        s1.mute.click()
        c.expect(until(lambda: a1 in e.track_monitoring(seq)["muted"]) and s1.mute.isChecked(), "M on A1's strip mutes A1")
        c.expect(e.project()["version"] == version, "not an undo step")
        s1.mute.click()
        s1.solo.click()
        c.expect(until(lambda: e.track_monitoring(seq) == {"muted": [], "soloed": [a1]}), f"M again lets go; S solos it ({e.track_monitoring(seq)})")
        s1.solo.click()
        e.set_track_monitoring(seq, a1, muted=True)  # as the timeline's M does it
        c.expect(until(lambda: s1.mute.isChecked()), "a mute set elsewhere shows on the strip")
        e.set_track_monitoring(seq, a1, muted=False)
        c.expect(until(lambda: not s1.mute.isChecked()), "and its letting go")

        print("== the item menu")
        tl = sh.widgets["timeline"].instance
        sh.focus("timeline")
        settle(0.3)
        cv = tl.canvas
        seen = []

        def read_menu():  # the menu open: what it offers, then closed
            m = QtWidgets.QApplication.activePopupWidget()
            if m is not None:
                seen.append([q.text() for q in m.actions()] + [x.text() for q in m.actions() if q.menu() and q.text() == "Transition" for x in q.menu().actions()])
                m.close()

        QtCore.QTimer.singleShot(300, read_menu)
        v1 = next(t for t in tl.tracks if t["name"] == "V1")
        it = v1["items"][0]
        y = next(top + lh / 2 for tr, top, lh in cv.lanes() if tr["id"] == v1["id"])
        x = cv.x_of(it["start"] + it["dur"] / 2)
        pos = QtCore.QPoint(round(x), round(y))
        QtWidgets.QApplication.sendEvent(cv, QtGui.QContextMenuEvent(QtGui.QContextMenuEvent.Reason.Mouse, pos, cv.mapToGlobal(pos)))
        texts = seen[0] if seen else []
        c.expect("Transition" in texts and any(t.startswith("Dissolve") for t in texts), f"a timeline item's right-click menu offers Transition ▸ Dissolve ({[t for t in texts if t][:6]})")

        print("== the keymap editor's name")
        c.expect(A.ACTIONS["shell.keyboard"].title == "Keymap editor…", "Window ▸ Keymap editor…")

        print("== ` expands a panel")
        before = sh.snapshot()
        mon = sh.widgets["record"]
        sh.expand("timeline")
        settle(0.3)
        tlw = sh.widgets["timeline"]
        win = tlw.window()
        c.expect(not mon.isVisible() and tlw.isVisible() and tlw.height() > win.height() * 0.6,
                 f"the timeline fills its window, the monitors hidden ({tlw.width()}x{tlw.height()} of {win.width()}x{win.height()})")
        c.expect(sh.snapshot() == before, "the layout kept is still the one it was")
        sh.expand()
        settle(0.3)
        c.expect(mon.isVisible() and L.find(sh.snapshot(), "record") is not None and sh.snapshot() == before, "` again puts it back as it was")
        # The key, on the panel under the mouse.
        QtGui.QCursor.setPos(tlw.mapToGlobal(tlw.rect().center()))
        settle(0.2)
        c.expect(sh.panel_under_pointer() == "timeline", f"the panel under the mouse is found ({sh.panel_under_pointer()})")
        QtTest = __import__("PySide6.QtTest", fromlist=["QTest"])
        QtTest.QTest.keyClick(app.focusWidget() or win, QtCore.Qt.Key.Key_QuoteLeft)
        settle(0.3)
        c.expect(sh.expanded is not None and not mon.isVisible(), "` expands it")
        QtTest.QTest.keyClick(app.focusWidget() or win, QtCore.Qt.Key.Key_QuoteLeft)
        settle(0.3)
        c.expect(sh.expanded is None and mon.isVisible(), "and ` again puts it back")
        e.play()
        until(lambda: sh.playing)
        sh.expand("timeline")
        settle(0.2)
        c.expect(sh.expanded is None and mon.isVisible() and sh.tip is not None and sh.tip.text() == STOP_TO_RESIZE,
                 "playing, refused: it would hide the monitors, a tip saying why")
        e.pause()
        until(lambda: not sh.playing)

        print("== Quit asks while a render or an ingest is going")
        offered = []
        real_ask = sh.ask
        sh.ask = lambda text, choices: offered.append(choices) or None
        sh.still_going = lambda: ([], [type("J", (), {"library": "/x", "job": 3, "state": "running"})()])
        c.expect(sh.quit() is False and offered and "cancel" in offered[0], f"an ingest going: canceling it is offered too ({offered[:1]})")
        sh.ask = real_ask
        going = [[type("R", (), {"id": 1, "state": "rendering"})()], []]
        sh.still_going = lambda: tuple(going)
        sh.answers = [None]
        c.expect(sh.quit() is False and not sh.quitting, "asked, and no answer: no quit")
        sh.answers = ["wait"]
        c.expect(sh.quit() is False and not sh.quitting and sh.quit_waiting is not None, "Quit once they finish: waiting")
        settle(1.3)
        c.expect(not sh.quitting, "still going: still waiting")
        going[0] = []
        c.expect(until(lambda: sh.quitting, 3), "they finish: it quits")
    finally:
        if sh is not None and sh.windows:
            sh.close()
        for k in set(e.preferences("shell.")) - set(saved):
            e.set_preference(k, remove=True)
        for k, v in saved.items():
            e.set_preference(k, v)
    for f in c.failures:
        print(f"FAIL: {f}")
    print(f"Alpha finishes check: {'FAIL' if c.failures else 'PASS'}")
    sys.exit(1 if c.failures else 0)


if __name__ == "__main__":
    main()
