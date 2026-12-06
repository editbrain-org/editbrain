"""Whole-project work answers from the bins' index rows, reading no bin, while the picture moves.

    .venv/bin/python python/bin_reading_check.py --dir /tmp/bin-reading

A bin is read only when it is opened. The shell check's cut,
in a project given 40 bins of 300 clips more, closed and opened again so no bin is read:
- Playing, every clip asked for by kind (on a second connection): every clip, 12,001,
  in under a second, from the index rows; no bin read; status says nothing of reading;
  other requests answer in under 50 ms meanwhile; nothing late on the monitor.
- No dial at the foot of the tool strip: there is nothing to wait for.
- Stopped and asked again: at once, still no bin read.
Bins whose rows are out of date are read in the background, as before; the engine's
tests cover that (older rows read once).
"""

import argparse
import os
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
from editbrain.client import Engine  # noqa: E402
from m7_picture_check import awake  # noqa: E402
from m7_shell_check import Check, cut  # noqa: E402

BINS, PER = 40, 300
TRACKS = [{"name": "V1", "media": "0123456789abcdef0123456789abcdef#1", "channel": 0, "offset": 0}]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--socket")
    a = ap.parse_args()
    os.makedirs(a.dir, exist_ok=True)
    c = Check()
    e = Engine(a.socket)
    seq, _cam = cut(e, a.dir)
    for b in range(BINS):
        e.begin(f"bin {b}")
        ids = [e.add_object("editbrain.clip", {"editbrain.name": f"bin {b} clip {i}", "editbrain.tracks": TRACKS}) for i in range(PER)]
        e.add_object("editbrain.bin", {"editbrain.name": f"Bin {b}", "editbrain.contents": ids})
        e.commit()
    path = os.path.join(a.dir, "shell.ebp")
    e.close_project()
    e.open_project(path)  # indexed by now
    e.close_project()
    e.open_project(path)
    c.expect(e.project()["read"]["bins"] == 0, "opened with no bin read")

    from PySide6 import QtWidgets
    from editbrain_shell import layout as L
    from editbrain_shell.__main__ import dark
    from editbrain_shell.shell import Shell
    from m7_shell_check import LAYOUT
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    dark(app)

    def settle(secs):
        t0 = time.perf_counter()
        while time.perf_counter() - t0 < secs:
            app.processEvents()
            time.sleep(0.005)

    e.set_preference(LAYOUT, L.default())
    sh = Shell(e)
    settle(1.5)

    print("== asked while playing")
    e.set_monitor("record")
    e.play_sequence(seq)
    e.seek_frame(0)
    time.sleep(0.5)
    e.reset_stats()
    e.play()
    time.sleep(0.5)
    got = {}

    def every_clip():
        t0 = time.perf_counter()
        got["n"] = len(Engine(a.socket).objects(kinds=["editbrain.clip"]))
        got["ms"] = (time.perf_counter() - t0) * 1e3

    th = threading.Thread(target=every_clip)
    th.start()
    t0 = time.perf_counter()
    while th.is_alive() and time.perf_counter() - t0 < 10:
        settle(0.02)
    th.join(1)
    st = e.status()
    c.expect(got.get("n") == BINS * PER + 1 and got.get("ms", 1e9) < 1000,
             f"every clip while playing, from the index rows ({got.get('n')}, in {got.get('ms', 0):.0f} ms)")
    c.expect(e.project()["read"]["bins"] == 0, f"no bin read for it ({e.project()['read']})")
    c.expect(not st.HasField("bin_reading"), "status says nothing of reading")
    slow = 0.0
    for _ in range(20):
        t0 = time.perf_counter()
        e.project()
        e.status()
        slow = max(slow, (time.perf_counter() - t0) * 1e3)
        time.sleep(0.05)
    c.expect(slow < 50, f"other requests answer meanwhile (slowest {slow:.0f} ms)")
    settle(0.3)
    from editbrain_shell import progress as P
    dl = P.shown(sh)
    c.expect(dl is None or not dl.isVisible(), "no dial at the foot of the tool strip: nothing to wait for")
    st = e.status()
    line = f"nothing late on the monitor ({st.pacer.late_ticks} late of {st.pacer.ticks})"
    if awake():
        c.expect(st.pacer.ticks > 0 and st.pacer.late_ticks == 0, line)
    else:
        print(f"  not judged with the screen off: {line}")
    e.pause()

    print("== again")
    t0 = time.perf_counter()
    n = len(e.objects(kinds=["editbrain.clip"]))
    ms = (time.perf_counter() - t0) * 1e3
    c.expect(n == BINS * PER + 1 and ms < 500, f"stopped, asked again: at once ({n} in {ms:.0f} ms)")
    c.expect(e.project()["read"]["bins"] == 0, f"still no bin read ({e.project()['read']})")
    sh.close()
    e.close_project()
    print(f"Bin reading check: {'PASS' if not c.failures else 'FAIL'}")
    sys.exit(1 if c.failures else 0)


if __name__ == "__main__":
    main()
