"""Keyframes in the engine: an item's settings changing over time,
held in its clip's time (timeline::keys).

    .venv/bin/python python/keyframes_check.py --dir /tmp/keys

The color check's Rec. 709 test picture cut in on V1, and again over it on V2 of a
640x360 sequence at 24 fps, V2 mirrored so it differs from what is below. The engine's
own canvas is read:
- Opacity keyed from 0 at V2's first frame to 1 a second in: V1 alone at frame 0, half
  of each at frame 12 (frame 12 of 24), V2 alone after the last key. Ease in and out
  is flat at both ends: under a straight line's value early on.
- Position keyed 0 to 200 pixels right over the second: moved 100 at frame 12.
- Held in the clip's time: V2 trimmed 6 frames at its head (its first frame now clip
  frame 6) shows the same frame 12 as before; moved 24 frames later, its keys go with
  it.
- An exported frame (the render path) is the canvas's.
- Effects' settings: a blur keyed by "effect.0.radius".
- Undo takes keys off; keys set to none take the property away.
- Track keys, the track's mix in the sequence's time: the tone cut in two, the track's
  level keyed 0 to -20 dB is heard as one line across the cut; its pan keys move items
  with no pan of their own. A picture track's own keys move its pictures as one (a
  montage): opacity times its pieces', position, rotation and scale about the frame's
  center. Refused: crop on a picture track, its scale two ways, opacity on a sound track.
- Sound, a 1 kHz tone rendered and measured: level keyed 0 to -20 dB over a second is
  heard so in dB; pan keyed left to right over two seconds gives each side the pan
  law's share as it moves; level keys take the place of the item's own gain. The
  track's waveform falls with the item's level keys and the track's, as heard; pan
  keys leave it as loud as it is.
- Refused: a setting that doesn't exist, the wrong number of parts, keys out of order,
  a pan past the right.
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
from m8_colour_check import Check, make  # noqa: E402

LIBRARIES = test_media("keys")
FLICKS = 705_600_000
RATE = (24, 1)
F = FLICKS // 24
CANVAS = (640, 360)
KEYS = "editbrain.keys"


def png(path):
    """A PNG's picture as R'G'B' 0 to 1."""
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", path, "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.uint8).reshape(CANVAS[1], CANVAS[0], 3).astype(np.float32) / 255.0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--socket")
    a = ap.parse_args()
    c = Check()
    e = Engine(a.socket)
    os.makedirs(a.dir, exist_ok=True)
    src = os.path.join(a.dir, "A709.mov")
    if not os.path.isfile(src):
        make(src, {"color_primaries": "bt709", "color_trc": "bt709", "colorspace": "bt709"})
    out = os.path.join(a.dir, "renders")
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
    c.expect(j.state == "done", f"the picture ingested ({j.state}: {j.note})")
    e.close_project()
    path = os.path.join(a.dir, "keys.ebp")
    for ext in ("", "-wal", "-shm"):
        if os.path.exists(path + ext):
            os.remove(path + ext)
    shutil.rmtree(os.path.splitext(path)[0] + " Bins", ignore_errors=True)
    e.open_project(path)
    clip = e.add_clip("A", j.key)
    seq = e.add_sequence("keys", RATE, size=CANVAS)
    e.add_track(seq, "video", "V1")
    v2 = e.add_track(seq, "video", "V2")
    a1 = e.add_track(seq, "audio", "A1")
    # The picture is two seconds of one still frame: three seconds of it are two cuts.
    e.edit_source("overwrite", seq, clip, ["V1"], 0, 48 * F, 0)
    e.edit_source("overwrite", seq, clip, ["V1"], 0, 24 * F, 48 * F)
    top = e.overwrite(v2, 0, j.key, 0, 24 * F)
    sound = e.overwrite(a1, 0, j.key, 0, 24 * F)
    e.set_compositing(top, {"flip": [True, False]})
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

    def worst(got, want, inset=2):
        return float(np.abs(got - want)[inset:-inset, inset:-inset].max())

    def item(i):
        for t in e.timeline(seq)["tracks"]:
            for it in t["items"]:
                if it["id"] == i:
                    return it
        return None

    # Untouched, frame 0: V2 mirrored covers V1.
    plain = canvas(30)  # past V2: V1 alone
    mirror = plain[:, ::-1]
    c.expect(worst(canvas(0), mirror) < 2e-3, "V2, mirrored, covers V1 before any keys")

    print("== opacity")
    e.set_property(top, KEYS, {"opacity": [{"at": 0, "v": 0.0}, {"at": FLICKS, "v": 1.0}]})
    err0 = worst(canvas(0), plain)
    c.expect(err0 < 2e-3, f"opacity 0 at its first key: V1 alone at frame 0 (worst {err0:.5f})")
    got = canvas(12)
    want = 0.5 * plain + 0.5 * mirror
    err = worst(got, want)
    c.expect(err < 4e-3, f"half way between its keys: half of each at frame 12 (worst {err:.5f})")
    got6 = canvas(6)
    err = worst(got6, 0.75 * plain + 0.25 * mirror)
    c.expect(err < 4e-3, f"a straight line: a quarter at frame 6 (worst {err:.5f})")
    e.set_property(top, KEYS, {"opacity": [{"at": 0, "v": 0.0, "i": "ease_out"}, {"at": FLICKS, "v": 1.0, "i": "ease_in"}]})
    eased = canvas(3)
    straight = (1 - 3 / 24) * plain + 3 / 24 * mirror
    d_eased, d_straight = float(np.abs(eased - plain).mean()), float(np.abs(straight - plain).mean())
    c.expect(d_eased < d_straight * 0.6, f"eased out: slower than the straight line early on ({d_eased:.4f} against {d_straight:.4f})")
    err = worst(canvas(12), want)
    c.expect(err < 4e-3, f"and half way at the middle (worst {err:.5f})")

    print("== position")
    e.set_property(top, KEYS, {"position": [{"at": 0, "v": [0, 0]}, {"at": FLICKS, "v": [200, 0]}]})
    got = canvas(12)
    err = max(worst(got[:, 102:], mirror[:, 2:-100]), worst(got[:, :98], plain[:, :98]))
    c.expect(err < 2e-3, f"moved 100 pixels right half way: shifted, V1 at the left (worst {err:.5f})")
    keyed12 = got

    print("== held in the clip's time")
    e.trim([(v2, 0, "in")], 6 * F, overwrite=True)
    it = item(top)
    c.expect(it and it["start"] == 6 * F and it["source_in"] == 6 * F, f"V2 trimmed 6 frames at its head ({it and (it['start'], it['source_in'])})")
    err = worst(canvas(12), keyed12)
    c.expect(err < 2e-3, f"frame 12 as before: the keys stay with the clip's frames (worst {err:.5f})")
    e.move([top], 24 * F)
    it = item(top)
    err = worst(canvas(36), keyed12)
    c.expect(it and it["start"] == 30 * F and err < 2e-3, f"moved 24 frames later, its keys go with it: frame 36 is the old frame 12 (worst {err:.5f})")

    print("== exported")
    job = e.export_frames(sequence=seq, frames=[36], folder=out)
    t0 = time.time()
    r = None
    while time.time() - t0 < 60:
        r = next((r for r in e.status().renders if r.id == job), None)
        if r and r.state in ("done", "failed", "cancelled"):
            break
        time.sleep(0.05)
    files = sorted(os.listdir(out))
    if r and r.state == "done" and files:
        got = png(os.path.join(out, files[0]))
        err = worst(got, np.clip(keyed12, 0, 1))
        c.expect(err < 3 / 255 + 2e-3, f"an exported frame is the canvas's: keyed in the render too (worst {err:.4f})")
    else:
        c.expect(False, f"the frame exported ({r and r.state}, {files})")

    print("== an effect's setting")
    e.set_property(top, KEYS, remove=True)
    e.set_compositing(top, {"effects": [{"effect": "blur", "radius": 0}]})
    # V2 is at frames 30 to 48 now, its clip frames 6 to 24.
    sharp30, sharp47 = canvas(30), canvas(47)
    e.set_property(top, KEYS, {"effect.0.radius": [{"at": 6 * F, "v": 0.0}, {"at": 23 * F, "v": 20.0}]})
    early, late = canvas(30), canvas(47)
    c.expect(worst(early, sharp30) < 2e-3 and worst(late, sharp47) > 0.05, "a blur keyed by effect.0.radius: none at its first key, blurred at its last")

    print("== undo, and none left")
    e.undo()
    c.expect(worst(canvas(47), sharp47) < 2e-3, "undo takes the keys off")
    e.set_property(top, KEYS, {})
    it = item(top)
    c.expect(KEYS not in (it.get("props") or {}), "keys set to none take the property away")

    print("== sound: level and pan")
    tone = os.path.join(a.dir, "tone.wav")
    if not os.path.isfile(tone):
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "sine=frequency=1000:sample_rate=48000:duration=4", "-af", "volume=0.5",
                        "-c:a", "pcm_s24le", tone], check=True)
    jobs = e.ingest(library, [tone])
    t0 = time.time()
    while time.time() - t0 < 120:
        tj = next((x for x in e.status().ingest if x.library == jobs[0]["library"] and x.job == jobs[0]["job"]), None)
        if tj and tj.state in ("done", "rejected", "failed"):
            break
        time.sleep(0.2)
    c.expect(tj.state == "done", f"a 1 kHz tone ingested ({tj.state}: {tj.note})")
    hum = e.overwrite(a1, 0, tj.key, 0, 72 * F)

    def heard(keys):
        """The render's left and right RMS over 10 ms windows centered on each quarter
        second, with `keys` on the tone."""
        e.set_property(hum, KEYS, keys)
        wav = os.path.join(out, f"heard{time.time_ns()}.mov")
        job = e.render(seq, "ProRes 422 HQ", 0, 72, path=wav)
        t0 = time.time()
        r = None
        while time.time() - t0 < 120:
            r = next((x for x in e.status().renders if x.id == job), None)
            if r and r.state in ("done", "failed", "cancelled"):
                break
            time.sleep(0.1)
        if not (r and r.state == "done"):
            return None
        raw = subprocess.run(["ffmpeg", "-v", "error", "-i", wav, "-map", "0:a", "-f", "f32le", "-ac", "2", "-ar", "48000", "-"], capture_output=True, check=True).stdout
        x = np.frombuffer(raw, np.float32).reshape(-1, 2)
        rms = {}
        for q in range(1, 12):
            mid = q * 12000
            w = x[mid - 240:mid + 240]
            rms[q / 4] = np.sqrt((w.astype(np.float64) ** 2).mean(axis=0))
        return rms

    flat = heard({})
    if flat is None:
        c.expect(False, "the sequence rendered")
    else:
        ref = flat[1.0]
        lvl = heard({"level": [{"at": 0, "v": 0.0}, {"at": FLICKS, "v": -20.0}]})
        errs = [abs(20 * np.log10(lvl[t][0] / ref[0]) - (-20 * min(t, 1.0))) for t in (0.25, 0.5, 0.75, 1.0, 2.0)]
        c.expect(max(errs) < 0.3, f"level keyed 0 to -20 dB over a second: heard so, in dB (worst {max(errs):.2f} dB off)")
        pan = heard({"pan": [{"at": 0, "v": -1.0}, {"at": 2 * FLICKS, "v": 1.0}]})
        worst_pan = 0.0
        for t in (0.25, 0.5, 1.0, 1.5, 1.75):
            p = -1 + t
            want_l, want_r = np.sqrt((1 - p) / 2), np.sqrt((1 + p) / 2)
            # The flat tone's own sides are each the center's share (0.707 of the tone).
            got_l, got_r = pan[t] / (ref / np.sqrt(0.5))
            worst_pan = max(worst_pan, abs(got_l - want_l), abs(got_r - want_r))
        c.expect(worst_pan < 0.02, f"pan keyed left to right over two seconds: each side the pan law's share as it moves (worst {worst_pan:.3f})")
        both = heard({"level": [{"at": 0, "v": -6.0}], "pan": [{"at": 0, "v": 1.0}]})
        c.expect(both[1.0][0] < 1e-4 and abs(20 * np.log10(both[1.0][1] / (ref[1] / np.sqrt(0.5))) + 6) < 0.3,
                 f"one level key and one pan key: -6 dB, hard right ({both[1.0]})")
        print("== the waveform follows the level")

        def wave_db(keys, track_keys=None):
            """The A1 waveform's loudest at 0.25 s steps (dB against unkeyed), 300 pixels
            over three seconds, with `keys` on the tone and `track_keys` on A1."""
            e.set_property(hum, KEYS, keys)
            if track_keys is not None:
                e.set_property(a1, KEYS, track_keys)
            w = None
            for _ in range(100):
                w = e.waveform(0, 72 * F, 300, track=a1)
                if not w.pending:
                    break
                time.sleep(0.1)
            if track_keys is not None:
                e.set_property(a1, KEYS, remove=True)
            return {t: float(max(abs(w.min[int(t * 100)]), abs(w.max[int(t * 100)]))) for t in (0.25, 0.5, 0.75, 1.0, 2.0)}

        unkeyed_w = wave_db({})
        keyed = wave_db({"level": [{"at": 0, "v": 0.0}, {"at": FLICKS, "v": -20.0}]})
        off = {t: round(20 * np.log10(keyed[t] / unkeyed_w[t]) + 20 * min(t, 1.0), 2) for t in keyed}
        c.expect(min(unkeyed_w.values()) > 0.05 and max(abs(v) for v in off.values()) < 0.5,
                 f"level keyed 0 to -20 dB over a second: the waveform falls with it, as heard (off by {off} dB; unkeyed {min(unkeyed_w.values()):.3f})")
        mixed = wave_db({}, {"level": [{"at": 0, "v": 0.0}, {"at": 2 * FLICKS, "v": -20.0}]})
        off = {t: round(20 * np.log10(mixed[t] / unkeyed_w[t]) + 10 * min(t, 2.0), 2) for t in mixed}
        c.expect(max(abs(v) for v in off.values()) < 0.5, f"the track's level keys too (off by {off} dB)")
        panned = wave_db({"pan": [{"at": 0, "v": -1.0}, {"at": 2 * FLICKS, "v": 1.0}]})
        off = {t: round(20 * np.log10(panned[t] / unkeyed_w[t]), 2) for t in panned}
        c.expect(max(abs(v) for v in off.values()) < 0.3, f"pan keys leave it as loud as it is, not one side's share (off by {off} dB)")

        e.set_property(hum, "editbrain.gain", 0.25)
        own = heard({"level": [{"at": 0, "v": 0.0}]})
        c.expect(abs(own[1.0][0] - ref[0]) / ref[0] < 0.01, "a level with keys takes the place of the item's own gain")
        e.set_property(hum, "editbrain.gain", remove=True)
        e.set_property(hum, KEYS, remove=True)

        print("== track keys: the track's mix, across its cuts")
        e.overwrite(a1, 24 * F, tj.key, 24 * F, 48 * F)  # a cut at a second, the tone going on
        cuts = [it["start"] for t in e.timeline(seq)["tracks"] if t["id"] == a1 for it in t["items"]]
        c.expect(cuts == [0, 24 * F], f"the tone in two pieces, a cut at a second ({[x // F for x in cuts]})")
        e.set_property(a1, KEYS, {"level": [{"at": 0, "v": 0.0}, {"at": 2 * FLICKS, "v": -20.0}]})
        lvl = heard({})
        errs = {t: round(20 * np.log10(lvl[t][0] / ref[0]) + 10 * t, 2) for t in (0.25, 0.75, 1.0, 1.25, 1.75)}
        c.expect(max(abs(v) for v in errs.values()) < 0.3, f"the track's level keyed 0 to -20 dB over two seconds: heard as one line across the cut (off by {errs})")
        e.set_property(a1, KEYS, {"pan": [{"at": 0, "v": -1.0}, {"at": 2 * FLICKS, "v": 1.0}]})
        pan = heard({})
        worst_pan = 0.0
        for t in (0.5, 1.0, 1.5):
            p = -1 + t
            got_l, got_r = pan[t] / (ref / np.sqrt(0.5))
            worst_pan = max(worst_pan, abs(got_l - np.sqrt((1 - p) / 2)), abs(got_r - np.sqrt((1 + p) / 2)))
        c.expect(worst_pan < 0.02, f"the track's pan keyed left to right: items with no pan of their own follow it, across the cut (worst {worst_pan:.3f})")
        e.set_property(a1, KEYS, remove=True)
    e.set_property(hum, KEYS, remove=True)
    print("== a clip's own keys: copied into each cut as it is made, forward only")
    e.set_property(clip, KEYS, {"opacity": [{"at": 0, "v": 0.25}], "level": [{"at": 0, "v": -6.0}]})
    e.edit_source("overwrite", seq, clip, ["V1"], 0, 12 * F, 60 * F)
    cut = next((i for t in e.timeline(seq)["tracks"] if t["name"] == "V1" for i in t["items"] if i["start"] == 60 * F), None)
    got = ((cut or {}).get("props") or {}).get(KEYS)
    c.expect(got == {"opacity": [{"at": 0, "v": 0.25}]}, f"a cut onto a picture track starts with the clip's picture keys, not its sound's ({got})")
    e.set_property(clip, KEYS, {"opacity": [{"at": 0, "v": 0.75}]})
    cut = next((i for t in e.timeline(seq)["tracks"] if t["name"] == "V1" for i in t["items"] if i["start"] == 60 * F), None)
    c.expect(((cut or {}).get("props") or {}).get(KEYS) == {"opacity": [{"at": 0, "v": 0.25}]}, "the clip's keys changed after: the cut already made keeps its own")
    e.set_property(clip, KEYS, remove=True)

    print("== a picture track's keys: its montage")
    base = canvas(36)  # V2's piece over V1, no track keys
    e.set_property(v2, KEYS, {"opacity": [{"at": 0, "v": 0.5}]})
    err = worst(canvas(36), 0.5 * base + 0.5 * plain)
    c.expect(err < 4e-3, f"the track's opacity at 0.5: half of its pictures over what is below (worst {err:.5f})")
    e.set_property(v2, KEYS, {"position": [{"at": 0, "v": [0, 0]}, {"at": 72 * F, "v": [200, 0]}]})
    got = canvas(36)
    err = max(worst(got[:, 102:], base[:, 2:-100]), worst(got[:, :98], plain[:, :98]))
    c.expect(err < 2e-3, f"the track's position keyed 0 to 200 over three seconds: moved 100 at frame 36, V1 at the left (worst {err:.5f})")
    e.set_property(v2, KEYS, {"rotation": [{"at": 0, "v": 180}]})
    err = worst(canvas(36), base[::-1, ::-1])
    c.expect(err < 2e-3, f"the track turned 180 degrees about the frame's center: upside down and mirrored (worst {err:.5f})")
    e.set_property(v2, KEYS, {"scale": [{"at": 0, "v": 0.5}]})
    got = canvas(36)
    outside = np.ones(CANVAS[::-1], bool)
    outside[88:272, 158:482] = False
    c.expect(float(np.abs(got - plain)[outside].max()) < 2e-3 and float(np.abs(got - base)[100:260, 170:470].mean()) > 0.01,
             "the track at half size about the frame's center: V1 round it")
    e.set_property(v2, KEYS, remove=True)
    for target, bad, why in ((v2, {"crop": [{"at": 0, "v": [0.1, 0, 0, 0]}]}, "crop on a picture track (its clips have it)"),
                             (v2, {"scale": [{"at": 0, "v": [0.5, 1.0]}]}, "a picture track's scale two ways"),
                             (a1, {"opacity": [{"at": 0, "v": 1}]}, "opacity on a sound track")):
        try:
            e.set_property(target, KEYS, bad)
            c.expect(False, f"refused: {why}")
        except EngineError as x:
            c.expect(True, f"refused: {why} ({x})")

    print("== refused")
    for bad, why in (({"wobble": [{"at": 0, "v": 1}]}, "a setting that doesn't exist"),
                     ({"position": [{"at": 0, "v": 1}]}, "position with one number"),
                     ({"opacity": [{"at": F, "v": 1}, {"at": 0, "v": 0}]}, "keys out of order"),
                     ({"pan": [{"at": 0, "v": 2}]}, "a pan past the right")):
        try:
            e.set_property(top, KEYS, bad)
            c.expect(False, f"refused: {why}")
        except EngineError as x:
            c.expect(True, f"refused: {why} ({x})")
    _ = sound
    e.close_project()
    shutil.rmtree(library, ignore_errors=True)
    print(f"Keyframes check: {'PASS' if not c.fails else 'FAIL'} ({len(c.fails)} failed)")
    return 1 if c.fails else 0


if __name__ == "__main__":
    sys.exit(main())
