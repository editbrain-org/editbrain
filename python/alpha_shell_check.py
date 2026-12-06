"""Shots with their own alpha in the shell: the bin's Alpha column and frame badge, Bin ▸
Alpha and the clip's right-click in the bin and the timeline.

    .venv/bin/python python/alpha_shell_check.py --dir /tmp/alphash

The alpha check's 8-bit source with a soft disc of alpha (E) and its opaque QuickTime
Animation (O, no alpha element kept), ingested into a fresh library, as clips in a bin,
cut in on V1. The Alpha column says "Straight" for E, nothing for O; in frame view E has
the checkerboard badge, O not. With E chosen, Ignore alpha, Invert alpha (twice) and
Premultiplied alpha set it, the column following, each one undo step; with O chosen
they are refused, saying why. E's right-click in the bin has Clip ▸ Alpha ▸ with its way
ticked, O's none; an item cut in from E has it in the timeline too, and choosing
Straight alpha there sets E. Each answers within 100 ms.
"""

import argparse
import os
import shutil
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
from alpha_check import make_sources  # noqa: E402
from check_media import fresh_library, grabbed  # noqa: E402
from editbrain.client import Engine, test_media  # noqa: E402
from m7_shell_check import Check  # noqa: E402

LIBRARIES = test_media("alphash")
FLICKS = 705_600_000
RATE = (24, 1)
F = FLICKS // 24
CONTENTS = "editbrain.contents"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--socket")
    a = ap.parse_args()
    from PySide6 import QtCore, QtGui, QtWidgets
    from editbrain_shell import actions as A
    from editbrain_shell import layout as L
    from editbrain_shell.__main__ import dark
    from editbrain_shell.shell import Shell

    c = Check()
    e = Engine(a.socket)
    saved = e.preferences("shell.")
    os.makedirs(a.dir, exist_ok=True)
    src = make_sources(a.dir)
    library = fresh_library(LIBRARIES)
    shells = []
    try:
        keys = {}
        for n, path in (("E", src["eight"]), ("O", src["opaque"])):
            jobs = e.ingest(library, [path])
            t0 = time.time()
            while time.time() - t0 < 300:
                j = next((j for j in e.status().ingest if j.library == jobs[0]["library"] and j.job == jobs[0]["job"]), None)
                if j and j.state in ("done", "rejected", "failed"):
                    break
                time.sleep(0.2)
            keys[n] = j.key
        e.close_project()
        path = os.path.join(a.dir, "alpha-shell.ebp")
        for ext in ("", "-wal", "-shm"):
            if os.path.exists(path + ext):
                os.remove(path + ext)
        shutil.rmtree(os.path.splitext(path)[0] + " Bins", ignore_errors=True)
        e.open_project(path)
        clips = {n: e.add_clip(n, keys[n]) for n in keys}
        b = e.add_object("editbrain.bin", {"editbrain.name": "Graphics", CONTENTS: list(clips.values())})
        e.set_view(b, "bin.columns", ["name", "duration", "alpha"])
        seq = e.add_sequence("alpha", RATE, size=(640, 360))
        e.add_track(seq, "video", "V1")
        e.edit_source("overwrite", seq, clips["E"], ["V1"], 0, 24 * F, 0)

        app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
        dark(app)
        e.set_preference("shell.layout", L.default())
        sh = Shell(e)
        shells.append(sh)

        def settle(secs=0.3):
            t0 = time.perf_counter()
            while time.perf_counter() - t0 < secs:
                app.processEvents()
                time.sleep(0.005)

        def run(action, /, **args):
            return A.ACTIONS[action].fn(A.Context(sh, sh.focused_panel()), **args)

        settle(1.0)
        sh.widgets["bins"].instance.open_bin(b)
        settle(0.8)
        pid, host = next((pid, h) for pid, h in sh.widgets.items() if pid.startswith("bin-"))
        binp = host.instance

        print("== frame view: E's badge")
        binp.show_frames()
        settle(0.8)
        fv = binp.frames

        def badge(name):
            rid = clips[name]
            r = fv.rect_of(rid)
            img = grabbed(fv.viewport())
            at = (r.topLeft() - fv.offset()).toPoint() + QtCore.QPoint(6, 6)
            return QtGui.QColor(img.pixel(at)).getRgb()[:3], QtGui.QColor(img.pixel(at + QtCore.QPoint(6, 0))).getRgb()[:3]

        c.expect(badge("E") == ((120, 120, 120), (235, 235, 235)), f"E has the checkerboard ({badge('E')})")
        c.expect(badge("O") != ((120, 120, 120), (235, 235, 235)), f"O has none ({badge('O')})")

        binp.show_list()
        settle(0.5)

        def column(name):
            m = binp.model
            col = next(k for k, cl in enumerate(m.columns) if cl.key == "alpha")
            row = next(k for k, r in enumerate(m.rows) if r["name"] == name)
            return m.data(m.index(row, col), QtCore.Qt.ItemDataRole.DisplayRole)

        print("== the Alpha column")
        c.expect([column("E"), column("O")] == ["Straight", ""], f"Alpha: E {column('E')!r}, O {column('O')!r}")

        print("== Bin ▸ Alpha")
        sh.focus(pid)
        binp.select([clips["E"]])
        settle(0.2)
        took = []
        for action, want in (("clip.alpha_ignore", "Ignored"), ("clip.alpha_invert", "Ignored, inverted"), ("clip.alpha_invert", "Ignored"),
                             ("clip.alpha_premultiplied", "Premultiplied")):
            t0 = time.perf_counter()
            run(action)
            took.append((time.perf_counter() - t0) * 1000)
            settle(0.5)
            c.expect(column("E") == want, f"{A.ACTIONS[action].title}: {column('E')!r}")
        e.undo()
        settle(0.5)
        c.expect(column("E") == "Ignored", f"one undo step puts the last back ({column('E')!r})")
        binp.select([clips["O"]])
        settle(0.2)
        try:
            run("clip.alpha_ignore")
            c.expect(False, "refused for a clip with none")
        except RuntimeError as err:
            c.expect("no alpha element" in str(err), f"refused for a clip with none ({err})")

        def take(path, then=None):
            """The next menu that pops up: its titles down `path` (submenu names), and
            `then` triggered there."""
            seen = []

            def look():
                m = QtWidgets.QApplication.activePopupWidget()
                if m is None:
                    QtCore.QTimer.singleShot(20, look)
                    return
                top = m
                for name in path:
                    sub = next((q.menu() for q in m.actions() if q.menu() is not None and q.text() == name), None)
                    seen.append([q.text() for q in m.actions() if q.text()])
                    if sub is None:
                        top.hide()
                        return
                    m = sub
                seen.append([(q.text().split("\t")[0], q.isChecked()) for q in m.actions() if q.text()])
                act = next((q for q in m.actions() if q.text().split("\t")[0] == then), None) if then else None
                top.hide()
                if act is not None:
                    act.trigger()
            QtCore.QTimer.singleShot(50, look)
            return seen

        print("== the bin's right-click")
        seen = take(["Clip", "Alpha"])
        binp.clip_menu(QtGui.QCursor.pos(), clips["E"])
        settle(0.5)
        c.expect(len(seen) == 3 and ("Ignore alpha", True) in seen[2] and ("Straight alpha", False) in seen[2] and ("Invert alpha", False) in seen[2],
                 f"E's has Clip ▸ Alpha ▸ with Ignore ticked ({seen[-1] if seen else 'no menu'})")
        seen = take(["Clip", "Alpha"])
        binp.clip_menu(QtGui.QCursor.pos(), clips["O"])
        settle(0.5)
        c.expect(len(seen) == 2 and "Alpha" not in seen[1], f"O's has none ({seen[1] if len(seen) > 1 else 'no menu'})")

        print("== a timeline item's right-click")
        e.set_monitor("record")
        e.play_sequence(seq, size=(640, 360))
        settle(1.0)
        tl = sh.widgets["timeline"].instance
        sh.focus("timeline")
        tl.load()
        settle(0.5)
        x = None
        for px in range(0, tl.canvas.width(), 4):
            for _tr, top, lh in tl.canvas.lanes():
                hit = tl.canvas.item_at(QtCore.QPointF(px, top + lh / 2))
                if hit is not None and hit[1]["source"].get("Clip", {}).get("clip") == clips["E"]:
                    x, y = px, top + lh / 2
                    break
            if x is not None:
                break
        c.expect(x is not None, "E's item is on the timeline")
        if x is not None:
            seen = take(["Picture", "Alpha"], then="Straight alpha")
            ev = QtGui.QContextMenuEvent(QtGui.QContextMenuEvent.Reason.Mouse, QtCore.QPoint(int(x), int(y)), tl.canvas.mapToGlobal(QtCore.QPoint(int(x), int(y))))
            tl.canvas.contextMenuEvent(ev)
            settle(0.8)
            c.expect(len(seen) == 3 and ("Straight alpha", False) in seen[2], f"the item's menu has Picture ▸ Alpha ▸ ({seen[-1] if seen else 'no menu'})")
            got = e.clips([clips["E"]])[0]["alpha_read"]
            c.expect(got == "straight", f"Straight alpha there sets E ({got})")
        c.expect(max(took) < 100, f"each answers within 100 ms (slowest {max(took):.0f} ms)")
    finally:
        for s in shells:
            s.quit()
        for k, v in saved.items():
            e.set_preference(k, v)
        e.close_project()
        shutil.rmtree(library, ignore_errors=True)
    print(f"Alpha shell check: {'PASS' if not c.failures else 'FAIL'}")
    sys.exit(1 if c.failures else 0)


if __name__ == "__main__":
    main()
