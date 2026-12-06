"""The timeline's Scene grouping (docs/second-shells.md, editbrain_shell/timeline_scenes.py,
over the engine's GetScenes and MoveScene).

    .venv/bin/python python/timeline_scenes_check.py --dir /tmp/timeline_scenes

- Scenes from the takes' slates: scene 12 takes in the one shot of scene 30 inside it
  (up to 3 by default), marked; set to 0, it is a scene of its own; kept as its own by
  hand, too. A20 and B20 stay apart, offered for joining in a notice; joined, one undo
  step.
- Switched on from the timeline's header: a block a scene in cut order, by length each
  as long as its scene; the locked music track in none.
- Scene 14's sound runs 20 frames into scene 15 (a run-out, by its clip scene 14's).
  Dragged with the mouse after scene 15, its run-out lands on scene A20's sound: asked,
  the nearest track with room offered first; chosen, the scene moves with its run-out on
  that track, the music where it was, one undo step.
- Answered "a straight cut" the run-out ends at the scene's edge; "a new track", a sound
  track is added for it.
- Same size: every scene as wide.
- A double-click on a block: Scene grouping off, the playhead on that scene's start.
"""

import argparse
import os
import shutil
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "editbrain_api")]
from check_media import fresh_library  # noqa: E402
from editbrain.client import Engine  # noqa: E402
from editbrain_shell import layout as L  # noqa: E402
from m7_shell_check import LAYOUT, LIBRARIES, SOURCE, Check, F  # noqa: E402


def build(e, dirpath):
    """The cut: pieces of clips named as slates, sound under them, a run-out, the music."""
    library = fresh_library(LIBRARIES)
    job = e.ingest(library, [SOURCE])[0]["job"]
    t0 = time.time()
    while time.time() - t0 < 300:
        j = next((j for j in e.status().ingest if j.library == library and j.job == job), None)
        if j and j.state in ("done", "rejected", "failed"):
            break
        time.sleep(0.2)
    path = os.path.join(dirpath, "scenes.ebp")
    e.close_project()
    for ext in ("", "-wal", "-shm"):
        if os.path.exists(path + ext):
            os.remove(path + ext)
    shutil.rmtree(os.path.splitext(path)[0] + " Bins", ignore_errors=True)
    e.open_project(path)
    seq = e.add_sequence("cut", (24000, 1001))
    for k, n in (("video", "V1"), ("audio", "A1"), ("audio", "A2"), ("audio", "A3"), ("audio", "A4"), ("audio", "A5")):
        e.add_track(seq, k, n)
    tid = {t["label"]: t["id"] for t in e.timeline(seq)["tracks"]}
    clips = {}
    at = 0
    for i, (name, n) in enumerate((("12A-3", 48), ("30-2", 24), ("12B-1", 48), ("14-2", 48), ("14A-1", 48),
                                   ("15-5", 72), ("A20-2", 48), ("B20-1", 48))):
        clips[name] = e.add_clip(name, f"{library}#{j.media}")
        e.edit_source("overwrite", seq, clips[name], ["V1", "A1"], (100 + i * 120) * F, n * F, at * F)
        at += n
    # Scene 14's run-out: its sound on A2 from frame 200 to 236, 20 frames into scene 15.
    e.edit_source("overwrite", seq, clips["14A-1"], ["A1"], 900 * F, 36 * F, 200 * F, patch={"A1": tid["A2"]})
    # Scene A20's own sound on A2 and A3 at its start (where the run-out would land).
    e.edit_source("overwrite", seq, clips["A20-2"], ["A1"], 1000 * F, 12 * F, 288 * F, patch={"A1": tid["A2"]})
    e.edit_source("overwrite", seq, clips["A20-2"], ["A1"], 1100 * F, 42 * F, 288 * F, patch={"A1": tid["A3"]})
    # The music on A4, to be locked.
    music = e.add_clip("music", f"{library}#{j.media}")
    e.edit_source("overwrite", seq, music, ["A1"], 0, 300 * F, 0, patch={"A1": tid["A4"]})
    return seq, tid, clips


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--socket")
    a = ap.parse_args()
    os.makedirs(a.dir, exist_ok=True)
    c = Check()
    e = Engine(a.socket)
    saved = e.preferences("shell.")
    keys = ("timeline.scene_grouping", "timeline.scene_size", "scenes.absorb", "scenes.suggest")
    saved_more = {k: v for k, v in e.preferences("").items() if k in keys}
    sh = None
    try:
        from PySide6 import QtCore, QtTest, QtWidgets

        from editbrain_shell import timeline_scenes as TSC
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

        for k in keys:
            e.set_preference(k, remove=True)
        seq, tid, clips = build(e, a.dir)

        def track(label):
            return next(t for t in e.timeline(seq)["tracks"] if t["label"] == label)

        def spans(label):
            return sorted((it["start"] // F, (it["start"] + it["dur"]) // F) for it in track(label)["items"])

        def v1_names():
            names = {o["id"]: o["props"].get("editbrain.name") for o in e.objects(ids=sorted(clips.values()))}
            return [names.get(it["source"]["Clip"]["clip"]) for it in sorted(track("V1")["items"], key=lambda it: it["start"])]

        print("== grouping")
        got = e.scenes(seq)
        gs = got["groups"]
        c.expect([g["name"] for g in gs] == ["12", "14", "15", "A20", "B20"], f"scenes from the slates, 30's one shot taken into 12 ({[g['name'] for g in gs]})")
        c.expect(gs[0]["borrowed"] and gs[0]["takes"] == 3, "marked as taken in")
        e.set_preference("scenes.absorb", 0)
        c.expect([g["name"] for g in e.scenes(seq)["groups"]][:3] == ["12", "30", "12"], "with 0 shots taken in, 30 is a scene of its own")
        e.set_preference("scenes.absorb", remove=True)
        c.expect([(gs[x]["name"], gs[y]["name"]) for x, y in got["suggestions"]] == [("A20", "B20")], "A20 and B20 suggested for joining, not joined")

        e.set_preference(LAYOUT, L.default())
        sh = Shell(e)
        settle(1.5)
        e.set_monitor("record")
        e.play_sequence(seq)
        settle(0.8)
        tv = sh.widgets["timeline"].instance
        cv = tv.canvas
        until(lambda: tv.sequence == seq and tv.tracks)
        tv.lock_tracks(track=tid["A4"])
        settle(0.6)
        c.expect(TSC.locked(track("A4")), "the music's track locked")
        tv._button("fit")
        settle(0.3)

        print("== on from the header")
        hd = tv.hdr
        c.expect(hd is not None and hd.scenes.isVisible() and not hd.scene_size.isVisible(), "Scene grouping in the timeline's header; the sizes hidden while off")
        hd.scenes.buttons["on"].click()
        settle(0.6)
        sv = tv.scene_view
        c.expect(sv.on and tv.scene_grouping_showing() and hd.scene_size.isVisible(), "switched on: the sizes shown with it")
        us = sv.data()["units"]
        c.expect([u["group"]["name"] if u["group"] else None for u in us] == ["12", "14", "15", "A20", "B20"],
                 f"a block a scene, in cut order ({[u['group']['name'] if u['group'] else None for u in us]})")
        sp = sv.spans(list(range(len(us))))
        off = [round(sp[i][1] - sp[i][0] - (us[i]["end"] - us[i]["start"]) / tv.fpp, 1) for i in range(len(us))]
        c.expect(all(abs(x) < 1 for x in off), f"by length: each block as long as its scene ({off})")
        lanes = {tr["id"]: (top, lh) for tr, top, lh in cv.lanes()}
        mt, mh = lanes[tid["A4"]]
        c.expect(sv.unit_at(QtCore.QPointF((sp[0][0] + sp[0][1]) / 2, mt + mh / 2)) is None, "the locked music's lane is in no block")
        until(lambda: sv.banner_for == "suggest", secs=2)
        c.expect(sv.banner_for == "suggest" and "A20 and B20" in sv.banner.title.text(), "the suggestion in a notice under the timeline")
        tabs = sv.data()["plan"]["tabs"]
        c.expect(len(tabs) == 1 and tabs[0]["edge"] == "out" and tabs[0]["track"] == tid["A2"] and us[tabs[0]["unit"]]["group"]["name"] == "14",
                 f"scene 14's run-out on A2 is its ({[(t['edge'], t['unit']) for t in tabs]})")

        print("== scene 14 dragged after 15")
        before, music, a2 = v1_names(), spans("A4"), spans("A2")
        vt, vh = lanes[tid["V1"]]
        y = round(vt + vh / 2)
        i14, i15 = 1, 2
        start = QtCore.QPoint(round((sp[i14][0] + sp[i14][1]) / 2), y)
        end = QtCore.QPoint(round(sp[i15][1] - 2), y)
        QtTest.QTest.mousePress(cv, QtCore.Qt.MouseButton.LeftButton, QtCore.Qt.KeyboardModifier.NoModifier, start)
        for k in range(1, 13):
            QtTest.QTest.mouseMove(cv, start + (end - start) * k / 12)
            settle(0.02)
        d = sv.drag
        c.expect(d is not None and d["order"] == [0, 2, 1, 3, 4], f"held: it would land after 15 ({d and d['order']})")
        cl = TSC.clashes(d["plan"]) if d and d.get("plan") else []
        c.expect(len(cl) == 1 and cl[0]["free"][:1] == [tid["A5"]], f"its run-out shown with no room on A2, A5 the nearest with room ({cl and cl[0].get('free')})")
        QtTest.QTest.mouseRelease(cv, QtCore.Qt.MouseButton.LeftButton, QtCore.Qt.KeyboardModifier.NoModifier, end)
        settle(0.4)
        c.expect(sv.asking is not None and sv.banner_for == "ask", "let go: asked where the run-out goes")
        labels = [b.text() for b in sv.banner.buttons] if sv.banner else []
        c.expect(labels[:2] == ["Put the scene back", "A5 (nearest)"], f"Put the scene back, then the tracks with room, the nearest first ({labels})")
        c.expect(v1_names() == before, "nothing moved while asked")
        sv.banner.buttons[1].click()
        settle(1.0)
        after = v1_names()
        want = ["12A-3", "30-2", "12B-1", "15-5", "14-2", "14A-1", "A20-2", "B20-1"]
        c.expect(after == want, f"scene 14 moved after 15 ({after})")
        c.expect(spans("A5") == [(288, 308)], f"its run-out on A5, where scene 14 now ends ({spans('A5')})")
        c.expect((272, 288) in spans("A2") and (288, 300) in spans("A2"), f"its sound up to the scene's end on A2, A20's own where it was ({spans('A2')})")
        c.expect(spans("A4") == music, "the locked music where it was")
        e.undo()
        settle(0.6)
        c.expect(v1_names() == before and spans("A2") == a2 and not spans("A5"), "undone in one step: the cut as it was")

        print("== a straight cut, a new track")
        e.move_scene(2, unit=1, answers=[(cl[0]["item"], "out", "straight")], sequence=seq)
        settle(0.5)
        c.expect((272, 288) in spans("A2") and not any(a == 288 and b == 308 for a, b in spans("A2")) and not spans("A5"),
                 f"a straight cut: it ends at the scene's edge ({spans('A2')})")
        e.undo()
        settle(0.5)
        tl = e.timeline(seq)
        n0 = len(tl["tracks"])
        e.move_scene(2, unit=1, answers=[(cl[0]["item"], "out", "new")], sequence=seq)
        settle(0.5)
        tl2 = e.timeline(seq)
        new = [t for t in tl2["tracks"] if t["id"] not in {x["id"] for x in tl["tracks"]}]
        c.expect(len(tl2["tracks"]) == n0 + 1 and new and new[0]["kind"] == "Audio"
                 and [(it["start"] // F, (it["start"] + it["dur"]) // F) for it in new[0]["items"]] == [(288, 308)],
                 f"a new track: added, the run-out on it ({[t['label'] for t in new]})")
        e.undo()
        settle(0.6)
        c.expect(v1_names() == before and len(e.timeline(seq)["tracks"]) == n0, "undone in one step, the new track with it")

        print("== joining, keeping")
        settle(0.5)
        until(lambda: sv.banner_for == "suggest", secs=2)
        if sv.banner is not None and sv.banner_for == "suggest":
            sv.banner.buttons[0].click()
        settle(0.8)
        names = [u["group"]["name"] for u in sv.data()["units"] if u["group"]]
        c.expect("A20–B20" in names, f"Join them: one scene A20–B20 ({names})")
        e.undo()
        settle(0.6)
        names = [u["group"]["name"] for u in sv.data()["units"] if u["group"]]
        c.expect("A20" in names and "B20" in names, "undone in one step")
        sv.keep_own(0)
        settle(0.6)
        names = [u["group"]["name"] for u in sv.data()["units"] if u["group"]]
        c.expect(names[:3] == ["12", "30", "12"], f"Keep the shots taken in as their own scene ({names[:3]})")
        e.undo()
        settle(0.6)

        print("== same size")
        hd.scene_size.buttons["same"].click()
        settle(0.4)
        us = sv.data()["units"]
        sp = sv.spans(list(range(len(us))))
        widths = {round(sp[i][1] - sp[i][0]) for i in range(len(us)) if us[i]["group"]}
        c.expect(sv.size == "same" and len(widths) == 1, f"every scene as wide ({widths})")
        hd.scene_size.buttons["length"].click()
        settle(0.4)

        print("== a double-click")
        us = sv.data()["units"]
        sp = sv.spans(list(range(len(us))))
        at, ah = lanes[tid["A1"]]  # away from the scene's name (on V1): a double-click there renames it
        QtTest.QTest.mouseDClick(cv, QtCore.Qt.MouseButton.LeftButton, QtCore.Qt.KeyboardModifier.NoModifier,
                                 QtCore.QPoint(round((sp[2][0] + sp[2][1]) / 2), round(at + ah / 2)))
        settle(0.8)
        c.expect(not sv.on and not hd.scene_size.isVisible(), "Scene grouping off")
        until(lambda: abs(tv.playhead_flicks() - us[2]["start"]) < F, secs=3)
        c.expect(abs(tv.playhead_flicks() - us[2]["start"]) < F, f"the playhead on scene 15's start ({tv.playhead_flicks() // F} / {us[2]['start'] // F})")
    finally:
        if sh is not None:
            sh.close()
        for k in list(e.preferences("shell.")):
            if k not in saved:
                e.set_preference(k, remove=True)
        for k, v in saved.items():
            e.set_preference(k, v)
        for k in keys:
            if k in saved_more:
                e.set_preference(k, saved_more[k])
            else:
                e.set_preference(k, remove=True)
    sys.exit(1 if c.failures else 0)


if __name__ == "__main__":
    main()
