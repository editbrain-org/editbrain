"""The Keyer panel (docs/compositing-audio-spec.md, step 7).

    .venv/bin/python python/key_shell_check.py --dir /tmp/key-shell

The shell in this process, the keying clip (key_check's sequence) in the record monitor:
- The Keyer with no key: says so, with the three to add.
- Add a chroma key: the screen's color picked from the picture's edges by itself
  (#00B140), a despill with it; the Keyer shows the key; the Inspector's row names it,
  says what it does and opens it in the Keyer.
- Tolerance typed and Saturation's paired slider reach the engine.
- The eyedropper through the mouse on the picture: a click, then a box, set the color;
  Esc stops it.
- Despill off and on; Add a garbage matte puts a rectangle before the key and shows the
  mask tools; the view in the header.
- Difference: Use this frame takes the clean plate; the Keyer says its frame.
- A keyframe on Tolerance from its keyframe button.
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
from key_check import SCREEN, key_sequence  # noqa: E402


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
        got = key_sequence(e, a.dir)
        if got is None:
            return 1
        seq, clip, item, library = got
        e.set_preference(LAYOUT, L.default())
        e.set_monitor("record")
        e.play_sequence(seq)
        e.pause()
        e.seek_frame(30)
        sh = Shell(e)
        settle(1.5)
        run("keyer.window")
        until(lambda: "keyer" in sh.widgets and getattr(sh.widgets["keyer"], "instance", None) is not None, 5)
        settle(0.5)
        kp = sh.widgets["keyer"].instance
        kp.refresh()
        settle(0.3)
        pic = T.picture(sh)
        W, H = tuple(e.compositing(item)["canvas"])

        def key():
            return next((s for s in e.matte(item)["sources"] if s["kind"] == "key"), None)

        def effects():
            return e.compositing(item)["compositing"].get("effects") or []

        print("== no key")
        c.expect(kp.none.isVisibleTo(kp.form) and not kp.body.isVisibleTo(kp.form) and "no key" in kp.none_note.text(), f"the Keyer says there is no key ({kp.none_note.text()[:40]!r})")

        print("== Add a chroma key")
        sid = run("keyer.add_chroma")
        settle(0.5)
        k = key()
        c.expect(k is not None and k["id"] == sid and np.abs(np.array(k["colour"]) - SCREEN).max() < 2 / 1023, f"the screen's color picked by itself ({np.round(np.array(k['colour']) * 255, 1)})")
        c.expect(any(x.get("effect") == "despill" for x in effects()), "a despill with it")
        kp.refresh()
        settle(0.2)
        c.expect(kp.body.isVisibleTo(kp.form) and "Chroma key" in kp.title.text() and kp.despill_t.isChecked(), f"the Keyer shows it ({kp.title.text()!r})")
        insp_h = sh.widgets.get("inspector")
        if insp_h is None:
            run("inspector.window")
            until(lambda: "inspector" in sh.widgets and sh.widgets["inspector"].instance is not None, 5)
            insp_h = sh.widgets["inspector"]
        insp = insp_h.instance
        insp.refresh()
        settle(0.3)
        ms_w = insp.mask_stack
        ms_w.choose(sid)
        settle(0.3)
        row_name = ms_w.rows[sid].findChild(QtWidgets.QLabel).text()
        c.expect(row_name == f"Chroma key {sid}" and ms_w.key_box.isVisibleTo(insp.form) and "Green screen" in ms_w.key_note.text(),
                 f"the Inspector's row names it and says what it does ({row_name!r}, {ms_w.key_note.text()[:40]!r})")

        print("== settings")
        f = kp.tolerance.number
        f.setText("12")
        f.editingFinished.emit()
        settle(0.3)
        c.expect(abs(key()["tolerance"] - 0.12) < 1e-6, f"Tolerance typed ({key()['tolerance']})")
        rs = kp.ranges["saturation"][0]
        rs._changed(10, 90, False)
        rs.on_change(rs.values(), True)
        settle(0.3)
        c.expect(np.allclose(key()["saturation"], [0.1, 0.9], atol=1e-6), f"Saturation's paired slider ({key()['saturation']})")

        print("== the eyedropper")

        def at(p):
            dpr = pic.devicePixelRatioF()
            Wd, Hd = pic.width() * dpr, pic.height() * dpr
            s = min(Wd / W, Hd / H)
            x0, y0 = (Wd - W * s) / 2, (Hd - H * s) / 2
            return QtCore.QPointF((p[0] * s + x0) / dpr, (p[1] * s + y0) / dpr)

        Ty, B, Mo = QtCore.QEvent.Type, QtCore.Qt.MouseButton, QtCore.Qt.KeyboardModifier

        def mouse(kind, p):
            q = at(p)
            button = B.NoButton if kind == Ty.MouseMove else B.LeftButton
            buttons = B.LeftButton if kind in (Ty.MouseButtonPress, Ty.MouseMove) else B.NoButton
            QtWidgets.QApplication.sendEvent(pic, QtGui.QMouseEvent(kind, q, pic.mapToGlobal(q), button, buttons, Mo.NoModifier))
            app.processEvents()

        e.set_matte_source(item, sid, colour=[0.5, 0.5, 0.5])
        run("keyer.pick")
        settle(0.2)
        c.expect(sh.key_pick is not None and "Picking" in kp.pick_b.text(), "Pick: the eyedropper on")
        mouse(Ty.MouseButtonPress, (60, 60))
        mouse(Ty.MouseButtonRelease, (60, 60))
        settle(0.3)
        c.expect(sh.key_pick is None and np.abs(np.array(key()["colour"]) - SCREEN).max() < 2 / 1023, f"a click on the screen sets the color ({np.round(np.array(key()['colour']) * 255, 1)})")
        e.set_matte_source(item, sid, colour=[0.5, 0.5, 0.5])
        run("keyer.pick")
        mouse(Ty.MouseButtonPress, (40, 40))
        for i in range(1, 5):
            mouse(Ty.MouseMove, (40 + 20 * i, 40 + 20 * i))
        mouse(Ty.MouseButtonRelease, (120, 120))
        settle(0.3)
        c.expect(np.abs(np.array(key()["colour"]) - SCREEN).max() < 2 / 1023, "a box dragged sets it too")
        run("keyer.pick")
        pic.setFocus()
        QtWidgets.QApplication.sendEvent(pic, QtGui.QKeyEvent(QtCore.QEvent.Type.KeyPress, QtCore.Qt.Key.Key_Escape, Mo.NoModifier))
        settle(0.2)
        c.expect(sh.key_pick is None and kp.pick_b.text() == "Pick", f"Esc stops it ({sh.key_pick}, {kp.pick_b.text()!r})")

        print("== despill, garbage matte, view")
        run("keyer.despill", on=False)
        settle(0.2)
        d = next(x for x in effects() if x.get("effect") == "despill")
        c.expect(d.get("on") is False, "Despill off")
        run("keyer.despill", on=True)
        run("keyer.add_garbage")
        settle(0.3)
        src = e.matte(item)["sources"]
        c.expect([s["kind"] for s in src] == ["rectangle", "key"] and src[0]["combine"] == "intersect" and sh.mask_show is not None,
                 f"a garbage matte before the key, the mask tools shown ({[s['kind'] for s in src]})")
        run("mask.done")
        run("keyer.view_matte")
        settle(0.2)
        c.expect(kp.view_seg.value() == "matte", "the view in the header")
        run("keyer.view_composite")

        shots = os.environ.get("EDITBRAIN_SHOTS")  # a folder: the window kept as a picture, to look at
        if shots:
            os.makedirs(shots, exist_ok=True)
            run("keyer.window")
            kp.refresh()
            settle(0.5)
            pic.window().grab().save(os.path.join(shots, "keyer_window.png"))

        print("== a keyframe")
        kp.refresh()
        settle(0.2)
        kc = next(x for x in kp.keys if x.name.endswith(".tolerance"))
        kc.key.click()
        settle(0.3)
        tl = e.timeline(seq)
        it = next(i for t in tl["tracks"] for i in t["items"] if i["id"] == item)
        c.expect(f"matte.{sid}.tolerance" in ((it.get("props") or {}).get("editbrain.keys") or {}), "a Tolerance keyframe from its button")

        print("== a difference key")
        run("keyer.keyer_difference")
        settle(0.3)
        kp.refresh()
        settle(0.2)
        run("keyer.use_this_frame")
        settle(0.3)
        kp.refresh()
        settle(0.2)
        c.expect(key()["keyer"] == "difference" and key()["plate_frame"] == 30 and "Frame 30" in kp.plate_note.text() and kp.plate_row.isVisibleTo(kp.form),
                 f"Use this frame: the clean plate at frame 30 ({kp.plate_note.text()!r})")
    finally:
        prefs_back.put_back()
        if sh is not None:
            sh.close()
    print(f"Key shell check: {'FAIL' if c.failures else 'PASS'}")
    return 1 if c.failures else 0


if __name__ == "__main__":
    sys.exit(main())
