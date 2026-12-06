"""The edit list: lines gathered from a clip and a sequence by their words, reordered,
cut and pasted, words cut out of them, kept with the project, made into a sequence.

    .venv/bin/python python/editlist_check.py --dir /tmp/editlist

The transcript panel check's words on the shell check's camera file ("Hello there." at
5.0-5.9 s, "How are you?" at 7.0-7.9 s, "Thanks" at 8.5 s), its clip cut in from frame 100.
- The source monitor showing the clip, "How are you?" chosen in the Transcript panel:
  Add to edit list opens the Edit list beside it (both seen) with a row of the clip, in
  just before How, out just after you?, the words. "Hello there." then adds a second.
- Who says each row (the transcript panel check's speakers): Speaker 2, then Speaker 1,
  in GetEditList and the Speakers column; only Speaker 1's rows: the first hidden;
  every speaker: both shown.
- The record monitor showing the sequence: "Thanks" added, its source the sequence.
- Follow on: the clip loaded again, "How" (the word after "Hello there.") chosen, the
  playhead staying. A row's words clicked: searched for in the Transcript panel.
- Rows dragged: the order kept. Ctrl+X on the first, Ctrl+V after the last: moved.
- "are" cut out of "How are you?": two rows, How and you?, the first's in and the
  second's out as they were. "How" cut from the start of a row: trimmed.
- The list's own Ctrl+Z undoes the last change; the project's undo is untouched.
- Saved, closed and opened again: the rows are there.
- A row's tracks chosen (A1 only): Make sequence makes a new sequence, one undo step,
  the rows end to end on frames, that row on A1 alone, the sequence's row as the clip's
  own piece (never the sequence nested), and it goes into the record monitor.
- By the API alone: a row by in and out, GetWords' in and out round words, a row by
  words put first, every word cut refused, a move undone with the list's own undo.
- Delete transcript on the Media tab: asks naming the fixed words; deleted; refused for
  a file being transcribed.
"""

import argparse
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
from check_media import stand_in_python  # noqa: E402
import check_media as TS  # noqa: E402  (where a transcript is kept, for writing one)
from editbrain.client import FLICKS_PER_SECOND, Engine  # noqa: E402
from editbrain_shell import layout as L  # noqa: E402
from m7_shell_check import Check, F, LAYOUT, cut  # noqa: E402
from transcript_panel_check import WORDS, write  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--socket")
    ap.add_argument("--shot", help="save a picture of the two panels here")
    a = ap.parse_args()
    os.makedirs(a.dir, exist_ok=True)
    from PySide6 import QtCore, QtTest, QtWidgets
    from editbrain_shell import actions as A
    from editbrain_shell import editlist as EL
    from editbrain_shell.__main__ import dark
    from editbrain_shell.shell import Shell

    c = Check()
    e = Engine(a.socket)
    saved = e.preferences("shell.") | e.preferences("timeline.") | e.preferences("transcript.")
    for k in ("transcript.pad_in", "transcript.pad_out"):
        e.set_preference(k, remove=True)
    sh = None
    try:
        seq, clip = cut(e, a.dir)
        tl = e.timeline(seq)
        it = next(t for t in tl["tracks"] if t["name"] == "A1")["items"][0]
        media = it["plays"]["media"]
        path = TS.transcript_path(e, media)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        write(path, media)
        project = e.project()["path"]

        app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
        dark(app)

        def settle(secs=0.3):
            t0 = time.perf_counter()
            while time.perf_counter() - t0 < secs:
                app.processEvents()
                time.sleep(0.005)

        e.set_preference(LAYOUT, L.default())
        e.set_monitor("source")
        e.play_clip(clip)
        e.pause()
        sh = Shell(e)
        settle(1.5)

        def run(action, **args):
            A.run(A.Context(sh, sh.focused_panel()), {"action": action, "args": args} if args else action)
            settle(0.3)

        def choose(p, first, last):
            texts = [p.word(n)["text"] for n in range(len(p.rows))]
            a_, b_ = texts.index(first), texts.index(last)
            p.choose(set(range(a_, b_ + 1)), a_, cursor=b_)
            return p.rows[a_], p.rows[b_]

        print("== add from a clip")
        run("window.transcript")
        settle(0.8)
        tp = sh.widgets["transcript"].instance
        c.expect(tp.role == "source" and len(tp.rows) == len(WORDS), f"the Transcript panel on the clip ({tp.role}, {len(tp.rows)})")
        first, last = choose(tp, "How", "you?")
        run("editlist.add")
        settle(0.5)
        el = sh.widgets.get("editlist")
        p = el.instance if el else None
        rows = EL.rows(e)
        c.expect(p is not None and el.isVisible() and sh.widgets["transcript"].isVisible(), "the Edit list opened beside the Transcript panel, both seen")
        r = rows[0] if rows else {}
        c.expect(len(rows) == 1 and r.get("source") == {"clip": clip} and r.get("text") == "How are you?",
                 f"a row: the clip, the words ({rows})")
        c.expect(r and first["start"] - 4 * F <= r["in"] <= first["start"] and last["end"] <= r["out"] <= last["end"] + 6 * F,
                 f"in just before How, out just after you? ({r and (r['in'] / FLICKS_PER_SECOND, r['out'] / FLICKS_PER_SECOND)})")
        choose(tp, "Hello", "there.")
        run("editlist.add")
        c.expect([x["text"] for x in EL.rows(e)] == ["How are you?", "Hello there."] and p.table.topLevelItemCount() == 2, "Hello there. added second")

        print("== speakers")
        col = next(k for k in range(p.table.columnCount()) if p.table.headerItem().text(k) == "Speakers")
        said_by = [x["speakers"] for x in EL.rows(e)]
        cells = [p.table.topLevelItem(k).text(col) for k in range(p.table.topLevelItemCount())]
        c.expect(said_by == [["Speaker 2"], ["Speaker 1"]] and cells == ["Speaker 2", "Speaker 1"] and not p.table.isColumnHidden(col),
                 f"who says each row: in GetEditList and the Speakers column ({said_by}, {cells})")
        run("editlist.only_speaker", name="speaker 1")
        hidden = [p.table.topLevelItem(k).isHidden() for k in range(2)]
        c.expect(hidden == [True, False] and p.only_speaker == "Speaker 1" and len(EL.rows(e)) == 2, f"only Speaker 1's rows: the first hidden, not removed ({hidden})")
        run("editlist.only_speaker", name="")
        c.expect(not any(p.table.topLevelItem(k).isHidden() for k in range(2)) and p.only_speaker is None, "every speaker: both shown")

        print("== follow on")
        tp.toggles["transcript.follow_on"].setChecked(True)
        e.set_monitor("record")
        e.play_sequence(seq)
        e.pause()
        settle(0.8)
        tp.choose(set(), None)
        e.set_monitor("source")
        e.play_clip(clip)
        e.pause()
        settle(1.0)
        how = next(n for n in range(len(tp.rows)) if tp.word(n)["text"] == "How")
        mon = next(m for m in e.status().monitors if m.monitor == 2)
        c.expect(tp.role == "source" and tp.chosen == {how}, f"Follow on: the clip loaded, How (after Hello there.) chosen ({sorted(tp.chosen)})")
        c.expect(mon.frame * F < tp.rows[how]["start"] - F, "the playhead left where it was")

        print("== find a row's words")
        t = p.table
        t.clearSelection()
        t.setCurrentItem(t.topLevelItem(0))
        t.topLevelItem(0).setSelected(True)
        run("editlist.find_in_transcript")
        c.expect(tp.search.text() == "How are you?" and len(tp.matches) == 1, f"a row's words searched for in the Transcript panel ({tp.search.text()}, {tp.matches})")
        tp.search.setText("")

        print("== add from a sequence")
        e.set_monitor("record")
        e.play_sequence(seq)
        e.pause()
        settle(1.0)
        c.expect(tp.role == "record", f"the Transcript panel follows the record monitor ({tp.role})")
        choose(tp, "Thanks", "Thanks")
        run("editlist.add")
        rows = EL.rows(e)
        c.expect(len(rows) == 3 and rows[2]["source"] == {"sequence": seq} and rows[2]["text"] == "Thanks", f"Thanks added, from the sequence ({rows[-1:]})")
        if a.shot:
            sh.windows[0].grab().save(a.shot)

        print("== a click in the rows")
        # The rows keep their panel object as .panel: a click finding the panel it is in
        # once took that for the panel's description and failed.
        hook, raised = sys.excepthook, []
        sys.excepthook = lambda *x: raised.append(x[1])
        try:
            sh.focus("transcript")
            settle(0.1)
            QtTest.QTest.mouseClick(t.viewport(), QtCore.Qt.MouseButton.LeftButton, QtCore.Qt.KeyboardModifier.NoModifier, t.visualItemRect(t.topLevelItem(0)).center())
            settle(0.2)
        finally:
            sys.excepthook = hook
        c.expect(not raised and sh.focused == "editlist", f"focuses the Edit list, no error ({raised or sh.focused})")

        print("== reorder, cut and paste")
        ids = [x["id"] for x in EL.rows(e)]
        moved = t.takeTopLevelItem(2)
        t.insertTopLevelItem(0, moved)
        p.reordered()
        settle(0.2)
        c.expect([x["id"] for x in EL.rows(e)] == [ids[2], ids[0], ids[1]], "rows dragged: the order kept")
        t.clearSelection()
        t.topLevelItem(0).setSelected(True)
        t.setCurrentItem(t.topLevelItem(0))
        run("editlist.cut")
        c.expect([x["id"] for x in EL.rows(e)] == [ids[0], ids[1]], "Ctrl+X: cut")
        t.clearSelection()
        t.setCurrentItem(t.topLevelItem(1))
        t.topLevelItem(1).setSelected(True)
        run("editlist.paste")
        texts = [x["text"] for x in EL.rows(e)]
        c.expect(texts == ["How are you?", "Hello there.", "Thanks"], f"Ctrl+V after the last: moved ({texts})")

        print("== cut words")
        before = EL.rows(e)[0]
        t.clearSelection()
        t.setCurrentItem(t.topLevelItem(0))
        t.topLevelItem(0).setSelected(True)
        settle(0.2)
        words = [p.word(n)["text"] for n in range(len(p.rows))]
        c.expect(words == ["How", "are", "you?"], f"the row's words under the list ({words})")
        p.choose({1}, 1)
        p.view.setFocus()
        run("editlist.cut_words")
        rows = EL.rows(e)
        c.expect([x["text"] for x in rows[:2]] == ["How", "you?"] and rows[0]["in"] == before["in"] and rows[1]["out"] == before["out"],
                 f"are cut from the middle: split in two, the ends as they were ({[x['text'] for x in rows]})")
        c.expect(rows[0]["out"] <= rows[1]["in"] and rows[0]["out"] % F == 0 and rows[1]["in"] % F == 0, "each new end on a frame, How's before you?'s")
        hello = rows[2]
        t.clearSelection()
        t.setCurrentItem(t.topLevelItem(2))
        t.topLevelItem(2).setSelected(True)
        settle(0.2)
        p.choose({0}, 0)
        run("editlist.cut_words")
        rows = EL.rows(e)
        c.expect(rows[2]["text"] == "there." and rows[2]["in"] > hello["in"] and rows[2]["out"] == hello["out"], f"Hello cut from the start: trimmed ({rows[2]['text']})")

        print("== its own undo")
        head = e.project()["head"]
        run("editlist.undo")
        c.expect(EL.rows(e)[2]["text"] == "Hello there." and e.project()["head"] == head, "Ctrl+Z: the trim undone, the project's undo untouched")
        run("editlist.redo")
        c.expect(EL.rows(e)[2]["text"] == "there.", "Ctrl+Shift+Z: redone")

        print("== kept with the project")
        keep = EL.rows(e)
        e.save_project()
        e.close_project()
        settle(0.5)
        e.open_project(project)
        settle(1.0)
        c.expect(EL.rows(e) == keep, "saved, closed, opened again: the rows are there")
        c.expect(e.edit_list()["undo"], "and its undo kept while the engine runs")

        print("== make sequence")
        rows = EL.rows(e)
        p.read()
        settle(0.2)
        p.set_tracks(rows[1], ["A1"])
        rows = EL.rows(e)
        run("editlist.make_sequence", name="From the list")
        made = next((s for s in e.project()["sequences"] if s["name"] == "From the list"), None)
        c.expect(made is not None, "Make sequence made From the list")
        if made:
            mt = e.timeline(made["id"])
            by = {tr["name"]: tr["items"] for tr in mt["tracks"]}
            durs = [(r["out"] - r["in"]) // EL.frame_of(r) * EL.frame_of(r) for r in rows]
            v, a1 = by.get("V1", []), by.get("A1", [])
            c.expect(len(a1) == len(rows) and len(v) == len(rows) - 1, f"every row on A1, all but the A1-only row on V1 ({len(v)}, {len(a1)})")
            starts = [x["start"] for x in a1]
            want = [sum(durs[:k]) for k in range(len(durs))]
            c.expect(starts == want and all(s % F == 0 for s in starts), f"end to end on frames ({starts}, {want})")
            last = a1[-1]
            c.expect((last.get("source") or {}).get("Clip", {}).get("clip") == clip, f"the sequence's row comes in as the clip's own piece, never nested ({last.get('source')})")
            c.expect(e.project()["undo"] and "From the list" in e.project()["undo"], f"one undo step ({e.project()['undo']})")
            mon = next(m for m in e.status().monitors if m.monitor == 1)
            c.expect(mon.sequence == made["id"], "in the record monitor")
            e.undo()
            c.expect(not any(s["name"] == "From the list" for s in e.project()["sequences"]) and EL.rows(e) == rows,
                     "undone: the sequence gone, the list as it was")

        print("== by the API alone")
        e.edit_list_clear()
        got = e.edit_list_add(clip=clip, mark_in=5 * FLICKS_PER_SECOND, mark_out=6 * FLICKS_PER_SECOND)
        rid = got["added"][0]
        c.expect([r["text"] for r in got["rows"]] == ["Hello there."], f"a row by in and out: its words ({[r['text'] for r in got['rows']]})")
        w = e.words(clip=clip, first=2, last=4)
        c.expect(w["words"][2]["text"] == "How" and w["in"] < w["words"][2]["start"] and w["out"] > w["words"][4]["end"], "GetWords: the words, and in and out round How are you?")
        got = e.edit_list_add(clip=clip, first=2, last=4, at=0)
        c.expect([r["text"] for r in got["rows"]] == ["How are you?", "Hello there."], "a row by words, put first")
        try:
            e.edit_list_cut_words(rid, [0, 1])
            c.expect(False, "cutting every word of a row: refused")
        except Exception as ex:  # noqa: BLE001
            c.expect("every word" in str(ex), f"cutting every word of a row: refused ({ex})")
        got = e.edit_list_move([rid], 0)
        c.expect([r["text"] for r in got["rows"]] == ["Hello there.", "How are you?"] and got["undo"] == "Reorder the edit list", "moved first; undo names it")
        got = e.edit_list_undo()
        c.expect([r["text"] for r in got["rows"]] == ["How are you?", "Hello there."] and got["redo"] == "Reorder the edit list", "undone")

        print("== the questions asked")
        # Each dialog asking a name, a word or a folder is given the shell's window: they
        # once asked the shell for a .window it never had, and said so instead of asking.
        from editbrain_shell import words as W
        from editbrain_shell import choosers as CH
        said, parents = [], []
        real = (sh.say, sh.ask, QtWidgets.QInputDialog.getText, CH.folder)
        sh.say = lambda text: said.append(text) or real[0](text)
        sh.ask = lambda text, choices: "choose"
        QtWidgets.QInputDialog.getText = lambda parent, *x, **k: parents.append(parent) or ("Asked for", True)
        # The folder chooser, inside the window it's given (else the first).
        CH.folder = lambda ctx, title, start=None, over=None: parents.append(over.window() if over is not None else ctx.shell.windows[0]) or ""
        try:
            run("editlist.make_sequence")
            run("transcript.correct_word", media=media, word=0)
            corrected = e.transcript(media)["words"][0]["text"]
            run("transcript.restore_word", media=media, word=0)
            W.choose_tools(A.Context(sh, sh.focused_panel()), "no transcriber here")
        finally:
            sh.say, sh.ask, QtWidgets.QInputDialog.getText, CH.folder = real
        made = [q["name"] for q in e.project()["sequences"] if q["name"] == "Asked for"]
        c.expect(len(parents) == 3 and all(isinstance(w, QtWidgets.QWidget) for w in parents),
                 f"Make sequence, Correct the word and the tools folder each asked over a window ({[type(w).__name__ for w in parents]})")
        c.expect(made and corrected == "Asked for", f"and what was given was used: the sequence made, the word typed over ({made}, {corrected!r})")
        c.expect(not [t for t in said if "attribute" in t], f"nothing said went wrong ({[t for t in said if 'attribute' in t]})")

        print("== delete transcript")
        e.fix_words([{"media": media, "index": 3, "removed": True}])
        asked = []
        real_ask = sh.ask
        sh.ask = lambda text, choices: asked.append(text) or "delete"
        run("media.delete_transcript", keys=[media])
        sh.ask = real_ask
        c.expect(asked and "1 word taken out or typed over" in asked[0], f"asked first, naming the fixed word ({asked})")
        c.expect(not os.path.exists(path), "deleted")
        c.expect(len(tp.rows) == 0, f"the Transcript panel has no words now ({len(tp.rows)})")
        write(path, media)
        tools = os.path.join(a.dir, "tools")
        stand_in_python(os.path.join(tools, "venv"), "import time\ntime.sleep(30)\n", unix_program="#!/bin/sh\nsleep 30\n")
        tools_was = e.preferences("transcribe.tools").get("transcribe.tools")
        e.set_preference("transcribe.tools", tools)
        e.transcribe([media], again=True)
        time.sleep(0.5)
        try:
            e.delete_transcript([media])
            c.expect(False, "refused while being transcribed")
        except Exception as ex:  # noqa: BLE001
            c.expect("being transcribed" in str(ex) and os.path.exists(path), f"refused while being transcribed ({ex})")
        e.cancel_transcribe([media])
        # Put back as it was, not removed: a setting the run had is not this check's to drop.
        e.set_preference("transcribe.tools", tools_was) if tools_was is not None else e.set_preference("transcribe.tools", remove=True)
    finally:
        if sh is not None:
            sh.quit()
        for k, v in saved.items():
            e.set_preference(k, v)
        e.close_project()
    print(f"Edit list check: {'PASS' if not c.failures else 'FAIL'}")
    sys.exit(1 if c.failures else 0)


if __name__ == "__main__":
    main()
