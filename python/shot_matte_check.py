"""A shot's matte goes out with it, and a finished shot is not matted again (docs/shots.md).

    .venv/bin/python python/shot_matte_check.py --dir /tmp/shot_matte

A gray clip cut into a sequence from its frame 40 for 24 frames, with a rectangle matte
on its left half (keyed to move), a blur and a correction.
- Sent out: beside the plate, matte/<name>_matte.1001.png and on, a frame for each of the
  plate's (handles too), the plate's size, 16-bit gray: white inside the rectangle, black
  outside, the rectangle where its keyframes have it at that frame. shot.json and the
  shot's row name it; the Nuke script has a Read of it and the Fusion composition a
  Loader, joined to nothing.
- An item with no matte sends none.
- A result taken: the item plays it with its matte and its blur set aside (the picture is
  the result's all over, where the matte would have cut it), its correction and its
  Transform kept.
- Back to the original, the matte and the blur are on it again; to the version, off.
- What is set while a version plays is the versions': gone with the original, back with
  a version. Undo takes each switch back whole.
- Sent again while a version plays, the matte sent is still the original's.
"""

import argparse
import glob
import json
import os
import shutil
import subprocess
import sys
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
from check_media import fresh_library  # noqa: E402
from editbrain.client import Engine, test_media  # noqa: E402
from m7c_output_picture_check import luma  # noqa: E402
from m8_colour_check import Check  # noqa: E402

LIBRARIES = test_media("shot_matte")
FLICKS = 705_600_000
F = FLICKS // 24
CANVAS = (640, 360)
FRAMES, IN, LEN, HANDLES = 96, 40, 24, 8


def png(path):
    """A matte frame as 0 to 1, its size as (w, h) and its pixel format."""
    info = json.loads(subprocess.run(["ffprobe", "-v", "error", "-show_streams", "-of", "json", path], capture_output=True, check=True).stdout)["streams"][0]
    w, h = info["width"], info["height"]
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", path, "-f", "rawvideo", "-pix_fmt", "gray16le", "-"], capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.uint16).reshape(h, w) / 65535.0, (w, h), info["pix_fmt"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--socket")
    a = ap.parse_args()
    c = Check()
    e = Engine(a.socket)
    os.makedirs(a.dir, exist_ok=True)
    src = os.path.join(a.dir, "grays.mov")
    if not os.path.isfile(src):
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"color=c=gray:s={CANVAS[0]}x{CANVAS[1]}:r=24:d={FRAMES / 24}", "-vf", "format=yuv422p,geq=lum='40+2*N':cb=128:cr=128",
                        "-frames:v", str(FRAMES), "-c:v", "dnxhd", "-profile:v", "dnxhr_sq", "-pix_fmt", "yuv422p", "-color_primaries", "bt709", "-color_trc", "bt709", "-colorspace", "bt709",
                        "-color_range", "tv", "-timecode", "10:00:00:00", src], check=True)
    out = os.path.join(a.dir, "out")
    shutil.rmtree(out, ignore_errors=True)
    os.makedirs(out)
    library = fresh_library(LIBRARIES)
    jobs = e.ingest(library, [src])
    t0 = time.time()
    while time.time() - t0 < 300:
        j = next((j for j in e.status().ingest if j.library == jobs[0]["library"] and j.job == jobs[0]["job"]), None)
        if j and j.state in ("done", "rejected", "failed"):
            break
        time.sleep(0.2)
    c.expect(j.state == "done", f"the clip ingested ({j.state}: {j.note})")
    e.close_project()
    path = os.path.join(a.dir, "shot_matte.ebp")
    for ext in ("", "-wal", "-shm"):
        if os.path.exists(path + ext):
            os.remove(path + ext)
    shutil.rmtree(os.path.splitext(path)[0] + " Bins", ignore_errors=True)
    e.open_project(path)
    clip = e.add_clip("grays", j.key)
    work = e.add_object("editbrain.bin", {"editbrain.name": "Work", "editbrain.contents": [clip]})
    seq = e.add_sequence("shots", (24, 1), size=CANVAS)
    e.add_track(seq, "video", "V1")
    plain = e.edit_source("overwrite", seq, clip, ["V1"], 0, 12 * F, 0)["placed"][0]["item"]
    item = e.edit_source("overwrite", seq, clip, ["V1"], IN * F, LEN * F, 12 * F)["placed"][0]["item"]
    e.set_monitor("record")
    e.play_sequence(seq, size=CANVAS)

    def shown(frame):
        """The monitor's picture at a frame of the sequence: luma codes, (h, w)."""
        e.seek_frame(frame + 1 if frame else 1)
        e.seek_frame(frame)
        t0 = time.time()
        while time.time() - t0 < 5 and e.status().pacer.shown_frame != frame:
            time.sleep(0.01)
        time.sleep(0.05)
        px = np.frombuffer(e.read_pixels(0, 0, *CANVAS, originals=True), np.float32).reshape(CANVAS[1], CANVAS[0], 4)
        return 16 + 219 * luma(px[..., :3])

    def row(of=None):
        return next(s for s in e.shots(seq)["shots"] if s["item"] == (of or item))

    def until(state, secs=120, of=None):
        t0 = time.time()
        while time.time() - t0 < secs:
            r = row(of)
            if r["state"] == state or r["state"] == "failed":
                return r
            time.sleep(0.1)
        return row(of)

    def look():
        """What the item has on it now: (matte sources, effects, whether it is corrected)."""
        return (len(e.matte(item)["sources"]), [f["effect"] for f in e.compositing(item)["compositing"].get("effects", [])], bool(e.correction(item)["set"]))

    try:
        print("== a matte, a blur and a correction on the clip")
        sid = e.add_matte_source(item, kind="rectangle", centre=[0.25, 0.5], size=[0.5, 1.0], feather_inner=0, feather_outer=0)
        e.set_compositing(item, {"effects": [{"effect": "blur", "on": True, "radius": 4}], "position": [0, 0]})
        e.set_correction(item, {"gain": [1.1, 1.1, 1.1]})
        # The rectangle moves right over the cut: its center from a quarter to three quarters.
        e.set_property(item, "editbrain.keys", {f"matte.{sid}.centre": [{"at": IN * F, "v": [0.25, 0.5]}, {"at": (IN + LEN - 1) * F, "v": [0.75, 0.5]}]})
        c.expect(look() == (1, ["blur"], True), f"the item has its matte, its blur and its correction ({look()})")
        pic = shown(12)
        c.expect(pic[180, 40] > 60 and pic[180, 600] < 20, f"the cut shows it matted: its left kept, its right gone (left {pic[180, 40]:.0f}, right {pic[180, 600]:.0f})")

        print("== sent out with its matte")
        r = e.send_shot(item, target="nuke", folder=out, name="sh010")
        r = until("out")
        folder = os.path.join(out, "sh010")
        side = json.load(open(os.path.join(folder, "shot.json")))
        frames = sorted(glob.glob(os.path.join(folder, "matte", "sh010_matte.*.png")))
        want = os.path.join(folder, "matte", "sh010_matte.%04d.png")
        c.expect(r["state"] == "out" and r["matte"] == want and side["matte"] == want, f"the shot's row and shot.json name the matte ({r['state']} {r['problem']}, {r['matte']})")
        c.expect(len(frames) == LEN + 2 * HANDLES and frames[0].endswith(".1001.png") and frames[-1].endswith(f".{1000 + LEN + 2 * HANDLES}.png"),
                 f"a frame for each of the plate's, handles too, numbered as it is ({len(frames)}: {os.path.basename(frames[0])} to {os.path.basename(frames[-1])})")
        first, size, fmt = png(frames[HANDLES])  # the cut's first frame: the rectangle on the left half
        last, _, _ = png(frames[HANDLES + LEN - 1])  # its last: across to the right half
        c.expect(size == CANVAS and fmt == "gray16be", f"the plate's size, 16-bit gray ({size}, {fmt})")
        c.expect(first[180, 40] > 0.999 and first[180, 600] < 0.001 and abs(first.mean() - 0.5) < 0.01,
                 f"white inside the rectangle, black outside (left {first[180, 40]:.3f}, right {first[180, 600]:.3f}, {first.mean():.3f} of it white)")
        c.expect(last[180, 40] < 0.001 and last[180, 600] > 0.999, f"where its keyframes have it at that frame: at the cut's end, on the right (left {last[180, 40]:.3f}, right {last[180, 600]:.3f})")
        head, _, _ = png(frames[0])
        c.expect(head[180, 40] > 0.999 and head[180, 600] < 0.001, "in the head handle, as before its first key")
        # The script names its files with forward slashes, as Nuke takes them on every system.
        nk = open(side["script"]).read()
        c.expect("name Matte" in nk and want.replace("\\", "/") in nk and nk.count("Read {") == 2 and nk.index("name Matte") > nk.index("name Result"), "the Nuke script has a Read of it, after the plate and the result, joined to nothing")
        r = e.send_shot(item, target="fusion", folder=out, name="sh010")
        until("out")
        comp = open(os.path.join(folder, "sh010.comp")).read()
        c.expect("Matte = Loader" in comp and "sh010_matte.1001.png" in comp and comp.index("Matte = Loader") < comp.index("Result = Saver") and 'SourceOp = "Plate"' in comp,
                 "the Fusion composition has a Loader of it; the Saver still takes the plate")
        e.send_shot(item, target="nuke", folder=out, name="sh010", plate="movie")
        until("out")

        print("== an item with no matte sends none")
        r = e.send_shot(plain, target="nuke", folder=out, name="sh020")
        r = until("out", of=plain)
        side2 = json.load(open(os.path.join(out, "sh020", "shot.json")))
        c.expect(r["matte"] is None and side2["matte"] is None and not os.path.isdir(os.path.join(out, "sh020", "matte")) and "Matte" not in open(side2["script"]).read(),
                 "no matte folder, none named, none in the script")

        print("== a finished shot is not matted again")
        side = json.load(open(os.path.join(folder, "shot.json")))
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", side["plate"], "-vf", "lutyuv=y=275-val", "-c:v", "dnxhd", "-profile:v", "dnxhr_sq", "-pix_fmt", "yuv422p",
                        "-color_primaries", "bt709", "-color_trc", "bt709", "-colorspace", "bt709", "-color_range", "tv", side["result"]], check=True)
        until("back")
        e.take_shot(item, bin=work)
        r = until("in")
        c.expect(r["state"] == "in" and r["playing"] == 1, f"the result is taken ({r['state']} {r['problem']})")
        c.expect(look() == (0, [], True), f"the item plays it with its matte and its blur set aside, its correction kept ({look()})")
        pic = shown(12)
        c.expect(pic[180, 600] > 60 and abs(pic[180, 40] - pic[180, 600]) < 2, f"the picture is the result's all over, where the matte would have cut it (left {pic[180, 40]:.0f}, right {pic[180, 600]:.0f})")

        print("== the original has them again")
        e.set_shot_version(item, 0)
        c.expect(look() == (1, ["blur"], True), f"back to the original: the matte and the blur are on it ({look()})")
        pic, end = shown(12), shown(12 + LEN - 1)
        c.expect(pic[180, 40] > 60 and pic[180, 600] < 20, f"the cut shows the original matted (left {pic[180, 40]:.0f}, right {pic[180, 600]:.0f})")
        c.expect(end[180, 40] < 20 and end[180, 600] > 60, f"and the matte's keyframes are back: at the cut's end it is on the right (left {end[180, 40]:.0f}, right {end[180, 600]:.0f})")
        e.set_shot_version(item, 1)
        c.expect(look() == (0, [], True), f"to the version: off again ({look()})")
        e.undo()
        c.expect(look() == (1, ["blur"], True) and row()["playing"] == 0, "undone, the original plays with them: a switch is one step")
        e.redo()

        print("== what is set while a version plays is the versions'")
        e.set_compositing(item, {"effects": [{"effect": "vignette", "on": True}]})
        c.expect(look() == (0, ["vignette"], True), f"a vignette put on the finished shot ({look()})")
        e.set_shot_version(item, 0)
        c.expect(look() == (1, ["blur"], True), f"the original has its own, not the vignette ({look()})")
        e.set_shot_version(item, 1)
        c.expect(look() == (0, ["vignette"], True), f"the version has the vignette again ({look()})")

        print("== sent again while a version plays")
        shutil.rmtree(os.path.join(folder, "matte"))
        e.send_shot(item, target="nuke", folder=out, name="sh010")
        r = until("in")
        frames = sorted(glob.glob(os.path.join(folder, "matte", "sh010_matte.*.png")))
        again = png(frames[HANDLES])[0] if frames else np.zeros((2, 2))
        c.expect(len(frames) == LEN + 2 * HANDLES and again[180, 40] > 0.999 and again[180, 600] < 0.001, f"the matte sent is the original's ({len(frames)} frames)")
        c.expect(look() == (0, ["vignette"], True), "and the item is as it was")
    finally:
        e.close_project()
    print(f"Shot matte check: {'PASS' if not c.fails else 'FAIL'} ({len(c.fails)} failed)")
    return 1 if c.fails else 0


if __name__ == "__main__":
    sys.exit(main())
