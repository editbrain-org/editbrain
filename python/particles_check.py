"""Particle clips (item 8, step 3: docs/tracking-particles-spec.md).

    .venv/bin/python python/particles_check.py --dir /tmp/particles

- Bin ▸ New ▸ Particles… (Snow): a particle clip in the bin, its document on it, cut in
  at the record playhead above the cut (one undo step), the Particles panel opened on it.
- The engine draws it over the cut: the picture under the playhead brighter in many
  small places (snow), the same when drawn again.
- The panel: another look (sparks) changes it, its place kept; Change seed throws
  them again (another picture); a point placed moves them.
- A tracked point (a track on the shot's clip): From ▸ A tracked point binds it, the
  particle clip's frames mapped to the shot's file frames as the cut has them; the
  sparks then come off the tracked point's place.
- Fire on this frame: a burst on the particle clip's frame under the playhead.
- Performing (step 5): Record what I move, play over the sparks, move the direction
  twice: when play stops the take is on the clip (its keys at the frames moved, one undo
  step); a second take moving only the size leaves the direction's keys as they were;
  undo takes the second take back; a lane drawn while stopped is kept.
- Simulated (step 6): Kind ▸ Simulated with a floor: the particles carried from frame
  to frame, none drawn below the floor, the same picture drawn again.
- Bake to media (step 8): as DNxHR, two files (the picture and its matte), every frame,
  the recipe beside; as ProRes 4444, one file with its alpha, in the bin "Baked" with the
  recipe on its clip, and in the cut in the particle clip's place, looking as it did.
- Sprites and the library (step 9): Sprite ▸ Snowflakes draws them as pictures (another
  picture); a clip's frames become a sprite; Save as a look… keeps it, listed as mine,
  choosing it gives the clip its settings; deleted, it goes.
- Sound (step 4): over a made clip with a beat every half second, a Burst particle clip;
  Listen works out the sound under it as heard (the beats found every 12 frames) and
  keeps it on the clip; the picture on a beat differs from the one between, the same
  each time it is drawn.
"""

import argparse
import os
import subprocess
import sys
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
from check_media import fresh_library  # noqa: E402
from editbrain.client import Engine, test_media  # noqa: E402
from m7_shell_check import LAYOUT, Check, cut  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--socket")
    a = ap.parse_args()
    os.makedirs(a.dir, exist_ok=True)
    from PySide6 import QtWidgets

    from editbrain_shell import actions as A
    from editbrain_shell import layout as L
    from editbrain_shell import particles as P
    from editbrain_shell import tracking_monitor as TR
    from editbrain_shell.__main__ import dark
    from editbrain_shell.shell import Shell
    c = Check()
    e = Engine(a.socket)
    seq, shot_clip = cut(e, a.dir)
    saved = e.preferences(LAYOUT)
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    dark(app)

    def settle(secs=0.3):
        t0 = time.perf_counter()
        while time.perf_counter() - t0 < secs:
            app.processEvents()
            time.sleep(0.005)

    def until(test, secs=10):
        t0 = time.perf_counter()
        while time.perf_counter() - t0 < secs:
            app.processEvents()
            if test():
                return True
            time.sleep(0.02)
        return False

    def picture():
        m = next(m for m in e.status().monitors if m.monitor == 1)
        w, h = m.canvas_width or 1920, m.canvas_height or 1080
        return np.frombuffer(e.read_pixels(0, 0, w, h, originals=True), np.float32).reshape(h, w, 4)[..., :3]

    sh = None
    try:
        e.set_preference(LAYOUT, L.default())
        sh = Shell(e)
        settle(1.0)
        e.set_monitor("record")
        e.play_sequence(seq)
        e.pause()
        e.seek_frame(30)
        settle(0.5)
        before = picture()
        ctx = A.Context(sh, None)

        print("== Bin ▸ New ▸ Particles…")
        sh.answers = ["Snow"]
        version = e.project()["version"]
        clip = A.ACTIONS["particles.new"].fn(ctx)
        settle(0.8)
        o = next(iter(e.objects(ids=[clip])))
        doc = o["props"].get(P.PROP) or {}
        items = [it for t in e.timeline(seq)["tracks"] for it in t.get("items") or [] if it["source"].get("Clip", {}).get("clip") == clip]
        c.expect(doc.get("look") == "snow" and items and e.project()["undo"] == "New particles Snow", f"a snow particle clip, cut in at the record playhead, one undo step ({len(items)} items, {e.project()['undo']!r}, version +{e.project()['version'] - version})")
        host = sh.widgets.get("particles")
        p = host.instance if host is not None else None
        until(lambda: p is not None and p.clip == clip, 5)
        c.expect(p is not None and p.clip == clip and p.look.currentData() == "snow", "the Particles panel opened on it")

        print("== drawn over the cut")
        settle(0.5)
        e.seek_frame(31)
        e.seek_frame(30)
        settle(0.5)
        snow = picture()
        brighter = int(((snow - before).max(axis=2) > 0.15).sum())
        again = picture()
        c.expect(brighter > 200, f"the picture under the playhead brighter in many small places ({brighter} pixels)")
        c.expect(np.abs(again - snow).max() < 1e-4, "the same drawn again")

        print("== the panel")
        p.look.setCurrentIndex(p.look.findData("sparks"))
        settle(0.2)
        doc = next(iter(e.objects(ids=[clip])))["props"][P.PROP]
        c.expect(doc["look"] == "sparks" and doc["emitter"]["kind"] == "point", f"another look: sparks ({doc['look']}, from {doc['emitter']['kind']})")
        seed = doc.get("seed", 1)
        # Sparks start with none: looked at half a second in.
        e.seek_frame(43)
        e.seek_frame(42)
        settle(0.4)
        under = picture()
        e.seek_frame(30)
        settle(0.2)
        e.seek_frame(42)
        settle(0.4)
        one = picture()
        p.seed_button.click()
        settle(0.3)
        e.seek_frame(43)
        e.seek_frame(42)
        settle(0.4)
        two = picture()
        doc = next(iter(e.objects(ids=[clip])))["props"][P.PROP]
        c.expect(doc["seed"] == seed + 1 and np.abs(two - one).max() > 0.2, f"Change seed throws them again: another picture (seed {seed} -> {doc['seed']}, difference {np.abs(two - one).max():.3f})")
        p.px.setValue(20)
        settle(0.3)
        doc = next(iter(e.objects(ids=[clip])))["props"][P.PROP]
        c.expect(abs(doc["emitter"]["x"] - 0.2) < 1e-6, f"a point placed moves them ({doc['emitter']})")

        print("== a tracked point")
        e.seek_frame(30)
        settle(0.3)
        sh_ = TR.shot(e, "record")
        pid = e.start_pass("constant", shot_clip, 0, sh_["last"] + 200, name="Wheel", params={"x": 0.8, "y": 0.3})
        t0 = time.time()
        while time.time() - t0 < 20 and next(x for x in e.passes() if x["id"] == pid)["state"] in ("running", "held"):
            time.sleep(0.05)
        p.seen = None
        until(lambda: p.track_box.count() and p.track_box.itemData(0), 5)
        p.source.setCurrentIndex(p.source.findData("track"))
        settle(0.3)
        doc = next(iter(e.objects(ids=[clip])))["props"][P.PROP]
        em = doc["emitter"]
        it = items[0]
        mon = next(m for m in e.status().monitors if m.monitor == 1)
        ff = (1 / mon.rate_num) * mon.rate_den * 705600000
        pframe = round((30 * ff - it["start"] + it["source_in"]) / ff)
        c.expect(em.get("kind") == "track" and em.get("track") and em.get("map") and abs(em["map"][0] + em["map"][1] * pframe - sh_["frame"]) < 0.51,
                 f"From ▸ A tracked point: bound, the clip's frame {pframe} the shot's file frame {sh_['frame']} ({em.get('map')})")
        e.seek_frame(41)
        e.seek_frame(42)
        settle(0.5)
        pic = picture()
        e.set_property(clip, P.PROP, dict(doc, opacity=0.0))
        settle(0.3)
        e.seek_frame(41)
        e.seek_frame(42)
        settle(0.5)
        bare = picture()
        e.set_property(clip, P.PROP, doc)
        lit = (pic - bare).max(axis=2) > 0.15
        ys, xs = np.nonzero(lit)
        h, w = lit.shape
        cx, cy = (xs.mean() / w, ys.mean() / h) if len(xs) else (0, 0)
        c.expect(len(xs) > 30 and abs(cx - 0.8) < 0.15 and abs(cy - 0.3) < 0.2, f"the sparks come off the tracked point ({len(xs)} pixels about {cx:.2f}, {cy:.2f})")

        print("== Fire on this frame")
        p.burst_button.click()
        settle(0.2)
        doc = next(iter(e.objects(ids=[clip])))["props"][P.PROP]
        c.expect(any(b[0] == pframe + 12 for b in doc.get("bursts") or []), f"a burst on the frame under the playhead ({doc.get('bursts')}, {pframe + 12})")

        print("== performing")
        e.set_monitor("record")
        e.play_sequence(seq)
        e.pause()
        e.seek_frame(32)
        p.seen = None
        until(lambda: p.clip == clip and p.item is not None, 5)
        p.arm.setChecked(True)
        e.play()
        until(lambda: p.perf_frame is not None and p.perf_frame > 2, 5)
        f1 = p.perf_frame
        p.fields["direction"].setValue(180)
        until(lambda: p.perf_frame is not None and p.perf_frame > f1 + 4, 5)
        p.fields["direction"].setValue(45)
        settle(0.2)
        e.pause()
        until(lambda: not p.take and p.was_playing is False, 5)
        settle(0.3)
        doc = next(iter(e.objects(ids=[clip])))["props"][P.PROP]
        dk = (doc.get("keys") or {}).get("direction") or []
        c.expect(len(dk) >= 2 and {k["v"] for k in dk} >= {180.0, 45.0} and e.project()["undo"] == "set editbrain.particles",
                 f"a take: the direction's moves kept at their frames, one undo step ({dk})")
        e.seek_frame(32)
        settle(0.3)
        e.play()
        until(lambda: p.perf_frame is not None and p.perf_frame > 2, 5)
        p.fields["size"].setValue(0.02)
        settle(0.3)
        e.pause()
        until(lambda: not p.take and p.was_playing is False, 5)
        settle(0.3)
        doc = next(iter(e.objects(ids=[clip])))["props"][P.PROP]
        c.expect((doc.get("keys") or {}).get("direction") == dk and (doc.get("keys") or {}).get("size"), "a second take moving only the size: the direction's keys as they were")
        e.undo()
        doc = next(iter(e.objects(ids=[clip])))["props"][P.PROP]
        c.expect(not (doc.get("keys") or {}).get("size") and (doc.get("keys") or {}).get("direction") == dk, "undo takes the second take back")
        p.arm.setChecked(False)
        p.seen = None
        until(lambda: p.doc is not None and not (p.doc.get("keys") or {}).get("size"), 5)
        p.set_lane("gravity", {0: 2.0, 24: -1.0})
        doc = next(iter(e.objects(ids=[clip])))["props"][P.PROP]
        c.expect([k["v"] for k in (doc.get("keys") or {}).get("gravity") or []] == [2.0, -1.0] and "gravity" in p.lanes.names(), "a lane drawn while stopped is kept, and shown")

        print("== simulated")
        p.kind.set_value("sim")
        p.changed("kind")
        p.fields["gravity"].setValue(2.0)
        p.fields["direction"].setValue(90)
        p.floor_on.setChecked(True)
        p.floor_at.setValue(70)
        settle(0.3)
        doc = next(iter(e.objects(ids=[clip])))["props"][P.PROP]
        c.expect((doc.get("sim") or {}).get("floor") == 0.7, f"Kind ▸ Simulated with a floor ({doc.get('sim')})")
        e.set_property(clip, P.PROP, dict(doc, keys={}, opacity=1.0))
        e.seek_frame(31)
        e.seek_frame(80)
        settle(0.6)
        simp = picture()
        e.set_property(clip, P.PROP, dict(doc, keys={}, opacity=0.0))
        e.seek_frame(81)
        e.seek_frame(80)
        settle(0.6)
        bare2 = picture()
        lit = (simp - bare2).max(axis=2) > 0.15
        ys, _ = np.nonzero(lit)
        h = lit.shape[0]
        c.expect(len(ys) > 30 and ys.max() / h <= 0.72, f"carried from frame to frame: none drawn below the floor ({len(ys)} pixels, lowest at {ys.max() / h if len(ys) else 0:.2f})")
        e.set_property(clip, P.PROP, dict(doc, keys={}, opacity=1.0))
        e.seek_frame(81)
        e.seek_frame(80)
        settle(0.6)
        c.expect(np.abs(picture() - simp).max() < 1e-4, "the same drawn again")
        e.set_property(clip, P.PROP, doc)

        print("== bake to media")
        e.set_monitor("record")
        e.play_sequence(seq)
        e.pause()
        e.seek_frame(42)
        p.seen = None
        until(lambda: p.clip == clip and p.item is not None, 5)
        doc = next(iter(e.objects(ids=[clip])))["props"][P.PROP]
        nframes = int(doc.get("frames") or 240)
        bake_dir = os.path.join(a.dir, "baked")
        out = p.bake_now(form="dnxhr", folder=bake_dir)

        def probe(path, what):
            return subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-count_frames", "-show_entries", f"stream={what}", "-of", "csv=p=0", path],
                                  capture_output=True, text=True).stdout.strip()
        c.expect(out and os.path.exists(out["picture"]) and os.path.exists(out["matte"]) and probe(out["picture"], "codec_name,nb_read_frames") == f"dnxhd,{nframes}"
                 and probe(out["matte"], "codec_name,nb_read_frames") == f"dnxhd,{nframes}", f"DNxHR: the picture and its matte, every frame ({out and probe(out['picture'], 'codec_name,nb_read_frames')})")
        import json as _json
        rec_ = _json.load(open(out["recipe"], encoding="utf-8")) if out and os.path.exists(out.get("recipe", "")) else {}
        c.expect(rec_.get("particles", {}).get("look") == doc.get("look") and rec_.get("baked", {}).get("form") == "dnxhr", "its recipe beside it")
        e.seek_frame(43)
        e.seek_frame(42)
        settle(0.5)
        live = picture()
        out2 = p.bake_now(form="prores", folder=bake_dir)
        settle(0.5)
        c.expect(out2 and probe(out2["picture"], "codec_name,pix_fmt").startswith("prores,yuva444p"), f"ProRes 4444 with its alpha ({out2 and probe(out2['picture'], 'codec_name,pix_fmt')})")
        bclip = (out2 or {}).get("clip")
        bprops = next(iter(e.objects(ids=[bclip])))["props"] if bclip else {}
        bin_ok = any((o.get("props") or {}).get("editbrain.name") == "Baked" and bclip in ((o.get("props") or {}).get("editbrain.contents") or []) for o in e.project()["objects"])
        c.expect(bclip and bprops.get("bake.recipe", {}).get("look") == doc.get("look") and bin_ok, "in the bin Baked, the recipe on its clip")
        played = [x["source"].get("Clip", {}).get("clip") for t in e.timeline(seq)["tracks"] for x in t.get("items") or [] if x["start"] == items[0]["start"]]
        c.expect(bclip in played and clip not in played, "in the cut in the particle clip's place")
        e.seek_frame(43)
        e.seek_frame(42)
        settle(0.8)
        after = picture()
        diff = float(np.abs(after - live).mean())
        c.expect(diff < 0.01, f"looking as it did (mean difference {diff:.4f})")
        e.undo()
        settle(0.3)

        print("== sprites and the library")
        e.seek_frame(43)
        e.seek_frame(42)
        settle(0.5)
        dots = picture()
        p.seen = None
        until(lambda: p.clip == clip and p.item is not None, 5)
        p.sprite.setCurrentIndex(p.sprite.findData("flake"))
        p.changed("sprite")
        settle(0.3)
        doc = next(iter(e.objects(ids=[clip])))["props"][P.PROP]
        e.seek_frame(43)
        e.seek_frame(42)
        settle(0.6)
        flakes = picture()
        c.expect((doc.get("sprite") or {}).get("kind") == "flake" and np.abs(flakes - dots).max() > 0.2, f"Sprite ▸ Snowflakes: drawn as pictures ({doc.get('sprite')})")
        spr = e.set_particles_sprite(clip, "clip", path=e.clip_picture(shot_clip)[0])["sprite"]
        frames, fps = spr.get("frames") or [], spr.get("fps") or 0
        c.expect(len(frames) >= 24 and all(os.path.exists(f) for f in frames) and fps > 20, f"a clip's frames become a sprite ({len(frames)} frames at {fps:.2f})")
        e.set_particles_sprite(clip, "flake")
        p.load()
        name = f"Check look {os.getpid()}"
        path = p.save_look(name)
        c.expect(path and os.path.exists(path) and p.look.findData(f"mine:{name}") >= 0, f"Save as a look…: kept, listed as mine ({path})")
        p.look.setCurrentIndex(p.look.findData("snow"))
        settle(0.2)
        p.look.setCurrentIndex(p.look.findData(f"mine:{name}"))
        settle(0.3)
        doc = next(iter(e.objects(ids=[clip])))["props"][P.PROP]
        c.expect(doc.get("look") == f"mine:{name}" and (doc.get("sprite") or {}).get("kind") == "flake", "choosing it gives the clip its settings")
        sh.answers = [None]
        kept_ = p.delete_look(name)
        c.expect(kept_ is False and os.path.exists(path), "deleting a look asks first (its file can't be brought back): canceled, it stays")
        sh.answers = ["delete"]
        p.delete_look(name)
        c.expect(not os.path.exists(path) and p.look.findData(f"mine:{name}") < 0, "deleted, it goes")

        print("== moved by sound")
        beats_mov = os.path.join(a.dir, "beats.mov")
        subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-f", "lavfi", "-i", "color=c=0x202020:s=640x360:r=24:d=4",
                        "-f", "lavfi", "-i", "aevalsrc='if(lt(mod(t,0.5),0.08),0.8*sin(2*PI*60*t),0)+0.05*sin(2*PI*3000*t)':s=48000:d=4",
                        "-c:v", "prores_ks", "-profile:v", "1", "-c:a", "pcm_s24le", "-shortest", beats_mov], check=True)
        lib = fresh_library(test_media("particles-check"))
        job = e.ingest(lib, [beats_mov])[0]["job"]
        t0 = time.time()
        j = None
        while time.time() - t0 < 120:
            j = next((x for x in e.status().ingest if x.library == lib and x.job == job), None)
            if j and j.state in ("done", "rejected", "failed"):
                break
            time.sleep(0.2)
        beat_clip = e.add_clip("beats", f"{lib}#{j.media}")
        bseq = e.add_sequence("beats", (24, 1))
        e.add_track(bseq, "video", "V1")
        e.add_track(bseq, "audio", "A1")
        e.edit_source("overwrite", bseq, beat_clip, ["V1", "A1"], 0, 96 * 29400000, 0)
        e.set_monitor("record")
        e.play_sequence(bseq)
        e.pause()
        e.seek_frame(0)
        settle(0.5)
        sh.answers = ["Burst (music)"]
        burst = A.ACTIONS["particles.new"].fn(ctx)
        settle(0.8)
        p.seen = None
        until(lambda: p.clip == burst and p.item is not None, 5)
        snd = p.listen_now()
        rows = (snd or {}).get("frames") or []
        beat_frames = [f for f, r in enumerate(rows) if r[4] >= 0.999]
        c.expect(len(beat_frames) >= 6 and all(b - a == 12 for a, b in zip(beat_frames, beat_frames[1:])),
                 f"Listen: the beats found every 12 frames ({beat_frames})")
        doc = next(iter(e.objects(ids=[burst])))["props"][P.PROP]
        c.expect(len((doc.get("sound") or {}).get("frames") or []) == len(rows), "kept on the clip")
        e.seek_frame(25)
        settle(0.5)
        on = picture()
        e.seek_frame(35)
        settle(0.5)
        off = picture()
        e.seek_frame(25)
        settle(0.5)
        on2 = picture()
        c.expect(np.abs(on - off).max() > 0.2 and np.abs(on - on2).max() < 1e-4, f"on a beat it differs from between ({np.abs(on - off).max():.2f}), the same each time")
    finally:
        if sh is not None:
            try:
                sh.quit()
            except Exception:  # noqa: BLE001
                pass
        if saved.get(LAYOUT) is not None:
            e.set_preference(LAYOUT, saved[LAYOUT])
    print(f"Particles check: {'PASS' if not c.failures else 'FAIL'}")
    sys.exit(1 if c.failures else 0)


if __name__ == "__main__":
    main()
