"""Sequence formats: a sequence's own size, rate, pixel aspect and fit.

    .venv/bin/python python/m7c_format_check.py --dir /tmp/m7c

A 25 fps 1280x720 test picture, made here with FFmpeg and ingested into a fresh
library, is cut into a 23.976 vertical (1080x1920) sequence. Its monitor shows at the
sequence's size, not the size it asked for. The clip plays at its own speed: at each
sequence frame it shows the clip frame of that moment. Fit is the sequence's default,
a track's overrides it and an item's overrides that, each landing where the
arithmetic says. A size change while it plays takes at once; the rate cannot change
while anything is on the sequence and can once it is empty again; a new sequence with
a format is one undo step; bad sizes and fits are refused; setting a format is fast.
"""

import argparse
import os
import shutil
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
from check_media import fresh_library  # noqa: E402
from editbrain.client import Engine, EngineError, test_media  # noqa: E402

LIBRARIES = test_media("m7f")
FLICKS = 705_600_000
RATE = (24000, 1001)
F = FLICKS * 1001 // 24000  # flicks a sequence frame
CF = FLICKS // 25  # flicks a clip frame
IN = 2 * FLICKS  # where the cut starts in the clip


class Check:
    def __init__(self):
        self.fails = []

    def expect(self, ok, what):
        print(f"  {'ok' if ok else 'FAIL'}: {what}")
        if not ok:
            self.fails.append(what)


def fit_rect(fit, src, dst):
    sw, sh = src
    dw, dh = dst
    scale = {"fit": min(dw / sw, dh / sh), "fill": max(dw / sw, dh / sh), "1:1": 1.0}[fit]
    w, h = sw * scale, sh * scale
    x, y = (dw - w) / 2, (dh - h) / 2
    if fit == "1:1":
        x, y = int(x // 1), int(y // 1)
    return (x, y, w, h)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--socket")
    a = ap.parse_args()
    c = Check()
    e = Engine(a.socket)
    os.makedirs(a.dir, exist_ok=True)
    src = os.path.join(a.dir, "picture25.mp4")
    if not os.path.isfile(src):
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=size=1280x720:rate=25", "-t", "10",
                        "-c:v", "libx264", "-g", "5", "-pix_fmt", "yuv420p", src], check=True)
    library = fresh_library(LIBRARIES)

    def layer(want=None, secs=5):
        """The one layer's status once it shows `want` (or anything), else as it is."""
        t0 = time.time()
        while True:
            st = e.status()
            ls = list(st.layers)
            if ls and (want is None or ls[0].shown_frame == want) or time.time() - t0 > secs:
                return st, (ls[0] if ls else None)
            time.sleep(0.02)

    def rect(l):
        return (round(l.x, 2), round(l.y, 2), round(l.width, 2), round(l.height, 2))

    def near(r, want):
        return all(abs(p - q) < 0.01 for p, q in zip(r, want))

    try:
        jobs = e.ingest(library, [src])
        t0 = time.time()
        while time.time() - t0 < 300:
            j = next((j for j in e.status().ingest if j.library == jobs[0]["library"] and j.job == jobs[0]["job"]), None)
            if j and j.state in ("done", "rejected", "failed"):
                break
            time.sleep(0.2)
        key = j.key
        e.close_project()
        path = os.path.join(a.dir, "format.ebp")
        for ext in ("", "-wal", "-shm"):
            if os.path.exists(path + ext):
                os.remove(path + ext)
        shutil.rmtree(os.path.splitext(path)[0] + " Bins", ignore_errors=True)
        e.open_project(path)
        clip = e.add_clip("picture25", key)

        print("== a sequence of its own format")
        seq = e.add_sequence("reel", RATE, size=(1080, 1920))
        f = e.sequence_format(seq)
        c.expect(f == {"size": (1080, 1920), "rate": RATE, "aspect": (1, 1), "fit": "fit", "color": "rec709"},
                 f"a new sequence keeps its size, with square pixels, fit and Rec. 709 by default ({f})")
        undo = e.project()["undo"]
        e.undo()
        gone = all(s["id"] != seq for s in e.project()["sequences"])
        e.redo()
        c.expect(gone and e.sequence_format(seq)["size"] == (1080, 1920), f"made with its format in one undo step ({undo!r})")
        for bad, what in (({"size": (1081, 1920)}, "an odd size"), ({"size": (0, 1920)}, "an empty size"),
                          ({"fit": "stretch"}, "an unknown fit"), ({"aspect": (0, 1)}, "a zero pixel aspect")):
            try:
                e.set_sequence_format(seq, **bad)
                c.expect(False, f"{what} is refused")
            except EngineError as err:
                c.expect(True, f"{what} is refused ({err})")
        e.set_sequence_format(seq, aspect=(4, 3))
        e.set_sequence_format(seq, aspect=(1, 1))
        c.expect(e.sequence_format(seq)["aspect"] == (1, 1), "a pixel aspect is kept, and square again is no aspect at all")

        presets = {p["name"]: p for p in e.sequence_presets()}
        ok = all(e.add_sequence(f"p {n}", tuple(p["rate"]), size=tuple(p["size"])) for n, p in presets.items())
        c.expect(ok and presets["Vertical 9:16"]["size"] == [1080, 1920] and all(tuple(p["rate"]) in map(tuple, p["rates"]) for p in presets.values()),
                 f"the {len(presets)} presets ({', '.join(presets)}) each make a sequence")

        v1 = e.add_track(seq, "video", "V1")
        e.edit_source("overwrite", seq, clip, ["V1"], IN, 96 * F, 0)
        it = e.timeline(seq)["tracks"][0]["items"][0]
        item = it["id"]
        c.expect(it["source_in"] == IN, f"the cut starts on the clip's own frame 50, not the sequence's frame it falls in ({it['source_in'] / CF:.2f})")

        print("== shown at the sequence's size")
        e.play_sequence(seq, size=(1920, 1080))
        st, l = layer()
        c.expect((st.width, st.height) == (1080, 1920), f"the monitor shows the sequence at 1080x1920, not the 1920x1080 it asked for ({st.width}x{st.height})")
        problems = [p for p in e.timeline(seq).get("problems", [])]
        c.expect(not problems, f"25 fps media in a 23.976 sequence is no problem ({problems})")

        print("== another rate plays at its own speed")
        wrong = []
        for n in (0, 1, 2, 5, 11, 23, 24, 25, 48, 71, 95):
            want = (IN + n * F) // CF
            e.seek_frame(n)
            _, l = layer(want)
            if l is None or l.shown_frame != want:
                wrong.append((n, want, l and l.shown_frame))
        c.expect(not wrong, f"each sequence frame shows the clip frame of its moment, 25 to 23.976 ({wrong or 'all 11 right'})")
        e.seek_frame(95)
        _, l = layer((IN + 95 * F) // CF)
        c.expect(l.shown_frame == 149, f"95 frames in (3.96 s), the clip is 99 of its frames on, 50 + 99 ({l.shown_frame})")

        print("== fit: the sequence's, the track's, the item's")
        e.seek_frame(10)
        layer((IN + 10 * F) // CF)
        cases = [("sequence", seq, "fit"), ("sequence", seq, "fill"), ("track", v1, "1:1"), ("item", item, "fit")]
        for what, target, fit in cases:
            t = time.perf_counter()
            if what == "sequence":
                e.set_sequence_format(seq, fit=fit)
            else:
                e.set_property(target, "editbrain.fit", fit)
            ms = (time.perf_counter() - t) * 1e3
            want = fit_rect(fit, (1280, 720), (1080, 1920))
            t0 = time.time()
            while time.time() - t0 < 2:
                _, l = layer()
                if near(rect(l), want):
                    break
                time.sleep(0.02)
            c.expect(near(rect(l), want), f"{fit} set on the {what} lands at {tuple(round(v, 2) for v in want)} ({rect(l)}, set in {ms:.1f} ms)")
            if what == "sequence":
                c.expect(ms < 20, f"setting a sequence's format takes {ms:.1f} ms (under 20)")

        print("== a new size while playing")
        e.play()
        time.sleep(0.3)
        e.set_sequence_format(seq, size=(1920, 1080))
        t0 = time.time()
        while time.time() - t0 < 3 and (e.status().width, e.status().height) != (1920, 1080):
            time.sleep(0.02)
        st = e.status()
        c.expect((st.width, st.height) == (1920, 1080), f"a size change shows at once ({st.width}x{st.height})")
        e.pause()

        print("== the rate, only while empty")
        try:
            e.set_sequence_format(seq, rate=(25, 1))
            c.expect(False, "the rate cannot change with a clip on the sequence")
        except EngineError as err:
            c.expect("empty" in str(err), f"the rate cannot change with a clip on the sequence ({err})")
        e.lift([v1], 0, 96 * F)
        empty = all(not t["items"] for t in e.timeline(seq)["tracks"])
        if empty:
            e.set_sequence_format(seq, rate=(25, 1))
            st = e.status()
            t0 = time.time()
            while time.time() - t0 < 3 and (st.rate_num, st.rate_den) != (25, 1):
                time.sleep(0.02)
                st = e.status()
            c.expect(e.sequence_format(seq)["rate"] == (25, 1) and (st.rate_num, st.rate_den) == (25, 1),
                     f"emptied, it can: and its monitor plays at 25 ({st.rate_num}/{st.rate_den})")
            e.undo()
            c.expect(e.sequence_format(seq)["rate"] == RATE, "and the change undoes")
        else:
            c.expect(False, "the sequence could be emptied to change its rate")
    finally:
        try:
            e.pause()
        except EngineError:
            pass
        e.close_project()
    print(f"M7c format check: {'PASS' if not c.fails else 'FAIL'}")
    sys.exit(1 if c.fails else 0)


if __name__ == "__main__":
    main()
