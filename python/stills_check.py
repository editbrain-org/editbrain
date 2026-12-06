"""Stills: a picture file comes in as a clip of any length, its one frame on disk.

    .venv/bin/python python/stills_check.py --dir /tmp/stills

Sources made here with FFmpeg: a JPEG, a PNG of odd size (1001x667), a large photo (6000x4000
JPEG), a PNG with a soft-edged disc of alpha, a 16-bit PNG and a palette PNG.
- Ingest: each comes in as one frame of DNxHR, its note saying it is a still; the odd
  one cropped to even (and saying so); the PNG with alpha gets its alpha element; the
  16-bit one taken to 10-bit, not refused.
- Clips: GetClips says 5 seconds (the default), and a clip made after Still length is
  set to 2.5 s is 2.5 s; the source monitor plays that long.
- Any length: cut into a 25 fps sequence for 12 s (longer than the clip) from 100 s into
  it, and from before its start: no "past the end of its media". A trim lengthens it 20
  s more. Every frame shows the same picture, and the picture is the photo's.
- Handles: a dissolve between two stills is the length asked, not shortened.
- A thumbnail from any point of it; no proxies or transcript are made of it.
- Played over white, the PNG's alpha lands; the sequence renders, still frames and all.
"""

import argparse
import os
import subprocess
import sys
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
from check_media import fresh_library, probe_streams  # noqa: E402
import check_media as CM  # noqa: E402
from editbrain.client import Engine, test_media  # noqa: E402
from m8_colour_check import Check  # noqa: E402

LIBRARIES = test_media("stills")
FLICKS = 705_600_000
F25 = FLICKS // 25
F2398 = FLICKS * 1001 // 24000
W, H = 640, 360
NAMES = ("photo", "odd", "big", "logo", "deep", "pal")


def ffmpeg(*args):
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", *args], check=True)


def make_sources(d):
    out = {k: os.path.join(d, f) for k, f in (("photo", "photo.jpg"), ("odd", "odd.png"), ("big", "big.jpg"), ("logo", "logo.png"), ("deep", "deep.png"), ("pal", "pal.png"))}
    ffmpeg("-f", "lavfi", "-i", "testsrc2=s=1001x667:d=1", "-frames:v", "1", "-q:v", "2", out["photo"])
    ffmpeg("-f", "lavfi", "-i", "testsrc2=s=1002x668:d=1", "-vf", "format=rgb24,scale=1001:667", "-frames:v", "1", out["odd"])
    ffmpeg("-f", "lavfi", "-i", "testsrc2=s=6000x4000:d=1", "-frames:v", "1", "-q:v", "3", out["big"])
    disc = "clip(255*(1-(hypot(X-320,Y-180)-120)/8),0,255)"
    ffmpeg("-f", "lavfi", "-i", f"testsrc2=s={W}x{H}:d=1,format=rgba,geq=r='r(X,Y)':g='g(X,Y)':b='b(X,Y)':a='{disc}'", "-frames:v", "1", out["logo"])
    ffmpeg("-f", "lavfi", "-i", f"testsrc2=s={W}x{H}:d=1,format=rgb48be", "-frames:v", "1", out["deep"])
    ffmpeg("-f", "lavfi", "-i", f"testsrc2=s={W}x{H}:d=1", "-frames:v", "1", "-pix_fmt", "pal8", out["pal"])
    return out


def frames_in(path):
    w, h, n = probe_streams(path, ["width", "height", "nb_read_frames"], select="v:0", count=True)[0].split(",")
    return int(w), int(h), int(n)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--socket")
    a = ap.parse_args()
    c = Check()
    e = Engine(a.socket)
    os.makedirs(a.dir, exist_ok=True)
    src = make_sources(a.dir)
    library = fresh_library(LIBRARIES)
    was_length = e.preferences("editing.still_seconds").get("editing.still_seconds")
    try:
        jobs = e.ingest(library, [src[k] for k in NAMES])
        done = {}
        t0 = time.time()
        while time.time() - t0 < 180 and len(done) < len(jobs):
            for name, jb in zip(NAMES, jobs):
                j = next((j for j in e.status().ingest if j.library == jb["library"] and j.job == jb["job"]), None)
                if j and j.state in ("done", "rejected", "failed"):
                    done[name] = j
            time.sleep(0.2)
        print("== ingest")
        for name, j in done.items():
            print(f"  {name}: {j.state} ({j.note})")
        c.expect(all(done.get(k) and done[k].state == "done" and "a still" in done[k].note for k in NAMES), "each picture came in, its note saying it is a still")
        c.expect("1001x667 cropped to 1000x666" in done["odd"].note, "the odd-sized one cropped to even, the note says")
        c.expect("alpha element kept" in done["logo"].note, "the PNG with alpha: its alpha element kept")
        media = os.path.join(library, "media")
        files = {f: frames_in(os.path.join(media, f)) for f in os.listdir(media) if f.endswith(".mov") and not f.endswith(".alpha.mov")}
        c.expect(len(files) == 6 and all(n == 1 for _, _, n in files.values()), f"each one frame on disk ({sorted(n for _, _, n in files.values())})")
        c.expect((6000, 4000, 1) in files.values() and (1000, 666, 1) in files.values() and (1000, 667, 1) not in files.values(), "the large photo at its own size, the odd one cropped")

        path = os.path.join(a.dir, "stills.ebp")
        for ext in ("", "-wal", "-shm"):
            if os.path.exists(path + ext):
                os.remove(path + ext)
        e.open_project(path)
        e.set_preference("editing.still_seconds", remove=True)
        clips = {k: e.add_clip(k, done[k].key) for k in NAMES}
        info = {r["id"]: r for r in e.clips(list(clips.values()))}
        five = round(5 * 24000 / 1001) * F2398
        c.expect(all(info[clips[k]]["length"] == five for k in NAMES), f"GetClips: 5 s each ({sorted({info[clips[k]]['length'] / FLICKS for k in NAMES})} s)")
        c.expect(info[clips["logo"]]["alpha"] and not info[clips["photo"]]["alpha"], "GetClips: the PNG has alpha, the photo not")
        e.set_preference("editing.still_seconds", 2.5)
        short = e.add_clip("short", done["photo"].key)
        got = e.clips([short])[0]["length"]
        c.expect(got == 60 * F2398, f"with Still length 2.5 s, a new still is 2.5 s ({got / FLICKS:.3f} s)")
        e.play_clip(short, size=(W, H))
        t0 = time.time()
        while time.time() - t0 < 5 and e.status().end_frame != 60:
            time.sleep(0.02)
        c.expect(e.status().end_frame == 60, f"the source monitor plays it 60 frames ({e.status().end_frame})")

        print("== any length")
        seq = e.add_sequence("stills", (25, 1), size=(W, H))
        v1 = e.add_track(seq, "video", "V1")
        e.edit_source("overwrite", seq, clips["photo"], ["V1"], 100 * FLICKS, 12 * FLICKS, 0, patch={"V1": v1})
        e.edit_source("overwrite", seq, clips["deep"], ["V1"], -3 * FLICKS, 4 * FLICKS, 12 * FLICKS, patch={"V1": v1})
        c.expect(True, "cut in for 12 s from 100 s into a 5 s still, and from before a still's start: allowed")
        r = e.trim([(v1, 16 * FLICKS, "out")], 20 * FLICKS)
        c.expect(not r.get("stopped"), f"the last still lengthened 20 s by a trim ({r})")
        e.play_sequence(seq, size=(W, H))

        def canvas(frame):
            for f in (frame + 1, frame):
                e.seek_frame(f)
                t0 = time.time()
                while time.time() - t0 < 5 and e.status().pacer.shown_frame != f:
                    time.sleep(0.005)
            time.sleep(0.05)
            return np.frombuffer(e.read_pixels(0, 0, W, H, originals=True), np.float32).reshape(H, W, 4)[..., :3].astype(np.float64)

        first, mid, late = canvas(0), canvas(150), canvas(299)
        c.expect(float(np.abs(first - mid).max()) < 1e-6 and float(np.abs(first - late).max()) < 1e-6 and first.mean() > 0.1,
                 f"frames 0, 150 and 299 of the photo are the same picture (mean {first.mean():.3f})")
        want = subprocess.run(["ffmpeg", "-loglevel", "error", "-i", src["photo"], "-vf", f"scale=-2:{H}:flags=area,pad={W}:{H}:(ow-iw)/2:0,format=gbrpf32le", "-f", "rawvideo", "-"],
                              capture_output=True, check=True).stdout
        planes = np.frombuffer(want, np.float32).reshape(3, H, W)
        ref = np.stack([planes[2], planes[0], planes[1]], axis=2)  # gbr to rgb
        err = float(np.abs(first - ref)[20:-20, 20:-20].mean())
        c.expect(err < 0.03, f"and it is the photo (mean difference {err:.4f})")
        deep_late = canvas(16 * 25 + 400)
        c.expect(deep_late.mean() > 0.1, f"the trimmed still shows 16 s further on (mean {deep_late.mean():.3f})")

        print("== handles")
        rows = e.set_transition([v1], 12 * FLICKS, frames=50)
        row = next((r for r in rows if r.get("frames")), {})
        c.expect(row.get("frames") == 50 and not row.get("shortened"), f"a 2 s dissolve between two stills, not shortened ({row})")

        print("== thumbnails, proxies, transcripts")
        t0 = time.time()
        while time.time() - t0 < 10:
            th = e.thumbnails([clips["photo"]], at=[4 * FLICKS])[0]
            if not th["pending"]:
                break
            time.sleep(0.1)
        c.expect(not th["error"] and th["width"] > 0, f"a thumbnail 4 s into it ({th['width']}x{th['height']}, {th['error']!r})")
        st = e.status()
        c.expect(not any(getattr(t, "key", "") in [done[k].key for k in NAMES] for t in getattr(st, "transcribe", [])), "no transcript asked of a still")
        try:
            e.make_proxies([done["photo"].key], ["half"])
        except Exception:
            pass
        time.sleep(1)
        prox = os.path.join(library, "proxies")
        made = [f for r, _, fs in os.walk(prox) for f in fs] if os.path.isdir(prox) else []
        c.expect(not made, f"no proxies made of a still ({made})")

        print("== alpha and render")
        white = e.add_title("White", {"fill": {"stops": [{"colour": "#ffffff"}]}}, rate=(25, 1))
        seq2 = e.add_sequence("logo", (25, 1), size=(W, H))
        t1 = e.add_track(seq2, "video", "V1")
        t2 = e.add_track(seq2, "video", "V2")
        e.edit_source("overwrite", seq2, white, ["V1"], 0, 2 * FLICKS, 0, patch={"V1": t1})
        e.edit_source("overwrite", seq2, clips["logo"], ["V1"], 0, 2 * FLICKS, 0, patch={"V1": t2})
        e.play_sequence(seq2, size=(W, H))
        px = canvas(10)
        corner, centre = px[5:40, 5:40].mean(), px[170:190, 310:330].std()
        c.expect(corner > 0.99 and centre > 0.01, f"over white: transparent at the corner ({corner:.3f}), the picture in the disc")
        out = os.path.join(a.dir, "renders")
        os.makedirs(out, exist_ok=True)
        st = e.status()
        was = CM.output_was(st)
        e.set_output(folder=out, takeover=True)
        try:
            job = e.render(seq, "ProRes 422 HQ")
            t0 = time.time()
            while time.time() - t0 < 180:
                r = next((r for r in e.status().renders if r.id == job), None)
                if r and r.state in ("done", "failed", "cancelled"):
                    break
                time.sleep(0.1)
            c.expect(r.state == "done", f"the sequence of stills renders ({r.state}: {r.note})")
            if r.state == "done":
                _, _, n = frames_in(r.path)
                c.expect(n == 36 * 25, f"all of it: {n} frames (36 s at 25)")
        finally:
            e.set_output(folder=was[0], takeover=was[1])
        e.close_project()
    finally:
        if was_length is None:
            e.set_preference("editing.still_seconds", remove=True)
        else:
            e.set_preference("editing.still_seconds", was_length)
    print("Stills check:", "PASS" if not c.fails else f"FAIL ({len(c.fails)})")
    sys.exit(1 if c.fails else 0)


if __name__ == "__main__":
    main()
