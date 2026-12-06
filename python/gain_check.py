"""Headroom, clip gain and the waveforms' magnify in the shell.

    .venv/bin/python python/gain_check.py --dir /tmp/gain

The shell check's sequence, the timeline and the Audio Mixer showing. Levels reach
+24 dB: the scale's top, the mixer's typed box and its ticks. Clip gain (clip.gain) sets
the clip's editbrain.clip_gain, +6 dB as a gain of about 2, one undo step; 0 takes it
off; +30 is refused. Waveforms taller (Alt+=) steps the magnify to 1.5, shorter back to
1 (taken off), Alt+0 as they are; 20 is refused; the timeline's tiles are drawn taller
at 4 than at 1. Each under 30 ms.
"""

import argparse
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
from editbrain.client import Engine  # noqa: E402
from m7_shell_check import LAYOUT, Check, F, cut  # noqa: E402

CLIP_GAIN, ZOOM = "editbrain.clip_gain", "audio.wave_zoom"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--socket")
    a = ap.parse_args()
    os.makedirs(a.dir, exist_ok=True)
    import numpy as np
    from PySide6 import QtGui, QtWidgets
    from editbrain_shell import actions as A
    from editbrain_shell import layout as L
    from editbrain_shell import levels as V
    from editbrain_shell.__main__ import dark
    from editbrain_shell.shell import Shell

    c = Check()
    e = Engine(a.socket)
    saved = e.preferences(LAYOUT)
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    dark(app)
    sh = None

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

    def refused(name, **args):
        """Whether the action, run as a script would, is refused (A.run says it instead)."""
        try:
            A.ACTIONS[name].fn(A.Context(sh, sh.focused_panel()), **args)
        except RuntimeError as err:
            return str(err)
        return None

    def run(name, **args):
        t0 = time.perf_counter()
        got = A.run(A.Context(sh, sh.focused_panel()), {"action": name, "args": args} if args else name)
        return got, (time.perf_counter() - t0) * 1e3

    try:
        e.set_preference(ZOOM, remove=True)
        seq, clip = cut(e, a.dir)
        e.set_preference(LAYOUT, L.default())
        sh = Shell(e)
        settle(1.0)
        tl = sh.widgets["timeline"].instance
        e.play_sequence(seq)
        e.pause()
        settle(0.5)

        print("== headroom")
        c.expect(V.TOP_DB == 24 and abs(V.gain_of(24) - 15.8489) < 1e-3 and V.frac_of(24) == 1.0, f"levels reach +24 dB at the scale's top (gain {V.gain_of(24)})")
        run("audio.mixer")
        settle(0.5)
        mix = V.panel(sh)
        ticks = sys.modules[type(mix).__module__].FADER_TICKS if mix is not None else ()
        c.expect(ticks[:1] == (24,), f"the mixer's ticks start at +24 ({ticks})")
        host = sh.widgets.get(V.PANEL)
        boxes = host.findChildren(QtWidgets.QDoubleSpinBox) if host is not None else []
        c.expect(boxes and all(b.maximum() == 24 for b in boxes), f"its typed boxes take up to +24 ({[b.maximum() for b in boxes]})")

        print("== clip gain")
        got, ms = run("clip.gain", db=6, clips=[clip])
        g = e.object(clip)["props"].get(CLIP_GAIN)
        c.expect(g is not None and abs(g - 1.9953) < 1e-3 and ms < 30, f"+6 dB is a clip gain of about 2 ({g}, {ms:.0f} ms)")
        e.undo()
        c.expect(CLIP_GAIN not in e.object(clip)["props"], "one undo step")
        run("clip.gain", db=-3, clips=[clip])
        run("clip.gain", db=0, clips=[clip])
        c.expect(CLIP_GAIN not in e.object(clip)["props"], "0 takes it off")
        err = refused("clip.gain", db=30, clips=[clip])
        c.expect(err is not None and CLIP_GAIN not in e.object(clip)["props"], f"+30 dB is refused ({err})")

        print("== the waveforms' magnify")
        sound_ids = {t["id"] for t in tl.tracks if t["kind"] != "Video"}
        was_off = set(tl.tracks_off)
        tl.set_tracks_off(was_off | sound_ids)  # no sound track selected: every waveform
        settle(0.2)
        _, ms = run("audio.wave_taller")
        got = e.preferences(ZOOM).get(ZOOM)
        c.expect(got == 1.5 and ms < 30, f"taller: 1.5 times ({got}, {ms:.0f} ms)")
        run("audio.wave_shorter")
        c.expect(ZOOM not in e.preferences(ZOOM), "shorter: as they are, the preference taken off")
        err = refused("audio.wave_shorter")
        c.expect(err is not None, f"no shorter than as they are ({err})")
        err = refused("audio.wave_zoom", zoom=20)
        c.expect(err is not None and ZOOM not in e.preferences(ZOOM), f"20 is refused ({err})")
        a1 = next(t for t in tl.tracks if t["kind"] != "Video")

        def painted():
            img = tl.wave_tiles(a1["id"], 0, 0, 60, QtGui.QColor("#5a8a4a")).get(0)
            if img is None:
                return None
            arr = img.toImage().convertToFormat(QtGui.QImage.Format.Format_RGBA8888)
            px = np.frombuffer(arr.constBits(), np.uint8).reshape(arr.height(), arr.bytesPerLine())[:, :arr.width() * 4]
            return int((px[:, 3::4] > 0).sum())

        until(lambda: painted() is not None, 5)
        one = painted()
        run("audio.wave_zoom", zoom=4)
        until(lambda: tl.wave_zoom == 4)
        until(lambda: painted() is not None, 5)  # made off the interface's thread: here shortly
        four = painted()
        c.expect(tl.wave_zoom == 4 and one is not None and four is not None and four > one * 1.5,
                 f"the timeline's waveform is drawn taller at 4 ({one} pixels at 1, {four} at 4)")
        run("audio.wave_actual")
        until(lambda: tl.wave_zoom == 1)
        c.expect(ZOOM not in e.preferences(ZOOM) and tl.wave_zoom == 1, "Alt+0's command: as they are")

        print("== one clip's magnify")
        from editbrain_shell import waves as WV
        e.edit_source("overwrite", seq, clip, ["A1"], 100 * F, 48 * F, 2600 * F)
        settle(0.5)
        a1 = next(t for t in tl.tracks if t["kind"] != "Video")
        first, second = sorted(a1["items"], key=lambda it: it["start"])[:2]
        sh.focus("timeline")
        tl.set_tracks_off((was_off | sound_ids) - {a1["id"]})  # A1 alone selected
        e.seek_frame(int((first["start"] + first["dur"] // 2) // tl.frame_flicks()))
        until(lambda: first["start"] <= tl.playhead_flicks() < first["start"] + first["dur"], 3)
        zooms = lambda: e.view(seq).get(seq, {}).get(WV.ITEM_ZOOMS) or {}
        tracks_z = lambda: e.view(seq).get(seq, {}).get(WV.TRACK_ZOOMS) or {}
        from editbrain_shell import keyframes as KF
        is_t = lambda: KF.track_keys(next(t for t in tl.tracks if t["id"] == a1["id"]), tl.drawer_view())
        if not is_t():
            run("timeline.key_mode", track=a1["id"])
        run("audio.wave_taller")
        settle(0.2)
        c.expect(is_t() and tracks_z().get(str(a1["id"])) == 1.5 and tl.item_wave_zoom(first) == 1.5 and tl.item_wave_zoom(second) == 1.5 and ZOOM not in e.preferences(ZOOM),
                 f"T showing, A1 selected: Alt+= takes every clip on the track a step taller together ({tracks_z()}; {tl.item_wave_zoom(first)}, {tl.item_wave_zoom(second)})")
        run("audio.wave_shorter")
        settle(0.2)
        c.expect(not tracks_z() and tl.item_wave_zoom(second) == 1, f"and Alt+- back down together ({tracks_z()})")
        run("timeline.key_mode", track=a1["id"])
        settle(0.2)
        run("audio.wave_taller")
        run("audio.wave_taller")
        settle(0.2)
        c.expect(not is_t() and zooms().get(str(first["id"])) == 2 and tl.item_wave_zoom(first) == 2 and tl.item_wave_zoom(second) == 1,
                 f"C showing: the clip under the playhead alone, 2× after two steps; the other clip as it was ({zooms()})")
        run("audio.wave_actual")
        settle(0.2)
        c.expect(not zooms() and tl.item_wave_zoom(first) == 1, f"Alt+0 on C: the clip at the playhead back as loud as it is ({zooms()})")
        e.seek_frame(int((second["start"] + second["dur"] // 2) // tl.frame_flicks()))
        until(lambda: second["start"] <= tl.playhead_flicks() < second["start"] + second["dur"], 3)
        run("audio.wave_taller")
        settle(0.2)
        c.expect(zooms().get(str(second["id"])) == 1.5 and tl.item_wave_zoom(first) == 1,
                 f"the playhead moved to the next clip: Alt+= takes that one, not the first ({zooms()})")
        tl.set_tracks_off(was_off | sound_ids)
        run("audio.wave_taller")
        settle(0.2)
        c.expect(e.preferences(ZOOM).get(ZOOM) == 1.5 and tl.item_wave_zoom(second) == 1.5 and tl.item_wave_zoom(first) == 1.5,
                 f"no sound track selected: every waveform a step taller ({e.preferences(ZOOM).get(ZOOM)}, the clip's own {zooms()})")
        run("audio.wave_actual")
        settle(0.2)
        c.expect(ZOOM not in e.preferences(ZOOM) and not zooms() and not tracks_z() and tl.item_wave_zoom(first) == 1,
                 "Alt+0 with no sound track selected: every waveform as it is, each track's and clip's own forgotten")
        # A track's own, from its header's right-click: that track whatever is selected
        # or its header shows (the selectors are all off here, and A1 shows C).
        run("audio.wave_taller", track=a1["id"])
        run("audio.wave_taller", track=a1["id"])
        settle(0.2)
        c.expect(tracks_z().get(str(a1["id"])) == 2 and tl.item_wave_zoom(first) == 2 and ZOOM not in e.preferences(ZOOM),
                 f"Waveform scale on a track's header: that track's two steps taller, nothing else ({tracks_z()})")
        run("audio.wave_shorter", track=a1["id"])
        settle(0.2)
        c.expect(tracks_z().get(str(a1["id"])) == 1.5, f"shorter a step ({tracks_z()})")
        run("audio.wave_actual", track=a1["id"])
        settle(0.2)
        c.expect(not tracks_z() and tl.item_wave_zoom(first) == 1, f"and as loud as they are ({tracks_z()})")
        run("timeline.key_mode", track=a1["id"])
        tl.set_tracks_off(was_off)
        bound = {k: A.binding(sh.keymap, "timeline", k) for k in ("alt+=", "alt+-", "alt+0")}
        c.expect(bound == {"alt+=": "audio.wave_taller", "alt+-": "audio.wave_shorter", "alt+0": "audio.wave_actual"}, f"Alt+=, Alt+- and Alt+0 run them ({bound})")
    finally:
        if sh is not None:
            sh.quit()
        e.set_preference(ZOOM, remove=True)
        if LAYOUT in saved:
            e.set_preference(LAYOUT, saved[LAYOUT])
        else:
            e.set_preference(LAYOUT, remove=True)
        e.close_project()
    print(f"Gain check: {'PASS' if not c.failures else 'FAIL'}")
    sys.exit(1 if c.failures else 0)


if __name__ == "__main__":
    main()
