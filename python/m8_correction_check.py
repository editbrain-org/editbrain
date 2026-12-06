"""Basic correction: an item's (that use only) and a track's (everything on it, after
each item's own), on the GPU after the input conversion and before the blend.

    .venv/bin/python python/m8_correction_check.py --dir /tmp/m8k

The color check's Rec. 709 test picture (colors above, a neutral ramp below),
ingested into a fresh library and cut in twice on V1 of a 640x360 sequence, with a
sound clip on A1. The engine's own canvas is read from each use:
- Uncorrected, both uses are the picture to the bit.
- The first use's correction (every control off its default) is the math of
  media::correct worked out here in numpy, within half-float rounding; the second use
  is untouched. GetCorrection says it is set.
- The track's correction applies to both, after the first use's own.
- A look LUT copied into the library (ImportLut) that inverts applies last; bypass plays
  the picture as it is, to the bit, and keeps the controls; replace with {} resets them.
- Undo and redo; ten changes in a preview are one undo step.
- Curves: a master curve through three points of the straight line changes nothing; one
  from white down to black inverts the picture; a hue curve flat at the bottom takes
  every color out.
- Ranges: the shadows soloed show each pixel's share of the shadows as a gray, worked
  out here from its brightness, and change nothing in the project; the shadows' own
  offset moves the dark pixels and leaves the bright ones.
- Secondaries: one that picks everything applies its controls everywhere; inverted or
  switched off, nowhere; one that picks a hue leaves the neutral ramp alone. Soloed, it
  shows what it picks, switched off or not.
- A ProRes render follows the monitor.
- While playing, 20 changes go in without a missed refresh, each within 30 ms.
- Refused: a sound item, an unknown control, a value out of range, a look not in the
  library.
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
import check_media as CM  # noqa: E402
from editbrain.client import Engine, EngineError, test_media  # noqa: E402
from m7c_output_picture_check import frames_y, luma, probe  # noqa: E402
from m8_colour_check import INVERT, Check, make  # noqa: E402

LIBRARIES = test_media("m8k")
FLICKS = 705_600_000
RATE = (24, 1)
F = FLICKS // 24
CANVAS = (640, 360)
FIRST, SECOND = 10, 34
LUMA = np.array([0.2126, 0.7152, 0.0722], np.float32)
DEFAULT = {"lift": [0, 0, 0], "gamma": [0, 0, 0], "gain": [1, 1, 1], "offset": [0, 0, 0], "contrast": 1, "pivot": 0.435,
           "saturation": 1, "temperature": 0, "tint": 0}


def grade(px, g):
    """media::correct::Grade::apply, before the look."""
    g = {**DEFAULT, **g}
    t, n = g["temperature"], g["tint"]
    wb = np.array([1 + 0.15 * t + 0.05 * n, 1 - 0.1 * n, 1 - 0.15 * t + 0.05 * n], np.float32)
    v = px * wb + np.array(g["offset"], np.float32)
    lift, gain = np.array(g["lift"], np.float32), np.array(g["gain"], np.float32)
    v = gain * (v + lift * (1 - v))
    e = np.exp2(-np.array(g["gamma"], np.float32))
    v = np.where(v > 0, np.power(np.maximum(v, 1e-30), e), v)
    v = (v - g["pivot"]) * g["contrast"] + g["pivot"]
    y = (v * LUMA).sum(axis=-1, keepdims=True)
    return y + (v - y) * g["saturation"]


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
    lut_file = os.path.join(a.dir, "invert.cube")
    with open(lut_file, "w", encoding="utf-8") as f:
        f.write(INVERT)
    out = os.path.join(a.dir, "renders")
    shutil.rmtree(out, ignore_errors=True)
    os.makedirs(out)
    st = e.status()
    was = CM.output_was(st)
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
        path = os.path.join(a.dir, "correction.ebp")
        for ext in ("", "-wal", "-shm"):
            if os.path.exists(path + ext):
                os.remove(path + ext)
        shutil.rmtree(os.path.splitext(path)[0] + " Bins", ignore_errors=True)
        e.open_project(path)
        clip = e.add_clip("A", j.key)
        seq = e.add_sequence("correction", RATE, size=CANVAS)
        v1 = e.add_track(seq, "video", "V1")
        a1 = e.add_track(seq, "audio", "A1")
        first = e.edit_source("overwrite", seq, clip, ["V1"], 0, 24 * F, 0)["placed"][0]["item"]
        second = e.edit_source("overwrite", seq, clip, ["V1"], 0, 24 * F, 24 * F)["placed"][0]["item"]
        sound = e.overwrite(a1, 0, j.key, 0, 24 * F)
        e.play_sequence(seq, size=CANVAS)

        def canvas(frame):
            # Settle: the edit reaches the render thread, then the frame.
            e.seek_frame(frame + 1)
            e.seek_frame(frame)
            t0 = time.time()
            while time.time() - t0 < 5 and e.status().pacer.shown_frame != frame:
                time.sleep(0.01)
            time.sleep(0.05)
            px = np.frombuffer(e.read_pixels(0, 0, *CANVAS, originals=True), np.float32).reshape(CANVAS[1], CANVAS[0], 4)
            return px[..., :3].copy()

        def worst(got, want):
            return float(np.abs(got - want)[1:-1, 1:-1].max())

        print("== uncorrected")
        plain = canvas(FIRST)
        c.expect(np.array_equal(canvas(SECOND), plain), "both uses are the picture to the bit")
        info = e.correction(first)
        c.expect(info["kind"] == "item" and not info["set"] and info["track"] == v1 and not info["track_set"] and info["correction"]["gain"] == [1, 1, 1],
                 f"GetCorrection: an item, nothing set, on V1 ({info['kind']}, set {info['set']})")

        print("== an item's correction")
        g1 = {"lift": [0.04, 0.0, -0.02], "gamma": [0.15, -0.1, 0.05], "gain": [1.1, 0.95, 1.02], "offset": [0.0, 0.01, -0.01],
              "contrast": 1.25, "pivot": 0.45, "saturation": 1.3, "temperature": 0.3, "tint": -0.2}
        t0 = time.perf_counter()
        info = e.set_correction(first, g1)
        took = (time.perf_counter() - t0) * 1000
        got = canvas(FIRST)
        err = worst(got, grade(plain, g1))
        c.expect(err < 4e-3, f"the first use is the math of each control (worst {err:.5f})")
        c.expect(info["set"] and abs(info["correction"]["saturation"] - 1.3) < 1e-6, "GetCorrection says it is set, as set")
        c.expect(np.array_equal(canvas(SECOND), plain), "the second use is untouched")
        e.set_correction(first, {"saturation": 0.5})
        part = canvas(FIRST)
        err = worst(part, grade(plain, {**g1, "saturation": 0.5}))
        c.expect(err < 4e-3, f"setting one control keeps the rest (worst {err:.5f})")

        print("== a track's correction")
        gt = {"gain": [0.9, 0.9, 0.9], "saturation": 0.0}
        info = e.set_correction(v1, gt)
        c.expect(info["kind"] == "track" and info["set"], "GetCorrection on the track says it is set")
        c.expect(e.correction(first)["track_set"], "and an item on it says its track has one")
        err1 = worst(canvas(FIRST), grade(grade(plain, {**g1, "saturation": 0.5}), gt))
        err2 = worst(canvas(SECOND), grade(plain, gt))
        c.expect(err1 < 4e-3 and err2 < 4e-3, f"it applies to both uses, after the first's own (worst {err1:.5f}, {err2:.5f})")
        e.set_correction(v1, {}, replace=True)
        c.expect(np.array_equal(canvas(SECOND), plain) and not e.correction(v1)["set"], "replaced with nothing, the track is as it was")

        print("== a look, bypass and reset")
        name = e.import_lut(lut_file, clip)
        info = e.set_correction(first, {"look": name})
        c.expect(info["luts"] == [name] and info["correction"]["look"] == name, f"a look LUT from the library ({info['correction']['look']})")
        err = worst(canvas(FIRST), 1 - np.clip(grade(plain, {**g1, "saturation": 0.5}), 0, 1))
        c.expect(err < 4e-3, f"it applies last (worst {err:.5f})")
        e.set_correction(first, {"bypass": True})
        c.expect(np.array_equal(canvas(FIRST), plain), "bypassed, the picture is as it is to the bit")
        c.expect(e.correction(first)["correction"]["look"] == name and e.correction(first)["set"], "and the controls are kept")
        e.set_correction(first, {"bypass": False})
        e.set_correction(first, {}, replace=True)
        c.expect(np.array_equal(canvas(FIRST), plain) and not e.correction(first)["set"], "replace with {} resets every control")

        print("== undo, redo, a preview")
        e.undo()
        unbypassed = canvas(FIRST)
        c.expect(worst(unbypassed, 1 - np.clip(grade(plain, {**g1, "saturation": 0.5}), 0, 1)) < 4e-3, "undone, the reset is taken back")
        e.redo()
        c.expect(np.array_equal(canvas(FIRST), plain), "redone, reset again")
        e.begin("correction", preview=True)
        for i in range(10):
            e.set_correction(second, {"gain": [1 + i / 20] * 3})
        e.commit()
        dragged = canvas(SECOND)
        err = worst(dragged, grade(plain, {"gain": [1.45] * 3}))
        c.expect(err < 4e-3, f"ten changes in a preview end as the last (worst {err:.5f})")
        e.undo()
        c.expect(np.array_equal(canvas(SECOND), plain), "and undo as one step")
        e.redo()

        print("== curves")
        e.set_correction(second, {}, replace=True)
        version = e.project()["version"]
        e.set_correction(second, {"curves": {"master": [[0.25, 0.25], [0.5, 0.5], [0.75, 0.75]]}})
        c.expect(e.project()["version"] == version + 1, "setting curves is one undo step")
        err = worst(canvas(SECOND), plain)
        c.expect(err < 4e-3, f"a master curve along the straight line changes nothing (worst {err:.5f})")
        e.set_correction(second, {"curves": {"master": [[0, 1], [1, 0]]}})
        inside = (plain >= 0) & (plain <= 1)
        err = float(np.abs(np.where(inside, canvas(SECOND) - (1 - plain), 0))[1:-1, 1:-1].max())
        c.expect(err < 6e-3, f"one from white down to black inverts it (worst {err:.5f})")
        info = e.set_correction(second, {"curves": {"master": None, "hue_saturation": [[0.5, 0]]}})
        c.expect(info["correction"]["curves"] == {"hue_saturation": [[0.5, 0.0]]}, f"GetCorrection says the curves there are ({info['correction']['curves']})")
        gray = (plain * LUMA).sum(axis=-1, keepdims=True).repeat(3, axis=-1)
        err = worst(canvas(SECOND), gray)
        c.expect(err < 4e-3, f"a hue curve flat at the bottom takes every color out (worst {err:.5f})")
        e.set_correction(second, {}, replace=True)
        c.expect(np.array_equal(canvas(SECOND), plain), "reset, the picture is as it was to the bit")

        print("== ranges")
        ranges = {"shadows": 0.3, "shadows_soft": 0.2, "highlights": 0.7, "highlights_soft": 0.2}
        e.set_correction(second, {"ranges": ranges, "shadows": {"offset": [0.1, 0.0, 0.0]}})
        y = (plain * LUMA).sum(axis=-1)
        share = 1 - np.clip((y - 0.2) / 0.2, 0, 1)
        got = canvas(SECOND)
        want = plain.copy()
        want[..., 0] += 0.1 * share
        err = worst(got, want)
        c.expect(err < 4e-3 and share.max() == 1 and share.min() == 0, f"the shadows' offset moves the dark pixels by their share and leaves the bright ones (worst {err:.5f})")
        version = e.project()["version"]
        info = e.set_correction_solo(second, "shadows")
        c.expect(info["solo"] == {"part": "shadows", "secondary": 0} and e.project()["version"] == version, f"soloed: GetCorrection says so, and the project is not changed ({info['solo']})")
        err = worst(canvas(SECOND), share[..., None].repeat(3, axis=-1))
        c.expect(err < 4e-3, f"the monitor shows each pixel's share of the shadows as a gray (worst {err:.5f})")
        c.expect(np.array_equal(canvas(FIRST), plain), "the other use plays as it is")
        e.set_correction_solo(second, "highlights")
        high = np.clip((y - 0.6) / 0.2, 0, 1)
        err = worst(canvas(SECOND), high[..., None].repeat(3, axis=-1))
        c.expect(err < 4e-3, f"the highlights soloed in their place (worst {err:.5f})")
        # The histogram the ranges are drawn over: the frame's brightness with this
        # correction not applied, whatever is soloed, the monitor left as it was.
        before = canvas(SECOND)
        hist = e.correction(second, histogram=True)["histogram"]
        want_hist = np.bincount(np.round(np.clip(y, 0, 1) * 255).astype(int).ravel(), minlength=256)
        off = int(np.abs(np.array(hist) - want_hist).sum())
        c.expect(len(hist) == 256 and sum(hist) == CANVAS[0] * CANVAS[1] and off < 0.02 * y.size, f"the histogram is of the frame before the correction ({off} of {y.size} pixels in another bin)")
        chans = e.correction(second, histogram=True)["histogram_channels"]
        want_red = np.bincount(np.round(np.clip(plain[..., 0], 0, 1) * 255).astype(int).ravel(), minlength=256)
        off = int(np.abs(np.array(chans[0]) - want_red).sum())
        c.expect(len(chans) == 3 and all(len(ch) == 256 and sum(ch) == CANVAS[0] * CANVAS[1] for ch in chans) and off < 0.02 * y.size,
                 f"and its red, green and blue each have one of their own, of that channel ({off} red pixels in another bin)")
        e.seek_frame(SECOND)
        time.sleep(0.1)
        px = np.frombuffer(e.read_pixels(0, 0, *CANVAS), np.float32).reshape(CANVAS[1], CANVAS[0], 4)[..., :3]
        c.expect(np.array_equal(px, before), "and the monitor shows what it did")
        info = e.set_correction_solo(second, "")
        c.expect(info["solo"] is None and worst(canvas(SECOND), want) < 4e-3, "nothing soloed: the corrected picture again")
        # An item's solo is not touched by its track's correction.
        e.set_correction(v1, {"offset": [0.2, 0.0, -0.1]})
        e.set_correction_solo(second, "shadows")
        err = worst(canvas(SECOND), share[..., None].repeat(3, axis=-1))
        c.expect(err < 4e-3, f"soloed under a track's correction, the gray is the share still (worst {err:.5f})")
        e.set_correction_solo()
        e.set_correction(v1, {}, replace=True)
        e.set_correction(second, {}, replace=True)

        print("== secondaries")
        everything = {"controls": {"saturation": 0}}
        e.set_correction(second, {"secondaries": [everything]})
        err = worst(canvas(SECOND), gray)
        c.expect(err < 4e-3, f"one that picks everything applies its controls everywhere (worst {err:.5f})")
        e.set_correction(second, {"secondaries": [{**everything, "invert": True}]})
        c.expect(worst(canvas(SECOND), plain) < 1e-6, "inverted, nowhere")
        e.set_correction(second, {"secondaries": [{**everything, "off": True}]})
        c.expect(np.array_equal(canvas(SECOND), plain), "switched off, the picture is as it is to the bit")
        e.set_correction_solo(second, "secondary", 1)
        err = worst(canvas(SECOND), np.ones_like(plain))
        c.expect(err < 1e-6, "soloed, it shows what it picks though it is off (everything: white)")
        e.set_correction_solo()
        reds = {"hue": 105.0, "hue_width": 40.0, "hue_soft": 10.0, "saturation": [0.1, 1.0], "saturation_soft": 0.05, "controls": {"saturation": 0}}
        e.set_correction(second, {"secondaries": [everything | {"off": True}, reds]})
        got = canvas(SECOND)
        chroma = np.abs(plain - gray).max(axis=-1)
        neutral = chroma < 0.004
        changed = np.abs(got - plain).max(axis=-1) > 0.02
        c.expect(neutral[1:-1, 1:-1].any() and not changed[neutral].any() and changed.any(), f"one that picks a hue changes those pixels and leaves the neutral ramp alone ({int(changed.sum())} pixels changed, {int(neutral.sum())} neutral)")
        e.set_correction(second, {}, replace=True)
        c.expect(np.array_equal(canvas(SECOND), plain) and not e.correction(second)["set"], "reset, as it was")

        print("== renders follow")
        e.set_correction(first, g1)
        # Within white: the canvas keeps what is above it, a file cannot.
        e.set_correction(second, {"gain": [0.9] * 3, "saturation": 0.7, "look": name})
        mon = {FIRST: canvas(FIRST), SECOND: canvas(SECOND)}
        e.set_output(folder=out, takeover=True)
        job = e.render(seq, "ProRes 422 HQ")
        t0 = time.time()
        while time.time() - t0 < 120:
            r = next((r for r in e.status().renders if r.id == job), None)
            if r and r.state in ("done", "failed", "cancelled"):
                break
            time.sleep(0.05)
        c.expect(r.state == "done", f"the sequence renders ({r.state}: {r.note})")
        if r.state == "done":
            got = frames_y(r.path, probe(r.path)["video"], list(mon))
            for n, pic in mon.items():
                err = float(np.abs(got[n] - (16 + 219 * luma(pic))).mean())
                c.expect(err < 1.0, f"frame {n}: the render's luma is the monitor's (mean error {err:.2f} codes)")

        print("== while playing")
        e.seek_frame(0)
        e.play()
        time.sleep(0.3)
        e.reset_stats()
        times = []
        for i in range(20):
            t = time.perf_counter()
            e.set_correction([first, second], {"saturation": 1 + (i % 5) / 10, "gain": [1 + (i % 3) / 20] * 3})
            times.append((time.perf_counter() - t) * 1e3)
            time.sleep(0.06)
        st = e.status()
        e.pause()
        c.expect(st.render.missed_vsyncs == 0, f"20 changes while playing miss no refresh ({st.render.missed_vsyncs} missed)")
        c.expect(max(times) < 30 and took < 30, f"each answers within 30 ms (at most {max(times):.1f} ms; the first {took:.1f} ms)")

        print("== refused")
        for bad, args in (("a sound item", (sound, {"gain": [1, 1, 1]})), ("an unknown control", (first, {"hue": 0.2})),
                          ("a value out of range", (first, {"saturation": 9})), ("a look not in the library", (first, {"look": "none.cube"}))):
            try:
                e.set_correction(*args)
                c.expect(False, f"{bad} is refused")
            except EngineError as err:
                c.expect(True, f"{bad} is refused ({err})")
    finally:
        e.set_output(folder=was[0], takeover=was[1])
        e.close_project()
        shutil.rmtree(library, ignore_errors=True)
    print(f"m8 correction check: {'PASS' if not c.fails else 'FAIL'} ({len(c.fails)} failed)")
    return 1 if c.fails else 0


if __name__ == "__main__":
    sys.exit(main())
