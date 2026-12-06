"""OpenFX picture effects (docs/ofx.md): the plugins on this machine, an item's effects,
and where they show.

    .venv/bin/python python/ofx_check.py --dir /tmp/ofx

The host's own test plugin (crates/ofxhost/test-plugin, built beside the programs in
ofx-test) and the color check's Rec. 709 test picture, cut in twice on V1 of a 640x360
sequence.
- A scan of that folder finds the plugin: usable, a filter, its settings with their
  kinds, defaults, ranges and choices.
- The log the plugin writes beside itself lands in the hosts' throwaway folder.
- Set on the first use (inverted, half gain): GetOfx gives every setting's value; one
  undo step. Playing live, the picture is still the clip's: the render bar says its
  effects show once rendered, and GetOfx says not rendered.
- Its item rendered: the monitor shows the effect, the math worked out here, within what
  a 10-bit render keeps; the second use is untouched; GetOfx says rendered.
- A plugin that says a frame is its source untouched is not asked to render it. A place
  in the picture given as a fraction of the frame lands there at this sequence's size,
  at its default and moved.
- A ProRes export has the effect too, whether or not the item is rendered.
- Switched off, the picture is the clip's again; undone, the effect is back.
- Refused: a plugin not on this machine, a setting it has not, a value of the wrong
  shape, a choice out of range, a sound item.
"""

import argparse
import os
import shutil
import sys
import tempfile
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
from check_media import fresh_library  # noqa: E402
import check_media as CM  # noqa: E402
from editbrain.client import Engine, EngineError, test_media  # noqa: E402
from m7c_output_picture_check import frames_y, luma, probe  # noqa: E402
from m8_colour_check import Check, make  # noqa: E402

LIBRARIES = test_media("ofx")
FLICKS = 705_600_000
F = FLICKS // 24
CANVAS = (640, 360)
FIRST, SECOND = 10, 34
PLUGIN = "com.editbrain.test.filter"
MIX = "com.editbrain.test.mix"  # the test file's second plugin: its source and a second picture, mixed
FOLDER = os.path.join(os.path.dirname(HERE), "target", "release", "ofx-test")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--socket")
    a = ap.parse_args()
    c = Check()
    e = Engine(a.socket)
    os.makedirs(a.dir, exist_ok=True)
    src = os.path.join(a.dir, "A709.mov")
    if not os.path.isfile(src):
        make(src, {"color_primaries": "bt709", "color_trc": "bt709", "colorspace": "bt709"})
    out = os.path.join(a.dir, "renders")
    shutil.rmtree(out, ignore_errors=True)
    os.makedirs(out)
    st = e.status()
    was = CM.output_was(st)
    folders_was = [f["folder"] for f in e.ofx_plugins(brief=True)["folders"] if not f["standard"]]
    library = fresh_library(LIBRARIES)
    try:
        print("== the plugins on this machine")
        if not os.path.isdir(FOLDER):
            c.expect(False, f"the test plugin is built in {FOLDER} (a C compiler makes it with the host)")
            return 1
        e.scan_ofx(all=True, folders=[FOLDER])
        t0 = time.time()
        while time.time() - t0 < 60 and (e.ofx_plugins(brief=True)["scanning"] or not e.ofx_plugins(brief=True)["scanned"]):
            time.sleep(0.1)
        cat = e.ofx_plugins()
        p = next((p for p in cat["plugins"] if p["id"] == PLUGIN), None)
        c.expect(p is not None and p["usable"] and not p["generator"] and p["label"] == "Editbrain Test" and p["group"] == "Test", f"the scan finds the test plugin, usable ({p and {k: p[k] for k in ('label', 'group', 'usable', 'why')}}; failed {cat['failed']})")
        if p is None:
            return 1
        by = {q["name"]: q for q in p["params"]}
        c.expect(by["gain"]["kind"] == "double" and by["gain"]["default"] == 1.0 and (by["gain"]["min"], by["gain"]["max"]) == (0.0, 2.0), f"a setting's kind, default and range ({by['gain']})")
        c.expect(by["mode"]["choices"] == ["As it is", "Mirrored"] and by["tint"]["count"] == 3 and by["invert"]["kind"] == "boolean", "a choice's options, a color's three numbers, a switch")
        logs = [os.path.join(tempfile.gettempdir(), d, "eb_test.log") for d in os.listdir(tempfile.gettempdir()) if d.startswith("editbrain-plugins-")]
        fresh = [p for p in logs if os.path.isfile(p) and time.time() - os.path.getmtime(p) < 120]
        stray = [p for p in (os.path.join(os.getcwd(), "eb_test.log"), os.path.join(os.path.dirname(HERE), "eb_test.log")) if os.path.exists(p)]
        c.expect(fresh and not stray, f"the log the plugin writes beside itself lands in the hosts' throwaway folder, not editbrain's ({fresh}; stray {stray})")
        c.expect({"folder": FOLDER, "standard": False} in cat["folders"], f"the folder is one of the user's own ({cat['folders']})")

        jobs = e.ingest(library, [src])
        t0 = time.time()
        while time.time() - t0 < 300:
            j = next((j for j in e.status().ingest if j.library == jobs[0]["library"] and j.job == jobs[0]["job"]), None)
            if j and j.state in ("done", "rejected", "failed"):
                break
            time.sleep(0.2)
        c.expect(j.state == "done", f"the picture ingested ({j.state}: {j.note})")
        e.close_project()
        path = os.path.join(a.dir, "ofx.ebp")
        for ext in ("", "-wal", "-shm"):
            if os.path.exists(path + ext):
                os.remove(path + ext)
        shutil.rmtree(os.path.splitext(path)[0] + " Bins", ignore_errors=True)
        e.open_project(path)
        clip = e.add_clip("A", j.key)
        seq = e.add_sequence("ofx", (24, 1), size=CANVAS)
        e.add_track(seq, "video", "V1")
        a1 = e.add_track(seq, "audio", "A1")
        first = e.edit_source("overwrite", seq, clip, ["V1"], 0, 24 * F, 0)["placed"][0]["item"]
        second = e.edit_source("overwrite", seq, clip, ["V1"], 0, 24 * F, 24 * F)["placed"][0]["item"]
        sound = e.overwrite(a1, 0, j.key, 0, 24 * F)
        # GetOfx's "rendered" is asked of the record monitor: the sequence goes there, whichever
        # monitor the check before left active.
        e.set_monitor("record")
        e.play_sequence(seq, size=CANVAS)

        def canvas(frame):
            e.seek_frame(frame + 1)
            e.seek_frame(frame)
            t0 = time.time()
            while time.time() - t0 < 5 and e.status().pacer.shown_frame != frame:
                time.sleep(0.01)
            time.sleep(0.05)
            px = np.frombuffer(e.read_pixels(0, 0, *CANVAS, originals=True), np.float32).reshape(CANVAS[1], CANVAS[0], 4)
            return px[..., :3].copy()

        def worst(got, want):
            return float(np.abs(got - want)[2:-2, 2:-2].max())

        def wait_jobs(ids, secs=180):
            t0 = time.time()
            while time.time() - t0 < secs:
                rs = [r for r in e.status().renders if r.id in ids]
                if len(rs) == len(ids) and all(r.state in ("done", "failed", "cancelled") for r in rs):
                    return rs
                time.sleep(0.05)
            return [r for r in e.status().renders if r.id in ids]

        plain = canvas(FIRST)
        want = np.clip(1 - plain, None, None) * 0.5

        print("== an item's effects")
        version = e.project()["version"]
        info = e.set_ofx(first, [{"plugin": PLUGIN, "values": {"invert": True, "gain": 0.5}}])
        fx = info["effects"][0]
        c.expect(len(info["effects"]) == 1 and fx["label"] == "Editbrain Test" and fx["values"]["gain"] == 0.5 and fx["values"]["tint"] == [1.0, 1.0, 1.0] and fx["set"] == {"invert": True, "gain": 0.5} and fx["problem"] is None,
                 f"GetOfx gives every setting's value, those set and the plugin's defaults ({fx})")
        c.expect(e.project()["version"] == version + 1, "one undo step")
        c.expect(info["rendered"] is False, f"not rendered yet ({info['rendered']})")
        c.expect(worst(canvas(FIRST), plain) < 1e-6, "live, the picture is still the clip's")
        bar = e.render_bar(seq)["stretches"]
        at = next((s for s in bar if s["from"] <= FIRST < s["to"]), None)
        c.expect(at is not None and at["state"] in ("will", "queued", "rendering") and (at["state"] != "will" or "OpenFX" in at["why"]), f"the render bar says its effects show once rendered ({at})")

        print("== rendered")
        r = e.render_items(seq, [first])
        done = wait_jobs(r["jobs"])
        c.expect(r["queued"] >= 1 and all(x.state == "done" for x in done), f"the item renders ({[(x.state, x.note) for x in done]})")
        t0 = time.time()
        while time.time() - t0 < 10 and e.ofx(first)["rendered"] is not True:
            time.sleep(0.1)
        c.expect(e.ofx(first)["rendered"] is True, "GetOfx says rendered")
        got = canvas(FIRST)
        inside = (plain >= 0) & (plain <= 1)
        err = float(np.abs(np.where(inside, got - want, 0))[2:-2, 2:-2].max())
        c.expect(err < 0.03, f"the monitor shows the effect: inverted, at half gain (worst {err:.4f}, within a 10-bit render)")
        c.expect(worst(canvas(SECOND), plain) < 1e-6, "the second use is untouched")

        print("== unchanged frames, and places in the picture")

        def shown(values):
            e.set_ofx(first, [{"plugin": PLUGIN, "values": values}])
            r = e.render_items(seq, [first])
            done = wait_jobs(r["jobs"])
            t0 = time.time()
            while time.time() - t0 < 10 and e.ofx(first)["rendered"] is not True:
                time.sleep(0.1)
            return canvas(FIRST), [(x.state, x.note) for x in done]

        got, jobs_ = shown({"note": "same"})
        err = float(np.abs(np.where(inside, got - plain, 0))[2:-2, 2:-2].max())
        c.expect(err < 0.03, f"a frame the plugin says is its source untouched is the source, the plugin not asked to render it (worst {err:.4f}; {jobs_})")
        c.expect(by["spot"]["fraction"] is True and by["spot"]["default"] == [0.5, 0.5] and by["gain"]["fraction"] is False, f"the catalog says a place is fractions of the frame ({by['spot']})")
        c.expect(by["corner"]["fraction"] is True and by["corner"]["default"] == [0.25, 0.25],
                 f"a plugin that first asks whether the host takes fractions is told it does ({by['corner']['fraction']}, {by['corner']['default']})")

        def off_mark(pic, x, y):
            """How far a picture's brightness is from the clip's with the 8 pixel square
            around (x, y), counted from the top left, inverted: the mean over the square
            and the worst well away from it (a render's half-width color smears a
            square's edges)."""
            mark = plain.copy()
            mark[y - 4:y + 4, x - 4:x + 4] = 1 - mark[y - 4:y + 4, x - 4:x + 4]
            d = np.abs(luma(np.clip(pic, 0, 1)) - luma(np.clip(mark, 0, 1)))
            away = d.copy()
            away[y - 8:y + 8, x - 8:x + 8] = 0
            return float(d[y - 4:y + 4, x - 4:x + 4].mean()), float(away[2:-2, 2:-2].max())

        def moved(pic, x, y):
            """How far the square around (x, y) is from the clip's own there, in its
            color furthest off (the middle of the test picture is as bright inverted)."""
            return float(np.abs(np.clip(pic, 0, 1) - np.clip(plain, 0, 1)).max(axis=2)[y - 4:y + 4, x - 4:x + 4].mean())

        mid, quarter = (CANVAS[0] // 2, CANVAS[1] // 2), (CANVAS[0] // 4, CANVAS[1] * 3 // 4)
        got, _ = shown({"mark": True})
        err = off_mark(got, *mid)
        c.expect(err[0] < 0.03 and err[1] < 0.03 and moved(got, *mid) > 0.1, f"the place at its default is the middle of this sequence's frame (the square off by {err[0]:.4f}, the rest by {err[1]:.4f}; {moved(got, *mid):.2f} from the clip's)")
        got, _ = shown({"mark": True, "spot": [0.25, 0.25]})
        # A quarter in from the left and a quarter up from the bottom, as OpenFX counts.
        err = off_mark(got, *quarter)
        c.expect(err[0] < 0.03 and err[1] < 0.03 and moved(got, *quarter) > 0.1 and moved(got, *mid) < 0.03, f"moved to a quarter across and a quarter up, it is there (the square off by {err[0]:.4f}, the rest by {err[1]:.4f})")
        e.set_ofx(first, [{"plugin": PLUGIN, "values": {"invert": True, "gain": 0.5}}])

        print("== an export")
        e.delete_renders(seq)
        e.set_output(folder=out, takeover=True)
        job = e.render(seq, "ProRes 422 HQ")
        done = wait_jobs([job])
        c.expect(len(done) == 1 and done[0].state == "done", f"the sequence exports with the item not rendered ({[(x.state, x.note) for x in done]})")
        if done and done[0].state == "done":
            got = frames_y(done[0].path, probe(done[0].path)["video"], [FIRST, SECOND])

            def off(n, pic):
                return float(np.abs(got[n] - (16 + 219 * luma(np.clip(pic, 0, 1))))[2:-2, 2:-2].mean())
            c.expect(off(FIRST, want) < 1.5, f"frame {FIRST}: the export has the effect (mean error {off(FIRST, want):.2f} codes)")
            # The clip as it is holds colors a file cannot (over white): compared loosely,
            # and against the effect, which it is nothing like.
            c.expect(off(SECOND, plain) < 8 and off(SECOND, want) > 40, f"frame {SECOND}: the export has the other use as it is ({off(SECOND, plain):.2f} codes from it, {off(SECOND, want):.1f} from the effect)")

        print("== off, and undo")
        e.set_ofx(first, [{"plugin": PLUGIN, "values": {"invert": True, "gain": 0.5}, "off": True}])
        c.expect(worst(canvas(FIRST), plain) < 1e-6 and e.ofx(first)["effects"][0]["off"] is True, "switched off, the picture is the clip's, the effect kept")
        e.undo()
        c.expect(e.ofx(first)["effects"][0]["off"] is False, "undone, the effect is on again")
        e.set_ofx(first, [])
        c.expect(e.ofx(first)["effects"] == [] and e.ofx(second)["effects"] == [], "an empty list takes them off")

        print("== a second picture: what lies under the clip")
        mixp = next((x for x in e.ofx_plugins()["plugins"] if x["id"] == MIX), None)
        c.expect(mixp is not None and mixp["usable"] and mixp["second"] == "B" and p["second"] == "",
                 f"the catalog says which plugin takes a second picture, and into what ({mixp and (mixp['usable'], mixp['why'], mixp['second'])})")
        v2 = e.add_track(seq, "video", "V2")
        top = e.overwrite(v2, 0, j.key, 0, 24 * F)
        e.set_ofx(top, [{"plugin": PLUGIN, "values": {"invert": True}}, {"plugin": MIX, "values": {"mix": 0.25}}])
        r = e.render_items(seq, [top])
        c.expect(r["queued"] == 0 and r["skipped"] >= 1, f"no item render is made of it: its picture is not its own alone ({r})")
        at = next((s for s in e.render_bar(seq)["stretches"] if s["from"] <= FIRST < s["to"]), None)
        c.expect(at is not None and at["state"] in ("will", "queued", "rendering") and (at["state"] != "will" or "OpenFX" in at["why"]), f"the render bar says it shows once rendered ({at})")
        # The clip over itself: inverted by the first plugin, then a quarter of what is
        # under it mixed in by the second.
        mixed = 0.75 * (1 - plain) + 0.25 * plain
        job = e.render(seq, "ProRes 422 HQ")
        done = wait_jobs([job])
        c.expect(len(done) == 1 and done[0].state == "done", f"the sequence exports ({[(x.state, x.note) for x in done]})")
        if done and done[0].state == "done":
            got = frames_y(done[0].path, probe(done[0].path)["video"], [FIRST, SECOND])

            def off2(n, pic):
                return float(np.abs(got[n] - (16 + 219 * luma(np.clip(pic, 0, 1))))[2:-2, 2:-2].mean())
            c.expect(off2(FIRST, mixed) < 1.5 and off2(FIRST, 1 - plain) > 10 and off2(FIRST, plain) > 10,
                     f"frame {FIRST}: the export has the clip mixed with what is under it ({off2(FIRST, mixed):.2f} codes from that, {off2(FIRST, 1 - plain):.1f} from the clip alone, {off2(FIRST, plain):.1f} from what is under)")
            c.expect(off2(SECOND, plain) < 8, f"frame {SECOND}: where nothing is over it the picture is as it was ({off2(SECOND, plain):.2f})")
        r = e.render_timeline(seq, 0, 24 * F)
        done = wait_jobs(r["jobs"])
        c.expect(r["queued"] >= 1 and all(x.state == "done" for x in done), f"a timeline render is made of it ({r['queued']}; {[(x.state, x.note) for x in done]})")
        t0 = time.time()
        while time.time() - t0 < 10 and e.ofx(top)["rendered"] is not True:
            time.sleep(0.1)
        got = canvas(FIRST)
        inside = (plain >= 0) & (plain <= 1)
        err = float(np.abs(np.where(inside, got - mixed, 0))[2:-2, 2:-2].max())
        c.expect(e.ofx(top)["rendered"] is True and err < 0.03, f"rendered, the monitor shows it (worst {err:.4f}; rendered {e.ofx(top)['rendered']})")
        e.delete_renders(seq)
        e.set_ofx(top, [])

        print("== refused")
        bad = [("a plugin not on this machine", first, [{"plugin": "com.example.nonesuch"}]),
               ("a setting it has not", first, [{"plugin": PLUGIN, "values": {"nonesuch": 1}}]),
               ("a value of the wrong shape", first, [{"plugin": PLUGIN, "values": {"tint": 1.0}}]),
               ("a choice out of range", first, [{"plugin": PLUGIN, "values": {"mode": 5}}]),
               ("something that is not an effect", first, [{"plugin": PLUGIN, "wet": 1}])]
        if sound:
            bad.append(("a sound item", sound, [{"plugin": PLUGIN}]))
        for what, target, effects in bad:
            try:
                e.set_ofx(target, effects)
                c.expect(False, f"{what} is refused")
            except EngineError as err:
                c.expect(True, f"{what} is refused ({err})")
    finally:
        e.set_output(folder=was[0], takeover=was[1])
        e.scan_ofx(folders=folders_was)
        e.close_project()
        shutil.rmtree(library, ignore_errors=True)
    print(f"OFX check: {'PASS' if not c.fails else 'FAIL'} ({len(c.fails)} failed)")
    return 1 if c.fails else 0


if __name__ == "__main__":
    sys.exit(main())
