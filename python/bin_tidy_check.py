"""Tidying a bin's frame view.

    .venv/bin/python python/bin_tidy_check.py --dir /tmp/bintidy

Six clips (named out of order) in a bin as frames, placed a little off the grid. Straighten
puts each on its nearest grid place, the order kept, none moving as far as a place. Three
chosen and put In a row lie side by side the gap apart from the group's top-left, In a
column one above the other, four As a grid two by two; a frame in the way moves out of
it, and Put back as they were returns the places before. Sort by name gives three chosen
the places they held, in name order. Sort and tidy by name lays out the whole bin from
its top-left in name order, as many across as it was (three), no gaps. A stack's frame
chosen moves as its stack. In the list (not frames) they are refused, as is a column
that isn't one. The clip's right-click has Arrange (In a row, In a column, As a grid,
Straighten, Put back as they were) and Sort (the chosen frames by a column, or the whole
bin); the empty bin's Sort and tidy, and Arrange (Straighten, Put back). Each under 30 ms.

Each tidy is one undo step, taken in turn with the project's: Straighten, In a row, then an
edit; Undo takes back the edit, then the row, then the straightening; Redo makes them again
in order. Also run with no frames open by script (bin.straighten through the actions).

Close all bins (bins.close_all): in the Bin menu's Bins, the Bins panel's right-click and a
bin tab's right-click; it closes every open bin, and a bin opened again comes back as it
was left (frames, its places, scrolled where it was). And the Projects window's lists (its
projects, the Media tab's files and jobs) are banded line by line, as a bin's list is.
"""

import argparse
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
from editbrain.client import Engine  # noqa: E402
from m7_shell_check import LAYOUT, Check, cut  # noqa: E402

CONTENTS = "editbrain.contents"
NAMES = ["f", "c", "a", "e", "b", "d"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--socket")
    a = ap.parse_args()
    os.makedirs(a.dir, exist_ok=True)
    from PySide6 import QtCore, QtGui, QtWidgets
    from editbrain_shell import layout as L
    from editbrain_shell.__main__ import dark
    from editbrain_shell.shell import Shell

    c = Check()
    e = Engine(a.socket)
    saved = {**e.preferences("shell."), **e.preferences("bin.")}
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    dark(app)
    sh = None

    def until(test, secs=3.0):
        t0 = time.perf_counter()
        while time.perf_counter() - t0 < secs:
            app.processEvents()
            if test():
                return True
            time.sleep(0.005)
        return False

    def settle(secs=0.3):
        until(lambda: False, secs)

    def timed(fn, *args, **kw):
        t0 = time.perf_counter()
        got = fn(*args, **kw)
        return got, (time.perf_counter() - t0) * 1e3

    def take_menu(path):
        """The entries of a right-click's submenu at `path`, the menu closed again."""
        seen = []

        def look():
            m = QtWidgets.QApplication.activePopupWidget()
            if m is None:
                QtCore.QTimer.singleShot(20, look)
                return
            top = m
            seen.append([q.text().split("\t")[0] for q in m.actions() if q.text()])
            for name in path:
                sub = next((q.menu() for q in m.actions() if q.menu() is not None and q.text() == name), None)
                if sub is None:
                    break
                m = sub
                seen.append([q.text().split("\t")[0] for q in m.actions() if q.text()])
            top.hide()
        QtCore.QTimer.singleShot(50, look)
        return seen

    try:
        e.set_preference("bin.map", {"on": False})
        _seq, clip = cut(e, a.dir)
        media = e.object(clip)["props"]["editbrain.tracks"][0]["media"]
        clips = [e.add_clip(n, media) for n in NAMES]
        b = e.add_object("editbrain.bin", {"editbrain.name": "Tidy", CONTENTS: clips})
        e.set_preference(LAYOUT, L.default())
        sh = Shell(e)
        settle(1.0)
        bins = sh.widgets["bins"].instance
        binp = bins.open_bin(b)
        settle(0.5)
        binp.show_frames()
        settle(0.5)
        B = sys.modules[type(binp).__module__]
        fv = binp.frames
        name = {i: n for i, n in zip(clips, NAMES)}
        W, g = fv.W(), binp.gap
        sw, sh_ = W + g, W * 9 / 16 + fv.label_h + g

        def put(at):
            """Frames placed at (x, y) pixels."""
            places = {str(i): [x / W, y / W] for i, (x, y) in at.items()}
            binp.places = places
            binp.set_view(B.PLACES, places)
            fv.update_extent()
            settle(0.1)

        def where():
            return {i: (round(r.x(), 1), round(r.y(), 1)) for i, r in fv.rects().items()}

        def on_grid(p):
            return abs(((p[0] - g) / sw) - round((p[0] - g) / sw)) < 1e-3 and abs(((p[1] - g) / sh_) - round((p[1] - g) / sh_)) < 1e-3

        messy = {i: (g + (k % 3) * sw + d, g + (k // 3) * sh_ - d / 2) for k, (i, d) in enumerate(zip(clips, (7, -9, 12, 3, -6, 10)))}

        print("== straighten")
        put(messy)
        binp.select([])
        n, ms = timed(binp.straighten)
        now = where()
        c.expect(n == 6 and all(on_grid(p) for p in now.values()) and ms < 30, f"every frame on the grid ({n} frames, {ms:.0f} ms)")
        c.expect(binp.reading_order(clips) == clips, f"in the same order ({[name[i] for i in binp.reading_order(clips)]})")
        far = max(max(abs(now[i][0] - messy[i][0]), abs(now[i][1] - messy[i][1])) for i in clips)
        c.expect(far < sw / 2, f"none moved as far as a place ({far:.0f} px at most)")
        straight = where()

        print("== in a row, a column, a grid")
        three = [clips[3], clips[1], clips[5]]  # e (row 2), c, d (row 2)
        n, ms = timed(binp.arrange_row, ids=three)
        now = where()
        order = binp.reading_order(three)
        xs = [now[i][0] for i in order]
        c.expect(n == 3 and len({now[i][1] for i in three}) == 1 and all(abs(xs[k + 1] - xs[k] - sw) < 0.5 for k in range(2)) and ms < 30,
                 f"In a row: side by side, the gap apart ({[now[i] for i in order]}, {ms:.0f} ms)")
        c.expect(now[order[0]] == (min(straight[i][0] for i in three), min(straight[i][1] for i in three)), "from the group's top-left")
        c.expect(not any(fv.rects()[i].intersects(fv.rects()[j]) for i in clips for j in clips if i < j), "a frame in the way moved out of it")
        ok, ms = timed(binp.arrange_back)
        c.expect(ok and where() == straight and ms < 30, f"Put back as they were ({ms:.0f} ms)")
        binp.arrange_column(ids=three)
        now = where()
        c.expect(len({now[i][0] for i in three}) == 1 and len({now[i][1] for i in three}) == 3, f"In a column: one above the other ({[now[i] for i in three]})")
        binp.arrange_back()
        four = clips[:4]
        binp.arrange_grid(ids=four)
        now = where()
        c.expect(len({now[i][0] for i in four}) == 2 and len({now[i][1] for i in four}) == 2, f"As a grid: four two by two ({[now[i] for i in four]})")
        binp.arrange_back()

        print("== sort")
        three = clips[:3]  # f, c, a along the top
        spots = sorted(straight[i] for i in three)
        n, ms = timed(binp.sort_frames, by="name", ids=three)
        now = where()
        c.expect(sorted(now[i] for i in three) == spots and [name[i] for i in binp.reading_order(three)] == ["a", "c", "f"] and ms < 30,
                 f"Sort by name: their own places, in name order ({[name[i] for i in binp.reading_order(three)]}, {ms:.0f} ms)")
        c.expect(all(now[i] == straight[i] for i in clips[3:]), "the others where they were")

        print("== sort and tidy the bin")
        put(messy)
        n, ms = timed(binp.tidy, by="name")
        now = where()
        order = [name[i] for i in binp.reading_order(clips)]
        rows = sorted({p[1] for p in now.values()})
        c.expect(order == sorted(NAMES) and len(rows) == 2 and all(on_grid(p) for p in now.values()) and ms < 30,
                 f"by name, three across as it was, from the top-left ({order}, {len(rows)} rows, {ms:.0f} ms)")
        c.expect(min(p[0] for p in now.values()) == g and min(p[1] for p in now.values()) == g, "no gap at the bin's corner")

        print("== each tidy one undo step")
        from editbrain_shell import actions as A

        def act(name, **kw):
            got = A.ACTIONS[name].fn(A.Context(sh, binp.ctx._host.panel), **kw)
            settle(0.2)
            return got

        put(messy)
        was = where()
        binp.select([])
        binp.straighten()
        straight = where()
        binp.arrange_row(ids=[clips[3], clips[1], clips[5]])
        row = where()
        other = e.add_object("editbrain.bin", {"editbrain.name": "An edit between"})
        settle(0.3)
        act("editbrain.undo")
        c.expect(other not in {o["id"] for o in e.objects(kinds=["editbrain.bin"])} and where() == row, "Undo: the edit taken back first, the frames as they were")
        act("editbrain.undo")
        c.expect(where() == straight, "Undo again: the row taken back")
        act("editbrain.undo")
        c.expect(where() == was, "and again: the straightening taken back")
        act("editbrain.redo")
        c.expect(where() == straight, "Redo: straightened again")
        act("editbrain.redo")
        c.expect(where() == row, "Redo: in a row again")
        act("editbrain.redo")
        c.expect(other in {o["id"] for o in e.objects(kinds=["editbrain.bin"])} and where() == row, "Redo: the edit made again, last")
        e.set_view(b, B.PLACES, {str(i): [x / W, y / W] for i, (x, y) in messy.items()})
        settle(0.3)
        c.expect(where() == {i: (round(x, 1), round(y, 1)) for i, (x, y) in messy.items()}, "places set by a script show")
        n = binp.ctx.run("bin.straighten")
        settle(0.2)
        c.expect(all(on_grid(p) for p in where().values()), f"bin.straighten by name ({n})")
        act("editbrain.undo")
        c.expect(where() == {i: (round(x, 1), round(y, 1)) for i, (x, y) in messy.items()}, "and undone")
        binp.tidy(by="name")

        print("== a stack moves as its stack")
        binp.stack(ids=[clips[0], clips[1]])
        settle(0.5)
        top = next(s["ids"][0] for s in binp.stacks)
        under = next(s["ids"][1] for s in binp.stacks)
        own = fv.own_frames()
        n = binp.arrange_column(ids=[under, clips[2]])
        c.expect(n == 2 and top in own and under not in fv.rects(), f"the stack's frame chosen, its top lined up ({n})")

        print("== refused")
        try:
            binp.sort_frames(by="sideways", ids=clips[:2])
            c.expect(False, "a column that isn't one is refused")
        except RuntimeError as err:
            c.expect(True, f"a column that isn't one is refused ({err})")
        print("== the menus")
        seen = take_menu(["Arrange"])
        binp.clip_menu(QtGui.QCursor.pos(), clips[2])
        settle(0.5)
        arr = seen[1] if len(seen) > 1 else []
        c.expect(arr == ["In a row", "In a column", "As a grid", "Straighten", "Put back as they were"], f"a clip's right-click: Arrange ({arr})")
        seen = take_menu(["Sort", "Chosen frames by"])
        binp.clip_menu(QtGui.QCursor.pos(), clips[2])
        settle(0.5)
        sort, by = (seen + [[], [], []])[1:3]
        c.expect(sort == ["Chosen frames by", "Whole bin"] and "Name" in by, f"and Sort: the chosen frames by a column, or the whole bin ({sort}, {by[:3]})")
        seen = take_menu(["Sort and tidy"])
        binp.empty_menu(QtGui.QCursor.pos())
        settle(0.5)
        top, tidy = (seen + [[], []])[:2]
        seen = take_menu(["Arrange"])
        binp.empty_menu(QtGui.QCursor.pos())
        settle(0.5)
        arr = seen[1] if len(seen) > 1 else []
        c.expect("Arrange" in top and arr == ["Straighten", "Put back as they were"] and tidy[:1] == ["In their present order"] and "By name" in tidy,
                 f"the bin's right-click: Sort and tidy ({tidy[:3]}), Arrange ({arr})")
        binp.show_list()
        settle(0.3)
        n = binp.tidy()
        c.expect(n == 0, "shown as a list, tidying is refused")

        print("== close all bins")
        binp.show_frames()
        settle(0.3)
        fv = binp.frames
        # A frame far down, so the bin scrolls on any screen (a big one shows a few
        # frames whole, nothing to scroll).
        far = next(iter(binp.places))
        binp.set_places({**binp.places, far: [binp.places[far][0], 6000]}, [int(far)], "Moved")
        settle(0.4)
        fv.verticalScrollBar().setValue(37)
        settle(0.1)
        places = dict(binp.places)
        b2 = e.add_object("editbrain.bin", {"editbrain.name": "Second", CONTENTS: clips[:2]})
        settle(0.3)
        bins.open_bin(b2)
        settle(0.5)
        open_bins = lambda: sorted(p for p, h in sh.widgets.items() if h.panel["kind"] == "bin")  # noqa: E731
        c.expect(len(open_bins()) == 2, f"two bins open ({open_bins()})")
        binmenu = next(a.menu() for a in sh.windows[0].menuBar().actions() if a.text() == "&Bin")
        c.expect("Close all bins" in [q.text().split("\t")[0] for q in binmenu.actions()], "in the Bin menu")
        seen = take_menu([])
        bins.tree.contextMenuEvent(QtGui.QContextMenuEvent(QtGui.QContextMenuEvent.Reason.Mouse, QtCore.QPoint(2, 2000), QtGui.QCursor.pos()))
        settle(0.5)
        c.expect(bool(seen) and "Close all bins" in seen[0], f"in the Bins panel's right-click ({seen[:1]})")
        seen = take_menu([])
        sh.panel_menu(f"bin-{b2}", QtGui.QCursor.pos())
        settle(0.5)
        c.expect(bool(seen) and "Close all bins" in seen[0], f"in a bin tab's right-click ({seen[0][-3:] if seen else seen})")
        e.set_monitor("source")
        e.play_clip(clips[0])
        until(lambda: sh.monitor_states["source"].target == clips[0], 5)
        c.expect(sh.monitor_states["source"].target == clips[0], "a clip of the bin in the source monitor")
        n, ms = timed(A.ACTIONS["bins.close_all"].fn, A.Context(sh, None))
        settle(0.5)
        c.expect(n == 2 and not open_bins() and "bins" in sh.widgets, f"every bin closed, the Bins panel kept ({n}, {ms:.0f} ms)")
        until(lambda: not sh.monitor_states["source"].target, 5)
        c.expect(not sh.monitor_states["source"].target, f"and the source monitor emptied of the closed bin's clip ({sh.monitor_states['source'].target})")
        c.expect(e.view(b).get(b, {}).get(B.SCROLL, {}).get("frames", [0, 0])[1] == 37, f"where it was scrolled to kept ({e.view(b).get(b, {}).get(B.SCROLL)})")
        binp = bins.open_bin(b)
        settle(0.8)
        c.expect(binp.view.get(B.MODE) == "frames" and binp.places == places, "opened again: as frames, its frames where they were")
        c.expect(binp.frames.verticalScrollBar().value() == 37, f"scrolled where it was ({binp.frames.verticalScrollBar().value()})")
        c.expect(A.ACTIONS["bins.close_all"].fn(A.Context(sh, None)) == 1, "Close all bins again: the one")
        c.expect(A.ACTIONS["bins.close_all"].fn(A.Context(sh, None)) == 0, "none open: nothing to close")

        print("== bands in the Project media tab's list")
        A.run(A.Context(sh, None), "bin.project_media")
        settle(0.8)
        tab = sh.widgets["project_media"].instance
        c.expect(tab.table.alternatingRowColors(), "the project's files banded line by line, as a bin's list is")
    finally:
        if sh is not None:
            sh.quit()
        if "bin.map" in saved:
            e.set_preference("bin.map", saved["bin.map"])
        else:
            e.set_preference("bin.map", remove=True)
        e.close_project()
    print(f"Bin tidy check: {'PASS' if not c.failures else 'FAIL'}")
    sys.exit(1 if c.failures else 0)


if __name__ == "__main__":
    main()
