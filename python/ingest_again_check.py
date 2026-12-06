"""Ingesting again, and canceling an ingest.

    .venv/bin/python python/ingest_again_check.py --dir /tmp/again

Sources made here with FFmpeg (H.264, so each is transcoded), into a fresh library.
- A file the library has already comes back done, the media there, not ingested again.
- Asked to ingest it again (the file changed meanwhile: shorter), it is queued and
  done under the same media id: the clip made of it before shows the new length, the
  source monitor playing it shows the new end where it was, and the old copy in the
  library is gone.
- Canceling a running ingest stops it within two seconds: "cancelled", FFmpeg gone,
  no part file left, and the file can be ingested afresh. Canceling queued jobs takes
  them out at once. Canceling an ingest again keeps the media that was there.
- Paused, nothing starts and proxies are still made; resumed, the files waiting are
  ingested. Paused while two run, they finish and the next waits.
- A file whose ingest failed is tried again when ingested again (it
  came back failed), its old note gone; a canceled one likewise, its old line gone.
- A job canceled whose file is in the library already says so, and as which clip.
- Hundreds of files queued at once keep the engine answering: the queueing takes well
  under a second a hundred files, and status answers meanwhile.
- In the shell's ask: "use" leaves the one there; "again" ingests it again.
"""

import argparse
import atexit
import glob
import os
import re
import shutil
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
from check_media import fresh_library, processes_matching  # noqa: E402
from editbrain.client import Engine, test_media  # noqa: E402
from m7_shell_check import Check  # noqa: E402

LIBRARY = fresh_library(test_media("again"))


def make(path, seconds, colour):
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"color=c={colour}:size=1280x720:rate=24000/1001:duration={seconds}",
                    "-f", "lavfi", "-i", f"sine=frequency=440:sample_rate=48000:duration={seconds}",
                    "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", path], check=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--socket")
    a = ap.parse_args()
    os.makedirs(a.dir, exist_ok=True)
    c = Check()
    e = Engine(a.socket)
    atexit.register(lambda: e.pause_ingest(False))  # never left paused for the checks after

    def job(lib, n):
        return next((j for j in e.status().ingest if j.job == n and os.path.realpath(j.library) == os.path.realpath(lib)), None)

    def until(test, secs=120.0):
        t0 = time.time()
        while time.time() - t0 < secs:
            got = test()
            if got:
                return got
            time.sleep(0.1)
        return None

    def finished(lib, n, secs=120.0):
        return until(lambda: (lambda j: j if j and j.state not in ("queued", "running") else None)(job(lib, n)), secs)

    src = os.path.join(a.dir, "take.mp4")
    make(src, 5, "red")

    print("== in the library already")
    first = e.ingest(LIBRARY, [src])[0]
    j = finished(LIBRARY, first["job"])
    c.expect(j is not None and j.state == "done", f"ingested ({j.state if j else None})")
    if j is None or j.state != "done":
        report(c)
    media, key = j.media, j.key
    copies = glob.glob(os.path.join(LIBRARY, "media", "*.mov"))
    path = os.path.join(a.dir, "again.ebp")
    e.close_project()
    for ext in ("", "-wal", "-shm"):
        if os.path.exists(path + ext):
            os.remove(path + ext)
    shutil.rmtree(os.path.splitext(path)[0] + " Bins", ignore_errors=True)
    e.open_project(path)
    clip = e.add_clip("take", key)
    length = e.clips([clip])[0]["length"]
    e.set_monitor("source")
    e.play_clip(clip)
    e.pause()
    e.seek_frame(24)

    def source():
        return next(m for m in e.status().monitors if m.monitor == 2)

    end = until(lambda: source().end_frame or None, 10)
    back = e.ingest(LIBRARY, [src])[0]
    c.expect(back["state"] == "done" and back["media"] == media, f"ingested once more: done, the media there ({back['state']}, {back['media']})")

    print("== ingesting again")
    make(src, 3, "blue")
    told = e.subscribe(topics=["media"])
    again = e.ingest(LIBRARY, [src], again=True)[0]
    c.expect(again["state"] == "queued" and again["job"] == first["job"], f"again: queued, its job ({again['state']})")
    j = finished(LIBRARY, again["job"])
    c.expect(j is not None and j.state == "done" and j.media == media and j.key == key, f"done under the same media id ({j.state if j else None}, {j.media if j else None})")
    # Clients are told, so the pictures and waveforms they keep of it can go.
    said, t0 = None, time.time()
    while said is None and time.time() - t0 < 10:
        ev = told.get(0.5)
        if ev is not None and ev.HasField("media"):
            said = list(ev.media.media)
    told.close()
    c.expect(said is not None and key in said, f"the state stream says which media was replaced ({said}, wanted {key})")
    now = until(lambda: (lambda n: n if n and n < length else None)(e.clips([clip])[0]["length"]), 10)
    c.expect(now is not None and abs(now - length * 3 / 5) < length / 20, f"the clip made before shows the new length ({length} then {now})")
    shorter = until(lambda: (lambda m: m.end_frame if m.end_frame and m.end_frame < end else None)(source()), 10)
    c.expect(shorter is not None and source().frame == 24, f"the source monitor plays the new file, where it was (end {end} then {shorter}, at {source().frame})")
    left = glob.glob(os.path.join(LIBRARY, "media", "*.mov"))
    c.expect(len(left) == 1 and left[0] not in copies, f"the old copy in the library is gone, the new one there ({[os.path.basename(p) for p in copies]} then {[os.path.basename(p) for p in left]})")

    print("== canceling")
    long_src = os.path.join(a.dir, "long.mp4")
    make(long_src, 600, "green")
    more = [os.path.join(a.dir, f"more{i}.mp4") for i in range(3)]
    for m in more:
        make(m, 2, "yellow")
    jobs = e.ingest(LIBRARY, [long_src] + more)
    n = jobs[0]["job"]
    running = until(lambda: (lambda j: j if j and j.state == "running" and j.progress > 0 else None)(job(LIBRARY, n)), 60)
    c.expect(running is not None, "the long file is running")
    queued = [j["job"] for j in jobs[1:] if job(LIBRARY, j["job"]).state == "queued"]
    t0 = time.time()
    got = e.cancel_ingest(LIBRARY)
    j = finished(LIBRARY, n, 5)
    took = time.time() - t0
    c.expect(j is not None and j.state == "cancelled" and took < 2.0, f"canceled within two seconds ({j.state if j else None}, {took:.1f} s; {got} canceled)")
    # A file the status still listed as queued may have been taken by a worker that very
    # moment (it lists it as running a moment after claiming it): that one stops as it
    # goes, as the running one does (seen once in the full suite).
    out = until(lambda: all(job(LIBRARY, q).state == "cancelled" for q in queued) or None, 2.0)
    c.expect(out, f"those queued taken out at once, or stopped within two seconds if a worker took one just then ({len(queued)} queued: {[job(LIBRARY, q).state for q in queued]})")
    # The same allowance: a worker that took a queued file just then starts its FFmpeg
    # and stops it as it goes, the job already saying canceled (one was still there for
    # a moment in the full suite, and gone when looked for after).
    left = lambda: processes_matching(f"ffmpeg.*{re.escape(os.path.basename(LIBRARY)) if os.name == 'nt' else os.path.basename(LIBRARY)}")  # noqa: E731
    until(lambda: not left() or None, 2.0)
    ff = left()
    c.expect(not ff, f"FFmpeg gone within two seconds ({ff})")
    # The worker removes its part file once its FFmpeg has gone: a moment after, not before.
    parts = lambda: glob.glob(os.path.join(LIBRARY, "media", ".*.part"))  # noqa: E731
    until(lambda: not parts() or None, 2.0)
    c.expect(not parts(), f"no part file left ({[os.path.basename(f) for f in parts()]})")
    fresh = e.ingest(LIBRARY, [long_src])[0]
    c.expect(fresh["state"] == "queued", f"a canceled file can be ingested afresh ({fresh['state']})")
    e.cancel_ingest(LIBRARY)
    finished(LIBRARY, fresh["job"], 5)

    print("== canceling an ingest again")
    os.replace(long_src, src)
    again = e.ingest(LIBRARY, [src], again=True)[0]
    until(lambda: (lambda j: j if j and j.state == "running" else None)(job(LIBRARY, again["job"])), 60)
    e.cancel_ingest(LIBRARY, [again["job"]])
    j = finished(LIBRARY, again["job"], 5)
    c.expect(j is not None and j.state == "cancelled", f"canceled ({j.state if j else None})")
    c.expect(e.clips([clip])[0].get("length") == now, "the media that was there is kept")
    back = e.ingest(LIBRARY, [src])[0]
    c.expect(back["state"] == "done" and back["media"] == media, f"and still in the library, done ({back['state']})")

    print("== pausing")
    e.pause_ingest(True)
    c.expect(e.status().ingest_paused, "paused: status says so")
    short = [os.path.join(a.dir, f"paused{i}.mp4") for i in range(2)]
    for p in short:
        make(p, 2, "white")
    waiting = e.ingest(LIBRARY, short)
    made0 = e.status().proxy_maker.chunks_made
    e.make_proxies([key])
    proxies = until(lambda: e.status().proxy_maker.chunks_made > made0 or None, 30)
    c.expect(all(job(LIBRARY, j["job"]).state == "queued" for j in waiting), f"paused: nothing starts ({[job(LIBRARY, j['job']).state for j in waiting]})")
    c.expect(proxies is not None, "and proxies are made all the same")
    e.pause_ingest(False)
    c.expect(not e.status().ingest_paused, "resumed")
    c.expect(all(finished(LIBRARY, j["job"]) and job(LIBRARY, j["job"]).state == "done" for j in waiting), "resumed: they are ingested")
    short.append(os.path.join(a.dir, "paused2.mp4"))
    for p in short:
        make(p, 4, "gray")
    # Two workers: two run at once, the third waits for one of them.
    first, second, third = e.ingest(LIBRARY, short, again=True)
    until(lambda: all(job(LIBRARY, x["job"]).state == "running" for x in (first, second)), 30)
    e.pause_ingest(True)
    j = finished(LIBRARY, first["job"], 60)
    k = finished(LIBRARY, second["job"], 60)
    time.sleep(1.0)
    c.expect(j is not None and j.state == "done" and k is not None and k.state == "done" and job(LIBRARY, third["job"]).state == "queued",
             f"paused while they run: they finish, the next waits ({j.state if j else None}, {k.state if k else None}, {job(LIBRARY, third['job']).state})")
    e.pause_ingest(False)
    finished(LIBRARY, third["job"])

    print("== a failed ingest is tried again")
    import sqlite3
    flop = os.path.join(a.dir, "flop.mp4")
    make(flop, 2, "purple")
    e.pause_ingest(True)
    queued = e.ingest(LIBRARY, [flop])[0]
    # Failed as a transcode that broke would leave it (the catalog's own record), while
    # paused so no worker takes it first.
    db = sqlite3.connect(os.path.join(LIBRARY, "catalog.db"), timeout=30)
    db.execute("UPDATE jobs SET state = 'failed', note = 'ffmpeg failed (the check)' WHERE id = ?", (queued["job"],))
    db.commit()
    db.close()
    e.pause_ingest(False)
    back = e.ingest(LIBRARY, [flop])[0]
    c.expect(back["state"] == "queued" and back["job"] == queued["job"] and not back["note"],
             f"ingested again, a failed file is queued again, its old note gone ({back['state']}, {back['note']!r})")
    j = finished(LIBRARY, back["job"])
    c.expect(j is not None and j.state == "done", f"and is ingested ({j.state if j else None})")

    print("== a canceled ingest is tried again")
    e.pause_ingest(True)
    other = os.path.join(a.dir, "cancelled.mp4")
    make(other, 2, "orange")
    first = e.ingest(LIBRARY, [other])[0]
    e.cancel_ingest(LIBRARY, [first["job"]])
    c.expect(job(LIBRARY, first["job"]).state == "cancelled" and job(LIBRARY, first["job"]).note == "canceled",
             f"canceled, a file not in the library says only so ({job(LIBRARY, first['job']).note!r})")
    again = e.ingest(LIBRARY, [other])[0]
    c.expect(again["state"] == "queued", f"ingested again, it is queued ({again['state']})")
    lines = [x for x in e.status().ingest if x.source == again["source"] and os.path.realpath(x.library) == os.path.realpath(LIBRARY)]
    c.expect(len(lines) == 1 and lines[0].state == "queued", f"its canceled line gone, one line queued ({[(x.job, x.state) for x in lines]})")
    e.pause_ingest(False)
    j = finished(LIBRARY, again["job"])
    c.expect(j is not None and j.state == "done", f"and is ingested ({j.state if j else None})")

    print("== canceled, already in the library")
    twin_dir = os.path.join(a.dir, "card B")
    os.makedirs(twin_dir, exist_ok=True)
    twin = os.path.join(twin_dir, "take.mp4")  # named as the file ingested first, elsewhere
    make(twin, 2, "teal")
    e.pause_ingest(True)
    tj = e.ingest(LIBRARY, [twin])[0]
    e.cancel_ingest(LIBRARY, [tj["job"]])
    note = job(LIBRARY, tj["job"]).note
    c.expect(note == "canceled: already in the library as take", f"a job canceled whose file is in the library already says so, as which clip ({note!r})")
    e.pause_ingest(False)

    print("== many files queued at once")
    many_dir = os.path.join(a.dir, "many")
    os.makedirs(many_dir, exist_ok=True)
    for i in range(300):
        p_ = os.path.join(many_dir, f"m{i:03}.mp4")
        if not os.path.exists(p_):
            shutil.copyfile(flop, p_)
    import threading
    slowest = [0.0]
    asking = [True]

    def ask():
        while asking[0]:
            t = time.perf_counter()
            e2.status()
            slowest[0] = max(slowest[0], time.perf_counter() - t)
            time.sleep(0.02)
    e2 = Engine(a.socket)
    e.pause_ingest(True)
    th = threading.Thread(target=ask, daemon=True)
    th.start()
    t0 = time.perf_counter()
    got = e.ingest(LIBRARY, [many_dir])
    took = time.perf_counter() - t0
    t0 = time.perf_counter()
    e.cancel_ingest(LIBRARY, [g["job"] for g in got])
    cancel_took = time.perf_counter() - t0
    asking[0] = False
    th.join()
    e.pause_ingest(False)
    c.expect(len(got) == 300 and all(g["state"] == "queued" for g in got), f"300 files queued ({len(got)})")
    c.expect(took < 3.0, f"queued in {took:.2f} s (under 3)")
    c.expect(cancel_took < 3.0, f"and canceled in {cancel_took:.2f} s (under 3)")
    print(f"  the slowest status answer meanwhile: {slowest[0] * 1000:.0f} ms")
    e.clear_ingested()

    print("== the shell's ask")
    make(src, 3, "blue")
    from editbrain_shell.ingest_again import ask_there
    asked = []

    class Ctx:
        engine = e

        def __init__(self, answer):
            self.answer = answer

        def ask(self, text, choices):
            asked.append((text, choices))
            return self.answer

    jobs = e.ingest(LIBRARY, [src])
    kept = ask_there(Ctx("use"), lambda **how: e.ingest(LIBRARY, [src], **how))
    c.expect(asked and "in the library already" in asked[0][0] and set(asked[0][1]) == {"use", "again"} and kept == jobs,
             f"a file there already asks; Use the one there leaves it ({asked[:1]})")
    made = ask_there(Ctx("again"), lambda **how: e.ingest(LIBRARY, [src], **how))
    c.expect(made[0]["state"] == "queued" and made[0]["job"] == jobs[0]["job"], f"Ingest it again queues it ({made[0]['state']})")
    del asked[:]
    make(os.path.join(os.path.dirname(src), "never-in.mov"), 1, "red")
    new = ask_there(Ctx("again"), lambda **how: e.ingest(LIBRARY, [os.path.join(os.path.dirname(src), "never-in.mov")], **how))
    c.expect(not asked and new[0]["state"] == "queued", "a file the library has not: nothing asked, ingested at once")
    finished(LIBRARY, new[0]["job"])
    finished(LIBRARY, made[0]["job"])
    e.clear_ingested()
    report(c)


def report(c):
    for f in c.failures:
        print(f"FAIL: {f}")
    print(f"Ingest again check: {'FAIL' if c.failures else 'PASS'}")
    sys.exit(1 if c.failures else 0)


if __name__ == "__main__":
    main()
