"""A clip's own Transform (SetCompositing on a clip): its picture moved everywhere it is
used, under its items' own Transforms, which work as ever.

    .venv/bin/python python/source_transform_check.py --dir /tmp/source_transform

The color check's Rec. 709 test picture (640x360) as a clip, cut alone onto V1 of a
640x360 sequence and of a 320x180 one. The engine's own canvas is read:
- Untouched: GetCompositing on the clip says a clip, nothing set, its own frame.
- Flipped on the clip, the cut shows the picture mirrored, and the item itself says
  nothing is set; its corners are where the picture plays.
- Moved 100 pixels right on the clip: shifted 100 in the 640 sequence and 50 in the 320
  one (the clip's own pixels, whatever the sequence).
- An item's Transform goes on top: the clip at half size and the item at twice is the
  picture as it was; the clip flipped and the item moved is the mirrored picture moved.
- The crops are both of the picture: the item's off what the clip's leaves.
- Loaded alone (the source monitor's way), the clip shows its Transform, and a change
  made while it is loaded shows at once, in a drag's preview too.
- A subclip follows its clip until it has its own.
- One undo step named Source transform; replace with {} resets; set and reset, the cut
  is the picture to the bit.
- Refused: what only a cut has (opacity, a blend), keyframes, a setting that doesn't exist.
"""

import argparse
import os
import shutil
import sys
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
from check_media import fresh_library  # noqa: E402
from editbrain.client import Engine, EngineError, test_media  # noqa: E402
from m8_colour_check import Check, make  # noqa: E402

LIBRARIES = test_media("source_transform")
FLICKS = 705_600_000
RATE = (24, 1)
F = FLICKS // 24
CANVAS = (640, 360)
SMALL = (320, 180)
AT = 10


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--socket")
    a = ap.parse_args()
    c = Check()
    e = Engine(a.socket)
    os.makedirs(a.dir, exist_ok=True)
    src = os.path.join(a.dir, "A709.mov")
    if not os.path.isfile(src):
        make(src, {"color_primaries": "bt709", "color_trc": "bt709", "colorspace": "bt709"})
    library = fresh_library(LIBRARIES)
    try:
        jobs = e.ingest(library, [src])
        t0 = time.time()
        while time.time() - t0 < 300:
            j = next((j for j in e.status().ingest if j.library == jobs[0]["library"] and j.job == jobs[0]["job"]), None)
            if j and j.state in ("done", "rejected", "failed"):
                break
            time.sleep(0.2)
        c.expect(j.state == "done", f"the picture ingested ({j.state}: {j.note})")
        e.close_project()
        path = os.path.join(a.dir, "source_transform.ebp")
        for ext in ("", "-wal", "-shm"):
            if os.path.exists(path + ext):
                os.remove(path + ext)
        shutil.rmtree(os.path.splitext(path)[0] + " Bins", ignore_errors=True)
        e.open_project(path)
        clip = e.add_clip("A", j.key)
        seq = e.add_sequence("at 640", RATE, size=CANVAS)
        e.add_track(seq, "video", "V1")
        small = e.add_sequence("at 320", RATE, size=SMALL)
        e.add_track(small, "video", "V1")
        e.edit_source("overwrite", seq, clip, ["V1"], 0, 24 * F, 0)
        e.edit_source("overwrite", small, clip, ["V1"], 0, 24 * F, 0)
        item = next(i for t in e.sequence(seq)["tracks"] for i in t["items"])["id"]
        size = CANVAS

        def canvas(frame=AT):
            e.seek_frame(frame + 1)
            e.seek_frame(frame)
            t0 = time.time()
            while time.time() - t0 < 5 and e.status().pacer.shown_frame != frame:
                time.sleep(0.01)
            time.sleep(0.05)
            px = np.frombuffer(e.read_pixels(0, 0, *size, originals=True), np.float32).reshape(size[1], size[0], 4)
            return px[..., :3].copy()

        def worst(got, want, inset=2):
            return float(np.abs(got - want)[inset:-inset, inset:-inset].max())

        def source(s):
            return e.set_compositing(clip, s, replace=True)

        e.play_sequence(seq, size=CANVAS)
        print("== untouched")
        plain = canvas()
        info = e.compositing(clip)
        c.expect(info["kind"] == "clip" and not info["set"] and info["canvas"] == [640, 360] and info["compositing"]["scale"] == [1, 1],
                 f"GetCompositing on the clip: a clip, nothing set, its own frame ({info['kind']}, set {info['set']}, {info['canvas']})")
        c.expect(set(info["compositing"]) == {"position", "scale", "rotation", "anchor", "flip", "crop"}, f"its settings are where its picture goes, no more ({sorted(info['compositing'])})")

        print("== on the clip")
        info = source({"flip": [True, False]})
        c.expect(info["kind"] == "clip" and info["set"] and info["compositing"]["flip"] == [True, False], "SetCompositing answers the clip's, as set")
        mirror = plain[:, ::-1]
        err = worst(canvas(), mirror)
        c.expect(err < 2e-3, f"flipped on the clip: the cut shows it mirrored (worst {err:.5f})")
        own = e.compositing(item)
        c.expect(not own["set"] and own["compositing"]["flip"] == [False, False], "the item itself says nothing is set")
        c.expect(abs(own["corners"][0][0] - 640) < 0.5 and abs(own["corners"][1][0]) < 0.5, f"its corners are where the picture plays: the top left at the right ({own['corners'][0]})")
        source({"position": [100, 0]})
        got = canvas()
        err = worst(got[:, 102:], plain[:, 2:-100])
        c.expect(err < 2e-3 and float(got[:, :98].max()) < 1e-3, f"moved 100 pixels right on the clip: shifted 100, nothing at the left (worst {err:.5f})")

        print("== an item's Transform on top")
        source({"scale": 0.5})
        half = canvas()
        c.expect(float(half[:80].max()) < 1e-3 and float(half[100:260, 170:470].max()) > 0.1, "the clip at half size: the picture in the middle, nothing round it")
        e.set_compositing(item, {"scale": 2}, replace=True)
        err = worst(canvas(), plain)
        c.expect(err < 5e-3, f"the item at twice over it: the picture as it was (worst {err:.5f})")
        source({"flip": [True, False]})
        e.set_compositing(item, {"position": [100, 0]}, replace=True)
        got = canvas()
        err = worst(got[:, 102:], mirror[:, 2:-100])
        c.expect(err < 2e-3 and float(got[:, :98].max()) < 1e-3, f"the clip flipped and the item moved 100 right: the mirrored picture, moved (worst {err:.5f})")
        own = e.compositing(item)
        c.expect(own["compositing"]["position"] == [100, 0] and own["compositing"]["flip"] == [False, False], "the item's own settings are its own")
        e.set_compositing(item, {}, replace=True)
        source({"crop": [0.25, 0, 0, 0]})
        e.set_compositing(item, {"crop": [0.5, 0, 0, 0]}, replace=True)
        got = canvas()
        # A quarter off by the clip, then half of what is left by the item: 400 pixels.
        err = worst(got[:, 402:], plain[:, 402:])
        c.expect(err < 2e-3 and float(got[:, :398].max()) < 1e-3, f"the crops are both of the picture, the item's off what the clip's leaves (worst {err:.5f})")
        e.set_compositing(item, {}, replace=True)

        print("== in the clip's own pixels")
        source({"position": [100, 0]})
        e.play_sequence(small, size=SMALL)
        size = SMALL
        got = canvas()
        size = CANVAS
        c.expect(float(got[:, :48].max()) < 1e-3 and float(got[20:160, 54:].max()) > 0.1, "in the 320 sequence it is 50 pixels right: the same share of the picture")

        print("== loaded alone")
        e.play_clip(clip, size=CANVAS)
        got = canvas()
        err = worst(got[:, 102:], plain[:, 2:-100])
        c.expect(err < 2e-3 and float(got[:, :98].max()) < 1e-3, f"the clip alone shows its Transform (worst {err:.5f})")

        print("== changed while it is loaded")
        source({"flip": [True, False]})
        err = worst(canvas(), mirror)
        c.expect(err < 2e-3, f"set with the clip loaded, it shows at once (worst {err:.5f})")
        e.begin("Inspector position x", preview=True)
        source({"position": [100, 0]})
        got = canvas()
        err = worst(got[:, 102:], plain[:, 2:-100])
        c.expect(err < 2e-3 and float(got[:, :98].max()) < 1e-3, f"in a drag's preview too, before it is committed (worst {err:.5f})")
        e.abort()
        err = worst(canvas(), mirror)
        c.expect(err < 2e-3, f"the preview given up: as it was before it (worst {err:.5f})")
        source({"position": [100, 0]})

        print("== a subclip")
        sub = e.make_subclip(clip)
        sub = sub["clip"] if isinstance(sub, dict) else sub
        e.play_clip(sub, size=CANVAS)
        got = canvas()
        c.expect(float(got[:, :98].max()) < 1e-3 and worst(got[:, 102:], plain[:, 2:-100]) < 2e-3, "it follows its clip")
        e.set_compositing(sub, {"flip": [True, False]})
        e.play_clip(sub, size=CANVAS)
        err = worst(canvas(), mirror)
        c.expect(err < 2e-3, f"until it has its own (worst {err:.5f})")
        e.set_compositing(sub, {}, replace=True)

        print("== undo, and reset")
        e.play_sequence(seq, size=CANVAS)
        source({"rotation": 180})
        err = worst(canvas(), plain[::-1, ::-1])
        c.expect(err < 2e-3, f"turned 180 degrees on the clip (worst {err:.5f})")
        label = e.undo()
        c.expect("Source transform" in str(label), f"one undo step, named Source transform ({label})")
        got = canvas()
        c.expect(worst(got[:, 102:], plain[:, 2:-100]) < 2e-3, "undone: as it was before, moved 100 right")
        info = source({})
        c.expect(not info["set"], "replace with {} resets it")
        c.expect(np.array_equal(canvas(), plain), "set and reset, the cut is the picture to the bit")

        print("== refused")
        for what, s, kw in (("opacity", {"opacity": 0.5}, {}), ("a blend", {"blend": "multiply"}, {}), ("a setting that doesn't exist", {"wobble": 1}, {}),
                            ("keyframes", {"scale": 2}, {"key_at": 0})):
            try:
                e.set_compositing(clip, s, **kw)
                c.expect(False, f"{what} on a clip is refused")
            except EngineError as ex:
                c.expect(True, f"{what} on a clip is refused ({str(ex)[:90]})")
        c.expect(not e.compositing(clip)["set"], "and nothing was set")
    finally:
        try:
            e.close_session()
        except Exception:  # noqa: BLE001
            pass
        e.close_project()
        shutil.rmtree(library, ignore_errors=True)
    print(f"Source transform check: {'PASS' if not c.fails else 'FAIL'} ({len(c.fails)} failed)")
    return 1 if c.fails else 0


if __name__ == "__main__":
    sys.exit(main())
