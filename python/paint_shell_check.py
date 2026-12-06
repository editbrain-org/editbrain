"""Painting in the shell (docs/compositing-audio-spec.md, step 8).

    .venv/bin/python python/paint_shell_check.py --dir /tmp/paint-shell

The shell in this process, the keying clip (key_check's sequence) in the record monitor:
- Paint on the monitor: the paint tools in the record monitor's header; the Inspector's
  Paint section says there are no strokes.
- Clone through the mouse: Alt-click the subject, then drag over the screen: the subject
  copied there, the stroke on that frame only.
- Color with Shift: on the whole item, in the brush's color.
- [ and ] change the brush's size (the brush kept as it was after).
- The Inspector lists the two strokes; Extend to here stretches the clone's frames to the
  frame shown; Ctrl-click both and Group; the group set to follow a tracker's track.
- The paint drawer: no brush button on a track with nothing painted; V1's opens it (the
  group's bracket over two bars); a bar's end dragged 5 frames on, then near the playhead
  (it catches there); the group's name dragged 3 frames back (the whole item's stroke
  stays); a click chooses a stroke and the Inspector follows, and the other way; Delete.
- Esc puts the tools away.
"""

import argparse
import os
import sys
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
import check_media as CM  # noqa: E402
from editbrain.client import Engine  # noqa: E402
from editbrain_shell import layout as L  # noqa: E402
from m7_shell_check import Check, LAYOUT  # noqa: E402
from key_check import key_sequence, W, H  # noqa: E402

FLICKS = 705600000


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--socket")
    a = ap.parse_args()
    os.makedirs(a.dir, exist_ok=True)
    from PySide6 import QtCore, QtGui, QtWidgets
    from editbrain_shell.__main__ import dark
    from editbrain_shell.shell import Shell
    from editbrain_shell import actions as A
    from editbrain_shell import painting as PT
    from editbrain_shell import transforming as T
    c = Check()
    e = Engine(a.socket)
    prefs_back = CM.preferences_kept(e, "shell.match_first_clip")  # put back at the end
    e.set_preference("shell.match_first_clip", "keep")
    brush_was = e.preferences(PT.BRUSH).get(PT.BRUSH)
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

    def run(name, **args):
        act = A.ACTIONS[name]
        try:
            return act.fn(A.Context(sh, None), **{**act.args, **args})
        except Exception as ex:  # noqa: BLE001
            print(f"  ({name}: {ex})")
            return None

    sh = None
    try:
        got = key_sequence(e, a.dir)
        if got is None:
            return 1
        seq, clip, item, library = got
        e.set_preference(PT.BRUSH, dict(PT.DEFAULT_BRUSH, hardness=1.0))
        e.set_preference(LAYOUT, L.default())
        e.set_monitor("record")
        e.play_sequence(seq)
        e.pause()
        e.seek_frame(10)
        sh = Shell(e)
        settle(1.5)
        run("inspector.window")
        until(lambda: "inspector" in sh.widgets and getattr(sh.widgets["inspector"], "instance", None) is not None, 5)
        settle(0.5)
        insp = sh.widgets["inspector"].instance
        insp.refresh()
        settle(0.3)
        insp.open_section("paint")  # folded till opened (kinds/inspector.py)
        ps_w = insp.paint_section
        mon = next(h.instance for h in sh.widgets.values() if h.panel["kind"] == "monitor" and h.panel["args"].get("monitor", "record") == "record")
        pic = T.picture(sh)

        def picture(n):
            e.seek_frame(n + 1)  # away, seen shown, then back: n already shown passed at once, read off n + 1 on its way
            t_away = time.time()
            while time.time() - t_away < 5 and e.status().pacer.shown_frame != n + 1:
                time.sleep(0.01)
            e.seek_frame(n)
            until(lambda: e.status().pacer.shown_frame == n, 3)
            settle(0.15)
            return np.frombuffer(e.read_pixels(0, 0, W, H, originals=True), np.float32).reshape(H, W, 4)[..., :3].astype(np.float64)

        def at(p):
            dpr = pic.devicePixelRatioF()
            Wd, Hd = pic.width() * dpr, pic.height() * dpr
            s = min(Wd / W, Hd / H)
            x0, y0 = (Wd - W * s) / 2, (Hd - H * s) / 2
            return QtCore.QPointF((p[0] * s + x0) / dpr, (p[1] * s + y0) / dpr)

        Ty, B, Mo = QtCore.QEvent.Type, QtCore.Qt.MouseButton, QtCore.Qt.KeyboardModifier

        def mouse(kind, p, mods=Mo.NoModifier):
            q = at(p)
            button = B.NoButton if kind == Ty.MouseMove else B.LeftButton
            buttons = B.LeftButton if kind in (Ty.MouseButtonPress, Ty.MouseMove) else B.NoButton
            QtWidgets.QApplication.sendEvent(pic, QtGui.QMouseEvent(kind, q, pic.mapToGlobal(q), button, buttons, mods))
            app.processEvents()

        def drag(p0, p1, mods=Mo.NoModifier, steps=8):
            mouse(Ty.MouseButtonPress, p0, mods)
            for i in range(1, steps + 1):
                f = i / steps
                mouse(Ty.MouseMove, (p0[0] + (p1[0] - p0[0]) * f, p0[1] + (p1[1] - p0[1]) * f), mods)
                time.sleep(0.012)
            mouse(Ty.MouseButtonRelease, p1, mods)

        def key(k, mods=Mo.NoModifier):
            pic.setFocus()
            for t in (QtCore.QEvent.Type.ShortcutOverride, QtCore.QEvent.Type.KeyPress):
                QtWidgets.QApplication.sendEvent(pic, QtGui.QKeyEvent(t, k, mods))
            app.processEvents()

        print("== Paint on the monitor")
        c.expect("No strokes" in ps_w.note.text(), f"the Paint section: no strokes ({ps_w.note.text()!r})")
        run("paint.window")
        settle(0.3)
        hd = mon.hdr or {}
        c.expect(sh.paint_show is not None and hd["paint"].isVisibleTo(hd["paint"].parentWidget()) and hd["paint_tools"].value() == "clone",
                 "the paint tools in the record monitor's header (Clone first)")

        print("== Clone through the mouse")
        plain = picture(10)
        mouse(Ty.MouseButtonPress, (580, 601), Mo.AltModifier)
        mouse(Ty.MouseButtonRelease, (580, 601), Mo.AltModifier)
        drag((1080, 500), (1120, 500))
        settle(0.3)
        p10, p11 = picture(10), picture(11)
        strokes = e.paint(item)["strokes"]
        c.expect(len(strokes) == 1 and strokes[0]["tool"] == "clone" and not strokes[0]["whole_item"], f"a clone stroke on this frame ({[(s['tool'], s['whole_item']) for s in strokes]})")
        c.expect(np.abs(p10[500, 1100] - plain[601, 580]).max() < 3 / 255 and np.abs(p11[500, 1100] - plain[500, 1100]).max() < 3 / 255,
                 f"the subject copied onto the screen on frame 10, not on 11 ({np.round(p10[500, 1100] * 255, 1)})")

        print("== Color with Shift")
        PT.set_brush(sh, colour=[1.0, 0.0, 0.0])
        run("paint.tool_colour")
        drag((400, 300), (800, 300), Mo.ShiftModifier)
        settle(0.3)
        strokes = e.paint(item)["strokes"]
        p50 = picture(50)
        c.expect(len(strokes) == 2 and strokes[1]["whole_item"] and np.abs(p50[300, 600] - [1, 0, 0]).max() < 2 / 255, "Shift: a red stroke on the whole item (frame 50)")

        print("== the brush")
        size0 = PT.brush(e)["size"]
        key(QtCore.Qt.Key.Key_BracketRight)
        c.expect(abs(PT.brush(e)["size"] - size0 * 1.2) < 0.2, f"] makes it bigger ({size0} to {PT.brush(e)['size']})")
        key(QtCore.Qt.Key.Key_BracketLeft)

        print("== the strokes in the Inspector")
        insp.refresh()
        settle(0.3)
        ps_w.refresh()
        settle(0.2)
        rows = [r for r in ps_w.findChildren(QtWidgets.QWidget) if type(r).__name__ == "Row"]
        c.expect(len(ps_w.rows) == 2 and len(rows) == 2, f"two rows, no stale ones left ({len(ps_w.rows)}, {len(rows)})")
        first = strokes[0]["id"]
        ps_w.choose("stroke", first, False)
        picture(20)
        run("paint.extend_here")
        settle(0.3)
        s0 = next(s for s in e.paint(item)["strokes"] if s["id"] == first)
        F = FLICKS // 24
        c.expect(s0["to"] == 21 * F, f"Extend to here: the clone reaches frame 20 ({s0['from']}, {s0['to']})")
        ps_w.choose("stroke", strokes[1]["id"], True)
        ps_w.make_group()
        settle(0.3)
        groups = e.paint(item)["groups"]
        c.expect(len(groups) == 1 and sorted(groups[0]["strokes"]) == sorted([first, strokes[1]["id"]]), f"Ctrl-click both and Group ({groups})")
        track = e.add_annotation(clip, "track.point", 0, props={"editbrain.name": "Paint shell", "track.samples": [[0, 0.4, 0.5, 1.0], [95, 0.5, 0.5, 1.0]]})
        ps_w.refresh()
        settle(0.2)
        ps_w.choose("group", groups[0]["id"], False)
        i = ps_w.follows.findData(track)
        ps_w.follows.setCurrentIndex(i)
        ps_w.chose_follows(i)
        settle(0.3)
        c.expect(e.paint(item)["groups"][0]["follows"] == track, "the group set to follow the track")

        print("== the paint drawer")
        tl = next(h.instance for h in sh.widgets.values() if h.panel["kind"] == "timeline" and h.instance is not None)
        cv = tl.canvas
        tl.load()
        settle(0.5)
        F = FLICKS // 24

        def lane(label):
            return next((tr, top, lh) for tr, top, lh in cv.lanes() if tr["label"] == label)

        def tl_mouse(kind, q, mods=Mo.NoModifier):
            button = B.NoButton if kind == Ty.MouseMove else B.LeftButton
            buttons = B.LeftButton if kind in (Ty.MouseButtonPress, Ty.MouseMove) else B.NoButton
            QtWidgets.QApplication.sendEvent(cv, QtGui.QMouseEvent(kind, q, cv.mapToGlobal(q), button, buttons, mods))
            app.processEvents()

        def tl_drag(p0, p1, mods=Mo.NoModifier):
            tl_mouse(Ty.MouseButtonPress, p0, mods)
            for i in range(1, 7):
                f = i / 6
                tl_mouse(Ty.MouseMove, QtCore.QPointF(p0.x() + (p1.x() - p0.x()) * f, p0.y() + (p1.y() - p0.y()) * f), mods)
            tl_mouse(Ty.MouseButtonRelease, p1, mods)

        def stroke(sid):
            return next((s for s in e.paint(item)["strokes"] if s["id"] == sid), None)

        def bar(sid=None, kind="stroke"):
            return next((r for r, k, it, th, span, _ in cv.stroke_bars() if k == kind and (sid is None or th["id"] == sid)), None)

        empty = lane("V2")
        c.expect(not any(w == "paint" for w, _ in cv.header_buttons(*empty)), "no brush button on a track with nothing painted")
        v1 = lane("V1")
        btn = next((r for w, r in cv.header_buttons(*v1) if w == "paint"), None)
        c.expect(btn is not None, "the brush button on V1 (painted)")
        if btn is not None:
            tl_mouse(Ty.MouseButtonPress, btn.center())
            tl_mouse(Ty.MouseButtonRelease, btn.center())
        settle(0.3)
        c.expect(tl.stroke_drawer_of(v1[0]) > 0 and len([b for b in cv.stroke_bars() if b[1] == "stroke"]) == 2 and bar(kind="group") is not None,
                 f"its paint drawer open: two bars under the group's bracket ({[(b[1], b[3]['id']) for b in cv.stroke_bars()]})")
        shots = os.environ.get("EDITBRAIN_SHOTS")  # a folder: the window kept as a picture, to look at
        if shots:  # the drawer as it opens, and a bar's end held mid-drag (its new end said)
            os.makedirs(shots, exist_ok=True)
            r = bar(first)
            tl_mouse(Ty.MouseButtonPress, QtCore.QPointF(r.right() - 1, r.center().y()))
            tl_mouse(Ty.MouseMove, QtCore.QPointF(r.right() - 1 + 9 * F / tl.fpp, r.center().y()))
            settle(0.2)
            cv.grab().save(os.path.join(shots, "paint_drawer.png"))
            cv.held = None
            cv.update()
        e.seek_frame(60)
        until(lambda: e.status().pacer.shown_frame == 60, 3)
        settle(0.2)
        r = bar(first)
        start = stroke(first)["to"]
        px = 5 * F / tl.fpp
        tl_drag(QtCore.QPointF(r.right() - 1, r.center().y()), QtCore.QPointF(r.right() - 1 + px, r.center().y()))
        settle(0.5)
        c.expect(stroke(first)["to"] == start + 5 * F, f"the clone's end dragged 5 frames on ({start // F} to {stroke(first)['to'] // F})")
        tl.load()
        settle(0.3)
        r = bar(first)
        ph_x = cv.x_of(61 * F) - 2
        tl_drag(QtCore.QPointF(r.right() - 1, r.center().y()), QtCore.QPointF(ph_x, r.center().y()))
        settle(0.5)
        c.expect(stroke(first)["to"] == 61 * F, f"dragged near the playhead, it catches on its frame (to {stroke(first)['to'] / F})")
        tl.load()
        settle(0.3)
        g = bar(kind="group")
        a0, b0 = stroke(first)["from"], stroke(first)["to"]
        tl_drag(QtCore.QPointF(g.left() + 20, g.top() + 4), QtCore.QPointF(g.left() + 20 - 3 * F / tl.fpp, g.top() + 4))
        settle(0.5)
        s1 = stroke(first)
        c.expect((s1["from"], s1["to"]) == (a0 - 3 * F, b0 - 3 * F) and stroke(strokes[1]["id"])["whole_item"],
                 f"the group's name dragged 3 frames back moves its stroke; the whole item's stays ({(s1['from'] - a0) // F}, {(s1['to'] - b0) // F})")
        tl.load()
        settle(0.3)
        r = bar(strokes[1]["id"])
        q = QtCore.QPointF(r.left() + r.width() * 0.3, r.center().y())
        tl_mouse(Ty.MouseButtonPress, q)
        tl_mouse(Ty.MouseButtonRelease, q)
        settle(0.3)
        c.expect(tl.paint_chosen == {(item, strokes[1]["id"])} and ps_w.chosen == {strokes[1]["id"]}, f"a click chooses it, the Inspector too ({tl.paint_chosen}, {ps_w.chosen})")
        ps_w.choose("stroke", first, False)
        c.expect(tl.paint_chosen == {(item, first)}, "chosen in the Inspector, chosen in the drawer")
        tl.remove_transition()  # Delete
        settle(0.5)
        c.expect(stroke(first) is None and len(e.paint(item)["strokes"]) == 1, "Delete removes the chosen stroke")
        # In the Inspector, Delete takes what was clicked last there: a stroke here.
        c.expect(sh.binding("inspector", "delete") == "inspector.delete_chosen", "Delete is the Inspector's key for it")
        insp.clicked_last = None
        insp.delete_chosen()
        c.expect(len(e.paint(item)["strokes"]) == 1, "nothing clicked in the Inspector: its Delete takes nothing")
        ps_w.choose("stroke", strokes[1]["id"], False)
        insp.clicked_last = "paint"
        insp.delete_chosen()
        settle(0.4)
        c.expect(not e.paint(item)["strokes"] and e.project()["undo"] == "Remove strokes", f"a stroke clicked there: Delete removes it, one undo step ({e.project()['undo']})")
        e.undo()
        settle(0.4)
        c.expect(len(e.paint(item)["strokes"]) == 1, "undone: the stroke back")
        tl.load()
        settle(0.3)

        shots = os.environ.get("EDITBRAIN_SHOTS")  # a folder: the window kept as a picture, to look at
        if shots:
            os.makedirs(shots, exist_ok=True)
            ps_w.refresh()
            mon.follow_paint()
            settle(0.4)
            pic.window().grab().save(os.path.join(shots, "paint_window.png"))

        print("== Esc")
        key(QtCore.Qt.Key.Key_Escape)
        settle(0.2)
        c.expect(sh.paint_show is None and not hd["paint"].isVisibleTo(hd["paint"].parentWidget()), "Esc puts the tools away")
    finally:
        prefs_back.put_back()
        if brush_was is None:
            e.set_preference(PT.BRUSH, remove=True)
        else:
            e.set_preference(PT.BRUSH, brush_was)
        if sh is not None:
            sh.close()
    print(f"Paint shell check: {'FAIL' if c.failures else 'PASS'}")
    return 1 if c.failures else 0


if __name__ == "__main__":
    sys.exit(main())
