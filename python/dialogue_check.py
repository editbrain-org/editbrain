"""Fixing a line in a sequence (FixLine and the rest: the engine alone), heard in a render.

    .venv/bin/python python/dialogue_check.py --dir /tmp/dialogue

A take made with piper (two sentences, a second and a half of quiet room either side,
the room a faint noise), ingested, cut into a sequence on A1, its transcript written from
the speech worker's aligner. Then the line at "trees" fixed to say "branches":
- dialogue_line finds the second sentence, its words and its file, and says what changes.
- fix_line with put_in (its job told in status while it runs): one undo step, "Fix a line"; a Synth sound track added, the fixed line on it where
  the line is; the original's item keyed silent under it (a level key of -96 dB) and
  ramping back; a synthetic-speech annotation over the new words; the clip in the
  Dialogue bin carries its recipe (engine, text, seed, no watermark).
- Rendered (WAV stereo, as heard), whisper hears the second sentence say "fallen
  branches", not "trees"; and over the fixed line the render is the fixed line alone (the
  original under it silent: what's left once it is taken away is 30 dB under it).
- synthetic_speech lists the fix (what it says and replaced; its voice from the take, not
  agreed) and names it as not agreed to.
- An export and a render of it ask first (nothing written or queued), and go with the
  choice stated.
- Exported: in OTIO the fixed line's clip has synthetic_speech in its metadata (engine,
  what it says) and a SYNTHETIC SPEECH marker over it; an AAF's report says so; an EDL
  carries the marker.
- Room tone came from the quiet before the first word, not from speech.
- The fixed line's clip is named for its words ("Fix: ...").
- A voice kept with the project (a built-in one's reference, consent ticked): in the
  Voices bin, listed by voices(), its file found; consent can be taken back; taken off
  the voices at the end, its clip left.
- Temp voice-over: two paragraphs (two sentences, one) in that voice from 2 s: a VO
  track, two clips one after the other, neither longer than its sound, a marker on
  each clip at each sentence (three), each paragraph at -23 LUFS (as FFmpeg measures
  it, within 1 LU); the render, heard, says the script; undo takes it off.
- Say it again: the second sentence's marker found as the first paragraph's second
  sentence; said again with new words, its paragraph comes back in the old one's place
  with its two markers, one undo step; heard: the new words and the first sentence as it
  was; undo brings the old paragraph back.
- Undo: the Synth track, the keys and the annotation gone; the fixed line stays in the
  Dialogue bin (its ingest a step of its own, as generated media's is).
Everything is asked of the engine by its client; nothing of the shell is imported (the
check's last line holds it to that). Without the speech venv it says so and passes.
"""

import argparse
import json
import os
import shutil
import subprocess
import sys
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
from check_media import fresh_library  # noqa: E402
from editbrain import runtime  # noqa: E402
import check_media as TS  # noqa: E402  (where a transcript is kept, for writing one)
import speech_run as SP  # noqa: E402
from editbrain.client import Engine, test_media  # noqa: E402

SCRIPT = ("The valley road reopened this morning after the storm. Crews worked through the night to clear "
          "the fallen trees, and the first cars came through just after seven.")
NEW = "Crews worked through the night to clear the fallen branches, and the first cars came through just after seven."
FL = 705_600_000
RATE = 48000
KIND, TRACK, SILENT = "synthetic-speech", "Synth", -96.0  # the annotation over a fix, its track, a level key that silences


def sound_flicks(e, clip):
    """How long the sound of a clip's file is, in flicks."""
    media = e.object(clip)["props"]["editbrain.tracks"][0]["media"]
    path = e.list_media(media.rpartition("#")[0], ids=[int(media.rpartition("#")[2])])[0].path
    return len(pcm_of(path)) * FL // RATE


def pcm_of(path, rate=RATE, channel=0):
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", path, "-af", f"pan=mono|c0=c{channel}", "-ar", str(rate), "-f", "f32le", "-"],
                         capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.float32)


def scene(e, s, folder, project="dialogue.ebp"):
    """A take made with piper (SCRIPT, a quiet room round it), ingested, cut into a new
    project's sequence on A1, its transcript written from the speech worker's aligner:
    (sequence, the transcript's words, the take's file)."""
    tools = os.path.join(os.environ.get("EDITBRAIN_TEST_MEDIA") or os.path.expanduser("~/editbrain-test"), "tools")
    read = os.path.join(folder, "read.wav")
    subprocess.run([runtime.venv_program(os.path.join(tools, "venv"), "piper"), "--noise-scale", "0", "--noise-w-scale", "0", "-m", os.path.join(tools, "en_US-lessac-medium.onnx"), "-f", read],
                   input=SCRIPT.encode(), check=True, capture_output=True)
    take = os.path.join(folder, "take.wav")
    # The read with a quiet room round it: 1.5 s either side, a faint pink noise under all.
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", read, "-f", "lavfi", "-i", "anoisesrc=c=pink:a=0.003:r=48000",
                    "-filter_complex", "[0:a]aresample=48000,adelay=1500,apad=pad_dur=1.5[v];[v][1:a]amix=inputs=2:duration=first:normalize=0",
                    "-ac", "1", "-c:a", "pcm_s24le", take], check=True)

    os.makedirs(os.path.join(folder, "out"), exist_ok=True)
    e.set_output(folder=os.path.join(folder, "out"))  # the output settings are kept: main() puts them back
    library = fresh_library(test_media("dialogue"))
    job = e.ingest(library, [take])[0]["job"]
    t0 = time.time()
    while time.time() - t0 < 120:
        j = next((j for j in e.status().ingest if j.library == library and j.job == job), None)
        if j and j.state in ("done", "rejected", "failed"):
            break
        time.sleep(0.2)
    proj = os.path.join(folder, project)
    e.close_project()
    e.open_project(proj)
    key = f"{library}#{j.media}"
    clip = e.add_clip("take", key)
    seq = e.add_sequence("scene", (24000, 1001))
    e.add_track(seq, "audio", "A1")
    length = round(float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", take],
                                        capture_output=True, text=True).stdout) * 24000 / 1001) - 1
    F = FL * 1001 // 24000
    e.edit_source("overwrite", seq, clip, ["A1"], 0, length * F, 0)
    tl = e.timeline(seq)
    media = next(t for t in tl["tracks"] if t["name"] == "A1")["items"][0]["plays"]["media"]

    # Its transcript, as the transcriber would write it, from the aligner.
    words = s.call("align", audio=take, text=SCRIPT)["words"]
    cut = next(n for n, w in enumerate(words) if w["text"].endswith("."))
    tpath = TS.transcript_path(e, media)
    os.makedirs(os.path.dirname(tpath), exist_ok=True)
    with open(tpath, "w", encoding="utf-8") as f:
        json.dump({"media": media, "model": "check", "language": "en",
                   "words": [{"text": w["text"], "start": w["start"], "end": w["end"], "p": 0.9, "aligned": True} for w in words],
                   "sentences": [[0, cut], [cut + 1, len(words) - 1]], "pauses": []}, f)
    return seq, words, take


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--socket")
    a = ap.parse_args()
    failures = []

    def expect(ok, what):
        print(f"  {'ok' if ok else 'FAIL'}: {what}", flush=True)
        if not ok:
            failures.append(what)

    ok, why = SP.ready()
    if not ok:
        print(f"  (skipped: {why})")
        print("Dialogue check: PASS")
        return 0
    shutil.rmtree(a.dir, ignore_errors=True)
    os.makedirs(a.dir)
    e = Engine(a.socket)
    st = e.status()
    output_was = TS.output_was(st)  # kept by the engine: put back after
    s = SP.Speech()
    try:
        seq, words, take = scene(e, s, a.dir)
        # The check's own worker (the aligner, then whisper to hear the engine's work) is
        # let go after each use: started again for the next (Speech.call), it isn't held
        # while the engine's, with Chatterbox loaded, makes takes. Held throughout, the two
        # came near the machine's commit limit (37.7 of 38.1 GB; let go, 35.2 of 37.1).
        s.close()

        print("== the line")
        trees = next(w for w in words if w["text"].startswith("trees"))
        at = round((trees["start"] + trees["end"]) / 2 * FL)  # the take is cut in at 0 from its start
        line = e.dialogue_line(seq, at, text=NEW, original=True)
        expect(line["text"].startswith("Crews") and line["text"].endswith("seven.") and line["path"] and os.path.isfile(line["path"]),
               f"dialogue_line: the second sentence, its file ({line['text']!r})")
        p = line["plan"]
        expect(p and p["mode"] == "replace" and [w["text"] for w in line["words"][p["span"][0]:p["span"][1]]] == ["fallen", "trees,", "and"]
               and p["new"] == ["branches,"] and [w["text"] for w in line["words"][p["gone"][0]:p["gone"][1]]] == ["trees,"],
               f"the plan: 'trees,' replaced, a word either side from the take ({p})")
        expect(e.dialogue_line(seq, at, text=line["text"])["plan"] is None, "the line's own words change nothing")
        length = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", line.get("original", "")], capture_output=True, text=True).stdout or 0)
        expect(abs(length - (line["range"][1] - line["range"][0])) < 0.05, f"the line as it is, cut out to hear beside a take ({length:.2f} s)")

        print("== fixed")
        undo_before = e.project()["undo"]  # noqa: F841
        job = e.fix_line(seq, at, NEW, put_in=True)
        told = [d for d in e.status().dialogue if d.job == job]
        stages = []
        got = e.wait_dialogue(job, timeout=900, on_progress=lambda stage, _p: stages.append(stage))
        expect(told and told[0].kind == "fix" and told[0].state in ("queued", "running") and len(set(stages)) > 1 and not [d for d in e.status().dialogue if d.job == job],
               f"the job told in status while it runs, what it is doing said ({sorted(set(stages))[:4]})")
        expect(len(got["takes"]) == 3 and got["takes"][0]["match"] >= max(t["match"] for t in got["takes"]) and all(os.path.isfile(t["path"]) for t in got["takes"]),
               f"three takes, best heard first, each joined into the line ({[(t['seed'], t['match']) for t in got['takes']]})")
        got = dict(got["put"], made=got["takes"][0], line=got["line"])
        line = got["line"]
        tl = e.timeline(seq, annotation_kinds=[KIND])
        synth = next((t for t in tl["tracks"] if t["name"] == TRACK), None)
        expect(e.project()["undo"] == "Fix a line", f"one undo step, Fix a line ({e.project()['undo']})")
        item = synth and next((it for it in synth["items"] if it["id"] == got["item"]), None)
        start_want = line["base"] + round(line["range"][0] * FL)
        expect(item is not None and abs(item["start"] - start_want) <= FL // 48000 * 2, f"a Synth track, the fixed line on it where the line is ({item and item['start']}, {start_want})")
        orig = next(t for t in tl["tracks"] if t["name"] == "A1")["items"][0]
        keys = (orig.get("props") or {}).get("editbrain.keys") or {}
        lv = keys.get("level") or []
        expect(len(lv) == 4 and lv[1]["v"] == SILENT and lv[2]["v"] == SILENT and lv[0]["v"] == lv[3]["v"] == 0.0,
               f"the original keyed silent under it, ramping back ({lv})")
        anns = [x for x in tl.get("annotations") or [] if x.get("kind") == KIND]
        expect(len(anns) == 1, f"a synthetic-speech annotation over the new words ({anns})")
        props = (e.objects(ids=[got["clip"]]) or [{}])[0].get("props") or {}
        rec = props.get("synth.recipe") or {}
        expect(rec.get("generated_text") == NEW and rec.get("watermark") == "none" and rec.get("engine") == "chatterbox" and "seed" in rec,
               f"the clip carries its recipe ({ {k: rec.get(k) for k in ('engine', 'mode', 'seed', 'watermark')} })")
        tone = got["made"].get("tone")
        expect(tone is not None and tone[1] <= words[0]["start"] - 0.05 or (tone is not None and tone[0] >= words[-1]["end"] + 0.05),
               f"room tone from the quiet round the read, not its speech ({tone}; the read {words[0]['start']:.2f}-{words[-1]['end']:.2f} s, "
               f"its transcript now from {((e.transcript(line["media"]) or {}).get('model'), ((e.transcript(line["media"]) or {}).get('words') or [{}])[0].get('start'))})")

        nm = ((e.objects(ids=[got["clip"]]) or [{}])[0].get("props") or {}).get("editbrain.name", "")
        expect(nm.startswith("Fix: Crews"), f"the fixed line's clip named for its words ({nm!r})")

        sp = e.synthetic_speech(seq)
        rows = sp["rows"]
        expect(len(rows) == 1 and rows[0]["what"] == "fix" and rows[0]["said"] == NEW and rows[0]["replaced"] == "fallen trees, and" and not rows[0]["agreed"],
               f"the report: one fix, what it says and replaced, not agreed ({rows and {k: rows[0][k] for k in ('voice', 'agreed', 'replaced')}})")
        expect(sp["unagreed"] == [{"clip": got["clip"], "name": nm, "voice": "from the line's own take"}], f"not agreed to: the fix ({sp['unagreed']})")

        print("== exported")
        asked = e.export_interchange(seq, os.path.join(a.dir, "scene.otio"))
        expect(asked.get("ask") == "unagreed_voices" and asked["voices"] == sp["unagreed"] and asked["text"].endswith("Send it anyway?") and asked["choices"] == ["go"]
               and not os.path.exists(os.path.join(a.dir, "scene.otio")),
               f"an export of it asks first, nothing written ({ {k: asked.get(k) for k in ('ask', 'choices')} })")
        ox = e.export_interchange(seq, os.path.join(a.dir, "scene.otio"), unagreed_voices="go")
        otio = json.load(open(ox["files"][0], encoding="utf-8"))
        found = []

        def walk(x):
            if isinstance(x, dict):
                if x.get("OTIO_SCHEMA", "").startswith("Clip") and (x.get("metadata") or {}).get("synthetic_speech"):
                    found.append(x)
                for v in x.values():
                    walk(v)
            elif isinstance(x, list):
                for v in x:
                    walk(v)
        walk(otio)
        meta = found[0]["metadata"]["synthetic_speech"] if found else {}
        mk = [m for m in (found[0].get("markers") or [])] if found else []
        expect(len(found) == 1 and meta.get("said") == NEW and meta.get("engine") == "chatterbox" and mk and mk[0]["name"] == "SYNTHETIC SPEECH",
               f"OTIO: the fixed line marked synthetic, a marker over it ({ {k: meta.get(k) for k in ('engine', 'mode', 'voice')} }, {[m.get('name') for m in mk]})")
        ax = e.export_interchange(seq, os.path.join(a.dir, "scene.aaf"), sound="link", unagreed_voices="go")
        notes = [n["what"] for n in ax["report"]["notes"]]
        expect(any(n.startswith("Synthetic speech") for n in notes) and os.path.getsize(ax["files"][0]) > 0, f"AAF: written, its report saying so ({notes})")
        ex = e.export_interchange(seq, os.path.join(a.dir, "scene.edl"), unagreed_voices="go")
        edl = open(ex["files"][0], encoding="utf-8").read()
        expect("SYNTHETIC SPEECH" in edl, "EDL: the marker in it")

        print("== heard")
        before = len(e.status().renders)
        asked = e.render(seq, "WAV stereo", as_heard=True)
        expect(isinstance(asked, dict) and asked.get("ask") == "unagreed_voices" and asked["text"].endswith("Render anyway?") and nm in asked["text"]
               and len(e.status().renders) == before,
               f"a render of it asks first, nothing queued ({asked if not isinstance(asked, dict) else asked.get('ask')})")
        job = e.render(seq, "WAV stereo", as_heard=True, unagreed_voices="go")
        t0 = time.time()
        r = None
        while time.time() - t0 < 120:
            r = next((x for x in e.status().renders if x.id == job), None)
            if r and r.state in ("done", "failed", "cancelled"):
                break
            time.sleep(0.1)
        expect(r and r.state == "done", f"rendered ({r and r.state} {r and r.note})")
        if r and r.state == "done":
            heard = s.call("hear", audio=r.path)["text"]
            s.close()
            hw = [SP.plain(w) for w in heard.split()]
            expect("branches" in hw and "trees" not in hw, f"whisper hears 'branches', not 'trees' ({heard!r})")
            mix = pcm_of(r.path) + pcm_of(r.path, channel=1)  # center-panned mono: its two sides back to one
            fixed = pcm_of(got["made"]["path"])
            s0 = round(item["start"] / FL * RATE) if item else 0
            n = min(len(fixed), len(mix) - s0)
            best = None
            for shift in range(-48, 49):
                if s0 + shift < 0:
                    continue
                seg = mix[s0 + shift:s0 + shift + n]
                if len(seg) < n:
                    continue
                g = float(np.dot(seg, fixed[:n]) / max(np.dot(fixed[:n], fixed[:n]), 1e-12))
                res = seg - g * fixed[:n]
                lvl = 10 * np.log10(max(float(np.mean(res ** 2)), 1e-20) / max(float(np.mean(seg ** 2)), 1e-20))
                best = lvl if best is None else min(best, lvl)
            expect(best is not None and best <= -30.0, f"over the fixed line the render is the fixed line alone ({best:.1f} dB left over)")

        print("== undone")
        e.undo()
        tl = e.timeline(seq, annotation_kinds=[KIND])
        orig = next(t for t in tl["tracks"] if t["name"] == "A1")["items"][0]
        keys = (orig.get("props") or {}).get("editbrain.keys") or {}
        expect(not any(t["name"] == TRACK for t in tl["tracks"]) and not keys.get("level") and not tl.get("annotations")
               and e.project()["undo"] != "Fix a line",
               f"undo: the Synth track, the keys and the annotation gone; the fixed line left in the Dialogue bin ({[t['name'] for t in tl['tracks']]}, {keys}, {tl.get('annotations')}, {e.project()['undo']} was {undo_before})")

        print("== a voice kept, and a voice-over")
        ref = SP.stock_voice("f1", "english")
        vclip = e.wait_dialogue(e.keep_voice("Narrator test", path=ref, kind="file", consent=True, about="the f1 built-in voice"), timeout=120)["clip"]
        vs = e.voices()
        mine = next((v for v in vs["voices"] if v["clip"] == vclip), None)
        expect(mine and mine["consent"] and mine["kind"] == "file" and os.path.isfile(mine["path"]), f"the voice in the Voices bin, its file found ({mine})")
        expect(vs["ready"] and len(vs["built_in"]) == 10 and all(os.path.isfile(f) for v in vs["built_in"] for f in v["accents"].values()),
               f"voices: the speech tools set up, the built-in voices with a file for each accent ({len(vs['built_in'])})")
        e.set_voice_consent(vclip, False)
        expect(not next(v for v in e.voices()["voices"] if v["clip"] == vclip)["consent"], "consent taken back")
        try:
            e.fix_line(seq, at, NEW, voice={"kind": "project", "clip": vclip}, made_by="elevenlabs")
            expect(False, "a service refused for a voice not agreed to")
        except Exception as ex:  # noqa: BLE001
            expect("isn't sent anywhere" in str(ex), f"a service refused for a voice its speaker hasn't agreed to ({ex})")
        script = "The valley has one road in and one road out. For three days this winter, it had neither.\n\nWhen the storm came through, it took the bridge at Miller's Ford."
        after = max(it["start"] + it["dur"] for t in e.timeline(seq)["tracks"] for it in t["items"])  # clear of the take's speech
        vo = e.wait_dialogue(e.make_voice_over(seq, after + FL, script, {"kind": "project", "clip": vclip}), timeout=900)
        tl = e.timeline(seq)
        vot = next((t for t in tl["tracks"] if t["name"] == "VO"), None)
        its = [it for it in (vot or {}).get("items", []) if it["id"] in vo["items"]]
        expect(vot is not None and len(its) == 2 and its[0]["start"] + its[0]["dur"] < its[1]["start"], f"a VO track, two clips one after the other ({[(i['start'], i['dur']) for i in its]})")
        marks = [m for c in vo["clips"] for m in e.markers(clip=c)["markers"]]
        expect(len(marks) == 3, f"a marker at each sentence ({len(marks)})")
        sounds = [sound_flicks(e, c) for c in vo["clips"]]
        expect(len(its) == 2 and all(0 < it["dur"] <= n for it, n in zip(its, sounds)),
               f"each clip laid no longer than its sound ({[(it['dur'] / FL, n / FL) for it, n in zip(its, sounds)]} s)")
        louds = []
        for p in vo["paragraphs"]:
            meas = subprocess.run(["ffmpeg", "-v", "info", "-i", p["path"], "-af", "ebur128", "-f", "null", "-"], capture_output=True, text=True).stderr
            louds.append(float([ln for ln in meas.splitlines() if ln.strip().startswith("I:")][-1].split()[1]))
        expect(all(abs(x + 23) <= 1.0 for x in louds), f"each paragraph at -23 LUFS ({louds})")
        rows = e.synthetic_speech(seq)["rows"]
        expect([r["what"] for r in rows] == ["voice-over", "voice-over"] and all(r["voice"] == "Narrator test" and not r["agreed"] for r in rows),
               f"the voice-over listed, in a voice not agreed to now ({[(r['what'], r['voice'], r['agreed']) for r in rows]})")
        job = e.render(seq, "WAV stereo", as_heard=True, unagreed_voices="go")
        t0 = time.time()
        while time.time() - t0 < 120:
            r = next((x for x in e.status().renders if x.id == job), None)
            if r and r.state in ("done", "failed", "cancelled"):
                break
            time.sleep(0.1)
        if r and r.state == "done":
            mix = pcm_of(r.path) + pcm_of(r.path, channel=1)
            start = int(its[0]["start"] / FL * RATE) if its else 0
            clip_out = os.path.join(a.dir, "vo_part.wav")
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "f32le", "-ar", str(RATE), "-ac", "1", "-i", "-", clip_out],
                           input=mix[start:].tobytes(), check=True)
            heard = s.call("hear", audio=clip_out)["text"]
            s.close()
            hw = [SP.plain(w) for w in heard.split()]
            expect(all(x in hw for x in ("valley", "neither", "storm", "bridge")), f"the voice-over, heard in the render ({heard[:90]!r})")
        print("== say it again")
        rows = [m for m in e.markers(sequence=seq)["markers"] if m.get("clip") == vo["clips"][0]]
        row = sorted(rows, key=lambda m: m["at"])[1] if len(rows) > 1 else None
        found = row is not None and row.get("item") == vo["items"][0]
        expect(found, f"a sentence's marker: the second sentence of the first paragraph ({row and {k: row.get(k) for k in ('at', 'source', 'clip', 'item')}})")
        if found:
            again = e.wait_dialogue(e.say_again(seq, row, text="For three whole days this winter, it had neither."), timeout=900)
            tl = e.timeline(seq)
            vot = next(t for t in tl["tracks"] if t["name"] == "VO")
            new_it = next((i for i in vot["items"] if i["id"] == again["item"]), None)
            marks = e.markers(clip=again["clip"])["markers"]
            expect(new_it is not None and new_it["start"] == its[0]["start"] and not any(i["id"] == vo["items"][0] for i in vot["items"])
                   and len(marks) == 2 and e.project()["undo"] == "Say it again",
                   f"said again: its paragraph in the old one's place, two markers, one undo step ({again['change']:+.2f} s, {len(marks)})")
            sound = sound_flicks(e, again["clip"])
            expect(new_it is not None and 0 < new_it["dur"] <= sound, f"laid no longer than its sound ({new_it and new_it['dur'] / FL}, {sound / FL} s)")
            media = e.object(again["clip"])["props"]["editbrain.tracks"][0]["media"]
            np_path = e.list_media(media.rpartition("#")[0], ids=[int(media.rpartition("#")[2])])[0].path
            heard = s.call("hear", audio=np_path)["text"]
            s.close()
            hw = [SP.plain(w) for w in heard.split()]
            expect("whole" in hw and "valley" in hw, f"the new words, the rest as it was ({heard[:90]!r})")
            e.undo()
            vot = next(t for t in e.timeline(seq)["tracks"] if t["name"] == "VO")
            expect(any(i["id"] == vo["items"][0] for i in vot["items"]), "undo: the paragraph as it was back")
        for _ in range(6):  # back past its new paragraph's ingest and naming to the voice-over itself
            label = e.project()["undo"]
            e.undo()
            if label == "Temp voice-over":
                break
        expect(not any(it["id"] in vo["items"] for t in e.timeline(seq)["tracks"] for it in t["items"]), "undo: the voice-over off")
        print("== a voice-over at a pace")
        voice = {"kind": "project", "clip": vclip}
        one = "The valley has one road in and one road out."
        far = after + 120 * FL
        slow = e.wait_dialogue(e.make_voice_over(seq, far, one, voice, pace=0.8), timeout=900)
        quick = e.wait_dialogue(e.make_voice_over(seq, far + 30 * FL, one, voice, pace=1.25), timeout=900)
        s_slow, s_quick = slow["paragraphs"][0]["seconds"], quick["paragraphs"][0]["seconds"]
        expect(s_slow > s_quick * 1.3, f"said slower it is longer, said faster shorter: the same seed, the same reading ({s_slow:.2f} s at 0.8, {s_quick:.2f} s at 1.25)")
        rec = e.object(slow["clips"][0])["props"].get("synth.recipe") or {}
        expect(rec.get("pace") == 0.8, f"the pace is kept with the clip, for a sentence said again ({rec.get('pace')})")
        try:
            e.make_voice_over(seq, far, one, voice, pace=3.0)
            expect(False, "a pace of 3 is refused")
        except Exception as ex:  # noqa: BLE001
            expect("pace" in str(ex), f"a pace of 3 is refused ({ex})")

        print("== versions of a voice-over, the chosen cut in")
        here = far + 60 * FL
        steps = e.project()["version"]
        tracks_before = [t["name"] for t in e.timeline(seq)["tracks"]]
        vjob = e.make_voice_over(seq, here, one, voice, versions=2)
        made = e.wait_dialogue(vjob, timeout=900)
        vs = made.get("versions") or []
        expect(made.get("waiting") and [v["version"] for v in vs] == [1, 2] and vs[0]["seed"] != vs[1]["seed"] and all(os.path.isfile(v["hear"]) and len(v["clips"]) == 1 for v in vs),
               f"two versions made, each another reading, with a file to hear it by ({[(v['version'], v['seed'], v['seconds']) for v in vs]})")
        names = [e.object(v["clips"][0])["props"].get("editbrain.name", "") for v in vs]
        expect([t["name"] for t in e.timeline(seq)["tracks"]] == tracks_before and all(f" v{n}:" in nm for n, nm in zip((1, 2), names))
               and not any(it["start"] >= here for t in e.timeline(seq)["tracks"] for it in t["items"]),
               f"none is cut in yet: their clips are in the Dialogue bin, named for their version ({names})")
        for wrong, why in (([3], "has no version 3"), ([1, 1], "chosen twice"), ([], "no version is chosen")):
            try:
                e.put_voice_over_in(vjob, wrong)
                expect(False, f"{wrong} is refused")
            except Exception as ex:  # noqa: BLE001
                expect(why in str(ex), f"{wrong} is refused ({ex})")
        steps = e.project()["version"]
        put = e.put_voice_over_in(vjob, [2, 1])
        tl = e.timeline(seq)
        by = {t["name"]: t for t in tl["tracks"]}
        on_vo = [it for it in by.get("VO", {}).get("items", []) if it["id"] in put["versions"][0]["items"]]
        on_vo2 = [it for it in by.get("VO 2", {}).get("items", []) if it["id"] in put["versions"][1]["items"]]
        expect(len(on_vo) == 1 and len(on_vo2) == 1 and on_vo[0]["start"] == on_vo2[0]["start"] and put["versions"][0]["clips"] == vs[1]["clips"] and put["versions"][1]["clips"] == vs[0]["clips"],
               f"the chosen cut in from the same place: the first chosen (version 2) on VO, the other on a VO 2 track made for it ({sorted(by)})")
        expect(on_vo and on_vo2 and not on_vo[0]["props"].get("editbrain.off") and on_vo2[0]["props"].get("editbrain.off") is True,
               "the first sounds; the one beside it is turned off, there to turn on in its place")
        expect(e.project()["undo"] == "Temp voice-over" and len(e.markers(clip=vs[0]["clips"][0])["markers"]) == 1, f"one undo step, a marker at its sentence ({e.project()['undo']})")
        e.undo()
        expect([t["name"] for t in e.timeline(seq)["tracks"]] == tracks_before, "undone: both out, and the VO 2 track with them")
        e.redo()
        try:
            e.put_voice_over_in(999999, [1])
            expect(False, "a job that is not there is refused")
        except Exception as ex:  # noqa: BLE001
            expect("no dialogue job" in str(ex), f"a job that is not there is refused ({ex})")

        e.remove_voice(vclip)
        expect(not any(v["clip"] == vclip for v in e.voices()["voices"]) and e.object(vclip) is not None and e.project()["undo"] == "Remove a voice",
               "a voice taken off the project's voices, its clip left, one undo step")
    finally:
        s.close()
        e.set_output(folder=output_was[0], takeover=output_was[1])
    shell = sorted(m for m in sys.modules if m.split(".")[0] in ("editbrain_shell", "PySide6"))
    expect(not shell, f"nothing of the shell was imported: the engine alone did it ({shell[:3]})")
    for f in failures:
        print(f"FAIL: {f}")
    print(f"Dialogue check: {'FAIL' if failures else 'PASS'}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
