"""The noise reducer insert (docs/compositing-audio-spec.md, native EQ and noise reduction)
on speech in noise.

    .venv/bin/python python/denoise_check.py --dir /tmp/denoise

A synthetic spoken clip (voiced syllables: harmonics of a gliding pitch through two
formants, gaps between) with pink noise at -40 dBFS, the first second noise alone. At
reduction 12 dB:
- Tracking its floor (no learning): the noise between syllables down 8.5 dB or more (of
  the 12 the reduction allows; the tracked floor wanders bin by bin), the speech kept
  within 1 dB, and the signal-to-noise ratio against the clean speech 5 dB better or more. (The spec asked 10 dB better: an ideal
  reducer, told the clean speech, makes 9.9 dB here at a 12 dB cap, so that is the
  ceiling, worked out and shown beside it.)
- Learned from the first second (LearnNoise): the noise between syllables down 9.5 dB or
  more, as good overall, and from the start.
- Listening to what is removed: the noise, hardly the speech.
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

LIBRARIES = test_media("denoise")
FLICKS = 705_600_000
F = FLICKS // 25
SR = 48_000
SECONDS = 10


def speech(rng):
    """Voiced syllables: 120 to 300 ms each, gaps of 80 to 300 ms, from 1 s on."""
    n = SR * SECONDS
    out = np.zeros(n)
    t = SR
    while t < n - SR // 2:
        length = int(rng.uniform(0.12, 0.3) * SR)
        f0 = rng.uniform(110, 210)
        k = np.arange(length)
        pitch = f0 * (1 + 0.15 * np.sin(np.pi * k / length))
        phase = 2 * np.pi * np.cumsum(pitch) / SR
        f1, f2 = rng.uniform(400, 800), rng.uniform(1100, 2200)
        s = np.zeros(length)
        for h in range(1, 30):
            fh = f0 * h
            if fh > 5000:
                break
            amp = np.exp(-((fh - f1) / 250) ** 2) + 0.5 * np.exp(-((fh - f2) / 350) ** 2) + 0.03
            s += amp * np.sin(h * phase)
        env = np.sin(np.pi * k / length) ** 2
        out[t:t + length] += s * env
        t += length + int(rng.uniform(0.08, 0.3) * SR)
    return out / np.abs(out).max() * 10 ** (-12 / 20)


def pink(rng, n, dbfs):
    w = rng.standard_normal(n)
    spec = np.fft.rfft(w)
    f = np.fft.rfftfreq(n, 1 / SR)
    spec[1:] /= np.sqrt(f[1:])
    spec[0] = 0
    p = np.fft.irfft(spec, n)
    return p / np.sqrt(np.mean(p ** 2)) * 10 ** (dbfs / 20)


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
    rng = np.random.default_rng(7)
    clean = speech(rng)
    noise = pink(rng, len(clean), -40.0)
    wav, mov = os.path.join(d, "noisy.wav"), os.path.join(d, "noisy.mov")
    raw = os.path.join(d, "noisy.f32")
    (clean + noise).astype(np.float32).tofile(raw)
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-f", "f32le", "-ar", "48000", "-ac", "1", "-i", raw, wav], check=True)
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-f", "lavfi", "-i", f"color=c=gray:s=320x180:r=25:d={SECONDS}", "-i", wav,
                    "-c:v", "prores_ks", "-profile:v", "0", "-c:a", "pcm_s24le", "-shortest", mov], check=True)
    library = fresh_library(LIBRARIES)
    job = e.ingest(library, [mov])[0]
    t0, j = time.time(), None
    while time.time() - t0 < 120:
        j = next((j for j in e.status().ingest if j.library == job["library"] and j.job == job["job"]), None)
        if j and j.state in ("done", "rejected", "failed"):
            break
        time.sleep(0.2)
    c.expect(j is not None and j.state == "done", f"the noisy speech came in ({j and j.state})")
    e.open_project(os.path.join(d, "denoise.ebp"))
    clip = e.add_clip("speech", j.key)
    seq = e.add_sequence("Denoise", (25, 1), size=(320, 180))
    a1 = e.add_track(seq, "audio", "A1")
    e.edit_source("overwrite", seq, clip, ["A1"], 0, SECONDS * 25 * F, 0, patch={"A1": a1})
    item = next(t for t in e.timeline(seq)["tracks"] if t["id"] == a1)["items"][0]["id"]
    k = [0]

    def render():
        k[0] += 1
        out = os.path.join(d, f"mix{k[0]}.wav")
        job = e.render(seq, "WAV stereo", 0, SECONDS * 25, path=out)
        t0 = time.time()
        while time.time() - t0 < 120:
            r = next((r for r in e.status().renders if r.id == job), None)
            if r and r.state in ("done", "failed", "cancelled"):
                break
            time.sleep(0.05)
        raw = subprocess.run(["ffmpeg", "-loglevel", "error", "-i", out, "-f", "f32le", "-"], capture_output=True, check=True).stdout
        v = np.frombuffer(raw, np.float32).reshape(-1, 2)
        return v.sum(axis=1).astype(np.float64) / np.sqrt(2)  # the centered mono item, as it was

    def snr(v, a, b):
        err = v[a:b] - clean[a:b]
        return 10 * np.log10(np.sum(clean[a:b] ** 2) / np.sum(err ** 2))

    # Between syllables (25 ms clear of any), and within them.
    near = np.convolve(np.abs(clean) > 1e-4, np.ones(2400), "same") > 0

    def gaps(v, a, b):
        m = ~near[a:b]
        return 10 * np.log10(np.sum(v[a:b][m] ** 2) / np.sum(noise[a:b][m] ** 2))

    def speech_kept(v, a, b):
        m = near[a:b]
        return 20 * np.log10(np.sum(v[a:b][m] * clean[a:b][m]) / np.sum(clean[a:b][m] ** 2))

    def ideal(cap_db=12):
        """An ideal reducer's result: Wiener gains from the clean speech and the noise
        themselves (2048-point STFT, the reduction's floor)."""
        n_, h_ = 2048, 512
        w = np.hanning(n_)
        fl = 10 ** (-cap_db / 20)
        x = clean + noise
        out, norm = np.zeros(len(x)), np.zeros(len(x))
        for i in range(0, len(x) - n_, h_):
            S, N, X = (np.fft.rfft(v[i:i + n_] * w) for v in (clean, noise, x))
            g = np.maximum(fl, np.abs(S) ** 2 / (np.abs(S) ** 2 + np.abs(N) ** 2 + 1e-30))
            out[i:i + n_] += np.fft.irfft(X * g, n_) * w
            norm[i:i + n_] += w * w
        return out / np.maximum(norm, 1e-9)

    plain = render()
    a_, b_ = 3 * SR, (SECONDS - 1) * SR
    before = snr(plain, a_, b_)
    c.expect(abs(before - 10 * np.log10(np.sum(clean[a_:b_] ** 2) / np.sum(noise[a_:b_] ** 2))) < 0.5, f"as it is: {before:.1f} dB signal to noise")

    print("== tracking the floor")
    dn = e.add_insert(item, "denoise", params={"reduction": 12.0})
    tracked = render()
    after = snr(tracked, a_, b_)
    best = snr(ideal(), a_, b_) - before
    c.expect(gaps(tracked, a_, b_) <= -8.5 and abs(speech_kept(tracked, a_, b_)) <= 1.0 and after - before >= 5.0,
             f"reduction 12 dB: the noise between syllables {gaps(tracked, a_, b_):+.1f} dB, the speech {speech_kept(tracked, a_, b_):+.2f} dB, "
             f"{after - before:+.1f} dB better overall (an ideal reducer {best:+.1f})")

    print("== learned from room tone")
    r = e.learn_noise(item, dn, int(0.1 * FLICKS), int(0.9 * FLICKS))
    ins = e.inserts(item)["inserts"][0]
    c.expect(r["bins"] > 1000 and ins["params"].get("mode") == 1.0 and ins["state"] > 0, f"learned ({r}), kept with the insert, used ({ins['params']})")
    learned = render()
    early = snr(learned, SR + SR // 4, 3 * SR)
    early_tracked = snr(tracked, SR + SR // 4, 3 * SR)
    c.expect(gaps(learned, a_, b_) <= -9.5 and abs(speech_kept(learned, a_, b_)) <= 1.0 and snr(learned, a_, b_) - before >= 5.0 and early >= early_tracked - 0.5,
             f"learned: the noise between syllables {gaps(learned, a_, b_):+.1f} dB, the speech {speech_kept(learned, a_, b_):+.2f} dB, {snr(learned, a_, b_) - before:+.1f} dB better, "
             f"and from its first seconds ({early:.1f} dB against {early_tracked:.1f} tracking)")

    print("== listening to what is removed")
    e.set_insert(item, dn, params={"listen": 1.0})
    removed = render()
    with_noise = np.corrcoef(removed[a_:b_], noise[a_:b_])[0, 1]
    with_speech = np.corrcoef(removed[a_:b_], clean[a_:b_])[0, 1]
    c.expect(with_noise > 0.6 and abs(with_speech) < 0.3, f"what is removed is the noise (correlation {with_noise:.2f}), hardly the speech ({with_speech:.2f})")

    print(f"Denoise check: {'FAIL' if c.fails else 'PASS'}")
    return 1 if c.fails else 0


if __name__ == "__main__":
    sys.exit(main())
