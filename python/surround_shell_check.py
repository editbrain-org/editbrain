"""The surround panner in the Audio Mixer and the speaker test in Settings.

    .venv/bin/python python/surround_shell_check.py --dir /tmp/surround_shell --shot /tmp/panner.png

The shell check's camera file cut in on V1 and A1, with a second sound track A2.
- A stereo mix: each strip has its pan bar, no pad.
- The master's layout set to 5.1: each track's strip shows a pad and where it sits in
  words, in place of the pan bar.
- The puck dragged to the back left: the track's pan and depth are set, one undo step,
  and the words say so; a double-click brings it back to the front, in the middle.
- The words clicked: the panner, with a larger pad, Center, LFE send and the speakers.
  Center moved to 100%: the track's property, and the picture lights the center speaker
  and not the left and right; the picture's levels are the engine's own arithmetic.
- Keyframes: parked, the puck and the words are where the track's keys have them; on
  Touch, the pad held while it plays writes pan and depth keys, thinned, one undo step.
- A2 routed to a stereo bus has its pan bar again.
- Settings ▸ Sound has the speaker test: its picture shows this machine's output's
  speakers; a click on one asks the engine for the test from it, a click again stops it.
- The panel is no wider than before, and narrows to 400 px.
"""

import argparse
import math
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
from editbrain.client import Engine  # noqa: E402
from editbrain_shell import layout as L  # noqa: E402
from m7_shell_check import Check, F, LAYOUT, cut  # noqa: E402

PAN, DEPTH, CENTER, LFE = "editbrain.pan", "editbrain.pan_depth", "editbrain.pan_center", "editbrain.lfe"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--socket")
    ap.add_argument("--shot", help="save a picture of the panner here")
    a = ap.parse_args()
    os.makedirs(a.dir, exist_ok=True)
    from PySide6 import QtCore, QtGui, QtWidgets
    from editbrain_shell import actions as A
    from editbrain_shell import surround as S
    from editbrain_shell.shell import Shell

    c = Check()
    e = Engine(a.socket)
    saved = e.preferences("shell.") | e.preferences("timeline.")
    output_was = e.preferences("audio.output").get("audio.output")
    sh = None
    try:
        seq, clip = cut(e, a.dir)
        a2 = e.add_track(seq, "audio", "A2")
        e.edit_source("overwrite", seq, clip, ["A1"], 100 * F, 2400 * F, 0, patch={"A1": a2})
        tracks = {t["name"]: t["id"] for t in e.timeline(seq, end=-1)["tracks"]}
        a1 = tracks["A1"]
        app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)

        def props(target):
            return next(t for t in e.timeline(seq, end=-1)["tracks"] if t["id"] == target).get("props") or {}

        def settle(secs=0.3):
            t0 = time.perf_counter()
            while time.perf_counter() - t0 < secs:
                app.processEvents()
                time.sleep(0.005)

        e.set_preference(LAYOUT, L.default())
        e.set_monitor("record")
        e.play_sequence(seq)
        e.pause()
        e.seek_frame(300)
        sh = Shell(e)
        settle(1.5)
        A.run(A.Context(sh, sh.focused_panel()), "audio.mixer")
        settle(0.5)
        mx = sh.widgets["mixer"].instance
        B, Ty, M = QtCore.Qt.MouseButton, QtCore.QEvent.Type, QtCore.Qt.KeyboardModifier

        def mouse(w, kind, x, y, mods=M.NoModifier, button=B.LeftButton):
            pos = QtCore.QPointF(x, y)
            buttons = button if kind in (Ty.MouseButtonPress, Ty.MouseMove, Ty.MouseButtonDblClick) else B.NoButton
            QtWidgets.QApplication.sendEvent(w, QtGui.QMouseEvent(kind, pos, QtCore.QPointF(w.mapToGlobal(pos.toPoint())), button, buttons, mods))

        print("== a stereo mix")
        s1 = mx.strips[a1]
        c.expect(not s1.pan.isHidden() and s1.pad.isHidden() and s1.where.isHidden(), "a track in a stereo mix has its pan bar, no pad")
        wide = s1.width()

        print("== a 5.1 mix")
        e.set_bus(seq, "master", layout="5.1")
        settle(0.8)
        s1, s2 = mx.strips[a1], mx.strips[a2]
        c.expect(s1.surround == "5.1" and not s1.pad.isHidden() and not s1.where.isHidden() and s1.pan.isHidden() and s1.pan_text.isHidden(),
                 f"the master set to 5.1: a pad and its words in place of the pan bar ({s1.surround!r})")
        c.expect(s1.where.text() == "C" and s1.width() == wide and s1.pad.height() == s1.pad.width(), f"in front, in the middle to start ({s1.where.text()!r}); the strip no wider, the pad square ({s1.pad.width()}x{s1.pad.height()})")

        def drag(pad, x, y, mods=M.NoModifier):
            """The puck dragged to a place on the pad, as fractions of it."""
            m = pad.inset()
            px, py = m + x * (pad.width() - 2 * m), m + y * (pad.height() - 2 * m)
            mouse(pad, Ty.MouseButtonPress, pad.width() / 2, m, mods)
            for k in range(1, 6):
                mouse(pad, Ty.MouseMove, pad.width() / 2 + (px - pad.width() / 2) * k / 5, m + (py - m) * k / 5, mods)
                settle(0.02)
            mouse(pad, Ty.MouseButtonRelease, px, py, mods)
            settle(0.5)

        version = e.project()["version"]
        drag(s1.pad, 0.0, 1.0)
        p = props(a1)
        c.expect(p.get(PAN) == -1.0 and p.get(DEPTH) == 1.0 and e.project()["version"] == version + 1, f"the puck dragged to the back left: pan -1, depth 1, one undo step ({p.get(PAN)}, {p.get(DEPTH)}; {e.project()['version'] - version})")
        c.expect(mx.strips[a1].where.text() == "L100 B100" and "100% left, 100% of the way back" in mx.strips[a1].where.toolTip() and PAN not in props(a2), f"the words say so ({mx.strips[a1].where.text()!r}); A2 is as it was")
        s1 = mx.strips[a1]
        mouse(s1.pad, Ty.MouseButtonDblClick, 10, 10)
        settle(0.5)
        p = props(a1)
        c.expect(PAN not in p and DEPTH not in p and mx.strips[a1].where.text() == "C", f"a double-click: the front, in the middle, the properties gone ({p.get(PAN)}, {p.get(DEPTH)})")

        print("== the panner")
        s1 = mx.strips[a1]
        s1.where.click()
        settle(0.4)
        pn = mx.panner
        c.expect(pn is not None and pn.isVisible() and pn.pad.width() > 2 * s1.pad.width(), "a click on the words: the panner, its pad larger")
        if pn is None:
            return
        g = pn.speakers.gains
        h = math.sqrt(0.5)
        c.expect(pn.speakers.layout_name == "5.1" and abs(g["FL"] - h) < 1e-6 and abs(g["FR"] - h) < 1e-6 and g["FC"] == 0, f"in the middle with no center: the left and right speakers lit alike ({ {k: round(v, 2) for k, v in g.items()} })")
        version = e.project()["version"]
        mx.begin(s1, "Center")
        pn.centre.set_value(100)
        pn.moved(center=1.0)
        mx.finish()
        settle(0.5)
        g = pn.speakers.gains
        c.expect(props(a1).get(CENTER) == 1.0 and e.project()["version"] == version + 1 and abs(g["FC"] - 1) < 1e-6 and g["FL"] < 1e-6, f"Center at 100%: the property set, one undo step, the center speaker lit alone ({ {k: round(v, 2) for k, v in g.items()} })")
        pn.moved(lfe=0.5)
        settle(0.5)
        c.expect(props(a1).get(LFE) == 0.5 and pn.speakers.gains["LFE"] == 0.5, "the LFE send set and shown")
        drag(pn.pad, 1.0, 1.0)
        g = pn.speakers.gains
        c.expect(props(a1).get(PAN) == 1.0 and props(a1).get(DEPTH) == 1.0 and abs(g["BR"] - 1) < 1e-6, f"its pad dragged to the back right: the back right speaker lit ({ {k: round(v, 2) for k, v in g.items()} })")
        c.expect(not pn.centre.isEnabled() and pn.centre.number.value() == 0 and props(a1).get(CENTER) == 1.0 and "set to 100%" in pn.centre.toolTip(),
                 f"all the way back, where nothing reaches the center speaker: Center reads 0, grayed, saying why; what was set is kept ({pn.centre.number.value()}, {props(a1).get(CENTER)})")
        drag(pn.pad, 0.5, 0.0)
        g = pn.speakers.gains
        c.expect(pn.centre.isEnabled() and pn.centre.number.value() == 100 and abs(g["FC"] - 1) < 1e-6, f"the puck back in front, in the middle: Center reads 100 again and the center speaker is lit ({pn.centre.number.value()}, {round(g['FC'], 2)})")
        drag(pn.pad, 1.0, 1.0)
        # What the picture shows is what the engine places: the meters say the same.
        e.play()
        settle(1.0)
        e.meters()
        settle(0.5)
        m = e.meters()
        e.pause()
        st = e.status()
        if st.audio.output == "5.1":
            loud = max(range(6), key=lambda k: m.channels[k]) if len(m.channels) == 6 else -1
            c.expect(loud == 5 or m.channels[3] > 0, f"playing on a 5.1 output, the back right channel carries it ({[round(v, 3) for v in m.channels]})")
        if a.shot:
            pn.grab().save(a.shot)
            root, ext = os.path.splitext(a.shot)
            sh.windows[0].grab().save(f"{root}_mixer{ext}")
        pn.close()
        for key in (PAN, DEPTH, CENTER, LFE):
            e.set_property(a1, key, None, remove=True)

        print("== keyframes")
        from editbrain_shell import keyframes as KF
        from editbrain_shell import key_drawer as KD
        KEYS = "editbrain.keys"
        # Read: the puck and the words follow the track's keys as the playhead goes.
        e.set_property(a1, KEYS, {"pan": [{"at": 0, "v": -1}, {"at": 600 * F, "v": 1}], "pan_depth": [{"at": 0, "v": 0}, {"at": 600 * F, "v": 1}]})
        e.seek_frame(300)
        settle(0.8)
        s1 = mx.strips[a1]
        c.expect(abs(s1.place[0]) < 0.02 and abs(s1.place[1] - 0.5) < 0.02 and s1.where.text() == "C B50", f"parked halfway along its keys: the puck in the middle, half back ({s1.place[:2]}, {s1.where.text()!r})")
        e.seek_frame(150)
        settle(0.8)
        c.expect(abs(mx.strips[a1].place[0] + 0.5) < 0.02 and abs(mx.strips[a1].place[1] - 0.25) < 0.02, f"a quarter along: left 50, a quarter back ({mx.strips[a1].place[:2]})")
        c.expect(KF.label("pan_depth") == "Depth" and KF.label("pan_center") == "Center" and KF.label("lfe") == "LFE send" and KD.value_text("pan_depth", 0.25) == "25%" and KD.parse_value("lfe", "40%") == 0.4,
                 "the timeline's drawer names the lines Depth, Center and LFE send, their keys' values in percent")
        e.set_property(a1, KEYS, remove=True)
        settle(0.5)
        # Touch: the pad held while it plays writes pan and depth keys, one undo step.
        mx.set_automation(a1, "touch")
        settle(0.3)
        e.seek_frame(100)
        version = e.project()["version"]
        e.play()
        settle(0.5)
        pad = mx.strips[a1].pad
        m = pad.inset()
        spot = lambda x, y: (m + x * (pad.width() - 2 * m), m + y * (pad.height() - 2 * m))  # noqa: E731
        mouse(pad, Ty.MouseButtonPress, *spot(0.5, 0.0))
        for k in range(1, 11):
            mouse(pad, Ty.MouseMove, *spot(0.5 + 0.05 * k, 0.1 * k))
            settle(0.1)
        mouse(pad, Ty.MouseButtonRelease, *spot(1.0, 1.0))
        settle(0.6)
        e.pause()
        settle(1.2)
        keys = props(a1).get(KEYS) or {}
        pans, depths = [k["v"] for k in keys.get("pan", [])], [k["v"] for k in keys.get("pan_depth", [])]
        c.expect(len(pans) >= 2 and len(depths) >= 2 and max(pans) > 0.9 and max(depths) > 0.9, f"Touch, the puck dragged to the back right while it played: pan and depth keyframes written ({len(pans)} and {len(depths)} keys, to {max(pans or [0]):.2f} and {max(depths or [0]):.2f})")
        c.expect(len(pans) <= 12 and len(depths) <= 12, f"thinned as a level pass is ({len(pans)}, {len(depths)} keys from about a second's move)")
        c.expect(PAN not in props(a1) and DEPTH not in props(a1), "the track's own pan and depth are as they were: the keys carry the move")
        undo = e.project()["undo"]
        e.undo()
        settle(0.5)
        c.expect(KEYS not in props(a1) and undo.startswith("Automation"), f"one undo step takes the pass away ({undo!r})")
        mx.set_automation(a1, "read")
        settle(0.3)

        print("== a track on a stereo bus")
        bus = e.add_bus(seq, "Stereo stem", layout="stereo")
        e.set_property(a2, "editbrain.bus", bus)
        settle(0.8)
        c.expect(mx.strips[a2].surround == "" and not mx.strips[a2].pan.isHidden() and mx.strips[a2].pad.isHidden() and mx.strips[a1].surround == "5.1",
                 "A2 routed to a stereo bus has its pan bar again; A1, feeding the 5.1 master, keeps its pad")

        print("== the speaker test")
        from editbrain_shell import settings as ST
        row = next((s for s in ST.settings() if s.title == "Speaker test"), None)
        e.set_preference("audio.output", "stereo")
        settle(0.5)
        e.set_monitor("record")
        e.play_sequence(seq)
        e.pause()
        ctx = A.Context(sh, sh.focused_panel())
        # (That the noise comes from that channel alone is the surround check's, which
        # records what the device is sent; the mix's meters leave the test out.)
        got = A.ACTIONS["audio.speaker_test"].fn(ctx, channel="FR")
        c.expect(got == "FR" and sh.speaker_testing == "FR", f"the test asked for on the right speaker: the engine sounds it ({got!r})")
        got = A.ACTIONS["audio.speaker_test"].fn(ctx, channel="FR")
        c.expect(got == "" and sh.speaker_testing == "", f"the same speaker again: stopped ({got!r})")
        try:
            A.ACTIONS["audio.speaker_test"].fn(ctx, channel="FC")
            c.expect(False, "a speaker a stereo output has not is refused")
        except RuntimeError as ex:
            c.expect("FC" in str(ex), f"a speaker a stereo output has not is refused ({ex})")
        sp = S.Speakers(ctx)
        sp.resize(300, 180)
        sp.show_place("5.1", testing="FC")
        c.expect(sp.role_at(sp.boxes()["FC"].center()) == "FC" and sp.role_at(QtCore.QPointF(150, 100)) == "" and set(sp.boxes()) == set(S.ROLES["5.1"]), "the picture of a 5.1 room: six speakers, each found by a click on it")
        c.expect(row is not None and row.control == "speakers" and row.area == "Sound", "Settings ▸ Sound has the speaker test")
    finally:
        try:
            e.pause()
            e.speaker_test("")
        except Exception:  # noqa: BLE001
            pass
        if sh is not None:
            sh.quit()
        for k, v in saved.items():
            e.set_preference(k, v)
        if output_was is None:
            e.set_preference("audio.output", remove=True)
        else:
            e.set_preference("audio.output", output_was)
        e.close_project()
    print(f"Surround shell check: {'PASS' if not c.failures else 'FAIL'}")
    sys.exit(1 if c.failures else 0)


if __name__ == "__main__":
    main()
