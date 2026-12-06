"""Output, part 2: picture.

    .venv/bin/python python/m7c_output_picture_check.py --dir /tmp/m7c

Two test pictures made here with FFmpeg and ingested into a fresh library: A, 1280x720
at 23.976 with stereo sound, and B, 640x360 at 25 fps in other colors (both change
every frame). A 1280x720 23.976 sequence: V1
is A for 3 s, then B for 2 s (another size and rate: fitted, at its own speed); V2 is B
at 1:1 over A for 1.5 s; A's sound on A1 and A2. Every built-in preset with picture
renders it, and each file plays back in FFmpeg frame exact against the engine's own
picture: at sampled frames its luma is the engine's canvas (read from the originals,
made luma by the BT.709 sums) placed on the file's frame the way the readout places it,
within the codec's loss, and that frame's rather than either neighbor's where they
differ; with as many frames as the sequence, tagged Rec. 709. Its sound is the WAV
stereo render's: every sample the same where it is PCM, lined up to the sample where it
is AAC. Reframes: crops at the center and to either side, fit with bars, a blurred fill;
a size of one's own. Bad sizes and reframes are refused. In the background a picture
render holds still while the sequence plays (the source monitor parked on a
sequence an undo takes away); canceled, it leaves no file.
"""

import argparse
import math
import os
import shutil
import subprocess
import sys
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
from check_media import fresh_library  # noqa: E402
import check_media as CM  # noqa: E402
from editbrain.client import Engine, EngineError, test_media  # noqa: E402

LIBRARIES = test_media("m7op")
FLICKS = 705_600_000
RATE = (24000, 1001)
F = FLICKS * 1001 // 24000  # flicks a sequence frame
CANVAS = (1280, 720)
LENGTH = 120  # frames
# Frames looked at: each cut and either side of it, and some between.
SAMPLED = [0, 1, 23, 24, 25, 41, 59, 60, 71, 72, 73, 97, 119]
# A rendered frame's mean luma error at most, in 8-bit codes, by codec.
LOSS = {"prores_ks": 0.5, "dnxhd": 1.0, "libx264": 1.5, "libx265": 1.5}


class Check:
    def __init__(self):
        self.fails = []

    def expect(self, ok, what):
        print(f"  {'ok' if ok else 'FAIL'}: {what}")
        if not ok:
            self.fails.append(what)


def rect(reframe, offset, src, dst):
    """Where a `src` canvas lands on a `dst` frame, as compositor::Reframe::rect."""
    (sw, sh), (dw, dh) = src, dst
    s = min(dw / sw, dh / sh) if reframe in ("fit", "blur") else max(dw / sw, dh / sh)
    w, h = sw * s, sh * s
    x, y = (dw - w) / 2, (dh - h) / 2
    if reframe == "crop":
        x, y = x + x * offset, y + y * offset
    return x, y, w, h


def weights(out_n, src_n, off, length):
    """One axis of the readout's area filter as a matrix: up to 8 bilinear taps across
    each output pixel's footprint, edges clamped; rows outside the picture are zero."""
    w = np.zeros((out_n, src_n))
    k = src_n / length
    n = int(min(max(math.ceil(k), 1), 8))
    for o in range(out_n):
        p = o + 0.5
        if not off <= p < off + length:
            continue
        q = (p - off) * k
        for i in range(n):
            t = q + ((i + 0.5) / n - 0.5) * k - 0.5
            f = math.floor(t)
            a, b = min(max(f, 0), src_n - 1), min(max(f + 1, 0), src_n - 1)
            w[o, a] += (1 - (t - f)) / n
            w[o, b] += (t - f) / n
    return w


def luma(rgb):
    return rgb[..., 0] * 0.2126 + rgb[..., 1] * 0.7152 + rgb[..., 2] * 0.0722


def placed(rgb, size, reframe="crop", offset=0.0):
    """The engine's canvas (h, w, 3 floats) placed on a frame `size` as the readout does
    it: its luma in 8-bit codes, black (16) outside the picture."""
    x, y, w, h = rect(reframe, offset, CANVAS, size)
    wy = weights(size[1], CANVAS[1], y, h)
    wx = weights(size[0], CANVAS[0], x, w)
    return 16 + 219 * (wy @ luma(rgb) @ wx.T)


def probe(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries",
                          "stream=codec_type,codec_name,width,height,pix_fmt,nb_frames,duration_ts,color_primaries,color_transfer,color_space,color_range",
                          "-of", "json", path], capture_output=True, text=True, check=True).stdout
    import json
    return {s["codec_type"]: s for s in json.loads(out)["streams"]}


def frames_y(path, v, frames):
    """Luma of `frames` of the file's picture in 8-bit codes, decoded as stored."""
    w, h, fmt = v["width"], v["height"], v["pix_fmt"]
    per = {"yuv420p": w * h * 3 // 2, "yuv422p": w * h * 2, "yuv422p10le": w * h * 4, "yuv420p10le": w * h * 3}[fmt]
    pick = "+".join(f"eq(n,{n})" for n in frames)
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", path, "-vf", f"select='{pick}'", "-fps_mode", "passthrough",
                          "-f", "rawvideo", "-pix_fmt", fmt, "-"], capture_output=True, check=True).stdout
    out = {}
    for i, n in enumerate(frames):
        chunk = raw[i * per:(i + 1) * per]
        if fmt in ("yuv422p10le", "yuv420p10le"):
            out[n] = np.frombuffer(chunk[:w * h * 2], np.uint16).reshape(h, w) / 4.0
        else:
            out[n] = np.frombuffer(chunk[:w * h], np.uint8).reshape(h, w).astype(float)
    return out


def sound(path, fmt="f32le", channels=2):
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", path, "-map", "0:a", "-f", fmt, "-acodec", f"pcm_{fmt}", "-"],
                         capture_output=True, check=True).stdout
    a = np.frombuffer(raw, np.float32 if fmt == "f32le" else np.int32)
    return a.reshape(-1, channels)


def lag(got, want, around=64):
    """The shift of `got` against `want` that lines them up best, and how well."""
    a, b = 48000, 48000 + 96000  # a stretch with sound in it
    best = max(range(-around, around + 1), key=lambda d: float(np.dot(got[a + d:b + d, 0], want[a:b, 0])))
    g, w = got[a + best:b + best, 0], want[a:b, 0]
    return best, float(np.dot(g, w) / math.sqrt(np.dot(g, g) * np.dot(w, w)))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--socket")
    a = ap.parse_args()
    c = Check()
    e = Engine(a.socket)
    st = e.status()
    was = CM.output_was(st)
    out = os.path.join(a.dir, "picture_renders")
    shutil.rmtree(out, ignore_errors=True)
    os.makedirs(out)
    src_a, src_b = os.path.join(a.dir, "pic_a2398.mov"), os.path.join(a.dir, "pic_b25_hue.mov")
    if not os.path.isfile(src_a):
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=size=1280x720:rate=24000/1001",
                        "-f", "lavfi", "-i", "aevalsrc=0.3*sin(2*PI*440*t)*(1+sin(2*PI*0.7*t))/2|0.3*sin(2*PI*660*t):s=48000",
                        "-t", "6", "-c:v", "libx264", "-g", "6", "-pix_fmt", "yuv420p", "-c:a", "pcm_s24le", src_a], check=True)
    if not os.path.isfile(src_b):
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=25,hue=h=120", "-t", "6",
                        "-c:v", "libx264", "-g", "5", "-pix_fmt", "yuv420p", src_b], check=True)
    library = fresh_library(LIBRARIES)

    def wait(job, secs=120, states=("done", "failed", "cancelled")):
        t0 = time.time()
        while time.time() - t0 < secs:
            j = next((r for r in e.status().renders if r.id == job), None)
            if j and j.state in states:
                return j
            time.sleep(0.05)
        return next((r for r in e.status().renders if r.id == job), None)

    def render(preset, **kw):
        t0 = time.time()
        j = wait(e.render(seq, preset, **kw))
        return j, time.time() - t0

    try:
        e.set_output(folder=out, takeover=True)
        keys = []
        for src in (src_a, src_b):
            jobs = e.ingest(library, [src])
            t0 = time.time()
            while time.time() - t0 < 300:
                j = next((j for j in e.status().ingest if j.library == jobs[0]["library"] and j.job == jobs[0]["job"]), None)
                if j and j.state in ("done", "rejected", "failed"):
                    break
                time.sleep(0.2)
            keys.append(j.key)
        e.close_project()
        path = os.path.join(a.dir, "picture.ebp")
        for ext in ("", "-wal", "-shm"):
            if os.path.exists(path + ext):
                os.remove(path + ext)
        shutil.rmtree(os.path.splitext(path)[0] + " Bins", ignore_errors=True)
        e.open_project(path)
        clip_a, clip_b = e.add_clip("A", keys[0]), e.add_clip("B", keys[1])
        seq = e.add_sequence("picture", RATE, size=CANVAS)
        v1 = e.add_track(seq, "video", "V1")
        v2 = e.add_track(seq, "video", "V2")
        e.add_track(seq, "audio", "A1")
        e.add_track(seq, "audio", "A2")
        e.edit_source("overwrite", seq, clip_a, ["V1", "A1", "A2"], 0, 72 * F, 0)
        e.edit_source("overwrite", seq, clip_b, ["V1"], FLICKS, 48 * F, 72 * F)
        e.edit_source("overwrite", seq, clip_b, ["V1"], 0, 36 * F, 24 * F, patch={"V1": v2})
        tracks = {t["name"]: t for t in e.timeline(seq)["tracks"]}
        inset = tracks["V2"]["items"][0]["id"]
        e.set_property(inset, "editbrain.fit", "1:1")
        c.expect(len(tracks["V1"]["items"]) == 2 and len(tracks["V2"]["items"]) == 1, "the sequence is cut: A then B on V1, B on V2")

        print("== the engine's own picture")
        e.play_sequence(seq, size=CANVAS)
        wanted = sorted({m for n in SAMPLED for m in (n - 1, n, n + 1) if 0 <= m < LENGTH})
        ref = {}
        t0 = time.time()
        for n in wanted:
            e.seek_frame(n)
            t1 = time.time()
            while time.time() - t1 < 5 and e.status().pacer.shown_frame != n:
                time.sleep(0.01)
            px = np.frombuffer(e.read_pixels(0, 0, *CANVAS, originals=True), np.float32).reshape(CANVAS[1], CANVAS[0], 4)
            ref[n] = px[..., :3].copy()
        print(f"  read {len(ref)} frames from the originals in {time.time() - t0:.1f} s")

        def judge(name, path, size, reframe="crop", offset=0.0, loss=2.0, off=0):
            """The file's picture against the engine's, placed on its frame; `off` reads
            the file that many frames late, which should be caught."""
            v = probe(path)["video"]
            got = frames_y(path, v, [n + off for n in SAMPLED if n + off < LENGTH])
            got = {n: got[n + off] for n in SAMPLED if n + off in got}
            want = {n: placed(ref[n], size, reframe, offset) for n in wanted}
            worst, wrong = 0.0, []
            if off:
                return wrong_frames(got, want)
            for n in SAMPLED:
                err = float(np.abs(got[n] - want[n]).mean())
                worst = max(worst, err)
            wrong = wrong_frames(got, want)
            c.expect(not wrong and worst <= loss,
                     f"{name}: every frame looked at is the engine's own, mean luma error at most {worst:.2f} codes (limit {loss})"
                     + (f"; nearer a neighbor: {wrong}" if wrong else ""))
            return v

        def wrong_frames(got, want):
            """Frames nearer a neighbor's picture than their own, where the two differ."""
            wrong = []
            for n in got:
                for m in (n - 1, n + 1):
                    if m not in want:
                        continue
                    differ = np.abs(want[n] - want[m]) > 20
                    if differ.sum() < 50:
                        continue
                    right = float(np.abs(got[n] - want[n])[differ].mean())
                    other = float(np.abs(got[n] - want[m])[differ].mean())
                    if not right * 3 < other:
                        wrong.append((n, m, round(right, 1), round(other, 1)))
            return wrong

        print("== the WAV stereo render, the sound's reference")
        j, _ = render("WAV stereo")
        wav = sound(j.path, "s32le")
        c.expect(j.state == "done" and len(wav) == LENGTH * 2002, f"the mix renders {len(wav)} samples, {LENGTH} frames of 2002")
        wav_f = wav.astype(np.float64) / 2 ** 31

        print("== every preset with picture")
        # (The preset with no transform is for an ACES project: the color check renders it.)
        presets = [p for p in e.render_presets() if p["builtin"] and p.get("video") and not p["video"].get("color")]
        for p in presets:
            name = p["name"]
            j, secs = render(name)
            if j.state != "done":
                c.expect(False, f"{name} renders ({j.state}: {j.note})")
                continue
            info = probe(j.path)
            v = info["video"]
            size = tuple(p["size"]) if p.get("size") else CANVAS
            tags = (v.get("color_primaries"), v.get("color_transfer"), v.get("color_space"), v.get("color_range"))
            # ProRes has no range flag: it is always video range.
            range_ok = tags[3] == "tv" or (tags[3] is None and v["codec_name"] == "prores")
            # A preset's own arguments may store the planes it is fed more thinly (10-bit
            # H.265 is fed 4:2:2 and stored 4:2:0).
            args = p["video"].get("args", [])
            stored = args[args.index("-pix_fmt") + 1] if "-pix_fmt" in args else p["video"]["pix_fmt"]
            c.expect((v["width"], v["height"]) == size and v["pix_fmt"] == stored and int(v.get("nb_frames", 0)) == LENGTH
                     and tags[:3] == ("bt709", "bt709", "bt709") and range_ok,
                     f"{name}: {v['codec_name']} {v['width']}x{v['height']} {v['pix_fmt']}, {v.get('nb_frames')} frames, tagged {tags}; "
                     f"rendered in {secs:.1f} s ({LENGTH / secs:.0f} frames a second)")
            judge(name, j.path, size, loss=LOSS.get(p["video"]["codec"], 2.0) * (1.5 if size != CANVAS else 1))
            if name == "H.264":
                caught = {w[0] for w in judge(name, j.path, size, off=1)}
                missed = [n for n in SAMPLED[:-1] if n not in caught]
                c.expect(not missed, f"read one frame late, {len(caught)} of the {len(SAMPLED) - 1} frames looked at are caught (missed {missed})")
            wide = {"5.1": 6, "7.1": 8}.get(p["audio"].get("layout") or "")
            if wide:
                # A surround file of a stereo mix: the mix in its front left and right, to
                # the sample, the other channels silent.
                s = sound(j.path, "s32le", wide)
                same = len(s) == len(wav) and np.array_equal(s[:, :2], wav) and not s[:, 2:].any()
                c.expect(same, f"{name}: {wide} channels, the stereo mix in the front left and right, every sample the same, the rest silent ({len(s)} samples)")
            elif p["audio"]["codec"].startswith("pcm"):
                s = sound(j.path, "s32le")
                same = len(s) == len(wav) and np.array_equal(s, wav)
                c.expect(same, f"{name}: its sound is the mix, every sample the same ({len(s)} samples)")
            else:
                # AAC codes whole blocks of 1024: the file says where the sound ends,
                # and FFmpeg decoding to raw keeps the last block's padding past it.
                s = sound(j.path)
                d, r = lag(s.astype(np.float64), wav_f)
                kept = int(info["audio"].get("duration_ts", 0))
                c.expect(d == 0 and r > 0.99 and kept == len(wav) and len(wav) <= len(s) < len(wav) + 1024,
                         f"{name}: its AAC sound lines up with the mix to the sample (shift {d}, correlation {r:.4f}), "
                         f"{kept} samples long ({len(s) - len(wav)} of the last block's padding past it)")

        print("== reframes and sizes")
        tall = (1080, 1920)
        for reframe, offset in (("crop", -1.0), ("crop", 0.5), ("fit", 0.0)):
            j, _ = render("Reels, Stories, TikTok", reframe=reframe, offset=offset, path=os.path.join(out, f"reframe {reframe} {offset}.mp4"))
            judge(f"9:16 {reframe} {offset:+}", j.path, tall, reframe, offset, loss=2.25)
        j, _ = render("Reels, Stories, TikTok", reframe="blur", path=os.path.join(out, "reframe blur.mp4"))
        got = frames_y(j.path, probe(j.path)["video"], [41])[41]
        x, y, w, h = rect("blur", 0, CANVAS, tall)
        inside = got[int(y) + 2:int(y + h) - 2]
        fit = placed(ref[41], tall, "fit")[int(y) + 2:int(y + h) - 2]
        above = got[: int(y) - 2]
        c.expect(float(np.abs(inside - fit).mean()) < 2.25 and above.std() > 5 and above.mean() > 40,
                 f"blur: the picture fitted in the middle ({np.abs(inside - fit).mean():.2f}), over a fill of it, not black "
                 f"(above it: mean {above.mean():.0f}, spread {above.std():.0f})")
        j, _ = render("H.264", size=(640, 360), path=os.path.join(out, "half.mp4"))
        judge("H.264 at half size (640x360)", j.path, (640, 360), loss=2.0)
        for bad, kw in (("an odd size", dict(size=(641, 360))), ("a width alone", dict(size=(640, 0))),
                        ("an unknown reframe", dict(reframe="stretch")), ("a crop off the edge", dict(offset=1.5))):
            try:
                e.render(seq, "H.264", **kw)
                c.expect(False, f"{bad} is refused")
            except EngineError as err:
                c.expect(True, f"{bad} is refused ({err})")

        print("== in the background, and canceled")
        e.set_output(takeover=False)
        # The source monitor plays a scratch sequence, parked, which an undo then takes
        # away. The render must still keep out of the way of the record monitor: closing
        # the parked session once left it watching nothing, so never holding.
        e.begin("scratch")
        scratch = e.add_sequence("scratch", RATE, size=CANVAS)
        sv = e.add_track(scratch, "video", "V1")
        e.overwrite(sv, 0, keys[0], 0, 24 * F)
        e.commit()
        e.set_monitor("source")
        e.play_sequence(scratch, size=CANVAS)
        e.set_monitor("record")
        e.undo()
        e.seek_frame(0)
        job = e.render(seq, "YouTube 4K", path=os.path.join(out, "held.mp4"))
        t0 = time.time()
        while time.time() - t0 < 30 and next(r for r in e.status().renders if r.id == job).done < 0.05:
            time.sleep(0.01)
        # Looped: the sequence is 3 s, and playing off its end would stop playing (and the
        # hold) inside the second watched when the hold was slow to show.
        e.play_loop(0, 72)
        j = wait(job, 3, ("held",))
        held = j is not None and j.state == "held"
        d0 = j.done if j else 0
        # Whether the picture moved meanwhile: a hold that lets go means playback stalled
        # (the moving flag follows the sound reaching the speakers) or the hold is wrong.
        moved = []
        for _ in range(10):
            st = e.status()
            moved.append((st.pacer.shown_frame, next(r for r in st.renders if r.id == job).state))
            time.sleep(0.1)
        j = next(r for r in e.status().renders if r.id == job)
        d1, still = j.done, j.state == "held" and abs(j.done - d0) < 0.01
        e.pause()
        j = wait(job, 120)
        c.expect(held and still and j.state == "done", f"held still while playing ({d0:.3f} done, a second later {d1:.3f}), then finished ({j.state})"
                 + ("" if held and still else f"; frame shown and state each 0.1 s: {moved}"))
        e.set_output(takeover=True)
        job = e.render(seq, "ProRes 422 HQ", path=os.path.join(out, "cancelled.mov"))
        t0 = time.time()
        while time.time() - t0 < 10 and next(r for r in e.status().renders if r.id == job).done < 0.1:
            time.sleep(0.01)
        e.cancel_render(job)
        j = wait(job, 10)
        left = [f for f in os.listdir(out) if f.startswith("cancelled")]
        c.expect(j.state == "cancelled" and not left, f"a canceled picture render leaves no file ({j.state}, {left})")
    finally:
        try:
            e.shuttle(0)
            e.close_project()
            e.set_output(folder=was[0], takeover=was[1])
        except EngineError:
            pass
    print(f"M7c output picture check: {'PASS' if not c.fails else 'FAIL'}")
    for f in c.fails:
        print(f"FAIL: {f}")
    return 1 if c.fails else 0


if __name__ == "__main__":
    sys.exit(main())
