"""Three-point edits: every combination of marks, by Avid's rules.

    .venv/bin/python python/three_point_check.py --dir /tmp/threepoint

- The engine's edit by the marks (EditByMarks) for all sixteen combinations of source in
  and out and record in and out (each set or not), the playheads standing in for an in:
  where the source starts, how long, where it lands, or refused when nothing gives a
  length. With all four, the source out is not used; a source out with both record
  marks backtimes the source to end at its out (the case that was wrong). The same
  with edits that have no out set to run to the source's end.
- In the shell, that case through B (overwrite): the source's last frame in is the
  frame before its out, landing on the record in to out.
- The source monitor's waveform, when shown, takes a press on it: dragged it slides under
  the playhead (left goes on), a click brings that moment to the playhead; hidden, the
  picture there drags the clip.
- Dragging the source monitor's picture starts a drag of its clip. Over the timeline's
  V2 at 800 the engine's drag shows its marked piece as a ghost as long as it is, by
  overwrite (the default; V1 unchanged), by insert with Ctrl (V1 makes room); dragged
  out, nothing changed. Dropped there, the marked clip is cut in on V2, the track under
  the pointer, one undo step; with both record marks set it still lands where it is let
  go (the marks are the keys'; drop_tracks_check has locks and selectors).
- A sync point overwrite ("sync"): the source playhead's frame lands on the record
  playhead's; each end is the record mark, else the source mark carried across, else the
  edit on that side of the record playhead; a source too short fills as far as it goes
  and says so; marks it can't reach are refused. From the Edit menu too.
- PlayLoop with `once` plays a range one time and holds on its end.
- Go to previous and next edit pass a cut on a track whose selector is off, and stop at
  it with Edits on every track on.
- The playhead dragged past either edge of the tracks: the timeline scrolls after it for
  as long as it is held there, and stops when it comes back in or is let go.
"""

import argparse
import itertools
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
from check_media import grabbed  # noqa: E402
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
    from editbrain_shell import actions as A
    from editbrain_shell.__main__ import dark
    from editbrain_shell.shell import Shell

    c = Check()
    e = Engine(a.socket)
    saved = e.preferences("shell.") | e.preferences("timeline.")
    sh = None
    try:
        seq, clip = cut(e, a.dir)
        print("== every combination")
        # Marks in frames: source in 100, out 150; record in 1000, out 1040; playheads
        # source 120, record 2000.
        SI, SO, RI, RO, SP, RP = 100, 150, 1000, 1040, 120, 2000
        want = {
            # (si set, so set, ri set, ro set): (source in, length, record in) or None (refused)
            (0, 0, 0, 0): None, (1, 0, 0, 0): None, (0, 0, 1, 0): None, (0, 0, 0, 1): None, (1, 0, 1, 0): None,
            (1, 0, 0, 1): None,
            (0, 1, 0, 0): (SP, SO - SP, RP),  # source playhead to its out, at the record playhead
            (1, 1, 0, 0): (SI, SO - SI, RP),
            (0, 1, 1, 0): (SP, SO - SP, RI),
            (0, 1, 0, 1): (SP, SO - SP, RO - (SO - SP)),
            (1, 1, 1, 0): (SI, SO - SI, RI),
            (1, 1, 0, 1): (SI, SO - SI, RO - (SO - SI)),  # backtimed on the record
            (0, 0, 1, 1): (SP, RO - RI, RI),
            (1, 0, 1, 1): (SI, RO - RI, RI),
            (0, 1, 1, 1): (SO - (RO - RI), RO - RI, RI),  # backtimed on the source: ends at its out
            (1, 1, 1, 1): (SI, RO - RI, RI),  # all four: the record marks give the length
        }
        e.set_monitor("source")
        e.play_clip(clip)
        e.pause()
        e.set_monitor("record")
        e.play_sequence(seq)
        e.pause()

        def edit(flags):
            """An overwrite by the engine with these marks set, taken back: (source in,
            length, record in) in frames, or why it was refused."""
            (si, so), (ri, ro) = [(v * F if f else None for v, f in zip(pair, fl)) for pair, fl in (((SI, SO), flags[:2]), ((RI, RO), flags[2:]))]
            e.set_marks(clip, mark_in=si, mark_out=so, clear_in=si is None, clear_out=so is None)
            e.set_marks(seq, mark_in=ri, mark_out=ro, clear_in=ri is None, clear_out=ro is None)
            e.set_monitor("source")
            e.seek_frame(SP)
            e.set_monitor("record")
            e.seek_frame(RP)
            try:
                r = e.edit_by_marks("overwrite")
            except Exception as err:  # noqa: BLE001
                return f"refused: {err}"
            e.undo()
            return tuple(r[k] // F for k in ("source_in", "dur", "at"))

        for flags in itertools.product((0, 1), repeat=4):
            got = edit(flags)
            expected = want[flags]
            named = " ".join(n for n, f in zip(("source in", "source out", "record in", "record out"), flags) if f) or "no marks"
            c.expect(got == expected if expected else isinstance(got, str), f"{named}: {got}")
        print("== no out marked, set to cut in to the source's end (Settings ▸ Editing ▸ Edits with no out)")
        END = e.clips([clip])[0]["length"] // F  # the source's end
        played = dict(want)
        played.update({
            (0, 0, 0, 0): (SP, END - SP, RP), (1, 0, 0, 0): (SI, END - SI, RP), (0, 0, 1, 0): (SP, END - SP, RI),
            (0, 0, 0, 1): "refused: backtimed to before the start of the sequence", (1, 0, 1, 0): (SI, END - SI, RI),
            (1, 0, 0, 1): "refused: backtimed to before the start of the sequence",
        })
        e.set_preference("shell.unmarked_edit", "playhead")
        for flags in itertools.product((0, 1), repeat=4):
            got = edit(flags)
            named = " ".join(n for n, f in zip(("source in", "source out", "record in", "record out"), flags) if f) or "no marks"
            c.expect(got == played[flags] if played[flags] else isinstance(got, str), f"{named}: {got}")
        e.set_preference("shell.unmarked_edit", remove=True)
        e.set_marks(clip, mark_out=10 * F, clear_in=True)
        e.set_marks(seq, mark_in=100 * F, mark_out=140 * F)
        e.set_monitor("source")
        e.seek_frame(0)
        try:
            e.edit_by_marks("overwrite")
            c.expect(False, "backtimed past the clip's start: refused")
        except Exception as err:  # noqa: BLE001
            c.expect("before the start of the clip" in str(err), f"backtimed past the clip's start: refused ({err})")
        e.set_marks(clip, clear_in=True, clear_out=True)
        e.set_marks(seq, clear_in=True, clear_out=True)

        print("== sync point overwrite: the source playhead's frame on the record playhead's")
        e.edit_source("overwrite", seq, clip, ["V1", "A1"], 700 * F, 40 * F, 1990 * F)  # a piece from 1990 to 2030: an edit either side of 2000

        def sync(src, rec, sp=SP, rp=RP):
            """A sync point overwrite with these marks (frames, None not set) and playheads,
            taken back: (source in, length, record in, short), or why it was refused."""
            (si, so), (ri, ro) = [tuple(None if v is None else v * F for v in pair) for pair in (src, rec)]
            e.set_marks(clip, mark_in=si, mark_out=so, clear_in=si is None, clear_out=so is None)
            e.set_marks(seq, mark_in=ri, mark_out=ro, clear_in=ri is None, clear_out=ro is None)
            e.set_monitor("source")
            e.seek_frame(sp)
            e.set_monitor("record")
            e.seek_frame(rp)
            try:
                r = e.edit_by_marks("sync")
            except Exception as err:  # noqa: BLE001
                return f"refused: {err}"
            v1 = next(t for t in e.timeline(seq)["tracks"] if t["name"] == "V1")
            landed = any(i["start"] == r["at"] and i["dur"] == r["dur"] and i["source_in"] == r["source_in"] for i in v1["items"])
            label = e.project()["undo"]
            e.undo()
            return (r["source_in"] // F, r["dur"] // F, r["at"] // F, r["short"]) + (() if landed and "Sync point" in str(label) else (f"not as said on V1, or its step is {label!r}",))

        for named, got, want_ in (
                ("no marks: the edits either side of the record playhead", sync((None, None), (None, None)), (110, 40, 1990, False)),
                ("source marks, carried across", sync((SI, SO), (None, None)), (SI, SO - SI, RP - (SP - SI), False)),
                ("record marks win over the source's", sync((SI, SO), (1995, 2007)), (SP - 5, 12, 1995, False)),
                ("a record in and a source out", sync((None, SO), (1995, None)), (SP - 5, SO - SP + 5, 1995, False)),
                ("the source short of the in: as far as it goes, said short", sync((None, None), (None, None), sp=3), (0, 33, 1997, True))):
            c.expect(got == want_, f"{named}: {got} (want {want_})")
        got = sync((None, None), (0, 10), sp=3)
        c.expect(isinstance(got, str) and "does not reach" in got, f"marks the source can't reach with the playheads lined up: {got}")
        e.set_marks(clip, clear_in=True, clear_out=True)
        e.set_marks(seq, clear_in=True, clear_out=True)
        e.undo()  # the piece

        print("== a range played once, held at its end")
        e.set_monitor("source")
        e.play_once(10, 40)
        t0 = time.time()
        moved = False
        while time.time() - t0 < 6:
            st = e.status()
            moved = moved or (st.motion_num != 0 and 10 <= st.frame < 40)
            if moved and st.motion_num == 0:
                break
            time.sleep(0.02)
        st = e.status()
        c.expect(moved and st.motion_num == 0 and st.frame == 40, f"frames 10 to 40 of the source played once: stopped on 40 (moved {moved}, frame {st.frame}, motion {st.motion_num})")
        time.sleep(0.3)
        c.expect(e.status().frame == 40 and e.status().motion_num == 0, "and stays there")
        e.set_monitor("record")
        app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
        dark(app)

        def settle(secs=0.3):
            t0 = time.perf_counter()
            while time.perf_counter() - t0 < secs:
                app.processEvents()
                time.sleep(0.005)

        print("== in the shell")
        e.set_preference(LAYOUT, L.default())
        e.set_monitor("source")
        e.play_clip(clip)
        e.pause()
        e.seek_frame(10)
        e.set_marks(clip, mark_out=200 * F, clear_in=True)
        e.set_monitor("record")
        e.play_sequence(seq)
        e.pause()
        e.set_marks(seq, mark_in=500 * F, mark_out=548 * F)
        sh = Shell(e)
        settle(1.5)
        A.run(A.Context(sh, sh.focused_panel()), "editbrain.overwrite")
        settle(0.5)
        v1 = next(t for t in e.timeline(seq)["tracks"] if t["name"] == "V1")
        it = next((i for i in v1["items"] if i["start"] == 500 * F), None)
        c.expect(it is not None and it["dur"] == 48 * F and it["source_in"] == 152 * F,
                 f"a source out and both record marks: B backtimes the source to end at its out "
                 f"({it and (it['start'] // F, it['dur'] // F, it['source_in'] // F)}, want (500, 48, 152))")

        print("== sync point overwrite from the Edit menu")
        e.undo()
        e.set_marks(clip, clear_in=True, clear_out=True)
        e.set_marks(seq, mark_in=1000 * F, mark_out=1010 * F)
        e.set_monitor("source")
        e.seek_frame(SP)
        e.set_monitor("record")
        e.seek_frame(1004)
        settle(0.3)
        names = {q.data() for m in sh.windows[0].menuBar().findChildren(QtWidgets.QMenu) for q in m.actions()}
        c.expect("editbrain.sync_point_overwrite" in names and "editbrain.edits_every_track" in names, "Edit has Sync point overwrite; Mark ▸ Go to has Edits on every track")
        A.run(A.Context(sh, sh.focused_panel()), "editbrain.sync_point_overwrite")
        settle(0.5)
        v1 = next(t for t in e.timeline(seq)["tracks"] if t["name"] == "V1")
        it = next((i for i in v1["items"] if i["start"] == 1000 * F), None)
        c.expect(it is not None and it["dur"] == 10 * F and it["source_in"] == (SP - 4) * F,
                 f"the command: source frame {SP} on record frame 1004, the record marks its ends ({it and (it['start'] // F, it['dur'] // F, it['source_in'] // F)}, want (1000, 10, {SP - 4}))")

        print("== previous and next edit on every track")
        # V1 and A1 are cut at 1000 and 1010 now; A1's selector off, with a cut of its own at 1500.
        a1 = next(t["id"] for t in e.timeline(seq)["tracks"] if t["name"] == "A1")
        e.edit_source("overwrite", seq, clip, ["A1"], 50 * F, 20 * F, 1500 * F)
        e.set_view(seq, "timeline.tracks_off", [a1])
        e.set_preference("timeline.edits_every_track", remove=True)
        e.seek_frame(1100)
        settle(0.3)

        def go(name):
            A.run(A.Context(sh, sh.focused_panel()), name)
            settle(0.4)
            return sh.monitor_states["record"].frame

        e.seek_frame(1600)
        settle(0.3)
        c.expect(go("editbrain.previous_edit") == 1010, f"off: A passes the cuts on the track whose selector is off ({sh.monitor_states['record'].frame}, want 1010)")
        e.seek_frame(1100)
        settle(0.3)
        A.run(A.Context(sh, sh.focused_panel()), "editbrain.edits_every_track")
        c.expect(e.preferences("timeline.edits_every_track").get("timeline.edits_every_track") is True, "the command turns it on, kept as a preference")
        c.expect(go("editbrain.next_edit") == 1500 and go("editbrain.next_edit") == 1520, f"on: S stops at that track's cuts too ({sh.monitor_states['record'].frame})")
        c.expect(go("editbrain.previous_edit") == 1500 and go("editbrain.previous_edit") == 1010, f"and A ({sh.monitor_states['record'].frame})")
        A.run(A.Context(sh, sh.focused_panel()), "editbrain.edits_every_track")
        c.expect(e.preferences("timeline.edits_every_track").get("timeline.edits_every_track") is False, "and off again")
        e.set_preference("timeline.edits_every_track", remove=True)  # unset, as it was
        e.set_view(seq, "timeline.tracks_off", [])
        e.undo()  # A1's piece
        e.undo()  # the sync point overwrite
        e.set_marks(seq, clear_in=True, clear_out=True)

        print("== the playhead dragged past an edge of the tracks: the timeline scrolls after it")
        tl0 = sh.widgets["timeline"].instance
        cv0 = tl0.canvas
        tl0.set_zoom(tl0.fpp / 6)
        settle(0.3)
        tl0.scroll_by(1200 * F - tl0.left)
        settle(0.2)
        left0 = tl0.left
        Ty0, B0, Mo0 = QtCore.QEvent.Type, QtCore.Qt.MouseButton, QtCore.Qt.KeyboardModifier

        def mouse_at(kind, x, y=6, held=B0.LeftButton):
            pos = QtCore.QPointF(x, y)
            QtWidgets.QApplication.sendEvent(cv0, QtGui.QMouseEvent(kind, pos, QtCore.QPointF(cv0.mapToGlobal(pos.toPoint())), B0.LeftButton, held, Mo0.NoModifier))

        mid = (cv0.header_w() + cv0.width()) / 2
        mouse_at(Ty0.MouseButtonPress, mid)
        mouse_at(Ty0.MouseMove, cv0.header_w() - 40)
        settle(0.6)
        c.expect(left0 > 0 and tl0.left < left0 - 20 * tl0.fpp, f"held past the left edge: the view has gone earlier ({left0 // F} to {tl0.left // F})")
        # Still held, the view steps on: the playhead the engine last said may be one step
        # behind the view's edge, a step being 40 pixels past at the shell's gain.
        TLK = sys.modules[type(tl0).__module__]  # the timeline as loaded, its constants
        step = max(40 * TLK.EDGE_SCROLL_GAIN, TLK.EDGE_SCROLL_LEAST) * tl0.fpp / F
        c.expect(abs(sh.monitor_states["record"].frame - round(tl0.left / F)) <= step + 1,
                 f"the playhead at the edge with it ({sh.monitor_states['record'].frame}, the left edge {tl0.left // F}, a step {step:.1f} frames)")
        mouse_at(Ty0.MouseMove, mid)
        settle(0.2)
        left1 = tl0.left
        settle(0.3)
        c.expect(tl0.left == left1, "back inside: it stops")
        mouse_at(Ty0.MouseMove, cv0.width() + 40)
        settle(0.6)
        c.expect(tl0.left > left1 + 20 * tl0.fpp, f"held past the right edge: the view has gone later ({left1 // F} to {tl0.left // F})")
        mouse_at(Ty0.MouseButtonRelease, cv0.width() + 40, held=B0.NoButton)
        left2 = tl0.left
        settle(0.3)
        c.expect(tl0.left == left2 and not cv0.edge_timer.isActive(), "let go: it stops")
        tl0.zoom_fit()
        settle(0.3)

        print("== dragged from the source monitor")
        SOURCE_MIME = "application/x-editbrain-source"  # the monitor panel's (imported again it would register twice)
        mouse = sh.widgets["source"].instance.mouse
        started = []
        mouse.start_drag = lambda obj, c_: started.append(c_)
        pic = sh.widgets["source"].instance.body.picture
        Ty, B, Mo = QtCore.QEvent.Type, QtCore.Qt.MouseButton, QtCore.Qt.KeyboardModifier
        for kind, x in ((Ty.MouseButtonPress, 50), (Ty.MouseMove, 80)):
            pos = QtCore.QPointF(x, 50)
            QtWidgets.QApplication.sendEvent(pic, QtGui.QMouseEvent(kind, pos, QtCore.QPointF(pic.mapToGlobal(pos.toPoint())), B.LeftButton, B.LeftButton, Mo.NoModifier))
        settle(0.1)
        c.expect(started == [clip], f"dragging the source's picture drags its clip ({started})")

        print("== the source's waveform, dragged and clicked")
        from editbrain_shell import waves as WV
        e.set_monitor("source")
        e.set_monitor_waveform("source", on=True, seconds=4, height=0.3)
        e.seek_frame(200)
        settle(0.3)
        st = sh.monitor_states["source"]
        m = next(m for m in e.status().monitors if m.monitor == 2)
        left, top, wide, high = WV.band((pic.width(), pic.height()), (m.canvas_width, m.canvas_height), 0.3)
        y, mid = top + high / 2, left + wide / 2

        def wave_mouse(kind, x, held=B.LeftButton):
            pos = QtCore.QPointF(x, y)
            QtWidgets.QApplication.sendEvent(pic, QtGui.QMouseEvent(kind, pos, QtCore.QPointF(pic.mapToGlobal(pos.toPoint())), B.LeftButton, held, Mo.NoModifier))

        fps = st.rate[0] / st.rate[1]
        wave_mouse(Ty.MouseButtonPress, mid)
        wave_mouse(Ty.MouseMove, mid - wide / 4)
        settle(0.3)
        want = 200 + round(0.25 * 4 * fps)
        c.expect(st.frame == want and started == [clip], f"dragged a quarter of its width left, it goes a quarter of its 4 s on, and the clip is not dragged ({st.frame}, want {want}; {started})")
        wave_mouse(Ty.MouseMove, mid + wide / 8)
        settle(0.3)
        want = 200 - round(0.125 * 4 * fps)
        c.expect(st.frame == want, f"dragged right past where it was pressed, it goes back ({st.frame}, want {want})")
        wave_mouse(Ty.MouseButtonRelease, mid + wide / 8, held=B.NoButton)
        at = st.frame
        wave_mouse(Ty.MouseButtonPress, mid + wide / 4)
        wave_mouse(Ty.MouseButtonRelease, mid + wide / 4, held=B.NoButton)
        settle(0.3)
        want = at + round(0.25 * 4 * fps)
        c.expect(st.frame == want, f"a click a quarter right of the playhead brings that moment to it ({st.frame}, want {want})")
        e.set_monitor_waveform("source", on=False)
        at = st.frame
        wave_mouse(Ty.MouseButtonPress, mid)
        wave_mouse(Ty.MouseMove, mid - 60)
        wave_mouse(Ty.MouseButtonRelease, mid - 60, held=B.NoButton)
        settle(0.2)
        c.expect(st.frame == at and started == [clip, clip], f"with the waveform hidden the same drag drags the clip ({st.frame}, {started})")
        e.set_marks(clip, mark_in=300 * F, mark_out=324 * F)
        v2 = e.add_track(seq, "video", "V2")
        settle(0.5)
        tl = sh.widgets["timeline"].instance
        tl.zoom_fit()
        settle(0.3)
        cv = tl.canvas

        def drop(at_frame, onto):
            top, lh = next((t_, h_) for tr, t_, h_ in cv.lanes() if tr["id"] == onto)
            md = QtCore.QMimeData()
            md.setData(SOURCE_MIME, str(clip).encode())
            pos = QtCore.QPointF(cv.x_of(at_frame * F), top + lh / 2)
            for kind in (Ty.DragEnter, Ty.Drop):
                ev = (QtGui.QDragEnterEvent(pos.toPoint(), QtCore.Qt.DropAction.CopyAction, md, B.LeftButton, Mo.NoModifier) if kind == Ty.DragEnter
                      else QtGui.QDropEvent(pos, QtCore.Qt.DropAction.CopyAction, md, B.LeftButton, Mo.NoModifier))
                QtWidgets.QApplication.sendEvent(cv, ev)
            settle(0.5)

        print("== the drop previewed, as it would land")
        def hover(at_frame, onto, mods=Mo.NoModifier, leave=False):
            top, lh = next((t_, h_) for tr, t_, h_ in cv.lanes() if tr["id"] == onto)
            md = QtCore.QMimeData()
            md.setData(SOURCE_MIME, str(clip).encode())
            pos = QtCore.QPointF(cv.x_of(at_frame * F), top + lh / 2)
            QtWidgets.QApplication.sendEvent(cv, QtGui.QDragEnterEvent(pos.toPoint(), QtCore.Qt.DropAction.CopyAction, md, B.LeftButton, mods))
            QtWidgets.QApplication.sendEvent(cv, QtGui.QDragMoveEvent(pos.toPoint(), QtCore.Qt.DropAction.CopyAction, md, B.LeftButton, mods))
            settle(0.3)
            if leave:
                QtWidgets.QApplication.sendEvent(cv, QtGui.QDragLeaveEvent())
                settle(0.2)

        def shown_on(track):
            return [(i["start"], i["dur"], bool(i.get("ghost"))) for t in tl.tracks if t["id"] == track for i in t["items"]]

        before, version0 = e.timeline(seq), e.project()["version"]
        v1 = next(t["id"] for t in tl.tracks if t["name"] == "V1")
        was_v1 = [(s_, d_) for s_, d_, _ in shown_on(v1)]
        hover(800, v2)
        p = (tl.drag or {}).get("result") or {}
        c.expect(p.get("valid") and p.get("mode") == "overwrite" and p.get("dur") == 24 * F, f"dragged over V2 at 800: the marked 24 frames, by overwrite (the default) ({p.get('mode')}, {p.get('reason')!r})")
        ghost = [x for x in shown_on(v2) if x[2]]
        c.expect(ghost and abs(ghost[0][0] // F - 800) <= 2 and ghost[0][1] == 24 * F, f"its ghost on V2 where it would land, as long as it is ({[(g[0] // F, g[1] // F) for g in ghost]})")
        c.expect([(s_, d_) for s_, d_, _ in shown_on(v1)] == was_v1, "by overwrite, V1 stays as it is")
        c.expect(not cv.grab().isNull(), "the preview draws")
        c.expect(e.project()["version"] == version0, "nothing kept in the sequence while dragging (only previewed)")
        hover(800, v2, Mo.ControlModifier)
        p = (tl.drag or {}).get("result") or {}
        at = p.get("at") or 800 * F
        after = [s_ for s_, d_ in was_v1 if s_ >= at]
        now_v1 = [s_ for s_, d_, _ in shown_on(v1)]
        c.expect(p.get("mode") == "insert" and all(s_ + 24 * F in now_v1 for s_ in after), f"Ctrl: by insert, V1 (sync-locked) makes room: what follows moves 24 frames later ({p.get('mode')})")
        img = grabbed(cv)
        x_head = round(cv.x_of(at))
        top2, lh2 = next((t_, h_) for tr, t_, h_ in cv.lanes() if tr["id"] == v2)
        c.expect(not img.isNull() and img.pixelColor(x_head, round(top2 + lh2 / 2)).isValid(), "the drag's line, badge, arrows and tip draw")
        hover(800, v2, leave=True)  # the lock set with no drag under way (a drag's preview would take it in)
        e.set_property(v2, "editbrain.locked", True)
        hover(800, v2)
        p = (tl.drag or {}).get("result") or {}
        c.expect(not p.get("valid") and "V2 is locked" in (p.get("reason") or "") and not cv.grab().isNull(),
                 f"over a locked V2: it can't go, the reason given (drawn beside the pointer, where it would go outlined) ({p.get('reason')!r})")
        hover(800, v2, leave=True)
        e.set_property(v2, "editbrain.locked", remove=True)
        c.expect(tl.drag is None and e.timeline(seq) == before, "dragged out: no preview, all as it was")

        version = e.project()["version"]
        drop(800, v2)
        on_v2 = [(i["start"] // F, i["dur"] // F, i["source_in"] // F) for t in e.timeline(seq)["tracks"] if t["id"] == v2 for i in t["items"]]
        c.expect(on_v2 and abs(on_v2[0][0] - 800) <= 2 and on_v2[0][1:] == (24, 300),
                 f"dropped on V2 at 800, the marked clip is cut in there, its picture onto V2, the track under the mouse ({on_v2})")
        c.expect(e.project()["version"] == version + 1, "one undo step")
        e.undo()
        e.set_marks(seq, mark_in=1000 * F, mark_out=1012 * F)
        drop(800, v2)
        on_v2 = [(i["start"] // F, i["dur"] // F, i["source_in"] // F) for t in e.timeline(seq)["tracks"] if t["id"] == v2 for i in t["items"]]
        c.expect(on_v2 and abs(on_v2[0][0] - 800) <= 2 and on_v2[0][1] == 24, f"with both record marks set, a drop still lands where it is let go (the marks are the keys') ({on_v2})")
        e.undo()
        e.set_marks(seq, clear_in=True, clear_out=True)
        # From a bin: the same drag, the clip's marked part, two of it end to end.
        top, lh = next((t_, h_) for tr, t_, h_ in cv.lanes() if tr["id"] == v2)
        md = QtCore.QMimeData()
        md.setData("application/x-editbrain-objects", json.dumps([clip, clip]).encode())
        pos = QtCore.QPointF(cv.x_of(900 * F), top + lh / 2)
        QtWidgets.QApplication.sendEvent(cv, QtGui.QDragEnterEvent(pos.toPoint(), QtCore.Qt.DropAction.CopyAction, md, B.LeftButton, Mo.NoModifier))
        settle(0.3)
        QtWidgets.QApplication.sendEvent(cv, QtGui.QDropEvent(pos, QtCore.Qt.DropAction.CopyAction, md, B.LeftButton, Mo.NoModifier))
        settle(0.5)
        on_v2 = [(i["start"] // F, i["dur"] // F, i["source_in"] // F) for t in e.timeline(seq)["tracks"] if t["id"] == v2 for i in t["items"]]
        c.expect(len(on_v2) == 2 and abs(on_v2[0][0] - 900) <= 2 and on_v2[0][1:] == (24, 300) and on_v2[1][0] == on_v2[0][0] + 24,
                 f"two clips dragged from a bin onto V2 at 900: their marked parts end to end, where they were let go ({on_v2})")
    finally:
        if sh is not None:
            sh.quit()
        for k, v in saved.items():
            e.set_preference(k, v)
        e.close_project()
    print(f"Three-point check: {'PASS' if not c.failures else 'FAIL'}")
    sys.exit(1 if c.failures else 0)


if __name__ == "__main__":
    main()
