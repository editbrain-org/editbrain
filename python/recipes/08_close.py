"""Close the project.

    .venv/bin/python python/recipes/08_close.py

Nothing is saved, because nothing waits to be: every change was written as it was made.
With --stop the engine is stopped too (one a script started for itself).
"""

import argparse
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "editbrain_api"))
from editbrain.client import Engine  # noqa: E402


# recipe
def close(e, stop=False):
    """The open project closed; with `stop`, the engine stopped."""
    e.close_project()
    if stop:
        e.stop_engine()
# end


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--stop", action="store_true", help="stop the engine too")
    ap.add_argument("--socket", help="the engine's socket (else $EDITBRAIN_SOCKET, else the running editbrain's)")
    a = ap.parse_args()
    close(Engine(a.socket), a.stop)


if __name__ == "__main__":
    main()
