"""The record monitor's picture, the picture output makes (a still, ExportFrames, PNG) and
the source decoded on its own agree.

    .venv/bin/python python/output_match_check.py --dir /tmp/output-match

The captions check found the still and the monitor a mean of 34
codes apart on the shell check's camera file. Neither is wrong. That clip's grain
puts nearly every pixel's color outside 0 to 1 (-253 to 522 codes); the monitor's canvas
keeps such colors as they are (floats), a picture file can't, so the still has them
clipped. Compared clipped they agree, but 8-bit stills were up to 1.25 codes off: FFmpeg's
10 to 8 bit conversion truncates, so the engine now rounds them itself.

- The monitor's frame is the source frame (FFmpeg's Y'CbCr 4:2:2, made R'G'B' here by
  BT.709 limited range, chroma interpolated) within 0.1 codes on average, unclipped;
  waiting for originals changes nothing (no proxy in it).
- A PNG still of the same frame is the monitor's, clipped to 0 to 255, within 1/255.
"""

import argparse
import os
import subprocess
import sys
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
from editbrain.client import Engine  # noqa: E402
from m7_shell_check import SOURCE, Check, cut  # noqa: E402

FLICKS = 705600000
N = 30  # the sequence frame compared


def bt709(y, cb, cr):
    """Y'CbCr 4:2:2 (8-bit, limited range) to R'G'B' codes, chroma interpolated between
    its co-sited samples."""
    def wide(ch):
        o = np.repeat(ch, 2, 1)
        o[:, 1:-1:2] = (ch[:, :-1] + ch[:, 1:]) / 2
        return o
    Y = (y - 16) / 219
    Pb, Pr = (wide(cb) - 128) / 224, (wide(cr) - 128) / 224
    return np.stack([Y + 1.5748 * Pr, Y - 0.1873 * Pb - 0.4681 * Pr, Y + 1.8556 * Pb], axis=2) * 255


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--socket")
    a = ap.parse_args()
    os.makedirs(a.dir, exist_ok=True)
    c = Check()
    e = Engine(a.socket)
    seq, clip = cut(e, a.dir)
    tl = e.timeline(seq)
    it = next(t for t in tl["tracks"] if t["name"] == "V1")["items"][0]
    rate = tl.get("rate")
    num, den = (rate["num"], rate["den"]) if isinstance(rate, dict) else tuple(rate) if isinstance(rate, list) else (24000, 1001)
    F = FLICKS * den // num
    e.set_monitor("record")
    e.play_sequence(seq)
    e.pause()

    def shown(n, originals=True):
        e.seek_frame(n + 1)  # away, seen shown, then back: n already shown passed at once, read off n + 1 on its way
        t_away = time.time()
        while time.time() - t_away < 5 and e.status().pacer.shown_frame != n + 1:
            time.sleep(0.01)
        e.seek_frame(n)
        t0 = time.time()
        while time.time() - t0 < 5 and e.status().pacer.shown_frame != n:
            time.sleep(0.01)
        time.sleep(0.1)
        m = next(m for m in e.status().monitors if m.monitor == 1)
        W, H = m.canvas_width, m.canvas_height
        return np.frombuffer(e.read_pixels(0, 0, W, H, originals=originals), np.float32).reshape(H, W, 4)[..., :3].astype(np.float64) * 255, (W, H)

    as_shown, _ = shown(N, originals=False)
    mon, (W, H) = shown(N)

    print("== the monitor and the source")
    sf = (it["source_in"] + (N * F - it["start"])) // F
    raw = subprocess.run(["ffmpeg", "-loglevel", "error", "-i", SOURCE, "-vf", f"select=eq(n\\,{sf})", "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "yuv422p", "-"],
                         capture_output=True).stdout
    if len(raw) == W * H * 2:
        y = np.frombuffer(raw[:W * H], np.uint8).reshape(H, W).astype(np.float64)
        cb = np.frombuffer(raw[W * H:W * H * 3 // 2], np.uint8).reshape(H, W // 2).astype(np.float64)
        cr = np.frombuffer(raw[W * H * 3 // 2:], np.uint8).reshape(H, W // 2).astype(np.float64)
        truth = bt709(y, cb, cr)
        err = float(np.abs(truth - mon).mean())
        outside = float(((truth < 0) | (truth > 255)).any(axis=2).mean())
        c.expect(err <= 0.1 and float(np.abs(as_shown - mon).mean()) == 0.0,
                 f"the monitor's frame is the source frame, BT.709, unclipped (mean {err:.3f} codes; {outside:.1%} of this clip's pixels outside 0 to 1, "
                 f"{truth.min():.0f} to {truth.max():.0f}); no proxy in it")
    else:
        c.expect(False, f"the source frame {sf} decoded ({len(raw)} bytes)")

    print("== a still and the monitor")
    job = e.export_frames(sequence=seq, frames=[N], folder=a.dir, format="png", name="match")
    t0 = time.time()
    r = None
    while time.time() - t0 < 120:
        r = next((r for r in e.status().renders if r.id == job), None)
        if r and r.state in ("done", "failed", "cancelled"):
            break
        time.sleep(0.05)
    still = next((os.path.join(a.dir, f) for f in sorted(os.listdir(a.dir)) if f.startswith("match") and f.endswith(".png")), None)
    raw = subprocess.run(["ffmpeg", "-loglevel", "error", "-i", still, "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], capture_output=True).stdout if still else b""
    if len(raw) == W * H * 3:
        s = np.frombuffer(raw, np.uint8).reshape(H, W, 3).astype(np.float64)
        d = np.abs(s - np.clip(mon, 0, 255))
        c.expect(d.max() <= 1.0 + 1e-3, f"the PNG still is the monitor's picture clipped to what a file holds, within 1/255 (worst {d.max():.3f}, mean {d.mean():.3f} codes)")
    else:
        c.expect(False, f"the still saved at {W}x{H} ({still}; {r and r.state} {r and r.note})")
    print(f"Output match check: {'FAIL' if c.failures else 'PASS'}")
    return 1 if c.failures else 0


if __name__ == "__main__":
    sys.exit(main())
