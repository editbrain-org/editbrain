"""Sub-masters: a stretch of some tracks rendered to one clip and cut in above.

    .venv/bin/python python/sub_master_check.py --dir /tmp/sub-master

The shell check's camera file on V1 and A1, and again on a second picture track, V2.
- A sub-master of frames 24 to 72 of V1 and V2: when its render is done its clip is in
  the bin "Sub-masters", named as asked, its file a copy in the project's library (none
  left in this machine's cache), and it is cut in on a new picture track above, V3, over
  that stretch, V1 and V2 as they were under it: one undo step, which Undo takes back whole.
- GetSubMasters lists it, not out of date; an edit to V2 inside its stretch makes it out
  of date, one outside does not; Undo makes it current again.
- Made again, the same item plays a new clip of the stretch as it is now, and is current.
- In a bin only (in_cut false): its clip, and nothing cut in.
- A sub-master of sound tracks alone is refused; a track of another sequence is refused.
"""

import argparse
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
from editbrain.client import Engine, EngineError  # noqa: E402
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
        seq, clip = cut(e, a.dir)
        v2 = e.add_track(seq, "video", "V2")
        e.edit_source("overwrite", seq, clip, ["V1"], 900 * F, 60 * F, 30 * F, patch={"V1": v2})
        tracks = lambda: {t["label"]: t for t in e.timeline(seq)["tracks"]}  # noqa: E731
        v1 = tracks()["V1"]["id"]
        a1 = tracks()["A1"]["id"]
        from editbrain import runtime
        cache = os.path.join(runtime.cache_dir(), "sub-masters")

        def done(job, secs=180):
            t0 = time.time()
            while time.time() - t0 < secs:
                j = next((r for r in e.status().renders if r.id == job), None)
                if j is None or j.state in ("failed", "cancelled") or (j.state == "done" and ("in Sub-masters" in j.note or "not put in" in j.note)):
                    return j
                time.sleep(0.1)
            return j

        def bins():
            return {o["props"].get("editbrain.name"): o for o in e.objects(kinds=["editbrain.bin"])}

        print("== made and cut in")
        before = e.steps()["head"]
        j = done(e.make_sub_master(seq, 24, 72, tracks=[v1, v2], name="Reel 1 sub-master 1"))
        c.expect(j is not None and j.state == "done" and "in Sub-masters" in j.note, f"rendered and put in its bin ({j and (j.state, j.note)})")
        held = bins().get("Sub-masters", {}).get("props", {}).get("editbrain.contents") or []
        made = e.objects(ids=held) if held else []
        c.expect(len(made) == 1 and made[0]["props"].get("editbrain.name") == "Reel 1 sub-master 1" and made[0]["props"].get("editbrain.sub_master") is True,
                 f"its clip in the bin Sub-masters, named as asked ({[m['props'].get('editbrain.name') for m in made]})")
        info = e.clips(ids=held)[0] if held else {}
        left = os.listdir(cache) if os.path.isdir(cache) else []
        c.expect(not any(n.startswith("Reel 1 sub-master 1") for n in left), f"nothing of it left in this machine's cache ({left})")
        t = tracks()
        v3 = t.get("V3", {})
        its = v3.get("items") or []
        c.expect(len(its) == 1 and its[0]["start"] == 24 * F and its[0]["dur"] == 48 * F and its[0]["source"]["Clip"]["clip"] == held[0],
                 f"cut in on a new track above, over its stretch ({[(i['start'] // F, i['dur'] // F) for i in its]}; {info.get('tracks')})")
        c.expect(len(t["V1"]["items"]) == 1 and len(t["V2"]["items"]) == 1 and t["V2"]["items"][0]["start"] == 30 * F, "what it was made of left as it was under it")
        c.expect(e.steps()["head"] == before + 1 and e.steps()["steps"][-1]["label"] == "sub-master Reel 1 sub-master 1", f"one undo step ({e.steps()['steps'][-1]['label']!r})")

        print("== out of date")
        rows = e.sub_masters(seq)
        c.expect(len(rows) == 1 and rows[0]["item"] == its[0]["id"] and rows[0]["tracks"] == [v1, v2] and rows[0]["from"] == 24 * F and not rows[0]["out_of_date"],
                 f"listed with what it was made of, current ({rows})")
        e.set_property(t["V2"]["items"][0]["id"], "editbrain.off", True)
        c.expect(e.sub_masters(seq)[0]["out_of_date"], "an edit to V2 inside its stretch: out of date")
        e.undo()
        c.expect(not e.sub_masters(seq)[0]["out_of_date"], "undone: current again")
        e.add_marker(seq, 2000 * F, name="far")
        e.edit_source("overwrite", seq, clip, ["V1"], 0, 24 * F, 200 * F, patch={"V1": v2})
        c.expect(not e.sub_masters(seq)[0]["out_of_date"], "an edit outside its stretch leaves it current")

        print("== made again")
        e.set_property(t["V2"]["items"][0]["id"], "editbrain.off", True)
        j = done(e.make_sub_master(seq, again=its[0]["id"]))
        now = tracks()["V3"]["items"]
        rows = e.sub_masters(seq)
        c.expect(j is not None and j.state == "done" and len(now) == 1 and now[0]["start"] == 24 * F and now[0]["source"]["Clip"]["clip"] != held[0] and len(rows) == 1 and not rows[0]["out_of_date"],
                 f"the item plays a new clip of the stretch as it is now, current ({j and (j.state, j.note)}, {rows})")
        c.expect(rows[0]["name"] == "Reel 1 sub-master 1" and len(tracks()) == len(t), "under the same name, on the same track")

        print("== undo")
        e.undo()
        back = tracks()["V3"]["items"]
        c.expect(len(back) == 1 and back[0]["source"]["Clip"]["clip"] == held[0], "Undo takes the making again back whole")

        print("== in a bin only")
        n = len(tracks())
        j = done(e.make_sub_master(seq, 100, 124, tracks=[v1, a1], name="For the mix", in_cut=False))
        names = [o["props"].get("editbrain.name") for o in e.objects(ids=bins()["Sub-masters"]["props"]["editbrain.contents"])]
        c.expect(j is not None and j.state == "done" and "For the mix" in names and len(tracks()) == n and len(e.sub_masters(seq)) == 1, f"its clip, and nothing cut in ({names})")
        mix = next(o["id"] for o in e.objects(ids=bins()["Sub-masters"]["props"]["editbrain.contents"]) if o["props"].get("editbrain.name") == "For the mix")
        got = e.clips(ids=[mix])[0]
        c.expect(any(str(x).startswith("A") for x in got.get("tracks") or []), f"with sound, a sound track taken ({got.get('tracks')})")

        print("== refused")
        for what, call in (("sound tracks alone", lambda: e.make_sub_master(seq, 24, 72, tracks=[a1])), ("a track of another sequence", lambda: e.make_sub_master(seq, 24, 72, tracks=[v1, 999999]))):
            try:
                call()
                c.expect(False, f"{what} refused")
            except EngineError as ex:
                c.expect(True, f"{what} refused ({ex})")
    finally:
        e.close_project()
    print(f"Sub-master check: {'PASS' if not c.failures else 'FAIL'}")
    sys.exit(1 if c.failures else 0)


if __name__ == "__main__":
    main()
