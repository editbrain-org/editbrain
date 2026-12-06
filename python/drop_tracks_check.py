"""Drops onto the timeline: the pointer decides where, a lock refuses (a drop
does not move to the tracks that are on).

    .venv/bin/python python/drop_tracks_check.py --dir /tmp/drop_tracks

The shell check's camera file cut in on V1 and A1, with V2 and A2 added. V1 and A1
locked, their selectors off:
- The source's clip dropped as an overwrite over V2 lands on V2 and A2 (the track under
  the pointer, the sound as many tracks on); V1 and A1 exactly as they were; one undo
  step.
- Dropped as an insert over V2: refused, saying V1 is locked (an insert would push it).
- Dropped over V1 (locked): refused, saying so; nothing changes.
- V1 and A1 not locked, only off: a drop over V1 lands on V1 and A1 (selectors and the
  patch never enter a drop).
- A splice-in from the keys (not a drop) with A2's selector off leaves the sound out, as
  Avid does: a selector off means "not there"; only a locked track moves it on.
"""

import argparse
import os
import sys
import types

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
from editbrain.client import Engine  # noqa: E402
from m7_shell_check import Check, F, cut  # noqa: E402

LOCKED = "editbrain.locked"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--socket")
    a = ap.parse_args()
    os.makedirs(a.dir, exist_ok=True)
    from editbrain_shell import actions as A

    c = Check()
    e = Engine(a.socket)
    try:
        seq, clip = cut(e, a.dir)
        e.add_track(seq, "video", "V2")
        e.add_track(seq, "audio", "A2")
        ids = {t["name"]: t["id"] for t in e.timeline(seq, end=-1)["tracks"]}
        e.set_monitor("record")
        e.play_sequence(seq)
        e.pause()

        def layout():
            return {t["name"]: [(round(i["start"] / F), round(i["dur"] / F)) for i in t["items"]] for t in e.timeline(seq)["tracks"]}

        rate = e.sequence_format(seq)["rate"]
        mon = {"source": types.SimpleNamespace(clip=clip, sequence=0, frame=0, rate_num=rate[0], rate_den=rate[1]),
               "record": types.SimpleNamespace(clip=0, sequence=seq, frame=0, rate_num=rate[0], rate_den=rate[1])}
        ctx = types.SimpleNamespace(engine=e, shell=None, monitor=lambda m: mon[m])
        e.set_marks(clip, mark_in=10 * F, mark_out=58 * F)  # 48 frames

        def setup(lock):
            for n in ("V1", "A1"):
                e.set_property(ids[n], LOCKED, True) if lock else e.set_property(ids[n], LOCKED, remove=True)
            e.set_view(seq, A.TRACKS_OFF, [ids["V1"], ids["A1"]])
            e.set_marks(clip, mark_in=10 * F, mark_out=58 * F)

        def drop(kind, lane, label, lands=("V2", "A2")):
            before, version = layout(), e.project()["version"]
            try:
                A.source_drop(ctx, at=500 * F, kind=kind, track=ids[lane])
            except Exception as ex:  # noqa: BLE001
                c.expect(False, f"{label}: made ({ex})")
                return
            after = layout()
            new = {n: [x for x in after[n] if x not in before[n]] for n in after}
            c.expect(all((500, 48) in new[n] for n in lands), f"{label}: on {' and '.join(lands)} ({new})")
            others = [n for n in ("V1", "A1", "V2", "A2") if n not in lands]
            c.expect(all(after[n] == before[n] for n in others), f"{label}: {' and '.join(others)} exactly as they were")
            c.expect(e.project()["version"] == version + 1, f"{label}: one undo step")
            e.undo()
            c.expect(layout() == before, f"{label}: undone, as it was")

        def refused(kind, lane, label, says):
            before = layout()
            try:
                A.source_drop(ctx, at=500 * F, kind=kind, track=ids[lane])
                c.expect(False, f"{label}: refused")
            except Exception as ex:  # noqa: BLE001
                c.expect(says in str(ex) and layout() == before, f"{label}: refused, saying so, nothing changed ({ex})")

        print("== V1 and A1 locked")
        setup(lock=True)
        drop("overwrite", "V2", "overwritten over V2")
        refused("insert", "V2", "spliced in over V2", "V1 is locked")
        refused("overwrite", "V1", "dropped over V1 (locked)", "V1 is locked")

        print("== V1 and A1 only off")
        setup(lock=False)
        drop("overwrite", "V1", "overwritten over V1 (off, unlocked)", lands=("V1", "A1"))

        print("== from the keys, A2 off")
        e.set_view(seq, A.TRACKS_OFF, [ids["A2"]])
        e.set_view(seq, A.PATCH, {"V1": ids["V2"], "A1": ids["A2"]})
        e.set_marks(clip, mark_in=10 * F, mark_out=58 * F)
        e.set_marks(seq, mark_in=500 * F)
        before = layout()
        e.edit_by_marks("insert", sequence=seq, source=clip)
        after = layout()
        new = {n: [x for x in after[n] if x not in before[n]] for n in after}
        c.expect(new["V2"] == [(500, 48)] and (500, 48) not in after["A2"] + after["A1"], f"a splice-in from the keys with A2 off leaves the sound out (V1 and A1, unlocked, move to keep in step) ({new})")
        e.undo()
        e.set_view(seq, A.PATCH, remove=True)
        e.set_view(seq, A.TRACKS_OFF, remove=True)
    finally:
        e.close_project()
    print(f"Drop tracks check: {'PASS' if not c.failures else 'FAIL'}")
    sys.exit(1 if c.failures else 0)


if __name__ == "__main__":
    main()
