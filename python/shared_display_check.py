"""Shared display: the monitors shown through shared images, the engine making no
swapchain (docs/shared-display.md).

    .venv/bin/python python/shared_display_check.py --dir /tmp/shared_display

- The shell's viewers (editbrain.qt.Monitor, EDITBRAIN_DISPLAY=shared): record and
  source shown in a Qt window; the engine says it shows them through viewers, into
  those windows, at their size.
- What a window shows is the engine's picture, the right way up: its pixels read back
  from X match the canvas read from the engine, and not the canvas upside down.
- Playing, each frame is drawn at the screen's refresh, none missed.
- A window resized is followed (the engine's images made again at its size); both
  monitors hidden and shown 30 times are each shown again.
- A window given the old way (SetViewer {window}) is shown through a viewer of the
  engine's own, and a client killed while both monitors play into its windows, 30
  times, leaves the engine answering and its GPU device kept.
- The engine's own window: opened, full screen and back, closed.
- Each frame handed over as the Vulkan standard asks, where the GPU and GL can: the
  image released and a semaphore signaled, which the viewer waits on (the shell's
  viewers, a window given the old way, the engine's own window).
- The GPU device never lost throughout (render.device_resets).
"""

import argparse
import os
import random
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
if os.name != "nt":  # X11's windows, which the viewers draw into (Windows has its own)
    os.environ["QT_QPA_PLATFORM"] = "xcb"
os.environ["EDITBRAIN_DISPLAY"] = "shared"
import numpy as np  # noqa: E402
from editbrain.client import Engine  # noqa: E402
from m7_api_check import capture  # noqa: E402
from m7_shell_check import Check, cut  # noqa: E402

SIZE = (640, 360)  # each monitor window, the canvas's 16:9 so nothing is letterboxed
GRID = (32, 18)

KILLED_CLIENT = r'''
import os, sys, time
if os.name != "nt":
    os.environ["QT_QPA_PLATFORM"] = "xcb"
sys.path[:0] = [sys.argv[1]]
from PySide6 import QtWidgets
from editbrain.client import Engine
from editbrain import qt
app = QtWidgets.QApplication([])
e = Engine()
top = QtWidgets.QWidget(); top.resize(900, 400); lay = QtWidgets.QHBoxLayout(top)
a, b = qt.Monitor(), qt.Monitor(); lay.addWidget(a); lay.addWidget(b)
top.show(); app.processEvents(); time.sleep(0.2); app.processEvents()
e.show_in(a.window_id(), "record"); e.show_in(b.window_id(), "source")
print("up", flush=True)
while True:
    app.processEvents(); time.sleep(0.01)
'''


def grid_of(rgba, w, h):
    """Luminance means on GRID from RGBA floats (the canvas), rows from the top."""
    a = np.asarray(rgba, dtype=np.float32).reshape(h, w, 4)
    y = 0.2126 * a[..., 0] + 0.7152 * a[..., 1] + 0.0722 * a[..., 2]
    gw, gh = GRID
    return np.array([y[gy * h // gh:(gy + 1) * h // gh, gx * w // gw:(gx + 1) * w // gw].mean() for gy in range(gh) for gx in range(gw)])


def corr(a, b):
    a, b = np.asarray(a, dtype=np.float64), np.asarray(b, dtype=np.float64)
    a, b = a - a.mean(), b - b.mean()
    d = np.sqrt((a * a).sum() * (b * b).sum())
    return float((a * b).sum() / d) if d > 0 else 0.0


def flipped(g):
    gw, gh = GRID
    return np.asarray(g).reshape(gh, gw)[::-1].ravel()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    a = ap.parse_args()
    os.makedirs(a.dir, exist_ok=True)
    from PySide6 import QtCore, QtWidgets
    from editbrain import qt
    c = Check()
    e = Engine()
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])

    def settle(secs):
        t0 = time.time()
        while time.time() - t0 < secs:
            app.processEvents()
            app.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete.value)
            time.sleep(0.005)

    def wait(cond, secs=5.0):
        t0 = time.time()
        while time.time() - t0 < secs:
            if cond():
                return True
            settle(0.05)
        return cond()

    seq, _clip = cut(e, a.dir)
    for m in ("source", "record"):
        e.set_monitor(m)
        e.play_sequence(seq)
        e.seek_frame(300)
    resets0 = e.status().render.device_resets

    print("== the shell's viewers")
    top = QtWidgets.QWidget()
    lay = QtWidgets.QHBoxLayout(top)
    src, rec = qt.Monitor(), qt.Monitor()
    for m in (src, rec):
        m.setFixedSize(*SIZE)
        lay.addWidget(m)
    top.show()
    settle(0.5)
    src.attach(e, "source")
    rec.attach(e, "record")
    up = wait(lambda: all((m.viewer_status() or {}).get("frames", 0) > 3 for m in (src, rec)))
    c.expect(up, f"both viewers drawing ({src.viewer_status()}, {rec.viewer_status()})")
    v = e.status().viewer
    c.expect(v.shared and v.window == rec.window_id() and (v.width, v.height) == SIZE,
             f"the engine shows record through the viewer of its window at its size (shared {v.shared}, window {v.window:#x}, {v.width}x{v.height})")
    vs = rec.viewer_status() or {}
    c.expect(vs.get("sync") and vs.get("synced") and v.shared_sync,
             f"each frame handed over with a semaphore the viewer waits on (its GL can: {vs.get('sync')}, its pool came with them: {vs.get('synced')}, the engine says so: {v.shared_sync})")

    print("== the picture, the right way up")
    e.set_monitor("record")
    st = e.status()
    w, h = st.width, st.height
    # The picture's bottom third cropped away (black there), so upside down can't pass
    # for the right way up; put back after.
    item = next(i["id"] for t in e.timeline(seq)["tracks"] if t["kind"] == "Video" for i in t["items"])
    e.set_compositing(item, {"crop": [0, 0, 0, 0.33]}, label="check: crop")
    frame = 300
    e.seek_frame(frame)
    settle(0.6)
    canvas = grid_of(e.read_pixels(0, 0, w, h, originals=True), w, h)
    settle(0.4)
    shot, shot_size = capture(rec.window_id())
    same, upside = corr(shot, canvas), corr(shot, flipped(canvas))
    print(f"  frame {frame}, window {shot_size[0]}x{shot_size[1]}: like the canvas {same:.3f}, like it upside down {upside:.3f}")
    c.expect(tuple(shot_size) == SIZE, f"the window read back is the monitor's size ({shot_size})")
    c.expect(same > 0.9 and same > upside + 0.1, f"the window shows the engine's picture the right way up ({same:.3f} against {upside:.3f} upside down)")
    e.set_compositing(item, {}, replace=True, label="check: crop off")

    print("== playing")
    e.reset_stats()
    f0 = rec.viewer_status()["frames"]
    t0 = time.time()
    e.play()
    settle(3.0)
    drawn = (rec.viewer_status()["frames"] - f0) / (time.time() - t0)
    st = e.status()
    e.pause()
    hz = st.viewer.display_hz
    c.expect(drawn > 0.9 * hz, f"drawn at the screen's refresh ({drawn:.1f} a second at {hz:.1f} Hz)")
    c.expect(st.render.missed_vsyncs == 0 and st.render.viewer_stalls == 0,
             f"no refresh missed, nothing stalled ({st.render.missed_vsyncs} missed, {st.render.viewer_stalls} stalls)")

    print("== resized")
    for i, size in enumerate([(480, 270), (800, 450), (560, 400), (640, 360)]):
        rec.setFixedSize(*size)
        followed = wait(lambda: (e.status().viewer.width, e.status().viewer.height) == size and rec.viewer_status()["size"] == list(size))
        c.expect(followed, f"resized to {size[0]}x{size[1]}: the engine's images follow ({e.status().viewer.width}x{e.status().viewer.height}, viewer {rec.viewer_status()['size']})")

    print("== hidden and shown 30 times")
    for i in range(30):
        src.hide()
        rec.hide()
        settle(0.03)
        src.show()
        rec.show()
        src.attach(e, "source")
        rec.attach(e, "record")
        settle(0.05)
    back = wait(lambda: all((m.viewer_status() or {}).get("state") == "showing" for m in (src, rec)))
    c.expect(back, f"both shown again ({src.viewer_status()}, {rec.viewer_status()})")
    src.detach()
    rec.detach()
    top.close()
    settle(0.3)

    print("== windows given the old way, the client killed while playing")
    for m in ("source", "record"):
        e.set_monitor(m)
        e.play()
    env = dict(os.environ, EDITBRAIN_DISPLAY="window")  # the killed client gives its windows the old way
    worst = 0.0
    shown_old_way = 0
    for i in range(30):
        p = subprocess.Popen([sys.executable, "-c", KILLED_CLIENT, os.path.join(HERE, "editbrain_api")], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=env)
        p.stdout.readline()
        time.sleep(random.uniform(0.2, 0.8))
        v = e.status().viewer
        shown_old_way += v.shared and v.shared_sync
        p.kill()  # SIGKILL; TerminateProcess on Windows
        p.wait()
        t0 = time.time()
        e.status()
        worst = max(worst, time.time() - t0)
    for m in ("source", "record"):
        e.set_monitor(m)
        e.pause()
    c.expect(shown_old_way >= 25, f"a window given the old way is shown through a viewer of the engine's, its frames handed over with semaphores ({shown_old_way} of 30 seen so)")
    c.expect(worst < 0.5, f"30 clients killed while both monitors played into their windows: the engine answered each time (slowest {worst * 1000:.0f} ms)")

    print("== the engine's own window")
    e.set_monitor("record")
    e.viewer(width=SIZE[0], height=SIZE[1])
    # One status a look: the last killed client's window may still be going, and its
    # "open, shared" beside a later "no client window" would read as the engine's own.
    seen = []

    def own_open():
        seen[:] = [e.status().viewer]
        return seen[0].open and seen[0].shared and seen[0].window == 0
    opened = wait(own_open)
    v = seen[0]
    c.expect(opened and v.shared_sync, f"opened, shown through a viewer of the engine's own, its frames handed over with semaphores ({v.open}, shared {v.shared}, window {v.window:#x}, semaphores {v.shared_sync}, lost {v.window_lost!r}; the engine's log says why its own window closes)")
    e.viewer(full_screen=True)
    full = wait(lambda: e.status().viewer.full_screen and e.status().viewer.width > SIZE[0])
    e.viewer(full_screen=False)
    back = wait(lambda: not e.status().viewer.full_screen and e.status().viewer.width < 2000)
    c.expect(full and back, f"full screen and back ({e.status().viewer.width}x{e.status().viewer.height})")
    e.viewer(open=False)
    closed = wait(lambda: not e.status().viewer.open)
    c.expect(closed, "closed")

    resets = e.status().render.device_resets - resets0
    c.expect(resets == 0, f"the GPU device kept throughout ({resets} lost)")
    for f in c.failures:
        print(f"FAIL: {f}")
    print(f"Shared display check: {'FAIL' if c.failures else 'PASS'}")
    return 1 if c.failures else 0


if __name__ == "__main__":
    sys.exit(main())
