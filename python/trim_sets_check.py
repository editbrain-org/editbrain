"""Trim selections kept and their sides from the keys (docs/trim-spec.md, steps 1 and 2).

    .venv/bin/python python/trim_sets_check.py --dir /tmp/trim_sets

The shell check's camera file cut in on V1 and A1, a copy of its sound on A2, cut at
frames 200, 400, 600 and 800 on all three.
- Kept: the end before 400 on V1, the start after it on A1 and A2, as trim selection 3
  (a view value on the sequence, named by its cuts). Ten frames cut out upstream and
  A2's piece after the cut lifted: called up with Alt+3's action, V1 and A1 are chosen
  on their sides at 390, the status line names A2's cut gone, the playhead is parked on
  the watched point. Forget takes it out.
- The last ones: a roll at 600 on V1 and A1 let go, then V1's end before 200 trimmed a
  frame and let go: Alt+U's action calls up the trimmed one (now at 201), pressed again
  the roll; both kept with the sequence. A single cut clicked and let go is not kept.
- Sides from the keys: with nothing chosen, P takes the nearest cut's end before on the
  selected tracks; `]` every chosen point's start after; `[` a roll. Ctrl-click a side of
  one: only it (and its linked point) changes. A plain click on a chosen point watches it
  (drawn brightest), the others stay; a double-click keeps it alone.
- A track's selector off with a trim selection held: its cut leaves; on, it joins on the
  watched side.
- S and A with a trim selection held: the same tracks and sides at the next and previous
  cut, the playhead with them; let go, S moves the playhead only.
- Asymmetric (step 3): the end before a cut on V1 watched, the start after it on A1 and
  A2: a frame later from the keys moves V1's cut a frame later and leaves A1's and A2's
  where they were, every track a frame longer, one undo step; the points follow. Watching
  A1 instead, a frame later shortens every track.
- Trim shows (step 4): with the source monitor holding the clip at frame 50, Both
  sides parks the source monitor on the record sequence's last frame before the watched
  cut and the record monitor on the first after it, the Source tab not shown; a frame
  trimmed, both follow and the tabs count it (+1); let go, the source monitor has the
  clip at frame 50 again. This side leaves the source monitor alone. Shift+U's action
  goes round the three.
- By number (step 5): + 1 2 on the keypad's actions then its Enter trims the end before
  590 on V1 and A1 by 12 frames, one undo step; +102 means 1 second and 2 frames.
- By playing: L with the points chosen plays the end before the cut's clip in the source
  monitor; 12 frames on, K trims every chosen point by 12, one undo step, and the source
  monitor has its clip back; Esc instead drops it. Space loops round the watched point
  and stops it.
- The keys: P, ], [, Alt+U, Alt+1 to 9 and Shift+Alt+1 to 9 in the timeline's keymap.
"""

import argparse
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
from check_media import grabbed  # noqa: E402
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
    from editbrain_shell import actions as A
    from editbrain_shell import trim_sets as TS
    from editbrain_shell.shell import Shell

    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    c = Check()
    e = Engine(a.socket)
    prefs_back = CM.preferences_kept(e, "shell.", "timeline.")
    sh = None
    try:
        seq, clip = cut(e, a.dir)
        a2 = e.add_track(seq, "audio", "A2")
        e.edit_source("overwrite", seq, clip, ["A1"], 100 * F, 2400 * F, 0, patch={"A1": a2})
        ids = {t["name"]: t["id"] for t in e.timeline(seq)["tracks"]}
        v1, a1 = ids["V1"], ids["A1"]
        for at in (200, 400, 600, 800):
            e.add_edit([v1, a1, a2], at * F, label="Add edit")

        def settle(secs):
            t0 = time.perf_counter()
            while time.perf_counter() - t0 < secs:
                app.processEvents()
                time.sleep(0.005)

        e.set_monitor("record")
        e.play_sequence(seq)
        e.set_preference(LAYOUT, L.default())
        sh = Shell(e)
        settle(1.5)
        said = []
        shell_say = sh.say
        sh.say = lambda text: (said.append(text), shell_say(text))
        tl = sh.widgets["timeline"].instance
        cv = tl.canvas
        t0 = time.time()
        while not tl.tracks and time.time() - t0 < 10:
            settle(0.1)

        def run(action, **args):
            A.run(A.Context(sh, sh.focused_panel()), {"action": action, "args": args})
            settle(0.3)

        def views():
            return e.view(seq).get(seq, {})

        def frames(points):
            return sorted((tr, round(at / F), side) for tr, at, side in points)

        print("== kept in a slot, found again by its items")
        tl.select_points({(v1, 400 * F, "out"), (a1, 400 * F, "in"), (a2, 400 * F, "in")}, watch=(v1, 400 * F, "out"))
        run("timeline.keep_trim_3")
        kept = (views().get(TS.TRIM_SETS) or {}).get("3")
        c.expect(kept is not None and len(kept["points"]) == 3, f"kept as trim 3 with the sequence ({kept})")
        c.expect(tl.trim_title(3).startswith("V1 end before, A1 A2 start after at ") and tl.trim_title(3).endswith(":16:16"), f"named by its cuts ({tl.trim_title(3)!r})")
        tl.select([])
        e.cut([v1, a1, a2], 50 * F, 60 * F, label="Extract")
        e.lift([a2], 390 * F, 590 * F, label="Lift")
        settle(0.5)
        said.clear()
        run("timeline.recall_trim_3")
        c.expect(frames(tl.points) == sorted([(v1, 390, "out"), (a1, 390, "in")]), f"called up: V1 and A1 at their new place on their sides ({frames(tl.points)})")
        c.expect(any("2 of 3" in s and "A2" in s for s in said), f"the status line names A2's cut gone ({said})")
        c.expect(tl.watch == (v1, 390 * F, "out"), f"the watched point kept ({tl.watch})")
        settle(0.5)
        c.expect(sh.monitor_states["record"].frame == 390, f"the playhead parked on it ({sh.monitor_states['record'].frame})")
        e.undo()  # A2's piece back, for what follows
        settle(0.3)
        run("timeline.forget_trim", slot=3)
        c.expect("3" not in (views().get(TS.TRIM_SETS) or {}), "forgotten")
        tl.select([])

        print("== the last ones, Alt+U")
        e.set_view(seq, TS.TRIM_RECENT, [])
        settle(0.3)
        tl.select_points({(v1, 590 * F, "both"), (a1, 590 * F, "both")})
        tl.select([])
        tl.select_points({(v1, 190 * F, "out")})
        run("timeline.trim_right_1")
        run("timeline.let_go")
        settle(0.3)
        tl.select_points({(v1, 790 * F, "both")})  # a single cut clicked and let go: not kept
        tl.select([])
        e.undo()  # the trim, so V1 and A1 are cut together again
        settle(0.3)
        recent = views().get(TS.TRIM_RECENT) or []
        c.expect(len(recent) == 2, f"two kept with the sequence, the single click not ({len(recent)})")
        run("timeline.last_trim")
        c.expect(frames(tl.points) == [(v1, 190, "out")], f"Alt+U: the trimmed one, found by its items ({frames(tl.points)})")
        run("timeline.last_trim")
        c.expect(frames(tl.points) == sorted([(v1, 590, "both"), (a1, 590, "both")]), f"again: the roll before it ({frames(tl.points)})")
        c.expect(len(views().get(TS.TRIM_RECENT) or []) == 2, "calling them up keeps no more")
        tl.select([])

        print("== sides from the keys")
        e.set_monitor("record")
        e.seek_frame(595)
        settle(0.5)
        run("timeline.side_out")
        c.expect(frames(tl.points) == sorted([(v1, 590, "out"), (a1, 590, "out"), (a2, 590, "out")]), f"P, nothing chosen: the nearest cut's end before ({frames(tl.points)})")
        run("timeline.side_in")
        c.expect({p[2] for p in tl.points} == {"in"} and len(tl.points) == 3, f"]: every one the start after ({frames(tl.points)})")
        run("timeline.side_both")
        c.expect({p[2] for p in tl.points} == {"both"}, f"[: a roll ({frames(tl.points)})")
        tl.point_side((a2, 590 * F, "out"))
        c.expect(frames(tl.points) == sorted([(v1, 590, "both"), (a1, 590, "both"), (a2, 590, "out")]), f"Ctrl-click: only that one changes ({frames(tl.points)})")

        B, Ty, M = QtCore.Qt.MouseButton, QtCore.QEvent.Type, QtCore.Qt.KeyboardModifier

        def mouse(kind, x, y, mods=M.NoModifier):
            pos = QtCore.QPointF(x, y)
            buttons = B.LeftButton if kind != Ty.MouseButtonRelease else B.NoButton
            QtWidgets.QApplication.sendEvent(cv, QtGui.QMouseEvent(kind, pos, QtCore.QPointF(cv.mapToGlobal(pos.toPoint())), B.LeftButton, buttons, mods))

        def lane(tid):
            return next((top, lh) for tr, top, lh in cv.lanes() if tr["id"] == tid)

        run("timeline.zoom_close")
        tl.seek_to(590 * F)
        settle(0.5)
        top, lh = lane(a1)
        x = cv.x_of(590 * F)
        mouse(Ty.MouseButtonPress, x, top + lh / 2)
        mouse(Ty.MouseButtonRelease, x, top + lh / 2)
        settle(0.3)
        c.expect(tl.watch == (a1, 590 * F, "both") and len(tl.points) == 3, f"a plain click on a chosen point: watched, the others stay ({tl.watch}, {len(tl.points)})")
        mouse(Ty.MouseButtonDblClick, x, top + lh / 2)
        mouse(Ty.MouseButtonRelease, x, top + lh / 2)
        settle(0.3)
        c.expect(a1 in {p[0] for p in tl.points} and a2 not in {p[0] for p in tl.points}, f"a double-click: it alone, with its linked ones ({frames(tl.points)})")

        print("== track selectors join and leave")
        tl.select_points({(v1, 590 * F, "in"), (a1, 590 * F, "in")}, watch=(v1, 590 * F, "in"))
        tl.toggle_track(a2)  # off: not chosen, nothing to leave
        tl.toggle_track(a2)  # on: joins on the watched side
        c.expect((a2, 590 * F, "in") in tl.points, f"a selector turned on: its cut joins on the watched side ({frames(tl.points)})")
        tl.toggle_track(a1)
        c.expect(a1 not in {p[0] for p in tl.points} and len(tl.points) == 2, f"turned off: it leaves ({frames(tl.points)})")
        tl.toggle_track(a1)

        print("== A and S carry it")
        run("editbrain.next_edit")
        c.expect({(p[0], round(p[1] / F), p[2]) for p in tl.points} == {(v1, 790, "in"), (a1, 790, "in"), (a2, 790, "in")}, f"S: the next cut, same sides ({frames(tl.points)})")
        settle(0.5)
        c.expect(sh.monitor_states["record"].frame == 790, f"the playhead with it ({sh.monitor_states['record'].frame})")
        run("editbrain.previous_edit")
        run("editbrain.previous_edit")
        c.expect({round(p[1] / F) for p in tl.points} == {390}, f"A twice: back two cuts ({frames(tl.points)})")
        tl.select([])
        settle(0.3)
        run("editbrain.next_edit")
        settle(0.5)
        c.expect(not tl.points and sh.monitor_states["record"].frame > 390, f"let go: S moves the playhead only ({sh.monitor_states['record'].frame})")

        print("== asymmetric")
        def ends():
            return {t["name"]: max((it["start"] + it["dur"] for it in t["items"]), default=0) // F for t in e.timeline(seq)["tracks"]}

        def cut_on(tid, near):
            t = next(t for t in e.timeline(seq)["tracks"] if t["id"] == tid)
            return min((it["start"] // F for it in t["items"]), key=lambda x: abs(x - near))
        before = ends()
        tl.select_points({(v1, 590 * F, "out"), (a1, 590 * F, "in"), (a2, 590 * F, "in")}, watch=(v1, 590 * F, "out"))
        run("timeline.trim_right_1")
        after = ends()
        c.expect(all(after[n] == before[n] + 1 for n in ("V1", "A1", "A2")), f"every track a frame longer ({before} -> {after})")
        c.expect(cut_on(v1, 591) == 591 and cut_on(a1, 590) == 590 and cut_on(a2, 590) == 590, f"V1's cut a frame later, A1's and A2's where they were ({cut_on(v1, 591)}, {cut_on(a1, 590)})")
        c.expect(frames(tl.points) == sorted([(v1, 591, "out"), (a1, 590, "in"), (a2, 590, "in")]), f"the points follow ({frames(tl.points)})")
        e.undo()
        settle(0.3)
        c.expect(ends() == before, "one undo step")
        tl.select_points({(v1, 590 * F, "out"), (a1, 590 * F, "in"), (a2, 590 * F, "in")}, watch=(a1, 590 * F, "in"))
        run("timeline.trim_right_1")
        after = ends()
        c.expect(all(after[n] == before[n] - 1 for n in ("V1", "A1", "A2")), f"watching A1's start after: a frame later shortens every track ({after})")
        e.undo()
        settle(0.3)
        tl.select([])

        print("== Trim shows")
        from editbrain_shell import trim_view as TV
        e.set_monitor("source")
        e.play_clip(clip, start_at=50 * F)
        e.set_monitor("record")
        settle(1.0)
        src = sh.monitor_states["source"]
        c.expect(src.target == clip and src.frame == 50, f"the source monitor holds the clip at 50 ({src.target}, {src.frame})")
        TV.set_shows(sh, "both")
        tl.select_points({(v1, 590 * F, "out"), (a1, 590 * F, "out")}, watch=(v1, 590 * F, "out"))
        settle(1.5)
        src, rec = sh.monitor_states["source"], sh.monitor_states["record"]
        c.expect(src.sequence == seq and src.frame == 589 and rec.frame == 590, f"both sides: source on 589 of the sequence, record on 590 ({src.sequence}, {src.frame}, {rec.frame})")
        c.expect(not tl.tabs.isVisible(), "no Source tab for it")
        mons = {h.instance.role: h.instance for h in sh.widgets.values() if h.panel["kind"] == "monitor" and h.instance is not None}
        c.expect(mons["record"].hdr["trim"].isVisible() and mons["record"].hdr["trim"].value() == "both", "Trim shows in the monitor's header, on Both sides")
        run("timeline.trim_right_1")
        settle(1.0)
        src, rec = sh.monitor_states["source"], sh.monitor_states["record"]
        c.expect(src.frame == 590 and tl.looping, f"a frame trimmed: the source follows, the record monitor loops round it ({src.frame}, {tl.looping})")
        c.expect((TV.tab_text(sh, "source") or "").startswith("Trim · Before the cut · V1") and (TV.tab_text(sh, "source") or "").endswith("+1"),
                 f"the source tab says the side and counts it ({TV.tab_text(sh, 'source')!r})")
        tl.stop_loop()
        e.undo()
        settle(0.5)
        run("timeline.let_go")
        settle(1.5)
        src = sh.monitor_states["source"]
        c.expect(src.target == clip and not src.sequence and src.frame == 50, f"let go: the clip back at 50 ({src.target}, {src.sequence}, {src.frame})")
        c.expect(not mons["record"].hdr["trim"].isVisible(), "Trim shows hidden with nothing chosen")
        TV.set_shows(sh, "this")
        tl.select_points({(v1, 590 * F, "out")})
        settle(1.0)
        src = sh.monitor_states["source"]
        c.expect(src.target == clip and src.frame == 50, f"This side: the source monitor left alone ({src.target}, {src.frame})")
        run("timeline.let_go")
        run("trim.shows_next")
        c.expect(TV.shows(sh) == "off", f"Shift+U: the next one ({TV.shows(sh)})")
        run("trim.shows_next")
        c.expect(TV.shows(sh) == "both", f"and round ({TV.shows(sh)})")
        c.expect(sh.keymap.get("anywhere", {}).get("shift+u") == "trim.shows_next", "Shift+U is it")

        print("== by number")
        TV.set_shows(sh, "this")
        before = ends()
        tl.select_points({(v1, 590 * F, "out"), (a1, 590 * F, "out")}, watch=(v1, 590 * F, "out"))
        for ch in "+12":
            run("editbrain.type_timecode", text=ch)
        c.expect(tl.trim_typed == "+12", f"typed with points chosen: a trim, not a timecode ({tl.trim_typed!r})")
        run("trim.enter")
        tl.stop_loop()
        after = ends()
        c.expect(after["V1"] == before["V1"] + 12 and after["A1"] == before["A1"] + 12, f"Enter: 12 frames ({before} -> {after})")
        e.undo()
        settle(0.5)
        c.expect(ends() == before, "one undo step")
        c.expect(tl.typed_frames("+102") == 26 and tl.typed_frames("-200f") == -200 and tl.typed_frames("+7") == 7, "+102 is a second and 2 frames, -200f 200 frames")

        print("== by playing")
        before_undo = e.project(header=True)["undo"]
        tl.select_points({(v1, 590 * F, "out"), (a1, 590 * F, "out")}, watch=(v1, 590 * F, "out"))
        run("editbrain.shuttle_forward")
        mon = next(m for m in e.status().monitors if m.active)
        c.expect(tl.play_trimming is not None and mon.clip == clip and mon.frame != 50, f"L: the outgoing piece's clip plays in the source monitor, from the cut ({tl.play_trimming}, {mon.clip}, {mon.frame})")
        e.shuttle(0)
        e.seek_frame(tl.play_trimming["start"] + 12)  # where 12 frames of playing take it, exactly
        settle(0.5)
        # As it plays the trim is made in the preview: the cut drawn where it would be, the
        # project not changed yet, and a notice on the timeline saying what is going on.
        shown = {t["name"]: max((it["start"] + it["dur"]) // F for it in t["items"] if it["start"] < 590 * F) for t in tl.tracks if t["name"] in ("V1", "A1")}
        c.expect(shown == {"V1": 602, "A1": 602}, f"while it plays, the timeline shows the cut 12 frames on ({shown})")
        c.expect(tl.point_now((v1, 590 * F, "out")) == 602 * F, f"and the chosen point drawn there ({tl.point_now((v1, 590 * F, 'out')) // F})")
        from editbrain.client import Engine as _Engine
        kept = _Engine(e.path).project(header=True)["undo"]
        c.expect(kept == before_undo, f"no undo step yet ({kept!r})")
        kept = _Engine(e.path).timeline(seq)
        real = max((it["start"] + it["dur"]) // F for t in kept["tracks"] if t["name"] == "V1" for it in t["items"] if it["start"] < 590 * F)
        c.expect(real == 590, f"the sequence itself not trimmed until K ({real})")
        c.expect(tl.notice.height() <= 60 and tl.notice.geometry().bottom() <= tl.canvas.height(), f"a strip at the foot of the tracks, not over them ({tl.notice.geometry()})")
        c.expect(tl.notice.isVisible() and tl.notice.title.text() == "Trimming by playing" and "+12 frames" in tl.notice.text.text(),
                 f"a notice on the timeline says so ({tl.notice.title.text()!r}, {tl.notice.text.text()!r})")
        run("editbrain.stop")
        tl.stop_loop()
        settle(1.0)
        after = ends()
        c.expect(after["V1"] == before["V1"] + 12 and after["A1"] == before["A1"] + 12, f"K after 12 frames: every chosen point trimmed by 12 ({after})")
        src = sh.monitor_states["source"]
        c.expect(src.target == clip and src.frame == 50, f"the source monitor's clip back ({src.target}, {src.frame})")
        e.undo()
        settle(0.5)
        c.expect(ends() == before, "one undo step")
        tl.select_points({(v1, 590 * F, "out"), (a1, 590 * F, "out")}, watch=(v1, 590 * F, "out"))
        run("editbrain.shuttle_forward")
        e.shuttle(0)
        e.seek_frame(tl.play_trimming["start"] + 5)
        run("timeline.let_go")
        settle(1.0)
        c.expect(ends() == before and tl.play_trimming is None and tl.points, f"Esc: dropped, the points still chosen ({ends()})")
        c.expect(not tl.notice.isVisible(), "and the notice gone")
        # A roll chosen with one-sided points trims together, as Avid's do: the rolled
        # track keeps its length, the other lengthens.
        tl.select_points({(v1, 590 * F, "out"), (a1, 590 * F, "both")}, watch=(v1, 590 * F, "out"))
        run("timeline.trim_right_1")
        tl.stop_loop()
        settle(0.5)
        after = ends()
        c.expect(after["V1"] == before["V1"] + 1 and after["A1"] == before["A1"] and cut_on(a1, 590) == 591,
                 f"a roll with a one-sided point: V1 a frame longer, A1's cut rolled a frame, its length kept ({after}, A1's cut {cut_on(a1, 590)})")
        e.undo()
        settle(0.5)
        c.expect(ends() == before, "one undo step")

        print("== trim mode")
        mons = {h.instance.role: h.instance for h in sh.widgets.values() if h.panel["kind"] == "monitor" and h.instance is not None}
        tl.select([])
        settle(0.5)
        c.expect(not TV.mode(sh), "no edit points chosen: not in trim mode")
        TV.set_shows(sh, "both")

        def band(m):
            img = grabbed(m.body)
            return img.pixelColor(img.width() // 2, 2)
        plain = {r: band(m).name() for r, m in mons.items()}
        e.set_monitor("record")
        e.seek_frame(585)
        settle(0.3)
        run("trim.mode")
        settle(1.0)
        want = sh.theme.color("trim")
        got = {r: band(m) for r, m in mons.items()}
        active = "source" if TV.watched(sh) == "out" else "record"  # a roll: the watched side's
        c.expect(TV.mode(sh) and {q[1] // F for q in tl.points} == {590} and {q[2] for q in tl.points} == {"both"},
                 f"U: trim mode at the cut nearest the playhead, a roll ({sorted(tl.points)})")
        c.expect(got[active].name() == want.name() and all(g.name() != plain[r] and g.red() > g.blue() + 30 for r, g in got.items()),
                 f"both monitors wear the trim band, the watched side's solid ({ {r: g.name() for r, g in got.items()} }, trim {want.name()}, before {plain})")
        c.expect((TV.tab_text(sh, "record") or "").startswith("Trim · After the cut"), f"and their tabs say Trim ({TV.tab_text(sh, 'record')!r})")
        # Each trim from the keys in trim mode is its own undo step.
        cut0, steps0 = cut_on(v1, 590), e.steps()
        for name in ("timeline.trim_right_1", "timeline.trim_right_1", "timeline.trim_left_1", "timeline.trim_right_10"):
            run(name)
            tl.stop_loop()
            settle(0.4)
        steps1 = e.steps()
        c.expect(cut_on(v1, 600) == cut0 + 11, f"U then the trim keys: the cut rolled 11 frames ({cut0} -> {cut_on(v1, 600)})")
        c.expect(steps1["head"] == steps0["head"] + 4 if isinstance(steps0, dict) else len(steps1) == len(steps0) + 4, f"four trims, four undo steps ({steps0!r:.200} -> {steps1!r:.300})")
        for _ in range(4):
            e.undo()
        settle(0.5)
        c.expect(cut_on(v1, 590) == cut0 and ends() == before, f"four undos take them back, and nothing else ({cut_on(v1, 590)}, {ends()})")
        # And from the keyboard's own keys: U, then . . , / M.
        from PySide6 import QtTest as _QT
        tl.select([])
        e.set_monitor("record")
        e.seek_frame(585)
        settle(0.5)
        tl.canvas.setFocus()
        settle(0.2)
        Kq = QtCore.Qt.Key
        _QT.QTest.keyClick(tl.canvas, Kq.Key_U)
        settle(0.8)
        steps0 = e.steps()["head"]
        went = []
        for key in (Kq.Key_Period, Kq.Key_Period, Kq.Key_Comma, Kq.Key_Slash, Kq.Key_M):
            _QT.QTest.keyClick(tl.canvas, key)
            settle(0.5)
            went.append((cut_on(v1, 595), e.steps()["head"] - steps0, e.project(header=True).get("preview")))
        tl.stop_loop()
        settle(0.5)
        c.expect(TV.mode(sh) and [w[1] for w in went] == [1, 2, 3, 4, 5], f"the U key, then . . , / M: five trims, five undo steps (the cut, steps made, preview after each: {went})")
        for _ in range(e.steps()["head"] - steps0):
            e.undo()
        settle(0.5)
        c.expect(cut_on(v1, 590) == cut0 and ends() == before, f"and undone ({cut_on(v1, 590)}, {ends()})")
        # In trim mode the trim keys are live wherever the focus is: here on a monitor's
        # Trim mode button, as after clicking it to go in.
        if not TV.mode(sh):
            e.set_monitor("record")
            e.seek_frame(585)
            settle(0.3)
            run("trim.mode")
            settle(1.0)
        btn = mons["source"].hdr["trim_mode"]
        btn.setFocus()
        sh.focus(mons["source"].ctx.panel["id"])
        settle(0.3)
        steps0 = e.steps()["head"]
        _QT.QTest.keyClick(btn, Kq.Key_Period)
        settle(0.5)
        _QT.QTest.keyClick(btn, Kq.Key_Period)
        tl.stop_loop()
        settle(0.5)
        c.expect(cut_on(v1, 592) == cut0 + 2 and e.steps()["head"] == steps0 + 2,
                 f"the focus on a monitor's Trim mode button: . twice still trims two frames, two undo steps ({cut_on(v1, 592)}, {e.steps()['head'] - steps0})")
        e.undo()
        e.undo()
        settle(0.5)
        tl.select([])
        settle(0.3)
        was_focus = sh.focused
        _QT.QTest.keyClick(btn, Kq.Key_Period)
        settle(0.4)
        c.expect(e.steps()["head"] == steps0 and cut_on(v1, 590) == cut0, "out of trim mode the key is the focused panel's again: nothing trimmed")
        tl.canvas.setFocus()
        sh.focus(tl.ctx.panel["id"])
        settle(0.2)
        if not TV.mode(sh):
            e.set_monitor("record")
            e.seek_frame(585)
            settle(0.3)
            run("trim.mode")
            settle(1.0)
        run("trim.mode")
        settle(1.0)
        c.expect(not TV.mode(sh) and not tl.points and {r: band(m).name() for r, m in mons.items()} == plain, "U again: out of it, the bands gone")
        src = sh.monitor_states["source"]
        c.expect(src.target == clip and src.frame == 50, f"and the source monitor's clip back ({src.target}, {src.frame})")
        # Avid's other ways out: the Trim mode button, a click in the timecode bar, a step.
        from PySide6 import QtTest
        from editbrain_shell import buttons as Bt
        TLm = sys.modules[type(tl).__module__]
        run("trim.mode")
        settle(0.8)
        c.expect(all(m.hdr["trim_mode"].isChecked() for m in mons.values()) and Bt.STATES.on(sh, "trim.mode"), "in trim mode the Trim mode buttons are lit, in both monitors and the toolbar")
        mons["source"].hdr["trim_mode"].click()
        settle(0.8)
        c.expect(not TV.mode(sh) and not any(m.hdr["trim_mode"].isChecked() for m in mons.values()), "a monitor's Trim mode button leaves it")
        run("trim.mode")
        settle(0.8)
        x = round(TLm.HEADER_W + (600 * F - tl.left) / tl.fpp)
        QtTest.QTest.mouseClick(tl.canvas, QtCore.Qt.MouseButton.LeftButton, pos=QtCore.QPoint(x, 6))
        settle(0.8)
        rec = sh.monitor_states["record"]
        c.expect(not TV.mode(sh) and not tl.points and abs(rec.frame - 600) <= 2, f"a click in the timecode bar leaves it, the playhead to the click ({sorted(tl.points)}, frame {rec.frame})")
        run("trim.mode")
        settle(0.8)
        tl.canvas.setFocus()
        QtTest.QTest.keyClick(tl.canvas, QtCore.Qt.Key.Key_Right)
        settle(0.8)
        c.expect(not TV.mode(sh) and not tl.points, f"a step with an arrow key leaves it ({sorted(tl.points)})")
        run("timeline.last_trim")
        settle(0.5)
        c.expect(TV.mode(sh) and {q[1] // F for q in tl.points} == {590}, f"and Alt+U's action brings the trim back ({sorted(tl.points)})")
        tl.select([])
        settle(0.5)

        TV.set_shows(sh, "this")
        print("== by playing, the start after the cut: in the record monitor")
        tl.select_points({(v1, 590 * F, "in"), (a1, 590 * F, "in"), (a2, 590 * F, "in")}, watch=(v1, 590 * F, "in"))
        settle(0.5)
        run("editbrain.shuttle_forward")
        mon = next(m for m in e.status().monitors if m.active)
        rec = sh.monitor_states["record"]
        c.expect(tl.play_trimming is not None and tl.play_trimming["monitor"] == "record" and mon.clip and not rec.sequence,
                 f"L: the incoming piece's clip plays in the record monitor ({tl.play_trimming}, clip {mon.clip}, sequence {rec.sequence})")
        c.expect(tl.sequence == seq and tl.tracks, "the timeline still shows the sequence")
        e.shuttle(0)
        e.seek_frame(tl.play_trimming["start"] + 6)
        settle(0.5)
        c.expect(tl.sequence == seq and tl.notice.isVisible() and "+6 frames" in tl.notice.text.text() and "right monitor" in tl.notice.text.text(),
                 f"six frames on: the notice says so ({tl.notice.text.text()!r})")
        run("editbrain.stop")
        tl.stop_loop()
        settle(1.5)
        after, rec = ends(), sh.monitor_states["record"]
        c.expect(after["V1"] == before["V1"] - 6 and after["A1"] == before["A1"] - 6, f"K: the start after the cut six frames later, the tracks six shorter ({after})")
        c.expect(rec.sequence == seq and rec.frame == 590 and tl.sequence == seq, f"the sequence back in the record monitor at the cut ({rec.sequence}, {rec.frame})")
        e.undo()
        settle(0.5)
        c.expect(ends() == before, "one undo step")
        tl.select_points({(v1, 590 * F, "out"), (a1, 590 * F, "out")}, watch=(v1, 590 * F, "out"))
        print("== by playing a roll: the watched side, and both pictures")
        TV.set_shows(sh, "both")
        roll = {(v1, 590 * F, "both"), (a1, 590 * F, "both"), (a2, 590 * F, "both")}
        tl.select_points(roll, watch=(v1, 590 * F, "both"))
        settle(1.0)
        c.expect(TV.watched(sh) == "out" and TV.lit(sh, "source") and not TV.lit(sh, "record"), f"a roll watches the end before the cut until told otherwise ({TV.watched(sh)})")
        mons["record"].mouse.eventFilter(mons["record"].body.picture, QtCore.QEvent(QtCore.QEvent.Type.Enter))
        want = sh.theme.color("trim")
        c.expect(TV.watched(sh) == "in" and TV.lit(sh, "record") and band(mons["record"]).name() == want.name() and band(mons["source"]).name() != want.name(),
                 f"the pointer onto the right picture: the start after is watched, its band the solid one ({TV.watched(sh)}, {band(mons['record']).name()}, {band(mons['source']).name()})")
        c.expect(not TV.dual(sh), "both pictures is off until set")
        run("editbrain.shuttle_forward")
        e.shuttle(0)
        d = dict(tl.play_trimming or {})
        c.expect(d.get("follow") == "in" and d.get("monitor") == "record" and not d.get("dual"), f"L: the watched side alone plays, in the record monitor ({d})")
        run("timeline.let_go")
        settle(1.0)
        c.expect(tl.play_trimming is None and ends() == before, "dropped")
        run("trim.watch_other")
        c.expect(TV.watched(sh) == "out", f"Watch the other side: the end before again ({TV.watched(sh)})")
        run("trim.dual")
        c.expect(TV.dual(sh) and e.preferences("timeline.trim_dual").get("timeline.trim_dual") is True, "Play both pictures: on, and kept as a setting")
        tl.select_points(roll, watch=(v1, 590 * F, "both"))
        settle(1.0)
        run("editbrain.shuttle_forward")
        e.shuttle(0)
        settle(0.3)
        d = dict(tl.play_trimming or {})
        st = {("source" if m.monitor == 2 else "record"): m for m in e.status().monitors}
        c.expect(d.get("dual") and d.get("monitor") == "source" and st["source"].clip and st["record"].clip and not st["record"].sequence and st["record"].ganged,
                 f"L in a roll: each side's clip in its own monitor, ganged ({d}, {st['source'].clip}, {st['record'].clip}, ganged {st['record'].ganged})")
        first = {r: m.frame for r, m in st.items()}
        e.seek_frame(d["start"] + 9)
        settle(0.5)
        st = {("source" if m.monitor == 2 else "record"): m for m in e.status().monitors}
        c.expect(st["source"].frame - first["source"] == st["record"].frame - first["record"] and st["source"].frame == d["start"] + 9,
                 f"nine frames on in the watched one: the other nine on with it ({first} -> { {r: m.frame for r, m in st.items()} })")
        c.expect("Both monitors play" in tl.notice.text.text() and "+9 frames" in tl.notice.text.text(), f"the notice says both play ({tl.notice.text.text()!r})")
        mons["record"].mouse.eventFilter(mons["record"].body.picture, QtCore.QEvent(QtCore.QEvent.Type.Enter))
        c.expect(TV.watched(sh) == "out", "the watched side stays as it began while the trim plays")
        run("editbrain.stop")
        tl.stop_loop()
        settle(1.5)
        after, rec = ends(), sh.monitor_states["record"]
        c.expect(after == before and cut_on(v1, 590) == 599 and cut_on(a1, 590) == 599, f"K: the cut rolled nine frames later, no track longer ({after}, V1's cut {cut_on(v1, 590)})")
        c.expect(rec.sequence == seq and tl.sequence == seq and not any(m.ganged for m in e.status().monitors), f"the sequence back in the record monitor, the gang let go ({rec.sequence})")
        src = sh.monitor_states["source"]
        est = {("source" if m.monitor == 2 else "record"): (m.sequence, m.clip, m.frame, m.active) for m in e.status().monitors}
        c.expect(src.sequence == seq and src.frame == 598 and rec.frame == 599,
                 f"and both sides shown at the new cut ({src.sequence}, {src.frame}, {rec.frame}; the engine says {est}; trim view {getattr(sh, 'trim_view', None)}, followed {getattr(sh, 'trim_followed', None)}, points {len(tl.points)})")
        e.undo()
        settle(0.5)
        c.expect(ends() == before and cut_on(v1, 590) == 590, "one undo step")
        run("trim.dual")
        c.expect(not TV.dual(sh), "and off again")
        tl.select([])
        settle(0.5)
        TV.set_shows(sh, "this")
        print("== slip and slide in trim mode")
        TV.set_shows(sh, "both")

        def piece(tid, start):
            t = next(t for t in e.timeline(seq)["tracks"] if t["id"] == tid)
            return next(it for it in t["items"] if it["start"] // F == start)
        v_it = piece(v1, 390)
        v_end = (v_it["start"] + v_it["dur"]) // F
        was_in = v_it["source_in"]
        c.expect(tl.slip_trim(items=[v_it["id"]]) and TS.segment(tl.tracks, tl.points) == ("slip", [v_it["id"]]),
                 f"Slip in trim mode: the clip's two cuts taken on their inner sides ({frames(tl.points)})")
        c.expect(frames(tl.points) == sorted([(v1, 390, "in"), (v1, v_end, "out")]) and TV.mode(sh), "its start's start-after and its end's end-before, in trim mode")
        settle(1.0)
        src, rec = sh.monitor_states["source"], sh.monitor_states["record"]
        c.expect(src.sequence == seq and src.frame == 390 and rec.frame == v_end - 1, f"the monitors show its first frame and its last ({src.frame}, {rec.frame})")
        c.expect("Slip" in (TV.tab_text(sh, "source") or "") and "first frame" in TV.tab_text(sh, "source"), f"and say so ({TV.tab_text(sh, 'source')!r})")
        # Avid's four frames: beside each picture that changes, the frame that holds. The
        # monitors' pictures are given their half once; how long that held the window is said.
        smons = {h.instance.role: h.instance for h in sh.widgets.values() if h.panel["kind"] == "monitor" and h.instance is not None}
        settle(1.5)
        sides = {r: m.body.held_side for r, m in smons.items()}
        caps = {r: m.body.held[m.body.held_side].caption if m.body.held_side else "" for r, m in smons.items()}
        pics = {r: (m.body.held[m.body.held_side].image is not None) if m.body.held_side else False for r, m in smons.items()}
        c.expect(sides == {"source": "left", "record": "right"} and caps == {"source": "Before the clip", "record": "After the clip"} and all(pics.values()),
                 f"slipping, the frames either side hold: before it on the left of the left monitor, after it on the right of the right ({sides}, {caps}, pictures {pics})")
        halves = {r: (m.body.picture.width(), m.body.held[m.body.held_side].width()) for r, m in smons.items()}
        real = app.platformName() != "offscreen"  # (in a lane the monitors have no pictures and their least sizes)
        c.expect(not real or (all(abs(p - h) <= 4 for p, h in halves.values()) and all(getattr(m.body.picture, "_engine", None) is not None for m in smons.values())),
                 f"each monitor in two halves, its picture the engine's again ({halves})")
        if os.environ.get("EDITBRAIN_CHECK_SHOT"):  # a picture of the screen, to look at
            app.primaryScreen().grabWindow(0).save(os.environ["EDITBRAIN_CHECK_SHOT"])
        tl.select([])
        settle(1.0)
        c.expect(all(m.body.held_side is None for m in smons.values()), "let go: the monitors whole again")
        import time as _time

        def held(do):
            """How long `do` holds the window: itself, and every stretch over 5 ms that
            handling what follows takes in the next 0.8 s (the pictures' new sizes)."""
            t0 = _time.perf_counter()
            do()
            total, worst, end = _time.perf_counter() - t0, 0.0, _time.perf_counter() + 0.8
            worst = total
            while _time.perf_counter() < end:
                t1 = _time.perf_counter()
                app.processEvents()
                d = _time.perf_counter() - t1
                if d > 0.005:
                    total += d
                    worst = max(worst, d)
                _time.sleep(0.002)
            return round(total * 1e3), round(worst * 1e3)
        took, plain = [], []
        for _ in range(3):
            took.append(held(lambda: tl.slip_trim(items=[v_it["id"]])))
            took.append(held(lambda: tl.select([])))
        for _ in range(3):  # a roll at the same cut, for what the frames held add
            plain.append(held(lambda: tl.select_points({(v1, 390 * F, "both")}, watch=(v1, 390 * F, "both"))))
            plain.append(held(lambda: tl.select([])))
        print(f"  (into a slip and out, three times, the window held (in all, longest stretch) ms: {took}; into a roll and out, no frames held: {plain})")
        took = [w for _, w in took]
        c.expect(not real or max(took) < 250, f"going into a slip or out of one holds the window under a quarter second at a stretch ({max(took):.0f} ms)")
        tl.slip_trim(items=[v_it["id"]])
        settle(1.0)
        run("timeline.trim_right_1")
        tl.stop_loop()
        settle(0.5)
        now = piece(v1, 390)
        c.expect(now["source_in"] == was_in - F and now["dur"] == v_it["dur"] and ends() == before,
                 f"a frame later: an earlier frame of its source shows, where it is ({(now['source_in'] - was_in) // F} frames, {ends()})")
        c.expect(tl.trim_counts == {"out": 1, "in": 1} and frames(tl.points) == sorted([(v1, 390, "in"), (v1, v_end, "out")]), f"both counters count it, the points stay ({tl.trim_counts})")
        tl.trim_typed_now("-5")
        tl.stop_loop()
        settle(0.5)
        c.expect(piece(v1, 390)["source_in"] == was_in + 4 * F, f"-5 typed: five frames the other way ({(piece(v1, 390)['source_in'] - was_in) // F})")
        e.undo()
        e.undo()
        settle(0.5)
        c.expect(piece(v1, 390)["source_in"] == was_in, "each its own undo step")
        # At its limit a slip stops, says why, and the points wear the limit's bracket.
        counted_before = dict(tl.trim_counts)
        c.expect(not tl.at_limit, "no bracket while it goes freely")
        tl.trim_typed_now("+90000f")
        tl.stop_loop()
        settle(0.5)
        red = sh.theme.color("error").name()
        run("timeline.zoom_fit")  # the loop a trim plays may have turned the page: the cut in view again
        settle(0.3)
        img = grabbed(tl.canvas)
        ltop, llh = next((top, lh) for tr, top, lh in tl.canvas.lanes() if tr["id"] == v1)
        x0 = round(tl.canvas.x_of(390 * F))
        seen = {img.pixelColor(x, y).name() for x in range(max(x0 - 4, 0), min(x0 + 16, img.width())) for y in range(int(ltop), min(int(ltop + llh), img.height()))}
        c.expect(tl.at_limit and tl.notice.isVisible() and red in seen, f"slipped past its media: stopped, said, and a bracket in the error color at its cut ({tl.notice.title.text()!r}, at limit {tl.at_limit}, red {red} seen {red in seen})")
        if piece(v1, 390)["source_in"] != was_in:
            e.undo()
            settle(0.5)
        run("timeline.trim_left_1")
        tl.stop_loop()
        settle(0.5)
        c.expect(not tl.at_limit and piece(v1, 390)["source_in"] == was_in + F, "a trim that goes: the bracket gone")
        e.undo()
        settle(0.5)
        c.expect(piece(v1, 390)["source_in"] == was_in, "and undone")
        tl.trim_counts = dict(counted_before)
        # By playing: its first frame plays in the left monitor; six frames on, a part six
        # frames later shows (the other way to the trim keys' later).
        counted = dict(tl.trim_counts)
        run("editbrain.shuttle_forward")
        e.shuttle(0)
        d = dict(tl.play_trimming or {})
        mon = next(m for m in e.status().monitors if m.active)
        c.expect(d.get("seg") == "slip" and d.get("monitor") == "source" and mon.clip == clip and "first frame" in d.get("what", ""),
                 f"L: the slipped clip plays from its first frame in the left monitor ({d}, {mon.clip})")
        e.seek_frame(d["start"] + 6)
        settle(0.5)
        c.expect("first frame" in tl.notice.text.text() and "-6 frames" in tl.notice.text.text(), f"the notice says what plays and how far ({tl.notice.text.text()!r})")
        run("editbrain.stop")
        tl.stop_loop()
        settle(1.5)
        c.expect(piece(v1, 390)["source_in"] == was_in + 6 * F and ends() == before and tl.play_trimming is None,
                 f"K: a part six frames later shows, where the clip is ({(piece(v1, 390)['source_in'] - was_in) // F})")
        c.expect(tl.trim_counts == {k: v - 6 for k, v in counted.items()} and TS.segment(tl.tracks, tl.points) == ("slip", [v_it["id"]]),
                 f"counted, the clip still chosen to slip ({counted} -> {tl.trim_counts})")
        e.undo()
        settle(0.5)
        c.expect(piece(v1, 390)["source_in"] == was_in, "one undo step")
        # A second double-click on the slipped clip slides it: its cuts on their outer sides.
        cv = tl.canvas
        run("timeline.zoom_fit")
        settle(0.3)
        lane = next((top, lh) for tr, top, lh in cv.lanes() if tr["id"] == v1)
        mid = QtCore.QPoint(int((cv.x_of(390 * F) + cv.x_of(v_end * F)) / 2), int(lane[0] + lane[1] / 2))
        QtTest.QTest.mouseDClick(cv, QtCore.Qt.MouseButton.LeftButton, QtCore.Qt.KeyboardModifier.NoModifier, mid)
        settle(0.5)
        seg = TS.segment(tl.tracks, tl.points)
        c.expect(seg is not None and seg[0] == "slide" and v_it["id"] in seg[1] and {(v1, 390, "out"), (v1, v_end, "in")} <= set(frames(tl.points)),
                 f"a double-click on the slipped clip: a slide, its cuts (and its linked sound's) on their outer sides ({frames(tl.points)})")
        src, rec = sh.monitor_states["source"], sh.monitor_states["record"]
        c.expect(src.frame == 389 and rec.frame == v_end, f"the monitors show the frame before it and the frame after ({src.frame}, {rec.frame})")
        run("timeline.trim_right_1")
        tl.stop_loop()
        settle(0.5)
        now = piece(v1, 391)
        c.expect(now["id"] == v_it["id"] and now["source_in"] == was_in and ends() == before and {(v1, 391, "out"), (v1, v_end + 1, "in")} <= set(frames(tl.points)),
                 f"a frame later: the clip a frame on between its neighbors, its points with it ({frames(tl.points)})")
        e.undo()
        settle(0.5)
        tl.select([])
        settle(0.3)
        # In trim mode a double-click on a clip slips it.
        run("trim.mode")
        settle(0.5)
        QtTest.QTest.mouseDClick(cv, QtCore.Qt.MouseButton.LeftButton, QtCore.Qt.KeyboardModifier.NoModifier, mid)
        settle(0.5)
        seg = TS.segment(tl.tracks, tl.points)
        c.expect(seg is not None and seg[0] == "slip" and v_it["id"] in seg[1], f"in trim mode a double-click on a clip slips it ({seg}, {frames(tl.points)})")
        tl.select([])
        settle(0.3)
        # Clips in a row with nothing between them slip or slide as one.
        nxt = piece(v1, v_end)
        n_end = (nxt["start"] + nxt["dur"]) // F
        ins = (v_it["source_in"], nxt["source_in"])
        c.expect(tl.slip_trim(items=[v_it["id"], nxt["id"]]) and TS.segment(tl.tracks, tl.points) == ("slip", sorted([v_it["id"], nxt["id"]]))
                 and frames(tl.points) == sorted([(v1, 390, "in"), (v1, n_end, "out")]), f"two clips in a row: chosen by the first one's start and the last one's end ({frames(tl.points)})")
        run("timeline.trim_left_1")
        tl.stop_loop()
        settle(0.5)
        c.expect((piece(v1, 390)["source_in"], piece(v1, v_end)["source_in"]) == (ins[0] + F, ins[1] + F) and ends() == before, "a frame earlier: both show a frame later of their source, where they are")
        e.undo()
        settle(0.5)
        if n_end < before["V1"]:
            c.expect(tl.slide_trim(items=[v_it["id"], nxt["id"]]) and TS.segment(tl.tracks, tl.points)[0] == "slide", f"and they slide as one ({frames(tl.points)})")
            run("timeline.trim_left_1")
            tl.stop_loop()
            settle(0.5)
            laid = [(it["id"] in (v_it["id"], nxt["id"]), it["start"] // F, (it["start"] + it["dur"]) // F, it["source_in"] // F) for it in next(t for t in e.timeline(seq)["tracks"] if t["id"] == v1)["items"]]
            want = [(True, 389, v_end - 1, v_it["source_in"] // F), (True, v_end - 1, n_end - 1, nxt["source_in"] // F)]
            c.expect([x for x in laid if x[0]] == want and ends() == before, f"a frame earlier: both a frame earlier between their neighbors, their own frames kept ({laid})")
            e.undo()
            settle(0.5)
        tl.select([])
        settle(0.3)
        # A lasso drawn right to left round a clip slips it; left to right, its cuts as rolls.
        top = QtCore.QPoint(int(cv.x_of(v_end * F)) + 6, int(lane[0]) + 2)
        bot = QtCore.QPoint(int(cv.x_of(390 * F)) - 6, int(lane[0] + lane[1]) - 2)
        box = QtCore.QRectF(QtCore.QPointF(bot.x(), top.y()), QtCore.QPointF(top.x(), bot.y()))
        c.expect(cv.items_in(box) == [v_it["id"]], f"the clip wholly inside the box is found ({cv.items_in(box)})")
        TV.set_shows(sh, "this")
        tl.select([])
        settle(0.5)

        print("== by playing, from the keyboard's own J, K and L")
        # The keys themselves: they go to the engine pressed and let go, and with cuts
        # chosen only played the sequence, the timeline never hearing of them.
        from PySide6 import QtTest
        Kq = QtCore.Qt.Key
        tl.select_points({(v1, 590 * F, "out"), (a1, 590 * F, "out")}, watch=(v1, 590 * F, "out"))
        tl.canvas.setFocus()
        settle(0.2)
        QtTest.QTest.keyPress(tl.canvas, Kq.Key_L)
        QtTest.QTest.keyRelease(tl.canvas, Kq.Key_L)
        settle(0.4)
        mon = next(m for m in e.status().monitors if m.active)
        c.expect(tl.play_trimming is not None and mon.clip == clip and mon.playing, f"the L key: the outgoing piece's clip plays in the source monitor ({tl.play_trimming}, {mon.clip}, playing {mon.playing})")
        QtTest.QTest.keyPress(tl.canvas, Kq.Key_K)
        settle(0.3)
        c.expect(tl.play_trimming is not None and not next(m for m in e.status().monitors if m.active).playing, "the K key down: stopped, the trim not made yet")
        e.seek_frame(tl.play_trimming["start"] + 7)
        settle(0.3)
        QtTest.QTest.keyPress(tl.canvas, Kq.Key_L)  # K held, L tapped: a frame on
        QtTest.QTest.keyRelease(tl.canvas, Kq.Key_L)
        settle(0.4)
        QtTest.QTest.keyRelease(tl.canvas, Kq.Key_K)
        settle(1.0)
        after = ends()
        c.expect(tl.play_trimming is None and after["V1"] == before["V1"] + 8 and after["A1"] == before["A1"] + 8, f"K held and L tapped steps a frame; K let go makes the trim: 7 and 1 frames ({before} -> {after})")
        e.undo()
        settle(0.5)
        c.expect(ends() == before, "one undo step")
        tl.select_points({(v1, 590 * F, "out"), (a1, 590 * F, "out")}, watch=(v1, 590 * F, "out"))
        QtTest.QTest.keyPress(tl.canvas, Kq.Key_K)
        QtTest.QTest.keyPress(tl.canvas, Kq.Key_L)  # K held from the start, L tapped: a frame on
        QtTest.QTest.keyRelease(tl.canvas, Kq.Key_L)
        settle(0.4)
        QtTest.QTest.keyRelease(tl.canvas, Kq.Key_K)
        settle(1.0)
        after = ends()
        c.expect(after["V1"] == before["V1"] + 1 and after["A1"] == before["A1"] + 1, f"K held from the start, L tapped, K let go: a frame later ({before} -> {after})")
        e.undo()
        settle(0.5)
        tl.select_points({(v1, 590 * F, "out"), (a1, 590 * F, "out")}, watch=(v1, 590 * F, "out"))

        print("== A and S with selectors: only the tracks that are on")
        tl.select([])
        settle(0.2)
        e.set_monitor("record")
        every = sorted({x for t in e.timeline(seq)["tracks"] for i in t["items"] for x in (i["start"] // F, (i["start"] + i["dur"]) // F)})
        only_v1 = sorted({x for t in e.timeline(seq)["tracks"] if t["id"] == v1 for i in t["items"] for x in (i["start"] // F, (i["start"] + i["dur"]) // F)})
        others = [t["id"] for t in e.timeline(seq)["tracks"] if t["id"] != v1]
        e.seek_frame(0)
        settle(0.3)
        for t_ in others:
            tl.toggle_track(t_)
        run("editbrain.next_edit")
        settle(0.4)
        got_v1 = sh.monitor_states["record"].frame
        for t_ in others:
            tl.toggle_track(t_)
        tl.toggle_track(v1)
        for t_ in others:
            tl.toggle_track(t_)
        e.seek_frame(0)
        settle(0.3)
        run("editbrain.next_edit")
        settle(0.4)
        got_none = sh.monitor_states["record"].frame
        for t_ in [v1, *others]:
            tl.toggle_track(t_)
        c.expect(got_v1 == next(x for x in only_v1 if x > 0), f"S with only V1's selector on: V1's next edit ({got_v1}, V1's {only_v1[:4]}, every track's {every[:4]})")
        c.expect(got_none == next(x for x in every if x > 0), f"S with no selector on: the next edit on any track ({got_none})")
        tl.select_points({(v1, 590 * F, "out"), (a1, 590 * F, "out")}, watch=(v1, 590 * F, "out"))

        run("editbrain.play_stop")
        c.expect(tl.looping in ("asked", "playing"), f"Space: the loop round the watched point ({tl.looping})")
        settle(0.5)
        run("editbrain.play_stop")
        settle(0.3)
        c.expect(not tl.looping, f"Space again: stopped ({tl.looping})")
        run("timeline.let_go")

        print("== the keys")
        keys = sh.keymap.get("timeline", {})
        want = {"p": "timeline.side_out", "]": "timeline.side_in", "[": "timeline.side_both", "alt+u": "timeline.last_trim",
                "alt+1": "timeline.recall_trim_1", "alt+shift+9": "timeline.keep_trim_9"}
        c.expect(all(keys.get(k) == v for k, v in want.items()), f"P ] [ Alt+U Alt+n Shift+Alt+n in the keymap ({ {k: keys.get(k) for k in want} })")
    finally:
        if sh is not None:
            sh.quit()
        try:
            e.pause()
        except Exception:  # noqa: BLE001
            pass
        prefs_back.put_back()
        e.close_project()
    for f in c.failures:
        print(f"FAIL: {f}")
    print(f"Trim selections check: {'FAIL' if c.failures else 'PASS'}")
    return 1 if c.failures else 0


if __name__ == "__main__":
    sys.exit(main())
