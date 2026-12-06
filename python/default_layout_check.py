"""Your own default layout.

    .venv/bin/python python/default_layout_check.py --dir /tmp/default_layout

- Window ▸ Default layout, Make this my default layout, Factory layout and Forget my
  default layout are in the Window menu.
- With the top toolbar put above the timeline, Make this my default layout keeps it:
  Factory layout puts the toolbar back along the top, Default layout above the
  timeline again.
- A start with no saved layout opens with your default.
- Forget my default layout: Default layout gives the factory one again.
- Dragging a toolbar by its handle (a sequence in the record monitor): the monitors go
  blank while it is held, as for a divider, no move holds the shell up, and they show
  again once it is let go.
"""

import argparse
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
from editbrain.client import Engine  # noqa: E402
from m7_shell_check import Check  # noqa: E402

MINE = "shell.default_layout"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--socket")
    a = ap.parse_args()
    os.makedirs(a.dir, exist_ok=True)
    from PySide6 import QtWidgets
    from editbrain_shell import actions as A
    from editbrain_shell import layout as L
    from editbrain_shell.__main__ import dark
    from editbrain_shell.shell import LAYOUT, Shell

    c = Check()
    e = Engine(a.socket)
    saved = e.preferences("shell.")
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    dark(app)

    def settle(secs=0.3):
        t0 = time.perf_counter()
        while time.perf_counter() - t0 < secs:
            app.processEvents()
            time.sleep(0.005)

    sh = None
    try:
        e.set_preference(MINE, remove=True)
        e.set_preference(LAYOUT, L.default())
        sh = Shell(e)
        settle(1.0)

        def run(name):
            A.run(A.Context(sh, sh.focused_panel()), name)
            settle(0.4)

        def area():
            return sh.snapshot()["windows"][0]["toolbars"]["top"]["area"]

        win = next(q.menu() for q in sh.windows[0].menuBar().actions() if q.text() == "&Window")
        texts = [q.text().split("\t")[0] for m in [win] + win.findChildren(QtWidgets.QMenu) for q in m.actions()]
        want = ["Default layout", "Make this my default layout", "Factory layout", "Forget my default layout"]
        c.expect(all(w in texts for w in want), f"in the Window menu ({[w for w in want if w not in texts]} missing)")

        A.run(A.Context(sh, None), {"action": "shell.toolbar_area", "args": {"toolbar": "top", "area": "timeline"}})
        settle(0.4)
        c.expect(area() == "timeline", f"the top toolbar above the timeline ({area()})")
        run("shell.make_default_layout")
        c.expect(e.preferences(MINE).get(MINE) is not None, "Make this my default layout keeps it")
        run("shell.factory_layout")
        c.expect(area() == "top", f"Factory layout: the toolbar along the top ({area()})")
        run("shell.default_layout")
        c.expect(area() == "timeline", f"Default layout: yours, the toolbar above the timeline ({area()})")

        sh.close()
        settle(0.3)
        e.set_preference(LAYOUT, remove=True)
        sh = Shell(e)
        settle(1.0)
        c.expect(area() == "timeline", f"a start with no layout kept opens with yours ({area()})")

        print("== dragging a toolbar")
        from PySide6 import QtCore, QtTest
        from m7_shell_check import cut
        seq, _ = cut(e, a.dir)
        e.set_monitor("record")
        e.play_sequence(seq)
        e.pause()
        run("shell.factory_layout")
        settle(1.0)
        tb = sh.windows[0].toolbars["top"]
        y = tb.height() // 2
        QtTest.QTest.mousePress(tb, QtCore.Qt.MouseButton.LeftButton, QtCore.Qt.KeyboardModifier.NoModifier, QtCore.QPoint(4, y))
        times, blank = [], []
        for i in range(1, 30):
            t0 = time.perf_counter()
            QtTest.QTest.mouseMove(tb, QtCore.QPoint(4 + i * 3, y + i * 6))
            app.processEvents()
            times.append((time.perf_counter() - t0) * 1000)
            blank.append(sh.blanked)
            time.sleep(0.016)
        QtTest.QTest.mouseRelease(tb, QtCore.Qt.MouseButton.LeftButton, QtCore.Qt.KeyboardModifier.NoModifier, QtCore.QPoint(4 + 29 * 3, y + 29 * 6))
        settle(0.5)
        c.expect(all(blank), "the monitors are blank while a toolbar is held, as for a divider")
        c.expect(max(times[1:]) < 150, f"no move of the drag holds the shell up (the slowest after the first {max(times[1:]):.0f} ms, within 150)")
        c.expect(not sh.blanked, "let go, the monitors show again")
        A.run(A.Context(sh, None), {"action": "shell.toolbar_area", "args": {"toolbar": "top", "area": "top"}})
        settle(0.4)

        run("shell.forget_default_layout")
        c.expect(e.preferences(MINE).get(MINE) is None, "Forget my default layout forgets it")
        run("shell.default_layout")
        c.expect(area() == "top", f"then Default layout is the factory one ({area()})")
    finally:
        if sh is not None and sh.windows:
            sh.close()
        for k in set(e.preferences("shell.")) - set(saved):
            e.set_preference(k, remove=True)
        for k, v in saved.items():
            e.set_preference(k, v)
    for f in c.failures:
        print(f"FAIL: {f}")
    print(f"Default layout check: {'FAIL' if c.failures else 'PASS'}")
    sys.exit(1 if c.failures else 0)


if __name__ == "__main__":
    main()
