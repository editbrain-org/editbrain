"""Correction in the shell: the Color tab, the Scopes panel and the Color layout.

    .venv/bin/python python/m8_correction_shell_check.py --dir /tmp/m8ksh

The scopes check's grays, cut in twice on V1 (frames 0 to 24 and 24 to 48), the record
monitor parked at frame 10.
- Color tab (Sequence ▸ Color tab) opens over the bins, with the tools, on the first use, on V1.
- A drag on the gain wheel is tried as it goes and kept as one undo step: the engine
  then has what the panel shows (the wheel's color, its luma unchanged); a Shift drag
  as far moves a tenth as much; double-click puts the color back; Undo takes the drag
  off at once.
- The master slider and a typed number set the wheel's red, green and blue; a slider's
  drag and double-click (saturation); bypass and back; Reset all.
- Track: the panel corrects V1 itself; This use again.
- Curves, Ranges and Secondaries are sections under the wheels, folded until opened, a
  dot on one with something set. A point added to the master curve and dragged is one
  undo step; the ranges are drawn over the frame's histogram, a boundary moved pushes
  the other rather than cross it, and a range's wheel sets that range's offset; S solos
  a range (the engine says so) and goes when the panel moves to another use; Add makes a
  secondary, its ranges and controls set from its rows; the eyedropper's pick makes one
  of the color under it, soloed; Remove takes it away.
- Copy to other uses gives the second use the first's correction.
- Parked at frame 30, stopped, it follows the second use; the first chosen in the
  timeline, it corrects that.
- The Color layout (Ctrl+Shift+C) shows the Color panel, the record monitor and the
  Scopes panel's four scopes (status scopes); a right-click's 1 scope shows the
  waveform alone; Ctrl+Shift+C again goes back to the layout before, the scopes let go.
- Each change answers within 100 ms (a drag's step within 50), the layout within 1 s:
  timed once the display presents steadily (no refresh missed for half a second).
"""

import argparse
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

LIBRARIES = test_media("m8ksh")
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
    from editbrain_shell import layout as L
    from editbrain_shell.__main__ import dark
    from editbrain_shell.shell import Shell

    Q = QtCore.Qt
    c = Check()
    e = Engine(a.socket)
    saved = e.preferences("shell.")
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
        path = os.path.join(a.dir, "correction-shell.ebp")
        for ext in ("", "-wal", "-shm"):
            if os.path.exists(path + ext):
                os.remove(path + ext)
        shutil.rmtree(os.path.splitext(path)[0] + " Bins", ignore_errors=True)
        e.open_project(path)
        clip = e.add_clip("greys", j.key)
        seq = e.add_sequence("correct", RATE, size=(640, 360))
        v1 = e.add_track(seq, "video", "V1")
        first = e.edit_source("overwrite", seq, clip, ["V1"], 0, 24 * F, 0)["placed"][0]["item"]
        second = e.edit_source("overwrite", seq, clip, ["V1"], 0, 24 * F, 24 * F)["placed"][0]["item"]
        e.set_monitor("record")
        e.play_sequence(seq, size=(640, 360))
        e.seek_frame(10)

        app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
        dark(app)
        e.set_preference("shell.layout", L.default())
        e.set_preference(C.LAYOUT, remove=True)
        e.set_preference("colour.sections_open", remove=True)  # folded, as on a first run
        sh = Shell(e)
        shells.append(sh)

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

        def near(a, b, eps=1e-5):
            """Numbers, or lists and dicts of them, alike to the engine's 32-bit floats."""
            if isinstance(a, dict) and isinstance(b, dict):
                return a.keys() == b.keys() and all(near(a[k], b[k], eps) for k in a)
            if isinstance(a, (list, tuple)) and isinstance(b, (list, tuple)):
                return len(a) == len(b) and all(near(x, y, eps) for x, y in zip(a, b))
            if isinstance(a, bool) or isinstance(b, bool) or not isinstance(a, (int, float)) or not isinstance(b, (int, float)):
                return a == b
            return abs(a - b) <= eps

        def run(action, /, **args):
            t0 = time.perf_counter()
            r = A.ACTIONS[action].fn(A.Context(sh, sh.focused_panel()), **args)
            return r, (time.perf_counter() - t0) * 1000

        def corr(target):
            return e.correction(target)["correction"]

        settle(1.0)
        # The display can stall for a while after the monitors' swapchains are made (seen:
        # presents of 50-80 ms, the open timed at 102 ms): the timings wait until
        # no refresh has been missed for half a second (10 s at most).
        quiet, t0 = time.perf_counter(), time.perf_counter()
        missed = e.status().render.missed_vsyncs
        while time.perf_counter() - quiet < 0.5 and time.perf_counter() - t0 < 10:
            settle(0.1)
            now = e.status().render.missed_vsyncs
            if now != missed:
                missed, quiet = now, time.perf_counter()
        slow = []

        print("== the Color tab")
        _, ms = run("colour.window")
        settle(0.3)
        p = C.panel(sh)
        c.expect(p is not None, "Color tab opens")
        st = next(iter(sh.stacks()), None)
        c.expect(st is not None and st.currentIndex() == 1 and st.widget(1).isAncestorOf(sh.widgets[C.PANEL]), "over the bins, with the tools")
        c.expect(p.place and p.place["item"] == first and p.target() == first, f"on the first use ({p.place})")
        c.expect("V1" in p.what.text() and "greys" in p.what.text(), f"saying so ({p.what.text()!r})")
        slow.append(("open", ms))

        print("== a wheel's drag")
        w = p.wheels["gain"]
        r = w.disc()
        mid = r.center().toPoint()
        steps = []
        QTest.mousePress(w, Q.MouseButton.LeftButton, Q.KeyboardModifier.NoModifier, mid)
        for k in range(1, 11):
            t0 = time.perf_counter()
            QTest.mouseMove(w, mid + QtCore.QPoint(2 * k, -k))
            app.processEvents()
            steps.append((time.perf_counter() - t0) * 1000)
        QTest.mouseRelease(w, Q.MouseButton.LeftButton, Q.KeyboardModifier.NoModifier, mid + QtCore.QPoint(20, -10))
        settle(0.2)
        got = corr(first)["gain"]
        want = C.join("gain", 0.0, w.chroma)
        c.expect(all(abs(x - y) < 1e-4 for x, y in zip(got, want)) and w.chroma[0] > 0 and w.chroma[1] > 0,
                 f"the engine has the wheel's color ({[round(x, 4) for x in got]})")
        luma = sum(k * (v - 1) for k, v in zip(C.LUMA, got))
        c.expect(abs(luma) < 1e-4, f"its luma unchanged ({luma:.5f})")
        c.expect(max(steps) < 50, f"each step of the drag within 50 ms (at most {max(steps):.1f})")
        e.undo()
        settle(0.2)
        c.expect(corr(first)["gain"] == [1.0, 1.0, 1.0], "Undo takes the drag off in one step")
        c.expect(w.chroma == (0.0, 0.0) or abs(w.chroma[0]) < 1e-6, f"and the wheel follows ({w.chroma})")
        far = None
        for mods in (Q.KeyboardModifier.NoModifier, Q.KeyboardModifier.ShiftModifier):
            QTest.mousePress(w, Q.MouseButton.LeftButton, mods, mid)
            to = QtCore.QPointF(mid + QtCore.QPoint(30, 0))
            app.sendEvent(w, QtGui.QMouseEvent(QtCore.QEvent.Type.MouseMove, to, w.mapToGlobal(to), Q.MouseButton.NoButton, Q.MouseButton.LeftButton, mods))
            app.processEvents()
            QTest.mouseRelease(w, Q.MouseButton.LeftButton, mods, mid + QtCore.QPoint(30, 0))
            settle(0.2)
            cb = C.split("gain", corr(first)["gain"])[1][0]
            if far is None:
                far = cb
                e.undo()
                settle(0.2)
        c.expect(far > 0 and abs(cb - far / 10) < far * 0.02, f"Shift drags a tenth as far ({far:.4f}, then {cb:.4f})")
        QTest.mouseDClick(w, Q.MouseButton.LeftButton, Q.KeyboardModifier.NoModifier, mid)
        settle(0.2)
        c.expect(corr(first)["gain"] == [1.0, 1.0, 1.0], "double-click puts the color back")

        print("== master, numbers, sliders")
        p.set_wheel("lift", master=0.1, label="Color lift")
        settle(0.1)
        c.expect(all(abs(v - 0.1) < 1e-4 for v in corr(first)["lift"]), f"the lift master lifts red, green and blue alike ({corr(first)['lift']})")
        t0 = time.perf_counter()
        p.numbers[("lift", 0)].setValue(0.3)
        ms = (time.perf_counter() - t0) * 1000
        slow.append(("typed", ms))
        settle(0.1)
        c.expect(abs(corr(first)["lift"][0] - 0.3) < 1e-4 and abs(corr(first)["lift"][1] - 0.1) < 1e-4, f"a typed red ({corr(first)['lift']})")
        s, n = p.sliders["saturation"]
        y = s.height() // 2
        QTest.mousePress(s, Q.MouseButton.LeftButton, Q.KeyboardModifier.NoModifier, QtCore.QPoint(int(s.x_of(1.0)), y))
        QTest.mouseMove(s, QtCore.QPoint(int(s.x_of(1.0)) + 30, y))
        app.processEvents()
        QTest.mouseRelease(s, Q.MouseButton.LeftButton, Q.KeyboardModifier.NoModifier, QtCore.QPoint(int(s.x_of(1.0)) + 30, y))
        settle(0.2)
        sat = corr(first)["saturation"]
        c.expect(sat > 1.05 and abs(n.value() - sat) < 1e-3, f"the saturation slider's drag ({sat:.3f}, typed box {n.value():.3f})")
        QTest.mouseDClick(s, Q.MouseButton.LeftButton, Q.KeyboardModifier.NoModifier, QtCore.QPoint(5, y))
        settle(0.2)
        c.expect(corr(first)["saturation"] == 1.0, "double-click: saturation back to 1")
        _, ms = run("colour.bypass")
        slow.append(("bypass", ms))
        c.expect(corr(first)["bypass"] is True and p.bypass.isChecked(), "bypassed")
        run("colour.bypass")
        c.expect(corr(first)["bypass"] is False and abs(corr(first)["lift"][0] - 0.3) < 1e-4, "and back, kept as it was")
        _, ms = run("colour.reset")
        slow.append(("reset", ms))
        c.expect(not e.correction(first)["set"], "Reset all: no correction")

        print("== curves, ranges and secondaries")
        S = p.sections
        c.expect(not S.built and all(sec.body.isHidden() for sec in S.sections.values()), f"three sections under the wheels, folded, nothing built ({S.built}, {[sec.body.isHidden() for sec in S.sections.values()]})")
        for key in ("curves", "ranges", "secondaries"):
            S.sections[key].toggle()
        settle(0.2)
        c.expect(S.built == {"curves", "ranges", "secondaries"} and p.histogram and len(p.histogram) == 256 and sum(p.histogram) > 0 and len(p.histogram_channels or []) == 3,
                 f"opened, they are built, with the frame's histogram and one for each of red, green and blue ({len(p.histogram or [])} bins)")
        version = e.project()["version"]
        p.begin("Color curve")
        S.editor.set([[0.5, 0.5]], None)
        S.editor.set([[0.5, 0.7]], None)
        p.finish()
        settle(0.2)
        c.expect(near(corr(first)["curves"], {"master": [[0.5, 0.7]]}) and e.project()["version"] == version + 1, f"a point added and dragged is one undo step ({corr(first)['curves']})")
        c.expect(not S.sections["curves"].dot.isHidden() and S.sections["ranges"].dot.isHidden(), "a dot on Curves, none on Ranges")
        c.expect(abs(S.curve_at_shown(0.5) - 0.7) < 1e-6 and 0.3 < S.curve_at_shown(0.25) < 0.5, "the editor draws the engine's curve through it")
        run("colour.reset_curve")
        c.expect(corr(first)["curves"] == {}, "Reset this curve takes its points off")
        S.set_range("shadows", 0.8, "Color ranges")
        r = corr(first)["ranges"]
        c.expect(near(r["shadows"], 0.8) and near(r["highlights"], 0.8), f"shadows moved past the highlights push them ({r})")
        S.set_range("shadows", 0.3, "Color ranges")
        S.set_range("highlights", 0.7, "Color ranges")
        S.range_parts[0].set_offset(0.05, (0.02, 0.0), "Color shadows")
        got = corr(first)["shadows"]
        c.expect(got and abs(sum(k * v for k, v in zip(C.LUMA, got["offset"])) - 0.05) < 1e-4 and got["offset"][2] > got["offset"][0], f"the shadows' wheel and level set their offset ({got})")
        S.range_parts[2].set_row("saturation", 0.5, "Color highlights saturation")
        c.expect(near(corr(first)["highlights"], {"saturation": 0.5}) and corr(first)["midtones"] is None, "the highlights' saturation, the midtones untouched")
        version = e.project()["version"]
        S.range_parts[0].s.click()
        settle(0.2)
        c.expect(e.correction(first)["solo"] == {"part": "shadows", "secondary": 0} and S.range_parts[0].s.isChecked() and e.project()["version"] == version, "S solos the shadows: the engine says so, the project unchanged")
        e.seek_frame(30)
        until(lambda: p.target() == second, 3.0)
        settle(0.2)
        c.expect(e.correction(first)["solo"] is None and p.solo_of == 0, "moved to the other use, the solo goes")
        e.seek_frame(10)
        until(lambda: p.target() == first, 3.0)
        settle(0.2)
        n = run("colour.add_secondary")[0]
        c.expect(n == 1 and len(corr(first)["secondaries"]) == 1 and not S.sec_form.isHidden(), f"Add makes a secondary ({corr(first)['secondaries']})")
        S.put_secondary({"hue": 120.0, "hue_width": 30.0, "luma": [0.2, 0.9]}, "Secondary")
        S.put_secondary_controls({"saturation": 0.4}, None)
        got = corr(first)["secondaries"][0]
        c.expect(near(got["hue"], 120.0, 1e-3) and near(got["luma"], [0.2, 0.9]) and near(got["controls"], {"saturation": 0.4}), f"its ranges and its controls from its rows ({got})")
        picked = e.correction(first, pick=(320, 180))["picked"]
        c.expect(len(picked["color"]) == 3 and "hue" in picked["secondary"], f"a pick reads the color before the correction ({picked['color']})")
        S.add_secondary(picked["secondary"])
        p.solo(("secondary", 2))
        settle(0.2)
        c.expect(len(corr(first)["secondaries"]) == 2 and S.sel == 1 and e.correction(first)["solo"] == {"part": "secondary", "secondary": 2}, "a secondary of the picked color, shown and soloed")
        run("colour.remove_secondary")
        c.expect(len(corr(first)["secondaries"]) == 1 and e.correction(first)["solo"] is None, "Remove takes it away, its solo with it")
        e.undo()
        settle(0.2)
        c.expect(len(corr(first)["secondaries"]) == 2, "one undo step")
        run("colour.reset")
        c.expect(not e.correction(first)["set"] and S.sections["secondaries"].dot.isHidden(), "Reset all: none of it left")

        e.set_preference("colour.sections_open", remove=True)

        print("== nothing to correct, the curves showing")
        # The panel with its curves open and nothing chosen to correct (a tool's drawer
        # opened before a sequence is in the record monitor): they draw, as straight lines.
        from editbrain_shell.kinds.correction_sections import CurveEditor
        held, p.info = p.info, None
        curves = [w for wnd in sh.windows for w in wnd.findChildren(CurveEditor) if w.isVisible()]
        drew = []
        for w in curves:
            try:
                drew.append(not w.grab().isNull() and w.points() == [])
            except Exception as ex:  # noqa: BLE001
                drew.append(repr(ex))
        p.info = held
        c.expect(curves and all(d is True for d in drew) and p.correction() == held["correction"], f"with nothing to correct the curves draw as straight lines, no error ({len(curves)} curves; {drew[:2]})")

        print("== the track")
        _, ms = run("colour.target_track")
        slow.append(("track", ms))
        c.expect(p.target() == v1 and p.modes["track"].isChecked(), "Track: the panel corrects V1")
        p.set_wheel("offset", master=0.05, label="Color offset")
        c.expect(e.correction(v1)["set"] and not e.correction(first)["set"], "on the track, the item untouched")
        e.set_correction(v1, {}, replace=True)
        run("colour.target_item")
        c.expect(p.target() == first, "This use again")

        print("== copy to the other uses")
        p.change({"saturation": 0.5}, "Color saturation")
        _, ms = run("colour.copy_to_uses")
        slow.append(("copy", ms))
        c.expect(corr(second)["saturation"] == 0.5, f"the second use has the first's ({corr(second)['saturation']})")

        print("== copy, and paste onto another clip")
        p.change({"contrast": 1.3}, "Color contrast")
        run("colour.copy")
        e.set_correction(second, {}, replace=True)
        tl = C.timeline_panel(sh)
        tl.selected = {second}
        version = e.project()["version"]
        run("colour.paste")
        c.expect(abs(corr(second)["contrast"] - 1.3) < 1e-5 and corr(second)["saturation"] == 0.5 and e.project()["version"] == version + 1,
                 f"the correction copied from the first is on the item chosen in the timeline, one step ({corr(second)['contrast']}, {corr(second)['saturation']})")
        e.set_correction(first, {}, replace=True)
        tl.selected = set()
        p.refresh()
        run("colour.paste")
        c.expect(abs(corr(first)["contrast"] - 1.3) < 1e-5, "with nothing chosen it goes onto what is being corrected")
        p.change({"contrast": 1.0}, "Color contrast")
        e.set_correction(second, {"contrast": 1.0})

        print("== a look, and what it was made for")
        lut = os.path.join(a.dir, "identity.cube")
        with open(lut, "w", encoding="utf-8") as f:
            f.write("LUT_3D_SIZE 2\n" + "".join(f"{r} {g} {b}\n" for b in (0, 1) for g in (0, 1) for r in (0, 1)))
        sh.answers = [None]
        run("colour.import_look", path=lut)
        c.expect(corr(first).get("look") is None, "asked what it was made for and put away, nothing is imported")
        sh.answers = ["rec709"]
        run("colour.import_look", path=lut)
        info = e.correction(first)
        c.expect(info["correction"]["look"] == "identity.cube" and info["lut_purposes"] == {"identity.cube": {"takes": "rec709", "gives": "rec709"}},
                 f"answered Rec. 709, it is the look, kept as made for Rec. 709 ({info['lut_purposes']})")
        items = [p.look.itemText(i) for i in range(p.look.count())]
        c.expect(items[-2:] == ["Import a LUT file…", "What this look is for…"] and p.look_note.isHidden(), f"the list offers What this look is for…; no note with ACES off ({items})")
        e.set_color_management("aces")
        settle(0.3)
        p.refresh()
        c.expect(not p.look_note.isHidden(), "in ACES, the panel says a Rec. 709 look loses what is brighter than white")
        run("colour.look_purpose", made_for="acescct")
        c.expect(e.correction(first)["lut_purposes"]["identity.cube"]["takes"] == "acescct" and p.look_note.isHidden(), "said to be made for ACEScct, the note goes")
        e.undo()
        settle(0.3)
        p.refresh()
        e.set_lut_purpose("identity.cube", clip=p.place["clip"])
        e.set_correction(first, {"look": None})

        print("== following")
        e.seek_frame(30)
        settle(0.4)
        c.expect(p.target() == second, f"parked at frame 30, the second use ({p.target()}, the second {second})")
        tl = C.timeline_panel(sh)
        tl.selected = {first}
        settle(0.5)
        c.expect(p.target() == first, "the first chosen in the timeline: the first")
        tl.selected = set()
        settle(0.5)

        print("== a corrected clip's mark in the timeline")
        def marks():
            settle(0.5)  # the timeline reads the edit
            tl.canvas.repaint()
            settle(0.1)
            return {item: off for _, item, off in tl.canvas.grade_marks}
        e.set_correction(first, {"saturation": 0.5, "bypass": False})
        on = marks()
        e.set_correction(first, {"bypass": True})
        off = marks()
        e.set_correction(first, {"bypass": False})
        c.expect(on.get(first) is False and off.get(first) is True, f"a corrected picture clip wears the color mark, struck through while bypassed ({on}, {off})")

        print("== the Color layout")
        before = sh.snapshot()
        _, ms = run("colour.layout")
        settle(1.0)
        slow.append(("layout in", ms))
        kinds = sorted(pp["kind"] for pp in L.panels(sh.snapshot()))
        c.expect(all(k in kinds for k in ("colour", "monitor", "scopes", "timeline")), f"Color, the record monitor, Scopes and the timeline ({kinds})")
        # What is at the panel's middle is its own (its visibleRegion is empty when its
        # contents fill it, shown or not).
        host = sh.widgets["colour"]
        at = host.window().childAt(host.mapTo(host.window(), host.rect().center()))
        c.expect(host.isVisible() and not sh.widgets["bins"].isVisible() and at is not None and (at is host or host.isAncestorOf(at)),
                 "the Color panel is the one shown, not the bins it is over")
        sc = e.status().scopes
        c.expect(sorted(w.kind for w in sc.windows) == sorted(["waveform", "parade", "vectorscope", "histogram"]), f"the four scopes shown ({[w.kind for w in sc.windows]})")
        scopes = sh.widgets["scopes"].instance
        scopes.set_kinds(["waveform"])
        settle(0.5)
        c.expect([w.kind for w in e.status().scopes.windows] == ["waveform"], "1 scope: the waveform alone")
        scopes.set_kinds(["waveform", "parade", "vectorscope", "histogram"])
        _, ms = run("colour.layout")
        settle(1.0)
        slow.append(("layout out", ms))
        c.expect(sorted(pp["id"] for pp in L.panels(sh.snapshot())) == sorted(pp["id"] for pp in L.panels(before)), "again: the layout before")
        c.expect(len(e.status().scopes.windows) == 0, "the scopes let go")

        print("== fast")
        for what, ms in slow:
            limit = 1000 if what.startswith("layout") else 100
            c.expect(ms < limit, f"{what}: {ms:.0f} ms (within {limit})")
    finally:
        for s in shells:
            s.quit()
        e.set_scopes([])
        e.set_preference(C.LAYOUT, remove=True)
        for k, v in saved.items():
            e.set_preference(k, v)
        e.close_project()
        shutil.rmtree(library, ignore_errors=True)
    print(f"m8 correction shell check: {'PASS' if not c.failures else 'FAIL'} ({len(c.failures)} failed)")
    return 1 if c.failures else 0


if __name__ == "__main__":
    sys.exit(main())
