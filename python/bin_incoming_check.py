"""Files coming into a bin, shown at its foot (docs/projects-and-media.md, Files coming in).

    QT_QPA_PLATFORM=offscreen .venv/bin/python python/bin_incoming_check.py --dir /tmp/incoming

A shell (offscreen is fine) on the check's engine, a bin open:
- two files ingested into the bin while ingest is paused: two rows at its foot, waiting;
  another bin shows none;
- Window ▸ Jobs: the jobs pop-up, its ingest group paused with a row for each file; its
  Resume resumes ingest, its Fast-track switch turns fast-track on and off;
- resumed: they come in, become the bin's clips, and the rows go;
- Bin ▸ Project media: the tab, a row for each file named as its clip, used in Dailies; its
  drag carries them as a bin takes them; a media command run from it takes its chosen file;
- a file that isn't media: its row stays, saying it didn't come in; Remove takes it away;
- one canceled from its row stays, canceled; Try again from its row ingests it into the
  bin again, and once in, its row goes.
"""

import argparse
import json
import os
import shutil
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
from check_media import prune_project_libraries  # noqa: E402
from editbrain.client import Engine  # noqa: E402
from m7_shell_check import Check  # noqa: E402

CONTENTS = "editbrain.contents"
IN_MIME = "application/x-editbrain-media"
LOCATION = "test-media"
NAME = "bin incoming check"


def make(path, color):
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"color=c={color}:size=320x180:rate=25:duration=2",
                    "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", path], check=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--socket")
    a = ap.parse_args()
    d = os.path.abspath(a.dir)
    shutil.rmtree(d, ignore_errors=True)
    os.makedirs(d)
    from PySide6 import QtCore, QtWidgets

    from editbrain_shell import actions as AC
    from editbrain_shell import layout as L
    from editbrain_shell import incoming as IN
    from editbrain_shell.__main__ import dark
    from editbrain_shell.shell import Shell

    c = Check()
    e = Engine(a.socket)
    prune_project_libraries(e.status().media_locations[LOCATION], NAME)
    blue, red = os.path.join(d, "blue.mp4"), os.path.join(d, "red.mp4")
    make(blue, "blue")
    make(red, "red")
    broken = os.path.join(d, "broken.mov")
    with open(broken, "wb") as f:
        f.write(b"not a movie" * 100)
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    dark(app)

    def settle(secs=0.3):
        t0 = time.perf_counter()
        while time.perf_counter() - t0 < secs:
            app.processEvents()
            time.sleep(0.005)

    def until(f, secs=60):
        t0 = time.perf_counter()
        while time.perf_counter() - t0 < secs:
            if f():
                return True
            settle(0.05)
        return f()

    e.close_project()
    e.open_project(os.path.join(d, f"{NAME}.ebp"))  # made, for the shell to open
    e.close_project()
    was_layout = e.preferences("shell.layout").get("shell.layout")
    e.set_preference("shell.layout", L.default())
    sh = Shell(e)
    settle(1.0)
    ctx = AC.Context(sh, None)
    try:
        AC.ACTIONS["project.open"].fn(ctx, path=os.path.join(d, f"{NAME}.ebp"))
        settle(0.5)
        dailies = e.add_object("editbrain.bin", {"editbrain.name": "Dailies", CONTENTS: []})
        other = e.add_object("editbrain.bin", {"editbrain.name": "Other", CONTENTS: []})
        settle(0.3)
        tree = next(h.instance for h in sh.widgets.values() if h.panel["kind"] == "bins")
        tree.reload()
        settle(0.2)
        tree.open_bin(other)
        b = tree.open_bin(dailies)
        settle(0.5)
        o = next(h.instance for h in sh.widgets.values() if h.panel["kind"] == "bin" and getattr(h.instance, "bin", None) == other)
        rows = lambda: [(os.path.basename(j.source), IN.state_words(j)) for j in b.incoming.jobs]  # noqa: E731

        print("== coming in")
        e.pause_ingest(True)
        try:
            jobs = e.ingest("", [blue, red], location=LOCATION, transcribe=False, faces=False, bin_id=dailies)
            c.expect(until(lambda: len(b.incoming.jobs) == 2, 10), f"two rows at the bin's foot ({rows()})")
            c.expect(b.incoming.isVisibleTo(b.incoming.parentWidget()) and all(s == "waiting" for _, s in rows()), f"shown, waiting while ingest is paused ({rows()})")
            c.expect(not o.incoming.jobs and not o.incoming.isVisibleTo(o.incoming.parentWidget()), "the other bin shows none")

            print("== the jobs pop-up")
            AC.run(ctx, "window.jobs")
            settle(0.3)
            pop = sh.jobs_popup
            groups = pop.groups_of(sh.last_status)
            c.expect(pop.isVisible() and groups and groups[0][0] == "Ingest · paused" and [r.name for r in groups[0][1] if r.name in ("blue.mp4", "red.mp4")] == ["blue.mp4", "red.mp4"],
                     f"Window ▸ Jobs: the pop-up, its ingest paused, a row for each file ({[(g, [r.name for r in rows]) for g, rows in groups]})")
            c.expect(pop.pause.text() == "Resume", f"its button says Resume ({pop.pause.text()})")
            pop.pause.click()
            c.expect(until(lambda: not e.status().ingest_paused, 5) and until(lambda: pop.pause.text() == "Pause", 5), f"Resume resumes ingest ({pop.pause.text()})")
            pop.fast.click()
            c.expect(until(lambda: e.status().ingest_fast_track, 5), "Fast-track turns on from its switch")
            pop.fast.click()
            c.expect(until(lambda: not e.status().ingest_fast_track, 5), "and off")
            pop.hide()
        finally:
            e.pause_ingest(False)
            e.fast_track_ingest(False)
        e.wait_ingest(jobs, timeout=300)
        c.expect(until(lambda: not b.incoming.jobs and len(e.object(dailies)["props"].get(CONTENTS) or []) == 2, 20),
                 f"in: the bin's clips, the rows gone ({rows()}, {e.object(dailies)['props'].get(CONTENTS)})")
        c.expect(not b.incoming.isVisibleTo(b.incoming.parentWidget()), "the strip hides with nothing coming in")

        print("== the Project media tab")
        AC.run(ctx, "bin.project_media")
        h = sh.widgets.get("project_media")
        tab = h.instance if h is not None else None
        c.expect(tab is not None and until(lambda: tab.table.topLevelItemCount() == 2, 20), f"Bin ▸ Project media: the tab, with the two files ({tab.table.topLevelItemCount() if tab else None})")
        if tab is not None:
            items = [tab.table.topLevelItem(i) for i in range(tab.table.topLevelItemCount())]
            got = sorted((it.text(0), it.text(4)) for it in items)
            c.expect(got == [("blue", "Dailies"), ("red", "Dailies")], f"each named as its clip is, used in Dailies ({got})")
            c.expect("library" in tab.name.text() and "checked" in tab.checked.text(), f"its head ({tab.name.text()!r}, {tab.checked.text()!r})")
            dragged = json.loads(bytes(tab.table.mimeData(items).data(IN_MIME)).decode())
            c.expect(sorted(d["name"] for d in dragged) == ["blue", "red"] and all("#" in d["key"] for d in dragged), f"dragged, the files as a bin takes them ({dragged})")
            items[0].setSelected(True)
            from editbrain_shell import deletes
            tctx = AC.Context(sh, h.panel)
            c.expect(deletes.chosen_media(tctx) == [items[0].data(0, QtCore.Qt.ItemDataRole.UserRole)], "a media command run from the tab takes its chosen file")

        print("== a file that didn't come in")
        bad = e.ingest("", [broken], location=LOCATION, transcribe=False, faces=False, bin_id=dailies)[0]
        e.wait_ingest(bad, timeout=120)
        c.expect(until(lambda: rows() == [("broken.mov", "didn't come in")], 10), f"its row stays, saying it didn't come in ({rows()})")
        b.remove_incoming(bad["library"], bad["job"])
        c.expect(until(lambda: not b.incoming.jobs, 10), f"Remove takes it away ({rows()})")

        print("== canceled, then tried again")
        e.pause_ingest(True)
        try:
            held = e.ingest("", [red], location=LOCATION, again=True, transcribe=False, faces=False, bin_id=dailies)[0]
            c.expect(until(lambda: len(b.incoming.jobs) == 1, 10), f"its row ({rows()})")
            b.cancel_incoming(held["library"], held["job"])
            c.expect(until(lambda: rows() == [("red.mp4", "canceled")], 10), f"Cancel from its row: it stays, canceled ({rows()})")
            b.retry_incoming(held["library"], held["job"])
            c.expect(until(lambda: rows() == [("red.mp4", "waiting")], 10), f"Try again: waiting again, into the same bin ({rows()})")
        finally:
            e.pause_ingest(False)
        c.expect(until(lambda: not b.incoming.jobs, 120), f"in again: the row goes ({rows()})")
        e.close_project()
    finally:
        sh.close()
        settle(0.3)
        e.set_preference("shell.layout", was_layout)
    for f in c.failures:
        print(f"FAIL: {f}")
    print(f"Bin incoming check: {'FAIL' if c.failures else 'PASS'}")
    sys.exit(1 if c.failures else 0)


if __name__ == "__main__":
    main()
