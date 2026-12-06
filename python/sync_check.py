"""Sync and multicam check (docs/sync-multicam-spec.md), through the engine's socket only.

    .venv/bin/python python/sync_check.py --dir /tmp/sync

Step 1, the model and its commands, on the recorder-sound check's media (a camera file and
a recorder's WAV starting 72,037 samples before it, scripts/m7_sound_media.sh):
- AddDevice makes a camera and a recorder; SetDevice gives the clips them; SetSyncRole
  sets a device's role and a clip's own over it.
- AddMulticam by timecode puts both clips on the event clock 72,037 samples apart, the
  group's origin at the earliest; GetSyncMap reads the clips, devices and group back.
- SlipSource moves the camera by hand (method manual, locked) and every use follows: a
  cut of the group plays the camera that much later; one undo puts it back.
- AddAngle of a device starting earlier leaves the cut playing the same frame; the origin
  stays. SetAngleOrder, SetAudioPolicy (a scope that isn't one refused), SetEventRange.
- SplitGroup moves the cut onto the new group playing the same media at the same time.
- RemoveAngle leaves the cut in place, flagged (it says it has no angle).

Step 2, the sync report, on a generated shoot (scripts/sync_media.py: a recorder and
nine cameras, each there to test something): devices by serial (camera A's two files
one device) and by folder for the Pi cameras with no metadata, said; camera A flagged
record-run and its timecode not used; the 44.1 kHz sound said; camera B's drop-frame
timecode read; camera E's silent channel said, matched by its other; camera F's LTC
read from channel 2 and offered; the cameras with no timecode said; roles (recorder
sound, picture-only, the interview at 14:00 self-synced, camera A scratch); applied as
one undo step, every clip a device and a role, and one undo takes it back.

Step 3, solving: the recorder the master and the clock time of day; camera A's files
at 10:00:20 and 10:01:30 to the millisecond (the record-run one by its sound, 40 s from
what its timecode said); camera B with 44.1 kHz sound; the Pi camera with no timecode
at 10:00:05, its 150 ppm found; cameras E and F; the looping music flagged and not
placed; the interview left alone; the silent Pi camera left for a mark; the rate in the
sync map; every source file's checksum unchanged; one undo. Step 4: one group for the
shoot from the recorder's start with its six devices; a cut on camera A plays the
right moment, and one late on the drifting Pi camera starts on its fitted line.

Step 5's engine: a live pass from a script (latency 2 frames: each press made at once,
2 frames earlier, in the timeline as it plays), kept as a take, undone as one step;
the take applied to another cut makes the same cut; a punch-in (a press outside it
ignored, one inside stopping at its edge); two takes compared; a dropped pass leaving
nothing; stepping never landing on an angle with nothing under the piece, Esc dropping
the preview and Enter keeping it; a range switch over the whole cut. The grid: opened on
the source monitor ganged to the cut, six tiles numbered 1 to 6, each showing its camera
where it was recording and black where not, the cut's runs to outline, a switch keeping
the same grid, four a page making two pages, and let go when the source loads a clip.
Export: each multicam piece goes to OTIO and EDL as its camera's own clip (flattened),
and reading the OTIO back makes the same cut of the group again.
"""

import argparse
import os
import shutil
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "editbrain_api"))
from check_media import fresh_library  # noqa: E402
import check_media as CM  # noqa: E402
from editbrain.client import Engine, EngineError, test_media  # noqa: E402

SOURCES = test_media("m7s/src")
LIBRARIES = test_media("sync")
F = 705_600_000 * 1001 // 24000
S = 705_600_000 // 48000
SEC = 705_600_000
RATE = (24000, 1001)
LEAD = 72037


class Check:
    def __init__(self):
        self.fails = []

    def expect(self, ok, what):
        print(f"  {'ok' if ok else 'FAIL'}: {what}")
        if not ok:
            self.fails.append(what)


def refused(fn):
    try:
        fn()
    except EngineError as err:
        return str(err)
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--socket")
    ap.add_argument("--dir", required=True)
    a = ap.parse_args()
    os.makedirs(a.dir, exist_ok=True)
    os.makedirs(LIBRARIES, exist_ok=True)
    e = Engine(a.socket)
    c = Check()

    print("== media")
    for old in os.listdir(LIBRARIES):
        if old.startswith("lib"):
            shutil.rmtree(os.path.join(LIBRARIES, old), ignore_errors=True)
    library = fresh_library(LIBRARIES)
    e.clear_ingested()
    jobs = e.ingest(library, [os.path.join(SOURCES, "cam.mov"), os.path.join(SOURCES, "recorder.wav")])
    want = {j["job"] for j in jobs}
    t0 = time.perf_counter()
    done = {}
    while len(done) < len(want) and time.perf_counter() - t0 < 300:
        for j in e.status().ingest:
            if j.job in want and j.state in ("done", "rejected", "failed"):
                done[j.job] = j
        time.sleep(0.2)
    c.expect(len(done) == 2 and all(j.state == "done" for j in done.values()), "camera and recorder ingested")
    media = e.list_media(library)
    cam_m = next(m for m in media if m.frames > 0)
    rec_m = next(m for m in media if m.frames == 0)

    path = os.path.join(a.dir, "sync.ebproj")
    e.close_project()
    for ext in ("", "-wal", "-shm"):
        if os.path.exists(path + ext):
            os.remove(path + ext)
    shutil.rmtree(os.path.splitext(path)[0] + " Bins", ignore_errors=True)
    e.open_project(path)
    camera = e.add_clip("camera", f"{library}#{cam_m.id}")
    recorder = e.add_clip("recorder", f"{library}#{rec_m.id}")

    print("== devices and roles")
    cam_d = e.add_device("Cam A", "camera", serial="SN-1234")
    rec_d = e.add_device("Recorder", "recorder", reel="R01")
    e.set_device([camera], cam_d)
    e.set_device([recorder], rec_d)
    e.set_sync_role([cam_d], "scratch")
    sm = e.sync_map()
    clips = {x["id"]: x for x in sm["clips"]}
    c.expect(clips[camera]["device"] == cam_d and clips[camera]["role"] == "scratch" and clips[recorder]["role"] == "",
             f"clips have their devices; the camera takes its device's role ({clips[camera]['role']!r})")
    e.set_sync_role([camera], "self")
    c.expect(e.sync_map([camera])["clips"][0]["role"] == "self", "a clip's own role over its device's")
    c.expect(bool(refused(lambda: e.set_sync_role([camera], "loud"))), "a role that isn't one refused")
    devs = {d["id"]: d for d in e.sync_map()["devices"]}
    c.expect(devs[cam_d]["kind"] == "camera" and devs[cam_d]["serial"] == "SN-1234" and devs[rec_d]["reel"] == "R01", "devices keep their kind and identity")

    print("== a group by timecode")
    mc = e.add_multicam("scene", [camera, recorder])
    sm = e.sync_map()
    clips = {x["id"]: x for x in sm["clips"]}
    g = next(x for x in sm["groups"] if x["id"] == mc)
    gap = clips[camera]["sync"]["offset"] - clips[recorder]["sync"]["offset"]
    c.expect(gap == LEAD * S and clips[camera]["sync"]["method"] == "timecode", f"on the event clock {gap // S} samples apart (want {LEAD}), by timecode")
    c.expect(g["origin"] == clips[recorder]["sync"]["offset"] and [x["device"] for x in g["angles"]] == [cam_d, rec_d],
             "the group's origin at the earliest start; its angles are the devices")
    seq = e.add_sequence("cut", RATE)
    v1 = e.add_track(seq, "video", "V1")
    e.edit_source("overwrite", seq, mc, ["V1"], 200 * F, 240 * F, 0)

    def plays():
        it = next(t for t in e.timeline(seq)["tracks"] if t["id"] == v1)["items"][0]
        p = it.get("plays")
        return (p["media"], it["source_in"] + p["offset"]) if p else None, it
    before, item = plays()

    print("== slipping a source")
    e.slip_source(camera, 10 * F, lock=True)
    after, _ = plays()
    s = e.sync_map([camera])["clips"][0]["sync"]
    c.expect(after[1] == before[1] - 10 * F and s["locked"] and s["method"] == "manual", "slipped 10 frames later: the cut plays 10 frames earlier in it; locked, by hand")
    e.undo()
    c.expect(plays()[0] == before and not e.sync_map([camera])["clips"][0]["sync"]["locked"], "one undo puts it back")

    print("== changing the group moves no cut")
    early = e.add_device("Cam B", "camera")
    e.set_device([recorder], early)  # stands in for a camera that started first
    e.add_angle(mc, early, "")
    g = next(x for x in e.sync_map()["groups"] if x["id"] == mc)
    c.expect(plays()[0] == before and g["origin"] == clips[recorder]["sync"]["offset"] and g["angles"][-1]["name"] == "Cam B",
             "an angle added: the cut plays the same frame, the origin kept, named after its device")
    e.set_angle_order(mc, ["Cam B", "A", "B"])
    c.expect([x["name"] for x in next(x for x in e.sync_map()["groups"] if x["id"] == mc)["angles"]] == ["Cam B", "A", "B"], "angles in a new tile order")
    e.set_audio_policy(mc, {"scope": "video", "reference": "B"})
    c.expect(next(x for x in e.sync_map()["groups"] if x["id"] == mc)["audio_policy"]["reference"] == "B", "the audio policy kept")
    c.expect(bool(refused(lambda: e.set_audio_policy(mc, {"scope": "sideways"}))), "a scope that isn't one refused")
    e.set_event_range(mc, 0, 600 * F)

    print("== splitting and removing")
    g2 = e.split_group(mc, 100 * F)
    now, it = plays()
    c.expect(it["source"]["Clip"]["clip"] == g2 and now == before, "split: the cut plays the new group, the same media at the same time")
    e.remove_angle(g2, "A")
    now, it = plays()
    probs = [p for p in e.status().problems]
    c.expect(it["start"] == 0 and now is None, f"its angle removed: the cut left in place, playing nothing ({it.get('plays')})")
    e.undo()
    c.expect(plays()[0] == before, "undone: it plays again")

    clips = step2(e, c, a)
    with CM.preferences_kept(e, "multicam.latency_frames"):  # the live pass's latency (step5)
        step3(e, c, clips)

    if c.fails:
        print(f"Sync check: FAIL ({len(c.fails)})")
        return 1
    print("Sync check: PASS")
    return 0


def shoot(e, c, a):
    """The generated shoot (scripts/sync_media.py) ingested into a fresh library and a
    fresh project with a clip of each file: {file name: clip id}."""
    import subprocess
    root = test_media("sync")
    subprocess.run([sys.executable, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts", "sync_media.py"), root], check=True)
    src = os.path.join(root, "src")
    library = fresh_library(os.path.join(root, "libs"))
    e.clear_ingested()
    jobs = e.ingest(library, [src])
    want = {j["job"]: os.path.basename(j["source"]) for j in jobs}
    t0 = time.perf_counter()
    done = {}
    while len(done) < len(want) and time.perf_counter() - t0 < 900:
        for j in e.status().ingest:
            if j.job in want and j.state in ("done", "rejected", "failed"):
                done[j.job] = j
        time.sleep(0.3)
    c.expect(len(done) == len(want) == 10 and all(j.state == "done" for j in done.values()),
             f"the shoot's ten files ingested ({[(want[k], j.state, j.note) for k, j in done.items() if j.state != 'done']})")
    path = os.path.join(a.dir, "shoot.ebproj")
    e.close_project()
    for ext in ("", "-wal", "-shm"):
        if os.path.exists(path + ext):
            os.remove(path + ext)
    shutil.rmtree(os.path.splitext(path)[0] + " Bins", ignore_errors=True)
    e.open_project(path)
    clips = {}
    for m in e.list_media(library):
        name = os.path.basename(m.source)
        clips[name] = e.add_clip(os.path.splitext(name)[0], m.key)
    return clips


def step2(e, c, a):
    print("== step 2: the sync report")
    clips = shoot(e, c, a)
    t0 = time.perf_counter()
    r = e.ingest_check()
    took = time.perf_counter() - t0
    by = {x["id"]: x for x in r["clips"]}
    name = {v: k for k, v in clips.items()}
    items = {}
    for it in r["items"]:
        items.setdefault(it["check"], []).append(it)
    print(f"    {len(r['items'])} items in {took:.1f} s: " + "; ".join(f"{k} x{len(v)}" for k, v in items.items()))
    dev = {d["key"]: sorted(name[x] for x in d["clips"]) for d in r["devices"]}
    c.expect(dev.get("serial:FX6-1111") == ["a_1.mov", "a_2.mov"] and "serial:GH5-2222" in dev and "serial:F-6666" in dev,
             f"devices by serial: camera A's two files one device ({dev.get('serial:FX6-1111')})")
    c.expect(any(k.startswith("folder:pi-cam-3") for k in dev) and any(k.startswith("folder:pi-cam-4") for k in dev),
             "the Pi cameras, with no metadata, by their folders")
    ni = [name[x] for it in items.get("no device identity", []) for x in it["clips"]]
    c.expect("c.mov" in ni and "d.mov" in ni and "a_1.mov" not in ni, f"those without identity said ({sorted(ni)})")
    rr = sorted(name[x] for it in items.get("record-run camera", []) for x in it["clips"])
    c.expect(rr == ["a_1.mov", "a_2.mov"] and not by[clips["a_1.mov"]]["timecode_usable"], f"camera A flagged record-run, its timecode not used ({rr})")
    sr = items.get("sample rates differ", [])
    c.expect(sr and clips["b.mov"] in sr[0]["clips"] and "44.1 kHz" in sr[0]["detail"], "the 44.1 kHz sound said: resampled for analysis only")
    c.expect(by[clips["b.mov"]]["drop"] and by[clips["b.mov"]]["sample_rate"] == 44100, "camera B's drop-frame timecode and its sound's own rate read")
    e_ch = by[clips["e.mov"]]
    c.expect([ch["silent"] for ch in e_ch["channels"]] == [False, True] and e_ch["analysis_channel"] == "A1"
             and any(clips["e.mov"] in it["clips"] for it in items.get("silent or clipped channels", [])),
             f"camera E's silent channel 2 said; matched by A1 ({e_ch['analysis_channel']})")
    c.expect(by[clips["f.mov"]]["ltc"] == "10:01:00:00" and by[clips["f.mov"]]["analysis_channel"] == "A1",
             f"camera F's LTC on channel 2 read as 10:01:00:00 and offered; matched by channel 1 ({by[clips['f.mov']]['ltc']})")
    nt = sorted(name[x] for it in items.get("no timecode", []) for x in it["clips"])
    c.expect("c.mov" in nt and "d.mov" in nt and "f.mov" not in nt, f"no timecode: matched by sound over the whole overlap ({nt})")
    roles = {name[int(k)]: v for k, v in r["roles"].items()}
    c.expect(roles["recorder.wav"] == "sound" and roles["d.mov"] == "picture" and roles["self.mov"] == "self" and roles["a_1.mov"] == "scratch",
             f"roles: the recorder sound, the silent Pi picture, the 14:00 interview self-synced, camera A scratch ({roles})")
    made = e.apply_sync_report(r)
    sm = e.sync_map()
    with_dev = {name[x["id"]] for x in sm["clips"] if x["device"]}
    c.expect(len(with_dev) == 10 and len(made) == len(r["devices"]) and {x["role"] for x in sm["clips"]} >= {"sound", "picture", "self", "scratch"},
             f"applied as one step: every clip a device and a role ({len(with_dev)} clips, {len(made)} devices)")
    e.undo()
    c.expect(not any(x["device"] for x in e.sync_map()["clips"]), "one undo takes it all back")
    return clips


def checksums(paths):
    import hashlib
    out = {}
    for p in paths:
        h = hashlib.sha1()
        with open(p, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
        out[p] = h.hexdigest()
    return out


def step3(e, c, clips):
    print("== step 3: solving sync by sound")
    T0 = 10 * 3600 * SEC
    name = {v: k for k, v in clips.items()}
    e.apply_sync_report(e.ingest_check())
    lib_files = sorted({os.path.join(r, f) for r, _, fs in os.walk(os.path.join(test_media("sync"), "src")) for f in fs})
    before = checksums(lib_files)
    import threading
    box = {}
    t0 = time.perf_counter()
    th = threading.Thread(target=lambda: box.update(r=Engine(e.path).solve_sync()))
    th.start()
    waits = []
    time.sleep(0.2)
    while th.is_alive():
        t1 = time.perf_counter()
        e.status()
        waits.append(time.perf_counter() - t1)
        time.sleep(0.05)
    th.join()
    r = box["r"]
    took = time.perf_counter() - t0
    c.expect(len(waits) > 10 and max(waits) < 0.3, f"while it solves the engine answers everything else at once ({len(waits)} status reads, the slowest {max(waits or [0]) * 1000:.0f} ms)")
    by = {name[x["id"]]: x for x in r["clips"]}
    for n in sorted(by):
        x = by[n]
        print(f"    {n}: " + (f"{x['method']} at {(x['offset'] - T0) / SEC:.4f} s, {x.get('ppm', 0):+.1f} ppm, confidence {x.get('confidence')}" if x["placed"] else f"not placed: {x['why']}"))
    print(f"    solved in {took:.1f} s, {r['matches']} matches")
    c.expect(name[r["master"]] == "recorder.wav" and r["event_clock"] == "time of day", "the recorder is the master; the event clock is time of day")

    def at(n, secs, tol=0.001):
        x = by.get(n, {})
        return x.get("placed") and abs((x["offset"] - T0) / SEC - secs) <= tol
    c.expect(at("a_1.mov", 20) and by["a_1.mov"]["method"] == "audio", "camera A's first file at 10:00:20, to the millisecond")
    c.expect(at("a_2.mov", 90) and abs(by["a_2.mov"]["timecode_differs_ms"] - 40000) < 5,
             f"camera A's record-run file at 10:01:30 by its sound, not 10:00:50 by its timecode ({by['a_2.mov'].get('timecode_differs_ms')} ms apart)")
    c.expect(at("b.mov", 30), "camera B, its sound at 44.1 kHz, at 10:00:30")
    c.expect(at("c.mov", 5, 0.002) and abs(by["c.mov"]["ppm"] - 150) < 15,
             f"the Pi camera with no timecode at 10:00:05, its clock 150 ppm fast found ({by['c.mov'].get('ppm', 0):.1f} ppm)")
    c.expect(at("e.mov", 40) and at("f.mov", 60), "camera E by its one live channel at 10:00:40; camera F (LTC on its other) at 10:01:00")
    c.expect(not by["music.mov"]["placed"] and by["music.mov"].get("ambiguous"), f"the looping music flagged, not placed ({by['music.mov'].get('why')})")
    c.expect(not by["self.mov"]["placed"] and "self-synced" in by["self.mov"]["why"], "the self-synced interview left alone")
    c.expect(not by["d.mov"]["placed"] and "mark" in by["d.mov"]["why"], "the picture-only Pi camera with no timecode left for a mark")
    sm = {name[x["id"]]: x for x in e.sync_map()["clips"]}
    c.expect(sm["a_2.mov"]["sync"]["method"] == "audio" and abs(sm["c.mov"]["sync"]["rate"] - 1.00015) < 1.5e-5, "written to the sync map, with the rate")
    c.expect(checksums(lib_files) == before, "every source file's checksum unchanged")
    e.undo()
    c.expect(not any(x["sync"] for x in e.sync_map()["clips"]), "one undo takes the solve back")
    e.redo()

    print("== step 4: groups")
    g = e.build_groups(name="Shoot")["groups"]
    sm = e.sync_map()
    grp = next(x for x in sm["groups"] if x["id"] == g[0])
    devs = {d["id"]: d["name"] for d in sm["devices"]}
    angles = [devs[x["device"]] for x in grp["angles"]]
    c.expect(len(g) == 1 and grp["origin"] == T0 and len(angles) == 6 and angles[-1] == "recorder",
             f"one group for the shoot, from the recorder's start, its six devices as angles, the recorder last ({angles})")
    seq = e.add_sequence("shoot cut", RATE)
    v1 = e.add_track(seq, "video", "V1")
    a_name = next(x["name"] for x in grp["angles"] if devs[x["device"]].startswith("FX6"))
    c_name = next(x["name"] for x in grp["angles"] if devs[x["device"]] == "pi-cam-3")
    e.edit_source("overwrite", seq, g[0], ["V1"], 25 * SEC, 48 * F, 0)
    e.edit_source("overwrite", seq, g[0], ["V1"], 150 * SEC, 48 * F, 48 * F)
    its = next(t for t in e.timeline(seq)["tracks"] if t["id"] == v1)["items"]
    e.switch_angle(its[0]["id"], a_name)
    e.switch_angle(its[1]["id"], c_name)
    its = next(t for t in e.timeline(seq)["tracks"] if t["id"] == v1)["items"]
    p0, p1 = its[0]["plays"], its[1]["plays"]
    t0_ = (its[0]["source_in"] + p0["offset"]) / SEC
    t1_ = (its[1]["source_in"] + p1["offset"]) / SEC
    # The cuts' in points are on the sequence's frames: where each falls in its file.
    g0, g1 = its[0]["source_in"] / SEC, its[1]["source_in"] / SEC
    want0, want1 = g0 - 20, (g1 - 5) / 1.00015
    c.expect(abs(t0_ - want0) < 0.002, f"a cut on camera A at 10:00:{g0:.3f} plays {want0:.3f} s into its first file ({t0_:.4f})")
    c.expect(abs(t1_ - want1) < 0.002 and abs((g1 - 5) - want1) > 0.02,
             f"a cut on the drifting Pi camera at 10:02:{g1 - 120:.2f} starts on its line: {t1_:.4f} s into it (want {want1:.4f}; uncorrected {g1 - 5:.4f})")
    drift(e, c, g[0], grp, devs, clips)
    step5(e, c, g[0], grp, devs)


def drift(e, c, group, grp, devs, clips):
    print("== a drifting camera keeps with the clock the length of a piece")
    pi = next(x["name"] for x in grp["angles"] if devs[x["device"]] == "pi-cam-3")
    seq = e.add_sequence("drift", RATE)
    v1 = e.add_track(seq, "video", "V1")
    n = 3500  # about 146 s: 150 ppm is over half a frame by its end
    e.edit_source("overwrite", seq, group, ["V1"], 10 * SEC, n * F, 0)
    it = next(t for t in e.timeline(seq)["tracks"] if t["id"] == v1)["items"][0]
    e.switch_angle(it["id"], pi)
    it = next(t for t in e.timeline(seq)["tracks"] if t["id"] == v1)["items"][0]
    s_ = next(x for x in e.sync_map()["clips"] if x["id"] == clips["c.mov"])["sync"]
    e0 = grp["origin"] + it["source_in"]  # the piece's first frame on the event clock
    line = lambda k: int(((e0 + k * F - s_["offset"]) / s_["rate"]) // F)  # noqa: E731  the camera's frame on its fitted line
    start = (e0 - s_["offset"]) / s_["rate"]
    plain = lambda k: int((start + k * F) // F)  # noqa: E731  its frames one a timeline frame from the cut
    k = next(k for k in range(n - 1, 0, -1) if line(k) != plain(k))
    e.set_gang(False)
    e.set_monitor("record")
    e.play_sequence(seq)
    e.pause()
    shown = []
    for f in (0, k):
        e.seek_frame(f)
        t0 = time.time()
        while time.time() - t0 < 5:
            st = e.status()
            if st.frame == f and st.layers and st.layers[0].shown_frame >= 0:
                break
            time.sleep(0.05)
        time.sleep(0.2)
        shown.append(e.status().layers[0].shown_frame)
    c.expect(shown == [line(0), line(k)] and line(k) != plain(k),
             f"frame {k} of a {n}-frame piece on the 150 ppm Pi camera shows its frame on the clock's line, {line(k)}, not {plain(k)} ({shown})")


def step5(e, c, group, grp, devs):
    print("== step 5: live passes, takes, stepping")
    names = {devs[x["device"]]: x["name"] for x in grp["angles"]}
    A = next(v for k, v in names.items() if k.startswith("FX6"))
    B = next(v for k, v in names.items() if k.startswith("GH5"))
    Pi = names["pi-cam-3"]
    E = next(v for k, v in names.items() if k.startswith("E"))

    def cut(name):
        seq = e.add_sequence(name, RATE)
        v1 = e.add_track(seq, "video", "V1")
        # Group time 30 s to 90 s (10:00:30 to 10:01:30): B, Pi, E and mostly A cover it.
        e.edit_source("overwrite", seq, group, ["V1"], 30 * SEC, 1440 * F, 0)
        it = next(t for t in e.timeline(seq)["tracks"] if t["id"] == v1)["items"][0]
        e.switch_angle(it["id"], Pi)
        return seq, v1

    def runs(seq, v1):
        out = []
        for i in next(t for t in e.timeline(seq)["tracks"] if t["id"] == v1)["items"]:
            a = (i.get("props") or {}).get("editbrain.angle")
            if out and out[-1][1] == i["start"] and out[-1][2] == a:
                out[-1] = (out[-1][0], i["start"] + i["dur"], a)
            else:
                out.append((i["start"], i["start"] + i["dur"], a))
        return [(round(x / F), round(y / F), a) for x, y, a in out]

    seq, v1 = cut("live")
    e.set_preference("multicam.latency_frames", 2)
    st = e.begin_live_pass(seq, frm=0)
    c.expect(st["take"] == "Take 1" and st["latency_frames"] == 2, f"a live pass begins: Take 1, latency 2 frames ({st})")
    presses = [(242, B), (482, E), (722, Pi), (962, B)]
    got = [e.record_switch(a, time=f * F) for f, a in presses]
    c.expect([round(x["at"] / F) for x in got] == [240, 480, 720, 960] and all(x["applied"] for x in got),
             f"each press made at once, 2 frames earlier ({[round(x['at'] / F) for x in got]})")
    mid = runs(seq, v1)
    c.expect(mid == [(0, 240, Pi), (240, 480, B), (480, 720, E), (720, 960, Pi), (960, 1440, B)], f"the cuts are in the timeline as it plays ({mid})")
    end = e.end_live_pass(keep=True)
    take1 = end["take"]
    c.expect(end["kept"] and take1 and runs(seq, v1) == mid, "kept as a take")
    e.undo()
    c.expect(runs(seq, v1) == [(0, 1440, Pi)], "the whole pass undoes as one step")
    e.redo()
    seq2, v2 = cut("again")
    e.apply_take(take1, sequence=seq2)
    c.expect(runs(seq2, v2) == mid, f"the take applied to another cut makes the same cut: from a script, with no interface, as one recorded ({runs(seq2, v2)}; {e.takes(seq)['takes'][0]})")

    print("== punch-in and comparing takes")
    st = e.begin_live_pass(seq, punch=(600 * F, 840 * F))
    r1 = e.record_switch(E, time=300 * F)
    r2 = e.record_switch(A, time=652 * F)
    end2 = e.end_live_pass(keep=True)
    after = runs(seq, v1)
    c.expect(not r1["applied"] and r2["applied"] and after[:2] == mid[:2] and (480, 650, E) in after and (650, 840, A) in after
             and (840, 960, Pi) in after and after[-1] == (960, 1440, B),
             f"a punch-in: a press outside it ignored, the one inside it stops at its edge, the rest as it was ({after})")
    tk = e.takes(seq, a=take1, b=end2["take"])
    c.expect(len(tk["takes"]) == 2 and tk["diff"] and round(tk["diff"][0]["from"] / F) == 650 and round(tk["diff"][-1]["to"] / F) == 840,
             f"two takes listed; where they differ said ({[(round(d['from'] / F), d['a'], d['b']) for d in tk['diff']]})")
    e.begin_live_pass(seq)
    e.record_switch(B, time=100 * F)
    e.end_live_pass(keep=False)
    c.expect(runs(seq, v1) == after and len(e.takes(seq)["takes"]) == 2, "a pass dropped leaves nothing behind")

    print("== stepping")
    seq3, v3 = cut("step")
    e.switch_range(seq3, 0, 1440 * F, B)
    it = next(t for t in e.timeline(seq3)["tracks"] if t["id"] == v3)["items"][0]
    # At group time 60 s camera A is between its files: no coverage.
    e.cut_and_switch(seq3, 720 * F, B)
    late = next(i for i in next(t for t in e.timeline(seq3)["tracks"] if t["id"] == v3)["items"] if i["start"] == 720 * F)
    seen, skipped = set(), set()
    for _ in range(4):
        r = e.step_angle(late["id"], 1)
        e.commit()
        seen.add(r["preview"])
        skipped |= set(r["skipped"])
    c.expect(A not in seen, f"stepping never lands on camera A where it has nothing ({sorted(seen)}; skipped {sorted(skipped)})")
    before = runs(seq3, v3)
    r = e.step_angle(late["id"], -1)
    e.abort()
    c.expect(runs(seq3, v3) == before, f"Esc: the preview of {r['preview']} dropped")
    r = e.step_angle(late["id"], -1)
    e.commit()
    c.expect(runs(seq3, v3)[-1][2] == r["preview"], f"Enter: {r['preview']} kept")
    e.switch_range(seq3, 0, 1440 * F, E)
    c.expect(all(x[2] == E for x in runs(seq3, v3)), "a range switch over the whole cut")
    grid(e, c, seq, v1, runs, names, A)
    scopes(e, c, group, B, E, Pi)
    flatten(e, c, seq, v1, runs)
    synced_by_hand(e, c)


def synced_by_hand(e, c):
    print("== a synced clip by hand: by marks")
    by = {o["props"].get("editbrain.name"): o["id"] for o in e.objects(kinds="editbrain.clip")}
    cam, rec = by["b"], by["recorder"]
    shoot_bin = e.add_object("editbrain.bin", {"editbrain.name": "shoot", "editbrain.contents": [cam, rec]})
    e.set_marks(cam, mark_in=5 * SEC)
    e.set_marks(rec, mark_in=35 * SEC)  # camera B started at 10:00:30, the recorder at 10:00:00
    new = e.make_synced_clip(cam, rec, by_marks=True)
    o = e.object(new)
    tracks = {t["name"]: t for t in o["props"]["editbrain.tracks"]}
    rec_t = next(t for t in e.object(rec)["props"]["editbrain.tracks"] if t["name"] == "A1")
    c.expect(o["props"]["editbrain.name"] == "b (synced)" and set(tracks) == {"V1", "A1", "A2"} and tracks["A1"]["media"] == rec_t["media"]
             and tracks["A1"].get("offset", 0) == rec_t.get("offset", 0) + 30 * SEC and "scratch" in (tracks["A2"].get("label") or ""),
             f"Sync by marks: one clip, the camera's picture, the recorder's sound 30 s in as A1, the camera's sound as scratch A2 ({sorted(tracks)})")
    bins = [x for x in e.objects() if new in (x["props"].get("editbrain.contents") or [])]
    bins = [x for x in bins if x["id"] == shoot_bin and x["props"]["editbrain.contents"].index(new) == x["props"]["editbrain.contents"].index(cam) + 1]
    sm = {x["id"]: x for x in e.sync_map([cam, rec])["clips"]}
    c.expect(bins and all(sm[x]["sync"]["method"] == "manual" and sm[x]["sync"]["locked"] for x in (cam, rec))
             and sm[cam]["sync"]["offset"] - sm[rec]["sync"]["offset"] == 30 * SEC,
             f"beside the camera's clip in its bin; both on the clock by hand, locked, 30 s apart ({len(bins)} bins)")
    seq = e.add_sequence("synced", (30000, 1001))
    for k in ("video", "audio", "audio"):
        e.add_track(seq, k, "")

    def cut():
        before = {i["id"] for t in e.timeline(seq)["tracks"] for i in t["items"]}
        e.edit_source("overwrite", seq, new, ["V1", "A1", "A2"], 0, 150 * 1001 * SEC // 30000, 0)
        return {t["label"]: next(i for i in t["items"] if i["id"] not in before) for t in e.timeline(seq)["tracks"] if any(i["id"] not in before for i in t["items"])}
    first = cut()
    off = lambda it: bool((it.get("props") or {}).get("editbrain.off"))  # noqa: E731
    c.expect(not off(first["A1"]) and off(first["A2"]), "cut in, the recorder plays and the camera's scratch sound comes in turned off, one switch away")
    e.set_clip_audio(new, ["A1", "A2"])
    again = cut()
    c.expect(not off(again["A2"]) and off(first["A2"]) is True, "SetClipAudio on the clip: its next cut plays the scratch too; the cut already made kept as it was")
    e.set_clip_audio([again["A1"]["id"]], ["A2"])
    tl = {i["id"]: i for t in e.timeline(seq)["tracks"] for i in t["items"]}
    c.expect(off(tl[again["A1"]["id"]]) and not off(tl[again["A2"]["id"]]), "on a piece: turned off unless its source track plays")
    steps = 0
    while [x for x in e.objects(kinds="editbrain.clip") if x["id"] == new] and steps < 12:
        e.undo()
        steps += 1
    c.expect(steps == 9, f"each a step of its own: nine undos back to before the synced clip ({steps})")


def scopes(e, c, group, B, E, Pi):
    print("== picture, sound or both")
    seq = e.add_sequence("scopes", RATE)
    v = e.add_track(seq, "video", "V1")
    a1 = e.add_track(seq, "audio", "A1")
    e.edit_source("overwrite", seq, group, ["V1", "A1"], 30 * SEC, 480 * F, 0)

    def angles():
        tl = e.timeline(seq)["tracks"]
        out = {}
        for t in tl:
            if t["id"] in (v, a1):
                out["V" if t["id"] == v else "A"] = [(round(i["start"] / F), (i.get("props") or {}).get("editbrain.angle")) for i in t["items"]]
        return out
    start = angles()
    e.cut_and_switch(seq, 100 * F, B, "video")
    got = angles()
    c.expect(got["V"][-1] == (100, B) and got["A"] == start["A"], f"picture only: the sound goes on as it was ({got})")
    e.cut_and_switch(seq, 200 * F, E, "audio")
    got = angles()
    c.expect(got["A"][-1] == (200, E) and got["V"][-1] == (100, B), f"sound only: the picture stays on camera B ({got})")
    e.cut_and_switch(seq, 300 * F, Pi, "both")
    got = angles()
    c.expect(got["A"][-1] == (300, Pi) and got["V"][-1] == (300, Pi), f"both: picture and sound cut together ({got})")
    st = e.begin_live_pass(seq, frm=0, scope="audio")
    e.record_switch(B, time=400 * F)
    e.end_live_pass(keep=True)
    got = angles()
    c.expect(got["A"][-1] == (400 - e.preferences("multicam.latency_frames").get("multicam.latency_frames", 0), B) and got["V"][-1] == (300, Pi),
             f"a live pass of the sound only leaves the picture be ({got})")


def flatten(e, c, seq, v1, runs):
    print("== export flattens; the way back makes the groups again")
    out = os.path.join(LIBRARIES, "out")
    shutil.rmtree(out, ignore_errors=True)
    os.makedirs(out)
    clip_names = {o["id"]: o["props"].get("editbrain.name") for o in e.objects(kinds="editbrain.clip")}
    r = e.export_interchange(seq, os.path.join(out, "live.otio"))
    notes = {n["what"]: n for n in r["report"]["notes"]}
    flat = next((n for w, n in notes.items() if w.startswith("Multicam pieces sent as the clips of their angles")), None)
    c.expect(flat and flat["count"] == len(next(t for t in e.timeline(seq)["tracks"] if t["id"] == v1)["items"]) and not any("offline" in w for w in notes), f"OTIO: every multicam piece sent as its angle's clip, none offline ({list(notes)})")
    import json as J
    doc = J.load(open(os.path.join(out, "live.otio"), encoding="utf-8"))

    def clips_of(node):
        if isinstance(node, dict):
            if node.get("OTIO_SCHEMA", "").startswith("Clip"):
                yield node
            for v in node.values():
                yield from clips_of(v)
        elif isinstance(node, list):
            for v in node:
                yield from clips_of(v)
    names = [x.get("name") for x in clips_of(doc)]
    c.expect(names and all(n in clip_names.values() for n in names), f"its clips are the cameras' own clips ({names})")
    e.export_interchange(seq, os.path.join(out, "live.edl"))
    edl = open(os.path.join(out, "live.edl"), encoding="utf-8").read()
    c.expect("FROM CLIP NAME" in edl and all(f"FROM CLIP NAME: {n}" in edl for n in set(names)), "the EDL names each camera's clip")
    back = e.import_interchange(os.path.join(out, "live.otio"), name="live again")
    v = next(t["id"] for t in e.timeline(back["sequence"])["tracks"] if t["kind"] == "Video")
    c.expect(runs(back["sequence"], v) == runs(seq, v1) and not back["missing"], f"read back: the same cut, of the group again ({runs(back['sequence'], v)[:3]}...)")


def save_png(path, px, w, h):
    import struct
    import zlib
    rows = bytearray()
    for y in range(h):
        rows.append(0)
        row = px[y * w * 4:(y + 1) * w * 4]
        rows.extend(max(0, min(255, int(v * 255 + 0.5))) for i, v in enumerate(row) if i % 4 != 3)

    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    with open(path, "wb") as f:
        f.write(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(bytes(rows), 6)) + chunk(b"IEND", b""))


def grid(e, c, seq, v1, runs, names, A):
    print("== the grid")
    st = lambda role: next(m for m in e.status().monitors if m.monitor == {"record": 1, "source": 2}[role])  # noqa: E731

    def until(f, s=5.0):
        end = time.time() + s
        while time.time() < end:
            if f():
                return True
            time.sleep(0.05)
        return False

    e.set_gang(False)
    e.set_monitor("record")
    e.play_sequence(seq)
    e.pause()
    e.seek_frame(732)
    g = e.open_multicam_grid(seq, layout=9)
    keys = {t["angle"]: t["key"] for t in g["tiles"]}
    rec = names["recorder"]
    c.expect(g["open"] and g["pages"] == 1 and len(g["tiles"]) == 6 and [t["key"] for t in g["tiles"]] == [1, 2, 3, 4, 5, 6]
             and next(t for t in g["tiles"] if t["angle"] == rec)["sound_only"],
             f"the grid opens on the source monitor: six tiles on one page, numbered 1 to 6, the recorder's sound only ({[(t['key'], t['angle']) for t in g['tiles']]})")
    c.expect(st("record").ganged and st("source").ganged and until(lambda: st("source").frame == 732),
             f"ganged to the record monitor at no offset (source at {st('source').frame})")
    c.expect(not any(a <= 732 < b for a, b in g["coverage"][A]) and any(a <= 732 < b for a, b in g["coverage"][names["pi-cam-3"]]),
             "camera A has no picture between its files; the Pi camera has")
    c.expect([tuple(x) for x in g["cut"]] == runs(seq, v1), f"the cut's runs, to outline each tile as it plays ({g['cut'][:3]}...)")
    # Each tile's middle on the source monitor's canvas: picture where its camera was
    # recording, black where it wasn't (camera A between files, the recorder).
    e.set_monitor("source")
    e.pause()
    e.seek_frame(732)
    until(lambda: st("source").frame == 732 and not st("source").playing and not st("record").playing)

    def lit(t):
        x0, y0, w, h = t["rect"]
        for _ in range(50):  # parked: a moment after the seek lands
            try:
                px = e.read_pixels(int((x0 + w / 2) * 1920) - 8, int((y0 + h / 2) * 1080) - 8, 16, 16, originals=True)
                break
            except EngineError:
                time.sleep(0.1)
        return sum(px[i] + px[i + 1] + px[i + 2] for i in range(0, len(px), 4)) / (len(px) / 4) > 0.15
    shown = {t["angle"]: lit(t) for t in g["tiles"]}
    pics = [x for x in e.status().layers if x.width > 0 and x.media and not x.media.startswith("editbrain:")]
    c.expect(pics and all(x.screen_width <= 1920 / 3 + 2 for x in pics),
             f"each tile's layer is sized for its tile, so its proxy is chosen for that size ({sorted({x.screen_width for x in pics})} px wide)")
    if os.environ.get("SYNC_GRID_PNG"):  # a look at it: SYNC_GRID_PNG=/path/grid.png
        save_png(os.environ["SYNC_GRID_PNG"], e.read_pixels(0, 0, 1920, 1080, originals=True), 1920, 1080)
    c.expect(not shown[A] and not shown[rec] and all(v for k, v in shown.items() if k not in (A, rec)),
             f"each tile shows its camera where it was recording, black where not ({shown})")
    e.set_monitor("record")
    e.seek_frame(300)
    c.expect(until(lambda: st("source").frame == 300), "a seek on the cut moves the grid with it")
    before = e.multicam_grid()
    e.cut_and_switch(seq, 400 * F, A)
    after = e.multicam_grid()
    c.expect(after["open"] and after["tiles"] == before["tiles"] and [400, 480, A] in after["cut"],
             f"a switch in the cut: the same grid, the new run outlined ({[x for x in after['cut'] if x[0] == 400]})")
    e.undo()
    p2 = e.open_multicam_grid(seq, layout=4, page=1)
    c.expect(p2["pages"] == 2 and [t["key"] for t in p2["tiles"]] == [5, 6], f"four a page: page 2 holds tiles 5 and 6 ({[t['key'] for t in p2['tiles']]})")
    e.set_monitor("source")
    e.play_clip(next(iter(e.sync_map()["clips"]))["id"])
    c.expect(not e.multicam_grid()["open"], "the source monitor loading something else lets the grid go")
    e.set_monitor("record")


if __name__ == "__main__":
    sys.exit(main())
