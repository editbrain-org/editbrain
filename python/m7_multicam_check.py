"""M7 step 5 check: multicam clips, driven only through the engine's socket.

    target/release/editbrain-engine &
    .venv/bin/python python/m7_multicam_check.py --dir /tmp/m7

Four angles (scripts/m7_multicam_media.sh): HD clips burning in their own file frame
number, starting 0, 24, 48 and 100 frames apart by timecode.
- A multicam made from the four clips by timecode lines them up by their start
  timecodes; one made by marks (each angle's frame at the same moment) lines them up
  the same way, and so do ones made from an in point or out point marked on each clip.
  Marks are kept in the project but never undone; a clip with no in point is refused
  by name.
- An item playing the multicam plays any angle in sync: every frame read off the canvas
  is the multicam frame less that angle's start, after a jump and after 20 s of play,
  with no dropped frames.
- Switching angle part way splits the item there; playing across the switch drops
  nothing; the switch is one undo step and redo puts it back. Cuts made just ahead of
  the playhead while it plays drop nothing either.
- An angle that starts later shows nothing before it starts; an angle's clip cannot be
  removed while the multicam holds it.
"""

import argparse
import json
import os
import shutil
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from m5_check import Check as Reader  # noqa: E402  (also puts editbrain_api on the path)
from editbrain.client import Engine, EngineError, test_media  # noqa: E402

LIBRARY = test_media("m5/lib")
F = 705_600_000 * 1001 // 24000
RATE = (24000, 1001)
# Where each angle starts, in frames after the first, by its start timecode.
STARTS = [0, 24, 48, 100]
NAMES = ["A", "B", "C", "D"]
# The multicam frame the item starts at, so every angle has picture under it.
IN = 200


class Check:
    def __init__(self, e):
        self.e = e
        self.fails = []
        self.read = Reader(e, "multicam", dict(visible=[0]), 0)

    def expect(self, ok, what):
        print(f"  {'ok' if ok else 'FAIL'}: {what}")
        if not ok:
            self.fails.append(what)

    def wait_shown(self, frame, timeout=3.0):
        t0 = time.perf_counter()
        while time.perf_counter() - t0 < timeout:
            st = self.e.status()
            if st.pacer.shown_frame == frame and not st.decode.warming:
                return st
            time.sleep(0.005)
        return self.e.status()

    def code(self, angle, frame):
        """What `angle` should show at sequence frame `frame` of an item starting at 0."""
        return frame + IN - STARTS[angle]

    def drops(self):
        st = self.e.status()
        return st.pacer.late_ticks, st.pacer.stale_ticks, st.render.upload_waits

    def settle(self):
        """Stop, and wait for the picture to rest on the playhead."""
        self.e.shuttle(0)
        time.sleep(0.3)
        st = self.e.status()
        return self.wait_shown(st.frame)


def fresh(e, path):
    """A new project at path; the engine lets go of any project it has open first."""
    e.close_project()
    for ext in ("", "-wal", "-shm"):
        if os.path.exists(path + ext):
            os.remove(path + ext)
    shutil.rmtree(os.path.splitext(path)[0] + " Bins", ignore_errors=True)
    e.open_project(path)


def angles(e, mc):
    """Each angle's (name, clip, frames from the group's start to the clip's start), read
    through the sync map: the angle's device, its clip, and that clip's place on the event
    clock against the group's origin."""
    g = e.object(mc)["props"]
    clips = {o["props"].get("editbrain.device"): o for o in e.objects(kinds="editbrain.clip") if o["props"].get("editbrain.sync")}
    out = []
    for a in g["editbrain.angles"]:
        o = clips[a["device"]]
        out.append((a["name"], o["id"], (g["editbrain.event_origin"] - o["props"]["editbrain.sync"]["offset"]) // F))
    return out


def items(e, seq):
    return [i for t in e.timeline(seq)["tracks"] if t["kind"] == "Video" for i in t["items"]]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--socket")
    ap.add_argument("--dir", required=True, help="where the check's project files go")
    ap.add_argument("--play-seconds", type=int, default=20)
    a = ap.parse_args()
    os.makedirs(a.dir, exist_ok=True)
    e = Engine(a.socket)
    c = Check(e)
    media = {os.path.basename(m.path): m.key for m in e.list_media(LIBRARY)}
    keys = [media[f"angle_{n}.mov"] for n in (1, 2, 3, 4)]

    print("== a multicam from four clips, by timecode and by marks")
    fresh(e, os.path.join(a.dir, "multicam.ebproj"))
    clips = [e.add_clip(f"camera {n}", k) for n, k in zip(NAMES, keys)]
    mc = e.add_multicam("scene 1", clips)
    want = [(n, cl, -s) for n, cl, s in zip(NAMES, clips, STARTS)]
    c.expect(angles(e, mc) == want, f"by timecode: angles A to D start {STARTS} frames in ({angles(e, mc)})")
    # Each angle's frame at one moment (a clap at the first angle's frame 150).
    marks = [{"clip": cl, "mark": (150 - s) * F} for cl, s in zip(clips, STARTS)]
    by_marks = e.add_multicam("scene 1 by marks", marks, sync="marks")
    c.expect(angles(e, by_marks) == want, f"by marks: the same offsets ({angles(e, by_marks)})")

    print("== an in point marked on each clip, then a multicam made from them")
    path = os.path.join(a.dir, "multicam.ebproj")
    # An edit first, so an undo has something to step back over.
    e.set_property(clips[0], "editbrain.color", "red")
    for cl, st in zip(clips, STARTS):
        e.set_marks(cl, mark_in=(150 - st) * F, mark_out=(1000 - st) * F)
    by_in = e.add_multicam("scene 1 by in points", clips, sync="in")
    c.expect(angles(e, by_in) == want, f"by in points: the same offsets ({angles(e, by_in)})")
    by_out = e.add_multicam("scene 1 by out points", clips, sync="out")
    c.expect(angles(e, by_out) == want, f"by out points: the same offsets ({angles(e, by_out)})")
    marked = [e.marks(cl) for cl in clips]
    e.undo()
    e.undo()
    e.undo()
    kept = [e.marks(cl) for cl in clips]
    gone = not e.objects(ids=[by_in]) and "editbrain.color" not in e.object(clips[0])["props"]
    c.expect(gone and kept == marked, f"three undos take back both multicams and the edit before the marks, and leave the marks ({kept == marked})")
    e.close_project()
    e.open_project(path)
    c.expect([e.marks(cl) for cl in clips] == marked, "the marks are kept in the project")
    e.set_marks(clips[3], clear_in=True)
    try:
        e.add_multicam("missing", clips, sync="in")
        refused = None
    except EngineError as err:
        refused = str(err)
    c.expect(bool(refused) and "camera D" in refused and "no in point" in refused, f"a clip with no in point is named and nothing is made ({refused})")
    e.set_marks(clips[3], mark_in=marked[3][0])

    try:
        e.remove_object(clips[2])
        refused = None
    except EngineError as err:
        refused = str(err)
    c.expect(bool(refused) and "angle of multicam" in refused, f"an angle's clip cannot be removed while a multicam holds it ({refused})")

    seq = e.add_sequence("multicam cut", RATE)
    e.add_track(seq, "video", "V1")
    e.add_track(seq, "audio", "A1")
    length = 2400
    e.edit_source("overwrite", seq, mc, ["V1", "A1"], IN * F, length * F, 0)
    item = items(e, seq)[0]["id"]
    e.play_sequence(seq)
    t0 = time.perf_counter()
    while e.status().decode.warming and time.perf_counter() - t0 < 30:
        time.sleep(0.05)

    print("== every angle plays in sync with no dropped frames")
    for k, name in enumerate(NAMES):
        on = e.switch_angle(item, name)
        plays = items(e, seq)[0]["plays"]["media"]
        e.seek_frame(300)
        c.wait_shown(300)
        got = c.read.read_code(0)
        e.seek_frame(1500)
        st = c.wait_shown(1500)
        e.reset_stats()
        e.play()
        time.sleep(a.play_seconds)
        late = c.drops()
        st = c.settle()
        after = c.read.read_code(0)
        ok = on == item and plays == keys[k] and got == c.code(k, 300) and after == c.code(k, st.pacer.shown_frame) and late == (0, 0, 0)
        c.expect(ok, f"angle {name} ({plays.split('#')[-1]}): frame 300 shows {got} (want {c.code(k, 300)}); after {a.play_seconds} s of play "
                     f"frame {st.pacer.shown_frame} shows {after} (want {c.code(k, st.pacer.shown_frame)}); late, stale, upload waits {late}")

    print("== switching angle part way is one edit")
    e.switch_angle(item, "A")
    before = items(e, seq)
    t0 = time.perf_counter()
    right = e.switch_angle(item, "C", at=1000 * F)
    ms = (time.perf_counter() - t0) * 1e3
    now = items(e, seq)
    split = [(i["id"], i["start"] // F, i["dur"] // F, i["props"].get("editbrain.angle")) for i in now]
    c.expect(split == [(item, 0, 1000, "A"), (right, 1000, length - 1000, "C")], f"the item splits at 1000 and plays C after ({split}, {ms:.2f} ms)")
    e.seek_frame(990)
    c.wait_shown(990)
    left_code = c.read.read_code(0)
    e.seek_frame(1010)
    c.wait_shown(1010)
    right_code = c.read.read_code(0)
    c.expect(left_code == c.code(0, 990) and right_code == c.code(2, 1010), f"A before the switch ({left_code}), C after it ({right_code})")
    e.seek_frame(900)
    c.wait_shown(900)
    e.reset_stats()
    e.play()
    time.sleep(8)
    late = c.drops()
    st = c.settle()
    after = c.read.read_code(0)
    c.expect(late == (0, 0, 0) and after == c.code(2, st.pacer.shown_frame), f"playing across the switch drops nothing ({late}), then C in sync ({after})")
    e.undo()
    undone = items(e, seq)
    c.expect([(i["id"], i["dur"], i["props"]) for i in undone] == [(i["id"], i["dur"], i["props"]) for i in before], "one undo puts the item back whole, on A")
    e.redo()
    c.expect([i["id"] for i in items(e, seq)] == [item, right], "redo splits it again")

    print("== cutting angles while playing")
    e.undo()
    e.seek_frame(400)
    c.wait_shown(400)
    e.reset_stats()
    e.play()
    cuts = []
    on = item
    for n in range(8):
        time.sleep(1.0)
        at = e.status().frame + 12
        on = e.switch_angle(on, NAMES[(n + 1) % 4], at=at * F)
        cuts.append(at)
    time.sleep(1.0)
    late = c.drops()
    st = c.settle()
    after = c.read.read_code(0)
    k = NAMES.index(next(i for i in items(e, seq) if i["start"] // F <= st.pacer.shown_frame < (i["start"] + i["dur"]) // F)["props"].get("editbrain.angle", "A"))
    c.expect(len(items(e, seq)) == 9 and late == (0, 0, 0) and after == c.code(k, st.pacer.shown_frame),
             f"eight cuts made half a second ahead of the playhead while it plays: {len(items(e, seq))} pieces, late, stale, upload waits {late}, "
             f"then angle {NAMES[k]} in sync ({after})")
    for _ in cuts:
        e.undo()
    c.expect(len(items(e, seq)) == 1, "each cut undoes on its own")

    print("== an angle that starts later shows nothing before it starts")
    e.undo()
    late_seq = e.add_sequence("from the start", RATE)
    e.add_track(late_seq, "video", "V1")
    e.edit_source("overwrite", late_seq, mc, ["V1"], 0, 480 * F, 0)
    late_item = items(e, late_seq)[0]["id"]
    e.switch_angle(late_item, "D")
    e.play_sequence(late_seq)
    st = c.wait_shown(50)
    e.seek_frame(50)
    st = c.wait_shown(50)
    empty = st.layers[0].shown_frame < 0 if st.layers else True
    e.seek_frame(150)
    st = c.wait_shown(150)
    code = c.read.read_code(0)
    c.expect(empty and code == 150 - STARTS[3], f"D shows nothing at frame 50 and its frame {code} at 150 (want {150 - STARTS[3]})")

    print("== a multicam's piece sent out as a shot")
    # Angle C from the multicam's frame IN: its file's frame IN less its start, and the
    # plate 8 frames of handle sooner.
    shot_seq = e.add_sequence("multicam shot", RATE)
    e.add_track(shot_seq, "video", "V1")
    e.edit_source("overwrite", shot_seq, mc, ["V1"], IN * F, 48 * F, 0)
    piece = items(e, shot_seq)[0]["id"]
    e.switch_angle(piece, "C")
    before = items(e, shot_seq)[0]
    out = os.path.join(a.dir, "multicam-shots")
    shutil.rmtree(out, ignore_errors=True)

    def shot_row(state):
        t0 = time.time()
        while time.time() - t0 < 60:
            r = next(x for x in e.shots(shot_seq)["shots"] if x["item"] == piece)
            if r["state"] in (state, "failed"):
                return r
            time.sleep(0.1)
        return r

    try:
        e.send_shot(piece, target="nuke", folder=out, name="mc010")
        refused = None
    except EngineError as err:
        refused = str(err)
    r = shot_row("out") if refused is None else {}
    kept = items(e, shot_seq)[0]["props"].get("editbrain.shot") or {}
    c.expect(refused is None and r.get("state") == "out" and r.get("frames") == 64 and kept.get("start") == IN - STARTS[2] - 8,
             f"it goes out as the angle it plays: C's frames from {IN - STARTS[2] - 8}, 64 of them ({refused or (r.get('state'), r.get('problem'), r.get('frames'), kept.get('start'))})")
    if refused is None and r.get("state") == "out":
        shot_bin = e.add_object("editbrain.bin", {"editbrain.name": "Shots back", "editbrain.contents": []})
        shutil.copyfile(r["plate"], json.load(open(os.path.join(out, "mc010", "shot.json")))["result"])
        shot_row("back")
        e.take_shot(piece, bin=shot_bin)
        r = shot_row("in")
        e.play_sequence(shot_seq)
        e.seek_frame(10)
        c.wait_shown(10)
        code = c.read.read_code(0)
        c.expect(r["state"] == "in" and r["playing"] == 1 and code == IN - STARTS[2] + 10, f"its result taken plays frame for frame where the angle did ({r['state']} {r['problem']}; frame {code}, want {IN - STARTS[2] + 10})")
        e.set_shot_version(piece, 0)
        after = items(e, shot_seq)[0]
        same = all(after[k] == before[k] for k in ("source", "source_in", "start", "dur")) if "source" in before else after["source_in"] == before["source_in"]
        c.wait_shown(10)
        e.seek_frame(11)
        c.wait_shown(11)
        code = c.read.read_code(0)
        c.expect(same and code == IN - STARTS[2] + 11, f"and the original is the multicam again, at the same angle and time (frame {code}, want {IN - STARTS[2] + 11}; {after.get('source_in')} for {before.get('source_in')})")

    e.pause()
    if c.fails:
        for f in c.fails:
            print("FAIL:", f)
        print("M7 multicam check: FAIL")
        sys.exit(1)
    print("M7 multicam check: PASS")


if __name__ == "__main__":
    main()
