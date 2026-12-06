"""The Compare page in the shell: opened from a bin on two versions, changes watched,
taken and left, follow-up markers, the result's pre-roll and post-roll, and back.

    .venv/bin/python python/compare_shell_check.py --dir /tmp/compare-shell

"Reel 1": four shots of the camera file on V1 and A1, 100 frames each, in a bin; "Reel 1
v2", a new version of it beside it: the second shot's sound at -6 dB, the third cut out,
a fifth overwritten at the end, the first extended by 12 frames, the fourth shortened by 20.
- One chosen: Compare… is grayed, saying why. Both: the Compare page opens (within 1000
  ms), A the older (Reel 1), the source monitor, the record monitor and the Compare panel
  on it; its list has the nine changes in four blocks (the extension, the sound, the
  removal with the shortening after it, the addition), the first chosen and in the
  source monitor as B has it, parked at its loop (2 s handles), the lanes slid into its
  block with the handles; Whole cut shows all of it; Tab shows it as A has it.
- Enter takes it: the result made, "Reel 1 v3", beside Reel 1 in the bin, in the record
  monitor, one undo step for the result and the take; the change taken, and the record
  monitor's loop round it with the result's pre-roll and post-roll (set to 1 s and 3 s).
- Taking the extension on A1 takes it on V1 too. Down to the next to decide and
  Backspace leaves it, and goes on; Backspace on it again: to decide.
- F5 puts a yellow follow-up marker on the result where the change is.
- Enter on a block's own line takes all of it; then the result compares with B by the
  changes still not taken.
- Esc goes back to the layout it came from (the same panels); comparing the same two
  again goes on from there: the result, what was taken and what was left.
- Any two: a cut not made from Reel 1 compares with it, A the first by name, its changes
  matched by clip and range marked likely, the banner saying so; the bar has a button for
  every key; no key is typed into its words.
"""

import argparse
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
import check_media as CM  # noqa: E402
from editbrain.client import Engine  # noqa: E402
from editbrain_shell import layout as L  # noqa: E402
from m7_shell_check import Check, F, LAYOUT, cut  # noqa: E402

FLICKS = 705_600_000


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--socket")
    ap.add_argument("--shot", help="save a picture of the Compare panel here, after the first take")
    a = ap.parse_args()
    os.makedirs(a.dir, exist_ok=True)
    from PySide6 import QtWidgets
    from editbrain_shell import actions as A
    from editbrain_shell import compare as C
    from editbrain_shell.__main__ import dark
    from editbrain_shell.shell import Shell

    c = Check()
    e = Engine(a.socket)
    prefs_back = CM.preferences_kept(e, "shell.", "compare.")
    sh = None
    try:
        _, clip = cut(e, a.dir)
        v1 = e.add_sequence("Reel 1", (24000, 1001))
        e.add_track(v1, "video", "V1")
        e.add_track(v1, "audio", "A1")
        for n, src in enumerate([0, 500, 900, 1300]):
            e.edit_source("overwrite", v1, clip, ["V1", "A1"], src * F, 100 * F, n * 100 * F)
        v2 = e.new_version(v1, "Reel 1 v2")
        t2 = {t["name"]: t for t in e.timeline(v2)["tracks"]}
        e.set_property(t2["A1"]["items"][1]["id"], "editbrain.gain", 0.5)
        e.cut([t2["V1"]["id"], t2["A1"]["id"]], 200 * F, 300 * F)
        e.edit_source("overwrite", v2, clip, ["V1", "A1"], 1700 * F, 100 * F, 300 * F)
        both = [t2["V1"]["id"], t2["A1"]["id"]]
        e.trim([(t, 100 * F, "out") for t in both], 12 * F)  # the first shot extended by 12 frames
        e.trim([(t, 312 * F, "out") for t in both], -20 * F)  # the fourth shortened by 20
        bin_ = e.add_object("editbrain.bin", {"editbrain.name": "Reels", "editbrain.contents": [v1, v2]})
        for k in (C.HANDLES, C.PREROLL, C.POSTROLL, C.LAYOUT):
            e.set_preference(k, remove=True)

        app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
        dark(app)

        def settle(secs=0.3):
            t0 = time.perf_counter()
            while time.perf_counter() - t0 < secs:
                app.processEvents()
                time.sleep(0.005)

        top = L.split("h", [L.tabs(L.panel("reels", "bin", "Reels", bin=bin_)), L.tabs(L.panel("source", "monitor", "Source", monitor="source")),
                            L.tabs(L.panel("record", "monitor", "Record", monitor="record"))], [600, 800, 800])
        edit = {"windows": [{"screen": "", "geometry": [0, 0, 1600, 900], "state": "normal", "page": 0,
                             "pages": [{"title": "Edit", "root": L.split("v", [top, L.tabs(L.panel("timeline", "timeline", "Timeline"))], [1000, 800])}]}]}
        e.set_preference(LAYOUT, edit)
        e.set_monitor("record")
        e.play_sequence(v1)
        e.pause()
        sh = Shell(e)
        settle(1.5)
        before = sorted(sh.widgets)

        def run(action, **args):
            t0 = time.perf_counter()
            A.run(A.Context(sh, sh.focused_panel()), {"action": action, "args": args} if args else action)
            return (time.perf_counter() - t0) * 1000

        def mon(n):
            return next(m for m in e.status().monitors if m.monitor == n)

        rows = {r["id"]: r for r in sh.widgets["reels"].instance.rows_all}
        print("== opening")
        c.expect(C.why_not([rows[v1]]) and C.why_not([rows[v1], rows[v2]]) is None, f"one chosen: Compare… grayed ({C.why_not([rows[v1]])}); two: not")
        ms = run("bin.compare", ids=[v2, v1])
        settle(1.0)
        cp = sh.widgets.get("compare")
        c.expect(cp is not None and ms < 1000 and {"source", "record", "compare"} <= set(sh.widgets), f"the Compare page opens ({ms:.0f} ms, within 1000; {sorted(sh.widgets)})")
        p = cp.instance
        c.expect(p.a == [v1] and p.b == [v2], "A the older: Reel 1, whichever was chosen first")
        n = len(p.c["changes"]) if p.c else 0
        print("  ", [(d["kinds"], (d["b"] or d["a"])["track"]) for d in p.c["changes"]], [b["kinds"] for b in p.c["blocks"]])
        c.expect(n == 9 and len(p.c["blocks"]) == 4 and p.list.topLevelItemCount() == 4, f"nine changes in four blocks ({n}, {len(p.c['blocks']) if p.c else 0}, {p.list.topLevelItemCount()})")
        first = p.c["changes"][p.current] if p.current is not None else {}
        sp = first.get("b") or first.get("a") or {}
        c.expect(p.current is not None and mon(2).sequence == sp.get("sequence"), "the first chosen, in the source monitor as B has it")
        f0 = mon(2).frame
        c.expect(p.loops.get("source", (0, -1, 0))[1] == f0 == max(0, (sp.get("start", 0) - 2 * FLICKS) // F), f"parked at its loop, 2 s before it ({f0})")
        settle(0.4)  # the lanes slide into the first block
        v = p.lanes.view or {}
        blk = p.c["blocks"][first["block"]] if first else {}
        c.expect(v and v["b"][0] <= blk.get("start", 0) - 2 * FLICKS + 1 and v["b"][1] - v["b"][0] < 20 * FLICKS,
                 f"the lanes zoomed into its block, with the 2 s handles ({[(round(x / F)) for x in v.get('b', ())]})")
        # Many tracks no longer hold the page tall (the monitors were a strip): the lanes
        # scroll in their own area, which asks for little height.
        area = p.lanes.parentWidget().parentWidget() if p.lanes.parentWidget() else None
        c.expect(isinstance(area, QtWidgets.QScrollArea) and area.minimumSizeHint().height() < 200,
                 f"the lanes scroll in their own area ({type(area).__name__}, {area.minimumSizeHint().height() if area else None} px asked)")
        run("compare.whole")
        settle(0.4)
        c.expect(p.lanes.view is None, "Whole cut: all of it")
        run("compare.flip")
        settle(0.5)
        c.expect(p.side == "a" and mon(2).sequence == v1, "Tab: as A has it")
        run("compare.flip")
        settle(0.3)

        print("== taking")
        e.set_preference(C.PREROLL, 1.0)
        e.set_preference(C.POSTROLL, 3.0)
        undo_before = e.project()["undo"]
        key = first["key"]
        run("compare.take")
        settle(1.0)
        seqs = {s["name"]: s["id"] for s in e.project()["sequences"]}
        res = seqs.get("Reel 1 v3")
        contents = e.object(bin_)["props"]["editbrain.contents"]
        c.expect(res and p.result == [res] and contents == [v1, res, v2], f"the result made, Reel 1 v3, beside Reel 1 in the bin ({contents})")
        c.expect(key in p.taken and mon(1).sequence == res, "the change taken, the result in the record monitor")
        line = p.what.text().splitlines()[-1] if p.what.text() else ""
        c.expect(line.startswith("Sync"), f"the true state of sync shown once there is a result ({line})")
        e.undo()
        settle(0.5)
        gone = "Reel 1 v3" not in {s["name"] for s in e.project()["sequences"]}
        c.expect(gone and e.project()["undo"] == undo_before, "one undo step for the result and the take")
        e.redo()
        settle(0.8)
        loop = p.loops.get("record")
        got = p.in_result(first)
        want = (res, max(0, (got[1] - FLICKS) // F), (got[2] + 3 * FLICKS) // F + 1) if got else None
        c.expect(loop is not None and loop == want, f"the record monitor loops round it with 1 s pre-roll, 3 s post-roll ({loop}, {want})")

        if a.shot:  # zoomed into the third block: the removal and the shortening after it
            p.choose_change(p.c["blocks"][2]["changes"][0])
            settle(0.6)
            cp.grab().save(a.shot)

        print("== leaving")
        run("compare.next")
        while p.status(p.c["changes"][p.current]) != "decide":  # its picture came with the first: taken too
            run("compare.next")
        settle(0.3)
        nxt = p.c["changes"][p.current]["key"]
        run("compare.leave")
        settle(0.3)
        c.expect(nxt in p.left and p.c["changes"][p.current]["key"] != nxt, "Backspace leaves it and goes on")
        run("compare.previous")
        run("compare.leave")
        c.expect(nxt not in p.left, "on one left: to decide again")
        run("compare.leave")

        print("== follow-up")
        p.choose_change(next(i for i, d in enumerate(p.c["changes"]) if d["key"] == key))
        settle(0.3)
        run("compare.follow_up")
        settle(0.4)
        mk = [m for m in e.markers(res)["markers"] if m.get("name") == "follow-up"]
        c.expect(len(mk) == 1 and mk[0]["colour"] == "yellow", f"F5: a yellow follow-up marker on the result ({mk})")

        print("== a block")
        blk = next(i for i in range(p.list.topLevelItemCount()) if p.list.topLevelItem(i).data(0, 256)[1] == p.c["blocks"][-1]["id"])
        p.list.setCurrentItem(p.list.topLevelItem(blk))
        run("compare.take")
        settle(1.0)
        left = {d["key"] for d in e.compare(res, v2)["changes"]}
        want = {d["key"] for d in p.c["changes"]} - p.taken
        c.expect(all(k in p.taken for k in (p.c["changes"][m]["key"] for m in p.c["blocks"][-1]["changes"])) and left == want,
                 f"Enter on a block takes all of it; the result differs from B by what is not taken ({len(left)}, {len(want)})")

        print("== back")
        taken, lefts = set(p.taken), set(p.left)
        ms = run("compare.done")
        settle(1.0)
        c.expect(sorted(sh.widgets) == before and ms < 1000, f"Esc: back to the layout it came from ({ms:.0f} ms)")
        run("compare.open", ids=[v1, v2], bin=bin_)
        settle(1.0)
        p = sh.widgets["compare"].instance
        c.expect(p.result == [res] and p.taken == taken and p.left == lefts, "comparing again goes on: the result, what was taken and left")
        run("compare.done")
        settle(0.5)

        print("== any two")
        # A cut not made from Reel 1 (as two cuts brought in from Avid are): the same clip,
        # its first shot (shorter) and Reel 1's third, then a new one.
        other = e.add_sequence("Another cut 2", (24000, 1001))
        e.add_track(other, "video", "V1")
        e.add_track(other, "audio", "A1")
        for n, (src, dur) in enumerate([(0, 80), (900, 100), (2100, 100)]):  # the first shot shorter
            e.edit_source("overwrite", other, clip, ["V1", "A1"], src * F, dur * F, sum((80, 100, 100)[:n]) * F)
        e.set_property(bin_, "editbrain.contents", [v1, v2, other])
        settle(1.0)
        rows = {r["id"]: r for r in sh.widgets["reels"].instance.rows_all}
        c.expect(C.why_not([rows[other], rows[v1]]) is None, "two not made from one another: Compare… not grayed")
        run("bin.compare", ids=[v1, other])
        settle(1.0)
        p = sh.widgets["compare"].instance
        c.expect(p.unrelated and p.a == [other] and p.b == [v1], f"A the first by name, numbers as numbers: Another cut 2 ({p.a}, {p.b})")
        n = len(p.c["changes"]) if p.c else 0
        likely = sum(1 for d in (p.c or {}).get("changes", []) if d.get("likely"))
        c.expect(n > 0 and likely > 0, f"its changes found, those matched by clip and range marked likely ({n}, {likely})")
        said = p.banner.text.text()
        c.expect("weren't made from one another" in said, f"the banner says how they are matched ({said[:80]}…)")
        from editbrain_shell import controls as CT
        cmds = {b.command for b in p.bar.findChildren(CT.Button)}
        keys = {v for k, v in p.keys.items()} - {"compare.done"}
        c.expect(keys <= cmds, f"a button for every key in the bar ({sorted(keys - cmds)} missing)")
        c.expect(all("Enter" not in t and "Backspace" not in t for t in (p.doing.text(), said)), "no keys typed into its words")
        run("compare.done")
        settle(0.5)
    finally:
        if sh is not None:
            sh.quit()
        prefs_back.put_back()
        e.close_project()
    print(f"Compare shell check: {'PASS' if not c.failures else 'FAIL'}")
    sys.exit(1 if c.failures else 0)


if __name__ == "__main__":
    main()
