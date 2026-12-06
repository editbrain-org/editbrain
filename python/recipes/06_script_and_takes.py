"""Load a script and line takes up against a scene's lines.

    .venv/bin/python python/recipes/06_script_and_takes.py --script kitchen.fountain --scene 36 --takes 31 32

The script (a PDF, Final Draft, Fountain or text) is read into scenes; clips are made a
scene's takes and the engine lines each up, by its transcript, with the lines it says
(and again by itself whenever a transcript or the script changes). Prints, for each
take, each pass through the scene and what it covers.
"""

import argparse
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "editbrain_api"))
from editbrain.client import Engine  # noqa: E402


# recipe
def script_and_takes(e, script, number, takes):
    """The script loaded, `takes` made the takes of the scene numbered `number`, and
    lined up: what GetSceneTakes says of them."""
    e.load_script(script)  # answered once the script is in the project
    scene = next(s["key"] for s in e.script()["scenes"] if s["number"] == number)
    e.add_scene_takes(scene, takes)  # lined up by the engine, in the background
    e.wait_line_up()
    return e.scene_takes(scene)["takes"]
# end


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--script", required=True, help="the script's file")
    ap.add_argument("--scene", required=True, help="a scene's number, as the script has it")
    ap.add_argument("--takes", type=int, nargs="+", required=True, help="clips' ids")
    ap.add_argument("--socket", help="the engine's socket (else $EDITBRAIN_SOCKET, else the running editbrain's)")
    a = ap.parse_args()
    e = Engine(a.socket)
    for take in script_and_takes(e, a.script, a.scene, a.takes):
        for p in take["passes"] or []:
            print(f"{take['name']} pass {p['n']}: {p['summary']}")


if __name__ == "__main__":
    main()
