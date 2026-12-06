#!/usr/bin/env python3
"""M5 engine acceptance test, driven only through the engine's socket.

Five layers of DNxHR HQ 1080p23.976 plus 24 PCM tracks from the media SSD: play,
JKL, reverse and cold-cache scrub with no dropped frames. A second run mixes one
UHD 10-bit layer and four HD layers (8 and 10 bit) on a UHD canvas. Each run can go
through the half and the full float working space.

The test media (scripts/m5_media.sh) carries each frame's number as a binary code
in its top-left corner; after every phase the code is read back off the composited
canvas for each visible layer, so the check covers decode, upload, conversion and
placement, not just the pacer's bookkeeping.

Usage: start the engine (target/release/editbrain-engine), then
    .venv/bin/python python/m5_check.py --library <m5/lib> --audio <m3/hour24.mov>
"""

import argparse
import json
import os
import random
import statistics
import subprocess
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "editbrain_api"))
from editbrain.client import Engine  # noqa: E402

RATE = (24000, 1001)
FPS = RATE[0] / RATE[1]
FRAME_US = 1e6 / FPS
REVERSE_GRACE = 0.5  # seconds of forgiven stale refreshes after reversing out of fast shuttle


def by_name(media):
    return {os.path.splitext(os.path.basename(m.path))[0]: m for m in media}


COLD = []  # the folders and files a cold scrub reads: forgotten by the system before it


def keep_cold(library, media):
    """The library's own files and its clips' originals are what a cold scrub reads."""
    COLD[:] = [library] + [m.path for m in media if os.path.isfile(m.path)]


def forget_files():
    """The system drops what it holds of the files in memory, so a cold scrub reads the
    drive whatever ran before: alone, the same random frames came from memory every run,
    and only a full suite read the drive. On Windows a file opened unbuffered has its
    pages dropped from the cache, which needs no administrator."""
    if sys.platform == "win32":
        import ctypes
        import ctypes.wintypes as w
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.CreateFileW.restype = w.HANDLE
        k32.CreateFileW.argtypes = [w.LPCWSTR, w.DWORD, w.DWORD, w.LPVOID, w.DWORD, w.DWORD, w.HANDLE]
        GENERIC_READ, SHARE_ALL, OPEN_EXISTING, NO_BUFFERING = 0x80000000, 0x7, 3, 0x20000000

        def drop(path):
            h = k32.CreateFileW(path, GENERIC_READ, SHARE_ALL, None, OPEN_EXISTING, NO_BUFFERING, None)
            if h not in (None, w.HANDLE(-1).value):
                k32.CloseHandle(h)
    elif hasattr(os, "posix_fadvise"):
        def drop(path):
            try:
                fd = os.open(path, os.O_RDONLY)
            except OSError:
                return
            os.posix_fadvise(fd, 0, 0, os.POSIX_FADV_DONTNEED)
            os.close(fd)
    else:
        return
    for top in COLD:
        for path in ([top] if os.path.isfile(top) else [os.path.join(d, f) for d, _, fs in os.walk(top) for f in fs]):
            drop(path)


def runs(media, library):
    m = by_name(media)
    five = [(library, m[f"hd8_{i}"].id, 0, "fit") for i in range(1, 6)]
    # One UHD layer under four HD ones placed 1:1, so the UHD layer's corner and the
    # top HD layer both stay visible.
    mixed = [(library, m["uhd10"].id, 0, "1:1")] + [
        (library, m[n].id, 0, "1:1") for n in ("hd8_1", "hd10_1", "hd8_2", "hd10_2")
    ]
    return {
        "five": dict(size=(1920, 1080), layers=five, visible=[4]),
        # UHD originals at full resolution are beyond this CPU: the mixed run plays them
        # as a measure of the machine, reported but not judged (M7 step 4: auto plays
        # UHD from proxies here). With --shown-at it plays in auto and is judged.
        "mixed": dict(size=(3840, 2160), layers=mixed, visible=[0, 4], cold_judged=False, originals=True),
    }


class Check:
    def __init__(self, e, name, run, frames):
        self.e, self.name, self.run, self.frames = e, name, run, frames
        self.fails = []
        self.results = {}
        self.informational = False

    def fail(self, msg):
        # A run of originals the machine cannot keep up with is reported, not judged.
        if self.informational or self.run.get("originals"):
            print(f"  (not judged in M5) {msg}")
            return
        print(f"  FAIL: {msg}")
        self.fails.append(f"{self.name}: {msg}")

    def wait_shown(self, frame, timeout=2.0):
        t0 = time.perf_counter()
        while time.perf_counter() - t0 < timeout:
            s = self.e.status()
            if s.pacer.shown_frame == frame:
                return s, time.perf_counter() - t0
            time.sleep(0.002)
        return self.e.status(), None

    def read_code(self, layer):
        """The frame number burned into a layer, read off the canvas, or None."""
        s = self.e.status()
        l = s.layers[layer]
        cell = l.width / 60.0
        y = int(l.y + cell / 2)
        x0 = int(l.x)
        w = int(16 * cell)
        if w <= 0 or y < 0 or x0 < 0 or x0 + w > s.width or y >= s.height:  # no place yet: no code
            return None
        px = self.e.read_pixels(x0, y, w, 1)
        code = 0
        for k in range(16):
            x = int((k + 0.5) * cell)
            if px[4 * x + 1] > 0.5:
                code |= 1 << k
        return code

    def verify_codes(self, phase):
        s = self.e.status()
        want = s.pacer.shown_frame
        for i in self.run["visible"]:
            got = self.read_code(i)
            if got != want:
                self.fail(f"{phase}: layer {i} shows frame {got} on the canvas, expected {want}")
                return False
        return True

    def reset(self):
        """Zero the engine's counters; audio counters can't be reset, so remember them."""
        self.e.reset_stats()
        a = self.e.status().audio
        self.audio0 = (a.xruns, a.starved_frames)

    def clean(self, s, phase, forgiven=(0, 0, 0)):
        """forgiven: (late, stale, upload waits) allowed, e.g. just after a fast reversal."""
        p, a, r = s.pacer, s.audio, s.render
        xruns, starved = a.xruns - self.audio0[0], a.starved_frames - self.audio0[1]
        line = (f"late {p.late_ticks}, stale {p.stale_ticks}, upload waits {r.upload_waits}, missed vsyncs {r.missed_vsyncs}, "
                f"xruns {xruns}, starved {starved}, max tick {p.max_tick_us} us, "
                f"max upload {r.max_upload_us} us ({r.direct_uploads} direct of {r.uploads}), max staging copy {r.max_stage_us} us, "
                f"max composite {r.max_composite_us} us")
        if any(forgiven):
            line += f" (of which forgiven in fast shuttle or after fast reversals: late {forgiven[0]}, stale {forgiven[1]}, upload waits {forgiven[2]})"
        ok = (p.late_ticks <= forgiven[0] and p.stale_ticks <= forgiven[1] and r.upload_waits <= forgiven[2] and r.missed_vsyncs == 0
              and xruns == 0 and starved == 0)
        if not ok:
            self.fail(f"{phase}: dropped frames ({line})")
        # Into a window, every refresh must have come from its vsync: a stall means the
        # timer paced it (the screen off or locked), so the run proves nothing about it.
        if s.viewer.open and r.viewer_stalls:
            self.fail(f"{phase}: the window stalled {r.viewer_stalls} times and was paced by the timer; is the screen off or locked?")
        return line

    def play(self, seconds):
        e = self.e
        # Play from cold: park on frame 0 with nothing in RAM or the page cache, give the
        # engine the half second a person takes to press play, then play.
        e.evict_caches()
        e.seek_frame(0)
        self.wait_shown(0)
        time.sleep(0.5)
        self.reset()
        start = e.status().pacer.shown_frame
        e.play()
        t0 = time.perf_counter()
        last_report = 0
        while time.perf_counter() - t0 < seconds:
            time.sleep(0.25)
            el = time.perf_counter() - t0
            if el - last_report >= 60:
                last_report = el
                s = e.status()
                print(f"    {el:5.0f} s  frame {s.pacer.shown_frame:6d}  late {s.pacer.late_ticks}  stale {s.pacer.stale_ticks}  "
                      f"missed vsyncs {s.render.missed_vsyncs}  xruns {s.audio.xruns - self.audio0[0]}")
        e.pause()
        time.sleep(0.3)
        s = e.status()
        advanced = s.pacer.shown_frame - start
        line = self.clean(s, "play")
        print(f"  play 1x {seconds} s: frames {start}..{s.pacer.shown_frame}, {s.pacer.frames_shown} pictures for "
              f"{advanced} frames advanced; {line}")
        if s.pacer.frames_shown < advanced:
            self.fail(f"play: {advanced - s.pacer.frames_shown} frames never reached the screen")
        self.verify_codes("after play")
        self.results["play"] = dict(seconds=seconds, frames=advanced, shown=s.pacer.frames_shown,
                                    late=s.pacer.late_ticks, missed_vsyncs=s.render.missed_vsyncs,
                                    max_tick_us=s.pacer.max_tick_us, max_upload_us=s.render.max_upload_us)

    def jkl(self):
        """J, K and L from a stop, judged in every run."""
        self._shuttle("jkl", [(1, 1), (1, 2), (1, 4), (0, 0), (-1, 1), (-1, 2), (0, 0)], judged=True)

    def reversals(self):
        """L straight to J and J straight to L, with no K between. Reversing out of fast
        shuttle (above 1x), only every Nth frame behind the playhead was ever decoded: a
        few stale refreshes in the first REVERSE_GRACE seconds are forgiven, none after;
        reversing from 1x must drop nothing. Runs whose cold work waits for proxies
        (the UHD mix, M5b) are measured and reported, not judged."""
        self._shuttle("reversals", [(1, 1), (1, 2), (1, 4), (-1, 1), (-1, 2), (1, 1), (-1, 1), (0, 0)],
                      judged=self.run.get("cold_judged", True))

    def _shuttle(self, phase, steps, judged):
        e = self.e
        mid = self.frames // 2
        e.seek_frame(mid)
        self.wait_shown(mid)
        time.sleep(0.5)  # as in play(): the moment a person takes before pressing L
        self.reset()
        self.informational = not judged
        prev, prev_speed = 0, 0
        forgiven = [0, 0, 0]
        settles = []
        counts = lambda st: (st.pacer.late_ticks, st.pacer.stale_ticks, st.render.upload_waits)  # noqa: E731
        for direction, speed in steps:
            reversal = prev and direction == -prev
            fast_reversal = reversal and prev_speed > 1
            before = counts(e.status())
            e.shuttle(direction)
            if reversal:
                # Watch for a second: how long until the refreshes stop being late.
                t0, last, settled = time.perf_counter(), before, 0.0
                while time.perf_counter() - t0 < 1.0:
                    c = counts(e.status())
                    if c != last:
                        last, settled = c, time.perf_counter() - t0
                    time.sleep(0.01)
                if fast_reversal:
                    forgiven = [f + a - b for f, a, b in zip(forgiven, last, before)]
                    settles.append(settled)
            if direction == 0:
                prev, prev_speed = 0, 0
                time.sleep(0.4)
                st = e.status()
                print(f"  K: holding at frame {st.pacer.shown_frame}; so far late {st.pacer.late_ticks}, upload waits {st.render.upload_waits}")
                continue
            time.sleep(0.15)  # let the new segment reach the DAC
            f0, t0 = e.status().frame, time.perf_counter()
            time.sleep(2.0)
            f1, t1 = e.status().frame, time.perf_counter()
            if speed > 1 and not reversal and not self.run.get("cold_judged", True):
                # Full-resolution UHD above 1x has no slack to stage every frame (M5b):
                # a refresh that keeps the old picture is forgiven there.
                forgiven[2] += counts(e.status())[2] - before[2]
            moved = (f1 - f0) / (t1 - t0)
            want = direction * speed * FPS
            key = "L" if direction > 0 else "J"
            if reversal:
                key += " (straight from " + ("L" if prev > 0 else "J") + \
                    f", held {e.status().pacer.max_reverse_wait_us / 1000:.0f} ms at most so far, settled in {settled * 1000:.0f} ms)"
            prev, prev_speed = direction, speed
            st = e.status()
            print(f"  {key} {speed}x: {moved:+.1f} frames/s (want {want:+.1f}); so far late {st.pacer.late_ticks}, "
                  f"upload waits {st.render.upload_waits}")
            if abs(moved - want) > abs(want) * 0.05 + 1:
                self.fail(f"shuttle {key} {speed}x moved {moved:+.1f} frames/s, want {want:+.1f}")
        s = e.status()
        line = self.clean(s, phase, tuple(forgiven))
        worst = max(settles, default=0)
        if worst > REVERSE_GRACE:
            self.fail(f"{phase}: reversing out of fast shuttle took {worst * 1000:.0f} ms to settle, "
                      f"more than {REVERSE_GRACE * 1000:.0f}")
        self.informational = False
        print(f"  {'JKL' if phase == 'jkl' else 'Reversals'}{'' if judged else ' (not judged in M5)'}: {line}")
        self.verify_codes(f"after {phase}")
        self.results[phase] = dict(late=s.pacer.late_ticks, stale=s.pacer.stale_ticks, upload_waits=s.render.upload_waits,
                                   reverse_settle_ms=[round(x * 1000) for x in settles])

    def scrub(self, jumps=24, drag=48):
        e = self.e
        rng = random.Random(5)
        e.pause()
        # Parked, the caches emptied: the picture showing needs nothing, so its frames come
        # back as prefetch. Decoded urgently, each takes every core from the next jump.
        f = rng.randrange(0, self.frames)
        e.seek_frame(f)
        self.wait_shown(f)
        time.sleep(0.3)
        e.reset_stats()
        n0 = e.status().decode.frames_decoded
        e.evict_caches()
        time.sleep(0.3)
        d = e.status().decode
        print(f"  caches emptied, parked: {d.frames_decoded - n0} frames decoded again, longest urgent wait {d.max_urgent_us / 1000:.1f} ms")
        if d.max_urgent_us:
            self.fail(f"caches emptied, parked: the picture showing was decoded again urgently ({d.max_urgent_us / 1000:.1f} ms)")
        forget_files()
        e.evict_caches()
        self.reset()
        lat = []
        bad = 0
        lands = []
        late = 0
        for _ in range(jumps):
            f = rng.randrange(0, self.frames)
            e.reset_stats()
            t0 = time.perf_counter()
            e.scrub_to(f)
            s, took = self.wait_shown(f)
            if took is None:
                self.fail(f"cold scrub to {f} never reached the screen")
                continue
            lat.append(took * 1000)
            if not self.verify_codes(f"cold scrub to {f}"):
                bad += 1
            time.sleep(0.02)
            st = e.status()
            lands.append(st.pacer.max_land_us / 1000)
            late += st.pacer.late_ticks
            e.evict_caches()
            time.sleep(0.05)
        print("    landing per jump, ms:", " ".join(f"{x:.0f}" for x in lands))
        s = e.status()
        settle = max(lands) * 1000
        print(f"  cold scrub, {jumps} random frames: command to screen median {statistics.median(lat):.1f} ms, "
              f"max {max(lat):.1f} ms (includes the audio device's latency); engine landing time max {settle / 1000:.1f} ms; "
              f"late {late}, wrong frames {bad}")
        if settle > FRAME_US:
            self.fail(f"cold scrub: a frame took {settle / 1000:.1f} ms to land, more than one frame interval")
        if late:
            self.fail(f"cold scrub: {late} late refreshes")
        # Dragging: one frame further every frame interval, from cold.
        start = rng.randrange(0, self.frames - drag)
        e.evict_caches()
        self.reset()
        t0 = time.perf_counter()
        for i in range(drag):
            e.scrub_to(start + i)
            next_t = t0 + (i + 1) / FPS
            time.sleep(max(0.0, next_t - time.perf_counter()))
        s, took = self.wait_shown(start + drag - 1)
        print(f"  cold drag, {drag} frames at {FPS:.3f}/s: landed {'yes' if took is not None else 'NO'}, "
              f"engine landing time max {s.pacer.max_land_us / 1000:.1f} ms, late {s.pacer.late_ticks}, "
              f"pictures {s.pacer.frames_shown}")
        if took is None or s.pacer.late_ticks or s.pacer.max_land_us > FRAME_US:
            self.fail(f"cold drag: late {s.pacer.late_ticks}, landing {s.pacer.max_land_us / 1000:.1f} ms")
        self.verify_codes("after drag")
        self.results["scrub"] = dict(median_ms=statistics.median(lat), max_ms=max(lat), max_settle_us=settle,
                                     drag_settle_us=s.pacer.max_land_us, wrong=bad)


def command_speed(e, n=2000):
    t = []
    for _ in range(n):
        t0 = time.perf_counter()
        e.ping()
        t.append((time.perf_counter() - t0) * 1e6)
    c = []
    for i in range(n):
        t0 = time.perf_counter()
        e.set_mix(0, 0.02, -1.0)
        c.append((time.perf_counter() - t0) * 1e6)
    t.sort()
    c.sort()
    q = lambda v, f: v[int(len(v) * f)]  # noqa: E731
    print(f"command speed: ping median {q(t, 0.5):.0f} us, p99 {q(t, 0.99):.0f} us; "
          f"set_mix command median {q(c, 0.5):.0f} us, p99 {q(c, 0.99):.0f} us")
    return dict(ping_median_us=q(t, 0.5), ping_p99_us=q(t, 0.99), command_median_us=q(c, 0.5), command_p99_us=q(c, 0.99))


def key_check(e):
    """The viewer's keys can be rebound to anything through the API, then put back."""
    defaults = {"l": "SHUTTLE_FORWARD", "j": "SHUTTLE_BACK", "k": "STOP", "space": "PLAY",
                "arrowright": "STEP_FORWARD", "arrowleft": "STEP_BACK", "ctrl+shift+f": "FULL_SCREEN"}
    ok = e.key_bindings() == defaults
    e.set_key_bindings({"Shift+F5": "SHUTTLE_BACK", "j": None})
    got = e.key_bindings()
    ok &= got.get("shift+f5") == "SHUTTLE_BACK" and "j" not in got
    e.set_key_bindings({}, reset_to_defaults=True)
    ok &= e.key_bindings() == defaults
    print(f"key bindings: rebind, unbind and reset through the API {'work' if ok else 'FAILED'}")
    return ok


def bounds_check(e):
    """J into the start and L into the end stop there and say so; seeks past either end
    land on the first frame, or the end itself, just past the last frame (Avid's end of
    sequence, black), and L from there plays nothing."""
    START, END = 1, 2  # TimelineLimit
    end = e.status().end_frame
    held = lambda frame, limit: (lambda s: s.pacer.shown_frame == frame and s.limit == limit and s.motion_num == 0)(e.status())  # noqa: E731
    ok = True
    e.seek_frame(-60)
    time.sleep(0.3)
    ok &= held(0, START)
    e.seek_frame(24)
    time.sleep(0.3)
    e.shuttle(-1)
    time.sleep(1.6)
    ok &= held(0, START)
    e.seek_frame(end - 24)
    time.sleep(0.3)
    e.shuttle(1)
    time.sleep(1.6)
    ok &= held(end - 1, END)
    e.shuttle(1)
    time.sleep(0.3)
    ok &= held(end - 1, END)
    e.seek_frame(end + 1000)
    time.sleep(0.3)
    ok &= held(end, END)
    e.shuttle(1)
    time.sleep(0.5)
    ok &= held(end, END)
    e.shuttle(0)
    print(f"timeline bounds: J and L stop at the start and the end (frame {end - 1}), a seek past it lands just after ({end}), and say so: {'yes' if ok else 'NO'}")
    return ok


def offset_check(e):
    """A sync offset of -2 s holds the picture 2 s behind the sound, and it stops on
    the same frame 2 s after the sound does. (A positive offset holds the sound back
    after the mixer, which the engine's own clock can't see: that one is by ear, or the
    audio crate's unit test.)"""
    before = e.status().sync_offset
    e.set_sync_offset(ms=-2000)
    e.seek_frame(500)
    time.sleep(2.5)
    e.reset_stats()
    e.play()
    time.sleep(4)
    s = e.status()
    behind = s.frame - s.pacer.shown_frame
    e.shuttle(0)
    time.sleep(2.5)
    s2 = e.status()
    e.set_sync_offset(samples=before)
    want = 2 * FPS
    ok = abs(behind - want) <= 2 and s2.frame == s2.pacer.shown_frame and s2.pacer.late_ticks == 0
    print(f"sync offset -2 s: picture {behind} frames behind the sound while playing (want {want:.0f}), "
          f"{'on the same frame' if s2.frame == s2.pacer.shown_frame else 'NOT on the same frame'} 2.5 s after stopping, "
          f"late {s2.pacer.late_ticks}: {'yes' if ok else 'NO'}")
    return ok


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--socket")
    ap.add_argument("--library", required=True)
    ap.add_argument("--audio", required=True, help="24-track MOV from scripts/m3_media.sh")
    ap.add_argument("--run", choices=["five", "mixed", "both"], default="both")
    ap.add_argument("--space", choices=["half", "full", "both"], default="both")
    ap.add_argument("--play-seconds", type=int, default=120)
    ap.add_argument("--viewer", action="store_true", help="open the engine's preview window")
    ap.add_argument("--client-window", action="store_true", help="play into a window this client owns (python/client_window.py) instead")
    ap.add_argument("--workers", type=int, default=0)
    ap.add_argument("--slice-threads", type=int, default=0)
    ap.add_argument("--json", help="write the results here")
    ap.add_argument("--shown-at", help="WxH the canvas is shown at, so proxies play where they cover it (M5b); "
                    "the mixed run's cold scrub is then judged")
    a = ap.parse_args()

    e = Engine(a.socket)
    if a.viewer:
        e.viewer(True, 1280, 720)
        time.sleep(1.0)
    window = None
    if a.client_window:
        window = subprocess.Popen([sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)), "client_window.py"), "--title", "M5 run"],
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        e.show_in(json.loads(window.stdout.readline())["window"])
        time.sleep(1.0)
    st = e.status()
    print(f"engine: {st.render.gpu}; display {st.render.display_hz:.2f} Hz; viewer {'open' if st.viewer.open else 'closed'}"
          + (f", the client's window {st.viewer.window:#x} at {st.viewer.width}x{st.viewer.height}" if st.viewer.window else ""))
    media = e.list_media(a.library)
    keep_cold(a.library, media)
    defs = runs(media, a.library)
    audio = [(a.audio, t, 0, 0.02, -1.0 if t % 2 else 1.0) for t in range(24)]
    results = {}
    fails = []
    for run in (["five", "mixed"] if a.run == "both" else [a.run]):
        d = defs[run]
        e.open_session(RATE, d["size"], d["layers"], audio, workers=a.workers, slice_threads=a.slice_threads)
        if a.shown_at:
            w, h = (int(x) for x in a.shown_at.split("x"))
            e.set_proxy("auto", rest_ms=250, shown_at=(w, h))
            d["cold_judged"] = True
            d["originals"] = False
        else:
            e.set_proxy("originals" if d.get("originals") else "auto", shown_at=(0, 0))
        # The engine warms its decoders up in the background after opening a session.
        t0 = time.perf_counter()
        while e.status().decode.warming and time.perf_counter() - t0 < 30:
            time.sleep(0.05)
        print(f"decoders warm {time.perf_counter() - t0:.1f} s after the session opened")
        frames = min(m.frames for m in media if m.id in [l[1] for l in d["layers"]])
        if "command" not in results:
            results["command"] = command_speed(e)
            if not key_check(e):
                fails.append("key bindings: rebinding through the API did not work")
            if not bounds_check(e):
                fails.append("timeline bounds: playback or a seek did not stop at the start or end")
            if not offset_check(e):
                fails.append("sync offset: the picture was not held back by the offset")
        for space in (["half", "full"] if a.space == "both" else [a.space]):
            e.set_working_space(space)
            s = e.status()
            name = f"{run}/{space}"
            print(f"== {name}: {len(d['layers'])} layers on a {s.width}x{s.height} canvas"
                  + (f" shown at {a.shown_at}" if a.shown_at else "") + f", 24 audio tracks on {s.audio.device}, "
                  f"{s.decode.workers} decode workers x {s.decode.slice_threads} slice threads")
            c = Check(e, name, d, frames)
            c.play(a.play_seconds)
            c.jkl()
            c.reversals()
            c.informational = not d.get("cold_judged", True)
            c.scrub()
            c.informational = False
            results[name] = c.results
            fails += c.fails
    e.pause()
    if a.json:
        with open(a.json, "w", encoding="utf-8") as f:
            json.dump(dict(results=results, fails=fails), f, indent=2)
    if fails:
        for f in fails:
            print("FAIL:", f)
        print("M5 check: FAIL")
        sys.exit(1)
    print("M5 check: PASS")


if __name__ == "__main__":
    main()
