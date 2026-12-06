"""Color in the shell: the bin's Recorded as column, the Input color box (Bin ▸ Input
color…) and a timeline item's right-click.

    .venv/bin/python python/m8_colour_shell_check.py --dir /tmp/m8csh

Two of the color check's pictures, A (Rec. 709) and S (beside a Sony sidecar saying
S-Log3 / S-Gamut3.Cine), ingested into a fresh library, as clips in a bin, cut in on
V1. The bin's Recorded as column says what each plays as. With S chosen in the bin, the
Input color box says what the file says (with the camera), offers Automatic, every
space (display ones, then log ones) and Choose a LUT file…; OK with S-Log3 / S-Gamut3
sets it as one undo step, the column then saying "(set)". The action takes a LUT file's
path: copied into the library, the clip set to it, and the box lists it after. Right-
clicking an item cut in from A offers Input color…, which sets A. Each answers within
100 ms.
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
from m8_colour_check import INVERT, SIDECAR, make  # noqa: E402

LIBRARIES = test_media("m8csh")
FLICKS = 705_600_000
RATE = (24, 1)
F = FLICKS // 24
CONTENTS = "editbrain.contents"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--socket")
    a = ap.parse_args()
    from PySide6 import QtCore, QtWidgets
    from editbrain_shell import actions as A
    from editbrain_shell import colour as CO
    from editbrain_shell import layout as L
    from editbrain_shell.__main__ import dark
    from editbrain_shell.shell import Shell

    c = Check()
    e = Engine(a.socket)
    saved = e.preferences("shell.")
    os.makedirs(a.dir, exist_ok=True)
    rec709 = {"color_primaries": "bt709", "color_trc": "bt709", "colorspace": "bt709"}
    srcs = {"A": os.path.join(a.dir, "A709.mov"), "S": os.path.join(a.dir, "C0002.MP4")}
    for src in srcs.values():
        if not os.path.isfile(src):
            make(src, rec709)
    with open(os.path.join(a.dir, "C0002M01.XML"), "w", encoding="utf-8") as f:
        f.write(SIDECAR)
    lut_file = os.path.join(a.dir, "invert.cube")
    with open(lut_file, "w", encoding="utf-8") as f:
        f.write(INVERT)
    library = fresh_library(LIBRARIES)
    shells = []
    try:
        keys = {}
        for n, src in srcs.items():
            jobs = e.ingest(library, [src])
            t0 = time.time()
            while time.time() - t0 < 300:
                j = next((j for j in e.status().ingest if j.library == jobs[0]["library"] and j.job == jobs[0]["job"]), None)
                if j and j.state in ("done", "rejected", "failed"):
                    break
                time.sleep(0.2)
            keys[n] = j.key
        e.close_project()
        path = os.path.join(a.dir, "colour-shell.ebp")
        for ext in ("", "-wal", "-shm"):
            if os.path.exists(path + ext):
                os.remove(path + ext)
        shutil.rmtree(os.path.splitext(path)[0] + " Bins", ignore_errors=True)
        e.open_project(path)
        clips = {n: e.add_clip(n, keys[n]) for n in keys}
        b = e.add_object("editbrain.bin", {"editbrain.name": "Dailies", CONTENTS: list(clips.values())})
        e.set_view(b, "bin.columns", ["name", "duration", "recorded"])
        seq = e.add_sequence("colour", RATE, size=(640, 360))
        e.add_track(seq, "video", "V1")
        e.edit_source("overwrite", seq, clips["A"], ["V1"], 0, 24 * F, 0)
        e.edit_source("overwrite", seq, clips["S"], ["V1"], 0, 24 * F, 24 * F)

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

        def run(action, /, **args):
            return A.ACTIONS[action].fn(A.Context(sh, sh.focused_panel()), **args)

        settle(1.0)
        sh.widgets["bins"].instance.open_bin(b)
        settle(0.8)
        pid, host = next((pid, h) for pid, h in sh.widgets.items() if pid.startswith("bin-"))
        binp = host.instance
        binp.show_list()
        settle(0.5)

        def column(name):
            m = binp.model
            col = next(k for k, cl in enumerate(m.columns) if cl.key == "recorded")
            row = next(k for k, r in enumerate(m.rows) if r["name"] == name)
            return m.data(m.index(row, col), QtCore.Qt.ItemDataRole.DisplayRole)

        print("== the bin says what each was recorded as")
        c.expect([column("A"), column("S")] == ["Rec. 709", "Sony S-Log3 / S-Gamut3.Cine"], f"Recorded as: A {column('A')!r}, S {column('S')!r}")

        print("== the Input color box")
        sh.focus(pid)
        binp.select([clips["S"]])
        settle(0.2)
        c.expect(CO.clips_here(A.Context(sh, sh.focused_panel())) == [clips["S"]], "with the bin focused, it is for the bin's chosen clip")
        d = CO.ColourDialog(e, [clips["S"]])
        said = d.layout().itemAt(0, QtWidgets.QFormLayout.ItemRole.FieldRole).widget().text()
        items = [d.input.itemText(i) for i in range(d.input.count()) if d.input.itemText(i)]
        c.expect(said == "Sony S-Log3 / S-Gamut3.Cine  (Sony ILME-FX3)", f"it says what the file says, with the camera ({said!r})")
        c.expect(items[0] == "Automatic: Sony S-Log3 / S-Gamut3.Cine" and items[-1] == "Choose a LUT file…" and d.input.currentData() == CO.AUTO,
                 f"Automatic first and chosen, Choose a LUT file… last ({items[0]!r} … {items[-1]!r})")
        c.expect(items.index("Rec. 2100 HLG") < items.index("Sony S-Log3 / S-Gamut3") and len(items) == 27, f"display spaces, then log ones ({len(items)} items)")
        d.deleteLater()

        orig_exec = CO.ColourDialog.exec

        def answer(choose):
            """The box the action opens chooses `choose`, and OK."""
            def chosen(dialog):
                dialog.input.setCurrentIndex(dialog.input.findData(choose))
                CO.ColourDialog.exec = orig_exec
                return True
            CO.ColourDialog.exec = chosen

        answer("slog3-sgamut3")
        run("clip.colour")
        settle(0.5)
        info = e.clip_colour(clips["S"])
        c.expect(info["input"] == "slog3-sgamut3", f"OK sets it ({info['input']})")
        c.expect(column("S") == "Sony S-Log3 / S-Gamut3 (set)", f"the column says it was set ({column('S')!r})")
        e.undo()
        settle(0.5)
        c.expect(e.clip_colour(clips["S"])["input"] == "auto" and column("S") == "Sony S-Log3 / S-Gamut3.Cine", "one undo step puts it back")
        t0 = time.perf_counter()
        run("clip.colour", input="rec2100-pq")
        took = (time.perf_counter() - t0) * 1000
        e.undo()

        print("== a LUT file")
        t1 = time.perf_counter()
        run("clip.colour", input=lut_file)
        took_lut = (time.perf_counter() - t1) * 1000
        settle(0.5)
        info = e.clip_colour(clips["S"])
        c.expect(info["input"] == "lut:invert.cube" and info["luts"] == ["invert.cube"] and os.path.isfile(os.path.join(library, "luts", "invert.cube")),
                 f"its path copies it into the library and sets the clip to it ({info['input']}, {info['luts']})")
        c.expect(column("S") == "LUT invert.cube (set)", f"the column says so ({column('S')!r})")
        d = CO.ColourDialog(e, [clips["S"]])
        c.expect(d.input.currentData() == "lut:invert.cube" and d.input.findData("lut:invert.cube") >= 0, "the box lists it after, chosen")
        c.expect(not d.gives.isHidden() and d.gives.currentData() == "rec709" and d.lut_gives() is None, "and says what the LUT gives: Rec. 709 until told, nothing to keep")
        d.gives.setCurrentIndex(d.gives.findData("acescct"))
        c.expect(d.lut_gives() == "acescct", "changed to ACEScct, that is to be kept")
        d.input.setCurrentIndex(d.input.findData("rec709"))
        d.show_gives()
        c.expect(d.gives.isHidden() and d.lut_gives() is None, "a color space has no such row")
        d.deleteLater()
        run("clip.colour", input="lut:invert.cube", gives="acescct")
        said = e.clip_colour(clips["S"])["lut_purposes"]
        c.expect(said == {"invert.cube": {"takes": "slog3-sgamut3cine", "gives": "acescct"}}, f"given with the LUT, what it gives is kept with it, and what it takes is the camera's log ({said})")
        d = CO.ColourDialog(e, [clips["S"]])
        c.expect(d.gives.currentData() == "acescct", "and the box says so after")
        d.deleteLater()
        e.set_lut_purpose("invert.cube", clip=clips["S"])
        e.undo()

        print("== many clips at once")
        from editbrain_shell import colour_lists as CL
        before = {n: e.clip_colour(clips[n])["input"] for n in "AS"}
        e.set_clip_colour([clips["A"], clips["S"]], "auto")
        rows, spaces = CL.rows_of(e)
        by = {r["name"]: r for r in rows}
        c.expect(by["S"]["named"] and by["S"]["camera"] == "Sony ILME-FX3" and not by["A"]["named"] and by["A"]["camera"] == CL.NO_CAMERA,
                 f"each clip's row says its camera and whether its file names a curve (S {by['S']['camera']}, A {by['A']['camera']})")
        first = [s["id"] for s in CL.spaces_for("Sony ILME-FX3", spaces)][:2]
        c.expect(all(i.startswith("slog") for i in first), f"a Sony's rows are offered Sony's log curves first ({first})")
        # S is set to the LUT (its file names S-Log3); A is given it too (its file names no curve).
        run("clip.colour", clips=[clips["A"], clips["S"]], input=lut_file)
        rows, spaces = CL.rows_of(e)
        luts = [r for r in rows if r["input"].startswith("lut:")]
        d = CL.ListDialog("check", "", [r for r in luts if r["named"]], [r for r in luts if not r["named"]], spaces)
        c.expect([it.text(0) for it in d.auto_items] == ["S"] and [it.text(0) for it in d.hand_items] == ["A"],
                 f"the box lists S to go back to Automatic and A to be set by hand ({[it.text(0) for it in d.auto_items]}, {[it.text(0) for it in d.hand_items]})")
        c.expect(d.value() == {"auto": [clips["S"]], "spaces": {}}, f"only those whose file names a curve are ticked to begin with ({d.value()})")
        d.give([clips["A"]], "rec709")
        c.expect(d.value() == {"auto": [clips["S"]], "spaces": {"rec709": [clips["A"]]}} and d.hand_items[0].text(2) == "Rec. 709", "a color space given is shown, and set on OK")
        changes = d.value()
        d.deleteLater()
        both = [clips["A"], clips["S"]]
        n = run("clip.camera_luts_auto", clips=both, changes=changes)
        got = (e.clip_colour(clips["S"])["input"], e.clip_colour(clips["A"])["input"])
        c.expect(n == 2 and got == ("auto", "rec709") and "invert.cube" in e.clip_colour(clips["S"])["luts"], f"the command sets both, the LUT file kept ({n} set: {got})")
        e.undo()
        got = (e.clip_colour(clips["S"])["input"], e.clip_colour(clips["A"])["input"])
        c.expect(got == ("lut:invert.cube", "lut:invert.cube"), f"one Undo puts both back ({got})")
        n = run("clip.camera_luts_auto", clips=both, changes={"auto": [clips["A"]], "spaces": {}})
        c.expect(n == 0 and e.clip_colour(clips["A"])["input"] == "lut:invert.cube", "a clip whose file names no curve is never set to Automatic by it")
        e.set_clip_colour([clips["A"]], "auto")
        n = run("clip.no_named_colour", clips=both, changes={"spaces": {"slog3-sgamut3": both}})
        got = (e.clip_colour(clips["A"])["input"], e.clip_colour(clips["S"])["input"])
        c.expect(n == 1 and got == ("slog3-sgamut3", "lut:invert.cube"), f"Clips with no named color sets those with nothing named or set, and no others ({n} set: {got})")
        only = run("clip.camera_luts_auto", changes={"auto": both, "spaces": {}})
        c.expect(only == 1 and e.clip_colour(clips["A"])["input"] == "slog3-sgamut3", f"with a clip chosen in the bin, only the chosen are listed and set ({only})")
        for n in "AS":
            e.set_clip_colour([clips[n]], before[n])

        print("== a timeline item's right-click")
        e.set_monitor("record")
        e.play_sequence(seq, size=(640, 360))
        settle(1.0)
        tl = sh.widgets["timeline"].instance
        sh.focus("timeline")
        tl.load()
        settle(0.5)
        x = None
        for px in range(0, tl.canvas.width(), 4):
            for _tr, top, lh in tl.canvas.lanes():
                hit = tl.canvas.item_at(QtCore.QPointF(px, top + lh / 2))
                if hit is not None and hit[1]["source"].get("Clip", {}).get("clip") == clips["A"]:
                    x, y = px, top + lh / 2
                    break
            if x is not None:
                break
        c.expect(x is not None, "A's item is on the timeline")
        seen = []

        def take_menu():
            m = QtWidgets.QApplication.activePopupWidget()
            if m is None:
                QtCore.QTimer.singleShot(20, take_menu)
                return
            col = next((q.menu() for q in m.actions() if q.menu() is not None and q.text() == "Color"), None)
            act = next((q for q in col.actions() if q.text() == "Input color…"), None) if col is not None else None
            seen.append([q.text() for q in m.actions() if q.text()] + ([q.text() for q in col.actions() if q.text()] if col is not None else []))
            seen.append([q.text() for q in m.actions() if q.text()])
            m.hide()
            if act is not None:
                answer("rec2020")
                act.trigger()

        if x is not None:
            from PySide6 import QtGui
            QtCore.QTimer.singleShot(50, take_menu)
            ev = QtGui.QContextMenuEvent(QtGui.QContextMenuEvent.Reason.Mouse, QtCore.QPoint(int(x), int(y)), tl.canvas.mapToGlobal(QtCore.QPoint(int(x), int(y))))
            tl.canvas.contextMenuEvent(ev)
            settle(0.8)
        c.expect(bool(seen) and "Input color…" in seen[0], f"the item's menu offers Color ▸ Input color… ({seen[0] if seen else 'no menu'})")
        # The track's eight colors as lines of the clip's menu would make it 29: its own
        # lines are 22 with the heading (Find its bin and Shot among them).
        c.expect(len(seen) > 1 and len(seen[1]) <= 23 and any(t.endswith("track color") for t in seen[1]),
                 f"short: the track's colors are one submenu ({len(seen[1]) if len(seen) > 1 else 0} items)")
        c.expect(e.clip_colour(clips["A"])["input"] == "rec2020", f"which sets its clip ({e.clip_colour(clips['A'])['input']})")
        c.expect(took < 100 and took_lut < 100, f"each answers within 100 ms (a space {took:.0f} ms, a LUT file {took_lut:.0f} ms)")
    finally:
        for s in shells:
            s.quit()
        for k, v in saved.items():
            e.set_preference(k, v)
        e.close_project()
        shutil.rmtree(library, ignore_errors=True)
    print(f"M8 color shell check: {'PASS' if not c.failures else 'FAIL'}")
    sys.exit(1 if c.failures else 0)


if __name__ == "__main__":
    main()
