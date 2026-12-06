"""Ids that never meet across copies of a project, and versions of a sequence.

    .venv/bin/python python/versions_check.py --dir /tmp/versions

- Each time a project is opened its new ids carry a tag of their own: ids made in two
  openings never meet, and all are under 2^53 (exact in JSON).
- A new sequence is its own family; an item placed is its own origin, and a split
  keeps it.
- NewVersion copies a sequence under new ids: same items, each keeping its origin, its
  transition pointing at the copy's item, its markers copied; the copy is of the
  family with its parent the sequence; one undo step that takes it away. A version of
  the version is still of the first one's family. Refused with no name.
- In a bin, Duplicate (Ctrl+D) makes a version of the chosen sequence beside it, named
  with the next version number and chosen, its name open to type; one undo step takes
  both away. A sequence's right-click has Duplicate; New has Sequence…, also on a
  right-click on no clip.
"""

import argparse
import os
import shutil
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
from check_media import key_label  # noqa: E402
from editbrain.client import Engine  # noqa: E402
from m7_shell_check import Check, F  # noqa: E402

ORIGIN, FAMILY, PARENT, TRANSITION = "editbrain.origin", "editbrain.family", "editbrain.parent", "editbrain.transition"
SHIFT = 33


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--socket")
    a = ap.parse_args()
    shutil.rmtree(a.dir, ignore_errors=True)
    os.makedirs(a.dir)
    c = Check()
    e = Engine(a.socket)
    path = os.path.join(a.dir, "versions.ebp")
    try:
        e.close_project()
        e.open_project(path)
        first = [e.add_object("editbrain.bin", {"editbrain.name": f"b{i}"}) for i in range(3)]
        e.close_project()
        e.open_project(path)
        second = [e.add_object("editbrain.bin", {"editbrain.name": f"c{i}"}) for i in range(3)]
        tags = {i >> SHIFT for i in first}, {i >> SHIFT for i in second}
        c.expect(len(tags[0]) == 1 and len(tags[1]) == 1 and tags[0] != tags[1] and 0 not in tags[0] | tags[1],
                 f"each opening makes ids under a tag of its own ({first}, {second})")
        c.expect(all(i < 1 << 53 for i in first + second), "every id under 2^53")

        seq = e.add_sequence("cut", (24000, 1001))
        v1 = e.add_track(seq, "video", "V1")

        def props(s):
            return e.timeline(s)["props"]

        c.expect(props(seq).get(FAMILY) == seq, f"a new sequence is its own family ({props(seq).get(FAMILY)})")
        one = e.overwrite(v1, 0, "m#1", 0, 48 * F)
        two = e.overwrite(v1, 48 * F, "m#2", 0, 48 * F)
        e.set_property(two, TRANSITION, {"kind": "dissolve", "frames": 12, "from": one})
        e.add_edit([v1], 72 * F)
        e.add_annotation(v1, "marker", 10 * F, 0, {"editbrain.name": "here"})

        def items(s):
            return [it for t in e.timeline(s)["tracks"] for it in t["items"]]

        was = items(seq)
        origins = [it["props"].get(ORIGIN) for it in was]
        c.expect(origins == [one, two, two], f"an item placed is its own origin, and a split keeps it ({origins})")

        unnamed = e.new_version(seq, " ")
        c.expect(e.timeline(unnamed)["name"] == "cut v2", f"with no name it takes the next version number ({e.timeline(unnamed)['name']!r})")
        e.undo()
        ver = e.new_version(seq, "cut v2")
        got = items(ver)
        c.expect([it["props"].get(ORIGIN) for it in got] == origins and not {it["id"] for it in got} & {it["id"] for it in was},
                 "a version has the same items under new ids, each keeping its origin")
        tr = got[1]["props"].get(TRANSITION, {})
        c.expect(tr.get("from") == got[0]["id"], f"its transition points at the copy's own item ({tr})")
        p = props(ver)
        c.expect(p.get(FAMILY) == seq and p.get(PARENT, {}).get("sequence") == seq and p.get(PARENT, {}).get("at", 0) > 0,
                 f"of the family, its parent the sequence and the step that made it ({p.get(FAMILY)}, {p.get(PARENT)})")
        vt = e.timeline(ver)["tracks"][0]["id"]
        notes = [n for n in e.timeline(ver, annotation_kinds=["marker"])["annotations"] if n["target"] == vt]
        c.expect(len(notes) == 1 and notes[0]["start"] == 10 * F, f"its markers copied ({len(notes)})")
        again = e.new_version(ver, "cut v3")
        c.expect(props(again).get(FAMILY) == seq and props(again)[PARENT]["sequence"] == ver, "a version of the version is of the first one's family")
        e.undo()
        e.undo()
        try:
            e.timeline(ver)
            c.expect(False, "one undo step each: undone, the version is gone")
        except Exception:  # noqa: BLE001
            c.expect(len(items(seq)) == 3, "one undo step each: undone, the version is gone, the sequence as it was")

        print("== in a bin")
        from PySide6 import QtWidgets

        from editbrain_shell import layout as L
        from editbrain_shell.__main__ import dark
        from editbrain_shell.shell import Shell
        app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
        dark(app)
        e.set_preference("shell.layout", L.default())
        sh = Shell(e)

        def settle(secs=0.3):
            t0 = time.perf_counter()
            while time.perf_counter() - t0 < secs:
                app.processEvents()
                time.sleep(0.005)
        try:
            settle(1.0)
            other = e.add_sequence("other", (24000, 1001))
            b = e.add_object("editbrain.bin", {"editbrain.name": "Reels", "editbrain.contents": [seq, other]})
            settle(0.5)
            sh.widgets["bins"].instance.open_bin(b)
            settle(0.5)
            pane = sh.widgets[f"bin-{b}"].instance
            pane.select([seq])
            steps = e.project()["undo"]
            made = pane.duplicate()
            settle(0.5)
            contents = e.object(b)["props"]["editbrain.contents"]
            name = e.timeline(made[0])["name"] if made else ""
            c.expect(len(made) == 1 and contents == [seq, made[0], other], f"Duplicate puts the version beside it ({contents})")
            c.expect(name == "cut v2" and pane.chosen() == made and props(made[0]).get(FAMILY) == seq,
                     f"named with the next version number, chosen, of its family ({name!r})")
            c.expect(pane.table.state() == QtWidgets.QAbstractItemView.State.EditingState or pane.views.currentWidget() is not pane.table,
                     "its name open to type")
            app.focusWidget() and app.focusWidget().clearFocus()
            settle(0.2)
            e.undo()
            settle(0.3)
            c.expect(e.object(b)["props"]["editbrain.contents"] == [seq, other] and e.project()["undo"] == steps,
                     "one undo step takes both away")
            seen = []
            real = QtWidgets.QMenu

            class Seen(real):
                def exec(self, *a):
                    seen.extend(x.text() for x in self.actions() + [y for x in self.actions() if x.menu() for y in x.menu().actions()])
            QtWidgets.QMenu = Seen
            try:
                pane.clip_menu(None, seq)
                pane.empty_menu(None)
            finally:
                QtWidgets.QMenu = real
            c.expect(any(t.startswith(key_label("Duplicate (a new version)\tCtrl+D")) for t in seen) and sum(t.startswith("Sequence…") for t in seen) == 2,
                     f"a sequence's right-click: Duplicate with its key, New ▸ Sequence…; on no clip, New ▸ Sequence… ({[t for t in seen if t][:6]})")
        finally:
            sh.quit()
    finally:
        try:
            e.close_project()
        except Exception:  # noqa: BLE001
            pass
        shutil.rmtree(a.dir, ignore_errors=True)
    for f in c.failures:
        print(f"FAIL: {f}")
    print(f"Versions check: {'FAIL' if c.failures else 'PASS'}")
    sys.exit(1 if c.failures else 0)


if __name__ == "__main__":
    main()
