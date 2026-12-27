"""Render a sequence to a file and wait for it.

    .venv/bin/python python/recipes/07_render.py --sequence 40 --preset H.264 --out /tmp/eb/scene36.mp4

Renders run in the engine's background, behind playback unless Settings says they take
over. --list prints the presets' names. Prints the file's path.
"""

import argparse
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "editbrain_api"))
from editbrain.client import Engine  # noqa: E402


# recipe
def render(e, sequence, preset, path):
    """`sequence` rendered whole through `preset` to `path`: the file's path."""
    row = e.wait_render(e.render(sequence, preset, path=path))
    if row["state"] != "done":
        raise RuntimeError(f"the render {row['state']}: {row['note']}")  # not text: an example for whoever writes a script
    return row["path"]
# end


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--sequence", type=int, help="the sequence's id")
    ap.add_argument("--preset", default="H.264", help="a render preset's name")
    ap.add_argument("--out", help="the file to write")
    ap.add_argument("--list", action="store_true", help="print the presets and stop")
    ap.add_argument("--socket", help="the engine's socket (else $EDITBRAIN_SOCKET, else the running editbrain's)")
    a = ap.parse_args()
    e = Engine(a.socket)
    if a.list:
        print(*[f"{p['name']} (.{p['ext']})" for p in e.render_presets()], sep="\n")
        return
    if not a.sequence or not a.out:
        ap.error("--sequence and --out are needed")
    print(render(e, a.sequence, a.preset, a.out))


if __name__ == "__main__":
    main()
