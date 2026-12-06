"""Masks in the shell (docs/compositing-audio-spec.md, step 5).

    .venv/bin/python python/mask_shell_check.py --dir /tmp/mask-shell

The shell in this process, the shell check's sequence (the camera file, two pieces on V1)
in the record monitor, its first piece in the Inspector:
- Add ▾ Ellipse: a row in the stack, chosen, its settings shown; the record monitor's
  header holds the mask tools.
- The pen through the mouse on the picture: four clicks, the second dragged to pull its
  handles, the first clicked again to close: a spline whose matte is the matte of the
  same gestures sent to the engine's mask session from here (the spec's check: the shell
  works out no geometry), one undo step.
- Select: a point dragged 20 pixels moves 20 pixels; Alt-click makes it a corner.
- The stack's rows: combine, invert and opacity reach the engine; a setting typed (the
  rotation) too.
- The matte view from the header: Matte shows the matte in black and white; Picture puts
  it back.
- The Color panel: Window an item's shape keeps the correction inside it; Outside's
  wheels are another correction; Isolate puts a masked adjustment layer over the item.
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
from m7_shell_check import Check, LAYOUT, cut  # noqa: E402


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
    from editbrain_shell import transforming as T
    c = Check()
    e = Engine(a.socket)
    prefs_back = CM.preferences_kept(e, "shell.match_first_clip")  # put back at the end
    e.set_preference("shell.match_first_clip", "keep")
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
        seq, clip = cut(e, a.dir)
        e.set_preference(LAYOUT, L.default())
        e.set_monitor("record")
        e.play_sequence(seq)
        e.pause()
        e.seek_frame(20)
        sh = Shell(e)
        settle(1.5)
        tl = e.timeline(seq)
        v1 = next(t for t in tl["tracks"] if t["name"] == "V1")
        item = v1["items"][0]["id"]
        run("inspector.window")
        until(lambda: "inspector" in sh.widgets and getattr(sh.widgets["inspector"], "instance", None) is not None, 5)
        settle(0.5)
        insp = sh.widgets["inspector"].instance
        insp.refresh()
        settle(0.3)
        insp.open_section("mask")  # folded till opened (kinds/inspector.py)
        ms_w = insp.mask_stack
        mon = next(h.instance for h in sh.widgets.values() if h.panel["kind"] == "monitor" and h.panel["args"].get("monitor", "record") == "record")
        pic = T.picture(sh)
        W, H = tuple(e.compositing(item)["canvas"])

        def matte():
            m = next(m for m in e.status().monitors if m.monitor == 1)
            return np.frombuffer(e.read_pixels(0, 0, m.canvas_width, m.canvas_height, originals=True, matte_item=item), np.float32).reshape(m.canvas_height, m.canvas_width, 4)[..., 0].copy()

        def refresh_frame():
            e.seek_frame(21)
            e.seek_frame(20)
            until(lambda: e.status().pacer.shown_frame == 20, 3)
            settle(0.15)

        def at(p):
            """Canvas point p as a point in the picture widget."""
            dpr = pic.devicePixelRatioF()
            Wd, Hd = pic.width() * dpr, pic.height() * dpr
            s = min(Wd / W, Hd / H)
            x0, y0 = (Wd - W * s) / 2, (Hd - H * s) / 2
            return QtCore.QPointF((p[0] * s + x0) / dpr, (p[1] * s + y0) / dpr)

        Ty, B, M = QtCore.QEvent.Type, QtCore.Qt.MouseButton, QtCore.Qt.KeyboardModifier

        def mouse(kind, p, button=B.LeftButton, mods=M.NoModifier):
            q = at(p)
            buttons = B.NoButton if kind == Ty.MouseButtonRelease else (button if kind != Ty.MouseMove or button != B.NoButton else B.NoButton)
            ev = QtGui.QMouseEvent(kind, q, pic.mapToGlobal(q), button if kind != Ty.MouseMove else B.NoButton, buttons, mods)
            QtWidgets.QApplication.sendEvent(pic, ev)
            app.processEvents()

        def click(p, mods=M.NoModifier):
            mouse(Ty.MouseButtonPress, p, mods=mods)
            mouse(Ty.MouseButtonRelease, p, mods=mods)

        def drag(p0, p1, steps=6, mods=M.NoModifier):
            mouse(Ty.MouseButtonPress, p0, mods=mods)
            for i in range(1, steps + 1):
                f = i / steps
                mouse(Ty.MouseMove, (p0[0] + (p1[0] - p0[0]) * f, p0[1] + (p1[1] - p0[1]) * f), button=B.LeftButton, mods=mods)
            mouse(Ty.MouseButtonRelease, p1, mods=mods)

        print("== Add ▾ Ellipse")
        run("inspector.add_mask_ellipse")
        settle(0.4)
        st = e.matte(item)["sources"]
        hd = mon.hdr or {}
        c.expect(len(st) == 1 and st[0]["kind"] == "ellipse" and ms_w.chosen == st[0]["id"] and ms_w.settings.isVisibleTo(insp.form) and len(ms_w.rows) == 1,
                 f"an ellipse in the stack, its row chosen, its settings shown ({[s['kind'] for s in st]})")
        c.expect(sh.mask_show is not None and hd.get("mask") is not None and hd["mask"].isVisibleTo(hd["mask"].parentWidget()),
                 "the record monitor's header holds the mask tools")
        ellipse = st[0]["id"]

        print("== the pen")
        run("inspector.draw_mask")
        settle(0.2)
        pts = [(0.3 * W, 0.3 * H), (0.7 * W, 0.32 * H), (0.68 * W, 0.7 * H), (0.32 * W, 0.68 * H)]
        click(pts[0])
        drag(pts[1], (pts[1][0] + 0.06 * W, pts[1][1]))
        click(pts[2])
        click(pts[3])
        click(pts[0])
        settle(0.3)
        st = e.matte(item)["sources"]
        spline = next((s for s in st if s["kind"] == "spline"), None)
        c.expect(spline is not None and len(spline["points"]) == 4 and sh.mask_show.source == spline["id"] and sh.mask_show.tool == "select",
                 f"closed: a spline of 4 points, chosen, Select the tool ({spline and len(spline['points'])})")
        refresh_frame()
        by_shell = matte()
        shell_points = spline["points"] if spline else []
        e.undo()
        settle(0.3)
        c.expect([s["kind"] for s in e.matte(item)["sources"]] == ["ellipse"], "one undo step takes the drawing back")
        # The same gestures to the engine's session from here.
        e.begin_mask_edit(item, 0, kind="spline", monitor="record")
        e.update_mask_edit("add_point", *pts[0], begin=True)
        r = e.update_mask_edit("add_point", *pts[1], begin=True)
        for i in range(1, 7):
            e.update_mask_edit("add_point", pts[1][0] + 0.06 * W * i / 6, pts[1][1], index=r["index"])
        e.update_mask_edit("add_point", *pts[2], begin=True)
        e.update_mask_edit("add_point", *pts[3], begin=True)
        done = e.commit_mask_edit()
        refresh_frame()
        by_session = matte()
        same_points = all(np.allclose(p["at"] + p["in"] + p["out"], q["at"] + q["in"] + q["out"], atol=1e-6) for p, q in zip(shell_points, done["source"]["points"]))
        c.expect(same_points and by_shell.shape == by_session.shape and float(np.abs(by_shell - by_session).max()) < 1e-6,
                 f"the shell's drawing mattes as the same gestures to the engine do ({float(np.abs(by_shell - by_session).max()) if by_shell.shape == by_session.shape else 'sizes differ'})")
        spline = done["source"]
        insp.refresh()
        settle(0.3)
        ms_w.choose(spline["id"])
        settle(0.3)

        print("== Select")
        d = sh.mask_show.drawn
        p0 = d["points"][2]
        drag(tuple(p0), (p0[0] + 20, p0[1]))
        settle(0.3)
        moved = next(s for s in e.matte(item)["sources"] if s["id"] == spline["id"])
        dx = (moved["points"][2]["at"][0] - spline["points"][2]["at"][0]) * moved["size"][0] * W
        c.expect(abs(dx - 20) < 0.6, f"a point dragged 20 pixels moves 20 ({dx:.2f})")
        p0 = sh.mask_show.drawn["points"][0]
        click(tuple(p0), mods=M.AltModifier)
        settle(0.3)
        cornered = next(s for s in e.matte(item)["sources"] if s["id"] == spline["id"])
        c.expect(cornered["points"][0]["smooth"] is False, "Alt-click makes a point a corner")

        print("== the stack's rows")
        row = ms_w.rows[ellipse]
        row.combine.setCurrentIndex(row.combine.findData("subtract"))
        row.combine.activated.emit(row.combine.currentIndex())
        row.invert.click()
        row.opacity.setText("60")
        row.opacity.editingFinished.emit()
        settle(0.4)
        el = next(s for s in e.matte(item)["sources"] if s["id"] == ellipse)
        c.expect(el["combine"] == "subtract" and el["invert"] and abs(el["opacity"] - 0.6) < 1e-3, f"combine, invert, opacity reach the engine ({el['combine']}, {el['invert']}, {el['opacity']})")
        ms_w.choose(ellipse)
        settle(0.2)
        ms_w.params["rotation"].number.setText("30")
        ms_w.params["rotation"].number.editingFinished.emit()
        settle(0.3)
        el = next(s for s in e.matte(item)["sources"] if s["id"] == ellipse)
        c.expect(abs(el["rotation"] - 30) < 1e-3, f"a rotation typed: 30 ({el['rotation']})")

        print("== the matte view")
        hd["mask_view"].buttons["matte"].click()
        refresh_frame()
        m = next(m for m in e.status().monitors if m.monitor == 1)
        shown = np.frombuffer(e.read_pixels(0, 0, m.canvas_width, m.canvas_height, originals=True), np.float32).reshape(m.canvas_height, m.canvas_width, 4)[..., 0]
        want = matte()
        c.expect(float(np.abs(shown - want).max()) < 2e-3, f"Matte: the monitor shows the matte in black and white ({float(np.abs(shown - want).max()):.4f})")
        hd["mask_view"].buttons["composite"].click()
        settle(0.3)
        c.expect(sh.mask_show.view == "composite", "Picture puts it back")

        print("== the Color panel")
        run("colour.window")
        until(lambda: "colour" in sh.widgets and getattr(sh.widgets["colour"], "instance", None) is not None, 5)
        settle(0.5)
        cp = sh.widgets["colour"].instance
        cp.refresh()
        settle(0.3)
        i = cp.window.findData(ellipse)
        cp.window.setCurrentIndex(i)
        cp.window.activated.emit(i)
        settle(0.4)
        corr = e.correction(item)["correction"]
        c.expect(i > 0 and corr.get("inside") == ellipse and cp.side_seg.isVisibleTo(cp.window_row), f"Window: the ellipse; Inside/Outside offered ({corr.get('inside')})")
        cp.side_seg.buttons["outside"].click()
        settle(0.2)
        s_, n_ = cp.sliders["saturation"]
        n_.setValue(0.0)
        settle(0.4)
        corr = e.correction(item)["correction"]
        c.expect((corr.get("outside") or {}).get("saturation") == 0.0 and corr.get("saturation") == 1.0, f"Outside's saturation 0, inside's kept ({corr.get('outside')}, {corr.get('saturation')})")
        insp.refresh()
        settle(0.3)
        c.expect(not hasattr(ms_w.rows.get(ellipse), "combine"), "the Inspector's row says the ellipse is the color window")
        n_tracks = len([t for t in e.timeline(seq, end=-1)["tracks"] if t["kind"] == "Video"])
        layer = run("colour.isolate")
        settle(0.4)
        lm = e.matte(layer)["sources"] if layer else []
        c.expect(layer and [s["kind"] for s in lm] == ["ellipse"] and len([t for t in e.timeline(seq, end=-1)["tracks"] if t["kind"] == "Video"]) == n_tracks + 1,
                 f"Isolate: an adjustment layer over the item, an ellipse its mask ({[s['kind'] for s in lm]})")

        print("== Esc")
        insp.refresh()
        settle(0.3)
        ms_w.choose(spline["id"])
        settle(0.2)
        pic.setFocus()
        QtWidgets.QApplication.sendEvent(pic, QtGui.QKeyEvent(QtCore.QEvent.Type.KeyPress, QtCore.Qt.Key.Key_Escape, M.NoModifier))
        settle(0.3)
        c.expect(sh.mask_show is None and not hd["mask"].isVisibleTo(hd["mask"].parentWidget()), "Esc puts the tools away")
    finally:
        prefs_back.put_back()
        if sh is not None:
            sh.close()
    print(f"Mask shell check: {'FAIL' if c.failures else 'PASS'}")
    return 1 if c.failures else 0


if __name__ == "__main__":
    sys.exit(main())
