"""Generated clips: bars and tone, a countdown leader, silence (AddGenerated).

    .venv/bin/python python/generated_check.py --dir /tmp/generated

No media is ingested: the engine makes every picture and sound here.
- Bars and tone: a bin sees "bars", V1 and a stereo pair A1 A2, 60 seconds; cut into a
  640x360 sequence, the monitor shows SMPTE's 75% bars (gray, yellow ... blue across the
  top two thirds, 100% white low under the second bar), the waveform of each sound
  track is 0.1 high (1 kHz at -20 dBFS) from its peaks and close in, and playing, the
  mix's left and right meters read 0.1.
- The leader: 8 seconds; its first frame is GetTitle's drawing, each second a new
  number, the 2 shown for one frame and black after; its sound is silent but for one
  frame of tone on the 2's frame; a lossless render has every one of those frames as
  the monitor shows them, to the 10-bit step.
- Silence: sound tracks only, "silence", drawing nothing.
- An adjustment layer: one picture track, no sound, 10 seconds, "adjustment" (what it
  does is the compositing check's).
- Refused: a kind it does not make.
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
import check_media as CM  # noqa: E402
from editbrain.client import Engine, EngineError  # noqa: E402
from m7_shell_check import Check  # noqa: E402

FLICKS = 705_600_000
RATE = (24000, 1001)
F = FLICKS * 1001 // 24000
CANVAS = (640, 360)
LEADER_AT = 1600  # frames: where the leader is cut in
LOSSLESS = "generated check lossless"


def luma(rgb):
    return 16 + 219 * (0.2126 * rgb[..., 0] + 0.7152 * rgb[..., 1] + 0.0722 * rgb[..., 2])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--socket")
    a = ap.parse_args()
    c = Check()
    e = Engine(a.socket)
    st = e.status()
    was = CM.output_was(st)
    os.makedirs(a.dir, exist_ok=True)
    out = os.path.join(a.dir, "renders")
    shutil.rmtree(out, ignore_errors=True)
    os.makedirs(out)

    def show(n):
        e.seek_frame(n)
        t0 = time.time()
        while time.time() - t0 < 5 and e.status().pacer.shown_frame != n:
            time.sleep(0.01)
        return np.frombuffer(e.read_pixels(0, 0, *CANVAS, originals=True), np.float32).reshape(CANVAS[1], CANVAS[0], 4)[..., :3].copy()

    try:
        e.set_output(folder=out, takeover=True)
        e.close_project()
        path = os.path.join(a.dir, "generated.ebp")
        for ext in ("", "-wal", "-shm"):
            if os.path.exists(path + ext):
                os.remove(path + ext)
        shutil.rmtree(os.path.splitext(path)[0] + " Bins", ignore_errors=True)
        e.open_project(path)

        print("== bars and tone")
        bars = e.add_generated("bars", rate=RATE)
        row = e.clips([bars])[0]
        c.expect(row.get("generated") == "bars" and row["tracks"] == ["V1", "A1", "A2"] and row["channels"] == "Stereo"
                 and row["length"] == 60 * FLICKS // F * F and row.get("online"),
                 f"a bin sees bars and tone: V1 and a stereo pair, 60 seconds ({row.get('generated')}, {row['tracks']}, {row['channels']})")
        seq = e.add_sequence("generated", RATE, size=CANVAS)
        e.add_track(seq, "video", "V1")
        a1, a2 = e.add_track(seq, "audio", "A1"), e.add_track(seq, "audio", "A2")
        e.edit_source("overwrite", seq, bars, ["V1", "A1", "A2"], 0, 240 * F, 0)
        e.set_monitor("record")
        e.play_sequence(seq, size=CANVAS)
        px = show(10) * 255
        bar = CANVAS[0] / 7
        top = [px[100, int(bar * (k + 0.5))].round() for k in range(7)]
        want = [[191, 191, 191], [191, 191, 0], [0, 191, 191], [0, 191, 0], [191, 0, 191], [191, 0, 0], [0, 0, 191]]
        c.expect(all(np.abs(t - w).max() <= 1 for t, w in zip(top, want)), f"the seven bars at 75% across the top ({[[int(v) for v in t] for t in top]})")
        c.expect(np.abs(px[320, int(bar * 1.5)] - 255).max() <= 1, f"100% white low under the second bar ({px[320, int(bar * 1.5)]})")
        for track in (a1, a2):
            peaks = max(e.waveform(0, 240 * F, 200, track=track).max)
            close = max(e.waveform(0, F, 200, track=track).max)
            c.expect(abs(peaks - 0.1) < 0.002 and abs(close - 0.1) < 0.002, f"its tone is 0.1 high, 1 kHz at -20 dBFS (peaks {peaks:.4f}, close in {close:.4f})")
        e.seek_frame(20)
        e.play()
        e.meters()
        time.sleep(0.6)
        m = e.meters()
        e.pause()
        c.expect(abs(m.master_left - 0.1) < 0.005 and abs(m.master_right - 0.1) < 0.005,
                 f"playing, the mix's left and right read 0.1: A1 hard left, A2 hard right ({m.master_left:.4f}, {m.master_right:.4f})")

        print("== the leader")
        leader = e.add_generated("leader", rate=RATE)
        row = e.clips([leader])[0]
        c.expect(row.get("generated") == "leader" and row["length"] == 8 * 24 * F, f"a leader: 8 seconds ({row['length'] // F} frames)")
        item = e.edit_source("overwrite", seq, leader, ["V1", "A1", "A2"], 0, 8 * 24 * F, LEADER_AT * F)["placed"][0]["item"]
        first = show(LEADER_AT)
        drawn = e.title(item, CANVAS, picture=True)["picture"]
        x, y, w, h, rgba = drawn
        pic = np.frombuffer(rgba, np.uint8).reshape(h, w, 4)[..., :3].astype(np.float32) / 255
        c.expect((x, y, w, h) == (0, 0, *CANVAS) and np.abs(first - pic).max() < 2e-3, "its first frame is the 8, as GetTitle draws it")
        frames = {n: show(LEADER_AT + n) for n in (0, 23, 24, 143, 144, 145, 191)}
        same = lambda p, q: np.abs(frames[p] - frames[q]).max() < 1e-6  # noqa: E731
        c.expect(same(0, 23) and not same(23, 24), "a new number each second (frame 24 is the 7)")
        c.expect(not same(143, 144) and not same(144, 145) and frames[145].max() < 1e-6 and frames[191].max() < 1e-6,
                 "the 2 for one frame (144), then black to the end")
        wave = e.waveform(LEADER_AT * F, (LEADER_AT + 192) * F, 192, track=a1)
        loud = [k for k, v in enumerate(wave.max) if v > 0.01]
        c.expect(loud == [144] and abs(wave.max[144] - 0.1) < 0.002, f"its sound: one frame of tone on the 2's frame, silence else ({loud})")
        e.set_render_preset(LOSSLESS, {"name": LOSSLESS, "ext": "mkv", "format": "matroska",
                                       "video": {"codec": "ffv1", "pix_fmt": "yuv422p10le", "args": ["-level", "3"]},
                                       "audio": {"codec": "pcm_s24le"}, "note": "generated check"})
        job = e.render(seq, LOSSLESS, frm=LEADER_AT, to=LEADER_AT + 192, path=os.path.join(out, "leader.mkv"))
        t0 = time.time()
        while time.time() - t0 < 120:
            j = next((r for r in e.status().renders if r.id == job), None)
            if j and j.state in ("done", "failed", "cancelled"):
                break
            time.sleep(0.05)
        c.expect(j.state == "done", f"the leader renders ({j.state} {j.note})")
        if j.state == "done":
            w, h = CANVAS
            raw = subprocess.run(["ffmpeg", "-v", "error", "-i", os.path.join(out, "leader.mkv"), "-f", "rawvideo", "-pix_fmt", "yuv422p10le", "-"],
                                 capture_output=True, check=True).stdout
            per = w * h * 4
            wrong = []
            for n, want in frames.items():
                got = np.frombuffer(raw[n * per:n * per + w * h * 2], np.uint16).reshape(h, w) / 4.0
                off = np.abs(got - luma(want)).max()
                if off > 0.25:
                    wrong.append((n, round(float(off), 3)))
            c.expect(not wrong, f"rendered, its frames are the monitor's, every pixel to the 10-bit step ({wrong or 'all right'})")
            pcm = subprocess.run(["ffmpeg", "-v", "error", "-i", os.path.join(out, "leader.mkv"), "-f", "f32le", "-ac", "2", "-"],
                                 capture_output=True, check=True).stdout
            s = np.abs(np.frombuffer(pcm, np.float32).reshape(-1, 2)).max(axis=1)
            spf = 48000 * 1001 / 24000
            loud = np.flatnonzero(s > 0.01)
            c.expect(len(loud) > 0 and abs(loud[0] - 144 * spf) <= 2 and abs(loud[-1] - 145 * spf) <= 2,
                     f"and its pop is heard on the 2's frame alone (samples {loud[:1]} to {loud[-1:]}, the frame {144 * spf:.0f} to {145 * spf:.0f})")

        print("== silence")
        quiet = e.add_generated("silence", rate=RATE)
        row = e.clips([quiet])[0]
        c.expect(row.get("generated") == "silence" and row["tracks"] == ["A1", "A2"] and not row.get("title"), f"silence: sound tracks only ({row['tracks']})")
        e.edit_source("overwrite", seq, quiet, ["A1"], 0, 48 * F, 400 * F, patch={"A1": a1})
        c.expect(max(e.waveform(400 * F, 448 * F, 48, track=a1).max) == 0, "it draws nothing")

        print("== an adjustment layer")
        adj = e.add_generated("adjustment")
        row = e.clips([adj])[0]
        c.expect(row["tracks"] == ["V1"] and row["generated"] == "adjustment" and abs(row["length"] - 10 * 705_600_000) <= 705_600_000 // 23,
                 f"one picture track, no sound, 10 seconds to the frame ({row['tracks']}, {row['generated']}, {row['length']})")

        print("== refused")
        try:
            e.add_generated("noise")
            c.expect(False, "a kind it does not make: refused")
        except EngineError as ex:
            c.expect("bars, leader, silence or adjustment" in str(ex), f"a kind it does not make: refused ({ex})")
    finally:
        try:
            e.pause()
        except Exception:  # noqa: BLE001
            pass
        e.set_output(folder=was[0], takeover=was[1])
        e.close_project()
    print(f"Generated check: {'PASS' if not c.failures else 'FAIL'}")
    sys.exit(1 if c.failures else 0)


if __name__ == "__main__":
    main()
