"""Alpha from files (Alpha 2 step 3d): a shot with its own transparency gets a lossless
alpha element beside its DNxHR picture at ingest, and lands by it.

    .venv/bin/python python/alpha_check.py --dir /tmp/alpha

Sources made here with FFmpeg, each with a soft-edged disc of alpha that moves:
- ProRes 4444 with 16-bit alpha (which FFmpeg decodes as 12-bit): ingested, its picture
  taken to 10-bit, the note says so; its alpha element is FFV1 16-bit gray beside it and
  decodes to the source's alpha to the bit, every frame.
- 8-bit 4:2:0 with alpha (FFV1 in Matroska): an 8-bit gray alpha element, to the bit.
- QuickTime Animation whose alpha is opaque throughout: no alpha element, the note says.
- ProRes 4444 with no alpha (12-bit): used where it is, nothing made.
GetClips says which have alpha. Cut in on V2 over a black title on V1, then a white one,
in the full-float working space: the alpha read back from the two canvases is the
source's, exactly, for each shot (at two frames). SetClipAlpha: "ignore" is solid;
inverted, one minus it; premultiplied, the same alpha; refused on a clip with none and
a title. Half-size proxies are made with their own alpha elements; played from them, the
alpha is the source's area-averaged (near it at the rim, exact inside and out).
Trashing the media takes its alpha element too.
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
import check_media as CM  # noqa: E402
from editbrain.client import Engine, EngineError, test_media  # noqa: E402
from m7c_output_picture_check import frames_y, luma, probe  # noqa: E402
from m8_colour_check import Check  # noqa: E402

LIBRARIES = test_media("alpha")
FLICKS = 705_600_000
RATE = (24, 1)
F = FLICKS // 24
W, H = 640, 360
FRAMES = (10, 70)


def ffmpeg(*args):
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", *args], check=True)


def make_sources(d):
    disc = "clip({max}*(1-(hypot(X-320-120*sin(N/9),Y-180)-90)/7),0,{max})"
    out = {
        "prores": os.path.join(d, "prores4444.mov"),
        "eight": os.path.join(d, "eight.mkv"),
        "opaque": os.path.join(d, "opaque.mov"),
        "twelve": os.path.join(d, "twelve.mov"),
        "spare": os.path.join(d, "spare.mkv"),
    }
    if not os.path.isfile(out["prores"]):
        ffmpeg("-f", "lavfi", "-i", f"testsrc2=s={W}x{H}:r=24:d=5,format=yuva444p10le,geq=lum='lum(X,Y)':cb='cb(X,Y)':cr='cr(X,Y)':a='{disc.format(max=1023)}'",
               "-c:v", "prores_ks", "-profile:v", "4444", "-alpha_bits", "16", "-pix_fmt", "yuva444p10le", out["prores"])
    if not os.path.isfile(out["eight"]):
        ffmpeg("-f", "lavfi", "-i", f"testsrc2=s={W}x{H}:r=24:d=4,format=yuva420p,geq=lum='lum(X,Y)':cb='cb(X,Y)':cr='cr(X,Y)':a='{disc.format(max=255)}'",
               "-c:v", "ffv1", "-pix_fmt", "yuva420p", out["eight"])
    if not os.path.isfile(out["opaque"]):
        ffmpeg("-f", "lavfi", "-i", f"testsrc2=s={W}x{H}:r=24:d=1,format=argb", "-c:v", "qtrle", "-pix_fmt", "argb", out["opaque"])
    if not os.path.isfile(out["twelve"]):
        ffmpeg("-f", "lavfi", "-i", f"testsrc2=s={W}x{H}:r=24:d=1", "-c:v", "prores_ks", "-profile:v", "4444", "-pix_fmt", "yuv444p10le", out["twelve"])
    if not os.path.isfile(out["spare"]):
        ffmpeg("-f", "lavfi", "-i", f"testsrc2=s={W}x{H}:r=24:d=1,format=yuva420p,geq=lum='lum(X,Y)':cb='cb(X,Y)':cr='cr(X,Y)':a='{disc.format(max=255)}'",
               "-c:v", "ffv1", "-pix_fmt", "yuva420p", out["spare"])
    return out


def source_alpha(path, n):
    """Frame n's alpha as FFmpeg decodes it, 0 to 1."""
    raw = subprocess.run(["ffmpeg", "-loglevel", "error", "-i", path, "-vf", f"select=eq(n\\,{n}),alphaextract,format=gray16le", "-frames:v", "1", "-f", "rawvideo", "-"],
                         check=True, capture_output=True).stdout
    return np.frombuffer(raw, "<u2").reshape(H, W).astype(np.float64) / 65535.0


def framemd5(path, vf):
    r = subprocess.run(["ffmpeg", "-loglevel", "error", "-i", path, *(["-vf", vf] if vf else []), "-pix_fmt", "gray16le", "-f", "framemd5", "-"],
                       check=True, capture_output=True, text=True).stdout
    return [line.split(",")[-1].strip() for line in r.splitlines() if not line.startswith("#")]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--socket")
    a = ap.parse_args()
    c = Check()
    e = Engine(a.socket)
    os.makedirs(a.dir, exist_ok=True)
    src = make_sources(a.dir)
    library = fresh_library(LIBRARIES)
    space = "full" if e.status().working_space == 2 else "half"
    try:
        e.set_working_space("full")
        jobs = e.ingest(library, [src[k] for k in ("prores", "eight", "opaque", "twelve", "spare")])
        done = {}
        t0 = time.time()
        while time.time() - t0 < 300 and len(done) < len(jobs):
            for name, jb in zip(("prores", "eight", "opaque", "twelve", "spare"), jobs):
                j = next((j for j in e.status().ingest if j.library == jb["library"] and j.job == jb["job"]), None)
                if j and j.state in ("done", "rejected", "failed"):
                    done[name] = j
            time.sleep(0.2)
        print("== ingest")
        for name, j in done.items():
            print(f"  {name}: {j.state} ({j.note})")
        p, eight, opaque, twelve = (done.get(k) for k in ("prores", "eight", "opaque", "twelve"))
        c.expect(p and p.state == "done" and "alpha element kept (lossless, 16-bit)" in p.note and "12-bit picture taken to 10-bit" in p.note,
                 "ProRes 4444 with alpha: ingested, a 16-bit alpha element, its picture taken to 10-bit")
        c.expect(eight and eight.state == "done" and "alpha element kept (lossless, 8-bit)" in eight.note, "8-bit 4:2:0 with alpha: an 8-bit alpha element")
        c.expect(opaque and opaque.state == "done" and "opaque throughout" in opaque.note, "alpha opaque throughout: none kept")
        c.expect(twelve and twelve.state == "done" and "indexed in place" in twelve.note, f"ProRes 4444 with no alpha: used where it is, at its 12 bits ({twelve and twelve.note})")

        media = os.path.join(library, "media")
        made = sorted(os.listdir(media))
        alphas = [m for m in made if m.endswith(".alpha.mov")]
        c.expect(len(alphas) == 3 and not any(m.endswith(".part") for m in made), f"three alpha elements beside their pictures ({made})")
        for name, path in (("prores", src["prores"]), ("eight", src["eight"])):
            element = os.path.join(media, next(m for m in alphas if ("prores4444" if name == "prores" else "eight") in m))
            same = framemd5(element, None) == framemd5(path, "alphaextract,format=gray16le")
            c.expect(same, f"{name}: its alpha element is the source's alpha to the bit, every frame")

        e.close_project()
        path = os.path.join(a.dir, "alpha.ebp")
        for ext in ("", "-wal", "-shm"):
            if os.path.exists(path + ext):
                os.remove(path + ext)
        shutil.rmtree(os.path.splitext(path)[0] + " Bins", ignore_errors=True)
        e.open_project(path)
        clips = {name: e.add_clip(name, done[name].key) for name in ("prores", "eight", "opaque")}
        info = {r["id"]: r for r in e.clips(list(clips.values()))}
        c.expect(info[clips["prores"]]["alpha"] and info[clips["eight"]]["alpha"] and not info[clips["opaque"]]["alpha"],
                 "GetClips: the two with alpha elements say so, the opaque one not")
        c.expect(info[clips["prores"]]["alpha_read"] == "straight" and info[clips["prores"]]["alpha_invert"] is False, "straight and not inverted by default")
        black = e.add_title("Black", {"fill": {"stops": [{"colour": "#000000"}]}}, rate=RATE)
        white = e.add_title("White", {"fill": {"stops": [{"colour": "#ffffff"}]}}, rate=RATE)
        seq = e.add_sequence("alpha", RATE, size=(W, H))
        v1 = e.add_track(seq, "video", "V1")
        v2 = e.add_track(seq, "video", "V2")
        e.play_sequence(seq, size=(W, H))

        waits = []  # how long each frame took to show, seconds

        def shown(frame):
            t0 = time.time()
            while time.time() - t0 < 5 and e.status().pacer.shown_frame != frame:
                time.sleep(0.005)
            return time.time() - t0

        def canvas(frame, originals=True):
            # Away and back, each shown before the next: the frame shown before is often
            # this one, so its number alone says nothing of the edit just made.
            e.seek_frame(frame + 1)
            shown(frame + 1)
            e.seek_frame(frame)
            waits.append(shown(frame))
            time.sleep(0.05)
            px = np.frombuffer(e.read_pixels(0, 0, W, H, originals=originals), np.float32).reshape(H, W, 4)
            return px[..., :3].astype(np.float64)

        def under(title):
            e.edit_source("overwrite", seq, title, ["V1"], 0, 96 * F, 0, patch={"V1": v1})

        def alpha_at(frame):
            """The alpha that landed: from the shot over black, then over white."""
            under(black)
            b = canvas(frame)
            under(white)
            w = canvas(frame)
            return 1.0 - (w - b).mean(axis=2)

        for name in ("prores", "eight"):
            print(f"== {name} over black and white")
            e.edit_source("overwrite", seq, clips[name], ["V1"], 0, 96 * F, 0, patch={"V1": v2})
            for n in FRAMES:
                got = alpha_at(n)
                want = source_alpha(src[name], n)
                worst = float(np.abs(got - want).max())
                c.expect(worst < 1e-5, f"frame {n}: the alpha is the source's (worst {worst:.7f}, {int(((want > 0) & (want < 1)).sum())} rim pixels)")

        print("== SetClipAlpha")
        k = clips["prores"]
        want = source_alpha(src["prores"], FRAMES[0])
        r = e.set_clip_alpha(k, read="ignore")
        c.expect(r["alpha_read"] == "ignore", "ignore set")
        e.edit_source("overwrite", seq, k, ["V1"], 0, 96 * F, 0, patch={"V1": v2})
        c.expect(float(np.abs(alpha_at(FRAMES[0]) - 1).max()) < 1e-5, "ignored: solid")
        e.set_clip_alpha(k, read="straight", invert=True)
        got = alpha_at(FRAMES[0])
        c.expect(float(np.abs(got - (1 - want)).max()) < 1e-5, "inverted: one minus the source's")
        e.set_clip_alpha(k, read="premultiplied", invert=False)
        got = alpha_at(FRAMES[0])
        c.expect(float(np.abs(got - want).max()) < 1e-5, "premultiplied: the same alpha")
        e.set_clip_alpha(k, read="ignore")
        e.undo()
        c.expect(e.clips([k])[0]["alpha_read"] == "premultiplied", "undone: as it was")
        e.redo()
        c.expect(e.clips([k])[0]["alpha_read"] == "ignore", "redone")
        e.set_clip_alpha(k, read="straight")
        for bad, args in (("no alpha element", (clips["opaque"], "ignore")), ("a title", (black, "ignore")), ("an unknown way", (k, "sideways"))):
            try:
                e.set_clip_alpha(args[0], read=args[1])
                c.expect(False, f"refused: {bad}")
            except EngineError as err:
                c.expect(True, f"refused: {bad} ({err})")

        print("== renders and thumbnails")
        e.edit_source("overwrite", seq, k, ["V1"], 0, 96 * F, 0, patch={"V1": v2})
        under(white)
        mon = canvas(FRAMES[0])
        st = e.status()
        was = CM.output_was(st)
        out = os.path.join(a.dir, "renders")
        os.makedirs(out, exist_ok=True)
        e.set_output(folder=out, takeover=True)
        try:
            job = e.render(seq, "ProRes 422 HQ")
            t0 = time.time()
            while time.time() - t0 < 120:
                r = next((r for r in e.status().renders if r.id == job), None)
                if r and r.state in ("done", "failed", "cancelled"):
                    break
                time.sleep(0.05)
            c.expect(r.state == "done", f"a sequence with an alpha shot renders ({r.state}: {r.note})")
            if r.state == "done":
                got = frames_y(r.path, probe(r.path)["video"], [FRAMES[0]])[FRAMES[0]]
                err = float(np.abs(got - (16 + 219 * luma(mon))).mean())
                c.expect(err < 1.0, f"its render is the monitor: the shot over white by its alpha (mean error {err:.2f} codes)")
        finally:
            e.set_output(folder=was[0], takeover=was[1])
        t0 = time.time()
        while time.time() - t0 < 10:
            th = e.thumbnails([k])[0]
            if not th["pending"]:
                break
            time.sleep(0.1)
        c.expect(not th["error"] and len(th["rgb"]) == th["width"] * th["height"] * 3, f"its thumbnail, the picture as recorded ({th['width']}x{th['height']}, {th['error']!r})")

        print("== proxies")
        made0 = e.status().proxy_maker.chunks_made
        e.make_proxies([done["prores"].key], ["half"])
        t0 = time.time()
        while time.time() - t0 < 120 and e.status().proxy_maker.chunks_made < made0 + 2:
            time.sleep(0.2)
        st = e.status().proxy_maker
        c.expect(st.chunks_made >= made0 + 2 and not st.errors, f"two chunks of half proxies made ({st.chunks_made - made0}, errors {list(st.errors)})")
        prox = os.path.join(library, "proxies")
        chunks = sorted(os.path.relpath(os.path.join(r, f), prox) for r, _, fs in os.walk(prox) for f in fs)
        c.expect(sum(f.endswith(".alpha.mov") for f in chunks) == 2, f"each chunk with its alpha element ({chunks})")
        e.set_proxy(mode="proxies")
        time.sleep(0.3)
        for n in FRAMES:
            # Each read once the frame is shown, as canvas() waits: a fixed 0.3 s once
            # read frame n+1 over one of them.
            waits.clear()
            under(black)
            b = canvas(n, originals=False)
            under(white)
            w = canvas(n, originals=False)
            c.expect(max(waits) < 0.25, f"frame {n} from proxies shown at once after each edit ({', '.join(f'{x * 1e3:.0f}' for x in waits)} ms)")
            got = 1 - (w - b).mean(axis=2)
            want = source_alpha(src["prores"], n)
            solid = (want == 1) | (want == 0)
            # Away from the rim (two proxy texels) the half-size alpha is the same; at it, near.
            far = solid.copy()
            for dy in range(-4, 5):
                for dx in range(-4, 5):
                    far &= np.roll(np.roll(solid, dy, 0), dx, 1) & (np.roll(np.roll(want, dy, 0), dx, 1) == want)
            c.expect(float(np.abs(got - want)[far].max()) < 1e-5 and float(np.abs(got - want).mean()) < 5e-3,
                     f"frame {n} from proxies: exact inside and out ({float(np.abs(got - want)[far].max()):.6f}), near at the rim (mean {float(np.abs(got - want).mean()):.5f})")
        e.set_proxy(mode="auto")

        print("== trash")
        before = set(os.listdir(media))
        rows = e.trash_media([done["spare"].key], bins_ok=True)
        after = set(os.listdir(media))
        gone = before - after
        c.expect(len(gone) == 2 and any(g.endswith(".alpha.mov") for g in gone), f"trashed with its alpha element ({sorted(gone)}, {rows[0]['bytes']} bytes)")
    finally:
        e.set_working_space(space)
        e.set_proxy(mode="auto")
    print(f"alpha check: {'PASS' if not c.fails else 'FAIL'} ({len(c.fails)} failed)")
    sys.exit(1 if c.fails else 0)


if __name__ == "__main__":
    main()
