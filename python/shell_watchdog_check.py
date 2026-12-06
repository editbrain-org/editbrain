"""The shell's watchdog writes it down when the shell is busy for long or stuck.

    .venv/bin/python python/shell_watchdog_check.py --dir /tmp/wd

Offscreen, no engine, with its times made short:
- Idle, nothing is written.
- A redraw-like loop keeping the main thread busy: a "busy" line in shell.log, and
  shell-profile.txt naming the loop's function.
- The event loop held 800 ms: a "didn't answer" line saying so.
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
    shutil.rmtree(d, ignore_errors=True)
    print(f"Shell watchdog check: {'PASS' if not c.failures else 'FAIL'}")
    sys.exit(1 if c.failures else 0)


if __name__ == "__main__":
    main()
