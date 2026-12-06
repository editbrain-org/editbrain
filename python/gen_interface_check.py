"""Making shots by hand, and editing waiting while one is made here (Generate).

    .venv/bin/python python/gen_interface_check.py --dir /tmp/gen-interface

With cards stood in for and a stand-in ComfyUI (gen_stand_ins.py, where the suite told the
engine's worker to ask), so any machine runs it:
- What a machine may make itself (editbrain_gen/spec.py):
  an 11 GB card nothing, saying why; a 12 GB card nothing at the 16 GB default,
  saying Settings can lower it, and Wan 2.2 and SDXL once Settings says 12; a 16 GB card
  Wan and SDXL; 24 GB with 32 GB of memory the same, saying LTX-2.3 needs 64; 24 GB with
  64 GB all four; a card older than Turing nothing.
- The Generate menu: Shot…, Still…, Shot from this frame…, Make it again, Stop making.
  The Make box on a card under the floor: Make grayed, the reason said; on one that
  qualifies: its workflows, what it is for, what the model makes, about how long, where
  it comes in, and that editing waits.
- A make here (the engine's Generate, asked by the Make box): while it runs, a bar over every window says what is made, the
  monitors and the timeline take nothing, Play is refused saying why, and playing
  started straight at the engine is stopped again; the shot comes into the Generated
  bin; ComfyUI is stopped before editing goes on again; then the bar goes and Play works.
- Stop making: the make ends, ComfyUI stops, editing goes on; Show jobs says it failed,
  and why, with Try again.
- Set up ComfyUI: on a 24 GB card the video models ticked and SDXL not, Install
  saying its size; on an 11 GB card what stands in the way said and Install grayed; run,
  it installs, fetches the models and makes a test shot with editing waiting, ComfyUI
  stopped after. Settings ▸ Generative AI has the floor, This machine, ComfyUI and
  Services elsewhere.
- Made through the Make box with Cut it in: its job Ready, the shot cut in on V2 at the
  playhead; its recipe kept on the clip; its right-click has Make again, Edit prompt and
  Show what made it, another clip's not.
"""

import argparse
import os
import subprocess
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
os.environ["EDITBRAIN_CHECK"] = "1"
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
from check_media import key_label  # noqa: E402
from editbrain.client import Engine  # noqa: E402
from gen_stand_ins import comfy as stand_in  # noqa: E402
from m7_shell_check import Check, cut  # noqa: E402

TURING = 7.5


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--socket")
    a = ap.parse_args()
    os.makedirs(a.dir, exist_ok=True)
    from PySide6 import QtWidgets
    from editbrain_gen import local as GL
    from editbrain_gen import setup as SU
    from editbrain_gen import spec as SP
    from editbrain_shell import actions as A
    from editbrain_shell import generate_ui as GU
    from editbrain_shell import layout as L
    from editbrain_shell.__main__ import dark
    from editbrain_shell.shell import LAYOUT, Shell

    c = Check()
    e = Engine(a.socket)
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    dark(app)

    def settle(secs=0.3):
        t0 = time.perf_counter()
        while time.perf_counter() - t0 < secs:
            app.processEvents()
            time.sleep(0.005)

    def until(test, secs=10.0):
        t0 = time.perf_counter()
        while time.perf_counter() - t0 < secs:
            app.processEvents()
            v = test()
            if v:
                return v
            time.sleep(0.02)
        return None

    def card(gb, compute=TURING):
        return {"name": f"GPU {gb}", "gb": gb, "compute": compute}

    print("== what a machine may make itself")
    MAKING = "gen.making"
    e.set_preference(SP.FLOOR_PREF, remove=True)
    r = SP.allowed(None, card(11), 64)
    c.expect(not r["ok"] and "11 GB, under the 16 GB" in r["why"] and "lower it" not in r["why"], f"11 GB: nothing ({r['why']})")
    r = SP.allowed(None, card(12), 64)
    c.expect(not r["ok"] and "lower it to 12 GB" in r["why"], f"12 GB at the 16 GB default: nothing, Settings named ({r['why']})")
    r = SP.allowed(12, card(12), 64)
    c.expect(r["ok"] and r["workflows"] == ["wan22_5b", "sdxl_still"], f"12 GB with Settings at 12: Wan and SDXL ({r['workflows']})")
    e.set_preference(SP.FLOOR_PREF, 12)
    floors = [e.generators(fresh=True)["local"]["floor"]]
    e.set_preference(SP.FLOOR_PREF, remove=True)
    floors.append(e.generators(fresh=True)["local"]["floor"])
    c.expect(floors == [12, 16], f"the engine gives its worker Settings' floor: 12 when set, else 16 ({floors})")
    r = SP.allowed(None, card(16), 64)
    c.expect(r["ok"] and r["workflows"] == ["wan22_5b", "sdxl_still"], f"16 GB: Wan and SDXL ({r['workflows']})")
    r = SP.allowed(None, card(24), 32)
    c.expect(r["ok"] and r["workflows"] == ["wan22_5b", "sdxl_still"] and "64 GB of memory" in r["why"], f"24 GB, 32 GB memory: Wan and SDXL, LTX needing 64 ({r['why']})")
    r = SP.allowed(None, card(24), 64)
    c.expect(r["ok"] and r["workflows"] == ["ltx23_t2v", "ltx23_i2v", "wan22_5b", "sdxl_still"], f"24 GB, 64 GB memory: all four ({r['workflows']})")
    r = SP.allowed(None, card(24, compute=6.1), 64)
    c.expect(not r["ok"] and "older" in r["why"], f"a card older than Turing: nothing ({r['why']})")

    # A stand-in ComfyUI, an "install" for it, and the machine said to qualify.
    clip = os.path.join(a.dir, "made.mp4")
    if not os.path.exists(clip):
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=s=832x480:r=24:d=2", "-c:v", "libx264", "-pix_fmt", "yuv420p", clip], check=True)
    # The suite's engine was told where the stand-in ComfyUI listens: its worker counts
    # the machine as one with a 24 GB card, and starts and stops no ComfyUI of its own.
    fake, srv = stand_in(clip)
    fake.on_stopped = lambda: bool(Engine(a.socket).preferences(MAKING).get(MAKING))  # was editing still waiting?
    real_stop = GL.stop
    stops = []
    sh = None
    try:
        e.cancel_generate()
        e.set_preference(MAKING, remove=True)
        e.set_preference(LAYOUT, L.default())
        seq, _clip = cut(e, a.dir)
        e.set_monitor("record")
        e.play_sequence(seq)
        e.pause()
        sh = Shell(e)
        settle(1.0)

        print("== the AI menu and the Make box")
        menu = next(q.menu() for q in sh.windows[0].menuBar().actions() if q.text() == "&AI")
        items = [q.text().split("\t")[0] for q in menu.actions() if q.text()]
        c.expect(items == ["Assistant", "Generate a shot…", "Generate a still…", "Generate a shot from this frame…", "Make it again (another seed)", "Stop making", "Show jobs",
                           "Dialogue", "AI in this production…", "Generative AI settings…", "Set up ComfyUI…"] and sh.key_text("gen.shot") == key_label("Ctrl+Alt+G"),
                 f"AI: {items}, Generate a shot… on {sh.key_text('gen.shot')}")
        gens = GU.generators(e, fresh=True)
        small = dict(SP.allowed(None, card(11), 64), models=[])
        box = GU.MakeBox(sh, "video", gens=dict(gens, local=small, services=[], models={}))
        c.expect(not box.make.isEnabled() and "under the 16 GB" in box.info.text(), f"on an 11 GB card: Make grayed, the reason said ({box.info.text()[:90]})")
        box.deleteLater()
        box = GU.MakeBox(sh, "video", gens=dict(gens, services=[], models={m["name"]: m for m in gens["local"]["models"]}))
        info = box.info.text()
        c.expect(box.make.isEnabled() and box.model.currentData() == "ltx23_t2v" and "For: " in info and "Model makes: " in info and "Takes about: " in info
                 and "Generated bin" in info and "editing waits" in info and box.make.text() == "Make (editing waits)",
                 f"on a 24 GB card: its workflows, what it makes, how long, where, and that editing waits ({[box.model.itemText(i) for i in range(box.model.count())]})")
        box.deleteLater()

        def stop():
            stops.append(bool(e.preferences(MAKING).get(MAKING)))  # was editing still waiting?
            return True
        GL.stop = stop  # Set up ComfyUI's test shot stops the ComfyUI it started

        print("== Set up ComfyUI and Settings ▸ Generative AI")
        from editbrain_shell import gen_setup as GSW
        from editbrain_shell import settings as ST
        plan = {"card": {"name": "GPU 24", "gb": 24, "compute": TURING}, "driver": 580, "install": None, "folder": os.path.join(a.dir, "fresh"),
                "free_gb": 500, "blockers": [], "torch": None}
        win = GSW.SetupWindow(sh, plan=plan, fits=SP.allowed(None, card(24), 64))
        ticked = [wf for wf, b in win.boxes.items() if b.isChecked()]
        c.expect(ticked == ["ltx23_t2v", "ltx23_i2v", "wan22_5b"] and not win.boxes["sdxl_still"].isChecked() and win.install.isEnabled()
                 and win.install.text().startswith("Install ") and win.total.text().startswith("Downloads "),
                 f"on a 24 GB card: the video models ticked, SDXL not, Install saying its size ({ticked}, {win.install.text()!r})")
        win.deleteLater()
        small_plan = dict(plan, card={"name": "GPU 11", "gb": 11, "compute": TURING}, blockers=["the GPU 11 has 11 GB, under the 16 GB local generation needs"])
        win = GSW.SetupWindow(sh, plan=small_plan, fits=SP.allowed(None, card(11), 64))
        c.expect(not win.install.isEnabled() and not win.blockers.isHidden() and "under the 16 GB" in win.blockers.text()
                 and not any(b.isEnabled() for b in win.boxes.values()), "on an 11 GB card: what stands in the way said, nothing to tick, Install grayed")
        win.deleteLater()
        steps, testing = [], []
        real_setup = (SU.install, SU.download, SU.test)
        SU.install = lambda folder, on_progress=None, **k: on_progress and on_progress("unpacking", 0.5)
        SU.download = lambda models, wf, on_progress=None: (on_progress and on_progress("model.safetensors", 5, 10)) or []
        SU.test = lambda folder, wf, port=8188: (testing.append(bool(e.preferences(MAKING).get(MAKING))), {"bytes": 1})[1]
        try:
            SU.run(plan, ["wan22_5b"], on_step=lambda name, frac: steps.append(name), engine=e)
        finally:
            SU.install, SU.download, SU.test = real_setup
        c.expect(any(x.startswith("installing ComfyUI") for x in steps) and any("Wan 2.2" in x for x in steps) and "a test shot (one second, not kept)" in steps
                 and testing == [True] and not e.preferences(MAKING).get(MAKING) and stops == [True],
                 f"setting up: installing, the models, a test shot with editing waiting, ComfyUI stopped after ({steps[-3:]}, {testing}, {stops})")
        stops.clear()
        GL.stop = real_stop
        rows = [r.title for r in ST.settings() if r.area == "Generative AI"]
        c.expect(rows == ["Local generation needs a card of at least", "This machine", "ComfyUI", "Services elsewhere", "Higgsfield key", "fal.ai key", "ElevenLabs key",
                         "Ask before footage goes to a service", "Spend on services, a month, at most", "Automatic masks: model", "Automatic masks: graphics memory",
                         "Automatic masks: installed"], f"Settings ▸ Generative AI ({rows})")

        print("== a make here: editing waits")

        def work():
            return GU.run(sh, {"workflow": "wan22_5b", "prompt": "a forest road in fog", "seconds": 2, "seed": None, "from_frame": False, "cut_in": True})

        def ended(job, secs=60):
            return until(lambda: (lambda j: j if j["state"] != "making" else None)(e.generate_jobs(job)[0]), secs) or e.generate_jobs(job)[0]
        e.set_monitor("record")
        e.seek_frame(200)
        fake.hold = True  # kept running while what waits is looked at
        said = []
        was = sh.say
        sh.say = lambda text: (said.append(text), was(text))
        t = work()
        bar = until(lambda: getattr(sh.windows[0], "generating_bar", None) if getattr(sh, "generating", None) else None, 10)
        c.expect(bar is not None and bar.isVisible() and "Gen_" in bar.text.text() and "editing is back when it's in" in bar.text.text(),
                 f"a bar says what is made ({bar.text.text() if bar else None!r})")
        held = [h.panel["kind"] for h in sh.widgets.values() if h.panel["kind"] in ("monitor", "timeline") and not h.isEnabled()]
        c.expect(sorted(set(held)) == ["monitor", "timeline"], f"the monitors and the timeline take nothing ({held})")
        A.run(A.Context(sh, sh.focused_panel()), "editbrain.play_stop")
        settle(0.3)
        c.expect(any("editing is back when it's in" in s for s in said) and not sh.playing, f"Play is refused, saying why ({said[-1:]})")
        e.set_monitor("record")
        e.play()
        stopped = until(lambda: not e.status().monitors[0].playing and not any(m.playing for m in e.status().monitors), 5)
        c.expect(stopped is not None, "playing started at the engine is stopped again")
        fake.hold = False
        job = ended(t)
        settle(0.8)
        names = [o["props"].get("editbrain.name", "") for o in e.objects(kinds=("editbrain.clip",))]
        c.expect(job["state"] == "made" and any(n.startswith("Gen_") for n in names) and not any("forest road" in n for n in names),
                 f"the shot is in the Generated bin, named by a shot id, never the prompt; its job Ready ({job['state']}: {job['error']})")
        v2 = next((tr for tr in e.timeline(seq)["tracks"] if tr.get("name") == "V2"), None)
        at = 200 * 705_600_000 * 1001 // 24000
        c.expect(v2 is not None and any(abs(it["start"] - at) < 705_600_000 // 24 for it in v2["items"]), f"and cut in at the playhead on V2 ({[it['start'] for it in (v2 or {}).get('items', [])]})")
        c.expect(fake.stopped == [True], f"ComfyUI stopped before editing goes on again ({fake.stopped})")
        until(lambda: not getattr(sh, "generating", None), 5)
        c.expect(not getattr(sh, "generating", None) and not bar.isVisible() and all(h.isEnabled() for h in sh.widgets.values()), "then the bar goes and everything takes clicks again")
        c.expect(any(s.startswith("Made in ") and "it's in the Generated bin; cut in at the playhead on V2" in s for s in said), f"and its end is said ({[s for s in said if s.startswith('Made')]})")
        said.clear()
        A.run(A.Context(sh, sh.focused_panel()), "editbrain.play_stop")
        settle(0.5)
        c.expect(not any("editing is back" in s for s in said), "and Play works")
        e.set_monitor("record")
        e.pause()

        print("== a made clip: its right-click, what made it, the jobs")
        made = next(o["id"] for o in e.objects(kinds=("editbrain.clip",)) if o["props"].get("gen.workflow"))
        s_ = GU.recipe_of(e, made)
        c.expect(s_["workflow"] == "wan22_5b" and s_["prompt"] == "a forest road in fog", f"its recipe kept on it ({s_})")
        from editbrain import registry
        from editbrain_shell import menus as MN
        shown = [en.action for en in registry.menu_entries.values() if en.place == "bin.row" and (en.when is None or en.when({"ids": [made]}))]
        other = [en.action for en in registry.menu_entries.values() if en.place == "bin.row" and en.action.startswith("gen.") and (en.when is None or en.when({"ids": [_clip]}))]
        c.expect(["gen.again_clip", "gen.edit_prompt", "gen.show_recipe"] == [x for x in shown if x.startswith("gen.")] and not other,
                 f"a made clip's right-click has Make again, Edit prompt and Show what made it; another clip's hasn't ({shown}, {other})")
        jb = GU.JobsBox(sh)
        c.expect(jb.table.item(0, 3).text().startswith("Ready") and jb.table.item(0, 2).text() == "free", f"Show jobs: it is Ready, free ({jb.table.item(0, 3).text()})")
        jb.deleteLater()

        print("== Stop making")
        fake.stopped.clear()
        fake.polls.clear()
        # Held running until stopped: done after three polls (1.5 s), it was sometimes in
        # before the click (Ready (2 s) in the suite and again alone).
        fake.hold = True
        t = work()
        until(lambda: getattr(sh, "generating", None), 10)
        sh.windows[0].generating_bar.stop.click()
        job = ended(t, 30)
        fake.hold = False
        until(lambda: not getattr(sh, "generating", None), 5)
        c.expect(job["state"] == "failed" and "canceled" in job["error"] and fake.stopped == [True] and not getattr(sh, "generating", None),
                 f"Stop making ends it, ComfyUI stops, editing goes on ({job['error']}, {fake.stopped})")
        jb = GU.JobsBox(sh)
        c.expect(jb.table.item(0, 3).text().startswith("Failed: ") and isinstance(jb.table.cellWidget(0, 4), QtWidgets.QPushButton),
                 f"Show jobs: Failed with why, and Try again ({jb.table.item(0, 3).text()})")
        jb.deleteLater()
    finally:
        GL.stop = real_stop
        fake.hold = False
        e.cancel_generate()
        e.set_preference(SP.FLOOR_PREF, remove=True)
        e.set_preference(MAKING, remove=True)
        if sh is not None:
            sh.quit()
            settle(0.3)
        srv.shutdown()
        srv.server_close()
    print(f"Generate interface check: {'FAIL' if c.failures else 'PASS'}")
    return 1 if c.failures else 0


if __name__ == "__main__":
    sys.exit(main())
