"""Errors the shell did not expect: shown in the window and logged.

    .venv/bin/python python/shell_errors_check.py --dir /tmp/shellerrors

- An error raised in a callback (a timer's, as a double-click's would be) shows the main
  window's notice, saying what it was and where (the function and file), and that it is
  written to shell.log; the log has it with its traceback.
- The same error again: the notice says 2 times. Dismiss hides it.
- An error in another thread is shown too (brought to the shell's own).
- What the shell says is in the log, a line each.
- Help > Open the shell log is on the menu.
"""

import argparse
import os
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
from editbrain.client import Engine  # noqa: E402
from m7_shell_check import LAYOUT, Check  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--socket")
    a = ap.parse_args()
    os.makedirs(a.dir, exist_ok=True)
    from PySide6 import QtCore, QtWidgets

    from editbrain_shell import errors
    from editbrain_shell import layout as L
    from editbrain_shell.__main__ import dark
    from editbrain_shell.shell import Shell
    c = Check()
    e = Engine(a.socket)
    saved = e.preferences(LAYOUT)
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    dark(app)
    hooks = (sys.excepthook, threading.excepthook)
    sh = None

    def settle(secs=0.3):
        t0 = time.perf_counter()
        while time.perf_counter() - t0 < secs:
            app.processEvents()
            time.sleep(0.005)

    def logged():
        try:
            return open(errors.path(), encoding="utf-8").read()
        except OSError:
            return ""

    try:
        e.set_preference(LAYOUT, L.default())
        sh = Shell(e)
        errors.install(sh)
        settle(1.0)
        before = len(logged())

        print("== an error in a callback")

        def broken_double_click():
            raise RuntimeError("the bin had nowhere to go")
        QtCore.QTimer.singleShot(0, broken_double_click)
        settle(0.5)
        n = getattr(sh.windows[0], "notice", None)
        said = n.text.text() if n is not None else ""
        c.expect(n is not None and n.isVisible() and "RuntimeError: the bin had nowhere to go" in said and "broken_double_click" in said and "shell_errors_check.py" in said,
                 f"the window's notice says what it was and where ({said!r})")
        c.expect("shell.log" in said, "and that it is written to shell.log")
        new = logged()[before:]
        c.expect("error: Traceback" in new and "RuntimeError: the bin had nowhere to go" in new and "broken_double_click" in new,
                 f"the log has it with its traceback ({len(new)} characters new)")

        print("== again, then dismissed")
        QtCore.QTimer.singleShot(0, broken_double_click)
        settle(0.5)
        c.expect("2 times" in n.text.text(), f"the same error again counts up ({n.text.text().splitlines()[-2:]})")
        n.dismiss_button.click()
        settle(0.2)
        c.expect(not n.isVisible(), "Dismiss hides it")

        print("== an error in another thread")

        def in_thread():
            raise ValueError("a worker failed")
        t = threading.Thread(target=in_thread)
        t.start()
        t.join()
        settle(0.5)
        c.expect(n.isVisible() and "ValueError: a worker failed" in n.text.text(), f"shown in the window too ({n.text.text().splitlines()[0]!r})")
        n.dismiss_button.click()

        print("== what the shell says")
        sh.say("shell errors check: a line said")
        settle(0.1)
        c.expect("shell errors check: a line said" in logged(), "is in the log")

        print("== the Help menu")
        names = [name for _q, name in sh.menu_items]
        c.expect("help.shell_log" in names, "Help > Open the shell log is there")
    finally:
        sys.excepthook, threading.excepthook = hooks
        if sh is not None:
            try:
                sh.quit()
            except Exception:  # noqa: BLE001
                pass
        if saved.get(LAYOUT) is not None:
            e.set_preference(LAYOUT, saved[LAYOUT])
    print(f"Shell errors check: {'PASS' if not c.failures else 'FAIL'}")
    sys.exit(1 if c.failures else 0)


if __name__ == "__main__":
    main()
