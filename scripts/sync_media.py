#!/usr/bin/env python3
"""Sources for the sync and multicam check (docs/sync-multicam-spec.md), in <dir>/src.

One three-minute "shoot" of speech-like sound (bursts of filtered noise, never periodic,
so sound lines up at one place only) recorded by a recorder from 10:00:00, and cameras
whose scratch sound is part of it, each with what it is there to test:

  recorder.wav   the recorder: all of it, 48 kHz, its broadcast-WAV time reference
                 saying 10:00:00
  a_1.mov        camera A (serial FX6-1111), 10:00:20 for 30 s, timecode right
  a_2.mov        camera A, recorded from 10:01:30 but its timecode carrying on from
                 a_1 (10:00:50): a record-run camera
  b.mov          camera B (serial GH5-2222), 29.97 drop-frame timecode 10:00:30;00,
                 its sound recorded at 44.1 kHz, 60 s
  c.mov          a Pi camera (folder pi-cam-3): no timecode, no metadata, 170 s from
                 10:00:05, its clock 150 ppm fast (its 170 s are 170.0255 of the shoot's)
  d.mov          a Pi camera (folder pi-cam-4): picture only, no timecode
  e.mov          camera E (serial E-5555): stereo, channel 1 the scratch from 10:00:40,
                 channel 2 silent, 60 s, no timecode
  f.mov          camera F (serial F-6666): channel 1 scratch from 10:01:00, channel 2
                 LTC from 10:01:00:00 at 25 fps, no timecode track, 40 s at 25 fps
  music.mov      camera M (folder music): a 1.5 s loop of music over and over, 30 s,
                 from 10:00:50 by its timecode (wrong: it matches anywhere)
  self.mov       camera S (serial S-7777): an interview at 14:00:00, its own sound,
                 no recorder rolling: self-synced

Usage: scripts/sync_media.py <dir>  (made once; files already there are kept)
"""

import os
import subprocess
import sys

import numpy as np

SR = 48000
LEN = 180  # seconds of the shoot
T0 = 10 * 3600  # the recorder's start, seconds since midnight


def speechlike(seconds, seed):
    """Bursts of band-limited noise with random lengths and gaps: like speech to a
    correlator, and never periodic."""
    rng = np.random.default_rng(seed)
    n = int(seconds * SR)
    out = np.zeros(n, np.float32)
    t = 0
    while t < n:
        burst = int(rng.uniform(0.08, 0.6) * SR)
        gap = int(rng.uniform(0.02, 0.35) * SR)
        x = rng.standard_normal(burst).astype(np.float32)
        # A rough formant: noise through two resonances.
        f1, f2 = rng.uniform(300, 900), rng.uniform(1000, 2600)
        spec = np.fft.rfft(x)
        fr = np.fft.rfftfreq(burst, 1 / SR)
        spec *= np.exp(-((fr - f1) / 150) ** 2) + 0.6 * np.exp(-((fr - f2) / 300) ** 2) + 0.02
        x = np.fft.irfft(spec, burst).astype(np.float32)
        env = np.hanning(burst).astype(np.float32)
        x = x * env
        x /= max(1e-6, np.abs(x).max())
        end = min(n, t + burst)
        out[t:end] += 0.5 * x[: end - t]
        t += burst + gap
    return out


def ltc(start, fps, seconds, rate):
    """SMPTE LTC from `start` (h, m, s, f)."""
    sync = [0, 0, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 0, 1]
    cell = rate / (fps * 80.0)
    out = []
    level = 1.0
    t = 0.0
    h, m, s, f = start
    for _ in range(int(seconds * fps)):
        bits = [0] * 80

        def put(at, n, v):
            for i in range(n):
                bits[at + i] = (v >> i) & 1
        put(0, 4, f % 10); put(8, 2, f // 10); put(16, 4, s % 10); put(24, 3, s // 10)
        put(32, 4, m % 10); put(40, 3, m // 10); put(48, 4, h % 10); put(56, 2, h // 10)
        bits[64:] = sync
        for b in bits:
            for half in (0, 1):
                if half == 0 or b == 1:
                    level = -level
                end = t + cell / 2
                while len(out) < end:
                    out.append(level * 0.4)
                t = end
        f += 1
        if f == fps:
            f, s = 0, s + 1
            if s == 60:
                s, m = 0, m + 1
    return np.array(out, np.float32)


def write_wav(path, chans, rate=SR, bext=None):
    data = np.stack(chans, axis=1) if len(chans) > 1 else chans[0][:, None]
    raw = path + ".raw"
    (np.clip(data, -1, 1) * 32767).astype("<i2").tofile(raw)
    args = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "s16le", "-ar", str(rate), "-ac", str(data.shape[1]), "-i", raw]
    if bext is not None:
        args += ["-write_bext", "1", "-metadata", f"time_reference={bext}"]
    args += ["-c:a", "pcm_s24le", path]
    subprocess.run(args, check=True)
    os.remove(raw)


def camera(path, seconds, audio=None, rate="24000/1001", tc=None, meta=None, sample_rate=SR):
    args = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i", f"testsrc2=size=640x360:rate={rate}", "-t", str(seconds)]
    tmp = None
    if audio is not None:
        tmp = path + ".wav"
        write_wav(tmp, audio, rate=sample_rate)
        args += ["-i", tmp]
    args += ["-map", "0:v"] + (["-map", "1:a"] if tmp else [])
    args += ["-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p", "-t", str(seconds)]
    if tmp:
        args += ["-c:a", "pcm_s16le"]
    if tc:
        args += ["-timecode", tc]
    for k, v in (meta or {}).items():
        args += ["-metadata", f"{k}={v}"]
    args += ["-movflags", "use_metadata_tags", path]
    subprocess.run(args, check=True)
    if tmp:
        os.remove(tmp)


def piece(ref, start, seconds, ppm=0.0, noise=0.01, seed=1):
    """`seconds` of the shoot's sound from `start` as a camera heard it: its clock `ppm`
    fast (so its seconds hold a little more of the shoot), quieter, with noise of its own."""
    n = int(seconds * SR)
    t = start * SR + np.arange(n) * (1 + ppm * 1e-6)
    x = np.interp(t, np.arange(len(ref)), ref).astype(np.float32)
    rng = np.random.default_rng(seed)
    return 0.6 * x + noise * rng.standard_normal(n).astype(np.float32)


def resample(x, to):
    n = int(len(x) * to / SR)
    return np.interp(np.arange(n) * SR / to, np.arange(len(x)), x).astype(np.float32)


def main():
    out = os.path.join(sys.argv[1], "src")
    os.makedirs(out, exist_ok=True)
    ref = speechlike(LEN + 5, seed=11)
    p = lambda *a: os.path.join(out, *a)  # noqa: E731
    made = []

    def need(*parts):
        path = p(*parts)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        if os.path.exists(path):
            return None
        made.append(os.path.relpath(path, out))
        return path

    if path := need("recorder", "recorder.wav"):
        write_wav(path, [ref[: LEN * SR]], bext=T0 * SR)
    when = lambda s: f"2026-11-03T{(T0 + s) // 3600:02d}:{(T0 + s) // 60 % 60:02d}:{(T0 + s) % 60:02d}Z"  # noqa: E731
    if path := need("cam-a", "a_1.mov"):
        camera(path, 30, [piece(ref, 20, 30, seed=2)], tc="10:00:20:00", meta={"camera_serial_number": "FX6-1111", "creation_time": when(20)})
    if path := need("cam-a", "a_2.mov"):
        camera(path, 30, [piece(ref, 90, 30, seed=3)], tc="10:00:50:00", meta={"camera_serial_number": "FX6-1111", "creation_time": when(90)})
    if path := need("cam-b", "b.mov"):
        camera(path, 60, [resample(piece(ref, 30, 60, seed=4), 44100)], rate="30000/1001", tc="10:00:30;00",
               meta={"camera_serial_number": "GH5-2222", "creation_time": when(30)}, sample_rate=44100)
    if path := need("pi-cam-3", "c.mov"):
        camera(path, 170, [piece(ref, 5, 170, ppm=150, seed=5)])
    if path := need("pi-cam-4", "d.mov"):
        camera(path, 60)
    if path := need("cam-e", "e.mov"):
        camera(path, 60, [piece(ref, 40, 60, seed=6), np.zeros(60 * SR, np.float32)], meta={"camera_serial_number": "E-5555"})
    if path := need("cam-f", "f.mov"):
        lt = ltc((10, 1, 0, 0), 25, 40, SR)[: 40 * SR]
        camera(path, 40, [piece(ref, 60, 40, seed=7), np.pad(lt, (0, 40 * SR - len(lt)))], rate="25", meta={"camera_serial_number": "F-6666"})
    if path := need("music", "music.mov"):
        rng = np.random.default_rng(9)
        loop = np.concatenate([np.sin(2 * np.pi * f * np.arange(int(0.25 * SR)) / SR) * 0.3 for f in rng.uniform(200, 800, 6)]).astype(np.float32)
        camera(path, 30, [np.tile(loop, 21)[: 30 * SR]], tc="10:00:50:00", meta={"creation_time": when(50)})
    if path := need("cam-s", "self.mov"):
        camera(path, 30, [speechlike(30, seed=21)], tc="14:00:00:00", meta={"camera_serial_number": "S-7777", "creation_time": "2026-11-03T14:00:00Z"})
    print("made: " + (", ".join(made) if made else "nothing (all there)"))


if __name__ == "__main__":
    main()
