"""Cutting from one sequence into another.

    .venv/bin/python python/sequence_cut_check.py --dir /tmp/seqcut

The shell check's sequence (the camera file on V1 and A1 from its frame 100) in the
record monitor, and a second sequence, "selects", of two pieces of the same file on V1
and A1: its frames 500 to 548, then 900 to 924, the second at -6 dB.
- The selects' right-click has Load in the source monitor; it loads there, the source
  monitor active, and the timeline's source tracks are the selects' own (V1, A1).
- Marked 24 to 60 in the selects and spliced in at the record's 200: two items on each
  track, the selects' pieces trimmed to the marks (the file's 524 for 24 frames, then
  900 for 12, its level kept), each its own item of the file and none nested; what
  followed moved 36 frames on. One undo step takes it all back.
- Overwrite the same at 1000: nothing moves.
- Refused, said: the record monitor's own sequence into the source monitor.
"""

import argparse
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
from editbrain.client import Engine  # noqa: E402
from editbrain_shell import layout as L  # noqa: E402
from m7_shell_check import Check, F, LAYOUT, cut  # noqa: E402

CONTENTS = "editbrain.contents"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--socket")
    a = ap.parse_args()
    os.makedirs(a.dir, exist_ok=True)
    from PySide6 import QtCore, QtGui, QtWidgets
    from editbrain_shell import actions as A
    from editbrain_shell.__main__ import dark
    from editbrain_shell.shell import Shell

    c = Check()
    e = Engine(a.socket)
    saved = e.preferences("shell.") | e.preferences("timeline.")
    sh = None
    try:
        seq, clip = cut(e, a.dir)
        sel = e.add_sequence("selects", (24000, 1001))
        e.add_track(sel, "video", "V1")
        e.add_track(sel, "audio", "A1")
        e.edit_source("overwrite", sel, clip, ["V1", "A1"], 500 * F, 48 * F, 0)
        e.edit_source("overwrite", sel, clip, ["V1", "A1"], 900 * F, 24 * F, 48 * F)
        quiet = next(i for t in e.timeline(sel)["tracks"] if t["kind"] == "Audio" for i in t["items"] if i["start"] == 48 * F)
        e.set_property(quiet["id"], "editbrain.gain", 0.5)
        b = e.add_object("editbrain.bin", {"editbrain.name": "Reels", CONTENTS: [seq, sel]})

        app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
        dark(app)

        def settle(secs=0.3):
            t0 = time.perf_counter()
            while time.perf_counter() - t0 < secs:
                app.processEvents()
                time.sleep(0.005)

        def until(test, secs=3.0):
            t0 = time.perf_counter()
            while time.perf_counter() - t0 < secs:
                app.processEvents()
                if test():
                    return True
                time.sleep(0.005)
            return False

        e.set_preference(LAYOUT, L.default())
        e.set_monitor("record")
        e.play_sequence(seq)
        e.pause()
        sh = Shell(e)
        settle(1.5)
        said = []
        was_say = sh.say
        sh.say = lambda text: (said.append(text), was_say(text))
        tl = sh.widgets["timeline"].instance

        def mon(n):
            return next(m for m in e.status().monitors if m.monitor == n)

        def track_items(s, kind):
            return [(i["start"] // F, i["dur"] // F, i["source_in"] // F, i["source"], i["props"].get("editbrain.gain"))
                    for t in e.timeline(s)["tracks"] if t["kind"] == kind for i in t["items"]]

        print("== into the source monitor")
        bins = sh.widgets["bins"].instance
        binp = bins.open_bin(b)
        settle(0.5)
        seen = []

        def look():
            m = QtWidgets.QApplication.activePopupWidget()
            if m is None:
                QtCore.QTimer.singleShot(20, look)
                return
            seen.extend(q.text().split("\t")[0] for q in m.actions() if q.text())
            m.hide()
        QtCore.QTimer.singleShot(50, look)
        binp.clip_menu(QtGui.QCursor.pos(), sel)
        settle(0.5)
        c.expect("Load in the source monitor" in seen, f"a sequence's right-click: Load in the source monitor ({seen[:4]})")
        binp.load_source(sel)
        ok = until(lambda: mon(2).sequence == sel and mon(2).active)
        c.expect(ok, f"the selects in the source monitor, active ({mon(2).sequence}, {mon(2).active})")
        ok = until(lambda: tl.source_names == ["V1", "A1"])
        c.expect(ok, f"the timeline's source tracks are the selects' own ({tl.source_names})")

        print("== splice-in")
        e.set_marks(sel, mark_in=24 * F, mark_out=60 * F)
        e.set_marks(seq, mark_in=200 * F)
        before = track_items(seq, "Video")
        t0 = time.perf_counter()
        A.run(A.Context(sh, sh.focused_panel()), "editbrain.splice_in")
        ms = (time.perf_counter() - t0) * 1e3
        settle(0.3)
        v, a1 = track_items(seq, "Video"), track_items(seq, "Audio")
        want = [(0, 200, 100), (200, 24, 524), (224, 12, 900), (236, 2200, 300)]
        c.expect([x[:3] for x in v] == want, f"V1: the selects' pieces trimmed to the marks, what followed 36 frames on ({[x[:3] for x in v]}, {ms:.0f} ms)")
        c.expect([x[:3] for x in a1] == want, f"A1 the same ({[x[:3] for x in a1]})")
        c.expect([x[4] for x in a1] == [None, None, 0.5, None], f"the second piece's level came with it ({[x[4] for x in a1]})")
        c.expect(all("Sequence" not in (x[3] if isinstance(x[3], dict) else {}) for x in v + a1), "each its own item of the file: none nested")
        c.expect(not said, f"nothing said ({said})")
        e.undo()
        settle(0.3)
        c.expect(track_items(seq, "Video") == before, "one undo step takes it all back")

        print("== overwrite")
        e.set_marks(sel, mark_in=24 * F, mark_out=60 * F)
        e.set_marks(seq, mark_in=1000 * F)
        A.run(A.Context(sh, sh.focused_panel()), "editbrain.overwrite")
        settle(0.3)
        v = [x[:3] for x in track_items(seq, "Video")]
        c.expect(v == [(0, 1000, 100), (1000, 24, 524), (1024, 12, 900), (1036, 1364, 1136)], f"over what was there, nothing moved ({v})")

        print("== refused")
        said.clear()
        binp.load_row(binp.by_id[seq], source=True)
        settle(0.3)
        c.expect(mon(2).sequence == sel, f"the record monitor's own sequence is not loaded into the source ({mon(2).sequence})")
    finally:
        if sh is not None:
            sh.quit()
        for k in ("shell.layout",):
            if k in saved:
                e.set_preference(k, saved[k])
            else:
                e.set_preference(k, remove=True)
        e.close_project()
    print(f"Sequence cut check: {'PASS' if not c.failures else 'FAIL'}")
    sys.exit(1 if c.failures else 0)


if __name__ == "__main__":
    main()
