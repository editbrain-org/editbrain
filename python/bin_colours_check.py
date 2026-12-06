"""Clips' colors in a bin and the bin map's pictures.

    .venv/bin/python python/bin_colours_check.py --dir /tmp/bincol

The shell check's camera file as three clips in a bin, in frame view. Each frame is
outlined in the color clips start with (gray, the Color column saying so too); set in
Settings to green, they all are. A clip's right-click Color menu offers None, the
rainbow, Other… and the color clips start with: Red outlines it red (one undo step),
None takes the outline off, the last puts it back to the start color. Two clips stacked,
the stack's top is colored the same way. A color that isn't one is refused. The
right-click says "Set thumbnail by in mark". With the bin map shown, every clip's tile
shows its picture, outlined in its color, filled in within a few seconds.
"""

import argparse
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
from check_media import grabbed  # noqa: E402
from editbrain.client import Engine  # noqa: E402
from m7_shell_check import LAYOUT, Check, cut  # noqa: E402

CONTENTS = "editbrain.contents"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--socket")
    a = ap.parse_args()
    os.makedirs(a.dir, exist_ok=True)
    from PySide6 import QtCore, QtGui, QtWidgets
    from editbrain_shell import layout as L
    from editbrain_shell.__main__ import dark
    from editbrain_shell.shell import Shell

    c = Check()
    e = Engine(a.socket)
    saved = {**e.preferences("shell."), **e.preferences("bin.")}
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    dark(app)
    sh = None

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

    try:
        e.set_preference("bin.clip_colour", remove=True)
        e.set_preference("bin.map", {"on": False})
        _seq, clip = cut(e, a.dir)
        clips = [clip, e.add_clip("cam 2", e.object(clip)["props"]["editbrain.tracks"][0]["media"]),
                 e.add_clip("cam 3", e.object(clip)["props"]["editbrain.tracks"][0]["media"])]
        b = e.add_object("editbrain.bin", {"editbrain.name": "Colors", CONTENTS: clips})
        e.set_preference(LAYOUT, L.default())
        sh = Shell(e)
        settle(1.0)
        bins = sh.widgets["bins"].instance
        binp = bins.open_bin(b)
        settle(0.5)
        binp.show_frames()
        settle(0.5)
        B = sys.modules[type(binp).__module__]
        fv = binp.frames
        until(lambda: all(c_ in fv.latest for c_ in clips), 10)

        def outline(rid):
            """The color of a frame's edge, just inside its picture."""
            fv.viewport().update()
            settle(0.15)
            r = fv.rect_of(rid)
            img = grabbed(fv.viewport())
            at = (r.topLeft() - fv.offset()).toPoint() + QtCore.QPoint(int(r.width() / 2), 1)
            return QtGui.QColor(img.pixel(at)).name()

        def column(rid):
            m = binp.model
            col = next((k for k, cl in enumerate(m.columns) if cl.key == "color"), None)
            row = next(k for k, r in enumerate(m.rows) if r["id"] == rid)
            got = m.data(m.index(row, col), QtCore.Qt.ItemDataRole.DecorationRole) if col is not None else None
            return got.name() if got is not None else None

        print("== the color clips start with")
        c.expect([outline(x) for x in clips] == ["#6a6a6a"] * 3, f"every frame outlined in gray ({[outline(x) for x in clips]})")
        c.expect(column(clips[0]) == "#6a6a6a", f"the Color column says so ({column(clips[0])})")
        e.set_preference("bin.clip_colour", "#5a8a4a")
        until(lambda: outline(clips[0]) == "#5a8a4a")
        c.expect([outline(x) for x in clips] == ["#5a8a4a"] * 3, f"set to green in Settings, they all are ({[outline(x) for x in clips]})")

        def take_menu(path, then=None):
            seen = []

            def look():
                m = QtWidgets.QApplication.activePopupWidget()
                if m is None:
                    QtCore.QTimer.singleShot(20, look)
                    return
                top = m
                seen.append([q.text().split("\t")[0] for q in m.actions() if q.text()])
                for name in path:
                    sub = next((q.menu() for q in m.actions() if q.menu() is not None and q.text() == name), None)
                    if sub is None:
                        top.hide()
                        return
                    m = sub
                    seen.append([(q.text().split("\t")[0], q.isChecked()) for q in m.actions() if q.text()])
                act = next((q for q in m.actions() if q.text().split("\t")[0] == then), None) if then else None
                top.hide()
                if act is not None:
                    act.trigger()
            QtCore.QTimer.singleShot(50, look)
            return seen

        print("== a clip's right-click")
        seen = take_menu(["Clip"])
        binp.clip_menu(QtGui.QCursor.pos(), clips[1])
        settle(0.5)
        clip = [t for t, _ in seen[1]] if len(seen) > 1 else []
        c.expect("Set thumbnail by in mark" in clip, f"its Clip menu says Set thumbnail by in mark ({clip})")
        seen = take_menu(["Color"], then="Red")
        binp.clip_menu(QtGui.QCursor.pos(), clips[1])
        settle(0.5)
        names = [t for t, _ in seen[1]] if len(seen) > 1 else []
        c.expect(names[:1] == ["None"] and names[1:10] == [n for n, _ in B.CO.SWATCHES] and "Other…" in names and names[-1] == "The color clips start with",
                 f"Color: None, the rainbow, Other…, the color clips start with ({names})")
        c.expect(e.object(clips[1])["props"].get("editbrain.color") == "#b85450" and outline(clips[1]) == "#b85450", f"Red outlines it red ({outline(clips[1])})")
        c.expect(outline(clips[0]) == "#5a8a4a", "the others as they were")
        e.undo()
        settle(0.3)
        c.expect("editbrain.color" not in e.object(clips[1])["props"], "one undo step")
        e.redo()
        until(lambda: (binp.by_id[clips[1]]["props"].get("editbrain.color")) == "#b85450")
        seen = take_menu(["Color"], then="None")
        binp.clip_menu(QtGui.QCursor.pos(), clips[1])
        settle(0.5)
        c.expect(len(seen) > 1 and ("Red", True) in seen[1], f"the menu ticks its color ({seen[1] if len(seen) > 1 else seen})")
        c.expect(e.object(clips[1])["props"].get("editbrain.color") == "none" and outline(clips[1]) not in ("#b85450", "#5a8a4a"),
                 f"None takes the outline off ({outline(clips[1])})")
        c.expect(column(clips[1]) is None, "and the Color column shows none")
        seen = take_menu(["Color"], then="The color clips start with")
        binp.clip_menu(QtGui.QCursor.pos(), clips[1])
        settle(0.5)
        c.expect("editbrain.color" not in e.object(clips[1])["props"] and outline(clips[1]) == "#5a8a4a", f"the color clips start with, again ({outline(clips[1])})")

        print("== in a stack")
        binp.stack(ids=[clips[1], clips[2]])
        settle(0.5)
        top = next(s["ids"][0] for s in binp.stacks)
        seen = take_menu(["Color"], then="Blue")
        binp.clip_menu(QtGui.QCursor.pos(), top)
        settle(0.5)
        c.expect(e.object(top)["props"].get("editbrain.color") == "#4a6a9c" and outline(top) == "#4a6a9c", f"the stack's top is colored the same way ({outline(top)})")
        try:
            binp.clip_colour("sideways", [clips[0]])
            c.expect(False, "a color that isn't one is refused")
        except RuntimeError as err:
            c.expect(True, f"a color that isn't one is refused ({err})")

        print("== an original kept in a travel copy")
        e.set_property(b, CONTENTS, clips + [_seq])
        until(lambda: any(r["id"] == _seq for r in binp.model.rows), 5)
        c.expect(column(_seq) is None, f"a sequence has no color of its own ({column(_seq)})")
        e.set_property(_seq, "editbrain.travel_original", True)
        note = sh.theme.color("info").name()
        until(lambda: column(_seq) == note, 5)
        m = binp.model
        row = next(k for k, r in enumerate(m.rows) if r["id"] == _seq)
        tip = m.data(m.index(row, 0), QtCore.Qt.ItemDataRole.ToolTipRole) or ""
        c.expect(column(_seq) == note and "not brought back" in tip, f"kept as it was, it shows the note color and says why on hover ({column(_seq)}, {tip!r})")
        e.set_property(_seq, "editbrain.travel_original", remove=True)
        until(lambda: column(_seq) is None, 5)
        c.expect(column(_seq) is None, "changed, it loses its mark")

        print("== the bin map's pictures")
        e.set_preference("bin.map", {"on": True, "width": 300})
        until(lambda: fv.map.isVisible())
        tiles = [x for x in clips if x in fv.rects()]  # one is under the stack's top
        ok = until(lambda: all(x in fv.mini for x in tiles), 10)
        c.expect(ok and len(tiles) == 2, f"every tile's picture fetched for the map ({len([x for x in tiles if x in fv.mini])} of {len(tiles)})")
        settle(0.3)
        img = grabbed(fv.map)
        k, o = fv.map.scale()
        rr = fv.rects()[clips[0]]
        box = QtCore.QRectF(o.x() + rr.x() * k, o.y() + rr.y() * k, rr.width() * k, rr.height() * k)
        inside = {QtGui.QColor(img.pixel(int(box.x() + box.width() * fx), int(box.y() + box.height() * fy))).name() for fx in (0.3, 0.5, 0.7) for fy in (0.3, 0.5)}
        c.expect(box.width() >= 12 and len(inside) > 1 and "#5a8a4a" not in inside, f"a tile shows its clip's picture, not a block ({box.width():.0f} px wide, {sorted(inside)})")
        edge = QtGui.QColor(img.pixel(int(box.center().x()), int(box.y() + 1)))
        near = max(abs(edge.red() - 0x5a), abs(edge.green() - 0x8a), abs(edge.blue() - 0x4a))
        c.expect(near < 30, f"outlined in its color ({edge.name()}, within {near} of #5a8a4a)")
    finally:
        if sh is not None:
            sh.quit()
        for k in ("bin.clip_colour", "bin.map"):
            if k in saved:
                e.set_preference(k, saved[k])
            else:
                e.set_preference(k, remove=True)
        e.close_project()
    print(f"Bin colors check: {'PASS' if not c.failures else 'FAIL'}")
    sys.exit(1 if c.failures else 0)


if __name__ == "__main__":
    main()
