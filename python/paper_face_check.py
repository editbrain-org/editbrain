"""Paper (docs/second-shells.md, shells/paper/).

    .venv/bin/python python/paper_face_check.py --dir /tmp/paper_face

The shell check's camera file cut in on V1 and A1 from its frame 100, with the Transcript
check's words written for it ("Hello there. How are you? Thanks"); V1 overwritten with
another clip of the file over "How are you?", an overcut.
- Switched to Paper: the source picture over the source page, the record picture over
  the cut page, the gutter between, the time strip across the foot; the timeline on a
  page of its own.
- The cut page: the six words in cut order; the stretch of "How are you?" its own, an
  overcut (picture and sound takes apart).
- Words chosen and marked: the record marks round them.
- Take out on "Hello there.": tried as a preview, said to make a jump cut in the shot;
  Drop leaves the cut as it was; Keep takes it out, one undo step.
- The gutter's Picture off turns the picture tracks' selectors off; on again.
- The time strip: a lane a track; Group the tracks makes Dialogue of A1 and A2, one
  undo step, shown as one lane.
- Readings follows the cut page: words chosen there are listed with every take saying
  them, by the engine's FindReadings over a stretch given (as the Performances panel's
  search answers for the same words marked), the record marks left alone and nothing
  loaded; with none chosen, the words between the record marks; it says which.
- The source page's Take: the source clip's words; choosing words marks the clip. A
  drag selects as text does: by the letter, the space between two words too, the words
  it touches chosen and marked; Shift+click extends; a click chooses a word whole.
  Transcripts: a bin's clips' words under their names; a click on a name loads the
  clip, words dragged across load their clip marked round them.
  Words: "how are" found, a hit loads its clip marked.
- An anchor on a word: a sequence marker there.
"""

import argparse
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
import check_media as TS  # noqa: E402  (where a transcript is kept, for writing one)
from editbrain.client import Engine  # noqa: E402
from editbrain_shell import layout as L  # noqa: E402
from m7_shell_check import LAYOUT, Check, F, cut  # noqa: E402
import array  # noqa: E402
import base64  # noqa: E402
import json  # noqa: E402

# The Transcript check's words, and "How are you?" said again later in the take: a second reading.
WORDS = [("Hello", 5.0, 5.4), ("there.", 5.5, 5.9), ("How", 7.0, 7.2), ("are", 7.3, 7.45), ("you?", 7.5, 7.9), ("Thanks", 8.5, 8.8),
         ("How", 10.0, 10.2), ("are", 10.3, 10.45), ("you?", 10.5, 10.9)]
SCRIPT = """INT. KITCHEN - NIGHT #1#

ANNA
Hello there.

BEN
How are you?

ANNA
Goodbye then.
"""


def write(path, media):
    step = 0.005
    db = array.array("b", [-90] * int(14 / step))
    for _, a, b in WORDS:
        for k in range(int(a / step), int(b / step)):
            db[k] = -20
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"media": media, "model": "check", "language": "en",
                   "words": [{"text": w, "start": a, "end": b, "p": 0.9, "heard": a, "aligned": True} for w, a, b in WORDS],
                   "sentences": [[0, 1], [2, 4], [5, 5], [6, 8]],
                   "levels": {"step": step, "db": base64.b64encode(db.tobytes()).decode()}}, f)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--socket")
    a = ap.parse_args()
    os.makedirs(a.dir, exist_ok=True)
    c = Check()
    e = Engine(a.socket)
    saved = e.preferences("shell.")
    saved_more = {k: v for k, v in (e.preferences("paper.") | e.preferences("performances.")).items()}
    sh = None
    try:
        from PySide6 import QtWidgets

        from editbrain_shell import actions as A
        from editbrain_shell import shells as S
        from editbrain_shell.__main__ import dark
        from editbrain_shell.shell import Shell

        app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
        dark(app)

        def settle(secs=0.3):
            t0 = time.perf_counter()
            while time.perf_counter() - t0 < secs:
                app.processEvents()
                time.sleep(0.003)

        def until(f, secs=5):
            t0 = time.perf_counter()
            while time.perf_counter() - t0 < secs:
                app.processEvents()
                if f():
                    return True
                time.sleep(0.005)
            return False

        seq, clip = cut(e, a.dir)
        tl = e.timeline(seq)
        a1 = next(t for t in tl["tracks"] if t["label"] == "A1")
        media = a1["items"][0]["plays"]["media"]
        path = TS.transcript_path(e, media)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        write(path, media)
        try:
            e.index_words([media])
        except Exception:  # noqa: BLE001
            pass
        # Another clip of the file over "How are you?" on V1 only: an overcut.
        try:
            other = e.add_clip("cam close", media)  # the same file, as a clip of its own
        except Exception as ex:  # noqa: BLE001
            print(f"  (no second clip of the file: {ex})")
            other = clip
        e.edit_source("overwrite", seq, other, ["V1"], 400 * F, 26 * F, 64 * F)
        e.add_track(seq, "audio", "A2")
        for k in ("paper.cut_view", "paper.source_view", "performances.camera", "performances.shots", "performances.who"):
            e.set_preference(k, remove=True)
        e.set_preference("performances.scope", "project")
        e.set_preference(S.FACE_LAYOUTS, remove=True)
        e.set_preference(LAYOUT, L.default())
        sh = Shell(e)
        settle(1.5)
        e.set_monitor("record")
        e.play_sequence(seq)
        settle(0.5)

        print("== to Paper")
        A.run(A.Context(sh, None), {"action": "shell.use_face", "args": {"name": "paper"}})
        settle(1.5)
        ids = ("source", "paper_source", "record", "paper_cut", "paper_gutter", "paper_strip", "timeline")
        c.expect(all(i in sh.widgets for i in ids), f"its panels: {[i for i in ids if i not in sh.widgets]} missing")
        cp = sh.widgets["paper_cut"].instance
        sp = sh.widgets["paper_source"].instance
        gt = sh.widgets["paper_gutter"].instance
        st = sh.widgets["paper_strip"].instance
        win = sh.windows[0]

        def at(pid):
            h = sh.widgets[pid]
            return h.mapTo(win, h.rect().topLeft())
        c.expect(at("source").y() < at("paper_source").y() and at("record").y() < at("paper_cut").y()
                 and at("paper_source").x() < at("paper_gutter").x() < at("paper_cut").x() and at("paper_strip").y() > at("paper_cut").y(),
                 "source over its page, record over the cut page, the gutter between, the strip across the foot")

        print("== the cut page")
        until(lambda: cp.cut_data is not None and cp.cut_data["rows"], secs=5)
        d = cp.cut_data
        from editbrain_shell.shells.paper import model as MD
        words = [MD.text_of(d, n) for n in range(len(d["rows"]))] if d else []
        c.expect(words == ["Hello", "there.", "How", "are", "you?", "Thanks", "How", "are", "you?"], f"the words in cut order ({words})")
        over = [s for s in (d or {}).get("stretches", []) if s["overcut"]]
        if not over:
            v1t = next(t for t in d["timeline"]["tracks"] if t["label"] == "V1")
            print("  V1:", [(it["start"] // F, it["dur"] // F, (it.get("source") or {}).get("Clip")) for it in v1t["items"]])
            print("  stretches:", [(s["a"] // F, s["b"] // F, s["kind"], s["rows"]) for s in d["stretches"]])
        said = [[words[n] for n in s["rows"]] for s in over]
        c.expect(len(over) == 1 and said[0][:3] == ["How", "are", "you?"], f"'How are you?' an overcut stretch of its own ({said})")
        head = cp.text.head_text(d["stretches"].index(over[0])) if over else ""
        c.expect("picture" in head and "over sound" in head, f"its picture and sound takes apart ({head})")

        print("== a long silence is a stretch of its own")
        from editbrain_shell.shells.paper import model as MDL
        d = cp.cut_data
        pauses = [s for s in d["stretches"] if s["kind"] == "pause"]
        said = [s for s in d["stretches"] if s["kind"] == "said"]
        c.expect(pauses and all(s["b"] - s["a"] >= MDL.PAUSE and not s["rows"] for s in pauses), f"a silence of two seconds or more has a stretch of its own ({[(s['a'] // F, s['b'] // F) for s in pauses]})")
        c.expect(all(d["rows"][s["rows"][-1]]["end"] > s["b"] - MDL.PAUSE for s in said), "and no stretch of words ends in one")
        c.expect("a pause" in cp.text.head_text(d["stretches"].index(pauses[0])) if pauses else False, "its line says a pause, and how long")
        SEC = MDL.F
        rows = [{"start": 3 * SEC, "end": 4 * SEC}, {"start": 4 * SEC, "end": 5 * SEC}, {"start": 9 * SEC, "end": 10 * SEC}]
        one = {"a": 0, "b": 11 * SEC, "picture": None, "sound": None, "rows": [0, 1, 2], "kind": "said", "overcut": False}
        got = [(s["kind"], s["a"] // SEC, s["b"] // SEC, s["rows"]) for s in MDL.with_pauses([one], rows)]
        c.expect(got == [("pause", 0, 3, []), ("said", 3, 5, [0, 1]), ("pause", 5, 9, []), ("said", 9, 11, [2])],
                 f"before the first word, between two, not a short one after the last ({got})")

        print("== marking, taking out")
        cp.choose({2, 3, 4}, 2)
        cp.mark()
        mi, mo = e.marks(seq)
        rows = d["rows"]
        c.expect(mi is not None and mo is not None and mi <= rows[2]["start"] and mo >= rows[4]["end"], f"marked round them ({mi and mi // F}, {mo and mo // F})")
        e.set_marks(seq, clear_in=True, clear_out=True)
        length0 = max(it["start"] + it["dur"] for t in e.timeline(seq)["tracks"] for it in t["items"])
        cp.choose({0, 1}, 0)
        cp.take_out()
        settle(0.6)
        c.expect(cp.preview is not None and cp.banner is not None, "Take out: tried as a preview, a notice with Keep and Drop")
        c.expect(cp.banner is not None and "jump cut" in (cp.banner.title.text() + cp.banner.text.text()).lower(),
                 f"said: a jump cut in the shot ({cp.banner.title.text() if cp.banner else None})")
        cp.drop()
        settle(0.5)
        length1 = max(it["start"] + it["dur"] for t in e.timeline(seq)["tracks"] for it in t["items"])
        c.expect(cp.preview is None and length1 == length0, "Drop: the cut as it was")
        cp.choose({0, 1}, 0)
        cp.take_out()
        settle(0.4)
        cp.keep()
        settle(0.6)
        length2 = max(it["start"] + it["dur"] for t in e.timeline(seq)["tracks"] for it in t["items"])
        c.expect(length2 < length0, f"Keep: taken out ({length0 // F} to {length2 // F} frames)")
        e.undo()
        settle(0.6)
        length3 = max(it["start"] + it["dur"] for t in e.timeline(seq)["tracks"] for it in t["items"])
        c.expect(length3 == length0, "one undo step")

        def preview_end():
            return max(it["start"] + it["dur"] for t in e.timeline(seq, preview=True)["tracks"] for it in t["items"])
        cp.read()
        cp.choose({0, 1}, 0)
        cp.take_out()
        settle(0.4)
        took = cp.preview["out"] - cp.preview["in"]
        cp.end_later()
        cp.end_later()
        settle(0.4)
        ff = cp.ctx.monitors["record"].frame_flicks()
        c.expect(cp.preview is not None and cp.preview["out"] - cp.preview["in"] == took + 2 * ff and preview_end() == length0 - took - 2 * ff,
                 "its end moved two frames later while tried (the trim key): two more frames out")
        cp.drop()
        settle(0.5)

        print("== Take out and Lift on Extract's and Lift's keys")
        c.expect(sh.keymap.get("paper.cut", {}).get("z") == "paper.take_out" and sh.keymap.get("paper.cut", {}).get("x") == "paper.lift",
                 f"Z and X on the cut page are Take out and Lift ({sh.keymap.get('paper.cut', {}).get('z')}, {sh.keymap.get('paper.cut', {}).get('x')})")
        c.expect(sh.key_text("paper.take_out").upper() == "Z" and sh.key_text("paper.lift").upper() == "X", f"the gutter's buttons say so ({sh.key_text('paper.take_out')!r}, {sh.key_text('paper.lift')!r})")
        if cp.preview is not None:
            cp.drop()
            settle(0.3)
        cp.read()
        cp.chosen = set()

        def length_now():
            return max(it["start"] + it["dur"] for t in e.timeline(seq)["tracks"] for it in t["items"])
        was_long = length_now()
        e.set_marks(seq, 10 * F, 20 * F)
        cp.take_out()
        settle(0.4)
        c.expect(cp.preview is None and length_now() == was_long - 10 * F, f"with no words chosen it is Extract: the marked stretch out, nothing tried ({was_long} → {length_now()})")
        e.undo()
        settle(0.3)
        e.set_marks(seq, None, None)
        c.expect(length_now() == was_long, "undone")

        print("== Readings follows the words chosen on the cut page")
        from editbrain_shell import performances as PF
        from editbrain_shell import words as W
        from editbrain_shell.shells.paper import source_page as SP

        def listed():
            return [(r["clip"], r["first"], r["last"]) for r in sp.rows_of if r is not None]

        def rested(secs=5):
            """The readings asked for are in (they are read on a thread)."""
            return until(lambda: not sp.busy and not cp.chosen_timer.isActive() and not sp.marks_timer.isActive(), secs)
        cp.read()
        cp.choose(set(), None)
        e.set_marks(seq, clear_in=True, clear_out=True)
        sp.set_view("readings")
        rested()
        c.expect(sp.got is None and not listed() and sp.reading_list.count() == 1 and sp.reading_list.item(0).text() == SP.NO_WORDS,
                 f"nothing chosen, nothing marked: the list says what to choose ({[sp.reading_list.item(i).text() for i in range(sp.reading_list.count())]})")
        src_was = sp.clip
        cp.choose({2, 3, 4}, 2)
        c.expect(until(lambda: sp.readings_of == "chosen" and not sp.busy and listed(), 5), f"words chosen on the cut page: the takes saying them listed, unasked ({sp.readings_of}, {listed()})")
        c.expect(sp.got is not None and sp.got["text"] == "How are you?" and "How are you?" in sp.reading_count.text(), f"for the chosen words ({sp.got and sp.got['text']!r}; {sp.reading_count.text()!r})")
        c.expect(sp.reading_from.text() == SP.READINGS_OF["chosen"] and "chosen on the cut page" in sp.reading_from.text(), f"and it says they are the cut page's chosen words ({sp.reading_from.text()!r})")
        c.expect(e.marks(seq) == (None, None), f"the record marks are left alone ({e.marks(seq)})")
        settle(0.3)
        c.expect(sp.reading_list.currentRow() < 0 and sp.clip == src_was, "and nothing is loaded into the source monitor until a reading is chosen")
        mine = listed()
        span = cp.range_of_chosen()
        by_span = e.find_readings(seq, scope="none", within=span)["marked"]
        e.set_marks(seq, *span)
        by_marks = PF.marked(e, seq)
        c.expect(by_span == by_marks, "FindReadings over a stretch given answers the words as it does for the same stretch marked")
        theirs = [(r["clip"], r["first"], r["last"]) for _k, r in sum(PF.by_setup(PF.search(e, by_marks, "project")[0]).values(), [])]
        c.expect(mine and sorted(mine) == sorted(theirs), f"the readings the Performances panel's search finds for the same words marked ({mine}; {theirs})")
        try:
            e.find_readings(seq, scope="none", within=(span[1], span[0]))
            refused = False
        except Exception:  # noqa: BLE001
            refused = True
        c.expect(refused, "a stretch that ends before it starts is refused")
        cp.choose(set(), None)
        c.expect(until(lambda: sp.readings_of == "marked" and not sp.busy and not cp.chosen_timer.isActive(), 5) and sorted(listed()) == sorted(mine),
                 f"none chosen: the words between the record marks ({sp.readings_of}, {listed()})")
        c.expect(sp.reading_from.text() == SP.READINGS_OF["marked"] and "record marks" in sp.reading_from.text(), f"and it says so ({sp.reading_from.text()!r})")
        e.set_marks(seq, clear_in=True, clear_out=True)
        c.expect(until(lambda: sp.got is None and not listed() and not sp.marks_timer.isActive(), 5), "the marks cleared: nothing listed")
        sp.set_view("take")
        settle(0.2)

        print("== readings")
        cp.read()
        cp.choose({2, 3, 4}, 2)
        cp.find_readings()
        c.expect(until(lambda: not sp.busy and sp.reading_list.currentRow() > 0, 5), "Find readings: the first reading chosen once the takes are read")
        rested()
        settle(0.3)
        rds = [r for r in sp.rows_of if r is not None]
        c.expect(sp.view_name == "readings" and len(rds) >= 1, f"Find readings: the other 'How are you?' found ({len(rds)})")
        rl = sp.reading_list
        texts = [rl.item(i).text() for i in range(rl.count()) if sp.rows_of[i] is not None]
        c.expect(len(set(texts)) == len(texts), f"no two readings read alike ({texts})")
        row_h = int(sh.theme.size("row_h"))
        tall = [rl.visualItemRect(rl.item(i)).height() for i in range(rl.count())]
        c.expect(tall and min(tall) >= row_h, f"each row a row tall at least ({min(tall)} of {row_h})")
        wide = sp.pages["readings"].width()
        c.expect(sp.camera_seg.width() < wide * 0.8 and sp.who_box.width() < wide * 0.8 and sp.camera_seg.x() == sp.shot_seg.x(),
                 f"the filters as wide as what they hold, from the left ({sp.camera_seg.width()}, {sp.shot_seg.width()}, {sp.who_box.width()} of {wide})")
        sp.camera_seg.buttons["on"].click()
        rested()
        c.expect(not [r for r in sp.rows_of if r is not None] and "not shown" in sp.reading_count.text(),
                 f"On camera: none shown, the takes not read for faces said ({sp.reading_count.text()})")
        sp.camera_seg.buttons["both"].click()
        rested()
        c.expect(len([r for r in sp.rows_of if r is not None]) == len(rds), "Anyone: listed again")
        sp.step_reading(1)
        sp.try_reading()
        settle(0.6)
        c.expect(sp.trying is not None and sp.banner is not None and preview_end() == length0, "Try in the cut: a preview, the cut as long")
        c.expect(cp.tried is not None and cp.cut_data is not None, "the cut page reads the cut being tried")
        for _ in range(5):
            sp.nudge("out", 1)
        settle(0.5)
        c.expect(preview_end() == length0 + 5 * ff, f"its end five frames later: the cut five frames longer ({(preview_end() - length0) // ff})")
        sp.back_reading()
        settle(0.5)
        c.expect(sp.trying is None and cp.tried is None and max(it["start"] + it["dur"] for t in e.timeline(seq)["tracks"] for it in t["items"]) == length0,
                 "Back: the cut as it was")
        sp.try_reading()
        settle(0.4)
        sp.keep_reading()
        settle(0.6)
        c.expect(sp.trying is None and len(e.timeline(seq)["tracks"]) >= 3, "Keep: kept, one undo step")
        e.undo()
        settle(0.5)

        print("== against the script")
        from editbrain_shell import pages as P
        P.bring_in(e, text=SCRIPT)
        tl = e.timeline(seq)
        e.name_scene("1", items=[it["id"] for it in next(t for t in tl["tracks"] if t["label"] == "V1")["items"]], sequence=seq)
        settle(0.5)
        cp.views.buttons["script"].click()
        settle(0.6)
        lines = [(ln["text"], ln["said"]) for sc in (cp.script or []) for ln in sc["lines"]]
        c.expect(lines == [("Hello there.", True), ("How are you?", True), ("Goodbye then.", False)],
                 f"Against the script: two lines said, 'Goodbye then.' not yet ({lines})")
        cp.views.buttons["said"].click()
        sp.set_view("script")
        settle(0.4)
        c.expect(sp.scene_list.count() == 1 and "KITCHEN" in sp.scene_list.item(0).text(), "Script: the script's scenes")
        sp.scene_list.setCurrentRow(0)
        settle(0.3)
        c.expect(sp.line_list.count() >= 3, f"its lines ({sp.line_list.count()})")
        sp.set_view("people")
        settle(0.4)
        c.expect(sp.people.count() >= 1, "People: the characters, or how to name them")

        print("== the gutter")
        gt.sync()
        gt.what.buttons["picture"].click()
        settle(0.4)
        off = set((e.view(seq).get(seq) or {}).get("timeline.tracks_off") or [])
        v1 = next(t["id"] for t in e.timeline(seq)["tracks"] if t["label"] == "V1")
        c.expect(v1 in off, "Picture off: the picture tracks' selectors off")
        gt.what.buttons["picture"].click()
        settle(0.4)
        off = set((e.view(seq).get(seq) or {}).get("timeline.tracks_off") or [])
        c.expect(v1 not in off, "on again")

        print("== the time strip")
        st.read()
        c.expect([n for n, _ in st.lanes] == ["V1", "A1", "A2"], f"a lane a track ({[n for n, _ in st.lanes]})")
        st.group_tracks()
        settle(0.6)
        st.read()
        c.expect([n for n, _ in st.lanes] == ["V1", "Dialogue"], f"Group the tracks: Dialogue of A1 and A2, one lane ({[n for n, _ in st.lanes]})")
        e.undo()
        settle(0.4)
        st.read()
        asked = []
        real_marks, real_timeline = e.marks, e.timeline
        e.marks = lambda *a, **k: asked.append("marks") or real_marks(*a, **k)
        e.timeline = lambda *a, **k: asked.append("timeline") or real_timeline(*a, **k)
        try:
            for _ in range(5):
                st.view.repaint()
        finally:
            e.marks, e.timeline = real_marks, real_timeline
        c.expect(not asked and st.view.drawn is not None, f"drawn again and again, the strip asks the engine nothing: its lanes are a picture kept, its marks read when they change ({asked})")
        e.set_marks(seq, 0, None)
        c.expect(until(lambda: st.marks[0] == 0, 3), f"a mark made is read when it is made ({st.marks})")
        e.set_marks(seq, None, None)
        until(lambda: st.marks == (None, None), 3)

        print("== the source page")
        e.set_monitor("source")
        e.play_clip(clip)
        settle(0.6)
        sp.set_view("take")
        until(lambda: sp.take.rows, secs=3)
        c.expect(len(sp.take.rows) == 9, f"Take: the source clip's words ({len(sp.take.rows)})")
        sp.take.choose({2, 3}, 2)
        settle(0.3)
        i, o = e.marks(clip)
        c.expect(i is not None and o is not None and o > i, "choosing words marks the clip round them")
        sp.show_info()
        st_src = sp.ctx.monitors["source"]
        said = f"out {st_src.timecode(o // st_src.frame_flicks() - 1)}"
        c.expect(said in sp.info.text(), f"the page says the out mark as the monitor over it does, the last frame in ({sp.info.text()!r}; the monitor's {said!r})")

        print("== selecting in the Take as text")
        from PySide6 import QtCore, QtGui
        LEFT, NONE = QtCore.Qt.MouseButton.LeftButton, QtCore.Qt.MouseButton.NoButton
        SHIFT, PLAIN = QtCore.Qt.KeyboardModifier.ShiftModifier, QtCore.Qt.KeyboardModifier.NoModifier
        ET = QtCore.QEvent.Type

        def mouse(w, kind, x, y, mods=PLAIN):
            pos = QtCore.QPointF(x, y)
            button = NONE if kind == ET.MouseMove else LEFT
            held = NONE if kind == ET.MouseButtonRelease else LEFT
            app.sendEvent(w, QtGui.QMouseEvent(kind, pos, QtCore.QPointF(w.mapToGlobal(pos.toPoint())), button, held, mods))

        def drag(w, x0, y0, x1, y1, steps=8):
            """Pressed at the first place and moved to the second, the button still down."""
            mouse(w, ET.MouseButtonPress, x0, y0)
            for k in range(1, steps + 1):
                mouse(w, ET.MouseMove, x0 + (x1 - x0) * k / steps, y0 + (y1 - y0) * k / steps)

        def click(w, x, y, mods=PLAIN):
            mouse(w, ET.MouseButtonPress, x, y, mods)
            mouse(w, ET.MouseButtonRelease, x, y, mods)
        tv = sp.take.view
        settle(0.2)
        bx = tv.boxes
        c.expect(len(bx) == 9 and bx[2].top() == bx[4].top(), "'How are you?' on one line of the Take")
        car, sel = tv.selection.carets, tv.selection
        y = bx[2].center().y()
        e.set_marks(clip, clear_in=True, clear_out=True)
        # From inside "How" to inside "you?": between letters at each end.
        x0, x1 = (car.x((2, 1)) + car.x((2, 2))) / 2 + 1, (car.x((4, 2)) + car.x((4, 3))) / 2 - 1
        drag(tv, x0, y, x1, y)
        c.expect(sel.span == ((2, 2), (4, 2)), f"a drag follows the pointer by the letter: from the letter it began at to the one it is at ({sel.span})")
        rects = sel.rects()
        c.expect(len(rects) == 1 and abs(rects[0].left() - car.x((2, 2))) < 0.01 and abs(rects[0].right() - car.x((4, 2))) < 0.01
                 and rects[0].left() > bx[2].left() and rects[0].right() < bx[4].right() and sel.shown(sp.take.chosen) is not None,
                 f"what is filled is what was dragged across, part words and the spaces between ({rects})")
        c.expect(sp.take.chosen == {2, 3, 4}, f"the words it touches are chosen ({sorted(sp.take.chosen)})")
        mouse(tv, ET.MouseButtonRelease, x1, y)
        settle(0.2)
        c.expect(e.marks(clip) == tuple(W.bounds(e, {"clip": clip}, 2, 4)), f"and the clip is marked round those words whole ({e.marks(clip)})")
        # The space between "How" and "are", alone.
        drag(tv, bx[2].right() + 0.5, y, bx[3].left() - 0.5, y, steps=3)
        mouse(tv, ET.MouseButtonRelease, bx[3].left() - 0.5, y)
        c.expect(sel.span == ((2, 3), (3, 0)) and sel.rects() and sp.take.chosen == set() and sel.shown(sp.take.chosen) is not None,
                 f"the space between two words is selected too, a drag begun between them: no word chosen by it ({sel.span}, {sorted(sp.take.chosen)})")
        # A drag backward from the space after "are" to the middle of "there.".
        drag(tv, bx[3].right() + 0.5, y, (car.x((1, 3)) + car.x((1, 4))) / 2 - 1, bx[1].center().y())
        mouse(tv, ET.MouseButtonRelease, car.x((1, 3)), bx[1].center().y())
        c.expect(sel.span == ((3, 3), (1, 3)) and sp.take.chosen == {1, 2, 3} and sp.take.anchor == 3, f"backward as well ({sel.span}, {sorted(sp.take.chosen)})")
        click(tv, bx[5].center().x(), bx[5].center().y())
        c.expect(sp.take.chosen == {5} and sel.span is None, f"a click chooses the word whole ({sorted(sp.take.chosen)}, {sel.span})")
        click(tv, bx[7].left() + 1, bx[7].center().y(), SHIFT)
        c.expect(sp.take.chosen == {5, 6, 7}, f"Shift+click chooses to the word clicked, itself too ({sorted(sp.take.chosen)})")
        click(tv, bx[2].center().x(), bx[2].center().y())
        mouse(tv, ET.MouseButtonPress, bx[2].center().x(), y)
        mouse(tv, ET.MouseMove, bx[2].center().x() + 2, y)
        mouse(tv, ET.MouseButtonRelease, bx[2].center().x() + 2, y)
        c.expect(sp.take.chosen == {2} and sel.span is None, "a click that slips a pixel or two is still a click")

        print("== selecting on the cut page as text")
        cp.read()
        cp.choose(set(), None)
        settle(0.2)
        ct = cp.text
        cb = {n: r for r, n in ct.boxes}
        cc = ct.selection.carets
        k2, k3 = ct.box_of[2], ct.box_of[3]
        c.expect(cb[2].top() == cb[3].top(), "'How are' on one line of the cut page")
        yc = cb[2].center().y()
        drag(ct, (cc.x((k2, 1)) + cc.x((k2, 2))) / 2 + 1, yc, (cc.x((k3, 1)) + cc.x((k3, 2))) / 2 + 1, yc)
        mouse(ct, ET.MouseButtonRelease, cc.x((k3, 2)), yc)
        c.expect(ct.selection.span == ((k2, 2), (k3, 2)) and cp.chosen == {2, 3} and ct.selection.shown(cp.chosen) is not None,
                 f"a drag selects by the letter there too, its words chosen ({ct.selection.span}, {sorted(cp.chosen)})")
        click(ct, cb[5].center().x(), cb[5].center().y())
        click(ct, cb[3].left() + 1, cb[3].center().y(), SHIFT)
        c.expect(cp.chosen == {3, 4, 5} and cp.anchor == 5, f"Shift+click back to a word chooses to it, itself too ({sorted(cp.chosen)})")
        cp.choose(set(), None)

        print("== Transcripts: a bin's clips as their words")
        both = e.add_object("editbrain.bin", {"editbrain.name": "Takes", "editbrain.contents": []})
        e.put_in_bin(both, [clip] + ([other] if other != clip else []))
        settle(0.5)
        sp.set_view("transcripts")
        settle(0.3)
        tb = sp.transcripts
        tb.bins.setCurrentIndex(tb.bins.findData(both))
        until(lambda: tb.rows, 3)
        mine = [n for n, r in enumerate(tb.rows) if r["item"] == clip]
        heads = [t for _r, t in tb.view.heads]
        c.expect(len(mine) == 9 and "cam" in heads and len(tb.rows) == 9 * len(heads), f"each clip's words under its name ({heads}, {len(tb.rows)} words)")
        if other != clip:
            e.set_monitor("source")
            e.play_clip(other)
            until(lambda: sp.clip == other, 3)
        e.set_marks(clip, clear_in=True, clear_out=True)
        hr = next(r for (r, _t), n in zip(tb.view.heads, tb.view.head_rows) if tb.rows[n]["item"] == clip)
        click(tb.view, hr.left() + 4, hr.center().y())
        c.expect(until(lambda: sp.clip == clip, 3) and e.marks(clip) == (None, None), "a click on a clip's name loads it, unmarked")
        if other != clip:
            e.play_clip(other)
            until(lambda: sp.clip == other, 3)
        tbx, tcar = tb.view.boxes, tb.view.selection.carets
        a2, a4 = mine[2], mine[4]
        c.expect(tbx[a2].top() == tbx[a4].top(), "'How are you?' on one line of it")
        ty = tbx[a2].center().y()
        tx1 = (tcar.x((a4, 2)) + tcar.x((a4, 3))) / 2 - 1
        drag(tb.view, (tcar.x((a2, 1)) + tcar.x((a2, 2))) / 2 + 1, ty, tx1, ty)
        mouse(tb.view, ET.MouseButtonRelease, tx1, ty)
        c.expect(tb.chosen == {a2, mine[3], a4} and tb.view.selection.span == ((a2, 2), (a4, 2)), f"words dragged across are chosen, as text ({sorted(tb.chosen)}, {tb.view.selection.span})")
        c.expect(until(lambda: sp.clip == clip, 3) and e.marks(clip) == tuple(W.bounds(e, {"clip": clip}, 2, 4)),
                 f"and their clip is loaded into the source monitor marked round them ({sp.clip == clip}, {e.marks(clip)})")
        if len(heads) > 1:
            last = max(n for n, r in enumerate(tb.rows) if r["item"] != clip) if mine[0] == 0 else mine[-1]
            first = 0
            drag(tb.view, tbx[first].center().x(), tbx[first].center().y(), tbx[last].center().x(), tbx[last].center().y())
            mouse(tb.view, ET.MouseButtonRelease, tbx[last].center().x(), tbx[last].center().y())
            c.expect(tb.chosen and len({tb.rows[n]["item"] for n in tb.chosen}) == 1 and len(tb.chosen) == 9, f"a drag on into the next clip chooses in the clip it began in only ({len(tb.chosen)} words)")
        e.set_monitor("source")
        e.play_clip(clip)
        until(lambda: sp.clip == clip, 3)

        sp.set_view("words")
        sp.search.setText("how are")
        sp.find_words()
        settle(0.3)
        c.expect(sp.hits.count() >= 1 and "How" in sp.hits.item(0).text(), f"Words: found ({sp.hits.item(0).text() if sp.hits.count() else None})")

        print("== an anchor")
        cp.read()
        cp.choose({2}, 2)
        cp.anchor_here()
        settle(0.3)
        mk = [m for m in e.markers(sequence=seq)["markers"] if (m.get("name") or "").startswith("Anchor")]
        c.expect(len(mk) == 1 and abs(mk[0]["at"] - cp.cut_data["rows"][2]["start"]) < F, f"a sequence marker on the word ({[m.get('name') for m in mk]})")

        A.run(A.Context(sh, None), {"action": "shell.use_face", "args": {"name": "classic"}})
        settle(0.5)
    finally:
        if sh is not None:
            sh.close()
        for k in list(e.preferences("shell.")):
            if k not in saved:
                e.set_preference(k, remove=True)
        for k, v in saved.items():
            e.set_preference(k, v)
        for k in ("paper.cut_view", "paper.source_view", "performances.camera", "performances.shots", "performances.who", "performances.scope"):
            if k in saved_more:
                e.set_preference(k, saved_more[k])
            else:
                e.set_preference(k, remove=True)
    sys.exit(1 if c.failures else 0)


if __name__ == "__main__":
    main()
