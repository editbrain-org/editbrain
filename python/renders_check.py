"""Timeline renders, step 1: stack renders, the render cache and the render bar.

    .venv/bin/python python/renders_check.py --dir /tmp/renders

The shell check's camera file cut in on V1 (frames 0 to 2400), and on V2 a 60-frame piece
of it at frame 100, half size and blurred, then a 40-frame piece at 160, small and moved:
stretches cut at 100, 160 and 200.
- GetRenderBar answers for the sequence: stretches with a state and why, and a version.
- RenderTimeline of frames 90 to 170: the two stretches it touches queued, each whole
  (100 to 160, 160 to 200; V1 alone before plays as it is), as timeline renders in the
  render queue; each made, a DNxHR HQX 10-bit 4:2:2 file of the canvas's size and the
  stretch's length in the render cache; the bar says 100 to 200 rendered, as one run.
- Played: at frame 120 a layer of its own plays the render (track 0, "timeline
  renders"), and the picture is what played live, frame for frame: no color moved,
  and within DNxHR's loss over 8x8 blocks (the camera file is all per-pixel noise).
- Asked again: nothing queued, both rendered.
- An edit inside (V2's blur changed): its stretch's render stale, not shown (the picture
  changes as live), the other still rendered; undo: rendered again, no render made.
- A ripple before (a frame cut out at 50 on every track): the stretches slide a frame
  earlier and stay rendered.
- DeleteRenders: both gone, the files with them, the bar with nothing rendered.
- Item renders: V2's blurred clip, turned and see-through, rendered with its effects: one
  chunk of 96 of its clip's frames, its picture (DNxHR) and its alpha beside it (FFV1
  16-bit gray); played from it on a layer of its own on V2, the picture as live; the bar
  rendered there; its head trimmed, still played from it; its blur changed, live; Delete
  renders takes it and its alpha.
- The render cache: the sequence claims the render its cut uses (GetRenderCache, the
  rules as they start); an edit lets go of it (recent), a clean-up keeps it; recent for no
  days and asking over a byte, a clean-up asks first and deletes nothing; yes deletes it,
  marked first in `deleting`; Keep this sequence's renders keeps its claim past the days;
  the drive too full, rendering refused and the bar says so.
- The bar's calibration (the stress test: 12 HD layers clean, 14 dropping, blur nearly
  free): 10 blurred HD layers live; then, adding layers, yellow before red (on the suite's
  machine 12 yellow, 13 red; a faster machine's turn later, as its own costs say).
- Background rendering (a half-second delay for the check): as many HD pictures at 300 as
  turn the bar red here (thirteen on the suite's machine)
  marked red on the bar, queued by itself once stopped, held while playing, green when
  done; two more queued, a render asked for goes ahead of them, an edit to the one
  waiting takes it back; turned off, none left waiting.
- The shell: the Timeline menu's Render (background rendering in it); Render in to out from the timeline queues the
  two stretches, striped on the bar, green when done without asking; drawn along the
  ruler's foot with a tip; the ruler's right-click has Render; Show the render bar
  hides it; the render cache's page; Delete renders in to out.
"""

import argparse
import glob
import shutil
import os
import sys
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
from editbrain.client import Engine  # noqa: E402
from check_media import probe_streams  # noqa: E402
from m7_shell_check import Check, F, cut  # noqa: E402

CANVAS = (1920, 1080)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--socket")
    a = ap.parse_args()
    os.makedirs(a.dir, exist_ok=True)
    c = Check()
    e = Engine(a.socket)
    background_was = e.preferences("renders.background").get("renders.background")
    takeover_was = e.status().render_takeover
    try:
        e.set_preference("renders.background", False)  # only what each part asks for
        # Renders in the background, held while a monitor plays (what this checks): a
        # check before it may have left them taking over (dialogue_check once did).
        e.set_output(takeover=False)
        seq, clip = cut(e, a.dir)
        # The check's library is the same folder every run: an empty render cache to start
        # (earlier runs' claims hold their renders for 30 days; deleted ones wait ten
        # minutes in deleting).
        for d in e.render_cache().get("dirs") or []:
            for f in glob.glob(os.path.join(d, "claims", "*.json")):
                if f"-{seq}-" not in os.path.basename(f):
                    os.remove(f)
        e.delete_unused_renders(recent=True, confirm=True)
        for d in e.render_cache().get("dirs") or []:
            shutil.rmtree(os.path.join(d, "deleting"), ignore_errors=True)
        v2 = e.add_track(seq, "video", "V2")
        top = e.edit_source("overwrite", seq, clip, ["V1"], 300 * F, 60 * F, 100 * F, patch={"V1": v2})["placed"][0]["item"]
        e.set_compositing(top, {"scale": 0.5, "effects": [{"effect": "blur", "radius": 20}]})
        second = e.edit_source("overwrite", seq, clip, ["V1"], 600 * F, 40 * F, 160 * F, patch={"V1": v2})["placed"][0]["item"]
        e.set_compositing(second, {"scale": 0.4, "position": [300, 200]})
        e.set_monitor("record")
        e.play_sequence(seq, size=CANVAS)
        e.pause()

        def show(frame):
            e.seek_frame(frame + 1)
            e.seek_frame(frame)
            t0 = time.time()
            while time.time() - t0 < 5 and e.status().pacer.shown_frame != frame:
                time.sleep(0.01)
            time.sleep(0.1)

        def canvas(frame):
            show(frame)
            px = np.frombuffer(e.read_pixels(0, 0, *CANVAS, originals=True), np.float32).reshape(CANVAS[1], CANVAS[0], 4)
            return px[..., :3].copy()

        def render_layer():
            return [l for l in e.status().layers if l.track == 0 and l.path == "timeline renders"]

        def bar():
            return [(s["from"] // F, s["to"] // F, s["state"]) for s in e.render_bar(seq)["stretches"]]

        def wait_jobs(ids):
            t0 = time.time()
            while time.time() - t0 < 300:
                jobs = {j.id: j for j in e.status().renders}
                if all(jobs.get(i) and jobs[i].state in ("done", "failed", "cancelled") for i in ids):
                    return {i: jobs[i] for i in ids}
                time.sleep(0.2)
            return {}

        print("== the bar")
        b = e.render_bar(seq)
        c.expect(isinstance(b.get("stretches"), list) and isinstance(b.get("version"), int) and all({"from", "to", "state", "why"} <= set(s) for s in b["stretches"]),
                 f"GetRenderBar gives stretches (from, to, state, why) and a version ({b})")
        live = {f: canvas(f) for f in (95, 119, 120, 121, 165)}

        print("== render 90 to 170")
        version = e.status().renders_version
        r = e.render_timeline(seq, 90 * F, 170 * F)
        c.expect(r["queued"] == 2 and r["rendered"] == 0 and len(r["jobs"]) == 2, f"two stretches queued, each whole from edit point to edit point (100 to 160, 160 to 200); V1 alone before plays as it is ({r})")
        st = {j.id: j for j in e.status().renders}
        c.expect(all(st[i].timeline and st[i].preset == "Timeline render" for i in r["jobs"]), "in the render queue as timeline renders")
        jobs = wait_jobs(r["jobs"])
        c.expect(jobs and all(j.state == "done" for j in jobs.values()), f"each made ({[(j.state, j.note) for j in jobs.values()]})")
        files = sorted({j.path for j in jobs.values()})
        c.expect(len(files) == 2 and all(os.path.exists(f) and ("/renders/" in f.replace(os.sep, "/") or " Renders/" in f.replace(os.sep, "/")) for f in files), f"two files in the render cache ({files})")
        lens = []
        ok = True
        for f in files:
            info = probe_streams(f, ["codec_name", "pix_fmt", "width", "height", "profile", "nb_frames"])
            parts = info[0].split(",") if len(info) == 1 else []
            ok &= len(parts) == 6 and parts[:4] == ["dnxhd", "yuv422p10le", str(CANVAS[0]), str(CANVAS[1])] and parts[4].startswith("DNXHR HQX")
            lens.append(int(parts[5]) if len(parts) == 6 else 0)
        c.expect(ok, f"each DNxHR HQX 10-bit 4:2:2 at {CANVAS[0]}x{CANVAS[1]}")
        c.expect(sorted(lens) == [40, 60], f"each its stretch's length: 60 and 40 frames ({lens})")
        t0 = time.time()
        while time.time() - t0 < 5 and e.status().renders_version == version:
            time.sleep(0.05)
        c.expect(e.status().renders_version > version, "status's renders_version moved on")
        got = bar()
        c.expect((100, 200, "rendered") in got, f"the bar: 100 to 200 rendered, as one run ({got})")

        print("== played from the render")
        px = canvas(120)
        layers = render_layer()
        c.expect(layers and layers[0].shown_frame >= 0, f"at frame 120 the renders' layer shows its frame ({[(l.track, l.path, l.shown_frame) for l in e.status().layers]})")
        # DNxHR is lossy: on this camera file's per-pixel noise each pixel moves a little
        # either way (about 3/255 on average), never all one way. So: no color moved
        # (each channel's signed mean), and near exact over 8x8 blocks.
        rendered = {f: canvas(f) for f in (95, 120, 165)}

        def blocks(x, k=8):
            h, w = x.shape[0] // k * k, x.shape[1] // k * k
            return x[:h, :w].reshape(h // k, k, w // k, k, 3).mean((1, 3))
        shift = {f: [round(float(v), 4) for v in (rendered[f] - live[f]).reshape(-1, 3).mean(0)] for f in rendered}
        block = {f: round(float(np.abs(blocks(rendered[f]) - blocks(live[f])).mean()), 4) for f in rendered}
        c.expect(all(abs(v) < 0.003 for vs in shift.values() for v in vs), f"the picture is what played live: no color moved (each channel's mean change {shift})")
        c.expect(all(b < 0.008 for b in block.values()), f"and within DNxHR's loss over 8x8 blocks ({block})")
        off = {f: round(float(np.abs(rendered[120] - live[f]).mean()), 5) for f in (119, 120, 121)}
        c.expect(off[120] < off[119] and off[120] < off[121], f"frame for frame: the render's 120 is live 120, not a frame either side ({off})")
        r = e.render_timeline(seq, 90 * F, 170 * F)
        c.expect(r["queued"] == 0 and r["rendered"] == 2, f"asked again: nothing queued, both rendered ({r})")

        print("== an edit, and undo")
        e.set_compositing(top, {"effects": [{"effect": "blur", "radius": 5}]})
        got = bar()
        c.expect((160, 200, "rendered") in got and not any(f < 160 and t > 100 and s == "rendered" for f, t, s in got),
                 f"the blur changed: 100 to 160 no longer rendered, 160 to 200 still ({got})")
        sharper = canvas(120)
        c.expect(float(np.abs(sharper - px).mean()) > 0.001, f"and it plays live: the changed blur shows, not the render ({float(np.abs(sharper - px).mean()):.4f})")
        e.undo()
        got = bar()
        c.expect((100, 200, "rendered") in got, f"undone: rendered again, as it was ({got})")
        c.expect(not any(j.state in ("queued", "rendering") for j in e.status().renders), "with nothing rendered again")

        print("== a ripple before it")
        ids = [t["id"] for t in e.timeline(seq)["tracks"]]
        e.cut(ids, 50 * F, 51 * F)
        got = bar()
        c.expect((99, 199, "rendered") in got, f"the stretches slid a frame earlier and stay rendered ({got})")

        print("== delete")
        n = len([f for f in files if os.path.exists(f)])
        d = e.delete_renders(seq)
        c.expect(d["deleted"] == n and d["bytes"] > 0 and not any(os.path.exists(f) for f in files), f"DeleteRenders: the renders and their files gone ({d})")
        got = bar()
        c.expect(not any(s == "rendered" for *_r, s in got) and not render_layer(), f"the bar has nothing rendered, the renders' layer gone ({got})")
        leftover = glob.glob(os.path.join(a.dir, "**", "*.mov.part"), recursive=True)
        c.expect(not leftover, f"no unfinished files left ({leftover})")

        print("== item renders")
        e.set_compositing(top, {"rotation": 10, "opacity": 0.7})
        e.delete_renders(seq)  # one left by an earlier run would be found, and not made
        here = canvas(120)
        r = e.render_items(seq, [top])
        c.expect(r["queued"] == 1 and r["skipped"] == 0, f"V2's blurred, turned, see-through clip: one chunk of its clip's frames queued ({r})")
        jobs = wait_jobs(r["jobs"])
        done = [j for j in jobs.values() if j.state == "done"]
        path = done[0].path if done else ""
        alpha = path[:-4] + ".alpha.mov" if path else ""
        c.expect(done and os.path.exists(path) and os.path.exists(alpha), f"made: its picture and its alpha beside it ({[(j.state, j.note) for j in jobs.values()]}, {path})")
        if done:
            pic = probe_streams(path, ["codec_name", "pix_fmt", "nb_frames"])
            al = probe_streams(alpha, ["codec_name", "pix_fmt", "nb_frames"])
            c.expect(pic == ["dnxhd,yuv422p10le,96"] and al == ["ffv1,gray16le,96"], f"DNxHR 10-bit and FFV1 16-bit gray, 96 frames each ({pic}, {al})")
        got = canvas(120)
        layers = [(l.track, l.path, l.shown_frame) for l in e.status().layers]
        c.expect(any(t == v2 and p == "item renders" and f >= 0 for t, p, f in layers), f"played from it at 120, on a layer of its own on V2 ({layers})")
        shift = [round(float(v), 4) for v in (got - here).reshape(-1, 3).mean(0)]
        block = round(float(np.abs(got - here).mean()), 4)
        c.expect(all(abs(v) < 0.003 for v in shift) and block < 0.006, f"the picture as it played live: its transparency and edges kept (mean change {shift}, mean difference {block})")
        bar_now = bar()
        c.expect(any(s == "rendered" and f <= 100 and t >= 159 for f, t, s in bar_now), f"the bar: rendered there ({bar_now})")
        e.trim([(v2, 99 * F, "in")], 5 * F, overwrite=True)
        later = [(l.track, l.path, l.shown_frame) for l in (show(120) or e.status().layers)]
        c.expect(any(t == v2 and p == "item renders" and f >= 0 for t, p, f in later), f"its head trimmed 5 frames: still played from the render ({later})")
        e.undo()
        e.set_compositing(top, {"effects": [{"effect": "blur", "radius": 6}]})
        show(120)
        stale = [(l.track, l.path) for l in e.status().layers]
        c.expect(not any(p == "item renders" for _, p in stale), f"its blur changed: plays live, the render stale ({stale})")
        e.undo()
        d = e.delete_renders(seq)
        c.expect(d["deleted"] >= 1 and not os.path.exists(path) and not os.path.exists(alpha), f"Delete renders: the item render and its alpha gone ({d})")
        e.set_compositing(top, {"rotation": 0, "opacity": 1})

        print("== the render cache")
        prefs_before = e.preferences("renders.")

        def row():
            rows = [r for r in e.render_cache()["rows"] if r["this_project"] and r["sequence"] == seq]
            return rows[0] if rows else None
        r = e.render_timeline(seq, 99 * F, 101 * F)
        wait_jobs(r["jobs"])
        show(120)
        t0 = time.time()
        while time.time() - t0 < 5 and not (row() and row()["claimed"] > 0):
            time.sleep(0.1)
        got = row()
        c.expect(got and got["claimed"] > 0 and got["mine"] and got["name"] == "cut", f"the sequence claims the render its cut uses ({got})")
        info = e.render_cache()
        c.expect(info["used"] > 0 and info["cap"] > 0 and info["drive_size"] > 0 and info["rules"] == {"cap_pct": 10.0, "recent_days": 14.0, "lapse_days": 30.0, "stop_pct": 10.0, "ask_gb": 50.0},
                 f"GetRenderCache: what it holds, the cap, the drive and the rules ({ {k: info[k] for k in ('used', 'cap', 'claimed', 'recent', 'unclaimed', 'rules')} })")
        stale_paths = [j.path for j in e.status().renders if j.id in r["jobs"]]
        e.set_compositing(top, {"effects": [{"effect": "blur", "radius": 7}]})
        show(121)
        t0 = time.time()
        while time.time() - t0 < 5 and not (row() and row()["recent"] > 0):
            time.sleep(0.1)
        got = row()
        c.expect(got and got["recent"] > 0, f"an edit makes it stale: let go of, recent ({got})")
        d = e.delete_unused_renders()
        c.expect(all(os.path.exists(p) for p in stale_paths), f"a clean-up keeps it: recent renders are kept {14} days ({d})")
        e.set_preference("renders.recent_days", 0)
        e.set_preference("renders.ask_gb", 0.000001)
        time.sleep(1.5)  # let go of a second ago: past no days
        d = e.delete_unused_renders()
        c.expect(d["asked"] and d["deleted"] == 0 and all(os.path.exists(p) for p in stale_paths) and e.status().renders_ask, f"recent for no days, and asking over a byte: it asks first, nothing deleted ({d}, {e.status().renders_ask!r})")
        d = e.delete_unused_renders(confirm=True)
        marked = glob.glob(os.path.join(os.path.dirname(os.path.dirname(stale_paths[0])), "deleting", "*")) if stale_paths else []
        c.expect(d["deleted"] >= 1 and not any(os.path.exists(p) for p in stale_paths) and marked and not e.status().renders_ask,
                 f"said yes: deleted, marked first in deleting (gone after ten minutes) ({d}, {marked[:2]})")
        e.undo()
        show(120)
        e.set_property(seq, "editbrain.keep_renders", True)
        r = e.render_timeline(seq, 99 * F, 101 * F)
        wait_jobs(r["jobs"])
        show(119)
        show(120)
        t0 = time.time()
        while time.time() - t0 < 5 and not (row() and row()["kept"]):
            time.sleep(0.1)
        got = row()
        c.expect(got and got["kept"] and got["claimed"] > 0, f"Keep this sequence's renders: its claim kept ({got})")
        e.set_preference("renders.lapse_days", 0)
        time.sleep(1.2)
        d = e.delete_unused_renders(confirm=True)
        got = row()
        c.expect(got and not got["lapsed"] and got["claimed"] > 0, f"its claim not lapsed after the days, being kept ({got}, {d})")
        e.set_preference("renders.stop_pct", 100)
        e.set_property(seq, "editbrain.keep_renders", remove=True)
        e.delete_renders(seq)
        try:
            e.render_timeline(seq, 99 * F, 101 * F)
            c.expect(False, "the drive too full: rendering refused")
        except Exception as ex:  # noqa: BLE001
            c.expect("less than 100% free" in str(ex), f"the drive too full (stopping below 100% free): rendering refused ({ex})")
        warn = e.render_bar(seq).get("warning")
        c.expect(warn and "Rendering stopped" in warn, f"and the bar says so ({warn!r})")
        for k in ("renders.recent_days", "renders.ask_gb", "renders.lapse_days", "renders.stop_pct"):
            if k in prefs_before:
                e.set_preference(k, prefs_before[k])
            else:
                e.set_preference(k, remove=True)
        e.set_property(seq, "editbrain.keep_renders", remove=True)
        e.delete_renders(seq)

        # From originals from here on: proxies Auto makes when a heavy stretch plays would
        # rightly make the next heavy ones playable.
        e.set_proxy(mode="originals")
        print("== the bar's calibration")
        # Against the stress test (the suite's machine): up to 10 HD layers live, 11 and 12
        # yellow, 13 on red; effects cost the GPU little. The bar goes by this machine's own
        # costs, so a faster one turns later: layers are added from 11 until it is red.

        def bar_state(n_layers, blur):
            cs = e.add_sequence(f"cal {n_layers}", (24000, 1001), size=CANVAS)
            for k in range(n_layers):
                t = e.add_track(cs, "video", f"V{k + 1}")
                it = e.edit_source("overwrite", cs, clip, ["V1"], (k * 50) * F, 24 * F, 0, patch={"V1": t})["placed"][0]["item"]
                e.set_compositing(it, {"scale": 0.2, **({"effects": [{"effect": "blur", "radius": 10}]} if blur else {})})
            got = e.render_bar(cs)["stretches"]
            return got[0]["state"] if got else "live"

        cal = {(10, True): bar_state(10, True)}
        may = will = None
        for n_layers in range(11, 41):
            st = bar_state(n_layers, False)
            cal[(n_layers, False)] = st
            if st == "may" and may is None:
                may = n_layers
            if st == "will":
                will = n_layers
                break
        c.expect(cal[(10, True)] == "live" and may is not None and will is not None and may < will,
                 f"the bar: 10 blurred HD layers live, then yellow ({may} layers) before red ({will}) ({cal})")
        will = will or 13

        print("== background rendering")
        delay_was = e.preferences("renders.background_delay").get("renders.background_delay")
        e.set_preference("renders.background_delay", 0.5)

        def heavy(at, radius=10, frames=40):
            ids = []
            for t in extra:
                it = e.edit_source("overwrite", seq, clip, ["V1"], at * F, frames * F, at * F, patch={"V1": t})["placed"][0]["item"]
                e.set_compositing(it, {"scale": 0.6, "effects": [{"effect": "blur", "radius": radius}]})
                ids.append(it)
            return ids
        # As many HD layers as turned the bar red above (thirteen on the suite's machine: a
        # stress test: 12 clean, 14 dropping), so the bar marks them: V1's and
        # one on each track from V3.
        extra = [e.add_track(seq, "video", f"V{n}") for n in range(3, 3 + will - 1)]
        e.pause()
        since0 = max([j.id for j in e.status().renders] + [0])
        first = heavy(300)
        e.delete_renders(seq)  # any an earlier run left: this part makes its own
        e.set_preference("renders.background", True)
        got = e.render_bar(seq)["stretches"]
        hot = [(s["from"] // F, s["to"] // F, s["state"], s["why"]) for s in got if s["state"] in ("may", "will", "queued", "rendering")]
        c.expect(any(f <= 300 and t >= 340 and st == "will" for f, t, st, _w in hot), f"{will} HD pictures at 300: the bar marks them red ({hot})")

        since = since0

        def background_jobs():
            # This section's own: the queue keeps finished jobs from before.
            return [j for j in e.status().renders if j.timeline and j.background and j.id > since]
        t0 = time.time()
        while time.time() - t0 < 10 and not background_jobs():
            time.sleep(0.1)
        bj = background_jobs()
        c.expect(bj, f"stopped half a second: background rendering queued it by itself ({[(j.id, j.state) for j in bj]})")
        # Played from the heavy stretch: frames dropped elsewhere (the render competing)
        # would rightly count that stretch as needing a render too.
        e.seek_frame(300)
        e.play()
        # A render's first frame takes a moment (its decoders, the GPU, thirteen layers
        # competing with playback's): held from then on.
        t0 = time.time()
        states = {}
        while time.time() - t0 < 15:
            states = {j.id: j.state for j in background_jobs() if j.state not in ("done", "cancelled", "failed")}
            if states and all(st == "held" or st == "queued" for st in states.values()):
                break
            time.sleep(0.1)
        e.pause()
        c.expect(states and not any(st == "rendering" for st in states.values()), f"held while the picture plays ({states})")
        wait_jobs([j.id for j in background_jobs()])
        t0 = time.time()
        while time.time() - t0 < 5 and not any(s["state"] == "rendered" and s["from"] // F <= 300 and s["to"] // F >= 340 for s in e.render_bar(seq)["stretches"]):
            time.sleep(0.1)
        c.expect(any(s["state"] == "rendered" and s["from"] // F <= 300 and s["to"] // F >= 340 for s in e.render_bar(seq)["stretches"]), "once done, green on the bar")

        # Two more: while one renders the other waits; an edit to the waiting one takes it back.
        e.set_preference("renders.background", False)
        # Where frames dropped as earlier parts played (99 to 159) background rendering
        # rightly wants it too: rendered first, so only the two new ones are wanted.
        wait_jobs(e.render_timeline(seq, 0, 260 * F)["jobs"])
        # Short ones: thirteen layers render slowly, and the order is what is checked.
        heavy(500, frames=12)
        third = heavy(700, frames=12)
        light = e.edit_source("overwrite", seq, clip, ["V1"], 1200 * F, 12 * F, 1200 * F, patch={"V1": v2})["placed"][0]["item"]
        e.set_compositing(light, {"scale": 0.5})
        c.expect(any(s["state"] == "rendered" and s["from"] // F <= 300 and s["to"] // F >= 340 for s in e.render_bar(seq)["stretches"]),
                 "a clip with a look of its own elsewhere (a layer of its own) leaves 300 rendered")
        e.delete_renders(seq, 450 * F, 800 * F)
        e.set_preference("renders.background", True)
        t0 = time.time()
        while time.time() - t0 < 10 and len([j for j in background_jobs() if j.state in ("queued", "rendering", "held")]) < 2:
            time.sleep(0.05)
        live_jobs = [j for j in background_jobs() if j.state in ("queued", "rendering", "held")]
        c.expect(len(live_jobs) == 2, f"two more stretches: both queued ({[(j.id, j.state) for j in live_jobs]}; bar {[(s['from'] // F, s['to'] // F, s['state']) for s in e.render_bar(seq)['stretches']]})")
        # A light stretch nothing has rendered, played or wanted: only asking renders it.
        rt = e.render_timeline(seq, 1200 * F, 1201 * F)
        asked = rt["jobs"]
        c.expect(asked, f"a render asked for queued ({rt})")
        t0 = time.time()
        order = []
        while time.time() - t0 < 120:
            st = {j.id: j.state for j in e.status().renders}
            running = [i for i, v in st.items() if v in ("rendering", "held")]
            if running and (not order or order[-1] != running[0]):
                order.append(running[0])
            if all(st.get(i) in ("done", "failed", "cancelled") for i in asked):
                break
            time.sleep(0.02)
        bg_ids = [j.id for j in live_jobs]
        after_bg = [i for i in order if i in asked]
        c.expect(after_bg and all(not (i in bg_ids and order.index(i) > order.index(after_bg[0])) for i in order[:order.index(after_bg[0])]) and len([i for i in order[:order.index(after_bg[0])] if i in bg_ids]) <= 1,
                 f"a render asked for goes ahead of those background rendering queued (the order they ran: {order}, asked {asked}, background {bg_ids})")
        e.lift([v2], 1200 * F, 1212 * F)  # the shell part's in to out as it was
        waiting = [j.id for j in background_jobs() if j.state == "queued"]
        if waiting:
            for it in third:
                e.set_compositing(it, {"effects": [{"effect": "blur", "radius": 4}]})
            t0 = time.time()
            while time.time() - t0 < 10 and not all({j.id: j.state for j in e.status().renders}.get(i) == "cancelled" for i in waiting):
                time.sleep(0.1)
            st = {j.id: j.state for j in e.status().renders}
            c.expect(all(st.get(i) == "cancelled" for i in waiting), f"an edit to a stretch waiting its turn takes its render back ({[(i, st.get(i)) for i in waiting]})")
        e.set_preference("renders.background", False)
        time.sleep(0.5)
        st = [j.state for j in background_jobs()]
        c.expect("queued" not in st, f"background rendering off: none waiting ({st})")
        wait_jobs([j.id for j in background_jobs()])
        # Background rendering at it, turned off, then asked for: the asked-for render
        # takes that job on (off used to take it back, and the asking skipped it as busy).
        e.delete_renders(seq, 290 * F, 350 * F)
        e.seek_frame(310)  # nearest the playhead: rendered first
        e.set_preference("renders.background", True)
        t0 = time.time()
        going = []
        while time.time() - t0 < 30 and not going:
            at_300 = any(s["state"] == "rendering" and s["from"] // F <= 300 and s["to"] // F >= 340 for s in e.render_bar(seq)["stretches"])
            going = [j.id for j in background_jobs() if j.state in ("rendering", "held")] if at_300 else []
            time.sleep(0.05)
        e.set_preference("renders.background", False)
        rt = e.render_timeline(seq, 290 * F, 350 * F)
        done = wait_jobs(rt["jobs"])
        bar_now = [(s["from"] // F, s["to"] // F, s["state"]) for s in e.render_bar(seq)["stretches"]]
        c.expect(going and done and all(j.state == "done" for j in done.values()) and any(st == "rendered" and f <= 300 and t >= 340 for f, t, st in bar_now),
                 f"background rendering turned off mid-render, then a render asked for: rendered all the same (background {going}, asked {rt}, bar {bar_now})")
        wait_jobs([j.id for j in background_jobs()])
        e.delete_renders(seq)
        e.set_preference("renders.background", False)
        if delay_was is None:  # as it was: unset, or the value it had
            e.set_preference("renders.background_delay", remove=True)
        else:
            e.set_preference("renders.background_delay", delay_was)
        _ = first

        print("== the shell")
        from PySide6 import QtCore, QtWidgets
        from editbrain_shell import actions as A
        from editbrain_shell import layout as L
        from editbrain_shell.__main__ import dark
        from editbrain_shell.shell import Shell
        from m7_shell_check import LAYOUT

        app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
        dark(app)

        def settle(secs=0.3):
            t0 = time.perf_counter()
            while time.perf_counter() - t0 < secs:
                app.processEvents()
                time.sleep(0.005)

        saved = e.preferences("shell.")
        saved_tl = e.preferences("timeline.")
        e.set_preference("renders.background", False)  # only what the shell asks for, here
        e.set_preference(LAYOUT, L.default())
        e.set_monitor("record")
        e.play_sequence(seq, size=CANVAS)
        e.pause()
        sh = Shell(e)
        try:
            settle(1.0)
            host = next(h for h in sh.widgets.values() if h.panel["kind"] == "timeline" and h.instance is not None)
            tl, here = host.instance, host.panel
            seq_menu = next(q.menu() for q in sh.windows[0].menuBar().actions() if q.text() == "Se&quence")
            render = next(q.menu() for q in seq_menu.actions() if q.menu() is not None and q.text() == "Render")
            names = [q.data() for q in render.actions() if not q.isSeparator()]
            c.expect(names == ["timeline.render_in_out", "timeline.render_needed", "timeline.render_items", "timeline.make_sub_master", "timeline.delete_renders_in_out", "timeline.keep_renders",
                               "timeline.background_renders", "renders.cache", "renders.delete_unused"]
                     and "timeline.show_render_bar" in [n for g, entries in tl.menu_groups if g == "Show" for n, _t in (x for x in entries if x)],
                     f"Sequence ▸ Render: in to out, what needs it, the chosen, a sub-master, delete, keep, background rendering, the cache; the bar in Timeline ▸ Show ({names})")
            e.set_marks(seq, mark_in=99 * F, mark_out=199 * F)
            settle(0.3)
            A.run(A.Context(sh, here), "timeline.render_in_out")
            settle(0.2)
            jobs = [j.id for j in e.status().renders if j.timeline and j.state in ("queued", "rendering", "held")]
            c.expect(len(jobs) == 2 and any(st["state"] in ("queued", "rendering") for st in tl.render_stretches), f"Render in to out from the timeline: two stretches queued, striped on the bar ({len(jobs)}, {tl.render_stretches})")
            wait_jobs(jobs)
            t0 = time.time()
            while time.time() - t0 < 10 and not any(st["state"] == "rendered" for st in tl.render_stretches):
                settle(0.1)
            got = [(st["from"] // F, st["to"] // F, st["state"]) for st in tl.render_stretches]
            c.expect((99, 199, "rendered") in got, f"the bar goes green when they are done, without asking ({got})")
            tl.canvas.update()
            settle(0.2)
            hits = getattr(tl.canvas, "render_hits", [])
            c.expect(hits and hits[0][1]["state"] == "rendered", f"drawn along the ruler's foot ({[(round(r.x()), round(r.width()), st['state']) for r, st in hits]})")
            tip = tl.canvas.render_tip(hits[0][0].center().toPoint()) if hits else ""
            c.expect(tip and "Rendered" in tip, f"its tip says what it is ({tip!r})")
            menu = tl.canvas.ruler_menu(120 * F)
            texts = [a.text() for a in menu.q.actions()]
            sub = next((a.menu() for a in menu.q.actions() if a.text() == "Render"), None)
            inner = [a.text().split("\t")[0] for a in sub.actions()] if sub else []
            c.expect("Render" in texts and "Delete renders here" in inner and "Render in to out" in inner and "Background rendering" in inner, f"the ruler's right-click has Render ({inner})")
            A.run(A.Context(sh, here), "timeline.show_render_bar")
            settle(0.4)
            c.expect(not tl.render_bar_shown and not tl.render_stretches, "Show the render bar off: none drawn")
            A.run(A.Context(sh, here), "timeline.show_render_bar")
            settle(0.4)
            from editbrain_shell import renders_cache as RC
            w = RC.open_window(sh)
            settle(0.3)
            c.expect(w.isVisible() and w.table.topLevelItemCount() >= 1 and "of" in w.head.text(), f"the render cache's page: its size and each sequence's claim ({w.table.topLevelItemCount()} rows, {w.head.text()[:80]!r})")
            w.close()
            A.run(A.Context(sh, here), "timeline.delete_renders_in_out")
            settle(0.3)
            c.expect(not any(st["state"] == "rendered" for st in tl.render_stretches), f"Delete renders in to out: none rendered ({tl.render_stretches})")
        finally:
            sh.quit()
            for k, v in saved.items():
                e.set_preference(k, v)
            if LAYOUT not in saved:
                e.set_preference(LAYOUT, remove=True)
            if "timeline.render_bar" not in saved_tl:
                e.set_preference("timeline.render_bar", remove=True)
            e.set_preference("renders.background", remove=True)
            _ = QtCore
    finally:
        try:
            e.set_output(takeover=takeover_was)
        except Exception:  # noqa: BLE001
            pass
        try:
            e.set_proxy(mode="auto")
        except Exception:  # noqa: BLE001
            pass
        # None of its renders left going for the checks after it, and background
        # rendering as it found it (off for the checks: all_checks.sh).
        e.close_project()
        for j in e.status().renders:
            if j.timeline and j.state in ("queued", "rendering", "held"):
                try:
                    e.cancel_render(j.id)
                except Exception:  # noqa: BLE001  (finished meanwhile)
                    pass
        t0 = time.time()
        while time.time() - t0 < 30 and any(j.timeline and j.state in ("queued", "rendering", "held") for j in e.status().renders):
            time.sleep(0.2)
        e.clear_rendered()
        if background_was is None:
            e.set_preference("renders.background", remove=True)
        else:
            e.set_preference("renders.background", background_was)
    for f in c.failures:
        print(f"FAIL: {f}")
    print(f"Renders check: {'FAIL' if c.failures else 'PASS'}")
    sys.exit(1 if c.failures else 0)


if __name__ == "__main__":
    main()
