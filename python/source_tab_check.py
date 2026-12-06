"""The timeline's Source tab, and clips and sequences dropped onto a monitor.

    .venv/bin/python python/source_tab_check.py --dir /tmp/srctab

The shell check's sequence ("cut", the camera file on V1 and A1) in the record monitor,
and a second, "selects", of two pieces on V1, A1 and A2.
- No tabs while the source monitor holds no sequence.
- The selects dropped onto the source monitor: they load there; the Record and Source
  tabs appear, named for their sequences, the timeline still on Record.
- Source clicked: the timeline shows the selects (three tracks), the source monitor
  active, its ruler edged; under 150 ms. The ruler moves the source playhead; Mark in
  here marks the selects. A click on an item, a new track and a drop are refused, said,
  nothing changed. Splice-in from the menu still cuts into the record sequence.
- Record clicked: the record sequence again, as it was left, record active; Source again
  where it was left.
- A clip into the source monitor: the tabs go, the timeline back on Record.
- A clip dropped onto the record monitor: refused, said, the record sequence kept.
- The record monitor's sequence deleted while the source monitor is active: the timeline
  and the record monitor are emptied, and nothing asks for it again.
- A start on another project than the one the layout was kept on: that one's bin tabs
  are not opened; the project's own, kept, are.
"""

import argparse
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
from editbrain.client import Engine  # noqa: E402
from editbrain_shell import layout as L  # noqa: E402
from m7_shell_check import Check, F, LAYOUT, cut  # noqa: E402

OBJECTS_MIME = "application/x-editbrain-objects"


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
    saved = e.preferences("shell.")
    sh = None
    try:
        seq, clip = cut(e, a.dir)
        sel = e.add_sequence("selects", (24000, 1001))
        e.add_track(sel, "video", "V1")
        e.add_track(sel, "audio", "A1")
        e.add_track(sel, "audio", "A2")
        e.edit_source("overwrite", sel, clip, ["V1", "A1"], 500 * F, 48 * F, 0)
        e.edit_source("overwrite", sel, clip, ["V1", "A1"], 900 * F, 24 * F, 48 * F)

        app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
        dark(app)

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
        tips = []
        was_ctx_tip = tl.ctx.tip
        tl.ctx.tip = lambda text, w=None: (tips.append(text), was_ctx_tip(text, w))

        def mon(n):
            return next(m for m in e.status().monitors if m.monitor == n)

        def monitor_panel(role):
            return next(h.instance for h in sh.widgets.values() if h.panel["kind"] == "monitor" and h.instance is not None and h.instance.role == role)

        def drop(role, ids):
            body = monitor_panel(role).body
            md = QtCore.QMimeData()
            md.setData(OBJECTS_MIME, json.dumps(ids).encode())
            at = QtCore.QPointF(body.width() / 2, body.height() / 2)
            ev = QtGui.QDropEvent(at, QtCore.Qt.DropAction.CopyAction, md, QtCore.Qt.MouseButton.LeftButton, QtCore.Qt.KeyboardModifier.NoModifier)
            enter = QtGui.QDragEnterEvent(at.toPoint(), QtCore.Qt.DropAction.CopyAction, md, QtCore.Qt.MouseButton.LeftButton, QtCore.Qt.KeyboardModifier.NoModifier)
            body.dragEnterEvent(enter)
            took = enter.isAccepted()
            body.dropEvent(ev)
            return took

        def track_names():
            return sorted(t["name"] for t in tl.tracks)

        print("== no tabs")
        c.expect(tl.tabs.isHidden() and tl.side == "record", f"no tabs with nothing in the source monitor ({tl.tabs.isHidden()}, {tl.side})")

        print("== a sequence dropped onto the source monitor")
        took = drop("source", [sel])
        ok = until(lambda: mon(2).sequence == sel and not tl.tabs.isHidden())
        c.expect(took and ok, f"the selects load there, the tabs appear ({took}, {mon(2).sequence}, {tl.tabs.isHidden()})")
        texts = [tl.tabs.tabText(i) for i in range(tl.tabs.count())]
        c.expect(texts == ["Record · cut", "Source · selects"], f"named for their sequences ({texts})")
        c.expect(tl.side == "record" and tl.sequence == seq, f"the timeline still on Record ({tl.side})")
        rec_view = (tl.left, tl.fpp)

        print("== the Source tab")
        t0 = time.perf_counter()
        tl.tabs.tabBarClicked.emit(1)
        ms = (time.perf_counter() - t0) * 1e3
        ok = until(lambda: mon(2).active)
        c.expect(tl.side == "source" and tl.sequence == sel and track_names() == ["A1", "A2", "V1"] and ms < 150,
                 f"the selects shown, three tracks ({track_names()}, {ms:.0f} ms)")
        c.expect(ok and tl.tabs.currentIndex() == 1, f"the source monitor active ({mon(2).active})")
        c.expect(A.ACTIONS["timeline.show_source"] and type(tl).menu_checked(sh, "timeline.show_source") is True, "Timeline ▸ Show ▸ The source sequence ticked")
        tl.seek_to(30 * F)
        ok = until(lambda: mon(2).frame == 30)
        c.expect(ok and mon(1).sequence == seq, f"the ruler moves the source playhead ({mon(2).frame})")
        A.run(A.Context(sh, sh.focused_panel()), {"action": "timeline.mark_in_here", "args": {"at": 24 * F}})
        settle(0.2)
        c.expect(e.marks(sel)[0] == 24 * F, f"Mark in here marks the selects ({e.marks(sel)})")

        print("== nothing changes there")
        before = json.dumps(e.timeline(sel)["tracks"], sort_keys=True)
        track, top, lh = next(x for x in tl.canvas.lanes() if x[0]["name"] == "V1")
        it = track["items"][0]
        pos = QtCore.QPointF(tl.canvas.x_of(it["start"] + it["dur"] // 2), top + lh / 2)
        tips.clear()
        press = QtGui.QMouseEvent(QtCore.QEvent.Type.MouseButtonPress, pos, pos, QtCore.Qt.MouseButton.LeftButton,
                                  QtCore.Qt.MouseButton.LeftButton, QtCore.Qt.KeyboardModifier.NoModifier)
        tl.canvas.mousePressEvent(press)
        c.expect(not tl.selected and tl.canvas.held is None and tips and "load it in the record monitor" in tips[-1], f"a click on an item refused, said ({tips[-1:] or tips})")
        said.clear()
        A.run(A.Context(sh, sh.focused_panel()), "timeline.new_video_track")
        settle(0.2)
        c.expect(said and "load it in the record monitor" in said[-1], f"a new track refused, said ({said[-1:]})")
        md = QtCore.QMimeData()
        md.setData(OBJECTS_MIME, json.dumps([clip]).encode())
        enter = QtGui.QDragEnterEvent(pos.toPoint(), QtCore.Qt.DropAction.CopyAction, md, QtCore.Qt.MouseButton.LeftButton, QtCore.Qt.KeyboardModifier.NoModifier)
        enter.ignore()
        tl.canvas.dragEnterEvent(enter)
        c.expect(not enter.isAccepted(), "a clip dragged onto it not taken")
        c.expect(json.dumps(e.timeline(sel)["tracks"], sort_keys=True) == before, "the selects as they were")
        e.set_marks(sel, mark_in=24 * F, mark_out=60 * F)
        e.set_marks(seq, mark_in=200 * F)
        A.run(A.Context(sh, sh.focused_panel()), "editbrain.splice_in")
        settle(0.3)
        v = [(i["start"] // F, i["dur"] // F) for t in e.timeline(seq)["tracks"] if t["kind"] == "Video" for i in t["items"]]
        c.expect(v[1:3] == [(200, 24), (224, 12)], f"splice-in still cuts into the record sequence ({v})")
        e.undo()
        settle(0.3)
        src_view = (tl.left, tl.fpp)

        print("== back to Record")
        t0 = time.perf_counter()
        tl.tabs.tabBarClicked.emit(0)
        ms = (time.perf_counter() - t0) * 1e3
        ok = until(lambda: mon(1).active)
        c.expect(tl.side == "record" and tl.sequence == seq and ok and ms < 150, f"the record sequence again, record active ({ms:.0f} ms)")
        c.expect((tl.left, tl.fpp) == rec_view, f"as it was left ({(tl.left, tl.fpp)} vs {rec_view})")
        A.run(A.Context(sh, sh.focused_panel()), "timeline.show_source")
        settle(0.2)
        c.expect(tl.side == "source" and (tl.left, tl.fpp) == src_view, "Show the source sequence: Source again, where it was left")

        print("== a clip in the source monitor")
        took = drop("source", [clip])
        ok = until(lambda: mon(2).clip == clip and tl.tabs.isHidden())
        c.expect(took and ok and tl.side == "record" and tl.sequence == seq, f"the tabs go, back on Record ({tl.side}, {tl.tabs.isHidden()})")

        print("== a clip onto the record monitor")
        tips.clear()
        mp = monitor_panel("record")
        was_tip = mp.ctx.tip
        mp.ctx.tip = lambda text, w=None: (tips.append(text), was_tip(text, w))
        drop("record", [clip])
        settle(0.3)
        c.expect(mon(1).sequence == seq and tips and "source monitor" in tips[-1], f"refused, said, the record sequence kept ({tips[-1:]})")

        print("== the record monitor's sequence deleted while the source monitor is active")
        e.set_monitor("source")
        until(lambda: mon(2).active)
        said.clear()
        e.remove_sequence(seq)
        ok = until(lambda: tl.sequence == 0 and sh.monitor_states["record"].sequence == 0)
        settle(0.5)
        c.expect(ok and not tl.tracks, f"the timeline and the record monitor are emptied ({tl.sequence}, {sh.monitor_states['record'].sequence})")
        c.expect(not any("no object" in x for x in said), f"and nothing asks for it again ({[x for x in said if 'no object' in x][:1]})")

        print("== a start on another project than the layout's")
        b1 = e.add_object("editbrain.bin", {"editbrain.name": "theirs", "editbrain.contents": [clip]})
        until(lambda: b1 in sh.widgets["bins"].instance.objects)
        sh.widgets["bins"].instance.open_bin(b1)
        ok = until(lambda: f"bin-{b1}" in sh.widgets)
        sh.save(force=True)
        kept = e.preferences(LAYOUT).get(LAYOUT)
        c.expect(ok and f"bin-{b1}" in json.dumps(kept), "a bin open in a tab, kept in the layout")
        sh.quit()
        sh = None
        e.set_preference(LAYOUT, kept)  # as it was left: quitting keeps it too
        e.close_project()
        other = os.path.join(a.dir, "another.ebp")
        for ext in ("", "-wal", "-shm"):
            if os.path.exists(other + ext):
                os.remove(other + ext)
        e.open_project(other)
        b2 = e.add_object("editbrain.bin", {"editbrain.name": "mine", "editbrain.contents": []})
        sh = Shell(e)
        settle(1.5)
        c.expect(f"bin-{b1}" not in sh.widgets, f"the other project's bin is not opened here ({[w for w in sh.widgets if w.startswith('bin-')]})")
        until(lambda: b2 in sh.widgets["bins"].instance.objects)
        sh.widgets["bins"].instance.open_bin(b2)
        ok = until(lambda: f"bin-{b2}" in sh.widgets)
        sh.save(force=True)
        sh.quit()
        sh = Shell(e)
        settle(1.5)
        c.expect(ok and f"bin-{b2}" in sh.widgets, "its own bin, open when it was left, is open again")
    finally:
        if sh is not None:
            sh.quit()
        if LAYOUT in saved:
            e.set_preference(LAYOUT, saved[LAYOUT])
        else:
            e.set_preference(LAYOUT, remove=True)
        e.close_project()
    print(f"Source tab check: {'PASS' if not c.failures else 'FAIL'}")
    sys.exit(1 if c.failures else 0)


if __name__ == "__main__":
    main()
