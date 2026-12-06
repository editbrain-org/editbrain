"""Pictures of the shell as it is, for the UI redesign (docs/design-guide.md): the default
window with a cut in it, and the panels one by one, on the checks' engine.

    scripts/ui_shots.py OUT_DIR [--panels bins,inspector,...]

Starts the checks' engine if it isn't running (as scripts/all_checks.sh does), makes the
m7 shell check's cut, opens the default layout, and saves window.png and <panel>.png
(each panel opened on its own page). Takes the screen while it runs (workspace 9 on
Omarchy, like the checks).
"""

import argparse
import os
import subprocess
import sys
import time

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.path.join(REPO, "python"), os.path.join(REPO, "python", "editbrain_api")]
SOCK = f"/run/user/{os.getuid()}/editbrain-checks/engine.sock"
CONFIG = os.path.expanduser("~/.local/share/editbrain-checks")
PANELS = ["bins", "projects", "inspector", "colour", "mixer", "scopes", "output", "markers", "transcript", "editlist", "titler", "dialogue",
          "interchange", "sync", "pages", "assistant", "generate", "help", "keyboard", "buttons", "settings"]


def engine_up():
    os.environ["EDITBRAIN_SOCKET"] = SOCK
    os.environ["EDITBRAIN_CONFIG"] = CONFIG
    if os.path.exists(SOCK):
        try:
            from editbrain.client import Engine
            Engine(SOCK).status()
            return
        except Exception:  # noqa: BLE001
            pass
    os.makedirs(os.path.dirname(SOCK), exist_ok=True)
    log = open(os.path.join(CONFIG, "engine.log"), "a")
    subprocess.Popen([os.path.join(REPO, "target", "release", "editbrain-engine")], stdout=log, stderr=log, stdin=subprocess.DEVNULL,
                     start_new_session=True, cwd=REPO)
    t0 = time.time()
    while time.time() - t0 < 30:
        try:
            from editbrain.client import Engine
            Engine(SOCK).status()
            return
        except Exception:  # noqa: BLE001
            time.sleep(0.3)
    raise SystemExit("the checks' engine didn't start")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("out")
    ap.add_argument("--panels", default=",".join(PANELS))
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    os.environ["QT_QPA_PLATFORM"] = "xcb"  # the engine draws the monitors into X11 windows
    engine_up()
    from PySide6 import QtWidgets
    from editbrain.client import Engine
    from editbrain_shell import actions as A
    from editbrain_shell import layout as L
    from editbrain_shell.__main__ import dark
    from editbrain_shell.shell import Shell
    sys.path.insert(0, os.path.join(REPO, "python"))
    from m7_shell_check import LAYOUT, cut

    e = Engine(SOCK)
    os.makedirs(os.path.join(a.out, "project"), exist_ok=True)
    seq, _clip = cut(e, os.path.join(a.out, "project"))
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    dark(app)

    def settle(secs):
        t0 = time.perf_counter()
        while time.perf_counter() - t0 < secs:
            app.processEvents()
            time.sleep(0.01)

    e.set_preference(LAYOUT, L.default())
    e.set_monitor("record")
    e.play_sequence(seq)
    e.pause()
    e.seek_frame(600)
    sh = Shell(e)
    settle(2.5)
    win = sh.windows[0]
    win.resize(1920, 1080)
    settle(1.0)
    win.grab().save(os.path.join(a.out, "window.png"))
    print("window.png", flush=True)
    for kind in [k for k in a.panels.split(",") if k]:
        p = next((p for p in A.PANELS if p[2] == kind), None)
        try:
            if p is not None:
                A.reveal(sh, p[1], p[2], p[3], p[4], p[5])
            else:
                sh.open_panel({"id": kind, "kind": kind, "title": kind.title()})
            settle(1.2)
            h = sh.widgets.get(p[1] if p else kind) or next((h for h in sh.widgets.values() if h.panel["kind"] == kind), None)
            w = h if isinstance(h, QtWidgets.QWidget) else getattr(h, "widget", None) or getattr(getattr(h, "instance", None), "root", None)
            if w is not None:
                w.grab().save(os.path.join(a.out, f"{kind}.png"))
                print(f"{kind}.png", flush=True)
        except Exception as ex:  # noqa: BLE001
            print(f"{kind}: {ex}", flush=True)
    sh.close()


if __name__ == "__main__":
    main()
