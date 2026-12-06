"""Export frames: frames of a sequence or a clip saved as pictures, without a render.

    .venv/bin/python python/frame_export_check.py --dir /tmp/frames

A 4-second 25 fps sequence of a moving test pattern, with a still logo (PNG with alpha)
over it on V2:
- ExportFrames of frames 0 and 50 as PNG: two files named by timecode, the sequence's
  size, 8-bit RGB; frame 50's picture is the record monitor's at frame 50 (the logo over
  the pattern), and frame 0's differs from it.
- TIFF is 16-bit RGB; JPEG is a JPEG; a size given fits the picture in it.
- markers=True and marks=True add every marker's frame and the marked in and out.
- A clip: the still clip's frame 0 is its picture.
- Exporting the same frame again numbers the file on; the job shows in the render
  queue and finishes there.
- Refused: a frame past the end, a sequence and a clip at once, a format it doesn't
  make, a folder that isn't there.
- The shell (offscreen): Export frame (Ctrl+E) saves the record monitor's frame with the
  box's settings, kept as last used and offered again; Export marked frames (Ctrl+Shift+E)
  saves the markers' and marks' frames; both are in the File menu and the monitor's
  right-click menu with their keys. The box: an odd size or a folder not there turns
  Export off.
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
from check_media import fresh_library, probe_streams, key_label  # noqa: E402
import check_media as CM  # noqa: E402
from editbrain.client import Engine, EngineError, test_media  # noqa: E402
from m8_colour_check import Check  # noqa: E402

LIBRARIES = test_media("frames")
FLICKS = 705_600_000
F = FLICKS // 25
W, H = 640, 360


def ffmpeg(*args):
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", *args], check=True)


def probe(path):
    codec, w, h, pix = probe_streams(path, ["codec_name", "width", "height", "pix_fmt"])[0].split(",")
    return codec, int(w), int(h), pix


def rgb(path):
    raw = subprocess.run(["ffmpeg", "-loglevel", "error", "-i", path, "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], capture_output=True, check=True).stdout
    _, w, h, _ = probe(path)
    return np.frombuffer(raw, np.uint8).reshape(h, w, 3).astype(np.float64) / 255.0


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
    out = os.path.join(d, "frames")
    os.makedirs(out)
    pattern, logo = os.path.join(d, "pattern.mov"), os.path.join(d, "logo.png")
    ffmpeg("-f", "lavfi", "-i", f"testsrc2=s={W}x{H}:r=25:d=4", "-c:v", "dnxhd", "-profile:v", "dnxhr_hq", "-pix_fmt", "yuv422p", pattern)
    disc = "clip(255*(1-(hypot(X-160,Y-90)-60)/4),0,255)"
    ffmpeg("-f", "lavfi", "-i", f"color=c=red:s=320x180:d=1,format=rgba,geq=r='r(X,Y)':g='g(X,Y)':b='b(X,Y)':a='{disc}'", "-frames:v", "1", logo)
    library = fresh_library(LIBRARIES)
    jobs = e.ingest(library, [pattern, logo])
    done = {}
    t0 = time.time()
    while time.time() - t0 < 120 and len(done) < 2:
        for name, jb in zip(("pattern", "logo"), jobs):
            j = next((j for j in e.status().ingest if j.library == jb["library"] and j.job == jb["job"]), None)
            if j and j.state in ("done", "rejected", "failed"):
                done[name] = j
        time.sleep(0.2)
    c.expect(all(done.get(k) and done[k].state == "done" for k in ("pattern", "logo")), f"the pattern and the logo came in ({[(k, j.state, j.note) for k, j in done.items()]})")
    e.open_project(os.path.join(d, "frames.ebp"))
    clip, still = e.add_clip("pattern", done["pattern"].key), e.add_clip("logo", done["logo"].key)
    seq = e.add_sequence("Frames", (25, 1), size=(W, H))
    v1, v2 = e.add_track(seq, "video", "V1"), e.add_track(seq, "video", "V2")
    e.edit_source("overwrite", seq, clip, ["V1"], 0, 100 * F, 0, patch={"V1": v1})
    e.edit_source("overwrite", seq, still, ["V1"], 0, 100 * F, 0, patch={"V1": v2})

    def finish(job, wait=60):
        t0 = time.time()
        while time.time() - t0 < wait:
            r = next((r for r in e.status().renders if r.id == job), None)
            if r and r.state in ("done", "failed", "cancelled"):
                return r
            time.sleep(0.05)
        return r

    print("== PNG")
    t0 = time.time()
    r = finish(e.export_frames(sequence=seq, frames=[0, 50], folder=out))
    took = time.time() - t0
    files = sorted(os.listdir(out))
    c.expect(r and r.state == "done" and files == ["Frames 00-00-00-00.png", "Frames 00-00-02-00.png"], f"two files named by timecode, in the render queue as {r and r.preset!r} ({files}, {took:.1f} s)")
    p0, p50 = (os.path.join(out, f) for f in files)
    c.expect(probe(p50) == ("png", W, H, "rgb24"), f"the sequence's size, 8-bit RGB ({probe(p50)})")
    e.play_sequence(seq, size=(W, H))
    for f in (51, 50):
        e.seek_frame(f)
        t0 = time.time()
        while time.time() - t0 < 5 and e.status().pacer.shown_frame != f:
            time.sleep(0.005)
    time.sleep(0.05)
    mon = np.frombuffer(e.read_pixels(0, 0, W, H, originals=True), np.float32).reshape(H, W, 4)[..., :3].astype(np.float64)
    got = rgb(p50)
    # A picture file holds 0 to 1: the monitor's working values past them are clipped.
    err = float(np.abs(got - np.clip(mon, 0, 1)).mean())
    c.expect(err < 0.005, f"frame 50 is the record monitor's at frame 50, clipped to 0 to 1 (mean difference {err:.4f})")
    c.expect(float(np.abs(rgb(p0) - got).mean()) > 0.01, "and frame 0 is another picture")
    red = got[180 - 10:180 + 10, 320 - 10:320 + 10]  # its disc, the logo fitted to the frame
    c.expect(red[..., 0].mean() > 0.9 and red[..., 1].mean() < 0.1, f"the logo is over it, red in its disc ({red.mean(axis=(0, 1)).round(2).tolist()})")

    print("== other formats and sizes")
    finish(e.export_frames(sequence=seq, frames=[10], folder=out, format="tiff", name="deep"))
    finish(e.export_frames(sequence=seq, frames=[10], folder=out, format="jpeg", name="small", size=(320, 180)))
    c.expect(probe(os.path.join(out, "deep 00-00-00-10.tif"))[0::3] == ("tiff", "rgb48le"), f"TIFF: 16-bit RGB ({probe(os.path.join(out, 'deep 00-00-00-10.tif'))})")
    c.expect(probe(os.path.join(out, "small 00-00-00-10.jpg"))[:3] == ("mjpeg", 320, 180), f"JPEG at the size asked ({probe(os.path.join(out, 'small 00-00-00-10.jpg'))})")

    print("== markers and marks")
    e.add_marker(seq, 30 * F, name="one")
    e.add_marker(seq, 75 * F, name="two")
    e.set_marks(seq, mark_in=20 * F, mark_out=60 * F)
    sub = os.path.join(out, "marked")
    os.makedirs(sub)
    finish(e.export_frames(sequence=seq, markers=True, marks=True, folder=sub))
    got = sorted(os.listdir(sub))
    want = sorted(f"Frames 00-00-{s:02d}-{f:02d}.png" for s, f in ((0, 20), (1, 5), (2, 9), (3, 0)))
    c.expect(got == want, f"every marker's frame and the marked in and out (the last marked frame) ({got})")

    print("== a clip")
    finish(e.export_frames(clip=still, frames=[0], folder=out))
    path = os.path.join(out, "logo 00-00-00-00.png")
    ok = os.path.exists(path)
    c.expect(ok and probe(path)[1:3] == (320, 180), f"the still clip's frame at its own size ({ok and probe(path)})")

    print("== again, and refusals")
    finish(e.export_frames(sequence=seq, frames=[50], folder=out))
    c.expect(os.path.exists(os.path.join(out, "Frames 00-00-02-00 2.png")), "the same frame again is numbered on")
    for why, kw in (("past the end", dict(sequence=seq, frames=[100])), ("both", dict(sequence=seq, clip=still, frames=[0])), ("gif", dict(sequence=seq, frames=[0], format="gif")),
                    ("no folder", dict(sequence=seq, frames=[0], folder=os.path.join(d, "nowhere"))), ("nothing", dict(sequence=seq))):
        try:
            e.export_frames(**kw, **({} if "folder" in kw else {"folder": out}))
            c.expect(False, f"refused: {why}")
        except EngineError as err:
            c.expect(True, f"refused: {why} ({err})")
    shell_part(c, e, seq, out, finish)
    e.close_project()
    print("Frame export check:", "PASS" if not c.fails else f"FAIL ({len(c.fails)})")
    sys.exit(1 if c.fails else 0)


def shell_part(c, e, seq, out, finish):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6 import QtWidgets

    from editbrain_shell import actions as A
    from editbrain_shell import frames as FR
    from editbrain_shell import layout as L
    from editbrain_shell.__main__ import dark
    from editbrain_shell.shell import Shell

    print("== the shell")
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    dark(app)

    def settle(secs=0.3):
        t0 = time.perf_counter()
        while time.perf_counter() - t0 < secs:
            app.processEvents()
            time.sleep(0.005)

    prefs_back = CM.preferences_kept(e, FR.LAST)
    e.set_preference("shell.layout", L.default())
    e.set_preference(FR.LAST, {})
    sh = Shell(e)
    try:
        for w in sh.windows:
            w.show()
        settle(1.0)
        e.play_sequence(seq, size=(W, H))
        e.seek_frame(25)
        settle(0.5)
        ctx = A.Context(sh, None)
        mine = os.path.join(out, "shell")
        os.makedirs(mine)
        sh.answers = [{"format": "jpeg", "folder": mine, "size": [320, 180]}]
        r = finish(A.ACTIONS["frames.export_frame"].fn(ctx, monitor="record"))
        got = sorted(os.listdir(mine))
        c.expect(r and r.state == "done" and got == ["Frames 00-00-01-00.jpg"] and probe(os.path.join(mine, got[0]))[:3] == ("mjpeg", 320, 180),
                 f"Export frame: the record monitor's frame 25 with the box's settings ({got})")
        kept = e.preferences(FR.LAST).get(FR.LAST)
        c.expect(kept == {"format": "jpeg", "folder": mine, "size": [320, 180]}, f"its settings kept for next time ({kept})")
        r = finish(A.ACTIONS["frames.export_marked"].fn(ctx, monitor="record", ask=False))
        got = sorted(os.listdir(mine))
        c.expect(len(got) == 5 and all(f.endswith(".jpg") for f in got), f"Export marked frames, asking nothing: the 4 markers' and marks' frames as last time ({got})")
        sh.answers = [None]
        jobs = len(e.status().renders)
        c.expect(A.ACTIONS["frames.export_frame"].fn(ctx, monitor="record") is None and len(e.status().renders) == jobs, "the box canceled: nothing saved")
        keys = {n: sh.key_text(n) for n in ("frames.export_frame", "frames.export_marked")}
        c.expect(keys == {"frames.export_frame": key_label("Ctrl+E"), "frames.export_marked": key_label("Ctrl+Shift+E")}, f"the keys ({keys})")
        win = sh.windows[0]
        file_menu = next(m for m in win.menuBar().findChildren(QtWidgets.QMenu) if m.title() == "&File")
        in_file = {n for q, n in sh.menu_items if q.parent() is file_menu or q.parent().parent() is file_menu}
        c.expect({"frames.export_frame", "frames.export_marked"} <= in_file, "both in the File menu (Export)")
        mon = next(h.instance for h in sh.widgets.values() if h.panel["kind"] == "monitor" and h.instance.role == "record")
        menu = mon.picture_menu(None)
        names = {getattr(q, "name", None) for q in menu.q.actions()} if menu is not None else set()
        texts = [q.text() for q in menu.q.actions()] if menu is not None else []
        c.expect(any(t.startswith("Export frame") for t in texts) and any(t.startswith("Export marked frames") for t in texts),
                 f"both on the monitor's right-click menu ({[t for t in texts if 'xport' in t] or names})")
        box = FR.ExportBox(ctx, "Export frame", "The frame at 00:00:01:00.", {**FR.DEFAULTS, "size": [641, 360]}, (W, H))
        c.expect(not box.ok.isEnabled(), f"the box: an odd size turns Export off ({box.problem.text()})")
        box.own.setChecked(True)
        box.folder.setText(os.path.join(out, "nowhere"))
        c.expect(not box.ok.isEnabled(), f"and a folder not there ({box.problem.text()})")
        box.folder.setText("")
        c.expect(box.ok.isEnabled() and box.values() == {"format": "png", "folder": "", "size": "own"}, f"its own size, the output folder: Export on ({box.values()})")
        box.deleteLater()
    finally:
        prefs_back.put_back()
        sh.quit()


if __name__ == "__main__":
    main()
