"""M7 step 6c check: channel roles, driven only through the engine's socket.

    target/release/editbrain-engine &
    .venv/bin/python python/m7_roles_check.py --dir /tmp/m7

Sources from scripts/m7_roles_media.sh (stereo and 5.1 WAVs, a phone clip with stereo
sound, a mono WAV, a production recorder's two named mics), ingested into a fresh
library each run. Tracks stay mono, the Avid way; each keeps its channel's role.
- Ingest keeps each track's role (FL, FR, FC, LFE, SL, SR) from its file's channel
  layout; a mono file has none, and a recorder's tracks are named, not placed.
- A clip's tracks carry their roles and names.
- A cut of all of them plays each item panned by its role, as the mixer reports it:
  stereo hard left and right, 5.1 folded to stereo (center and surrounds 3 dB down,
  LFE out), mono and the recorder's mics where their track is panned.
- Each is only a default: an item's own pan, the track's pan moving its items from where their role puts them,
  a project's role mix and a role set on a clip all change what plays, while it
  plays, and undo puts them back.
- Play sent straight after a seek starts from the seek (it used to start from where
  the sound was before the seek reached it).
"""

import argparse
import math
import os
import shutil
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "editbrain_api"))
from check_media import fresh_library  # noqa: E402
from editbrain.client import Engine, test_media  # noqa: E402

SOURCES = test_media("m7r/src")
# A fresh library each run, under a new name (see m7_ingest_check).
LIBRARIES = test_media("m7r")
LIBRARY = fresh_library(LIBRARIES)
F = 705_600_000 * 1001 // 24000
RATE = (24000, 1001)
PROJECT = 1  # the project's own id, for its properties
H = math.sqrt(0.5)  # 3 dB down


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


def pan(p, gain=1.0):
    """Left and right gains of a constant-power pan."""
    return (gain * math.sqrt((1 - p) / 2), gain * math.sqrt((1 + p) / 2))


def close(a, b):
    return all(abs(x - y) < 1e-5 for x, y in zip(a, b))


def mixed(e, timeout=3.0, want=None):
    """{item: (left, right)} as the mixer has it, once `want` holds (if given)."""
    t0 = time.perf_counter()
    while True:
        got = {i: (l.left, l.right) for l in e.status().mix for i in l.items}
        if want is None or want(got) or time.perf_counter() - t0 > timeout:
            return got
        time.sleep(0.02)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--socket")
    ap.add_argument("--dir", required=True, help="where the check's project files go")
    a = ap.parse_args()
    os.makedirs(a.dir, exist_ok=True)
    e = Engine(a.socket)
    c = Check()
    import json

    print("== roles kept at ingest")
    for old in os.listdir(LIBRARIES):
        if old.startswith("lib"):
            shutil.rmtree(os.path.join(LIBRARIES, old), ignore_errors=True)
    e.clear_ingested()
    jobs = e.ingest(LIBRARY, [SOURCES])
    names = {j["job"]: os.path.basename(j["source"]) for j in jobs}
    t0 = time.perf_counter()
    final = {}
    while len(final) < len(names) and time.perf_counter() - t0 < 300:
        for j in e.status().ingest:
            if j.job in names and j.state in ("done", "rejected", "failed"):
                final[names[j.job]] = j
        time.sleep(0.2)
    for n in sorted(final):
        print(f"    {n}: {final[n].state}: {final[n].note}")
    c.expect(len(final) == 5 and all(j.state == "done" for j in final.values()), "all five files done")
    media = {m.id: m for m in e.list_media(LIBRARY)}
    channels = {n: json.loads(media[j.media].channels_json) for n, j in final.items()}
    roles = {n: [ch.get("role") for ch in v] for n, v in channels.items()}
    want = {"music.wav": ["FL", "FR"], "mix51.wav": ["FL", "FR", "FC", "LFE", "SL", "SR"], "phone.mp4": ["FL", "FR"], "dialogue.wav": [None],
            "recorder.wav": [None, None]}
    c.expect(roles == want, f"each track's role from its layout ({roles})")
    c.expect([ch.get("name") for ch in channels["recorder.wav"]] == ["Boom", "Lav 1"],
             "the recorder's tracks are named, not placed, though its file says stereo")

    print("== clips carry them")
    fresh(e, os.path.join(a.dir, "roles.ebproj"))
    key = {n: f"{LIBRARY}#{j.media}" for n, j in final.items()}
    clip = {n.split(".")[0]: e.add_clip(n.split(".")[0], key[n]) for n in final}
    tracks = {n: [(t["name"], t.get("role"), t.get("label")) for t in e.object(i)["props"]["editbrain.tracks"]] for n, i in clip.items()}
    c.expect(tracks["mix51"] == [(f"A{k + 1}", r, None) for k, r in enumerate(want["mix51.wav"])] and tracks["phone"] == [("V1", None, None), ("A1", "FL", None), ("A2", "FR", None)]
             and tracks["recorder"] == [("A1", None, "Boom"), ("A2", None, "Lav 1")], f"roles and names on clip tracks ({tracks['phone']}, {tracks['recorder']})")

    print("== a cut plays each item panned by its role")
    seq = e.add_sequence("roles", RATE)
    e.add_track(seq, "video", "V1")
    t = [e.add_track(seq, "audio", f"A{k}") for k in range(1, 7)]
    tl = lambda: e.timeline(seq)["tracks"]  # noqa: E731
    e.edit_source("overwrite", seq, clip["mix51"], [f"A{k}" for k in range(1, 7)], 0, 240 * F, 0)
    e.edit_source("overwrite", seq, clip["music"], ["A1", "A2"], 0, 240 * F, 240 * F)
    e.edit_source("overwrite", seq, clip["dialogue"], ["A1"], 0, 240 * F, 480 * F)
    e.edit_source("overwrite", seq, clip["recorder"], ["A1", "A2"], 0, 240 * F, 480 * F, patch={"A1": t[2], "A2": t[3]})
    e.edit_source("overwrite", seq, clip["phone"], ["V1", "A1", "A2"], 0, 200 * F, 720 * F, patch={"A1": t[0], "A2": t[1]})
    item = {}
    for tr in tl():
        for i in tr["items"]:
            if tr["kind"] == "Audio":
                item[(tr["name"], i["start"] // F)] = i["id"]
    e.play_sequence(seq)
    got = mixed(e, want=lambda g: len(g) == len(item))
    expect = {("A1", 0): (1, 0), ("A2", 0): (0, 1), ("A3", 0): (H, H), ("A4", 0): (0, 0), ("A5", 0): (H, 0), ("A6", 0): (0, H),
              ("A1", 240): (1, 0), ("A2", 240): (0, 1), ("A1", 480): (H, H), ("A3", 480): (H, H), ("A4", 480): (H, H),
              ("A1", 720): (1, 0), ("A2", 720): (0, 1)}
    bad = {k: tuple(round(x, 3) for x in got.get(item[k], (9, 9))) for k, v in expect.items() if not close(got.get(item[k], (9, 9)), v)}
    lanes = len(e.status().mix)
    c.expect(not bad and len(item) == len(expect), f"5.1 folded to stereo, stereo hard left and right, mono and mics in the middle; {len(item)} items in {lanes} lanes "
                                                   f"over 6 tracks{'; wrong: ' + str(bad) if bad else ''}")
    e.seek_frame(200)
    time.sleep(0.5)
    st0 = e.status()
    e.play()
    time.sleep(12)
    st = e.status()
    e.shuttle(0)
    c.expect(st.frame - st0.frame > 250 and not st.problems and st.audio.starved_frames == st0.audio.starved_frames,
             f"it plays across every cut: {st.frame - st0.frame} frames in 12 s, {len(st.problems)} problems, "
             f"{st.audio.starved_frames - st0.audio.starved_frames} starved")

    print("== each is only a default")
    dlg, boom, lfe, fl = item[("A1", 480)], item[("A3", 480)], item[("A4", 0)], item[("A1", 0)]
    e.seek_frame(400)
    e.play()
    time.sleep(0.5)
    f0, t0 = e.status().frame, time.perf_counter()
    e.set_property(dlg, "editbrain.pan", 0.5)
    got = mixed(e, want=lambda g: close(g.get(dlg, (9, 9)), pan(0.5)))
    c.expect(close(got[dlg], pan(0.5)) and close(got[fl], (1, 0)), f"an item's own pan, set while playing: {tuple(round(x, 3) for x in got[dlg])}")
    e.undo()
    got = mixed(e, want=lambda g: close(g.get(dlg, (9, 9)), (H, H)))
    c.expect(close(got[dlg], (H, H)), "undo puts it back")
    e.set_property(t[0], "editbrain.pan", 0.5)
    got = mixed(e, want=lambda g: close(g.get(dlg, (9, 9)), pan(0.5)))
    c.expect(close(got[dlg], pan(0.5)) and close(got[fl], pan(-0.5)), f"the track's pan moves its items: one with no role off the center, a left channel off its side ({tuple(round(x, 3) for x in got[fl])})")
    e.undo()
    e.set_property(PROJECT, "editbrain.role_mix", {"LFE": {"gain": 0.5, "pan": 0.0}, "SL": {"gain": 1.0, "pan": -1.0}})
    got = mixed(e, want=lambda g: close(g.get(lfe, (9, 9)), pan(0, 0.5)))
    c.expect(close(got[lfe], pan(0, 0.5)) and close(got[item[("A5", 0)]], (1, 0)), "the project's role mix: LFE brought in at half, surrounds at full")
    e.undo()
    tracks = e.object(clip["recorder"])["props"]["editbrain.tracks"]
    e.set_property(clip["recorder"], "editbrain.tracks", [dict(tracks[0], role="FL"), dict(tracks[1], role="FR")])
    got = mixed(e, want=lambda g: close(g.get(boom, (9, 9)), (1, 0)))
    c.expect(close(got[boom], (1, 0)) and close(got[item[("A4", 480)]], (0, 1)), "the recorder's two tracks made a stereo pair on its clip")
    # Each change of the number of lanes restarts the session where it is (holding it a
    # moment); it never goes back, and plays on at speed after.
    after = e.status().frame
    time.sleep(2)
    st = e.status()
    e.shuttle(0)
    c.expect(not st.problems and st.audio.starved_frames == st0.audio.starved_frames and after >= f0 and st.frame - after >= 2 * 24 * 0.9,
             f"all while playing: frame {f0} before the changes, {after} after, {st.frame} 2 s later; nothing starved, {len(st.problems)} problems")

    print("== play straight after a seek starts from the seek")
    starts = []
    for _ in range(3):
        e.seek_frame(100)
        time.sleep(0.3)
        e.seek_frame(400)
        e.play()
        time.sleep(0.3)
        e.pause()
        time.sleep(0.2)
        starts.append(e.status().frame)
    c.expect(all(400 < f < 420 for f in starts), f"seek to 400 and play at once, three times: stopped at {starts}")

    print("== the track's waveform is what it holds")
    w = e.waveform(0, 720 * F, 1920, track=t[0])
    x = e.waveform(0, 720 * F, 1920, track=t[0], exact=True)
    c.expect(list(w.min) == list(x.min) and list(w.max) == list(x.max) and max(w.max) > 0.1, f"A1 across its three items ({w.micros} us)")

    e.close_project()
    if c.fails:
        for f in c.fails:
            print("FAIL:", f)
        print("M7 roles check: FAIL")
        sys.exit(1)
    print("M7 roles check: PASS")


if __name__ == "__main__":
    main()
