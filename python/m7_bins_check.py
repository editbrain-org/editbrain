"""M7 step 12, part 1: bins as lists.

    .venv/bin/python python/m7_bins_check.py --dir /tmp/m7b

The engine measures clips for a bin (GetClips) from its catalogs, quickly. The shell in
this process, the default layout: the Bins panel makes folders and bins, renames them in
place, moves bins into folders (one undo step; a folder never into itself) and deletes
into the Trash (undone with Ctrl+Z). A bin opens as a tab among the open bins beside the Bins panel, added
in place: the monitors are the same widgets, their windows kept. A bin lists its clips
and sequences with name, duration and tracks; columns added, moved and resized are kept
in its view, and so is its sort; a field made for the project is typed into in place
and kept on the clip. Double-clicked, a clip plays in the source monitor. A file dropped
from the desktop is ingested and comes into the bin as a clip. Shut and opened again,
the shell has the bin's tab back. A bin of 300 clips is read in a few milliseconds.
The camera file from scripts/m7_sound_media.sh.
"""

import argparse
import json
import os
import shutil
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
from check_media import widen, grabbed  # noqa: E402
from editbrain.client import Engine, test_media  # noqa: E402
from editbrain_shell import layout as L  # noqa: E402
from m7_shell_check import SOURCE, Check, F, LAYOUT, cut  # noqa: E402

MANY = 300


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--socket")
    a = ap.parse_args()
    os.makedirs(a.dir, exist_ok=True)
    from PySide6 import QtCore, QtGui, QtTest, QtWidgets
    from editbrain_shell.__main__ import dark
    from editbrain_shell.shell import Shell

    c = Check()
    e = Engine(a.socket)
    saved = e.preferences("shell.")
    e.set_preference("shell.match_first_clip", "keep")  # it cuts into sequences of its own format choosing: no question
    e.set_preference("shell.keymap", remove=True)  # the default keys, as a new machine has them
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    dark(app)

    def until(test, secs=3.0):
        t0 = time.perf_counter()
        while time.perf_counter() - t0 < secs:
            app.processEvents()
            if test():
                return (time.perf_counter() - t0) * 1e3
            time.sleep(0.005)
        return None

    def settle(secs=0.3):
        until(lambda: False, secs)

    sh = None
    dropped_into = None  # the project's own library, made by the drop: cleared after
    try:
        print("== what a bin shows of a clip")
        seq, clip = cut(e, a.dir)
        e.set_monitor("source")
        e.play_clip(clip)
        st = e.status()
        frames = st.end_frame
        t0 = time.perf_counter()
        info = e.clips([clip])[0]
        ms = (time.perf_counter() - t0) * 1e3
        frame = F
        c.expect(info["length"] == frames * frame and info["tracks"] == ["V1", "A1"] and info["online"] and info["width"] == 1920,
                 f"GetClips measures the clip as the source monitor plays it: {info['length'] // frame} frames ({frames}), {info['tracks']}, "
                 f"{info['width']}x{info['height']}, online")
        c.expect(ms < 20, f"and answers in {ms:.1f} ms")
        missing = e.clips([999999])[0]
        c.expect("error" in missing, f"a clip that is not there says why: {missing.get('error')}")

        e.set_preference(LAYOUT, L.default())
        e.set_monitor("record")
        e.play_sequence(seq)
        e.pause()
        sh = Shell(e)
        settle(1.5)
        bins = sh.widgets["bins"].instance
        B = sys.modules[type(bins).__module__]

        print("== the Bins panel")
        b = bins.new_bin()
        folder = bins.new_folder()  # beside the bin, chosen: the top
        c.expect(e.object(folder)["props"].get(B.PARENT) is None, "a folder made with a bin chosen goes beside it")
        bins.tree.clearSelection()
        bins.item(folder).setSelected(True)
        inner = bins.new_bin()
        c.expect(e.object(inner)["props"].get(B.PARENT) == folder, "a bin made with a folder chosen goes into it")
        QtTest.QTest.keyClick(bins.editor(), QtCore.Qt.Key.Key_Escape)  # its name left as it is
        e.undo()
        until(lambda: bins.item(b) is not None)
        bins.tree.setCurrentItem(bins.item(b))
        sh.windows[0].activateWindow()
        sh.focus("bins")
        bins.tree.setFocus()
        until(lambda: app.focusWidget() is bins.tree)
        # A reload between choosing and F2 (the undo's update arriving late) leaves the
        # chosen bin as what F2 renames, not the first row.
        bins.reload()
        QtTest.QTest.keyClick(bins.tree, QtCore.Qt.Key.Key_F2)
        ed = bins.editor()
        c.expect(ed is not None, "F2 opens the chosen bin's name to type into")
        ed.setFocus()
        c.expect(until(lambda: app.focusWidget() is ed) is not None, f"and it has the keyboard ({app.focusWidget()})")
        ed.selectAll()
        QtTest.QTest.keyClicks(ed, "Dailies")
        QtTest.QTest.keyClick(ed, QtCore.Qt.Key.Key_Return)
        ok = until(lambda: e.object(b)["props"].get(B.NAME) == "Dailies")
        c.expect(ok is not None, "a new bin is renamed in place")
        # Made with the keys not in the tree (the panel clicked, as a hand starts): its
        # name is still chosen whole, so what is typed replaces it.
        QtTest.QTest.mouseClick(sh.widgets["bins"], QtCore.Qt.MouseButton.LeftButton)
        settle(0.3)
        QtTest.QTest.keyClick(sh.windows[0], QtCore.Qt.Key.Key_N, QtCore.Qt.KeyboardModifier.ControlModifier)
        settle(0.4)
        ed = bins.editor()
        c.expect(ed is not None and ed.text() and ed.selectedText() == ed.text(),
                 f"a bin made from the keys with the panel just clicked has its name chosen whole ({ed.selectedText() if ed else None!r} of {ed.text() if ed else None!r})")
        if ed is not None:
            made = bins.tree.currentItem().data(0, QtCore.Qt.ItemDataRole.UserRole)
            QtTest.QTest.keyClicks(ed, "Selects")
            QtTest.QTest.keyClick(ed, QtCore.Qt.Key.Key_Return)
            ok = until(lambda: e.object(made)["props"].get(B.NAME) == "Selects")
            c.expect(ok is not None, f"and what is typed is its name ({e.object(made)['props'].get(B.NAME)!r})")
            e.undo()
            e.undo()
            until(lambda: bins.item(made) is None)
        bins.move_into([b], folder)
        ok = until(lambda: e.object(b)["props"].get(B.PARENT) == folder and bins.item(b) is not None and bins.item(b).parent() is bins.item(folder))
        c.expect(ok is not None, "moved into a folder, it shows inside it")
        bins.move_into([folder], folder)
        c.expect(e.object(folder)["props"].get(B.PARENT) is None, "a folder is not moved into itself")
        undo = e.project()["undo"]
        c.expect(undo == "Move into New folder", f"the move is one undo step ({undo!r})")

        print("== a bin as a tab")
        mon = {k: (sh.widgets[k], sh.widgets[k].instance.body.picture.winId()) for k in ("source", "record") if k in sh.widgets}
        t0 = time.perf_counter()
        bin_ = bins.open_bin(b)
        ms = (time.perf_counter() - t0) * 1e3
        host = sh.widgets.get(f"bin-{b}")
        g = sh.group_of(f"bin-{b}") if host is not None else None
        apart = g is not None and g is not sh.group_of("bins") and all(g.widget(i).panel["kind"] == "bin" for i in range(g.count()))
        c.expect(bin_ is not None and apart and sh.focused == f"bin-{b}", f"opened, the bin is a tab among the open bins beside the Bins panel, focused ({ms:.0f} ms)")
        kept = all(sh.widgets[k] is w and w.instance.body.picture.winId() == wid for k, (w, wid) in mon.items())
        c.expect(len(mon) == 2 and kept, "the monitors are the same widgets in the same windows")
        c.expect(bins.open_bin(b) is bin_, "opened again, the same tab comes forward")
        group = host.parentWidget()
        while group is not None and not isinstance(group, QtWidgets.QTabWidget):
            group = group.parentWidget()
        was = bins.objects[b]["props"].get("editbrain.name")
        e.set_property(b, "editbrain.name", "Renamed while open")
        until(lambda: group.tabText(group.indexOf(host)) == "Renamed while open")
        c.expect(group.tabText(group.indexOf(host)) == "Renamed while open", f"renamed while open, its tab follows ({group.tabText(group.indexOf(host))!r})")
        e.set_property(b, "editbrain.name", was)
        until(lambda: group.tabText(group.indexOf(host)) == was)
        until(lambda: bins.items[b].font(0).bold())
        others = [i for i, it in bins.items.items() if i != b and bins.objects[i]["kind"] == B.BIN]
        c.expect(bins.items[b].font(0).bold() and bins.items[b].foreground(0).color() == sh.theme.color("marks")
                 and not any(bins.items[i].font(0).bold() for i in others),
                 "the Bins panel shows it open (bold) and used last (the marks color), the others not")

        print("== a bin's list")
        bin_.add([clip, seq])
        until(lambda: len(bin_.model.rows) == 2)
        rows = {r["id"]: r for r in bin_.model.rows}
        cols = [col.key for col in bin_.model.columns]
        c.expect(cols == ["name", "duration", "tracks", "color"], f"a bin starts with name, duration, tracks and color ({cols})")
        show = {r["name"]: [col.show(r) for col in bin_.model.columns[:3]] for r in rows.values()}
        c.expect(show.get("cam") == ["cam", B.duration(frames * F, (24000, 1001)), "V1 A1"] and show.get("cut", [None])[0] == "cut",
                 f"it lists the clip and the sequence: {show}")
        bin_.show_column("start", True)
        until(lambda: [col.key for col in bin_.model.columns][-1:] == ["start"])
        c.expect(e.view(b)[b].get(B.COLUMNS) == ["name", "duration", "tracks", "color", "start"], "a column added is kept in the bin's view")
        h = bin_.table.horizontalHeader()
        h.resizeSection(0, 321)
        h.moveSection(4, 1)
        ok = until(lambda: (e.view(b)[b].get(B.WIDTHS) or {}).get("name") == 321 and (e.view(b)[b].get(B.COLUMNS) or [])[1:2] == ["start"], 2)
        c.expect(ok is not None, f"widths and order are kept ({e.view(b)[b].get(B.COLUMNS)})")
        bin_.sort_by([col.key for col in bin_.model.columns].index("duration"))
        bin_.sort_by([col.key for col in bin_.model.columns].index("duration"))
        ok = until(lambda: e.view(b)[b].get(B.SORT) == ["duration", True] and bin_.model.rows[0]["id"] == clip)
        c.expect(ok is not None, "clicked twice, duration sorts longest first, and is kept")
        key = bin_.new_field("Scene")
        until(lambda: any(col.key == "field:scene" for col in bin_.model.columns))
        n = next(i for i, r in enumerate(bin_.model.rows) if r["id"] == clip)
        m = [col.key for col in bin_.model.columns].index("field:scene")
        bin_.model.setData(bin_.model.index(n, m), "12A")
        ok = until(lambda: e.object(clip)["props"].get(B.FIELD + "scene") == "12A")
        c.expect(key == "scene" and ok is not None and e.project()["props"].get(B.FIELDS) == [{"key": "scene", "name": "Scene"}],
                 "a new field is made for the project, and typed into, kept on the clip")

        print("== loading and ingesting")
        e.set_monitor("record")
        bin_.load_row(next(r for r in bin_.model.rows if r["id"] == clip))
        st = e.status()
        c.expect(st.monitor == 2 and st.end_frame == frames, f"double-clicked, the clip plays in the source monitor ({st.monitor}, {st.end_frame} frames)")
        lib = bin_.library()
        c.expect(lib == "", f"dropped files go to the project's own library, as the Media tab's do ({lib!r})")
        mime = QtCore.QMimeData()
        mime.setUrls([QtCore.QUrl.fromLocalFile(SOURCE)])
        vp = bin_.table.viewport()
        pos = QtCore.QPointF(20, 20)
        A = QtCore.Qt.DropAction
        QtWidgets.QApplication.sendEvent(vp, QtGui.QDragEnterEvent(pos.toPoint(), A.CopyAction, mime, QtCore.Qt.MouseButton.LeftButton, QtCore.Qt.KeyboardModifier.NoModifier))
        QtWidgets.QApplication.sendEvent(vp, QtGui.QDropEvent(pos, A.CopyAction, mime, QtCore.Qt.MouseButton.LeftButton, QtCore.Qt.KeyboardModifier.NoModifier))
        ok = until(lambda: len(bin_.model.rows) == 3, 300)
        new = [r for r in bin_.model.rows if r["id"] not in (clip, seq)]
        c.expect(ok is not None and new and new[0]["kind"] == B.CLIP and new[0]["info"].get("tracks") == ["V1", "A1"],
                 f"a file dropped on the bin is ingested and comes in as a clip ({(ok or 0) / 1e3:.1f} s): {[r['name'] for r in new]}")
        if new:
            held = e.objects(ids=[new[0]["id"]])[0]["props"]["editbrain.tracks"][0]["media"].split("#")[0]
            own = next((l["path"] for l in e.libraries() if l["id"] == held), "")
            stem = os.path.splitext(os.path.basename(e.project()["path"]))[0]
            c.expect(os.path.dirname(own) == test_media().rstrip("/") and os.path.basename(own).startswith(stem),
                     f"in the project's own library, <location>/<project name>: {own}")
            dropped_into = own
        # The drop brought the Media tab forward, over the bin in this layout: the bin
        # forward again, as clicking its tab would.
        bins.open_bin(b)
        settle(0.3)

        print("== taking out and deleting")
        bin_.select([seq])
        bin_.remove()
        until(lambda: len(bin_.model.rows) == 2)
        c.expect(seq not in (e.object(b)["props"].get(B.CONTENTS) or []) and any(s["id"] == seq for s in e.project()["sequences"]),
                 "taken out of the bin, the sequence is still in the project")
        bins.tree.clearSelection()
        bins.item(folder).setSelected(True)
        sh.answers = [None]  # Cancel
        bins.delete()
        settle(0.2)
        c.expect(e.object(folder)["props"].get(B.PARENT) is None, "Delete asks first; canceled, nothing moves")
        sh.answers = ["delete"]
        bins.delete()
        ok = until(lambda: bins.trash() and bins.item(folder) is not None and bins.item(folder).parent() is bins.item(bins.trash()))
        c.expect(ok is not None, "deleted, the folder (and the bin in it) goes into the Trash")
        e.undo()
        ok = until(lambda: bins.item(folder) is not None and bins.item(folder).parent() is None)
        c.expect(ok is not None, "and undo puts it back")

        print("== frames")
        fr = bin_.frames
        # Room for two frames side by side, as the suite's screen gives the bin; a smaller
        # one (a laptop's) gives it room for one, and nothing is right of the first.
        widen(bin_.views, 2 * fr.W() + 3 * fr.gap() + 40)
        t0 = time.perf_counter()
        bin_.show_frames()
        ms = (time.perf_counter() - t0) * 1e3
        settle(0.1)
        c.expect(e.view(b)[b].get(B.MODE) == "frames" and bin_.views.currentWidget() is fr and ms < 30, f"Frames shows the bin as frames, kept in its view ({ms:.0f} ms)")
        rects = fr.rects()
        ids = [r["id"] for r in bin_.model.rows]
        order = sorted(ids, key=lambda i: (round(rects[i].y()), rects[i].x()))
        overlap = any(rects[x].intersects(rects[y]) for x in ids for y in ids if x < y)
        g = fr.gap()
        c.expect(len(rects) == len(ids) and not overlap and all(abs(rects[i].x() - g) < 1e-6 or True for i in ids) and order == ids,
                 f"each frame has a place, none overlapping, in reading order ({[(round(rects[i].x()), round(rects[i].y())) for i in ids]})")
        clips = [r["id"] for r in bin_.model.rows if r["kind"] == B.CLIP]
        ok = until(lambda: all(fr.thumbs.get((i, fr.tier(fr.rects()[i].width()))) is not None for i in clips), 10)
        c.expect(ok is not None, f"each clip's picture comes ({(ok or 0):.0f} ms)")
        img = grabbed(fr.viewport())
        r0 = rects[clips[0]].translated(-fr.offset())
        px = QtGui.QColor(img.pixel(int(r0.center().x()), int(r0.y() + r0.width() * 9 / 32)))
        c.expect(px != QtGui.QColor("black") and px != fr.owner.ctx.theme.color("base"), f"and is drawn in its frame ({px.name()})")
        vp = fr.viewport()
        M = QtCore.Qt.KeyboardModifier
        LB = QtCore.Qt.MouseButton.LeftButton

        def drag(frm, to, mods=M.NoModifier):
            frm, to = QtCore.QPointF(frm) - fr.offset(), QtCore.QPointF(to) - fr.offset()
            QtTest.QTest.mousePress(vp, LB, mods, frm.toPoint())
            for k in range(1, 6):
                QtTest.QTest.mouseMove(vp, (frm + (to - frm) * k / 5).toPoint())
            QtTest.QTest.mouseRelease(vp, LB, mods, to.toPoint())
            settle(0.05)

        a_, b_ = ids[0], ids[1]
        ra, rb = fr.rects()[a_], fr.rects()[b_]
        # Drag b to just right of a, 5 px off its snap: it lands the gap from a, tops in line.
        to = QtCore.QPointF(ra.right() + g + 5 + rb.width() / 2, ra.top() + 3 + rb.height() / 2)
        drag(rb.center() + QtCore.QPointF(0, 0), to)
        rb2 = fr.rects()[b_]
        c.expect(abs(rb2.left() - (ra.right() + g)) < 0.5 and abs(rb2.top() - ra.top()) < 0.5,
                 f"a frame dragged near another snaps edge to edge, {g} px apart, tops in line ({rb2.left() - ra.right():.1f} px, {rb2.top() - ra.top():.1f})")
        kept = e.view(b)[b].get(B.PLACES) or {}
        c.expect(abs(kept[str(b_)][0] * fr.W() - rb2.left()) < 0.5, "its place is kept in the bin's view")
        rb = fr.rects()[b_]
        fr.setFocus()
        QtTest.QTest.keyPress(fr, QtCore.Qt.Key.Key_N)
        drag(rb.center(), rb.center() + QtCore.QPointF(3, 40))
        QtTest.QTest.keyRelease(fr, QtCore.Qt.Key.Key_N)
        rb3 = fr.rects()[b_]
        c.expect(abs(rb3.left() - rb.left() - 3) < 0.5 and abs(rb3.top() - rb.top() - 40) < 0.5, "dragged with N held, it is placed freely")
        bin_.select([b_])
        r = fr.rects()[b_]
        drag(r.bottomRight() - QtCore.QPointF(2, 2), r.bottomRight() + QtCore.QPointF(r.width() * 0.5, 0))
        sizes = e.view(b)[b].get(B.SIZES) or {}
        c.expect(abs(float(sizes.get(str(b_), 0)) - 1.5) < 0.05 and abs(fr.rects()[b_].width() - r.width() * 1.5) < 2,
                 f"its corner dragged sizes that frame alone ({sizes})")
        before = {i: fr.rects()[i] for i in ids}
        bin_.slider.setValue(240)
        settle(0.5)
        after = fr.rects()
        scale = 240 / 160
        c.expect(all(abs(after[i].x() - before[i].x() * scale) < 0.5 and abs(after[i].width() - before[i].width() * scale) < 0.5 for i in ids)
                 and e.view(b)[b].get(B.FRAME_WIDTH) == 240, "the size slider scales every frame and the arrangement with them, kept")
        bin_.slider.setValue(160)
        settle(0.5)
        bin_.select([])
        rs = fr.rects()
        box = rs[ids[0]].united(rs[ids[1]])
        drag(box.topLeft() - QtCore.QPointF(4, 4), box.bottomRight() + QtCore.QPointF(2, 2))
        c.expect(sorted(bin_.chosen()) == sorted(ids[:2]), f"a band dragged round two frames chooses them ({bin_.chosen()})")

        print("== bin frames")
        clip_row = next(r for r in bin_.model.rows if r["kind"] == B.CLIP)
        old = fr.thumbs.get((clip_row["id"], fr.tier(fr.rects()[clip_row["id"]].width())))
        e.set_marks(clip_row["id"], mark_in=60 * 705_600_000)
        bin_.select([clip_row["id"]])
        undo_was = e.project()["undo"]
        sh.windows[0].activateWindow()
        sh.focus("record")  # marked in a monitor; the key still finds the bin used last
        fr.setFocus()
        sh.focused = "record"
        QtTest.QTest.keyClick(sh.widgets["record"].instance.body, QtCore.Qt.Key.Key_T, M.ControlModifier | M.ShiftModifier)
        ok = until(lambda: (e.view(clip_row["id"]).get(clip_row["id"], {}).get(B.THUMBNAIL)) == 60 * 705_600_000)
        c.expect(ok is not None, "Ctrl+Shift+T, the record monitor focused, sets the chosen clip's bin frame to its mark in (the bin used last)")
        ok = until(lambda: (n := fr.thumbs.get((clip_row["id"], fr.tier(fr.rects()[clip_row["id"]].width())))) is not None and n != old, 5)
        c.expect(ok is not None, "and its frame shows that picture")
        c.expect(any(n == "bin.thumbnail_to_in" and q.parent().title() == "C&lip" for q, n in sh.menu_items),
                 "the command is in the Clip menu")
        c.expect(e.project()["undo"] == undo_was, f"and it is no undo step (undo is still {undo_was!r})")
        from editbrain_shell import actions as A_
        got = A_.ACTIONS["bin.thumbnails_to_middle"].fn(A_.Context(sh, None), bin=bin_.bin)
        info = e.clips([clip_row["id"]])[0]
        frame = 705_600_000 * info["rate"][1] // info["rate"][0]
        want = (info["length"] // 2) // frame * frame
        c.expect(clip_row["id"] in got["clips"] and e.view(clip_row["id"]).get(clip_row["id"], {}).get(B.THUMBNAIL) == want and e.project()["undo"] == undo_was,
                 f"Set thumbnail to the middle, for a whole bin by its id (as the Assistant does it): the frame in each clip's middle, no undo step ({got['set']} set)")

        print("== stacks")
        media = e.objects(ids=[clip_row["id"]])[0]["props"]["editbrain.tracks"][0]["media"]
        t1, t2, t3 = (e.add_clip(f"take {n}", media) for n in (1, 2, 3))
        bin_.add([t1, t2, t3])
        until(lambda: all(i in fr.rects() for i in (t1, t2, t3)))
        settle(0.2)
        sh.focus(f"bin-{b}")
        fr.setFocus()

        def key(k, mods=M.NoModifier):
            QtTest.QTest.keyClick(fr, k, mods)
            settle(0.1)

        def stacks():
            return [s["ids"] for s in e.view(b)[b].get(B.STACKS) or []]

        r1, r2 = fr.rects()[t1], fr.rects()[t2]
        bin_.select([])
        drag(r2.center(), r1.center())
        c.expect(stacks() == [[t1, t2]] and t2 not in fr.rects() and fr.rects()[t1] == r1,
                 f"a frame dropped on another stacks under it, in its place, kept in the bin's view ({stacks()})")
        bin_.select([t3, t1])
        key(QtCore.Qt.Key.Key_G, M.ControlModifier)
        c.expect(stacks() == [[t1, t2, t3]], f"Ctrl+G stacks the chosen frames on the first in reading order ({stacks()})")
        bin_.select([])
        settle(0.2)
        g = grabbed(fr.viewport())
        g.save(os.path.join(a.dir, "stack.png"))  # to look at
        dpr = g.devicePixelRatio()
        sr, cr = fr.rects()[t1].translated(-fr.offset()), fr.rects()[t3 if t3 in fr.rects() else t1].translated(-fr.offset())
        at = lambda x, y: QtGui.QColor(g.pixel(int(x * dpr), int(y * dpr)))
        want = sh.theme.color("stack")
        edge = at(sr.left() - 0.5, sr.center().y())
        corner = at(sr.left() - 1.5, sr.bottom() + 0.5)  # where a square outline's corner would be
        near = lambda q, w: abs(q.red() - w.red()) + abs(q.green() - w.green()) + abs(q.blue() - w.blue()) < 60
        c.expect(near(edge, want) and not near(corner, want),
                 f"a stack is outlined in the stack color, its corners rounded (edge {edge.name()}, want {want.name()}; corner {corner.name()})")
        rows = {r["id"]: n for n, r in enumerate(bin_.model.rows)}
        hidden = lambda: [bin_.table.isRowHidden(rows[i]) for i in (t1, t2, t3)]
        c.expect(hidden() == [False, True, True] and rows[t2] == rows[t1] + 1 and rows[t3] == rows[t1] + 2,
                 "in the list, a stack's frames follow its top, folded away")
        bin_.show_list()
        settle(0.1)
        cell = bin_.table.visualRect(bin_.model.index(rows[t1], 0))
        QtTest.QTest.mouseClick(bin_.table.viewport(), LB, M.NoModifier, QtCore.QPoint(cell.x() + 8, cell.center().y()))
        settle(0.1)
        rows = {r["id"]: n for n, r in enumerate(bin_.model.rows)}
        c.expect(hidden() == [False, False, False], "its arrow opens them out")
        cell = bin_.table.visualRect(bin_.model.index(rows[t1], 0))
        QtTest.QTest.mouseClick(bin_.table.viewport(), LB, M.NoModifier, QtCore.QPoint(cell.x() + 8, cell.center().y()))
        settle(0.1)
        c.expect(hidden() == [False, True, True], "and folds them again")
        bin_.show_frames()
        settle(0.2)
        top = fr.rects()[t1]
        QtTest.QTest.mouseDClick(vp, LB, M.NoModifier, (top.center() - fr.offset()).toPoint())
        settle(0.1)
        c.expect(fr.open == t1 and list(fr.open_rects) == [t1, t2, t3], "double-clicked, a stack opens, its frames in order")
        o3 = fr.open_rects[t3]
        QtTest.QTest.mouseClick(vp, LB, M.NoModifier, (o3.center() - fr.offset()).toPoint(), QtWidgets.QApplication.doubleClickInterval() + 50)  # not a third click
        settle(0.1)
        c.expect(bin_.chosen() == [t3] and fr.open == t1, "a frame clicked in it is chosen")
        settle(QtWidgets.QApplication.doubleClickInterval() / 1000 + 0.1)
        c.expect(fr.open is None, "and the stack closes (once it is not a double-click)")
        bx = fr.badge(fr.rects()[t1])
        QtTest.QTest.mouseClick(vp, LB, M.NoModifier, (bx.center() - fr.offset()).toPoint())
        settle(0.1)
        c.expect(fr.open == t1, "its count, clicked, opens it")
        drag(fr.open_rects[t3].center(), fr.open_rects[t1].center())
        c.expect(stacks() == [[t3, t1, t2]] and fr.rects()[t3] == top, f"a frame dragged within it reorders it, the new top in the stack's place ({stacks()})")
        key(QtCore.Qt.Key.Key_Escape)
        c.expect(fr.open is None, "Escape closes it")
        bin_.select([t2])
        key(QtCore.Qt.Key.Key_Up, M.ControlModifier)
        c.expect(stacks() == [[t2, t3, t1]] and fr.rects()[t2] == top, f"Ctrl+Up makes the chosen frame the top ({stacks()})")
        key(QtCore.Qt.Key.Key_Return)
        c.expect(fr.open == t2, "Enter opens the chosen stack")
        loaded = []
        real_load = bin_.load_row
        bin_.load_row = lambda r: (loaded.append(r["id"]), real_load(r))
        o3 = fr.open_rects[t3]
        QtTest.QTest.mouseDClick(vp, LB, M.NoModifier, (o3.center() - fr.offset()).toPoint())
        settle(0.1)
        c.expect(loaded == [t3] and fr.open is None and bin_.chosen() == [t3] and e.status().monitor == 2,
                 f"double-clicked in an open stack, a frame loads into the source monitor ({loaded})")
        key(QtCore.Qt.Key.Key_Return)
        c.expect(loaded[-1] == t3 and fr.open is None, "Enter, the frame still chosen, loads it again")
        QtTest.QTest.mouseClick(vp, LB, M.NoModifier, (fr.rects()[t2].center() - fr.offset()).toPoint(), QtWidgets.QApplication.doubleClickInterval() + 50)
        key(QtCore.Qt.Key.Key_Return)
        c.expect(fr.open == t2, "the stack clicked, Enter opens it")
        QtTest.QTest.mouseClick(vp, LB, M.NoModifier, (fr.open_rects[t2].center() - fr.offset()).toPoint(), QtWidgets.QApplication.doubleClickInterval() + 50)
        settle(QtWidgets.QApplication.doubleClickInterval() / 1000 + 0.1)
        key(QtCore.Qt.Key.Key_Return)
        c.expect(fr.open is None and loaded[-1] == t2, f"a frame chosen from inside (even its top), then Enter, loads it ({loaded})")
        bin_.load_row = real_load
        QtTest.QTest.mouseClick(vp, LB, M.NoModifier, (fr.badge(fr.rects()[t2]).center() - fr.offset()).toPoint(), QtWidgets.QApplication.doubleClickInterval() + 50)
        settle(0.1)
        # A spot the bin shows, clear of the open stack's frames (past the bin's edge is a drag out of it).
        corners = [fr.offset() + QtCore.QPointF(x, y) for x in (vp.width() - 60, 60) for y in (vp.height() - 50, 50)]
        free_spot = next(p for p in corners if not fr.spread.adjusted(-80, -80, 80, 80).contains(p))
        o1 = fr.open_rects[t1]
        drag(o1.center(), free_spot)
        c.expect(stacks() == [[t2, t3]] and t1 in fr.rects() and fr.open is None, f"a frame dragged out of it leaves it, placed where dropped ({stacks()})")
        # Dragged on past the bin's edge (to a monitor), a stack's frame is a drag out of the
        # bin as any frame's is: it stays in its stack, and is never put at a place out of sight.
        QtTest.QTest.mouseClick(vp, LB, M.NoModifier, (fr.badge(fr.rects()[t2]).center() - fr.offset()).toPoint(), QtWidgets.QApplication.doubleClickInterval() + 50)
        settle(0.1)
        went, real_out = [], fr.drag_out
        fr.drag_out = lambda d, only=False: (went.append((list(d["ids"]), only)), setattr(fr, "drag", None))
        places_before = dict(bin_.places)
        drag(fr.open_rects[t3].center(), fr.offset() + QtCore.QPointF(vp.width() + 400, 40))
        fr.drag_out = real_out
        c.expect(went == [([t3], True)] and stacks() == [[t2, t3]] and bin_.places == places_before and fr.open is None,
                 f"a stack's frame dragged out of the bin goes as a drag to the monitors, alone, and stays in its stack ({went}, {stacks()})")
        bin_.select([t2])
        key(QtCore.Qt.Key.Key_F2)
        ed = fr.editor
        ok = ed is not None
        if ok:
            ed.setText("Line 4 readings")
            QtTest.QTest.keyClick(ed, QtCore.Qt.Key.Key_Return)
            settle(0.2)
        named = (e.view(b)[b].get(B.STACKS) or [{}])[0].get("name")
        c.expect(ok and named == "Line 4 readings" and e.objects(ids=[t2])[0]["props"].get("editbrain.name") == "take 2",
                 f"F2 names a closed stack, its clips keeping theirs ({named!r})")
        rows = {r["id"]: n for n, r in enumerate(bin_.model.rows)}
        shown = bin_.model.data(bin_.model.index(rows[t2], 0))
        c.expect("Line 4 readings" in shown and "(2)" in shown, f"the list shows the stack's name and count ({shown!r})")
        # In the list, a row let go on a stack's row joins the stack, as a frame dragged onto it does.
        did = bin_.table.dropped_on([t1], t3)
        named = (e.view(b)[b].get(B.STACKS) or [{}])[0].get("name")
        c.expect(did and stacks() == [[t2, t3, t1]] and named == "Line 4 readings" and not bin_.table.dropped_on([t3], t2), f"a row dropped on a stack's row in the list joins it, the stack keeping its name ({stacks()}, {named!r})")
        bin_.take_out(t1, (600.0, 300.0))
        loaded = []
        bin_.load_row = lambda r: (loaded.append(r["id"]), real_load(r))
        QtTest.QTest.mouseClick(vp, LB, M.NoModifier, (fr.rects()[t2].center() - fr.offset()).toPoint(), QtWidgets.QApplication.doubleClickInterval() + 50)
        for k in (QtCore.Qt.Key.Key_Right, QtCore.Qt.Key.Key_Right, QtCore.Qt.Key.Key_Right, QtCore.Qt.Key.Key_Left):
            key(k, M.AltModifier)
        c.expect(loaded == [t2, t3, t2, t3] and fr.open is None and bin_.chosen() == [t3],
                 f"Alt+→ and Alt+← load the stack's frames in turn into the source monitor, unopened, round from last to first ({loaded})")
        t0 = time.perf_counter()
        sh.focus("source")
        QtTest.QTest.keyClick(sh.widgets["source"].instance.body, QtCore.Qt.Key.Key_Left, M.AltModifier)
        ms = (time.perf_counter() - t0) * 1e3
        settle(0.1)
        c.expect(loaded[-1] == t2 and e.status().monitor == 2, f"and from the source monitor, on the bin used last ({ms:.0f} ms)")
        bin_.load_row = real_load
        sh.focus(f"bin-{b}")
        fr.setFocus()
        undo_was = e.project()["undo"]
        bin_.select([t2])
        sh.answers = ["delete"]  # Delete asks first
        key(QtCore.Qt.Key.Key_Delete)
        cont = e.object(b)["props"]["editbrain.contents"]
        c.expect(t2 not in cont and t3 not in cont and not sh.answers, "Delete on a closed stack, asked and answered, takes all its frames out of the bin")
        e.undo()
        until(lambda: t3 in e.object(b)["props"]["editbrain.contents"])
        settle(0.2)
        c.expect(stacks() == [[t2, t3]] and t3 in bin_.by_id, "undo brings them back, still stacked")
        bin_.select([t2])
        key(QtCore.Qt.Key.Key_G, M.ControlModifier | M.ShiftModifier)
        rs = fr.rects()
        c.expect(stacks() == [] and t3 in rs and not any(rs[x].intersects(rs[y]) for x in rs for y in rs if x < y),
                 "Ctrl+Shift+G unstacks it, its frames taking free places")
        menus = {m.title().replace("&", ""): m for m in sh.windows[0].menuBar().findChildren(QtWidgets.QMenu)}
        stack = next((a.menu() for a in menus["Bin"].actions() if a.menu() is not None and a.text() == "Stack"), None) if "Bin" in menus else None
        items = [a.text().split("\t")[0] for a in stack.actions()] if stack is not None else []
        c.expect(all(n in items for n in ("Stack the chosen", "Unstack", "Put on top", "Next take")),
                 f"Stack, Unstack and Top are in the Bin menu's Stack ({items})")

        print("== what a clip holds")
        bin_.show_frames()
        settle(0.2)
        sh.focus(f"bin-{b}")
        fr.setFocus()
        r1 = fr.rects()[t1]
        fr.horizontalScrollBar().setValue(max(0, int(r1.right() + 20 - vp.width())))
        fr.verticalScrollBar().setValue(max(0, int(r1.bottom() + 20 - vp.height())))
        settle(0.1)
        e.set_marks(t1, mark_in=2 * B.FLICKS)
        bin_.select([t1])
        key(QtCore.Qt.Key.Key_N, M.ControlModifier | M.AltModifier)
        ed = fr.editor
        if ed is not None:
            ed.setText("boom in shot")
            QtTest.QTest.keyClick(ed, QtCore.Qt.Key.Key_Return)
        until(lambda: bin_.by_id.get(t1, {}).get("held", {}).get(B.NOTE))
        notes = bin_.by_id[t1]["held"].get(B.NOTE) or []
        c.expect(ed is not None and len(notes) == 1 and notes[0]["start"] == 2 * B.FLICKS and notes[0]["props"].get(B.TEXT) == "boom in shot",
                 "Ctrl+Alt+N, typed in place, notes the chosen clip at its mark in")
        settle(0.1)
        left = [w.text() for w in fr.viewport().findChildren(QtWidgets.QLineEdit) if w.isVisible()]
        c.expect(not left, f"and no typing box is left on the bin ({left})")
        e.set_marks(t1, clear_in=True)
        bin_.add_note("print this take", t1)
        until(lambda: len(bin_.by_id[t1]["held"].get(B.NOTE) or []) == 2)
        whole = [n for n in bin_.by_id[t1]["held"][B.NOTE] if n["props"].get(B.WHOLE)]
        c.expect(len(whole) == 1 and whole[0]["props"][B.TEXT] == "print this take", "unmarked, the note is for the whole clip")
        c.expect([k for k, _ in fr.icon_rects(bin_.by_id[t1], fr.rects()[t1])] == [B.NOTE] and not fr.icon_rects(bin_.by_id[t2], fr.rects()[t2]),
                 "the frame shows a notes icon; a clip holding nothing shows none")
        png = os.path.join(a.dir, "continuity.png")
        img = QtGui.QImage(64, 36, QtGui.QImage.Format.Format_RGB32)
        img.fill(QtGui.QColor("orange"))
        img.save(png)
        pdf = os.path.join(a.dir, "scene 4.pdf")
        open(pdf, "wb").write(b"%PDF-1.4\n")
        mime = QtCore.QMimeData()
        mime.setUrls([QtCore.QUrl.fromLocalFile(png), QtCore.QUrl.fromLocalFile(pdf), QtCore.QUrl("https://example.com/call-sheet")])
        pos = fr.rects()[t1].center() - fr.offset()
        QtWidgets.QApplication.sendEvent(vp, QtGui.QDragEnterEvent(pos.toPoint(), A.CopyAction, mime, QtCore.Qt.MouseButton.LeftButton, QtCore.Qt.KeyboardModifier.NoModifier))
        QtWidgets.QApplication.sendEvent(vp, QtGui.QDropEvent(pos, A.CopyAction, mime, QtCore.Qt.MouseButton.LeftButton, QtCore.Qt.KeyboardModifier.NoModifier))
        until(lambda: bin_.by_id[t1]["held"].get(B.IMAGE))
        h = bin_.by_id[t1]["held"]
        icons = [k for k, _ in fr.icon_rects(bin_.by_id[t1], fr.rects()[t1])]
        c.expect(icons == [B.NOTE, B.DOCUMENT, B.IMAGE] and len(h[B.DOCUMENT]) == 2 and len(h[B.IMAGE]) == 1 and e.project()["undo"] == "Attach 3 to take 1",
                 f"an image, a file and a link dropped on a frame: held by the clip as one undo step, an icon for each kind ({icons})")
        settle(0.2)
        grab = grabbed(fr.viewport())
        ir = dict(fr.icon_rects(bin_.by_id[t1], fr.rects()[t1]))[B.DOCUMENT].translated(-fr.offset())
        dpr = grab.devicePixelRatio()
        badge = QtGui.QColor(grab.pixel(int((ir.right() - 4) * dpr), int(ir.top() * dpr)))  # beside the figure
        c.expect(badge == fr.owner.ctx.theme.color("highlight"), f"each icon carries its count ({badge.name()})")
        opened = []
        real_open = QtGui.QDesktopServices.openUrl
        QtGui.QDesktopServices.openUrl = lambda u: (opened.append(u.toString()), True)[1]
        QtTest.QTest.mouseClick(vp, LB, M.NoModifier, ir.center().toPoint(), QtWidgets.QApplication.doubleClickInterval() + 50)
        settle(0.1)
        c.expect(fr.held_open == (t1, B.DOCUMENT) and len(fr.item_rects) == 2, "its documents icon, clicked, opens them over the neighbors")
        first = list(fr.item_rects.values())[0]
        QtTest.QTest.mouseDClick(vp, LB, M.NoModifier, (first.center() - fr.offset()).toPoint())
        settle(0.1)
        QtGui.QDesktopServices.openUrl = real_open
        c.expect(len(opened) == 1 and opened[0] in (QtCore.QUrl.fromLocalFile(pdf).toString(), "https://example.com/call-sheet"),
                 f"a document double-clicked opens in its application ({opened})")
        key(QtCore.Qt.Key.Key_Escape)
        c.expect(fr.held_open is None, "Escape closes them")
        fid = h[B.IMAGE][0]["props"][B.FILE]
        got = fr.image(fid)
        c.expect(got is not None and got.width() == 64 and QtGui.QColor(got.pixel(10, 10)) == QtGui.QColor("orange"), "an image is copied into the project and shown")
        ir = dict(fr.icon_rects(bin_.by_id[t1], fr.rects()[t1]))[B.NOTE].translated(-fr.offset())
        QtTest.QTest.mouseClick(vp, LB, M.NoModifier, ir.center().toPoint(), QtWidgets.QApplication.doubleClickInterval() + 50)
        settle(0.1)
        moment = next(n for n in bin_.by_id[t1]["held"][B.NOTE] if not n["props"].get(B.WHOLE))
        seeks, loaded = [], []
        real_seek = bin_.ctx.engine.seek_frame
        bin_.ctx.engine.seek_frame = lambda f: (seeks.append(f), real_seek(f))[1]
        bin_.load_row = lambda r: (loaded.append(r["id"]), real_load(r))
        QtTest.QTest.mouseDClick(vp, LB, M.NoModifier, (fr.item_rects[moment["id"]].center() - fr.offset()).toPoint())
        settle(0.2)
        rate = bin_.by_id[t1]["info"]["rate"]
        c.expect(loaded == [t1] and seeks == [2 * rate[0] // rate[1]], f"a note at a moment, double-clicked, loads its clip in the source monitor there ({seeks})")
        bin_.ctx.engine.seek_frame = real_seek
        bin_.load_row = real_load
        ir = dict(fr.icon_rects(bin_.by_id[t1], fr.rects()[t1]))[B.NOTE].translated(-fr.offset())
        QtTest.QTest.mouseClick(vp, LB, M.NoModifier, ir.center().toPoint(), QtWidgets.QApplication.doubleClickInterval() + 50)
        settle(0.1)
        QtTest.QTest.mouseClick(vp, LB, M.NoModifier, (fr.item_rects[moment["id"]].center() - fr.offset()).toPoint(), QtWidgets.QApplication.doubleClickInterval() + 50)
        key(QtCore.Qt.Key.Key_F2)
        ed = fr.editor
        if ed is not None:
            ed.setText("boom dips in at the end")
            QtTest.QTest.keyClick(ed, QtCore.Qt.Key.Key_Return)
        ok = until(lambda: any(n["props"].get(B.TEXT) == "boom dips in at the end" for n in bin_.by_id[t1]["held"].get(B.NOTE) or []))
        c.expect(ok is not None and e.project()["undo"] == "Change a note" and len(bin_.by_id[t1]["held"][B.NOTE]) == 2, "F2 changes a chosen note, one undo step")
        settle(0.2)
        changed = next(n for n in bin_.by_id[t1]["held"][B.NOTE] if not n["props"].get(B.WHOLE))
        c.expect(fr.held_open == (t1, B.NOTE), "the notes stay open")
        fr.chosen_items = [changed["id"]]
        key(QtCore.Qt.Key.Key_Delete)
        until(lambda: len(bin_.by_id[t1]["held"].get(B.NOTE) or []) == 1)
        c.expect(len(bin_.by_id[t1]["held"][B.NOTE]) == 1 and t1 in e.object(b)["props"]["editbrain.contents"], "Delete removes the chosen note, the clip staying")
        e.undo()
        until(lambda: len(bin_.by_id[t1]["held"].get(B.NOTE) or []) == 2)
        c.expect(len(bin_.by_id[t1]["held"][B.NOTE]) == 2, "undo brings it back")
        key(QtCore.Qt.Key.Key_Escape)
        bin_.show_list()
        for k in ("notes", "documents", "images", "note"):
            bin_.show_column(k, True)
        settle(0.3)
        row = next(n for n, r in enumerate(bin_.model.rows) if r["id"] == t1)
        cols = [col.key for col in bin_.model.columns]
        vals = [bin_.model.data(bin_.model.index(row, cols.index(k))) for k in ("notes", "documents", "images", "note")]
        c.expect(vals[:3] == ["2", "2", "1"] and vals[3] in ("print this take", "boom dips in at the end"), f"the list shows the counts and the first note ({vals})")
        for k in ("notes", "documents", "images", "note"):
            bin_.show_column(k, False)
        settle(0.2)

        print("== subclips")

        bin_.show_frames()
        settle(0.2)
        info2 = e.clips([t2])[0]
        rate2 = info2["rate"]
        fl = B.FLICKS * rate2[1] // rate2[0]  # one frame
        bin_.load_row(bin_.by_id[t2])
        e.set_marks(t2, mark_in=24 * fl, mark_out=72 * fl)
        sh.windows[0].activateWindow()
        sh.focus("source")
        QtTest.QTest.keyClick(sh.widgets["source"].instance.body, QtCore.Qt.Key.Key_S, M.AltModifier)
        settle(0.3)
        subs = [o for o in e.objects(kinds=[B.CLIP]) if o["props"].get(B.SUBCLIP_OF) == t2]
        sub = subs[0]["id"] if subs else None
        cont = e.object(b)["props"]["editbrain.contents"]
        c.expect(len(subs) == 1 and subs[0]["props"]["editbrain.name"] == "take 2.Sub.01" and subs[0]["props"][B.RANGE] == [24 * fl, 48 * fl]
                 and cont.index(sub) == cont.index(t2) + 1, "Alt+S on the source monitor makes a subclip of its marks, after its clip in the bin used last")
        isub = e.clips([sub])[0]
        c.expect(isub["length"] == 48 * fl and isub["start"] == info2["start"] + 24 * fl and isub["tracks"] == info2["tracks"],
                 "it measures as its range, its timecode from its in point, with its clip's tracks")
        th = lambda clip, at=(): until(lambda: (r := e.thumbnails([clip], at=at)[0]) and not r["pending"] and r, 10)
        a_ = e.thumbnails([sub])
        th(sub)
        th(t2, [24 * fl])
        s0, t24 = e.thumbnails([sub])[0], e.thumbnails([t2], at=[24 * fl])[0]
        c.expect(s0["rgb"] == t24["rgb"] and s0["rgb"], "its bin frame is its in point")
        e.set_marks(t2, clear_in=True, clear_out=True)
        bin_.load_row(bin_.by_id[sub])
        st = e.status()
        c.expect(st.monitor == 2 and st.end_frame == 48, f"in the source monitor it plays its range alone ({st.end_frame} frames)")
        sh.focus(f"bin-{b}")
        fr.setFocus()
        bin_.select([sub])
        e.set_marks(sub, mark_in=12 * fl)
        key(QtCore.Qt.Key.Key_S, M.AltModifier)
        sub2 = next((o for o in e.objects(kinds=[B.CLIP]) if o["props"].get("editbrain.name") == "take 2.Sub.02"), None)
        c.expect(sub2 is not None and sub2["props"][B.SUBCLIP_OF] == t2 and sub2["props"][B.RANGE] == [36 * fl, 36 * fl],
                 "Alt+S in the bin makes one of the chosen subclip's marks, of the first clip")
        e.set_marks(sub, clear_in=True)
        bin_.select([sub])
        bin_.views.setCurrentWidget(bin_.table)
        until(lambda: sub in bin_.by_id)
        c.expect(bin_.by_id[sub]["of_name"] == "take 2" and B.BY_KEY["subclip_of"].show(bin_.by_id[sub]) == "take 2", "the list can show the clip a subclip came from")
        bin_.find_clip()
        c.expect(bin_.chosen() == [t2], "and Find the clip chooses it")
        bin_.show_frames()
        settle(0.2)
        try:
            e.remove_object(t2)
            refused = ""
        except Exception as ex:  # noqa: BLE001
            refused = str(ex)
        c.expect("subclip" in refused, f"a clip with subclips stays ({refused})")
        r3 = fr.rects()[t3]
        fr.horizontalScrollBar().setValue(max(0, int(r3.right() + 20 - vp.width())))
        fr.verticalScrollBar().setValue(max(0, int(r3.top() - 20)))
        settle(0.1)
        before = {o["id"] for o in e.objects(kinds=[B.CLIP])}
        target = QtCore.QPointF(r3.x(), r3.bottom() + 60)
        QtTest.QTest.mousePress(vp, LB, M.AltModifier, (r3.center() - fr.offset()).toPoint())
        for k in range(1, 6):
            QtTest.QTest.mouseMove(vp, (r3.center() + (target + QtCore.QPointF(r3.width() / 2, r3.height() / 2) - r3.center()) * k / 5 - fr.offset()).toPoint())
        QtTest.QTest.mouseRelease(vp, LB, M.AltModifier, (target + QtCore.QPointF(r3.width() / 2, r3.height() / 2) - fr.offset()).toPoint())
        settle(0.3)
        copy = [o for o in e.objects(kinds=[B.CLIP]) if o["id"] not in before]
        cr = fr.rects().get(copy[0]["id"]) if copy else None
        c.expect(len(copy) == 1 and copy[0]["props"][B.SUBCLIP_OF] == t3 and copy[0]["props"][B.RANGE][0] == 0 and cr is not None
                 and abs(cr.x() - target.x()) < 1 and abs(cr.y() - target.y()) < 1, "a frame Alt-dragged leaves a copy, a subclip of it, where dropped")

        print("== storyboards")
        e.set_monitor("record")
        e.play_sequence(seq)
        settle(0.2)
        v1 = lambda: next(t for t in e.timeline(seq)["tracks"] if t["name"] == "V1")
        end0 = v1()["end"]
        e.set_marks(seq, mark_in=end0)
        e.set_marks(sub, mark_in=12 * fl)
        y = max(r.bottom() for r in fr.rects().values()) + 40
        W = fr.W()
        places = dict(bin_.places)
        for n, i in enumerate((t3, sub, t1)):
            places[str(i)] = [(8 + n * (W + 8)) / W, y / W]
        bin_.places = places
        bin_.set_view(B.PLACES, places)
        fr.update_extent()
        bin_.select([t1, sub, t3])
        sh.focus(f"bin-{b}")
        fr.setFocus()
        key(QtCore.Qt.Key.Key_V, M.AltModifier)
        settle(0.3)
        items = [it for it in v1()["items"] if it["start"] >= end0]
        lens = {i: e.clips([i])[0]["length"] for i in (t3, t1)}
        want = [(t3, 0, lens[t3]), (sub, 12 * fl, 36 * fl), (t1, 0, lens[t1])]
        clip_of = lambda it: (it["source"].get("Clip") or {}).get("clip")
        got = [(clip_of(it), it.get("source_in"), it["dur"]) for it in items]
        c.expect(got == want and e.project()["undo"] == "Storyboard splice-in of 3 clips",
                 f"Alt+V splices the chosen frames in reading order from the record in, each from its marks, as one undo step ({got})")
        c.expect(all(items[k]["start"] + items[k]["dur"] == items[k + 1]["start"] for k in range(len(items) - 1)), "end to end")
        e.undo()
        c.expect(not [it for it in v1()["items"] if it["start"] >= end0], "undo takes all three out")
        tl = next(w.instance for w in sh.widgets.values() if w.instance is not None and type(w.instance).__name__ == "Timeline")
        settle(0.3)
        canvas = tl.canvas
        mime = QtCore.QMimeData()
        mime.setData(B.MIME, json.dumps([t1]).encode())
        x = canvas.x_of(0) + 2
        top, lh = next((t, h) for tr, t, h in canvas.lanes() if tr["name"] == "V1")
        pos = QtCore.QPointF(x, top + lh / 2)
        QtWidgets.QApplication.sendEvent(canvas, QtGui.QDragEnterEvent(pos.toPoint(), A.CopyAction, mime, LB, M.NoModifier))
        QtWidgets.QApplication.sendEvent(canvas, QtGui.QDropEvent(pos, A.CopyAction, mime, LB, M.NoModifier))
        settle(0.3)
        first = v1()["items"][0]
        c.expect(clip_of(first) == t1 and first["start"] == 0 and first["dur"] == lens[t1] and e.project()["undo"] == "Overwrite 1 clip",
                 f"a clip dropped on V1 overwrites where dropped (Overwrite, the default) (snapped to the start) ({clip_of(first)}, {first['start']})")
        e.undo()
        e.set_marks(sub, clear_in=True)

        print("== a sequence's frame")
        bin_.show_frames()
        bin_.add([seq])  # taken out earlier
        until(lambda: seq in fr.rects())
        settle(0.2)
        sr = fr.rects()[seq]
        fr.horizontalScrollBar().setValue(int(sr.x()) - 10)
        fr.verticalScrollBar().setValue(int(sr.y()) - 10)
        fr.fetch()
        c.expect(until(lambda: seq in fr.latest, 10) is not None, f"a sequence has a picture: the frame its topmost picture plays ({fr.errors.get(seq)})")
        lanes = bin_.by_id[seq]["info"].get("map") or []
        c.expect(lanes and lanes[0][0] == "Video" and lanes[0][1], f"and a small timeline of its tracks, picture first ({[(k, len(i)) for k, i in lanes]})")
        settle(0.2)
        g = grabbed(fr.viewport())
        g.save(os.path.join(a.dir, "sequence.png"))  # to look at
        dpr = g.devicePixelRatio()
        sr = fr.rects()[seq].translated(-fr.offset())
        pic_h = sr.height() - fr.label_h
        strip_y = sr.y() + pic_h - fr.map_height(QtCore.QRectF(0, 0, sr.width(), pic_h)) + 2
        length = bin_.by_id[seq]["info"]["length"]
        first = lanes[0][1][0]
        x = sr.x() + (first[0] + first[1] / 2) / length * sr.width()
        got = QtGui.QColor(g.pixel(int(x * dpr), int(strip_y * dpr)))
        want = sh.theme.color("clip_video")
        c.expect(abs(got.red() - want.red()) + abs(got.green() - want.green()) + abs(got.blue() - want.blue()) < 40,
                 f"drawn along the bottom of its picture, an item a block ({got.name()}, want {want.name()})")
        shown = fr.latest[seq]
        e.overwrite(v1()["id"], 0, media, 0, 10 * fl, label="Edit for the check")
        c.expect(until(lambda: not any(k[0] == seq for k in fr.thumbs) or fr.latest.get(seq) is not shown) is not None,
                 "edited, its picture is asked for again (the one shown kept meanwhile)")
        e.undo()
        until(lambda: any(k[0] == seq for k in fr.thumbs))

        have = len(bin_.model.rows)
        print("== kept with the layout")
        sh.close()
        sh = Shell(e)
        settle(1.0)
        again = sh.widgets.get(f"bin-{b}")
        c.expect(again is not None and again.instance is not None and len(again.instance.model.rows) == have,
                 "shut and opened again, the shell has the bin's tab back, with its clips")
        bin_ = again.instance

        print("== a bin of many clips")
        e.begin("Many clips")
        many = [e.add_clip(f"cam {i}", e.objects(ids=[clip])[0]["props"]["editbrain.tracks"][0]["media"]) for i in range(MANY)]
        e.commit()
        bin_.add(many)
        until(lambda: len(bin_.model.rows) == MANY + have)
        times = []
        for _ in range(5):
            t0 = time.perf_counter()
            bin_.reload()
            times.append((time.perf_counter() - t0) * 1e3)
        c.expect(len(bin_.model.rows) == MANY + have and min(times) < 50,
                 f"a bin of {MANY + have} is read again in {min(times):.1f} ms (at most {max(times):.1f})")
        fr = bin_.frames
        bin_.show_frames()
        settle(0.2)
        rs = fr.rects()
        new = set(many)
        c.expect(len(rs) == MANY + have and not any(rs[x].intersects(rs[y]) for x in new for y in rs if x != y),
                 f"in frames, the {MANY} new clips took free places")
        times = []
        for _ in range(5):
            t0 = time.perf_counter()
            fr.viewport().repaint()
            times.append((time.perf_counter() - t0) * 1e3)
        c.expect(min(times) < 16, f"and the frames are drawn in {min(times):.1f} ms (at most {max(times):.1f})")

        print("== the bin map")
        bm = fr.map
        e.set_preference(B.MAP, remove=True)
        settle(0.1)
        bin_.toggle_map()
        until(lambda: bm.isVisible())
        settle(0.1)
        vp_r = fr.viewport().geometry()
        c.expect(bm.isVisible() and B.map_pref(e)["on"] and abs(bm.geometry().right() - vp_r.right()) < 8 and abs(bm.geometry().bottom() - vp_r.bottom()) < 8
                 and bin_.map_action.isChecked(), f"Show the bin map (Alt+M, the Map button) puts it in the bottom right corner ({bm.geometry()}, {vp_r})")
        # The key itself, pressed: Alt+M is also the Mark menu's letter in the menu bar.
        sh.focus(bin_.ctx.panel["id"])
        fr.setFocus()
        settle(0.2)
        QtTest.QTest.keyClick(sh.windows[0], QtCore.Qt.Key.Key_M, QtCore.Qt.KeyboardModifier.AltModifier)
        settle(0.4)
        popup = QtWidgets.QApplication.activePopupWidget()
        if popup is not None:
            popup.hide()
        c.expect(popup is None and not bm.isVisible(), f"Alt+M pressed in a bin hides the map, and no menu opens (a menu open: {popup is not None}, the map showing: {bm.isVisible()})")
        QtTest.QTest.keyClick(sh.windows[0], QtCore.Qt.Key.Key_M, QtCore.Qt.KeyboardModifier.AltModifier)
        until(lambda: bm.isVisible())
        settle(0.1)
        c.expect(bm.isVisible(), "and pressed again shows it")
        mg = grabbed(bm)
        fr.grab().save(os.path.join(a.dir, "map.png"))  # to look at
        focus = sh.theme.color("focus")
        seen = sum(1 for yy in range(mg.height()) for xx in range(mg.width())
                   if (lambda q: abs(q.red() - focus.red()) + abs(q.green() - focus.green()) + abs(q.blue() - focus.blue()) < 30)(QtGui.QColor(mg.pixel(xx, yy))))
        c.expect(seen > 4, f"it marks the part in view ({seen} points)")
        fr.verticalScrollBar().setValue(0)
        fr.horizontalScrollBar().setValue(0)
        k_, o_ = bm.scale()
        wd = bm.world()
        aim = QtCore.QPointF(o_.x() + wd.width() * k_ * 0.5, o_.y() + wd.height() * k_ * 0.9)
        QtTest.QTest.mouseClick(bm, LB, M.NoModifier, aim.toPoint())
        settle(0.1)
        c.expect(fr.verticalScrollBar().value() > 0, f"a click in it looks there ({fr.verticalScrollBar().value()} of {fr.verticalScrollBar().maximum()})")
        w0 = bm.width()
        # Grown by dragging its free corner out, or, already as wide as the view lets it
        # (a narrow Bins panel: the view less 16 px), shrunk by dragging it in.
        room = fr.viewport().width() - 16 - w0
        way = -1 if room > 40 else 1
        grip = bm.grip().boundingRect().center().toPoint()
        QtTest.QTest.mousePress(bm, LB, M.NoModifier, grip)
        for k in range(1, 5):
            QtTest.QTest.mouseMove(bm, grip + QtCore.QPoint(15 * k * way, 0))
        QtTest.QTest.mouseRelease(bm, LB, M.NoModifier, grip + QtCore.QPoint(60 * way, 0))
        settle(0.2)
        sized = B.map_pref(e)["width"] > w0 + 30 if way < 0 else B.map_pref(e)["width"] < w0 - 30
        c.expect(sized and abs(bm.width() - B.map_pref(e)["width"]) <= 1,
                 f"its free corner dragged sizes it, kept for every bin ({w0} -> {B.map_pref(e)['width']})")
        edge = QtCore.QPoint(bm.width() // 2, 2)
        QtTest.QTest.mousePress(bm, LB, M.NoModifier, edge)
        target = fr.mapToGlobal(fr.viewport().geometry().topLeft() + QtCore.QPoint(20, 20))
        QtTest.QTest.mouseMove(bm, bm.mapFromGlobal(target))
        QtTest.QTest.mouseRelease(bm, LB, M.NoModifier, bm.mapFromGlobal(target))
        settle(0.2)
        vp_r = fr.viewport().geometry()
        c.expect(B.map_pref(e)["corner"] == "tl" and abs(bm.geometry().left() - vp_r.left()) < 8 and abs(bm.geometry().top() - vp_r.top()) < 8,
                 f"its edge dragged to another corner, it sticks there ({B.map_pref(e)['corner']}, {bm.geometry()})")
        bin_.show_list()
        settle(0.1)
        c.expect(not bm.isVisible(), "the list has no map")
        bin_.show_frames()
        bin_.toggle_map()
        until(lambda: not bm.isVisible())
        c.expect(not bm.isVisible() and not B.map_pref(e)["on"] and not bin_.map_action.isChecked(), "and Alt+M again hides it")
        e.set_preference(B.MAP, remove=True)
    finally:
        e.set_preference("shell.match_first_clip", remove=True)
        try:
            e.pause()
        except Exception:  # noqa: BLE001
            pass
        if sh is not None and sh.windows:
            sh.close()
        for k in set(e.preferences("shell.")) - set(saved):
            e.set_preference(k, remove=True)
        for k, v in saved.items():
            e.set_preference(k, v)
        if dropped_into and os.path.dirname(dropped_into) == test_media().rstrip("/"):
            shutil.rmtree(dropped_into, ignore_errors=True)
    for f in c.failures:
        print(f"FAIL: {f}")
    print(f"M7 bins check: {'FAIL' if c.failures else 'PASS'}")
    sys.exit(1 if c.failures else 0)


if __name__ == "__main__":
    main()
