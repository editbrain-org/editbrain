"""M7 step 6 check: ingest and waveforms through the API, driven only through the
engine's socket.

    target/release/editbrain-engine &
    .venv/bin/python python/m7_ingest_check.py --dir /tmp/m7

Sources from scripts/m7_ingest_media.sh, ingested into a fresh library each run.
- A folder added through the API is ingested by the engine: each file's progress
  (queued, running, then done or rejected) arrives on the state stream; a file that is
  not media is rejected with its reason; one in another format is transcoded.
- Every file with sound has waveform peaks when its ingest is done.
- A clip's waveform, as a source monitor shows it, matches its samples at every zoom:
  the answer from the peaks is the same as one read from the samples behind them.
- A sequence's sound track with 200 cuts, fine slips and joins: its waveform matches
  its samples, from the whole track down to closer than a sample a pixel, each answer
  in under a millisecond.
- Media whose peaks are missing gets them made in the background, the answer saying so
  meanwhile.
"""

import argparse
import os
import random
import shutil
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "editbrain_api"))
from check_media import fresh_library  # noqa: E402
from editbrain.client import Engine, Stream, test_media  # noqa: E402

SOURCES = test_media("m7i/src")
# A fresh library each run, under a new name: the engine keeps what it opened by media
# key for its life, so a library made again at the same place would show the old one.
LIBRARIES = test_media("m7i")
LIBRARY = fresh_library(LIBRARIES)
F = 705_600_000 * 1001 // 24000
S = 705_600_000 // 48000  # flicks a sample
RATE = (24000, 1001)


class Check:
    def __init__(self):
        self.fails = []

    def expect(self, ok, what):
        print(f"  {'ok' if ok else 'FAIL'}: {what}")
        if not ok:
            self.fails.append(what)


def same(a, b):
    return list(a.min) == list(b.min) and list(a.max) == list(b.max)


def fresh(e, path):
    e.close_project()
    for ext in ("", "-wal", "-shm"):
        if os.path.exists(path + ext):
            os.remove(path + ext)
    shutil.rmtree(os.path.splitext(path)[0] + " Bins", ignore_errors=True)
    e.open_project(path)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--socket")
    ap.add_argument("--dir", required=True, help="where the check's project files go")
    a = ap.parse_args()
    os.makedirs(a.dir, exist_ok=True)
    e = Engine(a.socket)
    c = Check()
    sock = a.socket or e.path

    print("== a folder ingested through the API, its progress on the state stream")
    for old in os.listdir(LIBRARIES):
        if old.startswith("lib"):
            shutil.rmtree(os.path.join(LIBRARIES, old), ignore_errors=True)
    e.clear_ingested()
    sub = Stream(sock, topics=["status"])
    t0 = time.perf_counter()
    jobs = e.ingest(LIBRARY, [SOURCES])
    names = {j["job"]: os.path.basename(j["source"]) for j in jobs}
    c.expect(sorted(names.values()) == ["claps.mov", "phone.mp4", "tone.mov"] and all(j["state"] == "queued" for j in jobs),
             f"three files queued, the folder's text file passed over ({sorted(names.values())})")
    seen = {n: [] for n in names.values()}
    final = {}
    while len(final) < len(names) and time.perf_counter() - t0 < 600:
        ev = sub.get(timeout=1.0)
        if ev is None or not ev.HasField("status"):
            continue
        for j in ev.status.ingest:
            n = names.get(j.job)
            if n is None:
                continue
            if not seen[n] or seen[n][-1] != j.state:
                seen[n].append(j.state)
            if j.state in ("done", "rejected", "failed"):
                final[n] = j
    sub.close()
    took = time.perf_counter() - t0
    for n in sorted(seen):
        print(f"    {n}: {' -> '.join(seen[n])}{': ' + final[n].note if n in final and final[n].note else ''}")
    c.expect(all(seen[n][-1] == "done" and "running" in seen[n] for n in ("claps.mov", "tone.mov", "phone.mp4")),
             f"the three media files ran and were done, every step seen on the stream ({took:.1f} s)")
    # Given by itself, the text file is queued and rejected, saying why.
    sub = Stream(sock, topics=["status"])
    txt = e.ingest(LIBRARY, [os.path.join(SOURCES, "notes.txt")])
    told = None
    t1 = time.perf_counter()
    while told is None and time.perf_counter() - t1 < 60:
        ev = sub.get(timeout=1.0)
        if ev is not None and ev.HasField("status"):
            told = next((j for j in ev.status.ingest if txt and j.job == txt[0]["job"] and j.state in ("done", "rejected", "failed")), None)
    sub.close()
    c.expect(told is not None and told.state == "rejected" and ("not readable media" in told.note or "not media" in told.note),
             f"the text file given by itself was rejected, saying why ({told and told.state}: {told and told.note[:60]})")
    c.expect("phone.mp4" in final and final["phone.mp4"].note and "peaks" in final["phone.mp4"].note,
             f"the phone clip was transcoded and given peaks ({final['phone.mp4'].note})")
    media = {n: final[n].media for n in ("claps.mov", "tone.mov", "phone.mp4")}
    have = all(os.path.exists(os.path.join(LIBRARY, "peaks", f"{m}.peaks")) for m in media.values())
    c.expect(have, f"every file with sound has peaks when its ingest is done ({sorted(os.listdir(os.path.join(LIBRARY, 'peaks')))})")

    print("== a clip's waveform, as the source monitor shows it")
    fresh(e, os.path.join(a.dir, "waveforms.ebproj"))
    claps = e.add_clip("claps", f"{LIBRARY}#{media['claps.mov']}")
    phone = e.add_clip("phone", f"{LIBRARY}#{media['phone.mp4']}")
    worst = 0
    ok = True
    loud = 0.0
    for clip, length in ((claps, 60 * 24 * F), (phone, 10 * 30 * F * 24 // 30)):
        for span in (length, length // 7, 24 * F, F, 2000 * S, 300 * S):
            start = random.Random(span).randrange(0, max(1, length - span))
            for width in (1920, 333):
                fast = e.waveform(start, start + span, width, clip=clip, clip_track="A1")
                exact = e.waveform(start, start + span, width, clip=clip, clip_track="A1", exact=True)
                ok &= same(fast, exact) and not fast.pending
                # The quickest of three, as the query's cost: on a power-saving governor the
                # processor's clock is at one of two speeds four times apart for milliseconds
                # at a time (the same answer asked again and again took 38 or 170 us, 136 or
                # 600), and one reading can catch the slow one.
                worst = max(worst, min([fast.micros] + [e.waveform(start, start + span, width, clip=clip, clip_track="A1").micros for _ in range(2)]))
                loud = max(loud, max(fast.max))
    c.expect(ok and loud > 0.1 and worst < 1000,
             f"from the whole clip down to 300 samples across, peaks answer as the samples do, each in under a millisecond (loudest {loud:.2f}; slowest {worst} us)")

    print("== a sequence's sound track: 200 cuts, fine slips and joins")
    seq = e.add_sequence("cuts", RATE)
    e.add_track(seq, "video", "V1")
    a1 = e.add_track(seq, "audio", "A1")
    rnd = random.Random(6)
    at = 0
    for n in range(200):
        dur = rnd.randrange(12, 72) * F
        e.edit_source("overwrite", seq, claps, ["A1"], rnd.randrange(0, 1300 - 72) * F + rnd.randrange(0, 2000) * S, dur, at, precision="fine")
        at += dur
    items = [i for t in e.timeline(seq)["tracks"] if t["id"] == a1 for i in t["items"]]
    slipped = sum(1 for i in items if i["slip"])
    ok = True
    worst = 0
    spans = [(0, at), (at // 3, at // 3 + at // 10), (at // 2, at // 2 + 24 * F), (items[50]["start"] - 200 * S, items[50]["start"] + 200 * S),
             (items[80]["start"] - 40 * S, items[80]["start"] + 40 * S)]
    for s0, s1 in spans:
        fast = e.waveform(s0, s1, 1920, track=a1)
        exact = e.waveform(s0, s1, 1920, track=a1, exact=True)
        ok &= same(fast, exact) and not fast.pending
        # The quickest of three, as above (the engine's "slow waveform" line shows every
        # part of a slow answer four times as long).
        worst = max(worst, min([fast.micros] + [e.waveform(s0, s1, 1920, track=a1).micros for _ in range(2)]))
    timed = [e.waveform(0, at, 1920, track=a1).micros for _ in range(50)]
    timed.sort()
    c.expect(len(items) == 200 and slipped > 100, f"200 pieces, {slipped} of them slipped off the frame grid")
    c.expect(ok, "from the whole track to 80 samples across a join, each answer matches the samples")
    c.expect(timed[len(timed) // 2] < 1000 and worst < 1000,
             f"the whole track across 1920 pixels: median {timed[len(timed) // 2]} us, slowest of all {max(worst, timed[-1])} us")
    # An edit, a preview and its abort each show at once, to whoever reads them.
    span = (0, 96 * F)
    def wave(engine):
        w = engine.waveform(*span, 400, track=a1)
        return list(w.min), list(w.max)
    before = wave(e)
    e.edit_source("overwrite", seq, claps, ["A1"], 600 * F, 48 * F, 0)
    after = wave(e)
    exact = e.waveform(*span, 400, track=a1, exact=True)
    c.expect(after != before and same(e.waveform(*span, 400, track=a1), exact), "after an edit the waveform shows it at once, matching the samples")
    other = Engine(a.socket)
    e.begin("try", preview=True)
    e.edit_source("overwrite", seq, claps, ["A1"], 900 * F, 48 * F, 0)
    mine, theirs = wave(e), wave(other)
    e.abort()
    dropped, theirs_after = wave(e), wave(other)
    c.expect(mine != after and theirs == after and dropped == after and theirs_after == after,
             "a preview's waveform is seen by its connection only, and gone when it is dropped")

    print("== media without peaks gets them in the background")
    tone = e.add_clip("tone", f"{LIBRARY}#{media['tone.mov']}")
    os.remove(os.path.join(LIBRARY, "peaks", f"{media['tone.mov']}.peaks"))
    first = e.waveform(0, 30 * 24 * F, 1920, clip=tone, clip_track="A1")
    making = e.status().peaks_making
    t0 = time.perf_counter()
    while e.waveform(0, 30 * 24 * F, 100, clip=tone, clip_track="A1").pending and time.perf_counter() - t0 < 60:
        time.sleep(0.05)
    took = time.perf_counter() - t0
    fast = e.waveform(0, 30 * 24 * F, 1920, clip=tone, clip_track="A1")
    exact = e.waveform(0, 30 * 24 * F, 1920, clip=tone, clip_track="A1", exact=True)
    c.expect(list(first.pending) and making >= 1 and not fast.pending and same(fast, exact) and max(fast.max) > 0.1,
             f"at first pending ({len(first.pending)} file, {making} being made), then made in {took:.1f} s and right")

    e.close_project()
    if c.fails:
        for f in c.fails:
            print("FAIL:", f)
        print("M7 ingest check: FAIL")
        sys.exit(1)
    print("M7 ingest check: PASS")


if __name__ == "__main__":
    main()
