"""Marks go with the edit that clears them.

    .venv/bin/python python/marks_undo_check.py --dir /tmp/marks_undo

- Marks set by hand are never an undo step: undo steps back over the edit before them,
  leaving the marks as set.
- A mark change inside a transaction goes with its edits: a lift that clears the record
  marks, undone, brings back the clips and the marks together; redone, the marks are
  cleared again. The stream says so as it does for any mark change.
- Aborted, a transaction's marks are put back as they were.
- A new edit after an undo forgets the marks of the steps it replaced (redo is gone).
- The shell's Lift, through the action, is one undo step that brings its marks back.
- Kept in the project: closed and opened again, undo still brings the marks back.
"""

import argparse
import os
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
from editbrain.client import Engine  # noqa: E402
from m7_shell_check import Check  # noqa: E402

F = 705_600_000 // 24  # flicks a frame at 24


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--socket")
    a = ap.parse_args()
    shutil.rmtree(a.dir, ignore_errors=True)
    os.makedirs(a.dir)
    c = Check()
    e = Engine(a.socket)
    path = os.path.join(a.dir, "marks.ebp")
    try:
        e.close_project()
        e.open_project(path)
        seq = e.add_sequence("marks", (24, 1))
        v1 = e.add_track(seq, "video", "V1")
        e.insert(v1, 0, "check:marks", 0, 100 * F)

        def spans():
            return [(i["start"] // F, (i["start"] + i["dur"]) // F) for i in e.timeline(seq)["tracks"][0]["items"]]

        e.set_marks(seq, mark_in=10 * F, mark_out=20 * F)
        e.undo()
        c.expect(e.marks(seq) == (10 * F, 20 * F) and spans() == [], f"marks set by hand are no undo step: undo took the insert back and left them ({e.marks(seq)}, {spans()})")
        e.redo()

        def lift(label="Lift"):
            e.begin(label=label)
            e.lift(v1, 10 * F, 20 * F)
            e.set_marks(seq, clear_in=True, clear_out=True)
            e.commit()

        lift()
        c.expect(e.marks(seq) == (None, None) and spans() == [(0, 10), (20, 100)], f"lifted, the marks cleared ({e.marks(seq)}, {spans()})")
        e.undo()
        c.expect(e.marks(seq) == (10 * F, 20 * F) and spans() == [(0, 100)], f"undone, the clip and the marks come back together ({e.marks(seq)}, {spans()})")
        e.redo()
        c.expect(e.marks(seq) == (None, None) and spans() == [(0, 10), (20, 100)], f"redone, the marks are cleared again ({e.marks(seq)}, {spans()})")

        e.set_marks(seq, mark_in=30 * F, mark_out=40 * F)
        e.begin(label="tried")
        e.lift(v1, 30 * F, 40 * F)
        e.set_marks(seq, clear_in=True, clear_out=True)
        e.abort()
        c.expect(e.marks(seq) == (30 * F, 40 * F) and spans() == [(0, 10), (20, 100)], f"aborted, the marks are as they were ({e.marks(seq)})")

        e.undo()  # the first lift
        e.set_marks(seq, mark_in=50 * F, mark_out=60 * F)
        e.insert(v1, 100 * F, "check:marks", 0, 10 * F)  # replaces the lift's step
        e.undo()
        c.expect(e.marks(seq) == (50 * F, 60 * F), f"a new edit after an undo forgets the replaced step's marks: undoing it leaves the marks ({e.marks(seq)})")

        # Kept in the project.
        e.set_marks(seq, mark_in=70 * F, mark_out=80 * F)
        e.begin(label="Lift")
        e.lift(v1, 70 * F, 80 * F)
        e.set_marks(seq, clear_in=True, clear_out=True)
        e.commit()
        e.close_project()
        e.open_project(path)
        e.undo()
        c.expect(e.marks(seq) == (70 * F, 80 * F) and spans() == [(0, 100)], f"closed and opened again, undo still brings them back ({e.marks(seq)}, {spans()})")

        # The engine's Lift by the marks.
        e.set_view(seq, "timeline.tracks_off", remove=True)
        e.set_marks(seq, mark_in=5 * F, mark_out=15 * F)
        e.remove_by_marks(sequence=seq)
        c.expect(e.marks(seq) == (None, None) and spans() == [(0, 5), (15, 100)], f"Lift by the marks clears the marks ({e.marks(seq)}, {spans()})")
        e.undo()
        c.expect(e.marks(seq) == (5 * F, 15 * F) and spans() == [(0, 100)], f"one undo brings back the clip and its marks ({e.marks(seq)}, {spans()})")
        e.set_view(seq, "timeline.tracks_off", [v1])
        try:
            e.remove_by_marks(sequence=seq)
            why = "made"
        except Exception as ex:  # noqa: BLE001
            why = str(ex)
        e.set_view(seq, "timeline.tracks_off", remove=True)
        c.expect("select the tracks" in why and e.marks(seq) == (5 * F, 15 * F) and spans() == [(0, 100)],
                 f"with no track's selector on it is refused and changes nothing, marks included ({why}; {e.marks(seq)}, {spans()})")
    finally:
        try:
            e.close_project()
        except Exception:  # noqa: BLE001
            pass
    for f in c.failures:
        print(f"FAIL: {f}")
    print(f"Marks undo check: {'FAIL' if c.failures else 'PASS'}")
    sys.exit(1 if c.failures else 0)


if __name__ == "__main__":
    main()
