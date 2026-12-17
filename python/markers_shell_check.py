"""Markers in the shell: the keys, the timeline's Markers lane and dots, the Boss and
Worker, the monitor bar and the Markers panel.

    .venv/bin/python python/markers_shell_check.py --dir /tmp/markers-shell

The shell check's camera file cut in on V1 and A1 (2400 frames), and on A2 for music.
- F5 at the record playhead (frame 100, V1 and A1 selected) puts a marker on the clip
  under it, as fast as an edit; the timeline draws it as a dot on every item playing
  that part (V1, A1 and the music on A2).
  Shift+F5 at 200 puts a sequence marker in the Markers lane, its flag under the ruler.
  On F5, Shift+F5, Ctrl+F5, F6, Shift+F6.
- F6 from the start goes to 100 then 200; Shift+F6 back to 100.
- Dragging the flag moves the sequence marker, one undo step; clicking it seeks there.
- The record monitor's bar has every marker; hovering one gives its name.
- The Markers panel (Window ▸ Markers) lists all four rows (the clip marker on V1, A1
  and A2, the sequence marker); Show Sequence one; Find with no match none; Delete removes
  the chosen. A name typed in its row (J and K type, not play) is kept with Enter, not
  with Esc; Ctrl+F5 opens the new marker's note there to type. With the source monitor
  active the list is its clip's markers, a row clicked moving its playhead.
- Set Boss on V1 at 500 and Set Worker on A2 at 500: the pair, A2's header striped,
  ◆B and ◆W drawn; cutting 50 frames from V1 and A1 before them slides A2 too. The
  pair's color from the Worker's right-click turns both ends; Break the relative sync
  pair breaks it.
- The trim setting goes with trims: Removed from that use sends trim_hides_markers.
"""

import argparse
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
import check_media as CM  # noqa: E402
from editbrain.client import Engine  # noqa: E402
from editbrain_shell import layout as L  # noqa: E402
from m7_shell_check import Check, F, LAYOUT, cut  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--socket")
    a = ap.parse_args()
    os.makedirs(a.dir, exist_ok=True)
    from PySide6 import QtCore, QtGui, QtWidgets
    from PySide6.QtTest import QTest
    from editbrain_shell import actions as A
    from editbrain_shell import markers as MR
    from editbrain_shell.__main__ import dark
    from editbrain_shell.shell import Shell

    c = Check()
    e = Engine(a.socket)
    prefs_back = CM.preferences_kept(e, "shell.", "timeline.")
    sh = None
    try:
        seq, clip = cut(e, a.dir)
        a2 = e.add_track(seq, "audio", "A2")
        e.edit_source("overwrite", seq, clip, ["A1"], 100 * F, 2400 * F, 0, patch={"A1": a2})
        e.set_property(a2, "editbrain.sync_lock", False)
        tracks = {t["name"]: t["id"] for t in e.timeline(seq, end=-1)["tracks"]}
        v1, a1 = tracks["V1"], tracks["A1"]
        e.set_view(seq, A.TRACKS_OFF, [a2])  # V1 and A1 selected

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
        e.seek_frame(100)
        sh = Shell(e)
        settle(1.5)
        tl = sh.widgets["timeline"].instance
        cv = tl.canvas
        TL = sys.modules[type(tl).__module__]  # the timeline kind as the shell loaded it (its sizes)
        MP = sys.modules["editbrain_plugin_markers"]  # the Markers panel's, likewise

        def run(action, **args):
            t0 = time.perf_counter()
            A.run(A.Context(sh, sh.focused_panel()), {"action": action, "args": args} if args else action)
            return (time.perf_counter() - t0) * 1000

        def frame():
            return next(m.frame for m in e.status().monitors if m.monitor == 1)

        def rows():
            return e.markers(seq)["markers"]

        print("== the keys")
        keys = {v: k for k, v in sh.keymap["anywhere"].items() if isinstance(v, str) and v.startswith("marker.")}
        from editbrain_shell import actions as AC
        # macOS: ⌘F5 is VoiceOver's, so the note is on ⌥F5 there (actions.MAC_DEFAULT).
        note = "alt+f5" if AC.MAC else "ctrl+f5"
        c.expect(keys == {"marker.add": "f5", "marker.add_sequence": "shift+f5", "marker.add_note": note, "marker.next": "f6", "marker.previous": "shift+f6"},
                 f"on F5, Shift+F5, {AC.shown(note)}, F6, Shift+F6 ({keys})")
        ms = run("marker.add")
        settle(0.3)
        got = rows()
        c.expect(sorted(r["track"] for r in got) == sorted([v1, a1, a2]) and all(r["at"] == 100 * F and r["clip"] == clip for r in got),
                 f"F5 puts a marker on the clip under the playhead, on every item playing it: V1, A1 and the music on A2 ({[(r['track'], r['at'] // F) for r in got]})")
        c.expect(ms < 100, f"as fast as an edit ({ms:.0f} ms, within 100)")
        e.seek_frame(200)
        settle(0.2)
        run("marker.add_sequence")
        settle(0.4)
        tl.zoom_fit()
        settle(0.3)
        cv.grab()
        flags = [h for h in cv.marker_hits if h[2] == "flag"]
        dots = [h for h in cv.marker_hits if h[2] == "dot"]
        c.expect(len(flags) == 1 and TL.TIME_H <= flags[0][0].center().y() < TL.RULER_H, "Shift+F5: a flag in the Markers lane, under the ruler")
        c.expect(len(dots) == 3 and len(tl.markers_on) == 3, f"the clip marker a dot on each of the three items ({len(dots)})")

        print("== next and previous")
        e.seek_frame(0)
        settle(0.2)
        run("marker.next")
        settle(0.15)
        first = frame()
        run("marker.next")
        settle(0.15)
        second = frame()
        run("marker.previous")
        settle(0.15)
        c.expect((first, second, frame()) == (100, 200, 100), f"F6, F6, Shift+F6: 100, 200, 100 ({first}, {second}, {frame()})")

        print("== dragging a flag")
        B, Ty, M = QtCore.Qt.MouseButton, QtCore.QEvent.Type, QtCore.Qt.KeyboardModifier

        def mouse(kind, x, y, button=B.LeftButton):
            pos = QtCore.QPointF(x, y)
            buttons = B.LeftButton if kind != Ty.MouseButtonRelease else B.NoButton
            QtWidgets.QApplication.sendEvent(cv, QtGui.QMouseEvent(kind, pos, QtCore.QPointF(cv.mapToGlobal(pos.toPoint())), button, buttons, M.NoModifier))

        y = (TL.TIME_H + TL.RULER_H) / 2
        x0 = cv.x_of(200 * F)
        version = e.project()["version"]
        mouse(Ty.MouseButtonPress, x0, y)
        for k in range(1, 11):
            mouse(Ty.MouseMove, x0 + 6 * k, y)
            settle(0.01)
        want = round(cv.flicks_at(x0 + 60) / F)
        mouse(Ty.MouseButtonRelease, x0 + 60, y)
        settle(0.4)
        seq_at = next(r["at"] // F for r in rows() if r["kind"] == "sequence")
        c.expect(abs(seq_at - want) <= 2 and seq_at != 200 and e.project()["version"] == version + 1,
                 f"dragged, the sequence marker moves, one undo step ({seq_at}, wanted about {want})")
        cv.grab()
        fx = next(h for h in cv.marker_hits if h[2] == "flag")[0].center().x()
        mouse(Ty.MouseButtonPress, fx, y)
        mouse(Ty.MouseButtonRelease, fx, y)
        settle(0.3)
        c.expect(frame() == seq_at, f"clicked, the playhead goes to it ({frame()})")

        print("== the monitor bar")
        rec = next(h.instance for h in sh.widgets.values() if h.panel["kind"] == "monitor" and h.panel["args"].get("monitor") == "record")
        rec.bar.grab()
        c.expect(len(rec.marker_rows) == 4 and len(rec.bar.marker_hits) == 4, f"the record bar has every marker ({len(rec.marker_rows)})")
        e.set_marker(next(r["id"] for r in rows() if r["kind"] == "sequence"), name="the hit")
        settle(0.4)
        row = rec.bar.marker_at(next(r for r, rw in rec.bar.marker_hits if rw["kind"] == "sequence").center())
        c.expect(row is not None and row["name"] == "the hit", "hovered, its name (read again as the project changes)")

        print("== the Markers panel")
        run("window.markers")
        settle(0.6)
        mp = next((h.instance for h in sh.widgets.values() if h.panel["kind"] == "markers"), None)
        c.expect(mp is not None and mp.table.rowCount() == 4, f"Window ▸ Markers lists all four rows ({mp and [(r['kind'], r.get('track')) for r in mp.rows]}, engine {[(r['kind'], r.get('track')) for r in rows()]}, show {mp and mp.show.currentData()})")
        mp.show.setCurrentIndex(mp.show.findData("sequence"))
        settle(0.1)
        c.expect(mp.table.rowCount() == 1 and mp.table.item(0, 3).text() == "the hit", "Show Sequence: the sequence marker alone")
        mp.find.setText("zzz")
        settle(0.1)
        c.expect(mp.table.rowCount() == 0, "Find with no match: none")
        mp.find.setText("")
        mp.table.selectRow(0)
        mp.remove_chosen()
        settle(0.4)
        c.expect(not any(r["kind"] == "sequence" for r in rows()) and mp.table.rowCount() == 0, "Delete removes the chosen")
        for at in (300, 320, 340, 360, 380):
            e.add_marker(seq, at * F)
        settle(0.5)
        S = QtCore.QItemSelectionModel.SelectionFlag
        for n in (1, 2, 3):
            mp.table.selectionModel().select(mp.table.model().index(n, 0), S.Select | S.Rows)
        c.expect(mp.table.rowCount() == 5 and len(mp.chosen_all()) == 3, f"several rows are chosen at once ({len(mp.chosen_all())} of {mp.table.rowCount()})")
        mp.remove_chosen()
        left = [r["at"] // F for r in rows() if r["kind"] == "sequence"]
        c.expect(left == [300, 380] and mp.table.rowCount() == 2, f"Delete removes them all, the list without them at once ({left}, {mp.table.rowCount()} rows)")
        e.undo()
        back = len([r for r in rows() if r["kind"] == "sequence"])
        e.redo()
        settle(0.4)
        c.expect(back == 5 and mp.table.rowCount() == 2, f"as one undo step: Undo brings all three back ({back})")
        c.expect([r["at"] // F for r in mp.chosen_all()] == [380], "the row that took their place is chosen")
        mp.remove_chosen()
        mp.remove_chosen()  # as Delete held down: no wait for the list to be read again
        settle(0.4)
        c.expect(not any(r["kind"] == "sequence" for r in rows()) and mp.table.rowCount() == 0, "Delete again and again removes the next each time, none twice")
        mp.show.setCurrentIndex(mp.show.findData("all"))
        settle(0.1)

        print("== typing in the Markers panel")
        K = QtCore.Qt.Key
        clip_mark = rows()[0]["id"]
        c.expect(mp.type_in(clip_mark, MP.NAME), "a marker's name opens to type in")
        settle(0.1)
        ed = app.focusWidget()
        c.expect(isinstance(ed, QtWidgets.QLineEdit), f"in its row ({type(ed).__name__})")
        ed.clear()
        QTest.keyClicks(ed, "jk look")
        settle(0.1)
        playing = next(m for m in e.status().monitors if m.monitor == 1)
        c.expect(ed.text() == "jk look" and not playing.playing, f"J and K type, not play ({ed.text()!r}, playing {playing.playing})")
        QTest.keyClick(ed, K.Key_Return)
        settle(0.4)
        got = next(r for r in rows() if r["id"] == clip_mark)
        c.expect(got["name"] == "jk look", f"Enter keeps it on the marker ({got['name']!r})")
        mp.type_in(clip_mark, MP.NAME)
        settle(0.1)
        ed = app.focusWidget()
        ed.setText("not kept")
        QTest.keyClick(ed, K.Key_Escape)
        settle(0.3)
        c.expect(next(r for r in rows() if r["id"] == clip_mark)["name"] == "jk look", "Esc leaves it as it was")
        e.seek_frame(300)
        settle(0.2)
        run("marker.add_note")
        settle(0.2)
        ed = app.focusWidget()
        c.expect(isinstance(ed, QtWidgets.QLineEdit) and mp.table.currentColumn() == MP.NOTE, "Ctrl+F5: the new marker's note open in the panel")
        if isinstance(ed, QtWidgets.QLineEdit):
            QTest.keyClicks(ed, "pick up here")
            QTest.keyClick(ed, K.Key_Return)
        settle(0.4)
        c.expect(any(r["at"] == 300 * F and r["note"] == "pick up here" for r in rows()), "and typed, kept")

        print("== the source monitor active")
        e.set_monitor("source")
        e.play_clip(clip)
        e.pause()
        settle(0.8)
        c.expect(mp.role == "source" and mp.what.text().startswith("<b>Source:</b>") and mp.table.rowCount() == 2
                 and all(mp.table.item(n, 2).text() == "Clip" for n in range(mp.table.rowCount())),
                 f"the list follows it: the clip's own markers ({mp.role}, {mp.table.rowCount()} rows)")
        n = next(n for n, r in enumerate(mp.rows) if r["id"] == clip_mark)
        mp.clicked(n, 1)
        settle(0.3)
        src = next(m for m in e.status().monitors if m.monitor == 2)
        c.expect(src.active and src.frame == mp.rows[n]["at"] // F, f"a row clicked: the source playhead to it, still active ({src.frame})")
        e.set_monitor("record")
        settle(0.5)
        c.expect(mp.role == "record" and mp.what.text().startswith("<b>Record:</b>"), "back to the record monitor, back to its sequence")

        print("== Boss and Worker")
        boss = next(i for i in e.timeline(seq)["tracks"][0]["items"])["id"]
        run("marker.clear_boss")
        run("marker.set_boss", item=boss, at=500 * F)
        cv.grab()
        c.expect(getattr(cv, "waiting_boss", None) is not None, "Set Boss draws its ◆B at once, waiting for the Worker")
        run("marker.clear_boss")
        cv.grab()
        c.expect(cv.waiting_boss is None and sh.pending_boss is None, "Clear the waiting Boss takes it away")
        run("marker.set_boss", item=boss, at=500 * F)
        from PySide6 import QtWidgets as QW
        hm = QW.QMenu()
        tl.header_menu(hm, next(t for t in tl.tracks if t["id"] == a2))
        texts = [q.text() for q in hm.actions()]
        hm.deleteLater()
        c.expect(any(t.startswith("Set Worker here") for t in texts) and any("Clear the waiting Boss" in t for t in texts),
                 f"a track header's menu offers Set Worker here and Clear the waiting Boss ({[t for t in texts if 'Worker' in t or 'Boss' in t]})")
        e.seek_frame(500)
        settle(0.2)
        run("marker.set_worker", tracks=[a2], at=500 * F)
        settle(0.4)
        pair = e.markers(seq)["pair"]
        c.expect(pair is not None and pair["tracks"] == [a2] and tl.pair is not None, f"the pair: Boss on V1, Worker on A2 ({pair and pair['tracks']})")
        cv.grab()
        ends = sorted(h[1]["kind"] for h in cv.marker_hits if h[2] == "pair")
        c.expect(ends == ["boss", "worker"], f"◆B and ◆W drawn ({ends})")
        a2_start = next(t for t in e.timeline(seq)["tracks"] if t["id"] == a2)["items"][0]["start"]
        e.cut([v1, a1], 50 * F, 100 * F)
        settle(0.4)
        moved = next(t for t in e.timeline(seq)["tracks"] if t["id"] == a2)["items"][0]["start"]
        c.expect(moved == a2_start - 50 * F, f"a cut before them slides A2 whole ({(moved - a2_start) // F} frames)")
        menu_actions = []
        from editbrain_shell import actions as A_
        from editbrain_shell import menus as M_
        mm = M_.Menu(A_.Context(sh, sh.focused_panel()), "timeline.marker")
        MR.pair_menu(mm, e, cv, tl.pair, seq)
        m = mm.q
        for act in m.actions():
            menu_actions.append(act.text())
        sub = next(act.menu() for act in m.actions() if act.menu())
        next(act for act in sub.actions() if act.text() == "Blue").trigger()
        settle(0.3)
        pair = e.markers(seq)["pair"]
        c.expect(pair["colour"] == "blue" and tl.pair["colour"] == "blue", f"the pair's color from its right-click turns both ends ({pair['colour']})")
        next(act for act in m.actions() if act.text().startswith("Break")).trigger()
        settle(0.3)
        c.expect(e.markers(seq)["pair"] is None and tl.pair is None, "Break the pair breaks it")

        print("== the trim setting")
        e.set_preference(MR.TRIM_HIDES, True)
        c.expect(MR.trim_rules(e) == {"trim_hides_markers": True}, "Removed from that use goes with trims")
        e.set_preference(MR.TRIM_HIDES, False)
        c.expect(MR.trim_rules(e) == {"trim_hides_markers": False}, "Only out of sight does not")
    finally:
        if sh is not None:
            sh.quit()
        prefs_back.put_back()
        e.close_project()
    print(f"Markers shell check: {'PASS' if not c.failures else 'FAIL'}")
    sys.exit(1 if c.failures else 0)


if __name__ == "__main__":
    main()
