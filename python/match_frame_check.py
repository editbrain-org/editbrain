"""Match Frame and Reverse Match Frame.

    .venv/bin/python python/match_frame_check.py --dir /tmp/matchframe

The shell check's camera file cut in on V1 and A1 (its frames 100 on, from the start),
and again at 2600 from its frame 450 for 100 frames.
- On Shift+F and Alt+Shift+F, in the Mark menu.
- The record playhead at 300: Match frame loads the clip into the source monitor at its
  frame 400, marked in there (no out), the source monitor active.
- The source at 500: Reverse match frame puts the record playhead at 400, again at 2650,
  again back to 400 (round).
- A subclip of frames 1000 to 1200 in the source at its frame 10: Match frame loads the
  clip at 1010; Reverse match frame from the subclip finds 910 in the sequence.
- Match frame keeps the clip's out (600, after the in), and clears one before the in.
- A multicam (one angle, the clip 30 frames on) cut in at 3000: Match frame at 3010 loads
  the clip at 40; Reverse match frame from there finds 3010.
- The monitor buttons' Match frame by monitor: one drawing, running Match frame with
  the record monitor active, Reverse match frame with the source.
- Refused, said: Match frame on the clip itself; a frame the sequence does not play;
  nothing under the record playhead on the selected tracks.
"""

import argparse
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
from editbrain.client import Engine  # noqa: E402
from editbrain_shell import layout as L  # noqa: E402
from m7_shell_check import Check, F, LAYOUT, cut  # noqa: E402

FLICKS = 705_600_000


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--socket")
    a = ap.parse_args()
    os.makedirs(a.dir, exist_ok=True)
    from PySide6 import QtWidgets
    from editbrain_shell import actions as A
    from editbrain_shell.__main__ import dark
    from editbrain_shell.shell import Shell

    c = Check()
    e = Engine(a.socket)
    saved = e.preferences("shell.") | e.preferences("timeline.")
    sh = None
    try:
        seq, clip = cut(e, a.dir)
        e.edit_source("overwrite", seq, clip, ["V1", "A1"], 450 * F, 100 * F, 2600 * F)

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
        sh = Shell(e)
        settle(1.5)
        said = []
        was_say = sh.say
        sh.say = lambda text: (said.append(text), was_say(text))

        def run(action):
            said.clear()
            t0 = time.perf_counter()
            A.run(A.Context(sh, sh.focused_panel()), action)
            ms = (time.perf_counter() - t0) * 1000
            settle(0.2)
            return ms

        def mon(n):
            return next(m for m in e.status().monitors if m.monitor == n)

        def src_flicks(frame):
            s = mon(2)
            return frame * FLICKS * s.rate_den // s.rate_num

        keys = {v: k for k, v in sh.keymap["anywhere"].items() if v in ("editbrain.match_frame", "editbrain.reverse_match_frame")}
        c.expect(keys == {"editbrain.match_frame": "shift+f", "editbrain.reverse_match_frame": "alt+shift+f"}, f"on Shift+F and Alt+Shift+F ({keys})")
        mark = next(a.menu() for a in sh.windows[0].menuBar().actions() if a.text() == "&Mark")
        texts = [q.text().split("\t")[0] for m in [mark] + mark.findChildren(QtWidgets.QMenu) for q in m.actions()]
        c.expect("Match frame" in texts and "Reverse match frame" in texts, "in the Mark menu")

        print("== match frame")
        e.set_monitor("source")
        e.play_clip(clip)
        e.pause()
        settle(0.3)
        e.set_marks(clip, mark_out=src_flicks(600))
        e.set_monitor("record")
        e.seek_frame(300)
        settle(0.2)
        ms = run("editbrain.match_frame")
        s = mon(2)
        c.expect(s.clip == clip and s.active and s.frame == 400, f"the clip into the source monitor at its frame 400, active ({s.clip == clip}, {s.frame}, {ms:.0f} ms)")
        st = sh.monitor_states["source"]
        c.expect(st.mark_in == src_flicks(400) and st.mark_out == src_flicks(600), f"marked in there, its out kept ({st.mark_in}, {st.mark_out})")
        c.expect(ms < 100, f"quick ({ms:.0f} ms, within 100: the clip opened where it is to show, the sound device not asked again)")

        print("== reverse match frame")
        e.seek_frame(500)
        e.set_monitor("record")
        e.seek_frame(0)
        e.set_monitor("source")
        settle(0.2)
        got = []
        for _ in range(3):
            run("editbrain.reverse_match_frame")
            got.append(mon(1).frame)
        c.expect(got == [400, 2650, 400] and mon(1).active, f"the record playhead to 400, then 2650, then round to 400 ({got})")

        print("== subclips")
        sub = e.add_object("editbrain.clip", {"editbrain.subclip_of": clip, "editbrain.range": [src_flicks(1000), src_flicks(200)], "editbrain.name": "sub"})
        e.set_monitor("source")
        e.play_clip(sub)
        e.pause()
        e.seek_frame(10)
        settle(0.3)
        e.set_monitor("record")
        e.seek_frame(0)
        e.set_monitor("source")
        settle(0.2)
        run("editbrain.reverse_match_frame")
        c.expect(mon(1).frame == 910, f"Reverse match frame from the subclip's frame 10 finds 910 ({mon(1).frame})")
        e.set_monitor("source")
        settle(0.2)
        run("editbrain.match_frame")
        s = mon(2)
        c.expect(s.clip == clip and s.frame == 1010, f"Match frame on the subclip loads its clip at 1010 ({s.clip == clip}, {s.frame})")
        c.expect(e.marks(clip) == (src_flicks(1010), None), f"marked in there, the out before it cleared ({e.marks(clip)})")

        print("== multicam")
        mc = e.add_object("editbrain.multicam", {"editbrain.angles": [{"name": "cam", "clip": clip, "offset": src_flicks(30)}], "editbrain.name": "mc"})
        e.edit_source("overwrite", seq, mc, ["V1"], 0, 50 * F, 3000 * F)
        e.set_monitor("record")
        e.seek_frame(3010)
        settle(0.2)
        run("editbrain.match_frame")
        s = mon(2)
        c.expect(s.clip == clip and s.frame == 40, f"on a multicam's item: the angle's clip at 10 + its offset 30 ({s.clip == clip}, {s.frame})")
        e.set_monitor("record")
        e.seek_frame(2800)
        e.set_monitor("source")
        settle(0.2)
        run("editbrain.reverse_match_frame")
        c.expect(mon(1).frame == 3010, f"and back: the angle's frame 40 found in the multicam's item at 3010 ({mon(1).frame})")
        e.set_monitor("source")
        e.play_clip(clip)
        e.pause()
        settle(0.2)

        print("== the monitor buttons' one")
        from editbrain_shell import buttons as B
        c.expect(B.BY_MONITOR in B.default_monitor_bar()["slots"], "Match frame by monitor is among the monitor buttons")
        e.set_monitor("record")
        e.seek_frame(300)
        settle(0.2)
        shown = B.as_shown(B.BY_MONITOR)
        run(B.BY_MONITOR)
        c.expect(shown == "editbrain.match_frame" and mon(2).active and mon(2).frame == 400,
                 f"record active: tipped as and runs Match frame ({shown}, {mon(2).frame})")
        e.set_monitor("record")
        e.seek_frame(0)
        e.set_monitor("source")
        settle(0.2)
        shown = B.as_shown(B.BY_MONITOR)
        run(B.BY_MONITOR)
        c.expect(shown == "editbrain.reverse_match_frame" and mon(1).active and mon(1).frame == 300,
                 f"source active: tipped as and runs Reverse match frame ({shown}, {mon(1).frame})")
        e.set_monitor("source")
        e.play_clip(clip)
        e.pause()
        settle(0.2)

        print("== find the clip's bin")
        key = next((k for k, v in sh.keymap["anywhere"].items() if v == "editbrain.find_bin"), None)
        texts = [q.text().split("\t")[0] for m in [mark] + mark.findChildren(QtWidgets.QMenu) for q in m.actions()]
        c.expect(key == "ctrl+alt+f" and "Find the clip's bin" in texts, f"on Ctrl+Alt+F and in the Mark menu ({key})")
        others = [e.add_clip(f"filler {n}", e.objects(ids=[clip])[0]["props"]["editbrain.tracks"][0]["media"]) for n in range(3)]
        home = e.add_object("editbrain.bin", {"editbrain.name": "Day 2 rushes", "editbrain.contents": others + [clip]}, label="bin")
        settle(0.5)
        bin_panel = lambda: next((h.instance for h in sh.widgets.values() if h.panel["kind"] == "bin" and getattr(h.instance, "bin", None) == home), None)
        c.expect(bin_panel() is None, "its bin not open")
        e.set_monitor("record")
        e.seek_frame(400)
        settle(0.3)
        run("editbrain.find_bin")
        settle(0.8)
        b = bin_panel()
        chosen = {b.model.rows[ix.row()]["id"] for ix in b.table.selectionModel().selectedRows()} if b is not None else None
        c.expect(b is not None and chosen == {clip} and any("Day 2 rushes" in t for t in said), f"from the record monitor: the bin opened, the clip under the playhead chosen in it ({chosen}, {said[-1:]})")
        b.select([])
        e.set_monitor("source")
        e.play_clip(clip)
        e.pause()
        settle(0.3)
        run("editbrain.find_bin")
        settle(0.5)
        chosen = {b.model.rows[ix.row()]["id"] for ix in b.table.selectionModel().selectedRows()}
        c.expect(chosen == {clip}, f"from the source monitor: the clip loaded there ({chosen})")

        print("== refused")
        run("editbrain.match_frame")
        c.expect(any("not a subclip" in t for t in said), f"on the clip itself, said ({said})")
        e.seek_frame(90)  # the multicam plays the clip's 30 to 80, the cuts 100 on
        settle(0.2)
        run("editbrain.reverse_match_frame")
        c.expect(any("not in the record" in t for t in said), f"a frame the sequence does not play, said ({said})")
        e.set_monitor("record")
        e.seek_frame(2550)
        settle(0.2)
        run("editbrain.match_frame")
        c.expect(any("no clip under the playhead" in t for t in said), f"nothing under the record playhead, said ({said})")
    finally:
        if sh is not None:
            sh.quit()
        for k, v in saved.items():
            e.set_preference(k, v)
        e.close_project()
    print(f"Match frame check: {'PASS' if not c.failures else 'FAIL'}")
    sys.exit(1 if c.failures else 0)


if __name__ == "__main__":
    main()
