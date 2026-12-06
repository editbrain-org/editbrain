"""HDR sequences: a sequence composited and rendered as Rec. 2100 PQ or HLG, checked by
measurement alone (no HDR screen is looked at).

    .venv/bin/python python/hdr_check.py --dir /tmp/hdr

Two test pictures made here with FFmpeg and ingested into a fresh library: A, tagged
Rec. 709 (colors above, a neutral ramp black to white below), and P, a 10-bit neutral
ramp over the whole of PQ's range, tagged Rec. 2100 PQ. A 640x360 sequence plays A then
P, and the engine's own canvas is read:
- A sequence is Rec. 709 until set otherwise; its color is set, read back, undone and
  redone; an unknown color is refused.
- As PQ: P is as recorded (PQ into PQ goes through no LUT). A's black is black, its
  white reference white (203 cd/m², 58.07% of PQ), its ramp neutral and rising.
- As HLG: A's white is HLG's reference white (75%); P's 203 cd/m² is 75% too, and
  its 1000 cd/m² the top of HLG.
- Back to Rec. 709, A is as it was to the bit.
- Renders of the PQ sequence: ProRes 422 HQ is tagged BT.2020 PQ and holds the canvas's
  values; 10-bit H.265 is tagged the same and carries a mastering display; DNxHR HQX
  of the HLG sequence is tagged HLG. 8-bit H.264 is tagged Rec. 709 and is the picture
  tone mapped, as the monitors show it: A's white near 90%, P rising to white at
  1000 cd/m².
"""

import argparse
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
import check_media as CM  # noqa: E402
from editbrain.client import Engine, EngineError, test_media  # noqa: E402
from m7c_output_picture_check import frames_y, probe  # noqa: E402
from m8_colour_check import Check, make  # noqa: E402

LIBRARIES = test_media("hdr")
FLICKS = 705_600_000
RATE = (24, 1)
F = FLICKS // 24
CANVAS = (640, 360)
RAMP = slice(200, 340)
FRAMES = {"A": 10, "P": 34}
PQ = {"color_primaries": "bt2020", "color_trc": "smpte2084", "colorspace": "bt2020nc"}
HLG = {"color_primaries": "bt2020", "color_trc": "arib-std-b67", "colorspace": "bt2020nc"}
REC709 = {"color_primaries": "bt709", "color_trc": "bt709", "colorspace": "bt709"}


def pq(nits):
    """PQ's signal (0 to 1) for light of `nits` cd/m²."""
    p = (np.asarray(nits, float) / 10000) ** 0.1593017578125
    return ((0.8359375 + 18.8515625 * p) / (1 + 18.6875 * p)) ** 78.84375


def make_pq(path):
    """A neutral ramp over all of PQ, 10-bit codes 64 to 940 across, stored as ProRes."""
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "nullsrc=s=640x360:r=24", "-t", "2",
                    "-vf", "format=yuv422p10le,geq=lum='64+X*876/W':cb=512:cr=512,setparams=range=tv:" + ":".join(f"{k}={v}" for k, v in PQ.items()),
                    "-c:v", "prores_ks", "-profile:v", "3", "-pix_fmt", "yuv422p10le",
                    "-color_primaries", PQ["color_primaries"], "-color_trc", PQ["color_trc"], "-colorspace", PQ["colorspace"], path], check=True)


def tags(v):
    return {"color_primaries": v.get("color_primaries"), "color_trc": v.get("color_transfer"), "colorspace": v.get("color_space")}


def side_data(path):
    """The names of the side data on the file's first picture frame."""
    out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-read_intervals", "%+#1", "-show_frames", "-of", "json", path],
                         capture_output=True, text=True, check=True).stdout
    frames = json.loads(out).get("frames", [])
    return [s.get("side_data_type", "") for s in (frames[0].get("side_data_list", []) if frames else [])]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--socket")
    a = ap.parse_args()
    c = Check()
    e = Engine(a.socket)
    os.makedirs(a.dir, exist_ok=True)
    srcs = {"A": os.path.join(a.dir, "A709.mov"), "P": os.path.join(a.dir, "Ppq.mov")}
    if not os.path.isfile(srcs["A"]):
        make(srcs["A"], REC709)
    if not os.path.isfile(srcs["P"]):
        make_pq(srcs["P"])
    out = os.path.join(a.dir, "renders")
    shutil.rmtree(out, ignore_errors=True)
    os.makedirs(out)
    st = e.status()
    was = CM.output_was(st)
    library = fresh_library(LIBRARIES)
    try:
        keys = {}
        for name in ("A", "P"):
            jobs = e.ingest(library, [srcs[name]])
            t0 = time.time()
            while time.time() - t0 < 300:
                j = next((j for j in e.status().ingest if j.library == jobs[0]["library"] and j.job == jobs[0]["job"]), None)
                if j and j.state in ("done", "rejected", "failed"):
                    break
                time.sleep(0.2)
            keys[name] = j.key
            c.expect(j.state == "done", f"{name} ingested ({j.state}: {j.note})")
        e.close_project()
        path = os.path.join(a.dir, "hdr.ebp")
        for ext in ("", "-wal", "-shm"):
            if os.path.exists(path + ext):
                os.remove(path + ext)
        shutil.rmtree(os.path.splitext(path)[0] + " Bins", ignore_errors=True)
        e.open_project(path)
        clips = {n: e.add_clip(n, keys[n]) for n in ("A", "P")}
        c.expect(e.clip_colour(clips["P"])["detected"] == "rec2100-pq", f"P is PQ by its tags ({e.clip_colour(clips['P'])['detected']})")
        seq = e.add_sequence("hdr", RATE, size=CANVAS)
        e.add_track(seq, "video", "V1")
        for i, n in enumerate("AP"):
            e.edit_source("overwrite", seq, clips[n], ["V1"], 0, 24 * F, i * 24 * F)
        e.play_sequence(seq, size=CANVAS)

        def canvas(frame):
            e.seek_frame(frame + 1)
            e.seek_frame(frame)
            t0 = time.time()
            while time.time() - t0 < 5 and e.status().pacer.shown_frame != frame:
                time.sleep(0.01)
            time.sleep(0.05)
            px = np.frombuffer(e.read_pixels(0, 0, *CANVAS, originals=True), np.float32).reshape(CANVAS[1], CANVAS[0], 4)
            return px[..., :3].copy()

        def ramp(pic):
            return pic[RAMP].mean(axis=0)

        # Where along the ramps a value is: A's runs black to white, P's over PQ's 0 to 1.
        xs = (np.arange(CANVAS[0]) + 0.5) / CANVAS[0]
        at = lambda v: int(np.clip(round(v * CANVAS[0] - 0.5), 0, CANVAS[0] - 1))  # noqa: E731

        print("== the sequence's color")
        c.expect(e.sequence_format(seq)["color"] == "rec709", "a sequence is Rec. 709 until set otherwise")
        plain = {n: canvas(FRAMES[n]) for n in FRAMES}
        e.set_sequence_format(seq, color="rec2100-pq")
        c.expect(e.sequence_format(seq)["color"] == "rec2100-pq", "set to PQ, it says so")
        e.undo()
        c.expect(e.sequence_format(seq)["color"] == "rec709", "undone, Rec. 709 again")
        e.redo()
        c.expect(e.sequence_format(seq)["color"] == "rec2100-pq", "redone, PQ")
        try:
            e.set_sequence_format(seq, color="rec2020-ish")
            c.expect(False, "an unknown color is refused")
        except EngineError as err:
            c.expect(True, f"an unknown color is refused ({err})")

        print("== composited as PQ")
        p = ramp(canvas(FRAMES["P"]))
        worst = float(np.abs(p[8:-8] - xs[8:-8, None]).max())
        c.expect(worst < 0.008, f"P is as recorded: its ramp is PQ's own values (worst {worst:.4f})")
        a_pq = ramp(canvas(FRAMES["A"]))
        neutral = float(np.abs(a_pq - a_pq.mean(axis=1, keepdims=True)).max())
        rising = bool(np.all(np.diff(a_pq[::16, 1]) > 0))
        c.expect(neutral < 0.004 and rising, f"A's ramp stays neutral (worst {neutral:.4f}) and rising")
        black, white = float(a_pq[1, 1]), float(a_pq[-2, 1])
        c.expect(black < 0.01, f"A's black is black ({black:.4f} of PQ)")
        c.expect(abs(white - pq(203)) < 0.006, f"A's white is reference white, 203 cd/m² ({white:.4f} of PQ, {pq(203):.4f} wanted)")
        mid = float(a_pq[at(0.5), 1])
        c.expect(pq(30) < mid < pq(50), f"A's mid gray is some 40 cd/m² ({mid:.4f} of PQ)")

        print("== composited as HLG")
        e.set_sequence_format(seq, color="rec2100-hlg")
        a_hlg = ramp(canvas(FRAMES["A"]))
        white = float(a_hlg[-2, 1])
        c.expect(abs(white - 0.75) < 0.006 and float(a_hlg[1, 1]) < 0.01, f"A's white is HLG's reference white ({white:.4f}, 0.75 wanted), its black black")
        p_hlg = ramp(canvas(FRAMES["P"]))
        ref, peak = float(p_hlg[at(pq(203)), 1]), float(p_hlg[at(pq(1000)), 1])
        c.expect(abs(ref - 0.75) < 0.012, f"P's 203 cd/m² is HLG's 75% ({ref:.4f})")
        c.expect(abs(peak - 1.0) < 0.012, f"P's 1000 cd/m² is the top of HLG ({peak:.4f})")
        c.expect(bool(np.all(np.diff(p_hlg[8:at(pq(1000)):16, 1]) > 0)), "and it rises between")

        print("== back to Rec. 709")
        e.set_sequence_format(seq, color="rec709")
        back = canvas(FRAMES["A"])
        c.expect(np.array_equal(back, plain["A"]), f"A is as it was to the bit (worst {np.abs(back - plain['A']).max():.2g})")

        print("== renders")
        e.set_output(folder=out, takeover=True)

        def render(preset):
            job = e.render(seq, preset)
            t0 = time.time()
            j = None
            while time.time() - t0 < 180:
                j = next((r for r in e.status().renders if r.id == job), None)
                if j and j.state in ("done", "failed", "cancelled"):
                    break
                time.sleep(0.05)
            c.expect(j is not None and j.state == "done", f"{preset} renders ({j.state if j else 'no job'}: {j.note if j else ''})")
            return j.path if j is not None and j.state == "done" else None

        e.set_sequence_format(seq, color="rec2100-pq")
        f = render("ProRes 422 HQ")
        if f:
            v = probe(f)["video"]
            c.expect(tags(v) == PQ, f"ProRes 422 HQ of the PQ sequence is tagged BT.2020 PQ ({tags(v)})")
            got = frames_y(f, v, list(FRAMES.values()))
            for n, want in (("A", a_pq), ("P", p)):
                err = float(np.abs(got[FRAMES[n]][RAMP].mean(axis=0) - (16 + 219 * want[:, 1]))[8:-8].mean())
                c.expect(err < 0.6, f"{n}: its luma is the canvas's PQ values (mean error {err:.2f} of 8-bit codes)")
        f = render("H.265 10-bit")
        if f:
            v = probe(f)["video"]
            sd = side_data(f)
            c.expect(tags(v) == PQ and v["pix_fmt"] == "yuv420p10le", f"10-bit H.265 is tagged BT.2020 PQ ({tags(v)}, {v['pix_fmt']})")
            c.expect(any("Mastering display" in s for s in sd), f"and carries a mastering display ({sd})")
        f = render("H.264")
        if f:
            v = probe(f)["video"]
            c.expect(tags(v) == REC709, f"8-bit H.264 of the PQ sequence is tagged Rec. 709 ({tags(v)})")
            got = frames_y(f, v, list(FRAMES.values()))
            ya = (got[FRAMES["A"]][RAMP].mean(axis=0) - 16) / 219
            yp = (got[FRAMES["P"]][RAMP].mean(axis=0) - 16) / 219
            c.expect(ya[1] < 0.02 and 0.85 < ya[-2] < 0.95, f"tone mapped as the monitors show it: A's black {ya[1]:.3f}, its white {ya[-2]:.3f} (near 90%)")
            c.expect(bool(np.all(np.diff(ya[8:-8:16]) > 0)), "A rises black to white")
            # The view LUT never falls (the engine's own test holds it to that); H.264's
            # coding moves a column of this ramp by a code, so a code is allowed here.
            fall = float(-np.diff(yp).min() * 219)
            steps = [float(yp[at(pq(n))]) for n in (1, 10, 100, 203, 500, 1000)]
            c.expect(fall < 1.5 and all(b > a for a, b in zip(steps, steps[1:])) and steps[-1] > 0.97,
                     f"P rises from 1 cd/m² to white at 1000 ({', '.join(f'{v:.3f}' for v in steps)}), never falling by more than a code ({fall:.1f})")
            c.expect(abs(yp[at(pq(203))] - ya[-2]) < 0.03, f"P's 203 cd/m² shows as A's white does ({yp[at(pq(203))]:.3f}, {ya[-2]:.3f})")
        e.set_sequence_format(seq, color="rec2100-hlg")
        f = render("DNxHR HQX")
        if f:
            v = probe(f)["video"]
            c.expect(tags(v) == HLG, f"DNxHR HQX of the HLG sequence is tagged BT.2020 HLG ({tags(v)})")
            got = frames_y(f, v, [FRAMES["A"]])
            err = float(np.abs(got[FRAMES["A"]][RAMP].mean(axis=0) - (16 + 219 * a_hlg[:, 1]))[8:-8].mean())
            c.expect(err < 0.6, f"its luma is the canvas's HLG values (mean error {err:.2f} of 8-bit codes)")
    finally:
        e.set_output(folder=was[0], takeover=was[1])
        e.close_project()
    print(f"hdr check: {'PASS' if not c.fails else 'FAIL'} ({len(c.fails)} failed)")
    return 1 if c.fails else 0


if __name__ == "__main__":
    sys.exit(main())
