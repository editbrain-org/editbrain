"""Output, part 1: the render queue, and sound rendered to the sample.

    .venv/bin/python python/m7c_output_check.py --dir /tmp/m7c

The sound recorder's file from scripts/m7_sound_media.sh, ingested into a fresh
library: its two channels cut into a sequence on A1 and A2, A1 with a second piece
joined on (a join fade), each track panned, A2 at half gain. The WAV stereo preset
renders it; the file is compared with a mix made here from the source samples with the
engine's join fades and constant-power pan worked out again: every sample the same
24-bit value, lined up to the sample (one sample off they differ). A render of the marks
is the marked range; a sequence edited after queuing renders as queued. In the
background a render holds still while the sequence plays and goes on when it stops;
taking over, it renders while playing. A canceled render leaves no file; names are
numbered rather than overwriting; a preset of one's own renders; a built-in preset
cannot be changed; a sound-only sequence through a preset with picture renders over black.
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
from check_media import fresh_library, probe_streams, prune_project_libraries  # noqa: E402
import check_media as CM  # noqa: E402
from editbrain.client import Engine, EngineError, test_media  # noqa: E402

SOURCE = test_media("m7s/src/recorder.wav")
LIBRARIES = test_media("m7o")
prune_project_libraries(os.path.dirname(LIBRARIES), "output")  # the libraries its projects of runs before were given
RATE = (24000, 1001)
F = 705_600_000 * 1001 // 24000  # flicks a frame
S = 705_600_000 // 48000  # flicks a sample
SPF = 2002  # samples a frame at 23.976


class Check:
    def __init__(self):
        self.fails = []

    def expect(self, ok, what):
        print(f"  {'ok' if ok else 'FAIL'}: {what}")
        if not ok:
            self.fails.append(what)


def source(e, clip, track, a, b):
    """The clip's samples [a, b) of `track`, as the engine reads them (its waveform, a
    pixel a sample)."""
    out = []
    for x in range(a, b, 48000):
        n = min(48000, b - x)
        w = e.waveform(x * S, (x + n) * S, n, clip=clip, clip_track=track, exact=True)
        # A pixel's least and greatest include 0, so one sample a pixel is their sum.
        out.extend(lo + hi for lo, hi in zip(w.min, w.max))
    return np.array(out, dtype=np.float32)


def ramp(x):
    return (np.sin(np.clip(x, 0.0, 1.0) * (np.pi / 2)) ** 2).astype(np.float32)


def track_samples(e, clip, pieces, fade, length, file_len):
    """A track as the engine's TrackSource reads it: each piece (at, len, source_in in
    samples, of `clip`'s track) with a sin² fade where it cuts into material, centered
    on its edge, in float32 as the engine does it."""
    out = np.zeros(length, dtype=np.float32)
    h = fade // 2
    for (track, at, ln, src_in) in pieces:
        end = at + ln
        hin = h if src_in > 0 else 0
        hout = h if src_in + ln < file_len else 0
        start, stop = at - hin, end + hout
        a, b = max(start, 0), min(stop, length)
        v = source(e, clip, track, src_in + a - at, src_in + b - at)
        t = np.arange(a, b)
        gin = ramp((t - (at - hin)) / (2 * hin) + 0.5 / (2 * hin)) if hin else np.ones(len(t), np.float32)
        gout = ramp(((end + hout) - t) / (2 * hout) - 0.5 / (2 * hout)) if hout else np.ones(len(t), np.float32)
        flat = (t >= at + hin) & (t < end - hout)
        edge = ~flat
        out[a:b][flat] = v[flat]
        out[a:b][edge] = out[a:b][edge] + v[edge] * (gin[edge] * gout[edge])
    return out


def pan_gains(gain, pan):
    g, p = np.float32(gain), np.float32(max(-1.0, min(1.0, pan)))
    return g * np.sqrt((np.float32(1) - p) / np.float32(2)), g * np.sqrt((np.float32(1) + p) / np.float32(2))


def q24(x):
    """24-bit steps as FFmpeg makes them from floats: rounded to 32 bits, the low 8
    dropped."""
    return np.floor(np.rint(np.clip(x.astype(np.float64), -1.0, 1.0 - 2.0 ** -31) * 2.0 ** 31) / 256).astype(np.int64)


def steps(x):
    """A file's floats back to its 24-bit steps."""
    return np.round(x.astype(np.float64) * (1 << 23)).astype(np.int64)


def read_wav(path):
    """A rendered file's samples, left and right, as floats (24-bit steps exactly)."""
    raw = subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-i", path, "-f", "f32le", "-acodec", "pcm_f32le", "-"], capture_output=True, check=True).stdout
    a = np.frombuffer(raw, dtype=np.float32)
    return a[0::2], a[1::2]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--socket")
    a = ap.parse_args()
    c = Check()
    e = Engine(a.socket)
    st = e.status()
    was = CM.output_was(st)
    out = os.path.join(a.dir, "renders")
    shutil.rmtree(out, ignore_errors=True)
    os.makedirs(out)
    library = fresh_library(LIBRARIES)

    def wait(job, secs=60, states=("done", "failed", "cancelled")):
        t0 = time.time()
        while time.time() - t0 < secs:
            j = next((r for r in e.status().renders if r.id == job), None)
            if j and j.state in states:
                return j
            time.sleep(0.05)
        return next((r for r in e.status().renders if r.id == job), None)

    try:
        e.set_output(folder=out, takeover=False)
        jobs = e.ingest(library, [SOURCE])
        t0 = time.time()
        while time.time() - t0 < 300:
            j = next((j for j in e.status().ingest if j.library == jobs[0]["library"] and j.job == jobs[0]["job"]), None)
            if j and j.state in ("done", "rejected", "failed"):
                break
            time.sleep(0.2)
        key = j.key
        media = next(m for m in e.list_media(library) if m.key == key)
        file_len = media.frames  # sound only: frames is 0
        e.close_project()
        path = os.path.join(a.dir, "output.ebp")
        for ext in ("", "-wal", "-shm"):
            if os.path.exists(path + ext):
                os.remove(path + ext)
        shutil.rmtree(os.path.splitext(path)[0] + " Bins", ignore_errors=True)
        e.open_project(path)
        clip = e.add_clip("recorder", key)
        file_len = 130 * 48000
        seq = e.add_sequence("mix", RATE)
        a1, a2 = e.add_track(seq, "audio", "A1"), e.add_track(seq, "audio", "A2")
        e.edit_source("overwrite", seq, clip, ["A1", "A2"], 24 * F, 240 * F, 0)
        e.edit_source("overwrite", seq, clip, ["A1"], 1000 * F, 120 * F, 240 * F, patch={"A1": a1})
        items = {t["id"]: t["items"] for t in e.timeline(seq)["tracks"]}
        for i in items[a1]:
            e.set_property(i["id"], "editbrain.pan", -0.5)
        for i in items[a2]:
            e.set_property(i["id"], "editbrain.pan", 0.7)
        e.set_property(a2, "editbrain.gain", 0.5)
        fade = round(e.status().join_fade_ms * 48)
        length = 360 * SPF

        print("== the mix, rendered to the sample")
        job = e.render(seq, "WAV stereo")
        j = wait(job)
        c.expect(j and j.state == "done" and j.path == os.path.join(out, "mix WAV stereo.wav") and os.path.isfile(j.path),
                 f"WAV stereo renders the whole sequence into the output folder ({j and j.state} {j and j.path} {j and j.note})")
        left, right = read_wav(j.path)
        p1 = [("A1", 0, 240 * SPF, 24 * SPF), ("A1", 240 * SPF, 120 * SPF, 1000 * SPF)]
        p2 = [("A2", 0, 240 * SPF, 24 * SPF)]
        t1 = track_samples(e, clip, p1, fade, length, file_len)
        t2 = track_samples(e, clip, p2, fade, length, file_len)
        g1, g2 = pan_gains(1.0, -0.5), pan_gains(0.5, 0.7)
        want_l = (np.float32(0) + t1 * g1[0]) + t2 * g2[0]
        want_r = (np.float32(0) + t1 * g1[1]) + t2 * g2[1]
        c.expect(len(left) == length, f"{len(left)} samples: the sequence's 360 frames ({length})")
        n = min(len(left), length)
        same_l, same_r = steps(left[:n]) == q24(want_l[:n]), steps(right[:n]) == q24(want_r[:n])
        c.expect(n == length and same_l.all() and same_r.all(),
                 f"left and right are the mix worked out here, every sample to the 24-bit step ({int((~same_l).sum())} and {int((~same_r).sum())} differ)")
        off = int((steps(left[1:n]) != q24(want_l[:n - 1])).sum())
        c.expect(off > n // 2, f"and one sample off they differ ({off} of {n - 1})")
        joint = slice(240 * SPF - fade, 240 * SPF + fade)
        c.expect((steps(left[joint]) == q24(want_l[joint])).all() and (steps(right[joint]) == q24(want_r[joint])).all(), "across A1's join too, its fade as playback makes it")

        print("== marks, and the sequence as queued")
        e.set_marks(seq, mark_in=24 * F, mark_out=120 * F)
        job = e.render(seq, "WAV stereo")
        e.set_property(a2, "editbrain.gain", 0.0)  # an edit after queuing: not in this render
        j = wait(job)
        l2, r2 = read_wav(j.path)
        s0, s1 = 24 * SPF, 120 * SPF
        c.expect(j.path.endswith("mix WAV stereo 2.wav"), f"the next is numbered rather than overwriting ({os.path.basename(j.path)})")
        c.expect(len(l2) == s1 - s0 and (steps(r2) == q24(want_r[s0:s1])).all() and (steps(l2) == q24(want_l[s0:s1])).all(),
                 f"the marks render the marked frames, {len(l2)} samples (want {s1 - s0}), as the sequence was when queued")
        e.set_property(a2, "editbrain.gain", 0.5)
        e.set_marks(seq, clear_in=True, clear_out=True)

        print("== held while playing, or taking over")
        e.play_sequence(seq)
        time.sleep(0.5)
        e.play()
        time.sleep(0.3)
        job = e.render(seq, "WAV stereo", 0, 360)
        time.sleep(1.0)
        j = wait(job, 0.1)
        c.expect(j.state == "held" and j.done == 0, f"in the background it holds still while the sequence plays ({j.state}, {j.done:.2f} done)")
        e.shuttle(0)
        j = wait(job, 10)
        c.expect(j.state == "done", f"and renders once it stops ({j.state})")
        e.set_output(takeover=True)
        e.play()
        time.sleep(0.3)
        job = e.render(seq, "WAV stereo", 0, 360)
        j = wait(job, 10)
        playing = e.status().motion_num != 0
        e.shuttle(0)
        c.expect(j.state == "done" and playing, f"taking over, it renders while the sequence plays ({j.state})")
        e.set_output(takeover=False)

        print("== cancel, presets")
        e.play()
        time.sleep(0.3)
        job = e.render(seq, "WAV stereo", 0, 360)
        time.sleep(0.3)
        e.cancel_render(job)
        j = wait(job, 5)
        e.shuttle(0)
        c.expect(j.state == "cancelled" and not os.path.exists(j.path) and not os.path.exists(j.path + ".part"), f"a canceled render leaves no file ({j.state})")
        names = [p["name"] for p in e.render_presets()]
        c.expect({"H.264", "ProRes 422 HQ", "DNxHR HQ", "WAV stereo", "YouTube 1080p", "Reels, Stories, TikTok", "Feed 4:5", "Square"} <= set(names),
                 f"the presets: masters and uploads by platform ({len(names)})")
        wav = next(p for p in e.render_presets() if p["name"] == "WAV stereo")
        try:
            e.set_render_preset("WAV stereo", dict(wav, audio={"codec": "pcm_s16le"}))
            refused = False
        except EngineError:
            refused = True
        c.expect(refused, "a built-in preset can't be changed")
        e.set_render_preset("WAV 16-bit", dict(wav, audio={"codec": "pcm_s16le"}))
        j = wait(e.render(seq, "WAV 16-bit", 0, 24))
        info = ",".join(probe_streams(j.path, ["codec_name"]))
        c.expect(j.state == "done" and info == "pcm_s16le", f"a preset of one's own renders ({info})")
        e.set_render_preset("WAV 16-bit", remove=True)
        c.expect("WAV 16-bit" not in [p["name"] for p in e.render_presets()], "and is removed")
        j = wait(e.render(seq, "H.264", 0, 24))
        info = probe_streams(j.path, ["codec_name", "width", "height"])
        c.expect(j.state == "done" and info[:2] == ["h264,1920,1080", "aac"], f"a sound-only sequence through a preset with picture renders over black, 1920x1080 ({j.state} {j.note} {info})")
        # Into a bin: the first makes "Renders", the second joins it; each one undo step.
        def renders_bins():
            return [o for o in e.objects("editbrain.bin") if o["props"].get("editbrain.name") == "Renders"]

        def in_bin(job, secs=60):
            t0 = time.time()
            while time.time() - t0 < secs:
                j = next(r for r in e.status().renders if r.id == job)
                if j.state in ("failed", "cancelled") or "Renders" in j.note:
                    return j
                time.sleep(0.05)
            return j
        c.expect(not renders_bins(), "no Renders bin to begin with")
        first = in_bin(e.render(seq, "WAV stereo", 0, 24, bin="Renders"))
        bins = renders_bins()
        contents = bins[0]["props"].get("editbrain.contents", []) if bins else []
        clips = {o["id"]: o for o in e.objects("editbrain.clip")}
        c.expect(first.note.endswith("in Renders") and len(bins) == 1 and len(contents) == 1 and contents[0] in clips,
                 f"a render into a bin makes the bin and puts its clip there ({first.note}; {len(bins)} bins, {contents})")
        if contents and contents[0] in clips:
            name = clips[contents[0]]["props"].get("editbrain.name")
            c.expect(name == os.path.splitext(os.path.basename(first.path))[0], f"the clip is named after the file ({name})")
        c.expect(e.project()["undo"] == "render into Renders", f"as one undo step ({e.project()['undo']!r})")
        second = in_bin(e.render(seq, "WAV stereo", 0, 24, bin="Renders"))
        bins = renders_bins()
        c.expect(second.note.endswith("in Renders") and len(bins) == 1 and len(bins[0]["props"].get("editbrain.contents", [])) == 2,
                 f"a second goes into the same bin ({second.note}; {[b['props'].get('editbrain.contents') for b in bins]})")
        e.undo()
        bins = renders_bins()
        c.expect(len(bins) == 1 and len(bins[0]["props"].get("editbrain.contents", [])) == 1, "undo takes the second clip out")
        e.undo()
        c.expect(not renders_bins(), "and undo again takes the first and the bin it made")
        e.clear_rendered()
        c.expect(not e.status().renders, "finished renders are cleared")
    finally:
        try:
            e.shuttle(0)
            e.close_project()
        except Exception:  # noqa: BLE001
            pass
        e.set_output(folder=was[0], takeover=was[1])
        shutil.rmtree(library, ignore_errors=True)
    for f in c.fails:
        print(f"FAIL: {f}")
    print(f"M7c output check: {'FAIL' if c.fails else 'PASS'}")
    sys.exit(1 if c.fails else 0)


if __name__ == "__main__":
    main()
