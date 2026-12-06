"""Closing a project lets go of its files: driven only through the engine's socket.

    target/release/editbrain-engine &
    .venv/bin/python python/close_releases_check.py --dir /tmp/closereleases

A camera file used where it lies, in a media location of its own with the library beside
it: ingested in place, cut into a sequence picture and sound, its pictures exported and
its waveform read, so the engine has opened its file, its sidecar, its peaks and its
library's catalog. Then:

- Closed (CloseProject): the engine holds no file in that folder, and the folder can be
  renamed and renamed back (Windows refuses while a file in it is open).
- Opened again and another project opened over it, with no close between: the same.
- Its proxies made (the library's own work, which goes on after a close), the proxy
  maker idle again, the project closed: the same, the maker holding none of the
  library's catalog while it has nothing to make.

What the engine holds open is read from the system: /proc/<pid>/fd on Linux, lsof on
macOS, the Restart Manager on Windows (check_media.holding).
"""

import argparse
import os
import shutil
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
from check_media import checks_engine_pid, holding  # noqa: E402
from editbrain.client import Engine, test_media  # noqa: E402

ROOT = test_media("closereleases")  # on the test media's drive: its files are linked there, not copied
HOME = "closereleases-home"
FRAME = 705_600_000 * 1001 // 24000
IN, LEN = 240, 48


class Check:
    def __init__(self):
        self.fails = []

    def expect(self, ok, what):
        print(f"  {'ok' if ok else 'FAIL'}: {what}")
        if not ok:
            self.fails.append(what)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--socket", default=None)
    ap.add_argument("--dir", default="/tmp/closereleases", help="where the check's projects go")
    a = ap.parse_args()
    os.makedirs(a.dir, exist_ok=True)
    e = Engine(a.socket)
    c = Check()
    pid = checks_engine_pid()
    if pid is None:
        sys.exit("the checks' engine's process isn't to be found: run it from the check runner")
    shutil.rmtree(ROOT, ignore_errors=True)
    home = os.path.join(ROOT, "home")
    os.makedirs(os.path.join(home, "src"))
    os.link(test_media("m7s/src/cam.mov"), os.path.join(home, "src", "cam.mov"))
    used = os.path.join(a.dir, "Used.ebproj")
    other = os.path.join(a.dir, "Other.ebproj")

    def fresh(path):
        for ext in ("", "-wal", "-shm"):
            if os.path.exists(path + ext):
                os.remove(path + ext)
        for side in (" Bins", " Renders"):
            shutil.rmtree(os.path.splitext(path)[0] + side, ignore_errors=True)

    def let_go(what):
        """The engine holding nothing in the folder (a moment given for what it lets go of
        on its threads), and the folder renamed and back."""
        held = holding(pid, home)
        t0 = time.time()
        while held and time.time() - t0 < 5:
            time.sleep(0.25)
            held = holding(pid, home)
        c.expect(not held, f"{what}: the engine holds no file in the media's folder ({[os.path.relpath(h, home) for h in held]})")
        try:
            os.rename(home, home + "-moved")
            os.rename(home + "-moved", home)
            moved = True
        except OSError as ex:
            moved = ex
        c.expect(moved is True, f"{what}: its folder can be renamed ({moved})")

    def wait_render(job, wait=120):
        t0 = time.time()
        while time.time() - t0 < wait:
            r = next((r for r in e.status().renders if r.id == job), None)
            if r and r.state in ("done", "failed", "cancelled"):
                return r
            time.sleep(0.1)
        return None

    try:
        e.close_project()
        e.set_media_location(HOME, home)
        fresh(used)
        fresh(other)
        print("== a project using a file where it lies, its pictures and sound read")
        e.open_project(used)
        lib = os.path.join(home, "lib")
        jobs = [(j["library"], j["job"]) for j in e.ingest(lib, [os.path.join(home, "src", "cam.mov")])]
        t0 = time.time()
        done = []
        while time.time() - t0 < 600:
            done = [j for j in e.status().ingest if (j.library, j.job) in jobs and j.state in ("done", "rejected", "failed")]  # a job is numbered in its library
            if len(done) == len(jobs):
                break
            time.sleep(0.2)
        c.expect(len(done) == 1 and done[0].state == "done", f"ingested in place ({[(j.source, j.state, j.note) for j in done]})")
        if not done or done[0].state != "done":
            raise SystemExit(1)
        cam = done[0].key
        e.add_clip("cam", cam)
        seq = e.add_sequence("scene 1")
        v1, a1 = e.add_track(seq, "video", "V1"), e.add_track(seq, "audio", "A1")
        e.overwrite(v1, 0, cam, IN * FRAME, LEN * FRAME)
        e.overwrite(a1, 0, cam, IN * FRAME, LEN * FRAME, channel=0)
        out = os.path.join(a.dir, "frames")
        shutil.rmtree(out, ignore_errors=True)
        os.makedirs(out)
        r = wait_render(e.export_frames(sequence=seq, frames=[0, LEN - 1], folder=out))
        w = None
        t0 = time.time()
        while time.time() - t0 < 60:
            w = e.waveform(0, LEN * FRAME, 400, track=a1, exact=True)
            if not w.pending:
                break
            time.sleep(0.2)
        open_now = holding(pid, home)
        c.expect(r is not None and r.state == "done" and w is not None and not w.pending and open_now,
                 f"its pictures exported and its sound's waveform read: the engine has its files open ({[os.path.relpath(h, home) for h in open_now]})")
        e.save_project()

        print("== closed")
        e.close_project()
        let_go("closed")

        print("== opened again, then another project opened over it")
        e.open_project(used)
        w = None
        t0 = time.time()
        while time.time() - t0 < 60:
            w = e.waveform(0, LEN * FRAME, 400, track=a1, exact=True)
            if not w.pending:
                break
            time.sleep(0.2)
        r = wait_render(e.export_frames(sequence=seq, frames=[1], folder=out, name="again"))
        c.expect(r is not None and r.state == "done" and holding(pid, home), "opened again, its files are open again")
        e.open_project(other)
        let_go("another project opened over it")

        print("== its proxies made, then closed")
        e.open_project(used)
        e.make_proxies([cam], specs=["half"])
        t0 = time.time()
        while time.time() - t0 < 300 and (lambda m: m.queued or m.making)(e.status().proxy_maker):
            time.sleep(0.5)
        made = [p for p in os.listdir(os.path.join(home, "lib", "proxies")) if p.strip()] if os.path.isdir(os.path.join(home, "lib", "proxies")) else []
        c.expect(made and not (lambda m: m.queued or m.making)(e.status().proxy_maker), f"its proxies made, the maker idle ({made})")
        e.close_project()
        let_go("its proxies made, then closed")
    finally:
        try:
            e.close_project()
        except Exception:  # noqa: BLE001
            pass
        try:
            e.set_media_location(HOME, "")
        except Exception:  # noqa: BLE001
            pass
        shutil.rmtree(ROOT, ignore_errors=True)
    print(f"Close releases check: {'FAIL' if c.fails else 'PASS'}")
    return 1 if c.fails else 0


if __name__ == "__main__":
    sys.exit(main())
