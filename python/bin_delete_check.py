"""Delete in a bin deletes, asking first.

    .venv/bin/python python/bin_delete_check.py --dir /tmp/bin-delete

Taking clips and sequences only out of a bin left them in the project unseen, still
holding their media, so Move to Trash refused for a sequence nobody could find. Now:
- RemoveSequence deletes a sequence (its items and tracks, it out of every bin), one undo
  step. (Refusing one another sequence plays is not covered here: no nest is made.)
- A bin's Delete asks, then deletes the chosen clips and sequences: a clip and the
  sequence playing it go together; one also in another bin is only taken out of this one;
  a clip a sequence kept still plays is refused, nothing changed. Undo brings them back.
"""

import argparse
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
os.environ["EDITBRAIN_CHECK"] = "1"
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
from editbrain.client import Engine  # noqa: E402
from m7_shell_check import Check, cut  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--socket")
    a = ap.parse_args()
    os.makedirs(a.dir, exist_ok=True)
    from PySide6 import QtWidgets
    from editbrain_shell.__main__ import dark
    from editbrain_shell.shell import Shell

    c = Check()
    e = Engine(a.socket)
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    dark(app)

    def settle(secs=0.3):
        t0 = time.perf_counter()
        while time.perf_counter() - t0 < secs:
            app.processEvents()
            time.sleep(0.005)

    seq, clip = cut(e, a.dir)
    spare = e.add_object("editbrain.clip", {"editbrain.name": "spare"})
    keep = e.add_sequence("keep", (24000, 1001))
    b1 = e.add_object("editbrain.bin", {"editbrain.name": "One", "editbrain.contents": [clip, seq, spare]})
    b2 = e.add_object("editbrain.bin", {"editbrain.name": "Two", "editbrain.contents": [spare, keep]})

    print("== RemoveSequence")
    nest = e.add_sequence("nest", (24000, 1001))
    e.add_track(nest, "video", "V1")
    e.remove_sequence(nest)
    c.expect(all(s["id"] != nest for s in e.project()["sequences"]), "a sequence deleted, its tracks and items with it")

    sh = Shell(e)
    settle(1.0)
    sh.widgets["bins"].instance.open_bin(b1)
    settle(0.8)
    b = next(h.instance for h in sh.widgets.values() if h.panel["kind"] == "bin" and getattr(h.instance, "bin", None) == b1)

    print("== a clip a kept sequence plays")
    asked = []
    b.ctx.ask = lambda text, choices: (asked.append(text), "delete")[1]
    before = e.object(b1)["props"]["editbrain.contents"]
    b.delete(ids=[clip])
    settle(0.3)
    c.expect(e.objects(ids=(clip,)) and e.object(b1)["props"]["editbrain.contents"] == before, "deleting a clip the sequence still plays is refused: nothing changed")

    print("== the sequence and its clip, and one in another bin too")
    r = b.delete(ids=[clip, seq, spare])
    settle(0.3)
    c.expect(asked and "Delete 1 clip and 1 sequence?" in asked[-1] and "1 more is in another bin too" in asked[-1], f"it asks first ({asked[-1:]})")
    c.expect(not e.objects(ids=(clip,)) and all(s["id"] != seq for s in e.project()["sequences"]), "the clip and the sequence playing it are deleted")
    c.expect(e.objects(ids=(spare,)) and spare in e.object(b2)["props"]["editbrain.contents"] and e.object(b1)["props"]["editbrain.contents"] == [],
             "the one in another bin is only taken out of this one")
    e.undo()
    settle(0.3)
    c.expect(e.objects(ids=(clip,)) and any(s["id"] == seq for s in e.project()["sequences"]) and set(e.object(b1)["props"]["editbrain.contents"]) == {clip, seq, spare},
             "Undo brings them all back, in the bin")
    c.expect(sh.keymap.get("bin", {}).get("delete") in (None, "bin.delete") and b.keys.get("delete") == "bin.delete", "Delete is the bin's Delete")
    sh.quit()
    settle(0.3)
    print(f"Bin delete check: {'FAIL' if c.failures else 'PASS'}")
    return 1 if c.failures else 0


if __name__ == "__main__":
    sys.exit(main())
