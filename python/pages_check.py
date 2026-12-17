"""The Page (pages.py, kinds/page.py) in the shell: the project's one script, shown a
scene at a time, each scene's takes a bin of their own read only when it is shown.

    .venv/bin/python python/pages_check.py --dir /tmp/pages [--script some.pdf]

The shell check's project, a sequence and a clip in it:
- The tool strip's Page opens over the bins, saying how to load the script.
- Load the script (script_check's two-page PDF): one undo step, one script object in
  the project with the file copied in. The Page shows the first scene, 36: its two
  pages, scene 37's lines on page 2 dimmed (not its own); the list at the top has both
  scenes; Original shows the PDF's pages 1 and 2. Switched to 37: page 2 alone, kept
  for next time; the next and previous scene keys step through them.
- Takes: the clip dropped on scene 36 is a take, in a bin of the scene's own that the
  Bins panel doesn't show, one undo step; the sequence is refused, saying the Page takes
  clips only; a take already there isn't added twice. Scene 37 has none of 36's.
- A new draft (Fountain, pasted): "New draft of the script", still one script; scene 36
  on page 1 alone now, its take kept; undo puts the PDF back.
- Lined up by the engine, unasked: 36A-1's transcript (the slate, TOM's line, a false
  start of JANE's, her whole speech) makes two passes, the false start stopped, the
  next as written. The grid: setup 36A comes in as one narrow column, however many
  passes; its heading's right-click expands it to a column for take 1, by JANE's line
  said as written with a restart marked, each cell level with its line; a cell clicked
  marks that take saying that line in the source. A note on a pass (one undo step); the passes kept.
- + Add takes offers 36B-1 (the same sound), ticked and added: a second setup, one narrow
  column too, 36A as it was left. Its pop-up is wholly on the screen, with the button at
  the screen's edge too; Tick all and Untick all do the whole list. A click on a narrow
  column expands nothing; a double-click on its heading does, and on its name collapses
  it. A setup's right-click: Collapse, Hide. Hidden, the "1 hidden" button shows over
  the grid, its list showing the setup again; Show all. Find a setup by name, typed or
  from a script: brought into sight, lit, shown if it was hidden. A heading dragged
  moves its setup, a line showing where it will land; Move left and right; back in
  setup order. Nothing of the setups list or the take cards is there.
- Takes opened over the page: 36A-1 a lane beside the lines (a bar for each pass, its
  last picked); pass 1 picked: what it said under JANE's line, stopped, the line taller
  and the columns still level; its lane's tip names it and its passes; a pass's bar's
  right-click ▸ Note for pass 1…: typed in a small field, kept with the scene, in the
  tips, one undo step; Ctrl-click opens 36B-1 beside it; Thumbnail off for 36B kept for
  the setup; its lane's right-click ▸ Close closes it; a pass's bar double-clicked marks
  that pass's line. 36A-1's reset: stopped in JANE's line, back to its start, pass 2
  beginning with it. 36B-1 loaded in the source monitor opens over the page by itself.
  Another scene, none open.
- Selections: 36A-1's column dragged down from TOM's line to JANE's makes a selection
  of its pass 1; Ctrl adds another (36B-1); trimmed a word; kept with the scene; Mark in
  the Source marks round it; Splice all lays both in at the record playhead, end to end,
  as one undo step; Remove takes one off; the scene's selections come back with it.
- Setups by the page: each take says which pages it says a speech on (the engine's).
  Hide setups with no dialogue on this page is a setting, off to start: on, the setups
  with none on the page being read are not shown and follow the page as it scrolls,
  counted on the hidden button, nothing written to the scene; a setup with a take still
  being lined up stays. Only setups that cover the marked lines narrows them the same way.
- A double-click where a take says no line (a character's name between two speeches)
  loads the take in the source monitor at about that place, as the engine works it
  out; in a lane, by that pass. No undo step.
- More columns than fit: a scroll bar under the grid takes them across, the page
  staying put.
- Nearly: a speech mostly said as written graded "nearly" by the header's Nearly
  setting (every take graded again as it changes, nothing lined up again); words left
  out struck through on the page; Line up the takes again; a new draft's lines line
  the takes up again.
- Scrolled down, a take opened: the line showing stays put on the screen. Each speech
  is numbered on the page as the tips and selections count lines.
- The order kept: ten setups, each one narrow column and none hidden; one expanded, one
  hidden, one moved to the front. The order and how each shows come back the same after
  another scene and back, the panel made again, the Page closed and opened, and the
  project closed and opened; a setup added later goes at the end, narrow, the rest as
  they were.
- Headings where the setups start: a scene of three pages whose setups start on page
  1, 2 and 3. Each heading sits right above the first line its setup says, the column
  blank above it; scrolled past, it stays at the top of the grid; a setup that says no
  line keeps its heading at the top. Dragged, right-clicked, double-clicked and found
  where it is. The mini map at the grid's right: a mark wherever a setup says a line, a
  line at each page's end, a frame that follows the scroll, a click that moves the
  view (across too), a hidden setup's marks dim, drawn again only when something
  changes; its switch and setting, on to start with.
- With --script, a real script loaded the same way: its scenes counted, and the Page on
  its first numbered scene shows its pages.
"""

import argparse
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
import check_media as TS  # noqa: E402  (where a transcript is kept, for writing one)
from check_media import widen, grabbed  # noqa: E402
from editbrain.client import Engine  # noqa: E402
from editbrain_shell import layout as L  # noqa: E402
from editbrain_shell import pages as P  # noqa: E402
from m7_shell_check import Check, LAYOUT, cut  # noqa: E402
import script_check as SC  # noqa: E402

# How the engine keeps the script and a scene's takes in the project.
SCRIPT, FILE_PROP, SOURCE_PROP = "editbrain.script", "editbrain.script_file", "editbrain.script_source"
CONTENTS, SCENE_OF, SCENE, NAME = "editbrain.contents", "editbrain.scene_of", "editbrain.scene", "editbrain.name"


def natural(number):
    """A scene number as it sorts: 4 before 16, 16A after 16."""
    import re
    return [int(x) if x.isdigit() else x.lower() for x in re.findall(r"\d+|\D+", str(number))]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--socket")
    ap.add_argument("--script", help="a real script to load too")
    a = ap.parse_args()
    os.makedirs(a.dir, exist_ok=True)
    from PySide6 import QtCore, QtGui, QtWidgets
    from editbrain_shell import actions as A
    from editbrain_shell.__main__ import dark
    from editbrain_shell.shell import Shell

    c = Check()
    e = Engine(a.socket)
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    dark(app)

    def until(test, secs=3.0):
        t0 = time.perf_counter()
        while time.perf_counter() - t0 < secs:
            app.processEvents()
            if test():
                return True
            time.sleep(0.005)
        return False

    def settle(secs=0.3):
        until(lambda: False, secs)

    sh = None
    try:
        seq, clip = cut(e, a.dir)
        e.set_preference(LAYOUT, L.default())
        sh = Shell(e)
        settle(1.5)
        ctx = A.Context(sh, None)

        def run(name, **kw):
            return A.ACTIONS[name].fn(ctx, **kw)

        from editbrain_shell import menus as M_
        from editbrain_shell import page_grid as G_
        from editbrain_shell import settings as ST_

        def menu_of(show, pick=None):
            """What a menu holds: (text, lit) of each entry, its submenus' too, the menu
            not shown; `pick`: the lit entry whose text starts so is chosen."""
            seen, exec1 = [], M_.Menu.exec

            def stand_in(self_, at):
                self_.finish()

                def walk(q):
                    for a_ in q.actions():
                        if a_.isSeparator() and not a_.text():
                            continue
                        seen.append((a_.text().split("\t")[0], a_.isEnabled(), a_))
                        if a_.menu() is not None:
                            walk(a_.menu())
                walk(self_.q)
                hit = next((a_ for t, on, a_ in seen if pick is not None and t.startswith(pick) and on and a_.menu() is None), None)
                if hit is not None:
                    hit.trigger()
            M_.Menu.exec = stand_in
            try:
                show()
            finally:
                M_.Menu.exec = exec1
            return [(t, on) for t, on, _ in seen]

        Ty, B, M = QtCore.QEvent.Type, QtCore.Qt.MouseButton, QtCore.Qt.KeyboardModifier

        def mouse(kind, x, y, buttons, mods=M.NoModifier):
            pos = QtCore.QPointF(x, y)
            QtWidgets.QApplication.sendEvent(g.viewport(), QtGui.QMouseEvent(kind, pos, QtCore.QPointF(g.viewport().mapToGlobal(pos.toPoint())),
                                                                          B.LeftButton if kind != Ty.MouseMove else B.NoButton, buttons, mods))

        def right_click(x, y, pick=None):
            """A right-click on the grid at (x, y): what its menu holds, `pick` chosen."""
            at = QtCore.QPoint(int(x), int(y))
            return menu_of(lambda: QtWidgets.QApplication.sendEvent(g.viewport(), QtGui.QContextMenuEvent(QtGui.QContextMenuEvent.Reason.Mouse, at, g.viewport().mapToGlobal(at))), pick)

        def col_mid(sid, clip=None):
            """The middle of setup `sid`'s column (its take `clip`'s) in the grid's viewport."""
            col = next(c_ for c_ in g.cols if c_[1]["id"] == sid and (clip is None or (c_[2] is not None and c_[2]["clip"] == clip)))
            return g.cols_left() + col[3] + col[4] / 2

        def line_mid(ln):
            """The middle of scene line `ln` down the grid's viewport."""
            return next(y + h / 2 for y, h, l_, _ in g.line_rows() if l_ == ln) - g.verticalScrollBar().value()

        def kept_view(key):
            """A value kept with scene 36 (a view value of its bin)."""
            b_ = P.scene_bin(P.the_script(e), "36")
            return e.view(b_).get(b_, {}).get(key)

        def hy(part="name", sid=None):
            """A place down setup `sid`'s heading (not given: the first setup's): on its
            name, or on its takes' slates."""
            sid = sid or g.cols[0][1]["id"]
            return g.head_top(sid) + g.head() - (G_.HEAD_H - 8 if part == "name" else 14)

        shape = lambda: [(c_[1]["id"], c_[0]) for c_ in g.cols]  # noqa: E731  (each column: its setup, one for the setup or a take's)

        print("== the Page")
        run("window.page")
        settle(0.5)
        host = sh.widgets.get("pages")
        page = host.instance if host is not None else None
        c.expect(page is not None and type(page).__name__ == "Page", "the tool strip's Page opens")
        if page is None:
            raise RuntimeError("no Page")
        bins_host = sh.widgets.get("bins")
        c.expect(host.isVisible() and bins_host is not None and bins_host.isVisible() and not any(st.count() > 1 and st.widget(1).isAncestorOf(host) for st in sh.stacks()),
                 "beside the bins, not over them: takes dropped from a bin, both showing (layout.BESIDE_KINDS)")
        from editbrain_shell import tool_strip as STRIP
        c.expect(("pages", "window.page", "Page") in STRIP.TOOLS, "a Page button on the tool strip")
        v = page.view
        c.expect(v.stack.currentWidget() is v.empty and v.bar.isHidden(), "no script yet: it says how to load one")

        print("== the script loaded")
        pdf = os.path.join(a.dir, "kitchen.pdf")
        SC.write_pdf(pdf, [SC.PAGE1, SC.PAGE2])
        version = e.project()["version"]
        got = run("script.bring_in", path=pdf)
        settle(0.5)
        scripts = e.objects(kinds=[SCRIPT])
        sp = scripts[0]["props"] if scripts else {}
        c.expect(got and got["scenes"] == 2 and len(scripts) == 1 and sp.get(FILE_PROP) and sp.get(SOURCE_PROP, {}).get("kind") == "pdf",
                 f"one script in the project, the file copied in, two scenes ({got})")
        c.expect(e.project()["version"] == version + 1 and e.project()["undo"] == "Load the script", f"one undo step ({e.project()['undo']})")
        v.refresh()
        c.expect(v.scenes.count() == 2 and v.key == "36" and v.stack.currentWidget() is v.column and v.shown_pages == ["1", "2"],
                 f"the first scene, 36, its two pages; both scenes in the list ({v.key}, {v.shown_pages}, {v.scenes.count()})")
        lines = [(pg, ln["kind"], mine) for pg, rows in v.column.items for ln, mine in rows]
        c.expect(("2", "heading", False) in lines and all(mine for pg, k, mine in lines if pg == "1"),
                 "scene 37's lines on page 2 dimmed, page 1 all its own")
        c.expect(v.column.grab().width() > 0 and "no takes" in v.info.text(), f"the page drawn; no takes yet ({v.info.text()})")
        v.show_original(True)
        settle(0.3)
        c.expect(v.stack.currentWidget() is v.original and v.original.pages == [0, 1], f"Original: the PDF's pages 1 and 2 ({v.original.pages})")
        c.expect(not v.original.grab().isNull(), "drawn as printed")
        v.show_original(False)
        v.go_to_scene("37")
        c.expect(v.shown_pages == ["2"] and page.ctx.args.get("scene") == "37" and v.scenes.currentIndex() == 1,
                 f"switched to 37: page 2 alone, kept for next time ({v.shown_pages})")
        page.previous_scene()
        c.expect(v.key == "36", "the scene before: 36")
        page.next_scene()
        c.expect(v.key == "37", "the next: 37")
        v.go_to_scene("36")

        print("== takes")
        got = run("script.add_takes", scene="36", clips=[clip, seq])
        sobj = P.the_script(e)
        b = P.scene_bin(sobj, "36")
        bo = e.objects(ids=[b])[0] if b else {"props": {}}
        c.expect(got["added"] == [clip] and got["refused"] == [seq] and bo["props"].get(CONTENTS) == [clip],
                 f"the clip a take of 36, in a bin of its own, the sequence refused ({got}, {bo['props'].get(CONTENTS)})")
        undo_name = e.project()["undo"]
        e.undo()
        c.expect(P.takes_of(e, P.the_script(e), "36") == [] and not P.scene_bin(P.the_script(e), "36"),
                 f"one undo step ({undo_name}): the take, and the scene's bin, gone")
        e.redo()
        c.expect(P.takes_of(e, P.the_script(e), "36") == [clip], "redone: back")
        c.expect(bo["props"].get(SCENE_OF) == sobj["id"] and bo["props"].get(SCENE) == "36", "the bin says whose takes it holds")
        bins = next(w.instance for w in sh.widgets.values() if w.instance is not None and type(w.instance).__name__ == "Bins")
        bins.reload()
        c.expect(b not in bins.objects, "the Bins panel doesn't show it")
        again = run("script.add_takes", scene="36", clips=[clip])
        c.expect(again["added"] == [] and P.takes_of(e, P.the_script(e), "36") == [clip], "a take already there isn't added twice")
        c.expect(P.takes_of(e, P.the_script(e), "37") == [], "scene 37 has none of 36's")
        gone = run("script.remove_takes", scene="36", clips=[clip])
        c.expect(gone["removed"] == [clip] and P.takes_of(e, P.the_script(e), "36") == [] and e.objects(ids=[clip]),
                 f"removed from the scene, the clip itself kept ({gone})")
        c.expect(e.project()["undo"].startswith("Remove 1 take from scene 36"), f"one undo step ({e.project()['undo']})")
        e.undo()
        c.expect(P.takes_of(e, P.the_script(e), "36") == [clip], "undone: a take again")
        settle(0.3)
        v.refresh()
        c.expect("1 take" in v.info.text(), f"the Page counts it ({v.info.text()})")

        print("== a new draft")
        got = run("script.bring_in", text=SC.FOUNTAIN, how="replace")
        settle(0.3)
        c.expect(len(e.objects(kinds=[SCRIPT])) == 1 and e.project()["undo"] == "New draft of the script", f"still one script ({e.project()['undo']})")
        v.refresh()
        c.expect(v.shown_pages == ["1"] and P.takes_of(e, P.the_script(e), "36") == [clip], f"scene 36 on page 1 alone now, its take kept ({v.shown_pages})")
        c.expect(not e.objects(kinds=[SCRIPT])[0]["props"].get(FILE_PROP), "pasted: no file kept")
        e.undo()
        settle(0.3)
        v.refresh()
        c.expect(v.shown_pages == ["1", "2"] and e.objects(kinds=[SCRIPT])[0]["props"].get(FILE_PROP), "undone: the PDF back, its two pages")
        papers = [(y, h) for y, h, kind, _ in v.column.drawn if kind == "paper"]
        c.expect(len(papers) == 2 and papers[1][0] >= papers[0][0] + papers[0][1] + v.column.PAGE_GAP - 1, f"each page a sheet of its own, the window between them ({papers})")
        v.go_to_page("2")
        settle(0.2)
        c.expect(v.jump.currentData() == "2", f"gone to page 2: the list of pages says so ({v.jump.currentText()})")
        bar = v.column.verticalScrollBar()
        bar.setRange(0, int(papers[1][0] + papers[1][1]))  # as on a Page too short to show both
        bar.setValue(int(papers[1][0]))
        settle(0.2)
        c.expect(v.column.page_in_view() == "2" and v.jump.currentData() == "2", f"scrolled down to page 2: it says page 2 ({v.jump.currentText()})")
        bar.setValue(0)
        settle(0.1)
        at_top = v.column.page_in_view()
        seen = v.jump.currentData()  # the list follows the scroll by itself
        v.column.layout()
        c.expect(at_top == "1" and seen == "1", f"back at the top: page 1 again ({at_top}, {seen})")

        print("== more of the script, a file at a time")
        before = [P.scene_key(s, i) for i, s in enumerate(P.scenes_of(P.the_script(e)))]
        more = os.path.join(a.dir, "scene4.pdf")
        SC.write_pdf(more, [[(x[0], "4" if x[1] == "36" else x[1]) if x else None for x in SC.PAGE1]])
        got = run("script.bring_in", path=more)
        settle(0.3)
        sc = P.the_script(e)
        keys = [P.scene_key(s, i) for i, s in enumerate(P.scenes_of(sc))]
        new = [k for k in keys if k not in before]
        c.expect(got and got.get("added") and set(before) < set(keys) and new and e.project()["undo"] == "Add to the script",
                 f"a file of other scenes is added to the script: the scenes it had stay ({before} then {keys}; {e.project()['undo']})")
        c.expect(keys == sorted(keys, key=natural), f"in the script's order, by number ({keys})")
        froms = {P.scene_key(s, i): (s.get(P.SCENE_FILE) or {}).get("name") for i, s in enumerate(P.scenes_of(sc))}
        c.expect(froms.get("36") == "kitchen.pdf" and froms.get(new[0]) == "scene4.pdf", f"each scene keeps the file it came from, for its own pages ({froms})")
        c.expect(P.takes_of(e, sc, "36") == [clip], "and its takes")
        run("script.show_scene", scene=new[0])
        settle(0.5)
        v.refresh()
        c.expect(v.key == new[0] and v.shown_pages == ["1"] and not any(l[0].get("number") == "36" for _, lines in v.column.items for l in lines),
                 f"its page 1 is its own file's, not the other's ({v.shown_pages})")
        got = run("script.bring_in", path=pdf)
        settle(0.3)
        keys2 = [P.scene_key(s, i) for i, s in enumerate(P.scenes_of(P.the_script(e)))]
        c.expect(got and got.get("added") and keys2 == keys, f"a file of scenes it has, loaded again, takes their place: none lost ({keys2})")
        for _ in range(2):
            e.undo()
        settle(0.3)
        run("script.show_scene", scene="36")
        settle(0.5)
        v.refresh()
        c.expect([P.scene_key(s, i) for i, s in enumerate(P.scenes_of(P.the_script(e)))] == before and v.key == "36", "undone twice: the script as it was")

        print("== lined up against the page")
        # The clip's sound says scene 36 after the slate, with a false start: its words
        # written as a transcript (a third of a second each, with a pause of 0.6 s after
        # TOM's line), indexed.
        said = ("scene thirty six take one action I'm on my way. You said you'd be home sorry sorry "
                "You said you'd be home by nine. You always say nine. And it's always ten.").split()
        a1 = next(t for t in e.timeline(seq)["tracks"] if t["name"] == "A1")
        media = a1["items"][0]["plays"]["media"]
        path = TS.transcript_path(e, media)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"media": media, "model": "check", "language": "en",
                       "words": [{"text": w, "start": at + k / 3, "end": at + (k + 1) / 3, "p": 0.9, "heard": at + k / 3, "aligned": True}
                                 for k, w in enumerate(said) for at in [1 + 0.6 * (k > said.index("way."))]],
                       "sentences": [[0, len(said) - 1]], "pauses": []}, f)
        e.index_words([media])
        e.set_property(clip, NAME, "36A-1")
        cam2 = e.add_clip("36B-1", media)
        v.go_to_scene("36")
        v.groups_for = None
        t0 = time.perf_counter()
        v.refresh()
        shown = time.perf_counter() - t0
        going = v.lining_up == "36" and "lining up" in v.showing.text()
        done = bool(v.groups) and all(t["passes"] is not None for gr in v.groups for t in gr["takes"])
        c.expect(shown < 0.4 and (going or done),
                 f"its takes lined up by the engine on a thread, unasked, the Page shown at once, saying so while it goes ({shown:.2f} s, {going}, {done}, {v.showing.text()!r})")
        for _ in range(200):
            if v.lining_up is None:
                break
            settle(0.05)
        settle(0.2)
        g36a = next((g for g in v.groups if g["id"] == "36A"), None)
        t1 = g36a["takes"][0] if g36a and g36a["takes"] else None
        ps = t1["passes"] if t1 else None
        c.expect(ps is not None and len(ps) == 2, f"36A-1's passes: TOM's line and a false start of JANE's, then her whole speech ({ps and [p['lines'] for p in ps]})")
        jane = [ln for ln, l in enumerate(P.find_scene(P.scenes_of(P.the_script(e)), "36")[1]["lines"]) if l.get("kind") == "dialogue" and l.get("who") == "JANE"][0]
        tom_ = [ln for ln, l in enumerate(P.find_scene(P.scenes_of(P.the_script(e)), "36")[1]["lines"]) if l.get("kind") == "dialogue" and l.get("who") == "TOM"][0]
        if ps and len(ps) == 2:
            c.expect(ps[0]["lines"].get(jane, {}).get("status") == "stopped" and ps[1]["lines"].get(jane, {}).get("status") == "as written",
                     f"the false start stopped part way, the next go as written ({ps[0]['lines']}, {ps[1]['lines']})")
        g = v.grid
        c.expect([(gr["id"], gr["mode"]) for gr in v.groups] == [("36A", "comb")] and [(c_[0], c_[4]) for c_ in g.cols] == [("comb", G_.COMB_W)] and not kept_view(G_.MODES_VIEW),
                 f"the grid: setup 36A comes in as one narrow column, its take's two passes in it, nothing written to the scene ({shape()}, {g.cols and g.cols[0][4]} px)")
        c.expect(g.comb_count(v.groups[0], jane) == 2, f"which counts the passes that say each line: 2 say JANE's ({g.comb_count(v.groups[0], jane)})")
        g.verticalScrollBar().setValue(0)
        settle(0.1)
        got_ = right_click(col_mid("36A"), hy())
        c.expect(got_[0][0] == "Setup 36A" and ("Expand to its takes", True) in got_ and ("Hide", True) in got_ and ("Move left", False) in got_ and ("Move right", False) in got_
                 and ("Order setups", True) in got_ and ("Thumbnail", True) in got_ and any(t.startswith("Remove 36A-1 from scene 36") for t, _ in got_),
                 f"right-click its heading: Expand to its takes, Hide, Move left and right (grayed, alone), Order setups, Thumbnail, its take off the scene ({[t for t, _ in got_]})")
        right_click(col_mid("36A"), line_mid(jane), pick="Expand to its takes")
        c.expect(shape() == [("36A", "take")] and g.cols[0][2]["short"] == "1" and (kept_view(G_.MODES_VIEW) or {}).get("36A") == "open",
                 f"Expand to its takes, from its column's right-click: a column for its take 1, kept with the scene ({shape()}, {kept_view(G_.MODES_VIEW)})")
        if t1:
            c.expect(g.cell_status(t1, jane) == ("as written", True), f"by JANE's line: said as written, and a restart marked ({g.cell_status(t1, jane)})")
            rows = {ln: (y, h) for y, h, ln, _ in g.line_rows()}
            c.expect(jane in rows, "each cell level with its line on the page")
            v.play_take_line(t1, jane)
            settle(0.3)
            e.pause()
            mi, mo = e.marks(clip)
            c.expect(mi is not None and mo is not None and mi < ps[1]["lines"][jane]["start"] + 1 and mo > ps[1]["lines"][jane]["end"] - 1,
                     f"a cell clicked: that take saying that line (its best pass) marked in the source ({mi}, {mo})")
        run("script.pass_note", scene="36", clip=clip, n=1, note="false start")
        c.expect(P.notes_of(e, P.the_script(e), "36").get(clip, {}).get(1) == "false start", "a note on pass 1, kept with the scene")
        e.undo()
        c.expect(not P.notes_of(e, P.the_script(e), "36").get(clip), "one undo step")
        kept = e.view(P.scene_bin(P.the_script(e), "36")).get(P.scene_bin(P.the_script(e), "36"), {}).get(P.PASSES_VIEW) or {}
        c.expect(str(clip) in kept, "the passes kept with the scene, not worked out again each time")

        print("== nearly as written, and lined up again")
        was_nearly = e.preferences(P.NEARLY_PREF).get(P.NEARLY_PREF)
        try:
            host = sh.widgets["pages"]
            field = getattr(host.instance, "nearly_field", None) if host.header() is not None else None
            c.expect(field is not None and field.value() == round(v.nearly() * 100), f"Nearly in the Page's header ({field and field.value()})")

            def graded(at):
                rows_ = [r for gr in v.groups for t in gr["takes"] for p_ in t["passes"] or [] for r in p_["lines"].values()]
                return rows_ and all(r["status"] == ("nearly" if r.get("base") == "different" and r.get("score", 0) >= at else r.get("base")) for r in rows_)
            v.set_nearly(50)
            c.expect(e.preferences(P.NEARLY_PREF).get(P.NEARLY_PREF) == 50 and graded(0.5), "set to 50%: kept, and every take graded by it")
            v.set_nearly(100)
            c.expect(graded(1.0) and not any(r["status"] == "nearly" for gr in v.groups for t in gr["takes"] for p_ in t["passes"] or [] for r in p_["lines"].values()),
                     "at 100%: none nearly")
            b36 = P.scene_bin(P.the_script(e), "36")
            sig = ((e.view(b36).get(b36, {}).get(P.PASSES_VIEW) or {}).get(str(clip)) or {}).get("sig", "")
            c.expect(len(sig) == 16, f"kept with what it was made from (the take's words and the scene's lines), to be lined up again when they change ({sig!r})")
            # The words a take left out struck through, those changed underlined.
            img = QtGui.QImage(400, 60, QtGui.QImage.Format.Format_ARGB32)
            pics = []
            for marks in (None, {"left out": [1, 2], "changed": [4]}):
                img.fill(QtGui.QColor("white"))
                pa = QtGui.QPainter(img)
                pa.setPen(QtGui.QColor("black"))
                pa.drawText(QtCore.QRectF(4, 4, 380, 50), int(QtCore.Qt.TextFlag.TextWordWrap), "You said you'd be home by nine.")
                if marks:
                    spans = [[0, 3], [4, 8], [9, 14], [15, 17], [18, 22], [23, 25], [26, 31]]  # as GetScript gives a line's words
                    P.mark_words(pa, QtCore.QPointF(4, 4), 380, "You said you'd be home by nine.", pa.font(), marks, spans)
                pa.end()
                pics.append(img.copy())
            c.expect(pics[0] != pics[1], "words left out and changed marked on the page")
            b36 = P.scene_bin(P.the_script(e), "36")
            ok = v.line_up_again()
            gone = v.lining_up == "36" and "lining up" in v.showing.text()
            until(lambda: v.lining_up is None, 10)
            settle(0.3)
            back_ = str(clip) in (e.view(b36).get(b36, {}).get(P.PASSES_VIEW) or {})
            c.expect(ok and gone and back_ and v.groups and all(t["passes"] for gr in v.groups for t in gr["takes"]),
                     f"Line up the takes again: asked of the engine and said to be going, lined up afresh, kept again ({ok}, {gone}, {back_})")
        finally:
            e.set_preference(P.NEARLY_PREF, was_nearly) if was_nearly is not None else e.set_preference(P.NEARLY_PREF, remove=True)

        print("== adding takes, and setups")
        R_, S_, Pt_ = QtCore.QRect, QtCore.QSize, QtCore.QPoint
        scr_ = R_(0, 0, 1000, 800)
        placed = [P.place_popup(R_(100, 100, 80, 24), S_(420, 300), scr_), P.place_popup(R_(900, 100, 80, 24), S_(420, 300), scr_),
                  P.place_popup(R_(900, 700, 80, 24), S_(420, 300), scr_), P.place_popup(R_(-50, 100, 80, 24), S_(420, 790), scr_),
                  P.place_popup(R_(-200, 500, 80, 24), S_(420, 400), R_(-1920, 0, 1920, 1080))]
        c.expect(placed == [Pt_(100, 124), Pt_(580, 124), Pt_(580, 400), Pt_(0, 10), Pt_(-420, 524)],
                 f"a pop-up's place: under its button; in from the screen's right edge; over the button with no room under; in from the top and left; on a screen at the left ({placed})")
        v.offer_takes()
        settle(0.2)
        pop, lst, go = getattr(v, "offered", (None, None, None))
        c.expect(lst is not None and lst.count() == 1 and lst.item(0).data(QtCore.Qt.ItemDataRole.UserRole) == cam2, "+ Add takes: 36B-1 says the scene's lines too")
        if pop is not None:
            button_ = R_(v.add_takes.mapToGlobal(Pt_(0, 0)), v.add_takes.size())
            room_ = (QtGui.QGuiApplication.screenAt(button_.center()) or v.screen()).availableGeometry()
            c.expect(pop.isVisible() and room_.contains(pop.frameGeometry()) and (pop.pos() - P.place_popup(button_, pop.size(), room_)).manhattanLength() <= 4,  # (the offscreen platform gives a window a 2-pixel frame)
                     f"its pop-up is placed so, for its button and the screen the button is on: all of it on that screen ({pop.frameGeometry()} in {room_}, for {button_}: {P.place_popup(button_, pop.size(), room_)}, {pop.isVisible()})")
            ticked = lambda: [lst.item(k).checkState() == QtCore.Qt.CheckState.Checked for k in range(lst.count())]  # noqa: E731
            none0 = ticked()
            pop.tick_all.click()
            all1 = ticked()
            pop.untick_all.click()
            c.expect(not any(none0) and all(all1) and not any(ticked()), f"Tick all ticks every clip in the list, Untick all none ({none0}, {all1}, {ticked()})")
        if lst is not None and lst.count():
            lst.item(0).setCheckState(QtCore.Qt.CheckState.Checked)
            go()
            settle(0.3)
            for _ in range(200):  # 36B-1 lined up on the thread
                if v.lining_up is None:
                    break
                settle(0.05)
            settle(0.2)
        c.expect(P.takes_of(e, P.the_script(e), "36") == [clip, cam2], "ticked and added: a take")
        c.expect([(gr["id"], gr["mode"]) for gr in v.groups] == [("36A", "open"), ("36B", "comb")] and shape() == [("36A", "take"), ("36B", "comb")],
                 f"a second setup, in as one narrow column; 36A as it was left ({shape()})")
        # Room for the page and its columns side by side: the Page as wide as it needs.
        if host.width() < 1100:
            win = host.window()
            if win.width() < 1500:
                win.showNormal()
                win.resize(1600, max(win.height(), 800))
                settle(0.4)
            widen(host, 1100)  # from the bins beside it, then from the monitors
            settle(0.4)
            print(f"  (the Page widened: {v.width()} px)")
        g36b = next(gr for gr in v.groups if gr["id"] == "36B")
        c.expect(g.comb_count(g36b, jane) == 2 and v.showing.text().startswith("2 setups · 1 expanded") and v.hidden_button.isHidden(),
                 f"36B's one column: 2 passes say JANE's line; the line over the grid says what shows, no hidden button ({v.showing.text()!r})")
        g.verticalScrollBar().setValue(0)
        settle(0.1)
        g.close_all()
        mouse(Ty.MouseButtonPress, col_mid("36B"), line_mid(jane), B.LeftButton)
        mouse(Ty.MouseButtonRelease, col_mid("36B"), line_mid(jane), B.NoButton)
        c.expect(g36b["mode"] == "comb" and not g.open, f"a click on a narrow setup's column expands nothing and opens nothing ({g36b['mode']}, {len(g.open)} open)")
        mouse(Ty.MouseButtonPress, col_mid("36B"), hy("slate"), B.LeftButton)
        mouse(Ty.MouseButtonRelease, col_mid("36B"), hy("slate"), B.NoButton)
        c.expect(g36b["mode"] == "comb", "nor does a click on its heading")
        mouse(Ty.MouseButtonDblClick, col_mid("36B"), hy("slate"), B.LeftButton)
        mouse(Ty.MouseButtonRelease, col_mid("36B"), hy("slate"), B.NoButton)
        c.expect(shape() == [("36A", "take"), ("36B", "take")] and kept_view(G_.MODES_VIEW).get("36B") == "open", f"a double-click on its heading expands it, kept with the scene ({shape()})")
        mouse(Ty.MouseButtonDblClick, col_mid("36B"), hy(), B.LeftButton)
        mouse(Ty.MouseButtonRelease, col_mid("36B"), hy(), B.NoButton)
        c.expect(shape() == [("36A", "take"), ("36B", "comb")] and not g.open, f"and one on its name collapses it again ({shape()})")
        got_ = right_click(col_mid("36A"), line_mid(jane))
        names_ = [t for t, _ in got_]
        c.expect(names_[0] == "36A-1" and "Open over the page" in names_ and ("Close all", False) in got_ and "Note for pass 2…" in names_ and "Note for another pass" in names_
                 and "Note for pass 1…" in names_ and names_.index("Setup 36A") < names_.index("Collapse to one column") < names_.index("Hide"),
                 f"right-click a take's column by JANE's line: the take's own (open it, a note for the pass that says the line best, for another), then its setup's ({names_})")
        c.expect(not g.open, "and the right-click itself opened nothing")
        right_click(col_mid("36A"), line_mid(jane), pick="Collapse to one column")
        c.expect(shape() == [("36A", "comb"), ("36B", "comb")] and kept_view(G_.MODES_VIEW) == {"36A": "comb", "36B": "comb"}, f"Collapse to one column: both setups narrow, kept with the scene ({shape()})")
        version_ = e.project()["version"]
        right_click(col_mid("36A"), hy(), pick="Hide")
        c.expect(shape() == [("36B", "comb")] and kept_view(G_.MODES_VIEW).get("36A") == "hide" and e.project()["version"] == version_, f"Hide, from its heading's right-click: its column gone, kept with the scene, no undo step ({shape()})")
        c.expect(v.hidden_button.isVisibleTo(v) and v.hidden_button.text() == "1 hidden" and v.showing.text().startswith("1 of 2 setups showing"),
                 f"a button over the grid says so: 1 hidden ({v.hidden_button.text()!r}, {v.showing.text()!r})")
        got_ = menu_of(lambda: v.hidden_button.click())
        c.expect([t for t, _ in got_][:3] == ["Hidden by hand · 1", "36A · 1 take", "Show all"], f"its list: the setup hidden, under what hid it, and Show all ({[t for t, _ in got_]})")
        menu_of(lambda: v.hidden_button.click(), pick="36A")
        settle(0.1)
        c.expect(shape() == [("36A", "comb"), ("36B", "comb")] and v.hidden_button.isHidden() and g.lit == "36A", f"chosen there: shown again as one column, its heading lit, the button gone ({shape()}, {g.lit})")
        run("page.hide_setup", setup="36A")
        run("page.hide_setup", setup="36B")
        c.expect(not g.cols and v.hidden_button.text() == "2 hidden", f"both hidden: 2 hidden ({v.hidden_button.text()!r})")
        menu_of(lambda: v.hidden_button.click(), pick="Show all")
        c.expect(shape() == [("36A", "comb"), ("36B", "comb")] and v.hidden_button.isHidden() and v.showing.text().startswith("2 setups"), f"Show all: both back, the button gone ({shape()}, {v.showing.text()!r})")
        g.hover = ("36B", None)
        c.expect(run("page.hide_setup") == "36B" and shape() == [("36A", "comb")], "with no setup named (on a key), the setup under the pointer is the one hidden")
        g.hover = None
        c.expect(run("page.find_setup", text="36b") == "36B" and shape() == [("36A", "comb"), ("36B", "comb")] and g.lit == "36B",
                 f"Find a setup, by a script: 36b finds 36B, shown again since it was hidden, its heading lit ({g.lit})")
        until(lambda: g.lit is None, 3)
        c.expect(g.lit is None, "lit for a moment only")
        v.find_setup()
        settle(0.2)
        pop_, field_, lst_, go_ = getattr(v, "finding", (None, None, None, None))
        c.expect(pop_ is not None and pop_.isVisible() and lst_.count() == 2, f"Find a setup…: a small list of the scene's setups to type into ({lst_ is not None and lst_.count()})")
        if pop_ is not None:
            field_.setText("36a-1")
            c.expect([lst_.item(k).data(QtCore.Qt.ItemDataRole.UserRole) for k in range(lst_.count())] == ["36A"], "typed, it narrows by setup or take: 36a-1 lists only 36A")
            field_.returnPressed.emit()
            settle(0.1)
            c.expect(g.lit == "36A" and not pop_.isVisible(), f"Enter goes to it: its heading lit, the list gone ({g.lit})")
        c.expect(run("page.find_setup", text="nothing like it") is None, "a find with nothing to find says so, and goes nowhere")
        v.go_to_scene("37")
        v.go_to_scene("36")
        g36b = next(gr for gr in v.groups if gr["id"] == "36B")
        c.expect(shape() == [("36A", "comb"), ("36B", "comb")], "each setup as it was left, the scene shown again")

        print("== setups moved")
        g.verticalScrollBar().setValue(0)
        settle(0.1)
        xa, xb = col_mid("36A"), col_mid("36B")
        mouse(Ty.MouseButtonPress, xb, hy(), B.LeftButton)
        mouse(Ty.MouseMove, xb - 3, hy(), B.LeftButton)
        c.expect(g.head_drag is not None and not g.head_drag["moved"], "a heading pressed and barely moved is not yet dragged")
        for k in range(1, 6):
            mouse(Ty.MouseMove, xb + (xa - 12 - xb) * k / 5, hy(), B.LeftButton)
        drag_ = dict(g.head_drag or {})
        img_ = grabbed(g.viewport())
        lx_ = int(g.drop_line_x(0))
        focus_ = sh.theme.color("focus").name()
        c.expect(drag_.get("moved") and drag_.get("to") == 0 and img_.pixelColor(lx_, g.head() + 40).name() == focus_,
                 f"36B's heading dragged left past 36A: a line down the grid where it will land, before 36A ({drag_.get('to')}, {img_.pixelColor(lx_, g.head() + 40).name()} for {focus_})")
        g.viewport().grab().save(os.path.join(a.dir, "setup_dragged.png"))
        mouse(Ty.MouseButtonRelease, xa - 12, hy(), B.NoButton)
        settle(0.2)
        c.expect([gr["id"] for gr in v.groups] == ["36B", "36A"] and shape() == [("36B", "comb"), ("36A", "comb")] and kept_view(G_.ORDER_VIEW) == ["36B", "36A"],
                 f"let go: 36B before 36A across the grid, kept with the scene ({shape()}, {kept_view(G_.ORDER_VIEW)})")
        v.go_to_scene("37")
        v.go_to_scene("36")
        c.expect([gr["id"] for gr in v.groups] == ["36B", "36A"], "so when the scene is shown again")
        c.expect(G_.moved_order(["1A", "1B", "1C", "1D"], ["1B", "1D"], "1D", 0) == ["1A", "1D", "1B", "1C"]
                 and G_.moved_order(["1A", "1B", "1C", "1D"], ["1A", "1B", "1D"], "1A", 3) == ["1B", "1C", "1D", "1A"]
                 and G_.moved_order(["1A", "1B", "1C"], ["1A", "1B", "1C"], "1B", 1) == ["1A", "1B", "1C"],
                 "moved among those showing with others hidden: it goes right before the one it lands before, every other keeping its place, the hidden too")
        got_ = right_click(col_mid("36B"), hy())
        c.expect(("Move left", False) in got_ and ("Move right", True) in got_ and ("Order setups", True) in got_, f"the first setup's right-click: Move left grayed, Move right lit, Order setups ({got_[:8]})")
        right_click(col_mid("36B"), hy(), pick="Move right")
        c.expect([gr["id"] for gr in v.groups] == ["36A", "36B"] and kept_view(G_.ORDER_VIEW) == ["36A", "36B"], f"Move right: 36A, 36B again ({[gr['id'] for gr in v.groups]})")
        g.hover = ("36B", None)
        run("page.move_setup_left")
        g.hover = None
        c.expect([gr["id"] for gr in v.groups] == ["36B", "36A"] and v.custom_order(), "Move a setup left, on the setup under the pointer: 36B first again")
        run("page.setup_order")
        settle(0.2)
        c.expect([gr["id"] for gr in v.groups] == ["36A", "36B"] and not v.custom_order() and not kept_view(G_.ORDER_VIEW), "Give up this scene's own order: 36A, 36B, the order they were moved into forgotten")

        print("== nothing of the setups list or the take cards")
        lists_ = [w_ for w_ in v.findChildren(QtWidgets.QListWidget) if w_ is not v.sel_panel.list and w_.window() is v.window()]  # (not a pop-up's)
        gone_ = [n for n in ("rail", "split", "cards", "cards_side", "chips", "close_all", "card_widgets", "fold_setup", "fold_setups", "setups_folded", "open_with_dialogue") if hasattr(v, n)]
        c.expect(not gone_ and not lists_ and not any(hasattr(G_, n) for n in ("SetupsRail", "SetupList", "DropLine", "FOLDED_VIEW", "default_modes")) and not hasattr(P, "FoldingSplit")
                 and "page.open_with_dialogue" not in A.ACTIONS,
                 f"no list of setups down the left, no column of cards at the right, nor their code ({gone_}, {len(lists_)} lists)")
        c.expect(not v.findChildren(QtWidgets.QSplitter) and v.body.width() == v.width(), f"the page and the grid have the Page's whole width ({v.body.width()} of {v.width()} px)")
        e.set_view(P.scene_bin(P.the_script(e), "36"), "page.setups_folded", ["36A"])  # as a scene kept it before
        v.go_to_scene("37")
        v.go_to_scene("36")
        c.expect(shape() == [("36A", "comb"), ("36B", "comb")], "a scene that kept folded cards from before shows as any other")
        g36b = next(gr for gr in v.groups if gr["id"] == "36B")
        v.grab()

        print("== setups by the page")
        said_on = {t["name"]: t.get("pages") for gr in v.groups for t in gr["takes"]}
        jane_page = v.scene_lines[jane].get("page")
        c.expect(v.shown_pages == ["1", "2"] and jane_page == "1" and said_on == {"36A-1": ["1"], "36B-1": ["1"]},
                 f"the engine says the pages each take says a speech on: page 1, none on page 2 ({said_on})")
        c.expect(v.setups_saying("1") == (["36A", "36B"], []) and v.setups_saying("2") == ([], ["36A", "36B"]),
                 f"so both setups have dialogue on page 1 and neither on page 2 ({v.setups_saying('1')}, {v.setups_saying('2')})")
        tk_ = next(gr for gr in v.groups if gr["id"] == "36B")["takes"][0]
        kept_pages, tk_["pages"] = tk_["pages"], None
        c.expect(v.setups_saying("2") == ([], ["36A"]), f"a setup with a take still being lined up is in neither: not known yet ({v.setups_saying('2')})")
        tk_["pages"] = kept_pages

        HIDE_, ONLY_ = "Hide setups with no dialogue on this page", "Only setups that cover"
        was_silent = e.preferences(P.HIDE_SILENT).get(P.HIDE_SILENT)
        try:
            g.verticalScrollBar().setValue(0)
            settle(0.1)
            toggle_ = getattr(page, "silent_toggle", None) if host.header() is not None else None
            c.expect(not v.hide_silent and was_silent is None and toggle_ is not None and not toggle_.isChecked() and type(page).menu_checked(sh, "page.hide_without_dialogue") is False,
                     f"Hide setups with no dialogue on this page: a setting, off unless turned on, a switch in the Page's header ({v.hide_silent}, {was_silent})")
            row_ = [s_ for s_ in ST_.settings() if P.HIDE_SILENT in s_.keys]
            c.expect(len(row_) == 1 and row_[0].control == "toggle" and row_[0].default is False, f"and a row in Settings ({[s_.title for s_ in row_]})")
            at_ = QtCore.QPoint(int(g.paper_right() - 60), int(line_mid(jane)))
            sheets = [(y, h, pg) for y, h, k, pg in g.drawn if k == "paper"]
            c.expect(g.sheet_at(at_.y()) == "1" and g.sheet_at(sheets[1][0] + 20 - g.verticalScrollBar().value()) == "2"
                     and g.sheet_at(sheets[1][0] - 4 - g.verticalScrollBar().value()) is None, "a place on the page is on its sheet; between sheets, on none")
            got_ = right_click(at_.x(), at_.y())
            names_ = [t for t, _ in got_]
            c.expect(names_[0] == "Scene 36 · page 1" and (HIDE_, True) in got_ and any(t.startswith(ONLY_) and not on for t, on in got_) and ("Show all setups", False) in got_
                     and ("Expand all setups", True) in got_ and ("Collapse all setups", False) in got_ and ("Find a setup…", True) in got_ and "This panel" in names_,
                     f"right-click on page 1 of the script: the Page's menu, the setting first, then what the grid shows of the setups ({got_[:9]})")
            c.expect(all(any(t.startswith(x) for t in names_) for x in ("Close all", "Line up the takes again", "Thumbnails over the setups", "Load the script"))
                     and not any("Open setups with dialogue" in t for t in names_), f"the Page's other commands after them ({names_})")
            got_ = menu_of(lambda: page.more_menu(QtCore.QPoint(0, 0)))
            c.expect(got_[0][0] == "Scene 36 · page 1" and (HIDE_, True) in got_, f"the Page's ⋯ is the same menu, for the page being read ({[t for t, _ in got_][:3]})")
            version_ = e.project()["version"]
            modes0 = kept_view(G_.MODES_VIEW)
            menu_of(lambda: page.more_menu(QtCore.QPoint(0, 0)), pick=HIDE_)
            settle(0.3)
            c.expect(v.hide_silent and e.preferences(P.HIDE_SILENT).get(P.HIDE_SILENT) is True and toggle_.isChecked() and type(page).menu_checked(sh, "page.hide_without_dialogue") is True,
                     "chosen in the ⋯ menu: on, kept as a setting, the header's switch on with it, its menu entry ticked")
            c.expect(shape() == [("36A", "comb"), ("36B", "comb")] and v.hidden_button.isHidden(), f"reading page 1, where both setups say a speech: both show ({shape()})")
            v.stack.setMaximumHeight(g.head() + 60)  # a Page too short to show both pages, to scroll down to the second
            settle(0.4)
            bar = g.verticalScrollBar()
            bar.setValue(bar.maximum())
            settle(0.2)
            c.expect(v.page_in_view() == "2" and not g.cols and g.hidden == {"36A": "page", "36B": "page"} and v.hidden_button.text() == "2 hidden",
                     f"scrolled down to page 2, where neither says one: both go by themselves, counted on the button ({shape()}, {g.hidden}, {v.hidden_button.text()!r})")
            c.expect(kept_view(G_.MODES_VIEW) == modes0 and e.project()["version"] == version_, "nothing written to the scene, no undo step: the setups are as they were left")
            got_ = menu_of(lambda: v.hidden_button.click())
            c.expect([t for t, _ in got_][:4] == ["No dialogue on page 2 · 2", "36A · 1 take", "36B · 1 take", "Show all"], f"the button's list says what hid them ({[t for t, _ in got_]})")
            menu_of(lambda: v.hidden_button.click(), pick="36A")
            c.expect(shape() == [("36A", "comb")] and g.hidden == {"36B": "page"}, f"one chosen there shows anyway ({shape()}, {g.hidden})")
            run("page.hide_setup", setup="36A")
            got_ = menu_of(lambda: v.hidden_button.click())
            c.expect([t for t, _ in got_][:5] == ["Hidden by hand · 1", "36A · 1 take", "No dialogue on page 2 · 1", "36B · 1 take", "Show all"],
                     f"one hidden by hand and one by the page: the list says which is which ({[t for t, _ in got_]})")
            bar.setValue(0)
            settle(0.2)
            c.expect(v.page_in_view() == "1" and shape() == [("36B", "comb")] and v.hidden_button.text() == "1 hidden", f"back up to page 1: 36B comes back by itself, 36A stays hidden by hand ({shape()})")
            run("page.show_setup", setup="36A")
            v.go_to_page("2")
            c.expect(not g.cols and v.reading == "2", f"gone to page 2 by the list of pages: they follow, though both pages are in sight ({shape()})")
            tk_["pages"] = None
            v.show_groups()
            c.expect(shape() == [("36A", "comb")] or shape() == [("36B", "comb")], f"a setup with a take still being lined up is not hidden ({shape()}, {g.hidden})")
            tk_["pages"] = kept_pages
            v.show_groups()
            n_ = run("page.show_all_setups")
            settle(0.3)
            c.expect(n_ == 2 and shape() == [("36A", "comb"), ("36B", "comb")] and not v.hide_silent and e.preferences(P.HIDE_SILENT).get(P.HIDE_SILENT) is False
                     and not toggle_.isChecked() and v.hidden_button.isHidden(), f"Show all setups: all back, the setting off again ({n_}, {shape()}, {v.hide_silent})")
            e.set_preference(P.HIDE_SILENT, True)
            settle(0.4)
            c.expect(v.hide_silent and toggle_.isChecked() and not g.cols, "turned on in Settings (or by a script): the Page follows at once")
            e.set_preference(P.HIDE_SILENT, False)
            settle(0.4)
            c.expect(not v.hide_silent and not toggle_.isChecked() and len(g.cols) == 2, "and off again")
            v.stack.setMaximumHeight(16777215)
            settle(0.4)
            v.go_to_page("1")
            bar.setValue(0)

            # Only the setups that cover the lines marked (Shift-click lines on the page).
            c.expect(run("page.only_covering") is False and not v.only_covering, "Only setups that cover the marked lines, with none marked: refused, saying to mark some")
            g.marked = (tom_, tom_)
            v.marked_changed()
            c.expect(v.covering((tom_, tom_)) == ["36A", "36B"] and v.marked_words() == "line 1", f"TOM's line marked: both setups have a pass that says it ({v.covering((tom_, tom_))}, {v.marked_words()})")
            said_tom = [(p_, p_["lines"].pop(tom_)) for p_ in tk_["passes"] if tom_ in p_["lines"]]  # as if 36B-1 didn't say it
            try:
                got_ = menu_of(lambda: page.more_menu(QtCore.QPoint(0, 0)), pick="Only setups that cover line 1")
                c.expect(v.only_covering and shape() == [("36A", "comb")] and g.hidden == {"36B": "lines"} and type(page).menu_checked(sh, "page.only_covering") is True,
                         f"Only setups that cover line 1, in the ⋯ menu: a setup with no pass saying it goes, counted on the button ({shape()}, {g.hidden})")
                got_ = menu_of(lambda: v.hidden_button.click())
                c.expect([t for t, _ in got_][:2] == ["Not saying line 1 · 1", "36B · 1 take"], f"whose list says why ({[t for t, _ in got_]})")
                g.marked = (jane, jane)
                v.marked_changed()
                c.expect(len(g.cols) == 2 and v.only_covering, "another line marked, one both say: both show")
                g.marked = (tom_, tom_)
                v.marked_changed()
                g.marked = None
                v.marked_changed()
                c.expect(len(g.cols) == 2 and not v.only_covering, "no line marked any more: all show, and it is off")
            finally:
                for p_, r_ in said_tom:
                    p_["lines"][tom_] = r_
            g.viewport().update()
        finally:
            e.set_preference(P.HIDE_SILENT, was_silent) if was_silent is not None else e.set_preference(P.HIDE_SILENT, remove=True)
            settle(0.3)
        run("page.expand_all")
        c.expect(shape() == [("36A", "take"), ("36B", "take")] and kept_view(G_.MODES_VIEW) == {"36A": "open", "36B": "open"}, f"Expand all setups: a column for each take, kept with the scene ({shape()})")
        c.expect(run("page.collapse_all") == ["36A", "36B"] and shape() == [("36A", "comb"), ("36B", "comb")], "Collapse all setups: one column each")
        run("page.expand_all")

        print("== takes opened over the page")
        t1 = next(gr for gr in v.groups if gr["id"] == "36A")["takes"][0]
        tb = next(gr for gr in v.groups if gr["id"] == "36B")["takes"][0]
        w0 = g.page_w()
        # Scrolled down the page, a take opened (its lines growing with what it said): the
        # line showing stays where it was on the screen.
        if g.open:
            g.open = []
            g.opened_changed()
            settle(0.3)
        v.stack.setMaximumHeight(260)  # a short page, to scroll down it
        settle(0.4)
        bar = g.verticalScrollBar()
        bar.setValue(bar.maximum())
        settle(0.2)
        before = g.place_on_screen()
        g.open_take(t1)
        settle(0.3)
        after = None
        if before is not None:
            y = next((ry for ry, _, l, _ in g.line_rows() if l == before[0]), None)
            after = g.viewport().mapToGlobal(QtCore.QPoint(0, int(y - bar.value()))).y() if y is not None else None
        c.expect(before is not None and after is not None and abs(after - before[1]) <= 2,
                 f"scrolled down, a take opened: the line showing stays put on the screen ({before}, {after}, scrolled to {bar.value()} of {bar.maximum()})")
        v.stack.setMaximumHeight(16777215)
        settle(0.4)
        bar.setValue(0)  # back to the top, as the steps after expect
        c.expect([t["clip"] for t in g.open] == [clip] and g.picked == (clip, 2) and g.page_w() == w0 + G_.Grid.lane_w(t1),
                 f"36A-1 opened: a lane on the paper beside the lines, a bar for each of its 2 passes, its last picked ({g.picked})")
        c.expect(v.showing.text().startswith("2 setups · 2 expanded · 1 over the page"), f"the line over the grid counts it ({v.showing.text()!r})")
        nums = g.dialogue_numbers()
        dlg_ = [k for k, l in enumerate(v.scene_lines) if l.get("kind") == "dialogue"]
        c.expect(nums and nums.get(dlg_[0]) == 1 and nums.get(jane) == dlg_.index(jane) + 1,
                 f"each speech numbered on the page as the tips count lines (JANE's line {nums.get(jane)})")
        v.grab().save(os.path.join(a.dir, "page_numbers.png"))
        h_before = {ln: h for _, h, ln, _ in g.line_rows()}.get(jane)
        g.pick(clip, 1)
        settle(0.2)
        c.expect(g.readings.get(jane, ())[:2] == ("stopped", "36A-1 p1 said: “You said you'd be home” · stops here, pass 2 starts"),
                 f"pass 1 picked: under JANE's line what it said, and that it stops there and pass 2 starts ({g.readings.get(jane)})")
        h_after = {ln: h for _, h, ln, _ in g.line_rows()}.get(jane)
        c.expect(h_after and h_before and h_after > h_before, f"the line taller for it, the columns still level ({h_before} -> {h_after})")
        # The take's name, its passes and what each covers are in its lane's tip; a pass's
        # note is typed from the right-click of its bar.
        lane_x = next(lx for t, _, lx in g.lanes() if t["clip"] == clip)
        bar1 = g.bar_x(lane_x, 0) + G_.PASS_W / 2
        tip_ = g.tip_at(QtCore.QPointF(bar1, line_mid(jane)), None)
        c.expect("<b>36A-1</b>" in tip_ and "2 passes" in tip_ and "<b>Pass 1 · lines 1–2 · restarts after 2" in tip_ and "<br>Pass 2 · line 2" in tip_,
                 f"an open take's lane says in its tip: its name, its passes and what each covers, the pass under the pointer in bold ({tip_!r})")
        got_ = right_click(bar1, line_mid(jane))
        names_ = [t for t, _ in got_]
        c.expect(names_[0] == "36A-1" and names_[1:3] == ["Close", "Close all"] and names_.index("Note for pass 1…") < names_.index("Note for another pass")
                 and any(t.startswith("Remove 36A-1 from scene 36") for t in names_) and "Collapse to one column" not in names_,
                 f"right-click pass 1's bar in its lane: Close, Close all, Note for pass 1…, the take off the scene ({names_})")
        version_ = e.project()["version"]
        right_click(bar1, line_mid(jane), pick="Note for pass 1…")
        settle(0.2)
        pop_, ed, keep_ = getattr(v, "noting", (None, None, None))
        c.expect(pop_ is not None and pop_.isVisible() and ed.text() == "" and ed.placeholderText() == "Note", "Note for pass 1…: a small field where it was asked for")
        if ed is not None:
            ed.setText("false start")
            ed.returnPressed.emit()
            settle(0.3)
        c.expect(P.notes_of(e, P.the_script(e), "36").get(clip, {}).get(1) == "false start" and e.project()["version"] == version_ + 1 and not pop_.isVisible(),
                 f"typed, Enter: the note kept with the scene, one undo step, the field gone ({P.notes_of(e, P.the_script(e), '36')})")
        tip_ = g.tip_at(QtCore.QPointF(bar1, line_mid(jane)), None)
        col_tip = g.tip_at(QtCore.QPointF(col_mid("36A", clip), line_mid(jane)), next(c_ for c_ in g.cols if c_[2] is not None and c_[2]["clip"] == clip))
        c.expect("<i>false start</i>" in tip_ and "Note, pass 1: false start" in col_tip, f"the note shows in the lane's tip and in the take's column's ({col_tip!r})")
        got_ = right_click(bar1, line_mid(jane))
        c.expect(any(t == "Note for pass 1…  “false start”" for t, _ in got_), f"and beside its entry in the menu ({[t for t, _ in got_ if t.startswith('Note')]})")
        c.expect(run("page.find_setup", text="false st") == "36A", "Find a setup finds it by the note too")
        e.undo()
        settle(0.4)
        c.expect(not P.notes_of(e, P.the_script(e), "36").get(clip) and "false start" not in g.tip_at(QtCore.QPointF(bar1, line_mid(jane)), None), "undone: the note gone, from the tip too")
        right_click(bar1, line_mid(jane), pick="Note for pass 1…")
        settle(0.2)
        pop_ = getattr(v, "noting", (None,))[0]
        if pop_ is not None:
            v.noting[1].setText("never kept")
            pop_.close()  # as Esc or a click away does
            settle(0.2)
        c.expect(not P.notes_of(e, P.the_script(e), "36").get(clip), "a note typed and left with Esc is not kept")
        g.open_take(tb, add=True)
        settle(0.3)
        c.expect([t["clip"] for t in g.open] == [clip, cam2] and len(g.lanes()) == 2, "Ctrl-click: 36B-1 opened beside it, two lanes")
        got_ = right_click(col_mid("36B", cam2), line_mid(jane))
        c.expect(any(t.startswith("Remove the 2 takes open over the page from scene 36") for t, _ in got_), f"an open take's right-click offers the open takes off the scene together ({[t for t, _ in got_][:8]})")
        right_click(col_mid("36B", cam2), hy(), pick="Thumbnail")
        settle(0.3)
        g36b = next(gr for gr in v.groups if gr["id"] == "36B")
        c.expect((kept_view(v.THUMBS_VIEW) or {}).get("36B") is False and g36b["thumb"] is False, "Thumbnail unticked in 36B's right-click: kept for the setup")
        lane_b = next(lx for t, _, lx in g.lanes() if t["clip"] == cam2)
        c.expect("<img" not in g.take_tip(tb), "and no picture in its takes' tips")
        right_click(lane_b + 1, line_mid(jane), pick="Close")
        c.expect([t["clip"] for t in g.open] == [clip], f"right-click 36B-1's lane ▸ Close: closed, 36A-1 still open ({[t['clip'] for t in g.open]})")
        mouse(Ty.MouseButtonPress, col_mid("36B", cam2), hy("slate"), B.LeftButton)
        mouse(Ty.MouseButtonRelease, col_mid("36B", cam2), hy("slate"), B.NoButton)
        c.expect([t["clip"] for t in g.open] == [cam2], f"a take's slate clicked opens it over the page, as its column does ({[t['clip'] for t in g.open]})")
        g.open_take(t1)
        settle(0.2)

        print("== the page's width is not its height's")
        size0, laid = g.size(), [0]
        lay0 = type(g).layout

        def counted(self):
            laid[0] += 1
            lay0(self)
        type(g).layout = counted
        try:
            g.resize(size0.width(), int(g.doc_h) + 400)
            settle(0.2)
            wide, most = g.viewport().width(), 0
            for hh in range(int(g.doc_h) - 30, int(g.doc_h) + 4, 2):  # round where a scroll bar would come and go
                laid[0] = 0
                g.resize(size0.width(), hh)
                settle(0.05)
                most = max(most, laid[0])
            c.expect(g.viewport().width() == wide and most <= 2,
                     f"the page as wide whether or not it has to scroll, so a resize lays it out once, never over and over ({most} at most)")
        finally:
            type(g).layout = lay0
            g.resize(size0)
            settle(0.2)

        print("== thumbnails over the grid's setups")
        from editbrain_shell import page_grid as PG
        widths = lambda: {(c0[1]["id"], c0[2]["clip"] if c0[2] else None): c0[4] for c0 in g.cols}  # noqa: E731
        plain, head0, top0 = widths(), g.head(), g.line_rows()[0][0]
        c.expect(not g.thumbs and head0 == PG.HEAD_H, "off to start: the headings as they are")
        run("page.take_thumbnails")
        settle(0.5)
        spans = {sg["id"]: w for sg, _, w in g.setup_spans(0)}
        c.expect(g.thumbs and e.preferences(P.GRID_THUMBS).get(P.GRID_THUMBS) is True and type(page).menu_checked(sh, "page.take_thumbnails") is True,
                 "Thumbnails: on, kept as a setting, its menu entry ticked")
        c.expect(g.head() == PG.HEAD_H + PG.THUMB_BAND and g.head_top("36A") == int(g.tops[tom_] - g.head()) >= 0,
                 f"the headings taller by the pictures' band, still right above the setups' first line ({g.head()}, {g.head_top('36A')})")
        c.expect(spans["36A"] >= PG.THUMB_W and spans["36B"] == plain[("36B", cam2)] < PG.THUMB_W,
                 f"a setup at least a picture wide; 36B, its own Thumbnail off, as narrow as before ({spans})")
        v.set_thumb("36B", True)
        spans = {sg["id"]: w for sg, _, w in g.setup_spans(0)}
        c.expect(all(w >= PG.THUMB_W for w in spans.values()) and all(w >= plain[k] for k, w in widths().items()),
                 f"its Thumbnail on again: every setup at least a picture wide, no column narrower than before ({spans})")
        g0 = next(sg for sg in g.groups if sg["mode"] != "hide" and sg["takes"])
        t0 = g0["takes"][0]
        at0 = (t0["passes"] or [{"start": 0}])[0]["start"]
        until(lambda: v.thumb_of(t0["clip"], at0) is not None, 15)
        settle(0.5)
        pm = v.thumb_of(t0["clip"], at0)
        sx = next(x for sg, x, _ in g.setup_spans(g.cols_left()) if sg is g0)
        sw = spans[g0["id"]]
        img = QtGui.QImage(int(sx + sw) + 8, g.head_top(g0["id"]) + PG.THUMB_BAND, QtGui.QImage.Format.Format_RGB32)  # the grid may be too narrow here to show the column
        img.fill(QtGui.QColor("#101010"))
        ip = QtGui.QPainter(img)
        g.paint_thumbs(ip, g.cols_left())
        ip.end()
        want = pm.toImage().scaled(PG.THUMB_W, PG.THUMB_H, QtCore.Qt.AspectRatioMode.KeepAspectRatio, QtCore.Qt.TransformationMode.SmoothTransformation)
        # A quarter of the way across the picture, in both: its middle is a bar's edge in the
        # test pictures, and a column's place need not be a whole pixel (it is not on a Mac).
        cx = int(sx + sw / 2 - want.width() / 4)
        cy = g.head_top(g0["id"]) + 3 + PG.THUMB_H // 2
        got, exp = img.pixelColor(cx, cy), want.pixelColor(want.width() // 4, want.height() // 2)
        c.expect(pm is not None and max(abs(got.red() - exp.red()), abs(got.green() - exp.green()), abs(got.blue() - exp.blue())) <= 24,
                 f"the setup's first take's picture over its columns ({got.name()} for {exp.name()})")
        tip_ = g.take_tip(t0)
        c.expect("<img src='data:image/png;base64," in tip_ and tip_.index("<img") < tip_.index(t0["name"]), "and in the take's tip when it is open over the page, over its name")
        if len(g0["takes"]) > 1:
            g.hover = (g0["id"], g0["takes"][1]["clip"])
            c.expect(g.thumb_take(g0) is g0["takes"][1], "the pointer over another of its takes: that take's picture")
            g.hover = None
        e.set_preference(P.GRID_THUMBS, False)
        settle(0.5)
        c.expect(not g.thumbs and widths() == plain and g.head() == head0 and g.line_rows()[0][0] == top0,
                 "turned off in Settings (or by a script): the columns and headings as before")
        e.set_preference(P.GRID_THUMBS, remove=True)
        c.expect([t["clip"] for t in g.open] == [clip], "36A-1 still open over the page")
        v.play_take_line(t1, jane, t1["passes"][0])
        settle(0.3)
        e.pause()
        mi, mo = e.marks(clip)
        p1 = t1["passes"][0]["lines"][jane]
        c.expect(mi is not None and mi < p1["start"] + 1 and mo > p1["end"] - 1 and mo < t1["passes"][1]["lines"][jane]["end"],
                 f"a pass's bar double-clicked: that pass saying the line marked ({mi}, {mo})")
        from editbrain_shell import page_grid as G
        rs = G.resets(t1)
        c.expect(len(rs) == 1 and rs[0][2] == jane and rs[0][3] == jane, f"36A-1's reset: stopped in JANE's line, back to its start ({[(r[2], r[3]) for r in rs]})")
        c.expect(G.reset_before(t1, t1["passes"][1], v.scene_lines) is not None and G.reset_before(t1, t1["passes"][0], v.scene_lines) is None,
                 "pass 2 begins with it, pass 1 with none")
        g.grab() if hasattr(g, "grab") else None
        g.close_take(clip)
        page.on_event(type("E", (), {"HasField": lambda self, k: k == "transport"})())  # the source monitor's clip is read
        e.set_monitor("source")
        e.play_clip(cam2)
        e.pause()
        until(lambda: page.ctx.monitors["source"].target == cam2, 3)
        page.on_event(type("E", (), {"HasField": lambda self, k: k == "transport"})())
        settle(0.2)
        c.expect([t["clip"] for t in g.open] == [cam2], f"36B-1 loaded in the source monitor: opened over the page by itself ({[t['clip'] for t in g.open]})")

        print("== selections")
        g.verticalScrollBar().setValue(0)  # the page kept in place as lines grew: back to its top
        settle(0.1)
        rows = {ln: (y, h) for y, h, ln, _ in g.line_rows()}
        tom = [ln for ln, l in enumerate(v.scene_lines) if l.get("kind") == "dialogue" and l.get("who") == "TOM"][0]
        col = next(c_ for c_ in g.cols if c_[0] == "take" and c_[2]["clip"] == clip)
        cx = g.cols_left() + col[3] + col[4] / 2
        dy = -g.verticalScrollBar().value()
        ya, yb = rows[tom][0] + dy + rows[tom][1] / 2, rows[jane][0] + dy + rows[jane][1] / 2
        while v.selections:
            v.remove_selection(0)
        mouse(Ty.MouseButtonPress, cx, ya, B.LeftButton)
        for k in range(1, 6):
            mouse(Ty.MouseMove, cx, ya + (yb - ya) * k / 5, B.LeftButton)
        mouse(Ty.MouseButtonRelease, cx, yb, B.NoButton)
        settle(0.2)
        sel = v.selections[0] if v.selections else {}
        c.expect(len(v.selections) == 1 and sel.get("clip") == clip and sel.get("n") == 1 and (sel.get("a"), sel.get("b")) == (tom, jane),
                 f"dragged down 36A-1's column from TOM's line to JANE's: a selection of its pass 1, those lines ({sel})")
        v.add_selection(tb, None, jane, jane, add=True)
        c.expect(len(v.selections) == 2 and v.sel_panel.list.count() == 2, "Ctrl: another (36B-1, JANE's line), both listed")
        first0 = v.selections[0]["first"]
        v.trim_selection(0, first=first0 + 1)
        c.expect(v.selections[0]["first"] == first0 + 1, "trimmed to start a word later")
        v.trim_selection(0, first=first0)
        b36 = P.scene_bin(P.the_script(e), "36")
        c.expect(len(e.view(b36).get(b36, {}).get(v.SELECTIONS_VIEW) or []) == 2, "kept with the scene")
        i0, o0 = v.load_selection(v.selections[0])
        e.pause()
        c.expect(e.marks(clip) == (i0, o0), f"Mark in the Source: 36A-1 marked round it ({e.marks(clip)}, {(i0, o0)})")
        e.set_monitor("record")
        e.play_sequence(seq)
        e.pause()
        e.seek_frame(0)
        until(lambda: sh.monitor_states["record"].sequence == seq and sh.monitor_states["record"].frame == 0, 3)
        before = {t["name"]: len(t["items"]) for t in e.timeline(seq)["tracks"]}
        version = e.project()["version"]
        ok = v.splice_all()
        after = e.timeline(seq)["tracks"]
        v1 = next(t for t in after if t["name"] == "V1")
        durs = [o - i for i, o in (v.sel_bounds(x) for x in v.selections)]
        c.expect(ok and v1["items"][0]["start"] == 0 and [it["dur"] for it in v1["items"][:2]] == durs and e.project()["undo"].startswith("Splice in 2 selections"),
                 f"Splice all: both laid in at the playhead, end to end, in order ({[(it['start'], it['dur']) for it in v1['items'][:3]]}, {durs})")
        e.undo()
        c.expect({t["name"]: len(t["items"]) for t in e.timeline(seq)["tracks"]} == before, "one undo step takes them both out")
        print("== a double-click where a take says no line")
        g.verticalScrollBar().setValue(0)
        settle(0.1)
        t1 = next(t for gr in v.groups for t in gr["takes"] if t["clip"] == clip)
        rows = {ln: (y, h) for y, h, ln, _ in g.line_rows()}
        cue = next(ln for _, _, ln, line in g.line_rows() if tom < ln < jane and line["kind"] == "character")
        col = next(c_ for c_ in g.cols if c_[0] == "take" and c_[2]["clip"] == clip)
        col_x = lambda: g.cols_left() + col[3] + col[4] / 2  # noqa: E731  (the columns move over as lanes open)
        cue_y = lambda: next(y + h / 2 for y, h, ln, _ in g.line_rows() if ln == cue) - g.verticalScrollBar().value()  # noqa: E731
        cx, cy = col_x(), cue_y()
        first_ln, first_y = min(rows), min(y for y, _ in rows.values()) - g.verticalScrollBar().value()
        gap_y = rows[tom][0] + rows[tom][1] + 1 - g.verticalScrollBar().value()
        cue_bottom = rows[cue][0] + rows[cue][1] - g.verticalScrollBar().value()
        c.expect(g.place_at(first_y - 3) == float(first_ln) and cue < g.place_at(gap_y) < g.place_at(cy) < g.place_at(cue_bottom - 1) < cue + 1,
                 f"a place down the page: a line's number and how far down it, the space above a line counted as its ({g.place_at(first_y - 3)}, {g.place_at(gap_y)}, {g.place_at(cy)})")
        want = e.show_take_place("36", clip, g.place_at(cy), find_only=True)
        p1_, p2_ = t1["passes"][0]["lines"], t1["passes"][1]["lines"]
        c.expect(want["pass"] == 1 and (want["after"], want["before"], want["said"]) == (tom, jane, False) and p1_[tom]["end"] <= want["at"] <= p1_[jane]["start"],
                 f"JANE's name, between TOM's line and hers: the engine puts it between where pass 1 says them ({want}, {p1_[tom]['end']}–{p1_[jane]['start']})")
        _, rate_ = P.take_words(e, clip)
        frame_of = lambda at: at * rate_[0] // (705_600_000 * rate_[1])  # noqa: E731
        src = sh.monitor_states["source"]
        e.set_monitor("source")
        e.play_clip(cam2)  # another clip in the source monitor, to see the take come
        e.pause()
        until(lambda: src.target == cam2, 3)
        g.close_all()
        settle(0.5)
        cx, cy = col_x(), cue_y()
        version_ = e.project()["version"]
        mouse(Ty.MouseButtonDblClick, cx, cy, B.LeftButton)
        mouse(Ty.MouseButtonRelease, cx, cy, B.NoButton)
        until(lambda: src.target == clip and abs(src.frame - frame_of(want["at"])) <= 1, 3)
        c.expect(src.target == clip and abs(src.frame - frame_of(want["at"])) <= 1 and not src.moving and e.project()["version"] == version_,
                 f"double-clicked on 36A-1's column there: the take in the source monitor at about that place, parked, no undo step (frame {src.frame}, wanted {frame_of(want['at'])})")
        c.expect([t["clip"] for t in g.open] == [clip] and g.picked == (clip, 1), f"open over the page, the pass gone by picked ({g.picked})")
        # Down the space between TOM's line and JANE's (her name, the space above it
        # counted as its, then "(not turning)"): on through pass 1's pause between them,
        # her name a word of the three written between, the parenthetical two.
        paren = next(ln for _, _, ln, line in g.line_rows() if cue < ln < jane and line["kind"] == "parenthetical")
        for where, above, ln_, share in (("half way down from TOM's line to the foot of JANE's name", tom, cue, 0.5 / 3), ("half way down (not turning)", cue, paren, (1 + 0.5 * 2) / 3)):
            settle(0.5)
            rows = {ln: (y, h) for y, h, ln, _ in g.line_rows()}
            sv = g.verticalScrollBar().value()
            y0, y1 = rows[above][0] + rows[above][1] - sv, rows[ln_][0] + rows[ln_][1] - sv  # the line's span: from the foot of the one above
            cx, gy = col_x(), (y0 + y1) / 2
            at_ = p1_[tom]["end"] + share * (p1_[jane]["start"] - p1_[tom]["end"])
            mouse(Ty.MouseButtonDblClick, cx, gy, B.LeftButton)
            mouse(Ty.MouseButtonRelease, cx, gy, B.NoButton)
            until(lambda: src.target == clip and abs(src.frame - frame_of(at_)) <= 1, 3)
            c.expect(paren == cue + 1 and p1_[jane]["start"] - p1_[tom]["end"] >= 705_600_000 // 2 and src.target == clip and abs(src.frame - frame_of(at_)) <= 1 and g.picked == (clip, 1),
                     f"double-clicked {where}, between TOM's line and JANE's: the take {share:.0%} of the way through the pause between them (frame {src.frame}, wanted {frame_of(at_)})")
        settle(0.5)  # (the page put back in its place as the take's card came in)
        lane_x = next(lx for t, _, lx in g.lanes() if t["clip"] == clip)
        cy = cue_y()
        want2 = e.show_take_place("36", clip, g.place_at(cy), n=2, find_only=True)
        c.expect(want2["pass"] == 2 and want2["after"] is None and want2["before"] == jane and want["at"] <= want2["at"] <= p2_[jane]["start"],
                 f"by pass 2, which starts with JANE's line: before where it says it, not before pass 1 ended ({want2})")
        mouse(Ty.MouseButtonDblClick, g.bar_x(lane_x, 1) + G.PASS_W / 2, cy, B.LeftButton)
        mouse(Ty.MouseButtonRelease, g.bar_x(lane_x, 1) + G.PASS_W / 2, cy, B.NoButton)
        until(lambda: abs(src.frame - frame_of(want2["at"])) <= 1 and g.picked == (clip, 2), 3)
        c.expect(src.target == clip and abs(src.frame - frame_of(want2["at"])) <= 1 and g.picked == (clip, 2),
                 f"double-clicked there on pass 2's bar in its lane: the take at that pass's place, pass 2 picked (frame {src.frame}, wanted {frame_of(want2['at'])})")
        settle(0.5)
        cy = cue_y()
        mouse(Ty.MouseButtonDblClick, lane_x + 1, cy, B.LeftButton)
        mouse(Ty.MouseButtonRelease, lane_x + 1, cy, B.NoButton)
        until(lambda: abs(src.frame - frame_of(want["at"])) <= 1 and g.picked == (clip, 1), 3)
        c.expect(abs(src.frame - frame_of(want["at"])) <= 1 and g.picked == (clip, 1), f"in the lane beside its bars: by the pass that says the lines either side ({g.picked}, frame {src.frame})")
        settle(0.5)
        cx, jy = col_x(), next(y for y, _, ln, _ in g.line_rows() if ln == jane) + 4 - g.verticalScrollBar().value()
        mouse(Ty.MouseButtonDblClick, cx, jy, B.LeftButton)
        mouse(Ty.MouseButtonRelease, cx, jy, B.NoButton)
        settle(0.3)
        e.pause()
        mi, mo = e.marks(clip)
        c.expect(mi is not None and mi < p2_[jane]["start"] + 1 and mo > p2_[jane]["end"] - 1, f"a cell where the take says the line still plays it, marked round its best pass ({mi}, {mo})")
        said_ = []
        say0 = sh.say
        sh.say = lambda text, *a_, **k_: said_.append(text)
        try:
            c.expect(run("script.show_take_place", scene="36", clip=seq, place=2.0) is None and said_ and "can't be shown there" in said_[-1],
                     f"asked of a clip that is no take of the scene: said, not raised ({said_[-1:]})")
        finally:
            sh.say = say0
        g.close_all()
        settle(0.2)

        print("== Delete on the Page")
        from PySide6 import QtTest
        Kq = QtCore.Qt.Key
        takes36 = lambda: P.takes_of(e, P.the_script(e), "36")  # noqa: E731
        take_of = lambda cid: next(t for gr in v.groups for t in gr["takes"] if t["clip"] == cid)  # noqa: E731
        c.expect(sh.key_text("page.delete_chosen") != "", "Delete is the Page's key for taking the chosen off")
        v.sel_panel.list.setCurrentRow(1)
        # Its window active first: a widget takes the focus only in the active window (the
        # offscreen platform, as on a Mac, has none until one is made so).
        win_ = v.sel_panel.list.window()
        win_.activateWindow()
        QtTest.QTest.qWaitForWindowActive(win_, 3000)
        v.sel_panel.list.setFocus()
        settle(0.2)
        c.expect(v.sel_panel.list.hasFocus(), "the list of selections has the keyboard")
        QtTest.QTest.keyClick(v.sel_panel.list, Kq.Key_Delete)
        settle(0.2)
        c.expect(len(v.selections) == 1 and takes36() == [clip, cam2], "in the list of selections: the chosen one off the list, the takes left")
        g.open_take(take_of(cam2))
        g.setFocus()
        settle(0.2)
        QtTest.QTest.keyClick(g, Kq.Key_Delete)
        until(lambda: takes36() == [clip] and not g.open, 3)
        c.expect(takes36() == [clip] and not g.open and e.objects(ids=[cam2]) and e.project()["undo"].startswith("Remove 1 take from scene 36"),
                 f"the take open over the page: off the scene, the clip kept, one undo step ({takes36()}, {e.project()['undo']})")
        e.undo()
        until(lambda: [gr["id"] for gr in v.groups] == ["36A", "36B"], 3)
        c.expect(takes36() == [clip, cam2], "undone: a take again")
        g.verticalScrollBar().setValue(0)
        settle(0.1)
        got_ = right_click(col_mid("36A"), hy(), pick="Remove 36A-1 from scene 36")
        until(lambda: takes36() == [cam2], 3)
        c.expect(takes36() == [cam2] and e.objects(ids=[clip]) and e.project()["undo"].startswith("Remove 1 take from scene 36"),
                 f"a setup's heading's right-click ▸ Remove from scene: its takes off the scene, the clip kept, one undo step ({takes36()})")
        e.undo()
        until(lambda: [gr["id"] for gr in v.groups] == ["36A", "36B"], 3)
        c.expect(takes36() == [clip, cam2], "undone: its takes back")
        g.open = []
        g.opened_changed()
        g.setFocus()
        settle(0.2)
        version = e.project()["version"]
        QtTest.QTest.keyClick(g, Kq.Key_Delete)
        settle(0.2)
        c.expect(takes36() == [clip, cam2] and e.project()["version"] == version, "nothing chosen: Delete takes nothing off")

        print("== narrow beside the bins")
        host = sh.widgets["pages"]
        narrow = host.minimumSizeHint().width()
        c.expect(narrow <= 360, f"the Page narrows to {narrow} px with the script, takes and a selection showing: room for the bins beside it")
        outer = host.parentWidget()
        while outer is not None and not (isinstance(outer, QtWidgets.QSplitter) and outer.orientation() == QtCore.Qt.Orientation.Horizontal):
            outer = outer.parentWidget()
        if outer is not None:
            i = next(k for k in range(outer.count()) if outer.widget(k).isAncestorOf(host) or outer.widget(k) is host)
            win = host.window()
            if win.width() < 1500:
                win.showNormal()
                win.resize(1600, max(win.height(), 800))
                settle(0.4)
            total = sum(outer.sizes())
            if len(outer.sizes()) == 2:  # room for the page and its columns
                outer.setSizes([total - 1000, 1000] if i else [1000, total - 1000])
                settle(0.3)
            if host.width() < 1000:  # the room taken from the splitters further out (a layout of three across, a laptop's screen)
                widen(host, 1000)
                settle(0.3)
            was = outer.sizes()
            total = sum(was)  # (grown, if widened)
            wide_w = v.width()
            squeezed = [total - narrow if k != i else narrow for k in range(len(was))] if len(was) == 2 else None
            if squeezed:
                outer.setSizes(squeezed)
                settle(0.3)
                sp = v.sel_panel.buttons
                splice_all = sp.trailing[0] if sp.trailing else None
                c.expect(abs(host.width() - narrow) <= 8, f"the divider brings the Page down to it ({host.width()} px)")
                # A take open over the page is its lane, at any width: nothing else comes in.
                g.open_take(t1)
                settle(0.3)
                c.expect(abs(host.width() - narrow) <= 8 and len(g.lanes()) == 1 and v.body.width() == v.width(),
                         f"squeezed, a take opened over the page: its lane, the Page no wider ({host.width()} px)")
                # More columns than fit: a scroll bar under the grid takes them across, the
                # page staying put.
                hb = g.horizontalScrollBar()
                c.expect(g.horizontalScrollBarPolicy() == QtCore.Qt.ScrollBarPolicy.ScrollBarAsNeeded and not hasattr(v, "pager") and not hasattr(v, "cols_on"),
                         "a scroll bar under the columns when they don't all fit; no arrows over the grid")
                v.grab().save(os.path.join(a.dir, "page_narrow.png"))
                c.expect(sp.more.isVisible() and splice_all is not None and splice_all.isVisible() and sp.overflowing(),
                         f"the selection's buttons without room in a », Splice all still showing ({[b.text() for b in sp.overflowing()]})")
                outer.setSizes(was)
                settle(0.3)
                c.expect(abs(v.width() - wide_w) <= 2 and hb.isVisible() == (hb.maximum() > 0),
                         f"wide again, the Page as it was, the scroll bar only while columns are out of sight ({v.width()} px, was {wide_w}; {hb.maximum()})")
                v.grab().save(os.path.join(a.dir, "page_wide.png"))
                # The grid just wide enough for the page and one column of the two: the
                # scroll bar takes the columns across.
                for wide_ in range(300, 900, 4):
                    v.stack.setMaximumWidth(wide_)
                    settle(0.05)
                    if hb.maximum() > 0 and g.viewport().width() - g.page_w() >= 26:
                        break
                settle(0.3)
                last_col = g.cols[-1] if g.cols else None
                if last_col is not None and hb.maximum() > 0:
                    right_of = lambda col_: g.cols_left() + col_[3] + col_[4]  # noqa: E731
                    paper0, rows0 = g.paper_right(), [(y, h, ln) for y, h, ln, _ in g.line_rows()]
                    sheet = QtCore.QRect(0, g.head(), int(paper0), max(1, g.viewport().height() - g.head()))
                    page0, down0 = g.viewport().grab(sheet).toImage(), g.verticalScrollBar().value()
                    c.expect(hb.isVisible() and hb.value() == 0 and right_of(last_col) > g.viewport().width(),
                             f"narrowed, more columns than fit: the scroll bar shows, the last column out of sight ({right_of(last_col)} of {g.viewport().width()} px)")
                    hb.setValue(hb.maximum())
                    settle(0.2)
                    c.expect(right_of(last_col) <= g.viewport().width() and g.cols_left() + g.cols[0][3] < g.page_w() and g.verticalScrollBar().value() == down0,
                             f"scrolled across: the last column in sight, the first gone under the page ({right_of(last_col)} of {g.viewport().width()} px)")
                    c.expect(g.paper_right() == paper0 and [(y, h, ln) for y, h, ln, _ in g.line_rows()] == rows0 and g.viewport().grab(sheet).toImage() == page0,
                             "the page stays put: where it was, drawn as it was")
                    hb.setValue(0)
                    settle(0.2)
                    c.expect(g.cols_left() + g.cols[0][3] >= g.page_w(), "and back: the first column in sight again")
                else:
                    c.expect(False, f"narrowed, more columns than fit, to scroll across ({hb.maximum()}, {len(g.cols)} columns)")
                v.stack.setMaximumWidth(16777215)
                settle(0.3)
                w_open = g.page_w()
                n_ = run("page.close_all")
                settle(0.2)
                c.expect(n_ == 1 and not g.open and g.page_w() < w_open and "over the page" not in v.showing.text(), f"Close all: no take open, its lane gone ({n_}, {v.showing.text()!r})")
            else:
                c.expect(False, f"the Page beside one other thing to squeeze it against ({was})")
        else:
            c.expect(False, "the Page in a splitter")

        v.go_to_scene("37")
        c.expect(not g.open, "another scene: no takes open")
        v.go_to_scene("36")
        c.expect(len(v.selections) == 1, "the scene's selections back with it")

        print("== the order kept")
        more_ = [e.add_clip(f"36{x}-1", media) for x in "CDEFGHIJ"]
        run("script.add_takes", scene="36", clips=more_)
        settle(0.5)
        until(lambda: v.lining_up is None and len(v.groups) == 10 and all(t["passes"] is not None for gr in v.groups for t in gr["takes"]), 60)
        run("page.collapse_all")
        state_ = lambda: [(gr["id"], gr["mode"]) for gr in v.groups]  # noqa: E731
        ids_ = ["36" + x for x in "ABCDEFGHIJ"]
        c.expect(state_() == [(s_, "comb") for s_ in ids_] and len(g.cols) == 10 and all(c_[0] == "comb" and c_[4] == G_.COMB_W for c_ in g.cols) and v.hidden_button.isHidden(),
                 f"a big scene, ten setups: each one narrow column, none expanded, none hidden ({state_()})")
        run("page.expand_setup", setup="36D", how="open")
        run("page.hide_setup", setup="36C")
        g.horizontalScrollBar().setValue(0)
        g.verticalScrollBar().setValue(0)
        settle(0.1)
        xj, xa = col_mid("36J"), col_mid("36A")
        mouse(Ty.MouseButtonPress, xj, hy(), B.LeftButton)
        for k in range(1, 9):
            mouse(Ty.MouseMove, xj + (xa - 12 - xj) * k / 8, hy(), B.LeftButton)
        mouse(Ty.MouseButtonRelease, xa - 12, hy(), B.NoButton)
        settle(0.2)
        want_ = [("36J", "comb"), ("36A", "comb"), ("36B", "comb"), ("36C", "hide"), ("36D", "open")] + [("36" + x, "comb") for x in "EFGHI"]
        c.expect(state_() == want_ and kept_view(G_.ORDER_VIEW) == [s_ for s_, _ in want_],
                 f"36D expanded, 36C hidden, 36J's heading dragged to the front: the others in the places they had, the hidden one too ({state_()})")
        cols_ = shape()

        def same(what):
            c.expect(state_() == want_ and shape() == cols_ and v.hidden_button.text() == "1 hidden" and v.hidden_button.isVisibleTo(v),
                     f"{what}: the setups in the same order, each as it was left, the same one hidden ({state_()})")
        v.go_to_scene("37")
        v.go_to_scene("36")
        same("another scene and back")
        host = sh.widgets["pages"]
        host.build(host.instance.state())
        settle(0.5)
        page = sh.widgets["pages"].instance
        v, g = page.view, page.view.grid
        until(lambda: len(v.groups) == 10, 5)
        same("the panel made again")
        sh.close_in_place(["pages"])
        settle(0.3)
        run("window.page")
        settle(0.5)
        page = sh.widgets["pages"].instance
        v, g = page.view, page.view.grid
        until(lambda: len(v.groups) == 10, 5)
        same("the Page closed and opened")
        e.close_project()
        settle(0.5)
        e.open_project(os.path.join(a.dir, "shell.ebp"))
        settle(1.5)
        page = sh.widgets["pages"].instance
        v, g = page.view, page.view.grid
        until(lambda: len(v.groups) == 10 and v.lining_up is None, 20)
        same("the project closed and opened")
        late_ = e.add_clip("36AA-1", media)
        run("script.add_takes", scene="36", clips=[late_])
        settle(0.5)
        until(lambda: v.lining_up is None and len(v.groups) == 11, 30)
        c.expect(state_() == want_ + [("36AA", "comb")] and shape() == cols_ + [("36AA", "comb")] and v.hidden_button.text() == "1 hidden",
                 f"a setup added later: at the end, one narrow column, every other as it was ({state_()})")
        v.go_to_scene("37")
        v.go_to_scene("36")
        c.expect(state_() == want_ + [("36AA", "comb")], "and so again when the scene is shown again")

        print("== headings where the setups start, and the mini map")
        # A scene of three pages, its takes on four files that each say another part of
        # it: setups that start on page 1, on page 2 and on page 3, and one whose take
        # says none of its lines.
        from m7_shell_check import SOURCE
        library_ = media.rpartition("#")[0]
        base_ = os.path.join(os.path.dirname(SOURCE), "inspec.mov")

        def another(k):
            """The small camera file again as a file of its own (a free atom of another
            size at its end), ingested: its media key."""
            path_ = os.path.join(a.dir, f"shop{k}.mov")
            with open(base_, "rb") as src_, open(path_, "wb") as dst_:
                dst_.write(src_.read())
                dst_.write((8 + 4 * k).to_bytes(4, "big") + b"free" + bytes(4 * k))
            done_ = e.wait_ingest(e.ingest(library_, [path_], transcribe=False), timeout=120)[0]
            if done_["state"] != "done":
                raise RuntimeError(f"{path_} not ingested: {done_['state']} {done_['note']}")
            return f"{library_}#{done_['media']}"

        SAID50 = ["The lathe is broken again.", "I oiled it on Monday morning.", "Then somebody dropped a spanner in the gears.", "Nobody here owns a spanner.",
                  "Your cousin borrowed mine last winter.", "He returned it wrapped in newspaper.", "Wrapped around a brick, Benjamin.", "A brick is still a useful present.",
                  "Fetch the ladder from the yard.", "The ladder has only three rungs.", "Three is plenty for a short man."]

        def speech(k):
            who_ = "ANN" if k % 2 == 0 else "BEN"
            words_ = SAID50[k].split()
            rows_ = [" ".join(words_[:5]), " ".join(words_[5:])] if len(SAID50[k]) > 34 else [SAID50[k]]
            return [(3.7, who_)] + [(2.5, r_) for r_ in rows_ if r_] + [None]
        filler = lambda text: [(1.5, text), (1.5, "Dust hangs in the light from the one window."), None]  # noqa: E731
        pages50 = [[(1.0, "50"), (1.5, "INT. WORKSHOP - DAY"), None] + filler("Ann stands over the lathe with her sleeves rolled.") + sum((speech(k) for k in range(0, 4)), []) + filler("Ben turns the chuck by hand. It grinds.") + filler("Ann waits. A van passes in the lane outside."),
                   filler("Ben wipes his hands and does not look up.") + sum((speech(k) for k in range(4, 8)), []) + filler("A long silence. The lathe ticks as it cools.") + filler("Ben finds the oil can and shakes it. Empty."),
                   filler("Ann points at the rafters over the bench.") + sum((speech(k) for k in range(8, 11)), []) + [(6.0, "CUT TO:")]]
        shop = os.path.join(a.dir, "workshop.pdf")
        SC.write_pdf(shop, pages50)
        got = run("script.bring_in", path=shop)
        parts_ = {"B": range(0, 6), "C": range(4, 8), "D": range(8, 11), "E": range(2, 9)}
        medias_ = {}
        for k, (key_, lines_) in enumerate(parts_.items(), 1):
            m_ = medias_[key_] = another(k)
            words_ = "action " + " ".join(SAID50[n_] for n_ in lines_)
            path_ = TS.transcript_path(e, m_)
            os.makedirs(os.path.dirname(path_), exist_ok=True)
            with open(path_, "w", encoding="utf-8") as f:
                ws_ = words_.split()
                json.dump({"media": m_, "model": "check", "language": "en",
                           "words": [{"text": w_, "start": 0.2 + n_ / 8, "end": 0.2 + (n_ + 1) / 8, "p": 0.9, "heard": 0.2 + n_ / 8, "aligned": True} for n_, w_ in enumerate(ws_)],
                           "sentences": [[0, len(ws_) - 1]], "pauses": []}, f)
        e.index_words(list(medias_.values()))
        named_ = [("50A-1", "B"), ("50A-2", "B"), ("50B-1", "C"), ("50B-2", "C"), ("50B-3", "C"), ("50C-1", "D"), ("50D-1", "E"), ("50D-2", "E"),
                  ("50E-1", "C"), ("50F-1", "B"), ("50G-1", "D"), ("50G-2", "D")]
        clips50 = {n_: e.add_clip(n_, medias_[m_]) for n_, m_ in named_}
        clips50["50H-1"] = e.add_clip("50H-1", media)  # the kitchen's sound: none of this scene's lines
        run("script.add_takes", scene="50", clips=list(clips50.values()))
        run("script.show_scene", scene="50")
        settle(0.5)
        page = sh.widgets["pages"].instance
        v, g = page.view, page.view.grid
        until(lambda: v.key == "50" and v.lining_up is None and len(v.groups) == 8 and all(t["passes"] is not None for gr in v.groups for t in gr["takes"]), 60)
        dlg50 = [k for k, l in enumerate(v.scene_lines) if l.get("kind") == "dialogue"]
        c.expect(got and v.key == "50" and v.shown_pages == ["1", "2", "3"] and len(dlg50) == 11 and [v.scene_lines[k].get("page") for k in dlg50] == ["1"] * 4 + ["2"] * 4 + ["3"] * 3,
                 f"scene 50: three pages, four speeches on the first two and three on the last ({v.shown_pages}, {[v.scene_lines[k].get('page') for k in dlg50]})")
        want_starts = {"50A": dlg50[0], "50B": dlg50[4], "50C": dlg50[8], "50D": dlg50[2], "50E": dlg50[4], "50F": dlg50[0], "50G": dlg50[8], "50H": None}
        c.expect(g.starts == want_starts, f"each setup's first line: 50A and 50F on page 1, 50D part way down it, 50B and 50E on page 2, 50C and 50G on page 3, 50H none ({g.starts})")

        print("== the setups by where they start")
        ids_ = lambda: [gr["id"] for gr in v.groups]  # noqa: E731
        by_name_ = ids_()
        was_order_ = e.preferences("page.order_setups").get("page.order_setups")
        c.expect(by_name_ == sorted(by_name_) and e.scene_takes("50")["order"] == "name" and not v.custom_order(), f"by name to start with ({by_name_})")
        run("page.order_setups", by="start_left")
        settle(0.2)
        c.expect(ids_() == ["50A", "50F", "50D", "50B", "50E", "50C", "50G", "50H"] and e.scene_takes("50")["setups"] == ids_() and e.preferences("page.order_setups").get("page.order_setups") == "start_left",
                 f"Order setups, earliest on the left: those that start level in name order, 50H, which says no line, last; the engine's order, a setting ({ids_()})")
        run("page.order_setups", by="start_right")
        settle(0.2)
        c.expect(ids_() == ["50H", "50C", "50G", "50B", "50E", "50D", "50A", "50F"], f"earliest on the right: the same, from the other side ({ids_()})")
        v.move_setup("50A", 0)
        c.expect(ids_()[:2] == ["50A", "50H"] and v.custom_order() and e.scene_takes("50")["own_order"], "a setup moved by hand: the scene has an order of its own")
        got36_ = e.scene_takes("36")
        c.expect(got36_["order"] == "start_right" and (not got36_["own_order"] or got36_["setups"][:1] == (kept_view(G_.ORDER_VIEW) or [None])[:1]),
                 f"every scene follows the setting, but one with an order of its own ({got36_['setups']})")
        v.show_takes(force=True)
        settle(0.3)
        c.expect(ids_()[:2] == ["50A", "50H"] and v.custom_order(), f"the scene keeps its own order when it is shown again ({ids_()})")
        run("page.setup_order")
        settle(0.2)
        c.expect(ids_() == ["50H", "50C", "50G", "50B", "50E", "50D", "50A", "50F"] and not v.custom_order(), f"its own order given up: as every scene's again ({ids_()})")
        e.set_preference("page.order_setups", "name")  # as Settings or a script sets it
        settle(0.4)
        c.expect(ids_() == by_name_, f"the setting changed elsewhere: the Page follows it ({ids_()})")
        e.set_preference("page.order_setups", was_order_) if was_order_ is not None else e.set_preference("page.order_setups", remove=True)
        # A Page too short for the scene, to scroll down it, yet tall enough to show 50B's
        # heading and the top of its strip: a font whose lines are taller (Windows') puts the
        # heading lower, at 301, under a 300 px Page's bottom, where the pixels read are none
        # (#000000). The window is grown for it, as far as the screen allows.
        cap_ = max(300, int(g.tops[dlg50[4]]) + 60)
        v.stack.setMaximumHeight(cap_)
        settle(0.2)
        if v.stack.height() < cap_:
            g.window().resize(g.window().width(), g.window().height() + cap_ - v.stack.height())
        settle(0.4)
        bar = g.verticalScrollBar()
        bar.setValue(0)
        settle(0.2)
        H_ = g.head()
        tops_ = {s_: g.head_top(s_) for s_ in want_starts}
        paper_top = next(y for y, h, k, _ in g.drawn if k == "paper")
        c.expect(paper_top == 12 and tops_["50A"] == int(g.tops[dlg50[0]] - H_) and tops_["50A"] > 0,
                 f"no row of headings over the grid: the page starts at the grid's top, and 50A's heading sits right above its first line ({paper_top:.0f}, {tops_['50A']})")
        c.expect(tops_["50B"] == int(g.tops[dlg50[4]] - H_) > tops_["50D"] == int(g.tops[dlg50[2]] - H_) > tops_["50A"] and tops_["50C"] > tops_["50B"] and tops_["50E"] == tops_["50B"],
                 f"each heading level with the first line its setup says, further down for those that start later ({tops_})")
        c.expect(tops_["50H"] == 0 and g.cols[-1][1]["id"] == "50H", "50H, whose take says none of the lines, keeps its heading at the top")
        bg_ = sh.theme.color("window").name()
        img_ = grabbed(g.viewport())
        xb_, yb_ = int(col_mid("50B")), tops_["50B"]
        strip_ = img_.pixelColor(xb_ - 6, yb_ + H_ + 2).name()
        c.expect(all(img_.pixelColor(xb_, y_).name() == bg_ for y_ in range(4, yb_ - 2, 9)) and strip_ != bg_,
                 f"above its heading 50B's column is blank; its strip starts under the heading ({strip_} for {bg_}; the heading at {yb_}, the strip at {yb_ + H_ + 2} of the grid's {img_.height()})")
        c.expect(g.tip_at(QtCore.QPointF(xb_, yb_ + 8), g.col_at(xb_)).startswith("50B") and "3 takes" in g.tip_at(QtCore.QPointF(xb_, yb_ + 8), g.col_at(xb_)) and g.head_part(g.col_at(xb_), yb_ - 5) == "above"
                 and g.head_part(g.col_at(xb_), yb_ + 8) == "name" and g.head_part(g.col_at(xb_), yb_ + H_ - 8) == "slate" and g.head_part(g.col_at(xb_), yb_ + H_ + 8) == "cells",
                 f"the pointer finds the heading where it is: its tip there, blank above it, cells under it ({g.tip_at(QtCore.QPointF(xb_, yb_ + 8), g.col_at(xb_))[:30]!r})")
        got_ = right_click(xb_, yb_ + 8)
        above_ = right_click(xb_, max(2, yb_ - 20))
        c.expect(got_[0][0] == "Setup 50B" and ("Expand to its takes", True) in got_ and (not above_ or above_[0][0] != "Setup 50B"),
                 f"right-click the heading down the page: the setup's menu; above it, not ({[t for t, _ in got_][:3]}, {[t for t, _ in above_][:1]})")
        xa_ = col_mid("50A")
        mouse(Ty.MouseButtonPress, xb_, yb_ + 8, B.LeftButton)
        for k in range(1, 6):
            mouse(Ty.MouseMove, xb_ + (xa_ - 12 - xb_) * k / 5, yb_ + 8, B.LeftButton)
        mouse(Ty.MouseButtonRelease, xa_ - 12, yb_ + 8, B.NoButton)
        settle(0.2)
        c.expect([gr["id"] for gr in v.groups][:2] == ["50B", "50A"] and g.head_top("50B") == yb_, f"its heading dragged left from there: 50B before 50A, its heading still at its own line ({[gr['id'] for gr in v.groups]})")
        run("page.setup_order")
        mouse(Ty.MouseButtonDblClick, col_mid("50B"), yb_ + 8, B.LeftButton)
        mouse(Ty.MouseButtonRelease, col_mid("50B"), yb_ + 8, B.NoButton)
        c.expect([c_[0] for c_ in g.cols if c_[1]["id"] == "50B"] == ["take"] * 3, "a double-click on it there expands the setup: three takes' slates at that line")
        tb_ = next(t for gr in v.groups if gr["id"] == "50B" for t in gr["takes"])
        mouse(Ty.MouseButtonPress, col_mid("50B", tb_["clip"]), yb_ + H_ - 8, B.LeftButton)
        mouse(Ty.MouseButtonRelease, col_mid("50B", tb_["clip"]), yb_ + H_ - 8, B.NoButton)
        c.expect([t["clip"] for t in g.open] == [tb_["clip"]] and g.lane_top(tb_) == int(g.tops[dlg50[4]] - G_.HEAD_H),
                 f"a take's slate clicked there opens it over the page, its lane's head above its first line too ({g.lane_top(tb_)})")
        g.close_all()
        run("page.collapse_all")
        # Scrolled past where a setup starts: its heading stays at the top of the grid.
        settle(0.2)  # (the page kept in its place as the take closed)
        bar.setValue(min(bar.maximum(), int(g.tops[dlg50[5]])))
        settle(0.2)
        img_ = grabbed(g.viewport())
        c.expect(bar.value() > g.tops[dlg50[4]] - H_ and g.head_top("50B") == 0 and g.head_top("50A") == 0 and img_.pixelColor(int(col_mid("50B")) - 6, H_ + 4).name() != bg_,
                 f"scrolled down past 50B's first line: its heading is at the top of the grid and stays, its cells under it (scrolled {bar.value()}, {g.head_top('50B')})")
        c.expect(g.head_top("50C") == max(0, int(g.tops[dlg50[8]] - H_ - bar.value())) and (g.head_top("50C") > 0 or bar.value() >= g.tops[dlg50[8]] - H_),
                 f"50C's, which starts on page 3, is still further down, coming up with its line ({g.head_top('50C')})")
        got_ = right_click(col_mid("50B"), 8, pick="Move left")
        c.expect([gr["id"] for gr in v.groups][:2] == ["50B", "50A"], "a heading at the top is right-clicked there: Move left moves 50B before 50A")
        run("page.setup_order")
        bar.setValue(0)
        settle(0.1)
        c.expect(run("page.find_setup", text="50c") == "50C" and g.lit == "50C" and 0 <= g.head_top("50C") < g.viewport().height() - H_ and bar.value() > 0,
                 f"Find a setup goes down the scene to where 50C starts, its heading in sight and lit ({g.head_top('50C')} of {g.viewport().height()}, scrolled {bar.value()})")
        bar.setValue(0)

        # The mini map: the whole scene at a glance, at the grid's right.
        mm = v.minimap
        was_map = e.preferences(P.MINI_MAP).get(P.MINI_MAP)
        try:
            row_h = int(sh.theme.size("row_h"))
            toggle_ = getattr(page, "map_toggle", None) if sh.widgets["pages"].header() is not None else None
            c.expect(was_map is None and v.mini_map and mm.isVisible() and toggle_ is not None and toggle_.isChecked() and type(page).menu_checked(sh, "page.mini_map") is True
                     and 2 * row_h <= mm.width() <= 6 * row_h and mm.geometry().left() >= v.stack.geometry().right() and len([s_ for s_ in ST_.settings() if P.MINI_MAP in s_.keys]) == 1,
                     f"the mini map: a narrow strip at the grid's right, on to start with, a switch in the header, a row in Settings ({mm.width()} px, {mm.isVisible()})")
            marks_ = mm.marks()
            says_ = {(gr["id"], ln) for gr in v.groups for ln in dlg50 if g.comb_count(gr, ln) > 0}
            c.expect(set(marks_) == says_ and len(says_) > 20 and not any(s_ == "50H" for s_, _ in marks_),
                     f"a mark wherever a setup says a line, as the grid counts them ({len(marks_)} marks, {len(says_)} cells said)")
            builds_, rebuild0 = [0], type(mm).rebuild

            def counted_build(self_):
                builds_[0] += 1
                rebuild0(self_)
            type(mm).rebuild = counted_build
            settle(0.2)
            pic_ = grabbed(mm)
            strips_ = {sg["id"]: (x, w) for sg, x, w in mm.strips()}
            at_mark = lambda s_, ln: QtCore.QPoint(int(strips_[s_][0] + strips_[s_][1] / 2), int(mm.y_of(g.tops[ln]) + 1))  # noqa: E731
            said_ = G_.SAID.name()
            c.expect(pic_.pixelColor(at_mark("50A", dlg50[0])).name() == said_ and pic_.pixelColor(at_mark("50B", dlg50[4])).name() == said_
                     and pic_.pixelColor(at_mark("50B", dlg50[0])).name() != said_ and pic_.pixelColor(at_mark("50H", dlg50[0])).name() != said_,
                     f"drawn in the grid's blue where a line is said as written, nothing where it is not ({pic_.pixelColor(at_mark('50A', dlg50[0])).name()})")
            ends_ = [y + h for y, h, k, _ in g.drawn if k == "paper"]
            edge_ = sh.theme.color("line_strong").name()
            c.expect(len(ends_) == 3 and all(any(pic_.pixelColor(1, int(mm.y_of(y_)) + d_).name() == edge_ for d_ in (-1, 0, 1)) for y_ in ends_[:2]), "a line across it at each page's end")
            c.expect(list(strips_) == [gr["id"] for gr in v.groups] and mm.tip_at(QtCore.QPointF(at_mark("50B", dlg50[4]))).startswith("50B · line 5: as written")
                     and mm.tip_at(QtCore.QPointF(at_mark("50B", dlg50[0]))).startswith("50B · line 1: not said"),
                     f"the setups across it in their order; its tip names the setup and the line under the pointer ({mm.tip_at(QtCore.QPointF(at_mark('50B', dlg50[4])))!r})")
            f0_ = mm.frame()
            built_ = builds_[0]
            bar.setValue(bar.maximum())
            settle(0.2)
            grabbed(mm)
            f1_ = mm.frame()
            c.expect(f1_.y() > f0_.y() + 5 and abs(f1_.y() - mm.y_of(bar.value())) < 1 and abs(f1_.height() - g.viewport().height() * mm.scale()) < 1 and builds_[0] == built_,
                     f"its frame is the part of the grid in view and follows the scroll, the marks not drawn again for it ({f0_.y():.0f} then {f1_.y():.0f}; drawn {builds_[0] - built_} times)")
            hit_ = at_mark("50A", dlg50[0])
            for kind_ in (Ty.MouseButtonPress, Ty.MouseButtonRelease):
                QtWidgets.QApplication.sendEvent(mm, QtGui.QMouseEvent(kind_, QtCore.QPointF(hit_), QtCore.QPointF(mm.mapToGlobal(hit_)), B.LeftButton,
                                                                       B.LeftButton if kind_ == Ty.MouseButtonPress else B.NoButton, M.NoModifier))
            settle(0.2)
            c.expect(bar.value() < bar.maximum() and abs(bar.value() - max(0, int(g.tops[dlg50[0]] + 1 / mm.scale() - g.viewport().height() / 2))) <= 3,
                     f"a click in it moves the view there: scene 50's first speech in the middle of the grid, or the top ({bar.value()} of {bar.maximum()})")
            v.stack.setMaximumWidth(g.page_w() + 120)  # more setups than fit across, to go across by the map
            settle(0.4)
            hb = g.horizontalScrollBar()
            far_ = at_mark("50G", dlg50[8])
            mm.go(QtCore.QPointF(far_))
            settle(0.2)
            fr_ = mm.frame()
            c.expect(hb.maximum() > 0 and hb.value() > 0 and bar.value() > 0 and fr_.left() > mm.pad() and fr_.left() <= far_.x() <= fr_.right(),
                     f"with more setups than fit, it goes across too: 50G's last lines in view, the frame round them ({hb.value()} of {hb.maximum()}, {fr_})")
            v.stack.setMaximumWidth(16777215)
            settle(0.4)
            grabbed(mm)
            built_ = builds_[0]
            got_ = menu_of(lambda: QtWidgets.QApplication.sendEvent(mm, QtGui.QContextMenuEvent(QtGui.QContextMenuEvent.Reason.Mouse, at_mark("50C", dlg50[8]), mm.mapToGlobal(at_mark("50C", dlg50[8])))), pick="Hide")
            settle(0.2)
            pic_ = grabbed(mm)
            dim_ = pic_.pixelColor(at_mark("50C", dlg50[8]))
            c.expect(got_[0][0] == "Setup 50C" and "50C" in g.hidden and list(strips_) == [sg["id"] for sg, _, _ in mm.strips()] and dim_.name() not in (said_, pic_.pixelColor(at_mark("50B", dlg50[0])).name())
                     and abs(mm.mark_colour("as written", True).alphaF() - mm.DIM) < 0.01 and builds_[0] == built_ + 1,
                     f"right-click a setup's strip: its menu; hidden from it, 50C keeps its strip, its marks dim, the map drawn again once ({dim_.name()} for {said_})")
            run("page.show_all_setups")
            c.expect(run("page.mini_map") is False and not mm.isVisible() and e.preferences(P.MINI_MAP).get(P.MINI_MAP) is False and not toggle_.isChecked()
                     and type(page).menu_checked(sh, "page.mini_map") is False, "Show or hide the mini map: hidden, kept as a setting, the switch off with it")
            e.set_preference(P.MINI_MAP, True)
            settle(0.4)
            c.expect(v.mini_map and mm.isVisible() and toggle_.isChecked(), "turned on in Settings (or by a script): it is back")
            v.show_original(True)
            settle(0.3)
            c.expect(v.stack.currentWidget() is v.original and not mm.isVisible(), "not there beside the PDF's own pages, which have no grid")
            v.show_original(False)
            settle(0.3)
            c.expect(mm.isVisible(), "and back with the text")
        finally:
            if "rebuild0" in locals():
                type(mm).rebuild = rebuild0
            e.set_preference(P.MINI_MAP, was_map) if was_map is not None else e.set_preference(P.MINI_MAP, remove=True)
            settle(0.3)
        v.stack.setMaximumHeight(16777215)
        settle(0.3)

        print("== slates: US, UK and the project's own pattern")
        t36_ = e.scene_takes("36")["takes"]
        one_, two_ = t36_[0]["clip"], t36_[1]["clip"]
        was_names_ = {t["clip"]: t["name"] for t in t36_[:2]}
        read_ = lambda: {t["clip"]: (t["setup"], t["short"]) for t in e.scene_takes("36")["takes"]}  # noqa: E731
        slates_ = lambda: (e.project(header=True).get("props") or {}).get("editbrain.slates")  # noqa: E731
        try:
            e.set_property(one_, NAME, "2A_4_1 (synced)")
            e.set_property(two_, NAME, "2A_4_3PU")
            got_ = read_()
            c.expect(got_[one_] == ("2A_4", "1") and got_[two_] == ("2A_4", "3PU"),
                     f"a slate's takes are one setup, what follows in brackets not read, a pickup a take of it ({got_[one_]}, {got_[two_]})")
            e.set_property(one_, NAME, "2A_4_1 B cam")
            e.set_property(two_, NAME, "S36 T3b")
            got_ = read_()
            c.expect(got_[one_] == ("2A_4_1 B cam", "1") and got_[two_] == ("S36 T3b", "1") and slates_() is None, f"read the US way until the project says ({got_[one_]}, {got_[two_]})")
            said_ = e.set_slates("uk")
            got_ = read_()
            c.expect(said_ == {"style": "uk", "pattern": ""} and slates_() == {"style": "uk", "pattern": ""} and got_[one_] == ("2A_4", "1"),
                     f"SetSlates uk, kept in the project: scene, slate, take, whatever follows ({got_[one_]})")
            e.set_slates("pattern", "S{scene} T{take}")
            got_ = read_()
            c.expect(got_[two_] == ("36", "3b") and got_[one_] == ("2A_4_1 B cam", "1"), f"the project's own pattern; a name it doesn't fit as before ({got_[two_]}, {got_[one_]})")
            e.undo()
            c.expect(slates_() == {"style": "uk", "pattern": ""} and read_()[one_] == ("2A_4", "1"), "one undo step: UK again")
            refused_ = []
            for style_, pattern_ in (("pattern", "{scene}"), ("pattern", "{scene}_{tk}"), ("french", "")):
                try:
                    e.set_slates(style_, pattern_)
                except Exception as ex_:  # noqa: BLE001
                    refused_.append(str(ex_))
            c.expect(len(refused_) == 3 and "no {take}" in refused_[0] and "{tk}" in refused_[1] and slates_() == {"style": "uk", "pattern": ""}, f"a pattern or a style that can't be read is refused, saying why ({refused_})")
            e.set_slates("")
            c.expect(slates_() is None and read_()[one_] == ("2A_4_1 B cam", "1"), "set to nothing: the project's own taken off, the machine's default again")
            e.set_preference("slates.default", "uk")
            c.expect(read_()[one_] == ("2A_4", "1"), "the machine's default set to UK: a project that has not said goes by it")
            e.set_slates("us")
            c.expect(read_()[one_] == ("2A_4_1 B cam", "1"), "and the project's own over the machine's")
        finally:
            e.set_preference("slates.default", remove=True)
            e.set_slates("")
            for clip_, name_ in was_names_.items():
                e.set_property(clip_, NAME, name_)
            settle(0.4)

        print("== a take's name against what its sound file says")
        import struct
        import wave

        def recorded_(name_, scene_, take_):
            """A second of sound as a production recorder writes it, told this scene and take (iXML), ingested: its media key."""
            path_ = os.path.join(a.dir, name_)
            with wave.open(path_, "wb") as w_:
                w_.setnchannels(1)
                w_.setsampwidth(2)
                w_.setframerate(48000)
                w_.writeframes(bytes(96000))
            xml_ = f"<BWFXML><SCENE>{scene_}</SCENE><TAKE>{take_}</TAKE></BWFXML>".encode()
            xml_ += b" " * (len(xml_) & 1)
            with open(path_, "rb") as f_:
                data_ = f_.read() + b"iXML" + struct.pack("<I", len(xml_)) + xml_
            with open(path_, "wb") as f_:
                f_.write(data_[:4] + struct.pack("<I", len(data_) - 8) + data_[8:])
            done_ = e.wait_ingest(e.ingest(library_, [path_], transcribe=False), timeout=120)[0]
            if done_["state"] != "done":
                raise RuntimeError(f"{path_} not ingested: {done_['state']} {done_['note']}")
            return f"{library_}#{done_['media']}"

        same_ = e.add_clip("36C-1 (synced)", recorded_("rec1.wav", "36c", "01"))
        other_ = e.add_clip("36C-2", recorded_("rec2.wav", "36D", "5"))
        mute_ = e.add_clip("36C-3", media)
        try:
            d_ = e.slate_differences([same_, other_, mute_])
            c.expect([x["clip"] for x in d_["differ"]] == [other_] and d_["differ"][0]["name_says"] == {"setup": "36C", "take": "2"} and d_["differ"][0]["sound_says"] == {"scene": "36D", "take": "5"}
                     and d_["agree"] == 1 and d_["silent"] == 1,
                     f"GetSlateDifferences: the take whose recorder was told another slate; one agrees however it is written, one has no file that says ({d_})")
            sh.answers = ["sound"]
            run("script.add_takes", scene="36", clips=[same_, other_, mute_])
            settle(0.3)
            read_ = lambda: {t["clip"]: (t["setup"], t["short"]) for t in e.scene_takes("36")["takes"]}  # noqa: E731
            got_ = read_()
            c.expect(not sh.answers and got_[other_] == ("36D", "5") and got_[same_] == ("36C", "1") and got_[mute_] == ("36C", "3"),
                     f"added to the scene, asked once: The sound files puts it in the recorder's setup and take, the others as named ({got_[other_]}, {got_[same_]}, {got_[mute_]})")
            d_ = e.slate_differences([same_, other_, mute_])
            c.expect(not d_["differ"] and d_["chosen"] == 1 and [x["clip"] for x in e.slate_differences([other_], again=True)["differ"]] == [other_], "chosen for, it is not asked about again unless told to")
            e.undo()
            c.expect(read_()[other_] == ("36C", "2"), "one undo step")
            e.redo()
            run("script.show_scene", scene="36")
            settle(0.5)
            sh.answers = ["name"]
            run("page.slate_differences")
            settle(0.3)
            c.expect(not sh.answers and read_()[other_] == ("36C", "2"), f"the Page's ⋯ menu asks again: The names puts it back ({read_()[other_]})")
            sh.answers = [None]
            run("page.slate_differences")
            c.expect(not sh.answers and read_()[other_] == ("36C", "2"), "Cancel leaves it")
        finally:
            sh.answers = []
            e.remove_scene_takes("36", [same_, other_, mute_])
            settle(0.4)

        print("== pictures of it")
        # The Page alone in its window, at a size to look at: the setups as they come in;
        # one expanded and one hidden; a setup's right-click, its menu drawn where it opens.
        run("script.show_scene", scene="36")
        settle(0.5)
        until(lambda: v.key == "36" and len(v.groups) == 11, 10)
        sh.expand("pages")
        win = sh.widgets["pages"].window()
        win.showNormal()
        group_ = sh.widgets["pages"].parentWidget()  # with its tab and its header, as it is seen
        while group_ is not None and not isinstance(group_, QtWidgets.QTabWidget):
            group_ = group_.parentWidget()
        group_ = group_ or v
        for _ in range(3):
            win.resize(win.width() + 1600 - v.width(), win.height() + 1000 - v.height())
            settle(0.3)
        run("page.show_all_setups")
        run("page.collapse_all")
        run("page.setup_order")
        again_ = [e.add_clip(n_, media) for n_ in ("36D-2", "36D-3", "36F-2", "36H-2", "36H-3", "36H-4")]  # setups of several takes
        run("script.add_takes", scene="36", clips=again_)
        settle(0.5)
        until(lambda: v.lining_up is None and sum(len(gr["takes"]) for gr in v.groups) == 17 and all(t["passes"] is not None for gr in v.groups for t in gr["takes"]), 60)
        g.verticalScrollBar().setValue(0)
        g.horizontalScrollBar().setValue(0)
        settle(0.3)
        c.expect(len(g.cols) == 11 and all(c_[0] == "comb" and c_[4] == G_.COMB_W for c_ in g.cols) and g.cols_left() + g.cols[-1][3] + g.cols[-1][4] <= g.viewport().width(),
                 f"eleven setups of one to four takes, each one narrow column whatever it holds, all in sight across a Page {v.width()} px wide ({[len(gr['takes']) for gr in v.groups]} takes)")
        group_.grab().save(os.path.join(a.dir, "page_all_narrow.png"))
        run("page.expand_setup", setup="36D", how="open")
        run("page.hide_setup", setup="36C")
        c.expect([c_[0] for c_ in g.cols if c_[1]["id"] == "36D"] == ["take"] * 3 and v.hidden_button.text() == "1 hidden",
                 f"36D expanded: a column for each of its three takes; 36C hidden ({shape()})")
        g.open_take(next(t for gr in v.groups if gr["id"] == "36D" for t in gr["takes"]))
        settle(0.3)
        group_.grab().save(os.path.join(a.dir, "page_expanded_hidden.png"))
        shown_, exec0 = [], M_.Menu.exec

        def drawn(self_, at):
            self_.finish()
            self_.q.ensurePolished()
            self_.q.resize(self_.q.sizeHint())
            shown_.append((self_.q.grab(), at))
        M_.Menu.exec = drawn
        try:
            at_ = QtCore.QPoint(int(col_mid("36F")), int(hy()))
            QtWidgets.QApplication.sendEvent(g.viewport(), QtGui.QContextMenuEvent(QtGui.QContextMenuEvent.Reason.Mouse, at_, g.viewport().mapToGlobal(at_)))
        finally:
            M_.Menu.exec = exec0
        pic_ = group_.grab()
        if shown_:
            pa = QtGui.QPainter(pic_)
            pa.drawPixmap(group_.mapFromGlobal(shown_[0][1]), shown_[0][0])
            pa.end()
        pic_.save(os.path.join(a.dir, "page_setup_menu.png"))
        c.expect(len(shown_) == 1 and shown_[0][0].height() > 100, "a setup's right-click menu drawn")
        try:
            e.set_preference(P.GRID_THUMBS, True)
            firsts_ = [(gr["takes"][0]["clip"], (gr["takes"][0]["passes"] or [{"start": 0}])[0]["start"]) for gr in v.groups if gr["id"] not in g.hidden]
            until(lambda: g.thumbs and all(v.thumb_of(*f_) is not None for f_ in firsts_), 20)
            settle(0.5)
            group_.grab().save(os.path.join(a.dir, "page_thumbnails.png"))
        finally:
            e.set_preference(P.GRID_THUMBS, remove=True)
        # Scene 50, whose setups start on different pages: at its top, down at page 2,
        # and with pictures over the setups.
        g.close_all()
        run("script.show_scene", scene="50")
        settle(0.5)
        until(lambda: v.key == "50" and len(v.groups) == 8, 10)
        run("page.expand_setup", setup="50D", how="open")
        g.verticalScrollBar().setValue(0)
        settle(0.3)
        group_.grab().save(os.path.join(a.dir, "page_starts_top.png"))
        v.go_to_page("2")
        settle(0.3)
        c.expect(g.verticalScrollBar().value() > 0 and g.head_top("50A") == 0 and v.minimap.frame().y() > v.minimap.pad() + 5,
                 f"at 1600 by 1000 the three pages scroll: gone to page 2, 50A's heading at the top, the mini map's frame down it ({g.verticalScrollBar().value()})")
        group_.grab().save(os.path.join(a.dir, "page_starts_page2.png"))
        try:
            e.set_preference(P.GRID_THUMBS, True)
            g.verticalScrollBar().setValue(0)
            firsts_ = [(gr["takes"][0]["clip"], (gr["takes"][0]["passes"] or [{"start": 0}])[0]["start"]) for gr in v.groups]
            until(lambda: g.thumbs and all(f_ in v.thumb_pics for f_ in firsts_), 20)
            settle(0.5)
            pic_ = group_.grab().toImage()
            pic_.save(os.path.join(a.dir, "page_starts_thumbnails.png"))
            by_ = {gr["id"]: f_ for gr, f_ in zip(v.groups, firsts_)}
            spans_ = {gr["id"]: (x_, w_) for gr, x_, w_ in g.setup_spans(g.cols_left())}
            def box_inks(sid):
                """How many colors the middle rows of a setup's picture box hold."""
                x_, w_ = spans_[sid]
                at_ = g.mapTo(group_, QtCore.QPoint(int(x_ + (w_ - PG.THUMB_W) / 2), g.head_top(sid) + 3))
                return len({pic_.pixelColor(at_.x() + i_, at_.y() + j_).name() for i_ in range(4, PG.THUMB_W - 4) for j_ in range(8, PG.THUMB_H - 8)})
            c.expect(v.sound_only(*by_["50A"]) and not v.sound_only(*by_["50H"]) and box_inks("50A") > 1,
                     f"a take that is sound alone: a waveform in its picture's box, not an empty one ({box_inks('50A')} colors; 50H, with a picture, {box_inks('50H')})")
        finally:
            e.set_preference(P.GRID_THUMBS, remove=True)

        if a.script:
            print("== a real script")
            got = run("script.bring_in", path=a.script)
            scs = P.scenes_of(P.the_script(e))
            numbered = [sc for sc in scs if sc.get("number")]
            c.expect(got and len(scs) > 1 and numbered, f"loaded: {got and got['scenes']} scenes, {len(numbered)} numbered")
            if numbered:
                v.filled = None
                v.go_to_scene(numbered[0]["number"])
                c.expect(v.shown_pages == numbered[0]["pages"] and v.stack.currentWidget() is v.column,
                         f"scene {numbered[0]['number']} shows its pages ({v.shown_pages})")
    finally:
        if sh is not None and sh.windows:
            sh.close()
    for f in c.failures:
        print(f"FAIL: {f}")
    print(f"Pages check: {'FAIL' if c.failures else 'PASS'}")
    return 1 if c.failures else 0


if __name__ == "__main__":
    sys.exit(main())
