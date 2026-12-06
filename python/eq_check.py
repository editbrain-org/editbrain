"""The parametric EQ insert (docs/compositing-audio-spec.md, native EQ and noise reduction):
its response as GetEqResponse says it, against the RBJ cookbook's biquads worked out here
on their own, and as it is heard.

    .venv/bin/python python/eq_check.py --dir /tmp/eq

- Every band type (peaking, low and high shelf, low and high pass, notch) within 0.1 dB of
  the analytical response at 256 points from 20 Hz to 20 kHz.
- A 1 kHz tone through a +6 dB peaking band at 1 kHz renders 6 dB louder.
- A band's gain keyframed from 0 to +12 dB over two seconds, a 1 kHz sine through it: no
  zipper noise (THD+N under -60 dB, the slow swell aside).
- Chain presets: those shipped listed; one put on a chain; one of the user's kept and taken away.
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
from editbrain.client import Engine, test_media  # noqa: E402
from m8_colour_check import Check  # noqa: E402

LIBRARIES = test_media("eq")
FLICKS = 705_600_000
F = FLICKS // 25
SR = 48_000


def rbj(kind, f0, q, gain_db, freqs, sr=SR):
    """|H| in dB of an RBJ cookbook biquad at `freqs`."""
    a = 10 ** (gain_db / 40)
    w0 = 2 * np.pi * min(f0, sr * 0.49) / sr
    sn, cs = np.sin(w0), np.cos(w0)
    al = sn / (2 * q)
    k = 2 * np.sqrt(a) * al
    b, d = {
        "peaking": ((1 + al * a, -2 * cs, 1 - al * a), (1 + al / a, -2 * cs, 1 - al / a)),
        "low_shelf": ((a * ((a + 1) - (a - 1) * cs + k), 2 * a * ((a - 1) - (a + 1) * cs), a * ((a + 1) - (a - 1) * cs - k)),
                      ((a + 1) + (a - 1) * cs + k, -2 * ((a - 1) + (a + 1) * cs), (a + 1) + (a - 1) * cs - k)),
        "high_shelf": ((a * ((a + 1) + (a - 1) * cs + k), -2 * a * ((a - 1) + (a + 1) * cs), a * ((a + 1) + (a - 1) * cs - k)),
                       ((a + 1) - (a - 1) * cs + k, 2 * ((a - 1) - (a + 1) * cs), (a + 1) - (a - 1) * cs - k)),
        "low_pass": (((1 - cs) / 2, 1 - cs, (1 - cs) / 2), (1 + al, -2 * cs, 1 - al)),
        "high_pass": (((1 + cs) / 2, -(1 + cs), (1 + cs) / 2), (1 + al, -2 * cs, 1 - al)),
        "notch": ((1, -2 * cs, 1), (1 + al, -2 * cs, 1 - al)),
    }[kind]
    z = np.exp(-1j * 2 * np.pi * np.asarray(freqs) / sr)
    h = (b[0] + b[1] * z + b[2] * z * z) / (d[0] + d[1] * z + d[2] * z * z)
    return 20 * np.log10(np.maximum(np.abs(h), 1e-12))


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
    tone = os.path.join(d, "tone.mov")
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-f", "lavfi", "-i", "color=c=gray:s=320x180:r=25:d=6", "-f", "lavfi", "-i", "sine=frequency=1000:sample_rate=48000:duration=6",
                    "-c:v", "prores_ks", "-profile:v", "0", "-c:a", "pcm_s24le", "-shortest", tone], check=True)
    library = fresh_library(LIBRARIES)
    job = e.ingest(library, [tone])[0]
    t0, j = time.time(), None
    while time.time() - t0 < 120:
        j = next((j for j in e.status().ingest if j.library == job["library"] and j.job == job["job"]), None)
        if j and j.state in ("done", "rejected", "failed"):
            break
        time.sleep(0.2)
    c.expect(j is not None and j.state == "done", f"the tone came in ({j and j.state})")
    e.open_project(os.path.join(d, "eq.ebp"))
    clip = e.add_clip("tone", j.key)
    seq = e.add_sequence("EQ", (25, 1), size=(320, 180))
    a1 = e.add_track(seq, "audio", "A1")
    e.edit_source("overwrite", seq, clip, ["A1"], 0, 150 * F, 0, patch={"A1": a1})
    item = next(t for t in e.timeline(seq)["tracks"] if t["id"] == a1)["items"][0]["id"]
    n = [0]

    def render():
        n[0] += 1
        out = os.path.join(d, f"mix{n[0]}.wav")
        job = e.render(seq, "WAV stereo", 0, 150, path=out)
        t0 = time.time()
        while time.time() - t0 < 60:
            r = next((r for r in e.status().renders if r.id == job), None)
            if r and r.state in ("done", "failed", "cancelled"):
                break
            time.sleep(0.05)
        raw = subprocess.run(["ffmpeg", "-loglevel", "error", "-i", out, "-f", "f32le", "-"], capture_output=True, check=True).stdout
        return np.frombuffer(raw, np.float32).reshape(-1, 2)[:, 0].astype(np.float64)

    print("== every band type against the cookbook")
    eq = e.add_insert(a1, "parametric_eq")
    types = [("peaking", 0, 1000.0, 1.0, 6.0), ("low_shelf", 1, 200.0, 0.707, -9.0), ("high_shelf", 2, 6000.0, 0.707, 8.0),
             ("low_pass", 3, 3000.0, 0.707, 0.0), ("high_pass", 4, 150.0, 1.4, 0.0), ("notch", 5, 2000.0, 4.0, 0.0)]
    worst = {}
    for name, t, f0, q, g in types:
        e.set_insert(a1, eq, params={"b3.type": t, "b3.freq": f0, "b3.q": q, "b3.gain": g})
        pts = np.array(e.eq_response(a1, eq))
        want = rbj(name, f0, q, g, pts[:, 0])
        # Far down a notch the curve is a cliff: judged where it is above -60 dB.
        keep = want > -60
        worst[name] = float(np.max(np.abs(pts[keep, 1] - want[keep])))
    c.expect(len(pts) == 256 and all(v < 0.1 for v in worst.values()), f"each type within 0.1 dB of the analytical response at 256 points ({ {k: round(v, 4) for k, v in worst.items()} })")

    print("== as heard")
    e.remove_insert(a1, eq)
    base = float(np.sqrt(np.mean(render()[SR:SR * 4] ** 2)))
    peq = e.add_insert(item, "parametric_eq", params={"b3.type": 0, "b3.freq": 1000.0, "b3.q": 1.0, "b3.gain": 6.0})
    got = float(np.sqrt(np.mean(render()[SR:SR * 4] ** 2)))
    c.expect(abs(20 * np.log10(got / base) - 6.0) < 0.1, f"a 1 kHz tone through +6 dB at 1 kHz: {20 * np.log10(got / base):+.2f} dB")

    print("== a keyframed band without zipper noise")
    e.set_insert(item, peq, params={"b3.gain": 0.0})
    e.set_property(item, "editbrain.keys", {f"insert.{peq}.b3.gain": [{"at": 1 * FLICKS, "v": 0.0}, {"at": 3 * FLICKS, "v": 12.0}]})
    v = render()[int(0.9 * SR):int(3.1 * SR)]
    spec = np.abs(np.fft.rfft(v * np.hanning(len(v)))) ** 2
    fr = np.fft.rfftfreq(len(v), 1 / SR)
    near = np.abs(fr - 1000) < 60
    thdn = 10 * np.log10(spec[~near].sum() / spec.sum())
    lo, hi = float(np.sqrt(np.mean(v[:SR // 10] ** 2))), float(np.sqrt(np.mean(v[-SR // 10:] ** 2)))
    c.expect(abs(20 * np.log10(hi / lo) - 12) < 0.3 and thdn < -60, f"its gain swells 12 dB ({20 * np.log10(hi / lo):.2f}), THD+N {thdn:.1f} dB (under -60)")

    print("== chain presets")
    ps = e.chain_presets()
    names = [p["name"] for p in ps]
    c.expect("Dialogue clean-up" in names and all(p["shipped"] for p in ps if p["name"] == "Dialogue clean-up"), f"shipped presets listed ({names})")
    e.apply_chain_preset("Dialogue clean-up", item)
    kinds = [i["kind"] for i in e.inserts(item)["inserts"]]
    c.expect(kinds == ["click_remover", "dehum", "denoise", "parametric_eq"] and not any(k.startswith("insert.") for k in (next(t for t in e.timeline(seq)["tracks"] if t["id"] == a1)["items"][0]["props"].get("editbrain.keys") or {})),
             f"put on in place of what was there, its keyframes gone with it ({kinds})")
    e.set_chain_preset("Check preset", item)
    c.expect(any(p["name"] == "Check preset" and not p["shipped"] and len(p["inserts"]) == 4 for p in e.chain_presets()), "kept as one of the user's")
    e.set_chain_preset("Check preset", remove=True)
    c.expect(not any(p["name"] == "Check preset" for p in e.chain_presets()), "and taken away")

    print(f"EQ check: {'FAIL' if c.fails else 'PASS'}")
    return 1 if c.fails else 0


if __name__ == "__main__":
    sys.exit(main())
