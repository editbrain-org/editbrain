"""Takes lined up against the script by the engine (GetSceneTakes:
crates/engine/src/align.rs), with the engine alone: one take whose transcript is
written afresh for each case and said to have changed (IndexWords), lined up again by
the engine unasked; the scene loaded as the script's only one.

    .venv/bin/python python/align_check.py --dir /tmp/align

A scene of four lines of dialogue, and takes as a transcript would give them:
- Said as written after the slate ("scene thirty six take one, action"): one pass, every
  line as written, its start the first line's first word, the slate left out.
- A restart: line 1 begun, "sorry, sorry", from the top again to the end: two passes,
  the first stopped in line 1, the second whole.
- Said differently (words changed, one added, one left out): "different", what was
  said kept; a line not said: "skipped".
- A pick-up from line 3: one pass covering lines 3 and 4 only.
- Line 2 done twice in a row (and again): passes for each go.
- An ad lib between lines: still one pass, the ad lib kept with what was said; resets
  (back to a line again, three times): a pass for each go.
- A take of another scene: no passes (a common word or two isn't a pass).
- Nearly as written: a long speech said word for word but for a sentence left out has
  its words counted (written, as written, the score) and what differs (the sentence
  left out, marked word by word); the Nearly setting shows it "nearly" at 75% and
  "different" at 95%, kept as lined up, and best over a pass saying it differently. A
  changed word is counted as changed, an added one as added.
- Words taken out of the transcript aren't read; the best reading of a line is a pass
  that says it as written.
- A take of 400 words against a scene of 600 lines up in under 3 seconds.
"""

import argparse
import json
import os
import sys
import time

sys.path[:0] = [os.path.dirname(os.path.abspath(__file__)), os.path.join(os.path.dirname(os.path.abspath(__file__)), "editbrain_api")]
from check_media import fresh_library  # noqa: E402
from editbrain.client import Engine, test_media  # noqa: E402

SOURCE = test_media("m7s/src/cam.mov")
LIBRARIES = test_media("m7h")
EACH = 0.05  # seconds a word

LINES = [("JANE", "You said you'd be home by nine."),  # line 3
         ("TOM", "The traffic on the bridge was terrible tonight."),  # 5
         ("JANE", "It is always the bridge with you."),  # 7
         ("TOM", "Then come with me next time and see.")]  # 9


def fountain(speeches):
    """A scene numbered 1: its heading (line 0), an action (1), then a character and
    their speech for each of `speeches`."""
    return "INT. KITCHEN - NIGHT #1#\n\nRain on the window.\n\n" + "".join(f"{who}\n{said}\n\n" for who, said in speeches)


def statuses(p):
    return {int(ln): r["status"] for ln, r in p["lines"].items()}


class Check:
    def __init__(self):
        self.failures = []

    def expect(self, ok, what):
        print(f"  {'ok' if ok else 'FAIL'}: {what}", flush=True)
        if not ok:
            self.failures.append(what)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    a = ap.parse_args()
    os.makedirs(a.dir, exist_ok=True)
    c = Check()
    e = Engine()
    kept = e.preferences("page.nearly").get("page.nearly")
    e.set_preference("page.nearly", remove=True)
    try:
        cases(c, e, a.dir)
    finally:
        e.set_preference("page.nearly", kept, remove=kept is None)
        e.close_project()
    print("PASS" if not c.failures else f"FAIL ({len(c.failures)})")
    return 1 if c.failures else 0


def cases(c, e, dirpath):
    library = fresh_library(LIBRARIES)
    jobs = [j["job"] for j in e.ingest(library, [SOURCE], transcribe=False, faces=False)]
    t0 = time.time()
    while time.time() - t0 < 300 and not all(j.state in ("done", "rejected", "failed") for j in e.status().ingest if j.library == library and j.job in jobs):
        time.sleep(0.2)
    m = e.list_media(library)[0]
    transcript = os.path.join(library, "transcripts", f"{m.id}.json")
    os.makedirs(os.path.dirname(transcript), exist_ok=True)
    path = os.path.join(dirpath, "align.ebp")
    e.close_project()
    for ext in ("", "-wal", "-shm"):
        if os.path.exists(path + ext):
            os.remove(path + ext)
    e.open_project(path)
    clip = e.add_clip("1A-1", m.key)
    e.load_script(text=fountain(LINES))
    e.add_scene_takes("1", [clip])
    stamp = [0]

    def take(text, removed=()):
        """The take says `text` (a word every EACH seconds, those `removed` taken out of
        its transcript): lined up, its passes as the engine reads them back."""
        words = [{"text": w, "start": round(1 + k * EACH, 3), "end": round(1 + (k + 0.8) * EACH, 3), "p": 0.9, **({"removed": True} if k in removed else {})}
                 for k, w in enumerate(text.split())]
        with open(transcript, "w", encoding="utf-8") as f:
            json.dump({"model": "check", "language": "en", "words": words}, f)
        stamp[0] += 2  # a time of its own for each: the engine reads a transcript again when its file's time changes
        os.utime(transcript, (time.time(), 1_700_000_000 + stamp[0]))
        e.index_words([m.key])  # changed by hand, said so: lined up again by the engine
        e.wait_line_up(timeout=60)
        return e.scene_takes("1")["takes"][0]

    whole = " ".join(said for _, said in LINES)
    everything = {3: "as written", 5: "as written", 7: "as written", 9: "as written"}

    print("== as written, after the slate")
    t = take("scene thirty six take one action " + whole)
    ps = t["passes"]
    said = e.words(clip=clip)["words"]
    c.expect(len(ps) == 1 and statuses(ps[0]) == everything, f"one pass, every line as written ({[statuses(p) for p in ps]})")
    c.expect(ps and ps[0]["first"] == 6 and ps[0]["start"] == said[6]["start"], f"it starts at the first line's first word, the slate left out ({ps and ps[0]['first']})")
    c.expect(ps and ps[0]["lines"]["5"]["said"] == "The traffic on the bridge was terrible tonight.", "what was said for a line kept")

    print("== a restart")
    ps = take("You said you'd be sorry sorry " + whole)["passes"]
    c.expect(len(ps) == 2 and ps[0]["lines"].get("3", {}).get("status") == "stopped" and statuses(ps[1]) == everything,
             f"two passes: the first stopped in line 1, the second whole ({[statuses(p) for p in ps]})")
    c.expect(len(ps) == 2 and ps[1]["first"] == 6, f"the second from its 'You' ({ps[1]['first'] if len(ps) == 2 else None})")

    print("== differently, and skipped")
    ps = take("You told me you'd be home by nine. The traffic on that bridge was really terrible. Then come with me next time and see.")["passes"]
    st = statuses(ps[0]) if ps else {}
    c.expect(len(ps) == 1 and st.get(3) == "different" and st.get(5) == "different" and st.get(7) == "skipped" and st.get(9) == "as written",
             f"changed words: different; line 3 not said: skipped ({st})")
    c.expect(ps and ps[0]["lines"]["3"]["said"] == "You told me you'd be home by nine.", f"what was said instead ({ps and ps[0]['lines']['3']['said']})")
    r3 = ps[0]["lines"]["3"] if ps else {}
    kinds = [d["kind"] for d in r3.get("diffs", [])]
    c.expect(r3.get("written") == 7 and "changed" in kinds and r3.get("marks", {}).get("changed"),
             f"line 1 counted: 7 words written, a word changed and marked ({r3.get('written')}, {r3.get('diffs')}, {r3.get('marks')})")
    r5 = ps[0]["lines"]["5"] if ps else {}
    c.expect(any(d["kind"] == "added" and d["said"] == "really" for d in r5.get("diffs", [])), f"line 2: “really” added ({r5.get('diffs')})")

    print("== a pick-up")
    ps = take("pick up from it is, action. It is always the bridge with you. Then come with me next time and see.")["passes"]
    c.expect(len(ps) == 1 and set(statuses(ps[0])) == {7, 9} and ps[0]["covers"] == [7, 9], f"lines 3 and 4 only ({[statuses(p) for p in ps]})")

    print("== a line done again and again")
    l2 = LINES[1][1]
    ps = take(f"{l2} {l2} again from the top {l2}")["passes"]
    c.expect(len(ps) == 3 and all(statuses(p) == {5: "as written"} for p in ps), f"a pass for each go ({[statuses(p) for p in ps]})")

    print("== ad libs")
    ps = take("You said you'd be home by nine. oh come on you always do this to me every single time The traffic on the bridge was terrible tonight. "
              "It is always the bridge with you. Then come with me next time and see.")["passes"]
    libs = ps[0].get("ad_libs") if ps else []
    c.expect(len(ps) == 1 and statuses(ps[0]) == everything, f"an ad lib between lines: still one pass, the lines as written ({[statuses(p) for p in ps]})")
    c.expect(libs and libs[0]["after"] == 3 and libs[0]["said"] == "oh come on you always do this to me every single time",
             f"the ad lib kept, after line 1, what was said ({libs})")
    c.expect(ps and "1 ad lib" in ps[0]["summary"], f"said in the pass's few words ({ps and ps[0]['summary']})")

    print("== resets")
    ps = take("You said you'd be sorry You said you'd be home by nine. The traffic on the oh hang on The traffic on the bridge was "
              "terrible tonight. It is always the bridge with you. let me go again It is always the bridge with you. Then come with me next time and see.")["passes"]
    c.expect(len(ps) == 4 and ps[-1]["lines"].get("9", {}).get("status") == "as written",
             f"three resets: four passes, the last ending as written ({[statuses(p) for p in ps]})")

    print("== another scene")
    c.expect(take("Where did you put the keys? I left them on the table by the door, you know that.")["passes"] == [], "no passes")

    print("== taken out, and the best reading")
    ps = take("You said you'd be um home by nine.", removed=(4,))["passes"]
    c.expect(ps and ps[0]["lines"]["3"]["status"] == "as written", "a word taken out of the transcript isn't read ('um')")
    t = take("You said you would be home by nine. sorry " + whole)
    ps = t["passes"]
    best = next((p for p in ps if p["n"] == t["best"].get("3")), None)
    c.expect(best is not None and best["lines"]["3"]["status"] == "as written", f"line 1's best reading: as written ({best and best['n']})")
    c.expect(ps and ps[-1]["summary"] == "lines 1–4", f"a pass in a few words ({ps and ps[-1]['summary']})")

    print("== nearly as written")
    speech = ("You know what? I think we all just need to take a deep breath here. We're playing right into the voice's hands. "
              "Sure there's been a surprising amount of infidelity in this town.")
    b = e.script()["scenes"][0]["bin"]

    def sig():
        return (e.view(b).get(b, {}).get("page.passes", {}).get(str(clip)) or {}).get("sig")

    was = sig()
    e.load_script(text=fountain([("GUNFIGHTER", speech)]), how="replace")  # its speech is line 3
    e.wait_line_up(timeout=60)
    c.expect(was and sig() not in (None, was) and e.scene_takes("1")["takes"][0]["passes"] is not None,
             f"a new draft's lines: the take lined up again against them by the engine, unasked ({was} then {sig()})")
    said = "You know what? I think we all just need to take a deep breath. Sure there's been a surprising amount of infidelity in this town."
    r = take(said)["passes"][0]["lines"]["3"]
    left = "here. We're playing right into the voice's hands."
    c.expect(r.get("status") == "different" and r.get("written") == 33 and r.get("exact") == 25 and abs(r.get("score", 0) - 25 / 33) < 0.002,
             f"a sentence left out: 25 of 33 words as written, lined up as different ({r.get('status')}, {r.get('exact')}/{r.get('written')}, {r.get('score')})")
    c.expect(r.get("diffs") == [{"kind": "left out", "script": left, "said": ""}] and r.get("marks", {}).get("left out") == list(range(14, 22)),
             f"what differs: that sentence, its words marked ({r.get('diffs')}, {r.get('marks')})")
    e.set_preference("page.nearly", 75)
    p = e.scene_takes("1")["takes"][0]["passes"][0]
    c.expect(p["lines"]["3"]["status"] == "nearly" and p["lines"]["3"]["base"] == "different" and "1 nearly" in p["summary"],
             f"Nearly at 75%: nearly as written ({p['lines']['3']['status']}, {p['summary']})")
    e.set_preference("page.nearly", 95)
    c.expect(e.scene_takes("1")["takes"][0]["passes"][0]["lines"]["3"]["status"] == "different", "at 95%: said differently")
    e.set_preference("page.nearly", 75)
    as_kept = e.view(b).get(b, {}).get("page.passes", {}).get(str(clip), {}).get("passes", [{}])[0].get("lines", {}).get("3", {})
    c.expect(as_kept.get("status") == "different" and "base" not in as_kept and e.scene_takes("1")["takes"][0]["passes"][0]["lines"]["3"]["status"] == "nearly",
             f"kept as lined up, the grading not in it, the shown graded ({as_kept.get('status')})")
    t = take("You know what? I think we need a breath. Sure there's been a lot of cheating in this town. sorry again " + said)
    ps = t["passes"]
    how = [p["lines"].get("3", {}).get("status") for p in ps]
    best = t["best"].get("3")
    c.expect(len(ps) == 2 and how[0] in ("different", "stopped") and how[1] == "nearly" and best == 2, f"nearly is a better reading than different ({how}, best: pass {best})")
    e.set_preference("page.nearly", remove=True)

    print("== a big scene")
    e.load_script(text=fountain([("A", f"line {k} says something about the number {k} here") for k in range(600)]), how="replace")
    words = " ".join(f"line {k} says something about the number {k} here" for k in range(200, 240))
    t0 = time.perf_counter()
    ps = take(words)["passes"]
    secs = time.perf_counter() - t0
    c.expect(len(ps) == 1 and secs < 3.0, f"400 words against 600 lines in {secs:.2f} s, one pass ({len(ps)})")


if __name__ == "__main__":
    sys.exit(main())
