"""Titles: text the engine draws, cut in over a clip, shown and rendered exactly.

    .venv/bin/python python/m8_titles_check.py --dir /tmp/m8

A flat-color 23.976 clip, made here with FFmpeg and ingested into a fresh library, is
cut in on V1; a title clip (outline, shadow, box, turned and faded) is cut in over it
on V2. Every pixel of the monitor is the title as GetTitle draws it (8-bit R'G'B'A)
laid over the clip by its alpha; outside the title's frames the clip is untouched. The
item keeps its own copy of the title: changing it is one undo step, quick, and leaves
the clip's alone, and changing the clip leaves the item's alone. A bin sees the clip as
a title with a length and a thumbnail; the source monitor plays it. A render shows what
the monitor does. Changes while playing and values out of range are refused.

Guides and a title's handles, in a window of the check's own read back from X: the
2.39 frame's solid mask covers the picture outside it, and the handles show at the
title's corners while the picture is still and go while it plays; neither ever reaches
the canvas.

Generated pictures on the same model: a color clip is its color on every pixel; changed
to a linear gradient, it runs black to white across the frame, and a slow one is dithered,
not banded; a radial one with three stops, half see-through, is laid over the clip as
drawn; a gradient of one stop is refused.
"""

import argparse
import json
import os
import shutil
import struct
import subprocess
import sys
import time
import tkinter

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
from check_media import fresh_library  # noqa: E402
import check_media as CM  # noqa: E402
from editbrain.client import Engine, EngineError, test_media  # noqa: E402
from m7_shell_check import ours  # noqa: E402

LIBRARIES = test_media("m8ti")
FLICKS = 705_600_000
RATE = (24000, 1001)
F = FLICKS * 1001 // 24000  # flicks a frame
CANVAS = (640, 360)
AT, LEN = 24, 48  # the title's frames on V2
LOSSLESS = "m8 titles lossless"
TITLE = {"text": "Title check\nsecond line", "size": 150, "colour": "#f0a020", "align": "left",
         "transform": {"x": 0.45, "y": 0.5, "rotation": 7.0, "scale_x": 1.1},
         "outline": {"on": True, "colour": "#ffffff", "width": 4}, "shadow": {"on": True, "distance": 12, "softness": 8},
         "box": {"on": True, "colour": "#202040", "opacity": 0.5}, "opacity": 0.9}


class Check:
    def __init__(self):
        self.fails = []

    def expect(self, ok, what):
        print(f"  {'ok' if ok else 'FAIL'}: {what}")
        if not ok:
            self.fails.append(what)


def luma(rgb):
    """Rec. 709 luma of R'G'B' in 8-bit codes."""
    return 16 + 219 * (0.2126 * rgb[..., 0] + 0.7152 * rgb[..., 1] + 0.0722 * rgb[..., 2])


def over(picture, below):
    """A drawn title laid over `below` (canvas R'G'B' floats) as the compositor lays it."""
    x, y, w, h, rgba = picture
    out = below.copy()
    if not w:
        return out
    t = np.frombuffer(rgba, np.uint8).reshape(h, w, 4).astype(np.float32) / 255.0
    x0, y0, x1, y1 = max(x, 0), max(y, 0), min(x + w, CANVAS[0]), min(y + h, CANVAS[1])
    t = t[y0 - y:y1 - y, x0 - x:x1 - x]
    a = t[..., 3:4]
    out[y0:y1, x0:x1] = t[..., :3] * a + below[y0:y1, x0:x1] * (1 - a)
    return out


def capture(window):
    """What X shows of a window (on Windows, the screen; on macOS, what the window's viewer
    shows, check_media.MacWindows): R'G'B' 0 to 1, rows top down."""
    if sys.platform == "darwin":
        from check_media import mac_capture
        return mac_capture(window)
    if os.name == "nt":
        from check_media import screen_pixels
        width, height, stride, px = screen_pixels(window)
        data = np.frombuffer(px, np.uint8).reshape(height, stride)[:, :width * 4]
        return data.reshape(height, width, 4)[..., 2::-1].astype(np.float32) / 255.0
    got = subprocess.run(["xwd", "-silent", "-id", str(window)], capture_output=True)
    if got.returncode:
        # X refuses a window that is not wholly on a screen: say where it was.
        where = subprocess.run(["xwininfo", "-id", str(window)], capture_output=True, text=True).stdout
        place = " ".join(line.strip() for line in where.splitlines() if "Absolute" in line or "Width" in line or "Height" in line or "Map State" in line)
        raise RuntimeError(f"xwd could not read window {window}: {got.stderr.decode(errors='replace').strip()} ({place})")
    raw = got.stdout
    h = struct.unpack(">25I", raw[:100])
    header, width, height, bpp, stride, ncolors = h[0], h[4], h[5], h[11], h[12], h[19]
    assert bpp == 32, f"xwd gave {bpp} bits a pixel"
    data = np.frombuffer(raw[header + 12 * ncolors:][:stride * height], np.uint8).reshape(height, stride)[:, :width * 4]
    bgr = data.reshape(height, width, 4)[..., :3]
    return bgr[..., ::-1].astype(np.float32) / 255.0


def engine_log():
    """The file the engine's errors go to (its stderr), or None. On Windows, the check
    runner's engine's: engine.log in its settings folder."""
    if os.name == "nt":
        p = os.path.join(os.environ.get("EDITBRAIN_CONFIG", ""), "engine.log")
        return p if os.environ.get("EDITBRAIN_CONFIG") and os.path.isfile(p) else None
    out = subprocess.run(["pgrep", "-f", "^target/release/editbrain-engine|/editbrain-engine( |$)"], capture_output=True, text=True).stdout.split()
    for pid in out:
        if not ours(pid):
            continue
        if sys.platform == "darwin":
            # Its standard error's file, as lsof says it (macOS has no /proc).
            names = subprocess.run(["lsof", "-a", "-p", pid, "-d", "2", "-F", "n"], capture_output=True, text=True).stdout.splitlines()
            path = next((n[1:] for n in names if n.startswith("n/")), "")
        else:
            try:
                path = os.readlink(f"/proc/{pid}/fd/2")
            except OSError:
                continue
        if os.path.isfile(path):
            return path
    return None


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
    out = os.path.join(a.dir, "title_renders")
    shutil.rmtree(out, ignore_errors=True)
    os.makedirs(out)
    src = os.path.join(a.dir, "flat_blue.mp4")
    if not os.path.isfile(src):
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=0x3060a0:s=640x360:r=24000/1001", "-t", "10",
                        "-c:v", "libx264", "-g", "6", "-pix_fmt", "yuv420p", src], check=True)
    library = fresh_library(LIBRARIES)
    log = engine_log()
    log_from = os.path.getsize(log) if log else 0

    def show(n):
        """The canvas at frame n, R'G'B', from the originals."""
        e.seek_frame(n)
        t0 = time.time()
        while time.time() - t0 < 5 and e.status().pacer.shown_frame != n:
            time.sleep(0.01)
        px = np.frombuffer(e.read_pixels(0, 0, *CANVAS, originals=True), np.float32).reshape(CANVAS[1], CANVAS[0], 4)
        return px[..., :3].copy()

    def matches(n, target, what):
        """Frame n is the title of `target` over the clip, every pixel."""
        want = over(e.title(target, CANVAS, picture=True)["picture"], clip_only)
        got = show(n)
        diff = np.abs(got - want).max(axis=2)
        bad = int((diff > 2e-3).sum())
        c.expect(bad == 0, f"{what}: every pixel is the drawn title over the clip ({bad} of {diff.size} off, worst {diff.max():.5f})")
        return got

    try:
        e.set_output(folder=out, takeover=True)
        jobs = e.ingest(library, [src])
        t0 = time.time()
        while time.time() - t0 < 300:
            j = next((j for j in e.status().ingest if j.library == jobs[0]["library"] and j.job == jobs[0]["job"]), None)
            if j and j.state in ("done", "rejected", "failed"):
                break
            time.sleep(0.2)
        key = j.key
        e.close_project()
        path = os.path.join(a.dir, "titles.ebp")
        for ext in ("", "-wal", "-shm"):
            if os.path.exists(path + ext):
                os.remove(path + ext)
        shutil.rmtree(os.path.splitext(path)[0] + " Bins", ignore_errors=True)
        e.open_project(path)
        clip = e.add_clip("blue", key)
        families, default = e.fonts()
        c.expect(default in families and len(families) > 3, f"GetFonts lists this machine's families ({len(families)}), the default among them ({default})")
        title = e.add_title("Lower third", TITLE, rate=RATE)
        row = e.clips([title])[0]
        c.expect(row.get("title") is True and row["length"] == (5 * FLICKS) // F * F and row["tracks"] == ["V1"],
                 f"a bin sees a title clip, 5 seconds long, one picture track ({row})")
        th = e.thumbnails([title], width=160)[0]
        thumb = np.frombuffer(th["rgb"], np.uint8).reshape(th["height"], th["width"], 3) if th["rgb"] else np.zeros((1, 1, 3))
        c.expect(not th["error"] and th["width"] == 160 and th["height"] == 90 and (thumb > 100).any(),
                 f"its thumbnail is the title on black ({th['width']}x{th['height']} {th['error']!r})")
        seq = e.add_sequence("titles", RATE, size=CANVAS)
        e.add_track(seq, "video", "V1")
        v2 = e.add_track(seq, "video", "V2")
        e.edit_source("overwrite", seq, clip, ["V1"], 0, 120 * F, 0)
        placed = e.edit_source("overwrite", seq, title, ["V1"], 0, LEN * F, AT * F, patch={"V1": v2})["placed"]
        item = placed[0]["item"] if placed else 0
        own = next((i for t in e.timeline(seq)["tracks"] for i in t["items"] if i["id"] == item), {})
        c.expect(own.get("props", {}).get("editbrain.title", {}).get("text") == TITLE["text"], "the item cut in keeps its own copy of the title")
        e.play_sequence(seq, size=CANVAS)
        clip_only = show(AT - 1)

        print("== on the monitor")
        info = e.title(item)
        c.expect(info["canvas"] == list(CANVAS) and info["clip"] == title and info["item"] == item and len(info["layout"]["carets"]) == len(TITLE["text"]) + 1,
                 f"GetTitle lays the item's out on its sequence's frame, a cursor place a character and one more ({info['canvas']}, {len(info['layout']['carets'])})")
        first = matches(AT, item, "its first frame")
        matches(AT + LEN - 1, item, "its last frame")
        c.expect(np.abs(show(AT + LEN) - clip_only).max() < 1e-6, "after it, the clip is untouched")
        covered = np.abs(first - clip_only).max(axis=2) > 0.01
        c.expect(covered.sum() > 5000, f"the title covers part of the frame ({int(covered.sum())} pixels)")

        print("== changed")
        undo_before = e.project()["undo"]
        t = time.perf_counter()
        e.set_title(item, {"text": "Changed", "transform": {"rotation": -12.0}, "shadow": {"on": False}})
        ms = (time.perf_counter() - t) * 1e3
        c.expect(ms < 30, f"a change is in at once ({ms:.1f} ms, under 30)")
        matches(AT + 5, item, "changed")
        c.expect(e.title(title)["title"]["text"] == TITLE["text"], "the clip's own title is left as it was")
        e.undo()
        c.expect(e.title(item)["title"]["text"] == TITLE["text"] and e.project()["undo"] == undo_before, "one undo step puts it back")
        matches(AT + 5, item, "undone")
        e.set_title(title, {"text": "Clip only"})
        c.expect(e.title(item)["title"]["text"] == TITLE["text"], "changing the clip leaves what is cut in alone")
        e.set_title(item, {"text": ""})
        c.expect(np.abs(show(AT + 5) - clip_only).max() < 1e-6, "a title with no text shows nothing")
        e.set_title(item, {"text": "Lost font", "font": "No Such Font 123"})
        c.expect(e.title(item)["layout"]["family"] == default, f"a font not on this machine is drawn in {default}")
        e.undo()
        e.undo()

        print("== rendered")
        # Lossless, so the render's luma is the monitor's to its 10-bit step.
        e.set_render_preset(LOSSLESS, {"name": LOSSLESS, "ext": "mkv", "format": "matroska",
                                       "video": {"codec": "ffv1", "pix_fmt": "yuv422p10le", "args": ["-level", "3"]},
                                       "audio": {"codec": "pcm_s24le"}, "note": "m8 titles check"})
        ref = {n: luma(show(n)) for n in (AT - 1, AT, AT + 20, AT + LEN - 1)}
        job = e.render(seq, LOSSLESS, frm=AT - 1, to=AT + LEN, path=os.path.join(out, "title.mkv"))
        t0 = time.time()
        while time.time() - t0 < 120:
            j = next((r for r in e.status().renders if r.id == job), None)
            if j and j.state in ("done", "failed", "cancelled"):
                break
            time.sleep(0.05)
        c.expect(j.state == "done", f"the render finishes ({j.state} {j.note})")
        if j.state == "done":
            w, h = CANVAS
            raw = subprocess.run(["ffmpeg", "-v", "error", "-i", os.path.join(out, "title.mkv"), "-f", "rawvideo", "-pix_fmt", "yuv422p10le", "-"],
                                 capture_output=True, check=True).stdout
            per = w * h * 4
            wrong = []
            for n, want in ref.items():
                i = n - (AT - 1)
                got = np.frombuffer(raw[i * per:i * per + w * h * 2], np.uint16).reshape(h, w) / 4.0
                off = np.abs(got - want).max()
                if off > 0.25:
                    wrong.append((n, round(float(off), 3)))
            c.expect(not wrong, f"its frames' luma is the monitor's, every pixel to the 10-bit step ({wrong or 'all 4 right'})")

        print("== the source monitor")
        e.play_clip(title, size=CANVAS)
        px = show(10)
        want = over(e.title(title, CANVAS, picture=True)["picture"], np.zeros_like(px))
        c.expect(np.abs(px - want).max() < 2e-3, f"the title clip plays its title over black (off by {np.abs(px - want).max():.5f})")
        e.play_sequence(seq, size=CANVAS)

        print("== guides and handles, in the window only")
        if sys.platform == "darwin":
            # A view showing through a viewer, its picture read back from its surface.
            from check_media import MacWindows
            root = MacWindows(e, "m8 titles check")
            window = root.monitor(root.add(*CANVAS), "record")
        else:
            root = tkinter.Tk()
            root.title("m8 titles check")
            frame = tkinter.Frame(root, width=CANVAS[0], height=CANVAS[1], background="")
            frame.pack()
            root.update()
            window = frame.winfo_id()
            e.show_in(window, monitor="record")
        t0 = time.time()
        while time.time() - t0 < 5 and e.status().viewer.window != window:
            root.update()
            time.sleep(0.02)

        def grab():
            for _ in range(10):
                root.update()
                time.sleep(0.02)
            return capture(window)

        try:
            canvas = show(AT + 5)
            plain = grab()
            off = np.abs(plain - canvas).max()
            c.expect(plain.shape == (CANVAS[1], CANVAS[0], 3) and off < 0.02, f"the window shows the canvas ({plain.shape}, off by {off:.4f})")
            e.set_monitor_guides("record", aspect="2.39", mask="solid")
            masked = grab()
            bar = round((CANVAS[1] - CANVAS[0] / 2.39) / 2)
            outside = masked[:bar - 2].max(), masked[CANVAS[1] - bar + 2:].max()
            c.expect(max(outside) < 0.02 and plain[:bar - 2].max() > 0.2, f"the 2.39 mask is black above and below its frame (brightest {max(outside):.3f})")
            e.set_monitor_guides("record", safe="93/90", centre=True, aspect="2.39", mask="solid")
            lined = grab()
            # Action safe's top edge, 3.5% down, is drawn over the mask.
            y = int(CANVAS[1] * 0.035)
            c.expect(lined[y, CANVAS[0] // 4].min() > 0.3 and masked[y, CANVAS[0] // 4].max() < 0.02, f"action safe's line shows over it ({lined[y, CANVAS[0] // 4].round(3).tolist()})")
            kept = [json.loads(m.guides_json) for m in e.status().monitors if m.guides_json]
            c.expect({"safe": "93/90", "centre": True, "aspect": "2.39", "mask": "solid"} in kept, f"status gives the monitor's guides ({kept})")
            same = np.abs(show(AT + 5) - canvas).max()
            c.expect(same == 0, f"the canvas has none of it (off by {same})")
            e.set_monitor_guides("record")
            info = e.title(item, CANVAS)
            corner = [int(round(v)) for v in info["layout"]["block"][1]]
            e.set_title_editing(item, cursor=3, selection_from=0)
            editing = grab()
            at = lambda img: img[min(max(corner[1], 0), CANVAS[1] - 1), min(max(corner[0], 0), CANVAS[0] - 1)]
            c.expect(at(editing).min() > 0.9 and at(plain).min() < 0.9, f"a handle is at the title's top right corner {corner} ({at(editing).round(3).tolist()}, was {at(plain).round(3).tolist()})")
            st_ = e.status()
            rec = [m for m in st_.monitors if m.title_editing]
            c.expect(len(rec) == 1 and rec[0].title_editing == item, f"status says which title is being edited ({[m.title_editing for m in st_.monitors]})")
            c.expect(np.abs(show(AT + 5) - canvas).max() == 0, "the canvas has none of the handles")
            e.seek_frame(AT + 2)
            e.play()
            time.sleep(0.3)
            moving = grab()
            e.pause()
            c.expect(at(moving).min() < 0.9, f"playing, the handles go ({at(moving).round(3).tolist()})")
            e.set_title_editing(0)
            show(AT + 5)
            done = grab()
            c.expect(at(done).min() < 0.9 and not any(m.title_editing for m in e.status().monitors), "editing ended, they are gone")
        finally:
            e.set_title_editing(0)
            e.set_monitor_guides("record")
            if sys.platform != "darwin":  # (there, destroy() lets go)
                e.show_in(0, monitor="record")
            root.destroy()

        print("== generated pictures")
        gat = 80  # frames on V2 past the title
        red = e.add_title("Red", {"fill": {"stops": [{"colour": "#c02010"}]}}, rate=RATE)
        row = e.clips([red])[0]
        c.expect(row.get("generated") == "colour", f"a bin sees a color clip ({row.get('generated')})")
        gitem = e.edit_source("overwrite", seq, red, ["V1"], 0, 10 * F, gat * F, patch={"V1": v2})["placed"][0]["item"]
        px = show(gat + 2)
        c.expect(np.abs(px - np.array([0xc0, 0x20, 0x10]) / 255).max() < 1.5 / 255, f"a color clip: every pixel its color ({px.min(axis=(0, 1)) * 255})")
        matches(gat + 2, gitem, "the color clip")
        e.set_title(gitem, {"fill": {"kind": "linear", "stops": [{"colour": "#000000", "at": 0.0}, {"colour": "#ffffff", "at": 1.0}]}})
        px = show(gat + 2)
        matches(gat + 2, gitem, "changed to a linear gradient")
        cols = px[..., 0].mean(axis=0) * 255
        c.expect(cols[0] < 2 and cols[-1] > 253 and abs(cols[CANVAS[0] // 2] - 127.5) < 2.5, f"black at the left, white at the right, half way in the middle ({cols[0]:.1f}, {cols[CANVAS[0] // 2]:.1f}, {cols[-1]:.1f})")
        e.set_title(gitem, {"fill": {"kind": "linear", "angle": 90, "stops": [{"colour": "#404040", "at": 0.0}, {"colour": "#444444", "at": 1.0}]}})
        px = show(gat + 2)
        runs = max(len(r) for r in np.split(px[:, 100, 0], np.flatnonzero(np.diff(px[:, 100, 0])) + 1))
        c.expect(runs < 30, f"a slow gradient (4 codes down the frame) is dithered, not banded: longest flat run {runs} px")
        e.set_title(gitem, {"opacity": 0.5, "fill": {"kind": "radial", "radius": 0.6, "stops": [{"colour": "#ffffff", "at": 0.0}, {"colour": "#ff0000", "at": 0.5}, {"colour": "#000000", "at": 1.0}]}})
        matches(gat + 2, gitem, "a radial gradient, three stops, half see-through over the clip")
        c.expect(e.clips([red])[0].get("generated") == "colour", "the clip's own color is left as it was")
        try:
            e.set_title(gitem, {"fill": {"kind": "linear", "stops": [{"colour": "#000000"}]}})
            c.expect(False, "a gradient of one stop: refused")
        except EngineError as ex:
            c.expect("two or more" in str(ex), f"a gradient of one stop: refused ({ex})")

        print("== refused")
        e.seek_frame(AT)
        e.play()
        time.sleep(0.2)
        try:
            e.set_title(item, {"text": "while playing"})
            err = None
        except EngineError as ex:
            err = str(ex)
        e.pause()
        c.expect(err and "Stop to edit" in err, f"a change while playing is refused ({err})")
        for changes, what in (({"opacity": 2}, "opacity 2"), ({"colour": "orange"}, "a color not #rrggbb"), ({"size": 0}, "size 0")):
            try:
                e.set_title(item, changes)
                c.expect(False, f"{what} is refused")
            except EngineError as ex:
                c.expect(True, f"{what} is refused ({ex})")
        try:
            e.title(clip)
            c.expect(False, "a clip that is not a title has none")
        except EngineError as ex:
            c.expect("not a title" in str(ex), f"a clip that is not a title has none ({ex})")
        if log:
            with open(log, errors="replace", encoding="utf-8") as f:
                f.seek(log_from)
                spun = sum("has no frame" in line for line in f)
            c.expect(spun == 0, f"a title is drawn, never measured as if decoded: the engine's log has no 'has no frame' ({spun})")
    finally:
        try:
            e.pause()
        except EngineError:
            pass
        e.set_output(folder=was[0], takeover=was[1])
        if any(p["name"] == LOSSLESS for p in e.render_presets()):
            e.set_render_preset(LOSSLESS, remove=True)
        e.close_project()
        shutil.rmtree(library, ignore_errors=True)
    print(f"M8 titles check: {'PASS' if not c.fails else 'FAIL'}")
    sys.exit(1 if c.fails else 0)


if __name__ == "__main__":
    main()
