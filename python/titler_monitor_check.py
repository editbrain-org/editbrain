"""A Titler title edited on the monitors' pictures (titler_monitor.py): the title cut in
under the record playhead is the one the Titler edits, on the record monitor; dragged
there it moves, from a corner it scales, double-clicked it types; each is one undo step;
playing, the picture is the monitor's again; a title in the source monitor (none under the
record playhead) is edited there.

    .venv/bin/python python/titler_monitor_check.py --dir /tmp/titler-monitor
"""

import argparse
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
from editbrain.client import Engine  # noqa: E402
from editbrain_shell import layout as L  # noqa: E402
from m7_shell_check import Check, F, LAYOUT, cut  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--socket")
    a = ap.parse_args()
    os.makedirs(a.dir, exist_ok=True)
    from PySide6 import QtCore, QtGui, QtWidgets
    from editbrain_shell import actions as A
    from editbrain_shell import titler as T
    from editbrain_shell import titler_monitor as TM
    from editbrain_shell import title_library as TL
    from editbrain_shell.__main__ import dark
    from editbrain_shell.shell import Shell

    c = Check()
    e = Engine(a.socket)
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

    sh = None
    try:
        seq, _cam = cut(e, a.dir)
        title = e.make_title("Lower third", content="JANE ROURKE")["clip"]
        v2 = e.add_track(seq, "video", "V2")
        e.edit_source("overwrite", seq, title, ["V1"], 0, 120 * F, 0, patch={"V1": v2})
        e.set_preference(LAYOUT, L.default())
        sh = Shell(e)
        settle(1.5)
        ctx = A.Context(sh, None)
        e.set_monitor("record")
        e.play_sequence(seq)
        e.seek_frame(10)
        e.pause()
        settle(0.5)

        print("== the title under the record playhead")
        A.ACTIONS["titler.window"].fn(ctx)
        until(lambda: TM.current(sh) is not None, 3.0)
        settle(0.5)
        e.set_monitor("record")
        e.seek_frame(10)
        e.pause()
        until(lambda: TM.current(sh) is not None and TM.current(sh).panel.frame == 10, 3.0)
        tm = TM.current(sh)
        panel = tm.panel if tm else None
        c.expect(tm is not None and tm.role == "record" and panel.clip == title and tm.span == (0, 120),
                 f"the Titler edits it, on the record monitor, over its frames ({tm and tm.role}, {panel and panel.clip}, {tm and tm.span})")
        c.expect(tm is not None and panel.frame == 10 and len(tm.bounds) == 1, f"at the title's frame under the playhead, its layer laid out there ({panel and panel.frame}, {tm and len(tm.bounds)})")
        if tm is None or not tm.bounds:
            raise RuntimeError("nothing to edit on the monitor")
        pic = tm.picture()
        c.expect(pic is not None, "the record monitor's picture is where it is edited")

        def screen(p):
            cw, ch = tm.canvas
            dpr = pic.devicePixelRatioF()
            W, H = pic.width() * dpr, pic.height() * dpr
            s = min(W / cw, H / ch)
            x, y = (W - cw * s) / 2, (H - ch * s) / 2
            return QtCore.QPointF((p[0] * s + x) / dpr, (p[1] * s + y) / dpr)

        def mouse(kind, at, button=QtCore.Qt.MouseButton.LeftButton, buttons=None, mods=QtCore.Qt.KeyboardModifier.NoModifier):
            ty = {"press": QtCore.QEvent.Type.MouseButtonPress, "move": QtCore.QEvent.Type.MouseMove,
                  "release": QtCore.QEvent.Type.MouseButtonRelease, "double": QtCore.QEvent.Type.MouseButtonDblClick}[kind]
            if buttons is None:
                buttons = QtCore.Qt.MouseButton.NoButton if kind == "release" else QtCore.Qt.MouseButton.LeftButton
            b = QtCore.Qt.MouseButton.NoButton if kind == "move" else button
            ev = QtGui.QMouseEvent(ty, at, pic.mapToGlobal(at), b, buttons, mods)
            return TM.mouse(sh, "record", pic, ev)

        def centre():
            x0, y0, x1, y1 = tm.bounds[0]["ink"]
            return ((x0 + x1) / 2, (y0 + y1) / 2)

        print("== dragged on the picture")
        pos0 = list((panel.layer() or {}).get("transform", {}).get("position") or [0, 0])
        undo_before = e.project()["undo"]
        p = centre()
        took = mouse("press", screen(p))
        for k in range(1, 6):
            mouse("move", screen((p[0] + 40 * k, p[1])))
            settle(0.02)
        mouse("release", screen((p[0] + 200, p[1])))
        settle(0.3)
        pos1 = list((T.doc_of(e, title)["layers"][0].get("transform") or {}).get("position") or [0, 0])
        c.expect(took and pos1[0] > pos0[0] + 0.1 and abs(pos1[1] - pos0[1]) < 0.01,
                 f"moved: the layer 200 canvas pixels right, on the title itself ({pos0} -> {pos1})")
        c.expect(e.project()["undo"] == "Move title layer", f"one undo step ({e.project()['undo']})")
        p2 = centre()
        c.expect(abs(p2[0] - p[0] - 200) < 6, f"its outline over the picture moved with it ({p[0]:.0f} -> {p2[0]:.0f})")
        e.undo()
        settle(0.3)
        back = (T.doc_of(e, title)["layers"][0].get("transform") or {}).get("position") or [0, 0]
        c.expect(abs(back[0] - pos0[0]) < 1e-6 and e.project()["undo"] == undo_before, f"undone: back where it was ({back})")

        print("== a corner: scaled")
        settle(0.2)
        x0, y0, x1, y1 = tm.bounds[0]["ink"]
        mouse("press", screen((x1, y1)))
        a_ = tm.bounds[0]["anchor"]
        far = (a_[0] + (x1 - a_[0]) * 1.5, a_[1] + (y1 - a_[1]) * 1.5)
        mouse("move", screen(((x1 + far[0]) / 2, (y1 + far[1]) / 2)))
        mouse("move", screen(far))
        mouse("release", screen(far))
        settle(0.3)
        sc = (T.doc_of(e, title)["layers"][0].get("transform") or {}).get("scale") or [1, 1]
        c.expect(abs(sc[0] - 1.5) < 0.05 and abs(sc[1] - 1.5) < 0.05 and e.project()["undo"] == "Scale title layer",
                 f"half as big again, one undo step ({sc}, {e.project()['undo']})")
        e.undo()
        settle(0.3)

        print("== typed on the picture")
        settle(0.2)
        mouse("double", screen(centre()))
        c.expect(tm.typing and tm.cursor in range(0, 12), f"double-clicked: typing, the cursor where it was clicked ({tm.typing}, {tm.cursor})")
        end = QtGui.QKeyEvent(QtCore.QEvent.Type.KeyPress, QtCore.Qt.Key.Key_End, QtCore.Qt.KeyboardModifier.NoModifier)
        TM.key(sh, end)
        for ch_ in ", DIRECTOR":
            TM.key(sh, QtGui.QKeyEvent(QtCore.QEvent.Type.KeyPress, 0, QtCore.Qt.KeyboardModifier.NoModifier, ch_))
        settle(0.1)
        c.expect(tm.cursor == len("JANE ROURKE, DIRECTOR") and "units" in tm.bounds[0] and len(tm.carets()) == len("JANE ROURKE, DIRECTOR") + 1,
                 f"each key typed, the cursor after it, a place for it at each character ({tm.cursor})")
        TM.key(sh, QtGui.QKeyEvent(QtCore.QEvent.Type.KeyPress, QtCore.Qt.Key.Key_Return, QtCore.Qt.KeyboardModifier.NoModifier))
        settle(0.3)
        got = T.doc_of(e, title)["layers"][0].get("content")
        c.expect(not tm.typing and got == "JANE ROURKE, DIRECTOR" and e.project()["undo"] == "Type title",
                 f"Enter: kept on the title, one undo step ({got!r}, {e.project()['undo']})")
        c.expect(panel.fields["content"].toPlainText() == got, "the Titler's Text field says it too")
        e.undo()
        settle(0.3)
        c.expect(T.doc_of(e, title)["layers"][0].get("content") == "JANE ROURKE" and (panel.layer() or {}).get("content") == "JANE ROURKE",
                 "undone: the text as it was, in the Titler too")
        mouse("double", screen(centre()))
        TM.key(sh, QtGui.QKeyEvent(QtCore.QEvent.Type.KeyPress, 0, QtCore.Qt.KeyboardModifier.NoModifier, "X"))
        TM.key(sh, QtGui.QKeyEvent(QtCore.QEvent.Type.KeyPress, QtCore.Qt.Key.Key_Escape, QtCore.Qt.KeyboardModifier.NoModifier))
        settle(0.3)
        c.expect(not tm.typing and T.doc_of(e, title)["layers"][0].get("content") == "JANE ROURKE" and e.project()["undo"] != "Type title",
                 f"Esc: put back, no undo step ({e.project()['undo']})")

        print("== a title in the source monitor")
        other = e.make_title("End card", content="THE END")["clip"]
        e.set_monitor("record")
        e.seek_frame(500)
        e.pause()
        until(lambda: sh.monitor_states["record"].frame == 500, 3.0)
        e.set_monitor("source")
        e.play_clip(other)
        e.pause()
        until(lambda: TM.current(sh) is not None and TM.current(sh).role == "source", 3.0)
        tm2 = TM.current(sh)
        c.expect(tm2 is not None and tm2.role == "source" and tm2.panel.clip == other and tm2.span is None,
                 f"none under the record playhead: the source monitor's title, edited there ({tm2 and tm2.role}, {tm2 and tm2.panel.clip})")

        print("== New: cut in at the record playhead")
        e.set_monitor("record")
        e.seek_frame(600)
        e.pause()
        until(lambda: sh.monitor_states["record"].frame == 600, 3.0)
        undo0 = e.project()["undo"]
        made = A.ACTIONS["titler.new"].fn(ctx, name="Card", content="CHAPTER ONE")
        settle(0.5)
        tl = e.timeline(seq)
        placed = [(t["name"], it["start"] // F, it["dur"] // F) for t in tl["tracks"] for it in t["items"] if (it.get("source") or {}).get("Clip", {}).get("clip") == made]
        c.expect(len(placed) == 1 and placed[0][1] == 600 and placed[0][0] == "V2", f"on V2 at the playhead, over the picture ({placed})")
        e.undo()
        settle(0.3)
        tl = e.timeline(seq)
        c.expect(not any((it.get("source") or {}).get("Clip", {}).get("clip") == made for t in tl["tracks"] for it in t["items"]) and e.project()["undo"] == undo0,
                 "one undo step takes it out again")
        e.redo()
        settle(0.5)
        e.seek_frame(605)
        e.pause()
        until(lambda: TM.current(sh) is not None and TM.current(sh).panel.frame == 5, 3.0)
        tm3 = TM.current(sh)
        p3 = tm3.panel
        c.expect(tm3.role == "record" and p3.clip == made and p3.frame == 5,
                 f"the playhead five frames into it: the new title edited on the record monitor, at its frame 5 ({tm3.role}, {p3.clip == made}, {p3.frame})")
        p3.go_to_frame(30, seek=True)  # as the frame strip does when clicked
        until(lambda: sh.monitor_states["record"].frame == 630, 3.0)
        c.expect(sh.monitor_states["record"].frame == 630, f"its frames' strip moves the record playhead ({sh.monitor_states['record'].frame})")

        print("== the presets")
        p3.show_tab("presets")
        lib = p3.library
        settle(0.5)
        until(lambda: lib.ground is not None, 3.0)
        lib.refresh()
        n = lib.tiles.count()
        c.expect(n == len(lib.presets) and n >= 13 and all(not lib.tiles.item(i).icon().isNull() for i in range(n)),
                 f"a tile for each preset, each drawn ({n})")
        c.expect(lib.ground is not None, "drawn over the picture at the record playhead")
        lib.choose_group("Cards")
        c.expect(0 < lib.tiles.count() < n and all(p_["shown_group"] == "Cards" for p_ in lib.shown()), f"Cards: just those ({lib.tiles.count()})")
        lib.choose_group("")
        lib.search.setText("credits")
        c.expect(lib.tiles.count() >= 1 and all("credit" in f"{p_['title']} {p_['about']}".lower() for p_ in lib.shown()), f"search: credits ({lib.tiles.count()})")
        lib.search.setText("")
        bar_item = next(lib.tiles.item(i) for i in range(lib.tiles.count()) if lib.tiles.item(i).data(QtCore.Qt.ItemDataRole.UserRole) == "lower_third_bar")
        undo1 = e.project()["undo"]
        lib.hover(bar_item)
        settle(0.3)
        c.expect(lib.hovered is not None and len(lib.hovered[1]) == TL.FRAMES, "pointed at: its animation plays in the tile")
        until(lambda: lib.previewing is not None, 2.0)
        at = sh.monitor_states["record"].frame * F  # where the record playhead is (the checks' monitors aren't drawn: a seek may not hold)
        prev = e.timeline(seq, start=at, end=at + F, preview=True)
        shown = [it for t in prev["tracks"] for it in t["items"] if it["start"] == at and it.get("source", {}).get("Clip", {}).get("clip") not in (made, title)]
        c.expect(lib.previewing == "lower_third_bar" and len(shown) == 1, f"a moment later: shown over the cut on the record monitor ({len(shown)})")
        lib.stop_hover()
        settle(0.3)
        after = e.timeline(seq, start=at, end=at + F)
        c.expect(not any(it["start"] == at and it.get("source", {}).get("Clip", {}).get("clip") not in (made, title) for t in after["tracks"] for it in t["items"]) and e.project()["undo"] == undo1,
                 "moved off: taken back, nothing changed")
        # A real double-click on the tile (it both double-clicks and activates it): one title.
        from PySide6.QtTest import QTest
        tile = lib.tiles.visualItemRect(bar_item).center()
        QTest.mouseClick(lib.tiles.viewport(), QtCore.Qt.MouseButton.LeftButton, pos=tile)
        QTest.mouseDClick(lib.tiles.viewport(), QtCore.Qt.MouseButton.LeftButton, pos=tile)
        settle(0.8)
        at = sh.monitor_states["record"].frame * F
        placed = [it for t in e.timeline(seq, start=at, end=at + F)["tracks"] for it in t["items"]
                  if it["start"] == at and it.get("source", {}).get("Clip", {}).get("clip") not in (made, title)]
        c.expect(len(placed) == 1, "double-clicked: cut in at the record playhead")
        c.expect(p3.pages.currentIndex() == 1 and p3.fields_box.isVisible() and not p3.details.isVisible() and p3.details_toggle.isVisible(),
                 "the Edit tab opens on the preset's fields, its layers and settings folded away")
        p3.details_toggle.setChecked(True)
        c.expect(p3.details.isVisible(), "Layers and all settings: unfolded")
        # Typing in one of its fields, then a click on the record monitor's picture: the
        # field's typing ends, so Space plays and isn't typed into the field.
        from PySide6 import QtWidgets
        field = next(f for f in p3.fields_box.findChildren(QtWidgets.QLineEdit) if f.isVisible())
        field.setFocus()
        settle(0.2)
        c.expect(app.focusWidget() is field, "a preset field clicked has the keys")
        QTest.mouseClick(sh.widgets["record"].instance.body.picture, QtCore.Qt.MouseButton.LeftButton)
        settle(0.2)
        c.expect(app.focusWidget() is not field and sh.focused == "record", "a click on the record monitor's picture: the field's typing ends, the keys are the monitor's")

        print("== a preset dropped on the record monitor")
        KT = sys.modules[type(p3).__module__]  # the panel kinds as the shell loaded them
        p3.show_tab("presets")
        e.set_monitor("record")
        e.seek_frame(300)
        e.pause()
        until(lambda: sh.monitor_states["record"].frame == 300, 3.0)

        def items():  # every item (the checks' monitors aren't drawn: after an edit the playhead may read back elsewhere)
            return {(t["id"], it["start"]) for t in e.timeline(seq)["tracks"] for it in t["items"]}
        was = items()
        clip = lib.make("lower_third_bar")
        md = QtCore.QMimeData()
        md.setData(TL.OBJECTS_MIME, json.dumps([clip]).encode())
        md.setData(TL.PRESET_MIME, json.dumps({"preset": "lower_third_bar", "clip": clip}).encode())
        rec = next(h.instance for h in sh.widgets.values() if getattr(getattr(h, "instance", None), "role", None) == "record")
        body = rec.body
        pt = QtCore.QPointF(body.width() / 2, body.height() / 2)
        # Qt delivers a drop only while a real drag is on: the monitor's handler called as Qt would.
        body.dropEvent(QtGui.QDropEvent(pt, QtCore.Qt.DropAction.CopyAction, md, QtCore.Qt.MouseButton.LeftButton, QtCore.Qt.KeyboardModifier.NoModifier))
        settle(0.8)
        placed = items() - was
        c.expect(len(placed) == 1 and next(iter(placed))[1] == sh.monitor_states["record"].frame * F and sh.monitor_states["record"].sequence == seq,
                 f"cut in at the record playhead, the record monitor's sequence kept ({[q[1] // F for q in placed]})")
        c.expect(e.project()["undo"].startswith("New title"), f"one undo step makes and cuts it in ({e.project()['undo']})")
        e.undo()
        settle(0.5)
        c.expect(items() == was, "undone in one step")

        print("== the settings")
        p3.show_edit()
        p3.details_toggle.setChecked(True)
        texts = [i for i, l in enumerate(p3.doc.get("layers") or []) if l.get("type") == "text"]
        p3.layers.setCurrentRow(texts[0])
        settle(0.2)
        c.expect(isinstance(p3.fields["fill"], KT.Swatch) and p3.fields["fill"].colour.startswith("#"), "Fill is a color swatch")
        c.expect(p3.rows["x"] is p3.rows["y"] and p3.key_buttons["x"] is p3.key_buttons["y"], "Position: across and up on one row, one key circle")
        op = p3.fields["opacity"]
        c.expect(op.text().endswith("%") and op.textFromValue(0.5) == "50 %" and abs(op.valueFromText("25 %") - 0.25) < 1e-9,
                 f"Opacity shown and typed as a percentage, kept as a fraction ({op.text()}, {op.textFromValue(0.5)})")
        p3.fields["fill"].set_colour("#ff0000")
        p3.field_changed("fill")
        p3.keep_now()
        settle(0.3)
        c.expect(T.doc_of(e, p3.clip)["layers"][texts[0]]["fill"] == "#ff0000", "a swatch's color goes into the title")
        lay_text = [p3.layers.item(i).text() for i in range(p3.layers.count())]
        c.expect(all(t[:1] in "T▭≡" for t in lay_text), f"each layer marked by its kind ({lay_text})")
        c.expect(p3.animate.isVisibleTo(p3.root) and p3.headings["animate"].isVisibleTo(p3.root), "Animate: its own section for text")
        if os.environ.get("TITLER_SHOT"):  # a picture of the panel, to look at
            p3.root.grab().save(os.environ["TITLER_SHOT"])

        print("== playing")
        e.play()
        settle(0.4)
        c.expect(not mouse("press", screen(centre())), "playing: a click on the picture isn't the title's")
        e.pause()
        settle(0.3)
    except RuntimeError as ex:
        c.expect(False, str(ex))
    finally:
        if sh is not None and sh.windows:
            sh.close()
    for f in c.failures:
        print(f"FAIL: {f}")
    print(f"Titler on the monitor check: {'FAIL' if c.failures else 'PASS'}")
    return 1 if c.failures else 0


if __name__ == "__main__":
    sys.exit(main())
