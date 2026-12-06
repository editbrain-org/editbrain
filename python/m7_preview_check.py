"""M7 step 7 check: previews that play, driven only through the engine's socket.

    target/release/editbrain-engine &
    .venv/bin/python python/m7_preview_check.py --dir /tmp/m7

The camera file from scripts/m7_sound_media.sh (DNxHD picture, PCM sound), ingested
into a fresh library, cut as two pieces of it with an edit point at frame 240.
- A trim tried in a preview plays and loops round the edit point: the picture shows
  the trimmed frames and never the ones trimmed off, the sound runs on through each
  join with nothing missing, and trims made while it loops play as they come.
- Another connection reads the project as committed and the state stream carries no
  project step while it is open, only the status saying it is; the commit is one
  step, undone as one.
- A dropped preview leaves nothing, and playback goes back to what was committed.
- Another connection's edit commits a preview first.
- Trims stay within their media and keep sync.
"""

import argparse
import json
import os
import shutil
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "editbrain_api"))
from check_media import fresh_library  # noqa: E402
from editbrain.client import Engine, Refused, test_media  # noqa: E402

SOURCE = test_media("m7s/src/cam.mov")
LIBRARIES = test_media("m7p")
LIBRARY = fresh_library(LIBRARIES)
F = 705_600_000 * 1001 // 24000
RATE = (24000, 1001)
CUT = 240  # the edit point, in frames
A_IN, B_IN = 100, 1000  # where each piece starts in the camera file
PRE = 48  # the loop's frames either side of the point


class Check:
    def __init__(self):
        self.fails = []

    def expect(self, ok, what):
        print(f"  {'ok' if ok else 'FAIL'}: {what}")
        if not ok:
            self.fails.append(what)


def fresh(e, path):
    e.close_project()
    for ext in ("", "-wal", "-shm"):
        if os.path.exists(path + ext):
            os.remove(path + ext)
    shutil.rmtree(os.path.splitext(path)[0] + " Bins", ignore_errors=True)
    e.open_project(path)


def layout(e, seq):
    """[(track name, [(start, dur, source_in) in frames])] as this connection sees it."""
    return [(t["name"], [(i["start"] // F, i["dur"] // F, i["source_in"] // F) for i in t["items"]]) for t in e.timeline(seq)["tracks"]]


def drain(sub):
    """Every event waiting on a stream."""
    out = []
    while (ev := sub.get(timeout=0.05)) is not None:
        out.append(ev)
    return out


def projects(events):
    return [ev.project for ev in events if ev.WhichOneof("kind") == "project"]


def watch(e, secs):
    """Status every 20 ms for `secs`: (wall time, frame, position, clip frame on V1's layer)."""
    out = []
    t0 = time.perf_counter()
    while time.perf_counter() - t0 < secs:
        st = e.status()
        out.append((time.perf_counter(), st.frame, st.position, st.layers[0].shown_frame if st.layers else -1))
        time.sleep(0.02)
    return out


def played(samples, lo, hi):
    """Sound played over a watch, going round [lo, hi) samples, against the time it took."""
    n = hi - lo
    total = sum((b[2] - a[2]) % n for a, b in zip(samples, samples[1:]))
    return total, (samples[-1][0] - samples[0][0]) * 48000


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--socket")
    ap.add_argument("--dir", required=True, help="where the check's project files go")
    a = ap.parse_args()
    os.makedirs(a.dir, exist_ok=True)
    os.makedirs(LIBRARIES, exist_ok=True)
    e = Engine(a.socket)
    c = Check()

    print("== a cut of two pieces of the camera file")
    for old in os.listdir(LIBRARIES):
        if old.startswith("lib"):
            shutil.rmtree(os.path.join(LIBRARIES, old), ignore_errors=True)
    e.clear_ingested()
    job = e.ingest(LIBRARY, [SOURCE])[0]["job"]
    t0 = time.perf_counter()
    while time.perf_counter() - t0 < 300:
        j = next((j for j in e.status().ingest if j.job == job), None)
        if j and j.state in ("done", "rejected", "failed"):
            break
        time.sleep(0.2)
    c.expect(j.state == "done", f"the camera file ingested: {j.state}: {j.note}")
    fresh(e, os.path.join(a.dir, "preview.ebproj"))
    clip = e.add_clip("cam", f"{LIBRARY}#{j.media}")
    seq = e.add_sequence("trims", RATE)
    v1, a1 = e.add_track(seq, "video", "V1"), e.add_track(seq, "audio", "A1")
    e.edit_source("overwrite", seq, clip, ["V1", "A1"], A_IN * F, CUT * F, 0)
    e.edit_source("overwrite", seq, clip, ["V1", "A1"], B_IN * F, CUT * F, CUT * F)
    before = layout(e, seq)
    other = Engine(a.socket)
    sub = e.subscribe(topics=["project", "status"])
    e.play_sequence(seq)
    t0 = time.perf_counter()
    while e.status().decode.warming and time.perf_counter() - t0 < 30:
        time.sleep(0.05)
    e.seek_frame(CUT - PRE)
    time.sleep(0.5)
    me = e.client
    version = e.project()["version"]
    drain(sub)

    print("== a trim tried in a preview plays and loops")
    e.begin("trim", preview=True)
    t0 = time.perf_counter()
    e.trim([(v1, CUT * F, "both"), (a1, CUT * F, "both")], 12 * F)
    took = (time.perf_counter() - t0) * 1000
    mine, theirs = layout(e, seq), layout(other, seq)
    c.expect(mine[0][1][0][1] == CUT + 12 and theirs == before, f"a roll of 12 frames: this connection reads it, the other reads the project as committed ({took:.1f} ms)")
    e.play_loop(CUT - PRE, CUT + PRE)
    time.sleep(0.5)
    e.reset_stats()
    st0 = e.status()
    seen = watch(e, 9)
    st = e.status()
    frames = [s[1] for s in seen]
    shown = {s[3] for s in seen}
    wraps = sum(1 for x, y in zip(frames, frames[1:]) if y < x)
    total, wall = played(seen, (CUT - PRE) * 2002, (CUT + PRE) * 2002)
    c.expect(all(CUT - PRE <= f < CUT + PRE for f in frames) and wraps >= 2 and st.loop.on and (st.loop.to - getattr(st.loop, "from")) == 2 * PRE,
             f"round frames {CUT - PRE} to {CUT + PRE}, {wraps} times in 9 s")
    trimmed_in = set(range(A_IN + CUT, A_IN + CUT + 12))
    trimmed_off = set(range(B_IN, B_IN + 12))
    c.expect(trimmed_in <= shown and not (trimmed_off & shown), "the picture shows the 12 frames the roll put in, never the 12 it took off")
    c.expect(abs(total - wall) < 0.02 * wall and st.audio.starved_frames == st0.audio.starved_frames,
             f"the sound runs on through each join: {total} samples played in {wall:.0f} samples' time, {st.audio.starved_frames - st0.audio.starved_frames} starved")
    c.expect((st.pacer.late_ticks, st.pacer.stale_ticks) == (0, 0) and not st.problems, f"no picture late or stale: {st.pacer.late_ticks}, {st.pacer.stale_ticks}")
    # Trims while it loops, as a key held down would make them.
    times = []
    for k in range(20):
        t0 = time.perf_counter()
        e.trim([(v1, (CUT + 12 + (k % 2)) * F, "both"), (a1, (CUT + 12 + (k % 2)) * F, "both")], (1 if k % 2 == 0 else -1) * F)
        times.append((time.perf_counter() - t0) * 1000)
        time.sleep(0.1)
    st = e.status()
    c.expect(st.loop.on and st.audio.starved_frames == st0.audio.starved_frames and st.preview.steps == 21,
             f"20 trims while it loops play as they come, each in at most {max(times):.1f} ms (median {sorted(times)[10]:.1f}); "
             f"looping {st.loop.on}, {st.audio.starved_frames - st0.audio.starved_frames} starved")
    events = drain(sub)
    statuses = [ev.status for ev in events if ev.WhichOneof("kind") == "status"]
    c.expect(not projects(events) and statuses and statuses[-1].preview.open and statuses[-1].preview.client == me and statuses[-1].preview.label == "trim"
             and statuses[-1].preview.steps == 21,
             f"the stream carried no project step, only the status saying a preview is open ({statuses[-1].preview.steps if statuses else 0} steps)")
    c.expect(other.project()["version"] == version and layout(other, seq) == before, "another connection still reads the project as committed")
    drawn = [(t["name"], [(i["start"] // F, i["dur"] // F, i["source_in"] // F) for i in t["items"]]) for t in other.timeline(seq, preview=True)["tracks"]]
    c.expect(drawn == layout(e, seq), "unless it asks for the preview, to draw it")
    mine = layout(e, seq)
    e.commit()
    time.sleep(0.2)
    events = drain(sub)
    steps = [json.loads(p.updates_json) for p in projects(events)]
    c.expect(len(steps) == 1 and len(steps[0]) == 1 and steps[0][0]["label"] == "trim" and layout(other, seq) == mine == layout(e, seq) and other.project()["undo"] == "trim",
             f"the commit is one step, seen by everyone ({len(steps)} project events)")
    c.expect(e.status().loop.on and not e.status().preview.open, "and the loop plays on")
    e.undo()
    c.expect(layout(e, seq) == before and layout(other, seq) == before, "undone as one")

    print("== a dropped preview leaves nothing")
    drain(sub)
    e.begin("trim", preview=True)
    e.trim([(v1, CUT * F, "out"), (a1, CUT * F, "out")], 12 * F)
    lengthened = layout(e, seq)
    time.sleep(1)
    e.abort()
    time.sleep(0.3)
    events = drain(sub)
    after = watch(e, 4.5)
    c.expect(lengthened[0][1][0][1] == CUT + 12 and layout(e, seq) == before and layout(other, seq) == before and e.project()["version"] == version + 2 and not projects(events),
             "a ripple of 12 frames, dropped: no step, no event, the project as it was")
    c.expect(not (trimmed_in & {s[3] for s in after}) and trimmed_off <= {s[3] for s in after}, "and playback goes back to the frames committed")

    print("== another connection's edit commits a preview first")
    e.begin("trim", preview=True)
    e.trim([(v1, CUT * F, "both"), (a1, CUT * F, "both")], 5 * F)
    other.set_property(v1, "editbrain.color", "blue")
    p = other.project()
    c.expect(not e.status().preview.open and p["undo"] == "set editbrain.color" and layout(other, seq)[0][1][0][1] == CUT + 5, "the trim committed, then the edit made")
    e.undo()
    e.undo()
    c.expect(layout(e, seq) == before, "each its own step")

    print("== trims stay within their media and keep sync")
    refusals = []
    for points, by in [([(v1, CUT * F, "in"), (a1, CUT * F, "in")], -(B_IN + 1) * F), ([(v1, CUT * F, "out"), (a1, CUT * F, "out")], 3000 * F), ([(v1, CUT * F, "in")], 3 * F)]:
        try:
            e.trim(points, by)
            refusals.append("made")
        except Refused as err:
            refusals.append(str(err))
    c.expect("before the start of its media" in refusals[0] and "past the end of its media" in refusals[1] and "trim A1 too" in refusals[2] and layout(e, seq) == before,
             f"before the start, past the end, and out of sync, refused: {refusals}")
    e.pause()
    c.expect(not e.status().loop.on, "pausing ends the loop")

    sub.close()
    e.close_project()
    if c.fails:
        for f in c.fails:
            print("FAIL:", f)
        print("M7 preview check: FAIL")
        sys.exit(1)
    print("M7 preview check: PASS")


if __name__ == "__main__":
    main()
