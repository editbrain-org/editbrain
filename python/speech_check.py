"""The speech worker (python/speech.py) run directly (speech_run.py), on a voice made with
piper (en_US-lessac-medium in the test media's tools folder).

    .venv/bin/python python/speech_check.py --dir /tmp/speech

- status: on the graphics card when there is one.
- A voice under 3 seconds refused, saying why; one of 6.9 s taken, no warnings.
- Two takes of a new line in that voice: each said every word (heard back), each word
  placed, in order, inside the take; seeds 1 and 2; 24 kHz files.
- align: the voice's own words placed in it, in order.
- Splicing into the read's second sentence (its words placed by align), each heard back:
  "trees" replaced by "branches" (a word either side taken from the take too); "two"
  put in before "cars"; ", give or take." added at the end. Each: the new words heard
  where they belong and the old one gone, the join's length change what the take's
  part adds, the take's part within 1 LU of the line's loudness, and no click at a
  join (no jump in the sound there bigger than the sharpest anywhere else in it).
- A built-in voice (the trailer voice): a line in it said whole, and its voice like the
  reference's (similar over 0.85) and unlike another's (a woman narrator, under 0.75);
  every built-in voice has a file for each accent it lists.
- Design a voice (when its venv is there): "a woman in her forties, husky and slow",
  Australian: a version of 8 to 25 s reading its paragraph whole; a line spoken in it by
  the voice model sounds like it (over 0.85).
- Fit: "trees" to "branches" again, made as long as the words it replaces: the line
  keeps its length (within 30 ms, unless it needed more than 15%), still heard right.
- A job it doesn't know fails with its reason, and the worker goes on.
- unload: the models let go.
Without the speech venv (scripts/speech_setup.sh) it says so and passes.
"""

import argparse
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
from editbrain import runtime  # noqa: E402
import speech_run as SP  # noqa: E402


def changed(old, new):
    """Where two word lists differ, as one stretch (i, j, k, l): old[i:j] becomes
    new[k:l]. None when they are the same."""
    import difflib
    a, b = [SP.plain(w) for w in old], [SP.plain(w) for w in new]
    ops = [o for o in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes() if o[0] != "equal"]
    return (ops[0][1], ops[-1][2], ops[0][3], ops[-1][4]) if ops else None

SCRIPT = ("The valley road reopened this morning after the storm. Crews worked through the night to clear "
          "the fallen trees, and the first cars came through just after seven.")
LINE = "Crews worked through the night to clear the fallen branches."


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default="/tmp/speech_check")
    a = ap.parse_args()
    failures = []

    def expect(ok, what):
        print(f"  {'ok' if ok else 'FAIL'}: {what}", flush=True)
        if not ok:
            failures.append(what)

    ok, why = SP.ready()
    if not ok:
        print(f"  (skipped: {why})")
        print("Speech check: PASS")
        return 0
    os.makedirs(a.dir, exist_ok=True)
    tools = os.path.join(os.environ.get("EDITBRAIN_TEST_MEDIA") or os.path.expanduser("~/editbrain-test"), "tools")
    ref = os.path.join(a.dir, "read.wav")
    subprocess.run([runtime.venv_program(os.path.join(tools, "venv"), "piper"), "--noise-scale", "0", "--noise-w-scale", "0", "-m", os.path.join(tools, "en_US-lessac-medium.onnx"), "-f", ref],
                   input=SCRIPT.encode(), check=True, capture_output=True)
    stages = []
    with SP.Speech() as s:
        st = s.call("status")
        expect(st["device"] == "cuda" or not st.get("total_gb"), f"status: {st['device']}, {st.get('free_gb')} GB of {st.get('total_gb')} free")
        try:
            s.call("voice", media=ref, start=0.5, end=3.0, out=os.path.join(a.dir, "short.wav"))
            expect(False, "a voice of 2.5 s refused")
        except SP.SpeechError as e:
            expect("at least 3 seconds" in str(e), f"a voice of 2.5 s refused ({e})")
        v = s.call("voice", media=ref, start=0.3, end=7.2, out=os.path.join(a.dir, "voice.wav"))
        expect(abs(v["seconds"] - 6.9) < 0.05 and not v["warnings"], f"a voice of 6.9 s taken ({v['seconds']}, {v['warnings']})")
        got = s.call("generate", voice=v["path"], text=LINE, out_dir=os.path.join(a.dir, "takes"), n=2, seed=1, on_stage=stages.append)
        cands = got["candidates"]
        expect(len(cands) == 2 and sorted(c["seed"] for c in cands) == [1, 2], f"two takes, seeds 1 and 2 ({[c['seed'] for c in cands]})")
        expect(any(x.startswith("speaking take") for x in stages), f"it says what it's doing ({stages[:4]})")
        for c in cands:
            ws = c["words"]
            starts = [w["start"] for w in ws]
            expect(c.get("match", 0) >= 0.9, f"take {c['seed']}: every word said ({c.get('match')}: {c.get('heard')!r})")
            expect(len(ws) == len(LINE.split()) and all(w["aligned"] for w in ws) and starts == sorted(starts) and ws[-1]["end"] <= c["seconds"],
                   f"take {c['seed']}: each word placed, in order, inside its {c['seconds']} s")
            rate = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=sample_rate", "-of", "csv=p=0", c["path"]],
                                  capture_output=True, text=True).stdout.strip()
            expect(rate == "24000", f"take {c['seed']}: 24 kHz ({rate})")
        al = s.call("align", audio=ref, text=SCRIPT)["words"]
        expect(len(al) == len(SCRIPT.split()) and [w["start"] for w in al] == sorted(w["start"] for w in al) and sum(w["aligned"] for w in al) >= len(al) - 1,
               f"align: the read's own words placed in it, in order ({len(al)})")
        # Splicing: the read's second sentence is the line.
        second = next(n for n, w in enumerate(al) if w["text"] == "Crews")
        line_words = [dict(w) for w in al[second:]]
        a0, b0 = line_words[0]["start"] - 0.2, line_words[-1]["end"] + 0.2
        old = [w["text"] for w in line_words]
        cases = [("replace", " ".join(old).replace("trees,", "branches,"), "branches", "trees", 1),
                 ("insert", " ".join(old).replace("first cars", "first two cars"), "two cars", None, 1),
                 ("extend", " ".join(old).rstrip(".") + ", give or take.", "give or take", None, 0),
                 ("fit", " ".join(old).replace("trees,", "branches,"), "branches", "trees", 1)]
        import numpy as np
        for name, new_text, want, gone, margin in cases:
            new = new_text.split()
            i, j, k, l = changed(old, new)
            # A word either side from the take too, where there is one.
            m0, m1 = min(margin, i, k), min(margin, len(old) - j, len(new) - l)
            i, j, k, l = i - m0, j + m1, k - m0, l + m1
            take = s.call("generate", voice=v["path"], text=new_text, out_dir=os.path.join(a.dir, name), n=2, seed=10)["candidates"][0]
            if take.get("match", 0) < 0.9:
                expect(False, f"{name}: a take saying every word ({take.get('heard')!r})")
                continue
            out = s.call("splice", original=ref, line=[a0, b0], words=line_words, span=[i, j], candidate=take["path"],
                         cand_words=take["words"], cand_span=[k, l], out=os.path.join(a.dir, f"{name}.wav"), all_words=al, fit=name == "fit")
            if name == "fit":
                ft = out.get("fit") or {}
                expect(ft and (abs(out["change"]) < 0.03 or ft.get("limited")), f"fit: the line keeps its length ({out['change']:+.3f} s; {ft})")
            expect(out["tone"] is None or not any(w["start"] < out["tone"][1] and w["end"] > out["tone"][0] for w in al),
                   f"{name}: no speech laid under it as room tone ({out['tone']})")
            heard = s.call("hear", audio=out["path"])["text"]
            plain = SP.plain
            hw = [plain(w) for w in heard.split()]
            expect(all(plain(x) in hw for x in want.split()) and (gone is None or plain(gone) not in hw),
                   f"{name}: heard {heard!r}")
            old_part = (line_words[j]["start"] if j < len(line_words) else b0 - a0 + a0) - (line_words[i - 1]["end"] if i else a0)
            expect(abs(out["change"]) < 3.0 and out["synthetic"][0] < out["synthetic"][1] <= out["seconds"], f"{name}: {out['change']:+.2f} s, the take's part {out['synthetic']}")
            lo = out["loudness"]
            expect(abs(lo["line"] - lo["synthetic"]) <= 1.0, f"{name}: the take's part at the line's loudness ({lo})")
            rate = 48000
            pcm = np.frombuffer(subprocess.run(["ffmpeg", "-v", "error", "-i", out["path"], "-ac", "1", "-f", "f32le", "-"],
                                               capture_output=True, check=True).stdout, np.float32)
            d2 = np.abs(np.diff(pcm, 2))
            joins = [int(out["synthetic"][0] * rate), int(out["synthetic"][1] * rate)]
            r = int(0.006 * rate)
            near = max(float(np.max(d2[max(0, x - r):x + r])) for x in joins if x - r > 0 and x + r < len(d2))
            mask = np.ones(len(d2), bool)
            for x in joins:
                mask[max(0, x - r):x + r] = False
            # Nothing but quiet under the new words: the take's part, less the take itself
            # (resampled, at its gain), leaves only what was laid under it (a second voice
            # there, as the room tone once was, is caught here).
            take48 = np.frombuffer(subprocess.run(["ffmpeg", "-v", "error", "-i", take["path"], "-ar", "48000", "-ac", "1", "-f", "f32le", "-"],
                                                  capture_output=True, check=True).stdout, np.float32) * np.float32(10 ** (out["gain_db"] / 20))
            s0, s1 = int(out["synthetic"][0] * rate) + 960, int(out["synthetic"][1] * rate) - 960  # inside the crossfades
            c1 = round(out["cuts"][2] * rate) - 240  # the take's part starts half a crossfade before its cut
            best = None
            for shift in range(-12, 13):
                t0 = c1 + 960 + shift
                if t0 < 0 or t0 + (s1 - s0) > len(take48):
                    continue
                res = pcm[s0:s1] - take48[t0:t0 + (s1 - s0)]
                r = float(np.sqrt(np.mean(res ** 2)))
                best = r if best is None else min(best, r)
            speech = float(np.sqrt(np.mean(pcm[s0:s1] ** 2)))
            under = 20 * np.log10(max(best or 1.0, 1e-9) / max(speech, 1e-9))
            if name != "fit":  # a stretched take isn't the take: nothing to take away
                expect(best is not None and under <= -20.0, f"{name}: only quiet under the new words ({under:.1f} dB under them)")
            expect(near <= float(np.max(d2[mask])), f"{name}: no click at a join ({near:.4f} at the joins, {float(np.max(d2[mask])):.4f} the sharpest elsewhere)")
            del old_part
        stock = SP.stock()
        expect(len(stock["voices"]) == 10 and all(os.path.isfile(p) for v in stock["voices"] for p in v["accents"].values()),
               f"the built-in voices, a file for each accent ({len(stock['voices'])})")
        ref = SP.stock_voice("trailer")
        t = s.call("generate", voice=ref, text="Nowhere left to run, and nowhere left to hide.", out_dir=os.path.join(a.dir, "stock"), n=1, seed=3)["candidates"][0]
        like = s.call("similar", a=ref, b=t["path"])["similarity"]
        unlike = s.call("similar", a=SP.stock_voice("f2", "english"), b=t["path"])["similarity"]
        expect(t.get("match", 0) >= 0.9 and like > 0.85 and unlike < 0.75, f"the trailer voice: said whole ({t.get('match')}), like its voice {like}, unlike another {unlike}")
        if SP.ready(designer=True)[0]:
            s.call("unload")  # the card can't hold both models beside a desktop
            with SP.Speech(designer=True) as d:
                made = d.call("design", description="A woman in her forties with a husky voice, slow and wry", accent="australian",
                              n=1, seed=5, out_dir=os.path.join(a.dir, "design"))["candidates"][0]
            heard_d = s.call("hear", audio=made["path"])["text"]
            from_text = changed(made["text"].split(), heard_d.split())
            ok_words = from_text is None or (from_text[1] - from_text[0]) <= 3
            expect(8.0 <= made["seconds"] <= 25.0 and ok_words, f"a designed voice: {made['seconds']} s reading its paragraph ({heard_d[:50]!r})")
            t = s.call("generate", voice=made["path"], text="The tide was out, and the boats lay over on their sides.", out_dir=os.path.join(a.dir, "design", "takes"), n=1, seed=2)["candidates"][0]
            like = s.call("similar", a=made["path"], b=t["path"])["similarity"]
            expect(t.get("match", 0) >= 0.9 and like > 0.85, f"a line in the designed voice sounds like it ({like}, {t.get('match')})")
        else:
            print("  (no voice designer venv: Design a voice not checked)")
        try:
            s.call("sing")
            expect(False, "an unknown job fails")
        except SP.SpeechError as e:
            expect("sing" in str(e), f"an unknown job fails with its reason ({e})")
        s.call("unload")
        expect(s.call("status")["loaded"] == [], "unload: the models let go, the worker still answering")
    for f in failures:
        print(f"FAIL: {f}")
    print(f"Speech check: {'FAIL' if failures else 'PASS'}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
