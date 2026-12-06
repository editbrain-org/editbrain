"""The Inspector on the source monitor's clip: its own Transform (SetCompositing on a
clip), set as an item's is.

    .venv/bin/python python/source_transform_shell_check.py --dir /tmp/source_transform_shell

A clip cut into a sequence, the record monitor on it, the Inspector open:
- The record monitor active: the Inspector shows the item, as ever.
- The clip loaded in the source monitor, that monitor the active one: the Inspector says
  it shows the clip's own Transform; only Transform applies, the other picture sections
  grayed with a tip saying why.
- A scale and a position typed: the engine has them on the clip, the item's own
  settings untouched; Flip flips the clip; Reset puts it back, each one undo step.
- The record monitor active again: the item again, nothing of its own set.
- A clip with no picture's Transform: the Inspector says why, and changes nothing.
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
from m8_scopes_check import make  # noqa: E402

LIBRARIES = test_media("source_transform_shell")
FLICKS = 705_600_000
RATE = (24, 1)
F = FLICKS // 24


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--socket")
    a = ap.parse_args()
    from PySide6 import QtCore, QtWidgets
    from PySide6.QtTest import QTest
    from editbrain_shell import actions as A
    from editbrain_shell import inspector as I
    from editbrain_shell import layout as L
    from editbrain_shell.__main__ import dark
    from editbrain_shell.shell import Shell
    from editbrain_shell.kinds import inspector as KI

    Q = QtCore.Qt
    c = Check()
    e = Engine(a.socket)
    saved = e.preferences("shell.")
    e.set_preference(KI.FOLDS_PREF, remove=True)  # every section as it first is
    os.makedirs(a.dir, exist_ok=True)
    src = os.path.join(a.dir, "greys.mov")
    if not os.path.isfile(src):
        make(src)
    tone = os.path.join(a.dir, "tone.wav")
    if not os.path.isfile(tone):
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000", "-t", "2", tone], check=True)
    library = fresh_library(LIBRARIES)
    shells = []
    try:
        jobs = e.ingest(library, [src, tone])
        done = {}
        t0 = time.time()
        while time.time() - t0 < 300 and len(done) < len(jobs):
            for j in e.status().ingest:
                if any(j.library == x["library"] and j.job == x["job"] for x in jobs) and j.state in ("done", "rejected", "failed"):
                    done[j.job] = j
            time.sleep(0.2)
        c.expect(len(done) == 2 and all(j.state == "done" for j in done.values()), f"the picture and the sound ingested ({[(j.state, j.note) for j in done.values()]})")
        by_job = [done[x["job"]] for x in jobs]
        e.close_project()
        path = os.path.join(a.dir, "source_transform_shell.ebp")
        for ext in ("", "-wal", "-shm"):
            if os.path.exists(path + ext):
                os.remove(path + ext)
        shutil.rmtree(os.path.splitext(path)[0] + " Bins", ignore_errors=True)
        e.open_project(path)
        clip = e.add_clip("greys", by_job[0].key)
        sound = e.add_clip("tone", by_job[1].key)
        seq = e.add_sequence("inspect", RATE, size=(640, 360))
        e.add_track(seq, "video", "V1")
        item = e.edit_source("overwrite", seq, clip, ["V1"], 0, 24 * F, 0)["placed"][0]["item"]
        e.set_monitor("record")
        e.play_sequence(seq, size=(640, 360))
        e.seek_frame(10)

        app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
        dark(app)
        e.set_preference("shell.layout", L.default())
        sh = Shell(e)
        shells.append(sh)
        sh.windows[0].activateWindow()

        def settle(secs=0.3):
            t0 = time.perf_counter()
            while time.perf_counter() - t0 < secs:
                app.processEvents()
                time.sleep(0.005)

        def until(test, secs=4.0):
            t0 = time.perf_counter()
            while time.perf_counter() - t0 < secs and not test():
                app.processEvents()
                time.sleep(0.01)
            return test()

        def run(action, /, **args):
            return A.ACTIONS[action].fn(A.Context(sh, sh.focused_panel()), **args)

        def comp(target):
            return e.compositing(target)["compositing"]

        def type_into(field, text):
            field.setFocus()
            until(lambda: app.focusWidget() is field, 2)
            field.selectAll()
            QTest.keyClicks(field, text)
            QTest.keyClick(field, Q.Key.Key_Return)
            settle(0.2)

        settle(1.0)
        run("inspector.window")
        settle(0.4)
        p = I.panel(sh)
        f = p.folds

        print("== the record monitor active")
        c.expect(p.items() == [item] and not p.clip_mode and "V1" in p.what.text(), f"the Inspector shows the item, as ever ({p.what.text()!r})")

        print("== the clip in the source monitor")
        e.set_monitor("source")
        e.play_clip(clip, size=(640, 360))
        c.expect(until(lambda: p.clip_mode and p.items() == [clip]), f"that monitor the active one: the Inspector shows the clip ({p.items()})")
        text = p.what.text()
        c.expect("greys" in text and "source monitor" in text and "own Transform" in text, f"saying it is the clip's own Transform ({text!r})")
        on = [k for k in KI.PICTURE_FOLDS if f[k].sec.isEnabled()]
        tip = f["compositing"].sec.head.toolTip()
        c.expect(on == ["transform"] and "clip in a sequence" in tip, f"only Transform applies; the rest grayed, saying why ({on}, {tip!r})")
        c.expect(f["transform"].is_open() and p.fields["scale_x"].text() == "100.0", "Transform open, at 100%")

        print("== set as an item's is")
        type_into(p.fields["scale_x"], "50")
        type_into(p.fields["x"], "64")
        got = comp(clip)
        c.expect(got["scale"] == [0.5, 0.5] and got["position"] == [64, 0], f"a scale and a position typed: the engine has them on the clip ({got['scale']}, {got['position']})")
        c.expect(not e.compositing(item)["set"], "the item's own settings untouched")
        c.expect(until(lambda: f["transform"].sec.dot.isVisibleTo(f["transform"].sec)) and "scale 50%" in f["transform"].sec.dot.toolTip(),
                 f"the section's dot says what is set ({f['transform'].sec.dot.toolTip()!r})")
        label = e.undo()
        settle(0.3)
        c.expect(comp(clip)["position"] == [0, 0] and comp(clip)["scale"] == [0.5, 0.5] and until(lambda: p.fields["x"].text() == "0"),
                 f"each typed number one undo step, the Inspector following ({label!r}, x {p.fields['x'].text()})")
        run("inspector.flip_horizontal")
        settle(0.3)
        c.expect(comp(clip)["flip"] == [True, False] and p.flips[0].isChecked(), f"Flip flips the clip ({comp(clip)['flip']})")
        run("inspector.reset_transform")
        settle(0.3)
        c.expect(not e.compositing(clip)["set"] and p.fields["scale_x"].text() == "100.0", "Reset puts it back")

        print("== the record monitor again")
        type_into(p.fields["scale_x"], "75")
        e.set_monitor("record")
        c.expect(until(lambda: not p.clip_mode and p.items() == [item]), f"the item again ({p.items()})")
        c.expect(p.fields["scale_x"].text() == "100.0" and all(f[k].sec.isEnabled() for k in ("transform", "compositing", "frame")),
                 f"nothing of its own set (the clip's 75% is the clip's), its sections back ({p.fields['scale_x'].text()})")
        e.set_compositing(clip, {}, replace=True)

        print("== a clip with no picture")
        e.set_monitor("source")
        e.play_clip(sound, size=(640, 360))
        c.expect(until(lambda: p.clip_mode and "no Transform of its own" in p.what.text()), f"the Inspector says why ({p.what.text()!r})")
        on = [k for k in KI.PICTURE_FOLDS if f[k].sec.isEnabled()]
        c.expect(not on and not p.infos, f"and no section applies ({on})")
    finally:
        for s in shells:
            s.quit()
        for k, v in saved.items():
            e.set_preference(k, v)
        e.set_preference(KI.FOLDS_PREF, remove=True)
        e.close_project()
        shutil.rmtree(library, ignore_errors=True)
    print(f"source transform shell check: {'PASS' if not c.failures else 'FAIL'} ({len(c.failures)} failed)")
    return 1 if c.failures else 0


if __name__ == "__main__":
    sys.exit(main())
