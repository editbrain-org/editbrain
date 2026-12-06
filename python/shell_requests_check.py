"""Shell actions asked for from another program, through the engine.

    .venv/bin/python python/shell_requests_check.py --dir /tmp/requests

Offscreen, on the checks engine; the asking done from a thread with its own engine
connection, as the AI connector does from its own process:
- An action runs and its answer comes back (Auto picked: "auto"; the engine plays Auto).
- shell.selection: what's chosen in each panel, as engine ids (nothing yet here).
- shell.screenshot saves a PNG where asked and gives its path.
- An action that isn't there, and one that refuses (shell.restart in a shell that can't
  start itself again), come back as errors with the shell's reason.
- Nothing is left behind: no shell.request.* or shell.reply.* preferences.
"""

import argparse
import os
import shutil
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
from editbrain.client import Engine  # noqa: E402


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
    ap.add_argument("--socket")
    a = ap.parse_args()
    d = os.path.abspath(a.dir)
    shutil.rmtree(d, ignore_errors=True)
    os.makedirs(d)
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    c = Check()
    from PySide6 import QtWidgets

    from editbrain_shell import layout as L
    from editbrain_shell import proxies as PX
    from editbrain_shell import requests as R
    from editbrain_shell.__main__ import dark
    from editbrain_shell.shell import Shell

    e = Engine(a.socket)
    was = PX.mode_of(e.status())
    sh = None
    try:
        app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
        dark(app)

        def settle(secs=0.3):
            t0 = time.perf_counter()
            while time.perf_counter() - t0 < secs:
                app.processEvents()
                time.sleep(0.005)

        e.set_preference("shell.layout", L.default())
        e.set_proxy(mode="originals", save_as_default=True)
        sh = Shell(e)
        sh.windows[0].show()
        settle(1.5)

        def asked(name, **args):
            """Ask from another connection in a thread, the shell running meanwhile:
            (result, error, ms)."""
            out = {}

            def go():
                other = Engine(a.socket)
                t0 = time.perf_counter()
                try:
                    out["result"] = R.ask(other, name, timeout=5, **args)
                except Exception as ex:  # noqa: BLE001
                    out["error"] = ex
                out["ms"] = (time.perf_counter() - t0) * 1e3
            th = threading.Thread(target=go)
            th.start()
            while th.is_alive():
                settle(0.01)
            return out.get("result"), out.get("error"), out.get("ms", 0)

        print("== asking")
        r, err, ms = asked("playback.proxies_auto")
        c.expect(err is None and r == "auto" and PX.mode_of(e.status()) == "auto", f"Auto asked for: {r!r}, the engine plays {PX.mode_of(e.status())} ({ms:.0f} ms; {err})")
        r, err, _ = asked("shell.selection")
        c.expect(err is None and isinstance(r, dict) and set(r) >= {"focused", "timeline", "bins", "tree"},
                 f"what's chosen: {r if err is None else err}")
        path = os.path.join(d, "shot.png")
        r, err, _ = asked("shell.screenshot", path=path)
        c.expect(err is None and r == path and os.path.getsize(path) > 1000, f"a screenshot saved where asked ({r}; {err})")

        print("== refusals")
        r, err, _ = asked("no.such_action")
        c.expect(isinstance(err, RuntimeError) and "no action" in str(err), f"an action that isn't there: {err}")
        r, err, _ = asked("shell.restart")
        c.expect(isinstance(err, RuntimeError) and "can't start itself again" in str(err), f"one that refuses gives its reason: {err}")

        print("== tidy")
        settle(0.3)
        left = {k: v for k, v in e.preferences("shell.").items() if k.startswith((R.REQUEST, R.REPLY))}
        c.expect(not left, f"no requests or replies left behind ({sorted(left)})")
    finally:
        e.set_proxy(mode=was, save_as_default=True)
        if sh is not None:
            sh.quit()
    print("Shell requests check:", "PASS" if not c.failures else f"FAIL ({len(c.failures)})")
    sys.exit(1 if c.failures else 0)


if __name__ == "__main__":
    main()
