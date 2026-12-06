"""Stabilizing in the shell (docs/compositing-audio-spec.md, step 9).

    .venv/bin/python python/stabilize_shell_check.py --dir /tmp/stabilize-shell

The shell in this process, the shaky clip (stabilize_check's) in the record monitor:
- The Inspector's Stabilize section, not analyzed: its note, Motion and Analyze.
- Analyze: the progress banner while the pass runs, then the settings (On, Smooth, 30
  frames, Crop with its zoom said); the timeline names the item Stabilized and draws its
  confidence strip.
- On off and on again; Lock; Most zoom 100%: the warning banner, saying on how many
  frames edges show; the Strength key button keys stabilize.strength at the playhead.
"""

import argparse
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
import check_media as CM  # noqa: E402
from editbrain.client import Engine  # noqa: E402
from editbrain_shell import layout as L  # noqa: E402
from m7_shell_check import Check, LAYOUT  # noqa: E402
from key_check import key_sequence  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--socket")
    a = ap.parse_args()
    os.makedirs(a.dir, exist_ok=True)
    from PySide6 import QtWidgets
    from editbrain_shell.__main__ import dark
    from editbrain_shell.shell import Shell
    from editbrain_shell import actions as A
    c = Check()
    e = Engine(a.socket)
    prefs_back = CM.preferences_kept(e, "shell.match_first_clip")  # put back at the end
    e.set_preference("shell.match_first_clip", "keep")
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    dark(app)

    def until(test, secs=3.0):
        t0 = time.perf_counter()
        while time.perf_counter() - t0 < secs:
            app.processEvents()
            if test():
                return True
            time.sleep(0.01)
        return False

    def settle(secs=0.3):
        until(lambda: False, secs)

    def run(name, **args):
        act = A.ACTIONS[name]
        try:
            return act.fn(A.Context(sh, None), **{**act.args, **args})
        except Exception as ex:  # noqa: BLE001
            print(f"  ({name}: {ex})")
            return None

    sh = None
    try:
        got = key_sequence(e, a.dir, c, name="shaky", library_name="stabilize")
        if got is None:
            return 1
        seq, clip, item, library = got
        e.set_preference(LAYOUT, L.default())
        e.set_monitor("record")
        e.play_sequence(seq)
        e.pause()
        e.seek_frame(40)
        sh = Shell(e)
        settle(1.5)
        run("inspector.window")
        until(lambda: "inspector" in sh.widgets and getattr(sh.widgets["inspector"], "instance", None) is not None, 5)
        settle(0.5)
        insp = sh.widgets["inspector"].instance
        insp.refresh()
        settle(0.3)
        insp.open_section("stabilize")  # folded till opened (kinds/inspector.py)
        ss = insp.stabilize_section
        tl = next(h.instance for h in sh.widgets.values() if h.panel["kind"] == "timeline" and h.instance is not None)

        print("== not analyzed")
        c.expect(ss.item == item and ss.before.isVisibleTo(ss) and not ss.after.isVisibleTo(ss) and "Not analyzed" in ss.note.text(),
                 f"the section: its note, Motion and Analyze ({ss.item}, {ss.note.text()!r})")

        print("== Analyze")
        ss.analyse_b.click()
        settle(0.2)
        c.expect(ss.progress.isVisibleTo(ss), "the progress banner while the pass runs")
        until(lambda: ss.pass_now() is None, 60)
        until(lambda: ss.after.isVisibleTo(ss), 5)
        s = e.stabilize(item)
        c.expect(ss.after.isVisibleTo(ss) and not ss.progress.isVisibleTo(ss) and s["analysed"], "analyzed: the settings shown, the banner gone")
        c.expect(ss.on.isChecked() and ss.mode.value() == "smooth" and round(ss.smooth.number.value()) == 30 and "zoom 1" in ss.zoom_note.text(),
                 f"On, Smooth, 30 frames, Crop with its zoom ({ss.zoom_note.text()!r})")
        tl.load()
        settle(0.5)
        c.expect(item in tl.stab_conf and len(tl.stab_conf[item]) > 90, f"the timeline: its confidence strip ({len(tl.stab_conf.get(item, []))} frames)")

        print("== the settings")
        ss.on.click()
        settle(0.2)
        c.expect(e.stabilize(item)["settings"]["on"] is False, "On off: the shot as it was")
        ss.on.click()
        settle(0.2)
        ss.mode.set_value("lock")
        ss.mode.on_change("lock")
        settle(0.2)
        c.expect(e.stabilize(item)["settings"]["mode"] == "lock", "Lock")
        ss.most.number.set_value(100)
        ss.set(label="Most zoom", max_zoom=1.0)
        settle(0.2)
        st = e.stabilize(item)
        c.expect(ss.warn.isVisibleTo(ss) and st["frames_over"] > 0 and f"{st['frames_over']} frame" in ss.warn.text.text(),
                 f"Most zoom 100%: the warning, on how many frames ({ss.warn.text.text()!r})")
        ss.keys.key.click()
        settle(0.3)
        keys = (next(it for t in e.timeline(seq)["tracks"] if t["name"] == "V1" for it in t["items"]).get("props") or {}).get("editbrain.keys") or {}
        c.expect("stabilize.strength" in keys, f"the Strength key button keys it at the playhead ({list(keys)})")

        shots = os.environ.get("EDITBRAIN_SHOTS")
        if shots:
            os.makedirs(shots, exist_ok=True)
            ss.refresh()
            settle(0.4)
            ss.window().grab().save(os.path.join(shots, "stabilize_window.png"))
            ss.grab().save(os.path.join(shots, "stabilize_section.png"))
    finally:
        prefs_back.put_back()
        if sh is not None:
            sh.close()
    print(f"Stabilize shell check: {'FAIL' if c.failures else 'PASS'}")
    return 1 if c.failures else 0


if __name__ == "__main__":
    sys.exit(main())
