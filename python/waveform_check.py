"""The source monitor's waveform (SetMonitorWaveform), in its window only.

    .venv/bin/python python/waveform_check.py --dir /tmp/wave

A gray 10 s clip at 24 fps with two sound tracks, made here: A1 silent for 5 s then a
loud tone, A2 silent throughout. Shown in a window of its own on the source monitor:
with no waveform the window is the canvas. Turned on (4 s across, 30% high), the bottom
of the picture darkens, a lane a track, a playhead at the middle; at 2.5 s A1's lane is
quiet across; at 5 s it is loud right of the playhead only; stepped on a second the loud
part moves left with it; A2's lane stays quiet. Status says how it is set; the canvas
(ReadPixels) has none of it; odd times and heights are refused; hidden, the window is the
canvas again. Each answer within 20 ms. A clip gain of -12 dB (editbrain.clip_gain)
quietens the loud part's lane and the clip's GetWaveform to a quarter, and so a sequence
track it is cut into; the waveforms' magnify (audio.wave_zoom) at 4 draws it loud again,
a magnify of 20 refused.
"""

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
import tkinter

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
from check_media import fresh_library  # noqa: E402
from editbrain.client import Engine, test_media  # noqa: E402
from m7_shell_check import Check  # noqa: E402
from m8_titles_check import capture  # noqa: E402

LIBRARIES = test_media("wave")
CANVAS = (640, 360)
FPS = 24


def make_source(d):
    path = os.path.join(d, "talk.mov")
    if not os.path.exists(path):
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"color=c=0x808080:s={CANVAS[0]}x{CANVAS[1]}:r={FPS}:d=10",
                        "-f", "lavfi", "-i", "aevalsrc='if(gte(t,5),0.8*sin(2*PI*220*t),0)':s=48000:d=10",
                        "-f", "lavfi", "-i", "anullsrc=r=48000:cl=mono:d=10", "-t", "10",
                        "-map", "0:v", "-map", "1:a", "-map", "2:a", "-c:v", "prores_ks", "-profile:v", "1", "-c:a", "pcm_s24le", path], check=True)
    return path


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--socket")
    a = ap.parse_args()
    os.makedirs(a.dir, exist_ok=True)
    c = Check()
    e = Engine(a.socket)
    src = make_source(a.dir)
    library = fresh_library(LIBRARIES)
    root = None
    try:
        jobs = e.ingest(library, [src])
        t0 = time.time()
        while time.time() - t0 < 300:
            j = next((j for j in e.status().ingest if j.library == jobs[0]["library"] and j.job == jobs[0]["job"]), None)
            if j and j.state in ("done", "rejected", "failed"):
                break
            time.sleep(0.2)
        c.expect(j.state == "done", f"the clip is ingested ({j.state} {j.error if hasattr(j, 'error') else ''})")
        e.close_project()
        path = os.path.join(a.dir, "wave.ebp")
        for ext in ("", "-wal", "-shm"):
            if os.path.exists(path + ext):
                os.remove(path + ext)
        shutil.rmtree(os.path.splitext(path)[0] + " Bins", ignore_errors=True)
        e.open_project(path)
        clip = e.add_clip("talk", j.key)
        e.set_monitor("source")
        e.set_monitor_waveform("source", on=False)
        e.play_clip(clip, size=CANVAS)
        e.pause()

        if sys.platform == "darwin":
            # A view showing through a viewer, its picture read back from its surface.
            from check_media import MacWindows
            root = MacWindows(e, "waveform check")
            window = root.monitor(root.add(*CANVAS), "source")
        else:
            root = tkinter.Tk()
            root.title("waveform check")
            frame = tkinter.Frame(root, width=CANVAS[0], height=CANVAS[1], background="")
            frame.pack()
            root.update()
            window = frame.winfo_id()
            e.show_in(window, monitor="source")
        t0 = time.time()
        while time.time() - t0 < 5 and e.status().viewer.window != window:
            root.update()
            time.sleep(0.02)

        def grab():
            for _ in range(10):
                root.update()
                time.sleep(0.02)
            return capture(window)

        def show(n):
            e.seek_frame(n)
            t0 = time.time()
            while time.time() - t0 < 5 and e.status().pacer.shown_frame != n:
                time.sleep(0.01)
            px = np.frombuffer(e.read_pixels(0, 0, *CANVAS), np.float32).reshape(CANVAS[1], CANVAS[0], 4)
            return px[..., :3].copy()

        def grab_at(n):
            show(n)
            return grab()

        def until_loud(test, secs=5):
            t0 = time.time()
            while time.time() - t0 < secs:
                if test():
                    return True
            return False

        def source():
            return next(m for m in e.status().monitors if m.monitor == 2)

        print("== no waveform")
        canvas = show(60)
        plain = grab()
        c.expect(plain.shape == (CANVAS[1], CANVAS[0], 3) and np.abs(plain - plain[0, 0]).max() < 0.02, f"the window is the gray picture ({plain.shape})")
        c.expect(json.loads(source().waveform_json or "{}").get("on") is False, f"status says it is off ({source().waveform_json})")

        print("== shown")
        t0 = time.perf_counter()
        e.set_monitor_waveform("source", on=True, seconds=4, height=0.3)
        ms = (time.perf_counter() - t0) * 1e3
        c.expect(ms < 20, f"SetMonitorWaveform answers in {ms:.1f} ms")
        c.expect(json.loads(source().waveform_json) == {"on": True, "seconds": 4.0, "height": 0.3}, f"status says how ({source().waveform_json})")
        top = int(CANVAS[1] * 0.7)
        lane = (CANVAS[1] - top) // 2
        mid1, mid2 = top + lane // 2, top + lane + lane // 2

        def green(img, y0, y1, x0, x1):
            """The share of a box's pixels the wave's green."""
            box = img[y0:y1, x0:x1]
            return float(((box[..., 1] > box[..., 0] + 0.15) & (box[..., 1] > box[..., 2] + 0.1)).mean())

        def loud(img, mid, x0, x1):
            """The share of a lane's box, a third of its height above its middle, that is wave."""
            return green(img, mid - lane // 3, mid - lane // 6, x0, x1)

        quarter, three = (CANVAS[0] // 8, CANVAS[0] * 3 // 8), (CANVAS[0] * 5 // 8, CANVAS[0] * 7 // 8)
        ok = False
        t0 = time.time()
        while time.time() - t0 < 5 and not ok:  # peaks may still be being made
            show(120)
            at5 = grab()
            ok = loud(at5, mid1, *three) > 0.8
        at2 = None
        show(60)
        at2 = grab()
        c.expect(at2[5:top - 5].mean() > 0.4 and at2[top + 3:, 5:20].mean() < at2[5:top - 5].mean() - 0.1,
                 f"the bottom 30% darkens ({at2[top + 3:, 5:20].mean():.3f} under {at2[5:top - 5].mean():.3f})")
        c.expect(loud(at2, mid1, 0, CANVAS[0]) < 0.05 and green(at2, mid1 - 1, mid1 + 2, *three) > 0.25,
                 f"at 2.5 s A1's lane is quiet across, a line at its middle ({loud(at2, mid1, 0, CANVAS[0]):.2f})")
        c.expect(loud(at5, mid1, *three) > 0.8 and loud(at5, mid1, *quarter) < 0.05,
                 f"at 5 s it is loud right of the playhead only (right {loud(at5, mid1, *three):.2f}, left {loud(at5, mid1, *quarter):.2f})")
        red = at5[top + 5:, CANVAS[0] // 2 - 1:CANVAS[0] // 2 + 1]
        c.expect(float((red[..., 0] > 0.6).mean()) > 0.8, "a playhead at the middle")
        show(144)
        at6 = grab()
        left = CANVAS[0] // 2 - CANVAS[0] // 4  # a second left of the playhead: 4 s across
        c.expect(loud(at6, mid1, left + 10, CANVAS[0] // 2 - 10) > 0.8 and loud(at6, mid1, 5, left - 10) < 0.05,
                 f"a second on, the loud part starts a quarter of the way in ({loud(at6, mid1, left + 10, CANVAS[0] // 2 - 10):.2f}, before it {loud(at6, mid1, 5, left - 10):.2f})")
        c.expect(loud(at6, mid2, 0, CANVAS[0]) < 0.05, f"A2's lane stays quiet ({loud(at6, mid2, 0, CANVAS[0]):.2f})")
        same = np.abs(show(144) - canvas).max()
        c.expect(same < 1e-6, f"the canvas has none of it (off by {same})")

        print("== clip gain and magnify")
        e.set_property(clip, "editbrain.clip_gain", 0.25)
        quiet = until_loud(lambda: loud(grab_at(120), mid1, *three) < 0.05)
        c.expect(quiet, f"a clip gain of -12 dB quietens its lane ({loud(grab_at(120), mid1, *three):.2f})")
        F = 705_600_000
        w = e.waveform(5 * F, 6 * F, 50, clip=clip, clip_track="A1")
        top_ = max(max(abs(v) for v in w.max), max(abs(v) for v in w.min))
        c.expect(0.17 < top_ < 0.23, f"and the clip's waveform is a quarter of 0.8 ({top_:.3f})")
        seq = e.add_sequence("gain", (FPS, 1))
        a1 = e.add_track(seq, "audio", "A1")
        e.edit_source("overwrite", seq, clip, ["A1"], 0, 10 * F, 0)
        w = e.waveform(5 * F, 6 * F, 50, track=a1)
        top_ = max(max(abs(v) for v in w.max), max(abs(v) for v in w.min))
        c.expect(0.17 < top_ < 0.23, f"a sequence track it is cut into too ({top_:.3f})")
        e.play_clip(clip, size=CANVAS)
        e.pause()
        e.set_preference("audio.wave_zoom", 4)
        big = until_loud(lambda: loud(grab_at(120), mid1, *three) > 0.8)
        c.expect(big, f"magnified 4 times, it draws loud again ({loud(grab_at(120), mid1, *three):.2f})")
        try:
            e.set_preference("audio.wave_zoom", 20)
            c.expect(False, "a magnify of 20 is refused")
        except RuntimeError as err:
            c.expect(True, f"a magnify of 20 is refused ({err})")
        e.set_preference("audio.wave_zoom", remove=True)
        e.set_property(clip, "editbrain.clip_gain", remove=True)
        e.set_monitor_waveform("source", on=True, seconds=4, height=0.3)

        print("== refused")
        for kw in (dict(seconds=0.2), dict(seconds=900), dict(height=0.05), dict(height=0.9)):
            try:
                e.set_monitor_waveform("source", **kw)
                c.expect(False, f"{kw} is refused")
            except RuntimeError as err:
                c.expect(True, f"{kw} is refused ({err})")
        c.expect(json.loads(source().waveform_json) == {"on": True, "seconds": 4.0, "height": 0.3}, "and nothing changed")
        e.set_monitor_waveform("source", on=True, seconds=1)
        c.expect(json.loads(source().waveform_json)["height"] == 0.3, "a time alone keeps the height")

        print("== hidden")
        e.set_monitor_waveform("source", on=False)
        gone = grab()
        c.expect(np.abs(gone - plain).max() < 0.02, f"the window is the canvas again (off by {np.abs(gone - plain).max():.3f})")
    finally:
        e.set_monitor_waveform("source", on=False, seconds=8, height=0.3)
        if root is not None:
            if sys.platform != "darwin":  # (there, destroy() lets go)
                e.show_in(0, monitor="source")
            root.destroy()
        e.close_project()
        e.set_monitor("record")  # as the checks after it expect
        shutil.rmtree(library, ignore_errors=True)
    print(f"Waveform check: {'PASS' if not c.failures else 'FAIL'}")
    sys.exit(1 if c.failures else 0)


if __name__ == "__main__":
    main()
