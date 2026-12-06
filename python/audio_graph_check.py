"""Audio inserts (docs/compositing-audio-spec.md, the audio effects architecture, part 1):
effects on a sound item's chain and a sound track's, heard in what is rendered (made as
playback makes it), with their latency made up.

    .venv/bin/python python/audio_graph_check.py --dir /tmp/audio-graph

- A clip insert (Amplify -6 dB) halves the item's level; bypassed, it is as it was; undo
  takes it off; GetInserts and GetEffectKinds say what there is.
- A track insert (-12 dB) on a panned track: a quarter of its level, still on its side; the
  track's fader after it.
- An insert's keyframed setting follows its keys (in the clip's time); taking the insert off
  takes its keyframes with it.
- Latency: the same click track on two tracks, one hard left and one hard right, one
  through a noise reducer (an STFT's 2048 samples of latency): the clicks line up to the
  sample in the render.
- A/B snapshots: a chain kept as A and as B, each recalled (an item's and a bus's).
- Buses (part 2): a track routed to a bus at half; a bus insert and a master insert; a
  soloed bus leaves out the tracks fed straight to the master; a noise reducer on a bus
  lines up too; a 5.1 master folds down to stereo at the same level; meters say each
  track's and bus's level as it plays; taking a bus away puts its tracks back.
- A change while playing (part 3): an insert's gain moved back and forth while a tone
  plays, the speakers' sound recorded (PipeWire's monitor of the default output): no step
  in it anywhere, each change crossfaded in.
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
from editbrain.client import Engine, EngineError, test_media  # noqa: E402
from m8_colour_check import Check  # noqa: E402

LIBRARIES = test_media("audio-graph")
FLICKS = 705_600_000
F = FLICKS // 25
SR = 48_000


def ffmpeg(*args):
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", *args], check=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--socket")
    a = ap.parse_args()
    c = Check()
    e = Engine(a.socket)
    d = os.path.abspath(a.dir)
    shutil.rmtree(d, ignore_errors=True)
    os.makedirs(d)
    tone, clicks = os.path.join(d, "tone.mov"), os.path.join(d, "clicks.mov")
    # 8 s of picture with a 1 kHz tone; and the same with a click every half second (at 0.25 s).
    ffmpeg("-f", "lavfi", "-i", "color=c=gray:s=320x180:r=25:d=8", "-f", "lavfi", "-i", "sine=frequency=1000:sample_rate=48000:duration=8",
           "-c:v", "prores_ks", "-profile:v", "0", "-c:a", "pcm_s24le", "-shortest", tone)
    ffmpeg("-f", "lavfi", "-i", "color=c=gray:s=320x180:r=25:d=8", "-f", "lavfi", "-i", "aevalsrc='if(eq(mod(n\\,24000)\\,12000)\\,0.8\\,0)':s=48000:d=8",
           "-c:v", "prores_ks", "-profile:v", "0", "-c:a", "pcm_s24le", "-shortest", clicks)
    library = fresh_library(LIBRARIES)
    keys = {}
    for path in (tone, clicks):
        job = e.ingest(library, [path])[0]
        t0, j = time.time(), None
        while time.time() - t0 < 120:
            j = next((j for j in e.status().ingest if j.library == job["library"] and j.job == job["job"]), None)
            if j and j.state in ("done", "rejected", "failed"):
                break
            time.sleep(0.2)
        c.expect(j is not None and j.state == "done", f"{os.path.basename(path)} came in ({j and j.state} {j and j.note})")
        keys[path] = j.key
    e.open_project(os.path.join(d, "graph.ebp"))
    tclip, cclip = e.add_clip("tone", keys[tone]), e.add_clip("clicks", keys[clicks])
    seq = e.add_sequence("Graph", (25, 1), size=(320, 180))
    a1, a2 = e.add_track(seq, "audio", "A1"), e.add_track(seq, "audio", "A2")
    e.edit_source("overwrite", seq, tclip, ["A1"], 0, 100 * F, 0, patch={"A1": a1})

    def items(track):
        return next(t for t in e.timeline(seq)["tracks"] if t["id"] == track)["items"]

    n = [0]

    def render(frm=0, to=100):
        """The sequence's sound, rendered: (left, right) as float arrays."""
        n[0] += 1
        out = os.path.join(d, f"mix{n[0]}.wav")
        job = e.render(seq, "WAV stereo", frm, to, path=out)
        t0 = time.time()
        while time.time() - t0 < 60:
            r = next((r for r in e.status().renders if r.id == job), None)
            if r and r.state in ("done", "failed", "cancelled"):
                break
            time.sleep(0.05)
        raw = subprocess.run(["ffmpeg", "-loglevel", "error", "-i", out, "-f", "f32le", "-"], capture_output=True, check=True).stdout
        v = np.frombuffer(raw, np.float32).reshape(-1, 2)
        return v[:, 0].copy(), v[:, 1].copy()

    def rms(v, a=SR // 2, b=SR * 3):
        return float(np.sqrt(np.mean(v[a:b].astype(np.float64) ** 2)))

    print("== a clip insert")
    item = items(a1)[0]["id"]
    l0, r0 = render()
    base = rms(l0) + rms(r0)
    c.expect(base > 0.05, f"the tone plays ({base:.3f})")
    kinds = [k for k in e.effect_kinds() if k["format"] == "native"]  # plugins after them (plugins_check)
    eq = next((k for k in kinds if k["kind"] == "parametric_eq"), None)
    c.expect(len(kinds) >= 40 and eq and eq["params"],
             f"GetEffectKinds: {len(kinds)} effects, the parametric EQ with {len(eq['params']) if eq else 0} settings")
    fx = e.add_insert(item, "amplify", params={"gain": -6.0})
    got = e.inserts(item)
    c.expect(got["inserts"] and got["inserts"][0]["id"] == fx and got["inserts"][0]["params"] == {"gain": -6.0} and got["inserts"][0]["on"],
             f"GetInserts: the insert, its setting ({got})")
    l, r = render()
    ratio = (rms(l) + rms(r)) / base
    c.expect(abs(ratio - 0.501) < 0.01, f"Amplify -6 dB on the item: {ratio:.3f} of its level (0.501)")
    e.set_insert(item, fx, on=False)
    l, r = render()
    c.expect(abs((rms(l) + rms(r)) / base - 1) < 0.002, f"bypassed: as it was ({(rms(l) + rms(r)) / base:.4f})")
    e.set_insert(item, fx, on=True)
    e.undo()
    c.expect(not e.inserts(item)["inserts"][0]["on"], "undo: one step back (bypassed again)")
    e.undo()
    c.expect(e.inserts(item)["inserts"][0]["on"], "and another (on)")
    try:
        e.add_insert(item, "no_such_effect")
        c.expect(False, "an unknown effect is refused")
    except EngineError as ex:
        c.expect("no audio effect" in str(ex), f"an unknown effect is refused ({ex})")
    try:
        e.set_insert(item, fx, params={"nope": 1})
        c.expect(False, "an unknown setting is refused")
    except EngineError as ex:
        c.expect("no setting" in str(ex), f"an unknown setting is refused ({ex})")

    print("== A/B snapshots")
    e.store_chain_snapshot(item, "a")
    e.set_insert(item, fx, params={"gain": -20.0})
    e.store_chain_snapshot(item, "b")
    e.recall_chain_snapshot(item, "a")
    a_gain = e.inserts(item)["inserts"][0]["params"]["gain"]
    e.recall_chain_snapshot(item, "b")
    b_gain = e.inserts(item)["inserts"][0]["params"]["gain"]
    c.expect((a_gain, b_gain) == (-6.0, -20.0), f"A and B kept and recalled ({a_gain}, {b_gain})")
    e.recall_chain_snapshot(item, "a")
    bsnap = e.add_bus(seq, "Snap")
    e.add_insert(seq, "amplify", params={"gain": -3.0}, bus=bsnap)
    e.store_chain_snapshot(seq, "a", bus=bsnap)
    e.remove_insert(seq, e.inserts(seq, bus=bsnap)["inserts"][0]["id"], bus=bsnap)
    e.recall_chain_snapshot(seq, "a", bus=bsnap)
    c.expect(len(e.inserts(seq, bus=bsnap)["inserts"]) == 1, "and a bus's")
    e.remove_bus(seq, bsnap)

    print("== keyframes on an insert's setting")
    # The item from clip time 0: Amplify's gain falls from 0 dB at 1 s to -20 dB at 3 s.
    e.set_property(item, "editbrain.keys", {f"insert.{fx}.gain": [{"at": SR * 0, "v": 0.0}, {"at": 1 * FLICKS, "v": 0.0}, {"at": 3 * FLICKS, "v": -20.0}]})
    l, r = render()
    early, late = rms(l, SR // 4, SR * 3 // 4), rms(l, SR * 3 + SR // 4, SR * 3 + SR * 3 // 4)
    c.expect(abs(late / early - 0.1) < 0.01, f"the gain follows its keys: {20 * np.log10(late / early):.1f} dB later than at the start (-20)")
    e.remove_insert(item, fx)
    props = items(a1)[0]["props"]
    c.expect(not e.inserts(item)["inserts"] and not any(k.startswith("insert.") for k in (props.get("editbrain.keys") or {})),
             f"taken off, its keyframes with it ({props.get('editbrain.keys')})")
    l, r = render()
    c.expect(abs((rms(l) + rms(r)) / base - 1) < 0.002, "and the sound as it was")

    print("== a track insert")
    e.set_property(a1, "editbrain.pan", -1.0)
    l, r = render()
    left = rms(l)
    c.expect(left > 0.05 and rms(r) < 1e-4, f"the track panned hard left ({left:.3f}, right {rms(r):.5f})")
    tfx = e.add_insert(a1, "amplify", params={"gain": -12.0})
    l, r = render()
    c.expect(abs(rms(l) / left - 0.251) < 0.005 and rms(r) < 1e-4, f"Amplify -12 dB on the track: {rms(l) / left:.3f} of its level (0.251), still on its side")
    e.set_property(a1, "editbrain.gain", 0.5)
    l, r = render()
    c.expect(abs(rms(l) / left - 0.1255) < 0.003, f"its fader after the insert: half again ({rms(l) / left:.4f})")
    e.set_property(a1, "editbrain.gain", remove=True)
    e.remove_insert(a1, tfx)
    e.set_property(a1, "editbrain.pan", remove=True)

    print("== latency made up")
    e.edit_source("overwrite", seq, cclip, ["A1"], 0, 100 * F, 0, patch={"A1": a1})
    e.edit_source("overwrite", seq, cclip, ["A1"], 0, 100 * F, 0, patch={"A1": a2})
    e.set_property(a1, "editbrain.pan", -1.0)
    e.set_property(a2, "editbrain.pan", 1.0)
    dn = e.add_insert(items(a2)[0]["id"], "denoise", params={"reduction": 0.0})
    lat = e.inserts(items(a2)[0]["id"])["latency"]
    l, r = render()
    peaks = lambda v: [int(np.argmax(np.abs(v[k * SR // 2: (k + 1) * SR // 2]))) + k * SR // 2 for k in range(1, 6)]  # noqa: E731
    pl, pr = peaks(l), peaks(r)
    c.expect(lat >= 1024 and pl == pr and pl[0] == SR // 2 + SR // 4, f"through a noise reducer ({lat} samples of latency) the clicks are where they are untouched, to the sample ({pr} against {pl})")
    lt = e.latency(seq)
    c.expect(lt["total"] == 0 and any(t["items"] == lat for t in lt["tracks"]), f"GetLatency: the item's {lat}, nothing held back ({lt})")
    e.remove_insert(items(a2)[0]["id"], dn)

    print("== buses")
    # The clicks on A1 (left, to the master) and A2 (right); a bus for A2.
    l0, r0 = render()
    pl0, pr0 = float(np.abs(l0).max()), float(np.abs(r0).max())
    bus = e.add_bus(seq, "Effects")
    e.set_route(a2, bus)
    got = e.buses(seq)
    c.expect(got["buses"][0]["id"] == bus and got["buses"][0]["tracks"] == [a2] and a1 in got["master"]["tracks"], f"GetBuses: A2 feeds {bus}, A1 the master ({got})")
    l, r = render()
    c.expect(abs(float(np.abs(r).max()) / pr0 - 1) < 0.01 and abs(float(np.abs(l).max()) / pl0 - 1) < 0.01, "routed through a plain bus: as it was")
    e.set_fader(seq, 0.5, bus=bus)
    l, r = render()
    c.expect(abs(float(np.abs(r).max()) / pr0 - 0.5) < 0.01 and abs(float(np.abs(l).max()) / pl0 - 1) < 0.01, f"the bus's fader at half: A2 at {float(np.abs(r).max()) / pr0:.3f}, A1 as it was")
    bfx = e.add_insert(seq, "amplify", params={"gain": -6.0}, bus=bus)
    l, r = render()
    c.expect(abs(float(np.abs(r).max()) / pr0 - 0.2506) < 0.005, f"a bus insert (-6 dB): {float(np.abs(r).max()) / pr0:.4f} (0.25)")
    mfx = e.add_insert(seq, "amplify", params={"gain": -6.0}, bus="master")
    l, r = render()
    c.expect(abs(float(np.abs(l).max()) / pl0 - 0.501) < 0.005 and abs(float(np.abs(r).max()) / pr0 - 0.1256) < 0.004, f"a master insert (-6 dB) on all of it: A1 {float(np.abs(l).max()) / pl0:.3f}, A2 {float(np.abs(r).max()) / pr0:.4f}")
    e.remove_insert(seq, mfx, bus="master")
    e.remove_insert(seq, bfx, bus=bus)
    e.set_bus(seq, bus, solo=True)
    l, r = render()
    c.expect(float(np.abs(l).max()) < 1e-5 and float(np.abs(r).max()) > 0.1, "the bus soloed: the tracks fed straight to the master left out")
    e.set_bus(seq, bus, solo=False)
    try:
        e.set_bus(seq, "master", mute=True)
        c.expect(False, "the master can't be muted")
    except EngineError as ex:
        c.expect("master" in str(ex), f"the master can't be muted ({ex})")
    e.set_fader(seq, 1.0, bus=bus)
    dn = e.add_insert(seq, "denoise", params={"reduction": 0.0}, bus=bus)
    l, r = render()
    c.expect(peaks(l) == peaks(r), f"a noise reducer on the bus: its clicks line up with A1's ({peaks(r)} against {peaks(l)})")
    e.remove_insert(seq, dn, bus=bus)
    e.set_bus(seq, "master", layout="5.1")
    l, r = render()
    c.expect(abs(float(np.abs(l).max()) / pl0 - 1) < 0.01 and abs(float(np.abs(r).max()) / pr0 - 1) < 0.01, "a 5.1 master folds down to the stereo output: the front pair as it was")
    e.set_bus(seq, "master", layout="stereo")

    print("== meters through buses")
    e.set_monitor("record")
    e.play_sequence(seq, size=(320, 180))
    e.seek_frame(0)
    time.sleep(0.3)
    e.meters()
    e.play()
    seen = {}
    t0 = time.time()
    while time.time() - t0 < 2.0:
        m = e.meters()
        for t in m.tracks:
            seen[f"track:{t.track}"] = max(seen.get(f"track:{t.track}", 0), t.peak)
        for b in m.buses:
            seen[f"bus:{b.bus}"] = max(seen.get(f"bus:{b.bus}", 0), b.peak)
        time.sleep(0.1)
    e.pause()
    c.expect(seen.get(f"bus:{bus}", 0) > 0.3 and seen.get("bus:master", 0) > 0.3 and seen.get(f"track:{a1}", 0) > 0.3 and seen.get(f"track:{a2}", 0) > 0.3,
             f"while it plays, each track's and bus's meter ({ {k: round(v, 2) for k, v in seen.items()} })")
    e.remove_bus(seq, bus)
    c.expect(not e.buses(seq)["buses"] and "editbrain.bus" not in next(t for t in e.timeline(seq)["tracks"] if t["id"] == a2).get("props", {}), "the bus taken away, A2 back to the master")
    l, r = render()
    c.expect(abs(float(np.abs(r).max()) / pr0 - 1) < 0.01, "and as it was")

    print("== a change while playing")
    sink = subprocess.run(["pactl", "get-default-sink"], capture_output=True, text=True).stdout.strip() if shutil.which("pactl") else ""
    if not sink or not shutil.which("parec"):
        print("  (skipped: no PipeWire output to record)")
    else:
        e.edit_source("overwrite", seq, tclip, ["A1"], 0, 100 * F, 0, patch={"A1": a1})
        e.set_property(a1, "editbrain.pan", remove=True)
        e.set_property(a2, "editbrain.pan", remove=True)
        for it in items(a2):
            e.set_property(it["id"], "editbrain.off", True)
        g = e.add_insert(items(a1)[0]["id"], "amplify", params={"gain": 0.0})
        raw = os.path.join(d, "heard.raw")
        rec = subprocess.Popen(["parec", f"--device={sink}.monitor", "--format=float32le", "--rate=48000", "--channels=2", "--raw", raw])
        e.seek_frame(10)
        time.sleep(0.4)
        e.play()
        time.sleep(0.8)
        for k in range(6):
            e.set_insert(items(a1)[0]["id"], g, params={"gain": -12.0 if k % 2 == 0 else 0.0})
            time.sleep(0.35)
        e.pause()
        time.sleep(0.3)
        rec.terminate()
        rec.wait()
        v = np.fromfile(raw, np.float32).reshape(-1, 2)[:, 0].astype(np.float64)
        loud = np.abs(v) > 0.01
        if loud.sum() < SR:
            print(f"  (skipped: the output's monitor heard nothing: {int(loud.sum())} samples)")
        else:
            first, last = np.argmax(loud), len(loud) - np.argmax(loud[::-1])
            body = v[first + 2400: last - 2400]
            d2 = np.abs(body[2:] - 2 * body[1:-1] + body[:-2])
            levels = [float(np.sqrt(np.mean(body[i:i + 4800] ** 2))) for i in range(0, len(body) - 4800, 4800)]
            moved = max(levels) / max(min(levels), 1e-9)
            c.expect(moved > 2.5 and float(d2.max()) < 0.01,
                     f"the gain moved 6 times while playing ({20 * np.log10(moved):.0f} dB between its levels), heard with no step: largest bend {float(d2.max()):.4f} (a tone's own about {0.017 * max(levels) * 1.414:.4f})")
        e.remove_insert(items(a1)[0]["id"], g)

    print(f"Audio graph check: {'FAIL' if c.fails else 'PASS'}")
    return 1 if c.fails else 0


if __name__ == "__main__":
    sys.exit(main())
