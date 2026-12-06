"""Markers and the relative sync pair (Boss and Worker), in the engine.

    .venv/bin/python python/markers_check.py --dir /tmp/markers

- A clip marker shows on every item playing that part of its clip (two here: a shot
  and the music cut from the same clip), at the item's place; trimmed past, it is out
  of sight and kept, trimmed back it shows again; one put on an item is kept on its
  clip; a subclip shows those in its range in its own time.
- Sequence markers keep sync like a locked track: a cut before them pulls them back,
  one inside the stretch cut out goes with it.
- A Boss on the third shot and a Worker on the music track: cutting 2 seconds out
  before the Boss slides the music whole 2 seconds earlier, hanging off the front, and
  it plays from there (heard from the first frame, mid-music). An edit on the music
  track alone is refused; a cut across all the tracks leaves it out. Lifting the
  Boss's shot breaks the pair, said in the warnings; undo brings it back. A new
  version keeps its own pair; saved and opened again, the markers and pair are there.
"""

import argparse
import json
import os
import shutil
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
from check_media import fresh_library  # noqa: E402
from editbrain.client import Engine, Refused, test_media  # noqa: E402
from m7_shell_check import Check  # noqa: E402

LIBRARIES = test_media("markers")
FLICKS = 705_600_000
F = FLICKS // 24


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--socket")
    a = ap.parse_args()
    os.makedirs(a.dir, exist_ok=True)
    c = Check()
    e = Engine(a.socket)
    src = os.path.join(a.dir, "tone.wav")
    if not os.path.isfile(src):
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "aevalsrc=0.1*sin(2*PI*1000*t):s=48000:d=12",
                        "-c:a", "pcm_s24le", src], check=True)
    library = fresh_library(LIBRARIES)
    try:
        jobs = e.ingest(library, [src])
        t0 = time.time()
        j = None
        while time.time() - t0 < 300:
            j = next((j for j in e.status().ingest if j.library == jobs[0]["library"] and j.job == jobs[0]["job"]), None)
            if j and j.state in ("done", "rejected", "failed"):
                break
            time.sleep(0.2)
        c.expect(j is not None and j.state == "done", f"the tone ingested ({j and j.state})")
        e.close_project()
        path = os.path.join(a.dir, "markers.ebp")
        for ext in ("", "-wal", "-shm"):
            if os.path.exists(path + ext):
                os.remove(path + ext)
        shutil.rmtree(os.path.splitext(path)[0] + " Bins", ignore_errors=True)
        e.open_project(path)
        clip = e.add_clip("tone", j.key)
        seq = e.add_sequence("markers", (24, 1))
        a1 = e.add_track(seq, "audio", "A1")
        a2 = e.add_track(seq, "audio", "A2")
        # Three "shots" on A1 from the clip's 0-2 s, 2-4 s, 4-6 s; music on A2 from 0 for 10 s.
        for n in range(3):
            e.edit_source("overwrite", seq, clip, ["A1"], n * 48 * F, 48 * F, n * 48 * F, patch={"A1": a1})
        e.edit_source("overwrite", seq, clip, ["A1"], 0, 240 * F, 0, patch={"A1": a2})
        e.set_property(a2, "editbrain.sync_lock", False)

        def tracks():
            return {t["id"]: t["items"] for t in e.timeline(seq)["tracks"]}

        print("== clip markers")
        m = e.add_marker(clip, 30 * F, "blue", "look", "a great look")
        rows = e.markers(seq)["markers"]
        c.expect(sorted((r["track"], r["at"] // F) for r in rows) == sorted([(a1, 30), (a2, 30)]) and all(r["id"] == m and r["colour"] == "blue" for r in rows),
                 f"shows on both items playing clip time 30 ({[(r['track'], r['at'] // F) for r in rows]})")
        first = tracks()[a1][0]["id"]
        e.trim([(a1, 48 * F, "out")], -20 * F, literal=True)
        rows = [r for r in e.markers(seq)["markers"] if r["track"] == a1]
        c.expect(not rows and len(e.markers(clip=clip)["markers"]) == 1, "trimmed past, out of sight on the shot, kept on the clip")
        e.undo()
        rows = [r for r in e.markers(seq)["markers"] if r["track"] == a1]
        c.expect([r["item"] for r in rows] == [first], "trimmed back, there again")
        on_item = e.add_marker(first, 10 * F, "green")
        kept = next(r for r in e.markers(clip=clip)["markers"] if r["id"] == on_item)
        c.expect(kept["clip"] == clip and kept["at"] == 10 * F, f"one put on an item is kept on its clip ({kept['clip'] == clip}, {kept['at'] // F})")
        sub = e.add_object("editbrain.clip", {"editbrain.subclip_of": clip, "editbrain.range": [24 * F, 24 * F]})
        in_sub = [(r["id"], r["at"] // F) for r in e.markers(clip=sub)["markers"]]
        c.expect(in_sub == [(m, 6)], f"a subclip shows those in its range, in its own time ({in_sub})")
        e.set_marker(m, name="best look", colour="red")
        r = next(r for r in e.markers(clip=clip)["markers"] if r["id"] == m)
        c.expect((r["name"], r["colour"], r["note"]) == ("best look", "red", "a great look"), f"changed as given ({r['name']}, {r['colour']})")
        try:
            e.add_marker(clip, 0, "mauve")
            c.expect(False, "a color not in the list refused")
        except Exception as ex:  # noqa: BLE001
            c.expect("color" in str(ex), f"a color not in the list refused ({str(ex)[:60]})")
        e.remove_annotation(on_item)

        print("== sequence markers")
        s1, s2 = e.add_marker(seq, 30 * F, name="early"), e.add_marker(seq, 60 * F, name="later")
        e.cut([a1], 24 * F, 36 * F)

        def seq_marks():
            return sorted((r["name"], r["at"] // F) for r in e.markers(seq)["markers"] if r["kind"] == "sequence")
        c.expect(seq_marks() == [("later", 48)], f"one in the stretch cut out goes, one after comes back 12 ({seq_marks()})")
        e.undo()
        c.expect(seq_marks() == [("early", 30), ("later", 60)], "undo brings both back")
        e.remove_annotation(s1)
        e.remove_annotation(s2)

        print("== Boss and Worker")
        third = tracks()[a1][2]["id"]
        e.set_relative_sync(third, 100 * F, a2, 100 * F)
        pair = e.markers(seq)["pair"]
        c.expect(pair and pair["tracks"] == [a2] and pair["offset"] == 0, f"the pair, its tracks {pair and pair['tracks']}")
        try:
            e.set_relative_sync(third, 110 * F, a1, 0)
            c.expect(False, "a second pair refused")
        except Refused as ex:
            c.expect(True, f"a second pair refused ({str(ex)[:60]})")
        r = e.cut([a1], 0, 48 * F)
        pair = e.markers(seq)["pair"]
        music = tracks()[a2][0]
        c.expect((pair["boss_at"] // F, pair["worker_at"] // F) == (52, 52) and music["start"] == -48 * F,
                 f"2 s cut before the Boss: the music slid whole to start at {music['start'] // F} (-48), the pair at {pair['boss_at'] // F} and {pair['worker_at'] // F}")
        e.set_monitor("record")
        e.play_sequence(seq)
        e.seek_frame(0)
        e.play()
        time.sleep(0.3)
        e.meters()
        time.sleep(0.5)
        meters = e.meters()
        e.pause()
        peak = next((t.peak for t in meters.tracks if t.track == a2), 0)
        c.expect(peak > 0.05, f"the music hanging off the front plays from frame 0 (A2's peak {peak:.3f})")
        try:
            e.cut([a2], 0, 12 * F)
            c.expect(False, "a cut on the Worker track alone refused")
        except Refused as ex:
            c.expect("Worker" in str(ex), f"a cut on the Worker track alone refused ({str(ex)[:70]})")
        before = tracks()[a2][0]["dur"]
        e.cut([a1, a2], 0, 12 * F)
        pair = e.markers(seq)["pair"]
        c.expect(tracks()[a2][0]["dur"] == before and pair["boss_at"] == pair["worker_at"] == 40 * F,
                 f"a cut across both leaves the music whole and slides it (pair at {pair['boss_at'] // F})")
        boss = next(i for i in tracks()[a1] if i["id"] == pair["boss_item"])
        r = e.lift([a1], boss["start"], boss["start"] + boss["dur"])
        warnings = json.loads(r.result_json).get("warnings", []) if r.result_json else []
        c.expect(e.markers(seq)["pair"] is None and any("broken" in w for w in warnings), f"the Boss's shot lifted: the pair breaks, said ({warnings})")
        e.undo()
        c.expect(e.markers(seq)["pair"] is not None, "undo brings the pair back")

        print("== versions and saving")
        ver = e.new_version(seq, "markers v2")
        vp = e.markers(ver)["pair"]
        vt = {t["name"]: t["id"] for t in e.timeline(ver)["tracks"]}
        c.expect(vp and vp["tracks"] == [vt["A2"]] and vp["boss_item"] in [i["id"] for i in tracks_of(e, ver)[vt["A1"]]],
                 "a new version has its own pair, on its own items and tracks")
        want = e.markers(seq)
        e.save_project()
        e.close_project()
        e.open_project(path)
        c.expect(e.markers(seq) == want, "saved and opened again: the markers and the pair as they were")
    finally:
        try:
            e.pause()
        except Exception:  # noqa: BLE001
            pass
        e.close_project()
    print(f"Markers check: {'PASS' if not c.failures else 'FAIL'}")
    sys.exit(1 if c.failures else 0)


def tracks_of(e, seq):
    return {t["id"]: t["items"] for t in e.timeline(seq)["tracks"]}


if __name__ == "__main__":
    main()
