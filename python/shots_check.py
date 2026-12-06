"""Shots sent out to a compositing app and brought back (docs/shots.md).

    .venv/bin/python python/shots_check.py --dir /tmp/shots

A clip whose every frame is one gray, lighter by the frame (so a picture says which
frame it is), cut into a sequence from its frame 40 for 24 frames. The check plays the
compositing app's part: it reads the plate and writes a result, every gray turned over.
- Sent with 8 frames of handles: the plate is 40 frames, the clip's own frames 32 to 71,
  copied (each decodes to the gray the clip's frame has); shot.json says so; a Nuke
  script and a Fusion composition name the plate and the result; GetShots says "out".
- A result written: "back". Taken: its clip is in the bin given, the item plays it, and
  every frame of the cut shows the turned-over gray of the frame that was there; "in".
- Trimmed out into the tail handle, the result's handle frames show; trimmed past them,
  refused as any clip's end is.
- Back to the original and to the version again; undo and redo.
- A second and a third version go where the first is and are one stack there, named
  for the shot, the newest on top, in the stack's place.
- Sent near the clip's start, the head handle is what there is.
- With no bin given, a first version goes in the bin its original clip is in.
- Refused: a sound item, a result of another length, a version that is not there, a bin
  that is not one.
"""

import argparse
import glob
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
from check_media import fresh_library  # noqa: E402
from editbrain.client import Engine, EngineError, test_media  # noqa: E402
from m7c_output_picture_check import luma  # noqa: E402
from m8_colour_check import Check  # noqa: E402

LIBRARIES = test_media("shots")
FLICKS = 705_600_000
F = FLICKS // 24
CANVAS = (640, 360)
FRAMES, IN, LEN, HANDLES = 96, 40, 24, 8


def gray(k):
    """Frame k's luma code in the clip, and turned over as the check's result has it."""
    return 40 + 2 * k


def over(code):
    return 275 - code


def codes(path):
    """Each frame's mean luma code, decoded as stored."""
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", path, "-vf", "scale=16:16", "-f", "rawvideo", "-pix_fmt", "yuv422p", "-"], capture_output=True, check=True).stdout
    # Each frame its luma plane (256 bytes) then its two color planes (128 each).
    return [float(v) for v in np.frombuffer(raw, np.uint8).reshape(-1, 512)[:, :256].mean(axis=1)]


def nuke_program():
    """Nuke, where it is installed: $EDITBRAIN_NUKE, else the newest Nuke<version> folder
    in the places its installer offers."""
    given = os.environ.get("EDITBRAIN_NUKE")
    if given:
        return given if os.path.isfile(given) else None
    found = sorted(p for top in (os.path.expanduser("~"), "/usr/local", "/opt") for p in glob.glob(os.path.join(top, "Nuke[0-9]*", "Nuke[0-9]*.[0-9]*")) if os.access(p, os.X_OK) and os.path.isfile(p))
    return found[-1] if found else None


NUKE_RUNS = {}


def nuke_that_runs():
    """Nuke where it is installed and starts: without a license for this machine it ends
    at once, and the check says so and goes on as on a machine without Nuke."""
    program = nuke_program()
    if program and program not in NUKE_RUNS:
        probe = os.path.join(tempfile.gettempdir(), f"editbrain_nuke_runs_{os.getpid()}.py")
        with open(probe, "w") as f:
            f.write("print('NUKE RUNS')\n")
        try:
            said = subprocess.run([program, "-i", "-t", probe], capture_output=True, text=True, timeout=300).stdout
        finally:
            os.remove(probe)
        NUKE_RUNS[program] = "NUKE RUNS" in said
        if not NUKE_RUNS[program]:
            why = next((line.strip() for line in said.splitlines() if line.startswith("nuke :")), said.strip()[-200:])
            print(f"  (Nuke is here but does not start: {why})")
    return program if program and NUKE_RUNS[program] else None


def fusion_program():
    """Fusion Studio, where it is installed: $EDITBRAIN_FUSION, else the newest Fusion<version>
    folder its installer makes."""
    given = os.environ.get("EDITBRAIN_FUSION")
    if given:
        return given if os.path.isfile(given) else None
    found = sorted(p for p in glob.glob("/opt/BlackmagicDesign/Fusion[0-9]*/Fusion") if os.access(p, os.X_OK) and os.path.isfile(p))
    return found[-1] if found else None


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
    path = os.path.join(a.dir, "shots.ebp")
    for ext in ("", "-wal", "-shm"):
        if os.path.exists(path + ext):
            os.remove(path + ext)
    shutil.rmtree(os.path.splitext(path)[0] + " Bins", ignore_errors=True)
    e.open_project(path)
    clip = e.add_clip("grays", j.key)
    dailies = e.add_object("editbrain.bin", {"editbrain.name": "Dailies", "editbrain.contents": [clip]})
    work = e.add_object("editbrain.bin", {"editbrain.name": "Work", "editbrain.contents": []})
    seq = e.add_sequence("shots", (24, 1), size=CANVAS)
    v1 = e.add_track(seq, "video", "V1")
    a1 = e.add_track(seq, "audio", "A1")
    lead = e.edit_source("overwrite", seq, clip, ["V1"], 0, 12 * F, 0)["placed"][0]["item"]
    item = e.edit_source("overwrite", seq, clip, ["V1"], IN * F, LEN * F, 12 * F)["placed"][0]["item"]
    e.set_monitor("record")
    e.play_sequence(seq, size=CANVAS)

    def shown(frame):
        """The luma code the monitor shows at a frame of the sequence."""
        e.seek_frame(frame + 1 if frame else 1)
        e.seek_frame(frame)
        t0 = time.time()
        while time.time() - t0 < 5 and e.status().pacer.shown_frame != frame:
            time.sleep(0.01)
        time.sleep(0.05)
        px = np.frombuffer(e.read_pixels(0, 0, *CANVAS, originals=True), np.float32).reshape(CANVAS[1], CANVAS[0], 4)
        return 16 + 219 * float(luma(px[..., :3]).mean())

    def row(of=None):
        return next(s for s in e.shots(seq)["shots"] if s["item"] == (of or item))

    def until(state, secs=60, of=None):
        t0 = time.time()
        while time.time() - t0 < secs:
            r = row(of)
            if r["state"] == state or r["state"] == "failed":
                return r
            time.sleep(0.1)
        return row(of)

    def cut_is(want, what, frames=(0, 1, 11, 23)):
        got = [(k, shown(12 + k)) for k in frames]
        ok = all(abs(v - want(IN + k)) < 1.5 for k, v in got)
        c.expect(ok, f"{what}: " + ", ".join(f"frame {k} shows {v:.1f} (the clip's frame {IN + k}: {want(IN + k)})" for k, v in got))

    try:
        print("== sent out")
        cut_is(gray, "the cut shows the clip's own frames")
        version = e.project()["version"]
        r = e.send_shot(item, target="nuke", folder=out, name="sh010")
        c.expect(e.project()["version"] == version + 1, "sending is one undo step")
        r = until("out")
        c.expect(r["state"] == "out" and (r["frames"], r["head"], r["tail"], r["first"]) == (LEN + 2 * HANDLES, HANDLES, HANDLES, 1001), f"the shot is out: {r['frames']} frames, handles {r['head']} and {r['tail']}, from {r['first']} ({r['state']} {r['problem']})")
        plate = r["plate"]
        got = codes(plate) if os.path.isfile(plate) else []
        # Copied: each frame decodes to exactly what the clip's own frame does.
        want = codes(src)[IN - HANDLES:IN + LEN + HANDLES]
        c.expect(len(got) == len(want) and got == want and all(abs(x - gray(IN - HANDLES + k)) < 2.0 for k, x in enumerate(got)), f"the plate is the clip's frames {IN - HANDLES} to {IN + LEN + HANDLES - 1} ({len(got)} frames, the first {got[:1]}, the last {got[-1:]})")
        same = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=codec_name,profile,pix_fmt:stream_tags=timecode", "-of", "json", plate], capture_output=True, text=True).stdout
        info = json.loads(same)
        c.expect(info["streams"][0]["codec_name"] == "dnxhd" and info["streams"][0]["tags"].get("timecode") == "10:00:01:08", f"copied, not encoded again, its timecode the media's at its first frame ({info['streams'][0]['codec_name']}, {info['streams'][0]['tags']})")
        side = json.load(open(os.path.join(r["folder"], "shot.json")))
        c.expect(side["frames"] == 40 and side["cut"] == [1009, 1032] and side["rate"] == [24, 1] and side["size"] == list(CANVAS) and side["plate"] == plate, f"shot.json says what it is ({ {k: side[k] for k in ('frames', 'cut', 'rate', 'size')} })")
        # The script names its files with forward slashes, as Nuke takes them on every system.
        nk = open(r["script"]).read()
        c.expect(r["script"].endswith("sh010.nk") and plate.replace("\\", "/") in nk and side["result"].replace("\\", "/") in nk and "first_frame 1001" in nk and "last_frame 1040" in nk
                 and 'mov64_codec appr' in nk and 'mov_prores_codec_profile "ProRes 4:2:2 HQ 10-bit"' in nk and 'mov64_ycbcr_matrix_type "Rec 709"' in nk, "the Nuke script reads the plate and writes the result, frames 1001 to 1040")
        c.expect(nk.count("beforeRender") == 1 and "nuke.scriptSaveToTemp(" in nk and "+ '.nk')" in nk and r["folder"].replace("\\", "/") + "/result" not in nk.split("beforeRender")[1].split("name Result")[0],
                 "its Write copies the script beside the result as a render starts, reading the result's place from itself")
        # Fusion reads no movies: sent for it, the shot goes as an OpenEXR sequence whatever
        # the preference says (a movie, here).
        r2 = e.send_shot(item, target="fusion")
        until("out")
        comp = open(r2["script"]).read()
        side2 = json.load(open(os.path.join(r2["folder"], "shot.json")))
        c.expect(r2["folder"] == r["folder"] and r2["script"].endswith("sh010.comp") and side2["plate_format"] == "exr" and "sh010_plate.1001.exr" in comp
                 and "OpenEXRFormat" in comp and "QuickTime" not in comp and "GlobalStart = 1001" in comp and len(glob.glob(os.path.join(r2["folder"], "plate", "*.exr"))) == 40,
                 f"sent again for Fusion: the same folder, the plate an OpenEXR sequence and a composition that reads it and saves OpenEXR ({side2['plate_format']})")
        try:
            e.send_shot(item, target="fusion", plate="movie")
            c.expect(False, "a movie for Fusion is refused")
        except EngineError as ex:
            c.expect("OpenEXR" in str(ex), f"a movie for Fusion is refused ({ex})")
        e.send_shot(item, target="nuke")  # as a movie again, for what follows
        until("out")

        print("== a result brought back")
        try:
            e.take_shot(item)
            c.expect(False, "no result yet is refused")
        except EngineError as ex:
            c.expect("no result yet" in str(ex), f"no result yet is refused ({ex})")
        result = side["result"]
        short = os.path.join(a.dir, "short.mov")
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", plate, "-frames:v", "30", "-vf", "lutyuv=y=275-val", "-c:v", "dnxhd", "-profile:v", "dnxhr_sq", "-pix_fmt", "yuv422p", short], check=True)
        try:
            e.take_shot(item, short)
            c.expect(False, "a result of another length is refused")
        except EngineError as ex:
            c.expect("30 frames" in str(ex) and "40" in str(ex), f"a result of another length is refused ({ex})")
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", plate, "-vf", "lutyuv=y=275-val", "-c:v", "dnxhd", "-profile:v", "dnxhr_sq", "-pix_fmt", "yuv422p",
                        "-color_primaries", "bt709", "-color_trc", "bt709", "-colorspace", "bt709", "-color_range", "tv", result], check=True)
        r = until("back")
        c.expect(r["state"] == "back" and r["result"] == result, f"a result in its folder: back ({r['state']}, {r['result']})")
        took = e.take_shot(item, bin=work)
        r = until("in", 120)
        c.expect(r["state"] == "in" and r["playing"] == 1 and len(r["versions"]) == 1 and took["version"] == 1, f"taken: the item plays version 1 ({r['state']} {r['problem']}, playing {r['playing']})")
        cut_is(lambda k: over(gray(k)), "the cut shows the result, frame for frame where the original was")
        label = e.project()["undo"]
        e.undo()
        back = row()
        c.expect(label.startswith("shot result") and back["playing"] == 0 and not back["versions"], f"bringing it in is one undo step ({label!r}): undone, the original plays and the version is gone")
        cut_is(gray, "undone, the cut shows the original", frames=(0, 23))
        e.redo()
        r = row()
        c.expect(r["playing"] == 1, "redone, version 1 plays")

        def contents(b):
            return e.objects(ids=[b])[0]["props"]["editbrain.contents"]

        named = [o["props"].get("editbrain.name") for o in e.objects(kinds=["editbrain.bin"])]
        c.expect(took["bin"] == work and r["versions"][0]["clip"] in contents(work) and "Shots" not in named and not e.view(work).get(work, {}).get("bin.stacks"),
                 f"its clip is in the bin given, alone there: no stack yet, no bin made ({named})")
        c.expect(abs(shown(11) - gray(11)) < 1.5, f"the clip before it is as it was ({shown(11):.1f})")

        print("== handles")
        end = 12 + LEN
        e.trim([(v1, end * F, "out")], 6 * F)
        v = shown(end + 5)
        c.expect(abs(v - over(gray(IN + LEN + 5))) < 1.5, f"trimmed 6 frames out into the tail handle, the result's handle shows ({v:.1f}; the clip's frame {IN + LEN + 5} turned over: {over(gray(IN + LEN + 5))})")
        try:
            e.trim([(v1, (end + 6) * F, "out")], 6 * F)
            c.expect(False, "trimmed past the handle is refused")
        except EngineError as ex:
            c.expect(True, f"trimmed past the handle is refused ({str(ex)[:80]})")

        print("== versions")
        r = e.set_shot_version(item, 0)
        c.expect(r["playing"] == 0, "back to the original")
        cut_is(gray, "the original shows again, the trim kept", frames=(0, 11, 23, 29))
        r = e.set_shot_version(item, 1)
        cut_is(lambda k: over(gray(k)), "version 1 again", frames=(0, 11, 23, 29))
        e.undo()
        cut_is(gray, "undone: the original", frames=(0, 23))
        e.redo()
        cut_is(lambda k: over(gray(k)), "redone: version 1", frames=(0, 23))
        try:
            e.set_shot_version(item, 2)
            c.expect(False, "a version that is not there is refused")
        except EngineError as ex:
            c.expect("no version 2" in str(ex), f"a version that is not there is refused ({ex})")

        print("== a second version, stacked")
        # The artist works on: the script is not what it was when version 1 was taken.
        script_path = os.path.join(r["folder"], "sh010.nk")
        first_script = open(script_path, "rb").read()
        with open(script_path, "ab") as f:
            f.write(b"-- worked on since version 1\n")
        second = os.path.join(os.path.dirname(result), "sh010_v002.mov")
        shutil.copyfile(result, second)
        until("back")
        took = e.take_shot(item, bin=dailies)
        r = until("in", 120)
        ids = [v["clip"] for v in r["versions"]]
        stacks = e.view(work).get(work, {}).get("bin.stacks")
        c.expect(took["bin"] == work and len(ids) == 2 and ids[1] in contents(work) and ids[1] not in contents(dailies), f"version 2 goes where version 1 is, whatever bin is given ({took['bin']} for {work})")
        c.expect(stacks == [{"ids": [ids[1], ids[0]], "name": "sh010"}], f"the two are one stack there, named for the shot, the newest on top ({stacks})")
        print("== each version keeps the script that made it")

        def script_of(clip_id):
            return e.objects(ids=[clip_id])[0]["props"].get("editbrain.shot_script")
        s1, s2 = script_of(ids[0]), script_of(ids[1])
        c.expect(s1 and s2 and (s1["name"], s1["app"]) == ("sh010_v001.nk", "nuke") and s2["name"] == "sh010_v002.nk" and s1["file"] != s2["file"],
                 f"each version's clip says its script: its own, named for the version, with its app ({s1}, {s2})")
        kept1, kept2 = (e.file(x["file"])[1] for x in (s1, s2)) if s1 and s2 else (b"", b"")
        c.expect(kept1 == first_script and kept2 == first_script + b"-- worked on since version 1\n", "kept in the project as it stood at each take: version 1's is the script before the work, version 2's after")
        c.expect((s1.get("state"), s2.get("state"), took.get("script")) == ("as_sent", "saved", "saved"),
                 f"and each says what it is: version 1's still as it was sent, with no work in it; version 2's saved ({s1.get('state')}, {s2.get('state')}, the take said {took.get('script')})")

        print("== a version taken before its script was saved, put right")
        worked = first_script + b"-- worked on since version 1\n"
        with open(script_path, "wb") as f:
            f.write(first_script)
        try:
            e.keep_shot_script(ids[0])
            c.expect(False, "a script still as it was sent is refused")
        except EngineError as ex:
            c.expect("as it was sent" in str(ex) and script_of(ids[0]) == s1, f"a script still as it was sent is refused, the version's as it was ({ex})")
        with open(script_path, "wb") as f:
            f.write(worked)
        stale = e.write_shot_script(ids[0])  # opened before the script was saved: the empty one, versioned up
        version = e.project()["version"]
        k = e.keep_shot_script(ids[0])
        now = script_of(ids[0])
        c.expect(k["state"] == "saved" and k["from"] == script_path and now["state"] == "saved" and now["name"] == "sh010_v001.nk" and e.file(now["file"])[1] == worked and e.project()["version"] > version,
                 f"Keep the saved script: the folder's script as it stands is the version's now, one step ({k['state']}, from {k['from']})")
        c.expect(k["cleared"] == stale["path"] and not os.path.exists(stale["path"]), f"the next version's script written from the empty one, unchanged since, is removed ({k['cleared']})")
        again = e.write_shot_script(ids[0])
        c.expect(not again["begun"] and open(again["path"], "rb").read() == worked.replace(b"sh010_v001", b"sh010_v003"), "and written again from the one kept now")
        os.remove(again["path"])
        e.undo()
        c.expect(script_of(ids[0]) == s1, "undone: the version says the script it had")
        beside = os.path.join(os.path.dirname(second), "sh010_v002.nk")
        with open(beside, "wb") as f:
            f.write(b"-- what rendered version 2\n")
        k = e.keep_shot_script(ids[1])
        c.expect(k["state"] == "rendered" and k["from"] == beside and e.file(script_of(ids[1])["file"])[1] == b"-- what rendered version 2\n", f"the copy a render left beside the result comes before the folder's script ({k['state']}, {k['from']})")
        e.undo()
        os.remove(beside)
        try:
            e.keep_shot_script(clip)
            c.expect(False, "a clip that is no shot's version is refused")
        except EngineError as ex:
            c.expect("not a shot's version" in str(ex), f"a clip that is no shot's version is refused ({ex})")
        away = os.path.join(a.dir, "scripts-out")
        shutil.rmtree(away, ignore_errors=True)
        version = e.project()["version"]
        w = e.write_shot_script(ids[0], folder=away)
        up = first_script.replace(b"sh010_v001", b"sh010_v003")
        c.expect(w["path"] == os.path.join(away, "sh010_v003.nk") and w["version"] == 3 and open(w["path"], "rb").read() == up and b"sh010_v003.mov" in up and w["app"] == "nuke" and e.project()["version"] == version,
                 f"written out where asked versioned up: as the next version's script, its result named for that version, the project unchanged ({w['path']})")
        with open(w["path"], "ab") as f:
            f.write(b"-- version 3 begun\n")
        w2 = e.write_shot_script(ids[1], folder=away)
        c.expect(w2["path"] == w["path"] and w2["begun"] and open(w2["path"], "rb").read() == up + b"-- version 3 begun\n", f"the next version's script already begun is not written over: it is the one given ({os.path.basename(w2['path'])})")
        w3 = e.write_shot_script(ids[1])
        c.expect(w3["path"] == os.path.join(r["folder"], "sh010_v003.nk") and os.path.isfile(w3["path"]), f"with no folder given, into the shot's own ({w3['path']})")
        os.remove(w3["path"])
        try:
            e.write_shot_script(clip)
            c.expect(False, "a clip that is no shot's version is refused")
        except EngineError as ex:
            c.expect("not a shot's version" in str(ex), f"a clip that is no shot's version is refused ({ex})")
        e.set_view(work, "bin.places", {str(ids[1]): [3, 4]})
        third = os.path.join(os.path.dirname(result), "sh010_v003.mov")
        shutil.copyfile(result, third)
        # Its render left a copy of the script beside it: that is what made it.
        with open(os.path.join(os.path.dirname(third), "sh010_v003.nk"), "wb") as f:
            f.write(b"-- what rendered version 3\n")
        until("back")
        took3 = e.take_shot(item)
        r = until("in", 120)
        ids = [v["clip"] for v in r["versions"]]
        s3 = script_of(ids[2])
        c.expect(took3.get("script") == "rendered" and s3["state"] == "rendered" and e.file(s3["file"])[1] == b"-- what rendered version 3\n" and r["state"] == "in",
                 f"a result with its render's copy of the script beside it: that copy is kept, not the folder's script, and it is no result waiting ({took3.get('script')}, {r['state']})")
        v = e.view(work).get(work, {})
        c.expect(v.get("bin.stacks") == [{"ids": [ids[2], ids[1], ids[0]], "name": "sh010"}] and v.get("bin.places") == {str(ids[2]): [3, 4]}, f"version 3 on top of the same stack, in the place the stack had ({v.get('bin.stacks')}, {v.get('bin.places')})")

        print("== a result rendered again under a name already taken")
        # The script still names version 1's result: the next render lands on that file.
        time.sleep(1.1)
        shutil.copyfile(second, result)
        r = until("back")
        c.expect(r["state"] == "back" and r["result"] == result, f"written again since it was taken, it is a result waiting ({r['state']}, {r['result']})")
        e.take_shot(item)
        r = until("in", 120)
        names = [v["name"] for v in r["versions"]]
        stacks = e.view(work).get(work, {}).get("bin.stacks")
        c.expect(len(names) == 4 and names[3] == "sh010_v004" and r["playing"] == 4 and stacks and stacks[0]["ids"][0] == r["versions"][3]["clip"] and len(stacks[0]["ids"]) == 4,
                 f"taken as version 4, named for its version, on top of the shot's stack ({names}, {stacks})")
        c.expect(until("in", 5)["result"] is None, "and it is not offered again")
        print("== sent again, a script that has been worked in is left alone")
        worked = open(script_path, "rb").read()
        e.send_shot(item, target="nuke")
        until("in", 120)
        c.expect(open(script_path, "rb").read() == worked and worked.endswith(b"-- worked on since version 1\n"), "the shot's script, changed since it was written, is as the artist left it")

        print("== at the clip's start, and refusals")
        r = e.send_shot(lead, handles=8, folder=out, name="sh020")
        r = until("out", of=lead)
        c.expect((r["head"], r["tail"], r["frames"]) == (0, 8, 20), f"a shot from the clip's first frame has no head handle ({r['head']}, {r['tail']}, {r['frames']} frames)")
        lead_result = json.load(open(os.path.join(r["folder"], "shot.json")))["result"]
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", r["plate"], "-c:v", "dnxhd", "-profile:v", "dnxhr_sq", "-pix_fmt", "yuv422p", lead_result], check=True)
        until("back", of=lead)
        try:
            e.take_shot(lead, bin=item)
            c.expect(False, "a bin that is not one is refused")
        except EngineError as ex:
            c.expect("not a bin" in str(ex), f"a bin that is not one is refused ({ex})")
        took = e.take_shot(lead)
        r = until("in", 120, of=lead)
        c.expect(took["bin"] == dailies and r["versions"][0]["clip"] in contents(dailies), f"with no bin given, a first version goes in the bin its original clip is in ({took['bin']} for {dailies})")
        try:
            e.write_shot_script(r["versions"][0]["clip"])
            c.expect(False, "a version taken with no script is refused")
        except EngineError as ex:
            c.expect("no script" in str(ex), f"a version of a shot sent with no script has none to write ({ex})")
        print("== as an image sequence")
        third = e.edit_source("overwrite", seq, clip, ["V1"], 60 * F, 10 * F, 60 * F)["placed"][0]["item"]
        r = e.send_shot(third, target="nuke", handles=4, folder=out, name="sh030", plate="exr")
        r = until("out", of=third)
        plates = sorted(glob.glob(os.path.join(r["folder"], "plate", "*.exr")))
        c.expect(r["state"] == "out" and r["plate_format"] == "exr" and len(plates) == 18 and os.path.basename(plates[0]) == "sh030_plate.1001.exr" and os.path.basename(plates[-1]) == "sh030_plate.1018.exr"
                 and not glob.glob(os.path.join(r["folder"], "plate", "*.mov")), f"the plate is 18 OpenEXR files numbered from 1001 ({r['state']} {r['problem']}; {[os.path.basename(x) for x in plates[:1] + plates[-1:]]})")

        def exr_mean(path):
            raw = subprocess.run(["ffmpeg", "-v", "error", "-i", path, "-f", "rawvideo", "-pix_fmt", "gbrpf32le", "-"], capture_output=True, check=True).stdout
            return float(np.frombuffer(raw, np.float32).mean())
        # The file's own coded values, unpacked: code 16 is 0, code 235 is 1.
        got = [exr_mean(x) for x in (plates[0], plates[4], plates[-1])] if len(plates) == 18 else []
        want = [(gray(56 + k) - 16) / 219 for k in (0, 4, 17)]
        c.expect(len(got) == 3 and all(abs(g - w) < 0.002 for g, w in zip(got, want)), f"each holds its frame's own coded values, unpacked ({[round(g, 4) for g in got]} for {[round(w, 4) for w in want]})")
        side = json.load(open(os.path.join(r["folder"], "shot.json")))
        nk = open(r["script"]).read()
        c.expect(side["plate_format"] == "exr" and side["plate"].endswith("sh030_plate.%04d.exr") and side["result"].endswith(os.path.join("result", "sh030_v001", "sh030_v001.%04d.exr"))
                 and side["plate"].replace("\\", "/") in nk and side["result"].replace("\\", "/") in nk and "file_type exr" in nk and "first 1001" in nk and "last 1018" in nk,
                 f"shot.json and the Nuke script name the sequences by their pattern, the result a folder of its own ({side['result']})")
        e.send_shot(third, target="fusion", handles=4, plate="exr")
        until("out", of=third)
        comp = open(os.path.join(r["folder"], "sh030.comp")).read()
        c.expect("sh030_plate.1001.exr" in comp and "sh030_v001.0000.exr" in comp and comp.count('"OpenEXRFormat"') >= 3 and "QuickTime" not in comp,
                 "the Fusion composition reads the sequence from its first file and saves OpenEXR")

        def frames_out(folder, pattern_in, turn, count=18):
            os.makedirs(folder, exist_ok=True)
            vf = ["-vf", "format=gbrp16le,negate,format=gbrpf32le"] if turn else ["-vf", "format=gbrpf32le"]
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-start_number", "1001", "-i", pattern_in, "-frames:v", str(count), *vf, "-compression", "zip1", "-format", "half", "-start_number", "1001",
                            os.path.join(folder, os.path.basename(folder) + ".%04d.exr")], check=True)
        first_result = os.path.dirname(side["result"])
        frames_out(first_result, side["plate"], True, count=12)
        until("back", of=third)
        try:
            e.take_shot(third)
            c.expect(False, "a sequence of another length is refused")
        except EngineError as ex:
            c.expect("12 frames" in str(ex) and "18" in str(ex), f"a sequence of another length is refused ({ex})")
        frames_out(first_result, side["plate"], True)
        r = until("back", of=third)
        c.expect(r["state"] == "back" and r["result"] == first_result, f"a folder of frames in the result folder: back ({r['state']}, {r['result']})")
        took = e.take_shot(third)
        r = until("in", 120, of=third)
        # Turned over in the file's full-range values: code y comes back as 251 - y.
        got = [(k, shown(60 + k)) for k in (0, 5, 9)]
        c.expect(took.get("reading") is True and r["state"] == "in" and r["playing"] == 1 and r["versions"][0]["file"] == first_result and all(abs(v - (251 - gray(60 + k))) < 1.5 for k, v in got),
                 f"taken: read into a movie aside, then in, the cut showing the result frame for frame ({r['state']} {r['problem']}; " + ", ".join(f"frame {k} shows {v:.1f} (wanted {251 - gray(60 + k)})" for k, v in got) + ")")
        c.expect(not os.path.exists(first_result + ".mov") and len(glob.glob(os.path.join(first_result, "*.exr"))) == 18, "the movie made for the library is gone again, the artist's frames as they were")
        second_result = os.path.join(os.path.dirname(first_result), "sh030_v002")
        e.send_shot(third, target="nuke", handles=4, plate="exr")
        r = until("out", of=third)
        nuke = nuke_that_runs()
        if nuke:
            done = subprocess.run([nuke, "-x", "-i", r["script"]], capture_output=True, text=True, timeout=600)
            made = sorted(glob.glob(os.path.join(second_result, "*.exr")))
            c.expect(done.returncode == 0 and len(made) == 18 and os.path.basename(made[0]) == "sh030_v002.1001.exr", f"Nuke renders the script: 18 OpenEXR files where the result is expected ({len(made)}; {done.stderr.strip()[-200:]})")
            copy = second_result + ".nk"
            c.expect(os.path.isfile(copy) and "Write {" in open(copy).read(), f"and its Write left a copy of the script beside them as it began ({os.path.basename(copy)})")
        else:
            print("  (no Nuke to run on this machine: FFmpeg plays its part)")
            frames_out(second_result, side["plate"], False)
        until("back", of=third)
        e.take_shot(third)
        r = until("in", 120, of=third)
        got = [(k, shown(60 + k)) for k in (0, 5, 9)]
        c.expect(r["playing"] == 2 and all(abs(v - gray(60 + k)) < 1.5 for k, v in got), f"a result that is the plate untouched shows the original's picture: out as frames and back changes nothing ({r['state']} {r['problem']}; {[(k, round(v, 1)) for k, v in got]})")
        # Fusion Studio itself renders the composition as written: its Saver's frames are
        # the result taken. (It stays open after a render from the command line, so it is
        # ended here once its frames are all there.)
        fusion = fusion_program()
        if fusion:
            r = e.send_shot(third, target="fusion", handles=4)
            until("out", of=third)
            third_result = os.path.join(os.path.dirname(first_result), "sh030_v003")
            env = dict(os.environ)
            ssl = [x for x in ("/usr/lib/x86_64-linux-gnu/libcrypto.so.3", "/usr/lib/x86_64-linux-gnu/libssl.so.3") if os.path.exists(x)]
            if len(ssl) == 2:  # the system's OpenSSL first: Fusion 21 falls over at its start beside OpenSSL 3 otherwise
                env["LD_PRELOAD"] = ":".join(ssl + [env["LD_PRELOAD"]] if env.get("LD_PRELOAD") else ssl)
            run = subprocess.Popen([fusion, r["script"], "-render", "-quiet"], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            t0 = time.time()
            made = []
            try:
                while time.time() - t0 < 180 and run.poll() is None:
                    made = sorted(glob.glob(os.path.join(third_result, "*.exr")))
                    if len(made) == 18 and time.time() - max(os.path.getmtime(x) for x in made) > 2:
                        break
                    time.sleep(0.5)
                c.expect(r["plate_format"] == "exr" and len(made) == 18 and os.path.basename(made[0]) == "sh030_v003.1001.exr",
                         f"Fusion Studio renders the composition: its Saver writes 18 OpenEXR files where the result is expected ({len(made)} in {time.time() - t0:.0f} s)")
                # Taken while the composition is still open in Fusion, the file on disk no
                # longer what is open: the copy Fusion is asked for is what is kept.
                with open(r["script"], "a") as f:
                    f.write("-- on disk only\n")
                until("back", of=third)
                took = e.take_shot(third)
                r = until("in", 120, of=third)
            finally:
                if run.poll() is None:
                    run.terminate()
                    try:
                        run.wait(20)
                    except subprocess.TimeoutExpired:
                        run.kill()
            copy = third_result + ".comp"
            kept = e.objects(ids=[r["versions"][2]["clip"]])[0]["props"].get("editbrain.shot_script") or {}
            text = e.file(kept["file"])[1].decode(errors="replace") if kept.get("file") else ""
            c.expect(kept.get("state") == "open" and os.path.isfile(copy) and "Saver" in text and "sh030_v003" in text and "-- on disk only" not in text,
                     f"taken with the composition open in Fusion: Fusion is asked for a copy of it beside the result, and that is the version's, saved or not ({kept.get('state')}, {os.path.basename(copy)})")
            got = [(k, shown(60 + k)) for k in (0, 5, 9)]
            c.expect(r["playing"] == 3 and all(abs(v - gray(60 + k)) < 1.5 for k, v in got),
                     f"taken, Fusion's result shows the original's picture: out as frames, through its Loader and Saver, and back changes nothing ({r['state']} {r['problem']}; {[(k, round(v, 1)) for k, v in got]})")
            # The same for Fusion: its version's composition written out is the next version's.
            up_to = os.path.join(a.dir, "comps-out")
            shutil.rmtree(up_to, ignore_errors=True)
            w = e.write_shot_script(r["versions"][2]["clip"], folder=up_to)
            comp = open(w["path"]).read()
            c.expect(w["path"] == os.path.join(up_to, "sh030_v004.comp") and w["app"] == "fusion" and "sh030_v004" in comp and "sh030_v003" not in comp and "Result = Saver" in comp,
                     f"a Fusion version's composition is written out versioned up too: its Saver names version 4's result ({os.path.basename(w['path'])})")
        else:
            print("  (no Fusion Studio on this machine: its Saver's render is not tried)")
        # Frames named as Resolve's Deliver names them (the name, an underscore, eight
        # digits counting from the timeline's first frame) are a result like any other.
        r = e.send_shot(third, target="fusion", handles=4)
        until("out", of=third)
        side_r = json.load(open(os.path.join(r["folder"], "shot.json")))
        resolve_result = os.path.dirname(side_r["result"])
        os.makedirs(resolve_result, exist_ok=True)
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-start_number", "1001", "-i", side_r["plate"], "-frames:v", "18", "-vf", "format=gbrpf32le", "-compression", "zip1", "-format", "half",
                        "-start_number", "86400", os.path.join(resolve_result, os.path.basename(resolve_result) + "_%08d.exr")], check=True)
        until("back", of=third)
        e.take_shot(third)
        r = until("in", 120, of=third)
        got = [(k, shown(60 + k)) for k in (0, 9)]
        c.expect(r["state"] == "in" and all(abs(v - gray(60 + k)) < 1.5 for k, v in got), f"frames named as Resolve names them are taken ({r['state']} {r['problem']}; {[(k, round(v, 1)) for k, v in got]})")
        # A result with alpha: its frames come back as a picture with its alpha element.
        r = e.send_shot(third, target="nuke", handles=4, plate="exr")
        until("out", of=third)
        side_a = json.load(open(os.path.join(r["folder"], "shot.json")))
        alpha_result = os.path.dirname(side_a["result"])
        os.makedirs(alpha_result, exist_ok=True)
        # Known alpha, written as it is (raw floats into the encoder): opaque on the left
        # half, a quarter on the right.
        import struct
        aw, ah = CANVAS
        half = struct.pack("<f", 0.5) * (aw * ah)
        a_row = struct.pack("<f", 1.0) * (aw // 2) + struct.pack("<f", 0.25) * (aw - aw // 2)
        raw = os.path.join(a.dir, "alpha-frames.raw")
        with open(raw, "wb") as fh:
            for _ in range(18):
                fh.write(half * 3 + a_row * ah)
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "gbrapf32le", "-s", f"{aw}x{ah}", "-r", "24", "-i", raw, "-frames:v", "18", "-compression", "zip1", "-format", "half",
                        "-start_number", "1001", os.path.join(alpha_result, os.path.basename(alpha_result) + ".%04d.exr")], check=True)
        os.remove(raw)
        until("back", of=third)
        e.take_shot(third)
        r = until("in", 120, of=third)
        # Its alpha element lies beside the version's picture in the library.
        key = e.object(r["versions"][-1]["clip"])["props"]["editbrain.tracks"][0]["media"]
        picture = {m.key: m.path for m in e.list_media(key.rsplit("#", 1)[0])}.get(key) or ""
        new_media = sorted(os.listdir(os.path.dirname(picture))) if picture else []
        element = next((os.path.join(os.path.dirname(picture), m) for m in new_media if m == os.path.splitext(os.path.basename(picture))[0] + ".alpha.mov"), None)
        got_a = []
        if element:
            out = subprocess.run(["ffmpeg", "-v", "error", "-i", element, "-frames:v", "1", "-pix_fmt", "gray16le", "-f", "rawvideo", "-"], capture_output=True).stdout
            mid = (ah // 2) * aw
            got_a = [struct.unpack("<H", out[(mid + x) * 2:(mid + x) * 2 + 2])[0] for x in (aw // 4, 3 * aw // 4)]
        c.expect(r["state"] == "in" and element is not None and len(got_a) == 2 and got_a[0] == 65535 and abs(got_a[1] - 16384) <= 2,
                 f"a result whose frames have alpha comes back with its alpha element, as the frames have it: opaque 65535, a quarter 16384 ({r['state']} {r['problem']}; {os.path.basename(picture)} among {new_media[-4:]}; {got_a})")
        c.expect(not os.path.exists(alpha_result + ".mov"), "and the movie read from the frames is gone again")
        e.set_preference("shots.plate", "exr")
        r = e.send_shot(third, handles=4)
        c.expect(r["plate_format"] == "exr", f"with nothing said, the plate goes as the preference has it ({r['plate_format']})")
        e.set_preference("shots.plate", remove=True)
        until("out", of=third)
        try:
            e.send_shot(third, plate="dpx")
            c.expect(False, "a plate of another kind is refused")
        except EngineError as ex:
            c.expect("movie" in str(ex) and "exr" in str(ex), f"a plate of another kind is refused ({ex})")

        print("== a result is read as its original is")
        # The original's color said by hand: nothing in a result's file says it, so the
        # version's clip is given it.
        e.set_clip_colour(clip, "slog3-sgamut3cine")
        r = e.send_shot(lead, handles=8, target="nuke")
        r = until("out", of=lead)
        again = os.path.join(os.path.dirname(lead_result), "sh020_v002.mov")
        nuke = nuke_that_runs()
        text = open(r["script"]).read()
        c.expect("FrameRange {" in text and text.index("name Plate") < text.index("name ShotRange") < text.index("name Result"),
                 "the script for a movie plate says the shot's frames over its Write")
        if nuke:
            # The range Nuke's render box offers for the Write is the shot's own: a movie's
            # Read alone gives 1 on, all outside the Write's limit, and nothing renders.
            probe = os.path.join(a.dir, "nuke_range.py")
            with open(probe, "w") as f:
                f.write("import nuke, sys\nnuke.scriptOpen(sys.argv[1])\nr = nuke.toNode('Result').frameRange()\nprint('RANGE', r.first(), r.last())\n")
            said = subprocess.run([nuke, "-i", "-t", probe, r["script"]], capture_output=True, text=True, timeout=300).stdout
            got = next((line for line in said.splitlines() if line.startswith("RANGE")), "")
            c.expect(got == f"RANGE 1001 {1000 + r['frames']}", f"in Nuke the Write's range is the shot's, 1001 on ({got or said[-200:]})")
            # Nuke itself renders the script as written: the result it makes is the one taken.
            done = subprocess.run([nuke, "-x", "-i", r["script"]], capture_output=True, text=True, timeout=600)
            made = json.loads(subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-count_frames", "-show_entries", "stream=codec_name,profile,nb_read_frames", "-of", "json", again],
                                             capture_output=True, text=True).stdout or "{}").get("streams", [{}])[0]
            c.expect(done.returncode == 0 and made.get("codec_name") == "prores" and made.get("profile") == "HQ" and made.get("nb_read_frames") == "20",
                     f"Nuke renders the script: ProRes 422 HQ, the plate's 20 frames ({made}; {done.stderr.strip()[-200:]})")
        else:
            print("  (no Nuke to run on this machine: FFmpeg plays its part)")
            shutil.copyfile(lead_result, again)
        until("back", of=lead)
        e.take_shot(lead)
        r = until("in", 120, of=lead)
        newest = r["versions"][-1]["clip"]
        c.expect(len(r["versions"]) == 2 and e.clip_colour(newest)["input"] == "slog3-sgamut3cine" and e.clip_colour(r["versions"][0]["clip"])["input"] == "auto",
                 f"a version taken from an original whose color is set by hand is set the same; one taken before is as it was ({e.clip_colour(newest)['input']}, {e.clip_colour(r['versions'][0]['clip'])['input']})")
        e.set_clip_colour(clip, "auto")
        sound = e.overwrite(a1, 0, j.key, 0, 24 * F)
        try:
            e.send_shot(sound)
            c.expect(False, "a sound item is refused")
        except EngineError as ex:
            c.expect("sound" in str(ex), f"a sound item is refused ({ex})")
    finally:
        e.close_project()
    print(f"Shots check: {'PASS' if not c.fails else 'FAIL'} ({len(c.fails)} failed)")
    return 1 if c.fails else 0


if __name__ == "__main__":
    sys.exit(main())
