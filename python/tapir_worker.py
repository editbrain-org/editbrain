"""The learned point tracker (docs/tracking-particles-spec.md, step 10): DeepMind's
BootsTAPIR (tapnet's PyTorch model, Apache-2.0, in its own venv:
scripts/tracker_setup.sh) following a point through the whole range at once, so it
carries on through a hand passing in front, motion blur, a change of light, where the
pattern tracker loses it. The engine runs it as a pass ("learned"), as pass_worker.py's:

    in:  {"kind": "learned", "path", "from", "to", "params": {"x", "y" (where the point
          is on the first frame; else the start sample's), "offset" [dx, dy], "size" the
          side the frames are read at for the model (256, square, as the model is set up:
          512 or the picture's own shape threw it off by tens of pixels), "chunk"
          frames at a time (120)}, "start": [frame, x, y, ...] or null}
    out: {"total": n}, {"frame": f, "s": [x, y, confidence]} for each frame (x, y
         fractions of the picture; confidence how sure it is that the point is seen
         there, 0 while it is hidden), {"done": true}; {"error"} if it can't go on.

A long range goes a chunk at a time, each starting where the last ended (on its last
frame the point was seen). The model reads the frames small (256 square), so on each frame
it sees the point its place is refined at the picture's full size, as the pattern
tracker does: the point's pattern on the first frame looked for close round where the
model puts it (normalized cross-correlation, to a fraction of a pixel); where it doesn't
match well (turned, grown, half hidden), the model's place stands ("refine": false
leaves it at that).
"""

import json
import os
import sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "editbrain_api"))
from editbrain import runtime  # noqa: E402  (the standard library only: a tool's environment has no more)
from editbrain import text as TX  # noqa: E402  (the standard library only)


def say(**kw):
    sys.stdout.write(json.dumps(kw) + "\n")
    sys.stdout.flush()


def model_path():
    home = os.environ.get("EDITBRAIN_TRACKER") or os.path.join(runtime.data_home(), "editbrain", "tracker")
    return os.path.join(home, "models", "bootstapir_checkpoint_v2.pt")


def main():
    TX.set_language(os.environ.get("EDITBRAIN_LANGUAGE"))  # the engine's, which started this (docs/text.md)
    job = json.loads(sys.stdin.readline())
    import cv2
    import numpy as np
    import torch
    import torch.nn.functional as F
    from tapnet.torch import tapir_model
    p = job.get("params") or {}
    a, b = int(job["from"]), int(job["to"])
    step = 1 if b >= a else -1
    todo = list(range(a, b + step, step))
    side = int(p.get("size", 256))
    chunk = max(8, int(p.get("chunk", 120)))
    start = job.get("start")
    off = p.get("offset") or [0.0, 0.0]
    x, y = (float(p["x"]), float(p["y"])) if "x" in p else (start[1], start[2]) if start else (0.5, 0.5)
    x, y = x - off[0], y - off[1]  # the stand-in followed, the point written beside it
    cap = cv2.VideoCapture(job["path"])
    if not cap.isOpened():
        say(error=f"couldn't open {job['path']}")
        return
    dev = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    model = tapir_model.TAPIR(pyramid_level=1)
    model.load_state_dict(torch.load(model_path(), map_location="cpu"))
    model = model.to(dev).eval()
    torch.set_grad_enabled(False)
    say(total=len(todo))
    frames, grey = {}, {}  # the model's frames, and the full-size gray ones refined in
    base, said = 0, -1  # the chunk's first frame (an index into todo), the last frame said
    W, H = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)), int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    refine = p.get("refine", True)
    half = max(4, int(float(p.get("pattern", 0.05)) * H / 2))
    reach = half + max(4, int(round(1.5 * max(W, H) / side)))  # a model's pixel and a half round
    pattern = [None]

    def read(f):
        if f not in frames:
            if cap.get(cv2.CAP_PROP_POS_FRAMES) != f:
                cap.set(cv2.CAP_PROP_POS_FRAMES, f)
            ok, img = cap.read()
            if not ok:
                return None
            frames[f] = cv2.resize(cv2.cvtColor(img, cv2.COLOR_BGR2RGB), (side, side), interpolation=cv2.INTER_AREA)
            if refine:
                grey[f] = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY).astype(np.float32)
        return frames[f]

    def refined(f, ex, ey):
        """(x, y) in the picture's pixels: the pattern found near (ex, ey) on frame f, or
        None where it doesn't match well."""
        g = grey.get(f)
        if g is None or pattern[0] is None:
            return None
        cx, cy = int(round(ex)), int(round(ey))
        x0, y0, x1, y1 = cx - reach, cy - reach, cx + reach + 1, cy + reach + 1
        if x0 < 0 or y0 < 0 or x1 > W or y1 > H:
            return None
        r = cv2.matchTemplate(g[y0:y1, x0:x1], pattern[0], cv2.TM_CCOEFF_NORMED)
        _, score, _, (px, py) = cv2.minMaxLoc(r)
        if score < 0.8 or not (0 < px < r.shape[1] - 1 and 0 < py < r.shape[0] - 1):
            return None

        def para(a, b, c):
            d = a - 2 * b + c
            return 0.0 if d == 0 else 0.5 * (a - c) / d
        sx = para(r[py, px - 1], r[py, px], r[py, px + 1])
        sy = para(r[py - 1, px], r[py, px], r[py + 1, px])
        return x0 + px + half + sx, y0 + py + half + sy
    while said < len(todo) - 1:
        part = todo[base:base + chunk]
        for f in sorted(part):  # in file order, read on
            if read(f) is None:
                say(error=TX.tr("couldn't read frame {frame}", frame=f))
                return
        if refine and pattern[0] is None:
            # The point's pattern, on the first frame, where it was put.
            g0, px0, py0 = grey[part[0]], int(round(x * W)), int(round(y * H))
            if half <= px0 < W - half and half <= py0 < H - half:
                pattern[0] = g0[py0 - half:py0 + half + 1, px0 - half:px0 + half + 1].copy()
        video = torch.from_numpy(np.stack([frames[f] for f in part])).to(dev).float()[None] / 255 * 2 - 1
        # The point asked of the model on the chunk's first frame: (t, y, x) in its pixels.
        q = torch.tensor([[[0.0, y * side, x * side]]], device=dev)  # tapnet's pixels: the picture's corner 0, its far edge `side`
        out = model(video, q)
        tr = out["tracks"][0, 0].cpu().numpy()  # [frames, 2]: x, y in the model's pixels
        seen = ((1 - F.sigmoid(out["occlusion"][0, 0])) * (1 - F.sigmoid(out["expected_dist"][0, 0]))).cpu().numpy()
        for k in range(len(part)):
            if base + k <= said:
                continue  # said by the chunk before
            fx, fy = tr[k, 0] / side, tr[k, 1] / side
            if refine and seen[k] > 0.5:
                there = refined(part[k], fx * W, fy * H)  # in pixels as the pattern tracker counts them
                if there is not None:
                    fx, fy = there[0] / W, there[1] / H
            say(frame=part[k], s=[round(float(fx) + off[0], 6), round(float(fy) + off[1], 6), round(float(seen[k]), 4)])
        said = base + len(part) - 1
        if said >= len(todo) - 1:
            break
        # The next chunk starts on this one's last frame where the point was seen (past
        # its first, so it always goes on), from where it was there.
        vis = [k for k in range(1, len(part)) if seen[k] > 0.5]
        k = vis[-1] if vis else len(part) - 1
        x, y = tr[k, 0] / side, tr[k, 1] / side
        base += k
        for f in list(frames):
            if f not in todo[base:base + chunk]:
                del frames[f]
                grey.pop(f, None)
    say(done=True)


if __name__ == "__main__":
    try:
        main()
    except Exception as e:  # noqa: BLE001
        say(error=f"{type(e).__name__}: {e}")
