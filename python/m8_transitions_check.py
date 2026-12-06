"""Picture transitions: dissolves, dips and wipes at a cut, played and rendered.

    .venv/bin/python python/m8_transitions_check.py --dir /tmp/m8

Two flat-color 23.976 clips, made here with FFmpeg and ingested into a fresh library,
are cut together on V1 with handles either side of the cut. A transition put on the
cut is one undo step and fast; on the monitor each of its frames is the mix the blend
math says (media::blend, the CPU reference), and outside it each clip is untouched.
One asking for more than the handles hold plays shortened, and says so. Removing it
cuts again. A render of it shows the same frames the monitor does.

With nothing against it, an item's start or end takes one too: the first shot fades up
from black and the last out to it on the bottom track; B on V2 over A comes in and goes
out over A, inside its own length (no handles needed), as rendered; a cut made against
that edge lets it lapse.
"""

import argparse
import os
import shutil
import subprocess
import sys
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
from check_media import fresh_library  # noqa: E402
import check_media as CM  # noqa: E402
from editbrain.client import Engine, EngineError, test_media  # noqa: E402

LIBRARIES = test_media("m8t")
FLICKS = 705_600_000
RATE = (24000, 1001)
F = FLICKS * 1001 // 24000  # flicks a frame
CANVAS = (640, 360)
CUT = 96  # the cut, in frames
SOFT = 0.04  # media::blend::WIPE_SOFT


class Check:
    def __init__(self):
        self.fails = []

    def expect(self, ok, what):
        print(f"  {'ok' if ok else 'FAIL'}: {what}")
        if not ok:
            self.fails.append(what)


def luma(rgb):
    """Rec. 709 luma of R'G'B' in 8-bit codes."""
    return 16 + 219 * (0.2126 * rgb[..., 0] + 0.7152 * rgb[..., 1] + 0.0722 * rgb[..., 2])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--socket")
    a = ap.parse_args()
    c = Check()
    e = Engine(a.socket)
    st = e.status()
    was = CM.output_was(st)
    os.makedirs(a.dir, exist_ok=True)
    out = os.path.join(a.dir, "transition_renders")
    shutil.rmtree(out, ignore_errors=True)
    os.makedirs(out)
    srcs = []
    for name, colour in (("blue", "0x3060a0"), ("orange", "0xc08040")):
        src = os.path.join(a.dir, f"flat_{name}.mp4")
        if not os.path.isfile(src):
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"color=c={colour}:s=640x360:r=24000/1001", "-t", "10",
                            "-c:v", "libx264", "-g", "6", "-pix_fmt", "yuv420p", src], check=True)
        srcs.append(src)
    library = fresh_library(LIBRARIES)

    def show(n):
        """The canvas at frame n, R'G'B', from the originals."""
        e.seek_frame(n)
        t0 = time.time()
        while time.time() - t0 < 5 and e.status().pacer.shown_frame != n:
            time.sleep(0.01)
        px = np.frombuffer(e.read_pixels(0, 0, *CANVAS, originals=True), np.float32).reshape(CANVAS[1], CANVAS[0], 4)
        return px[..., :3].copy()

    def at(px, x, y=0.5):
        return px[int(y * CANVAS[1]), int(x * CANVAS[0])]

    try:
        e.set_output(folder=out, takeover=True)
        keys = []
        for src in srcs:
            jobs = e.ingest(library, [src])
            t0 = time.time()
            while time.time() - t0 < 300:
                j = next((j for j in e.status().ingest if j.library == jobs[0]["library"] and j.job == jobs[0]["job"]), None)
                if j and j.state in ("done", "rejected", "failed"):
                    break
                time.sleep(0.2)
            keys.append(j.key)
        e.close_project()
        path = os.path.join(a.dir, "transitions.ebp")
        for ext in ("", "-wal", "-shm"):
            if os.path.exists(path + ext):
                os.remove(path + ext)
        shutil.rmtree(os.path.splitext(path)[0] + " Bins", ignore_errors=True)
        e.open_project(path)
        clip_a, clip_b = e.add_clip("A", keys[0]), e.add_clip("B", keys[1])
        seq = e.add_sequence("dissolves", RATE, size=CANVAS)
        v1 = e.add_track(seq, "video", "V1")
        # A from its frame 48, B from its frame 48: 96 frames of handle after A's out,
        # 48 before B's in.
        e.edit_source("overwrite", seq, clip_a, ["V1"], 48 * F, CUT * F, 0)
        e.edit_source("overwrite", seq, clip_b, ["V1"], 48 * F, CUT * F, CUT * F)
        e.play_sequence(seq, size=CANVAS)
        pure_a, pure_b = at(show(40), 0.5), at(show(150), 0.5)
        c.expect(np.abs(pure_a - pure_b).min() > 0.1, f"A and B are far apart in every channel ({pure_a}, {pure_b})")

        print("== a dissolve, centered")
        undo_before = e.project()["undo"]
        t = time.perf_counter()
        rows = e.set_transition([v1], CUT * F + 5 * F, frames=24)
        ms = (time.perf_counter() - t) * 1e3
        r = rows[0] if rows else {}
        c.expect(len(rows) == 1 and (r["kind"], r["align"], r["cut"], r["before"], r["after"], r["shortened"]) == ("dissolve", "centre", CUT, 12, 12, False),
                 f"set on the cut nearest, 12 frames either side ({rows})")
        c.expect(ms < 20, f"setting it takes {ms:.1f} ms (under 20)")
        c.expect(e.transitions(seq) == rows, "GetTransitions says the same")
        wrong = []
        for n in (83, 84, 85, 90, 95, 96, 101, 107, 108):
            k = n - (CUT - 12)
            alpha = min(max((k + 0.5) / 24, 0.0), 1.0) if 0 <= k < 24 else (0.0 if k < 0 else 1.0)
            want = pure_a + (pure_b - pure_a) * alpha
            got = at(show(n), 0.5)
            if np.abs(got - want).max() > 2e-3:
                wrong.append((n, round(alpha, 4), got.round(4).tolist(), want.round(4).tolist()))
        c.expect(not wrong, f"each frame is A to B by (k + 1/2)/24, A whole before it and B after ({wrong or 'all 9 right'})")
        px = show(CUT)
        flat = np.abs(px - px[0, 0]).max()
        c.expect(flat < 1e-3, f"a dissolve is the same all over the frame (spread {flat:.5f})")

        print("== undo")
        undo = e.project()["undo"]
        e.undo()
        gone = e.transitions(seq) == [] and np.abs(at(show(90), 0.5) - pure_a).max() < 2e-3
        e.redo()
        c.expect(gone and len(e.transitions(seq)) == 1, f"one undo step ({undo!r} after {undo_before!r}): undone, it cuts")

        print("== shortened to the handles")
        rows = e.set_transition([v1], CUT * F, frames=120)
        r = rows[0] if rows else {}
        c.expect(rows and (r["frames"], r["before"], r["after"], r["shortened"]) == (120, 48, 60, True),
                 f"asking 120 centered: B has 48 frames before its in, so 48 before and 60 after ({rows})")
        got = at(show(CUT - 48), 0.5)
        want = pure_a + (pure_b - pure_a) * (0.5 / 108)
        c.expect(np.abs(got - want).max() < 2e-3, f"it starts 48 frames before the cut ({got}, want {want})")

        print("== a dip to black")
        e.set_transition([v1], CUT * F, frames=24, kind="dip_black")
        wrong = []
        for n in (86, 90, 95, 96, 101, 105):
            p = (n - (CUT - 12) + 0.5) / 24
            want = pure_a * (1 - min(1, 2 * p)) if p < 0.5 else pure_b * (1 - min(1, 2 * (1 - p)))
            got = at(show(n), 0.5)
            if np.abs(got - want).max() > 2e-3:
                wrong.append((n, round(p, 4), got.round(4).tolist(), want.round(4).tolist()))
        c.expect(not wrong, f"out to black over its first half, in from it over its second ({wrong or 'all 6 right'})")

        print("== a wipe, leftwards")
        e.set_transition([v1], CUT * F, frames=24, kind="wipe_left")
        wrong = []
        for n in (86, 96, 104):
            px = show(n)
            edge = (n - (CUT - 12) + 0.5) / 24
            for x in (0.05, 0.3, 0.5, 0.7, 0.95):
                u = 1 - (int(x * CANVAS[0]) + 0.5) / CANVAS[0]
                cover = min(max((edge - u) / SOFT + edge, 0.0), 1.0)
                want = pure_a + (pure_b - pure_a) * cover
                got = at(px, x)
                if np.abs(got - want).max() > 2e-3:
                    wrong.append((n, x, round(cover, 3), got.round(4).tolist(), want.round(4).tolist()))
        c.expect(not wrong, f"B comes in from the right, its soft edge where the math says ({wrong or 'all 15 right'})")

        print("== rendered")
        e.set_transition([v1], CUT * F, frames=24)
        ref = {n: luma(at(show(n), 0.5)) for n in range(CUT - 14, CUT + 14)}
        job = e.render(seq, "ProRes 422 HQ", frm=CUT - 14, to=CUT + 14, path=os.path.join(out, "dissolve.mov"))
        t0 = time.time()
        while time.time() - t0 < 120:
            j = next((r for r in e.status().renders if r.id == job), None)
            if j and j.state in ("done", "failed", "cancelled"):
                break
            time.sleep(0.05)
        c.expect(j.state == "done", f"the render finishes ({j.state} {j.note})")
        if j.state == "done":
            w, h = CANVAS
            raw = subprocess.run(["ffmpeg", "-v", "error", "-i", os.path.join(out, "dissolve.mov"), "-f", "rawvideo", "-pix_fmt", "yuv422p10le", "-"],
                                 capture_output=True, check=True).stdout
            per = w * h * 4
            got = {CUT - 14 + i: np.frombuffer(raw[i * per:i * per + w * h * 2], np.uint16).reshape(h, w)[h // 2, w // 2] / 4.0
                   for i in range(len(raw) // per)}
            wrong = [(n, round(float(got.get(n, -1)), 2), round(float(ref[n]), 2)) for n in ref if abs(got.get(n, -99) - ref[n]) > 1.0]
            c.expect(len(got) == 28 and not wrong, f"its 28 frames are the monitor's, within a code ({wrong or 'all right'})")

        print("== while playing")
        e.seek_frame(CUT - 60)
        e.play()
        time.sleep(0.3)
        st0 = e.status()
        e.reset_stats()
        times = []
        for i in range(6):
            t = time.perf_counter()
            e.set_transition([v1], CUT * F, frames=24, remove=i % 2 == 0)
            times.append((time.perf_counter() - t) * 1e3)
            time.sleep(0.3)
        st = e.status()
        e.pause()
        c.expect(st.decode.frames_decoded >= st0.decode.frames_decoded and st.pacer.shown_frame > CUT - 60,
                 f"put on and taken off six times while playing, the session plays on ({st0.decode.frames_decoded} then {st.decode.frames_decoded} frames decoded)")
        c.expect(st.render.missed_vsyncs == 0 and st.render.upload_waits <= 6,
                 f"no refresh missed ({st.render.missed_vsyncs}; {st.render.upload_waits} upload waits), each change in at most {max(times):.1f} ms")

        print("== against nothing")
        e.set_transition([v1], CUT * F, remove=True)

        def ramp(first, n, frames, out=False):
            """How far in an item coming in over [first, first + frames) is at frame n."""
            p = min(max((n - first + 0.5) / frames, 0.0), 1.0) if first <= n < first + frames else (0.0 if n < first else 1.0)
            return 1 - p if out else p

        def frames_right(ns, want):
            wrong = []
            for n in ns:
                got = at(show(n), 0.5)
                if np.abs(got - want(n)).max() > 2e-3:
                    wrong.append((n, got.round(4).tolist(), want(n).round(4).tolist()))
            return wrong or "all right"

        undo_before = e.project()["version"]
        rows = e.set_transition([v1], 3 * F, frames=24)
        r = rows[0] if rows else {}
        c.expect(len(rows) == 1 and (r["edge"], r["cut"], r["from"], r["before"], r["after"], r["shortened"]) == ("start", 0, 0, 0, 24, False),
                 f"nearest the sequence's start, the first item comes in from nothing ({rows})")
        c.expect(e.project()["version"] == undo_before + 1, "one undo step")
        wrong = frames_right((0, 5, 12, 23, 24, 40), lambda n: pure_a * ramp(0, n, 24))
        c.expect(wrong == "all right", f"on the bottom track it fades up from black over its first 24 frames ({wrong})")
        end = 2 * CUT
        rows = e.set_transition([v1], end * F - 2 * F, frames=24)
        r = rows[0] if rows else {}
        c.expect(rows and (r["edge"], r["cut"], r["before"], r["after"]) == ("end", end, 24, 0), f"and the last one goes out at the sequence's end ({rows})")
        wrong = frames_right((end - 30, end - 24, end - 12, end - 1), lambda n: pure_b * ramp(end - 24, n, 24, out=True))
        c.expect(wrong == "all right", f"fading to black over its last 24 frames ({wrong})")
        c.expect(len(e.transitions(seq)) == 2, "GetTransitions lists both")

        v2 = e.add_track(seq, "video", "V2")
        e.edit_source("overwrite", seq, clip_b, ["V1"], 0, 40 * F, 20 * F, patch={"V1": v2})
        rows = e.set_transition([v2], 21 * F, frames=12) + e.set_transition([v2], 59 * F, frames=200)
        c.expect([(r["edge"], r["cut"], r["before"], r["after"], r["shortened"]) for r in rows] == [("start", 20, 0, 12, False), ("end", 60, 28, 0, True)],
                 f"B alone on V2: in at its start, and out at its end shortened to what its 40 frames leave ({rows})")

        def over_a(n):
            k = ramp(20, n, 12) if n < 32 else ramp(32, n, 28, out=True)
            a_ = pure_a * ramp(0, n, 24)  # V1 fading up from black below it
            return a_ + (pure_b - a_) * k
        wrong = frames_right((19, 20, 25, 31, 32, 45, 59, 60), over_a)
        c.expect(wrong == "all right", f"over V1 it dissolves in from A and back out to it, no handles needed ({wrong})")
        ref = {n: luma(at(show(n), 0.5)) for n in range(16, 64)}
        job = e.render(seq, "ProRes 422 HQ", frm=16, to=64, path=os.path.join(out, "edges.mov"))
        t0 = time.time()
        while time.time() - t0 < 120:
            j = next((r for r in e.status().renders if r.id == job), None)
            if j and j.state in ("done", "failed", "cancelled"):
                break
            time.sleep(0.05)
        if j.state == "done":
            w, h = CANVAS
            raw = subprocess.run(["ffmpeg", "-v", "error", "-i", os.path.join(out, "edges.mov"), "-f", "rawvideo", "-pix_fmt", "yuv422p10le", "-"],
                                 capture_output=True, check=True).stdout
            per = w * h * 4
            got = {16 + i: np.frombuffer(raw[i * per:i * per + w * h * 2], np.uint16).reshape(h, w)[h // 2, w // 2] / 4.0 for i in range(len(raw) // per)}
            wrong = [(n, round(float(got.get(n, -1)), 2), round(float(ref[n]), 2)) for n in ref if abs(got.get(n, -99) - ref[n]) > 1.0]
            c.expect(len(got) == 48 and not wrong, f"a render shows the monitor's frames ({wrong or 'all 48 right'})")
        else:
            c.expect(False, f"the render finishes ({j.state} {j.note})")
        e.edit_source("overwrite", seq, clip_a, ["V1"], 0, 10 * F, 60 * F, patch={"V1": v2})
        left = [(r["edge"], r["cut"]) for r in e.transitions(seq) if r["track"] == v2]
        c.expect(left == [("start", 20)], f"a clip cut in against B's end makes it a cut: the fade out there lapses ({left})")
        e.undo()
        left = [(r["edge"], r["cut"]) for r in e.transitions(seq) if r["track"] == v2]
        c.expect(left == [("start", 20), ("end", 60)], f"undone, it is back ({left})")
        e.set_transition([v2], 20 * F, remove=True)
        left = [(r["edge"], r["cut"]) for r in e.transitions(seq) if r["track"] == v2]
        c.expect(left == [("end", 60)], f"taken off its start ({left})")

        print("== removed")
        e.set_transition([v1], CUT * F, frames=24)
        e.set_transition([v1], CUT * F, remove=True)
        c.expect(not [r for r in e.transitions(seq) if not r["edge"]] and np.abs(at(show(90), 0.5) - pure_a).max() < 2e-3, "taken off, the cut is a cut again")
        for kw, what in (({"frames": 0}, "no length"), ({"frames": 24, "kind": "spin"}, "an unknown kind"),
                         ({"frames": 24, "align": "middle"}, "an unknown alignment")):
            try:
                e.set_transition([v1], CUT * F, **kw)
                c.expect(False, f"{what} is refused")
            except EngineError as err:
                c.expect(True, f"{what} is refused ({err})")
    finally:
        try:
            e.pause()
        except EngineError:
            pass
        e.set_output(folder=was[0], takeover=was[1])
        e.close_project()
    print(f"M8 transitions check: {'PASS' if not c.fails else 'FAIL'}")
    sys.exit(1 if c.fails else 0)


if __name__ == "__main__":
    main()
