"""The shell's watchdog writes it down when the shell is busy for long or stuck.

    .venv/bin/python python/shell_watchdog_check.py --dir /tmp/wd

Offscreen, no engine, with its times made short:
- Idle, nothing is written.
- A redraw-like loop keeping the main thread busy: a "busy" line in shell.log, and
  shell-profile.txt naming the loop's function.
- The event loop held 800 ms: a "didn't answer" line saying so.
- Waits written down (waits.py): an engine request the shell's own thread waits on for
  WAIT_MS or more is a "wait" line in waits.log naming it; a quick one, or one from
  another thread, is not. Held 800 ms on a request: a "stall" line naming the request it
  was waiting on, and the "didn't answer" line names it too.
- The ranking puts the kind that took longest in all first, the stalls before the
  requests, those long enough for the busy notice counted.
"""

import argparse
import os
import shutil
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]


class Check:
    def __init__(self):
        self.failures = []

    def expect(self, ok, what):
        print(f"  {'ok' if ok else 'FAIL'}: {what}")
        if not ok:
            self.failures.append(what)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    a = ap.parse_args()
    d = os.path.abspath(a.dir)
    shutil.rmtree(d, ignore_errors=True)
    os.makedirs(d)
    os.environ["EDITBRAIN_CONFIG"] = d
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6 import QtCore, QtWidgets
    from editbrain_shell import watchdog as W
    app = QtWidgets.QApplication([])
    c = Check()
    W.BUSY_SECS, W.PROFILE_SECS, W.QUIET_SECS = 2, 1, 60
    dog = W.Watchdog(every_ms=250)  # noqa: F841
    log = os.path.join(d, "shell.log")

    def spin(secs):
        t0 = time.perf_counter()
        while time.perf_counter() - t0 < secs:
            app.processEvents()
            time.sleep(0.005)

    def text():
        return open(log, encoding="utf-8").read() if os.path.exists(log) else ""

    print("== idle")
    spin(3)
    c.expect("shell:" not in text(), "idle, nothing written")

    print("== busy")

    looping = [True]

    def redraw_that_asks_again():
        if not looping[0]:
            return
        t0 = time.perf_counter()
        while time.perf_counter() - t0 < 0.02:
            pass
        QtCore.QTimer.singleShot(0, redraw_that_asks_again)
    redraw_that_asks_again()
    spin(4)
    c.expect("shell: busy" in text(), f"busy, a line in the log ({text().strip()[-120:]!r})")
    prof = W.profile_path()
    c.expect(os.path.exists(prof) and "redraw_that_asks_again" in open(prof, encoding="utf-8").read(), "and the profile names what took the time")
    looping[0] = False
    spin(1)

    print("== stuck")
    QtCore.QTimer.singleShot(0, lambda: time.sleep(0.8))
    spin(1.5)
    c.expect("didn't answer for" in text(), "held 800 ms, a line saying so")
    print("== waits")
    from editbrain.client import Engine, ctl, wire
    from editbrain_shell import waits as WT

    class Slow(Engine):
        """An engine whose answers take `secs`: no socket."""
        def __init__(self):
            self.next_id, self.secs = 1, 0.0

        def _exchange(self, msg):
            time.sleep(self.secs)
            out = wire.ServerMessage()
            out.query_reply.status.CopyFrom(ctl.Status())
            return out

    e = Slow()
    WT.watch(e)
    wlog = WT.path()

    def waits(kind="wait"):
        lines = open(wlog, encoding="utf-8").read().splitlines() if os.path.exists(wlog) else []
        return [ln for ln in lines if f"\t{kind}\t" in ln]
    e.secs = 0.01
    e.status()
    c.expect(waits() == [], f"a quick request: nothing written ({waits()})")
    e.secs = 0.15
    import threading
    th = threading.Thread(target=e.status)
    th.start()
    th.join()
    c.expect(waits() == [], f"a slow one from another thread: not the shell's wait, nothing written ({waits()})")
    e.status()
    got = waits()
    parts = got[-1].split("\t") if got else []
    c.expect(len(got) == 1 and parts[1] == "wait" and int(parts[2]) >= 150 and parts[3] == "query status",
             f"a slow one on the shell's thread: a wait line naming it ({got})")
    W.STUCK_MS = 300
    e.secs = 0.8
    QtCore.QTimer.singleShot(0, e.status)
    spin(1.5)
    stall = [ln.split("\t") for ln in waits("stall")][-1:]
    c.expect(len(stall) == 1 and int(stall[0][2]) >= 700 and stall[0][3] == "query status",
             f"held 800 ms on a request: a stall line naming it ({stall})")
    c.expect("waiting on the engine's query status" in text(), "and the didn't-answer line names it")
    rows = WT.read([f"t\tstall\t1500\tquery a\tx.py:1 f", "t\twait\t200\tquery b\ty.py:2 g", "t\twait\t150\tquery b\ty.py:2 g",
                    "t\twait\t300\tquery c\tz.py:3 h", "not a line"])
    ranked = WT.ranked(rows, 1000).splitlines()
    order = [ln.split("  /  ")[0].split()[-1] for ln in ranked if "  /  " in ln and "waiting on" not in ln]
    c.expect(order == ["a", "b", "c"], f"ranked: the stalls first, then the requests by their time in all ({order})")
    c.expect(any(ln.split()[4] == "1" for ln in ranked if "query a" in ln), "a stall long enough for the busy notice counted as one")
    shutil.rmtree(d, ignore_errors=True)
    print(f"Shell watchdog check: {'PASS' if not c.failures else 'FAIL'}")
    sys.exit(1 if c.failures else 0)


if __name__ == "__main__":
    main()
