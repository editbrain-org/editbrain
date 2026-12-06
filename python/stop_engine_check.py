"""Quit and stop the engine.

    .venv/bin/python python/stop_engine_check.py --dir /tmp/stop

- With an ingest waiting, the shell's Quit and stop the engine asks first: turned
  down, nothing stops. Answered "cancel", the shell quits and the engine's process is
  gone within two seconds; the project, opened by a new engine, has the change made
  just before, and the ingest that was waiting is not taken up again.
- StopEngine through the API says what it canceled, takes no more connections at once
  (its socket gone), and the engine exits.
- Stopped and started again at once on the same socket, twenty times in a row, each new
  engine answers: nothing the old one held (its socket, its pipe, on macOS the viewers'
  Mach service) keeps the next from starting.
"""

import argparse
import os
import shutil
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
from check_media import alive, fresh_library  # noqa: E402
from editbrain import runtime  # noqa: E402
from editbrain.client import Engine, test_media  # noqa: E402
from m7_shell_check import ROOT, Check, ours, restart_engine  # noqa: E402

RESTARTS = 20


def engine_pids():
    if os.name == "nt":
        # The check runner lets no engine but the checks' own run (windows_checks.py).
        found = subprocess.run(["tasklist", "/FI", "IMAGENAME eq editbrain-engine.exe", "/FO", "CSV", "/NH"], capture_output=True, text=True).stdout
        return [int(row.split('","')[1]) for row in found.splitlines() if row.startswith('"editbrain-engine.exe"')]
    found = subprocess.run(["pgrep", "-f", "^target/release/editbrain-engine|/editbrain-engine( |$)"], capture_output=True, text=True).stdout.split()
    return [int(p) for p in found if ours(p)]


def gone(pids, secs=2.0):
    """Whether every one of `pids` has exited within `secs`; how long it took is kept in
    gone.took."""
    t0 = time.time()
    while time.time() - t0 < secs:
        if not any(alive(p) for p in pids):
            gone.took = time.time() - t0
            return True
        time.sleep(0.05)
    gone.took = None
    return False


def start_now(dirpath, wait=10.0):
    """This worktree's engine started on the run's socket at once, with nothing waited for;
    the client it answers on, or None if it didn't within `wait`."""
    program = os.path.join(ROOT, "target", "release", "editbrain-engine" + (".exe" if os.name == "nt" else ""))
    apart = runtime.new_group() if os.name == "nt" else dict(start_new_session=True)
    subprocess.Popen([program], cwd=ROOT, stdout=open(os.path.join(dirpath, "engine.log"), "a", encoding="utf-8"),
                     stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, **apart)
    t0 = time.time()
    while time.time() - t0 < wait:
        try:
            e = Engine()
            e.status()
            return e
        except OSError:
            time.sleep(0.05)
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--socket")
    a = ap.parse_args()
    shutil.rmtree(a.dir, ignore_errors=True)
    os.makedirs(a.dir)
    c = Check()
    e = Engine(a.socket)
    path = os.path.join(a.dir, "stop.ebp")
    library = fresh_library(test_media("stop"))
    src = os.path.join(a.dir, "wait.mp4")
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=gray:size=320x180:rate=24:duration=2",
                    "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", src], check=True)
    try:
        e.close_project()
        e.open_project(path)
        bin_ = e.add_object("editbrain.bin", {"editbrain.name": "kept"})
        e.pause_ingest(True)
        job = e.ingest(library, [src])[0]["job"]

        from PySide6 import QtWidgets

        from editbrain_shell import layout as L
        from editbrain_shell.__main__ import dark
        from editbrain_shell.shell import Shell
        app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
        dark(app)
        e.set_preference("shell.layout", L.default())
        sh = Shell(e)
        t0 = time.perf_counter()
        while time.perf_counter() - t0 < 1.0:
            app.processEvents()
            time.sleep(0.005)
        pids = engine_pids()
        sh.answers = [None]
        quit_ = sh.quit(stop_engine=True)
        c.expect(not quit_ and not gone(pids, 0.5) and not sh.stopping_engine, "an ingest waiting: asked first; turned down, nothing stops")
        sh.answers = ["cancel"]
        quit_ = sh.quit(stop_engine=True)
        ok = gone(pids, 15) and gone.took < 2
        c.expect(quit_ and ok, f"answered, the shell quits and the engine is gone within two seconds ({gone.took and round(gone.took, 2)} s)")
        e = restart_engine(a.dir)
        e.close_project()
        e.open_project(path)
        c.expect(e.object(bin_)["props"].get("editbrain.name") == "kept", "the project has the change made just before")
        e.pause_ingest(False)
        time.sleep(1.0)
        again = [j for j in e.status().ingest if j.job == job and os.path.realpath(j.library) == os.path.realpath(library)]
        c.expect(not again or all(j.state == "cancelled" for j in again), f"the ingest that was waiting is not taken up again ({[j.state for j in again]})")

        pids = engine_pids()
        said = e.stop_engine()
        sock = os.environ.get("EDITBRAIN_SOCKET", "")
        c.expect(not sock or not os.path.exists(sock), "and takes no more connections at once: its socket is gone (a client never waits on an engine going)")
        c.expect(said == {"ingest": 0, "renders": 0} and gone(pids), f"StopEngine says what it canceled, and the engine exits ({said})")

        # Stopped and started again at once, over and over: each start answers.
        answered, slowest = 0, 0.0
        e = start_now(a.dir)
        for _ in range(RESTARTS):
            if e is None:
                break
            e.stop_engine()
            t0 = time.time()
            e = start_now(a.dir)
            if e is not None:
                answered += 1
                slowest = max(slowest, time.time() - t0)
        c.expect(answered == RESTARTS, f"stopped and started again at once {RESTARTS} times on the same socket: each start answers ({answered} did, the slowest in {slowest:.2f} s)")
    finally:
        e = restart_engine(a.dir)
        e.pause_ingest(False)
        try:
            e.close_project()
        except Exception:  # noqa: BLE001
            pass
        shutil.rmtree(library, ignore_errors=True)
        # its folder is kept: the engine left running logs into it
    for f in c.failures:
        print(f"FAIL: {f}")
    print(f"Stop engine check: {'FAIL' if c.failures else 'PASS'}")
    sys.exit(1 if c.failures else 0)


if __name__ == "__main__":
    main()
