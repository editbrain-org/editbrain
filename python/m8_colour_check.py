"""Color management: each clip's picture converted from what it was recorded as to the
sequence's Rec. 709, on the GPU before it is blended.

    .venv/bin/python python/m8_colour_check.py --dir /tmp/m8c

Three test pictures made here with FFmpeg, the same code values in each (colors above,
a neutral ramp of luma 16 to 235 below), ingested into a fresh library: A tagged Rec.
709; H tagged Rec. 2100 HLG; S tagged Rec. 709 but beside a Sony XML sidecar saying it
was shot S-Log3 / S-Gamut3.Cine on an FX3. Ingest keeps the camera; GetClipColour says
what each is (A Rec. 709, H HLG from its tags, S S-Log3 from its camera) and the bin's
clips say it too. A 640x360 sequence plays A, H, S in turn, and the engine's own canvas
is read from each:
- S set to Rec. 709 is A to the bit (Rec. 709 goes through no LUT); back to automatic
  it is converted again, the same to the bit as before.
- S and H as converted: the neutral ramp stays neutral and rising, black stays near
  black, S-Log3's 18% gray (code 420 of 1023) lands a display mid gray, HLG's reference
  white (75%) near white; both differ from A.
- A LUT file copied into the library (ImportLut) that inverts: A through it is one
  minus its full-range code values (clamped to the file's 0 to 1); undone, A is as it was to the bit; redone, inverted.
- A ProRes render of the sequence has the converted pictures, not the recorded ones.
- Bad settings are refused: an unknown space, a LUT not in the library, a path for a
  name, a title clip.
- Setting a clip's color answers within 60 ms with its LUT baked, 30 ms once baked.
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
from m7c_output_picture_check import frames_y, luma, probe  # noqa: E402

LIBRARIES = test_media("m8c")
FLICKS = 705_600_000
RATE = (24, 1)
F = FLICKS // 24
CANVAS = (640, 360)
# Where the ramp is (rows) and the frames read: one in each clip.
RAMP = slice(200, 340)
FRAMES = {"A": 10, "H": 34, "S": 58}
SIDECAR = """<?xml version="1.0" encoding="UTF-8"?>
<NonRealTimeMeta xmlns="urn:schemas-professionalDisc:nonRealTimeMeta:ver.2.20">
<Device manufacturer="Sony" modelName="ILME-FX3" serialNo="0000001"/>
<AcquisitionRecord><Group name="CameraUnitMetadataSet">
<Item name="CaptureGammaEquation" value="s-log3-cine"/>
<Item name="CaptureColorPrimaries" value="s-gamut3-cine"/>
<Item name="CodingEquations" value="rec709"/>
</Group></AcquisitionRecord></NonRealTimeMeta>
"""
INVERT = "TITLE \"invert\"\nLUT_3D_SIZE 2\n" + "".join(f"{1 - r} {1 - g} {1 - b}\n" for b in (0, 1) for g in (0, 1) for r in (0, 1))


class Check:
    def __init__(self):
        self.fails = []

    def expect(self, ok, what):
        print(f"  {'ok' if ok else 'FAIL'}: {what}")
        if not ok:
            self.fails.append(what)


def make(path, tags):
    """Colors above, a neutral luma ramp 16 to 235 across below: the same code values
    whatever the tags, stored losslessly."""
    geq = ("geq=lum='16+X*219/W':"
           "cb='if(lt(Y,180),128+90*sin(X/37),128)':"
           "cr='if(lt(Y,180),128+90*cos(X/53+Y/41),128)'")
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "nullsrc=s=640x360:r=24", "-t", "2",
                    "-vf", f"format=yuv422p,{geq},setparams=range=tv:" + ":".join(f"{k}={v}" for k, v in tags.items()),
                    "-c:v", "libx264", "-qp", "0", "-pix_fmt", "yuv422p",
                    "-color_primaries", tags["color_primaries"], "-color_trc", tags["color_trc"], "-colorspace", tags["colorspace"],
                    path], check=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--socket")
    a = ap.parse_args()
    c = Check()
    e = Engine(a.socket)
    os.makedirs(a.dir, exist_ok=True)
    rec709 = {"color_primaries": "bt709", "color_trc": "bt709", "colorspace": "bt709"}
    hlg = {"color_primaries": "bt2020", "color_trc": "arib-std-b67", "colorspace": "bt2020nc"}
    srcs = {"A": os.path.join(a.dir, "A709.mov"), "H": os.path.join(a.dir, "Hhlg.mov"), "S": os.path.join(a.dir, "C0001.MP4")}
    for name, tags in (("A", rec709), ("H", hlg), ("S", rec709)):
        if not os.path.isfile(srcs[name]):
            make(srcs[name], tags)
    with open(os.path.join(a.dir, "C0001M01.XML"), "w", encoding="utf-8") as f:
        f.write(SIDECAR)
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
        print("== ingest keeps the camera")
        keys, notes = {}, {}
        for name in ("A", "H", "S"):
            jobs = e.ingest(library, [srcs[name]])
            t0 = time.time()
            while time.time() - t0 < 300:
                j = next((j for j in e.status().ingest if j.library == jobs[0]["library"] and j.job == jobs[0]["job"]), None)
                if j and j.state in ("done", "rejected", "failed"):
                    break
                time.sleep(0.2)
            keys[name], notes[name] = j.key, j.note
            c.expect(j.state == "done", f"{name} ingested ({j.state}: {j.note})")
        c.expect("recorded in Sony S-Log3 / S-Gamut3.Cine" in notes["S"], f"S's ingest says what it was recorded in ({notes['S']})")
        c.expect("recorded in" not in notes["A"] + notes["H"], "A's and H's say nothing of a camera")
        e.close_project()
        path = os.path.join(a.dir, "colour.ebp")
        for ext in ("", "-wal", "-shm"):
            if os.path.exists(path + ext):
                os.remove(path + ext)
        shutil.rmtree(os.path.splitext(path)[0] + " Bins", ignore_errors=True)
        e.open_project(path)
        clips = {n: e.add_clip(n, keys[n]) for n in ("A", "H", "S")}
        info = {n: e.clip_colour(clips[n]) for n in clips}
        c.expect(info["A"]["detected"] == "rec709" and info["A"]["camera"] == {}, f"A is Rec. 709 by its tags ({info['A']['detected']}, camera {info['A']['camera']})")
        c.expect(info["H"]["detected"] == "rec2100-hlg", f"H is HLG by its tags ({info['H']['detected']})")
        c.expect(info["S"]["detected"] == "slog3-sgamut3cine" and info["S"]["camera"] == {"make": "Sony", "model": "ILME-FX3", "log": "slog3-sgamut3cine"},
                 f"S is S-Log3 by its camera ({info['S']['detected']}, {info['S']['camera']})")
        c.expect(all(i["input"] == "auto" and i["plays"] == i["detected"] for i in info.values()), "each is automatic, playing as detected")
        spaces = {s["id"]: s for s in info["A"]["spaces"]}
        c.expect(len(spaces) == 25 and spaces["acescct"]["log"] and spaces["vlog-vgamut"]["log"] and spaces["rec2100-pq"]["hdr"] and not spaces["rec709"]["hdr"],
                 f"the spaces it can be set to: {len(spaces)}, log and HDR said")
        rows = {r["id"]: r for r in e.clips(list(clips.values()))}
        c.expect([rows[clips[n]].get("colour_plays") for n in "AHS"] == ["rec709", "rec2100-hlg", "slog3-sgamut3cine"]
                 and all(rows[clips[n]].get("colour") == "auto" for n in "AHS"), "the bin's clips say it too")

        seq = e.add_sequence("colour", RATE, size=CANVAS)
        e.add_track(seq, "video", "V1")
        for i, n in enumerate("AHS"):
            e.edit_source("overwrite", seq, clips[n], ["V1"], 0, 24 * F, i * 24 * F)
        e.play_sequence(seq, size=CANVAS)

        def canvas(frame):
            # Settle: the edit's new layers reach the render thread, then the frame.
            e.seek_frame(frame + 1)
            e.seek_frame(frame)
            t0 = time.time()
            while time.time() - t0 < 5 and e.status().pacer.shown_frame != frame:
                time.sleep(0.01)
            time.sleep(0.05)
            px = np.frombuffer(e.read_pixels(0, 0, *CANVAS, originals=True), np.float32).reshape(CANVAS[1], CANVAS[0], 4)
            return px[..., :3].copy()

        print("== Rec. 709 goes through nothing")
        plain = canvas(FRAMES["A"])
        s_auto = canvas(FRAMES["S"])
        e.set_clip_colour(clips["S"], "rec709")
        s_709 = canvas(FRAMES["S"])
        c.expect(np.array_equal(s_709, plain), f"S set to Rec. 709 is A to the bit (worst {np.abs(s_709 - plain).max():.2g})")
        c.expect(e.clip_colour(clips["S"])["plays"] == "rec709", "and plays as Rec. 709")
        e.set_clip_colour(clips["S"], "auto")
        again = canvas(FRAMES["S"])
        c.expect(np.array_equal(again, s_auto), "back to automatic, S is converted again, the same to the bit")
        c.expect(np.abs(s_auto - plain).mean() > 0.02, f"and not A (mean difference {np.abs(s_auto - plain).mean():.3f})")

        print("== converted: log and HLG")
        h = canvas(FRAMES["H"])
        x_of = lambda code: int(round((code - 16) / 219 * CANVAS[0]))  # noqa: E731
        for name, pic in (("S", s_auto), ("H", h)):
            ramp = pic[RAMP].mean(axis=0)
            neutral = float(np.abs(ramp - ramp.mean(axis=1, keepdims=True)).max())
            rising = bool(np.all(np.diff(ramp[::16, 1]) >= -1e-4))
            c.expect(neutral < 0.01 and rising, f"{name}: the ramp stays neutral (worst {neutral:.4f}) and rising")
            c.expect(ramp[2].max() < 0.08, f"{name}: black stays near black ({ramp[2].max():.3f})")
            c.expect(np.abs(pic - plain).mean() > 0.02, f"{name}: converted, not as recorded (mean difference {np.abs(pic - plain).mean():.3f})")
        grey = float(s_auto[RAMP].mean(axis=0)[x_of(16 + (420 - 64) / 876 * 219), 1])
        c.expect(0.3 < grey < 0.55, f"S-Log3's 18% gray (code 420 of 1023) is a display mid gray ({grey:.3f})")
        white = float(h[RAMP].mean(axis=0)[x_of(16 + 0.75 * 219), 1])
        c.expect(0.75 < white <= 1.0, f"HLG's reference white (75%) is near white ({white:.3f})")

        print("== a LUT of one's own")
        name = e.import_lut(lut_file, clips["A"])
        c.expect(name == "invert.cube" and e.import_lut(lut_file, clips["A"]) == name, f"copied into the library as {name!r}, once")
        c.expect(os.path.isfile(os.path.join(library, "luts", name)) and e.clip_colour(clips["A"])["luts"] == [name], "it is in the library's luts folder, and listed")
        e.set_clip_colour(clips["A"], "lut:" + name)
        inv = canvas(FRAMES["A"])
        # The cube's range clamps first, then the file's own 0 to 1.
        want = 1 - np.clip((64 + 876 * np.clip(plain, -0.1, 1.1)) / 1023, 0, 1)
        worst = float(np.abs(inv - want)[1:-1, 1:-1].max())
        c.expect(worst < 0.01, f"A through it is one minus its full-range code values (worst {worst:.4f})")
        e.undo()
        c.expect(np.array_equal(canvas(FRAMES["A"]), plain), "undone, A is as it was to the bit")
        e.redo()
        c.expect(float(np.abs(canvas(FRAMES["A"]) - inv).max()) == 0.0, "redone, inverted again")
        e.set_clip_colour(clips["A"], "auto")

        print("== renders follow")
        e.set_output(folder=out, takeover=True)

        def finished(job):
            t0 = time.time()
            while time.time() - t0 < 120:
                j = next((r for r in e.status().renders if r.id == job), None)
                if j and j.state in ("done", "failed", "cancelled"):
                    return j
                time.sleep(0.05)
            return j

        j = finished(e.render(seq, "ProRes 422 HQ"))
        c.expect(j.state == "done", f"the sequence renders ({j.state}: {j.note})")
        if j.state == "done":
            v = probe(j.path)["video"]
            got = frames_y(j.path, v, list(FRAMES.values()))
            for n, pic in (("A", plain), ("H", h), ("S", s_auto)):
                want_y = 16 + 219 * luma(pic)
                err = float(np.abs(got[FRAMES[n]] - want_y).mean())
                c.expect(err < 1.0, f"{n}: the render's luma is the converted picture's (mean error {err:.2f} codes)")

        print("== ACES")
        c.expect(e.color_management()["mode"] == "off", "a project's color management is off to begin with")
        got = e.set_color_management("aces")
        c.expect(got["mode"] == "aces" and got["working"] == "acescct" and e.color_management() == got, f"turned on, it says ACES ({got['mode']}, {got['working']})")
        a_cct = canvas(FRAMES["A"])
        ramp = a_cct[RAMP].mean(axis=0)
        neutral = float(np.abs(ramp - ramp.mean(axis=1, keepdims=True)).max())
        c.expect(np.abs(a_cct - plain).mean() > 0.02 and neutral < 0.01 and bool(np.all(np.diff(ramp[::16, 1]) >= -1e-4)),
                 f"the canvas holds ACEScct, not Rec. 709 (mean difference {np.abs(a_cct - plain).mean():.3f}), a gray still gray (worst {neutral:.4f}) and rising")
        s_cct = canvas(FRAMES["S"])
        grey = float(s_cct[RAMP].mean(axis=0)[x_of(16 + (420 - 64) / 876 * 219), 1])
        c.expect(abs(grey - 0.4136) < 0.01, f"S-Log3's 18% gray is ACEScct's ({grey:.4f}, 0.4136 asked)")
        # A look goes through the picture it was made for.
        item_a = e.timeline(seq)["tracks"][0]["items"][0]["id"]
        got = e.set_lut_purpose(name, takes="acescct", gives="acescct", clip=clips["A"])
        c.expect(got == {"name": name, "takes": "acescct", "gives": "acescct"} and e.clip_colour(clips["A"])["lut_purposes"] == {name: {"takes": "acescct", "gives": "acescct"}},
                 f"what a LUT is for is kept and listed ({got})")
        e.set_correction(item_a, {"look": name})
        worst = float(np.abs(canvas(FRAMES["A"]) - (1 - np.clip(a_cct, 0, 1)))[RAMP].max())
        c.expect(worst < 0.01, f"a look made for ACEScct is applied as it is: one minus the canvas (worst {worst:.4f})")
        e.set_lut_purpose(name, takes="rec709", gives="rec709", clip=clips["A"])
        ramp_now, ramp_was = canvas(FRAMES["A"])[RAMP].mean(axis=0)[:, 1], a_cct[RAMP].mean(axis=0)[:, 1]
        worst = float(np.abs(ramp_now - ramp_was[::-1])[16:-16].max())
        c.expect(worst < 0.03, f"said to be made for Rec. 709, it is applied to the picture as shown, at once: the ramp runs the other way (worst {worst:.4f})")
        e.undo()
        c.expect(np.array_equal(canvas(FRAMES["A"]), a_cct), "the look undone, A is as it was")
        try:
            e.set_lut_purpose(name, gives="rec2020", clip=clips["A"])
            c.expect(False, "a LUT that gives anything but Rec. 709 or ACEScct is refused")
        except EngineError as err:
            c.expect(True, f"a LUT that gives anything but Rec. 709 or ACEScct is refused ({err})")
        e.set_lut_purpose(name, takes="acescct", clip=clips["A"])
        j = finished(e.render(seq, "ProRes 422 HQ"))
        c.expect(j.state == "done", f"the sequence renders in ACES ({j.state}: {j.note})")
        if j.state == "done":
            got_y = frames_y(j.path, probe(j.path)["video"], [FRAMES["A"]])
            # The ramp: the colors above it are outside what a Rec. 709 screen shows
            # (chroma at random on every luma), and ACES brings those inside.
            diff = np.abs(got_y[FRAMES["A"]] - (16 + 219 * luma(plain)))
            err, worst = float(diff[RAMP].mean()), float(diff[RAMP].max())
            c.expect(err < 0.5 and worst < 2.5, f"a Rec. 709 gray ramp is rendered through the output transform as it was (mean error {err:.2f} codes, worst {worst:.2f})")
        # No transform: the file holds the canvas's own values, as full-range R'G'B'.
        j = finished(e.render(seq, "DNxHR 444 ACEScct", 0, 24))
        c.expect(j.state == "done", f"the preset with no transform renders ({j.state}: {j.note})")
        if j.state == "done":
            v = probe(j.path)["video"]
            raw = subprocess.run(["ffmpeg", "-v", "error", "-i", j.path, "-vf", f"select='eq(n,{FRAMES['A']})'", "-fps_mode", "passthrough", "-f", "rawvideo", "-pix_fmt", "gbrp10le", "-"],
                                 capture_output=True, check=True).stdout
            g, b, r = np.frombuffer(raw, np.uint16).reshape(3, CANVAS[1], CANVAS[0]) / 1023.0
            off = np.abs(np.stack([r, g, b], axis=-1) - a_cct[..., :3])
            c.expect(v["pix_fmt"] == "gbrp10le" and off[RAMP].mean() < 0.002 and off[RAMP].max() < 0.01,
                     f"it is DNxHR 444 ({v['pix_fmt']}) holding ACEScct as the canvas does (mean {off[RAMP].mean():.4f}, worst {off[RAMP].max():.4f})")
        # A sub-master holds ACEScct too, and plays as what it was made of.
        j = finished(e.make_sub_master(seq, 0, 24, name="A sub"))
        t0 = time.time()
        while time.time() - t0 < 60 and not e.sub_masters(seq):
            time.sleep(0.1)
        subs = e.sub_masters(seq)
        c.expect(j.state == "done" and len(subs) == 1 and not subs[0]["out_of_date"], f"a sub-master is made in ACES ({j.state}: {j.note})")
        if subs:
            made = next(o for o in e.objects(["editbrain.clip"]) if o["props"].get("editbrain.name") == "A sub")
            over = canvas(FRAMES["A"])
            off = np.abs(over - a_cct)[RAMP]
            c.expect(e.clip_colour(made["id"])["input"] == "acescct" and off.mean() < 0.002 and off.max() < 0.01,
                     f"its clip is ACEScct and the picture over the cut is as it was (mean {off.mean():.4f}, worst {off.max():.4f})")
            e.undo()
            c.expect(not e.sub_masters(seq), "undone, the sub-master is out of the cut")
        e.undo()
        c.expect(e.color_management()["mode"] == "off" and np.array_equal(canvas(FRAMES["A"]), plain), "undone, it is off, and A is as it was to the bit")
        try:
            e.render(seq, "DNxHR 444 ACEScct", 0, 24)
            c.expect(False, "with ACES off, the preset with no transform is refused")
        except EngineError as err:
            c.expect(True, f"with ACES off, the preset with no transform is refused ({err})")
        try:
            e.set_correction(item_a, {"look": name})
            c.expect(False, "with ACES off, a look made for ACEScct is refused")
        except EngineError as err:
            c.expect(True, f"with ACES off, a look made for ACEScct is refused ({err})")
        e.set_lut_purpose(name, clip=clips["A"])
        c.expect(e.clip_colour(clips["A"])["lut_purposes"] == {} and not os.path.exists(os.path.join(library, "luts", name + ".json")), "nothing said again, nothing is kept beside the LUT")
        try:
            e.set_color_management("aces2")
            c.expect(False, "an unknown mode is refused")
        except EngineError as err:
            c.expect(True, f"an unknown mode is refused ({err})")

        print("== a show's look: an adjustment layer's")
        adj = e.add_generated("adjustment", rate=RATE)
        v2 = e.add_track(seq, "video", "V2")
        layer = e.edit_source("overwrite", seq, adj, ["V1"], 0, 24 * F, 0, patch={"V1": v2})["placed"][0]["item"]
        try:
            e.set_correction(layer, {"look": name})
            c.expect(False, "a look that is only in a clip's library is refused on an adjustment layer")
        except EngineError as err:
            c.expect(True, f"a look that is only in a clip's library is refused on an adjustment layer ({err})")
        show = e.import_lut(lut_file, takes="rec709", gives="rec709")
        got = e.set_correction(layer, {"look": show})
        c.expect(got["luts"] == [show] and got["lut_purposes"] == {show: {"takes": "rec709", "gives": "rec709"}}, f"copied into the project's own library, it is the layer's to choose ({got['luts']})")
        worst = float(np.abs(canvas(FRAMES["A"]) - (1 - np.clip(plain, 0, 1)))[RAMP].max())
        c.expect(worst < 0.01, f"the layer's look is done to what is below it (worst {worst:.4f})")
        after = canvas(FRAMES["H"])
        c.expect(np.array_equal(after, h), "and to nothing past its end")
        e.undo()
        c.expect(np.array_equal(canvas(FRAMES["A"]), plain), "undone, A is as it was")

        print("== a viewing LUT: on the monitors alone")
        import tkinter
        from m8_titles_check import capture
        if sys.platform == "darwin":
            # A view showing through a viewer, its picture read back from its surface.
            from check_media import MacWindows
            root = MacWindows(e, "m8 color check")
            window = root.monitor(root.add(*CANVAS), "record")
        else:
            root = tkinter.Tk()
            root.title("m8 color check")
            frame = tkinter.Frame(root, width=CANVAS[0], height=CANVAS[1], background="")
            frame.pack()
            root.update()
            window = frame.winfo_id()
            e.show_in(window, monitor="record")
        t0 = time.time()
        while time.time() - t0 < 5 and e.status().viewer.window != window:
            root.update()
            time.sleep(0.02)

        def shown():
            held = canvas(FRAMES["A"])
            for _ in range(15):
                root.update()
                time.sleep(0.02)
            return capture(window), held

        try:
            bare, _ = shown()
            got = e.set_viewing_lut(show)["viewing_lut"]
            c.expect(got["name"] == show and got["on"] and got["luts"] == [show] and not got["problem"], f"the project's viewing LUT is set ({got['name']}, on {got['on']})")
            seen, held = shown()
            off = float(np.abs(seen - (1 - bare))[RAMP].max())
            c.expect(off < 0.02 and np.array_equal(held, plain), f"the monitor shows the picture through it (off by {off:.4f}); the canvas is as it was")
            j = finished(e.render(seq, "ProRes 422 HQ", 0, 24))
            diff = np.abs(frames_y(j.path, probe(j.path)["video"], [FRAMES["A"]])[FRAMES["A"]] - (16 + 219 * luma(plain)))[RAMP]
            c.expect(j.state == "done" and diff.mean() < 0.5, f"a render has none of it (mean error {diff.mean():.2f} codes)")
            e.set_preference("color.viewing_lut_off", True)
            seen, _ = shown()
            c.expect(float(np.abs(seen - bare).max()) < 0.01 and not e.color_management()["viewing_lut"]["on"], "turned off on this machine, the monitor shows the picture bare; it is still the project's")
            e.set_preference("color.viewing_lut_off", remove=True)
            seen, _ = shown()
            c.expect(float(np.abs(seen - (1 - bare))[RAMP].max()) < 0.02, "and on again")
            e.set_color_management("aces")
            e.set_preference("color.viewing_lut_off", True)
            aces_bare, held = shown()
            e.set_preference("color.viewing_lut_off", remove=True)
            seen, _ = shown()
            off = float(np.abs(seen - (1 - aces_bare))[RAMP].max())
            c.expect(off < 0.02, f"in ACES, one made for Rec. 709 comes after the output transform (off by {off:.4f})")
            e.set_lut_purpose(show, takes="acescct", gives="rec709")
            seen, _ = shown()
            off = float(np.abs(seen - (1 - np.clip(held, 0, 1)))[RAMP].max())
            c.expect(off < 0.02, f"said to be made for ACEScct, it takes the place of the output transform (off by {off:.4f})")
            e.undo()
            seen, _ = shown()
            why = e.color_management()["viewing_lut"]["problem"]
            c.expect(float(np.abs(seen - bare).max()) < 0.01 and why and "ACEScct" in why, f"with ACES off again it cannot be used, and that is said ({why})")
            e.set_lut_purpose(show, takes="rec709", gives="rec709")
            e.undo()
            seen, _ = shown()
            c.expect(e.color_management()["viewing_lut"]["name"] is None and float(np.abs(seen - bare).max()) < 0.01, "undone, the project has no viewing LUT")
            try:
                e.set_viewing_lut("none.cube")
                c.expect(False, "a viewing LUT not in the project's library is refused")
            except EngineError as err:
                c.expect(True, f"a viewing LUT not in the project's library is refused ({err})")
        finally:
            e.set_preference("color.viewing_lut_off", remove=True)
            if sys.platform != "darwin":  # (there, destroy() lets go)
                e.show_in(0, monitor="record")
            root.destroy()

        print("== refused")
        for bad, args in (("an unknown space", (clips["A"], "rec601-ish")), ("a LUT not in the library", (clips["A"], "lut:none.cube")),
                          ("a path for a LUT's name", (clips["A"], "lut:../invert.cube"))):
            try:
                e.set_clip_colour(*args)
                c.expect(False, f"{bad} is refused")
            except EngineError as err:
                c.expect(True, f"{bad} is refused ({err})")
        title = e.add_title("T")
        try:
            e.set_clip_colour(title, "rec709")
            c.expect(False, "a title clip is refused")
        except EngineError as err:
            c.expect(True, f"a title clip is refused ({err})")

        print("== speed")
        t0 = time.perf_counter()
        e.set_clip_colour(clips["S"], "slog3-sgamut3")
        first = (time.perf_counter() - t0) * 1000
        e.set_clip_colour(clips["S"], "auto")
        t0 = time.perf_counter()
        e.set_clip_colour(clips["S"], "slog3-sgamut3")
        baked = (time.perf_counter() - t0) * 1000
        c.expect(first < 60 and baked < 30, f"setting a color answers in {first:.0f} ms with its LUT baked, {baked:.0f} ms once baked")
    finally:
        e.set_output(folder=was[0], takeover=was[1])
        e.close_project()
    print(f"m8 color check: {'PASS' if not c.fails else 'FAIL'} ({len(c.fails)} failed)")
    return 1 if c.fails else 0


if __name__ == "__main__":
    sys.exit(main())
