"""The Inspector in the shell: Transform and compositing of the chosen picture items.

    .venv/bin/python python/inspector_check.py --dir /tmp/insp

The scopes check's grays, cut in twice on V1 (frames 0 to 24 and 24 to 48), the record
monitor parked at frame 10.
- The Inspector tab (Ctrl+Shift+I's action) opens beside Color, on the first use, and
  says so.
- A typed position, scale and rotation are each one undo step, and the engine has them;
  the chain link locked, Scale Y sets both; unlocked, each its own; locked again, the
  height takes the width.
- The wheel over a number or slider steps it (Shift a tenth), a run one undo step; a
  slider dragged and double-clicked.
- Border and shadow: the boxes turn them on; width, corners, place, color and the
  wheel on the shadow's distance; Reset border and shadow keeps the blend.
- Effects: Add a blur, its radius typed, a vignette after it, moved up and turned off,
  the wheel on the blur, ✕ takes one off (undone, its rows come back), Remove all
  effects; an ellipse mask set by its shape, width and invert, then removed; a track
  matte from V2 (not V1, its own) by luma inverted, V2 marked a matte, then removed.
- Copy settings, then Paste settings onto the other use: Transform, border, blend and
  correction, one undo step; Paste settings… with opacity and blend alone; Paste
  settings after it pastes those.
- A drag on Opacity's name is tried as it goes and kept as one undo step; Shift drags a
  tenth as far; double-click puts it back to 100%.
- Blend and Alpha set the item's; Flip and Flop turn it, and again back.
- Both uses chosen: a setting they differ on is blank, one they share shown; typing it
  gives both that value, each keeping its own other half of a pair (position y).
- Reset Transform keeps opacity and blend; Reset opacity and blend puts those back.
- Its one item is shown on the record monitor: dragged inside it moves, a corner scales,
  just past a corner with Shift it turns by 15 degrees; one undo step each.
- Blend in linear light is the sequence's, and back.
- Parked at frame 30 with nothing chosen, it follows the second use.
- Each change answers within 100 ms (a drag's step within 50).
"""

import argparse
import math
import os
import shutil
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
from check_media import fresh_library  # noqa: E402
from editbrain.client import Engine, test_media  # noqa: E402
from m7_shell_check import Check  # noqa: E402
from m8_scopes_check import make  # noqa: E402

LIBRARIES = test_media("insp")
FLICKS = 705_600_000
RATE = (24, 1)
F = FLICKS // 24


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--socket")
    a = ap.parse_args()
    from PySide6 import QtCore, QtGui, QtWidgets
    from PySide6.QtTest import QTest
    from editbrain_shell import actions as A
    from editbrain_shell import correction as C
    from editbrain_shell import inspector as I
    from editbrain_shell import layout as L
    from editbrain_shell.__main__ import dark
    from editbrain_shell.shell import Shell

    Q = QtCore.Qt
    c = Check()
    e = Engine(a.socket)
    saved = e.preferences("shell.")
    from editbrain_shell.kinds import inspector as KI
    e.set_preference(KI.FOLDS_PREF, remove=True)  # every section as it first is
    os.makedirs(a.dir, exist_ok=True)
    src = os.path.join(a.dir, "greys.mov")
    if not os.path.isfile(src):
        make(src)
    library = fresh_library(LIBRARIES)
    shells = []
    try:
        jobs = e.ingest(library, [src])
        t0 = time.time()
        while time.time() - t0 < 300:
            j = next((j for j in e.status().ingest if j.library == jobs[0]["library"] and j.job == jobs[0]["job"]), None)
            if j and j.state in ("done", "rejected", "failed"):
                break
            time.sleep(0.2)
        c.expect(j.state == "done", f"the picture ingested ({j.state}: {j.note})")
        e.close_project()
        path = os.path.join(a.dir, "inspector.ebp")
        for ext in ("", "-wal", "-shm"):
            if os.path.exists(path + ext):
                os.remove(path + ext)
        shutil.rmtree(os.path.splitext(path)[0] + " Bins", ignore_errors=True)
        e.open_project(path)
        clip = e.add_clip("greys", j.key)
        seq = e.add_sequence("inspect", RATE, size=(640, 360))
        e.add_track(seq, "video", "V1")
        first = e.edit_source("overwrite", seq, clip, ["V1"], 0, 24 * F, 0)["placed"][0]["item"]
        second = e.edit_source("overwrite", seq, clip, ["V1"], 0, 24 * F, 24 * F)["placed"][0]["item"]
        e.set_monitor("record")
        e.play_sequence(seq, size=(640, 360))
        e.seek_frame(10)

        app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
        dark(app)
        e.set_preference("shell.layout", L.default())
        sh = Shell(e)
        shells.append(sh)
        sh.windows[0].activateWindow()

        def settle(secs=0.3):
            t0 = time.perf_counter()
            while time.perf_counter() - t0 < secs:
                app.processEvents()
                time.sleep(0.005)

        def run(action, /, **args):
            t0 = time.perf_counter()
            r = A.ACTIONS[action].fn(A.Context(sh, sh.focused_panel()), **args)
            return r, (time.perf_counter() - t0) * 1000

        def near(a, b):
            return all(abs(x - y) < 1e-5 for x, y in zip(a, b))

        def comp(target):
            return e.compositing(target)["compositing"]

        def steady_display():
            """Waits until no refresh has been missed for half a second (10 s at most):
            the display can stall for a while (presents of 50-80 ms), and a step timed
            across a stall measures the screen."""
            quiet, t0 = time.perf_counter(), time.perf_counter()
            missed = e.status().render.missed_vsyncs
            while time.perf_counter() - quiet < 0.5 and time.perf_counter() - t0 < 10:
                settle(0.1)
                now = e.status().render.missed_vsyncs
                if now != missed:
                    missed, quiet = now, time.perf_counter()

        parts = {}  # each typed field's last change: where its time went

        def type_into(field, text):
            field.setFocus()
            t0 = time.time()
            while time.time() - t0 < 2 and app.focusWidget() is not field:
                app.processEvents()
                time.sleep(0.005)
            app.processEvents()  # a field just built is shown by its layout: hidden, the keymap has its keys
            field.selectAll()
            missed0 = e.status().render.missed_vsyncs
            t0 = time.perf_counter()
            QTest.keyClicks(field, text)
            t1 = time.perf_counter()
            QTest.keyClick(field, Q.Key.Key_Return)
            t2 = time.perf_counter()
            app.processEvents()
            ms = (time.perf_counter() - t0) * 1000
            # Where a typed change's time went, said if it is slow: the typing, the
            # change (the engine's answer and the Inspector reading it back), what was
            # waiting behind it, and the refreshes the monitors missed meanwhile (a
            # display that stalls holds the shell's drawing with it).
            parts[field] = (f"typing {(t1 - t0) * 1000:.0f} ms, the change {(t2 - t1) * 1000:.0f}, what waited behind it {ms - (t2 - t0) * 1000:.0f}; "
                            f"{e.status().render.missed_vsyncs - missed0} refreshes missed meanwhile")
            return ms

        settle(1.0)
        t0 = time.time()
        while time.time() - t0 < 3 and app.activeWindow() is None:
            app.processEvents()
            time.sleep(0.01)
        slow = []

        print("== the Inspector tab")
        run("colour.window")
        settle(0.3)
        _, ms = run("inspector.window")
        settle(0.3)
        p = I.panel(sh)
        c.expect(p is not None, "the Inspector tab opens")
        g = sh.widgets[I.PANEL].parentWidget()
        while g is not None and not hasattr(g, "indexOf"):
            g = g.parentWidget()
        c.expect(g is not None and g.indexOf(sh.widgets[C.PANEL]) >= 0, "beside Color")
        c.expect(p.items() == [first], f"on the first use ({p.items()})")
        c.expect("V1" in p.what.text() and "greys" in p.what.text(), f"saying so ({p.what.text()!r})")
        print("== sections")
        f = p.folds
        made = [k for k, x in f.items() if x.built]
        c.expect(f["transform"].is_open() and not any(f[k].built for k in ("mask", "paint", "stabilize", "matte", "frame", "compositing", "effects")),
                 f"Transform open, the other sections folded and not made yet ({made})")
        shown = [k for k, x in f.items() if x.sec.isEnabled()]
        c.expect({"transform", "mask", "paint", "frame", "compositing", "effects"} <= set(shown) and not {"inserts", "caption", "matte"} & set(shown),
                 f"a picture's sections to use; Inserts, Caption and Track matte (no other picture track) grayed ({shown})")
        c.expect(all(x.sec.isVisibleTo(p.form) for x in f.values()) and "sound clip" in f["inserts"].sec.head.toolTip(),
                 f"every header there, a grayed one saying what it is for ({f['inserts'].sec.head.toolTip()!r})")
        c.expect(not any(x.sec.dot.isVisibleTo(x.sec) for x in f.values()), "nothing set: no dots")
        QTest.mouseClick(f["compositing"].sec.head, Q.MouseButton.LeftButton)
        settle(0.1)
        kept = e.preferences(KI.FOLDS_PREF).get(KI.FOLDS_PREF) or {}
        c.expect(f["compositing"].is_open() and p.fields["opacity"].text() == "100.0" and kept.get("compositing") is True,
                 f"a click on Compositing's header opens it, made then, and it is kept open ({kept})")
        e.set_compositing([first], {"opacity": 0.5}, label="Half")
        p.refresh()
        QTest.mouseClick(f["compositing"].sec.head, Q.MouseButton.LeftButton)
        settle(0.1)
        dot = f["compositing"].sec.dot
        c.expect(not f["compositing"].is_open() and dot.isVisibleTo(f["compositing"].sec) and "opacity 50%" in dot.toolTip(),
                 f"folded again with its opacity at 50%: its dot, saying so ({dot.toolTip()!r})")
        e.undo()
        p.refresh()
        c.expect(not dot.isVisibleTo(f["compositing"].sec), "undone: no dot")
        for k in ("frame", "effects", "mask", "compositing"):
            p.open_section(k)  # the sections this check goes on to use
        settle(0.2)
        c.expect(p.fields["scale_x"].text() == "100.0" and p.fields["opacity"].text() == "100.0", "at 100% scale and opacity")
        slow.append(("open", ms))

        print("== typed")
        steady_display()
        ms = type_into(p.fields["x"], "120")
        if ms >= 100 and "; 0 refreshes missed" not in parts[p.fields["x"]]:
            print(f"  (typing a position took {ms:.0f} ms [{parts[p.fields['x']]}]: the display stalled under it, measured again)")
            steady_display()
            ms = type_into(p.fields["x"], "120")
        slow.append((f"position [{parts[p.fields['x']]}]" if ms >= 80 else "position", ms))
        type_into(p.fields["y"], "-40")
        type_into(p.fields["scale_x"], "50")
        type_into(p.fields["rotation"], "15")
        settle(0.2)
        got = comp(first)
        c.expect(got["position"] == [120, -40] and got["scale"] == [0.5, 0.5] and got["rotation"] == 15, f"the engine has them ({got['position']}, {got['scale']}, {got['rotation']})")
        c.expect(comp(second)["position"] == [0, 0], "the second use untouched")
        e.undo()
        settle(0.3)
        c.expect(comp(first)["rotation"] == 0 and comp(first)["scale"] == [0.5, 0.5], "each typed number one undo step")
        e.redo()
        settle(0.3)
        c.expect(p.locked(), "the chain link is locked at first")
        type_into(p.fields["scale_y"], "60")
        settle(0.2)
        c.expect(near(comp(first)["scale"], [0.6, 0.6]) and p.fields["scale_x"].text() == "60.0", f"locked, Scale Y sets both ({comp(first)['scale']})")
        _, ms = run("inspector.lock_scale")
        slow.append(("unlock", ms))
        c.expect(not p.locked() and not p.uniform.isChecked(), "the chain link unlocked")
        type_into(p.fields["scale_y"], "75")
        settle(0.2)
        c.expect(near(comp(first)["scale"], [0.6, 0.75]), f"unlocked, the height its own ({comp(first)['scale']})")
        run("inspector.lock_scale")
        settle(0.2)
        c.expect(p.locked() and near(comp(first)["scale"], [0.6, 0.6]), f"locked again: the height takes the width ({comp(first)['scale']})")
        run("inspector.lock_scale", on=False)
        type_into(p.fields["scale_y"], "75")
        type_into(p.fields["scale_x"], "50")
        settle(0.2)

        print("== the wheel and the sliders")
        rot = p.fields["rotation"]

        def wheel(w, notches, mods=Q.KeyboardModifier.NoModifier):
            at = QtCore.QPointF(w.width() / 2, w.height() / 2)
            def notch(up):
                ev = QtGui.QWheelEvent(at, w.mapToGlobal(at), QtCore.QPoint(), QtCore.QPoint(0, 120 if up else -120),
                                       Q.MouseButton.NoButton, mods, Q.ScrollPhase.NoScrollPhase, False)
                t0 = time.perf_counter()
                QtWidgets.QApplication.sendEvent(w, ev)
                app.processEvents()
                return (time.perf_counter() - t0) * 1000

            for _ in range(abs(notches)):
                missed0 = e.status().render.missed_vsyncs
                ms = notch(notches > 0)
                if ms >= 50:
                    # A refresh missed under the notch is counted when the next one
                    # comes: asked at once, the count had not moved yet.
                    settle(0.15)
                missed = e.status().render.missed_vsyncs - missed0
                if ms >= 50 and missed:
                    # The display stalled under it (the engine's viewers waited two
                    # refreshes and more for the screen, and the shell's drawing with
                    # them): not the Inspector's time. Taken back and measured again
                    # once no refresh has been missed for half a second.
                    print(f"  (a wheel notch took {ms:.0f} ms while the display missed {missed} refreshes: taken back and measured again)")
                    notch(notches < 0)
                    steady_display()
                    ms = notch(notches > 0)
                slow.append(("wheel notch", ms))

        wheel(rot, 3)
        settle(0.8)
        c.expect(comp(first)["rotation"] == 18, f"three notches up over Rotation: 15 to 18 degrees ({comp(first)['rotation']})")
        wheel(p.sliders["rotation"], -2, Q.KeyboardModifier.ShiftModifier)
        settle(0.8)
        c.expect(abs(comp(first)["rotation"] - 17.8) < 1e-6, f"two down over its slider with Shift: a tenth each, 17.8 ({comp(first)['rotation']})")
        e.undo()
        settle(0.3)
        c.expect(comp(first)["rotation"] == 18, f"a run of notches is one undo step ({comp(first)['rotation']})")
        sl = p.sliders["rotation"]
        mid = QtCore.QPoint(sl.width() // 2, sl.height() // 2)
        dx = (sl.width() - 12) // 8  # an eighth of the groove, in whole pixels
        QTest.mousePress(sl, Q.MouseButton.LeftButton, Q.KeyboardModifier.NoModifier, mid)
        QTest.mouseMove(sl, mid + QtCore.QPoint(dx, 0))
        QTest.mouseRelease(sl, Q.MouseButton.LeftButton, Q.KeyboardModifier.NoModifier, mid + QtCore.QPoint(dx, 0))
        settle(0.3)
        got = comp(first)["rotation"]
        want = 18 + dx / (sl.width() - 12) * 360  # 63 on a wide slider; a narrow one's whole pixels fall short of the eighth
        c.expect(abs(got - want) < 1.5 and abs(want - 63) < 4, f"its slider dragged an eighth of its 360 degrees: 18 to {want:.0f} ({got}, {sl.width()} px)")
        QTest.mouseDClick(sl, Q.MouseButton.LeftButton, Q.KeyboardModifier.NoModifier, mid)
        settle(0.3)
        c.expect(comp(first)["rotation"] == 0, f"double-click the slider: 0 again ({comp(first)['rotation']})")
        type_into(rot, "15")
        settle(0.2)

        print("== a drag on Opacity's name")
        name = next(w for w in p.form.findChildren(QtWidgets.QLabel) if getattr(w, "field", None) is p.fields["opacity"])
        mid = name.rect().center()

        def drag(dx, mods=Q.KeyboardModifier.NoModifier, steps=10):
            """Drag Opacity's name dx pixels in `steps` moves; the slowest move's ms."""
            took = []
            QTest.mousePress(name, Q.MouseButton.LeftButton, Q.KeyboardModifier.NoModifier, mid)
            for k in range(1, steps + 1):
                at = QtCore.QPointF(mid.x() + dx * k / steps, mid.y())
                ev = QtGui.QMouseEvent(QtCore.QEvent.Type.MouseMove, at, name.mapToGlobal(at), Q.MouseButton.NoButton, Q.MouseButton.LeftButton, mods)
                t0 = time.perf_counter()
                QtWidgets.QApplication.sendEvent(name, ev)
                app.processEvents()
                took.append((time.perf_counter() - t0) * 1000)
            QTest.mouseRelease(name, Q.MouseButton.LeftButton, Q.KeyboardModifier.NoModifier, mid + QtCore.QPoint(dx, 0))
            settle(0.3)
            return max(took)

        ms = drag(-40)
        op = comp(first)["opacity"]
        c.expect(abs(op - 0.8) < 0.011, f"dragged 40 pixels left: 80% ({op})")
        slow.append(("drag step", ms))
        e.undo()
        settle(0.3)
        c.expect(comp(first)["opacity"] == 1, f"one undo step ({comp(first)['opacity']})")
        drag(-40)
        drag(-40)
        op = comp(first)["opacity"]
        c.expect(abs(op - 0.6) < 0.011, f"two drags of 40: 60% ({op})")
        drag(40, Q.KeyboardModifier.ShiftModifier)
        op = comp(first)["opacity"]
        c.expect(abs(op - 0.62) < 0.006, f"Shift: a tenth as far, 62% ({op})")
        QTest.mouseDClick(name, Q.MouseButton.LeftButton, Q.KeyboardModifier.NoModifier, mid)
        settle(0.3)
        c.expect(comp(first)["opacity"] == 1, f"double-click: 100% again ({comp(first)['opacity']})")

        print("== blend, alpha, flip")
        b = p.blend
        b.setCurrentIndex(b.findData("multiply"))
        b.activated.emit(b.currentIndex())
        p.alpha.setCurrentIndex(p.alpha.findData("ignore"))
        p.alpha.activated.emit(p.alpha.currentIndex())
        settle(0.2)
        got = comp(first)
        c.expect(got["blend"] == "multiply" and got["alpha"] == "ignore", f"Blend and Alpha set ({got['blend']}, {got['alpha']})")
        _, ms = run("inspector.flip_horizontal")
        slow.append(("flip", ms))
        run("inspector.flip_vertical")
        settle(0.2)
        c.expect(comp(first)["flip"] == [True, True] and p.flips[0].isChecked() and p.flips[1].isChecked(), "flipped and flopped, the buttons lit")
        run("inspector.flip_vertical")
        c.expect(comp(first)["flip"] == [True, False], "flop again: back")

        print("== both chosen")
        tl = C.timeline_panel(sh)
        e.set_compositing(second, {"position": [0, 30]})
        tl.selected = {first, second}
        settle(0.5)
        c.expect(sorted(p.items()) == sorted([first, second]), f"both ({p.items()})")
        c.expect("2 items" in p.what.text(), f"saying so ({p.what.text()!r})")
        c.expect(p.fields["x"].text() == "" and p.fields["y"].text() == "" and p.fields["rotation"].text() == "", "where they differ, blank")
        c.expect(p.fields["opacity"].text() == "100.0", "where they share it, shown")
        ms = type_into(p.fields["x"], "10")
        slow.append(("both", ms))
        settle(0.2)
        c.expect(comp(first)["position"] == [10, -40] and comp(second)["position"] == [10, 30], f"x given to both, each keeping its y ({comp(first)['position']}, {comp(second)['position']})")
        e.undo()
        settle(0.3)
        c.expect(comp(first)["position"] == [120, -40] and comp(second)["position"] == [0, 30], "one undo step for both")
        tl.selected = {first}
        settle(0.5)

        print("== border and shadow")
        p.switches["border"].click()
        settle(0.2)
        got = comp(first)
        c.expect(got["border"] and p.switches["border"].isChecked(), "the Border box turns it on")
        type_into(p.fields["border_width"], "6")
        type_into(p.fields["corner_radius"], "12")
        p.places.setCurrentIndex(p.places.findData("inside"))
        p.places.activated.emit(p.places.currentIndex())
        sh.answers.append([1.0, 0.5, 0.0])
        p.choose_colour("border")
        # The switch is timed as its own step and let finish: its refresh came under the
        # first wheel notch after it, which then read 65 to 70 ms.
        t0 = time.perf_counter()
        p.switches["shadow"].click()
        app.processEvents()
        slow.append(("shadow on", (time.perf_counter() - t0) * 1000))
        settle(0.1)
        wheel(p.fields["shadow_distance"], 5)
        settle(0.8)
        got = comp(first)
        c.expect(got["border_width"] == 6 and got["corner_radius"] == 12 and got["border_place"] == "inside" and near(got["border_colour"], [1.0, 0.5, 0.0]),
                 f"its width, the corners, inside, its color ({got['border_width']}, {got['corner_radius']}, {got['border_place']}, {got['border_colour']})")
        c.expect(got["shadow"] and got["shadow_distance"] == 15, f"the shadow on, five notches further: 15 pixels ({got['shadow_distance']})")
        _, ms = run("inspector.reset_frame")
        slow.append(("reset frame", ms))
        got = comp(first)
        c.expect(not got["border"] and not got["shadow"] and got["corner_radius"] == 0 and got["blend"] == "multiply", "Reset border and shadow: off, the blend kept")
        e.set_compositing(first, {"border": True, "shadow": True})

        print("== effects and a mask")
        run("inspector.add_blur")
        got = comp(first)["effects"]
        c.expect(len(got) == 1 and got[0]["effect"] == "blur" and got[0]["radius"] == 10 and p.fx_fields[(0, "radius")].number() == 10,
                 f"Add a blur: one, 10 pixels, shown ({got})")
        type_into(p.fx_fields[(0, "radius")], "4")
        run("inspector.add_vignette")
        got = comp(first)["effects"]
        c.expect([x["effect"] for x in got] == ["blur", "vignette"] and got[0]["radius"] == 4, f"its radius typed, a vignette after it ({got})")
        p.effect_move(1, -1)
        settle(0.2)
        p.fx_fields[(0, "on")].click()
        settle(0.2)
        got = comp(first)["effects"]
        c.expect([x["effect"] for x in got] == ["vignette", "blur"] and not got[0]["on"], f"moved up, then turned off ({got})")
        wheel(p.fx_fields[(1, "radius")], 3)
        settle(0.8)
        c.expect(comp(first)["effects"][1]["radius"] == 7, f"three notches on the blur's radius: 7 ({comp(first)['effects'][1]['radius']})")
        p.effect_remove(0)
        settle(0.2)
        got = comp(first)["effects"]
        c.expect([x["effect"] for x in got] == ["blur"], f"✕ takes one off ({got})")
        e.undo()
        p.refresh()
        c.expect(len(comp(first)["effects"]) == 2 and len([k for k in p.fx_fields if k[1] == "on"]) == 2, "undone, it is back, its rows too")
        run("inspector.remove_effects")
        c.expect(comp(first)["effects"] == [] and not [k for k in p.fx_fields if k[1] == "on"], "Remove all effects")
        run("inspector.add_mask_ellipse")
        settle(0.3)
        ms = p.mask_stack
        sid = ms.chosen
        ms.params["w"].number.setText("30")
        ms.params["w"].number.editingFinished.emit()
        ms.rows[sid].invert.click()
        settle(0.3)
        got = e.matte(first)["sources"]
        c.expect([x["kind"] for x in got] == ["ellipse"] and near(got[0]["size"], [0.3, 0.5]) and got[0]["invert"],
                 f"an ellipse in the mask's stack, 30% wide, inverted ({got})")
        run("inspector.reset_mask")
        c.expect(e.matte(first)["sources"] == [] and comp(first)["mask_shape"] == "none", "Remove the mask")
        v2 = e.add_track(seq, "video", "V2")
        p.refresh()
        settle(0.3)  # the timeline has the new track
        p.refresh()
        c.expect(p.folds["matte"].sec.isEnabled() and not p.folds["matte"].built, "a second picture track: Track matte to use, folded")
        p.open_section("matte")
        offered = [p.matte_track.itemData(i) for i in range(p.matte_track.count())]
        c.expect(offered == [0, v2], f"Track matte From offers None and V2, not the item's own V1 ({offered})")
        p.matte_track.setCurrentIndex(1)
        p.matte_track.activated.emit(1)
        p.matte_mode.setCurrentIndex(p.matte_mode.findData("luma_inverted"))
        p.matte_mode.activated.emit(p.matte_mode.currentIndex())
        settle(0.3)
        got = comp(first)
        tl = C.timeline_panel(sh)
        tl.load()
        settle(0.3)
        c.expect(got["matte_track"] == v2 and got["matte"] == "luma_inverted" and v2 in tl.matte_tracks(),
                 f"a track matte from V2 by its darkness; the timeline marks V2 a matte ({got['matte_track']}, {got['matte']}, {tl.matte_tracks()})")
        p.matte_show.click()
        settle(0.3)
        c.expect(e.compositing(v2)["matte_shown"] and p.matte_show.isChecked(), "Show it too: V2's own picture shown as well")
        run("inspector.show_matte_track")
        c.expect(not e.compositing(v2)["matte_shown"], "Show the matte track too, again: not shown")
        run("inspector.reset_matte")
        c.expect(comp(first)["matte_track"] == 0 and not p.matte_show.isEnabled(), "Remove the track matte")
        e.remove_track(seq, v2)
        p.refresh()
        run("inspector.add_mosaic")

        print("== copy and paste settings")
        tl.selected = {first}
        settle(0.3)
        _, ms = run("inspector.copy_settings")
        slow.append(("copy", ms))
        e.set_compositing(second, {}, replace=True)
        e.set_correction(first, {"saturation": 0.5})
        run("inspector.copy_settings")
        tl.selected = {second}
        settle(0.3)
        _, ms = run("inspector.paste_settings")
        slow.append(("paste", ms))
        got, want = comp(second), comp(first)
        c.expect(got == want and got["border"] and e.correction(second)["correction"]["saturation"] == 0.5,
                 f"pasted: the second has the first's Transform, blend and correction ({got['scale']}, {got['blend']})")
        e.undo()
        settle(0.3)
        c.expect(not e.compositing(second)["set"] and not e.correction(second)["set"], "one undo step")
        sh.answers.append(["compositing"])
        run("inspector.paste_settings_choose")
        got = comp(second)
        c.expect(got["blend"] == want["blend"] and got["opacity"] == want["opacity"] and got["position"] == [0, 0] and not e.correction(second)["set"],
                 f"Paste settings… with opacity and blend alone: those, nothing else ({got['blend']}, {got['position']})")
        run("inspector.paste_settings")
        c.expect(comp(second)["position"] == [0, 0], "Paste settings then pastes what was chosen last")
        e.set_compositing(second, {}, replace=True)
        e.set_correction(first, {}, replace=True)
        e.set_compositing(first, {"border": False, "shadow": False})
        tl.selected = {first}
        settle(0.5)

        print("== resets")
        _, ms = run("inspector.reset_transform")
        slow.append(("reset", ms))
        got = comp(first)
        c.expect(got["position"] == [0, 0] and got["scale"] == [1, 1] and got["flip"] == [False, False] and got["blend"] == "multiply",
                 "Reset Transform keeps the blend")
        run("inspector.reset_compositing")
        c.expect(comp(first)["effects"] != [], "Reset opacity and blend keeps the effects")
        run("inspector.remove_effects")
        c.expect(not e.compositing(first)["set"], "Reset opacity and blend, Remove all effects: nothing set")

        print("== handles on the record monitor")
        from editbrain_shell import transforming as T
        tf = sh.transform_show
        c.expect(tf is not None and tf.item == first, f"the Inspector's item is shown on the record monitor ({tf and tf.item})")
        pic = T.picture(sh)
        e.set_compositing(first, {"scale": 0.5})
        p.refresh()
        settle(0.3)
        tf = sh.transform_show

        def at_canvas(cx, cy):
            """The picture widget's point showing canvas point (cx, cy)."""
            cw, ch = tf.info["canvas"]
            dpr = pic.devicePixelRatioF()
            W, H = pic.width() * dpr, pic.height() * dpr
            k = min(W / cw, H / ch)
            x0, y0 = (W - cw * k) / 2, (H - ch * k) / 2
            return QtCore.QPointF((x0 + cx * k) / dpr, (y0 + cy * k) / dpr), dpr / k

        def mouse(kind, at, mods=Q.KeyboardModifier.NoModifier):
            Ty = QtCore.QEvent.Type
            ty = {"press": Ty.MouseButtonPress, "move": Ty.MouseMove, "release": Ty.MouseButtonRelease}[kind]
            button = Q.MouseButton.NoButton if kind == "move" else Q.MouseButton.LeftButton
            ev = QtGui.QMouseEvent(ty, at, pic.mapToGlobal(at), button, Q.MouseButton.LeftButton if kind != "release" else Q.MouseButton.NoButton, mods)
            QtWidgets.QApplication.sendEvent(pic, ev)
            app.processEvents()

        def hand_drag(start, end, mods=Q.KeyboardModifier.NoModifier):
            a, k = at_canvas(*start)
            b, _ = at_canvas(*end)
            mouse("press", a, mods)
            for i in range(1, 6):
                mouse("move", a + (b - a) * (i / 5), mods)
            mouse("release", b, mods)
            settle(0.3)

        corners = tf.info["corners"]
        cx, cy = tf.info["anchor_at"]
        c.expect(abs(corners[0][0] - 160) < 0.5 and abs(corners[0][1] - 90) < 0.5, f"at half size its top left is at (160, 90) ({corners[0]})")
        hand_drag((cx, cy), (cx + 60, cy + 20))
        got = comp(first)["position"]
        c.expect(abs(got[0] - 60) < 1.5 and abs(got[1] - 20) < 1.5, f"dragged inside: moved (60, 20) ({got})")
        e.undo()
        settle(0.3)
        c.expect(comp(first)["position"] == [0, 0], "one undo step")
        p.refresh()
        settle(0.2)
        tf = sh.transform_show
        tr = tf.info["corners"][2]
        hand_drag(tuple(tr), (cx + (tr[0] - cx) * 1.5, cy + (tr[1] - cy) * 1.5))
        got = comp(first)["scale"]
        c.expect(abs(got[0] - 0.75) < 0.01 and abs(got[1] - 0.75) < 0.01, f"a corner dragged half as far again: 75% ({got})")
        p.refresh()
        settle(0.2)
        tf = sh.transform_show
        tr = tf.info["corners"][1]
        # 15 screen pixels past the corner, away from the anchor: past the scale handle,
        # within reach of turning.
        _, kk = at_canvas(0, 0)
        dd = math.hypot(tr[0] - cx, tr[1] - cy)
        out = (tr[0] + (tr[0] - cx) / dd * 15 * kk, tr[1] + (tr[1] - cy) / dd * 15 * kk)
        ang = math.atan2(out[1] - cy, out[0] - cx) + math.radians(30)
        r = math.hypot(out[0] - cx, out[1] - cy)
        hand_drag(out, (cx + r * math.cos(ang), cy + r * math.sin(ang)), Q.KeyboardModifier.ShiftModifier)
        got = comp(first)["rotation"]
        c.expect(got == 30, f"just past a corner, turned 30 degrees with Shift (by 15s) ({got})")
        e.set_compositing(first, {}, replace=True)

        print("== linear light")
        run("inspector.linear_blend")
        c.expect(e.compositing(seq)["linear"], "the sequence blends in linear light")
        run("inspector.linear_blend")
        c.expect(not e.compositing(seq)["linear"], "and back")

        print("== a section's right-click")
        def menu_of(do, then=None):
            """The entries of the menu `do` opens; `then` is chosen."""
            seen = []

            def look():
                m = QtWidgets.QApplication.activePopupWidget()
                if m is None:
                    QtCore.QTimer.singleShot(20, look)
                    return
                seen.extend(q.text().split("\t")[0] for q in m.actions() if q.text())
                act = next((q for q in m.actions() if q.text().split("\t")[0] == then), None) if then else None
                m.hide()
                if act is not None:
                    act.trigger()
            QtCore.QTimer.singleShot(50, look)
            do()
            settle(0.2)
            return seen
        root = p.form.parentWidget()
        tf = p.folds["transform"]
        if not tf.sec.is_open():
            tf.sec.toggle()
            settle(0.2)
        head = tf.sec.mapTo(root, QtCore.QPoint(40, 8))
        got = menu_of(lambda: p.menu_at(root, head))
        c.expect("Reset the Transform" in got and any(x.startswith("Flip") for x in got) and "Fold this section" in got and not any("mask" in x.lower() or "OpenFX" in x for x in got),
                 f"on Transform's header: Transform's own commands and Fold this section, not the other sections' ({got})")
        got = menu_of(lambda: p.menu_at(root, head), then="Fold this section")
        c.expect(not tf.sec.is_open(), "Fold this section folds it")
        got = menu_of(lambda: p.menu_at(root, head), then="Open this section")
        c.expect(tf.sec.is_open() and "Open this section" in got, f"and Open this section opens it again ({got})")
        whole = menu_of(lambda: p.panel_menu(root.mapToGlobal(QtCore.QPoint(4, 4))))
        c.expect("Effects" in whole and any("mask" in x.lower() for x in whole), f"the whole panel's menu still has every section's ({whole})")
        rot = p.fields["rotation"]
        rot.changed(30)
        settle(0.3)
        on_row = rot.slider.mapTo(root, QtCore.QPoint(10, 8))
        got = menu_of(lambda: p.menu_at(root, on_row))
        c.expect(got[1:2] == ["Reset rotation"] and "Reset the Transform" in got, f"on a setting's row: its own reset first, then the section's ({got})")
        menu_of(lambda: p.menu_at(root, on_row), then="Reset rotation")
        settle(0.3)
        p.refresh()
        c.expect(rot.number() == 0, f"Reset rotation puts that one setting back ({rot.number()})")
        got = menu_of(lambda: p.menu_at(root, head))
        c.expect(not any(x.startswith("Reset rotation") for x in got), f"off the rows there is no setting's reset ({got})")

        print("== following")
        tl.selected = set()
        e.seek_frame(30)
        settle(0.5)
        c.expect(p.items() == [second], f"parked at frame 30, the second use ({p.items()})")
        e.seek_frame(24 * 3)  # past both uses: nothing there
        settle(0.5)
        p.refresh()
        settle(0.2)
        shown = [k for k, x in p.folds.items() if x.sec.isEnabled()]
        c.expect(not p.items() and not shown and p.nothing.isVisibleTo(p.form) and "Choose a clip" in p.nothing.text(),
                 f"nothing chosen and nothing under the playhead: every section grayed, a line saying what to do ({shown})")

        print("== fast")
        for what, ms in slow:
            limit = 50 if what in ("drag step", "wheel notch") else 100
            c.expect(ms < limit, f"{what}: {ms:.0f} ms (within {limit})")
    finally:
        for s in shells:
            s.quit()
        for k, v in saved.items():
            e.set_preference(k, v)
        e.set_preference(KI.FOLDS_PREF, remove=True)
        e.close_project()
        shutil.rmtree(library, ignore_errors=True)
    print(f"inspector check: {'PASS' if not c.failures else 'FAIL'} ({len(c.failures)} failed)")
    return 1 if c.failures else 0


if __name__ == "__main__":
    sys.exit(main())
