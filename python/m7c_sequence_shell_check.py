"""Sequence formats in the shell: New sequence, the first-clip question, Match
sequence to clip, Sequence settings.

    .venv/bin/python python/m7c_sequence_shell_check.py --dir /tmp/m7c

With a 25 fps 1280x720 clip (the format check's test picture) in a bin: the dialog
offers the engine's presets, a preset's size and rates, a size of one's own (odd sizes
refused); New sequence makes the sequence in the bin with V1, A1 and A2, loads it in
the record monitor, as one undo step, remembering the format; Ctrl+Shift+N in a bin
runs it. Overwriting the clip into the empty HD sequence asks once: Keep leaves the
sequence as it is (the cut whole frames of it), Match makes it 1280x720 at 25, Cancel
cuts nothing, Always match answers for the next time and asks no more. Match sequence
to clip is refused with the reason when the rate would change under items, and
matches an empty sequence. Sequence settings renames and refits in one undo step.
"""

import argparse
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

LIBRARIES = test_media("m7f")
FLICKS = 705_600_000
F = FLICKS * 1001 // 24000
CF = FLICKS // 25
CONTENTS = "editbrain.contents"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--socket")
    a = ap.parse_args()
    from PySide6 import QtWidgets
    from editbrain_shell import actions as A
    from editbrain_shell import layout as L
    from editbrain_shell import sequence_format as SF
    from editbrain_shell.__main__ import dark
    from editbrain_shell.shell import Shell

    c = Check()
    e = Engine(a.socket)
    saved = e.preferences("shell.")
    os.makedirs(a.dir, exist_ok=True)
    src = os.path.join(a.dir, "picture25.mp4")
    if not os.path.isfile(src):
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=size=1280x720:rate=25", "-t", "10",
                        "-c:v", "libx264", "-g", "5", "-pix_fmt", "yuv420p", src], check=True)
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
        path = os.path.join(a.dir, "sequence-shell.ebp")
        for ext in ("", "-wal", "-shm"):
            if os.path.exists(path + ext):
                os.remove(path + ext)
        shutil.rmtree(os.path.splitext(path)[0] + " Bins", ignore_errors=True)
        e.open_project(path)
        clip = e.add_clip("picture25", key)
        b = e.add_object("editbrain.bin", {"editbrain.name": "Dailies", CONTENTS: [clip]})
        for k in (A.MATCH_FIRST, A.NEW_SEQUENCE):
            e.set_preference(k, remove=True)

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

        def refused(action, /, **args):
            try:
                run(action, **args)
                return None
            except Exception as ex:  # noqa: BLE001
                return str(ex)

        def sequences():
            return {s["id"]: s for s in e.project()["sequences"]}

        settle(1.0)
        sh.widgets["bins"].instance.open_bin(b)
        settle(0.5)

        print("== the dialog")
        d = SF.FormatDialog(e, "New sequence", "reel")
        names = [d.preset.itemData(i) for i in range(d.preset.count())]
        c.expect(names[:-1] == [p["name"] for p in e.sequence_presets()] and names[-1] == SF.CUSTOM, f"it offers the engine's presets and Custom ({names})")
        c.expect(d.values()[1:] == ((1920, 1080), (24000, 1001), "fit"), f"made fresh, HD 1080 at 23.976, fit ({d.values()})")
        d.rate.setCurrentIndex(d.rates.index((30000, 1001)))
        d.preset.setCurrentIndex(d.preset.findData("Vertical 9:16"))
        c.expect(d.values()[1] == (1080, 1920) and not d.width.isEnabled() and d.values()[2] == (30000, 1001),
                 f"a preset gives its size, and the rate chosen stays when the preset has it ({d.values()})")
        d.preset.setCurrentIndex(d.preset.findData("DCI 4K"))
        c.expect(d.values()[2] == (24, 1), f"else the preset's usual rate ({d.values()[2]})")
        d.preset.setCurrentIndex(d.preset.findData(SF.CUSTOM))
        d.width.setValue(1999)
        c.expect(d.width.isEnabled() and not d.ok.isEnabled() and d.problem.text(), f"Custom: any size, but an odd one is refused ({d.problem.text()!r})")
        d.width.setValue(2000)
        c.expect(d.ok.isEnabled() and d.values()[1] == (2000, 2160), f"and an even one is fine ({d.values()[1]})")
        fixed = SF.FormatDialog(e, "Sequence settings", "reel", (1920, 1080), (25, 1), "fill", rate_fixed=True)
        c.expect(not fixed.rate.isEnabled() and fixed.values()[2:] == ((25, 1), "fill"), "with items, the rate is shown and cannot be changed")

        print("== New sequence")
        orig_exec = SF.FormatDialog.exec

        def answer(dialog):
            dialog.preset.setCurrentIndex(dialog.preset.findData("HD 1080"))
            dialog.name.setText("scene 1")
            return True
        SF.FormatDialog.exec = answer
        try:
            t0 = time.perf_counter()
            seq = run("editbrain.new_sequence")
            ms = (time.perf_counter() - t0) * 1e3
        finally:
            SF.FormatDialog.exec = orig_exec
        settle(0.3)
        s = sequences().get(seq)
        tracks = [t["name"] for t in e.timeline(seq)["tracks"]] if s else []
        rec = e.status().monitors
        rec = next(m for m in rec if m.monitor == 1)
        c.expect(s and e.sequence_format(seq)["size"] == (1920, 1080) and tracks == ["V1", "A1", "A2"],
                 f"it makes the sequence chosen, with V1, A1 and A2 ({tracks}, in {ms:.0f} ms)")
        c.expect(seq in e.object(b)["props"][CONTENTS] and rec.sequence == seq, "in the bin, and loaded in the record monitor")
        c.expect(e.preferences(A.NEW_SEQUENCE).get(A.NEW_SEQUENCE, {}).get("size") == [1920, 1080], "the format is remembered for next time")
        undo = e.project()["undo"]
        e.undo()
        c.expect(seq not in sequences() and seq not in (e.object(b)["props"].get(CONTENTS) or []), f"one undo step takes all of it back ({undo!r})")
        e.redo()
        found = A.keys_for(sh.keymap, "editbrain.new_sequence")
        c.expect(any(k == "ctrl+shift+n" for _, k in found), f"Ctrl+Shift+N in a bin makes one ({found})")

        print("== the first clip of another format")
        e.set_monitor("record")
        e.play_sequence(seq)
        e.set_monitor("source")
        e.play_clip(clip)
        e.set_marks(clip, mark_in=2 * FLICKS, mark_out=4 * FLICKS)
        settle(0.3)
        sh.answers = [None]
        run("editbrain.overwrite")
        c.expect(not sh.answers and all(not t["items"] for t in e.timeline(seq)["tracks"]) and e.sequence_format(seq)["size"] == (1920, 1080),
                 "it asks; put away, nothing is cut or changed")
        sh.answers = ["keep"]
        run("editbrain.overwrite")
        v = e.timeline(seq)["tracks"][0]["items"]
        c.expect(e.sequence_format(seq)["size"] == (1920, 1080) and v and v[0]["dur"] == 48 * F,
                 f"Keep: the sequence stays HD 1080 at 23.976, the 2 s cut 48 of its frames ({v and v[0]['dur'] / F})")
        e.undo()
        sh.answers = ["match"]
        run("editbrain.overwrite")
        f = e.sequence_format(seq)
        v = e.timeline(seq)["tracks"][0]["items"]
        c.expect(f["size"] == (1280, 720) and f["rate"] == (25, 1) and v and v[0]["dur"] == 50 * CF and v[0]["source_in"] == 2 * FLICKS,
                 f"Match: the sequence becomes 1280x720 at 25, and the cut is 50 of its frames from 2 s ({f['size']}, {f['rate']})")
        c.expect(refused("editbrain.match_sequence_to_clip", clip=clip) is None, "matching it again, nothing to change, is fine")
        e.undo()
        e.undo()
        c.expect(e.sequence_format(seq)["size"] == (1920, 1080) and e.sequence_format(seq)["rate"] == (24000, 1001),
                 "the match is its own undo step, before the cut's")
        sh.answers = ["always_match"]
        run("editbrain.overwrite")
        c.expect(e.preferences(A.MATCH_FIRST).get(A.MATCH_FIRST) == "match" and e.sequence_format(seq)["rate"] == (25, 1),
                 "Always match matches and keeps the answer")
        seq2 = run("editbrain.new_sequence", name="scene 2", size=(1920, 1080), rate=(24000, 1001))
        e.set_monitor("source")
        e.play_clip(clip)
        settle(0.3)
        sh.answers = ["SHOULD NOT ASK"]
        run("editbrain.overwrite")
        c.expect(sh.answers == ["SHOULD NOT ASK"] and e.sequence_format(seq2)["size"] == (1280, 720), "and after that it matches without asking")
        sh.answers = []
        run("shell.match_first_ask")
        c.expect(e.preferences(A.MATCH_FIRST).get(A.MATCH_FIRST) == "ask", "the setting goes back to asking from the Sequence menu")

        print("== a new sequence beside another, and a sequence cut into it")
        e.set_monitor("record")
        e.play_sequence(seq2)
        settle(0.3)
        starts = []

        def look(dialog):
            starts.append(dialog.values()[1:3])
            return False
        SF.FormatDialog.exec = look
        try:
            run("editbrain.new_sequence")
        finally:
            SF.FormatDialog.exec = orig_exec
        c.expect(starts == [((1280, 720), (25, 1))], f"New sequence starts at the record monitor's sequence's format, not the one used last ({starts})")
        seq5 = run("editbrain.new_sequence", name="scene 5", size=(1920, 1080), rate=(24000, 1001))
        e.set_monitor("source")
        e.play_sequence(seq2)
        e.pause()
        e.set_marks(seq2, mark_in=0, mark_out=25 * CF)
        e.set_monitor("record")
        settle(0.3)
        sh.answers = [None]
        run("editbrain.overwrite")
        c.expect(not sh.answers and e.sequence_format(seq5)["rate"] == (24000, 1001) and all(not t["items"] for t in e.timeline(seq5)["tracks"]),
                 "a sequence of another rate into an empty one: asked; put away, nothing changes")
        sh.answers = ["match"]
        run("editbrain.overwrite")
        v = next(t for t in e.timeline(seq5)["tracks"] if t["name"] == "V1")["items"]
        c.expect(not sh.answers and e.sequence_format(seq5)["rate"] == (25, 1) and v and v[0]["dur"] == 25 * CF,
                 f"its one button makes the empty sequence that rate and cuts, there and then ({e.sequence_format(seq5)['rate']}, {len(v)} items)")
        seq6 = run("editbrain.new_sequence", name="scene 6", size=(1920, 1080), rate=(24000, 1001))
        settle(0.3)
        v1 = next(t for t in e.timeline(seq6)["tracks"] if t["name"] == "V1")["id"]
        sh.answers = ["match"]
        run("editbrain.source_drop", at=0, kind="overwrite", track=v1)
        v = next(t for t in e.timeline(seq6)["tracks"] if t["name"] == "V1")["items"]
        c.expect(not sh.answers and e.sequence_format(seq6)["rate"] == (25, 1) and v and v[0]["dur"] == 25 * CF,
                 f"dropped from the source monitor, the same question and button ({e.sequence_format(seq6)['rate']}, {len(v)} items)")
        e.set_marks(seq2, clear_in=True, clear_out=True)

        print("== Match sequence to clip, and Sequence settings")
        seq3 = run("editbrain.new_sequence", name="scene 3", size=(1080, 1920), rate=(30000, 1001))
        e.set_monitor("record")
        e.play_sequence(seq)
        err = refused("editbrain.match_sequence_to_clip", clip=clip)
        c.expect(err is None, f"a sequence with items already at the clip's rate can be matched ({err})")
        e.set_monitor("record")
        e.play_sequence(seq3)
        e.set_monitor("source")
        e.play_clip(clip)
        settle(0.3)
        sh.answers = ["keep"]
        run("editbrain.overwrite")
        e.set_monitor("record")
        e.play_sequence(seq3)
        settle(0.3)
        err = refused("editbrain.match_sequence_to_clip", clip=clip)
        c.expect(err and "rate stays 29.97" in err and e.sequence_format(seq3)["size"] == (1080, 1920),
                 f"with items and another rate it is refused, saying why, and nothing changes ({err})")
        run("editbrain.sequence_settings", name="scene 3 vertical", fit="fill")
        s3 = sequences()[seq3]
        undo = e.project()["undo"]
        c.expect(s3["props"].get("editbrain.name") == "scene 3 vertical" and e.sequence_format(seq3)["fit"] == "fill",
                 f"Sequence settings renames and refits ({undo!r})")
        e.undo()
        s3 = sequences()[seq3]
        c.expect(s3["props"].get("editbrain.name") == "scene 3" and e.sequence_format(seq3)["fit"] == "fit", "in one undo step")
        err = refused("editbrain.sequence_settings", rate=(25, 1))
        c.expect(err and "empty" in err, f"and its rate is refused while it has items ({err})")

        print("== HDR")
        d = SF.FormatDialog(e, "Sequence settings", "reel", color="rec2100-hlg")
        offered = [d.color.itemData(i) for i in range(d.color.count())]
        c.expect(offered == ["rec709", "rec2100-pq", "rec2100-hlg"] and d.chosen_color() == "rec2100-hlg" and SF.FormatDialog(e, "New sequence", "reel").chosen_color() == "rec709",
                 f"the dialog offers Rec. 709 and both HDR colors, Rec. 709 unless told ({offered})")
        e.set_monitor("record")
        e.play_sequence(seq3)
        settle(0.5)
        row = next(h.instance for p, h in sh.widgets.items() if h.instance is not None and getattr(h.instance, "role", "") == "record").proxy_row
        c.expect(not row.tag.startswith("Tone mapped"), f"a Rec. 709 sequence's monitor says nothing of tone mapping ({row.tag!r})")
        run("editbrain.sequence_settings", color="rec2100-pq")
        settle(0.5)
        c.expect(e.sequence_format(seq3)["color"] == "rec2100-pq" and e.status().color == "rec2100-pq", "Sequence settings makes it HDR, and the engine's status says so")
        c.expect(row.tag.startswith("Tone mapped") and "tone mapped" in row.toolTip(), f"the record monitor says its picture is tone mapped ({row.tag!r})")
        e.undo()
        settle(0.5)
        c.expect(e.sequence_format(seq3)["color"] == "rec709" and not row.tag.startswith("Tone mapped"), f"undone, Rec. 709 again and the tag gone ({row.tag!r})")
    finally:
        for sh in shells:
            sh.quit()
        for k in (A.MATCH_FIRST, A.NEW_SEQUENCE):
            e.set_preference(k, remove=True)
        for k, v in saved.items():
            e.set_preference(k, v)
        e.close_project()
        shutil.rmtree(library, ignore_errors=True)
    print(f"M7c sequence shell check: {'PASS' if not c.failures else 'FAIL'}")
    sys.exit(1 if c.failures else 0)


if __name__ == "__main__":
    main()
