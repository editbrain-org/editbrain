"""A project made, a file ingested, and a sequence cut from it, with the Python client.

    .venv/bin/python python/examples/02_cut_a_sequence.py --media clip.mov --dir /tmp/eb-example

Opens (or makes) a project in --dir, ingests --media into a library there, makes a
clip of it, and cuts its first two seconds into a new 1080p 23.976 sequence on V1, A1
and A2, then a second piece after it. Every edit is written as it is made: there is no
save. Prints the sequence's items. The engine keeps everything: run it again and the
project is there.
"""

import argparse
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "editbrain_api"))
from editbrain.client import Engine, frame_flicks  # noqa: E402

RATE = (24000, 1001)


def ingest(e, library, path):
    """Ingest one file and wait for it: its media key."""
    job = e.ingest(library, [path])[0]
    while True:
        j = next(j for j in e.status().ingest if j.library == job["library"] and j.job == job["job"])
        if j.state in ("done", "rejected", "failed"):
            if j.state != "done":
                sys.exit(f"ingest {j.state}: {j.note}")
            return j.key
        time.sleep(0.2)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--media", required=True)
    ap.add_argument("--dir", required=True)
    a = ap.parse_args()
    os.makedirs(a.dir, exist_ok=True)
    e = Engine()
    e.open_project(os.path.join(a.dir, "example.ebp"))
    key = ingest(e, os.path.join(a.dir, "library"), os.path.abspath(a.media))
    clip = e.add_clip(os.path.basename(a.media), key)
    seq = e.add_sequence("example cut", RATE, size=(1920, 1080))
    for kind, name in (("video", "V1"), ("audio", "A1"), ("audio", "A2")):
        e.add_track(seq, kind, name)
    F = frame_flicks(RATE)
    # Two seconds from the clip's start at the sequence's start, then two more from
    # four seconds in, straight after.
    e.edit_source("overwrite", seq, clip, ["V1", "A1", "A2"], 0, 48 * F, 0)
    e.edit_source("overwrite", seq, clip, ["V1", "A1", "A2"], 96 * F, 48 * F, 48 * F)
    for t in e.timeline(seq)["tracks"]:
        pieces = ", ".join(f"{i['start'] // F}-{(i['start'] + i['dur']) // F}" for i in t["items"])
        print(f"{t['name']}: frames {pieces}")
    e.close_project()


if __name__ == "__main__":
    main()
