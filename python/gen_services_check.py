"""Shots made by a service elsewhere: the engine's Generate with its worker's vendor
adapter (editbrain_gen/services.py), and the Generate panel asking it.

    .venv/bin/python python/gen_services_check.py --dir /tmp/gen-services

With a stand-in server that answers as Higgsfield and fal.ai do (gen_stand_ins.py, from
their own docs), where the suite told the engine's worker to ask: it runs with no key and
no spending; the real services are tried with the user's own keys.
- What is asked of each model for the sequence: its nearest aspect, 1080p for an HD
  sequence, the shortest length it makes of at least the length asked, its own way of
  writing it (Higgsfield 3, fal "6s" or "3").
- The price asked first: Higgsfield's estimate, fal's unit price times the seconds.
- The monthly limit refuses a make that would pass it, with nothing sent; a price risen
  past the one agreed is refused too.
- Higgsfield: queued, in progress, completed with video.url; the shot comes into the
  Generated bin delivered at the sequence's size, keeping its service, model, prompt and
  cost; the month's spending goes up by it; editing doesn't wait meanwhile.
- fal.ai: queued then completed, the result fetched from response_url.
- Refused by moderation, or failing: said, not charged, nothing spent. A key not accepted:
  said as such, before anything is made. Stop while queued cancels it.
- The worker's stop is the job's it was meant for (gen_worker.Inbox, driven directly):
  given before the job's turn, the make is stopped before it starts; given after a job
  ended, the next one isn't stopped.
- The Make box offers a service's model once its key is kept, asks its price and says it
  on the button; Show jobs gives what it cost. Settings ▸ Generative AI has Services
  elsewhere and the monthly limit. The AI's services() quotes it.
"""

import argparse
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
os.environ["EDITBRAIN_CHECK"] = "1"
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
from editbrain.client import Engine  # noqa: E402
from gen_stand_ins import services as stand_in  # noqa: E402
from m7_shell_check import Check, cut  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--socket")
    a = ap.parse_args()
    os.makedirs(a.dir, exist_ok=True)
    from PySide6 import QtWidgets
    from editbrain_gen import services as SV
    from editbrain_shell import actions as A
    from editbrain_shell import generate_ui as GU
    from editbrain_shell.__main__ import dark
    from editbrain_shell.shell import Shell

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
            r = test()
            if r:
                return r
            time.sleep(0.02)
        return None

    print("== the worker's stop, the job's it was meant for")
    import gen_worker as GW
    inbox = GW.Inbox()
    inbox.given('{"op": "make", "n": 1}')
    inbox.given("stop")  # pressed as the make was given, before the worker took it
    first = inbox.take()
    c.expect(first == '{"op": "make", "n": 1}' and GW.STOP.is_set(), f"a stop given before its job's turn: the make stopped before it starts ({GW.STOP.is_set()})")
    inbox.given("stop")  # for the one that has ended, come late
    inbox.given('{"op": "make", "n": 2}')
    c.expect(inbox.take() == '{"op": "make", "n": 2}' and not GW.STOP.is_set(), f"a stop come after its job ended: the next job not stopped ({GW.STOP.is_set()})")
    inbox.given('{"op": "make", "n": 3}')
    inbox.take()
    inbox.given("stop")  # pressed while it runs
    c.expect(GW.STOP.is_set(), "a stop given while a job runs: that job stopped")
    inbox.given(None)
    c.expect(inbox.take() is None, "stdin ended: no more jobs")
    GW.STOP.clear()

    print("== what is asked of each model")
    hd, tall = (1920, 1080), (1080, 1920)
    b = SV.ask("hf_kling3_turbo", tall, 2.5, "x")
    c.expect(b == {"prompt": "x", "duration": 3, "aspect_ratio": "9:16", "resolution": "1080p"}, f"Higgsfield Kling for a tall HD sequence, 2.5 s: 3 s, 9:16, 1080p ({b})")
    b = SV.ask("fal_veo31", hd, 5, "x", seed=7)
    c.expect(b == {"prompt": "x", "generate_audio": True, "negative_prompt": SV.NO_MUSIC, "duration": "6s", "aspect_ratio": "16:9", "resolution": "1080p", "seed": 7},
             f"fal Veo 3.1, 5 s: \"6s\", its seed sent, sound but no music (in its negative prompt) ({b})")
    b = SV.ask("fal_kling3_pro", (1280, 720), 40, "x", sound="silent")
    c.expect(b == {"prompt": "x", "generate_audio": False, "duration": "15", "aspect_ratio": "16:9"}, f"fal Kling Pro, 40 s, silent: its longest, 15, no resolution field ({b})")

    print("== a price given in words (Seedance)")
    w25 = ("For 16:9 video without video input, your request costs roughly $0.2056 per second of generated video at 480p, $0.4622 at 720p, and $1.1372 at "
           "1080p. Each 1,000 video tokens costs $0.0214 at 480p or 720p and $0.0234 at 1080p. Billable video tokens = ceil(...).")
    w20 = ("Token-metered pricing. Billable video tokens = ceil(generated video seconds × output width × output height × 24 fps / 1024). Per 1,000 video "
           "tokens: 480p/720p/1080p $0.014, 4K $0.008. Rates shown are before any applicable customer discount.")
    m25, m20 = SV.MODELS["hf:bytedance/seedance-2.5/text-to-video"], SV.MODELS["hf:bytedance/seedance-2.0/text-to-video"]
    p25 = SV.from_description(w25, {"duration": 5, "resolution": "1080p"}, m25)
    p20 = SV.from_description(w20, {"duration": 5, "resolution": "1080p", "aspect_ratio": "16:9"}, m20)
    c.expect(p25 == 5.686 and p20 == 3.402, f"worked out: per second at the resolution ($5.686), or per 1,000 video tokens ($3.402) ({p25}, {p20})")

    wl = ("Standard self-serve rates in USD per video second: 480p: $0.1177; 720p: $0.2647; 1080p: $0.6518. Total price = selected rate × output duration in seconds.")
    pl = [SV.from_description(wl, {"duration": 4, "resolution": r}, m25) for r in ("1080p", "720p", "480p")]
    c.expect(pl == [2.6072, 1.0588, 0.4708] and SV.from_description(wl, {"duration": 4, "resolution": "4k"}, m25) is None,
             f"and its rates as a list (\"1080p: $0.6518\"): 4 s at each ({pl}); a resolution it doesn't list is not guessed")

    print("== every Higgsfield model, from its catalog")
    hf = [n for n, m in SV.MODELS.items() if m["vendor"] == "higgsfield"]
    c.expect(len(hf) >= 15 and "hf:bytedance/seedance-2.0/text-to-video" in hf and "hf:kling-video/v2.6/pro/text-to-video" in hf,
             f"Higgsfield's text-to-video models, read from its documentation ({len(hf)})")
    b = SV.ask("hf:bytedance/seedance-2.0/text-to-video", hd, 7, "A balloon")
    c.expect(b == {"prompt": "A balloon. No music: natural sound only.", "generate_audio": True, "duration": 7, "aspect_ratio": "16:9", "resolution": "1080p"},
             f"Seedance 2.0: its own fields; no music asked in the prompt, having no negative prompt ({b})")
    b = SV.ask("hf:kling-video/v2.6/pro/text-to-video", hd, 7, "x", sound="silent")
    c.expect(b == {"prompt": "x", "sound": "off", "duration": 10, "aspect_ratio": "16:9"}, f"Kling 2.6 Pro, 7 s, silent: its 10 s, sound off ({b})")

    clip = os.path.join(a.dir, "service.mp4")
    if not os.path.exists(clip):
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=s=1280x720:r=24:d=3", "-f", "lavfi", "-i", "sine=f=440:d=3",
                        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", clip], check=True)
    # The suite's engine was told where the stand-in listens: its worker asks there with
    # the checks' key, and counts a key as kept for Higgsfield and fal.ai.
    v, srv = stand_in(clip)
    PREFS = ("gen.spend_limit_usd", "gen.spent", "gen.ask_offsite", "gen.took")
    saved = {k: e.preferences(k).get(k) for k in PREFS}
    for k in PREFS:
        e.set_preference(k, remove=True)
    month = time.strftime("%Y-%m")
    FL = 705_600_000

    def spent():
        return float((e.preferences("gen.spent").get("gen.spent") or {}).get(month, 0))

    def ended(job, secs=120):
        """A make's row once it has ended (the shell's events served meanwhile)."""
        if job is None:
            return {"state": "not sent", "error": "", "clip": None}
        if isinstance(job, dict):
            job = job["job"]
        return until(lambda: (lambda j: j if j["state"] != "making" else None)(e.generate_jobs(job)[0]), secs) or e.generate_jobs(job)[0]

    def props_of(j):
        return e.object(j["clip"])["props"] if j.get("clip") else {}
    sh = None
    try:
        seq, _clip = cut(e, a.dir)
        e.set_monitor("record")  # the engine is shared: a check before may have left the source active
        e.play_sequence(seq)
        settle(0.5)
        size = e.sequence_format(seq)["size"]

        print("== the price, first")
        q = e.quote_generate("hf_kling3_turbo", 4, prompt="a road")
        c.expect(q["usd"] == 0.5 and not q["over"] and q["limit"] == 20 and not v.submitted, f"Higgsfield's estimate, nothing sent ({q['usd']}, limit {q['limit']})")
        q = e.quote_generate("fal_veo31", 5, prompt="a road")
        c.expect(abs(q["usd"] - 0.6) < 1e-9, f"fal: $0.10 a second times the 6 s it makes ({q['usd']})")

        print("== the monthly limit")
        e.set_preference("gen.spend_limit_usd", 5)
        e.set_preference("gen.spent", {month: 4.8})
        j = ended(e.generate("hf_kling3_turbo", "a road", seconds=4, agreed_usd=0.5))
        c.expect(j["state"] == "failed" and "$5 limit" in j["error"] and not v.submitted, f"past the limit: refused, nothing sent ({j['error']})")
        e.set_preference("gen.spent", remove=True)
        j = ended(e.generate("hf_kling3_turbo", "a road", seconds=4, agreed_usd=0.25))
        c.expect(j["state"] == "failed" and "more than the $0.25 agreed" in j["error"] and not v.submitted, f"a price risen past the one agreed: refused ({j['error']})")
        e.set_preference("gen.spend_limit_usd", remove=True)

        print("== Higgsfield makes one")
        r = e.generate("hf_kling3_turbo", "a forest road at dusk", seconds=2, agreed_usd=0.5)
        making = []
        j = until(lambda: (making.append(([g.stage for g in e.status().generating if g.job == r["job"]], e.preferences("gen.making").get("gen.making"))),
                           (lambda x: x if x["state"] != "making" else None)(e.generate_jobs(r["job"])[0]))[1], 120)
        p = props_of(j)
        c.expect(p.get("editbrain.name", "").startswith("Gen_") and "forest" not in p.get("editbrain.name", ""),
                 f"a shot from words alone named by a unique shot id, not its prompt ({p.get('editbrain.name')})")
        c.expect(j["state"] == "made" and p.get("gen.workflow") == "hf_kling3_turbo" and p.get("gen.prompt") == "a forest road at dusk"
                 and p.get("gen.cost_usd") == 0.5 and p.get("gen.where") == "elsewhere" and p.get("gen.service") == "higgsfield",
                 f"in the Generated bin, keeping service, model, prompt and cost ({j['error']}, {sorted(k for k in p if k.startswith('gen.'))})")
        info = (e.clips([j["clip"]]) or [{}])[0] if j["clip"] else {}
        c.expect(not j["kept"], "its working folder tidied away once it's in")
        c.expect((info.get("width"), info.get("height")) == (tuple(size) if size else (1280, 720)) and tuple(info.get("rate") or ()) == (24000, 1001)
                 and info.get("length") == 48 * FL * 1001 // 24000,
                 f"delivered at the sequence's size and rate, trimmed to 2 s ({info.get('width')}x{info.get('height')}, {info.get('length')}; {j['format']})")
        sub = v.submitted[-1]
        c.expect(sub["endpoint"] == "kling-video/v3.0-turbo/text-to-video" and sub["body"].get("duration") == 3, f"sent to its path, 3 s asked ({sub['endpoint']}, {sub['body']})")
        c.expect(spent() == 0.5, f"the month's spending up by it ({spent()})")
        stages = {s for ss, _ in making for s in ss}
        c.expect(stages >= {"queued", "running"} and not any(m for _, m in making), f"queued, then in progress; editing never waited ({sorted(stages)})")

        print("== fal.ai makes one")
        j = ended(e.generate("fal_veo31", "rain on a window", seconds=4))
        c.expect(j["state"] == "made" and j["usd"] == 0.4 and v.submitted[-1]["endpoint"] == "fal-ai/veo3.1" and v.submitted[-1]["body"]["duration"] == "4s",
                 f"fetched from response_url, $0.40 for 4 s ({j['error']}, {j['usd']})")
        c.expect(abs(spent() - 0.9) < 1e-9, f"the month now $0.90 ({spent()})")

        print("== a shot from a frame (Higgsfield's upload)")
        frame = os.path.join(a.dir, "frame.png")
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=s=320x180", "-frames:v", "1", frame], check=True)
        fr = "hf:kling-video/v2.6/pro/image-to-video"
        c.expect(fr in SV.MODELS and SV.MODELS[fr]["title"].endswith("from a frame") and len([n for n, m_ in SV.MODELS.items() if m_.get("image_field")]) >= 15,
                 "Higgsfield's image-to-video models offered, each \"from a frame\"")
        r = e.generate(fr, "push in", seconds=5, agreed_usd=0.5, image=frame)
        c.expect(r.get("ask") == "offsite" and not v.uploads, f"a picture going to the service: asked first, nothing sent ({r.get('ask')})")
        j = ended(e.generate(fr, "push in slowly", seconds=5, agreed_usd=0.5, image=frame, offsite="send"))
        sub = v.submitted[-1]
        up = v.uploads.get("f1")
        c.expect(up and up[0] == open(frame, "rb").read() and up[1] == "image/png" and up[2] == "retention=temporary" and not up[3],
                 f"the frame uploaded whole to the place Higgsfield gave, with its headers, never our key ({bool(up)})")
        c.expect(sub["endpoint"] == "kling-video/v2.6/pro/image-to-video" and sub["body"].get("image_url", "").endswith("/public/f1") and j["state"] == "made",
                 f"the model is given the frame's public URL, and the shot comes in ({sub['body'].get('image_url')})")

        print("== refused, failed, a bad key, stopped")
        before = spent()
        for vendor_model, ending, words in (("hf_kling3_turbo", "nsfw", "moderation"), ("hf_kling3_turbo", "failed", "Generation failed"), ("fal_kling3_pro", "nsfw", "content flagged")):
            v.ending = ending
            j = ended(e.generate(vendor_model, "something", seconds=3))
            c.expect(j["state"] == "failed" and words in j["error"] and abs(spent() - before) < 1e-9, f"{vendor_model} {ending}: said, nothing spent ({j['error']})")
        v.ending = "completed"
        v.bad_key = True
        n = len(v.submitted)
        j = ended(e.generate("hf_kling3_turbo", "something", seconds=3))
        c.expect(j["state"] == "failed" and "the key isn't accepted" in j["error"] and len(v.submitted) == n, f"a key not accepted: said, nothing made ({j['error']})")
        v.bad_key = False
        v.steps, v.cancel_until = 500, 10 ** 9
        r = e.generate("hf_kling3_turbo", "something", seconds=3)
        until(lambda: any(g.stage == "queued" for g in e.status().generating), 20)
        e.cancel_generate(r["job"])
        j = ended(r, 60)
        c.expect(j["state"] == "failed" and "canceled (not charged)" in j["error"] and v.cancelled and abs(spent() - before) < 1e-9, f"Stop while queued: canceled, not charged ({j['error']})")
        v.steps, v.cancel_until = 2, 1

        print("== the Make box, Show jobs, Settings, the AI")
        sh = Shell(e)
        settle(1.0)
        gens = GU.generators(e, fresh=True)
        box = GU.MakeBox(sh, "video", gens=dict(gens, local={"ok": False, "workflows": [], "why": "no card", "models": []}))
        listed = [box.model.itemData(i) for i in range(box.model.count())]
        c.expect({"hf_kling3_turbo", "fal_veo31", "fal_kling3_pro", "hf:bytedance/seedance-2.0/text-to-video"} <= set(listed) and len(listed) >= 18
                 and [box.model.itemText(i) for i in range(box.model.count())] == sorted([box.model.itemText(i) for i in range(box.model.count())], key=lambda t: (t.split(" · ")[-1].replace("fal.ai", "fal").lower(), t.lower())),
                 f"its models offered once a key is kept, by service then name ({len(listed)})")
        box.model.setCurrentIndex(box.model.findData("hf_kling3_turbo"))
        box.length.setValue(4)
        txt = until(lambda: box.make.text() if box.make.text().startswith("Make for") else None, 10)
        c.expect(txt == "Make for $0.50" and box.make.isEnabled() and "Editing goes on" in box.info.text() and "9:16" not in box.info.text() and "Called: Gen_" in box.info.text(),
                 f"its price asked and said on the button ({txt!r}; {box.info.text()[:120]!r})")
        box.prompt.setPlainText("a lighthouse in a storm")
        s = box.settings()
        box.deleteLater()
        said = []
        was_say = sh.say
        sh.say = lambda text: (said.append(text), was_say(text))
        # The Generate panel's list, open while it is made: it must come to Ready by itself.
        # (A list of its own, outside the panel, isn't one the shell redraws when a make
        # ends; one that starts and ends between its ticks it never saw.)
        watch = GU.panel(sh, focus=False).jobs
        j = ended(GU.run(sh, s))
        settle(2.5)
        c.expect(watch.table.item(0, 3).text().startswith("Ready"), f"the list open while it was made shows Ready by itself ({watch.table.item(0, 3).text()})")
        c.expect(any(x.startswith("Made in ") and "for $0.50: it's in the Generated bin" in x for x in said), f"its end said in the status bar, with what it cost ({said[-2:]})")
        jb = GU.JobsBox(sh)
        row = [jb.table.item(0, i).text() for i in range(4)]
        c.expect(row[1] == "Kling 3.0 Turbo · Higgsfield" and row[2] == "$0.50" and row[3].startswith("Ready"), f"Show jobs: made with, what it cost, Ready ({row})")
        jb.deleteLater()
        try:
            GU.run(sh, {k: x for k, x in s.items() if k != "usd"})
            err = None
        except RuntimeError as ex:
            err = str(ex)
        c.expect(err and "price said first" in err, f"a service's shot is never sent with no price seen ({err})")
        print("== a frame goes off site only when the user says so")
        n0, u0 = len(v.submitted), len(v.uploads)
        asked = []
        sh.ask = lambda text, choices: (asked.append(text), None)[1]
        fs = {"workflow": "hf:kling-video/v2.6/pro/image-to-video", "prompt": "push in", "seconds": 5, "seed": None, "from_frame": True, "cut_in": False,
              "usd": 0.5, "sound": "no_music"}
        t = GU.run(sh, fs)
        c.expect(t is None and asked and "outside this machine" in asked[-1] and len(v.submitted) == n0 and len(v.uploads) == u0,
                 f"asked first; Cancel sends nothing ({asked[-1][:70] if asked else None})")
        sh.ask = lambda text, choices: "send"
        j = ended(GU.run(sh, fs))
        last = v.submitted[-1] if len(v.submitted) > n0 else {}
        c.expect(len(v.uploads) == u0 + 1 and str(last.get("body", {}).get("image_url", "")).endswith(f"/public/f{u0 + 1}") and j["state"] == "made",
                 f"Send it: the record monitor's frame uploaded and the shot made from it ({j['state']}: {j['error']})")
        settle(0.5)
        st_ = props_of(j).get("gen.started_from") or {}
        anns = [x for x in e.project().get("annotations") or [] if x["target"] == j["clip"] and x["kind"] == "editbrain.image"]
        c.expect(st_.get("sequence") == seq and st_.get("file") and ":" in str(st_.get("timecode")) and anns and anns[0]["props"].get("editbrain.name", "").startswith("Started from:"),
                 f"the frame it started from kept with the clip, and where it came from in its recipe ({ {k: st_.get(k) for k in ('name', 'timecode')} })")
        rec_ = GU.recipe_of(e, j["clip"]) if j["clip"] else {}
        kept = e.file(int(st_["file"]))[1] if st_.get("file") else b""
        c.expect(rec_.get("start_frame_file") == st_.get("file") and rec_.get("from_frame"), "its recipe names that frame, for Make again")
        e.seek_frame(10)  # the record monitor elsewhere now: Make again still starts from the frame kept
        u1 = len(v.uploads)
        ended(GU.run(sh, {**rec_, "usd": 0.5, "seed": None}))
        c.expect(len(v.uploads) == u1 + 1 and v.uploads[f"f{u1 + 1}"][0] == kept, "Make again uploads the frame kept, not the record monitor's now")
        print("== video as the input: extend, edit, motion, reference")
        vids = [n for n, m_ in SV.MODELS.items() if m_.get("video_field")]
        c.expect(len(vids) >= 15 and "hf:bytedance/seedance-2.5/video-extend" in vids and "hf:kling-video/v3/motion-control/pro" in vids
                 and not SV.MODELS["hf:bytedance/seedance-2.5/video-edit"]["seconds"], f"Higgsfield's video-input models offered; an edit takes no length ({len(vids)})")
        e.set_monitor("source")
        e.play_clip(_clip)
        e.set_marks(_clip, mark_in=2 * FL, mark_out=5 * FL)
        e.set_monitor("record")
        settle(0.5)
        e.set_marks(_clip, mark_in=2 * FL, mark_out=int(3.25 * FL))
        err = e.generate_plan("hf:kling-video/o3/video-reference", "x", video_where="source")["missing"]
        c.expect("1.2 s" in err and "3 to 10 s" in err, f"a range too short for the model said before anything is sent ({err})")
        err = ""
        try:
            e.generate("hf:kling-video/o3/video-reference", "x", video_where="source", agreed_usd=0.5, offsite="send")
        except Exception as ex:  # noqa: BLE001
            err = str(ex)
        c.expect("1.2 s" in err and len(v.uploads) == u1 + 1, f"and making it is refused, nothing sent ({err})")
        e.set_marks(_clip, mark_in=2 * FL, mark_out=5 * FL)
        rng = e.generate_plan("hf:bytedance/seedance-2.5/video-extend", "x", video_where="source")["video"]
        c.expect(rng["clip"] == _clip and abs(rng["dur_s"] - 3) < 0.05 and rng["where"] == "source", f"the source monitor's marked range found ({rng['dur_s']} s)")
        asked.clear()
        sh.ask = lambda text, choices: (asked.append(text), "send")[1]
        u2 = len(v.uploads)
        ext = {"workflow": "hf:bytedance/seedance-2.5/video-extend", "prompt": "the walk goes on", "seconds": 5, "seed": None, "from_frame": False,
               "cut_in": False, "usd": 0.5, "sound": "no_music", "video_where": "source"}
        j = ended(GU.run(sh, ext))
        last = v.submitted[-1]
        up = v.uploads.get(f"f{u2 + 1}")
        c.expect(asked and "3.0 seconds of your footage" in asked[-1] and up and up[1] == "video/mp4" and last["body"].get("video_url", "").endswith(f"/public/f{u2 + 1}")
                 and j["state"] == "made", f"Extend: asked, saying 3.0 s; the range cut to an MP4, uploaded and given ({j['error']})")
        vf = props_of(j).get("gen.video_from") or {}
        c.expect(vf.get("clip") == _clip and abs(vf.get("in_s", 0) - 2) < 0.05, f"where the video came from kept in its recipe ({vf})")
        st = GU.gen_status(A.Context(sh, None))
        c.expect(st and st[0]["state"] == "made" and st[0]["seconds_so_far"] >= 0 and st[0]["about_seconds"] is not None,
                 f"gen.status says how each stands, with about how long that model takes here ({st[0] if st else None})")
        print("== names: never the prompt")
        names_now = lambda: [o["props"].get("editbrain.name", "") for o in e.objects(kinds=("editbrain.clip",)) if (o["props"] or {}).get("gen.workflow")]
        c.expect("cam_Gen_v001" in names_now() and not any("walk goes on" in n for n in names_now()),
                 f"made from the clip cam: cam_Gen_v001, not its prompt ({[n for n in names_now() if 'cam' in n]})")
        ended(GU.run(sh, dict(ext)))
        c.expect("cam_Gen_v002" in names_now(), f"made from cam again: versioned up to cam_Gen_v002 ({[n for n in names_now() if 'cam_Gen' in n]})")
        for _ in range(2):
            ended(GU.run(sh, {**ext, "title": "Big bang"}))
        c.expect("Big bang" in names_now() and "Big bang_v002" in names_now(), f"a shot title used as given, versioned up when taken ({[n for n in names_now() if 'Big' in n]})")

        print("== the video from the record monitor's marks (a piece of the cut)")
        e.set_marks(seq, mark_in=int(0.5 * FL), mark_out=int(3.5 * FL))
        e.set_marks(_clip, clear_in=True, clear_out=True)
        e.set_monitor("record")
        settle(0.3)
        where = e.generate_plan("hf:bytedance/seedance-2.0/reference-to-video", "x")["video_where"]
        c.expect(where == "record", f"the active monitor (record, marked) is where the footage comes from ({where})")
        ur = len(v.uploads)
        ref = {"workflow": "hf:bytedance/seedance-2.0/reference-to-video", "prompt": "a plane flies in", "seconds": 4, "seed": None, "from_frame": False,
               "cut_in": False, "usd": 0.5, "sound": "no_music", "video_where": "record"}
        asked.clear()
        j = ended(GU.run(sh, ref), 180)
        up = v.uploads.get(f"f{ur + 1}")
        vfr = props_of(j).get("gen.video_from") or {}
        c.expect(asked and "piece of the cut" in asked[-1] and up and up[1] == "video/mp4" and len(up[0]) > 1000 and j["state"] == "made" and vfr.get("sequence") == seq,
                 f"the marked piece of the cut rendered, asked about, uploaded and sent ({j['error']})")
        c.expect(abs(vfr.get("in_s", 0) - 0.5) < 0.05 and abs(vfr.get("dur_s", 0) - 3.0) < 0.05, f"the sequence and its range kept in the recipe ({vfr})")
        import json as _json
        def streams(data):
            tmp = os.path.join(a.dir, "sent.mp4")
            open(tmp, "wb").write(data)
            out = subprocess.run(["ffprobe", "-v", "error", "-show_streams", "-of", "json", tmp], capture_output=True, text=True).stdout
            return sorted({x["codec_type"] for x in _json.loads(out).get("streams", [])})
        c.expect("audio" not in streams(up[0]) and "audio" not in streams(v.uploads[f"f{u2 + 1}"][0]) and streams(up[0]) == ["video"],
                 f"what was sent has picture only, no sound: the piece of the cut and the clip's range ({streams(up[0])})")
        e.set_marks(seq, clear_in=True, clear_out=True)
        e.set_marks(_clip, mark_in=2 * FL, mark_out=5 * FL)
        u3 = len(v.uploads)
        mo = {"workflow": "hf:kling-video/v3/motion-control/pro", "prompt": "", "seconds": None, "seed": None, "from_frame": True,
              "cut_in": False, "usd": 0.5, "sound": None}
        j = ended(GU.run(sh, mo))
        last = v.submitted[-1]
        c.expect(len(v.uploads) == u3 + 2 and last["body"].get("image_url") and last["body"].get("video_url") and "duration" not in last["body"]
                 and j["state"] == "made", f"Motion control: the frame and the video both uploaded and given, no length ({sorted(last['body'])}; {j['error']})")
        from editbrain_shell import settings as ST
        rows = [r.title for r in ST.settings() if r.area == "Generative AI"]
        c.expect("Services elsewhere" in rows and "Higgsfield key" in rows and "fal.ai key" in rows and "Spend on services, a month, at most" in rows,
                 f"Settings ▸ Generative AI, the keys in it ({rows})")
        sh.show_settings(area="Generative AI")
        settle(0.3)
        w = sh.settings_window
        kr = next(r for r in w.rows if r.s.title == "Higgsfield key").w
        c.expect(w is not None and not w.isWindow() and sh.group_of(next(i for i, h in sh.widgets.items() if h.panel["kind"] == "settings")) is not None,
                 "Settings is a panel in the layout, not a window over it")
        kr.field.setText("x")
        c.expect("only 1 character" in kr.said.text(), f"a key row says what was pasted ({kr.said.text()})")
        from editbrain_ai.tools import Tools
        tools = Tools(engine=e)
        out = tools.services("fal_veo31", 6)
        c.expect(out["quote"]["usd"] == 0.6 and [m["name"] for m in out["models"]] == listed and out["editing_waits"] is False,
                 f"the AI's services(): the models, and its price ({out['quote']['said']}, {[m['name'] for m in out['models']][:3]}, {out['quote']['usd']})")
    finally:
        try:
            e.cancel_generate()
        except Exception:  # noqa: BLE001
            pass
        for k, val in saved.items():
            e.set_preference(k, val) if val is not None else e.set_preference(k, remove=True)
        if sh is not None:
            sh.quit()
            settle(0.3)
        srv.shutdown()
        srv.server_close()
    print(f"Generate services check: {'FAIL' if c.failures else 'PASS'}")
    return 1 if c.failures else 0


if __name__ == "__main__":
    sys.exit(main())
