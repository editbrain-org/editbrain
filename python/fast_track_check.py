"""Fast-track ingest, "I'm not editing", in the engine.

    .venv/bin/python python/fast_track_check.py --dir /tmp/fast

Sources made here with FFmpeg (1080p H.264, so each is transcoded), into a fresh library.
- Normal ingest is gentle: FFmpeg at nice 19, decoding on the processor, never more than
  two at a time.
- FastTrackIngest on: status says so, and stays so with nothing ingested yet.
- Fast-tracked: FFmpeg at the engine's own priority, decoding on the graphics card
  (-hwaccel cuda) where the machine has one, the jobs saying so; more than two at once
  once the processor has had cores idle (on a machine with six threads or more); proxy
  making waits meanwhile (paused, nothing made).
- The ingest done, it goes off by itself; the proxies asked for meanwhile are then made.
- Turned off by hand mid-ingest, it is off; the jobs started after are gentle again.
- With the transcription tools in the test media: one transcribing when it goes on is
  stopped where it is, one asked for meanwhile waits; the ingest done, both are made.
"""

import argparse
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
from check_media import fresh_library, processes_ps  # noqa: E402
from editbrain.client import Engine, test_media  # noqa: E402
from m7_shell_check import Check  # noqa: E402

LIBRARY = fresh_library(test_media("fast"))


def make(path, seconds, colour):
    if os.path.exists(path):
        return
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"testsrc2=size=1920x1080:rate=25:duration={seconds}",
                    "-f", "lavfi", "-i", f"sine=frequency=440:sample_rate=48000:duration={seconds}",
                    "-vf", f"drawbox=c={colour}:t=40", "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac",
                    "-shortest", path], check=True)


def transcodes():
    """FFmpeg transcodes into the check's library now: [(nice, on the card)]."""
    lib = os.path.basename(LIBRARY)
    got = []
    for ni, _, args in processes_ps("ffmpeg"):
        program = os.path.basename(args.split()[0].strip('"')).lower() if args else ""
        # An ingest transcode writes the library's media/.<name>.part (proxies go elsewhere).
        if program in ("ffmpeg", "ffmpeg.exe") and f"{lib}/media/." in args and ".part" in args and "dnxhd" in args:
            got.append((ni, "-hwaccel cuda" in args))
    return got


def transcriber_running():
    """The state letter (R, S, T for stopped...) of this check's engine's transcriber, or
    None. Its own: another check's engine may be transcribing at the same moment in
    another lane, and that one is not stopped by this engine's fast-tracked ingest."""
    def serving(args):
        # The transcriber takes a batch's jobs on its stdin (--serve), one process for all:
        # a real one, run by its venv's python (another check's stand-in, a script run by
        # python3, may still be waiting for work).
        program = args.split()[0].strip('"') if args else ""
        return "transcribe.py" in args and "--serve" in args and (program.endswith("/venv/bin/python") or program.lower().endswith("/venv/scripts/python.exe"))
    if os.name == "nt":
        return next((stat for _, stat, args in processes_ps("transcribe.py") if serving(args)), None)
    import subprocess
    mine = os.environ.get("EDITBRAIN_SOCKET", "")
    from check_media import serves
    for line in subprocess.run(["ps", "-eo", "pid=,ppid=,stat=,args="], capture_output=True, text=True).stdout.splitlines():
        pid, ppid, stat, args = (line.strip().split(None, 3) + ["", "", "", ""])[:4]
        if not serving(args):
            continue
        if sys.platform.startswith("linux"):
            # The engine's environment, which its transcriber was started with.
            try:
                ours = not mine or f"EDITBRAIN_SOCKET={mine}".encode() in open(f"/proc/{pid}/environ", "rb").read().split(b"\0")
            except OSError:
                continue
        else:
            # macOS can't read another process's environment: the transcriber's engine is
            # its parent, and that is ours if it serves the run's socket.
            ours = not mine or serves(ppid, mine)
        if ours:
            return stat[:1]
    return None


class Idle:
    """The processor's idle share between calls, from /proc/stat (Windows: GetSystemTimes)."""

    def __init__(self):
        self.last = None

    def __call__(self):
        if os.name == "nt":
            import ctypes
            idle, kernel, user = (ctypes.c_ulonglong(), ctypes.c_ulonglong(), ctypes.c_ulonglong())
            ctypes.windll.kernel32.GetSystemTimes(ctypes.byref(idle), ctypes.byref(kernel), ctypes.byref(user))
            # The kernel's time includes the idle time.
            now = (idle.value, kernel.value + user.value)
        elif sys.platform == "darwin":
            # host_statistics(HOST_CPU_LOAD_INFO): ticks as user, system, idle, nice.
            import ctypes
            libc = ctypes.CDLL("/usr/lib/libSystem.B.dylib")
            libc.mach_host_self.restype = ctypes.c_uint
            ticks, count = (ctypes.c_uint * 4)(), ctypes.c_uint(4)
            if libc.host_statistics(libc.mach_host_self(), 3, ticks, ctypes.byref(count)) != 0:
                raise OSError("host_statistics(HOST_CPU_LOAD_INFO) failed")
            now = (ticks[2], sum(ticks))
        else:
            v = [int(x) for x in open("/proc/stat", encoding="utf-8").readline().split()[1:9]]
            now = (v[3] + v[4], sum(v))
        was, self.last = self.last, now
        if not was or now[1] == was[1]:
            return None
        return (now[0] - was[0]) / (now[1] - was[1])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--socket")
    a = ap.parse_args()
    os.makedirs(a.dir, exist_ok=True)
    c = Check()
    e = Engine(a.socket)
    cores = os.cpu_count() or 4
    card = "cuda" in subprocess.run(["ffmpeg", "-hide_banner", "-hwaccels"], capture_output=True, text=True).stdout.split()
    srcs = [os.path.join(a.dir, f"take{i}.mp4") for i in range(6)]
    for i, s in enumerate(srcs):
        make(s, 60, ["red", "green", "blue", "yellow", "white", "cyan"][i])

    def job(n):
        return next((j for j in e.status().ingest if j.job == n and os.path.realpath(j.library) == os.path.realpath(LIBRARY)), None)

    def watch(jobs, secs=600, each=None):
        """Until every one of `jobs` is finished, `each` called meanwhile; the jobs."""
        t0 = time.time()
        while time.time() - t0 < secs:
            if each:
                each()
            got = [job(j["job"]) for j in jobs]
            if all(g and g.state not in ("queued", "running") for g in got):
                return got
            time.sleep(0.25)
        return [job(j["job"]) for j in jobs]

    try:
        e.fast_track_ingest(False)
        c.expect(not e.status().ingest_fast_track, "off to start with")

        print("== normal ingest is gentle")
        seen = []
        t0 = time.time()
        jobs = e.ingest(LIBRARY, srcs[:3])
        got = watch(jobs, each=lambda: seen.append(transcodes()))
        gentle_s = time.time() - t0
        c.expect(all(g and g.state == "done" for g in got), f"ingested ({[g.state if g else None for g in got]})")
        flat = [t for s in seen for t in s]
        c.expect(flat and all(n == 19 for n, _ in flat), f"FFmpeg at nice 19 ({sorted({n for n, _ in flat})})")
        c.expect(not any(card_ for _, card_ in flat), "decoding on the processor")
        c.expect(max(len(s) for s in seen) <= 2, f"never more than two at once ({max(len(s) for s in seen)})")
        c.expect(not any("graphics card" in g.note for g in got if g), "the jobs say nothing of the card")
        key = got[0].key

        print("== fast-tracked")
        e.fast_track_ingest(True)
        c.expect(e.status().ingest_fast_track, "on: status says so")
        time.sleep(1.5)
        c.expect(e.status().ingest_fast_track, "with nothing ingested yet, it stays on")
        made0 = e.status().proxy_maker.chunks_made
        seen = []
        maker = []
        t0 = time.time()
        jobs = e.ingest(LIBRARY, srcs[3:])
        e.make_proxies([key])  # asked for meanwhile: the maker waits from the ingest's asking

        idle = Idle()
        spare = []  # the idle share while two ran (one alone, as one ends and the next
        # starts, leaves cores idle the engine rightly doesn't fill: the next is about to)

        def look():
            seen.append(transcodes())
            share = idle()
            if share is not None and len(seen[-1]) == 2:
                spare.append(share)
            st = e.status()
            maker.append((st.proxy_maker.paused, st.proxy_maker.chunks_made, st.ingest_fast_track))
        got = watch(jobs, each=look)
        print(f"  three 60 s 1080p files: {gentle_s:.1f} s gently, {time.time() - t0:.1f} s fast-tracked")
        c.expect(all(g and g.state == "done" for g in got), f"ingested ({[(g.state, g.note) if g else None for g in got]})")
        flat = [t for s in seen for t in s]
        c.expect(flat and all(n == 0 for n, _ in flat), f"FFmpeg at the engine's own priority ({sorted({n for n, _ in flat})})")
        if card:
            c.expect(flat and all(card_ for _, card_ in flat), "decoding on the graphics card (-hwaccel cuda)")
            c.expect(all("decoded on the graphics card" in g.note for g in got if g), f"the jobs say so ({got[0].note if got and got[0] else None!r})")
        else:
            print("  (no CUDA in this FFmpeg: decoding on the card not checked)")
        most = max(len(s) for s in seen)
        roomy = sum(1 for x in spare if x >= 0.3) >= 16  # four seconds or more with a third of the processor idle
        if cores >= 6 and (roomy or most >= 3):
            c.expect(most >= 3, f"more than two at once with cores idle ({most} at most, {cores} threads)")
        else:
            print(f"  ({most} at most at once; {cores} threads, the processor idle {max(spare, default=0):.0%} at most with two running: a third not expected)")
        while_on = [m for m in maker if m[2]]
        c.expect(while_on and all(m[1] == made0 for m in while_on), f"no proxy made while it is on ({made0} then {[m[1] for m in while_on][-1:]})")
        c.expect(any(m[0] for m in while_on), "the proxy maker says it is paused")

        print("== the ingest done, it goes off")
        t0 = time.time()
        while time.time() - t0 < 10 and e.status().ingest_fast_track:
            time.sleep(0.2)
        c.expect(not e.status().ingest_fast_track, f"off by itself once the ingest is done ({time.time() - t0:.1f} s)")
        t0 = time.time()
        while time.time() - t0 < 120 and e.status().proxy_maker.chunks_made == made0:
            time.sleep(0.25)
        c.expect(e.status().proxy_maker.chunks_made > made0, "the proxies asked for meanwhile are made")
        e.cancel_proxies()

        print("== turned off by hand")
        e.fast_track_ingest(True)
        jobs = e.ingest(LIBRARY, srcs, again=True)
        t0 = time.time()
        while time.time() - t0 < 60 and not transcodes():
            time.sleep(0.2)
        e.fast_track_ingest(False)
        c.expect(not e.status().ingest_fast_track, "off when turned off")
        seen = []
        started = {j["job"] for j in jobs if job(j["job"]).state == "running"}
        later = [j for j in jobs if j["job"] not in started]
        got = watch(jobs, each=lambda: seen.append(transcodes()))
        c.expect(all(g and g.state == "done" for g in got), f"all ingested ({[g.state if g else None for g in got]})")
        late = [g for g in got if g and g.job in {j["job"] for j in later}]
        c.expect(late and not any("graphics card" in g.note for g in late), "the jobs started after are decoded on the processor")
        c.expect(seen and any(any(n == 19 for n, _ in s) for s in seen), "and run gently again (nice 19)")

        print("== transcription waits")
        if not os.path.exists(test_media("tools/venv/bin/python")):
            print("  (no transcription tools in the test media: not checked)")
        else:
            # One transcribing when it goes on is stopped where it is (SIGSTOP), and carries on after.
            e.transcribe([got[0].key], again=True)
            t0 = time.time()
            def busy():
                j = next((t for t in e.status().transcribing if t.key == got[0].key), None)
                return j is not None and j.state == "running"
            seen_wait = []
            while time.time() - t0 < 120:
                tr, b = transcriber_running(), busy()
                if not seen_wait or seen_wait[-1][1:] != (tr, b):
                    seen_wait.append((round(time.time() - t0, 1), tr, b))
                if tr and b:
                    break
                time.sleep(0.2)
            print(f"  waiting for it to transcribe: {seen_wait} ({[(t.key, t.state) for t in e.status().transcribing]})")
            e.fast_track_ingest(True)
            jobs = e.ingest(LIBRARY, srcs[4:], again=True)
            time.sleep(1.0)
            states = [transcriber_running() for _ in range(5) if not time.sleep(0.2)]
            c.expect(states and all(s == "T" for s in states), f"one transcribing when it goes on is stopped where it is ({states})")
            # One asked for meanwhile waits.
            e.transcribe([got[1].key], again=True)
            time.sleep(1.0)
            waits = next((t for t in e.status().transcribing if t.key == got[1].key), None)
            c.expect(waits is not None and waits.state == "queued", f"one asked for meanwhile waits ({waits.state if waits else None})")
            watch(jobs)
            t0 = time.time()
            while time.time() - t0 < 300 and any(t.state in ("queued", "running") for t in e.status().transcribing):
                time.sleep(0.5)
            ts = {t.key: t.state for t in e.status().transcribing}
            c.expect(ts.get(got[0].key) == "done" and ts.get(got[1].key) == "done", f"the ingest done, both are transcribed ({ts})")
    finally:
        e.fast_track_ingest(False)
        e.cancel_ingest(LIBRARY)
        e.clear_ingested()
    for f in c.failures:
        print(f"FAIL: {f}")
    print(f"Fast-track check: {'FAIL' if c.failures else 'PASS'}")
    sys.exit(1 if c.failures else 0)


if __name__ == "__main__":
    main()
