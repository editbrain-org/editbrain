"""Optical flow for speed changes (python/flow_worker.py, docs/speed-spec.md step 5),
held to the frames it should have made.

    .venv/bin/python python/flow_check.py --dir /tmp/flow

A moving picture made at 50 fps, every other frame kept as a 25 fps clip; the frames left
out are made again halfway between the kept ones, by RIFE and by FILM, and compared with
the real ones: both nearer them than a blend of the two either side (the next best way,
step 4's), by a clear margin, and a frame on one of the clip's own comes out as it went in.
Also says how long a 1080p frame takes. Skipped (said, not failed) where scripts/flow_setup.sh
hasn't been run.
"""

import argparse
import json
import os
import shutil
import subprocess
import sys
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
W, H = 1920, 1080


def home():
    sys.path.insert(0, os.path.join(HERE, "editbrain_api"))
    from editbrain import runtime
    return os.environ.get("EDITBRAIN_FLOW") or os.path.join(runtime.data_home(), "editbrain", "flow")


def frames(path, w=W, h=H):
    """Its frames as 8-bit RGB: a 1080p frame is 6 MB so, 50 MB as doubles (the check
    held 5.9 GB when it kept them so)."""
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", path, "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.uint8).reshape(-1, h, w, 3)


def psnr(a, b):
    """Two frames compared, made floats only for the comparison."""
    d = np.asarray(a, np.float32) - np.asarray(b, np.float32)
    mse = float(np.mean(d * d, dtype=np.float64))
    return 99.0 if mse == 0 else 10 * np.log10(255 ** 2 / mse)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    a = ap.parse_args()
    py = os.path.join(home(), "venv", *(("Scripts", "python.exe") if os.name == "nt" else ("bin", "python")))
    if not os.path.exists(py) or not os.path.exists(os.path.join(home(), "models", "rife425", "flownet.pkl")):
        print("Flow check: SKIPPED (scripts/flow_setup.sh not run)")
        return 0
    fails = []

    def expect(ok, what):
        print(f"  {'ok' if ok else 'FAIL'}: {what}", flush=True)
        if not ok:
            fails.append(what)

    d = os.path.abspath(a.dir)
    shutil.rmtree(d, ignore_errors=True)
    os.makedirs(d)
    full, half = os.path.join(d, "full50.mov"), os.path.join(d, "half25.mov")
    # A moving test picture (things sliding and turning at different speeds), 1 s at 50 fps.
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"testsrc2=s={W}x{H}:r=50:d=1.2", "-c:v", "dnxhd", "-profile:v", "dnxhr_hqx",
                    "-pix_fmt", "yuv422p10le", full], check=True)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", full, "-vf", "select='not(mod(n\\,2))',setpts=N/(25*TB)", "-r", "25",
                    "-c:v", "dnxhd", "-profile:v", "dnxhr_hqx", "-pix_fmt", "yuv422p10le", half], check=True)
    real = frames(full)
    kept = frames(half)
    print(f"== {len(kept)} frames kept of {len(real)}")
    n = 10
    at = [k + 0.5 for k in range(4, 4 + n)] + [14.0]  # halfway between kept frames 4..14, then a kept one
    truth = [real[2 * k + 1].copy() for k in range(4, 4 + n)]
    del real  # only the frames left out are compared with
    base = float(np.mean([psnr((kept[k].astype(np.float32) + kept[k + 1]) / 2, t) for k, t in zip(range(4, 4 + n), truth)]))
    print(f"  blended frames (step 4): {base:.1f} dB from the real ones")
    for method in ("rife", "film"):
        out = os.path.join(d, f"{method}.mov")
        t0 = time.time()
        r = subprocess.run([py, os.path.join(HERE, "flow_worker.py")], input=json.dumps({"path": half, "at": at, "out": out, "rate": [25, 1], "method": method}) + "\n",
                           capture_output=True, text=True, timeout=600)
        took = time.time() - t0
        said = [json.loads(line) for line in r.stdout.splitlines() if line.startswith("{")]
        err = [s["error"] for s in said if "error" in s]
        expect(not err and os.path.exists(out), f"{method}: made its file ({err or os.path.basename(out)}, {took:.1f} s for {len(at)} frames with loading)")
        if err or not os.path.exists(out):
            print(r.stderr[-2000:])
            continue
        made = frames(out)
        got = float(np.mean([psnr(m, t) for m, t in zip(made[:n], truth)]))
        expect(len(made) == len(at), f"{method}: one frame for each place ({len(made)})")
        expect(got > base + 3, f"{method}: {got:.1f} dB from the real frames, {got - base:.1f} dB nearer than blending")
        same = psnr(made[n], kept[14])
        expect(same > 40, f"{method}: a place on a kept frame is that frame ({same:.1f} dB)")
    print(f"Flow check: {'FAIL' if fails else 'PASS'}")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
