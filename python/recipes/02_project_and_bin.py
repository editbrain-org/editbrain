"""Make a project (or open it) and a bin in it.

    .venv/bin/python python/recipes/02_project_and_bin.py --project /tmp/eb/MyFilm.ebp --bin Dailies

A project is a file; opening one that is not there makes it. Every change is written as
it is made, so there is no save. Prints the bin's id.
"""

import argparse
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "editbrain_api"))
from editbrain.client import Engine  # noqa: E402


# recipe
def project_and_bin(e, path, name):
    """The project at `path` open, with a bin called `name`: the bin's id."""
    e.open_project(path)  # made if it is not there
    for b in e.objects(kinds=["editbrain.bin"]):
        if b["props"].get("editbrain.name") == name:
            return b["id"]
    return e.add_object("editbrain.bin", {"editbrain.name": name, "editbrain.contents": []}, label=f"New bin {name}")  # not text: an example for whoever writes a script
# end


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--project", required=True, help="the project file (.ebp), made if missing")
    ap.add_argument("--bin", default="Dailies", help="the bin's name")
    ap.add_argument("--socket", help="the engine's socket (else $EDITBRAIN_SOCKET, else the running editbrain's)")
    a = ap.parse_args()
    e = Engine(a.socket)
    print(project_and_bin(e, a.project, a.bin))


if __name__ == "__main__":
    main()
