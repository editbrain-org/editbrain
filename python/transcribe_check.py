"""Transcribing from the engine (Transcribe), at ingest and on the Project media tab.

    .venv/bin/python python/transcribe_check.py --dir /tmp/transcribe

With a stand-in transcriber (a tools folder whose venv/bin/python writes three words in
about a second, saying how far it has got):
- Ingest with transcribe: once the file is in, it is transcribed; status shows its job
  going from waiting through running (part way) to done, 3 words; GetMedia says it has
  a transcript of 3 words, none fixed.
- Transcribe again without `again`: left as it is ("transcribed already").
- A word taken out shows as 1 fixed; transcribed again, the new transcript replaces it.
- One transcriber process takes a batch (its models loaded once), each job given its
  clip's sound taken out beforehand into the cache, which is let go after.
- Canceled while running: "cancelled", the transcript there was left as it was.
- Ingest without transcribe (the preference off): no job. With the preference
  ingest.transcribe on, ingest transcribes.
- Transcribe with speakers on the file transcribed (a word typed over): only its
  speakers found, a job that says so; the words and the fix kept, each word's speaker
  as the stand-in found them; GetMedia says 2 speakers.
- No transcriber in the tools folder: refused, saying so.
- Transcribe naming no media: the open project's files with sound and no transcript,
  one with a transcript left out; refused with no project open.
- The Project media tab: its Transcript column says "3 words"; Transcribe… on a file transcribed
  already asks first (the question names its fixed words), and transcribes again; Find
  speakers… finds its speakers, the column then saying "3 words, 2 speakers".
Then the real transcriber, on the speech clip: its words are the script's. And on a
dialogue of two piper voices (en_US-lessac-medium and en_US-ryan-medium, in the tools
folder), ingested here: two speakers, and nearly every word given the voice that said
it; a word typed over, Transcribe with speakers keeps it and finds the same two.
"""

import argparse
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
from check_media import fresh_library, stand_in_python  # noqa: E402
from editbrain import runtime  # noqa: E402
import check_media as TS  # noqa: E402  (where a transcript is kept, for writing one)
from editbrain.client import Engine, test_media  # noqa: E402
from m7_shell_check import Check  # noqa: E402

FAKE = r'''#!/usr/bin/env python3
# A stand-in transcriber: script media out --progress, or script --serve (a job a line of
# JSON on stdin, as the engine runs it). Three words, ten steps; a file "slow" beside
# this makes each step half a second. Each process writes its pid to "starts" beside it.
import json, os, sys, time
here = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
step = 0.5 if os.path.exists(os.path.join(here, "slow")) else 0.1
with open(os.path.join(here, "starts"), "a") as f:
    f.write(f"{os.getpid()}\n")


def one(media, out, existing=None, sound=None):
    if sound is not None:
        assert os.path.getsize(sound) > 44, "its sound is fetched for it"
        with open(os.path.join(here, "sounds"), "a") as f:
            f.write(f"{sound}\n")
    if existing:
        # Only who speaks: the words as they are, the speakers taking turns.
        tr = json.load(open(existing))
        for n, w in enumerate(tr["words"]):
            w["speaker"] = n % 2
            w["text"] = "changed"  # never taken: only the speakers are
        tr["speakers"] = [{"name": "Speaker 1"}, {"name": "Speaker 2"}]
        print("progress 0.5", flush=True)
        time.sleep(step)
        json.dump(tr, open(out, "w"))
        return
    for n in range(10):
        print(f"progress {n / 10:.2f}", flush=True)
        time.sleep(step)
    words = [{"text": t, "start": s, "end": s + 0.4, "p": 0.9, "heard": [s, s + 0.4], "aligned": True} for t, s in (("One.", 1.0), ("Two.", 2.0), ("Three.", 3.0))]
    json.dump({"media": media, "model": "stand-in", "language": "en", "words": words, "sentences": [[0, 0], [1, 1], [2, 2]],
               "pauses": [[0, 1], [1.4, 2], [2.4, 3], [3.4, 4]]}, open(out, "w"))


if "--serve" in sys.argv:
    for line in sys.stdin:
        j = json.loads(line)
        try:
            one(j["media"], j["out"], j.get("speakers_only"), j.get("sound"))
            print("job done", flush=True)
        except Exception as e:
            print(f"job failed {e}", flush=True)
    sys.exit(0)
one(sys.argv[2], sys.argv[3], sys.argv[sys.argv.index("--speakers-only") + 1] if "--speakers-only" in sys.argv else None)
'''


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--socket")
    a = ap.parse_args()
    os.makedirs(a.dir, exist_ok=True)
    c = Check()
    e = Engine(a.socket)
    saved = e.preferences("ingest.") | e.preferences("transcribe.") | e.preferences("shell.")
    tools = os.path.join(a.dir, "tools")
    stand_in_python(os.path.join(tools, "venv"), FAKE)
    slow = os.path.join(tools, "slow")
    if os.path.exists(slow):
        os.remove(slow)
    sh = None

    def job(key):
        return next((j for j in e.status().transcribing if j.key == key), None)

    def until(f, secs=30):
        t0 = time.time()
        while time.time() - t0 < secs:
            if f():
                return True
            time.sleep(0.05)
        return False

    def media(lib, key):
        return next(m for m in e.list_media(lib) if m.key == key)

    try:
        e.set_preference("transcribe.tools", tools)
        e.set_preference("ingest.transcribe", False)
        e.clear_ingested()

        print("== at ingest")
        lib = fresh_library(test_media("transcribe"))
        got = e.ingest(lib, [test_media("m7s/src/cam.mov")], transcribe=True)
        ij = got[0]["job"]
        c.expect(until(lambda: any(j.library.endswith(os.path.basename(lib)) and j.job == ij and j.state == "done" for j in e.status().ingest), 300), "the file is in")
        key = next(j.key for j in e.status().ingest if j.job == ij and j.library.endswith(os.path.basename(lib)))
        states, parts = set(), []
        t0 = time.time()
        while time.time() - t0 < 30:
            j = job(key)
            if j is not None:
                states.add(j.state)
                if j.state == "running" and 0 < j.progress < 1:
                    parts.append(j.progress)
                if j.state in ("done", "failed"):
                    break
            time.sleep(0.03)
        j = job(key)
        c.expect(j is not None and j.state == "done" and j.words == 3, f"transcribed once it is in: done, 3 words ({j and (j.state, j.words, j.note)})")
        c.expect("running" in states and parts, f"running, part way as it went ({sorted(states)}, {len(parts)} readings)")
        m = media(lib, key)
        c.expect(m.transcribed and m.transcript_words == 3 and m.transcript_fixed == 0, f"GetMedia: a transcript of 3 words, none fixed ({m.transcribed}, {m.transcript_words}, {m.transcript_fixed})")
        path = TS.transcript_path(e, key)

        print("== again")
        r = e.transcribe([key])
        c.expect(r[0]["state"] == "done" and "already" in r[0]["note"], f"not again unless asked ({r})")
        e.fix_words([{"media": key, "index": 1, "removed": True}])
        c.expect(media(lib, key).transcript_fixed == 1, "a word taken out: 1 fixed")
        e.transcribe([key], again=True)
        c.expect(until(lambda: job(key) and job(key).state == "done"), "transcribed again")
        c.expect(media(lib, key).transcript_fixed == 0, "the new transcript replaces it, unfixed")

        print("== speakers")
        e.fix_words([{"media": key, "index": 1, "text": "Deux."}])
        r = e.transcribe([key], speakers=True)
        c.expect(r[0]["state"] == "queued" and until(lambda: job(key) and job(key).state == "done"), f"Transcribe with speakers: done ({r}, {job(key) and (job(key).state, job(key).note)})")
        j = job(key)
        c.expect(j.speakers_only and j.speakers == 2 and j.words == 3, f"a job finding speakers only, 2 found ({j.speakers_only}, {j.speakers}, {j.words})")
        tr = json.load(open(path, encoding="utf-8"))
        c.expect([w["text"] for w in tr["words"]] == ["One.", "Deux.", "Three."] and tr["words"][1].get("was") == "Two.",
                 f"the words and the fix kept ({[w['text'] for w in tr['words']]})")
        c.expect([w.get("speaker") for w in tr["words"]] == [0, 1, 0] and TS.speakers(tr) == ["Speaker 1", "Speaker 2"], f"each word's speaker ({[w.get('speaker') for w in tr['words']]})")
        m = media(lib, key)
        c.expect(m.transcript_speakers == 2 and m.transcript_fixed == 1, f"GetMedia: 2 speakers, 1 fixed ({m.transcript_speakers}, {m.transcript_fixed})")
        e.fix_words([{"media": key, "index": 1, "text": ""}])

        print("== one transcriber for a batch")
        starts, sounds = os.path.join(tools, "starts"), os.path.join(tools, "sounds")
        for f in (starts, sounds):
            if os.path.exists(f):
                os.remove(f)
        # Transcribed again, then its speakers found: two jobs, the transcriber started
        # (at most) once, each given the clip's sound fetched into the cache beforehand.
        e.transcribe([key], again=True)
        c.expect(until(lambda: job(key) and job(key).state == "done"), "transcribed again")
        e.transcribe([key], speakers=True)
        c.expect(until(lambda: job(key) and job(key).state == "done" and job(key).speakers_only), "then its speakers found")
        pids = open(starts, encoding="utf-8").read().split() if os.path.exists(starts) else []
        c.expect(len(pids) <= 1, f"by one transcriber, its models loaded once ({len(pids)} started)")
        # One path a line (a path may hold spaces: macOS's "Application Support").
        got = open(sounds, encoding="utf-8").read().splitlines() if os.path.exists(sounds) else []
        c.expect(len(got) == 2 and all(g.endswith(".wav") and "/sound/" in g.replace(os.sep, "/") for g in got), f"each job given its clip's sound, fetched into the cache ({got})")
        c.expect(not any(os.path.exists(g) for g in got), "and the sound let go once the job is done")

        print("== cancel")
        open(slow, "w", encoding="utf-8").close()
        e.fix_words([{"media": key, "index": 0, "text": "Uno."}])
        before = open(path, encoding="utf-8").read()
        e.transcribe([key], again=True)
        c.expect(until(lambda: job(key) and job(key).state == "running" and job(key).progress > 0), "running")
        n = e.cancel_transcribe([key])["cancelled"]
        c.expect(until(lambda: job(key) and job(key).state == "cancelled") and n == 1, f"canceled ({n}, {job(key) and job(key).state})")
        c.expect(open(path, encoding="utf-8").read() == before and not os.path.exists(path + ".part") and not os.path.exists(path[:-5] + ".json.part"),
                 "the transcript there was left as it was, nothing half made")
        os.remove(slow)

        print("== ingest without")
        lib2 = fresh_library(test_media("transcribe")) + "b"
        got = e.ingest(lib2, [test_media("m7s/src/cam.mov")])
        until(lambda: any(j.job == got[0]["job"] and j.library.endswith(os.path.basename(lib2)) and j.state == "done" for j in e.status().ingest), 300)
        key2 = next(j.key for j in e.status().ingest if j.job == got[0]["job"] and j.library.endswith(os.path.basename(lib2)))
        time.sleep(1.0)
        c.expect(job(key2) is None, "ingest without transcribe, the preference off: no job")
        e.set_preference("ingest.transcribe", True)
        e.ingest(lib2, [test_media("m7s/src/cam.mov")])
        c.expect(until(lambda: job(key2) and job(key2).state == "done"), "the preference on: transcribed")
        e.set_preference("ingest.transcribe", False)

        print("== no transcriber")
        e.set_preference("transcribe.tools", os.path.join(a.dir, "nowhere"))
        try:
            e.transcribe([key], again=True)
            c.expect(False, "no transcriber: refused")
        except Exception as ex:  # noqa: BLE001
            c.expect(runtime.venv_python("venv") in str(ex), f"no transcriber: refused, saying so ({ex})")
        e.set_preference("transcribe.tools", tools)

        print("== the Project media tab")
        from PySide6 import QtWidgets
        from editbrain_shell import actions as A
        from editbrain_shell.__main__ import dark
        from editbrain_shell.shell import Shell
        app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
        dark(app)

        def settle(secs=0.3):
            t0 = time.perf_counter()
            while time.perf_counter() - t0 < secs:
                app.processEvents()
                time.sleep(0.005)

        e.close_project()
        e.open_project(os.path.join(a.dir, "t.ebp"))
        # Used in the project (a clip of it in a bin), so the tab lists it.
        used_in = e.add_object("editbrain.bin", {"editbrain.name": "Takes", "editbrain.contents": []})
        e.put_in_bin(used_in, media=[{"key": key, "name": "take"}])
        sh = Shell(e)
        settle(1.0)
        A.run(A.Context(sh, None), "bin.project_media")
        h = sh.widgets["project_media"]
        tab = h.instance
        t0 = time.perf_counter()
        while not tab.files and time.perf_counter() - t0 < 10:  # read on a thread
            settle(0.05)
        tctx = A.Context(sh, h.panel)  # commands run from the tab
        rows = {tab.table.topLevelItem(i).data(0, 256): tab.table.topLevelItem(i) for i in range(tab.table.topLevelItemCount())}
        it = rows.get(key)
        c.expect(it is not None and it.text(tab.TRANSCRIPT) == "3 words, 2 speakers, 1 fixed", f"the Transcript column ({it and it.text(tab.TRANSCRIPT)})")
        tab.table.clearSelection()
        it.setSelected(True)
        asked = []
        real_ask = sh.ask
        sh.ask = lambda text, choices: asked.append(text) or "again"
        A.run(tctx, "media.transcribe")
        sh.ask = real_ask
        c.expect(asked and "1 word taken out or typed over" in asked[0], f"asked first, naming the fixed word ({asked})")
        c.expect(until(lambda: job(key) and job(key).state == "done" and job(key).seconds > 0) and media(lib, key).transcript_fixed == 0, "and transcribed again")
        c.expect(media(lib, key).transcript_speakers == 0, "the stand-in's new transcript has no speakers")
        A.run(tctx, "media.find_speakers")
        c.expect(until(lambda: job(key) and job(key).speakers_only and job(key).state == "done"), "Find speakers…: its speakers found")
        cell = None
        for _ in range(20):  # the tab reads again once it sees this one done
            settle(0.5)
            it = next((tab.table.topLevelItem(i) for i in range(tab.table.topLevelItemCount()) if tab.table.topLevelItem(i).data(0, 256) == key), None)
            cell = it and it.text(tab.TRANSCRIPT)
            if cell == "3 words, 2 speakers":
                break
        c.expect(cell == "3 words, 2 speakers", f"the column says so ({cell})")

        print("== Transcribe naming no media: the project's files not done")
        c.expect(until(lambda: job(key) is None or job(key).state not in ("queued", "running")), "nothing of it running")
        got = e.transcribe()
        c.expect(key not in [j["key"] for j in got], f"one with a transcript is left out ({[j['key'] for j in got]})")
        e.delete_transcript([key])
        got = e.transcribe()
        c.expect(key in [j["key"] for j in got] and until(lambda: job(key) and job(key).state == "done"),
                 f"its transcript deleted, it is found and transcribed ({[j['key'] for j in got]})")
        e.close_project()
        try:
            e.transcribe()
            c.expect(False, "no project open: refused")
        except Exception as ex:  # noqa: BLE001
            c.expect("no project is open" in str(ex), f"no project open: refused, saying so ({ex})")
        e.open_project(os.path.join(a.dir, "t.ebp"))

        print("== the real transcriber")
        e.set_preference("transcribe.tools", remove=True)
        speech = next((m for m in e.list_media(test_media("m5/lib")) if m.path.endswith("speech.mov")), None)
        if speech is None:
            c.expect(False, "the speech clip is in the m5 library (scripts/speech_media.sh)")
        else:
            real = os.path.join(test_media("m5/lib"), "transcripts", f"{speech.id}.json")
            keep = open(real, encoding="utf-8").read() if os.path.exists(real) else None
            t0 = time.time()
            e.transcribe([speech.key], again=True)
            ok = until(lambda: job(speech.key) and job(speech.key).state in ("done", "failed"), 300)
            j = job(speech.key)
            said = " ".join(w["text"] for w in json.load(open(real, encoding="utf-8"))["words"]).lower() if ok and j.state == "done" else ""
            c.expect(j and j.state == "done" and "quick brown fox" in said, f"the speech clip: the script's words ({j and (j.state, j.words, j.note)}, {time.time() - t0:.0f} s)")
            if keep is not None:
                with open(real, "w", encoding="utf-8") as f:
                    f.write(keep)
        two_voices(c, e, a.dir, job, until)
    finally:
        if sh is not None:
            sh.quit()
        for k, v in saved.items():
            e.set_preference(k, v)
        for k in ("transcribe.tools", "ingest.transcribe"):
            if k not in saved:
                e.set_preference(k, remove=True)
        e.close_project()
    print(f"Transcribe check: {'PASS' if not c.failures else 'FAIL'}")
    sys.exit(1 if c.failures else 0)


# A dialogue for speakers: (voice, line), the voices piper's, in the tools folder.
DIALOGUE = [(0, "Good morning. Did you bring the notes from yesterday's meeting?"),
            (1, "I did, but half of them are missing. Somebody spilled coffee on the folder."),
            (0, "That is unfortunate. Can you remember what the director said about the second scene?"),
            (1, "She wants it shorter. The walk to the car takes far too long."),
            (0, "Then we cut the walk and keep the line at the door."),
            (1, "Yes. And the close up of the keys can go as well.")]
VOICES = ["en_US-lessac-medium", "en_US-ryan-medium"]


def two_voices(c, e, work, job, until):
    """The real transcriber on a dialogue of two voices: who speaks each word."""
    import subprocess
    import wave
    tools = test_media("tools")
    if not all(os.path.exists(os.path.join(tools, f"{v}.onnx")) for v in VOICES):
        c.expect(False, f"the two voices are in the tools folder ({', '.join(VOICES)}: docs/dependencies.md)")
        return
    src = os.path.join(work, "dialogue.mov")
    spans, t, gap = [], 0.0, 0.4
    parts = []
    for n, (who, text) in enumerate(DIALOGUE):
        p = os.path.join(work, f"line{n}.wav")
        subprocess.run([runtime.venv_program(os.path.join(tools, "venv"), "piper"), "--noise-scale", "0", "--noise-w-scale", "0", "-m", os.path.join(tools, f"{VOICES[who]}.onnx"), "-f", p], input=text.encode(), check=True, capture_output=True)
        with wave.open(p) as w:
            d = w.getnframes() / w.getframerate()
        spans.append((who, t, t + d))
        parts.append(p)
        t += d + gap
    # Each line resampled to one rate and joined with the gap between, under a plain picture.
    inputs = sum((["-i", p] for p in parts), [])
    chain = "".join(f"[{k}:a]aresample=48000,apad=pad_dur={gap}[a{k}];" for k in range(len(parts)))
    chain += "".join(f"[a{k}]" for k in range(len(parts))) + f"concat=n={len(parts)}:v=0:a=1[a]"
    subprocess.run(["ffmpeg", "-v", "error", "-y", *inputs, "-f", "lavfi", "-i", "color=c=0x203040:s=1280x720:r=24000/1001",
                    "-filter_complex", chain, "-map", f"{len(parts)}:v", "-map", "[a]", "-t", f"{t:.2f}",
                    "-c:v", "dnxhd", "-profile:v", "dnxhr_lb", "-pix_fmt", "yuv422p", "-c:a", "pcm_s24le", src], check=True)
    lib = fresh_library(test_media("transcribe")) + "v"
    got = e.ingest(lib, [src])
    ok = until(lambda: any(j.job == got[0]["job"] and j.library.endswith(os.path.basename(lib)) and j.state == "done" for j in e.status().ingest), 300)
    if not ok:
        c.expect(False, "the dialogue is in")
        return
    key = next(j.key for j in e.status().ingest if j.job == got[0]["job"] and j.library.endswith(os.path.basename(lib)))
    t0 = time.time()
    e.transcribe([key])
    ok = until(lambda: job(key) and job(key).state in ("done", "failed"), 300)
    j = job(key)
    path = TS.transcript_path(e, key)
    if not (ok and j.state == "done"):
        c.expect(False, f"the dialogue transcribed ({j and (j.state, j.note)})")
        return
    tr = json.load(open(path, encoding="utf-8"))

    def right(tr):
        """Words given the voice that said it (the speakers numbered as first heard, and the
        first voice speaks first), of all."""
        n = 0
        for w in tr["words"]:
            mid = (w["start"] + w["end"]) / 2
            who = min(spans, key=lambda s: 0 if s[1] <= mid <= s[2] else min(abs(mid - s[1]), abs(mid - s[2])))[0]
            n += w.get("speaker") == who
        return n, len(tr["words"])

    n, of = right(tr)
    c.expect(j.speakers == 2 and TS.speakers(tr) == ["Speaker 1", "Speaker 2"] and n >= 0.95 * of,
             f"two voices: 2 speakers, {n} of {of} words given the voice that said them ({j.speakers}, {time.time() - t0:.0f} s)")
    e.fix_words([{"media": key, "index": 0, "text": "Morning."}])
    e.transcribe([key], speakers=True)
    ok = until(lambda: job(key) and job(key).speakers_only and job(key).state in ("done", "failed"), 120)
    tr2 = json.load(open(path, encoding="utf-8"))
    n2, _ = right(tr2)
    c.expect(ok and job(key).state == "done" and tr2["words"][0]["text"] == "Morning." and len(tr2["words"]) == of and n2 >= 0.95 * of,
             f"Transcribe with speakers: the fix kept, the same two found ({job(key).state}, {tr2['words'][0]['text']}, {n2} of {of})")


if __name__ == "__main__":
    main()
