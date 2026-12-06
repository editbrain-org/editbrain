"""Audio levels in the engine: meters, and levels changed while playing.

    .venv/bin/python python/audio_levels_check.py --dir /tmp/levels

A 1 kHz sine at -20 dBFS (0.1), 12 s, ingested as a sound file and cut in on A1 and A2
of a sequence, A2 at -inf (gain 0) to start with. Playing:
- GetMeters gives A1's peak at 0.0707 (centered, constant power: -3 dB a side), A2's
  none, the mix's left and right at 0.0707; the mix's momentary loudness -23.0 LUFS
  (a centered -20 dBFS sine: -23 dBFS a side) within 0.3 LU; sounding.
- A1 at gain 0.5 (-6 dB): its peak and the mix's halve and the loudness falls 6 LU;
  A1 panned hard left: the mix's left alone, at 0.05.
- One item's own level (+6 dB) and A2 brought in are swapped in where it plays: no new
  session (the audio clock runs on, no refresh missed, no sound starved), each change
  heard within 150 ms.
- Stopped: nothing sounding, loudness -inf.
- A1's waveform follows its level: 0.1 high at 0 dB, a quarter with the item at -12 dB
  (from the peaks and close in from the samples), half with its track at +6 dB as well;
  A2 at -inf draws nothing.
"""

import argparse
import math
import os
import shutil
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
from check_media import fresh_library  # noqa: E402
from editbrain.client import Engine, test_media  # noqa: E402
from m7_shell_check import Check  # noqa: E402

LIBRARIES = test_media("levels")
FLICKS = 705_600_000
F = FLICKS // 24


def db(v):
    return 20 * math.log10(v) if v > 0 else -math.inf


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--socket")
    a = ap.parse_args()
    os.makedirs(a.dir, exist_ok=True)
    c = Check()
    e = Engine(a.socket)
    src = os.path.join(a.dir, "tone.wav")
    if not os.path.isfile(src):
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "aevalsrc=0.1*sin(2*PI*1000*t):s=48000:d=12",
                        "-c:a", "pcm_s24le", src], check=True)
    library = fresh_library(LIBRARIES)
    try:
        jobs = e.ingest(library, [src])
        t0 = time.time()
        while time.time() - t0 < 300:
            j = next((j for j in e.status().ingest if j.library == jobs[0]["library"] and j.job == jobs[0]["job"]), None)
            if j and j.state in ("done", "rejected", "failed"):
                break
            time.sleep(0.2)
        c.expect(j.state == "done", f"the tone ingested ({j.state}: {j.note})")
        e.close_project()
        path = os.path.join(a.dir, "levels.ebp")
        for ext in ("", "-wal", "-shm"):
            if os.path.exists(path + ext):
                os.remove(path + ext)
        shutil.rmtree(os.path.splitext(path)[0] + " Bins", ignore_errors=True)
        e.open_project(path)
        clip = e.add_clip("tone", j.key)
        seq = e.add_sequence("levels", (24, 1))
        a1 = e.add_track(seq, "audio", "A1")
        a2 = e.add_track(seq, "audio", "A2")
        e.edit_source("overwrite", seq, clip, ["A1"], 0, 240 * F, 0, patch={"A1": a1})
        e.edit_source("overwrite", seq, clip, ["A1"], 0, 240 * F, 0, patch={"A1": a2})
        e.set_property(a2, "editbrain.gain", 0.0)
        e.set_monitor("record")
        e.play_sequence(seq)
        e.seek_frame(0)

        def listen(secs=0.6):
            """Meters over `secs` of play, the first read thrown away."""
            e.meters()
            time.sleep(secs)
            return e.meters()

        def peak(m, track):
            return next((t.peak for t in m.tracks if t.track == track), None)

        print("== levels and loudness")
        e.play()
        time.sleep(0.3)
        m = listen(0.6)
        side = 0.1 / math.sqrt(2)
        c.expect(m.sounding, "sounding")
        c.expect(abs(peak(m, a1) - side) < 0.002 and peak(m, a2) == 0, f"A1's peak {peak(m, a1):.4f} ({db(peak(m, a1)):.1f} dBFS), A2's none ({peak(m, a2)})")
        c.expect(abs(m.master_left - side) < 0.002 and abs(m.master_right - side) < 0.002, f"the mix at {m.master_left:.4f} and {m.master_right:.4f} ({db(m.master_left):.1f} dBFS a side)")
        c.expect(abs(m.momentary + 23.0) < 0.3, f"loudness of a centered -20 dBFS sine: {m.momentary:.2f} LUFS momentary (-23.0)")
        loud = m.momentary

        e.set_property(a1, "editbrain.gain", 0.5)
        time.sleep(0.5)
        m = listen(0.6)
        c.expect(abs(peak(m, a1) - side / 2) < 0.002 and abs(m.master_left - side / 2) < 0.002, f"A1 at -6 dB: its peak {db(peak(m, a1)):.1f}, the mix {db(m.master_left):.1f} dBFS")
        c.expect(abs(m.momentary - (loud - 6.02)) < 0.3, f"and the loudness {m.momentary:.2f} LUFS ({m.momentary - loud:+.2f} LU)")
        e.set_property(a1, "editbrain.pan", -1.0)
        time.sleep(0.3)
        m = listen(0.5)
        c.expect(abs(m.master_left - 0.05) < 0.002 and m.master_right < 1e-4, f"A1 hard left: the mix's left {m.master_left:.4f}, right {m.master_right:.5f}")
        e.set_property(a1, "editbrain.pan", remove=True)
        e.set_property(a1, "editbrain.gain", remove=True)

        print("== changed while playing")
        time.sleep(0.4)
        e.reset_stats()
        st0 = e.status()
        item = next(t for t in e.timeline(seq)["tracks"] if t["id"] == a1)["items"][0]["id"]
        heard = []
        for what, change, want in (("one item's own level, +6 dB", lambda: e.set_property(item, "editbrain.gain", 2.0), side * 2),
                                   ("A2 brought in at 0 dB", lambda: e.set_property(a2, "editbrain.gain", 1.0), side * 2)):
            e.meters()
            t0 = time.perf_counter()
            change()
            took = None
            while time.perf_counter() - t0 < 1.0:
                time.sleep(0.01)
                m = e.meters()
                if abs(m.master_left - (want if what.startswith("one") else side * 3)) < 0.003:
                    took = (time.perf_counter() - t0) * 1000
                    break
            heard.append(took)
            c.expect(took is not None and took < 150, f"{what}: heard in {took if took is None else round(took)} ms")
        st = e.status()
        # (Said with it, for a failure's reading: the count just after the reset, which is
        # asked of the render thread and not waited for, and the longest gap between two
        # pictures since. Sixteen were counted once in a full run with no missed refresh
        # in the engine's log.)
        c.expect(st.render.missed_vsyncs == 0, f"no refresh missed ({st.render.missed_vsyncs}; {st0.render.missed_vsyncs} just after the reset, "
                 f"longest gap {st.render.max_interval_us / 1000:.1f} ms, {st.render.frames - st0.render.frames} passes, at {st.render.display_hz:.1f} Hz)")
        starved = st.audio.starved_frames - st0.audio.starved_frames
        c.expect(starved == 0, f"no sound starved ({starved} frames)")
        c.expect(sorted({l.track for l in st.mix}) == sorted([a1, a2]), f"status shows the sequence's lanes alone, not the spare ones ({[l.track for l in st.mix]})")

        print("== stopped")
        e.pause()
        time.sleep(0.3)
        e.meters()
        time.sleep(0.2)
        m = e.meters()
        c.expect(not m.sounding and m.momentary == -math.inf, f"nothing sounding, loudness {m.momentary}")

        print("== waveforms at the level")
        item = e.timeline(seq)["tracks"][0]["items"][0]["id"]
        e.set_property(item, "editbrain.gain", remove=True)  # as the sections above left them
        e.set_property(a2, "editbrain.gain", 0.0)

        def top(track, close=False):
            """The waveform's highest point across A1's item, from the peaks or (close in)
            the samples."""
            to = 2 * F // 100 if close else 240 * F
            return max(e.waveform(0, to, 200, track=track).max)
        whole = top(a1), top(a1, close=True)
        c.expect(all(abs(w - 0.1) < 0.002 for w in whole), f"at 0 dB the tone's waveform reaches 0.1 ({whole})")
        e.set_property(item, "editbrain.gain", 0.25)
        got = top(a1), top(a1, close=True)
        c.expect(all(abs(w - 0.025) < 0.001 for w in got), f"the item at -12 dB: its waveform a quarter as high, from the peaks and close in ({got})")
        e.set_property(a1, "editbrain.gain", 2.0)
        got = top(a1)
        c.expect(abs(got - 0.05) < 0.001, f"and its track at +6 dB on top: half ({got:.4f})")
        c.expect(top(a2) == 0, "A2, at its track's -inf, draws nothing")
        e.set_property(item, "editbrain.gain", remove=True)
        e.set_property(a1, "editbrain.gain", remove=True)
    finally:
        try:
            e.pause()
        except Exception:  # noqa: BLE001
            pass
        e.close_project()
    print(f"Audio levels check: {'PASS' if not c.failures else 'FAIL'}")
    sys.exit(1 if c.failures else 0)


if __name__ == "__main__":
    main()
