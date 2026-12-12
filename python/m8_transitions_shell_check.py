"""Transitions in the shell: Quick Transition, the transition box, the timeline's band.

    .venv/bin/python python/m8_transitions_shell_check.py --dir /tmp/m8s

Two flat-color clips with sound, made here with FFmpeg, are cut together on V1 and A1
with handles either side. \\ puts the default dissolve (1 s, centered) on the cut nearest
the record monitor's playhead, quickly, and with A1 chosen too an equal-power sound
dissolve of 6 frames, both one undo step. A length the handles cannot hold is shortened, the tip
saying so. The timeline draws a band across what plays; clicking it chooses it and
Delete takes it off. Shift+\\ opens the box, which applies a kind, an exact length and
an alignment; double-clicking a band opens it showing that transition. Dragging a
band's end changes its length a frame at a time. A1's band opens the box for a sound
dissolve: its curve and the sound lengths. The palette's kinds, lengths and curves work.
Nearer an item's start or end with nothing against it, \\ fades it in or out there: B
alone on V2 in and out, its band's inner end dragged (the outer one stays at the edge),
Delete taking off only the chosen end; the first shot up from black and its sound from
silence together.
"""

import argparse
import os
import shutil
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
from check_media import fresh_library  # noqa: E402
from editbrain.client import Engine, test_media  # noqa: E402
from m7_shell_check import Check  # noqa: E402

LIBRARIES = test_media("m8ts")
FLICKS = 705_600_000
RATE = (24000, 1001)
F = FLICKS * 1001 // 24000
CUT = 96
BACKSLASH_SCAN = 51  # the X11 key code of \ (US)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--socket")
    a = ap.parse_args()
    from PySide6 import QtCore, QtGui, QtWidgets
    from PySide6.QtTest import QTest
    from editbrain_shell import actions as A
    from editbrain_shell import layout as L
    from editbrain_shell import transitions as TR
    from editbrain_shell.__main__ import dark
    from editbrain_shell.shell import Shell

    c = Check()
    e = Engine(a.socket)
    saved = e.preferences("shell.")
    os.makedirs(a.dir, exist_ok=True)
    srcs = []
    for name, colour in (("blue", "0x3060a0"), ("orange", "0xc08040")):
        src = os.path.join(a.dir, f"flat_{name}.mov")
        if not os.path.isfile(src):
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"color=c={colour}:s=640x360:r=24000/1001",
                            "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000", "-t", "10",
                            "-c:v", "libx264", "-g", "6", "-pix_fmt", "yuv420p", "-c:a", "pcm_s24le", src], check=True)
        srcs.append(src)
    library = fresh_library(LIBRARIES)
    shells = []
    try:
        keys = []
        for src in srcs:
            jobs = e.ingest(library, [src])
            t0 = time.time()
            while time.time() - t0 < 300:
                j = next((j for j in e.status().ingest if j.library == jobs[0]["library"] and j.job == jobs[0]["job"]), None)
                if j and j.state in ("done", "rejected", "failed"):
                    break
                time.sleep(0.2)
            keys.append(j.key)
        e.close_project()
        path = os.path.join(a.dir, "transitions-shell.ebp")
        for ext in ("", "-wal", "-shm"):
            if os.path.exists(path + ext):
                os.remove(path + ext)
        shutil.rmtree(os.path.splitext(path)[0] + " Bins", ignore_errors=True)
        e.open_project(path)
        e.set_preference(TR.DEFAULTS, remove=True)
        clip_a, clip_b = e.add_clip("A", keys[0]), e.add_clip("B", keys[1])
        seq = e.add_sequence("dissolves", RATE, size=(640, 360))
        v1 = e.add_track(seq, "video", "V1")
        a1 = e.add_track(seq, "audio", "A1")
        e.edit_source("overwrite", seq, clip_a, ["V1", "A1"], 48 * F, CUT * F, 0)
        e.edit_source("overwrite", seq, clip_b, ["V1", "A1"], 48 * F, CUT * F, CUT * F)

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

        def until(f, secs=3.0):
            t0 = time.perf_counter()
            while time.perf_counter() - t0 < secs:
                app.processEvents()
                v = f()
                if v:
                    return v
                time.sleep(0.005)
            return None

        def run(action, /, **args):
            return A.ACTIONS[action].fn(A.Context(sh, sh.focused_panel()), **args)

        def backslash(shift=False):
            """\\ as a keyboard sends it: by its key code, which names it with Shift too."""
            w = app.focusWidget() or sh.windows[0]
            mods = QtCore.Qt.KeyboardModifier.ShiftModifier if shift else QtCore.Qt.KeyboardModifier.NoModifier
            key, text = (QtCore.Qt.Key.Key_Bar, "|") if shift else (QtCore.Qt.Key.Key_Backslash, "\\")
            for kind in (QtCore.QEvent.Type.KeyPress, QtCore.QEvent.Type.KeyRelease):
                app.sendEvent(w, QtGui.QKeyEvent(kind, key, mods, BACKSLASH_SCAN, 0, 0, text))

        def rows(track=None):
            """The transitions on V1 (or `track`, or all with track=0)."""
            want = v1 if track is None else track
            return [r for r in e.transitions(seq) if want == 0 or r["track"] == want]

        def covers_a_monitor(w):
            from editbrain.qt import Monitor as Picture
            win = sh.windows[0]
            r = QtCore.QRect(w.mapTo(win, QtCore.QPoint(0, 0)), w.size())
            return any(QtCore.QRect(p.mapTo(win, QtCore.QPoint(0, 0)), p.size()).intersects(r)
                       for p in win.findChildren(Picture) if p.isVisible() and getattr(p, "_engine", None) is not None)

        e.set_monitor("record")
        e.play_sequence(seq, size=(640, 360))
        e.seek_frame(CUT + 5)
        settle(1.0)
        tl = sh.widgets["timeline"].instance
        sh.focus("timeline")
        tl.canvas.setFocus()
        settle(0.3)

        print("== Quick Transition")
        undo0 = e.project()["undo"]
        t = time.perf_counter()
        backslash()
        ms = (time.perf_counter() - t) * 1e3
        r = rows()
        c.expect(len(r) == 1 and (r[0]["track"], r[0]["kind"], r[0]["frames"], r[0]["before"], r[0]["after"]) == (v1, "dissolve", 24, 12, 12),
                 f"\\ puts a dissolve of 1 s (24 frames), centered, on the cut nearest the playhead ({r})")
        c.expect(ms < 50, f"in {ms:.1f} ms (under 50)")
        r = rows(a1)
        c.expect(len(r) == 1 and (r[0]["kind"], r[0]["curve"], r[0]["frames"], r[0]["before"], r[0]["after"]) == ("dissolve", "equal_power", 6, 3, 3),
                 f"and with A1 chosen too, an equal-power sound dissolve of 6 frames there ({r})")
        undo = e.project()["undo"]
        e.undo()
        c.expect(rows(0) == [] and undo != undo0, f"both one undo step ({undo!r})")

        print("== while playing")
        e.seek_frame(CUT - 60)
        e.play()
        settle(1.0)
        missed0 = e.status().render.missed_vsyncs
        t = time.perf_counter()
        backslash()
        ms = (time.perf_counter() - t) * 1e3
        settle(1.0)
        missed = e.status().render.missed_vsyncs - missed0
        e.pause()
        settle(0.3)
        r = rows()
        c.expect(len(r) == 1 and len(rows(a1)) == 1 and ms < 50 and missed == 0, f"\\ while playing: on in {ms:.1f} ms, {missed} vsyncs missed ({r})")
        e.undo()
        e.seek_frame(CUT + 5)
        settle(0.5)

        print("== shortened")
        run("transition.picture_length_5s")
        backslash()
        r = rows()
        c.expect(r and (r[0]["frames"], r[0]["before"], r[0]["after"], r[0]["shortened"]) == (120, 48, 60, True),
                 f"5 s asked, B has 48 frames before its in: 48 before the cut and 60 after ({r})")
        c.expect("shortened" in (sh.tip.text() if sh.tip else ""), f"and the tip says so ({sh.tip.text() if sh.tip else None!r})")
        c.expect(sh.tip is not None and not covers_a_monitor(sh.tip), "the tip covers no monitor (one that did would cost 80 ms)")
        run("transition.picture_length_1s")

        print("== the band")
        settle(0.3)
        tl.load()
        settle(0.2)
        lane = next((top, lh) for tr, top, lh in tl.canvas.lanes() if tr["id"] == v1)
        row = tl.transitions[v1][0]
        band = tl.canvas.band(row, *lane)
        c.expect(abs(band.width() - 108 * F / tl.fpp) < 2, f"the band is as wide as what plays, 108 frames ({band.width():.1f} px at {F / tl.fpp:.2f} px a frame)")
        QTest.mouseClick(tl.canvas, QtCore.Qt.MouseButton.LeftButton, QtCore.Qt.KeyboardModifier.NoModifier, band.center().toPoint() + QtCore.QPoint(15, 0))
        settle(0.1)
        c.expect(tl.chosen_transition == (v1, row["item"], ""), f"clicking it chooses it ({tl.chosen_transition})")
        QTest.keyClick(tl.canvas, QtCore.Qt.Key.Key_Delete)
        c.expect(until(lambda: rows() == []) is not None or rows() == [], "Delete takes it off")

        print("== the box")
        e.seek_frame(CUT - 3)
        settle(0.3)
        t = time.perf_counter()
        backslash(shift=True)
        ms = (time.perf_counter() - t) * 1e3
        c.expect(ms < 40, f"in {ms:.1f} ms (under 40: no window of its own)")
        box = until(lambda: next((w for w in sh.windows[0].findChildren(TR.TransitionBox) if w.isVisible()), None))
        c.expect(box is not None, "Shift+\\ opens the transition box")
        if box is not None:
            c.expect(not covers_a_monitor(box), f"clear of the monitors ({box.geometry().getRect()})")
            box.frames.setFocus()
            box.frames.selectAll()
            QTest.keyClicks(box.frames, "36")
            c.expect(box.frames.value() == 36, f"typing into its frames takes the keys, not the keymap ({box.frames.value()})")
            QTest.keyClick(box.frames, QtCore.Qt.Key.Key_Escape)
            c.expect(until(lambda: not box.isVisible()) is not None and rows() == [], "Esc closes it, nothing done")
            # Enter, with the box as it opens (its Kind list has the focus), applies.
            backslash(shift=True)
            box = until(lambda: next((w for w in sh.windows[0].findChildren(TR.TransitionBox) if w.isVisible()), None))
            box.kind.setCurrentIndex(list(TR.KINDS).index("dip_black"))
            QTest.keyClick(QtWidgets.QApplication.focusWidget() or box.kind, QtCore.Qt.Key.Key_Return)
            settle(0.4)
            r = rows()
            popup = QtWidgets.QApplication.activePopupWidget()
            if popup is not None:
                popup.hide()
            c.expect(bool(r) and r[0]["kind"] == "dip_black" and not box.isVisible() and popup is None,
                     f"Enter in the box as it opens applies what it shows and closes it ({r}, the box showing: {box.isVisible()}, a list open: {popup is not None})")
            if box.isVisible():
                box.close()
            if r:
                e.undo()
            settle(0.3)
            c.expect(rows() == [], "and undone, it is off again")
            backslash(shift=True)
            box = until(lambda: next((w for w in sh.windows[0].findChildren(TR.TransitionBox) if w.isVisible()), None))
            box.kind.setCurrentIndex(list(TR.KINDS).index("wipe_left"))
            box.frames.setValue(30)
            box.align.setCurrentIndex(list(TR.ALIGNS).index("start"))
            box.findChild(QtWidgets.QPushButton, "apply").click()
            r = rows()
            c.expect(r and (r[0]["kind"], r[0]["frames"], r[0]["align"], r[0]["before"], r[0]["after"]) == ("wipe_left", 30, "start", 0, 30),
                     f"Apply puts on a wipe of exactly 30 frames starting at the cut ({r})")
        tl.load()
        settle(0.2)
        row = tl.transitions[v1][0]
        band = tl.canvas.band(row, *lane)
        QTest.mouseDClick(tl.canvas, QtCore.Qt.MouseButton.LeftButton, QtCore.Qt.KeyboardModifier.NoModifier, band.center().toPoint())
        box = until(lambda: next((w for w in sh.windows[0].findChildren(TR.TransitionBox) if w.isVisible()), None))
        c.expect(box is not None and box.kind.currentData() == "wipe_left" and box.frames.value() == 30 and box.align.currentData() == "start",
                 "double-clicking the band opens the box showing it")
        if box is not None:
            box.close()

        print("== dragging its end")
        px = F / tl.fpp
        y = int(band.center().y())
        x0 = int(band.right())
        QTest.mousePress(tl.canvas, QtCore.Qt.MouseButton.LeftButton, QtCore.Qt.KeyboardModifier.NoModifier, QtCore.QPoint(x0, y))
        for step in range(1, 6):
            QTest.mouseMove(tl.canvas, QtCore.QPoint(x0 + round(10 * px * step / 5), y))
            settle(0.02)
        QTest.mouseRelease(tl.canvas, QtCore.Qt.MouseButton.LeftButton, QtCore.Qt.KeyboardModifier.NoModifier, QtCore.QPoint(x0 + round(10 * px), y))
        r = until(lambda: [q for q in rows() if q["frames"] == 40]) or rows()
        c.expect(r and (r[0]["frames"], r[0]["after"]) == (40, 40), f"dragging its end 10 frames later makes it 40 frames ({r})")

        print("== a sound dissolve's box")
        tl.load()
        settle(0.2)
        alane = next((top, lh) for tr, top, lh in tl.canvas.lanes() if tr["id"] == a1)
        arow = tl.transitions[a1][0]
        aband = tl.canvas.band(arow, *alane)
        QTest.mouseDClick(tl.canvas, QtCore.Qt.MouseButton.LeftButton, QtCore.Qt.KeyboardModifier.NoModifier, aband.center().toPoint())
        box = until(lambda: next((w for w in sh.windows[0].findChildren(TR.TransitionBox) if w.isVisible()), None))
        c.expect(box is not None and box.sound and box.kind.count() == 1 and box.curve.currentData() == "equal_power"
                 and [b.text() for b in box.findChildren(QtWidgets.QToolButton)] == [label for label, _ in TR.SOUND_LENGTHS],
                 "double-clicking A1's band: the box for a sound dissolve (dissolve only, its curve, the sound lengths)")
        if box is not None:
            box.curve.setCurrentIndex(box.curve.findData("linear"))
            box.findChild(QtWidgets.QToolButton, "length_1 s").click()
            box.findChild(QtWidgets.QPushButton, "apply").click()
        r = rows(a1)
        c.expect(r and (r[0]["curve"], r[0]["frames"]) == ("linear", 24), f"Apply: a linear dissolve of 1 s on A1 ({r})")
        tl.load()  # the bands come aside (aside.py), a moment after
        named = until(lambda: tl.transitions.get(a1) and TR.name_of(tl.transitions[a1][0], True) == "Dissolve (linear)")
        c.expect(bool(named), "its band is named with its curve")

        print("== the palette's kinds")
        run("transition.dip_black")
        r = rows()
        c.expect(r and (r[0]["kind"], r[0]["frames"]) == ("dip_black", 24), f"Transition: Dip to black, the default length ({r})")
        c.expect(rows(a1) and rows(a1)[0]["curve"] == "linear", "a dip leaves the sound dissolve as it was")
        run("transition.sound_curve_linear")
        run("transition.dissolve")
        r = rows(a1)
        c.expect(r and (r[0]["curve"], r[0]["frames"]) == ("linear", 6), f"Quick transition curve, sound: linear, then Transition: Dissolve ({r})")
        run("transition.remove")
        c.expect(rows(0) == [], "Remove the transition at the nearest cut, picture and sound")

        print("== against nothing")
        v2 = e.add_track(seq, "video", "V2")
        e.edit_source("overwrite", seq, clip_b, ["V1"], 0, 40 * F, 20 * F, patch={"V1": v2})
        e.seek_frame(22)
        settle(0.3)
        backslash()
        r = rows(v2)
        c.expect([(q["edge"], q["cut"], q["before"], q["after"]) for q in r] == [("start", 20, 0, 24)] and rows(v1) == [],
                 f"\\ by B alone on V2 fades it in at its start, 1 s inside it; V1 untouched ({r})")
        tl.load()
        settle(0.2)
        lane2 = next((top, lh) for tr, top, lh in tl.canvas.lanes() if tr["id"] == v2)
        band = tl.canvas.band(tl.transitions[v2][0], *lane2)
        px, y = F / tl.fpp, int(band.center().y())

        def drag(x0, frames):
            QTest.mousePress(tl.canvas, QtCore.Qt.MouseButton.LeftButton, QtCore.Qt.KeyboardModifier.NoModifier, QtCore.QPoint(x0, y))
            for step in range(1, 6):
                QTest.mouseMove(tl.canvas, QtCore.QPoint(x0 + round(frames * px * step / 5), y))
                settle(0.02)
            QTest.mouseRelease(tl.canvas, QtCore.Qt.MouseButton.LeftButton, QtCore.Qt.KeyboardModifier.NoModifier, QtCore.QPoint(x0 + round(frames * px), y))
            settle(0.3)
        drag(int(band.left()), 6)
        c.expect([q["after"] for q in rows(v2)] == [24], f"its outer end stays at the item's start ({rows(v2)})")
        drag(int(band.right()), -8)
        r = until(lambda: [q for q in rows(v2) if q["after"] == 16]) or rows(v2)
        c.expect([(q["edge"], q["after"]) for q in r] == [("start", 16)], f"its inner end dragged 8 frames earlier: 16 frames ({r})")
        e.seek_frame(58)
        settle(0.3)
        backslash()
        r = rows(v2)
        c.expect([(q["edge"], q["cut"], q["before"], q["after"], q["shortened"]) for q in r] == [("start", 20, 0, 16, False), ("end", 60, 24, 0, False)],
                 f"by its end, it fades out there too, the two within its 40 frames ({r})")
        tl.load()
        settle(0.2)
        end_row = next(q for q in tl.transitions[v2] if q["edge"] == "end")
        band = tl.canvas.band(end_row, *lane2)
        QTest.mouseClick(tl.canvas, QtCore.Qt.MouseButton.LeftButton, QtCore.Qt.KeyboardModifier.NoModifier, band.center().toPoint())
        settle(0.1)
        c.expect(tl.chosen_transition == (v2, end_row["item"], "end"), f"clicking the fade out chooses it ({tl.chosen_transition})")
        QTest.keyClick(tl.canvas, QtCore.Qt.Key.Key_Delete)
        r = until(lambda: len(rows(v2)) == 1 and rows(v2)) or rows(v2)
        c.expect([q["edge"] for q in r] == ["start"], f"Delete takes off only the fade out ({r})")
        e.seek_frame(1)
        settle(0.3)
        backslash()
        r1, ra = rows(v1), rows(a1)
        c.expect([(q["edge"], q["cut"], q["after"]) for q in r1] == [("start", 0, 24)] and [(q["edge"], q["cut"], q["after"]) for q in ra] == [("start", 0, 6)],
                 f"by the first shot, it comes up from black and its sound in from silence, one undo step ({r1}, {ra})")
        undo = e.project()["version"]
        e.undo()
        c.expect(rows(v1) == [] and rows(a1) == [], f"one undo step (at version {undo})")
    finally:
        for s in shells:
            s.quit()
        e.set_preference(TR.DEFAULTS, remove=True)
        for k, v in saved.items():
            e.set_preference(k, v)
        e.close_project()
        shutil.rmtree(library, ignore_errors=True)
    print(f"M8 transitions shell check: {'PASS' if not c.failures else 'FAIL'}")
    sys.exit(1 if c.failures else 0)


if __name__ == "__main__":
    main()
