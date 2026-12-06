"""Word tips on the timeline: hovering a clip that has a transcript shows the sentence
said there, the word under the mouse marked.

    .venv/bin/python python/word_tips_check.py --dir /tmp/word-tips

The shell check's camera file cut in on V1 and A1 from its frame 100, with a transcript
written for it into its library (as python/transcribe.py writes them): "Hello there."
from 5.0 to 5.9 s of the file, "How are you?" from 7.0 to 7.9 s.
- Over "there." on A1: the tip is "Hello there.", "there." marked, with the clip's
  name, the track and the word's timecode; on V1, the same (one file, one transcript).
- Over "are": "How are you?", "are" marked. In the pause between the sentences: no tip.
- Each tip is worked out in under 2 ms (it follows the mouse).
- With Settings ▸ Timeline ▸ Word tips off: none.
- The transcript plugin finds the transcript through the library's id, as the tips do.
"""

import argparse
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
import check_media as TS  # noqa: E402  (where a transcript is kept, for writing one)
from editbrain.client import FLICKS_PER_SECOND, Engine  # noqa: E402
from editbrain_shell import layout as L  # noqa: E402
from m7_shell_check import Check, F, LAYOUT, cut  # noqa: E402

WORDS = [("Hello", 5.0, 5.4), ("there.", 5.5, 5.9), ("How", 7.0, 7.2), ("are", 7.3, 7.45), ("you?", 7.5, 7.9)]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--socket")
    a = ap.parse_args()
    os.makedirs(a.dir, exist_ok=True)
    from PySide6 import QtCore, QtWidgets
    from editbrain import registry
    from editbrain_shell.__main__ import dark
    from editbrain_shell.shell import Shell

    c = Check()
    e = Engine(a.socket)
    saved = e.preferences("shell.") | e.preferences("timeline.")
    sh = None
    try:
        seq, clip = cut(e, a.dir)
        tl = e.timeline(seq)
        a1 = next(t for t in tl["tracks"] if t["name"] == "A1")
        media = a1["items"][0]["plays"]["media"]
        path = TS.transcript_path(e, media)
        c.expect(path is not None and "#" in media, f"the library found by its id ({media.split('#')[0][:12]}…)")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"media": media, "model": "check", "language": "en",
                       "words": [{"text": w, "start": s, "end": t, "p": 0.9, "heard": s, "aligned": True} for w, s, t in WORDS],
                       "sentences": [[0, 1], [2, 4]], "pauses": [[0, 5.0], [5.4, 5.5], [5.9, 7.0], [7.2, 7.3], [7.45, 7.5], [7.9, 9]]}, f)
        e.set_preference("timeline.word_tips", remove=True)

        app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
        dark(app)

        def settle(secs=0.3):
            t0 = time.perf_counter()
            while time.perf_counter() - t0 < secs:
                app.processEvents()
                time.sleep(0.005)

        e.set_preference(LAYOUT, L.default())
        e.set_monitor("record")
        e.play_sequence(seq)
        e.pause()
        sh = Shell(e)
        settle(1.5)
        tw = sh.widgets["timeline"].instance
        tw.zoom_fit()
        settle(0.3)
        cv = tw.canvas
        it = a1["items"][0]

        def at(track, secs):
            """The point over the file's `secs` on `track`."""
            t = it["start"] + round(secs * FLICKS_PER_SECOND) - it["source_in"]
            top, lh = next((top, lh) for tr, top, lh in cv.lanes() if tr["name"] == track)
            return QtCore.QPoint(round(cv.x_of(t)), round(top + lh / 2))

        print("== tips")
        ms = []
        for track in ("A1", "V1"):
            t0 = time.perf_counter()
            tip = cv.word_tip(at(track, 5.7)) or ""
            ms.append((time.perf_counter() - t0) * 1000)
            c.expect("Hello <b><u>there.</u></b>" in tip and track in tip and "cam" in tip,
                     f"over \"there.\" on {track}: Hello there., it marked, the clip, track and timecode ({tip[:90]})")
        tip = cv.word_tip(at("A1", 7.38)) or ""
        c.expect("How <b><u>are</u></b> you?" in tip, f"over \"are\": How are you?, it marked ({tip[:60]})")
        c.expect(cv.word_tip(at("A1", 6.45)) is None, "in the pause between the sentences: no tip")
        for _ in range(50):
            t0 = time.perf_counter()
            cv.word_tip(at("A1", 7.6))
            ms.append((time.perf_counter() - t0) * 1000)
        c.expect(max(ms[2:]) < 2, f"worked out in under 2 ms ({max(ms[2:]):.2f} ms at most)")

        print("== the setting")
        e.set_preference("timeline.word_tips", False)
        settle(0.5)
        c.expect(cv.word_tip(at("A1", 5.7)) is None, "Word tips off: none")
        e.set_preference("timeline.word_tips", remove=True)
        settle(0.5)

        print("== the plugin")
        registry.load(os.path.join(HERE, "plugins"))
        said = registry.run("transcript.text", e, sequence=seq)
        c.expect("Hello there." in str(said) and "How are you?" in str(said), f"transcript.text finds it by the library's id ({str(said)[:60]})")
    finally:
        if sh is not None:
            sh.quit()
        for k, v in saved.items():
            e.set_preference(k, v)
        e.close_project()
    print(f"Word tips check: {'PASS' if not c.failures else 'FAIL'}")
    sys.exit(1 if c.failures else 0)


if __name__ == "__main__":
    main()
