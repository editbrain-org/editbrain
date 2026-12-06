"""Icons, the toolbars, the monitor buttons and the Buttons panel.

    .venv/bin/python python/buttons_check.py --dir /tmp/buttons

- Icons: every action has a button's drawing or is listed with why it has none, and
  nothing listed is gone; every drawing draws.
- The default layout: the top toolbar along the window's top, the side one down its
  left, the monitor buttons under source and record in a group with no tabs, its letter
  R, then S once source is active.
- A click on a button runs its command and leaves the focus where it was: Snapping off
  and on (drawn on), Mark in on the record monitor.
- Customizing: the Buttons panel opens (under 300 ms the second time) and the bars are
  customized while it shows; Add to the top toolbar grows it a slot; a button dropped
  between two moves the rest along, onto one swaps (across bars too), with Ctrl copies;
  × takes it off; a full bar refuses. Closed, customizing ends.
- Layouts keep them: the side toolbar hidden is kept, the default layout shows it again,
  the saved one hides it. Docked down the left, the top toolbar turns round, and back.
- The monitor buttons stay right under source and record, as wide as they are, a layout
  with them elsewhere put right; the monitors apart, under record alone. A corner drag
  where the monitors and their buttons meet moves both, the buttons keeping their height.
- A toolbar parked above the timeline sits in a band as wide as the timeline, below the
  monitor buttons, the side one beside it lying along; layouts keep it; put back at the
  top, the band goes.
- With no room for all its buttons, a bar shows what fits and » for the rest, so a
  toolbar never widens the window.
- While playing, nothing resizes a bar: more slots, and hiding a toolbar, are refused.
- A bar of 30 repaints in under 2 ms.
"""

import argparse
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
from check_media import grabbed  # noqa: E402
import check_media as CM  # noqa: E402
from editbrain.client import Engine  # noqa: E402
from editbrain_shell import layout as L  # noqa: E402
from m7_shell_check import LAYOUT, Check, cut  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--socket")
    a = ap.parse_args()
    os.makedirs(a.dir, exist_ok=True)
    c = Check()
    e = Engine(a.socket)
    prefs_back = CM.preferences_kept(e, "timeline.snap")
    sh = None
    try:
        from PySide6 import QtCore, QtGui, QtTest, QtWidgets

        from editbrain_shell import actions as A
        from editbrain_shell import buttons as B
        from editbrain_shell import icons as I
        from editbrain_shell.__main__ import dark
        from editbrain_shell.shell import Shell

        app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
        dark(app)

        def settle(secs=0.3):
            t0 = time.perf_counter()
            while time.perf_counter() - t0 < secs:
                app.processEvents()
                time.sleep(0.005)

        def until(f, secs=5):
            t0 = time.perf_counter()
            while time.perf_counter() - t0 < secs:
                app.processEvents()
                if f():
                    return True
                time.sleep(0.01)
            return False

        seq, _ = cut(e, a.dir)
        e.set_preference(LAYOUT, L.default())
        e.set_preference("timeline.snap", True)
        sh = Shell(e)
        settle(1.5)
        # Into the record monitor, whichever the check before left active (the engine is
        # shared: after the transcript panel's check the source was, the sequence went
        # there, and this failed).
        e.set_monitor("record")
        e.play_sequence(seq)
        settle(0.5)

        print("== icons")
        names = set(A.ACTIONS)
        missing = sorted(n for n in names if n not in I.ICONS and not I.not_a_button(n))
        c.expect(not missing, f"every action has an icon or a reason it has none ({len(I.ICONS)} icons; without: {missing})")
        stale = sorted(n for n in list(I.ICONS) + list(I.NOT_BUTTONS) if n not in names)
        c.expect(not stale, f"and none listed is gone ({stale[:8]})")
        blank = []
        for n in I.ICONS:
            img = I.pixmap(n, 24, sh.theme).toImage()
            if not any(img.pixelColor(x, y).alpha() for x in range(0, 24, 2) for y in range(0, 24, 2)):
                blank.append(n)
        c.expect(not blank, f"every icon draws ({blank[:6]})")

        print("== the default layout")
        win = sh.windows[0]
        top, side = win.toolbars["top"], win.toolbars["side"]
        c.expect(top.isVisible() and win.toolBarArea(top) == QtCore.Qt.ToolBarArea.TopToolBarArea, "the top toolbar along the window's top")
        tl_host = sh.widgets.get("timeline")
        c.expect(side.isVisible() and side.parked and tl_host is not None and side in tl_host.instance.strip.held and not side.bar.vertical(),
                 "the side toolbar in the timeline's tool row, lying along it (docs/design-guide.md)")
        mb = sh.widgets.get("monitor_buttons")
        g = sh.group_of("monitor_buttons")
        src, rec = sh.widgets["source"], sh.widgets["record"]

        def y_of(w):
            return w.mapTo(win, QtCore.QPoint(0, 0)).y()

        c.expect(mb is not None and mb.instance is not None and not g.tabBar().isVisible()
                 and y_of(mb) >= y_of(src) + src.height() - 2 and y_of(mb) >= y_of(rec) + rec.height() - 2,
                 "the monitor buttons under source and record, with no tabs")
        bar = mb.instance.bar
        c.expect(g.height() <= bar.height() + 12, f"as tall as the bar ({g.height()} for {bar.height()})")
        c.expect(B.STATES.active == "record", "its letter is R while record is active")

        def outline(b):
            """The color of the first button's top edge, as painted."""
            app.processEvents()
            i = next(n for n, name in enumerate(b.n()["slots"]) if name not in (B.WHICH, B.DIVIDER, B.EMPTY))
            r = b.rect_of(i)
            side = B.SIZES[b.n()["size"]]
            img = grabbed(b)
            return img.pixelColor(round(r.x() + r.width() / 2), round(r.y() + 0.5)), side

        def near(a, name):
            want = sh.theme.color(name)
            return abs(a.red() - want.red()) + abs(a.green() - want.green()) + abs(a.blue() - want.blue()) < 60

        got, _ = outline(bar)
        c.expect(near(got, "record_monitor"), f"its buttons outlined in the record monitor's color while it is active ({got.name()})")
        top_got, _ = outline(top.bar)
        c.expect(not near(top_got, "record_monitor"), f"a toolbar's buttons are not ({top_got.name()})")
        e.set_monitor("source")
        c.expect(until(lambda: B.STATES.active == "source"), "S once source is active")
        got, _ = outline(bar)
        c.expect(near(got, "source_monitor"), f"and in the source monitor's color once it is ({got.name()})")
        e.set_monitor("record")
        until(lambda: B.STATES.active == "record")

        print("== names and keys too long for a line")
        tbar = top.bar
        was = dict(tbar.c)
        tbar.put({**tbar.c, "labels": "names"}, resizes=True)
        settle(0.3)
        m = QtGui.QFontMetrics(tbar.label_font())
        w, h1 = tbar.slot_size()
        written = {n: tbar.label_lines(n, "names", w, m) for n in tbar.n()["slots"] if n not in ("", "-", "which")}
        long = {n: ls for n, ls in written.items() if len(ls) == 2}
        shortened = {n: ls for n, ls in written.items() if any("…" in x for x in ls)}
        c.expect(long and all(max(m.horizontalAdvance(x) for x in ls) <= w for ls in long.values()), f"a name too long for its button is on two lines under it ({list(long.values())[:3]})")
        c.expect(not shortened, f"none cut short ({shortened})")
        from editbrain_shell import buttons as BT
        c.expect(h1 - BT.SIZES[tbar.n()["size"]] >= 2 * m.height(), f"the bar is a line taller for it ({h1})")
        sh.key_text_was = sh.key_text
        sh.key_text = lambda name: "Shift+Ctrl+F12"
        try:
            ls = tbar.label_lines(next(iter(written)), "keys", w, m)
        finally:
            sh.key_text = sh.key_text_was
            del sh.key_text_was
        c.expect(len(ls) == 2 and ls[0].endswith("+") and "".join(ls) == "Shift+Ctrl+F12", f"a key too long for its button breaks after a + ({ls})")
        tbar.put(was, resizes=True)
        settle(0.3)

        print("== a click runs it")
        sh.focus("timeline")
        i = top.config["slots"].index("timeline.snapping")
        QtTest.QTest.mouseClick(top.bar, QtCore.Qt.MouseButton.LeftButton, pos=top.bar.rect_of(i).center())
        c.expect(until(lambda: e.preferences("timeline.snap").get("timeline.snap") is False and not B.STATES.snap),
                 "Snapping's button turns snapping off")
        QtTest.QTest.mouseClick(top.bar, QtCore.Qt.MouseButton.LeftButton, pos=top.bar.rect_of(i).center())
        c.expect(until(lambda: B.STATES.snap) and B.STATES.on(sh, "timeline.snapping"), "and on again, drawn on")
        c.expect(sh.focused == "timeline", f"the focus stays on the timeline ({sh.focused})")
        e.seek_frame(10)
        settle(0.3)
        j = bar.c["slots"].index("editbrain.mark_in")
        QtTest.QTest.mouseClick(bar, QtCore.Qt.MouseButton.LeftButton, pos=bar.rect_of(j).center())
        c.expect(until(lambda: sh.monitor_states["record"].marks()[0] == 10), "Mark in on the monitor buttons marks the record monitor")
        c.expect(sh.focused == "timeline", "the focus stays there still")

        print("== customizing")
        A.run(A.Context(sh, None), "shell.buttons")
        settle(0.5)
        panel = sh.widgets["buttons"].instance
        c.expect(B.customising(sh), "the Buttons panel shows: the bars are customized")
        sh.close_in_place(["buttons"])
        settle(0.3)
        c.expect(not B.customising(sh), "closed, customizing ends")
        t0 = time.perf_counter()
        A.run(A.Context(sh, None), "shell.buttons")
        app.processEvents()
        ms = (time.perf_counter() - t0) * 1e3
        settle(0.3)
        panel = sh.widgets["buttons"].instance
        c.expect(ms < 300 and B.customising(sh), f"opened again in {ms:.0f} ms")
        before = top.config["across"]
        panel.tiles.chosen = "editbrain.go_to_start"
        panel.add_top()
        settle(0.2)
        c.expect(top.config["across"] == before + 1 and top.config["slots"][before] == "editbrain.go_to_start",
                 f"Add to the top toolbar: the full bar grows a slot for it ({top.config['across']})")
        panel.tiles.chosen = "editbrain.go_to_end"
        panel.add_monitors()
        settle(0.2)
        c.expect("editbrain.go_to_end" in bar.c["slots"] and bar.c["across"] == B.default_monitor_bar()["across"],
                 "Add to the monitor buttons fills its first empty slot")
        s0 = list(bar.c["slots"])
        k = s0.index("editbrain.splice_in")
        bar.land("editbrain.step_forward", k, "before", source=bar, slot=s0.index("editbrain.step_forward"))
        s1 = bar.c["slots"]
        c.expect(s1[k - 1] == "editbrain.step_forward" or s1[k] == "editbrain.step_forward", "dropped between two, it moves there")
        c.expect(s1.count("editbrain.step_forward") == 1 and len(s1) == len(s0), "moved, not copied; the rest moved along")
        t1 = list(top.config["slots"])
        u = t1.index("editbrain.undo")
        bar.land("editbrain.undo", s1.index("editbrain.lift"), "on", source=top.bar, slot=u)
        c.expect("editbrain.undo" in bar.c["slots"] and top.config["slots"][u] == "editbrain.lift" and "editbrain.lift" not in bar.c["slots"],
                 "onto another bar's button, the two swap")
        if B.EMPTY not in bar.c["slots"]:  # the board's defaults have one empty slot, filled above: × frees another
            g = bar.c["slots"].index("editbrain.gang")
            QtTest.QTest.mouseClick(bar, QtCore.Qt.MouseButton.LeftButton, pos=bar.cross(g).center().toPoint())
        bar.land("editbrain.redo", bar.c["slots"].index(B.EMPTY), "on", source=top.bar, slot=top.config["slots"].index("editbrain.redo"), copy=True)
        c.expect("editbrain.redo" in bar.c["slots"] and "editbrain.redo" in top.config["slots"], "with Ctrl, a copy")
        x = bar.c["slots"].index("editbrain.redo")
        QtTest.QTest.mouseClick(bar, QtCore.Qt.MouseButton.LeftButton, pos=bar.cross(x).center().toPoint())
        c.expect(bar.c["slots"][x] == B.EMPTY, "× takes it off")
        full = {"across": 2, "down": 1, "slots": ["editbrain.lift", "editbrain.extract"]}
        c.expect(B.placed(full["slots"], 0, "editbrain.undo", "before") is None, "a full bar takes no more between")
        c.expect(B.placed(["a", "", "b", ""], 0, "x", "before") == ["x", "a", "b", ""], "the rest move along into the first empty slot")
        c.expect(B.transposed({"across": 3, "down": 2, "slots": list("abcdef")})["slots"] == list("adbecf"), "turned round, each stays beside its neighbors")
        bar.put_back()
        c.expect(bar.c["slots"] == B.normal(B.default_monitor_bar())["slots"], "Put back its default buttons: the monitor buttons as they came")
        sh.close_in_place(["buttons"])
        settle(0.3)

        print("== layouts keep them")
        A.run(A.Context(sh, None), {"action": "shell.toolbar_side", "args": {"shown": False}})
        settle(0.3)
        snap = sh.snapshot()
        c.expect(not side.isVisible() and snap["windows"][0]["toolbars"]["side"]["shown"] is False, "the side toolbar hidden, the layout says so")
        sh.apply(L.default())
        settle(0.5)
        c.expect(side.isVisible() and top.config["slots"] == B.normal(B.default_toolbars()["top"])["slots"], "the default layout: shown, its buttons as they were")
        sh.apply(snap)
        settle(0.5)
        c.expect(not side.isVisible() and "editbrain.go_to_start" in top.config["slots"], "the layout kept: hidden again, the top toolbar as changed")
        A.run(A.Context(sh, None), {"action": "shell.toolbar_side", "args": {"shown": True}})
        settle(0.3)
        across = top.config["across"]
        win.addToolBar(QtCore.Qt.ToolBarArea.LeftToolBarArea, top)
        settle(0.3)
        c.expect(top.config["down"] == across and top.config["across"] == 1 and top.bar.vertical(), "docked down the left, the top toolbar turns round")
        win.addToolBar(QtCore.Qt.ToolBarArea.TopToolBarArea, top)
        settle(0.3)
        c.expect(top.config["across"] == across and not top.bar.vertical(), "and back along the top")

        print("== the monitor buttons stay with the monitors")
        def geo(w):
            g = w.mapTo(win, QtCore.QPoint(0, 0))
            return g.x(), g.y(), w.width(), w.height()

        def bar_group():
            return sh.widgets["monitor_buttons"].parentWidget().parentWidget()

        def under_monitors():
            sx, sy, sw, sh_ = geo(sh.widgets["source"])
            rx, _, rw, _ = geo(sh.widgets["record"])
            bx, by, bw_, _ = geo(bar_group())
            return abs(bx - sx) <= 8 and abs(bx + bw_ - (rx + rw)) <= 8 and 0 <= by - (sy + sh_) <= 40
        # Across the whole page under bins and monitors both, as a layout could leave them.
        wide = L.default()
        pg = wide["windows"][0]["pages"][0]
        top_part = pg["root"]["children"][0]
        monitors = top_part["children"][1]
        top_part["children"][1] = monitors["children"][0]
        pg["root"] = L.split("v", [top_part, monitors["children"][1], pg["root"]["children"][1]], [1000, 44, 800])
        sh.apply(wide)
        settle(0.5)
        c.expect(under_monitors(), f"a layout with them across the page: put back right under source and record, as wide ({geo(bar_group())})")
        apart = L.move(sh.snapshot(), "source", {"next_to": "timeline", "zone": "left"})
        sh.apply(apart)
        settle(0.5)
        rx, ry, rw, rh = geo(sh.widgets["record"])
        bx, by, bw_, _ = geo(bar_group())
        c.expect(abs(bx - rx) <= 8 and abs(bw_ - rw) <= 8 and 0 <= by - (ry + rh) <= 40, f"the monitors apart: under record alone ({(bx, by, bw_)}, record {(rx, ry, rw, rh)})")
        sh.apply(L.default())
        settle(0.5)

        print("== a corner drag")
        group = bar_group()
        page = group.parentWidget().parentWidget()  # bins | the monitors with their buttons
        root = page.parentWidget()  # that over the timeline
        h = page.handle(1)
        corner = h.mapToGlobal(QtCore.QPoint(h.width() // 2, h.height() - 1))
        c.expect(any(x.splitter() is root for x in h.crossing(corner)), "where bins, the monitors' buttons and the timeline meet is a corner")
        b0, t0_, w0_ = group.height(), root.sizes()[0], page.sizes()[0]

        def mouse(kind, at, buttons):
            return QtGui.QMouseEvent(kind, QtCore.QPointF(h.mapFromGlobal(at)), QtCore.QPointF(at), QtCore.Qt.MouseButton.LeftButton,
                                     buttons, QtCore.Qt.KeyboardModifier.NoModifier)
        left = QtCore.Qt.MouseButton.LeftButton
        to = corner + QtCore.QPoint(-30, -30)
        h.mousePressEvent(mouse(QtCore.QEvent.Type.MouseButtonPress, corner, left))
        h.mouseMoveEvent(mouse(QtCore.QEvent.Type.MouseMove, to, left))
        h.mouseReleaseEvent(mouse(QtCore.QEvent.Type.MouseButtonRelease, to, QtCore.Qt.MouseButton.NoButton))
        settle(0.3)
        c.expect(root.sizes()[0] < t0_ - 15 and page.sizes()[0] < w0_ - 15 and abs(group.height() - b0) <= 1,
                 f"dragged, both dividers move and the monitors' buttons keep their height (top {t0_} then {root.sizes()[0]}, bins {w0_} then {page.sizes()[0]}; buttons {b0} then {group.height()})")
        sh.apply(L.default())
        settle(0.5)

        print("== parked above the timeline: in its tool row")
        def row():
            return sh.widgets["timeline"].instance.strip
        A.run(A.Context(sh, None), {"action": "shell.toolbar_area", "args": {"toolbar": "top", "area": "timeline"}})
        settle(0.5)
        c.expect(top.parked and top.isVisible() and top in row().held and L.BAND not in sh.widgets,
                 "the top toolbar parked above the timeline: in its tool row, no band panel (docs/design-guide.md)")
        c.expect(side in row().held and side.parentWidget() is top.parentWidget() and abs(side.geometry().center().y() - top.geometry().center().y()) <= 3
                 and not side.bar.vertical(), f"beside the side toolbar there, lying along the row ({side.geometry()}, {top.geometry()})")
        snap = sh.snapshot()
        c.expect(snap["windows"][0]["toolbars"]["top"]["area"] == "timeline", "the layout keeps it there")
        sh.apply(L.default())
        settle(0.5)
        c.expect(not top.parked and win.toolBarArea(top) == QtCore.Qt.ToolBarArea.TopToolBarArea and side.parked and side in row().held,
                 "the default layout: the top toolbar along the top, the side one in the tool row")
        sh.apply(snap)
        settle(0.5)
        c.expect(top.parked and top in row().held, "the layout kept: parked again")
        A.run(A.Context(sh, None), {"action": "shell.toolbar_area", "args": {"toolbar": "top", "area": "top"}})
        settle(0.5)
        c.expect(not top.parked and win.toolBarArea(top) == QtCore.Qt.ToolBarArea.TopToolBarArea and top not in row().held and top.isVisible(),
                 "put along the top again: there")
        A.run(A.Context(sh, None), {"action": "shell.toolbar_area", "args": {"toolbar": "side", "area": "left"}})
        settle(0.5)
        c.expect(not side.parked and win.toolBarArea(side) == QtCore.Qt.ToolBarArea.LeftToolBarArea and side.bar.vertical(),
                 "the side toolbar put down the left still goes there")
        sh.apply(L.default())
        settle(0.5)

        print("== no room")
        bw, _ = top.bar.slot_size()
        w0 = top.bar.width()
        top.bar.resize(5 * (bw + B.GAP), top.bar.height())
        hid = top.bar.hidden()
        more = [i for i, m in hid.items() if m]
        c.expect(top.bar.shown() == 5 and more == [4] and len(hid) == top.config["across"] - 4,
                 f"room for 5: four buttons and », the rest on its menu ({top.bar.shown()}, » at {more})")
        c.expect(top.bar.minimumWidth() <= 2 * bw + B.GAP and win.minimumSizeHint().width() < 1000,
                 f"so a toolbar never makes the window wider ({win.minimumSizeHint().width()})")
        top.bar.resize(w0, top.bar.height())

        print("== while playing")
        e.set_monitor("record")
        e.play()
        until(lambda: sh.playing)
        h0 = win.height()
        ok = bar.put({**bar.c, "down": 2}, resizes=True)
        A.run(A.Context(sh, None), {"action": "shell.toolbar_top", "args": {"shown": False}})
        settle(0.3)
        c.expect(sh.playing and not ok and bar.c["down"] == 1 and top.isVisible(), "more slots, and hiding a toolbar, are refused")
        e.pause()
        until(lambda: not sh.playing)
        c.expect(bar.put({**bar.c, "size": "large"}, resizes=True) and bar.c["size"] == "large" and win.height() == h0, "stopped, they go")

        print("== speed")
        settle(0.3)
        top.bar.repaint()  # the first after a change lays the window out again: not the bar's own cost
        t0 = time.perf_counter()
        for _ in range(50):
            top.bar.repaint()
        ms = (time.perf_counter() - t0) * 1e3 / 50
        c.expect(ms < 2, f"a bar of {top.config['across']} repaints in {ms:.2f} ms")
    finally:
        if sh is not None:
            sh.quit()
        prefs_back.put_back()
        try:
            e.pause()
        except Exception:  # noqa: BLE001
            pass
        e.close_project()
    print(f"Buttons check: {'PASS' if not c.failures else 'FAIL'}")
    sys.exit(1 if c.failures else 0)


if __name__ == "__main__":
    main()
