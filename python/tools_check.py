"""The timeline's tools strip.

    .venv/bin/python python/tools_check.py --dir /tmp/tools

- The tool row (docs/design-guide.md: the strip made a row) runs across the top of the
  lanes: the eleven tools, Arrow lit, each naming what it does and its key (none by
  default); Snapping and Linked selection are in the panel's header.
- A tool is chosen by its command in every timeline, lit on the strip, ticked in the
  Timeline menu's Tools and lit on a button bar; Esc (let go) goes back to Arrow.
- Blade: a click cuts the clip and its linked sound there, one undo step; Shift cuts
  every selected track; with linked selection off, only the piece clicked.
- Ripple, Roll and Overwrite trim anywhere in a clip trim its nearer end: what follows
  moves (ripple), the cut moves (roll), nothing else moves (overwrite).
- Slip anywhere in a clip changes what it shows, not where it is; Slide moves it, its
  neighbors giving and taking.
- Track select forward chooses everything from the click on, with linked pieces; a drag
  then moves them.
- Hand drags the view; Zoom clicks in and (Alt) out about the click, a box fills the view.
- A tool's key held gives the tool until let go; tapped, the tool stays.
- Hiding the tools (the setting) hides the row's tools (toolbars parked in it stay); the
  header's Snapping is there either way.
"""

import argparse
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
import check_media as CM  # noqa: E402
from editbrain.client import Engine  # noqa: E402
from m7_shell_check import Check, cut  # noqa: E402

F = 705_600_000 * 1001 // 24000


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--socket")
    a = ap.parse_args()
    os.makedirs(a.dir, exist_ok=True)
    from PySide6 import QtCore, QtGui, QtWidgets
    from editbrain_shell import actions as A
    from editbrain_shell import buttons as BT
    from editbrain_shell import layout as L
    from editbrain_shell import shell as S
    from editbrain_shell.__main__ import dark
    from editbrain_shell.shell import LAYOUT, Shell

    c = Check()
    e = Engine(a.socket)
    other = Engine(a.socket)  # sees the project as committed
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    dark(app)
    Ty, B, Mo = QtCore.QEvent.Type, QtCore.Qt.MouseButton, QtCore.Qt.KeyboardModifier
    prefs_back = CM.preferences_kept(e, "timeline.snap", "timeline.tools", "timeline.linked")

    def settle(secs=0.3):
        t0 = time.perf_counter()
        while time.perf_counter() - t0 < secs:
            app.processEvents()
            time.sleep(0.005)

    sh = None
    try:
        e.set_preference(LAYOUT, L.default())
        e.set_preference("timeline.snap", False)
        for k in ("timeline.tools", "timeline.linked"):
            e.set_preference(k, remove=True)
        seq, clip = cut(e, a.dir)
        e.set_monitor("record")
        e.play_sequence(seq)
        e.pause()
        sh = Shell(e)
        settle(1.2)
        tl = sh.widgets["timeline"].instance
        TL = sys.modules[type(tl).__module__]  # as the shell loaded it (imported first, the shell's own load would clash)
        cv, strip = tl.canvas, tl.strip
        sh.focus("timeline")
        tl.zoom_fit()
        settle(0.3)

        def run(name, **args):
            A.run(A.Context(sh, sh.focused_panel()), {"action": name, "args": args})
            settle(0.1)

        def mouse(kind, x, y, buttons, mods=Mo.NoModifier):
            pos = QtCore.QPointF(x, y)
            button = B.LeftButton if kind != Ty.MouseMove else B.NoButton
            QtWidgets.QApplication.sendEvent(cv, QtGui.QMouseEvent(kind, pos, QtCore.QPointF(cv.mapToGlobal(pos.toPoint())), button, buttons, mods))

        def lane_y(name):
            return next(top + lh / 2 for tr, top, lh in cv.lanes() if tr["name"] == name)

        def x_at(f):
            return cv.x_of(f * F)

        def click(name, f, mods=Mo.NoModifier):
            mouse(Ty.MouseButtonPress, x_at(f), lane_y(name), B.LeftButton, mods)
            mouse(Ty.MouseButtonRelease, x_at(f), lane_y(name), B.NoButton, mods)
            settle(0.3)

        def drag(name, f0, f1, mods=Mo.NoModifier, steps=8):
            y = lane_y(name)
            mouse(Ty.MouseButtonPress, x_at(f0), y, B.LeftButton, mods)
            for k in range(1, steps + 1):
                mouse(Ty.MouseMove, x_at(f0 + (f1 - f0) * k / steps), y, B.LeftButton, mods)
                settle(0.03)
            settle(0.15)
            mouse(Ty.MouseButtonRelease, x_at(f1), y, B.NoButton, mods)
            settle(0.4)

        def spans(name):
            t = next(t for t in other.timeline(seq)["tracks"] if t["name"] == name)
            return [(i["start"] // F, (i["start"] + i["dur"]) // F) for i in sorted(t["items"], key=lambda i: i["start"])]

        def item(name, f):
            t = next(t for t in other.timeline(seq)["tracks"] if t["name"] == name)
            return next(i for i in t["items"] if i["start"] <= f * F < i["start"] + i["dur"])

        def undo():
            e.undo()
            settle(0.4)

        print("== the strip")
        c.expect(strip.isVisible() and strip.geometry().bottom() < cv.geometry().top() and strip.width() >= cv.width() - 2,
                 f"a row across the top of the lanes ({strip.geometry()}, {cv.geometry()})")
        tools = [f"timeline.tool_{n}" for n in TL.TOOLS]
        hd = tl.hdr
        c.expect(list(strip.buttons) == tools and hd is not None and hd.snap.command == "timeline.snapping" and hd.link.command == "timeline.linked",
                 "the eleven tools; Snapping and Linked selection in the header")
        c.expect(strip.buttons["timeline.tool_arrow"].isChecked() and not any(strip.buttons[t].isChecked() for t in tools[1:]), "Arrow lit")
        tip = strip.buttons["timeline.tool_blade"].toolTip()
        c.expect(tip.startswith("Blade: click: a cut there") and "no key" in tip, f"a tool says what it does and that it has no key ({tip!r})")
        c.expect(not tl.snap_button.isVisible(), "the bar's Snap button is on the strip instead")

        print("== choosing a tool")
        run("timeline.tool_blade")
        c.expect(tl.tool() == "blade" and strip.buttons["timeline.tool_blade"].isChecked() and not strip.buttons["timeline.tool_arrow"].isChecked(), "Blade chosen: lit on the strip")
        c.expect(TL.Timeline.menu_checked(sh, "timeline.tool_blade") is True and TL.Timeline.menu_checked(sh, "timeline.tool_arrow") is False, "ticked in the Timeline menu's Tools")
        c.expect(BT.STATES.on(sh, "timeline.tool_blade") and not BT.STATES.on(sh, "timeline.tool_arrow"), "lit on a button bar")

        print("== Blade")
        click("V1", 600)
        c.expect(spans("V1") == [(0, 600), (600, 2400)] and spans("A1") == [(0, 600), (600, 2400)], f"a click cuts the clip and its linked sound ({spans('V1')}, {spans('A1')})")
        click("V1", 1200, Mo.ShiftModifier)
        c.expect(spans("V1")[-1] == (1200, 2400) and spans("A1")[-1] == (1200, 2400), f"Shift cuts every selected track ({spans('V1')}, {spans('A1')})")
        e.set_preference("timeline.linked", False)
        settle(0.3)
        c.expect(not tl.linked and tl.hdr.link.isChecked() is False, "linked selection off, shown in the header")
        click("V1", 1800)
        c.expect(spans("V1") == [(0, 600), (600, 1200), (1200, 1800), (1800, 2400)] and spans("A1") == [(0, 600), (600, 1200), (1200, 2400)],
                 f"with it off, only the piece clicked ({spans('V1')}, {spans('A1')})")
        e.set_preference("timeline.linked", remove=True)
        settle(0.3)
        undo()
        c.expect(spans("V1") == [(0, 600), (600, 1200), (1200, 2400)], f"each cut is one undo step ({spans('V1')})")

        print("== Ripple, Roll, Overwrite trim")
        run("timeline.tool_ripple")
        drag("V1", 1150, 1174)
        c.expect(spans("V1") == [(0, 600), (600, 1224), (1224, 2424)] and spans("A1") == [(0, 600), (600, 1224), (1224, 2424)],
                 f"Ripple near a clip's end: it is longer and what follows moves, its sound with it ({spans('V1')}, {spans('A1')})")
        undo()
        run("timeline.tool_roll")
        drag("V1", 650, 662)
        c.expect(spans("V1") == [(0, 612), (612, 1200), (1200, 2400)], f"Roll near a clip's start: the cut moves ({spans('V1')})")
        undo()
        run("timeline.tool_overwrite_trim")
        drag("V1", 1150, 1126)
        c.expect(spans("V1") == [(0, 600), (600, 1176), (1200, 2400)], f"Overwrite trim: that end only, nothing moves ({spans('V1')})")
        undo()

        print("== Slip and Slide")
        run("timeline.tool_slip")
        was = item("V1", 900)
        drag("V1", 900, 910)
        now = item("V1", 900)
        c.expect((now["start"], now["dur"]) == (was["start"], was["dur"]) and now["source_in"] == was["source_in"] - 10 * F,
                 f"Slip: the same place, ten frames earlier in its source ({(was['source_in'] - now['source_in']) // F})")
        undo()
        run("timeline.tool_slide")
        drag("V1", 900, 910)
        c.expect(spans("V1") == [(0, 610), (610, 1210), (1210, 2400)] and spans("A1") == [(0, 610), (610, 1210), (1210, 2400)],
                 f"Slide: it moves, its neighbors giving and taking ({spans('V1')}, {spans('A1')})")
        undo()

        print("== Track select")
        run("timeline.tool_select_forward")
        click("V1", 1300)
        want = {item("V1", 1300)["id"], item("A1", 1300)["id"]}
        c.expect(tl.selected == want, f"forward: everything from the click on, with its linked pieces ({len(tl.selected)} chosen)")
        run("timeline.tool_select_back")
        click("V1", 1300)
        c.expect(len(tl.selected) == 6, f"back: everything up to and under the click, with linked pieces ({len(tl.selected)} chosen)")
        run("timeline.tool_select_forward")
        drag("V1", 1300, 1300 + 20, Mo.ShiftModifier)  # Shift: on every track; the drag an overwrite move
        c.expect(spans("V1")[-1] == (1220, 2420), f"a drag then moves what was chosen ({spans('V1')})")
        undo()

        print("== Hand and Zoom")
        run("timeline.tool_zoom")
        fpp = tl.fpp
        click("V1", 1200)
        c.expect(abs(tl.fpp - fpp / 2) < 1, f"Zoom: a click zooms in ({fpp / F:.3f} -> {tl.fpp / F:.3f} frames a pixel)")
        c.expect(abs(cv.flicks_at(x_at(1200)) - 1200 * F) < F, "about the click")
        click("V1", 1200, Mo.AltModifier)
        c.expect(abs(tl.fpp - fpp) < 1, "Alt-click zooms out")
        drag("V1", 300, 700)
        span = (cv.flicks_at(cv.width()) - cv.flicks_at(TL.HEADER_W)) / F
        c.expect(abs(span - 400) < 3, f"a box fills the timeline ({span:.1f} frames shown)")
        run("timeline.tool_hand")
        left = tl.left
        y = lane_y("V1")
        x0 = cv.width() / 2
        mouse(Ty.MouseButtonPress, x0, y, B.LeftButton)
        mouse(Ty.MouseMove, x0 - 100, y, B.LeftButton)
        mouse(Ty.MouseButtonRelease, x0 - 100, y, B.NoButton)
        settle(0.1)
        c.expect(abs((tl.left - left) - 100 * tl.fpp) < tl.fpp, f"Hand: the view goes with the mouse ({(tl.left - left) / tl.fpp:.0f} px)")

        print("== Esc and held keys")
        run("timeline.let_go")
        c.expect(tl.tool() == "arrow" and strip.buttons["timeline.tool_arrow"].isChecked(), "Esc (let go) goes back to Arrow")
        keys = sh.keys
        keys.tool_keys["99"] = (time.monotonic(), "arrow")
        run("timeline.tool_blade")
        keys.tool_key_up("99")
        settle(0.1)
        c.expect(tl.tool() == "blade", "a tool's key tapped: the tool stays")
        run("timeline.let_go")
        keys.tool_keys["99"] = (time.monotonic() - S.TOOL_HOLD_S - 0.1, "arrow")
        run("timeline.tool_hand")
        keys.tool_key_up("99")
        settle(0.1)
        c.expect(tl.tool() == "arrow", "held down, the tool only until it is let go")

        print("== hiding the strip")
        run("timeline.show_tools")
        settle(0.3)
        c.expect(not strip.buttons["timeline.tool_arrow"].isVisible() and tl.hdr.snap.isVisible(), "hidden: the tools go, the header's Snapping stays")
        c.expect(TL.Timeline.menu_checked(sh, "timeline.show_tools") is False, "and the menu's tick is off")
        run("timeline.show_tools")
        settle(0.3)
        c.expect(strip.buttons["timeline.tool_arrow"].isVisible(), "shown again")
    finally:
        try:
            if sh is not None:
                sh.close()
            prefs_back.put_back()
            e.close_project()
        except Exception as x:  # noqa: BLE001
            print(f"cleanup: {x}")
    for f in c.failures:
        print(f"FAIL: {f}")
    print(f"Tools check: {'FAIL' if c.failures else 'PASS'}")
    sys.exit(1 if c.failures else 0)


if __name__ == "__main__":
    main()
