"""Make a sequence and cut clips into it by their marks.

    .venv/bin/python python/recipes/04_sequence_by_marks.py --clips 31 32 --bin 12 --name "Scene 36"

Each clip is marked (here from 1 s to 3 s in) and they are cut in one after another, one
undo step. A command that would have to ask a person something does nothing and answers
with what to ask ("ask"): a script gives the answer with the command instead, as
`unpatched` and `match_first` do here. Prints the sequence's id.
"""

import argparse
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "editbrain_api"))
from editbrain.client import Engine  # noqa: E402

S = 705_600_000  # flicks in a second: every time the engine takes is in flicks


# recipe
def sequence_by_marks(e, clips, name, bin=0):
    """A new sequence in `bin` with each of `clips` cut in from its mark in to its mark
    out, end to end: the sequence's id."""
    seq = e.new_sequence(name, tracks=["V1", "A1", "A2"], bin=bin)["sequence"]
    for clip in clips:
        length = e.clips([clip])[0]["length"]
        e.set_marks(clip, mark_in=min(1 * S, length // 4), mark_out=min(3 * S, length))
    # A source track with no record track gets one added; an empty sequence takes the
    # first clip's size and rate. Left out, the preferences say, and may say "ask".
    done = e.storyboard(clips, sequence=seq, unpatched="add", match_first="match")
    if done.get("ask"):  # (never, with both answers given)
        raise RuntimeError(done["text"])
    return seq
# end


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--clips", type=int, nargs="+", required=True, help="clips' ids, in the order cut in")
    ap.add_argument("--name", default="Assembly", help="the sequence's name")
    ap.add_argument("--bin", type=int, default=0, help="the bin it is listed in")
    ap.add_argument("--socket", help="the engine's socket (else $EDITBRAIN_SOCKET, else the running editbrain's)")
    a = ap.parse_args()
    e = Engine(a.socket)
    seq = sequence_by_marks(e, a.clips, a.name, a.bin)
    print(seq)


if __name__ == "__main__":
    main()
