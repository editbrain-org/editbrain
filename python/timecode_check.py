"""Typing a timecode to go to.

    .venv/bin/python python/timecode_check.py --dir /tmp/timecode

- Clicking a monitor's timecode opens it as a field, the frame's timecode chosen;
  typing one and Enter goes there; Esc leaves it, where it was.
- Fewer digits keep the higher ones of where it is; + and - go that far from here; a
  trailing f counts frames; past the end it stops at the last frame; nonsense is said,
  the playhead left where it was.
- The number pad's digits, + and - open the active monitor's field with that typed,
  from the timeline too; Num Enter goes.
- The source monitor's field moves the source, not the record.
- Go to a timecode is a command for scripts; Type a timecode… is in the Mark menu and
  the monitors' right-click menus with its keys (Num 0–9).
"""

import argparse
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
from editbrain.client import Engine  # noqa: E402
from m7_shell_check import Check, cut  # noqa: E402

F = 705_600_000 * 1001 // 24000


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--socket")
    a = ap.parse_args()
    os.makedirs(a.dir, exist_ok=True)
    from PySide6 import QtCore, QtGui, QtWidgets
    from PySide6.QtTest import QTest
    from editbrain_shell import actions as A
    from editbrain_shell import layout as L
    from editbrain_shell.__main__ import dark
    from editbrain_shell.shell import LAYOUT, Shell

    c = Check()
    e = Engine(a.socket)
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    dark(app)
    Ty, K, Mo = QtCore.QEvent.Type, QtCore.Qt.Key, QtCore.Qt.KeyboardModifier

    def settle(secs=0.3):
        t0 = time.perf_counter()
        while time.perf_counter() - t0 < secs:
            app.processEvents()
            time.sleep(0.005)

    sh = None
    try:
        e.set_preference(LAYOUT, L.default())
        seq, clip = cut(e, a.dir)
        e.set_monitor("record")
        e.play_sequence(seq)
        e.pause()
        e.seek_frame(500)
        sh = Shell(e)
        settle(1.2)
        rec = next(h.instance for h in sh.widgets.values() if h.panel["kind"] == "monitor" and h.panel["args"].get("monitor") == "record")
        st = sh.monitor_states["record"]
        tc = st.timecode
        sh.windows[0].activateWindow()  # as a click finds it
        t0 = time.time()
        while app.activeWindow() is None and time.time() - t0 < 5:
            settle(0.05)

        def frame(role="record"):
            settle(0.3)
            return sh.monitor_states[role].frame

        def click_readout(m):
            r = m.readout
            pos = QtCore.QPointF(r.width() / 2, r.height() / 2)
            for kind, buttons in ((Ty.MouseButtonPress, QtCore.Qt.MouseButton.LeftButton), (Ty.MouseButtonRelease, QtCore.Qt.MouseButton.NoButton)):
                QtWidgets.QApplication.sendEvent(r, QtGui.QMouseEvent(kind, pos, QtCore.QPointF(r.mapToGlobal(pos.toPoint())), QtCore.Qt.MouseButton.LeftButton, buttons, Mo.NoModifier))
            t0 = time.time()
            while app.focusWidget() is not m.readout.field and time.time() - t0 < 2:
                settle(0.02)

        def typed(m, text, enter=K.Key_Return):
            click_readout(m)
            f = m.readout.field
            QTest.keyClicks(f, text)
            QTest.keyClick(f, enter)
            return frame(m.role)

        print("== clicking the timecode")
        click_readout(rec)
        f = rec.readout.field
        c.expect(f.isVisible() and f.text() == tc(500) and f.selectedText() == tc(500), f"it opens as a field, the timecode chosen ({f.text()!r})")
        QTest.keyClicks(f, "1:00:00")
        QTest.keyClick(f, K.Key_Escape)
        c.expect(not f.isVisible() and frame() == 500, "Esc leaves it, where it was")

        start = st.timecode_start // st.frame_flicks()
        c.expect(typed(rec, tc(1000)) == 1000, f"a whole timecode: there ({frame()})")
        c.expect(typed(rec, tc(1234).replace(":", "")) == 1234, f"its digits alone ({frame()})")
        here = frame()
        want = (start + here) - (start + here) % 24 + 12 - start
        c.expect(typed(rec, "12") == want, f"fewer digits keep the higher ones of where it is ({frame()}, {want})")
        c.expect(typed(rec, "+1:00") == want + 24, f"+1:00 a second on ({frame()})")
        c.expect(typed(rec, "+100") == want + 48, f"+100 a second more ({frame()})")
        c.expect(typed(rec, "-12") == want + 36, f"-12 twelve frames back ({frame()})")
        c.expect(typed(rec, "+48f") == want + 84, f"+48f 48 frames on ({frame()})")
        c.expect(typed(rec, "200f") == 200, f"200f frame 200 from the start ({frame()})")
        c.expect(typed(rec, "+99:00:00") == st.end - 1, f"past the end: the last frame ({frame()}, end {st.end})")
        typed(rec, "200f")
        said = []
        was_say = sh.say
        sh.say = lambda text, *a_, **k_: (said.append(text), was_say(text, *a_, **k_))
        c.expect(typed(rec, "1:xx") == 200 and any("not a timecode" in s for s in said), f"nonsense is said, the playhead stays ({said[-1:] if said else None})")
        sh.say = was_say

        print("== the number pad")
        tl = sh.widgets["timeline"].instance
        sh.focus("timeline")
        tl.canvas.setFocus()
        settle(0.2)
        QtWidgets.QApplication.sendEvent(tl.canvas, QtGui.QKeyEvent(Ty.KeyPress, K.Key_Plus, Mo.KeypadModifier, "+"))
        QtWidgets.QApplication.sendEvent(tl.canvas, QtGui.QKeyEvent(Ty.KeyRelease, K.Key_Plus, Mo.KeypadModifier, "+"))
        settle(0.2)
        f = rec.readout.field
        c.expect(f.isVisible() and f.text() == "+" and f.hasFocus(), f"Num + from the timeline opens the record monitor's field with + typed ({f.text()!r})")
        QTest.keyClicks(f, "10")
        QTest.keyClick(f, K.Key_Enter, Mo.KeypadModifier)
        c.expect(frame() == 210, f"Num Enter goes ({frame()})")

        print("== the source monitor")
        src = next(h.instance for h in sh.widgets.values() if h.panel["kind"] == "monitor" and h.panel["args"].get("monitor") == "source")
        if not src.readout.isVisible():
            sh.focus(next(i for i, h in sh.widgets.items() if h.instance is src))
            A.run(A.Context(sh, None), "shell.go_to_source")
            settle(0.5)
        e.set_monitor("source")
        e.play_clip(clip)
        e.pause()
        settle(0.8)
        c.expect(typed(src, "300f") == 300 and frame("record") == 210, f"the source's field moves the source, not the record ({frame('source')}, {frame('record')})")

        print("== commands and menus")
        e.set_monitor("record")
        settle(0.2)
        A.run(A.Context(sh, None), {"action": "editbrain.go_to_timecode", "args": {"to": "100f"}})
        c.expect(frame() == 100, f"Go to a timecode for scripts ({frame()})")
        c.expect(sh.key_text("editbrain.type_timecode") == "Num 0–9", f"its keys shown as one ({sh.key_text('editbrain.type_timecode')!r})")
        m = rec.picture_menu(None)
        c.expect(any(q.data() == "editbrain.type_timecode" and "Num 0–9" in q.text() for q in m.q.actions()), "in the picture's right-click menu with its keys")
    finally:
        try:
            if sh is not None:
                sh.close()
            e.close_project()
        except Exception as x:  # noqa: BLE001
            print(f"cleanup: {x}")
    for f in c.failures:
        print(f"FAIL: {f}")
    print(f"Timecode check: {'FAIL' if c.failures else 'PASS'}")
    sys.exit(1 if c.failures else 0)


if __name__ == "__main__":
    main()
