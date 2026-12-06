"""macOS: the engine is never napped (platform::process::never_napped).

    .venv/bin/python python/mac_nap_check.py --socket "$EDITBRAIN_SOCKET"

The engine makes an NSApplication, and macOS may put a program that does so in App Nap
once none of its windows shows and it plays no sound: every thread then runs in the
background band, its reads and writes throttled, and the catalog an edit opens took twice
as long (m7_sync's inserts, after m7_proxies). JKL and then reversals on m7_proxies' HD
run, then a stop, napped it every time; this does the same and then:
- No thread of the engine is in the background band (priority 4 and below, as ps -M has
  it), a few seconds after the stop and again after the timing.
- An insert into m7_sync's long sequence takes as long as it did before the playing
  (the median within a quarter of it, and m7_sync's own limit of 2 ms).
"""

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
import m7_proxies_check as PX  # noqa: E402
import m7_sync_check as M  # noqa: E402
from check_media import checks_engine_pid  # noqa: E402
from editbrain.client import Engine, test_media  # noqa: E402
from editbrain.v1 import commands_pb2 as cmd  # noqa: E402
from editbrain.v1 import control_pb2 as ctl  # noqa: E402
from m5_check import RATE, Check  # noqa: E402

BACKGROUND = 4  # the highest priority of macOS's background band (a napped thread's)


class Shuttle(Check):
    """m5's JKL and reversals, judged by m7_proxies: here they only set the scene."""

    def fail(self, msg):
        print(f"  (m7_proxies' to judge) {msg}")


def priorities(pid):
    """Each of the process's threads' scheduling priority, as ps -M gives it."""
    rows = subprocess.run(["ps", "-M", "-p", str(pid)], capture_output=True, text=True).stdout.splitlines()[1:]
    out = []
    for r in rows:
        f = r.split()
        pri = next((x for x in f if x[:-1].isdigit() and x[-1].isalpha()), None)  # "31T", "4T", "55R"
        if pri:
            out.append(int(pri[:-1]))
    return out


def inserts(e, sync, n=200):
    """m7_sync's long sequence (3,000 items on four locked tracks) built afresh, then `n`
    inserts on V1: their median, in seconds."""
    d = os.path.realpath(tempfile.mkdtemp(prefix="editbrain-mac-nap-"))
    try:
        M.fresh(e, os.path.join(d, "long.ebproj"))
        seq = e.ok(add_sequence=cmd.AddSequence(name="long", rate_num=24000, rate_den=1001)).created
        tracks = [M.track(e, seq, cmd.TRACK_KIND_VIDEO, "V1")] + [M.track(e, seq, cmd.TRACK_KIND_AUDIO, f"A{k}") for k in range(1, 4)]
        e.ok(begin=cmd.BeginTransaction(label="build"))
        for t in tracks:
            for k in range(750):
                e.ok(overwrite=cmd.Overwrite(track=t, at=2 * k * M.F, what=M.placed(sync, k * M.F, M.F), rules=M.rules(literal=True)))
        e.ok(commit=cmd.CommitTransaction())
        times = []
        for k in range(n):
            t0 = time.perf_counter()
            e.ok(insert=cmd.Insert(track=tracks[0], at=(100 + 10 * k) * M.F, what=M.placed(sync, 0, M.F)))
            times.append(time.perf_counter() - t0)
        e.ok(close_project=cmd.CloseProject())
        return sorted(times)[len(times) // 2]
    finally:
        shutil.rmtree(d, ignore_errors=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--socket", default=os.environ.get("EDITBRAIN_SOCKET"))
    a = ap.parse_args()
    fails = []

    def expect(ok, what):
        print(f"  {'ok' if ok else 'FAIL'}: {what}", flush=True)
        if not ok:
            fails.append(what)

    pid = checks_engine_pid()
    if pid is None:
        print("FAIL: the checks' engine isn't running")
        sys.exit(1)
    e, bare = Engine(a.socket), M.Bare(a.socket)
    lib = test_media("m5/lib")
    media = e.list_media(lib)
    sync = next((f"{lib}#{m.id}" for m in media if os.path.basename(m.path) == "sync.mov"), None)
    audio48 = test_media("m5/sound48.mov")
    if sync is None or not os.path.exists(audio48):
        print("FAIL: the M5 library's sync clip and the 48-track sound file (scripts/test_media.py m5 proxies)")
        sys.exit(1)
    bare.ok(close_session=ctl.CloseSession())

    print("== before playing")
    before = inserts(bare, sync)
    print(f"  an insert: median {before * 1e3:.2f} ms; thread priorities lowest {min(priorities(pid))}")

    print("== JKL, then reversals, on m7_proxies' HD run, then a stop")
    d = PX.runs(media, lib)["hd8"]
    tracks_audio = [(audio48, t, 0, 0.02, -1.0 if t % 2 else 1.0) for t in range(PX.TRACKS)]
    e.open_session(RATE, d["size"], d["layers"], tracks_audio)
    e.set_proxy(d["mode"], rest_ms=250, shown_at=(0, 0), show_originals=False)
    t0 = time.perf_counter()
    while e.status().decode.warming and time.perf_counter() - t0 < 30:
        time.sleep(0.05)
    frames = min(m.frames for m in media if m.id in [layer[1] for layer in d["layers"]])
    c = Shuttle(e, "hd8", d, frames)
    c.jkl()
    c.reversals()
    e.pause()
    e.close_session()
    time.sleep(5)  # the moment macOS took to nap it, every time

    print("== after")
    pri = priorities(pid)
    low = sum(1 for p in pri if p <= BACKGROUND)
    expect(pri and low == 0, f"no thread of the engine in the background band a few seconds after the stop ({low} of {len(pri)}; lowest {min(pri, default=None)})")
    after = inserts(bare, sync)
    expect(after <= before * 1.25 and after < 0.002, f"an insert as quick as before playing: median {after * 1e3:.2f} ms, {before * 1e3:.2f} before (within a quarter, under 2 ms)")
    pri = priorities(pid)
    low = sum(1 for p in pri if p <= BACKGROUND)
    expect(pri and low == 0, f"and still none after the timing ({low} of {len(pri)})")

    for f in fails:
        print(f"FAIL: {f}")
    print(f"Mac nap check: {'FAIL' if fails else 'PASS'}")
    sys.exit(1 if fails else 0)


if __name__ == "__main__":
    main()
