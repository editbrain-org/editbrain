"""Find words said in the footage and build a cut from them.

    .venv/bin/python python/recipes/05_cut_from_words.py --say "home by nine" "always ten" --name "Lines"

Each phrase is looked for in every transcribed clip of the open project; each place it
is said becomes a row of the project's edit list (the words, padded so none is clipped),
and the list is made into a sequence. Prints the sequence's id.
"""

import argparse
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "editbrain_api"))
from editbrain.client import Engine  # noqa: E402


# recipe
def cut_from_words(e, phrases, name, bin=0):
    """A sequence of every place each of `phrases` is said, in the order given: its id
    (0 when none is said anywhere)."""
    e.edit_list_clear()
    for phrase in phrases:
        found = e.search_words(phrase)
        while found["pending"]:  # transcripts still being read into this machine's word index
            time.sleep(0.2)
            found = e.search_words(phrase)
        for hit in found["hits"]:
            e.edit_list_add(clip=hit["clip"], first=hit["first"], last=hit["last"])
    if not e.edit_list()["rows"]:
        return 0
    return e.make_sequence_from_edit_list(name, bin=bin)
# end


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--say", nargs="+", required=True, help="phrases to find, each in quotes")
    ap.add_argument("--name", default="From the words", help="the sequence's name")
    ap.add_argument("--bin", type=int, default=0, help="the bin it is listed in")
    ap.add_argument("--socket", help="the engine's socket (else $EDITBRAIN_SOCKET, else the running editbrain's)")
    a = ap.parse_args()
    e = Engine(a.socket)
    print(cut_from_words(e, a.say, a.name, a.bin))


if __name__ == "__main__":
    main()
