"""Rendering a sequence to a file through a preset, in the engine's render queue.

    .venv/bin/python python/examples/05_render.py --dir /tmp/eb-example

Run 02_cut_a_sequence.py first: this renders its sequence through the H.264 preset,
then the 9:16 preset fitted over a blurred fill, into --dir, printing progress until
each is done. The queue keeps the sequence as it was when the render was asked for, so
editing on is safe.
"""

import argparse
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "editbrain_api"))
from editbrain.client import Engine  # noqa: E402


def wait(e, job):
    while True:
        r = next(r for r in e.status().renders if r.id == job)
        if r.state in ("done", "failed", "cancelled"):
            return r
        print(f"  {r.state} {r.done:.0%}, about {r.seconds_left:.0f} s left", end="\r")
        time.sleep(0.25)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    a = ap.parse_args()
    e = Engine()
    e.open_project(os.path.join(a.dir, "example.ebp"))
    seq = next(s["id"] for s in e.project()["sequences"] if s["name"] == "example cut")
    for preset, how in (("H.264", {}), ("Reels, Stories, TikTok", {"reframe": "blur"})):
        path = os.path.join(a.dir, f"example {preset.split(',')[0]}.mp4")
        r = wait(e, e.render(seq, preset, path=path, **how))
        print(f"{preset}: {r.state} {r.note} {r.path}")
        if r.state != "done":
            sys.exit(1)
    e.close_project()


if __name__ == "__main__":
    main()
