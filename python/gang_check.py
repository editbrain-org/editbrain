"""Gang the monitors (SetGang): either playhead moves both.

    .venv/bin/python python/gang_check.py --dir /tmp/gang

The shell check's camera clip in the source monitor at frame 200, its sequence in the
record monitor at frame 50.
- Not both loaded (a fresh engine): refused.
- Ganged, both say so; a seek, a step, a go to frame on the record monitor moves the
  source by the same; made active, the source moves the record likewise.
- Playing (and J K L) both play in step, the other unheard; stopped, still the same
  distance apart: twenty stops, either way, at different moments, exactly 150 frames.
- Either loading something else lets the gang go.
- In the shell: the gang button in the monitor buttons shows on, filled; Ctrl+G gangs
  too. The active monitor is outlined in its color, the other plain.
"""

import argparse
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
from check_media import grabbed  # noqa: E402
from editbrain.client import Engine, EngineError  # noqa: E402
from m7_shell_check import Check, LAYOUT, cut  # noqa: E402
from editbrain_shell import layout as L  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--socket")
    a = ap.parse_args()
    os.makedirs(a.dir, exist_ok=True)
    c = Check()
    e = Engine(a.socket)
    saved = e.preferences("shell.")

    def mon(role):
        return next(m for m in e.status().monitors if m.monitor == {"record": 1, "source": 2}[role])

    def until(test, secs=3.0):
        t0 = time.perf_counter()
        while time.perf_counter() - t0 < secs:
            if test():
                return True
            time.sleep(0.01)
        return False

    def apart():
        return mon("source").frame - mon("record").frame

    sh = None
    try:
        seq, clip = cut(e, a.dir)
        e.set_gang(False)
        e.set_monitor("source")
        e.play_clip(clip)
        e.pause()
        e.seek_frame(200)
        e.set_monitor("record")
        if not mon("record").session_open:  # a fresh engine: nothing in it yet
            try:
                e.set_gang(True)
                c.expect(False, "refused with one monitor empty")
            except EngineError as err:
                c.expect(True, f"refused with one monitor empty ({err})")
        e.play_sequence(seq)
        e.pause()
        e.seek_frame(50)
        until(lambda: mon("record").frame == 50 and mon("source").frame == 200)

        print("== ganged, stopped")
        e.set_gang(True)
        c.expect(mon("record").ganged and mon("source").ganged, "both monitors say they are ganged")
        e.seek_frame(80)
        c.expect(until(lambda: mon("record").frame == 80 and mon("source").frame == 230), f"a seek on the record monitor moves the source by the same ({mon('source').frame})")
        e.step(5)
        c.expect(until(lambda: mon("record").frame == 85 and mon("source").frame == 235), f"a step too ({mon('record').frame}, {mon('source').frame})")
        e.step(-10)
        c.expect(until(lambda: mon("record").frame == 75 and mon("source").frame == 225), f"and back ({mon('record').frame}, {mon('source').frame})")
        e.set_monitor("source")
        e.seek_frame(300)
        c.expect(until(lambda: mon("source").frame == 300 and mon("record").frame == 150), f"made active, the source moves the record ({mon('record').frame})")

        print("== ganged, playing")
        e.set_monitor("record")
        e.play()
        c.expect(until(lambda: mon("record").playing and mon("source").playing and mon("record").frame > 170), "playing, both play")
        gaps = []
        for _ in range(20):
            time.sleep(0.05)
            gaps.append(apart())
        c.expect(all(abs(g - 150) <= 1 for g in gaps), f"in step as they play, within a frame ({sorted(set(gaps))})")
        e.shuttle(1)
        c.expect(until(lambda: mon("source").playing and mon("record").frame > 260), "L again: both faster")
        e.shuttle(0)
        c.expect(until(lambda: not mon("record").playing and not mon("source").playing), "stopped, both stop")
        c.expect(until(lambda: apart() == 150), f"still 150 frames apart ({apart()})")
        e.shuttle(-1)
        until(lambda: mon("source").playing, 1)
        time.sleep(0.4)
        e.pause()
        c.expect(until(lambda: not mon("source").playing and apart() == 150), f"backwards too ({apart()})")
        # Stopped at any moment, either way, ten times each: still exactly 150 apart (a
        # pause lands a moment after it is asked for, and once in a while crossed a frame).
        gaps = []
        for n in range(20):
            e.shuttle(1 if n % 2 else -1)
            until(lambda: mon("source").playing, 1)
            time.sleep(0.15 + 0.013 * n)
            e.pause()
            until(lambda: not mon("source").playing and not mon("record").playing, 2)
            time.sleep(0.05)
            gaps.append(apart())
        c.expect(all(g == 150 for g in gaps), f"stopped twenty times, either way: 150 apart each time ({gaps})")

        print("== let go")
        e.set_monitor("source")
        e.play_clip(clip)
        e.pause()
        c.expect(not mon("record").ganged and not mon("source").ganged, "loading something else lets the gang go")
        f = mon("record").frame
        e.seek_frame(10)
        time.sleep(0.2)
        c.expect(mon("record").frame == f, "and the record monitor stays put")
        e.set_monitor("record")

        print("== in the shell")
        from PySide6 import QtWidgets
        from editbrain_shell import actions as A, buttons as B
        from editbrain_shell.__main__ import dark
        from editbrain_shell.shell import Shell
        app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
        dark(app)
        e.set_preference(LAYOUT, L.default())
        sh = Shell(e)
        t0 = time.perf_counter()
        while time.perf_counter() - t0 < 1.0:
            app.processEvents()
        c.expect("editbrain.gang" in B.default_monitor_bar()["slots"], "the gang button is among the monitor buttons")
        A.run(A.Context(sh, sh.focused_panel()), "editbrain.gang")
        t0 = time.perf_counter()
        while time.perf_counter() - t0 < 1.0 and not B.STATES.ganged:
            app.processEvents()
        c.expect(B.STATES.ganged and B.STATES.on(sh, "editbrain.gang") and mon("record").ganged, "its button gangs them and shows on")
        A.run(A.Context(sh, sh.focused_panel()), "editbrain.gang")
        t0 = time.perf_counter()
        while time.perf_counter() - t0 < 1.0 and B.STATES.ganged:
            app.processEvents()
        c.expect(not B.STATES.ganged and not mon("record").ganged, "and again lets them go")
        from PySide6 import QtCore
        from PySide6.QtTest import QTest
        sh.focus("timeline")
        QTest.keyClick(app.focusWidget() or sh.windows[0], QtCore.Qt.Key.Key_G, QtCore.Qt.KeyboardModifier.ControlModifier)
        t0 = time.perf_counter()
        while time.perf_counter() - t0 < 1.0 and not B.STATES.ganged:
            app.processEvents()
        c.expect(B.STATES.ganged and mon("record").ganged, "Ctrl+G gangs them")
        QTest.keyClick(app.focusWidget() or sh.windows[0], QtCore.Qt.Key.Key_G, QtCore.Qt.KeyboardModifier.ControlModifier)
        t0 = time.perf_counter()
        while time.perf_counter() - t0 < 1.0 and B.STATES.ganged:
            app.processEvents()
        c.expect(not B.STATES.ganged, "and again lets them go")

        print("== which monitor is active, by its outline")
        bodies = {r: sh.widgets[r].instance.body for r in ("source", "record")}
        OUTLINE = sys.modules[type(bodies["record"]).__module__].OUTLINE  # the panel kind's module, as the shell loaded it

        def edge(r):
            img = grabbed(bodies[r])
            return img.pixelColor(round((OUTLINE - 1) * img.devicePixelRatio()), img.height() // 2).name()

        for role in ("source", "record"):
            e.set_monitor(role)
            t0 = time.perf_counter()
            while time.perf_counter() - t0 < 1.0 and bodies[role].shown_active is not True:
                app.processEvents()
            other = "record" if role == "source" else "source"
            want = sh.theme.color(f"{role}_monitor").name()
            c.expect(bodies[role].shown_active and not bodies[other].shown_active and edge(role) == want and edge(other) == sh.theme.color("monitor_outline").name(),
                     f"{role} active: outlined in its color ({edge(role)}), the other plain ({edge(other)})")
    finally:
        try:
            e.pause()
            e.set_gang(False)
        except EngineError:
            pass
        if sh is not None and sh.windows:
            sh.close()
        for k in set(e.preferences("shell.")) - set(saved):
            e.set_preference(k, remove=True)
        for k, v in saved.items():
            e.set_preference(k, v)
    for f in c.failures:
        print(f"FAIL: {f}")
    print(f"Gang check: {'FAIL' if c.failures else 'PASS'}")
    sys.exit(1 if c.failures else 0)


if __name__ == "__main__":
    main()
