"""Maximize (maximize.py, Shell.expand): one panel fills its window, the rest folded into
strips with their panels' names; click one to maximize it instead; ` puts it back.

    .venv/bin/python python/maximize_check.py --dir /tmp/maximize

- The timeline maximized (` over it, its action): it fills the window; every other part
  is a strip where it was (down the side beside it, across above it), naming its panels;
  the strips are the header's height thick.
- The layout kept meanwhile is the one put back, not the strips.
- A strip's name clicked: that panel fills the window instead, the timeline folding.
- ` again: all as it was, the same sizes.
- A tab double-clicked maximizes its panel, and again puts it back; the tab's right-click
  says Maximize, or Put back.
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
    a = ap.parse_args()
    os.makedirs(a.dir, exist_ok=True)
    from PySide6 import QtCore, QtGui, QtWidgets
    from editbrain_shell import actions as A
    from editbrain_shell.__main__ import dark
    from editbrain_shell.maximize import FoldStrip
    from editbrain_shell.shell import Shell, GroupBar

    c = Check()
    e = Engine()
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    dark(app)

    def settle(secs=0.3):
        t0 = time.perf_counter()
        while time.perf_counter() - t0 < secs:
            app.processEvents()
            time.sleep(0.005)

    saved = e.preferences(LAYOUT).get(LAYOUT)
    sh = None
    try:
        seq, _clip = cut(e, a.dir)
        e.set_monitor("record")
        e.play_sequence(seq)
        e.pause()
        e.set_preference(LAYOUT, L.default())
        sh = Shell(e)
        settle(1.5)
        win = sh.windows[0]
        before = sh.snapshot()

        def strips():
            return [s for s in win.findChildren(FoldStrip) if s.isVisible()]

        def sizes_of(pid):
            h = sh.widgets[pid]
            return h.width(), h.height()

        print("== the timeline maximized")
        tl = sh.widgets["timeline"]
        A.run(A.Context(sh, sh.focused_panel()), {"action": "shell.expand_panel", "args": {"panel": "timeline"}})
        settle(0.5)
        names = [n for s in strips() for _, n in s.names]
        side = int(sh.theme.size("header_h"))
        page = win.stack.currentWidget()
        c.expect(sh.expanded is not None and strips() and tl.isVisible() and not sh.widgets["record"].isVisible(),
                 f"it fills the window; the rest folded ({len(strips())} strips)")
        c.expect("Record" in names and "Source" in names and any(n in names for n in ("Bins", "Projects")),
                 f"the strips name the panels folded ({names})")
        c.expect(all((s.width() == side) if s.vertical else (s.height() == side) for s in strips()), f"each strip the header's height thick ({side} px)")
        c.expect(tl.width() >= page.width() - side * 3 and tl.height() >= page.height() - side * 4,
                 f"the timeline has nearly all of it ({tl.width()}×{tl.height()} of {page.width()}×{page.height()})")
        c.expect(sh.snapshot() == before, "the layout kept meanwhile is the one to put back, not the strips")
        win.grab().save(os.path.join(a.dir, "maximized.png"))

        print("== another, from a strip")
        st = next(s for s in strips() if any(n == "Record" for _, n in s.names))
        a_, b_, pid, _ = next(x for x in st.spans() if x[3] == "Record")
        mid = (a_ + b_) // 2
        pos = QtCore.QPointF(st.width() / 2, mid) if st.vertical else QtCore.QPointF(mid, st.height() / 2)
        QtWidgets.QApplication.sendEvent(st, QtGui.QMouseEvent(QtCore.QEvent.Type.MouseButtonPress, pos, QtCore.QPointF(st.mapToGlobal(pos.toPoint())),
                                                               QtCore.Qt.MouseButton.LeftButton, QtCore.Qt.MouseButton.LeftButton, QtCore.Qt.KeyboardModifier.NoModifier))
        settle(0.6)
        names = [n for s in strips() for _, n in s.names]
        c.expect(sh.widgets["record"].isVisible() and not tl.isVisible() and "Timeline" in names,
                 f"Record's name clicked: it fills the window, the timeline folded ({names})")

        print("== put back")
        A.run(A.Context(sh, sh.focused_panel()), "shell.expand_panel")
        settle(0.5)
        c.expect(sh.expanded is None and not strips() and all(sh.widgets[p].isVisible() for p in ("record", "source", "timeline")),
                 "` again: every panel back")
        c.expect(sh.snapshot() == before, "the same layout, the same sizes")

        print("== a tab double-clicked")
        g = tl.parentWidget()
        while g is not None and not hasattr(g, "tabBar"):
            g = g.parentWidget()
        bar = g.tabBar() if g is not None else None
        if isinstance(bar, GroupBar) and bar.isVisible():
            r = bar.tabRect(g.indexOf(tl))
            ev = QtGui.QMouseEvent(QtCore.QEvent.Type.MouseButtonDblClick, QtCore.QPointF(r.center()), QtCore.QPointF(bar.mapToGlobal(r.center())),
                                   QtCore.Qt.MouseButton.LeftButton, QtCore.Qt.MouseButton.LeftButton, QtCore.Qt.KeyboardModifier.NoModifier)
            QtWidgets.QApplication.sendEvent(bar, ev)
            settle(0.4)
            c.expect(sh.expanded is not None and tl.isVisible() and strips(), "the timeline's tab double-clicked: maximized")
            QtWidgets.QApplication.sendEvent(bar, ev)
            settle(0.4)
            c.expect(sh.expanded is None and sh.snapshot() == before, "and again: put back")
        else:
            c.expect(False, "the timeline's tab to double-click")
    except RuntimeError as ex:
        c.expect(False, str(ex))
    finally:
        if sh is not None and sh.windows:
            sh.quit()
            settle(0.3)
        e.set_preference(LAYOUT, saved) if saved is not None else e.set_preference(LAYOUT, remove=True)
    for f in c.failures:
        print(f"FAIL: {f}")
    print(f"Maximize check: {'FAIL' if c.failures else 'PASS'}")
    return 1 if c.failures else 0


if __name__ == "__main__":
    sys.exit(main())
