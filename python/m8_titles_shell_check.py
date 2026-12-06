"""Titles in the shell: Ctrl+T, typing on the picture, the handles, the Title tab, the
guides.

    .venv/bin/python python/m8_titles_shell_check.py --dir /tmp/m8tsh

A flat clip, made here with FFmpeg, is on V1 of a 640x360 sequence. Ctrl+T makes a
title in the bin and cuts it in at the record playhead on V2 for 5 seconds, as one
undo step, opening the Title tab with the record monitor editing it and its text chosen
to type over. Typing, J K L and Space among the letters, types and moves nothing; Enter
keeps it as one undo step, Esc puts it back, Shift+Enter makes a new line. On the
picture, dragging inside the title moves it, a corner scales it (Shift: one direction),
past a corner rotates it, and the anchor moves with the block left where it is, each
one undo step. The Title tab's controls change the look; a click elsewhere ends typing;
Play ends editing, and Esc on the monitor. Double-clicking the title in the timeline
edits it again, parked on it; double-clicking a title clip in the bin edits the clip on
the source monitor. Ctrl+Shift+G turns the guides off and back to the menu's mix.

Color clips: New color with a fill makes one in the bin as one undo step; the Color
box's Linear makes a black to white gradient, a click on its stops bar adds a stop, and
Make + Cut In cuts it in at the record playhead for 5 seconds, drawn across the frame;
double-clicked, the box changes it (OK one undo step, Cancel none); chosen in the
timeline, the Title tab shows its color controls and changes it. Bars and tone, the
leader and silence are on Bin > New (and Cut In New): bars made in the bin play in the
source monitor when double-clicked; a leader cut in lands at the record playhead with
its pair, 8 seconds, as one undo step.
"""

import argparse
import json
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

LIBRARIES = test_media("m8tsh")
FLICKS = 705_600_000
RATE = (24000, 1001)
F = FLICKS * 1001 // 24000
CONTENTS = "editbrain.contents"
AT = 24


def mattes(e, seq):
    """The delivery mattes cut into a sequence: [(track, item)]."""
    return [(t, it) for t in e.timeline(seq)["tracks"] for it in t["items"] if "matte" in ((it.get("props") or {}).get("editbrain.title") or {})]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--socket")
    a = ap.parse_args()
    from PySide6 import QtCore, QtGui, QtWidgets
    from editbrain_shell import actions as A
    from editbrain_shell import layout as L
    from editbrain_shell import titles as TI
    from editbrain_shell.__main__ import dark
    from editbrain_shell.shell import Shell

    c = Check()
    e = Engine(a.socket)
    saved = e.preferences("shell.")
    os.makedirs(a.dir, exist_ok=True)
    src = os.path.join(a.dir, "flat_blue.mov")
    if not os.path.isfile(src):
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=0x3060a0:s=640x360:r=24000/1001", "-t", "12",
                        "-c:v", "libx264", "-g", "6", "-pix_fmt", "yuv420p", src], check=True)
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
        key = j.key
        e.close_project()
        path = os.path.join(a.dir, "titles-shell.ebp")
        for ext in ("", "-wal", "-shm"):
            if os.path.exists(path + ext):
                os.remove(path + ext)
        shutil.rmtree(os.path.splitext(path)[0] + " Bins", ignore_errors=True)
        e.open_project(path)
        e.set_preference(TI.GUIDES, remove=True)
        for role in ("source", "record"):
            e.set_monitor_guides(role)
        clip = e.add_clip("blue", key)
        b = e.add_object("editbrain.bin", {"editbrain.name": "Dailies", CONTENTS: [clip]})
        seq = e.add_sequence("titles", RATE, size=(640, 360))
        v1 = e.add_track(seq, "video", "V1")
        e.edit_source("overwrite", seq, clip, ["V1"], 0, 240 * F, 0)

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

        K, M = QtCore.Qt.Key, QtCore.Qt.KeyboardModifier

        def press(k, text="", mods=M.NoModifier):
            w = app.focusWidget() or sh.windows[0]
            for kind in (QtCore.QEvent.Type.KeyPress, QtCore.QEvent.Type.KeyRelease):
                app.sendEvent(w, QtGui.QKeyEvent(kind, k, mods, 0, 0, 0, text))
            app.processEvents()

        def type_(s):
            for ch in s:
                if ch == " ":
                    press(K.Key_Space, " ")
                elif ch == "\n":
                    press(K.Key_Return, "\r", M.ShiftModifier)
                else:
                    press(getattr(K, f"Key_{ch.upper()}"), ch, M.ShiftModifier if ch.isupper() else M.NoModifier)

        def ed():
            return sh.title_edit

        def title_of(target):
            return e.title(target, size=(640, 360))["title"]

        def record():
            return next(m for m in e.status().monitors if m.monitor == 1)

        def source():
            return next(m for m in e.status().monitors if m.monitor == 2)

        def pic(role="record"):
            return next(h.instance.body.picture for h in sh.widgets.values() if h.panel["kind"] == "monitor" and h.panel["args"].get("monitor") == role)

        def screen(w, p):
            """A canvas point on the picture widget."""
            dpr = w.devicePixelRatioF()
            W, H = w.width() * dpr, w.height() * dpr
            s = min(W / 640, H / 360)
            return QtCore.QPointF(((W - 640 * s) / 2 + p[0] * s) / dpr, ((H - 360 * s) / 2 + p[1] * s) / dpr), dpr / s

        def mouse(w, kind, at, mods=M.NoModifier, button=QtCore.Qt.MouseButton.LeftButton):
            Ty = QtCore.QEvent.Type
            t = {"press": Ty.MouseButtonPress, "move": Ty.MouseMove, "release": Ty.MouseButtonRelease, "double": Ty.MouseButtonDblClick}[kind]
            buttons = QtCore.Qt.MouseButton.NoButton if kind == "release" else button
            g = w.mapToGlobal(at)
            app.sendEvent(w, QtGui.QMouseEvent(t, at, QtCore.QPointF(g), button if kind != "move" else QtCore.Qt.MouseButton.NoButton, buttons, mods))
            app.processEvents()

        def drag(w, frm, to, mods=M.NoModifier, steps=6):
            """A drag on the picture from one canvas point to another, in steps; the ms a step."""
            a_, _ = screen(w, frm)
            b_, _ = screen(w, to)
            mouse(w, "press", a_, mods)
            t = time.perf_counter()
            for i in range(1, steps + 1):
                mouse(w, "move", a_ + (b_ - a_) * (i / steps), mods)
            ms = (time.perf_counter() - t) * 1e3 / steps
            mouse(w, "release", b_, mods)
            return ms

        sh.widgets["bins"].instance.open_bin(b)
        settle(0.5)
        e.set_monitor("record")
        e.play_sequence(seq, size=(640, 360))
        e.seek_frame(AT)
        settle(1.0)
        sh.focus("timeline")
        sh.widgets["timeline"].instance.canvas.setFocus()
        settle(0.3)

        print("== Ctrl+T")
        undo0 = e.project()["undo"]
        t = time.perf_counter()
        press(K.Key_T, "\x14", M.ControlModifier)
        ms = (time.perf_counter() - t) * 1e3
        settle(0.3)
        tracks = e.timeline(seq)["tracks"]
        v2 = next((t for t in tracks if t["name"] == "V2"), None)
        items = v2["items"] if v2 else []
        c.expect(len(items) == 1 and items[0]["start"] == AT * F and items[0]["dur"] == 120 * F,
                 f"a title cut in at the record playhead on V2, added above the picture on V1, for 5 s ({[(i['start'] // F, i['dur'] // F) for i in items]})")
        c.expect(ms < 400, f"in {ms:.0f} ms (under 400, the Title tab built the first time)")
        item = items[0]["id"] if items else 0
        clips = [o for o in e.objects("editbrain.clip") if "editbrain.title" in o["props"]]
        contents = next(o for o in e.objects(ids=[b]))["props"].get(CONTENTS, [])
        c.expect(len(clips) == 1 and clips[0]["id"] in contents and clips[0]["props"].get("editbrain.name") == "Title 1",
                 f"and the title clip, Title 1, in the bin used last ({[o['props'].get('editbrain.name') for o in clips]})")
        tab = sh.widgets.get(TI.PANEL)
        c.expect(tab is not None and tab.isVisible() and tab.instance.form.isEnabled(), "the Title tab opens beside Bins")
        c.expect(ed() is not None and ed().target == item and ed().role == "record" and ed().typing and (ed().sel, ed().cursor) == (0, 5),
                 "the record monitor edits it, its text chosen to type over")
        c.expect(record().title_editing == item, f"the engine says so ({record().title_editing})")

        print("== typing")
        frame0 = record().frame
        t = time.perf_counter()
        type_("Jokes all")
        ms = (time.perf_counter() - t) * 1e3 / 9
        settle(0.2)
        r = record()
        c.expect(not r.playing and r.frame == frame0, f"J, K, L and Space type: nothing plays or moves (frame {r.frame})")
        c.expect(ed().text == "Jokes all" and ed().cursor == 9, f"the text typed over the chosen ({ed().text!r})")
        c.expect(ms < 30, f"{ms:.1f} ms a key (under 30)")
        c.expect(tab.instance.text.toPlainText() == "Jokes all", "the Title tab's text follows")
        press(K.Key_Left, mods=M.ShiftModifier)
        press(K.Key_Left, mods=M.ShiftModifier)
        press(K.Key_Left, mods=M.ShiftModifier)
        type_("ways")
        press(K.Key_Backspace)
        type_("s")
        c.expect(ed().text == "Jokes ways", f"Shift+Left chooses back, typing replaces it, Backspace takes one off ({ed().text!r})")
        press(K.Key_Return, "\r")
        c.expect(not ed().typing and title_of(item)["text"] == "Jokes ways", "Enter ends typing, the text kept")
        u = e.project()["undo"]
        e.undo()
        settle(0.2)
        c.expect(title_of(item)["text"] == "Title", f"the typing is one undo step ({u!r}): undone, the text is Title again ({title_of(item)['text']!r})")
        e.redo()
        settle(0.2)
        c.expect(title_of(item)["text"] == "Jokes ways", "and redone")
        e.undo()
        e.undo()
        settle(0.2)
        c.expect(not any(t["items"] for t in e.timeline(seq)["tracks"] if t["name"] == "V2") and not
                 [o for o in e.objects("editbrain.clip") if "editbrain.title" in o["props"]], "Ctrl+T itself is one undo step: undone, the title and its clip go")
        e.redo()
        e.redo()
        settle(0.3)
        c.expect(ed() is None or ed().target == item, "editing follows")
        if ed() is None:
            run("title.edit", target=item)

        print("== the handles")
        w = pic()
        L_ = ed().layout
        block = [tuple(p) for p in L_["block"]]
        mid = ((block[0][0] + block[2][0]) / 2, (block[0][1] + block[2][1]) / 2)
        _, k = screen(w, mid)
        x0 = title_of(item)["transform"]["x"]
        u0 = e.project()["undo"]
        ms = drag(w, mid, (mid[0] + 64, mid[1] + 36))
        settle(0.2)
        tr = title_of(item)["transform"]
        c.expect(abs(tr["x"] - (x0 + 0.1)) < 0.004 and abs(tr["y"] - 0.6) < 0.004, f"dragging inside moves it ({tr['x']:.3f}, {tr['y']:.3f}; 0.1 and 0.1 of the frame)")
        c.expect(ms < 30, f"{ms:.1f} ms a step of the drag (under 30)")
        u1 = e.project()["undo"]
        e.undo()
        settle(0.2)
        c.expect(abs(title_of(item)["transform"]["x"] - x0) < 1e-9 and u1 != u0, f"one undo step ({u1!r})")
        e.redo()
        settle(0.2)
        L_ = ed().layout
        block = [tuple(p) for p in L_["block"]]
        anchor = tuple(L_["anchor"])
        corner = block[2]
        far = (anchor[0] + (corner[0] - anchor[0]) * 1.5, anchor[1] + (corner[1] - anchor[1]) * 1.5)
        drag(w, corner, far)
        settle(0.2)
        tr = title_of(item)["transform"]
        c.expect(abs(tr["scale_x"] - 1.5) < 0.02 and abs(tr["scale_y"] - 1.5) < 0.02, f"a corner scales it ({tr['scale_x']:.3f}, {tr['scale_y']:.3f}; 1.5)")
        L_ = ed().layout
        block = [tuple(p) for p in L_["block"]]
        corner = block[1]
        wider = (corner[0] + 40, corner[1])
        drag(w, corner, wider, M.ShiftModifier)
        settle(0.2)
        tr2 = title_of(item)["transform"]
        c.expect(tr2["scale_x"] > tr["scale_x"] + 0.1 and abs(tr2["scale_y"] - tr["scale_y"]) < 0.01,
                 f"with Shift, one direction ({tr2['scale_x']:.3f}, {tr2['scale_y']:.3f})")
        L_ = ed().layout
        block = [tuple(p) for p in L_["block"]]
        anchor = tuple(L_["anchor"])
        corner = block[2]
        out = (corner[0] + 14 * k, corner[1] + 14 * k)
        c.expect(ed().hit(out, k) == ("rotate", 2), f"just past a corner is rotation ({ed().hit(out, k)})")
        import math
        ang = math.atan2(out[1] - anchor[1], out[0] - anchor[0]) + math.radians(30)
        rr = math.dist(out, anchor)
        drag(w, out, (anchor[0] + rr * math.cos(ang), anchor[1] + rr * math.sin(ang)), M.ShiftModifier)
        settle(0.2)
        rot = title_of(item)["transform"]["rotation"]
        c.expect(rot == 30, f"past a corner rotates it, Shift by 15 degrees ({rot})")
        L_ = ed().layout
        block0 = [tuple(p) for p in L_["block"]]
        drag(w, tuple(L_["anchor"]), (block0[0][0] + 2 * k, block0[0][1] + 2 * k), M.ControlModifier)
        settle(0.2)
        tr = title_of(item)["transform"]
        block1 = [tuple(p) for p in ed().layout["block"]]
        moved = max(math.dist(p, q) for p, q in zip(block0, block1))
        c.expect((tr["anchor_x"], tr["anchor_y"]) == (0, 0) and moved < 0.5,
                 f"Ctrl+dragging the anchor near a corner snaps to it, the block staying put ({tr['anchor_x']}, {tr['anchor_y']}; moved {moved:.2f} px)")

        print("== typing on the picture")
        L_ = ed().layout
        carets = L_["carets"]
        at = ((carets[5][0][0] + carets[5][1][0]) / 2, (carets[5][0][1] + carets[5][1][1]) / 2)
        p, _ = screen(w, at)
        mouse(w, "press", p)
        mouse(w, "release", p)
        mouse(w, "double", p)
        mouse(w, "release", p)
        c.expect(ed().typing and ed().cursor == 5, f"double-clicking inside types there ({ed().typing}, cursor {ed().cursor})")
        type_("\nx")
        c.expect(ed().text == "Jokes\nx ways", f"Shift+Enter makes a new line ({ed().text!r})")
        press(K.Key_Escape)
        c.expect(not ed().typing and title_of(item)["text"] == "Jokes ways", "Esc puts the text back")
        mouse(w, "double", p)
        mouse(w, "release", p)
        type_("y")
        bins = sh.widgets["bins"]
        mouse(bins, "press", QtCore.QPointF(5, 5))
        mouse(bins, "release", QtCore.QPointF(5, 5))
        c.expect(not ed().typing and title_of(item)["text"] == "Jokesy ways", f"a click elsewhere ends typing, kept ({title_of(item)['text']!r})")

        print("== the Title tab")
        tab = sh.widgets[TI.PANEL]
        TI.show_panel(A.Context(sh, None))
        settle(0.2)
        ti = tab.instance
        u0 = e.project()["undo"]
        ti.fields["size"].setValue(96)
        c.expect(title_of(item)["size"] == 96 and e.project()["undo"] != u0, "Size: one undo step")
        ti.fields["shadow.on"].setChecked(True)
        ti.fields["shadow.distance"].setValue(12)
        t_ = title_of(item)
        c.expect(t_["shadow"]["on"] and t_["shadow"]["distance"] == 12, "Drop shadow on, its distance")
        ti.fields["opacity"].setValue(50)
        ti.fields["transform.rotation"].setValue(-10)
        t_ = title_of(item)
        c.expect(t_["opacity"] == 0.5 and t_["transform"]["rotation"] == -10, f"opacity in percent, rotation in degrees ({t_['opacity']}, {t_['transform']['rotation']})")
        ti.fields["align:left"].click()
        c.expect(title_of(item)["align"] == "left", "Align left")
        # A family editbrain ships, by name: the first the list has could be anything (on a Mac a
        # hidden face of numerals only, drawing the words as boxes).
        fam = next((f for f in ("JetBrains Mono", "Source Serif 4", "Anton") if f != t_["font"] and ti.font.findText(f) >= 0), None)
        if fam:
            ti.font.activated.emit(ti.font.findText(fam))
            c.expect(title_of(item)["font"] == fam, f"a font chosen ({fam})")
        ti.text.setFocus()
        settle(0.1)
        ti.text.selectAll()
        ti.text.insertPlainText("From the tab")
        c.expect(ed().typing and title_of(item)["text"] == "From the tab", "typing in the tab's text box types the title")
        ti.text.clearFocus()
        settle(0.1)
        c.expect(not ed().typing, "and leaving it ends typing")
        e.undo()
        settle(0.2)
        c.expect(ti.text.toPlainText() == "Jokesy ways", f"undone, the tab follows ({ti.text.toPlainText()!r})")

        print("== ending and editing again")
        sh.focus("record")
        run("editbrain.play_stop")
        settle(0.5)
        run("editbrain.play_stop")
        settle(0.3)
        c.expect(ed() is None and record().title_editing == 0 and not ti.form.isEnabled(), "playing ends editing: the handles go, the tab empties")
        e.seek_frame(200)
        settle(0.3)
        tl = sh.widgets["timeline"].instance
        tl.load()
        settle(0.2)
        lane = next((top, lh) for t, top, lh in tl.canvas.lanes() if t["name"] == "V2")
        x = 0
        while x < tl.canvas.width() and (tl.canvas.item_at(QtCore.QPointF(x, lane[0] + lane[1] / 2)) or (None, {}))[1].get("id") != item:
            x += 2
        pt = QtCore.QPointF(x + 2, lane[0] + lane[1] / 2)
        app.sendEvent(tl.canvas, QtGui.QMouseEvent(QtCore.QEvent.Type.MouseButtonDblClick, pt, QtCore.QPointF(tl.canvas.mapToGlobal(pt)),
                                                  QtCore.Qt.MouseButton.LeftButton, QtCore.Qt.MouseButton.LeftButton, M.NoModifier))
        settle(0.3)
        r = record()
        c.expect(ed() is not None and ed().target == item and ed().role == "record" and AT <= r.frame < AT + 120,
                 f"double-clicking it in the timeline edits it again, parked on it (frame {r.frame})")
        sh.focus("record")
        press(K.Key_Escape, "\x1b")
        c.expect(ed() is None and record().title_editing == 0, "Esc on the monitor ends editing")

        print("== a title clip in the bin")
        title_clip = clips[0]["id"] if clips else 0
        binp = next(h.instance for pid, h in sh.widgets.items() if pid.startswith("bin-"))
        binp.load_row(binp.by_id[title_clip])
        settle(0.5)
        c.expect(ed() is not None and ed().target == title_clip and ed().role == "source" and source().clip == title_clip and source().title_editing == title_clip,
                 "double-clicking it in the bin edits the clip, on the source monitor")
        ed().change({"text": "Clip text"})
        c.expect(title_of(title_clip)["text"] == "Clip text" and title_of(item)["text"] == "Jokesy ways", "the clip changes, not its use")
        run("title.done")

        print("== the delivery matte")
        import numpy as np

        def canvas(n):
            e.seek_frame(n)
            t0 = time.time()
            while time.time() - t0 < 5 and e.status().pacer.shown_frame != n:
                time.sleep(0.01)
            return np.frombuffer(e.read_pixels(0, 0, 640, 360, originals=True), np.float32).reshape(360, 640, 4)[..., :3]

        sh.focus("record")
        before = len(e.timeline(seq)["tracks"])
        u0 = e.project()["undo"]
        t = time.perf_counter()
        made = run("sequence.matte", aspect="2.39")
        ms = (time.perf_counter() - t) * 1e3
        tracks = e.timeline(seq)["tracks"]
        top = tracks[-1] if tracks else {}
        end = max(t_["end"] for t_ in tracks[:-1])
        c.expect(len(tracks) == before + 1 and [i["id"] for i in top.get("items", [])] == [made] and top["items"][0]["start"] == 0 and top["items"][0]["dur"] == end,
                 f"Sequence ▸ Delivery matte ▸ 2.39: over the whole sequence, on a track of its own above the rest, in {ms:.0f} ms")
        px = canvas(200)
        bar = round((360 - 640 / 2.39) / 2)  # 46 lines
        c.expect(px[:bar].max() < 0.01 and px[360 - bar:].max() < 0.01 and px[bar + 2:360 - bar - 2, :, 2].min() > 0.4,
                 f"the canvas itself is black {bar} lines top and bottom, the picture between (it renders, unlike the guides)")
        c.expect(e.project()["undo"] != u0, f"one undo step ({e.project()['undo']!r})")
        run("sequence.matte", aspect="9:16")
        px = canvas(200)
        side = round((640 - 360 * 9 / 16) / 2)
        c.expect(len(have := mattes(e, seq)) == 1 and have[0][1]["id"] == made and px[:, :side - 1].max() < 0.01 and px[:, side + 2:640 - side - 2, 2].min() > 0.4,
                 "9:16 again changes the same one: pillars at the sides")
        binp = next(h.instance for pid, h in sh.widgets.items() if pid.startswith("bin-"))
        matte_clip = next(o["id"] for o in e.objects("editbrain.clip") if "matte" in (o["props"].get("editbrain.title") or {}))
        binp.load_row(binp.by_id[matte_clip]) if matte_clip in binp.by_id else None
        settle(0.3)
        c.expect(ed() is None, "a matte is not a title to edit")
        run("sequence.matte", aspect="")
        c.expect(mattes(e, seq) == [] and canvas(200)[:bar].min() > 0.1, "None takes it off")
        e.undo()
        c.expect(len(mattes(e, seq)) == 1, "undone, it is back")

        print("== color clips")
        from editbrain_shell import generated as GE
        run("sequence.matte", aspect="")  # the matte above off: its pillars would cover the picture's sides
        tl = next(h.instance for h in sh.widgets.values() if h.panel["kind"] == "timeline")
        sh.focus(next(pid for pid in sh.widgets if pid.startswith("bin-")))
        u0 = e.project()["undo"]
        red = run("media.new_colour", fill={"kind": "solid", "stops": [{"colour": "#c02010", "at": 0}]})
        contents = e.object(binp.bin)["props"].get(CONTENTS) or []
        c.expect(red in contents and e.clips([red])[0].get("generated") == "colour" and e.project()["undo"] != u0,
                 f"New color with a fill: a color clip in the bin, one undo step ({e.project()['undo']!r})")
        e.undo()
        c.expect(red not in (e.object(binp.bin)["props"].get(CONTENTS) or []) and not any(o["id"] == red for o in e.objects("editbrain.clip")), "undone: clip and bin entry gone together")

        def in_box(*steps):
            """The next Color box shown (not waiting, as nobody is there to answer it),
            the steps run on it, its buttons' answer its own."""
            orig = GE.ColourDialog.exec

            def answered(d):
                GE.ColourDialog.exec = orig
                d.show()
                settle(0.1)
                for step in steps:
                    step(d)
                    settle(0.05)
                d.hide()
                return d.result()
            GE.ColourDialog.exec = answered

        def button(d, text):
            return next(b for b in d.findChildren(QtWidgets.QAbstractButton) if b.text().replace("&", "") == text)

        e.set_monitor("record")
        e.seek_frame(100)
        sh.focus(next(pid for pid in sh.widgets if pid.startswith("bin-")))
        settle(0.3)
        in_box(lambda d: d.editor.kinds["linear"].click(),
               lambda d: c.expect(d.editor.fill["kind"] == "linear" and [s_["colour"] for s_ in d.editor.fill["stops"]] == ["#000000", "#ffffff"],
                                  f"the box: Linear makes a gradient from black to white ({d.editor.fill['stops']})"),
               lambda d: d.editor.stops.mousePressEvent(QtGui.QMouseEvent(QtCore.QEvent.Type.MouseButtonPress, QtCore.QPointF(d.editor.stops.x_of(0.5), 8),
                                                                           QtCore.QPointF(), QtCore.Qt.MouseButton.LeftButton, QtCore.Qt.MouseButton.LeftButton, M.NoModifier)),
               lambda d: c.expect(len(d.editor.fill["stops"]) == 3 and abs(d.editor.fill["stops"][1]["at"] - 0.5) < 0.02,
                                  f"a click on the stops bar adds a stop there, its color what was there ({d.editor.fill['stops'][1]})"),
               lambda d: button(d, "Make + Cut In").click())
        item = run("media.new_colour")
        settle(0.4)
        row = next((it for t in e.timeline(seq)["tracks"] for it in t["items"] if it["id"] == item), None)
        frame = F
        c.expect(row is not None and row["start"] == 100 * frame and row["dur"] == round(5 * 24000 / 1001) * frame,
                 f"Make + Cut In: cut in at the record playhead for 5 seconds ({row and (row['start'] // frame, row['dur'] // frame)})")
        px = canvas(110)
        # Read along the picture's foot, clear of the title cut in above it earlier (its
        # words lie over the upper middle): a mean over every row read that title too.
        cols = px[300:, :, 0].mean(axis=0)
        c.expect(cols[0] < 0.02 and cols[-1] > 0.98 and abs(cols[320] - 0.5) < 0.03, f"its picture: black to white across ({cols[0]:.3f} {cols[320]:.3f} {cols[-1]:.3f})")
        u1 = e.project()["undo"]
        in_box(lambda d: d.editor.kinds["radial"].click(), lambda d: button(d, "OK").click())
        run("title.edit", target=item)
        settle(0.3)
        c.expect(title_of(item)["fill"]["kind"] == "radial" and e.project()["undo"] != u1, "double-clicked (title.edit), the box changes it: radial, one undo step")
        u2 = e.project()["undo"]
        in_box(lambda d: d.editor.kinds["solid"].click(), lambda d: button(d, "Cancel").click())
        run("title.edit", target=item)
        settle(0.3)
        c.expect(title_of(item)["fill"]["kind"] == "radial" and e.project()["undo"] == u2, "Cancel leaves it as it was, no undo step")
        tl.select([row])
        run("title.window")
        settle(0.8)
        tab = next(h.instance for h in sh.widgets.values() if h.panel["kind"] == "title")
        c.expect(tab.colour.isVisible() and tab.colour.fill["kind"] == "radial" and not tab.scroll.isVisible(),
                 "chosen in the timeline, the Title tab shows its color in place of the text controls")
        v = e.project()["version"]
        tab.colour.kinds["linear"].click()
        settle(0.3)
        c.expect(title_of(item)["fill"]["kind"] == "linear" and e.project()["version"] == v + 1,
                 f"a change there is made, one undo step ({title_of(item)['fill']['kind']}, version {v} to {e.project()['version']})")
        tl.select([])
        settle(0.6)
        c.expect(not tab.colour.isVisible() and tab.scroll.isVisible(), "chosen no more, the text controls again")

        print("== bars, leader, silence")
        sh.focus(next(pid for pid in sh.widgets if pid.startswith("bin-")))
        bars = run("media.new_bars")
        c.expect(bars in (e.object(binp.bin)["props"].get(CONTENTS) or []) and e.clips([bars])[0].get("generated") == "bars", "Bin > New > Bars and tone: in the bin")
        names = {n for _, n in sh.menu_items}
        c.expect({"media.new_bars", "media.new_leader", "media.new_silence", "media.new_leader_cut_in"} <= names, "Bin > New and New, cut in list them")
        binp.load_row(binp.by_id.get(bars) or {"id": bars, "kind": "editbrain.clip", "info": e.clips([bars])[0], "props": {"editbrain.title": {"bars": {}}}})
        settle(0.5)
        c.expect(ed() is None and source().clip == bars, "double-clicked in the bin, bars play in the source monitor (nothing to edit)")
        e.set_monitor("record")
        e.seek_frame(300)
        settle(0.3)
        at = record().frame
        items = run("media.new_leader_cut_in")
        rows = [it for t in e.timeline(seq)["tracks"] for it in t["items"] if it["id"] in (items or [])]
        c.expect(len(rows) == 3 and all(r_["start"] == at * F and r_["dur"] == 192 * F for r_ in rows),
                 f"Cut In New > Countdown leader: picture and its stereo pair at the record playhead, 8 seconds ({[(r_['start'] // F, r_['dur'] // F) for r_ in rows]}, playhead {at})")
        e.undo()
        left = [it for t in e.timeline(seq)["tracks"] for it in t["items"] if it["id"] in (items or [])]
        c.expect(not left and not any(o["props"].get("editbrain.name") == "Leader" for o in e.objects("editbrain.clip")), "one undo step takes it all away, clip and items")
        e.redo()
        quiet = run("media.new_silence")
        c.expect(e.clips([quiet])[0].get("generated") == "silence", "New > Silence")
        layers = run("media.new_adjustment_cut_in")
        tracks = e.timeline(seq)["tracks"]
        on = [(t["label"], it) for t in tracks for it in t["items"] if it["id"] in (layers or [])]
        under = [t["label"] for t in tracks if t["kind"] == "Video" and any(it["id"] not in layers and it["start"] < at * F + 240 * F and at * F < it["start"] + it["dur"] for it in t["items"])]
        c.expect(len(on) == 1 and on[0][1]["start"] == at * F and on[0][0] not in under and on[0][0] != "V1",
                 f"Cut In New > Adjustment layer: at the playhead on a picture track above, free there ({[l for l, _ in on]}; pictures on {under})")
        e.undo()

        print("== guides")
        sh.focus("record")
        press(K.Key_G, "\x07", M.ControlModifier | M.ShiftModifier)
        g = json.loads(record().guides_json or "{}")
        c.expect(g == TI.FIRST_GUIDES, f"Ctrl+Shift+G, the first time: the safe areas and center cross ({g})")
        run("monitor.guides", monitor="record", aspect="2.39", mask="dim")
        run("monitor.toggle_guides")
        c.expect(json.loads(record().guides_json or "{}") == TI.NO_GUIDES, "again: off")
        run("monitor.toggle_guides")
        g = json.loads(record().guides_json or "{}")
        c.expect(g == {**TI.FIRST_GUIDES, "aspect": "2.39", "mask": "dim"}, f"and back as the menu last set them ({g})")
        from editbrain_shell import menus as M_
        menu = M_.Menu(A.Context(sh, None), "monitor.picture")
        m = TI.guides_menu(A.Context(sh, None), "record", menu).q
        names = [q.text().split("\t")[0] for q in m.actions()]
        c.expect(names[:4] == ["Safe areas", "Center cross", "Aspect", "Outside the aspect"], f"the monitor's Guides menu ({names})")
        c.expect(json.loads(source().guides_json or "{}") in ({}, TI.NO_GUIDES), "the source monitor's are its own")
        run("monitor.toggle_guides")
    finally:
        for s in shells:
            s.quit()
        for role in ("source", "record"):
            e.set_monitor_guides(role)
        e.set_preference(TI.GUIDES, remove=True)
        for k, v in saved.items():
            e.set_preference(k, v)
        e.close_project()
        shutil.rmtree(library, ignore_errors=True)
    print(f"M8 titles shell check: {'PASS' if not c.failures else 'FAIL'}")
    sys.exit(1 if c.failures else 0)


if __name__ == "__main__":
    main()
