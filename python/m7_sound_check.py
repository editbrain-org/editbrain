"""M7 step 6b check: sound-only media, driven only through the engine's socket.

    target/release/editbrain-engine &
    .venv/bin/python python/m7_sound_check.py --dir /tmp/m7

Sources from scripts/m7_sound_media.sh, ingested into a fresh library each run: a
camera file and a sound recorder's broadcast WAV of the same noise, the recorder
starting 72,037 samples (1.5 s and 37 samples) before the camera, and three more sound
files (96 kHz WAV, MP3, and one already in spec).
- Every sound file ingests: rewritten as mono 24-bit 48 kHz tracks (the in-spec one
  indexed in place), the recorder's start read to the sample from its time reference,
  and waveform peaks made.
- A clip of a sound file has only sound tracks, shows its waveform as the source
  monitor would, and cannot be given proxies.
- A sound-only clip edits into a sequence and plays.
- A multicam of the camera and the recorder made by timecode lines them up to the
  sample: a sequence playing the camera's sound on one track and the recorder's on
  another holds the same samples on both at every point checked, and one sample off
  does not; with the camera's picture it plays with no dropped frames.
"""

import argparse
import os
import shutil
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "editbrain_api"))
from check_media import fresh_library  # noqa: E402
from editbrain.client import Engine, EngineError, Stream, test_media  # noqa: E402

SOURCES = test_media("m7s/src")
# A fresh library each run, under a new name (see m7_ingest_check).
LIBRARIES = test_media("m7s")
LIBRARY = fresh_library(LIBRARIES)
F = 705_600_000 * 1001 // 24000
S = 705_600_000 // 48000  # flicks a sample
RATE = (24000, 1001)
LEAD = 72037  # samples the recorder starts before the camera
IN = 200  # the multicam frame the cut starts at


class Check:
    def __init__(self):
        self.fails = []

    def expect(self, ok, what):
        print(f"  {'ok' if ok else 'FAIL'}: {what}")
        if not ok:
            self.fails.append(what)


def fresh(e, path):
    e.close_project()
    for ext in ("", "-wal", "-shm"):
        if os.path.exists(path + ext):
            os.remove(path + ext)
    shutil.rmtree(os.path.splitext(path)[0] + " Bins", ignore_errors=True)
    e.open_project(path)


def samples(e, start, n, **where):
    """n samples from `start` (flicks), one a pixel: each pixel's min and max."""
    w = e.waveform(start, start + n * S, n, **where)
    return list(w.min), list(w.max)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--socket")
    ap.add_argument("--dir", required=True, help="where the check's project files go")
    a = ap.parse_args()
    os.makedirs(a.dir, exist_ok=True)
    e = Engine(a.socket)
    c = Check()

    print("== sound files ingested through the API")
    for old in os.listdir(LIBRARIES):
        if old.startswith("lib"):
            shutil.rmtree(os.path.join(LIBRARIES, old), ignore_errors=True)
    e.clear_ingested()
    jobs = e.ingest(LIBRARY, [SOURCES])
    names = {j["job"]: os.path.basename(j["source"]) for j in jobs}
    t0 = time.perf_counter()
    final = {}
    while len(final) < len(names) and time.perf_counter() - t0 < 600:
        for j in e.status().ingest:
            if j.job in names and j.state in ("done", "rejected", "failed"):
                final[names[j.job]] = j
        time.sleep(0.2)
    for n in sorted(final):
        print(f"    {n}: {final[n].state} in {final[n].seconds:.1f} s: {final[n].note}")
    c.expect(len(final) == 5 and all(j.state == "done" for j in final.values()), f"all five files done ({time.perf_counter() - t0:.1f} s)")
    media = {m.path: m for m in e.list_media(LIBRARY)}
    by = {n: next(m for m in media.values() if m.id == j.media) for n, j in final.items() if j.state == "done"}
    rec, cam = by["recorder.wav"], by["cam.mov"]
    sound = [n for n in by if n != "cam.mov"]
    c.expect(all(by[n].frames == 0 and by[n].width == 0 for n in sound) and [by[n].audio_tracks for n in sorted(sound)] == [1, 2, 2, 2],
             f"each sound file has no picture and its channels as tracks ({ {n: by[n].audio_tracks for n in sorted(sound)} })")
    c.expect(rec.start == cam.start - LEAD * S and rec.timecode,
             f"the recorder starts {(cam.start - rec.start) // S} samples before the camera (want {LEAD}), at {rec.timecode}")
    c.expect(by["hires.wav"].start == 0 and "no time reference" in final["hires.wav"].note, "a file with no time reference starts at 0")
    c.expect("in place" in final["inspec.mov"].note and by["inspec.mov"].path.replace(os.sep, "/").endswith("/src/inspec.mov"), "the in-spec file is indexed where it is")
    c.expect(all(os.path.exists(os.path.join(LIBRARY, "peaks", f"{m.id}.peaks")) for m in by.values()), "every file has waveform peaks")

    print("== clips of sound")
    fresh(e, os.path.join(a.dir, "sound.ebproj"))
    rkey, ckey = f"{LIBRARY}#{rec.id}", f"{LIBRARY}#{cam.id}"
    recorder = e.add_clip("recorder", rkey)
    camera = e.add_clip("camera", ckey)
    tracks = [t["name"] for t in e.object(recorder)["props"]["editbrain.tracks"]]
    c.expect(tracks == ["A1", "A2"], f"the recorder's clip has sound tracks only ({tracks})")
    # The first answer opens the file and its peaks; the ones after are what a monitor
    # redrawing gets.
    first = e.waveform(0, 120 * 24 * F, 1920, clip=recorder, clip_track="A1").micros
    whole = e.waveform(0, 120 * 24 * F, 1920, clip=recorder, clip_track="A1")
    exact = e.waveform(0, 120 * 24 * F, 1920, clip=recorder, clip_track="A1", exact=True)
    c.expect(max(whole.max) > 0.1 and list(whole.min) == list(exact.min) and list(whole.max) == list(exact.max) and whole.micros < 1000,
             f"its waveform shows as a source monitor would, peaks matching the samples ({whole.micros} us; {first} us the first time, opening the file)")
    # In each clip's own time, the recorder's sample LEAD + x is the camera's sample x.
    same = all(samples(e, (LEAD + x) * S, 2000, clip=recorder, clip_track="A1") == samples(e, x * S, 2000, clip=camera, clip_track="A1")
               for x in (0, 48000 * 7 + 11, 48000 * 100))
    c.expect(same, "the recorder's channel 1 is the camera's sound, 72,037 samples on, sample for sample")
    refused = ""
    try:
        e.make_proxies([rkey])
    except EngineError as err:
        refused = str(err)
    c.expect("sound only" in refused, f"proxies of a sound file are refused ({refused})")

    print("== a sound-only clip edits into a sequence and plays")
    seq = e.add_sequence("dialogue", RATE)
    a1, a2 = e.add_track(seq, "audio", "A1"), e.add_track(seq, "audio", "A2")
    placed = e.edit_source("overwrite", seq, recorder, ["A1", "A2"], 24 * F, 240 * F, 0)
    on = sorted(p["track"] for p in placed["placed"])
    e.play_sequence(seq)
    time.sleep(0.5)
    st0 = e.status()
    e.play()
    time.sleep(3)
    st = e.status()
    e.shuttle(0)
    c.expect(on == sorted([a1, a2]) and st.frame - st0.frame > 60 and not st.problems and st.audio.starved_frames == st0.audio.starved_frames,
             f"on both tracks, playing: {st.frame - st0.frame} frames in 3 s, {len(st.problems)} problems, "
             f"{st.audio.starved_frames - st0.audio.starved_frames} starved")

    print("== a multicam of camera and recorder, by timecode")
    mc = e.add_multicam("scene", [camera, recorder])
    # Each angle's clip's place on the event clock (the sync map), by angle name.
    by_device = {o["props"].get("editbrain.device"): o["props"]["editbrain.sync"]["offset"] for o in e.objects(kinds="editbrain.clip") if o["props"].get("editbrain.sync")}
    offs = {x["name"]: by_device[x["device"]] for x in e.object(mc)["props"]["editbrain.angles"]}
    c.expect(offs["A"] - offs["B"] == LEAD * S or offs["B"] - offs["A"] == LEAD * S, f"the angles are {abs(offs['A'] - offs['B']) // S} samples apart (want {LEAD})")
    cut = e.add_sequence("multicam", RATE)
    e.add_track(cut, "video", "V1")
    t1, t2 = e.add_track(cut, "audio", "A1"), e.add_track(cut, "audio", "A2")
    length = 2400
    e.edit_source("overwrite", cut, mc, ["V1", "A1"], IN * F, length * F, 0)
    e.edit_source("overwrite", cut, mc, ["A1"], IN * F, length * F, 0, patch={"A1": t2})
    item2 = next(i for t in e.timeline(cut)["tracks"] if t["id"] == t2 for i in t["items"])["id"]
    e.switch_angle(item2, "B")
    points = [0, 1, 48000 * 3 + 5, 48000 * 50 + 1001, (length - 10) * 2002]
    matched = [samples(e, x * S, 4000, track=t1) == samples(e, x * S, 4000, track=t2) for x in points]
    off_by_one = samples(e, (48000 * 3 + 5) * S, 4000, track=t1) == samples(e, (48000 * 3 + 6) * S, 4000, track=t2)
    c.expect(all(matched) and not off_by_one,
             f"the camera's sound on A1 and the recorder's on A2 match sample for sample at {sum(matched)} of {len(points)} points; one sample off they differ")
    e.play_sequence(cut)
    t0 = time.perf_counter()
    while e.status().decode.warming and time.perf_counter() - t0 < 30:
        time.sleep(0.05)
    e.seek_frame(100)
    time.sleep(0.5)
    e.reset_stats()
    st0 = e.status()
    e.play()
    time.sleep(10)
    st = e.status()
    e.shuttle(0)
    late = (st.pacer.late_ticks, st.pacer.stale_ticks, st.render.upload_waits)
    c.expect(late == (0, 0, 0) and not st.problems and st.audio.starved_frames == st0.audio.starved_frames,
             f"with the camera's picture it plays 10 s: late, stale, upload waits {late}; {len(st.problems)} problems")

    e.close_project()
    if c.fails:
        for f in c.fails:
            print("FAIL:", f)
        print("M7 sound check: FAIL")
        sys.exit(1)
    print("M7 sound check: PASS")


if __name__ == "__main__":
    main()
