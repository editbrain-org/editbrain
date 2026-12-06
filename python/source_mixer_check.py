"""The Audio Mixer follows the active monitor; on the source side it sets a clip's own
levels, which only cuts made afterwards take.

    .venv/bin/python python/source_mixer_check.py --dir /tmp/srcmix

The shell check's sequence (its clip on V1 and A1) in the record monitor, the Audio Mixer
showing.
- Record active: a strip for the sequence's A1.
- The clip loaded into the source monitor (active): a strip for the clip's A1, saying it
  sets the clip's own level; Tracks and Clips grayed; mute and solo grayed.
- Its level to -6 dB and pan to L50: the clip's editbrain.source_levels holds them (gain
  about 0.5), one undo step; the source monitor keeps playing the clip.
- Overwritten into the sequence at 3000: the new A1 item starts at -6 dB and L50; the one
  cut before keeps its own (none).
- Record active again: the sequence's strips back.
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

SOURCE_LEVELS = "editbrain.source_levels"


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
    saved = e.preferences("shell.")
    sh = None
    try:
        seq, clip = cut(e, a.dir)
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

        e.set_preference(LAYOUT, L.default())
        e.set_monitor("record")
        e.play_sequence(seq)
        e.pause()
        sh = Shell(e)
        settle(1.5)
        ctx = A.Context(sh, sh.focused_panel())
        A.run(ctx, "audio.mixer")
        settle(0.5)
        from editbrain_shell import levels as V
        mix = V.panel(sh)

        def names():
            return [s.name.text() for k, s in sorted(mix.strips.items(), key=lambda kv: abs(kv[0]))]

        print("== record active")
        ok = until(lambda: mix.strips and all(k > 0 for k in mix.strips))
        c.expect(ok and names() == ["A1"], f"a strip for the sequence's A1 ({names()})")

        print("== the source clip")
        e.set_monitor("source")
        e.play_clip(clip)
        e.pause()
        ok = until(lambda: mix.clip == clip and mix.strips and all(k < 0 for k in mix.strips))
        c.expect(ok and names() == ["A1"], f"a strip for the clip's A1 ({names()}, {mix.clip})")
        c.expect("clip's own level" in mix.what.text(), f"saying it sets the clip's own level ({mix.what.text()!r})")
        c.expect(not any(b.isEnabled() for b in mix.modes.values()), "Tracks and Clips grayed")
        s = mix.strips[-1]
        c.expect(not s.mute.isEnabled() and not s.solo.isEnabled(), "mute and solo grayed")

        print("== its level and pan")
        mix.change(s, level=-6.0, label="Level")
        mix.change(s, pan=-0.5, label="Pan")
        settle(0.3)
        lv = (e.object(clip)["props"].get(SOURCE_LEVELS) or {}).get("A1") or {}
        c.expect(abs(lv.get("gain", 0) - 0.501) < 0.002 and lv.get("pan") == -0.5, f"the clip's source levels hold them ({lv})")
        e.undo()
        settle(0.3)
        lv = (e.object(clip)["props"].get(SOURCE_LEVELS) or {}).get("A1") or {}
        c.expect("pan" not in lv and "gain" in lv, f"one undo step each (the pan undone: {lv})")
        e.redo()
        settle(0.3)
        src = next(m for m in e.status().monitors if m.monitor == 2)
        c.expect(src.clip == clip, f"the source monitor still plays the clip ({src.clip})")

        print("== cut in afterwards")
        e.set_marks(clip, mark_in=0, mark_out=48 * F)
        e.set_marks(seq, mark_in=3000 * F)
        A.run(A.Context(sh, sh.focused_panel()), "editbrain.overwrite")
        settle(0.3)
        a1 = [i for t in e.timeline(seq)["tracks"] if t["kind"] == "Audio" for i in t["items"]]
        new = next((i for i in a1 if i["start"] == 3000 * F), None)
        old = next(i for i in a1 if i["start"] == 0)
        got = (new or {}).get("props") or {}
        c.expect(new is not None and abs(got.get("editbrain.gain", 0) - 0.501) < 0.002 and got.get("editbrain.pan") == -0.5, f"the new A1 item starts at -6 dB and L50 ({got})")
        c.expect("editbrain.gain" not in old["props"] and "editbrain.pan" not in old["props"], f"the one cut before keeps its own ({old['props']})")

        print("== record active again")
        e.set_monitor("record")
        ok = until(lambda: mix.strips and all(k > 0 for k in mix.strips))
        c.expect(ok and mix.clip == 0 and all(b.isEnabled() for b in mix.modes.values()), f"the sequence's strips back ({names()})")
    finally:
        if sh is not None:
            sh.quit()
        if LAYOUT in saved:
            e.set_preference(LAYOUT, saved[LAYOUT])
        else:
            e.set_preference(LAYOUT, remove=True)
        e.close_project()
    print(f"Source mixer check: {'PASS' if not c.failures else 'FAIL'}")
    sys.exit(1 if c.failures else 0)


if __name__ == "__main__":
    main()
