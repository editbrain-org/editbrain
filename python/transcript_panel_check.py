"""The Transcript panel: the words of what the active monitor shows, taken out, typed
over, brought back, suspects found, undone; and a word's right-click in the timeline.

    .venv/bin/python python/transcript_panel_check.py --dir /tmp/transcript-panel

The shell check's camera file cut in on V1 and A1 from its frame 100, with a transcript
written for it into its library: "Hello there." at 5.0-5.9 s of the file, "How are
you?" at 7.0-7.9 s, both loud, and "Thanks" at 8.5 s in near-silence.
- Window ▸ Transcript opens it on the record monitor: the six words, under the clip's
  name, the sequence's name at the top. Clicking "How" chooses it and leaves the
  playhead; double-clicking it puts the record playhead on it.
- Mark in/out on "there. How are": in and out on the sequence, each in the pause beside
  them, on frames, no word clipped. Padding 2 frames before and after "How": 2
  frames each side; 48 frames: stopped at "there." before it and "are" after.
- The search box: "how are" found once, How and are chosen, the playhead left where it
  was; "you" twice is not: once; F3 wraps round. Cadence off: the words evenly spaced, no
  pause lengths; on again: the long pause before Thanks shows its length.
- Editing from the panel: with the record monitor shown, Lift, Delete, Clear marks and
  Select all pauses are on. Auto mark: choosing How are you? marks them at once, as
  Mark in/out would; Clear marks clears them; off, choosing marks nothing. Select all
  pauses chooses the two long ones (before How and before Thanks); Ctrl+click on one
  drops it and adds it back; Insert is off while pauses are chosen. Delete takes both
  out, one mark and extract after another, the sequence shorter by just those spans, the
  marks cleared, every word kept; one undo puts them back. Lift leaves them as gaps.
- Fix words off: Delete takes nothing out, saying to turn it on. With it on:
- Delete on "are": taken out in the take's transcript; the timeline's tip over "How
  you?" no longer says "are". Typing over "Hello" (F2, Enter): "Hi", whisper's word
  kept, the box typed in gone; Bring back: as heard.
- Find suspect words: "Thanks" alone, marked and chosen; Delete takes it out.
- Ctrl+Z undoes the last fix, Ctrl+Shift+Z redoes it; each a step of its own.
- Speakers ("Hello there." Speaker 1's, the rest Speaker 2's): a turn marked at Hello
  and at How, each name in its own color; the speaker list shows both. Rename speaker
  on How: Ann, in the take's transcript, at the turn and in the word's tip. Only Ann's
  lines: "hello" not found, "how" found. Spoken by Ann on Hello: three turns; a new
  name (Walter) on there. adds a speaker; each undone. A double-click on a turn's name
  renames it (Bea). Undone: Speaker 2 again, every speaker's lines.
- In the timeline, a clip's right-click over "there." has a Word submenu; its Take it
  out takes that word out.
- With the source monitor showing the clip: its words in the clip's own time.
- 1300 words lay out in under 60 ms.
"""

import argparse
import array
import base64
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

WORDS = [("Hello", 5.0, 5.4), ("there.", 5.5, 5.9), ("How", 7.0, 7.2), ("are", 7.3, 7.45), ("you?", 7.5, 7.9), ("Thanks", 8.5, 8.8)]
STEP = 0.005


SPEAKER = [0, 0, 1, 1, 1, 1]  # who says each of WORDS: Hello there. Speaker 1, the rest Speaker 2


def write(path, media):
    db = array.array("b", [-90] * int(12 / STEP))
    for _, s, e in WORDS[:5]:
        for k in range(int(s / STEP), int(e / STEP)):
            db[k] = -20
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"media": media, "model": "check", "language": "en",
                   "words": [{"text": w, "start": s, "end": t, "p": 0.9, "heard": s, "aligned": True, "speaker": k} for (w, s, t), k in zip(WORDS, SPEAKER)],
                   "speakers": [{"name": "Speaker 1"}, {"name": "Speaker 2"}],
                   "sentences": [[0, 1], [2, 4], [5, 5]],
                   "pauses": [[0, 5.0], [5.4, 5.5], [5.9, 7.0], [7.2, 7.3], [7.45, 7.5], [7.9, 8.5], [8.8, 12]],
                   "levels": {"step": STEP, "db": base64.b64encode(db.tobytes()).decode()}}, f)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--socket")
    ap.add_argument("--shot", help="save a picture of the panel here")
    a = ap.parse_args()
    os.makedirs(a.dir, exist_ok=True)
    from PySide6 import QtCore, QtWidgets
    from editbrain_shell import actions as A
    from editbrain_shell import words as W
    from editbrain_shell.__main__ import dark
    from editbrain_shell.shell import Shell

    c = Check()
    e = Engine(a.socket)
    prefs_back = TS.preferences_kept(e, "shell.", "timeline.", "transcript.")
    sh = None
    try:
        seq, clip = cut(e, a.dir)
        tl = e.timeline(seq)
        a1 = next(t for t in tl["tracks"] if t["name"] == "A1")
        it = a1["items"][0]
        media = it["plays"]["media"]
        path = TS.transcript_path(e, media)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        write(path, media)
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

        def run(action, **args):
            A.run(A.Context(sh, sh.focused_panel()), {"action": action, "args": args} if args else action)
            settle(0.2)

        def word(i):
            return TS.transcript_at(path)["words"][i]

        print("== the panel")
        run("window.transcript")
        settle(0.8)
        host = sh.widgets.get("transcript")
        p = host.instance if host else None
        seqname = next(q["name"] for q in e.project()["sequences"] if q["id"] == seq)
        texts = [p.word(n)["text"] for n in range(len(p.rows))] if p else []
        c.expect(texts == [w for w, _, _ in WORDS], f"Window ▸ Transcript: the six words ({texts})")
        c.expect(p and p.view.heads and "cam" in p.view.heads[0][1] and seqname in p.what.text(), f"under the clip's name ({p.view.heads[0][1] if p and p.view.heads else ''}; {p.what.text() if p else ''})")
        how = texts.index("How")
        box = p.view.boxes[how]
        from PySide6.QtTest import QTest
        e.seek_frame(0)
        settle(0.3)
        QTest.mouseClick(p.view, QtCore.Qt.MouseButton.LeftButton, QtCore.Qt.KeyboardModifier.NoModifier, box.center().toPoint())
        settle(0.5)
        mon = next(m for m in e.status().monitors if m.monitor == 1)
        c.expect(p.chosen == {how} and mon.frame == 0, f"clicking How: chosen, the playhead left where it was ({mon.frame})")
        box = p.view.boxes[how]  # where the word is now: the panel's width was still settling when it was first asked
        QTest.mouseDClick(p.view, QtCore.Qt.MouseButton.LeftButton, QtCore.Qt.KeyboardModifier.NoModifier, box.center().toPoint())
        settle(0.5)
        mon = next(m for m in e.status().monitors if m.monitor == 1)
        want = p.rows[how]["start"] // F
        c.expect(p.chosen == {how} and mon.frame == want and p.view.findChild(QtWidgets.QLineEdit) is None,
                 f"double-clicking How: the record playhead on its first sound, nothing typed over ({mon.frame}, {want})")

        print("== mark in/out")
        there, are_ = texts.index("there."), texts.index("are")
        p.choose(set(range(there, are_ + 1)), there, cursor=are_)
        run("transcript.mark")
        mi, mo = e.marks(seq)
        first, last = p.rows[there], p.rows[are_]
        c.expect(mi is not None and mo is not None and mi % F == 0 and mo % F == 0, f"marked on frames ({mi}, {mo})")
        # there. ends 5.9 s, How starts 7.0: the in in the pause before there. (5.4-5.5),
        # the out in the pause after are (7.45-7.5).
        c.expect(mi is not None and first["start"] - round(0.2 * FLICKS_PER_SECOND) <= mi <= first["start"],
                 f"the in just before there. ({(first['start'] - (mi or 0)) / FLICKS_PER_SECOND:.3f} s before)")
        c.expect(mo is not None and last["end"] <= mo <= last["end"] + round(0.1 * FLICKS_PER_SECOND),
                 f"the out just after are, before you? ({((mo or 0) - last['end']) / FLICKS_PER_SECOND:.3f} s after)")
        how_r = p.rows[how]
        p.choose({how}, how)
        e.set_preference("transcript.pad_in", 2)
        e.set_preference("transcript.pad_out", 2)
        run("transcript.mark")
        mi, mo = e.marks(seq)
        c.expect(mi is not None and how_r["start"] - 3 * F < mi <= how_r["start"] - 2 * F + F and mo is not None and how_r["end"] + 2 * F - F <= mo < how_r["end"] + 3 * F,
                 f"padding 2 frames: 2 frames each side ({(how_r['start'] - (mi or 0)) / F:.2f}, {((mo or 0) - how_r['end']) / F:.2f})")
        e.set_preference("transcript.pad_in", 48)
        e.set_preference("transcript.pad_out", 48)
        run("transcript.mark")
        mi, mo = e.marks(seq)
        prev_end, next_start = p.rows[how - 1]["end"], p.rows[how + 1]["start"]
        c.expect(mi is not None and prev_end <= mi < prev_end + F and mo is not None and next_start - F < mo <= next_start,
                 f"padding 48 frames: stopped at there. and are ({mi and (mi - prev_end) / F}, {mo and (next_start - mo) / F})")
        e.set_preference("transcript.pad_in", remove=True)
        e.set_preference("transcript.pad_out", remove=True)
        e.set_marks(seq, clear_in=True, clear_out=True)

        print("== search and cadence")
        e.seek_frame(0)
        settle(0.3)
        p.search.setText("how are")
        settle(0.2)
        mon = next(m for m in e.status().monitors if m.monitor == 1)
        c.expect(len(p.matches) == 1 and p.chosen == {texts.index("How"), texts.index("are")} and mon.frame == 0 and p.count.text() == "1 of 1",
                 f"how are: found once, chosen, the playhead stays ({p.matches}, {p.count.text()}, {mon.frame})")
        p.search.setText("thank")
        settle(0.2)
        run("transcript.find_next")
        c.expect(p.matches and p.chosen == {texts.index("Thanks")}, f"thank (typing still): Thanks; F3 wraps to it again ({p.matches})")
        p.search.setText("")
        settle(0.2)
        c.expect(not p.found and p.count.text() == "", "emptied: nothing marked")
        was = p.cadence
        if not was:
            run("transcript.cadence")
        gaps = lambda: [round(p.view.boxes[k + 1].left() - p.view.boxes[k].right()) for k in range(len(p.view.boxes) - 1) if p.view.boxes[k + 1].top() == p.view.boxes[k].top()]
        on = gaps()
        labels_on = [t for _, t in p.view.pauses]
        run("transcript.cadence")
        off = gaps()
        c.expect(not p.cadence and len(set(off)) == 1 and not p.view.pauses, f"Cadence off: evenly spaced, no pause lengths ({off}, {p.view.pauses})")
        run("transcript.cadence")
        c.expect(p.cadence and len(set(on)) > 1 and "0.6s" in labels_on and e.preferences("transcript.").get("transcript.cadence") is True,
                 f"Cadence on: the gaps by the pauses, 0.6 s before Thanks shown, remembered ({on}, {labels_on})")

        print("== editing from the panel")
        from PySide6 import QtTest
        length = lambda: max(t["end"] for t in e.timeline(seq, end=-1)["tracks"])
        b = p.edit_buttons
        c.expect(b["transcript.lift"].isEnabled() and b["transcript.delete"].isEnabled() and b["transcript.select_pauses"].isEnabled()
                 and b["transcript.clear_marks"].isEnabled(), "record shown, cadence on: Lift, Delete, Clear marks and Select all pauses on")
        if not p.auto_mark_box.isChecked():
            run("transcript.auto_mark")
        how, you = texts.index("How"), texts.index("you?")
        p.choose(set(range(how, you + 1)), how, cursor=you)
        settle(0.2)
        want = W.bounds(e, {"sequence": seq}, how, you)
        c.expect(p.auto_mark_box.isChecked() and e.marks(seq) == tuple(want) and e.preferences("transcript.").get("transcript.auto_mark") is True,
                 f"Auto mark: choosing How are you? marks them at once, remembered ({e.marks(seq)}, {want})")
        run("transcript.clear_marks")
        c.expect(e.marks(seq) == (None, None), f"Clear marks: none ({e.marks(seq)})")
        run("transcript.auto_mark")
        p.choose({how}, how)
        settle(0.2)
        c.expect(e.marks(seq) == (None, None), "Auto mark off: choosing marks nothing")
        thanks = texts.index("Thanks")
        run("transcript.select_pauses")
        c.expect(p.chosen_pauses == {how, thanks} and not p.chosen and "2 pauses chosen" in p.said.text(),
                 f"Select all pauses: the 1.1 s before How and the 0.6 s before Thanks, the words let go ({sorted(p.chosen_pauses)}; {p.said.text()})")
        at = lambda k: p.view.pauses[p.view.pause_rows.index(k)][0].center().toPoint()
        QtTest.QTest.mouseClick(p.view, QtCore.Qt.MouseButton.LeftButton, QtCore.Qt.KeyboardModifier.ControlModifier, at(thanks))
        settle(0.1)
        c.expect(p.chosen_pauses == {how}, f"Ctrl+click on the pause before Thanks drops it ({sorted(p.chosen_pauses)})")
        QtTest.QTest.mouseClick(p.view, QtCore.Qt.MouseButton.LeftButton, QtCore.Qt.KeyboardModifier.ControlModifier, at(thanks))
        settle(0.1)
        c.expect(p.chosen_pauses == {how, thanks}, f"and again adds it back ({sorted(p.chosen_pauses)})")
        c.expect(not b["transcript.insert"].isEnabled(), "pauses chosen: Insert off")
        src = {"sequence": seq}
        spans = [(W.bounds(e, src, k - 1, k - 1)[1], W.bounds(e, src, k, k)[0]) for k in (how, thanks)]
        before = length()
        run("transcript.delete")
        settle(0.5)
        gone = sum(o - i for i, o in spans)
        c.expect(length() == before - gone and e.marks(seq) == (None, None) and not p.pause_rows(),
                 f"Delete: both pauses taken out one after the other, {gone / FLICKS_PER_SECOND:.2f} s shorter, the marks cleared, no long pause left ({(before - length()) / FLICKS_PER_SECOND:.2f} s; {p.pause_rows()})")
        texts_after = [p.word(n)["text"] for n in range(len(p.rows))]
        c.expect(texts_after == texts, f"every word kept ({texts_after})")
        e.undo()
        settle(0.5)
        c.expect(length() == before and p.pause_rows() == [how, thanks], f"one undo puts both back ({p.pause_rows()})")
        run("transcript.select_pauses")
        run("transcript.lift")
        settle(0.5)
        c.expect(length() == before and not p.pause_rows(), "Lift: the pauses left as gaps, the length the same")
        e.undo()
        settle(0.5)

        print("== fixes")
        are = texts.index("are")
        p.choose({are}, are)
        said = []
        real_say = sh.say
        sh.say = lambda text, *a, **k: said.append(text)
        run("transcript.remove")
        sh.say = real_say
        c.expect(not word(3).get("removed") and p.fix_button.isVisible() and not p.fix_buttons[0].isVisible(),
                 f"Fix words off: Delete takes nothing out ({said[-1:] if said else ''})")
        run("transcript.fixing")
        c.expect(p.fixing and p.fix_buttons[0].isVisible(), "Fix words on: its buttons shown")
        p.choose({are}, are)
        p.view.setFocus()
        run("transcript.remove")
        c.expect(word(3).get("removed") is True, "Delete on are: taken out in the take's transcript")
        cv = sh.widgets["timeline"].instance.canvas
        top, lh = next((top, lh) for tr, top, lh in cv.lanes() if tr["name"] == "A1")
        x = round(cv.x_of(it["start"] + round(7.6 * FLICKS_PER_SECOND) - it["source_in"]))
        tip = cv.word_tip(QtCore.QPoint(x, round(top + lh / 2))) or ""
        c.expect("How" in tip and "are" not in tip.replace("<b><u>", "").split("you")[0].split("How")[-1], f"the timeline's tip no longer says are ({tip[:70]})")
        p.choose({0}, 0)
        run("transcript.correct")
        ed = p.view.findChild(QtWidgets.QLineEdit)
        if ed is not None:
            ed.setText("Hi")
            ed.returnPressed.emit()
        settle(0.3)
        c.expect(word(0)["text"] == "Hi" and word(0).get("was") == "Hello", f"typing over Hello: Hi, whisper's word kept ({word(0)})")
        c.expect(ed is not None and not ed.isVisible(), "the box typed in gone once Enter keeps it")
        run("transcript.restore")
        c.expect(word(0)["text"] == "Hello" and "was" not in word(0), "Bring back: as heard")

        print("== suspects")
        run("transcript.find_suspects")
        thanks = texts.index("Thanks")
        sus = [i for i in range(len(WORDS)) if word(i).get("suspect")]
        c.expect(sus == [5] and p.chosen == {thanks}, f"Find suspect words: Thanks alone, marked and chosen ({sus}, {sorted(p.chosen)})")
        if a.shot:
            host.grab().save(a.shot)
        run("transcript.remove")
        c.expect(word(5).get("removed") is True and not word(5).get("suspect"), "Delete takes it out")

        print("== undo")
        n = len(e.word_fixes()["undo"])
        run("transcript.undo")
        c.expect(not word(5).get("removed") and word(5).get("suspect") and len(e.word_fixes()["undo"]) == n - 1, "Ctrl+Z: the last fix undone, a step of its own")
        run("transcript.redo")
        c.expect(word(5).get("removed") is True, "Ctrl+Shift+Z: redone")

        print("== the timeline's right-click")
        x = round(cv.x_of(it["start"] + round(5.7 * FLICKS_PER_SECOND) - it["source_in"]))
        got = cv.word_at(QtCore.QPoint(x, round(top + lh / 2)))
        c.expect(got is not None and got["word"] == 1, f"over there.: the word found ({got and got['word']})")
        cv.menu_word = got
        m = cv.clip_menu(cv.item_at(QtCore.QPointF(x, top + lh / 2)), a1, 0)
        sub = next((q.menu() for q in m.q.actions() if q.menu() and q.text().startswith("Word")), None)
        entries = [q.text().split("\t")[0] for q in sub.actions()] if sub else []
        c.expect(sub is not None and "Take it out" in entries, f"a Word submenu: {entries}")
        take = next((q for q in sub.actions() if q.text().startswith("Take it out")), None) if sub else None
        if take:
            take.trigger()
        settle(0.3)
        c.expect(word(1).get("removed") is True, "Take it out takes there. out")
        run("transcript.undo")

        print("== speakers")
        names = lambda: [t[1] for t in p.view.turns]  # noqa: E731
        c.expect(names() == ["Speaker 1", "Speaker 2"] and p.view.turns[0][2] != p.view.turns[1][2],
                 f"a turn at Hello and at How, each its own color ({[(t[1], t[2]) for t in p.view.turns]})")
        c.expect(p.view.boxes[how].left() > p.view.turns[1][0].right() and p.view.boxes[how].top() == p.view.turns[1][0].top(), "How starts its line, after the name")
        c.expect(p.speaker_box.count() == 3 and not p.speaker_box.isHidden(), f"the speaker list: every speaker, and each ({[p.speaker_box.itemText(k) for k in range(p.speaker_box.count())]})")
        p.choose({how}, how)
        run("transcript.rename_speaker", name="Ann")
        c.expect(TS.transcript_at(path)["speakers"][1]["name"] == "Ann" and names() == ["Speaker 1", "Ann"] and "Spoken by Ann" in p.word_tip(how),
                 f"Rename speaker on How: Ann, in the transcript, at the turn, in the tip ({names()}, {p.word_tip(how)})")
        run("transcript.only_speaker", name="ann")
        p.search.setText("hello")
        settle(0.2)
        no_hello = not p.matches
        p.search.setText("how")
        settle(0.2)
        c.expect(p.only_speaker == "Ann" and no_hello and len(p.matches) == 1, f"only Ann's lines: hello not found, how found ({p.only_speaker}, {p.matches})")
        p.search.setText("")
        p.choose({0}, 0)
        run("transcript.set_speaker", name="Ann")
        c.expect(word(0)["speaker"] == 1 and names() == ["Ann", "Speaker 1", "Ann"], f"Spoken by Ann on Hello: three turns ({names()})")
        run("transcript.undo")
        c.expect(word(0)["speaker"] == 0 and names() == ["Speaker 1", "Ann"], f"undone ({names()})")
        p.choose({1}, 1)
        run("transcript.set_speaker", name="Walter")
        c.expect(TS.speakers(TS.transcript_at(path)) == ["Speaker 1", "Ann", "Walter"] and word(1)["speaker"] == 2, f"a new name on there.: a speaker added ({TS.speakers(TS.transcript_at(path))})")
        run("transcript.undo")
        c.expect(TS.speakers(TS.transcript_at(path)) == ["Speaker 1", "Ann"] and word(1)["speaker"] == 0, "undone: the speaker taken away again")
        run("transcript.name_from_script")
        refusal = sh.windows[0].statusBar().currentMessage()
        c.expect("lined up with the script" in refusal and names() == ["Speaker 1", "Ann"], f"Name speakers from the script with no take lined up: refused, saying why, nothing changed ({refusal})")
        real_get = QtWidgets.QInputDialog.getText
        QtWidgets.QInputDialog.getText = staticmethod(lambda *a_, **k_: ("Bea", True))
        try:
            QTest.mouseDClick(p.view, QtCore.Qt.MouseButton.LeftButton, QtCore.Qt.KeyboardModifier.NoModifier, p.view.turns[1][0].center().toPoint())
            settle(0.3)
        finally:
            QtWidgets.QInputDialog.getText = real_get
        c.expect(TS.speakers(TS.transcript_at(path))[1] == "Bea" and p.only_speaker == "Bea", f"a double-click on the name renames it, still shown alone ({TS.speakers(TS.transcript_at(path))}, {p.only_speaker})")
        run("transcript.undo")
        run("transcript.undo")
        c.expect(TS.speakers(TS.transcript_at(path)) == ["Speaker 1", "Speaker 2"] and p.only_speaker is None and names() == ["Speaker 1", "Speaker 2"],
                 f"undone: Speaker 2 again, every speaker's lines ({TS.speakers(TS.transcript_at(path))}, {p.only_speaker})")

        print("== the source monitor")
        e.set_monitor("source")
        e.play_clip(clip)
        e.pause()
        settle(1.0)
        rows = [(p.word(n)["text"], round(p.rows[n]["start"] / FLICKS_PER_SECOND, 2)) for n in range(len(p.rows))]
        c.expect(p.role == "source" and rows[:1] == [("Hello", 5.0)] and len(rows) == 6, f"the clip's words in its own time ({rows[:2]})")

        print("== speed")
        keep = p.rows
        p.rows = keep * 217
        t0 = time.perf_counter()
        p.view.lay_out()
        ms = (time.perf_counter() - t0) * 1000
        p.rows = keep
        p.view.lay_out()
        c.expect(ms < 60, f"{len(keep) * 217} words laid out in {ms:.0f} ms (under 60)")
    finally:
        if sh is not None:
            sh.quit()
        prefs_back.put_back()
        e.close_project()
    print(f"Transcript panel check: {'PASS' if not c.failures else 'FAIL'}")
    sys.exit(1 if c.failures else 0)


if __name__ == "__main__":
    main()
