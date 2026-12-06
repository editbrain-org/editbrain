"""Speed changes in the shell (docs/speed-spec.md, step 2).

    .venv/bin/python python/speed_shell_check.py --dir /tmp/speed-shell

The shell in this process, the shell check's sequence (the camera file on V1 and A1,
linked) in the record monitor:
- The Speed box at 50% keeping the length: both pieces 50%, as long as they were; the
  picture says 50% beside its name, the sound is left out (silent); the timeline draws.
- The clip's right-click has a Speed submenu (Speed…, Freeze frame, Backwards, Back to
  100%, Frames and Sound with the choice ticked); the Edit menu has Fit to fill and a
  Speed submenu; Fit to fill is a button by default; none of them has a key.
- Backwards, Frames and Sound from the commands; Remove speed effect takes it off.
- Freeze frame: the frame at the playhead held for the length asked, over what follows.
- Fit to fill: 72 frames of the source into 100 of the record: plays at 72%.
- Rate stretch: an item's end dragged out half again: 66.67%, the same clip played.
- The Inspector's Speed section shows the item's speed, and a speed typed there is set.
"""

import argparse
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
import check_media as CM  # noqa: E402
from editbrain.client import Engine  # noqa: E402
from editbrain_shell import layout as L  # noqa: E402
from editbrain_shell import speed as SP  # noqa: E402
from m7_shell_check import Check, F, LAYOUT, cut  # noqa: E402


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
    from editbrain_shell import buttons as BT
    from editbrain_shell import speed_ui as SU

    c = Check()
    e = Engine(a.socket)
    prefs_back = CM.preferences_kept(e, "shell.match_first_clip")  # put back at the end
    e.set_preference("shell.match_first_clip", "keep")
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    dark(app)
    B = QtCore.Qt.MouseButton
    Ty = QtCore.QEvent.Type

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

    sh = None
    try:
        seq, clip = cut(e, a.dir)
        e.set_preference(LAYOUT, L.default())
        e.set_monitor("record")
        e.play_sequence(seq)
        e.pause()
        e.seek_frame(0)
        sh = Shell(e)
        settle(1.5)
        tl = sh.widgets["timeline"].instance
        cv = tl.canvas
        tl.fpp = F / 2  # two pixels a frame
        tl.left = 0
        tl.fitted = False
        tl.clamp()
        sh.focus("timeline")
        settle(0.3)
        ctx = A.Context(sh, None)

        def track(name):
            return next(t for t in tl.tracks if t["name"] == name)

        def items(name):
            return track(name)["items"]

        def speed_of(name, n=0):
            return (items(name)[n].get("props") or {}).get(SP.SPEED)

        def refreshed(test):
            return until(test, 3)

        v1, a1 = items("V1")[0], items("A1")[0]
        dur = v1["dur"]
        tl.select(tl.with_linked(track("V1"), v1))
        settle(0.2)

        print("== the Speed box")
        box = SU.SpeedBox(ctx, SU.targets(ctx))
        box.speed.setValue(50)
        box.show()
        settle(0.3)
        box.grab().save(os.path.join(a.dir, "speed-box.png"))
        c.expect("plays 50:00 of the clip" in box.about.text() or "plays" in box.about.text(), f"it says what it will do ({box.about.text()!r})")
        box.apply()
        ok = refreshed(lambda: speed_of("V1") == {"rate": [1, 2]} and speed_of("A1") == {"rate": [1, 2]})
        c.expect(ok and items("V1")[0]["dur"] == dur, f"50% keeping the length: both pieces, as long as they were ({speed_of('V1')}, {speed_of('A1')})")
        c.expect(SP.label(items("V1")[0]) == "50%" and SP.silent(items("A1")[0]), "the picture says 50%, the sound is left out")
        c.expect(not cv.grab().isNull(), "the timeline draws them")
        tl.fpp = F * 4
        tl.clamp()
        settle(0.5)
        cv.grab().save(os.path.join(a.dir, "timeline.png"))
        tl.fpp = F / 2
        tl.clamp()

        print("== menus, buttons, keys")
        hit = (track("V1"), items("V1")[0])
        m = cv.clip_menu(hit, track("V1"), 10 * F)
        sub = next((a_.menu() for a_ in m.q.actions() if a_.menu() is not None and a_.text() == "Speed"), None)
        titles = [a_.text().split("\t")[0] for a_ in sub.actions()] if sub else []
        c.expect(titles[:4] == ["Speed…", "Freeze frame at the playhead…", "Backwards", "Remove speed effect"], f"the clip's right-click has a Speed submenu ({titles})")
        frames = next((a_.menu() for a_ in sub.actions() if a_.menu() is not None and a_.text().startswith("Frames")), None) if sub else None
        ticked = [a_.text() for a_ in frames.actions() if a_.isChecked()] if frames else []
        c.expect(ticked == ["Nearest frame"], f"its Frames submenu ticks the way they go ({ticked})")
        names = {n for _, n in sh.menu_items}
        c.expect({"editbrain.fit_to_fill", "speed.box", "speed.freeze_frame", "speed.backwards", "speed.normal"} <= names, "Edit has Fit to fill, and Clip has Speed")
        c.expect("editbrain.fit_to_fill" in BT.TOP, "Fit to fill is a button by default")
        keymap = e.preferences("shell.keys").get("shell.keys") or {}
        bound = [k for k, v in (keymap.items() if isinstance(keymap, dict) else []) if str(v).startswith(("speed.", "editbrain.fit_to_fill"))]
        c.expect(not bound, f"none has a key of its own ({bound})")

        print("== Backwards, Frames, Sound, Remove speed effect")
        A.run(A.Context(sh, None), "speed.backwards")
        c.expect(refreshed(lambda: speed_of("V1") == {"rate": [-1, 2]}) and SP.label(items("V1")[0]) == "← 50%", f"Backwards: the same speed the other way ({speed_of('V1')})")
        A.run(A.Context(sh, None), {"action": "speed.frames", "args": {"frames": "flow"}})
        A.run(A.Context(sh, None), {"action": "speed.sound", "args": {"sound": "varispeed"}})
        c.expect(refreshed(lambda: speed_of("V1") == {"rate": [-1, 2], "frames": "flow", "sound": "varispeed"}),
                 f"optical flow and varispeed kept with it ({speed_of('V1')})")
        c.expect(not SP.silent(items("A1")[0]) and SP.label(items("A1")[0], True) == "← 50% varispeed", f"the sound heard, said so ({SP.label(items('A1')[0], True)!r})")
        A.run(A.Context(sh, None), "speed.normal")
        c.expect(refreshed(lambda: speed_of("V1") is None and speed_of("A1") is None), "Remove speed effect takes it off both")

        print("== Freeze frame")
        tl.select([])
        e.seek_frame(100)
        settle(0.4)
        A.run(A.Context(sh, None), {"action": "speed.freeze_frame", "args": {"seconds": 1.0, "how": "overwrite"}})
        frozen = lambda: next((i for i in items("V1") if (i.get("props") or {}).get(SP.SPEED) == {"rate": [0, 1]}), None)  # noqa: E731
        ok = refreshed(lambda: frozen() is not None)
        fz = frozen()
        c.expect(ok and fz["start"] == 100 * F and fz["dur"] == 24 * F and fz["source_in"] == 200 * F and SP.label(fz) == "Freeze",
                 f"the frame at the playhead held a second over what follows ({fz and (fz['start'] // F, fz['dur'] // F, fz['source_in'] // F)})")
        e.undo()
        settle(0.3)

        print("== Fit to fill")
        e.set_monitor("source")
        e.play_clip(clip)
        e.pause()
        e.set_marks(clip, mark_in=0, mark_out=72 * F)
        e.set_marks(seq, mark_in=300 * F, mark_out=400 * F)
        e.set_monitor("record")
        settle(0.4)
        A.run(A.Context(sh, None), "editbrain.fit_to_fill")
        fit = lambda: next((i for i in items("V1") if i["start"] == 300 * F), None)  # noqa: E731
        ok = refreshed(lambda: fit() is not None and (fit().get("props") or {}).get(SP.SPEED) is not None)
        fi = fit()
        c.expect(ok and fi["dur"] == 100 * F and fi["props"][SP.SPEED]["rate"] == [18, 25] and fi["source_in"] == 0,
                 f"72 frames of the source into 100: 72% ({fi and (fi['dur'] // F, fi['props'].get(SP.SPEED), fi['source_in'] // F)})")
        e.undo()
        settle(0.3)

        print("== Rate stretch")
        tl.set_tool("rate_stretch")
        first = items("V1")[0]
        tl.select([])
        e.seek_frame(0)
        settle(0.3)
        # Shorten the first piece first, so its end has room: Add edit at 120 frames.
        e.add_edit([track("V1")["id"], track("A1")["id"]], 120 * F)
        refreshed(lambda: len(items("V1")) >= 2)
        first = items("V1")[0]
        top = next(tp for t, tp, lh in cv.lanes() if t["name"] == "V1")
        y = top + 10
        x0 = cv.x_of(first["start"] + first["dur"]) - 3
        x1 = cv.x_of(first["start"] + first["dur"] * 3 // 2) - 3

        def mouse(kind, x, buttons):
            pos = QtCore.QPointF(x, y)
            QtWidgets.QApplication.sendEvent(cv, QtGui.QMouseEvent(kind, pos, QtCore.QPointF(cv.mapToGlobal(pos.toPoint())), B.LeftButton if kind != Ty.MouseMove else B.NoButton, buttons, QtCore.Qt.KeyboardModifier.NoModifier))

        tl.snap = False
        mouse(Ty.MouseButtonPress, x0, B.LeftButton)
        for k in range(1, 9):
            mouse(Ty.MouseMove, x0 + (x1 - x0) * k / 8, B.LeftButton)
            settle(0.02)
        mouse(Ty.MouseButtonRelease, x1, B.NoButton)
        ok = refreshed(lambda: speed_of("V1") is not None)
        got = items("V1")[0]
        r = speed_of("V1")
        c.expect(ok and got["dur"] == 180 * F and r and r["rate"] == [2, 3], f"its end dragged half again: 66.67%, the same 120 frames of the clip in 180 ({got['dur'] // F}, {r})")
        c.expect(items("V1")[1]["start"] == 180 * F, f"what follows moved with it ({items('V1')[1]['start'] // F})")
        tl.set_tool("arrow")

        print("== the Inspector")
        tl.select(tl.with_linked(track("V1"), items("V1")[0]))
        A.run(A.Context(sh, None), "inspector.window")
        settle(0.6)
        from editbrain_shell import inspector as I
        p = I.panel(sh)
        until(lambda: p is not None and p.speed_field.text().startswith("66.67"), 3)
        c.expect(p is not None and p.speed_field.text().startswith("66.67"), f"its Speed section shows the item's speed ({p and p.speed_field.text()!r})")
        p.speed_field.setValue(25)
        ok = refreshed(lambda: speed_of("V1") == {"rate": [1, 4]})
        c.expect(ok and items("V1")[0]["dur"] == 180 * F, f"a speed typed there is set, keeping the length ({speed_of('V1')})")
        settle(0.5)
        sh.widgets[I.PANEL].grab().save(os.path.join(a.dir, "inspector.png"))

        print("== a ramp")
        from editbrain_shell import keyframes as K
        A.run(A.Context(sh, None), "speed.normal")
        refreshed(lambda: speed_of("V1") is None)
        e.seek_frame(30)
        settle(0.3)
        tl.select(tl.with_linked(track("V1"), items("V1")[0]))
        A.run(A.Context(sh, None), "speed.add_key")
        keyed = lambda: K.of(items("V1")[0].get("props")).get("speed")  # noqa: E731
        ok = refreshed(lambda: keyed() is not None)
        c.expect(ok and len(keyed()) == 1 and keyed()[0]["v"] == 100, f"Add a speed keyframe: one at the playhead at the speed there ({keyed()})")
        e.set_key(items("V1")[0]["id"], "speed", keyed()[0]["at"] + 48 * F, value=40)
        refreshed(lambda: len(keyed() or []) == 2)
        c.expect(SP.label(items("V1")[0]).startswith("Ramp 100") and "speed" in K.drawn(track("V1"), tl.drawer_view()), f"labeled a ramp, its Speed line in the drawer ({SP.label(items('V1')[0])!r})")
        c.expect(not cv.grab().isNull(), "the timeline draws it")
        A.run(A.Context(sh, None), "speed.normal")
        refreshed(lambda: keyed() is None)
    except Exception as ex:  # noqa: BLE001
        import traceback
        traceback.print_exc()
        c.expect(False, f"ran through ({ex})")
    finally:
        prefs_back.put_back()
        if sh is not None and sh.windows:
            sh.quit()
            settle(0.3)
    print(f"Speed shell check: {'FAIL' if c.failures else 'PASS'}")
    return 1 if c.failures else 0


if __name__ == "__main__":
    sys.exit(main())
