"""Mixer automation in the shell: a sound track's level and pan keys written from the
Audio Mixer while the record monitor plays (editbrain_shell/automation.py).

    .venv/bin/python python/automation_shell_check.py --dir /tmp/automation

The shell check's camera file cut in on V1 and A1, with A2 holding a copy.
- Each strip has an automation button, R (Read) to start, shown in Tracks only.
- Touch: playing, A1's fader held and taken down 6 dB of its scale writes level keys on A1
  while it is held, -6 dB in the middle; letting go glides back to where it was (0 dB);
  playback stopped, it is one undo step; A2 is untouched.
- Read: parked inside the written stretch, A1's fader shows -6 dB.
- Stopped: a fader move on a track with keys sets the key at the playhead.
- Write, with In and Out marked: A2 written while playing without a touch, only between
  the marks.
- Latch, with In and Out marked: touched and let go before the In, the fader stays where
  it was left and A1 is written from the In to the Out at that level, nothing before the
  In; touching outside the marks says so.
- Read while playing: a fader move says the track is on Read.
- Reduced as recorded: a wobbly pass (the fader waved up and down, 80 keys
  recorded) comes out at a few keys, every recorded point within the allowed
  error of the line; Heavy fewer than Light.
- Reduce keyframes: on the drawer's track, the user's 60 keys of a wild move come down to
  fewer than 30, one undo step; with keys chosen, only those between the first and last chosen.
- All tracks: Read takes every mode back (the view value gone).
- Two tracks with keys, stopped: a project change fills the strips again and sets nothing
  (no level sent, no undo step); a property set to what it already is makes no undo step.
- Off: the engine plays A1 without its keys.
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

KEYS, AUTO = "editbrain.keys", "editbrain.automation"
# A recorded pass (seconds, dB), the fader waved hard: 80 keys from a thinning
# of 0.5 dB, the first 60 here.
USER_PASS = ("2.628 -8.33;2.753 -8.33;2.878 -1.67;2.920 3.0;2.961 5.67;3.003 7.67;3.045 7.67;3.128 11.33;3.170 12.0;3.337 12.0;"
             "3.378 10.0;3.420 5.33;3.462 -3.33;3.545 -9.33;3.587 -16.0;3.629 -21.33;3.670 -22.67;3.754 -22.67;3.795 -30.0;3.879 -30.0;"
             "3.921 -33.67;4.004 -43.0;4.171 -46.0;4.213 -48.67;4.254 -49.33;4.463 -49.33;4.546 -45.0;4.588 -39.67;4.671 -35.33;4.713 -34.0;"
             "4.880 -24.33;4.963 -22.33;5.005 -17.67;5.047 -15.0;5.088 -13.67;5.172 -13.67;5.214 -10.0;5.297 -4.67;5.422 -4.67;5.505 -13.0;"
             "5.631 -36.33;5.672 -36.33;5.714 -37.67;5.756 -40.33;5.797 -41.0;5.839 -38.33;5.881 -32.33;5.923 -20.33;5.964 -10.33;6.006 -6.33;"
             "6.131 1.0;6.173 1.0;6.215 -2.0;6.256 -10.33;6.298 -22.33;6.340 -30.33;6.506 -41.0;6.548 -43.0;6.590 -42.33;6.632 -37.0")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--socket")
    a = ap.parse_args()
    os.makedirs(a.dir, exist_ok=True)
    from PySide6 import QtCore, QtGui, QtWidgets
    from editbrain_shell import actions as A
    from editbrain_shell import keyframes as K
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

        def keys(track):
            t = next(t for t in e.timeline(seq)["tracks"] if t["id"] == track)
            return (t.get("props") or {}).get(KEYS) or {}

        def modes():
            return e.view(seq).get(seq, {}).get(AUTO) or {}

        app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
        dark(app)

        def settle(secs=0.3):
            t0 = time.perf_counter()
            while time.perf_counter() - t0 < secs:
                app.processEvents()
                time.sleep(0.005)

        def until(cond, secs=5):
            t0 = time.perf_counter()
            while time.perf_counter() - t0 < secs and not cond():
                settle(0.02)
            return cond()

        e.set_preference(LAYOUT, L.default())
        e.set_monitor("record")
        e.play_sequence(seq)
        e.pause()
        e.seek_frame(100)
        sh = Shell(e)
        settle(1.5)
        A.run(A.Context(sh, sh.focused_panel()), "audio.mixer")
        settle(0.5)
        mx = sh.widgets["mixer"].instance
        s1, s2 = mx.strips[a1], mx.strips[a2]
        run = lambda name, **kw: A.run(A.Context(sh, sh.focused_panel()), {"action": name, "args": kw})  # noqa: E731

        print("== the button")
        c.expect(s1.auto.text() == "R" and not s1.auto.isHidden(), f"each strip has an automation button, R to start ({s1.auto.text()!r})")
        run("audio.mixer_clips")
        settle(0.3)
        c.expect(s1.auto.isHidden(), "not in Clips")
        run("audio.mixer_tracks")
        settle(0.3)
        run("mixer.automation", track=a1, mode="touch")
        settle(0.3)
        c.expect(modes() == {str(a1): "touch"} and s1.auto.text() == "T", f"Touch chosen: kept with the sequence ({modes()}), T shown")

        B, Ty, M = QtCore.Qt.MouseButton, QtCore.QEvent.Type, QtCore.Qt.KeyboardModifier

        def mouse(w, kind, x, y, mods=M.NoModifier):
            pos = QtCore.QPointF(x, y)
            buttons = B.LeftButton if kind in (Ty.MouseButtonPress, Ty.MouseMove) else B.NoButton
            QtWidgets.QApplication.sendEvent(w, QtGui.QMouseEvent(kind, pos, QtCore.QPointF(w.mapToGlobal(pos.toPoint())), B.LeftButton, buttons, mods))

        print("== touch")
        version = e.project()["version"]
        f = s1.fader
        y0 = f.y_of(0.0)
        px6 = 6.0 / f.db_per_pixel()  # the handle follows the mouse: this far on this fader's scale is 6 dB
        e.play()
        settle(0.6)
        held_at = mx.playhead()
        mouse(f, Ty.MouseButtonPress, 28, y0, M.AltModifier)
        for k in range(1, 7):
            mouse(f, Ty.MouseMove, 28, y0 + px6 * k / 6, M.AltModifier)
            settle(0.03)
        settle(1.2)
        mouse(f, Ty.MouseButtonRelease, 28, y0 + px6, M.AltModifier)
        let_go = mx.playhead()
        settle(0.8)
        e.pause()
        settle(0.6)
        level = keys(a1).get("level") or []
        mid = e.key_value(a1, "level", (held_at + let_go) // 2) if level else None
        after = e.key_value(a1, "level", let_go + F * 24 // 2) if level else None
        c.expect(len(level) >= 2 and mid is not None and abs(mid[0] + 6) < 0.6, f"held and down 6 dB of its scale: level keys on A1, -6 dB while held ({mid}; {len(level)} keys)")
        c.expect(after is not None and abs(after[0]) < 0.6, f"let go, it glides back to 0 dB ({after})")
        c.expect(len(level) <= 8, f"thinned to a few keys ({len(level)})")
        c.expect(e.project()["version"] == version + 1, f"one undo step ({e.project()['version'] - version})")
        c.expect(not keys(a2), "A2 untouched")

        print("== read")
        run("mixer.automation", track=a1, mode="read")
        e.seek_frame(round(((held_at + let_go) // 2) / F))
        settle(0.5)
        c.expect(abs(s1.fader.db + 6) < 0.6, f"parked in it, A1's fader follows its keys (-6 dB: {s1.fader.db:.2f})")

        print("== stopped")
        at = mx.playhead()
        y = f.y_of(s1.fader.db)
        mouse(f, Ty.MouseButtonPress, 28, y, M.AltModifier)
        mouse(f, Ty.MouseMove, 28, y - px6, M.AltModifier)
        mouse(f, Ty.MouseButtonRelease, 28, y - px6, M.AltModifier)
        settle(0.4)
        level = keys(a1).get("level") or []
        k = next((k for k in level if k["at"] == at), None)
        c.expect(k is not None and abs(k["v"] - (s1.fader.db)) < 0.1, f"stopped, a move sets the key at the playhead ({k})")

        print("== write, between the marks")
        e.set_marks(seq, mark_in=200 * F, mark_out=230 * F)
        run("mixer.automation", track=a2, mode="write")
        e.seek_frame(180)
        settle(0.5)
        e.play()
        settle(2.5)
        e.pause()
        settle(0.6)
        written = keys(a2).get("level") or []
        ats = [k["at"] for k in written]
        c.expect(written and min(ats) >= 200 * F and max(ats) <= 230 * F + F * 24 // 4 + F, f"Write: A2 written untouched, only between In and Out (frames {[round(x / F) for x in ats]})")

        print("== latch, let go before the In")
        said = []
        say = sh.say
        sh.say = lambda text: (said.append(text), say(text))
        e.set_property(a1, KEYS, remove=True)
        run("mixer.automation", track=a2, mode="read")
        run("mixer.automation", track=a1, mode="latch")
        e.seek_frame(170)
        settle(0.6)
        y0 = f.y_of(s1.fader.db)
        e.play()
        until(lambda: mx.playhead() >= 178 * F)
        mouse(f, Ty.MouseButtonPress, 28, y0, M.AltModifier)
        for k in range(1, 7):
            mouse(f, Ty.MouseMove, 28, y0 + px6 * k / 6, M.AltModifier)
            settle(0.02)
        mouse(f, Ty.MouseButtonRelease, 28, y0 + px6, M.AltModifier)
        released = mx.playhead()
        left = s1.fader.db
        until(lambda: mx.playhead() >= 240 * F, 6)
        e.pause()
        settle(0.6)
        level = keys(a1).get("level") or []
        ats = [k["at"] for k in level]
        inside = e.key_value(a1, "level", 215 * F) if level else None
        c.expect(released < 200 * F and level and min(ats) >= 200 * F and max(ats) <= 230 * F + F * 24 // 4 + F,
                 f"let go at frame {released / F:.0f}, before the In: written from the In to the Out only (frames {[round(x / F) for x in ats]})")
        c.expect(inside is not None and abs(inside[0] - left) < 0.6, f"at the level it was left at ({inside} where it was left at {left:.2f})")
        c.expect(any("between In and Out only" in t for t in said), f"touching outside the marks says so ({said[-3:]})")
        e.set_marks(seq, clear_in=True, clear_out=True)

        print("== read, playing")
        run("mixer.automation", track=a1, mode="read")
        said.clear()
        e.play()
        settle(0.3)
        y = f.y_of(s1.fader.db)
        mouse(f, Ty.MouseButtonPress, 28, y, M.AltModifier)
        mouse(f, Ty.MouseMove, 28, y + 4, M.AltModifier)
        mouse(f, Ty.MouseButtonRelease, 28, y + 4, M.AltModifier)
        e.pause()
        settle(0.4)
        c.expect(any("is on Read" in t for t in said), f"a fader moved on Read while playing says it records nothing ({said[-2:]})")
        e.undo()
        sh.say = say

        print("== reduced by strength")
        import math as _m
        wobble = [(i * F // 2, round(-10 + 20 * _m.sin(i / 6.0) + (0.2 if i % 2 else -0.2), 3)) for i in range(160)]  # a key every half frame
        left = {}
        for st in ("light", "medium", "heavy"):
            e.set_property(a1, KEYS, {"level": [{"at": t, "v": v} for t, v in wobble]})
            got = e.reduce_keys([(a1, "level")], strength=st)
            left[st] = got["after"]
            ends = keys(a1)["level"]
            c.expect((ends[0]["at"], ends[-1]["at"]) == (wobble[0][0], wobble[-1][0]), f"{st}: the first and last keys kept")
        c.expect(left["medium"] <= 40 and left["heavy"] < left["light"] < len(wobble),
                 f"a wobbly line of {len(wobble)} keys: {', '.join(f'{k} {v}' for k, v in left.items())} left")

        print("== reduce keyframes")
        user = [(int(float(a) * 705_600_000), float(b)) for a, b in (r.split() for r in USER_PASS.split(";"))]
        e.set_property(a1, KEYS, {"level": [{"at": t, "v": v} for t, v in user]})
        settle(0.5)
        tl = sh.widgets["timeline"].instance
        version = e.project()["version"]
        run("timeline.reduce_keys", strength="medium", track=a1)
        settle(0.4)
        n = len(keys(a1).get("level") or [])
        c.expect(n < 30 and e.project()["version"] == version + 1, f"Reduce keyframes on A1's drawer: {len(user)} keys of a wild move down to {n}, one undo step")
        run("editbrain.undo")  # at once, as a user might: the drawer lets go of the keys it held
        settle(0.4)
        whole = keys(a1)["level"]
        pick = sorted(k["at"] for k in whole)[10:31]
        tl.key_chosen = {(a1, "level", t, 0) for t in pick}
        run("timeline.reduce_keys", strength="heavy")
        settle(0.4)
        now = sorted(k["at"] for k in keys(a1)["level"])
        out_of = [t for t in [k["at"] for k in whole] if t < pick[0] or t > pick[-1]]
        c.expect(all(t in now for t in out_of) and pick[0] in now and pick[-1] in now and len(now) < len(whole),
                 f"with keys chosen, only those between the first and last chosen ({len(whole)} → {len(now)}, the {len(out_of)} outside kept)")
        tl.key_chosen = set()

        print("== two tracks with keys, stopped")
        e.pause()
        e.set_properties([(a1, KEYS, {"level": [{"at": 100 * F, "v": -12.0}]}), (a2, KEYS, {"level": [{"at": 100 * F, "v": -12.0}]})], label="keys for the check")
        run("mixer.automation_all", mode="read")
        e.seek_frame(150)
        settle(1.0)
        version = e.project()["version"]
        sent, change = [], mx.change
        mx.change = lambda *args, **kw: (sent.append(kw), change(*args, **kw))[1]
        e.set_properties([(seq, "editbrain.check_note", "x")], label="a change")  # a project change: every strip is filled again
        settle(1.5)
        del mx.change
        steps = e.project()["version"] - version
        c.expect(not sent and steps == 1 and abs(s2.fader.db + 12) < 0.6,
                 f"filling the strips again sends no level ({len(sent)} sent) and makes no step but the change itself ({steps}); A2's fader on its keys ({s2.fader.db:.2f})")
        version = e.project()["version"]
        e.set_properties([(seq, "editbrain.check_note", "x")], label="the same again")
        c.expect(e.project()["version"] == version, "a property set to what it already is makes no undo step")

        print("== all tracks")
        run("mixer.automation_all", mode="read")
        settle(0.3)
        c.expect(not modes() and s1.auto.text() == "R" and s2.auto.text() == "R", f"All tracks: Read takes them back ({modes()})")

        print("== off")
        run("mixer.automation", track=a1, mode="off")
        settle(0.3)
        c.expect(modes() == {str(a1): "off"}, f"Off kept ({modes()})")
        c.expect(keys(a1), "its keys stay in the project, only left out of what plays")
    finally:
        if sh is not None:
            sh.quit()
        for k, v in saved.items():
            e.set_preference(k, v)
        e.close_project()
    print(f"Automation shell check: {'PASS' if not c.failures else 'FAIL'}")
    sys.exit(1 if c.failures else 0)


if __name__ == "__main__":
    main()
