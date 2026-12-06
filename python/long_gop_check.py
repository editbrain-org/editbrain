"""Long-GOP footage cut at once, through the engine alone (docs/media-resolution-spec.md).

    .venv/bin/python python/long_gop_check.py --dir /tmp/long_gop

- GetLongGopHelper: off, the helper doesn't run and says it is there beside the engine;
  turned on (the preference media.long_gop_helper), it runs, its protocol the engine's.
- A phone's kind of file (H.264 with B-frames, a two-second GOP, AAC sound) ingested into
  a bin: its clip is in the bin while its job is still making its copy (status says it is
  served, and its bin), and its pictures, read through the long-GOP helper, are the file's.
- Its copy done: the job ends done, served no more, the clip the same one, its pictures
  now from the copy and the same but for DNxHR's loss.
- Cut into a sequence on the record monitor (a window of the check's own, read back):
  where it lands, the monitor shows it within a second, not what was there before, both
  while the clip is served and once its copy has replaced it.
- Turned off, the helper is let go of.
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

ON = "media.long_gop_helper"
CONTENTS = "editbrain.contents"


def psnr(a, b):
    mse = sum((x - y) ** 2 for x, y in zip(a, b)) / max(1, len(a))
    return math.inf if mse == 0 else 10 * math.log10(255 * 255 / mse)


def frame_rgb(path, n, w, h):
    """Frame n of a file as FFmpeg decodes it, `w`x`h` 8-bit RGB rows."""
    out = subprocess.run(["ffmpeg", "-v", "error", "-i", path, "-vf", f"select=eq(n\\,{n}),scale={w}:{h}", "-frames:v", "1", "-pix_fmt", "rgb24", "-f", "rawvideo", "-"],
                         capture_output=True, check=True).stdout
    return out


F24 = 705600000 * 1001 // 24000  # a frame at 23.976, in flicks


def window_rgb(window):
    """The mean red, green and blue of the middle of an X window (xwd), or a Windows one
    (check_media.screen_pixels); on macOS, of what the window's viewer shows
    (check_media.MacWindows)."""
    if sys.platform == "darwin":
        from check_media import mac_capture
        px = mac_capture(window)
        h, w = px.shape[:2]
        return [float(v) * 255 for v in px[h // 3:2 * h // 3:6, w // 3:2 * w // 3:6].reshape(-1, 3).mean(axis=0)]
    if os.name == "nt":
        from check_media import screen_pixels
        width, height, stride, data = screen_pixels(window)
    else:
        import struct
        raw = subprocess.run(["xwd", "-silent", "-id", str(window)], capture_output=True, check=True).stdout
        h = struct.unpack(">25I", raw[:100])
        header, width, height, bpp, stride, ncolors = h[0], h[4], h[5], h[11], h[12], h[19]
        assert bpp == 32, f"xwd gave {bpp} bits a pixel"
        data = raw[header + 12 * ncolors:]
    tot, n = [0, 0, 0], 0
    for y in range(height // 3, 2 * height // 3, 6):
        for x in range(width // 3, 2 * width // 3, 6):
            b, g, r = data[y * stride + 4 * x:y * stride + 4 * x + 3]
            tot[0] += r
            tot[1] += g
            tot[2] += b
            n += 1
    return [t / max(n, 1) for t in tot]


def red(rgb):
    return rgb[0] > 150 and rgb[1] < 60 and rgb[2] < 60


def thumbnail(e, clip, at, timeout=20):
    t0 = time.time()
    while True:
        t = e.thumbnails([clip], width=320, at=[at])[0]
        if not t["pending"] or time.time() - t0 > timeout:
            return t
        time.sleep(0.1)


def cut_on_record(c, e, dirpath, library, src):
    """A sequence of solid red on the record monitor, in a window of the check's own; the
    phone file overwritten onto its first five seconds, served and then copied: how long
    until the monitor shows it."""
    import tkinter
    red_file = os.path.join(dirpath, "red.mov")
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=red:size=640x360:rate=24000/1001:duration=12",
                    "-c:v", "dnxhd", "-profile:v", "dnxhr_lb", "-pix_fmt", "yuv422p", red_file], check=True)
    red_row = e.wait_ingest(e.ingest(library, [red_file], transcribe=False, faces=False), timeout=120)[0]
    seq = e.new_sequence("cut", rate=(24000, 1001), size=(640, 360), tracks=["V1"])["sequence"]
    v1 = e.timeline(seq)["tracks"][0]["id"]
    e.overwrite(v1, 0, red_row["key"], 0, 240 * F24)
    if sys.platform == "darwin":
        # A view showing through a viewer, its picture read back from its surface.
        from check_media import MacWindows
        root = MacWindows(e, "long-GOP check")
        pic = root.add(640, 360)
    else:
        root = tkinter.Tk()
        root.title("long-GOP check")
        pic = tkinter.Frame(root, width=640, height=360, background="")
        pic.pack()
        root.update()
        window = pic.winfo_id()
    e.set_monitor("record")
    e.play_sequence(seq, size=(640, 360))
    if sys.platform == "darwin":
        window = root.monitor(pic, "record")
    else:
        e.show_in(window, "record")

    def settle(secs):
        t0 = time.time()
        while time.time() - t0 < secs:
            root.update()
            time.sleep(0.02)

    def until_not_red(limit=30.0):
        t0 = time.time()
        while time.time() - t0 < limit:
            root.update()
            if not red(window_rgb(window)):
                return time.time() - t0
            time.sleep(0.05)
        return None

    try:
        for _ in range(100):
            settle(0.1)
            if e.status().viewer.window:
                break
        e.seek_frame(60)
        settle(1.0)
        c.expect(red(window_rgb(window)), f"the record monitor shows the sequence's red ({window_rgb(window)})")
        for n, when in enumerate(("served", "copied")):
            # A file of its own each time: one ingested again replaces, never cut at once.
            fresh = os.path.join(dirpath, f"IMG_{n + 2:04d}.mp4")
            shutil.copy(src, fresh)
            job = e.ingest(library, [fresh], transcribe=False, faces=False)[0]
            row = None
            for _ in range(600):
                row = next(j for j in e.status().ingest if (j.library, j.job) == (job["library"], job["job"]))
                if (when == "served" and row.served and row.media > 0) or (when == "copied" and row.state == "done" and not row.served):
                    break
                settle(0.1)
            e.overwrite(v1, 0, row.key, 0, 120 * F24)
            took = until_not_red()
            c.expect(took is not None and took < 1.0,
                     f"cut in while {when}: the record monitor shows it within a second, not the red that was there ({'never, in 30 s' if took is None else f'{took:.2f} s'}; {window_rgb(window)})")
            e.overwrite(v1, 0, red_row["key"], 0, 240 * F24)
            settle(1.0)
    finally:
        if sys.platform != "darwin":  # (there, destroy() lets go)
            e.show_in(0, "record")
        settle(0.5)
        root.destroy()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--socket")
    a = ap.parse_args()
    shutil.rmtree(a.dir, ignore_errors=True)
    os.makedirs(a.dir)
    c = Check()
    e = Engine(a.socket)
    was = e.preferences(ON).get(ON)
    library = fresh_library(test_media("long_gop"))
    try:
        print("== the helper, off and on")
        e.set_preference(ON, False)
        off = e.long_gop_helper()
        c.expect(off["on"] is False and off["running"] is False and off["available"] is True and off["why"] == "",
                 f"off: not running, and there beside the engine ({off['program']}; {off['why']})")
        e.set_preference(ON, True)
        on = e.long_gop_helper()
        c.expect(on["on"] is True and on["running"] is True and on["why"] == "" and on["version"],
                 f"turned on: it runs ({on['version']}, protocol {on['protocol']}; {on['why']})")

        print("== a phone's file cut at once")
        src = os.path.join(a.dir, "IMG_0001.mp4")
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=30", "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000",
                        "-frames:v", "150", "-t", "5", "-pix_fmt", "yuv420p", "-c:v", "libx264", "-g", "60", "-bf", "2", "-c:a", "aac", "-shortest", src], check=True)
        e.close_project()
        e.open_project(os.path.join(a.dir, "long_gop.ebp"))
        dailies = e.add_object("editbrain.bin", {"editbrain.name": "Dailies", CONTENTS: []})
        t0 = time.time()
        job = e.ingest(library, [src], transcribe=False, faces=False, bin_id=dailies)[0]

        def row():
            return next(j for j in e.status().ingest if (j.library, j.job) == (job["library"], job["job"]))

        def listed():
            return e.object(dailies)["props"].get(CONTENTS) or []

        while not listed() and time.time() - t0 < 30:
            time.sleep(0.05)
        r = row()
        in_at = time.time() - t0
        c.expect(len(listed()) == 1 and r.served and r.state in ("queued", "running") and r.media > 0,
                 f"in its bin at once, while its copy is made: served, {r.state} ({in_at:.1f} s; {r.note})")
        t1 = time.time()  # its clip made a moment before the job says so
        while row().bin != dailies and row().served and time.time() - t1 < 5:
            time.sleep(0.05)
        c.expect(row().bin == dailies or not row().served, f"while its copy is made, its job says its bin ({row().bin}, Dailies {dailies})")
        clip, media_in = listed()[0], r.media
        served = thumbnail(e, clip, 0)
        size = (served["width"], served["height"])
        mid = 75 * 705600000 // 30  # frame 75, in flicks
        served_mid = thumbnail(e, clip, mid)
        # The engine's picture and FFmpeg's are made differently (its own scaling and
        # color): the frame shown is the one most like FFmpeg's frame 75, not 74 or 76.
        like = {n: psnr(served_mid["rgb"], frame_rgb(src, n, *size)) if not served_mid["error"] else 0 for n in (74, 75, 76)}
        c.expect(not served["error"] and not served_mid["error"] and max(like, key=like.get) == 75,
                 f"its pictures read through the helper are the file's: frame 75 most like FFmpeg's 75 ({', '.join(f'{n}: {v:.1f} dB' for n, v in like.items())}; {served_mid['error']})")

        print("== its copy")
        done = e.wait_ingest(job, timeout=300)[0]
        r = row()
        c.expect(r.bin == 0, f"its copy in, its job says no bin ({r.bin})")
        c.expect(done["state"] == "done" and not r.served and done["media"] == media_in and listed() == [clip],
                 f"its copy made: done, served no more, the same clip ({done['state']}, served {r.served}, media {done['media']} was {media_in}, in the bin {listed()} for {clip}: {done['note']})")
        t_end = time.time()
        copied = thumbnail(e, clip, mid)
        while copied["error"] and time.time() - t_end < 10:
            time.sleep(0.2)
            copied = thumbnail(e, clip, mid)
        same = psnr(copied["rgb"], served_mid["rgb"]) if len(copied["rgb"]) == len(served_mid["rgb"]) else 0
        c.expect(not copied["error"] and same > 30, f"its pictures from the copy, the same but for DNxHR's loss ({same:.1f} dB; {copied['error']})")

        print("== cut into a sequence on the record monitor")
        cut_on_record(c, e, a.dir, library, src)

        print("== one that is copied first says why")
        wide = os.path.join(a.dir, "A001_anamorphic.mp4")
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=size=640x540:rate=24", "-frames:v", "48", "-pix_fmt", "yuv420p",
                        "-vf", "setsar=2/1", "-c:v", "libx264", "-g", "24", wide], check=True)
        plan = e.plan_ingest([wide])
        c.expect(plan.get("copied_first") == 1 and "not square" in (plan.get("copied_first_why") or ""),
                 f"before it is ingested, the plan says it is copied first and why ({plan.get('copied_first')}: {plan.get('copied_first_why')})")
        c.expect(e.plan_ingest([src]).get("copied_first") == 0, "and says nothing of a file that is cut at once")
        got = e.wait_ingest(e.ingest(library, [wide], transcribe=False, faces=False), timeout=120)[0]
        c.expect(got["state"] == "done" and "not cut at once, because its pixels are not square" in got["note"],
                 f"copied whole, its job's note says why it was not cut at once ({got['state']}: {got['note']})")

        print("== turned off")
        e.set_preference(ON, False)
        c.expect(e.plan_ingest([wide]).get("copied_first") == 0, "cut at once off: the plan says nothing of it")
        off = e.long_gop_helper()
        c.expect(off["running"] is False, "turned off: let go of")
    finally:
        if was is None:
            e.set_preference(ON, remove=True)
        else:
            e.set_preference(ON, was)
        shutil.rmtree(library, ignore_errors=True)
    for f in c.failures:
        print(f"FAIL: {f}")
    print(f"Long-GOP check: {'FAIL' if c.failures else 'PASS'}")
    sys.exit(1 if c.failures else 0)


if __name__ == "__main__":
    main()
