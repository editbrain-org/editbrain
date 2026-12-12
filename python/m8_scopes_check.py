"""Scopes of the record monitor's picture, presented by the engine into the client's
windows (SetScopes), and following its corrections.

    .venv/bin/python python/m8_scopes_check.py --dir /tmp/m8sc

A picture made here, gray at 25% on the left half and 75% on the right (luma codes 71
and 180), ingested and cut into a 640x360 sequence playing on the record monitor. Four
windows (Tk frames) are given to SetScopes, one per scope, and read back from X:
- Status says the four windows and their scopes.
- The waveform has its traces at 25% and 75%, the parade the same in each of its three
  panels, the histogram bars there; the vectorscope's light is at its center (gray).
- The item's gain at 0.8 moves the waveform's traces to 20% and 60%; warmer, the
  vectorscope's light leaves the center: the scopes show the corrected picture.
- Playing, the scopes keep up (20 or more samples a second) and the record monitor
  misses no refresh; each sample is worked out and drawn within 15 ms (up to twice that on a machine of fewer than 16 threads).
- In an ACES project the scopes measure the picture as the monitors show it, or the
  working values (ACEScct) when asked.
- An empty list lets go of every window, and status says none.
- Refused: an unknown scope, window 0.
"""

import argparse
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
from editbrain.client import Engine, EngineError, test_media  # noqa: E402
from m8_colour_check import Check  # noqa: E402
from m8_titles_check import capture  # noqa: E402

LIBRARIES = test_media("m8s")
FLICKS = 705_600_000
RATE = (24, 1)
F = FLICKS // 24
CANVAS = (640, 360)
SIZES = {"waveform": (400, 241), "parade": (412, 241), "vectorscope": (241, 241), "histogram": (400, 150)}
# Waveforms run -10% to 110% down their height.
RANGE = (-0.1, 1.1)


def make(path):
    geq = "geq=lum='if(lt(X,W/2),71,180)':cb=128:cr=128"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "nullsrc=s=640x360:r=24", "-t", "2",
                    "-vf", f"format=yuv422p,{geq},setparams=range=tv:color_primaries=bt709:color_trc=bt709:colorspace=bt709",
                    "-c:v", "libx264", "-qp", "0", "-pix_fmt", "yuv422p",
                    "-color_primaries", "bt709", "-color_trc", "bt709", "-colorspace", "bt709", path], check=True)


def levels(img, channel=1, x0=0, x1=None):
    """The levels (0 to 1) of a waveform panel's lit rows: where its trace's color
    (`channel` above the others) is, not the gray graticule."""
    h = img.shape[0]
    p = img[:, x0:x1]
    others = [k for k in range(3) if k != channel]
    tint = (p[..., channel] - p[..., others].mean(axis=-1)).mean(axis=1)
    lit = np.where(tint > tint.max() * 0.5)[0]
    groups = np.split(lit, np.where(np.diff(lit) > 2)[0] + 1)
    return sorted(round(float(RANGE[1] - g.mean() / (h - 1) * (RANGE[1] - RANGE[0])), 3) for g in groups if len(g))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--socket")
    a = ap.parse_args()
    c = Check()
    e = Engine(a.socket)
    os.makedirs(a.dir, exist_ok=True)
    src = os.path.join(a.dir, "greys.mov")
    if not os.path.isfile(src):
        make(src)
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
        c.expect(j.state == "done", f"the picture ingested ({j.state}: {j.note})")
        e.close_project()
        path = os.path.join(a.dir, "scopes.ebp")
        for ext in ("", "-wal", "-shm"):
            if os.path.exists(path + ext):
                os.remove(path + ext)
        shutil.rmtree(os.path.splitext(path)[0] + " Bins", ignore_errors=True)
        e.open_project(path)
        clip = e.add_clip("greys", j.key)
        seq = e.add_sequence("scopes", RATE, size=CANVAS)
        e.add_track(seq, "video", "V1")
        item = e.edit_source("overwrite", seq, clip, ["V1"], 0, 48 * F, 0)["placed"][0]["item"]
        e.set_monitor("record")
        e.play_sequence(seq, size=CANVAS)
        e.seek_frame(10)

        if sys.platform == "darwin":
            # Views showing through viewers, read back from their surfaces; a view is
            # whole points, two pixels each on this screen, so the odd sizes are one more.
            from check_media import MacWindows
            root = MacWindows(e, "m8 scopes check")
            for kind, (w, h) in SIZES.items():
                SIZES[kind] = (w + w % 2, h + h % 2)
            windows = {kind: root.scope(root.add(w, h)) for kind, (w, h) in SIZES.items()}
        else:
            root = tkinter.Tk()
            root.title("m8 scopes check")
            frames = {}
            for kind, (w, h) in SIZES.items():
                f = tkinter.Frame(root, width=w, height=h, background="")
                f.pack(side="left", anchor="n", padx=2)
                frames[kind] = f
            root.update()
            windows = {kind: f.winfo_id() for kind, f in frames.items()}

        def settle(secs=0.4):
            t0 = time.time()
            while time.time() - t0 < secs:
                root.update()
                time.sleep(0.02)

        print("== shown")
        e.set_scopes([(windows[k], k) for k in SIZES])
        settle()
        sc = e.status().scopes
        c.expect(sorted((w.window, w.kind) for w in sc.windows) == sorted((windows[k], k) for k in SIZES), f"status says the four windows ({len(sc.windows)})")
        grab = {k: capture(windows[k]) for k in SIZES}
        c.expect(all(grab[k].shape[:2] == (SIZES[k][1], SIZES[k][0]) for k in SIZES), "each drawn to its window's size")
        wf = levels(grab["waveform"])
        c.expect(len(wf) == 2 and abs(wf[0] - 0.25) < 0.012 and abs(wf[1] - 0.75) < 0.012, f"the waveform's traces at 25% and 75% ({wf})")
        pw = (SIZES["parade"][0] - 12) // 3
        panels = [levels(grab["parade"], k, k * (pw + 6), k * (pw + 6) + pw) for k in range(3)]
        c.expect(all(len(p) == 2 and abs(p[0] - 0.25) < 0.012 and abs(p[1] - 0.75) < 0.012 for p in panels), f"the parade's, in each of R, G and B ({panels})")
        hist = grab["histogram"]
        tall = hist[-3].mean(axis=1)
        lit = np.where(tall > 0.5)[0] / (hist.shape[1] - 1)
        c.expect(len(lit) > 0 and all(min(abs(x - 0.25), abs(x - 0.75)) < 0.02 for x in lit), f"the histogram's bars at 25% and 75% only ({sorted(set(np.round(lit, 2)))})")
        vs = grab["vectorscope"]
        mid = vs.shape[0] // 2
        centre = float(vs[mid - 1:mid + 2, mid - 1:mid + 2].mean(axis=2).max())
        c.expect(centre > 0.6, f"the vectorscope's light at its center ({centre:.2f})")

        print("== corrected")
        e.set_correction(item, {"gain": [0.8] * 3})
        settle()
        wf = levels(capture(windows["waveform"]))
        c.expect(len(wf) == 2 and abs(wf[0] - 0.2) < 0.012 and abs(wf[1] - 0.6) < 0.012, f"gain 0.8: the waveform's traces at 20% and 60% ({wf})")
        e.set_correction(item, {"temperature": 1.0})
        settle()
        vs = capture(windows["vectorscope"])
        lum = vs.mean(axis=2)
        lum[mid - 2:mid + 3, :] = 0
        lum[:, mid - 2:mid + 3] = 0
        y, x = np.unravel_index(np.argmax(lum), lum.shape)
        c.expect(vs[mid - 1:mid + 2, mid - 1:mid + 2].mean(axis=2).max() < 0.3 and (x - mid) ** 2 + (y - mid) ** 2 > 16,
                 f"warmer: the light leaves the center (brightest at {x - mid}, {mid - y})")
        e.set_correction(item, {}, replace=True)

        print("== in ACES")
        e.set_color_management("aces")
        settle()
        wf = levels(capture(windows["waveform"]))
        c.expect(len(wf) == 2 and abs(wf[0] - 0.25) < 0.012 and abs(wf[1] - 0.75) < 0.012, f"in an ACES project the scopes measure the picture as shown: 25% and 75% still ({wf})")
        e.set_scopes([(windows[k], k) for k in SIZES], values="working")
        settle()
        wf = levels(capture(windows["waveform"]))
        px = np.frombuffer(e.read_pixels(0, 0, *CANVAS, originals=True), np.float32).reshape(CANVAS[1], CANVAS[0], 4)
        held = [float(px[:, :CANVAS[0] // 2 - 8, 1].mean()), float(px[:, CANVAS[0] // 2 + 8:, 1].mean())]
        c.expect(len(wf) == 2 and all(abs(w - h) < 0.012 for w, h in zip(wf, held)) and abs(held[0] - 0.25) > 0.03,
                 f"asked for the working values, they measure what the canvas holds, ACEScct ({wf}, the canvas {[round(h, 3) for h in held]})")
        try:
            e.set_scopes([(windows["waveform"], "waveform")], values="linear")
            c.expect(False, "values other than shown and working are refused")
        except EngineError as ex:
            c.expect(True, f"values other than shown and working are refused ({ex})")
        e.undo()
        e.set_scopes([(windows[k], k) for k in SIZES])
        settle()
        wf = levels(capture(windows["waveform"]))
        c.expect(len(wf) == 2 and abs(wf[0] - 0.25) < 0.012 and abs(wf[1] - 0.75) < 0.012, f"ACES undone, the traces are where they were ({wf})")

        print("== playing")
        e.reset_stats()
        f0 = e.status().scopes.frames
        e.seek_frame(0)
        e.play()
        settle(1.5)
        st = e.status()
        e.pause()
        rate = (st.scopes.frames - f0) / 1.5
        c.expect(rate >= 20, f"the scopes keep up while playing ({rate:.0f} samples a second, {st.frame} frames played)")
        c.expect(st.render.missed_vsyncs == 0, f"and the record monitor misses no refresh ({st.render.missed_vsyncs})")
        # 15 ms on a machine of 16 threads or more: with fewer, the four scopes' threads
        # share them with the playback they are drawn beside, and a sample gets as much
        # longer, up to twice.
        limit = 15 * min(2.0, max(1.0, 16 / (os.cpu_count() or 16)))
        c.expect(st.scopes.max_us < limit * 1000, f"each sample worked out and drawn within {limit:.0f} ms (at most {st.scopes.max_us / 1000:.1f} ms)")

        print("== let go")
        e.set_scopes([])
        c.expect(len(e.status().scopes.windows) == 0, "an empty list lets go of every window")

        print("== refused")
        for bad, ws in (("an unknown scope", [(windows["waveform"], "rgb")]), ("window 0", [(0, "waveform")])):
            try:
                e.set_scopes(ws)
                c.expect(False, f"{bad} is refused")
            except EngineError as err:
                c.expect(True, f"{bad} is refused ({err})")
    finally:
        try:
            e.set_scopes([])
        except EngineError:
            pass
        if root is not None:
            root.destroy()
        e.close_project()
    print(f"m8 scopes check: {'PASS' if not c.fails else 'FAIL'} ({len(c.fails)} failed)")
    return 1 if c.fails else 0


if __name__ == "__main__":
    sys.exit(main())
