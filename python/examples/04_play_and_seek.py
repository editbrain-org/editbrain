"""Playing a sequence: a session, the transport, and where the picture is.

    .venv/bin/python python/examples/04_play_and_seek.py --dir /tmp/eb-example

Run 02_cut_a_sequence.py first: this opens its project, plays the sequence for a second,
stops, seeks to frame 30, and prints what the engine shows there. The engine plays the
sequence and follows its edits; the transport commands steer it. To see the picture, a
client hands the engine a window (SetViewer); without one it plays all the same.
"""

import argparse
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "editbrain_api"))
from editbrain.client import Engine  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    a = ap.parse_args()
    e = Engine()
    e.open_project(os.path.join(a.dir, "example.ebp"))
    seq = next(s["id"] for s in e.project()["sequences"] if s["name"] == "example cut")
    e.play_sequence(seq)
    e.play()
    time.sleep(1.0)
    e.pause()
    print(f"played to frame {e.status().pacer.shown_frame}")
    e.seek_frame(30)
    t0 = time.time()
    while e.status().pacer.shown_frame != 30 and time.time() - t0 < 5:
        time.sleep(0.01)
    s = e.status()
    print(f"at frame {s.pacer.shown_frame} of a {s.width}x{s.height} sequence at {s.rate_num}/{s.rate_den}: "
          + ", ".join(f"layer showing clip frame {layer.shown_frame}" for layer in s.layers))
    e.close_project()


if __name__ == "__main__":
    main()
