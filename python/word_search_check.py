"""Searching every clip's words: this machine's word index (SearchWords, IndexWords) and
the Transcript panel's Every clip.

    .venv/bin/python python/word_search_check.py --dir /tmp/word-search

The shell check's camera file, ingested, with a transcript written for it: "Where's the
money, Lebowski? The money." with "um" taken out after "Where's". Two clips play it, Cam
and Cam 2, in a bin Dailies.
- IndexWords, then SearchWords "where's the money": a run in each clip, its rows and its
  in and out as GetWords marks round the same rows; "the money" twice in each; "the mon"
  (the last word a prefix) as many; "um the" nothing (taken out); case and punctuation
  aside ("WHERES THE MONEY" is not "where's", so nothing).
- Who speaks: "Where's the money, Lebowski?" is Speaker 1's, "The money." The Dude's.
  "the money" said by the dude (case aside): one run in each clip, The money.; by
  Speaker 1: one in each, the first; each run says who says it; nobody says it as
  "Walter".
- Status says it's indexed.
- A word fixed through the shell's words module ("Lebowski?" typed over as "dude"):
  found at once by its new word, no longer by its old; undone, the old again.
- The project closed and opened again (no bin read): found, and only Dailies read.
- The Transcript panel offscreen: Every clip on, "the money" typed: four runs listed with
  the clip's names and who says each; choosing the second loads Cam in the source
  monitor, marked at its in and out, the words chosen in the panel; F3 the next. Only
  the Dude's lines: his runs alone, in every clip and in the panel.
"""

import argparse
import json
import os
import shutil
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
import check_media as TS  # noqa: E402  (where a transcript is kept, for writing one)
from editbrain.client import Engine  # noqa: E402
from m7_shell_check import Check, F, cut  # noqa: E402

WORDS = [("Where's", 5.0, 5.3, False), ("um", 5.35, 5.5, True), ("the", 5.6, 5.7, False), ("money,", 5.8, 6.1, False),
         ("Lebowski?", 6.2, 6.8, False), ("The", 7.5, 7.6, False), ("money.", 7.7, 8.0, False)]


def write(path, media):
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"media": media, "model": "check", "language": "en",
                   "words": [{"text": w, "start": s, "end": t, "p": 0.9, "heard": s, "aligned": True, "speaker": int(n >= 5), **({"removed": True} if out else {})}
                             for n, (w, s, t, out) in enumerate(WORDS)],
                   "speakers": [{"name": "Speaker 1"}, {"name": "The Dude"}],
                   "sentences": [[0, 4], [5, 6]],
                   "pauses": [[0, 5.0], [5.3, 5.35], [5.5, 5.6], [5.7, 5.8], [6.1, 6.2], [6.8, 7.5], [7.6, 7.7], [8.0, 12]]}, f)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--socket")
    a = ap.parse_args()
    os.makedirs(a.dir, exist_ok=True)
    c = Check()
    e = Engine(a.socket)
    saved = e.preferences("transcript.")
    sh = None
    try:
        seq, cam = cut(e, a.dir)
        a1 = next(t for t in e.timeline(seq)["tracks"] if t["name"] == "A1")
        media = a1["items"][0]["plays"]["media"]
        cam2 = e.add_clip("Cam 2", media)
        dailies = e.add_object("editbrain.bin", {"editbrain.name": "Dailies", "editbrain.contents": [cam, cam2]})
        e.set_property(cam, "editbrain.name", "Cam")
        path = TS.transcript_path(e, media)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        write(path, media)
        e.index_words([media])

        print("== searching")
        got = e.search_words("where's the money")
        hits = got["hits"]
        c.expect(sorted(h["name"] for h in hits) == ["Cam", "Cam 2"], f"a run in each clip ({[(h['name'], h['text']) for h in hits]})")
        for h in hits:
            w = e.words(clip=h["clip"], first=h["first"], last=h["last"])
            c.expect((h["in"], h["out"]) == (w["in"], w["out"]) and h["text"] == "Where's the money,",
                     f"{h['name']}: rows {h['first']}-{h['last']}, in and out as GetWords marks them ({h['in'] // F}-{h['out'] // F}; {w['in'] // F}-{w['out'] // F}), {h['text']!r}")
        c.expect(len(e.search_words("the money")["hits"]) == 4, "\"the money\" twice in each")
        c.expect(len(e.search_words("the mon")["hits"]) == 4, "the last word a prefix")
        c.expect(not e.search_words("um the")["hits"], "a word taken out is not said")
        c.expect(len(e.search_words("THE MONEY!")["hits"]) == 4 and not e.search_words("wheres the money")["hits"], "case and punctuation aside")
        dude = e.search_words("the money", speaker="the dude")["hits"]
        c.expect(sorted(h["name"] for h in dude) == ["Cam", "Cam 2"] and all(h["text"] == "The money." and h["speaker"] == "The Dude" for h in dude),
                 f"said by the dude: The money., in each clip ({[(h['name'], h['text'], h['speaker']) for h in dude]})")
        first = e.search_words("the money", speaker="Speaker 1")["hits"]
        c.expect(len(first) == 2 and all(h["text"] == "the money," and h["speaker"] == "Speaker 1" for h in first),
                 f"said by Speaker 1: the first, in each clip ({[(h['text'], h['speaker']) for h in first]})")
        c.expect(not e.search_words("the money", speaker="Walter")["hits"], "nobody called Walter says it")
        st = e.status()
        c.expect(st.words_indexed >= 1, f"status: {st.words_indexed} indexed, {st.words_pending} to look at")

        print("== fixing a word")
        from editbrain_shell import words as W
        leb = next(i for i, w in enumerate(WORDS) if w[0] == "Lebowski?")
        e.fix_words([{"media": media, "index": leb, "text": "dude"}], "type over")
        c.expect(len(e.search_words("money dude")["hits"]) == 2 and not e.search_words("lebowski")["hits"], "typed over: found at once by its new word, not its old")
        e.undo_word_fix()
        c.expect(len(e.search_words("lebowski")["hits"]) == 2, "undone: the old word again")

        print("== a project opened again")
        proj = e.status().project_path if hasattr(e.status(), "project_path") else os.path.join(a.dir, "shell.ebp")
        e.close_project()
        e.open_project(proj)
        before = e.project()["read"]["bins"]
        hits = e.search_words("the money")["hits"]
        after = e.project()["read"]["bins"]
        c.expect(len(hits) == 4 and before == 0 and after == 1, f"found, with only Dailies read ({before} bins read before, {after} after)")

        print("== the Transcript panel")
        from PySide6 import QtWidgets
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

        e.set_preference(LAYOUT, L.default())
        e.set_preference(W.EVERY_CLIP, remove=True)
        sh = Shell(e)
        settle(1.5)
        A.run(A.Context(sh, sh.focused_panel()), "window.transcript")
        settle(0.8)
        p = sh.widgets["transcript"].instance
        p.toggles[W.EVERY_CLIP].click()
        settle(0.3)
        c.expect(p.every_clip and W.toggle_on(e, W.EVERY_CLIP), "Every clip on, and kept")
        p.search.setText("the money")
        settle(0.6)
        heads = [p.hits.item(k).text().split(":")[0] for k in range(p.hits.count())]
        names = [x.split(" (")[0] for x in heads]
        c.expect(p.hits.isVisible() and sorted(names) == ["Cam", "Cam", "Cam 2", "Cam 2"], f"four runs listed with their clips' names ({names}; {p.count.text()!r})")
        c.expect(sorted(x.split(" (")[-1] for x in heads) == ["Speaker 1)", "Speaker 1)", "The Dude)", "The Dude)"], f"and who says each ({heads})")
        k = next(k for k in range(p.hits.count()) if p.found_all[k]["name"] == "Cam")
        h = p.found_all[k]
        p.hits.itemClicked.emit(p.hits.item(k))
        settle(1.0)
        src = next(m for m in e.status().monitors if m.monitor == 2)
        mi, mo = e.marks(cam)
        chosen = sorted(p.chosen)
        c.expect(src.clip == cam and (mi, mo) == (h["in"], h["out"]), f"chosen: Cam in the source monitor, marked at its in and out ({src.clip}, {mi}-{mo}; {h['in']}-{h['out']})")
        c.expect(p.role == "source" and chosen == list(range(h["first"], h["last"] + 1)), f"the words chosen in the panel ({chosen}; rows {h['first']}-{h['last']})")
        p.find_step(1)
        settle(0.8)
        c.expect(p.hit == (k + 1) % p.hits.count() and p.hits.currentRow() == p.hit, f"F3: the next ({p.hit})")
        p.show_only_speaker("the dude")
        settle(0.6)
        texts = sorted(h["text"] for h in p.found_all)
        c.expect(p.only_speaker == "The Dude" and texts == ["The money.", "The money."] and p.matches and all(p.rows[n]["index"] >= 5 for m in p.matches for n in m),
                 f"only the Dude's lines: his runs in every clip, and here ({texts}, {p.matches})")
        p.show_only_speaker("")
    finally:
        if sh is not None:
            sh.close()
        for k in ("transcript.every_clip",):
            if k in saved:
                e.set_preference(k, saved[k])
            else:
                e.set_preference(k, remove=True)
    print(f"Word search check: {'PASS' if not c.failures else 'FAIL'}")
    sys.exit(1 if c.failures else 0)


if __name__ == "__main__":
    main()
