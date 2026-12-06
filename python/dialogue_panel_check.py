"""The Dialogue panel (editbrain_shell/kinds/dialogue.py) in the shell.

    .venv/bin/python python/dialogue_panel_check.py --dir /tmp/dialogue_panel

The scene of dialogue_check (a piper take, transcribed by the aligner) in the record
monitor, the playhead on "trees":
- Window ▸ Dialogue opens it on Fix, showing the second sentence; its voices list the
  line's own take and the ten built-in ones.
- "branches" typed for "trees": it says "Replace: trees, → branches,", the word struck
  through.
- Make 3 takes: three takes listed, each joined into the line (a file each), the best
  first; ] chooses the next.
- Put take 1 in: a Synth track with the fixed line on it; the line is followed again.
- Synthetic speech in this sequence…: the fix, not agreed. Sending the sequence asks first
  (Cancel: nothing written; Send it anyway: written).
- Voices: a voice kept from a file (a built-in voice's), named and agreed: listed under
  This project, and in Fix's voices; its Agreed box unticked takes consent back.
- Record my voice builds (its microphones listed) without recording.
- Voice-over: two sentences in the kept voice: a VO track with a clip on it.
- A sentence's marker on it: its right-click offers Say it again and Change the words;
  Say it again puts a new paragraph in its place, one undo step.
Without the speech venv it says so and passes.
"""

import argparse
import os
import shutil
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
from dialogue_check import FL, scene  # noqa: E402
import speech_run as SP  # noqa: E402
import check_media as CM  # noqa: E402
from editbrain.client import Engine  # noqa: E402
from editbrain_shell import layout as L  # noqa: E402
from m7_shell_check import Check, LAYOUT  # noqa: E402

F = FL * 1001 // 24000


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--socket")
    a = ap.parse_args()
    c = Check()
    if not SP.ready()[0]:
        print(f"  (skipped: {SP.ready()[1]})")
        print("Dialogue panel check: PASS")
        return 0
    shutil.rmtree(a.dir, ignore_errors=True)
    os.makedirs(a.dir)
    from PySide6 import QtWidgets
    from editbrain_shell import actions as A
    from editbrain_shell.__main__ import dark
    from editbrain_shell.shell import Shell

    e = Engine(a.socket)
    st = e.status()
    output_was = CM.output_was(st)  # scene() sets the output folder: put back after
    s = SP.Speech()
    sh = None
    try:
        seq, words, _take = scene(e, s, a.dir, "dialogue_panel.ebp")
        s.close()
        app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
        dark(app)

        def settle(secs=0.3):
            t0 = time.perf_counter()
            while time.perf_counter() - t0 < secs:
                app.processEvents()
                time.sleep(0.005)

        def until(test, secs):
            t0 = time.perf_counter()
            while time.perf_counter() - t0 < secs:
                app.processEvents()
                if test():
                    return True
                time.sleep(0.02)
            return False

        trees = next(w for w in words if w["text"].startswith("trees"))
        frame = int((trees["start"] + trees["end"]) / 2 * FL) // F
        e.set_preference(LAYOUT, L.default())
        e.set_monitor("record")
        e.play_sequence(seq)
        e.pause()
        e.seek_frame(frame)
        sh = Shell(e)
        settle(1.5)
        until(lambda: sh.monitor_states["record"].frame == frame, 3.0)

        print("== the panel")
        A.run(A.Context(sh, sh.focused_panel()), "window.dialogue")
        settle(1.0)
        h = sh.widgets.get("dialogue")
        p = h.instance if h else None
        c.expect(p is not None and p.pages.currentIndex() == 0, "Window ▸ Dialogue opens it on Fix")
        if p is None:
            print((getattr(h, "error", None) or ("", ""))[1])
            raise RuntimeError("no panel")
        p.follow_playhead(force=True)
        settle(0.3)
        c.expect(p.line is not None and p.line["text"].startswith("Crews") and p.say.toPlainText() == p.line["text"],
                 f"the line at the playhead, ready to change ({p.line and p.line['text'][:40]!r})")
        labels = [p.fix_voice.itemText(i) for i in range(p.fix_voice.count())]
        c.expect(labels[0].startswith("From the line's own take") and sum("(built in)" in x for x in labels) == 10, f"voices: the take's own and ten built in ({len(labels)})")

        print("== a word changed")
        p.say.setPlainText(p.line["text"].replace("trees,", "branches,"))
        settle(0.2)
        c.expect("Replace: trees, → branches," in p.plan_label.text() and "line-through" in p.line_view.text(), f"it says what changes ({p.plan_label.text()[-80:]!r})")
        p.make_takes()
        c.expect(until(lambda: p.busy is None, 240), "the takes made")
        c.expect(len(p.takes) == 3 and all(os.path.isfile(t["path"]) for t in p.takes) and p.take_list.count() == 3,
                 f"three takes, each joined into the line ({p.status.text()[:80]!r})")
        c.expect(p.takes[0].get("match", 0) >= p.takes[-1].get("match", 0), "the best heard first")
        p.player.play = lambda path: None  # no sound in a check
        if os.environ.get("DIALOGUE_SHOT"):  # a picture of the panel, to look at
            settle(0.3)
            p.root.grab().save(os.environ["DIALOGUE_SHOT"])
        p.step_take(1)
        c.expect(p.take_list.currentRow() == 1 and p.put.text() == "Put take 2 in", f"] chooses the next ({p.put.text()})")
        p.take_list.setCurrentRow(0)
        p.put_in()
        c.expect(until(lambda: p.busy is None, 120), "put in")
        tl = e.timeline(seq)
        synth = next((t for t in tl["tracks"] if t["name"] == "Synth"), None)
        c.expect(synth is not None and len(synth["items"]) == 1 and e.project()["undo"] == "Fix a line", f"a Synth track with the fixed line on it ({p.status.text()[:80]!r})")

        print("== the report, and the warning at export")
        p.show_report()
        settle(0.3)
        tbl = p.report_dialog.findChild(QtWidgets.QTableWidget)
        c.expect(tbl is not None and tbl.rowCount() == 1 and tbl.item(0, 5).text() == "NO", f"the report: the fix, not agreed ({tbl and tbl.rowCount()})")
        p.report_dialog.close()
        out = os.path.join(a.dir, "sent.otio")
        sh.answers = [None]
        A.run(A.Context(sh, sh.focused_panel()), {"action": "interchange.export", "args": {"sequence": seq, "path": out}})
        c.expect(not os.path.exists(out) and not sh.answers, "sending it: asked first (its voice not agreed); canceled, nothing written")
        sh.answers = ["go"]
        A.run(A.Context(sh, sh.focused_panel()), {"action": "interchange.export", "args": {"sequence": seq, "path": out}})
        c.expect(os.path.exists(out), "Send it anyway: written")
        sh.answers = []

        print("== made elsewhere")
        # The suite's engine has the voice services stood in for (scripts/all_checks.sh):
        # it offers them, and no request reaches a real service.
        try:
            p.show_tab("fix")
            p.follow_playhead(force=True)
            p.say.setPlainText(p.line["text"].replace("trees,", "branches,"))
            p.fill_voices()
            settle(0.2)
            k = p.engine_box.findData("elevenlabs")
            c.expect(k > 0, f"Made by offers ElevenLabs, a key being kept for it ({[p.engine_box.itemText(i) for i in range(p.engine_box.count())]})")
            p.fix_voice.setCurrentIndex(0)
            p.take_agreed.setChecked(False)
            p.engine_box.setCurrentIndex(k)
            settle(0.4)
            c.expect(p.sends.isVisible() and "isn't sent anywhere" in p.sends.text() and not p.make.isEnabled(),
                     f"the take's voice, not agreed: not sent, Make held ({p.sends.text()[:60]!r})")
            p.take_agreed.setChecked(True)
            settle(0.8)
            c.expect("Sends the actor's voice" in p.sends.text() and "ElevenLabs" in p.sends.text() and p.make.isEnabled(),
                     f"agreed: says what leaves the machine and where ({p.sends.text()[:70]!r}; {p.make.text()!r}"
                     + ("" if p.make.isEnabled() else f", held: busy {p.busy!r}, a plan {p.plan is not None}; the line {p.line and p.line['text']!r},"
                            f" typed {p.say.toPlainText()!r}, line key {p.line_key!r}") + ")")
            p.engine_box.setCurrentIndex(0)
            settle(0.2)
            c.expect(not p.sends.isVisible() and p.make.text() == "Make 3 takes", "This machine again: nothing said to leave it")
        finally:
            p.take_agreed.setChecked(False)

        print("== the source monitor in use")
        # The line is the record monitor's: the source monitor playing looks nothing up
        # (each move of either monitor read the sequence's words again, the shell not
        # answering meanwhile).
        p.show_tab("fix")
        settle(0.5)
        looked, real_line = [], Engine.dialogue_line
        Engine.dialogue_line = lambda self, *a_, **k: (looked.append(1), real_line(self, *a_, **k))[1]
        take_clip = next(it["source"]["Clip"]["clip"] for t in e.timeline(seq)["tracks"] if t["kind"] == "Audio" for it in t["items"] if "Clip" in (it.get("source") or {}))
        e.set_monitor("source")
        e.play_clip(take_clip)
        e.pause()
        for f in (5, 9, 14):
            e.seek_frame(f)
            settle(0.4)
        c.expect(not looked, f"the source monitor moved three times: the line not looked up again ({len(looked)})")
        # A voice from the marked range takes the source monitor's take when that is the one in use.
        asked, real_ask = [], p.ask_name
        p.ask_name = lambda *a_, **k: asked.append((a_, k))  # the name asked for: left unanswered, so nothing is kept
        e.set_marks(take_clip, mark_in=2 * FL, mark_out=9 * FL)
        settle(0.3)
        p.voice_from_marks()
        c.expect(until(lambda: p.busy is None, 120), "the marked range looked at")
        looked_at = [j for j in e.dialogue_jobs() if j["kind"] == "check_voice"][-1:]
        got = (looked_at[0]["result"] or {}) if looked_at else {}
        c.expect(len(asked) == 1 and os.path.isfile(got.get("path", "")) and "2.0 to 9.0 s" in got.get("about", "") and abs(got.get("seconds", 0) - 7.0) < 0.1
                 and got.get("kind") == "take" and "wasn't kept" in p.status.text(),
                 f"From the marked range with the source monitor in use: the take's file, its marks ({got.get('about')!r}; {p.status.text()[:80]!r})")
        p.ask_name = real_ask
        Engine.dialogue_line = real_line
        e.set_monitor("record")
        e.seek_frame(frame + 1)
        settle(0.8)
        e.seek_frame(frame)
        settle(0.8)
        print("== voices")
        p.show_tab("voices")
        p.answer = ("Test narrator", True)
        p.keep_voice(lambda: e.check_voice(path=SP.stock_voice("m1", "american")))
        c.expect(until(lambda: p.busy is None and any(v["name"] == "Test narrator" for v in e.voices()["voices"]), 120), f"a voice kept ({p.status.text()[:80]!r})")
        settle(0.6)
        p.fill_voices()
        top = p.voice_list.topLevelItem(0)
        names = [top.child(i).text(0) for i in range(top.childCount())]
        c.expect("Test narrator" in names and any(p.fix_voice.itemText(i) == "Test narrator" for i in range(p.fix_voice.count())), f"listed under This project and in Fix's voices ({names})")
        it = next(top.child(i) for i in range(top.childCount()) if top.child(i).text(0) == "Test narrator")
        from PySide6 import QtCore
        it.setCheckState(2, QtCore.Qt.CheckState.Unchecked)
        settle(0.3)
        c.expect(not next(v for v in e.voices()["voices"] if v["name"] == "Test narrator")["consent"], f"its Agreed box unticked: consent taken back ({p.status.text()[:90]!r})")
        try:
            rd = sys.modules[type(p).__module__].RecordDialog(p.root)
            c.expect(rd.mics.count() >= 0 and rd.button.text() == "Record", f"Record my voice builds ({rd.mics.count()} microphones)")
            need = rd.layout().heightForWidth(rd.width())
            c.expect(rd.width() >= 560 and rd.height() >= need, f"it opens large enough to show its passage ({rd.width()}x{rd.height()}, its text needs {need})")
            rd.path = "a recording"
            rd.use.setEnabled(True)
            rd.use.click()  # Use it: the dialog's own accept, which ends it
            c.expect(rd.result() == QtWidgets.QDialog.DialogCode.Accepted, f"its Use it accepts the recording ({rd.result()})")
            rd.close()
        except Exception as ex:  # noqa: BLE001
            c.expect(False, f"Record my voice builds and its Use it accepts ({ex})")

        print("== voice-over")
        p.show_tab("vo")
        k = next(i for i in range(p.vo_voice.count()) if p.vo_voice.itemText(i).startswith("Test narrator"))
        p.vo_voice.setCurrentIndex(k)
        p.script.setPlainText("The valley has one road in and one road out. For three days, it had neither.")
        settle(0.2)
        c.expect("1 paragraph, 2 sentences" in p.vo_about.text(), f"it counts the script ({p.vo_about.text()[:60]!r})")
        p.make_vo()
        c.expect(until(lambda: p.busy is None, 180), "made")
        vo = next((t for t in e.timeline(seq)["tracks"] if t["name"] == "VO"), None)
        c.expect(vo is not None and len(vo["items"]) == 1, f"a VO track with a clip on it ({p.status.text()[:80]!r})")

        print("== say it again")
        from PySide6 import QtWidgets as QW
        from editbrain_shell import markers as MR
        row = next((m for m in e.markers(sequence=seq)["markers"] if m.get("item") in [i["id"] for i in vo["items"]]), None)
        from editbrain_shell import menus as M_
        mm = M_.Menu(A.Context(sh, sh.focused_panel()), "timeline.marker")
        MR.marker_menu(mm, e, None, row, ctx=A.Context(sh, sh.focused_panel()), sequence=seq)
        texts = [x.text() for x in mm.q.actions()]
        c.expect(row is not None and "Say it again" in texts and "Change the words…" in texts, f"a voice-over marker's right-click ({texts[:4]})")
        p.say_again(seq, row)
        c.expect(until(lambda: p.busy is None, 120), "said again")
        vo2 = next((t for t in e.timeline(seq)["tracks"] if t["name"] == "VO"), None)
        c.expect(vo2 is not None and len(vo2["items"]) == 1 and vo2["items"][0]["id"] != vo["items"][0]["id"] and e.project()["undo"] == "Say it again",
                 f"its paragraph made again, in its place ({p.status.text()[:80]!r})")

        print("== pace, versions, and the ticked cut in")
        from PySide6 import QtCore, QtGui
        p.show_tab("vo")
        c.expect(p.vo_pace.value() == 100 and p.vo_versions.value() == 1 and not p.vo_list.isVisible() and not p.vo_put.isVisible(), "Pace at 100 %, one version: no list of versions")
        p.script.setPlainText("The valley has one road in.")
        p.vo_pace.setValue(120)
        p.vo_versions.setValue(2)
        settle(0.2)
        c.expect("2 versions to hear and choose from" in p.vo_about.text(), f"two versions asked for: it says none goes in until chosen ({p.vo_about.text()[-70:]!r})")
        tracks = [t["name"] for t in e.timeline(seq)["tracks"]]
        p.make_vo()
        c.expect(until(lambda: p.busy is None, 240), "made")
        c.expect(p.vo_list.isVisible() and p.vo_list.count() == 2 and p.vo_put.isVisible() and not p.vo_put.isEnabled() and [t["name"] for t in e.timeline(seq)["tracks"]] == tracks,
                 f"both listed to hear, nothing cut in, Cut the ticked in grayed until one is ticked ({p.vo_list.count()}; {p.status.text()[:60]!r})")
        played = []
        play, p.player.play = p.player.play, lambda path: played.append(path)
        p.hear_version(1)
        p.player.play = play
        c.expect(len(played) == 1 and os.path.isfile(played[0]) and "v2" in os.path.basename(played[0]), f"a click on a version plays it ({[os.path.basename(x) for x in played]})")
        p.vo_list.item(1).setCheckState(QtCore.Qt.CheckState.Checked)
        p.vo_list.item(0).setCheckState(QtCore.Qt.CheckState.Checked)
        settle(0.1)
        c.expect(p.vo_put.isEnabled() and p.vo_put.text() == "Cut the 2 ticked in" and p.ticked_versions() == [1, 2], f"two ticked ({p.vo_put.text()!r})")
        p.put_versions_in()
        settle(0.3)
        by = {t["name"]: t for t in e.timeline(seq)["tracks"]}
        c.expect("VO 2" in by and len(by["VO 2"]["items"]) == 1 and by["VO 2"]["items"][0]["props"].get("editbrain.off") is True and e.project()["undo"] == "Temp voice-over"
                 and not p.vo_list.isVisible(),
                 f"cut in: the first on VO, the second on VO 2 turned off, one undo step, the list put away ({p.status.text()[:70]!r})")

        print("== spelling in the script box")
        from editbrain_shell import spelling
        p.script.setPlainText("A scirpt based edting feature. Monday is fine.")
        settle(0.2)
        bad = [w for _, _, w in spelling.misspelled(p.script.toPlainText())]
        marked = [f.format.underlineStyle() for f in p.script.document().firstBlock().layout().formats()]
        c.expect(bad == ["scirpt", "edting"] and len(marked) == 2 and all(u == QtGui.QTextCharFormat.UnderlineStyle.SpellCheckUnderline for u in marked),
                 f"the two words the dictionary doesn't have are underlined, and no others ({bad}, {len(marked)} marks)")
        c.expect(spelling.suggest("edting")[0] == "editing" and spelling.suggest("scirpt")[0] == "script", f"the likeliest word first ({spelling.suggest('edting')[:2]}, {spelling.suggest('scirpt')[:2]})")
        cursor, word = p.script.spelling.word_at(p.script.cursorRect(p.script.document().find("edting")).center())
        c.expect(word == "edting", f"the word under the pointer is the one offered for ({word!r})")
        if cursor is not None:
            p.script.spelling.replace(cursor, "editing")
        settle(0.1)
        c.expect("edting" not in p.script.toPlainText() and "editing feature" in p.script.toPlainText(), "a suggestion chosen takes the word's place")
        own_was = e.preferences(spelling.OWN).get(spelling.OWN)
        p.script.spelling.add("scirpt")
        settle(0.1)
        c.expect(not spelling.misspelled(p.script.toPlainText()) and "scirpt" in (e.preferences(spelling.OWN).get(spelling.OWN) or []), "Add to the dictionary: marked no more, and kept on this machine")
        e.set_preference(spelling.OWN, own_was) if own_was is not None else e.set_preference(spelling.OWN, remove=True)
        spelling.set_own(own_was)
    except RuntimeError as ex:
        c.expect(False, str(ex))
    finally:
        if sh is not None and sh.windows:
            sh.close()
        s.close()
        e.set_output(folder=output_was[0], takeover=output_was[1])
    for f in c.failures:
        print(f"FAIL: {f}")
    print(f"Dialogue panel check: {'FAIL' if c.failures else 'PASS'}")
    return 1 if c.failures else 0


if __name__ == "__main__":
    sys.exit(main())
