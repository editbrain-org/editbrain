"""Ingest straight into a bin: how generated media (and any script's) comes in.

    .venv/bin/python python/ingest_bin_check.py --dir /tmp/ingest-bin

Two short shots made here with FFmpeg are ingested with Ingest.bin "Generated" and
clip properties saying what made them (as the AI connection's generators do):
- each becomes a clip named after its file in the project's "Generated" bin, made by
  the first one and found by the second, with the properties given on it;
- the job's note says "in Generated"; each clip is one undo step ("ingest into
  Generated"), so undo takes the second away and leaves the first;
- a file already in the library, ingested again into the bin, makes a clip at once;
- clip properties that aren't a JSON object are refused, nothing ingested;
- with no project open, a bin is refused.
"""

import argparse
import os
import shutil
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
from check_media import prune_project_libraries  # noqa: E402
from editbrain.client import Engine, EngineError, test_media  # noqa: E402

LIBRARIES = test_media("ingest-bin")
prune_project_libraries(os.path.dirname(LIBRARIES), "ingest-bin")


class Check:
    def __init__(self):
        self.failures = []

    def expect(self, ok, what):
        print(f"  {'ok' if ok else 'FAIL'}: {what}")
        if not ok:
            self.failures.append(what)


def shot(path, colour):
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"color=c={colour}:s=640x360:r=24:d=2",
                    "-f", "lavfi", "-i", "sine=frequency=440:duration=2", "-c:v", "libx264", "-pix_fmt", "yuv420p",
                    "-c:a", "aac", "-shortest", path], check=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--socket")
    a = ap.parse_args()
    d = os.path.abspath(a.dir)
    shutil.rmtree(d, ignore_errors=True)
    os.makedirs(d)
    c = Check()
    e = Engine(a.socket)
    one, two = os.path.join(d, "rain street.mp4"), os.path.join(d, "night market.mp4")
    shot(one, "blue")
    shot(two, "orange")

    def generated():
        return [o for o in e.objects(kinds=("editbrain.bin",)) if o["props"].get("editbrain.name") == "Generated"]

    def wait_in(n, secs=30):
        t0 = time.monotonic()
        while time.monotonic() - t0 < secs:
            b = generated()
            if b and len(b[0]["props"].get("editbrain.contents") or []) >= n:
                return b
            time.sleep(0.05)
        return generated()

    e.close_project()
    print("== no project open")
    try:
        e.ingest("", [one], bin="Generated")
        c.expect(False, "a bin with no project open is refused")
    except EngineError as ex:
        c.expect("project" in str(ex), f"a bin with no project open is refused ({ex})")

    path = os.path.join(d, "ingest-bin.ebp")
    e.open_project(path)
    print("== two shots into Generated")
    made = {"gen.service": "comfyui", "gen.prompt": "a rain-soaked street at night", "gen.seed": 7}
    j1 = e.ingest("", [one], bin="Generated", clip_props=made)
    b = wait_in(1)
    c.expect(len(b) == 1, f"the first made the Generated bin ({len(b)})")
    j2 = e.ingest("", [two], bin="Generated", clip_props={**made, "gen.prompt": "a night market"})
    b = wait_in(2)
    contents = b[0]["props"].get("editbrain.contents") or [] if b else []
    c.expect(len(generated()) == 1 and len(contents) == 2, f"the second went into the same bin ({len(generated())} bins, {len(contents)} clips)")
    clips = [e.object(i)["props"] for i in contents]
    c.expect([p.get("editbrain.name") for p in clips] == ["rain street", "night market"], f"each clip named after its file: {[p.get('editbrain.name') for p in clips]}")
    c.expect(clips and clips[0].get("gen.prompt") == made["gen.prompt"] and clips[0].get("gen.seed") == 7 and clips[1].get("gen.prompt") == "a night market",
             "with the properties given on it")
    notes = {x.job: x.note for x in e.status().ingest}
    c.expect(all("in Generated" in notes.get(j[0]["job"], "") for j in (j1, j2)), f"each job's note says so ({[notes.get(j[0]['job']) for j in (j1, j2)]})")
    undid = e.undo()
    after = generated()[0]["props"].get("editbrain.contents") or []
    c.expect(undid == "ingest into Generated" and after == contents[:1], f"one undo step each: undo ({undid!r}) takes the second away ({len(after)} left)")

    print("== again, and refused")
    e.ingest("", [two], bin="Generated")
    b = wait_in(2, 10)
    c.expect(len(b[0]["props"].get("editbrain.contents") or []) == 2, "a file the library has already becomes a clip at once")
    try:
        e.command(ingest=__import__("editbrain.v1.control_pb2", fromlist=["Ingest"]).Ingest(paths=[one], bin="Generated", clip_props_json="[1, 2]"))
        c.expect(False, "clip properties that aren't an object are refused")
    except EngineError as ex:
        c.expect("JSON object" in str(ex), f"clip properties that aren't an object are refused ({ex})")
    print("== an ingest handed to the engine (IngestIntoBin)")
    # A client that makes the clips itself, leaving while a file is still coming in.
    three = os.path.join(d, "harbour dawn.mp4")
    shot(three, "green")
    mine = e.add_object("editbrain.bin", {"editbrain.name": "Mine", "editbrain.contents": []}, label="new bin")
    job = e.ingest("", [three])[0]
    e.ingest_into_bin(job["library"], job["job"], mine, name="handed")
    e.ingest_into_bin(job["library"], job["job"], mine, name="handed")  # asked twice: one clip
    t0 = time.monotonic()
    got = []
    while time.monotonic() - t0 < 30 and not got:
        got = next(iter(e.objects(ids=[mine])))["props"].get("editbrain.contents") or []
        time.sleep(0.05)
    time.sleep(0.5)
    got = next(iter(e.objects(ids=[mine])))["props"].get("editbrain.contents") or []
    names = [o["props"].get("editbrain.name") for o in e.objects(ids=got)] if got else []
    c.expect(len(got) == 1 and names == ["handed"], f"the engine makes its clip and puts it in the bin, once ({names})")
    undid = e.undo()
    c.expect(undid == "ingest into Mine" and not (next(iter(e.objects(ids=[mine])))["props"].get("editbrain.contents") or []), f"as one undo step ({undid!r})")
    for what, call in (("a bin that isn't one", lambda: e.ingest_into_bin(job["library"], job["job"], got[0] if got else 1)),
                       ("an ingest there is none of", lambda: e.ingest_into_bin(job["library"], 987654, mine))):
        try:
            call()
            c.expect(False, f"{what} is refused")
        except EngineError as ex:
            c.expect(True, f"{what} is refused ({ex})")
    e.close_project()
    print("Ingest into a bin check:", "PASS" if not c.failures else f"FAIL ({len(c.failures)})")
    sys.exit(1 if c.failures else 0)


if __name__ == "__main__":
    main()
