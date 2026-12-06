"""Performance search (performances.py, kinds/performances.py) in the shell: the words
marked in the cut found in every take that says them, heard, chosen and cut in stacked.

    .venv/bin/python python/performances_check.py --dir /tmp/performances

A cut of take 36A-2 whose sound says, after the slate, "I told you I'd be back before
dark", then after a reset the line again a little differently ("…before it got dark").
Takes 36A-1, 36A-3 and 36B-2 (scene 36) and 37A-1 (scene 37) say the same.

(Slate names read as an assistant reads them, and readings found as written and close,
none overlapping, best first, are the engine's: crates/engine/src/characters.rs and
performances.rs, and their unit tests.)
- The words between the marks, from the cut's take, with where they are.
- Right-click ▸ Find performances (the action): the panel opens with the takes of scene 36
  that say them, as written and close; the reading the cut uses left out, the same take's
  other reading kept. This setup: 36A's only; the whole project: 37A-1 too; close readings
  off: only those said as written. Each choice remembered.
- A reading clicked: its take in the source monitor, marked round its words.
- Lined up by the sound: a reading whose words' times are wrong by a known amount (70,
  -45, 230, -400 ms) is moved by that much, within a millisecond, from its waveform
  alone.
- Cut 2 in, stacked: a picture and a sound track each above the cut, the best lowest; each
  picture on a frame, its sound slipped so its first word starts with the cut's, to the
  sample, its picture within half a frame of its own sound; 3 frames of handle either
  side (the panel's Handles); one undo step. Picture only cuts in picture alone.
- On the tool strip and in the Window menu; it narrows to 400 px. Asked for from a
  maximized timeline, the window is put back and the panel seen.
"""

import argparse
import json
import os
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
import check_media as TS  # noqa: E402  (where a transcript is kept, for writing one)
from editbrain.client import Engine  # noqa: E402
from editbrain_shell import layout as L  # noqa: E402
from m7_shell_check import Check, LAYOUT, cut  # noqa: E402

LINE = "I told you I'd be back before dark"
SAID = ("scene thirty six take two action " + LINE + " sorry from the top I told you I'd be back before it got dark cut").split()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    a = ap.parse_args()
    os.makedirs(a.dir, exist_ok=True)
    from PySide6 import QtCore, QtWidgets
    from editbrain_shell import actions as A
    from editbrain_shell import performances as PF
    from editbrain_shell import tool_strip as STRIP
    from editbrain_shell import words as W
    from editbrain_shell.__main__ import dark
    from editbrain_shell.shell import Shell

    c = Check()
    e = Engine()
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    dark(app)

    def settle(secs=0.3):
        t0 = time.perf_counter()
        while time.perf_counter() - t0 < secs:
            app.processEvents()
            time.sleep(0.005)

    def until(test, secs=10.0):
        t0 = time.perf_counter()
        while time.perf_counter() - t0 < secs:
            app.processEvents()
            if test():
                return True
            time.sleep(0.01)
        return False

    want = W.tokens(LINE)

    saved = e.preferences(LAYOUT).get(LAYOUT)
    prefs0 = e.preferences("performances.")
    sh = None
    try:
        seq, clip = cut(e, a.dir)
        media = next(t for t in e.timeline(seq)["tracks"] if t["name"] == "A1")["items"][0]["plays"]["media"]
        path = TS.transcript_path(e, media)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        base = 6.0  # seconds into the file: the cut starts 100 frames in, so these words are in it
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"media": media, "model": "check", "language": "en",
                       "words": [{"text": w, "start": base + k / 3, "end": base + (k + 1) / 3 - 0.02, "p": 0.9, "heard": base + k / 3, "aligned": True}
                                 for k, w in enumerate(SAID)],
                       "sentences": [[0, len(SAID) - 1]], "pauses": []}, f)
        e.index_words([media])
        e.set_property(clip, "editbrain.name", "36A-2")
        takes = {n: e.add_clip(n, media) for n in ("36A-1", "36A-3", "36B-2", "37A-1")}
        rows = W.of_sequence(e, e.timeline(seq))[1]
        line_rows = [r for r in rows if 6 <= r["index"] <= 13]
        c.expect(len(line_rows) == 8, f"the cut plays the line's eight words ({len(line_rows)})")
        e.set_marks(seq, line_rows[0]["start"] - 4_000_000, line_rows[-1]["end"] + 4_000_000)

        print("== the words between the marks")
        got = PF.marked(e, seq)
        c.expect(got["tokens"] == want and got["clip"] == clip and got["name"] == "36A-2" and got["start"] == line_rows[0]["start"],
                 f"the line, from 36A-2, starting where its first word does ({got['text']!r}, {got['name']})")
        e.set_marks(seq, 0, 1_000_000)
        try:
            PF.marked(e, seq)
            ok = False
        except ValueError as ex:
            ok = "No words" in str(ex)
        c.expect(ok, "marks round no words: it says so")
        e.set_marks(seq, line_rows[0]["start"] - 4_000_000, line_rows[-1]["end"] + 4_000_000)

        # The line on A2, A1 lifted there (a reel with many sound tracks): the words are
        # found on the track with the most between the marks, not only the first
        # transcribed (it said "No words" when there were).
        mi, mo = e.marks(seq)
        a1 = next(t for t in e.timeline(seq)["tracks"] if t["name"] == "A1")
        it0 = a1["items"][0]
        sample = 14_700  # flicks: a sound edit sits on the sample grid
        e.begin("line on A2")
        a2 = e.add_track(seq, "audio", number=2)
        e.overwrite(a2, it0["start"], media, (it0["start"] - line_rows[0]["offset"]) // sample * sample, it0["dur"])
        e.lift([a1["id"]], mi // sample * sample, -(-mo // sample) * sample)
        e.commit()
        track2, rows2 = W.of_sequence(e, e.timeline(seq), within=(mi, mo))
        inside = [W.token(r["text"]) for r in rows2 if mi <= (r["start"] + r["end"]) // 2 < mo] if rows2 and "text" in rows2[0] else None
        try:
            PF.marked(e, seq)
            why = ""
        except ValueError as ex:
            why = str(ex)  # the A2 placed here is media, not a take: that is said, not "No words"
        c.expect(track2 and track2["id"] == a2 and "No words" not in why,
                 f"the words found on A2 when A1 has nothing between the marks ({track2['name'] if track2 else None}, {why or 'found'}, {inside})")
        e.undo()

        print("== lined up by the sound")
        a1 = next(t for t in e.timeline(seq)["tracks"] if t["name"] == "A1")
        it0 = a1["items"][0]
        t_at = it0["start"] + 3 * PF.F
        src0 = it0["source_in"] + (t_at - it0["start"])
        cut_line = {"sequence": seq, "start": t_at, "end": t_at + int(0.8 * PF.F), "track": a1["id"],
                    "source_tracks": [{"kind": "Audio", "track": a1["id"], "source_track": "A1"}]}
        moved = []
        for wrong in (70, -45, 230, -400):
            rd_ = {"clip": clip, "start": src0 + int(wrong / 1000 * PF.F), "end": src0 + int((wrong / 1000 + 0.8) * PF.F)}
            lined = e.cut_readings([rd_], cut_line["sequence"], marked=cut_line, dry_run=True)
            slip_, how_ = (lined[0]["slip"], lined[0]["match"]) if lined else (0, 0.0)
            moved.append((wrong, round(slip_ / PF.F * 1000, 1), round(how_, 2)))
        c.expect(all(abs(m - w) <= 1.0 and h >= 0.55 for w, m, h in moved), f"words wrong by a known amount: moved by it, from the waveform alone ({moved})")

        print("== found in the shell")
        for k in list(prefs0):
            e.set_preference(k, remove=True)
        e.set_preference(LAYOUT, L.default())
        e.set_monitor("record")
        e.play_sequence(seq)
        e.pause()
        sh = Shell(e)
        settle(1.5)
        c.expect(("performances", "window.performances", "Performances") in STRIP.TOOLS and "window.performances" in A.ACTIONS,
                 "Performances on the tool strip and in the Window menu")
        A.run(A.Context(sh, sh.focused_panel()), "performances.find_marked")
        settle(0.3)
        h = sh.widgets.get("performances")
        p = h.instance if h is not None else None
        c.expect(p is not None and h.isVisible(), "Find performances of the marked words opens the panel")
        if p is None:
            raise RuntimeError("no Performances panel")
        until(lambda: not p.busy)
        settle(0.2)
        c.expect(p.words.text() == f"“{LINE}”" and "from 36A-2" in p.where.text(), f"the words between the marks, and where from ({p.where.text()!r})")
        # From a maximized timeline (the rest folded to strips): the window is put back,
        # or the panel is filled where nobody can see it.
        sh.expand("timeline")
        settle(0.2)
        folded = sh.expanded is not None and not h.isVisible()
        A.run(A.Context(sh, sh.widgets.get("timeline").panel), "performances.find_marked")
        settle(0.3)
        until(lambda: not p.busy)
        c.expect(folded and sh.expanded is None and h.isVisible(), f"from a maximized timeline: put back, the panel seen (folded first: {folded})")

        def shown():
            return sorted((r["name"], r["n"], r["status"]) for r in p.found)
        scene36 = shown()
        want36 = sorted([("36A-1", 1, "as written"), ("36A-1", 2, "close"), ("36A-3", 1, "as written"), ("36A-3", 2, "close"),
                         ("36B-2", 1, "as written"), ("36B-2", 2, "close"), ("36A-2", 1, "close")])
        c.expect(scene36 == want36, f"this scene (36): each take's two readings, the cut's own reading left out, its other kept ({scene36})")
        c.expect(p.found[0]["status"] == "as written" and p.list.topLevelItemCount() == len(p.found) + 2,
                 f"best first, grouped by setup (36A, 36B: {p.list.topLevelItemCount()} rows)")
        p.set_scope("setup")
        until(lambda: not p.busy)
        c.expect(all(r["setup"] == "36A" for r in p.found) and len(p.found) == 5 and e.preferences("performances.").get("performances.scope") == "setup",
                 f"this setup: 36A's alone, remembered ({shown()})")
        p.set_scope("project")
        until(lambda: not p.busy)
        c.expect(any(r["name"] == "37A-1" for r in p.found), "the whole project: 37A-1 too")
        p.close_toggle.setChecked(False)
        until(lambda: not p.busy)
        c.expect(p.found and all(r["status"] == "as written" for r in p.found) and len(p.found) == 4, f"close readings off: those said as written ({shown()})")
        p.close_toggle.setChecked(True)
        p.set_scope("scene")
        until(lambda: not p.busy)

        # A search asked again is started over, the one running let go of; the panel
        # reloaded mid-search stops it, nothing written to the old panel's deleted labels
        # (else an error at each of thousands of takes after a reload).
        print("== a search let go of")
        slow_of = PF.search  # the engine's answer held back, as a project of thousands of takes holds it
        PF.search = lambda *a, **k: (time.sleep(0.8), slow_of(*a, **k))[1]
        try:
            p.set_scope("project")
            settle(0.4)
            p.set_scope("scene")
            until(lambda: not p.busy, 30)
            c.expect(shown() == scene36, f"asked again mid-search: the new search's readings, not the old's ({shown()})")
            p.set_scope("project")
            settle(0.4)
            caught, hook = [], sys.excepthook
            sys.excepthook = lambda *a: caught.append(a[1])  # a slot's error, as the shell's hook would log it
            had = 0
            h.build()  # as a reload does
            settle(0.3)
            until(lambda: not any(t.name == "performance search" and t.is_alive() for t in threading.enumerate()), 15)
            settle(0.5)
            sys.excepthook = hook
            now = len(caught)
            gone = not any(t.name == "performance search" and t.is_alive() for t in threading.enumerate())
            c.expect(gone and now == had, f"the panel reloaded mid-search: the search stops, no errors ({now - had} new, stopped: {gone})")
        finally:
            PF.search = slow_of
        p = h.instance  # made again, empty: found again
        p.set_scope("scene")
        A.run(A.Context(sh, sh.focused_panel()), "performances.find_marked")
        settle(0.3)
        until(lambda: not p.busy, 30)
        settle(0.2)

        print("== heard")
        row = next(it for it, rd in p.rows() if rd["name"] == "36A-1" and rd["n"] == 1)
        p.list.setCurrentItem(row)
        p.load(row)
        rd = p.reading_of(row)
        i, o = W.bounds(e, {"clip": takes["36A-1"]}, rd["first"], rd["last"])
        ok = until(lambda: sh.monitor_states["source"].target == takes["36A-1"] and e.marks(takes["36A-1"]) == (i, o), 5)
        c.expect(ok, f"a reading clicked: its take in the source monitor, marked round its words ({e.marks(takes['36A-1'])}, {(i, o)})")

        print("== heard with its pre-roll and post-roll")
        from PySide6 import QtGui
        c.expect((p.pre_roll, p.post_roll) == (2.0, 2.0) and p.pre_field.value() == 2.0, f"2 s before and after until set ({p.pre_roll}, {p.post_roll})")
        p.set_rolls(pre=0.5, post=0.25)
        kept = e.preferences("performances.")
        c.expect((kept.get("performances.pre_roll"), kept.get("performances.post_roll")) == (0.5, 0.25), f"set, they are kept ({kept})")
        rate = e.clips([takes["36A-1"]])[0].get("rate") or [24, 1]
        fps = rate[0] / rate[1]
        first, after = i * rate[0] // (PF.F * rate[1]), -(-o * rate[0] // (PF.F * rate[1]))
        start, end = max(first - round(0.5 * fps), 0), after + round(0.25 * fps)
        p.hear(row)
        seen, st = [], e.status()
        t0 = time.time()
        while time.time() - t0 < 12:
            st = e.status()
            seen.append(st.frame)
            if st.motion_num == 0 and st.frame >= after and len(seen) > 3:
                break
            settle(0.02)
        c.expect(first > start and min(seen) <= start + 3, f"Hear plays from half a second before the words (from {min(seen)}; the words start at {first}, want {start})")
        c.expect(st.motion_num == 0 and st.frame == end, f"and stops a quarter second after them (on {st.frame}, want {end}; the words end at {after})")
        c.expect(e.marks(takes["36A-1"]) == (i, o), "the marks still round the words")
        p.set_rolls(pre=2.0, post=2.0)

        print("== the count while the takes are read: in the warning color")
        warn = sh.theme.color("warn").name()
        role = QtGui.QPalette.ColorRole.WindowText
        p.find(again=True)
        c.expect(p.busy and p.count.palette().color(role).name() == warn and p.count.foregroundRole() == role, f"Reading the takes… in the warning color ({p.count.text()!r}, {p.count.palette().color(role).name()}, want {warn})")
        until(lambda: not p.busy, 30)
        settle(0.2)
        c.expect(p.count.foregroundRole() == QtGui.QPalette.ColorRole.PlaceholderText and "found" in p.count.text(), f"dim again once they are read ({p.count.text()!r})")
        row = next(it for it, rd in p.rows() if rd["name"] == "36A-1" and rd["n"] == 1)

        print("== cut in, stacked")
        for it, r in p.rows():
            if r["status"] == "as written" and r["name"] in ("36A-1", "36B-2"):
                it.setCheckState(0, QtCore.Qt.CheckState.Checked)
        c.expect(p.cut_button.text() == "Cut 2 in, stacked" and p.cut_button.isEnabled(), f"two ticked: {p.cut_button.text()!r}")
        before = e.timeline(seq)["tracks"]
        undo0 = e.project()["undo"]
        placed = p.cut_in()
        after = e.timeline(seq)["tracks"]
        new = [t for t in after if t["id"] not in {x["id"] for x in before}]
        vids = [t for t in new if t["kind"] == "Video"]
        auds = [t for t in new if t["kind"] == "Audio"]
        c.expect(placed and len(vids) == 2 and len(auds) == 2 and all(len(t["items"]) == 1 for t in new),
                 f"each on a picture track and a sound track of its own ({[t['name'] for t in new]})")
        f = A.sequence_frame(e, seq)
        t0 = got["start"]
        ok = True
        for t in vids + auds:
            it = t["items"][0]
            src = (it.get("source") or {}).get("Clip", {})
            r = next(x for x in p.found if x["clip"] == int(src.get("clip", 0)) and x["status"] == "as written")
            # Where its first word lands: a sound item's slip (the samples it sits off
            # its picture, the line-up's finer part) counted, as playback counts it.
            word_at = it["start"] + (r["start"] - it["source_in"] - it.get("slip", 0) * 14_700)
            if t["kind"] == "Video":
                ok = ok and it["start"] % f == 0 and abs(word_at - t0) < f
            else:
                ok = ok and abs(word_at - t0) <= 14_700 and it["start"] + it["dur"] >= it["start"] + (r["end"] - r["start"])
        c.expect(ok, "each picture on a frame, its sound slipped so its first word starts with the cut's, to the sample")
        in_sync = True
        for tv in vids:
            iv = tv["items"][0]
            cv = int(((iv.get("source") or {}).get("Clip") or {}).get("clip", 0))
            ia = next(ta["items"][0] for ta in auds if int(((ta["items"][0].get("source") or {}).get("Clip") or {}).get("clip", 0)) == cv)
            in_sync = in_sync and abs((iv["source_in"] - iv["start"]) - (ia["source_in"] + ia.get("slip", 0) * 14_700 - ia["start"])) <= f // 2
        c.expect(in_sync, "each take's picture within half a frame of its own sound")
        def clip_on(t):
            return int(((t["items"][0].get("source") or {}).get("Clip") or {}).get("clip", 0))
        low_v = min(vids, key=lambda t: int(t["name"][1:]))
        low_a = min(auds, key=lambda t: int(t["name"][1:]))
        c.expect(clip_on(low_v) == takes["36A-1"] and clip_on(low_a) == takes["36A-1"],
                 f"the best (36A-1, as written, first by name) lowest: {low_v['name']} and {low_a['name']}")
        handled = True
        for t in new:
            it = t["items"][0]
            r = next(x for x in p.found if x["clip"] == int(((it.get("source") or {}).get("Clip") or {}).get("clip", 0)) and x["status"] == "as written")
            word_at = it["start"] + (r["start"] - it["source_in"])
            handled = handled and abs((word_at - it["start"]) - 3 * f) <= f and it["start"] + it["dur"] >= word_at + (r["end"] - r["start"]) + 2 * f
        c.expect(handled and (p.head, p.tail) == (3, 3), f"3 frames of handle before each first word and after each last, as the panel says ({p.head}, {p.tail})")
        c.expect(e.project()["undo"].startswith("Cut 2 performances in"), f"one undo step ({e.project()['undo']})")
        e.undo()
        c.expect(len(e.timeline(seq)["tracks"]) == len(before) and e.project()["undo"] == undo0, "undone: the stack gone, the cut as it was")
        p.what_seg.set_value("picture")
        p.set_what("picture")
        for it, r in p.rows():
            it.setCheckState(0, QtCore.Qt.CheckState.Checked if (r["name"] == "36A-3" and r["n"] == 1) else QtCore.Qt.CheckState.Unchecked)
        p.cut_in()
        new = [t for t in e.timeline(seq)["tracks"] if t["id"] not in {x["id"] for x in before}]
        c.expect([t["kind"] for t in new] == ["Video"], f"picture only: a picture track alone ({[t['kind'] for t in new]})")
        e.undo()

        print("== empty tracks above the cut are used before new ones")
        p.what_seg.set_value("both")
        p.set_what("both")
        spare_v, spare_a = e.add_track(seq, "video"), e.add_track(seq, "audio")
        with_spares = e.timeline(seq)["tracks"]
        for it, r in p.rows():
            it.setCheckState(0, QtCore.Qt.CheckState.Checked if (r["status"] == "as written" and r["name"] in ("36A-1", "36B-2")) else QtCore.Qt.CheckState.Unchecked)
        p.cut_in()
        after = e.timeline(seq)["tracks"]
        new = [t for t in after if t["id"] not in {x["id"] for x in with_spares}]
        on = {t["id"]: t for t in after}
        c.expect(len(on[spare_v]["items"]) == 1 and len(on[spare_a]["items"]) == 1 and clip_on(on[spare_v]) == takes["36A-1"] and clip_on(on[spare_a]) == takes["36A-1"],
                 f"the first reading on the empty picture and sound tracks ({len(on[spare_v]['items'])}, {len(on[spare_a]['items'])} items)")
        c.expect(sorted(t["kind"] for t in new) == ["Audio", "Video"] and all(len(t["items"]) == 1 and clip_on(t) == takes["36B-2"] for t in new),
                 f"the second on one new track of each kind, no more ({[t['name'] for t in new]})")
        e.undo()
        c.expect([t["id"] for t in e.timeline(seq)["tracks"]] == [t["id"] for t in with_spares], "undone: the empty tracks still there, the new ones gone")
        higher = e.add_track(seq, "video")
        e.set_property(spare_v, "editbrain.locked", True)
        p.cut_in()
        after = {t["id"]: t for t in e.timeline(seq)["tracks"]}
        c.expect(not after[spare_v]["items"] and len(after[higher]["items"]) == 1 and clip_on(after[higher]) == takes["36A-1"],
                 "a locked empty track is left alone: the next empty one above takes the reading")
        e.undo()
        e.remove_track(seq, higher)
        e.set_property(spare_v, "editbrain.locked", False)
        e.remove_track(seq, spare_v)
        e.remove_track(seq, spare_a)

        print("== narrow")
        c.expect(h.minimumSizeHint().width() <= 400, f"the panel narrows to {h.minimumSizeHint().width()} px (400 at most)")
    except RuntimeError as ex:
        c.expect(False, str(ex))
    finally:
        if sh is not None and sh.windows:
            sh.quit()
            settle(0.3)
        e.set_preference(LAYOUT, saved) if saved is not None else e.set_preference(LAYOUT, remove=True)
        for k in e.preferences("performances."):
            e.set_preference(k, remove=True)
        for k, v in prefs0.items():
            e.set_preference(k, v)
    for f in c.failures:
        print(f"FAIL: {f}")
    print(f"Performances check: {'FAIL' if c.failures else 'PASS'}")
    return 1 if c.failures else 0


if __name__ == "__main__":
    sys.exit(main())
