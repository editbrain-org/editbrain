"""The Audio Mixer and the timeline's level lines, in the shell.

    .venv/bin/python python/audio_mixer_shell_check.py --dir /tmp/mixer

The shell check's camera file cut in on V1 and A1 (one piece each), split at frame 1000
so A1 has two items, with a second sound track A2 holding a copy of the first.
- Ctrl+Shift+A opens the Audio Mixer beside the bins: a strip for A1 and A2, Tracks
  chosen.
- Playing: A1's meter moves, and the mix's; the loudness reads.
- Tracks: A1's fader dragged up as far as 6 dB of its scale (the handle follows the
  mouse; a click on a number of the scale goes there) is +6 dB on the track (editbrain.gain 2.0, as one
  undo step), and the engine mixes it as the drag goes, before letting go; A2, selected
  too, moves with it by the same dB; Shift drags a tenth as far; a double-click is 0 dB
  again (the property gone); Alt drags A1 alone; a pan dragged right.
- Clips: A1's fader sets the item under the record playhead, not the track.
- The timeline: a tall A1 draws each item's level line; dragging it down 12 px is -6 dB
  on that item alone, its waveform drawn at the level while dragged and the engine's at
  -6 dB once let go; with both A1 items chosen, they move together by the same dB;
  double-click puts them back, one undo step. A mouse move over the line is quick.
- A piece placed with its pair (a stereo tone's A1 and A2 on A3 and A4): dragging
  A3's level line takes A4's down by the same dB; with Alt, A3's alone.
- Stereo pairs: the pieces say FL and FR, hard left and right; the bin's Channels column
  says Stereo; A3's pan mark dragged 25 px right is L50 with A4 moved as far as it goes
  (one undo step), with Alt A3's alone; a double-click takes its own pan away; Channels >
  Mono and > Stereo pair set the pieces' roles; in Clips the pair's strips say L and R,
  are joined, and show where they play.
"""

import argparse
import math
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
from check_media import fresh_library  # noqa: E402
from editbrain.client import Engine, test_media  # noqa: E402
from editbrain_shell import layout as L  # noqa: E402
from m7_shell_check import Check, F, LAYOUT, cut  # noqa: E402

GAIN, PAN = "editbrain.gain", "editbrain.pan"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--socket")
    ap.add_argument("--shot", help="save a picture of the window here")
    a = ap.parse_args()
    os.makedirs(a.dir, exist_ok=True)
    from PySide6 import QtCore, QtGui, QtWidgets
    from editbrain_shell import actions as A
    from editbrain_shell.__main__ import dark
    from editbrain_shell.shell import Shell

    c = Check()
    e = Engine(a.socket)
    saved = e.preferences("shell.") | e.preferences("timeline.")
    sh = None
    try:
        seq, clip = cut(e, a.dir)
        a2 = e.add_track(seq, "audio", "A2")
        e.edit_source("overwrite", seq, clip, ["A1"], 100 * F, 2400 * F, 0, patch={"A1": a2})
        tracks = {t["name"]: t["id"] for t in e.timeline(seq, end=-1)["tracks"]}
        a1 = tracks["A1"]
        e.add_edit([a1], 1000 * F)

        def props(target):
            for t in e.timeline(seq)["tracks"]:
                if t["id"] == target:
                    return t.get("props") or {}
                for it in t["items"]:
                    if it["id"] == target:
                        return it.get("props") or {}
            return {}

        def items(track):
            return next(t for t in e.timeline(seq)["tracks"] if t["id"] == track)["items"]

        app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
        dark(app)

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

        print("== the mixer")
        A.run(A.Context(sh, sh.focused_panel()), "audio.mixer")
        settle(0.5)
        mx = sh.widgets["mixer"].instance
        c.expect(mx is not None and sorted(mx.strips) == sorted([a1, a2]), f"Ctrl+Shift+A opens the Audio Mixer, a strip for A1 and A2 ({sorted(mx.strips) if mx else None})")
        c.expect("ctrl+shift+a" in [k for k, v in sh.keymap["anywhere"].items() if v == "audio.mixer"], "on Ctrl+Shift+A")
        c.expect(mx.mode() == "track" and mx.modes["track"].isChecked(), "Tracks chosen")
        s1 = mx.strips[a1]

        e.play()
        settle(1.2)
        c.expect(s1.meter.level[0] > -40 and mx.master.level[0] > -40, f"playing, A1's meter moves ({s1.meter.level[0]:.1f} dB) and the mix's ({mx.master.level[0]:.1f})")
        c.expect("-inf" not in mx.loud.text().split("\n")[0], f"the loudness reads ({mx.loud.text().splitlines()[0].strip()})")
        if a.shot:
            settle(0.5)
            sh.windows[0].grab().save(a.shot) if hasattr(sh, "windows") else sh.grab().save(a.shot)

        B, Ty, M = QtCore.Qt.MouseButton, QtCore.QEvent.Type, QtCore.Qt.KeyboardModifier

        def mouse(w, kind, x, y, mods=M.NoModifier, button=B.LeftButton):
            pos = QtCore.QPointF(x, y)
            buttons = button if kind in (Ty.MouseButtonPress, Ty.MouseMove, Ty.MouseButtonDblClick) else B.NoButton
            QtWidgets.QApplication.sendEvent(w, QtGui.QMouseEvent(kind, pos, QtCore.QPointF(w.mapToGlobal(pos.toPoint())), button, buttons, mods))

        def lane_gains(track):
            return [(l.left, l.right) for l in e.status().mix if l.track == track]

        print("== a track's color on its strip")
        plain = sh.theme.color("clip_audio").name()
        c.expect(s1.colour_bar.colour is not None and s1.colour_bar.colour.name() == plain, f"a track with no color of its own: its clips' color on its strip ({plain})")
        e.set_property(a1, "editbrain.color", "#a03030")
        settle(0.6)
        c.expect(mx.strips[a1].colour_bar.colour is not None and mx.strips[a1].colour_bar.colour.name() == "#a03030", "colored in the timeline: the same color under its name in the mixer")
        e.set_property(a1, "editbrain.color", None, remove=True)
        settle(0.6)
        c.expect(mx.strips[a1].colour_bar.colour.name() == plain, "its color taken off: its clips' color again")
        print("== tracks")
        f = s1.fader
        y0 = f.y_of(0.0)
        px6 = 6.0 / f.db_per_pixel()  # the handle follows the mouse: this far on this fader's scale is 6 dB
        version = e.project()["version"]
        mouse(f, Ty.MouseButtonPress, 28, y0)
        for k in range(1, 7):
            mouse(f, Ty.MouseMove, 28, y0 - px6 * k / 6)
            settle(0.03)
        settle(0.2)
        live = lane_gains(a1)
        c.expect(live and abs(live[0][0] - 2.0 / math.sqrt(2)) < 0.01, f"the engine mixes +6 dB as the drag goes ({live})")
        mouse(f, Ty.MouseButtonRelease, 28, y0 - px6)
        settle(0.3)
        c.expect(abs(props(a1).get(GAIN, 1) - 1.995262) < 1e-4, f"dragged up to the scale's +6: +6 dB on the track ({props(a1).get(GAIN)})")
        c.expect(e.project()["version"] == version + 1, "one undo step")
        c.expect(abs(props(a2).get(GAIN, 1) - 1.995262) < 1e-4, f"A2, selected too, moved with it by the same dB ({props(a2).get(GAIN)})")
        c.expect(abs(s1.number.value() - 6.0) < 0.05, f"the level typed in shows it ({s1.number.value()})")
        mouse(f, Ty.MouseButtonPress, 28, f.y_of(6.0))
        mouse(f, Ty.MouseMove, 28, f.y_of(6.0) + px6 / 6 * 10, M.ShiftModifier)
        mouse(f, Ty.MouseButtonRelease, 28, f.y_of(6.0) + px6 / 6 * 10, M.ShiftModifier)
        settle(0.3)
        c.expect(abs(20 * math.log10(props(a1).get(GAIN, 1)) - 5.0) < 0.05, f"Shift: ten times as far for a dB ({20 * math.log10(props(a1).get(GAIN, 1)):.2f} dB)")
        c.expect(abs(f.db_per_pixel() * (f.height() - 12) - 84.0) < 1e-6,
                 f"the handle stays under the mouse: the whole scale is the fader's height ({f.db_per_pixel():.3f} dB a pixel at {f.height()} px)")
        mouse(f, Ty.MouseButtonPress, 8, f.y_of(-12))
        mouse(f, Ty.MouseButtonRelease, 8, f.y_of(-12))
        settle(0.3)
        at12 = 20 * math.log10(props(a1).get(GAIN, 1))
        e.undo()
        settle(0.3)
        back = [round(20 * math.log10(props(t).get(GAIN, 1)), 1) for t in (a1, a2)]
        e.redo()
        settle(0.3)
        c.expect(abs(at12 + 12.0) < 0.01 and back == [5.0, 5.0],
                 f"a click on the scale's -12 puts the level there, one undo step for the selected tracks ({at12:.2f} dB; undone: {back})")
        mouse(f, Ty.MouseButtonPress, 28, f.y_of(5.0))
        mouse(f, Ty.MouseButtonRelease, 28, f.y_of(5.0))
        mouse(f, Ty.MouseButtonDblClick, 28, f.y_of(5.0))
        mouse(f, Ty.MouseButtonRelease, 28, f.y_of(5.0))
        settle(0.3)
        c.expect(GAIN not in props(a1) and GAIN not in props(a2), f"a double-click is 0 dB, the property gone, A2's with it ({props(a1)}, {props(a2)})")
        mouse(f, Ty.MouseButtonPress, 28, y0, M.AltModifier)
        for k in range(1, 7):
            mouse(f, Ty.MouseMove, 28, y0 - px6 * k / 6, M.AltModifier)
            settle(0.02)
        mouse(f, Ty.MouseButtonRelease, 28, y0 - px6, M.AltModifier)
        settle(0.3)
        c.expect(abs(props(a1).get(GAIN, 1) - 1.995262) < 1e-4 and GAIN not in props(a2), f"Alt: A1 alone (+6 dB; A2 {props(a2).get(GAIN)})")
        e.set_property(a1, GAIN, remove=True)
        pan = s1.pan
        x0 = pan.width() / 2
        mouse(pan, Ty.MouseButtonPress, x0, 7)
        for k in range(1, 6):
            mouse(pan, Ty.MouseMove, x0 + 10 * k, 7)
            settle(0.02)
        mouse(pan, Ty.MouseButtonRelease, x0 + 50, 7)
        settle(0.3)
        c.expect(abs(props(a1).get(PAN, 0) - 0.5) < 1e-6 and s1.pan_text.text() == "R50", f"the pan dragged right: R50 ({props(a1).get(PAN)})")
        e.set_property(a1, PAN, remove=True)

        print("== clips")
        e.pause()
        e.seek_frame(300)
        settle(0.3)
        A.run(A.Context(sh, sh.focused_panel()), "audio.mixer_clips")
        settle(0.4)
        first = items(a1)[0]["id"]
        c.expect(s1.target == first, f"Clips: A1's strip sets the item at the playhead ({s1.target}, {first})")
        px6 = 6.0 / f.db_per_pixel()  # the fader may be another height in Clips
        mouse(f, Ty.MouseButtonPress, 28, f.y_of(0.0))
        mouse(f, Ty.MouseMove, 28, f.y_of(0.0) + px6)
        mouse(f, Ty.MouseButtonRelease, 28, f.y_of(0.0) + px6)
        settle(0.3)
        c.expect(abs(props(first).get(GAIN, 1) - 0.501187) < 1e-4 and GAIN not in props(a1), f"its fader down as far as 6 dB of its scale: -6 dB on the item, not the track ({props(first).get(GAIN)})")
        e.set_property(first, GAIN, remove=True)
        A.run(A.Context(sh, sh.focused_panel()), "audio.mixer_tracks")
        settle(0.3)

        print("== the timeline's level lines")
        tl = sh.widgets["timeline"].instance
        cv = tl.canvas
        tl.set_height(a1, 80, keep=False)
        tl.zoom_fit()
        settle(0.4)
        top, lh = next((top, lh) for tr, top, lh in cv.lanes() if tr["id"] == a1)
        x = cv.x_of(500 * F)
        y = cv.level_y(0.0, top, lh)
        hit = cv.level_at(QtCore.QPointF(x, y))
        c.expect(hit is not None and hit[1]["id"] == first, "a tall A1 draws each item's level line, and a press on it takes hold")
        t0 = time.perf_counter()
        for k in range(20):
            mouse(cv, Ty.MouseMove, x + k, y, button=B.NoButton)
        hover = (time.perf_counter() - t0) / 20 * 1000
        c.expect(cv.cursor().shape() == QtCore.Qt.CursorShape.SizeVerCursor and hover < 5, f"over it, the cursor is up and down ({hover:.2f} ms a move)")
        version = e.project()["version"]
        first_item = items(a1)[0]
        wave_at = lambda: max(e.waveform(first_item["start"], first_item["start"] + first_item["dur"], 200, track=a1).max)  # noqa: E731
        before = wave_at()
        mouse(cv, Ty.MouseButtonPress, x, y)
        for k in range(1, 7):
            mouse(cv, Ty.MouseMove, x, y + 2 * k)
            settle(0.02)
        mid = tl.level_scale(first_item)
        c.expect(abs(mid - 0.501187) < 1e-3, f"while dragged, its waveform is drawn at the level as it goes ({mid:.4f} as high)")
        mouse(cv, Ty.MouseButtonRelease, x, y + 12)
        settle(0.4)
        after = wave_at()
        c.expect(before > 0.01 and abs(after / before - 0.501187) < 0.01 and tl.level_scale(first_item) == 1.0,
                 f"let go, the engine's waveform for it is at -6 dB ({after:.4f} from {before:.4f})")
        second = items(a1)[1]["id"]
        c.expect(abs(props(first).get(GAIN, 1) - 0.501187) < 1e-4 and GAIN not in props(second), f"dragged down 12 px: -6 dB on that item alone ({props(first).get(GAIN)}, {props(second).get(GAIN)})")
        c.expect(e.project()["version"] == version + 1, "one undo step")
        tl.select([i for i in items(a1)])
        settle(0.2)
        y = cv.level_y(-6.0, top, lh)
        mouse(cv, Ty.MouseButtonPress, x, y)
        for k in range(1, 7):
            mouse(cv, Ty.MouseMove, x, y - k)
            settle(0.02)
        mouse(cv, Ty.MouseButtonRelease, x, y - 6)
        settle(0.4)
        db = [round(20 * math.log10(props(i).get(GAIN, 1)), 2) for i in (first, second)]
        c.expect(db == [-3.0, 3.0], f"both A1 items chosen: up 6 px moves them together, by 3 dB ({db})")
        y = cv.level_y(-3.0, top, lh)
        mouse(cv, Ty.MouseButtonPress, x, y)
        mouse(cv, Ty.MouseButtonRelease, x, y)
        mouse(cv, Ty.MouseButtonDblClick, x, y)
        mouse(cv, Ty.MouseButtonRelease, x, y)
        settle(0.4)
        c.expect(GAIN not in props(first) and GAIN not in props(second), "a double-click puts both back at 0 dB")
        e.undo()
        db = [round(20 * math.log10(props(i).get(GAIN, 1)), 2) for i in (first, second)]
        c.expect(db == [-3.0, 3.0], f"one undo step brings both back ({db})")

        print("== linked sound pieces")
        tone = os.path.join(a.dir, "stereo_tone.wav")
        if not os.path.isfile(tone):
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "aevalsrc=0.1*sin(2*PI*440*t)|0.1*sin(2*PI*660*t):s=48000:d=30",
                            "-c:a", "pcm_s24le", tone], check=True)
        lib = fresh_library(test_media("mixerpair"))
        job = e.ingest(lib, [tone])[0]
        t0 = time.time()
        while time.time() - t0 < 120:
            j = next((j for j in e.status().ingest if j.library == job["library"] and j.job == job["job"]), None)
            if j and j.state in ("done", "rejected", "failed"):
                break
            time.sleep(0.2)
        pair = e.add_clip("pair", j.key)
        names = e.clips([pair])[0].get("tracks", [])
        clip = pair
        if "A2" in names:
            a3, a4 = e.add_track(seq, "audio", "A3"), e.add_track(seq, "audio", "A4")
            e.edit_source("overwrite", seq, clip, ["A1", "A2"], 100 * F, 400 * F, 2600 * F, patch={"A1": a3, "A2": a4})
            tl.load()
            tl.set_height(a3, 80, keep=False)
            tl.zoom_fit()
            settle(0.4)
            p3, p4 = items(a3)[0]["id"], items(a4)[0]["id"]
            top, lh = next((top, lh) for tr, top, lh in cv.lanes() if tr["id"] == a3)
            x, y = cv.x_of(2800 * F), cv.level_y(0.0, top, lh)

            def drag_level(mods):
                mouse(cv, Ty.MouseButtonPress, x, y, mods)
                for k in range(1, 7):
                    mouse(cv, Ty.MouseMove, x, y + 2 * k, mods)
                    settle(0.02)
                mouse(cv, Ty.MouseButtonRelease, x, y + 12, mods)
                settle(0.4)
                return [round(20 * math.log10(props(i).get(GAIN, 1)), 2) for i in (p3, p4)]
            tl.select([])
            db = drag_level(M.NoModifier)
            c.expect(db == [-6.0, -6.0], f"a stereo pair's A3 level line dragged down 12 px: A4's piece, placed with it, goes down by the same dB ({db})")
            e.undo()
            settle(0.3)
            db = drag_level(M.AltModifier)
            c.expect(db == [-6.0, 0.0], f"with Alt, A3's alone ({db})")
            e.undo()
            settle(0.3)

            print("== stereo pairs and pan marks")
            row3, row4 = items(a3)[0], items(a4)[0]
            c.expect((row3.get("role"), row4.get("role"), tl.pan_of(row3), tl.pan_of(row4)) == ("FL", "FR", -1.0, 1.0),
                     f"the pair's pieces say L and R, hard left and right ({row3.get('role')} {tl.pan_of(row3)}, {row4.get('role')} {tl.pan_of(row4)})")
            from editbrain_shell import channels as CH
            BI = next(m for m in list(sys.modules.values()) if hasattr(m, "BUILT_IN") and hasattr(m, "FrameView"))  # as the shell loaded it
            col = next(k for k in BI.BUILT_IN if k.key == "channels")
            c.expect(col.show({"info": e.clips([pair])[0]}) == "Stereo", "the bin's Channels column says Stereo")
            pr = cv.pan_rect(cv.x_of(row3["start"]), min(cv.x_of(row3["start"] + row3["dur"]), cv.width() + 2), top, lh)
            c.expect(pr is not None and cv.pan_at(pr.center()) is not None, "a tall sound piece shows its pan mark, and a press on it takes hold")
            mark = QtCore.QPointF(pr.left() + 1, pr.center().y())  # hard left

            def drag_pan(dx, mods=M.NoModifier):
                mouse(cv, Ty.MouseButtonPress, mark.x(), mark.y(), mods)
                for k in range(1, 6):
                    mouse(cv, Ty.MouseMove, mark.x() + dx * k / 5, mark.y(), mods)
                    settle(0.02)
                mouse(cv, Ty.MouseButtonRelease, mark.x() + dx, mark.y(), mods)
                settle(0.4)
                return [props(i).get(PAN) for i in (p3, p4)]
            version = e.project()["version"]
            got = drag_pan(25)
            c.expect(got == [-0.5, 1.0] and e.project()["version"] == version + 1, f"A3's mark dragged 25 px right: L50, A4 with it as far as it goes, one undo step ({got})")
            e.undo()
            settle(0.3)
            got = drag_pan(25, M.AltModifier)
            c.expect(got == [-0.5, None], f"with Alt, A3's alone ({got})")
            mouse(cv, Ty.MouseButtonPress, mark.x(), mark.y())
            mouse(cv, Ty.MouseButtonRelease, mark.x(), mark.y())
            mouse(cv, Ty.MouseButtonDblClick, mark.x(), mark.y())
            mouse(cv, Ty.MouseButtonRelease, mark.x(), mark.y())
            settle(0.4)
            c.expect(PAN not in props(p3) and tl.pan_of(items(a3)[0]) == -1.0, "a double-click takes its own pan away: hard left again, by its role")
            ctx = A.Context(sh, sh.focused_panel())
            A.run(ctx, {"action": "clip.channels_mono", "args": {"targets": [p3, p4]}})
            settle(0.4)
            row3 = items(a3)[0]
            c.expect(row3.get("role") is None and tl.pan_of(row3) == 0.0 and props(p3).get("editbrain.role") == "mono",
                     f"Channels ▸ Mono on the pair's pieces: no role, in the middle ({row3.get('role')}, {tl.pan_of(row3)})")
            A.run(ctx, {"action": "clip.channels_stereo", "args": {"targets": [p4, p3]}})
            settle(0.4)
            c.expect((items(a3)[0].get("role"), items(a4)[0].get("role")) == ("FL", "FR"), "Channels ▸ Stereo pair: L on A3, R on A4 again")
            c.expect(all(n in A.ACTIONS for _, n, _ in CH.LAYOUTS), "the Channels actions are there")
            e.pause()
            e.seek_frame(2800)
            A.run(ctx, "audio.mixer_clips")
            settle(0.5)
            m3, m4 = mx.strips[a3], mx.strips[a4]
            c.expect(m3.name.text() == "A3 L" and m4.name.text() == "A4 R" and m3.pair_bar.lit and m4.pair_bar.lit,
                     f"Clips: the pair's strips say L and R and are joined ({m3.name.text()}, {m4.name.text()})")
            c.expect((m3.pan.pan, m4.pan.pan) == (-1.0, 1.0), f"their pans show where they play ({m3.pan.pan}, {m4.pan.pan})")
            A.run(ctx, "audio.mixer_tracks")
            settle(0.3)
        else:
            c.expect(False, f"the stereo tone has two sound tracks to pair ({names})")
        if a.shot:
            e.set_property(first, GAIN, 0.5)
            e.set_property(second, PAN, -0.3)
            settle(0.5)
            root, ext = os.path.splitext(a.shot)
            sh.grab().save(f"{root}_timeline{ext}") if not hasattr(sh, "windows") else sh.windows[0].grab().save(f"{root}_timeline{ext}")
    finally:
        try:
            e.pause()
        except Exception:  # noqa: BLE001
            pass
        if sh is not None:
            sh.quit()
        for k, v in saved.items():
            e.set_preference(k, v)
        e.close_project()
    print(f"Audio mixer shell check: {'PASS' if not c.failures else 'FAIL'}")
    sys.exit(1 if c.failures else 0)


if __name__ == "__main__":
    main()
