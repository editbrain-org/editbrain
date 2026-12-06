"""The matte pipeline (docs/compositing-audio-spec.md, step 4): an item's matte stack, its
sources combined on the GPU as the CPU reference (media::matte::MatteStack::cover) says.

    .venv/bin/python python/matte_check.py --dir /tmp/matte

The shell check's sequence (the camera file, two pieces on V1), in the record monitor:
- Shapes combined every way (intersect, union, subtract, replace; inverted; feathered;
  part opacity) keep what the reference says: the item's matte (ReadPixels with
  matte_item) and the picture it keeps, within the step of the monitor's half-float
  working space (the compositor's own test holds the GPU to the reference within 1e-4 in
  full float).
- A track source: the camera file on V2 taken as V1's matte by its luma, in its place in
  the stack; V2 not shown itself.
- Keyframes: a source's center keyed, the matte between the keys where the curve says.
- The one mask an item had is a stack of one (GetMatte from_mask), and goes into its stack
  as its first source when one is added.
- SetMatteView: "matte" and "matte_overlay" on the monitor as the reference says; a still
  exported meanwhile is the picture as it lands, no matte view in it.
- Refused: a ninth source, a source kind not built yet, its own track as its track source,
  a source on a sound item. Each change one undo step.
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
from m7_shell_check import Check, cut  # noqa: E402

FLICKS = 705600000
KEYS = "editbrain.keys"
MUTED = "editbrain.muted"


def source_value(s, px, py, w, h, track):
    """media::matte::MatteSource::value over pixel centers (px, py)."""
    if s["kind"] == "track":
        v = np.clip(track, 0.0, 1.0)
    else:
        cx, cy = s["centre"][0] * w, s["centre"][1] * h
        hx, hy = max(s["size"][0] * w / 2, 1e-3), max(s["size"][1] * h / 2, 1e-3)
        dx, dy = px - cx, py - cy
        if s["kind"] == "rectangle":
            qx, qy = np.abs(dx) - hx, np.abs(dy) - hy
            dist = np.sqrt(np.maximum(qx, 0) ** 2 + np.maximum(qy, 0) ** 2) + np.minimum(np.maximum(qx, qy), 0)
        else:
            k = np.sqrt((dx / hx) ** 2 + (dy / hy) ** 2)
            r = np.sqrt(dx * dx + dy * dy)
            dist = np.where(k <= 0, -min(hx, hy), (k - 1) * r / np.maximum(k, 1e-12))
        v = np.clip(0.5 - dist / max(s.get("feather", 20.0), 1.0), 0.0, 1.0)
    return 1.0 - v if s.get("invert") else v


HALF = 2.0 ** -10  # the monitor's half-float working space: a value's step, relative, at 1 and above
# A matte is rounded once into it (half a step at most); a picture kept by a matte is
# compared with the plain picture, itself rounded, times the reference: two roundings.
TWICE = 1.5
ONCE = 0.55  # half a step, and the reference's own float arithmetic


def off(got, want):
    """How far `got` is from `want` in steps of the half-float working space (1 or less:
    as close as it holds), the step relative above 1."""
    return float((np.abs(got - want) / (HALF * np.maximum(1.0, np.abs(want)))).max())


def cover(sources, w, h, track=1.0):
    """media::matte::MatteStack::cover at every pixel of a w x h picture placed over the
    whole canvas."""
    py, px = np.mgrid[0:h, 0:w].astype(np.float64)
    px, py = px + 0.5, py + 0.5
    m = np.ones((h, w))
    for s in sources:
        v = source_value(s, px, py, w, h, track)
        c = s.get("combine", "intersect")
        to = {"intersect": m * v, "union": m + v - m * v, "subtract": m * (1 - v), "replace": v}[c]
        m = m + (to - m) * min(max(s.get("opacity", 1.0), 0.0), 1.0)
    return np.clip(m, 0.0, 1.0)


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
    v1 = next(t for t in tl["tracks"] if t["name"] == "V1")
    a1 = next(t for t in tl["tracks"] if t["name"] == "A1")
    item = v1["items"][0]["id"]
    rate = tl.get("rate")
    num, den = (rate["num"], rate["den"]) if isinstance(rate, dict) else tuple(rate) if isinstance(rate, list) else (24000, 1001)
    F = FLICKS * den // num
    e.set_monitor("record")
    e.play_sequence(seq)
    e.pause()
    N = 20

    def settle(n=N):
        e.seek_frame(n + 1)  # away, seen shown, then back: n already shown passed at once, read off n + 1 on its way
        t_away = time.time()
        while time.time() - t_away < 5 and e.status().pacer.shown_frame != n + 1:
            time.sleep(0.01)
        e.seek_frame(n)
        t0 = time.time()
        while time.time() - t0 < 5 and e.status().pacer.shown_frame != n:
            time.sleep(0.01)
        time.sleep(0.08)
        m = next(m for m in e.status().monitors if m.monitor == 1)
        return m.canvas_width, m.canvas_height

    W, H = settle()

    def picture(matte=0):
        return np.frombuffer(e.read_pixels(0, 0, W, H, originals=True, matte_item=matte), np.float32).reshape(H, W, 4).astype(np.float64)

    plain = picture()[..., :3]

    print("== shapes combined")
    rect = {"kind": "rectangle", "centre": [0.45, 0.5], "size": [0.6, 0.7], "feather": 30}
    disc = {"kind": "ellipse", "centre": [0.55, 0.45], "size": [0.3, 0.4], "feather": 45}
    corner = {"kind": "rectangle", "centre": [0.1, 0.12], "size": [0.15, 0.2], "feather": 4}
    stacks = [
        [rect, dict(disc, combine="subtract")],
        [rect, dict(corner, combine="union", opacity=0.6), dict(disc, combine="intersect", invert=True)],
        [dict(disc, invert=True), dict(corner, combine="replace", opacity=0.3)],
        [rect, disc, corner, dict(disc, combine="union"), dict(corner, combine="subtract", opacity=0.25), rect, dict(corner, invert=True, opacity=0.5), dict(rect, combine="union", opacity=0.1)],
    ]
    for st in stacks:
        e.set_matte_stack(item, st)
        settle()
        want = cover(st, W, H)
        got = picture(item)[..., 0]
        kept = picture()[..., :3]
        err_m = off(got, want)
        err_p = off(kept, plain * want[..., None])
        c.expect(err_m <= ONCE and err_p <= TWICE, f"{len(st)} sources: the matte as the reference says, the picture kept by it, within the half-float working space's step "
                                                f"({err_m:.2f} and {err_p:.2f} steps at worst)")
    got = e.matte(item)
    c.expect(len(got["sources"]) == 8 and [s["id"] for s in got["sources"]] == list(range(1, 9)) and not got["from_mask"], f"GetMatte: the stack, ids 1 to 8 ({[s['id'] for s in got['sources']]})")

    print("== a track source")
    e.set_matte_stack(item, [])
    v2 = e.add_track(seq, "video", "V2")
    src_item = e.overwrite(v2, 0, v1["items"][0]["plays"]["media"], v1["items"][0]["source_in"] + 48 * F, v1["items"][0]["dur"])
    e.set_view(seq, MUTED, [v1["id"]])
    settle()
    top = picture()
    e.set_view(seq, MUTED, [])
    luma = np.clip(top[..., 0] * 0.2126 + top[..., 1] * 0.7152 + top[..., 2] * 0.0722, 0.0, 1.0)
    st = [rect, {"kind": "track", "track": v2, "mode": "luma", "combine": "union"}, dict(disc, combine="subtract")]
    e.set_matte_stack(item, st)
    settle()
    want = cover(st, W, H, track=luma)
    got = picture(item)[..., 0]
    err = off(got, want)
    kept = picture()[..., :3]
    err_p = off(kept, plain * want[..., None])
    c.expect(err <= ONCE and err_p <= TWICE, f"V2's luma in its place in the stack; V2 not shown, V1 kept by it ({err:.2f} and {err_p:.2f} steps at worst)")
    refused = []
    for bad in ([{"kind": "track", "track": v1["id"]}], [{"kind": "spline"}], [dict(rect)] * 9, [{"kind": "track", "track": v2, "feather": 5}]):
        try:
            e.set_matte_stack(item, bad)
            refused.append(False)
        except Exception:  # noqa: BLE001
            refused.append(True)
    try:
        e.add_matte_source(a1["items"][0]["id"], kind="ellipse")
        refused.append(False)
    except Exception:  # noqa: BLE001
        refused.append(True)
    c.expect(all(refused), f"refused: its own track, a spline without points, nine sources, a feathered track, a sound item ({refused})")
    e.set_matte_stack(item, [])
    e.remove_track(seq, v2)

    print("== keyframes")
    e.set_matte_stack(item, [dict(disc, id=1, feather=10)])
    t0_, t1_ = v1["items"][0]["source_in"], v1["items"][0]["source_in"] + 40 * F
    e.set_property(item, KEYS, {"matte.1.centre": [{"at": t0_, "v": [0.3, 0.5]}, {"at": t1_, "v": [0.7, 0.5]}]})
    settle(20)
    got = picture(item)[..., 0]
    want = cover([dict(disc, feather=10, centre=[0.5, 0.5])], W, H)
    err = off(got, want)
    c.expect(err <= 2.0, f"center keyed 0.3 to 0.7 over 40 frames: at frame 20 the disc is in the middle ({err:.2f} steps at worst)")
    e.set_property(item, KEYS, None, remove=True)

    print("== the one mask")
    e.set_matte_stack(item, [])
    e.set_compositing([item], {"mask_shape": "ellipse", "mask_centre": [0.5, 0.5], "mask_size": [0.5, 0.5], "mask_feather": 20})
    got = e.matte(item)
    one = got["from_mask"] and len(got["sources"]) == 1 and got["sources"][0]["kind"] == "ellipse"
    sid = e.add_matte_source(item, kind="rectangle", centre=[0.5, 0.5], size=[0.2, 0.2], combine="subtract", feather=2)
    got2 = e.matte(item)
    comp = e.compositing(item)
    c.expect(one and not got2["from_mask"] and [s["kind"] for s in got2["sources"]] == ["ellipse", "rectangle"] and sid == 2 and comp.get("mask_shape") in (None, "none"),
             f"the one mask a stack of one; adding a source takes it in first ({[s['kind'] for s in got2['sources']]}, id {sid}, mask {comp.get('mask_shape')})")
    e.undo()
    got3 = e.matte(item)
    e.redo()
    c.expect(got3["from_mask"] and len(got3["sources"]) == 1, f"one undo step puts the mask back ({got3})")
    e.set_matte_source(item, 2, opacity=0.5)
    e.move_matte_source(item, 2, 0)
    e.remove_matte_source(item, 1)
    got4 = e.matte(item)
    c.expect([(s["id"], s["opacity"]) for s in got4["sources"]] == [(2, 0.5)], f"SetMatteSource, MoveMatteSource, RemoveMatteSource ({got4['sources']})")

    print("== the matte view")
    st = [rect, dict(disc, combine="subtract")]
    e.set_matte_stack(item, st)
    want = cover(st, W, H)
    settle()
    plain_now = plain
    e.set_matte_view(item, "matte")
    settle()
    bw = picture()[..., :3]
    e.set_matte_view(item, "matte_overlay")
    settle()
    over = picture()[..., :3]
    red = np.array([1.0, 0.0, 0.0])
    want_over = plain_now + (red - plain_now) * (0.5 * (1 - want))[..., None]
    err_bw = off(bw, want[..., None])
    err_over = off(over, want_over)
    c.expect(err_bw <= ONCE and err_over <= TWICE, f"SetMatteView: its matte in black and white, over its picture tinted red ({err_bw:.2f} and {err_over:.2f} steps at worst)")
    job = e.export_frames(sequence=seq, frames=[N], folder=a.dir, format="png", name="matte view")
    t0 = time.time()
    while time.time() - t0 < 60:
        r = next((r for r in e.status().renders if r.id == job), None)
        if r and r.state in ("done", "failed", "cancelled"):
            break
        time.sleep(0.05)
    still = next((os.path.join(a.dir, f) for f in sorted(os.listdir(a.dir)) if f.startswith("matte view") and f.endswith(".png")), None)
    raw = subprocess.run(["ffmpeg", "-loglevel", "error", "-i", still, "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], capture_output=True).stdout if still else b""
    e.set_matte_view(0, "composite")
    if len(raw) == W * H * 3:
        s = np.frombuffer(raw, np.uint8).reshape(H, W, 3).astype(np.float64)
        landed = np.clip(plain * want[..., None], 0, 1) * 255
        err = float(np.abs(s - landed).max())
        c.expect(err <= 1.0 + 1e-3, f"a still meanwhile is the picture as it lands, no matte view (worst {err:.3f} codes)")
    else:
        c.expect(False, f"the still saved ({still})")
    settle()
    back = picture()[..., :3]
    c.expect(off(back, plain * want[..., None]) <= TWICE, f"the view back to the picture ({off(back, plain * want[..., None]):.2f} steps)")
    print(f"Matte check: {'FAIL' if c.failures else 'PASS'}")
    return 1 if c.failures else 0


if __name__ == "__main__":
    sys.exit(main())
