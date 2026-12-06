"""Turned pictures (phone footage held upright) come out upright.

    .venv/bin/python python/rotation_check.py --dir /tmp/rotation

Sources made here with FFmpeg, 640x360 with a display matrix turning them 90°, into a
fresh library.
- An H.264 phone clip (transcoded): the catalog has it 360x640 and the file in the
  library carries no turn.
- A DNxHR file already in the house format but turned (once copied or used in place,
  its turn unapplied): transcoded too, 360x640, no turn.
- In a project, the phone clip's thumbnail is upright; cut into a 16x9 sequence set to
  fit, it plays upright, full height, centered, with bars either side. Played as a clip
  (the source monitor), it gets an upright 1080x1920 canvas it fills, not 16x9.
"""

import argparse
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
from check_media import fresh_library  # noqa: E402
from editbrain.client import FLICKS_PER_SECOND, Engine, test_media  # noqa: E402
from m7_shell_check import Check  # noqa: E402

LIBRARY = fresh_library(test_media("rotation"))


def ffmpeg(*args):
    subprocess.run(["ffmpeg", "-v", "error", "-y", *args], check=True)


def turn(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v", "-show_streams", "-print_format", "json", path],
                         capture_output=True, text=True, check=True).stdout
    s = json.loads(out)["streams"][0]
    return next((d["rotation"] for d in s.get("side_data_list", []) if "rotation" in d), 0)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--socket")
    a = ap.parse_args()
    os.makedirs(a.dir, exist_ok=True)
    c = Check()
    e = Engine(a.socket)

    plain = os.path.join(a.dir, "plain.mp4")
    ffmpeg("-f", "lavfi", "-i", "testsrc=size=640x360:rate=30:duration=2", "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", plain)
    phone = os.path.join(a.dir, "phone.mp4")
    ffmpeg("-display_rotation:v:0", "-90", "-i", plain, "-c", "copy", phone)
    dnx = os.path.join(a.dir, "plain.mov")
    ffmpeg("-i", plain, "-c:v", "dnxhd", "-profile:v", "dnxhr_hq", "-pix_fmt", "yuv422p", dnx)
    house = os.path.join(a.dir, "house.mov")
    ffmpeg("-display_rotation:v:0", "90", "-i", dnx, "-c", "copy", house)
    c.expect(turn(phone) != 0 and turn(house) != 0, f"the sources are turned ({turn(phone)}, {turn(house)})")

    jobs = e.ingest(LIBRARY, [phone, house])
    ids = [j["job"] for j in jobs]
    t0 = time.time()
    done = {}
    while time.time() - t0 < 120 and len(done) < len(ids):
        for j in e.status().ingest:
            if j.job in ids and j.state not in ("queued", "running") and os.path.realpath(j.library) == os.path.realpath(LIBRARY):
                done[j.job] = j
        time.sleep(0.1)
    db = sqlite3.connect(os.path.join(LIBRARY, "catalog.db"))
    for name, n in zip(("the phone clip", "the turned DNxHR"), ids):
        j = done.get(n)
        c.expect(j is not None and j.state == "done", f"{name} ingested ({j.state if j else None}: {j.note if j else ''})")
        if j is None or j.state != "done":
            continue
        row = db.execute("SELECT path, width, height, in_place FROM media WHERE id = ?", (j.media,)).fetchone()
        path = row[0] if os.path.isabs(row[0]) else os.path.join(LIBRARY, row[0])
        c.expect((row[1], row[2]) == (360, 640) and not row[3], f"{name}: upright in the catalog, a copy made ({row[1]}x{row[2]}, in place {row[3]})")
        c.expect(turn(path) == 0, f"{name}: the library's file carries no turn ({turn(path)})")
    db.close()

    # After ingest: the phone clip stays upright in a project, a sequence and its bin.
    j = done.get(ids[0])
    if j is not None and j.state == "done":
        print("== in a project")
        path = os.path.join(a.dir, "rotation.ebp")
        e.close_project()
        for ext in ("", "-wal", "-shm"):
            if os.path.exists(path + ext):
                os.remove(path + ext)
        shutil.rmtree(os.path.splitext(path)[0] + " Bins", ignore_errors=True)
        e.open_project(path)
        try:
            clip = e.add_clip("phone", j.key)
            t0, th = time.time(), None
            while time.time() - t0 < 20:
                th = e.thumbnails([clip], width=90)[0]
                if not th["pending"]:
                    break
                time.sleep(0.1)
            c.expect(th and not th["error"] and th["height"] > th["width"], f"its thumbnail upright ({th and th['width']}x{th and th['height']}, {th and th['error']})")
            # Cut into a 16x9 sequence that fits: upright in the middle, bars either side.
            size = (320, 180)
            frame = round(FLICKS_PER_SECOND / 30)
            seq = e.add_sequence("wide", (30, 1), size=size, fit="fit")
            e.add_track(seq, "video", "V1")
            e.edit_source("overwrite", seq, clip, ["V1"], 0, 30 * frame, 0)
            e.play_sequence(seq, size=size)
            e.pause()
            e.seek_frame(1)
            e.seek_frame(0)
            t0 = time.time()
            while time.time() - t0 < 5 and e.status().pacer.shown_frame != 0:
                time.sleep(0.01)
            time.sleep(0.1)
            import numpy as np
            px = np.frombuffer(e.read_pixels(0, 0, *size, originals=True), np.float32).reshape(size[1], size[0], 4)
            lit = px[:, :, :3].max(axis=2) > 0.02
            cols = np.where(lit.any(axis=0))[0]
            rows = np.where(lit.any(axis=1))[0]
            w = (cols[-1] - cols[0] + 1) if len(cols) else 0
            h = (rows[-1] - rows[0] + 1) if len(rows) else 0
            c.expect(len(cols) and abs(w - 180 * 360 / 640) <= 3 and h >= 176 and abs((cols[0] + cols[-1]) / 2 - 160) <= 3,
                     f"in a 16x9 sequence set to fit: upright, full height, centered, bars either side (picture {w}x{h} from x {cols[0] if len(cols) else None})")
            # Played as a clip (the source monitor): an upright canvas of its own shape,
            # the picture filling it, not squeezed into 16x9.
            e.play_clip(clip)
            e.pause()
            e.seek_frame(1)
            e.seek_frame(0)
            t0 = time.time()
            while time.time() - t0 < 5 and e.status().pacer.shown_frame != 0:
                time.sleep(0.01)
            time.sleep(0.1)
            try:
                tall = np.frombuffer(e.read_pixels(0, 0, 1080, 1920, originals=True), np.float32).reshape(1920, 1080, 4)
                lit2 = tall[:, :, :3].max(axis=2) > 0.02
                xs, ys = np.where(lit2.any(axis=0))[0], np.where(lit2.any(axis=1))[0]
                span = (int(xs[-1] - xs[0] + 1) if len(xs) else 0, int(ys[-1] - ys[0] + 1) if len(ys) else 0)
                c.expect(span[0] >= 1070 and span[1] >= 1900, f"as a clip (the source monitor): an upright 1080x1920 canvas, the picture reaching every edge ({span[0]}x{span[1]})")
            except Exception as ex:  # noqa: BLE001
                c.expect(False, f"as a clip: an upright 1080x1920 canvas ({ex})")
        finally:
            e.close_project()
    for f in c.failures:
        print(f"FAIL: {f}")
    print(f"Rotation check: {'FAIL' if c.failures else 'PASS'}")
    sys.exit(1 if c.failures else 0)


if __name__ == "__main__":
    main()
