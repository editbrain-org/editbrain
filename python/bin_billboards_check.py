"""Billboards on stacks in a bin's frame view.

    .venv/bin/python python/bin_billboards_check.py --dir /tmp/binboard

The shell check's camera file as four clips in a bin, in frame view, three of them
stacked. The Bin panel's billboard command gives the stack a color billboard with text:
its picture is that color with the text over it, the count still showing; the stack's
name is the text, and naming the stack changes it. Kept in the bin's view, it is there
after the bin is read again. A clip's-frame billboard shows a clip of the stack darkened
under the text; one of a clip not in the stack is refused, as is a color that isn't one.
Opened, the stack's billboard heads its row and is not a frame: a click on it chooses
nothing, a double-click opens the Billboard window, whose text, color (the clip colors,
then one of your own) and Remove are tried. In the list the folded stack's row is the
billboard's text with its color as a chip. A frame stacked onto it keeps the billboard;
the clip whose frame it shows taken out, it shows the top clip's; Remove billboard takes
it off and keeps the name; unstacking drops it with the stack. The stack's right-click
offers Make billboard… and Remove billboard, and the key is Ctrl+B.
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
STACKS = "bin.stacks"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--socket")
    a = ap.parse_args()
    os.makedirs(a.dir, exist_ok=True)
    from PySide6 import QtCore, QtGui, QtTest, QtWidgets
    from editbrain_shell import actions as A
    from editbrain_shell import billboards as BB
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
        e.set_preference("bin.map", {"on": False})
        _seq, clip = cut(e, a.dir)
        media = e.object(clip)["props"]["editbrain.tracks"][0]["media"]
        clips = [clip] + [e.add_clip(f"cam {n}", media) for n in (2, 3, 4)]
        b = e.add_object("editbrain.bin", {"editbrain.name": "Billboards", CONTENTS: clips})
        e.set_preference(LAYOUT, L.default())
        sh = Shell(e)
        settle(1.0)
        bins = sh.widgets["bins"].instance
        binp = bins.open_bin(b)
        settle(0.5)
        binp.show_frames()
        settle(0.5)
        fv = binp.frames
        until(lambda: all(x in fv.latest for x in clips), 10)

        def run(name, **kw):
            try:
                return A.ACTIONS[name].fn(A.Context(sh, binp.ctx._host.panel), **kw)
            except Exception as ex:  # noqa: BLE001
                return ex

        def picture(rid, fx=0.5, fy=0.5):
            """The color at a share of frame `rid`'s picture."""
            fv.viewport().update()
            settle(0.15)
            r = fv.rect_of(rid)
            img = grabbed(fv.viewport())
            at = (r.topLeft() - fv.offset()) + QtCore.QPointF(r.width() * fx, (r.height() - fv.label_h) * fy)
            return QtGui.QColor(img.pixel(at.toPoint()))

        def stack():
            return next((s for s in binp.stacks if clips[0] in s["ids"]), None)

        print("== a color billboard")
        top = run("bin.stack", ids=clips[:3])
        settle(0.3)
        c.expect(top == clips[0] and stack() is not None, f"three clips stacked ({top})")
        plain = picture(top, 0.04, 0.5).name()
        got = run("bin.billboard", stack=top, text="Nick close-ups", color="#b85450")
        settle(0.3)
        s = stack()
        c.expect(got == top and BB.of(s) == {"color": "#b85450"} and s.get("name") == "Nick close-ups", f"made by its command: the stack has it, its name the text ({s})")
        edge = picture(top, 0.03, 0.06).name()
        fv.viewport().grab().save(os.path.join(a.dir, "color.png"))  # to look at
        c.expect(edge == "#b85450", f"its picture is the color (at its corner {edge}; the clip's picture there was {plain})")
        r = fv.rect_of(top)
        img = grabbed(fv.viewport(), QtCore.QRectF(r.topLeft() - fv.offset(), QtCore.QSizeF(r.width(), r.height() - fv.label_h)).toRect())
        cols = [x for x in range(img.width()) if any(QtGui.QColor(img.pixel(x, y)).lightness() > 200 for y in range(0, img.height(), 2))]
        mid = (cols[0] + cols[-1]) / 2 if cols else -1
        c.expect(cols and abs(mid - img.width() / 2) <= img.width() * 0.06, f"the text over it, centered (light pixels from {cols[:1]} to {cols[-1:]} of {img.width()})")
        badge = fv.badge(r)
        c.expect(len(s["ids"]) == 3 and r.contains(badge.center()), "its count still on it")
        binp.name_stack(top, "Nick CU")
        settle(0.2)
        c.expect(stack().get("name") == "Nick CU" and BB.of(stack()), f"naming the stack changes the text, the billboard stays ({stack()})")
        binp.reload()
        settle(0.5)
        c.expect(BB.of(stack()) == {"color": "#b85450"}, f"kept in the bin's view: there after the bin is read again ({stack()})")

        print("== a clip's frame")
        got = run("bin.billboard", stack=top, clip=clips[1], text="Denna, tunnel mouth")
        settle(0.4)
        c.expect(BB.of(stack()) == {"clip": clips[1]} and BB.clip_of(stack()) == clips[1], f"a clip of the stack's frame ({stack()})")
        until(lambda: fv.latest.get(clips[1]) is not None, 5)
        corner = picture(top, 0.03, 0.06)
        fv.viewport().grab().save(os.path.join(a.dir, "clip.png"))
        c.expect(corner.name() != "#b85450", f"the color gone from its picture ({corner.name()})")
        bad = run("bin.billboard", stack=top, clip=clips[3])
        c.expect(isinstance(bad, Exception) and "own stack" in str(bad), f"a clip not in the stack refused ({bad})")
        bad = run("bin.billboard", stack=top, color="reddish")
        c.expect(isinstance(bad, Exception) and "not a color" in str(bad), f"a color that isn't one refused ({bad})")

        print("== opened")
        fv.open_stack(top)
        settle(0.3)
        c.expect(fv.board_rect is not None and len(fv.open_rects) == 3 and all(fv.board_rect.x() <= rr.x() and fv.board_rect.y() <= rr.y() for rr in fv.open_rects.values()),
                 f"the billboard heads the open stack's row, its three frames after it ({fv.board_rect})")
        binp.select([])
        at = (fv.board_rect.center() - fv.offset()).toPoint()
        QtTest.QTest.mouseClick(fv.viewport(), QtCore.Qt.MouseButton.LeftButton, pos=at)
        settle(0.2)
        fv.viewport().grab().save(os.path.join(a.dir, "open.png"))
        c.expect(binp.chosen() == [] and fv.open == top, f"a click on it chooses nothing and leaves the stack open ({binp.chosen()})")

        sh.answers.append({"text": "Inserts", "color": "#123456"})
        QtTest.QTest.mouseDClick(fv.viewport(), QtCore.Qt.MouseButton.LeftButton, pos=at)
        settle(0.4)
        c.expect(not sh.answers and BB.of(stack()) == {"color": "#123456"} and stack().get("name") == "Inserts", f"a double-click on it asks in the Billboard window, and what is answered is made ({stack()})")
        fv.close_stack()
        settle(0.2)

        print("== the Billboard window")
        box = BB.Box(binp.ctx, sh.windows[0], "Denna, tunnel mouth", [(i, e.object(i)["props"]["editbrain.name"]) for i in clips[:3]], {"clip": clips[1]}, fv.latest.get)
        box.show()
        settle(0.3)
        buttons = [w.text() for w in box.findChildren(QtWidgets.QPushButton)]
        c.expect(box.values() == {"text": "Denna, tunnel mouth", "clip": clips[1]} and box.clip.isVisible() and not box.swatches.isVisible(),
                 f"opens on what the billboard is: its text, a clip's frame, which clip ({box.values()})")
        c.expect({"Cancel", "Change billboard", "Remove billboard"} <= set(buttons), f"its buttons ({buttons})")
        box.kind.set_value("color")
        box.show_kind()
        settle(0.2)
        c.expect(box.swatches.isVisible() and not box.clip.isVisible() and "Other…" in buttons and box.swatches.all() == [h for _, h in BB.CO.SWATCHES], "A color: the clip colors, and Other… for one of your own")
        box.swatches.set("#123456")  # as the picker gives it
        QtTest.QTest.mouseClick(box.swatches, QtCore.Qt.MouseButton.LeftButton, pos=box.swatches.rect_of(3).center().toPoint())
        c.expect(box.values().get("color") == BB.CO.SWATCHES[3][1] and box.swatches.all()[-1] == "#123456", f"a click chooses a color; your own stays after the clip colors ({box.values()})")
        box.text.setText("Inserts")
        box.grab().save(os.path.join(a.dir, "window.png"))
        fresh = BB.Box(binp.ctx, sh.windows[0], "", [], None, fv.latest.get)
        fresh_buttons = [w.text() for w in fresh.findChildren(QtWidgets.QPushButton)]
        c.expect("Make billboard" in fresh_buttons and "Remove billboard" not in fresh_buttons, f"on a stack with none: Make billboard, no Remove ({fresh_buttons})")
        fresh.deleteLater()
        box.remove()
        c.expect(box.removed, "Remove billboard closes it saying so")
        box.deleteLater()
        settle(0.2)

        print("== in the list")
        binp.show_list()
        settle(0.3)
        m = binp.model
        col = next(k for k, cl in enumerate(m.columns) if cl.key == "name")
        row = next(k for k, r in enumerate(m.rows) if r["id"] == top)
        text = m.data(m.index(row, col), QtCore.Qt.ItemDataRole.DisplayRole)
        chip = m.data(m.index(row, col), QtCore.Qt.ItemDataRole.DecorationRole)
        chip = QtGui.QColor(chip.pixmap(12, 12).toImage().pixel(6, 6)).name() if isinstance(chip, QtGui.QIcon) else None
        c.expect(text == "▸ Inserts  (3)" and chip == "#123456", f"the folded stack's row is the billboard's text, its color a chip ({text!r}, {chip})")
        binp.fold(top)
        settle(0.2)
        text = m.data(m.index(next(k for k, r in enumerate(m.rows) if r["id"] == top), col), QtCore.Qt.ItemDataRole.DisplayRole)
        c.expect(text.startswith("▾ Inserts: ") and e.object(top)["props"]["editbrain.name"] in text, f"unfolded, its top clip is named too ({text!r})")
        binp.fold(top)
        binp.show_frames()
        settle(0.4)

        print("== the stack changing")
        run("bin.stack", ids=[clips[3]], onto=top)
        settle(0.3)
        c.expect(len(stack()["ids"]) == 4 and BB.of(stack()) == {"color": "#123456"}, f"a frame stacked onto it: the billboard stays ({stack()})")
        run("bin.billboard", stack=top, clip=clips[1])
        settle(0.2)
        binp.take_out(clips[1], (600.0, 300.0))
        settle(0.3)
        c.expect(clips[1] not in stack()["ids"] and BB.clip_of(stack()) == stack()["ids"][0], f"its clip taken out: it shows the top clip's frame ({stack()})")
        c.expect(stack().get("name") == "Inserts", "its text kept without being given again")

        seenm = []

        def look_menu():
            mm = QtWidgets.QApplication.activePopupWidget()
            if mm is None:
                QtCore.QTimer.singleShot(20, look_menu)
                return
            sub = next((q.menu() for q in mm.actions() if q.menu() is not None and q.text() == "Stack"), None)
            seenm.extend((q.text().split("\t")[0], q.isEnabled()) for q in (sub.actions() if sub else []) if q.text())
            mm.hide()
        QtCore.QTimer.singleShot(50, look_menu)
        binp.select([top])
        binp.clip_menu(QtGui.QCursor.pos(), top)
        settle(0.5)
        c.expect(("Change billboard…", True) in seenm and ("Remove billboard", True) in seenm, f"the stack's right-click ▸ Stack offers both ({seenm})")
        c.expect(type(binp).keys.get("ctrl+b") == "bin.billboard" and sh.keymap.get("bin", {}).get("ctrl+b") == "bin.billboard", "Ctrl+B is its key in a bin")

        got = run("bin.remove_billboard", stack=top)
        settle(0.2)
        c.expect(got == top and BB.of(stack()) is None and stack().get("name") == "Inserts", f"Remove billboard takes it off and keeps the name ({stack()})")
        shows = picture(top, 0.03, 0.06).name()
        c.expect(shows != "#123456", f"it shows its top frame again ({shows})")
        run("bin.billboard", stack=top, color="#4a6a9c")
        run("bin.unstack", ids=[top])
        settle(0.3)
        c.expect(stack() is None and not any(BB.of(s) for s in binp.stacks), "unstacked: the billboard goes with the stack")
        none = run("bin.billboard", stack=clips[3], color="#4a6a9c")
        c.expect(none is None, f"asked of a frame in no stack: nothing made ({none})")
    finally:
        if sh is not None:
            sh.quit()
        if "bin.map" in saved:
            e.set_preference("bin.map", saved["bin.map"])
        else:
            e.set_preference("bin.map", remove=True)
        e.close_project()
    print(f"Bin billboards check: {'PASS' if not c.failures else 'FAIL'}")
    sys.exit(1 if c.failures else 0)


if __name__ == "__main__":
    main()
