"""Transform and compositing: where an item's picture goes and how it lands on what is
below, on the GPU after its correction (Alpha 2 step 1).

    .venv/bin/python python/compositing_check.py --dir /tmp/comp

The color check's Rec. 709 test picture (colors above, a neutral ramp below) cut in
on V1 and again over it on V2 of a 640x360 sequence, so V2 changed is measured against
the same picture below it. The engine's own canvas is read:
- Untouched, V2 covers V1: the picture to the bit; GetCompositing says nothing is set.
- Flipped, V2 is the picture mirrored; turned 180 degrees, upside down and mirrored;
  moved 100 pixels right, the picture shifted with V1 showing at the left; cropped, V1
  shows where it is cut off; scaled to half, V1 shows round it.
- A 3-pixel blur is a Gaussian worked out here in numpy; off, the picture to the bit; a
  rectangle mask keeps the flipped picture inside it, V1 outside; inverted, the other way.
- An adjustment layer on V3 does nothing until set; its blur is the Gaussian of V2 over
  V1; its correction is that correction on V2 itself; at 50% in a rectangle mask, half
  of it inside and what is below outside; lifted, it is gone.
- Track mattes: V3 the picture in a rectangle; V2 read through it by alpha is kept
  inside, V1 outside and V3 not shown; inverted the other way; by luma kept by V3's
  brightness; V3 shown too, over it; nothing on V3: none kept (inverted, all); V3
  removed, no matte.
- A title on V4 with a hard black shadow 20 pixels right: black where the letters,
  moved, cover and they don't, the rest as without it.
- At half size with a 6-pixel border, the border is white round the picture; its shadow
  20 pixels down is black at 60%; rounded corners show V1 at the corner.
- Opacity, and Multiply, Screen, Difference and Add over the mirrored picture, are
  their math worked out here in numpy; linear light (the sequence's setting) is the
  same math on 2.4-power light.
- Undo and redo; ten changes in a preview are one undo step; replace with {} resets.
- A ProRes render follows the monitor.
- While playing, 20 changes go in without a missed refresh, each within 30 ms.
- Its handles show in a window over its own frames only: parked past it, none.
- Refused: a sound item, an unknown setting, a value out of range, an effect that
  doesn't exist, a matte from a sound track or the item's own, a blend mode that
  doesn't exist, an item's setting on a sequence.
"""

import argparse
import os
import shutil
import sys
import time

import tkinter

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
from check_media import fresh_library  # noqa: E402
import check_media as CM  # noqa: E402
from editbrain.client import Engine, EngineError, test_media  # noqa: E402
from m7c_output_picture_check import frames_y, luma, probe  # noqa: E402
from m8_colour_check import Check, make  # noqa: E402
from m8_titles_check import capture  # noqa: E402

LIBRARIES = test_media("comp")
FLICKS = 705_600_000
RATE = (24, 1)
F = FLICKS // 24
CANVAS = (640, 360)
AT = 10


def gaussian_blur(img, sigma):
    """media::effects::blur: a Gaussian of `sigma` pixels both ways, taps out to three
    deviations, edges repeated."""
    r = max(1, int(np.ceil(3 * sigma)))
    k = np.exp(-np.arange(-r, r + 1) ** 2 / (2 * sigma * sigma))
    k /= k.sum()
    pad = np.pad(img, ((0, 0), (r, r), (0, 0)), mode="edge")
    across = sum(k[i] * pad[:, i:i + img.shape[1]] for i in range(2 * r + 1))
    pad = np.pad(across, ((r, r), (0, 0), (0, 0)), mode="edge")
    return sum(k[i] * pad[i:i + img.shape[0]] for i in range(2 * r + 1))


def lin(v):
    return np.sign(v) * np.abs(v) ** 2.4


def unlin(v):
    return np.sign(v) * np.abs(v) ** (1 / 2.4)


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
        path = os.path.join(a.dir, "compositing.ebp")
        for ext in ("", "-wal", "-shm"):
            if os.path.exists(path + ext):
                os.remove(path + ext)
        shutil.rmtree(os.path.splitext(path)[0] + " Bins", ignore_errors=True)
        e.open_project(path)
        clip = e.add_clip("A", j.key)
        seq = e.add_sequence("compositing", RATE, size=CANVAS)
        e.add_track(seq, "video", "V1")
        v2 = e.add_track(seq, "video", "V2")
        a1 = e.add_track(seq, "audio", "A1")
        e.edit_source("overwrite", seq, clip, ["V1"], 0, 24 * F, 0)
        top = e.overwrite(v2, 0, j.key, 0, 24 * F)
        sound = e.overwrite(a1, 0, j.key, 0, 24 * F)
        e.play_sequence(seq, size=CANVAS)

        def canvas(frame=AT):
            # Settle: the edit reaches the render thread, then the frame.
            e.seek_frame(frame + 1)
            e.seek_frame(frame)
            t0 = time.time()
            while time.time() - t0 < 5 and e.status().pacer.shown_frame != frame:
                time.sleep(0.01)
            time.sleep(0.05)
            px = np.frombuffer(e.read_pixels(0, 0, *CANVAS, originals=True), np.float32).reshape(CANVAS[1], CANVAS[0], 4)
            return px[..., :3].copy()

        def worst(got, want, inset=2):
            return float(np.abs(got - want)[inset:-inset, inset:-inset].max())

        def setting(s, label=""):
            e.set_compositing(top, s, replace=True, label=label)

        def canvas_of(s):
            setting(s)
            return canvas()

        print("== untouched")
        plain = canvas()
        info = e.compositing(top)
        c.expect(info["kind"] == "item" and not info["set"] and info["compositing"]["blend"] == "normal" and info["canvas"] == list(CANVAS) and not info["linear"],
                 f"GetCompositing: an item, nothing set, Normal ({info['kind']}, set {info['set']}, {info['compositing']['blend']})")
        setting({"opacity": 0.5})
        e.set_compositing(top, {}, replace=True)
        c.expect(np.array_equal(canvas(), plain), "V2 over the same picture is the picture to the bit")

        print("== Transform")
        mirror = plain[:, ::-1]
        t0 = time.perf_counter()
        info = e.set_compositing(top, {"flip": [True, False]})
        took = (time.perf_counter() - t0) * 1000
        c.expect(info["set"] and info["compositing"]["flip"] == [True, False], "GetCompositing says it is set, as set")
        err = worst(canvas(), mirror)
        c.expect(err < 2e-3, f"flipped, the picture mirrored (worst {err:.5f})")
        setting({"rotation": 180})
        err = worst(canvas(), plain[::-1, ::-1])
        c.expect(err < 2e-3, f"turned 180 degrees, upside down and mirrored (worst {err:.5f})")
        setting({"position": [100, 0]})
        got = canvas()
        err = max(worst(got[:, 102:], plain[:, 2:-100]), worst(got[:, :98], plain[:, :98]))
        c.expect(err < 2e-3, f"moved 100 pixels right: shifted, V1 at the left (worst {err:.5f})")
        setting({"flip": [True, False], "crop": [0.25, 0, 0, 0]})
        got = canvas()
        # The flipped picture's left quarter is cut off: before it is flipped, so its
        # right quarter on the canvas shows V1.
        err = max(worst(got[:, :476], mirror[:, :476]), worst(got[:, 484:], plain[:, 484:]))
        c.expect(err < 2e-3, f"cropped, V1 shows where it is cut off (worst {err:.5f})")
        setting({"scale": 0.5, "flip": [True, False]})
        got = canvas()
        outside = np.ones(CANVAS[::-1], bool)
        outside[88:272, 158:482] = False
        err = float(np.abs(got - plain)[outside].max())
        inside = float(np.abs(got - plain)[100:260, 170:470].mean())
        c.expect(err < 2e-3 and inside > 0.02, f"scaled to half: V1 round it (worst {err:.5f}), the half picture inside (differs by {inside:.3f})")

        print("== border and shadow")
        half = canvas_of({"scale": 0.5})
        setting({"scale": 0.5, "border": True, "border_width": 6})
        got = canvas()
        # At half size the picture runs from (160, 90) to (480, 270); the border round it.
        c.expect(np.abs(got[87, 320] - 1).max() < 2e-3 and np.abs(got[180, 320] - half[180, 320]).max() < 2e-3,
                 f"a 6-pixel white border outside the picture, the picture inside it ({got[87, 320]})")
        setting({"scale": 0.5, "border": True, "border_width": 6, "shadow": True, "shadow_distance": 20, "shadow_angle": 90, "shadow_softness": 0})
        got = canvas()
        err = float(np.abs(got[290, 320] - plain[290, 320] * 0.4).max())
        c.expect(err < 3e-3 and np.abs(got[300, 320] - plain[300, 320]).max() < 2e-3,
                 f"its shadow 20 pixels down, black at 60% (worst {err:.5f}), nothing past it")
        setting({"scale": 0.5, "corner_radius": 40})
        got = canvas()
        c.expect(np.abs(got[92, 162] - plain[92, 162]).max() < 2e-3 and np.abs(half[92, 162] - plain[92, 162]).max() > 0.01,
                 "rounded corners: V1 shows at the picture's corner, where square it doesn't")

        print("== effects and a mask")
        setting({"effects": [{"effect": "blur", "radius": 3}]})
        err = worst(canvas(), gaussian_blur(plain, 3.0))
        c.expect(err < 3e-3, f"a 3-pixel blur is the Gaussian worked out here (worst {err:.5f})")
        setting({"effects": [{"effect": "blur", "radius": 3, "on": False}]})
        c.expect(np.array_equal(canvas(), plain), "turned off, the picture to the bit")
        setting({"flip": [True, False], "mask_shape": "rectangle", "mask_size": [0.5, 0.5], "mask_feather": 0})
        got = canvas()
        err = max(worst(got[100:260, 170:470], mirror[100:260, 170:470], 1), worst(got[:80], plain[:80], 1), worst(got[:, :150], plain[:, :150], 1))
        c.expect(err < 2e-3, f"a rectangle mask: the flipped picture inside it, V1 outside (worst {err:.5f})")
        setting({"flip": [True, False], "mask_shape": "rectangle", "mask_size": [0.5, 0.5], "mask_feather": 0, "mask_invert": True})
        got = canvas()
        err = max(worst(got[100:260, 170:470], plain[100:260, 170:470], 1), worst(got[:80], mirror[:80], 1))
        c.expect(err < 2e-3, f"inverted, the other way round (worst {err:.5f})")
        info = e.compositing(top)["compositing"]
        c.expect(info["mask_invert"] and info["effects"] == [], f"GetCompositing gives the mask ({info['mask_shape']}, inverted {info['mask_invert']})")

        print("== an adjustment layer")
        adj = e.add_generated("adjustment", rate=RATE)
        row = e.clips([adj])[0]
        c.expect(row["tracks"] == ["V1"] and row.get("generated") == "adjustment", f"AddGenerated makes one: a picture track only ({row['tracks']}, {row.get('generated')})")
        v3 = e.add_track(seq, "video", "V3")
        layer = e.edit_source("overwrite", seq, adj, ["V1"], 0, 24 * F, 0, patch={"V1": v3})["placed"][0]["item"]
        setting({"flip": [True, False]})
        c.expect(worst(canvas(), mirror) < 2e-3, "doing nothing, it leaves what is below as it was")
        e.set_compositing(layer, {"effects": [{"effect": "blur", "radius": 3}]})
        err = worst(canvas(), gaussian_blur(mirror, 3.0))
        c.expect(err < 3e-3, f"its blur is done to what is below it, V2 over V1 (worst {err:.5f})")
        e.set_compositing(layer, {"effects": []}, replace=True)
        grade = {"gain": [1.2, 0.9, 1.1], "saturation": 0.6}
        e.set_correction(layer, grade)
        by_layer = canvas()
        e.set_correction(layer, {}, replace=True)
        e.set_correction(top, grade)
        by_item = canvas()
        e.set_correction(top, {}, replace=True)
        err = worst(by_layer, by_item)
        c.expect(err < 2e-3 and worst(by_layer, mirror) > 0.02, f"its correction is the same correction on V2 itself (worst {err:.5f})")
        e.set_correction(layer, grade)
        e.set_compositing(layer, {"opacity": 0.5, "mask_shape": "rectangle", "mask_size": [0.5, 0.5], "mask_feather": 0})
        got = canvas()
        err = max(worst(got[100:260, 170:470], (mirror + by_item)[100:260, 170:470] / 2, 1), worst(got[:80], mirror[:80], 1))
        c.expect(err < 3e-3, f"at 50% in a rectangle mask: half of it inside, what is below outside (worst {err:.5f})")
        e.lift(v3, 0, 24 * F)
        c.expect(worst(canvas(), mirror) < 2e-3, "lifted, it is gone")

        print("== track mattes")
        # V3 is the matte: the picture in a rectangle, nothing round it.
        matte = e.overwrite(v3, 0, j.key, 0, 24 * F)
        e.set_compositing(matte, {"mask_shape": "rectangle", "mask_size": [0.5, 0.5], "mask_feather": 0})
        setting({"flip": [True, False], "matte_track": v3, "matte": "alpha"})
        got = canvas()
        err = max(worst(got[100:260, 170:470], mirror[100:260, 170:470], 1), worst(got[:80], plain[:80], 1), worst(got[:, :150], plain[:, :150], 1))
        c.expect(err < 2e-3, f"alpha: V2 inside V3's rectangle, V1 outside, V3 itself not shown (worst {err:.5f})")
        setting({"flip": [True, False], "matte_track": v3, "matte": "alpha_inverted"})
        got = canvas()
        err = max(worst(got[100:260, 170:470], plain[100:260, 170:470], 1), worst(got[:80], mirror[:80], 1))
        c.expect(err < 2e-3, f"alpha inverted: the other way round (worst {err:.5f})")
        setting({"flip": [True, False], "matte_track": v3, "matte": "luma"})
        got = canvas()
        k = np.clip(plain @ np.array([0.2126, 0.7152, 0.0722], np.float32), 0, 1)[..., None]
        want = plain + (mirror - plain) * k
        err = max(worst(got[100:260, 170:470], want[100:260, 170:470], 1), worst(got[:80], plain[:80], 1))
        c.expect(err < 3e-3, f"luma: V2 kept by V3's brightness inside, none outside (worst {err:.5f})")
        info = e.compositing(top)["compositing"]
        c.expect(info["matte_track"] == v3 and info["matte"] == "luma", f"GetCompositing gives the matte ({info['matte_track']}, {info['matte']})")
        setting({"flip": [True, False], "matte_track": v3, "matte": "alpha"})
        e.set_compositing(v3, {"matte_shown": True})
        got = canvas()
        err = max(worst(got[100:260, 170:470], plain[100:260, 170:470], 1), worst(got[:80], plain[:80], 1))
        c.expect(err < 2e-3 and e.compositing(v3)["matte_shown"], f"shown too: V3's rectangle of the picture over V2's (worst {err:.5f})")
        e.set_compositing(v3, {"matte_shown": False})
        e.lift(v3, 0, 24 * F)
        setting({"flip": [True, False], "matte_track": v3, "matte": "alpha"})
        c.expect(worst(canvas(), plain) < 2e-3, "nothing on the matte track: nothing of V2 kept")
        setting({"flip": [True, False], "matte_track": v3, "matte": "alpha_inverted"})
        c.expect(worst(canvas(), mirror) < 2e-3, "inverted, all of it")
        e.remove_track(seq, v3)
        c.expect(worst(canvas(), mirror) < 2e-3, "its track gone, no matte")
        setting({})

        print("== a title's shadow follows its letters")
        v4 = e.add_track(seq, "video", "V4")
        before = canvas()
        # In Anton, a heavy face editbrain ships: strokes wide enough for a shadow's inside
        # 20 pixels over, the same on every system.
        words = e.add_title("Words", {"text": "TE", "size": 140, "colour": "#ffffff", "font": "Anton"}, rate=RATE)
        title = e.edit_source("overwrite", seq, words, ["V1"], 0, 24 * F, 0, patch={"V1": v4})["placed"][0]["item"]
        lettered = canvas()
        letters = np.abs(lettered - before).max(axis=2) > 0.05
        e.set_compositing(title, {"shadow": True, "shadow_distance": 20, "shadow_angle": 0, "shadow_softness": 0, "shadow_opacity": 1, "shadow_colour": [0, 0, 0]})
        shadowed = canvas()
        # Under the letters' solid parts (white, not their soft edges).
        solid = letters & (lettered.min(axis=2) > 0.995)
        under = np.zeros_like(letters)
        under[:, 20:] = solid[:, :-20]
        # Well inside the shadow: a pixel and its neighbors all under letters 20 pixels left.
        core = under & ~letters
        core[1:-1, 1:-1] &= under[:-2, 1:-1] & under[2:, 1:-1] & under[1:-1, :-2] & under[1:-1, 2:] & ~letters[:-2, 1:-1] & ~letters[2:, 1:-1] & ~letters[1:-1, :-2] & ~letters[1:-1, 2:]
        near = letters.copy()
        near[:, 20:] |= letters[:, :-20]
        near[1:-1, 1:-1] |= near[:-2, 1:-1] | near[2:, 1:-1] | near[1:-1, :-2] | near[1:-1, 2:]
        dark = float(shadowed[core].max()) if core.any() else 1.0
        untouched = float(np.abs(shadowed - lettered)[~near].max())
        c.expect(letters.sum() > 500 and core.sum() > 50 and dark < 0.02 and untouched < 2e-3,
                 f"a hard black shadow 20 pixels right is the letters' shape: black under it (brightest {dark:.4f}, {int(core.sum())} pixels), the rest as it was (worst {untouched:.5f})")
        e.remove_track(seq, v4)

        print("== opacity and blend modes")
        b, s = plain, mirror
        modes = {
            "normal": s,
            "multiply": b * s,
            "screen": b + s - b * s,
            "difference": np.abs(b - s),
            "add": b + s,
        }
        for name, want in modes.items():
            for opacity in (1.0, 0.6):
                setting({"flip": [True, False], "blend": name, "opacity": opacity})
                err = worst(canvas(), b + (want - b) * opacity)
                c.expect(err < 3e-3, f"{name} at {opacity:.0%} is its math (worst {err:.5f})")
        e.set_compositing(seq, {"linear": True})
        c.expect(e.compositing(top)["linear"] and e.compositing(seq)["linear"], "the sequence blends in linear light")
        for name, f in (("normal", lambda b, s: s), ("screen", lambda b, s: b + s - b * s)):
            setting({"flip": [True, False], "blend": name, "opacity": 0.5})
            lb, ls = lin(b), lin(s)
            want = unlin(lb + (f(lb, ls) - lb) * 0.5)
            err = worst(canvas(), want)
            c.expect(err < 3e-3, f"{name} at 50% in linear light (worst {err:.5f})")
        e.set_compositing(seq, {"linear": False})

        print("== undo, redo, a preview")
        setting({"flip": [True, False]})
        setting({"flip": [True, False], "opacity": 0.5})
        e.undo()
        c.expect(worst(canvas(), mirror) < 2e-3, "undone, the opacity is taken back")
        e.redo()
        c.expect(worst(canvas(), (plain + mirror) / 2) < 3e-3, "redone, at 50% again")
        e.begin("opacity", preview=True)
        for i in range(10):
            e.set_compositing(top, {"opacity": 0.1 + i / 20})
        e.commit()
        err = worst(canvas(), plain + (mirror - plain) * 0.55)
        c.expect(err < 3e-3, f"ten changes in a preview end as the last (worst {err:.5f})")
        e.undo()
        c.expect(worst(canvas(), (plain + mirror) / 2) < 3e-3, "and undo as one step")
        e.set_compositing(top, {}, replace=True)
        c.expect(np.array_equal(canvas(), plain) and not e.compositing(top)["set"], "replace with {} resets every setting")

        print("== renders follow")
        setting({"flip": [True, False], "scale": 0.8, "rotation": 10, "blend": "screen", "opacity": 0.7, "corner_radius": 20, "border": True, "shadow": True,
                 "effects": [{"effect": "blur", "radius": 40}, {"effect": "vignette", "amount": -0.7}], "mask_shape": "ellipse", "mask_size": [0.9, 0.9]})
        mon = {AT: canvas()}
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
            e.set_compositing(top, {"position": [i * 5, -i * 2], "rotation": i * 3, "opacity": 0.5 + (i % 5) / 10, "blend": ("normal", "multiply", "screen")[i % 3]})
            times.append((time.perf_counter() - t) * 1e3)
            time.sleep(0.06)
        st = e.status()
        e.pause()
        c.expect(st.render.missed_vsyncs == 0, f"20 changes while playing miss no refresh ({st.render.missed_vsyncs} missed)")
        c.expect(max(times) < 30 and took < 30, f"each answers within 30 ms (at most {max(times):.1f} ms; the first {took:.1f} ms)")

        print("== handles only over the item")
        # V2's item plays frames 0 to 23; past it V1 goes on to 35, then a gap with no
        # picture at all to 39, then V1 again.
        setting({"scale": 0.5})
        e.edit_source("overwrite", seq, clip, ["V1"], 0, 12 * F, 24 * F)
        e.edit_source("overwrite", seq, clip, ["V1"], 0, 8 * F, 40 * F)
        if sys.platform == "darwin":
            # A view showing through a viewer, its picture read back from its surface.
            from check_media import MacWindows
            root = MacWindows(e, "compositing check")
            window = root.monitor(root.add(*CANVAS), "record")
        else:
            root = tkinter.Tk()
            frame = tkinter.Frame(root, width=CANVAS[0], height=CANVAS[1], background="")
            frame.pack()
            root.update()
            window = frame.winfo_id()
            e.show_in(window, monitor="record")
        t0 = time.time()
        while time.time() - t0 < 5 and e.status().viewer.window != window:
            root.update()
            time.sleep(0.02)

        def grab(at):
            pic = canvas(at)
            for _ in range(10):
                root.update()
                time.sleep(0.02)
            return pic, capture(window)

        def outline(at):
            """How much the handles change the window parked at frame `at`: the window
            with them against without (the canvas's colors go past what X shows)."""
            e.set_transform_editing(0, monitor="record")
            _, bare = grab(at)
            e.set_transform_editing(top, monitor="record")
            _, seen = grab(at)
            return float(np.abs(seen[80:100, 150:490] - bare[80:100, 150:490]).max())

        try:
            on = outline(AT)
            c.expect(on > 0.2, f"parked on the item, its outline shows ({on:.3f})")
            for at, what in ((30, "past it, over V1"), (38, "in a gap with no picture")):
                off = outline(at)
                c.expect(off < 0.02, f"{what}, no outline ({off:.3f})")
            back = outline(AT)
            c.expect(back > 0.2, f"back on it, the outline again ({back:.3f})")
        finally:
            e.set_transform_editing(0, monitor="record")
            if sys.platform != "darwin":  # (there, destroy() lets go)
                e.show_in(0, monitor="record")
            root.destroy()

        print("== refused")
        for bad, args in (("a sound item", (sound, {"opacity": 0.5})), ("an unknown setting", (top, {"skew": 1})),
                          ("a value out of range", (top, {"opacity": 2})), ("an effect that doesn't exist", (top, {"effects": [{"effect": "glow"}]})), ("a blend mode that doesn't exist", (top, {"blend": "sparkle"})),
                          ("an item's setting on a sequence", (seq, {"opacity": 0.5})), ("a matte from a sound track", (top, {"matte_track": a1})),
                          ("a matte from its own track", (top, {"matte_track": v2})), ("a matte read a way there isn't", (top, {"matte": "colour"}))):
            try:
                e.set_compositing(*args)
                c.expect(False, f"{bad} is refused")
            except EngineError as err:
                c.expect(True, f"{bad} is refused ({err})")
    finally:
        e.set_output(folder=was[0], takeover=was[1])
        e.close_project()
        shutil.rmtree(library, ignore_errors=True)
    print(f"compositing check: {'PASS' if not c.fails else 'FAIL'} ({len(c.fails)} failed)")
    return 1 if c.fails else 0


if __name__ == "__main__":
    sys.exit(main())
