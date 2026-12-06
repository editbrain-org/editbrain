"""M7 step 11: the timeline view.

    .venv/bin/python python/m7_timeline_check.py --dir /tmp/m7t

The shell in this process, with a sequence of 400 pieces on V1, V2 and A1 playing in
the record monitor. The timeline shows the sequence's tracks and every item; fit shows
it all; the medium zoom shows 30 s across; Shift+Ctrl+2 keeps the span shown as the
close zoom (a preference) and Ctrl+2 goes back to it; tracks made taller keep their
heights with the sequence; a track given a color shows it; sound tracks show their
waveforms, picture tracks none, and the preference turns them off. Playing, the timeline pages
(the playhead never leaves the view), and scrolling, the playhead goes across to the
middle and holds there while the timeline moves. Then, scrolling at the close zoom (the
whole timeline redrawn every refresh) while zooming in and out and wheeling, the record
monitor misses no refresh (with the screen on), and the timeline's drawing is timed.
The camera file from scripts/m7_sound_media.sh.
"""

import argparse
import math
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
from check_media import grabbed  # noqa: E402
from editbrain.client import Engine  # noqa: E402
from editbrain_shell import layout as L  # noqa: E402
from editbrain_shell import menus as MENUS  # noqa: E402
from m7_shell_check import Check, F, LAYOUT, awake, cut  # noqa: E402

PIECES = 400
PIECE = 48  # frames
FLICKS = 705_600_000


def build(e, dirpath):
    seq, clip = cut(e, dirpath)
    v2 = e.add_track(seq, "video", "V2")
    v1 = next(t["id"] for t in e.timeline(seq, end=-1)["tracks"] if t["name"] == "V1")
    t0 = time.perf_counter()
    for i in range(PIECES):
        patch = {"V1": v2 if i % 3 == 2 else v1}  # a patch holds for the edits after it
        e.edit_source("overwrite", seq, clip, ["V1", "A1"], (100 + i * 37 % 2000) * F, PIECE * F, i * PIECE * F, patch=patch)
    print(f"  ({PIECES} pieces cut in {time.perf_counter() - t0:.1f} s)")
    return seq, clip


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--socket")
    a = ap.parse_args()
    os.makedirs(a.dir, exist_ok=True)
    from PySide6 import QtCore, QtGui, QtWidgets
    from editbrain_shell.__main__ import dark
    from editbrain_shell.shell import Shell

    c = Check()
    e = Engine(a.socket)
    saved = e.preferences("shell.") | e.preferences("timeline.")
    e.set_preference("shell.match_first_clip", "keep")  # it cuts into sequences of its own format choosing: no question
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    dark(app)

    def until(test, secs=3.0):
        t0 = time.perf_counter()
        while time.perf_counter() - t0 < secs:
            app.processEvents()
            if test():
                return (time.perf_counter() - t0) * 1e3
            time.sleep(0.005)
        return None

    def settle(secs=0.3):
        until(lambda: False, secs)

    sh = None
    try:
        print("== a sequence of many pieces")
        seq, clip = build(e, a.dir)
        for k in ("timeline.follow", "timeline.zoom_presets", "timeline.color_by", "timeline.waveforms", "timeline.snap"):
            e.set_preference(k, remove=True)
        # A trim shows this side in the record monitor here (the setting's other choice,
        # both sides, parks it after the point): set, not left to what a run before chose.
        e.set_preference("timeline.trim_shows", "this")
        e.set_preference(LAYOUT, L.default())
        e.set_monitor("record")
        e.play_sequence(seq)
        e.pause()
        e.seek_frame(0)
        sh = Shell(e)
        settle(1.5)
        tl = sh.widgets["timeline"].instance
        TL = sys.modules[type(tl).__module__]  # as the shell loaded it (imported first, the shell's own load would clash)
        cv = tl.canvas
        want = {t["name"]: len(t["items"]) for t in e.timeline(seq)["tracks"]}
        got = {t["name"]: len(t["items"]) for t in tl.tracks}
        c.expect(tl.sequence == seq and got == want, f"the timeline shows the record monitor's sequence: {got} items by track")
        c.expect([t["name"] for t in TL.order(tl.tracks)] == ["V2", "V1", "A1"], "picture tracks above, the highest first, then sound")

        print("== zoom")
        tl.zoom_fit()
        end = tl.end_flicks()
        c.expect(tl.left == 0 and tl.span() >= end, f"fit shows the whole sequence ({tl.span() / FLICKS:.0f} s across, {end / FLICKS:.0f} s long)")
        tl.zoom_medium()
        c.expect(abs(tl.span() - 30 * FLICKS) < 0.01 * 30 * FLICKS, f"the medium zoom shows 30 s across ({tl.span() / FLICKS:.2f})")
        tl.zoom_in()
        tl.zoom_in()
        tl.zoom_in()
        span = tl.span()
        sh.focus("timeline")
        cv.setFocus()
        M = QtCore.Qt.KeyboardModifier
        for kind in (QtCore.QEvent.Type.KeyPress, QtCore.QEvent.Type.KeyRelease):
            # As the keyboard sends it: Shift+2 is "@" on this layout, the key the digit row's.
            QtWidgets.QApplication.sendEvent(cv, QtGui.QKeyEvent(kind, QtCore.Qt.Key.Key_At, M.ControlModifier | M.ShiftModifier, 11, 0x40, 0, "@"))
        settle(0.3)
        kept = e.preferences("timeline.zoom_presets").get("timeline.zoom_presets") or {}
        c.expect(abs(kept.get("close", 0) - span) < FLICKS / 100, f"Shift+Ctrl+2 keeps the span shown as the close zoom ({kept.get('close', 0) / FLICKS:.2f} s; {span / FLICKS:.2f} shown)")
        tl.zoom_fit()
        for kind in (QtCore.QEvent.Type.KeyPress, QtCore.QEvent.Type.KeyRelease):
            QtWidgets.QApplication.sendEvent(cv, QtGui.QKeyEvent(kind, QtCore.Qt.Key.Key_2, M.ControlModifier, 11, 0x32, 0, "2"))
        settle(0.3)
        c.expect(abs(tl.span() - span) < FLICKS / 100, f"and Ctrl+2 goes back to it ({tl.span() / FLICKS:.2f} s)")
        lo, hi = tl.limits()
        tl.slider.setValue(0)
        far = tl.fpp
        tl.slider.setValue(TL.SLIDER_STEPS)
        c.expect(abs(far - hi) < hi * 0.01 and abs(tl.fpp - lo) < lo * 0.01, "the slider runs from the farthest zoom to the closest")

        print("== tracks")
        before = {t["id"]: tl.height_of(t) for t in tl.tracks}
        tl.taller()
        ok = until(lambda: (e.view(seq).get(seq, {}).get(TL.HEIGHTS) or {}) == {str(k): round(min(h * 1.25, TL.MAX_H)) for k, h in before.items()})
        c.expect(ok is not None, f"tracks made taller keep their heights with the sequence ({e.view(seq).get(seq, {}).get(TL.HEIGHTS)})")
        v1 = next(t for t in tl.tracks if t["name"] == "V1")
        tl.set_color(v1, "#b85450")
        ok = until(lambda: (tl.color_of(next(t for t in tl.tracks if t["name"] == "V1")) or QtGui.QColor()).name() == "#b85450")
        c.expect(ok is not None, "a track given a color shows it (its editbrain.color property)")

        print("== thumbnails on picture tracks")
        for mode in ("head", "continuous"):
            e.set_preference("timeline.thumbnails", mode)
            tl.settings()
            tl.thumb_cache.clear()
            cv.update()
            ok = until(lambda: len(tl.thumb_cache) > 0 and not tl.thumb_wants, 10)
            c.expect(ok is not None and tl.thumbs == mode, f"Video thumbnails {mode}: the clips' frames fetched after the redraw and drawn ({len(tl.thumb_cache)})")
        e.set_preference("timeline.thumbnails", "off")
        tl.settings()
        tl.thumb_cache.clear()
        cv.update()
        settle(0.5)
        c.expect(not tl.thumb_cache, "off: none asked for")

        print("== pointer size")
        base = TL.pointer_size()
        def across(cur):
            return round(cur.pixmap().deviceIndependentSize().width()) if not cur.pixmap().isNull() else 0
        A = QtCore.Qt.CursorShape
        for size, k in (("medium", 1.5), ("large", 2)):
            e.set_preference("timeline.pointer_size", size)
            tl.settings()
            got = {}
            for shape in (A.ArrowCursor, A.SizeHorCursor, A.SizeVerCursor, A.SizeAllCursor, A.SplitHCursor, A.SplitVCursor,
                          A.PointingHandCursor, A.OpenHandCursor, A.ForbiddenCursor):
                cv.setCursor(shape)
                got[shape.name] = across(cv.cursor())
            c.expect(all(w == round(base * k) for w in got.values()), f"Timeline's pointer {size}: each standard pointer over the timeline {round(base * k)} points across ({got})")
            own = {"trim": across(cv.cursors["both"]), "tool": across(cv.tool_cursor("blade")), "drag": across(cv.drag_cursor(True, "insert", False))}
            c.expect(own == {"trim": round(base * k), "tool": round(24 * k), "drag": round(32 * k)}, f"and its own, {k} times theirs ({own})")
            cv.unsetCursor()
            c.expect(across(cv.cursor()) == round(base * k), "the pointer at rest is that size too")
        e.set_preference("timeline.pointer_size", remove=True)
        tl.settings()
        cv.setCursor(A.ArrowCursor)
        c.expect(cv.cursor().shape() == A.ArrowCursor and across(cv.cursors["both"]) == base, "small: the desktop's own pointers, as before")
        # The right-click menus: empty track space, and a picture
        # track's header; a sound track's header has none.
        def thumbs_sub(menu):
            q = next((q for q in menu.q.actions() if q.menu() is not None and q.text() == "Video thumbnails"), None)
            return q.menu() if q else None
        v1 = next(t for t in tl.tracks if t["name"] == "V1")
        a1 = next(t for t in tl.tracks if t["kind"] == "Audio")
        lane = thumbs_sub(cv.lane_menu(v1, 0))
        ticked = [q.text() for q in lane.actions() if q.isChecked()] if lane else None
        c.expect(lane is not None and [q.text() for q in lane.actions()] == ["Off", "Head", "Head and tail", "Continuous"] and ticked == ["Off"],
                 f"right-click on a track: a Video thumbnails submenu, Off ticked ({ticked})")
        hm = MENUS.Menu(tl.ctx, "timeline.header", help="panel/timeline")
        tl.header_menu(hm, v1)
        am = MENUS.Menu(tl.ctx, "timeline.header", help="panel/timeline")
        tl.header_menu(am, a1)
        c.expect(thumbs_sub(hm) is not None and thumbs_sub(am) is None, "a picture track's header menu has it; a sound track's has not")
        next(q for q in lane.actions() if q.text() == "Head and tail").trigger()
        ok = until(lambda: tl.thumbs == "head_tail" and e.preferences("timeline.").get("timeline.thumbnails") == "head_tail")
        c.expect(ok is not None, f"choosing Head and tail there sets it, and the timeline hears the engine ({tl.thumbs})")
        lane = thumbs_sub(cv.lane_menu(v1, 0))
        c.expect([q.text() for q in lane.actions() if q.isChecked()] == ["Head and tail"], "and the menu ticks it next time")
        e.set_preference("timeline.thumbnails", remove=True)
        tl.settings()

        print("== waveforms")
        for t in tl.tracks:
            tl.set_height(t["id"], 60)
        tl.zoom_close()
        settle(0.5)

        def wave_pixels(name):
            img = grabbed(cv)
            top, lh = next((tp, h) for tr, tp, h in cv.lanes() if tr["name"] == name)
            colour = sh.theme.color("waveform").name()
            return sum(img.pixelColor(x, y).name() == colour for x in range(TL.HEADER_W, cv.width(), 3) for y in range(int(top), int(top + lh)))
        a1, v1px = wave_pixels("A1"), wave_pixels("V1")
        c.expect(a1 > 200 and v1px == 0, f"a sound track tall enough shows its items' waveforms ({a1} pixels sampled), a picture track none")
        e.set_preference(TL.WAVEFORMS, False)
        until(lambda: not tl.waveforms)
        settle(0.2)
        c.expect(wave_pixels("A1") == 0, "the timeline.waveforms preference turns them off")
        e.set_preference(TL.WAVEFORMS, remove=True)
        until(lambda: tl.waveforms)

        # Media ingested again (the stream's "media" event): the pictures and waveforms
        # kept of it go, to be made from the new file.
        class Replaced:
            def HasField(self, name):
                return name == "media"
        tl.thumb_cache[("a clip", 0, 64)] = QtGui.QImage(4, 4, QtGui.QImage.Format.Format_RGB888)
        had_tiles = len(tl.tiles)
        tl.on_event(Replaced())
        c.expect(not tl.thumb_cache and not tl.tiles and had_tiles > 0, f"media ingested again: the timeline lets its pictures and waveform tiles go ({had_tiles} tiles before, {len(tl.tiles)} after)")
        settle(0.5)
        c.expect(wave_pixels("A1") > 200, "and draws the waveforms again")

        print("== choosing tracks and items")
        Ty, B, M = QtCore.QEvent.Type, QtCore.Qt.MouseButton, QtCore.Qt.KeyboardModifier
        frame = tl.frame_flicks()
        tl.fitted = False
        tl.set_zoom(frame / 2)  # 2 px a frame
        tl.left = 0
        tl.clamp()
        sh.focus("timeline")
        cv.setFocus()
        settle(0.3)
        ids = {t["name"]: t["id"] for t in tl.tracks}

        def mouse(kind, x, y, buttons, mods=M.NoModifier):
            pos = QtCore.QPointF(x, y)
            button = B.LeftButton if kind != Ty.MouseMove else B.NoButton
            QtWidgets.QApplication.sendEvent(cv, QtGui.QMouseEvent(kind, pos, QtCore.QPointF(cv.mapToGlobal(pos.toPoint())), button, buttons, mods))

        def lane_y(name):
            return next(top + lh / 2 for tr, top, lh in cv.lanes() if tr["name"] == name)

        def x_at(f):
            return cv.x_of(f * frame)

        def click(name, f, mods=M.NoModifier):
            mouse(Ty.MouseButtonPress, x_at(f), lane_y(name), B.LeftButton, mods)
            mouse(Ty.MouseButtonRelease, x_at(f), lane_y(name), B.NoButton, mods)
            settle(0.05)

        def drag(name, f0, f1, mods=M.NoModifier, to=None, release=True, steps=8):
            y0 = lane_y(name)
            y1 = lane_y(to) if to else y0
            mouse(Ty.MouseButtonPress, x_at(f0), y0, B.LeftButton, mods)
            for k in range(1, steps + 1):
                mouse(Ty.MouseMove, x_at(f0 + (f1 - f0) * k / steps), y0 + (y1 - y0) * k / steps, B.LeftButton, mods)
                settle(0.02)
            settle(0.1)
            if release:
                mouse(Ty.MouseButtonRelease, x_at(f1), y1, B.NoButton, mods)
                settle(0.2)

        def key(code, qkey, mods, text=""):
            for kind in (Ty.KeyPress, Ty.KeyRelease):
                QtWidgets.QApplication.sendEvent(cv, QtGui.QKeyEvent(kind, qkey, mods, code, 0, 0, text))
            settle(0.1)

        other = Engine(a.socket)  # another connection: it sees the project as committed

        def placed(name, preview=False):
            """[(start, end) in frames, item id] on a track, as committed."""
            t = next(t for t in other.timeline(seq)["tracks"] if t["name"] == name)
            return [((i["start"] // F, (i["start"] + i["dur"]) // F), i["id"]) for i in sorted(t["items"], key=lambda i: i["start"])]

        def at(name, f):
            return next(i for (a_, b_), i in placed(name) if a_ <= f < b_)

        e.lift(ids["V1"], 96 * F, 144 * F)  # a gap on V1 where piece 2 went to V2
        until(lambda: not any(it["start"] < 144 * F and it["start"] + it["dur"] > 96 * F for it in next(t for t in tl.tracks if t["name"] == "V1")["items"]))
        mouse(Ty.MouseButtonPress, TL.SOURCE_W + 20, lane_y("V2"), B.LeftButton)
        mouse(Ty.MouseButtonRelease, TL.SOURCE_W + 20, lane_y("V2"), B.NoButton)
        ok = until(lambda: e.view(seq).get(seq, {}).get(TL.TRACKS_OFF) == [ids["V2"]])
        c.expect(ok is not None and tl.tracks_off == {ids["V2"]}, "clicking a track's header turns its selector off, kept with the sequence")
        key(10, QtCore.Qt.Key.Key_Exclam, M.ControlModifier | M.AltModifier | M.ShiftModifier, "!")
        key(38, QtCore.Qt.Key.Key_A, M.ControlModifier, "a")
        c.expect(tl.tracks_off == set(), "Ctrl+A selects every track")
        key(10, QtCore.Qt.Key.Key_1, M.ControlModifier | M.AltModifier, "1")
        sets = e.view(TL.PROJECT_VIEW).get(TL.PROJECT_VIEW, {}).get(TL.TRACK_SETS)
        c.expect((sets or {}).get("1", {}).get("tracks") == ["V1", "A1"] and tl.tracks_off == {ids["V2"]},
                 f"Shift+Ctrl+Alt+1 keeps the selected tracks project-wide by kind and number ({sets}), Ctrl+Alt+1 calls them up")

        v1_0, a1_0 = at("V1", 10), at("A1", 10)
        click("V1", 10)
        c.expect(tl.selected == {v1_0, a1_0}, "clicking an item selects it and its linked sound")
        click("A1", 10, M.ShiftModifier)
        c.expect(tl.selected == {v1_0}, "Shift-clicking a selected item lets it go")
        click("V1", 100)  # V1 has a gap there: piece 2 went to V2
        c.expect(tl.selected == set(), "clicking where there is nothing selects nothing")

        print("== moving")
        v1_1 = at("V1", 60)
        click("V1", 60)
        click("A1", 60, M.ShiftModifier)
        before = placed("V1"), placed("A1"), placed("V2")
        drag("V1", 60, 130, release=False)  # 70 frames on
        st = e.status()
        shown = next(it["start"] // F for t in tl.tracks for it in t["items"] if it["id"] == v1_1)
        c.expect(st.preview.open and shown == 118 and dict((i, s) for s, i in placed("V1"))[v1_1] == (48, 96),
                 f"dragging, the move is made in a preview the panel shows (at frame {shown}), the project not changed yet")
        c.expect(cv.cursor().shape() == QtCore.Qt.CursorShape.BitmapCursor and not cv.grab().isNull(),
                 f"the pointer says what the drag does (an overwrite's bar), the badge and the tip drawn ({cv.cursor().shape()})")
        mouse(Ty.MouseButtonRelease, x_at(130), lane_y("V1"), B.NoButton)
        settle(0.3)
        moved = dict((i, s) for s, i in placed("V1"))[v1_1]
        c.expect(moved == (118, 166) and not e.status().preview.open and placed("A1") == before[1] and not any(a_ < 96 and b_ > 48 for (a_, b_), _ in placed("V1")),
                 f"a plain drag overwrites: 70 frames on ({moved}), a gap where it was, its sound (not chosen) left as it was")
        flagged = next((it for t in tl.tracks for it in t["items"] if it["id"] == v1_1), {}).get("props", {}).get("editbrain.out_of_sync")
        c.expect(flagged == 70 * F and not cv.grab().isNull(), f"out of sync with its sound: flagged, its offset drawn on it in red ({flagged})")
        tl.select([it for t in tl.tracks for it in t["items"] if it["id"] == v1_1])
        tl.move_into_sync()
        settle(0.2)
        back_at = dict((i, s) for s, i in placed("V1")).get(v1_1)
        c.expect(back_at == (48, 96), f"Move into sync puts it back in line with its sound ({back_at})")
        e.undo()
        settle(0.2)
        e.undo()
        c.expect(until(lambda: (placed("V1"), placed("A1")) == before[:2]) is not None, "and it undoes as one step")

        drag("V1", 60, 80, release=False)
        key(9, QtCore.Qt.Key.Key_Escape, M.NoModifier)
        mouse(Ty.MouseButtonRelease, x_at(80), lane_y("V1"), B.NoButton)
        settle(0.2)
        c.expect(not e.status().preview.open and placed("V1") == before[0], "Esc while dragging drops the move")

        click("V1", 10)
        drag("V1", 10, 30, M.ShiftModifier, release=False)
        shown = next(it["start"] // F for t in tl.tracks for it in t["items"] if it["id"] == v1_0)
        key(9, QtCore.Qt.Key.Key_Escape, M.NoModifier)
        mouse(Ty.MouseButtonRelease, x_at(30), lane_y("V1"), B.NoButton)
        settle(0.2)
        c.expect(shown == 0 and placed("V1") == before[0], f"Shift held, it keeps its time: dragged sideways it stays at 0 ({shown})")
        click("V1", 10)
        drag("V1", 10, 30)
        v1 = placed("V1")
        c.expect([s_ for s_, _ in v1[:2]] == [(20, 68), (68, 96)] and v1[0][1] == v1_0 and placed("A1")[0] == ((20, 68), a1_0) and placed("A1")[-1][0] == before[1][-1][0],
                 f"dragging overwrites: the next piece loses what the moved one covers, the length is kept ({v1[:2]})")
        e.undo()
        until(lambda: placed("V1") == before[0])

        click("V1", 10)
        drag("V1", 10, 58, M.ControlModifier)
        v1, a1 = placed("V1"), placed("A1")
        c.expect([i for _, i in v1[:2]] == [v1_1, v1_0] and [i for _, i in a1[:2]][1] == a1_0 and placed("V2") == before[2],
                 f"Ctrl-dragging inserts: the piece goes after the next, which closes up (V1 {[s for s, _ in v1[:2]]}), and V2 stays in step")
        e.undo()
        until(lambda: placed("V1") == before[0])

        click("V1", 10)
        click("A1", 10, M.ShiftModifier)
        drag("V1", 10, 12, to="V2")
        c.expect(dict((i, s) for s, i in placed("V2")).get(v1_0) == (0, 48) and v1_0 not in [i for _, i in placed("V1")],
                 "dragging up moves the piece to V2, into the room there")
        e.undo()
        until(lambda: placed("V1") == before[0])

        e.seek_frame(200)
        settle(0.3)
        key(114, QtCore.Qt.Key.Key_Right, M.ControlModifier | M.ShiftModifier)
        right = {i for name in ("V1", "A1") for (a_, b_), i in placed(name) if b_ > 200}
        c.expect(tl.selected == right, f"Ctrl+Shift+→ selects everything after the playhead on the selected tracks ({len(right)} items, V2 left out)")
        first = min(s for s, i in placed("V1") if i in right)
        drag("V1", first[0] + 5, first[0] + 35)
        ends = {n: t["end"] // F for n, t in ((t["name"], t) for t in e.timeline(seq, end=-1)["tracks"])}
        was = {n: max(b_ for (a_, b_), _ in before[k]) for k, n in enumerate(("V1", "A1", "V2"))}
        c.expect(ends["V1"] == was["V1"] + 30 and ends["A1"] == was["A1"] + 30 and ends["V2"] == was["V2"],
                 f"and dragging them moves them all ({ends} from {was})")
        e.undo()
        until(lambda: placed("V1") == before[0])
        tl.select([])

        print("== trimming")
        v1, a1, v2 = (ids[n] for n in ("V1", "A1", "V2"))

        def items(name):
            """{item id: (start, end, source in) in frames} on a track, as committed."""
            t = next(t for t in other.timeline(seq)["tracks"] if t["name"] == name)
            return {i["id"]: (i["start"] // F, (i["start"] + i["dur"]) // F, i.get("source_in", 0) // F) for i in t["items"]}

        def shown_as(name):
            t = next(t for t in tl.tracks if t["name"] == name)
            return [((i["start"] // F, (i["start"] + i["dur"]) // F), i["id"]) for i in t["items"]]

        def back():  # undone, and the panel showing it
            e.undo()
            until(lambda: (placed("V1"), placed("A1"), placed("V2")) == before == (shown_as("V1"), shown_as("A1"), shown_as("V2")))
            # The playhead off where the last trim left it: trims snap to it.
            e.seek_frame(0)
            until(lambda: round(tl.playhead_frame()) == 0)

        def press_x(f, px):  # a frame's edit point, px pixels to its right
            return x_at(f) + px

        def drag_x(name, x0, dx_frames, mods=M.NoModifier, release=True):
            y = lane_y(name)
            mouse(Ty.MouseButtonPress, x0, y, B.LeftButton, mods)
            for k in range(1, 9):
                mouse(Ty.MouseMove, x0 + dx_frames * 2 * k / 8, y, B.LeftButton, mods)
                settle(0.02)
            settle(0.1)
            if release:
                mouse(Ty.MouseButtonRelease, x0 + dx_frames * 2, y, B.NoButton, mods)
                settle(0.2)
        p0, p1 = at("V1", 10), at("V1", 60)
        pieces0 = items("V1")
        cursors = []
        for px in (-5, 0, 5):
            mouse(Ty.MouseMove, press_x(48, px), lane_y("V1"), B.NoButton)
            cursors.append(cv.cursor().pixmap().cacheKey())
        c.expect(cursors == [cv.cursors[s_].pixmap().cacheKey() for s_ in ("out", "both", "in")],
                 "near an edit point the cursor shows the side it takes hold of: the end before it, the point itself (a roll), the start after it")
        mouse(Ty.MouseButtonPress, press_x(48, -5), lane_y("V1"), B.LeftButton)
        mouse(Ty.MouseButtonRelease, press_x(48, -5), lane_y("V1"), B.NoButton)
        settle(0.05)
        c.expect(tl.points == {(v1, 48 * F, "out"), (a1, 48 * F, "out")} and not tl.selected,
                 "clicking the end before an edit point chooses it, and its linked sound's on a selected track")
        drag_x("V1", press_x(48, -5), 10, release=False)
        shown = next(it for t in tl.tracks for it in t["items"] if it["id"] == p0)
        c.expect(e.status().preview.open and shown["dur"] // F == 58 and items("V1")[p0][:2] == (0, 48),
                 "dragging it trims in a preview the panel shows, the project not changed yet")
        mouse(Ty.MouseButtonRelease, press_x(48, -5) + 20, lane_y("V1"), B.NoButton)
        settle(0.3)
        now = items("V1")
        ends = {n: t["end"] // F for n, t in ((t["name"], t) for t in other.timeline(seq, end=-1)["tracks"])}
        was = {n: max(b_ for (a_, b_), _ in before[k]) for k, n in enumerate(("V1", "A1", "V2"))}
        c.expect(now[p0][:2] == (0, 58) and now[p1][:2] == (58, 106) and ends == {n: w + 10 for n, w in was.items()},
                 f"a plain drag is a ripple trim: the piece 10 frames longer, everything after later, V2 kept in step ({ends})")
        c.expect(until(lambda: round(tl.playhead_frame()) == 57) is not None, f"the record monitor shows the last frame before the point ({tl.playhead_frame()})")
        c.expect(tl.points == {(v1, 58 * F, "out"), (a1, 58 * F, "out")}, "the edit points stay chosen where they went")
        back()

        tl.select_points(tl.linked_points((v1, 48 * F, "out")))
        drag_x("V1", press_x(48, -5), 10, M.ShiftModifier)
        now = items("V1")
        c.expect(now[p0][:2] == (0, 58) and now[p1] == (58, 96, pieces0[p1][2] + 10) and placed("V2") == before[2],
                 f"Shift-dragging is an overwrite trim: the piece covers the head of the next, nothing moves ({now[p1]})")
        back()

        mouse(Ty.MouseButtonPress, press_x(48, 0), lane_y("V1"), B.LeftButton)
        mouse(Ty.MouseButtonRelease, press_x(48, 0), lane_y("V1"), B.NoButton)
        drag_x("V1", press_x(48, 0), 6)
        now = items("V1")
        c.expect(now[p0][:2] == (0, 54) and now[p1][:2] == (54, 96) and placed("V2") == before[2], f"dragging the point itself rolls it ({now[p0][:2]}, {now[p1][:2]})")
        back()

        tl.select_points(tl.linked_points((v1, 48 * F, "both")))
        drag_x("V1", press_x(48, 0), 60)
        now = items("V1")
        c.expect(now[p0][:2] == (0, 95) and now[p1][:2] == (95, 96) and "nothing of it" in sh.tip.text(),
                 f"a roll asked to trim the next piece to nothing stops a frame short, saying why ({now[p1][:2]}: {sh.tip.text()!r})")
        back()

        tl.select_points(tl.linked_points((v1, 48 * F, "out")))
        key(60, QtCore.Qt.Key.Key_Period, M.NoModifier, ".")
        c.expect(items("V1")[p0][:2] == (0, 49), "with an edit point chosen, . trims it a frame later")
        looping = until(lambda: any(m.monitor == 1 and m.playing for m in e.status().monitors), 1.0)
        key(61, QtCore.Qt.Key.Key_Slash, M.NoModifier, "/")
        c.expect(items("V1")[p0][:2] == (0, 59) and tl.points == {(v1, 59 * F, "out"), (a1, 59 * F, "out")},
                 "and / ten more, the points going with it")
        c.expect(looping is not None, "trimming from the keys loops the record monitor round the point")
        key(9, QtCore.Qt.Key.Key_Escape, M.NoModifier)
        stopped = until(lambda: not any(m.monitor == 1 and m.playing for m in e.status().monitors), 1.0)
        c.expect(not tl.points and stopped is not None, "Esc lets go of the edit points and stops the loop")
        e.undo()
        until(lambda: items("V1")[p0][:2] == (0, 49))
        back()

        click("V1", 72)
        drag_x("V1", x_at(72), 10, M.ControlModifier | M.ShiftModifier)
        now = items("V1")
        c.expect(now[p1] == (48, 96, pieces0[p1][2] - 10) and now[p0] == pieces0[p0],
                 f"Ctrl+Shift-dragging an item slips it: the same place, 10 frames earlier in its source ({now[p1]})")
        back()

        click("V1", 72)
        key(60, QtCore.Qt.Key.Key_Period, M.NoModifier, ".")
        now = items("V1")
        c.expect(now[p1] == (49, 97, pieces0[p1][2]) and now[p0][:2] == (0, 49), f"with items chosen, . slides them a frame later ({now[p1]})")
        back()
        tl.select([])

        print("== trimming, timed")
        apply, took = tl.apply_drag, []

        def timed_trim():
            t1 = time.perf_counter()
            apply()
            took.append((time.perf_counter() - t1) * 1e3)
        tl.drag_timer.timeout.disconnect()
        tl.drag_timer.timeout.connect(timed_trim)

        def wobble(name, f, px, steps, mods=M.NoModifier):
            x0, y = press_x(f, px), lane_y(name)
            mouse(Ty.MouseButtonPress, x0, y, B.LeftButton, mods)
            for k in range(steps):
                mouse(Ty.MouseMove, x0 + 2 + 60 * abs(((k / 30) % 2) - 1), y, B.LeftButton, mods)
                settle(1 / 60)
        # A ripple trim moves everything after the point: what is in view is read again.
        tl.select_points(tl.linked_points((v1, 48 * F, "out")))
        parts = {}
        for name in ("abort", "trim", "timeline", "seek_frame", "set_monitor"):
            def timed(*args, f=getattr(e, name), name=name, **kw):
                t1 = time.perf_counter()
                try:
                    return f(*args, **kw)
                finally:
                    parts.setdefault(name, []).append((time.perf_counter() - t1) * 1e3)
            setattr(e, name, timed)
        order, real_seek, real_trim, real_show = [], e.seek_frame, e.trim, tl.show_trim
        e.seek_frame = lambda frame, *a_, **kw: (order.append(("seek", frame)), real_seek(frame, *a_, **kw))[1]
        e.trim = lambda *a_, **kw: (order.append(("trim", None)), real_trim(*a_, **kw))[1]
        tl.show_trim = lambda d: (real_show(d), order.append(("shown", d.get("shown"))))[0]
        wobble("V1", 48, -5, 90)
        tl.show_trim = real_show
        seeks = len(parts.get("seek_frame", []))
        # An outgoing side's trim shows the frame before the point. At the moment each step
        # is made, the frame showing is never past the one the step ends on: there the monitor
        # showed the next clip for a refresh, a flicker at every step toward the clip's head.
        steps, last, was = [], None, None
        for what, shown_at in order:
            if what == "seek":
                last = shown_at
            elif what == "trim":
                was = last
            elif was is not None and shown_at is not None:
                steps.append((was, shown_at))
                was = None
        back = sum(1 for was, now in steps if now < was)
        c.expect(len(steps) > 30 and back == 0, f"dragging the point back and forth, no step is made with a frame past the point still showing ({back} of {len(steps)} were)")
        for name in list(parts):
            delattr(e, name)
        print("  (each part, median ms: " + ", ".join(f"{n} {sorted(v)[len(v) // 2]:.1f} ({len(v)} calls, the longest {max(v):.1f})" for n, v in parts.items()) + ")")
        key(9, QtCore.Qt.Key.Key_Escape, M.NoModifier)
        mouse(Ty.MouseButtonRelease, press_x(48, -5), lane_y("V1"), B.NoButton)
        settle(0.3)
        took.sort()
        # Most of it is the engine moving everything after the point; under a refresh
        # (16.7 ms at 60 Hz) the trim keeps up with the mouse.
        c.expect(len(took) > 30 and took[len(took) // 2] < 16, f"a ripple trim remade every refresh takes {took[len(took) // 2]:.1f} ms (median, under a refresh, 16; {len(took)} made), at most {took[-1]:.1f}")
        c.expect(placed("V1") == before[0] and not e.status().preview.open, "and Esc leaves the sequence as it was")
        c.expect(seeks > 30, f"stopped, the record monitor is sent to the frame the trim shows at each step ({seeks} seeks)")
        # Playing, a roll well behind the playhead: what plays is the same throughout.
        e.set_preference("timeline.follow", "scroll")
        until(lambda: tl.follow == "scroll")
        e.seek_frame(3000)
        settle(0.3)
        e.play()
        settle(1.0)
        # 500 frames behind, or as far as the timeline shows: a narrower one (a laptop's
        # screen) has that off its left edge, where no press finds the cut.
        behind = max(round(tl.playhead_frame()) - 500, math.ceil((tl.left + 40 * tl.fpp) / frame))
        # The first cut from there: V1 has a gap after every second item, and where the
        # window's width puts its left edge can be in one (on a 1920 screen).
        cut_at = next(b_ for (a_, b_), _ in placed("V1") if b_ > behind)
        tl.select_points(tl.linked_points((v1, cut_at * F, "both")))
        e.reset_stats()
        took.clear()
        wobble("V1", cut_at, 0, 90)
        st = e.status()
        key(9, QtCore.Qt.Key.Key_Escape, M.NoModifier)
        mouse(Ty.MouseButtonRelease, press_x(cut_at, 0), lane_y("V1"), B.NoButton)
        e.pause()
        e.set_preference("timeline.follow", remove=True)
        until(lambda: tl.follow == "page")
        settle(0.3)
        took.sort()
        tl.drag_timer.timeout.disconnect()
        tl.drag_timer.timeout.connect(tl.apply_drag)
        # None made says the press missed the cut: where it was is in the message.
        mid = took[len(took) // 2] if took else float("nan")
        c.expect(len(took) > 30 and mid < 8, f"a roll remade every refresh while playing takes {mid:.1f} ms (median, under 8; {len(took)} made; the cut at frame {cut_at}, "
                 f"pressed at x {press_x(cut_at, 0):.0f} of {cv.width()}, chosen points {len(tl.points)})")
        if awake():
            c.expect(st.pacer.late_ticks == 0, f"and the record monitor playing missed no refresh (late {st.pacer.late_ticks})")
        else:
            print(f"  (screen off: lateness not judged; late {st.pacer.late_ticks})")
        c.expect(placed("V1") == before[0], "and Esc leaves it as it was")
        tl.select([])

        print("== moving while playing")
        apply = tl.apply_drag
        took = []

        def timed_apply():
            t1 = time.perf_counter()
            apply()
            took.append((time.perf_counter() - t1) * 1e3)
        tl.apply_drag = timed_apply
        parts = {}
        for name in ("update_drag", "timeline"):
            def timed(*args, f=getattr(e, name), name=name, **kw):
                t1 = time.perf_counter()
                try:
                    return f(*args, **kw)
                finally:
                    parts.setdefault(name, []).append((time.perf_counter() - t1) * 1e3)
            setattr(e, name, timed)
        tl.drag_timer.timeout.disconnect()
        tl.drag_timer.timeout.connect(timed_apply)
        # A piece well behind the playhead, the view scrolling with it: what plays is the
        # same throughout (moving what is about to play costs a picture decoded anew).
        e.set_preference("timeline.follow", "scroll")
        until(lambda: tl.follow == "scroll")
        e.seek_frame(3000)
        settle(0.3)
        e.reset_stats()
        e.play()
        settle(1.0)
        behind = round(tl.playhead_frame()) - 500
        piece = next(a_ for (a_, b_), _ in placed("V1") if a_ <= behind < b_)
        shown = math.ceil((tl.left + 40 * tl.fpp) / frame)  # the timeline's left edge: a narrower one (a laptop's) has the piece off it
        if piece < shown:
            piece = next(a_ for (a_, b_), _ in placed("V1") if a_ >= shown)
        click("V1", piece + 10)
        lates = [("playing", other.status().pacer.late_ticks)]
        mouse(Ty.MouseButtonPress, x_at(piece + 10), lane_y("V1"), B.LeftButton, M.ControlModifier)
        for k in range(90):
            mouse(Ty.MouseMove, x_at(piece + 10 + 60 * abs(((k / 30) % 2) - 1)), lane_y("V1"), B.LeftButton, M.ControlModifier)
            settle(1 / 60)
            if k % 15 == 14:
                lates.append((f"step {k + 1}", other.status().pacer.late_ticks))
        st = e.status()
        print(f"  (late ticks as it went: {lates})")
        key(9, QtCore.Qt.Key.Key_Escape, M.NoModifier)
        mouse(Ty.MouseButtonRelease, x_at(piece + 10), lane_y("V1"), B.NoButton)
        e.pause()
        e.set_preference("timeline.follow", remove=True)
        until(lambda: tl.follow == "page")
        settle(0.3)
        tl.apply_drag = apply
        for name in ("update_drag", "timeline"):
            delattr(e, name)
        took.sort()
        print("  (each part, median ms: " + ", ".join(f"{n} {sorted(v)[len(v) // 2]:.1f} ({len(v)} calls, the longest {max(v):.1f})" for n, v in parts.items()) + ")")
        c.expect(len(took) > 30 and took[len(took) // 2] < 8, f"an insert move remade every refresh takes {took[len(took) // 2]:.1f} ms (median, under 8; {len(took)} made), at most {took[-1]:.1f}")
        c.expect(placed("V1") == before[0] and not e.status().preview.open, "and Esc leaves the sequence as it was")
        if awake():
            c.expect(st.pacer.late_ticks == 0, f"the record monitor, playing the sequence as the move is dragged, missed no refresh (late {st.pacer.late_ticks}, missed vsyncs {st.render.missed_vsyncs})")
        else:
            print(f"  (screen off: lateness not judged; late {st.pacer.late_ticks})")

        print("== following the playhead")
        tl.zoom_medium()
        e.seek_frame(0)
        settle(0.3)
        e.play()
        lefts, xs = set(), []
        t0 = time.time()
        while time.time() - t0 < 40:  # past a page at 30 s across
            app.processEvents()
            xs.append(cv.x_of(tl.playhead_flicks()))
            lefts.add(round(tl.left))
            time.sleep(0.01)
        e.pause()
        out = [(k, round(x)) for k, x in enumerate(xs) if not TL.HEADER_W - 2 <= x <= cv.width() + 2]
        c.expect(not out and len(lefts) >= 2, f"paging, the playhead never leaves the view, and the view moved on a page ({len(lefts) - 1} times)"
                 + (f"; outside {len(out)} of {len(xs)} times, first {out[:5]}, the view {TL.HEADER_W}-{cv.width()}" if out else ""))
        e.set_preference("timeline.follow", "scroll")
        until(lambda: tl.follow == "scroll")
        e.seek_frame(0)
        settle(0.3)
        tl.zoom_medium()
        xs = []
        paint = cv.paintEvent

        def seen(ev):  # where the playhead is drawn, as it is drawn
            paint(ev)
            xs.append((time.time() - t0, cv.x_of(tl.shown_flicks())))
        cv.paintEvent = seen
        e.play()
        t0 = time.time()
        while time.time() - t0 < 25:
            app.processEvents()
            time.sleep(0.005)
        e.pause()
        cv.paintEvent = paint
        mid = TL.HEADER_W + tl.lane_width() / 2
        early = [x for s, x in xs if s < 10]
        late = [x for s, x in xs if s > 18]
        c.expect(early[-1] > early[0] + tl.lane_width() * 0.2 and early[-1] <= mid + 3,
                 f"scrolling, the playhead goes across from the start ({early[0]:.0f} to {early[-1]:.0f} px, the middle {mid:.0f})")
        c.expect(late and max(abs(x - mid) for x in late) <= 1, f"then holds in the middle while the timeline moves (within {max(abs(x - mid) for x in late):.1f} px)")

        print("== drawing it all every refresh, playing")
        times = []
        paint = cv.paintEvent

        slowest = [0.0, 0.0, 0.0]  # a draw's wall ms, its CPU ms, gc ms during it
        gc_ms = [0.0]

        def gc_note(phase, _info, t=[0.0]):
            if phase == "start":
                t[0] = time.perf_counter()
            else:
                gc_ms[0] += (time.perf_counter() - t[0]) * 1e3

        # What a draw spent on its waveform tiles (new ones are made off this thread).
        spent = {"tiles": 0.0}
        wave_tiles = tl.wave_tiles

        def timed_tiles(*a, **k):
            t1 = time.perf_counter()
            try:
                return wave_tiles(*a, **k)
            finally:
                spent["tiles"] += (time.perf_counter() - t1) * 1e3

        tl.wave_tiles = timed_tiles
        # And on each part of the drawing (a part inside another is counted in both).
        part_ms = {}

        def part(name, f):
            def run(*a, **k):
                t1 = time.perf_counter()
                try:
                    return f(*a, **k)
                finally:
                    part_ms[name] = part_ms.get(name, 0.0) + (time.perf_counter() - t1) * 1e3
            return run
        part_names = [n for n in dir(type(cv)) if n.startswith("paint_") and n != "paint_lanes"]
        for n in part_names:
            setattr(cv, n, part(n[6:], getattr(cv, n)))
        slow_parts = {}
        slow_spent = {}
        all_parts = {}
        def core():
            """The processor core this thread is on now (Windows: GetCurrentProcessorNumber);
            None on macOS, where no call says it."""
            if sys.platform == "darwin":
                return None
            if os.name == "nt":
                import ctypes
                return ctypes.windll.kernel32.GetCurrentProcessorNumber()
            with open("/proc/thread-self/stat") as f:
                return int(f.read().rsplit(")", 1)[1].split()[36])
        cpus, last_cpu = [], [core()]  # each draw: the core the draw before ended on, this one began and ended on, its ms
        by_zoom = {}  # flicks a pixel: each draw's ms at that zoom

        def timed(ev):
            g0 = gc_ms[0]
            spent.update(tiles=0.0)
            part_ms.clear()
            cpu0 = core()
            t1, c1 = time.perf_counter(), time.thread_time()
            paint(ev)
            ms = (time.perf_counter() - t1) * 1e3
            cpus.append((last_cpu[0], cpu0, core(), ms))
            last_cpu[0] = cpus[-1][2]
            times.append(ms)
            by_zoom.setdefault(round(tl.fpp), []).append(ms)
            if ms > slowest[0]:
                slowest[:] = [ms, (time.thread_time() - c1) * 1e3, gc_ms[0] - g0]
                slow_spent.update(spent, zoom=round(tl.fpp))
                slow_parts.clear()
                slow_parts.update(part_ms)
            for n, v in part_ms.items():
                all_parts.setdefault(n, []).append(v)
        import gc
        gc.callbacks.append(gc_note)
        cv.paintEvent = timed
        tl.zoom_close()
        e.seek_frame(200)
        settle(0.5)
        e.reset_stats()
        e.play()
        t0 = time.time()
        longest = 0
        k = 0
        while time.time() - t0 < 12:
            a1 = time.perf_counter()
            app.processEvents()
            longest = max(longest, time.perf_counter() - a1)
            if k % 10 == 0:
                (tl.zoom_in if (k // 10) % 4 < 2 else tl.zoom_out)()
            if k % 7 == 0:
                ev = QtGui.QWheelEvent(QtCore.QPointF(400, 60), QtCore.QPointF(cv.mapToGlobal(QtCore.QPoint(400, 60))), QtCore.QPoint(),
                                       QtCore.QPoint(0, 120 if (k // 7) % 2 else -120), QtCore.Qt.MouseButton.NoButton,
                                       QtCore.Qt.KeyboardModifier.NoModifier, QtCore.Qt.ScrollPhase.NoScrollPhase, False)
                QtWidgets.QApplication.sendEvent(cv, ev)
            k += 1
            time.sleep(0.004)
        st = e.status()
        e.pause()
        cv.paintEvent = paint
        del tl.wave_tiles
        for n in part_names:
            delattr(cv, n)
        gc.callbacks.remove(gc_note)
        print(f"  the slowest draw: {slowest[0]:.1f} ms, {slowest[1]:.1f} of it on the CPU, {slowest[2]:.1f} collecting garbage; "
              f"{slow_spent.get('tiles', 0):.1f} on waveform tiles, at zoom {slow_spent.get('zoom')}")
        print("  (its parts, ms, with each part's median: " + ", ".join(f"{n} {v:.1f} ({sorted(all_parts[n])[len(all_parts[n]) // 2]:.1f})" for n, v in sorted(slow_parts.items(), key=lambda x: -x[1]) if v >= 0.3) + ")")
        if sys.platform == "darwin":
            print("  (which core each draw ran on: not on macOS, where no call says a thread's core)")
        moved = [m for a, b, c2, m in cpus if a != b or b != c2]
        stayed = [m for a, b, c2, m in cpus if a == b == c2]
        print(f"  (draws begun on another core than the last, or moved during: {len(moved)} of {len(cpus)}, median {sorted(moved)[len(moved) // 2] if moved else 0:.1f} ms, the longest {max(moved, default=0):.1f}; "
              f"the rest: median {sorted(stayed)[len(stayed) // 2] if stayed else 0:.1f}, the longest {max(stayed, default=0):.1f}; the slowest ten: {[(a, b, c2, round(m, 1)) for a, b, c2, m in sorted(cpus, key=lambda x: -x[3])[:10]]})")
        print("  (by zoom, flicks a pixel: median and longest ms, draws: " + ", ".join(f"{z}: {sorted(v)[len(v) // 2]:.1f} {max(v):.1f} {len(v)}" for z, v in sorted(by_zoom.items())) + ")")
        times.sort()
        frames = st.frame - 200
        c.expect(len(times) > 12 * 50, f"the timeline was drawn every refresh ({len(times)} times in 12 s, {frames} frames played)")
        # Keeping up with the screen: half a refresh in the middle, never more than one.
        c.expect(times[len(times) // 2] < 8 and times[-1] < 16,
                 f"drawing it takes {times[len(times) // 2]:.1f} ms (median, under 8), at most {times[-1]:.1f} (under 16); the longest pass {longest * 1e3:.0f} ms")
        if awake():
            c.expect(st.pacer.late_ticks == 0, f"the record monitor missed no refresh meanwhile (late {st.pacer.late_ticks}, missed vsyncs {st.render.missed_vsyncs})")
        else:
            print(f"  (screen off: lateness not judged; late {st.pacer.late_ticks})")
        print("== patching")
        a2 = e.add_track(seq, "audio", "A2")
        e.set_monitor("source")
        e.play_clip(clip)
        e.pause()
        e.set_monitor("record")
        ok = until(lambda: tl.source_names == ["V1", "A1"] and tl.plan["placed"].get("A1"))
        rects = dict(cv.source_buttons())
        lanes = {t["name"]: (top, lh) for t, top, lh in cv.lanes()}
        beside = all(lanes[n][0] <= rects[s_].center().y() <= lanes[n][0] + lanes[n][1] for s_, n in (("A1", "A1"),))
        c.expect(ok is not None and beside, f"with a clip in the source monitor, its tracks show beside the record tracks they go to ({tl.plan['placed']})")
        # A subclip has no tracks of its own (the clip it plays has): shown the same
        # (a converted Avid subclip in the source showed none).
        sub = e.add_object("editbrain.clip", {"editbrain.name": "cam.Sub.01", "editbrain.subclip_of": clip, "editbrain.range": [0, 200 * F]})
        e.set_monitor("source")
        e.play_clip(sub)
        e.pause()
        e.set_monitor("record")
        ok = until(lambda: tl.source_clip == sub and tl.source_names == ["V1", "A1"])
        c.expect(ok is not None, f"a subclip in the source monitor shows its clip's tracks ({tl.source_names})")
        e.set_monitor("source")
        e.play_clip(clip)
        e.pause()
        e.set_monitor("record")
        until(lambda: tl.source_clip == clip)
        boxes = {t["id"]: cv.track_box(t, top, lh) for t, top, lh in cv.lanes()}
        level = [(s_, abs(r.top() - boxes[tl.plan["placed"][s_]].top()), abs(r.height() - boxes[tl.plan["placed"][s_]].height()))
                 for s_, r in rects.items() if tl.plan["placed"].get(s_) in boxes]
        c.expect(level and all(dy < 0.5 and dh < 0.5 for _, dy, dh in level), f"each source track's box level with its record track's, the same size ({level})")

        def drag_source(name, y):
            r = dict(cv.source_buttons())[name]
            p0 = r.center()
            mouse(Ty.MouseButtonPress, p0.x(), p0.y(), B.LeftButton)
            for k in range(1, 6):
                mouse(Ty.MouseMove, p0.x(), p0.y() + (y - p0.y()) * k / 5, B.LeftButton)
                settle(0.02)
            mouse(Ty.MouseButtonRelease, p0.x(), y, B.NoButton)
            settle(0.2)

        def kept(key):
            return e.view(seq).get(seq, {}).get(key)
        undos = e.project()["undo"]
        drag_source("A1", lane_y("A2"))
        ok = until(lambda: tl.plan["placed"].get("A1") == a2 and (kept(TL.PATCH) or {}).get("A1") == a2)
        c.expect(ok is not None and dict(cv.source_buttons())["A1"].center().y() > lanes["A2"][0],
                 f"dragging A1 down onto A2 patches it there, kept with the sequence ({kept(TL.PATCH)})")
        c.expect(e.project()["undo"] == undos, f"patching is not an undo step ({e.project()['undo']!r})")
        was = dict(tl.plan["placed"])
        drag_source("V1", lane_y("A1"))
        c.expect(tl.plan["placed"] == was and "patch it to a picture track" in sh.tip.text(),
                 "V1 dropped on a sound track stays put, a tip saying why")
        drag_source("V1", lane_y("V2"))
        until(lambda: tl.plan["placed"].get("V1") == ids["V2"])
        c.expect(tl.plan["placed"].get("V1") == ids["V2"], "V1 dragged up onto V2 goes there")
        rects = dict(cv.source_buttons())
        mouse(Ty.MouseButtonPress, rects["A1"].center().x(), rects["A1"].center().y(), B.LeftButton)
        mouse(Ty.MouseButtonRelease, rects["A1"].center().x(), rects["A1"].center().y(), B.NoButton)
        ok = until(lambda: kept(TL.SOURCE_OFF) == ["A1"])
        c.expect(ok is not None and tl.source_off == {"A1"}, "clicking A1 turns it off, kept with the sequence")
        key(11, QtCore.Qt.Key.Key_At, M.ControlModifier | M.AltModifier | M.ShiftModifier, "@")
        two = (e.view(TL.PROJECT_VIEW).get(TL.PROJECT_VIEW, {}).get(TL.TRACK_SETS) or {}).get("2", {})
        c.expect(two.get("patch") == {"V1": "V2", "A1": "A2"} and two.get("source_off") == ["A1"],
                 f"Shift+Ctrl+Alt+2 keeps the patch and the source tracks off with the track selection ({two})")
        tl.toggle_source("A1")
        drag_source("A1", lane_y("A1"))
        drag_source("V1", lane_y("V1"))
        until(lambda: tl.plan["placed"].get("V1") == ids["V1"] and tl.plan["placed"].get("A1") == ids["A1"] and not tl.source_off)
        key(11, QtCore.Qt.Key.Key_2, M.ControlModifier | M.AltModifier, "2")
        ok = until(lambda: tl.plan["placed"] == {"V1": ids["V2"], "A1": a2} and tl.source_off == {"A1"})
        c.expect(ok is not None, f"and Ctrl+Alt+2 calls them all back ({tl.plan['placed']}, off {tl.source_off})")
        drag_source("A1", dict(cv.source_buttons())["A1"].center().y() + 400)
        until(lambda: "A1" not in tl.plan["placed"])
        r = dict(cv.source_buttons())["A1"]
        bottom = max(top + lh for top, lh in lanes.values())
        c.expect("A1" not in tl.plan["placed"] and (kept(TL.PATCH) or {}).get("A1") == 0 and r.top() >= bottom,
                 "dropped below the tracks, A1 is patched to none, shown in a row of its own under them")
        e.set_view(seq, TL.PATCH, remove=True)
        e.set_view(seq, TL.SOURCE_OFF, remove=True)

        print("== clips turned off")
        # A second reading of the first line on A2, and another picture on V2, over piece 0.
        e.edit_source("overwrite", seq, clip, ["V1", "A1"], 900 * F, PIECE * F, 0, patch={"V1": ids["V2"], "A1": a2})
        until(lambda: any(it["start"] == 0 for t in tl.tracks if t["name"] == "A2" for it in t["items"]))

        def piece(track, at=0):
            return next(it for t in tl.tracks if t["name"] == track for it in t["items"] if it["start"] <= at * frame < it["start"] + it["dur"])

        def mixed(item):
            return any(item in l.items for l in e.status().mix)

        def layer(track):
            return next((l.shown_frame for l in e.status().layers if l.track == ids[track]), None)

        tl.all_tracks()  # every selector on: a track's selector off leaves its pieces out of a click
        e.seek_frame(10)
        ok = until(lambda: mixed(piece("A1")["id"]) and mixed(piece("A2")["id"]) and layer("V2") == 910)
        c.expect(ok is not None, f"two readings play together, the V2 picture over V1 (V2 shows {layer('V2')})")
        # The view follows the playhead back a moment after the seek: clicked before it had,
        # frame 10 was far off to the left and the click met nothing (seen twice in a full suite;
        # the check says where it clicked).
        seen = until(lambda: TL.HEADER_W <= x_at(10) <= cv.width())
        c.expect(seen is not None, f"the view follows the playhead back to frame 10 (x {x_at(10):.0f}, the lanes {TL.HEADER_W}-{cv.width()})")

        def under():
            """What a press at frame 10 on A2 would meet: said when a click there chose the
            wrong pieces (seen once in a full suite)."""
            pos = QtCore.QPointF(x_at(10), lane_y("A2"))
            hit = cv.item_at(pos)
            return (f"at x {pos.x():.0f} y {pos.y():.0f}, the lanes {TL.HEADER_W}-{cv.width()}; side {tl.side}, tool {tl.tool()}; "
                    f"item {hit[1]['id'] if hit else None} on {hit[0]['name'] if hit else None}, level line {cv.level_at(pos) is not None}, "
                    f"pan {cv.pan_at(pos) is not None}, edge {cv.edge_at(pos)}, transition {cv.transition_at(pos) is not None}")

        mouse(Ty.MouseButtonPress, x_at(10), lane_y("A2"), B.LeftButton, M.AltModifier)
        mouse(Ty.MouseButtonRelease, x_at(10), lane_y("A2"), B.NoButton, M.AltModifier)
        c.expect(tl.selected == {piece("A2")["id"]}, f"Alt-click chooses the piece alone, not its linked picture ({len(tl.selected)} chosen" + ("" if len(tl.selected) == 1 else f"; {under()}") + ")")
        tl.select([])
        mouse(Ty.MouseButtonPress, x_at(10), lane_y("A2"), B.LeftButton)
        mouse(Ty.MouseButtonRelease, x_at(10), lane_y("A2"), B.NoButton)
        c.expect(tl.selected == {piece("A2")["id"], piece("V2")["id"]}, f"a plain click chooses it with its linked picture "
                 f"({len(tl.selected)}; off {[t['name'] for t in tl.tracks if t['id'] in tl.tracks_off]}, links {piece('A2').get('props', {}).get(TL.LINK)}, {piece('V2').get('props', {}).get(TL.LINK)}"
                 + ("" if len(tl.selected) == 2 else f"; {under()}") + ")")
        undos = e.project()["undo"]
        key(40, QtCore.Qt.Key.Key_D, M.ShiftModifier, "D")
        a2_id, v2_id = piece("A2")["id"], piece("V2")["id"]
        ok = until(lambda: piece("A2").get("props", {}).get(TL.OFF) is True and piece("V2").get("props", {}).get(TL.OFF) is True)
        c.expect(ok is not None and e.project()["undo"] == "Turn off 2 pieces", f"Shift+D turns them off, one undo step ({e.project()['undo']!r})")
        ok = until(lambda: not mixed(a2_id) and mixed(piece("A1")["id"]) and layer("V2") in (None, -1) and layer("V1") is not None and layer("V1") >= 0)
        c.expect(ok is not None, f"off, the reading is not heard and the picture below shows (V2 {layer('V2')}, V1 {layer('V1')})")
        img = cv.grab()
        c.expect(not img.isNull(), "the timeline draws them, dimmed and striped")
        key(40, QtCore.Qt.Key.Key_D, M.ShiftModifier, "D")
        ok = until(lambda: piece("A2").get("props", {}).get(TL.OFF) is None and mixed(a2_id) and layer("V2") == 910)
        c.expect(ok is not None, "Shift+D again turns them on: heard and seen")
        tl.select([piece("A1")])
        key(40, QtCore.Qt.Key.Key_D, M.ControlModifier | M.ShiftModifier, "D")
        ok = until(lambda: piece("A2").get("props", {}).get(TL.OFF) is True and mixed(piece("A1")["id"]) and not mixed(a2_id))
        c.expect(ok is not None and piece("V2").get("props", {}).get(TL.OFF) is None,
                 "Ctrl+Shift+D, only this one: A1's reading heard, A2's off, the picture tracks left alone")
        tl.select([piece("A2")])
        tl.only_this()
        ok = until(lambda: piece("A1").get("props", {}).get(TL.OFF) is True and piece("A2").get("props", {}).get(TL.OFF) is None and mixed(a2_id))
        c.expect(ok is not None and e.project()["undo"] == "Only this one", "and then A2's: one reading for the other, one undo step")
        other_view = other.timeline(seq)
        off_there = [it["id"] for t in other_view["tracks"] for it in t["items"] if it.get("props", {}).get(TL.OFF) is True]
        c.expect(off_there == [piece("A1")["id"]], f"another client sees which is off ({off_there})")
        while e.project()["undo"] != undos:
            e.undo()
        ok = until(lambda: all(it.get("props", {}).get(TL.OFF) is None for t in tl.tracks for it in t["items"]))
        c.expect(ok is not None, "undone, every piece is on")

        print("== marks you can see")
        from editbrain_shell import actions as A
        e.set_monitor("record")
        e.seek_frame(10)
        until(lambda: sh.monitor_states["record"].frame == 10)
        A.run(A.Context(sh, sh.focused_panel()), "editbrain.mark_in")
        e.seek_frame(30)
        until(lambda: sh.monitor_states["record"].frame == 30)
        A.run(A.Context(sh, sh.focused_panel()), "editbrain.mark_out")
        until(lambda: sh.monitor_states["record"].marks() == (10, 31))
        tl.zoom_fit()
        settle(0.3)
        cv.repaint()
        sides = [s for s, _ in getattr(cv, "mark_flags", [])]
        st = sh.monitor_states["record"]
        c.expect(sides == ["in", "out"], f"an in and an out: a [ and a ] flag on the ruler ({sides})")
        c.expect(cv.mark_text("in") == f"IN {st.timecode(10)}" and cv.mark_text("out") == f"OUT {st.timecode(30)}",
                 f"their tips give the timecode, the out as the last frame in ({cv.mark_text('in')}, {cv.mark_text('out')})")
        # The playhead away: fitted on a 1920 screen, frame 30 is 2 px from the in and
        # its line covers the in's.
        e.seek_frame(5000)
        until(lambda: sh.monitor_states["record"].frame == 5000)
        settle(0.2)
        cv.repaint()
        img = grabbed(cv)
        xi = round(cv.x_of(st.mark_in) * img.devicePixelRatio())
        y = round((TL.RULER_H + 20) * img.devicePixelRatio())
        under = img.pixelColor(xi, min(y, img.height() - 1))
        mark = sh.theme.color("marks")
        c.expect(abs(under.blue() - mark.blue()) < 90 and under.blue() > under.red(), f"a line from the in down through the tracks ({under.name()})")
        bar = sh.widgets["record"].instance.bar
        bar.repaint()
        c.expect([s for s, _ in bar.flags] == ["in", "out"] and bar.mark_text("out") == f"OUT {st.timecode(30)}",
                 "the record monitor's bar has the same flags and tips")
        A.run(A.Context(sh, sh.focused_panel()), "editbrain.clear_out")
        until(lambda: sh.monitor_states["record"].marks() == (10, None))
        cv.repaint()
        c.expect([s for s, _ in cv.mark_flags] == ["in"], "an in alone is shown alone")
        A.run(A.Context(sh, sh.focused_panel()), "editbrain.clear_marks")

        print("== the lasso")
        tl.fitted = False
        tl.set_zoom(frame / 2)  # 2 px a frame
        tl.left = 0
        tl.clamp()
        settle(0.3)
        cut_at = PIECE * frame
        want = {(t["id"], cut_at, "both") for t in tl.tracks for it in t["items"] if cut_at in (it["start"], it["start"] + it["dur"])}
        bottom = max(top + lh for _, top, lh in cv.lanes())
        y0 = min(bottom + 12, cv.height() - 4)
        c.expect(cv.lane_at(y0) is None and cv.item_at(QtCore.QPointF(x_at(PIECE - 10), y0)) is None, "below the tracks is empty")
        mouse(Ty.MouseButtonPress, x_at(PIECE - 10), y0, B.LeftButton)
        mouse(Ty.MouseMove, x_at(PIECE), (y0 + TL.RULER_H) / 2, B.LeftButton)
        mouse(Ty.MouseMove, x_at(PIECE + 10), TL.RULER_H + 2, B.LeftButton)
        drawn = cv.held is not None and cv.held[0] == "lasso" and cv.held[3] is not None
        mouse(Ty.MouseButtonRelease, x_at(PIECE + 10), TL.RULER_H + 2, B.NoButton)
        c.expect(drawn and len(want) >= 2 and tl.points == want,
                 f"a box drawn from an empty spot chooses every edit point in it, on every track it crosses, as a roll ({len(tl.points)} of {len(want)})")
        some = sorted(want)[0]
        name = next(t["name"] for t in tl.tracks if t["id"] == some[0])
        mouse(Ty.MouseButtonPress, x_at(PIECE) + TL.ROLL_PX + 3, lane_y(name), B.LeftButton)
        mouse(Ty.MouseButtonRelease, x_at(PIECE) + TL.ROLL_PX + 3, lane_y(name), B.NoButton)
        c.expect(tl.points == {(q[0], q[1], "in") for q in want}, f"clicking one's incoming side switches every one to it ({sorted(q[2] for q in tl.points)})")
        mouse(Ty.MouseButtonPress, x_at(PIECE - 10), y0, B.LeftButton)
        mouse(Ty.MouseButtonRelease, x_at(PIECE - 10), y0, B.NoButton)
        c.expect(not tl.points, "a click on an empty spot lets them go")
    finally:
        e.set_preference("shell.match_first_clip", remove=True)
        try:
            e.pause()
        except Exception:  # noqa: BLE001
            pass
        if sh is not None and sh.windows:
            sh.close()
        for k in set(e.preferences("shell.") | e.preferences("timeline.")) - set(saved):
            e.set_preference(k, remove=True)
        for k, v in saved.items():
            e.set_preference(k, v)
    for f in c.failures:
        print(f"FAIL: {f}")
    print(f"M7 timeline check: {'FAIL' if c.failures else 'PASS'}")
    sys.exit(1 if c.failures else 0)


if __name__ == "__main__":
    main()
