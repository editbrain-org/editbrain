"""macOS: the monitors shown through viewers, in the client's processes.

    .venv/bin/python python/mac_viewers_check.py --dir /tmp/mac_viewers

On macOS the engine can't present into a window given by id (m7_picture's subject): a
client shows each monitor through a viewer of its own (editbrain.qt.Monitor, the viewer
library). A cut of two pieces of the camera file on the record monitor and the clip on
the source monitor, each shown by a process of this check's own:
- Each monitor is in its own viewer, shared, and status names it by the id the viewer
  said hello with.
- The source plays in its viewer and the record stands on its frame, both shown each
  refresh; then the other way.
- A viewer's view made smaller: the engine draws at the new size.
- A viewer's process killed while its monitor plays: the engine answers at once, lets
  the viewer go, keeps its device, and the other monitor plays on.
- A new viewer for that monitor shows it again.
- A window given by id is refused, saying what macOS has in its place.
- A viewer closed lets go of its monitor.
"""

import argparse
import json
import os
import signal
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
from editbrain.client import Engine, EngineError  # noqa: E402

ROLE = {"record": 1, "source": 2}


def child(socket, role, size):
    """A process showing one monitor through a viewer; told on stdin: "resize W H" (points),
    "status" (the viewer's own account, a JSON line), "close"."""
    import threading

    from PySide6 import QtCore, QtWidgets
    from editbrain import qt
    e = Engine(socket)
    app = QtWidgets.QApplication(["mac viewers check"])
    w = QtWidgets.QWidget()
    w.setWindowTitle(f"{role} monitor")
    lay = QtWidgets.QVBoxLayout(w)
    lay.setContentsMargins(0, 0, 0, 0)
    m = qt.Monitor()
    lay.addWidget(m)
    w.resize(*size)
    w.show()
    app.processEvents()
    m.attach(e, role)

    class Bridge(QtCore.QObject):
        line = QtCore.Signal(str)

    def command(line):
        parts = line.split()
        if not parts or parts[0] == "close":
            m.detach()
            app.quit()
        elif parts[0] == "resize":
            w.resize(int(parts[1]), int(parts[2]))
        elif parts[0] == "status":
            print(json.dumps({"status": m.viewer_status(), "scale": w.devicePixelRatioF()}), flush=True)

    b = Bridge()
    b.line.connect(command)

    def read():
        for line in sys.stdin:
            b.line.emit(line)
        b.line.emit("close")

    threading.Thread(target=read, daemon=True).start()
    print(json.dumps({"window": m.window_id()}), flush=True)
    app.exec()


class Viewer:
    """One of the check's viewer processes."""

    def __init__(self, socket, role, size="640x360"):
        self.p = subprocess.Popen([sys.executable, os.path.abspath(__file__), "--child", role, "--size", size, *(["--socket", socket] if socket else [])],
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        self.id = json.loads(self.p.stdout.readline())["window"]

    def send(self, line):
        self.p.stdin.write(line + "\n")
        self.p.stdin.flush()

    def status(self):
        self.send("status")
        return json.loads(self.p.stdout.readline())

    def frames(self):
        return (self.status()["status"] or {}).get("frames", 0)

    def close(self):
        if self.p.poll() is None:
            self.send("close")
            try:
                self.p.wait(5)
            except subprocess.TimeoutExpired:
                self.p.kill()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--socket")
    ap.add_argument("--dir")
    ap.add_argument("--child")
    ap.add_argument("--size", default="640x360")
    a = ap.parse_args()
    if a.child:
        return child(a.socket, a.child, [int(x) for x in a.size.split("x")])
    if sys.platform != "darwin":
        print("mac viewers check: macOS's (elsewhere m7_picture has the monitors' windows)")
        return 0
    from m7_picture_check import Check, monitor, setup, wait_for, warm
    os.makedirs(a.dir, exist_ok=True)
    e = Engine(a.socket)
    c = Check()
    print("== a cut of two pieces of the camera file, and the clip")
    clip, seq = setup(e, c, os.path.join(a.dir, "viewers.ebproj"))
    viewers = []
    try:
        print("== two monitors, each in a viewer of a process of the client's")
        e.set_monitor("record")
        e.play_sequence(seq)
        e.set_monitor("source")
        e.play_clip(clip)
        rec, src = Viewer(a.socket, "record"), Viewer(a.socket, "source")
        viewers += [rec, src]
        warm(e)
        ok = wait_for(lambda: all(m.viewer.open and m.viewer.window for m in e.status().monitors))
        st = e.status()
        views = {m.monitor: m.viewer.window for m in st.monitors}
        c.expect(ok and views == {ROLE["record"]: rec.id, ROLE["source"]: src.id}, f"each monitor in its own viewer, named by its id: {views}")
        c.expect(all(m.viewer.shared for m in st.monitors), "both shared")
        c.expect(wait_for(lambda: rec.frames() > 0 and src.frames() > 0), f"each viewer has shown a picture ({rec.frames()}, {src.frames()} frames)")

        e.set_monitor("record")
        e.seek_frame(100)
        e.set_monitor("source")
        e.seek_frame(1500)
        time.sleep(0.5)
        r0, s0 = rec.frames(), src.frames()
        e.play()
        time.sleep(2)
        st = e.status()
        s, r = monitor(st, ROLE["source"]), monitor(st, ROLE["record"])
        r1, s1 = rec.frames(), src.frames()
        # (A monitor standing still is shown each refresh too: its viewer's count goes on.)
        c.expect(s.playing and s.frame > 1530 and not r.playing and r.frame == 100 and s1 - s0 > 90 and r1 - r0 > 90,
                 f"the source plays in its viewer ({s1 - s0} pictures shown in 2 s, at {s.frame}), the record stands on {r.frame}, shown still ({r1 - r0})")
        e.set_monitor("record")
        time.sleep(0.3)
        left = monitor(e.status(), ROLE["source"]).frame
        r0, s0 = rec.frames(), src.frames()
        e.play()
        time.sleep(2)
        e.pause()
        st = e.status()
        s, r = monitor(st, ROLE["source"]), monitor(st, ROLE["record"])
        r1, s1 = rec.frames(), src.frames()
        c.expect(r.frame > 130 and s.frame == left and r1 - r0 > 90 and s1 - s0 > 90,
                 f"the record plays in its viewer ({r1 - r0} pictures shown, at {r.frame}), the source keeps its place ({s.frame}), shown still ({s1 - s0})")

        print("== a viewer's view made smaller")
        scale = rec.status()["scale"]
        was = (e.status().viewer.width, e.status().viewer.height)
        rec.send("resize 480 270")
        want = (round(480 * scale), round(270 * scale))
        ok = wait_for(lambda: (e.status().viewer.width, e.status().viewer.height) == want)
        c.expect(ok and was == (round(640 * scale), round(360 * scale)), f"the engine follows: {was} to {e.status().viewer.width}x{e.status().viewer.height} pixels")
        c.expect(wait_for(lambda: (rec.status()["status"] or {}).get("size") == list(want)), f"and the viewer shows that size ({rec.status()['status']['size']})")

        print("== a viewer's process killed while its monitor plays")
        resets = e.status().render.device_resets
        e.set_monitor("source")
        e.play()
        time.sleep(1)
        os.kill(src.p.pid, signal.SIGKILL)
        src.p.wait()
        t0 = time.perf_counter()
        e.status()
        took = time.perf_counter() - t0
        c.expect(took < 0.05, f"the engine answers at once ({took * 1e3:.1f} ms)")
        gone = wait_for(lambda: not monitor(e.status(), ROLE["source"]).viewer.open)
        st = e.status()
        c.expect(gone and st.session_open, f"the source's viewer let go, its session open still: {monitor(st, ROLE['source']).viewer.window_lost!r}")
        c.expect(st.render.device_resets == resets, f"the device kept ({st.render.device_resets - resets} resets)")
        e.pause()
        e.set_monitor("record")
        r0 = rec.frames()
        e.seek_frame(10)
        e.play()
        time.sleep(1.5)
        e.pause()
        c.expect(rec.frames() - r0 > 60, f"the record monitor plays on in its viewer ({rec.frames() - r0} frames in 1.5 s)")

        print("== a new viewer for the source monitor")
        src = Viewer(a.socket, "source")
        viewers.append(src)
        e.set_monitor("source")
        e.seek_frame(1000)
        ok = wait_for(lambda: monitor(e.status(), ROLE["source"]).viewer.window == src.id and e.status().layers[0].shown_frame == 1000 and src.frames() > 0, secs=10)
        c.expect(ok, f"shows it again, picture and all ({src.frames()} frames)")

        print("== refused")
        try:
            e.show_in(0x7ffffff0, "source")
            c.expect(False, "a window given by id is refused")
        except EngineError as err:
            c.expect("viewer" in str(err), f"a window given by id is refused, saying what is in its place ({err})")
        try:
            e.viewer(True, 1280, 720)
            c.expect(False, "the engine's own window is refused")
        except EngineError as err:
            c.expect(True, f"the engine's own window is refused ({err})")

        print("== a viewer closed")
        src.close()
        c.expect(wait_for(lambda: not monitor(e.status(), ROLE["source"]).viewer.open), "the source monitor let go")
        rec.close()
        c.expect(wait_for(lambda: not monitor(e.status(), ROLE["record"]).viewer.open), "and the record monitor")
    finally:
        for v in viewers:
            if v.p.poll() is None:
                v.p.kill()
        e.set_monitor("record")
        e.close_project()
    if c.fails:
        for f in c.fails:
            print("FAIL:", f)
        print("mac viewers check: FAIL")
        return 1
    print("mac viewers check: PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
