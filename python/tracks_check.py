"""Tracks: adding, removing and renaming them, and muting and soloing what plays.

    .venv/bin/python python/tracks_check.py --dir /tmp/tracks

The shell check's camera file cut in on V1 and A1, a copy of it on V2 and A2.
- RemoveTrack takes V2 with its item and the marker on it, one undo step; the others
  keep their numbers (V1, V3); Undo puts all back. Asked to close the gap, V3 becomes
  V2 and a track named by the user keeps its name (and moves down a number). RenameTrack
  renames, not to nothing, and the track keeps its number.
- Muting and soloing are view values on the sequence, not undo steps: playing the
  sequence, a muted sound track has no lane in the mix and a muted picture track no
  layer; soloing A1 leaves A2 out but every picture track in; unmuting brings it back.
  A render has every track, as cut, unless asked for as heard.
- In the shell: Ctrl+Y and Ctrl+U add V3 and A3; clicking a header's M mutes it (the
  engine leaves it out, the timeline dims it) and again unmutes; S solos. Typing a name
  in the header renames; Esc leaves it. Deleting a track with clips asks first (Cancel
  keeps it); an empty one goes unasked. Dragging V1's item past the top picture track
  makes a new track for it (its linked sound staying where it is), one undo step with
  the move; the header's right-click menu
  has the track commands with their keys. A renamed track's header says "A2 Music".
- Whole columns: the buttons above the track headers turn every record selector, source
  track, lock, M and S on, and a second click all off (the locks one undo step each).
- Auto-patching: on, the source's tracks go to the lowest record tracks whose selectors
  are on and that aren't locked, picture and sound each in order, the rest to nothing;
  locking that track or turning its selector off moves them on; a patch dragged by hand
  stands until one of those changes. The preference is put back.
- Track numbers: deleting V3 leaves Titles V4; Ctrl+Alt+Y offers the free numbers and
  makes V3 in its place; with Track numbers set to close the gap, deleting moves Titles
  down, any number up to the next is offered, and a taken one makes room.
"""

import argparse
import os
import sys
import time
import wave

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
from check_media import grabbed, key_label  # noqa: E402
import check_media as CM  # noqa: E402
from editbrain.client import Engine, EngineError  # noqa: E402
from editbrain_shell import layout as L  # noqa: E402
from m7_shell_check import Check, F, LAYOUT, cut  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--socket")
    a = ap.parse_args()
    os.makedirs(a.dir, exist_ok=True)
    from PySide6 import QtCore, QtGui, QtTest, QtWidgets
    from editbrain_shell import actions as A
    from editbrain_shell.__main__ import dark
    from editbrain_shell.shell import Shell

    c = Check()
    e = Engine(a.socket)
    prefs_back = CM.preferences_kept(e, "shell.", "timeline.")
    sh = None
    try:
        seq, clip = cut(e, a.dir)

        def tracks():
            return [(t["name"], t["kind"], len(t["items"])) for t in e.timeline(seq, end=-1)["tracks"]]

        def ids():
            return {t["name"]: t["id"] for t in e.timeline(seq, end=-1)["tracks"]}

        v2 = e.add_track(seq, "video", "V2")
        a2 = e.add_track(seq, "audio", "A2")
        e.edit_source("overwrite", seq, clip, ["V1", "A1"], 100 * F, 2400 * F, 0, patch={"V1": v2, "A1": a2})
        v3 = e.add_track(seq, "video", "V3")
        e.add_track(seq, "video", "Titles")
        e.add_annotation(v2, "marker", 10 * F, 0)

        print("== removing and renaming")
        marks = e.timeline(seq, end=-1, annotation_kinds=["marker"]).get("annotations", [])
        c.expect(any(m["target"] == v2 for m in marks), "a marker on V2 to begin with")
        before = tracks()
        version = e.project()["version"]
        e.remove_track(seq, v2)
        after = tracks()
        numbers = [t["label"] for t in e.timeline(seq, end=-1)["tracks"]]
        c.expect([n for n, _, _ in after] == ["V1", "A1", "A2", "V3", "Titles"] and numbers == ["V1", "A1", "A2", "V3", "V4"],
                 f"RemoveTrack takes V2; the others keep their numbers ({[n for n, _, _ in after]}, {numbers})")
        c.expect(e.project()["version"] == version + 1, "one undo step")
        marks = e.timeline(seq, end=-1, annotation_kinds=["marker"]).get("annotations", [])
        c.expect(not any(m["target"] == v2 for m in marks), f"the marker on it goes with it ({marks})")
        e.undo()
        c.expect(tracks() == before and ids()["V2"] == v2, f"undone, all is back ({tracks()})")
        e.remove_track(seq, v2, close_gaps=True)
        numbers = [(t["name"], t["label"]) for t in e.timeline(seq, end=-1)["tracks"]]
        c.expect(numbers == [("V1", "V1"), ("A1", "A1"), ("A2", "A2"), ("V2", "V2"), ("Titles", "V3")] and ids()["V2"] == v3,
                 f"closing the gap: V3 becomes V2, Titles keeps its name and becomes V3 ({numbers})")
        e.undo()
        c.expect(tracks() == before and ids()["V2"] == v2, f"undone, all is back ({tracks()})")
        e.rename_track(seq, a2, "Music")
        c.expect(ids().get("Music") == a2 and next(t["label"] for t in e.timeline(seq, end=-1)["tracks"] if t["id"] == a2) == "A2",
                 "RenameTrack renames; the track is still A2")
        try:
            e.rename_track(seq, a2, " ")
            c.expect(False, "not to nothing")
        except EngineError as err:
            c.expect(True, f"not to nothing ({err})")
        e.undo()

        print("== muting and soloing")
        a1, v1 = ids()["A1"], ids()["V1"]
        e.set_monitor("record")
        e.play_sequence(seq)
        e.seek_frame(200)

        def playing(secs=2.0, want=None):
            t0 = time.time()
            while True:
                st = e.status()
                now = (sorted({lane.track for lane in st.mix}), sorted({lay.track for lay in st.layers}))
                if want is None or now == want or time.time() - t0 > secs:
                    return now
                time.sleep(0.05)

        both = playing()
        c.expect(both == (sorted([a1, a2]), sorted([v1, v2])), f"playing: both sound tracks in the mix, both picture tracks laid ({both})")
        version = e.project()["version"]
        e.set_track_monitoring(seq, a2, muted=True)
        e.set_track_monitoring(seq, v2, muted=True)
        got = playing(want=([a1], [v1]))
        c.expect(got == ([a1], [v1]), f"A2 and V2 muted: left out of what plays at once ({got})")
        c.expect(e.project()["version"] == version and e.track_monitoring(seq) == {"muted": sorted([a2, v2]), "soloed": []},
                 "kept on the sequence, not an undo step")
        e.set_track_monitoring(seq, a2, muted=False)
        e.set_track_monitoring(seq, v2, muted=False)
        e.set_track_monitoring(seq, a1, soloed=True)
        got = playing(want=([a1], sorted([v1, v2])))
        c.expect(got == ([a1], sorted([v1, v2])), f"A1 soloed: A2 left out, every picture track still in ({got})")
        e.set_track_monitoring(seq, a1, soloed=False)
        got = playing(want=both)
        c.expect(got == both, f"unsoloed, all play again ({got})")
        e.pause()

        print("== renders")

        def loudest(path):
            with wave.open(path) as w:
                b = w.readframes(w.getnframes())
            return max(abs(int.from_bytes(b[i:i + 3], "little", signed=True)) for i in range(0, len(b) - 2, 3))

        def render(name, **kw):
            path = os.path.join(a.dir, name)
            if os.path.exists(path):
                os.remove(path)
            job = e.render(seq, "WAV stereo", 200, 248, path=path, **kw)
            t0 = time.time()
            while time.time() - t0 < 60:
                j = next((r for r in e.status().renders if r.id == job), None)
                if j and j.state in ("done", "failed", "cancelled"):
                    break
                time.sleep(0.05)
            return j, path

        e.set_track_monitoring(seq, a1, muted=True)
        e.set_track_monitoring(seq, a2, muted=True)
        j, cut_path = render("as_cut.wav")
        c.expect(j.state == "done" and loudest(cut_path) > 1000, f"both sound tracks muted, a render as cut has every track ({j.state} {j.note})")
        j, heard_path = render("as_heard.wav", as_heard=True)
        c.expect(j.state == "done" and loudest(heard_path) == 0, f"asked for as heard, it leaves the muted ones out: silence ({j.state} {j.note})")
        e.set_track_monitoring(seq, a1, muted=False)
        e.set_track_monitoring(seq, a2, muted=False)

        print("== the shell")
        app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
        dark(app)

        def settle(secs=0.3):
            t0 = time.perf_counter()
            while time.perf_counter() - t0 < secs:
                app.processEvents()
                time.sleep(0.005)

        e.set_preference(LAYOUT, L.default())
        sh = Shell(e)
        settle(1.5)
        tl = sh.widgets["timeline"].instance
        cv = tl.canvas

        def run(action, **args):
            A.run(A.Context(sh, sh.focused_panel()), {"action": action, "args": args})
            settle(0.3)

        keys = {k: v for k, v in sh.keymap.get("timeline", {}).items()}
        c.expect(keys.get("ctrl+y") == "timeline.new_video_track" and keys.get("ctrl+u") == "timeline.new_audio_track",
                 f"Ctrl+Y and Ctrl+U are the new track commands ({keys.get('ctrl+y')}, {keys.get('ctrl+u')})")
        run("timeline.new_video_track")
        run("timeline.new_audio_track")
        c.expect("V5" in ids() and "A3" in ids(), f"they add V5 (above V3 and Titles, the fourth) and A3 ({list(ids())})")
        c.expect([t["name"] for t in tl.tracks] == [n for n, _, _ in tracks()], "the timeline shows them")

        B, Ty, M = QtCore.Qt.MouseButton, QtCore.QEvent.Type, QtCore.Qt.KeyboardModifier

        def mouse(kind, x, y, mods=M.NoModifier):
            pos = QtCore.QPointF(x, y)
            buttons = B.LeftButton if kind != Ty.MouseButtonRelease else B.NoButton
            QtWidgets.QApplication.sendEvent(cv, QtGui.QMouseEvent(kind, pos, QtCore.QPointF(cv.mapToGlobal(pos.toPoint())), B.LeftButton, buttons, mods))

        def click(x, y):
            mouse(Ty.MouseButtonPress, x, y)
            mouse(Ty.MouseButtonRelease, x, y)
            settle(0.3)

        def lane(name):
            return next((top, lh) for tr, top, lh in cv.lanes() if tr["name"] == name)

        def button(name, which):
            tr, top, lh = next(la for la in cv.lanes() if la[0]["name"] == name)
            r = dict(cv.header_buttons(tr, top, lh))[which]
            return r.center().x(), r.center().y()

        off = set(tl.tracks_off)
        click(*button("A2", "mute"))
        c.expect(e.track_monitoring(seq)["muted"] == [a2] and a2 in tl.silent and tl.tracks_off == off,
                 f"clicking A2's M mutes it, dimmed in the timeline, its selector left as it was ({e.track_monitoring(seq)})")
        click(*button("A2", "mute"))
        c.expect(e.track_monitoring(seq)["muted"] == [] and not tl.silent, "clicking again unmutes")
        click(*button("A1", "solo"))
        c.expect(e.track_monitoring(seq)["soloed"] == [a1] and tl.silent == {t["id"] for t in tl.tracks if t["kind"] == "Audio" and t["id"] != a1},
                 f"S solos A1: the other sound tracks are left out ({sorted(tl.silent)})")
        click(*button("A1", "solo"))
        c.expect(not tl.silent, "and again unsolos")

        win = cv.window()
        win.raise_()
        win.activateWindow()
        settle(0.3)
        cv.rename(next(t for t in tl.tracks if t["id"] == a2))
        settle(0.1)
        ed = cv.renaming
        c.expect(QtWidgets.QApplication.focusWidget() is ed, f"the name is typed in place, the box focused ({QtWidgets.QApplication.focusWidget()})")
        ed.setText("Music")
        QtWidgets.QApplication.sendEvent(ed, QtGui.QKeyEvent(Ty.KeyPress, QtCore.Qt.Key.Key_Return, M.NoModifier))
        settle(0.4)
        c.expect(ids().get("Music") == a2 and cv.renaming is None, f"typed in the header, Enter renames A2 ({list(ids())})")
        mod = sys.modules[type(cv).__module__]
        settle(0.2)
        c.expect(mod.header_text(next(t for t in tl.tracks if t["id"] == a2)) == "A2 Music", "its header says its number and its name: A2 Music")

        print("== the track columns")
        t2 = next(t for t in tl.tracks if t["id"] == a2)
        top, lh = next((top, lh) for tr, top, lh in cv.lanes() if tr["id"] == a2)
        if top + lh > cv.height():  # below a short timeline (a laptop's screen): scrolled into view
            tl.scroll_tracks(int(top + lh - cv.height()) + 4)
            settle(0.1)
            top, lh = next((top, lh) for tr, top, lh in cv.lanes() if tr["id"] == a2)
        box = cv.track_box(t2, top, lh)
        c.expect(mod.SOURCE_W < box.left() and box.right() < mod.HEADER_W - 2 * mod.BUTTON_W, f"each record track has its box at the record column's left, its name after ({box})")
        img = grabbed(cv)
        lit = lambda: img.pixelColor(int(box.left() + 3), int(box.top() + 3)).name()  # noqa: E731
        on = lit()
        tl.toggle_track(a2)
        settle(0.2)
        img = grabbed(cv)
        c.expect(on == tl.ctx.theme.color("source_on").name() and lit() != on, f"filled in the source side's color while on, not when off ({on}, then {lit()})")
        tl.toggle_track(a2)
        settle(0.2)

        def drag(x0, x1, double=False):
            y = mod.RULER_H + 4
            send = lambda ty, x, b: QtWidgets.QApplication.sendEvent(cv, QtGui.QMouseEvent(ty, QtCore.QPointF(x, y), QtCore.QPointF(cv.mapToGlobal(QtCore.QPoint(int(x), y))), QtCore.Qt.MouseButton.LeftButton, b, M.NoModifier))  # noqa: E731
            send(Ty.MouseButtonPress, x0, QtCore.Qt.MouseButton.LeftButton)
            if double:
                send(Ty.MouseButtonDblClick, x0, QtCore.Qt.MouseButton.LeftButton)
            else:
                send(Ty.MouseMove, x1, QtCore.Qt.MouseButton.LeftButton)
            send(Ty.MouseButtonRelease, x1, QtCore.Qt.MouseButton.NoButton)
            settle(0.3)
        sw, hw = mod.SOURCE_W, mod.HEADER_W
        drag(sw, sw + 20)
        c.expect(mod.SOURCE_W == sw + 20 and mod.HEADER_W == hw + 20, f"the line between the columns dragged: the source column wider, the record one as it was ({mod.SOURCE_W}, {mod.HEADER_W})")
        drag(mod.HEADER_W - 1, mod.HEADER_W + 39)
        c.expect(mod.HEADER_W == hw + 60, f"the headers' right edge dragged: the record column wider ({mod.HEADER_W})")
        kept = e.preferences(A.TIMELINE_COLUMNS).get(A.TIMELINE_COLUMNS)
        c.expect(kept == {"source": A.USUAL_COLUMNS["source"] + 20, "record": A.USUAL_COLUMNS["record"] + 40}, f"kept for every timeline, between sessions ({kept})")
        drag(mod.HEADER_W - 1, mod.HEADER_W - 1, double=True)
        drag(mod.SOURCE_W, mod.SOURCE_W, double=True)
        c.expect((mod.SOURCE_W, mod.HEADER_W) == (sw, hw) and e.preferences(A.TIMELINE_COLUMNS).get(A.TIMELINE_COLUMNS) is None, f"double-clicked, each edge goes back ({mod.SOURCE_W}, {mod.HEADER_W})")
        drag(mod.HEADER_W - 1, 0)
        c.expect(mod.HEADER_W - mod.SOURCE_W == mod.COLUMN_LEAST["record"], f"no narrower than its least: the box still fits ({mod.HEADER_W - mod.SOURCE_W})")
        e.set_preference(A.TIMELINE_COLUMNS, remove=True)
        settle(0.3)
        c.expect((mod.SOURCE_W, mod.HEADER_W) == (sw, hw), f"the preference removed (as Settings or a script does), the usual widths ({mod.SOURCE_W}, {mod.HEADER_W})")

        print("== the timeline's foot")

        def under_last():
            """The room in view under the last track, scrolled as far down as it goes."""
            tl.scroll_tracks(100_000)
            settle(0.2)
            return cv.height() - max(top + lh + tl.drawer_of(tr) + tl.stroke_drawer_of(tr) for tr, top, lh in cv.lanes())

        def foot_colors():
            img = grabbed(cv)
            return {img.pixelColor(x, cv.height() - 1).name() for x in range(mod.HEADER_W + 4, cv.width() - 4, 7)}

        room = under_last()
        c.expect(room == mod.END_H if tl.vscroll > 0 else room >= mod.END_H,
                 f"scrolled to the end, there is empty room under the last track, a track high: the tracks are seen to end ({room} px, scrolled {tl.vscroll})")
        ruler = tl.ctx.theme.color("ruler").name()
        plain = ruler not in foot_colors()
        run("timeline.show_bottom_ruler")
        settle(0.5)
        room = under_last()
        c.expect(tl.bottom_ruler and plain and ruler in foot_colors()
                 and (room == mod.END_H + mod.TIME_H if tl.vscroll > 0 else room >= mod.END_H + mod.TIME_H),
                 f"Timeline ▸ Show ▸ Timecode along the foot: a second timecode bar under the tracks, the end room above it ({room} px)")
        x = mod.HEADER_W + 180
        click(x, cv.height() - 5)
        c.expect(abs(tl.playhead_flicks() - cv.flicks_at(x)) <= tl.frame_flicks(), "a click in it moves the playhead there, as in the one at the top")
        c.expect(type(tl).menu_checked(sh, "timeline.show_bottom_ruler") is True, "its menu entry is ticked")
        run("timeline.show_bottom_ruler")
        settle(0.5)
        c.expect(not tl.bottom_ruler and ruler not in foot_colors(), "and again takes it away")
        e.set_preference(mod.BOTTOM_RULER, remove=True)
        tl.scroll_tracks(-100_000)
        settle(0.2)

        print("== the time bar's height")

        def vdrag(y0, y1, double=False):
            x = mod.HEADER_W + 200
            send = lambda ty, y, b: QtWidgets.QApplication.sendEvent(cv, QtGui.QMouseEvent(ty, QtCore.QPointF(x, y), QtCore.QPointF(cv.mapToGlobal(QtCore.QPoint(x, int(y)))), QtCore.Qt.MouseButton.LeftButton, b, M.NoModifier))  # noqa: E731
            send(Ty.MouseMove, y0, QtCore.Qt.MouseButton.NoButton)
            hover = cv.cursor().shape()
            send(Ty.MouseButtonPress, y0, QtCore.Qt.MouseButton.LeftButton)
            if double:
                send(Ty.MouseButtonDblClick, y0, QtCore.Qt.MouseButton.LeftButton)
            else:
                send(Ty.MouseMove, y1, QtCore.Qt.MouseButton.LeftButton)
            send(Ty.MouseButtonRelease, y1, QtCore.Qt.MouseButton.NoButton)
            settle(0.3)
            return hover
        th, rh, k = mod.TIME_H, mod.RULER_H, mod.TEXT_K
        hover = vdrag(th - 1, th + 29)
        c.expect(hover == QtCore.Qt.CursorShape.SplitVCursor, f"over the time bar's bottom edge, the up-down pointer ({hover})")
        c.expect(mod.TIME_H == th + 30 and mod.RULER_H == rh + 30, f"dragged down: the time bar taller, the Markers lane and the tracks below it ({mod.TIME_H}, {mod.RULER_H})")
        kept = e.preferences(A.RULER_HEIGHT).get(A.RULER_HEIGHT)
        c.expect(kept == round(A.USUAL_RULER + 30 / k), f"kept for every timeline, between sessions ({kept})")
        img = grabbed(cv)
        c.expect(not img.isNull(), "drawn tall")
        vdrag(mod.TIME_H - 1, 0)
        c.expect(mod.RULER_PX == A.RULER_LEAST, f"no shorter than its least ({mod.RULER_PX})")
        cv.grab()
        vdrag(mod.TIME_H - 1, mod.TIME_H - 1, double=True)
        c.expect(mod.TIME_H == th and e.preferences(A.RULER_HEIGHT).get(A.RULER_HEIGHT) is None, f"double-clicked, it goes back ({mod.TIME_H})")
        e.set_preference(A.RULER_HEIGHT, 60)
        settle(0.3)
        c.expect(mod.RULER_PX == 60, f"set in Settings (or by a script), the bar follows ({mod.RULER_PX})")
        e.set_preference(A.RULER_HEIGHT, remove=True)
        settle(0.3)
        c.expect(mod.TIME_H == th, f"the preference removed, the usual height ({mod.TIME_H})")
        run("timeline.lock_ruler")
        settle(0.3)
        c.expect(tl.ruler_locked and e.preferences(A.RULER_LOCKED).get(A.RULER_LOCKED) is True and type(tl).menu_checked(sh, "timeline.lock_ruler") is True,
                 "Lock the time bar's height: on, kept as a setting, its menu entry ticked")
        hover = vdrag(th - 1, th + 29)
        x_lock = mod.HEADER_W + 200
        c.expect(hover != QtCore.Qt.CursorShape.SplitVCursor and mod.TIME_H == th and e.preferences(A.RULER_HEIGHT).get(A.RULER_HEIGHT) is None,
                 f"locked, a drag from its bottom edge leaves its height ({mod.TIME_H}), no up-down pointer")
        c.expect(abs(tl.playhead_flicks() - cv.flicks_at(x_lock)) <= tl.frame_flicks(), "and moves the playhead there, as a press anywhere on the bar")
        e.set_preference(A.RULER_HEIGHT, 60)
        settle(0.3)
        c.expect(mod.RULER_PX == 60, "locked, its height is still set in Settings")
        e.set_preference(A.RULER_HEIGHT, remove=True)
        run("timeline.lock_ruler")
        settle(0.3)
        hover = vdrag(mod.TIME_H - 1, mod.TIME_H + 9)
        c.expect(not tl.ruler_locked and hover == QtCore.Qt.CursorShape.SplitVCursor and mod.TIME_H == th + 10, "unlocked, the edge drags again")
        vdrag(mod.TIME_H - 1, mod.TIME_H - 1, double=True)
        e.set_preference(A.RULER_LOCKED, remove=True)
        settle(0.3)
        cv.rename(next(t for t in tl.tracks if t["id"] == a2))
        settle(0.1)
        cv.renaming.setText("Nope")
        QtWidgets.QApplication.sendEvent(cv.renaming, QtGui.QKeyEvent(Ty.KeyPress, QtCore.Qt.Key.Key_Escape, M.NoModifier))
        settle(0.3)
        c.expect(ids().get("Music") == a2 and cv.renaming is None, f"Esc leaves it ({list(ids())}, {cv.renaming})")
        e.undo()
        settle(0.3)

        sh.answers = [None]
        run("timeline.delete_tracks", tracks=[v2])
        c.expect(ids().get("V2") == v2 and not sh.answers, "deleting V2, with clips on it, asks first; Cancel keeps it")
        run("timeline.delete_tracks", tracks=[ids()["V5"]])
        c.expect("V5" not in ids(), f"an empty track goes unasked ({list(ids())})")

        print("== track numbers")
        def labels(kind="Video"):
            return [t["label"] for t in e.timeline(seq, end=-1)["tracks"] if t["kind"] == kind]
        tk = sh.keymap.get("timeline", {})
        c.expect(tk.get("ctrl+alt+y") == "timeline.new_video_track_numbered" and tk.get("ctrl+alt+u") == "timeline.new_audio_track_numbered",
                 "Ctrl+Alt+Y and Ctrl+Alt+U make a track numbered as picked")
        run("timeline.delete_tracks", tracks=[v3])
        c.expect(labels() == ["V1", "V2", "V4"], f"deleting V3: the others keep their numbers, Titles still V4 ({labels()})")
        numbers, nxt = tl.numbers_offered("Video")
        c.expect(nxt == 5 and 3 in numbers and not {1, 2, 4} & set(numbers), f"Ctrl+Alt+Y offers the numbers not taken, the next up first ({numbers[:6]}, {nxt})")
        sh.answers = ["V3"]
        run("timeline.new_video_track_numbered")
        settle(0.3)
        c.expect(labels() == ["V1", "V2", "V3", "V4"] and "V3" in ids(), f"V3 picked: made, in its place between V2 and Titles ({labels()})")
        e.set_preference(mod.A.TRACK_NUMBERS, "close")
        run("timeline.delete_tracks", tracks=[ids()["V3"]])
        c.expect(labels() == ["V1", "V2", "V3"] and ids().get("Titles") and next(t["label"] for t in e.timeline(seq, end=-1)["tracks"] if t["name"] == "Titles") == "V3",
                 f"with Track numbers closing the gap: deleting V3 moves Titles down to V3 ({labels()})")
        numbers, nxt = tl.numbers_offered("Video")
        c.expect(numbers == [1, 2, 3, 4] and nxt == 4, f"and any number up to the next one is offered ({numbers})")
        sh.answers = ["V2"]
        run("timeline.new_video_track_numbered")
        settle(0.3)
        c.expect(labels() == ["V1", "V2", "V3", "V4"] and ids()["V3"] == v2, f"V2 picked: the old V2 moves up to make room, renamed V3 ({labels()}, {list(ids())})")
        for _ in range(4):
            e.undo()
        e.set_preference(mod.A.TRACK_NUMBERS, "keep")
        settle(0.3)
        c.expect(labels() == ["V1", "V2", "V3", "V4"] and ids().get("V3") == v3, f"undone, as it was ({labels()})")

        print("== dragging past the top")
        tl.zoom_fit()
        settle(0.3)
        was = e.timeline(seq, end=-1)["tracks"]
        count = len(was)
        version = e.project()["version"]
        top, lh = lane("V1")
        x0 = cv.x_of(400 * F)
        mouse(Ty.MouseButtonPress, x0, top + lh / 2)
        settle(0.1)
        top_video = min(t for tr, t, _ in cv.lanes() if tr["kind"] == "Video")
        for k in range(1, 11):
            mouse(Ty.MouseMove, x0, top + lh / 2 + (top_video - 6 - top - lh / 2) * k / 10)
            settle(0.03)
        settle(0.3)
        shown = [t["name"] for t in tl.tracks]
        mouse(Ty.MouseButtonRelease, x0, top_video - 6)
        settle(0.6)
        after = e.timeline(seq, end=-1)["tracks"]
        made = [t for t in after if t["id"] not in {w["id"] for w in was} and t["kind"] == "Video"]
        c.expect(len(made) == 1 and len(after) == count + 1,
                 f"past the top picture track: a new track, its linked sound staying where it is ({[t['name'] for t in after]}; shown while dragging {shown})")
        full = e.timeline(seq)["tracks"]
        c.expect(made and any(t["id"] == made[0]["id"] and t["items"] for t in full) and not next(t for t in full if t["id"] == v1)["items"],
                 "V1's item moved up onto it")
        c.expect(e.project()["version"] == version + 1, "one undo step, the track and the move")
        e.undo()
        settle(0.4)
        c.expect(len(e.timeline(seq, end=-1)["tracks"]) == count, "undone, the track is gone again")

        print("== the header's menu")
        m = QtWidgets.QMenu()
        tl.header_menu(m, next(t for t in tl.tracks if t["id"] == v1))
        texts = [x.text() for x in m.actions()] + [x.text() for sub in m.findChildren(QtWidgets.QMenu) for x in sub.actions()]
        for want in map(key_label, ("Rename…", "Mute", "Solo", "Delete this track", "New picture track\tCtrl+Y", "New sound track\tCtrl+U", "Select every track\tCtrl+A",
                                    "New picture track numbered…\tCtrl+Alt+Y", "New sound track numbered…\tCtrl+Alt+U")):
            c.expect(want in texts, f"has {want!r}")

        print("== trim cursors")
        mod = sys.modules[type(cv).__module__]
        cur = cv.cursors["out"].pixmap()
        ratio = QtGui.QGuiApplication.primaryScreen().devicePixelRatio()
        c.expect(cur.width() == round(mod.pointer_size() * ratio) and cur.devicePixelRatio() == ratio,
                 f"a trim cursor is as big as the desktop's pointer ({mod.pointer_size()} points) at the screen's ratio {ratio} ({cur.width()} px)")
        big = mod.trim_cursor("both", size=48, ratio=2.0)
        img = big.pixmap().toImage()
        dark = any(img.pixelColor(x, y).alpha() > 0 and img.pixelColor(x, y).lightness() < 60 for x in range(96) for y in range(96))
        c.expect(big.pixmap().width() == 96 and big.hotSpot() == QtCore.QPoint(24, 24) and dark,
                 f"at 48 points and 2x, 96 pixels, centered, with a dark outline ({big.pixmap().width()}, {big.hotSpot()})")

        print("== snapping")
        tl.zoom_fit()
        settle(0.3)
        cut_at = next(t for t in tl.tracks if t["id"] == v1)["items"][0]["start"]
        e.set_preference("timeline.snap", True)
        settle(0.3)
        c.expect(tl.snap_button.isChecked(), "the bar's Snap button shows snapping on")
        near = cut_at + 3 * tl.fpp
        got = tl.snap_seek(near)
        c.expect(got == cut_at and tl.flash is not None and tl.flash[0] == cut_at,
                 f"a press on the ruler 3 px from a cut puts the playhead on it, a line flashing there ({got}, {cut_at})")
        far = cut_at + 20 * tl.fpp
        c.expect(tl.snap_seek(far) == far, "20 px away, it goes where pressed")
        cv.snap_held = True
        c.expect(tl.snap_seek(near) == near, "N held: the other way")
        cv.snap_held = False
        tl.snap_button.click()
        settle(0.3)
        c.expect(e.preferences("timeline.snap").get("timeline.snap") is False and not tl.snap_button.isChecked() and tl.snap_seek(near) == near,
                 "the button turns snapping off")
        tl.snap_button.click()
        settle(0.3)
        e.seek_frame(700)
        settle(0.3)
        pt = (v1, cut_at + 2400 * F, "out")
        tl.points = {pt}
        tl.begin_trim(pt, cv.x_of(pt[1]))
        c.expect(700 * F in tl.drag["edges"], "a trim snaps to the playhead as well")
        tl.drag = None
        tl.points = set()
        tl_menu = next(a.menu() for a in sh.windows[0].menuBar().actions() if a.text() == "&Timeline")
        tl_menu.aboutToShow.emit()  # (filled as it opens)
        texts = [a.text() for a in tl_menu.actions()]
        c.expect(any(t.startswith("Snapping") and t.endswith("\tN") for t in texts), f"Snapping is in the Timeline menu with N beside it ({[t for t in texts if 'nap' in t]})")

        print("== track selections by name")
        kept = dict(tl.track_sets)
        try:
            tl.set_tracks_off({t["id"] for t in tl.tracks if t["id"] not in (v1, a1)})
            free = next(n for n in range(1, 10) if str(n) not in tl.track_sets)
            run("timeline.save_tracks", name="Dialogue")
            c.expect(tl.track_sets.get(str(free), {}).get("name") == "Dialogue" and tl.track_sets[str(free)]["tracks"] == ["V1", "A1"],
                     f"saved as Dialogue in the first free slot, {free}")
            m = QtWidgets.QMenu()
            tl.header_menu(m, next(t for t in tl.tracks if t["id"] == v1))
            texts = [x.text() for sub_ in m.findChildren(QtWidgets.QMenu) for x in sub_.actions()]
            want = key_label(f"{free}: Dialogue (V1 A1)\tCtrl+Alt+{free}")
            c.expect(want in texts, f"called up by name, its key beside it ({want!r})")
            tl.set_tracks_off(set())
            run(f"timeline.recall_tracks_{free}")
            c.expect({t["id"] for t in tl.tracks if t["id"] not in tl.tracks_off} == {v1, a1}, "and recalled")
            run("timeline.forget_tracks", slot=free)
            c.expect(str(free) not in tl.track_sets, "Delete forgets it")
        finally:
            e.set_view(1 << 48, "timeline.track_sets", kept)
            tl.set_tracks_off(set())

        print("== whole columns and auto-patching")
        TLK = sys.modules[type(tl).__module__]  # the timeline module as loaded (importing it again would register it twice)
        e.set_monitor("source")
        e.play_clip(clip)
        e.pause()
        e.set_monitor("record")
        t0 = time.time()
        while time.time() - t0 < 5 and not tl.source_names:
            settle(0.1)
            tl.load_patch()
        cols = dict(cv.column_buttons())
        c.expect({"source", "record", "lock", "mute", "solo"} <= set(cols), f"a button over each column ({sorted(cols)})")

        def click(col):
            QtTest.QTest.mouseClick(cv, QtCore.Qt.MouseButton.LeftButton, QtCore.Qt.KeyboardModifier.NoModifier, cols[col].center().toPoint())
            settle(0.4)
        all_ids = {t["id"] for t in tl.tracks}
        tl.set_tracks_off({next(iter(all_ids))})
        click("record")
        on1 = not tl.tracks_off
        click("record")
        c.expect(on1 and tl.tracks_off == all_ids, "record selectors: one off, the button turns them all on; again, all off")
        click("record")
        click("source")
        off_src = set(tl.source_off) == set(tl.source_names)
        click("source")
        c.expect(off_src and not tl.source_off, f"source tracks: all off, then all on ({tl.source_names})")
        click("mute")
        muted_all = set(e.track_monitoring(seq)["muted"]) == all_ids
        click("mute")
        c.expect(muted_all and not e.track_monitoring(seq)["muted"], "M: every track muted, then none")
        click("solo")
        solo_all = set(e.track_monitoring(seq)["soloed"]) == all_ids
        click("solo")
        c.expect(solo_all and not e.track_monitoring(seq)["soloed"], "S: every track soloed, then none")
        click("lock")
        settle(0.5)
        locked_all = all(TLK.locked(t) for t in tl.tracks)
        click("lock")
        settle(0.5)
        c.expect(locked_all and not any(TLK.locked(t) for t in tl.tracks), "the lock: every track locked, then unlocked")

        had_auto = e.preferences(TLK.AUTO_PATCH).get(TLK.AUTO_PATCH)
        try:
            vids = [t["id"] for t in sorted((t for t in tl.tracks if t["kind"] == "Video"), key=lambda t: t["number"])]
            auds = [t["id"] for t in sorted((t for t in tl.tracks if t["kind"] == "Audio"), key=lambda t: t["number"])]
            # Only the upper tracks chosen: V2 and up, A2 and up.
            tl.set_tracks_off({vids[0], auds[0]})
            run("timeline.auto_patching")
            settle(0.6)
            tl.load_patch()
            src_v = [n for n in tl.source_names if n.startswith("V")]
            src_a = [n for n in tl.source_names if n.startswith("A")]

            def want(vt, at):
                w = {}
                for srcs, dests in ((src_v, vt), (src_a, at)):
                    for i, n in enumerate(srcs):
                        w[n] = dests[i] if i < len(dests) else 0
                return w
            w1 = want(vids[1:], auds[1:])
            c.expect(tl.auto_patching and tl.patch == w1, f"on: the source's tracks to the lowest chosen record tracks, the rest to nothing ({tl.patch} {w1})")
            e.set_property(vids[1], TLK.LOCKED, True)
            settle(0.8)
            w2 = want(vids[2:], auds[1:])
            c.expect(tl.patch == w2, f"the lowest one locked: the source's picture moves past it ({tl.patch} {w2})")
            e.set_property(vids[1], TLK.LOCKED, remove=True)
            settle(0.8)
            tl.set_tracks_off({vids[0], vids[1], auds[0]})
            settle(0.3)
            w3 = want(vids[2:], auds[1:])
            c.expect(tl.patch == w3, f"its selector turned off: the same ({tl.patch})")
            # By hand: stands until something it follows changes.
            if src_v and len(vids) > 3:
                lane = next(t for t in tl.tracks if t["id"] == vids[3])
                tl.patch_to(src_v[0], lane)
                settle(0.3)
                tl.load_patch()
                held = tl.patch.get(src_v[0]) == vids[3]
                tl.set_tracks_off({vids[0], auds[0]})
                settle(0.3)
                c.expect(held and tl.patch == w1, f"a patch dragged by hand stands until a selector changes, then it follows again ({tl.patch})")
        finally:
            if had_auto is None:
                e.set_preference(TLK.AUTO_PATCH, remove=True)
            else:
                e.set_preference(TLK.AUTO_PATCH, had_auto)
            tl.set_tracks_off(set())
    finally:
        if sh is not None:
            sh.quit()
        try:
            e.pause()
        except Exception:  # noqa: BLE001
            pass
        prefs_back.put_back()
        e.close_project()
    print(f"Tracks check: {'PASS' if not c.failures else 'FAIL'}")
    sys.exit(1 if c.failures else 0)


if __name__ == "__main__":
    main()
