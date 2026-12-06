"""Sub-masters in the shell: the command, how one is drawn, and its right-click.

    .venv/bin/python python/sub_master_shell_check.py --dir /tmp/sub-master-shell

The shell check's camera file on V1 and A1, and again on V2.
- Make sub-master with no marks is refused, saying to mark the stretch.
- With in and out marked and V1 and V2 on, Sequence ▸ Render ▸ Make sub-master… (its box
  answered here) makes it: an item on a new track V3 over the marks, the timeline
  knowing it as a sub-master, not out of date; the menu bar has the command.
- Its box asks a name, sound too, and where it goes, with one primary button.
- An edit under it marks it out of date in the timeline; Make again makes it current.
- Its right-click has the Sub-master entries; Show what it was made from marks its
  stretch; Take away removes it and its track, and Undo brings it back.
"""

import argparse
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
from editbrain.client import Engine  # noqa: E402
from editbrain_shell import layout as L  # noqa: E402
from m7_shell_check import Check, F, LAYOUT, cut  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--socket")
    a = ap.parse_args()
    os.makedirs(a.dir, exist_ok=True)
    from PySide6 import QtWidgets
    from editbrain_shell import actions as A
    from editbrain_shell import controls as C
    from editbrain_shell import sub_master as SUB
    from editbrain_shell.__main__ import dark
    from editbrain_shell.shell import Shell

    c = Check()
    e = Engine(a.socket)
    saved = e.preferences("shell.") | e.preferences("timeline.")
    sh = None
    try:
        seq, clip = cut(e, a.dir)
        v2 = e.add_track(seq, "video", "V2")
        e.edit_source("overwrite", seq, clip, ["V1"], 900 * F, 60 * F, 30 * F, patch={"V1": v2})
        a1 = next(t["id"] for t in e.timeline(seq)["tracks"] if t["label"] == "A1")
        e.set_view(seq, A.TRACKS_OFF, [a1])  # V1 and V2 on

        app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
        dark(app)

        def settle(secs=0.3):
            t0 = time.perf_counter()
            while time.perf_counter() - t0 < secs:
                app.processEvents()
                time.sleep(0.005)

        e.set_preference(LAYOUT, L.default())
        e.set_monitor("record")
        e.play_sequence(seq)
        e.pause()
        sh = Shell(e)
        settle(1.5)
        tl = sh.widgets["timeline"].instance

        def run(action, **args):
            A.run(A.Context(sh, sh.focused_panel()), {"action": action, "args": args} if args else action)

        def made(n, secs=120):
            t0 = time.time()
            while time.time() - t0 < secs:
                settle(0.2)
                if len(e.sub_masters(seq)) == n and not any(r.state in ("queued", "running") for r in e.status().renders):
                    settle(0.6)
                    return True
            return False

        print("== asked")
        try:
            tl.make_sub_master(name="x", sound=False, in_cut=True)
            c.expect(False, "with no marks, refused")
        except RuntimeError as ex:
            c.expect("mark in and out" in str(ex), f"with no marks, refused ({ex})")
        c.expect(any(n == "timeline.make_sub_master" for _q, n in sh.menu_items), "the menu bar has Make sub-master…")
        box = SUB.Box(tl.ctx, None, "cut sub-master 1", "00:00:01:00 to 00:00:03:00 of cut", "V2, V1")
        texts = [b.text() for b in box.findChildren(C.Button)]
        c.expect(box.values() == {"name": "cut sub-master 1", "sound": False, "in_cut": True} and texts == ["Cancel", "Make"],
                 f"its box: the name, picture only and in the cut to start; Cancel, then Make ({box.values()}, {texts})")
        box.deleteLater()

        print("== made")
        e.set_marks(seq, 24 * F, 72 * F)
        settle(0.4)
        tl.make_sub_master(name="cut sub-master 1", sound=False, in_cut=True)
        c.expect(made(1), "made, its render done")
        v3 = next((t for t in tl.tracks if t["label"] == "V3"), None)
        it = (v3 or {}).get("items") or [None]
        c.expect(v3 is not None and len(v3["items"]) == 1 and SUB.is_one(it[0]) and it[0]["start"] == 24 * F and it[0]["dur"] == 48 * F,
                 f"an item on a new track V3 over the marks ({v3 and [(i['start'] // F, i['dur'] // F) for i in v3['items']]})")
        c.expect(tl.sub_masters == {it[0]["id"]: False}, f"the timeline knows it, current ({tl.sub_masters})")
        tl.canvas.grab()

        print("== out of date, and made again")
        under = next(t for t in tl.tracks if t["label"] == "V2")["items"][0]["id"]
        e.set_property(under, "editbrain.off", True)
        settle(0.8)
        c.expect(tl.sub_masters.get(it[0]["id"]) is True, f"an edit under it: out of date in the timeline ({tl.sub_masters})")
        tl.canvas.grab()
        run("timeline.sub_master_again", item=it[0]["id"])
        t0 = time.time()
        while time.time() - t0 < 120 and (any(tl.sub_masters.values()) or it[0]["id"] in tl.sub_masters):
            settle(0.3)
        c.expect(len(tl.sub_masters) == 1 and not any(tl.sub_masters.values()), f"Make again: current ({tl.sub_masters})")
        item = next(iter(tl.sub_masters))

        print("== its right-click")
        v3 = next(t for t in tl.tracks if t["label"] == "V3")
        hit = (v3, v3["items"][0])
        m = tl.canvas.clip_menu(hit, v3, 30 * F)
        names = {q.data() for sub in [m.q] + m.q.findChildren(QtWidgets.QMenu) for q in sub.actions()}
        want = {"timeline.sub_master_again", "timeline.sub_master_show", "timeline.sub_master_send", "timeline.sub_master_take_away"}
        c.expect(want <= names, f"the Sub-master entries ({sorted(n for n in names if n and 'sub_master' in str(n))})")
        e.set_marks(seq, clear_in=True, clear_out=True)
        settle(0.2)
        run("timeline.sub_master_show", item=item)
        settle(0.4)
        st = tl.ctx.monitors["record"]
        c.expect((st.mark_in, st.mark_out) == (24 * F, 72 * F), f"Show what it was made from marks its stretch ({st.mark_in}, {st.mark_out})")
        run("timeline.sub_master_take_away", item=item)
        settle(0.8)
        c.expect(not e.sub_masters(seq) and not any(t["label"] == "V3" for t in tl.tracks), "Take away: out of the cut, its track with it")
        e.undo()
        settle(0.8)
        c.expect(len(e.sub_masters(seq)) == 1 and any(t["label"] == "V3" for t in tl.tracks), "Undo brings it back")
    finally:
        if sh is not None:
            sh.quit()
        for k, v in saved.items():
            e.set_preference(k, v)
        e.close_project()
    print(f"Sub-master shell check: {'PASS' if not c.failures else 'FAIL'}")
    sys.exit(1 if c.failures else 0)


if __name__ == "__main__":
    main()
