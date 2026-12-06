"""Automatic masking (docs/compositing-audio-spec.md, step 6): an object's matte made by
SAM 2.1 from a click and followed through the shot, headless.

    .venv/bin/python python/automask_check.py --dir /tmp/automask

On the synthetic green-screen clip (scripts/greenscreen_media.sh: a disc of known alpha
moving over a green field, 240 frames), in a sequence of its own size:
- One click on the disc at frame 0 (SegmentAt): the quick look's matte there, on the
  monitor, within 2/255 of the known alpha for 98% of pixels.
- Followed over the 240 frames (StartPass, kind segment): every frame within 2/255 of the
  known alpha for 98% of its pixels, and no frame's IoU with the known alpha more than 5%
  below its neighbor's (the spec's acceptance).
- A correction: clicks at frames 200 and then 120, followed again from 120: the run goes
  both ways only as far as the clicks either side, frames 1 to 199 (those at 0 and 200
  each their own); the frames after 200 and the clicked frame 0 as they were.
- Refinement: grown by 3 pixels the matte keeps a ring more; softened, its edge widens;
  back to none, as it was.
- Frozen (FreezeMatteSource): a media source in its place, its frames as they played,
  one undo step; undone, the automatic mask again.
- The AI policy "none": clicking, following and adding an automatic mask refused, saying
  why; the automatic mask plays nothing; a frozen one still plays.
- Refused: a click off the picture, following with no clicks, freezing with no mattes.

Skipped (saying so) when SAM 2.1 isn't set up (scripts/segment_setup.sh).
"""

import argparse
import math
import os
import shutil
import sys
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
from editbrain import runtime  # noqa: E402
from editbrain.client import Engine, EngineError  # noqa: E402
from check_media import fresh_library  # noqa: E402
from m7_shell_check import Check, test_media  # noqa: E402

FLICKS = 705600000
W, H, N = 640, 360, 240


def known(f):
    """The disc's alpha at file frame f (scripts/greenscreen_media.sh)."""
    ys, xs = np.mgrid[0:H, 0:W].astype(np.float64)
    cx, cy = 120 + 1.6 * f, 180 + 60 * math.sin(f / 30)
    d = np.sqrt(((xs + 0.5 - cx) / 70) ** 2 + ((ys + 0.5 - cy) / 50) ** 2)
    return np.clip((1 - d) * 50 + 0.5, 0, 1)


def centre(f):
    return (120 + 1.6 * f) / W, (180 + 60 * math.sin(f / 30)) / H


def iou(a, b):
    x, y = a > 0.5, b > 0.5
    u = (x | y).sum()
    return (x & y).sum() / u if u else 1.0


def segment_home():
    return os.environ.get("EDITBRAIN_SEGMENT") or os.path.join(runtime.data_home(), "editbrain", "segment")


def disc_sequence(e, dirpath):
    """The green-screen clip cut into a sequence of its own size: (sequence, clip, item,
    the library folder its media is in), or None (said) without the clip."""
    source = test_media("greenscreen/disc.mov")
    if not os.path.exists(source):
        print(f"  FAIL: no {source}: run scripts/test_media.sh <folder> greenscreen")
        return None
    library = fresh_library(test_media("automask"))
    job = e.ingest(library, [source])[0]["job"]
    t0 = time.time()
    while time.time() - t0 < 300:
        j = next((j for j in e.status().ingest if j.library == library and j.job == job), None)
        if j and j.state in ("done", "rejected", "failed"):
            break
        time.sleep(0.2)
    path = os.path.join(dirpath, "automask.ebp")
    e.close_project()
    for ext in ("", "-wal", "-shm"):
        if os.path.exists(path + ext):
            os.remove(path + ext)
    shutil.rmtree(os.path.join(dirpath, "automask Renders"), ignore_errors=True)
    shutil.rmtree(os.path.splitext(path)[0] + " Bins", ignore_errors=True)
    e.open_project(path)
    clip = e.add_clip("disc", f"{library}#{j.media}")
    F = FLICKS // 24
    seq = e.add_sequence("disc", (24, 1), size=(W, H))
    e.add_track(seq, "video", "V1")
    e.edit_source("overwrite", seq, clip, ["V1"], 0, N * F, 0)
    v1 = next(t for t in e.timeline(seq)["tracks"] if t["name"] == "V1")
    return seq, clip, v1["items"][0]["id"], library


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--socket")
    a = ap.parse_args()
    if not os.path.exists(runtime.venv_python(os.path.join(segment_home(), "venv"))):
        print("  skipped: SAM 2.1 isn't set up here (scripts/segment_setup.sh)")
        return 0
    os.makedirs(a.dir, exist_ok=True)
    c = Check()
    e = Engine(a.socket)
    got = disc_sequence(e, a.dir)
    if got is None:
        return 1
    seq, clip, item, library = got
    mattes = os.path.join(library, "mattes")
    policy_was = e.ai_policy().get("level", "services")
    e.set_ai_policy("local")
    e.set_monitor("record")
    e.play_sequence(seq)
    e.pause()

    def settle(n):
        e.seek_frame(n + 1 if n + 1 < N else n - 1)
        e.seek_frame(n)
        t0 = time.time()
        while time.time() - t0 < 5 and e.status().pacer.shown_frame != n:
            time.sleep(0.01)
        time.sleep(0.05)

    def matte(n):
        settle(n)
        return np.frombuffer(e.read_pixels(0, 0, W, H, originals=True, matte_item=item), np.float32).reshape(H, W, 4)[..., 0].astype(np.float64)

    def auto(sid):
        return next(s for s in e.matte(item)["sources"] if s["id"] == sid)

    def wait_pending(sid, secs=180):
        t0 = time.time()
        while time.time() - t0 < secs:
            if not auto(sid)["auto"]["pending"]:
                return True
            time.sleep(0.2)
        return False

    def wait_pass(pid, secs=600):
        t0 = time.time()
        while time.time() - t0 < secs:
            p = next((p for p in e.passes() if p["id"] == pid), None)
            if p and p["state"] not in ("running", "held"):
                return p
            time.sleep(0.5)
        return None

    def within(m, f):
        return float((np.abs(m - known(f)) <= 2.0 / 255 + 1e-6).mean())

    print("== a click")
    sid = e.add_matte_source(item, kind="auto")
    c.expect(auto(sid)["kind"] == "auto" and auto(sid)["auto"]["prompts"] == [], "an automatic mask added, with no clicks")
    try:
        e.start_pass("segment", clip, 0, N - 1, params={"item": item, "source": sid})
        c.expect(False, "following with no clicks refused")
    except EngineError as x:
        c.expect("click the object first" in str(x), f"following with no clicks refused ({str(x)[:70]})")
    try:
        e.segment_at(item, sid, 0, [[1.5, 0.5, 1]])
        c.expect(False, "a click off the picture refused")
    except EngineError as x:
        c.expect("shares of the picture" in str(x), f"a click off the picture refused ({str(x)[:70]})")
    try:
        e.freeze_matte_source(item, sid)
        c.expect(False, "freezing with no mattes refused")
    except EngineError as x:
        c.expect("no mattes" in str(x), f"freezing with no mattes refused ({str(x)[:70]})")
    t0 = time.time()
    r = e.segment_at(item, sid, 0, [[*centre(0), 1]])
    came = wait_pending(sid)
    c.expect(r.get("pending") and came, f"the quick look asked for and made ({time.time() - t0:.1f} s, the model's start in it)")
    m0 = matte(0)
    c.expect(within(m0, 0) >= 0.98, f"its matte at frame 0: {within(m0, 0):.2%} of pixels within 2/255 of the known alpha (98%)")
    c.expect(e.matte(item)["sources"][0]["auto"]["prompts"][0]["frame"] == 0, "the click kept with the source, at the file's frame 0")

    print("== followed through the shot")
    t0 = time.time()
    pid = e.start_pass("segment", clip, 0, N - 1, params={"item": item, "source": sid})
    p = wait_pass(pid)
    secs = time.time() - t0
    c.expect(p is not None and p["state"] == "done" and p["done"] == N, f"followed over {N} frames ({p and p['state']}, {p and p['done']} frames, {secs:.0f} s, {N / max(secs, 1e-3):.1f} a second)")
    a_ = auto(sid)["auto"]
    c.expect(a_["done"] == [[0, N - 1]] and len(a_["runs"]) == 1, f"every frame has its matte ({a_['done']})")
    pngs = sum(1 for dp, _, fs in os.walk(mattes) for f in fs if f.endswith(".png"))
    c.expect(pngs >= N + 1, f"the mattes kept in the clip's library, its mattes folder ({pngs} frames in {mattes})")
    worst, ious, shares = 1.0, [], []
    for f in range(N):
        m = matte(f)
        s = within(m, f)
        shares.append(s)
        worst = min(worst, s)
        ious.append(iou(m, known(f)))
    drops = [ious[k - 1] - ious[k] for k in range(1, N)]
    c.expect(min(shares) >= 0.98, f"each frame within 2/255 of the known alpha for 98% of pixels (worst {worst:.2%}, mean {np.mean(shares):.2%})")
    c.expect(max(drops) <= 0.05, f"no frame's IoU 5% below its neighbor's (largest drop {max(drops):.3f}; IoU {min(ious):.3f} to {max(ious):.3f})")
    before = {f: matte(f) for f in (0, 60, 230)}

    print("== a correction")
    e.segment_at(item, sid, 200, [[*centre(200), 1]])
    e.segment_at(item, sid, 120, [[*centre(120), 1], [0.05, 0.05, 0]])
    wait_pending(sid)
    pid = e.start_pass("segment", clip, 0, N - 1, params={"item": item, "source": sid})
    p = wait_pass(pid)
    runs = auto(sid)["auto"]["runs"]
    c.expect(p and p["state"] == "done" and runs[-1]["from"] == 1 and runs[-1]["to"] == 199 and runs[-1]["seed"] == 120 and p["done"] == 199,
             f"followed again from 120: only frames 1 to 199, between the clicks either side ({runs[-1]}, {p and p['done']} frames)")
    c.expect(float(np.abs(matte(230) - before[230]).max()) == 0.0 and float(np.abs(matte(0) - before[0]).max()) == 0.0, "the frames after the clicks at 200, and frame 0, as they were")
    c.expect(within(matte(150), 150) >= 0.98, "a frame of the new run as the known alpha")

    print("== refinement")
    plain = matte(60)
    e.set_matte_source(item, sid, grow=3)
    grown = matte(60)
    ring = int(((grown > 0.5) & (plain <= 0.5)).sum())
    perim = 2 * math.pi * math.sqrt((70 ** 2 + 50 ** 2) / 2)
    c.expect(2.0 * perim < ring < 4.5 * perim and ((plain > 0.5) & (grown <= 0.5)).sum() == 0, f"grown by 3: a ring of {ring} pixels more ({perim * 3:.0f} round it), none fewer")
    e.set_matte_source(item, sid, grow=0, soften=3)
    soft = matte(60)
    mid = lambda m: int(((m > 0.05) & (m < 0.95)).sum())  # noqa: E731
    c.expect(mid(soft) > 3 * mid(plain), f"softened by 3: its edge wider ({mid(plain)} pixels between, {mid(soft)})")
    e.set_matte_source(item, sid, soften=0, steady=40)
    steady = matte(60)
    c.expect(0 < float(np.abs(steady - plain).max()) and float(np.abs(steady - plain).mean()) < 0.01, "steadied: a little of its neighbors in it")
    e.set_matte_source(item, sid, steady=0)
    c.expect(float(np.abs(matte(60) - plain).max()) == 0.0, "back to none: as it was")
    try:
        e.set_matte_source(item, sid, gamma=0)
        c.expect(False, "a gamma of 0 refused")
    except EngineError as x:
        c.expect("gamma is 0.1 to 10" in str(x), f"a gamma of 0 refused ({str(x)[:60]})")

    print("== frozen")
    shown = {f: matte(f) for f in (30, 150, 239)}
    r = e.freeze_matte_source(item, sid)
    t0 = time.time()
    while time.time() - t0 < 120 and auto(sid)["kind"] != "media":
        time.sleep(0.2)
    m = auto(sid)
    c.expect(r.get("frames") == N and m["kind"] == "media" and m["auto"]["done"] == [[0, N - 1]], f"frozen into a media source of {N} frames ({time.time() - t0:.1f} s)")
    frozen = [f for f in os.listdir(os.path.join(mattes, "frozen"))] if os.path.isdir(os.path.join(mattes, "frozen")) else []
    c.expect(m["auto"].get("file") in frozen, f"its file in the library's mattes/frozen ({frozen})")
    worst = max(float(np.abs(matte(f) - shown[f]).max()) for f in shown)
    c.expect(worst <= 0.5 / 255 + 1e-6, f"its frames as they played ({worst * 255:.2f}/255 at most)")
    e.undo()
    c.expect(auto(sid)["kind"] == "auto" and len(auto(sid)["auto"]["prompts"]) == 3, "one undo step: the automatic mask again, its clicks kept")

    print("== the AI policy none")
    e.set_ai_policy("none")
    refused = []
    for what, fn in (("a click", lambda: e.segment_at(item, sid, 10, [[*centre(10), 1]])),
                     ("following", lambda: e.start_pass("segment", clip, 0, N - 1, params={"item": item, "source": sid})),
                     ("adding one", lambda: e.add_matte_source(item, kind="auto"))):
        try:
            fn()
        except EngineError as x:
            if "no AI" in str(x):
                refused.append(what)
    c.expect(len(refused) == 3, f"refused, saying why: {', '.join(refused)}")
    c.expect(e.matte(item)["ai"] is False, "GetMatte says automatic masks are off")
    m = matte(60)
    c.expect(float(m.min()) == 1.0, "the automatic mask plays nothing (all kept)")
    e.redo()
    m = matte(60)
    c.expect(auto(sid)["kind"] == "media" and within(m, 60) >= 0.98, "a frozen one still plays")

    print("== an automatic mask made by its first click")
    e.set_ai_policy("local")

    def steps():
        return [s["label"] for s in e.steps(limit=1000)["steps"] if s["made"]]

    had, was = len(e.matte(item)["sources"]), steps()
    r = e.segment_at(item, 0, 30, [[*centre(30), 1]], label="Automatic mask click")
    new = r.get("source", 0)
    row = next((s for s in e.matte(item)["sources"] if s["id"] == new), None)
    c.expect(new not in (0, sid) and row is not None and row["kind"] == "auto" and [p["frame"] for p in row["auto"]["prompts"]] == [30] and len(e.matte(item)["sources"]) == had + 1
             and steps()[len(was):] == ["Automatic mask click"] and r.get("pending"),
             f"a click with no source named: the item given an automatic mask with the click its first, one undo step, its matte asked for ({r}, {steps()[len(was):]})")
    c.expect(row is not None and wait_pending(new), "and its matte made")
    e.undo()
    c.expect(len(e.matte(item)["sources"]) == had and steps() == was, "undone: the mask and its click gone together")
    e.set_ai_policy(policy_was if policy_was in ("none", "local", "services") else "services")

    e.close_project()
    print(f"\n{'all ok' if not c.failures else f'{len(c.failures)} failed'}")
    return 1 if c.failures else 0


if __name__ == "__main__":
    sys.exit(main())
