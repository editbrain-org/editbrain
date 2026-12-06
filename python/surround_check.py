"""A surround output (docs/audio-engine.md): the mix made in 5.1 for a device of six
channels, each track placed by its surround panner, each channel where the device has it.

    .venv/bin/python python/surround_check.py --dir /tmp/surround

Needs PipeWire's pactl and parec: a six-channel sink of the check's own is made
(nothing is heard), the engine's stream moved to it, and what arrives on each of its
channels recorded from its monitor. Skipped, saying so, where they are missing.

A 1 kHz tone on A1 of a sequence whose master bus is 5.1, the preference audio.output
set to "5.1":
- The engine opens a six-channel output and says so (status audio.output).
- Hard left, in front: the tone on the front left alone. Centered with Center at 1: on
  the center alone. Back right: on the back right alone. An LFE send: on the LFE too,
  at its gain. Each as the panner's arithmetic says (the power the same), and on the
  channel the device names, not another.
- GetMeters gives each channel's level, and the left and right as folded down.
- The speaker test sounds noise from the one speaker named, parked, and stops.
- Rendered as WAV 5.1 the file has six channels, each holding what the panner says;
  as WAV stereo, the same mix folded down, with this machine's output still 5.1.
- With keyframes on its pan, depth, Center and LFE send, a track moves about the room
  as they say, the center speaker used on the way, with no step.
- With a stereo master the mix is in the front left and right alone.
- audio.output back to stereo: a two-channel output again, the tone as its pan says.
"""

import argparse
import json
import math
import os
import shutil
import subprocess
import sys
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
import check_media as CM  # noqa: E402
from editbrain.client import Engine  # noqa: E402
from m8_colour_check import Check  # noqa: E402

FLICKS = 705_600_000
F = FLICKS // 24
SINK = "editbrain_surround_check"
NAMES = ["front left", "front right", "center", "LFE", "back left", "back right"]
DEPTH, CENTER, LFE = "editbrain.pan_depth", "editbrain.pan_center", "editbrain.lfe"


def pactl(*args):
    return subprocess.run(["pactl", *args], capture_output=True, text=True, timeout=20)


def engine_inputs():
    """The engine's streams, as PipeWire lists them: their numbers."""
    r = pactl("-f", "json", "list", "sink-inputs")
    try:
        rows = json.loads(r.stdout or "[]")
    except ValueError:
        return []
    return [i["index"] for i in rows if "editbrain-engine" in (i.get("properties") or {}).get("application.process.binary", "") or "editbrain-engine" in (i.get("properties") or {}).get("application.name", "")]


def where():
    """Which sink each of the engine's streams plays into, and whether it is held: {number: (sink, corked)}."""
    r = pactl("-f", "json", "list", "sink-inputs")
    try:
        rows = json.loads(r.stdout or "[]")
    except ValueError:
        return {}
    mine = set(engine_inputs())
    return {i["index"]: (i.get("sink"), i.get("corked")) for i in rows if i["index"] in mine}


def sink_number():
    r = pactl("-f", "json", "list", "short", "sinks")
    try:
        return next((x["index"] for x in json.loads(r.stdout or "[]") if x.get("name") == SINK), None)
    except ValueError:
        return None


def record(seconds=0.5, channels=6):
    """What arrives at the check's sink, a channel a column: the last `seconds` of a
    recording a second longer (the monitor takes a moment to start)."""
    cmd = ["parec", f"--device={SINK}.monitor", f"--channels={channels}", "--channel-map=front-left,front-right,front-center,lfe,rear-left,rear-right", "--format=float32le", "--rate=48000", "--raw"]
    try:
        raw = subprocess.run(cmd, capture_output=True, timeout=seconds + 1.0).stdout
    except subprocess.TimeoutExpired as ex:
        raw = ex.stdout or b""
    a = np.frombuffer(raw[:len(raw) // (4 * channels) * 4 * channels], np.float32).reshape(-1, channels)
    return a[-int(seconds * 48000):]


def rms(a):
    return np.sqrt((a.astype(np.float64) ** 2).mean(axis=0)) if len(a) else np.zeros(a.shape[1])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--socket")
    a = ap.parse_args()
    os.makedirs(a.dir, exist_ok=True)
    c = Check()
    if not shutil.which("pactl") or not shutil.which("parec") or pactl("info").returncode != 0:
        print("no PipeWire pactl and parec here: skipped")
        print("Surround check: PASS (0 failed; skipped)")
        return 0
    e = Engine(a.socket)
    was = e.preferences("audio.output").get("audio.output")
    made = pactl("load-module", "module-null-sink", f"sink_name={SINK}", "channels=6", "channel_map=front-left,front-right,front-center,lfe,rear-left,rear-right",
                 "sink_properties=device.description=editbrain-surround-check")
    module = made.stdout.strip()
    if made.returncode != 0 or not module.isdigit():
        print(f"no six-channel sink could be made ({made.stderr.strip()}): skipped")
        print("Surround check: PASS (0 failed; skipped)")
        return 0
    try:
        path = os.path.join(a.dir, "surround.ebp")
        e.close_project()
        for ext in ("", "-wal", "-shm"):
            if os.path.exists(path + ext):
                os.remove(path + ext)
        shutil.rmtree(os.path.splitext(path)[0] + " Bins", ignore_errors=True)
        e.open_project(path)
        tone = e.add_generated("bars", "tone", channels=1, length=240 * F)
        seq = e.add_sequence("surround", (24, 1))
        e.add_track(seq, "video", "V1")
        a1 = e.add_track(seq, "audio", "A1")
        e.edit_source("overwrite", seq, tone, ["A1"], 0, 240 * F, 0)
        e.set_bus(seq, "master", layout="5.1")
        e.set_preference("audio.output", "5.1")
        e.set_monitor("record")
        e.play_sequence(seq)

        def placed(pan=0.0, depth=0.0, center=0.0, lfe=0.0):
            e.set_property(a1, "editbrain.pan", pan)
            for key, v in ((DEPTH, depth), (CENTER, center), (LFE, lfe)):
                e.set_property(a1, key, v) if v else e.set_property(a1, key, remove=True)

        def heard(what):
            """Play a stretch, the engine's stream on the check's sink: each channel's level."""
            e.seek_frame(24)
            e.play()
            t0 = time.time()
            ids = []
            while time.time() - t0 < 3 and not ids:
                ids = engine_inputs()
                time.sleep(0.05)
            for i in ids:
                pactl("move-sink-input", str(i), SINK)
            # A stream the engine opens after the first is found (its output opened again)
            # is moved too, and said: silence at the sink is then explained.
            t1 = time.time()
            while time.time() - t1 < 0.3:
                late = [i for i in engine_inputs() if i not in ids]
                for i in late:
                    pactl("move-sink-input", str(i), SINK)
                    print(f"  ({what}: the engine opened another stream, {i}, after {ids}: moved too)")
                ids += late
                time.sleep(0.05)
            # A move asked of a stream not yet linked is not always made: each stream is
            # seen on the check's sink before anything is recorded, and moved again until it is.
            there, refused = sink_number(), []
            t2 = time.time()
            while time.time() - t2 < 2:
                off = [i for i, (sink, _) in where().items() if sink != there]
                if not off:
                    break
                for i in off:
                    r = pactl("move-sink-input", str(i), SINK)
                    if r.returncode:
                        refused.append((i, r.stderr.strip()))
                time.sleep(0.1)
            e.meters()
            got = rms(record())
            m = e.meters()
            after = engine_inputs()
            e.pause()
            heard.said = f"streams moved {ids}, there afterwards {after}, the check's sink {there}, each stream's (sink, held) {where()}, moves refused {refused}; the engine's own meters {[round(x, 4) for x in m.channels]}"
            if not ids:
                c.expect(False, f"{what}: the engine's stream is found to move to the check's sink")
            return got, m

        print("== a six-channel output")
        st = e.status()
        c.expect(st.audio.output == "5.1" and not st.audio.output_problem, f"the engine's output is 5.1 ({st.audio.output!r}; {st.audio.output_problem!r})")
        placed(pan=-1.0)
        got, m = heard("hard left")
        level = float(got.max())
        c.expect(level > 0.01, f"the tone is heard at the check's sink (its loudest channel {level:.4f}; {heard.said})")
        if level <= 0.01:
            return 1

        def only(got, want, what):
            """`got` has the shares `want` ({channel: gain}) of the tone's level, nothing elsewhere."""
            g = got / level
            ok = all(abs(g[k] - want.get(k, 0.0)) < 0.03 for k in range(6))
            c.expect(ok, f"{what}: " + ", ".join(f"{NAMES[k]} {g[k]:.2f}" for k in range(6) if g[k] > 0.02 or want.get(k)) + f" (as the panner says: {({NAMES[k]: round(v, 2) for k, v in want.items()})})")

        only(got, {0: 1.0}, "hard left, in front")
        c.expect(len(m.channels) == 6 and m.channels[0] > 0.01 and max(m.channels[1:]) < 0.002 and m.master_left > 0.01 and m.master_right < 0.002,
                 f"GetMeters gives each channel's level, and the fold-down's left and right ({[round(v, 3) for v in m.channels]}, {m.master_left:.3f} {m.master_right:.3f})")
        placed(pan=0.0, center=1.0)
        got, m = heard("the center")
        only(got, {2: 1.0}, "centered, all from the center speaker")
        h = math.sqrt(0.5)
        c.expect(abs(m.master_left - m.master_right) < 0.002 and abs(m.master_left / max(m.channels[2], 1e-9) - h) < 0.03, f"folded down, the center is in both sides at -3 dB ({m.master_left:.3f}, {m.master_right:.3f} of {m.channels[2]:.3f})")
        placed(pan=0.0)
        got, _ = heard("a phantom center")
        only(got, {0: h, 1: h}, "centered with no center speaker: the front left and right")
        placed(pan=1.0, depth=1.0)
        got, _ = heard("back right")
        only(got, {5: 1.0}, "back right")
        placed(pan=-1.0, depth=0.5, lfe=0.5)
        got, _ = heard("halfway back, with an LFE send")
        only(got, {0: h, 4: h, 3: 0.5}, "hard left, halfway back, half to the LFE")

        print("== the speaker test")
        e.pause()
        ids = engine_inputs()
        for i in ids:
            pactl("move-sink-input", str(i), SINK)
        for k, name in ((2, "FC"), (5, "BR"), (3, "LFE")):
            r = e.speaker_test(name)
            time.sleep(0.2)
            got = rms(record(1.0))
            others = max(float(v) for j, v in enumerate(got) if j != k)
            c.expect(r["output"] == "5.1" and got[k] > 0.01 and others < 0.0005, f"parked, the test on {name} sounds from the {NAMES[k]} alone ({got[k]:.4f}; the loudest other {others:.5f})")
        e.speaker_test("")
        time.sleep(0.3)
        c.expect(float(rms(record(0.5)).max()) < 0.0005, "turned off, silence")
        try:
            e.speaker_test("SL")
            c.expect(False, "a channel a 5.1 output has not is refused")
        except Exception as ex:  # noqa: BLE001
            c.expect("SL" in str(ex), f"a channel a 5.1 output has not is refused ({ex})")

        print("== files")
        out = os.path.join(a.dir, "renders")
        shutil.rmtree(out, ignore_errors=True)
        os.makedirs(out)
        was_out = CM.output_was(e.status())
        e.set_output(folder=out, takeover=True)

        def rendered(preset):
            """The sound of the sequence rendered with `preset`: its channels' levels over a second in."""
            job = e.render(seq, preset)
            t0 = time.time()
            r = None
            while time.time() - t0 < 120:
                r = next((r for r in e.status().renders if r.id == job), None)
                if r and r.state in ("done", "failed", "cancelled"):
                    break
                time.sleep(0.05)
            if r is None or r.state != "done":
                c.expect(False, f"{preset} renders ({r and (r.state, r.note)})")
                return np.zeros(1)
            info = json.loads(subprocess.run(["ffprobe", "-v", "error", "-select_streams", "a:0", "-show_entries", "stream=channels,channel_layout", "-of", "json", r.path], capture_output=True, text=True).stdout)["streams"][0]
            raw = subprocess.run(["ffmpeg", "-v", "error", "-i", r.path, "-map", "0:a:0", "-f", "f32le", "-"], capture_output=True).stdout
            px = np.frombuffer(raw, np.float32).reshape(-1, info["channels"])
            return px, info

        placed(pan=1.0, depth=1.0, lfe=0.5)
        px, info = rendered("WAV 5.1")
        got = rms(px[48000:96000])
        c.expect(info["channels"] == 6 and "5.1" in info.get("channel_layout", ""), f"WAV 5.1 is a six-channel file, said to be 5.1 ({info})")
        only(got, {5: 1.0, 3: 0.5}, "in the file, back right with half to the LFE")
        px, info = rendered("WAV stereo")
        got = rms(px[48000:96000])
        c.expect(info["channels"] == 2, f"WAV stereo of the same mix is two channels ({info})")
        g = got / level
        c.expect(g[0] < 0.01 and abs(g[1] - h) < 0.03, f"folded down: the back right in the right at -3 dB, the LFE left out (left {g[0]:.2f}, right {g[1]:.2f})")

        print("== keyframes")
        # Over four seconds: from the front left to the back right, all it can from the
        # center speaker, the LFE send rising from nothing to half.
        placed(pan=0.0)
        end = 96 * F
        e.set_property(a1, "editbrain.keys", {"pan": [{"at": 0, "v": -1}, {"at": end, "v": 1}], "pan_depth": [{"at": 0, "v": 0}, {"at": end, "v": 1}],
                                              "pan_center": [{"at": 0, "v": 1}], "lfe": [{"at": 0, "v": 0}, {"at": end, "v": 0.5}]})
        px, info = rendered("WAV 5.1")

        def at(seconds):
            """Each channel's share of the tone's level around a moment of the file."""
            n = int(seconds * 48000)
            return rms(px[max(0, n - 1200):n + 1200]) / level

        from editbrain_shell import surround as SR
        for seconds, what in ((0.05, "just after the start, by the front left"), (2.0, "halfway, in the middle and half back: the center speaker and both backs"), (3.95, "just before the end, by the back right")):
            f = seconds / 4.0
            said = SR.gains("5.1", pan=f * 2 - 1, depth=f, center=1.0, lfe=f * 0.5)
            want = {k: said[r] for k, r in enumerate(SR.ROLES["5.1"]) if said[r] > 0.005}
            g = at(seconds)
            # (Over the twentieth of a second listened to, it has moved a little.)
            ok = all(abs(g[k] - want.get(k, 0.0)) < 0.05 for k in range(6))
            c.expect(ok, f"{what}: " + ", ".join(f"{NAMES[k]} {g[k]:.2f}" for k in range(6) if g[k] > 0.03 or want.get(k)) + f" (as its keyframes say: {({NAMES[k]: round(v, 2) for k, v in want.items()})})")
        g = at(2.0)
        c.expect(abs(g[2] - h) < 0.03 and g[0] < 0.06 and g[1] < 0.06, f"a moving pan uses the center speaker as it passes the middle (center {g[2]:.2f}, left {g[0]:.2f}, right {g[1]:.2f})")
        # No step as it moves: the file's loudest jump from one sample to the next is a tone's own.
        tone_step = float(np.abs(np.diff(np.sin(2 * np.pi * 1000 * np.arange(480) / 48000))).max()) * level * np.sqrt(2)
        jump = float(np.abs(np.diff(px[4800:187200], axis=0)).max())
        c.expect(jump <= tone_step * 1.1, f"it moves without a step (the largest jump between samples {jump:.5f}; a still tone's {tone_step:.5f})")
        try:
            e.set_property(a1, "editbrain.keys", {"pan_depth": [{"at": 0, "v": 1.5}]})
            c.expect(False, "a depth past 1 is refused")
        except Exception as ex:  # noqa: BLE001
            c.expect("0 to 1" in str(ex), f"a depth past 1 is refused ({ex})")
        e.set_property(a1, "editbrain.keys", remove=True)
        e.set_output(folder=was_out[0], takeover=was_out[1])

        print("== a stereo master")
        placed(pan=1.0, depth=1.0, center=1.0, lfe=1.0)
        e.set_bus(seq, "master", layout="stereo")
        got, _ = heard("a stereo master")
        only(got, {1: 1.0}, "a stereo master's right goes to the front right alone, the panner's depth and LFE not used")

        print("== stereo again")
        e.set_preference("audio.output", "stereo")
        time.sleep(0.3)
        st = e.status()
        c.expect(st.audio.output == "stereo", f"the output is stereo again ({st.audio.output!r})")
        placed(pan=-1.0)
        e.seek_frame(24)
        e.play()
        time.sleep(0.5)
        e.meters()
        time.sleep(0.3)
        m = e.meters()
        e.pause()
        c.expect(len(m.channels) == 0 and m.master_left > 0.01 and m.master_right < 0.002, f"the tone as its pan says, left ({m.master_left:.3f}, {m.master_right:.3f})")
    finally:
        if was is None:
            e.set_preference("audio.output", remove=True)
        else:
            e.set_preference("audio.output", was)
        e.close_project()
        pactl("unload-module", module)
    print(f"Surround check: {'PASS' if not c.fails else 'FAIL'} ({len(c.fails)} failed)")
    return 1 if c.fails else 0


if __name__ == "__main__":
    sys.exit(main())
