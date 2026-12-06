"""Camera raw at ingest: a raw clip developed by its maker's own tool into the camera's
log and wide gamut, kept as 12-bit CineForm, and played converted like any log clip.

    .venv/bin/python python/raw_check.py --dir /tmp/raw

editbrain ships no raw decoder (docs/media-spec.md): this checks the formats whose tool is
set up on the machine (scripts/raw_setup.sh) and whose sample is in the test media's
raw-samples/excerpts folder (train6.braw, red6.R3D, arri1.mxf: a few frames of each
maker's own sample footage), and says which it left out. For each:
- Ingest is done, saying what developed it and to what; the clip is 12-bit R'G'B'
  CineForm of the tool's frame size, with every frame, the clip's rate and timecode, and
  the raw file as its source.
- The library's first frame is the tool's own development of it (the tool run here,
  apart from ingest), within what CineForm loses: 50 dB or better.
- The clip says the log space it was developed to, and plays converted: its picture is
  not the one it shows when told it is Rec. 709.
- Blackmagic RAW's and ProRes RAW's sound comes with it.
ProRes RAW has no maker's tool: FFmpeg (8 or newer, set up by the same script) decodes its
sensor samples and editbrain develops them, so its frame is checked against the same
arithmetic done here with numpy (proresraw6.mov).
What DaVinci Resolve renders (raw-samples/resolve: six frames each, 1920x1080): its ProRes
4444 is cut where it is; its CineForm R'G'B', in video's range, is made anew spread to
the whole range and is then the ProRes 4444's picture; its DNxHR 444 12-bit, which FFmpeg
decodes to the wrong colors, is rejected, saying what to render instead.
Always: with no tool set up, a raw file is rejected, saying which tool reads it and how
to set it up; a frame rate a tool gives as a decimal is the fraction it stands for.
"""

import argparse
import json
import os
import shutil
import struct
import subprocess
import sys
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
from check_media import fresh_library  # noqa: E402
from editbrain.client import Engine, test_media  # noqa: E402
from m8_colour_check import Check  # noqa: E402
from project_locks_check import start  # noqa: E402

LIBRARIES = test_media("raw")
SAMPLES = test_media("raw-samples/excerpts")
FLICKS = 705_600_000
CANVAS = (640, 360)
# Each format: its sample, the tool it needs (tools.json's name), the space it is developed to.
FORMATS = {
    "Blackmagic RAW": ("train6.braw", "braw_develop", "bmdfilm5-widegamut"),
    "RED R3D": ("red6.R3D", "redline", "log3g10-rwg"),
    "ARRIRAW": ("arri1.mxf", "art_cmd", "logc4-awg4"),
    "ProRes RAW": ("proresraw6.mov", "ffmpeg_raw", "applelog"),
}
RESOLVE = test_media("raw-samples/resolve")
# Rec. 2020's R'G'B' to CIE XYZ (ITU-R BT.2020).
REC2020_XYZ = np.array([[0.6369580, 0.1446169, 0.1688810], [0.2627002, 0.6779981, 0.0593017], [0.0, 0.0280727, 1.0609851]])


def raw_folder():
    from editbrain import runtime
    return os.environ.get("EDITBRAIN_RAW") or os.path.join(runtime.data_home(), "editbrain", "raw")


def tool_frame(name, tools, src, work):
    """The tool's own development of the clip's first frame: (h, w, 3) of 16-bit values."""
    shutil.rmtree(work, ignore_errors=True)
    os.makedirs(work)
    env = dict(os.environ)
    if name == "ProRes RAW":
        return prores_raw_frame(tools["ffmpeg_raw"], src)
    if name == "Blackmagic RAW":
        info = json.loads(subprocess.run([tools["braw_develop"], "--sdk", tools["braw_sdk"], "--info", src], capture_output=True, text=True, check=True).stdout)
        raw = subprocess.run([tools["braw_develop"], "--sdk", tools["braw_sdk"], src, "--count", "1"], capture_output=True, check=True).stdout
        return np.frombuffer(raw, np.uint16).reshape(info["height"], info["width"], 3)
    if name == "RED R3D":
        env["LD_LIBRARY_PATH"] = tools.get("redline_libs", "") + ":" + env.get("LD_LIBRARY_PATH", "")
        # CUDA, else the processor, as ingest asks (REDline's own default crashes as it ends).
        for gpu in ("2", "0"):
            r = subprocess.run([tools["redline"], "--i", src, "--outDir", work, "--o", "f", "--format", "1", "--primaryDev", "--silent", "--gpuPlatform", gpu,
                                "--start", "0", "--frameCount", "1"], env=env, capture_output=True)
            if r.returncode == 0:
                break
        r.check_returncode()
    else:
        env["LD_LIBRARY_PATH"] = tools.get("art_libs", "") + ":" + env.get("LD_LIBRARY_PATH", "")
        subprocess.run([tools["art_cmd"], "process", "--input", src, "--output", os.path.join(work, "%07d.tif"), "--target-colorspace", "AWG4/D65/LogC4", "--start", "0", "--duration", "1"],
                       env=env, cwd=work, capture_output=True, check=True)  # its log (art.log) goes where it is run
    return tiff_frame(os.path.join(work, sorted(f for f in os.listdir(work) if f.endswith(".tif"))[0]))


def prores_raw_frame(ffmpeg, src):
    """A ProRes RAW clip's first frame developed as docs/media-spec.md says, with numpy."""
    take = [ffmpeg, "-v", "error", "-i", src, "-map", "0:v:0", "-frames:v", "1", "-f", "rawvideo"]
    head = subprocess.run([*take, "-c", "copy", "-"], capture_output=True, check=True).stdout[:80]
    w, h = struct.unpack(">HH", head[16:20])
    left, right, top, bottom = head[20:24]
    assert left % 2 == 0 and top % 2 == 0, "the picture starts on a red site"
    w, h = w - left - right, h - top - bottom
    white = struct.unpack(">H", head[26:28])[0] + 256
    numbers = struct.unpack(">12f", head[28:76])
    s = np.frombuffer(subprocess.run([*take, "-pix_fmt", "bayer_rggb16le", "-"], capture_output=True, check=True).stdout, "<u2").reshape(h, w)
    s = (s.astype(np.float64) - 256) / (white - 256)
    s[0::2, 0::2] *= numbers[0]
    s[1::2, 1::2] *= numbers[1]
    pad = np.pad(np.minimum(s, 1.0), 2, mode="reflect")

    def at(dx, dy):
        return pad[2 + dy:2 + dy + h, 2 + dx:2 + dx + w]

    c = at(0, 0)
    h1, v1 = at(-1, 0) + at(1, 0), at(0, -1) + at(0, 1)
    h2, v2 = at(-2, 0) + at(2, 0), at(0, -2) + at(0, 2)
    diag = at(-1, -1) + at(1, -1) + at(-1, 1) + at(1, 1)
    green = (4 * c + 2 * (h1 + v1) - (h2 + v2)) / 8
    other = (6 * c + 2 * diag - 1.5 * (h2 + v2)) / 8
    beside = (5 * c + 4 * h1 - diag - h2 + 0.5 * v2) / 8
    above = (5 * c + 4 * v1 - diag - v2 + 0.5 * h2) / 8
    rgb = np.empty((h, w, 3))
    for (y, x), (r, g, b) in {(0, 0): (c, green, other), (0, 1): (beside, c, above), (1, 0): (above, c, beside), (1, 1): (other, green, c)}.items():
        for k, plane in enumerate((r, g, b)):
            rgb[y::2, x::2, k] = plane[y::2, x::2]
    light = rgb @ (np.linalg.inv(REC2020_XYZ) @ np.array(numbers[2:11]).reshape(3, 3) * numbers[11]).T
    # Apple Log (Apple's white paper, 2023).
    code = np.where(light >= 0.01, 0.08550479 * np.log2(np.maximum(light, 0.01) + 0.00964052) + 0.69336945, 47.28711236 * np.square(np.maximum(light, -0.05641088) + 0.05641088))
    return (np.clip(code, 0, 1) * 65535 + 0.5).astype(np.uint16)


def tiff_frame(path):
    """An uncompressed 16-bit RGB TIFF of one strip, as the raw tools write one (FFmpeg
    does not read ARRI's): (h, w, 3) of 16-bit values."""
    import struct
    with open(path, "rb") as f:
        data = f.read()
    e = "<" if data[:2] == b"II" else ">"
    (at,) = struct.unpack(e + "I", data[4:8])
    (n,) = struct.unpack(e + "H", data[at:at + 2])
    tags = {}
    for i in range(n):
        tag, kind, count = struct.unpack(e + "HHI", data[at + 2 + 12 * i:at + 10 + 12 * i])
        if count == 1:
            tags[tag] = struct.unpack(e + ("H" if kind == 3 else "I"), data[at + 10 + 12 * i:at + 10 + 12 * i + (2 if kind == 3 else 4)])[0]
    w, h, samples = tags[256], tags[257], tags.get(277, 3)
    assert tags.get(259, 1) == 1 and 273 in tags, f"{path}: not one uncompressed strip"
    px = np.frombuffer(data, np.dtype(e + "u2"), w * h * samples, tags[273]).reshape(h, w, samples)
    return px[..., :3].astype(np.uint16)


def file_frame(path):
    """A picture file's first frame as (h, w, 3) of 16-bit values, as FFmpeg decodes it."""
    size = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height", "-of", "csv=p=0", path],
                          capture_output=True, text=True, check=True).stdout.split()[0].split(",")  # the first line: a newer ffprobe says the size again for the frames' side data
    w, h = int(size[0]), int(size[1])
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", path, "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "rgb48le", "-"], capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.uint16).reshape(h, w, 3)


def wait_ingest(e, library, srcs, secs=600):
    jobs = e.ingest(library, srcs)
    t0 = time.time()
    while time.time() - t0 < secs:
        rows = [next((j for j in e.status().ingest if j.library == job["library"] and j.job == job["job"]), None) for job in jobs]
        if all(r is not None and r.state in ("done", "rejected", "failed") for r in rows):
            return rows
        time.sleep(0.2)
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--socket")
    a = ap.parse_args()
    c = Check()
    e = Engine(a.socket)
    os.makedirs(a.dir, exist_ok=True)
    try:
        tools = json.load(open(os.path.join(raw_folder(), "tools.json"), encoding="utf-8"))
    except (OSError, ValueError):
        tools = {}
    there = {}
    for name, (sample, tool, _) in FORMATS.items():
        src = os.path.join(SAMPLES, sample)
        if not os.path.isfile(src):
            print(f"  left out: {name} (no {sample} in {SAMPLES})")
        elif not os.path.exists(tools.get(tool, "")):
            print(f"  left out: {name} (its tool is not set up: scripts/raw_setup.sh)")
        else:
            there[name] = src
    library = fresh_library(LIBRARIES)
    resolve = {n: os.path.join(RESOLVE, f"resolve_{n}.mov") for n in ("prores4444", "cineform", "dnxhr444")}
    if not all(os.path.isfile(f) for f in resolve.values()):
        print(f"  left out: what DaVinci Resolve renders (no samples in {RESOLVE})")
        resolve = {}
    try:
        if there or resolve:
            e.close_project()
            path = os.path.join(a.dir, "raw.ebp")
            for ext in ("", "-wal", "-shm"):
                if os.path.exists(path + ext):
                    os.remove(path + ext)
            shutil.rmtree(os.path.splitext(path)[0] + " Bins", ignore_errors=True)
            e.open_project(path)
        for name, src in there.items():
            sample, _, space = FORMATS[name]
            print(f"== {name}")
            t0 = time.time()
            j = wait_ingest(e, library, [src])[0]
            c.expect(j.state == "done", f"ingested in {time.time() - t0:.0f} s ({j.state}: {j.note})")
            if j.state != "done":
                continue
            c.expect(f"{name} developed by" in j.note and "kept as 12-bit CineForm" in j.note, "its note says what developed it, to what, and what it is kept as")
            want = tool_frame(name, tools, src, os.path.join(a.dir, "tool"))
            m = e.media_info(j.key)
            h, w = want.shape[:2]
            c.expect((m.width, m.height, m.pix_fmt) == (w, h, "gbrp12le"), f"12-bit R'G'B' at the tool's frame size ({m.width}x{m.height} {m.pix_fmt}; the tool's {w}x{h})")
            frames = {"train6.braw": 6, "red6.R3D": 6, "arri1.mxf": 1, "proresraw6.mov": 6}[sample]
            c.expect(m.frames == frames and len(m.timecode) == 11 and m.timecode != "00:00:00:00", f"every frame ({m.frames} of {frames}), its timecode the clip's ({m.timecode})")
            c.expect(os.path.realpath(m.source) == os.path.realpath(src) and os.path.realpath(m.path).startswith(os.path.realpath(library)),
                     "its source is the raw file, its picture in the library")
            got = file_frame(m.path)
            err = (got.astype(np.float64) - want.astype(np.float64)) / 65535
            psnr = -10 * np.log10(max(float((err ** 2).mean()), 1e-12))
            c.expect(got.shape == want.shape and psnr >= 50, f"its first frame is the tool's own development of it ({psnr:.1f} dB)")
            left = [f for f in os.listdir(os.path.join(library, "media")) if ".dev" in f or f.endswith(".part")]
            c.expect(not left, f"nothing of the develop is left in the library ({left})")
            if name in ("Blackmagic RAW", "ProRes RAW"):
                tracks = 2 if name == "Blackmagic RAW" else 4
                c.expect(m.audio_tracks == tracks, f"its sound comes with it ({m.audio_tracks} tracks of {tracks})")
            clip = e.add_clip(name, j.key)
            info = e.clip_colour(clip)
            c.expect(info["detected"] == space and info["plays"] == space, f"it says the log it was developed to ({info['detected']})")
            seq = e.add_sequence(name, (m.rate_num, m.rate_den), size=CANVAS)
            e.add_track(seq, "video", "V1")
            e.edit_source("overwrite", seq, clip, ["V1"], 0, FLICKS * m.rate_den // m.rate_num, 0)
            e.play_sequence(seq, size=CANVAS)

            def canvas():
                e.seek_frame(0)
                time.sleep(0.3)
                px = np.frombuffer(e.read_pixels(0, 0, *CANVAS, originals=True), np.float32).reshape(CANVAS[1], CANVAS[0], 4)
                return px[..., :3].copy()

            converted = canvas()
            e.set_clip_colour(clip, "rec709")
            as_log = canvas()
            e.set_clip_colour(clip, "auto")
            diff = float(np.abs(converted - as_log).mean())
            c.expect(0.01 < float(converted.mean()) < 0.9 and diff > 0.01, f"it plays converted from its log (mean {converted.mean():.3f}; {diff:.3f} from the log picture shown as it is)")
        if resolve:
            print("== rendered by DaVinci Resolve")
            done = {n: wait_ingest(e, library, [f])[0] for n, f in resolve.items()}
            j = done["prores4444"]
            c.expect(j.state == "done" and "in place" in j.note, f"its ProRes 4444 is cut where it is ({j.state}: {j.note})")
            j = done["dnxhr444"]
            c.expect(j.state == "rejected" and "DNxHR 444" in j.note and "ProRes 4444" in j.note, f"its DNxHR 444 12-bit is rejected, saying what to render instead ({j.state}: {j.note})")
            j = done["cineform"]
            c.expect(j.state == "done" and "video's range" in j.note, f"its CineForm R'G'B' is made anew, the note saying its range was spread ({j.state}: {j.note})")
            if j.state == "done" and done["prores4444"].state == "done":
                m = e.media_info(j.key)
                c.expect(m.pix_fmt == "gbrp12le" and os.path.realpath(m.path).startswith(os.path.realpath(library)), f"kept as 12-bit R'G'B' in the library ({m.pix_fmt})")
                got, want = file_frame(m.path), file_frame(resolve["prores4444"])
                err = (got.astype(np.float64) - want.astype(np.float64)) / 65535
                psnr = -10 * np.log10(max(float((err ** 2).mean()), 1e-12))
                as_it_was = (file_frame(resolve["cineform"]).astype(np.float64) - want.astype(np.float64)) / 65535
                c.expect(psnr >= 45, f"its picture is then the ProRes 4444's ({psnr:.1f} dB; read as it was, {-10 * np.log10(float((as_it_was ** 2).mean())):.1f})")
        if there or resolve:
            e.close_project()

        print("== no tool set up")
        empty = os.path.join(a.dir, "no-tools")
        shutil.rmtree(empty, ignore_errors=True)
        os.makedirs(empty)
        fake = os.path.join(a.dir, "A001_C001.braw")
        with open(fake, "wb") as f:
            f.write(b"not a clip")
        was = os.environ.get("EDITBRAIN_RAW")
        os.environ["EDITBRAIN_RAW"] = empty
        try:
            proc, own = start(a.dir, "raw")
        finally:
            if was is None:
                del os.environ["EDITBRAIN_RAW"]
            else:
                os.environ["EDITBRAIN_RAW"] = was
        try:
            j = wait_ingest(own, fresh_library(LIBRARIES) + "-none", [fake], 60)[0]
            c.expect(j.state == "rejected" and "Blackmagic's RAW SDK" in j.note and "raw_setup" in j.note, f"a raw file is rejected, saying which tool reads it and how to set it up ({j.state}: {j.note})")
            sample = os.path.join(SAMPLES, FORMATS["ProRes RAW"][0])
            if os.path.isfile(sample):
                j = wait_ingest(own, fresh_library(LIBRARIES) + "-none", [sample], 60)[0]
                c.expect(j.state == "rejected" and "FFmpeg 8 or newer" in j.note and "raw_setup" in j.note, f"so is ProRes RAW, saying which FFmpeg decodes it ({j.state}: {j.note})")
        finally:
            proc.terminate()
    finally:
        try:
            e.close_project()
        except Exception:  # noqa: BLE001
            pass
    print(f"raw check: {'PASS' if not c.fails else 'FAIL'} ({len(c.fails)} failed; {len(there)} of {len(FORMATS)} formats checked)")
    return 1 if c.fails else 0


if __name__ == "__main__":
    sys.exit(main())
