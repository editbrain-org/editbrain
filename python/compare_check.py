"""Two versions of a cut compared by what is in them (CompareSequences), in the engine.

    .venv/bin/python python/compare_check.py --dir /tmp/compare

"v1": four shots of the camera file on V1 and A1, 100 frames each (its frames 0, 500,
900 and 1300 on), with a sequence marker "Scene 2" on the fourth (300; 200 once the
third is cut out). "v2", a new version of it:
the first shot split by an Add Edit, the second's sound at -6 dB, the third cut out (what
followed closes up), and a fifth shot overwritten at the end.
- v1 against itself: nothing.
- v1 against v2:
  - the Add Edit is no difference (the split shot one piece, both its items given);
  - the second shot: sound on A1 only, its gain [null, ~0.5];
  - the third: removed on V1 and A1, where it would have been in v2 (200), under Scene 2;
  - the fourth not moved, though it now starts 100 frames earlier;
  - the fifth: added on V1 and A1, in Scene 2's block with the third;
  - every shot in both a pair, the changed ones naming their change.
- Taking: a new version of v1 with v2's sound change taken (by its key, one undo step)
  has only that; then the rest taken, it compares the same as v2; one undo goes back
  to the first take. Each change's key finds it again after the others moved.
- Three-way: "ours", a version of v1 with the second and fourth shots' sound changed,
  against v2 from base v1: v2's five changes, ours two, and one conflict (both changed
  the second shot's sound).
- As it was: v1 cut at its head after a marked point; a version of v1 as it was then (by
  step or by the named version) shows that trim, picture and sound, and names v1 at
  that step as its parent.
- The answer for a 400-shot reel against a recut of it comes in under 100 ms.
- A sequence that is not there, or an empty side: refused.
"""

import argparse
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
from editbrain.client import Engine  # noqa: E402
from m7_shell_check import Check, F, cut  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--socket")
    a = ap.parse_args()
    os.makedirs(a.dir, exist_ok=True)
    c = Check()
    e = Engine(a.socket)
    try:
        _, clip = cut(e, a.dir)

        def reel(name, shots):
            s = e.add_sequence(name, (24000, 1001))
            e.add_track(s, "video", "V1")
            e.add_track(s, "audio", "A1")
            for n, src in enumerate(shots):
                e.edit_source("overwrite", s, clip, ["V1", "A1"], src * F, 100 * F, n * 100 * F)
            return s

        def tracks(s):
            return {t["name"]: t for t in e.timeline(s)["tracks"]}

        v1 = reel("v1", [0, 500, 900, 1300])
        e.add_marker(v1, 300 * F, "red", "Scene 2", "")
        v2 = e.new_version(v1, "v2")
        t2 = tracks(v2)
        e.add_edit([t2["V1"]["id"], t2["A1"]["id"]], 50 * F)
        e.set_property(tracks(v2)["A1"]["items"][2]["id"], "editbrain.gain", 0.5)
        e.cut([t2["V1"]["id"], t2["A1"]["id"]], 200 * F, 300 * F)
        e.edit_source("overwrite", v2, clip, ["V1", "A1"], 1700 * F, 100 * F, 300 * F)

        print("== v1 against itself")
        r = e.compare(v1, v1)
        c.expect(not r["changes"] and not r["blocks"] and len(r["pairs"]) == 8, f"nothing ({len(r['changes'])} changes, {len(r['pairs'])} pairs)")

        print("== v1 against v2")
        r = e.compare(v1, [v2])
        ch = r["changes"]
        print("  ", [(d["kinds"], (d["a"] or d["b"])["track"], (d["b"] or {}).get("start", 0) // F) for d in ch])
        split = next((p for p in r["pairs"] if len(p["b"]) == 2), None)
        c.expect(split is not None and split["change"] is None and sum(len(p["b"]) == 2 for p in r["pairs"]) == 2,
                 "the Add Edit is no difference: the split shot one piece on each track")
        sound = [d for d in ch if "sound" in d["kinds"]]
        gain = sound[0]["detail"]["sound"].get("editbrain.gain") if sound else None
        c.expect(len(sound) == 1 and sound[0]["kinds"] == ["sound"] and sound[0]["b"]["track"] == "A1" and gain and gain[0] is None and abs(gain[1] - 0.5) < 1e-6,
                 f"the second shot: sound on A1 only ({[d['kinds'] for d in sound]}, {gain})")
        gone = [d for d in ch if d["kinds"] == ["removed"]]
        blk = r["blocks"][gone[0]["block"]] if gone else {}
        c.expect(sorted(d["a"]["track"] for d in gone) == ["A1", "V1"] and all(d["a"]["start"] == 200 * F for d in gone)
                 and blk.get("start") == 200 * F and blk.get("marker") == "Scene 2",
                 f"the third: removed on V1 and A1 where it would have been, under Scene 2 ({blk})")
        c.expect(not any("moved" in d["kinds"] for d in ch), "the fourth not moved, though it starts 100 frames earlier")
        new = [d for d in ch if d["kinds"] == ["added"]]
        c.expect(sorted(d["b"]["track"] for d in new) == ["A1", "V1"] and all(d["b"]["start"] == 300 * F for d in new),
                 f"the fifth: added on V1 and A1 ({[(d['b']['track'], d['b']['start'] // F) for d in new]})")
        c.expect(len(ch) == 5 and new and gone and new[0]["block"] == gone[0]["block"] and len(r["blocks"]) == 2 and r["blocks"][1]["kinds"] == {"removed": 2, "added": 2},
                 f"five changes in two blocks, Scene 2's with the third and fifth ({len(ch)}, {[b['kinds'] for b in r['blocks']]})")
        c.expect(len(r["pairs"]) == 6 and sum(p["change"] is not None for p in r["pairs"]) == 1, f"six pieces matched, one changed ({len(r['pairs'])})")
        c.expect(r["tracks"] == [], "the same tracks")

        print("== taking")
        res = e.new_version(v1, "v1 merged")
        first = e.compare(res, v2)
        snd = next(d["key"] for d in first["changes"] if "sound" in d["kinds"])
        r = e.take_changes(res, v2, [snd])
        after = e.compare(res, v2)
        c.expect(len(after["changes"]) == len(first["changes"]) - 1 and snd not in [d["key"] for d in after["changes"]] and r["warnings"] == [],
                 f"the sound change taken, the rest left ({len(first['changes'])} then {len(after['changes'])})")
        e.take_changes(res, v2, [d["key"] for d in after["changes"]])
        same = e.compare(res, v2)
        c.expect(not same["changes"], f"the rest taken: the same as v2 ({[d['kinds'] for d in same['changes']]})")
        e.undo()
        c.expect(len(e.compare(res, v2)["changes"]) == len(after["changes"]), "one undo: back to the first take")
        c.expect(not e.compare(v1, v1)["changes"] and len(e.compare(v1, v2)["changes"]) == len(first["changes"]), "v1 and v2 as they were")

        print("== three-way")
        ours = e.new_version(v1, "v1 ours")
        to = tracks(ours)
        e.set_property(to["A1"]["items"][1]["id"], "editbrain.gain", 0.25)
        e.set_property(to["A1"]["items"][3]["id"], "editbrain.gain", 2.0)
        r3 = e.compare(ours, v2, base=v1)
        mine = r3.get("ours", {}).get("changes", [])
        snd = next((d for d in r3["changes"] if "sound" in d["kinds"]), {})
        c.expect(len(mine) == 2 and len(r3["changes"]) == 5 and r3["a"] == [ours], f"theirs against the base, ours too ({len(r3['changes'])}, {len(mine)})")
        c.expect(len(snd.get("conflicts", [])) == 1 and sum(bool(d.get("conflicts")) for d in r3["changes"]) == 1,
                 f"both changed the second shot's sound: one conflict ({[d.get('conflicts') for d in r3['changes']]})")

        print("== as it was")
        then = e.project()["head"]
        e.mark_version("before the trims")
        t1 = tracks(v1)
        e.add_edit([t1["V1"]["id"], t1["A1"]["id"]], 20 * F)
        e.cut([t1["V1"]["id"], t1["A1"]["id"]], 0, 10 * F)
        old = e.new_version(v1, "v1 as it was", at=then)
        named = e.new_version(v1, "v1 named", as_of="before the trims")
        past = e.compare(v1, old)
        c.expect(len(past["changes"]) == 2 and all(d["kinds"] == ["trimmed"] for d in past["changes"]),
                 f"v1 against itself as it was: its head trim, picture and sound ({[d['kinds'] for d in past['changes']]})")
        c.expect(not e.compare(old, named)["changes"], "by step or by named version: the same")
        par = next(s for s in e.project()["sequences"] if s["id"] == old)["props"].get("editbrain.parent") or {}
        c.expect(par.get("sequence") == v1 and par.get("at") == then + 1, f"its parent: v1 at that step ({par})")

        print("== a long reel")
        big = reel("big", [(n * 7) % 2300 for n in range(400)])
        e.add_edit([tracks(big)["V1"]["id"], tracks(big)["A1"]["id"]], 50 * F)
        big2 = e.new_version(big, "big v2")
        tb = tracks(big2)
        for n in range(0, 380, 20):
            e.cut([tb["V1"]["id"], tb["A1"]["id"]], n * 95 * F, (n * 95 + 3) * F)
        t0 = time.perf_counter()
        r = e.compare(big, big2)
        ms = (time.perf_counter() - t0) * 1e3
        c.expect(ms < 100 and len(r["changes"]) > 0, f"answered in {ms:.0f} ms ({len(r['changes'])} changes, {len(r['blocks'])} blocks)")

        print("== refused")
        for args, why in (((v1, [999999]), "a sequence that is not there"), (([], v2), "an empty side")):
            try:
                e.compare(*args)
                c.expect(False, f"{why}: refused")
            except Exception as x:
                c.expect(True, f"{why}: refused ({str(x)[:60]})")
    finally:
        e.close_project()
    print(f"Compare check: {'PASS' if not c.failures else 'FAIL'}")
    sys.exit(1 if c.failures else 0)


if __name__ == "__main__":
    main()
