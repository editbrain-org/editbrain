"""Passes and tracks (item 8, step 1: docs/tracking-particles-spec.md).

    .venv/bin/python python/passes_check.py --dir /tmp/passes

- StartPass on a clip makes its track (an annotation on the clip, "Point 1") and runs
  the worker over the frames asked: Status passes says it running, then done, every
  frame done; the track holds a sample for each frame, its recipe kept, written as one
  undo step ("track Point 1").
- While it runs, Track has what it has found so far, and the pass writing it.
- A monitor playing holds it (held, no frames done meanwhile); play stopped, it goes on.
- StopPass stops it: what it found so far is written. Run backwards, it fills the
  frames before; a run on frames tracked before replaces just those.
- A pass picks up from its track's nearest checkpoint (the count carried on).
- A pass that fails says why and keeps what it found first; undo takes a track's
  writing back. A clip's picture file is found from the clip; unknown kinds are refused.
"""

import argparse
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
from editbrain.client import Engine  # noqa: E402
from m7_shell_check import Check, cut  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--socket")
    a = ap.parse_args()
    os.makedirs(a.dir, exist_ok=True)
    c = Check()
    e = Engine(a.socket)

    def wait(pid, secs=20, until=None):
        t0 = time.time()
        p = None
        while time.time() - t0 < secs:
            p = next(x for x in e.passes() if x["id"] == pid)
            if (until(p) if until else p["state"] not in ("running", "held")):
                return p
            time.sleep(0.03)
        return p

    seq, clip = cut(e, a.dir)
    path, info = e.clip_picture(clip)
    c.expect(os.path.exists(path) and info.width > 0, f"a clip's picture file found from the clip ({os.path.basename(path)})")

    print("== a pass makes its track")
    pid = e.start_pass("constant", clip, 10, 30, params={"x": 0.25, "y": 0.75})
    p = wait(pid)
    t = e.track(p["track"])
    c.expect(p["state"] == "done" and p["done"] == p["total"] == 21, f"it runs to the end, every frame done ({p})")
    c.expect(t["name"] == "Point 1" and t["kind"] == "track.point" and t["clip"] == clip and [s[0] for s in t["samples"]] == list(range(10, 31))
             and all(s[1:4] == [0.25, 0.75, 1.0] for s in t["samples"]), f"its track on the clip: a sample a frame ({len(t['samples'])})")
    ann = next(x for x in e.project()["annotations"] if x["id"] == p["track"])
    c.expect((ann["props"].get("track.recipe") or {}).get("kind") == "constant" and e.project()["undo"] == "track Point 1",
             "its recipe kept, written as one undo step")
    track = p["track"]

    print("== while it runs; held while playing")
    pid = e.start_pass("constant", clip, 31, 80, track=track, params={"delay": 0.03})
    wait(pid, until=lambda x: x["done"] >= 5)
    t = e.track(track)
    c.expect(t["pass"] == pid and len(t["samples"]) > 21, f"Track has what it has found so far ({len(t['samples'])}, the pass {t['pass']})")
    e.set_monitor("record")
    e.play_sequence(seq)
    e.play()
    p = wait(pid, secs=3, until=lambda x: x["state"] == "held")
    done_then = p["done"]
    time.sleep(0.5)
    p = wait(pid, secs=0.1, until=lambda x: True)
    c.expect(p["state"] == "held" and p["done"] <= done_then + 1, f"a monitor playing holds it ({p['state']}, {done_then} -> {p['done']})")
    e.pause()
    p = wait(pid, secs=3, until=lambda x: x["state"] == "running" and x["done"] > done_then + 2)
    c.expect(p["state"] in ("running", "done") and p["done"] > done_then, f"play stopped, it goes on ({p['done']})")

    print("== stopped, backwards, again")
    e.stop_pass(pid)
    p = wait(pid)
    n = len(e.track(track)["samples"])
    c.expect(p["state"] == "stopped" and 21 < n < 71, f"StopPass: what it found so far written ({n} samples)")
    pid = e.start_pass("constant", clip, 9, 0, track=track, params={"x": 0.1, "y": 0.1})
    p = wait(pid)
    t = e.track(track)
    c.expect(p["state"] == "done" and t["samples"][0][0] == 0 and t["samples"][9][1] == 0.1 and t["samples"][10][1] == 0.25, "backwards, it fills the frames before")
    pid = e.start_pass("constant", clip, 12, 14, track=track, params={"x": 0.9, "y": 0.9})
    wait(pid)
    t = e.track(track)
    xs = {int(s[0]): s[1] for s in t["samples"]}
    c.expect(xs[11] == 0.25 and xs[12] == xs[14] == 0.9 and xs[15] == 0.25, "a run on frames tracked before replaces just those")

    print("== checkpoints")
    pid = e.start_pass("constant", clip, 100, 109, name="Counted", params={"show_count": True})
    p = wait(pid)
    counted = p["track"]
    pid = e.start_pass("constant", clip, 109, 112, track=counted, params={"show_count": True})
    wait(pid)
    cs = {int(s[0]): s[4] for s in e.track(counted)["samples"]}
    c.expect(cs[108] == 9 and cs[109] == 11 and cs[112] == 14, f"a second run picks up from the checkpoint at 109: its count carries on from 10 ({cs[108]}, {cs[109]}, {cs[112]})")

    print("== failing, undo, refusing")
    pid = e.start_pass("constant", clip, 200, 220, name="Fails", params={"fail_at": 207})
    p = wait(pid)
    c.expect(p["state"] == "failed" and "207" in p["note"] and len(e.track(p["track"])["samples"]) == 7, f"a pass that fails says why and keeps what it found first ({p['note']})")
    e.undo()
    c.expect(len(e.track(p["track"])["samples"]) == 0, "undo takes the track's writing back")
    try:
        e.start_pass("wobble", clip, 0, 5)
        c.expect(False, "an unknown kind refused")
    except Exception as ex:  # noqa: BLE001
        c.expect("a pass is point, learned, plane, stabilize, solve, segment or constant" in str(ex), f"an unknown kind refused ({ex})")
    print(f"Passes check: {'PASS' if not c.failures else 'FAIL'}")
    sys.exit(1 if c.failures else 0)


if __name__ == "__main__":
    main()
