"""The Workspace face (docs/second-shells.md, shells/workspace/): Classic's panels and
layout in a lighter frame.

    .venv/bin/python python/workspace_face_check.py --dir /tmp/workspace_face

- Window ▸ Layouts lists Workspace; switching to it keeps the source and record
  monitors (the same widgets) and Classic's panels, and says the face in the layout kept.
- Its look is laid over the theme: panel tabs round at both top corners with no
  outline, pages as buttons of their own, room between the tiles; drawn, the tile
  ground shows between two panels and the page showing is filled with the focus color.
- While a panel is dragged: a cross of drop buttons in the middle of the panel under
  the pointer and one along each edge of its page, the one it would land by lit; a drop
  on a button lands where it shows (its side of that panel, beside the whole page).
  Classic shows none, and a drag there lands as it always has.
- Switching back: Classic's look and layout as they were, the monitors kept again.
"""

import argparse
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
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
    saved = e.preferences("shell.")
    sh = None
    try:
        from PySide6 import QtWidgets

        from editbrain_shell import actions as A
        from editbrain_shell import shells as S
        from editbrain_shell.__main__ import dark
        from editbrain_shell.shell import Shell

        app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
        dark(app)

        def settle(secs=0.3):
            t0 = time.perf_counter()
            while time.perf_counter() - t0 < secs:
                app.processEvents()
                time.sleep(0.005)

        def use(name):
            A.run(A.Context(sh, sh.focused_panel()), {"action": "shell.use_face", "args": {"name": name}})

        seq, _clip = cut(e, a.dir)
        e.set_preference(S.FACE_LAYOUTS, remove=True)
        e.set_preference(LAYOUT, L.default())
        sh = Shell(e)
        settle(1.5)
        e.set_monitor("record")
        e.play_sequence(seq)
        e.pause()
        settle(0.5)
        win = sh.windows[0]
        classic_look = {k: sh.theme.size(k) for k in ("tab_corners", "tab_outline", "page_pill", "divider")}
        classic_panels = sorted(sh.widgets)
        monitors = {k: sh.widgets.get(k) for k in ("source", "record")}

        print("== listed")
        menu = next(m for m in win.findChildren(QtWidgets.QMenu) if m.title() == "Layouts")
        menu.aboutToShow.emit()
        listed = [q.text() for q in menu.actions() if q.property("editbrain_face")]
        c.expect("Workspace" in listed, f"Window ▸ Layouts lists Workspace ({listed})")

        print("== to Workspace")
        t0 = time.perf_counter()
        use("workspace")
        settle(0.6)
        ms = (time.perf_counter() - t0) * 1000
        c.expect(sh.face == "workspace" and sh.snapshot().get("face") == "workspace", f"the face in use, and in the layout kept ({sh.face})")
        c.expect(all(sh.widgets.get(k) is w and w is not None for k, w in monitors.items()), "the source and record monitors kept (the same widgets)")
        c.expect(sorted(sh.widgets) == classic_panels, f"Classic's panels, every one ({len(sh.widgets)} against {len(classic_panels)})")
        look = {k: sh.theme.size(k) for k in ("tab_corners", "tab_outline", "page_pill", "divider")}
        c.expect(look["tab_corners"] == 2 and look["tab_outline"] == 0 and look["page_pill"] == 1 and look["divider"] > classic_look["divider"],
                 f"its look laid over the theme ({look})")
        print(f"  switched in {ms:.0f} ms")

        print("== drawn")
        win.resize(1600, 1000)
        settle(0.5)
        img = win.grab().toImage()
        dpr = img.devicePixelRatio()  # the grab is in device pixels: 2 to a point on a Retina screen

        def at(x, y):
            return img.pixelColor(round(x * dpr), round(y * dpr))
        ground, focus = sh.theme.color("divider"), sh.theme.color("page_selected")
        # the divider between the bins and the source monitor: the tile ground
        from PySide6 import QtCore
        splitters = [s for s in win.findChildren(QtWidgets.QSplitter) if s.isVisible() and s.orientation() == QtCore.Qt.Orientation.Horizontal and s.count() > 1]
        found_ground = False
        for s in splitters:
            h = s.handle(1)
            if h.isVisible() and h.width() > 0:
                pt = h.mapTo(win, QtCore.QPoint(h.width() // 2, h.height() // 2))
                if at(pt.x(), pt.y()) == ground:
                    found_ground = True
                    break
        c.expect(found_ground, "the ground shows between two panels")
        bar = win.pages
        r = bar.tabRect(bar.currentIndex())
        pt = bar.mapTo(win, r.center())
        got = at(pt.x() - r.width() // 3, pt.y())
        c.expect(got == focus, f"the page showing is a button filled with the focus color ({got.name()} against {focus.name()})")

        print("== dragging")
        from PySide6 import QtGui
        from editbrain_shell import shell as SH

        def group_of(pid):
            g = sh.widgets[pid].parentWidget()
            while g is not None and not isinstance(g, SH.Group):
                g = g.parentWidget()
            return g

        def drag_over(g, pos):
            m = QtCore.QMimeData()
            m.setData(SH.MIME, b"bins")
            ev = QtGui.QDragMoveEvent(pos, QtCore.Qt.DropAction.MoveAction, m, QtCore.Qt.MouseButton.LeftButton, QtCore.Qt.KeyboardModifier.NoModifier)
            g.dragMoveEvent(ev)
            app.processEvents()

        g = group_of("source")
        cross = SH.compass(g.rect().center())
        drag_over(g, cross["left"].center())
        c.expect(sh.guides.isVisible() and sh.guides.lit == "left" and set(sh.guides.cross) == {"left", "right", "top", "bottom", "center"},
                 f"the cross shows over the panel under the pointer, its left lit ({sh.guides.lit})")
        c.expect(g.target(cross["left"].center())[0] == "left" and g.target(cross["bottom"].center())[0] == "bottom"
                 and g.target(cross["center"].center())[0] == "center", "a drop on a cross button lands on that side (or among its tabs)")
        page = g.page_widget()
        marks = SH.edge_marks(page.rect())
        at = g.mapFrom(page, marks["bottom"].center())
        drag_over(g, at) if g.rect().contains(at) else None
        tl = group_of("timeline")
        at_tl = tl.mapFrom(page, marks["bottom"].center())
        drag_over(tl, at_tl)
        c.expect(tl.page_edge(at_tl) == "bottom" and sh.guides.lit == ("edge", "bottom"),
                 f"the button along the page's bottom edge: beside the whole page ({sh.guides.lit})")
        sh.hide_marks()
        c.expect(not sh.guides.isVisible(), "the buttons go once the drag ends")

        print("== back to Classic")
        use("classic")
        settle(0.6)
        back = {k: sh.theme.size(k) for k in ("tab_corners", "tab_outline", "page_pill", "divider")}
        c.expect(sh.face == "classic" and back == classic_look, f"Classic's look as it was ({back})")
        c.expect(all(sh.widgets.get(k) is w for k, w in monitors.items()) and sorted(sh.widgets) == classic_panels,
                 "the monitors kept, and Classic's panels as they were")
        g = group_of("source")
        middle_left = QtCore.QPoint(g.width() // 2 - SH.GUIDE - SH.GUIDE_GAP, g.height() // 2)
        drag_over(g, middle_left)
        c.expect(not sh.guides.isVisible() and g.target(middle_left)[0] == "center",
                 "Classic: no drop buttons, and the middle of a panel is among its tabs as always")
        sh.hide_marks()
    finally:
        if sh is not None:
            sh.close()
        for k in list(e.preferences("shell.")):
            if k not in saved:
                e.set_preference(k, remove=True)
        for k, v in saved.items():
            e.set_preference(k, v)
    sys.exit(1 if c.failures else 0)


if __name__ == "__main__":
    main()
